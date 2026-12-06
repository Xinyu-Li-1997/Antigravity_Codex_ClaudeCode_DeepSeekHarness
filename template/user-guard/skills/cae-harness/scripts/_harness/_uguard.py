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
import re
import stat
import sys
import threading
import time

_REAL_SLEEP = time.sleep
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
                _prev_bc = sys.dont_write_bytecode
                sys.dont_write_bytecode = True
                try:
                    spec.loader.exec_module(mod)
                finally:
                    sys.dont_write_bytecode = _prev_bc
                mod._REAL_SLEEP = _REAL_SLEEP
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


def has_unsafe_hardlink(
    path: Path,
    nlink: Optional[int] = None,
    *,
    link_check: Optional[Callable[[Path], bool]] = None,
) -> bool:
    core = _load_uguard_core()
    if core is not None and hasattr(core, "has_unsafe_hardlink"):
        return bool(core.has_unsafe_hardlink(path, nlink, link_check=link_check))
    p = path if isinstance(path, Path) else Path(path)
    if nlink is None:
        try:
            nlink = p.lstat().st_nlink
        except OSError:
            return True
    return not (isinstance(nlink, int) and not isinstance(nlink, bool) and nlink <= 1)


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
                _REAL_SLEEP(0.01 * (2 ** attempt))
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
    clean_text = re.sub(r'[\ud800-\udfff]', '\ufffd', content) if isinstance(content, str) else str(content)
    if newline not in ('\n', ''):
        sep = os.linesep if newline is None else newline
        encoded = clean_text.replace('\r\n', '\n').replace('\n', sep).encode('utf-8')
    else:
        encoded = clean_text.encode('utf-8')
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
    write_token: bool = True,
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

    t_val = float(timeout_sec)
    if not math.isfinite(t_val) or t_val < 0.0:
        t_val = 0.0
    deadline = time.monotonic() + t_val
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
                    _REAL_SLEEP(0.005)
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
                _REAL_SLEEP(0.005)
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
                    _REAL_SLEEP(0.005)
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
                _REAL_SLEEP(0.005)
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


HOOK_SAFETY_FLOORS: Tuple[Tuple[str, int], ...] = (
    ("wall_timeout_sec", 3),
    ("max_rss_mib", 256),
)
HOOK_SAFETY_EVENT_WALL_FLOOR = 3
DEFAULT_EVENT_WALL_TIMEOUTS: Dict[str, int] = {
    "SessionStart": 25,
    "PreInvocation": 25,
    "PostCompact": 8,
    "UserPromptSubmit": 8,
    "PreToolUse": 12,
    "Stop": 12,
}
PROTECTED_PROFILE_DICT_KEYS: Tuple[str, ...] = (
    "runtime_tunables",
    "loop_guards",
    "hook_safety",
    "event_wall_timeout_sec",
)
_FALLBACK_EVENT_CAPS = {
    **DEFAULT_EVENT_WALL_TIMEOUTS,
    "PreCompress": 8,
    "BeforeAgent": 8,
    "BeforeTool": 12,
    "PostToolUse": 12,
    "PostToolUseFailure": 12,
    "AfterTool": 12,
    "SubagentStop": 12,
    "AfterAgent": 12,
}


def _bounded_read_regular_bytes(path: Path, max_bytes: int, label: str) -> bytes:
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    fd = os.open(path, flags)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
            raise ValueError(f"{label}必须是无硬链接的普通文件")
        if st.st_size > max_bytes:
            raise ValueError(f"{label}体积超限")
        chunks: List[bytes] = []
        total = 0
        while True:
            chunk = os.read(fd, min(65536, max_bytes + 1 - total))
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise ValueError(f"{label}体积超限")
            chunks.append(chunk)
        return b"".join(chunks)
    finally:
        os.close(fd)


