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
    "ask_followup_question",
    "AskFollowupQuestion",
    "request_user_decision",
})

# 尾段选择题提问判定模式（精准模式：覆盖显式拍板词、冒号悬空引出决策题与多选项选择追问，仅检测末尾 350 字符）
_CHOICE_ELICITATION_RE = re.compile(
    r"""(?:请选择|请拍板|请确认以下(?:选项|决策|方案|问题)|请确认选项|请从以下选项中选择|选择以下方案|请选择下一步)(?:[：:\s？?。]|$)""",
    re.IGNORECASE,
)
_DANGLING_CARD_INTRO_RE = re.compile(
    r"""(?:(?:请拍板|请选择|请确认)[^\n]{0,60}|(?:确认|回答|对齐|弹出|选择|拍板)[^。\n]{0,40}(?:决策点|决策项|问题|选项|方案|第\s*\d+\s*(?:[/／]\d+\s*)?题)|(?:/grill-me|访谈|逐题)[^\n]{0,40}(?:第\s*\d+\s*(?:[/／]\d+\s*)?题|第一个问题|第一个决策点))[^\n]{0,24}[：:]\s*$""",
    re.IGNORECASE,
)
_MULTI_OPTION_LINE_RE = re.compile(
    r"""^\s*(?:[1-6A-F][\.\)、]|[-*]\s*(?:方案|选项)\s*[一二三四1-6A-F])""",
    re.IGNORECASE | re.MULTILINE,
)
_MULTI_OPTION_ASK_RE = re.compile(
    r"""(?:选哪|哪一(?:种|个|套|项|档)|采用哪|按哪种|倾向哪)""",
    re.IGNORECASE,
)


def _has_missing_card_elicitation(text_str: str) -> bool:
    """判定回复末尾是否出现明确的选择题/决策卡引出却漏调提问卡工具（放行普通单句礼貌结语）。"""
    tail = (text_str or "")[-350:].strip()
    if not tail:
        return False
    if _CHOICE_ELICITATION_RE.search(tail):
        return True
    non_empty_lines = [ln.strip() for ln in tail.splitlines() if ln.strip()]
    if non_empty_lines and _DANGLING_CARD_INTRO_RE.search(non_empty_lines[-1]):
        return True
    if len(_MULTI_OPTION_LINE_RE.findall(tail)) >= 2 and _MULTI_OPTION_ASK_RE.search(tail):
        return True
    return False

# 全套通过宣称特征（配合显式测试失败退出码做 R3.6 防谎报单次校验）
_ALL_PASS_CLAIM_RE = re.compile(
    r"""(?:全套通过|全部通过|100%\s*(?:绿灯|通过)|all\s+tests?\s+passed|0\s+failures?\s*(?:,|and|、)\s*0\s+errors?)""",
    re.IGNORECASE,
)


