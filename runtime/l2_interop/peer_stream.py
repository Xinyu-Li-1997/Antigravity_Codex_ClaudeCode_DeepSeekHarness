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
_MODEL_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@\[\]-]{0,127}")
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


class _BoundedLineBuffer:
    """有界内存行缓冲（超预算时淘汰最旧行，保留完整磁盘日志与精确行计数）。"""

    def __init__(self, max_bytes: int) -> None:
        self.max_bytes = max(1024, max_bytes)
        self.lines: deque[str] = deque()
        self._sizes: deque[int] = deque()
        self.total_bytes = 0
        self.total_count = 0
        self.dropped_oversize = False

    def append(self, line: str) -> None:
        self.total_count += 1
        sz = len(line.encode("utf-8", errors="replace")) or 1
        if sz > self.max_bytes:
            self.dropped_oversize = True
            return
        while self.lines and (self.total_bytes + sz) > self.max_bytes:
            self.lines.popleft()
            self.total_bytes -= self._sizes.popleft()
        self.lines.append(line)
        self._sizes.append(sz)
        self.total_bytes += sz


def _is_benign_codex_error(message: str) -> bool:
    """Codex 0.178 启动时以 item.completed/error 输出配置告警，不能当作失败事件。"""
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


def _extract_http_status_code(
    obj: dict[str, Any],
    err_val: Any = None,
    *,
    extra_container: dict[str, Any] | None = None,
) -> int | None:
    err_dict = err_val if isinstance(err_val, dict) else {}
    err_data = err_dict.get("data") if isinstance(err_dict.get("data"), dict) else {}
    nested_err = (
        err_data.get("error")
        if isinstance(err_data.get("error"), dict)
        else (err_dict.get("error") if isinstance(err_dict.get("error"), dict) else {})
    )
    for container in (err_dict, err_data, nested_err, extra_container, obj):
        if not isinstance(container, dict):
            continue
        for key in ("status", "statusCode", "status_code", "httpStatus", "http_status"):
            code = _parse_http_code(container.get(key))
            if code is not None:
                return code
    return None


def _classify_structured_error_type(
    obj: dict[str, Any],
    err_val: Any = None,
    *,
    extra_container: dict[str, Any] | None = None,
) -> str:
    err_dict = err_val if isinstance(err_val, dict) else {}
    err_data = err_dict.get("data") if isinstance(err_dict.get("data"), dict) else {}
    nested_err = (
        err_data.get("error")
        if isinstance(err_data.get("error"), dict)
        else (err_dict.get("error") if isinstance(err_dict.get("error"), dict) else {})
    )
    for container in (err_dict, err_data, nested_err, extra_container, obj):
        if not isinstance(container, dict):
            continue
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
                return "quota_exhausted"
            if t in ("insufficient_balance", "balance_insufficient"):
                return "insufficient_balance"
            if t in ("provider.auth", "missing_credential", "authentication_error", "invalid_api_key", "account_sign_in_required"):
                return "missing_credential"
    return ""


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
    if obj.get("event") == "result" or obj.get("type") in ("result", "session.result"):
        return obj["result"] if isinstance(obj.get("result"), dict) else obj
    return obj if _is_agy_flat_terminal_obj(obj) else None


