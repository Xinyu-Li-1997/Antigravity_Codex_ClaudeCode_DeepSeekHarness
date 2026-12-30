# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""五客户端、CC Switch（纯只读）与 Zotero MCP 可执行程序安全探测（防 Windows CWD 二进制劫持）。"""

from __future__ import annotations

import inspect
import ntpath
import os
import re
import shutil
import sys
import threading
from pathlib import Path, PureWindowsPath
from typing import Any

sys.dont_write_bytecode = True

from runtime.l0_core import core
from runtime.l2_interop import catalog

_ZOTERO_SERVER_KEYS = frozenset({"zotero", "zotero-mcp", "zotero_mcp"})
_CCSWITCH_DB_MAX_BYTES = 512 * 1024 * 1024
_DEFAULT_WIN_PATHEXT = (".com", ".exe", ".bat", ".cmd", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh", ".msc")
_WIN_EXT_NS_PREFIX = (
    r"^(?:[\\/]{2}[?.][\\/]+(?:(?i:Global)[\\/]+|(?i:GLOBALROOT)[\\/]+(?:(?i:GLOBAL)\?\?|\?\?|(?i:DosDevices))[\\/]+)*"
    r"|[\\/]+(?:(?i:GLOBAL)\?\?|\?\?|(?i:DosDevices))[\\/]+(?:(?i:Global)[\\/]+|(?i:GLOBALROOT)[\\/]+(?:(?i:GLOBAL)\?\?|\?\?|(?i:DosDevices))[\\/]+)*)"
)
_WIN_EXT_UNC_RE = re.compile(_WIN_EXT_NS_PREFIX + r"[Uu][Nn][Cc][\\/]+(.*)$")
_WIN_EXT_DRV_RE = re.compile(_WIN_EXT_NS_PREFIX + r"([A-Za-z]:.*)$")


def _strip_win_ext_str(raw: str) -> str:
    m_unc = _WIN_EXT_UNC_RE.match(raw)
    if m_unc:
        return "\\\\" + m_unc.group(1)
    m_drv = _WIN_EXT_DRV_RE.match(raw)
    if m_drv:
        return m_drv.group(1)
    return raw


def _is_win_drive_or_unc_str(raw: str) -> bool:
    s = _strip_win_ext_str(raw)
    pw = PureWindowsPath(s)
    return bool(pw.drive and pw.root)


def _is_strict_abs_path_str(
    raw: str,
    *,
    is_windows: bool,
    base_cwd: str | Path | None = None,
) -> bool:
    raw_clean = raw.strip().strip('"').strip()
    s = _strip_win_ext_str(raw_clean) if is_windows else raw_clean
    if not s:
        return False
    if is_windows:
        pw = PureWindowsPath(s)
        if pw.drive and pw.root:
            return True
        base_s = _strip_win_ext_str(str(base_cwd).strip().strip('"').strip()) if base_cwd is not None else ""
        if (
            os.name != "nt"
            and s.startswith("/")
            and not s.startswith("//")
            and base_s.startswith("/")
            and not base_s.startswith("//")
            and not _is_win_drive_or_unc_str(base_s)
        ):
            return True
        return False
    return s.startswith("/")


def _norm_win_str(s: str) -> str:
    return (_strip_win_ext_str(s).replace("\\", "/").rstrip("/") or "/").casefold()


def _norm_dir_keys(
    path_obj: str | Path,
    *,
    is_windows: bool,
    base_cwd: str | Path | None = None,
) -> set[str]:
    """计算目录的词法绝对路径与物理真实路径键集合，用于精确比对并拦截 CWD 及其重解析别名。"""
    raw = _strip_win_ext_str(str(path_obj)) if is_windows else str(path_obj)
    if is_windows and os.name != "nt":
        if _is_win_drive_or_unc_str(raw):
            return {_norm_win_str(ntpath.normpath(_strip_win_ext_str(raw)))}
        if base_cwd is not None and _is_win_drive_or_unc_str(str(base_cwd)):
            base_raw = _strip_win_ext_str(str(base_cwd))
            joined = str(PureWindowsPath(base_raw) / PureWindowsPath(raw))
            return {_norm_win_str(ntpath.normpath(_strip_win_ext_str(joined)))}
        raw_posix = raw.replace("\\", "/")
        if base_cwd is not None and not os.path.isabs(raw_posix):
            clean = Path(str(base_cwd).replace("\\", "/")).expanduser() / raw_posix
        else:
            clean = Path(raw_posix).expanduser()
        keys = {_norm_win_str(_strip_win_ext_str(os.path.abspath(str(clean))))}
        try:
            keys.add(_norm_win_str(_strip_win_ext_str(str(clean.resolve()))))
        except OSError:
            pass
        return keys

    norm = (lambda s: _norm_win_str(_strip_win_ext_str(s))) if is_windows else (lambda s: s.rstrip("/") or "/")
    clean = Path(_strip_win_ext_str(str(Path(raw).expanduser()))) if is_windows else Path(raw).expanduser()
    if base_cwd is not None and not clean.is_absolute():
        base_clean = Path(_strip_win_ext_str(str(base_cwd)) if is_windows else str(base_cwd)).expanduser()
        if is_windows:
            base_clean = Path(_strip_win_ext_str(str(base_clean)))
        clean = base_clean / clean
    abs_str = os.path.abspath(str(clean))
    keys = {norm(_strip_win_ext_str(abs_str) if is_windows else abs_str)}
    try:
        resolved = (core.win_fs_path(clean) if is_windows else clean).resolve()
        res_str = str(resolved)
        keys.add(norm(_strip_win_ext_str(res_str) if is_windows else res_str))
    except OSError:
        pass
    return keys


def _is_relative_curdir_token(raw_entry: str) -> bool:
    cleaned = raw_entry.strip().strip('"').strip()
    if not cleaned:
        return True
    norm = cleaned.replace("\\", "/").rstrip("/")
    return norm == "."


def _keys_in_or_under_cwd(target_keys: set[str], cwd_keys: set[str]) -> bool:
    """判断目标规范化路径键集合是否等于 CWD 或位于 CWD 子目录树内部。"""
    for t in target_keys:
        for c in cwd_keys:
            if t == c or (c == "/" and t.startswith("/") and not t.startswith("//")) or (c != "/" and t.startswith(f"{c}/")):
                return True
    return False


def sanitize_windows_search_dirs(
    raw_path: str | None = None,
    *,
    cwd: Path | None = None,
    is_windows: bool | None = None,
) -> list[str]:
    """显式剥离 PATH 中的空项、'.'、一切非绝对路径（如 '.\\bin'、'bin'、'C:bin'）以及等于 CWD 或位于 CWD 子目录树内的项。"""
    win = (os.name == "nt") if is_windows is None else bool(is_windows)
    source = os.environ.get("PATH", "") if raw_path is None else raw_path
    cleaned_src = _strip_win_ext_str(source.strip().strip('"').strip())
    if win and (";" in source or re.match(r"^(?:[A-Za-z]:|[\\/]{2})", cleaned_src)):
        sep = ";"
    else:
        sep = os.pathsep
    eff_cwd = cwd if cwd is not None else Path.cwd()
    cwd_keys = _norm_dir_keys(eff_cwd, is_windows=win)
    out: list[str] = []
    seen: set[str] = set()
    for item in source.split(sep):
        cleaned = item.strip().strip('"').strip()
        if _is_relative_curdir_token(cleaned) or not _is_strict_abs_path_str(
            cleaned, is_windows=win, base_cwd=eff_cwd
        ):
            continue
        dir_keys = _norm_dir_keys(cleaned, is_windows=win, base_cwd=eff_cwd)
        if _keys_in_or_under_cwd(dir_keys, cwd_keys):
            continue
        dedup_key = next(iter(sorted(dir_keys)))
        if dedup_key in seen:
            continue
        seen.add(dedup_key)
        norm_entry = _strip_win_ext_str(cleaned) if win else cleaned
        if win and os.name != "nt" and _is_win_drive_or_unc_str(norm_entry):
            out.append(norm_entry)
        else:
            exp_entry = str(Path(norm_entry).expanduser())
            out.append(_strip_win_ext_str(exp_entry) if win else exp_entry)
    return out


scrubbed_path_entries = sanitize_windows_search_dirs


def filtered_search_path(
    raw_path: str | None = None,
    *,
    cwd: Path | None = None,
    is_windows: bool | None = None,
) -> str:
    """返回剥离空项、相对路径及 CWD 子目录树后的安全搜索路径字符串，供直接传给 shutil.which(..., path=...)。"""
    win = (os.name == "nt") if is_windows is None else bool(is_windows)
    dirs = sanitize_windows_search_dirs(raw_path, cwd=cwd, is_windows=win)
    if not win:
        dirs = [d for d in dirs if not catalog._is_wsl_mnt_path(d)]
    return (";" if win else os.pathsep).join(dirs)


def is_resolved_in_cwd(
    candidate: str | Path,
    *,
    cwd: Path | None = None,
    is_windows: bool | None = None,
) -> bool:
    """判断候选可执行文件是否为相对路径，或其自身及父目录（含解析后的真实路径）是否等于 CWD 或位于 CWD 子目录树内。"""
    win = (os.name == "nt") if is_windows is None else bool(is_windows)
    eff_cwd: str | Path = cwd if cwd is not None else Path.cwd()
    raw_cand = str(candidate).strip().strip('"').strip()
    if win:
        raw_cand = _strip_win_ext_str(raw_cand)
    if not _is_strict_abs_path_str(raw_cand, is_windows=win, base_cwd=eff_cwd):
        return True
    cwd_keys = _norm_dir_keys(eff_cwd, is_windows=win)

    if win and os.name != "nt":
        if _is_win_drive_or_unc_str(raw_cand):
            norm_cand = ntpath.normpath(raw_cand)
            parent_win = PureWindowsPath(norm_cand).parent
            check_keys = {
                _norm_win_str(norm_cand),
                _norm_win_str(ntpath.normpath(str(parent_win))),
            }
            return _keys_in_or_under_cwd(check_keys, cwd_keys)
        cand_posix = Path(raw_cand.replace("\\", "/")).expanduser()
        check_keys = _norm_dir_keys(cand_posix, is_windows=True) | _norm_dir_keys(cand_posix.parent, is_windows=True)
        try:
            resolved_file = cand_posix.resolve()
            check_keys.update(_norm_dir_keys(resolved_file, is_windows=True))
            check_keys.update(_norm_dir_keys(resolved_file.parent, is_windows=True))
        except OSError:
            pass
        return _keys_in_or_under_cwd(check_keys, cwd_keys)

    cand_path = Path(_strip_win_ext_str(str(Path(raw_cand).expanduser()))) if win else Path(raw_cand).expanduser()
    check_keys = _norm_dir_keys(cand_path, is_windows=win) | _norm_dir_keys(cand_path.parent, is_windows=win)
    try:
        resolved_file = (core.win_fs_path(cand_path) if win else cand_path).resolve()
        check_keys.update(_norm_dir_keys(resolved_file, is_windows=win))
        check_keys.update(_norm_dir_keys(resolved_file.parent, is_windows=win))
    except OSError:
        pass
    return _keys_in_or_under_cwd(check_keys, cwd_keys)


def safe_which(
    cmd: str,
    *,
    path: str | None = None,
    pathext: str | None = None,
    cwd: Path | None = None,
    is_windows: bool | None = None,
) -> str | None:
    """安全查找可执行文件：在 Windows 下彻底阻断 CWD 隐式前置与污染 PATH 劫持，在 POSIX 或 WSL 下拒绝跨侧挂载路径。"""
    if not isinstance(cmd, str) or not cmd.strip():
        return None
    win = (os.name == "nt") if is_windows is None else bool(is_windows)
    cur_cwd = cwd if cwd is not None else Path.cwd()

    if not win:
        clean_dirs = [
            d for d in sanitize_windows_search_dirs(path, cwd=cur_cwd, is_windows=False)
            if not catalog._is_wsl_mnt_path(d)
        ]
        if not clean_dirs:
            return None
        joined_posix = os.pathsep.join(clean_dirs)
        fast_hit = shutil.which(cmd, path=joined_posix)
        if (
            fast_hit
            and not is_resolved_in_cwd(fast_hit, cwd=cur_cwd, is_windows=False)
            and not _is_cross_side_zotero_path(Path(fast_hit), is_windows=False)
        ):
            return fast_hit
        for d in clean_dirs:
            hit = shutil.which(cmd, path=d)
            if (
                hit
                and not is_resolved_in_cwd(hit, cwd=cur_cwd, is_windows=False)
                and not _is_cross_side_zotero_path(Path(hit), is_windows=False)
            ):
                return hit
        return None

    # Windows 安全查找：仅遍历净化并剥离 CWD 后的安全目录列表与合法 PATHEXT，零修改进程全局 os.environ
    raw_ext = os.environ.get("PATHEXT", "") if pathext is None else pathext
    exts: list[str] = []
    for raw_e in raw_ext.split(";"):
        tok = raw_e.strip().lower()
        if not tok or tok == ".":
            continue
        norm_e = tok if tok.startswith(".") else f".{tok}"
        if norm_e != "." and not norm_e.endswith("."):
            exts.append(norm_e)
    if not exts:
        exts = list(_DEFAULT_WIN_PATHEXT)

    cmd_clean = cmd.strip().strip('"')
    win_cmd = PureWindowsPath(_strip_win_ext_str(cmd_clean))
    has_dir_or_drive = bool(
        win_cmd.drive or win_cmd.root or len(win_cmd.parts) > 1 or "/" in cmd_clean or "\\" in cmd_clean
    )
    if has_dir_or_drive:
        if not _is_strict_abs_path_str(cmd_clean, is_windows=True, base_cwd=cur_cwd):
            return None
        cand = core.strip_win_extended_drive(Path(_strip_win_ext_str(cmd_clean)).expanduser())
        names = [cand.name] if cand.suffix.lower() in exts else [f"{cand.name}{e}" for e in exts]
        for nm in names:
            full = cand.parent / nm
            if core.win_fs_path(full).is_file() and not is_resolved_in_cwd(full, cwd=cur_cwd, is_windows=True):
                return str(full)
        return None

    clean_win_dirs = sanitize_windows_search_dirs(path, cwd=cur_cwd, is_windows=True)
    if not clean_win_dirs:
        return None
    has_known_ext = win_cmd.suffix.lower() in exts
    cand_names = [cmd_clean] if has_known_ext else [f"{cmd_clean}{e}" for e in exts]
    for search_dir in clean_win_dirs:
        base_dir = Path(search_dir)
        for nm in cand_names:
            cand_file = base_dir / nm
            if not core.win_fs_path(cand_file).is_file():
                continue
            if is_resolved_in_cwd(cand_file, cwd=cur_cwd, is_windows=True):
                continue
            return str(core.strip_win_extended_drive(cand_file))
    return None


def _scrub_client_probe_cwd_hits(
    client_rec: dict[str, Any],
    *,
    cwd: Path | None = None,
    is_windows: bool | None = None,
) -> dict[str, Any]:
    """二次校验客户端探测结果，剔除任何父目录等于 Windows CWD 的伪造二进制记录。"""
    win = (os.name == "nt") if is_windows is None else bool(is_windows)
    if not win or not isinstance(client_rec, dict):
        return client_rec
    out = dict(client_rec)
    installs = out.get("cli_installations")
    if isinstance(installs, list):
        safe_installs = [
            it for it in installs
            if isinstance(it, dict)
            and it.get("path")
            and not is_resolved_in_cwd(str(it["path"]), cwd=cwd, is_windows=win)
        ]
        out["cli_installations"] = safe_installs
    else:
        safe_installs = []

    def _sync_installed(flag: bool) -> None:
        out["installed"] = flag
        if not flag:
            out["cli_version"] = ""
        if "cli_installed" in client_rec:
            out["cli_installed"] = flag

    cli_path = out.get("cli_path")
    if cli_path and is_resolved_in_cwd(str(cli_path), cwd=cwd, is_windows=win):
        if safe_installs:
            out["cli_path"] = safe_installs[0].get("path")
            out["cli_version"] = safe_installs[0].get("version") or ""
            _sync_installed(True)
        else:
            out["cli_path"] = None
            _sync_installed(False)
    elif not cli_path and isinstance(installs, list) and installs and not safe_installs:
        _sync_installed(False)
    return out


_WIN_WRAPPER_EXTS = (".exe", ".cmd", ".bat", ".ps1")


def _is_cross_side_zotero_path(path_obj: Path, *, is_windows: bool | None = None) -> bool:
    """在 POSIX 或 WSL 侧对原路径与解析后真实目标路径统一拒绝 `/mnt/<盘符>/` 挂载盘与 Windows `.exe`、`.cmd`、`.bat`、`.ps1` 跨侧包装器。"""
    win = (os.name == "nt") if is_windows is None else bool(is_windows)
    if win:
        return False
    candidates: list[Path] = [path_obj]
    try:
        if path_obj.is_symlink():
            link_tgt = Path(os.readlink(path_obj))
            candidates.append(link_tgt if link_tgt.is_absolute() else (path_obj.parent / link_tgt))
    except OSError:
        pass
    for resolver in (lambda: path_obj.resolve(), lambda: Path(os.path.realpath(str(path_obj)))):
        try:
            resolved = resolver()
            if resolved not in candidates:
                candidates.append(resolved)
        except OSError:
            pass
    for cand in candidates:
        if cand.name.lower().endswith(_WIN_WRAPPER_EXTS) or catalog._is_wsl_mnt_path(str(cand)):
            return True
    return False


def _win_zotero_exec_exts() -> set[str]:
    exts: set[str] = {".exe", ".cmd", ".bat", ".com", ".ps1"}
    parsed: list[str] = []
    for raw_e in os.environ.get("PATHEXT", "").split(";"):
        tok = raw_e.strip().lower()
        if not tok or tok == ".":
            continue
        norm_e = tok if tok.startswith(".") else f".{tok}"
        if norm_e != "." and not norm_e.endswith("."):
            parsed.append(norm_e)
    exts.update(parsed or _DEFAULT_WIN_PATHEXT)
    return exts


def _has_valid_win_exec_ext(path_obj: Path, win_exts: set[str]) -> bool:
    raw_s = str(path_obj)
    if not raw_s or raw_s.endswith((" ", ".")):
        return False
    return PureWindowsPath(_strip_win_ext_str(raw_s)).suffix.lower() in win_exts


def detect_zotero_mcp(explicit: str = "") -> str | None:
    """探测本机 zotero-mcp 可执行路径（仅存在、可执行、归属本侧操作系统且未落入 Windows CWD 时返回）。"""
    win = os.name == "nt"
    win_exts = _win_zotero_exec_exts() if win else set()
    if explicit:
        p = core.strip_win_extended_drive(Path(_strip_win_ext_str(explicit) if win else explicit).expanduser())
        if not core.win_fs_path(p).is_file() or _is_cross_side_zotero_path(p, is_windows=win):
            return None
        if win:
            if not _has_valid_win_exec_ext(p, win_exts) or is_resolved_in_cwd(p, is_windows=True):
                return None
        elif not os.access(p, os.X_OK):
            return None
        return str(p)
    found = safe_which("zotero-mcp", is_windows=win)
    if found:
        return found
    home = Path.home()
    candidates = [home / ".local/bin/zotero-mcp"]
    if win:
        candidates.append(home / ".local/bin/zotero-mcp.exe")
        appdata = os.environ.get("APPDATA", "").strip()
        if appdata:
            candidates.append(Path(appdata) / "Python/Scripts/zotero-mcp.exe")
    for cand in candidates:
        if not core.win_fs_path(cand).is_file() or _is_cross_side_zotero_path(cand, is_windows=win):
            continue
        if win:
            if not _has_valid_win_exec_ext(cand, win_exts) or is_resolved_in_cwd(cand, is_windows=True):
                continue
        elif not os.access(cand, os.X_OK):
            continue
        return str(core.strip_win_extended_drive(cand))
    return None


def ccswitch_owns_zotero_mcp(
    db_path: Path | None = None,
    *,
    cc_info: dict[str, Any] | None = None,
    max_bytes: int = _CCSWITCH_DB_MAX_BYTES,
) -> bool:
    """纯只读核查本机 CC Switch 数据库 mcp_servers 表是否已登记并托管 zotero MCP。"""
    if isinstance(cc_info, dict) and isinstance(cc_info.get("mcp_servers"), list):
        mcp_rows = cc_info["mcp_servers"]
    else:
        db = db_path or (Path.home() / ".cc-switch" / "cc-switch.db")
        if not core.is_safe_local_path(db) or not core.win_fs_path(db).is_file():
            return False
        info = (
            catalog.read_ccswitch_readonly(db_path=db, max_bytes=max_bytes)
            if db_path is not None
            else catalog.read_ccswitch_readonly(max_bytes=max_bytes)
        )
        mcp_rows = info.get("mcp_servers")
    if not isinstance(mcp_rows, list):
        return False
    for srv in mcp_rows:
        if not isinstance(srv, dict):
            continue
        sid = str(srv.get("id") or "").strip().casefold()
        sname = str(srv.get("name") or "").strip().casefold()
        scmd = Path(str(srv.get("command_name") or "").strip().replace("\\", "/")).stem.casefold()
        if sid in _ZOTERO_SERVER_KEYS or sname in _ZOTERO_SERVER_KEYS or scmd in _ZOTERO_SERVER_KEYS:
            return True
    return False


def probe_apps() -> dict[str, Any]:
    """探测五客户端安装状态、只读 CC Switch 状态与 Zotero MCP（全程零全局环境变量篡改与防 Windows CWD 劫持）。"""
    cur_cwd = Path.cwd()
    df_params = inspect.signature(catalog.discover_fleet).parameters
    if "search_path" in df_params:
        fleet = catalog.discover_fleet(search_path=filtered_search_path(cwd=cur_cwd))
    else:
        fleet = catalog.discover_fleet()
    clients = fleet["clients"]
    cc_from_fleet = (clients.get("claude") or {}).get("cc_switch")
    cc = cc_from_fleet if isinstance(cc_from_fleet, dict) and "db_present" in cc_from_fleet else catalog.read_ccswitch_readonly()
    return {
        "python": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
        "python_executable": sys.executable,
        "antigravity": _scrub_client_probe_cwd_hits(clients.get("agy") or {}, cwd=cur_cwd),
        "codex": _scrub_client_probe_cwd_hits(clients.get("codex") or {}, cwd=cur_cwd),
        "claude": _scrub_client_probe_cwd_hits(clients.get("claude") or {}, cwd=cur_cwd),
        "dsh": _scrub_client_probe_cwd_hits(clients.get("dsh") or {}, cwd=cur_cwd),
        "opencode": _scrub_client_probe_cwd_hits(clients.get("opencode") or {}, cwd=cur_cwd),
        "cc_switch": {
            "db_present": cc["db_present"],
            "active_card": cc["active_card"],
            "active_model": cc["active_model"],
            "card_count": len(cc["cards"]),
        },
        "zotero_mcp": detect_zotero_mcp(),
    }
