# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""四端会话转录与 Codex 只读 SQLite 快照解析（不依赖云盘历史模块）。"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path
from typing import Any

try:
    from runtime.l0_core import core
except ImportError:
    from _lib import core  # type: ignore[no-redef]

_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,128}$")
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
_USER_REQ_RE = re.compile(r"<USER_REQUEST>(.*?)</USER_REQUEST>", re.I | re.S)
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
    r"(?:(?<!不要)(?<!别)(?<!勿)结束访谈|不用再问|无需提问|无需再问|不用问了|(?<!不要)(?<!别)(?<!勿)(?:直接出方案|直接执行))"
)
_AGY_OBLIGATION_TAIL_BYTES = 524288
_SQLITE_MAX_BYTES = 256 * 1024 * 1024


def valid_session_id(session_id: Any) -> bool:
    if not isinstance(session_id, str):
        return False
    sid = session_id.strip()
    return bool(sid) and ".." not in sid and bool(_SESSION_ID_RE.fullmatch(sid))


def safe_session_key(session_id: Any) -> str:
    """将任意会话标识规范化为安全文件名键，供 L1 状态文件共用。"""
    sid = str(session_id or "").strip()
    if valid_session_id(sid):
        return sid
    return hashlib.sha256(sid.encode("utf-8")).hexdigest()[:16] if sid else "default"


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


def is_subagent_payload(payload: dict[str, Any]) -> bool:
    path = str(payload.get("transcript_path") or payload.get("transcriptPath") or "")
    source = payload.get("source")
    conv_id = str(payload.get("conversationId") or "").strip()
    root_id = str(payload.get("rootConversationId") or "").strip()
    if conv_id and root_id and conv_id != root_id:
        return True
    return bool(
        payload.get("agent_id")
        or payload.get("agentId")
        or payload.get("isSidechain")
        or (isinstance(source, dict) and "subagent" in source)
        or "subagents" in re.split(r"[\\/]", path.casefold())
    )


def clean_user_text(raw: Any) -> str:
    """提取真实用户输入文本，剥离宿主注入的系统上下文与模板头。"""
    if not isinstance(raw, str):
        return ""
    text = raw.replace("\r\n", "\n").replace("\r", "\n")
    m = _USER_REQ_RE.search(text)
    if m:
        text = m.group(1)
    text = _AGY_SYSTEM_WRAPPER_RE.sub("", text)
    text = _HOST_BLOCK_RE.sub("", text).strip()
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
    for key in ("prompt", "user_prompt", "userPrompt", "message", "text"):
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


def _record_user_text(row: dict[str, Any]) -> str:
    if row.get("isMeta") or row.get("isSidechain") or row.get("isCompactSummary") or row.get("hidden"):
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
    """按严格 LF 分帧扫描 JSONL 转录，提取去重后的用户发言列表。"""
    if not path or not path.is_file() or not core.is_safe_local_path(path):
        return []
    records: list[dict[str, str]] = []
    last_text = ""
    try:
        with path.open("rb") as fp:
            for _start, _end, raw_line, _complete in core.iter_jsonl_lf_lines(fp):
                if not raw_line.strip():
                    continue
                try:
                    row = json.loads(raw_line.decode("utf-8", errors="replace"))
                except (ValueError, RecursionError):
                    continue
                if not isinstance(row, dict):
                    continue
                if not _same_session(row, session_id):
                    continue
                text = _record_user_text(row)
                if text and text != last_text:
                    records.append({"content": text, "timestamp": str(row.get("timestamp") or "")})
                    last_text = text
    except OSError:
        return []
    return records


