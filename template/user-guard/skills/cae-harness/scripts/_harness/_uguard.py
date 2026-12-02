# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""_harness._uguard - 轻量化共享原语加载器（优先同级副本，仓内回退至 hooks/_lib/uguard_core.py）。"""

from __future__ import annotations

import contextlib
import copy
import errno
import importlib.util
import json
import math
import os
import stat
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, Iterator, List, Optional, Tuple

_IO_REPARSE_TAG_SYMLINK = getattr(stat, 'IO_REPARSE_TAG_SYMLINK', 0xA000000C)
_IO_REPARSE_TAG_MOUNT_POINT = getattr(stat, 'IO_REPARSE_TAG_MOUNT_POINT', 0xA0000003)
_IO_REPARSE_TAG_APPEXECLINK = getattr(stat, 'IO_REPARSE_TAG_APPEXECLINK', 0x8000001B)
_IO_REPARSE_TAG_LX_SYMLINK = 0xA000001D

_WIN_LINK_REPARSE_TAGS = frozenset({
    _IO_REPARSE_TAG_SYMLINK,
    _IO_REPARSE_TAG_MOUNT_POINT,
    _IO_REPARSE_TAG_APPEXECLINK,
    _IO_REPARSE_TAG_LX_SYMLINK,
})

_WIN_SAFE_NONLINK_REPARSE_TAGS = frozenset({
    0x80000013,  # IO_REPARSE_TAG_DEDUP
    0x80000017,  # IO_REPARSE_TAG_WOF
    *(0x9000001A | (i << 12) for i in range(16)),  # IO_REPARSE_TAG_CLOUD*
})

_UGUARD_CORE: Any = None
_UGUARD_CORE_CHECKED = False
_UGUARD_CORE_LOCK = threading.Lock()


def _is_finite_pos_num(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val)) and float(val) > 0


def _is_finite_num(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val))


def is_reparse_or_link_stat(st: Any) -> bool:
    """基于已获取的 lstat 结果判定符号链接或 Windows 不安全重解析点。"""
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
    if tag in _WIN_LINK_REPARSE_TAGS:
        return True
    if tag in _WIN_SAFE_NONLINK_REPARSE_TAGS:
        return False
    return True


def _bootstrap_is_link(path: Path) -> bool:
    p = path if isinstance(path, Path) else Path(path)
    try:
        st = p.lstat()
    except OSError:
        return False
    return is_reparse_or_link_stat(st)


def _has_unsafe_link_chain(path: Path) -> bool:
    abs_p = Path(os.path.abspath(str(path)))
    return any(_bootstrap_is_link(part) for part in (*reversed(abs_p.parents), abs_p))


def _load_uguard_core() -> Any:
    global _UGUARD_CORE, _UGUARD_CORE_CHECKED
    if _UGUARD_CORE_CHECKED:
        return _UGUARD_CORE
    with _UGUARD_CORE_LOCK:
        if _UGUARD_CORE_CHECKED:
            return _UGUARD_CORE
        here = Path(os.path.abspath(str(Path(__file__))))
        candidates: List[Path] = [here.parent / 'uguard_core.py']
        # 仅在确定的安装态插件目录布局 .../plugins/user-guard/skills/cae-harness/scripts/_harness/_uguard.py 下检查 hooks/_lib/
        if (
            len(here.parents) > 5
            and here.parents[4].name == 'user-guard'
            and here.parents[5].name == 'plugins'
            and not _has_unsafe_link_chain(here.parents[4])
        ):
            candidates.append(here.parents[4] / 'hooks' / '_lib' / 'uguard_core.py')
        # 仅在确定的仓内开发态布局 <repo>/template/user-guard/skills/cae-harness/scripts/_harness/_uguard.py
        # 且命中仓库锚点（install.py + template/user-guard/plugin.json 均存在且非链接）时加载仓内原语
        if (
            len(here.parents) > 6
            and here.parents[4].name == 'user-guard'
            and here.parents[5].name == 'template'
        ):
            repo_root = here.parents[6]
            install_py = repo_root / 'install.py'
            plugin_json = repo_root / 'template' / 'user-guard' / 'plugin.json'
            if (
                install_py.is_file()
                and plugin_json.is_file()
                and not _has_unsafe_link_chain(install_py)
                and not _has_unsafe_link_chain(plugin_json)
            ):
                candidates.append(repo_root / 'template' / 'user-guard' / 'hooks' / '_lib' / 'uguard_core.py')
        loaded: Any = None
        seen = set()
        for cand in candidates:
            key = str(cand)
            if key in seen:
                continue
            seen.add(key)
            try:
                if not cand.is_file() or _has_unsafe_link_chain(cand):
                    continue
                spec = importlib.util.spec_from_file_location('_uguard_core_harness', cand)
                if spec is None or spec.loader is None:
                    continue
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                loaded = mod
                break
            except (OSError, ImportError, SyntaxError, ValueError, RuntimeError):
                continue
        _UGUARD_CORE = loaded
        _UGUARD_CORE_CHECKED = True
        return loaded


