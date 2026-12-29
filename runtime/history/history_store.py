# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""本地归档、只读快照、写入锁、索引增量更新与状态查询。"""
from __future__ import annotations

import contextlib
import datetime as dt
import errno
import hashlib
import json
import os
import re
import secrets
import shutil
import sqlite3
import stat
import sys
import threading
import time
import weakref
from pathlib import Path
from typing import Iterator, NamedTuple

sys.dont_write_bytecode = True

try:
    from runtime.l0_core import core
    from runtime.history import history_sanitize as sanitize
except ModuleNotFoundError as _exc:
    if not (_exc.name == "runtime" or (_exc.name or "").startswith("runtime.")):
        raise
    _here = str(Path(__file__).resolve().parent)
    if _here not in sys.path:
        sys.path.insert(0, _here)
    import core
    import history_sanitize as sanitize


# 保留原存储接口使用的脱敏与路径函数。
MAX_DOCUMENT = sanitize.MAX_DOCUMENT
ANTIGRAVITY_PRODUCTS = sanitize.ANTIGRAVITY_PRODUCTS
_MASK = sanitize._MASK
PRIVATE_KEY_RE = sanitize.PRIVATE_KEY_RE
_PRIVATE_KEY_MARKER_RE = sanitize._PRIVATE_KEY_MARKER_RE
_TOKEN_SECRET_RE = sanitize._TOKEN_SECRET_RE
_FIELD = sanitize._FIELD
lexical_path_key = sanitize.lexical_path_key
path_is_relative_to = sanitize.path_is_relative_to
redact = sanitize.redact
has_glob_magic = sanitize.has_glob_magic
normalize_exclude_rule = sanitize.normalize_exclude_rule
effective_exclusions = sanitize.effective_exclusions
is_excluded_path = sanitize.is_excluded_path
is_excluded_cwd = sanitize.is_excluded_cwd
scrub = sanitize.scrub
digest = sanitize.digest
label = sanitize.label
safe_path = sanitize.safe_path
policy_path = sanitize.policy_path
is_antigravity_scratch = sanitize.is_antigravity_scratch
is_dsh_headless = sanitize.is_dsh_headless
escape_turn_text = sanitize.escape_turn_text
unescape_turn_text = sanitize.unescape_turn_text
_parse_record_timestamp = sanitize._parse_record_timestamp
cwd_prefix_token = sanitize.cwd_prefix_token
compute_cwd_prefix_tokens = sanitize.compute_cwd_prefix_tokens
_parse_session_turns = sanitize._parse_session_turns


LIBRARY = "科研工作历史"


MARKER = "library.json"


MAX_PENDING_PACKET = MAX_DOCUMENT * 2 + 1024 * 1024


_HEX = re.compile(r"[0-9a-f]{24}")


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


STOP_CWD_LIMIT = 8192


AGY_BRAIN_PLAN_FILES = (
    "implementation_plan.md", "task.md", "walkthrough.md",
    ".system_generated/swarm/board.jsonl", ".system_generated/swarm/plan.json",
)


_AGY_TRANSCRIPTS = ("transcript.jsonl", "transcript_full.jsonl")


def stop_mask_key(path):
    p = core.strip_win_extended_drive(Path(path))
    # 与 Codex 无头回退身份一致，归档移动不应解除遮蔽。
    source = p.name if os.path.normcase(p.name).startswith("rollout-") else str(p.absolute())
    return digest(os.path.normcase(source))


def stop_directories(path: Path, cfg: dict) -> tuple[str, ...]:
    """仅用原件路径核对 Stop 登记，原件移走后仍能复查同一会话的转录与规划附件。"""
    saved = cfg.get("_stop_cwds")
    if not saved:
        return ()
    paths = [path]
    name = path.name.casefold()
    if name in _AGY_TRANSCRIPTS and ".system_generated" in map(os.path.normcase, path.parts):
        paths.extend(path.with_name(n) for n in _AGY_TRANSCRIPTS if n != name)
    elif name in {"board.jsonl", "plan.json"} and os.path.normcase(path.parent.name) == "swarm":
        generated = path.parent.parent
        if os.path.normcase(generated.name) == ".system_generated" and generated.parent.parent.name.casefold() == "brain":
            paths.extend(folder / n for folder in (generated / "logs", generated) for n in _AGY_TRANSCRIPTS)
    elif name in AGY_BRAIN_PLAN_FILES and path.parent.parent.name.casefold() == "brain":
        generated = path.parent / ".system_generated"
        paths.extend(folder / n for folder in (generated / "logs", generated) for n in _AGY_TRANSCRIPTS)
    return tuple(dict.fromkeys(cwd for p in paths if (cwd := saved.get(stop_mask_key(p)))))


def _mask_checksum(entries):
    return fingerprint(json.dumps(entries, sort_keys=True, separators=(",", ":")).encode("ascii"))


def _stop_cwds_checksum(entries: dict[str, str], excluded_evicted: bool = False) -> str:
    if excluded_evicted:
        return fingerprint(
            json.dumps(
                {"entries": entries, "excluded_evicted": True},
                sort_keys=True,
                separators=(",", ":"),
            ).encode("ascii")
        )
    return _mask_checksum(entries)


def load_stop_cwds_state(path) -> tuple[dict[str, str], bool]:
    target = safe_path(path)
    if not os.path.lexists(core.win_fs_path(target)):
        return {}, False
    # 这张表同时提供目录排除依据，损坏时按空表补扫可能泄露原已排除的会话。
    payload = read_json(target)
    entries = payload.get("entries")
    raw_evicted = payload.get("excluded_evicted", False)
    if (
        payload.get("schema") != 1
        or type(raw_evicted) is not bool
        or not isinstance(entries, dict)
        or not all(_HEX.fullmatch(k) and isinstance(v, str) and "\x00" not in v
                   and Path(v).is_absolute() for k, v in entries.items())
        or payload.get("sha256") != _stop_cwds_checksum(entries, raw_evicted)
    ):
        raise ValueError("invalid_stop_cwds")
    return entries, raw_evicted


def record_stop_cwd(path, cfg: dict, cwd_str: str) -> None:
    if not cwd_str or "\x00" in cwd_str or not cfg.get("_cwd_map_path"):
        return
    norm_cwd = os.path.normpath(str(cwd_str))
    if not Path(norm_cwd).is_absolute():
        return
    map_path = cfg["_cwd_map_path"]
    excluded_evicted = bool(cfg.get("_stop_cwds_excluded_evicted", False))
    if not excluded_evicted and "_stop_cwds_excluded_evicted" not in cfg:
        with contextlib.suppress(OSError, ValueError, RecursionError):
            _, disk_evicted = load_stop_cwds_state(map_path)
            if disk_evicted:
                excluded_evicted = True
                cfg["_stop_cwds_excluded_evicted"] = True
    cwds = dict(cfg.get("_stop_cwds", {}))
    exclusions = (
        cfg["exclude"]
        if "exclude" in cfg and isinstance(cfg.get("exclude"), (list, tuple, set, frozenset))
        else None
    )
    is_excl = is_excluded_cwd(norm_cwd, exclusions) if exclusions is not None else False

    def _persist() -> None:
        payload: dict = {
            "schema": 1,
            "entries": cwds,
            "sha256": _stop_cwds_checksum(cwds, excluded_evicted),
        }
        if excluded_evicted:
            payload["excluded_evicted"] = True
        save(map_path, payload)
        cfg["_stop_cwds"] = cwds
        cfg["_stop_cwds_excluded_evicted"] = excluded_evicted

    key = stop_mask_key(path)
    if key in cwds:
        same_val = cwds.get(key) == norm_cwd
        is_tail = next(reversed(cwds)) == key
        if not is_tail or not same_val:
            cwds.pop(key, None)
            cwds[key] = norm_cwd
        if not same_val or (not is_tail and (is_excl or len(cwds) >= STOP_CWD_LIMIT)):
            _persist()
        elif not is_tail:
            cfg["_stop_cwds"] = cwds
        return
    if len(cwds) >= STOP_CWD_LIMIT:
        if exclusions is None:
            # 未提供排除规则时不可盲目淘汰旧记录。
            raise ValueError("stop_cwds_full")
        pending_keys = cfg.get("_pending_stop_keys") or ()
        need = len(cwds) - STOP_CWD_LIMIT + 1
        archived_normal = [
            k for k, v in cwds.items()
            if not is_excluded_cwd(v, exclusions) and k not in pending_keys
        ]
        pending_normal = [
            k for k, v in cwds.items()
            if not is_excluded_cwd(v, exclusions) and k in pending_keys
        ]
        evict_candidates = archived_normal + pending_normal
        if len(evict_candidates) >= need:
            for k in evict_candidates[:need]:
                cwds.pop(k, None)
        else:
            for k in evict_candidates:
                cwds.pop(k, None)
            if is_excl:
                rem = len(cwds) - STOP_CWD_LIMIT + 1
                if rem > 0:
                    for k in list(cwds.keys())[:rem]:
                        cwds.pop(k, None)
                    excluded_evicted = True
            else:
                if evict_candidates:
                    _persist()
                return
    cwds[key] = norm_cwd
    _persist()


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


@contextlib.contextmanager
def _open_file(path, flags, mode):
    fd = os.open(path, flags, 0o600)
    try:
        with os.fdopen(fd, mode, closefd=False) as stream:
            yield stream
    finally:
        os.close(fd)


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
    with _open_file(fs_path, flags, "rb") as f:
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


_JSON_WRITE_LOCK = threading.RLock()


def save(path: Path, data: dict, *, state: Path | None = None, storage: dict | None = None):
    raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
    if path.name == _INDEX_STATE_NAME and len(raw) > _INDEX_STATE_MAX_BYTES:
        raise ValueError("index_state_oversize")
    if storage is not None:
        check_storage_budget(state or path.parent, storage, side=storage.get("_sync_side"),
                             required_bytes=len(raw), scheduled=bool(storage.get("_scheduled")),
                             warnings_out=storage.get("_storage_warnings"))
    _save_local_bytes(path, raw, state=state)


