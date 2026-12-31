# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""五端事件流、用量统计与回执判定。"""

from __future__ import annotations

import json
import re
import sys
from collections import deque
from pathlib import Path
from typing import Any, Sequence

sys.dont_write_bytecode = True

_SCRIPTS = Path(__file__).resolve().parent
if not __package__ and (_SCRIPTS.parent.parent / "runtime" / "l0_core" / "core.py").is_file():
    if str(_SCRIPTS.parent.parent) not in sys.path:
        sys.path.insert(0, str(_SCRIPTS.parent.parent))

try:
    from runtime.l0_core import core
except ModuleNotFoundError as _exc:
    if not (_exc.name == "runtime" or (_exc.name or "").startswith("runtime.")):
        raise
    if _exc.__traceback__.tb_next is not None:
        raise
    if str(_SCRIPTS) not in sys.path:
        sys.path.insert(0, str(_SCRIPTS))
    import core  # type: ignore[no-redef]

# 流解析可独立离线运行。只接受协议中的模型标识、挡位和客户端别名。
_STREAM_EFFORTS = ("none", "off", "minimal", "low", "medium", "high", "xhigh", "max", "ultra", "persistent")
_MODEL_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@\[\]-]{0,255}")
_CC_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_CC_SECRET_RE = re.compile(
    r"(?<![A-Za-z0-9_-])(?:"
    r"sk-(?:proj-|ant-)?[A-Za-z0-9_-]{8,}"
    r"|AIza[0-9A-Za-z_-]{16,}"
    r"|AKIA[0-9A-Z]{16}"
    r"|gh[pousr]_[A-Za-z0-9]{16,}"
    r"|github_pat_[A-Za-z0-9_]{16,}"
    r"|glpat-[A-Za-z0-9_-]{12,}"
    r"|hf_[A-Za-z0-9]{12,}"
    r"|xox[baprs]-[A-Za-z0-9-]{10,}"
    r"|ya29\.[0-9A-Za-z_-]{12,}"
    r"|eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9._-]{10,}"
    r"|(?i:Bearer)[ \t]+[A-Za-z0-9._+/=~-]{12,}"
    r")(?![A-Za-z0-9_-])"
)
_CC_PHONE_RE = re.compile(r"(?<!\d)(?:\+?86[- ]?)?1[3-9]\d{9}(?!\d)")


def _stream_target(target: str) -> str:
    t = (target or "").strip().lower()
    if t in ("agy", "antigravity"):
        return "agy"
    if t in ("dsh", "deepseek"):
        return "dsh"
    if t in ("opencode", "oc"):
        return "opencode"
    if t in ("codex", "claude"):
        return t
    raise ValueError(f"不支持的目标客户端: {target}（可选: agy, codex, claude, dsh, opencode）")


def _stream_model(value: Any) -> str:
    if not isinstance(value, str) or any(ch in value for ch in ("\r", "\n", "\x00")):
        return ""
    base, sep, variant = value.strip().partition("#")
    if not _MODEL_NAME_RE.fullmatch(base):
        return ""
    if not sep:
        return base
    level = variant.strip().lower()
    return f"{base}#{level}" if level in _STREAM_EFFORTS else ""


PRESETS: dict[str, tuple[bool, bool, bool]] = {
    # preset -> (headless, readonly, skills)
    "review": (True, True, True),
    "clean": (True, True, False),
    "work": (True, False, True),
    "interactive": (False, False, True),
}

_CURLY_QUOTE_TRANSLATION = str.maketrans({
    "\u2018": "'",
    "\u2019": "'",
    "\u02bc": "'",
    "\uff07": "'",
    "\u201c": '"',
    "\u201d": '"',
})


def _normalize_quotes(text: str) -> str:
    """将弯单引号与弯双引号折叠为标准 ASCII 引号，防止错误模式因排版引号漏判。"""
    return (text or "").translate(_CURLY_QUOTE_TRANSLATION)


_STOP_ERROR_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "insufficient_balance",
        re.compile(
            r"\b(?:insufficient_balance|insufficient[ _]+(?:credit[ _]+)?balance|balance[ _]+insufficient"
            r"|credit\s+balance\s+is\s+too\s+low|http[ \t]*402\b|payment\s+required)\b",
            re.I,
        ),
    ),
    (
        "missing_credential",
        re.compile(
            r"\b(?:missing_credential|provider\.auth|authentication_error|invalid_api_key"
            r"|not\s+logged\s+in|account_sign_in_required|authentication\s+fails)\b",
            re.I,
        ),
    ),
    (
        "quota_exhausted",
        re.compile(
            r"\b(?:quota_exhausted|provider\.quota|provider\.rate[-_]limit|rate_limit_exceeded|rate_limit_error"
            r"|insufficient_quota|usage\s+limit(?:\s+reached|\s+exceeded)?|hit\s+your\s+usage\s+limit"
            r"|you've\s+hit\s+your\s+usage\s+limit|spend(?:ing)?\s+cap(?:\s+reached)?"
            r"|quota\s+exceeded|exceeded\s+your\s+current\s+quota)\b"
            r"|(?:doesn't|does\s+not)\s+have\s+an\s+eligible\s+[^\r\n\"]{1,80}\s+plan\b",
            re.I,
        ),
    ),
)
_NON_RETRYABLE_ERROR_CODES: frozenset[str] = frozenset({
    "quota_exhausted",
    "insufficient_balance",
    "missing_credential",
    "action_denied",
    "scope_violation",
    "readonly_violation",
    "slice_budget_exceeded",
    "directory_wildcard_forbidden",
    "invalid_arguments",
    "nested_peer_blocked",
    "binary_not_found",
    "readonly_config_unverified",
})

_OPENCODE_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{1,127}$")

_AGY_TERMINAL_OK_STATUSES: frozenset[str] = frozenset({"SUCCESS", "OK", "COMPLETED"})
_AGY_TERMINAL_ERR_STATUSES: frozenset[str] = frozenset({"ERROR", "CANCELED", "CANCELLED", "INTERRUPTED", "INVALID", "WAITING", "RUNNING"})
_AGY_TERMINAL_ALL_STATUSES: frozenset[str] = _AGY_TERMINAL_OK_STATUSES | _AGY_TERMINAL_ERR_STATUSES
_UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)
_CODEX_BENIGN_ERROR_PREFIXES: tuple[str, ...] = (
    "Codex is ignoring ",
    "`[features].codex_hooks` is deprecated",
    "Under-development features enabled:",
)

_MAX_BUFFERED_STDOUT_BYTES = 16 * 1024 * 1024
_MAX_BUFFERED_STDERR_BYTES = 2 * 1024 * 1024

_QUOTA_AUTH_ERROR_CODES: frozenset[str] = frozenset({"quota_exhausted", "insufficient_balance", "missing_credential"})
_DIAG_YA29_RE = re.compile(r"ya29\.[0-9A-Za-z._-]{7,}[0-9A-Za-z_-]")
_DIAG_URL_CREDS_RE = re.compile(r"([A-Za-z][A-Za-z0-9+.-]*://)([^/\s@]+)@")
_DIAG_PASSWD_KV_RE = re.compile(
    r"""(?i)(["']?(?:password|passwd|密码|口令|api[-_]?key|(?:access[-_]?|auth[-_]?)?token|secret)"""
    r"""["']?\s*[:=：]\s*)(?:<REDACTED_KEY>|"(?:\\.|[^"\\\r\n])*"|'(?:\\.|[^'\\\r\n])*'|[^\s"',;})\]>]+)"""
)
_DIAG_CLI_SECRET_ARG_RE = re.compile(
    r"""(?i)((?:\bsshpass[ \t]+-p|--(?:password|passwd|api[-_]?key|access[-_]?token|auth[-_]?token|secret|token))(?:=|\s+))(?:"(?:\\.|[^"\\\r\n])*"|'(?:\\.|[^'\\\r\n])*'|\S+)"""
)
_DIAG_EXPECT_SEND_RE = re.compile(
    r"""(?i)(\bsend(?:[ \t]+--)?[ \t]+)(?:"[^"\r\n]*\\r"|'[^'\r\n]*\\r')"""
)
_EXPLICIT_BALANCE_RE = re.compile(
    r"\b(?:insufficient[_ ]+(?:credit[_ ]+)?balance|balance[_ ]+insufficient|credit\s+balance\s+is\s+too\s+low|http[ \t]*402)\b",
    re.I,
)

_POLLUTED_EVENT_KINDS: frozenset[str] = frozenset({
    "tool_result",
    "tool_use",
    "user",
    "function_call_output",
    "custom_tool_call_output",
})
_POLLUTED_ROLES: frozenset[str] = frozenset({"user", "human", "tool"})
_TOOL_ONLY_EVENT_KINDS: frozenset[str] = frozenset({
    "tool_result",
    "tool_use",
    "function_call_output",
    "custom_tool_call_output",
})
_NESTED_TOOL_OUTPUT_BLOCK_TYPES: frozenset[str] = frozenset({
    "tool_result",
    "function_call_output",
    "custom_tool_call_output",
})
_CLAUDE_COMPACT_SUBTYPES: frozenset[str] = frozenset({
    "compact_boundary",
    "microcompact_boundary",
    "compact",
    "compacted",
    "auto_compact",
})
_CODEX_TOP_COMPACT_TYPES: frozenset[str] = frozenset({
    "compacted",
    "context_compacted",
    "thread.compacted",
    "turn.compacted",
})
_CODEX_ITEM_COMPACT_TYPES: frozenset[str] = frozenset({"compaction", "context_compaction"})
_CODEX_PAYLOAD_COMPACT_TYPES: frozenset[str] = frozenset({
    "compacted",
    "context_compacted",
    "thread_compacted",
    "auto_compact",
})
_CODEX_TOOL_ITEM_TYPES: frozenset[str] = frozenset({
    "command_execution",
    "mcp_tool_call",
    "tool_call",
    "function_call",
    "custom_tool_call",
    "file_change",
    "web_search",
    "web_search_call",
    "local_shell_call",
    "collab_tool_call",
})
_CODEX_TOOL_PAYLOAD_TYPES: frozenset[str] = frozenset({
    "exec_command_begin",
    "exec_command_end",
    "mcp_tool_call_begin",
    "mcp_tool_call_end",
    "patch_apply_begin",
    "patch_apply_end",
    "function_call",
    "custom_tool_call",
})
_AGY_COMPACT_TOKENS: frozenset[str] = frozenset({
    "compact",
    "compacted",
    "compaction",
    "post_compact",
    "context_compacted",
})
_DSH_COMPACT_TYPES: frozenset[str] = frozenset({
    "compact",
    "compacted",
    "compaction",
    "session/compacted",
    "context/compacted",
})
_OPENCODE_TOP_COMPACT_TYPES: frozenset[str] = frozenset({"compaction", "session.compacted"})
_NON_ERROR_SOURCE_KINDS: frozenset[str] = frozenset({
    "tool_result",
    "tool_use",
    "tool",
    "tool_call",
    "function_call",
    "function_call_output",
    "custom_tool_call",
    "custom_tool_call_output",
    "user",
})
_STICKY_FAST_HINTS: tuple[str, ...] = (
    "error", "Error", "ERROR", "fatal", "Fatal", "FATAL", "fail", "Fail", "FAIL",
    "turn.failed", "stream_error", "api_error", "abort", "aborted",
    "Abort", "ABORT", "cancel", "canceled", "cancelled", "Cancel", "CANCEL",
    "interrupted", "Interrupted", "INTERRUPT", "timeout", "print_timeout",
    "Timeout", "TIMEOUT", "incomplete", "Incomplete", "INCOMPLETE",
    "INVALID", "WAITING", "RUNNING", "exit_code", "denied_actions",
    "deniedActions", "compact", "Compact", "COMPACT", "402", "429", "quota",
    "Quota", "QUOTA", "balance", "Balance", "BALANCE", "payment", "Payment",
    "PAYMENT", "credential", "Credential", "CREDENTIAL", "api_key", "auth",
    "Auth", "AUTH", "logged", "sign_in", "usage limit", "spend", "eligible",
)


def _is_tool_or_user_event_obj(obj: dict[str, Any]) -> bool:
    """识别工具调用、工具输出帧或用户角色帧，防止工具读取的源码或日志文本误触发停机错误码。"""
    kind = str(obj.get("type") or "").strip().lower()
    ev = str(obj.get("event") or "").strip().lower()
    role = str(obj.get("role") or "").strip().lower()
    if (
        kind in _NON_ERROR_SOURCE_KINDS
        or ev in _NON_ERROR_SOURCE_KINDS
        or role in _POLLUTED_ROLES
        or obj.get("tool_use_id") is not None
        or obj.get("call_id") is not None
    ):
        return True
    sub_keys: tuple[str, ...] = (
        ("message", "item", "part", "payload", "result")
        if (ev == "result" or kind in ("result", "session.result"))
        else ("message", "item", "part", "payload")
    )
    for sub_k in sub_keys:
        sub_obj = obj.get(sub_k)
        if not isinstance(sub_obj, dict):
            continue
        sub_role = str(sub_obj.get("role") or "").strip().lower()
        sub_type = str(sub_obj.get("type") or "").strip().lower()
        if (
            sub_role in _POLLUTED_ROLES
            or sub_obj.get("tool_use_id") is not None
            or sub_obj.get("call_id") is not None
            or sub_type in _NON_ERROR_SOURCE_KINDS
            or sub_type in _CODEX_TOOL_ITEM_TYPES
            or sub_type in _CODEX_TOOL_PAYLOAD_TYPES
        ):
            return True
        sub_content = sub_obj.get("content")
        if isinstance(sub_content, list) and sub_content and all(
            isinstance(blk, dict) and str(blk.get("type") or "").strip().lower() in _NESTED_TOOL_OUTPUT_BLOCK_TYPES
            for blk in sub_content
        ):
            return True
    return False


def _is_excluded_answer_role(obj: dict[str, Any], *subs: Any) -> bool:
    msg = obj.get("message")
    for rec in (obj, msg if isinstance(msg, dict) else None, *subs):
        if isinstance(rec, dict) and str(rec.get("role") or "").strip().lower() in _POLLUTED_ROLES:
            return True
    return False