def get_uguard_core() -> Any:
    return _load_uguard_core()


def is_reparse_or_link(path: Path) -> bool:
    core = _load_uguard_core()
    if core is not None:
        return bool(core.is_reparse_or_link(path))
    return _bootstrap_is_link(path)


def sorted_posix_paths(paths: Iterable[Path], root: Path) -> List[Path]:
    core = _load_uguard_core()
    if core is not None:
        return core.sorted_posix_paths(paths, root)
    root_path = root if isinstance(root, Path) else Path(root)
    return sorted(
        (p if isinstance(p, Path) else Path(p) for p in paths),
        key=lambda p: p.relative_to(root_path).as_posix().encode('utf-8'),
    )


def atomic_write_bytes(
    target_path: Path,
    data: bytes,
    *,
    mode: int = 0o600,
    fsync: bool = True,
    dir_mode: Optional[int] = None,
    reject_hardlink: bool = False,
    link_check: Optional[Callable[[Path], bool]] = None,
) -> None:
    core = _load_uguard_core()
    if core is not None:
        core.atomic_write_bytes(
            target_path,
            data,
            mode=mode,
            fsync=fsync,
            dir_mode=dir_mode,
            reject_hardlink=reject_hardlink,
            link_check=link_check,
        )
        return
    # 孤立测试副本安全降级（保持与 uguard_core 相同的链接、硬链与目录权限不变量）
    target = target_path if isinstance(target_path, Path) else Path(target_path)
    check = link_check or _bootstrap_is_link
    target_abs = Path(os.path.abspath(str(target)))

    def _guard_ancestors() -> None:
        if check(target) or check(target_abs):
            raise OSError(errno.EINVAL, '拒绝通过符号链接或重解析点写入文件', str(target))
        for anc in (target.parent, target_abs.parent, *target_abs.parent.parents):
            if check(anc):
                raise OSError(errno.EINVAL, '目标父目录或其祖先目录不得为符号链接或重解析点', str(anc))

    def _guard_existing_regular() -> None:
        if not reject_hardlink:
            return
        try:
            existing_st = target.lstat()
        except FileNotFoundError:
            return
        if not stat.S_ISREG(existing_st.st_mode) or existing_st.st_nlink > 1:
            raise OSError(errno.EINVAL, '拒绝覆写非普通文件或硬链接目标', str(target))

    _guard_ancestors()
    leaf_created = not target.parent.exists()
    target.parent.mkdir(parents=True, exist_ok=True)
    if dir_mode is not None and leaf_created and os.name == 'posix':
        target.parent.chmod(dir_mode)
    _guard_ancestors()
    _guard_existing_regular()

    tmp_path = target.with_name(f'.{target.name}.tmp.{os.getpid()}.{uuid.uuid4().hex}')
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_BINARY', 0)
    created = False
    try:
        fd = os.open(tmp_path, flags, mode)
        created = True
        try:
            stream = os.fdopen(fd, 'wb')
        except Exception:
            with contextlib.suppress(OSError):
                os.close(fd)
            raise
        with stream:
            stream.write(data)
            stream.flush()
            if fsync:
                try:
                    os.fsync(stream.fileno())
                except OSError as exc:
                    if exc.errno not in (errno.EINVAL, errno.ENOSYS):
                        raise
        if os.name == 'posix':
            os.chmod(tmp_path, mode)
        for attempt in range(6):
            if check(target) or check(target_abs):
                raise OSError(errno.EINVAL, '拒绝通过符号链接或重解析点写入文件', str(target))
            _guard_existing_regular()
            try:
                os.replace(tmp_path, target)
                break
            except PermissionError:
                if attempt >= 5:
                    raise
                time.sleep(0.01 * (2 ** attempt))
    finally:
        if created:
            with contextlib.suppress(OSError):
                tmp_path.unlink(missing_ok=True)


