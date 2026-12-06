# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""
hook_io.py - 生命周期钩子共享 CLI I/O 与策略文件只读原语（纯 Python 3.11+ 标准库，零反向依赖）。

职责边界：
1. 统一 PreToolUse 8 MiB UTF-8 字节上限载荷读取与 fail-closed 失败响应构造（供 uguard_hook 与 status_guard 单向向下导入）；
2. 提供 handoff/policy.json 只读策略覆盖解析（经 uguard_core.is_reparse_or_link 拒绝符号链接与 Windows 重解析点）；
3. 提供轻量 CLI 参数预检与 PreToolUse 超时兜底 JSON 载荷构造，支持 uguard_hook 在启动最早期按事件安装自保护。
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, Optional, Sequence, Tuple

try:
    from . import uguard_core as _core
except ImportError:
    import uguard_core as _core  # type: ignore[no-redef]

MAX_TOOL_PAYLOAD_BYTES = 8 * 1024 * 1024
_VALID_HANDOFF_MODES = ("advisory", "enforce", "off")


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"无效的 JSON 数值 {value}")


def pre_tool_failure(client: str, reason: str) -> Dict[str, Any]:
    """按目标客户端协议构造 PreToolUse fail-closed 拒绝响应。"""
    if client == "antigravity":
        return {"decision": "deny", "reason": reason}
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }


def read_tool_hook_payload(limit: int = MAX_TOOL_PAYLOAD_BYTES) -> Dict[str, Any]:
    """PreToolUse 按 UTF-8 字节限制请求体，避免超限或空白输入进入工具门禁。"""
    stream = getattr(sys.stdin, "buffer", sys.stdin)
    raw = stream.read(limit + 1) if not sys.stdin.isatty() else b""
    if isinstance(raw, str):
        raw = _core.sanitize_surrogates(raw).encode("utf-8")
    if len(raw) > limit:
        raise ValueError("钩子输入超过 8 MiB 上限")
    try:
        payload = json.loads(raw.decode("utf-8-sig"), parse_constant=_reject_json_constant)
    except RecursionError as exc:
        raise ValueError("钩子输入嵌套过深") from exc
    if not isinstance(payload, dict):
        raise ValueError("钩子输入必须为 JSON 对象")
    return payload


def has_link_in_chain(path: Path) -> bool:
    """检查原始未折叠路径、绝对路径及其全部父/祖先目录是否存在符号链接或 Windows 重解析点。"""
    p = Path(path)
    p_abs = Path(os.path.abspath(str(p)))
    seen: set[str] = set()
    for cand in (p, *p.parents, p_abs, *p_abs.parents):
        key = str(cand)
        if key in seen:
            continue
        seen.add(key)
        if _core.is_reparse_or_link(cand):
            return True
    return False


def load_handoff_policy_override(handoff_state_dir: Path) -> Tuple[Optional[str], Optional[int]]:
    """读取用户经 install.py 显式设置的交接策略文件 handoff/policy.json（拒绝目标与祖先符号链接/重解析点）。"""
    policy_path = Path(handoff_state_dir) / "policy.json"
    try:
        if has_link_in_chain(policy_path) or not policy_path.is_file():
            return None, None
        doc = json.loads(policy_path.read_text(encoding="utf-8-sig"))
        if not isinstance(doc, dict):
            return None, None
        raw_mode = str(doc.get("mode") or "").strip().lower()
        mode = raw_mode if raw_mode in _VALID_HANDOFF_MODES else None
        raw_lim = doc.get("compact_limit")
        limit = (
            int(raw_lim)
            if isinstance(raw_lim, int) and not isinstance(raw_lim, bool) and raw_lim >= 0
            else None
        )
        return mode, limit
    except (OSError, ValueError, TypeError, RecursionError):
        return None, None


def peek_hook_cli_flags(argv: Sequence[str]) -> Tuple[str, str, str]:
    """无副作用轻量预扫 CLI 参数中的 --client / --event / --state-dir，供自保护在解析前感知事件与客户端。"""
    client = "auto"
    event = ""
    state_dir = ""
    items = list(argv)
    idx = 0
    n = len(items)
    while idx < n:
        tok = str(items[idx])
        if tok == "--":
            break
        if tok.startswith("--client="):
            client = tok.split("=", 1)[1].strip() or "auto"
        elif tok == "--client" and idx + 1 < n:
            client = str(items[idx + 1]).strip() or "auto"
            idx += 1
        elif tok.startswith("--event="):
            event = tok.split("=", 1)[1].strip()
        elif tok == "--event" and idx + 1 < n:
            event = str(items[idx + 1]).strip()
            idx += 1
        elif tok.startswith("--state-dir="):
            state_dir = tok.split("=", 1)[1].strip()
        elif tok == "--state-dir" and idx + 1 < n:
            state_dir = str(items[idx + 1]).strip()
            idx += 1
        idx += 1
    return client, event, state_dir


def timeout_fallback_stdout(client: str, event: str) -> Optional[bytes]:
    """为 PreToolUse 构造墙钟超时前的合法 fail-closed JSON 响应字节，其余事件保持空输出非零退出。"""
    if event == "PreToolUse":
        payload = pre_tool_failure(client, "【user-guard】工具门禁核验超时，请重试该工具。")
        return (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
    return None