def _obj_has_compaction_marker(obj: dict[str, Any]) -> bool:
    raw_type = str(obj.get("type") or "").strip().lower()
    raw_event = str(obj.get("event") or "").strip().lower()
    kind = raw_type or raw_event
    sub = str(obj.get("subtype") or "").strip().lower()
    msg_obj = obj.get("message") if isinstance(obj.get("message"), dict) else None
    if (
        obj.get("isCompactSummary") is True
        or obj.get("is_compact_summary") is True
        or (msg_obj is not None and (msg_obj.get("isCompactSummary") is True or msg_obj.get("is_compact_summary") is True))
        or (raw_type == "system" and (sub in _CLAUDE_COMPACT_SUBTYPES or sub in _DSH_COMPACT_TYPES))
        or raw_type in _CODEX_TOP_COMPACT_TYPES
        or raw_type in _OPENCODE_TOP_COMPACT_TYPES
        or kind in _DSH_COMPACT_TYPES
        or str(obj.get("method") or "").strip().lower() in _DSH_COMPACT_TYPES
    ):
        return True
    item_obj = obj.get("item") if isinstance(obj.get("item"), dict) else None
    if item_obj is not None and str(item_obj.get("type") or "").strip().lower() in _CODEX_ITEM_COMPACT_TYPES:
        return True
    pay_obj = obj.get("payload") if isinstance(obj.get("payload"), dict) else None
    if raw_type == "event_msg" and pay_obj is not None and str(pay_obj.get("type") or "").strip().lower() in _CODEX_PAYLOAD_COMPACT_TYPES:
        return True
    part_obj = obj.get("part") if isinstance(obj.get("part"), dict) else None
    if part_obj is not None and raw_type not in ("text", "reasoning", "tool", "tool_use", "tool_result") and str(part_obj.get("type") or "").strip().lower() == "compaction":
        return True
    step_obj = obj.get("step_update") if isinstance(obj.get("step_update"), dict) else (obj.get("step") if isinstance(obj.get("step"), dict) else None)
    tokens = [raw_type, raw_event, sub]
    if step_obj is not None:
        for sk in ("type", "event", "subtype", "step_type", "stepType"):
            sv = step_obj.get(sk)
            if isinstance(sv, str) and sv.strip():
                tokens.append(sv.strip().lower())
    return any(tok and tok.removeprefix("cortex_step_type_") in _AGY_COMPACT_TOKENS for tok in tokens)


def _mask_quoted_or_plain_kv(match: re.Match[str]) -> str:
    prefix = match.group(1)
    val = match.group(0)[len(prefix):]
    if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
        return f"{prefix}{val[0]}<REDACTED_KEY>{val[0]}"
    return f"{prefix}<REDACTED_KEY>"


def _redact_diagnostic_text(text: str, *, max_chars: int = 320) -> str:
    """对错误详情、摘要与自检命令展示串脱敏（擦除令牌、密钥、邮箱、手机号、SSH 命令行口令与口令字段）。"""
    raw = core.sanitize_surrogates(str(text or "")).strip()
    if not raw:
        return ""
    out = _DIAG_YA29_RE.sub("<REDACTED_KEY>", raw)
    out = _CC_SECRET_RE.sub("<REDACTED_KEY>", out)
    out = _DIAG_URL_CREDS_RE.sub(r"\1<REDACTED>@", out)
    out = _DIAG_CLI_SECRET_ARG_RE.sub(_mask_quoted_or_plain_kv, out)
    out = _DIAG_EXPECT_SEND_RE.sub(r'\1"<REDACTED_KEY>\\r"', out)
    out = _DIAG_PASSWD_KV_RE.sub(_mask_quoted_or_plain_kv, out)
    out = _CC_EMAIL_RE.sub("<EMAIL>", out)
    out = _CC_PHONE_RE.sub("<PHONE>", out)
    out = re.sub(r"\s+", " ", out).strip()
    if len(out) > max_chars:
        return out[: max(16, max_chars - 3)].rstrip() + "..."
    return out


_STATUS_SUB_KEYS: tuple[str, ...] = (
    "part",
    "response",
    "turn",
    "result",
    "message",
    "item",
    "payload",
)


def _is_benign_codex_warning_obj(obj: dict[str, Any]) -> bool:
    if _failed_client_record(obj):
        return False
    if str(obj.get("type") or "").strip().lower() == "item.completed" and isinstance(obj.get("item"), dict):
        item = obj["item"]
        return str(item.get("type") or "").strip().lower() == "error" and _codex_warning(item)
    return False


def _has_failed_status_record(obj: dict[str, Any], canon: str = "") -> bool:
    if _is_benign_codex_warning_obj(obj):
        return False
    records = (
        obj,
        *(_client_records(canon, obj) if canon else ()),
        *(
            sub_d
            for sub_k in _STATUS_SUB_KEYS
            if isinstance((sub_d := obj.get(sub_k)), dict)
        ),
    )
    return any(_failed_client_record(r) for r in records)


def _sticky_stream_level(line: str) -> int:
    """判定有界行缓冲区的粘性等级：2 为终态错误、被拒动作或压缩帧，1 为非终态重试帧，0 为普通帧。"""
    if not line or not any(h in line for h in _STICKY_FAST_HINTS):
        return 0
    s = line.strip()
    if not s:
        return 0
    try:
        obj = json.loads(s)
    except (ValueError, RecursionError):
        return 2 if _match_stop_error_text(s) else 0
    if not isinstance(obj, dict):
        return 0
    if _obj_has_compaction_marker(obj):
        return 2
    if _is_tool_or_user_event_obj(obj):
        return 0
    if _is_non_terminal_retry_event(obj):
        return 1 if _classify_error_object_stop_code(obj, treat_retry_as_terminal=True) else 0
    if _classify_error_object_stop_code(obj, treat_retry_as_terminal=False) or _collect_denied_actions(obj):
        return 2
    kind = str(obj.get("type") or "").strip().lower()
    ev = str(obj.get("event") or "").strip().lower()
    sub = str(obj.get("subtype") or "").strip().lower()
    if (
        kind in ("turn.failed", "response.failed", "response.incomplete", "fatal", "stream_error", "api_error", "error")
        or ev in ("error", "failed")
        or obj.get("is_error") is True
        or sub.startswith("error")
        or _has_failed_status_record(obj)
    ):
        return 2
    if kind == "item.completed" and isinstance(obj.get("item"), dict):
        item = obj["item"]
        if str(item.get("type") or "").strip().lower() == "error" and not _codex_warning(item):
            return 2
    if kind == "event_msg" and isinstance(obj.get("payload"), dict):
        if str(obj["payload"].get("type") or "").strip().lower() in ("error", "turn_aborted", "stream_error", "failed"):
            return 2
    agy_res = _agy_result(obj)
    if agy_res is not None:
        st = str(agy_res.get("status") or "").strip().upper()
        if (st and st not in _AGY_TERMINAL_OK_STATUSES) or agy_res.get("error") or (type(agy_res.get("exit_code")) is int and agy_res["exit_code"] != 0):
            return 2
    return 0


def _is_sticky_stream_line(line: str) -> bool:
    """判定是否需要在有界行缓冲区中优先保留的控制、错误、被拒动作或压缩事件行。"""
    return _sticky_stream_level(line) > 0


def _event_clears_pending_retry(obj: dict[str, Any], canon: str = "") -> bool:
    """判定事件帧是否表明先前非终态自动重试已恢复解除。"""
    if _is_tool_or_user_event_obj(obj) or _is_non_terminal_retry_event(obj):
        return False
    kind = str(obj.get("type") or "").strip().lower()
    ev = str(obj.get("event") or "").strip().lower()
    sub = str(obj.get("subtype") or "").strip().lower()
    if (
        kind in ("turn.failed", "response.failed", "response.incomplete", "fatal", "stream_error", "api_error", "error")
        or ev in ("error", "failed")
        or obj.get("is_error") is True
        or sub.startswith("error")
        or _has_failed_status_record(obj, canon)
    ):
        return False
    if (not canon or canon == "codex") and kind == "turn.completed":
        return True
    if (not canon or canon == "opencode") and kind == "step_finish":
        return True
    if not canon or canon == "agy":
        agy_res = _agy_result(obj)
        if agy_res is not None:
            st = str(agy_res.get("status") or "").strip().upper()
            agy_sub = str(agy_res.get("subtype") or "").strip().lower()
            if (
                (not st or st in _AGY_TERMINAL_OK_STATUSES)
                and not agy_res.get("error")
                and agy_res.get("is_error") is not True
                and not agy_sub.startswith("error")
                and not (type(agy_res.get("exit_code")) is int and agy_res["exit_code"] != 0)
                and not _is_excluded_answer_role(obj, agy_res)
            ):
                return True
            if canon == "agy":
                return False
    if not canon or canon == "codex":
        if kind == "item.completed" and isinstance(obj.get("item"), dict):
            item = obj["item"]
            if (
                item.get("type") == "agent_message"
                and item.get("phase") != "commentary"
                and not _is_excluded_answer_role(obj, item)
                and isinstance(item.get("text"), str)
                and bool(item["text"].strip())
            ):
                return True
        elif kind == "event_msg" and isinstance(obj.get("payload"), dict):
            pay = obj["payload"]
            if (
                str(pay.get("type") or "").strip().lower() == "agent_message"
                and pay.get("phase") != "commentary"
                and not _is_excluded_answer_role(obj, pay)
                and isinstance(pay.get("message"), str)
                and bool(pay["message"].strip())
            ):
                return True
    if (not canon or canon == "claude") and kind == "result" and ev != "result":
        if (
            obj.get("is_error") is not True
            and not sub.startswith("error")
            and not (isinstance(obj.get("result"), dict) and str(obj["result"].get("status") or "").strip().upper() in _AGY_TERMINAL_ERR_STATUSES)
            and not _is_excluded_answer_role(obj)
        ):
            return True
    if (not canon or canon == "dsh") and kind == "final":
        if not _is_excluded_answer_role(obj) and isinstance(obj.get("text"), str) and bool(obj["text"].strip()):
            return True
    if (not canon or canon == "opencode") and kind == "text":
        part_obj = obj.get("part") if isinstance(obj.get("part"), dict) else {}
        if all(str(src.get("role") or "assistant").strip().lower() == "assistant" for src in (obj, part_obj)):
            txt = part_obj.get("text") if isinstance(part_obj.get("text"), str) else (obj.get("text") if isinstance(obj.get("text"), str) else "")
            if txt.strip():
                return True
    return False


