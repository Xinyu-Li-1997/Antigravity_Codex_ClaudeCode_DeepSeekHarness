# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""私人历史库的本地暂存、逐设备清单、可读副本与全文检索。"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import contextlib
import datetime as dt
import hashlib
from itertools import islice
import json
import ntpath
import os
import posixpath
import re
import secrets
import sqlite3
import stat
import sys
import tempfile
import time
from pathlib import Path
from typing import Iterator

sys.dont_write_bytecode = True

try:
    from runtime.l0_core import core
except ModuleNotFoundError as _exc:
    if not (_exc.name == "runtime" or (_exc.name or "").startswith("runtime.")):
        raise
    import core  # type: ignore[no-redef]


LIBRARY = "科研工作历史"
MARKER = "library.json"
MAX_DOCUMENT = 64 * 1024 * 1024
MAX_PENDING_PACKET = MAX_DOCUMENT * 2 + 1024 * 1024
ANTIGRAVITY_PRODUCTS = ("antigravity", "antigravity-ide", "antigravity-cli")
_HEX = re.compile(r"[0-9a-f]{24}")
_MASK = "[REDACTED]"
_SECRET = re.compile(
    r"(?i)\b(?:sk-|gh[pousr]_|github_pat_|glpat-|eyJ|hf_|xox[baprs]-|ya29\.)[\w.+=/~-]{6,}|"
    r"(?<![A-Za-z0-9_-])(?-i:(?:AKIA|ASIA)[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{35})(?![A-Za-z0-9_-])|"
    r"Bearer[ \t]+[\w.+/=~-]+|"
    r"""(?<![\w.-])['"]?[\w.-]{0,128}(?:token|password|passwd|secret|credential|api[_-]?key|"""
    r"authorization|auth_header|private[_-]?key|session[_-]?id|conversation[_-]?id|thread[_-]?id)"
    r"""['"]?[ \t]*[:=][ \t]*(?:"[^"\n]*"|'[^'\n]*'|[^\n,;]+)"""
)
_LABEL = re.compile(r"[\w][\w .-]{0,59}")
_UUID = re.compile(r"(?i)\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b")
_HOME_PREP_STOP = r"(?:in|at|on|to|for|with|from|and|or|of|by|as|is|into|under|vs)"
_HOME_SEG = r"""[^\\/\s`"')\]}>,;]+"""
_HOME = re.compile(
    rf"(?i)(?:"
    rf"[a-z]:\\+users\\+(?:{_HOME_SEG}(?: (?!{_HOME_PREP_STOP}\b)[a-z\u00c0-\u024f0-9._'-]+){{1,4}}(?=\\)|{_HOME_SEG})"
    rf"|(?:[a-z]:/+users/+|/mnt/[a-z]/users/|/Users/)(?:{_HOME_SEG}(?: (?!{_HOME_PREP_STOP}\b)[a-z\u00c0-\u024f0-9._'-]+){{1,4}}(?=/)|{_HOME_SEG})"
    rf"|/home/(?:{_HOME_SEG})"
    rf"|[\\/]{{2,4}}wsl(?:\.localhost|\$)[\\/]{{1,2}}{_HOME_SEG}[\\/]{{1,2}}home[\\/]{{1,2}}{_HOME_SEG}"
    rf")"
)
_LOCATION = re.compile(
    r"(?i)(?<![\d.])(?:(?:10|127)(?:\.\d{1,3}){3}"
    r"|(?:192\.168|172\.(?:1[6-9]|2\d|3[01])|169\.254|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7]))(?:\.\d{1,3}){2})\b(?!\.\d)"
    r"|\b(?:f[cd][0-9a-f]{2}|fe[89ab][0-9a-f]):[0-9a-f:]+"
    r"|(?<![0-9a-f:-])[0-9a-f]{2}([:-])(?:[0-9a-f]{2}\1){4}[0-9a-f]{2}(?![0-9a-f:-])"
)
PRIVATE_KEY_RE = re.compile(r"-----BEGIN [^-]*PRIVATE KEY-----.*?-----END [^-]*PRIVATE KEY-----", re.S)
# 链接主体遇括号、方括号或引号即止；紧随其后的成对圆括号段及其后续字符一并纳入，避免截断后的查询串逃脱遮蔽，
# 同时不吞并 Markdown 链接末尾的单个右括号。
_LINK = re.compile(r"""(?i)\b[a-z][a-z0-9+.-]*://[^\s<>()\[\]"'`]+(?:\([^\s()<>"'`]*\)[^\s<>()\[\]"'`]*)*""")
_SENSITIVE_FRAGMENT_RE = re.compile(
    r"(?i)#.*(?:token|secret|key|password|passwd|auth|code|state|session|credential|signature|sig|jwt)\s*="
)
_CASE_INSENSITIVE_POSIX_RE = re.compile(r"^(?:/mnt/[a-zA-Z](?:/|$)|//wsl(?:\.localhost|\$)/)", re.I)
_EMAIL = re.compile(r"(?i)[\w.+-]{1,100}@[a-z0-9.-]+\.[a-z]{2,}\b")
_FIELD = re.compile(r"(?i)key|token|secret|password|auth|credential|private|bearer|pass|hash|(?:session|thread|conversation)[_-]?id")


def stream_bounded_lines(
    stream,
    issues: list[str],
    *,
    max_line_bytes: int | None = None,
    max_total_bytes: int | None = None,
):
    """按 LF 有界流式读取字节行；超长单行跳过至行尾并登记 oversize_record，超总上限登记 oversize_session。"""
    line_limit = core.CODEX_META_MAX_LINE_BYTES if max_line_bytes is None else max_line_bytes
    total = 0
    while True:
        line = stream.readline(line_limit + 1)
        if not line:
            return
        total += len(line)
        if max_total_bytes is not None and total > max_total_bytes:
            issues.append("oversize_session")
            return
        if len(line) > line_limit:
            issues.append("oversize_record")
            while line and not line.endswith(b"\n"):
                line = stream.readline(line_limit + 1)
                total += len(line)
                if max_total_bytes is not None and total > max_total_bytes:
                    issues.append("oversize_session")
                    return
            continue
        yield line


def lexical_path_key(raw: str | Path) -> str:
    """生成用于路径排除与项目标识比较的规范词法键（在 Windows 与 WSL 跨盘路径上大小写不敏感）。"""
    val = core.strip_win_extended_drive(Path(raw)) if os.name == "nt" else raw
    text = os.path.normpath(str(val)).replace("\\", "/")
    if os.name == "nt" or _CASE_INSENSITIVE_POSIX_RE.match(text):
        return text.casefold()
    return text


def path_is_relative_to(path: str | Path, base: str | Path) -> bool:
    """词法判断 path 是否位于 base 目录之内，在 Windows 与 WSL /mnt/<drive> 挂载路径上大小写不敏感。"""
    p_str = lexical_path_key(path)
    b_str = lexical_path_key(base)
    if p_str == b_str:
        return True
    p_norm = p_str.rstrip("/")
    b_norm = b_str.rstrip("/")
    if not b_norm:
        return p_str.startswith("/")
    return p_norm == b_norm or p_norm.startswith(b_norm + "/")


def _redact_link(match: re.Match[str]) -> str:
    url = match.group(0)
    if "@" in url or "?" in url or _SENSITIVE_FRAGMENT_RE.search(url):
        return _MASK
    return url


def redact(text: str, identifiers=()) -> str:
    """只导出可见文本。未闭合的私钥块或不可解码字节不能作为安全文本处理。"""
    text = PRIVATE_KEY_RE.sub(_MASK, text)
    if "PRIVATE KEY-----" in text or "\x00" in text:
        raise ValueError("unsafe_text")
    text.encode("utf8")
    text = _LINK.sub(_redact_link, text)
    for pattern in (_SECRET, _HOME, _LOCATION, _EMAIL, _UUID):
        text = pattern.sub(_MASK, text)
    ids = [v for v in dict.fromkeys(identifiers) if isinstance(v, str) and v and v in text]
    if ids:
        joined = "|".join(re.escape(v) for v in sorted(ids, key=len, reverse=True))
        text = re.sub(rf"(?<![\w-])(?:{joined})(?![\w-])", _MASK, text)
    return text


_STOP_ID_LENGTH = 256
_STOP_ID_COUNT = 8


def stop_mask_key(path):
    p = core.strip_win_extended_drive(Path(path))
    # 与 Codex 无头回退身份一致，归档移动不应解除遮蔽。
    source = p.name if p.name.startswith("rollout-") else str(p.absolute())
    return digest(os.path.normcase(source))


def _mask_checksum(entries):
    return fingerprint(json.dumps(entries, sort_keys=True, separators=(",", ":")).encode("ascii"))


def load_stop_masks(path):
    target = safe_path(path)
    if not os.path.lexists(core.win_fs_path(target)):
        return {}
    payload = read_json(target)
    entries = payload.get("entries")
    if (payload.get("schema") != 1 or not isinstance(entries, dict)
            or payload.get("sha256") != _mask_checksum(entries)):
        raise ValueError("invalid_stop_masks")
    return entries


def mask_stop_ids(text, path, cfg, identifier=""):
    """无头转录的事件标识可能仅在 Stop 中出现。按来源保存单向摘要，不把标识当成会话身份。"""
    masks = cfg.setdefault("_stop_masks", {})
    if not masks and not identifier:
        return text
    key = stop_mask_key(path)
    entries = masks.get(key, {})
    if not isinstance(entries, dict) or len(entries) > _STOP_ID_COUNT or (key in masks and not entries):
        raise ValueError("invalid_stop_masks")
    salt = key.encode("ascii") + b"\0"
    if identifier and not _UUID.fullmatch(identifier):
        proof = fingerprint(salt + identifier.encode("utf8"))
        # 宽度的正号表示单一词元，负号表示含标点。超限为永久拒绝标记，不能仅跳过本轮。
        n = len(identifier)
        width = n if re.fullmatch(r"[\w-]+", identifier) else -n
        if proof not in entries:
            if n > _STOP_ID_LENGTH or len(entries) >= _STOP_ID_COUNT:
                entries = {proof: 0}
            else:
                entries[proof] = width
            masks[key] = entries
            # 先持久化脱敏依据，再允许正文进入队列。补扫和回填不改写依据。
            if cfg.get("_mask_path"):
                save(cfg["_mask_path"], {"schema": 1, "entries": masks, "sha256": _mask_checksum(masks)})
        elif entries[proof] != width:
            raise ValueError("invalid_stop_masks")
    if not entries:
        return text
    if not all(re.fullmatch(r"[0-9a-f]{64}", h) and type(n) is int and 0 < abs(n) <= _STOP_ID_LENGTH
               for h, n in entries.items()):
        raise ValueError("invalid_stop_masks")
    # 与 redact 的边界一致。只对本次来源用过的长度计算摘要，同长度的多个标识共用一次扫描。
    found = set()
    widths = set(entries.values())
    if any(n > 0 for n in widths):
        for match in re.finditer(r"[\w-]+", text):
            if match.end() - match.start() in widths:
                value = match[0]
                if value not in found and fingerprint(salt + value.encode("utf8")) in entries:
                    found.add(value)
    for width in (-n for n in widths if n < 0):
        for match in re.finditer(rf"(?<![\w-])(?=(.{{{width}}})(?![\w-]))", text, re.DOTALL):
            value = match[1]
            if value not in found and fingerprint(salt + value.encode("utf8")) in entries:
                found.add(value)
    return redact(text, sorted(found, key=len, reverse=True)) if found else text


def scrub(obj):
    if isinstance(obj, list):
        return [scrub(x) for x in obj]
    if isinstance(obj, dict):
        clean = {}
        next_number = {}
        for key, value in obj.items():
            name = redact(key)
            if name in clean or (name != key and name in obj):
                # 只使用脱敏后的名称和序号。保留输入中原本就有的同名字段及带序号的字段。
                base = name
                number = next_number.get(base, 2)
                while name in clean or name in obj:
                    name = f"{base} ({number})"
                    number += 1
                next_number[base] = number
            clean[name] = _MASK if _FIELD.search(key) else scrub(value)
        return clean
    return redact(obj) if isinstance(obj, str) else obj


def digest(*parts: str) -> str:
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()[:24]


_WIN_RESERVED_NAMES = frozenset({
    "CON", "PRN", "AUX", "NUL",
    *(f"{p}{n}" for p in ("COM", "LPT") for n in (*"0123456789", "\u00b9", "\u00b2", "\u00b3")),
})


def _is_win_reserved_segment(seg: str) -> bool:
    stem = seg.split(".", 1)[0].rstrip(" ").upper()
    if stem in _WIN_RESERVED_NAMES:
        return True
    isreserved = getattr(ntpath, "isreserved", None)
    return bool(isreserved and isreserved(seg))


def label(value: str) -> str:
    if not isinstance(value, str) or not _LABEL.fullmatch(value) or value != redact(value) or value.endswith((".", " ")):
        raise ValueError("invalid_label")
    if _is_win_reserved_segment(value):
        raise ValueError("reserved_label")
    return value


