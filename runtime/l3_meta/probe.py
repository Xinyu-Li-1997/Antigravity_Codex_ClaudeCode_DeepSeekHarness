# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""五客户端、CC Switch（纯只读）与 Zotero MCP 可执行程序探测。"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path
from typing import Any

from runtime.l0_core import core
from runtime.l2_interop import catalog

_ZOTERO_SERVER_KEYS = frozenset({"zotero", "zotero-mcp", "zotero_mcp"})
_CCSWITCH_DB_MAX_BYTES = 512 * 1024 * 1024


def _is_cross_side_zotero_path(path_obj: Path, *, is_windows: bool | None = None) -> bool:
    """在 POSIX/WSL 侧拒绝挂载盘 /mnt/<盘符>/ 与 Windows .exe/.cmd/.bat 跨侧包装器。"""
    win = (os.name == "nt") if is_windows is None else bool(is_windows)
    if win:
        return False
    low = path_obj.name.lower()
    if low.endswith((".exe", ".cmd", ".bat")):
        return True
    if catalog._is_wsl_mnt_path(str(path_obj)):
        return True
    try:
        if catalog._is_wsl_mnt_path(os.path.realpath(str(path_obj))):
            return True
    except OSError:
        pass
    return False


def detect_zotero_mcp(explicit: str = "") -> str | None:
    """探测本机 zotero-mcp 可执行路径（仅存在且归属本侧操作系统时返回）。"""
    if explicit:
        p = core.strip_win_extended_drive(Path(explicit).expanduser())
        return str(p) if (core.win_fs_path(p).is_file() and not _is_cross_side_zotero_path(p)) else None
    if os.name != "nt":
        for d in os.environ.get("PATH", "").split(os.pathsep):
            if not d or catalog._is_wsl_mnt_path(d):
                continue
            hit = shutil.which("zotero-mcp", path=d)
            if hit and not _is_cross_side_zotero_path(Path(hit)):
                return hit
    else:
        found = shutil.which("zotero-mcp")
        if found:
            return found
    home = Path.home()
    candidates = [home / ".local/bin/zotero-mcp"]
    if os.name == "nt":
        candidates.append(home / ".local/bin/zotero-mcp.exe")
        appdata = os.environ.get("APPDATA", "").strip()
        if appdata:
            candidates.append(Path(appdata) / "Python/Scripts/zotero-mcp.exe")
    for cand in candidates:
        if core.win_fs_path(cand).is_file() and not _is_cross_side_zotero_path(cand):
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
    """探测五客户端安装状态、只读 CC Switch 状态与 Zotero MCP。"""
    fleet = catalog.discover_fleet()
    clients = fleet["clients"]
    cc_from_fleet = (clients.get("claude") or {}).get("cc_switch")
    cc = cc_from_fleet if isinstance(cc_from_fleet, dict) and "db_present" in cc_from_fleet else catalog.read_ccswitch_readonly()
    return {
        "python": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
        "python_executable": sys.executable,
        "antigravity": clients.get("agy") or {},
        "codex": clients.get("codex") or {},
        "claude": clients.get("claude") or {},
        "dsh": clients.get("dsh") or {},
        "opencode": clients.get("opencode") or {},
        "cc_switch": {
            "db_present": cc["db_present"],
            "active_card": cc["active_card"],
            "active_model": cc["active_model"],
            "card_count": len(cc["cards"]),
        },
        "zotero_mcp": detect_zotero_mcp(),
    }
