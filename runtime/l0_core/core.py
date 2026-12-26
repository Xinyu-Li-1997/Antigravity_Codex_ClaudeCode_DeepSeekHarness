# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""L0 底层安全原语与跨模块单源冻结契约模块（Python 3.14 标准库）。

职责仅限：
1. 路径字符串与重解析点安全判定（统一 NT 扩展路径命名空间，拦截保留设备名、备用数据流、控制字符及尾点尾空格）；
2. 同目录唯一临时文件原子读写、有界读取与新建独占写；
3. 跨平台劝告文件锁（永久锁锚点、最长已存在祖先 8.3 归一、加锁后 fstat/lstat 二次核验与云盘本机重定向）；
4. 严格 LF 分帧有界 JSONL 读取；
5. `fleet_profile.json` 与 `fleet_profile.local.json` 非破坏性深度合并；
6. 语义版本解析、`VERSION` 单源读取、带前置日志的顶层完整尾部 JSON 字典提取与 `VERDICT` 终行解析；
7. CommonMark 围栏状态机课题活档案解析（`parse_project_anchors`）与跨层 CLI/回执常量契约；
8. SQLite 标识符安全转义与防撕裂只读快照（`owner.json` 先行写入、`PRAGMA quick_check(1)` 有界重试与孤儿空目录回收）。
"""

from __future__ import annotations

import contextlib
import copy
import errno
import hashlib
import json
import os
import re
import stat
import sys
import time
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterator

if TYPE_CHECKING:
    import sqlite3

sys.dont_write_bytecode = True

CODEX_META_HEAD_BYTES = 65536
CODEX_META_MAX_LINE_BYTES = 8 * 1024 * 1024

ON_STOP_CLI_ARGS: tuple[str, ...] = (
    "on-stop",
    "--client",
    "--session-id",
    "--cwd",
    "--transcript-path",
)
PEER_EXIT_CODES: frozenset[int] = frozenset({0, 1, 2, 3, 4, 5, 124, 130})
SUBAGENT_RECEIPT_KEYS: tuple[str, ...] = (
    "schema_version",
    "client",
    "model",
    "preset",
    "status",
    "verdict",
    "review_decision_token",
    "compaction_detected",
    "peak_input_tokens",
    "exit_code",
    "process_exit_code",
    "error_code",
)


class SnapshotConsistencyError(ValueError):
    """SQLite 只读快照在有界退避重试后仍检测到并发撕裂或完整性校验失败。"""


_WIN_SAFE_NONLINK_REPARSE_TAGS = frozenset({
    0x80000013,  # IO_REPARSE_TAG_DEDUP
    0x80000017,  # IO_REPARSE_TAG_WOF
    *(0x9000001A | (i << 12) for i in range(16)),  # IO_REPARSE_TAG_CLOUD*
})

_WIN_RESERVED_DEVICE_NAMES: frozenset[str] = frozenset({
    "CON",
    "PRN",
    "AUX",
    "NUL",
    "CONIN$",
    "CONOUT$",
    "CLOCK$",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
    "COM\xb9",
    "COM\xb2",
    "COM\xb3",
    "LPT\xb9",
    "LPT\xb2",
    "LPT\xb3",
})

_CLOUD_SYNC_MARKERS = (".tmp.driveupload", ".tmp.drivedownload")
_WIN_EXT_DRIVE_RE = re.compile(r"^\\\\\?\\([A-Za-z]:\\[^/]*)$")
_WIN_DRIVE_ABS_RE = re.compile(r"^[A-Za-z]:[\\/]")
_WIN_NORMAL_DRIVE_RE = re.compile(r"^[A-Za-z]:\\")
_STRICT_SEMVER_RE = re.compile(
    r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z]+(?:\.[0-9A-Za-z]+)*)?(?:\+[0-9A-Za-z]+(?:\.[0-9A-Za-z]+)*)?$"
)


def is_safe_path_string(raw_path: str | Path) -> bool:
    """纯词法前置校验路径字符串：拦截空串、控制字符、'..'、非盘符冒号/ADS、设备/UNC 前缀、尾点尾空格及保留设备名。"""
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

    if not s:
        return False
    for ch in s:
        code = ord(ch)
        if code < 32 or code == 127:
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
        if not (
            len(body) >= 3
            and body[0].isascii()
            and body[0].isalpha()
            and body[1] == ":"
            and body[2] in ("\\", "/")
            and ":" not in body[2:]
        ):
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
    """仅剥离合法的 Windows 本地盘符扩展前缀 \\\\?\\X:\\...（严格拒绝驱动器相对路径 \\\\?\\X:、UNC 与 '..'）。"""
    if os.name != "nt":
        return path
    raw = str(path)
    if raw.startswith("\\\\?\\"):
        m = _WIN_EXT_DRIVE_RE.match(raw)
        if m and is_safe_path_string(raw):
            stripped = Path(m.group(1))
            if ".." not in stripped.parts:
                return stripped
    return path


def win_fs_path(path: Path) -> Path:
    """在 Windows 下对已校验安全的本地盘符绝对路径统一附加 \\\\?\\ 前缀，消除 240 字符阈值命名空间跳变。"""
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
    """将可重配置的标准流设为 UTF-8，避免 Windows 控制台代码页乱码。"""
    for name in ("stdin", "stdout", "stderr"):
        stream = getattr(sys, name, None)
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (OSError, ValueError):
                pass


def sanitize_surrogates(text: str) -> str:
    """替换孤立 UTF-16 代理项，保证 JSON 与 UTF-8 编码不会崩溃。"""
    if not isinstance(text, str):
        return str(text)
    try:
        text.encode("utf-8")
        return text
    except UnicodeEncodeError:
        return text.encode("utf-8", errors="replace").decode("utf-8")


def _posix_sim_win_drive_candidates(clean: Path) -> tuple[Path, ...]:
    raw_s = str(clean)
    norm_s = raw_s.replace("\\", "/")
    p1 = Path(os.path.abspath(raw_s))
    p2 = Path(os.path.abspath(norm_s))
    return (p1,) if p1 == p2 else (p1, p2)


def _is_safe_posix_sim_win_drive(exp: Path, *, check_cwd_ancestors: bool) -> bool:
    """在 POSIX 下校验跨平台模拟 Windows 盘符路径：要求 CWD 祖先无软链，且 CWD 下不存在任何 './X:' 实体或软链。"""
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
    """判定路径是否为符号链接、目录联接或未知重解析点（fail-closed，Windows 统一走 \\\\?\\ 扩展路径）。"""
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
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    attrs = getattr(st, "st_file_attributes", 0)
    if attrs & reparse_flag:
        tag = getattr(st, "st_reparse_tag", None)
        if not isinstance(tag, int) or isinstance(tag, bool) or tag not in _WIN_SAFE_NONLINK_REPARSE_TAGS:
            return True
    return False


def is_safe_local_path(path: Path) -> bool:
    """确认路径词法安全、非远程 UNC、无 '..' 且整条祖先链与自身均无符号链接或非白名单重解析点。"""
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
    return (
        os.name != "nt"
        and len(parts) >= 3
        and parts[0] == "/"
        and parts[1] == "mnt"
        and len(parts[2]) == 1
        and parts[2].isascii()
        and parts[2].isalpha()
    )


def _ensure_safe_parent(path: Path, dir_mode: int | None = None) -> Path:
    if not is_safe_path_string(path):
        raise ValueError(f"拒绝不安全的路径: {path}")
    clean = strip_win_extended_drive(Path(path))
    target = clean.expanduser().absolute()
    if (
        not is_safe_path_string(clean)
        or not is_safe_path_string(target)
        or ".." in clean.parts
        or str(target).startswith(("//", "\\\\"))
        or ".." in target.parts
    ):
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
                    try:
                        os.mkdir(fs_created, dir_mode)
                    except FileExistsError:
                        pass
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
    return stat.S_ISREG(st.st_mode) and (
        st.st_nlink == 1 or (allow_zero_nlink and st.st_nlink == 0 and bool(st.st_ino))
    )


def read_bounded_bytes(
    path: Path,
    limit: int = CODEX_META_MAX_LINE_BYTES,
    *,
    allow_zero_nlink: bool = False,
) -> bytes:
    """安全有界读取独立普通文件（按 limit + 1 判定超限），校验读取前后身份不变。"""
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
        if (
            not os.path.samestat(opened, anchor)
            or opened.st_nlink != anchor.st_nlink
            or not _valid_regular_nlink(opened, allow_zero_nlink=allow_zero_nlink)
        ):
            raise ValueError(f"读取前文件身份变化: {path}")
        raw = fp.read(limit + 1)
    if len(raw) > limit:
        raise ValueError(f"文件超出读取上限 ({limit} 字节): {path}")
    final = fs_target.lstat()
    if (
        not os.path.samestat(final, anchor)
        or final.st_nlink != anchor.st_nlink
        or not _valid_regular_nlink(final, allow_zero_nlink=allow_zero_nlink)
        or final.st_size != len(raw)
        or final.st_mtime_ns != anchor.st_mtime_ns
    ):
        raise ValueError(f"文件超限或读取期间发生变化: {path}")
    return raw


def atomic_write_bytes(
    path: Path,
    data: bytes,
    *,
    reject_hardlink: bool = False,
    allow_zero_nlink: bool = False,
    dir_mode: int | None = None,
) -> None:
    """写入同目录唯一临时文件并原子替换目标路径。"""
    target = _ensure_safe_parent(path, dir_mode=dir_mode)
    if is_reparse_or_link(target):
        raise ValueError(f"拒绝写入链接目标: {target}")
    fs_target = win_fs_path(target)
    if reject_hardlink and fs_target.exists():
        st = fs_target.lstat()
        if not stat.S_ISREG(st.st_mode) or (
            st.st_nlink != 1 and not (allow_zero_nlink and st.st_nlink == 0 and st.st_ino)
        ):
            raise ValueError(f"拒绝覆盖非普通文件或硬链接: {target}")

    tmp_name = f".t{uuid.uuid4().hex[:10]}"
    tmp_path = target.with_name(tmp_name)
    fs_tmp = win_fs_path(tmp_path)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    try:
        fd = os.open(fs_tmp, flags, 0o600 if os.name != "nt" else 0o666)
        with os.fdopen(fd, "wb") as fp:
            fp.write(data)
            fp.flush()
            with contextlib.suppress(OSError):
                os.fsync(fp.fileno())
        os.replace(fs_tmp, fs_target)
    except Exception:
        with contextlib.suppress(OSError):
            fs_tmp.unlink()
        raise


def atomic_write_text(
    path: Path,
    text: str,
    *,
    reject_hardlink: bool = False,
    dir_mode: int | None = None,
) -> None:
    clean = sanitize_surrogates(text)
    atomic_write_bytes(path, clean.encode("utf-8"), reject_hardlink=reject_hardlink, dir_mode=dir_mode)


def atomic_write_json(
    path: Path,
    data: Any,
    *,
    reject_hardlink: bool = False,
    dir_mode: int | None = None,
) -> None:
    rendered = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    atomic_write_text(path, rendered, reject_hardlink=reject_hardlink, dir_mode=dir_mode)


def write_new_bytes(path: Path, data: bytes, *, dir_mode: int | None = None) -> None:
    """严格独占创建新文件，禁止覆盖既有目标或穿过链接。"""
    target = _ensure_safe_parent(path, dir_mode=dir_mode)
    fs_target = win_fs_path(target)
    if os.path.lexists(fs_target):
        raise FileExistsError(f"目标文件已存在: {target}")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(fs_target, flags, 0o600 if os.name != "nt" else 0o666)
    try:
        with os.fdopen(fd, "wb") as fp:
            fp.write(data)
            fp.flush()
    except Exception:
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
    for part in (clean.parent, *clean.parent.parents):
        if any(win_fs_path(part / marker).exists() for marker in _CLOUD_SYNC_MARKERS):
            return True
        name = part.name.casefold()
        if any(
            tok in name
            for tok in (
                "google drive",
                "my drive",
                "shared drives",
                "我的云端硬盘",
                "共享云端硬盘",
                "onedrive",
                "dropbox",
                "icloud",
            )
        ):
            return True
    return False


def _resolve_longest_existing_ancestor(target: Path) -> Path:
    """在确认整条祖先链无符号链接或危险重解析点后，解析最长已存在祖先目录并拼接剩余子路径，消除 8.3 短路径分裂。"""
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
    if os.name == "nt":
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
    lock_path: Path,
    *,
    timeout_sec: float = 2.0,
    dir_mode: int | None = None,
    error_message: str = "未取得文件锁",
) -> Iterator[None]:
    """跨平台非阻塞轮询劝告锁（保留永久 .lock 锚点，加锁后执行 fstat/lstat 二次身份校验）。"""
    deadline = time.monotonic() + max(0.0, timeout_sec)
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    mode = 0o600 if os.name != "nt" else 0o666
    fd: int | None = None
    locked = False

    while True:
        effective = _ensure_safe_parent(_effective_lock_path(lock_path), dir_mode=dir_mode)
        if is_reparse_or_link(effective):
            raise ValueError(f"锁文件路径为链接: {effective}")
        fs_eff = win_fs_path(effective)
        fd = os.open(fs_eff, flags, mode)
        locked = False
        try:
            opened_st = os.fstat(fd)
            try:
                path_st: os.stat_result | None = os.lstat(fs_eff)
            except FileNotFoundError:
                path_st = None
            if (
                not stat.S_ISREG(opened_st.st_mode)
                or opened_st.st_nlink > 1
                or (
                    path_st is not None
                    and (stat.S_ISLNK(path_st.st_mode) or path_st.st_nlink > 1 or is_reparse_or_link(effective))
                )
            ):
                raise ValueError(f"锁文件身份校验未通过: {effective}")
            nlink_pre_ok = (opened_st.st_nlink == 1) if os.name != "nt" else (opened_st.st_nlink <= 1)
            if path_st is None or not nlink_pre_ok or not os.path.samestat(opened_st, path_st):
                os.close(fd)
                fd = None
                if time.monotonic() >= deadline:
                    raise TimeoutError(error_message)
                time.sleep(0.01)
                continue

            if os.name == "nt":
                import msvcrt

                while True:
                    try:
                        os.lseek(fd, 0, os.SEEK_SET)
                        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                        locked = True
                        break
                    except OSError as exc:
                        if exc.errno not in (errno.EACCES, errno.EDEADLK, errno.EAGAIN) or time.monotonic() >= deadline:
                            raise TimeoutError(error_message) from exc
                        time.sleep(0.02)
            else:
                import fcntl

                while True:
                    try:
                        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        locked = True
                        break
                    except OSError as exc:
                        if exc.errno not in (errno.EACCES, errno.EAGAIN) or time.monotonic() >= deadline:
                            raise TimeoutError(error_message) from exc
                        time.sleep(0.02)

            # 加锁成功后二次核对 fstat 与路径 lstat，拦截等待锁期间发生的 unlink 或原子替换竞态
            opened_after = os.fstat(fd)
            try:
                path_after: os.stat_result | None = os.lstat(fs_eff)
            except FileNotFoundError:
                path_after = None
            if (
                not stat.S_ISREG(opened_after.st_mode)
                or opened_after.st_nlink > 1
                or (
                    path_after is not None
                    and (stat.S_ISLNK(path_after.st_mode) or path_after.st_nlink > 1 or is_reparse_or_link(effective))
                )
            ):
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
    fp,
    *,
    start_offset: int = 0,
    max_line_bytes: int = CODEX_META_MAX_LINE_BYTES,
) -> Iterator[tuple[int, int, bytes, bool]]:
    """严格按 LF (0x0A) 切分 JSONL 字节流，返回 (start, end, line_bytes, complete)。"""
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
        complete = chunk.endswith(b"\n")
        yield (offset, end, chunk, complete)
        offset = end


def read_bounded_first_line(
    path: Path,
    max_bytes: int = CODEX_META_HEAD_BYTES,
    *,
    allow_zero_nlink: bool = False,
) -> bytes | None:
    """读取普通文件首行（不超过 max_bytes），用于快速探测会话头并拒绝目录、硬链接或管道节点。"""
    if type(max_bytes) is not int or max_bytes < 0:
        return None
    if not is_safe_path_string(path):
        return None
    clean = strip_win_extended_drive(Path(path))
    if ".." in clean.parts:
        return None
    exp = clean.expanduser()
    if os.name != "nt" and _WIN_DRIVE_ABS_RE.match(str(exp)):
        if not is_safe_local_path(exp):
            return None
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
            if (
                not os.path.samestat(opened, st)
                or opened.st_nlink != st.st_nlink
                or not _valid_regular_nlink(opened, allow_zero_nlink=allow_zero_nlink)
            ):
                return None
            line = fp.readline(max_bytes + 1)
    except OSError:
        return None
    if not line or len(line) > max_bytes:
        return None
    return line


def deep_merge_dict(base: dict[str, Any], overlay: dict[str, Any]) -> dict[str, Any]:
    """递归合并字典，不修改原始入参。"""
    merged = copy.deepcopy(base)
    for key, value in overlay.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = deep_merge_dict(merged[key], value)
        else:
            merged[key] = copy.deepcopy(value)
    return merged


def load_profile_with_local(
    profile_path: Path,
    local_override_path: Path | None = None,
) -> dict[str, Any]:
    """加载公共配置并叠加本机私有覆盖（fleet_profile.local.json）。"""
    base = json.loads(read_bounded_bytes(profile_path, 4 * 1024 * 1024).decode("utf-8-sig"))
    if not isinstance(base, dict):
        raise ValueError(f"配置文件必须为 JSON 对象: {profile_path}")
    env_override = os.environ.get("CAE_FLEET_PROFILE_LOCAL", "").strip()
    local_path = (
        Path(env_override).expanduser()
        if env_override
        else (
            local_override_path.expanduser()
            if local_override_path is not None
            else profile_path.with_name("fleet_profile.local.json").expanduser()
        )
    )
    if is_safe_path_string(local_path):
        local_abs = strip_win_extended_drive(local_path).expanduser().absolute()
        if is_safe_local_path(local_abs) and win_fs_path(local_abs).is_file():
            overlay = json.loads(read_bounded_bytes(local_abs, 4 * 1024 * 1024).decode("utf-8-sig"))
            if isinstance(overlay, dict):
                return deep_merge_dict(base, overlay)
    return base


_TRAILING_GIT_SHA_RE = re.compile(r"-[0-9a-fA-F]{7,64}(?=$|[\s)+])")
_SEMVER_KEY_RE = re.compile(
    r"(?<![0-9A-Za-z._])v?(\d+(?:\.\d+){1,3})(?:-(?![0-9a-f]{7,64}\b)([A-Za-z]+)[.-]?(\d+(?:\.\d+)*)?)?",
    re.I,
)
_EARLY_PRERELEASE_TAGS = frozenset({"dev", "nightly", "canary"})


def parse_version_key(raw: str | None) -> tuple[tuple[int, ...], int, str, tuple[int, ...]] | None:
    """解析语义版本比较键，剥离末尾十六进制提交哈希并保持 dev/nightly < alpha < beta < rc < 正式版序。"""
    if not raw or not isinstance(raw, str):
        return None
    cleaned = _TRAILING_GIT_SHA_RE.sub("", raw.strip())
    m = _SEMVER_KEY_RE.search(cleaned)
    if not m:
        return None
    nums = tuple(int(x) for x in m.group(1).split("."))
    if len(nums) < 4:
        nums = nums + (0,) * (4 - len(nums))
    pre_tag = (m.group(2) or "").lower()
    if not pre_tag:
        stage_rank = 1
    elif pre_tag in _EARLY_PRERELEASE_TAGS:
        stage_rank = -1
    else:
        stage_rank = 0
    pre_nums = tuple(int(x) for x in m.group(3).split(".")) if m.group(3) else ()
    return nums, stage_rank, pre_tag, pre_nums


def read_repo_version(repo_root: Path | None = None) -> str:
    """单源读取仓库顶层 VERSION 文件，校验 UTF-8 无 BOM 单行语义版本号并返回 strip() 字符串。"""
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
    python_exe: str,
    history_script: Path,
    *,
    client: str,
    session_id: str,
    cwd: str,
    transcript_path: str = "",
) -> list[str]:
    """单源构造触发 cae_history.py on-stop 的命令行向量（统一 --key=val 语法消除前导连字符参数注入）。"""
    py_s = str(python_exe).strip()
    cli_s = str(strip_win_extended_drive(Path(history_script)))
    client_s = str(client).strip()
    sid_s = str(session_id)
    cwd_s = str(cwd)
    tp_s = str(transcript_path)
    if not py_s or not cli_s or not client_s:
        raise ValueError("on-stop 参数缺少 python_exe、history_script 或 client")
    for val in (py_s, cli_s, client_s, sid_s, cwd_s, tp_s):
        if "\x00" in val:
            raise ValueError("on-stop 参数禁止包含 NUL 字节")
    return [
        py_s,
        "-I",
        "-B",
        "-X",
        "utf8",
        cli_s,
        ON_STOP_CLI_ARGS[0],
        f"{ON_STOP_CLI_ARGS[1]}={client_s}",
        f"{ON_STOP_CLI_ARGS[2]}={sid_s}",
        f"{ON_STOP_CLI_ARGS[3]}={cwd_s}",
        f"{ON_STOP_CLI_ARGS[4]}={tp_s}",
    ]


_JSON_NUMBER_RE = re.compile(r"-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?")
_JSON_HEX4_RE = re.compile(r"[0-9a-fA-F]{4}")
_JSON_LITERALS: tuple[str, ...] = ("true", "false", "null", "Infinity", "-Infinity", "NaN")


def _scan_json_string_end(text: str, quote_pos: int, limit: int) -> int:
    """按 RFC 8259 扫描从 quote_pos 起始的 JSON 字符串，返回闭合引号后的下标；非法或未闭合返回 -1。"""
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
            if esc == "u":
                if i + 6 <= limit and _JSON_HEX4_RE.fullmatch(text, i + 2, i + 6):
                    i += 6
                    continue
                return -1
            return -1
        if ord(ch) < 0x20:
            return -1
        i += 1
    return -1


def _check_unclosed_json_prefix(
    text: str,
    start: int,
    candidate_idx: int,
    end: int,
) -> tuple[bool, int, bool]:
    """判定 text[start:end] 是否构成合法未闭合外层 JSON 容器且将 candidate_idx 作为内部子值起始。

    返回 (is_wrapping_unclosed, lex_error_pos, saw_quote)。当 lex_error_pos >= 0 且 not saw_quote 时，
    区间 [start, lex_error_pos] 内不存在引号，任何 start < p' <= lex_error_pos 均必在同一词法错误处失败，可线性跳过。
    """
    opener = text[start]
    if opener == "{":
        stack = ["{"]
        state = "OBJ_START"
    elif opener == "[":
        stack = ["["]
        state = "ARR_START"
    else:
        return False, start, False

    i = start + 1
    hit_candidate = False
    saw_quote = False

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
    r"\A(?:"
    r"VERDICT:[ \t]*(APPROVE|REJECT|NEEDS_EVIDENCE)"
    r"|\*\*VERDICT:[ \t]*(APPROVE|REJECT|NEEDS_EVIDENCE)\*\*"
    r"|`VERDICT:[ \t]*(APPROVE|REJECT|NEEDS_EVIDENCE)`"
    r")\Z",
    re.I,
)


def parse_terminal_verdict(text: str) -> str | None:
    """仅解析逆序首个非空行的确定性 VERDICT 标记（仅允许无修饰或成对首尾对称的 **...** / `...`）。"""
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
_LIST_MARKER_RE = re.compile(r"^([ \t]*)(?:[-*+]|\d{1,9}[.)])([ \t]+)")
_LIST_ITEM_EXTRACT_RE = re.compile(r"^[ \t]*(?:[-*+]|\d{1,9}[.)])[ \t]+(.+?)[ \t]*$")
_ATX_HEADING_RE = re.compile(r"^ {0,3}(#{1,6})(?:[ \t]+(.*?))?[ \t]*$")
_ITEM_KV_RE = re.compile(r"^(?!https?://|file://)`?([^`:：\n]+?)`?[ \t]*[:：][ \t]*(.+)$", re.I)


def extract_atx_heading(line: str) -> tuple[int, str] | None:
    """按 CommonMark 0.31 第 4.2 节解析 ATX 标题（支持空标题 `##` 与 `## ###`），返回 `(level, heading_text)`。"""
    m = _ATX_HEADING_RE.match(line)
    if not m:
        return None
    lvl = len(m.group(1))
    rest = (m.group(2) or "").strip(" \t")
    if not rest or re.fullmatch(r"#+", rest):
        return lvl, ""
    htext = re.sub(r"[ \t]+#+$", "", rest).strip(" \t")
    return lvl, htext


def _scan_commonmark_body_lines(lines: list[str], start_lineno: int) -> tuple[list[dict[str, Any]], bool]:
    """按 CommonMark 0.31 规则单趟扫描围栏（>=3 反引号无反引号 info 串 / >=3 波浪线）、4 空格或 Tab 缩进代码块、HTML 注释与引用块。"""
    records: list[dict[str, Any]] = []
    in_fence = False
    fence_char = ""
    fence_len = 0
    in_comment = False
    in_inline_code = 0
    in_indented_code = False
    prev_block_break = True
    list_content_col: int | None = None
    total_lines = len(lines)

    for idx, raw_line in enumerate(lines):
        lineno = start_lineno + idx
        if not in_fence:
            if not in_comment and in_inline_code == 0 and not in_indented_code:
                m_open = _BACKTICK_FENCE_OPEN_RE.match(raw_line) or _TILDE_FENCE_OPEN_RE.match(raw_line)
                if m_open:
                    in_fence = True
                    fence_char = m_open.group(1)[0]
                    fence_len = len(m_open.group(1))
                    list_content_col = None
                    prev_block_break = False
                    records.append({
                        "lineno": lineno,
                        "raw": raw_line,
                        "visible": "",
                        "in_fence": True,
                        "is_fence_delim": True,
                        "in_indented_code": False,
                        "in_quote": False,
                    })
                    continue
        else:
            if re.match(rf"^ {{0,3}}{re.escape(fence_char)}{{{fence_len},}}[ \t]*$", raw_line):
                in_fence = False
                fence_char = ""
                fence_len = 0
                prev_block_break = True
                records.append({
                    "lineno": lineno,
                    "raw": raw_line,
                    "visible": "",
                    "in_fence": True,
                    "is_fence_delim": True,
                    "in_indented_code": False,
                    "in_quote": False,
                })
                continue
            records.append({
                "lineno": lineno,
                "raw": raw_line,
                "visible": "",
                "in_fence": True,
                "is_fence_delim": False,
                "in_indented_code": False,
                "in_quote": False,
            })
            continue

        if not in_comment and in_inline_code == 0:
            if not raw_line.strip():
                prev_block_break = True
                records.append({
                    "lineno": lineno,
                    "raw": raw_line,
                    "visible": "",
                    "in_fence": False,
                    "is_fence_delim": False,
                    "in_indented_code": False,
                    "in_quote": False,
                })
                continue
            indent_cols = _leading_indent_cols(raw_line)
            code_threshold = (list_content_col + 4) if list_content_col is not None else 4
            if indent_cols >= code_threshold and (prev_block_break or in_indented_code):
                in_indented_code = True
                prev_block_break = False
                records.append({
                    "lineno": lineno,
                    "raw": raw_line,
                    "visible": raw_line,
                    "in_fence": False,
                    "is_fence_delim": False,
                    "in_indented_code": True,
                    "in_quote": False,
                })
                continue
            in_indented_code = False

        visible_chars: list[str] = []
        pos = 0
        n = len(raw_line)
        while pos < n:
            if in_inline_code > 0:
                close_bt = _find_matching_backticks(raw_line, pos, in_inline_code)
                if close_bt < 0:
                    visible_chars.append(raw_line[pos:])
                    pos = n
                else:
                    visible_chars.append(raw_line[pos:close_bt])
                    pos = close_bt
                    in_inline_code = 0
            elif in_comment:
                end_c = raw_line.find("-->", pos)
                if end_c < 0:
                    pos = n
                else:
                    in_comment = False
                    pos = end_c + 3
            else:
                start_c = raw_line.find("<!--", pos)
                bt_pos = raw_line.find("`", pos)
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
                        found_later = False
                        for la_idx in range(idx + 1, total_lines):
                            la_line = lines[la_idx]
                            if not la_line.strip() or _BACKTICK_FENCE_OPEN_RE.match(la_line) or _TILDE_FENCE_OPEN_RE.match(la_line):
                                break
                            if _find_matching_backticks(la_line, 0, k) >= 0:
                                found_later = True
                                break
                        if found_later:
                            in_inline_code = k
                            visible_chars.append(raw_line[bt_pos:])
                            pos = n
                        else:
                            visible_chars.append(raw_line[bt_pos:bt_end])
                            pos = bt_end
                elif start_c < 0:
                    visible_chars.append(raw_line[pos:])
                    pos = n
                else:
                    visible_chars.append(raw_line[pos:start_c])
                    in_comment = True
                    pos = start_c + 4

        visible = "".join(visible_chars)
        in_quote = bool(re.match(r"^ {0,3}>", visible))
        if not visible.strip():
            prev_block_break = True
        elif _ATX_HEADING_RE.match(visible):
            list_content_col = None
            prev_block_break = True
        else:
            m_li = _LIST_MARKER_RE.match(visible)
            if m_li:
                marker_col = _leading_indent_cols(m_li.group(1))
                list_content_col = marker_col + len(m_li.group(0)) - len(m_li.group(1))
                prev_block_break = False
            else:
                cur_indent = _leading_indent_cols(visible)
                if list_content_col is not None and cur_indent < list_content_col:
                    list_content_col = None
                prev_block_break = False
        records.append({
            "lineno": lineno,
            "raw": raw_line,
            "visible": visible,
            "in_fence": False,
            "is_fence_delim": False,
            "in_indented_code": False,
            "in_quote": in_quote,
        })
    return records, in_fence


def parse_project_anchors(text: str) -> dict[str, Any]:
    """基于严格 CommonMark 围栏状态机单源解析课题活档案（YAML Frontmatter、ATX 标题、四节/前提列表与键值表）。"""
    if not isinstance(text, str):
        return {
            "valid": False,
            "unclosed_fence": False,
            "has_frontmatter": False,
            "frontmatter": {},
            "active_batch_id": "",
            "last_reorganized_at": "",
            "frontmatter_end_line": 0,
            "frontmatter_errors": [{"code": "ANCHOR_INVALID_INPUT_TYPE"}],
            "scanned_lines": [],
            "h1_lines": [],
            "h2_headings": [],
            "heading_set_kind": None,
            "h2_sections": [],
            "sections_by_name": {},
            "modeling_premise_items": [],
            "modeling_premises": {},
            "pending_parameters": [],
            "rejected_branches": [],
        }

    norm_text = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    all_lines = norm_text.split("\n") if norm_text else []

    has_frontmatter = False
    frontmatter: dict[str, str] = {}
    frontmatter_end_line = 0
    frontmatter_errors: list[dict[str, Any]] = []
    body_start_idx = 0

    if all_lines and all_lines[0].strip() == "---":
        has_frontmatter = True
        close_idx = -1
        for i in range(1, len(all_lines)):
            if all_lines[i].strip() == "---":
                close_idx = i
                break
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
                    frontmatter_errors.append({
                        "code": "ANCHOR_INVALID_METADATA_VALUE",
                        "key": k,
                        "line": i + 1,
                        "value": raw_v.strip(),
                    })
                else:
                    frontmatter[k] = sc_val
            body_start_idx = close_idx + 1

    scanned, unclosed_fence = _scan_commonmark_body_lines(all_lines[body_start_idx:], body_start_idx + 1)

    h1_lines: list[int] = []
    top_headings: list[tuple[int, int, int, str]] = []  # (scanned_idx, lineno, level<=2, heading)
    for s_idx, rec in enumerate(scanned):
        if rec["in_fence"] or rec["in_indented_code"] or rec["in_quote"]:
            continue
        vis = rec["visible"]
        if not vis.strip():
            continue
        parsed_h = extract_atx_heading(vis)
        if parsed_h is not None:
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
        start_line = h_lineno + 1
        end_line = int(body_recs[-1]["lineno"]) if body_recs else h_lineno

        visible_lines: list[str] = []
        prose_recs: list[str] = []
        items: list[str] = []
        kv_pairs: dict[str, str] = {}

        for r in body_recs:
            if r["in_fence"] or r["in_indented_code"]:
                continue
            vis_ln = str(r["visible"])
            visible_lines.append(vis_ln)
            if r["in_quote"]:
                continue
            prose_recs.append(vis_ln)
            m_it = _LIST_ITEM_EXTRACT_RE.match(vis_ln)
            if m_it:
                item_txt = m_it.group(1).strip()
                items.append(item_txt)
                m_ikv = _ITEM_KV_RE.match(item_txt)
                if m_ikv:
                    k_clean = _strip_inline_md_decorations(m_ikv.group(1))
                    v_clean = m_ikv.group(2).strip()
                    if k_clean and v_clean:
                        kv_pairs[k_clean] = v_clean

        p_i = 0
        while p_i + 1 < len(prose_recs):
            ln_a = prose_recs[p_i]
            ln_b = prose_recs[p_i + 1]
            if "|" in ln_a and "|" in ln_b:
                hdr_cells = _split_gfm_cells(ln_a)
                sep_cells = _split_gfm_cells(ln_b)
                if len(hdr_cells) >= 2 and len(hdr_cells) == len(sep_cells) and _is_gfm_delimiter_row(sep_cells):
                    p_i += 2
                    while p_i < len(prose_recs):
                        row_ln = prose_recs[p_i]
                        if not row_ln.strip() or "|" not in row_ln or _ATX_HEADING_RE.match(row_ln):
                            break
                        row_cells = _split_gfm_cells(row_ln)
                        if len(row_cells) >= 2:
                            rk = _strip_inline_md_decorations(row_cells[0])
                            rv = (
                                row_cells[1].strip()
                                if len(row_cells) == 2
                                else " | ".join(c.strip() for c in row_cells[1:] if c.strip())
                            )
                            if rk and rv:
                                kv_pairs[rk] = rv
                        p_i += 1
                    continue
            p_i += 1

        sec_obj: dict[str, Any] = {
            "heading": htext,
            "level": 2,
            "heading_line": h_lineno,
            "start_line": start_line,
            "end_line": end_line,
            "raw_body": "\n".join(str(r["raw"]) for r in body_recs),
            "visible_lines": visible_lines,
            "items": items,
            "kv_pairs": kv_pairs,
        }
        h2_headings.append(htext)
        h2_sections.append(sec_obj)
        if htext not in sections_by_name:
            sections_by_name[htext] = sec_obj

    found_h2_tuple = tuple(h2_headings)
    if found_h2_tuple == REQUIRED_ANCHOR_HEADINGS:
        heading_set_kind: str | None = "required"
    elif found_h2_tuple == LEGACY_ANCHOR_HEADINGS:
        heading_set_kind = "legacy"
    else:
        heading_set_kind = None

    seen_prem_secs: set[int] = set()
    modeling_premise_items: list[str] = []
    modeling_premises: dict[str, str] = {}
    for prem_name in ("modeling_premises", REQUIRED_ANCHOR_HEADINGS[0], LEGACY_ANCHOR_HEADINGS[0]):
        sec = sections_by_name.get(prem_name)
        if sec is not None and id(sec) not in seen_prem_secs:
            seen_prem_secs.add(id(sec))
            modeling_premise_items.extend(sec["items"])
            modeling_premises.update(sec["kv_pairs"])

    seen_pend_secs: set[int] = set()
    pending_parameters: list[str] = []
    for pend_name in ("pending_parameters", REQUIRED_ANCHOR_HEADINGS[2], LEGACY_ANCHOR_HEADINGS[2]):
        sec = sections_by_name.get(pend_name)
        if sec is not None and id(sec) not in seen_pend_secs:
            seen_pend_secs.add(id(sec))
            pending_parameters.extend(sec["items"])

    seen_rej_secs: set[int] = set()
    rejected_branches: list[str] = []
    for rej_name in ("rejected_branches", REQUIRED_ANCHOR_HEADINGS[3], LEGACY_ANCHOR_HEADINGS[3]):
        sec = sections_by_name.get(rej_name)
        if sec is not None and id(sec) not in seen_rej_secs:
            seen_rej_secs.add(id(sec))
            rejected_branches.extend(sec["items"])

    has_unclosed_fm = any(e.get("code") == "ANCHOR_UNCLOSED_FRONTMATTER" for e in frontmatter_errors)
    has_empty_premises_sec = (
        "modeling_premises" in sections_by_name
        and not modeling_premise_items
        and not modeling_premises
    )
    valid = (not unclosed_fence) and (not has_unclosed_fm) and (not has_empty_premises_sec)

    return {
        "valid": valid,
        "unclosed_fence": unclosed_fence,
        "has_frontmatter": has_frontmatter,
        "frontmatter": frontmatter,
        "active_batch_id": frontmatter.get("active_batch_id", ""),
        "last_reorganized_at": frontmatter.get("last_reorganized_at", ""),
        "frontmatter_end_line": frontmatter_end_line,
        "frontmatter_errors": frontmatter_errors,
        "scanned_lines": scanned,
        "h1_lines": h1_lines,
        "h2_headings": h2_headings,
        "heading_set_kind": heading_set_kind,
        "h2_sections": h2_sections,
        "sections_by_name": sections_by_name,
        "modeling_premise_items": modeling_premise_items,
        "modeling_premises": modeling_premises,
        "pending_parameters": pending_parameters,
        "rejected_branches": rejected_branches,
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
    """采集源文件 (st_ino, st_mtime_ns, st_size) 快照指纹，缺失且 optional=True 时返回 None。"""
    try:
        st = win_fs_path(path).lstat()
    except FileNotFoundError:
        if optional:
            return None
        raise
    return (st.st_ino, st.st_mtime_ns, st.st_size)


def _check_sqlite_journal(path: Path, *, allow_zero_nlink: bool) -> None:
    """拒绝非空或非独立普通文件的经典回滚日志 -journal，防止只读快照读取未提交脏页。"""
    if not is_safe_local_path(path):
        raise ValueError(f"SQLite 回滚日志路径不安全: {path}")
    try:
        st = win_fs_path(path).lstat()
    except FileNotFoundError:
        return
    if st.st_size > 0 or not _valid_regular_nlink(st, allow_zero_nlink=allow_zero_nlink):
        raise ValueError(f"SQLite 存在未提交或异常的回滚日志: {path}")


def _rmtree_snap_dir(snap_dir: Path) -> None:
    """清理私有快照临时目录，Windows 下对短暂句柄占用按 (0.01, 0.03, 0.08) 退避重试。"""
    import shutil

    fs_dir = win_fs_path(snap_dir)
    for idx, delay in enumerate((*_WIN_SNAP_CLEANUP_DELAYS, 0.0)):
        try:
            if not fs_dir.exists():
                return
            shutil.rmtree(fs_dir)
            return
        except OSError as exc:
            if (
                os.name == "nt"
                and (getattr(exc, "winerror", None) in (5, 32, 145) or isinstance(exc, PermissionError))
                and idx < len(_WIN_SNAP_CLEANUP_DELAYS)
            ):
                time.sleep(delay)
                continue
            shutil.rmtree(fs_dir, ignore_errors=True)
            return


def _copy_sqlite_member(
    src: Path,
    dst: Path,
    *,
    max_bytes: int,
    allow_zero_nlink: bool,
    optional: bool,
    allow_lock_skip: bool = False,
) -> int:
    """以 O_NOFOLLOW 与 fstat 身份校验分块流式有界复制单个 SQLite 主库或旁文件，返回实际复制字节数。"""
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
        raise ValueError(f"SQLite 文件超出体积上限 ({max_bytes} 字节): {src}")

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
        raise

    fs_dst = win_fs_path(dst)
    wflags = (
        os.O_WRONLY
        | os.O_CREAT
        | os.O_EXCL
        | getattr(os, "O_BINARY", 0)
        | getattr(os, "O_NOFOLLOW", 0)
    )
    wfd: int | None = None
    total = 0
    try:
        opened = os.fstat(rfd)
        if (
            not os.path.samestat(opened, anchor)
            or opened.st_nlink != anchor.st_nlink
            or not _valid_regular_nlink(opened, allow_zero_nlink=allow_zero_nlink)
        ):
            raise ValueError(f"读取前 SQLite 文件身份变化: {src}")
        if opened.st_size > max_bytes:
            raise ValueError(f"SQLite 文件超出体积上限 ({max_bytes} 字节): {src}")
        wfd = os.open(fs_dst, wflags, 0o600 if os.name != "nt" else 0o666)
        while True:
            try:
                chunk = os.read(rfd, _SQLITE_SNAPSHOT_CHUNK)
            except OSError as exc:
                if allow_lock_skip and (
                    exc.errno in (errno.EACCES, errno.EAGAIN)
                    or getattr(exc, "winerror", None) in (32, 33)
                ):
                    os.close(wfd)
                    wfd = None
                    with contextlib.suppress(OSError):
                        fs_dst.unlink()
                    return 0
                raise
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise ValueError(f"SQLite 文件超出体积上限 ({max_bytes} 字节): {src}")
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


def _snapshot_owner(workspace: Path) -> dict[str, Any]:
    clean_ws = strip_win_extended_drive(Path(workspace)).expanduser().absolute()
    return {
        "schema": 1,
        "purpose": "uguard-readonly-sqlite-snapshot",
        "workspace": os.path.normcase(str(clean_ws)),
    }


def clean_sqlite_snapshot_workspace(ws_abs: Path, *, remove: bool = True) -> None:
    """调用方须独占工作目录。核验归属后清理快照成员；无 owner.json 但为空且 mtime > 60s 的崩溃孤儿空目录自动回收。"""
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
    if not members:
        if (time.time() - st.st_mtime) > _ORPHAN_EMPTY_SNAP_TTL_SEC:
            if not os.path.samestat(st, fs_ws.lstat()):
                raise ValueError("SQLite 快照目录身份已变化")
            if remove:
                fs_ws.rmdir()
            return
        raise ValueError("SQLite 快照归属不符")
    if "owner.json" not in members or json.loads(read_bounded_bytes(ws_abs / "owner.json", 16384)) != _snapshot_owner(ws_abs):
        raise ValueError("SQLite 快照归属不符")
    for name in sorted(members, key=lambda item: item == "owner.json"):
        if name == "owner.json" and not remove:
            continue
        path = fs_ws / name
        current = path.lstat()
        if (
            not os.path.samestat(st, fs_ws.lstat())
            or not os.path.samestat(members[name], current)
            or not _valid_regular_nlink(current, allow_zero_nlink=False)
            or not is_safe_local_path(ws_abs / name)
        ):
            raise ValueError("SQLite 快照成员身份已变化")
        path.unlink()
    if remove:
        fs_ws.rmdir()


@contextlib.contextmanager
def readonly_sqlite_snapshot(
    db_path: Path,
    *,
    max_bytes: int = 512 * 1024 * 1024,
    allow_zero_nlink: bool = False,
    workspace_dir: Path | None = None,
) -> Iterator[sqlite3.Connection]:
    """将 SQLite 主库及实际存在的 -wal/-shm 旁文件按总字节预算 max_bytes 复制到私有快照目录并执行只读完整性核验。

    无论是受管 workspace_dir 还是临时 mkdtemp 目录，一律先写入 owner.json 再复制主库、-wal、-shm。
    打开后执行 PRAGMA quick_check(1) == 'ok'；若复制前后文件指纹变化或只读打开/quick_check(1) 失败，
    按有界退避重试至多 3 次（共 4 次尝试），仍失败则清理快照并抛出 SnapshotConsistencyError。
    """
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

    wal_src = Path(str(clean) + "-wal")
    shm_src = Path(str(clean) + "-shm")
    journal_src = Path(str(clean) + "-journal")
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
            if (
                src_nc == ws_nc
                or src_nc.startswith(ws_nc.rstrip("\\/") + os.sep)
                or ws_nc.startswith(src_nc.rstrip("\\/") + os.sep)
            ):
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

    snap_dir: Path | None = None
    conn: sqlite3.Connection | None = None
    max_attempts = len(_SQLITE_SNAP_RETRY_DELAYS) + 1  # 4 attempts: initial + 3 retries
    try:
        for attempt in range(max_attempts):
            if managed_root is not None:
                snap_dir = managed_root
            else:
                snap_dir = Path(tempfile.mkdtemp(prefix="ug_sql_"))
                if os.name != "nt":
                    with contextlib.suppress(OSError):
                        os.chmod(snap_dir, 0o700)
                write_new_bytes(
                    snap_dir / "owner.json",
                    json.dumps(_snapshot_owner(snap_dir)).encode("utf-8"),
                    dir_mode=0o700,
                )

            db_member_name = (
                _SNAP_DB
                if (managed_root is not None or clean.name.lower() == "owner.json")
                else clean.name
            )
            snap_db = snap_dir / db_member_name
            snap_wal = snap_dir / (snap_db.name + "-wal")
            snap_shm = snap_dir / (snap_db.name + "-shm")
            remaining = max_bytes

            before_db = _sqlite_stat_sig(clean, optional=False)
            before_wal = _sqlite_stat_sig(wal_src, optional=True)
            before_shm = _sqlite_stat_sig(shm_src, optional=True)
            _check_sqlite_journal(journal_src, allow_zero_nlink=allow_zero_nlink)

            copied_db = _copy_sqlite_member(
                clean,
                snap_db,
                max_bytes=remaining,
                allow_zero_nlink=allow_zero_nlink,
                optional=False,
            )
            remaining -= copied_db
            copied_wal = _copy_sqlite_member(
                wal_src,
                snap_wal,
                max_bytes=remaining,
                allow_zero_nlink=allow_zero_nlink,
                optional=True,
                allow_lock_skip=False,
            )
            remaining -= copied_wal
            copied_shm = _copy_sqlite_member(
                shm_src,
                snap_shm,
                max_bytes=remaining,
                allow_zero_nlink=allow_zero_nlink,
                optional=True,
                allow_lock_skip=True,
            )
            remaining -= copied_shm

            after_db = _sqlite_stat_sig(clean, optional=False)
            after_wal = _sqlite_stat_sig(wal_src, optional=True)
            after_shm = _sqlite_stat_sig(shm_src, optional=True)
            _check_sqlite_journal(journal_src, allow_zero_nlink=allow_zero_nlink)

            if after_db != before_db or after_wal != before_wal:
                _discard_current_attempt(snap_dir)
                snap_dir = None
                if attempt < len(_SQLITE_SNAP_RETRY_DELAYS):
                    time.sleep(_SQLITE_SNAP_RETRY_DELAYS[attempt])
                    continue
                raise SnapshotConsistencyError(f"复制期间 SQLite 文件身份变化: {db_path}")

            fs_snap_shm = win_fs_path(snap_shm)
            if after_shm != before_shm and fs_snap_shm.exists():
                with contextlib.suppress(OSError):
                    fs_snap_shm.unlink()

            try:
                if fs_snap_shm.exists():
                    try:
                        conn = _open_ro_validated(snap_db)
                    except (sqlite3.DatabaseError, SnapshotConsistencyError):
                        with contextlib.suppress(OSError):
                            fs_snap_shm.unlink()
                        conn = _open_ro_validated(snap_db)
                else:
                    conn = _open_ro_validated(snap_db)
            except (sqlite3.DatabaseError, SnapshotConsistencyError) as exc:
                _discard_current_attempt(snap_dir)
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
            clean_sqlite_snapshot_workspace(managed_root)
        elif snap_dir is not None:
            _rmtree_snap_dir(snap_dir)
