# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""
uguard_core.py - 全仓唯一底层安全原语单源真值模块（仅依赖 Python 3.11+ 标准库）。

职责边界：
1. 路径安全与确定性排序：`is_reparse_or_link`、`sorted_posix_paths`；
2. 原子写原语：`atomic_write_bytes`、`atomic_write_text`、`atomic_write_json`；
3. 跨平台文件锁原语：`advisory_file_lock`、`try_unlink_unheld_lock`；
4. 严格 LF 分帧 JSONL 读取：`iter_jsonl_lf_lines`、`decode_jsonl_line`、`read_bounded_first_line`；
5. 本机配置叠加与安全上限收紧：`deep_merge_dict`、`clamp_hook_safety`、`merge_profile_overlay`、
   `try_load_profile_with_local`、`load_profile_with_local`。

轻量动态加载约定（供仓内与安装态各独立脚本复用，保证零重复维护且零断链）：
- 安装态下，各独立分发目录（`hooks/_lib/`、`_harness/`、`_axiom_lib/`、`router/`）同级部署本文件副本，
  调用方优先加载同级 `uguard_core.py`（Claude `hooks/ccswitch_admin.py` 与 `router/router.py` 亦可回退至
  `hooks/_lib/uguard_core.py`）；
- 仓内开发态下，各脚本仅在确定仓库布局深度命中可信仓库锚点（同时存在非链接的 `install.py` 与
  `template/user-guard/plugin.json` 且整条祖先链无符号链接/重解析点）时加载
  `template/user-guard/hooks/_lib/uguard_core.py`，绝不无上界向上爬父目录；
