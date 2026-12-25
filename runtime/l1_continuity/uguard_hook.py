#!/usr/bin/env python3
# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""Antigravity、Codex 与 Claude Code 共用的单进程生命周期钩子入口（仅连续性与历史归档，无 PreToolUse）。"""

from __future__ import annotations

import argparse
import contextlib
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
except ModuleNotFoundError as _exc:
    if not (_exc.name == "runtime" or (_exc.name or "").startswith("runtime.")):
        raise
    from _lib import core, handoff, recovery, transcript  # type: ignore[no-redef]

core.ensure_utf8_stdio()


def _in_peer_subagent() -> bool:
    for k in ("UGUARD_PEER_DEPTH", "CAE_HARNESS_DEPTH"):
        raw = os.environ.get(k, "").strip()
        if not raw:
            continue
        if "_" in raw:
            return True
        try:
            if int(raw, 10) != 0:
                return True
        except ValueError:
            return True
    return False


def _default_state_dir(client: str, explicit: str) -> Path:
    if explicit:
        return Path(explicit).expanduser()
    if client == "antigravity":
        data_root = os.environ.get("ANTIGRAVITY_PLUGIN_DATA") or os.environ.get("PLUGIN_DATA")
        return (Path(data_root).expanduser() / "state") if data_root else (HOOKS_DIR / "state")
    if client == "claude":
        home = Path(os.environ.get("CLAUDE_CONFIG_DIR") or (Path.home() / ".claude")).expanduser()
        return home / "hooks" / "state"
    home = Path(os.environ.get("CODEX_HOME") or (Path.home() / ".codex")).expanduser()
    return home / "hooks" / "state"


def _history_config_enabled() -> bool:
    override = os.environ.get("UGUARD_HISTORY_STATE_DIR", "").strip()
    if override:
        base = Path(override).expanduser()
    elif os.name == "nt" and os.environ.get("LOCALAPPDATA"):
        base = Path(os.environ["LOCALAPPDATA"]) / "cae-harness" / "history"
    else:
        base = Path.home() / ".local" / "state" / "cae-harness" / "history"
    cfg_path = core.strip_win_extended_drive(base / "config.json").expanduser().absolute()
    if not (core.is_safe_local_path(cfg_path) and core.win_fs_path(cfg_path).is_file()):
        return False
    try:
        data = json.loads(core.read_bounded_bytes(cfg_path, 65536).decode("utf-8-sig"))
        return isinstance(data, dict) and data.get("enabled") is True
    except (OSError, ValueError):
        return False


def _find_history_cli() -> Path | None:
    home = Path.home()
    codex_home = Path(os.environ.get("CODEX_HOME") or (home / ".codex")).expanduser()
    claude_home = Path(os.environ.get("CLAUDE_CONFIG_DIR") or (home / ".claude")).expanduser()
    dsh_home = Path(os.environ.get("DSH_HOME") or (home / ".dsh")).expanduser()
    candidates = [
        HOOKS_DIR.parent / "skills" / "cae-history" / "scripts" / "cae_history.py",
        codex_home / "skills" / "cae-history" / "scripts" / "cae_history.py",
        claude_home / "skills" / "cae-history" / "scripts" / "cae_history.py",
        home / ".gemini" / "config" / "plugins" / "user-guard" / "skills" / "cae-history" / "scripts" / "cae_history.py",
        dsh_home / "skills" / "cae-history" / "scripts" / "cae_history.py",
        HOOKS_DIR.parent / "history" / "cae_history.py",
    ]
    for cand in candidates:
        clean_cand = core.strip_win_extended_drive(cand).expanduser().absolute()
        fs_cand = core.win_fs_path(clean_cand)
        if not (core.is_safe_local_path(clean_cand) and fs_cand.is_file()):
            continue
        if os.name != "nt" and hasattr(os, "getuid"):
            cur_uid = os.getuid()
            if cur_uid != 0:
                try:
                    if fs_cand.lstat().st_uid != cur_uid:
                        continue
                except OSError:
                    continue
        return clean_cand
    return None


def _trigger_history_stop(client: str, payload: dict[str, Any]) -> None:
    """以非阻塞分离后台子进程触发独立 cae-history 增量归档，跳过子代理与嵌套跨端且失败静默放行。"""
    if _in_peer_subagent() or transcript.is_subagent_payload(payload) or not _history_config_enabled():
        return
    cli = _find_history_cli()
    if cli is None:
        return
    tp = str(payload.get("transcript_path") or payload.get("transcriptPath") or payload.get("transcript") or "").strip()
    explicit_cwd = str(payload.get("cwd") or payload.get("workspace") or "").strip()
    if explicit_cwd:
        cwd = explicit_cwd
    else:
        cur_cwd = os.getcwd()
        is_plugin_cwd = False
        if client == "antigravity":
            with contextlib.suppress(OSError):
                is_plugin_cwd = Path(cur_cwd).resolve() == HOOKS_DIR.parent.resolve()
        if is_plugin_cwd:
            if not tp:
                return
            cwd = ""
        else:
            cwd = cur_cwd
    sid = str(payload.get("session_id") or payload.get("sessionId") or payload.get("conversationId") or payload.get("thread_id") or "")
    cmd = [
        sys.executable, "-I", "-B", "-X", "utf8", str(cli),
        "on-stop", "--client", client, f"--cwd={cwd}", f"--session-id={sid}",
    ]
    if tp:
        cmd.append(f"--transcript={tp}")
    creationflags = (
        (getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
        if os.name == "nt"
        else 0
    )
    try:
        subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            start_new_session=(os.name != "nt"),
            creationflags=creationflags,
        )
    except (OSError, ValueError, subprocess.SubprocessError):
        pass


