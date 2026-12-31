# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""L0 底层安全原语与跨模块单源常量模块（Python 3.14 标准库）。"""

from __future__ import annotations

import argparse, contextlib, copy, datetime, errno, hashlib, json, os, re, stat, sys, time, unicodedata, uuid
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterator
from urllib.parse import unquote

if TYPE_CHECKING:
    import sqlite3

sys.dont_write_bytecode = True

CODEX_META_HEAD_BYTES = 65536
CODEX_META_MAX_LINE_BYTES = 8 * 1024 * 1024

ON_STOP_CLI_ARGS: tuple[str, ...] = ("on-stop", "--client", "--session-id", "--cwd", "--transcript-path")
PEER_EXIT_CODES: frozenset[int] = frozenset({0, 1, 2, 3, 4, 5, 124, 130})
SUBAGENT_RECEIPT_KEYS: tuple[str, ...] = (
    "schema_version", "client", "model", "preset", "status", "verdict",
    "review_decision_token", "compaction_detected", "peak_input_tokens",
    "exit_code", "process_exit_code", "error_code",
)


class SnapshotConsistencyError(ValueError):
    """SQLite 只读快照在有界退避重试后仍检测到并发撕裂或完整性校验失败。"""


_WIN_SAFE_NONLINK_REPARSE_TAGS = frozenset({
    0x80000013, 0x80000017, *(0x9000001A | (i << 12) for i in range(16)),
})
_WIN_RESERVED_DEVICE_NAMES: frozenset[str] = frozenset({
    "CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$", "CLOCK$",
    *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10)),
    "COM\xb9", "COM\xb2", "COM\xb3", "LPT\xb9", "LPT\xb2", "LPT\xb3",
})

_CLOUD_SYNC_MARKERS = (".tmp.driveupload", ".tmp.drivedownload")
_WIN_EXT_DRIVE_RE = re.compile(r"^\\\\\?\\([A-Za-z]:\\[^/]*)$")
_WIN_DRIVE_ABS_RE = re.compile(r"^[A-Za-z]:[\\/]")
_WIN_NORMAL_DRIVE_RE = re.compile(r"^[A-Za-z]:\\")
_STRICT_SEMVER_RE = re.compile(
    r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?$"
)


def is_safe_path_string(raw_path: str | Path) -> bool:
    """词法校验路径字符串：拦截空串、控制字符、上级跳转、非盘符冒号、设备与 UNC 前缀、尾点尾空格及保留设备名。"""
    if isinstance(raw_path, str):
        s = raw_path
    elif isinstance(raw_path, os.PathLike):
        try:
            fsp = os.fspath(raw_path)
        except TypeError:
            return False
        if not isinstance(fsp, str):
            return False
        s = fsp
    else:
        return False
    if not s or any(ord(ch) < 32 or ord(ch) == 127 for ch in s):
        return False
    body = s
    if s.startswith("\\\\?\\"):
        m_ext = _WIN_EXT_DRIVE_RE.match(s)
        if not m_ext:
            return False
        body = m_ext.group(1)
    elif s.startswith("\\??\\"):
        return False
    if len(body) >= 2 and body[0] in ("\\", "/") and body[1] in ("\\", "/"):
        return False
    if ":" in body:
        if not (len(body) >= 3 and body[0].isascii() and body[0].isalpha()
                and body[1] == ":" and body[2] in ("\\", "/") and ":" not in body[2:]):
            return False
        rest = body[3:]
    else:
        rest = body

    for seg in re.split(r"[\\/]+", rest):
        if not seg:
            continue
        if seg == "..":
            return False
        if seg == ".":
            continue
        if seg.endswith(".") or seg.endswith(" "):
            return False
        stem = seg.rstrip(". ").split(".", 1)[0].rstrip(". ").upper()
        if stem in _WIN_RESERVED_DEVICE_NAMES:
            return False
    return True


def strip_win_extended_drive(path: Path) -> Path:
    r"""仅剥离 Windows 标准盘符绝对路径上的 \\?\ 扩展前缀；其余路径（含 \??\、驱动器相对路径、UNC 与 ..）原样返回并交由 is_safe_local_path 拦截。"""
    if os.name != "nt":
        return path
    raw = str(path)
    if raw.startswith("\\\\?\\") and (m := _WIN_EXT_DRIVE_RE.match(raw)) and is_safe_path_string(raw):
        stripped = Path(m.group(1))
        if ".." not in stripped.parts:
            return stripped
    return path


def win_fs_path(path: Path) -> Path:
    """在 Windows 下对已校验安全的本地盘符绝对路径统一附加扩展前缀。"""
    p = strip_win_extended_drive(Path(path))
    if os.name != "nt":
        return p
    raw = str(p)
    if not is_safe_path_string(raw) or raw.startswith(("//", "\\\\")) or ".." in p.parts:
        return p
    if _WIN_DRIVE_ABS_RE.match(raw):
        norm = os.path.normpath(raw)
        if _WIN_NORMAL_DRIVE_RE.match(norm) and is_safe_path_string(norm) and ".." not in Path(norm).parts:
            return Path("\\\\?\\" + norm)
    return p


def ensure_utf8_stdio() -> None:
    """将可重配置的标准流设为 UTF-8。"""
    for name in ("stdin", "stdout", "stderr"):
        stream = getattr(sys, name, None)
        if stream is not None and hasattr(stream, "reconfigure"):
            with contextlib.suppress(OSError, ValueError):
                stream.reconfigure(encoding="utf-8", errors="replace")


def sanitize_surrogates(text: str) -> str:
    """替换孤立 UTF-16 代理项。"""
    if not isinstance(text, str):
        return str(text)
    try:
        text.encode("utf-8")
        return text
    except UnicodeEncodeError:
        return text.encode("utf-8", errors="replace").decode("utf-8")


def _posix_sim_win_drive_candidates(clean: Path) -> tuple[Path, ...]:
    raw_s = str(clean)
    p1, p2 = Path(os.path.abspath(raw_s)), Path(os.path.abspath(raw_s.replace("\\", "/")))
    return (p1,) if p1 == p2 else (p1, p2)


def _is_safe_posix_sim_win_drive(exp: Path, *, check_cwd_ancestors: bool) -> bool:
    cwd_p = Path(os.path.abspath(os.getcwd()))
    if not is_safe_path_string(cwd_p) or str(cwd_p).startswith(("//", "\\\\")) or ".." in cwd_p.parts:
        return False
    if check_cwd_ancestors:
        for anc in (*reversed(cwd_p.parents), cwd_p):
            try:
                st_anc = anc.lstat()
            except OSError:
                return False
            if stat.S_ISLNK(st_anc.st_mode) or not stat.S_ISDIR(st_anc.st_mode):
                return False
    for abs_p in _posix_sim_win_drive_candidates(exp):
        if str(abs_p).startswith(("//", "\\\\")) or ".." in abs_p.parts or not abs_p.is_relative_to(cwd_p):
            return False
        for part in (*reversed(abs_p.parents), abs_p):
            if part == cwd_p or cwd_p not in part.parents:
                continue
            if os.path.lexists(part):
                return False
            try:
                part.lstat()
            except FileNotFoundError:
                continue
            except OSError:
                return False
            return False
    return True


def is_reparse_or_link(path: Path) -> bool:
    """判定路径是否为符号链接、目录联接或未知重解析点。"""
    if not is_safe_path_string(path):
        return True
    try:
        raw_clean = strip_win_extended_drive(Path(path)).expanduser()
        if not is_safe_path_string(raw_clean) or ".." in raw_clean.parts:
            return True
        if os.name != "nt" and _WIN_DRIVE_ABS_RE.match(str(raw_clean)):
            return not _is_safe_posix_sim_win_drive(raw_clean, check_cwd_ancestors=False)
        clean = raw_clean.absolute()
        if not is_safe_path_string(clean):
            return True
        st = win_fs_path(clean).lstat()
    except FileNotFoundError:
        return False
    except OSError:
        return True
    if stat.S_ISLNK(st.st_mode):
        return True
    if getattr(st, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400):
        tag = getattr(st, "st_reparse_tag", None)
        if not isinstance(tag, int) or isinstance(tag, bool) or tag not in _WIN_SAFE_NONLINK_REPARSE_TAGS:
            return True
    return False


def is_safe_local_path(path: Path) -> bool:
    """确认路径词法安全、非远程 UNC、无上级跳转且祖先链与自身无链接或未知重解析点。"""
    if not is_safe_path_string(path):
        return False
    try:
        clean = strip_win_extended_drive(Path(path))
        if not is_safe_path_string(clean) or ".." in clean.parts:
            return False
        exp = clean.expanduser()
        if os.name != "nt" and _WIN_DRIVE_ABS_RE.match(str(exp)):
            return _is_safe_posix_sim_win_drive(exp, check_cwd_ancestors=True)
        p = exp.absolute()
        raw = str(p)
        if not is_safe_path_string(raw) or raw.startswith(("//", "\\\\")) or ".." in p.parts:
            return False
        return not any(is_reparse_or_link(part) for part in (*reversed(p.parents), p))
    except (OSError, RuntimeError, ValueError):
        return False


def _is_posix_drvfs_path(path: Path) -> bool:
    parts = path.parts
    return (os.name != "nt" and len(parts) >= 3 and parts[0] == "/" and parts[1] == "mnt"
            and len(parts[2]) == 1 and parts[2].isascii() and parts[2].isalpha())


def _ensure_safe_parent(path: Path, dir_mode: int | None = None) -> Path:
    if not is_safe_path_string(path):
        raise ValueError(f"拒绝不安全的路径: {path}")
    clean = strip_win_extended_drive(Path(path))
    target = clean.expanduser().absolute()
    if (not is_safe_path_string(clean) or not is_safe_path_string(target) or ".." in clean.parts
            or str(target).startswith(("//", "\\\\")) or ".." in target.parts):
        raise ValueError(f"拒绝不安全的路径: {path}")
    for ancestor in reversed(target.parents):
        if is_reparse_or_link(ancestor):
            raise ValueError(f"父目录链路包含链接或重解析点: {ancestor}")
    parent = target.parent
    if parent:
        fs_parent = win_fs_path(parent)
        if not os.path.lexists(fs_parent):
            if dir_mode is not None and os.name != "nt":
                missing: list[Path] = []
                cur = parent
                while cur != cur.parent and not os.path.lexists(win_fs_path(cur)):
                    missing.append(cur)
                    cur = cur.parent
                cur_uid = os.getuid() if hasattr(os, "getuid") else None
                for created in reversed(missing):
                    fs_created = win_fs_path(created)
                    with contextlib.suppress(FileExistsError):
                        os.mkdir(fs_created, dir_mode)
                    st_c = fs_created.lstat()
                    if stat.S_ISLNK(st_c.st_mode) or is_reparse_or_link(created):
                        raise ValueError(f"父目录为链接或重解析点: {created}")
                    if not stat.S_ISDIR(st_c.st_mode):
                        raise ValueError(f"父路径不是目录: {created}")
                    if cur_uid is not None and st_c.st_uid != cur_uid:
                        raise ValueError(f"私有父目录归属不符: {created}")
                    if not _is_posix_drvfs_path(created):
                        with contextlib.suppress(OSError):
                            os.chmod(fs_created, dir_mode)
                        if (dir_mode & 0o077) == 0 and (fs_created.lstat().st_mode & 0o077) != 0:
                            raise ValueError(f"私有父目录权限过宽: {created}")
            else:
                fs_parent.mkdir(parents=True, exist_ok=True)
        if is_reparse_or_link(parent):
            raise ValueError(f"父目录为链接或重解析点: {parent}")
        if dir_mode is not None and os.name != "nt" and hasattr(os, "getuid"):
            st = fs_parent.lstat()
            if not stat.S_ISDIR(st.st_mode):
                raise ValueError(f"父路径不是目录: {parent}")
            if st.st_uid != os.getuid():
                raise ValueError(f"私有父目录归属不符: {parent}")
            if (dir_mode & 0o077) == 0 and (st.st_mode & 0o077) != 0 and not _is_posix_drvfs_path(parent):
                sticky_container = False
                if parent.parent != parent:
                    with contextlib.suppress(OSError):
                        sticky_container = bool(parent.parent.lstat().st_mode & stat.S_ISVTX)
                if (st.st_mode & 0o022) != 0 or sticky_container:
                    raise ValueError(f"私有父目录权限过宽: {parent}")
                with contextlib.suppress(OSError):
                    os.chmod(parent, dir_mode)
                if (fs_parent.lstat().st_mode & 0o077) != 0:
                    raise ValueError(f"私有父目录权限过宽: {parent}")
    return target


def _valid_regular_nlink(st: os.stat_result, *, allow_zero_nlink: bool) -> bool:
    return stat.S_ISREG(st.st_mode) and (st.st_nlink == 1 or (allow_zero_nlink and st.st_nlink == 0 and bool(st.st_ino)))


def read_bounded_bytes(path: Path, limit: int = CODEX_META_MAX_LINE_BYTES, *, allow_zero_nlink: bool = False) -> bytes:
    """有界读取独立普通文件并核验读取前后文件身份不变。"""
    if type(limit) is not int or limit < 0:
        raise ValueError(f"读取上限非法: {limit}")
    if not is_safe_path_string(path):
        raise ValueError(f"文件路径不安全: {path}")
    clean = strip_win_extended_drive(Path(path))
    if ".." in clean.parts:
        raise ValueError(f"文件路径不安全: {path}")
    exp = clean.expanduser()
    if os.name != "nt" and _WIN_DRIVE_ABS_RE.match(str(exp)):
        if not is_safe_local_path(exp):
            raise ValueError(f"文件路径不安全: {path}")
        raise FileNotFoundError(errno.ENOENT, "POSIX 跨平台模拟 Windows 路径不对应本地文件", str(path))
    target = exp.absolute()
    if not is_safe_local_path(target):
        raise ValueError(f"文件路径不安全: {path}")
    fs_target = win_fs_path(target)
    anchor = fs_target.lstat()
    if not _valid_regular_nlink(anchor, allow_zero_nlink=allow_zero_nlink):
        raise ValueError(f"目标须为无硬链接的普通文件: {path}")
    if anchor.st_size > limit:
        raise ValueError(f"文件超出读取上限 ({limit} 字节): {path}")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(fs_target, flags), "rb") as fp:
        opened = os.fstat(fp.fileno())
        if (not os.path.samestat(opened, anchor) or opened.st_nlink != anchor.st_nlink
                or not _valid_regular_nlink(opened, allow_zero_nlink=allow_zero_nlink)):
            raise ValueError(f"读取前文件身份变化: {path}")
        raw = fp.read(limit + 1)
    if len(raw) > limit:
        raise ValueError(f"文件超出读取上限 ({limit} 字节): {path}")
    final = fs_target.lstat()
    if (not os.path.samestat(final, anchor) or final.st_nlink != anchor.st_nlink
            or not _valid_regular_nlink(final, allow_zero_nlink=allow_zero_nlink)
            or final.st_size != len(raw) or final.st_mtime_ns != anchor.st_mtime_ns):
        raise ValueError(f"文件超限或读取期间发生变化: {path}")
    return raw


