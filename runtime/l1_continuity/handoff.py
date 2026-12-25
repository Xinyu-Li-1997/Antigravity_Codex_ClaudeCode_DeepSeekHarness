# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""长会话交接计数提醒与确定性未完成回复检测。"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

try:
    from runtime.l0_core import core
    from runtime.l1_continuity import recovery, transcript
except ModuleNotFoundError as _exc:
    if not (_exc.name == "runtime" or (_exc.name or "").startswith("runtime.")):
        raise
    from _lib import core, recovery, transcript  # type: ignore[no-redef]

EMPTY_REPLY_REMINDER = "【user-guard】检测到本轮回复为空或仅有思考过程，未输出可见正文，请立即补充可见正文回复。"
TRAILING_COLON_REMINDER = (
    "【user-guard】检测到本轮回复以冒号结尾但未发出工具调用或后续内容；"
    "若需向用户提问请直接调用 ask_question 工具，否则请补全冒号后的正文。"
)
QUESTION_CARD_REMINDER = (
    "【user-guard】检测到本轮需向用户弹出选择题卡片但未发出 ask_question 工具调用；"
    "请立即以零前置正文直接调用 ask_question 工具（将简短说明放入 question 题干，勿先输出正文段落）。"
)
PLAN_EXIT_REMINDER = (
    "【user-guard】检测到本轮拟调用 exit_plan_mode 移交执行计划但未发出工具调用；"
    "请立即以零前置正文直接调用 exit_plan_mode 工具。"
)
NON_CONTINUABLE_REASONS = frozenset({
    "USER_CANCELED",
    "USER_CANCELLED",
    "ABORTED",
    "ERROR",
    "MAX_TURNS",
    "TIMEOUT",
    "MAX_INVOCATIONS",
    "MAX_FORCED_INVOCATIONS",
    "MAX_TOKEN_BUDGET_EXCEEDED",
    "TERMINAL_CUSTOM_HOOK",
})
_TRAILING_COLON_RE = re.compile(r"[^\s：:][：:]\s*$")
_DANGLING_QUESTION_LEAD_RE = re.compile(
    r"(?:(?:请在下方|在下方)(?:选择|确认|勾选|点选)[^\n。]{0,60}[：:。.]\s*$"
    r"|下方(?:的)?(?:选项|选型卡|提问卡|卡片)[^\n。]{0,60}[：:。.]\s*$"
    r"|(?:立即|下面|接下来)补发[^\n。]{0,40}(?:选型卡|提问卡|卡片)[^\n。]{0,40}[：:。.]\s*$"
    r"|请确认(?:你倾向|您倾向|第\s*\d+\s*项|授权范围|顶层方案|是否采纳)[^。\n]{0,80}[。.]\s*$)"
)
# 仅豁免跨端选型卡链接（peer-card-*.html）与 --card 命令，普通文件引用链接不影响悬空选项检测。
_CARD_LINK_RE = re.compile(r"file:///[^\s)]*peer-card[-\w]*\.html|--card\b", re.I)
_DANGLING_PLAN_EXIT_RE = re.compile(
    r"(?:(?:现|现在|下面|接下来|立即)(?:(?!不要|不能|不可|无需|不用|无法|禁止|勿|并未|尚未|未调用|已经调用|已调用|已移交|已经通过|已通过)[^\n。；？！]){0,24}(?:通过|调用)\s*`?exit_plan_mode`?[^\n。；？！]{0,220}[。.]\s*$)"
)


DEFAULT_COMPACT_LIMIT = 2


def load_handoff_policy(state_dir: Path) -> tuple[str, int]:
    """读取交接策略（handoff/policy.json）；无文件时默认 ('advisory', 2)，显式文件省略 compact_limit 时保持 0。"""
    policy_file = core.strip_win_extended_drive(state_dir / "handoff" / "policy.json").expanduser().absolute()
    if not (core.is_safe_local_path(policy_file) and core.win_fs_path(policy_file).is_file()):
        return "advisory", DEFAULT_COMPACT_LIMIT
    try:
        data = json.loads(core.read_bounded_bytes(policy_file, 16384).decode("utf-8-sig"))
    except (OSError, ValueError, RecursionError):
        return "advisory", 0
    if not isinstance(data, dict):
        return "advisory", 0
    mode = str(data.get("mode") or "advisory").strip().lower()
    if mode not in ("advisory", "off"):
        mode = "advisory"
    limit = data.get("compact_limit", 0)
    return mode, limit if type(limit) is int and limit >= 0 else 0


