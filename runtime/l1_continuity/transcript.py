# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""三端（Antigravity、Codex、Claude Code）连续性钩子会话转录与 Codex 只读 SQLite 快照解析（不依赖云盘历史模块）。"""

from __future__ import annotations

import collections
import contextlib
import hashlib
import json
import ntpath
import os
import re
import stat
import sys
from pathlib import Path
from typing import Any, Iterator

sys.dont_write_bytecode = True

try:
    from runtime.l0_core import core
except ModuleNotFoundError as _exc:
    if not (_exc.name == "runtime" or (_exc.name or "").startswith("runtime.")):
        raise
    from _lib import core  # type: ignore[no-redef]

_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
_WIN_RESERVED_SESSION_STEMS = frozenset({
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"{p}{n}" for p in ("COM", "LPT") for n in (*"0123456789", "\u00b9", "\u00b2", "\u00b3")),
})
_AGY_SYSTEM_WRAPPER_RE = re.compile(
    r"The following is a\s*<SYSTEM_MESSAGE>\s*not actually sent by the user\.[^\n]*\n*"
    r"(?:<SYSTEM_MESSAGE\b[^>]*>.*?(?:</SYSTEM_MESSAGE\s*>|\Z))?",
    re.I | re.S,
)
_AGY_SYSTEM_PREFIX_RE = re.compile(
    r"^The following is a\s+not actually sent by the user\.\s*"
    r"It is provided by the system as important information to pay attention to\.?\s*$",
    re.I | re.S,
)
_HOST_BLOCK_RE = re.compile(
    r"""(?!(?<=["'“‘\x60])<[^>\n]*>["'”’\x60])"""
    r"<(think|thinking|analysis|reasoning|ide_opened_file|ide_selection|ide_diagnostics|"
    r"local-command-(?:stdout|stderr|caveat)|system-reminder|task-notification|"
    r"codex_internal_context|turn_aborted|developer_instructions|ADDITIONAL_METADATA|"
    r"USER_SETTINGS_CHANGE|SYSTEM_MESSAGE|environment_context|permissions instructions|"
    r"collaboration_mode|app-context|subagent_notification)\b[^>]*>.*?(?:(</\1\s*>)|\Z)",
    re.I | re.S,
)
_SKILL_BLOCK_RE = re.compile(
    r"(?m)^[ \t]*<skill\b[^>]*>(?:\s*<(?:name|path)\b[\s\S]*?(?:</skill\s*>|\Z)|[\s\S]*?</skill\s*>)",
    re.I,
)
_CODEX_QUESTION_REPLY_RE = re.compile(
    r"(?m)^[ \t]*<send_user_message_question_reply>\s*([\s\S]*?)\s*</send_user_message_question_reply>[ \t]*$",
    re.I,
)
_USER_REQ_ENVELOPE_RE = re.compile(r"\A\s*<USER_REQUEST>([\s\S]*)</USER_REQUEST>\s*\Z", re.I)
_USER_REQ_SPLIT_RE = re.compile(r"\A([\s\S]*?)<USER_REQUEST>([\s\S]*)</USER_REQUEST>([\s\S]*)\Z", re.I)
_USER_REQ_TAG_RE = re.compile(r"<(/?)USER_REQUEST\b[^>]*>", re.I)
_LOW_SIGNAL_PING_RE = re.compile(
    r"^(?:继续|好|好的|可以|行|收到|没卡死吧|在吗|嗯|ok|yes|go|continue)[!！?？。，,\s]*$",
    re.I,
)
_FENCED_BLOCK_RE = re.compile(r"```[^\n]*\n[\s\S]*?```")
_CN_QUOTE_BLOCK_RE = re.compile(r"“([^”]{280,})”")
_EN_QUOTE_BLOCK_RE = re.compile(r'"([^"\n]{280,})"')
_INTERRUPTED_STATUSES = frozenset({
    "aborted", "canceled", "cancelled", "user_canceled", "user_cancelled",
    "interrupted", "failed", "error", "max_tokens", "max_token_budget_exceeded",
    "length", "running", "in_progress", "streaming", "tool_use", "tool_calls",
})
_GRILL_ME_END_RE = re.compile(
    r"(?:(?<!不要)(?<!别)(?<!勿)结束访谈"
    r"|不用再问|无需提问|无需再问|不用问了"
    r"|(?<!不要)(?<!别)(?<!勿)(?:直接出方案|直接执行|开始执行|开始实施"
    r"|(?:启动|开启)\s*(?:swarm|工作流|执行)"
    r"|按(?:此|上述|照)?(?:方案|计划)(?:执行|推进|启动|实施)))",
    re.I,
)
_DELEGATED_AGY_MSG_RE = re.compile(
    r"\[Message\]\s+timestamp=\S+\s+sender=[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}\b"
)
_REACTIVE_WAKEUP_RE = re.compile(r"\[Message\]\s+timestamp=\S+")
_AGENT_RECEIPT_RE = re.compile(r"\A\s*\[Message\][^\n]*?\bsender=\S+[^\n]*?\bcontent=", re.I)
_AGY_OBLIGATION_TAIL_BYTES = 524288
_SQLITE_MAX_BYTES = 256 * 1024 * 1024
_ZSTD_MAX_DECOMPRESSED_BYTES = 128 * 1024 * 1024
_CODEX_THREAD_SCOPED_TAGS = frozenset({
    "token_usage_record",
    "turn_context",
    "world_state",
    "compacted",
    "inter_agent_communication_metadata",
})


def valid_session_id(session_id: Any) -> bool:
    if not isinstance(session_id, str):
        return False
    sid = session_id.strip()
    if not sid or ".." in sid or sid.endswith(".") or not _SESSION_ID_RE.fullmatch(sid):
        return False
    stem = sid.split(".", 1)[0].upper()
    if stem in _WIN_RESERVED_SESSION_STEMS:
        return False
    isreserved = getattr(ntpath, "isreserved", None)
    if isreserved and isreserved(sid):
        return False
    return True


def safe_session_key(session_id: Any, transcript_path: Any = "") -> str:
    """将任意会话标识规范化为安全文件名键；缺省会话标识时按转录路径取摘要以避免碰撞。"""
    sid = str(session_id or "").strip()
    if valid_session_id(sid):
        return sid
    if sid:
        return hashlib.sha256(sid.encode("utf-8")).hexdigest()[:16]
    tp = str(transcript_path or "").strip()
    if tp:
        norm_tp = os.path.normcase(os.path.normpath(str(core.strip_win_extended_drive(Path(tp)))))
        return "tp_" + hashlib.sha256(norm_tp.encode("utf-8", errors="replace")).hexdigest()[:16]
    return "default"


def is_low_signal_ping(text: str) -> bool:
    """仅识别极短的状态确认或续行短句（不超过 12 字），不误判含实质要求或提问卡答复的发言。"""
    s = (text or "").strip()
    return bool(s) and len(s) <= 12 and bool(_LOW_SIGNAL_PING_RE.match(s))


def condense_user_instruction(text: str, quote_threshold: int = 280) -> str:
    """仅折叠用户消息内部的超长代码块与转贴引文，完整保留用户本人的外围指令与约束句。"""
    if not isinstance(text, str):
        return ""
    out = text.strip()
    if not out:
        return ""

    def _fold_fence(match: re.Match[str]) -> str:
        body = match.group(0)
        if len(body) <= quote_threshold:
            return body
        return f"[代码块 {len(body)} 字已折叠]"

    def _fold_cn_quote(match: re.Match[str]) -> str:
        inner = match.group(1)
        if len(inner) <= quote_threshold:
            return match.group(0)
        return f"“{inner[:40]} …[转贴 {len(inner)} 字已折叠]… {inner[-30:]}”"

    def _fold_en_quote(match: re.Match[str]) -> str:
        inner = match.group(1)
        if len(inner) <= quote_threshold:
            return match.group(0)
        return f'"{inner[:40]} …[转贴 {len(inner)} 字已折叠]… {inner[-30:]}"'

    cn_re = _CN_QUOTE_BLOCK_RE if quote_threshold == 280 else re.compile(rf"“([^”]{{{max(1, quote_threshold)},}})”")
    en_re = _EN_QUOTE_BLOCK_RE if quote_threshold == 280 else re.compile(rf'"([^"\n]{{{max(1, quote_threshold)},}})"')
    out = _FENCED_BLOCK_RE.sub(_fold_fence, out)
    out = cn_re.sub(_fold_cn_quote, out)
    out = en_re.sub(_fold_en_quote, out)
    return out


def is_delegated_agy_transcript(path: Path | None) -> bool:
    """以 4KB 有界首行读取判定 Antigravity 转录是否为系统委托子会话（如原生协作工作节点或工作流子代理）。"""
    if path is None:
        return False
    clean = core.strip_win_extended_drive(path)
    if ".." in clean.parts:
        return False
    target = clean.expanduser().absolute()
    if not core.is_safe_local_path(target):
        return False
    fs_target = core.win_fs_path(target)
    try:
        st = fs_target.lstat()
        if not stat.S_ISREG(st.st_mode):
            return False
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        with os.fdopen(os.open(fs_target, flags), "rb") as fp:
            if not os.path.samestat(os.fstat(fp.fileno()), st):
                return False
            line = fp.readline(4097)
            if not line:
                return False
            if len(line) > 4096:
                if b"[Message]" not in line and b"SYSTEM_MESSAGE" not in line and b"system_message" not in line:
                    return False
                rest = fp.readline(core.CODEX_META_HEAD_BYTES - len(line) + 1)
                line += rest
                if len(line) > core.CODEX_META_HEAD_BYTES:
                    return False
    except OSError:
        return False
    try:
        row = json.loads(line.decode("utf-8", errors="replace"))
    except (ValueError, RecursionError):
        return False
    if not isinstance(row, dict):
        return False
    if row.get("step_index", 0) not in (0, "0"):
        return False
    kind_u = str(row.get("type") or "").strip().upper()
    if kind_u not in ("SYSTEM_MESSAGE", "CORTEX_STEP_TYPE_SYSTEM_MESSAGE"):
        return False
    content = _all_raw_text(row.get("content") or row.get("message") or row.get("text"))
    return bool(_DELEGATED_AGY_MSG_RE.search(content))


def _is_reactive_wakeup_row(row: dict[str, Any]) -> bool:
    """判定转录记录是否为 Antigravity 异步看板或后台任务完成的 SYSTEM_MESSAGE 唤醒边界。"""
    kind_u = str(row.get("type") or "").strip().upper()
    if kind_u not in ("SYSTEM_MESSAGE", "CORTEX_STEP_TYPE_SYSTEM_MESSAGE"):
        return False
    content = _all_raw_text(row.get("content") or row.get("message") or row.get("text"))
    return bool(_REACTIVE_WAKEUP_RE.search(content))


def is_subagent_payload(payload: dict[str, Any]) -> bool:
    path_raw = str(payload.get("transcript_path") or payload.get("transcriptPath") or payload.get("transcript") or "").strip()
    source = payload.get("source")
    conv_id = str(payload.get("conversationId") or "").strip()
    root_id = str(payload.get("rootConversationId") or "").strip()
    if conv_id and root_id and conv_id != root_id:
        return True
    if (
        payload.get("agent_id")
        or payload.get("agentId")
        or payload.get("parentConversationId")
        or payload.get("workflowId")
        or payload.get("swarmId")
        or payload.get("isSidechain")
        or (isinstance(source, dict) and bool(source.get("subagent")))
        or "subagents" in re.split(r"[\\/]", path_raw.casefold())
    ):
        return True
    if path_raw:
        return is_delegated_agy_transcript(Path(path_raw))
    return False


def _is_single_user_request_envelope(inner: str) -> bool:
    depth = 0
    min_depth = 0
    for m in _USER_REQ_TAG_RE.finditer(inner):
        depth += -1 if m.group(1) else 1
        if depth < min_depth:
            min_depth = depth
    return not (min_depth < 0 and depth == 0)


def _strip_host_block(match: re.Match[str]) -> str:
    if match[1].casefold() == "system_message" and not match[2]:
        start = match.string.rfind("\n", 0, match.start()) + 1
        prefix = match.string[start:match.start()]
        if prefix.strip() and not _CARD_LABEL_RE.fullmatch(prefix):
            return match[0]
    return ""


def _format_codex_question_reply(match: re.Match[str]) -> str:
    inner = match.group(1).strip()
    if not inner:
        return ""
    try:
        parsed = json.loads(inner)
    except (ValueError, RecursionError):
        return inner
    items = [parsed] if isinstance(parsed, dict) else (parsed if isinstance(parsed, list) else [])
    lines: list[str] = []
    for idx, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            continue
        question = str(item.get("question") or item.get("header") or item.get("prompt") or "").strip()
        raw_ans = item.get("answer") if "answer" in item else item.get("answers")
        if isinstance(raw_ans, list):
            answer = "；".join(str(x).strip() for x in raw_ans if str(x).strip())
        else:
            answer = str(raw_ans if raw_ans is not None else "").strip()
        if not answer:
            continue
        if question:
            lines.append(f"Q{idx}: {question}\nA{idx}: {answer}")
        else:
            lines.append(f"A{idx}: {answer}")
    return "\n".join(lines) if lines else ""