def _fallback_deep_merge(base: Dict[str, Any], overlay: Dict[str, Any]) -> Dict[str, Any]:
    merged = copy.deepcopy(base) if isinstance(base, dict) else {}
    if not isinstance(overlay, dict):
        return merged
    for k, v in overlay.items():
        if k == 'schema_version':
            continue
        if k in ('runtime_tunables', 'loop_guards', 'hook_safety', 'event_wall_timeout_sec') and isinstance(merged.get(k), dict) and not isinstance(v, dict):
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
                        eff_floor = min(bv, floor_val)
                        merged_hs[bound_k] = max(eff_floor, min(bv, mv))
                    else:
                        merged_hs[bound_k] = bv
            base_wall = base_val.get('wall_timeout_sec') if _is_finite_pos_num(base_val.get('wall_timeout_sec')) else None
            base_ev = base_val.get('event_wall_timeout_sec') if isinstance(base_val.get('event_wall_timeout_sec'), dict) else None
            if base_ev is not None or 'event_wall_timeout_sec' in merged_hs:
                merged_ev = merged_hs.get('event_wall_timeout_sec')
                if not isinstance(merged_ev, dict):
                    if base_ev is not None:
                        merged_hs['event_wall_timeout_sec'] = copy.deepcopy(base_ev)
                    else:
                        merged_hs.pop('event_wall_timeout_sec', None)
                else:
                    clamped_ev: Dict[str, Any] = {}
                    if base_ev is not None:
                        for ev_k, bv in base_ev.items():
                            mv = merged_ev.get(ev_k)
                            if _is_finite_pos_num(bv):
                                if _is_finite_pos_num(mv):
                                    clamped_ev[ev_k] = max(min(bv, HOOK_SAFETY_EVENT_WALL_FLOOR), min(bv, mv))
                                else:
                                    clamped_ev[ev_k] = bv
                            else:
                                clamped_ev[ev_k] = copy.deepcopy(bv)
                    for ev_k, mv in merged_ev.items():
                        if ev_k in clamped_ev:
                            continue
                        default_cap = _FALLBACK_EVENT_CAPS.get(ev_k)
                        if _is_finite_pos_num(mv):
                            if base_wall is not None:
                                ev_cap = min(base_wall, default_cap) if default_cap is not None else base_wall
                                clamped_ev[ev_k] = max(min(ev_cap, HOOK_SAFETY_EVENT_WALL_FLOOR), min(ev_cap, mv))
                            elif default_cap is not None:
                                clamped_ev[ev_k] = max(min(default_cap, HOOK_SAFETY_EVENT_WALL_FLOOR), min(default_cap, mv))
                            else:
                                clamped_ev[ev_k] = max(HOOK_SAFETY_EVENT_WALL_FLOOR, mv)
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


def human_locks_path() -> Path:
    """返回宿主机固定系统策略路径（优先委托 uguard_core，独立/云端离线运行时使用标准库等强度回退）。"""
    core = get_uguard_core()
    if core is not None and hasattr(core, "human_locks_path"):
        return core.human_locks_path()
    if os.name == "nt":
        import ctypes
        buf = ctypes.create_unicode_buffer(260)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 0x23, None, 0, buf) != 0 or not buf.value:
            raise OSError("无法定位 Windows 公共应用数据目录")
        return Path(buf.value) / "cae-harness" / "human_locks.json"
    return Path("/etc/cae-harness/human_locks.json")


