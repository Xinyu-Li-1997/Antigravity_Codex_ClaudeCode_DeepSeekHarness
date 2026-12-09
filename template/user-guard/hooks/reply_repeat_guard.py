# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""reply_repeat_guard.py - 纯空回复追回、测试防谎报与选择题漏弹卡拦截微内核 (user-guard)。

职责：
1. 纯空正文追回：拦截仅有内部思考 (thought) 而无可见正文输出的模型停机，单次提醒补充；
2. 修复“光说话不弹卡”Bug：尾段 <= 300 字符内出现明确选择题决策提问却未调用提问卡片工具时，
   单次拦截 Stop 并提示直接调用提问卡片工具发起选择题提问；
3. 单次记忆防死循环：同一输入轮次最多拦截 1 次，再次触发时安全放行；
4. R3.6 测试防谎报：拦截测试失败时的全套通过虚假宣称。
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

HOOKS_DIR = Path(__file__).resolve().parent
if str(HOOKS_DIR) not in sys.path:
    sys.path.insert(0, str(HOOKS_DIR))

import user_words

user_words.ensure_utf8_stdio()


def get_data_dirs() -> Tuple[Path, Path]:
    return user_words.resolve_data_dirs(HOOKS_DIR)

# 提问卡片工具名全集
QUESTION_CARD_TOOLS = frozenset({
    "ask_question",
    "AskUserQuestion",
    "request_user_input",
    "ask_user",
    "askUser",
})

# 尾段选择题提问判定模式（仅检测末尾 300 字符以内）
_CHOICE_ELICITATION_RE = re.compile(
    r"""(?:请选择|请拍板|请确认以下选项|请确认选项|请从以下选项中选择|选择以下方案|请选择下一步|请确认以下决策)[：:\s]""",
    re.IGNORECASE,
)

# 全套通过宣称特征（配合显式测试失败退出码做 R3.6 防谎报单次校验）
_ALL_PASS_CLAIM_RE = re.compile(
    r"""(?:全套通过|全部通过|100%\s*(?:绿灯|通过)|all\s+tests?\s+passed|0\s+failures?\s*(?:,|and|、)\s*0\s+errors?)""",
    re.IGNORECASE,
)