def atomic_write_bytes(
    path: Path, data: bytes, *, reject_hardlink: bool = False, allow_zero_nlink: bool = False, dir_mode: int | None = None,
) -> None:
    """写入同目录唯一临时文件并原子替换目标路径。"""
    target = _ensure_safe_parent(path, dir_mode=dir_mode)
    if is_reparse_or_link(target):
        raise ValueError(f"拒绝写入链接目标: {target}")
    fs_target = win_fs_path(target)
    if reject_hardlink and fs_target.exists():
        st = fs_target.lstat()
        if not stat.S_ISREG(st.st_mode) or (st.st_nlink != 1 and not (allow_zero_nlink and st.st_nlink == 0 and st.st_ino)):
            raise ValueError(f"拒绝覆盖非普通文件或硬链接: {target}")
    fs_tmp = win_fs_path(target.with_name(f".t{uuid.uuid4().hex[:10]}"))
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    created_tmp, fd = False, None
    try:
        fd = os.open(fs_tmp, flags, 0o600 if os.name != "nt" else 0o666)
        created_tmp = True
        fp, fd = os.fdopen(fd, "wb"), None
        with fp:
            fp.write(data)
            fp.flush()
            os.fsync(fp.fileno())
        os.replace(fs_tmp, fs_target)
        created_tmp = False
    except BaseException:
        if fd is not None:
            with contextlib.suppress(OSError):
                os.close(fd)
        if created_tmp:
            with contextlib.suppress(OSError):
                fs_tmp.unlink()
        raise


def atomic_write_text(path: Path, text: str, *, reject_hardlink: bool = False, dir_mode: int | None = None) -> None:
    atomic_write_bytes(path, sanitize_surrogates(text).encode("utf-8"), reject_hardlink=reject_hardlink, dir_mode=dir_mode)


def atomic_write_json(path: Path, data: Any, *, reject_hardlink: bool = False, dir_mode: int | None = None) -> None:
    atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n", reject_hardlink=reject_hardlink, dir_mode=dir_mode)


def write_new_bytes(path: Path, data: bytes, *, dir_mode: int | None = None) -> None:
    """独占创建新文件，禁止覆盖既有目标或穿过链接。"""
    target = _ensure_safe_parent(path, dir_mode=dir_mode)
    fs_target = win_fs_path(target)
    if os.path.lexists(fs_target):
        raise FileExistsError(f"目标文件已存在: {target}")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(fs_target, flags, 0o600 if os.name != "nt" else 0o666)
    fd_owned, fp = False, None
    try:
        fp, fd_owned = os.fdopen(fd, "wb"), True
        with fp:
            fp.write(data)
            fp.flush()
    except BaseException:
        if not fd_owned:
            with contextlib.suppress(OSError):
                os.close(fd)
        elif fp is not None:
            with contextlib.suppress(OSError):
                fp.close()
        with contextlib.suppress(OSError):
            fs_target.unlink()
        raise


def _local_lock_root() -> Path:
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData/Local"))
    else:
        base = Path(os.environ.get("XDG_STATE_HOME") or (Path.home() / ".local/state"))
    return base / "cae-runtime" / "locks"


def _is_cloud_sync_path(path: Path) -> bool:
    if not is_safe_path_string(path):
        return False
    clean = strip_win_extended_drive(Path(path))
    cloud_tokens = ("google drive", "my drive", "shared drives", "我的云端硬盘", "共享云端硬盘", "onedrive", "dropbox", "icloud")
    for part in (clean.parent, *clean.parent.parents):
        if any(win_fs_path(part / marker).exists() for marker in _CLOUD_SYNC_MARKERS):
            return True
        name = part.name.casefold()
        if any(tok in name for tok in cloud_tokens):
            return True
    return False


def _resolve_longest_existing_ancestor(target: Path) -> Path:
    for anc in (*reversed(target.parents), target):
        if is_reparse_or_link(anc):
            raise ValueError(f"锁路径包含链接或重解析点: {anc}")
    tail: list[str] = []
    cur = target
    while True:
        fs_cur = win_fs_path(cur)
        if os.path.lexists(fs_cur):
            try:
                resolved_cur = strip_win_extended_drive(fs_cur.resolve(strict=True))
                if not is_safe_path_string(resolved_cur):
                    raise ValueError(f"解析后的锁祖先路径不安全: {resolved_cur}")
                for part in reversed(tail):
                    resolved_cur = resolved_cur / part
                return resolved_cur
            except FileNotFoundError:
                pass
        if cur.parent == cur:
            return target
        tail.append(cur.name)
        cur = cur.parent


def _effective_lock_path(lock_path: Path) -> Path:
    if not is_safe_path_string(lock_path):
        raise ValueError(f"拒绝不安全的路径: {lock_path}")
    clean = strip_win_extended_drive(Path(lock_path))
    if ".." in clean.parts or not is_safe_path_string(clean):
        raise ValueError(f"拒绝不安全的路径: {lock_path}")
    target = _resolve_longest_existing_ancestor(clean.expanduser().absolute())
    if _is_cloud_sync_path(target):
        key = hashlib.sha256(os.fsencode(os.path.normcase(str(target)))).hexdigest()[:24]
        local_lock = strip_win_extended_drive(_local_lock_root()).expanduser().absolute() / f"{key}.lock"
        return _resolve_longest_existing_ancestor(local_lock)
    return target


def _unlock_fd(fd: int) -> None:
    if os.name == "nt" and sys.platform == "win32":
        import msvcrt

        with contextlib.suppress(OSError):
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        with contextlib.suppress(OSError):
            fcntl.flock(fd, fcntl.LOCK_UN)


@contextlib.contextmanager
def advisory_file_lock(
    lock_path: Path, *, timeout_sec: float = 2.0, dir_mode: int | None = None, error_message: str = "未取得文件锁",
) -> Iterator[None]:
    """跨平台非阻塞轮询劝告锁（持续保留 `.lock` 锁文件，加锁后执行二次身份核对）。"""
    deadline = time.monotonic() + max(0.0, timeout_sec)
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    mode = 0o600 if os.name != "nt" else 0o666
    fd, locked = None, False
    while True:
        effective = _ensure_safe_parent(_effective_lock_path(lock_path), dir_mode=dir_mode)
        if is_reparse_or_link(effective):
            raise ValueError(f"锁文件路径为链接: {effective}")
        fs_eff = win_fs_path(effective)
        fd, locked = os.open(fs_eff, flags, mode), False
        try:
            opened_st = os.fstat(fd)
            try:
                path_st: os.stat_result | None = os.lstat(fs_eff)
            except FileNotFoundError:
                path_st = None
            if (not stat.S_ISREG(opened_st.st_mode) or opened_st.st_nlink > 1
                    or (path_st is not None and (stat.S_ISLNK(path_st.st_mode) or path_st.st_nlink > 1 or is_reparse_or_link(effective)))):
                raise ValueError(f"锁文件身份校验未通过: {effective}")
            nlink_pre_ok = (opened_st.st_nlink == 1) if os.name != "nt" else (opened_st.st_nlink <= 1)
            if path_st is None or not nlink_pre_ok or not os.path.samestat(opened_st, path_st):
                os.close(fd)
                fd = None
                if time.monotonic() >= deadline:
                    raise TimeoutError(error_message)
                time.sleep(0.01)
                continue
            if os.name == "nt" and sys.platform == "win32":
                import msvcrt

                while True:
                    os.lseek(fd, 0, os.SEEK_SET)
                    try:
                        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                        locked = True
                        break
                    except OSError as exc:
                        winerr = getattr(exc, "winerror", None)
                        is_contention = ((winerr in (33, 36)) if isinstance(winerr, int) and not isinstance(winerr, bool)
                                         else (winerr is None and exc.errno in (errno.EACCES, errno.EAGAIN, errno.EDEADLK)))
                        if not is_contention:
                            raise
                        if time.monotonic() >= deadline:
                            raise TimeoutError(error_message) from exc
                        time.sleep(0.02)
            else:
                import fcntl

                posix_contention = (errno.EACCES, errno.EAGAIN, getattr(errno, "EWOULDBLOCK", errno.EAGAIN))
                while True:
                    try:
                        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        locked = True
                        break
                    except OSError as exc:
                        if exc.errno not in posix_contention:
                            raise
                        if time.monotonic() >= deadline:
                            raise TimeoutError(error_message) from exc
                        time.sleep(0.02)
            opened_after = os.fstat(fd)
            try:
                path_after: os.stat_result | None = os.lstat(fs_eff)
            except FileNotFoundError:
                path_after = None
            if (not stat.S_ISREG(opened_after.st_mode) or opened_after.st_nlink > 1
                    or (path_after is not None and (stat.S_ISLNK(path_after.st_mode) or path_after.st_nlink > 1 or is_reparse_or_link(effective)))):
                raise ValueError(f"加锁后锁文件身份异常: {effective}")
            nlink_after_ok = (opened_after.st_nlink == 1) if os.name != "nt" else (opened_after.st_nlink <= 1)
            if path_after is None or not nlink_after_ok or not os.path.samestat(opened_after, path_after):
                _unlock_fd(fd)
                locked = False
                os.close(fd)
                fd = None
                if time.monotonic() >= deadline:
                    raise TimeoutError(error_message)
                time.sleep(0.01)
                continue
            break
        except BaseException:
            if fd is not None:
                if locked:
                    _unlock_fd(fd)
                    locked = False
                with contextlib.suppress(OSError):
                    os.close(fd)
                fd = None
            raise
    try:
        yield
    finally:
        if fd is not None:
            if locked:
                _unlock_fd(fd)
            with contextlib.suppress(OSError):
                os.close(fd)


def iter_jsonl_lf_lines(
    fp, *, start_offset: int = 0, max_line_bytes: int = CODEX_META_MAX_LINE_BYTES,
) -> Iterator[tuple[int, int, bytes, bool]]:
    """按 LF (0x0A) 切分 JSONL 字节流，返回 (start, end, line_bytes, complete)。"""
    if start_offset > 0 or getattr(fp, "seekable", lambda: False)():
        fp.seek(start_offset)
    offset = start_offset
    while True:
        line_start = offset
        chunk = fp.readline(max_line_bytes + 1)
        if not chunk:
            return
        if len(chunk) > max_line_bytes:
            skipped = len(chunk)
            while chunk and not chunk.endswith(b"\n"):
                chunk = fp.readline(max_line_bytes + 1)
                skipped += len(chunk)
            offset = line_start + skipped
            yield (line_start, offset, b"", bool(chunk.endswith(b"\n")))
            continue
        end = offset + len(chunk)
        yield (offset, end, chunk, chunk.endswith(b"\n"))
        offset = end


def read_bounded_first_line(
    path: Path, max_bytes: int = CODEX_META_HEAD_BYTES, *, allow_zero_nlink: bool = False,
) -> bytes | None:
    """读取独立普通文件首行（不超过 max_bytes）。"""
    if type(max_bytes) is not int or max_bytes < 0 or not is_safe_path_string(path):
        return None
    clean = strip_win_extended_drive(Path(path))
    if ".." in clean.parts:
        return None
    exp = clean.expanduser()
    if os.name != "nt" and _WIN_DRIVE_ABS_RE.match(str(exp)):
        return None
    target = exp.absolute()
    if not is_safe_local_path(target):
        return None
    fs_target = win_fs_path(target)
    try:
        st = fs_target.lstat()
        if not _valid_regular_nlink(st, allow_zero_nlink=allow_zero_nlink):
            return None
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        with os.fdopen(os.open(fs_target, flags), "rb") as fp:
            opened = os.fstat(fp.fileno())
            if (not os.path.samestat(opened, st) or opened.st_nlink != st.st_nlink
                    or not _valid_regular_nlink(opened, allow_zero_nlink=allow_zero_nlink)):
                return None
            line = fp.readline(max_bytes + 1)
    except OSError:
        return None
    return None if (not line or len(line) > max_bytes) else line


def deep_merge_dict(base: dict[str, Any], overlay: dict[str, Any]) -> dict[str, Any]:
    """递归合并字典，不修改原始入参。"""
    merged = copy.deepcopy(base)
    for key, value in overlay.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = deep_merge_dict(merged[key], value)
        else:
            merged[key] = copy.deepcopy(value)
    return merged


def load_profile_with_local(profile_path: Path, local_override_path: Path | None = None) -> dict[str, Any]:
    """加载公共配置并叠加本机私有覆盖（fleet_profile.local.json）。"""
    base = json.loads(read_bounded_bytes(profile_path, 4 * 1024 * 1024).decode("utf-8-sig"))
    if not isinstance(base, dict):
        raise ValueError(f"配置文件必须为 JSON 对象: {profile_path}")
    env_override = os.environ.get("CAE_FLEET_PROFILE_LOCAL", "").strip()
    local_path = (Path(env_override).expanduser() if env_override
                  else (local_override_path.expanduser() if local_override_path is not None
                        else profile_path.with_name("fleet_profile.local.json").expanduser()))
    if is_safe_path_string(local_path):
        local_abs = strip_win_extended_drive(local_path).expanduser().absolute()
        if is_safe_local_path(local_abs) and win_fs_path(local_abs).is_file():
            overlay = json.loads(read_bounded_bytes(local_abs, 4 * 1024 * 1024).decode("utf-8-sig"))
            if isinstance(overlay, dict):
                return deep_merge_dict(base, overlay)
    return base


_TRAILING_GIT_SHA_RE = re.compile(
    r"(?<=[0-9A-Za-z])-(?:g[0-9a-fA-F]{7,64}|(?=[0-9a-fA-F]{8,64}(?:$|[\s)+]))(?![aAbB]\d+(?:$|[\s)+]))[0-9a-fA-F]*[a-fA-F][0-9a-fA-F]*)(?=$|[\s)+])"
)
_SEMVER_KEY_RE = re.compile(
    r"(?<![0-9A-Za-z._])v?(\d+(?:\.\d+){1,3})"
    r"(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)|((?:alpha|beta|rc|dev|nightly|canary|a|b)\d*(?:\.\d+)*))?"
    r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?",
    re.I,
)
_EARLY_PRE_PREFIX_RE = re.compile(r"^(?:dev|nightly|canary)(?:$|\d+$|-)", re.I)
_COMPACT_PRE_TOKEN_RE = re.compile(r"^([A-Za-z]+)(\d+)$")


def parse_version_key(raw: str | None) -> tuple[tuple[int, ...], int, Any, tuple[int, ...]] | None:
    """解析语义版本比较键（预发布低于正式版，兼容紧凑尾缀并剥离末尾 Git 提交摘要）。"""
    if not raw or not isinstance(raw, str):
        return None
    cleaned = _TRAILING_GIT_SHA_RE.sub("", raw.strip())
    m = _SEMVER_KEY_RE.search(cleaned)
    if not m:
        return None
    nums = tuple(int(x) for x in m.group(1).split("."))
    if len(nums) < 4:
        nums = nums + (0,) * (4 - len(nums))
    pre_sem, pre_compact = m.group(2), m.group(3)
    pre_raw = (pre_sem or pre_compact or "").strip()
    if not pre_raw:
        return nums, 1, (), ()
    dot_segs = [seg for seg in pre_raw.split(".") if seg]
    pre_tokens: list[tuple[int, int, str]] = []
    for idx, seg in enumerate(dot_segs):
        if seg.isdigit():
            pre_tokens.append((0, int(seg), ""))
        elif pre_sem is None and idx == 0 and (m_cp := _COMPACT_PRE_TOKEN_RE.match(seg)):
            pre_tokens.append((1, 0, m_cp.group(1)))
            pre_tokens.append((0, int(m_cp.group(2)), ""))
        else:
            pre_tokens.append((1, 0, seg))
    stage_rank = -1 if (dot_segs and _EARLY_PRE_PREFIX_RE.match(dot_segs[0])) else 0
    return nums, stage_rank, tuple(pre_tokens), ()