def safe_path(p: Path) -> Path:
    clean = core.strip_win_extended_drive(p)
    if ".." in clean.parts:
        raise ValueError("unsafe_path")
    p = clean.expanduser().absolute()
    if (".." in p.parts or str(p).startswith(("//", "\\\\")) or
            any(core.is_reparse_or_link(x) for x in (*reversed(p.parents), p))):
        raise ValueError("unsafe_path")
    return p


def policy_path(value: str | Path) -> Path:
    """只作词法归一化，比较禁区时不访问规则中指定的目录。"""
    p = core.strip_win_extended_drive(Path(value))
    return Path(os.path.normpath(p.expanduser().absolute()))


def is_antigravity_scratch(path: Path) -> bool:
    """只匹配会话目录下的临时子树。检查路径组件，不跟随链接或访问来源。"""
    parts = core.strip_win_extended_drive(path).absolute().parts
    for i in range(4, len(parts)):
        if (parts[i].casefold() == "scratch" and parts[i - 2].casefold() == "brain"
                and parts[i - 3].casefold() in ANTIGRAVITY_PRODUCTS
                and parts[i - 4].casefold() == ".gemini"):
            return True
    return False


def is_dsh_headless(path: Path, dsh_home: Path, *, dsh_source=False) -> bool:
    """已知是 DSH 的源文件还可能来自以前指定的客户端目录。"""
    path = core.strip_win_extended_drive(path).absolute()
    dsh_abs = core.strip_win_extended_drive(dsh_home).absolute()
    return any(p.name.casefold() == "headless-sessions"
               and (dsh_source or p.parent.name.casefold() == ".dsh" or p.parent == dsh_abs)
               for p in (path, *path.parents))


def _win_volume_is_virtual(drive_root: str) -> bool:
    """通过 Win32 卷类型与文件系统名称识别远程挂载盘或非本地 NTFS 与 ReFS 虚拟云盘（如 Google DriveFS FAT32）。"""
    try:
        import ctypes

        k32 = ctypes.windll.kernel32
        dtype = int(k32.GetDriveTypeW(ctypes.c_wchar_p(drive_root)))
        if dtype in (0, 1):  # DRIVE_UNKNOWN, DRIVE_NO_ROOT_DIR
            return False
        if dtype == 4:  # DRIVE_REMOTE
            return True
        fs_buf = ctypes.create_unicode_buffer(64)
        vol_buf = ctypes.create_unicode_buffer(261)
        ok = k32.GetVolumeInformationW(
            ctypes.c_wchar_p(drive_root),
            vol_buf,
            len(vol_buf),
            None,
            None,
            None,
            fs_buf,
            len(fs_buf),
        )
        if not ok:
            return False
        fs_name = fs_buf.value.strip().upper()
        if fs_name not in ("NTFS", "REFS"):
            return True
        vol_name = vol_buf.value.strip().casefold()
        return any(tok in vol_name for tok in ("google drive", "onedrive", "dropbox", "icloud"))
    except (AttributeError, OSError, ValueError):
        return False


def _posix_mount_is_virtual(target: Path) -> bool:
    """在 POSIX 下通过 /proc/self/mounts 识别 FUSE、DrvFS、9P 或网络云盘挂载点。"""
    best_len = -1
    best_fstype = ""
    target_str = str(target)
    try:
        with open("/proc/self/mounts", "r", encoding="utf-8", errors="replace") as fp:
            for line in fp:
                cols = line.split()
                if len(cols) < 3:
                    continue
                mp = re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), cols[1])
                if target_str == mp or target_str.startswith(mp.rstrip("/") + "/") or mp == "/":
                    if len(mp) > best_len:
                        best_len = len(mp)
                        best_fstype = cols[2].lower()
    except OSError:
        return False
    return best_fstype.startswith("fuse") or best_fstype in {
        "drvfs",
        "9p",
        "cifs",
        "smbfs",
        "davfs",
        "vboxsf",
        "vmhgfs",
    }


def _virtual_drive(path: Path) -> bool:
    # DriveFS 经 Windows 盘符、WSL DrvFS 与 Linux FUSE 云盘挂载均可能返回零链接计数或固定挂载权限。
    target = core.strip_win_extended_drive(path).expanduser().absolute()
    if os.name == 'nt':
        if not re.fullmatch(r'[A-Za-z]:', target.drive):
            return False
        return core._is_cloud_sync_path(target) or _win_volume_is_virtual(f"{target.drive}\\")
    if len(target.parts) >= 4 and target.parts[1] == 'mnt' and bool(re.fullmatch('[a-zA-Z]', target.parts[2])):
        return mounted(target)
    return core._is_cloud_sync_path(target) or _posix_mount_is_virtual(target)


def regular(path: Path, *, cloud=False) -> os.stat_result:
    target = safe_path(path)
    st = core.win_fs_path(target).lstat()
    if not stat.S_ISREG(st.st_mode) or (st.st_nlink != 1 and not (
            cloud and st.st_nlink == 0 and st.st_ino and _virtual_drive(target))):
        raise ValueError("unsafe_file")
    return st


def read_bytes(
    path: Path,
    limit: int = MAX_DOCUMENT,
    *,
    max_bytes: int | None = None,
    cloud=False,
) -> bytes:
    effective_limit = limit if max_bytes is None else max_bytes
    target = safe_path(path)
    fs_path = core.win_fs_path(target)
    st = regular(target, cloud=cloud)
    if st.st_size > effective_limit:
        raise ValueError("oversize")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(fs_path, flags), "rb") as f:
        opened = os.fstat(f.fileno())
        if not os.path.samestat(st, opened) or opened.st_nlink != st.st_nlink:
            raise ValueError("source_changed")
        data = f.read(st.st_size + 1)
    after = regular(target, cloud=cloud)
    if (not os.path.samestat(st, after) or len(data) != st.st_size
            or (st.st_size, st.st_mtime_ns, st.st_nlink) != (after.st_size, after.st_mtime_ns, after.st_nlink)):
        raise ValueError("source_changed")
    return data