- 极端孤立单文件测试环境中若以上路径均不存在，调用方可按需降级或报错。
"""

from __future__ import annotations

import contextlib
import copy
import errno
import functools
import hashlib
import json
import math
import os
import re
import stat
import time

_REAL_SLEEP = time.sleep
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, Iterator, List, Optional, Tuple, Union

CODEX_META_HEAD_BYTES = 65536
CODEX_META_MAX_LINE_BYTES = 8 * 1024 * 1024

_IO_REPARSE_TAG_SYMLINK = getattr(stat, "IO_REPARSE_TAG_SYMLINK", 0xA000000C)
_IO_REPARSE_TAG_MOUNT_POINT = getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", 0xA0000003)
_IO_REPARSE_TAG_APPEXECLINK = getattr(stat, "IO_REPARSE_TAG_APPEXECLINK", 0x8000001B)
_IO_REPARSE_TAG_LX_SYMLINK = 0xA000001D

_WIN_LINK_REPARSE_TAGS = frozenset({
    _IO_REPARSE_TAG_SYMLINK,
    _IO_REPARSE_TAG_MOUNT_POINT,
    _IO_REPARSE_TAG_APPEXECLINK,
    _IO_REPARSE_TAG_LX_SYMLINK,
})

# Windows 已知非链接重解析标记：云盘占位目录（OneDrive / Cloud Files）、WOF 压缩与数据去重。
# 其余未知/缺失/为 0 的重解析点一律按 fail-closed 视作不安全链接。
_WIN_SAFE_NONLINK_REPARSE_TAGS = frozenset({
    0x80000013,  # IO_REPARSE_TAG_DEDUP
    0x80000017,  # IO_REPARSE_TAG_WOF
    *(0x9000001A | (i << 12) for i in range(16)),  # IO_REPARSE_TAG_CLOUD*
})

_CLOUD_SYNC_MARKERS = (".tmp.driveupload", ".tmp.drivedownload")
_WINDOWS_CLIENT_DOTDIRS = frozenset({".gemini", ".codex", ".claude", ".dsh"})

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


@functools.lru_cache(maxsize=1)
def human_locks_path() -> Path:
    """Host-wide policy owned by the administrator. No environment overrides."""
    if os.name == 'nt':
        import ctypes
        base = ctypes.create_unicode_buffer(260)
        # CSIDL_COMMON_APPDATA, same known folder for 32- and 64-bit callers.
        if ctypes.windll.shell32.SHGetFolderPathW(None, 0x23, None, 0, base) != 0 or not base.value:
            raise OSError('无法定位 Windows 公共应用数据目录')
        return Path(base.value) / 'cae-harness' / 'human_locks.json'
    return Path('/etc/cae-harness/human_locks.json')


def _check_policy_authority(path: Path) -> None:
    """Check that this execution identity cannot rewrite or replace an active policy."""
    if os.name != 'nt':
        if os.geteuid() == 0:
            raise ValueError('启用人工锁时须以非特权身份执行')
        for part in (path, *path.parents):
            st = part.lstat()
            if st.st_uid != 0 or st.st_mode & 0o022 or os.access(part, os.W_OK, effective_ids=True):
                raise ValueError('人工锁及上级目录须由管理员控制，执行身份不得写入')
        return
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    open_handle = kernel.CreateFileW
    open_handle.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                            wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    open_handle.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    for part in (path, *path.parents):
        # Probe access to the existing object without altering content or ACLs.
        # DELETE_CHILD applies to directories, not to the policy file.
        rights = [0x40000, 0x80000, 0x10000]  # WRITE_DAC, WRITE_OWNER, DELETE
        rights.extend([2, 4] if part == path else [0x40])
        for access in rights:
            handle = open_handle(str(part), access, 7, None, 3, 0x02200000, None)
            if handle != ctypes.c_void_p(-1).value:
                kernel.CloseHandle(handle)
                raise ValueError('执行身份能够更改或替换人工锁，请检查管理员 ACL')
            if ctypes.get_last_error() != 5:
                raise OSError('无法验证人工锁 Windows 访问权限')


def _unique_policy_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('人工锁字段重复')
        result[key] = value
    return result


def _bounded_policy_bytes(path, anchor, limit):
    if not stat.S_ISREG(anchor.st_mode) or anchor.st_nlink != 1 or is_reparse_or_link(path):
        raise ValueError('人工锁或观察记录必须是无链接的普通文件')
    flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0) | getattr(os, 'O_BINARY', 0)
    with os.fdopen(os.open(path, flags), 'rb') as source:
        opened = os.fstat(source.fileno())
        if not os.path.samestat(opened, anchor) or opened.st_nlink != 1:
            raise ValueError('读取前文件身份发生变化')
        raw = source.read(limit + 1)
        final = path.lstat()
        if (len(raw) > limit or not os.path.samestat(final, opened) or final.st_nlink != 1
                or final.st_size != len(raw) or final.st_mtime_ns != opened.st_mtime_ns):
            raise ValueError('人工锁或观察记录超限或读取期间发生变化')
        return raw


def read_human_locks():
    path = human_locks_path()
    try:
        parent = path.parent.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISDIR(parent.st_mode) or is_reparse_or_link(path.parent):
        raise ValueError('人工锁目录不是受保护的普通目录')
    if any(is_reparse_or_link(p) for p in path.parent.parents):
        raise ValueError('人工锁目录经过链接')
    try:
        anchor = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(anchor.st_mode) or anchor.st_nlink != 1 or is_reparse_or_link(path):
        raise ValueError('人工锁必须是无链接的普通文件')
    _check_policy_authority(path)
    raw = _bounded_policy_bytes(path, anchor, 65536)
    if not os.path.samestat(path.parent.lstat(), parent):
        raise ValueError('读取期间人工锁目录发生变化')
    data = json.loads(raw.decode('utf-8-sig'), object_pairs_hook=_unique_policy_fields)
    fields = {'force_readonly', 'disabled_backends', 'disabled_writable_channels', 'max_rounds'}
    if not isinstance(data, dict) or set(data) - fields:
        raise ValueError('人工锁内容或字段无效')
    readonly = data.get('force_readonly', False)
    cap = data.get('max_rounds')
    if type(readonly) is not bool or ('max_rounds' in data and (type(cap) is not int or cap < 1)):
        raise ValueError('人工锁只读标志或轮次上限无效')
    policy = {'force_readonly': readonly, 'max_rounds': cap}
    for field, known in (
        ('disabled_backends', ('agy', 'codex', 'claude', 'dsh')),
        ('disabled_writable_channels', ('cae_harness_headless', 'native_subagent', 'native_workflow', 'native_swarm')),
    ):
        values = data.get(field, [])
        if not isinstance(values, list) or any(type(v) is not str or v not in known for v in values):
            raise ValueError(f'人工锁 {field} 含无效值')
        policy[field] = sorted(set(values))
    policy['generation'] = hashlib.sha256(json.dumps(policy, sort_keys=True).encode()).hexdigest()
    return policy


def human_lock_denial(policy, backend, channel, writable, round_number=1):
    if policy:
        if backend in policy['disabled_backends'] or (not backend and policy['disabled_backends']):
            return 'backend_disabled'
        if writable and policy['force_readonly']:
            return 'readonly_required'
        if writable and channel in policy['disabled_writable_channels']:
            return 'writable_channel_disabled'
        if policy['max_rounds'] is not None and round_number > policy['max_rounds']:
            return 'round_limit'
    return None


def human_lock_observation(directory, session_id, *, action='view', expected=None):
    """Record controller acknowledgement separately from enforcement and notification."""
    key = hashlib.sha256(str(session_id or 'standalone').encode()).hexdigest()
    folder = Path(directory) / 'human_lock_observations'
    path = folder / (key + '.json')

    def inspect(policy, write=False):
        generation = policy['generation'] if policy else 'absent'
        if is_reparse_or_link(path) or any(is_reparse_or_link(p) for p in folder.parents) or is_reparse_or_link(folder):
            raise ValueError('人工锁观察记录路径经过链接')
        try:
            st = path.lstat()
        except FileNotFoundError:
            state = {'notified_generation': 'absent', 'synced_generation': 'absent'}
        else:
            state = json.loads(_bounded_policy_bytes(path, st, 4096))
            if not isinstance(state, dict):
                raise ValueError('人工锁观察记录无效')
        notify = state.get('notified_generation') != generation
        if action == 'sync' and expected != generation:
            raise ValueError('人工锁代次已经变化，请重新查看后同步')
        if write and (notify or (action == 'sync' and state.get('synced_generation') != generation)):
            state = {'notified_generation': generation,
                     'synced_generation': generation if action == 'sync' else None if notify else state.get('synced_generation')}
            atomic_write_json(path, state, reject_hardlink=True)
        return {'generation': generation, 'policy': policy, 'notified_generation': state.get('notified_generation'),
                'synced_generation': state.get('synced_generation'),
                'sync_required': state.get('synced_generation') != generation or state.get('notified_generation') != generation,
                'notify': write and action == 'notify' and notify}

    policy = read_human_locks()
    if policy is None and not os.path.lexists(path):
        if action == 'sync' and expected != 'absent':
            raise ValueError('人工锁代次已经变化')
        return {'generation': 'absent', 'policy': None, 'notified_generation': 'absent', 'synced_generation': 'absent',
                'sync_required': False, 'notify': False}
    if action == 'view':
        return inspect(policy)
    if action == 'notify':
        try:
            current = inspect(policy)
        except (ValueError, OSError):
            # An observer may have atomically replaced the journal after lstat.
            # Retry under its lock; persistent damage is still reported.
            pass
        else:
            if current['notified_generation'] == current['generation']:
                return current
    with advisory_file_lock(folder / (key + '.lock'), write_token=False):
        return inspect(read_human_locks(), write=True)


def coerce_pos_int(raw: Any, fallback: int, minimum: int = 1) -> int:
    """将输入收敛为不少于 minimum 的正整数，非法、布尔或非有限浮点回退至 fallback。"""
    if isinstance(raw, bool):
        return fallback
    if isinstance(raw, float) and not math.isfinite(raw):
        return fallback
    try:
        val = int(raw)
    except (TypeError, ValueError, OverflowError):
        return fallback
    return val if val >= minimum else fallback


def is_reparse_or_link(path: Path) -> bool:
    """精准识别符号链接与 Windows 重解析点；已知非链接云盘/压缩标记放行，未知或缺失 tag 一律视作不安全。"""
    p = path if isinstance(path, Path) else Path(path)
    try:
        st = p.lstat()
    except OSError:
        return False
    mode = getattr(st, "st_mode", None)
    if isinstance(mode, int) and not isinstance(mode, bool):
        if stat.S_ISLNK(mode):
            return True
    else:
        try:
            if p.is_symlink():
                return True
        except OSError:
            pass
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    attrs = getattr(st, "st_file_attributes", 0)
    if not (isinstance(attrs, int) and not isinstance(attrs, bool) and (attrs & reparse_flag)):
        return False
    tag = getattr(st, "st_reparse_tag", None)
    if not isinstance(tag, int) or isinstance(tag, bool) or tag == 0:
        return True
    if tag in _WIN_LINK_REPARSE_TAGS:
        return True
    if tag in _WIN_SAFE_NONLINK_REPARSE_TAGS:
        return False
    return True


_CLOUD_STAGE_DIR_NAMES = frozenset({".tmp.driveupload", ".tmp.drivedownload"})


def has_unsafe_hardlink(
    path: Path,
    nlink: Optional[int] = None,
    *,
    link_check: Optional[Callable[[Path], bool]] = None,
) -> bool:
    """判定普通文件是否存在非云盘同步暂存区的外部硬链接。"""
    p = path if isinstance(path, Path) else Path(path)
    if nlink is None:
        try:
            nlink = p.lstat().st_nlink
        except OSError:
            return True
    if not isinstance(nlink, int) or isinstance(nlink, bool) or nlink <= 1:
        return False
    if os.name != "nt":
        return True
    check_fn = link_check or is_reparse_or_link
    try:
        raw_str = str(p)
        if raw_str.upper().startswith("\\\\?\\VOLUME{"):
            return True
        if raw_str.startswith("\\\\?\\UNC\\") or (raw_str.startswith("\\\\") and not raw_str.startswith("\\\\?\\")):
            return True
        if raw_str.startswith("\\\\?\\") and len(raw_str) >= 6 and raw_str[5] == ":":
            raw_str = raw_str[4:]
        target_abs = Path(_expand_windows_short_path(os.path.abspath(raw_str)))
        drive = target_abs.drive
        if not drive or len(drive) != 2 or drive[1] != ":":
            return True
        import ctypes
        from ctypes import wintypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        find_first = k32.FindFirstFileNameW
        find_first.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), wintypes.LPWSTR]
        find_first.restype = wintypes.HANDLE
        find_next = k32.FindNextFileNameW
        find_next.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD), wintypes.LPWSTR]
        find_next.restype = wintypes.BOOL
        find_close = k32.FindClose
        find_close.argtypes = [wintypes.HANDLE]
        find_close.restype = wintypes.BOOL

        invalid_handle = wintypes.HANDLE(-1).value
        error_more_data = 234
        error_handle_eof = 38

        query = "\\\\?\\" + str(target_abs)
        cap = max(len(query) + 256, 1024)
        sz = wintypes.DWORD(cap)
        buf = ctypes.create_unicode_buffer(cap)
        ctypes.set_last_error(0)
        handle = find_first(query, 0, ctypes.byref(sz), buf)
        if handle == invalid_handle and ctypes.get_last_error() == error_more_data and sz.value > 0:
            cap = int(sz.value) + 16
            sz = wintypes.DWORD(cap)
            buf = ctypes.create_unicode_buffer(cap)
            ctypes.set_last_error(0)
            handle = find_first(query, 0, ctypes.byref(sz), buf)
        if handle == invalid_handle or handle is None:
            return True
        raw_links: List[str] = []
        try:
            raw_links.append(buf.value)
            while True:
                sz = wintypes.DWORD(cap)
                ctypes.set_last_error(0)
                if find_next(handle, ctypes.byref(sz), buf):
                    raw_links.append(buf.value)
                    continue
                err = ctypes.get_last_error()
                if err == error_more_data and sz.value > 0:
                    cap = int(sz.value) + 16
                    buf = ctypes.create_unicode_buffer(cap)
                    sz = wintypes.DWORD(cap)
                    ctypes.set_last_error(0)
                    if find_next(handle, ctypes.byref(sz), buf):
                        raw_links.append(buf.value)
                        continue
                    err = ctypes.get_last_error()
                if err == error_handle_eof:
                    break
                return True
        finally:
            find_close(handle)

        if len(raw_links) < 2:
            return True
        self_norm = os.path.normcase(str(target_abs))
        target_parents_norm = {os.path.normcase(str(par)) for par in target_abs.parents}
        matched_self = 0
        sibling_count = 0
        for rel_lnk in raw_links:
            if not rel_lnk or not rel_lnk.startswith("\\"):
                return True
            cand = Path(_expand_windows_short_path(drive + rel_lnk))
            cand_norm = os.path.normcase(str(cand))
            if cand_norm == self_norm:
                matched_self += 1
                continue
            sibling_count += 1
            stage_dir = cand.parent
            sync_root = stage_dir.parent
            if stage_dir.name.lower() not in _CLOUD_STAGE_DIR_NAMES:
                return True
            if os.path.normcase(str(sync_root)) not in target_parents_norm:
                return True
            if check_fn(stage_dir) or check_fn(cand):
                return True
        return not (matched_self == 1 and sibling_count >= 1)
    except Exception:
        return True


def sorted_posix_paths(paths: Iterable[Path], root: Path) -> List[Path]:
    """按相对 POSIX 路径的 UTF-8 字节序确定性排序，消除 WindowsPath 大小写不敏感与 PosixPath ASCII 排序差异。"""
    root_path = root if isinstance(root, Path) else Path(root)
    return sorted(
        (p if isinstance(p, Path) else Path(p) for p in paths),
        key=lambda p: p.relative_to(root_path).as_posix().encode("utf-8"),
    )


def _lock_stat_diag(stage: str, st: Optional[os.stat_result], path: Path, check_link: Callable[[Path], bool]) -> str:
    parts = [f"stage={stage}"]
    if st is not None:
        mode = getattr(st, "st_mode", None)
        nlink = getattr(st, "st_nlink", None)
        attrs = getattr(st, "st_file_attributes", None)
        tag = getattr(st, "st_reparse_tag", None)
        if isinstance(mode, int):
            parts.append(f"mode={oct(mode)}")
        if isinstance(nlink, int):
            parts.append(f"nlink={nlink}")
        if isinstance(attrs, int) and attrs:
            parts.append(f"attrs=0x{attrs:x}")
        if isinstance(tag, int) and tag:
            parts.append(f"tag=0x{tag:x}")
    if check_link(path):
        parts.append("reparse_or_link=true")
    return ", ".join(parts)


def _unlock_and_close_fd(fd: int, locked: bool) -> None:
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


def _iter_ancestor_paths(path: Path, path_abs: Path) -> Tuple[Path, ...]:
    """返回原始未折叠路径与绝对路径的全部祖先目录（去重保序），防止 POSIX symlink/.. 经 abspath 提前折叠跳过检查。"""
    seen: set[str] = set()
    ancestors: List[Path] = []
    for anc in (*path.parents, *path_abs.parents):
        key = str(anc)
        if key not in seen:
            seen.add(key)
            ancestors.append(anc)
    return tuple(ancestors)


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
    """使用同目录独占临时文件 + fsync + 退避 os.replace 原子写入字节，拒绝目标及祖先符号链接/重解析点。"""
    target = target_path if isinstance(target_path, Path) else Path(target_path)
    check_link = link_check or is_reparse_or_link
    target_abs = Path(os.path.abspath(str(target)))
    ancestors = _iter_ancestor_paths(target, target_abs)

    def _guard_target_and_ancestors() -> None:
        if check_link(target) or check_link(target_abs):
            raise OSError(errno.EINVAL, "拒绝通过符号链接或重解析点写入文件", str(target))
        for anc in ancestors:
            if check_link(anc):
                raise OSError(errno.EINVAL, "目标父目录或其祖先目录不得为符号链接或重解析点", str(anc))

    def _guard_existing_regular() -> None:
        if not reject_hardlink:
            return
        try:
            existing_st = target.lstat()
        except FileNotFoundError:
            return
        if not stat.S_ISREG(existing_st.st_mode) or has_unsafe_hardlink(target, existing_st.st_nlink, link_check=check_link):
            raise OSError(errno.EINVAL, "拒绝覆写非普通文件或硬链接目标", str(target))

    _guard_target_and_ancestors()
    leaf_created = not target.parent.exists()
    target.parent.mkdir(parents=True, exist_ok=True)
    if dir_mode is not None and leaf_created and os.name == "posix":
        target.parent.chmod(dir_mode)
    _guard_target_and_ancestors()
    _guard_existing_regular()

    tmp_path = target.with_name(f".{target.name}.tmp.{os.getpid()}.{uuid.uuid4().hex}")
    created = False
    open_flags = (
        os.O_CREAT
        | os.O_EXCL
        | os.O_WRONLY
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_BINARY", 0)
    )
    try:
        tmp_fd = os.open(tmp_path, open_flags, mode)
        created = True
        try:
            f_obj = os.fdopen(tmp_fd, "wb")
        except Exception:
            with contextlib.suppress(OSError):
                os.close(tmp_fd)
            raise
        with f_obj as f:
            f.write(data)
            f.flush()
            if fsync:
                try:
                    os.fsync(f.fileno())
                except OSError as exc:
                    if exc.errno not in (errno.EINVAL, errno.ENOSYS):
                        raise
        if os.name == "posix":
            os.chmod(tmp_path, mode)
        for attempt in range(6):
            _guard_target_and_ancestors()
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


_LONE_SURROGATE_RE = re.compile(r"[\ud800-\udfff]")


def sanitize_surrogates(text: str) -> str:
    """将孤立 UTF-16 代理码点替换为 U+FFFD，防止严格 UTF-8 编码抛出 UnicodeEncodeError。"""
    if not isinstance(text, str) or not _LONE_SURROGATE_RE.search(text):
        return text
    return _LONE_SURROGATE_RE.sub("\ufffd", text)


def atomic_write_text(
    target_path: Path,
    content: str,
    *,
    mode: int = 0o600,
    newline: str = "\n",
    fsync: bool = True,
    dir_mode: Optional[int] = None,
    reject_hardlink: bool = False,
    link_check: Optional[Callable[[Path], bool]] = None,
) -> None:
    """以 UTF-8 编码和指定换行符原子写入文本文件。"""
    safe_content = sanitize_surrogates(content)
    if newline not in ("\n", ""):
        sep = os.linesep if newline is None else newline
        encoded = safe_content.replace("\r\n", "\n").replace("\n", sep).encode("utf-8")
    else:
        encoded = safe_content.encode("utf-8")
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
    """以 UTF-8 与尾换行原子写入 JSON 文件。"""
    payload = sanitize_surrogates(json.dumps(data, ensure_ascii=False, indent=indent) + "\n").encode("utf-8")
    atomic_write_bytes(
        target_path,
        payload,
        mode=mode,
        fsync=fsync,
        dir_mode=dir_mode,
        reject_hardlink=reject_hardlink,
        link_check=link_check,
    )


def _expand_windows_short_path(raw: str) -> str:
    """在 Windows 下经 GetLongPathNameW 展开已有祖先段的 8.3 短名称（链接检查由上层原语独立执行）；缺失尾段原样拼接。"""
    if os.name != "nt":
        return os.path.abspath(raw)
    s = str(raw)
    if s.upper().startswith("\\\\?\\VOLUME{"):
        return s
    if s.startswith("\\\\?\\UNC\\"):
        s = "\\\\" + s[8:]
    elif s.startswith("\\\\?\\") and len(s) >= 6 and s[5] == ":":
        s = s[4:]
    abs_raw = os.path.abspath(s)
    if abs_raw.upper().startswith("\\\\?\\VOLUME{"):
        return abs_raw
    try:
        import ctypes
        from ctypes import wintypes

        get_long = ctypes.windll.kernel32.GetLongPathNameW
        get_long.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD]
        get_long.restype = wintypes.DWORD
    except (AttributeError, ImportError, OSError):
        return abs_raw

    cur = Path(abs_raw)
    tail: List[str] = []
    while True:
        cur_str = str(cur)
        if cur_str.startswith("\\\\?\\"):
            query = cur_str
        elif cur_str.startswith("\\\\"):
            query = "\\\\?\\UNC\\" + cur_str[2:]
        else:
            query = "\\\\?\\" + cur_str
        try:
            needed = get_long(query, None, 0)
            if needed > 0:
                buf = ctypes.create_unicode_buffer(needed + 1)
                written = get_long(query, buf, needed + 1)
                if 0 < written <= needed:
                    val = buf.value
                    if val.startswith("\\\\?\\UNC\\"):
                        val = "\\\\" + val[8:]
                    elif val.startswith("\\\\?\\") and len(val) >= 6 and val[5] == ":":
                        val = val[4:]
                    expanded = Path(val)
                    for seg in reversed(tail):
                        expanded = expanded / seg
                    return str(expanded)
        except OSError:
            pass
        parent = cur.parent
        if parent == cur or not cur.name:
            break
        tail.append(cur.name)
        cur = parent
    return abs_raw


def _normalize_windows_lock_key(path: Path) -> str:
    """规范化 Windows 锁路径（剥离盘符/UNC 的 \\\\?\\ 前缀、保留 Volume GUID、展开 8.3 短路径并折叠大小写）。"""
    raw = str(path)
    if raw.upper().startswith("\\\\?\\VOLUME{"):
        return os.path.normcase(raw)
    if raw.startswith("\\\\?\\UNC\\"):
        raw = "\\\\" + raw[8:]
    elif raw.startswith("\\\\?\\") and len(raw) >= 6 and raw[5] == ":":
        raw = raw[4:]
    return os.path.normcase(_expand_windows_short_path(raw))


def resolve_local_lock_root() -> Optional[Path]:
    """在 Windows 下返回不受云盘同步影响的本机锁目录（%LOCALAPPDATA%/user-guard/locks）；非 Windows 返回 None。"""
    if os.name != "nt":
        return None
    raw_local = os.environ.get("LOCALAPPDATA", "").strip()
    if raw_local:
        cand = Path(raw_local)
        if cand.is_absolute():
            return cand / "user-guard" / "locks"
        return None
    try:
        fallback = Path.home() / "AppData" / "Local"
        if fallback.is_absolute():
            return fallback / "user-guard" / "locks"
    except OSError:
        pass
    return None


def is_cloud_sync_sensitive_lock_path(path: Path) -> bool:
    """判断 Windows 路径是否位于云盘同步目录树（含 .tmp.driveupload/.tmp.drivedownload）或四端用户配置目录下。"""
    if os.name != "nt":
        return False
    norm_target = _normalize_windows_lock_key(path)
    path_abs = Path(norm_target)
    local_root = resolve_local_lock_root()
    if local_root is not None:
        norm_local = _normalize_windows_lock_key(local_root)
        if norm_target == norm_local or norm_target.startswith(norm_local + os.sep):
            return False
    try:
        home_abs = Path(os.path.abspath(str(Path.home())))
        for dotdir in _WINDOWS_CLIENT_DOTDIRS:
            root_cand = _normalize_windows_lock_key(home_abs / dotdir)
            if norm_target == root_cand or norm_target.startswith(root_cand + os.sep):
                return True
    except OSError:
        pass
    for anc in (path_abs, *path_abs.parents):
        try:
            if anc.is_dir() and any((anc / marker).exists() for marker in _CLOUD_SYNC_MARKERS):
                return True
        except OSError:
            continue
    return False


def resolve_effective_lock_path(lock_path: Path) -> Path:
    """将 Windows 下云盘同步或客户端配置目录内的 .lock 锚点确定性映射到 %LOCALAPPDATA%/user-guard/locks/，其余路径原样返回。"""
    path = lock_path if isinstance(lock_path, Path) else Path(lock_path)
    if os.name != "nt":
        return path
    norm_key = _normalize_windows_lock_key(path)
    if not is_cloud_sync_sensitive_lock_path(Path(norm_key)):
        return path
    local_root = resolve_local_lock_root()
    if local_root is None:
        raise OSError(errno.EINVAL, "无法解析 Windows 本机非同步锁根目录 LOCALAPPDATA", str(path))
    digest = hashlib.sha256(norm_key.encode("utf-8")).hexdigest()[:32]
    return local_root / f".{digest}.lock"


@contextlib.contextmanager
def advisory_file_lock(
    lock_path: Path,
    *,
    timeout_sec: float = 1.5,
    error_message: str = "未取得文件锁，本次未更新状态",
    dir_mode: Optional[int] = None,
    write_token: bool = True,
    link_check: Optional[Callable[[Path], bool]] = None,
) -> Iterator[None]:
    """跨平台 msvcrt.locking / fcntl.flock 独占锁上下文管理器；含链接/硬链接校验、锁后锚点复核与安全解锁关闭。"""
    req_path = lock_path if isinstance(lock_path, Path) else Path(lock_path)
    check_link = link_check or is_reparse_or_link
    req_abs = Path(os.path.abspath(str(req_path)))
    req_ancestors = _iter_ancestor_paths(req_path, req_abs)

    def _guard_ancestors(target_ancestors: Tuple[Path, ...]) -> None:
        for anc in target_ancestors:
            if check_link(anc):
                raise OSError(errno.EINVAL, "锁目录或其祖先目录不得为符号链接或重解析点", str(anc))

    _guard_ancestors(req_ancestors)
    if check_link(req_path) or check_link(req_abs):
        raise OSError(errno.EINVAL, "锁文件不得为符号链接或重解析点", str(req_path))
    req_leaf_created = not req_path.parent.exists()
    req_path.parent.mkdir(parents=True, exist_ok=True)
    if dir_mode is not None and req_leaf_created and os.name == "posix":
        req_path.parent.chmod(dir_mode)
    _guard_ancestors(req_ancestors)

    path = resolve_effective_lock_path(req_path)
    path_abs = Path(os.path.abspath(str(path)))
    ancestors = req_ancestors if path == req_path else _iter_ancestor_paths(path, path_abs)

    def _guard_lock_ancestors() -> None:
        _guard_ancestors(req_ancestors)
        if ancestors is not req_ancestors:
            _guard_ancestors(ancestors)

    if path != req_path:
        _guard_lock_ancestors()
        path.parent.mkdir(parents=True, exist_ok=True)
        _guard_lock_ancestors()

    t_val = float(timeout_sec)
    if not math.isfinite(t_val) or t_val < 0.0:
        t_val = 0.0
    deadline = time.monotonic() + t_val
    token = uuid.uuid4().hex.encode("ascii")
    fd = -1
    locked = False
    lock_busy_errnos = (
        errno.EACCES,
        errno.EAGAIN,
        getattr(errno, "EWOULDBLOCK", errno.EAGAIN),
        errno.EDEADLK,
    )

    def _unlock_and_close_current() -> None:
        nonlocal fd, locked
        _unlock_and_close_fd(fd, locked)
        fd = -1
        locked = False

    try:
        while True:
            _guard_lock_ancestors()
            if check_link(path) or check_link(path_abs):
                raise OSError(errno.EINVAL, "锁文件不得为符号链接或重解析点", str(path))
            try:
                fd = os.open(path, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
            except OSError as exc:
                retryable = exc.errno == errno.ENOENT or (os.name == "nt" and exc.errno == errno.EACCES)
                if retryable and time.monotonic() < deadline:
                    _REAL_SLEEP(0.005)
                    continue
                raise
            opened = os.fstat(fd)
            if not stat.S_ISREG(opened.st_mode) or opened.st_nlink > 1:
                raise OSError(errno.EINVAL, f"锁文件必须为独立普通文件 ({_lock_stat_diag('opened', opened, path, check_link)})", str(path))
            try:
                anchor = path.lstat()
            except FileNotFoundError:
                anchor = None
            if anchor is not None and (not stat.S_ISREG(anchor.st_mode) or check_link(path) or anchor.st_nlink > 1):
                raise OSError(errno.EINVAL, f"锁文件必须为独立普通文件 ({_lock_stat_diag('anchor_pre', anchor, path, check_link)})", str(path))
            if anchor is None or opened.st_nlink != 1 or (anchor.st_dev, anchor.st_ino) != (opened.st_dev, opened.st_ino):
                _unlock_and_close_current()
                if time.monotonic() >= deadline:
                    raise TimeoutError(error_message)
                _REAL_SLEEP(0.005)
                continue

            while True:
                try:
                    if os.name == "nt":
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
                or check_link(path)
                or opened_after.st_nlink > 1
                or anchor_after.st_nlink > 1
            ):
                raise OSError(
                    errno.EINVAL,
                    f"锁文件必须为独立普通文件 ({_lock_stat_diag('anchor_post', anchor_after, path, check_link)}, opened_nlink={opened_after.st_nlink})",
                    str(path),
                )
            if (
                anchor_after is None
                or opened_after.st_nlink != 1
                or (anchor_after.st_dev, anchor_after.st_ino) != (opened_after.st_dev, opened_after.st_ino)
            ):
                _unlock_and_close_current()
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
                # 清理锁内元数据失败也要关闭描述符，且不能遮盖事务本身的异常。
                with contextlib.suppress(OSError):
                    os.lseek(fd, 1, os.SEEK_SET)
                    if os.read(fd, len(token)) == token:
                        os.ftruncate(fd, 1)
    finally:
        _unlock_and_close_fd(fd, locked)


def try_unlink_unheld_lock(
    lock_path: Path,
    *,
    link_check: Optional[Callable[[Path], bool]] = None,
) -> bool:
    """仅在确认无进程持有文件锁时删除陈旧 .lock 锚点，避免与活跃会话发生竞态。"""
    raw_path = lock_path if isinstance(lock_path, Path) else Path(lock_path)
    check_link = link_check or is_reparse_or_link
    try:
        path = resolve_effective_lock_path(raw_path)
    except OSError:
        return False
    for anc in (*reversed(path.parents), path):
        if os.path.lexists(anc) and check_link(anc):
            return False
    fd = -1
    locked = False
    st = None
    verified = False
    try:
        fd = os.open(path, os.O_RDWR | getattr(os, "O_NOFOLLOW", 0))
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
            return False
        if os.name == "nt":
            import msvcrt

            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            locked = True
            cur_st = path.lstat()
            if (
                not stat.S_ISREG(cur_st.st_mode)
                or check_link(path)
                or cur_st.st_nlink != 1
                or (cur_st.st_dev, cur_st.st_ino) != (st.st_dev, st.st_ino)
            ):
                return False
            verified = True
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            locked = True
            cur_st = path.lstat()
            if (
                not stat.S_ISREG(cur_st.st_mode)
                or check_link(path)
                or cur_st.st_nlink != 1
                or (cur_st.st_dev, cur_st.st_ino) != (st.st_dev, st.st_ino)
            ):
                return False
            path.unlink()
            return True
    except OSError:
        return False
    finally:
        _unlock_and_close_fd(fd, locked)
    if os.name == "nt" and locked and verified and st is not None:
        try:
            cur_st = path.lstat()
            if (
                stat.S_ISREG(cur_st.st_mode)
                and not check_link(path)
                and cur_st.st_nlink == 1
                and (cur_st.st_dev, cur_st.st_ino) == (st.st_dev, st.st_ino)
            ):
                path.unlink()
                return True
        except OSError:
            return False
    return False


def iter_jsonl_lf_lines(raw_bytes: Union[bytes, bytearray, memoryview]) -> Iterator[bytes]:
    """严格按 0x0A (LF) 对 JSONL 原始字节分帧并剥离行尾 CR，绝不被 U+0085/U+2028/U+2029/裸 CR 劈行。"""
    if isinstance(raw_bytes, memoryview):
        buf = raw_bytes.tobytes()
    else:
        buf = bytes(raw_bytes) if not isinstance(raw_bytes, (bytes, bytearray)) else raw_bytes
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
        yield bytes(line) if isinstance(line, bytearray) else line


def decode_jsonl_line(raw: bytes) -> str:
    """只去掉行首 BOM；严格解码，避免把坏字节替换后误报为完整原话。"""
    return raw.decode("utf-8-sig").strip()


def read_bounded_first_line(
    path: Path, max_bytes: int = CODEX_META_MAX_LINE_BYTES
) -> Tuple[bytes, bool]:
    """有界流式按块读取文件首行至首个 LF (0x0A)，返回 (first_line_bytes, exceeded_limit)。"""
    chunks: List[bytes] = []
    total = 0
    with open(path, "rb") as f:
        while total <= max_bytes:
            need = min(CODEX_META_HEAD_BYTES, max_bytes - total + 1)
            buf = f.read(need)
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
    """递归深合并两个字典（不修改输入）；可跳过受保护顶层/嵌套键并阻止非字典覆盖关键字典节。"""
    merged: Dict[str, Any] = copy.deepcopy(base) if isinstance(base, dict) else {}
    if not isinstance(override, dict):
        return merged
    for key, value in override.items():
        if key in skip_keys:
            continue
        if isinstance(merged.get(key), dict):
            if isinstance(value, dict):
                merged[key] = deep_merge_dict(
                    merged[key],
                    value,
                    skip_keys=skip_keys,
                    protected_dict_keys=protected_dict_keys,
                )
            elif key in protected_dict_keys:
                continue
            else:
                merged[key] = copy.deepcopy(value)
        else:
            merged[key] = copy.deepcopy(value)
    return merged


def _is_pos_finite_num(raw: Any) -> bool:
    return (
        isinstance(raw, (int, float))
        and not isinstance(raw, bool)
        and math.isfinite(float(raw))
        and float(raw) > 0
    )


def _clamp_tighten(mv: Any, bv: Any, floor_val: Union[int, float]) -> Any:
    """只紧不松钳制：上限不得超过 bv，且当 bv 低于 floor_val 时绝不抬高上限。"""
    return min(bv, max(min(floor_val, bv), mv))


def _clamp_hook_safety_node(base_node: Dict[str, Any], merged_node: Dict[str, Any]) -> None:
    for key, base_val in base_node.items():
        if key == "hook_safety" and isinstance(base_val, dict):
            merged_hs = merged_node.get(key)
            if not isinstance(merged_hs, dict):
                merged_node[key] = copy.deepcopy(base_val)
                continue
            for bound_key, floor_val in HOOK_SAFETY_FLOORS:
                if bound_key not in base_val:
                    continue
                bv = base_val.get(bound_key)
                mv = merged_hs.get(bound_key)
                if isinstance(bv, (int, float)) and not isinstance(bv, bool) and math.isfinite(float(bv)):
                    if _is_pos_finite_num(mv):
                        merged_hs[bound_key] = _clamp_tighten(mv, bv, floor_val)
                    else:
                        merged_hs[bound_key] = bv

            raw_base_wall = base_val.get("wall_timeout_sec")
            base_wall = raw_base_wall if _is_pos_finite_num(raw_base_wall) else None
            base_ev = (
                base_val.get("event_wall_timeout_sec")
                if isinstance(base_val.get("event_wall_timeout_sec"), dict)
                else None
            )
            if base_ev is not None or "event_wall_timeout_sec" in merged_hs:
                merged_ev = merged_hs.get("event_wall_timeout_sec")
                if not isinstance(merged_ev, dict):
                    if base_ev is not None:
                        merged_hs["event_wall_timeout_sec"] = copy.deepcopy(base_ev)
                    else:
                        merged_hs.pop("event_wall_timeout_sec", None)
                else:
                    for ev_k in list(merged_ev.keys()):
                        mv = merged_ev.get(ev_k)
                        has_base_ev = base_ev is not None and ev_k in base_ev
                        bv = base_ev.get(ev_k) if has_base_ev else None
                        default_ev_cap = DEFAULT_EVENT_WALL_TIMEOUTS.get(ev_k)
                        if has_base_ev and _is_pos_finite_num(bv):
                            if _is_pos_finite_num(mv):
                                merged_ev[ev_k] = _clamp_tighten(mv, bv, HOOK_SAFETY_EVENT_WALL_FLOOR)
                            else:
                                merged_ev[ev_k] = bv
                        elif base_wall is not None:
                            ev_cap = min(base_wall, default_ev_cap) if default_ev_cap is not None else base_wall
                            if _is_pos_finite_num(mv):
                                merged_ev[ev_k] = _clamp_tighten(mv, ev_cap, HOOK_SAFETY_EVENT_WALL_FLOOR)
                            elif has_base_ev:
                                merged_ev[ev_k] = bv
                            else:
                                merged_ev.pop(ev_k, None)
                        elif default_ev_cap is not None:
                            if _is_pos_finite_num(mv):
                                merged_ev[ev_k] = _clamp_tighten(mv, default_ev_cap, HOOK_SAFETY_EVENT_WALL_FLOOR)
                            elif has_base_ev:
                                merged_ev[ev_k] = bv
                            else:
                                merged_ev.pop(ev_k, None)
                        else:
                            if _is_pos_finite_num(mv):
                                merged_ev[ev_k] = max(HOOK_SAFETY_EVENT_WALL_FLOOR, mv)
                            elif has_base_ev:
                                merged_ev[ev_k] = bv
                            else:
                                merged_ev.pop(ev_k, None)
                    if base_ev is not None:
                        for ev_k, bv in base_ev.items():
                            if ev_k not in merged_ev:
                                merged_ev[ev_k] = copy.deepcopy(bv)
        elif isinstance(base_val, dict) and isinstance(merged_node.get(key), dict):
            _clamp_hook_safety_node(base_val, merged_node[key])


def clamp_hook_safety(base_cfg: Dict[str, Any], merged_cfg: Dict[str, Any]) -> Dict[str, Any]:
    """按上限只紧不松原则收紧合并结果中所有层级（含顶层与嵌套）的 hook_safety 数值。"""
    result = copy.deepcopy(merged_cfg) if isinstance(merged_cfg, dict) else {}
    if isinstance(base_cfg, dict):
        _clamp_hook_safety_node(base_cfg, result)
    return result


def merge_profile_overlay(
    base: Dict[str, Any],
    overlay: Dict[str, Any],
    *,
    clamp_safety: bool = True,
) -> Dict[str, Any]:
    """合并本机私有覆盖层 fleet_profile.local.json：忽略 schema_version、保护关键字典节并按需收紧 hook_safety。"""
    merged = deep_merge_dict(
        base,
        overlay,
        skip_keys=("schema_version",),
        protected_dict_keys=PROTECTED_PROFILE_DICT_KEYS,
    )
    if clamp_safety:
        merged = clamp_hook_safety(base, merged)
    return merged


def _valid_base_schema_version(doc: Any, *, require_base_schema_version: bool) -> bool:
    if not isinstance(doc, dict):
        return False
    if "schema_version" not in doc:
        return not require_base_schema_version
    sv = doc.get("schema_version")
    return type(sv) is int and sv == 1


def try_load_profile_with_local(
    profile_path: Path,
    *,
    require_base_schema_version: bool = False,
    clamp_safety: bool = True,
    local_path: Optional[Path] = None,
    allow_sibling_local: bool = True,
    link_check: Optional[Callable[[Path], bool]] = None,
) -> Optional[Dict[str, Any]]:
    """读取 fleet_profile.json 并按需叠加 fleet_profile.local.json；文件缺失、为链接或基础校验失败时返回 None。"""
    cand = profile_path if isinstance(profile_path, Path) else Path(profile_path)
    check_link = link_check or is_reparse_or_link
    try:
        if check_link(cand) or not cand.is_file():
            return None
        doc = json.loads(cand.read_text(encoding="utf-8-sig"))
        if not _valid_base_schema_version(doc, require_base_schema_version=require_base_schema_version):
            return None
        local_cand: Optional[Path] = local_path
        if local_cand is None:
            env_local = os.environ.get("CAE_FLEET_PROFILE_LOCAL", "").strip()
            if env_local:
                local_cand = Path(env_local).expanduser()
            elif allow_sibling_local:
                local_cand = cand.with_name("fleet_profile.local.json")
        if local_cand is not None and local_cand.is_file() and not check_link(local_cand):
            try:
                local_doc = json.loads(local_cand.read_text(encoding="utf-8-sig"))
                if isinstance(local_doc, dict):
                    doc = merge_profile_overlay(doc, local_doc, clamp_safety=clamp_safety)
            except (OSError, UnicodeError, ValueError, RecursionError):
                pass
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
    """读取 fleet_profile.json 并叠加 fleet_profile.local.json；不可用时安全返回空字典。"""
    doc = try_load_profile_with_local(
        profile_path,
        require_base_schema_version=require_base_schema_version,
        clamp_safety=clamp_safety,
        local_path=local_path,
        allow_sibling_local=allow_sibling_local,
        link_check=link_check,
    )
    return doc if doc is not None else {}
