# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""L1 连续性会话存储、敏感凭据脱敏、四节课题基准保留与子代理回执置顶告警辅助模块。"""

from __future__ import annotations

import codecs
import contextlib
import datetime
import hashlib
import json
import math
import os
import re
import stat
import subprocess
import sys
import threading
import weakref
from pathlib import Path
from typing import Any, Iterable, Iterator

sys.dont_write_bytecode = True

try:
    from runtime.l0_core import core
    from runtime.l1_continuity import transcript
except ModuleNotFoundError as _exc:
    if not (_exc.name == "runtime" or (_exc.name or "").startswith("runtime.")):
        raise
    from _lib import core, transcript  # type: ignore[no-redef]

DEFAULT_ANCHOR_BUDGET = 2048
RECEIPT_ALERT_MARKER = "<!-- user-guard:receipt-alert -->"
REDACTED_SECRET_TOKEN = "<REDACTED_SECRET>"
_CURSOR_PERSIST_STRIDE = 16384
_PHASE_STATE_BYTES = 64 * 1024
_HEX16_RE = re.compile(r"^[0-9a-f]{16}$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_MAX_ALERTED_KEYS = 128
_NON_TERMINAL_RECEIPT_TOKENS = ("running", "started", "pending", "in_progress")
_ANCHOR_PREFIX = "### 课题基准声明\n\n"

_PEM_KEY_BLOCK_RE = re.compile(
    r"-----BEGIN[ \t]+(?P<label>(?:[A-Z0-9][A-Z0-9-]*[ \t]+)*PRIVATE[ \t]+KEY(?:[ \t]+BLOCK)?)-----"
    r".*?(?:(?P<end>-----END[ \t]+(?P=label)-----)|\Z)",
    re.I | re.S,
)
_BEARER_TOKEN_RE = re.compile(r"(\bBearer[ \t]+)[A-Za-z0-9._~+/=-]{16,}", re.I | re.ASCII)
_STD_SECRET_TOKEN_RE = re.compile(
    r"(?:(?<![A-Za-z0-9_.-])sk-[A-Za-z0-9_-]{16,}|(?<![A-Za-z0-9_])gh[pousr]_[A-Za-z0-9_]{20,}"
    r"|(?<![A-Za-z0-9_])github_pat_[A-Za-z0-9_]{20,}|(?<![A-Za-z0-9_])AIza[A-Za-z0-9_-]{20,}"
    r"|(?<![A-Za-z0-9_])AKIA[A-Z0-9]{16,32}(?![A-Za-z0-9_])"
    r"|(?<![A-Za-z0-9_])ya29\.[A-Za-z0-9_-][A-Za-z0-9_.-]{14,}[A-Za-z0-9_-])"
)
_URL_USERINFO_PASS_RE = re.compile(
    r"([A-Za-z][A-Za-z0-9+.-]{1,15}://[^/\s:@\"'`<>]+:)(?!<REDACTED_SECRET>@)([^\s\"'`<>/#?]+)(@[A-Za-z0-9.\[\]-]+)"
)
_DQ_ESC = r'"(?:\\[^\r\n]|[^"\\\r\n])*"'
_SQ_ESC = r"'(?:\\[^\r\n]|[^'\\\r\n])*'"
_DQ_OPEN = r'"(?:\\[^\r\n]|[^"\\\r\n])*(?:"|\\)?'
_SQ_OPEN = r"'(?:\\[^\r\n]|[^'\\\r\n])*(?:'|\\)?"
_PASSWD_KV_RE = re.compile(
    r"((?:[\"']?(?:密码|口令)|(?<![A-Za-z0-9_])[\"']?(?:password|passwd))(?![A-Za-z0-9_])[\"']?"
    r"[ \t]*(?:[：:]|=(?!=))[ \t]*)(?!<REDACTED_SECRET>|[\"']<REDACTED_SECRET>[\"'])"
    + f"({_DQ_ESC}|{_SQ_ESC}|"
    + r"[A-Za-z_][A-Za-z0-9_.]*\([^()\r\n]*\)|(?>\\\\|\\[ \t]|[^\s\"'\\,;})\]>，。；！？、]|\\)+|[\"'])",
    re.I,
)
_PASSWORD_COLON_RE = re.compile(r"(?:password|passwd)[ \t]*:[ \t]*", re.I)
_PASSWORD_QUOTED_RE = re.compile(f"(?:{_DQ_OPEN}|{_SQ_OPEN}|" + r"`[^`\r\n]*`?)")
_PASSWORD_VALUE_END_RE = re.compile(r"[\s,;})\]>，。；！？、]|\Z")
_PYTHON_TYPE = r"(?:str|bytes|int|float|bool|(?:typing\.)?Any|None|Path)"
_PYTHON_UNION = rf"{_PYTHON_TYPE}(?: \| {_PYTHON_TYPE})*"
_PYTHON_GENERIC_RE = re.compile(
    r"(?:(?:typing|collections\.abc)\.)?"
    r"(?:Optional|Union|Literal|Annotated|Final|ClassVar|Sequence|Mapping|Iterable|Callable|list|dict|set|tuple|frozenset)"
)
_PYTHON_ARGUMENT = rf"(?:{_PYTHON_UNION}|\.\.\.)"
_PYTHON_ARGUMENTS_RE = re.compile(rf"{_PYTHON_ARGUMENT}(?: , {_PYTHON_ARGUMENT})*")
_PYTHON_LITERAL = f"(?:True|False|None|-?[0-9]+|{_DQ_ESC}|{_SQ_ESC})"
_PYTHON_LITERALS_RE = re.compile(rf"{_PYTHON_LITERAL}(?: , {_PYTHON_LITERAL})*")
_PYTHON_COLON_VALUE_RE = re.compile(rf"""{_PYTHON_UNION}(?: = (?:None|\.\.\.|""|''))?""")
_COLON_PART_RE = re.compile(f"[ \\t]*({_DQ_ESC}|{_SQ_ESC}|" + r"""[\[\],|=]|[^\s"'\[\],|=;})>，。；！？、`]+)""")
_PYTHON_TYPE_END_RE = re.compile(r"[ \t]*(?:[,)\r\n]|\Z)|[ \t]+#")
_INLINE_TYPE_END_RE = re.compile(r"`(?=\s|[,.;:!?，。；：！？、)\]}]|\Z)")
_PROSE_TYPE_EXAMPLE_RE = re.compile(
    rf"(?<=类型(?:注解|标注)[ \t])(?:password|passwd)[ \t]*:[ \t]*{_PYTHON_TYPE}(?=[ \t]+[\u4e00-\u9fff])"
)
_RECEIPT_STEM_RE = re.compile(r"^\d{8}_\d{6}_([A-Za-z0-9_-]+)_([A-Za-z0-9_-]+)$")
_HELD_PHASE_LOCKS = threading.local()
_PHASE_THREAD_LOCKS_GUARD = threading.Lock()
_PHASE_THREAD_LOCKS: weakref.WeakValueDictionary[str, threading.RLock] = weakref.WeakValueDictionary()

_SECRET_PARAM = r"(?:password|passwd|api[_-]?key|(?:client[_-])?secret|(?:access[_-])?token)"
_URL_QUERY_SECRET_RE = re.compile(rf"([?&]{_SECRET_PARAM}=)[^\s&#\"'`<>]+", re.I)
_CLI_CONT_COMMA = r",+(?![\s;})\]>，。；！？、]|\Z)"
_CLI_UNIT = f"(?:<REDACTED_SECRET>|{_DQ_OPEN}|{_SQ_OPEN}|" + r"\\[^\r\n]?|[^\s\"'\\`;})\]>，。；！？、,]+)+"
_CLI_PASSWD_ARG_RE = re.compile(
    rf"((?:(?<![A-Za-z0-9_-])sshpass[ \t]+-p|(?<![A-Za-z0-9_-])--{_SECRET_PARAM})(?:[ \t]+|=))"
    rf"(?!<REDACTED_SECRET>(?![A-Za-z0-9_\"'\\-]|{_CLI_CONT_COMMA})|[\"']<REDACTED_SECRET>[\"'](?![A-Za-z0-9_\"'\\-]|{_CLI_CONT_COMMA}))"
    rf"(,*{_CLI_UNIT}(?:,+{_CLI_UNIT})*|,++)",
    re.I,
)
_EXPECT_SEND_PASS_RE = re.compile(
    r"(\bsend(?:[ \t]+--)?[ \t]+)" + r'("(?:\\[^\r\n]|[^"\\\r\n])*\\r"|\'(?:\\[^\r\n]|[^\'\\\r\n])*\\r\')', re.I
)
_SEC1_HEADING_RE = re.compile(r"^(?:一[、.\s]|1[、.\s)]|modeling_premises\b)", re.I)
_SEC2_HEADING_RE = re.compile(r"^(?:二[、.\s]|2[、.\s)]|active_batch\b)", re.I)
_SEC3_HEADING_RE = re.compile(r"^(?:三[、.\s]|3[、.\s)]|pending_parameters\b)", re.I)
_SEC4_HEADING_RE = re.compile(r"^(?:四[、.\s]|4[、.\s)]|rejected_branches\b)", re.I)
_REJECT_VERDICT_TOKENS = frozenset({
    "REJECT", "REVIEW_REJECTED", "VETOED", "REJECTED", "REJECTED_SCOPE_VIOLATION", "REJECTED_VERIFY_FAILED",
})
_CURSOR_SCHEMA_TYPES: dict[str, type] = {
    "scan_offset": int, "file_size": int, "user_turn_count": int, "substantive_user_turns": int, "turn_tool_steps": int,
    "total_tool_steps": int, "checkpoint_count": int, "latest_context_tokens": int, "latest_checkpoint_step": int,
    "last_user_digest": str, "seen_user_step_keys": list, "latest_user_step": int, "unindexed_user_input": bool,
    "pending_cards": list, "pending_card_session": str, "file_id": str, "mtime_ns": int, "ctime_ns": int,
    "boundary_digest": str, "chain_digest": str, "partial_line_offset": int, "partial_line_digest": str,
}


def _enclosing_quote(text: str, limit: int) -> str:
    q, i = "", max(text.rfind("\n", 0, limit), text.rfind("\r", 0, limit)) + 1
    while i < limit:
        ch = text[i]
        if ch == "\\" and i + 1 < limit and (q != "'" or text[i + 1] in ("'", "\\")):
            i += 2
            continue
        if q:
            if ch == q:
                q = ""
        elif ch in ('"', "'", "`"):
            q = ch
        i += 1
    return q


def _password_token_end(match: re.Match[str], parsed_end: int, inline: bool) -> int:
    text, pos = match.string, match.start(2)
    end, closing, brackets = pos, {"(": ")", "[": "]", "{": "}"}, []
    while pos < len(text):
        char = text[pos]
        if char in "\r\n" or (pos >= parsed_end and char.isspace() and not inline):
            break
        if char == "\\" and pos + 1 < len(text) and text[pos + 1] not in ("\r\n`" if inline else "\r\n"):
            pos += 2
            end = pos
            continue
        if char == "`" and inline:
            if pos + 1 >= len(text) or text[pos + 1].isspace() or text[pos + 1] in ",.;:!?，。；：！？、)]}":
                break
            inline = False
        elif quoted := _PASSWORD_QUOTED_RE.match(text, pos):
            pos = end = quoted.end()
            continue
        elif char in closing:
            brackets.append(closing[char])
        elif char in ")]}":
            if not brackets or brackets[-1] != char:
                if not brackets and not inline:
                    break
                pos += 1
                continue
            brackets.pop()
        elif char in ",;，。；！？、":
            if not brackets and not inline:
                break
            pos += 1
            continue
        elif char.isspace():
            pos += 1
            continue
        pos += 1
        end = pos
    return end


def _password_colon_value(match: re.Match[str], inline: bool) -> tuple[int, bool]:
    text, end = match.string, match.start(2)
    parts: list[str] = []
    stack: list[tuple[str, list[str]]] = []
    valid = True
    while token := _COLON_PART_RE.match(text, end):
        word = token[1]
        if not stack:
            if word in (",", "]"):
                break
            if token.start(1) > end and word not in ("|", "=", "[") and parts[-1] not in ("|", "="):
                break
        end = token.end()
        if word == "[":
            name = parts.pop() if parts else ""
            if not _PYTHON_GENERIC_RE.fullmatch(name) and not (not name and stack and stack[-1][0] == "Callable"):
                valid = False
            stack.append((name.rsplit(".", 1)[-1], parts))
            parts = []
        elif word == "]":
            args = " ".join(parts)
            name, parts = stack.pop()
            rule = _PYTHON_LITERALS_RE if name == "Literal" else _PYTHON_ARGUMENTS_RE
            if (name or args) and not rule.fullmatch(args):
                valid = False
            parts.append("Any")
        else:
            parts.append(word)
    start = match.start()
    if valid and not stack and _PYTHON_COLON_VALUE_RE.fullmatch(" ".join(parts)):
        if inline:
            if _INLINE_TYPE_END_RE.match(text, end):
                return end, True
        elif _PYTHON_TYPE_END_RE.match(text, end) or _PROSE_TYPE_EXAMPLE_RE.match(text, start):
            return end, True
    if stack or (parts and parts[-1] in ("|", "=")):
        while end < len(text) and text[end] in " \t":
            end += 1
    return _password_token_end(match, max(end, match.end()), inline), False


_INLINE_CODE_SPAN_RE = re.compile(r"(?<!`)(`+)(?!`)([^\r\n]+?)(?<!`)\1(?!`)")


def _scan_nested_quote_in_enclosing(text: str, start: int, enc_q: str) -> int:
    qch, k = text[start], start + 1
    while k < len(text) and text[k] not in "\r\n":
        ch = text[k]
        if ch == "\\" and qch != "`" and k + 1 < len(text) and text[k + 1] not in "\r\n":
            if qch != "'" or text[k + 1] in ("'", "\\"):
                k += 2
                continue
        if ch == qch:
            return k + 1
        if ch == enc_q and (
            k + 1 >= len(text) or text[k + 1].isspace() or text[k + 1] in ",.;:!?，。；：！？、)]}'\""
        ):
            return k
        k += 1
    return k


def _mask_cli_secrets_segment(text: str) -> str:
    chunks: list[str] = []
    pos = 0
    while m := _CLI_PASSWD_ARG_RE.search(text, pos):
        chunks.append(text[pos : m.start()])
        enc_q = _enclosing_quote(text, m.start())
        end = m.end()
        if enc_q:
            p = end = m.start(2)
            while p < len(text):
                if text.startswith(REDACTED_SECRET_TOKEN, p):
                    p = end = p + len(REDACTED_SECRET_TOKEN)
                    continue
                ch = text[p]
                if ch in "\r\n" or ch.isspace() or ch in ";})]>，。；！？、":
                    break
                if ch == enc_q:
                    if p + 1 >= len(text) or text[p + 1].isspace() or text[p + 1] in ",.;:!?，。；：！？、)]}'\"":
                        break
                    enc_q = ""
                    p = end = p + 1
                    continue
                if ch == "\\":
                    p = end = p + (2 if (p + 1 < len(text) and text[p + 1] not in ("\r\n`" if enc_q == "`" else "\r\n")) else 1)
                    continue
                if ch == ",":
                    q = p + 1
                    while q < len(text) and text[q] == ",":
                        q += 1
                    if (
                        q >= len(text)
                        or text[q].isspace()
                        or text[q] in ";})]>，。；！？、"
                        or (text[q] == enc_q and (q + 1 >= len(text) or text[q + 1].isspace() or text[q + 1] in ",.;:!?，。；：！？、)]}'\""))
                    ):
                        if end == m.start(2):
                            end = q
                        break
                    p = q
                    continue
                if ch in ('"', "'", "`"):
                    p = end = _scan_nested_quote_in_enclosing(text, p, enc_q)
                    continue
                p = end = p + 1
        if end > m.start(2):
            chunks.append(m[1] + REDACTED_SECRET_TOKEN)
            pos = end
        else:
            chunks.append(text[m.start() : m.start(2)])
            pos = m.start(2)
    return "".join(chunks) + text[pos:]


def _mask_cli_secrets(text: str) -> str:
    if "`" not in text:
        return _mask_cli_secrets_segment(text)
    chunks: list[str] = []
    pos = 0
    while m_code := _INLINE_CODE_SPAN_RE.search(text, pos):
        m_cli = _CLI_PASSWD_ARG_RE.search(text, pos)
        if m_cli is None:
            break
        if m_cli.start() < m_code.start():
            if m_cli.end() <= m_code.start() and not _enclosing_quote(text, m_cli.start()):
                sub_end = m_code.start()
            else:
                sub_end = m_cli.end()
                if _enclosing_quote(text, m_cli.start()):
                    while sub_end < len(text) and text[sub_end] not in "\r\n":
                        sub_end += 1
            chunks.append(_mask_cli_secrets_segment(text[pos:sub_end]))
            pos = sub_end
            continue
        after = m_code.end()
        if after < len(text) and text[after].isascii() and not text[after].isspace() and text[after] not in ",.;:!?)]}'\"|/>":
            chunks.append(_mask_cli_secrets_segment(text[pos:after]))
            pos = after
            continue
        chunks.append(text[pos : m_code.start()])
        ticks = m_code.group(1)
        chunks.append(f"{ticks}{_mask_cli_secrets_segment(m_code.group(2))}{ticks}")
        pos = after
    chunks.append(_mask_cli_secrets_segment(text[pos:]))
    return "".join(chunks)


def mask_sensitive_user_text(text: str) -> str:
    """按单条记录或单个字段脱敏，未闭合私钥只掩蔽到本字符串末尾。"""
    if not isinstance(text, str) or not text:
        return ""
    out = _PEM_KEY_BLOCK_RE.sub(lambda m: REDACTED_SECRET_TOKEN + ("" if m["end"] else "[UNCLOSED_PRIVATE_KEY]"), text)
    out = _BEARER_TOKEN_RE.sub(rf"\1{REDACTED_SECRET_TOKEN}", out)
    out = _mask_cli_secrets(out)
    out = _URL_USERINFO_PASS_RE.sub(rf"\1{REDACTED_SECRET_TOKEN}\3", out)
    out = _URL_QUERY_SECRET_RE.sub(rf"\1{REDACTED_SECRET_TOKEN}", out)
    out = _STD_SECRET_TOKEN_RE.sub(REDACTED_SECRET_TOKEN, out)
    out = _EXPECT_SEND_PASS_RE.sub(rf'\1"{REDACTED_SECRET_TOKEN}\\r"', out)

    def _replace_kv(match: re.Match[str]) -> str:
        prefix, raw_val, tail = match.group(1), match.group(2), ""
        while raw_val and (
            raw_val[-1] in ",;"
            or (raw_val[-1] == "}" and "{" not in raw_val)
            or (raw_val[-1] == "]" and "[" not in raw_val)
            or (raw_val[-1] == ")" and "(" not in raw_val)
        ):
            tail = raw_val[-1] + tail
            raw_val = raw_val[:-1]
        if not raw_val:
            return match.group(0)
        if len(raw_val) >= 2 and raw_val[0] in ('"', "'") and raw_val[-1] == raw_val[0]:
            qch, inner = raw_val[0], raw_val[1:-1]
            if not inner or inner == REDACTED_SECRET_TOKEN:
                return match.group(0)
            return f"{prefix}{qch}{REDACTED_SECRET_TOKEN}{qch}{tail}"
        if "(" in raw_val and raw_val.endswith(")"):
            return match.group(0)
        return f"{prefix}{REDACTED_SECRET_TOKEN}{tail}"

    chunks: list[str] = []
    pos = 0
    while match := _PASSWD_KV_RE.search(out, pos):
        chunks.append(out[pos:match.start()])
        inline = match.start() > 0 and out[match.start() - 1] == "`"
        if _PASSWORD_COLON_RE.fullmatch(match[1]) and match[2][0] not in "\"'":
            pos, annotation = _password_colon_value(match, inline)
            chunks.append(out[match.start():pos] if annotation else match[1] + REDACTED_SECRET_TOKEN)
        else:
            pos = match.end()
            closed_q = len(match[2]) >= 2 and match[2][0] in ('"', "'") and match[2][-1] == match[2][0]
            if match[2] in ('"', "'") or (not closed_q and "`" in match[2]) or not _PASSWORD_VALUE_END_RE.match(out, pos):
                pos = _password_token_end(match, pos, inline)
            chunks.append(_replace_kv(match) if pos == match.end() else match[1] + REDACTED_SECRET_TOKEN)
    return "".join(chunks) + out[pos:]


def _mask_user_records(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {key: (value if isinstance(value, bool) else mask_sensitive_user_text(value)) for key, value in row.items()}
        for row in records
    ]


def _tail_clip(text: str, limit: int) -> str:
    if limit <= 0:
        return ""
    return text if len(text) <= limit else text[: max(0, limit - 1)].rstrip() + "…"


def _prevent_frontmatter_setext_h2(text: str) -> str:
    lines = text.split("\n")
    if len(lines) < 3 or lines[0].strip() != "---":
        return text
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            if lines[idx - 1].strip():
                lines.insert(idx, "")
            return "\n".join(lines)
        if lines[idx].lstrip().startswith("# ") and ":" not in lines[idx]:
            break
    return text


def _classify_anchor_section_role(heading: str, index: int, total: int) -> int:
    h = heading.strip()
    for role, pat in ((2, _SEC2_HEADING_RE), (3, _SEC3_HEADING_RE), (4, _SEC4_HEADING_RE), (1, _SEC1_HEADING_RE)):
        if pat.match(h):
            return role
    return (index + 1) if (total == 4 and 0 <= index < 4) else (1 if index == 0 else min(4, index + 1))


def _anchor_prefix(text: str, chars: int, nbytes: int | None) -> str:
    prefix = text[:max(0, chars)]
    return prefix if nbytes is None else codecs.utf_8_decode(prefix.encode("utf-8")[:max(0, nbytes)], "strict", False)[0]


def _unclosed_fence_closer(text: str) -> str:
    if not text or ("```" not in text and "~~~" not in text):
        return ""
    scanned, unclosed = core._scan_commonmark_body_lines(text.split("\n"), 1)
    if not unclosed:
        return ""
    for rec in reversed(scanned):
        if rec.get("is_fence_delim"):
            raw = str(rec.get("raw") or "")
            _, ind = core._advance_ws_cols(raw, 0, 0)
            if fo := core._match_fence_open_line(raw, ind if ind > 3 else None):
                return "\n" + (" " * fo[2]) + (fo[0] * fo[1])
    return "\n```"


def _tail_note_for_snippet(snippet: str, closer: str, note: str) -> str:
    if not snippet:
        return note.lstrip()
    if not note or note.startswith("\n"):
        return note
    if closer or snippet.rsplit("\n", 1)[-1].strip().startswith(("```", "~~~")):
        return "\n" + note.lstrip()
    scanned, unclosed = core._scan_commonmark_body_lines(snippet.split("\n"), 1)
    if (scanned and scanned[-1].get("is_fence_delim")) or (
        core._scan_commonmark_body_lines((snippet + note).split("\n"), 1)[1] != unclosed
    ):
        return "\n" + note.lstrip()
    return note


def _clip_markdown_with_note(body: str, note: str, max_chars: int, max_bytes: int | None) -> str:
    def fits(s: str) -> bool:
        return len(s) <= max_chars and (max_bytes is None or len(s.encode("utf-8", "surrogatepass")) <= max_bytes)

    cur_closer, cur_note, snippet = "", note, ""
    for _ in range(4):
        room = None if max_bytes is None else max_bytes - len((cur_closer + cur_note).encode("utf-8", "surrogatepass"))
        snippet = _anchor_prefix(body, max_chars - len(cur_closer) - len(cur_note), room).rstrip()
        if not snippet:
            fb = note.lstrip()
            return fb if fits(fb) else ""
        closer = _unclosed_fence_closer(snippet)
        eff_note = _tail_note_for_snippet(snippet, closer, note)
        cand = snippet + closer + eff_note
        if fits(cand):
            return cand
        cur_closer, cur_note = closer, eff_note
    lines = snippet.split("\n")
    while lines:
        lines.pop()
        sub = "\n".join(lines).rstrip()
        if not sub:
            break
        closer = _unclosed_fence_closer(sub)
        cand = sub + closer + _tail_note_for_snippet(sub, closer, note)
        if fits(cand):
            return cand
    fb = note.lstrip()
    return fb if fits(fb) else ""


def _truncate_section_tail_with_lines(
    title: str, raw_body: str, heading_line: int, quota: int, byte_quota: int | None, source_rel: str,
) -> str:
    lines = raw_body.split("\n")
    while lines and not lines[-1].strip():
        lines.pop()
    end = heading_line + len(lines)
    first = next((i for i, line in enumerate(lines) if line.strip()), len(lines))
    if first == len(lines):
        return title
    start, lines = heading_line + first + 1, lines[first:]
    body, head = "\n".join(lines), title + "\n"

    def fits(text: str) -> bool:
        return len(text) <= quota and (byte_quota is None or len(text.encode("utf-8", "surrogatepass")) <= byte_quota)

    def with_note(note: str) -> str:
        rem_b = None if byte_quota is None else byte_quota - len(head.encode("utf-8", "surrogatepass"))
        clipped = _clip_markdown_with_note(body, note, quota - len(head), rem_b)
        return (head + clipped) if clipped else title

    def pointer(line: int) -> str:
        return f"\n…[本节尾部已截断，完整内容见 {source_rel}#L{line}-L{end}（本节 #L{heading_line}-L{end}）]"

    body_closer = _unclosed_fence_closer(body)
    if fits(head + body + body_closer):
        return head + body + body_closer
    if not fits(head + pointer(end) + " " * 5):
        short = f" …[{source_rel}#L{heading_line}-L{end}]"
        return with_note(short) if fits(head + short) else title

    used, used_bytes = len(head), len(head.encode("utf-8", "surrogatepass"))
    best_rendered = ""
    for i, line in enumerate(lines):
        note = pointer(min(end, start + i + 1))
        used += len(line) + int(i > 0)
        used_bytes += len(line.encode("utf-8", "surrogatepass")) + int(i > 0)
        if used + len(note) > quota or (byte_quota is not None and used_bytes + len(note.encode()) > byte_quota):
            break
        prefix_body = "\n".join(lines[: i + 1])
        closer = _unclosed_fence_closer(prefix_body)
        cand = head + prefix_body + closer + note
        if fits(cand):
            best_rendered = cand
    return best_rendered if best_rendered else with_note(pointer(start))


def format_project_anchors(
    anchor_text: str, max_chars: int = DEFAULT_ANCHOR_BUDGET, *,
    source_rel: str = ".cae/project_anchors.md", max_bytes: int | None = None,
) -> str:
    """保留字符配额，可另设 UTF-8 字节上限。先保各节标题，再依次分配第 2、3、4、1 节正文。"""
    if not isinstance(anchor_text, str) or max_chars <= 0 or (max_bytes is not None and max_bytes <= 0):
        return ""
    raw = anchor_text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    norm = raw.strip()
    if len(norm) <= max_chars and (max_bytes is None or len(norm.encode("utf-8", "surrogatepass")) <= max_bytes):
        return norm
    offset = raw.count("\n", 0, len(raw) - len(raw.lstrip()))
    sections = core.parse_project_anchors(norm).get("h2_sections") or []
    all_lines = norm.split("\n")
    if not sections:
        note = f"\n…[尾部已截断，详见 {source_rel}#L{offset + 1}-L{offset + len(all_lines)}]"
        if max_chars <= len(note) + 8 or (max_bytes is not None and max_bytes <= len(note.encode()) + 8):
            note = "…"
        if max_bytes is not None and max_bytes < len(note.encode()):
            note = ""
        return _clip_markdown_with_note(norm, note, max_chars, max_bytes)

    titles = [f"## {sec['heading']}" for sec in sections]
    n_sec, sep = len(titles), "\n\n"
    pool = max_chars - sum(map(len, titles)) - 2 * (n_sec - 1)
    byte_pool = None if max_bytes is None else max_bytes - sum(len(t.encode("utf-8", "surrogatepass")) for t in titles) - 2 * (n_sec - 1)
    if pool < 0 or (byte_pool is not None and byte_pool < 0):
        left, available, kept = max_chars, max_bytes, []
        for title in titles:
            cost = ("\n" if kept else "") + title
            if len(cost) <= left and (available is None or len(cost.encode("utf-8", "surrogatepass")) <= available):
                kept.append(title)
                left -= len(cost)
                if available is not None:
                    available -= len(cost.encode("utf-8", "surrogatepass"))
        return "\n".join(kept)

    preamble = "\n".join(all_lines[:int(sections[0]["heading_line"]) - 1]).strip()
    if preamble:
        cap = max(64, max_chars // 7)
        byte_cap = None if max_bytes is None else max(64, max_bytes // 7)
        if len(preamble) > cap or (byte_cap is not None and len(preamble.encode("utf-8", "surrogatepass")) > byte_cap):
            preamble = _clip_markdown_with_note(preamble, "…", cap, byte_cap)
        else:
            p_closer = _unclosed_fence_closer(preamble)
            if p_closer:
                preamble = preamble + p_closer
        before = preamble + sep
        if pool - len(before) < max(0, n_sec * 48 - sum(map(len, titles))) or (
            byte_pool is not None and byte_pool - len(before.encode()) < n_sec * 48
        ):
            preamble = ""
        else:
            pool -= len(before)
            if byte_pool is not None:
                byte_pool -= len(before.encode())

    roles = [_classify_anchor_section_role(str(sec["heading"]), i, n_sec) for i, sec in enumerate(sections)]
    order = sorted(range(n_sec), key=lambda i: (roles[i] not in (2, 3, 4), roles[i], i))
    rendered = titles.copy()
    for i in order:
        title, sec = titles[i], sections[i]
        part = _truncate_section_tail_with_lines(
            title, str(sec.get("raw_body") or ""), offset + int(sec["heading_line"]),
            len(title) + pool, None if byte_pool is None else len(title.encode()) + byte_pool, source_rel,
        )
        rendered[i] = part
        pool -= len(part) - len(title)
        if byte_pool is not None:
            byte_pool -= len(part.encode()) - len(title.encode())
    return sep.join(([preamble] if preamble else []) + rendered)


def load_project_anchors(
    cwd: Path, max_chars: int = DEFAULT_ANCHOR_BUDGET, *, max_bytes: int = DEFAULT_ANCHOR_BUDGET,
) -> str:
    """按注入总字节配额读取基准，包装标题与 YAML 闭合行前的空行均计入。"""
    room = max_bytes - len(_ANCHOR_PREFIX.encode())
    if max_chars <= 0 or room <= 0:
        return ""
    base_cwd = core.strip_win_extended_drive(cwd).expanduser().absolute()
    for rel in (".cae/project_anchors.md", "project_anchors.md"):
        cand = base_cwd / rel
        if core.is_safe_local_path(cand) and core.win_fs_path(cand).is_file():
            try:
                raw_text = core.read_bounded_bytes(
                    cand, 262144, allow_zero_nlink=core._is_cloud_sync_path(cand),
                ).decode("utf-8-sig", errors="replace")
                if raw_text.strip():
                    safe = _prevent_frontmatter_setext_h2(
                        format_project_anchors(raw_text, max_chars, max_bytes=room, source_rel=rel)
                    )
                    if len(safe.encode()) > room or len(safe) > max_chars:
                        safe = _prevent_frontmatter_setext_h2(
                            format_project_anchors(raw_text, max_chars - 1, max_bytes=room - 1, source_rel=rel)
                        )
                    return _ANCHOR_PREFIX + safe if safe else ""
            except (OSError, ValueError):
                continue
    return ""


_RECEIPT_TEXT_KEYS = ("summary", "error_detail", "final_text", "body")


def _first_nonblank_receipt_text(data: dict[str, Any], keys: tuple[str, ...] = _RECEIPT_TEXT_KEYS) -> str:
    for key in keys:
        if isinstance((val := data.get(key)), str) and (stripped := val.strip()):
            return stripped
    return ""


def _clean_receipt_summary(data: dict[str, Any]) -> str:
    raw_sum = _first_nonblank_receipt_text(data)
    return mask_sensitive_user_text(raw_sum).replace("\n", " ").strip() or "详见磁盘原始回执文件"


def _receipt_alert_badges(data: dict[str, Any]) -> list[str]:
    badges: list[str] = []
    verdict_u = str(data.get("verdict") or "").strip().upper()
    rev_tok_u = str(data.get("review_decision_token") or "").strip().upper()
    parsed_tok = core.parse_terminal_verdict(
        _first_nonblank_receipt_text(data, ("final_text", "body", "summary", "error_detail"))
    )
    if data.get("compaction_detected") is True or data.get("exit_code") == 5 or "COMPACT" in verdict_u:
        badges.append("[COMPACTED]")
    if verdict_u in _REJECT_VERDICT_TOKENS or rev_tok_u == "REJECT" or parsed_tok == "REJECT":
        badges.append("REJECT")
    return badges


def _anon_receipt_hex(data: dict[str, Any], badges: list[str] | None = None, clean_sum: str = "") -> str:
    b_list = _receipt_alert_badges(data) if badges is None else badges
    c_sum = clean_sum or _clean_receipt_summary(data)
    raw = f"anon:{','.join(b_list)}\x1f{data.get('exit_code')}\x1f{c_sum}"
    return hashlib.sha256(raw.encode("utf-8", errors="replace")).hexdigest()[:16]


def _normalize_receipt_dict(
    data: dict[str, Any], default_id: str = "", *, from_disk: bool = False, is_local: bool = False
) -> dict[str, Any]:
    norm: dict[str, Any] = {k: data.get(k) for k in core.SUBAGENT_RECEIPT_KEYS if k in data}
    for extra_k in (
        "receipt_id", "target", "timestamp", "summary", "error_detail", "final_text", "body", "pid",
        "timed_out", "scope_violation", "verify_exit_code", "verify_cmd", "rollback_status",
        "cleanup_status", "review_decision_explicit",
    ):
        if extra_k in data:
            val = data[extra_k]
            norm[extra_k] = "" if (extra_k in _RECEIPT_TEXT_KEYS and isinstance(val, str) and not val.strip()) else val
    raw_id = str(data.get("receipt_id") or "").strip()
    if raw_id and raw_id != "unknown-receipt":
        norm["receipt_id"], norm["_anonymous_id"] = raw_id, False
    elif default_id and default_id != "unknown-receipt" and (
        from_disk or not re.fullmatch(r"explicit-\d+", default_id, flags=re.I)
    ):
        norm["receipt_id"], norm["_anonymous_id"] = default_id, False
    else:
        anon_hash = _anon_receipt_hex(data)
        norm["receipt_id"] = raw_id or default_id or f"anon-{anon_hash}"
        norm["_anonymous_id"], norm["_anon_key"] = True, f"anon:{anon_hash}"
    if (is_local or data.get("_local_body") is True) and _is_terminal_receipt(norm) and _has_receipt_body_text(norm):
        norm["_local_body"] = True
    return norm


def _has_receipt_body_text(d: dict[str, Any]) -> bool:
    return bool(_first_nonblank_receipt_text(d))


def _is_terminal_receipt(d: dict[str, Any]) -> bool:
    status = str(d.get("status") or "").strip().lower()
    verdict = str(d.get("verdict") or "").strip().lower()
    if status in _NON_TERMINAL_RECEIPT_TOKENS or verdict in _NON_TERMINAL_RECEIPT_TOKENS:
        return False
    if _receipt_alert_badges(d) or d.get("exit_code") is not None or verdict:
        return True
    return status in ("completed", "finished") and _has_receipt_body_text(d)


def _receipt_rank(d: dict[str, Any]) -> tuple[bool, int, bool, bool]:
    return (_is_terminal_receipt(d), len(_receipt_alert_badges(d)), d.get("exit_code") is not None, _has_receipt_body_text(d))


def _merge_same_id_receipts(prev: dict[str, Any], cur: dict[str, Any]) -> dict[str, Any]:
    """合并同一回执标识的多份记录；终态本机有效正文优先作主体，告警徽章与终态属性取并集。"""
    prev_term, cur_term = _is_terminal_receipt(prev), _is_terminal_receipt(cur)
    if prev_term and cur_term:
        prev_prio = (bool(prev.get("_local_body")) and _has_receipt_body_text(prev), _has_receipt_body_text(prev))
        cur_prio = (bool(cur.get("_local_body")) and _has_receipt_body_text(cur), _has_receipt_body_text(cur))
        if cur_prio != prev_prio:
            winner, other = (dict(cur), prev) if cur_prio > prev_prio else (dict(prev), cur)
        elif prev_prio[1]:
            winner, other = dict(prev), cur
        elif _receipt_rank(cur) > _receipt_rank(prev):
            winner, other = dict(cur), prev
        else:
            winner, other = dict(prev), cur
    elif _receipt_rank(cur) > _receipt_rank(prev):
        return dict(cur)
    else:
        return dict(prev)
    w_badges, o_badges = _receipt_alert_badges(winner), _receipt_alert_badges(other)
    w_verdict_u = str(winner.get("verdict") or "").strip().upper()
    o_verdict_u = str(other.get("verdict") or "").strip().upper()
    for tk in ("exit_code", "verify_exit_code", "verdict", "review_decision_token", "review_decision_explicit", "status"):
        if winner.get(tk) in (None, "") and other.get(tk) not in (None, ""):
            winner[tk] = other[tk]
    if "[COMPACTED]" in o_badges and "[COMPACTED]" not in w_badges:
        winner["compaction_detected"] = True
    if "REJECT" in o_badges and "REJECT" not in w_badges:
        winner["review_decision_token"] = "REJECT"
        if o_verdict_u in _REJECT_VERDICT_TOKENS and w_verdict_u not in _REJECT_VERDICT_TOKENS:
            if "COMPACT" in w_verdict_u:
                winner["compaction_detected"] = True
            winner["verdict"] = other["verdict"]
        w_sum = _first_nonblank_receipt_text(winner)
        o_sum = _first_nonblank_receipt_text(other)
        if o_sum and o_sum not in w_sum:
            winner["summary"] = f"{w_sum}；{o_sum}" if w_sum else o_sum
    return winner


def _extract_explicit_receipts(
    payload: dict[str, Any], extra: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]] | None:
    merged: list[dict[str, Any]] = []
    for src in (extra, payload.get("recent_subagent_receipts"), payload.get("recentSubagentReceipts")):
        if isinstance(src, list):
            merged.extend(r for r in src if isinstance(r, dict))
    return merged or None


def _git_head_commit_timestamp(base_cwd: Path) -> float | None:
    """只在工作树内查询 HEAD。无提交或探测失败时不启用时间过滤。"""
    try:
        git_root = next((p for p in (base_cwd, *base_cwd.parents) if core.win_fs_path(p / ".git").exists()), None)
        if git_root is None:
            return None
        git_env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
        git_env["GIT_CEILING_DIRECTORIES"] = str(git_root.parent)
        result = subprocess.run(
            ["git", "-c", f"safe.directory={git_root.as_posix()}", "--no-optional-locks", "log", "-1", "--format=%ct", "HEAD"],
            cwd=base_cwd, env=git_env,
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=1.5, check=True,
        )
        return float(int(result.stdout.strip()))
    except (OSError, ValueError, OverflowError, subprocess.SubprocessError):
        return None


def _session_start_timestamp(state: dict[str, Any]) -> float | None:
    value = state.get("session_started_at")
    if type(value) in (int, float) and 0 < value <= sys.float_info.max:
        return float(value)
    return None


def _receipt_timestamp(data: dict[str, Any], mtime: float) -> float:
    for key in ("timestamp", "finished_at_utc", "started_at_utc"):
        raw = data.get(key)
        if isinstance(raw, str) and raw.strip():
            try:
                ts = datetime.datetime.fromisoformat(raw.strip()).timestamp()
                return mtime if 0.0 <= mtime - ts < 1.0 else ts
            except (ValueError, OverflowError, OSError):
                continue
    return mtime


def load_recent_receipt_objects(
    cwd: Path, explicit_receipts: list[dict[str, Any]] | None = None, *, max_items: int = 8,
    min_timestamp: float | None = None, session_started_at: float | None = None,
    exclude_alert_keys: set[str] | frozenset[str] | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    """显式回执优先且不受时间过滤，合并后仍按 max_items 计限，孤儿流日志单独计限。"""
    results: list[dict[str, Any]] = []
    seen_idx_by_id: dict[str, int] = {}

    def _dedup_key(item: dict[str, Any]) -> str:
        return str(item["_anon_key"]) if (item.get("_anonymous_id") and item.get("_anon_key")) else os.path.normcase(str(item.get("receipt_id") or ""))

    if isinstance(explicit_receipts, list):
        for item in explicit_receipts:
            if not isinstance(item, dict):
                continue
            norm = _normalize_receipt_dict(item)
            rid_key = _dedup_key(norm)
            prev_idx = seen_idx_by_id.get(rid_key)
            if prev_idx is None:
                seen_idx_by_id[rid_key] = len(results)
                results.append(norm)
            else:
                results[prev_idx] = _merge_same_id_receipts(results[prev_idx], norm)

    base_cwd = core.strip_win_extended_drive(cwd).expanduser().absolute()

    def _stale(ts: float) -> bool:
        if session_started_at is not None and ts >= session_started_at:
            return False
        return min_timestamp is not None and ts < min_timestamp

    json_files: list[Path] = []
    stream_map: dict[str, tuple[str, Path]] = {}
    seen_paths: set[str] = set()
    stream_suffix = ".stream.jsonl"
    cand_dirs = [base_cwd / ".agents/subagent_receipts", base_cwd / "state/receipts", base_cwd / ".cae/cloud_status"]
    local_rdir = core.local_state_receipt_dir(base_cwd)
    if local_rdir is not None:
        cand_dirs.insert(0, local_rdir)

    for rdir in cand_dirs:
        fs_rdir = core.win_fs_path(rdir)
        if not (core.is_safe_local_path(rdir) and fs_rdir.is_dir()):
            continue
        try:
            for entry in fs_rdir.iterdir():
                clean_entry = core.strip_win_extended_drive(entry)
                if not (core.is_safe_local_path(clean_entry) and core.win_fs_path(clean_entry).is_file()):
                    continue
                low_name = clean_entry.name.lower()
                if low_name.endswith(".json"):
                    path_key = os.path.normcase(str(clean_entry))
                    if path_key not in seen_paths:
                        seen_paths.add(path_key)
                        json_files.append(clean_entry)
                elif low_name.endswith(stream_suffix):
                    base_raw = re.sub(r"^receipt_", "", clean_entry.name[: -len(stream_suffix)], flags=re.I)
                    base_key = os.path.normcase(base_raw)
                    if base_raw and base_key not in stream_map:
                        stream_map[base_key] = (base_raw, clean_entry)
        except OSError:
            continue

    def _safe_mtime_path(p: Path) -> float:
        try:
            return core.win_fs_path(p).stat().st_mtime
        except OSError:
            return 0.0

    def _json_priority(p: Path) -> tuple[bool, int, float, str]:
        ln = p.name.lower()
        rank = 4 if ln.endswith(".final.json") else (1 if ln.endswith((".running.json", "_started.json")) else (2 if ln.endswith("_finished.json") else 3))
        return (p.parent == local_rdir, rank, _safe_mtime_path(p), ln)

    disk_entries: list[tuple[int, bool, float, str, dict[str, Any]]] = []
    disk_idx_by_id: dict[str, int] = {}
    valid_json_bases, invalid_json_bases = set(), set()
    for fp in sorted(json_files, key=_json_priority, reverse=True):
        stem_clean = fp.name[:-5]
        for sfx in (".final", ".running", "_finished", "_started"):
            if stem_clean.lower().endswith(sfx):
                stem_clean = stem_clean[: -len(sfx)]
                break
        if stem_clean.lower().startswith("receipt_"):
            stem_clean = stem_clean[8:]
        base_key = os.path.normcase(stem_clean)
        try:
            data = json.loads(
                core.read_bounded_bytes(fp, 65536, allow_zero_nlink=core._is_cloud_sync_path(fp)).decode("utf-8-sig")
            )
        except (OSError, ValueError, RecursionError):
            invalid_json_bases.add(base_key)
            continue
        if not isinstance(data, dict):
            invalid_json_bases.add(base_key)
            continue
        valid_json_bases.add(base_key)
        cur_local, cur_mt = (fp.parent == local_rdir), _safe_mtime_path(fp)
        if min_timestamp is not None and _stale(_receipt_timestamp(data, cur_mt)):
            continue
        norm = _normalize_receipt_dict(data, default_id=stem_clean, from_disk=True, is_local=cur_local)
        rid_key = _dedup_key(norm)
        cur_tier = (2 if _receipt_alert_badges(norm) else 1) if _is_terminal_receipt(norm) else 0
        prev_d_idx = disk_idx_by_id.get(rid_key)
        if prev_d_idx is None:
            disk_idx_by_id[rid_key] = len(disk_entries)
            disk_entries.append((cur_tier, cur_local, cur_mt, stem_clean.lower(), norm))
        else:
            prev_tier, prev_local, prev_mt, prev_stem, prev_norm = disk_entries[prev_d_idx]
            merged_norm = _merge_same_id_receipts(prev_norm, norm)
            if cur_tier > prev_tier:
                eff_tier, eff_local, eff_mt, eff_stem = cur_tier, cur_local, cur_mt, stem_clean.lower()
            elif cur_tier < prev_tier:
                eff_tier, eff_local, eff_mt, eff_stem = prev_tier, prev_local, prev_mt, prev_stem
            else:
                eff_tier, eff_local, eff_mt, eff_stem = prev_tier, (prev_local or cur_local), max(prev_mt, cur_mt), prev_stem
            disk_entries[prev_d_idx] = (eff_tier, eff_local, eff_mt, eff_stem, merged_norm)

    def _disk_sort_key(kv: tuple[int, bool, float, str, dict[str, Any]]) -> tuple[bool, bool, bool, float, bool, str]:
        d_tier, d_local, d_mt, d_stem, data = kv
        has_alert = d_tier == 2
        unseen = has_alert
        if has_alert and exclude_alert_keys:
            badges = _receipt_alert_badges(data)
            summary = _clean_receipt_summary(data)
            unseen = _alert_item_key(data, badges, summary) not in exclude_alert_keys and any(
                _alert_item_key(data, [badge], summary) not in exclude_alert_keys for badge in badges
            )
        return (unseen, has_alert, d_local if has_alert else False, d_mt, d_local, d_stem)

    for _tier, _local, _mt, _stem, norm in sorted(disk_entries, key=_disk_sort_key, reverse=True):
        rid_key = _dedup_key(norm)
        prev_idx = seen_idx_by_id.get(rid_key)
        if prev_idx is None:
            if len(results) < max_items:
                seen_idx_by_id[rid_key] = len(results)
                results.append(norm)
        else:
            results[prev_idx] = _merge_same_id_receipts(results[prev_idx], norm)

    orphan_lines: list[tuple[float, str, str]] = []
    for base_key, (base_raw, sfp) in stream_map.items():
        mtime = _safe_mtime_path(sfp)
        if base_key in valid_json_bases or _stale(mtime):
            continue
        m_stem = _RECEIPT_STEM_RE.match(base_raw)
        target, rid = (m_stem.group(1), m_stem.group(2)) if m_stem else ("subagent", base_raw)
        reason = "回执超限或损坏，回退流日志" if base_key in invalid_json_bases else "中断无终态回执"
        orphan_lines.append((mtime, base_key, f"- [{target}] {rid} ({reason}): 流日志 {sfp.name}"))
    orphan_lines.sort(key=lambda kv: (kv[0], kv[1]), reverse=True)
    return results[:max_items], [ln for _mt, _base_key, ln in orphan_lines[:max_items]]


def _alert_item_key(data: dict[str, Any], badges: list[str], clean_sum: str = "") -> str:
    rid = str(data.get("receipt_id") or "").strip()
    if not data.get("_anonymous_id") and rid and rid != "unknown-receipt":
        raw = f"id:{os.path.normcase(rid)}\x1f{','.join(badges)}\x1f{data.get('exit_code')}"
        return hashlib.sha256(raw.encode("utf-8", errors="replace")).hexdigest()[:16]
    return _anon_receipt_hex(data, badges, clean_sum)


def _short_receipt_id(rid: str) -> str:
    return f"{rid[:28]}…{rid[-15:]}" if len(rid) > 48 else rid


def _normalize_alerted_keys(raw: Any, extra: Iterable[str] = ()) -> list[str]:
    merged: dict[str, None] = {}
    if isinstance(raw, list):
        for item in raw:
            if type(item) is str and _HEX16_RE.fullmatch(item):
                merged[item] = None
    for item in extra:
        if type(item) is str and _HEX16_RE.fullmatch(item):
            merged.pop(item, None)
            merged[item] = None
    return list(merged)[-_MAX_ALERTED_KEYS:]


def build_top_receipt_alert(
    receipts: list[dict[str, Any]], max_chars: int = 900, *,
    _shown: set[int] | None = None, _alert_keys: list[str] | None = None,
    _exclude_keys: set[str] | frozenset[str] | None = None,
) -> str:
    """对存在有损压缩或 REJECT 的子代理回执生成置顶醒目告警块，声明磁盘原文件优先级高于自动压缩摘要。"""
    if not receipts or max_chars <= 0:
        return ""
    seen_batch_keys: set[str] = set()
    alert_items: list[tuple[int, str, str, list[str], list[str], str, str, str]] = []
    for index, data in enumerate(receipts):
        if not isinstance(data, dict) or not _is_terminal_receipt(data) or not (badges := _receipt_alert_badges(data)):
            continue
        clean_sum = _clean_receipt_summary(data)
        ikey = _alert_item_key(data, badges, clean_sum)
        rem_badges = (
            [b for b in badges if _alert_item_key(data, [b], clean_sum) not in _exclude_keys]
            if _exclude_keys
            else badges
        )
        if ikey in seen_batch_keys or (_exclude_keys and (ikey in _exclude_keys or not rem_badges)):
            continue
        seen_batch_keys.add(ikey)
        rid = mask_sensitive_user_text(str(data.get("receipt_id") or "").strip() or "unknown-receipt")
        code = data.get("exit_code")
        code_sfx = f" | exit_code={code}" if type(code) is int else ""
        alert_items.append((index, ikey, rid, badges, rem_badges, " / ".join(badges) + code_sfx, clean_sum, code_sfx))
    if not alert_items:
        return ""

    header = (
        f"{RECEIPT_ALERT_MARKER}\n"
        "### 【置顶告警：子代理有损压缩与审查否决回执】\n"
        "磁盘原文件（含 `.cae/project_anchors.md`、源码与原始回执 JSON）优先级高于自动压缩摘要；"
        "严禁采信有损压缩降级结论或忽略以下否决项："
    )
    if len(header) >= max_chars:
        return ""

    room = max_chars - len(header)
    per_item_cap = max(80, (room // min(len(alert_items), 8)) - 32)
    lines, used, added = [header], len(header), 0
    for index, ikey, rid, badges, rem_badges, badge_str, clean_sum, code_sfx in alert_items:
        if added >= 8:
            break
        rid_disp = _short_receipt_id(rid)
        prefix = f"- `{rid_disp}` [{badge_str}]: "
        avail = min(per_item_cap, max_chars - used - len(prefix) - 1)
        use_key = ikey
        if avail < 12:
            short_line = f"- `{rid_disp}` [{badge_str}]"
            if used + len(short_line) + 1 > max_chars and len(rem_badges) < len(badges):
                short_line = f"- `{rid_disp}` [{' / '.join(rem_badges)}{code_sfx}]"
                use_key = _alert_item_key(receipts[index], rem_badges, clean_sum)
            if used + len(short_line) + 1 > max_chars:
                continue
            lines.append(short_line)
        else:
            lines.append(prefix + _tail_clip(clean_sum, avail))
        if _shown is not None:
            _shown.add(index)
        if _alert_keys is not None:
            _alert_keys.append(use_key)
        used += len(lines[-1]) + 1
        added += 1

    if len(lines) == 1 and room >= 20:
        index, ikey, rid, badges, rem_badges, _badge_str, clean_sum, code_sfx = alert_items[0]
        rem_key = ikey if len(rem_badges) == len(badges) else _alert_item_key(receipts[index], rem_badges, clean_sum)
        rem_badge_str = " / ".join(rem_badges) + code_sfx
        line_cap = max_chars - used - 1
        for b_lbl in (rem_badge_str, " / ".join(rem_badges), "REJECT" if "REJECT" in rem_badges else "COMPACT"):
            rid_cap = line_cap - 7 - len(b_lbl)
            if rid_cap >= min(len(rid), 5):
                rid_short = rid if len(rid) <= rid_cap else f"{rid[:max(4, rid_cap - 1)]}…"
                compact_line = f"- `{rid_short}` [{b_lbl}]"
                if used + len(compact_line) + 1 <= max_chars:
                    lines.append(compact_line)
                    if _shown is not None:
                        _shown.add(index)
                    if _alert_keys is not None:
                        shown_badges = ["REJECT"] if b_lbl == "REJECT" else (["[COMPACTED]"] if b_lbl == "COMPACT" else rem_badges)
                        _alert_keys.append(rem_key if shown_badges == rem_badges else _alert_item_key(receipts[index], shown_badges, clean_sum))
                    break
    return "\n".join(lines) if len(lines) > 1 else ""


def _resolve_session_file(path: Path, *, _status: dict[str, Any] | None = None) -> Path | None:
    """用 lstat 严格区分路径缺失、符号链接与瞬态读写错误，在 Windows 大小写冲突时派生独立哈希文件。"""
    def _fail() -> None:
        if _status is not None:
            _status["read_failed"] = True
        return None

    if not core.is_safe_path_string(path):
        return _fail()
    try:
        target = core.strip_win_extended_drive(Path(path)).expanduser().absolute()
    except (OSError, RuntimeError, ValueError):
        return _fail()
    if not core.is_safe_path_string(target) or ".." in target.parts:
        return _fail()

    parent_exists = True
    for anc in reversed(target.parents):
        try:
            st_anc = core.win_fs_path(anc).lstat()
        except OSError as exc:
            if transcript._is_missing_path_error(exc):
                parent_exists = False
                break
            return _fail()
        if transcript._is_unsafe_link_or_reparse_stat(st_anc) or not stat.S_ISDIR(st_anc.st_mode):
            return _fail()
    if not parent_exists:
        return target

    separate = target.with_name("~" + hashlib.sha256(target.name.encode()).hexdigest() + target.suffix)
    for sep_cand in (separate, Path(f"{separate}.pending")):
        try:
            st_sep: os.stat_result | None = core.win_fs_path(sep_cand).lstat()
        except OSError as exc:
            if not transcript._is_missing_path_error(exc):
                return _fail()
            st_sep = None
        if st_sep is not None:
            if transcript._is_unsafe_link_or_reparse_stat(st_sep) or not stat.S_ISREG(st_sep.st_mode):
                return _fail()
            return separate

    fs = core.win_fs_path(target)
    try:
        st_cur: os.stat_result | None = fs.lstat()
    except OSError as exc:
        if not transcript._is_missing_path_error(exc):
            return _fail()
        st_cur = None
    if st_cur is not None:
        if transcript._is_unsafe_link_or_reparse_stat(st_cur) or not stat.S_ISREG(st_cur.st_mode):
            return _fail()
        try:
            real_name = fs.resolve(strict=True).name
        except OSError:
            return _fail()
        return separate if real_name != target.name else target

    pend_target = Path(f"{target}.pending")
    fs_pend = core.win_fs_path(pend_target)
    try:
        st_pend = fs_pend.lstat()
    except OSError as exc:
        return target if transcript._is_missing_path_error(exc) else _fail()
    if transcript._is_unsafe_link_or_reparse_stat(st_pend) or not stat.S_ISREG(st_pend.st_mode):
        return _fail()
    try:
        real_pend = fs_pend.resolve(strict=True).name
    except OSError:
        return _fail()
    return separate if real_pend != pend_target.name else target


def _session_file(path: Path) -> Path:
    return _resolve_session_file(path) or path


def _session_lock_stem(raw_key: str) -> str:
    return os.path.normcase(raw_key).casefold()


def _user_words_file(state_dir: Path, session_id: str) -> Path:
    return _session_file(state_dir / "user-words" / f"{session_id}.jsonl")


def _resolve_user_words_file(state_dir: Path, session_id: str, *, _status: dict[str, Any] | None = None) -> Path | None:
    return _resolve_session_file(state_dir / "user-words" / f"{session_id}.jsonl", _status=_status)


def _user_words_lock_file(state_dir: Path, session_id: str) -> Path:
    return state_dir / "user-words" / f".{_session_lock_stem(session_id)}.lock"


def _phase_anchor_file(state_dir: Path, sid: str) -> Path:
    return _session_file(state_dir / "phase_anchor" / f"{transcript.safe_session_key(sid)}.json")


def _resolve_phase_anchor_file(state_dir: Path, sid: str, *, _status: dict[str, Any] | None = None) -> Path | None:
    return _resolve_session_file(state_dir / "phase_anchor" / f"{transcript.safe_session_key(sid)}.json", _status=_status)


def _phase_anchor_lock_file(state_dir: Path, sid: str) -> Path:
    return state_dir / "phase_anchor" / f".{_session_lock_stem(transcript.safe_session_key(sid))}.lock"


@contextlib.contextmanager
def phase_anchor_lock(state_dir: Path, sid: str, *, timeout_sec: float = 1.5) -> Iterator[None]:
    """按 session_id 严格隔离保护会话状态与原话读改写临界区，支持同线程重入并防止跨进程并发覆盖。"""
    if not sid:
        yield
        return
    lock_file = _phase_anchor_lock_file(state_dir, sid)
    lock_key = os.path.normcase(str(core.strip_win_extended_drive(lock_file).expanduser().absolute())).casefold()
    with _PHASE_THREAD_LOCKS_GUARD:
        tlock = _PHASE_THREAD_LOCKS.get(lock_key)
        if tlock is None:
            tlock = threading.RLock()
            _PHASE_THREAD_LOCKS[lock_key] = tlock
    acquired = tlock.acquire(timeout=timeout_sec) if timeout_sec > 0 else tlock.acquire(blocking=False)
    if not acquired:
        raise TimeoutError(f"获取会话线程锁超时: {sid}")
    try:
        held: set[str] | None = getattr(_HELD_PHASE_LOCKS, "keys", None)
        if held is None:
            held = set()
            _HELD_PHASE_LOCKS.keys = held
        if lock_key in held:
            yield
            return
        with contextlib.ExitStack() as stack:
            stack.enter_context(core.advisory_file_lock(lock_file, timeout_sec=timeout_sec, dir_mode=0o700))
            held.add(lock_key)
            try:
                yield
            finally:
                held.discard(lock_key)
    finally:
        tlock.release()


def _load_phase_anchor_state_with_status(state_dir: Path, sid: str) -> tuple[dict[str, Any], bool]:
    """读取会话状态并区分首次未创建（state_ok=True）与已存在但读取或解析失败（state_ok=False）。"""
    default: dict[str, Any] = {
        "session_id": sid, "last_checkpoint_step": -1, "compaction_count": 0, "anchors_injected": False,
        "alerted_receipt_keys": [], "saturation_advisory_emitted": False, "last_health_advisory_compaction": 0,
        "last_recorded_prompt_digest": "", "last_recorded_turn_key": "", "committed_uw_sha256": "", "cursor": None,
    }
    if not sid:
        return default, True
    path = _resolve_phase_anchor_file(state_dir, sid)
    if path is None:
        return default, False
    fs_path = core.win_fs_path(path)
    try:
        st_l = fs_path.lstat()
    except OSError as exc:
        return (default, True) if transcript._is_missing_path_error(exc) else (default, False)
    if transcript._is_unsafe_link_or_reparse_stat(st_l) or not stat.S_ISREG(st_l.st_mode) or st_l.st_nlink != 1:
        return default, False
    try:
        saved = json.loads(core.read_bounded_bytes(path, _PHASE_STATE_BYTES).decode("utf-8-sig"))
    except (OSError, ValueError, RecursionError):
        return default, False
    if not isinstance(saved, dict):
        return default, False
    saved_sid = saved.get("session_id")
    if isinstance(saved_sid, str) and saved_sid and saved_sid != sid:
        return default, False
    if "committed_uw_sha256" in saved:
        raw_sha_val = saved["committed_uw_sha256"]
        if type(raw_sha_val) is not str or not _SHA256_RE.fullmatch(raw_sha_val):
            return default, False
    cleaned_saved: dict[str, Any] = {}
    for field, initial in default.items():
        val = saved.get(field, initial)
        cleaned_saved[field] = initial if (initial is not None and type(val) is not type(initial)) else val
    cleaned_saved["session_id"] = sid
    if (started := _session_start_timestamp(saved)) is not None:
        cleaned_saved["session_started_at"] = started
    cleaned_saved["alerted_receipt_keys"] = _normalize_alerted_keys(saved.get("alerted_receipt_keys"))
    cleaned_saved["committed_uw_sha256"] = saved["committed_uw_sha256"] if "committed_uw_sha256" in saved else ""
    cursor = saved.get("cursor")
    cleaned_saved["cursor"] = None
    if (
        isinstance(cursor, dict)
        and transcript._valid_cursor_counts(cursor)
        and ("seen_trimmed" not in cursor or type(cursor["seen_trimmed"]) is bool)
        and all(type(cursor[key]) is expected for key, expected in _CURSOR_SCHEMA_TYPES.items() if key in cursor)
    ):
        cleaned_saved["cursor"] = cursor
    return cleaned_saved, True


def load_phase_anchor_state(state_dir: Path, sid: str) -> dict[str, Any]:
    return _load_phase_anchor_state_with_status(state_dir, sid)[0]


def save_phase_anchor_state(state_dir: Path, sid: str, state: dict[str, Any]) -> bool:
    if not sid:
        return False
    try:
        with phase_anchor_lock(state_dir, sid):
            target = _resolve_phase_anchor_file(state_dir, sid)
            if target is None:
                return False
            raw_sha_in = state.get("committed_uw_sha256")
            if raw_sha_in not in (None, "") and (type(raw_sha_in) is not str or not _SHA256_RE.fullmatch(raw_sha_in)):
                return False
            committed_sha = raw_sha_in if type(raw_sha_in) is str and raw_sha_in else ""
            payload_state: dict[str, Any] = {
                "session_id": sid,
                "last_checkpoint_step": int(state.get("last_checkpoint_step", -1)),
                "compaction_count": int(state.get("compaction_count", 0)),
                "anchors_injected": bool(state.get("anchors_injected", False)),
                "alerted_receipt_keys": _normalize_alerted_keys(state.get("alerted_receipt_keys")),
                "saturation_advisory_emitted": bool(state.get("saturation_advisory_emitted", False)),
                "last_health_advisory_compaction": int(state.get("last_health_advisory_compaction", 0)),
                "last_recorded_prompt_digest": str(state.get("last_recorded_prompt_digest") or ""),
                "last_recorded_turn_key": str(state.get("last_recorded_turn_key") or ""),
                **({"committed_uw_sha256": committed_sha} if committed_sha else {}),
                "cursor": state.get("cursor"),
            }
            if (started := _session_start_timestamp(state)) is not None:
                payload_state["session_started_at"] = started

            def encode(data: dict[str, Any]) -> bytes:
                return core.sanitize_surrogates(json.dumps(data, ensure_ascii=False, separators=(",", ":"))).encode("utf-8")

            raw = encode(payload_state)
            cursor = payload_state["cursor"]
            if len(raw) > _PHASE_STATE_BYTES and isinstance(cursor, dict):
                recent = cursor.get("seen_user_step_keys")
                while len(raw) > _PHASE_STATE_BYTES and isinstance(recent, list) and recent:
                    recent = recent[(len(recent) + 1) // 2:]
                    payload_state["cursor"] = {**cursor, "seen_user_step_keys": recent, "seen_trimmed": True}
                    raw = encode(payload_state)
            if len(raw) > _PHASE_STATE_BYTES:
                raw = encode({**payload_state, "cursor": None})
            if len(raw) <= _PHASE_STATE_BYTES:
                core.atomic_write_bytes(target, raw, reject_hardlink=True, dir_mode=0o700)
                return True
    except (TimeoutError, OSError, ValueError, RecursionError):
        pass
    return False


_MIN_SQLITE_EPOCH_SEC = -62_135_596_800.0
_MAX_SQLITE_EPOCH_SEC = 253_402_300_800.0


def _norm_epoch_sec(fv: float, *, is_ms: bool = False) -> float:
    if is_ms:
        return fv / 1000.0
    return fv / 1e6 if abs(fv) >= 1e14 else (fv / 1e3 if abs(fv) >= 1e11 else fv)


def _valid_epoch_sec(sec: float) -> bool:
    return math.isfinite(sec) and _MIN_SQLITE_EPOCH_SEC <= sec < _MAX_SQLITE_EPOCH_SEC


def _parse_sqlite_ts_cell(val: Any, col: str = "") -> tuple[float, str] | None:
    if val is None or isinstance(val, bool):
        return None
    is_ms = col.lower().endswith("_ms")
    if isinstance(val, (int, float)):
        if type(val) is int and val.bit_length() > 1024:
            return None
        try:
            fv = float(val)
        except OverflowError:
            return None
        if not math.isfinite(fv) or not _valid_epoch_sec(sec := _norm_epoch_sec(fv, is_ms=is_ms)):
            return None
        disp = "0" if (val == 0 and type(val) is int) else ("0.0" if val == 0 else str(val))
        return (sec, disp)
    if isinstance(val, str) and (s := val.strip()):
        try:
            fv = float(s)
        except OverflowError:
            return None
        except ValueError:
            pass
        else:
            return (sec, s) if (math.isfinite(fv) and _valid_epoch_sec(sec := _norm_epoch_sec(fv, is_ms=is_ms))) else None
        with contextlib.suppress(ValueError, OverflowError):
            dt = datetime.datetime.fromisoformat(s.replace("Z", "+00:00"))
            fv = (dt if dt.tzinfo else dt.replace(tzinfo=datetime.timezone.utc)).timestamp()
            if _valid_epoch_sec(fv):
                return (fv, s)
    return None


def _sqlite_ts_sort_key(rec: dict[str, Any], parsed: dict[str, Any]) -> tuple[int, float]:
    for src in (rec, parsed):
        if isinstance(src, dict):
            for col in ("created_at_ms", "timestamp", "created_at"):
                if (hit := _parse_sqlite_ts_cell(src.get(col), col)) is not None:
                    return (0, hit[0])
    return (2, 0.0)


def _sql_norm_ts_expr(expr: str, *, is_ms: bool = False, json_guard: str = "") -> str:
    t = f"trim({expr})"
    u = f"(CASE WHEN {t} GLOB '+[0-9.]*' THEN substr({t}, 2) ELSE {t} END)"
    s = f"(CASE WHEN substr({u}, 1, 1) = '-' THEN '-' ELSE '' END)"
    b = f"(CASE WHEN substr({u}, 1, 1) = '-' THEN substr({u}, 2) ELSE {u} END)"
    z = f"ltrim({b}, '0')"
    n = f"(CASE WHEN {b} GLOB '[0-9.]*' THEN (CASE WHEN {z} = '' OR substr({z}, 1, 1) IN ('.', 'e', 'E') THEN '0' || {z} ELSE {z} END) ELSE 'x' END)"
    j = f"({s} || replace(replace(CASE WHEN substr({n}, -1) = '.' THEN {n} || '0' ELSE {n} END, '.e', '.0e'), '.E', '.0E'))"
    g = f"{json_guard} AND " if json_guard else ""
    fv = f"CAST({expr} AS REAL)"
    afv = f"abs({fv})"
    scaled = (
        f"({fv} / 1000.0)"
        if is_ms
        else f"(CASE WHEN {afv} >= 1e14 THEN {fv} / 1e6 WHEN {afv} >= 1e11 THEN {fv} / 1e3 ELSE {fv} END)"
    )
    iso = f"unixepoch(upper({t}), 'subsec')"
    return (
        f"(CASE "
        f"WHEN {g}((typeof({expr}) IN ('integer', 'real') AND {afv} <= 1.7976931348623157e308) "
        f"OR (typeof({expr}) = 'text' AND {t} NOT GLOB '*[^0-9.eE+-]*' AND {b} GLOB '*[0-9]*' "
        f"AND json_valid({j}) AND json_type({j}) IN ('integer', 'real') AND {afv} <= 1.7976931348623157e308)) "
        f"THEN (CASE WHEN {scaled} >= {_MIN_SQLITE_EPOCH_SEC} AND {scaled} < {_MAX_SQLITE_EPOCH_SEC} THEN {scaled} END) "
        f"WHEN {g}typeof({expr}) = 'text' AND {t} GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]*' "
        f"THEN (CASE WHEN {iso} >= {_MIN_SQLITE_EPOCH_SEC} AND {iso} < {_MAX_SQLITE_EPOCH_SEC} THEN {iso} END) "
        f"END)"
    )


def _sql_json_obj_hidden_expr(q_ij: str, path: str) -> str:
    truthy_keys = (
        "isMeta", "is_meta", "isSidechain", "is_sidechain", "isCompactSummary", "is_compact_summary",
        "hidden", "is_hidden", "isHidden", "agent_id", "agentId", "parentConversationId", "workflowId", "swarmId",
    )
    checks = [
        f"(json_type({q_ij}, '{path}.{k}') = 'true' "
        f"OR (json_type({q_ij}, '{path}.{k}') IN ('integer', 'real') AND json_extract({q_ij}, '{path}.{k}') != 0) "
        f"OR (json_type({q_ij}, '{path}.{k}') = 'text' AND json_extract({q_ij}, '{path}.{k}') != '') "
        f"OR (json_type({q_ij}, '{path}.{k}') IN ('array', 'object') AND json_extract({q_ij}, '{path}.{k}') NOT IN ('[]', '{{}}')))"
        for k in truthy_keys
    ]
    checks.extend((
        f"(json_type({q_ij}, '{path}.source') = 'object' AND json_type({q_ij}, '{path}.source.subagent') NOT IN ('null', 'false') AND json_extract({q_ij}, '{path}.source.subagent') != '')",
        f"(json_type({q_ij}, '{path}.visible') = 'false' OR lower(trim(CAST(json_extract({q_ij}, '{path}.visible') AS TEXT))) IN ('0', 'false', 'off', 'no'))",
        f"(lower(trim(CAST(json_extract({q_ij}, '{path}.visibility') AS TEXT))) IN ('hidden', 'internal', 'private'))",
        f"(lower(trim(CAST(json_extract({q_ij}, '{path}.channel') AS TEXT))) IN ('analysis', 'thinking', 'reasoning', 'internal'))",
        f"(json_type({q_ij}, '{path}.thought') = 'true' OR lower(trim(CAST(json_extract({q_ij}, '{path}.thought') AS TEXT))) IN ('true', '1'))",
    ))
    return "(" + " OR ".join(checks) + ")"


def _sql_json_tree_hidden_expr(q_ij: str, root: str) -> str:
    meta = f"{root}.metadata"
    pass_k = "internal_chat_message_metadata_passthrough"
    parts = [
        _sql_json_obj_hidden_expr(q_ij, root),
        f"(CASE WHEN json_type({q_ij}, '{meta}') = 'object' THEN ("
        f"{_sql_json_obj_hidden_expr(q_ij, meta)} OR "
        f"(CASE WHEN json_type({q_ij}, '{meta}.{pass_k}') = 'object' THEN {_sql_json_obj_hidden_expr(q_ij, f'{meta}.{pass_k}')} ELSE 0 END)"
        f") ELSE 0 END)",
        f"(CASE WHEN json_type({q_ij}, '{root}.{pass_k}') = 'object' THEN {_sql_json_obj_hidden_expr(q_ij, f'{root}.{pass_k}')} ELSE 0 END)",
    ]
    return "(" + " OR ".join(parts) + ")"


_SQLITE_BREAK_KINDS = frozenset({
    "assistant", "agent", "model", "tool", "tool_call", "tool_result", "tool_response",
    "agentmessage", "agent_message", "agentreasoning", "agent_reasoning",
    "commandexecution", "command_execution", "mcptoolcall", "mcp_tool_call",
    "filechange", "file_change", "websearch", "web_search", "subagentactivity",
    "function_call", "function_call_output", "custom_tool_call", "custom_tool_call_output",
    "local_shell_call", "local_shell_call_output",
})
_SQLITE_BREAK_KINDS_SQL = ", ".join(f"'{k}'" for k in sorted(_SQLITE_BREAK_KINDS))


def _sql_thread_item_aux_expr(
    cols: set[str], base_sid: str, *, is_thread_items: bool = True, isu_sql: str = "0", excluded_sql: str = "",
) -> str:
    terms: list[str] = []
    if is_thread_items:
        q_it = core.quote_sqlite_ident("item_type")
        terms.append(
            f"({q_it} IS NULL OR ({q_it} != 'userMessage' AND lower(trim(CAST({q_it} AS TEXT))) IN "
            f"('', 'usermessage', 'user_message', 'user_input', 'user', 'human', 'checkpoint', 'cortex_step_type_checkpoint', 'system_message', 'cortex_step_type_system_message')))"
        )
    for col in (
        "isMeta", "is_meta", "isSidechain", "is_sidechain", "isCompactSummary", "is_compact_summary",
        "hidden", "is_hidden", "isHidden", "agent_id", "agentId", "parentConversationId", "workflowId", "swarmId",
    ):
        if col in cols:
            qc = core.quote_sqlite_ident(col)
            terms.append(f"((typeof({qc}) IN ('integer', 'real') AND {qc} != 0) OR (typeof({qc}) = 'text' AND {qc} != '') OR (typeof({qc}) = 'blob' AND length({qc}) > 0))")
    if "visible" in cols:
        qc = core.quote_sqlite_ident("visible")
        terms.append(f"(lower(trim(CAST({qc} AS TEXT))) IN ('0', 'false', 'off', 'no'))")
    if "visibility" in cols:
        qc = core.quote_sqlite_ident("visibility")
        terms.append(f"(lower(trim(CAST({qc} AS TEXT))) IN ('hidden', 'internal', 'private'))")
    if "channel" in cols:
        qc = core.quote_sqlite_ident("channel")
        terms.append(f"(lower(trim(CAST({qc} AS TEXT))) IN ('analysis', 'thinking', 'reasoning', 'internal'))")
    if "thought" in cols:
        qc = core.quote_sqlite_ident("thought")
        terms.append(f"(lower(trim(CAST({qc} AS TEXT))) IN ('true', '1'))")
    for col in ("role", "sender", "type", "item_type"):
        if col in cols:
            qc = core.quote_sqlite_ident(col)
            terms.append(f"(lower(trim(CAST({qc} AS TEXT))) IN ('checkpoint', 'cortex_step_type_checkpoint', 'system_message', 'cortex_step_type_system_message'))")
            if col in ("type", "item_type"):
                terms.append(f"(lower(trim(CAST({qc} AS TEXT))) LIKE 'api-request%')")
    if "item_json" in cols:
        q_ij = core.quote_sqlite_ident("item_json")
        j_parts = [
            _sql_json_tree_hidden_expr(q_ij, "$"),
            f"(lower(trim(CAST(json_extract({q_ij}, '$.type') AS TEXT))) IN ('checkpoint', 'cortex_step_type_checkpoint', 'system_message', 'cortex_step_type_system_message'))",
            f"(lower(trim(CAST(json_extract({q_ij}, '$.type') AS TEXT))) LIKE 'api-request%')",
        ]
        for sub in ("payload", "message", "userInput", "plannerResponse"):
            j_parts.append(f"(CASE WHEN json_type({q_ij}, '$.{sub}') = 'object' THEN {_sql_json_tree_hidden_expr(q_ij, f'$.{sub}')} ELSE 0 END)")
        q_base = base_sid.replace("'", "''")
        for sk in ("thread_id", "session_id", "conversation_id", "threadId", "sessionId", "conversationId"):
            jv = f"json_extract({q_ij}, '$.{sk}')"
            jt = f"json_type({q_ij}, '$.{sk}')"
            j_parts.append(
                f"({jt} != 'null' AND ({jt} != 'text' OR (trim({jv}) != {jv}) OR "
                f"({jv} != '' AND {jv} != '{q_base}' AND substr({jv}, 1, {len(base_sid) + 1}) != '{q_base}_')))"
            )
        j_valid = f"(json_valid({q_ij}) AND json_type({q_ij}) = 'object')"
        invalid_fb = f"COALESCE({core.quote_sqlite_ident('item_type')} = 'userMessage', 0)" if is_thread_items else f"({q_ij} IS NOT NULL AND ({isu_sql}))"
        terms.append(f"(CASE WHEN {j_valid} THEN ({' OR '.join(j_parts)}) ELSE {invalid_fb} END)")
    if not is_thread_items:
        if excluded_sql:
            orig_checks = []
            for oc in ("source", "author", "type", "sender"):
                if oc in cols:
                    qoc = core.quote_sqlite_ident(oc)
                    low_oc = f"lower(trim(CAST({qoc} AS TEXT)))"
                    norm_oc = f"(CASE WHEN substr({low_oc}, 1, 17) = 'cortex_step_type_' THEN substr({low_oc}, 18) ELSE {low_oc} END)"
                    orig_checks.append(f"({qoc} IS NOT NULL AND {norm_oc} IN ({excluded_sql}))")
            if orig_checks:
                terms.append(f"(({isu_sql}) AND ({' OR '.join(orig_checks)}))")
        kind_cols = [c for c in ("role", "sender", "type", "item_type") if c in cols]
        any_break = (
            "(" + " OR ".join(f"(lower(trim(CAST({core.quote_sqlite_ident(c)} AS TEXT))) IN ({_SQLITE_BREAK_KINDS_SQL}))" for c in kind_cols) + ")"
            if kind_cols
            else "0"
        )
        has_jobj = (
            f"({core.quote_sqlite_ident('item_json')} IS NOT NULL AND json_valid({core.quote_sqlite_ident('item_json')}) AND json_type({core.quote_sqlite_ident('item_json')}) = 'object')"
            if "item_json" in cols
            else "0"
        )
        terms.append(f"(NOT ({isu_sql}) AND NOT {has_jobj} AND NOT {any_break})")
    return f"(CASE WHEN {' OR '.join(terms)} THEN 1 ELSE 0 END)" if terms else "0"


def _sql_table_window_exprs(tr: Any, table: str, cols: set[str], base_sid: str) -> tuple[bool, str, str]:
    if table == "thread_items" and "item_type" in cols:
        isu_sql = f"COALESCE({core.quote_sqlite_ident('item_type')} = 'userMessage', 0)"
        return True, isu_sql, _sql_thread_item_aux_expr(cols, base_sid)
    excl_sql = ", ".join("'" + tok.replace("'", "''") + "'" for tok in sorted(tr._EXCLUDED_ORIGIN_TOKENS))
    if table == "messages" and cols.intersection({"role", "sender", "item_json"}):
        if "role" in cols and "sender" in cols:
            qr, qs = core.quote_sqlite_ident("role"), core.quote_sqlite_ident("sender")
            eff_r = f"(CASE WHEN {qr} IS NOT NULL AND trim(CAST({qr} AS TEXT)) != '' THEN {qr} ELSE {qs} END)"
            role_u = f"(lower(trim(CAST({eff_r} AS TEXT))) IN ('user', 'human'))"
        elif "role" in cols or "sender" in cols:
            qrc = core.quote_sqlite_ident("role" if "role" in cols else "sender")
            role_u = f"(lower(trim(CAST({qrc} AS TEXT))) IN ('user', 'human'))"
        else:
            role_u = "0"
        if "item_json" in cols:
            q_ij = core.quote_sqlite_ident("item_json")
            j_obj = f"({q_ij} IS NOT NULL AND json_valid({q_ij}) AND json_type({q_ij}) = 'object')"
            j_u = (
                f"(lower(trim(CAST(COALESCE("
                f"json_extract({q_ij}, '$.role'), json_extract({q_ij}, '$.message.role'), "
                f"json_extract({q_ij}, '$.payload.role'), json_extract({q_ij}, '$.type'), "
                f"json_extract({q_ij}, '$.payload.type')) AS TEXT))) IN "
                f"('user', 'human', 'usermessage', 'user_message', 'user_input', 'cortex_step_type_user_input'))"
            )
            role_ok = (
                f"({core.quote_sqlite_ident('role')} IS NULL OR lower(trim(CAST({core.quote_sqlite_ident('role')} AS TEXT))) IN ('', 'user', 'human'))"
                if "role" in cols
                else "1"
            )
            isu_sql = f"(CASE WHEN {q_ij} IS NOT NULL THEN (CASE WHEN {j_obj} AND {role_ok} AND ({role_u} OR {j_u}) THEN 1 ELSE 0 END) ELSE COALESCE({role_u}, 0) END)"
        else:
            isu_sql = f"COALESCE({role_u}, 0)"
        return True, isu_sql, _sql_thread_item_aux_expr(cols, base_sid, is_thread_items=False, isu_sql=isu_sql, excluded_sql=excl_sql)
    if table in ("user_prompts", "prompts"):
        return False, "1", _sql_thread_item_aux_expr(cols, base_sid, is_thread_items=False, isu_sql="1", excluded_sql=excl_sql)
    return False, "0", "0"


def _sql_row_ts_expr(cols: set[str]) -> str:
    parts = [
        _sql_norm_ts_expr(core.quote_sqlite_ident(col), is_ms=(col == "created_at_ms"))
        for col in ("created_at_ms", "timestamp", "created_at")
        if col in cols
    ]
    if "item_json" in cols:
        q_ij = core.quote_sqlite_ident("item_json")
        for jcol in ("created_at_ms", "timestamp", "created_at"):
            jg = f"json_valid({q_ij}) AND json_type({q_ij}) = 'object' AND json_type({q_ij}, '$.{jcol}') IN ('integer', 'real', 'text')"
            parts.append(_sql_norm_ts_expr(f"json_extract({q_ij}, '$.{jcol}')", is_ms=(jcol == "created_at_ms"), json_guard=jg))
    return f"COALESCE({', '.join(parts)})" if len(parts) > 1 else (parts[0] if parts else "")


def _query_codex_sqlite_words(tr: Any, session_id: str, codex_home: Path | None = None) -> list[dict[str, Any]]:
    if not tr.valid_session_id(session_id):
        return []
    import sqlite3

    home = core.strip_win_extended_drive(codex_home or Path(os.environ.get("CODEX_HOME") or (Path.home() / ".codex"))).expanduser().absolute()
    if not (core.is_safe_local_path(home) and core.win_fs_path(home).is_dir()):
        return []

    base_sid = tr._codex_base_sid(session_id)
    extra_epochs: list[str] = list(tr._find_codex_rollout_files(base_sid, home)[1])
    state_dbs = tr._discover_codex_db_files(home, "state")
    for st_db in state_dbs:
        try:
            with tr._open_codex_sqlite_readonly(st_db) as (sconn, _oversize):
                if "threads" in {r[1] for r in sconn.execute("PRAGMA table_list") if r[0] == "main" and r[2] == "table"}:
                    info = list(sconn.execute('PRAGMA table_info("threads")'))
                    if (_oversize and "id" not in tr._table_indexed_lead_cols(sconn, '"threads"', info)) or not {"id", "rollout_path"}.issubset({r[1] for r in info}):
                        continue
                    for (rpath,) in sconn.execute('SELECT "rollout_path" FROM "threads" WHERE "id" COLLATE BINARY = ? LIMIT 8', (base_sid,)):
                        if isinstance(rpath, str) and rpath and (ep := tr._extract_epoch_from_rollout_name(rpath.replace("\\", "/").rsplit("/", 1)[-1], base_sid)) and ep not in extra_epochs:
                            extra_epochs.append(ep)
        except (FileNotFoundError, OSError, sqlite3.Error, ValueError):
            continue

    hinted_tids = [base_sid, *(f"{base_sid}_{ep}" for ep in extra_epochs)]
    hint_rank = {tid: idx for idx, tid in enumerate(hinted_tids)}
    target_tids = list(dict.fromkeys([*hinted_tids, session_id]))
    allowed_tid_set = set(target_tids)

    for db in (*tr._discover_codex_db_files(home, "thread_history"), *state_dbs):
        try:
            with tr._open_codex_sqlite_readonly(db) as (conn, is_oversize):
                tables = {r[1]: r[4] for r in conn.execute("PRAGMA table_list") if r[0] == "main" and r[2] == "table"}
                for table in ("thread_items", "messages", "user_prompts", "prompts"):
                    if table not in tables:
                        continue
                    q_table = core.quote_sqlite_ident(table)
                    info = list(conn.execute(f"PRAGMA table_info({q_table})"))
                    cols = {r[1] for r in info}
                    sids = [c for c in tr._SESSION_FIELDS if c in cols]
                    if not sids or not cols.intersection({"item_json", "prompt", "content", "text", "body"}):
                        continue
                    if is_oversize and not (sids := [c for c in sids if c in tr._table_indexed_lead_cols(conn, q_table, info)]):
                        continue
                    row_id = next((c for c in ("rowid", "_rowid_", "oid") if c not in {k.casefold() for k in cols}), "")
                    pk_cols = [r[1] for r in sorted(info, key=lambda r: r[5]) if r[5]]
                    key_cols = pk_cols if (tables[table] or not row_id) else [row_id]
                    if not key_cols:
                        continue
                    phys_cols = [*([c for c in ("rollout_ordinal",) if c in cols]), *(c for c in key_cols if c != "rollout_ordinal")]
                    order_terms: list[str] = []
                    if "rollout_ordinal" in cols:
                        q_ro = core.quote_sqlite_ident("rollout_ordinal")
                        order_terms.append(f"CASE WHEN typeof({q_ro}) = 'integer' THEN {q_ro} END NULLS LAST")
                    if ts_sql := _sql_row_ts_expr(cols):
                        order_terms.append(f"{ts_sql} NULLS LAST")
                    order_terms.extend(f"{core.quote_sqlite_ident(c)} COLLATE BINARY" for c in key_cols)
                    want = [c for c in ("rollout_ordinal", *tr._SQLITE_WANT_COLS) if c in cols]
                    sel_cols = [*want, *(c for c in key_cols if c not in want)]
                    key_idx = [sel_cols.index(c) for c in key_cols]
                    q_want = ",".join(core.quote_sqlite_ident(c) for c in sel_cols)
                    q_order = ", ".join(order_terms)
                    q_phys = ",".join(f"{core.quote_sqlite_ident(c)} COLLATE BINARY" for c in phys_cols)
                    q_sid_exact = " OR ".join(f"{core.quote_sqlite_ident(c)} COLLATE BINARY = ?" for c in sids)
                    filter_items = table == "thread_items" and "item_type" in cols
                    use_sep_window, isu_sql, aux_sql = _sql_table_window_exprs(tr, table, cols, base_sid)

                    def fetch(where: str, sorting: str, phys_sorting: str, args: tuple[str, ...]) -> list[tuple[Any, ...]]:
                        source = f"FROM {q_table} WHERE ({where})"
                        nts_sql = f"({ts_sql} IS NULL)" if ts_sql else "1"
                        sep_sql = "CASE WHEN NOT _ug_isu AND NOT _ug_aux AND _ug_pgrp > 0 THEN (CASE WHEN _ug_purn = 1 THEN 0 WHEN _ug_nts AND _ug_pnrn = 1 THEN 1 ELSE 2 END) ELSE 3 END"
                        sql = (
                            f"SELECT {q_want} FROM ("
                            f"SELECT {q_want}, pseq, ROW_NUMBER() OVER (PARTITION BY _ug_isu ORDER BY _ug_aux, {sep_sql}, CASE WHEN _ug_isu THEN 0 ELSE _ug_urn END, _ug_ord) AS gseq FROM ("
                            f"SELECT {q_want}, _ug_isu, _ug_aux, _ug_nts, _ug_pgrp, pseq, _ug_ord, "
                            f"ROW_NUMBER() OVER (PARTITION BY _ug_isu, _ug_grp ORDER BY _ug_aux, _ug_ord) AS _ug_urn, "
                            f"ROW_NUMBER() OVER (PARTITION BY _ug_isu, _ug_pgrp ORDER BY _ug_aux, pseq) AS _ug_purn, "
                            f"ROW_NUMBER() OVER (PARTITION BY _ug_isu, _ug_pgrp, _ug_nts ORDER BY _ug_aux, pseq) AS _ug_pnrn FROM ("
                            f"SELECT {q_want}, _ug_isu, _ug_aux, _ug_nts, pseq, _ug_ord, "
                            f"SUM(CASE WHEN _ug_isu AND NOT _ug_aux THEN 1 ELSE 0 END) OVER (ORDER BY pseq ROWS UNBOUNDED PRECEDING) AS _ug_pgrp, "
                            f"SUM(CASE WHEN _ug_isu AND NOT _ug_aux THEN 1 ELSE 0 END) OVER (ORDER BY _ug_ord ROWS UNBOUNDED PRECEDING) AS _ug_grp FROM ("
                            f"SELECT {q_want}, {isu_sql} AS _ug_isu, {aux_sql} AS _ug_aux, {nts_sql} AS _ug_nts, "
                            f"ROW_NUMBER() OVER (ORDER BY {phys_sorting}) AS pseq, "
                            f"ROW_NUMBER() OVER (ORDER BY {sorting}) AS _ug_ord {source}"
                            f")))) WHERE gseq <= 4096 ORDER BY pseq"
                            if use_sep_window
                            else f"SELECT {q_want} FROM (SELECT {q_want}, pseq, ROW_NUMBER() OVER (ORDER BY _ug_aux, _ug_ord) AS seq FROM (SELECT {q_want}, {aux_sql} AS _ug_aux, ROW_NUMBER() OVER (ORDER BY {phys_sorting}) AS pseq, ROW_NUMBER() OVER (ORDER BY {sorting}) AS _ug_ord {source})) WHERE seq <= 4096 ORDER BY pseq"
                        )
                        return conn.execute(sql, args).fetchall()

                    fetched_batches: list[tuple[str | None, list[tuple[Any, ...]]]] = [
                        (tid, rows) for tid in target_tids if (rows := fetch(q_sid_exact, q_order, q_phys, (tid,) * len(sids)))
                    ]
                    for sc in sids:
                        q_sc = core.quote_sqlite_ident(sc)
                        if range_rows := fetch(
                            f"{q_sc} COLLATE BINARY >= ? AND {q_sc} COLLATE BINARY < ?",
                            f"{q_sc} COLLATE BINARY, {q_order}",
                            f"{q_sc} COLLATE BINARY, {q_phys}",
                            (f"{base_sid}_", f"{base_sid}\x60"),
                        ):
                            fetched_batches.append((None, range_rows))
                    if not fetched_batches:
                        continue

                    raw_by_tid: dict[str, list[tuple[int, dict[str, Any], Any]]] = {}
                    tid_first_seq: dict[str, int] = {}
                    seen_phys_rows: set[tuple[Any, ...]] = set()
                    row_seq = 0
                    for expected_tid, batch in fetched_batches:
                        for tup in batch:
                            phys_key = tuple(tup[i] for i in key_idx)
                            if phys_key in seen_phys_rows:
                                continue
                            rec = {k: v for k, v in zip(want, tup) if v is not None}
                            if (row_sid := tr._declared_session(rec)) is None:
                                continue
                            if expected_tid is not None:
                                if row_sid != expected_tid:
                                    continue
                                active_tid = expected_tid
                            else:
                                if row_sid in allowed_tid_set or not row_sid.startswith(f"{base_sid}_") or not tr.valid_session_id(row_sid[len(base_sid) + 1 :]):
                                    continue
                                active_tid = row_sid
                            seen_phys_rows.add(phys_key)
                            row_seq += 1
                            tid_first_seq.setdefault(active_tid, row_seq)
                            parsed_pre: Any = None
                            if "item_json" in rec:
                                with contextlib.suppress(ValueError, TypeError, RecursionError):
                                    parsed_pre = json.loads(rec["item_json"])
                            raw_by_tid.setdefault(active_tid, []).append((row_seq, rec, parsed_pre))

                    batch_map: dict[str, list[dict[str, str]]] = {}
                    tid_min_ts: dict[str, tuple[int, float]] = {}
                    for active_tid, tid_rows in raw_by_tid.items():
                        visible_rows: list[tuple[int, dict[str, Any], dict[str, Any], bool, str]] = []
                        for seq, rec, parsed_pre in tid_rows:
                            has_json = "item_json" in rec
                            if has_json and isinstance(parsed_pre, dict):
                                inner_sid = tr._declared_session(parsed_pre)
                                if inner_sid is None or (inner_sid and inner_sid not in (active_tid, base_sid)):
                                    continue
                            ext_kinds = {
                                str(rec.get(k)).strip().casefold()
                                for k in ("role", "sender", "type", "item_type")
                                if rec.get(k) is not None
                            }
                            is_aux = (
                                tr._is_auxiliary_row(rec)
                                or bool(ext_kinds & tr._AUXILIARY_STEP_TYPES)
                                or any(ek.startswith("api-request") for ek in ext_kinds)
                                or (isinstance(parsed_pre, dict) and tr._is_auxiliary_row(parsed_pre))
                            )
                            if is_aux:
                                continue
                            non_user_item = filter_items and rec.get("item_type") != "userMessage"
                            if non_user_item or bool(ext_kinds & _SQLITE_BREAK_KINDS) or not tr._user_origin({k: v for k, v in rec.items() if k != "item_type"}):
                                if (
                                    (non_user_item and str(rec.get("item_type") or "").strip().casefold() not in ("", "usermessage", "user_message", "user_input", "user", "human"))
                                    or bool(ext_kinds & _SQLITE_BREAK_KINDS)
                                    or (isinstance(parsed_pre, dict) and (tr._row_is_assistant_step(parsed_pre) or tr._row_dispatches_tool(parsed_pre) or tr._is_tool_response_row(parsed_pre)))
                                ):
                                    visible_rows.append((seq, rec, parsed_pre if isinstance(parsed_pre, dict) else {}, True, ""))
                                continue
                            if has_json:
                                if not isinstance(parsed_pre, dict):
                                    continue
                                parsed = parsed_pre
                                json_sep = tr._row_is_assistant_step(parsed) or tr._row_dispatches_tool(parsed) or tr._is_tool_response_row(parsed)
                                txt = tr._record_user_text(parsed, frozenset({active_tid, base_sid}))
                                if not txt:
                                    if json_sep:
                                        visible_rows.append((seq, rec, parsed, True, ""))
                                    continue
                                visible_rows.append((seq, rec, parsed, json_sep, txt))
                            else:
                                if str(rec.get("role") or rec.get("sender") or ("user" if table in ("user_prompts", "prompts") else "")).lower() not in ("user", "human"):
                                    continue
                                txt = tr.clean_user_text(rec.get("prompt") or rec.get("content") or rec.get("text") or rec.get("body"))
                                if not txt:
                                    continue
                                visible_rows.append((seq, rec, rec, False, txt))

                        if not all(type(r[1].get("rollout_ordinal")) is int for r in visible_rows):
                            timed = [
                                (idx, tk[1], item[0], item)
                                for idx, item in enumerate(visible_rows)
                                if (tk := _sqlite_ts_sort_key(item[1], item[2]))[0] == 0
                            ]
                            for (dst_idx, _t, _s, _it), (_src_idx, _st, _ss, sorted_item) in zip(
                                timed, sorted(timed, key=lambda x: (x[1], x[2]))
                            ):
                                visible_rows[dst_idx] = sorted_item
                        tid_seen: dict[str, None] = {}
                        last_digest = ""
                        for _seq, rec, parsed, resets_sep, txt in visible_rows:
                            if resets_sep:
                                last_digest = ""
                            if not txt:
                                continue
                            identity = parsed if tr.user_turn_key(parsed) or (not tr.user_turn_key(rec) and tr._extract_row_step_index(parsed) is not None) else rec
                            digest = tr._turn_digest(identity, txt)
                            if tr._repeated_step(identity, digest, tid_seen) or (tr._extract_row_step_index(identity) is None and digest == last_digest):
                                continue
                            ts_k = _sqlite_ts_sort_key(rec, parsed)
                            if active_tid not in tid_min_ts or ts_k < tid_min_ts[active_tid]:
                                tid_min_ts[active_tid] = ts_k
                            ts_disp = next(
                                (
                                    hit[1]
                                    for src in (rec, parsed)
                                    for col in ("timestamp", "created_at_ms", "created_at")
                                    if (hit := _parse_sqlite_ts_cell(src.get(col), col)) is not None
                                ),
                                "",
                            )
                            record: dict[str, str] = {"content": txt, "timestamp": ts_disp}
                            if key := tr.user_turn_key(identity):
                                record["turn_key"] = key
                            batch_map.setdefault(active_tid, []).append(record)
                            last_digest = digest

                    def _tid_sort_key(tid: str) -> tuple[int, int, int, Any, int, str]:
                        if tid == base_sid:
                            return (0, 0, 0, 0.0, 0, "")
                        if extra_epochs and tid in hint_rank:
                            return (1, hint_rank[tid], 0, 0.0, 0, tid)
                        tk = tid_min_ts.get(tid, (2, 0.0))
                        return (2, 0, tk[0], tk[1], tid_first_seq.get(tid, 0), tid)

                    ordered_batches = [batch_map[tid] for tid in sorted(batch_map, key=_tid_sort_key)]
                    if merged_words := tr.merge_codex_shard_user_words(*ordered_batches):
                        return merged_words
        except (FileNotFoundError, OSError, OverflowError, sqlite3.Error, ValueError):
            continue
    return []
