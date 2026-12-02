# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""_harness._facade - 轻量运行时门面绑定解析，兼容单测对 cae_harness 顶层符号的 monkeypatch。"""

from __future__ import annotations

import contextlib
import functools
import sys
import threading
import types
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

_FACADES: List[Tuple[Dict[str, Any], Dict[str, Any]]] = []
_FACADES_BY_ID: Dict[int, Tuple[Dict[str, Any], Dict[str, Any]]] = {}
_FACADE_LOCK = threading.RLock()
_ACTIVE = threading.local()


def _active_set() -> set:
    cur = getattr(_ACTIVE, 'names', None)
    if cur is None:
        cur = set()
        _ACTIVE.names = cur
    return cur


def _facade_stack() -> List[int]:
    stack = getattr(_ACTIVE, 'facade_stack', None)
    if stack is None:
        stack = []
        _ACTIVE.facade_stack = stack
    return stack


def current_facade_id() -> Optional[int]:
    """返回当前线程栈顶活跃的门面命名空间 ID（直接调用底层子模块时为 None）。"""
    stack = _facade_stack()
    return stack[-1] if stack else None


@contextlib.contextmanager
def facade_context(ns_id: Optional[int]) -> Iterator[None]:
    """在当前线程或子线程池工作线程内绑定活跃门面实例，避免多实例补丁串扰。"""
    if ns_id is None:
        yield
        return
    stack = _facade_stack()
    stack.append(ns_id)
    try:
        yield
    finally:
        stack.pop()