def read_json(path: Path, *, max_bytes: int = MAX_DOCUMENT, cloud=False) -> dict:
    value = json.loads(read_bytes(path, max_bytes=max_bytes, cloud=cloud).decode("utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError("invalid_metadata")
    return value


def save(path: Path, data: dict):
    core.atomic_write_json(safe_path(path), data, dir_mode=0o700, reject_hardlink=True)


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def state_path() -> Path:
    """只确定状态目录的词法路径。入口须先检查禁区，再探测链接和文件。"""
    override = os.getenv("UGUARD_HISTORY_STATE_DIR")
    if override:
        return policy_path(override)
    if os.name == "nt" and os.getenv("LOCALAPPDATA"):
        base = Path(os.environ["LOCALAPPDATA"])
    else:
        base = Path.home() / ".local/state"
    return policy_path(base / "cae-harness/history")


def mounted(path: Path) -> bool:
    """WSL 的驱动器路径未挂载时，不能用本地目录代替云盘。"""
    if os.name == "posix" and len(path.parts) >= 3 and path.parts[1] == "mnt" and len(path.parts[2]) == 1:
        drive = Path(*path.parts[:3])
        return drive.is_mount()
    return True


def _cloud_atomic_write_bytes(path: Path, data: bytes) -> None:
    """向云盘库目标原子写入字节；兼容虚拟挂载盘 st_nlink==0 与不支持 POSIX chmod 的挂载层，拒绝链接与硬链接。"""
    target = safe_path(path)
    fs_target = core.win_fs_path(target)
    is_cloud_mount = _virtual_drive(target)
    allow_zero = False
    if os.path.lexists(fs_target):
        st = regular(target, cloud=True)
        allow_zero = bool(st.st_nlink == 0 and st.st_ino and is_cloud_mount)
    eff_dir_mode: int | None = 0o700
    if os.name != "nt" and is_cloud_mount:
        fs_parent = core.win_fs_path(target.parent)
        if os.path.lexists(fs_parent):
            try:
                pst = fs_parent.lstat()
                if (
                    stat.S_ISDIR(pst.st_mode)
                    and not stat.S_ISLNK(pst.st_mode)
                    and (not hasattr(os, "getuid") or pst.st_uid == os.getuid())
                    and (pst.st_mode & 0o077) != 0
                ):
                    with contextlib.suppress(OSError):
                        os.chmod(fs_parent, 0o700)
                    if (fs_parent.lstat().st_mode & 0o077) != 0:
                        eff_dir_mode = None
            except OSError:
                pass
    core.atomic_write_bytes(target, data, reject_hardlink=True, allow_zero_nlink=allow_zero, dir_mode=eff_dir_mode)


def diagnose_offline_reason(cfg: dict) -> str:
    """纯只读诊断云盘历史库离线原因，不执行外部挂载、提权或写入操作。"""
    raw_dest = cfg.get("dest")
    if not isinstance(raw_dest, str) or not raw_dest.strip():
        return "destination_missing"
    dest = core.strip_win_extended_drive(Path(raw_dest))
    if (
        os.name == "posix"
        and len(dest.parts) >= 3
        and dest.parts[0] in ("/", "\\")
        and dest.parts[1] == "mnt"
        and len(dest.parts[2]) == 1
        and dest.parts[2].isascii()
        and dest.parts[2].isalpha()
    ):
        drive_root = Path("/mnt") / dest.parts[2]
        try:
            drive_root.lstat()
            is_mounted = drive_root.is_mount()
        except OSError:
            return "wsl_drvfs_unmounted"
        if not is_mounted:
            return "wsl_drvfs_unmounted"
    try:
        st = core.win_fs_path(dest).lstat()
    except FileNotFoundError:
        return "destination_missing"
    except OSError:
        return "destination_unreachable"
    if not stat.S_ISDIR(st.st_mode):
        return "destination_missing"
    try:
        has_marker = core.win_fs_path(dest / LIBRARY / MARKER).exists()
    except OSError:
        return "destination_unreachable"
    if not has_marker:
        return "library_marker_missing"
    return "library_verification_failed"


def enroll(dest: Path, expected: str | None, dry: bool, *, expected_sha256=None) -> str:
    dest = safe_path(dest)
    if not mounted(dest) or not core.win_fs_path(dest).is_dir():
        raise ValueError("missing_destination")
    base = safe_path(dest / LIBRARY)
    marker = base / MARKER
    fs_base = core.win_fs_path(base)
    fs_marker = core.win_fs_path(marker)
    if fs_marker.exists():
        raw = read_bytes(marker, cloud=True)
        if expected_sha256 is not None and fingerprint(raw) != expected_sha256:
            raise ValueError("wrong_library")
        data = json.loads(raw.decode("utf-8-sig"))
        if not isinstance(data, dict):
            raise ValueError("invalid_metadata")
        key = data.get("library")
        if (data.get("schema") != 1 or not isinstance(key, str) or not _HEX.fullmatch(key)
                or expected and key != expected):
            raise ValueError("wrong_library")
        return key
    if expected_sha256 is not None or expected or fs_base.exists():
        raise ValueError("unrecognized_library")
    key = secrets.token_hex(12)
    if not dry:
        fs_base.mkdir(mode=0o700)
        marker_bytes = (json.dumps({"schema": 1, "library": key}, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        _cloud_atomic_write_bytes(marker, marker_bytes)
        readme_text = (
            "# 科研工作历史\n\n按项目、设备、环境、客户端和年月浏览。无明确归属的资料分别列入独立对话和待确认项目。"
            "历史修订留在原记录旁。同步状态仅表示设备已写入或读回了相应文件。\n\n"
            "本目录含逐轮对话和研究资料。请仅在私人空间中使用，不要公开分享。\n"
        )
        _cloud_atomic_write_bytes(base / "README.md", readme_text.encode("utf-8"))
    return key


def check_destination(cfg):
    try:
        dest = safe_path(Path(cfg['dest']))
        return enroll(dest, cfg['library'], True,
                      expected_sha256=cfg.get('library_sha256')) == cfg['library']
    except (ValueError, OSError, RecursionError):
        return False


def checked_write(cfg, rel, data):
    if not check_destination(cfg):
        raise OSError("offline")
    root = safe_path(Path(cfg['dest']) / LIBRARY)
    p = safe_path(root / rel)
    if not p.is_relative_to(root):
        raise ValueError("outside_library")
    for component in reversed(p.parents):
        if component.is_relative_to(root) and component != root:
            core.win_fs_path(component).mkdir(mode=0o700, exist_ok=True)
    if not check_destination(cfg):
        raise OSError("offline")
    _cloud_atomic_write_bytes(p, data)


def fingerprint(data):
    return hashlib.sha256(data).hexdigest()


def make_path(item):
    kind = item['kind']
    if kind not in ("项目", "独立对话", "待确认项目"):
        raise ValueError("bad_bucket")
    month = item['month']
    if not re.fullmatch(r"\d{4}-(?:0[1-9]|1[0-2])|未知时间", month):
        raise ValueError("bad_month")
    folders = [kind]
    if kind == '独立对话':
        if item.get('project') != 'unassigned':
            raise ValueError("invalid_independent_project")
    else:
        folders.append(label(item['project']))
    folders.extend(label(item[k]) for k in ('device', 'side', 'client'))
    key = label(item["key"])
    if item.get("revision"):
        if not re.fullmatch(r"[0-9a-f]{64}", item["sha256"]):
            raise ValueError("invalid_revision")
        return '/'.join([*folders, month, '历史修订', key + '-' + item["sha256"][:16] + '.md'])
    return '/'.join([*folders, month, key + '.md'])


def pending_paths(state):
    """待交付路径即使与上次在线摘要相同，本轮仍须核对最新正文。"""
    paths = set()
    for raw_file in core.win_fs_path(safe_path(state / "pending")).glob("*.json"):
        file = core.strip_win_extended_drive(raw_file)
        try:
            paths.add(make_path(read_json(file, max_bytes=MAX_PENDING_PACKET)["item"]))
        except (OSError, ValueError, TypeError, KeyError, RecursionError):
            # 交付阶段统一报告损坏的暂存记录。
            continue
    return paths


def _next_order(state):
    """在历史库写锁内分配序号，避免时钟回拨、文件时间精度和重复内容改变交付顺序。"""
    clock = safe_path(state / "pending-order.json")
    if core.win_fs_path(clock).exists():
        previous = read_json(clock)["order"]
        if type(previous) is not int or previous < 0:
            raise ValueError("invalid_pending_order")
    else:
        previous = 0
        for raw_file in core.win_fs_path(safe_path(state / "pending")).glob("*.json"):
            file = core.strip_win_extended_drive(raw_file)
            try:
                order = read_json(file, max_bytes=MAX_PENDING_PACKET).get("order", core.win_fs_path(file).lstat().st_mtime_ns)
                if type(order) is int:
                    previous = max(previous, order)
            except (OSError, ValueError, TypeError, RecursionError):
                continue
    order = max(time.time_ns(), previous + 1)
    save(clock, {"order": order})
    return order


def _pending_origins(packet):
    """旧记录只区分首个源文件，合并后的其余路径可能是源文件或工作目录。"""
    origins = packet.get("origins", [])
    files = packet.get("source_files", origins[:1] if isinstance(origins, list) else [])
    if (not isinstance(origins, list) or not isinstance(files, list)
            or not all(isinstance(p, str) and p for p in origins)
            or files[:1] != origins[:1] or not all(p in origins for p in files)):
        raise ValueError("damaged_pending")
    return origins, files


def _scratch_source(paths):
    return any(is_antigravity_scratch(Path(os.path.normpath(p))) for p in paths)


def _permitted_origins(packet, exclude, blocked_dsh_home):
    """入队与交付共用同一判据。当前正文相同不能补足旧件缺失的来源证据。"""
    raw, files = _pending_origins(packet)
    if (_scratch_source(files)
            or ("source_files" not in packet and _scratch_source(raw[1:]))
            or (not raw and (exclude or blocked_dsh_home is not None
                             or packet["item"]["client"] in ("antigravity", "dsh")))
            or (packet.get("origins_format") != 2 and (exclude or blocked_dsh_home is not None))):
        return None
    origins = [Path(os.path.normpath(value)) for value in raw]
    if any(path_is_relative_to(p, x) for p in origins for x in exclude):
        return None
    dsh_files = set()
    if packet["item"]["client"] == "dsh":
        dsh_files.update(files if "source_files" in packet else raw)
    if blocked_dsh_home is not None and any(
            is_dsh_headless(p, blocked_dsh_home, dsh_source=source in dsh_files)
            for p, source in zip(origins, raw)):
        return None
    return origins


def queue(state, item, text, dry, *, exclude=(), blocked_dsh_home=None):
    data = text.encode("utf8")
    if len(data) > MAX_DOCUMENT:
        raise ValueError("document_oversize")
    info = {k: v for k, v in item.items() if k != "_sources"}
    info.update(path=make_path(item), sha256=fingerprint(data))
    origins = item.get("_sources", [])
    packet = {"item": info, "body": text, "origins": origins, "source_files": origins[:1], "origins_format": 2}
    if _permitted_origins(packet, exclude, blocked_dsh_home) is None:
        raise ValueError("excluded_source")
    if not dry:
        # 不同来源或工作目录需要独立核对。旧式文件名仍由 flush 遍历，原件不改写。
        target = safe_path(state / 'pending' / (digest(info['path'], info['sha256'], origins) + ".json"))
        old = read_json(target, max_bytes=MAX_PENDING_PACKET) if core.win_fs_path(target).exists() else None
        if old is not None:
            if (old["body"] != text or old["item"] != info or old.get("origins_format") != 2
                    or _pending_origins(old) != (origins, origins[:1])):
                raise ValueError("damaged_pending")
            if "append_base_bytes" in old:
                packet["append_base_bytes"] = old["append_base_bytes"]
        packet["order"] = _next_order(state)
        save(target, packet)
    return info


def owner(cfg):
    return label(cfg['device']) + "-" + label(cfg['side'])


def load_ledger(cfg, source):
    root = safe_path(Path(cfg['dest']) / LIBRARY)
    name = safe_path(root / '同步状态' / (source + '.json'))
    if not core.win_fs_path(name).is_file() and source == owner(cfg):
        return {"schema": 1, "library": cfg['library'], "docs": {}, "readback": {}}
    ledger = read_json(name, cloud=True)
    if (ledger.get("schema") != 1 or ledger.get("library") != cfg["library"]
            or not isinstance(ledger.get('docs'), dict) or not isinstance(ledger.get('readback'), dict)):
        raise ValueError("invalid_manifest")
    for rel, item in ledger["docs"].items():
        if (not isinstance(item, dict) or owner(item) != source or rel != item["path"] or make_path(item) != rel
                or not isinstance(item.get("stamp"), str)
                or not isinstance(item.get("project"), str)
                or not re.fullmatch(r"[0-9a-f]{64}", item["sha256"])):
            raise ValueError("untrusted_manifest")
    return ledger


def _sources(cfg):
    root = safe_path(Path(cfg['dest']) / LIBRARY / '同步状态')
    fs_root = core.win_fs_path(root)
    return sorted(path.stem for path in fs_root.glob("*.json")) if fs_root.is_dir() else []


def _checkpoint(state, cfg):
    # 不在云盘中登记本机目录。每个来源仅保存上次成功回读的路径及正文摘要。
    return safe_path(state / ("manifest-" + digest(cfg["library"], owner(cfg)) + ".json"))


def _hashes(ledger):
    return {rel: row["sha256"] for rel, row in ledger["docs"].items()}


def _ledger_digest(ledger):
    return fingerprint(json.dumps(ledger, sort_keys=True, ensure_ascii=False).encode())


def _index_preserved(db, cfg, docs):
    """升级时允许正常的追加及有旧版原文可回读的改写，拒绝同路径的内容回退。"""
    root = safe_path(Path(cfg["dest"]) / LIBRARY)
    for path, text in db.execute("SELECT path,body FROM docs WHERE owner=?", (owner(cfg),)):
        row = docs.get(path)
        if row is None:
            return False
        old = text.encode("utf8")
        sha = fingerprint(old)
        if sha == row["sha256"]:
            continue
        raw = read_bytes(root / path, cloud=True)
        if fingerprint(raw) != row["sha256"]:
            return False
        if not raw.startswith(old):
            version = make_path({**row, "revision": True, "sha256": sha})
            if docs.get(version, {}).get("sha256") != sha or read_bytes(root / version, cloud=True) != old:
                return False
    return True


def _can_publish(state, cfg, ledger, issues, *, rebuild_from=None, readonly=False, prior=None):
    """来源由一个环境独占。云盘回退或清单未到齐时，连回读回执也不能覆盖。"""
    checkpoint = _checkpoint(state, cfg)
    fs_checkpoint = core.win_fs_path(checkpoint)
    current = _hashes(ledger)
    present = core.win_fs_path(safe_path(Path(cfg["dest"]) / LIBRARY / "同步状态" / (owner(cfg) + ".json"))).is_file()
    intent = safe_path(checkpoint.with_suffix(".publishing"))
    fs_intent = core.win_fs_path(intent)
    if present and fs_intent.exists() and read_json(intent).get("sha256") == _ledger_digest(ledger):
        # 已写出清单而本机确认中断。只接受与本次拟写内容完全一致的回读。
        if not readonly:
            save(checkpoint, current)
            fs_intent.unlink()
        return True
    if fs_checkpoint.exists():
        previous = read_json(checkpoint)
        if previous == current and present:
            return True
        # 只能在显式全量复查时，从本次重新读到的完整原件恢复丢失的清单。
        # 旧合卷或历史修订无从重建时保留原检查点，等待挂载恢复。
        if (rebuild_from is not None and not present and not current and previous
                and all(rebuild_from.get(p) == sha for p, sha in previous.items())):
            return True
        issues.append("owner_manifest_regressed")
        return False
    # 从没有检查点的版本升级时，先对照本机索引，防止把已有来源当成首次接入。
    index = safe_path(state / "index.sqlite3")
    if prior is not None:
        if not _index_preserved(prior, cfg, ledger["docs"]):
            issues.append("owner_manifest_regressed")
            return False
    elif core.win_fs_path(index).exists():
        db = _open_existing(index)
        try:
            # 查询状态只检查索引路径，不读取跨项目正文。
            if readonly:
                known = db.execute("SELECT path FROM docs WHERE owner=?", (owner(cfg),))
                kept = all(path in current for path, in known)
            else:
                kept = _index_preserved(db, cfg, ledger["docs"])
            if not kept:
                issues.append("owner_manifest_regressed")
                return False
        finally:
            db.close()
    if present and not readonly:
        save(checkpoint, current)
    return True


def _publish(state, cfg, ledger, original):
    source = owner(cfg)
    if load_ledger(cfg, source) != original:
        raise ValueError("owner_manifest_changed")
    ledger["updated"] = now()
    checkpoint = _checkpoint(state, cfg)
    intent = safe_path(checkpoint.with_suffix(".publishing"))
    save(intent, {"sha256": _ledger_digest(ledger)})
    checked_write(cfg, Path("同步状态") / (source + ".json"), json.dumps(ledger, ensure_ascii=False).encode())
    if load_ledger(cfg, source) != ledger:
        raise ValueError("owner_manifest_unconfirmed")
    save(checkpoint, _hashes(ledger))
    core.win_fs_path(intent).unlink()


def _deliver_pending_doc(cfg: dict, root: Path, docs: dict, file: Path, packet: dict, rel: str) -> tuple[Path, dict, int]:
    """向云盘目标交付单份暂存文档；仅并发不同目标路径，清单状态由主线程汇总更新。"""
    row = packet["item"]
    raw = packet["body"].encode("utf8")
    changes = {}
    content = safe_path(root / rel)
    prev = docs.get(rel)
    if core.win_fs_path(content).exists():
        previous = read_bytes(content, cloud=True)
        if previous == raw:
            # 上次可能在正文写入后、清单发布前中断。须能回证旧正文。
            if prev and prev["sha256"] != row["sha256"]:
                size = packet.get("append_base_bytes")
                if not (type(size) is int and 0 <= size < len(raw)
                        and fingerprint(raw[:size]) == prev["sha256"]):
                    archived = {**prev, "revision": True}
                    version = make_path(archived)
                    old = safe_path(root / version)
                    if not core.win_fs_path(old).exists():
                        raise ValueError("missing_previous_document")
                    if fingerprint(read_bytes(old, cloud=True)) != prev["sha256"]:
                        raise ValueError("revision_changed")
                    changes[version] = {**archived, "path": version}
            return file, {**changes, rel: row}, 0
        if not prev or fingerprint(previous) != prev["sha256"]:
            raise ValueError("destination_changed")
        if raw.startswith(previous):
            # 仅在本机记录追加前的长度，恢复时仍须用旧清单摘要核实前缀。
            save(file, {**packet, "append_base_bytes": len(previous)})
        else:
            old_record = {**prev, "revision": True}
            version = make_path(old_record)
            old = safe_path(root / version)
            if not core.win_fs_path(old).exists():
                checked_write(cfg, version, previous)
            if read_bytes(old, cloud=True) != previous:
                raise ValueError("revision_changed")
            changes[version] = {**old_record, "path": version}
    elif prev and prev["sha256"] != row["sha256"]:
        # 云端原件暂缺时，不能把改写或可能的追加当作首次写入。
        raise ValueError("missing_previous_document")
    checked_write(cfg, rel, raw)
    if read_bytes(content, cloud=True) != raw:
        raise ValueError("destination_changed")
    changes[rel] = row
    return file, changes, 1


def _apply_project_reclassifications(
    docs: dict,
    moves: dict,
    verified_sources: dict | None,
    observations,
) -> None:
    """仅在本端来源已重新核对且新旧清单摘要均吻合时声明课题归属变更，旧文件原位保留。"""
    for old, move in moves.items():
        row = docs.get(old)
        if not row:
            continue
        if move is None:
            if "reclassified_to" in row:
                docs[old] = {k: v for k, v in row.items() if k != "reclassified_to"}
            continue
        target, proof = move
        if row.get("reclassified_to") == target:
            continue
        if (proof == row["sha256"] and verified_sources and target in verified_sources
                and docs.get(target, {}).get("sha256") == verified_sources[target]):
            docs[old] = {**row, "reclassified_to": target}
            if observations is not None:
                observations["project_reclassified"] += 1
        elif observations is not None:
            observations["project_reclassification_unverified"] += 1


def flush(state, cfg, issues, *, selected=None, verified_sql=None, verified_sources=None, rebuild=False,
          blocked_dsh_home=None, observations=None):
    """先保存本地副本，再向已核实的设备目录写入。任何失败均保留待补数据。"""
    root = safe_path(Path(cfg["dest"]) / LIBRARY)
    src = owner(cfg)
    ledger = load_ledger(cfg, src)
    if not _can_publish(state, cfg, ledger, issues, rebuild_from=verified_sources if rebuild else None):
        return 0
    original = {**ledger, "docs": ledger["docs"].copy()}
    docs = ledger["docs"]
    pending = safe_path(state / "pending")
    dirty = []
    written = 0
    invalid = (ValueError, KeyError, OSError, TypeError, RecursionError)
    superseded_sql = []
    files = []
    for raw_file in core.win_fs_path(pending).glob("*.json"):
        file = core.strip_win_extended_drive(raw_file)
        try:
            packet = read_json(file, max_bytes=MAX_PENDING_PACKET)
            order = packet.get("order", core.win_fs_path(file).lstat().st_mtime_ns)
            if type(order) is not int or order < 0:
                raise ValueError("invalid_pending_order")
            files.append((order, str(file), file, packet))
        except invalid:
            issues.append("pending_or_destination_invalid")
    files.sort(key=lambda entry: (entry[0], entry[1]))

    batch = {}
    failed_groups = set()
    staged = set()
    rebuilding = rebuild and "updated" not in original

    def finish():
        count = 0
        for group, pending_write in batch.items():
            try:
                path, changes, n = pending_write.result()
                docs.update(changes)
                staged.update(changes)
                dirty.append(path)
                count += n
            except invalid as exc:
                failed_groups.add(group)
                issues.append("missing_previous_document" if str(exc) == "missing_previous_document"
                              else "pending_or_destination_invalid")
        batch.clear()
        return count

    def commit():
        nonlocal original
        if (written and dirty) or ledger != original or "updated" not in original:
            _publish(state, cfg, ledger, original)
            original = {**ledger, "docs": docs.copy()}
        # 写入返回后，云盘仍可能暂时丢失正文或清单。核实本批正文、修订与清单后再移除暂存。
        for rel in staged:
            if fingerprint(read_bytes(root / rel, cloud=True)) != docs[rel]["sha256"]:
                raise ValueError("destination_changed")
        if (dirty or superseded_sql) and (not check_destination(cfg) or load_ledger(cfg, src) != ledger):
            raise ValueError("owner_manifest_unconfirmed")
        for file in dirty:
            regular(file)
            core.win_fs_path(file).unlink()
        dirty.clear()
        staged.clear()

    with ThreadPoolExecutor(max_workers=6) as pool:
        volume = 0
        for order, _fname, file, packet in files:
            try:
                row = packet["item"]
                raw = packet["body"].encode("utf8")
                if len(raw) > MAX_DOCUMENT:
                    raise ValueError("document_oversize")
                rel = make_path(row)
                if selected is not None and rel not in selected:
                    continue
                origins = _permitted_origins(packet, cfg["exclude"], blocked_dsh_home)
                if origins is None or any(p in cfg.get("_denied_sources", ()) for p in origins):
                    issues.append("pending_excluded")
                    continue
                if cfg.get("_stop_masks") and any(
                        mask_stop_ids(packet["body"], p, cfg) != packet["body"]
                        for p in _pending_origins(packet)[1]):
                    # 已有离线副本若缺少新识别的遮蔽，保留在本机等待单独复核。
                    issues.append("pending_excluded")
                    continue
                if (row["path"] != rel or owner(row) != src or row["sha256"] != fingerprint(raw)
                        or packet.get("order", core.win_fs_path(file).lstat().st_mtime_ns) != order):
                    raise ValueError("damaged_pending")
                # 转录缺失后，旧暂存的项目归属也须由本次补录独立核实。
                if (row["client"] == "codex" and row["key"].partition("sql-")[2] in cfg.get("_missing_sql_sessions", ())
                        and (verified_sources or {}).get(rel) != row["sha256"]):
                    issues.append("pending_excluded")
                    continue
                if (verified_sql is not None and row["client"] == "codex"
                        and any(p.name in {"thread_history_1.sqlite", "codex.db", "state_5.sqlite"}
                                for p in origins) and verified_sql.get(rel) != row["sha256"]):
                    # 不发布不能按当前权限复核的旧正文。若它逐字包含在已验明的新记录内，
                    # 可在新记录交付并回读后完成该暂存项的核对。
                    if rel in verified_sql:
                        superseded_sql.append((file, rel, row["sha256"], raw))
                    else:
                        issues.append("pending_excluded")
                    continue
                # 同名原件和修订按入队顺序处理。限制在途文档数量和正文总量。
                group = make_path({**row, "revision": False}).casefold()
                if group in batch or rel in staged or len(batch) >= 12 or volume + len(raw) > MAX_DOCUMENT:
                    written += finish()
                    volume = 0
                # 旧版交付失败时保留该路径后续版本，避免下次重试倒退到较早内容。
                if group in failed_groups:
                    continue
            except invalid:
                issues.append("pending_or_destination_invalid")
                continue
            # 同路径再次改写前先确认上次交付，避免中断后正文已更新两版、清单仍是初版。
            # 其他路径仍合并发布。重建不能提交部分清单。
            if rel in staged and not rebuilding:
                commit()
            batch[group] = pool.submit(_deliver_pending_doc, cfg, root, docs, file, packet, rel)
            volume += len(raw)
        written += finish()
    if rebuilding and issues:
        # 原件可读并不保证交付成功。失败时不得以部分清单替换检查点或删除待传项。
        issues.append("owner_manifest_incomplete")
        return written
    _apply_project_reclassifications(docs, cfg.get("_moves", {}), verified_sources, observations)
    commit()
    for file, rel, expected, old in superseded_sql:
        try:
            if docs.get(rel, {}).get("sha256") == verified_sql[rel]:
                latest = read_bytes(root / rel, cloud=True)
                if old and fingerprint(old) == expected and fingerprint(latest) == verified_sql[rel] and latest.startswith(old):
                    regular(file)
                    core.win_fs_path(file).unlink()
                    continue
        except (OSError, ValueError, KeyError, TypeError, RecursionError, AttributeError):
            pass
        issues.append("pending_excluded")
    return written


def _generation(ledger):
    return digest(json.dumps(ledger['docs'], ensure_ascii=False, sort_keys=True))


def status(state, cfg):
    online = check_destination(cfg)
    issues = []
    ack_count = mutual = verified = 0
    sources = []
    others = set()
    if online:
        sources = _sources(cfg)
        own = owner(cfg)
        alias = cfg.get("alias") or cfg["device"].rpartition("-")[0]
        generation = None
        local_ack = {}
        local = load_ledger(cfg, own)
        if _can_publish(state, cfg, local, issues, readonly=True) and own in sources:
            generation = _generation(local)
            local_ack = local["readback"]
            verified += 1
        for source in sources:
            if source == own:
                continue
            try:
                ledger = load_ledger(cfg, source)
            except (OSError, ValueError, KeyError, TypeError, RecursionError):
                continue
            verified += 1
            # 只按核实过的清单归属统计，不解析旧镜像内的路径或对话。
            entry = next(iter(ledger["docs"].values()), None)
            device = entry["device"] if entry else source.rpartition("-")[0]
            name, _, token = device.rpartition("-")
            if name and name != alias and re.fullmatch("[0-9a-f]{16}", token):
                others.add(name)
            if generation is not None and ledger["readback"].get(own) == generation:
                ack_count += 1
                mutual += local_ack.get(source) == _generation(ledger)
    previous = safe_path(state / 'last.json')
    result = {"status": "partial" if issues else "ok" if online else "offline",
              "issues": dict.fromkeys(issues, 1), "enabled": cfg.get('enabled', False),
              "device": cfg['device'], "side": cfg['side'], "devices": len(sources), "readback": ack_count,
              "verified_sources": verified, "mutual_readback": mutual, "other_device_aliases": len(others),
              "cloud_visible": online, "pending": len(list(core.win_fs_path(safe_path(state / 'pending')).glob('*.json'))),
              "last_sync": read_json(previous) if core.win_fs_path(previous).exists() else {}}
    if not online:
        result["offline_reason"] = diagnose_offline_reason(cfg)
    return result


_INDEX_SCHEMA = 1
SQL_MAX_SNAPSHOT = 512 * 1024 * 1024


@contextlib.contextmanager
def open_external_sqlite(
    db_path: Path,
    *,
    max_bytes: int = SQL_MAX_SNAPSHOT,
) -> Iterator[sqlite3.Connection]:
    """经 L0 只读快照原语打开外部客户端 SQLite 会话源，拒绝活动回滚日志并校验单文档长度与库完整性。"""
    target = safe_path(db_path)
    journal = safe_path(target.with_name(target.name + "-journal"))
    fs_journal = core.win_fs_path(journal)
    if os.path.lexists(fs_journal):
        jst = regular(journal)
        if jst.st_size:
            raise ValueError("sqlite_pending_journal")
    with contextlib.ExitStack() as stack:
        conn: sqlite3.Connection | None = None
        for attempt in range(3):
            try:
                sub = contextlib.ExitStack()
                try:
                    candidate = sub.enter_context(core.readonly_sqlite_snapshot(target, max_bytes=max_bytes))
                    candidate.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_DOCUMENT)
                    if candidate.execute("PRAGMA quick_check(1)").fetchone() != ("ok",):
                        raise ValueError("sqlite_integrity")
                except Exception:
                    sub.close()
                    raise
                stack.push(sub)
                conn = candidate
                break
            except (ValueError, sqlite3.DatabaseError) as exc:
                msg = str(exc)
                if attempt < 2 and ("身份变化" in msg or msg in {"sqlite_source_changed", "sqlite_integrity"}):
                    time.sleep(0.05)
                    continue
                raise
        assert conn is not None
        yield conn


def _new_database(con):
    con.execute("""CREATE TABLE docs (
        path TEXT PRIMARY KEY, project TEXT, device TEXT, client TEXT, stamp TEXT,
        revision INTEGER, signature TEXT, owner TEXT, body TEXT)""")
    con.execute("""CREATE TABLE IF NOT EXISTS doc_meta (
        path TEXT PRIMARY KEY, logical_key TEXT, first_ts TEXT, last_ts TEXT,
        user_turns INTEGER, is_subagent_no_user INTEGER, turn_stamps TEXT)""")
    con.execute(f"PRAGMA user_version={_INDEX_SCHEMA}")
    try:
        con.execute("CREATE VIRTUAL TABLE words USING fts5(body, tokenize='trigram')")
    except sqlite3.OperationalError:
        # 标准库绑定的 SQLite 可能未编入 FTS5。短词和公式也保留字面检索。
        pass


def _open_existing(index):
    target = safe_path(index)
    regular(target)
    db = sqlite3.connect(target.as_uri() + "?mode=ro&immutable=1", uri=True)
    try:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
    except Exception:
        db.close()
        raise
    return db


def _same_project_copy(con, row, target):
    """必须同源、同键、同一正文。后续追加只接受从完整发言标题开始的新段落。"""
    if (row.get("revision") or target.get("revision") or row["kind"] != "项目"
            or row["project"] == target["project"]
            or make_path({**row, "project": target["project"]}) != target["path"]):
        return False
    pair = []
    for item in (row, target):
        found = con.execute("SELECT body FROM docs WHERE path=?", (item["path"],)).fetchone()
        if not found or fingerprint(found[0].encode("utf8")) != item["sha256"]:
            return False
        title, sep, rest = found[0].partition("\n\n")
        label = f"项目 `{item['project']}`　"
        if not sep or not rest.startswith(label):
            return False
        pair.append(title + sep + rest[len(label):])
    old, new = pair
    if old == new:
        return True
    return bool(old.endswith("\n") and new.startswith(old) and re.match(
        r"\n## (?:时间未知|\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?(?:[+-]\d\d:\d\d)?)"
        r"　(?:用户|助手|子代理输入|子代理回执|执行摘要)\n\n(?=\S)", new[len(old):]))


def _index_reclassifications(con, docs):
    """逐边回读后还须到达可见的现行终点。环路、缺件、异文及其上游一律保持可见。"""
    resolved = {}
    for path, row in docs.items():
        if "reclassified_to" not in row or row.get("revision"):
            continue
        trail = set()
        current = path
        while current not in resolved and current not in trail:
            here = docs[current]
            if "reclassified_to" not in here:
                resolved[current] = True
                break
            trail.add(current)
            target = here["reclassified_to"]
            if not isinstance(target, str) or target not in docs or not _same_project_copy(con, here, docs[target]):
                break
            current = target
        for name in trail:
            resolved[name] = resolved.get(current, False)
        # 2 表示可重新核对的项目旧副本，1 保留给原有历史修订。
        con.execute("UPDATE docs SET revision=? WHERE path=?", (2 if resolved[path] else 0, path))


def _remote_body_preserved(db, rowid, raw, root, revisions):
    """接收端可能错过若干次追加。新正文或同一文档的已核实修订须保留上次读到的全文。"""
    previous, = db.execute("SELECT body FROM docs WHERE rowid=?", (rowid,)).fetchone()
    old = previous.encode("utf8")
    if raw.startswith(old):
        return True
    for version in revisions:
        data = read_bytes(root / version["path"], cloud=True)
        if data.startswith(old) and fingerprint(data) == version["sha256"]:
            return True
    return False


def _update_database(con, cfg, root, issues, force, *, state, probe=False, prior=None):
    # 变动或新增的记录须完整核验。某条记录暂缺时保留上次已核验内容。
    source = owner(cfg)
    if not probe:
        con.execute("""CREATE TABLE IF NOT EXISTS doc_meta (
            path TEXT PRIMARY KEY, logical_key TEXT, first_ts TEXT, last_ts TEXT,
            user_turns INTEGER, is_subagent_no_user INTEGER, turn_stamps TEXT)""")
        con.execute("UPDATE docs SET revision=0 WHERE revision=2")
    known = {p: (rowid, sign, name) for p, rowid, sign, name in
             (prior or con).execute("SELECT path,rowid,signature,owner FROM docs")}
    restored = set()
    acknowledgements = {}
    names = set(_sources(cfg))
    old_sources = {name for _, _, name in known.values()}
    for missing in old_sources - names:
        issues.append("unavailable_manifest")
    have_fts = con.execute("SELECT 1 FROM sqlite_master WHERE name='words'").fetchone()
    for name in sorted(names):
        try:
            ledger = load_ledger(cfg, name)
        except (ValueError, TypeError, KeyError, OSError, RecursionError):
            issues.append("invalid_manifest")
            continue
        if name == source and not _can_publish(state, cfg, ledger, issues, readonly=True, prior=prior or con):
            continue
        docs = ledger["docs"]
        previous = {p for p, (_, _, s) in known.items() if s == name}
        complete = previous.issubset(docs)
        if not complete:
            issues.append("partial_manifest")
        revisions = {}
        if previous and name != source and not probe:
            for item in docs.values():
                if item.get("revision"):
                    rel = make_path({**item, "revision": False})
                    revisions.setdefault(rel, []).append(item)

        def prefetch(pair):
            rel, row = pair
            try:
                p = root / rel
                st = regular(p, cloud=True)
                signature = digest(json.dumps(row, sort_keys=True), st.st_size, st.st_mtime_ns,
                                   st.st_ctime_ns, st.st_ino, st.st_dev)
                old = known.get(rel)
                raw = None
                if (not probe and st.st_size <= 1024 * 1024 and
                        (not old or force or old[1] != signature)):
                    raw = read_bytes(p, limit=1024 * 1024, cloud=True)
                return rel, row, signature, raw
            except (OSError, ValueError, TypeError, RecursionError, KeyError):
                return rel, row, None, None

        # 文件系统读回可并行。数据库始终由单一线程按清单顺序更新。
        with ThreadPoolExecutor(max_workers=6) as pool:
            source_rows = iter(docs.items())
            while group := list(islice(source_rows, 12)):
                for rel, row, signature, raw in pool.map(prefetch, group):
                    try:
                        if not signature:
                            raise ValueError("missing_cloud_document")
                        old = known.get(rel)
                        if old and not force and old[1] == signature:
                            continue
                        if probe:
                            return None
                        if raw is None:
                            raw = read_bytes(root / rel, cloud=True)
                        if fingerprint(raw) != row["sha256"]:
                            raise ValueError("unverified_cloud_document")
                        if (old and name != source and old[1] != signature
                                and not _remote_body_preserved(prior or con, old[0], raw, root, revisions.get(rel, ()))):
                            issues.append("remote_manifest_regressed")
                            complete = False
                            continue
                        body = raw.decode("utf8")
                        rev_int = int(bool(row.get("revision")))
                        cursor = con.execute(
                            "INSERT OR REPLACE INTO docs VALUES(?,?,?,?,?,?,?,?,?)",
                            (rel, row["project"], row["device"], row["client"], row["stamp"],
                             rev_int, signature, name, body))
                        con.execute(
                            "INSERT OR REPLACE INTO doc_meta VALUES(?,?,?,?,?,?,?)",
                            _extract_doc_meta_row(rel, row["project"], row["device"], row["client"],
                                                  row["stamp"], rev_int, body),
                        )
                        if have_fts:
                            if old and prior is None:
                                con.execute("DELETE FROM words WHERE rowid=?", (old[0],))
                            con.execute("INSERT INTO words(rowid,body) VALUES(?,?)", (cursor.lastrowid, body))
                        if prior is not None:
                            restored.add(rel)
                    except (OSError, ValueError, TypeError, RecursionError, KeyError):
                        issues.append("unverified_cloud_document")
                        complete = False
        if complete and not probe:
            _index_reclassifications(con, docs)
        if complete and name != source:
            acknowledgements[name] = _generation(ledger)
    if prior is not None:
        # 云盘未到齐时保留旧索引的可读副本。清空旧签名，下一次同步必须重新核验。
        for rel in known.keys() - restored:
            row = prior.execute("SELECT path,project,device,client,stamp,revision=1,'',owner,body "
                                "FROM docs WHERE rowid=?", (known[rel][0],)).fetchone()
            cursor = con.execute("INSERT INTO docs VALUES(?,?,?,?,?,?,?,?,?)", row)
            con.execute(
                "INSERT OR REPLACE INTO doc_meta VALUES(?,?,?,?,?,?,?)",
                _extract_doc_meta_row(row[0], row[1], row[2], row[3], row[4], int(bool(row[5])), row[-1]),
            )
            if have_fts:
                con.execute("INSERT INTO words(rowid,body) VALUES(?,?)", (cursor.lastrowid, row[-1]))
    if not probe:
        missing_meta = con.execute(
            "SELECT d.path,d.project,d.device,d.client,d.stamp,d.revision,d.body "
            "FROM docs d LEFT JOIN doc_meta m ON d.path=m.path WHERE m.path IS NULL"
        ).fetchall()
        for mrow in missing_meta:
            con.execute(
                "INSERT OR REPLACE INTO doc_meta VALUES(?,?,?,?,?,?,?)",
                _extract_doc_meta_row(mrow[0], mrow[1], mrow[2], mrow[3], mrow[4], int(bool(mrow[5])), mrow[6]),
            )
    return acknowledgements


def _record_readback(state, cfg, ack, issues):
    src = owner(cfg)
    ledger = load_ledger(cfg, src)
    if ledger["readback"] != ack and _can_publish(state, cfg, ledger, issues):
        _publish(state, cfg, {**ledger, "readback": ack}, ledger)


def reindex(state, cfg, issues, *, acknowledge=False, force=False):
    """在本地副本核验各设备的清单，只有全份读回成功才更新对应回执。"""
    index = safe_path(state / "index.sqlite3")
    fs_index = core.win_fs_path(index)
    if not check_destination(cfg):
        raise OSError("offline")
    root = safe_path(Path(cfg["dest"]) / LIBRARY)
    # 无变化时只对照清单、文件状态和已有索引，避免定时补扫重复复制完整数据库。
    if fs_index.exists() and not force:
        before = _open_existing(index)
        try:
            if (
                before.execute("PRAGMA user_version").fetchone()[0] == _INDEX_SCHEMA
                and before.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='doc_meta'").fetchone()
            ):
                local_issues = []
                ack = _update_database(before, cfg, root, local_issues, False, state=state, probe=True)
                if ack is not None:
                    issues.extend(local_issues)
                    if acknowledge:
                        _record_readback(state, cfg, ack, issues)
                    return before.execute("SELECT COUNT(*) FROM docs").fetchone()[0]
        finally:
            before.close()
    with tempfile.TemporaryDirectory(dir=core.win_fs_path(safe_path(state))) as tmp:
        new = core.strip_win_extended_drive(Path(tmp)) / "index.sqlite3"
        fs_new = core.win_fs_path(new)
        con = sqlite3.connect(fs_new)
        before = prior = None
        preserve = False
        try:
            fresh = True
            if fs_index.exists():
                try:
                    before = _open_existing(index)
                    if before.execute("PRAGMA user_version").fetchone()[0] == _INDEX_SCHEMA:
                        if force:
                            # 从空库恢复正文和全文索引。旧库只提供暂不可见资料的后备副本。
                            before.execute("SELECT path,rowid,signature,owner FROM docs LIMIT 1").fetchone()
                            prior = before
                        else:
                            before.backup(con)
                            fresh = False
                    else:
                        preserve = True
                except sqlite3.DatabaseError:
                    if not force:
                        raise
                    preserve = True
            if fresh:
                _new_database(con)
            con.execute("PRAGMA trusted_schema=OFF")
            ack = _update_database(con, cfg, root, issues, force, state=state, prior=prior)
            count = con.execute("SELECT COUNT(*) FROM docs").fetchone()[0]
            changed = fresh or con.total_changes > 0
            con.commit()
        finally:
            if before is not None:
                before.close()
            con.close()
        if changed:
            saved = None
            fs_saved = None
            if fs_index.exists():
                regular(index)
                if preserve:
                    saved = index.with_name(f"index-unreadable-{secrets.token_hex(12)}.sqlite3")
                    fs_saved = core.win_fs_path(saved)
                    fs_index.rename(fs_saved)
            try:
                os.replace(fs_new, fs_index)
            except OSError:
                if fs_saved is not None and not fs_index.exists():
                    fs_saved.rename(fs_index)
                raise
    if acknowledge:
        _record_readback(state, cfg, ack, issues)
    return count


def search(state, args):
    index = safe_path(state / 'index.sqlite3')
    if not args.query.strip() or "\x00" in args.query or not 1 <= args.limit <= 500:
        raise ValueError("invalid_query")
    if not core.win_fs_path(index).is_file():
        return []
    for value in (args.since, args.until):
        if value and dt.date.fromisoformat(value).isoformat() != value:
            raise ValueError("invalid_dates")
    if args.since and args.until and args.until < args.since:
        raise ValueError("invalid_dates")
    conn = _open_readonly(index)
    try:
        clauses = ["instr(lower(body),lower(?))>0"]
        values = [args.query]
        if not args.include_revisions:
            clauses.append("revision=0")
        if len(args.query) >= 3 and conn.execute("SELECT 1 FROM sqlite_master WHERE name='words'").fetchone():
            clauses.append("rowid IN (SELECT rowid FROM words WHERE words MATCH ?)")
            values.append('"' + args.query.replace('"', '""') + '"')
        if args.project:
            clauses.append("project IN (?,?)")
            values.extend([args.project, args.project + "-" + digest("alias", args.project)])
        if args.device:
            clauses.append("(device=? OR (substr(device,1,length(device)-17)=? AND substr(device,-17,1)='-' "
                           "AND substr(device,-16) NOT GLOB '*[^0-9a-f]*'))")
            values.extend([args.device, args.device])
        if args.client:
            clauses.append("client=?")
            values.append(_CLIENT_ALIASES.get(args.client, args.client))
        for cmp, value in [('>=', args.since), ('<=', args.until)]:
            if value:
                clauses.append("stamp!='' AND substr(stamp,1,10)" + cmp + "?")
                values.append(value)
        values.append(args.limit)
        rows = conn.execute("SELECT path,project,device,client,stamp FROM docs WHERE " +
                          " AND ".join(clauses) + " ORDER BY stamp DESC,path LIMIT ?", values)
        items = []
        for row in rows:
            rel_path, proj_id, device, client, stamp = row
            if not all(isinstance(v, str) for v in (rel_path, proj_id, device, client, stamp)):
                raise sqlite3.DatabaseError("corrupt_index_row_types")
            if not _validate_index_row_identity(rel_path, proj_id, device, client):
                raise sqlite3.DatabaseError("corrupt_index_identity")
            items.append(dict(zip(('path', 'project', 'device', 'client', 'time'), row)))
        return items
    finally:
        conn.close()


SINCE_MAX_LIMIT = 200
SINCE_TURN_MAX_CHARS = 600
SINCE_SESSION_MAX_TURNS = 6
SINCE_TOTAL_EXCERPT_BUDGET = 24000
_CHAT_CLIENTS = ("codex", "claude", "antigravity", "dsh", "opencode")
_CLIENT_ALIASES = {"oc": "opencode"}
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TZ_OFFSET_PART = r"(?:[Zz]|[+-](?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d)?)"
_ISO_TZ_DT_RE = re.compile(
    rf"^(\d{{4}}-\d{{2}}-\d{{2}})[T ](\d{{2}}:\d{{2}}:\d{{2}})(?:\.(\d{{1,9}}))?({_TZ_OFFSET_PART})$"
)
_ISO_NAIVE_DT_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}:\d{2})(?:\.(\d{1,9}))?$"
)
_CONTROLLED_TURN_RE = re.compile(
    rf"^##[ \t\u3000]+(时间未知|\d{{4}}-\d{{2}}-\d{{2}}(?:[T ]\d{{2}}:\d{{2}}:\d{{2}}(?:\.\d{{1,9}})?(?:{_TZ_OFFSET_PART})?)?)"
    r"[ \t\u3000]+(用户|助手|子代理回执|子代理输入|执行摘要)[ \t\u3000]*$"
)
_ESCAPED_TURN_LINE_RE = re.compile(
    rf"^(\\*)##[ \t\u3000]+(时间未知|\d{{4}}-\d{{2}}-\d{{2}}(?:[T ]\d{{2}}:\d{{2}}:\d{{2}}(?:\.\d{{1,9}})?(?:{_TZ_OFFSET_PART})?)?)"
    r"[ \t\u3000]+(用户|助手|子代理回执|子代理输入|执行摘要)[ \t\u3000]*$"
)
_BRANCH_LINE_RE = re.compile(r"^分支 `[^`]*`[ \t]*$")
_ESCAPED_BRANCH_LINE_RE = re.compile(r"^\\*分支 `[^`]*`[ \t]*$")
_LONG_BLOB_RE = re.compile(r"(?:[A-Za-z0-9+/=_-]{128,}|[0-9a-fA-F]{128,})")
_H1_SESSION_KEY_RE = re.compile(r"^#[ \t]+\S+[ \t]+(?:子代理)?会话[ \t]+([A-Za-z0-9_-]+)[ \t]*$")
_MONTH_SEGMENT_RE = re.compile(r"^(?:\d{4}-(?:0[1-9]|1[0-2])|未知时间)$")