def extract_transcript_content_blocks(
    transcript_path: Path,
) -> Tuple[str, bool, List[str]]:
    """深度解析 JSONL 转录文件中的 nested message content 块。

    兼容 Claude Code 与 Codex 真机 transcript 数据结构：
    - 遍历 content 块列表提取 text_str、has_thought 与 called_tools；
    - 避免漏弹卡误判与纯思考停机漏测。

    Returns:
        (text_str, has_thought, called_tools)
        - text_str: 拼接提取的可见纯文本正文
        - has_thought: 是否存在思考过程块 (type="thinking" 或 reasoning 字段)
        - called_tools: 本轮已调用的工具名称列表 (如 "AskUserQuestion")
    """
    p = Path(transcript_path) if isinstance(transcript_path, (str, Path)) else None
    if not p or not p.is_file():
        return "", False, []

    lines_data: List[Dict[str, Any]] = []
    try:
        with open(p, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                    if isinstance(obj, dict):
                        lines_data.append(obj)
                except Exception:
                    continue
    except OSError:
        return "", False, []

    if not lines_data:
        return "", False, []

    # 确定本轮切片：定位最后一个用户输入索引（兼容 Claude/Codex 与 Antigravity USER_INPUT / userInput）
    last_user_idx = -1
    for idx, item in enumerate(lines_data):
        role = str(item.get("role") or item.get("type") or "").lower()
        if role in ("user", "human", "user_input", "cortex_step_type_user_input") or isinstance(item.get("userInput"), dict):
            last_user_idx = idx
            continue
        msg = item.get("message")
        if isinstance(msg, dict) and str(msg.get("role") or "").lower() in ("user", "human"):
            last_user_idx = idx
            continue
        payload_obj = item.get("payload")
        if isinstance(payload_obj, dict) and str(payload_obj.get("role") or "").lower() in ("user", "human"):
            last_user_idx = idx
            continue

    turn_items = lines_data[last_user_idx + 1:] if last_user_idx >= 0 else lines_data

    text_parts: List[str] = []
    has_thought = False
    called_tools: List[str] = []
    q_tools_lower = {q.lower() for q in QUESTION_CARD_TOOLS}

    def _record_tool(name: Any) -> None:
        if isinstance(name, str) and name.strip() and name.strip() not in called_tools:
            called_tools.append(name.strip())

    for item in turn_items:
        # 0. Antigravity CORTEX_STEP_TYPE_* / askQuestion / plannerResponse / toolCall 步骤识别
        itype_low = str(item.get("type") or "").strip().lower()
        if itype_low.startswith("cortex_step_type_"):
            step_tool = itype_low[len("cortex_step_type_"):]
            if step_tool and step_tool not in ("user_input", "planner_response", "model_response", "system_message", "error"):
                _record_tool(step_tool)
        elif itype_low in q_tools_lower:
            _record_tool(itype_low)

        if isinstance(item.get("askQuestion"), dict):
            _record_tool("ask_question")
        if isinstance(item.get("toolCall"), dict):
            tc = item["toolCall"]
            _record_tool(tc.get("name") or tc.get("toolName") or tc.get("tool_name"))
        if isinstance(item.get("plannerResponse"), dict):
            pr = item["plannerResponse"]
            if (pr.get("thinking") and str(pr["thinking"]).strip()) or (pr.get("thought") and str(pr["thought"]).strip()):
                has_thought = True
            pr_resp = pr.get("response") or pr.get("text")
            if isinstance(pr_resp, str) and pr_resp.strip():
                text_parts.append(pr_resp.strip())
            if isinstance(pr.get("toolCalls"), list):
                for pr_tc in pr["toolCalls"]:
                    if isinstance(pr_tc, dict):
                        _record_tool(pr_tc.get("name") or pr_tc.get("toolName") or pr_tc.get("tool_name"))

        # 1. 顶层思考字段
        for th_key in ("thought", "reasoning_content", "reasoning", "thinking"):
            th_val = item.get(th_key)
            if th_val and str(th_val).strip():
                has_thought = True
                break

        # 2. 顶层工具调用
        raw_tools = (
            item.get("calledToolsInTurn")
            or item.get("tool_calls")
            or item.get("toolCalls")
            or item.get("tools_called")
            or []
        )
        if isinstance(raw_tools, list):
            for t_item in raw_tools:
                if isinstance(t_item, str):
                    _record_tool(t_item)
                elif isinstance(t_item, dict):
                    tname = t_item.get("name") or t_item.get("tool_name")
                    if not tname and isinstance(t_item.get("function"), dict):
                        tname = t_item["function"].get("name")
                    _record_tool(tname)

        if str(item.get("type") or "").lower() in ("tool_use", "tool_call"):
            _record_tool(item.get("name") or item.get("tool_name"))

        # 3. 提取消息主体
        containers: List[Dict[str, Any]] = [item]
        for nested_key in ("message", "payload"):
            nested_val = item.get(nested_key)
            if isinstance(nested_val, dict):
                containers.append(nested_val)

        for container in containers:
            for th_key in ("thought", "reasoning_content", "reasoning", "thinking"):
                th_val = container.get(th_key)
                if th_val and str(th_val).strip():
                    has_thought = True

            c = container.get("content")
            if c is None and container is item:
                c = container.get("text")

            if isinstance(c, list):
                for block in c:
                    if isinstance(block, dict):
                        btype = str(block.get("type") or "").lower()
                        if btype == "text" or ("text" in block and not block.get("type")):
                            txt = block.get("text") or block.get("content") or ""
                            if isinstance(txt, str) and txt.strip():
                                text_parts.append(txt.strip())
                        elif btype in ("thinking", "thought", "reasoning") or block.get("thinking") or block.get("thought"):
                            has_thought = True
                        elif btype in ("tool_use", "tool_call", "function"):
                            tname = block.get("name") or block.get("tool_name")
                            if not tname and isinstance(block.get("function"), dict):
                                tname = block["function"].get("name")
                            _record_tool(tname)
                        else:
                            # 容错提取其他块中的 text / thinking
                            if "text" in block and isinstance(block["text"], str) and block["text"].strip():
                                text_parts.append(block["text"].strip())
                            if "thinking" in block or "thought" in block:
                                has_thought = True
                    elif isinstance(block, str) and block.strip():
                        text_parts.append(block.strip())
            elif isinstance(c, str) and c.strip():
                # 仅助手/模型内容追加至 text_parts
                crole = str(container.get("role") or item.get("role") or item.get("type") or "").lower()
                if crole in ("assistant", "model", "planner_response", "model_response", ""):
                    text_parts.append(c.strip())

    text_str = "\n\n".join(text_parts).strip()
    return text_str, has_thought, called_tools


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

    prompt_str = str(
        payload.get("prompt")
        or payload.get("userPrompt")
        or payload.get("user_prompt")
        or payload.get("lastUserInput")
        or ""
    )
    prompt_hash = hashlib.sha256(prompt_str.encode("utf-8")).hexdigest()[:8] if prompt_str else "noprompt"
    turn_key = turn_id if turn_id != "current" else f"prompt_{prompt_hash}"
    is_hook_continuation = bool(payload.get("stop_hook_active") or payload.get("continuationActive"))

    # 1. 提取助手可见正文、思考内容与已调用工具
    text = payload.get("latestAssistantText")
    if text is None:
        text = payload.get("response") or payload.get("text") or payload.get("content") or ""
    text_str = str(text or "").strip()

    thought = payload.get("thought") or payload.get("reasoning_content") or ""
    has_thought = bool(str(thought or "").strip())

    called_tools: Set[str] = set()
    raw_called = payload.get("calledToolsInTurn") or payload.get("tool_calls") or payload.get("tools_called") or []
    if isinstance(raw_called, list):
        for item in raw_called:
            if isinstance(item, str):
                called_tools.add(item)
            elif isinstance(item, dict):
                tname = item.get("name") or item.get("tool_name")
                if not tname and isinstance(item.get("function"), dict):
                    tname = item["function"].get("name")
                if isinstance(tname, str):
                    called_tools.add(tname)

    # 深度解析 transcriptPath / transcript_path 嵌套块（如 Claude Code / Codex 真机 JSONL）
    tp_str = payload.get("transcriptPath") or payload.get("transcript_path")
    if tp_str and Path(tp_str).is_file():
        tp_text, tp_thought, tp_tools = extract_transcript_content_blocks(Path(tp_str))
        if not text_str and tp_text:
            text_str = tp_text
        if tp_thought:
            has_thought = True
        for t in tp_tools:
            called_tools.add(t)

    # 2. 空正文追回 (纯思考无可见文本，检查 stop_hook_active / continuationActive 与单轮记忆防死循环)
    if not text_str and has_thought:
        if is_hook_continuation:
            return {"decision": "allow"}

        turn_state = _load_turn_state(state_file) if state_file else {}
        if turn_state.get("empty_body_nudge_shown") == turn_key:
            return {"decision": "allow"}

        if state_file:
            turn_state["empty_body_nudge_shown"] = turn_key
            _save_turn_state(state_file, turn_state)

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

    # 4. R3.6 测试失败防谎报（当载荷携带明确测试失败标记/非零测试退出码，却宣称全部通过时单次拦截）
    last_test_failed = bool(payload.get("hasRecentTestFailure")) or (
        isinstance(payload.get("lastTestExitCode"), int) and int(payload["lastTestExitCode"]) != 0
    )
    if last_test_failed and _ALL_PASS_CLAIM_RE.search(text_str):
        if is_hook_continuation:
            return {"decision": "allow"}
        turn_state = _load_turn_state(state_file) if state_file else {}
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

    # 5. 漏弹卡检测 (尾段精准模式决策提问/冒号引出 + 未调提问卡片工具)
    if _has_missing_card_elicitation(text_str):
        has_question_card = any(
            t.lower() in {q.lower() for q in QUESTION_CARD_TOOLS} for t in called_tools
        )
        if not has_question_card:
            if is_hook_continuation:
                return {"decision": "allow"}
            # 检查同一轮次是否已触发过漏弹卡拦截 (单次防死循环)
            turn_state = _load_turn_state(state_file) if state_file else {}
            if turn_state.get("missing_card_nudge_shown") == turn_key:
                # 本轮已拦截过 1 次，安全放行防止死循环
                return {"decision": "allow"}

            # 首次拦截并记录状态
            if state_file:
                turn_state["missing_card_nudge_shown"] = turn_key
                _save_turn_state(state_file, turn_state)

            nudge_msg = (
                "【user-guard】检测到回复末尾包含选项决策或提问引出语，但本轮未调用提问卡片工具（ask_question 等）；"
                "请立即调用宿主提问卡片工具弹出选择题，无需重复输出前文。"
            )
            return {
                "decision": "block",
                "reason": nudge_msg,
                "systemMessage": nudge_msg,
            }

    return {"decision": "allow"}


_AGY_NON_CONTINUABLE_STOP_REASONS = frozenset({
    "USER_CANCELED",
    "ERROR",
    "MAX_INVOCATIONS",
    "MAX_FORCED_INVOCATIONS",
    "MAX_TOKEN_BUDGET_EXCEEDED",
    "TERMINAL_CUSTOM_HOOK",
})


def handle_antigravity_stop(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Antigravity 原生 Stop 钩子出口：严格遵守官方 protojson 双键契约（仅允许 decision 与 reason）。

    官方 hooks.md 规范：
    - 阻止停机并重入执行循环必须返回 {"decision": "continue", "reason": "..."}；
    - 允许正常停机返回 {"decision": "allow"}；
    - 严禁附带 systemMessage 等未定义 protojson 字段，否则宿主反序列化失败将 fail-open 静默放行。
    """
    term_reason = str(payload.get("terminationReason") or "").strip().upper()
    if term_reason in _AGY_NON_CONTINUABLE_STOP_REASONS:
        return {"decision": "allow"}
    res = handle_stop_repeat_guard(payload)
    dec = str(res.get("decision") or "allow").strip().lower()
    if dec in ("block", "deny", "continue"):
        reason = str(res.get("reason") or res.get("systemMessage") or "").strip()
        return {"decision": "continue", "reason": reason} if reason else {"decision": "continue"}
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
            "decision": "block",
            "reason": reason,
            "systemMessage": reason,
            "hookSpecificOutput": {
                "permissionDecision": "deny",
                "permissionDecisionReason": reason,
            },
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