def atomic_write_text(
    target_path: Path,
    content: str,
    *,
    mode: int = 0o600,
    newline: str = '\n',
    fsync: bool = True,
    dir_mode: Optional[int] = None,
    reject_hardlink: bool = False,
    link_check: Optional[Callable[[Path], bool]] = None,
) -> None:
    core = _load_uguard_core()
    if core is not None:
        core.atomic_write_text(
            target_path,
            content,
            mode=mode,
            newline=newline,
            fsync=fsync,
            dir_mode=dir_mode,
            reject_hardlink=reject_hardlink,
            link_check=link_check,
        )
        return
    if newline not in ('\n', ''):
        sep = os.linesep if newline is None else newline
        encoded = content.replace('\r\n', '\n').replace('\n', sep).encode('utf-8')
    else:
        encoded = content.encode('utf-8')
    atomic_write_bytes(
        target_path,
        encoded,
        mode=mode,
        fsync=fsync,
        dir_mode=dir_mode,
        reject_hardlink=reject_hardlink,
        link_check=link_check,
    )


def atomic_write_json(
    target_path: Path,
    data: Any,
    *,
    mode: int = 0o600,
    indent: int = 2,
    fsync: bool = True,
    dir_mode: Optional[int] = None,
    reject_hardlink: bool = False,
    link_check: Optional[Callable[[Path], bool]] = None,
) -> None:
    core = _load_uguard_core()
    if core is not None:
        core.atomic_write_json(
            target_path,
            data,
            mode=mode,
            indent=indent,
            fsync=fsync,
            dir_mode=dir_mode,
            reject_hardlink=reject_hardlink,
            link_check=link_check,
        )
        return
    atomic_write_text(
        target_path,
        json.dumps(data, ensure_ascii=False, indent=indent) + '\n',
        mode=mode,
        fsync=fsync,
        dir_mode=dir_mode,
        reject_hardlink=reject_hardlink,
        link_check=link_check,
    )