def read_repo_version(repo_root: Path | None = None) -> str:
    """读取仓库顶层 VERSION 文件并校验 UTF-8 无 BOM 单行语义版本号。"""
    base_root = Path(__file__).resolve().parent.parent.parent if repo_root is None else Path(repo_root)
    ver_file = base_root / "VERSION"
    raw_bytes = read_bounded_bytes(ver_file, 1024)
    if raw_bytes.startswith(b"\xef\xbb\xbf"):
        raise ValueError(f"VERSION 禁止包含 UTF-8 BOM: {ver_file}")
    try:
        raw_text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError(f"VERSION 须为合法 UTF-8 文本: {ver_file}") from exc
    lines = raw_text.splitlines()
    if len(lines) != 1:
        raise ValueError(f"VERSION 须为非空单行语义版本号: {ver_file}")
    ver = lines[0].strip()
    if not ver or not _STRICT_SEMVER_RE.fullmatch(ver) or parse_version_key(ver) is None:
        raise ValueError(f"VERSION 语义版本号格式非法: {ver!r}")
    return ver


def build_on_stop_argv(
    python_exe: str, history_script: Path, *, client: str, session_id: str, cwd: str, transcript_path: str = "",
) -> list[str]:
    """构造触发 cae_history.py on-stop 的命令行参数向量。"""
    py_s, cli_s, client_s = str(python_exe).strip(), str(strip_win_extended_drive(Path(history_script))), str(client).strip()
    sid_s, cwd_s, tp_s = str(session_id), str(cwd), str(transcript_path)
    if not py_s or not cli_s or not client_s:
        raise ValueError("on-stop 参数缺少 python_exe、history_script 或 client")
    if any("\x00" in val for val in (py_s, cli_s, client_s, sid_s, cwd_s, tp_s)):
        raise ValueError("on-stop 参数禁止包含 NUL 字节")
    return [
        py_s, "-I", "-B", "-X", "utf8", cli_s, ON_STOP_CLI_ARGS[0],
        f"{ON_STOP_CLI_ARGS[1]}={client_s}", f"{ON_STOP_CLI_ARGS[2]}={sid_s}",
        f"{ON_STOP_CLI_ARGS[3]}={cwd_s}", f"{ON_STOP_CLI_ARGS[4]}={tp_s}",
    ]


_JSON_NUMBER_RE = re.compile(r"-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?")
_JSON_HEX4_RE = re.compile(r"[0-9a-fA-F]{4}")
_JSON_LITERALS: tuple[str, ...] = ("true", "false", "null", "Infinity", "-Infinity", "NaN")


def _scan_json_string_end(text: str, quote_pos: int, limit: int) -> int:
    i = quote_pos + 1
    while i < limit:
        ch = text[i]
        if ch == '"':
            return i + 1
        if ch == "\\":
            if i + 1 >= limit:
                return -1
            esc = text[i + 1]
            if esc in '"\\/bfnrt':
                i += 2
                continue
            if esc == "u" and i + 6 <= limit and _JSON_HEX4_RE.fullmatch(text, i + 2, i + 6):
                i += 6
                continue
            return -1
        if ord(ch) < 0x20:
            return -1
        i += 1
    return -1


def _check_unclosed_json_prefix(text: str, start: int, candidate_idx: int, end: int) -> tuple[bool, int, bool]:
    opener = text[start]
    if opener == "{":
        stack, state = ["{"], "OBJ_START"
    elif opener == "[":
        stack, state = ["["], "ARR_START"
    else:
        return False, start, False
    i, hit_candidate, saw_quote = start + 1, False, False

    while i < end:
        while i < end and text[i] in " \t\r\n":
            i += 1
        if i >= end:
            break

        ch = text[i]
        tok_pos = i
        tok_kind = ""
        if ch in "{}[],:":
            tok_kind = ch
            i += 1
        elif ch == '"':
            saw_quote = True
            next_i = _scan_json_string_end(text, i, end)
            if next_i < 0:
                return False, -1, True
            tok_kind = "STRING"
            i = next_i
        else:
            matched_lit = ""
            for lit in _JSON_LITERALS:
                if text.startswith(lit, i) and (i + len(lit) <= end):
                    after_pos = i + len(lit)
                    if after_pos == end or not (text[after_pos].isalnum() or text[after_pos] == "_"):
                        matched_lit = lit
                        break
            if matched_lit:
                tok_kind = "SCALAR"
                i += len(matched_lit)
            else:
                m_num = _JSON_NUMBER_RE.match(text, i, end)
                if m_num is None:
                    return False, tok_pos, saw_quote
                tok_kind = "SCALAR"
                i = m_num.end()

        if state == "OBJ_START":
            if tok_kind == "}":
                stack.pop()
                if not stack:
                    return False, -1, saw_quote
                state = "AFTER_VALUE"
            elif tok_kind == "STRING":
                state = "EXPECT_COLON"
            else:
                return False, -1, saw_quote
        elif state == "OBJ_KEY":
            if tok_kind == "STRING":
                state = "EXPECT_COLON"
            else:
                return False, -1, saw_quote
        elif state == "EXPECT_COLON":
            if tok_kind == ":":
                state = "EXPECT_VALUE"
            else:
                return False, -1, saw_quote
        elif state in ("ARR_START", "EXPECT_VALUE"):
            if state == "ARR_START" and tok_kind == "]":
                stack.pop()
                if not stack:
                    return False, -1, saw_quote
                state = "AFTER_VALUE"
            elif tok_kind == "{":
                if tok_pos == candidate_idx:
                    hit_candidate = True
                stack.append("{")
                state = "OBJ_START"
            elif tok_kind == "[":
                stack.append("[")
                state = "ARR_START"
            elif tok_kind in ("STRING", "SCALAR"):
                state = "AFTER_VALUE"
            else:
                return False, -1, saw_quote
        elif state == "AFTER_VALUE":
            top = stack[-1]
            if top == "{":
                if tok_kind == ",":
                    state = "OBJ_KEY"
                elif tok_kind == "}":
                    stack.pop()
                    if not stack:
                        return False, -1, saw_quote
                    state = "AFTER_VALUE"
                else:
                    return False, -1, saw_quote
            else:
                if tok_kind == ",":
                    state = "EXPECT_VALUE"
                elif tok_kind == "]":
                    stack.pop()
                    if not stack:
                        return False, -1, saw_quote
                    state = "AFTER_VALUE"
                else:
                    return False, -1, saw_quote

    return bool(hit_candidate and state == "AFTER_VALUE" and len(stack) > 0), -1, saw_quote


def _is_nested_in_truncated_json(text: str, candidate_idx: int, end: int) -> bool:
    p = 0
    while p < candidate_idx:
        ch = text[p]
        if ch not in "{[":
            p += 1
            continue
        is_wrapped, lex_err_pos, saw_quote = _check_unclosed_json_prefix(text, p, candidate_idx, end)
        if is_wrapped:
            return True
        if lex_err_pos >= p and not saw_quote:
            p = lex_err_pos + 1
        else:
            p += 1
    return False


def extract_trailing_json_object(stdout_text: str) -> dict[str, Any] | None:
    """从可能含前置日志的标准输出末尾提取顶层完整 JSON 字典对象；外层容器被截断时严禁回退返回内层子字典。"""
    if not isinstance(stdout_text, str):
        return None
    text = stdout_text.strip()
    if not text:
        return None
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else None
    except ValueError:
        pass
    dec = json.JSONDecoder()
    pos = len(text)
    while True:
        idx = text.rfind("{", 0, pos)
        if idx < 0:
            return None
        try:
            obj, end = dec.raw_decode(text, idx)
            if isinstance(obj, dict) and not text[end:].strip():
                if _is_nested_in_truncated_json(text, idx, end):
                    return None
                return obj
        except ValueError:
            pass
        pos = idx


_TERMINAL_VERDICT_RE = re.compile(
    r"\A(?:VERDICT:[ \t]*(APPROVE|REJECT|NEEDS_EVIDENCE)|\*\*VERDICT:[ \t]*(APPROVE|REJECT|NEEDS_EVIDENCE)\*\*"
    r"|`VERDICT:[ \t]*(APPROVE|REJECT|NEEDS_EVIDENCE)`)\Z",
    re.I,
)


def parse_terminal_verdict(text: str) -> str | None:
    """解析逆序首个非空行的确定性 VERDICT 标记。"""
    if not isinstance(text, str):
        return None
    for raw in reversed(text.splitlines()):
        stripped = raw.strip()
        if not stripped:
            continue
        m = _TERMINAL_VERDICT_RE.fullmatch(stripped)
        if not m:
            return None
        tok = m.group(1) or m.group(2) or m.group(3)
        return tok.upper() if tok else None
    return None


def _find_matching_backticks(line: str, start: int, count: int) -> int:
    n = len(line)
    p = start
    while p < n:
        if line[p] == "`":
            q = p
            while q < n and line[q] == "`":
                q += 1
            if q - p == count:
                return q
            p = q
        else:
            p += 1
    return -1


def _leading_indent_cols(line: str) -> int:
    cols = 0
    for ch in line:
        if ch == " ":
            cols += 1
        elif ch == "\t":
            cols += 4 - (cols % 4)
        else:
            break
    return cols


def _parse_frontmatter_scalar(raw: str) -> tuple[bool, str]:
    s = raw.strip()
    if not s or s[0] in ("[", "{") or s in ("[]", "{}"):
        return False, ""
    if s[0] in ('"', "'"):
        quote = s[0]
        if len(s) < 2 or not s.endswith(quote) or quote in s[1:-1]:
            return False, ""
        s = s[1:-1].strip()
    elif '"' in s or "'" in s:
        return False, ""
    if not s or s.lower() in ("null", "none", "~", "tbd", "n/a", "todo", "fixme"):
        return False, ""
    if "<" in s and ">" in s:
        return False, ""
    return True, s


def _strip_inline_md_decorations(cell: str) -> str:
    s = cell.strip()
    while len(s) >= 2:
        if (
            (s.startswith("**") and s.endswith("**"))
            or (s.startswith("__") and s.endswith("__"))
            or (s.startswith("~~") and s.endswith("~~"))
        ):
            s = s[2:-2].strip()
        elif (s[0] in ("`", "*") and s[-1] == s[0]) or (s[0] == "_" and s[-1] == "_"):
            s = s[1:-1].strip()
        else:
            break
    return s


def _split_gfm_cells(line: str) -> list[str]:
    s = line.strip()
    if not s:
        return []
    n = len(s)
    raw_cells: list[str] = []
    cur: list[str] = []
    saw_leading_pipe = False
    saw_trailing_pipe = False
    i = 0
    while i < n:
        ch = s[i]
        if ch == "\\" and i + 1 < n:
            cur.append(s[i : i + 2])
            i += 2
            continue
        if ch == "`":
            j = i
            while j < n and s[j] == "`":
                j += 1
            close_pos = _find_matching_backticks(s, j, j - i)
            if close_pos >= 0:
                cur.append(s[i:close_pos])
                i = close_pos
            else:
                cur.append(s[i:j])
                i = j
            continue
        if ch == "$":
            delim_len = 2 if (i + 1 < n and s[i + 1] == "$") else 1
            p = i + delim_len
            close_pos = -1
            while p < n:
                if s[p] == "\\" and p + 1 < n:
                    p += 2
                    continue
                if delim_len == 2 and s[p] == "$" and p + 1 < n and s[p + 1] == "$":
                    close_pos = p + 2
                    break
                if delim_len == 1 and s[p] == "$" and not (p + 1 < n and s[p + 1] == "$"):
                    close_pos = p + 1
                    break
                p += 1
            if close_pos >= 0:
                cur.append(s[i:close_pos])
                i = close_pos
            else:
                cur.append(s[i : i + delim_len])
                i += delim_len
            continue
        if ch == "|":
            if i == 0 and not raw_cells and not cur:
                saw_leading_pipe = True
            raw_cells.append("".join(cur))
            cur = []
            if i == n - 1:
                saw_trailing_pipe = True
            i += 1
            continue
        cur.append(ch)
        i += 1
    raw_cells.append("".join(cur))
    if saw_leading_pipe and raw_cells and raw_cells[0] == "":
        raw_cells = raw_cells[1:]
    if saw_trailing_pipe and raw_cells and raw_cells[-1] == "":
        raw_cells = raw_cells[:-1]
    return [c.strip() for c in raw_cells]


def _is_gfm_delimiter_row(cells: list[str]) -> bool:
    return len(cells) >= 2 and all(bool(re.match(r"^:?-{2,}:?$", c)) for c in cells)


REQUIRED_ANCHOR_HEADINGS: tuple[str, str, str, str] = (
    "一、研究命题与前提假设",
    "二、当前数据批次与基准文件索引",
    "三、工作表示、实现约定与适用边界",
    "四、已否决方案与待抽提反例",
)
LEGACY_ANCHOR_HEADINGS: tuple[str, str, str, str] = (
    "一、上位问题与核心建模假设",
    "二、现役数据批次与单源指针",
    "三、下位实现约定与表示边界",
    "四、已否决支线与待提纯反例",
)

_BACKTICK_FENCE_OPEN_RE = re.compile(r"^ {0,3}(`{3,})([^`]*)$")
_TILDE_FENCE_OPEN_RE = re.compile(r"^ {0,3}(~{3,})(.*)$")
_FENCE_STRIPPED_BACKTICK_RE = re.compile(r"(`{3,})([^`]*)$")
_FENCE_STRIPPED_TILDE_RE = re.compile(r"(~{3,})(.*)$")
_LIST_MARKER_RE = re.compile(r"^([ \t]*)(?:[-*+]|\d{1,9}[.)])([ \t]+)")
_LIST_MARKER_TOKEN_RE = re.compile(r"(?:[-*+]|\d{1,9}[.)])(?=[ \t]+)")
_LIST_ITEM_EXTRACT_RE = re.compile(r"^[ \t]*(?:[-*+]|\d{1,9}[.)])[ \t]+(.+?)[ \t]*$")
_ATX_HEADING_RE = re.compile(r"^ {0,3}(#{1,6})(?:[ \t]+(.*?))?[ \t]*$")
_ITEM_KV_RE = re.compile(r"^(?!https?://|file://)`?([^`:：\n]+?)`?[ \t]*[:：][ \t]*(.+)$", re.I)


def _advance_ws_cols(line: str, pos: int, col: int) -> tuple[int, int]:
    n = len(line)
    while pos < n:
        ch = line[pos]
        if ch == " ":
            col += 1
            pos += 1
        elif ch == "\t":
            col += 4 - (col % 4)
            pos += 1
        else:
            break
    return pos, col


def _strip_quote_prefix(raw_line: str, *, base_col: int = 0, max_depth: int | None = None) -> tuple[str, int]:
    n = len(raw_line)
    p_ws, c_ws = _advance_ws_cols(raw_line, 0, 0)
    if c_ws < base_col:
        return raw_line, 0
    rem_cols, depth = c_ws - base_col, 0
    while (max_depth is None or depth < max_depth) and rem_cols <= 3 and p_ws < n and raw_line[p_ws] == ">":
        depth += 1
        next_p, next_c = _advance_ws_cols(raw_line, p_ws + 1, c_ws + 1)
        ws_after = next_c - (c_ws + 1)
        rem_cols = ws_after - 1 if ws_after > 0 else 0
        p_ws, c_ws = next_p, next_c
    return (raw_line, 0) if depth == 0 else ((" " * rem_cols) + raw_line[p_ws:], depth)


