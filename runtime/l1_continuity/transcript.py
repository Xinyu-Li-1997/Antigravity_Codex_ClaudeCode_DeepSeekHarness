# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""三端（Antigravity、Codex、Claude Code）连续性钩子会话转录与 Codex 只读 SQLite 快照解析（不依赖云盘历史模块）。"""

from __future__ import annotations

import hashlib
import json
import ntpath
import os
import re
import stat
import sys
from pathlib import Path
from typing import Any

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
    r"<(think|thinking|analysis|reasoning|ide_opened_file|ide_selection|ide_diagnostics|"
    r"local-command-(?:stdout|stderr|caveat)|system-reminder|task-notification|"
    r"codex_internal_context|turn_aborted|developer_instructions|ADDITIONAL_METADATA|"
    r"USER_SETTINGS_CHANGE|SYSTEM_MESSAGE|environment_context|permissions instructions|"
    r"collaboration_mode|app-context|subagent_notification)\b[^>]*>.*?(?:</\1\s*>|\Z)",
    re.I | re.S,
)
_USER_REQ_ENVELOPE_RE = re.compile(r"\A\s*<USER_REQUEST>([\s\S]*)</USER_REQUEST>\s*\Z", re.I)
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
_AGY_OBLIGATION_TAIL_BYTES = 524288
_SQLITE_MAX_BYTES = 256 * 1024 * 1024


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


def clean_user_text(raw: Any) -> str:
    """提取真实用户输入文本，剥离宿主注入的系统上下文与模板头。"""
    if not isinstance(raw, str):
        return ""
    text = raw.replace("\r\n", "\n").replace("\r", "\n")
    text = _AGY_SYSTEM_WRAPPER_RE.sub("", text)
    text = _HOST_BLOCK_RE.sub("", text).strip()
    m = _USER_REQ_ENVELOPE_RE.match(text)
    if m and _is_single_user_request_envelope(m.group(1)):
        text = _HOST_BLOCK_RE.sub("", m.group(1)).strip()
    if not text or _AGY_SYSTEM_PREFIX_RE.fullmatch(text):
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


def submitted_user_text(payload: dict[str, Any]) -> str:
    """从 UserPromptSubmit 或 PreInvocation 钩子载荷提取当前轮次用户输入。"""
    for key in ("prompt", "user_prompt", "userPrompt", "message", "text", "lastUserInput"):
        val = payload.get(key)
        if isinstance(val, str):
            cleaned = clean_user_text(val)
            if cleaned:
                return cleaned
    ui = payload.get("userInput")
    if isinstance(ui, dict):
        for key in ("text", "prompt", "content", "items"):
            val = ui.get(key)
            cleaned = clean_user_text(_blocks_to_text(val))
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
    if row.get("isMeta") or row.get("isSidechain") or row.get("isCompactSummary") or row.get("hidden"):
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
_CARD_INCOMPLETE_TOKENS = _CARD_CANCEL_TOKENS | {"failed", "error"}
_CARD_ANSWER_RE = re.compile(r"(?m)^[ \t]*A1[ \t]*[:：][ \t]*")
_CARD_HOST_TAG_RE = re.compile(
    r"<(?:SYSTEM_MESSAGE|ADDITIONAL_METADATA|USER_SETTINGS_CHANGE|environment_context)\b",
    re.I,
)


def _extract_row_step_index(row: dict[str, Any]) -> int | None:
    raw = row.get("step_index")
    if type(raw) is int and raw >= 0:
        return raw
    if isinstance(raw, str):
        s = raw.strip()
        if s.isascii() and s.isdigit():
            return int(s, 10)
    return None