_MAX_HOOK_STDIN_BYTES = 4 * 1024 * 1024


def _agy_noop_response(event: str) -> dict[str, Any]:
    if event == "Stop":
        return {"decision": "allow"}
    if event in ("SessionStart", "PreInvocation", "UserPromptSubmit"):
        return {"injectSteps": []}
    return {}


def _emit_json(response: dict[str, Any]) -> None:
    if not response:
        return
    with contextlib.suppress(OSError):
        sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
        sys.stdout.flush()


def _read_stdin_payload() -> dict[str, Any]:
    if sys.stdin is None or sys.stdin.isatty():
        return {}
    raw = sys.stdin.buffer.read(_MAX_HOOK_STDIN_BYTES + 1)
    if len(raw) > _MAX_HOOK_STDIN_BYTES:
        with contextlib.suppress(OSError):
            while sys.stdin.buffer.read(65536):
                pass
        raise ValueError("钩子标准输入超出 4 MiB 上限")
    if not raw.strip():
        return {}
    obj = json.loads(raw.decode("utf-8-sig", errors="replace"))
    return obj if isinstance(obj, dict) else {}


def _parse_invocation_num(payload: dict[str, Any]) -> int:
    raw = payload.get("invocationNum", 0)
    if isinstance(raw, bool):
        return 1
    try:
        return int(raw or 0)
    except (TypeError, ValueError):
        return 0


def dispatch(client: str, event: str, payload: dict[str, Any], state_dir: Path) -> dict[str, Any]:
    if _in_peer_subagent() or transcript.is_subagent_payload(payload) or transcript._declared_session(payload) is None:
        return _agy_noop_response(event) if client == "antigravity" else {}
    if event == "SessionStart":
        return recovery.handle_session_start(payload, client=client, state_dir=state_dir)
    if event in ("UserPromptSubmit", "PreInvocation"):
        if client == "antigravity" and event == "PreInvocation" and _parse_invocation_num(payload) != 0:
            if recovery.check_agy_followup_fast_path(payload, state_dir):
                return {"injectSteps": []}
        return recovery.handle_prompt_submit(payload, client=client, state_dir=state_dir)
    if event == "PostCompact":
        sid = recovery._extract_session_id(payload)
        _count, notice = handoff.record_compaction(state_dir, sid)
        if client == "codex" and not recovery.resolve_user_words(payload, client=client, state_dir=state_dir, submitted=""):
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


def _infer_cli_client_event(raw_argv: list[str]) -> tuple[str, str]:
    client = "antigravity"
    event = ""
    for idx, tok in enumerate(raw_argv):
        if tok == "--client" and idx + 1 < len(raw_argv):
            client = raw_argv[idx + 1]
        elif tok.startswith("--client="):
            client = tok.split("=", 1)[1]
        elif tok == "--event" and idx + 1 < len(raw_argv):
            event = raw_argv[idx + 1]
        elif tok.startswith("--event="):
            event = tok.split("=", 1)[1]
    return client, event


def main(argv: list[str] | None = None) -> int:
    raw_argv = list(argv) if argv is not None else sys.argv[1:]
    inferred_client, inferred_event = _infer_cli_client_event(raw_argv)
    args: argparse.Namespace | None = None
    parser = argparse.ArgumentParser(description="user-guard 轻量连续性钩子", exit_on_error=False)
    parser.add_argument("--client", default="antigravity", choices=("antigravity", "codex", "claude"))
    parser.add_argument("--event", required=True)
    parser.add_argument("--state-dir", default="")
    parser.add_argument("--log-dir", default="")

    try:
        args, _unknown = parser.parse_known_args(raw_argv)
        if _in_peer_subagent():
            if args.client == "antigravity":
                _emit_json(_agy_noop_response(args.event))
            return 0
        payload = _read_stdin_payload()
        state_dir = _default_state_dir(args.client, args.state_dir)
        response = dispatch(args.client, args.event, payload, state_dir)
        _emit_json(response)
    except (Exception, SystemExit):
        # 钩子异常时按失败放行处理，不阻断正常科研对话
        if (getattr(args, "client", None) or inferred_client) == "antigravity":
            _emit_json(_agy_noop_response(getattr(args, "event", None) or inferred_event))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