def _scan_list_prefix(line: str, base_col: int) -> tuple[int, int, int, list[int]]:
    cur_pos, cur_col = _advance_ws_cols(line, 0, 0)
    cur_base = base_col
    pushed: list[int] = []
    while cur_col <= cur_base + 3 and (m_lm := _LIST_MARKER_TOKEN_RE.match(line, cur_pos)):
        m_end_col = cur_col + (m_lm.end() - cur_pos)
        next_pos, next_col = _advance_ws_cols(line, m_lm.end(), m_end_col)
        if next_pos >= len(line) or (next_col - m_end_col) > 4:
            pushed.append(m_end_col + 1)
            break
        cur_base = next_col
        pushed.append(cur_base)
        cur_pos, cur_col = next_pos, next_col
    return cur_pos, cur_col, cur_base, pushed


def _match_fence_open_line(raw_line: str, list_content_col: int | None) -> tuple[str, int, int, list[int]] | None:
    pos0, indent_cols = _advance_ws_cols(raw_line, 0, 0)
    eff_col = None if (list_content_col is not None and indent_cols < list_content_col) else list_content_col
    base_col = eff_col if eff_col is not None else 0
    cur_pos, cur_col, cur_base = pos0, indent_cols, base_col
    pushed: list[int] = []
    while cur_col <= cur_base + 3 and (m_lm := _LIST_MARKER_TOKEN_RE.match(raw_line, cur_pos)):
        m_end_col = cur_col + (m_lm.end() - cur_pos)
        next_pos, next_col = _advance_ws_cols(raw_line, m_lm.end(), m_end_col)
        if next_pos >= len(raw_line) or (next_col - m_end_col) > 4:
            break
        cur_base = next_col
        pushed.append(cur_base)
        cur_pos, cur_col = next_pos, next_col
    if cur_col > cur_base + 3:
        return None
    m_open = _FENCE_STRIPPED_BACKTICK_RE.match(raw_line, cur_pos) or _FENCE_STRIPPED_TILDE_RE.match(raw_line, cur_pos)
    return (m_open.group(1)[0], len(m_open.group(1)), cur_base, pushed) if m_open else None


def _push_list_item_cols(line: str, cols_stack: list[int]) -> None:
    _, cur_col = _advance_ws_cols(line, 0, 0)
    while cols_stack and cur_col < cols_stack[-1]:
        cols_stack.pop()
    for nc in _scan_list_prefix(line, cols_stack[-1] if cols_stack else 0)[3]:
        if not cols_stack or nc > cols_stack[-1]:
            cols_stack.append(nc)


def extract_atx_heading(line: str) -> tuple[int, str] | None:
    """按 CommonMark 0.31 第 4.2 节解析 ATX 标题，返回 (level, heading_text)。"""
    m = _ATX_HEADING_RE.match(line)
    if not m:
        return None
    lvl, rest = len(m.group(1)), (m.group(2) or "").strip(" \t")
    if not rest or re.fullmatch(r"#+", rest):
        return lvl, ""
    return lvl, re.sub(r"[ \t]+#+$", "", rest).strip(" \t")


def _scan_commonmark_body_lines(lines: list[str], start_lineno: int) -> tuple[list[dict[str, Any]], bool]:
    records: list[dict[str, Any]] = []
    in_fence, fence_char, fence_len, fence_base_col, fence_qdepth, fence_lcol = False, "", 0, 0, 0, 0
    in_comment, in_inline_code, in_indented_code, prev_block_break = False, 0, False, True
    list_cols: list[int] = []
    quote_list_cols: list[int] = []
    prev_qdepth, q_prev_break, q_in_indented = 0, True, False
    total_lines = len(lines)

    def _emit(ln: int, raw: str, vis: str = "", *, fence: bool = False, delim: bool = False, ind: bool = False, quote: bool = False) -> None:
        records.append({"lineno": ln, "raw": raw, "visible": vis, "in_fence": fence, "is_fence_delim": delim, "in_indented_code": ind, "in_quote": quote})

    for idx, raw_line in enumerate(lines):
        lineno = start_lineno + idx
        if in_fence:
            f_line = raw_line
            if fence_qdepth > 0:
                q_rf, q_df = _strip_quote_prefix(raw_line, base_col=fence_lcol, max_depth=fence_qdepth)
                if q_df < fence_qdepth:
                    in_fence, fence_char, fence_len, fence_base_col, fence_qdepth, fence_lcol = False, "", 0, 0, 0, 0
                    prev_block_break = q_prev_break = True
                else:
                    f_line = q_rf
            if in_fence:
                close_pos, close_col = _advance_ws_cols(f_line, 0, 0)
                in_qf = fence_qdepth > 0
                if fence_base_col <= close_col <= fence_base_col + 3 and re.match(rf"^{re.escape(fence_char)}{{{fence_len},}}[ \t]*$", f_line[close_pos:]):
                    in_fence, fence_char, fence_len, fence_base_col, fence_qdepth, fence_lcol = False, "", 0, 0, 0, 0
                    prev_block_break = q_prev_break = True
                    _emit(lineno, raw_line, fence=True, delim=True, quote=in_qf)
                else:
                    _emit(lineno, raw_line, fence=True, quote=in_qf)
                continue

        q_depth = 0
        q_cur_list: int | None = None
        cur_list_col: int | None = list_cols[-1] if list_cols else None
        if not in_comment and in_inline_code == 0:
            if not raw_line.strip():
                prev_block_break, prev_qdepth, q_prev_break, q_in_indented = True, 0, True, False
                quote_list_cols.clear()
                _emit(lineno, raw_line)
                continue
            _, indent_cols = _advance_ws_cols(raw_line, 0, 0)
            while list_cols and indent_cols < list_cols[-1]:
                list_cols.pop()
            cur_list_col = list_cols[-1] if list_cols else None
            q_rest, q_depth = _strip_quote_prefix(raw_line, base_col=cur_list_col or 0)
            if q_depth > 0:
                in_indented_code = False
                if q_depth != prev_qdepth:
                    quote_list_cols.clear()
                    q_prev_break, q_in_indented, prev_qdepth = True, False, q_depth
                if q_rest.strip():
                    _, q_indent = _advance_ws_cols(q_rest, 0, 0)
                    while quote_list_cols and q_indent < quote_list_cols[-1]:
                        quote_list_cols.pop()
                    q_cur_list = quote_list_cols[-1] if quote_list_cols else None
                    if q_indent >= ((q_cur_list + 4) if q_cur_list is not None else 4) and (q_prev_break or q_in_indented):
                        q_in_indented, q_prev_break, prev_block_break = True, False, False
                        _emit(lineno, raw_line, raw_line, ind=True, quote=True)
                        continue
                    q_in_indented = False
                    if (qf_open := _match_fence_open_line(q_rest, q_cur_list)) is not None:
                        in_fence, fence_qdepth, fence_lcol = True, q_depth, cur_list_col or 0
                        fence_char, fence_len, fence_base_col, q_pushed = qf_open
                        for pc in q_pushed:
                            if not quote_list_cols or pc > quote_list_cols[-1]:
                                quote_list_cols.append(pc)
                        q_prev_break = prev_block_break = False
                        _emit(lineno, raw_line, fence=True, delim=True, quote=True)
                        continue
                else:
                    q_in_indented = False
            else:
                quote_list_cols.clear()
                prev_qdepth, q_prev_break, q_in_indented = 0, True, False
                if indent_cols >= ((cur_list_col + 4) if cur_list_col is not None else 4) and (prev_block_break or in_indented_code):
                    in_indented_code, prev_block_break = True, False
                    _emit(lineno, raw_line, raw_line, ind=True)
                    continue
                in_indented_code = False
                if (f_open := _match_fence_open_line(raw_line, cur_list_col)) is not None:
                    in_fence, fence_qdepth, fence_lcol = True, 0, 0
                    fence_char, fence_len, fence_base_col, f_pushed = f_open
                    for pc in f_pushed:
                        if not list_cols or pc > list_cols[-1]:
                            list_cols.append(pc)
                    prev_block_break = False
                    _emit(lineno, raw_line, fence=True, delim=True)
                    continue

        visible_chars: list[str] = []
        pos, n = 0, len(raw_line)
        while pos < n:
            if in_inline_code > 0:
                close_bt = _find_matching_backticks(raw_line, pos, in_inline_code)
                if close_bt < 0:
                    visible_chars.append(raw_line[pos:])
                    pos = n
                else:
                    visible_chars.append(raw_line[pos:close_bt])
                    pos, in_inline_code = close_bt, 0
            elif in_comment:
                end_c = raw_line.find("-->", pos)
                pos, in_comment = (n, True) if end_c < 0 else (end_c + 3, False)
            else:
                start_c, bt_pos = raw_line.find("<!--", pos), raw_line.find("`", pos)
                while bt_pos >= 0 and _has_odd_backslashes(raw_line, bt_pos):
                    bt_pos = raw_line.find("`", bt_pos + 1)
                if bt_pos >= 0 and (start_c < 0 or bt_pos < start_c):
                    visible_chars.append(raw_line[pos:bt_pos])
                    bt_end = bt_pos
                    while bt_end < n and raw_line[bt_end] == "`":
                        bt_end += 1
                    k = bt_end - bt_pos
                    close_same = _find_matching_backticks(raw_line, bt_end, k)
                    if close_same >= 0:
                        visible_chars.append(raw_line[bt_pos:close_same])
                        pos = close_same
                    else:
                        found_later, la_base = False, ((cur_list_col or 0) if q_depth > 0 else 0)
                        for la_idx in range(idx + 1, total_lines):
                            la_rest, la_qd = _strip_quote_prefix(lines[la_idx], base_col=la_base)
                            la_lcol = q_cur_list if la_qd > 0 else cur_list_col
                            if la_qd != q_depth or not la_rest.strip() or _match_fence_open_line(la_rest, la_lcol) is not None or _ATX_HEADING_RE.match(la_rest) or _LIST_MARKER_RE.match(la_rest):
                                break
                            if _find_matching_backticks(la_rest, 0, k) >= 0:
                                found_later = True
                                break
                        if found_later:
                            in_inline_code, pos = k, n
                            visible_chars.append(raw_line[bt_pos:])
                        else:
                            visible_chars.append(raw_line[bt_pos:bt_end])
                            pos = bt_end
                elif start_c < 0:
                    visible_chars.append(raw_line[pos:])
                    pos = n
                else:
                    visible_chars.append(raw_line[pos:start_c])
                    in_comment, pos = True, start_c + 4

        visible = "".join(visible_chars)
        in_quote = q_depth > 0 or bool(re.match(r"^ {0,3}>", visible))
        tgt_vis = _strip_quote_prefix(visible, base_col=cur_list_col or 0, max_depth=q_depth)[0] if q_depth > 0 else visible
        tgt_cols = quote_list_cols if q_depth > 0 else list_cols
        if not tgt_vis.strip():
            is_brk = True
        elif _ATX_HEADING_RE.match(tgt_vis):
            while tgt_cols and _leading_indent_cols(tgt_vis) < tgt_cols[-1]:
                tgt_cols.pop()
            is_brk = True
        else:
            _push_list_item_cols(tgt_vis, tgt_cols)
            is_brk = False
        if q_depth > 0:
            q_prev_break, prev_block_break = is_brk, False
        else:
            prev_block_break = is_brk
        _emit(lineno, raw_line, visible, quote=in_quote)
    return records, in_fence