def clean_user_text(raw: Any) -> str:
    """提取真实用户输入文本，剥离宿主注入的系统上下文、技能块与提问答复信封。"""
    if not isinstance(raw, str):
        return ""
    text = raw.replace("\r\n", "\n").replace("\r", "\n")
    text = _AGY_SYSTEM_WRAPPER_RE.sub("", text)
    text = _SKILL_BLOCK_RE.sub("", text)
    text = _HOST_BLOCK_RE.sub(_strip_host_block, text).strip()
    m = _USER_REQ_ENVELOPE_RE.match(text)
    if m and _is_single_user_request_envelope(m.group(1)):
        inner = _SKILL_BLOCK_RE.sub("", m.group(1))
        text = _HOST_BLOCK_RE.sub(_strip_host_block, inner).strip()
    text = _CODEX_QUESTION_REPLY_RE.sub(_format_codex_question_reply, text).strip()
    if not text or _AGY_SYSTEM_PREFIX_RE.fullmatch(text) or _AGENT_RECEIPT_RE.match(text):
        return ""
    if text.startswith(("# AGENTS.md instructions", "<!-- user-guard:managed:start -->", "Side conversation boundary.")):
        return ""
    return text


def _blocks_to_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    parts: list[str] = []
    for item in content:
        if isinstance(item, str):
            parts.append(item)
        elif isinstance(item, dict):
            if item.get("thought") or item.get("hidden") or item.get("isHidden"):
                continue
            kind = str(item.get("type") or "text").lower()
            if kind in ("text", "input_text", "output_text") and isinstance(item.get("text"), str):
                parts.append(item["text"])
    return "\n".join(parts)


def _message_records(row: dict[str, Any]):
    """仅检查消息信封和宿主元数据，不进入工具参数、附件或回执正文。"""
    for obj in (row, row.get("payload"), row.get("message"), row.get("userInput"), row.get("plannerResponse")):
        if isinstance(obj, dict):
            yield obj
            for key in ("metadata", "internal_chat_message_metadata_passthrough"):
                if isinstance(obj.get(key), dict):
                    yield obj[key]
                    nested = obj[key].get("internal_chat_message_metadata_passthrough")
                    if key == "metadata" and isinstance(nested, dict):
                        yield nested


def _hidden_or_delegated(obj: dict[str, Any]) -> bool:
    source = obj.get("source")
    return (
        any(
            obj.get(k)
            for k in (
                "isMeta", "isSidechain", "isCompactSummary", "hidden", "isHidden",
                "agent_id", "agentId", "parentConversationId", "workflowId", "swarmId",
            )
        )
        or (isinstance(source, dict) and source.get("subagent") not in (None, False, ""))
        or str(obj.get("visible")).strip().casefold() in {"0", "false", "off", "no"}
        or str(obj.get("visibility")).strip().casefold() in {"hidden", "internal", "private"}
        or str(obj.get("channel")).strip().casefold() in {"analysis", "thinking", "reasoning", "internal"}
        or str(obj.get("thought")).strip().casefold() in {"true", "1"}
    )


def _user_origin(obj: dict[str, Any]) -> bool:
    if _hidden_or_delegated(obj) or str(obj.get("role") or "").strip().casefold() not in ("", "user", "human"):
        return False
    if any(k in obj for k in ("functionCall", "toolResult", "tool_result", "toolResponse", "tool_response")):
        return False
    excluded = {
        "agent", "subagent", "assistant", "model", "system", "developer", "tool", "hook",
        "reasoning", "thinking", "analysis", "system_message", "tool_result", "output_text",
        "tool_response", "tool_call", "function_call_output", "custom_tool_call_output",
        "planner_response", "model_response", "generic", "server_tool_result", "agent_message",
        "agentmessage", "agent_reasoning", "agentreasoning", "commandexecution", "mcptoolcall",
        "subagentactivity",
    }
    for key in ("source", "author", "type", "sender"):
        value = obj.get(key)
        values = (value.get("type"), value.get("role")) if isinstance(value, dict) else (value,)
        if any(str(v or "").strip().casefold().removeprefix("cortex_step_type_") in excluded for v in values):
            return False
    return True


def _user_body(raw: Any, row: dict[str, Any], session_id: str | frozenset[str] = "") -> str:
    """按原位置核对分块来源（含 Codex content_item_metadata.provenance 与 content_item_kinds）。"""
    sid = _declared_session(row)
    if sid is None or not _same_session(row, session_id):
        return ""
    sub_scope: str | frozenset[str] = (
        session_id if (session_id and not isinstance(session_id, str)) else (sid or session_id)
    )
    origins: list[list[Any]] = []
    kind_lists: list[list[Any]] = []
    for obj in _message_records(row):
        if not _user_origin(obj):
            return ""
        if "content_item_metadata" in obj:
            entries = obj["content_item_metadata"]
            if not isinstance(raw, list) or not isinstance(entries, list) or len(raw) != len(entries):
                return ""
            origins.append(entries)
        if "content_item_kinds" in obj:
            kinds = obj["content_item_kinds"]
            if isinstance(raw, list) and isinstance(kinds, list) and len(raw) == len(kinds):
                kind_lists.append(kinds)
    parts: list[str] = []
    for i, block in enumerate(raw if isinstance(raw, list) else [raw]):
        if isinstance(block, dict):
            if (
                block.get("type") not in (None, "input_text", "text")
                or block.get("thought")
                or not _same_session(block, sub_scope)
                or not all(_user_origin(obj) for obj in _message_records(block))
            ):
                continue
            block = block.get("text", block.get("content"))
        if not isinstance(block, str):
            continue
        if any(not str(kinds[i] or "").startswith("user") for kinds in kind_lists):
            continue
        for entries in origins:
            entry = entries[i]
            origin = entry.get("provenance") if isinstance(entry, dict) else None
            if (
                not isinstance(origin, dict)
                or origin.get("type") != "user"
                or not all(
                    _same_session(item, sub_scope) and all(_user_origin(obj) for obj in _message_records(item))
                    for item in (entry, origin)
                )
            ):
                break
        else:
            parts.append(block)
    return "\n".join(parts)


def submitted_user_text(payload: dict[str, Any]) -> str:
    """从 UserPromptSubmit 或 PreInvocation(invocationNum==0) 钩子载荷提取当前轮次用户输入。"""
    for ui in (payload.get("userInput"), payload.get("message")):
        if isinstance(ui, dict):
            raw = ui.get("items") or ui.get("content") or ui.get("text") or ui.get("prompt")
            return clean_user_text(_user_body(raw, payload))
    for key in ("prompt", "user_prompt", "userPrompt", "message", "text", "lastUserInput"):
        val = payload.get(key)
        if isinstance(val, (str, list)) and val:
            cleaned = clean_user_text(_user_body(val, payload))
            if cleaned:
                return cleaned
    return ""


_AUXILIARY_STEP_TYPES = frozenset({
    "checkpoint",
    "cortex_step_type_checkpoint",
    "system_message",
    "cortex_step_type_system_message",
})


def _is_auxiliary_row(row: dict[str, Any], *, include_host_steps: bool = True) -> bool:
    """判定转录记录是否为旁路子链、压缩摘要或非对话宿主步骤。"""
    if any(_hidden_or_delegated(obj) for obj in _message_records(row)):
        return True
    kind = str(row.get("type") or "").strip().casefold()
    if kind.startswith("api-request"):
        return True
    if include_host_steps and kind in _AUXILIARY_STEP_TYPES:
        return True
    return False


_QUESTION_CARD_NAMES = frozenset({
    "ask_question",
    "askuserquestion",
    "request_user_input",
    "request_user_input_async",
    "ask_user",
    "askuser",
    "ask_user_question",
    "ask_followup_question",
    "askfollowupquestion",
    "request_user_decision",
    "question",
})
_CARD_CANCEL_TOKENS = frozenset({"cancelled", "canceled", "user_canceled", "user_cancelled", "skipped"})
_CARD_INCOMPLETE_TOKENS = _CARD_CANCEL_TOKENS | {"failed", "error", "aborted", "interrupted"}
_CARD_LABEL_RE = re.compile(r"(?mi)^[ \t]*([QA][0-9]+)[ \t]*[:：][ \t]*")


def _extract_row_step_index(row: dict[str, Any]) -> int | None:
    raw = row.get("step_index")
    if type(raw) is int and raw >= 0:
        return raw
    if isinstance(raw, str):
        s = raw.strip()
        if len(s) <= 20 and s.isascii() and s.isdigit():
            return int(s, 10)
    return None


def _card_row_failed(obj: dict[str, Any]) -> bool:
    return (
        any(obj.get(k) for k in ("isError", "is_error", "error", "cancelled", "canceled", "aborted"))
        or obj.get("success") is False
        or any(str(obj.get(k) or "").strip().casefold() in _CARD_INCOMPLETE_TOKENS for k in ("status", "state"))
    )


def _card_call_id(*objs: dict[str, Any], allow_id: bool = False) -> str | None:
    fields = ("tool_call_id", "toolCallId", "call_id", "callId")
    vals = [obj[k] for obj in objs if isinstance(obj, dict) for k in fields if k in obj]
    if allow_id and objs and isinstance(objs[-1], dict) and "id" in objs[-1]:
        vals.append(objs[-1]["id"])
    if not vals:
        return ""
    if all(isinstance(v, str) and v and v.strip() == v == vals[0] for v in vals):
        return vals[0]
    return None


def _card_entry_names(obj: dict[str, Any]) -> list[str]:
    fn = obj.get("function")
    raw_names = [obj[k] for k in ("name", "toolName", "tool_name", "tool") if k in obj]
    if isinstance(fn, dict) and "name" in fn:
        raw_names.append(fn["name"])
    out: list[str] = []
    for item in raw_names:
        if isinstance(item, str) and item.strip():
            out.append(item.strip().rsplit(":", 1)[-1].rsplit(".", 1)[-1].casefold())
        else:
            out.append("")
    return out


def _card_fields(row: dict[str, Any]) -> tuple[str, str]:
    val = row.get("content")
    if not isinstance(val, str):
        return "", ""
    body = clean_user_text(val)
    labels = list(_CARD_LABEL_RE.finditer(body))
    if [m[1].upper() for m in labels] not in (["A1"], ["Q1", "A1"]) or labels[0].start() != 0:
        return "", ""
    answer = body[labels[-1].end():].rstrip()
    if not answer or answer[0].isspace() or answer.casefold() in _CARD_INCOMPLETE_TOKENS:
        return "", ""
    question = body[labels[0].end():labels[-1].start()].strip() if len(labels) == 2 else ""
    return ("", "") if len(labels) == 2 and not question else (answer, question)


def _observe_question_card(
    row: dict[str, Any],
    pending: tuple[str, str] | None,
) -> tuple[str, tuple[str, str] | None]:
    """追踪相邻提问卡调用与 CORTEX_STEP_TYPE_GENERIC 结构化用户答复，按 call_id 精确配对。"""
    if _card_row_failed(row):
        return "", None
    if _is_auxiliary_row(row, include_host_steps=False):
        return "", pending if pending and pending[1] else None
    raw_kind = str(row.get("type") or "").strip().casefold()
    tag = raw_kind.removeprefix("cortex_step_type_")
    if tag == "system_message":
        return "", pending if pending and pending[1] else None
    prev_pending = pending
    if tag != "generic":
        if (
            prev_pending
            and prev_pending[1]
            and tag == "user_input"
            and _AGENT_RECEIPT_RE.match(_agy_user_body(row))
        ):
            return "", prev_pending
        if tag == "user_input" or "userInput" in row or str(row.get("role") or "").lower() in ("user", "human"):
            return "", None
        if any(
            str(obj.get(k) or "").casefold() in ("user", "human", "agent", "subagent", "system", "developer")
            for obj in _session_records(row)
            for k in ("role", "source", "author")
        ):
            return "", None
        if tag in _QUESTION_CARD_NAMES or isinstance(row.get("askQuestion"), dict):
            nested = row.get("askQuestion")
            cname = tag if tag in _QUESTION_CARD_NAMES else "ask_question"
            parts = (row, nested) if isinstance(nested, dict) else (row,)
            if any(_card_row_failed(p) or _is_auxiliary_row(p) or any(n != cname for n in _card_entry_names(p)) for p in parts):
                return "", None
            cid = _card_call_id(*parts, allow_id=True)
            return "", ((cname, cid) if cid is not None else None)
        calls: list[Any] = []
        for container in (row, row.get("plannerResponse")):
            if isinstance(container, dict):
                if _card_row_failed(container):
                    return "", None
                if "toolCall" in container:
                    calls.append(container["toolCall"])
                for key in ("tool_calls", "toolCalls"):
                    if isinstance(container.get(key), list):
                        calls.extend(container[key])
        if tag == "tool_call" and not calls:
            calls.append(row)
        if len(calls) == 1 and isinstance(calls[0], dict):
            fn = calls[0].get("function")
            if any(_is_auxiliary_row(p) or _card_row_failed(p) for p in (calls[0], fn) if isinstance(p, dict)):
                return "", None
            names = _card_entry_names(calls[0])
            if names and names[0] in _QUESTION_CARD_NAMES and len(set(names)) == 1:
                owners = [row]
                if isinstance(row.get("plannerResponse"), dict):
                    owners.append(row["plannerResponse"])
                if any(n != names[0] for owner in owners for n in _card_entry_names(owner)):
                    return "", None
                cid = _card_call_id(*owners, calls[0], allow_id=True)
                if cid is not None:
                    return "", (names[0], cid)
        return "", None

    if prev_pending is None or "userInput" in row or str(row.get("source") or "").casefold() not in ("", "model"):
        return "", None
    parts_g = [row, *(row[k] for k in ("tool_result", "toolResult") if k in row)]
    for obj in parts_g:
        if not isinstance(obj, dict) or _is_auxiliary_row(obj):
            return "", None
        if any(
            str(part.get("source") or "").casefold() not in ("", "model")
            or str(part.get("role") or "").casefold() not in ("", "model", "tool")
            or str(part.get("author") or "").casefold() not in ("", "model", "tool")
            or str(part.get("sender") or "").casefold() not in ("", "model", "tool")
            for part in _message_records(obj)
        ):
            return "", None
        if any(n != prev_pending[0] for n in _card_entry_names(obj)):
            return "", None
    if _card_call_id(*parts_g) != prev_pending[1]:
        return "", None
    states = {str(r[k]).casefold() for r in parts_g for k in ("status", "state") if k in r}
    if states != {"done"} or any(_card_row_failed(r) for r in parts_g):
        return "", None
    ans, _ = _card_fields(row)
    return (f"【提问卡选择】\nA1: {ans}" if ans else ""), None