def _counter_file(state_dir: Path, sid: str) -> Path:
    key = hashlib.sha256(sid.encode("utf-8")).hexdigest()
    return state_dir / "handoff" / "counts" / f"{key}.json"


def _read_count(path: Path, sid: str) -> int:
    clean = core.strip_win_extended_drive(path).expanduser().absolute()
    if not (core.is_safe_local_path(clean) and core.win_fs_path(clean).is_file()):
        raise FileNotFoundError(str(clean))
    record = json.loads(core.read_bounded_bytes(clean, 16384).decode("utf-8-sig"))
    if not isinstance(record, dict) or record.get("session_id") != sid:
        raise ValueError("交接计数的会话标识不符")
    count = record.get("compactions")
    if type(count) is not int or count < 0:
        raise ValueError("交接计数无效")
    return count


def _previous_count(state_dir: Path, sid: str) -> int:
    try:
        return _read_count(_counter_file(state_dir, sid), sid)
    except FileNotFoundError:
        if sid.casefold() != "policy":
            try:
                return _read_count(state_dir / "handoff" / f"{sid}.json", sid)
            except (OSError, ValueError, RecursionError):
                pass
        return 0


def get_compaction_count(state_dir: Path, session_id: str) -> int:
    """只读查询本会话已记录的压缩次数（旧平铺计数仅在新路径缺失且会话标识一致时只读兼容）。"""
    if not transcript.valid_session_id(session_id):
        return 0
    try:
        return _previous_count(state_dir, session_id)
    except (OSError, ValueError, RecursionError):
        return 0


def record_compaction(state_dir: Path, session_id: str) -> tuple[int, str]:
    """记录本会话压缩次数至隔离目录 state/handoff/counts/<sha256>.json，绝不触碰 policy.json。"""
    mode, limit = load_handoff_policy(state_dir)
    if mode == "off" or not transcript.valid_session_id(session_id):
        return 0, ""
    counter_file = _counter_file(state_dir, session_id)
    lock_file = counter_file.with_suffix(".lock")
    try:
        with core.advisory_file_lock(lock_file, timeout_sec=1.0, dir_mode=0o700):
            try:
                prev = _previous_count(state_dir, session_id)
            except (OSError, ValueError, RecursionError):
                prev = 0
            count = prev + 1
            core.atomic_write_json(
                counter_file,
                {"session_id": session_id, "compactions": count},
                reject_hardlink=True,
                dir_mode=0o700,
            )
    except (TimeoutError, OSError, ValueError, RecursionError):
        return 0, ""
    if limit > 0 and count >= limit:
        return count, f"【user-guard】当前会话已压缩 {count} 次（阈值 {limit}），建议适时整理交接摘要并开启新会话。"
    return count, ""


def _claim_single_stop_nudge(
    state_dir: Path,
    client: str,
    sid: str,
    turn_sig: str,
    kind: str,
    *,
    transcript_path: Any = "",
) -> bool:
    """记录单次 Stop 续接状态；同类型同一轮次指纹已提醒过则返回 False，数学上杜绝循环。"""
    nudge_dir = state_dir / "stop_nudge"
    safe = transcript.safe_session_key(sid, transcript_path)
    lock_file = nudge_dir / f".{client}_{safe}_{kind}.lock"
    try:
        with core.advisory_file_lock(lock_file, timeout_sec=1.0, dir_mode=0o700):
            marker = core.strip_win_extended_drive(
                recovery._session_file(nudge_dir / f"{client}_{safe}_{kind}.json")
            ).expanduser().absolute()
            if core.is_safe_local_path(marker) and core.win_fs_path(marker).is_file():
                try:
                    prev = json.loads(core.read_bounded_bytes(marker, 8192).decode("utf-8-sig"))
                    if isinstance(prev, dict) and prev.get("turn_sig") == turn_sig:
                        return False
                except (OSError, ValueError):
                    pass
            core.atomic_write_json(marker, {"turn_sig": turn_sig, "kind": kind}, reject_hardlink=True, dir_mode=0o700)
            return True
    except (OSError, ValueError, RecursionError):
        return False