class _BoundedLineBuffer:
    """有界内存行缓冲（超预算时淘汰最旧普通行并粘性保留关键终态错误或压缩帧，保留精确行计数）。"""

    _MAX_STICKY_LINES = 64

    def __init__(self, max_bytes: int) -> None:
        self.max_bytes = max(1024, max_bytes)
        self.lines: deque[str] = deque()
        self._sizes: deque[int] = deque()
        self._sticky: deque[int] = deque()
        self._sticky_bytes = 0
        self._sticky_count = 0
        self._has_unsettled_retry = False
        self.total_bytes = 0
        self.total_count = 0
        self.dropped_oversize = False

    def _clear_retry_sticky(self, *, drop_lines: bool = False) -> None:
        if not self._has_unsettled_retry:
            return
        if drop_lines:
            kept_l: deque[str] = deque()
            kept_s: deque[int] = deque()
            kept_k: deque[int] = deque()
            while self.lines:
                ln, lsz, klv = self.lines.popleft(), self._sizes.popleft(), self._sticky.popleft()
                is_rt = klv == 1
                if not is_rt and "retry" in ln:
                    try:
                        parsed_o = json.loads(ln)
                        is_rt = isinstance(parsed_o, dict) and _is_non_terminal_retry_event(parsed_o)
                    except (ValueError, RecursionError):
                        pass
                if is_rt:
                    self.total_bytes -= lsz
                    if klv:
                        self._sticky_bytes -= lsz
                        self._sticky_count -= 1
                else:
                    kept_l.append(ln)
                    kept_s.append(lsz)
                    kept_k.append(klv)
            self.lines, self._sizes, self._sticky = kept_l, kept_s, kept_k
        else:
            for idx, klv in enumerate(self._sticky):
                if klv == 1:
                    self._sticky[idx] = 0
                    self._sticky_bytes -= self._sizes[idx]
                    self._sticky_count -= 1
        self._has_unsettled_retry = False

    def append(self, line: str) -> None:
        self.total_count += 1
        sz = len(line.encode("utf-8", errors="replace")) or 1
        # 缓冲区自身仅对单行不超过 4 MiB 的事件解析重试解除信号；超长帧或跨淘汰周期的完整状态同步须由调用方逐行维护并传入 telemetry_state。
        if self._has_unsettled_retry and sz <= 4 * 1024 * 1024:
            s_trim = line.strip()
            if s_trim.startswith("{"):
                try:
                    cand_obj = json.loads(s_trim)
                except (ValueError, RecursionError):
                    cand_obj = None
                if isinstance(cand_obj, dict) and _event_clears_pending_retry(cand_obj):
                    self._clear_retry_sticky(drop_lines=(sz > self.max_bytes))
        if sz > self.max_bytes:
            self.dropped_oversize = True
            return
        while self.lines and (self.total_bytes + sz) > self.max_bytes:
            if not self._sticky[0]:
                self.lines.popleft()
                self.total_bytes -= self._sizes.popleft()
                self._sticky.popleft()
                continue
            kept: list[tuple[str, int, int]] = []
            while self.lines and self._sticky[0]:
                kept.append((self.lines.popleft(), self._sizes.popleft(), self._sticky.popleft()))
            if self.lines:
                self.lines.popleft()
                self.total_bytes -= self._sizes.popleft()
                self._sticky.popleft()
            elif kept:
                drop_idx = next((idx for idx, it in enumerate(kept) if it[2] == 1), 0)
                _, old_sz, _ = kept.pop(drop_idx)
                self.total_bytes -= old_sz
                self._sticky_bytes -= old_sz
                self._sticky_count -= 1
            for k_ln, k_sz, k_lv in reversed(kept):
                self.lines.appendleft(k_ln)
                self._sizes.appendleft(k_sz)
                self._sticky.appendleft(k_lv)
        raw_lv = _sticky_stream_level(line)
        if raw_lv == 1:
            self._has_unsettled_retry = True
        if raw_lv == 2 and sz <= (self.max_bytes // 2):
            while (
                (self._sticky_count >= self._MAX_STICKY_LINES or (self._sticky_bytes + sz) > (self.max_bytes // 2))
                and 1 in self._sticky
            ):
                for idx, lv in enumerate(self._sticky):
                    if lv == 1:
                        self._sticky[idx] = 0
                        self._sticky_bytes -= self._sizes[idx]
                        self._sticky_count -= 1
                        break
        sticky_lv = (
            raw_lv
            if (
                raw_lv > 0
                and self._sticky_count < self._MAX_STICKY_LINES
                and (self._sticky_bytes + sz) <= (self.max_bytes // 2)
            )
            else 0
        )
        self.lines.append(line)
        self._sizes.append(sz)
        self._sticky.append(sticky_lv)
        if sticky_lv:
            self._sticky_bytes += sz
            self._sticky_count += 1
        self.total_bytes += sz


def _is_benign_codex_error(message: str) -> bool:
    """Codex 0.178 启动时以 item.completed 错误帧输出配置告警，不能当作失败事件。"""
    return any(message.lstrip().startswith(prefix) for prefix in _CODEX_BENIGN_ERROR_PREFIXES)


def _codex_warning(item: dict[str, Any]) -> bool:
    return str(item.get("severity") or "").strip().lower() == "warning" or _is_benign_codex_error(
        str(item.get("message") or "")
    )


def apply_preset(
    preset: str,
    *,
    headless: bool | None = None,
    readonly: bool | None = None,
    skills: bool | None = None,
) -> tuple[bool, bool, bool]:
    p = (preset or "review").strip().lower()
    if p not in PRESETS:
        raise ValueError(f"无效的 preset: {preset}")
    h, r, s = PRESETS[p]
    return (h if headless is None else headless, r if readonly is None else readonly, s if skills is None else skills)


def _match_stop_error_text(text: str) -> str:
    if not text:
        return ""
    norm = _normalize_quotes(text)
    for code, pat in _STOP_ERROR_PATTERNS:
        if pat.search(norm):
            return code
    return ""


def _is_non_terminal_retry_event(obj: dict[str, Any]) -> bool:
    """判定是否为非终态自动重试事件（若同时携带明确终态错误标记则不予豁免）。"""
    kind = str(obj.get("type") or "").strip().lower()
    ev = str(obj.get("event") or "").strip().lower()
    sub = str(obj.get("subtype") or "").strip().lower()
    if kind != "retry" and ev != "retry":
        return False
    return (
        kind not in ("error", "fatal", "turn.failed", "response.failed", "response.incomplete", "stream_error", "api_error")
        and ev not in ("error", "failed")
        and not sub.startswith("error")
        and obj.get("is_error") is not True
    )


def _parse_http_code(val: Any) -> int | None:
    if type(val) is int and 100 <= val <= 599:
        return val
    if isinstance(val, str):
        s = val.strip()
        if len(s) == 3 and s.isascii() and s.isdigit():
            num = int(s, 10)
            if 100 <= num <= 599:
                return num
    return None


def _iter_error_containers(
    obj: dict[str, Any],
    err_val: Any = None,
    extra_container: dict[str, Any] | Sequence[dict[str, Any] | None] | None = None,
) -> tuple[dict[str, Any], ...]:
    clean_obj = _strip_excluded_diag_content(obj) if isinstance(obj, dict) else {}
    err_dict = _strip_excluded_diag_content(err_val) if isinstance(err_val, dict) else {}
    err_data = err_dict.get("data") if isinstance(err_dict.get("data"), dict) else {}
    data_err = err_data.get("error") if isinstance(err_data.get("error"), dict) else {}
    direct_err = err_dict.get("error") if isinstance(err_dict.get("error"), dict) else {}
    extras = extra_container if isinstance(extra_container, (tuple, list)) else (extra_container,)
    expanded_extras: list[dict[str, Any]] = []
    for raw_c in extras:
        c = _strip_excluded_diag_content(raw_c) if isinstance(raw_c, dict) else {}
        if not isinstance(c, dict) or not c:
            continue
        expanded_extras.append(c)
        c_data = c.get("data") if isinstance(c.get("data"), dict) else {}
        if c_data:
            expanded_extras.append(c_data)
            if isinstance(c_data.get("error"), dict):
                expanded_extras.append(c_data["error"])
        if isinstance(c.get("error"), dict):
            expanded_extras.append(c["error"])
    return tuple(
        c
        for c in (err_dict, err_data, data_err, direct_err, *expanded_extras, clean_obj)
        if isinstance(c, dict) and c and not _is_excluded_diag_tool_block(c)
    )


def _container_http_code(container: dict[str, Any]) -> int | None:
    for key in ("status", "statusCode", "status_code", "httpStatus", "http_status"):
        code = _parse_http_code(container.get(key))
        if code is not None:
            return code
    return None


def _container_structured_class(container: dict[str, Any]) -> str:
    hits: set[str] = set()
    for key in ("type", "code", "error_code"):
        raw = container.get(key)
        if not isinstance(raw, str):
            continue
        t = raw.strip().lower()
        if t in (
            "provider.quota",
            "provider.rate-limit",
            "provider.rate_limit",
            "quota_exhausted",
            "rate_limit_exceeded",
            "rate_limit_error",
            "insufficient_quota",
        ):
            hits.add("quota_exhausted")
        elif t in ("insufficient_balance", "balance_insufficient"):
            hits.add("insufficient_balance")
        elif t in ("provider.auth", "missing_credential", "authentication_error", "invalid_api_key", "account_sign_in_required"):
            hits.add("missing_credential")
    for prio in ("insufficient_balance", "missing_credential", "quota_exhausted"):
        if prio in hits:
            return prio
    return ""


_HTTP_TEXT_CODE_RE = re.compile(r"\bhttp(?:/[123](?:\.\d)?)?[ \t]+([45]\d{2})\b", re.I)
_NON_STOP_CONFLICT_ERROR_TYPES: frozenset[str] = frozenset({
    "server_error",
    "internal_error",
    "internal_server_error",
    "bad_gateway",
    "service_unavailable",
    "gateway_timeout",
    "overloaded_error",
    "invalid_request_error",
    "bad_request",
    "bad_request_error",
    "not_found",
    "not_found_error",
    "permission_error",
    "forbidden",
    "conflict",
    "unprocessable_entity",
    "timeout_error",
    "connection_error",
})


def _container_explicit_http_error_code(container: dict[str, Any]) -> int | None:
    code = _container_http_code(container)
    if code is not None and 400 <= code <= 599:
        return code
    c_code = _parse_http_code(container.get("code"))
    if c_code is not None and 400 <= c_code <= 599:
        return c_code
    for key in ("status", *_ERROR_DETAIL_MSG_KEYS):
        val = container.get(key)
        if isinstance(val, str) and (m := _HTTP_TEXT_CODE_RE.search(val)):
            return int(m.group(1), 10)
    return None


def _container_has_non_stop_error_type(container: dict[str, Any]) -> bool:
    if _container_structured_class(container):
        return False
    for key in ("type", "code", "error_code"):
        raw = container.get(key)
        if not isinstance(raw, str):
            continue
        t = raw.strip().lower()
        if t in _NON_STOP_CONFLICT_ERROR_TYPES or t.endswith("_server_error"):
            return True
    return False


def _container_effective_class(container: dict[str, Any]) -> str:
    c_cls = _container_structured_class(container)
    c_http = _container_http_code(container)
    if c_cls == "insufficient_balance" or c_http == 402:
        return "insufficient_balance"
    if c_cls == "missing_credential":
        return "missing_credential"
    if c_cls == "quota_exhausted" or c_http == 429:
        return "quota_exhausted"
    return ""


_RESP_DIAG_KEYS: tuple[str, ...] = (
    "error",
    "status_details",
    "incomplete_details",
    "message",
    "detail",
    "reason",
    "code",
    "error_code",
    "status",
)
_RESP_EXCLUDED_CONTENT_KEYS: frozenset[str] = frozenset({
    "output",
    "input",
    "instructions",
    "tools",
    "messages",
    "prompt",
})
_ERROR_DETAIL_MSG_KEYS: tuple[str, ...] = (
    "message",
    "detail",
    "reason",
    "error_description",
    "description",
    "text",
)


_DIAG_EXCLUDED_TOOL_TYPES: frozenset[str] = frozenset({
    "tool_result",
    "function_call_output",
    "tool_output",
    "tool_use",
    "function_call",
    "mcp_tool_result",
    "custom_tool_call_output",
    "tool_call",
    "custom_tool_call",
    "mcp_tool_call",
})
_OMIT_DIAG_NODE = object()


def _is_excluded_diag_tool_block(obj: dict[str, Any]) -> bool:
    kind = str(obj.get("type") or "").strip().lower()
    role = str(obj.get("role") or "").strip().lower()
    return (
        kind in _DIAG_EXCLUDED_TOOL_TYPES
        or role == "tool"
        or obj.get("tool_use_id") is not None
        or obj.get("tool_call_id") is not None
        or obj.get("call_id") is not None
    )


def _strip_excluded_diag_content(val: Any, *, _depth: int = 0) -> Any:
    if _depth > 64:
        return ""
    if isinstance(val, dict):
        if _is_excluded_diag_tool_block(val):
            return {} if _depth == 0 else _OMIT_DIAG_NODE
        out_d: dict[str, Any] = {}
        for k, v in val.items():
            if k in _RESP_EXCLUDED_CONTENT_KEYS:
                continue
            cleaned_v = _strip_excluded_diag_content(v, _depth=_depth + 1)
            if cleaned_v is _OMIT_DIAG_NODE or (bool(v) and isinstance(cleaned_v, (dict, list)) and not cleaned_v):
                continue
            out_d[k] = cleaned_v
        if not out_d and val and _depth > 0:
            return _OMIT_DIAG_NODE
        return out_d
    if isinstance(val, (list, tuple)):
        out_l: list[Any] = []
        for item in val:
            cleaned_item = _strip_excluded_diag_content(item, _depth=_depth + 1)
            if cleaned_item is _OMIT_DIAG_NODE or (bool(item) and isinstance(cleaned_item, (dict, list)) and not cleaned_item):
                continue
            out_l.append(cleaned_item)
        if not out_l and val and _depth > 0:
            return _OMIT_DIAG_NODE
        return out_l
    return val


def _dump_diag_dict_excluding_content(mapping: Any) -> str:
    if isinstance(mapping, str):
        return mapping
    filtered = _strip_excluded_diag_content(mapping)
    return json.dumps(filtered, ensure_ascii=False) if filtered else ""


def _collect_response_diag_texts(resp_obj: dict[str, Any]) -> list[str]:
    """仅从响应对象的错误与状态元数据字段提取停机诊断文本，排除会话输入与工具输出数组。"""
    parts: list[str] = []
    for key in _RESP_DIAG_KEYS:
        val = resp_obj.get(key)
        if isinstance(val, str) and val:
            parts.append(val)
        elif isinstance(val, (dict, list, tuple)) and val:
            dumped = _dump_diag_dict_excluding_content(val)
            if dumped:
                parts.append(dumped)
    return parts


def _extract_http_status_code(
    obj: dict[str, Any],
    err_val: Any = None,
    *,
    extra_container: dict[str, Any] | Sequence[dict[str, Any] | None] | None = None,
) -> int | None:
    codes: list[int] = []
    for container in _iter_error_containers(obj, err_val, extra_container):
        for key in ("status", "statusCode", "status_code", "httpStatus", "http_status"):
            code = _parse_http_code(container.get(key))
            if code is not None:
                codes.append(code)
    if 402 in codes:
        return 402
    if 429 in codes:
        return 429
    return codes[0] if codes else None


def _classify_structured_error_type(
    obj: dict[str, Any],
    err_val: Any = None,
    *,
    extra_container: dict[str, Any] | Sequence[dict[str, Any] | None] | None = None,
) -> str:
    hits = {
        cls
        for container in _iter_error_containers(obj, err_val, extra_container)
        if (cls := _container_structured_class(container))
    }
    for prio in ("insufficient_balance", "missing_credential", "quota_exhausted"):
        if prio in hits:
            return prio
    return ""


def _resolve_stop_code_priority(structured: str, http_code: int | None, txt: str) -> str:
    matched = _match_stop_error_text(txt)
    if (
        structured == "insufficient_balance"
        or http_code == 402
        or bool(txt and _EXPLICIT_BALANCE_RE.search(txt))
        or matched == "insufficient_balance"
    ):
        return "insufficient_balance"
    if structured == "missing_credential" or matched == "missing_credential":
        return "missing_credential"
    if structured == "quota_exhausted" or http_code == 429 or matched == "quota_exhausted":
        return "quota_exhausted"
    return structured or matched


def _is_agy_flat_terminal_obj(obj: dict[str, Any]) -> bool:
    return bool(
        not obj.get("event")
        and not obj.get("type")
        and isinstance(obj.get("status"), str)
        and (
            obj["status"].strip().upper() in _AGY_TERMINAL_ALL_STATUSES
            or "response" in obj
            or "error" in obj
            or "conversation_id" in obj
        )
    )


def _agy_result(obj: dict[str, Any]) -> dict[str, Any] | None:
    if _is_tool_or_user_event_obj(obj):
        return None
    if obj.get("event") == "result" or obj.get("type") in ("result", "session.result"):
        return obj["result"] if isinstance(obj.get("result"), dict) else obj
    return obj if _is_agy_flat_terminal_obj(obj) else None


def _classify_nested_container_stop_code(
    obj: dict[str, Any],
    sub_container: dict[str, Any],
    *,
    exclude_prose_keys: tuple[str, ...] = (),
) -> str:
    sub_err = sub_container.get("error") if sub_container.get("error") is not None else obj.get("error")
    diag_src = (
        {k: v for k, v in sub_container.items() if k not in exclude_prose_keys}
        if exclude_prose_keys
        else sub_container
    )
    top_err = obj.get("error") if (sub_container.get("error") is not None and isinstance(obj.get("error"), dict)) else None
    extra_c = (diag_src, top_err)
    structured = _classify_structured_error_type(obj, sub_err, extra_container=extra_c)
    txt_parts = [_dump_diag_dict_excluding_content(diag_src)]
    if top_err is not None:
        txt_parts.append(_dump_diag_dict_excluding_content(top_err))
    txt = _normalize_quotes("\n".join(p for p in txt_parts if p))
    http_code = _extract_http_status_code(obj, sub_err, extra_container=extra_c)
    return _resolve_stop_code_priority(structured, http_code, txt)


def _classify_error_object_stop_code(obj: dict[str, Any], *, treat_retry_as_terminal: bool = False) -> str:
    kind = str(obj.get("type") or "").strip().lower()
    ev = str(obj.get("event") or "").strip().lower()
    sub = str(obj.get("subtype") or "").strip().lower()
    if (
        _is_tool_or_user_event_obj(obj)
        or kind in ("item.started", "item.updated", "reasoning", "step_start", "background_wait")
        or (not treat_retry_as_terminal and _is_non_terminal_retry_event(obj))
    ):
        return ""
    if kind == "item.completed" and isinstance(obj.get("item"), dict):
        item = obj["item"]
        item_type = str(item.get("type") or "").lower()
        if item_type == "error":
            if _is_benign_codex_warning_obj(obj):
                return ""
            nested_code = _classify_nested_container_stop_code(obj, item)
            if nested_code:
                return nested_code
        elif _failed_client_record(item) or _failed_client_record(obj):
            nested_code = _classify_nested_container_stop_code(obj, item, exclude_prose_keys=("text",))
            if nested_code:
                return nested_code
        else:
            return ""
    if kind == "event_msg" and isinstance(obj.get("payload"), dict):
        pay = obj["payload"]
        pay_type = str(pay.get("type") or "").lower()
        if pay_type in ("error", "turn_aborted", "stream_error", "failed"):
            nested_code = _classify_nested_container_stop_code(obj, pay)
            if nested_code:
                return nested_code
        elif _failed_client_record(pay) or _failed_client_record(obj):
            nested_code = _classify_nested_container_stop_code(obj, pay, exclude_prose_keys=("message", "text"))
            if nested_code:
                return nested_code
        else:
            return ""
    resp_obj = obj.get("response") if isinstance(obj.get("response"), dict) else None
    resp_failed = bool(
        resp_obj is not None
        and (kind == "response.failed" or str(resp_obj.get("status") or "").strip().lower() == "failed")
    )
    part_obj = obj.get("part") if isinstance(obj.get("part"), dict) else None
    res_nest = obj.get("result") if (ev == "result" or kind in ("result", "session.result")) and isinstance(obj.get("result"), dict) else None
    res_nest_err = bool(
        res_nest is not None
        and (res_nest.get("error") or str(res_nest.get("status") or "").strip().upper() in _AGY_TERMINAL_ERR_STATUSES)
    )
    allow_part_err = bool(
        treat_retry_as_terminal
        or kind in ("error", "fatal", "turn.failed", "response.failed", "stream_error", "api_error")
        or ev in ("error", "failed")
        or sub.startswith("error")
        or obj.get("is_error") is True
    )
    err_val: Any = None
    for cand_ev in (
        obj.get("error"),
        resp_obj.get("error") if (resp_failed and resp_obj is not None) else None,
        res_nest.get("error") if (res_nest_err and res_nest is not None) else None,
        part_obj.get("error") if (allow_part_err and part_obj is not None) else None,
    ):
        if cand_ev is None:
            continue
        cleaned_ev = _strip_excluded_diag_content(cand_ev) if isinstance(cand_ev, (dict, list, tuple)) else cand_ev
        if cleaned_ev:
            err_val = cleaned_ev
            break
    extra_c = tuple(
        c
        for c in (
            resp_obj if resp_failed else None,
            res_nest if res_nest_err else None,
            part_obj if allow_part_err else None,
        )
        if c is not None
    )
    if err_val:
        structured = _classify_structured_error_type(obj, err_val, extra_container=extra_c)
        err_txt = _normalize_quotes(_dump_diag_dict_excluding_content(err_val))
        http_code = _extract_http_status_code(obj, err_val, extra_container=extra_c)
        resolved = _resolve_stop_code_priority(structured, http_code, err_txt)
        if resolved:
            return resolved
    is_err_event = (
        allow_part_err
        or resp_failed
        or (kind == "result" and (obj.get("is_error") is True or sub == "error"))
    )
    if is_err_event:
        structured = _classify_structured_error_type(obj, err_val, extra_container=extra_c)
        candidates: list[str] = []
        for k in ("code", "error_code", "type", "message", "result", "detail", "reason", "text"):
            v = obj.get(k)
            if isinstance(v, str) and v:
                candidates.append(v)
            elif isinstance(v, dict):
                dumped = _dump_diag_dict_excluding_content(v)
                if dumped:
                    candidates.append(dumped)
        if resp_failed and resp_obj is not None:
            candidates.extend(_collect_response_diag_texts(resp_obj))
        if part_obj is not None:
            dumped_part = _dump_diag_dict_excluding_content(part_obj)
            if dumped_part:
                candidates.append(dumped_part)
        joined_cand = _normalize_quotes("\n".join(candidates))
        http_code = _extract_http_status_code(obj, err_val, extra_container=extra_c)
        return _resolve_stop_code_priority(structured, http_code, joined_cand)
    if res_nest_err and res_nest is not None:
        structured = _classify_structured_error_type(obj, None, extra_container=res_nest)
        res_txt = _normalize_quotes(_dump_diag_dict_excluding_content(res_nest))
        http_code = _extract_http_status_code(obj, None, extra_container=res_nest)
        return _resolve_stop_code_priority(structured, http_code, res_txt)
    if not ev and not kind and isinstance(obj.get("status"), str):
        if obj["status"].strip().upper() in _AGY_TERMINAL_ERR_STATUSES:
            structured = _classify_structured_error_type(obj)
            flat_txt = _normalize_quotes(_dump_diag_dict_excluding_content(obj))
            http_code = _extract_http_status_code(obj)
            return _resolve_stop_code_priority(structured, http_code, flat_txt)
    return ""


def _detect_stop_error(line: str, *, from_stderr: bool = False) -> str:
    """仅从标准错误诊断行或结构化协议错误事件中识别停机错误码，严禁误匹配普通 stdout、tool_result 正文或正常答复。"""
    s = (line or "").strip()
    if not s:
        return ""
    try:
        obj = json.loads(s)
    except (ValueError, RecursionError):
        return _match_stop_error_text(s) if from_stderr else ""
    if not isinstance(obj, dict):
        return ""
    return _classify_error_object_stop_code(obj, treat_retry_as_terminal=False)


def _extract_agy_conversation_id(line: str) -> str:
    """从 agy stream-json 行提取合法 UUID 格式的 conversation_id，用于结束后精确清理本次无头临时会话。"""
    s = (line or "").strip()
    if not s:
        return ""
    try:
        obj = json.loads(s)
    except (ValueError, RecursionError):
        return ""
    if not isinstance(obj, dict):
        return ""
    candidates: list[Any] = [obj.get("conversation_id")]
    for subkey in ("init", "step_update", "result"):
        sub = obj.get(subkey)
        if isinstance(sub, dict):
            candidates.append(sub.get("conversation_id"))
    for cand in candidates:
        if isinstance(cand, str):
            val = cand.strip()
            if _UUID_RE.match(val):
                return val
    return ""


def _extract_opencode_session_id(line: str) -> str:
    """从 OpenCode `--format json` 事件行提取安全格式的 sessionID，用于结束后执行 `--standalone session delete` 清理。"""
    s = (line or "").strip()
    if not s:
        return ""
    try:
        obj = json.loads(s)
    except (ValueError, RecursionError):
        return ""
    if not isinstance(obj, dict):
        return ""
    part = obj.get("part") if isinstance(obj.get("part"), dict) else {}
    for cand in (obj.get("sessionID"), obj.get("session_id"), part.get("sessionID"), part.get("session_id")):
        if isinstance(cand, str):
            val = cand.strip()
            if _OPENCODE_SESSION_ID_RE.fullmatch(val):
                return val
    return ""


def _client_records(canon: str, obj: dict[str, Any]) -> tuple[dict[str, Any], ...]:
    """统一定位客户端状态和模型记录，排除工具输出及无来源的参数。"""
    kind = obj.get("type") or obj.get("event")
    if kind == "init" or (kind == "system" and obj.get("subtype") == "init"):
        detail = obj.get("init")
    elif canon == "agy" and (
        kind in ("result", "session.result") or (
            not kind and obj.get("conversation_id") and isinstance(obj.get("response"), str)
            and str(obj.get("status")).upper() in _AGY_TERMINAL_OK_STATUSES
        )
    ):
        detail = obj.get("result")
    elif canon == "opencode" and kind in ("step_start", "step_finish", "text"):
        detail = obj.get("part")
    elif canon == "claude" and kind in ("assistant", "result"):
        detail = obj.get("message")
    elif canon == "codex" and kind in ("response.created", "response.completed", "turn.started", "turn.completed"):
        detail = obj.get("response")
    elif canon == "dsh" and kind == "final":
        detail = None
    else:
        return ()
    return (obj, detail) if isinstance(detail, dict) else (obj,)


_FAILED_RECORD_STATUSES: frozenset[str] = frozenset({
    "failed",
    "failure",
    "error",
    "abort",
    "aborted",
    "cancel",
    "canceled",
    "cancelled",
    "interrupted",
    "timeout",
    "print_timeout",
    "incomplete",
})


def _failed_client_record(record: dict[str, Any]) -> bool:
    err = record.get("error")
    has_err = bool(err.strip()) if isinstance(err, str) else bool(err)
    if record.get("is_error") is True or has_err or str(record.get("subtype") or "").strip().lower().startswith("error"):
        return True
    for key in ("status", "reason", "finish_reason", "finished_reason", "stop_reason"):
        value = record.get(key)
        if isinstance(value, dict):
            value = value.get("kind") or value.get("type") or value.get("reason")
        if str(value or "").strip().lower() in _FAILED_RECORD_STATUSES:
            return True
    return False


def _confirmed_settings(canon: str, obj: dict[str, Any]) -> tuple[str, str]:
    """仅在同一客户端事件内补全挡位，不跨模型或跨事件推断。"""
    records = _client_records(canon, obj)
    if (
        not records
        or _has_failed_status_record(obj, canon)
        or any(record.get("role") not in (None, "assistant", "model", "system") for record in records)
    ):
        return "", ""
    fallback = ""
    for record in records:
        raw = record.get("model") or record.get("modelID")
        model = _stream_model(raw) if raw else fallback
        if not model:
            continue
        fallback = fallback or model
        for key in ("reasoning_effort", "reasoningEffort", "model_reasoning_effort"):
            level = record.get(key)
            if isinstance(level, str) and level.strip().lower() in _STREAM_EFFORTS:
                return model, level.strip().lower()
        reasoning = record.get("reasoning")
        level = reasoning.get("effort") if isinstance(reasoning, dict) else None
        if isinstance(level, str) and level.strip().lower() in _STREAM_EFFORTS:
            return model, level.strip().lower()
    return fallback, ""


def _update_confirmation(info: dict[str, Any], canon: str, obj: dict[str, Any]) -> None:
    model, effort = _confirmed_settings(canon, obj)
    if model:
        if model != info.get("confirmed_model") or effort:
            info["confirmed_effort"] = effort or None
        info["confirmed_model"] = model
        info["confirmation_status"] = "confirmed"


def _nonneg_int(val: Any) -> int | None:
    return val if (type(val) is int and val >= 0) else None


def _new_telemetry_state() -> dict[str, Any]:
    return {
        "step_peak": None,
        "cumulative_input_tokens": None,
        "turn_upper_bound": None,
        "terminal_fallback": None,
        "step_count": 0,
        "turn_count": 0,
        "compaction_detected": False,
        "sticky_error_code": "",
        "sticky_error_detail": "",
        "sticky_terminal_error": False,
        "sticky_denied_actions": [],
        "retry_gen": 0,
        "cleared_retry_gen": 0,
        "live_pending_retry": False,
        "live_pending_retry_obj": None,
        "live_pending_retry_detail": "",
    }


def _record_step_tokens(state: dict[str, Any], tokens: int | None) -> None:
    if type(tokens) is int and tokens >= 0:
        cur = state.get("step_peak")
        if cur is None or tokens > cur:
            state["step_peak"] = tokens


def _record_terminal_fallback_tokens(state: dict[str, Any], tokens: int | None) -> None:
    if type(tokens) is int and tokens >= 0:
        cur = state.get("terminal_fallback")
        if cur is None or tokens > cur:
            state["terminal_fallback"] = tokens


def _finalize_stream_telemetry(state: dict[str, Any]) -> tuple[int | None, bool]:
    step_peak = state.get("step_peak")
    # Codex 逐轮统计可能覆盖多次请求。实测的单步值（包括零）始终优先。
    if step_peak is None and state.get("turn_upper_bound") is not None:
        step_peak = state["turn_upper_bound"]
    fb = state.get("terminal_fallback")
    allow_fb = type(fb) is int and fb >= 0 and state.get("step_count", 0) <= 1
    if type(step_peak) is int and step_peak > 0:
        peak: int | None = step_peak
    elif step_peak == 0:
        peak = fb if (allow_fb and fb > 0) else 0
    else:
        peak = fb if allow_fb else None
    return peak, bool(state.get("compaction_detected", False))


def _observe_stream_telemetry(canon: str, obj: dict[str, Any], telemetry_state: dict[str, Any]) -> None:
    """按五端流协议以 O(1) 状态增量更新峰值输入水位与内部上下文压缩标记。"""
    if not isinstance(obj, dict):
        return
    raw_type = str(obj.get("type") or "").strip().lower()
    raw_event = str(obj.get("event") or "").strip().lower()
    kind = raw_type or raw_event
    sub = str(obj.get("subtype") or "").strip().lower()
    msg_obj = obj.get("message") if isinstance(obj.get("message"), dict) else None
    role = str(obj.get("role") or (msg_obj.get("role") if msg_obj is not None else "") or "").strip().lower()

    # 在过滤 role == "user" 之前先行检查 Claude 结构化压缩续接标志，避免 type="user" 短路漏判
    if canon == "claude":
        if (
            (raw_type == "system" and sub in _CLAUDE_COMPACT_SUBTYPES)
            or obj.get("isCompactSummary") is True
            or obj.get("is_compact_summary") is True
            or (
                msg_obj is not None
                and (msg_obj.get("isCompactSummary") is True or msg_obj.get("is_compact_summary") is True)
            )
        ):
            telemetry_state["compaction_detected"] = True

    content_blocks = msg_obj.get("content") if (msg_obj is not None and isinstance(msg_obj.get("content"), list)) else None
    has_nested_tool_result = bool(
        content_blocks is not None
        and any(
            isinstance(c, dict) and str(c.get("type") or "").strip().lower() in _NESTED_TOOL_OUTPUT_BLOCK_TYPES
            for c in content_blocks
        )
    )
    has_nested_tool_use = bool(
        content_blocks is not None
        and any(
            isinstance(c, dict) and str(c.get("type") or "").strip().lower() == "tool_use"
            for c in content_blocks
        )
    )
    if (
        raw_type in _TOOL_ONLY_EVENT_KINDS
        or raw_event in _TOOL_ONLY_EVENT_KINDS
        or role == "tool"
        or obj.get("tool_use_id") is not None
        or has_nested_tool_result
    ):
        telemetry_state["step_count"] = max(telemetry_state.get("step_count", 0), 2)
        return
    if (
        raw_type in _POLLUTED_EVENT_KINDS
        or raw_event in _POLLUTED_EVENT_KINDS
        or role in _POLLUTED_ROLES
    ):
        return
    for sub_key in ("item", "part", "result", "payload", "step_update", "step", "response"):
        sub_rec = obj.get(sub_key)
        if isinstance(sub_rec, dict):
            sub_role = str(sub_rec.get("role") or "").strip().lower()
            if sub_role in _POLLUTED_ROLES or sub_rec.get("tool_use_id") is not None:
                if sub_role == "tool" or sub_rec.get("tool_use_id") is not None:
                    telemetry_state["step_count"] = max(telemetry_state.get("step_count", 0), 2)
                return
    if has_nested_tool_use:
        telemetry_state["step_count"] = max(telemetry_state.get("step_count", 0), 2)

    if canon == "claude":
        if raw_type == "assistant":
            telemetry_state["step_count"] = telemetry_state.get("step_count", 0) + 1
            u = msg_obj.get("usage") if msg_obj is not None else None
            if not isinstance(u, dict) and isinstance(obj.get("usage"), dict):
                u = obj["usage"]
            if isinstance(u, dict):
                inp = _nonneg_int(u.get("input_tokens"))
                cread = _nonneg_int(u.get("cache_read_input_tokens"))
                ccreate = _nonneg_int(u.get("cache_creation_input_tokens"))
                if inp is not None or cread is not None or ccreate is not None:
                    _record_step_tokens(telemetry_state, (inp or 0) + (cread or 0) + (ccreate or 0))
        elif raw_type == "result":
            num_turns = obj.get("num_turns")
            if type(num_turns) is int and num_turns > 1:
                telemetry_state["step_count"] = max(telemetry_state.get("step_count", 0), num_turns)
            elif (num_turns is None or (type(num_turns) is int and num_turns == 1)) and isinstance(obj.get("usage"), dict):
                u = obj["usage"]
                inp = _nonneg_int(u.get("input_tokens"))
                cread = _nonneg_int(u.get("cache_read_input_tokens"))
                ccreate = _nonneg_int(u.get("cache_creation_input_tokens"))
                if inp is not None or cread is not None or ccreate is not None:
                    _record_terminal_fallback_tokens(telemetry_state, (inp or 0) + (cread or 0) + (ccreate or 0))

    elif canon == "codex":
        item_obj = obj.get("item") if isinstance(obj.get("item"), dict) else None
        pay_obj = obj.get("payload") if isinstance(obj.get("payload"), dict) else None
        item_type = str(item_obj.get("type") or "").strip().lower() if item_obj is not None else ""
        pay_type = str(pay_obj.get("type") or "").strip().lower() if pay_obj is not None else ""
        if (
            raw_type in _CODEX_TOP_COMPACT_TYPES
            or item_type in _CODEX_ITEM_COMPACT_TYPES
            or (raw_type == "event_msg" and pay_type in _CODEX_PAYLOAD_COMPACT_TYPES)
        ):
            telemetry_state["compaction_detected"] = True
        if item_type in _CODEX_TOOL_ITEM_TYPES or (raw_type == "event_msg" and pay_type in _CODEX_TOOL_PAYLOAD_TYPES):
            telemetry_state["step_count"] = max(telemetry_state.get("step_count", 0), 2)
        if raw_type == "turn.started":
            telemetry_state["turn_count"] = telemetry_state.get("turn_count", 0) + 1
            if telemetry_state["turn_count"] > 1:
                telemetry_state["step_count"] = max(telemetry_state.get("step_count", 0), 2)
        elif raw_type == "token_count" or (raw_type == "event_msg" and pay_type == "token_count"):
            tc_src = pay_obj if (raw_type == "event_msg" and pay_obj is not None) else obj
            info_obj = tc_src.get("info") if isinstance(tc_src.get("info"), dict) else tc_src
            last_u = info_obj.get("last_token_usage") if isinstance(info_obj, dict) else None
            if isinstance(last_u, dict):
                _record_step_tokens(telemetry_state, _nonneg_int(last_u.get("input_tokens")))
            elif "input_tokens" in info_obj:
                _record_step_tokens(telemetry_state, _nonneg_int(info_obj["input_tokens"]))
        elif raw_type == "response.completed":
            telemetry_state["step_count"] = telemetry_state.get("step_count", 0) + 1
            resp_obj = obj.get("response") if isinstance(obj.get("response"), dict) else None
            u = resp_obj.get("usage") if resp_obj is not None else None
            if isinstance(u, dict):
                _record_step_tokens(telemetry_state, _nonneg_int(u.get("input_tokens")))
        elif raw_type == "turn.completed":
            u = obj.get("usage")
            total = _nonneg_int(u.get("input_tokens")) if isinstance(u, dict) else None
            if total is not None:
                # 累计字段只保留最近一轮，缺少实测水位时以最大单轮值作上界。
                telemetry_state["cumulative_input_tokens"] = total
                telemetry_state["turn_upper_bound"] = max(telemetry_state.get("turn_upper_bound") or 0, total)

    elif canon == "agy":
        step_obj = (
            obj.get("step_update")
            if isinstance(obj.get("step_update"), dict)
            else (obj.get("step") if isinstance(obj.get("step"), dict) else None)
        )
        agy_ctrl_tokens = [raw_type, raw_event, sub]
        if step_obj is not None:
            for sk in ("type", "event", "subtype", "step_type", "stepType"):
                sv = step_obj.get(sk)
                if isinstance(sv, str) and sv.strip():
                    agy_ctrl_tokens.append(sv.strip().lower())
        for tok in agy_ctrl_tokens:
            if not tok:
                continue
            norm_tok = tok.removeprefix("cortex_step_type_")
            if norm_tok in _AGY_COMPACT_TOKENS:
                telemetry_state["compaction_detected"] = True
                break
        result = _agy_result(obj)
        is_agy_terminal = result is not None
        if result is not None:
            # 保留终止原因，即使原帧随后被有界缓冲区淘汰。
            for record in (result, obj):
                reason = str(record.get("finished_reason") or "").strip().lower()
                if reason == "print_timeout" or record.get("process_exit_code") == 3:
                    telemetry_state["agy_error"] = "timeout"
                elif reason in ("interrupted", "error"):
                    telemetry_state.setdefault("agy_error", "interrupted" if reason == "interrupted" else "peer_error")
        if not is_agy_terminal:
            for container in (step_obj, msg_obj, obj):
                if not isinstance(container, dict):
                    continue
                um = container.get("usageMetadata")
                if not isinstance(um, dict):
                    um = container.get("usage_metadata")
                if isinstance(um, dict):
                    ptc = _nonneg_int(um.get("promptTokenCount"))
                    if ptc is None:
                        ptc = _nonneg_int(um.get("prompt_token_count"))
                    if ptc is not None:
                        _record_step_tokens(telemetry_state, ptc)
                        break
                u_cand = container.get("usage") if isinstance(container.get("usage"), dict) else container
                ptc_inline = _nonneg_int(u_cand.get("promptTokenCount"))
                if ptc_inline is None:
                    ptc_inline = _nonneg_int(u_cand.get("prompt_token_count"))
                if ptc_inline is not None:
                    _record_step_tokens(telemetry_state, ptc_inline)
                    break
                inp = _nonneg_int(u_cand.get("input_tokens"))
                if inp is None:
                    inp = _nonneg_int(u_cand.get("inputTokens"))
                cread = None
                for rk in ("cache_read_tokens", "cacheReadTokens", "cache_read_input_tokens", "cacheReadInputTokens"):
                    cread = _nonneg_int(u_cand.get(rk))
                    if cread is not None:
                        break
                cwrite = None
                for wk in ("cache_creation_tokens", "cacheCreationTokens", "cache_creation_input_tokens", "cacheCreationInputTokens"):
                    cwrite = _nonneg_int(u_cand.get(wk))
                    if cwrite is not None:
                        break
                if inp is not None or cread is not None or cwrite is not None:
                    _record_step_tokens(telemetry_state, (inp or 0) + (cread or 0) + (cwrite or 0))
                    break

    elif canon == "dsh":
        method_tok = str(obj.get("method") or "").strip().lower()
        if (
            kind in _DSH_COMPACT_TYPES
            or method_tok in _DSH_COMPACT_TYPES
            or (raw_type == "system" and sub in _DSH_COMPACT_TYPES)
        ):
            telemetry_state["compaction_detected"] = True
        u = (
            obj.get("usage")
            if isinstance(obj.get("usage"), dict)
            else (msg_obj.get("usage") if (msg_obj is not None and isinstance(msg_obj.get("usage"), dict)) else None)
        )
        dsh_toks: int | None = None
        if isinstance(u, dict):
            pt = _nonneg_int(u.get("prompt_tokens"))
            if pt is not None:
                dsh_toks = pt
            else:
                hit = _nonneg_int(u.get("prompt_cache_hit_tokens"))
                miss = _nonneg_int(u.get("prompt_cache_miss_tokens"))
                if hit is not None or miss is not None:
                    dsh_toks = (hit or 0) + (miss or 0)
        if kind == "final":
            _record_terminal_fallback_tokens(telemetry_state, dsh_toks)
        else:
            if kind in ("assistant", "step", "step_finish", "message", "turn", "model") or dsh_toks is not None:
                telemetry_state["step_count"] = telemetry_state.get("step_count", 0) + 1
            _record_step_tokens(telemetry_state, dsh_toks)

    elif canon == "opencode":
        part_obj = obj.get("part") if isinstance(obj.get("part"), dict) else None
        part_type = str(part_obj.get("type") or "").strip().lower() if part_obj is not None else ""
        if raw_type in _OPENCODE_TOP_COMPACT_TYPES or (
            raw_type not in ("text", "reasoning", "tool", "tool_use", "tool_result")
            and part_type == "compaction"
        ):
            telemetry_state["compaction_detected"] = True
        if raw_type == "step_finish":
            tok = (
                part_obj.get("tokens")
                if (part_obj is not None and isinstance(part_obj.get("tokens"), dict))
                else (obj.get("tokens") if isinstance(obj.get("tokens"), dict) else None)
            )
            if isinstance(tok, dict):
                inp = _nonneg_int(tok.get("input"))
                cache = tok.get("cache") if isinstance(tok.get("cache"), dict) else {}
                cread = _nonneg_int(cache.get("read"))
                cwrite = _nonneg_int(cache.get("write"))
                if inp is not None or cread is not None or cwrite is not None:
                    out_t = _nonneg_int(tok.get("output")) or 0
                    reas_t = _nonneg_int(tok.get("reasoning")) or 0
                    cache_sum = (cread or 0) + (cwrite or 0)
                    raw_in = (inp or 0) + cache_sum
                    total = _nonneg_int(tok.get("total"))
                    if total is not None and (
                        raw_in > total - out_t or (cache_sum > 0 and total == (inp or 0) + out_t + reas_t)
                    ):
                        raw_in = max(inp or 0, total - out_t - reas_t)
                    _record_step_tokens(telemetry_state, raw_in)


def _observe_sticky_errors(canon: str, obj: dict[str, Any], telemetry_state: dict[str, Any]) -> None:
    """在有界缓冲区可能淘汰早期行之前，以 O(1) 状态粘性记录已出现的被拒动作、停机错误码、重试解除代次与终态错误帧。"""
    if _is_tool_or_user_event_obj(obj):
        return
    if canon == "agy":
        da_hits = _collect_denied_actions(obj)
        if da_hits:
            sticky_da = telemetry_state.setdefault("sticky_denied_actions", [])
            if len(sticky_da) < 64:
                for hit in da_hits:
                    if hit not in sticky_da and len(sticky_da) < 64:
                        sticky_da.append(hit)
    if _is_non_terminal_retry_event(obj):
        telemetry_state["retry_gen"] = telemetry_state.get("retry_gen", 0) + 1
        telemetry_state["live_pending_retry"] = True
        telemetry_state["live_pending_retry_obj"] = obj
        telemetry_state["live_pending_retry_detail"] = _extract_error_detail_from_obj(obj, allow_retry=True)
        return
    if _event_clears_pending_retry(obj, canon):
        telemetry_state["cleared_retry_gen"] = telemetry_state.get("retry_gen", 0)
        telemetry_state["live_pending_retry"] = False
        telemetry_state["live_pending_retry_obj"] = None
        telemetry_state["live_pending_retry_detail"] = ""
    stop_code = _classify_error_object_stop_code(obj, treat_retry_as_terminal=False)
    if stop_code and not telemetry_state.get("sticky_error_code"):
        telemetry_state["sticky_error_code"] = stop_code
        telemetry_state["sticky_error_detail"] = _extract_error_detail_from_obj(obj) or _fallback_stop_error_detail(
            obj, stop_code
        )
    kind = str(obj.get("type") or "").strip().lower()
    ev = str(obj.get("event") or "").strip().lower()
    sub = str(obj.get("subtype") or "").strip().lower()
    if canon == "codex" and _is_benign_codex_warning_obj(obj):
        return
    if canon == "codex" and kind == "item.completed" and isinstance(obj.get("item"), dict):
        item = obj["item"]
        if item.get("type") == "error":
            if not _codex_warning(item):
                telemetry_state["sticky_terminal_error"] = True
                if not telemetry_state.get("sticky_error_code"):
                    telemetry_state["sticky_error_code"] = "peer_error"
                if not telemetry_state.get("sticky_error_detail"):
                    telemetry_state["sticky_error_detail"] = _extract_error_detail_from_obj(obj)
            return
    if (
        kind in ("turn.failed", "response.failed", "response.incomplete", "fatal", "stream_error", "api_error", "error")
        or ev in ("error", "failed")
        or (obj.get("is_error") is True and kind != "result")
        or (canon == "claude" and kind == "result" and (obj.get("is_error") is True or sub.startswith("error")))
        or (canon == "codex" and kind == "event_msg" and isinstance(obj.get("payload"), dict) and str(obj["payload"].get("type") or "").strip().lower() in ("error", "turn_aborted", "stream_error", "failed"))
        or _has_failed_status_record(obj, canon)
    ):
        telemetry_state["sticky_terminal_error"] = True
        if canon == "codex" and not telemetry_state.get("sticky_error_code"):
            telemetry_state["sticky_error_code"] = "peer_error"
        if not telemetry_state.get("sticky_error_detail"):
            telemetry_state["sticky_error_detail"] = _extract_error_detail_from_obj(obj)
    elif canon == "agy":
        agy_res = _agy_result(obj)
        if agy_res is not None:
            st = str(agy_res.get("status") or "").strip().upper()
            if (st and st not in _AGY_TERMINAL_OK_STATUSES) or agy_res.get("error") or (type(agy_res.get("exit_code")) is int and agy_res["exit_code"] != 0):
                telemetry_state["sticky_terminal_error"] = True
                if not telemetry_state.get("sticky_error_detail"):
                    telemetry_state["sticky_error_detail"] = _extract_error_detail_from_obj(obj)


def _observe_client_settings(
    canon: str,
    line: str,
    info: dict[str, Any],
    telemetry_state: dict[str, Any] | None = None,
) -> None:
    """在有界缓冲区淘汰早期事件前记录已确认的型号与流式水位压缩遥测。"""
    try:
        obj = json.loads(line)
    except (ValueError, RecursionError):
        return
    if isinstance(obj, dict):
        if telemetry_state is not None:
            _observe_stream_telemetry(canon, obj, telemetry_state)
            _observe_sticky_errors(canon, obj, telemetry_state)
        _update_confirmation(info, canon, obj)


def _fallback_stop_error_detail(obj: dict[str, Any], stop_code: str) -> str:
    """当结构化错误容器剥离工具输出块后无剩余文本字段时，回退至净化后的兼容 HTTP 状态标签或已确认停机错误码。"""
    clean_obj = _strip_excluded_diag_content(obj)
    if isinstance(clean_obj, dict):
        http_code = _extract_http_status_code(clean_obj)
        if http_code is not None and (
            (stop_code == "insufficient_balance" and http_code == 402)
            or (stop_code == "quota_exhausted" and http_code in (429, 403))
            or (stop_code == "missing_credential" and http_code in (401, 403))
            or not stop_code
        ):
            return f"HTTP {http_code}"
    return stop_code


def _extract_error_detail_from_obj(obj: dict[str, Any], *, allow_retry: bool = False) -> str:
    """从错误 JSON 对象提取可读错误原因并执行隐私脱敏，默认忽略非终态事件与良性配置提示。"""
    kind = str(obj.get("type") or "").strip().lower()
    ev = str(obj.get("event") or "").strip().lower()
    sub = str(obj.get("subtype") or "").strip().lower()
    if (
        _is_tool_or_user_event_obj(obj)
        or kind in ("item.started", "item.updated", "reasoning", "step_start", "background_wait")
        or (not allow_retry and _is_non_terminal_retry_event(obj))
    ):
        return ""
    item_raw = obj.get("item") if (kind == "item.completed" and isinstance(obj.get("item"), dict)) else None
    item_diag: dict[str, Any] | None = None
    item_type = ""
    if item_raw is not None:
        item_type = str(item_raw.get("type") or "").strip().lower()
        if item_type == "error":
            if _is_benign_codex_warning_obj(obj):
                return ""
        elif not (_failed_client_record(item_raw) or _failed_client_record(obj)):
            return ""
        clean_item_val = _strip_excluded_diag_content(item_raw)
        clean_item = clean_item_val if isinstance(clean_item_val, dict) else {}
        drop_ik = ("type", "text", "message") if item_type != "error" else (("type", "message") if _codex_warning(item_raw) else ("type",))
        item_diag = {k: v for k, v in clean_item.items() if k not in drop_ik}

    pay_raw = obj.get("payload") if (kind == "event_msg" and isinstance(obj.get("payload"), dict)) else None
    pay_diag: dict[str, Any] | None = None
    ptype = ""
    is_pay_err_kind = False
    if pay_raw is not None:
        ptype = str(pay_raw.get("type") or "").strip().lower()
        is_pay_err_kind = ptype in ("error", "turn_aborted", "stream_error", "failed")
        if not is_pay_err_kind and not (_failed_client_record(pay_raw) or _failed_client_record(obj)):
            return ""
        clean_pay_val = _strip_excluded_diag_content(pay_raw)
        clean_pay = clean_pay_val if isinstance(clean_pay_val, dict) else {}
        drop_pk = ("type",) if is_pay_err_kind else ("type", "message", "text")
        pay_diag = {k: v for k, v in clean_pay.items() if k not in drop_pk}

    resp_obj = obj.get("response") if isinstance(obj.get("response"), dict) else None
    resp_failed = bool(
        resp_obj is not None
        and (
            kind in ("response.failed", "response.incomplete")
            or str(resp_obj.get("status") or "").strip().lower() in ("failed", "incomplete")
        )
    )
    part_obj = obj.get("part") if isinstance(obj.get("part"), dict) else None
    res_nest = obj.get("result") if (ev == "result" or kind in ("result", "session.result")) and isinstance(obj.get("result"), dict) else None
    res_nest_err = bool(
        res_nest is not None
        and (res_nest.get("error") or str(res_nest.get("status") or "").strip().upper() in _AGY_TERMINAL_ERR_STATUSES)
    )
    allow_part_err = bool(allow_retry or kind in ("error", "retry") or ev in ("error", "retry"))
    err_cands: list[tuple[dict[str, Any] | None, Any]] = []
    for raw_src, cand_ev in (
        (obj, obj.get("error")),
        (item_diag, item_diag.get("error") if item_diag is not None else None),
        (pay_diag, pay_diag.get("error") if pay_diag is not None else None),
        (resp_obj, resp_obj.get("error") if (resp_failed and resp_obj is not None) else None),
        (res_nest, res_nest.get("error") if (res_nest_err and res_nest is not None) else None),
        (part_obj, part_obj.get("error") if (allow_part_err and part_obj is not None) else None),
    ):
        if cand_ev is None:
            continue
        cleaned_ev = _strip_excluded_diag_content(cand_ev) if isinstance(cand_ev, (dict, list, tuple)) else cand_ev
        if cleaned_ev:
            err_cands.append((raw_src, cleaned_ev))
    if not err_cands and allow_part_err and part_obj is not None:
        clean_part = _strip_excluded_diag_content(part_obj)
        if isinstance(clean_part, dict) and isinstance(clean_part.get("message"), str) and clean_part["message"].strip():
            err_cands.append((part_obj, clean_part["message"]))
    if err_cands:
        clean_obj_val = _strip_excluded_diag_content(obj)
        clean_obj = clean_obj_val if isinstance(clean_obj_val, dict) else {}
        src_clean_map: dict[int, dict[str, Any]] = {id(obj): clean_obj} if clean_obj else {}
        extra_list: list[dict[str, Any]] = []
        for raw_ec in (
            item_diag,
            pay_diag,
            resp_obj if resp_failed else None,
            res_nest if res_nest_err else None,
            part_obj if allow_part_err else None,
        ):
            if raw_ec is not None and isinstance(sc := _strip_excluded_diag_content(raw_ec), dict) and sc:
                extra_list.append(sc)
                src_clean_map[id(raw_ec)] = sc
        extra_c = tuple(extra_list)

        allowed_cls_http: dict[str, frozenset[int]] = {
            "insufficient_balance": frozenset({402}),
            "missing_credential": frozenset({401, 403}),
            "quota_exhausted": frozenset({429, 403}),
        }
        forced_conflict_ids: set[int] = set()

        def _build_conflict_ctx(
            lead_err: dict[str, Any] | None,
            all_cands_seq: Sequence[dict[str, Any]],
            ext_seq: Sequence[dict[str, Any]],
        ) -> tuple[int | None, str, list[dict[str, Any]], int | None, Any]:
            a_http = _extract_http_status_code(clean_obj, lead_err, extra_container=ext_seq)
            w_cls = _classify_structured_error_type(clean_obj, lead_err, extra_container=ext_seq)
            if w_cls == "insufficient_balance" or a_http == 402:
                e_cls = "insufficient_balance"
            elif w_cls == "missing_credential":
                e_cls = "missing_credential"
            elif w_cls == "quota_exhausted" or a_http == 429:
                e_cls = "quota_exhausted"
            else:
                e_cls = ""
            w_cands = (
                [c for c in all_cands_seq if _container_effective_class(c) == e_cls]
                if e_cls
                else [c for c in all_cands_seq if a_http is not None and _container_explicit_http_error_code(c) == a_http]
            )
            w_codes = [code for c in w_cands if (code := _container_http_code(c)) is not None]
            w_http = (
                402
                if 402 in w_codes
                else (429 if 429 in w_codes else (w_codes[0] if w_codes else (a_http if not e_cls else None)))
            )

            def _pred(c: dict[str, Any]) -> bool:
                if id(c) in forced_conflict_ids:
                    return True
                c_eff = _container_effective_class(c)
                if e_cls and c_eff and c_eff != e_cls:
                    return True
                is_win_cand = any(c is w for w in w_cands)
                c_http = _container_explicit_http_error_code(c)
                if w_http is not None and c_http is not None and c_http != w_http:
                    return True
                if not is_win_cand and e_cls:
                    if w_http is None and c_http is not None and c_http not in allowed_cls_http.get(e_cls, frozenset()):
                        return True
                    if _container_has_non_stop_error_type(c):
                        return True
                return False

            return a_http, e_cls, w_cands, w_http, _pred

        def _make_str_err_node(s: str) -> dict[str, Any]:
            s_norm = _normalize_quotes(s)
            s_cls = ("insufficient_balance" if _EXPLICIT_BALANCE_RE.search(s_norm) else "") or _match_stop_error_text(s_norm)
            m_h = _HTTP_TEXT_CODE_RE.search(s_norm)
            s_http = int(m_h.group(1), 10) if m_h else None
            node: dict[str, Any] = {"message": s}
            if s_cls:
                node["code"] = s_cls
            if s_http is not None:
                node["statusCode"] = s_http
            return node

        err_val: Any = err_cands[0][1]
        if isinstance(err_val, str):
            cand_str_nodes: dict[int, dict[str, Any]] = {
                idx: _make_str_err_node(cev)
                for idx, (_rsrc, cev) in enumerate(err_cands)
                if isinstance(cev, str)
            }
            eval_extra = (
                *extra_c,
                *(cev for _rsrc, cev in err_cands if isinstance(cev, dict)),
                *cand_str_nodes.values(),
            )
            _, _, s_win_cands, _, _str_cand_conflicts = _build_conflict_ctx(
                None, (*eval_extra, clean_obj), eval_extra
            )
            chosen: Any = None
            for idx, (rsrc, cev) in enumerate(err_cands):
                if isinstance(cev, str):
                    snode = cand_str_nodes[idx]
                    src_c = src_clean_map.get(id(rsrc)) if rsrc is not None else None
                    is_s_win = any(snode is w for w in s_win_cands)
                    if not (_str_cand_conflicts(snode) or (not is_s_win and src_c is not None and _str_cand_conflicts(src_c))):
                        return _redact_diagnostic_text(cev)
                    forced_conflict_ids.add(id(snode))
                elif isinstance(cev, dict):
                    chosen = cev
                    break
            err_val = chosen if chosen is not None else cand_str_nodes[0]

        if isinstance(err_val, dict):
            err_roots: list[dict[str, Any]] = [err_val]
            for ec in extra_c:
                ec_err = ec.get("error")
                if isinstance(ec_err, dict) and ec_err and not any(ec_err is r for r in err_roots):
                    err_roots.append(ec_err)
            raw_cands: list[dict[str, Any]] = []
            err_data_nodes: list[dict[str, Any]] = []
            err_data_pairs: list[tuple[dict[str, Any], dict[str, Any]]] = []
            for er in err_roots:
                e_data = er.get("data") if isinstance(er.get("data"), dict) else {}
                d_err = e_data.get("error") if isinstance(e_data.get("error"), dict) else {}
                dir_err = er.get("error") if isinstance(er.get("error"), dict) else {}
                if e_data:
                    err_data_nodes.append(e_data)
                    if d_err:
                        err_data_pairs.append((e_data, d_err))
                for cand_d in (er, e_data, d_err, dir_err):
                    if cand_d and not any(cand_d is x for x in raw_cands):
                        raw_cands.append(cand_d)

            all_http, eff_cls, win_cands, win_http, _is_conflicting = _build_conflict_ctx(
                err_val, (*raw_cands, *extra_c, clean_obj), extra_c
            )

            def _strip_conflicts(val: Any, *, _depth: int = 0) -> Any:
                if _depth > 64:
                    return _OMIT_DIAG_NODE
                if isinstance(val, dict):
                    if _is_excluded_diag_tool_block(val) or _is_conflicting(val):
                        return _OMIT_DIAG_NODE
                    out_d: dict[str, Any] = {}
                    for k, v in val.items():
                        if k in _RESP_EXCLUDED_CONTENT_KEYS:
                            continue
                        sub_v = _strip_conflicts(v, _depth=_depth + 1)
                        if sub_v is _OMIT_DIAG_NODE:
                            continue
                        if isinstance(v, (dict, list, tuple)) and not sub_v:
                            continue
                        out_d[k] = sub_v
                    return out_d
                if isinstance(val, (list, tuple)):
                    out_l: list[Any] = []
                    for it in val:
                        sub_it = _strip_conflicts(it, _depth=_depth + 1)
                        if sub_it is _OMIT_DIAG_NODE:
                            continue
                        if isinstance(it, (dict, list, tuple)) and not sub_it:
                            continue
                        out_l.append(sub_it)
                    return out_l
                return val

            def _is_tainted_err_data(c: dict[str, Any]) -> bool:
                for e_data, d_err in err_data_pairs:
                    if c is e_data and _is_conflicting(d_err):
                        if not (eff_cls and _container_effective_class(e_data) == eff_cls) and not (
                            not eff_cls and win_http is not None and _container_explicit_http_error_code(e_data) == win_http
                        ):
                            return True
                return False

            compat_cands = [
                c
                for c in raw_cands
                if not (
                    _is_tainted_err_data(c)
                    or _is_conflicting(c)
                    or (not any(c is w for w in win_cands) and not _strip_conflicts(c))
                )
            ]
            compat_codes = [
                code
                for c in (*compat_cands, *(ec for ec in extra_c if not _is_conflicting(ec)), *(() if _is_conflicting(clean_obj) else (clean_obj,)))
                if (code := _container_http_code(c)) is not None
            ]
            http_code = (
                402 if 402 in compat_codes else (429 if 429 in compat_codes else (compat_codes[0] if compat_codes else None))
            )
            ordered_cands = sorted(
                compat_cands,
                key=lambda c: (
                    0 if (eff_cls and _container_effective_class(c) == eff_cls) else 1,
                    0 if (eff_cls and _container_structured_class(c) == eff_cls) else 1,
                    0 if (http_code is not None and _container_http_code(c) == http_code) else 1,
                ),
            )
            etype = next(
                (
                    s
                    for c in ordered_cands
                    if not any(c is ed for ed in err_data_nodes)
                    for k in ("type", "code", "name")
                    if (v := c.get(k)) and (s := str(v).strip())
                ),
                "",
            )
            st_tag = f"HTTP {http_code}" if http_code is not None else ""
            emsg = next(
                (
                    s
                    for c in ordered_cands
                    for k in _ERROR_DETAIL_MSG_KEYS
                    if isinstance(v := c.get(k), str) and (s := v.strip())
                ),
                "",
            )
            if not emsg:
                for sub_d in (item_diag, pay_diag):
                    if sub_d is not None and not _is_conflicting(sub_d):
                        sub_m = sub_d.get("message")
                        if isinstance(sub_m, str) and sub_m.strip():
                            emsg = sub_m.strip()
                            break
            head = f"{etype} ({st_tag})" if (etype and st_tag) else (etype or st_tag)
            cleaned_fb = next(
                (sf for er in err_roots if isinstance((sf := _strip_conflicts(er)), dict) and sf),
                None,
            )
            dumped_fb = json.dumps(cleaned_fb, ensure_ascii=False) if cleaned_fb else ""
            fallback_diag = dumped_fb or eff_cls or st_tag
            combined = f"{head}: {emsg}" if (head and emsg) else (emsg or head or fallback_diag)
            return _redact_diagnostic_text(combined)
    clean_top_val = _strip_excluded_diag_content(obj)
    clean_top = clean_top_val if isinstance(clean_top_val, dict) else {}
    if item_diag is not None:
        ev_http = _extract_http_status_code(clean_top, None, extra_container=item_diag)
        if item_type == "error":
            msg = str(item_diag.get("message") or "").strip()
            if msg and not (ev_http in (402, 429) and _container_explicit_http_error_code(item_diag) not in (None, ev_http)):
                return _redact_diagnostic_text(msg)
        if ev_http in (402, 429):
            return f"HTTP {ev_http}"
        raw_ie = item_diag.get("error") or clean_top.get("error") or item_diag.get("reason") or clean_top.get("reason")
        if not raw_ie and ev_http is not None:
            return f"HTTP {ev_http}"
        raw_ie = raw_ie or item_diag.get("status") or clean_top.get("status")
        return _redact_diagnostic_text(_dump_diag_dict_excluding_content(raw_ie)) if raw_ie else ""
    if pay_diag is not None:
        ev_http = _extract_http_status_code(clean_top, None, extra_container=pay_diag)
        if is_pay_err_kind:
            msg_e = pay_diag.get("message") or pay_diag.get("reason")
            if isinstance(msg_e, str) and msg_e.strip() and not (
                ev_http in (402, 429) and _container_explicit_http_error_code(pay_diag) not in (None, ev_http)
            ):
                return _redact_diagnostic_text(msg_e)
            if ev_http in (402, 429):
                return f"HTTP {ev_http}"
            raw_e = pay_diag.get("error") or msg_e or ptype
            if raw_e:
                return _redact_diagnostic_text(_dump_diag_dict_excluding_content(raw_e))
        else:
            if ev_http in (402, 429):
                return f"HTTP {ev_http}"
            raw_e = pay_diag.get("error") or clean_top.get("error") or pay_diag.get("reason") or clean_top.get("reason")
            if not raw_e and ev_http is not None:
                return f"HTTP {ev_http}"
            raw_e = raw_e or pay_diag.get("status") or clean_top.get("status")
            if raw_e:
                return _redact_diagnostic_text(_dump_diag_dict_excluding_content(raw_e))
        return ""
    if resp_failed and resp_obj is not None:
        clean_resp_val = _strip_excluded_diag_content(resp_obj)
        clean_resp = clean_resp_val if isinstance(clean_resp_val, dict) else {}
        resp_http = _extract_http_status_code(clean_top, None, extra_container=clean_resp)
        st_tag = f"HTTP {resp_http}" if resp_http is not None else ""
        for key in ("message", "detail", "reason", "code"):
            val = clean_resp.get(key)
            if isinstance(val, str) and val.strip():
                msg_s = val.strip()
                return _redact_diagnostic_text(f"{st_tag}: {msg_s}" if st_tag else msg_s)
        for sub_k in ("status_details", "incomplete_details"):
            sub_d = clean_resp.get(sub_k)
            if isinstance(sub_d, dict):
                for key in ("message", "detail", "reason", "type"):
                    val = sub_d.get(key)
                    if isinstance(val, str) and val.strip():
                        msg_s = val.strip()
                        return _redact_diagnostic_text(f"{st_tag}: {msg_s}" if st_tag else msg_s)
        if st_tag:
            return st_tag
    if kind in ("error", "fatal", "turn.failed", "stream_error", "api_error") or ev in ("error", "failed") or obj.get("is_error") is True or (
        kind == "result" and (obj.get("is_error") is True or sub.startswith("error"))
    ):
        for key in ("message", "result", "detail", "reason", "text", "code", "error_code"):
            val = clean_top.get(key)
            if isinstance(val, str) and val.strip():
                return _redact_diagnostic_text(val)
        top_http = _extract_http_status_code(clean_top)
        if top_http is not None:
            return f"HTTP {top_http}"
    if ev == "result" and isinstance(obj.get("result"), dict):
        clean_res_val = _strip_excluded_diag_content(obj["result"])
        res_obj = clean_res_val if isinstance(clean_res_val, dict) else {}
        if str(res_obj.get("status") or "").strip().upper() in _AGY_TERMINAL_ERR_STATUSES:
            raw_e = res_obj.get("error") or res_obj.get("message") or res_obj.get("response") or res_obj.get("status")
            if raw_e:
                return _redact_diagnostic_text(_dump_diag_dict_excluding_content(raw_e))
    if not ev and not kind and isinstance(clean_top.get("status"), str) and clean_top["status"].strip().upper() in _AGY_TERMINAL_ERR_STATUSES:
        raw_e = clean_top.get("error") or clean_top.get("message") or clean_top.get("response") or clean_top.get("status")
        if raw_e:
            return _redact_diagnostic_text(_dump_diag_dict_excluding_content(raw_e))
    return ""


def _collect_denied_actions(obj: dict[str, Any]) -> list[dict[str, str]]:
    """提取事件帧中非空的 denied_actions 列表并脱敏拒绝原因（自动排除工具与用户事件帧）。"""
    if _is_tool_or_user_event_obj(obj):
        return []
    found: list[dict[str, str]] = []
    containers: list[dict[str, Any]] = [obj]
    for sub_k in ("result", "step_update", "stepUpdate", "step"):
        sub_obj = obj.get(sub_k)
        if isinstance(sub_obj, dict) and not _is_tool_or_user_event_obj(sub_obj):
            containers.append(sub_obj)
    for container in containers:
        for key in ("denied_actions", "deniedActions"):
            raw_da = container.get(key)
            if not isinstance(raw_da, list):
                continue
            for item in raw_da:
                if isinstance(item, str):
                    item = {"tool": item}
                if not isinstance(item, dict):
                    continue
                tool = item.get("tool") or item.get("action") or item.get("name") or ""
                tname = _redact_diagnostic_text(str(tool), max_chars=200)
                reason = _redact_diagnostic_text(str(item.get("reason") or item.get("message") or ""), max_chars=200)
                if tname or reason:
                    found.append({"tool": tname or "unknown", "reason": reason})
    return found


def _extract_stream_info(
    canon: str,
    raw_lines: list[str] | deque[str],
    *,
    stderr_lines: list[str] | deque[str] | None = None,
    telemetry_state: dict[str, Any] | None = None,
    process_exit_code: int | None = None,
) -> dict[str, Any]:
    """解析五端 stream-json 日志，提取最终可见答复、确认型号、峰值输入词元数、压缩标记、被拒动作、终态错误码与脱敏错误详情。"""
    confirmation = {"confirmed_model": None, "confirmed_effort": None, "confirmation_status": "unconfirmed_by_stream"}
    answers: list[str] = []
    oc_msg_order: list[str] = []
    oc_msg_chunks: dict[str, list[str]] = {}
    denied_actions: list[dict[str, str]] = []
    error_code = ""
    error_detail = ""
    terminal_error = False
    pending_retry = False
    pending_retry_detail = ""
    pending_retry_obj: dict[str, Any] | None = None
    local_telemetry = _new_telemetry_state() if telemetry_state is None else None

    tagged: list[tuple[bool, str]] = [(False, ln) for ln in raw_lines]
    if stderr_lines:
        tagged.extend((True, ln) for ln in stderr_lines)

    for is_stderr, line in tagged:
        s = line.strip()
        if not s:
            continue
        hit_code = _detect_stop_error(s, from_stderr=is_stderr)
        first_stop_hit = bool(hit_code and not error_code)
        if first_stop_hit:
            error_code = hit_code
        if is_stderr:
            if first_stop_hit:
                error_detail = _redact_diagnostic_text(s)
            elif hit_code and not error_detail:
                error_detail = _redact_diagnostic_text(s)
            continue
        try:
            obj = json.loads(s)
        except (ValueError, RecursionError):
            continue
        if not isinstance(obj, dict):
            continue
        if local_telemetry is not None:
            _observe_stream_telemetry(canon, obj, local_telemetry)
            _observe_sticky_errors(canon, obj, local_telemetry)
        if first_stop_hit:
            error_detail = _extract_error_detail_from_obj(obj) or _fallback_stop_error_detail(obj, hit_code)
        elif hit_code and not error_detail:
            error_detail = _extract_error_detail_from_obj(obj) or _fallback_stop_error_detail(obj, hit_code)

        # 提取最终文本
        ev = obj.get("event")
        kind = obj.get("type")
        if _is_tool_or_user_event_obj(obj):
            continue
        if canon == "agy":
            da_hits = _collect_denied_actions(obj)
            if da_hits:
                denied_actions.extend(da_hits)
        if canon == "codex" and _is_benign_codex_warning_obj(obj):
            continue
        if _is_non_terminal_retry_event(obj):
            pending_retry = True
            pending_retry_obj = obj
            pending_retry_detail = _extract_error_detail_from_obj(obj, allow_retry=True)
            continue
        if (
            kind in ("turn.failed", "response.failed", "response.incomplete", "fatal", "stream_error", "api_error", "error")
            or ev in ("error", "failed")
            or (obj.get("is_error") is True and kind != "result")
            or _has_failed_status_record(obj, canon)
        ):
            terminal_error = True
            if canon == "codex":
                # 先前的独立终止错误不能被之后的限额重连覆盖。
                error_code = error_code or "peer_error"
            if not error_detail:
                error_detail = _extract_error_detail_from_obj(obj)
            continue
        _update_confirmation(confirmation, canon, obj)
        if canon == "agy":
            agy_res = _agy_result(obj)
            if agy_res is not None:
                status = str(agy_res.get("status") or "").strip().upper()
                if status and status not in _AGY_TERMINAL_OK_STATUSES:
                    terminal_error = True
                    continue
                if agy_res.get("error"):
                    terminal_error = True
                    continue
                if type(agy_res.get("exit_code")) is int and agy_res["exit_code"] != 0:
                    terminal_error = True
                    continue
                if _is_excluded_answer_role(obj, agy_res):
                    continue
                pending_retry = False
                pending_retry_obj = None
                pending_retry_detail = ""
                resp = agy_res.get("response") if isinstance(agy_res.get("response"), str) else agy_res.get("output")
                if not isinstance(resp, str):
                    resp = agy_res.get("result")
                if isinstance(resp, str) and resp.strip():
                    answers.append(resp.strip())
        elif canon == "codex":
            if kind == "turn.completed":
                if _event_clears_pending_retry(obj, canon):
                    pending_retry = False
                    pending_retry_obj = None
                    pending_retry_detail = ""
            elif kind == "item.completed" and isinstance(obj.get("item"), dict):
                item = obj["item"]
                itype = item.get("type")
                if itype == "error":
                    if not _is_benign_codex_error(str(item.get("message") or "")):
                        terminal_error = True
                        error_code = error_code or "peer_error"
                        error_detail = error_detail or _extract_error_detail_from_obj(obj)
                    continue
                if itype == "agent_message":
                    if item.get("phase") == "commentary" or _is_excluded_answer_role(obj, item):
                        continue
                    txt = item.get("text")
                    if isinstance(txt, str) and txt.strip():
                        pending_retry = False
                        pending_retry_obj = None
                        pending_retry_detail = ""
                        answers.append(txt.strip())
            elif kind == "event_msg" and isinstance(obj.get("payload"), dict):
                payload = obj["payload"]
                ptype = str(payload.get("type") or "").strip().lower()
                if ptype in ("error", "turn_aborted", "stream_error", "failed"):
                    terminal_error = True
                    error_code = error_code or "peer_error"
                    continue
                if ptype == "agent_message":
                    if payload.get("phase") == "commentary" or _is_excluded_answer_role(obj, payload):
                        continue
                    txt = payload.get("message")
                    if isinstance(txt, str) and txt.strip():
                        pending_retry = False
                        pending_retry_obj = None
                        pending_retry_detail = ""
                        answers.append(txt.strip())
        elif canon == "claude":
            if kind == "result":
                if obj.get("is_error") is True or str(obj.get("subtype") or "").startswith("error"):
                    terminal_error = True
                elif not _is_excluded_answer_role(obj):
                    pending_retry = False
                    pending_retry_obj = None
                    pending_retry_detail = ""
                    if isinstance(obj.get("result"), str) and obj["result"].strip():
                        answers.append(obj["result"].strip())
        elif canon == "dsh" and kind == "final":
            if not _is_excluded_answer_role(obj):
                txt = obj.get("text")
                if isinstance(txt, str) and txt.strip():
                    pending_retry = False
                    pending_retry_obj = None
                    pending_retry_detail = ""
                    answers.append(txt.strip())
        elif canon == "opencode":
            part_obj = obj.get("part") if isinstance(obj.get("part"), dict) else {}
            if kind == "text":
                if any(str(src.get("role") or "assistant").strip().lower() != "assistant" for src in (obj, part_obj)):
                    continue
                txt = part_obj.get("text") if isinstance(part_obj.get("text"), str) else (obj.get("text") if isinstance(obj.get("text"), str) else "")
                if txt:
                    if txt.strip():
                        pending_retry = False
                        pending_retry_obj = None
                        pending_retry_detail = ""
                    mid = str(part_obj.get("messageID") or obj.get("messageID") or "")
                    if mid not in oc_msg_chunks:
                        oc_msg_order.append(mid)
                        oc_msg_chunks[mid] = []
                    oc_msg_chunks[mid].append(txt)
            elif kind == "step_finish":
                if _event_clears_pending_retry(obj, canon):
                    pending_retry = False
                    pending_retry_obj = None
                    pending_retry_detail = ""

    eff_telemetry = telemetry_state if telemetry_state is not None else local_telemetry
    assert eff_telemetry is not None
    for s_da in eff_telemetry.get("sticky_denied_actions") or ():
        if s_da not in denied_actions:
            denied_actions.append(s_da)
    sticky_code = str(eff_telemetry.get("sticky_error_code") or "")
    sticky_detail = str(eff_telemetry.get("sticky_error_detail") or "")
    if eff_telemetry.get("sticky_terminal_error"):
        terminal_error = True
    if sticky_code:
        error_code = sticky_code
        if sticky_detail:
            error_detail = sticky_detail
    elif sticky_detail and not error_detail:
        error_detail = sticky_detail

    if telemetry_state is not None and telemetry_state.get("retry_gen", 0) > 0:
        if telemetry_state.get("cleared_retry_gen", 0) >= telemetry_state.get("retry_gen", 0):
            pending_retry = False
            pending_retry_obj = None
            pending_retry_detail = ""
        elif telemetry_state.get("live_pending_retry") and not pending_retry:
            pending_retry = True
            pending_retry_obj = telemetry_state.get("live_pending_retry_obj")
            pending_retry_detail = str(telemetry_state.get("live_pending_retry_detail") or "")

    if pending_retry:
        if not terminal_error and not error_code:
            terminal_error = True
            if pending_retry_obj is not None:
                retry_stop = _classify_error_object_stop_code(pending_retry_obj, treat_retry_as_terminal=True)
                if retry_stop:
                    error_code = retry_stop
            if not error_detail and pending_retry_detail and error_code != "peer_error":
                error_detail = pending_retry_detail
        else:
            terminal_error = True

    if canon == "opencode":
        oc_answers = [
            "".join(oc_msg_chunks[mid]).strip()
            for mid in oc_msg_order
            if "".join(oc_msg_chunks[mid]).strip()
        ]
        final_text = oc_answers[-1] if oc_answers else ""
    else:
        final_text = answers[-1] if answers else ""
    denied_tools = list(dict.fromkeys(d["tool"] for d in denied_actions if d.get("tool")))
    if denied_actions and not error_code:
        error_code = "action_denied"
        if not error_detail:
            first_reason = next((d["reason"] for d in denied_actions if d.get("reason")), "")
            t_summary = ", ".join(denied_tools) if denied_tools else "unknown"
            error_detail = f"denied_actions ({t_summary}): {first_reason}" if first_reason else f"denied_actions ({t_summary})"
    if not error_code and terminal_error:
        error_code = "peer_error"
    if canon == "agy":
        agy_error = "timeout" if process_exit_code == 3 else eff_telemetry.get("agy_error")
        if agy_error:
            final_text = ""
            if agy_error != "peer_error" or not error_code:
                error_code = agy_error
    peak_input_tokens, compaction_detected = _finalize_stream_telemetry(eff_telemetry)
    return {
        **confirmation,
        "timed_out": error_code == "timeout",
        "cumulative_input_tokens": eff_telemetry.get("cumulative_input_tokens"),
        "peak_is_upper_bound": eff_telemetry.get("step_peak") is None and eff_telemetry.get("turn_upper_bound") is not None,
        "final_text": final_text,
        "error_code": error_code,
        "error_detail": error_detail,
        "retryable": False if error_code in _NON_RETRYABLE_ERROR_CODES else (not bool(error_code)),
        "denied_actions": denied_actions,
        "denied_tools": denied_tools,
        "denied_tool": denied_tools[0] if denied_tools else "",
        "peak_input_tokens": peak_input_tokens,
        "compaction_detected": compaction_detected,
    }


def evaluate_stream_telemetry(
    runner: str,
    raw_jsonl_or_lines: str | Sequence[str],
    *,
    preset: str = "review",
    process_exit_code: int = 0,
) -> dict[str, Any]:
    """按统一五端流解析、有损压缩降级与合约退出码映射规则评估一段 JSONL 事件流。"""
    canon = _stream_target(runner)
    norm_preset = "review" if (preset or "").strip().lower() == "readonly_audit" else (preset or "review").strip().lower()
    _eff_headless, eff_readonly, _eff_skills = apply_preset(norm_preset)
    lines = (
        raw_jsonl_or_lines.split("\n")
        if isinstance(raw_jsonl_or_lines, str)
        else [str(x) for x in raw_jsonl_or_lines]
    )
    parsed = _extract_stream_info(canon, lines, process_exit_code=process_exit_code)
    final_text = parsed["final_text"]
    error_code = parsed["error_code"]
    compaction_detected = bool(parsed["compaction_detected"])
    raw_verdict = core.parse_terminal_verdict(final_text) if (eff_readonly and final_text) else None

    if not error_code:
        if process_exit_code != 0:
            error_code = "process_failed"
        elif not final_text and not parsed["denied_actions"] and parsed["peak_input_tokens"] is None:
            error_code = "no_output"

    if not error_code and compaction_detected:
        error_code = "compaction_degraded" if (eff_readonly and raw_verdict == "APPROVE") else "compaction_detected"
    mapped_exit_code = _normalize_contract_exit_code(
        timed_out=parsed["timed_out"], interrupted=error_code == "interrupted",
        error_code=error_code, compaction_detected=compaction_detected,
    )

    verdict, rev_token = _compute_receipt_verdict(
        eff_readonly=eff_readonly,
        exit_code=mapped_exit_code,
        error_code=error_code,
        verify_exit_code=None,
        final_text=final_text,
        compaction_detected=compaction_detected,
    )
    return {
        "ok": mapped_exit_code == 0,
        "client": canon,
        "preset": norm_preset,
        "process_exit_code": process_exit_code,
        "mapped_exit_code": mapped_exit_code,
        "timed_out": parsed["timed_out"],
        "confirmed_model": parsed["confirmed_model"],
        "confirmed_effort": parsed["confirmed_effort"],
        "confirmation_status": parsed["confirmation_status"],
        "error_code": error_code or None,
        "error_detail": parsed["error_detail"] or None,
        "retryable": mapped_exit_code == 0,
        "compaction_detected": compaction_detected,
        "peak_input_tokens": parsed["peak_input_tokens"],
        "cumulative_input_tokens": parsed["cumulative_input_tokens"],
        "peak_is_upper_bound": parsed["peak_is_upper_bound"],
        "raw_verdict": raw_verdict,
        "review_decision_token": rev_token,
        "effective_verdict": verdict if mapped_exit_code and rev_token == "APPROVE" else (rev_token or verdict),
        "verdict": verdict,
        "denied_actions": parsed["denied_actions"],
        "denied_tools": parsed["denied_tools"],
        "denied_tool": parsed["denied_tool"],
        "final_text": final_text,
    }


def _normalize_contract_exit_code(
    *,
    timed_out: bool,
    interrupted: bool,
    error_code: str,
    compaction_detected: bool,
) -> int:
    """将顶层退出码严格收敛至 core.PEER_EXIT_CODES = {0, 1, 2, 3, 4, 5, 124, 130}。"""
    if error_code == "scope_violation":
        rc = 3
    elif error_code == "readonly_violation":
        rc = 1
    elif error_code in ("slice_budget_exceeded", "directory_wildcard_forbidden"):
        rc = 4
    elif interrupted or error_code == "interrupted":
        rc = 130
    elif timed_out or error_code == "timeout":
        rc = 124
    elif compaction_detected and error_code in ("", "compaction_detected", "compaction_degraded"):
        rc = 5
    elif error_code:
        rc = 1
    else:
        rc = 0
    assert rc in core.PEER_EXIT_CODES, f"非法合约退出码: {rc}"
    return rc


def _ensure_receipt_contract(
    payload: dict[str, Any],
    *,
    client: str,
    model: str,
    preset: str,
    status: str,
    verdict: str,
    exit_code: int | None,
    process_exit_code: int | None,
    error_code: str | None,
    review_decision_token: str | None = None,
    compaction_detected: bool = False,
    peak_input_tokens: int | None = None,
) -> dict[str, Any]:
    """确保回执完整包含 core.SUBAGENT_RECEIPT_KEYS 全部字段且退出码合法。"""
    if exit_code is not None and (type(exit_code) is not int or exit_code not in core.PEER_EXIT_CODES):
        raise ValueError(f"顶层退出码不在 PEER_EXIT_CODES 枚举内: {exit_code}")
    out: dict[str, Any] = {
        "schema_version": 3,
        "client": client,
        "target": client,
        "model": model,
        "preset": preset,
        "status": status,
        "verdict": verdict,
        "review_decision_token": review_decision_token,
        "compaction_detected": bool(compaction_detected),
        "peak_input_tokens": peak_input_tokens,
        "exit_code": exit_code,
        "process_exit_code": process_exit_code,
        "error_code": error_code,
        **payload,
    }
    out["client"] = client
    out["model"] = model
    out["preset"] = preset
    out["status"] = status
    out["verdict"] = verdict
    out["review_decision_token"] = review_decision_token
    out["compaction_detected"] = bool(compaction_detected)
    out["peak_input_tokens"] = peak_input_tokens
    out["exit_code"] = exit_code
    out["process_exit_code"] = process_exit_code
    out["error_code"] = error_code
    out["retryable"] = False if (error_code in _NON_RETRYABLE_ERROR_CODES) else (exit_code == 0)
    return out


def _compute_receipt_verdict(
    *,
    eff_readonly: bool,
    exit_code: int,
    error_code: str,
    verify_exit_code: int | None,
    final_text: str,
    compaction_detected: bool = False,
) -> tuple[str, str | None]:
    rev_token: str | None = core.parse_terminal_verdict(final_text) if (eff_readonly and final_text) else None
    if eff_readonly and compaction_detected and rev_token == "APPROVE":
        rev_token = "NEEDS_EVIDENCE"
    if error_code in ("readonly_violation", "scope_violation"):
        return "rejected_scope_violation", rev_token
    if error_code in ("slice_budget_exceeded", "directory_wildcard_forbidden"):
        return "rejected_budget_exceeded", rev_token
    if error_code == "timeout":
        return "rejected_timeout", rev_token
    if error_code == "verify_failed" or (type(verify_exit_code) is int and verify_exit_code != 0):
        return "rejected_verify_failed", rev_token
    if error_code in _QUOTA_AUTH_ERROR_CODES:
        return "stopped_quota_or_auth", rev_token
    if compaction_detected and exit_code == 5 and error_code in ("compaction_detected", "compaction_degraded", ""):
        if eff_readonly:
            if rev_token == "REJECT":
                return "review_rejected", rev_token
            return "needs_evidence", (rev_token or "NEEDS_EVIDENCE")
        if verify_exit_code == 0:
            return "verified_pending_review", None
        return "pending_review", None
    if type(exit_code) is not int or exit_code != 0 or error_code:
        return "failed_process", rev_token
    if eff_readonly:
        if rev_token == "REJECT":
            return "review_rejected", rev_token
        if rev_token == "NEEDS_EVIDENCE":
            return "needs_evidence", rev_token
        if rev_token == "APPROVE":
            return "review_approved", rev_token
        return "review_unresolved", None
    if verify_exit_code == 0:
        return "verified_pending_review", None
    return "pending_review", None