def escape_turn_text(text: str) -> str:
    """对正文内与受控轮次标题或首行分支标记同形的行执行可逆转义，仅按 LF 断行。"""
    if "##" not in text and "分支 `" not in text and "\r" not in text:
        return text
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.split("\n")
    changed = normalized != text
    first_non_blank_seen = False
    for idx, line in enumerate(lines):
        if _ESCAPED_TURN_LINE_RE.match(line):
            lines[idx] = "\\" + line
            changed = True
            first_non_blank_seen = True
        elif not first_non_blank_seen and line.strip():
            first_non_blank_seen = True
            if _ESCAPED_BRANCH_LINE_RE.match(line):
                lines[idx] = "\\" + line
                changed = True
    return "\n".join(lines) if changed else text


def unescape_turn_text(text: str) -> str:
    """逆向还原由 escape_turn_text 转义的受控标题与首行分支前缀。"""
    if "\\##" not in text and "\\分支 `" not in text:
        return text
    lines = text.split("\n")
    changed = False
    first_non_blank_seen = False
    for idx, line in enumerate(lines):
        if line.startswith("\\") and _ESCAPED_TURN_LINE_RE.match(line):
            lines[idx] = line[1:]
            changed = True
            first_non_blank_seen = True
        elif not first_non_blank_seen and line.strip():
            first_non_blank_seen = True
            if line.startswith("\\") and _ESCAPED_BRANCH_LINE_RE.match(line):
                lines[idx] = line[1:]
                changed = True
    return "\n".join(lines) if changed else text