def read_human_locks():
    """读取并校验宿主机人工硬锁策略（独立/云端沙箱无 uguard_core 时同样支持离线安全回退）。"""
    core = get_uguard_core()
    if core is not None and hasattr(core, "read_human_locks"):
        return core.read_human_locks()
    path = human_locks_path()
    try:
        parent = path.parent.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISDIR(parent.st_mode) or is_reparse_or_link(path.parent):
        raise ValueError("人工锁目录不是受保护的普通目录")
    if any(is_reparse_or_link(p) for p in path.parent.parents):
        raise ValueError("人工锁目录经过链接")
    try:
        anchor = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(anchor.st_mode) or anchor.st_nlink != 1 or is_reparse_or_link(path):
        raise ValueError("人工锁必须是无链接的普通文件")
    if os.name != "nt":
        if os.geteuid() == 0:
            raise ValueError("启用人工锁时须以非特权身份执行")
        for part in (path, *path.parents):
            st = part.lstat()
            if st.st_uid != 0 or (st.st_mode & 0o022) or os.access(part, os.W_OK, effective_ids=True):
                raise ValueError("人工锁及上级目录须由管理员控制，执行身份不得写入")
    else:
        raise ValueError("Windows 人工锁完整 ACL 核验需加载 uguard_core 原语")
    raw = _bounded_read_regular_bytes(path, 65536, "人工锁文件")
    def _uniq(pairs):
        res = {}
        for k, v in pairs:
            if k in res:
                raise ValueError("人工锁字段重复")
            res[k] = v
        return res
    data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_uniq)
    fields = {"force_readonly", "disabled_backends", "disabled_writable_channels", "max_rounds"}
    if not isinstance(data, dict) or set(data) - fields:
        raise ValueError("人工锁内容或字段无效")
    readonly = data.get("force_readonly", False)
    cap = data.get("max_rounds")
    if type(readonly) is not bool or ("max_rounds" in data and (type(cap) is not int or cap < 1)):
        raise ValueError("人工锁只读标志或轮次上限无效")
    policy = {"force_readonly": readonly, "max_rounds": cap}
    for field, known in (
        ("disabled_backends", ("agy", "codex", "claude", "dsh")),
        ("disabled_writable_channels", ("cae_harness_headless", "native_subagent", "native_workflow", "native_swarm")),
    ):
        values = data.get(field, [])
        if not isinstance(values, list) or any(type(v) is not str or v not in known for v in values):
            raise ValueError(f"人工锁 {field} 含无效值")
        policy[field] = sorted(set(values))
    import hashlib as _hl
    policy["generation"] = _hl.sha256(json.dumps(policy, sort_keys=True).encode()).hexdigest()
    return policy


def human_lock_denial(policy, backend, channel, writable, round_number=1):
    core = get_uguard_core()
    if core is not None and hasattr(core, "human_lock_denial"):
        return core.human_lock_denial(policy, backend, channel, writable, round_number)
    if policy:
        if backend in policy["disabled_backends"] or (not backend and policy["disabled_backends"]):
            return "backend_disabled"
        if writable and policy["force_readonly"]:
            return "readonly_required"
        if writable and channel in policy["disabled_writable_channels"]:
            return "writable_channel_disabled"
        if policy["max_rounds"] is not None and round_number > policy["max_rounds"]:
            return "round_limit"
    return None


def human_lock_observation(directory, session_id, *, action="view", expected=None):
    core = get_uguard_core()
    if core is not None and hasattr(core, "human_lock_observation"):
        return core.human_lock_observation(directory, session_id, action=action, expected=expected)
    import hashlib as _hl
    key = _hl.sha256(str(session_id or "standalone").encode()).hexdigest()
    folder = Path(directory) / "human_lock_observations"
    path = folder / (key + ".json")

    def _inspect(policy, write=False):
        generation = policy["generation"] if policy else "absent"
        if is_reparse_or_link(path) or any(is_reparse_or_link(p) for p in folder.parents) or is_reparse_or_link(folder):
            raise ValueError("人工锁观察记录路径经过链接")
        try:
            raw_s = _bounded_read_regular_bytes(path, 4096, "人工锁观察记录")
        except FileNotFoundError:
            state = {"notified_generation": "absent", "synced_generation": "absent"}
        else:
            state = json.loads(raw_s)
            if not isinstance(state, dict):
                raise ValueError("人工锁观察记录无效")
        notify = state.get("notified_generation") != generation
        if action == "sync" and expected != generation:
            raise ValueError("人工锁代次已经变化，请重新查看后同步")
        if write and (notify or (action == "sync" and state.get("synced_generation") != generation)):
            state = {
                "notified_generation": generation,
                "synced_generation": generation if action == "sync" else None if notify else state.get("synced_generation"),
            }
            atomic_write_json(path, state, reject_hardlink=True)
        return {
            "generation": generation,
            "policy": policy,
            "notified_generation": state.get("notified_generation"),
            "synced_generation": state.get("synced_generation"),
            "sync_required": state.get("synced_generation") != generation or state.get("notified_generation") != generation,
            "notify": write and action == "notify" and notify,
        }

    policy = read_human_locks()
    if policy is None and not os.path.lexists(path):
        if action == "sync" and expected != "absent":
            raise ValueError("人工锁代次已经变化")
        return {
            "generation": "absent",
            "policy": None,
            "notified_generation": "absent",
            "synced_generation": "absent",
            "sync_required": False,
            "notify": False,
        }
    if action == "view":
        return _inspect(policy)
    with advisory_file_lock(folder / (key + ".lock"), write_token=False):
        return _inspect(read_human_locks(), write=True)