def _save_local_bytes(path: Path, raw: bytes, *, state: Path | None = None):
    """本机状态由 history.lock 串行写入。交付线程共用一个有归属标记的原子写入暂存文件。"""
    target = safe_path(path)
    state = safe_path(state or target.parent)
    if not target.is_relative_to(state):
        raise ValueError("outside_history_state")
    with _JSON_WRITE_LOCK:
        core._ensure_safe_parent(target, dir_mode=0o700)
        purpose = "cae-history-json"
        slot, verified = _validate_managed_slot_dir(
            state, ".json-staging", frozenset({"owner.json", "payload.tmp"}), purpose, "unsafe_staging"
        )
        if verified is None:
            core.win_fs_path(slot).mkdir(mode=0o700)
        if verified is None or not verified.members:
            if verified is not None:
                _require_slot_member(slot, verified, "owner.json", "unsafe_staging")
            marker = {"schema": 1, "purpose": purpose, "state_id": _state_owner_digest(state)}
            core.write_new_bytes(slot / "owner.json", json.dumps(marker).encode(), dir_mode=0o700)
        tmp = slot / "payload.tmp"
        fs_tmp = core.win_fs_path(tmp)
        if verified is not None and "payload.tmp" in verified.members:
            _require_slot_member(slot, verified, "owner.json", "unsafe_staging")
            _require_slot_member(slot, verified, "payload.tmp", "unsafe_staging")
            fs_tmp.unlink()
        fs_target = core.win_fs_path(target)
        old = regular(target) if os.path.lexists(fs_target) else None
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        with _open_file(fs_tmp, flags, "wb") as fp:
            fp.write(raw)
            fp.flush()
            os.fsync(fp.fileno())
            written = os.fstat(fp.fileno())
        if not os.path.samestat(written, regular(tmp)):
            raise ValueError("state_file_changed")
        if old is None:
            if os.path.lexists(fs_target):
                raise ValueError("state_file_changed")
        elif not os.path.samestat(old, regular(target)):
            raise ValueError("state_file_changed")
        os.replace(fs_tmp, fs_target)


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def state_path(explicit: str | Path | None = None) -> Path:
    """确定本机历史状态根目录的词法路径：--state-dir > CAE_HISTORY_HOME > UGUARD_HISTORY_STATE_DIR > 平台默认。"""
    if explicit is not None and str(explicit).strip():
        return policy_path(explicit)
    for env_key in ("CAE_HISTORY_HOME", "UGUARD_HISTORY_STATE_DIR"):
        override = os.environ.get(env_key, "")
        if override.strip():
            return policy_path(override)
    if os.name == "nt":
        local_app = os.environ.get("LOCALAPPDATA", "").strip()
        base = Path(local_app) if local_app else (Path.home() / "AppData/Local")
    else:
        base = Path.home() / ".local/state"
    return policy_path(base / "cae-harness/history")


def _wsl_drive(path: Path) -> bool:
    return (os.name == "posix" and len(path.parts) >= 3 and path.parts[0] == "/"
            and path.parts[1] == "mnt" and re.fullmatch("[A-Za-z]", path.parts[2]) is not None)


def mounted(path: Path) -> bool:
    """WSL 的驱动器路径未挂载时，不能用本地目录代替云盘。"""
    if _wsl_drive(path):
        return Path(*path.parts[:3]).is_mount()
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
    if "\x00" in raw_dest:
        return "destination_unreachable"
    dest = core.strip_win_extended_drive(Path(raw_dest))
    if _wsl_drive(dest):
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
    except (OSError, ValueError):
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
    raw_dest = cfg.get("dest") if isinstance(cfg, dict) else ""
    if (not isinstance(raw_dest, str) or not raw_dest.strip()
            or not isinstance(cfg.get("library"), str) or not cfg["library"]):
        return False
    try:
        dest = safe_path(Path(raw_dest))
        return enroll(dest, cfg['library'], True,
                      expected_sha256=cfg.get('library_sha256')) == cfg['library']
    except (ValueError, OSError, RecursionError):
        return False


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
    for file in _pending_files(state):
        try:
            paths.add(make_path(read_json(file, max_bytes=MAX_PENDING_PACKET)["item"]))
        except (TypeError, KeyError, RecursionError) as exc:
            # 路径不全时不能用旧清单跳过采集，否则重读成功的暂存件可能覆盖现行原件。
            raise ValueError("damaged_pending") from exc
    return paths


def _pending_files(state: Path) -> Iterator[Path]:
    """首次入队前可以没有目录。已有目录读取失败时，不能把待交付集合当作空集。"""
    pending = core.win_fs_path(safe_path(state / "pending"))
    try:
        pending.lstat()
    except FileNotFoundError:
        return
    for path in pending.iterdir():
        if path.match("*.json"):
            yield core.strip_win_extended_drive(path)


def pending_count(state: Path, issues: list[str]) -> int:
    """无法核实条数时保留整数字段，调用方须同时报告 pending_unreadable。"""
    try:
        return sum(1 for _ in _pending_files(state))
    except (OSError, ValueError):
        if "pending_unreadable" not in issues:
            issues.append("pending_unreadable")
        return 0


_EXCLUDED_SEEN_REL = Path("state") / "excluded_seen.json"


_SOURCE_STAT_CACHE_REL = Path("state") / "source_stat_cache.json"


_WATERMARKS_REL = Path("state") / "watermarks.json"


_LOCAL_DOCS_REL = Path("state") / "local_docs.json"


def source_path_sha256(path: str | Path) -> str:
    return fingerprint(lexical_path_key(path).encode("utf-8"))


def _parse_iso_utc_safe(raw: object) -> dt.datetime | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        parsed = dt.datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
        return parsed.astimezone(dt.timezone.utc) if parsed.tzinfo else parsed.replace(tzinfo=dt.timezone.utc)
    except (ValueError, OverflowError):
        return None


def load_excluded_seen(state: Path, *, now_dt: dt.datetime | None = None) -> dict[str, dict]:
    """读取并按 7 天有效期过滤 state/excluded_seen.json，仅含非内容统计字段。"""
    cur_now = now_dt or dt.datetime.now(dt.timezone.utc)
    target = safe_path(state / _EXCLUDED_SEEN_REL)
    fs_target = core.win_fs_path(target)
    if not os.path.lexists(fs_target):
        return {}
    try:
        payload = read_json(target, max_bytes=4 * 1024 * 1024)
    except (OSError, ValueError, TypeError):
        return {}
    raw_entries = payload.get("entries")
    items = (
        raw_entries.values()
        if isinstance(raw_entries, dict)
        else (raw_entries if isinstance(raw_entries, list) else ())
    )
    active: dict[str, dict] = {}
    for entry in items:
        if not isinstance(entry, dict):
            continue
        psha = entry.get("path_sha256")
        sz = entry.get("size")
        mt = entry.get("mtime_ns")
        exp_raw = entry.get("expires_at")
        exp_dt = _parse_iso_utc_safe(exp_raw)
        if (
            isinstance(psha, str)
            and re.fullmatch(r"[0-9a-f]{64}", psha)
            and type(sz) is int
            and sz >= 0
            and type(mt) is int
            and mt >= 0
            and exp_dt is not None
            and exp_dt > cur_now
        ):
            active[psha] = {
                "path_sha256": psha,
                "size": sz,
                "mtime_ns": mt,
                "expires_at": str(exp_raw),
            }
    return active


NEGATIVE_STAT_REASONS = frozenset({
    "oversize_session", "oversize_record", "malformed_record", "invalid_transcript", "empty_or_unrecognized",
})


def _valid_negative(entry: dict) -> bool:
    reason = entry.get("reason")
    stamp = _parse_iso_utc_safe(entry.get("updated_at"))
    return (isinstance(reason, str) and reason in NEGATIVE_STAT_REASONS and stamp is not None
            and dt.timedelta() <= dt.datetime.now(dt.timezone.utc) - stamp < dt.timedelta(days=7))


def load_source_stat_cache(state: Path) -> dict[str, dict]:
    """加载源文件正负双向 stat 缓存。"""
    target = safe_path(state / _SOURCE_STAT_CACHE_REL)
    if not os.path.lexists(core.win_fs_path(target)):
        return {}
    try:
        payload = read_json(target, max_bytes=16 * 1024 * 1024)
    except (OSError, ValueError, TypeError):
        return {}
    entries = payload.get("entries")
    if payload.get("schema") != 1 or not isinstance(entries, dict):
        return {}
    out: dict[str, dict] = {}
    for k, v in entries.items():
        if (
            isinstance(k, str)
            and re.fullmatch(r"[0-9a-f]{64}", k)
            and isinstance(v, dict)
            and (v.get("kind") == "positive" or v.get("kind") == "negative" and _valid_negative(v))
            and type(v.get("size")) is int
            and type(v.get("mtime_ns")) is int
        ):
            out[k] = v
    return out


def save_source_stat_cache(state: Path, entries: dict[str, dict]) -> None:
    target = safe_path(state / _SOURCE_STAT_CACHE_REL)
    core.atomic_write_json(target, {"schema": 1, "entries": entries}, reject_hardlink=True, dir_mode=0o700)


def is_negative_stat_cached(cache_map: dict[str, dict], source_path: Path, st: os.stat_result) -> bool:
    psha = source_path_sha256(source_path)
    entry = cache_map.get(psha)
    return bool(
        entry
        and entry.get("kind") == "negative"
        and _valid_negative(entry)
        and entry.get("size") == st.st_size
        and entry.get("mtime_ns") == st.st_mtime_ns
    )


def record_negative_stat_cache(
    cache_map: dict[str, dict],
    source_path: Path,
    st: os.stat_result,
    reason: str,
) -> None:
    if reason not in NEGATIVE_STAT_REASONS:
        return
    psha = source_path_sha256(source_path)
    cache_map[psha] = {
        "kind": "negative",
        "path_sha256": psha,
        "size": int(st.st_size),
        "mtime_ns": int(st.st_mtime_ns),
        "reason": str(reason),
        "updated_at": now(),
    }


def owner(cfg):
    return label(cfg['device']) + "-" + label(cfg['side'])


def load_ledger(cfg, source, *, required=False):
    root = safe_path(Path(cfg['dest']) / LIBRARY)
    name = safe_path(root / '同步状态' / (source + '.json'))
    if not required and source == owner(cfg) and not core.win_fs_path(name).is_file():
        return {"schema": 1, "library": cfg['library'], "docs": {}, "readback": {}}
    ledger = read_json(name, max_bytes=MAX_DOCUMENT, cloud=True)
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


def _index_preserved(db, cfg, docs, queued=()):
    """升级时允许正常的追加及有旧版原文可回读的改写，拒绝同路径的内容回退。"""
    root = safe_path(Path(cfg["dest"]) / LIBRARY)
    for path, text in db.execute("SELECT path,body FROM docs WHERE owner=?", (owner(cfg),)):
        if path in queued:
            continue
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


