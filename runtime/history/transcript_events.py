# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""转录中的来源与提问事件。已答仅供题界核对和归档，不是新指令或授权。"""

from __future__ import annotations

from collections import deque
from copy import deepcopy
import json
import re
import sys
from typing import NamedTuple

sys.dont_write_bytecode = True


QUESTION_CARD_TOOLS = frozenset({
    "ask_question", "AskUserQuestion", "request_user_input", "request_user_input_async",
    "ask_user", "askUser", "ask_user_question", "ask_followup_question", "AskFollowupQuestion",
    "request_user_decision", "question",
})
CARD_NAMES = frozenset(name.casefold() for name in QUESTION_CARD_TOOLS)
_INTERNAL = {"system", "developer", "hook", "tool", "reasoning", "analysis", "system_message"}
_RECEIPT = re.compile(r"^\s*\[Message\][^\n]*?sender=(\S+)[^\n]*?content=(.*)", re.S)
_TIMING = re.compile(r"\A[ \t]*Created At:[^\n]*\n[ \t]*Completed At:[^\n]*\n[ \t]*Duration:[^\n]*\n")
_CARD_LABEL = re.compile(r"(?m)^[ \t]*([QA])([0-9]+)[ \t]*[:：][ \t]*")
_HOST_TAG = re.compile(r"<(?:SYSTEM_MESSAGE|ADDITIONAL_METADATA|USER_SETTINGS_CHANGE|environment_context)\b", re.I)
_CANCEL = {"cancelled", "canceled", "user_canceled", "user_cancelled", "skipped"}
_INCOMPLETE = _CANCEL | {"failed", "error"}
_CALL_TYPES = {"tool_use", "tool_call", "function", "function_call", "custom_tool_call"}
_AGY_CALLS = {"planner_response", "model_response", "ask_question", "tool_call", "tool_use"}


def kind(row: dict) -> str:
    return str(row.get("type") or "").casefold().removeprefix("cortex_step_type_")


def carriers(row: dict):
    """只检查承载消息的外层与内层记录，不进入工具参数和返回正文。"""
    data = row.get("data") if isinstance(row.get("data"), dict) else None
    data_msg = data.get("message") if (data is not None and isinstance(data.get("message"), dict)) else None
    for record in (row, row.get("payload"), row.get("message"), row.get("userInput"), data, data_msg):
        if isinstance(record, dict):
            yield record
            if isinstance(record.get("plannerResponse"), dict):
                yield record["plannerResponse"]


def _metadata(row: dict):
    yield row
    for key in ("metadata", "internal_chat_message_metadata_passthrough"):
        if isinstance(row.get(key), dict):
            yield row[key]


def _is_truthy_flag(val) -> bool:
    if val is None or val is False or val == 0:
        return False
    if isinstance(val, str):
        return val.strip().casefold() not in ("", "0", "false", "no", "off")
    return bool(val)


def sidechain(row: dict) -> bool:
    return any(
        _is_truthy_flag(obj.get("isSidechain")) or _is_truthy_flag(obj.get("is_sidechain"))
        for record in carriers(row)
        for obj in _metadata(record)
    )


def agent_source(source) -> bool:
    if isinstance(source, dict):
        return (_is_truthy_flag(source.get("subagent")) or "guardian_review" in source or "thread_spawn" in source
                or source.get("type") in ("subagent", "guardian_review"))
    return isinstance(source, str) and source.strip().casefold() in {"agent", "subagent", "guardian_review"}


def subagent(row: dict) -> bool:
    """核查会话、消息与元数据中显式标注的子代理来源。"""
    if kind(row) == "session":
        depth = row.get("delegationDepth")
        if (
            str(row.get("origin") or "").strip().casefold() == "subagent"
            or (isinstance(depth, int) and not isinstance(depth, bool) and depth > 0)
        ):
            return True
    for record in carriers(row):
        for obj in _metadata(record):
            source = obj.get("source")
            if (_is_truthy_flag(obj.get("isSidechain")) or _is_truthy_flag(obj.get("is_sidechain"))
                    or obj.get("agent_id") or obj.get("agentId")
                    or agent_source(source)
                    or any(str(obj.get(k)).strip().casefold() in {"agent", "subagent"}
                           for k in ("role", "author"))):
                return True
    return False