def _card_row_failed(obj: dict[str, Any]) -> bool:
    return (
        any(obj.get(k) for k in ("isError", "is_error", "error"))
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
    if all(isinstance(v, str) and v.strip() and v == vals[0] for v in vals):
        return vals[0]
    return None


def _card_entry_names(obj: dict[str, Any]) -> list[str]:
    fn = obj.get("function")
    raw_names = [obj[k] for k in ("name", "toolName", "tool_name") if k in obj]
    if isinstance(fn, dict) and "name" in fn:
        raw_names.append(fn["name"])
    out: list[str] = []
    for item in raw_names:
        if isinstance(item, str) and item.strip():
            out.append(item.strip().rsplit(":", 1)[-1].rsplit(".", 1)[-1].casefold())
        else:
            out.append("")
    return out


def _observe_question_card(
    row: dict[str, Any],
    pending: tuple[str, str] | None,
) -> tuple[str, tuple[str, str] | None]:
    """追踪相邻提问卡调用与 CORTEX_STEP_TYPE_GENERIC 结构化用户答复，返回 (answered_text, next_pending)。"""
    if _is_auxiliary_row(row, include_host_steps=False):
        if pending and not pending[1]:
            return "", None
        return "", pending
    raw_kind = str(row.get("type") or "").strip().casefold()
    tag = raw_kind.removeprefix("cortex_step_type_")
    if tag == "system_message":
        return "", pending
    prev_pending = pending
    if tag != "generic":
        if (
            prev_pending
            and prev_pending[1]
            and tag == "user_input"
            and str(row.get("content") or "").lstrip().startswith("[Message]")
        ):
            return "", prev_pending
        if "userInput" in row or str(row.get("role") or "").lower() in ("user", "human") or _card_row_failed(row):
            return "", None
        if tag in _QUESTION_CARD_NAMES or isinstance(row.get("askQuestion"), dict):
            nested = row.get("askQuestion")
            cname = tag if tag in _QUESTION_CARD_NAMES else "ask_question"
            parts = (row, nested) if isinstance(nested, dict) else (row,)
            if any(_card_row_failed(p) or any(n != cname for n in _card_entry_names(p)) for p in parts):
                return "", None
            cid = _card_call_id(*parts, allow_id=True)
            return "", ((cname, cid) if cid is not None else None)
        calls: list[dict[str, Any]] = []
        if isinstance(row.get("toolCall"), dict):
            calls.append(row["toolCall"])
        for container in (row, row.get("plannerResponse")):
            if isinstance(container, dict) and not _card_row_failed(container):
                for key in ("tool_calls", "toolCalls"):
                    if isinstance(container.get(key), list):
                        calls.extend(c for c in container[key] if isinstance(c, dict))
        if len(calls) == 1 and not _card_row_failed(calls[0]):
            names = _card_entry_names(calls[0])
            if names and names[0] in _QUESTION_CARD_NAMES and len(set(names)) == 1:
                owners = [row]
                if isinstance(row.get("plannerResponse"), dict):
                    owners.append(row["plannerResponse"])
                cid = _card_call_id(*owners, calls[0], allow_id=True)
                if cid is not None:
                    return "", (names[0], cid)
        return "", None

    if prev_pending is None or "userInput" in row or str(row.get("source") or "").casefold() not in ("", "model"):
        return "", None
    parts_g = [row, *(row[k] for k in ("tool_result", "toolResult") if isinstance(row.get(k), dict))]
    for obj in parts_g:
        if obj.get("isMeta") or obj.get("isSidechain") or obj.get("hidden"):
            return "", None
        if any(n != prev_pending[0] for n in _card_entry_names(obj)):
            return "", None
    if _card_call_id(*parts_g) != prev_pending[1]:
        return "", None
    states = {str(r[k]).casefold() for r in parts_g for k in ("status", "state") if k in r}
    if states != {"done"} or any(_card_row_failed(r) for r in parts_g):
        return "", None
    val = row.get("content")
    if not isinstance(val, str):
        return "", None
    body = _CARD_HOST_TAG_RE.split(val, maxsplit=1)[0]
    match = _CARD_ANSWER_RE.search(body)
    if not match or _CARD_ANSWER_RE.search(body, match.end()):
        return "", None
    ans = body[match.end():].rstrip()
    if not ans or ans[0].isspace() or ans.casefold() in _CARD_CANCEL_TOKENS:
        return "", None
    return f"【提问卡选择】\nA1: {ans}", None


def _record_user_text(row: dict[str, Any]) -> str:
    if _is_auxiliary_row(row, include_host_steps=True):
        return ""
    kind = str(row.get("type") or "").casefold()
    if kind in ("cortex_step_type_user_input", "user_input"):
        ui = row.get("userInput") if isinstance(row.get("userInput"), dict) else row
        return clean_user_text(_blocks_to_text(ui.get("items") or ui.get("content") or ui.get("text")))
    if kind == "event_msg":
        pay = row.get("payload")
        if isinstance(pay, dict) and pay.get("type") == "user_message":
            return clean_user_text(_blocks_to_text(pay.get("message")))
        return ""
    if kind == "response_item":
        pay = row.get("payload")
        if isinstance(pay, dict) and pay.get("type") == "message" and str(pay.get("role") or "").lower() in ("user", "human"):
            return clean_user_text(_blocks_to_text(pay.get("content")))
        return ""
    msg = row.get("message")
    if isinstance(msg, dict) and str(msg.get("role") or kind).lower() in ("user", "human"):
        return clean_user_text(_blocks_to_text(msg.get("content")))
    if str(row.get("role") or kind).lower() in ("user", "human"):
        return clean_user_text(_blocks_to_text(row.get("content") or row.get("text")))
    return ""


def _same_session(row: dict[str, Any], session_id: str) -> bool:
    if not session_id:
        return True
    return all(not isinstance(v, str) or not v.strip() or v.strip() == session_id
               for v in (row.get(k) for k in ("sessionId", "session_id", "conversationId", "thread_id")))


def extract_user_words_from_jsonl(path: Path, session_id: str = "") -> list[dict[str, str]]:
    """按严格 LF 分帧扫描 JSONL 转录，提取去重后的用户发言与提问卡结构化答复列表。"""
    if not path:
        return []
    target = core.strip_win_extended_drive(Path(path)).expanduser().absolute()
    fs_target = core.win_fs_path(target)
    if not (core.is_safe_local_path(target) and fs_target.is_file()):
        return []
    records: list[dict[str, str]] = []
    last_text = ""
    pending_card: tuple[str, str] | None = None
    seen_user_steps: dict[tuple[int, str], None] = {}
    try:
        with fs_target.open("rb") as fp:
            for _start, _end, raw_line, _complete in core.iter_jsonl_lf_lines(fp):
                if not raw_line.strip():
                    continue
                try:
                    row = json.loads(raw_line.decode("utf-8", errors="replace"))
                except (ValueError, RecursionError):
                    pending_card = None
                    continue
                if not isinstance(row, dict):
                    pending_card = None
                    continue
                if not _same_session(row, session_id):
                    continue
                raw_utext = _record_user_text(row)
                if raw_utext:
                    step_idx = _extract_row_step_index(row)
                    if step_idx is not None:
                        step_key = (step_idx, raw_utext)
                        if step_key in seen_user_steps:
                            continue
                        if len(seen_user_steps) >= 4096:
                            seen_user_steps.pop(next(iter(seen_user_steps)))
                        seen_user_steps[step_key] = None
                card_ans, pending_card = _observe_question_card(row, pending_card)
                if card_ans:
                    records.append({"content": card_ans, "timestamp": str(row.get("timestamp") or "")})
                    last_text = ""
                    continue
                if raw_utext:
                    if raw_utext != last_text:
                        records.append({"content": raw_utext, "timestamp": str(row.get("timestamp") or "")})
                        last_text = raw_utext
                    continue
                if not _is_auxiliary_row(row, include_host_steps=False) and (
                    _row_dispatches_tool(row) or _row_is_assistant_step(row)
                ):
                    last_text = ""
    except OSError:
        return []
    return records


def extract_codex_sqlite_user_words(session_id: str, codex_home: Path | None = None) -> list[dict[str, str]]:
    """复用 L0 只读 SQLite 快照原语执行 Codex 原话回溯（绝不直接写锁源库，不依赖 history 模块）。"""
    if not valid_session_id(session_id):
        return []
    import sqlite3

    home = core.strip_win_extended_drive(
        codex_home or Path(os.environ.get("CODEX_HOME") or (Path.home() / ".codex"))
    ).expanduser().absolute()
    if not (core.is_safe_local_path(home) and core.win_fs_path(home).is_dir()):
        return []

    for db_name in ("thread_history_1.sqlite", "codex.db", "state_5.sqlite"):
        db = home / db_name
        try:
            with core.readonly_sqlite_snapshot(db, max_bytes=_SQLITE_MAX_BYTES) as conn:
                tables = {
                    r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND rootpage>0")
                }
                for table in ("thread_items", "messages", "user_prompts", "prompts"):
                    if table not in tables:
                        continue
                    q_table = core.quote_sqlite_ident(table)
                    cols = {r[1] for r in conn.execute(f"PRAGMA table_info({q_table})")}
                    sid_col = next((c for c in ("thread_id", "session_id") if c in cols), None)
                    if not sid_col:
                        continue
                    order_col = next((c for c in ("rollout_ordinal", "created_at_ms", "timestamp") if c in cols), "rowid")
                    want = [
                        c for c in ("item_json", "role", "sender", "content", "prompt", "text", "body", "timestamp", "created_at_ms")
                        if c in cols
                    ]
                    if not want:
                        continue
                    q_want = ",".join(core.quote_sqlite_ident(c) for c in want)
                    q_sid = core.quote_sqlite_ident(sid_col)
                    q_order = "rowid" if order_col == "rowid" else core.quote_sqlite_ident(order_col)
                    rows = conn.execute(
                        f"SELECT {q_want} FROM {q_table} WHERE {q_sid}=? ORDER BY {q_order}",
                        (session_id,),
                    ).fetchall()
                    if not rows:
                        continue
                    out: list[dict[str, str]] = []
                    last_txt = ""
                    for tup in rows:
                        rec = dict(zip(want, tup))
                        txt = ""
                        if isinstance(rec.get("item_json"), str):
                            try:
                                parsed = json.loads(rec["item_json"])
                                if isinstance(parsed, dict):
                                    txt = _record_user_text(parsed)
                            except ValueError:
                                pass
                        if not txt:
                            role = str(rec.get("role") or rec.get("sender") or ("user" if table in ("user_prompts", "prompts") else "")).lower()
                            if role in ("user", "human"):
                                raw = rec.get("prompt") or rec.get("content") or rec.get("text") or rec.get("body")
                                txt = clean_user_text(raw)
                        if txt and txt != last_txt:
                            out.append({"content": txt, "timestamp": str(rec.get("timestamp") or rec.get("created_at_ms") or "")})
                            last_txt = txt
                    if out:
                        return out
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
    if kind in ("cortex_step_type_planner_response", "planner_response", "model_response") or isinstance(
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
    if kind in ("cortex_step_type_tool_call", "tool_call"):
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
    target = core.strip_win_extended_drive(Path(path)).expanduser().absolute()
    fs_target = core.win_fs_path(target)
    if not (_path_verified or (core.is_safe_local_path(target) and fs_target.is_file())):
        return empty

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
    last_user_digest = ""
    seen_user_step_keys: list[str] = []
    seen_user_step_set: set[str] = set()
    pending_card: tuple[str, str] | None = None
    file_id = hashlib.sha256(os.fsencode(os.path.normcase(str(target))) +
                             f":{st_info.st_dev}:{st_info.st_ino}:{session_id}".encode()).hexdigest()
    identity = {"file_id": file_id, "mtime_ns": st_info.st_mtime_ns, "ctime_ns": st_info.st_ctime_ns}
    reset = False
    start_offset = 0

    if isinstance(prev_cursor, dict):
        prev_off = prev_cursor.get("scan_offset")
        has_v652_keys = all(
            k in prev_cursor
            for k in ("total_tool_steps", "checkpoint_count", "latest_context_tokens", "seen_user_step_keys")
        )
        valid = (type(prev_off) is int and 0 < prev_off <= file_size
                 and prev_cursor.get("file_id") == file_id)
        if valid and prev_off == file_size:
            valid = (prev_cursor.get("mtime_ns") == st_info.st_mtime_ns
                     and prev_cursor.get("ctime_ns") == st_info.st_ctime_ns)
        elif valid:
            try:
                with fs_target.open("rb") as probe:
                    valid = _boundary_digest(probe, prev_off) == prev_cursor.get("boundary_digest")
            except OSError:
                return empty
        reset = bool(prev_off and not valid)
        if valid and not has_v652_keys:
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
            last_user_digest = str(prev_cursor.get("last_user_digest") or "")
            raw_seen = prev_cursor.get("seen_user_step_keys")
            if isinstance(raw_seen, list):
                seen_user_step_keys = [s for s in raw_seen[-512:] if isinstance(s, str) and s]
                seen_user_step_set = set(seen_user_step_keys)
            raw_pcard = prev_cursor.get("pending_card")
            if (
                isinstance(raw_pcard, list)
                and len(raw_pcard) == 2
                and all(isinstance(x, str) for x in raw_pcard)
            ):
                pending_card = (raw_pcard[0], raw_pcard[1])
            if start_offset == file_size:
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
                    "last_user_digest": last_user_digest,
                    "seen_user_step_keys": seen_user_step_keys,
                    "pending_card": list(pending_card) if pending_card else None,
                    "boundary_digest": prev_cursor.get("boundary_digest", ""),
                    "cursor_reset": False,
                    **identity,
                }

    scan_offset = start_offset
    try:
        with fs_target.open("rb") as fp:
            for _s, line_end, raw_line, complete in core.iter_jsonl_lf_lines(fp, start_offset=start_offset):
                if not complete:
                    break
                scan_offset = line_end
                if not raw_line.strip():
                    continue
                try:
                    row = json.loads(raw_line.decode("utf-8", errors="replace"))
                except (ValueError, RecursionError):
                    pending_card = None
                    continue
                if not isinstance(row, dict):
                    pending_card = None
                    continue
                if not _same_session(row, session_id):
                    continue
                if _is_auxiliary_row(row, include_host_steps=False):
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
                raw_utext = _record_user_text(row)
                raw_digest = ""
                if raw_utext:
                    raw_digest = hashlib.sha256(raw_utext.encode("utf-8", errors="replace")).hexdigest()
                    step_idx = _extract_row_step_index(row)
                    if step_idx is not None:
                        step_key = f"{step_idx}:{raw_digest}"
                        if step_key in seen_user_step_set:
                            continue
                        if len(seen_user_step_keys) >= 512:
                            evicted = seen_user_step_keys.pop(0)
                            seen_user_step_set.discard(evicted)
                        seen_user_step_keys.append(step_key)
                        seen_user_step_set.add(step_key)
                card_ans, pending_card = _observe_question_card(row, pending_card)
                utext = card_ans or raw_utext
                if utext:
                    digest = (
                        hashlib.sha256(utext.encode("utf-8", errors="replace")).hexdigest()
                        if card_ans
                        else raw_digest
                    )
                    if card_ans or digest != last_user_digest:
                        user_turn_count += 1
                        if card_ans or not is_low_signal_ping(utext):
                            substantive_user_turns += 1
                        last_user_digest = "" if card_ans else digest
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
                if dispatches_tool or _row_is_assistant_step(row):
                    last_user_digest = ""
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
                        elif tn in ("swarm_wait", "run_workflow", "schedule"):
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
            boundary = _boundary_digest(fp, scan_offset)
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
        "last_user_digest": last_user_digest,
        "seen_user_step_keys": seen_user_step_keys,
        "pending_card": list(pending_card) if pending_card else None,
        "boundary_digest": boundary,
        "cursor_reset": reset,
        **identity,
    }


