#!/usr/bin/env python3
# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""
uguard_hook.py - 三端（Antigravity / Codex / Claude Code）共享单入口生命周期钩子调度器（纯 Python 3.11+ 标准库）。

职责：
1. 将 Antigravity、Codex、Claude Code 的各生命周期事件收口为单一、命令串字节恒定的入口进程，
   将 Codex 与 Claude Code 单事件双进程冷启动降为单进程进程内串联执行（DSH 当前为 no_lifecycle_hooks，不接入本调度器）；
2. 交接模式与压缩阈值改由运行时读取 fleet_profile.json（含 fleet_profile.local.json）或状态目录
   handoff/policy.json，在 advisory 与 enforce 间切换策略时无需改动 hooks.json 命令串，从而保护 Codex [hooks.state] 信任哈希；
3. 保留原有四个事件处理脚本（配合共享基础库 user_words.py）供离线单元测试或直接调用兼容，入口统一受 hook_safety 墙钟与条件内存上限保护。
"""

import argparse
import json
import os
import sys
import time
import traceback
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

HOOKS_DIR = Path(__file__).resolve().parent
if str(HOOKS_DIR) not in sys.path:
    sys.path.insert(0, str(HOOKS_DIR))

from _lib.hook_io import (  # noqa: E402
    load_handoff_policy_override as _load_handoff_policy_override,
    peek_hook_cli_flags as _peek_hook_cli_flags,
    pre_tool_failure,
    read_tool_hook_payload,
    timeout_fallback_stdout as _timeout_fallback_stdout,
)
from _lib.process_guard import install_hook_self_guard  # noqa: E402
from _lib.uguard_core import sanitize_surrogates as _sanitize_surrogates  # noqa: E402
import user_words  # noqa: E402


def _peer_context():
    return any(os.getenv(key, "").strip() not in ("", "0") for key in ("UGUARD_PEER_DEPTH", "CAE_HARNESS_DEPTH"))


def _trigger_sync_mirror_safe(event: str, payload: Dict[str, Any], cwd: Optional[Path] = None) -> None:
    """薄调用 L2 sync_mirror 增量同步，未配置 cloud_sync_dir 0 开销静默返回，异常绝不影响主钩子。"""
    try:
        from _lib.sync_mirror import sync_mirror_incremental
        if _peer_context():
            return
        result = sync_mirror_incremental(event, payload, cwd or Path(payload.get("cwd") or Path.cwd()))
        if result.get("status") == "error":
            sys.stderr.write("镜像导出未完成，请检查本地配置。\n")
    except Exception:
        pass


def _default_native_dirs(client: str, state_dir_arg: str, log_dir_arg: str) -> Tuple[Path, Path]:
    if client == "claude":
        home = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude").expanduser()
    else:
        home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser()
    state_dir = Path(state_dir_arg).expanduser() if state_dir_arg else (home / "hooks" / "state")
    log_dir = Path(log_dir_arg).expanduser() if log_dir_arg else (home / "hooks" / "logs")
    return state_dir, log_dir


def _run_native_handoff(
    payload: Dict[str, Any],
    event: str,
    client: str,
    handoff_dir: Path,
    cli_mode: Optional[str],
    cli_limit: Optional[int],
) -> Dict[str, Any]:
    file_mode, file_limit = _load_handoff_policy_override(handoff_dir)
    eff_mode = cli_mode if cli_mode is not None else file_mode
    eff_limit = cli_limit if cli_limit is not None else file_limit
    if eff_mode == "off":
        return {}
    # 默认 policy.json（advisory / compact_limit=0）不视为显式强覆写，避免静默屏蔽 fleet_profile.local.json 的 enforce 覆盖
    mode_explicit = (cli_mode is not None) or (file_mode is not None and file_mode != "advisory")
    limit_explicit = (cli_limit is not None) or (file_limit is not None and file_limit > 0)
    import handoff_gate  # noqa: E402

    ev_payload = dict(payload)
    if event:
        ev_payload["hook_event_name"] = event
    try:
        result = handoff_gate._handle_native_handoff(
            ev_payload,
            handoff_dir,
            eff_mode if eff_mode is not None else "advisory",
            eff_limit if eff_limit is not None else 0,
            client,
            _mode_explicit=mode_explicit,
            _limit_explicit=limit_explicit,
        )
        # 交接模块的例行提示作为模型上下文保留。真实告警和阻断仍按客户端协议传递。
        if (event == "SessionStart" and result.get("systemMessage")
                and result["systemMessage"] == result.get("hookSpecificOutput", {}).get("additionalContext")):
            result.pop("systemMessage")
        return result
    except Exception:
        label = "Claude" if client == "claude" else "Codex"
        if event == "PreToolUse":
            return pre_tool_failure(client, "【user-guard】无法核实会话交接状态，请重试该工具。")
        return {"systemMessage": f"{label} 长会话门禁本次处理失败，未更新保护状态；请检查钩子错误。"}


def _merge_session_start_responses(r1: Dict[str, Any], r2: Dict[str, Any], *, budget: Optional[int] = None) -> Dict[str, Any]:
    hso1 = r1.get("hookSpecificOutput") if isinstance(r1.get("hookSpecificOutput"), dict) else {}
    hso2 = r2.get("hookSpecificOutput") if isinstance(r2.get("hookSpecificOutput"), dict) else {}
    ctx1 = str(hso1.get("additionalContext") or "")
    ctx2 = str(hso2.get("additionalContext") or "")
    sys1 = str(r1.get("systemMessage") or "")
    sys2 = str(r2.get("systemMessage") or "")
    merged_sys = "\n\n".join(x for x in (sys1, sys2) if x)
    if ctx1 and ctx2:
        merged = dict(r1)
        merged_hso = dict(hso1)
        merged_hso["hookEventName"] = merged_hso.get("hookEventName") or "SessionStart"
        combined = ctx1 + "\n\n---\n\n" + ctx2
        # 低预算优先保留实际恢复内容，不为例行交接提示截掉最新用户要求或回执。
        merged_hso["additionalContext"] = combined if budget is None or len(combined) <= budget else ctx1[:budget]
        merged["hookSpecificOutput"] = merged_hso
        if merged_sys:
            merged["systemMessage"] = merged_sys
        return merged
    base = dict(r1 if ctx1 else (r2 if ctx2 else (r1 or r2 or {})))
    if budget is not None and (ctx1 or ctx2):
        base["hookSpecificOutput"] = {**base["hookSpecificOutput"], "additionalContext": (ctx1 or ctx2)[:budget]}
    if merged_sys:
        base["systemMessage"] = merged_sys
    return base


def _merge_prompt_context(response: Dict[str, Any], reminder: str) -> Dict[str, Any]:
    if not reminder:
        return response
    hso = response.get("hookSpecificOutput")
    hso = dict(hso) if isinstance(hso, dict) else {}
    context = str(hso.get("additionalContext") or "")
    hso["hookEventName"] = "UserPromptSubmit"
    if reminder not in context:
        hso["additionalContext"] = f"{context}\n\n---\n\n{reminder}" if context else reminder
    return {**response, "hookSpecificOutput": hso}


def _merge_pre_tool_responses(r1: Dict[str, Any], r2: Dict[str, Any]) -> Dict[str, Any]:
    hso1 = r1.get("hookSpecificOutput") if isinstance(r1.get("hookSpecificOutput"), dict) else {}
    hso2 = r2.get("hookSpecificOutput") if isinstance(r2.get("hookSpecificOutput"), dict) else {}
    d1 = str(hso1.get("permissionDecision") or "")
    d2 = str(hso2.get("permissionDecision") or "")
    sys1 = str(r1.get("systemMessage") or "")
    sys2 = str(r2.get("systemMessage") or "")
    merged_sys = "\n\n".join(x for x in (sys1, sys2) if x)
    if d1 == "deny":
        return {**r1, "systemMessage": merged_sys} if merged_sys else r1
    if d2 == "deny":
        return {**r2, "systemMessage": merged_sys} if merged_sys else r2
    if d1 == "ask":
        merged = dict(r1)
        ctx2 = str(hso2.get("additionalContext") or "")
        if ctx2:
            merged_hso = dict(hso1)
            existing_ctx = str(merged_hso.get("additionalContext") or "")
            merged_hso["additionalContext"] = (existing_ctx + "\n\n---\n\n" + ctx2) if existing_ctx else ctx2
            merged["hookSpecificOutput"] = merged_hso
        if merged_sys:
            merged["systemMessage"] = merged_sys
        return merged
    base = dict(r2 or r1 or {})
    if merged_sys:
        base["systemMessage"] = merged_sys
    return base


def _arm_decision_timeout_fallback(self_guard: Any, decision_resp: Dict[str, Any]) -> None:
    """已形成硬阻断或硬停机决定后，在次级核验前注册墙钟超时兜底 JSON，避免超时丢失既有裁定。"""
    if self_guard is not None and hasattr(self_guard, "set_timeout_stdout"):
        try:
            encoded = _sanitize_surrogates(json.dumps(decision_resp, ensure_ascii=False) + "\n").encode("utf-8")
        except (TypeError, ValueError):
            return
        self_guard.set_timeout_stdout(encoded)


def dispatch_hook_event(
    client: str,
    event: str,
    payload: Dict[str, Any],
    *,
    state_dir_str: str = "",
    log_dir_str: str = "",
    handoff_mode: Optional[str] = None,
    compact_limit: Optional[int] = None,
    self_guard: Any = None,
) -> Dict[str, Any]:
    """统一分派三端四阶段钩子事件（进程内懒加载执行，零额外子进程开销）。"""
    ev = event or str(payload.get("hookEventName") or payload.get("hook_event_name") or payload.get("eventName") or "")

    if _peer_context() and ev in ("SessionStart", "PreInvocation", "PostCompact", "UserPromptSubmit"):
        return {}
    if client == "antigravity":
        if ev in ("SessionStart", "PreInvocation"):
            import session_context_loader  # noqa: E402
            return session_context_loader.handle_context_check({**payload, "_client": client}, event_name=ev)
        if ev == "PreToolUse":
            import status_guard  # noqa: E402
            return status_guard.handle_pre_tool_use(payload)
        if ev == "Stop":
            _trigger_sync_mirror_safe(ev, {**payload, "_client":client})
            import reply_repeat_guard  # noqa: E402
            return reply_repeat_guard.handle_antigravity_stop(payload)
        if ev in ("SessionEnd", "session_end"):
            _trigger_sync_mirror_safe(ev, {**payload, "_client":client})
            return {}
        return {}

    state_dir, log_dir = _default_native_dirs(client, state_dir_str, log_dir_str)
    session_ctx_dir = state_dir / "session-context"
    handoff_dir = state_dir / "handoff"
    session_ctx_log = log_dir / "session-context.jsonl"

    if ev == "SessionStart":
        import session_context_loader  # noqa: E402
        source = str(payload.get("source") or "").strip().casefold()
        sid = str(payload.get("session_id") or "").strip()
        if (
            source in ("startup", "fresh", "new", "clear", "reset")
            and user_words.valid_session_id(sid)
            and (state_dir / f"{sid}_repeat_guard.json").is_file()
        ):
            try:
                import reply_repeat_guard  # noqa: E402

                reply_repeat_guard.clear_native_pending_empty(payload, state_dir, log_dir, client)
            except ImportError:
                pass
        loader = (
            session_context_loader.handle_claude_session_start
            if client == "claude"
            else session_context_loader.handle_codex_session_start
        )
        budget = None
        try:
            policy = session_context_loader._resolve_loader_policy(client, payload)
            budget = policy["inline_total_chars"]
            r1 = loader(payload, state_dir_str=str(session_ctx_dir), log_path_str=str(session_ctx_log), policy=policy)
        except Exception:
            r1 = {"systemMessage": "【user-guard】会话上下文恢复失败，请核对近期指令及课题基准。"}
        r2 = _run_native_handoff(payload, ev, client, handoff_dir, handoff_mode, compact_limit)
        return _merge_session_start_responses(r1, r2, budget=budget)

    if ev == "PostCompact":
        import session_context_loader  # noqa: E402
        handoff = _run_native_handoff(payload, ev, client, handoff_dir, handoff_mode, compact_limit)
        if handoff:
            return handoff
        try:
            return session_context_loader.handle_context_check(
                {**payload, "source": "postcompact", "stateDir": str(session_ctx_dir), "_client": client},
                event_name=ev,
            )
        except Exception:
            return {"systemMessage": "【user-guard】压缩后检查失败，请核对近期指令。"}

    if ev == "UserPromptSubmit":
        if client == "codex":
            from _lib import action_grants, grant_git
            grants = action_grants.parse_grants(payload.get("prompt", ""))
            if payload.get("session_id") and isinstance(payload.get("prompt"), str):
                trace = action_grants.trusted_trace(payload)
                if trace or not grants or all(g["kind"] == "revoke_all" for g in grants):
                    action_grants.record_prompt_grants(
                        state_dir, payload, grants, trace, time.time(),
                        git_scope=grant_git.git_scope, local_tag_object=grant_git.local_tag_object)
        handoff = _run_native_handoff(payload, ev, client, handoff_dir, handoff_mode, compact_limit)
        if handoff.get("continue") is False:
            return handoff
        if not _peer_context():
            try:
                import session_context_loader  # noqa: E402

                anchors_once = session_context_loader.consume_native_initial_anchors_once(
                    payload, state_dir=session_ctx_dir, client=client,
                )
            except ImportError:
                anchors_once = ""
            if anchors_once:
                handoff = _merge_prompt_context(handoff, anchors_once)
        if not payload.get("transcript_path"):
            return handoff
        try:
            import reply_repeat_guard  # noqa: E402

            reminder = reply_repeat_guard.check_native_pending_empty(payload, state_dir, log_dir, client, before_model=True)
        except ImportError:
            return handoff
        return _merge_prompt_context(handoff, reminder)

    if ev == "PreToolUse":
        import status_guard  # noqa: E402

        handoff_response = None

        def before_grant_commit():
            nonlocal handoff_response
            handoff_response = _run_native_handoff(payload, ev, client, handoff_dir, handoff_mode, compact_limit)
            specific = handoff_response.get("hookSpecificOutput") or {}
            if specific.get("permissionDecision") == "deny":
                return handoff_response
            if specific.get("permissionDecision") == "ask" or handoff_response.get("continue") is False:
                return pre_tool_failure(client, specific.get("permissionDecisionReason") or "当前调用受会话交接约束。")
            return None

        r1 = status_guard.handle_claude_pre_tool_use(
            {**payload, "_client": client}, state_dir, log_dir,
            before_grant_commit=before_grant_commit if client == "codex" else None,
        )
        hso1 = r1.get("hookSpecificOutput") if isinstance(r1.get("hookSpecificOutput"), dict) else {}
        if hso1.get("permissionDecision") == "deny" or r1.get("continue") is False:
            return r1
        r2 = handoff_response if handoff_response is not None else _run_native_handoff(
            payload, ev, client, handoff_dir, handoff_mode, compact_limit,
        )
        return _merge_pre_tool_responses(r1, r2)

    if ev in ("SessionEnd", "session_end"):
        _trigger_sync_mirror_safe(ev, {**payload, "_client": client})
        return {}

    if ev == "Stop":
        _trigger_sync_mirror_safe(ev, {**payload, "_client": client})
        # 对齐 Antigravity 执行序：先核验交接门禁（若 enforce 阶段硬阻断直接返回），再跑回合账单/实证核验并保留合并 systemMessage
        r2 = _run_native_handoff(payload, ev, client, handoff_dir, handoff_mode, compact_limit)
        import reply_repeat_guard  # noqa: E402
        if isinstance(r2, dict) and r2.get("decision") == "block" and r2.get("continue") is not False:
            _arm_decision_timeout_fallback(self_guard, r2)
            reply_repeat_guard.check_native_pending_empty(payload, state_dir, log_dir, client, before_model=False)
            return r2
        hard_stop = isinstance(r2, dict) and r2.get("continue") is False
        if hard_stop:
            _arm_decision_timeout_fallback(self_guard, r2)
            try:
                r1 = reply_repeat_guard.handle_claude_stop_repeat_guard({**payload, "_client": client}, state_dir, log_dir)
            except Exception:
                r1 = {}
        else:
            r1 = reply_repeat_guard.handle_claude_stop_repeat_guard({**payload, "_client": client}, state_dir, log_dir)
        msg1 = str(r1.get("systemMessage") or "").strip() if isinstance(r1, dict) else ""
        msg2 = str(r2.get("systemMessage") or "").strip() if isinstance(r2, dict) else ""
        merged_msg = (
            msg1
            if (msg1 and (not msg2 or msg2 in msg1))
            else (msg2 if (msg2 and (not msg1 or msg1 in msg2)) else (f"{msg2}\n\n{msg1}" if (msg1 and msg2) else ""))
        )
        if hard_stop:
            return {**r2, "systemMessage": merged_msg} if merged_msg else r2
        if isinstance(r1, dict) and r1.get("decision") == "block":
            return {**r1, "systemMessage": merged_msg} if merged_msg else r1
        merged: Dict[str, Any] = {}
        if isinstance(r1, dict):
            merged.update(r1)
        if isinstance(r2, dict):
            merged.update(r2)
        if merged_msg:
            merged["systemMessage"] = merged_msg
        if (client == "codex" and not _peer_context() and merged.get("decision") != "continue"
                and str(payload.get("last_assistant_message") or "").strip().startswith("发布提案 ")):
            from _lib import action_grants, grant_git
            try:
                recorded = action_grants.register_release_proposal(state_dir, payload, time.time(), git=grant_git)
            except (OSError, ValueError, RuntimeError, KeyError, TypeError):
                recorded = False
            if recorded is False:
                merged.setdefault("systemMessage", "发布提案未登记，请使用明确的完整授权语句。")
        return merged

    return {}


def _emit_hook_response(response: Dict[str, Any], self_guard: Any = None) -> None:
    """在写出并刷出正常 JSON 前原子撤防自保计时器/信号，彻底杜绝超时双 JSON 拼接竞态。"""
    if self_guard is not None and hasattr(self_guard, "disarm"):
        if not self_guard.disarm():
            return
    sys.stdout.write(_sanitize_surrogates(json.dumps(response, ensure_ascii=False) + "\n"))
    sys.stdout.flush()


def main() -> None:
    cli_client, cli_event, cli_state_dir = _peek_hook_cli_flags(sys.argv[1:])
    tentative_client = user_words.detect_hook_client(cli_client, __file__, cli_state_dir)
    # 省略 --event 时在载荷解析前先保守按 PreToolUse fail-closed 武装，载荷确认真实事件后再精确更新（非 PreToolUse 清空）
    initial_timeout_out = _timeout_fallback_stdout(tentative_client, cli_event or "PreToolUse")
    with install_hook_self_guard(
        HOOKS_DIR,
        event_name=cli_event,
        timeout_stdout_bytes=initial_timeout_out,
    ) as guard:
        _main_inner(guard)


def _main_inner(self_guard: Any = None) -> None:
    parser = argparse.ArgumentParser(description="user-guard 三端（Antigravity / Codex / Claude Code）统一单入口生命周期钩子调度器")
    parser.add_argument("--client", choices=("auto", "antigravity", "codex", "claude"), default="auto")
    parser.add_argument(
        "--event",
        choices=("SessionStart", "PreInvocation", "PostCompact", "UserPromptSubmit", "PreToolUse", "Stop", "SessionEnd", ""),
        default="",
    )
    parser.add_argument("--state-dir", default="")
    parser.add_argument("--log-dir", default="")
    parser.add_argument("--handoff-mode", choices=("advisory", "enforce", "off"), default=None)
    parser.add_argument("--compact-limit", type=int, default=None)
    args, _ = parser.parse_known_args()
    client = user_words.detect_hook_client(args.client, __file__, args.state_dir)

    payload: Dict[str, Any] = {}
    try:
        payload = read_tool_hook_payload() if args.event in ("", "PreToolUse") else user_words.read_hook_payload()
    except (OSError, ValueError) as exc:
        if args.event in ("", "PreToolUse"):
            sys.stderr.write(f"{client.title()} uguard_hook PreToolUse JSON parse error: {exc}\n")
            _emit_hook_response(pre_tool_failure(client, "【user-guard】工具请求载荷无效或超限。"), self_guard)
            return
        if client in ("codex", "claude") and args.event == "SessionStart":
            label = "Codex" if client == "codex" else "Claude"
            sys.stderr.write(f"{label} uguard_hook SessionStart JSON parse error: {exc}\n")
            sys.exit(2)
        if client in ("codex", "claude"):
            label = "Codex" if client == "codex" else "Claude"
            sys.stderr.write(f"{label} uguard_hook {args.event or 'Unknown'} JSON parse error: {exc}\n")
        else:
            sys.stderr.write(f"Antigravity uguard_hook {args.event or 'Unknown'} JSON parse error: {exc}\n")
    client = user_words.detect_hook_client(args.client, __file__, args.state_dir, payload)

    ev = args.event or str(payload.get("hookEventName") or payload.get("hook_event_name") or payload.get("eventName") or "")
    if self_guard is not None and hasattr(self_guard, "set_timeout_stdout"):
        self_guard.set_timeout_stdout(_timeout_fallback_stdout(client, ev))
    try:
        response = dispatch_hook_event(
            client,
            ev,
            payload,
            state_dir_str=args.state_dir,
            log_dir_str=args.log_dir,
            handoff_mode=args.handoff_mode,
            compact_limit=args.compact_limit,
            self_guard=self_guard,
        )
    except Exception as exc:
        stack_str = traceback.format_exc()
        if ev == "PreToolUse":
            sys.stderr.write(f"{client.title()} uguard_hook {ev}: {exc}\n{stack_str}")
            response = pre_tool_failure(client, "【user-guard】无法完成工具门禁核验，请重试该工具。")
        elif client in ("codex", "claude"):
            label = "Codex" if client == "codex" else "Claude"
            sys.stderr.write(f"{label} uguard_hook {ev}: {exc}\n")
            response = {}
        else:
            if ev in ("SessionStart", "PreInvocation"):
                response = {"injectSteps": []}
            elif ev in ("Stop", "SessionEnd"):
                response = {"decision": "allow"}
            else:
                response = {}
            sys.stderr.write(f"Antigravity uguard_hook {ev}: {exc}\n{stack_str}\n")

    _emit_hook_response(response, self_guard)


if __name__ == "__main__":
    main()