def _session_carriers(row: dict):
    """只检查宿主定义的调用和返回信封，不解析参数或工具返回的正文。"""
    for record in carriers(row):
        yield record
        for key in ("askQuestion", "toolCall", "toolResult", "tool_result"):
            if isinstance(record.get(key), dict):
                yield record[key]
        for key in ("toolCalls", "tool_calls"):
            if isinstance(record.get(key), list):
                yield from (call for call in record[key] if isinstance(call, dict))


_CODEX_THREAD_SCOPED_TAGS = frozenset({
    "token_usage_record",
    "turn_context",
    "world_state",
    "compacted",
    "inter_agent_communication_metadata",
})


def _session_fields(row: dict, *, include_thread=False):
    tag = kind(row)
    pay = row.get("payload") if isinstance(row.get("payload"), dict) else None
    codex_thread_scoped = (
        pay is not None
        and (
            (tag == "session_meta" and bool(pay.get("id")))
            or (tag in _CODEX_THREAD_SCOPED_TAGS and bool(pay.get("thread_id") or pay.get("threadId")))
        )
    )
    fields = ("conversationId", "conversation_id", "sessionId", "session_id")
    records = list(_session_carriers(row))
    if include_thread:
        fields += ("thread_id", "threadId")
    for record in records:
        for obj in _metadata(record):
            for k in fields:
                if k in obj:
                    if codex_thread_scoped and obj is pay and k in ("session_id", "sessionId"):
                        continue
                    yield obj, k
    if codex_thread_scoped and pay is not None:
        if tag == "session_meta":
            yield pay, "id"
        elif not include_thread:
            for k in ("thread_id", "threadId"):
                if k in pay:
                    yield pay, k
    elif include_thread and tag == "session_meta" and pay is not None:
        yield pay, "id"
    if include_thread and tag == "session" and "id" in row and "data" not in row and "payload" not in row:
        yield row, "id"


def _session_values(row: dict, *, include_thread=False):
    for obj, key in _session_fields(row, include_thread=include_thread):
        yield obj.get(key)


def rewrite_session_aliases(row: dict, aliases: tuple[str, ...], logical_sid: str) -> dict:
    """只改写归属核验读取的字段，保留原记录和工具参数。"""
    if not any(value in aliases for value in _session_values(row, include_thread=True)):
        return row
    out = deepcopy(row)
    for obj, key in _session_fields(out, include_thread=True):
        if obj.get(key) in aliases:
            obj[key] = logical_sid
    return out


def session_ids(row: dict) -> tuple[str, ...]:
    """顶层和元数据声明必须一致。保留原始字段顺序，便于诊断冲突。"""
    return tuple(dict.fromkeys(v.strip() for v in _session_values(row) if isinstance(v, str) and v.strip()))


def declared_session_id(row: dict) -> str:
    """核对 Stop、转录与消息表的显式标识。缺失标识不从文件名猜测。"""
    sid = ""
    for value in _session_values(row, include_thread=True):
        if value in (None, ""):
            continue
        if not isinstance(value, str) or value.strip() != value or (sid and value != sid):
            raise ValueError("mixed_session")
        sid = value
    return sid