def _agy_user_body(row: dict[str, Any], session_id: str | frozenset[str] = "") -> str:
    ui = row.get("userInput") if isinstance(row.get("userInput"), dict) else row
    return _user_body(ui.get("items") or ui.get("content") or ui.get("text"), row, session_id)


def _record_user_text(row: dict[str, Any], session_id: str | frozenset[str] = "") -> str:
    if _is_auxiliary_row(row, include_host_steps=True):
        return ""
    kind = str(row.get("type") or "").casefold()
    if kind in ("cortex_step_type_user_input", "user_input"):
        return clean_user_text(_agy_user_body(row, session_id))
    if kind == "event_msg":
        pay = row.get("payload")
        if isinstance(pay, dict) and pay.get("type") == "user_message":
            return clean_user_text(_user_body(pay.get("message"), row, session_id))
        return ""
    if kind == "response_item":
        pay = row.get("payload")
        if isinstance(pay, dict) and pay.get("type") == "message" and str(pay.get("role") or "").lower() in ("user", "human"):
            return clean_user_text(_user_body(pay.get("content"), row, session_id))
        return ""
    msg = row.get("message")
    if isinstance(msg, dict):
        if str(msg.get("role") or row.get("role") or kind).lower() in ("user", "human"):
            return clean_user_text(_user_body(msg.get("content") or msg.get("text"), row, session_id))
        return ""
    if str(row.get("role") or kind).lower() in ("user", "human", "usermessage", "user_message"):
        return clean_user_text(_user_body(row.get("content") or row.get("text"), row, session_id))
    return ""


def user_turn_key(row: dict[str, Any]) -> str:
    """仅对同类且一致的显式轮次或消息标识取摘要，普通 id 和工具步号均不参与。"""
    for keys in (("turn_id", "turnId"), ("message_id", "messageId")):
        values = [obj[k] for obj in _message_records(row) for k in keys if k in obj]
        if not values:
            continue
        value = values[0]
        if (
            not isinstance(value, str)
            or not value
            or not value.isprintable()
            or value.strip() != value
            or any(other != value for other in values)
        ):
            return ""
        return hashlib.sha256(f"{keys[0]}:{value}".encode()).hexdigest()
    return ""


def _session_records(row: dict[str, Any]):
    for obj in _message_records(row):
        yield obj
        for key in ("askQuestion", "toolCall", "toolResult", "tool_result"):
            if isinstance(obj.get(key), dict):
                yield from _message_records(obj[key])
        for key in ("toolCalls", "tool_calls"):
            if isinstance(obj.get(key), list):
                for call in obj[key]:
                    if isinstance(call, dict):
                        yield from _message_records(call)


_SESSION_FIELDS = ("thread_id", "session_id", "conversation_id", "threadId", "sessionId", "conversationId")


def _declared_session(row: dict[str, Any]) -> str | None:
    tag = str(row.get("type") or "").casefold().removeprefix("cortex_step_type_")
    pay = row.get("payload") if isinstance(row.get("payload"), dict) else None
    codex_thread_scoped = pay is not None and (
        (tag == "session_meta" and bool(pay.get("id")))
        or (tag in _CODEX_THREAD_SCOPED_TAGS and bool(pay.get("thread_id") or pay.get("threadId")))
    )
    sid = ""
    for obj in _session_records(row):
        for key in _SESSION_FIELDS:
            if codex_thread_scoped and obj is pay and key in ("session_id", "sessionId"):
                continue
            value = obj.get(key)
            if value in (None, ""):
                continue
            if not isinstance(value, str) or value.strip() != value or (sid and value != sid):
                return None
            sid = value
    if codex_thread_scoped and pay is not None and tag == "session_meta":
        meta_id = pay.get("id")
        if meta_id not in (None, ""):
            if not isinstance(meta_id, str) or meta_id.strip() != meta_id or (sid and meta_id != sid):
                return None
            sid = meta_id
    return sid


def _same_session(row: dict[str, Any], session_id: str | frozenset[str]) -> bool:
    sid = _declared_session(row)
    if sid is None:
        return False
    if not sid or not session_id:
        return True
    if isinstance(session_id, str):
        return sid == session_id
    return sid in session_id


def _turn_digest(row: dict[str, Any], text: str) -> str:
    key = user_turn_key(row)
    raw = f"{key}:{text}" if key else text
    return hashlib.sha256(raw.encode("utf-8", errors="replace")).hexdigest()


def _seen_before(key: str, seen: dict[str, None]) -> bool:
    if key in seen:
        return True
    if len(seen) >= 4096:
        seen.pop(next(iter(seen)))
    seen[key] = None
    return False


def _repeated_step(row: dict[str, Any], digest: str, seen: dict[str, None]) -> bool:
    identified = bool(user_turn_key(row))
    step = _extract_row_step_index(row)
    if step is None and not identified:
        return False
    key = digest if identified else f"{step}:{digest}"
    return _seen_before(key, seen)


class _UserFrames:
    """全量与增量按相同次序处理会话边界、步骤重发及提问卡待答隔离。"""

    def __init__(self, session_id: str, allowed_session_ids: frozenset[str] | None = None):
        self.session_id = session_id
        self.allowed_sessions: frozenset[str] = (
            allowed_session_ids
            if allowed_session_ids is not None
            else (frozenset({session_id}) if session_id else frozenset())
        )
        self.pending: tuple[str, str] | None = None
        self.pending_session = ""
        self.seen: dict[str, None] = {}
        self.last_digest = ""

    def consume(self, raw_line: bytes) -> tuple[dict[str, Any] | None, str, str]:
        try:
            row = json.loads(raw_line.decode("utf-8", errors="replace")) if raw_line.strip() else None
        except (ValueError, RecursionError):
            row = None
        sid = _declared_session(row) if isinstance(row, dict) else None
        if (
            sid is None
            or not isinstance(row, dict)
            or (sid and self.allowed_sessions and sid not in self.allowed_sessions)
        ):
            self.pending, self.pending_session = None, ""
            return None, "", ""
        if self.pending_session and sid and self.pending_session != sid and len(self.allowed_sessions) <= 1:
            self.pending, self.pending_session = None, ""
        scope: str | frozenset[str] = self.allowed_sessions if len(self.allowed_sessions) > 1 else self.session_id
        text = _record_user_text(row, scope)
        if text:
            digest = _turn_digest(row, text)
            if _repeated_step(row, digest, self.seen):
                if self.pending and not self.pending[1]:
                    self.pending, self.pending_session = None, ""
                return None, "", ""
            if _extract_row_step_index(row) is None and digest == self.last_digest:
                self.pending, self.pending_session = None, ""
                return None, "", ""
            self.last_digest = digest
        pending = self.pending
        answer, self.pending = _observe_question_card(row, pending)
        self.pending_session = (sid or self.pending_session or self.session_id) if self.pending else ""
        if answer and pending and pending[1]:
            token = json.dumps([*pending, answer], ensure_ascii=True).encode()
            if _seen_before("card:" + hashlib.sha256(token).hexdigest(), self.seen):
                return None, "", ""
        if _is_auxiliary_row(row, include_host_steps=False):
            return None, "", ""
        if answer or _row_dispatches_tool(row) or _row_is_assistant_step(row) or _is_tool_response_row(row):
            self.last_digest = ""
        return row, text, answer


def _is_zstd_transcript(path: Path) -> bool:
    return path.suffix.lower() in (".zst", ".zstd")


def resolve_transcript_target(path: Path | None, *, verified: bool = False) -> Path | None:
    """解析安全转录路径；若原 .jsonl 已被后台压缩为同目录 .jsonl.zst/.zstd 则自动跟进。"""
    if not path:
        return None
    clean = core.strip_win_extended_drive(Path(path))
    if ".." in clean.parts:
        return None
    target = clean.expanduser().absolute()
    if verified or (core.is_safe_local_path(target) and core.win_fs_path(target).is_file()):
        return target
    if target.suffix.lower() == ".jsonl":
        for ext in (".zst", ".zstd"):
            alt = Path(str(target) + ext)
            if core.is_safe_local_path(alt) and core.win_fs_path(alt).is_file():
                return alt
    return None


def _iter_zstd_lf_lines(
    target: Path,
    *,
    max_line_bytes: int = core.CODEX_META_MAX_LINE_BYTES,
    tail_bytes: int = 0,
) -> Iterator[tuple[int, int, bytes, bool]]:
    """流式有界解压读取 .jsonl.zst/.zstd，严格限制单行与总解压字节数以防压缩炸弹。"""
    from compression import zstd

    fs_target = core.win_fs_path(target)
    st = fs_target.lstat()
    if not stat.S_ISREG(st.st_mode):
        return
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    total_decompressed = 0
    max_total = _ZSTD_MAX_DECOMPRESSED_BYTES
    window: collections.deque[tuple[int, int, bytes, bool]] | None = collections.deque() if tail_bytes > 0 else None
    window_bytes = 0

    try:
        with os.fdopen(os.open(fs_target, flags), "rb") as raw_fp:
            opened = os.fstat(raw_fp.fileno())
            if not os.path.samestat(st, opened) or not stat.S_ISREG(opened.st_mode):
                return
            with zstd.open(raw_fp, "rb") as stream:
                offset = 0
                while True:
                    line_start = offset
                    chunk = stream.readline(max_line_bytes + 1)
                    if not chunk:
                        break
                    total_decompressed += len(chunk)
                    if total_decompressed > max_total:
                        break
                    if len(chunk) > max_line_bytes:
                        skipped = len(chunk)
                        aborted = False
                        while chunk and not chunk.endswith(b"\n"):
                            chunk = stream.readline(max_line_bytes + 1)
                            skipped += len(chunk)
                            total_decompressed += len(chunk)
                            if total_decompressed > max_total:
                                aborted = True
                                break
                        if aborted:
                            break
                        offset = line_start + skipped
                        item = (line_start, offset, b"", bool(chunk.endswith(b"\n")))
                    else:
                        end = offset + len(chunk)
                        item = (offset, end, chunk, chunk.endswith(b"\n"))
                        offset = end
                    if window is not None:
                        window.append(item)
                        window_bytes += len(item[2])
                        while len(window) > 1 and window_bytes > tail_bytes:
                            removed = window.popleft()
                            window_bytes -= len(removed[2])
                    else:
                        yield item
    except (OSError, ValueError, EOFError, zstd.ZstdError):
        return
    if window is not None:
        yield from window


def extract_user_words_from_jsonl(
    path: Path,
    session_id: str = "",
    *,
    allowed_session_ids: frozenset[str] | None = None,
) -> list[dict[str, str]]:
    """按严格 LF 分帧扫描 .jsonl 或 .jsonl.zst 转录，提取去重后的用户发言与提问卡答复列表。"""
    target = resolve_transcript_target(path)
    if target is None:
        return []
    if allowed_session_ids is None and session_id:
        shard_info = _parse_codex_rollout_shard(target.name, session_id)
        if shard_info is not None:
            b_sid, ep = shard_info
            allowed_session_ids = frozenset({b_sid, ep, f"{b_sid}_{ep}"})
    records: list[dict[str, str]] = []
    frames = _UserFrames(session_id, allowed_session_ids=allowed_session_ids)
    try:
        if _is_zstd_transcript(target):
            line_iter: Iterator[tuple[int, int, bytes, bool]] = _iter_zstd_lf_lines(target)
            ctx_mgr: Any = contextlib.nullcontext()
        else:
            fp = core.win_fs_path(target).open("rb")
            ctx_mgr = fp
            line_iter = core.iter_jsonl_lf_lines(fp)
        with ctx_mgr:
            for _start, _end, raw_line, complete in line_iter:
                row, raw_utext, card_ans = frames.consume(raw_line)
                if row is None or not (raw_utext or card_ans) or (card_ans and not complete):
                    continue
                record: dict[str, str] = {"content": card_ans or raw_utext, "timestamp": str(row.get("timestamp") or "")}
                if card_ans:
                    record["source"] = "提问卡"
                    if question := _card_fields(row)[1]:
                        record["question"] = question
                elif key := user_turn_key(row):
                    record["turn_key"] = key
                records.append(record)
    except OSError:
        return []
    return records


