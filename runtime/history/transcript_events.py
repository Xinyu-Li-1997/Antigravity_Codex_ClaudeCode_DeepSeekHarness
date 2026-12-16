# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""转录中的来源与提问事件。已答仅供题界核对和归档，不是新指令或授权。"""

from __future__ import annotations

import re
from typing import NamedTuple


QUESTION_CARD_TOOLS = frozenset({
    "ask_question", "AskUserQuestion", "request_user_input", "request_user_input_async",
    "ask_user", "askUser", "ask_followup_question", "AskFollowupQuestion", "request_user_decision",
})
CARD_NAMES = frozenset(name.casefold() for name in QUESTION_CARD_TOOLS)
_INTERNAL = {"system", "developer", "hook", "tool", "reasoning", "analysis", "system_message"}
_RECEIPT = re.compile(r"^\s*\[Message\][^\n]*?sender=(\S+)[^\n]*?content=(.*)", re.S)
_ANSWER = re.compile(r"(?m)^[ \t]*A1[ \t]*[:：][ \t]*")
_HOST_TAG = re.compile(r"<(?:SYSTEM_MESSAGE|ADDITIONAL_METADATA|USER_SETTINGS_CHANGE|environment_context)\b", re.I)
_CANCEL = {"cancelled", "canceled", "user_canceled", "user_cancelled", "skipped"}
_INCOMPLETE = _CANCEL | {"failed", "error"}
_CALL_TYPES = {"tool_use", "tool_call", "function", "function_call", "custom_tool_call"}
_AGY_CALLS = {"planner_response", "model_response", "ask_question", "tool_call", "tool_use"}


def kind(row: dict) -> str:
    return str(row.get("type") or "").casefold().removeprefix("cortex_step_type_")


def carriers(row: dict):
    """只检查承载消息的外层与内层记录，不进入工具参数和返回正文。"""
    for record in (row, row.get("payload"), row.get("message"), row.get("userInput")):
        if isinstance(record, dict):
            yield record
            if isinstance(record.get("plannerResponse"), dict):
                yield record["plannerResponse"]


def _metadata(row: dict):
    yield row
    for key in ("metadata", "internal_chat_message_metadata_passthrough"):
        if isinstance(row.get(key), dict):
            yield row[key]


def sidechain(row: dict) -> bool:
    return any(obj.get("isSidechain") for record in carriers(row) for obj in _metadata(record))


def subagent(row: dict) -> bool:
    """核查会话、消息与元数据中显式标注的子代理来源。"""
    for record in carriers(row):
        for obj in _metadata(record):
            source = obj.get("source")
            if (obj.get("isSidechain") or obj.get("agent_id") or obj.get("agentId")
                    or isinstance(source, dict) and "subagent" in source
                    or any(str(obj.get(k)).strip().casefold() in {"agent", "subagent"}
                           for k in ("source", "role", "author"))):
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


def _session_values(row: dict, *, include_thread=False):
    fields = ("conversationId", "conversation_id", "sessionId", "session_id")
    records = _session_carriers(row)
    if include_thread:
        fields += ("thread_id", "threadId")
        if isinstance(row.get("data"), dict):
            records = (*records, row["data"])
    for record in records:
        for obj in _metadata(record):
            yield from (obj[k] for k in fields if k in obj)
    if include_thread and kind(row) == "session_meta" and isinstance(row.get("payload"), dict):
        yield row["payload"].get("id")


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


def native_turn_id(row: dict) -> str:
    values = {obj[key] for record in carriers(row) for obj in _metadata(record)
              for key in ("turn_id", "turnId") if obj.get(key)}
    if len(values) > 1 or any(not isinstance(v, str) or not v.strip() for v in values):
        raise ValueError("轮次标识冲突")
    return next(iter(values), "")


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
                    or any(obj.get(k) for k in ("isSidechain", "agent_id", "agentId", *cls._attachments))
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