class UserEchoes:
    """Codex 用户事件仅在没有对应用户消息时作补充，消息被遮蔽也不能改用回显。"""

    _environment = re.compile(r"<environment_context(?:\s[^>]*)?>.*?</environment_context\s*>", re.I | re.S)
    _attachments = ("attachment", "attachments", "images", "local_images", "files")
    sql_fields = ("role", "source", "author", "turn_id", "turnId", "agent_id", "agentId", *_attachments)

    @classmethod
    def sql_column(cls, field: str) -> str:
        """附件列只核对是否有值，不读取附件正文。"""
        return f"length({field}) > 0" if field in cls._attachments else field

    @classmethod
    def bind_sql_origin(cls, item: dict, columns: dict) -> None:
        """内层 JSON 不能覆盖外层列的来源限制。只保留本次判定所需的非空字段。"""
        item["_echo_columns"] = {k: columns[k] for k in cls.sql_fields if columns.get(k) is not None}

    def __init__(self):
        # 空串阻止所有回显。None 仅表示无编号的纯环境说明，仍阻止无编号回显和跨表回退。
        self.primary: set[str | None] = set()

    @classmethod
    def _single_text(cls, row: dict, body: dict, field: str, turn: str = "") -> str:
        """仅允许来源明确的单一可见文本。不得剥掉附加块后将剩余部分认作纯环境说明。"""
        raw = body.get(field)
        if (not isinstance(raw, (str, list)) or isinstance(raw, list) and len(raw) != 1
                or any(k in body for k in ("message", "text", "content", "prompt", "parts") if k != field)):
            return ""
        block = raw[0] if isinstance(raw, list) else raw
        pending = [row, body, block] if isinstance(block, dict) else [row, body]
        if "_echo_columns" in row:
            pending.append(row["_echo_columns"])
        while pending:
            obj = pending.pop()
            if (not isinstance(obj, dict) or _hidden_fields(obj)
                    or any(str(obj[k]).casefold() not in {"user", "human", "user_explicit"}
                           for k in ("role", "source", "author") if k in obj)
                    or _is_truthy_flag(obj.get("isSidechain")) or _is_truthy_flag(obj.get("is_sidechain"))
                    or any(obj.get(k) for k in ("agent_id", "agentId", *cls._attachments))
                    or any(k in obj for k in ("toolResult", "tool_result", "userInput", "functionCall"))
                    or any(k in obj and (not turn or obj[k] != turn) for k in ("turn_id", "turnId"))):
                return ""
            pending.extend(obj[k] for k in ("metadata", "internal_chat_message_metadata_passthrough") if k in obj)
            if "content_item_metadata" in obj:
                items = obj["content_item_metadata"]
                if (not isinstance(raw, list) or not isinstance(items, list) or len(items) != 1
                        or not isinstance(items[0], dict) or "provenance" not in items[0]):
                    return ""
                pending.append(items[0])
            if "provenance" in obj:
                origin = obj["provenance"]
                if not isinstance(origin, dict) or origin.get("type") != "user":
                    return ""
                pending.append(origin)
        return next(user_texts(raw), "").strip()

    def observe(self, row: dict) -> str | None:
        """返回需裁定的回显轮次。无编号用空串，非回显用 None。"""
        tag, body = kind(row), row.get("payload")
        if tag not in ("response_item", "event_msg") or not isinstance(body, dict):
            return None
        primary = tag == "response_item" and body.get("role") in ("user", "human")
        if not primary and not (tag == "event_msg" and kind(body) == "user_message"):
            return None
        turns = [obj[k] for obj in (row, body) for k in ("turnId", "turn_id") if k in obj]
        turn = (turns[0].strip() if turns and all(isinstance(t, str) and t == turns[0] for t in turns) else "")
        if turn:
            origins = (*_metadata(row), *_metadata(body), row.get("_echo_columns", {}))
            if any(not isinstance(obj, dict) or any(obj[k] != turn for k in ("turnId", "turn_id") if k in obj)
                   for obj in origins):
                turn = ""
        if primary:
            if not turns and kind(body) in ("", "message"):
                text = self._single_text(row, body, "content")
                match = self._environment.match(text)
                if match and match.end() == len(text):
                    self.primary.add(None)
                    return None
            self.primary.add(turn)
            return None
        return turn if turn and self._single_text(row, body, "message", turn) else ""

    def mask_sql(self, item_type: str) -> bool:
        """数据库列已标为不可见时，不解析其正文，也不允许无来源回显替代它。"""
        if str(item_type or "").casefold() in {"user", "human", "usermessage", "user_message", "user_input",
                                               "message", "response_item"}:
            self.primary.add("")
            return True
        return False

    def accepts(self, turn: str | None) -> bool:
        return (turn is None or not self.primary
                or bool(turn and "" not in self.primary and turn not in self.primary))


def hidden(row: dict, *, allow_tool_role: bool = False) -> bool:
    return any(_hidden_fields(obj, allow_tool_role=allow_tool_role) for obj in _metadata(row))


_HIDDEN_BOOL_KEYS = (
    "hidden",
    "isHidden",
    "is_hidden",
    "isMeta",
    "is_meta",
    "isCompactSummary",
    "is_compact_summary",
    "internal",
    "is_internal",
    "isThought",
    "is_thought",
)