_ROLLOUT_TS_RE = re.compile(r"^rollout-(\d{4}-\d{2}-\d{2}T\d{2}-\d{2}-\d{2})-", re.I)


def _strip_rollout_suffix(name: str) -> str:
    low = name.lower()
    for sfx in (".jsonl.zst", ".jsonl.zstd", ".jsonl", ".zst", ".zstd"):
        if low.endswith(sfx):
            return name[: -len(sfx)]
    return ""


def _extract_epoch_from_rollout_name(name: str, base_sid: str) -> str:
    stem = _strip_rollout_suffix(name)
    if not stem:
        return ""
    marker = f"-{base_sid}_"
    pos = stem.find(marker)
    if pos < 0:
        if stem.startswith(f"{base_sid}_"):
            ep = stem[len(base_sid) + 1 :]
            return ep if valid_session_id(ep) else ""
        return ""
    ep = stem[pos + len(marker) :]
    return ep if valid_session_id(ep) else ""


def _parse_codex_rollout_shard(name: str, session_id: str) -> tuple[str, str] | None:
    """若文件名是与 session_id 匹配的 Codex <base_sid>_<epoch_id> 续接分片，返回 (base_sid, epoch_id)。"""
    if not valid_session_id(session_id):
        return None
    ep_direct = _extract_epoch_from_rollout_name(name, session_id)
    if ep_direct:
        return session_id, ep_direct
    if "_" in session_id:
        cand_base, cand_ep = session_id.split("_", 1)
        if valid_session_id(cand_base) and valid_session_id(cand_ep):
            if _extract_epoch_from_rollout_name(name, cand_base) == cand_ep:
                return cand_base, cand_ep
    stem = _strip_rollout_suffix(name)
    tail_sep = f"_{session_id}"
    if stem.endswith(tail_sep):
        head = stem[: -len(tail_sep)]
        m = _ROLLOUT_TS_RE.match(head + "-")
        cand_base = head[m.end() - 1 :] if m else head
        if cand_base.startswith("-"):
            cand_base = cand_base[1:]
        if valid_session_id(cand_base) and _extract_epoch_from_rollout_name(name, cand_base) == session_id:
            return cand_base, session_id
    return None


def _codex_rollout_sort_key(path: Path, base_sid: str) -> tuple[str, int, str]:
    name = path.name
    m = _ROLLOUT_TS_RE.match(name)
    ts = m.group(1) if m else ""
    is_ep = 1 if _extract_epoch_from_rollout_name(name, base_sid) else 0
    return (ts, is_ep, name)


def _find_codex_rollout_files(base_sid: str, home: Path) -> tuple[list[Path], list[str]]:
    """在 sessions/ 与 archived_sessions/ 下定位给定会话及其 <sid>_<epoch_id> 分片文件（按时间序排列）。"""
    matched_files: list[Path] = []
    for sub in ("sessions", "archived_sessions"):
        root = home / sub
        if not (core.is_safe_local_path(root) and core.win_fs_path(root).is_dir()):
            continue
        try:
            for cand in core.win_fs_path(root).rglob(f"*{base_sid}*"):
                clean_c = core.strip_win_extended_drive(cand)
                name = clean_c.name
                low = name.lower()
                if not low.endswith((".jsonl", ".jsonl.zst", ".jsonl.zstd")):
                    continue
                if not (core.is_safe_local_path(clean_c) and core.win_fs_path(clean_c).is_file()):
                    continue
                ep = _extract_epoch_from_rollout_name(name, base_sid)
                exact = any(
                    name.endswith(f"-{base_sid}{sfx}") or name == f"{base_sid}{sfx}"
                    for sfx in (".jsonl", ".jsonl.zst", ".jsonl.zstd")
                )
                if exact or ep:
                    matched_files.append(clean_c)
        except OSError:
            continue
    matched_files.sort(key=lambda p: _codex_rollout_sort_key(p, base_sid))
    epochs: list[str] = []
    for p in matched_files:
        ep = _extract_epoch_from_rollout_name(p.name, base_sid)
        if ep and ep not in epochs:
            epochs.append(ep)
    return matched_files, epochs


def _shard_word_matches(a: dict[str, str], b: dict[str, str]) -> bool:
    if a.get("content") != b.get("content"):
        return False
    tk_a, tk_b = a.get("turn_key", ""), b.get("turn_key", "")
    return not tk_a or not tk_b or tk_a == tk_b


def merge_codex_shard_user_words(*shard_batches: list[dict[str, str]]) -> list[dict[str, str]]:
    """按分片时间序合并用户原话：消除跨分片重叠历史前缀，保留同分片内真实连续相同发言。"""
    acc: list[dict[str, str]] = []
    seen_keys: set[tuple[str, str]] = set()
    for batch in shard_batches:
        if not batch:
            continue
        if not acc:
            for item in batch:
                tk = item.get("turn_key", "")
                if tk:
                    ident = (tk, item["content"])
                    if ident in seen_keys:
                        continue
                    seen_keys.add(ident)
                acc.append(dict(item))
            continue
        b_len = len(batch)
        a_len = len(acc)
        contained = False
        if b_len <= a_len:
            for start in range(a_len - b_len + 1):
                if all(_shard_word_matches(acc[start + j], batch[j]) for j in range(b_len)):
                    for j, item in enumerate(batch):
                        if (tk := item.get("turn_key", "")) and not acc[start + j].get("turn_key"):
                            acc[start + j]["turn_key"] = tk
                        if tk:
                            seen_keys.add((tk, item["content"]))
                    contained = True
                    break
        if contained:
            continue
        overlap = 0
        for k in range(min(a_len, b_len), 0, -1):
            if all(_shard_word_matches(acc[a_len - k + j], batch[j]) for j in range(k)):
                overlap = k
                break
        for j in range(overlap):
            if tk := batch[j].get("turn_key", ""):
                if not acc[a_len - overlap + j].get("turn_key"):
                    acc[a_len - overlap + j]["turn_key"] = tk
                seen_keys.add((tk, batch[j]["content"]))
        for item in batch[overlap:]:
            tk = item.get("turn_key", "")
            if tk:
                ident = (tk, item["content"])
                if ident in seen_keys:
                    continue
                seen_keys.add(ident)
            acc.append(dict(item))
    return acc


def _infer_codex_home_from_rollout(target: Path, codex_home: Path | None = None) -> Path | None:
    if codex_home is not None:
        clean_h = core.strip_win_extended_drive(codex_home).expanduser().absolute()
        if core.is_safe_local_path(clean_h) and core.win_fs_path(clean_h).is_dir():
            return clean_h
    for anc in target.parents:
        if anc.name.lower() in ("sessions", "archived_sessions"):
            cand_home = anc.parent
            if core.is_safe_local_path(cand_home) and core.win_fs_path(cand_home).is_dir():
                return cand_home
    env_home = os.environ.get("CODEX_HOME")
    if env_home:
        clean_env = core.strip_win_extended_drive(Path(env_home)).expanduser().absolute()
        if core.is_safe_local_path(clean_env) and core.win_fs_path(clean_env).is_dir():
            return clean_env
    return None


def extract_codex_prior_shard_user_words(
    tp_path: Path,
    session_id: str,
    codex_home: Path | None = None,
) -> list[dict[str, str]]:
    """当 tp_path 是带 _<epoch_id> 的 Codex 续接分片时，按时间序提取合并前序兄弟分片的用户原话。"""
    target = resolve_transcript_target(tp_path)
    if target is None or not session_id:
        return []
    shard_info = _parse_codex_rollout_shard(target.name, session_id)
    if shard_info is None:
        return []
    base_sid, _cur_ep = shard_info
    home = _infer_codex_home_from_rollout(target, codex_home)
    files: list[Path] = []
    if home is not None:
        files, _epochs = _find_codex_rollout_files(base_sid, home)
    if not files and core.is_safe_local_path(target.parent) and core.win_fs_path(target.parent).is_dir():
        try:
            for cand in core.win_fs_path(target.parent).glob(f"*{base_sid}*"):
                clean_c = core.strip_win_extended_drive(cand)
                name = clean_c.name
                if not name.lower().endswith((".jsonl", ".jsonl.zst", ".jsonl.zstd")):
                    continue
                if not (core.is_safe_local_path(clean_c) and core.win_fs_path(clean_c).is_file()):
                    continue
                ep = _extract_epoch_from_rollout_name(name, base_sid)
                exact = any(
                    name.endswith(f"-{base_sid}{sfx}") or name == f"{base_sid}{sfx}"
                    for sfx in (".jsonl", ".jsonl.zst", ".jsonl.zstd")
                )
                if exact or ep:
                    files.append(clean_c)
            files.sort(key=lambda p: _codex_rollout_sort_key(p, base_sid))
        except OSError:
            return []
    target_nc = os.path.normcase(str(target))
    target_key = _codex_rollout_sort_key(target, base_sid)
    prior_batches: list[list[dict[str, str]]] = []
    for fp in files:
        if os.path.normcase(str(fp)) == target_nc or _codex_rollout_sort_key(fp, base_sid) >= target_key:
            break
        ep = _extract_epoch_from_rollout_name(fp.name, base_sid)
        allowed = frozenset({base_sid, ep, f"{base_sid}_{ep}"}) if ep else frozenset({base_sid})
        prior_batches.append(extract_user_words_from_jsonl(fp, base_sid, allowed_session_ids=allowed))
    return merge_codex_shard_user_words(*prior_batches)


def extract_codex_rollout_user_words(session_id: str, codex_home: Path | None = None) -> list[dict[str, str]]:
    """当未显式传入 transcript_path 时，从 sessions/** 与 archived_sessions/** 流式读取 .jsonl/.jsonl.zst 原话。"""
    if not valid_session_id(session_id):
        return []
    base_sid = session_id.split("_", 1)[0] if "_" in session_id and valid_session_id(session_id.split("_", 1)[0]) else session_id
    home = core.strip_win_extended_drive(
        codex_home or Path(os.environ.get("CODEX_HOME") or (Path.home() / ".codex"))
    ).expanduser().absolute()
    if not (core.is_safe_local_path(home) and core.win_fs_path(home).is_dir()):
        return []
    files, _epochs = _find_codex_rollout_files(base_sid, home)
    batches: list[list[dict[str, str]]] = []
    for fp in files:
        ep = _extract_epoch_from_rollout_name(fp.name, base_sid)
        allowed = frozenset({base_sid, ep, f"{base_sid}_{ep}"}) if ep else frozenset({base_sid})
        batches.append(extract_user_words_from_jsonl(fp, base_sid, allowed_session_ids=allowed))
    return merge_codex_shard_user_words(*batches)


@contextlib.contextmanager
def _open_codex_sqlite_readonly(db_path: Path) -> Iterator[tuple[Any, bool]]:
    """在主库+旁文件 <= 256 MiB 时走私有快照副本，超限时在校验无非空 -journal 后走只读 URI 受限连接。"""
    import sqlite3

    clean = core.strip_win_extended_drive(db_path).expanduser().absolute()
    if not core.is_safe_local_path(clean):
        raise ValueError(f"SQLite 路径不安全: {db_path}")
    fs_clean = core.win_fs_path(clean)
    st = fs_clean.lstat()
    if not core._valid_regular_nlink(st, allow_zero_nlink=False):
        raise ValueError(f"SQLite 目标须为无硬链接的普通文件: {db_path}")
    journal_src = Path(str(clean) + "-journal")
    core._check_sqlite_journal(journal_src, allow_zero_nlink=False)

    wal_src = Path(str(clean) + "-wal")
    shm_src = Path(str(clean) + "-shm")
    wal_bytes = 0
    shm_bytes = 0
    has_shm = False
    for idx, sidecar in enumerate((wal_src, shm_src)):
        fs_sc = core.win_fs_path(sidecar)
        if os.path.lexists(fs_sc):
            if not core.is_safe_local_path(sidecar):
                raise ValueError(f"SQLite 旁文件路径不安全: {sidecar}")
            sc_st = fs_sc.lstat()
            if not core._valid_regular_nlink(sc_st, allow_zero_nlink=False):
                raise ValueError(f"SQLite 旁文件须为无硬链接的普通文件: {sidecar}")
            if idx == 0:
                wal_bytes = sc_st.st_size
            else:
                shm_bytes = sc_st.st_size
                has_shm = True

    if st.st_size + wal_bytes + shm_bytes <= _SQLITE_MAX_BYTES:
        with core.readonly_sqlite_snapshot(clean, max_bytes=_SQLITE_MAX_BYTES) as conn:
            yield conn, False
        return

    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    fd = os.open(fs_clean, flags)
    try:
        opened = os.fstat(fd)
        if not os.path.samestat(st, opened) or not core._valid_regular_nlink(opened, allow_zero_nlink=False):
            raise ValueError(f"SQLite 文件身份异常: {db_path}")
        hdr = os.read(fd, 20)
    finally:
        with contextlib.suppress(OSError):
            os.close(fd)
    is_wal_hdr = len(hdr) >= 20 and 2 in hdr[18:20]
    if wal_bytes > 0 and not has_shm:
        raise ValueError(f"SQLite 存在非空 WAL 但缺少 -shm 共享索引: {db_path}")
    use_immutable = (is_wal_hdr and not has_shm) or wal_bytes == 0
    uri = clean.as_uri() + ("?mode=ro&immutable=1" if use_immutable else "?mode=ro")

    def _validate_ro_conn(target_uri: str) -> sqlite3.Connection:
        c = sqlite3.connect(target_uri, uri=True)
        try:
            c.execute("PRAGMA trusted_schema = OFF")
            c.execute("PRAGMA query_only = ON")
            c.execute("PRAGMA temp_store = MEMORY")
            c.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchall()
            core._check_sqlite_journal(journal_src, allow_zero_nlink=False)
        except BaseException:
            with contextlib.suppress(sqlite3.Error, OSError):
                c.close()
            raise
        return c

    conn: sqlite3.Connection | None = None
    try:
        try:
            conn = _validate_ro_conn(uri)
        except sqlite3.OperationalError:
            if use_immutable or core.win_fs_path(wal_src).exists():
                raise
            core._check_sqlite_journal(journal_src, allow_zero_nlink=False)
            conn = _validate_ro_conn(clean.as_uri() + "?mode=ro&immutable=1")
        yield conn, True
    finally:
        if conn is not None:
            with contextlib.suppress(sqlite3.Error, OSError):
                conn.close()