def latest_user_turn_offset(path: Path, *, _path_verified: bool = False) -> int:
    """扫描转录尾部最近一条非旁路用户输入或异步唤醒记录的字节偏移（未命中返回 -1）。"""
    if not path:
        return -1
    target = core.strip_win_extended_drive(Path(path)).expanduser().absolute()
    fs_target = core.win_fs_path(target)
    if not (_path_verified or (core.is_safe_local_path(target) and fs_target.is_file())):
        return -1
    latest_offset = -1
    try:
        size = fs_target.stat().st_size
        start = max(0, size - _AGY_OBLIGATION_TAIL_BYTES)
        with fs_target.open("rb") as fp:
            if start > 0:
                fp.seek(start - 1)
                fp.readline()
            for line_start, _line_end, raw_line, _complete in core.iter_jsonl_lf_lines(fp, start_offset=fp.tell()):
                if not raw_line.strip():
                    continue
                try:
                    row = json.loads(raw_line.decode("utf-8", errors="replace"))
                except (ValueError, RecursionError):
                    continue
                if not isinstance(row, dict) or _is_auxiliary_row(row, include_host_steps=False):
                    continue
                if _record_user_text(row) or _is_reactive_wakeup_row(row):
                    latest_offset = line_start
    except OSError:
        return -1
    return latest_offset