def parse_project_anchors(text: str) -> dict[str, Any]:
    """基于 CommonMark 围栏状态机单源解析课题基准文件（元数据、标题、四节结构与前提列表及键值表）。"""
    if not isinstance(text, str):
        return {
            "valid": False, "unclosed_fence": False, "has_frontmatter": False, "frontmatter": {},
            "active_batch_id": "", "last_reorganized_at": "", "frontmatter_end_line": 0,
            "frontmatter_errors": [{"code": "ANCHOR_INVALID_INPUT_TYPE"}], "scanned_lines": [],
            "h1_lines": [], "h2_headings": [], "heading_set_kind": None, "h2_sections": [],
            "sections_by_name": {}, "modeling_premise_items": [], "modeling_premises": {},
            "pending_parameters": [], "rejected_branches": [],
        }

    norm_text = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    all_lines = norm_text.split("\n") if norm_text else []
    has_frontmatter, frontmatter, frontmatter_end_line = False, {}, 0
    frontmatter_errors: list[dict[str, Any]] = []
    body_start_idx = 0

    if all_lines and all_lines[0].strip() == "---":
        has_frontmatter = True
        close_idx = next((i for i in range(1, len(all_lines)) if all_lines[i].strip() == "---"), -1)
        if close_idx < 0:
            frontmatter_errors.append({"code": "ANCHOR_UNCLOSED_FRONTMATTER", "line": 1})
            body_start_idx = len(all_lines)
        else:
            frontmatter_end_line = close_idx + 1
            seen_fm_keys: set[str] = set()
            for i in range(1, close_idx):
                ln = all_lines[i].strip()
                if not ln or ln.startswith("#"):
                    continue
                m_kv = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*)\s*:\s*(.*)$", ln)
                if not m_kv:
                    frontmatter_errors.append({"code": "ANCHOR_INVALID_FRONTMATTER_LINE", "line": i + 1, "text": ln[:80]})
                    continue
                k, raw_v = m_kv.group(1), m_kv.group(2)
                if k in seen_fm_keys:
                    frontmatter_errors.append({"code": "ANCHOR_DUPLICATE_METADATA_KEY", "key": k, "line": i + 1})
                seen_fm_keys.add(k)
                ok_sc, sc_val = _parse_frontmatter_scalar(raw_v)
                if not ok_sc:
                    frontmatter_errors.append({"code": "ANCHOR_INVALID_METADATA_VALUE", "key": k, "line": i + 1, "value": raw_v.strip()})
                else:
                    frontmatter[k] = sc_val
            body_start_idx = close_idx + 1

    scanned, unclosed_fence = _scan_commonmark_body_lines(all_lines[body_start_idx:], body_start_idx + 1)
    h1_lines: list[int] = []
    top_headings: list[tuple[int, int, int, str]] = []
    for s_idx, rec in enumerate(scanned):
        if rec["in_fence"] or rec["in_indented_code"] or rec["in_quote"]:
            continue
        vis = rec["visible"]
        if vis.strip() and (parsed_h := extract_atx_heading(vis)) is not None:
            lvl, htext = parsed_h
            if lvl == 1:
                h1_lines.append(int(rec["lineno"]))
                top_headings.append((s_idx, int(rec["lineno"]), 1, htext))
            elif lvl == 2:
                top_headings.append((s_idx, int(rec["lineno"]), 2, htext))

    h2_headings: list[str] = []
    h2_sections: list[dict[str, Any]] = []
    sections_by_name: dict[str, dict[str, Any]] = {}
    for th_i, (s_idx, h_lineno, lvl, htext) in enumerate(top_headings):
        if lvl != 2:
            continue
        end_s_idx = top_headings[th_i + 1][0] if (th_i + 1 < len(top_headings)) else len(scanned)
        body_recs = scanned[s_idx + 1 : end_s_idx]
        start_line, end_line = h_lineno + 1, (int(body_recs[-1]["lineno"]) if body_recs else h_lineno)
        visible_lines, prose_recs, items, kv_pairs = [], [], [], {}
        for r in body_recs:
            if r["in_fence"] or r["in_indented_code"]:
                continue
            vis_ln = str(r["visible"])
            visible_lines.append(vis_ln)
            if r["in_quote"]:
                continue
            prose_recs.append(vis_ln)
            if m_it := _LIST_ITEM_EXTRACT_RE.match(vis_ln):
                item_txt = m_it.group(1).strip()
                items.append(item_txt)
                if m_ikv := _ITEM_KV_RE.match(item_txt):
                    k_clean, v_clean = _strip_inline_md_decorations(m_ikv.group(1)), m_ikv.group(2).strip()
                    if k_clean and v_clean:
                        kv_pairs[k_clean] = v_clean

        p_i = 0
        while p_i + 1 < len(prose_recs):
            ln_a, ln_b = prose_recs[p_i], prose_recs[p_i + 1]
            if "|" in ln_a and "|" in ln_b:
                hdr_cells, sep_cells = _split_gfm_cells(ln_a), _split_gfm_cells(ln_b)
                if len(hdr_cells) >= 2 and len(hdr_cells) == len(sep_cells) and _is_gfm_delimiter_row(sep_cells):
                    p_i += 2
                    while p_i < len(prose_recs):
                        row_ln = prose_recs[p_i]
                        if not row_ln.strip() or "|" not in row_ln or _ATX_HEADING_RE.match(row_ln):
                            break
                        row_cells = _split_gfm_cells(row_ln)
                        if len(row_cells) >= 2:
                            rk = _strip_inline_md_decorations(row_cells[0])
                            rv = row_cells[1].strip() if len(row_cells) == 2 else " | ".join(c.strip() for c in row_cells[1:] if c.strip())
                            if rk and rv:
                                kv_pairs[rk] = rv
                        p_i += 1
                    continue
            p_i += 1

        sec_obj: dict[str, Any] = {
            "heading": htext, "level": 2, "heading_line": h_lineno, "start_line": start_line, "end_line": end_line,
            "raw_body": "\n".join(str(r["raw"]) for r in body_recs), "visible_lines": visible_lines,
            "items": items, "kv_pairs": kv_pairs,
        }
        h2_headings.append(htext)
        h2_sections.append(sec_obj)
        sections_by_name.setdefault(htext, sec_obj)

    found_h2_tuple = tuple(h2_headings)
    heading_set_kind = "required" if found_h2_tuple == REQUIRED_ANCHOR_HEADINGS else ("legacy" if found_h2_tuple == LEGACY_ANCHOR_HEADINGS else None)

    seen_prem_secs, modeling_premise_items, modeling_premises = set(), [], {}
    for prem_name in ("modeling_premises", REQUIRED_ANCHOR_HEADINGS[0], LEGACY_ANCHOR_HEADINGS[0]):
        if (sec := sections_by_name.get(prem_name)) is not None and id(sec) not in seen_prem_secs:
            seen_prem_secs.add(id(sec))
            modeling_premise_items.extend(sec["items"])
            modeling_premises.update(sec["kv_pairs"])

    seen_pend_secs, pending_parameters = set(), []
    for pend_name in ("pending_parameters", REQUIRED_ANCHOR_HEADINGS[2], LEGACY_ANCHOR_HEADINGS[2]):
        if (sec := sections_by_name.get(pend_name)) is not None and id(sec) not in seen_pend_secs:
            seen_pend_secs.add(id(sec))
            pending_parameters.extend(sec["items"])

    seen_rej_secs, rejected_branches = set(), []
    for rej_name in ("rejected_branches", REQUIRED_ANCHOR_HEADINGS[3], LEGACY_ANCHOR_HEADINGS[3]):
        if (sec := sections_by_name.get(rej_name)) is not None and id(sec) not in seen_rej_secs:
            seen_rej_secs.add(id(sec))
            rejected_branches.extend(sec["items"])

    has_unclosed_fm = any(e.get("code") == "ANCHOR_UNCLOSED_FRONTMATTER" for e in frontmatter_errors)
    has_empty_premises_sec = "modeling_premises" in sections_by_name and not modeling_premise_items and not modeling_premises
    return {
        "valid": (not unclosed_fence) and (not has_unclosed_fm) and (not has_empty_premises_sec),
        "unclosed_fence": unclosed_fence, "has_frontmatter": has_frontmatter, "frontmatter": frontmatter,
        "active_batch_id": frontmatter.get("active_batch_id", ""), "last_reorganized_at": frontmatter.get("last_reorganized_at", ""),
        "frontmatter_end_line": frontmatter_end_line, "frontmatter_errors": frontmatter_errors,
        "scanned_lines": scanned, "h1_lines": h1_lines, "h2_headings": h2_headings,
        "heading_set_kind": heading_set_kind, "h2_sections": h2_sections, "sections_by_name": sections_by_name,
        "modeling_premise_items": modeling_premise_items, "modeling_premises": modeling_premises,
        "pending_parameters": pending_parameters, "rejected_branches": rejected_branches,
    }


ANCHOR_RECOVERY_WARN_BYTES = 2020
_LITE_ISO8601_WITH_SEC_RE = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})[Tt](\d{2}):(\d{2}):(\d{2})(?:\.(\d{1,9}))?(Z|z|([+-])(\d{2}):(\d{2}))$"
)
_LITE_REF_LABEL_PAT = r"((?:\\.|[^\[\]\\])+)"
_LITE_REF_TITLE_PAT = r"(?:\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*'|\((?:\\.|[^()\\\n])*\))"
_LITE_REF_DEF_RE = re.compile(
    rf"^ {{0,3}}(?:>\s*)*\[{_LITE_REF_LABEL_PAT}\]:\s*(?:<([^>\n]+)>|(?![>])(\S+))(?:\s+({_LITE_REF_TITLE_PAT}))?\s*$"
)
_LITE_REF_HEAD_RE = re.compile(rf"^ {{0,3}}(?:>\s*)*\[{_LITE_REF_LABEL_PAT}\]:\s*$")
_LITE_REF_DEST_RE = re.compile(rf"^\s*(?:>\s*)*(?:<([^>\n]+)>|(?![>])(\S+))(?:\s+({_LITE_REF_TITLE_PAT}))?\s*$")
_LITE_REF_TITLE_LINE_RE = re.compile(rf"^\s*(?:>\s*)*{_LITE_REF_TITLE_PAT}\s*$")
_LITE_URI_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
_LITE_HTML_ANCHOR_RE = re.compile(r"<(?:a(?:\s[^<>]*)?|/a)>", re.I)
_LITE_AUTOLINK_URI_RE = re.compile(r"<([A-Za-z][A-Za-z0-9+.-]{0,31}:[^<>\s]+)>")
_LITE_AUTOLINK_EMAIL_RE = re.compile(
    r"<([A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*)>"
)
_ID_CHAR = r"(?:(?![\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U000323af])[^\W]|-)"


def _is_md_punct(ch: str) -> bool:
    return unicodedata.category(ch)[0] in ("P", "S")


def _has_odd_backslashes(text: str, idx: int) -> bool:
    p = idx - 1
    while p >= 0 and text[p] == "\\":
        p -= 1
    return ((idx - 1 - p) & 1) == 1


def _is_valid_iso8601_with_seconds(raw: str) -> bool:
    if not (m := _LITE_ISO8601_WITH_SEC_RE.fullmatch(raw.strip())):
        return False
    year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
    hour, minute, sec = int(m.group(4)), int(m.group(5)), int(m.group(6))
    if not (2000 <= year <= 2099):
        return False
    if m.group(8) not in ("Z", "z"):
        tz_h, tz_m = int(m.group(10)), int(m.group(11))
        if tz_h > 14 or tz_m > 59 or (tz_h == 14 and tz_m != 0):
            return False
    try:
        datetime.datetime(year, month, day, hour, minute, sec)
    except ValueError:
        return False
    return True


def _mask_inline_code_span_block(block: str) -> str:
    out, i, n = [], 0, len(block)
    while i < n:
        if block[i] == "\\" and i + 1 < n:
            out.append(block[i : i + 2]); i += 2
        elif block[i] == "`":
            j = i
            while j < n and block[j] == "`": j += 1
            cp = _find_matching_backticks(block, j, j - i)
            if cp >= 0:
                out.extend(ch if ch == "\n" else " " for ch in block[i:cp]); i = cp
            else:
                out.append(block[i:j]); i = j
        else:
            out.append(block[i]); i += 1
    return "".join(out)


def _strip_paired_inline_md_block(block: str) -> str:
    chars, plain, i, n = [], [], 0, len(block)
    while i < n:
        if block[i] == "\\" and i + 1 < n and block[i + 1].isascii() and _is_md_punct(block[i + 1]):
            chars.append(block[i + 1]); plain.append(False); i += 2
        elif block[i] == "`":
            j = i
            while j < n and block[j] == "`": j += 1
            cp = _find_matching_backticks(block, j, j - i)
            seg = block[j : cp - (j - i)] if cp >= 0 else block[i:j]
            chars.extend(seg); plain.extend([False] * len(seg)); i = cp if cp >= 0 else j
        else:
            chars.append(block[i]); plain.append(True); i += 1
    m, p, delims = len(chars), 0, []
    while p < m:
        if plain[p] and chars[p] in "*_~":
            ch, q = chars[p], p + 1
            while q < m and plain[q] and chars[q] == ch: q += 1
            if ch != "~" or q - p >= 2:
                bc, ac = (chars[p - 1] if p else " "), (chars[q] if q < m else " ")
                bw, aw = bc.isspace(), ac.isspace()
                bp, ap = (not bw and _is_md_punct(bc)), (not aw and _is_md_punct(ac))
                lf, rf = (not aw and (not ap or bw or bp)), (not bw and (not bp or aw or ap))
                delims.append([p, q, ch, q - p, q - p, (lf and (not rf or bp)) if ch == "_" else lf, (rf and (not lf or ap)) if ch == "_" else rf])
            p = q
        else:
            p += 1
    drop, ci = [False] * m, 0
    while ci < len(delims):
        cd = delims[ci]
        if not cd[6] or not cd[3]:
            ci += 1; continue
        oi = ci - 1
        while oi >= 0:
            od = delims[oi]
            if od[2] == cd[2] and od[5] and od[3] and (od[2] != "~" or (od[3] >= 2 and cd[3] >= 2)):
                if od[2] == "~" or not (((od[5] and od[6]) or (cd[5] and cd[6])) and (od[4] + cd[4]) % 3 == 0 and (od[4] % 3 or cd[4] % 3)):
                    u = min(od[3], cd[3]) if od[2] == "~" else (2 if od[3] >= 2 and cd[3] >= 2 else 1)
                    drop[od[1] - u : od[1]] = [True] * u; drop[cd[0] : cd[0] + u] = [True] * u
                    od[1] -= u; od[3] -= u; cd[0] += u; cd[3] -= u
                    for mid in range(oi + 1, ci): delims[mid][3] = 0
                    break
            oi -= 1
        else:
            ci += 1
    return "".join(c for c, rm in zip(chars, drop, strict=True) if not rm)


def _apply_per_md_para(text: str, fn: Any) -> str:
    parts, buf = [], []
    for ln in text.split("\n"):
        if not ln.strip() or re.match(r"^ {0,3}>[ \t]*$", ln):
            if buf: parts.append(fn("\n".join(buf))); buf.clear()
            parts.append(ln)
        elif _ATX_HEADING_RE.match(ln):
            if buf: parts.append(fn("\n".join(buf))); buf.clear()
            parts.append(fn(ln))
        elif _LIST_MARKER_RE.match(ln) or (buf and re.match(r"^ {0,3}>", ln) and not re.match(r"^ {0,3}>", buf[0])):
            if buf: parts.append(fn("\n".join(buf))); buf.clear()
            buf.append(ln)
        else:
            buf.append(ln)
    if buf: parts.append(fn("\n".join(buf)))
    return "\n".join(parts)


def _mask_inline_code_for_links(text: str) -> str:
    return text if "`" not in text else _apply_per_md_para(text, _mask_inline_code_span_block)


def _strip_paired_inline_md(text: str) -> str:
    return text if not any(c in text for c in "*_~`\\") else _apply_per_md_para(text, _strip_paired_inline_md_block)


def _is_exact_na_frontmatter_scalar(raw_val: Any) -> bool:
    if not isinstance(raw_val, str):
        return False
    s = raw_val.strip()
    if s.upper() == "N/A":
        return True
    if len(s) >= 2 and s[0] in ('"', "'") and s[-1] == s[0] and s[0] not in s[1:-1]:
        return s[1:-1].strip().upper() == "N/A"
    return False


def _parse_lite_inline_dest(text: str, paren_idx: int, limit: int) -> tuple[str, int] | None:
    def _skip_ws(idx: int) -> int:
        while idx < limit and text[idx] in " \t\r\n":
            if text[idx] == "\n" and idx + 1 < limit and text[idx + 1] == "\n": return -1
            idx += 1
        return idx

    if paren_idx >= limit or text[paren_idx] != "(" or (p := _skip_ws(paren_idx + 1)) < 0: return None
    if p < limit and text[p] == ")": return "", p + 1
    if p >= limit: return None
    if text[p] == "<":
        q, buf = p + 1, []
        while q < limit and text[q] not in ("\n", "<"):
            if text[q] == "\\" and q + 1 < limit and text[q + 1] in "<>\\":
                buf.append(text[q + 1]); q += 2
            elif text[q] == ">":
                dest, p = "".join(buf).strip(), q + 1; break
            else:
                buf.append(text[q]); q += 1
        else: return None
    else:
        q, pdepth, buf = p, 0, []
        while q < limit and text[q] not in " \t\r\n":
            if text[q] == "\\" and q + 1 < limit and text[q + 1] in "()\\":
                buf.append(text[q + 1]); q += 2; continue
            if text[q] == "(": pdepth += 1
            elif text[q] == ")":
                if pdepth == 0: break
                pdepth -= 1
            buf.append(text[q]); q += 1
        if pdepth != 0 or not buf: return None
        dest, p = "".join(buf).strip(), q
    ws0 = p
    if (p := _skip_ws(p)) < 0: return None
    if p < limit and text[p] == ")": return dest, p + 1
    if p == ws0 or p >= limit or text[p] not in ('"', "'", "("): return None
    opener, p, tdepth = text[p], p + 1, 1
    while p < limit and tdepth > 0:
        if text[p] == "\\" and p + 1 < limit: p += 2
        elif text[p] == "\n" and p + 1 < limit and text[p + 1] == "\n": return None
        elif opener == "(" and text[p] in "()":
            tdepth += 1 if text[p] == "(" else -1; p += 1
        elif opener != "(" and text[p] == opener:
            tdepth, p = 0, p + 1
        else: p += 1
    if tdepth != 0 or (p := _skip_ws(p)) < 0:
        return None
    return (dest, p + 1) if (p < limit and text[p] == ")") else None