def hidden(row: dict) -> bool:
    return any(_hidden_fields(obj) for obj in _metadata(row))


def main_assistant(row: dict) -> bool:
    """外层、内层和文本块的来源均须与主会话助手相容。"""
    if subagent(row):
        return False
    for record in carriers(row):
        if (hidden(record) or kind(record) in _CALL_TYPES | {"tool_result", "function_call_output", "custom_tool_call_output"}
                or any(key in record for key in ("toolResult", "tool_result", "functionCall", "userInput"))):
            return False
        for obj in _metadata(record):
            if (str(obj.get("role") or "").casefold() not in ("", "assistant", "model")
                    or any(str(obj.get(key)).strip().casefold() in {"user", "human", "user_explicit"}
                           for key in ("source", "author"))):
                return False
    return True


def _hidden_fields(row: dict) -> bool:
    """含独立思考文本的记录仍可有可见回复，布尔思考标记则作用于整条记录。"""
    thought = row.get("thought")
    return (bool(thought) and (not isinstance(thought, str) or thought.strip().lower() in {"true", "1"})
            or any(row.get(k) for k in ("hidden", "isHidden", "isMeta", "isCompactSummary"))
            or row.get("visible") == 0 or str(row.get("visible")).strip().lower() in {"0", "false", "no", "off"}
            or str(row.get("visibility")).strip().lower() in {"hidden", "internal", "private"}
            or str(row.get("channel")).strip().lower() in {"analysis", "thinking", "reasoning", "internal"}
            or kind(row) in {"analysis", "thinking", "reasoning", "redacted_thinking"}
            or any(str(row.get(k)).strip().lower() in _INTERNAL for k in ("role", "author", "source")))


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


def _visible_blocks(raw, records, *, assistant: bool):
    """逐块核对所有层次声明的来源。长度不符时无法安全地按位置配对。"""
    origins = []
    for record in records:
        if not assistant and _agent_source(record):
            return []
        for meta in _metadata(record):
            if "content_item_metadata" not in meta:
                continue
            items = meta["content_item_metadata"]
            if not isinstance(raw, list) or not isinstance(items, list) or len(raw) != len(items):
                return []
            origins.append(items)
    if not origins:
        return raw

    def allowed(item):
        if not isinstance(item, dict) or not isinstance(item.get("provenance"), dict):
            return False
        source = item["provenance"]
        if assistant:
            return source.get("type") in ("assistant", "model") and main_assistant(item) and main_assistant(source)
        return source.get("type") == "user" and not any(
            hidden(src) or sidechain(src) or _agent_source(src) for src in (item, source))

    return [block for i, block in enumerate(raw) if all(allowed(items[i]) for items in origins)]


def user_blocks(raw, *records):
    return _visible_blocks(raw, records, assistant=False)


def assistant_blocks(raw, row: dict):
    return _visible_blocks(raw, carriers(row), assistant=True)


def user_texts(raw):
    """只接受可见文本，不递归展开工具返回、思考或子代理内容。"""
    for block in raw if isinstance(raw, list) else [raw]:
        if isinstance(block, str):
            yield block
        elif (isinstance(block, dict) and block.get("type") in (None, "input_text", "text")
              and block.get("role", "user") in ("human", "user")
              and not sidechain(block) and not hidden(block) and not _agent_source(block)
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
           or ui.get("query") or ui.get("text") or ui.get("content"))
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


def tool_calls(row: dict, *, include_summary=False):
    """汇总字段仅供 Stop 判断有无调用，不能据此绑定用户答复。"""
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
    if isinstance(row.get("toolCall"), dict):
        calls.append(row["toolCall"])
    for container in (row, row.get("plannerResponse")):
        if not isinstance(container, dict) or (container is not row and (
                subagent(container) or hidden(container) or _failed(container))):
            continue
        for key in ("tool_calls", "toolCalls", "calledToolsInTurn", "tools_called"):
            if not include_summary and key in ("calledToolsInTurn", "tools_called"):
                continue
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


