# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""L0 底层安全原语基础模块（Python 3.14 标准库）。

职责仅限：
1. 路径与重解析点安全判定（放行已知 OneDrive、Cloud 与 WOF 非链接标记，其余按链接拒绝）；
2. 同目录唯一临时文件原子读写与新建独占写；
3. 跨平台劝告文件锁（Windows msvcrt 与 POSIX fcntl，云盘路径自动映射至本机锁目录）；
4. 严格 LF 分帧有界 JSONL 读取；
5. `fleet_profile.json` 与 `fleet_profile.local.json` 非破坏性深度合并；
6. 语义版本排序键解析与带前置杂讯标准输出的尾部 JSON 对象提取；
7. SQLite 标识符安全转义与私有临时目录只读快照读取。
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

_WIN_SAFE_NONLINK_REPARSE_TAGS = frozenset({
    0x80000013,  # IO_REPARSE_TAG_DEDUP
    0x80000017,  # IO_REPARSE_TAG_WOF
    *(0x9000001A | (i << 12) for i in range(16)),  # IO_REPARSE_TAG_CLOUD*
})

_CLOUD_SYNC_MARKERS = (".tmp.driveupload", ".tmp.drivedownload")
_WIN_EXT_DRIVE_RE = re.compile(r"^\\\\\?\\([A-Za-z]:\\.*)$")
_WIN_NORMAL_DRIVE_RE = re.compile(r"^[A-Za-z]:\\")
_WIN_LONG_PATH_THRESHOLD = 240


def strip_win_extended_drive(path: Path) -> Path:
    """仅剥离合法的 Windows 本地盘符扩展前缀 \\\\?\\X:\\...（严格拒绝驱动器相对路径 \\\\?\\X:、UNC 与 '..'）。"""
    if os.name != "nt":
        return path
    raw = str(path)
    if raw.startswith("\\\\?\\"):
        if ".." in path.parts:
            return path
        m = _WIN_EXT_DRIVE_RE.match(raw)
        if m:
            stripped = Path(m.group(1))
            if ".." not in stripped.parts:
                return stripped
    return path


def win_fs_path(path: Path) -> Path:
    """对已归一化无 '..' 的 Windows 超长本地盘符绝对路径附加 \\\\?\\ 前缀，确保长路径系统调用稳健。"""
    p = strip_win_extended_drive(path)
    if os.name != "nt":
        return p
    raw = str(p)
    if raw.startswith(("//", "\\\\")) or ".." in p.parts:
        return p
    norm = os.path.normpath(raw)
    if len(norm) >= _WIN_LONG_PATH_THRESHOLD and _WIN_NORMAL_DRIVE_RE.match(norm) and ".." not in Path(norm).parts:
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