def _verify_clean_readonly_sqlite(index: Path) -> os.stat_result:
    """核验索引为无活动 WAL 或日志旁文件且非 WAL 文件头的独立快照，防止只读查询触发旁文件创建。"""
    target = safe_path(index)
    fs_index = core.win_fs_path(target)
    before = regular(target)
    for ext in ("-wal", "-shm", "-journal"):
        sidecar = fs_index.with_name(fs_index.name + ext)
        if os.path.lexists(sidecar):
            raise sqlite3.DatabaseError("wal_or_journal_sidecar_present")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    fd = os.open(fs_index, flags)
    try:
        if not os.path.samestat(before, os.fstat(fd)):
            raise sqlite3.DatabaseError("index_changed_during_verify")
        hdr = os.read(fd, 100)
    finally:
        os.close(fd)
    if len(hdr) < 100 or hdr[:16] != b"SQLite format 3\x00":
        raise sqlite3.DatabaseError("invalid_sqlite_header")
    if hdr[18] == 2 or hdr[19] == 2:
        raise sqlite3.DatabaseError("wal_mode_index_rejected")
    return before


def _open_readonly(index: Path, *, busy_timeout_ms: int = 2000) -> sqlite3.Connection:
    """先验证独立非 WAL 快照，再以不可变只读 URI 打开本机检索库，严格零写入、零旁文件创建。"""
    target = safe_path(index)
    before = _verify_clean_readonly_sqlite(target)
    db = sqlite3.connect(target.as_uri() + "?mode=ro&immutable=1", uri=True, timeout=busy_timeout_ms / 1000.0)
    try:
        after = _verify_clean_readonly_sqlite(target)
        if not os.path.samestat(before, after) or (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            raise sqlite3.DatabaseError("index_changed_during_open")
        db.execute(f"PRAGMA busy_timeout={int(busy_timeout_ms)}")
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
    except Exception:
        db.close()
        raise
    return db


def _classify_sqlite_error(exc: BaseException) -> str:
    err_code = getattr(exc, "sqlite_errorcode", None)
    busy_codes = {getattr(sqlite3, "SQLITE_BUSY", 5), getattr(sqlite3, "SQLITE_LOCKED", 6)}
    if err_code is not None:
        return "index_busy" if (err_code & 0xFF) in busy_codes else "index_unreadable"
    msg = str(exc).lower()
    if "database is locked" in msg or "database table is locked" in msg:
        return "index_busy"
    return "index_unreadable"


def _parse_iso_with_frac(
    date_part: str,
    time_part: str,
    frac_part: str | None,
    tz_part: str | None,
    *,
    strict_precision: bool = False,
) -> dt.datetime:
    if frac_part and len(frac_part) > 6 and frac_part[6:].strip("0"):
        if strict_precision:
            raise ValueError("invalid_dates")
    frac = f".{frac_part[:6].ljust(6, '0')}" if frac_part else ""
    tz = "+00:00" if tz_part in ("Z", "z") else (tz_part or "")
    try:
        parsed = dt.datetime.fromisoformat(f"{date_part}T{time_part}{frac}{tz}")
        if parsed.tzinfo is not None:
            return parsed.astimezone(dt.timezone.utc)
        return parsed.replace(tzinfo=dt.timezone.utc)
    except (ValueError, OverflowError) as exc:
        raise ValueError("invalid_dates") from exc


def _parse_cli_instant(raw: str, *, end_of_day: bool = False) -> dt.datetime:
    text = raw.strip() if isinstance(raw, str) else ""
    if not text:
        raise ValueError("invalid_dates")
    if _ISO_DATE_RE.fullmatch(text):
        try:
            day = dt.date.fromisoformat(text)
            base = dt.datetime(day.year, day.month, day.day, tzinfo=dt.timezone.utc)
            return base + dt.timedelta(days=1) if end_of_day else base
        except (ValueError, OverflowError) as exc:
            raise ValueError("invalid_dates") from exc
    match = _ISO_TZ_DT_RE.fullmatch(text)
    if match:
        return _parse_iso_with_frac(
            match.group(1), match.group(2), match.group(3), match.group(4), strict_precision=True
        )
    raise ValueError("invalid_dates")


def parse_since_window(after_raw: str | None, until_raw: str | None = None) -> tuple[dt.datetime, dt.datetime | None]:
    """解析 since 时间窗口为 UTC 半开区间 [after, until)；非法、空值、溢出或倒置日期一律报错。"""
    if not isinstance(after_raw, str) or not after_raw.strip():
        raise ValueError("invalid_dates")
    after_dt = _parse_cli_instant(after_raw, end_of_day=False)
    if until_raw is None:
        until_dt = None
    else:
        if not isinstance(until_raw, str) or not until_raw.strip():
            raise ValueError("invalid_dates")
        until_dt = _parse_cli_instant(until_raw, end_of_day=True)
    if until_dt is not None and until_dt <= after_dt:
        raise ValueError("invalid_dates")
    return after_dt, until_dt


def validate_since_args(args) -> tuple[dt.datetime, dt.datetime | None]:
    after_dt, until_dt = parse_since_window(getattr(args, "after", None), getattr(args, "until", None))
    limit = getattr(args, "limit", 30)
    if type(limit) is not int or not (1 <= limit <= SINCE_MAX_LIMIT):
        raise ValueError("invalid_limit")
    client = getattr(args, "client", None)
    if client is not None:
        if not isinstance(client, str) or not client.strip():
            raise ValueError("invalid_client")
        norm_client = _CLIENT_ALIASES.get(client, client)
        if norm_client not in _CHAT_CLIENTS:
            raise ValueError("invalid_client")
    project_arg = getattr(args, "project", None)
    if project_arg is not None:
        if not isinstance(project_arg, str) or not project_arg.strip():
            raise ValueError("invalid_project")
    cwd = getattr(args, "cwd", None)
    if cwd is not None:
        if not isinstance(cwd, str) or not cwd.strip():
            raise ValueError("invalid_cwd")
        _cross_side_path_parts(cwd)
    return after_dt, until_dt


def _parse_record_timestamp(raw: str) -> tuple[dt.datetime | None, bool]:
    text = raw.strip() if isinstance(raw, str) else ""
    if not text or text == "时间未知":
        return None, False
    try:
        if _ISO_DATE_RE.fullmatch(text):
            day = dt.date.fromisoformat(text)
            return dt.datetime(day.year, day.month, day.day, tzinfo=dt.timezone.utc), True
        m_tz = _ISO_TZ_DT_RE.fullmatch(text)
        if m_tz:
            return _parse_iso_with_frac(m_tz.group(1), m_tz.group(2), m_tz.group(3), m_tz.group(4)), False
        m_naive = _ISO_NAIVE_DT_RE.fullmatch(text)
        if m_naive:
            return _parse_iso_with_frac(m_naive.group(1), m_naive.group(2), m_naive.group(3), None), True
    except (ValueError, OverflowError):
        return None, False
    return None, False


def _cross_side_path_parts(raw: str) -> tuple[str, tuple[str, ...]]:
    """纯词法归一化目录路径组件，跨匹配 Windows 盘符与 WSL /mnt/<drive> 而不访问文件系统。"""
    if not isinstance(raw, str):
        raise ValueError("invalid_cwd")
    text = raw.strip()
    if not text or "\x00" in text:
        raise ValueError("invalid_cwd")
    if text.startswith("\\\\?\\"):
        m_ext = re.match(r"^\\\\\?\\([A-Za-z]:\\.*)$", text)
        if not m_ext or ".." in m_ext.group(1).replace("/", "\\").split("\\"):
            raise ValueError("invalid_cwd")
        text = m_ext.group(1)
    if text.startswith(("\\\\", "//")):
        raise ValueError("invalid_cwd")
    if re.match(r"^[A-Za-z]:(?![/\\]|$)", text):
        raise ValueError("invalid_cwd")
    if re.match(r"^[A-Za-z]:(?:[/\\]|$)", text):
        drive = text[0].lower()
        rest = text[2:].replace("\\", "/")
        norm = posixpath.normpath("/" + rest.lstrip("/"))
        parts = tuple(p.lower() for p in norm.split("/") if p)
        return "drv", (drive, *parts)
    if text.startswith("/"):
        norm = posixpath.normpath(text.replace("\\", "/"))
        raw_parts = tuple(p for p in norm.split("/") if p)
        if (len(raw_parts) >= 2 and raw_parts[0] == "mnt"
                and len(raw_parts[1]) == 1 and raw_parts[1].isascii() and raw_parts[1].isalpha()):
            drive = raw_parts[1].lower()
            rest_parts = tuple(p.lower() for p in raw_parts[2:])
            return "drv", (drive, *rest_parts)
        return "posix", raw_parts
    if text == "~" or text.startswith(("~/", "~\\")):
        expanded = os.path.expanduser(text)
        if expanded == text:
            raise ValueError("invalid_cwd")
        return _cross_side_path_parts(expanded)
    return _cross_side_path_parts(os.path.join(os.getcwd(), text))


def _resolve_cwd_project(cwd_raw: str, projects: dict[str, str]) -> tuple[str, str] | None:
    target_kind, target_parts = _cross_side_path_parts(cwd_raw)
    best_depth = -1
    best_aliases: set[str] = set()
    for root_raw, alias in projects.items():
        if not isinstance(root_raw, str) or not isinstance(alias, str) or not alias:
            continue
        try:
            cand_kind, cand_parts = _cross_side_path_parts(root_raw)
        except ValueError:
            continue
        if cand_kind != target_kind or len(cand_parts) > len(target_parts):
            continue
        if target_parts[:len(cand_parts)] == cand_parts:
            depth = len(cand_parts)
            if depth > best_depth:
                best_depth = depth
                best_aliases = {alias}
            elif depth == best_depth:
                best_aliases.add(alias)
    if not best_aliases:
        return None
    if len(best_aliases) > 1:
        raise ValueError("ambiguous_project_mapping")
    chosen = next(iter(best_aliases))
    return chosen, chosen + "-" + digest("alias", chosen)


def _is_valid_archive_rel_path(rel_path: object) -> bool:
    """输出前独立校验归档相对路径，拒绝绝对路径、冒号盘符、保留设备名、反斜杠、非法月份与目录穿越。"""
    if not isinstance(rel_path, str) or not rel_path or "\x00" in rel_path:
        return False
    if "\\" in rel_path or ":" in rel_path or rel_path.startswith("/"):
        return False
    if not rel_path.endswith(".md"):
        return False
    parts = rel_path.split("/")
    for seg in parts:
        if (
            not seg
            or seg in (".", "..")
            or seg.endswith((".", " "))
            or any(ord(ch) < 32 for ch in seg)
            or _is_win_reserved_segment(seg)
        ):
            return False
    bucket = parts[0]
    if bucket not in ("项目", "独立对话", "待确认项目"):
        return False
    is_rev = len(parts) >= 2 and parts[-2] == "历史修订"
    expected_len = (6 if bucket == "独立对话" else 7) + (1 if is_rev else 0)
    if len(parts) != expected_len:
        return False
    month_idx = -3 if is_rev else -2
    return bool(_MONTH_SEGMENT_RE.fullmatch(parts[month_idx]))


def _validate_index_row_identity(rel_path: str, proj_id: str, device: str, client: str) -> bool:
    """独立校验索引行中的项目、设备、客户端标识并与归档相对路径组件交叉核对。"""
    if not _is_valid_archive_rel_path(rel_path):
        return False
    try:
        label(device)
        label(client)
    except ValueError:
        return False
    parts = rel_path.split("/")
    if parts[0] == "独立对话":
        return proj_id == "unassigned" and parts[1] == device and parts[3] == client
    try:
        label(proj_id)
    except ValueError:
        return False
    return parts[1] == proj_id and parts[2] == device and parts[4] == client


def _path_session_key(rel_path: str) -> str:
    stem = rel_path.rsplit("/", 1)[-1].removesuffix(".md")
    stem = re.sub(r"^\d{4}-\d{2}-\d{2}-", "", stem)
    if stem.startswith("sql-") and len(stem) > 4:
        stem = stem[4:]
    return stem


def _parse_session_turns(body: str, *, include_text: bool = True) -> list[dict]:
    """严格单遍 O(n) 按 LF 解析受控轮次，跳过空轮次，仅剥离后接空行与正文的元数据分支行。"""
    lines = body.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    turns: list[dict] = []
    cur_meta: dict | None = None
    buf: list[str] = []

    def _flush() -> None:
        nonlocal cur_meta, buf
        if cur_meta is None:
            return
        start = 0
        end = len(buf)
        while start < end and not buf[start].strip():
            start += 1
        while end > start and not buf[end - 1].strip():
            end -= 1
        if (
            start + 2 < end
            and _BRANCH_LINE_RE.fullmatch(buf[start])
            and buf[start + 1] == ""
        ):
            start += 2
            while start < end and not buf[start].strip():
                start += 1
        if start < end:
            if include_text:
                cur_meta["text"] = unescape_turn_text("\n".join(buf[start:end]))
            turns.append(cur_meta)
        cur_meta = None
        buf = []

    for line in lines:
        match = _CONTROLLED_TURN_RE.match(line)
        if match:
            _flush()
            stamp_dt, assumed = _parse_record_timestamp(match.group(1))
            cur_meta = {
                "raw_stamp": match.group(1),
                "role": match.group(2),
                "dt": stamp_dt,
                "assumed_utc": assumed,
            }
        elif cur_meta is not None:
            buf.append(line)
    _flush()
    return turns


def _logical_session_key(rel_path: str, proj_id: str, device: str, client: str, revision: int, first_line: str) -> tuple:
    """按受控文件名与 H1 会话摘要交叉核对后聚合跨日分卷；历史修订保持独立条目。"""
    if revision:
        return ("rev", rel_path)
    path_key = _path_session_key(rel_path)
    if not path_key:
        raise sqlite3.DatabaseError("corrupt_index_session_key")
    m = _H1_SESSION_KEY_RE.match(first_line.strip())
    if m and m.group(1) != path_key:
        raise sqlite3.DatabaseError("corrupt_index_session_key")
    return ("sess", proj_id, device, client, path_key)


def _extract_doc_meta_row(
    rel_path: str,
    proj_id: str,
    device: str,
    client: str,
    stamp: str,
    revision: int,
    body: str,
) -> tuple[str, str, str, str, int, int, str]:
    """在索引建库期提取轻量元数据行，供 since 第一遍零正文扫描直接聚合。"""
    doc_dt, _ = _parse_record_timestamp(stamp)
    parsed_turns = _parse_session_turns(body, include_text=False)
    user_turn_count = sum(1 for t in parsed_turns if t["role"] == "用户")
    first_line = body.replace("\r\n", "\n").replace("\r", "\n").partition("\n")[0]
    is_subagent_no_user = 1 if ("子代理会话" in first_line and user_turn_count == 0) else 0
    all_dts = [d for d in (doc_dt, *(t["dt"] for t in parsed_turns)) if d is not None]
    first_ts = min(all_dts).isoformat() if all_dts else ""
    last_ts = max(all_dts).isoformat() if all_dts else ""
    lkey = _logical_session_key(rel_path, proj_id, device, client, revision, first_line)
    turn_stamps = [
        [
            t["dt"].isoformat() if t["dt"] is not None else "",
            1 if t["role"] == "用户" else 0,
            1 if t["assumed_utc"] else 0,
        ]
        for t in parsed_turns
    ]
    return (
        rel_path,
        json.dumps(list(lkey), ensure_ascii=False, separators=(",", ":")),
        first_ts,
        last_ts,
        user_turn_count,
        is_subagent_no_user,
        json.dumps(turn_stamps, ensure_ascii=False, separators=(",", ":")),
    )


def _decode_doc_meta_fields(
    rel_path: str,
    proj_id: str,
    device: str,
    client: str,
    revision: int,
    m_lkey: object,
    m_user_turns: object,
    m_subagent: object,
    m_turn_stamps: object,
) -> tuple[tuple, int, bool, list[tuple[dt.datetime | None, bool, bool]]]:
    """严格反序列化并校验 doc_meta 持久化元数据。"""
    if (
        not isinstance(m_lkey, str)
        or type(m_user_turns) is not int
        or m_user_turns < 0
        or type(m_subagent) is not int
        or m_subagent not in (0, 1)
        or not isinstance(m_turn_stamps, str)
    ):
        raise sqlite3.DatabaseError("corrupt_index_meta")
    parsed_key = json.loads(m_lkey)
    if not isinstance(parsed_key, list) or not all(isinstance(part, str) for part in parsed_key):
        raise sqlite3.DatabaseError("corrupt_index_meta")
    path_key = _path_session_key(rel_path)
    if revision:
        if not (
            (len(parsed_key) == 2 and parsed_key[0] == "rev" and parsed_key[1] == rel_path)
            or (
                len(parsed_key) == 5
                and parsed_key[0] == "sess"
                and (parsed_key[1], parsed_key[2], parsed_key[3], parsed_key[4]) == (proj_id, device, client, path_key)
                and bool(path_key)
            )
        ):
            raise sqlite3.DatabaseError("corrupt_index_meta")
        lkey: tuple = ("rev", rel_path)
    else:
        if not (
            len(parsed_key) == 5
            and parsed_key[0] == "sess"
            and (parsed_key[1], parsed_key[2], parsed_key[3], parsed_key[4]) == (proj_id, device, client, path_key)
            and bool(path_key)
        ):
            raise sqlite3.DatabaseError("corrupt_index_meta")
        lkey = tuple(parsed_key)

    parsed_stamps = json.loads(m_turn_stamps)
    if not isinstance(parsed_stamps, list):
        raise sqlite3.DatabaseError("corrupt_index_meta")
    turns_meta: list[tuple[dt.datetime | None, bool, bool]] = []
    counted_users = 0
    for item in parsed_stamps:
        if (
            not isinstance(item, list)
            or len(item) != 3
            or not isinstance(item[0], str)
            or type(item[1]) is not int
            or item[1] not in (0, 1)
            or type(item[2]) is not int
            or item[2] not in (0, 1)
        ):
            raise sqlite3.DatabaseError("corrupt_index_meta")
        if item[0]:
            tdt, _ = _parse_record_timestamp(item[0])
            if tdt is None:
                raise sqlite3.DatabaseError("corrupt_index_meta")
        else:
            tdt = None
        is_user = bool(item[1])
        if is_user:
            counted_users += 1
        turns_meta.append((tdt, is_user, bool(item[2])))
    if counted_users != m_user_turns:
        raise sqlite3.DatabaseError("corrupt_index_meta")
    return lkey, m_user_turns, bool(m_subagent), turns_meta


def _format_turn_excerpt(text: str, max_chars: int = SINCE_TURN_MAX_CHARS) -> tuple[str, int, bool, int]:
    orig_len = len(text)
    raw_cleaned = re.sub(r"\n{3,}", "\n\n", text).strip()
    folded, blobs_folded = _LONG_BLOB_RE.subn("[FOLDED_BLOB]", raw_cleaned)
    if len(folded) <= max_chars:
        return folded, orig_len, (blobs_folded > 0 and len(folded) < len(raw_cleaned)), blobs_folded
    sep = "\n…\n"
    avail = max(2, max_chars - len(sep))
    head_len = max(1, int(avail * 0.7))
    tail_len = max(1, avail - head_len)
    head = folded[:head_len].rstrip()
    tail = folded[-tail_len:].lstrip()
    excerpt = f"{head}{sep}{tail}"
    if len(excerpt) > max_chars:
        excerpt = excerpt[: max_chars - 1].rstrip() + "…"
    return excerpt, orig_len, True, blobs_folded


def _since_empty_response(status_code: str, reason: str, window: dict, filters_meta: dict,
                          filtered_stats: dict | None = None, notes: list[str] | None = None) -> dict:
    return {
        "status": status_code,
        "reason": reason,
        "source": "local_index",
        "window": window,
        "filters": filters_meta,
        "count": 0,
        "total_matched": 0,
        "omitted_sessions": 0,
        "truncated": False,
        "filtered_stats": filtered_stats or {
            "revisions_skipped": 0,
            "non_chat_skipped": 0,
            "subagent_without_user_turns": 0,
        },
        "notes": notes or [],
        "items": [],
    }


def _resolve_since_filters(cfg: dict, args) -> tuple[list[str], dict, tuple[str, str] | None]:
    """解析 since 子命令的项目、目录与客户端过滤条件；目录未匹配时返回早退状态码。"""
    raw_cwd = getattr(args, "cwd", None)
    raw_project = getattr(args, "project", None)
    raw_client = getattr(args, "client", None)
    cwd_raw = raw_cwd.strip() if isinstance(raw_cwd, str) else ""
    project_arg = raw_project.strip() if isinstance(raw_project, str) else ""
    client_arg = raw_client.strip() if isinstance(raw_client, str) else ""
    client_arg = _CLIENT_ALIASES.get(client_arg, client_arg)
    include_revisions = bool(getattr(args, "include_revisions", False))
    with_user_turns = bool(getattr(args, "with_user_turns", False))

    project_candidates: list[str] = []
    resolved_project = ""
    if cwd_raw:
        matched = _resolve_cwd_project(cwd_raw, cfg.get("projects") or {})
        if project_arg:
            if matched is None or project_arg not in matched:
                raise ValueError("project_cwd_conflict")
            resolved_project = matched[1]
            project_candidates = [matched[1]]
        elif matched is None:
            return [], {
                "project": "",
                "client": client_arg,
                "include_revisions": include_revisions,
                "with_user_turns": with_user_turns,
            }, ("no_match", "cwd_unmatched")
        else:
            resolved_project = matched[1]
            project_candidates = [matched[1]]
    elif project_arg:
        resolved_project = project_arg
        project_candidates = [project_arg, project_arg + "-" + digest("alias", project_arg)]

    filters_meta = {
        "project": resolved_project,
        "client": client_arg,
        "include_revisions": include_revisions,
        "with_user_turns": with_user_turns,
    }
    return project_candidates, filters_meta, None


def _scan_since_sessions(
    conn: sqlite3.Connection,
    project_candidates: list[str],
    client_arg: str,
    include_revisions: bool,
    in_window,
) -> tuple[dict[tuple, dict], dict[str, int], set[str]]:
    """第一遍仅扫描持久化 doc_meta 聚合逻辑会话（旧无表索引自动只读回退），不提前读取全部正文。"""
    filtered_stats = {
        "revisions_skipped": 0,
        "non_chat_skipped": 0,
        "subagent_without_user_turns": 0,
    }
    notes_set: set[str] = set()
    sessions_map: dict[tuple, dict] = {}
    has_meta = bool(
        conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='doc_meta'").fetchone()
    )
    clauses: list[str] = []
    values: list = []
    if project_candidates:
        placeholders = ",".join("?" for _ in project_candidates)
        col = "d.project" if has_meta else "project"
        clauses.append(f"{col} IN ({placeholders})")
        values.extend(project_candidates)
    if client_arg:
        col = "d.client" if has_meta else "client"
        clauses.append(f"{col}=?")
        values.append(client_arg)

    if has_meta:
        sql = (
            "SELECT d.path,d.project,d.device,d.client,d.stamp,d.revision,"
            "m.logical_key,m.user_turns,m.is_subagent_no_user,m.turn_stamps "
            "FROM docs d LEFT JOIN doc_meta m ON d.path=m.path"
        )
    else:
        sql = "SELECT path,project,device,client,stamp,revision,body FROM docs"
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)

    for row in conn.execute(sql, values):
        if has_meta:
            if len(row) != 10:
                raise sqlite3.DatabaseError("corrupt_index_schema")
            rel_path, proj_id, device, client, stamp, revision, m_lkey, m_user_turns, m_subagent, m_turn_stamps = row
            if not all(isinstance(v, str) for v in (rel_path, proj_id, device, client, stamp)):
                raise sqlite3.DatabaseError("corrupt_index_row_types")
        else:
            if len(row) != 7:
                raise sqlite3.DatabaseError("corrupt_index_schema")
            rel_path, proj_id, device, client, stamp, revision, raw_body = row
            if not all(isinstance(v, str) for v in (rel_path, proj_id, device, client, stamp, raw_body)):
                raise sqlite3.DatabaseError("corrupt_index_row_types")
        if type(revision) is not int or revision not in (0, 1, 2):
            raise sqlite3.DatabaseError("corrupt_index_revision")
        if not _validate_index_row_identity(rel_path, proj_id, device, client):
            raise sqlite3.DatabaseError("corrupt_index_path")
        if not include_revisions and revision:
            filtered_stats["revisions_skipped"] += 1
            continue
        if not client_arg and client not in _CHAT_CLIENTS:
            filtered_stats["non_chat_skipped"] += 1
            continue

        doc_dt, doc_assumed = _parse_record_timestamp(stamp)
        if has_meta and m_lkey is not None:
            lkey, vol_user_count, is_subagent_no_user, turns_meta = _decode_doc_meta_fields(
                rel_path, proj_id, device, client, revision, m_lkey, m_user_turns, m_subagent, m_turn_stamps
            )
        else:
            if has_meta:
                fetched = conn.execute("SELECT body FROM docs WHERE path=?", (rel_path,)).fetchone()
                if not fetched or not isinstance(fetched[0], str):
                    raise sqlite3.DatabaseError("corrupt_index_row_types")
                body_text = fetched[0]
            else:
                body_text = raw_body
            parsed_turns = _parse_session_turns(body_text, include_text=False)
            turns_meta = [
                (t["dt"], t["role"] == "用户", bool(t["assumed_utc"]))
                for t in parsed_turns
            ]
            vol_user_count = sum(1 for _, is_u, _ in turns_meta if is_u)
            first_line = body_text.replace("\r\n", "\n").replace("\r", "\n").partition("\n")[0]
            is_subagent_no_user = "子代理会话" in first_line and vol_user_count == 0
            lkey = _logical_session_key(rel_path, proj_id, device, client, revision, first_line)

        if is_subagent_no_user:
            filtered_stats["subagent_without_user_turns"] += 1
            continue

        all_dts = [d for d in (doc_dt, *(tdt for tdt, _, _ in turns_meta)) if d is not None]
        in_window_dts = [d for d in all_dts if in_window(d)]
        vol_assumed = doc_assumed or any(assumed for _, _, assumed in turns_meta)
        vol_first = min(all_dts) if all_dts else None
        vol_last = max(all_dts) if all_dts else None
        vol_act = max(in_window_dts) if in_window_dts else None
        in_win_user_count = sum(
            1 for tdt, is_user, _ in turns_meta
            if is_user and (
                (tdt is not None and in_window(tdt))
                or (tdt is None and doc_dt is not None and in_window(doc_dt))
            )
        )
        vol_entry = (
            0 if vol_first is None else 1,
            vol_first if vol_first is not None else dt.datetime.min.replace(tzinfo=dt.timezone.utc),
            rel_path,
            doc_dt,
            vol_user_count,
            in_win_user_count > 0,
        )

        agg = sessions_map.get(lkey)
        if agg is None:
            sessions_map[lkey] = {
                "project": proj_id,
                "device": device,
                "client": client,
                "revision": revision,
                "first_dt": vol_first,
                "last_dt": vol_last,
                "activity_dt": vol_act,
                "has_in_window": bool(in_window_dts),
                "has_assumed": vol_assumed,
                "user_turn_count": vol_user_count,
                "in_window_user_turn_count": in_win_user_count,
                "volumes": [vol_entry],
            }
        else:
            if vol_first is not None and (agg["first_dt"] is None or vol_first < agg["first_dt"]):
                agg["first_dt"] = vol_first
            if vol_last is not None and (agg["last_dt"] is None or vol_last > agg["last_dt"]):
                agg["last_dt"] = vol_last
            if vol_act is not None and (agg["activity_dt"] is None or vol_act > agg["activity_dt"]):
                agg["activity_dt"] = vol_act
            if in_window_dts:
                agg["has_in_window"] = True
            if vol_assumed:
                agg["has_assumed"] = True
            agg["user_turn_count"] += vol_user_count
            agg["in_window_user_turn_count"] += in_win_user_count
            agg["volumes"].append(vol_entry)

    return sessions_map, filtered_stats, notes_set