def _discover_codex_db_files(home: Path, prefix: str) -> list[Path]:
    pattern = re.compile(rf"^{re.escape(prefix)}_(\d+)\.sqlite$", re.I)
    numbered: list[tuple[int, Path]] = []
    try:
        for entry in core.win_fs_path(home).iterdir():
            clean_e = core.strip_win_extended_drive(entry)
            m = pattern.match(clean_e.name)
            if m and core.is_safe_local_path(clean_e) and core.win_fs_path(clean_e).is_file():
                numbered.append((int(m.group(1), 10), clean_e))
    except OSError:
        return []
    numbered.sort(key=lambda item: item[0], reverse=True)
    return [p for _ver, p in numbered]


def _table_indexed_lead_cols(conn: Any, q_table: str, info: list[Any]) -> set[str]:
    indexed: set[str] = {r[1] for r in info if r[5] == 1}
    for idx_row in conn.execute(f"PRAGMA index_list({q_table})"):
        if len(idx_row) >= 5 and idx_row[4]:
            continue
        idx_name = idx_row[1]
        if not isinstance(idx_name, str) or not idx_name:
            continue
        q_idx = core.quote_sqlite_ident(idx_name)
        idx_cols = list(conn.execute(f"PRAGMA index_info({q_idx})"))
        if idx_cols and isinstance(idx_cols[0][2], str):
            indexed.add(idx_cols[0][2])
    return indexed


def extract_codex_sqlite_user_words(session_id: str, codex_home: Path | None = None) -> list[dict[str, str]]:
    """从 Codex thread_history_*.sqlite / state_*.sqlite 只读恢复用户原话（兼容 userMessage、<epoch_id> 分片与 >256MiB 只读索引查询）。"""
    if not valid_session_id(session_id):
        return []
    import sqlite3

    home = core.strip_win_extended_drive(
        codex_home or Path(os.environ.get("CODEX_HOME") or (Path.home() / ".codex"))
    ).expanduser().absolute()
    if not (core.is_safe_local_path(home) and core.win_fs_path(home).is_dir()):
        return []

    base_sid = session_id
    cand_ep = ""
    if "_" in session_id:
        cand_base, tail_ep = session_id.split("_", 1)
        if valid_session_id(cand_base) and valid_session_id(tail_ep):
            base_sid = cand_base
            cand_ep = tail_ep

    _rollouts, fs_epochs = _find_codex_rollout_files(base_sid, home)
    extra_epochs: list[str] = list(fs_epochs)

    state_dbs = _discover_codex_db_files(home, "state")
    for st_db in state_dbs:
        try:
            with _open_codex_sqlite_readonly(st_db) as (sconn, _oversize):
                st_tables = {
                    r[1] for r in sconn.execute("PRAGMA table_list") if r[0] == "main" and r[2] == "table"
                }
                if "threads" in st_tables:
                    tcols = {r[1] for r in sconn.execute('PRAGMA table_info("threads")')}
                    if {"id", "rollout_path"}.issubset(tcols):
                        for (rpath,) in sconn.execute(
                            'SELECT "rollout_path" FROM "threads" WHERE "id" COLLATE BINARY = ? LIMIT 8',
                            (base_sid,),
                        ):
                            if isinstance(rpath, str) and rpath:
                                rname = rpath.replace("\\", "/").rsplit("/", 1)[-1]
                                ep = _extract_epoch_from_rollout_name(rname, base_sid)
                                if ep and ep not in extra_epochs:
                                    extra_epochs.append(ep)
        except (FileNotFoundError, OSError, sqlite3.Error, ValueError):
            continue

    if cand_ep and cand_ep not in extra_epochs:
        extra_epochs.append(cand_ep)

    target_tids: list[str] = []
    if base_sid:
        target_tids.append(base_sid)
    for ep in extra_epochs:
        for cand_tid in (ep, f"{base_sid}_{ep}"):
            if cand_tid not in target_tids:
                target_tids.append(cand_tid)
    if session_id and session_id not in target_tids:
        target_tids.append(session_id)
    allowed_tid_set = set(target_tids)

    history_dbs = _discover_codex_db_files(home, "thread_history")
    for db in (*history_dbs, *state_dbs):
        try:
            with _open_codex_sqlite_readonly(db) as (conn, is_oversize):
                tables = {
                    r[1]: r[4]
                    for r in conn.execute("PRAGMA table_list")
                    if r[0] == "main" and r[2] == "table"
                }
                for table in ("thread_items", "messages", "user_prompts", "prompts"):
                    if table not in tables:
                        continue
                    q_table = core.quote_sqlite_ident(table)
                    info = list(conn.execute(f"PRAGMA table_info({q_table})"))
                    cols = {r[1] for r in info}
                    sids = [c for c in _SESSION_FIELDS if c in cols]
                    if not sids or not cols.intersection({"item_json", "prompt", "content", "text", "body"}):
                        continue
                    if is_oversize:
                        indexed_cols = _table_indexed_lead_cols(conn, q_table, info)
                        sids = [c for c in sids if c in indexed_cols]
                        if not sids:
                            continue
                    order = [c for c in ("rollout_ordinal", "created_at_ms", "timestamp") if c in cols][:1]
                    row_id = next((c for c in ("rowid", "_rowid_", "oid") if c not in {k.casefold() for k in cols}), "")
                    if tables[table] or not row_id:
                        order.extend(r[1] for r in sorted(info, key=lambda r: r[5]) if r[5])
                    else:
                        order.append(row_id)
                    if not order:
                        continue
                    want = [
                        c
                        for c in (
                            *sids, "item_json", "role", "sender", "source", "author", "type", "item_type",
                            "agent_id", "agentId", "hidden", "isHidden", "isSidechain", "isMeta",
                            "isCompactSummary", "thought", "parentConversationId", "workflowId", "swarmId",
                            "visible", "visibility", "channel", "turn_id", "turnId", "message_id",
                            "messageId", "step_index", "content", "prompt", "text", "body",
                            "timestamp", "created_at_ms",
                        )
                        if c in cols
                    ]
                    q_want = ",".join(core.quote_sqlite_ident(c) for c in want)
                    q_order = ",".join(f"{core.quote_sqlite_ident(c)} COLLATE BINARY" for c in order)
                    q_sid_exact = " OR ".join(f"{core.quote_sqlite_ident(c)} COLLATE BINARY = ?" for c in sids)

                    fetched_batches: list[tuple[str | None, list[tuple[Any, ...]]]] = []
                    for tid in target_tids:
                        part_rows = conn.execute(
                            f"SELECT {q_want} FROM {q_table} WHERE {q_sid_exact} ORDER BY {q_order} LIMIT 4096",
                            (tid,) * len(sids),
                        ).fetchall()
                        if part_rows:
                            fetched_batches.append((tid, part_rows))

                    if len(sids) == 1:
                        q_sc = core.quote_sqlite_ident(sids[0])
                        prefix_lo = f"{base_sid}_"
                        prefix_hi = f"{base_sid}\x60"
                        range_rows = conn.execute(
                            f"SELECT {q_want} FROM {q_table} "
                            f"WHERE {q_sc} COLLATE BINARY >= ? AND {q_sc} COLLATE BINARY < ? "
                            f"ORDER BY {q_sc} COLLATE BINARY, {q_order} LIMIT 4096",
                            (prefix_lo, prefix_hi),
                        ).fetchall()
                        if range_rows:
                            fetched_batches.append((None, range_rows))

                    if not fetched_batches:
                        continue

                    batch_map: dict[str, list[dict[str, str]]] = {}
                    last_digests: dict[str, str] = {}
                    seen_by_tid: dict[str, dict[str, None]] = {}
                    for expected_tid, batch in fetched_batches:
                        for tup in batch:
                            rec = {k: v for k, v in zip(want, tup) if v is not None}
                            row_sid = _declared_session(rec)
                            if row_sid is None:
                                continue
                            if expected_tid is not None:
                                if row_sid != expected_tid:
                                    continue
                                active_tid = expected_tid
                            else:
                                if row_sid in allowed_tid_set or not row_sid.startswith(f"{base_sid}_"):
                                    continue
                                ep_tail = row_sid[len(base_sid) + 1 :]
                                if not valid_session_id(ep_tail):
                                    continue
                                active_tid = row_sid

                            tid_seen = seen_by_tid.setdefault(active_tid, {})
                            if not _user_origin({k: v for k, v in rec.items() if k != "item_type"}):
                                if not _is_auxiliary_row(rec) and any(
                                    str(rec.get(k)).casefold()
                                    in ("assistant", "agent", "model", "tool", "tool_result", "agentmessage", "commandexecution", "mcptoolcall")
                                    for k in ("role", "sender", "type", "item_type")
                                ):
                                    last_digests[active_tid] = ""
                                continue
                            if "item_json" in rec:
                                try:
                                    parsed = json.loads(rec["item_json"])
                                except (ValueError, TypeError, RecursionError):
                                    continue
                                if not isinstance(parsed, dict):
                                    continue
                                inner_sid = _declared_session(parsed)
                                if inner_sid is None or (inner_sid and inner_sid not in (active_tid, base_sid)):
                                    continue
                                if not _is_auxiliary_row(parsed) and (
                                    _row_is_assistant_step(parsed)
                                    or _row_dispatches_tool(parsed)
                                    or _is_tool_response_row(parsed)
                                ):
                                    last_digests[active_tid] = ""
                                txt = _record_user_text(parsed, frozenset({active_tid, base_sid}))
                            else:
                                parsed = rec
                                role = str(
                                    rec.get("role")
                                    or rec.get("sender")
                                    or ("user" if table in ("user_prompts", "prompts") else "")
                                ).lower()
                                if role not in ("user", "human"):
                                    continue
                                txt = clean_user_text(
                                    rec.get("prompt") or rec.get("content") or rec.get("text") or rec.get("body")
                                )
                            if not txt:
                                continue
                            identity = (
                                parsed
                                if user_turn_key(parsed)
                                or (not user_turn_key(rec) and _extract_row_step_index(parsed) is not None)
                                else rec
                            )
                            digest = _turn_digest(identity, txt)
                            if _repeated_step(identity, digest, tid_seen) or (
                                _extract_row_step_index(identity) is None and digest == last_digests.get(active_tid, "")
                            ):
                                continue
                            record: dict[str, str] = {
                                "content": txt,
                                "timestamp": str(rec.get("timestamp") or rec.get("created_at_ms") or ""),
                            }
                            if key := user_turn_key(identity):
                                record["turn_key"] = key
                            batch_map.setdefault(active_tid, []).append(record)
                            last_digests[active_tid] = digest
                    # 命中本会话后，即使结构化记录全部被拒，也不得从次表或其他库越级回退。
                    return merge_codex_shard_user_words(*batch_map.values())
        except (FileNotFoundError, OSError, sqlite3.Error, ValueError):
            continue
    return []


def _has_reasoning(node: dict[str, Any]) -> bool:
    for key in ("thinking", "thought", "reasoning_content", "encrypted_content"):
        val = node.get(key)
        if isinstance(val, str) and val.strip():
            return True
    if str(node.get("type") or "").lower() in ("thinking", "reasoning"):
        return True
    summary = node.get("summary")
    if isinstance(summary, list) and any(isinstance(x, dict) and str(x.get("text") or "").strip() for x in summary):
        return True
    return False


def _row_interrupted(row: dict[str, Any]) -> bool:
    kind = str(row.get("type") or "").casefold()
    if kind in ("turn_aborted", "turn_failed", "turn_cancelled", "turn_canceled", "error", "error_message"):
        return True
    if any(row.get(k) for k in ("error", "is_error", "cancelled", "canceled", "aborted")):
        return True
    for key in ("status", "terminationReason", "stop_reason", "finish_reason", "reason"):
        if str(row.get(key) or "").casefold() in _INTERRUPTED_STATUSES:
            return True
    return False