@contextlib.contextmanager
def advisory_file_lock(
    lock_path: Path,
    *,
    timeout_sec: float = 30.0,
    error_message: str = '未取得文件锁',
    dir_mode: Optional[int] = None,
    write_token: bool = False,
    link_check: Optional[Callable[[Path], bool]] = None,
) -> Iterator[None]:
    core = _load_uguard_core()
    if core is not None:
        with core.advisory_file_lock(
            lock_path,
            timeout_sec=timeout_sec,
            error_message=error_message,
            dir_mode=dir_mode,
            write_token=write_token,
            link_check=link_check,
        ):
            yield
        return
    path = lock_path if isinstance(lock_path, Path) else Path(lock_path)
    check = link_check or _bootstrap_is_link
    parent_abs = Path(os.path.abspath(str(path.parent)))
    for anc in (path.parent, parent_abs, *parent_abs.parents):
        if check(anc):
            raise OSError(errno.EINVAL, '锁目录不可为符号链接或重解析点', str(anc))
    leaf_created = not path.parent.exists()
    path.parent.mkdir(parents=True, exist_ok=True)
    if dir_mode is not None and leaf_created and os.name == 'posix':
        path.parent.chmod(dir_mode)
    for anc in (path.parent, parent_abs, *parent_abs.parents):
        if check(anc):
            raise OSError(errno.EINVAL, '锁目录不可为符号链接或重解析点', str(anc))

    deadline = time.monotonic() + float(timeout_sec)
    token = uuid.uuid4().hex.encode('ascii')
    fd = -1
    locked = False
    lock_busy_errnos = (
        errno.EACCES,
        errno.EAGAIN,
        getattr(errno, 'EWOULDBLOCK', errno.EAGAIN),
        errno.EDEADLK,
    )

    def _unlock_and_close() -> None:
        nonlocal fd, locked
        if fd >= 0:
            if locked:
                with contextlib.suppress(OSError):
                    if os.name == 'nt':
                        import msvcrt
                        os.lseek(fd, 0, os.SEEK_SET)
                        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(fd, fcntl.LOCK_UN)
            with contextlib.suppress(OSError):
                os.close(fd)
        fd = -1
        locked = False

    try:
        while True:
            if check(path):
                raise OSError(errno.EINVAL, '锁文件不可为符号链接或重解析点', str(path))
            try:
                fd = os.open(path, os.O_CREAT | os.O_RDWR | getattr(os, 'O_NOFOLLOW', 0), 0o600)
            except OSError as exc:
                retryable = exc.errno == errno.ENOENT or (os.name == 'nt' and exc.errno == errno.EACCES)
                if retryable and time.monotonic() < deadline:
                    time.sleep(0.005)
                    continue
                raise
            opened = os.fstat(fd)
            if not stat.S_ISREG(opened.st_mode) or opened.st_nlink > 1:
                raise OSError(errno.EINVAL, '锁文件必须为独立普通文件', str(path))
            try:
                anchor = path.lstat()
            except FileNotFoundError:
                anchor = None
            if anchor is not None and (not stat.S_ISREG(anchor.st_mode) or check(path) or anchor.st_nlink > 1):
                raise OSError(errno.EINVAL, '锁文件必须为独立普通文件', str(path))
            if anchor is None or opened.st_nlink != 1 or (anchor.st_dev, anchor.st_ino) != (opened.st_dev, opened.st_ino):
                _unlock_and_close()
                if time.monotonic() >= deadline:
                    raise TimeoutError(error_message)
                time.sleep(0.005)
                continue
            while True:
                try:
                    if os.name == 'nt':
                        import msvcrt
                        os.lseek(fd, 0, os.SEEK_SET)
                        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    locked = True
                    break
                except OSError as exc:
                    if exc.errno not in lock_busy_errnos:
                        raise
                    if time.monotonic() >= deadline:
                        raise TimeoutError(error_message) from exc
                    time.sleep(0.005)
            opened_after = os.fstat(fd)
            try:
                anchor_after = path.lstat()
            except FileNotFoundError:
                anchor_after = None
            if anchor_after is not None and (
                not stat.S_ISREG(anchor_after.st_mode)
                or check(path)
                or opened_after.st_nlink > 1
                or anchor_after.st_nlink > 1
            ):
                raise OSError(errno.EINVAL, '锁文件必须为独立普通文件', str(path))
            if (
                anchor_after is None
                or opened_after.st_nlink != 1
                or (anchor_after.st_dev, anchor_after.st_ino) != (opened_after.st_dev, opened_after.st_ino)
            ):
                _unlock_and_close()
                if time.monotonic() >= deadline:
                    raise TimeoutError(error_message)
                time.sleep(0.005)
                continue
            break

        if write_token:
            os.lseek(fd, 1, os.SEEK_SET)
            os.write(fd, token)
        try:
            yield
        finally:
            if write_token:
                with contextlib.suppress(OSError):
                    os.lseek(fd, 1, os.SEEK_SET)
                    if os.read(fd, len(token)) == token:
                        os.ftruncate(fd, 1)
    finally:
        _unlock_and_close()