def inspect_last_assistant_turn(path: Path, *, _path_verified: bool = False) -> tuple[str, bool, bool, bool]:
    """检查转录最后一轮助手回复，返回 (visible_text, has_reasoning, has_tool_call, was_interrupted)。"""
    if not path:
        return "", False, False, False
    target = core.strip_win_extended_drive(Path(path)).expanduser().absolute()
    fs_target = core.win_fs_path(target)
    if not (_path_verified or (core.is_safe_local_path(target) and fs_target.is_file())):
        return "", False, False, False
    visible_parts: list[str] = []
    has_thought = False
    has_tool_call = False
    interrupted = False

    def _reset_after_tool() -> None:
        nonlocal has_thought, has_tool_call
        visible_parts.clear()
        has_thought = False
        has_tool_call = False

    try:
        size = fs_target.stat().st_size
        start = max(0, size - 262144)
        with fs_target.open("rb") as fp:
            if start > 0:
                fp.seek(start - 1)
                fp.readline()
            for _s, _e, raw_line, _c in core.iter_jsonl_lf_lines(fp, start_offset=fp.tell()):
                if not raw_line.strip():
                    continue
                try:
                    row = json.loads(raw_line.decode("utf-8", errors="replace"))
                except (ValueError, RecursionError):
                    continue
                if not isinstance(row, dict):
                    continue
                if _is_auxiliary_row(row, include_host_steps=False):
                    continue
                if _record_user_text(row) or _is_reactive_wakeup_row(row):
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
    r"<ADDITIONAL_METADATA\b[^>]*>(?:(?!</ADDITIONAL_METADATA>)[\s\S])*?<GRILL_ME\b[^>]*>",
    re.I,
)
_GRILL_ME_SLASH_RE = re.compile(r"\A\s*(?:/[A-Za-z0-9_.-]+\s+)*/grill-me(?:\s|\Z)", re.I)
_DELEGATED_MODE_META_RE = re.compile(
    r"(?:<ADDITIONAL_METADATA\b[^>]*>(?:(?!</ADDITIONAL_METADATA>)[\s\S])*?<(?:TEAMWORK|BOOST|SWARM)\b[^>]*>"
    r"|native_swarm[\\/]SKILL\.md)",
    re.I,
)
_DELEGATED_MODE_SLASH_RE = re.compile(
    r"\A\s*(?:/[A-Za-z0-9_.-]+\s+)*/(?:teamwork|boost|swarm)(?:\s|\Z)",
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


def inspect_agy_question_obligation(path: Path, *, _path_verified: bool = False) -> tuple[bool, bool, int]:
    """扫描 Antigravity 转录尾部，返回 (turn_has_grill_me, turn_called_ask_question, latest_user_offset)。"""
    if not path:
        return False, False, -1
    target = core.strip_win_extended_drive(Path(path)).expanduser().absolute()
    fs_target = core.win_fs_path(target)
    if not (_path_verified or (core.is_safe_local_path(target) and fs_target.is_file())):
        return False, False, -1
    turn_has_grill_me = False
    turn_has_delegated_mode = False
    turn_called_ask_question = False
    latest_user_offset = -1
    try:
        size = fs_target.stat().st_size
        start = max(0, size - _AGY_OBLIGATION_TAIL_BYTES)
        with fs_target.open("rb") as fp:
            if start > 0:
                fp.seek(start - 1)
                fp.readline()
            for line_start, _line_end, raw_line, _complete in core.iter_jsonl_lf_lines(fp, start_offset=fp.tell()):
                if not raw_line.strip():
                    continue
                try:
                    row = json.loads(raw_line.decode("utf-8", errors="replace"))
                except (ValueError, RecursionError):
                    continue
                if not isinstance(row, dict):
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
                    ui = row.get("userInput") if isinstance(row.get("userInput"), dict) else row
                    raw_source = ui.get("items") or ui.get("content") or ui.get("text")
                    if not raw_source and ui is not row:
                        raw_source = row.get("items") or row.get("content") or row.get("text")
                    raw_text = _all_raw_text(raw_source)
                    cleaned = clean_user_text(_blocks_to_text(raw_source))
                    has_grill_tag = bool(_GRILL_ME_META_RE.search(raw_text) or _GRILL_ME_SLASH_RE.search(cleaned))
                    has_delegated_tag = bool(
                        _DELEGATED_MODE_META_RE.search(raw_text) or _DELEGATED_MODE_SLASH_RE.search(cleaned)
                    )
                    if cleaned or has_grill_tag:
                        latest_user_offset = line_start
                        turn_has_grill_me = has_grill_tag and not bool(_GRILL_ME_END_RE.search(cleaned))
                        turn_has_delegated_mode = has_delegated_tag
                        turn_called_ask_question = False
                        continue
                if _is_auxiliary_row(row, include_host_steps=True):
                    continue
                row_calls = _row_tool_calls(row)
                if any(tn == "ask_question" for tn, _args in row_calls):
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
