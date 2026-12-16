# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""四客户端、CC Switch（纯只读）与 Zotero MCP 可执行程序探测。"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path
from typing import Any

from runtime.l2_interop import catalog


def detect_zotero_mcp(explicit: str = "") -> str | None:
    """探测本机 zotero-mcp 可执行路径（仅存在时返回）。"""
    if explicit:
        p = Path(explicit).expanduser()
        return str(p) if p.is_file() else None
    found = shutil.which("zotero-mcp")
    if found:
        return found
    home = Path.home()
    candidates = [
        home / ".local/bin/zotero-mcp",
        home / ".local/bin/zotero-mcp.exe",
    ]
    appdata = os.environ.get("APPDATA", "").strip()
    if appdata:
        candidates.append(Path(appdata) / "Python/Scripts/zotero-mcp.exe")
    for cand in candidates:
        if cand.is_file():
            return str(cand)
    return None


def probe_apps() -> dict[str, Any]:
    """探测四客户端安装状态、只读 CC Switch 状态与 Zotero MCP。"""
    fleet = catalog.discover_fleet()
    clients = fleet["clients"]
    cc = catalog.read_ccswitch_readonly()
    return {
        "python": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
        "python_executable": sys.executable,
        "antigravity": clients["agy"],
        "codex": clients["codex"],
        "claude": clients["claude"],
        "dsh": clients["dsh"],
        "cc_switch": {
            "db_present": cc["db_present"],
            "active_card": cc["active_card"],
            "active_model": cc["active_model"],
            "card_count": len(cc["cards"]),
        },
        "zotero_mcp": detect_zotero_mcp(),
    }