def _extract_lite_md_links(
    recs: list[dict[str, Any]], ref_defs: dict[str, str], ref_def_linenos: set[int]
) -> tuple[list[tuple[int, str]], str]:
    if not recs:
        return [], ""
    linenos, quote_mask, raw_vis, prev_ln = [], [], [], None
    for r in recs:
        ln_no = int(r["lineno"])
        if prev_ln is not None and ln_no > prev_ln + 1:
            linenos.append(prev_ln + 1); quote_mask.append(False); raw_vis.append("")
        linenos.append(ln_no); quote_mask.append(bool(r.get("in_quote")))
        if r.get("in_fence") or r.get("in_indented_code"):
            raw_vis.append("")
        elif ln_no in ref_def_linenos:
            raw_vis.append(" " * len(str(r["visible"])))
        else:
            raw_vis.append(str(r["visible"]))
        prev_ln = ln_no
    joined = "\n".join(raw_vis)
    masked = _mask_inline_code_for_links(joined)
    links, remove_spans = [], []

    def _scan_range(seg_start: int, seg_end: int) -> None:
        i = seg_start
        while i < seg_end:
            ch = masked[i]
            if ch == "\\" and i + 1 < seg_end: i += 2; continue
            if ch == "<":
                if m_tag := _LITE_HTML_ANCHOR_RE.match(masked, i, seg_end):
                    remove_spans.append((i, m_tag.end()))
                    i = m_tag.end(); continue
                m_a = _LITE_AUTOLINK_URI_RE.match(masked, i, seg_end)
                m_m = None if m_a else _LITE_AUTOLINK_EMAIL_RE.match(masked, i, seg_end)
                if m_hit := (m_a or m_m):
                    links.append((linenos[joined.count("\n", 0, i)], m_a.group(1) if m_a else f"mailto:{m_m.group(1)}"))
                    remove_spans.extend(((i, i + 1), (m_hit.end() - 1, m_hit.end())))
                    i = m_hit.end(); continue
                i += 1; continue
            b_open = (i + 1) if (ch == "!" and i + 1 < seg_end and masked[i + 1] == "[") else i
            if masked[b_open] != "[": i += 1; continue
            j, depth, ok_lbl = b_open + 1, 1, True
            while j < seg_end and depth > 0:
                if masked[j] == "\\" and j + 1 < seg_end: j += 2; continue
                if masked[j] == "\n" and j + 1 < seg_end and masked[j + 1] == "\n": ok_lbl = False; break
                if masked[j] == "[": depth += 1
                elif masked[j] == "]":
                    depth -= 1
                    if depth == 0: break
                    if j + 1 < seg_end and masked[j + 1] == "(" and (in_d := _parse_lite_inline_dest(masked, j + 1, seg_end)) is not None:
                        j = in_d[1]; continue
                j += 1
            if not ok_lbl or depth != 0 or j >= seg_end: i += 1; continue
            lineno, lbl_slice = linenos[joined.count("\n", 0, i)], masked[b_open + 1 : j]
            label_norm = re.sub(r"\s+", " ", joined[b_open + 1 : j].strip()).lower()
            matched_lk: tuple[int, str] | None = None
            has_second_label = False
            if j + 1 < seg_end and masked[j + 1] == "(" and (parsed_in := _parse_lite_inline_dest(masked, j + 1, seg_end)) is not None:
                matched_lk = (parsed_in[1], parsed_in[0])
            elif j + 1 < seg_end and masked[j + 1] == "[":
                k, ref_ok = j + 2, True
                while k < seg_end:
                    if masked[k] == "\\" and k + 1 < seg_end: k += 2; continue
                    if masked[k] == "[" or (masked[k] == "\n" and k + 1 < seg_end and masked[k + 1] == "\n"): ref_ok = False; break
                    if masked[k] == "]": break
                    k += 1
                if ref_ok and k < seg_end and masked[k] == "]":
                    has_second_label = True
                    rk = re.sub(r"\s+", " ", joined[j + 2 : k].strip()).lower() or label_norm
                    if rk in ref_defs: matched_lk = (k + 1, ref_defs[rk])
            if matched_lk is None and not has_second_label and label_norm and label_norm in ref_defs:
                matched_lk = (j + 1, ref_defs[label_norm])
            if matched_lk is not None:
                remove_spans.extend(((i, b_open + 1), (j, matched_lk[0])))
                if "[" in lbl_slice or "<" in lbl_slice: _scan_range(b_open + 1, j)
                if matched_lk[1]: links.append((lineno, matched_lk[1]))
                i = matched_lk[0]; continue
            i += 1

    _scan_range(0, len(masked))
    prose_chars: list[str] = []
    for idx_r, (ln_s, is_q) in enumerate(zip(raw_vis, quote_mask, strict=True)):
        if idx_r: prose_chars.append("\n")
        prose_chars.extend([""] * len(ln_s) if is_q else list(ln_s))
    for rs, re_idx in remove_spans:
        for pos in range(rs, re_idx):
            prose_chars[pos] = ""
    return links, _strip_paired_inline_md("".join(prose_chars))


def audit_project_anchors_lite(anchors_path: Path | str, repo_root: Path | str | None = None) -> dict[str, Any]:
    """轻量静态核验课题 `.cae/project_anchors.md`（供 `--runtime-only` 环境直接使用）。"""
    def _early_fail(code: str, *, root_str: str = "", **extra: Any) -> dict[str, Any]:
        return {
            "ok": False, "mode": "lite", "file": str(anchors_path), "repo_root": root_str, "utf8_bytes": 0,
            "metadata": {}, "heading_set_kind": None, "sections": [], "checked_links": [],
            "violation_count": 1, "violations": [{"code": code, "path": str(anchors_path), **extra}], "warnings": [],
        }

    if not isinstance(anchors_path, (str, os.PathLike)) or not is_safe_path_string(anchors_path):
        return _early_fail("ANCHOR_UNSAFE_PATH")
    raw_anc = strip_win_extended_drive(Path(anchors_path))
    if ".." in raw_anc.parts:
        return _early_fail("ANCHOR_UNSAFE_PATH")
    exp_anc = raw_anc.expanduser()
    try:
        if is_reparse_or_link(exp_anc) or not is_safe_local_path(exp_anc):
            return _early_fail("ANCHOR_UNSAFE_PATH")
        abs_anc = exp_anc.absolute()
        fs_anc = win_fs_path(abs_anc)
        st_anc = fs_anc.lstat()
    except FileNotFoundError:
        return _early_fail("ANCHOR_FILE_NOT_FOUND")
    except OSError as exc:
        return _early_fail("ANCHOR_FILE_READ_FAILED", detail=str(exc))
    if not stat.S_ISREG(st_anc.st_mode):
        return _early_fail("ANCHOR_NOT_REGULAR_FILE")

    if repo_root is not None:
        if not isinstance(repo_root, (str, os.PathLike)) or not is_safe_path_string(repo_root):
            return _early_fail("ANCHOR_INVALID_REPO_ROOT", repo_root_input=str(repo_root))
        raw_root = strip_win_extended_drive(Path(repo_root))
        if ".." in raw_root.parts:
            return _early_fail("ANCHOR_INVALID_REPO_ROOT", repo_root_input=str(repo_root))
        exp_root = raw_root.expanduser()
        try:
            abs_root_fs = win_fs_path(exp_root.absolute())
            if is_reparse_or_link(exp_root) or not is_safe_local_path(exp_root) or not abs_root_fs.is_dir():
                return _early_fail("ANCHOR_INVALID_REPO_ROOT", repo_root_input=str(repo_root))
            root_bound = strip_win_extended_drive(abs_root_fs.resolve(strict=True))
        except OSError:
            return _early_fail("ANCHOR_INVALID_REPO_ROOT", repo_root_input=str(repo_root))
    else:
        default_root = (abs_anc.parent.parent
                        if (abs_anc.parent.name == ".cae" and abs_anc.parent.parent != abs_anc.parent)
                        else abs_anc.parent)
        try:
            root_bound = strip_win_extended_drive(win_fs_path(default_root).resolve(strict=True))
        except FileNotFoundError:
            return _early_fail("ANCHOR_FILE_NOT_FOUND")
        except OSError as exc:
            return _early_fail("ANCHOR_FILE_READ_FAILED", detail=str(exc))

    try:
        resolved_anc = strip_win_extended_drive(fs_anc.resolve(strict=True))
    except FileNotFoundError:
        return _early_fail("ANCHOR_FILE_NOT_FOUND", root_str=str(root_bound))
    except OSError as exc:
        return _early_fail("ANCHOR_FILE_READ_FAILED", root_str=str(root_bound), detail=str(exc))
    if not resolved_anc.is_relative_to(root_bound):
        return _early_fail("ANCHOR_FILE_OUTSIDE_REPO_ROOT", root_str=str(root_bound))

    try:
        raw_bytes = read_bounded_bytes(abs_anc, 256 * 1024)
    except FileNotFoundError:
        return _early_fail("ANCHOR_FILE_NOT_FOUND", root_str=str(root_bound))
    except (ValueError, OSError) as exc:
        return _early_fail("ANCHOR_FILE_READ_FAILED", root_str=str(root_bound), detail=str(exc))

    violations: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    utf8_bytes = len(raw_bytes)
    if utf8_bytes > ANCHOR_RECOVERY_WARN_BYTES:
        warnings.append({"code": "ANCHOR_RECOVERY_TRUNCATION_WARNING", "bytes": utf8_bytes, "max_bytes": ANCHOR_RECOVERY_WARN_BYTES})
    if raw_bytes.startswith((b"\xef\xbb\xbf", b"\xff\xfe", b"\xfe\xff")):
        violations.append({"code": "ANCHOR_UTF8_BOM_FORBIDDEN"})
    if b"\x00" in raw_bytes:
        violations.append({"code": "ANCHOR_CONTAINS_NUL_BYTE"})
    try:
        raw_text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError:
        violations.append({"code": "ANCHOR_INVALID_UTF8"})
        return {
            "ok": False, "mode": "lite", "file": str(anchors_path), "repo_root": str(root_bound),
            "utf8_bytes": utf8_bytes, "metadata": {}, "heading_set_kind": None, "sections": [],
            "checked_links": [], "violation_count": len(violations), "violations": violations, "warnings": warnings,
        }

    if raw_text.startswith("\ufeff"):
        raw_text = raw_text.lstrip("\ufeff")
    parsed = parse_project_anchors(raw_text)
    if parsed["unclosed_fence"]:
        violations.append({"code": "ANCHOR_UNCLOSED_FENCE"})
    if parsed["valid"] is not True and not parsed["unclosed_fence"]:
        if not any(e.get("code") == "ANCHOR_UNCLOSED_FRONTMATTER" for e in parsed["frontmatter_errors"]):
            violations.append({"code": "ANCHOR_PARSE_INVALID"})

    metadata: dict[str, str] = dict(parsed["frontmatter"])
    if not parsed["has_frontmatter"]:
        violations.append({"code": "ANCHOR_MISSING_FRONTMATTER", "line": 1})
    for fm_err in parsed["frontmatter_errors"]:
        if (fm_err.get("code") == "ANCHOR_INVALID_METADATA_VALUE" and fm_err.get("key") == "active_batch_id"
                and _is_exact_na_frontmatter_scalar(fm_err.get("value"))
                and not any(e.get("code") == "ANCHOR_DUPLICATE_METADATA_KEY" and e.get("key") == "active_batch_id"
                            for e in parsed["frontmatter_errors"])):
            metadata["active_batch_id"] = "N/A"
            continue
        violations.append(dict(fm_err))

    active_batch = metadata.get("active_batch_id", "").strip()
    if not active_batch and not any(v.get("key") == "active_batch_id" for v in violations):
        violations.append({"code": "ANCHOR_MISSING_METADATA", "key": "active_batch_id"})
    reorg_at = metadata.get("last_reorganized_at", "").strip()
    if not reorg_at:
        if not any(v.get("key") == "last_reorganized_at" for v in violations):
            violations.append({"code": "ANCHOR_MISSING_METADATA", "key": "last_reorganized_at"})
    elif not _is_valid_iso8601_with_seconds(reorg_at):
        violations.append({"code": "ANCHOR_INVALID_METADATA_VALUE", "key": "last_reorganized_at",
                           "value": reorg_at, "reason": "requires_iso8601_with_seconds_and_tz"})

    h1_lines, h2_sections, h2_headings = list(parsed["h1_lines"]), list(parsed["h2_sections"]), list(parsed["h2_headings"])
    if len(h1_lines) > 1:
        violations.append({"code": "ANCHOR_MULTIPLE_H1_TITLES", "lines": h1_lines})
    if h1_lines and h2_sections and any(ln > int(h2_sections[0]["heading_line"]) for ln in h1_lines):
        violations.append({"code": "ANCHOR_H1_AFTER_H2", "lines": h1_lines})
    if parsed["heading_set_kind"] not in ("required", "legacy"):
        violations.append({"code": "ANCHOR_SECTION_STRUCTURE_INVALID", "expected": list(REQUIRED_ANCHOR_HEADINGS),
                           "legacy_expected": list(LEGACY_ANCHOR_HEADINGS), "found": h2_headings})

    scanned: list[dict[str, Any]] = list(parsed["scanned_lines"])
    by_lineno = {int(r["lineno"]): r for r in scanned}
    ref_defs: dict[str, str] = {}
    ref_def_linenos: set[int] = set()

    def _consume_opt_title(base_qd: int, next_idx: int) -> int:
        if next_idx < len(scanned):
            nxt_t = scanned[next_idx]
            if not (nxt_t["in_fence"] or nxt_t["in_indented_code"]):
                nxt_unq, nxt_qd = _strip_quote_prefix(str(nxt_t["visible"]))
                if nxt_qd == base_qd and _LITE_REF_TITLE_LINE_RE.match(nxt_unq):
                    ref_def_linenos.add(int(nxt_t["lineno"]))
                    return 1
        return 0

    s_i = 0
    while s_i < len(scanned):
        rec = scanned[s_i]
        if not (rec["in_fence"] or rec["in_indented_code"]):
            vis_unq, rec_qd = _strip_quote_prefix(str(rec["visible"]))
            if m_rd := _LITE_REF_DEF_RE.match(vis_unq):
                rkey = re.sub(r"\s+", " ", m_rd.group(1).strip()).lower()
                rtgt = (m_rd.group(2) or m_rd.group(3) or "").strip()
                if rkey and rkey not in ref_defs:
                    ref_defs[rkey] = rtgt
                ref_def_linenos.add(int(rec["lineno"]))
                s_i += 1 + (_consume_opt_title(rec_qd, s_i + 1) if m_rd.group(4) is None else 0)
                continue
            if (m_rh := _LITE_REF_HEAD_RE.match(vis_unq)) and s_i + 1 < len(scanned):
                nxt = scanned[s_i + 1]
                if not (nxt["in_fence"] or nxt["in_indented_code"]):
                    nxt_unq, nxt_qd = _strip_quote_prefix(str(nxt["visible"]))
                    if nxt_qd == rec_qd and (m_dst := _LITE_REF_DEST_RE.match(nxt_unq)):
                        rkey = re.sub(r"\s+", " ", m_rh.group(1).strip()).lower()
                        rtgt = (m_dst.group(1) or m_dst.group(2) or "").strip()
                        if rkey and rkey not in ref_defs:
                            ref_defs[rkey] = rtgt
                        ref_def_linenos.update((int(rec["lineno"]), int(nxt["lineno"])))
                        s_i += 2 + (_consume_opt_title(rec_qd, s_i + 2) if m_dst.group(3) is None else 0)
                        continue
        s_i += 1

    for sec in h2_sections:
        sec_recs = [by_lineno[ln] for ln in range(int(sec["start_line"]), int(sec["end_line"]) + 1)
                    if ln in by_lineno and ln not in ref_def_linenos]
        has_content = any((not r["in_fence"] and _strip_quote_prefix(str(r["visible"]))[0].strip())
                          or (r["in_fence"] and not r["is_fence_delim"] and str(r["raw"]).strip()) for r in sec_recs)
        if not has_content:
            violations.append({"code": "ANCHOR_EMPTY_SECTION", "section": sec["heading"]})

    checked_links: list[str] = []
    sec2 = (parsed["sections_by_name"].get(REQUIRED_ANCHOR_HEADINGS[1])
            or parsed["sections_by_name"].get(LEGACY_ANCHOR_HEADINGS[1]))
    if sec2 is not None:
        sec2_recs = [by_lineno[ln] for ln in range(int(sec2["start_line"]), int(sec2["end_line"]) + 1) if ln in by_lineno]
        sec2_links, sec2_vis_text = _extract_lite_md_links(sec2_recs, ref_defs, ref_def_linenos)
        if active_batch and active_batch.upper() != "N/A":
            batch_re = rf"(?<!{_ID_CHAR}|#)(?<!{_ID_CHAR}\.){re.escape(active_batch)}(?!{_ID_CHAR}|\.{_ID_CHAR})"
            if not re.search(batch_re, sec2_vis_text):
                violations.append({"code": "ANCHOR_BATCH_ID_NOT_IN_SEC2", "active_batch_id": active_batch})

        for lk_ln, raw_target in sec2_links:
            low_raw = raw_target.lower()
            if low_raw.startswith(("http://", "https://", "mailto:")) or raw_target.startswith("#"):
                continue
            decoded_rel = unquote(raw_target.split("#", 1)[0].split("?", 1)[0])
            second_dec = unquote(decoded_rel)
            has_ctrl = any(ord(c) < 32 or ord(c) == 127 for c in raw_target + decoded_rel)
            bad_double_enc = ("%2e%2e" in decoded_rel.lower() or "%2e%2e" in second_dec.lower()
                              or second_dec.startswith(("/", "\\", "~"))
                              or (second_dec != decoded_rel and Path(second_dec).parts.count("..") > Path(decoded_rel).parts.count("..")))
            if (not decoded_rel or has_ctrl or bad_double_enc or raw_target.startswith(("/", "\\", "~"))
                    or decoded_rel.startswith(("/", "\\", "~", "%"))
                    or _LITE_URI_SCHEME_RE.match(raw_target) or _LITE_URI_SCHEME_RE.match(decoded_rel)):
                violations.append({"code": "ANCHOR_SEC2_NON_RELATIVE_LINK", "line": lk_ln, "target": raw_target})
                continue
            bad_seg = False
            for seg in re.split(r"[\\/]+", decoded_rel):
                if not seg or seg in (".", ".."):
                    continue
                if seg.endswith((".", " ")) or ":" in seg or seg.rstrip(". ").split(".", 1)[0].rstrip(". ").upper() in _WIN_RESERVED_DEVICE_NAMES:
                    bad_seg = True
                    break
            if bad_seg:
                violations.append({"code": "ANCHOR_SEC2_UNSAFE_LINK_PATH", "line": lk_ln, "target": raw_target})
                continue
            rel_segs = [s for s in re.split(r"[\\/]+", decoded_rel) if s]
            walk_cur = resolved_anc.parent
            walk_err: dict[str, Any] | None = None
            for seg_idx, seg in enumerate(rel_segs):
                if seg == ".":
                    continue
                if seg == "..":
                    walk_cur = walk_cur.parent
                    if not walk_cur.is_relative_to(root_bound):
                        walk_err = {"code": "ANCHOR_SEC2_LINK_ESCAPES_ROOT", "line": lk_ln, "target": raw_target, "repo_root": str(root_bound)}
                        break
                    continue
                walk_cur = walk_cur / seg
                if is_reparse_or_link(walk_cur):
                    walk_err = {"code": "ANCHOR_SEC2_UNSAFE_LINK_TARGET", "line": lk_ln, "target": raw_target}
                    break
                if seg_idx < len(rel_segs) - 1:
                    try:
                        is_dir = win_fs_path(walk_cur).is_dir()
                    except OSError:
                        is_dir = False
                    if not is_dir:
                        walk_err = {"code": "ANCHOR_SEC2_BROKEN_LINK", "line": lk_ln, "target": raw_target}
                        break
            if walk_err is not None:
                violations.append(walk_err)
                continue
            cand_raw = resolved_anc.parent / decoded_rel
            try:
                cand_norm = Path(os.path.normpath(str(cand_raw)))
            except (ValueError, OSError):
                violations.append({"code": "ANCHOR_SEC2_BROKEN_LINK", "line": lk_ln, "target": raw_target})
                continue
            if not cand_norm.is_relative_to(root_bound):
                violations.append({"code": "ANCHOR_SEC2_LINK_ESCAPES_ROOT", "line": lk_ln, "target": raw_target, "repo_root": str(root_bound)})
                continue
            try:
                if is_reparse_or_link(cand_norm) or not is_safe_local_path(cand_norm):
                    violations.append({"code": "ANCHOR_SEC2_UNSAFE_LINK_TARGET", "line": lk_ln, "target": raw_target})
                    continue
                resolved_tgt = strip_win_extended_drive(win_fs_path(cand_norm).resolve())
            except OSError:
                violations.append({"code": "ANCHOR_SEC2_BROKEN_LINK", "line": lk_ln, "target": raw_target})
                continue
            if not resolved_tgt.is_relative_to(root_bound):
                violations.append({"code": "ANCHOR_SEC2_LINK_ESCAPES_ROOT", "line": lk_ln, "target": raw_target, "repo_root": str(root_bound)})
                continue
            checked_links.append(raw_target)
            try:
                st_tgt = win_fs_path(resolved_tgt).lstat()
            except OSError:
                violations.append({"code": "ANCHOR_SEC2_BROKEN_LINK", "line": lk_ln, "target": raw_target})
                continue
            if decoded_rel.endswith(("/", "\\")) or not _valid_regular_nlink(st_tgt, allow_zero_nlink=_is_cloud_sync_path(resolved_tgt)):
                violations.append({"code": "ANCHOR_SEC2_LINK_NOT_FILE", "line": lk_ln, "target": raw_target})

    return {
        "ok": len(violations) == 0, "mode": "lite", "file": str(anchors_path), "repo_root": str(root_bound),
        "utf8_bytes": utf8_bytes, "metadata": metadata, "heading_set_kind": parsed["heading_set_kind"],
        "sections": h2_headings, "checked_links": checked_links, "violation_count": len(violations),
        "violations": violations, "warnings": warnings,
    }