def try_unlink_unheld_lock(lock_path: Path, *, link_check: Optional[Callable[[Path], bool]] = None) -> bool:
    core = get_uguard_core()
    if core is not None and hasattr(core, "try_unlink_unheld_lock"):
        return bool(core.try_unlink_unheld_lock(lock_path, link_check=link_check))
    path = lock_path if isinstance(lock_path, Path) else Path(lock_path)
    check = link_check or is_reparse_or_link
    if check(path):
        return False
    fd = -1
    locked = False
    try:
        st = path.lstat()
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
            return False
        fd = os.open(path, os.O_RDWR | getattr(os, "O_NOFOLLOW", 0))
        if os.name == "nt":
            import msvcrt
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            locked = True
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            locked = True
            cur = path.lstat()
            if stat.S_ISREG(cur.st_mode) and not check(path) and cur.st_nlink == 1 and (cur.st_dev, cur.st_ino) == (st.st_dev, st.st_ino):
                path.unlink()
                return True
            return False
    except OSError:
        return False
    finally:
        if fd >= 0:
            if locked:
                with contextlib.suppress(OSError):
                    if os.name == "nt":
                        import msvcrt
                        os.lseek(fd, 0, os.SEEK_SET)
                        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(fd, fcntl.LOCK_UN)
            with contextlib.suppress(OSError):
                os.close(fd)
    if os.name == "nt" and locked:
        with contextlib.suppress(OSError):
            path.unlink()
            return True
    return False


def iter_jsonl_lf_lines(raw_bytes: bytes | bytearray | memoryview) -> Iterator[bytes]:
    core = get_uguard_core()
    if core is not None and hasattr(core, "iter_jsonl_lf_lines"):
        yield from core.iter_jsonl_lf_lines(raw_bytes)
        return
    buf = raw_bytes.tobytes() if isinstance(raw_bytes, memoryview) else bytes(raw_bytes)
    total = len(buf)
    start = 0
    while start < total:
        nl = buf.find(b"\n", start)
        if nl == -1:
            line = buf[start:]
            start = total
        else:
            line = buf[start:nl]
            start = nl + 1
        if line.endswith(b"\r"):
            line = line[:-1]
        yield line


def decode_jsonl_line(raw: bytes) -> str:
    core = get_uguard_core()
    if core is not None and hasattr(core, "decode_jsonl_line"):
        return core.decode_jsonl_line(raw)
    return raw.decode("utf-8-sig").strip()


def read_bounded_first_line(path: Path, max_bytes: int = 8 * 1024 * 1024) -> Tuple[bytes, bool]:
    core = get_uguard_core()
    if core is not None and hasattr(core, "read_bounded_first_line"):
        return core.read_bounded_first_line(path, max_bytes=max_bytes)
    chunks: List[bytes] = []
    total = 0
    with open(path, "rb") as fh:
        while total <= max_bytes:
            buf = fh.read(min(65536, max_bytes - total + 1))
            if not buf:
                break
            nl = buf.find(b"\n")
            if nl != -1:
                chunks.append(buf[: nl + 1])
                return b"".join(chunks), False
            chunks.append(buf)
            total += len(buf)
            if total > max_bytes:
                return b"", True
    return b"".join(chunks), False