def _row_is_assistant_step(row: dict[str, Any]) -> bool:
    """判定单条转录记录是否为非旁路助手消息或推理步骤。"""
    kind = str(row.get("type") or "").casefold()
    if kind.startswith("api-request"):
        return False
    pay = row.get("payload") if isinstance(row.get("payload"), dict) else None
    if kind == "event_msg" and pay:
        return str(pay.get("type") or "").lower() in ("agent_message", "agent_reasoning")
    if kind == "response_item" and pay:
        pay_type = str(pay.get("type") or "").lower()
        if pay_type == "reasoning":
            return True
        return pay_type == "message" and str(pay.get("role") or "").lower() in ("assistant", "model", "agent")
    if kind in ("cortex_step_type_planner_response", "planner_response", "model_response", "agentmessage", "agent_message", "agentreasoning", "agent_reasoning") or isinstance(
        row.get("plannerResponse"), dict
    ):
        return True
    msg = row.get("message") if isinstance(row.get("message"), dict) else row
    return str(msg.get("role") or kind).lower() in ("assistant", "model", "agent")


def _is_tool_response_row(row: dict[str, Any]) -> bool:
    """判定单条转录记录是否为工具执行回执记录。"""
    kind = str(row.get("type") or "").casefold()
    if kind in (
        "tool_response",
        "cortex_step_type_tool_response",
        "tool_result",
        "cortex_step_type_tool_result",
        "function_call_output",
        "custom_tool_call_output",
    ) or isinstance(row.get("toolResponse"), dict):
        return True
    pay = row.get("payload") if isinstance(row.get("payload"), dict) else None
    if kind == "response_item" and pay:
        pay_type = str(pay.get("type") or "").lower()
        if pay_type in (
            "function_call_output",
            "custom_tool_call_output",
            "local_shell_call_output",
            "web_search_call_output",
            "tool_search_output",
        ) or pay_type.endswith("_call_output"):
            return True
    msg = row.get("message") if isinstance(row.get("message"), dict) else row
    role = str(msg.get("role") or kind).lower()
    if role == "tool":
        return True
    content = msg.get("content")
    if isinstance(content, list):
        return any(
            isinstance(blk, dict) and str(blk.get("type") or "").lower() in ("tool_result", "server_tool_result")
            for blk in content
        )
    return False


def _row_dispatches_tool(row: dict[str, Any]) -> bool:
    """判定单条转录记录是否为一次工具派发步骤（仅计派发不重复计回执）。"""
    kind = str(row.get("type") or "").casefold()
    if kind.startswith("api-request"):
        return False
    pay = row.get("payload") if isinstance(row.get("payload"), dict) else None
    if kind in ("cortex_step_type_tool_call", "tool_call", "commandexecution", "mcptoolcall", "subagentactivity"):
        return True
    if kind == "response_item" and pay:
        return str(pay.get("type") or "").lower() in ("function_call", "custom_tool_call", "local_shell_call", "web_search_call")
    if kind in ("cortex_step_type_planner_response", "planner_response", "model_response") or isinstance(row.get("plannerResponse"), dict):
        pr = row.get("plannerResponse") if isinstance(row.get("plannerResponse"), dict) else row
        return bool(pr.get("tool_calls") or pr.get("toolCalls") or isinstance(pr.get("toolCall"), dict) or isinstance(row.get("toolCall"), dict))
    msg = row.get("message") if isinstance(row.get("message"), dict) else row
    if str(msg.get("role") or kind).lower() in ("assistant", "model", "agent"):
        if msg.get("tool_calls") or msg.get("toolCalls"):
            return True
        content = msg.get("content")
        if isinstance(content, list):
            return any(isinstance(b, dict) and str(b.get("type") or "").lower() in ("tool_use", "server_tool_use") for b in content)
    return False


def _extract_checklist_statuses(row: dict[str, Any]) -> list[str] | None:
    """提取单条转录记录中 update_steps 清单工具调用的最新条目状态列表（复用单源 _row_tool_calls）。"""
    latest_statuses: list[str] | None = None
    for tn, raw_args in _row_tool_calls(row):
        if tn != "update_steps" or not isinstance(raw_args, dict):
            continue
        steps = raw_args.get("steps")
        if not isinstance(steps, list) or not steps:
            continue
        statuses = [
            str(item.get("status") or "").strip().lower()
            for item in steps
            if isinstance(item, dict) and str(item.get("status") or "").strip()
        ]
        if statuses:
            latest_statuses = statuses
    return latest_statuses


_PLAN_ENTER_TOOLS = frozenset({"enter_plan_mode", "enterplanmode"})
_PLAN_EXIT_TOOLS = frozenset({"exit_plan_mode", "exitplanmode"})
_WORKSPACE_WRITE_TOOLS = frozenset({
    "write_file",
    "edit_file",
    "replace_file_content",
    "multi_replace_file_content",
    "apply_patch",
    "patch",
    "write",
    "edit",
    "multiedit",
})


def _tool_call_entry_args(tc: Any) -> Any:
    """提取工具调用条目的参数负载（兼容 dict 与 JSON 字符串）。"""
    if not isinstance(tc, dict):
        return None
    raw_args = tc.get("args")
    if raw_args is None:
        raw_args = tc.get("arguments")
    if raw_args is None:
        raw_args = tc.get("input")
    if raw_args is None and isinstance(tc.get("function"), dict):
        raw_args = tc["function"].get("arguments")
    if isinstance(raw_args, str):
        try:
            raw_args = json.loads(raw_args)
        except ValueError:
            return None
    return raw_args


def _is_ephemeral_plan_file_target(raw_args: Any) -> bool:
    """判定文件写入调用目标是否为 Antigravity 侧边栏、会话草稿或 Claude Code 会话级临时计划文件。"""
    if not isinstance(raw_args, dict):
        return False
    for key in ("Path", "path", "file_path", "target_file", "TargetFile"):
        val = raw_args.get(key)
        if not isinstance(val, str) or not val.strip():
            continue
        norm = val.strip().replace("\\", "/").lower()
        if ".." in norm.split("/"):
            continue
        base = norm.rsplit("/", 1)[-1]
        is_plan_basename = (
            base in ("implementation_plan.md", "plan.md")
            or base.startswith("plan_")
            or base.endswith("_plan.md")
        )
        if "/.gemini/antigravity/brain/" in norm or norm.startswith(".gemini/antigravity/brain/"):
            if is_plan_basename or base == "task.md":
                return True
            after_brain = norm.split(".gemini/antigravity/brain/", 1)[1]
            brain_parts = [p for p in after_brain.split("/") if p]
            if len(brain_parts) >= 3 and brain_parts[1] == "scratch":
                return True
        if ("/.claude/plans/" in norm or norm.startswith(".claude/plans/")) and base.endswith(".md"):
            return True
    return False


def _row_tool_calls(row: dict[str, Any]) -> list[tuple[str, Any]]:
    """提取单条转录记录中所有工具调用的 (归一化名称, 参数对象) 列表。"""
    kind = str(row.get("type") or "").casefold()
    if kind.startswith("api-request"):
        return []
    candidates: list[Any] = []
    for key in ("tool_calls", "toolCalls"):
        val = row.get(key)
        if isinstance(val, list):
            candidates.extend(val)
    pr = row.get("plannerResponse")
    if isinstance(pr, dict):
        for key in ("tool_calls", "toolCalls"):
            val = pr.get(key)
            if isinstance(val, list):
                candidates.extend(val)
        if isinstance(pr.get("toolCall"), dict):
            candidates.append(pr["toolCall"])
    if isinstance(row.get("toolCall"), dict):
        candidates.append(row["toolCall"])
    if kind in ("tool_call", "cortex_step_type_tool_call"):
        candidates.append(row)
    elif kind == "response_item":
        pay = row.get("payload")
        if isinstance(pay, dict) and str(pay.get("type") or "").lower() in (
            "function_call",
            "custom_tool_call",
            "local_shell_call",
            "web_search_call",
        ):
            candidates.append(pay)
    msg = row.get("message")
    if isinstance(msg, dict):
        for key in ("tool_calls", "toolCalls"):
            val = msg.get(key)
            if isinstance(val, list):
                candidates.extend(val)
        if isinstance(msg.get("toolCall"), dict):
            candidates.append(msg["toolCall"])
        content = msg.get("content")
        if isinstance(content, list):
            for blk in content:
                if isinstance(blk, dict) and str(blk.get("type") or "").lower() in ("tool_use", "server_tool_use"):
                    candidates.append(blk)
    calls: list[tuple[str, Any]] = []
    for tc in candidates:
        nm = _tool_call_entry_name(tc).casefold()
        if nm:
            calls.append((nm.rsplit(":", 1)[-1].rsplit(".", 1)[-1], _tool_call_entry_args(tc)))
    return calls


def _row_has_plan_marker(row: dict[str, Any]) -> bool:
    """判定转录行是否处于原生规划模式（含 /plan、<PLAN> 与 Claude permissionMode==plan）。"""
    if str(row.get("permissionMode") or "").strip().casefold() == "plan":
        return True
    ui = row.get("userInput") if isinstance(row.get("userInput"), dict) else row
    raw_source = ui.get("items") or ui.get("content") or ui.get("text")
    if not raw_source and ui is not row:
        raw_source = row.get("items") or row.get("content") or row.get("text")
    if not raw_source and isinstance(row.get("message"), dict):
        raw_source = row["message"].get("content") or row["message"].get("text")
    if not raw_source and isinstance(row.get("payload"), dict):
        raw_source = row["payload"].get("content") or row["payload"].get("message")
    raw_text = _all_raw_text(raw_source)
    low = raw_text.casefold()
    return "<plan>" in low or bool(re.search(r"(?:^|[\s>])/plan(?:\s|$|<)", low))


def _boundary_digest(fp: Any, end: int) -> str:
    """只抽取已读区间的首尾各 512 字节，识别截断后重新增长的转录。"""
    fp.seek(0)
    first = fp.read(min(512, end))
    fp.seek(max(len(first), end - 512))
    return hashlib.sha256(first + fp.read(end - fp.tell())).hexdigest()


def _nonneg_int(val: Any) -> int:
    return val if type(val) is int and val >= 0 else 0


def _extract_row_context_tokens(row: dict[str, Any]) -> int | None:
    """提取单步上下文窗口占用 token 数（Antigravity、Claude 与 Codex 单步口径，忽略累计计费字段）。"""
    kind = str(row.get("type") or "").strip().casefold()
    pay = row.get("payload") if isinstance(row.get("payload"), dict) else None
    if kind == "token_count" or (
        kind == "event_msg" and pay and str(pay.get("type") or "").strip().casefold() == "token_count"
    ):
        node = pay if (kind == "event_msg" and pay) else row
        info = node.get("info")
        if isinstance(info, dict):
            last_u = info.get("last_token_usage")
            if isinstance(last_u, dict) and type(last_u.get("input_tokens")) is int and last_u["input_tokens"] >= 0:
                return last_u["input_tokens"]
        return None
    msg = row.get("message")
    if isinstance(msg, dict) and isinstance(msg.get("usage"), dict):
        u = msg["usage"]
        cc_keys = ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
        if any(type(u.get(k)) is int and u[k] >= 0 for k in cc_keys):
            return sum(_nonneg_int(u.get(k)) for k in cc_keys)
    pr = row.get("plannerResponse") if isinstance(row.get("plannerResponse"), dict) else None
    agy_sources = (row, pr) if pr is not None else (row,)
    agy_keys = ("input_tokens", "cache_read_tokens", "inputTokens", "cacheReadTokens")
    if any(type(src.get(k)) is int and src[k] >= 0 for src in agy_sources for k in agy_keys):
        inp = max(
            (_nonneg_int(src.get(k)) for src in agy_sources for k in ("input_tokens", "inputTokens")),
            default=0,
        )
        cache_r = max(
            (_nonneg_int(src.get(k)) for src in agy_sources for k in ("cache_read_tokens", "cacheReadTokens")),
            default=0,
        )
        return inp + cache_r
    return None


