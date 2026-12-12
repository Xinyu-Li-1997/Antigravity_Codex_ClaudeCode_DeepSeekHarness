# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""handoff_gate.py - 长会话高水位温和提醒微内核 (user-guard)。

在 V6.0.0 架构下，彻底切除旧版的账单强制核销、<run_id>_bill.md 锁定与工具冻结逻辑，
仅保留纯轻量的长会话上下文高水位温和提示（建议 /compact 或归档至 handoff/）。
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

HOOKS_DIR = Path(__file__).resolve().parent
if str(HOOKS_DIR) not in sys.path:
    sys.path.insert(0, str(HOOKS_DIR))

import user_words

user_words.ensure_utf8_stdio()

DEFAULT_COMPACT_LIMIT = 30
DEFAULT_AGY_HANDOFF_MODE = "advisory"
DEFAULT_CODEX_HANDOFF_MODE = "advisory"
DEFAULT_CLAUDE_HANDOFF_MODE = "advisory"


def _classify_run_command(cmd_str: str) -> str:
    """分类 CLI 命令类型（区分只读规划与外部写入/变更操作）。"""
    if not isinstance(cmd_str, str):
        return "unknown"
    s = cmd_str.strip()
    if re.search(r"\bplan\s+--target\b", s) and not re.search(r"--cancel-ticket\b", s):
        return "readonly_inspect"
    if re.search(r"--cancel-ticket\b", s) or re.search(r"\bprobe\s+--discover-models\b", s):
        return "mutating_other"
    return "general"


def _handle_native_handoff(
    payload: Dict[str, Any],
    handoff_dir: Path,
    mode: str,
    limit: int,
    client: str,
    _mode_explicit: bool = False,
    _limit_explicit: bool = False,
) -> Dict[str, Any]:
    """处理长会话交接检查，返回温和提醒或放行响应。"""
    if mode == "off":
        return {}

    ev = str(payload.get("hook_event_name") or payload.get("hookEventName") or "")
    sid = str(payload.get("session_id") or payload.get("conversationId") or "session")
    if ev in ("SessionStart", "PostCompact"):
        from _lib import uguard_core
        if not user_words.valid_session_id(sid) or sid.casefold() == "policy":
            return {"systemMessage": "【user-guard】会话标识无效，未写入交接记录。"}
        uguard_core.atomic_write_json(handoff_dir / f"{sid}.json",
                                      {"session_id": sid, "client": client, "event": ev},
                                      reject_hardlink=True)
        if ev == "PostCompact":
            return {}
        label = "Codex" if client == "codex" else ("Claude" if client == "claude" else "Antigravity")
        reminder = f"【user-guard】{label} 长会话交接状态已同步：建议适时整理交接文件。"
        return {
            "hookSpecificOutput": {
                "hookEventName": ev,
                "additionalContext": reminder,
            },
            "systemMessage": reminder,
        }
    turn_count = int(payload.get("turn_count") or payload.get("turnCount") or 0)
    effective_limit = limit if limit > 0 else DEFAULT_COMPACT_LIMIT

    # 达到或接近高水位时的温和提示 (绝不强制锁死工具或阻断执行)
    if turn_count > 0 and turn_count >= effective_limit:
        reminder = (
            f"【user-guard】当前长会话交互已达 {turn_count} 轮高水位；"
            "建议执行 /compact 压缩整理上下文，或将阶段性设计/改动备忘归档至 handoff/ 目录。"
        )
        return {"systemMessage": reminder}

    return {}
