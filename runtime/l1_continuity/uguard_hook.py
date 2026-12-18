#!/usr/bin/env python3
# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""Antigravity、Codex 与 Claude Code 共用的单进程生命周期钩子入口（仅连续性与历史归档，无 PreToolUse）。"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

HOOKS_DIR = Path(__file__).resolve().parent
if str(HOOKS_DIR) not in sys.path:
    sys.path.insert(0, str(HOOKS_DIR))
if (HOOKS_DIR.parent.parent / "runtime" / "l0_core" / "core.py").is_file() and str(HOOKS_DIR.parent.parent) not in sys.path:
    sys.path.insert(0, str(HOOKS_DIR.parent.parent))

try:
    from runtime.l0_core import core
    from runtime.l1_continuity import handoff, recovery, transcript
except ImportError:
    from _lib import core, handoff, recovery, transcript  # type: ignore[no-redef]

core.ensure_utf8_stdio()


def _in_peer_subagent() -> bool:
    return any(os.environ.get(k, "").strip() not in ("", "0") for k in ("UGUARD_PEER_DEPTH", "CAE_HARNESS_DEPTH"))


def _default_state_dir(client: str, explicit: str) -> Path:
    if explicit:
        return Path(explicit).expanduser()
    if client == "antigravity":
        data_root = os.environ.get("ANTIGRAVITY_PLUGIN_DATA") or os.environ.get("PLUGIN_DATA")
        return (Path(data_root) / "state") if data_root else (HOOKS_DIR / "state")
    if client == "claude":
        home = Path(os.environ.get("CLAUDE_CONFIG_DIR") or (Path.home() / ".claude")).expanduser()
        return home / "hooks" / "state"
    home = Path(os.environ.get("CODEX_HOME") or (Path.home() / ".codex")).expanduser()
    return home / "hooks" / "state"


def _history_config_enabled() -> bool:
    override = os.environ.get("UGUARD_HISTORY_STATE_DIR", "").strip()
    if override:
        base = Path(override)
    elif os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        base = Path(os.environ["LOCALAPPDATA"]) / "cae-harness" / "history"
    else:
        base = Path.home() / ".local" / "state" / "cae-harness" / "history"
    cfg_path = base / "config.json"
    if not cfg_path.is_file() or not core.is_safe_local_path(cfg_path):
        return False
    try:
        data = json.loads(core.read_bounded_bytes(cfg_path, 65536).decode("utf-8-sig"))
        return isinstance(data, dict) and data.get("enabled") is True
    except (OSError, ValueError):
        return False


def _find_history_cli() -> Path | None:
    candidates = [
        HOOKS_DIR.parent / "skills" / "cae-history" / "scripts" / "cae_history.py",
        Path.home() / ".codex" / "skills" / "cae-history" / "scripts" / "cae_history.py",
        Path.home() / ".claude" / "skills" / "cae-history" / "scripts" / "cae_history.py",
        Path.home() / ".gemini" / "config" / "plugins" / "user-guard" / "skills" / "cae-history" / "scripts" / "cae_history.py",
        HOOKS_DIR.parent / "history" / "cae_history.py",
    ]
    for cand in candidates:
        if cand.is_file() and core.is_safe_local_path(cand):
            return cand
    return None


def _trigger_history_stop(client: str, payload: dict[str, Any]) -> None:
    """进程隔离地触发独立 cae-history 增量归档，跳过子代理与嵌套跨端且失败静默放行。"""
    if _in_peer_subagent() or transcript.is_subagent_payload(payload) or not _history_config_enabled():
        return
    cli = _find_history_cli()
    if cli is None:
        return
    tp = str(payload.get("transcript_path") or payload.get("transcriptPath") or payload.get("transcript") or "")
    cwd = str(payload.get("cwd") or os.getcwd())
    sid = str(payload.get("session_id") or payload.get("sessionId") or payload.get("conversationId") or payload.get("thread_id") or "")
    cmd = [
        sys.executable, "-I", "-B", "-X", "utf8", str(cli),
        "on-stop", "--client", client, "--cwd", cwd, "--session-id", sid,
    ]
    if tp:
        cmd.extend(["--transcript", tp])
    try:
        subprocess.run(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=4.0, check=False)
    except (OSError, subprocess.SubprocessError):
        pass


def _read_stdin_payload() -> dict[str, Any]:
    if sys.stdin is None or sys.stdin.isatty():
        return {}
    raw = sys.stdin.buffer.read(4 * 1024 * 1024)
    if not raw.strip():
        return {}
    obj = json.loads(raw.decode("utf-8-sig", errors="replace"))
    return obj if isinstance(obj, dict) else {}


def dispatch(client: str, event: str, payload: dict[str, Any], state_dir: Path) -> dict[str, Any]:
    if _in_peer_subagent():
        return {"decision": "allow"} if (client == "antigravity" and event == "Stop") else {}
    if event == "SessionStart":
        return recovery.handle_session_start(payload, client=client, state_dir=state_dir)
    if event in ("UserPromptSubmit", "PreInvocation"):
        return recovery.handle_prompt_submit(payload, client=client, state_dir=state_dir)
    if event == "PostCompact":
        if transcript.is_subagent_payload(payload):
            return {}
        sid = str(payload.get("session_id") or payload.get("sessionId") or payload.get("conversationId") or payload.get("thread_id") or "").strip()
        _count, notice = handoff.record_compaction(state_dir, sid)
        if client == "codex" and not recovery.resolve_user_words(payload, client=client, state_dir=state_dir):
            msg = "【user-guard】Codex 压缩后未检索到可恢复的用户原话，请核对近期指令。"
            return {"systemMessage": f"{msg}\n{notice}".strip()}
        return {"systemMessage": notice} if notice else {}
    if event == "Stop":
        reminder = handoff.check_stop_incomplete_reply(payload, client=client, state_dir=state_dir)
        if client == "antigravity":
            if reminder:
                return {"decision": "continue", "reason": reminder}
            term = str(payload.get("terminationReason") or "").strip().upper()
            if term not in handoff.NON_CONTINUABLE_REASONS:
                _trigger_history_stop(client, payload)
            return {"decision": "allow"}
        if reminder:
            return {"decision": "block", "reason": reminder}
        _trigger_history_stop(client, payload)
        return {}
    # 兼容任何尚未清理的旧 PreToolUse 注册：直接静默放行
    return {}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="user-guard 轻量连续性钩子")
    parser.add_argument("--client", default="antigravity", choices=("antigravity", "codex", "claude"))
    parser.add_argument("--event", required=True)
    parser.add_argument("--state-dir", default="")
    parser.add_argument("--log-dir", default="")
    args, _unknown = parser.parse_known_args(argv)

    try:
        payload = _read_stdin_payload()
        state_dir = _default_state_dir(args.client, args.state_dir)
        response = dispatch(args.client, args.event, payload, state_dir)
        if response:
            sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    except Exception:
        # 钩子异常时按失败放行处理，不阻断正常科研对话
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