def _native_tool_events(row: dict):
    """识别 Codex、Claude 的具名调用和工具返回。返回内容本身不作为真人作答。"""
    if hidden(row) or subagent(row):
        return
    payload = row.get("payload") if kind(row) == "response_item" else row
    if not isinstance(payload, dict) or hidden(payload):
        return
    tag = kind(payload)
    if tag in {"function_call", "custom_tool_call", "function_call_output", "custom_tool_call_output"}:
        call_type = tag.removesuffix("_output")
        ident = _call_id(payload)
        if ident and (tag != call_type or any(
                name.casefold() in CARD_NAMES for name, _ in tool_calls(payload))):
            yield (call_type, ident), tag == call_type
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
                    yield ("tool_use", ident), True
        elif role == "user" and kind(block) == "tool_result":
            ident = block.get("tool_use_id")
            if isinstance(ident, str) and ident.strip():
                yield ("tool_use", ident), False


class CardTracker:
    """每条转录独立维护。旧协议只接受相邻的单个提问与非空答复。"""

    def __init__(self, session_id: str = ""):
        self.session_id = session_id
        self.pending: tuple[str, str] | None = None
        self.native = None

    def reset(self) -> None:
        self.pending = None
        self.native = None

    def observe(self, row: dict) -> CardReply | None:
        if subagent(row):
            # 子代理不能应答主会话。缺少调用标识时，插入一行即失去相邻证据。
            if self.pending and not self.pending[1]:
                self.pending = None
            return None
        tag = kind(row)
        ids = session_ids(row)
        if ids:
            if len(ids) != 1 or (self.session_id and self.session_id != ids[0]):
                self.reset()
                return None
            self.session_id = ids[0]
        if tag == "system_message":
            return None
        for key, started in _native_tool_events(row):
            if started:
                self.native = key
            elif key == self.native:
                self.reset()
                return CardReply("completed")
        pending, self.pending = self.pending, None
        if tag != "generic":
            # 有调用标识时允许同端子代理回执穿插。无标识的旧协议无法跨记录推定配对。
            if pending and pending[1] and (request := agy_input(row)) and request.role == "receipt":
                self.pending = pending
                return None
            if tag in _AGY_CALLS or (
                    isinstance(row.get("plannerResponse"), dict) or isinstance(row.get("askQuestion"), dict)):
                calls = list(tool_calls(row))
                if len(calls) == 1:
                    name, ident = calls[0]
                    if name.casefold() in CARD_NAMES and ident is not None:
                        self.pending = (name.casefold(), ident)
            return None
        if pending is None or "userInput" in row or str(row.get("source") or "").casefold() not in ("", "model"):
            return None
        parts = [row, *(row[k] for k in ("tool_result", "toolResult") if k in row)]
        for obj in parts:
            if not isinstance(obj, dict) or subagent(obj) or hidden(obj):
                return None
            if any(name.casefold() != pending[0] for name in _tool_names(obj)):
                return None
        if _call_id(*parts) != pending[1]:
            return None
        states = {str(r[k]).casefold() for r in parts for k in ("status", "state") if k in r}
        if states and states <= _CANCEL:
            return CardReply("skipped")
        if states != {"done"} or any(_failed(r) for r in parts):
            return CardReply("failed")
        value = row.get("content")
        if not isinstance(value, str):
            return CardReply("failed")
        content = _HOST_TAG.split(value, maxsplit=1)[0]
        match = _ANSWER.search(content)
        if not match or _ANSWER.search(content, match.end()):
            return CardReply("failed")
        answer = content[match.end():].rstrip()
        if not answer or answer[0].isspace():
            return CardReply("failed")
        if answer.casefold() in _CANCEL:
            return CardReply("skipped")
        return CardReply("answered", answer)