def _hidden_fields(row: dict, *, allow_tool_role: bool = False) -> bool:
    """含独立思考文本的记录仍可有可见回复，布尔思考标记则作用于整条记录。"""
    thought = row.get("thought")
    tag = kind(row)
    internal = (_INTERNAL - {"tool"}) if allow_tool_role else _INTERNAL
    return ((bool(thought) and (not isinstance(thought, str) or thought.strip().lower() in {"true", "1"}))
            or any(_is_truthy_flag(row.get(k)) for k in _HIDDEN_BOOL_KEYS)
            or row.get("visible") == 0 or str(row.get("visible")).strip().lower() in {"0", "false", "no", "off"}
            or str(row.get("visibility")).strip().lower() in {"hidden", "internal", "private"}
            or str(row.get("channel")).strip().lower() in {"analysis", "thinking", "reasoning", "internal"}
            or tag in {"analysis", "thinking", "reasoning", "redacted_thinking"}
            or tag.startswith("api-request")
            or any(str(row.get(k)).strip().lower() in internal for k in ("role", "author", "source")))


def opencode_hidden(row: dict, *, allow_tool_role: bool = False) -> bool:
    """判定 OpenCode 消息或分段载荷是否为隐藏、思考或宿主合成注入内容。"""
    if not isinstance(row, dict):
        return True
    if hidden(row, allow_tool_role=allow_tool_role) or sidechain(row) or subagent(row):
        return True
    if _is_truthy_flag(row.get("ignored")) or _is_truthy_flag(row.get("synthetic")):
        return True
    part_type = str(row.get("type") or "").strip().casefold()
    return part_type in {"reasoning", "thinking", "analysis", "redacted_thinking"}


def opencode_tool_name(part: dict) -> str:
    """从 OpenCode tool 或 tool-invocation 分段提取工具名，不读取原始参数或返回正文。"""
    if not isinstance(part, dict):
        return ""
    for key in ("tool", "toolName", "tool_name", "name"):
        val = part.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    for nested_key in ("toolInvocation", "tool_invocation", "function"):
        nested = part.get(nested_key)
        if isinstance(nested, dict):
            for key in ("toolName", "tool_name", "name", "tool"):
                val = nested.get(key)
                if isinstance(val, str) and val.strip():
                    return val.strip()
    return ""


def receipt(text: str):
    """只在消息开头识别原生代理信封，保留真人正文中引用的示例。"""
    return _RECEIPT.match(text)


class AgyInput(NamedTuple):
    role: str
    text: str
    sender: str = ""


def _agent_source(record: dict) -> bool:
    return any(str(obj.get(key)).strip().casefold() in {"assistant", "model", "agent", "subagent"}
               for obj in _metadata(record) for key in ("source", "role", "author"))


def _visible_blocks(raw, records):
    """逐块核对所有层次声明的来源。长度不符时无法安全地按位置配对。"""
    origins = []
    kinds = []
    for record in records:
        if _agent_source(record):
            return []
        for meta in _metadata(record):
            for key, target in (("content_item_metadata", origins), ("content_item_kinds", kinds)):
                if key not in meta:
                    continue
                items = meta[key]
                if not isinstance(raw, list) or not isinstance(items, list) or len(raw) != len(items):
                    return []
                target.append(items)
    if not origins and not kinds:
        return raw

    def allowed(item):
        if not isinstance(item, dict) or not isinstance(item.get("provenance"), dict):
            return False
        source = item["provenance"]
        return source.get("type") == "user" and not any(
            hidden(src) or subagent(src) or _agent_source(src) for src in (item, source))

    return [
        block for i, block in enumerate(raw)
        if all(isinstance(tags[i], str) and tags[i].startswith("user") for tags in kinds)
        and all(allowed(items[i]) for items in origins)
    ]


def user_blocks(raw, *records):
    return _visible_blocks(raw, records)


def user_texts(raw):
    """只接受可见文本，不递归展开工具返回、思考或子代理内容。"""
    for block in raw if isinstance(raw, list) else [raw]:
        if isinstance(block, str):
            yield block
        elif (isinstance(block, dict) and block.get("type") in (None, "input_text", "text")
              and block.get("role", "user") in ("human", "user")
              and not subagent(block) and not hidden(block) and not _agent_source(block)
              and not any(k in block for k in ("functionCall", "toolResult", "tool_result"))):
            text = block.get("text", block.get("content"))
            if isinstance(text, str):
                yield text