def index_db_path(state: Path) -> Path:
    return safe_path(state / "index" / "history.db")


def resolve_readonly_index_path(state: Path) -> Path:
    primary = index_db_path(state)
    fs_primary = core.win_fs_path(primary)
    if os.path.lexists(fs_primary) or _has_index_sidecar(primary):
        return primary
    legacy = safe_path(state / "index.sqlite3")
    fs_legacy = core.win_fs_path(legacy)
    if os.path.lexists(fs_legacy) or _has_index_sidecar(legacy):
        return legacy
    return primary


def is_local_index_ok(watermarks: dict) -> bool:
    """严格代数水位判定：local_index_ok = (index_gen >= capture_gen and len(dirty_doc_ids) == 0)。"""
    cap_gen = watermarks.get("capture_gen")
    idx_gen = watermarks.get("index_gen")
    dirty = watermarks.get("dirty_doc_ids")
    return (
        type(cap_gen) is int
        and cap_gen >= 0
        and type(idx_gen) is int
        and idx_gen >= 0
        and isinstance(dirty, list)
        and idx_gen >= cap_gen
        and len(dirty) == 0
    )


def load_watermarks(state: Path) -> dict:
    target = safe_path(state / _WATERMARKS_REL)
    if not os.path.lexists(core.win_fs_path(target)):
        return {"schema": 1, "capture_gen": 0, "index_gen": 0, "dirty_doc_ids": []}
    payload = read_json(target, max_bytes=4 * 1024 * 1024)
    cap_gen = payload.get("capture_gen")
    idx_gen = payload.get("index_gen")
    dirty = payload.get("dirty_doc_ids")
    if (
        payload.get("schema") != 1
        or type(cap_gen) is not int
        or cap_gen < 0
        or type(idx_gen) is not int
        or idx_gen < 0
        or not isinstance(dirty, list)
        or not all(isinstance(d, str) and d for d in dirty)
    ):
        raise ValueError("invalid_watermarks")
    return {
        "schema": 1,
        "capture_gen": cap_gen,
        "index_gen": idx_gen,
        "dirty_doc_ids": list(dict.fromkeys(dirty)),
    }


def save_watermarks(state: Path, capture_gen: int, index_gen: int, dirty_doc_ids: list[str]) -> dict:
    if type(capture_gen) is not int or capture_gen < 0 or type(index_gen) is not int or index_gen < 0:
        raise ValueError("invalid_watermarks")
    dedup_dirty = [d for d in dict.fromkeys(dirty_doc_ids) if isinstance(d, str) and d]
    lock_file = safe_path(state / "state" / "watermarks.lock")
    target = safe_path(state / _WATERMARKS_REL)
    payload = {
        "schema": 1,
        "capture_gen": capture_gen,
        "index_gen": index_gen,
        "dirty_doc_ids": dedup_dirty,
        "updated_at": now(),
    }
    with core.advisory_file_lock(lock_file, dir_mode=0o700):
        core.atomic_write_json(target, payload, reject_hardlink=True, dir_mode=0o700)
    return payload


def _can_publish(state, cfg, ledger, issues, *, rebuild_from=None, readonly=False, prior=None):
    """来源由一个环境独占。云盘回退或清单未到齐时，连回读回执也不能覆盖。"""
    index = resolve_readonly_index_path(state)
    if prior is None and (_has_index_sidecar(index) or os.path.lexists(core.win_fs_path(state / _PUBLISH_INTENT_NAME))):
        issues.append("index_recovery_required")
        return False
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
    if prior is not None or os.path.lexists(core.win_fs_path(index)):
        try:
            queued_local = pending_paths(state)
        except (OSError, ValueError):
            issues.append("pending_unreadable")
            return False
        try:
            connection = contextlib.nullcontext(prior) if prior is not None else contextlib.closing(_open_readonly(index))
            with connection as db:
                if not _index_preserved(db, cfg, ledger["docs"], queued_local):
                    issues.append("owner_manifest_regressed")
                    return False
        except (sqlite3.Error, OSError, ValueError):
            issues.append("index_recovery_required")
            return False
    if present and not readonly:
        save(checkpoint, current)
    return True


def _generation(ledger):
    return digest(json.dumps(ledger['docs'], ensure_ascii=False, sort_keys=True))


_LEGACY_TMP_DIR_RE = re.compile(r"^tmp[a-z0-9_]{6,20}$", re.I)


_LEGACY_UNREADABLE_RE = re.compile(r"^index-unreadable-[0-9a-f]{12,64}\.sqlite3$", re.I)


_STAGING_DIR_NAME = ".reindex-staging"


_PUBLISH_INTENT_NAME = ".index-publish.json"


_INDEX_STATE_NAME = "index_state.json"


_INDEX_STATE_MAX_BYTES = 64 * 1024


# 本地至少保留四份最大正文的容量，宿主卷另考虑虚拟磁盘分配和其他应用的并发写入。
MIN_LOCAL_FREE_RESERVE = 4 * MAX_DOCUMENT


MIN_WSL_HOST_FREE_RESERVE = 4 * MIN_LOCAL_FREE_RESERVE


_WSL_SMALL_WRITE_BYTES = 64 * 1024 * 1024


READONLY_LOCK_TIMEOUT_MS = 2000


WRITER_LOCK_TIMEOUT_MS = 3000


_WIN_GUARD_OFFSET_HIGH = 0x7FFF0000


class StorageBudgetError(OSError):
    """本地状态卷或 WSL 宿主物理卷空间不足或无法核实承载卷余量时抛出的受控存储预算异常。"""

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(errno.ENOSPC, detail or reason)
        self.reason = reason


def _scan_legacy_artifacts(state: Path) -> dict:
    """纯只读扫描状态目录直接子项中的旧版无归属临时索引残留与隔离状态，绝不进入未知子树或删除文件。"""
    fs_state = core.win_fs_path(state)
    orphan_dirs = 0
    unreadable_files = 0
    orphan_bytes = 0
    scan_complete = True
    staging_state = "absent"
    if not os.path.lexists(fs_state) or not fs_state.is_dir():
        return {
            "legacy_orphan_temp_dirs": 0,
            "legacy_unreadable_indexes": 0,
            "legacy_temp_bytes": 0,
            "legacy_scan_complete": True,
            "staging_state": "absent",
        }
    try:
        entries = sorted(fs_state.iterdir(), key=lambda p: p.name)
    except OSError:
        return {
            "legacy_orphan_temp_dirs": 0,
            "legacy_unreadable_indexes": 0,
            "legacy_temp_bytes": 0,
            "legacy_scan_complete": False,
            "staging_state": "unknown",
        }
    for entry in entries:
        name = entry.name
        try:
            st = entry.lstat()
        except OSError:
            scan_complete = False
            continue
        if name == _STAGING_DIR_NAME:
            staging_state = "present" if stat.S_ISDIR(st.st_mode) and not stat.S_ISLNK(st.st_mode) else "unsafe"
            continue
        if stat.S_ISLNK(st.st_mode):
            continue
        if stat.S_ISREG(st.st_mode) and _LEGACY_UNREADABLE_RE.fullmatch(name):
            unreadable_files += 1
            orphan_bytes += st.st_size
            continue
        if stat.S_ISDIR(st.st_mode) and _LEGACY_TMP_DIR_RE.fullmatch(name):
            clean_dir = core.strip_win_extended_drive(entry)
            if core.is_reparse_or_link(clean_dir):
                continue
            matched_member = False
            for member_name in ("index.sqlite3", "index.sqlite3-journal"):
                mpath = entry / member_name
                if not os.path.lexists(mpath):
                    continue
                try:
                    mst = mpath.lstat()
                except OSError:
                    scan_complete = False
                    continue
                if stat.S_ISREG(mst.st_mode) and not stat.S_ISLNK(mst.st_mode):
                    matched_member = True
                    orphan_bytes += mst.st_size
            if matched_member:
                orphan_dirs += 1
    return {
        "legacy_orphan_temp_dirs": orphan_dirs,
        "legacy_unreadable_indexes": unreadable_files,
        "legacy_temp_bytes": orphan_bytes,
        "legacy_scan_complete": scan_complete,
        "staging_state": staging_state,
    }


def _last_index_progress(state: Path) -> tuple[dict[str, str], dict[str, int], dict[str, int], bool]:
    """正式库暂缺时保留各来源的代次、记录数和正文字节下界。旧进度可能没有统计量。"""
    path = safe_path(state / _INDEX_STATE_NAME)
    if not os.path.lexists(core.win_fs_path(path)):
        return {}, {}, {}, False
    record = read_json(path, max_bytes=_INDEX_STATE_MAX_BYTES)
    generations = record.get("generations", {})
    counts = record.get("document_counts", {})
    sizes = record.get("document_bytes", {})
    if record.get("schema") != 1 or not isinstance(generations, dict):
        raise ValueError("invalid_index_state")
    for stats in (counts, sizes):
        if (not isinstance(stats, dict) or (stats and stats.keys() != generations.keys())
                or any(type(value) is not int or value < 0 for value in stats.values())):
            raise ValueError("invalid_index_state")
    return generations, counts, sizes, record.get("current") is True


def _inspect_local_index_health_readonly(state: Path) -> tuple[bool, str | None, dict]:
    """纯只读核验本机代数水位（index_gen >= capture_gen 且 dirty_doc_ids 为空）与 SQLite 索引健康度。"""
    try:
        wm = load_watermarks(state)
    except (OSError, ValueError, TypeError):
        return False, "invalid_watermarks", {"capture_gen": 0, "index_gen": 0, "dirty_doc_ids": []}

    watermark_ok = is_local_index_ok(wm)
    try:
        pub_path = safe_path(state / _PUBLISH_INTENT_NAME)
        if os.path.lexists(core.win_fs_path(pub_path)):
            return False, "index_recovery_required", wm
        index = resolve_readonly_index_path(state)
    except (OSError, ValueError):
        return False, "index_recovery_required", wm

    fs_index = core.win_fs_path(index)
    for ext in ("-journal", "-wal", "-shm"):
        if os.path.lexists(fs_index.with_name(fs_index.name + ext)):
            return False, "index_recovery_required", wm
    if os.path.lexists(fs_index):
        try:
            with contextlib.closing(_open_readonly(index, busy_timeout_ms=0)) as db:
                if db.execute("PRAGMA user_version").fetchone() != (_INDEX_SCHEMA,):
                    return False, "index_update_pending", wm
        except sqlite3.Error as exc:
            return False, _classify_sqlite_error(exc), wm
        except (OSError, ValueError):
            return False, "index_recovery_required", wm
    elif wm["capture_gen"] > 0:
        return False, "index_missing", wm

    if not watermark_ok:
        return False, "index_watermark_behind", wm
    return True, None, wm