def _classify_error_object_stop_code(obj: dict[str, Any], *, treat_retry_as_terminal: bool = False) -> str:
    kind = str(obj.get("type") or "").strip().lower()
    ev = str(obj.get("event") or "").strip().lower()
    sub = str(obj.get("subtype") or "").strip().lower()
    if (
        kind in ("tool_result", "tool_use", "user", "item.started", "item.updated", "reasoning", "step_start", "background_wait")
        or (not treat_retry_as_terminal and _is_non_terminal_retry_event(obj))
        or obj.get("tool_use_id") is not None
    ):
        return ""
    if kind == "item.completed" and isinstance(obj.get("item"), dict):
        item_type = str(obj["item"].get("type") or "").lower()
        if item_type != "error" or _codex_warning(obj["item"]):
            return ""
        return _match_stop_error_text(json.dumps(obj["item"], ensure_ascii=False))
    resp_obj = obj.get("response") if isinstance(obj.get("response"), dict) else None
    resp_failed = bool(
        resp_obj is not None
        and (kind == "response.failed" or str(resp_obj.get("status") or "").strip().lower() == "failed")
    )
    part_obj = obj.get("part") if isinstance(obj.get("part"), dict) else None
    allow_part_err = bool(
        treat_retry_as_terminal
        or kind in ("error", "fatal", "turn.failed", "response.failed", "stream_error", "api_error")
        or ev in ("error", "failed")
        or sub.startswith("error")
        or obj.get("is_error") is True
    )
    err_val = obj.get("error")
    if err_val is None and resp_failed and resp_obj is not None:
        err_val = resp_obj.get("error")
    if err_val is None and allow_part_err and part_obj is not None:
        err_val = part_obj.get("error")
    extra_c = part_obj if allow_part_err else None
    if err_val:
        structured = _classify_structured_error_type(obj, err_val, extra_container=extra_c)
        if structured:
            return structured
        err_txt = _normalize_quotes(err_val if isinstance(err_val, str) else json.dumps(err_val, ensure_ascii=False))
        code = _match_stop_error_text(err_txt)
        http_code = _extract_http_status_code(obj, err_val, extra_container=extra_c)
        if http_code == 402 or _EXPLICIT_BALANCE_RE.search(err_txt):
            return "insufficient_balance"
        if code == "missing_credential":
            return "missing_credential"
        if http_code == 429:
            return "quota_exhausted"
        if code:
            return code
    is_err_event = (
        allow_part_err
        or resp_failed
        or (kind == "result" and (obj.get("is_error") is True or sub == "error"))
    )
    if is_err_event:
        structured = _classify_structured_error_type(obj, err_val, extra_container=extra_c)
        if structured:
            return structured
        candidates: list[str] = []
        for k in ("code", "error_code", "type", "message", "result", "detail", "reason", "text"):
            v = obj.get(k)
            if isinstance(v, str) and v:
                candidates.append(v)
            elif isinstance(v, dict):
                candidates.append(json.dumps(v, ensure_ascii=False))
        if part_obj is not None:
            candidates.append(json.dumps(part_obj, ensure_ascii=False))
        joined_cand = _normalize_quotes("\n".join(candidates))
        matched = _match_stop_error_text(joined_cand)
        http_code = _extract_http_status_code(obj, err_val, extra_container=extra_c)
        if http_code == 402 or _EXPLICIT_BALANCE_RE.search(joined_cand):
            return "insufficient_balance"
        if matched == "missing_credential":
            return "missing_credential"
        if http_code == 429:
            return "quota_exhausted"
        if matched:
            return matched
        return ""
    if (ev == "result" or kind in ("result", "session.result")) and isinstance(obj.get("result"), dict):
        res_obj = obj["result"]
        if res_obj.get("error") or str(res_obj.get("status") or "").strip().upper() in _AGY_TERMINAL_ERR_STATUSES:
            return _match_stop_error_text(json.dumps(res_obj, ensure_ascii=False))
    if not ev and not kind and isinstance(obj.get("status"), str):
        if obj["status"].strip().upper() in _AGY_TERMINAL_ERR_STATUSES:
            return _match_stop_error_text(json.dumps(obj, ensure_ascii=False))
    if kind == "event_msg" and isinstance(obj.get("payload"), dict):
        pay = obj["payload"]
        if str(pay.get("type") or "").lower() in ("error", "turn_aborted", "stream_error"):
            return _match_stop_error_text(json.dumps(pay, ensure_ascii=False))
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


def _failed_client_record(record: dict[str, Any]) -> bool:
    if record.get("is_error") or record.get("error") or str(record.get("subtype") or "").startswith("error"):
        return True
    for key in ("status", "reason", "finish_reason", "finished_reason"):
        value = record.get(key)
        if isinstance(value, dict):
            value = value.get("kind")
        if str(value or "").strip().lower() in (
            "failed", "failure", "error", "canceled", "cancelled", "aborted", "interrupted", "timeout", "print_timeout", "incomplete",
        ):
            return True
    return False


def _confirmed_settings(canon: str, obj: dict[str, Any]) -> tuple[str, str]:
    """仅在同一客户端事件内补全挡位，不跨模型或跨事件推断。"""
    records = _client_records(canon, obj)
    if any(record.get("role") not in (None, "assistant", "model", "system")
           or _failed_client_record(record) for record in records):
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
        _update_confirmation(info, canon, obj)