def inspect_turn_activity(
    path: Path,
    session_id: str = "",
    prev_cursor: dict[str, Any] | None = None,
    *,
    _path_verified: bool = False,
) -> dict[str, Any]:
    """单遍增量统计本会话用户轮次、工具步数、单步上下文 token、清单状态、规划只读态、CHECKPOINT 与 [plan review] 步号。"""
    empty: dict[str, Any] = {
        "user_turn_count": 0,
        "substantive_user_turns": 0,
        "turn_tool_steps": 0,
        "total_tool_steps": 0,
        "checkpoint_count": 0,
        "latest_context_tokens": 0,
        "latest_plan_review_step": -1,
        "latest_checkpoint_step": -1,
        "checklist_seen_in_turn": False,
        "checklist_in_progress": False,
        "checklist_completed_seq": -1,
        "plan_mode_requested": False,
        "turn_has_write_or_exit": False,
        "turn_is_readonly_plan": False,
        "turn_launched_async_orchestration": False,
        "file_size": 0,
        "scan_offset": 0,
        "last_user_digest": "",
        "seen_user_step_keys": [],
    }
    if not path:
        return empty
    target = resolve_transcript_target(Path(path), verified=_path_verified)
    if target is None:
        return empty
    fs_target = core.win_fs_path(target)
    is_zst = _is_zstd_transcript(target)

    try:
        st_info = fs_target.stat()
        file_size = st_info.st_size
    except OSError:
        return empty

    user_turn_count = 0
    substantive_user_turns = 0
    turn_tool_steps = 0
    total_tool_steps = 0
    checkpoint_count = 0
    latest_context_tokens = 0
    latest_plan_review_step = -1
    latest_checkpoint_step = -1
    checklist_seen_in_turn = False
    checklist_in_progress = False
    checklist_completed_seq = -1
    plan_mode_requested = False
    turn_has_write_or_exit = False
    turn_launched_async_orchestration = False
    frames = _UserFrames(session_id)
    file_id = hashlib.sha256(
        os.fsencode(os.path.normcase(str(target)))
        + f":{st_info.st_dev}:{st_info.st_ino}:{session_id}".encode()
    ).hexdigest()
    identity = {"file_id": file_id, "mtime_ns": st_info.st_mtime_ns, "ctime_ns": st_info.st_ctime_ns}
    reset = False
    start_offset = 0

    if isinstance(prev_cursor, dict):
        prev_off = prev_cursor.get("scan_offset")
        has_v652_keys = all(
            k in prev_cursor
            for k in ("total_tool_steps", "checkpoint_count", "latest_context_tokens", "seen_user_step_keys")
        )
        if is_zst:
            valid = (
                type(prev_off) is int
                and prev_off > 0
                and prev_cursor.get("file_id") == file_id
                and prev_cursor.get("mtime_ns") == st_info.st_mtime_ns
                and prev_cursor.get("ctime_ns") == st_info.st_ctime_ns
            )
            reset = bool(prev_off and not valid)
        else:
            valid = type(prev_off) is int and 0 < prev_off <= file_size and prev_cursor.get("file_id") == file_id
            if valid and prev_off == file_size:
                valid = (
                    prev_cursor.get("mtime_ns") == st_info.st_mtime_ns
                    and prev_cursor.get("ctime_ns") == st_info.st_ctime_ns
                )
            elif valid:
                try:
                    with fs_target.open("rb") as probe:
                        valid = _boundary_digest(probe, prev_off) == prev_cursor.get("boundary_digest")
                except OSError:
                    return empty
            reset = bool(prev_off and not valid)
        if valid and (
            not has_v652_keys
            or (prev_cursor.get("pending_card") and not isinstance(prev_cursor.get("pending_card_session"), str))
        ):
            valid = False
        if valid:
            start_offset = prev_off
            user_turn_count = int(prev_cursor.get("user_turn_count", 0))
            substantive_user_turns = int(prev_cursor.get("substantive_user_turns", 0))
            turn_tool_steps = int(prev_cursor.get("turn_tool_steps", 0))
            total_tool_steps = int(prev_cursor.get("total_tool_steps", 0))
            checkpoint_count = int(prev_cursor.get("checkpoint_count", 0))
            latest_context_tokens = int(prev_cursor.get("latest_context_tokens", 0))
            latest_plan_review_step = int(prev_cursor.get("latest_plan_review_step", -1))
            latest_checkpoint_step = int(prev_cursor.get("latest_checkpoint_step", -1))
            checklist_seen_in_turn = bool(prev_cursor.get("checklist_seen_in_turn", False))
            checklist_in_progress = bool(prev_cursor.get("checklist_in_progress", False))
            checklist_completed_seq = int(prev_cursor.get("checklist_completed_seq", -1))
            plan_mode_requested = bool(prev_cursor.get("plan_mode_requested", False))
            turn_has_write_or_exit = bool(prev_cursor.get("turn_has_write_or_exit", False))
            turn_launched_async_orchestration = bool(prev_cursor.get("turn_launched_async_orchestration", False))
            frames.last_digest = str(prev_cursor.get("last_user_digest") or "")
            raw_seen = prev_cursor.get("seen_user_step_keys")
            if isinstance(raw_seen, list):
                frames.seen = dict.fromkeys(s for s in raw_seen[-4096:] if isinstance(s, str) and s)
            raw_pcard = prev_cursor.get("pending_card")
            card_session = prev_cursor.get("pending_card_session")
            if (
                isinstance(raw_pcard, list)
                and len(raw_pcard) == 2
                and all(isinstance(x, str) for x in raw_pcard)
                and raw_pcard[0] in _QUESTION_CARD_NAMES
                and isinstance(card_session, str)
                and (not session_id or card_session == session_id)
            ):
                frames.pending = (raw_pcard[0], raw_pcard[1])
                frames.pending_session = card_session
            if is_zst or start_offset == file_size:
                return {
                    "user_turn_count": user_turn_count,
                    "substantive_user_turns": substantive_user_turns,
                    "turn_tool_steps": turn_tool_steps,
                    "total_tool_steps": total_tool_steps,
                    "checkpoint_count": checkpoint_count,
                    "latest_context_tokens": latest_context_tokens,
                    "latest_plan_review_step": latest_plan_review_step,
                    "latest_checkpoint_step": latest_checkpoint_step,
                    "checklist_seen_in_turn": checklist_seen_in_turn,
                    "checklist_in_progress": checklist_in_progress,
                    "checklist_completed_seq": checklist_completed_seq,
                    "plan_mode_requested": plan_mode_requested,
                    "turn_has_write_or_exit": turn_has_write_or_exit,
                    "turn_is_readonly_plan": bool(plan_mode_requested and not turn_has_write_or_exit),
                    "turn_launched_async_orchestration": turn_launched_async_orchestration,
                    "file_size": file_size,
                    "scan_offset": start_offset,
                    "last_user_digest": frames.last_digest,
                    "seen_user_step_keys": list(frames.seen),
                    "pending_card": list(frames.pending) if frames.pending else None,
                    "pending_card_session": frames.pending_session,
                    "boundary_digest": prev_cursor.get("boundary_digest", ""),
                    "cursor_reset": False,
                    **identity,
                }

    scan_offset = start_offset
    boundary = ""
    try:
        if is_zst:
            line_iter: Iterator[tuple[int, int, bytes, bool]] = _iter_zstd_lf_lines(target)
            ctx_mgr: Any = contextlib.nullcontext()
        else:
            fp = fs_target.open("rb")
            ctx_mgr = fp
            line_iter = core.iter_jsonl_lf_lines(fp, start_offset=start_offset)
        with ctx_mgr:
            for _s, line_end, raw_line, complete in line_iter:
                if not complete:
                    break
                scan_offset = line_end
                row, raw_utext, card_ans = frames.consume(raw_line)
                if row is None:
                    continue
                kind_raw = str(row.get("type") or "").strip()
                kind_u = kind_raw.upper()
                if kind_u in ("CHECKPOINT", "CORTEX_STEP_TYPE_CHECKPOINT"):
                    try:
                        cp_step = int(row.get("step_index", -1))
                    except (TypeError, ValueError):
                        cp_step = -1
                    if cp_step < 0 or cp_step > latest_checkpoint_step:
                        checkpoint_count += 1
                    if cp_step > latest_checkpoint_step:
                        latest_checkpoint_step = cp_step
                    continue
                ctx_tok = _extract_row_context_tokens(row)
                if ctx_tok is not None and ctx_tok > 0:
                    latest_context_tokens = ctx_tok
                utext = card_ans or raw_utext
                if utext:
                    user_turn_count += 1
                    if card_ans or not is_low_signal_ping(utext):
                        substantive_user_turns += 1
                    perm_u = str(row.get("permissionMode") or "").strip().casefold()
                    if not card_ans and _row_has_plan_marker(row):
                        plan_mode_requested = True
                    elif perm_u in ("default", "acceptedits", "bypasspermissions", "dontask"):
                        plan_mode_requested = False
                    turn_tool_steps = 0
                    turn_has_write_or_exit = False
                    turn_launched_async_orchestration = False
                    latest_plan_review_step = -1
                    checklist_seen_in_turn = False
                    checklist_in_progress = False
                    checklist_completed_seq = -1
                    continue
                if kind_u in ("SYSTEM_MESSAGE", "CORTEX_STEP_TYPE_SYSTEM_MESSAGE"):
                    if _is_reactive_wakeup_row(row):
                        continue
                    sys_content = str(row.get("content") or "")
                    sys_low = sys_content.casefold()
                    if "plan mode is off" in sys_low:
                        plan_mode_requested = False
                    elif "plan mode is on" in sys_low or "<plan_execute_protocol>" in sys_low:
                        plan_mode_requested = True
                    if "[plan review]" in sys_content:
                        try:
                            step = int(row.get("step_index", line_end))
                        except (TypeError, ValueError):
                            step = line_end
                        if step > latest_plan_review_step:
                            latest_plan_review_step = step
                    continue
                perm_mode = str(row.get("permissionMode") or "").strip().casefold()
                if perm_mode == "plan":
                    plan_mode_requested = True
                elif perm_mode in ("default", "acceptedits", "bypasspermissions", "dontask"):
                    plan_mode_requested = False
                dispatches_tool = _row_dispatches_tool(row)
                if dispatches_tool:
                    turn_tool_steps += 1
                    total_tool_steps += 1
                tool_calls = _row_tool_calls(row)
                if tool_calls:
                    for tn, targs in tool_calls:
                        if tn in _PLAN_EXIT_TOOLS:
                            turn_has_write_or_exit = True
                            plan_mode_requested = False
                        elif tn in _WORKSPACE_WRITE_TOOLS:
                            if not _is_ephemeral_plan_file_target(targs):
                                turn_has_write_or_exit = True
                                plan_mode_requested = False
                        elif tn in _PLAN_ENTER_TOOLS:
                            plan_mode_requested = True
                            turn_has_write_or_exit = False
                        elif tn in ("swarm_wait", "run_workflow", "schedule", "invoke_subagent", "send_message"):
                            turn_launched_async_orchestration = True
                        elif tn == "swarm":
                            action = str(targs.get("action") or "").strip().casefold() if isinstance(targs, dict) else ""
                            if action == "add":
                                turn_launched_async_orchestration = True
                            elif action == "kill":
                                turn_launched_async_orchestration = False
                statuses = _extract_checklist_statuses(row)
                if statuses is not None:
                    checklist_seen_in_turn = True
                    if any(s in ("pending", "in_progress") for s in statuses):
                        checklist_in_progress = True
                        checklist_completed_seq = -1
                    elif all(s in ("done", "skipped", "failed") for s in statuses):
                        checklist_in_progress = False
                        checklist_completed_seq = line_end
            if not is_zst:
                boundary = _boundary_digest(ctx_mgr, scan_offset)
    except OSError:
        return empty
    return {
        "user_turn_count": user_turn_count,
        "substantive_user_turns": substantive_user_turns,
        "turn_tool_steps": turn_tool_steps,
        "total_tool_steps": total_tool_steps,
        "checkpoint_count": checkpoint_count,
        "latest_context_tokens": latest_context_tokens,
        "latest_plan_review_step": latest_plan_review_step,
        "latest_checkpoint_step": latest_checkpoint_step,
        "checklist_seen_in_turn": checklist_seen_in_turn,
        "checklist_in_progress": checklist_in_progress,
        "checklist_completed_seq": checklist_completed_seq,
        "plan_mode_requested": plan_mode_requested,
        "turn_has_write_or_exit": turn_has_write_or_exit,
        "turn_is_readonly_plan": bool(plan_mode_requested and not turn_has_write_or_exit),
        "turn_launched_async_orchestration": turn_launched_async_orchestration,
        "file_size": file_size,
        "scan_offset": scan_offset,
        "last_user_digest": frames.last_digest,
        "seen_user_step_keys": list(frames.seen),
        "pending_card": list(frames.pending) if frames.pending else None,
        "pending_card_session": frames.pending_session,
        "boundary_digest": boundary,
        "cursor_reset": reset,
        **identity,
    }


def latest_user_turn_offset(path: Path, session_id: str = "", *, _path_verified: bool = False) -> int:
    """扫描转录尾部最近一条非旁路用户输入或异步唤醒记录的字节偏移（未命中返回 -1）。"""
    target = resolve_transcript_target(Path(path) if path else None, verified=_path_verified)
    if target is None:
        return -1
    fs_target = core.win_fs_path(target)
    latest_offset = -1
    seen: dict[str, None] = {}
    try:
        if _is_zstd_transcript(target):
            line_iter: Iterator[tuple[int, int, bytes, bool]] = _iter_zstd_lf_lines(
                target, tail_bytes=_AGY_OBLIGATION_TAIL_BYTES
            )
            ctx_mgr: Any = contextlib.nullcontext()
        else:
            size = fs_target.stat().st_size
            start = max(0, size - _AGY_OBLIGATION_TAIL_BYTES)
            fp = fs_target.open("rb")
            ctx_mgr = fp
            if start > 0:
                fp.seek(start - 1)
                fp.readline()
            line_iter = core.iter_jsonl_lf_lines(fp, start_offset=fp.tell())
        with ctx_mgr:
            for line_start, _line_end, raw_line, _complete in line_iter:
                if not raw_line.strip():
                    continue
                try:
                    row = json.loads(raw_line.decode("utf-8", errors="replace"))
                except (ValueError, RecursionError):
                    continue
                if not isinstance(row, dict) or not _same_session(row, session_id) or _is_auxiliary_row(row, include_host_steps=False):
                    continue
                text = _record_user_text(row, session_id)
                if text and _repeated_step(row, _turn_digest(row, text), seen):
                    continue
                if text or _is_reactive_wakeup_row(row):
                    latest_offset = line_start
    except OSError:
        return -1
    return latest_offset