def compute_cloud_sync_status(
    cfg: dict | None,
    *,
    online: bool,
    pending_cnt: int,
    cloud_issues: list[str] | set[str] = (),
    remote_generations_behind: bool = False,
) -> str:
    """正交云盘同步状态判定：'ok' | 'unconfigured' | 'pending' | 'error'。"""
    raw_dest = (cfg or {}).get("dest") if isinstance(cfg, dict) else ""
    if not isinstance(raw_dest, str) or not raw_dest.strip():
        return "unconfigured"
    error_codes = {
        "invalid_manifest",
        "owner_manifest_regressed",
        "pending_excluded_delete_failed",
        "remote_manifest_regressed",
        "owner_manifest_incomplete",
        "owner_manifest_unconfirmed",
        "owner_manifest_changed",
        "owner_manifest_oversize",
        "pending_or_destination_invalid",
        "missing_previous_document",
        "destination_disk_low",
        "sync_incomplete",
        "unverified_cloud_document",
    }
    if any(code in error_codes for code in cloud_issues):
        return "error"
    if not online or pending_cnt > 0 or any(c in cloud_issues for c in ("readback_pending", "readback_publish_failed")) or remote_generations_behind:
        return "pending"
    return "ok"


def status(state, cfg):
    cloud_configured = bool(isinstance(cfg.get("dest"), str) and cfg["dest"].strip())
    online = check_destination(cfg) if cloud_configured else False
    issues = []
    cloud_issues = []
    ack_count = mutual = verified = 0
    sources = []
    others = set()
    generations = {}
    if online:
        sources = _sources(cfg)
        own = owner(cfg)
        alias = cfg.get("alias") or cfg["device"].rpartition("-")[0]
        generation = None
        local_ack = {}
        try:
            local = load_ledger(cfg, own)
            if _can_publish(state, cfg, local, cloud_issues, readonly=True) and own in sources:
                generation = _generation(local)
                generations[own] = generation
                local_ack = local["readback"]
                verified += 1
        except (OSError, ValueError, KeyError, TypeError, RecursionError, sqlite3.Error):
            cloud_issues.append("invalid_manifest")
        for source in sources:
            if source == own:
                continue
            try:
                ledger = load_ledger(cfg, source)
            except (OSError, ValueError, KeyError, TypeError, RecursionError):
                cloud_issues.append("invalid_manifest")
                continue
            generations[source] = _generation(ledger)
            if local_ack.get(source) != generations[source]:
                cloud_issues.append("readback_pending")
            verified += 1
            entry = next(iter(ledger["docs"].values()), None)
            device = entry["device"] if entry else source.rpartition("-")[0]
            name, _, token = device.rpartition("-")
            if name and name != alias and re.fullmatch("[0-9a-f]{16}", token):
                others.add(name)
            if generation is not None and ledger["readback"].get(own) == generation:
                ack_count += 1
                mutual += local_ack.get(source) == generations[source]
    issues.extend(cloud_issues)
    local_index_ok, index_issue, watermarks = _inspect_local_index_health_readonly(state)
    if index_issue and index_issue not in issues:
        issues.append(index_issue)

    remote_behind = False
    if online:
        try:
            saved_gens, _, _, saved_cur = _last_index_progress(state)
            own_key = owner(cfg)
            remote_gens = {k: v for k, v in generations.items() if k != own_key}
            saved_remote = {k: v for k, v in saved_gens.items() if k != own_key}
            if saved_remote != remote_gens or (remote_gens and not saved_cur):
                remote_behind = True
        except (OSError, ValueError, TypeError):
            remote_behind = True

    capture_issues: list[str] = []
    pending_cnt = pending_count(state, capture_issues)
    local_capture_ok = len(capture_issues) == 0
    for ci in capture_issues:
        if ci not in issues:
            issues.append(ci)
    if online and pending_cnt:
        issues.append("pending_documents")

    cloud_sync_status = compute_cloud_sync_status(
        cfg,
        online=online,
        pending_cnt=pending_cnt,
        cloud_issues=cloud_issues,
        remote_generations_behind=remote_behind,
    )
    legacy = _scan_legacy_artifacts(state)
    warnings = {}
    if legacy["legacy_orphan_temp_dirs"]:
        warnings["legacy_orphan_temp_dirs"] = legacy["legacy_orphan_temp_dirs"]
    if legacy["legacy_unreadable_indexes"]:
        warnings["legacy_unreadable_indexes"] = legacy["legacy_unreadable_indexes"]
    previous = safe_path(state / 'last.json')

    if not local_capture_ok or not local_index_ok or cloud_sync_status == "error":
        top_status = "partial"
    elif cloud_configured and not online:
        top_status = "offline"
    elif issues:
        top_status = "partial"
    else:
        top_status = "ok"

    result = {
        "status": top_status,
        "local_capture_ok": local_capture_ok,
        "local_index_ok": local_index_ok,
        "cloud_sync_status": cloud_sync_status,
        "watermarks": {
            "capture_gen": watermarks["capture_gen"],
            "index_gen": watermarks["index_gen"],
            "dirty_doc_ids": list(watermarks["dirty_doc_ids"]),
        },
        "issues": dict.fromkeys(issues, 1),
        "enabled": cfg.get("enabled", False),
        "device": cfg["device"],
        "side": cfg["side"],
        "devices": len(sources),
        "readback": ack_count,
        "verified_sources": verified,
        "mutual_readback": mutual,
        "other_device_aliases": len(others),
        "cloud_visible": online,
        "pending": pending_cnt,
        "index_current": local_index_ok and not remote_behind and cloud_sync_status != "error",
        "warnings": warnings,
        "storage": legacy,
        "last_sync": read_json(previous) if core.win_fs_path(previous).exists() else {},
    }
    if cloud_configured and not online:
        result["offline_reason"] = diagnose_offline_reason(cfg)
    return result


_INDEX_SCHEMA = 1


SQL_MAX_SNAPSHOT = 1024 * 1024 * 1024


def _read_proc_mountinfo() -> str:
    try:
        with open("/proc/self/mountinfo", "r", encoding="utf-8", errors="replace") as fp:
            data = fp.read(256 * 1024 + 1)
            return data if len(data) <= 256 * 1024 else ""
    except OSError:
        return ""


def _unescape_mountinfo_field(raw: str) -> str:
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), raw)


def _wsl_mount_table(mountinfo_text: str) -> dict[str, str | None]:
    """保留各层挂载点。仅为可确认的本地 DrvFS 挂载点登记宿主盘符。"""
    found: dict[str, str | None] = {}
    for line in mountinfo_text.splitlines():
        lhs, sep, rhs = line.partition(" - ")
        if not sep:
            continue
        lcols = lhs.split()
        rcols = rhs.split()
        if len(lcols) < 5 or len(rcols) < 2:
            continue
        mount_point = _unescape_mountinfo_field(lcols[4])
        if mount_point in found:
            # 同一目录存在重叠挂载时，不能仅凭记录顺序确定可见层。
            found[mount_point] = None
            continue
        found[mount_point] = None
        fstype = rcols[0].lower()
        source = _unescape_mountinfo_field(rcols[1])
        super_opts = rcols[2] if len(rcols) >= 3 else ""
        is_drvfs = fstype == "drvfs" or (
            fstype == "9p" and (source.lower() == "drvfs" or "aname=drvfs" in super_opts.lower())
        )
        if not is_drvfs:
            continue
        vol_hint = ""
        m_opt = re.search(r"(?:^|[;,])path=([^;,]+)", super_opts, re.I)
        if m_opt:
            vol_hint = _unescape_mountinfo_field(m_opt.group(1)).strip()
        elif source.lower() != "drvfs":
            vol_hint = source.strip()
        if vol_hint.startswith(("\\\\", "//")) and not vol_hint.startswith(("\\\\?\\", "//?/")):
            # 忽略远程 SMB 网络共享，仅纳入宿主本地盘符卷
            continue
        m_drv = re.match(r"^(?:\\\\\?\\)?([A-Za-z]:)", vol_hint)
        if m_drv:
            found[mount_point] = m_drv.group(1).lower()
    return found


def _volume_capacity_and_free(target_path: str | Path, *, allow_parent_fallback: bool = True) -> tuple[int, int]:
    p = core.win_fs_path(Path(target_path))
    if os.path.lexists(p):
        probe = p
    elif allow_parent_fallback:
        probe = p.parent
    else:
        raise FileNotFoundError(f"host_mount_missing: {target_path}")
    usage = shutil.disk_usage(probe)
    return int(usage.total), int(usage.free)


