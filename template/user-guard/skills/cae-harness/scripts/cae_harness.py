#!/usr/bin/env python3
# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0


"""Antigravity、Codex、Claude Code 与 DeepSeek Harness 跨端任务派发与验收工具。"""


import argparse
import ast
import base64
import collections
import concurrent.futures
import contextlib
import copy
import datetime
import fnmatch
import hashlib
import importlib
import importlib.util
import ipaddress
import itertools
import json
import math
import ntpath
import os
import posixpath
import queue
import re
import shutil
import signal
import socket
import sqlite3
import stat
import subprocess
import sys
import tempfile
import threading
import time
import tomllib
import types
import uuid
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, build_opener, urlopen

_STDLIB_URLOPEN = urlopen


# ════════════════════════════════════════════════════════════════════════════
# 内部真包门面装配入口：先校验脚本、目录、_harness 及全部子模块均非符号链接/重解析点，
# 再通过标准 Python 包导入加载并重导出全部对外与单测符号。
# ════════════════════════════════════════════════════════════════════════════

_HARNESS_SUBMODULES = (
    'config',
    'catalog',
    'drivers',
    'worktree',
    'observability',
    'engines',
    'upstream_audit',
    'grounding',
    'reconcile',
    'read_plan',
    'dispatch',
)

_HARNESS_BOOTSTRAP_FILES = (
    '__init__.py',
    '_facade.py',
    '_uguard.py',
)

_HARNESS_WIN_LINK_REPARSE_TAGS = frozenset({
    getattr(stat, 'IO_REPARSE_TAG_SYMLINK', 0xA000000C),
    getattr(stat, 'IO_REPARSE_TAG_MOUNT_POINT', 0xA0000003),
    getattr(stat, 'IO_REPARSE_TAG_APPEXECLINK', 0x8000001B),
    0xA000001D,  # IO_REPARSE_TAG_LX_SYMLINK
})

_HARNESS_WIN_SAFE_NONLINK_REPARSE_TAGS = frozenset({
    0x80000013,  # IO_REPARSE_TAG_DEDUP
    0x80000017,  # IO_REPARSE_TAG_WOF
    *(0x9000001A | (i << 12) for i in range(16)),  # IO_REPARSE_TAG_CLOUD*
})


def _is_unsafe_harness_link(path: Path) -> bool:
    try:
        st = path.lstat()
    except OSError:
        return False
    mode = getattr(st, 'st_mode', None)
    if isinstance(mode, int) and not isinstance(mode, bool) and stat.S_ISLNK(mode):
        return True
    reparse_flag = getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0x400)
    attrs = getattr(st, 'st_file_attributes', 0)
    if not (isinstance(attrs, int) and not isinstance(attrs, bool) and (attrs & reparse_flag)):
        return False
    tag = getattr(st, 'st_reparse_tag', None)
    if not isinstance(tag, int) or isinstance(tag, bool) or tag == 0:
        return True
    if tag in _HARNESS_WIN_LINK_REPARSE_TAGS:
        return True
    if tag in _HARNESS_WIN_SAFE_NONLINK_REPARSE_TAGS:
        return False
    return True


def _module_matches_path(mod: types.ModuleType, expected_file: Path) -> bool:
    mod_file = getattr(mod, '__file__', None)
    if not mod_file:
        return False
    try:
        mod_path = Path(mod_file)
        return not _is_unsafe_harness_link(mod_path) and mod_path.resolve() == expected_file
    except OSError:
        return False


def _module_under_dir(mod: types.ModuleType, expected_dir: Path) -> bool:
    mod_file = getattr(mod, '__file__', None)
    if not mod_file:
        return False
    try:
        mod_path = Path(mod_file)
        return not _is_unsafe_harness_link(mod_path) and mod_path.resolve().is_relative_to(expected_dir)
    except OSError:
        return False


def _get_process_import_lock() -> threading.RLock:
    """返回进程级共享的 _harness 首次装包锁，避免多路径并发首调互相覆盖 sys.modules['_harness'] 槽位。"""
    state_key = '_cae_harness_loader_state'
    holder = sys.modules.get(state_key)
    if holder is None or not hasattr(holder, 'lock'):
        mod = types.ModuleType(state_key)
        mod.lock = threading.RLock()
        holder = sys.modules.setdefault(state_key, mod)
        if not hasattr(holder, 'lock'):
            holder.lock = threading.RLock()
    return holder.lock


_HARNESS_IMPORT_LOCK = _get_process_import_lock()