def _fallback_deep_merge(base: Dict[str, Any], overlay: Dict[str, Any]) -> Dict[str, Any]:
    merged = copy.deepcopy(base) if isinstance(base, dict) else {}
    if not isinstance(overlay, dict):
        return merged
    for k, v in overlay.items():
        if k == 'schema_version':
            continue
        if k in ('runtime_tunables', 'loop_guards', 'hook_safety') and isinstance(merged.get(k), dict) and not isinstance(v, dict):
            continue
        if isinstance(v, dict) and isinstance(merged.get(k), dict):
            merged[k] = _fallback_deep_merge(merged[k], v)
        else:
            merged[k] = copy.deepcopy(v)
    return merged


def _fallback_clamp_hook_safety_node(base_node: Dict[str, Any], merged_node: Dict[str, Any]) -> None:
    for key, base_val in base_node.items():
        if key == 'hook_safety' and isinstance(base_val, dict):
            merged_hs = merged_node.get(key)
            if not isinstance(merged_hs, dict):
                merged_node[key] = copy.deepcopy(base_val)
                continue
            for bound_k, floor_val in (('wall_timeout_sec', 3), ('max_rss_mib', 256)):
                if bound_k not in base_val:
                    continue
                bv, mv = base_val.get(bound_k), merged_hs.get(bound_k)
                if _is_finite_num(bv):
                    if _is_finite_pos_num(mv):
                        merged_hs[bound_k] = max(floor_val, min(bv, mv))
                    else:
                        merged_hs[bound_k] = bv
            base_wall = base_val.get('wall_timeout_sec') if _is_finite_pos_num(base_val.get('wall_timeout_sec')) else None
            base_ev = base_val.get('event_wall_timeout_sec')
            merged_ev = merged_hs.get('event_wall_timeout_sec')
            if isinstance(base_ev, dict):
                if not isinstance(merged_ev, dict):
                    merged_hs['event_wall_timeout_sec'] = copy.deepcopy(base_ev)
                else:
                    clamped_ev: Dict[str, Any] = {}
                    for ev_k, bv in base_ev.items():
                        mv = merged_ev.get(ev_k)
                        if _is_finite_num(bv):
                            if _is_finite_pos_num(mv):
                                clamped_ev[ev_k] = max(3, min(bv, mv))
                            else:
                                clamped_ev[ev_k] = bv
                        else:
                            clamped_ev[ev_k] = copy.deepcopy(bv)
                    for ev_k, mv in merged_ev.items():
                        if ev_k in clamped_ev:
                            continue
                        if _is_finite_pos_num(mv):
                            cap = min(base_wall, mv) if base_wall is not None else mv
                            clamped_ev[ev_k] = max(3, cap)
                    merged_hs['event_wall_timeout_sec'] = clamped_ev
            elif isinstance(merged_ev, dict):
                clamped_ev = {}
                for ev_k, mv in merged_ev.items():
                    if _is_finite_pos_num(mv):
                        cap = min(base_wall, mv) if base_wall is not None else mv
                        clamped_ev[ev_k] = max(3, cap)
                merged_hs['event_wall_timeout_sec'] = clamped_ev
        elif isinstance(base_val, dict) and isinstance(merged_node.get(key), dict):
            _fallback_clamp_hook_safety_node(base_val, merged_node[key])


def merge_profile_overlay(
    base: Dict[str, Any],
    overlay: Dict[str, Any],
    *,
    clamp_safety: bool = True,
) -> Dict[str, Any]:
    core = _load_uguard_core()
    if core is not None:
        return core.merge_profile_overlay(base, overlay, clamp_safety=clamp_safety)
    merged = _fallback_deep_merge(base, overlay)
    if clamp_safety and isinstance(base, dict):
        _fallback_clamp_hook_safety_node(base, merged)
    return merged