def check_storage_budget(
    state: Path,
    cfg: dict | None,
    *,
    side: str | None = None,
    required_bytes: int,
    is_rebuild: bool = False,
    scheduled: bool = False,
    warnings_out: list[str] | None = None,
) -> bool:
    """校验本机与宿主卷的空间预算。仅在未确认 WSL 承载卷而准许小额写入时返回 False。"""
    req = max(0, int(required_bytes))
    probe_target = state if os.path.lexists(core.win_fs_path(state)) else state.parent
    try:
        _total, local_free = _volume_capacity_and_free(probe_target, allow_parent_fallback=True)
    except OSError as exc:
        raise StorageBudgetError("insufficient_disk_space", str(exc)) from exc
    if local_free < req + MIN_LOCAL_FREE_RESERVE:
        raise StorageBudgetError(
            "insufficient_disk_space",
            f"local_free={local_free} < required={req + MIN_LOCAL_FREE_RESERVE}",
        )

    eff_side = (side or (cfg or {}).get("side") or "").strip().lower()
    if eff_side != "wsl":
        return True
    # 只有最内层挂载点是已确认的 DrvFS 时，来宾可用空间才直接反映该宿主卷的余量。
    state_posix = str(state).replace("\\", "/")
    table = _wsl_mount_table(_read_proc_mountinfo())
    inner = max((mp for mp in table if state_posix == mp or state_posix.startswith(mp.rstrip("/") + "/")),
                key=len, default="")
    if table.get(inner):
        if local_free < req + MIN_WSL_HOST_FREE_RESERVE:
            raise StorageBudgetError("host_disk_low", f"host_free={local_free}")
        return True

    explicit_mount = (
        os.environ.get("UGUARD_HISTORY_HOST_MOUNT", "").strip()
        or str((cfg or {}).get("wsl_host_mount") or "").strip()
    )
    if explicit_mount:
        exp_path = Path(explicit_mount)
        if (not exp_path.is_absolute() or ".." in exp_path.parts or "\x00" in explicit_mount
                or not core.is_safe_local_path(exp_path)):
            raise StorageBudgetError("host_disk_unknown", "unsafe_host_mount")
        fs_exp = core.win_fs_path(exp_path)
        if not os.path.lexists(fs_exp) or not fs_exp.is_dir():
            raise StorageBudgetError("host_disk_unknown", "explicit_host_mount_missing")
        exp_posix = exp_path.as_posix().rstrip("/") or "/"
        if not table.get(exp_posix):
            raise StorageBudgetError("host_disk_unknown", "explicit_host_mount_not_drvfs")
        try:
            _htotal, host_free = _volume_capacity_and_free(explicit_mount, allow_parent_fallback=False)
        except OSError as exc:
            raise StorageBudgetError("host_disk_unknown", str(exc)) from exc
        if host_free < req + MIN_WSL_HOST_FREE_RESERVE:
            raise StorageBudgetError(
                "host_disk_low",
                f"host_free={host_free} < required={req + MIN_WSL_HOST_FREE_RESERVE}",
            )
        return True

    mounts = {volume: mp for mp, volume in table.items() if volume}
    if not mounts:
        if scheduled or is_rebuild or req > _WSL_SMALL_WRITE_BYTES:
            raise StorageBudgetError("host_disk_unknown", "no_drvfs_mounts_visible")
        if warnings_out is not None and "host_disk_unknown" not in warnings_out:
            warnings_out.append("host_disk_unknown")
        return False

    host_frees: list[int] = []
    probe_failed = False
    for mp in mounts.values():
        try:
            _htotal, hfree = _volume_capacity_and_free(mp, allow_parent_fallback=False)
            host_frees.append(hfree)
        except OSError:
            probe_failed = True
            continue
    if host_frees and min(host_frees) < req + MIN_WSL_HOST_FREE_RESERVE:
        raise StorageBudgetError(
            "host_disk_low",
            f"min_host_free={min(host_frees)} < required={req + MIN_WSL_HOST_FREE_RESERVE}",
        )
    # 已挂载卷集合可能不含 VHDX 所在卷。候选卷的最小值只能用于提前拒绝，不能据此确认空间充足。
    if scheduled or req > _WSL_SMALL_WRITE_BYTES or (is_rebuild and (probe_failed or not host_frees)):
        raise StorageBudgetError("host_disk_unknown", "drvfs_stat_failed" if probe_failed else "host_mount_unconfirmed")
    if warnings_out is not None and "host_disk_unknown" not in warnings_out:
        warnings_out.append("host_disk_unknown")
    return False


def classify_index_failure(exc: BaseException) -> str:
    if isinstance(exc, StorageBudgetError):
        return exc.reason
    if isinstance(exc, ValueError) and str(exc) in {"unsafe_staging", "unsafe_quarantine", "index_unreadable"}:
        return str(exc)
    if isinstance(exc, sqlite3.Error):
        err_code = getattr(exc, "sqlite_errorcode", None)
        if err_code is not None and (err_code & 0xFF) == getattr(sqlite3, "SQLITE_FULL", 13):
            return "insufficient_disk_space"
        msg = str(exc).lower()
        if "database or disk is full" in msg or "disk full" in msg:
            return "insufficient_disk_space"
        if _classify_sqlite_error(exc) == "index_busy":
            return "index_busy"
        return "index_update_failed"
    if isinstance(exc, OSError):
        if exc.errno == errno.ENOSPC or getattr(exc, "winerror", None) in (39, 112):
            return "insufficient_disk_space"
        if str(exc) == "offline":
            return "offline"
    return "index_update_failed"


@contextlib.contextmanager
def open_external_sqlite(
    db_path: Path,
    *,
    max_bytes: int | None = None,
    workspace_dir: Path | None = None,
    state: Path | None = None,
    cfg: dict | None = None,
    side: str | None = None,
    scheduled: bool = False,
    in_memory_if_clean: bool = False,
    allow_oversize_readonly: bool = False,
    meta_out: dict | None = None,
    warnings_out: list[str] | None = None,
) -> Iterator[sqlite3.Connection]:
    """经 L0 只读快照原语（或超阈值零写入只读 URI）打开外部客户端 SQLite 会话源，拒绝活动回滚日志。"""
    eff_max = SQL_MAX_SNAPSHOT if max_bytes is None else max_bytes
    target = safe_path(db_path)
    journal = safe_path(target.with_name(target.name + "-journal"))
    fs_journal = core.win_fs_path(journal)
    core._check_sqlite_journal(journal, allow_zero_nlink=False)
    src_stat = regular(target)
    total_src = src_stat.st_size
    wal_cand = target.with_name(target.name + "-wal")
    shm_cand = target.with_name(target.name + "-shm")
    wal_bytes = 0
    has_shm = False
    for extra_cand, is_wal in ((wal_cand, True), (shm_cand, False)):
        if os.path.lexists(core.win_fs_path(extra_cand)):
            sz = regular(extra_cand).st_size
            total_src += sz
            if is_wal:
                wal_bytes = sz
            else:
                has_shm = True
    if total_src > eff_max:
        if not allow_oversize_readonly:
            raise ValueError(f"SQLite 文件超出体积上限 ({eff_max} 字节): {db_path}")
        if meta_out is not None:
            meta_out["oversize"] = True
        if wal_bytes > 0 and not has_shm:
            raise ValueError("sqlite_busy")
        if in_memory_if_clean and wal_bytes > 0:
            raise ValueError("sqlite_preview_requires_snapshot")
        rflags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        rfd = os.open(core.win_fs_path(target), rflags)
        try:
            if not os.path.samestat(src_stat, os.fstat(rfd)):
                raise ValueError("sqlite_source_changed")
            hdr = os.read(rfd, 20)
        finally:
            os.close(rfd)
        is_wal_hdr = len(hdr) >= 20 and 2 in hdr[18:20]
        use_immutable = (is_wal_hdr and not has_shm) or wal_bytes == 0
        uri = target.as_uri() + ("?mode=ro&immutable=1" if use_immutable else "?mode=ro")
        ro_conn: sqlite3.Connection | None = None
        try:
            ro_conn = sqlite3.connect(uri, uri=True, timeout=1.0)
            ro_conn.execute("PRAGMA busy_timeout=1000")
            ro_conn.execute("PRAGMA trusted_schema=OFF")
            ro_conn.execute("PRAGMA query_only=ON")
            ro_conn.execute("PRAGMA temp_store=MEMORY")
            ro_conn.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_DOCUMENT)
            ro_conn.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchall()
            core._check_sqlite_journal(journal, allow_zero_nlink=False)
            yield ro_conn
            core._check_sqlite_journal(journal, allow_zero_nlink=False)
        finally:
            if ro_conn is not None:
                with contextlib.suppress(sqlite3.Error, OSError):
                    ro_conn.close()
        return
    if meta_out is not None:
        meta_out["oversize"] = False
    if in_memory_if_clean:
        # 预演不创建临时目录。SQLite 的内存反序列化不能合并 WAL，不能忽略未回写的提交。
        if wal_bytes or not hasattr(sqlite3.Connection, "deserialize"):
            raise ValueError("sqlite_preview_requires_snapshot")
        wal_before = core._sqlite_stat_sig(wal_cand, optional=True)
        if wal_before and wal_before[2]:
            raise ValueError("sqlite_preview_requires_snapshot")
        raw_db = core.read_bounded_bytes(target, min(src_stat.st_size, eff_max))
        if (core._sqlite_stat_sig(wal_cand, optional=True) != wal_before
                or core._sqlite_stat_sig(target, optional=False) != (src_stat.st_ino, src_stat.st_mtime_ns, src_stat.st_size)
                or os.path.lexists(fs_journal)):
            raise ValueError("sqlite_source_changed")
        if 2 in raw_db[18:20]:
            raise ValueError("sqlite_preview_requires_snapshot")
        with contextlib.closing(sqlite3.connect(":memory:")) as mem_conn:
            mem_conn.deserialize(raw_db)
            del raw_db
            mem_conn.execute("PRAGMA trusted_schema=OFF")
            mem_conn.execute("PRAGMA query_only=ON")
            mem_conn.execute("PRAGMA temp_store=MEMORY")
            mem_conn.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_DOCUMENT)
            if mem_conn.execute("PRAGMA quick_check(1)").fetchone() != ("ok",):
                raise ValueError("sqlite_integrity")
            yield mem_conn
        return
    if state is not None:
        check_storage_budget(
            state,
            cfg,
            side=side,
            required_bytes=total_src,
            is_rebuild=False,
            scheduled=scheduled,
            warnings_out=warnings_out,
        )
    # 复制期间源文件变化的重试由 L0 统一处理，避免两层重试反复复制整个数据库。
    with core.readonly_sqlite_snapshot(target, max_bytes=total_src, workspace_dir=workspace_dir) as conn:
        core._check_sqlite_journal(journal, allow_zero_nlink=False)
        conn.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, MAX_DOCUMENT)
        if conn.execute("PRAGMA quick_check(1)").fetchone() != ("ok",):
            raise ValueError("sqlite_integrity")
        yield conn


def _ensure_doc_meta_schema(con: sqlite3.Connection) -> None:
    con.execute("""CREATE TABLE IF NOT EXISTS doc_meta (
        path TEXT PRIMARY KEY, logical_key TEXT, first_ts TEXT, last_ts TEXT,
        user_turns INTEGER, is_subagent_no_user INTEGER, turn_stamps TEXT,
        cwd_prefixes TEXT DEFAULT '[]', parent_key TEXT)""")
    cols = {r[1] for r in con.execute('PRAGMA table_info("doc_meta")')}
    if "cwd_prefixes" not in cols:
        con.execute("ALTER TABLE doc_meta ADD COLUMN cwd_prefixes TEXT DEFAULT '[]'")
    if "parent_key" not in cols:
        con.execute("ALTER TABLE doc_meta ADD COLUMN parent_key TEXT")