def check_stop_incomplete_reply(
    payload: dict[str, Any],
    *,
    client: str = "antigravity",
    state_dir: Path | None = None,
) -> str | None:
    """确定性未完成回复检测：空可见回复（三端），以及 Antigravity 末尾悬空冒号、访谈轮次未调 ask_question 与句尾悬空选项引出（单轮单次去重）。"""
    if payload.get("stop_hook_active") or payload.get("continuationActive") or transcript.is_subagent_payload(payload):
        return None
    term = str(payload.get("terminationReason") or "").strip().upper()
    if term in NON_CONTINUABLE_REASONS:
        return None

    direct_text = ""
    for key in ("latestAssistantText", "last_assistant_message", "response", "assistant_response", "message"):
        val = payload.get(key)
        if isinstance(val, str) and val.strip():
            direct_text = val.strip()
            break

    tp_visible = ""
    sid = recovery._extract_session_id(payload)
    has_reasoning = False
    has_tool_call = bool(payload.get("tool_calls") or payload.get("toolCalls"))
    interrupted = False
    tp_size = 0
    tp_path: Path | None = None

    tp_raw = payload.get("transcript_path") or payload.get("transcriptPath") or payload.get("transcript")
    if isinstance(tp_raw, str) and tp_raw.strip():
        resolved_tp = transcript.resolve_transcript_target(Path(tp_raw))
        if resolved_tp is not None:
            tp_path = resolved_tp
            try:
                tp_size = core.win_fs_path(tp_path).stat().st_size
            except OSError:
                tp_size = 0
            tp_visible, has_reasoning, tp_tool, interrupted = transcript.inspect_last_assistant_turn(
                tp_path,
                sid,
                _path_verified=True,
            )
            has_tool_call = has_tool_call or tp_tool

    if interrupted or has_tool_call:
        return None

    visible = direct_text or tp_visible
    kind = ""
    reminder = ""
    turn_sig = ""
    user_off = -1
    tp_key_source = str(tp_path) if tp_path is not None else (tp_raw if isinstance(tp_raw, str) else "")
    not_fully_idle = payload.get("fullyIdle") is False
    if not visible and has_reasoning:
        kind = "empty_reply"
        reminder = EMPTY_REPLY_REMINDER
        if tp_path is not None:
            user_off = transcript.latest_user_turn_offset(tp_path, sid, _path_verified=True)
            if user_off >= 0:
                turn_sig = f"uoff_{user_off}"
    elif client == "antigravity" and visible:
        fence_balanced = visible.count("```") % 2 == 0
        quoted = visible.splitlines()[-1].lstrip().startswith(">")
        has_grill_me = False
        called_ask_q = False
        if tp_path is not None:
            has_grill_me, called_ask_q, user_off = transcript.inspect_agy_question_obligation(
                tp_path,
                sid,
                _path_verified=True,
            )
        if not quoted and fence_balanced and _TRAILING_COLON_RE.search(visible):
            kind = "trailing_colon"
            reminder = TRAILING_COLON_REMINDER
            if tp_path is not None and user_off >= 0:
                turn_sig = f"uoff_{user_off}"
        elif not not_fully_idle and has_grill_me and not called_ask_q:
            kind = "grill_me_missing_card"
            reminder = QUESTION_CARD_REMINDER
            if user_off >= 0:
                turn_sig = f"uoff_{user_off}"
        elif (
            not not_fully_idle
            and not called_ask_q
            and not quoted
            and fence_balanced
            and not _CARD_LINK_RE.search(visible[-260:])
            and _DANGLING_QUESTION_LEAD_RE.search(visible[-180:])
        ):
            kind = "dangling_question_lead"
            reminder = QUESTION_CARD_REMINDER
            if tp_path is not None and user_off >= 0:
                turn_sig = f"uoff_{user_off}"
        elif not not_fully_idle and not quoted and fence_balanced and _DANGLING_PLAN_EXIT_RE.search(visible[-400:]):
            kind = "dangling_plan_exit"
            reminder = PLAN_EXIT_REMINDER
            if tp_path is not None and user_off >= 0:
                turn_sig = f"uoff_{user_off}"

    if not kind:
        if visible and not not_fully_idle and state_dir is not None and tp_path is not None:
            try:
                with recovery.phase_anchor_lock(state_dir, sid, tp_key_source):
                    st = recovery.load_phase_anchor_state(state_dir, sid, tp_key_source)
                    prev_cursor = st.get("cursor") if isinstance(st.get("cursor"), dict) else None
                    act = transcript.inspect_turn_activity(
                        tp_path,
                        sid,
                        prev_cursor=prev_cursor,
                        _path_verified=True,
                    )
                    if (
                        act["turn_tool_steps"] >= recovery.STOP_RECONCILE_TOOL_THRESHOLD
                        and act["substantive_user_turns"] >= 2
                        and not act.get("checklist_in_progress", False)
                        and not act.get("turn_is_readonly_plan", False)
                        and not act.get("turn_launched_async_orchestration", False)
                        and (act.get("cursor_reset") or int(st.get("last_injected_user_turn", 0)) != act["user_turn_count"])
                    ):
                        phase_sig = f"phase_u{act['user_turn_count']}:{act.get('file_id')}:{act.get('last_user_digest')}"
                        if _claim_single_stop_nudge(
                            state_dir,
                            client,
                            sid,
                            phase_sig,
                            "phase_reconcile",
                            transcript_path=tp_key_source,
                        ):
                            cwd = Path(str(payload.get("cwd") or payload.get("workspace") or ".")).expanduser()
                            suppress_health = (
                                True
                                if client == "antigravity"
                                else bool(st.get("saturation_advisory_emitted", False))
                            )
                            if client != "antigravity" and act.get("cursor_reset") and not sid:
                                suppress_health = False
                            ledger = recovery.build_phase_reconcile_context(
                                cwd,
                                payload,
                                client=client,
                                state_dir=state_dir,
                                max_total_chars=1400,
                                _activity=act,
                                _suppress_health=suppress_health,
                                _submitted="",
                            )
                            if ledger:
                                if sid or tp_key_source:
                                    if act.get("cursor_reset"):
                                        st["last_checkpoint_step"] = -1
                                        st["last_plan_review_step"] = -1
                                        st["last_checklist_completed_seq"] = -1
                                        st["last_injected_tool_steps"] = 0
                                        if not sid:
                                            st["saturation_advisory_emitted"] = False
                                    if recovery.SESSION_HEALTH_MARKER in ledger:
                                        st["saturation_advisory_emitted"] = True
                                    st["last_injected_user_turn"] = act["user_turn_count"]
                                    st["cursor"] = recovery._cursor_snapshot(act)
                                    recovery.save_phase_anchor_state(state_dir, sid, st, tp_key_source)
                                return (
                                    "【user-guard 阶段收尾核对（本轮单次）】本轮已执行多步阶段性操作。"
                                    "结束前请逐条核对以下本会话用户历轮指令与约束是否有遗漏；"
                                    "若核对无漏项，请输出完整自包含的最终交付结论，勿仅回复简短确认句以免前序正文被界面折叠；"
                                    "若有漏项请立即补齐：\n\n" + ledger
                                )
            except (TimeoutError, OSError):
                return None
        return None

    if state_dir is not None:
        if not turn_sig:
            turn_sig = hashlib.sha256(f"{client}:{kind}:{tp_size}:{visible}".encode("utf-8")).hexdigest()[:16]
        if (
            client == "antigravity"
            and kind in ("trailing_colon", "grill_me_missing_card", "dangling_question_lead", "dangling_plan_exit")
            and user_off >= 0
            and not _claim_single_stop_nudge(
                state_dir,
                client,
                sid,
                f"uoff_{user_off}",
                "agy_reply_continue",
                transcript_path=tp_key_source,
            )
        ):
            return None
        if not _claim_single_stop_nudge(state_dir, client, sid, turn_sig, kind, transcript_path=tp_key_source):
            return None
    return reminder