def _extract_error_detail_from_obj(obj: dict[str, Any], *, allow_retry: bool = False) -> str:
    """从错误 JSON 对象提取可读错误原因并执行隐私脱敏，默认忽略非终态事件与良性配置提示。"""
    kind = str(obj.get("type") or "").strip().lower()
    ev = str(obj.get("event") or "").strip().lower()
    sub = str(obj.get("subtype") or "").strip().lower()
    if (
        kind in ("tool_result", "tool_use", "user", "item.started", "item.updated", "reasoning", "step_start", "background_wait")
        or (not allow_retry and _is_non_terminal_retry_event(obj))
        or obj.get("tool_use_id") is not None
    ):
        return ""
    if kind == "item.completed" and isinstance(obj.get("item"), dict):
        item = obj["item"]
        if str(item.get("type") or "").strip().lower() != "error" or _codex_warning(item):
            return ""
        msg = str(item.get("message") or "").strip()
        return "" if _is_benign_codex_error(msg) else _redact_diagnostic_text(msg)
    resp_obj = obj.get("response") if isinstance(obj.get("response"), dict) else None
    resp_failed = bool(
        resp_obj is not None
        and (kind == "response.failed" or str(resp_obj.get("status") or "").strip().lower() == "failed")
    )
    part_obj = obj.get("part") if isinstance(obj.get("part"), dict) else None
    allow_part_err = bool(allow_retry or kind in ("error", "retry") or ev in ("error", "retry"))
    err_val = obj.get("error")
    if err_val is None and resp_failed and resp_obj is not None:
        err_val = resp_obj.get("error")
    if err_val is None and allow_part_err and part_obj is not None:
        err_val = part_obj.get("error")
        if err_val is None and isinstance(part_obj.get("message"), str) and part_obj["message"].strip():
            err_val = part_obj["message"]
    if err_val:
        if isinstance(err_val, str):
            return _redact_diagnostic_text(err_val)
        if isinstance(err_val, dict):
            err_data = err_val.get("data") if isinstance(err_val.get("data"), dict) else {}
            nested_err = (
                err_data.get("error")
                if isinstance(err_data.get("error"), dict)
                else (err_val.get("error") if isinstance(err_val.get("error"), dict) else {})
            )
            etype = str(
                err_val.get("type")
                or err_val.get("code")
                or err_val.get("name")
                or nested_err.get("type")
                or nested_err.get("code")
                or ""
            ).strip()
            http_code = _extract_http_status_code(
                obj,
                err_val,
                extra_container=(part_obj if allow_part_err else None),
            )
            st_tag = f"HTTP {http_code}" if http_code is not None else ""
            emsg = str(
                err_val.get("message")
                or err_data.get("message")
                or nested_err.get("message")
                or err_val.get("detail")
                or ""
            ).strip()
            head = f"{etype} ({st_tag})" if (etype and st_tag) else (etype or st_tag)
            combined = f"{head}: {emsg}" if (head and emsg) else (emsg or head or json.dumps(err_val, ensure_ascii=False))
            return _redact_diagnostic_text(combined)
    if kind in ("error", "fatal", "turn.failed", "stream_error", "api_error") or ev in ("error", "failed") or obj.get("is_error") is True or (
        kind == "result" and (obj.get("is_error") is True or sub.startswith("error"))
    ):
        for key in ("message", "result", "detail", "reason", "text", "code"):
            val = obj.get(key)
            if isinstance(val, str) and val.strip():
                return _redact_diagnostic_text(val)
    if ev == "result" and isinstance(obj.get("result"), dict):
        res_obj = obj["result"]
        if str(res_obj.get("status") or "").strip().upper() in _AGY_TERMINAL_ERR_STATUSES:
            raw_e = res_obj.get("error") or res_obj.get("message") or res_obj.get("response") or res_obj.get("status")
            if raw_e:
                return _redact_diagnostic_text(raw_e if isinstance(raw_e, str) else json.dumps(raw_e, ensure_ascii=False))
    if not ev and not kind and isinstance(obj.get("status"), str) and obj["status"].strip().upper() in _AGY_TERMINAL_ERR_STATUSES:
        raw_e = obj.get("error") or obj.get("message") or obj.get("response") or obj.get("status")
        if raw_e:
            return _redact_diagnostic_text(raw_e if isinstance(raw_e, str) else json.dumps(raw_e, ensure_ascii=False))
    if kind == "event_msg" and isinstance(obj.get("payload"), dict):
        pay = obj["payload"]
        if str(pay.get("type") or "").strip().lower() in ("error", "turn_aborted", "stream_error", "failed"):
            raw_e = pay.get("message") or pay.get("reason") or pay.get("type")
            if raw_e:
                return _redact_diagnostic_text(str(raw_e))
    return ""