def _new_database(con):
    con.execute("""CREATE TABLE IF NOT EXISTS docs (
        path TEXT PRIMARY KEY, project TEXT, device TEXT, client TEXT, stamp TEXT,
        revision INTEGER, signature TEXT, owner TEXT, body TEXT)""")
    _ensure_doc_meta_schema(con)
    con.execute(f"PRAGMA user_version={_INDEX_SCHEMA}")
    try:
        con.execute("CREATE VIRTUAL TABLE IF NOT EXISTS words USING fts5(body, tokenize='trigram')")
    except sqlite3.OperationalError as exc:
        msg = str(exc).lower()
        if not ("no such module" in msg and "fts5" in msg):
            raise


def _make_sqlite_busy_error() -> sqlite3.OperationalError:
    err = sqlite3.OperationalError("database is locked")
    err.sqlite_errorcode = getattr(sqlite3, "SQLITE_BUSY", 5)
    return err


def _try_lock_fd_once(fd: int, *, exclusive: bool) -> bool:
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        import msvcrt

        class _OVERLAPPED(ctypes.Structure):
            _fields_ = [
                ("Internal", ctypes.c_void_p),
                ("InternalHigh", ctypes.c_void_p),
                ("Offset", wintypes.DWORD),
                ("OffsetHigh", wintypes.DWORD),
                ("hEvent", wintypes.HANDLE),
            ]

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.LockFileEx.argtypes = [
            wintypes.HANDLE,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.DWORD,
            ctypes.POINTER(_OVERLAPPED),
        ]
        k32.LockFileEx.restype = wintypes.BOOL
        handle = wintypes.HANDLE(msvcrt.get_osfhandle(fd))
        ov = _OVERLAPPED(0, 0, 0, _WIN_GUARD_OFFSET_HIGH, None)
        flags = 0x00000001 | (0x00000002 if exclusive else 0)
        if k32.LockFileEx(handle, flags, 0, 1, 0, ctypes.byref(ov)):
            return True
        last_err = ctypes.get_last_error()
        if last_err in (33, 5, 32):
            return False
        raise OSError(errno.EACCES, f"LockFileEx failed: winerror={last_err}")
    import fcntl

    try:
        fcntl.flock(fd, (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH) | fcntl.LOCK_NB)
        return True
    except OSError as exc:
        if exc.errno in (errno.EACCES, errno.EAGAIN):
            return False
        raise


def _unlock_fd(fd: int) -> None:
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        import msvcrt

        class _OVERLAPPED(ctypes.Structure):
            _fields_ = [
                ("Internal", ctypes.c_void_p),
                ("InternalHigh", ctypes.c_void_p),
                ("Offset", wintypes.DWORD),
                ("OffsetHigh", wintypes.DWORD),
                ("hEvent", wintypes.HANDLE),
            ]

        with contextlib.suppress(OSError, ValueError):
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.UnlockFileEx.argtypes = [
                wintypes.HANDLE,
                wintypes.DWORD,
                wintypes.DWORD,
                wintypes.DWORD,
                ctypes.POINTER(_OVERLAPPED),
            ]
            k32.UnlockFileEx.restype = wintypes.BOOL
            handle = wintypes.HANDLE(msvcrt.get_osfhandle(fd))
            ov = _OVERLAPPED(0, 0, 0, _WIN_GUARD_OFFSET_HIGH, None)
            k32.UnlockFileEx(handle, 0, 1, 0, ctypes.byref(ov))
    else:
        import fcntl

        with contextlib.suppress(OSError):
            fcntl.flock(fd, fcntl.LOCK_UN)


def _acquire_fd_lock(fd: int, *, exclusive: bool, timeout_ms: int) -> None:
    deadline = time.monotonic() + max(0.0, timeout_ms / 1000.0)
    while True:
        if _try_lock_fd_once(fd, exclusive=exclusive):
            return
        if time.monotonic() >= deadline:
            raise _make_sqlite_busy_error()
        time.sleep(0.01)


def _unlock_and_close_fd(fd: int) -> None:
    try:
        _unlock_fd(fd)
    finally:
        with contextlib.suppress(OSError):
            os.close(fd)


def _lock_index(index: Path, *, exclusive: bool, timeout_ms: int) -> int:
    """Windows 锁定索引高偏移区间。POSIX 锁定状态目录，避免 DrvFS 整文件锁与 SQLite 冲突。"""
    target = safe_path(index)
    st = regular(target)
    if os.name == "nt":
        guard = core.win_fs_path(target)
        flags = (os.O_RDWR if exclusive else os.O_RDONLY) | os.O_BINARY
    else:
        guard = target.parent
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(guard, flags)
    try:
        _acquire_fd_lock(fd, exclusive=exclusive, timeout_ms=timeout_ms)
        if not os.path.samestat(guard.lstat(), os.fstat(fd)) or not os.path.samestat(st, regular(target)):
            raise sqlite3.DatabaseError("index_changed_during_lock")
        return fd
    except BaseException:
        os.close(fd)
        raise


@contextlib.contextmanager
def _exclusive_index_lock(index: Path, *, timeout_ms: int = WRITER_LOCK_TIMEOUT_MS) -> Iterator[None]:
    fd = _lock_index(index, exclusive=True, timeout_ms=timeout_ms)
    try:
        yield
    finally:
        _unlock_and_close_fd(fd)


class _GuardedReadonlyConnection(sqlite3.Connection):
    """绑定正式索引共享读锁全生命周期的只读 SQLite 连接，关闭连接后方释放操作系统共享锁。"""

    _guard_fd: int | None = None

    def _release_guard(self) -> None:
        fd = self._guard_fd
        if fd is not None:
            self._guard_fd = None
            _unlock_and_close_fd(fd)

    def close(self) -> None:
        super().close()
        self._release_guard()

    def __del__(self) -> None:
        with contextlib.suppress(BaseException):
            self._release_guard()


def _open_index_writer(index: Path) -> sqlite3.Connection:
    """在已持有排他协调锁前提下打开 DELETE 回滚日志模式的正式索引写连接。"""
    target = safe_path(index)
    fs_index = core.win_fs_path(target)
    before = regular(target)
    for ext in ("-wal", "-shm"):
        if os.path.lexists(fs_index.with_name(fs_index.name + ext)):
            raise sqlite3.DatabaseError("wal_sidecar_rejected")
    rflags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    fd = os.open(fs_index, rflags)
    try:
        if not os.path.samestat(before, os.fstat(fd)):
            raise sqlite3.DatabaseError("index_changed_before_writer_open")
        hdr = os.read(fd, 100)
    finally:
        os.close(fd)
    if len(hdr) < 100 or hdr[:16] != b"SQLite format 3\x00":
        raise sqlite3.DatabaseError("invalid_sqlite_header")
    if hdr[18] == 2 or hdr[19] == 2:
        raise sqlite3.DatabaseError("wal_mode_index_rejected")
    con = sqlite3.connect(target.as_uri() + "?mode=rw", uri=True, isolation_level=None, timeout=WRITER_LOCK_TIMEOUT_MS / 1000.0)
    try:
        con.execute("PRAGMA trusted_schema=OFF")
        con.execute("PRAGMA synchronous=FULL")
        con.execute("PRAGMA temp_store=MEMORY")
        mode_row = con.execute("PRAGMA journal_mode=DELETE").fetchone()
        if not mode_row or str(mode_row[0]).lower() != "delete":
            raise sqlite3.DatabaseError("unexpected_journal_mode")
    except BaseException:
        con.close()
        raise
    return con


def _state_owner_digest(state: Path) -> str:
    return digest("history-state", os.path.normcase(str(safe_path(state))))


class _VerifiedSlot(NamedTuple):
    directory: os.stat_result
    members: dict[str, os.stat_result]


def _validate_managed_slot_dir(
    state: Path,
    slot_name: str,
    allowed_members: frozenset[str],
    purpose: str,
    error_code: str,
    *,
    expected_library: str = "",
) -> tuple[Path, _VerifiedSlot | None]:
    """核验受管目录的归属，记录目录和成员的文件身份，拒绝链接及未登记成员。"""
    safe_state = safe_path(state)
    slot = core.strip_win_extended_drive(safe_state / slot_name)
    fs_slot = core.win_fs_path(slot)
    if not os.path.lexists(fs_slot):
        return slot, None
    st = fs_slot.lstat()
    if stat.S_ISLNK(st.st_mode) or not stat.S_ISDIR(st.st_mode) or core.is_reparse_or_link(slot):
        raise ValueError(error_code)
    if os.name != "nt" and hasattr(os, "getuid") and st.st_uid != os.getuid():
        raise ValueError(error_code)
    members = list(fs_slot.iterdir())
    names = {m.name for m in members}
    if not members:
        # 首次写入归属标记前中断。仅允许复用已核实、仍为空的保留目录。
        if not os.path.samestat(st, fs_slot.lstat()):
            raise ValueError(error_code)
        return slot, _VerifiedSlot(st, {})
    if "owner.json" not in names or not names.issubset(allowed_members):
        raise ValueError(error_code)
    identities = {}
    for member in members:
        clean_m = core.strip_win_extended_drive(member)
        if core.is_reparse_or_link(clean_m):
            raise ValueError(error_code)
        try:
            identities[member.name] = regular(clean_m)
        except (OSError, ValueError):
            raise ValueError(error_code) from None
    try:
        owner_meta = read_json(slot / "owner.json", max_bytes=16384)
    except (OSError, ValueError, TypeError):
        raise ValueError(error_code) from None
    rec_lib = str(owner_meta.get("library") or "")
    if (
        owner_meta.get("schema") != 1
        or owner_meta.get("purpose") != purpose
        or owner_meta.get("state_id") != _state_owner_digest(safe_state)
        or rec_lib != expected_library
    ):
        raise ValueError(error_code)
    return slot, _VerifiedSlot(st, identities)


def _require_slot_member(slot: Path, verified: _VerifiedSlot, name: str, error_code: str) -> None:
    """再次核对目录和指定成员，原先不存在的文件也不能被同名文件替换。"""
    try:
        if not os.path.samestat(verified.directory, core.win_fs_path(slot).lstat()) or core.is_reparse_or_link(slot):
            raise ValueError(error_code)
        member = slot / name
        expected = verified.members.get(name)
        if expected is None:
            if os.path.lexists(core.win_fs_path(member)):
                raise ValueError(error_code)
        elif core.is_reparse_or_link(member) or not os.path.samestat(expected, regular(member)):
            raise ValueError(error_code)
    except (OSError, ValueError):
        raise ValueError(error_code) from None