def _render_since_user_turns(
    conn: sqlite3.Connection,
    agg: dict,
    in_window,
    remaining_budget: int,
) -> tuple[list[dict], int, bool, int, bool]:
    """第二遍仅对选中的逻辑会话中含窗口内用户发言的分卷按路径回读正文并执行预算摘录。"""
    in_win_users: list[dict] = []
    running_idx = 0
    for _, _, vpath, vdoc_dt, vol_user_count, vol_has_in_win_users in agg["volumes"]:
        if not vol_has_in_win_users:
            running_idx += vol_user_count
            continue
        fetched = conn.execute("SELECT body FROM docs WHERE path=?", (vpath,)).fetchone()
        if not fetched or not isinstance(fetched[0], str):
            raise sqlite3.DatabaseError("corrupt_index_body_refetch")
        vturns = [t for t in _parse_session_turns(fetched[0], include_text=True) if t["role"] == "用户"]
        for turn in vturns:
            running_idx += 1
            tdt = turn["dt"]
            if (tdt is not None and in_window(tdt)) or (
                tdt is None and vdoc_dt is not None and in_window(vdoc_dt)
            ):
                in_win_users.append({
                    "index": running_idx,
                    "time": tdt.isoformat() if tdt is not None else (vdoc_dt.isoformat() if vdoc_dt is not None else ""),
                    "text": turn["text"],
                })

    if len(in_win_users) > SINCE_SESSION_MAX_TURNS:
        picked = [in_win_users[0], *in_win_users[-(SINCE_SESSION_MAX_TURNS - 1):]]
        omitted_turns = len(in_win_users) - len(picked)
        item_truncated = True
    else:
        picked = in_win_users
        omitted_turns = 0
        item_truncated = False

    budget_exhausted = False
    rendered_turns: list[dict] = []
    for turn in picked:
        excerpt, orig_len, turn_trunc, blobs_folded = _format_turn_excerpt(
            turn["text"], SINCE_TURN_MAX_CHARS
        )
        if remaining_budget <= 0:
            omitted_turns += 1
            item_truncated = True
            budget_exhausted = True
            continue
        if len(excerpt) > remaining_budget:
            if remaining_budget >= 80:
                excerpt = excerpt[: remaining_budget - 1].rstrip() + "…"
                turn_trunc = True
                item_truncated = True
                budget_exhausted = True
                remaining_budget = 0
            else:
                omitted_turns += 1
                item_truncated = True
                budget_exhausted = True
                remaining_budget = 0
                continue
        else:
            remaining_budget -= len(excerpt)
        if turn_trunc or blobs_folded > 0:
            item_truncated = True
        turn_obj = {
            "index": turn["index"],
            "time": turn["time"],
            "source_kind": "ask_user_card" if turn["text"].lstrip().startswith("【提问卡选择】") else "user",
            "excerpt": excerpt,
            "chars_original": orig_len,
            "chars_kept": len(excerpt),
            "truncated": turn_trunc,
        }
        if blobs_folded > 0:
            turn_obj["blobs_folded"] = blobs_folded
        rendered_turns.append(turn_obj)
    return rendered_turns, omitted_turns, item_truncated, remaining_budget, budget_exhausted