def _load_turn_state(state_file: Path) -> Dict[str, Any]:
    if state_file.is_file():
        try:
            data = json.loads(state_file.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {}


def _save_turn_state(state_file: Path, state: Dict[str, Any]) -> None:
    try:
        state_file.parent.mkdir(parents=True, exist_ok=True)
        state_file.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def handle_stop_repeat_guard(payload: Dict[str, Any]) -> Dict[str, Any]:
    """统一 Stop 门禁核验（支持 Antigravity / Claude / Codex 负载格式）。"""
    conv_id = str(payload.get("conversationId") or payload.get("session_id") or "default")
    turn_id = str(payload.get("turnId") or payload.get("turn_id") or payload.get("step_index") or "current")
    state_dir_str = str(payload.get("stateDir") or os.environ.get("PLUGIN_DATA") or os.environ.get("USER_GUARD_STATE_DIR") or "")
    state_dir = Path(state_dir_str) if state_dir_str else user_words.resolve_data_dirs(HOOKS_DIR)[0]
    state_file = state_dir / f"{conv_id}_turn_state.json"

    # 1. 提取助手可见正文与思考内容
    text = payload.get("latestAssistantText")
    if text is None:
        text = payload.get("response") or payload.get("text") or payload.get("content") or ""
    text_str = str(text or "").strip()

    if not text_str:
        tp_str = payload.get("transcriptPath") or payload.get("transcript_path")
        if tp_str and Path(tp_str).is_file():
            try:
                with open(tp_str, "r", encoding="utf-8", errors="replace") as f:
                    for line in f:
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            it = json.loads(line)
                            if isinstance(it, dict) and (it.get("source") == "MODEL" or it.get("type") in ("PLANNER_RESPONSE", "assistant", "model")):
                                c = it.get("content") or it.get("text")
                                if c:
                                    text_str = str(c).strip()
                        except Exception:
                            continue
            except OSError:
                pass

    thought = payload.get("thought") or payload.get("reasoning_content") or ""
    has_thought = bool(str(thought or "").strip())

    # 2. 空正文追回 (纯思考无可见文本)
    if not text_str and has_thought:
        reason = "【user-guard】检测到回复为空或仅有思考过程，未输出任何可见正文；请立即补充可见正文回复。"
        return {
            "decision": "block",
            "reason": reason,
            "systemMessage": reason,
        }

    # 2b. 长会话停机要求输出新对话提示词与 GOAL_CANCELLED
    state_dir_val = state_dir
    gf = state_dir_val / f"{conv_id}_handoff_gate.json"
    if gf.is_file():
        try:
            gdata = json.loads(gf.read_text(encoding="utf-8"))
            if gdata.get("phase") in ("freeze", "drain"):
                if not re.search(r"<!--\s*GOAL_CANCELLED\s*-->", text_str, re.IGNORECASE) or "新对话提示词" not in text_str:
                    return {
                        "decision": "continue",
                        "reason": "【user-guard】长会话停机前须输出【新对话提示词】及 <!-- GOAL_CANCELLED --> 注释标记。",
                    }
        except Exception:
            pass

    # 3. 提取已调用工具列表
    called_tools: Set[str] = set()
    raw_called = payload.get("calledToolsInTurn") or payload.get("tool_calls") or payload.get("tools_called") or []
    if isinstance(raw_called, list):
        for item in raw_called:
            if isinstance(item, str):
                called_tools.add(item)
            elif isinstance(item, dict):
                tname = item.get("name") or item.get("tool_name")
                if isinstance(tname, str):
                    called_tools.add(tname)

    # 4. R3.6 测试失败防谎报（当载荷携带明确测试失败标记/非零测试退出码，却宣称全部通过时单次拦截）
    last_test_failed = bool(payload.get("hasRecentTestFailure")) or (
        isinstance(payload.get("lastTestExitCode"), int) and int(payload["lastTestExitCode"]) != 0
    )
    if last_test_failed and _ALL_PASS_CLAIM_RE.search(text_str):
        turn_state = _load_turn_state(state_file) if state_file else {}
        prompt_str = str(payload.get("prompt") or payload.get("userPrompt") or payload.get("user_prompt") or "")
        prompt_hash = hashlib.sha256(prompt_str.encode("utf-8")).hexdigest()[:8] if prompt_str else "noprompt"
        turn_key = turn_id if turn_id != "current" else f"prompt_{prompt_hash}"
        if turn_state.get("r36_false_pass_blocked") != turn_key:
            if state_file:
                turn_state["r36_false_pass_blocked"] = turn_key
                _save_turn_state(state_file, turn_state)
            r36_msg = "【user-guard R3.6】检测到本轮存在未清零的测试失败退出码，严禁宣称全套通过；请如实披露失败项与退出码。"
            return {
                "decision": "block",
                "reason": r36_msg,
                "systemMessage": r36_msg,
            }

    # 5. 漏弹卡检测 (尾段 <= 300 字符决策提问 + 未调提问卡片工具)
    tail = text_str[-300:]
    if _CHOICE_ELICITATION_RE.search(tail):
        has_question_card = bool(called_tools & QUESTION_CARD_TOOLS)
        if not has_question_card:
            # 检查同一轮次是否已触发过漏弹卡拦截 (单次防死循环)
            turn_state = _load_turn_state(state_file) if state_file else {}
            prompt_str = str(payload.get("prompt") or payload.get("userPrompt") or payload.get("user_prompt") or "")
            prompt_hash = hashlib.sha256(prompt_str.encode("utf-8")).hexdigest()[:8] if prompt_str else "noprompt"
            turn_key = turn_id if turn_id != "current" else f"prompt_{prompt_hash}"
            if turn_state.get("missing_card_nudge_shown") == turn_key:
                # 本轮已拦截过 1 次，安全放行防止死循环
                return {"decision": "allow"}

            # 首次拦截并记录状态
            if state_file:
                turn_state["missing_card_nudge_shown"] = turn_key
                _save_turn_state(state_file, turn_state)

            nudge_msg = (
                "【user-guard】检测到回复末尾包含选项决策提问，但本轮未调用提问卡片工具（ask_question 等）；"
                "请直接调用宿主提问卡片工具发起选择题提问，无需堆砌长文说明。"
            )
            return {
                "decision": "block",
                "reason": nudge_msg,
                "systemMessage": nudge_msg,
            }

    return {"decision": "allow"}


def handle_claude_stop(
    payload: Dict[str, Any],
    state_dir: Path,
    log_dir: Path,
) -> Dict[str, Any]:
    """Claude Code 与 Codex 挂载 Stop 入口。"""
    res = handle_stop_repeat_guard({**payload, "stateDir": str(state_dir)})
    dec = res.get("decision")
    if dec in ("block", "deny"):
        reason = res.get("reason") or res.get("systemMessage") or ""
        return {
            "hookSpecificOutput": {
                "permissionDecision": "deny",
                "permissionDecisionReason": reason,
            },
            "systemMessage": reason,
        }
    return {}


handle_claude_stop_repeat_guard = handle_claude_stop


def clear_native_pending_empty(
    payload: Dict[str, Any],
    state_dir: Path,
    log_dir: Path,
    client: str,
) -> None:
    """清理已记录的空回复与轮次缓存。"""
    sid = str(payload.get("session_id") or payload.get("conversationId") or "")
    if sid and state_dir:
        st_file = state_dir / f"{sid}_turn_state.json"
        if st_file.is_file():
            try:
                st_file.unlink()
            except OSError:
                pass


def check_native_pending_empty(
    payload: Dict[str, Any],
    state_dir: Path,
    log_dir: Path,
    client: str,
    before_model: bool = True,
) -> str:
    """检查是否有未决的空回复待重试。"""
    return ""
