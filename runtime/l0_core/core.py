# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""L0 底层安全原语基础模块（Python 3.14 标准库）。

职责仅限：
1. 路径与重解析点安全判定（放行已知 OneDrive/Cloud/WOF 非链接标记，其余按链接拒绝）；
2. 同目录唯一临时文件原子读写与新建独占写；
3. 跨平台劝告文件锁（Windows msvcrt / POSIX fcntl，云盘路径自动映射至本机锁目录）；
4. 严格 LF 分帧有界 JSONL 读取；
5. `fleet_profile.json` 与 `fleet_profile.local.json` 非破坏性深度合并。
"""

from __future__ import annotations

import contextlib
import copy
import errno
import hashlib
import json
import os
import stat
import sys
import time
import uuid
from pathlib import Path
from typing import Any, Iterator

CODEX_META_HEAD_BYTES = 65536
CODEX_META_MAX_LINE_BYTES = 8 * 1024 * 1024

_WIN_SAFE_NONLINK_REPARSE_TAGS = frozenset({
    0x80000013,  # IO_REPARSE_TAG_DEDUP
    0x80000017,  # IO_REPARSE_TAG_WOF
    *(0x9000001A | (i << 12) for i in range(16)),  # IO_REPARSE_TAG_CLOUD*
})

_CLOUD_SYNC_MARKERS = (".tmp.driveupload", ".tmp.drivedownload")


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
    """替换孤立 UTF-16 代理项，保证 JSON/UTF-8 编码不会崩溃。"""
    if not isinstance(text, str):
        return str(text)
    try:
        text.encode("utf-8")
        return text
    except UnicodeEncodeError:
        return text.encode("utf-8", errors="replace").decode("utf-8")


def is_reparse_or_link(path: Path) -> bool:
    """判定路径是否为符号链接、目录联接或未知重解析点（fail-closed）。"""
    try:
        st = path.lstat()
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
    """确认路径为非远程 UNC、无 '..' 且整条祖先链与自身均无链接/重解析点。"""
    try:
        p = path.expanduser().absolute()
        raw = str(p)
        if raw.startswith(("//", "\\\\")) or ".." in p.parts:
            return False
        return not any(is_reparse_or_link(part) for part in (*reversed(p.parents), p))
    except (OSError, RuntimeError, ValueError):
        return False


def _ensure_safe_parent(path: Path, dir_mode: int | None = None) -> Path:
    target = path.expanduser().absolute()
    if str(target).startswith(("//", "\\\\")) or ".." in target.parts:
        raise ValueError(f"拒绝不安全的路径: {path}")
    for ancestor in reversed(target.parents):
        if is_reparse_or_link(ancestor):
            raise ValueError(f"父目录链路包含链接或重解析点: {ancestor}")
    if target.parent and not target.parent.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        if dir_mode is not None and os.name != "nt":
            with contextlib.suppress(OSError):
                os.chmod(target.parent, dir_mode)
    if is_reparse_or_link(target.parent):
        raise ValueError(f"父目录为链接或重解析点: {target.parent}")
    return target


def read_bounded_bytes(path: Path, limit: int = CODEX_META_MAX_LINE_BYTES) -> bytes:
    """安全有界读取独立普通文件，校验读取前后身份不变。"""
    target = path.expanduser().absolute()
    if not is_safe_local_path(target):
        raise ValueError(f"文件路径不安全: {path}")
    anchor = target.lstat()
    if not stat.S_ISREG(anchor.st_mode) or anchor.st_nlink != 1:
        raise ValueError(f"目标须为无硬链接的普通文件: {path}")
    if anchor.st_size > limit:
        raise ValueError(f"文件超出读取上限 ({limit} 字节): {path}")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(target, flags), "rb") as fp:
        opened = os.fstat(fp.fileno())
        if not os.path.samestat(opened, anchor) or opened.st_nlink != 1:
            raise ValueError(f"读取前文件身份变化: {path}")
        raw = fp.read(limit + 1)
    final = target.lstat()
    if (
        len(raw) > limit
        or not os.path.samestat(final, anchor)
        or final.st_nlink != 1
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
    if reject_hardlink and target.exists():
        st = target.lstat()
        if not stat.S_ISREG(st.st_mode) or (
            st.st_nlink != 1 and not (allow_zero_nlink and st.st_nlink == 0 and st.st_ino)
        ):
            raise ValueError(f"拒绝覆盖非普通文件或硬链接: {target}")

    tmp_name = f".tmp-{uuid.uuid4().hex[:12]}"
    tmp_path = target.with_name(tmp_name)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    try:
        fd = os.open(tmp_path, flags, 0o600 if os.name != "nt" else 0o666)
        with os.fdopen(fd, "wb") as fp:
            fp.write(data)
            fp.flush()
            with contextlib.suppress(OSError):
                os.fsync(fp.fileno())
        os.replace(tmp_path, target)
    except Exception:
        with contextlib.suppress(OSError):
            tmp_path.unlink()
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
    if os.path.lexists(target):
        raise FileExistsError(f"目标文件已存在: {target}")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(target, flags, 0o600 if os.name != "nt" else 0o666)
    try:
        with os.fdopen(fd, "wb") as fp:
            fp.write(data)
            fp.flush()
    except Exception:
        with contextlib.suppress(OSError):
            target.unlink()
        raise


def _local_lock_root() -> Path:
    if os.name == "nt":
        base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData/Local"))
    else:
        base = Path(os.environ.get("XDG_STATE_HOME") or (Path.home() / ".local/state"))
    return base / "cae-runtime" / "locks"


def _is_cloud_sync_path(path: Path) -> bool:
    for part in (path.parent, *path.parent.parents):
        if any((part / marker).exists() for marker in _CLOUD_SYNC_MARKERS):
            return True
        name = part.name.casefold()
        if any(tok in name for tok in ("google drive", "我的云端硬盘", "onedrive", "dropbox", "icloud")):
            return True
    return False


def _effective_lock_path(lock_path: Path) -> Path:
    target = lock_path.expanduser().absolute()
    if _is_cloud_sync_path(target):
        key = hashlib.sha256(os.fsencode(os.path.normcase(str(target)))).hexdigest()[:24]
        return _local_lock_root() / f"{key}.lock"
    return target


@contextlib.contextmanager
def advisory_file_lock(
    lock_path: Path,
    *,
    timeout_sec: float = 2.0,
    dir_mode: int | None = None,
    error_message: str = "未取得文件锁",
) -> Iterator[None]:
    """跨平台非阻塞轮询文件锁。"""
    effective = _ensure_safe_parent(_effective_lock_path(lock_path), dir_mode=dir_mode)
    if is_reparse_or_link(effective):
        raise ValueError(f"锁文件路径为链接: {effective}")
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(effective, flags, 0o600 if os.name != "nt" else 0o666)
    locked = False
    deadline = time.monotonic() + max(0.0, timeout_sec)
    try:
        if os.name == "nt":
            import msvcrt

            if os.fstat(fd).st_size == 0:
                os.write(fd, b"0")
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
        yield
    finally:
        if locked:
            if os.name == "nt":
                import msvcrt

                with contextlib.suppress(OSError):
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            else:
                import fcntl

                with contextlib.suppress(OSError):
                    fcntl.flock(fd, fcntl.LOCK_UN)
        with contextlib.suppress(OSError):
            os.close(fd)


def iter_jsonl_lf_lines(
    fp,
    *,
    start_offset: int = 0,
    max_line_bytes: int = CODEX_META_MAX_LINE_BYTES,
) -> Iterator[tuple[int, int, bytes, bool]]:
    """严格按 LF (0x0A) 切分 JSONL 字节流，返回 (start, end, line_bytes, complete)。"""
    fp.seek(start_offset)
    offset = start_offset
    while True:
        line_start = offset
        chunk = fp.readline(max_line_bytes + 1)
        if not chunk:
            return
        if len(chunk) > max_line_bytes:
            # 跳过超长行直到下一个换行符，保持 [line_start, offset) 分帧区间单调连续
            while chunk and not chunk.endswith(b"\n"):
                chunk = fp.readline(max_line_bytes + 1)
            offset = fp.tell()
            yield (line_start, offset, b"", bool(chunk.endswith(b"\n")))
            continue
        end = offset + len(chunk)
        complete = chunk.endswith(b"\n")
        yield (offset, end, chunk, complete)
        offset = end


def read_bounded_first_line(path: Path, max_bytes: int = CODEX_META_HEAD_BYTES) -> bytes | None:
    """读取普通文件首行（不超过 max_bytes），用于快速探测会话头并拒绝目录或管道节点。"""
    target = path.expanduser().absolute()
    if not is_safe_local_path(target):
        return None
    try:
        st = target.lstat()
        if not stat.S_ISREG(st.st_mode):
            return None
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        with os.fdopen(os.open(target, flags), "rb") as fp:
            if not os.path.samestat(os.fstat(fp.fileno()), st):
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
    local_path = Path(env_override) if env_override else (local_override_path or profile_path.with_name("fleet_profile.local.json"))
    if local_path.is_file() and is_safe_local_path(local_path):
        overlay = json.loads(read_bounded_bytes(local_path, 4 * 1024 * 1024).decode("utf-8-sig"))
        if isinstance(overlay, dict):
            return deep_merge_dict(base, overlay)
    return base