def agy_input(row: dict) -> AgyInput | None:
    """None 表示非 AGY 输入。空角色表示不可归因或不可见，禁止回退到其他字段。"""
    ui = row.get("userInput")
    tag = kind(row)
    if tag != "user_input" and (tag or not isinstance(ui, dict)):
        return None
    ui = ui if isinstance(ui, dict) else {}
    if sidechain(row) or hidden(row) or hidden(ui):
        return AgyInput("", "")
    raw = (row.get("content") or row.get("parts") or row.get("text") or row.get("prompt") or ui.get("userResponse")
           or ui.get("query") or ui.get("items") or ui.get("text") or ui.get("content"))
    raw = "\n".join(user_texts(user_blocks(raw, row, ui)))
    if not raw.strip():
        return AgyInput("", "")
    sub = receipt(raw)
    if sub:
        return AgyInput("receipt", sub[2], sub[1]) if sub[1].lower() != "system" else AgyInput("", "")
    if any(str(obj.get("source") or "").lower() not in {"", "user", "human", "user_explicit"}
           for obj in (row, ui)):
        return AgyInput("", "")
    return AgyInput("user", raw)


def _call_id(*rows: dict, call=False) -> str | None:
    """空串是旧协议无标识。冲突或无效标识不能按旧协议回退。"""
    fields = ("tool_call_id", "toolCallId", "call_id", "callId")
    values = [row[k] for row in rows for k in fields if k in row]
    if call and "id" in rows[-1]:
        values.append(rows[-1]["id"])
    if not values:
        return ""
    if all(isinstance(v, str) and v.strip() and v == values[0] for v in values):
        return values[0]
    return None


def _failed(row: dict) -> bool:
    return (any(row.get(k) for k in ("isError", "is_error", "error")) or row.get("success") is False
            or any(str(row.get(k)).casefold() in _INCOMPLETE for k in ("status", "state")))


def _tool_names(row: dict) -> list[str]:
    function = row.get("function")
    names = [row[k] for k in ("name", "toolName", "tool_name") if k in row]
    if isinstance(function, dict) and "name" in function:
        names.append(function["name"])
    return [n.strip() if isinstance(n, str) else "" for n in names]


def tool_calls(row: dict):
    """提取单条记录中的具名工具调用与调用标识。"""
    tag = kind(row)
    if (tag in {"generic", "tool_result", "user_input", "system_message", "error", "error_message"}
            or "userInput" in row or row.get("role") in ("user", "human")
            or subagent(row) or hidden(row) or _failed(row)):
        return
    if tag in CARD_NAMES or isinstance(row.get("askQuestion"), dict):
        nested = row.get("askQuestion")
        name = tag if tag in CARD_NAMES else "ask_question"
        parts = (row, nested) if isinstance(nested, dict) else (row,)
        if any(subagent(obj) or hidden(obj) or _failed(obj)
               or any(alias.casefold() != name for alias in _tool_names(obj)) for obj in parts):
            return
        yield name, _call_id(*parts, call=True)
        return
    if tag == "response_item" and isinstance(row.get("payload"), dict):
        if kind(row["payload"]) in ("function_call", "custom_tool_call"):
            yield from tool_calls(row["payload"])
        return
    calls = [row] if tag in _CALL_TYPES else []
    for container in (row, row.get("plannerResponse")):
        if not isinstance(container, dict) or (container is not row and (
                subagent(container) or hidden(container) or _failed(container))):
            continue
        if isinstance(container.get("toolCall"), dict):
            calls.append(container["toolCall"])
        for key in ("tool_calls", "toolCalls"):
            if isinstance(container.get(key), list):
                calls.extend(container[key])
    owners = [row]
    if isinstance(row.get("plannerResponse"), dict):
        owners.append(row["plannerResponse"])
    for call in calls:
        if isinstance(call, str) and call.strip():
            yield call.strip(), _call_id(*owners)
        elif isinstance(call, dict) and not subagent(call) and not hidden(call) and not _failed(call):
            nested = call.get("function")
            if isinstance(nested, dict) and (subagent(nested) or hidden(nested) or _failed(nested)):
                continue
            names = _tool_names(call)
            if names and names[0] and len({n.casefold() for n in names}) == 1:
                yield names[0], _call_id(*owners, call, call=True)