def _publish_new_index(src: Path, dst: Path) -> None:
    """发布时若正式库已出现则失败，不能覆盖并发创建的文件。"""
    core._ensure_safe_parent(dst, dir_mode=0o700)
    if os.name == "nt":
        os.rename(core.win_fs_path(src), core.win_fs_path(dst))
    else:
        os.link(src, dst, follow_symlinks=False)
        src.unlink()


def _replace_with_bounded_retry(src: Path, dst: Path, *, verify=None) -> None:
    core._ensure_safe_parent(dst, dir_mode=0o700)
    fs_src = core.win_fs_path(src)
    fs_dst = core.win_fs_path(dst)
    delays = (0.02, 0.05, 0.12, 0.0)
    for idx_d, delay in enumerate(delays):
        if verify is not None:
            verify()
        try:
            os.replace(fs_src, fs_dst)
            return
        except PermissionError as exc:
            if (
                os.name == "nt"
                and getattr(exc, "winerror", None) in (5, 32)
                and idx_d + 1 < len(delays)
            ):
                time.sleep(delay)
                continue
            raise


def _has_index_sidecar(index: Path) -> bool:
    fs = core.win_fs_path(index)
    return any(os.path.lexists(fs.with_name(fs.name + suffix)) for suffix in ("-journal", "-wal", "-shm"))


def _reject_if_wal_state(index: Path) -> None:
    """若正式索引路径存在 -wal/-shm 旁文件或自身处于 WAL 文件头模式，封闭拒绝以防遗留 WAL 污染新库。"""
    target = safe_path(index)
    fs_index = core.win_fs_path(target)
    for ext in ("-wal", "-shm"):
        if os.path.lexists(fs_index.with_name(fs_index.name + ext)):
            raise sqlite3.DatabaseError("wal_sidecar_rejected")
    if os.path.lexists(fs_index):
        before = regular(target)
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        fd = os.open(fs_index, flags)
        try:
            if not os.path.samestat(before, os.fstat(fd)):
                raise sqlite3.DatabaseError("index_changed_during_verify")
            hdr = os.read(fd, 100)
            if hdr.startswith(b"SQLite format 3\x00") and 2 in hdr[18:20]:
                raise sqlite3.DatabaseError("wal_mode_index_rejected")
        finally:
            os.close(fd)


def load_local_docs(state: Path) -> dict[str, dict]:
    target = safe_path(state / _LOCAL_DOCS_REL)
    try:
        payload = read_json(target, max_bytes=MAX_DOCUMENT)
    except FileNotFoundError:
        if os.path.lexists(core.win_fs_path(target)):
            raise
        archive = core.win_fs_path(safe_path(state / "archive"))
        try:
            has_files = next(archive.iterdir(), None) is not None
        except FileNotFoundError:
            has_files = False
        if has_files:
            raise ValueError("missing_local_docs") from None
        return {}
    except RecursionError as exc:
        raise ValueError("invalid_local_docs") from exc
    docs = payload.get("docs")
    if payload.get("schema") != 1 or not isinstance(docs, dict):
        raise ValueError("invalid_local_docs")
    for did, rec in docs.items():
        if (not did or not isinstance(rec, dict) or rec.get("path") != did
                or not isinstance(rec.get("sha256"), str) or not re.fullmatch("[0-9a-f]{64}", rec["sha256"])
                or not isinstance(rec.get("cwd_prefixes", []), list)
                or not all(isinstance(token, str) and _HEX.fullmatch(token) for token in rec.get("cwd_prefixes", []))):
            raise ValueError("invalid_local_docs")
    return docs


def _require_local_coverage(docs, wm):
    if (wm["capture_gen"] and not docs) or set(wm["dirty_doc_ids"]).difference(docs):
        raise ValueError("missing_local_archive_doc")


def save_local_docs(state: Path, docs: dict[str, dict]) -> None:
    target = safe_path(state / _LOCAL_DOCS_REL)
    core.atomic_write_json(target, {"schema": 1, "docs": docs}, reject_hardlink=True, dir_mode=0o700)


def ensure_local_index_db(state: Path) -> Path:
    """确保本机 index/history.db 存在且初始化为 DELETE 回滚日志模式的 FTS5 索引库。"""
    db_path = index_db_path(state)
    fs_db = core.win_fs_path(db_path)
    if os.path.lexists(fs_db):
        _reject_if_wal_state(db_path)
        return db_path
    docs = load_local_docs(state)
    _require_local_coverage(docs, load_watermarks(state))
    core._ensure_safe_parent(db_path, dir_mode=0o700)
    tmp_db = db_path.with_name(f".init-{secrets.token_hex(6)}.db")
    fs_tmp = core.win_fs_path(tmp_db)
    core.write_new_bytes(tmp_db, b"", dir_mode=0o700)
    created = regular(tmp_db)
    try:
        con = sqlite3.connect(tmp_db.as_uri() + "?mode=rw", uri=True)
        try:
            con.execute("PRAGMA trusted_schema=OFF")
            con.execute("PRAGMA journal_mode=DELETE")
            con.execute("PRAGMA synchronous=FULL")
            con.execute("PRAGMA temp_store=MEMORY")
            _new_database(con)
            have_fts = bool(con.execute("SELECT 1 FROM sqlite_master WHERE name='words'").fetchone())
            for did, rec in docs.items():
                _upsert_doc_into_conn(con, did, rec, _local_body(state, did, rec), have_fts=have_fts)
            con.commit()
        finally:
            con.close()
        if not os.path.samestat(created, regular(tmp_db)) or _has_index_sidecar(db_path):
            raise sqlite3.DatabaseError("index_changed_during_update")
        _publish_new_index(tmp_db, db_path)
    finally:
        if os.path.lexists(fs_tmp) and os.path.samestat(created, regular(tmp_db)):
            fs_tmp.unlink()
    return db_path


def store_local_archive_doc(
    state: Path,
    cfg: dict | None,
    doc_id: str,
    item: dict,
    body: str,
) -> tuple[dict, bool]:
    """将已脱敏可见对话归档写入本机 archive/ 与 local_docs.json，返回 (元数据记录, 是否发生新增或内容更新)。"""
    raw = body.encode("utf-8")
    if len(raw) > MAX_DOCUMENT:
        raise ValueError("document_oversize")
    sha = fingerprint(raw)
    archive_file = safe_path(state / "archive" / doc_id)
    archive_root = safe_path(state / "archive")
    if not archive_file.is_relative_to(archive_root):
        raise ValueError("outside_local_archive")
    cwd_cands = item.get("_cwd_candidates") or ()
    prefix_tokens = compute_cwd_prefix_tokens(cwd_cands)
    own_name = owner(cfg) if (isinstance(cfg, dict) and cfg.get("device") and cfg.get("side")) else "local-host"
    clean_info = {
        "path": doc_id,
        "project": str(item.get("project") or "unassigned"),
        "device": str(item.get("device") or (cfg or {}).get("device") or "local"),
        "side": str(item.get("side") or (cfg or {}).get("side") or "win"),
        "client": str(item.get("client") or "codex"),
        "stamp": str(item.get("stamp") or ""),
        "month": str(item.get("month") or "未知时间"),
        "key": str(item.get("key") or _path_session_key(doc_id) or doc_id),
        "revision": bool(item.get("revision", False)),
        "sha256": sha,
        "owner": own_name,
        "cwd_prefixes": prefix_tokens,
    }
    if item.get("kind"):
        clean_info["kind"] = item["kind"]

    docs_map = load_local_docs(state)
    prev = docs_map.get(doc_id)
    fs_arch = core.win_fs_path(archive_file)
    if prev is not None and prev["sha256"] == sha:
        if (prev.get("cwd_prefixes") == prefix_tokens and os.path.lexists(fs_arch)
                and read_bytes(archive_file) == raw):
            return clean_info, False
    elif prev is not None:
        prev_bytes = _local_body(state, doc_id, prev).encode("utf-8")
        if not raw.startswith(prev_bytes):
            if clean_info["revision"] or "kind" not in prev:
                raise ValueError("invalid_local_revision")
            rev_item = {**prev, "revision": True}
            rev_rel = make_path(rev_item)
            rev_target = safe_path(archive_root / rev_rel)
            if not rev_target.is_relative_to(archive_root):
                raise ValueError("outside_local_archive")
            if not os.path.lexists(core.win_fs_path(rev_target)):
                core.atomic_write_bytes(rev_target, prev_bytes, reject_hardlink=True, dir_mode=0o700)
            if read_bytes(rev_target) != prev_bytes:
                raise ValueError("revision_changed")
            docs_map[rev_rel] = {**rev_item, "path": rev_rel}

    core.atomic_write_bytes(archive_file, raw, reject_hardlink=True, dir_mode=0o700)
    docs_map[doc_id] = clean_info
    save_local_docs(state, docs_map)
    return clean_info, True


def _upsert_doc_into_conn(con: sqlite3.Connection, doc_id: str, rec: dict, body: str, *, have_fts: bool) -> None:
    rev_int = int(bool(rec.get("revision")))
    sig = digest(doc_id, rec.get("sha256", ""), rec.get("stamp", ""), rev_int)
    own_name = str(rec.get("owner") or "local-host")
    cwd_prefixes = rec.get("cwd_prefixes") or ()
    meta_row = _extract_doc_meta_row(
        doc_id,
        str(rec.get("project") or "unassigned"),
        str(rec.get("device") or "local"),
        str(rec.get("client") or "codex"),
        str(rec.get("stamp") or ""),
        rev_int,
        body,
        cwd_prefixes=cwd_prefixes,
    )
    old = con.execute("SELECT rowid, body FROM docs WHERE path=?", (doc_id,)).fetchone()
    if old is not None:
        old_rowid, old_body = old
        body_changed = old_body != body
        con.execute(
            "UPDATE docs SET project=?,device=?,client=?,stamp=?,revision=?,signature=?,owner=?,body=? WHERE rowid=?",
            (
                str(rec.get("project") or "unassigned"),
                str(rec.get("device") or "local"),
                str(rec.get("client") or "codex"),
                str(rec.get("stamp") or ""),
                rev_int,
                sig,
                own_name,
                body,
                old_rowid,
            ),
        )
        con.execute("INSERT OR REPLACE INTO doc_meta VALUES(?,?,?,?,?,?,?,?,?)", meta_row)
        if have_fts and body_changed:
            con.execute("DELETE FROM words WHERE rowid=?", (old_rowid,))
            con.execute("INSERT INTO words(rowid,body) VALUES(?,?)", (old_rowid, body))
    else:
        cur = con.execute(
            "INSERT INTO docs VALUES(?,?,?,?,?,?,?,?,?)",
            (
                doc_id,
                str(rec.get("project") or "unassigned"),
                str(rec.get("device") or "local"),
                str(rec.get("client") or "codex"),
                str(rec.get("stamp") or ""),
                rev_int,
                sig,
                own_name,
                body,
            ),
        )
        con.execute("INSERT OR REPLACE INTO doc_meta VALUES(?,?,?,?,?,?,?,?,?)", meta_row)
        if have_fts:
            con.execute("INSERT INTO words(rowid,body) VALUES(?,?)", (cur.lastrowid, body))