def run_in_facade_context(ns_id: Optional[int], fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    with facade_context(ns_id):
        return fn(*args, **kwargs)


def _facades_snapshot() -> Tuple[Tuple[Dict[str, Any], Dict[str, Any]], ...]:
    with _FACADE_LOCK:
        return tuple(_FACADES)


def _active_facade_entry() -> Optional[Tuple[Dict[str, Any], Dict[str, Any]]]:
    ns_id = current_facade_id()
    if ns_id is None:
        return None
    with _FACADE_LOCK:
        return _FACADES_BY_ID.get(ns_id)


def register_facade(namespace: Dict[str, Any], originals: Dict[str, Any]) -> None:
    """登记 cae_harness.py 门面命名空间及其导入期基线快照，支持多实例独立补丁解析。"""
    ns_id = id(namespace)
    entry = (namespace, originals)
    with _FACADE_LOCK:
        _FACADES_BY_ID[ns_id] = entry
        for idx, (existing_ns, _) in enumerate(_FACADES):
            if id(existing_ns) == ns_id:
                _FACADES[idx] = entry
                return
        _FACADES.append(entry)


def _make_facade_bound_proxy(name: str, wrapped: Callable[..., Any], ns_id: int) -> Callable[..., Any]:
    @functools.wraps(wrapped)
    def bound(*args: Any, **kwargs: Any) -> Any:
        stack = _facade_stack()
        stack.append(ns_id)
        try:
            return wrapped(*args, **kwargs)
        finally:
            stack.pop()

    bound._cae_facade_wrapped = True  # type: ignore[attr-defined]
    bound._cae_facade_orig = getattr(wrapped, '_cae_facade_orig', wrapped)  # type: ignore[attr-defined]
    bound._cae_facade_ns_id = ns_id  # type: ignore[attr-defined]
    return bound


def bind_facade_functions(namespace: Dict[str, Any]) -> None:
    """为指定门面实例导出的受管函数绑定独立门面上下文代理，隔离同目录多实例 monkeypatch。"""
    ns_id = id(namespace)
    for name, obj in list(namespace.items()):
        if name.startswith('__') and name.endswith('__'):
            continue
        if not callable(obj):
            continue
        if not getattr(obj, '_cae_facade_wrapped', False):
            continue
        if getattr(obj, '_cae_facade_ns_id', None) == ns_id:
            continue
        namespace[name] = _make_facade_bound_proxy(name, obj, ns_id)


def resolve(name: str, default: Any) -> Any:
    """优先按当前活跃门面实例解析 monkeypatch；无活跃门面时回退扫描全部已登记门面。"""
    active_entry = _active_facade_entry()
    if active_entry is not None:
        ns, orig = active_entry
        cur = ns.get(name, _MISSING)
        base = orig.get(name, _MISSING)
        if cur is not _MISSING and cur is not base:
            return cur
        return default
    snapshot = _facades_snapshot()
    if not snapshot:
        return default
    for ns, orig in reversed(snapshot):
        cur = ns.get(name, _MISSING)
        base = orig.get(name, _MISSING)
        if cur is not _MISSING and cur is not base:
            return cur
    return default


def is_overridden(name: str) -> bool:
    """判断给定门面符号在当前活跃门面实例（或无活跃实例时的已登记门面）是否被 monkeypatch 覆盖。"""
    active_entry = _active_facade_entry()
    if active_entry is not None:
        ns, orig = active_entry
        cur = ns.get(name, _MISSING)
        base = orig.get(name, _MISSING)
        return cur is not _MISSING and cur is not base
    snapshot = _facades_snapshot()
    for ns, orig in reversed(snapshot):
        cur = ns.get(name, _MISSING)
        base = orig.get(name, _MISSING)
        if cur is not _MISSING and cur is not base:
            return True
    return False


def is_mock_object(obj: Any) -> bool:
    """保守识别 unittest.mock 替身或经门面替换的测试桩。"""
    if obj is None:
        return False
    mod_name = getattr(type(obj), '__module__', '') or ''
    if mod_name.startswith('unittest.mock'):
        return True
    return hasattr(obj, 'assert_called') and hasattr(obj, 'call_count')


def _is_override_on_call_stack(override: Any, orig_func: Callable[..., Any]) -> bool:
    """检测当前 wrapper 是否正由 override 自身（如 mock.patch(..., wraps=h.fn) 或自定义包装器）回调进入。"""
    getframe = getattr(sys, '_getframe', None)
    if getframe is None:
        return False
    orig_code = getattr(orig_func, '__code__', None)
    override_code = getattr(override, '__code__', None)
    override_self = getattr(override, '__self__', _MISSING)
    override_func_code = getattr(getattr(override, '__func__', None), '__code__', None)
    try:
        frame = getframe(2)
    except ValueError:
        return False
    steps = 0
    while frame is not None and steps < 16:
        code = frame.f_code
        if orig_code is not None and code is orig_code:
            return False
        f_self = frame.f_locals.get('self', _MISSING)
        if f_self is override:
            return True
        if override_code is not None and code is override_code:
            return True
        if override_self is not _MISSING and f_self is override_self and code is override_func_code:
            return True
        frame = frame.f_back
        steps += 1
    return False


def wrap_module_functions(module_ns: Dict[str, Any]) -> None:
    """将当前子模块内定义的顶层函数包装为门面感知转发器，零调用点侵入。"""
    mod_name = module_ns.get('__name__')
    if not mod_name:
        return
    for name, obj in list(module_ns.items()):
        if name.startswith('__') and name.endswith('__'):
            continue
        if not isinstance(obj, types.FunctionType):
            continue
        if getattr(obj, '__module__', None) != mod_name:
            continue
        if getattr(obj, '_cae_facade_wrapped', False):
            continue
        module_ns[name] = _make_function_wrapper(name, obj)


def _make_function_wrapper(name: str, func: Callable[..., Any]) -> Callable[..., Any]:
    @functools.wraps(func)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        active = _active_set()
        if name not in active:
            override = resolve(name, wrapper)
            if override is not wrapper:
                # 若正由同一 override（例如 mock.patch.object(h, fn, wraps=h.fn)）回调进入，
                # 直接执行底层原函数并标记 active，杜绝 mock 二次重入与重复计数。
                if _is_override_on_call_stack(override, func):
                    active.add(name)
                    try:
                        return func(*args, **kwargs)
                    finally:
                        active.discard(name)
                active.add(name)
                try:
                    return override(*args, **kwargs)
                finally:
                    active.discard(name)
        return func(*args, **kwargs)

    wrapper._cae_facade_wrapped = True  # type: ignore[attr-defined]
    wrapper._cae_facade_orig = func  # type: ignore[attr-defined]
    return wrapper


_MISSING = object()