class CardReply(NamedTuple):
    status: str
    answer: str = ""


def _pick_card_field(obj: dict, keys: tuple[str, ...]) -> str:
    for k in keys:
        val = obj.get(k)
        if val is not None and not isinstance(val, bool):
            s = str(val).strip()
            if s:
                return s
    return ""


def _extract_codex_questions(payload: dict) -> list[tuple[str, str]]:
    fn = payload.get("function") if isinstance(payload.get("function"), dict) else {}
    raw_args = None
    for src in (payload, fn):
        for k in ("arguments", "args", "input"):
            if src.get(k) is not None:
                raw_args = src[k]
                break
        if raw_args is not None:
            break
    if isinstance(raw_args, str):
        s = raw_args.strip()
        if not s:
            return []
        try:
            raw_args = json.loads(s)
        except (ValueError, RecursionError):
            return []
    items = []
    if isinstance(raw_args, dict):
        if isinstance(raw_args.get("questions"), list):
            items = raw_args["questions"]
        elif any(k in raw_args for k in ("question", "prompt", "header", "id", "question_id", "questionId")):
            items = [raw_args]
    elif isinstance(raw_args, list):
        items = raw_args
    out: list[tuple[str, str]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        qid = _pick_card_field(item, ("id", "question_id", "questionId"))
        qtxt = _pick_card_field(item, ("question", "prompt", "header"))
        out.append((qid, qtxt))
    return out


def _format_codex_answer_value(entry) -> str:
    if isinstance(entry, dict):
        raw = entry.get("answers") if "answers" in entry else entry.get("answer")
    else:
        raw = entry
    if isinstance(raw, list):
        parts = [str(x).strip() for x in raw if x is not None and str(x).strip()]
        return "；".join(parts)
    if raw is None or isinstance(raw, bool):
        return ""
    return str(raw).strip()


def _extract_codex_card_reply(payload: dict, questions: list[tuple[str, str]]) -> CardReply:
    if _failed(payload):
        return CardReply("failed")
    raw_out = payload.get("output") if payload.get("output") is not None else payload.get("content")
    if isinstance(raw_out, str):
        s = raw_out.strip()
        if not s:
            return CardReply("completed")
        try:
            out_obj = json.loads(s)
        except (ValueError, RecursionError):
            return CardReply("completed")
    elif isinstance(raw_out, (dict, list)):
        out_obj = raw_out
    else:
        return CardReply("completed")
    if isinstance(out_obj, dict):
        if (
            _failed(out_obj)
            or out_obj.get("cancelled") is True
            or out_obj.get("canceled") is True
            or str(out_obj.get("status") or "").casefold() in _CANCEL
        ):
            return CardReply("skipped")
        if "answers" not in out_obj and "answer" not in out_obj:
            return CardReply("completed")
        ans_src = out_obj["answers"] if "answers" in out_obj else out_obj.get("answer")
    else:
        ans_src = out_obj
    q_by_id = {qid: qtxt for qid, qtxt in questions if qid}
    pairs: list[tuple[str, str]] = []
    if isinstance(ans_src, dict):
        seen_qids: set[str] = set()
        for qid, qtxt in questions:
            if qid and qid in ans_src and qid not in seen_qids:
                seen_qids.add(qid)
                ans = _format_codex_answer_value(ans_src[qid])
                if ans:
                    pairs.append((qtxt, ans))
        for k, v in ans_src.items():
            ks = str(k).strip()
            if ks in seen_qids:
                continue
            ans = _format_codex_answer_value(v)
            if ans:
                qtxt = ""
                vid = ""
                if isinstance(v, dict):
                    qtxt = _pick_card_field(v, ("question", "prompt", "header"))
                    vid = _pick_card_field(v, ("id", "question_id", "questionId"))
                if not qtxt and ks in q_by_id:
                    seen_qids.add(ks)
                    qtxt = q_by_id[ks]
                elif not qtxt and vid in q_by_id:
                    qtxt = q_by_id[vid]
                elif not qtxt and not ks and not vid and len(questions) == 1 and len(ans_src) == 1:
                    qtxt = questions[0][1]
                pairs.append((qtxt, ans))
    elif isinstance(ans_src, list):
        if ans_src and all(isinstance(x, dict) for x in ans_src):
            for idx_item, entry in enumerate(ans_src):
                ans = _format_codex_answer_value(entry)
                if not ans:
                    continue
                eid = _pick_card_field(entry, ("id", "question_id", "questionId"))
                qtxt = _pick_card_field(entry, ("question", "prompt", "header"))
                if not qtxt and eid in q_by_id:
                    qtxt = q_by_id[eid]
                elif not qtxt and not eid and idx_item < len(questions):
                    qtxt = questions[idx_item][1]
                pairs.append((qtxt, ans))
        else:
            ans = _format_codex_answer_value(ans_src)
            if ans:
                qtxt = questions[0][1] if len(questions) == 1 else ""
                pairs.append((qtxt, ans))
    else:
        ans = _format_codex_answer_value(ans_src)
        if ans:
            qtxt = questions[0][1] if len(questions) == 1 else ""
            pairs.append((qtxt, ans))
    if not pairs:
        return CardReply("completed")
    lines: list[str] = []
    for idx, (qtxt, ans) in enumerate(pairs, start=1):
        if qtxt:
            lines.append(f"Q{idx}: {qtxt}\nA{idx}: {ans}")
        else:
            lines.append(f"A{idx}: {ans}")
    return CardReply("answered", "\n".join(lines))


def _native_tool_events(row: dict):
    """识别 Codex、Claude 与 DSH 的具名提问调用和工具返回；Codex 配对提取 request_user_input 的 answers。"""
    payload = row.get("payload") if kind(row) == "response_item" else row
    allow_tool_role = isinstance(payload, dict) and kind(payload) in {
        "tool/result",
        "function_call_output",
        "custom_tool_call_output",
    }
    if hidden(row, allow_tool_role=allow_tool_role) or subagent(row):
        return
    if not isinstance(payload, dict) or hidden(payload, allow_tool_role=allow_tool_role):
        return
    tag = kind(payload)
    if tag in {"function_call", "custom_tool_call", "function_call_output", "custom_tool_call_output"}:
        call_type = tag.removesuffix("_output")
        ident = _call_id(payload)
        if ident and (tag != call_type or any(
                name.casefold() in CARD_NAMES for name, _ in tool_calls(payload))):
            yield (call_type, ident), tag == call_type, payload
        return
    if tag == "tool/call" and isinstance(row.get("data"), dict):
        data = row["data"]
        if not hidden(data):
            ident = _call_id(data, call=True)
            name = str(data.get("name") or "").strip()
            if ident and name.casefold() in CARD_NAMES:
                yield ("dsh_tool_call", ident), True, None
        return
    if tag == "tool/result" and isinstance(row.get("data"), dict):
        data = row["data"]
        msg = data.get("message") if isinstance(data.get("message"), dict) else data
        if (
            isinstance(msg, dict)
            and not hidden(data, allow_tool_role=True)
            and not hidden(msg, allow_tool_role=True)
        ):
            ident = _call_id(data, msg)
            if ident:
                yield ("dsh_tool_call", ident), False, None
        return
    message = row.get("message", row)
    if not isinstance(message, dict) or hidden(message):
        return
    blocks = message.get("content")
    if not isinstance(blocks, list):
        return
    role = message.get("role") or row.get("role") or kind(row)
    for block in blocks:
        if not isinstance(block, dict) or subagent(block) or hidden(block):
            continue
        if role == "assistant" and kind(block) == "tool_use":
            for name, ident in tool_calls(block):
                if ident and name.casefold() in CARD_NAMES:
                    yield ("tool_use", ident), True, None
        elif role == "user" and kind(block) == "tool_result":
            ident = block.get("tool_use_id")
            if isinstance(ident, str) and ident.strip():
                yield ("tool_use", ident), False, None


def _agy_reply(value: str) -> CardReply:
    """只解析提问工具的结果。多题时按原顺序保留题干与答案。"""
    content = _HOST_TAG.split(_TIMING.sub("", value, count=1), maxsplit=1)[0].strip()
    labels = list(_CARD_LABEL.finditer(content))
    if not labels or labels[0].start():
        return CardReply("failed")
    questions = labels[0][1] == "Q"
    if questions and len(labels) % 2:
        return CardReply("failed")
    for i, label in enumerate(labels):
        expected = ("QA"[i % 2], str(i // 2 + 1)) if questions else ("A", str(i + 1))
        end = labels[i + 1].start() if i + 1 < len(labels) else len(content)
        text = content[label.end():end].rstrip()
        if label.groups() != expected or not text or text[0].isspace():
            return CardReply("failed")
        if label[1] == "A" and text.casefold() in _CANCEL:
            return CardReply("skipped")
    return CardReply("answered", content if questions else content[labels[0].end():])


class CardTracker:
    """按调用顺序消费同轮结果。普通工具也占一个位置，不得借用提问的答复位置。"""

    def __init__(self, session_id: str = ""):
        self.session_id = session_id
        self.pending: deque[tuple[str, str]] = deque()
        self.native = None
        self.native_codex: dict[tuple[str, str], list[tuple[str, str]]] = {}

    def reset(self) -> None:
        self.pending.clear()
        self.native = None
        self.native_codex.clear()

    def observe(self, row: dict) -> CardReply | None:
        if subagent(row):
            self._drop_unidentified()
            return None
        tag = kind(row)
        ids = session_ids(row)
        if ids:
            if len(ids) != 1 or (self.session_id and self.session_id != ids[0]):
                self.reset()
                return None
            self.session_id = ids[0]
        if tag == "system_message":
            self._drop_unidentified()
            return None
        for key, started, codex_pay in _native_tool_events(row):
            if started:
                self.native = key
                if codex_pay is not None:
                    self.native_codex[key] = _extract_codex_questions(codex_pay)
            elif key in self.native_codex:
                qs = self.native_codex.pop(key, [])
                if self.native == key:
                    self.native = None
                return _extract_codex_card_reply(codex_pay, qs) if codex_pay is not None else CardReply("completed")
            elif key == self.native:
                self.reset()
                return CardReply("completed")
        if tag != "generic":
            if self.pending and (request := agy_input(row)) and request.role == "receipt":
                self._drop_unidentified()
                return None
            self.pending.clear()
            if tag in _AGY_CALLS or (
                    isinstance(row.get("plannerResponse"), dict) or isinstance(row.get("askQuestion"), dict)):
                calls = list(tool_calls(row))
                declared = sum(
                    len(container[key])
                    for container in (row, row.get("plannerResponse"))
                    if isinstance(container, dict)
                    for key in ("toolCalls", "tool_calls")
                    if isinstance(container.get(key), list)
                ) + sum(
                    1
                    for container in (row, row.get("plannerResponse"))
                    if isinstance(container, dict) and container.get("toolCall") is not None
                )
                # 跳过的畸形调用会打乱无标识结果的位置，不得压缩队列继续配对。
                if (len(calls) >= declared and all(ident is not None for _, ident in calls)
                        and any(name.casefold() in CARD_NAMES for name, _ in calls)):
                    self.pending.extend((name.casefold(), ident) for name, ident in calls)
            return None
        if not self.pending:
            return None
        name, ident = self.pending.popleft()
        parts = [row, *(row[k] for k in ("tool_result", "toolResult") if k in row)]
        if ("userInput" in row or any(not isinstance(obj, dict)
                       or any(alias.casefold() != name for alias in _tool_names(obj)) for obj in parts)
                or _call_id(*parts) != ident):
            self.pending.clear()
            return None
        if name not in CARD_NAMES:
            return None
        if (str(row.get("source") or "").casefold() not in ("", "model")
                or any(subagent(obj) or hidden(obj) for obj in parts)):
            self.pending.clear()
            return None
        states = {str(r[k]).casefold() for r in parts for k in ("status", "state") if k in r}
        if states and states <= _CANCEL:
            return CardReply("skipped")
        if states != {"done"} or any(_failed(r) for r in parts):
            return CardReply("failed")
        value = row.get("content")
        if not isinstance(value, str):
            return CardReply("failed")
        return _agy_reply(value)

    def _drop_unidentified(self) -> None:
        self.pending = deque(pair for pair in self.pending if pair[1])