def since(state: Path, cfg: dict, args) -> dict:
    """纯只读按时间窗口提取本机历史索引增量会话与有界用户发言摘要。"""
    after_dt, until_dt = validate_since_args(args)
    window = {
        "after": after_dt.isoformat(),
        "until": until_dt.isoformat() if until_dt is not None else None,
        "queried_at": now(),
    }
    project_candidates, filters_meta, early = _resolve_since_filters(cfg, args)
    if early is not None:
        return _since_empty_response(early[0], early[1], window, filters_meta)

    try:
        index = safe_path(state / "index.sqlite3")
    except (OSError, ValueError):
        return _since_empty_response("index_unreadable", "index_unreadable", window, filters_meta)

    if not os.path.lexists(core.win_fs_path(index)):
        return _since_empty_response("index_missing", "index_missing", window, filters_meta)

    def _in_window(stamp_dt: dt.datetime) -> bool:
        return stamp_dt >= after_dt and (until_dt is None or stamp_dt < until_dt)

    filtered_stats = {
        "revisions_skipped": 0,
        "non_chat_skipped": 0,
        "subagent_without_user_turns": 0,
    }
    conn: sqlite3.Connection | None = None
    try:
        conn = _open_readonly(index, busy_timeout_ms=2000)
        sessions_map, filtered_stats, notes_set = _scan_since_sessions(
            conn,
            project_candidates,
            filters_meta["client"],
            filters_meta["include_revisions"],
            _in_window,
        )
        matched_aggs = [agg for agg in sessions_map.values() if agg["has_in_window"]]
        total_matched = len(matched_aggs)
        if total_matched == 0:
            return _since_empty_response(
                "no_match", "no_match", window, filters_meta, filtered_stats, sorted(notes_set)
            )

        ordered_sessions: list[tuple[dt.datetime, str, dict]] = []
        for agg in matched_aggs:
            if agg["has_assumed"]:
                notes_set.add("assumed_utc")
            agg["volumes"].sort(key=lambda item: (item[0], item[1], item[2]))
            ordered_sessions.append((agg["activity_dt"], agg["volumes"][-1][2], agg))
        ordered_sessions.sort(key=lambda row: (row[0], row[1]))

        omitted_sessions = max(0, total_matched - args.limit)
        selected_sessions = ordered_sessions[-args.limit:] if omitted_sessions else ordered_sessions
        top_truncated = omitted_sessions > 0
        budget_exhausted = False
        remaining_budget = SINCE_TOTAL_EXCERPT_BUDGET
        items: list[dict] = []

        for _, latest_path, agg in selected_sessions:
            entry: dict = {
                "path": latest_path,
                "paths": [v[2] for v in agg["volumes"]],
                "project": agg["project"],
                "device": agg["device"],
                "client": agg["client"],
                "time": agg["activity_dt"].isoformat(),
                "first_time": agg["first_dt"].isoformat(),
                "last_time": agg["last_dt"].isoformat(),
                "revision": agg["revision"],
                "user_turn_count": agg["user_turn_count"],
                "in_window_user_turn_count": agg["in_window_user_turn_count"],
            }
            if filters_meta["with_user_turns"]:
                rendered_turns, omitted_turns, item_trunc, remaining_budget, hit_budget = _render_since_user_turns(
                    conn, agg, _in_window, remaining_budget
                )
                if hit_budget:
                    budget_exhausted = True
                if item_trunc:
                    top_truncated = True
                entry["user_turns"] = rendered_turns
                entry["omitted_turns"] = omitted_turns
                entry["truncated"] = item_trunc
            items.append(entry)

        if budget_exhausted:
            notes_set.add("response_budget_reached")

        return {
            "status": "ok",
            "source": "local_index",
            "window": window,
            "filters": filters_meta,
            "count": len(items),
            "total_matched": total_matched,
            "omitted_sessions": omitted_sessions,
            "truncated": top_truncated,
            "filtered_stats": filtered_stats,
            "notes": sorted(notes_set),
            "items": items,
        }
    except (sqlite3.Error, OSError, ValueError, TypeError, UnicodeError) as exc:
        code = _classify_sqlite_error(exc) if isinstance(exc, sqlite3.OperationalError) else "index_unreadable"
        return _since_empty_response(code, code, window, filters_meta, filtered_stats)
    finally:
        if conn is not None:
            conn.close()