def inspect_last_assistant_turn(path: Path, session_id: str = "", *, _path_verified: bool = False) -> tuple[str, bool, bool, bool]:
    """检查转录最后一轮助手回复，返回 (visible_text, has_reasoning, has_tool_call, was_interrupted)。"""
    target = resolve_transcript_target(Path(path) if path else None, verified=_path_verified)
    if target is None:
        return "", False, False, False
    fs_target = core.win_fs_path(target)
    visible_parts: list[str] = []
    seen: dict[str, None] = {}
    has_thought = False
    has_tool_call = False
    interrupted = False

    def _reset_after_tool() -> None:
        nonlocal has_thought, has_tool_call
        visible_parts.clear()
        has_thought = False
        has_tool_call = False

    try:
        if _is_zstd_transcript(target):
            line_iter: Iterator[tuple[int, int, bytes, bool]] = _iter_zstd_lf_lines(target, tail_bytes=262144)
            ctx_mgr: Any = contextlib.nullcontext()
        else:
            size = fs_target.stat().st_size
            start = max(0, size - 262144)
            fp = fs_target.open("rb")
            ctx_mgr = fp
            if start > 0:
                fp.seek(start - 1)
                fp.readline()
            line_iter = core.iter_jsonl_lf_lines(fp, start_offset=fp.tell())
        with ctx_mgr:
            for _s, _e, raw_line, _c in line_iter:
                if not raw_line.strip():
                    continue
                try:
                    row = json.loads(raw_line.decode("utf-8", errors="replace"))
                except (ValueError, RecursionError):
                    continue
                if not isinstance(row, dict) or not _same_session(row, session_id):
                    continue
                if _is_auxiliary_row(row, include_host_steps=False):
                    continue
                text = _record_user_text(row, session_id)
                if text and _repeated_step(row, _turn_digest(row, text), seen):
                    continue
                if text or _is_reactive_wakeup_row(row):
                    _reset_after_tool()
                    interrupted = False
                    continue
                if _is_auxiliary_row(row, include_host_steps=True):
                    continue
                kind = str(row.get("type") or "").casefold()
                row_intr = _row_interrupted(row)
                if row_intr:
                    interrupted = True
                if _is_tool_response_row(row):
                    _reset_after_tool()
                    if not row_intr:
                        interrupted = False
                    continue
                pay = row.get("payload") if isinstance(row.get("payload"), dict) else None
                if kind in ("cortex_step_type_tool_call", "tool_call"):
                    has_tool_call = True
                    if not row_intr:
                        interrupted = False
                elif kind == "event_msg" and pay:
                    pay_kind = str(pay.get("type") or "").lower()
                    if pay_kind == "agent_message" and isinstance(pay.get("message"), str) and pay["message"].strip():
                        if has_tool_call:
                            _reset_after_tool()
                        visible_parts.append(pay["message"].strip())
                        has_tool_call = False
                        if not row_intr:
                            interrupted = False
                    elif pay_kind == "agent_reasoning":
                        if has_tool_call:
                            _reset_after_tool()
                        has_thought = True
                        if not row_intr:
                            interrupted = False
                    elif pay_kind == "turn_aborted":
                        interrupted = True
                elif kind == "response_item" and pay:
                    pay_type = str(pay.get("type") or "").lower()
                    if pay_type in ("function_call", "custom_tool_call", "local_shell_call", "web_search_call"):
                        if _has_reasoning(pay):
                            has_thought = True
                        has_tool_call = True
                        if not row_intr:
                            interrupted = False
                    elif pay_type == "message" and str(pay.get("role") or "").lower() == "assistant":
                        if has_tool_call:
                            _reset_after_tool()
                        if _has_reasoning(pay):
                            has_thought = True
                        txt = _blocks_to_text(pay.get("content")).strip()
                        if txt:
                            visible_parts.append(txt)
                        has_tool_call = False
                        if not row_intr:
                            interrupted = False
                    elif pay_type == "reasoning" or _has_reasoning(pay):
                        if has_tool_call:
                            _reset_after_tool()
                        has_thought = True
                        if not row_intr:
                            interrupted = False
                elif kind in ("cortex_step_type_planner_response", "planner_response", "model_response") or isinstance(row.get("plannerResponse"), dict):
                    if has_tool_call:
                        _reset_after_tool()
                    pr = row.get("plannerResponse") if isinstance(row.get("plannerResponse"), dict) else row
                    if _has_reasoning(pr) or (pr is not row and _has_reasoning(row)):
                        has_thought = True
                    step_has_tool = bool(
                        pr.get("tool_calls")
                        or pr.get("toolCalls")
                        or isinstance(pr.get("toolCall"), dict)
                        or isinstance(row.get("toolCall"), dict)
                    )
                    has_tool_call = step_has_tool
                    if not row_intr:
                        interrupted = False
                    txt = str(pr.get("response") or pr.get("text") or _blocks_to_text(pr.get("content")) or "").strip()
                    if txt:
                        visible_parts.append(txt)
                else:
                    msg = row.get("message") if isinstance(row.get("message"), dict) else row
                    if str(msg.get("role") or kind).lower() in ("assistant", "model", "agent"):
                        if has_tool_call:
                            _reset_after_tool()
                        if _has_reasoning(msg) or (msg is not row and _has_reasoning(row)):
                            has_thought = True
                        step_has_tool = bool(
                            msg.get("tool_calls") or msg.get("toolCalls") or isinstance(msg.get("toolCall"), dict)
                        )
                        content = msg.get("content")
                        if isinstance(content, list):
                            for blk in content:
                                if isinstance(blk, dict):
                                    if _has_reasoning(blk):
                                        has_thought = True
                                    if str(blk.get("type") or "").lower() in ("tool_use", "server_tool_use"):
                                        step_has_tool = True
                        has_tool_call = step_has_tool
                        if not row_intr:
                            interrupted = False
                        txt = _blocks_to_text(content).strip()
                        if txt:
                            visible_parts.append(txt)
    except OSError:
        return "", False, False, False
    return "\n".join(visible_parts).strip(), has_thought, has_tool_call, interrupted


def _all_raw_text(content: Any) -> str:
    """提取未剥离宿主元数据的原始文本片段，用于识别宿主附加标记。"""
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    parts: list[str] = []
    for item in content:
        if isinstance(item, str):
            parts.append(item)
        elif isinstance(item, dict):
            for key in ("text", "content"):
                val = item.get(key)
                if isinstance(val, str) and val:
                    parts.append(val)
                    break
    return "\n".join(parts)


def _tool_call_entry_name(entry: Any) -> str:
    if not isinstance(entry, dict):
        return ""
    for key in ("name", "tool_name", "toolName", "tool"):
        val = entry.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    fn = entry.get("function")
    if isinstance(fn, dict):
        val = fn.get("name")
        if isinstance(val, str) and val.strip():
            return val.strip()
    return ""


_GRILL_ME_META_RE = re.compile(
    r"<ADDITIONAL_METADATA\b[^>]*>(?:(?!</ADDITIONAL_METADATA>)[\s\S])*?"
    r"<GRILL_ME\b[^>]*>(?:\s*(?!(?:off|false|0|no|disabled)\s*</GRILL_ME\b)[\s\S]*?</GRILL_ME\s*>)?",
    re.I,
)
_GRILL_ME_OFF_META_RE = re.compile(
    r"<GRILL_ME\b[^>]*>\s*(?:off|false|0|no|disabled)\s*</GRILL_ME\s*>",
    re.I,
)
_GRILL_ME_FIRST_LINE_RE = re.compile(r"^[ \t]*(?:/[A-Za-z0-9_.-]+[ \t]+)*/grill-me(?:[ \t]|$)", re.I)
_DELEGATED_MODE_META_RE = re.compile(
    r"(?:<ADDITIONAL_METADATA\b[^>]*>(?:(?!</ADDITIONAL_METADATA>)[\s\S])*?<(?:TEAMWORK|BOOST|SWARM)\b[^>]*>"
    r"|native_swarm[\\/]SKILL\.md)",
    re.I,
)
_DELEGATED_MODE_FIRST_LINE_RE = re.compile(
    r"^[ \t]*(?:/[A-Za-z0-9_.-]+[ \t]+)*/(?:teamwork|boost|swarm)(?:[ \t]|$)",
    re.I,
)
_ORCHESTRATION_OR_HANDOFF_TOOLS = frozenset({
    "swarm",
    "swarm_wait",
    "post_message",
    "run_workflow",
    "exit_plan_mode",
    "exitplanmode",
})


def _detect_agy_grill_and_delegated(raw_text: str) -> tuple[bool, bool]:
    """仅识别宿主在 <USER_REQUEST> 外层注入的激活态 <GRILL_ME> 或用户输入首行显式 /grill-me 命令。"""
    norm = _AGY_SYSTEM_WRAPPER_RE.sub("", raw_text.replace("\r\n", "\n").replace("\r", "\n")).strip()
    m_req = _USER_REQ_SPLIT_RE.match(norm)
    if m_req and _is_single_user_request_envelope(m_req.group(2)):
        host_meta = m_req.group(1) + "\n" + m_req.group(3)
        user_body = m_req.group(2)
        if user_body.startswith("\n"):
            user_body = user_body[1:]
    else:
        host_meta = "\n".join(
            m.group(0)
            for m in re.finditer(
                r"(?m)^[ \t]*<ADDITIONAL_METADATA\b[^>]*>[\s\S]*?</ADDITIONAL_METADATA\s*>",
                norm,
                re.I,
            )
        )
        user_body = norm
    first_line = user_body.split("\n", 1)[0]
    has_meta_grill = bool(_GRILL_ME_META_RE.search(host_meta) and not _GRILL_ME_OFF_META_RE.search(host_meta))
    has_slash_grill = bool(_GRILL_ME_FIRST_LINE_RE.match(first_line))
    has_delegated = bool(
        _DELEGATED_MODE_META_RE.search(host_meta)
        or "native_swarm/skill.md" in norm.replace("\\", "/").casefold()
        or _DELEGATED_MODE_FIRST_LINE_RE.match(first_line)
    )
    return (has_meta_grill or has_slash_grill), has_delegated


def inspect_agy_question_obligation(path: Path, session_id: str = "", *, _path_verified: bool = False) -> tuple[bool, bool, int]:
    """扫描 Antigravity 转录尾部，返回 (turn_has_grill_me, turn_called_ask_question, latest_user_offset)。"""
    target = resolve_transcript_target(Path(path) if path else None, verified=_path_verified)
    if target is None:
        return False, False, -1
    fs_target = core.win_fs_path(target)
    turn_has_grill_me = False
    turn_has_delegated_mode = False
    turn_called_ask_question = False
    latest_user_offset = -1
    seen: dict[str, None] = {}
    try:
        if _is_zstd_transcript(target):
            line_iter: Iterator[tuple[int, int, bytes, bool]] = _iter_zstd_lf_lines(
                target, tail_bytes=_AGY_OBLIGATION_TAIL_BYTES
            )
            ctx_mgr: Any = contextlib.nullcontext()
        else:
            size = fs_target.stat().st_size
            start = max(0, size - _AGY_OBLIGATION_TAIL_BYTES)
            fp = fs_target.open("rb")
            ctx_mgr = fp
            if start > 0:
                fp.seek(start - 1)
                fp.readline()
            line_iter = core.iter_jsonl_lf_lines(fp, start_offset=fp.tell())
        with ctx_mgr:
            for line_start, _line_end, raw_line, _complete in line_iter:
                if not raw_line.strip():
                    continue
                try:
                    row = json.loads(raw_line.decode("utf-8", errors="replace"))
                except (ValueError, RecursionError):
                    continue
                if not isinstance(row, dict) or not _same_session(row, session_id):
                    continue
                if _is_auxiliary_row(row, include_host_steps=False):
                    continue
                if _is_reactive_wakeup_row(row):
                    latest_user_offset = line_start
                    turn_has_grill_me = False
                    turn_has_delegated_mode = False
                    turn_called_ask_question = False
                    continue
                kind = str(row.get("type") or "").casefold()
                if kind in ("cortex_step_type_user_input", "user_input"):
                    raw_text = _agy_user_body(row, session_id)
                    if not raw_text or _AGENT_RECEIPT_RE.match(raw_text):
                        continue
                    cleaned = clean_user_text(raw_text)
                    has_grill_tag, has_delegated_tag = _detect_agy_grill_and_delegated(raw_text)
                    if cleaned or has_grill_tag:
                        if _repeated_step(row, _turn_digest(row, cleaned or raw_text), seen):
                            continue
                        latest_user_offset = line_start
                        turn_has_grill_me = has_grill_tag and not bool(_GRILL_ME_END_RE.search(cleaned))
                        turn_has_delegated_mode = has_delegated_tag
                        turn_called_ask_question = False
                        continue
                if _is_auxiliary_row(row, include_host_steps=True):
                    continue
                row_calls = _row_tool_calls(row)
                if any(tn == "ask_question" for tn, _args in row_calls) or (
                    kind in ("ask_question", "cortex_step_type_ask_question") or isinstance(row.get("askQuestion"), dict)
                ):
                    turn_called_ask_question = True
                if turn_has_grill_me and row_calls:
                    for tn, targs in row_calls:
                        if tn in _ORCHESTRATION_OR_HANDOFF_TOOLS:
                            turn_has_grill_me = False
                            break
                        if tn == "invoke_subagent":
                            sub_type = (
                                str(targs.get("TypeName") or "").strip().casefold()
                                if isinstance(targs, dict)
                                else ""
                            )
                            if turn_has_delegated_mode or sub_type in ("teamwork", "project_orchestrator"):
                                turn_has_grill_me = False
                                break
    except OSError:
        return False, False, -1
    return turn_has_grill_me, turn_called_ask_question, latest_user_offset