def deep_merge_dict(
    base: Dict[str, Any],
    override: Dict[str, Any],
    *,
    skip_keys: Tuple[str, ...] = (),
    protected_dict_keys: Tuple[str, ...] = (),
) -> Dict[str, Any]:
    core = get_uguard_core()
    if core is not None and hasattr(core, "deep_merge_dict"):
        return core.deep_merge_dict(base, override, skip_keys=skip_keys, protected_dict_keys=protected_dict_keys)
    merged = copy.deepcopy(base) if isinstance(base, dict) else {}
    if not isinstance(override, dict):
        return merged
    for k, v in override.items():
        if k in skip_keys:
            continue
        if isinstance(merged.get(k), dict):
            if isinstance(v, dict):
                merged[k] = deep_merge_dict(merged[k], v, skip_keys=skip_keys, protected_dict_keys=protected_dict_keys)
            elif k in protected_dict_keys:
                continue
            else:
                merged[k] = copy.deepcopy(v)
        else:
            merged[k] = copy.deepcopy(v)
    return merged


def clamp_hook_safety(base_cfg: Dict[str, Any], merged_cfg: Dict[str, Any]) -> Dict[str, Any]:
    core = get_uguard_core()
    if core is not None and hasattr(core, "clamp_hook_safety"):
        return core.clamp_hook_safety(base_cfg, merged_cfg)
    res = copy.deepcopy(merged_cfg) if isinstance(merged_cfg, dict) else {}
    if isinstance(base_cfg, dict):
        _fallback_clamp_hook_safety_node(base_cfg, res)
    return res


def try_load_profile_with_local(
    profile_path: Path,
    *,
    require_base_schema_version: bool = False,
    clamp_safety: bool = True,
    local_path: Optional[Path] = None,
    allow_sibling_local: bool = True,
    link_check: Optional[Callable[[Path], bool]] = None,
) -> Optional[Dict[str, Any]]:
    core = get_uguard_core()
    if core is not None and hasattr(core, "try_load_profile_with_local"):
        return core.try_load_profile_with_local(
            profile_path,
            require_base_schema_version=require_base_schema_version,
            clamp_safety=clamp_safety,
            local_path=local_path,
            allow_sibling_local=allow_sibling_local,
            link_check=link_check,
        )
    cand = profile_path if isinstance(profile_path, Path) else Path(profile_path)
    check = link_check or is_reparse_or_link
    try:
        if check(cand) or not cand.is_file():
            return None
        doc = json.loads(cand.read_text(encoding="utf-8-sig"))
        if not isinstance(doc, dict):
            return None
        if "schema_version" in doc:
            if type(doc.get("schema_version")) is not int or doc.get("schema_version") != 1:
                return None
        elif require_base_schema_version:
            return None
        loc = local_path
        if loc is None:
            env_loc = os.environ.get("CAE_FLEET_PROFILE_LOCAL", "").strip()
            if env_loc:
                loc = Path(env_loc).expanduser()
            elif allow_sibling_local:
                loc = cand.with_name("fleet_profile.local.json")
        if loc is not None and loc.is_file() and not check(loc):
            with contextlib.suppress(OSError, UnicodeError, ValueError, RecursionError):
                ldoc = json.loads(loc.read_text(encoding="utf-8-sig"))
                if isinstance(ldoc, dict):
                    doc = merge_profile_overlay(doc, ldoc, clamp_safety=clamp_safety)
        return doc
    except (OSError, UnicodeError, ValueError, RecursionError):
        return None


def load_profile_with_local(
    profile_path: Path,
    *,
    require_base_schema_version: bool = False,
    clamp_safety: bool = True,
    local_path: Optional[Path] = None,
    allow_sibling_local: bool = True,
    link_check: Optional[Callable[[Path], bool]] = None,
) -> Dict[str, Any]:
    doc = try_load_profile_with_local(
        profile_path,
        require_base_schema_version=require_base_schema_version,
        clamp_safety=clamp_safety,
        local_path=local_path,
        allow_sibling_local=allow_sibling_local,
        link_check=link_check,
    )
    return doc if doc is not None else {}