def _collect_denied_actions(obj: dict[str, Any]) -> list[dict[str, str]]:
    """提取事件帧中非空的 denied_actions 列表并脱敏拒绝原因。"""
    found: list[dict[str, str]] = []
    containers: list[dict[str, Any]] = [obj]
    for sub_k in ("result", "step_update", "stepUpdate", "step"):
        sub_obj = obj.get(sub_k)
        if isinstance(sub_obj, dict):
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
    """解析五端 stream-json 日志，提取最终可见答复、确认型号、峰值水位、压缩标记、被拒动作、终态错误码与脱敏错误详情。"""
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
        if canon == "agy":
            da_hits = _collect_denied_actions(obj)
            if da_hits:
                denied_actions.extend(da_hits)
        if first_stop_hit:
            error_detail = _extract_error_detail_from_obj(obj) or _redact_diagnostic_text(s)
        elif hit_code and not error_detail:
            error_detail = _extract_error_detail_from_obj(obj)

        # 提取最终文本
        ev = obj.get("event")
        kind = obj.get("type")
        if canon == "codex" and kind == "item.completed" and isinstance(obj.get("item"), dict):
            if obj["item"].get("type") == "error" and _codex_warning(obj["item"]):
                continue
        if _is_non_terminal_retry_event(obj):
            pending_retry = True
            pending_retry_obj = obj
            r_det = _extract_error_detail_from_obj(obj, allow_retry=True)
            if r_det:
                pending_retry_detail = r_det
            continue
        if (
            kind in ("turn.failed", "response.failed", "response.incomplete", "fatal", "stream_error", "api_error", "error")
            or ev in ("error", "failed")
            or (obj.get("is_error") is True and kind != "result")
            or any(_failed_client_record(record) for record in _client_records(canon, obj))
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
                pending_retry = False
                pending_retry_obj = None
                resp = agy_res.get("response") if isinstance(agy_res.get("response"), str) else agy_res.get("output")
                if not isinstance(resp, str):
                    resp = agy_res.get("result")
                if isinstance(resp, str) and resp.strip():
                    answers.append(resp.strip())
        elif canon == "codex":
            if kind == "turn.completed":
                pending_retry = False
                pending_retry_obj = None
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
                    if item.get("phase") == "commentary":
                        continue
                    txt = item.get("text")
                    if isinstance(txt, str) and txt.strip():
                        pending_retry = False
                        pending_retry_obj = None
                        answers.append(txt.strip())
            elif kind == "event_msg" and isinstance(obj.get("payload"), dict):
                payload = obj["payload"]
                ptype = str(payload.get("type") or "").strip().lower()
                if ptype in ("error", "turn_aborted", "stream_error", "failed"):
                    terminal_error = True
                    error_code = error_code or "peer_error"
                    continue
                if ptype == "agent_message":
                    if payload.get("phase") == "commentary":
                        continue
                    txt = payload.get("message")
                    if isinstance(txt, str) and txt.strip():
                        pending_retry = False
                        pending_retry_obj = None
                        answers.append(txt.strip())
        elif canon == "claude":
            if kind == "result":
                if obj.get("is_error") is True or str(obj.get("subtype") or "").startswith("error"):
                    terminal_error = True
                else:
                    pending_retry = False
                    pending_retry_obj = None
                    if isinstance(obj.get("result"), str) and obj["result"].strip():
                        answers.append(obj["result"].strip())
        elif canon == "dsh" and kind == "final":
            txt = obj.get("text")
            if isinstance(txt, str) and txt.strip():
                pending_retry = False
                pending_retry_obj = None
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
                    mid = str(part_obj.get("messageID") or obj.get("messageID") or "")
                    if mid not in oc_msg_chunks:
                        oc_msg_order.append(mid)
                        oc_msg_chunks[mid] = []
                    oc_msg_chunks[mid].append(txt)
            elif kind == "step_finish":
                pending_retry = False
                pending_retry_obj = None

    if pending_retry:
        terminal_error = True
        if not error_code and pending_retry_obj is not None:
            retry_stop = _classify_error_object_stop_code(pending_retry_obj, treat_retry_as_terminal=True)
            if retry_stop:
                error_code = retry_stop
        if not error_detail and pending_retry_detail and error_code != "peer_error":
            error_detail = pending_retry_detail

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
    eff_telemetry = telemetry_state if telemetry_state is not None else local_telemetry
    assert eff_telemetry is not None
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