def local_state_receipt_dir(cwd: Path, *, create: bool = False) -> Path | None:
    """单源计算给定工作目录对应的本机回执回退状态目录；create=True 时校验安全路径并创建目录。"""
    if not is_safe_path_string(cwd):
        if create:
            raise ValueError(f"不安全的工作目录路径: {cwd}")
        return None
    base_cwd = strip_win_extended_drive(Path(cwd)).expanduser().absolute()
    norm_key = os.path.normcase(os.path.normpath(str(base_cwd))).replace("\\", "/")
    slug = hashlib.sha256(norm_key.encode("utf-8", errors="replace")).hexdigest()[:16]
    override = os.environ.get("UGUARD_RECEIPT_STATE_DIR", "").strip()
    if override:
        if not is_safe_path_string(override):
            if create:
                raise ValueError(f"不安全的本机状态回执目录覆盖: {override}")
            return None
        root = strip_win_extended_drive(Path(override)).expanduser().absolute()
    elif os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        root = strip_win_extended_drive(Path(os.environ["LOCALAPPDATA"]) / "cae-harness" / "receipts").absolute()
    else:
        root = strip_win_extended_drive(Path.home() / ".local" / "state" / "cae-harness" / "receipts").absolute()
    cand = root / slug
    if not is_safe_local_path(cand):
        if create:
            raise ValueError(f"不安全的本机状态回执目录: {cand}")
        return None
    if create:
        win_fs_path(cand).mkdir(parents=True, exist_ok=True)
    return cand


_SQLITE_SNAPSHOT_CHUNK = 65536
_WIN_SNAP_CLEANUP_DELAYS = (0.01, 0.03, 0.08)
_SQLITE_SNAP_RETRY_DELAYS = (0.01, 0.03, 0.06)
_ORPHAN_EMPTY_SNAP_TTL_SEC = 60.0


def quote_sqlite_ident(name: str) -> str:
    """将 SQLite 标识符以双引号安全转义。"""
    return '"' + str(name).replace('"', '""') + '"'


def _sqlite_stat_sig(path: Path, *, optional: bool) -> tuple[int, int, int] | None:
    try:
        st = win_fs_path(path).lstat()
    except FileNotFoundError:
        if optional:
            return None
        raise
    return (st.st_ino, st.st_mtime_ns, st.st_size)


def _check_sqlite_journal(path: Path, *, allow_zero_nlink: bool) -> None:
    if not is_safe_local_path(path):
        raise ValueError(f"SQLite 回滚日志路径不安全: {path}")
    try:
        st = win_fs_path(path).lstat()
    except FileNotFoundError:
        return
    if st.st_size > 0 or not _valid_regular_nlink(st, allow_zero_nlink=allow_zero_nlink):
        raise ValueError(f"SQLite 存在未提交或异常的回滚日志: {path}")


def _rmtree_snap_dir(snap_dir: Path) -> None:
    import shutil

    fs_dir = win_fs_path(snap_dir)
    for idx, delay in enumerate((*_WIN_SNAP_CLEANUP_DELAYS, 0.0)):
        try:
            if not fs_dir.exists():
                return
            shutil.rmtree(fs_dir)
            return
        except OSError as exc:
            if (os.name == "nt" and (getattr(exc, "winerror", None) in (5, 32, 145) or isinstance(exc, PermissionError))
                    and idx < len(_WIN_SNAP_CLEANUP_DELAYS)):
                time.sleep(delay)
                continue
            shutil.rmtree(fs_dir, ignore_errors=True)
            return


class _SqliteMemberBudgetExceeded(ValueError):
    pass


def _copy_sqlite_member(
    src: Path, dst: Path, *, max_bytes: int, allow_zero_nlink: bool, optional: bool, allow_lock_skip: bool = False,
) -> int:
    if not is_safe_local_path(src):
        raise ValueError(f"SQLite 路径不安全: {src}")
    fs_src = win_fs_path(src)
    try:
        anchor = fs_src.lstat()
    except FileNotFoundError:
        if optional:
            return 0
        raise
    if not _valid_regular_nlink(anchor, allow_zero_nlink=allow_zero_nlink):
        raise ValueError(f"SQLite 目标须为无硬链接的普通文件: {src}")
    if anchor.st_size > max_bytes:
        raise _SqliteMemberBudgetExceeded(f"SQLite 文件超出体积上限 ({max_bytes} 字节): {src}")
    rflags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    try:
        rfd = os.open(fs_src, rflags)
    except FileNotFoundError:
        if optional:
            return 0
        raise
    except OSError as exc:
        if exc.errno == getattr(errno, "ELOOP", -1):
            raise ValueError(f"SQLite 路径为符号链接: {src}") from exc
        if allow_lock_skip and (isinstance(exc, PermissionError) or exc.errno in (errno.EACCES, errno.EAGAIN)
                                or getattr(exc, "winerror", None) in (32, 33)):
            if is_reparse_or_link(src):
                raise ValueError(f"SQLite 路径为符号链接: {src}") from exc
            return 0
        raise
    fs_dst = win_fs_path(dst)
    wflags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    wfd, total = None, 0
    try:
        opened = os.fstat(rfd)
        if (not os.path.samestat(opened, anchor) or opened.st_nlink != anchor.st_nlink
                or not _valid_regular_nlink(opened, allow_zero_nlink=allow_zero_nlink)):
            raise ValueError(f"读取前 SQLite 文件身份变化: {src}")
        if opened.st_size > max_bytes:
            raise _SqliteMemberBudgetExceeded(f"SQLite 文件超出体积上限 ({max_bytes} 字节): {src}")
        wfd = os.open(fs_dst, wflags, 0o600 if os.name != "nt" else 0o666)
        while True:
            try:
                chunk = os.read(rfd, _SQLITE_SNAPSHOT_CHUNK)
            except OSError as exc:
                if allow_lock_skip and (isinstance(exc, PermissionError) or exc.errno in (errno.EACCES, errno.EAGAIN)
                                        or getattr(exc, "winerror", None) in (32, 33)):
                    os.close(wfd)
                    wfd = None
                    try:
                        fs_dst.unlink()
                    except OSError as unlink_exc:
                        if fs_dst.exists():
                            raise SnapshotConsistencyError(f"SQLite 旁文件不完整副本移除失败: {dst}") from unlink_exc
                    return 0
                raise
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise _SqliteMemberBudgetExceeded(f"SQLite 文件超出体积上限 ({max_bytes} 字节): {src}")
            view = memoryview(chunk)
            while view:
                n = os.write(wfd, view)
                if n <= 0:
                    raise OSError(errno.EIO, "SQLite 快照写入未取得进展")
                view = view[n:]
    except BaseException:
        if wfd is not None:
            with contextlib.suppress(OSError):
                os.close(wfd)
            wfd = None
            with contextlib.suppress(OSError):
                fs_dst.unlink()
        raise
    finally:
        if wfd is not None:
            with contextlib.suppress(OSError):
                os.close(wfd)
        with contextlib.suppress(OSError):
            os.close(rfd)
    return total


_SNAP_DB = "snapshot.sqlite3"
_SNAP_FILES = frozenset({_SNAP_DB, _SNAP_DB + "-wal", _SNAP_DB + "-shm"})


def _is_pid_alive(pid: Any) -> bool:
    if type(pid) is not int or pid <= 0 or pid > 0x7FFFFFFF:
        return False
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        open_proc, wait_obj, close_h = kernel32.OpenProcess, kernel32.WaitForSingleObject, kernel32.CloseHandle
        open_proc.argtypes, open_proc.restype = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD), wintypes.HANDLE
        wait_obj.argtypes, wait_obj.restype = (wintypes.HANDLE, wintypes.DWORD), wintypes.DWORD
        close_h.argtypes, close_h.restype = (wintypes.HANDLE,), wintypes.BOOL
        handle = open_proc(0x00100000, False, pid)
        if not handle:
            return ctypes.get_last_error() == 5
        try:
            return wait_obj(handle, 0) == 258
        finally:
            close_h(handle)
    with contextlib.suppress(OSError):
        for ln in Path(f"/proc/{pid}/status").read_text(encoding="utf-8", errors="replace").splitlines():
            if ln.startswith("State:"):
                return "\tZ" not in ln and " Z " not in ln
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def _snapshot_owner(workspace: Path) -> dict[str, Any]:
    clean_ws = strip_win_extended_drive(Path(workspace)).expanduser().absolute()
    return {"schema": 1, "purpose": "uguard-readonly-sqlite-snapshot", "workspace": os.path.normcase(str(clean_ws)), "pid": os.getpid()}


