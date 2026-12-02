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
import json
import math
import os
import stat
import time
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


def sorted_posix_paths(paths: Iterable[Path], root: Path) -> List[Path]:
    """按相对 POSIX 路径的 UTF-8 字节序确定性排序，消除 WindowsPath 大小写不敏感与 PosixPath ASCII 排序差异。"""
    root_path = root if isinstance(root, Path) else Path(root)
    return sorted(
        (p if isinstance(p, Path) else Path(p) for p in paths),
        key=lambda p: p.relative_to(root_path).as_posix().encode("utf-8"),
    )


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
        if not stat.S_ISREG(existing_st.st_mode) or existing_st.st_nlink > 1:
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
    newline: str = "\n",
    fsync: bool = True,
    dir_mode: Optional[int] = None,
    reject_hardlink: bool = False,
    link_check: Optional[Callable[[Path], bool]] = None,
) -> None:
    """以 UTF-8 编码和指定换行符原子写入文本文件。"""
    if newline not in ("\n", ""):
        sep = os.linesep if newline is None else newline
        encoded = content.replace("\r\n", "\n").replace("\n", sep).encode("utf-8")
    else:
        encoded = content.encode("utf-8")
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
    payload = (json.dumps(data, ensure_ascii=False, indent=indent) + "\n").encode("utf-8")
    atomic_write_bytes(
        target_path,
        payload,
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
    timeout_sec: float = 1.5,
    error_message: str = "未取得文件锁，本次未更新状态",
    dir_mode: Optional[int] = None,
    write_token: bool = True,
    link_check: Optional[Callable[[Path], bool]] = None,
) -> Iterator[None]:
    """跨平台 msvcrt.locking / fcntl.flock 独占锁上下文管理器；含链接/硬链接校验、锁后锚点复核与安全解锁关闭。"""
    path = lock_path if isinstance(lock_path, Path) else Path(lock_path)
    check_link = link_check or is_reparse_or_link
    path_abs = Path(os.path.abspath(str(path)))
    ancestors = _iter_ancestor_paths(path, path_abs)

    def _guard_lock_ancestors() -> None:
        for anc in ancestors:
            if check_link(anc):
                raise OSError(errno.EINVAL, "锁目录或其祖先目录不得为符号链接或重解析点", str(anc))

    _guard_lock_ancestors()
    leaf_created = not path.parent.exists()
    path.parent.mkdir(parents=True, exist_ok=True)
    if dir_mode is not None and leaf_created and os.name == "posix":
        path.parent.chmod(dir_mode)
    _guard_lock_ancestors()

    deadline = time.monotonic() + float(timeout_sec)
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
                    time.sleep(0.005)
                    continue
                raise
            opened = os.fstat(fd)
            if not stat.S_ISREG(opened.st_mode) or opened.st_nlink > 1:
                raise OSError(errno.EINVAL, "锁文件必须为独立普通文件", str(path))
            try:
                anchor = path.lstat()
            except FileNotFoundError:
                anchor = None
            if anchor is not None and (not stat.S_ISREG(anchor.st_mode) or check_link(path) or anchor.st_nlink > 1):
                raise OSError(errno.EINVAL, "锁文件必须为独立普通文件", str(path))
            if anchor is None or opened.st_nlink != 1 or (anchor.st_dev, anchor.st_ino) != (opened.st_dev, opened.st_ino):
                _unlock_and_close_current()
                if time.monotonic() >= deadline:
                    raise TimeoutError(error_message)
                time.sleep(0.005)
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
                    time.sleep(0.005)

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
                raise OSError(errno.EINVAL, "锁文件必须为独立普通文件", str(path))
            if (
                anchor_after is None
                or opened_after.st_nlink != 1
                or (anchor_after.st_dev, anchor_after.st_ino) != (opened_after.st_dev, opened_after.st_ino)
            ):
                _unlock_and_close_current()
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
    path = lock_path if isinstance(lock_path, Path) else Path(lock_path)
    check_link = link_check or is_reparse_or_link
    if check_link(path):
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