def _import_harness_package(scripts_dir: Path, pkg_dir: Path) -> tuple[str, types.ModuleType]:
    with _HARNESS_IMPORT_LOCK:
        pkg_dir_resolved = pkg_dir.resolve()
        pkg_init = (pkg_dir_resolved / '__init__.py').resolve()
        existing = sys.modules.get('_harness')
        if existing is not None:
            if _module_matches_path(existing, pkg_init):
                pkg_paths = list(getattr(existing, '__path__', ()) or ())
                if len(pkg_paths) == 1:
                    try:
                        if Path(pkg_paths[0]).resolve() == pkg_dir_resolved:
                            return '_harness', existing
                    except OSError:
                        pass
            target_pkg = '_harness_alt_' + hashlib.sha256(str(pkg_dir_resolved).encode('utf-8')).hexdigest()[:12]
        else:
            poisoned_sub = any(
                k.startswith('_harness.') and isinstance(m, types.ModuleType) and not _module_under_dir(m, pkg_dir_resolved)
                for k, m in list(sys.modules.items())
            )
            target_pkg = (
                '_harness_alt_' + hashlib.sha256(str(pkg_dir_resolved).encode('utf-8')).hexdigest()[:12]
                if poisoned_sub
                else '_harness'
            )

        loaded = sys.modules.get(target_pkg)
        if loaded is not None and _module_matches_path(loaded, pkg_init):
            return target_pkg, loaded
        if loaded is not None:
            # 既有同槽位模块路径不匹配，强制分配独立隔离包名，绝不复用不可信模块。
            target_pkg = '_harness_iso_' + hashlib.sha256(
                f'{pkg_dir_resolved}:{uuid.uuid4().hex}'.encode('utf-8')
            ).hexdigest()[:16]

        # 始终直接按物理路径 spec_from_file_location 加载，绝不经由 sys.path 检索或污染 sys.path[0]。
        spec = importlib.util.spec_from_file_location(
            target_pkg,
            pkg_init,
            submodule_search_locations=[str(pkg_dir_resolved)],
        )
        if spec is None or spec.loader is None:
            raise RuntimeError(f'无法构造 _harness 子包规范: {pkg_dir}')
        loaded = importlib.util.module_from_spec(spec)
        sys.modules[target_pkg] = loaded
        try:
            spec.loader.exec_module(loaded)
        except Exception:
            sys.modules.pop(target_pkg, None)
            raise
        return target_pkg, loaded


def _load_harness_submodules(namespace: dict, scripts_dir: Path) -> None:
    scripts_dir = Path(os.path.abspath(str(scripts_dir)))
    if (any(_is_unsafe_harness_link(path) for path in (*reversed(scripts_dir.parents), scripts_dir))
            or not scripts_dir.is_dir()):
        raise RuntimeError(f'缺少或非法脚本目录: {scripts_dir}')
    pkg_dir = scripts_dir / '_harness'
    if _is_unsafe_harness_link(pkg_dir) or not pkg_dir.is_dir():
        raise RuntimeError(f'缺少或非法 _harness 子包目录: {pkg_dir}')
    for bootstrap_name in _HARNESS_BOOTSTRAP_FILES:
        bootstrap_path = pkg_dir / bootstrap_name
        if _is_unsafe_harness_link(bootstrap_path) or not bootstrap_path.is_file():
            raise RuntimeError(f'缺少或非法子包引导文件: {bootstrap_path}')
    ug_core_path = pkg_dir / 'uguard_core.py'
    if os.path.lexists(ug_core_path) and (_is_unsafe_harness_link(ug_core_path) or not ug_core_path.is_file()):
        raise RuntimeError(f'非法共享原语链接或目录: {ug_core_path}')

    with _HARNESS_IMPORT_LOCK:
        pkg_name, pkg_mod = _import_harness_package(scripts_dir, pkg_dir)
        uguard_mod = importlib.import_module(f'{pkg_name}._uguard')
        facade_mod = importlib.import_module(f'{pkg_name}._facade')

        def _unsafe_link(target: Path) -> bool:
            return _is_unsafe_harness_link(target) or bool(uguard_mod.is_reparse_or_link(target))

        if _unsafe_link(pkg_dir) or not pkg_dir.is_dir():
            raise RuntimeError(f'缺少或非法 _harness 子包目录: {pkg_dir}')
        if os.path.lexists(ug_core_path) and (_unsafe_link(ug_core_path) or not ug_core_path.is_file()):
            raise RuntimeError(f'非法共享原语链接或目录: {ug_core_path}')

        submodules = tuple(getattr(pkg_mod, 'SUBMODULES', _HARNESS_SUBMODULES))
        if not submodules:
            raise RuntimeError(f'_harness.SUBMODULES 为空: {pkg_dir}')
        for mod_name in submodules:
            mod_path = pkg_dir / f'{mod_name}.py'
            if _unsafe_link(mod_path) or not mod_path.is_file():
                raise RuntimeError(f'缺少或非法子模块文件: {mod_path}')

        namespace['_HARNESS_PKG_NAME'] = pkg_name
        namespace['_HARNESS_SUBMODULES'] = submodules
        for mod_name in submodules:
            mod = importlib.import_module(f'{pkg_name}.{mod_name}')
            for sym_name, sym_val in vars(mod).items():
                if sym_name.startswith('__') and sym_name.endswith('__'):
                    continue
                if sym_name == 'annotations':
                    continue
                if isinstance(sym_val, types.ModuleType) and sym_name.startswith('_'):
                    continue
                namespace[sym_name] = sym_val

    namespace['_STDLIB_URLOPEN'] = _STDLIB_URLOPEN
    if hasattr(facade_mod, 'bind_facade_functions'):
        facade_mod.bind_facade_functions(namespace)
    facade_mod.register_facade(namespace, dict(namespace))


_HARNESS_SCRIPT = Path(__file__).absolute()
if _is_unsafe_harness_link(_HARNESS_SCRIPT):
    raise RuntimeError(f'非法脚本链接: {_HARNESS_SCRIPT}')
_load_harness_submodules(globals(), _HARNESS_SCRIPT.parent)


if __name__ == '__main__':
    raise SystemExit(main())