def is_reparse_or_link(path: Path) -> bool:
    """判定路径是否为符号链接、目录联接或未知重解析点（fail-closed）。"""
    try:
        st = win_fs_path(path).lstat()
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
    """确认路径为非远程 UNC、无 '..' 且整条祖先链与自身均无符号链接或非白名单重解析点。"""
    try:
        clean = strip_win_extended_drive(path)
        if ".." in clean.parts:
            return False
        p = clean.expanduser().absolute()
        raw = str(p)
        if raw.startswith(("//", "\\\\")) or ".." in p.parts:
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
    clean = strip_win_extended_drive(path)
    target = clean.expanduser().absolute()
    if ".." in clean.parts or str(target).startswith(("//", "\\\\")) or ".." in target.parts:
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
    """安全有界读取独立普通文件，校验读取前后身份不变。"""
    clean = strip_win_extended_drive(path)
    if ".." in clean.parts:
        raise ValueError(f"文件路径不安全: {path}")
    target = clean.expanduser().absolute()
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
    final = fs_target.lstat()
    if (
        len(raw) > limit
        or not os.path.samestat(final, anchor)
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
    clean = strip_win_extended_drive(path)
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


def _effective_lock_path(lock_path: Path) -> Path:
    clean = strip_win_extended_drive(lock_path)
    if ".." in clean.parts:
        raise ValueError(f"拒绝不安全的路径: {lock_path}")
    target = clean.expanduser().absolute()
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
    fs_eff = win_fs_path(effective)
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(fs_eff, flags, 0o600 if os.name != "nt" else 0o666)
    locked = False
    deadline = time.monotonic() + max(0.0, timeout_sec)
    try:
        opened_st = os.fstat(fd)
        path_st = os.lstat(fs_eff)
        nlink_ok = (opened_st.st_nlink == 1) if os.name != "nt" else (opened_st.st_nlink <= 1)
        if (
            stat.S_ISLNK(path_st.st_mode)
            or is_reparse_or_link(effective)
            or not stat.S_ISREG(opened_st.st_mode)
            or not nlink_ok
            or not os.path.samestat(opened_st, path_st)
        ):
            raise ValueError(f"锁文件身份校验未通过: {effective}")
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
    if start_offset > 0 or getattr(fp, "seekable", lambda: False)():
        fp.seek(start_offset)
    offset = start_offset
    while True:
        line_start = offset
        chunk = fp.readline(max_line_bytes + 1)
        if not chunk:
            return
        if len(chunk) > max_line_bytes:
            # 跳过超长行直到下一个换行符，保持 [line_start, offset) 分帧区间单调连续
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


def read_bounded_first_line(path: Path, max_bytes: int = CODEX_META_HEAD_BYTES) -> bytes | None:
    """读取普通文件首行（不超过 max_bytes），用于快速探测会话头并拒绝目录或管道节点。"""
    clean = strip_win_extended_drive(path)
    if ".." in clean.parts:
        return None
    target = clean.expanduser().absolute()
    if not is_safe_local_path(target):
        return None
    fs_target = win_fs_path(target)
    try:
        st = fs_target.lstat()
        if not stat.S_ISREG(st.st_mode):
            return None
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        with os.fdopen(os.open(fs_target, flags), "rb") as fp:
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
    local_path = (
        Path(env_override).expanduser()
        if env_override
        else (
            local_override_path.expanduser()
            if local_override_path is not None
            else profile_path.with_name("fleet_profile.local.json").expanduser()
        )
    )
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


def extract_trailing_json_object(stdout_text: str) -> dict[str, Any] | None:
    """从可能包含前置提示文本的标准输出末尾提取最后一个完整 JSON 字典对象。"""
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


def local_state_receipt_dir(cwd: Path, *, create: bool = False) -> Path | None:
    """单源计算给定工作目录对应的本机回执回退状态目录；create=True 时校验安全路径并创建目录。"""
    base_cwd = strip_win_extended_drive(Path(cwd)).expanduser().absolute()
    norm_key = os.path.normcase(os.path.normpath(str(base_cwd))).replace("\\", "/")
    slug = hashlib.sha256(norm_key.encode("utf-8", errors="replace")).hexdigest()[:16]
    override = os.environ.get("UGUARD_RECEIPT_STATE_DIR", "").strip()
    if override:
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


def _snapshot_owner(workspace: Path) -> dict:
    return {
        "schema": 1,
        "purpose": "uguard-readonly-sqlite-snapshot",
        "workspace": os.path.normcase(str(workspace)),
    }


def clean_sqlite_snapshot_workspace(ws_abs: Path, *, remove: bool = True) -> None:
    """调用方须独占工作目录。先核验归属和全部成员，再逐个删除固定名称的快照文件。"""
    ws_abs = strip_win_extended_drive(ws_abs).expanduser().absolute()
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
    members = {}
    for entry in fs_ws.iterdir():
        if entry.name != "owner.json" and entry.name not in _SNAP_FILES:
            raise ValueError("SQLite 快照目录含未登记成员")
        info = entry.lstat()
        if is_reparse_or_link(strip_win_extended_drive(entry)) or not _valid_regular_nlink(info, allow_zero_nlink=False):
            raise ValueError("SQLite 快照成员类型异常")
        members[entry.name] = info
    if "owner.json" not in members or json.loads(read_bounded_bytes(ws_abs / "owner.json", 16384)) != _snapshot_owner(ws_abs):
        raise ValueError("SQLite 快照归属不符")
    for name in sorted(members, key=lambda item: item == "owner.json"):
        if name == "owner.json" and not remove:
            continue
        path = fs_ws / name
        current = path.lstat()
        if (not os.path.samestat(st, fs_ws.lstat()) or not os.path.samestat(members[name], current)
                or not _valid_regular_nlink(current, allow_zero_nlink=False)
                or not is_safe_local_path(ws_abs / name)):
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
    """将 SQLite 主库及实际存在的 -wal/-shm 旁文件按总字节预算 max_bytes（三者合计）复制到私有临时目录并只读打开。

    复制主库、-wal 与 -shm 前后核对源文件 (st_ino, st_mtime_ns, st_size)；若主库或 -wal 期间发生并发写提交或 checkpoint，
    清理当前临时子目录并在新临时目录重试 1 次（共最多 2 次尝试）；若仅 -shm 发生变化或只读打开校验因 -shm 失配抛出
    OperationalError，则移除快照临时 -shm 后重新以 ?mode=ro 打开。绝不对源库加写锁或写源目录旁文件，退出时退避清理临时目录。
    当调用方在独占写锁保护下传入 workspace_dir 时，复用该单一受管目录并在进入与退出时回收残留副本，防止进程强制终止导致临时目录累积。
    """
    import sqlite3
    import tempfile

    if type(max_bytes) is not int or max_bytes < 0:
        raise ValueError(f"SQLite 体积上限非法: {max_bytes}")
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
        write_new_bytes(ws_abs / "owner.json", json.dumps(_snapshot_owner(ws_abs)).encode(), dir_mode=0o700)
        managed_root = ws_abs

    def _open_ro_validated(target_db: Path) -> sqlite3.Connection:
        c = sqlite3.connect(target_db.as_uri() + "?mode=ro", uri=True)
        try:
            c.execute("PRAGMA trusted_schema = OFF")
            c.execute("PRAGMA query_only = ON")
            c.execute("PRAGMA temp_store = MEMORY")
            c.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchall()
        except BaseException:
            with contextlib.suppress(sqlite3.Error, OSError):
                c.close()
            raise
        return c

    snap_dir: Path | None = None
    conn: sqlite3.Connection | None = None
    try:
        for attempt in range(2):
            if managed_root is not None:
                snap_dir = managed_root
            else:
                snap_dir = Path(tempfile.mkdtemp(prefix="ug_sql_"))
            if os.name != "nt":
                with contextlib.suppress(OSError):
                    os.chmod(snap_dir, 0o700)
            snap_db = snap_dir / (_SNAP_DB if managed_root is not None else clean.name)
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
                if managed_root is not None:
                    clean_sqlite_snapshot_workspace(managed_root, remove=False)
                else:
                    _rmtree_snap_dir(snap_dir)
                snap_dir = None
                if attempt == 0:
                    continue
                raise ValueError(f"复制期间 SQLite 文件身份变化: {db_path}")
            fs_snap_shm = win_fs_path(snap_shm)
            if after_shm != before_shm and fs_snap_shm.exists():
                with contextlib.suppress(OSError):
                    fs_snap_shm.unlink()
            if fs_snap_shm.exists():
                try:
                    conn = _open_ro_validated(snap_db)
                except sqlite3.OperationalError:
                    with contextlib.suppress(OSError):
                        fs_snap_shm.unlink()
                    conn = _open_ro_validated(snap_db)
            else:
                conn = _open_ro_validated(snap_db)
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