def upsert_index_single_or_batch(
    state: Path,
    records: list[tuple[str, dict, str]],
    *,
    lock_timeout_ms: int = 400,
) -> None:
    """对本机 index/history.db 执行受排他锁保护的单文档或批量 UPSERT（含 FTS5 词表同步）。"""
    if not records:
        ensure_local_index_db(state)
        return
    db_path = ensure_local_index_db(state)
    with _exclusive_index_lock(db_path, timeout_ms=lock_timeout_ms):
        con = _open_index_writer(db_path)
        try:
            con.execute("BEGIN IMMEDIATE")
            _ensure_doc_meta_schema(con)
            have_fts = bool(con.execute("SELECT 1 FROM sqlite_master WHERE name='words'").fetchone())
            for doc_id, rec, body in records:
                _upsert_doc_into_conn(con, doc_id, rec, body, have_fts=have_fts)
            con.execute("COMMIT")
        except BaseException:
            if con.in_transaction:
                with contextlib.suppress(sqlite3.Error):
                    con.execute("ROLLBACK")
            raise
        finally:
            con.close()


def _local_body(state: Path, did: str, rec: dict) -> str:
    root = safe_path(state / "archive")
    path = safe_path(root / did)
    if not path.is_relative_to(root):
        raise ValueError("outside_local_archive")
    raw = read_bytes(path)
    if fingerprint(raw) != rec["sha256"]:
        raise ValueError("local_archive_mismatch")
    return raw.decode("utf-8")


def _load_records_for_doc_ids(state: Path, doc_ids: list[str]) -> list[tuple[str, dict, str]]:
    docs = load_local_docs(state)
    if set(doc_ids).difference(docs):
        raise ValueError("missing_local_archive_doc")
    return [(did, docs[did], _local_body(state, did, docs[did])) for did in doc_ids]


def record_capture_and_upsert(
    state: Path,
    cfg: dict | None,
    doc_id: str,
    item: dict,
    body: str,
    *,
    force_capture_advance: bool = False,
    lock_timeout_ms: int = 400,
) -> dict:
    """采集文档写入本机 archive/ 后立即对 index/history.db 执行单文档 UPSERT；遇 SQLITE_BUSY 如实标记 dirty_doc_ids。"""
    _, changed = store_local_archive_doc(state, cfg, doc_id, item, body)
    wm = load_watermarks(state)
    if changed or force_capture_advance:
        new_capture_gen = wm["capture_gen"] + 1
        target_ids = list(dict.fromkeys([*wm["dirty_doc_ids"], doc_id]))
    else:
        new_capture_gen = wm["capture_gen"]
        target_ids = list(dict.fromkeys(wm["dirty_doc_ids"]))

    try:
        if not target_ids and wm["index_gen"] < new_capture_gen:
            target_ids = list(load_local_docs(state))
            if not target_ids:
                raise ValueError("missing_local_archive_doc")
        batch = _load_records_for_doc_ids(state, target_ids) if target_ids else []
        upsert_index_single_or_batch(state, batch, lock_timeout_ms=lock_timeout_ms)
        saved_wm = save_watermarks(state, new_capture_gen, new_capture_gen, [])
        return {
            "capture_gen": saved_wm["capture_gen"],
            "index_gen": saved_wm["index_gen"],
            "dirty_doc_ids": list(saved_wm["dirty_doc_ids"]),
            "local_capture_ok": True,
            "local_index_ok": is_local_index_ok(saved_wm),
            "changed": changed,
        }
    except (sqlite3.Error, OSError, ValueError) as exc:
        err_reason = classify_index_failure(exc)
        saved_wm = save_watermarks(state, new_capture_gen, wm["index_gen"], target_ids)
        return {
            "capture_gen": saved_wm["capture_gen"],
            "index_gen": saved_wm["index_gen"],
            "dirty_doc_ids": list(saved_wm["dirty_doc_ids"]),
            "local_capture_ok": True,
            "local_index_ok": False,
            "changed": changed,
            "index_error": err_reason,
        }


def drain_dirty_index_docs(
    state: Path,
    cfg: dict | None = None,
    *,
    lock_timeout_ms: int = WRITER_LOCK_TIMEOUT_MS,
) -> dict:
    """重放排空 state/watermarks.json 中的 dirty_doc_ids 并将 index_gen 追平 capture_gen。"""
    wm = load_watermarks(state)
    dirty = list(wm["dirty_doc_ids"])
    try:
        if not dirty and wm["index_gen"] < wm["capture_gen"]:
            dirty = list(load_local_docs(state))
            if not dirty:
                raise ValueError("missing_local_archive_doc")
        batch = _load_records_for_doc_ids(state, dirty) if dirty else []
        upsert_index_single_or_batch(state, batch, lock_timeout_ms=lock_timeout_ms)
        saved_wm = save_watermarks(state, wm["capture_gen"], wm["capture_gen"], [])
        return {
            "capture_gen": saved_wm["capture_gen"],
            "index_gen": saved_wm["index_gen"],
            "dirty_doc_ids": [],
            "local_capture_ok": True,
            "local_index_ok": is_local_index_ok(saved_wm),
        }
    except (sqlite3.Error, OSError, ValueError) as exc:
        return {
            "capture_gen": wm["capture_gen"],
            "index_gen": wm["index_gen"],
            "dirty_doc_ids": dirty,
            "local_capture_ok": True,
            "local_index_ok": False,
            "index_error": classify_index_failure(exc),
        }


SINCE_TOTAL_EXCERPT_BUDGET = 24000


_CHAT_CLIENTS = ("codex", "claude", "antigravity", "dsh", "opencode")


_CLIENT_ALIASES = {"oc": "opencode"}


_H1_SESSION_KEY_RE = re.compile(r"^#[ \t]+\S+[ \t]+(?:子代理)?会话[ \t]+([A-Za-z0-9_-]+)[ \t]*$")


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
    """先施加共享读锁并验证独立非 WAL 快照，再以不可变只读 URI 打开本机检索库，严格零写入、零旁文件创建。"""
    target = safe_path(index)
    eff_timeout = min(max(0, int(busy_timeout_ms)), max(0, int(READONLY_LOCK_TIMEOUT_MS)))
    rfd = _lock_index(target, exclusive=False, timeout_ms=eff_timeout)
    db: sqlite3.Connection | None = None
    try:
        before = _verify_clean_readonly_sqlite(target)
        db = sqlite3.connect(
            target.as_uri() + "?mode=ro&immutable=1",
            uri=True,
            timeout=max(0.05, eff_timeout / 1000.0),
            factory=_GuardedReadonlyConnection,
        )
        after = _verify_clean_readonly_sqlite(target)
        if not os.path.samestat(before, after) or (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
            raise sqlite3.DatabaseError("index_changed_during_open")
        db.execute(f"PRAGMA busy_timeout={int(eff_timeout)}")
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        db.execute("PRAGMA temp_store=MEMORY")
        if isinstance(db, _GuardedReadonlyConnection):
            db._guard_fd = rfd
        else:
            weakref.finalize(db, _unlock_and_close_fd, rfd)
        return db
    except BaseException:
        if db is not None:
            with contextlib.suppress(BaseException):
                db.close()
        _unlock_and_close_fd(rfd)
        raise


def _classify_sqlite_error(exc: BaseException) -> str:
    err_code = getattr(exc, "sqlite_errorcode", None)
    busy_codes = {getattr(sqlite3, "SQLITE_BUSY", 5), getattr(sqlite3, "SQLITE_LOCKED", 6)}
    if err_code is not None:
        return "index_busy" if (err_code & 0xFF) in busy_codes else "index_unreadable"
    msg = str(exc).lower()
    if "database is locked" in msg or "database table is locked" in msg:
        return "index_busy"
    return "index_unreadable"


def _path_session_key(rel_path: str) -> str:
    stem = rel_path.rsplit("/", 1)[-1].removesuffix(".md")
    stem = re.sub(r"^\d{4}-\d{2}-\d{2}-", "", stem)
    if stem.startswith("sql-") and len(stem) > 4:
        stem = stem[4:]
    return stem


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


def _parent_key(body: str) -> str:
    """仅识别归档器写入的卷首父链，正文中的引用不构成父链证据。"""
    match = re.match(
        r"^# \S+ 子代理会话 [0-9a-f]{24}\r?\n\r?\n项目 [^\r\n]*\r?\n父会话 `([0-9a-f]{24})`\r?\n",
        body,
    )
    return match[1] if match else ""


def _extract_doc_meta_row(
    rel_path: str,
    proj_id: str,
    device: str,
    client: str,
    stamp: str,
    revision: int,
    body: str,
    cwd_prefixes: list[str] | tuple[str, ...] = (),
) -> tuple[str, str, str, str, int, int, str, str, str]:
    """在索引建库期提取轻量元数据行（含规范化工作目录前缀摘要），供 since 第一遍零正文扫描直接聚合。"""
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
    clean_prefixes = [p for p in dict.fromkeys(cwd_prefixes) if isinstance(p, str) and _HEX.fullmatch(p)]
    return (
        rel_path,
        json.dumps(list(lkey), ensure_ascii=False, separators=(",", ":")),
        first_ts,
        last_ts,
        user_turn_count,
        is_subagent_no_user,
        json.dumps(turn_stamps, ensure_ascii=False, separators=(",", ":")),
        json.dumps(clean_prefixes, ensure_ascii=False, separators=(",", ":")),
        _parent_key(body),
    )