def extract_codex_sqlite_user_words(session_id: str, codex_home: Path | None = None) -> list[dict[str, str]]:
    """自包含的 Codex 只读 SQLite 临时副本原话回溯（绝不直接写锁源库，不依赖 history 模块）。"""
    if not valid_session_id(session_id):
        return []
    home = codex_home or Path(os.environ.get("CODEX_HOME") or (Path.home() / ".codex"))
    if not home.is_dir() or not core.is_safe_local_path(home):
        return []

    for db_name in ("thread_history_1.sqlite", "codex.db", "state_5.sqlite"):
        db = home / db_name
        if not db.is_file() or not core.is_safe_local_path(db):
            continue
        try:
            if db.stat().st_size > _SQLITE_MAX_BYTES:
                continue
            with tempfile.TemporaryDirectory(prefix="cae-codex-ro-") as tmp:
                copy_db = Path(tmp) / db_name
                shutil.copy2(db, copy_db)
                for ext in ("-wal", "-shm"):
                    side = db.with_name(db_name + ext)
                    if side.is_file() and core.is_safe_local_path(side) and side.stat().st_size <= _SQLITE_MAX_BYTES:
                        shutil.copy2(side, copy_db.with_name(db_name + ext))
                with closing(sqlite3.connect(copy_db.as_uri() + "?mode=ro", uri=True)) as conn:
                    conn.execute("PRAGMA trusted_schema=OFF")
                    conn.execute("PRAGMA query_only=ON")
                    conn.execute("PRAGMA temp_store=MEMORY")
                    tables = {
                        r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND rootpage>0")
                    }
                    for table in ("thread_items", "messages", "user_prompts", "prompts"):
                        if table not in tables:
                            continue
                        cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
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
                        rows = conn.execute(
                            f"SELECT {','.join(want)} FROM {table} WHERE {sid_col}=? ORDER BY {order_col}",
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
        except (OSError, sqlite3.Error, ValueError):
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


def latest_agy_checkpoint_step(path: Path) -> int:
    """扫描 Antigravity JSONL 转录，返回最新 CHECKPOINT 的 step_index（无则返回 -1）。"""
    if not path or not path.is_file() or not core.is_safe_local_path(path):
        return -1
    latest = -1
    try:
        with path.open("rb") as fp:
            for _s, _e, raw_line, _c in core.iter_jsonl_lf_lines(fp):
                if not raw_line.strip():
                    continue
                try:
                    row = json.loads(raw_line.decode("utf-8", errors="replace"))
                except (ValueError, RecursionError):
                    continue
                if isinstance(row, dict) and str(row.get("type") or "").upper() == "CHECKPOINT":
                    try:
                        step = int(row.get("step_index", -1))
                    except (TypeError, ValueError):
                        continue
                    if step > latest:
                        latest = step
    except OSError:
        return -1
    return latest


def _row_dispatches_tool(row: dict[str, Any]) -> bool:
    """判定单条转录记录是否为一次工具派发步骤（仅计派发不重复计回执）。"""
    kind = str(row.get("type") or "").casefold()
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
    """判定文件写入调用目标是否为 Antigravity 侧边栏或 Claude Code 会话级临时计划文件。"""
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
        if "/.gemini/antigravity/brain/" in norm and is_plan_basename:
            return True
        if ("/.claude/plans/" in norm or norm.startswith(".claude/plans/")) and base.endswith(".md"):
            return True
    return False


def _row_tool_calls(row: dict[str, Any]) -> list[tuple[str, Any]]:
    """提取单条转录记录中所有工具调用的 (归一化名称, 参数对象) 列表。"""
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
    kind = str(row.get("type") or "").casefold()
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


def _row_tool_names(row: dict[str, Any]) -> list[str]:
    """提取单条转录记录中所有工具调用的名称（小写归一化）。"""
    return [name for name, _args in _row_tool_calls(row)]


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


def inspect_turn_activity(
    path: Path,
    session_id: str = "",
    prev_cursor: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """单遍增量统计本会话用户轮次、工具步数、清单状态、规划只读态、CHECKPOINT 与 [plan review] 步号。"""
    empty: dict[str, Any] = {
        "user_turn_count": 0,
        "substantive_user_turns": 0,
        "turn_tool_steps": 0,
        "latest_plan_review_step": -1,
        "latest_checkpoint_step": -1,
        "checklist_seen_in_turn": False,
        "checklist_in_progress": False,
        "checklist_completed_seq": -1,
        "plan_mode_requested": False,
        "turn_has_write_or_exit": False,
        "turn_is_readonly_plan": False,
        "file_size": 0,
        "scan_offset": 0,
        "last_user_digest": "",
    }
    if not path or not path.is_file() or not core.is_safe_local_path(path):
        return empty

    try:
        stat = path.stat()
        file_size = stat.st_size
    except OSError:
        return empty

    user_turn_count = 0
    substantive_user_turns = 0
    turn_tool_steps = 0
    latest_plan_review_step = -1
    latest_checkpoint_step = -1
    checklist_seen_in_turn = False
    checklist_in_progress = False
    checklist_completed_seq = -1
    plan_mode_requested = False
    turn_has_write_or_exit = False
    last_user_digest = ""
    file_id = hashlib.sha256(os.fsencode(os.path.normcase(str(path.absolute()))) +
                             f":{stat.st_dev}:{stat.st_ino}:{session_id}".encode()).hexdigest()
    identity = {"file_id": file_id, "mtime_ns": stat.st_mtime_ns, "ctime_ns": stat.st_ctime_ns}
    reset = False
    start_offset = 0

    if isinstance(prev_cursor, dict):
        prev_off = prev_cursor.get("scan_offset")
        valid = (type(prev_off) is int and 0 < prev_off <= file_size
                 and prev_cursor.get("file_id") == file_id)
        if valid and prev_off == file_size:
            valid = (prev_cursor.get("mtime_ns") == stat.st_mtime_ns
                     and prev_cursor.get("ctime_ns") == stat.st_ctime_ns)
        elif valid:
            try:
                with path.open("rb") as probe:
                    valid = _boundary_digest(probe, prev_off) == prev_cursor.get("boundary_digest")
            except OSError:
                return empty
        reset = bool(prev_off and not valid)
        if valid:
            start_offset = prev_off
            user_turn_count = int(prev_cursor.get("user_turn_count", 0))
            substantive_user_turns = int(prev_cursor.get("substantive_user_turns", 0))
            turn_tool_steps = int(prev_cursor.get("turn_tool_steps", 0))
            latest_plan_review_step = int(prev_cursor.get("latest_plan_review_step", -1))
            latest_checkpoint_step = int(prev_cursor.get("latest_checkpoint_step", -1))
            checklist_seen_in_turn = bool(prev_cursor.get("checklist_seen_in_turn", False))
            checklist_in_progress = bool(prev_cursor.get("checklist_in_progress", False))
            checklist_completed_seq = int(prev_cursor.get("checklist_completed_seq", -1))
            plan_mode_requested = bool(prev_cursor.get("plan_mode_requested", False))
            turn_has_write_or_exit = bool(prev_cursor.get("turn_has_write_or_exit", False))
            last_user_digest = str(prev_cursor.get("last_user_digest") or "")
            if start_offset == file_size:
                return {
                    "user_turn_count": user_turn_count,
                    "substantive_user_turns": substantive_user_turns,
                    "turn_tool_steps": turn_tool_steps,
                    "latest_plan_review_step": latest_plan_review_step,
                    "latest_checkpoint_step": latest_checkpoint_step,
                    "checklist_seen_in_turn": checklist_seen_in_turn,
                    "checklist_in_progress": checklist_in_progress,
                    "checklist_completed_seq": checklist_completed_seq,
                    "plan_mode_requested": plan_mode_requested,
                    "turn_has_write_or_exit": turn_has_write_or_exit,
                    "turn_is_readonly_plan": bool(plan_mode_requested and not turn_has_write_or_exit),
                    "file_size": file_size,
                    "scan_offset": start_offset,
                    "last_user_digest": last_user_digest,
                    "boundary_digest": prev_cursor.get("boundary_digest", ""),
                    "cursor_reset": False,
                    **identity,
                }

    scan_offset = start_offset
    try:
        with path.open("rb") as fp:
            for _s, line_end, raw_line, complete in core.iter_jsonl_lf_lines(fp, start_offset=start_offset):
                if not complete:
                    break
                scan_offset = line_end
                if not raw_line.strip():
                    continue
                try:
                    row = json.loads(raw_line.decode("utf-8", errors="replace"))
                except (ValueError, RecursionError):
                    continue
                if not isinstance(row, dict):
                    continue
                if not _same_session(row, session_id):
                    continue
                kind_u = str(row.get("type") or "").upper()
                if kind_u == "CHECKPOINT":
                    try:
                        cp_step = int(row.get("step_index", -1))
                    except (TypeError, ValueError):
                        cp_step = -1
                    if cp_step > latest_checkpoint_step:
                        latest_checkpoint_step = cp_step
                    continue
                utext = _record_user_text(row)
                if utext:
                    digest = hashlib.sha256(utext.encode("utf-8", errors="replace")).hexdigest()
                    if digest != last_user_digest:
                        user_turn_count += 1
                        if not is_low_signal_ping(utext):
                            substantive_user_turns += 1
                        last_user_digest = digest
                    perm_u = str(row.get("permissionMode") or "").strip().casefold()
                    if _row_has_plan_marker(row):
                        plan_mode_requested = True
                    elif perm_u in ("default", "acceptedits", "bypasspermissions", "dontask"):
                        plan_mode_requested = False
                    turn_tool_steps = 0
                    turn_has_write_or_exit = False
                    latest_plan_review_step = -1
                    checklist_seen_in_turn = False
                    checklist_in_progress = False
                    checklist_completed_seq = -1
                    continue
                if kind_u == "SYSTEM_MESSAGE":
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
                if _row_dispatches_tool(row):
                    turn_tool_steps += 1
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
        "latest_plan_review_step": latest_plan_review_step,
        "latest_checkpoint_step": latest_checkpoint_step,
        "checklist_seen_in_turn": checklist_seen_in_turn,
        "checklist_in_progress": checklist_in_progress,
        "checklist_completed_seq": checklist_completed_seq,
        "plan_mode_requested": plan_mode_requested,
        "turn_has_write_or_exit": turn_has_write_or_exit,
        "turn_is_readonly_plan": bool(plan_mode_requested and not turn_has_write_or_exit),
        "file_size": file_size,
        "scan_offset": scan_offset,
        "last_user_digest": last_user_digest,
        "boundary_digest": boundary,
        "cursor_reset": reset,
        **identity,
    }


def inspect_last_assistant_turn(path: Path) -> tuple[str, bool, bool, bool]:
    """检查转录最后一轮助手回复，返回 (visible_text, has_reasoning, has_tool_call, was_interrupted)。"""
    if not path or not path.is_file() or not core.is_safe_local_path(path):
        return "", False, False, False
    visible_parts: list[str] = []
    has_thought = False
    has_tool_call = False
    interrupted = False
    try:
        size = path.stat().st_size
        start = max(0, size - 262144)
        with path.open("rb") as fp:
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
                if _record_user_text(row):
                    visible_parts.clear()
                    has_thought = False
                    has_tool_call = False
                    interrupted = False
                    continue
                if _row_interrupted(row):
                    interrupted = True
                kind = str(row.get("type") or "").casefold()
                pay = row.get("payload") if isinstance(row.get("payload"), dict) else None
                if kind in ("cortex_step_type_tool_call", "tool_call"):
                    has_tool_call = True
                elif kind == "event_msg" and pay:
                    if pay.get("type") == "agent_message" and isinstance(pay.get("message"), str) and pay["message"].strip():
                        visible_parts.append(pay["message"].strip())
                        has_tool_call = False
                    elif pay.get("type") == "agent_reasoning":
                        has_thought = True
                    elif pay.get("type") == "turn_aborted":
                        interrupted = True
                elif kind == "response_item" and pay:
                    if _has_reasoning(pay):
                        has_thought = True
                    pay_type = str(pay.get("type") or "").lower()
                    if pay_type in ("function_call", "custom_tool_call", "local_shell_call", "web_search_call"):
                        has_tool_call = True
                    elif pay_type == "message" and str(pay.get("role") or "").lower() == "assistant":
                        txt = _blocks_to_text(pay.get("content")).strip()
                        if txt:
                            visible_parts.append(txt)
                            has_tool_call = False
                elif kind in ("cortex_step_type_planner_response", "planner_response", "model_response") or isinstance(row.get("plannerResponse"), dict):
                    pr = row.get("plannerResponse") if isinstance(row.get("plannerResponse"), dict) else row
                    if _has_reasoning(pr):
                        has_thought = True
                    step_has_tool = bool(
                        pr.get("tool_calls")
                        or pr.get("toolCalls")
                        or isinstance(pr.get("toolCall"), dict)
                        or isinstance(row.get("toolCall"), dict)
                    )
                    has_tool_call = step_has_tool
                    txt = str(pr.get("response") or pr.get("text") or _blocks_to_text(pr.get("content")) or "").strip()
                    if txt:
                        visible_parts.append(txt)
                else:
                    msg = row.get("message") if isinstance(row.get("message"), dict) else row
                    if str(msg.get("role") or kind).lower() in ("assistant", "model", "agent"):
                        step_has_tool = bool(msg.get("tool_calls") or msg.get("toolCalls"))
                        content = msg.get("content")
                        if isinstance(content, list):
                            for blk in content:
                                if isinstance(blk, dict):
                                    if _has_reasoning(blk):
                                        has_thought = True
                                    if str(blk.get("type") or "").lower() in ("tool_use", "server_tool_use"):
                                        step_has_tool = True
                        has_tool_call = step_has_tool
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


def _is_ask_question_name(raw_name: Any) -> bool:
    if not isinstance(raw_name, str):
        return False
    name = raw_name.strip().casefold()
    return name == "ask_question" or name.endswith(":ask_question") or name.endswith(".ask_question")


def _row_calls_ask_question(row: dict[str, Any]) -> bool:
    """判定单条转录记录是否包含 ask_question 工具调用（复用单源 _row_tool_calls）。"""
    return any(tn == "ask_question" for tn, _args in _row_tool_calls(row))


_GRILL_ME_META_RE = re.compile(
    r"<ADDITIONAL_METADATA\b[^>]*>(?:(?!</ADDITIONAL_METADATA>)[\s\S])*?<GRILL_ME\b[^>]*>",
    re.I,
)
_GRILL_ME_SLASH_RE = re.compile(r"(?:^|[\s>])/grill-me(?:\s|$|<)", re.I)
_TEAMWORK_META_RE = re.compile(
    r"<ADDITIONAL_METADATA\b[^>]*>(?:(?!</ADDITIONAL_METADATA>)[\s\S])*?<TEAMWORK\b[^>]*>",
    re.I,
)


def inspect_agy_question_obligation(path: Path) -> tuple[bool, bool, int]:
    """扫描 Antigravity 转录尾部，返回 (turn_has_grill_me, turn_called_ask_question, latest_user_offset)。"""
    if not path or not path.is_file() or not core.is_safe_local_path(path):
        return False, False, -1
    turn_has_grill_me = False
    turn_has_teamwork = False
    turn_called_ask_question = False
    turn_called_teamwork = False
    latest_user_offset = -1
    try:
        size = path.stat().st_size
        start = max(0, size - _AGY_OBLIGATION_TAIL_BYTES)
        with path.open("rb") as fp:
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
                kind = str(row.get("type") or "").casefold()
                if (
                    kind in ("cortex_step_type_user_input", "user_input")
                    and not (
                        row.get("isMeta")
                        or row.get("isSidechain")
                        or row.get("isCompactSummary")
                        or row.get("hidden")
                    )
                ):
                    ui = row.get("userInput") if isinstance(row.get("userInput"), dict) else row
                    raw_source = ui.get("items") or ui.get("content") or ui.get("text")
                    if not raw_source and ui is not row:
                        raw_source = row.get("items") or row.get("content") or row.get("text")
                    raw_text = _all_raw_text(raw_source)
                    cleaned = clean_user_text(_blocks_to_text(raw_source))
                    has_grill_tag = bool(_GRILL_ME_META_RE.search(raw_text) or _GRILL_ME_SLASH_RE.search(cleaned))
                    has_tw_tag = bool(_TEAMWORK_META_RE.search(raw_text))
                    if cleaned or has_grill_tag:
                        latest_user_offset = line_start
                        turn_has_grill_me = has_grill_tag and not bool(_GRILL_ME_END_RE.search(cleaned))
                        turn_has_teamwork = has_tw_tag
                        turn_called_ask_question = False
                        turn_called_teamwork = False
                        continue
                if _row_calls_ask_question(row):
                    turn_called_ask_question = True
                if turn_has_teamwork and any(
                    tn == "invoke_subagent" and isinstance(targs, dict)
                    and str(targs.get("TypeName") or "").strip().casefold() == "teamwork"
                    for tn, targs in _row_tool_calls(row)
                ):
                    turn_called_teamwork = True
    except OSError:
        return False, False, -1
    if turn_has_teamwork and turn_called_teamwork:
        return False, turn_called_ask_question, latest_user_offset
    return turn_has_grill_me, turn_called_ask_question, latest_user_offset