def _matches_snapshot_owner(meta: Any, expected: dict[str, Any]) -> bool:
    return (isinstance(meta, dict) and meta.get("schema") == expected["schema"]
            and meta.get("purpose") == expected["purpose"] and meta.get("workspace") == expected["workspace"])


def clean_sqlite_snapshot_workspace(ws_abs: Path, *, remove: bool = True) -> None:
    """核验独占工作目录归属后清理快照成员，并对满 60 秒且原进程已退出的残留目录执行回收。"""
    if not is_safe_path_string(ws_abs):
        raise ValueError("SQLite 快照目录路径异常")
    ws_abs = strip_win_extended_drive(Path(ws_abs)).expanduser().absolute()
    if not is_safe_local_path(ws_abs):
        raise ValueError("SQLite 快照目录路径异常")
    fs_ws = win_fs_path(ws_abs)
    if not os.path.lexists(fs_ws):
        return
    st = fs_ws.lstat()
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode) or is_reparse_or_link(ws_abs):
        raise ValueError(f"SQLite 快照工作目录不安全: {ws_abs}")
    if os.name != "nt" and hasattr(os, "getuid") and st.st_uid != os.getuid():
        raise ValueError(f"SQLite 快照工作目录归属不符: {ws_abs}")
    members: dict[str, os.stat_result] = {}
    for entry in fs_ws.iterdir():
        if entry.name != "owner.json" and entry.name not in _SNAP_FILES:
            raise ValueError("SQLite 快照目录含未登记成员")
        info = entry.lstat()
        if is_reparse_or_link(strip_win_extended_drive(entry)) or not _valid_regular_nlink(info, allow_zero_nlink=False):
            raise ValueError("SQLite 快照成员类型异常")
        members[entry.name] = info
    now_ts = time.time()
    if not members:
        if (now_ts - st.st_mtime) >= _ORPHAN_EMPTY_SNAP_TTL_SEC:
            if not os.path.samestat(st, fs_ws.lstat()):
                raise ValueError("SQLite 快照目录身份已变化")
            if remove:
                fs_ws.rmdir()
            return
        raise ValueError("SQLite 快照归属不符")
    if "owner.json" not in members:
        raise ValueError("SQLite 快照归属不符")
    raw_owner = read_bounded_bytes(ws_abs / "owner.json", 16384)
    expected_owner = _snapshot_owner(ws_abs)
    owner_corrupt, owner_meta = False, None
    if not raw_owner.strip():
        owner_corrupt = True
    else:
        try:
            owner_meta = json.loads(raw_owner.decode("utf-8"))
        except (UnicodeDecodeError, ValueError, RecursionError):
            owner_corrupt = True
    if owner_corrupt:
        latest_mtime = max(st.st_mtime, *(m.st_mtime for m in members.values()))
        m_pid = re.search(rb'"pid"\s*:\s*(-?\d+)', raw_owner)
        stale_pid = int(m_pid.group(1)) if m_pid else None
        if (now_ts - latest_mtime) < _ORPHAN_EMPTY_SNAP_TTL_SEC or (stale_pid is not None and _is_pid_alive(stale_pid)):
            raise ValueError("SQLite 快照归属不符或残留目录未达回收阈值")
    elif not _matches_snapshot_owner(owner_meta, expected_owner):
        raise ValueError("SQLite 快照归属不符")
    for name in sorted(members, key=lambda item: item == "owner.json"):
        if name == "owner.json" and not remove:
            continue
        path = fs_ws / name
        current = path.lstat()
        if (not os.path.samestat(st, fs_ws.lstat()) or not os.path.samestat(members[name], current)
                or not _valid_regular_nlink(current, allow_zero_nlink=False) or not is_safe_local_path(ws_abs / name)):
            raise ValueError("SQLite 快照成员身份已变化")
        path.unlink()
    if remove:
        fs_ws.rmdir()


@contextlib.contextmanager
def readonly_sqlite_snapshot(
    db_path: Path, *, max_bytes: int = 512 * 1024 * 1024, allow_zero_nlink: bool = False, workspace_dir: Path | None = None,
) -> Iterator[sqlite3.Connection]:
    """将 SQLite 主库及旁文件有界复制至私有快照目录并校验 quick_check(1)，并发撕裂时退避重试至多 3 次。"""
    import sqlite3
    import tempfile

    if type(max_bytes) is not int or max_bytes < 0:
        raise ValueError(f"SQLite 体积上限非法: {max_bytes}")
    if not is_safe_path_string(db_path):
        raise ValueError(f"SQLite 路径不安全: {db_path}")
    raw_clean = strip_win_extended_drive(Path(db_path))
    if ".." in raw_clean.parts:
        raise ValueError(f"SQLite 路径不安全: {db_path}")
    clean = raw_clean.expanduser().absolute()
    if not is_safe_local_path(clean):
        raise ValueError(f"SQLite 路径不安全: {db_path}")
    fs_clean = win_fs_path(clean)
    st = fs_clean.lstat()
    if not _valid_regular_nlink(st, allow_zero_nlink=allow_zero_nlink):
        raise ValueError(f"SQLite 目标须为无硬链接的普通文件: {db_path}")
    if st.st_size > max_bytes:
        raise ValueError(f"SQLite 文件超出体积上限 ({max_bytes} 字节): {db_path}")

    wal_src, shm_src, journal_src = Path(str(clean) + "-wal"), Path(str(clean) + "-shm"), Path(str(clean) + "-journal")
    managed_root: Path | None = None
    if workspace_dir is not None:
        if not is_safe_path_string(workspace_dir):
            raise ValueError(f"SQLite 快照工作目录不安全: {workspace_dir}")
        ws_raw = strip_win_extended_drive(Path(workspace_dir))
        if ".." in ws_raw.parts:
            raise ValueError(f"SQLite 快照工作目录不安全: {workspace_dir}")
        ws_abs = ws_raw.expanduser().absolute()
        if not is_safe_local_path(ws_abs) or is_reparse_or_link(ws_abs):
            raise ValueError(f"SQLite 快照工作目录不安全: {workspace_dir}")
        ws_nc = os.path.normcase(str(ws_abs))
        for src_cand in (clean, wal_src, shm_src, journal_src):
            src_nc = os.path.normcase(str(src_cand))
            if src_nc == ws_nc or src_nc.startswith(ws_nc.rstrip("\\/") + os.sep) or ws_nc.startswith(src_nc.rstrip("\\/") + os.sep):
                raise ValueError(f"SQLite 快照工作目录不可与源数据库或旁文件重叠: {workspace_dir}")
        clean_sqlite_snapshot_workspace(ws_abs)
        _ensure_safe_parent(ws_abs, dir_mode=0o700)
        win_fs_path(ws_abs).mkdir(mode=0o700)
        write_new_bytes(ws_abs / "owner.json", json.dumps(_snapshot_owner(ws_abs)).encode("utf-8"), dir_mode=0o700)
        managed_root = ws_abs

    def _open_ro_validated(target_db: Path) -> sqlite3.Connection:
        uri_target = strip_win_extended_drive(target_db)
        c = sqlite3.connect(uri_target.as_uri() + "?mode=ro", uri=True)
        try:
            c.execute("PRAGMA trusted_schema = OFF")
            c.execute("PRAGMA query_only = ON")
            c.execute("PRAGMA temp_store = MEMORY")
            c.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchall()
            qc_rows = c.execute("PRAGMA quick_check(1)").fetchall()
            if len(qc_rows) != 1 or not qc_rows[0] or str(qc_rows[0][0]).strip().lower() != "ok":
                raise SnapshotConsistencyError(f"SQLite 快照 quick_check(1) 未通过: {qc_rows!r}")
        except BaseException:
            with contextlib.suppress(sqlite3.Error, OSError):
                c.close()
            raise
        return c

    def _discard_current_attempt(cur_dir: Path | None) -> None:
        if managed_root is not None:
            clean_sqlite_snapshot_workspace(managed_root, remove=False)
        elif cur_dir is not None:
            _rmtree_snap_dir(cur_dir)

    def _sample_sigs() -> tuple[Any, Any, Any, int]:
        s_db = _sqlite_stat_sig(clean, optional=False)
        s_wal = _sqlite_stat_sig(wal_src, optional=True)
        s_shm = _sqlite_stat_sig(shm_src, optional=True)
        tot = (s_db[2] if s_db else 0) + (s_wal[2] if s_wal else 0) + (s_shm[2] if s_shm else 0)
        return s_db, s_wal, s_shm, tot

    snap_dir: Path | None = None
    conn: sqlite3.Connection | None = None
    max_attempts = len(_SQLITE_SNAP_RETRY_DELAYS) + 1
    try:
        for attempt in range(max_attempts):
            if managed_root is not None:
                snap_dir = managed_root
            else:
                snap_dir = Path(tempfile.mkdtemp(prefix="ug_sql_"))
                if os.name != "nt":
                    with contextlib.suppress(OSError):
                        os.chmod(snap_dir, 0o700)
                write_new_bytes(snap_dir / "owner.json", json.dumps(_snapshot_owner(snap_dir)).encode("utf-8"), dir_mode=0o700)

            db_member_name = _SNAP_DB if (managed_root is not None or clean.name.lower() == "owner.json") else clean.name
            snap_db = snap_dir / db_member_name
            snap_wal, snap_shm, remaining = snap_dir / f"{snap_db.name}-wal", snap_dir / f"{snap_db.name}-shm", max_bytes

            before_db, before_wal, before_shm, before_total = _sample_sigs()
            _check_sqlite_journal(journal_src, allow_zero_nlink=allow_zero_nlink)
            if before_total > max_bytes:
                rc_db, rc_wal, rc_shm, rc_total = _sample_sigs()
                _discard_current_attempt(snap_dir)
                snap_dir = None
                if (attempt > 0 or (rc_db, rc_wal, rc_shm) != (before_db, before_wal, before_shm)) and attempt < len(_SQLITE_SNAP_RETRY_DELAYS):
                    time.sleep(_SQLITE_SNAP_RETRY_DELAYS[attempt])
                    continue
                if rc_total > max_bytes:
                    raise ValueError(f"SQLite 文件超出体积上限 ({max_bytes} 字节): {db_path}")
                raise SnapshotConsistencyError(f"复制期间 SQLite 文件身份变化: {db_path}")

            try:
                remaining -= _copy_sqlite_member(clean, snap_db, max_bytes=remaining, allow_zero_nlink=allow_zero_nlink, optional=False)
                remaining -= _copy_sqlite_member(wal_src, snap_wal, max_bytes=remaining, allow_zero_nlink=allow_zero_nlink, optional=True)
                remaining -= _copy_sqlite_member(shm_src, snap_shm, max_bytes=remaining, allow_zero_nlink=allow_zero_nlink, optional=True, allow_lock_skip=True)
            except _SqliteMemberBudgetExceeded:
                _discard_current_attempt(snap_dir)
                snap_dir = None
                if attempt < len(_SQLITE_SNAP_RETRY_DELAYS):
                    time.sleep(_SQLITE_SNAP_RETRY_DELAYS[attempt])
                    continue
                if _sample_sigs()[3] > max_bytes:
                    raise ValueError(f"SQLite 文件超出体积上限 ({max_bytes} 字节): {db_path}") from None
                raise SnapshotConsistencyError(f"复制期间 SQLite 文件身份变化: {db_path}") from None

            after_db, after_wal, after_shm, _ = _sample_sigs()
            _check_sqlite_journal(journal_src, allow_zero_nlink=allow_zero_nlink)

            if after_db != before_db or after_wal != before_wal:
                _discard_current_attempt(snap_dir)
                snap_dir = None
                if attempt < len(_SQLITE_SNAP_RETRY_DELAYS):
                    time.sleep(_SQLITE_SNAP_RETRY_DELAYS[attempt])
                    continue
                if _sample_sigs()[3] > max_bytes:
                    raise ValueError(f"SQLite 文件超出体积上限 ({max_bytes} 字节): {db_path}")
                raise SnapshotConsistencyError(f"复制期间 SQLite 文件身份变化: {db_path}")

            fs_snap_shm = win_fs_path(snap_shm)
            try:
                if after_shm != before_shm and fs_snap_shm.exists():
                    try:
                        fs_snap_shm.unlink()
                    except OSError as exc:
                        raise SnapshotConsistencyError(f"SQLite 旁文件 -shm 已变化且临时副本移除失败: {snap_shm}") from exc
                if fs_snap_shm.exists():
                    try:
                        conn = _open_ro_validated(snap_db)
                    except (sqlite3.DatabaseError, SnapshotConsistencyError):
                        try:
                            fs_snap_shm.unlink()
                        except OSError as exc:
                            raise SnapshotConsistencyError(f"SQLite 旁文件 -shm 重建前移除失败: {snap_shm}") from exc
                        conn = _open_ro_validated(snap_db)
                else:
                    conn = _open_ro_validated(snap_db)
            except (sqlite3.DatabaseError, SnapshotConsistencyError) as exc:
                try:
                    _discard_current_attempt(snap_dir)
                except OSError as cleanup_exc:
                    if attempt >= len(_SQLITE_SNAP_RETRY_DELAYS):
                        raise SnapshotConsistencyError(
                            f"SQLite 只读快照一致性清理未完成 ({db_path}): {exc}"
                        ) from cleanup_exc
                snap_dir = None
                if attempt < len(_SQLITE_SNAP_RETRY_DELAYS):
                    time.sleep(_SQLITE_SNAP_RETRY_DELAYS[attempt])
                    continue
                raise SnapshotConsistencyError(f"SQLite 只读快照完整性校验未通过 ({db_path}): {exc}") from exc
            break

        assert conn is not None
        yield conn
    finally:
        if conn is not None:
            with contextlib.suppress(sqlite3.Error, OSError):
                conn.close()
        if managed_root is not None:
            if conn is None:
                with contextlib.suppress(OSError):
                    clean_sqlite_snapshot_workspace(managed_root)
            else:
                clean_sqlite_snapshot_workspace(managed_root)
        elif snap_dir is not None:
            _rmtree_snap_dir(snap_dir)


def _build_cli_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="core.py",
        description="L0 安全底座命令行工具（提供 --runtime-only 模式下的四节课题基准文件轻量静态核验）",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_anc = sub.add_parser("audit-anchors", help="静态核验课题 `.cae/project_anchors.md` 的元数据、四节结构与相对文件链接")
    p_anc.add_argument(
        "--anchors",
        "--file",
        dest="anchors",
        default=".cae/project_anchors.md",
        help="目标 `project_anchors.md` 文件路径（默认 `.cae/project_anchors.md`）",
    )
    p_anc.add_argument(
        "--repo-root",
        default="",
        help="可选指定课题仓库根目录（默认按 .cae 父目录或文件所在目录推导）",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    ensure_utf8_stdio()
    parser = _build_cli_parser()
    args = parser.parse_args(argv)
    if args.cmd == "audit-anchors":
        anc_raw = str(args.anchors or "").strip()
        if not anc_raw:
            parser.error("--anchors 路径不能为空")
        repo_arg_raw = args.repo_root
        if repo_arg_raw is not None and repo_arg_raw != "" and not str(repo_arg_raw).strip():
            parser.error("--repo-root 路径不能为空白字符串")
        r_root: Path | None = Path(str(repo_arg_raw).strip()) if str(repo_arg_raw or "").strip() else None
        res = audit_project_anchors_lite(Path(anc_raw), repo_root=r_root)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res.get("ok") else 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
