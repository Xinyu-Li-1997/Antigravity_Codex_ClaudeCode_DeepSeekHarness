# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""私人历史库。只处理登记的材料来源，不复制客户端目录、凭据或原始工具输出。"""
from __future__ import annotations

import collections
import datetime as dt
import hashlib
import json
import math
import os
import re
import secrets
import sqlite3
import sys
from pathlib import Path
from urllib.parse import urlsplit

sys.dont_write_bytecode = True

try:
    from runtime.history import history_store as store, transcript_events as card_events
except ModuleNotFoundError as _exc:
    if not (_exc.name == "runtime" or (_exc.name or "").startswith("runtime.")):
        raise
    import history_store as store  # type: ignore[no-redef]
    import transcript_events as card_events  # type: ignore[no-redef]

_CLIENTS = ("codex", "claude", "antigravity", "dsh", "opencode")
_EXTENSIONS = (".jsonl", ".jsonl.zstd", ".zstd", ".zst", ".json")
_hidden = card_events.hidden
_DSH_TRANSCRIPT = re.compile(r"session(?:\.v[0-9]+)?\.jsonl(?:\.zstd?)?", re.I)
_DSH_VISIBLE = {"user/message", "assistant/message", "tool/call"}
_DSH_HUMAN_USER_SOURCES = frozenset({"", "user", "user-question-reply"})
_DSH_RECEIPT_SOURCES = frozenset({"subagent-settled", "agent-message", "team-message"})
_AGY_DELEGATED_SYS_RE = re.compile(
    r"\[Message\]\s+timestamp=\S+\s+sender=([0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12})\b"
)
_SAFE_FAILURES = (ValueError, OSError, TypeError, KeyError, RecursionError, sqlite3.Error)


def _mapping(value):
    return value if isinstance(value, dict) else {}


def _text(value):
    return value if isinstance(value, str) else ""


def _time(value):
    try:
        if isinstance(value, (float, int)) and not isinstance(value, bool):
            stamp = dt.datetime.fromtimestamp(value / 1000 if value > 10**11 else value, dt.timezone.utc)
        else:
            stamp = dt.datetime.fromisoformat(_text(value))
        return stamp.isoformat()
    except (OSError, ValueError, OverflowError):
        return ""


_PRIVATE_KEY_BEGIN_RE = re.compile(
    r"(?:-{3,}\s*BEGIN\s+[A-Z0-9 _-]*PRIVATE KEY(?: BLOCK)?(?:\s*-{3,})?|BEGIN\s+[A-Z0-9 _-]*PRIVATE KEY(?: BLOCK)?\s*-{3,})",
    re.I,
)
_PRIVATE_KEY_END_RE = re.compile(
    r"(?:-{3,}\s*END\s+[A-Z0-9 _-]*PRIVATE KEY(?: BLOCK)?(?:\s*-{3,})?|END\s+[A-Z0-9 _-]*PRIVATE KEY(?: BLOCK)?\s*-{3,})",
    re.I,
)


def _safe_message(text, issues):
    """保留可核实的正文。私钥和示例中残缺的分隔符都不作为正文导出。"""
    if not store._PRIVATE_KEY_MARKER_RE.search(text) and "\x00" not in text:
        return text
    stripped = store.PRIVATE_KEY_RE.sub("[REDACTED]", text)
    if _PRIVATE_KEY_BEGIN_RE.search(stripped):
        # 未闭合的密钥可能跨越多轮，后续内容也不能放行。
        raise ValueError("unsafe_text")
    issues.append("masked_message")
    if "\x00" in stripped or _PRIVATE_KEY_END_RE.search(stripped):
        return "[REDACTED]"
    line_scrubbed = "\n".join(
        "[REDACTED]" if store._PRIVATE_KEY_MARKER_RE.search(line) else line
        for line in stripped.split("\n")
    )
    if store._PRIVATE_KEY_MARKER_RE.search(line_scrubbed):
        line_scrubbed = store._PRIVATE_KEY_MARKER_RE.sub("[REDACTED]", line_scrubbed)
    return line_scrubbed


def _closed_fence_pattern(prefix: str) -> str:
    bt = f"{prefix}_bt"
    tl = f"{prefix}_tl"
    return (
        rf"(?m:^[ \t]*(?:"
        rf"(?P<{bt}>`{{3,}}+)(?!`)[^\n`]*\n(?:[\s\S]*?\n)?[ \t]*(?P={bt})`*[ \t]*(?=\n|\Z)"
        rf"|(?P<{tl}>~{{3,}}+)(?!~)[^\n]*\n(?:[\s\S]*?\n)?[ \t]*(?P={tl})~*[ \t]*(?=\n|\Z)"
        rf"))"
    )


_HOST_TAG_NAMES = (
    r"think|thinking|analysis|reasoning|ide_opened_file|ide_selection|ide_diagnostics|"
    r"local-command-(?:stdout|stderr|caveat)|system-reminder|task-notification|"
    r"codex_internal_context|turn_aborted|developer_instructions|ADDITIONAL_METADATA|"
    r"USER_SETTINGS_CHANGE|SYSTEM_MESSAGE|environment_context"
)
_OPEN_TAG_ATTRS_PAT = (
    r"""(?:[ \t\n]+[A-Za-z_:][A-Za-z0-9_.:-]*[ \t\n]*=[ \t\n]*(?:"[^"]*"|'[^']*'|[^\s"'=<>`/]+))*[ \t\n]*/?"""
)
_ATX_HEADING_RE = re.compile(r"^[ \t]{0,3}#{1,6}(?:[ \t]|$)")
_ANY_TAG_TOKEN_RE = re.compile(
    r"<(?:/([A-Za-z_][A-Za-z0-9_:-]*)[ \t\n]*|([A-Za-z_][A-Za-z0-9_:-]*)(?=[ \t\n/>])("
    + _OPEN_TAG_ATTRS_PAT
    + r"))>",
    re.I,
)
_BRIDGE_TAG_TOKEN_RE = re.compile(
    rf"<(?:/({_HOST_TAG_NAMES}|skill|send_user_message_question_reply)[ \t\n]*"
    rf"|({_HOST_TAG_NAMES}|skill|send_user_message_question_reply)(?=[ \t\n/>])({_OPEN_TAG_ATTRS_PAT}))>",
    re.I,
)
_BRIDGE_TAG_NAMES_CF = frozenset(
    s.casefold()
    for s in (
        "think",
        "thinking",
        "analysis",
        "reasoning",
        "ide_opened_file",
        "ide_selection",
        "ide_diagnostics",
        "local-command-stdout",
        "local-command-stderr",
        "local-command-caveat",
        "system-reminder",
        "task-notification",
        "codex_internal_context",
        "turn_aborted",
        "developer_instructions",
        "ADDITIONAL_METADATA",
        "USER_SETTINGS_CHANGE",
        "SYSTEM_MESSAGE",
        "environment_context",
        "skill",
        "send_user_message_question_reply",
    )
)
_HOST_BLOCK = re.compile(
    rf"<({_HOST_TAG_NAMES})(?=[ \t\n/>]){_OPEN_TAG_ATTRS_PAT}>.*?(?:</\1[ \t\n]*>|\Z)",
    re.I | re.S,
)
_CLOSED_FENCE_RE = re.compile(_closed_fence_pattern("cf"))
_FENCED_OR_HOST_TOKEN_RE = re.compile(
    rf"(?P<fenced>{_closed_fence_pattern('ht')})"
    rf"|(?P<host_tok><(?:/(?P<host_close_tag>{_HOST_TAG_NAMES})[ \t\n]*"
    rf"|(?P<host_open_tag>{_HOST_TAG_NAMES})(?=[ \t\n/>])(?P<host_attrs>{_OPEN_TAG_ATTRS_PAT}))>)",
    re.I,
)
_METADATA = re.compile(
    rf"(?i)<(?:system_message|environment_context|user_settings_change|additional_metadata)(?=[ \t\n/>]){_OPEN_TAG_ATTRS_PAT}>"
)
_FENCED_OR_SKILL_BLOCK_RE = re.compile(
    rf"(?P<fenced>{_closed_fence_pattern('sk')})"
    rf"|(?m:^[ \t]*<skill(?=[ \t\n/>]){_OPEN_TAG_ATTRS_PAT}>(?:"
    r"\s*<(?:name|path)(?=[ \t\n/>])[\s\S]*?(?:</skill[ \t\n]*>[ \t]*(?:\n|\Z)|\Z)"
    r"|[ \t]*\n[\s\S]*?\n[ \t]*</skill[ \t\n]*>[ \t]*(?:\n|\Z)"
    r"))",
    re.I,
)


def _unpack_any_tag(tm: re.Match[str]) -> tuple[bool, str, str]:
    cl_name = tm.group(1)
    if cl_name is not None:
        return True, cl_name.casefold(), ""
    return False, tm.group(2).casefold(), tm.group(3) or ""
_FENCED_OR_CODEX_REPLY_RE = re.compile(
    rf"(?P<fenced>{_closed_fence_pattern('cr')})"
    r"|(?m:^[ \t]*<send_user_message_question_reply>[ \t]*\n?\s*(?P<reply_inner>[\s\S]*?)\s*\n?[ \t]*</send_user_message_question_reply>[ \t]*$)",
    re.I,
)


def _parse_fence_line(raw_line: str) -> tuple[str, int, bool] | None:
    s = raw_line.lstrip(" \t")
    if not s or s[0] not in ("`", "~"):
        return None
    l_ch = s[0]
    l_len = len(s) - len(s.lstrip(l_ch))
    if l_len < 3:
        return None
    rest = s[l_len:]
    if l_ch == "`" and "`" in rest:
        return None
    return l_ch, l_len, bool(rest.strip(" \t"))


def _inner_has_same_open_fence(inner: str, ch: str, flen: int) -> bool:
    alt_active: int | None = None
    same_sub: tuple[int, bool] | None = None
    for raw_line in inner.split("\n"):
        parsed = _parse_fence_line(raw_line)
        if parsed is None:
            continue
        l_ch, l_len, has_info = parsed
        if alt_active is not None:
            if l_ch != ch and l_len >= alt_active and not has_info:
                alt_active = None
        elif same_sub is not None:
            if l_ch == ch:
                if l_len >= flen and has_info:
                    return True
                if same_sub[0] <= l_len < flen and not has_info:
                    same_sub = None
        elif l_ch == ch:
            if l_len >= flen and has_info:
                return True
            if l_len < flen:
                same_sub = (l_len, has_info)
        else:
            alt_active = l_len
    return alt_active is not None or same_sub is not None


def _has_unclosed_fence_in_tail(tail: str, ch: str = "", flen: int = 3, close_len: int = 0) -> bool:
    if "`" not in tail and "~" not in tail:
        return False
    active: tuple[str, int, bool] | None = None
    inner_alt: tuple[str, int, bool] | None = None
    closed_chars: set[str] = {ch} if ch else set()
    escaped_alts: list[tuple[str, int]] = []
    saw_inner_closed_bare = False

    def _hits_closed(c: str, length: int) -> bool:
        return (not ch) or (c in closed_chars and (c != ch or length >= flen))

    for raw_line in tail.split("\n"):
        parsed = _parse_fence_line(raw_line)
        if parsed is None:
            continue
        l_ch, l_len, has_info = parsed
        if not has_info and any(l_ch == ec and l_len >= el for ec, el in escaped_alts):
            return True
        rest_non_ws = bool(raw_line.lstrip(" \t")[l_len:].strip()) if has_info else False
        if active is None:
            active = (l_ch, l_len, rest_non_ws)
            inner_alt = None
            saw_inner_closed_bare = False
        elif l_ch == active[0] and l_len >= active[1]:
            if not has_info:
                if close_len > flen and l_ch == ch and l_len >= close_len and active[1] < close_len:
                    return True
                if (
                    (not active[2] and l_len > active[1] and _hits_closed(active[0], active[1]))
                    or saw_inner_closed_bare
                    or (inner_alt is not None and _hits_closed(inner_alt[0], inner_alt[1]))
                ):
                    return True
                if inner_alt is not None:
                    escaped_alts.append((inner_alt[0], inner_alt[1]))
                closed_chars.add(active[0])
                active = None
                inner_alt = None
                saw_inner_closed_bare = False
            elif not active[2] or rest_non_ws:
                return True
            elif _hits_closed(l_ch, l_len):
                saw_inner_closed_bare = True
        else:
            if has_info and not rest_non_ws and _hits_closed(l_ch, l_len):
                saw_inner_closed_bare = True
            if inner_alt is None:
                inner_alt = (l_ch, l_len, rest_non_ws)
            elif (
                l_ch == inner_alt[0]
                and l_len >= inner_alt[1]
                and not has_info
                and (inner_alt[2] or l_len == inner_alt[1])
            ):
                inner_alt = None
            elif _hits_closed(l_ch, l_len) or _hits_closed(inner_alt[0], inner_alt[1]):
                return True
    return active is not None and (
        (not active[2] and _hits_closed(active[0], active[1]))
        or saw_inner_closed_bare
        or (inner_alt is not None and _hits_closed(inner_alt[0], inner_alt[1]))
    )


def _collect_simple_closed_fence_spans(text: str) -> list[tuple[int, int]]:
    if "`" not in text and "~" not in text:
        return []
    spans: list[tuple[int, int]] = []
    pos = 0
    n = len(text)
    while pos < n:
        m = _CLOSED_FENCE_RE.search(text, pos)
        if m is None:
            break
        start, end = m.span()
        fenced = m.group(0)
        nl = fenced.find("\n")
        open_line = fenced[:nl].lstrip(" \t") if nl >= 0 else ""
        ch = open_line[0] if open_line and open_line[0] in ("`", "~") else ""
        flen = (len(open_line) - len(open_line.lstrip(ch))) if ch else 0
        last_nl = fenced.rfind("\n")
        inner = fenced[nl + 1 : last_nl] if nl >= 0 and last_nl > nl else ""
        close_line = fenced[last_nl + 1 :].lstrip(" \t") if last_nl >= 0 else ""
        close_len = (len(close_line) - len(close_line.lstrip(ch))) if ch else 0
        if ch and (
            _inner_has_same_open_fence(inner, ch, flen)
            or _has_unclosed_fence_in_tail(text[end:], ch, flen, close_len)
        ):
            step = (nl + 1) if nl >= 0 else len(fenced)
            pos = start + step
        else:
            spans.append((start, end))
            pos = end
    return spans


def _mask_closed_fences_and_inline_code(text: str) -> str:
    fence_spans = _collect_simple_closed_fence_spans(text)
    ic_spans = _inline_code_spans_in_region(text, 0, len(text), fence_spans)
    all_spans = sorted([*((s, e, "=") for s, e in fence_spans), *((s, e, "=") for s, e in ic_spans)])
    if not all_spans:
        return text
    out: list[str] = []
    pos = 0
    for ms, me, mch in all_spans:
        if ms < pos:
            continue
        if ms > pos:
            out.append(text[pos:ms])
        out.append(mch * (me - ms))
        pos = me
    if pos < len(text):
        out.append(text[pos:])
    return "".join(out)


def _is_valid_fenced_block(
    text: str,
    start: int,
    end: int,
    tail_end: int | None = None,
    only_tag: str = "",
) -> bool:
    fenced = text[start : end - 1] if (end > start and text[end - 1] == "\n") else text[start:end]
    first_nl = fenced.find("\n")
    if first_nl < 0:
        return True
    open_line = fenced[:first_nl].lstrip(" \t")
    if not open_line or open_line[0] not in ("`", "~"):
        return True
    ch = open_line[0]
    flen = len(open_line) - len(open_line.lstrip(ch))
    last_nl = fenced.rfind("\n")
    inner = fenced[first_nl + 1 : last_nl] if last_nl > first_nl else ""
    close_line = fenced[last_nl + 1 :].lstrip(" \t") if last_nl >= 0 else ""
    close_len = len(close_line) - len(close_line.lstrip(ch))
    if "<" not in inner:
        return True
    tokens = [
        ut
        for tm in _ANY_TAG_TOKEN_RE.finditer(inner)
        if (ut := _unpack_any_tag(tm))[1] in _BRIDGE_TAG_NAMES_CF
    ]
    if not tokens:
        return True
    if _inner_has_same_open_fence(inner, ch, flen):
        return False
    depths: dict[str, int] = {}
    for is_cl, t, attrs in tokens:
        if only_tag and t != only_tag:
            continue
        if is_cl:
            if depths.get(t, 0) > 0:
                depths[t] -= 1
        elif not attrs.rstrip().endswith("/"):
            depths[t] = depths.get(t, 0) + 1
    tail = text[end:] if tail_end is None else text[end:tail_end]
    if any(d > 0 for d in depths.values()):
        masked_tail = _mask_closed_fences_and_inline_code(tail)
        tail_toks = [_unpack_any_tag(tm) for tm in _ANY_TAG_TOKEN_RE.finditer(masked_tail)]
        for t, d in depths.items():
            if d <= 0:
                continue
            tail_depth = 0
            for t_cl, t_name, t_attrs in tail_toks:
                if t_name != t:
                    continue
                if t_cl:
                    tail_depth -= 1
                    if tail_depth < 0:
                        return False
                elif not t_attrs.rstrip().endswith("/"):
                    tail_depth += 1
    if _has_unclosed_fence_in_tail(tail, ch, flen, close_len):
        return False
    return True


def _sub_outside_valid_fences(pattern: re.Pattern[str], text: str, repl_non_fence) -> str:
    out: list[str] = []
    pos = 0
    n = len(text)
    while pos < n:
        m = pattern.search(text, pos)
        if m is None:
            out.append(text[pos:])
            break
        start, end = m.span()
        if start > pos:
            out.append(text[pos:start])
        fenced = m.group("fenced")
        if fenced is not None:
            if _is_valid_fenced_block(text, start, end):
                out.append(fenced)
                pos = end
            else:
                nl = fenced.find("\n")
                step = (nl + 1) if nl >= 0 else len(fenced)
                out.append(fenced[:step])
                pos = start + step
        else:
            out.append(repl_non_fence(m))
            pos = end if end > start else start + 1
    return "".join(out)


def _scan_valid_fence_spans(text: str) -> list[tuple[int, int]]:
    if "`" not in text and "~" not in text:
        return []
    spans: list[tuple[int, int]] = []
    pos = 0
    n = len(text)
    while pos < n:
        m = _CLOSED_FENCE_RE.search(text, pos)
        if m is None:
            break
        start, end = m.span()
        if _is_valid_fenced_block(text, start, end):
            spans.append((start, end))
            pos = end
        else:
            nl = text.find("\n", start, end)
            pos = (nl + 1) if nl >= 0 else end
    return spans


def _mask_valid_fences(text: str) -> str:
    valid_fences = _scan_valid_fence_spans(text)
    top_inline = _top_single_line_inline_spans(text, valid_fences)
    mask_spans: list[tuple[int, int]] = list(valid_fences)
    for cs, ce in top_inline:
        if "<" not in text[cs:ce]:
            continue
        safe = True
        for tm in _FENCED_OR_HOST_TOKEN_RE.finditer(text, cs, ce):
            if tm.group("fenced") is not None or tm.group("host_close_tag") is not None:
                continue
            attrs = tm.group("host_attrs") or ""
            if attrs.rstrip().endswith("/"):
                continue
            t_cf = tm.group("host_open_tag").casefold()
            if not _is_safe_top_inline_open_tag(text, cs, ce, t_cf, valid_fences, top_inline):
                safe = False
                break
        if safe:
            mask_spans.append((cs, ce))
    if not mask_spans:
        return text
    mask_spans.sort()
    out: list[str] = []
    pos = 0
    for ms, me in mask_spans:
        if ms < pos:
            continue
        if ms > pos:
            out.append(text[pos:ms])
        out.append(" " * (me - ms))
        pos = me
    if pos < len(text):
        out.append(text[pos:])
    return "".join(out)


def _format_codex_question_reply(match: re.Match[str]) -> str:
    fenced = match.group("fenced")
    if fenced is not None:
        return fenced
    inner = (match.group("reply_inner") or "").strip()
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
        question = _text(item.get("question") or item.get("header") or item.get("prompt")).strip()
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
    return "\n".join(lines)


def _scan_cm_code_spans(buf: str, start: int, end: int, offset: int = 0) -> list[tuple[int, int]]:
    if start >= end or "`" not in buf[start:end]:
        return []
    spans: list[tuple[int, int]] = []
    i = start
    while i < end:
        ch = buf[i]
        if ch == "\\":
            if i + 1 < end and buf[i + 1] in ("\\", "`", "<"):
                i += 2
            else:
                i += 1
            continue
        if ch == "<":
            tm = _ANY_TAG_TOKEN_RE.match(buf, i, end)
            if tm is not None:
                i = tm.end()
                continue
            i += 1
            continue
        if ch != "`":
            nxt_bt = buf.find("`", i, end)
            if nxt_bt < 0:
                break
            nxt_bs = buf.find("\\", i, nxt_bt)
            nxt_lt = buf.find("<", i, nxt_bt)
            nxt = nxt_bt
            if 0 <= nxt_bs < nxt:
                nxt = nxt_bs
            if 0 <= nxt_lt < nxt:
                nxt = nxt_lt
            i = nxt
            continue
        open_s = i
        open_e = i + 1
        while open_e < end and buf[open_e] == "`":
            open_e += 1
        rlen = open_e - open_s
        j = open_e
        close_e = -1
        while j < end:
            k = buf.find("`", j, end)
            if k < 0:
                break
            m = k + 1
            while m < end and buf[m] == "`":
                m += 1
            if m - k == rlen:
                close_e = m
                break
            j = m
        if close_e >= 0:
            spans.append((offset + open_s, offset + close_e))
            i = close_e
        else:
            i = open_e
    return spans


def _inline_code_spans_in_line(raw_line: str, line_start: int) -> list[tuple[int, int]]:
    if "`" not in raw_line:
        return []
    return _scan_cm_code_spans(raw_line, 0, len(raw_line), offset=line_start)


def _inline_code_spans_in_region(
    text: str,
    start: int,
    end: int,
    fence_spans: list[tuple[int, int]],
) -> list[tuple[int, int]]:
    if start >= end or "`" not in text[start:end]:
        return []
    spans: list[tuple[int, int]] = []
    para_start: int | None = None
    para_end = start
    pos = start
    f_idx = 0
    f_len = len(fence_spans)
    while f_idx < f_len and fence_spans[f_idx][1] <= pos:
        f_idx += 1
    while pos < end:
        if f_idx < f_len and fence_spans[f_idx][0] <= pos < fence_spans[f_idx][1]:
            if para_start is not None:
                spans.extend(_scan_cm_code_spans(text, para_start, para_end))
                para_start = None
            pos = min(end, fence_spans[f_idx][1])
            f_idx += 1
            continue
        seg_limit = min(end, fence_spans[f_idx][0]) if f_idx < f_len else end
        nl = text.find("\n", pos, seg_limit)
        line_end = seg_limit if nl < 0 else nl + 1
        raw_line = text[pos : nl if nl >= 0 else seg_limit]
        is_line_start = pos == 0 or text[pos - 1] == "\n"
        if not raw_line.strip(" \t"):
            if is_line_start:
                if para_start is not None:
                    spans.extend(_scan_cm_code_spans(text, para_start, para_end))
                    para_start = None
            elif para_start is not None:
                para_end = line_end
            else:
                para_start = pos
                para_end = line_end
        elif is_line_start and _parse_fence_line(raw_line) is not None:
            if para_start is not None:
                spans.extend(_scan_cm_code_spans(text, para_start, para_end))
                para_start = None
        elif is_line_start and _ATX_HEADING_RE.match(raw_line) is not None:
            if para_start is not None:
                spans.extend(_scan_cm_code_spans(text, para_start, para_end))
                para_start = None
            if "`" in raw_line:
                spans.extend(_inline_code_spans_in_line(raw_line, pos))
        else:
            if para_start is None:
                para_start = pos
            para_end = line_end
        pos = line_end
    if para_start is not None:
        spans.extend(_scan_cm_code_spans(text, para_start, para_end))
    return spans


def _top_single_line_inline_spans(text: str, valid_fences: list[tuple[int, int]]) -> list[tuple[int, int]]:
    if "`" not in text:
        return []
    spans: list[tuple[int, int]] = []
    pos = 0
    n = len(text)
    f_idx = 0
    f_len = len(valid_fences)
    while pos < n:
        if f_idx < f_len and valid_fences[f_idx][0] <= pos < valid_fences[f_idx][1]:
            pos = valid_fences[f_idx][1]
            f_idx += 1
            continue
        nl = text.find("\n", pos)
        line_end = n if nl < 0 else nl + 1
        raw_line = text[pos : nl if nl >= 0 else n]
        if "`" in raw_line and _parse_fence_line(raw_line) is None:
            spans.extend(_inline_code_spans_in_line(raw_line, pos))
        pos = line_end
        while f_idx < f_len and valid_fences[f_idx][1] <= pos:
            f_idx += 1
    return spans


def _code_span_inner(text: str, cs: int, ce: int) -> str:
    rlen = 0
    while cs + rlen < ce and text[cs + rlen] == "`":
        rlen += 1
    return text[cs + rlen : ce - rlen] if cs + 2 * rlen <= ce else ""


def _cm_normalize_code_inner(raw_inner: str) -> str:
    s = raw_inner.replace("\n", " ")
    if len(s) >= 2 and s[0] == " " and s[-1] == " " and s.strip(" ") != "":
        return s[1:-1]
    return s


def _has_tight_word_bridge(text: str, left_ce: int, right_cs: int) -> bool:
    if right_cs <= left_ce:
        return False
    mid = text[left_ce:right_cs]
    return (
        not mid[0].isspace()
        and not mid[-1].isspace()
        and re.fullmatch(r"[,.;:!?/\\|、，。；：！？—~-]+", mid) is None
    )


def _is_safe_top_inline_open_tag(
    text: str,
    cs: int,
    ce: int,
    t_cf: str,
    valid_fences: list[tuple[int, int]],
    top_inline_spans: list[tuple[int, int]],
) -> bool:
    code_inner = _code_span_inner(text, cs, ce)
    norm_inner = _cm_normalize_code_inner(code_inner)
    open_pat = rf"<{re.escape(t_cf)}(?:(?=[ \t\n/>]){_OPEN_TAG_ATTRS_PAT})>"
    close_pat = rf"</{re.escape(t_cf)}[ \t\n]*>"
    pure_open = re.fullmatch(open_pat, norm_inner, re.I) is not None
    if not pure_open:
        if "\n" in text[cs:ce] or re.search(close_pat, text[cs:ce], re.I) is not None:
            return False
        open_matches = list(re.finditer(open_pat, code_inner, re.I))
        allow_skip_pure_close = bool(open_matches) and all(
            ('"' in code_inner[: om.start()] and '"' in code_inner[om.end() :])
            or ("'" in code_inner[: om.start()] and "'" in code_inner[om.end() :])
            for om in open_matches
        )
    else:
        allow_skip_pure_close = True
    n = len(text)
    f_len = len(valid_fences)
    pos_chk = ce
    f_idx = 0
    ic_idx = 0
    ic_len = len(top_inline_spans)
    while pos_chk < n:
        while f_idx < f_len and valid_fences[f_idx][1] <= pos_chk:
            f_idx += 1
        if f_idx < f_len and valid_fences[f_idx][0] <= pos_chk < valid_fences[f_idx][1]:
            pos_chk = valid_fences[f_idx][1]
            continue
        while ic_idx < ic_len and top_inline_spans[ic_idx][1] <= pos_chk:
            ic_idx += 1
        if (
            ic_idx < ic_len
            and top_inline_spans[ic_idx][0] >= ce
            and top_inline_spans[ic_idx][0] <= pos_chk < top_inline_spans[ic_idx][1]
        ):
            ics, ice = top_inline_spans[ic_idx]
            for itm in _ANY_TAG_TOKEN_RE.finditer(text, ics, ice):
                it_cl, it_name, _ = _unpack_any_tag(itm)
                if it_name == t_cf and it_cl:
                    ic_norm = _cm_normalize_code_inner(_code_span_inner(text, ics, ice))
                    if (
                        not allow_skip_pure_close
                        or re.fullmatch(close_pat, ic_norm, re.I) is None
                        or _has_tight_word_bridge(text, ce, ics)
                    ):
                        return False
            pos_chk = ice
            continue
        next_bound = n
        if f_idx < f_len and valid_fences[f_idx][0] > pos_chk:
            next_bound = min(next_bound, valid_fences[f_idx][0])
        tm = _ANY_TAG_TOKEN_RE.search(text, pos_chk, next_bound)
        if tm is None:
            if next_bound < n:
                pos_chk = next_bound
                continue
            return True
        ts, te = tm.span()
        while ic_idx < ic_len and top_inline_spans[ic_idx][1] <= ts:
            ic_idx += 1
        if (
            ic_idx < ic_len
            and top_inline_spans[ic_idx][0] >= ce
            and top_inline_spans[ic_idx][0] <= ts < top_inline_spans[ic_idx][1]
        ):
            pos_chk = top_inline_spans[ic_idx][0]
            continue
        tm_cl, tm_name, tm_attrs = _unpack_any_tag(tm)
        if tm_name != t_cf:
            pos_chk = te
            continue
        if tm_cl:
            return False
        if tm_attrs.rstrip().endswith("/"):
            pos_chk = te
            continue
        close_sp = _find_host_close_span(text, te, t_cf)
        if close_sp is None:
            return True
        pos_chk = close_sp[1]
    return True


def _scan_raw_closed_fences(buf: str, start: int, limit: int | None = None) -> list[tuple[int, int]]:
    active: tuple[str, int, bool] | None = None
    active_start = 0
    spans: list[tuple[int, int]] = []
    pos = start
    end = len(buf) if limit is None else min(len(buf), limit)
    first_partial = pos > 0 and pos < end and buf[pos - 1] != "\n"
    while pos < end:
        nl = buf.find("\n", pos, end)
        line_end = end if nl < 0 else nl + 1
        raw_line = buf[pos : nl if nl >= 0 else end]
        if not first_partial:
            parsed = _parse_fence_line(raw_line)
            if parsed is not None:
                l_ch, l_len, has_info = parsed
                if active is None:
                    active = (l_ch, l_len, has_info)
                    active_start = pos
                    pos = line_end
                    continue
                if l_ch == active[0] and l_len >= active[1] and not has_info:
                    spans.append((active_start, line_end))
                    active = None
                    pos = line_end
                    continue
        first_partial = False
        pos = line_end
    return spans


def _is_struct_broken_fence(buf: str, fs: int, fe: int) -> bool:
    fenced_body = buf[fs : fe - 1] if (fe > fs and buf[fe - 1] == "\n") else buf[fs:fe]
    first_nl = fenced_body.find("\n")
    open_line = fenced_body[:first_nl].lstrip(" \t") if first_nl >= 0 else ""
    f_ch = open_line[0] if open_line and open_line[0] in ("`", "~") else ""
    f_len = (len(open_line) - len(open_line.lstrip(f_ch))) if f_ch else 0
    last_nl = fenced_body.rfind("\n")
    inner_fi = fenced_body[first_nl + 1 : last_nl] if first_nl >= 0 and last_nl > first_nl else ""
    close_line = fenced_body[last_nl + 1 :].lstrip(" \t") if last_nl >= 0 else ""
    close_len = (len(close_line) - len(close_line.lstrip(f_ch))) if f_ch else 0
    return bool(
        f_ch
        and (
            _inner_has_same_open_fence(inner_fi, f_ch, f_len)
            or _has_unclosed_fence_in_tail(buf[fe:], f_ch, f_len, close_len)
        )
    )


def _sub_fences_in_broken(buf: str, fs: int, fe: int, is_bad_fn) -> list[tuple[int, int]]:
    nl0 = buf.find("\n", fs, fe)
    if nl0 < 0 or nl0 + 1 >= fe:
        return []
    sub_start = nl0 + 1
    cur_buf = buf[:fs] + ("=" * (nl0 - fs)) + buf[nl0:]
    sub_cfs = _scan_raw_closed_fences(cur_buf, sub_start, fe)
    for _ in range(8):
        bad_subs = [sp for sp in sub_cfs if is_bad_fn(cur_buf, sp[0], sp[1])]
        if not bad_subs:
            break
        parts: list[str] = []
        p_cur = 0
        for bfs, bfe in bad_subs:
            bnl = cur_buf.find("\n", bfs, bfe)
            b_end = bnl if bnl >= 0 else bfe
            parts.append(cur_buf[p_cur:bfs])
            parts.append("=" * (b_end - bfs))
            p_cur = b_end
        parts.append(cur_buf[p_cur:])
        cur_buf = "".join(parts)
        sub_cfs = _scan_raw_closed_fences(cur_buf, sub_start, fe)
    return [sp for sp in sub_cfs if not is_bad_fn(cur_buf, sp[0], sp[1])]


def _strip_stolen_crossline_bt(
    buf: str,
    start: int,
    end: int,
    fences: list[tuple[int, int]],
    tag_cf: str,
) -> tuple[str, list[tuple[int, int]]]:
    cur_buf = buf
    for _ in range(256):
        spans = _inline_code_spans_in_region(cur_buf, start, end, fences)
        stolen_open: tuple[int, int] | None = None
        for cs, ce in spans:
            if "\n" not in cur_buf[cs:ce]:
                continue
            if not any(_unpack_any_tag(itm)[1] == tag_cf for itm in _ANY_TAG_TOKEN_RE.finditer(cur_buf, cs, ce)):
                continue
            rlen = 0
            while cs + rlen < ce and cur_buf[cs + rlen] == "`":
                rlen += 1
            if rlen <= 0:
                continue
            probe_spans = _inline_code_spans_in_region(cur_buf, ce - rlen, end, fences)
            if any(
                ls == ce - rlen
                and not any(_unpack_any_tag(ptm)[1] == tag_cf for ptm in _ANY_TAG_TOKEN_RE.finditer(cur_buf, ls, le))
                for ls, le in probe_spans
            ):
                stolen_open = (cs, cs + rlen)
                break
        if stolen_open is None:
            return cur_buf, spans
        ds, de = stolen_open
        cur_buf = cur_buf[:ds] + ("_" * (de - ds)) + cur_buf[de:]
    return cur_buf, _inline_code_spans_in_region(cur_buf, start, end, fences)


def _find_host_close_span(text: str, host_open_end: int, tag_cf: str) -> tuple[int, int] | None:
    n = len(text)
    closed_fence_spans = _scan_raw_closed_fences(text, host_open_end)
    work_text, inline_code_spans = _strip_stolen_crossline_bt(
        text, host_open_end, n, closed_fence_spans, tag_cf
    )

    outside_tokens: list[tuple[int, int, bool, bool]] = []
    fenced_tokens: list[tuple[int, tuple[int, int, bool, bool]]] = []
    ic_idx = 0
    cf_idx = 0
    ic_len = len(inline_code_spans)
    cf_len = len(closed_fence_spans)
    scan_pos = host_open_end
    while scan_pos < n:
        while cf_idx < cf_len and closed_fence_spans[cf_idx][1] <= scan_pos:
            cf_idx += 1
        if cf_idx < cf_len and closed_fence_spans[cf_idx][0] <= scan_pos < closed_fence_spans[cf_idx][1]:
            fs, fe = closed_fence_spans[cf_idx]
            for ftm in _ANY_TAG_TOKEN_RE.finditer(text, max(scan_pos, fs), fe):
                f_cl, f_name, f_attrs = _unpack_any_tag(ftm)
                if f_name != tag_cf:
                    continue
                fts, fte = ftm.span()
                f_sf = (not f_cl) and f_attrs.rstrip().endswith("/")
                fenced_tokens.append((cf_idx, (fts, fte, f_cl, f_sf)))
            scan_pos = fe
            continue
        while ic_idx < ic_len and inline_code_spans[ic_idx][1] <= scan_pos:
            ic_idx += 1
        if ic_idx < ic_len and inline_code_spans[ic_idx][0] <= scan_pos < inline_code_spans[ic_idx][1]:
            scan_pos = inline_code_spans[ic_idx][1]
            continue
        next_cf = closed_fence_spans[cf_idx][0] if (cf_idx < cf_len and closed_fence_spans[cf_idx][0] > scan_pos) else n
        tm = _ANY_TAG_TOKEN_RE.search(text, scan_pos, next_cf)
        if tm is None:
            scan_pos = next_cf
            continue
        ts, te = tm.span()
        while ic_idx < ic_len and inline_code_spans[ic_idx][1] <= ts:
            ic_idx += 1
        if ic_idx < ic_len and inline_code_spans[ic_idx][0] <= ts < inline_code_spans[ic_idx][1]:
            scan_pos = inline_code_spans[ic_idx][0]
            continue
        tm_cl, tm_name, tm_attrs = _unpack_any_tag(tm)
        if tm_name == tag_cf:
            is_sf = (not tm_cl) and tm_attrs.rstrip().endswith("/")
            outside_tokens.append((ts, te, tm_cl, is_sf))
        scan_pos = te

    def _resolve_close(toks: list[tuple[int, int, bool, bool]]) -> tuple[int, int] | None:
        depth = 1
        for ts, te, is_cl, is_sf in toks:
            if is_cl:
                depth -= 1
                if depth == 0:
                    return ts, te
            elif not is_sf:
                depth += 1
        return None

    struct_broken_fences: set[int] = set()
    if fenced_tokens:
        for fi in {f_i for f_i, _ in fenced_tokens}:
            if _is_struct_broken_fence(text, *closed_fence_spans[fi]):
                struct_broken_fences.add(fi)

    primary = _resolve_close(outside_tokens)
    if primary is not None:
        if struct_broken_fences:
            valid_cfs_sb: list[tuple[int, int]] = []
            for fi, sp in enumerate(closed_fence_spans):
                if fi not in struct_broken_fences:
                    valid_cfs_sb.append(sp)
                else:
                    valid_cfs_sb.extend(_sub_fences_in_broken(text, sp[0], sp[1], _is_struct_broken_fence))
            valid_cfs_sb.sort()
            _, re_ic_sb = _strip_stolen_crossline_bt(text, host_open_end, n, valid_cfs_sb, tag_cf)
            outside_spans_sb = {(ts, te) for ts, te, _, _ in outside_tokens}
            broken_toks_by_fi: dict[int, list[tuple[int, int, bool, bool]]] = {}
            for fi, tok in fenced_tokens:
                if (
                    fi in struct_broken_fences
                    and not any(vfs <= tok[0] and tok[1] <= vfe for vfs, vfe in valid_cfs_sb)
                    and not any(cs <= tok[0] and tok[1] <= ce for cs, ce in re_ic_sb)
                ):
                    broken_toks_by_fi.setdefault(fi, []).append(tok)
            net_open_by_fi = {
                fi: net
                for fi, btoks in broken_toks_by_fi.items()
                if (net := sum(-1 if is_cl else (0 if is_sf else 1) for _, _, is_cl, is_sf in btoks)) > 0
            }
            pos_broken_fis = set(net_open_by_fi)
            if any(closed_fence_spans[fi][0] < primary[0] for fi in pos_broken_fis):
                active_fis = {fi for fi in pos_broken_fis if closed_fence_spans[fi][0] < primary[0]}
                cur_close = primary
                while True:
                    synth_opens = [
                        (closed_fence_spans[fi][0], closed_fence_spans[fi][0] + 1, False, False)
                        for fi in active_fis
                        for _ in range(net_open_by_fi[fi])
                    ]
                    merged_sb = sorted([*outside_tokens, *synth_opens], key=lambda item: item[0])
                    cand_sb = _resolve_close(merged_sb)
                    if cand_sb is None:
                        return None
                    if cand_sb in outside_spans_sb and cand_sb[0] >= cur_close[0]:
                        cur_close = cand_sb
                        more_fis = {
                            fi for fi in pos_broken_fis - active_fis if closed_fence_spans[fi][0] < cur_close[0]
                        }
                        if more_fis:
                            active_fis |= more_fis
                            continue
                    break
                return cur_close
        return primary
    if fenced_tokens:
        invalid_fences = {
            fi
            for fi in {f_i for f_i, _ in fenced_tokens}
            if not _is_valid_fenced_block(text, *closed_fence_spans[fi], only_tag=tag_cf)
        }
        if invalid_fences:
            valid_cfs: list[tuple[int, int]] = []
            for fi, sp in enumerate(closed_fence_spans):
                if fi not in invalid_fences:
                    valid_cfs.append(sp)
                else:
                    valid_cfs.extend(
                        _sub_fences_in_broken(
                            text,
                            sp[0],
                            sp[1],
                            lambda b, s, e: not _is_valid_fenced_block(b, s, e, only_tag=tag_cf),
                        )
                    )
            valid_cfs.sort()
            _, re_ic = _strip_stolen_crossline_bt(text, host_open_end, n, valid_cfs, tag_cf)
            outside_spans = {(ts, te) for ts, te, _, _ in outside_tokens}
            unmasked_fenced = [
                tok
                for fi, tok in fenced_tokens
                if (
                    fi in invalid_fences
                    and not any(vfs <= tok[0] and tok[1] <= vfe for vfs, vfe in valid_cfs)
                    and not any(cs <= tok[0] and tok[1] <= ce for cs, ce in re_ic)
                )
            ]
            merged = sorted([*outside_tokens, *unmasked_fenced], key=lambda item: item[0])
            cand = _resolve_close(merged)
            if cand is not None:
                if cand in outside_spans:
                    return cand
                cand_fi = next(
                    (
                        fi
                        for fi in invalid_fences
                        if closed_fence_spans[fi][0] <= cand[0] and cand[1] <= closed_fence_spans[fi][1]
                    ),
                    None,
                )
                if cand_fi is not None:
                    fs, fe = closed_fence_spans[cand_fi]
                    fnl = text.find("\n", fs, fe)
                    f_open = text[fs : fe if fnl < 0 else fnl].lstrip(" \t")
                    f_ch = f_open[0] if f_open and f_open[0] in ("`", "~") else ""
                    c_nl = text.find("\n", cand[1], fe)
                    sub_after = (
                        text[cand[1] : fe]
                        if (cand[1] == 0 or text[cand[1] - 1] == "\n")
                        else (text[c_nl + 1 : fe] if c_nl >= 0 else "")
                    )
                    has_new_open = any(
                        p[0] == f_ch and bool(ln.lstrip(" \t")[p[1] :].strip())
                        for ln in sub_after.split("\n")
                        if (p := _parse_fence_line(ln)) is not None
                    )
                    tail_nl = text.find("\n", cand[1])
                    tail_from_cand = (
                        text[cand[1] :]
                        if (cand[1] == 0 or text[cand[1] - 1] == "\n")
                        else (text[tail_nl + 1 :] if tail_nl >= 0 else "")
                    )
                    if has_new_open and not _has_unclosed_fence_in_tail(tail_from_cand):
                        return cand
    return None


def _strip_host_outside_valid_fences(text: str, issues=None) -> str:
    if "<" not in text:
        return text
    valid_fences = _scan_valid_fence_spans(text)
    top_inline_spans = _top_single_line_inline_spans(text, valid_fences)
    ic_idx = 0
    ic_len = len(top_inline_spans)
    out: list[str] = []
    emit_pos = 0
    pos = 0
    n = len(text)
    while pos < n:
        m = _FENCED_OR_HOST_TOKEN_RE.search(text, pos)
        if m is None:
            break
        start, end = m.span()
        if m.group("fenced") is not None:
            if _is_valid_fenced_block(text, start, end):
                pos = end
            else:
                nl = text.find("\n", start, end)
                pos = (nl + 1) if nl >= 0 else end
            continue
        if m.group("host_close_tag") is not None:
            pos = end
            continue
        while ic_idx < ic_len and top_inline_spans[ic_idx][1] <= start:
            ic_idx += 1
        in_top_inline = (
            ic_idx < ic_len
            and top_inline_spans[ic_idx][0] <= start
            and end <= top_inline_spans[ic_idx][1]
        )
        attrs = m.group("host_attrs") or ""
        if attrs.rstrip().endswith("/"):
            if in_top_inline:
                pos = end
                continue
            if start > emit_pos:
                out.append(text[emit_pos:start])
            emit_pos = pos = end
            continue
        t_cf = m.group("host_open_tag").casefold()
        if in_top_inline:
            cs, ce = top_inline_spans[ic_idx]
            if _is_safe_top_inline_open_tag(text, cs, ce, t_cf, valid_fences, top_inline_spans):
                pos = end
                continue
        if start > emit_pos:
            out.append(text[emit_pos:start])
        close_span = _find_host_close_span(text, end, t_cf)
        if close_span is None:
            if issues is not None:
                issues.append("masked_message")
            emit_pos = n
            break
        emit_pos = pos = close_span[1]
    if emit_pos < n:
        out.append(text[emit_pos:])
    return "".join(out)


def _clean(text, issues=None):
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if text.lstrip().startswith(("# AGENTS.md instructions", "<!-- user-guard:managed:start -->")):
        return ""
    envelope = text.lstrip().startswith("<USER_REQUEST>") and "</USER_REQUEST>" in text
    if envelope:
        text = text.split("<USER_REQUEST>", 1)[1].rsplit("</USER_REQUEST>", 1)[0]
    low = text.casefold()
    if "<skill" in low:
        text = _sub_outside_valid_fences(_FENCED_OR_SKILL_BLOCK_RE, text, lambda _m: "")
    if "<send_user_message_question_reply" in low:
        text = _sub_outside_valid_fences(_FENCED_OR_CODEX_REPLY_RE, text, _format_codex_question_reply)
    for _ in range(8):
        nxt = _strip_host_outside_valid_fences(text, issues)
        if nxt == text:
            break
        text = nxt
    if text.lstrip().startswith(("# AGENTS.md instructions", "<!-- user-guard:managed:start -->")):
        return ""
    unmatched = _METADATA.search(_mask_valid_fences(text))
    if unmatched:
        if not envelope or not text[:unmatched.start()].strip():
            return ""
        # 在客户端明确标出的用户正文中保留首个未知边界之前的文字。
        text = text[:unmatched.start()] + "[REDACTED]"
        if issues is not None:
            issues.append("masked_message")
    return text.strip("\n") if text.strip() else ""


_FINISH_INTERNAL_KEYS = frozenset({"analysis", "reasoning", "thinking", "thought"})
_FINISH_META_KEYS = frozenset({
    "metadata",
    "meta",
    "passthrough",
    "internal_chat_message_metadata_passthrough",
})
_FINISH_HIDDEN_TRUTHY_KEYS = frozenset({
    "hidden",
    "is_hidden",
    "ishidden",
    "internal",
    "is_internal",
    "isinternal",
    "isthought",
    "is_thought",
    "ismeta",
    "is_meta",
    "iscompactsummary",
    "is_compact_summary",
    "synthetic",
    "ignored",
})
_FINISH_POTENTIAL_HIDDEN_KEYS = _FINISH_HIDDEN_TRUTHY_KEYS | frozenset({
    "thought",
    "visible",
    "visibility",
    "channel",
    "type",
    "role",
    "author",
    "source",
})
_FINISH_WS_RE = re.compile(r"\s*")
_FINISH_JSON_KEY_COLON_RE = re.compile(r'(?<!\\)"((?s:\\.|[^"\\])*+)"\s*:\s*')
_FINISH_JSON_STR_VAL_RE = re.compile(r'"(?s:\\.|[^"\\])*+(?:\\|")?')
_FINISH_SINGLE_STR_VAL_RE = re.compile(r"'(?s:\\.|[^'\\])*+(?:\\|')?")
_FINISH_JSON_SCALAR_VAL_RE = re.compile(r"[^\s,}\]]+")
_FINISH_VALID_SCALAR_RE = re.compile(
    r"^(?:true|false|null|-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?)$"
)
_FINISH_TRUNC_SCALAR_RE = re.compile(
    r"^(?:t(?:r(?:u(?:e)?)?)?|f(?:a(?:l(?:s(?:e)?)?)?)?|n(?:u(?:l(?:l)?)?)?|-|-?(?:0|[1-9][0-9]*)(?:\.[0-9]+(?:[eE][+-]?[0-9]*)?|\.\Z|[eE][+-]?[0-9]*)?)$"
)
_HIDDEN_NUM_PREFIX_RE = re.compile(
    r"^([+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+))(?:([eE][+-]?[0-9]+)|[eE][+-]?\Z)?(?=$|[\s,}\]\\'\";])"
)
_QUOTED_HIDDEN_NUM_CLOSED_RE = re.compile(
    r"^([+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+))(?:[eE][+-]?[0-9]+)?\Z"
)
_QUOTED_HIDDEN_NUM_TRUNC_RE = re.compile(
    r"^([+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+))(?:([eE][+-]?[0-9]+)|[eE][+-]?)?\Z"
)
_FINISH_OBJ_TAIL_AFTER_VAL_RE = re.compile(
    r'(?:\Z|\}|,\s*(?:\Z|\}|(?<!\\)"(?s:\\.|[^"\\])*+"(?:\s*:|\s*\Z)|(?<!\\)"(?s:\\.|[^"\\])*+\Z))'
)
_FINISH_ALT_KEY_COLON_RE = re.compile(
    r"""(?s)(?:^|[{,])\s*(?:'((?:\\.|[^'\\])*)'|([A-Za-z_][A-Za-z0-9_.-]*))\s*:"""
)
_FINISH_ESCAPED_KEY_COLON_RE = re.compile(
    r"""\\+(["'])((?s:\\\\|\\u[0-9a-fA-F]{4}|(?!\\+\1).)*?)\\+\1\s*:\s*"""
)
_FINISH_INTER_GAP_RE = re.compile(r"^[{\[,\s]*$")
_FINISH_OBJ_END_GAP_RE = re.compile(r"^[},\s]*$")
_FINISH_ARR_END_GAP_RE = re.compile(r"^[}\],\s]*$")
_LENIENT_ESC_TOKEN_RE = re.compile(
    r"\\(?:"
    r"u([dD][89abAB][0-9a-fA-F]{2})\\u([dD][c-fC-F][0-9a-fA-F]{2})"
    r"|u([0-9a-fA-F]{4})"
    r"|u[0-9a-fA-F]{0,3}\Z"
    r"|\Z"
    r"|(.))",
    re.S,
)


_JSON_CTRL_ESCAPES = {"b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t"}
_CTRL_FOLD_RE = re.compile(r"[\r\n\t\f\x08]")


def _classify_mantissa(mantissa: str) -> str | None:
    if any(c in "123456789" for c in mantissa):
        return "nonzero"
    if any(c == "0" for c in mantissa):
        return "zero"
    return None


def _classify_hidden_num_prefix(s: str) -> str | None:
    m = _HIDDEN_NUM_PREFIX_RE.match(s)
    return _classify_mantissa(m.group(1)) if m is not None else None


def _classify_quoted_hidden_num(sv: str, *, is_closed: bool) -> str | None:
    if not sv:
        return None
    m = (_QUOTED_HIDDEN_NUM_CLOSED_RE if is_closed else _QUOTED_HIDDEN_NUM_TRUNC_RE).match(sv)
    return _classify_mantissa(m.group(1)) if m is not None else None


def _decode_lenient_escape_body(
    body: str,
    *,
    quote: str = '"',
    drop_unknown_bs: bool = False,
    decode_ctrl: bool = True,
) -> str:
    if "\\" not in body:
        return body

    def _repl(m: re.Match[str]) -> str:
        hi, lo, hx, ch = m.group(1), m.group(2), m.group(3), m.group(4)
        if hi is not None and lo is not None:
            return chr(0x10000 + ((int(hi, 16) - 0xD800) << 10) + (int(lo, 16) - 0xDC00))
        if hx is not None:
            cp = int(hx, 16)
            return "\ufffd" if 0xD800 <= cp <= 0xDFFF else chr(cp)
        if ch is None:
            return ""
        if decode_ctrl and ch in _JSON_CTRL_ESCAPES:
            return _JSON_CTRL_ESCAPES[ch]
        if drop_unknown_bs or ch in ('"', "\\", "/") or (quote == "'" and ch == "'"):
            return ch
        return "\\" + ch

    return _LENIENT_ESC_TOKEN_RE.sub(_repl, body)


def _decode_lenient_json_str(raw_tok: str, *, drop_unknown_bs: bool = False) -> tuple[str, bool]:
    if not raw_tok:
        return "", False
    quote = raw_tok[0]
    if quote not in ('"', "'"):
        return raw_tok, False
    bs_tail = len(raw_tok[:-1]) - len(raw_tok[:-1].rstrip("\\")) if len(raw_tok) >= 2 else 0
    closed = len(raw_tok) >= 2 and raw_tok.endswith(quote) and (bs_tail % 2 == 0)
    if quote == '"' and closed:
        try:
            return json.loads(raw_tok, strict=False), True
        except ValueError:
            pass
    body = raw_tok[1:-1] if closed else raw_tok[1:]
    if quote == "'":
        escaped_inner = re.sub(r'(?<!\\)((?:\\\\)*)"', r'\1\\"', body).replace("\\'", "'")
        try:
            return json.loads(f'"{escaped_inner}"', strict=False), closed
        except ValueError:
            pass
    return _decode_lenient_escape_body(body, quote=quote, drop_unknown_bs=drop_unknown_bs), closed


def _match_hidden_str_words(sv: str, words: tuple[str, ...], is_closed: bool) -> bool:
    return (sv in words) if is_closed else bool(sv and any(w.startswith(sv) for w in words))


def _is_hidden_kv(key_cf: str, src: str, start: int = 0) -> bool:
    if key_cf not in _FINISH_POTENTIAL_HIDDEN_KEYS:
        return False
    ns = _FINISH_WS_RE.match(src, start).end()
    if ns >= len(src):
        return False
    ch0 = src[ns]
    if ch0 in ('"', "'"):
        sm = (_FINISH_JSON_STR_VAL_RE if ch0 == '"' else _FINISH_SINGLE_STR_VAL_RE).match(src, ns)
        tok = sm.group(0) if sm is not None else src[ns : ns + 256]
        decoded, is_closed = _decode_lenient_json_str(tok, drop_unknown_bs=True)
        sv = decoded.strip().casefold()
        if key_cf in _FINISH_HIDDEN_TRUTHY_KEYS:
            num_q = _classify_quoted_hidden_num(sv, is_closed=is_closed)
            return num_q == "nonzero" or _match_hidden_str_words(
                sv, ("true", "1", "yes", "on"), is_closed
            )
        if key_cf == "thought":
            num_q = _classify_quoted_hidden_num(sv, is_closed=is_closed)
            return num_q == "nonzero" or _match_hidden_str_words(
                sv, ("true", "1"), is_closed
            )
        if key_cf == "visible":
            num_q = _classify_quoted_hidden_num(sv, is_closed=is_closed)
            return num_q == "zero" or _match_hidden_str_words(
                sv, ("0", "false", "no", "off"), is_closed
            )
        if key_cf == "visibility":
            return _match_hidden_str_words(sv, ("hidden", "internal", "private"), is_closed)
        if key_cf == "channel":
            return _match_hidden_str_words(sv, ("analysis", "thinking", "thought", "reasoning", "internal"), is_closed)
        if key_cf == "type":
            if not is_closed and sv and "cortex_step_type_".startswith(sv):
                return False
            tv = sv.removeprefix("cortex_step_type_")
            return tv.startswith("api-request") or _match_hidden_str_words(
                tv, ("analysis", "thinking", "reasoning", "redacted_thinking", "api-request"), is_closed
            )
        if key_cf in ("role", "author", "source"):
            return _match_hidden_str_words(
                sv, ("system", "developer", "hook", "tool", "reasoning", "analysis", "system_message"), is_closed
            )
        return False
    sm_sc = _FINISH_JSON_SCALAR_VAL_RE.match(src, ns)
    sc_tok = sm_sc.group(0) if sm_sc is not None else ""
    num_v = _classify_hidden_num_prefix(sc_tok)
    if key_cf in _FINISH_HIDDEN_TRUTHY_KEYS or key_cf == "thought":
        if num_v is not None:
            return num_v == "nonzero"
        return bool(re.match(r"(?i)t(?:r(?:u(?:e)?)?)?(?=$|[\s,}\]\\'\";])", sc_tok))
    if key_cf == "visible":
        if num_v is not None:
            return num_v == "zero"
        return bool(re.match(r"(?i)f(?:a(?:l(?:s(?:e)?)?)?)?(?=$|[\s,}\]\\'\";])", sc_tok))
    return False


def _is_sensitive_or_internal_key(key: str) -> bool:
    return bool(store._FIELD.search(key) or key.casefold() in _FINISH_INTERNAL_KEYS)


_FINISH_STR_OVERRIDE_HIDDEN_KEYS = _FINISH_HIDDEN_TRUTHY_KEYS | frozenset({"thought", "visible"})


def _is_hidden_finish_meta_obj(obj, _depth: int = 0) -> bool:
    if not isinstance(obj, dict):
        return False
    if _depth > 64:
        raise RecursionError("meta_depth_exceeded")
    filtered_for_card: dict | None = None
    for k, v in obj.items():
        k_cf = str(k).casefold()
        if isinstance(v, str) and k_cf in _FINISH_STR_OVERRIDE_HIDDEN_KEYS:
            if _is_hidden_kv(k_cf, json.dumps(v, ensure_ascii=False)):
                return True
            if filtered_for_card is None:
                filtered_for_card = dict(obj)
            filtered_for_card.pop(k, None)
        elif isinstance(v, dict) and k_cf in _FINISH_META_KEYS:
            if _is_hidden_finish_meta_obj(v, _depth + 1):
                return True
            if filtered_for_card is None:
                filtered_for_card = dict(obj)
            filtered_for_card.pop(k, None)
    if _hidden(obj if filtered_for_card is None else filtered_for_card):
        return True
    for k, v in obj.items():
        k_cf = str(k).casefold()
        if k_cf in _FINISH_POTENTIAL_HIDDEN_KEYS:
            if isinstance(v, bool):
                if (k_cf == "visible" and not v) or ((k_cf in _FINISH_HIDDEN_TRUTHY_KEYS or k_cf == "thought") and v):
                    return True
            elif isinstance(v, (int, float)):
                if k_cf in _FINISH_HIDDEN_TRUTHY_KEYS or k_cf == "thought":
                    if (isinstance(v, float) and math.isnan(v)) or v != 0:
                        return True
                elif k_cf == "visible":
                    if v == 0:
                        return True
            elif isinstance(v, str) and k_cf not in _FINISH_STR_OVERRIDE_HIDDEN_KEYS:
                if _is_hidden_kv(k_cf, json.dumps(v, ensure_ascii=False)):
                    return True
    return False


def _obj_has_sensitive_or_internal_key(obj) -> bool:
    if isinstance(obj, dict):
        return _is_hidden_finish_meta_obj(obj) or any(
            _is_sensitive_or_internal_key(str(k)) or _obj_has_sensitive_or_internal_key(v)
            for k, v in obj.items()
        )
    if isinstance(obj, list):
        return any(_obj_has_sensitive_or_internal_key(v) for v in obj)
    return False


def _check_escaped_fragment_keys(fragment: str) -> str | None:
    saw_redact = False
    for em in _FINISH_ESCAPED_KEY_COLON_RE.finditer(fragment):
        raw_ekey = re.sub(r"\\+u([0-9a-fA-F]{4})", r"\\u\1", em.group(2))
        ekey = _decode_lenient_escape_body(raw_ekey, drop_unknown_bs=False)
        enorm = _decode_lenient_escape_body(raw_ekey, drop_unknown_bs=True)
        erest = fragment[em.end():].lstrip()
        m_eq = re.match(r"""\\+(["'])""", erest)
        if m_eq is not None:
            q = m_eq.group(1)
            vm = re.match(rf"\\+{re.escape(q)}((?s:\\\\|\\u[0-9a-fA-F]{{4}}|(?!\\+{re.escape(q)}).)*?)(?:\\+{re.escape(q)}|\Z)", erest)
            inner = vm.group(1) if vm is not None else erest[m_eq.end():]
            inner = re.sub(r"\\+u([0-9a-fA-F]{4})", r"\\u\1", inner)
            closed = bool(vm is not None and re.search(rf"\\+{re.escape(q)}\Z", erest[vm.start():vm.end()]))
            erest_check = f'"{inner}"' if closed else f'"{inner}'
        else:
            erest_check = erest
        if _is_hidden_kv(ekey.casefold(), erest_check) or _is_hidden_kv(enorm.casefold(), erest_check):
            return "hidden"
        if _is_sensitive_or_internal_key(ekey) or _is_sensitive_or_internal_key(enorm):
            saw_redact = True
    return "redact" if saw_redact else None


def _check_alt_keys_in_gap(gap: str) -> str | None:
    esc_hit = _check_escaped_fragment_keys(gap)
    if esc_hit == "hidden":
        return "hidden"
    saw_redact = esc_hit == "redact"
    stripped_gap = _FINISH_JSON_STR_VAL_RE.sub(
        lambda m: '"' + (" " * (len(m.group(0)) - 2)) + '"' if len(m.group(0)) >= 2 else " " * len(m.group(0)),
        gap,
    )
    for am in _FINISH_ALT_KEY_COLON_RE.finditer(stripped_gap):
        if am.group(1) is not None:
            akey = _decode_lenient_escape_body(am.group(1), quote="'", drop_unknown_bs=False)
            anorm = _decode_lenient_escape_body(am.group(1), quote="'", drop_unknown_bs=True)
        else:
            akey = anorm = am.group(2)
        if _is_hidden_kv(akey.casefold(), gap, am.end()) or _is_hidden_kv(anorm.casefold(), gap, am.end()):
            return "hidden"
        if _is_sensitive_or_internal_key(akey) or _is_sensitive_or_internal_key(anorm):
            saw_redact = True
    return "redact" if saw_redact else None


def _safe_redact_finish_str(val: str) -> str:
    try:
        return store.redact(val)
    except ValueError:
        return "[REDACTED]"


_FINISH_HIDDEN_FRAG_KEY_RE = re.compile(
    r"""(?i)(?<![A-Za-z0-9_.-])("""
    r"""hidden|is_hidden|ishidden|internal|is_internal|isinternal|"""
    r"""isthought|is_thought|thought|ismeta|is_meta|"""
    r"""iscompactsummary|is_compact_summary|synthetic|ignored|"""
    r"""visible|visibility|channel|type|role|author|source"""
    r""")\\*["']?\s*:\s*"""
)


_FRAG_QUOTE_PREFIX_RE = re.compile(r"""\\+(["'])|(['"])""")
_FRAG_VAL_TOK_RE = re.compile(r"[A-Za-z0-9_.+-]+")
_FRAG_VAL_CLOSE_RE = re.compile(r"""(?:\\*["']|\s*(?:[,}\]]|\Z))""")


def _scan_cand_hidden_kv_fragment(cand: str) -> bool:
    n = len(cand)
    for m in _FINISH_HIDDEN_FRAG_KEY_RE.finditer(cand):
        key_cf = m.group(1).casefold()
        v_pos = m.end()
        if _is_hidden_kv(key_cf, cand, v_pos):
            return True
        ws_end = _FINISH_WS_RE.match(cand, v_pos).end()
        if ws_end >= n:
            continue
        qm = _FRAG_QUOTE_PREFIX_RE.match(cand, ws_end)
        has_q = qm is not None
        vb_pos = _FINISH_WS_RE.match(cand, qm.end() if qm is not None else ws_end).end()
        tm = _FRAG_VAL_TOK_RE.match(cand, vb_pos)
        if tm is None:
            continue
        tok = tm.group(0).casefold()
        after_pos = tm.end()
        at_eof = after_pos >= n
        at_close = not at_eof and bool(_FRAG_VAL_CLOSE_RE.match(cand, after_pos))
        if not (at_eof or at_close):
            continue
        quote_closed = after_pos < n and bool(re.match(r"""\\*["']""", cand[after_pos:])) if has_q else False
        val_closed = quote_closed if has_q else (not at_eof)
        num_t = _classify_quoted_hidden_num(tok, is_closed=val_closed) if has_q else _classify_hidden_num_prefix(tok)
        if key_cf in _FINISH_HIDDEN_TRUTHY_KEYS:
            if num_t == "nonzero" or _match_hidden_str_words(
                tok, ("true", "1", "yes", "on") if has_q else ("true", "1"), val_closed
            ):
                return True
        elif key_cf == "thought":
            if num_t == "nonzero" or _match_hidden_str_words(
                tok, ("true", "1"), val_closed
            ):
                return True
        elif key_cf == "visible":
            if num_t == "zero" or _match_hidden_str_words(
                tok, ("0", "false", "no", "off") if has_q else ("0", "false"), val_closed
            ):
                return True
        elif key_cf == "visibility":
            if _match_hidden_str_words(tok, ("hidden", "internal", "private"), val_closed):
                return True
        elif key_cf == "channel":
            if _match_hidden_str_words(tok, ("analysis", "thinking", "thought", "reasoning", "internal"), val_closed):
                return True
        elif key_cf == "type":
            if val_closed or not "cortex_step_type_".startswith(tok):
                tv = tok.removeprefix("cortex_step_type_")
                if tv.startswith("api-request") or _match_hidden_str_words(
                    tv, ("analysis", "thinking", "reasoning", "redacted_thinking", "api-request"), val_closed
                ):
                    return True
        elif key_cf in ("role", "author", "source"):
            if _match_hidden_str_words(
                tok, ("system", "developer", "hook", "tool", "reasoning", "analysis", "system_message"), val_closed
            ):
                return True
    return False


def _has_hidden_kv_fragment(text: str) -> bool:
    if _scan_cand_hidden_kv_fragment(text):
        return True
    if "\\" not in text:
        return False
    collapsed_u = re.sub(r"\\+u([0-9a-fA-F]{4})", r"\\u\1", text)
    for drop_bs in (False, True):
        cand = _decode_lenient_escape_body(collapsed_u, drop_unknown_bs=drop_bs, decode_ctrl=True)
        if cand != text and _scan_cand_hidden_kv_fragment(cand):
            return True
    return False


def _has_mismatched_brackets(s: str) -> bool:
    stack: list[str] = []
    i = 0
    n = len(s)
    while i < n:
        ch = s[i]
        if ch in ('"', "'"):
            sm = (_FINISH_JSON_STR_VAL_RE if ch == '"' else _FINISH_SINGLE_STR_VAL_RE).match(s, i)
            i = sm.end() if sm is not None else n
            continue
        if ch == "{":
            stack.append("}")
        elif ch == "[":
            stack.append("]")
        elif ch in "}]":
            if not stack or stack[-1] != ch:
                return True
            stack.pop()
        i += 1
    return False


def _is_self_contained_subslice(s: str) -> bool:
    if len(s) < 2 or s[0] not in "{[" or s[-1] not in "}]":
        return False
    stack: list[str] = []
    i = 0
    n = len(s)
    while i < n:
        ch = s[i]
        if ch == '"':
            sm = _FINISH_JSON_STR_VAL_RE.match(s, i)
            if sm is None:
                return False
            tok = sm.group(0)
            bs = len(tok[:-1]) - len(tok[:-1].rstrip("\\")) if len(tok) >= 2 else 0
            if len(tok) < 2 or not tok.endswith('"') or (bs % 2 != 0):
                return False
            i = sm.end()
            continue
        if ch in ("'", "`"):
            return False
        if ch == "{":
            stack.append("}")
        elif ch == "[":
            stack.append("]")
        elif ch in "}]":
            if not stack or stack[-1] != ch:
                return False
            stack.pop()
            if not stack and i != n - 1:
                return False
        i += 1
    return not stack


def _scan_json_container_span(s: str, start: int) -> tuple[int, bool]:
    stack: list[str] = []
    i = start
    n = len(s)
    while i < n:
        ch = s[i]
        if ch == '"':
            sm = _FINISH_JSON_STR_VAL_RE.match(s, i)
            i = sm.end() if sm is not None else n
            continue
        if ch == "{":
            stack.append("}")
        elif ch == "[":
            stack.append("]")
        elif ch in "}]":
            if stack and stack[-1] == ch:
                stack.pop()
                if not stack:
                    return i + 1, False
            else:
                return i + 1, True
        i += 1
    return n, False


def _scan_balanced_json_container(s: str, start: int) -> int:
    return _scan_json_container_span(s, start)[0]


def _apply_merged_spans(src: str, spans: list[tuple[int, int]]) -> str:
    valid = sorted(sp for sp in spans if sp[0] < sp[1])
    if not valid:
        return src
    merged: list[tuple[int, int]] = [valid[0]]
    for ns, ne in valid[1:]:
        cs, ce = merged[-1]
        if ns <= ce:
            merged[-1] = (cs, max(ce, ne))
        else:
            merged.append((ns, ne))
    parts: list[str] = []
    pos = 0
    for ms, me in merged:
        if ms > pos:
            parts.append(src[pos:ms])
        parts.append(store._MASK)
        pos = me
    if pos < len(src):
        parts.append(src[pos:])
    return "".join(parts)


def _redact_ctrl_fold_strict(s: str) -> str:
    if not _CTRL_FOLD_RE.search(s):
        return store.redact(s)
    id_map = [(i, i + 1) for i in range(len(s))]
    _, hits = _redacted_body_spans_for_path(s, id_map)
    if hits is None:
        raise ValueError("unsafe_text")
    if not hits:
        return store.redact(s)
    return store.redact(_apply_merged_spans(s, hits))


def _redact_with_ctrl_fold(s: str) -> str:
    try:
        return _redact_ctrl_fold_strict(s)
    except ValueError:
        return "[REDACTED]"


def _scrub_finish_obj(obj):
    if isinstance(obj, list):
        return [_scrub_finish_obj(x) for x in obj]
    if isinstance(obj, dict):
        clean = {}
        next_number: dict[str, int] = {}
        for k, v in obj.items():
            nk = _redact_ctrl_fold_strict(k) if isinstance(k, str) else k
            if nk in clean or (nk != k and nk in obj):
                base = nk
                num = next_number.get(base, 2)
                while nk in clean or nk in obj:
                    nk = f"{base} ({num})"
                    num += 1
                next_number[base] = num
            clean[nk] = store._MASK if (isinstance(k, str) and store._FIELD.search(k)) else _scrub_finish_obj(v)
        return clean
    return _redact_ctrl_fold_strict(obj) if isinstance(obj, str) else obj


def _decode_lenient_with_map(
    body: str,
    *,
    quote: str = '"',
    drop_unknown_bs: bool = False,
) -> tuple[str, list[tuple[int, int]]]:
    if "\\" not in body:
        return body, [(i, i + 1) for i in range(len(body))]
    chars: list[str] = []
    spans: list[tuple[int, int]] = []
    pos = 0
    for m in _LENIENT_ESC_TOKEN_RE.finditer(body):
        ms, me = m.span()
        for idx in range(pos, ms):
            chars.append(body[idx])
            spans.append((idx, idx + 1))
        hi, lo, hx, ch = m.group(1), m.group(2), m.group(3), m.group(4)
        if hi is not None and lo is not None:
            chars.append(chr(0x10000 + ((int(hi, 16) - 0xD800) << 10) + (int(lo, 16) - 0xDC00)))
            spans.append((ms, me))
        elif hx is not None:
            cp = int(hx, 16)
            chars.append("\ufffd" if 0xD800 <= cp <= 0xDFFF else chr(cp))
            spans.append((ms, me))
        elif ch is not None:
            if ch in _JSON_CTRL_ESCAPES:
                chars.append(_JSON_CTRL_ESCAPES[ch])
                spans.append((ms, me))
            elif drop_unknown_bs or ch in ('"', "\\", "/") or (quote == "'" and ch == "'"):
                chars.append(ch)
                spans.append((ms, me))
            else:
                chars.append("\\")
                spans.append((ms, ms + 1))
                chars.append(ch)
                spans.append((ms + 1, me))
        pos = me
    for idx in range(pos, len(body)):
        chars.append(body[idx])
        spans.append((idx, idx + 1))
    return "".join(chars), spans


def _parse_meta_float(tok: str) -> float:
    v = float(tok)
    if v == 0.0 and any(c in "123456789" for c in tok.partition("e")[0].partition("E")[0]):
        return 1e-300
    return v


def _redacted_body_spans_for_path(
    val: str,
    char_spans: list[tuple[int, int]],
) -> tuple[str, list[tuple[int, int]] | None]:
    mask = store._MASK
    mask_map: list[tuple[int, int] | None] = [None] * len(mask)

    def _apply_re(
        cur_s: str,
        cur_map: list[tuple[int, int] | None],
        pat: re.Pattern[str],
        span_fn,
        out_hits: list[tuple[int, int]],
    ) -> tuple[str, list[tuple[int, int] | None]]:
        matches = list(pat.finditer(cur_s))
        if not matches:
            return cur_s, cur_map
        s_parts: list[str] = []
        m_parts: list[tuple[int, int] | None] = []
        pos = 0
        changed = False
        for m in matches:
            sp = span_fn(m)
            if sp is None:
                continue
            rs, re_ = sp
            if rs < pos or rs >= re_:
                continue
            changed = True
            if rs > pos:
                s_parts.append(cur_s[pos:rs])
                m_parts.extend(cur_map[pos:rs])
            src_pts = [pt for pt in cur_map[rs:re_] if pt is not None]
            if src_pts:
                out_hits.append((min(p[0] for p in src_pts), max(p[1] for p in src_pts)))
            s_parts.append(mask)
            m_parts.extend(mask_map)
            pos = re_
        if not changed:
            return cur_s, cur_map
        if pos < len(cur_s):
            s_parts.append(cur_s[pos:])
            m_parts.extend(cur_map[pos:])
        return "".join(s_parts), m_parts

    def _run_pass(
        cur_s: str,
        cur_map: list[tuple[int, int] | None],
        out_hits: list[tuple[int, int]],
    ) -> tuple[str, list[tuple[int, int] | None]] | None:
        cur_s, cur_map = _apply_re(cur_s, cur_map, store.PRIVATE_KEY_RE, lambda m: m.span(), out_hits)
        if store._PRIVATE_KEY_MARKER_RE.search(cur_s) or "\x00" in cur_s:
            return None
        try:
            cur_s.encode("utf8")
        except UnicodeEncodeError:
            return None
        cur_s, cur_map = _apply_re(
            cur_s,
            cur_map,
            store._LINK,
            lambda m: m.span()
            if ("@" in (u := m.group(0)) or "?" in u or store._SENSITIVE_FRAGMENT_RE.search(u))
            else None,
            out_hits,
        )
        cur_s, cur_map = _apply_re(cur_s, cur_map, store._AUTH_BEARER_RE, lambda m: (m.end(1), m.end()), out_hits)
        cur_s, cur_map = _apply_re(cur_s, cur_map, store._TOKEN_SECRET_RE, lambda m: m.span(), out_hits)
        cur_s, cur_map = _apply_re(cur_s, cur_map, store._CLI_FLAG_SECRET_RE, lambda m: m.span(), out_hits)
        cur_s, cur_map = _apply_re(cur_s, cur_map, store._ENV_KV_SECRET_RE, lambda m: (m.end(1), m.end()), out_hits)
        for pat in (store._HOME, store._LOCATION, store._EMAIL, store._UUID):
            cur_s, cur_map = _apply_re(cur_s, cur_map, pat, lambda m: m.span(), out_hits)
        return cur_s, cur_map

    hit_spans: list[tuple[int, int]] = []
    res1 = _run_pass(val, list(char_spans), hit_spans)
    if res1 is None:
        return "[REDACTED]", None
    cur_s, cur_map = res1
    if _CTRL_FOLD_RE.search(val):
        fold_hits: list[tuple[int, int]] = []
        res_fold = _run_pass(_CTRL_FOLD_RE.sub(" ", val), list(char_spans), fold_hits)
        if res_fold is None:
            return "[REDACTED]", None
        hit_spans.extend(fold_hits)
    if _CTRL_FOLD_RE.search(cur_s):
        folded_s = _CTRL_FOLD_RE.sub(" ", cur_s)
        extra_hits: list[tuple[int, int]] = []
        res2 = _run_pass(folded_s, cur_map, extra_hits)
        if res2 is None:
            return "[REDACTED]", None
        if res2[0] != folded_s:
            cur_s = res2[0]
            hit_spans.extend(extra_hits)
    return cur_s, hit_spans


def _redact_lenient_finish_val(raw_tok: str, decoded_val: str, is_closed: bool, val_clean: bool) -> str:
    red_cur = _redact_with_ctrl_fold(decoded_val)
    if red_cur == "[REDACTED]" or val_clean or "\\" not in raw_tok:
        return red_cur
    has_q = bool(raw_tok and raw_tok[0] in ('"', "'"))
    quote = raw_tok[0] if has_q else '"'
    body = raw_tok[1:-1] if (has_q and is_closed and len(raw_tok) >= 2) else (raw_tok[1:] if has_q else raw_tok)
    keep_val, keep_map = _decode_lenient_with_map(body, quote=quote, drop_unknown_bs=False)
    drop_val, drop_map = _decode_lenient_with_map(body, quote=quote, drop_unknown_bs=True)
    if keep_val == drop_val:
        return red_cur
    _, keep_hits = _redacted_body_spans_for_path(keep_val, keep_map)
    if keep_hits is None:
        return "[REDACTED]"
    _, drop_hits = _redacted_body_spans_for_path(drop_val, drop_map)
    if drop_hits is None:
        return "[REDACTED]"
    all_hits = sorted(sp for sp in (*keep_hits, *drop_hits) if sp[0] < sp[1])
    if not all_hits:
        return red_cur
    merged: list[tuple[int, int]] = [all_hits[0]]
    for ns, ne in all_hits[1:]:
        cs, ce = merged[-1]
        if ns <= ce:
            merged[-1] = (cs, max(ce, ne))
        else:
            merged.append((ns, ne))
    out_parts: list[str] = []
    m_idx = 0
    m_len = len(merged)
    emitted_for = -1
    for ch, (cs, ce) in zip(keep_val, keep_map):
        while m_idx < m_len and merged[m_idx][1] <= cs:
            if emitted_for != m_idx:
                out_parts.append("[REDACTED]")
                emitted_for = m_idx
            m_idx += 1
        if m_idx < m_len and cs < merged[m_idx][1] and ce > merged[m_idx][0]:
            if emitted_for != m_idx:
                out_parts.append("[REDACTED]")
                emitted_for = m_idx
            continue
        out_parts.append(ch)
    while m_idx < m_len:
        if emitted_for != m_idx:
            out_parts.append("[REDACTED]")
            emitted_for = m_idx
        m_idx += 1
    return _redact_with_ctrl_fold("".join(out_parts))


def _scrub_finish_inner(work: str, _depth: int = 0) -> tuple[str, bool, bool]:
    if _depth > 16 or len(work) > store.MAX_DOCUMENT:
        return "[REDACTED]", True, True
    stripped_head = work.lstrip()
    if stripped_head.startswith("["):
        n = len(work)
        pos = len(work) - len(stripped_head) + 1
        kept_elems: list[str] = []
        arr_masked_spans: list[tuple[int, int]] = []
        saw_sensitive = False
        saw_hidden_elem = False
        arr_closed = False
        bad_syntax = False
        need_comma = False
        while True:
            pos = _FINISH_WS_RE.match(work, pos).end()
            if pos >= n:
                break
            if work[pos] == "]":
                arr_closed = True
                if _FINISH_WS_RE.match(work, pos + 1).end() < n:
                    bad_syntax = True
                break
            if need_comma:
                if work[pos] != ",":
                    bad_syntax = True
                    break
                pos = _FINISH_WS_RE.match(work, pos + 1).end()
                if pos >= n:
                    break
                if work[pos] in ",]":
                    bad_syntax = True
                    break
            elif work[pos] == ",":
                bad_syntax = True
                break
            first = work[pos]
            if first in "{[":
                elem_end, sub_mismatched = _scan_json_container_span(work, pos)
                if sub_mismatched:
                    bad_syntax = True
                    break
                elem_slice = work[pos:elem_end]
                if _is_self_contained_subslice(elem_slice):
                    arr_masked_spans.append((pos, elem_end))
                handled = False
                if elem_slice and elem_slice[-1] in "}]":
                    try:
                        sub_obj = json.loads(elem_slice)
                        sub_meta = json.loads(elem_slice, parse_float=_parse_meta_float)
                        if _obj_has_sensitive_or_internal_key(sub_meta):
                            saw_sensitive = True
                        if isinstance(sub_meta, dict) and _is_hidden_finish_meta_obj(sub_meta):
                            saw_hidden_elem = True
                            saw_sensitive = True
                        else:
                            kept_elems.append(
                                json.dumps(
                                    _scrub_finish_obj(_visible_finish_with_meta(sub_obj, sub_meta)),
                                    ensure_ascii=False,
                                )
                            )
                        handled = True
                    except ValueError as exc:
                        if str(exc) == "unsafe_text":
                            return "[REDACTED]", True, True
                    except RecursionError:
                        return "[REDACTED]", True, True
                if not handled:
                    sub_res, sub_sens, sub_corrupt = _scrub_finish_inner(elem_slice, _depth + 1)
                    if sub_sens:
                        saw_sensitive = True
                    if sub_res == "[REDACTED]" or (sub_corrupt and sub_sens):
                        return "[REDACTED]", True, True
                    if sub_res == "" and elem_slice.strip():
                        if not sub_corrupt or _has_hidden_kv_fragment(elem_slice):
                            saw_hidden_elem = True
                        else:
                            bad_syntax = True
                            break
                    else:
                        if sub_corrupt:
                            bad_syntax = True
                            break
                        kept_elems.append(sub_res)
                pos = elem_end
                need_comma = True
            elif first == '"':
                sm = _FINISH_JSON_STR_VAL_RE.match(work, pos)
                if sm is None:
                    bad_syntax = True
                    break
                elem_end = sm.end()
                raw_tok = work[pos:elem_end]
                val_clean = True
                try:
                    decoded_val = json.loads(raw_tok)
                    is_closed = True
                except ValueError:
                    decoded_val, is_closed = _decode_lenient_json_str(raw_tok)
                    if not is_closed and elem_end == n:
                        cand_body = re.sub(r"(?<!\\)((?:\\\\)*)\\(?:u[0-9a-fA-F]{0,3})?\Z", r"\1", raw_tok)
                        try:
                            decoded_val = json.loads(cand_body + '"')
                            val_clean = True
                        except ValueError:
                            val_clean = False
                    else:
                        val_clean = False
                if not (is_closed or (elem_end == n and val_clean)) or not val_clean:
                    bad_syntax = True
                    break
                ns_after = _FINISH_WS_RE.match(work, elem_end).end()
                if ns_after < n and work[ns_after] not in ",]":
                    bad_syntax = True
                    break
                red_val = _redact_lenient_finish_val(raw_tok, decoded_val, is_closed, val_clean)
                dumped = json.dumps(red_val, ensure_ascii=False)
                kept_elems.append(dumped if is_closed else dumped[:-1])
                pos = elem_end
                need_comma = True
            else:
                if first in ("'", "`"):
                    bad_syntax = True
                    break
                vm = _FINISH_JSON_SCALAR_VAL_RE.match(work, pos)
                if vm is None:
                    bad_syntax = True
                    break
                elem_end = vm.end()
                raw_sc = vm.group(0)
                val_clean = bool(
                    _FINISH_VALID_SCALAR_RE.match(raw_sc)
                    if elem_end < n
                    else (raw_sc and _FINISH_TRUNC_SCALAR_RE.match(raw_sc))
                )
                if not val_clean:
                    bad_syntax = True
                    break
                ns_after = _FINISH_WS_RE.match(work, elem_end).end()
                if ns_after < n and work[ns_after] not in ",]":
                    bad_syntax = True
                    break
                kept_elems.append(raw_sc)
                pos = elem_end
                need_comma = True
        if bad_syntax or _has_mismatched_brackets(work):
            if arr_masked_spans:
                arr_parts: list[str] = []
                cur_ap = 0
                for ms, me in arr_masked_spans:
                    arr_parts.append(work[cur_ap:ms])
                    arr_parts.append("{}" if work[ms] == "{" else "[]")
                    cur_ap = me
                arr_parts.append(work[cur_ap:])
                scan_arr = "".join(arr_parts)
            else:
                scan_arr = work
            if _has_hidden_kv_fragment(scan_arr) or _has_hidden_kv_fragment(re.sub(r"[\x00-\x1f]+", "", scan_arr)):
                return "", saw_sensitive, True
            return "[REDACTED]", True, True
        if not kept_elems and saw_hidden_elem:
            return "", saw_sensitive, False
        res_arr = "[" + ", ".join(kept_elems) + ("]" if arr_closed else "")
        scrubbed_arr = _safe_redact_finish_str(res_arr).strip()
        return (scrubbed_arr[:65536] if scrubbed_arr else ""), saw_sensitive, False
    is_obj_like = stripped_head.startswith("{")
    is_container_like = is_obj_like or stripped_head.startswith("[")
    if not is_container_like:
        esc_outer = _check_escaped_fragment_keys(work)
        if esc_outer == "hidden":
            return "", False, True
        if esc_outer == "redact":
            return "[REDACTED]", True, True
    allowed_next = ",}" if is_obj_like else ",}]"
    end_gap_re = _FINISH_OBJ_END_GAP_RE if is_obj_like else _FINISH_ARR_END_GAP_RE
    out: list[str] = []
    masked_sub_spans: list[tuple[int, int]] = []
    brace_stack: list[str] = []
    root_closed = False
    pos = 0
    n = len(work)
    saw_sensitive = False
    saw_bad_gap = False
    lock_redact = False

    def _scan_gap(gap: str, gap_re: re.Pattern[str]) -> bool:
        nonlocal lock_redact, saw_bad_gap, root_closed
        alt = _check_alt_keys_in_gap(gap)
        if alt == "hidden":
            return True
        if alt == "redact":
            lock_redact = True
        if not gap_re.fullmatch(gap) or re.search(r"[\{\[]\s*,|,\s*[,}\]]|\}\s*[\{\"]", gap):
            saw_bad_gap = True
        for ch_g in gap:
            if ch_g == "{":
                if root_closed or (brace_stack and brace_stack[-1] == "}"):
                    saw_bad_gap = True
                brace_stack.append("}")
            elif ch_g == "[":
                if root_closed or (brace_stack and brace_stack[-1] == "}"):
                    saw_bad_gap = True
                brace_stack.append("]")
            elif ch_g in "}]":
                if not brace_stack or brace_stack[-1] != ch_g:
                    saw_bad_gap = True
                else:
                    brace_stack.pop()
                    if not brace_stack:
                        root_closed = True
            elif root_closed and not ch_g.isspace():
                saw_bad_gap = True
        return False

    while pos < n:
        m = _FINISH_JSON_KEY_COLON_RE.search(work, pos)
        if m is None:
            tail_gap = work[pos:]
            if _scan_gap(tail_gap, end_gap_re):
                return "", saw_sensitive, bool(lock_redact or saw_bad_gap or _has_mismatched_brackets(work))
            out.append(tail_gap)
            break
        if m.start() > pos and _scan_gap(work[pos:m.start()], _FINISH_INTER_GAP_RE):
            return "", saw_sensitive, bool(lock_redact or saw_bad_gap or _has_mismatched_brackets(work))
        if not is_container_like or root_closed or not brace_stack or brace_stack[-1] != "}":
            saw_bad_gap = True
        raw_key = m.group(1)
        key_bad_esc = False
        try:
            decoded_key = norm_key = json.loads(f'"{raw_key}"')
        except ValueError:
            key_bad_esc = True
            decoded_key = _decode_lenient_escape_body(raw_key, drop_unknown_bs=False)
            norm_key = _decode_lenient_escape_body(raw_key, drop_unknown_bs=True)
        v_start = m.end()
        key_cf, norm_cf = decoded_key.casefold(), norm_key.casefold()
        if _is_hidden_kv(key_cf, work, v_start) or (norm_cf != key_cf and _is_hidden_kv(norm_cf, work, v_start)):
            return "", saw_sensitive, bool(lock_redact or saw_bad_gap or _has_mismatched_brackets(work))
        is_sens = _is_sensitive_or_internal_key(decoded_key) or (
            norm_key != decoded_key and _is_sensitive_or_internal_key(norm_key)
        )
        if is_sens:
            saw_sensitive = True
            if key_bad_esc:
                lock_redact = True
        elif key_bad_esc:
            saw_bad_gap = True
        key_prefix = (
            work[pos:m.start()]
            + json.dumps(_redact_lenient_finish_val(f'"{raw_key}"', decoded_key, True, not key_bad_esc), ensure_ascii=False)
            + work[m.end(1) + 1 : v_start]
            if "\\" in raw_key
            else work[pos:v_start]
        )
        if v_start >= n:
            out.append(key_prefix)
            if is_sens:
                out.append('"[REDACTED]"')
            break
        first = work[v_start]
        if first == '"':
            sm = _FINISH_JSON_STR_VAL_RE.match(work, v_start)
            if sm is None:
                lock_redact = True
                pos = v_start + 1
                continue
            val_end = sm.end()
            raw_tok = work[v_start:val_end]
            val_clean = True
            decoded_val = ""
            try:
                decoded_val = json.loads(raw_tok)
                is_closed = True
            except ValueError:
                decoded_val, is_closed = _decode_lenient_json_str(raw_tok)
                if not is_closed and val_end == n:
                    cand_body = re.sub(r"(?<!\\)((?:\\\\)*)\\(?:u[0-9a-fA-F]{0,3})?\Z", r"\1", raw_tok)
                    try:
                        decoded_val = json.loads(cand_body + '"')
                        val_clean = True
                    except ValueError:
                        val_clean = False
                else:
                    val_clean = False
            val_struct_ok = is_closed or (val_end == n and val_clean)
            out.append(key_prefix)
            if is_sens:
                out.append('"[REDACTED]"')
            else:
                red_val = _redact_lenient_finish_val(raw_tok, decoded_val, is_closed, val_clean)
                dumped = json.dumps(red_val, ensure_ascii=False)
                out.append(dumped if is_closed else dumped[:-1])
        elif first in "{[":
            val_end, sub_mismatched = _scan_json_container_span(work, v_start)
            if sub_mismatched:
                saw_bad_gap = True
            sub_slice = work[v_start:val_end]
            val_clean = False
            out.append(key_prefix)
            if is_sens:
                out.append('"[REDACTED]"')
                if val_end <= n and sub_slice and sub_slice[-1] in "}]":
                    try:
                        json.loads(sub_slice)
                        val_clean = True
                    except (ValueError, RecursionError):
                        pass
            else:
                is_meta_key = (
                    key_cf in _FINISH_META_KEYS
                    or norm_cf in _FINISH_META_KEYS
                    or key_cf in ("payload", "message", "userinput", "plannerresponse")
                    or norm_cf in ("payload", "message", "userinput", "plannerresponse")
                )
                if not is_meta_key and not saw_bad_gap and not lock_redact and _is_self_contained_subslice(sub_slice):
                    masked_sub_spans.append((v_start, val_end))
                handled = False
                if val_end <= n and sub_slice and sub_slice[-1] in "}]":
                    try:
                        sub_obj = json.loads(sub_slice)
                        sub_meta = json.loads(sub_slice, parse_float=_parse_meta_float)
                        val_clean = True
                        if _obj_has_sensitive_or_internal_key(sub_meta):
                            saw_sensitive = True
                        if isinstance(sub_meta, dict) and _is_hidden_finish_meta_obj(sub_meta):
                            if is_meta_key:
                                return "", saw_sensitive, bool(lock_redact or saw_bad_gap or _has_mismatched_brackets(work))
                            saw_sensitive = True
                            out.append("{}")
                        else:
                            out.append(
                                json.dumps(
                                    _scrub_finish_obj(_visible_finish_with_meta(sub_obj, sub_meta)),
                                    ensure_ascii=False,
                                )
                            )
                        handled = True
                    except ValueError as exc:
                        if str(exc) == "unsafe_text":
                            lock_redact = True
                            handled = True
                    except RecursionError:
                        lock_redact = True
                        handled = True
                if not handled:
                    sub_res, sub_sens, sub_corrupt = _scrub_finish_inner(sub_slice, _depth + 1)
                    if sub_sens:
                        saw_sensitive = True
                    if sub_corrupt:
                        saw_bad_gap = True
                    if sub_res == "" and sub_slice.strip():
                        if is_meta_key:
                            return "", saw_sensitive, bool(lock_redact or saw_bad_gap or _has_mismatched_brackets(work))
                        saw_sensitive = True
                        sub_res = "[]" if first == "[" else "{}"
                    elif sub_res == "[REDACTED]":
                        lock_redact = True
                    out.append(sub_res)
            val_struct_ok = val_clean
        else:
            vm = None if first in ("'", "`") else _FINISH_JSON_SCALAR_VAL_RE.match(work, v_start)
            if vm is None:
                if is_sens:
                    lock_redact = True
                else:
                    saw_bad_gap = True
                    out.append(key_prefix)
                pos = v_start + 1
                continue
            val_end = vm.end()
            raw_sc = vm.group(0)
            val_clean = bool(
                _FINISH_VALID_SCALAR_RE.match(raw_sc)
                if val_end < n
                else (raw_sc and _FINISH_TRUNC_SCALAR_RE.match(raw_sc))
            )
            val_struct_ok = val_clean
            out.append(key_prefix)
            out.append('"[REDACTED]"' if is_sens else work[v_start:val_end])
        if val_end < n:
            ns_after = _FINISH_WS_RE.match(work, val_end).end()
            if is_sens:
                if not val_clean or not _FINISH_OBJ_TAIL_AFTER_VAL_RE.match(work, ns_after):
                    lock_redact = True
            elif not val_struct_ok or (ns_after < n and work[ns_after] not in allowed_next):
                saw_bad_gap = True
        elif not val_struct_ok:
            if is_sens:
                lock_redact = True
            elif first not in ("{", "["):
                saw_bad_gap = True
        pos = val_end
    if not lock_redact and not saw_bad_gap and _has_mismatched_brackets(work):
        saw_bad_gap = True
    if lock_redact or saw_bad_gap:
        if masked_sub_spans:
            parts: list[str] = []
            cur_p = 0
            for ms, me in masked_sub_spans:
                parts.append(work[cur_p:ms])
                parts.append("{}" if work[ms] == "{" else "[]")
                cur_p = me
            parts.append(work[cur_p:])
            scan_work = "".join(parts)
        else:
            scan_work = work
        if _has_hidden_kv_fragment(scan_work) or _has_hidden_kv_fragment(re.sub(r"[\x00-\x1f]+", "", scan_work)):
            return "", saw_sensitive, True
        return "[REDACTED]", True, True
    scrubbed_text = _safe_redact_finish_str("".join(out)).strip()
    return (scrubbed_text[:65536] if scrubbed_text else ""), saw_sensitive, False


def _scrub_malformed_finish_json(s: str, _depth: int = 0) -> str:
    return _scrub_finish_inner(s, _depth)[0]


def _visible_finish_payload(value):
    """工作流的结构化交付可能同时含可见结论与标为内部的子记录。"""
    if isinstance(value, dict):
        return {
            k: _visible_finish_payload(v) for k, v in value.items()
            if k.casefold() not in _FINISH_INTERNAL_KEYS
            and not (isinstance(v, dict) and _is_hidden_finish_meta_obj(v))
        }
    if isinstance(value, list):
        return [_visible_finish_payload(v) for v in value if not (isinstance(v, dict) and _is_hidden_finish_meta_obj(v))]
    return value


def _visible_finish_with_meta(val, meta_val):
    if isinstance(val, dict) and isinstance(meta_val, dict):
        return {
            k: _visible_finish_with_meta(v, meta_val.get(k, v))
            for k, v in val.items()
            if k.casefold() not in _FINISH_INTERNAL_KEYS
            and not (isinstance(mv := meta_val.get(k, v), dict) and _is_hidden_finish_meta_obj(mv))
        }
    if isinstance(val, list) and isinstance(meta_val, list) and len(val) == len(meta_val):
        return [
            _visible_finish_with_meta(v, mv)
            for v, mv in zip(val, meta_val)
            if not (isinstance(mv, dict) and _is_hidden_finish_meta_obj(mv))
        ]
    return _visible_finish_payload(val)


def _extract_finish_text(tool_map: dict) -> str:
    """提取子代理显式终态交付工具 finish 的结构化结论（经键值脱敏，不触碰普通文件或命令工具参数）。"""
    fn = _mapping(tool_map.get("function"))
    tname = _text(
        tool_map.get("name") or tool_map.get("tool") or tool_map.get("toolName") or tool_map.get("tool_name") or fn.get("name")
    ).strip().casefold()
    try:
        if tname != "finish" or _is_hidden_finish_meta_obj(tool_map) or _is_hidden_finish_meta_obj(fn):
            return ""
    except RecursionError:
        return "[REDACTED]"
    raw_args = None
    for container in (tool_map, fn):
        for key in ("args", "arguments", "input"):
            if container.get(key) is not None:
                raw_args = container[key]
                break
        if raw_args is not None:
            break
    if raw_args is None:
        return ""
    parsed_obj = raw_args
    meta_obj = raw_args
    if isinstance(raw_args, str):
        s = raw_args.strip()
        if not s:
            return ""
        try:
            parsed_obj = json.loads(s)
            meta_obj = json.loads(s, parse_float=_parse_meta_float)
        except (ValueError, RecursionError):
            return _scrub_malformed_finish_json(s)
    if isinstance(parsed_obj, (dict, list)):
        try:
            if isinstance(meta_obj, dict) and _is_hidden_finish_meta_obj(meta_obj):
                return ""
            parsed_obj = _visible_finish_with_meta(parsed_obj, meta_obj)
            if not parsed_obj:
                return ""
            if isinstance(parsed_obj, dict) and set(parsed_obj.keys()) <= {"response", "result", "summary"} and len(parsed_obj) == 1:
                only_val = next(iter(parsed_obj.values()))
                if isinstance(only_val, str) and only_val.strip():
                    return _redact_with_ctrl_fold(only_val.strip())[:65536]
            scrubbed = _scrub_finish_obj(parsed_obj)
            return json.dumps(scrubbed, ensure_ascii=False, indent=2)[:65536]
        except (ValueError, RecursionError):
            return "[REDACTED]"
    if isinstance(parsed_obj, str) and parsed_obj.strip():
        return _redact_with_ctrl_fold(parsed_obj.strip())[:65536]
    return ""


def _filter_user_content_blocks(raw, *records):
    """结合 content_item_kinds 与 content_item_metadata.provenance 过滤非用户分块（如 skills.* 注入）。"""
    kind_lists: list[list] = []
    has_item_meta = False
    for record in records:
        if not isinstance(record, dict):
            continue
        for meta in (
            record,
            record.get("metadata"),
            record.get("internal_chat_message_metadata_passthrough"),
        ):
            if not isinstance(meta, dict):
                continue
            if "content_item_metadata" in meta:
                has_item_meta = True
            if "content_item_kinds" in meta:
                kinds = meta["content_item_kinds"]
                if not isinstance(raw, list) or not isinstance(kinds, list) or len(raw) != len(kinds):
                    return []
                kind_lists.append(kinds)
    if not kind_lists:
        return card_events.user_blocks(raw, *records)
    kinds_ok = [
        all(isinstance(kl[i], str) and kl[i].startswith("user") for kl in kind_lists)
        for i in range(len(raw))
    ]
    if not any(kinds_ok):
        return []
    if all(kinds_ok):
        return card_events.user_blocks(raw, *records)
    if not has_item_meta:
        return [blk for i, blk in enumerate(raw) if kinds_ok[i]]
    # 同时存在两类分块标注时，逐项核验 provenance 与 kinds 双重条件。
    checked = card_events.user_blocks(raw, *records)
    if not checked:
        return []
    allowed_ids = {id(blk) for blk in checked}
    return [blk for i, blk in enumerate(raw) if kinds_ok[i] and id(blk) in allowed_ids]


def _blocks(raw, *user_records):
    if user_records:
        raw = _filter_user_content_blocks(raw, *user_records)
    if isinstance(raw, str):
        return [("text", raw)]
    if not isinstance(raw, list):
        return []
    parts = []
    for item in raw:
        if isinstance(item, str):
            parts.append(("text", item))
            continue
        block = _mapping(item)
        kind = block.get("type", "text")
        if block.get("thought") or _hidden(block):
            continue
        if "functionCall" in block or kind in ("tool_use", "tool_call", "function_call", "custom_tool_call"):
            ref = _mapping(block.get("functionCall")) or block
            parts.append(("tool", _text(ref.get("name") or ref.get("tool") or ref.get("toolName"))))
            if not user_records:
                fin_txt = _extract_finish_text(ref)
                if fin_txt:
                    parts.append(("text", fin_txt))
        elif kind in ("tool_result", "function_response", "function_call_output", "custom_tool_call_output"):
            parts.append(("tool", ""))
        elif user_records:
            parts.extend(("text", text) for text in card_events.user_texts([block]))
        elif kind in ("text", "input_text", "output_text") and isinstance(block.get("text"), str):
            parts.append(("text", block["text"]))
    return parts


def _decode(rec, *envelopes):
    """拆分原始记录为有序的可见文本和工具名，未知类型不猜测内容。"""
    kind = _text(rec.get('type'))
    if _hidden(rec):
        return []
    role = _text(rec.get('role') or rec.get('author')).lower()
    raw = rec.get('content', rec.get('parts'))
    msg = _mapping(rec.get('message'))
    if card_events.kind(rec) == "generic":
        # 只有遍历同一转录时才能核实提问调用。孤立的工具返回不得当作真人发言。
        return []
    request = card_events.agy_input(rec)
    if request is not None:
        return [(request.role, request.text)] if request.role else []
    if kind in ("response_item", "event_msg"):
        payload = _mapping(rec.get("payload"))
        if _hidden(payload):
            return []
        if kind == "event_msg":
            if payload.get("type") == "agent_message" and _text(payload.get("message")):
                return [("assistant", payload["message"])]
            if payload.get("type") == "user_message":
                raw = _filter_user_content_blocks(payload.get("message"), rec, payload)
                return [("user", text) for text in card_events.user_texts(raw)]
            return []
        if payload.get('type') in ('function_call', 'custom_tool_call', 'function_call_output', 'custom_tool_call_output'):
            return _blocks([payload])
        return _decode(payload, rec) if payload.get('type') in ('message', None) else []
    if msg and card_events.kind(rec) in ("", "user", "assistant", "human", "model", "agent", "message"):
        raw = msg.get("content")
        role = _text(msg.get("role") or kind).lower()
        if _hidden(msg):
            return []
    elif card_events.kind(rec) in ("planner_response", "model_response") or rec.get("plannerResponse"):
        pr = _mapping(rec.get("plannerResponse"))
        if _hidden(pr):
            return []
        parts = [("assistant", _text(pr.get("response") or pr.get("text") or pr.get("content") or raw or rec.get("text")))]
        raw_tools = next(
            (
                val
                for val in (pr.get("toolCalls"), pr.get("tool_calls"), rec.get("toolCalls"), rec.get("tool_calls"))
                if isinstance(val, list) and val
            ),
            [],
        )
        tool_list = list(raw_tools)
        if not tool_list and isinstance(pr.get("toolCall") or rec.get("toolCall"), dict):
            tool_list = [pr.get("toolCall") or rec.get("toolCall")]
        finish_chunks = []
        for tool in tool_list:
            tmap = _mapping(tool)
            fn = _mapping(tmap.get("function"))
            if _hidden(tmap) or _hidden(fn):
                continue
            parts.append(("tool", _text(tmap.get("name") or tmap.get("toolName") or tmap.get("tool_name") or fn.get("name"))))
            fin_txt = _extract_finish_text(tmap)
            if fin_txt:
                finish_chunks.append(fin_txt)
        if finish_chunks:
            joined_fin = "\n\n".join(finish_chunks)
            if parts and parts[0][0] == "assistant" and not parts[0][1].strip():
                parts[0] = ("assistant", joined_fin)
            else:
                parts.append(("assistant", joined_fin))
        return parts
    elif kind in _DSH_VISIBLE:
        obj = _mapping(rec.get("data"))
        if _hidden(obj) or _hidden(_mapping(obj.get("message"))):
            return []
        if kind == "tool/call":
            return [("tool", _text(obj.get("name")))]
        role = kind.split("/")[0]
        if kind == "user/message":
            src_kind = _text(_mapping(obj.get("source")).get("kind")).strip().casefold()
            if src_kind in _DSH_RECEIPT_SOURCES:
                role = "receipt"
            elif src_kind not in _DSH_HUMAN_USER_SOURCES:
                return []
        msg = _mapping(obj.get("message"))
        envelopes = (*envelopes, obj)
        raw = msg.get("content")
        if raw is None:
            raw = obj.get("content")
        if raw is None and not isinstance(obj.get("message"), dict):
            raw = obj.get("message")
        if raw is None and role == "receipt":
            raw = obj.get("summary")
    elif "user_prompt" in rec:
        role, raw = "user", rec["user_prompt"]
    elif "assistant_response" in rec:
        role, raw = "assistant", rec["assistant_response"]
    elif not role and kind in ("user", "assistant", "human"):
        role = kind
    role = {"human": "user", "model": "assistant", "agent": "assistant"}.get(role, role)
    if role not in ("user", "assistant", "receipt"):
        return []
    parts = []
    sources = (*envelopes, rec, msg) if role == "user" else ()
    for typ, text in _blocks(raw, *sources):
        if typ == 'tool':
            parts.append((typ, text))
        elif parts and parts[-1][0] == role:
            parts[-1] = (role, parts[-1][1] + '\n' + text)
        else:
            parts.append((role, text))
    return parts


def _denied_cwd(paths, exclusions):
    # 路径来自会话元数据，只作词法与段落 glob 比较。不得跟随链接或打开记录中提到的目录。
    return bool(exclusions) and any(
        store.is_excluded_path(p, exclusions)
        for p in paths if _text(p))


_AGY_TOOL_PATH_KEYS = (
    "Cwd",
    "cwd",
    "DirectoryPath",
    "SearchDirectory",
    "SearchPath",
    "AbsolutePath",
    "TargetFile",
    "FilePath",
    "workspacePath",
    "workspace_path",
)


def _decode_file_uri_path(raw: str) -> str:
    s = raw.strip()
    if not s.lower().startswith("file://"):
        return s
    try:
        from urllib.parse import unquote
        parsed = urlsplit(s)
        p = unquote(parsed.path or "")
        if re.match(r"^/[A-Za-z]:/", p):
            p = p[1:]
        return p
    except ValueError:
        return ""


def _agy_tool_paths(row) -> list[str]:
    out: list[str] = []
    pr = _mapping(row.get("plannerResponse"))
    tool_objs: list[dict] = []
    for container in (row, pr):
        if isinstance(container.get("toolCall"), dict):
            tool_objs.append(container["toolCall"])
        for key in ("toolCalls", "tool_calls"):
            if isinstance(container.get(key), list):
                tool_objs.extend(t for t in container[key] if isinstance(t, dict))
    for tmap in tool_objs:
        fn = _mapping(tmap.get("function"))
        for src in (tmap, fn):
            for akey in ("args", "arguments", "input"):
                aval = src.get(akey)
                if isinstance(aval, str) and aval.strip().startswith("{"):
                    try:
                        aval = json.loads(aval)
                    except (ValueError, RecursionError):
                        aval = None
                if isinstance(aval, dict):
                    for pkey in _AGY_TOOL_PATH_KEYS:
                        pval = aval.get(pkey)
                        if isinstance(pval, str) and pval.strip() and "\x00" not in pval:
                            cand = _decode_file_uri_path(pval)
                            if cand and Path(os.path.normpath(cand)).is_absolute():
                                out.append(cand)
    for container in (row, _mapping(row.get("metadata")), _mapping(row.get("userInput"))):
        for ukey in ("workspaceUris", "workspace_uris", "corpusNames"):
            uval = container.get(ukey)
            if isinstance(uval, list):
                for item in uval:
                    if isinstance(item, str) and item.strip() and "\x00" not in item:
                        cand = _decode_file_uri_path(item)
                        if cand and Path(os.path.normpath(cand)).is_absolute():
                            out.append(cand)
    return out


def _event_directories(row):
    """转录与数据库均须核对外层、元数据与消息载荷中的显式工作目录。"""
    detail, payload = _mapping(row.get("data")), _mapping(row.get("payload"))
    meta_obj, ui_obj = _mapping(row.get("metadata")), _mapping(row.get("userInput"))
    return (
        row.get("cwd"),
        detail.get("cwd"),
        row.get("project_path"),
        row.get("workspacePath"),
        row.get("workspace_path"),
        payload.get("cwd"),
        detail.get("project_path"),
        detail.get("workspacePath"),
        payload.get("project_path"),
        payload.get("workspacePath"),
        meta_obj.get("cwd"),
        meta_obj.get("workspacePath"),
        meta_obj.get("workspace_path"),
        ui_obj.get("cwd"),
        ui_obj.get("workspacePath"),
    )


def parse(records, meta, issues, *, exclusions=(), echoes=None, with_origin=False):
    """同一轮以带来源的用户消息为准，保留仅有事件的旧记录和连续相同发言。"""
    echoes = echoes or card_events.UserEchoes()
    pending = []
    size = 0
    for fallback, event in _visible_events(records, meta, issues, exclusions, echoes, with_origin):
        if not echoes.accepts(fallback):
            meta.setdefault("_echoes", set()).add(store.digest(*event[:2]))
            continue
        if fallback is None and not pending:
            yield event
            continue
        # 前置回显须等待其来源。只保留已筛选的可见事件，不缓存原转录或工具数据。
        size += len(event[1].encode("utf8")) + 128
        if size > store.MAX_DOCUMENT:
            raise ValueError("oversize_session")
        pending.append((fallback, event))
    for fallback, event in pending:
        if echoes.accepts(fallback):
            yield event
        else:
            meta.setdefault("_echoes", set()).add(store.digest(*event[:2]))


def _visible_events(records, meta, issues, exclusions, echoes, with_origin):
    """只投影可见文本、工具名和记录归属，用户事件能否采用由上层统一裁定。"""
    previous = None
    inherited = None
    foreign = False
    saw_human_user = False
    non_subagent_fork = False
    cards = card_events.CardTracker(meta.get("sid", ""))
    seen_inputs = {}
    issue_count = len(issues)
    for row in records:
        # 行读取器遇到损坏或过大的记录时会跳过该行并登记问题，不能再假定两行相邻。
        if len(issues) != issue_count:
            cards.reset()
            issue_count = len(issues)
        if not isinstance(row, dict):
            cards.reset()
            issues.append("invalid_event")
            continue
        kind = row.get("type")
        header = _mapping(row.get("payload")) if kind == "session_meta" else {}
        detail = _mapping(row.get("data"))
        directories = (header.get("cwd"), *_event_directories(row))
        if _denied_cwd(directories, exclusions):
            meta["_denied"] = True
        try:
            sid = card_events.declared_session_id(row)
        except ValueError:
            cards.reset()
            issues.append("mixed_session")
            inherited = None
            if kind == "session_meta":
                foreign = True
            continue
        if foreign and (not sid or kind != "session_meta"):
            continue
        if sid and meta.setdefault("sid", sid) != sid:
            cards.reset()
            # 父头须与原始会话目录一致。登记的项目根和 Stop 事件目录都不能充当父链证据。
            if (kind == "session_meta" and sid == inherited
                    and all(_text(value) and meta.get("cwd") and Path(value) == Path(meta["cwd"])
                            for value in directories if value)):
                inherited = _text(header.get("forked_from_id") or header.get("parent_thread_id"))
                continue
            issues.append("mixed_session")
            inherited = None
            if kind == "session_meta":
                foreign = True
            continue
        foreign = False
        inherited = (_text(header.get("forked_from_id") or header.get("parent_thread_id"))
                     if kind == "session_meta" else None)
        # 首个工作目录供父链和全局转录归属核对。交付时复查所有后续目录。
        for directory in directories:
            if _text(directory):
                meta.setdefault("_directories", {})[os.path.normpath(directory)] = None
        t_paths = _agy_tool_paths(row)
        if t_paths:
            if _denied_cwd(t_paths, exclusions):
                meta["_denied"] = True
            else:
                seen_tp = meta.setdefault("_tool_paths", [])
                if len(seen_tp) < 128:
                    seen_tp.extend(t_paths[: 128 - len(seen_tp)])
        origin = {} if with_origin else None
        for key, values in {
            "cwd": directories,
            "remote": [_mapping(header.get("git")).get("repository_url"), row.get("repository_url")],
            "branch": [_mapping(header.get("git")).get("branch"), row.get("gitBranch"), row.get("branch")],
            "parent": [
                header.get("parent_thread_id"),
                header.get("forked_from_id"),
                row.get("parentSessionId"),
                row.get("parent_session_id"),
                row.get("parentSession"),
            ],
        }.items():
            value = next((_text(x) for x in values if _text(x)), None)
            if value:
                if with_origin and key in ("cwd", "remote"):
                    origin[key] = value
                if key == "branch":
                    meta[key] = value
                else:
                    meta.setdefault(key, value)
        dsh_origin = _text(row.get("origin")).strip().casefold() if kind == "session" else ""
        dsh_depth = row.get("delegationDepth") if kind == "session" else 0
        dsh_is_subagent = (
            dsh_origin == "subagent"
            or (isinstance(dsh_depth, int) and not isinstance(dsh_depth, bool) and dsh_depth > 0)
        )
        if kind == "session" and dsh_origin in ("side", "rewind") and not dsh_is_subagent:
            non_subagent_fork = True
        parent_implies_subagent = bool(meta.get("parent")) and not non_subagent_fork
        if (
            row.get("isSidechain")
            or row.get("agentId")
            or row.get("agent_id")
            or dsh_is_subagent
            or parent_implies_subagent
            or _mapping(header.get("source")).get("subagent")
        ):
            meta["subagent"] = True
        if not saw_human_user and card_events.kind(row) == "system_message":
            sys_txt = _text(row.get("content") or row.get("message") or row.get("text"))
            if "<SYSTEM_MESSAGE>" in sys_txt or "You have just started. Your assignment" in sys_txt or row.get("step_index", 0) in (0, "0"):
                m_sys = _AGY_DELEGATED_SYS_RE.search(sys_txt)
                if m_sys:
                    meta["subagent"] = True
                    meta.setdefault("parent", m_sys.group(1))
        stamp = _time(
            row.get("timestamp")
            or row.get("time")
            or row.get("createdAt")
            or header.get("timestamp")
            or row.get("created_at_ms")
            or row.get("created_at")
            or detail.get("timestamp")
        )
        if stamp:
            meta.setdefault("stamp", stamp)
        branch = card_events.sidechain(row) or card_events.subagent(row)
        # 先核对会话和排除目录，再跳过同一步重发。重发行不能清除待答的提问。
        step = row.get("step_index")
        if isinstance(step, str) and step.strip().isascii() and step.strip().isdigit():
            step = step.strip().lstrip("0") or "0"
        elif type(step) is int and step >= 0:
            step = str(step)
        else:
            step = None
        if step is not None and not branch and (request := card_events.agy_input(row)) and request.role == "user":
            key = store.digest(step, request.text)
            if key in seen_inputs:
                continue
            if len(seen_inputs) >= 4096:
                seen_inputs.pop(next(iter(seen_inputs)))
            seen_inputs[key] = None
        fallback = None if branch else echoes.observe(row)
        try:
            reply = cards.observe(row)
            if reply and reply.answer:
                events = [("user", "【提问卡选择】\nA1: " + reply.answer)]
            else:
                events = _decode(row)
        except (TypeError, ValueError, RecursionError):
            issues.append("invalid_event")
            continue
        for role, text in events:
            body = _safe_message(_clean(text, issues), issues)
            if role == "tool":
                if not body:
                    body = "工具返回结果"
                else:
                    tool = body if re.fullmatch(r"[\w.-]{1,100}", body) else "工具"
                    body = "调用工具: " + tool
            elif not body:
                continue
            if role == "user" and branch:
                role = "agent_input"
            if role == "user" and body.startswith("<subagent_notification>"):
                role = "receipt"
            if role == "user":
                saw_human_user = True
            if (role == "assistant" and kind in ("event_msg", "response_item") and previous and
                    previous[0] in ("event_msg", "response_item") and previous[0] != kind and previous[1:] == (role, body)):
                previous = None
                continue
            previous = (kind, role, body)
            event = (role, body, stamp, meta.get("branch", ""))
            yield fallback, (*event, origin) if with_origin else event


def read_events(path, decompress, issues):
    target = store.safe_path(path)
    fs_target = store.core.win_fs_path(target)
    before = store.regular(target)
    suffix = target.suffix.casefold()
    if suffix == ".json":
        doc = json.loads(store.read_bytes(target).decode("utf-8-sig"))
        if isinstance(doc, dict):
            yield doc
            for field in ("messages", "steps", "events"):
                if isinstance(doc.get(field), list):
                    yield from doc[field]
                    break
        elif isinstance(doc, list):
            yield from doc
        else:
            issues.append("invalid_transcript")
        return
    issue_mark = len(issues)
    if suffix in (".zstd", ".zst"):
        lines = decompress(target, issues)
    else:
        lines = None
    def decode(lines):
        for line in lines:
            if not line.strip():
                continue
            try:
                yield json.loads(line)
            except (ValueError, UnicodeError, RecursionError):
                issues.append("malformed_record")
    if lines is None:
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        with os.fdopen(os.open(fs_target, flags), "rb") as stream:
            if not os.path.samestat(before, os.fstat(stream.fileno())):
                raise ValueError("source_changed")
            yield from decode(store.stream_bounded_lines(stream, issues, max_total_bytes=store.MAX_DOCUMENT))
    else:
        yield from decode(lines)
    new_issues = issues[issue_mark:]
    if "oversize_session" in new_issues:
        raise ValueError("oversize_session")
    if "unreadable_compressed" in new_issues:
        raise ValueError("unreadable_compressed")
    after = store.regular(target)
    if not os.path.samestat(before, after) or (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        raise ValueError("source_changed")


def _dsh_home():
    return store.policy_path(os.environ.get('DSH_HOME') or Path.home() / '.dsh')


def _opencode_data_dir():
    override = os.environ.get("OPENCODE_DATA_DIR", "").strip()
    if override:
        return store.policy_path(override)
    if os.name != "nt":
        xdg = os.environ.get("XDG_DATA_HOME", "").strip()
        if xdg:
            return store.policy_path(Path(xdg) / "opencode")
    return store.policy_path(Path.home() / ".local/share/opencode")


def roots():
    home = store.policy_path(Path.home())
    codex = store.policy_path(os.environ.get('CODEX_HOME') or home / '.codex')
    claude = store.policy_path(os.environ.get("CLAUDE_CONFIG_DIR") or home / '.claude')
    folders = [('codex', codex / 'sessions'), ('codex', codex / 'archived_sessions'),
              ('claude', claude / 'projects'), ('dsh', _dsh_home() / 'sessions')]
    for product in store.ANTIGRAVITY_PRODUCTS:
        folders.extend(('antigravity', home / '.gemini' / product / k) for k in ('brain', 'conversations'))
    folders.append(('antigravity', home / '.gemini/conversations'))
    return folders


def private_session_tree(path, *, allow_headless=False):
    """按实际来源剪枝。只对当前 DSH 主目录下明确选择的后台来源放行。"""
    if store.is_antigravity_scratch(path):
        return True
    home = _dsh_home()
    if allow_headless and store.path_is_relative_to(path.absolute(), home / "headless-sessions"):
        return False
    return store.is_dsh_headless(path, home)


def _walk(root, cfg, issues, *, allow_headless=False):
    root = store.policy_path(root)
    eff_excl = store.effective_exclusions(cfg)
    sys_paths = [cfg.get("_state_dir") or store.state_path()]
    if isinstance(cfg.get("dest"), str) and cfg["dest"].strip():
        sys_paths.append(store.policy_path(cfg["dest"]) / store.LIBRARY)

    def excluded(p):
        absolute = p.absolute()
        return (private_session_tree(absolute, allow_headless=allow_headless)
                or store.is_excluded_path(absolute, eff_excl)
                or any(store.path_is_relative_to(absolute, x) for x in sys_paths))
    if excluded(root):
        return
    try:
        safe_root = store.safe_path(root)
        fs_root = store.core.win_fs_path(safe_root)
        if not fs_root.is_dir():
            return
        walk_root = fs_root
        if os.name == "nt":
            norm_root = os.path.normpath(str(safe_root))
            if store.core._WIN_NORMAL_DRIVE_RE.match(norm_root) and ".." not in Path(norm_root).parts:
                walk_root = Path("\\\\?\\" + norm_root)
        for folder, dirs, names in os.walk(walk_root, onerror=lambda _: issues.append("unreadable_directory")):
            p = store.core.strip_win_extended_drive(Path(folder))
            dirs[:] = sorted(n for n in dirs if n.casefold() not in {'.git', 'node_modules', 'hooks', '__pycache__'}
                           and not excluded(p / n) and not store.core.is_reparse_or_link(p / n))
            for name in sorted(names):
                if not excluded(p / name):
                    yield p / name
    except (OSError, ValueError):
        issues.append("unreadable_directory")


def _git_project(remote):
    if not remote:
        return ''
    try:
        uri = urlsplit(re.sub(r'^([\w.-]+@[\w.-]+):', r'ssh://\1/', remote))
        if uri.scheme not in ('http', 'https', 'ssh', 'git') or not uri.hostname or not uri.path.strip('/'):
            return ''
        return (uri.hostname.lower() + (f':{uri.port}' if uri.port else '') + '/' +
                uri.path.strip('/').removesuffix('.git'))
    except ValueError:
        return ''


def _match_project(target, projects):
    norm = store.policy_path(target)
    for directory in sorted(projects, key=len, reverse=True):
        if store.path_is_relative_to(norm, directory):
            return directory
    return None


def project(meta, cfg):
    cwd = meta.get("_project_root") or meta.get("cwd", "")
    if not cwd:
        directories = meta.get("_directories") or {}
        abs_dirs = [p for p in directories if _text(p) and Path(os.path.normpath(p)).is_absolute()]
        matched_dirs = [m for m in (_match_project(p, cfg["projects"]) for p in abs_dirs) if m is not None]
        if len(set(matched_dirs)) == 1:
            cwd = matched_dirs[0]
        elif not matched_dirs and len(abs_dirs) == 1:
            cwd = abs_dirs[0]
    if not cwd:
        tool_paths = meta.get("_tool_paths") or ()
        if tool_paths:
            counts = collections.Counter(
                m
                for p in tool_paths
                if _text(p) and Path(os.path.normpath(p)).is_absolute()
                for m in (_match_project(p, cfg["projects"]),)
                if m is not None
            )
            if len(counts) == 1:
                cwd = next(iter(counts))
            elif len(counts) > 1:
                top2 = counts.most_common(2)
                if top2[0][1] > top2[1][1]:
                    cwd = top2[0][0]
    path = Path(os.path.normpath(cwd)) if cwd else None
    # 转录中的路径只用于比对，不能据此打开任意本机目录。
    if path and path.is_absolute():
        for directory, alias in sorted(cfg['projects'].items(), key=lambda kv: -len(kv[0])):
            if store.path_is_relative_to(path, directory):
                return '项目', alias + '-' + store.digest("alias", alias)
    remote = _git_project(meta.get('remote'))
    if remote:
        return '项目', 'git-' + store.digest('origin', remote)
    if cwd:
        return '待确认项目', 'case-' + store.digest(cfg['device'], cfg['side'], store.lexical_path_key(path))
    return '独立对话', 'unassigned'


def _item(cfg, meta, client, key):
    bucket, project_id = project(meta, cfg)
    stamp = meta.get('stamp', '')
    source_files = list(
        dict.fromkeys(
            x for x in (meta.get('_files') or ([meta['file']] if meta.get('file') else ())) if x
        )
    )
    cwd_candidates = list(
        dict.fromkeys(
            x
            for x in (
                meta.get('_project_root'),
                meta.get('cwd'),
                *meta.get('_directories', ()),
                *(meta.get('_tool_paths') or ()),
            )
            if _text(x) and not str(x).startswith("legacy:")
        )
    )
    row = {'kind': bucket, 'project': project_id, 'device': cfg['device'], 'side': cfg['side'],
            '_sources': list(dict.fromkeys(x for x in (
                *source_files, meta.get('_project_root'), meta.get('cwd'), *meta.get('_directories', ())) if x)),
            '_cwd_candidates': cwd_candidates,
            'client': client, 'stamp': stamp, 'month': stamp[:7] or '未知时间', 'key': key}
    if len(source_files) > 1:
        row['_source_files'] = source_files
    return row


def session_doc(cfg, meta, client, events, fallback, *, extra_ids=()):
    sid = meta.get('sid', '')
    identity = sid or fallback
    key = store.digest('session', client, identity, meta.get('child', ''))
    row = _item(cfg, meta, client, key)
    redact_ids = [sid, meta.get("parent"), fallback, *extra_ids]
    who = "子代理会话" if meta.get('subagent') else "会话"
    body = [f"# {client} {who} {key}", f"\n项目 `{row['project']}`　设备 `{cfg['device']}`　环境 `{cfg['side']}`"]
    if meta.get("parent"):
        body.append("父会话 `" + store.digest('session', client, meta['parent'], '') + "`")
    for typ, text, stamp, branch in events:
        label = {"user": "用户", "assistant": "助手", "receipt": "子代理回执",
                 "agent_input": "子代理输入", "tool": "执行摘要"}[typ]
        time_label = stamp or row['stamp'] or '时间未知'
        body.extend(("", f"## {time_label}　{label}", ""))
        if branch:
            clean_branch = re.sub(
                r"[`\r\n\u2028\u2029\x85\x00-\x1f\x7f-\x9f]+",
                " ",
                store.redact(branch, redact_ids),
            ).strip()[:160]
            if clean_branch:
                body.extend((f"分支 `{clean_branch}`", ""))
        body.append(store.escape_turn_text(store.redact(text, redact_ids)))
    if not events:
        raise ValueError('empty_session')
    return row, '\n'.join(body) + '\n'


def _legacy(src, cfg, issues):
    src = store.policy_path(src)
    if private_session_tree(src) or store.is_excluded_path(src, store.effective_exclusions(cfg)):
        raise ValueError("excluded_source")
    source = store.safe_path(src)
    if not store.core.win_fs_path(source).is_dir():
        raise ValueError("missing_legacy")
    for path in _walk(source, cfg, issues):
        if path.parent.name.lower() != 'conversations' or path.suffix.lower() != '.md':
            continue
        try:
            original = store.read_bytes(path, cloud=True).decode("utf-8-sig")
            title = original.splitlines()[0] if original else ""
            if not title.startswith(("# 会话对话提纯:", "# 会话记录 ")):
                issues.append('unknown_legacy')
                continue
            sid = title.split(':', 1)[-1].strip()
            key = store.digest("legacy", str(path.relative_to(source)), sid, store.digest(str(source)))
            item = _item(cfg, {"cwd": "legacy:" + store.digest(str(source)), "file": str(path)}, "legacy", key)
            text = "# 旧版会话（来源与项目待确认）\n\n" + '\n'.join(original.splitlines()[1:]) + '\n'
            yield item, store.redact(_safe_message(text, issues), [sid, path.stem])
        except _SAFE_FAILURES:
            issues.append("unreadable_legacy")



def _receipt_facts(doc: dict) -> list[str]:
    """分列原始、解析及客户端确认的参数。旧回执的默认批准缺少明确裁定依据。"""
    explicit = doc.get("review_decision_explicit")
    if explicit is None:
        body = _text(doc.get("final_text") or doc.get("summary"))
        parsed_verdict = store.core.parse_terminal_verdict(body)
        expected_tok = _text(doc.get("review_decision_token")).strip().upper()
        explicit = bool(parsed_verdict and (not expected_tok or parsed_verdict == expected_tok))
    approved = (
        explicit is True and doc.get("review_decision_token") == "APPROVE"
        and not doc.get("error_code") and not doc.get("scope_violation") and not doc.get("timed_out")
        and all(type(rc) is int and rc == 0 for rc in
                (doc.get("exit_code"), doc.get("process_exit_code", 0)))
        and (doc.get("verify_exit_code") is None
             or type(doc["verify_exit_code"]) is int and doc["verify_exit_code"] == 0)
        and doc.get("rollback_status") in (None, "not_required")
        and doc.get("cleanup_status") not in ("failed", "missing_conversation_id", "missing_session_id", "pending")
    )
    facts = []
    if doc.get("timed_out") is True:
        facts.append("任务超时")
    if doc.get("scope_violation") is True:
        facts.append("写入越界")
    for label, key in (
        ("目标", "target"), ("预设", "preset"), ("结论", "verdict"),
        ("审查意见", "review_decision_token"), ("错误", "error_code"), ("清理状态", "cleanup_status"),
        ("回滚状态", "rollback_status"),
        ("请求模型", "requested_model"), ("请求挡位", "requested_effort"),
        ("解析模型" if "requested_model" in doc else "请求模型", "actual_model"),
        ("解析挡位", "effort"), ("确认模型", "confirmed_model"), ("确认挡位", "confirmed_effort"),
    ):
        value = _text(doc.get(key)).strip()
        if not value:
            continue
        if key == "review_decision_token" and value == "APPROVE" and explicit is not True:
            continue
        if key == "verdict" and value == "review_approved" and not approved:
            value = "review_unresolved"
        if key == "verdict" and value in ("accepted_verified", "accepted_pending_review"):
            verify_rc = doc.get("verify_exit_code")
            verified = value == "accepted_verified" and type(verify_rc) is int and verify_rc == 0
            value = "verified_pending_review" if verified else "pending_review"
        facts.append(f"{label} `{value}`")
    for label, key in (("进程退出码", "process_exit_code"), ("自检退出码", "verify_exit_code")):
        if type(doc.get(key)) is int:
            facts.append(f"{label} `{doc[key]}`")
    return facts


def _project_docs(root, cfg, issues, *, small=False):
    eff_excl = store.effective_exclusions(cfg)
    if private_session_tree(root) or store.is_excluded_path(root, eff_excl):
        return
    root = store.safe_path(root)
    if not store.core.win_fs_path(root).is_dir():
        issues.append("project_unavailable")
        return
    sources = [root / '.cae/project_anchors.md', root / 'project_anchors.md']
    if not small:
        sources.extend(_walk(root / 'handoff', cfg, issues))
        for directory in (root / '.agents/subagent_receipts', root / 'state/receipts'):
            # 同一基名先检查备用终态文件。不可读的终态必须报告，并继续尝试原文件。
            sources.extend(sorted(_walk(directory, cfg, issues),
                                  key=lambda p: not p.name.lower().endswith(".final.json")))
    terminal = set()
    for p in sources:
        if store.is_excluded_path(p, eff_excl):
            continue
        is_receipt = p.is_relative_to(root / '.agents') or p.is_relative_to(root / 'state/receipts')
        logical_path = p
        if is_receipt:
            if p.suffix.lower() != '.json' or p.name.lower().endswith(".running.json"):
                continue
            if p.name.lower().endswith(".final.json"):
                logical_path = p.with_suffix("").with_suffix(".json")
            if logical_path in terminal:
                continue
        elif p.suffix.lower() not in ('.md', '.txt', '.json', '.csv', '.diff', '.patch'):
            continue
        try:
            if not store.core.win_fs_path(store.safe_path(p)).is_file():
                continue
            identifier = ''
            text = store.read_bytes(p, store.core.CODEX_META_MAX_LINE_BYTES).decode('utf-8-sig')
            if is_receipt:
                doc = json.loads(text)
                if isinstance(doc, dict) and _text(doc.get("status")).casefold() in ("running", "started"):
                    continue
                if not isinstance(doc, dict) or not isinstance(doc.get('summary'), str):
                    issues.append('unrecognized_receipt')
                    continue
                identifier = _text(doc.get("receipt_id"))
                code = doc.get("exit_code")
                meta_bits = _receipt_facts(doc)
                detail_body = doc["summary"]
                inline_final = doc.get("final_text")
                if isinstance(inline_final, str):
                    clean_final = inline_final.strip()
                    if clean_final and clean_final != detail_body.strip() and len(clean_final) > len(detail_body):
                        detail_body = detail_body + "\n\n### 完整回复摘录\n\n" + clean_final[:16384]
                meta_header = ("\n\n" + "　".join(meta_bits)) if meta_bits else ""
                text = (
                    "## 子代理回执"
                    + meta_header
                    + "\n\n"
                    + detail_body
                    + "\n\n退出码 "
                    + (str(code) if type(code) == int else "未知")
                )
                stamp = _time(doc.get("timestamp") or doc.get("started_at_utc") or doc.get("finished_at_utc"))
            else:
                if p.suffix.lower() == '.json':
                    text = json.dumps(store.scrub(json.loads(text)), ensure_ascii=False, indent=2)
                stamp = ''
            section = '回执' if is_receipt else '交接'
            key = store.digest(section, str(logical_path.relative_to(root)))
            item = _item(cfg, {"cwd": str(root), "stamp": stamp, "file": str(p)}, section, key)
            body = f"# {section} {key}\n\n{text}\n"
            # JSON 的键和值已逐项脱敏。对序列化结果再替换整段键值会破坏对象结构。
            yield item, body if not is_receipt and p.suffix.lower() == ".json" else store.redact(body, [identifier])
            if is_receipt:
                terminal.add(logical_path)
        except _SAFE_FAILURES:
            issues.append("unreadable_project_document")


def _sql_seen(meta, cfg, sessions):
    """缓存按会话分组的发言摘要和次数，不写出数据库标识、工作目录或原文。"""
    counts = collections.Counter(
        store.digest(role, text) for group in sessions.values() for role, text, _, _ in group
        if role in ("user", "assistant", "receipt"))
    # 同一条正常消息的回显仍按次数扣减。没有对应可见原文的回显不能再由数据库补回。
    suppressed = sorted(set(meta.get("_echoes", ())).difference(counts))
    return {"id": store.digest("codex", meta["sid"]), "scope": list(project(meta, cfg)) if sessions else None,
            "counts": dict(counts), "suppressed": suppressed}


def _sql_merge(seen, record):
    if not record:
        return
    key = record["id"]
    if key not in seen:
        seen[key] = {**record, "counts": collections.Counter(record["counts"]),
                     "suppressed": set(record.get("suppressed", ()))}
    elif seen[key] is not None:
        if seen[key]["scope"] != record["scope"]:
            # 同一标识存在多个项目归属时不把数据库中无路径的消息归入任意一方。
            seen[key] = None
        else:
            # 主目录与归档目录可能含同一文件的多个快照，按最多出现次数计。
            seen[key]["counts"] |= collections.Counter(record["counts"])
            seen[key]["suppressed"].update(record.get("suppressed", ()))


def _restricted_sql(cfg):
    """被排除的转录可能在数据库另有一份。不可打开禁读转录来求会话标识。"""
    eff_excl = store.effective_exclusions(cfg)
    if not eff_excl:
        return False
    global_sources = [p.absolute() for client, p in roots() if client == "codex"]
    local_sources = [Path(p) / ".codex" for p in cfg["projects"]]
    # 排除整个课题时仍允许保留无课题信息的独立会话，并单列归属未核实的数量。
    for rule in eff_excl:
        if store.has_glob_magic(rule):
            if any(store.is_excluded_path(src, (rule,)) for src in (*global_sources, *local_sources)):
                return True
        elif any(_overlap(Path(rule), src) for src in global_sources) or any(
            Path(rule) == src or any(Path(rule).is_relative_to(src / sub) for sub in ("sessions", "archived_sessions"))
            for src in local_sources
        ):
            return True
    return False


def _sql_directory(*records):
    """先核对同一行的全部目录证据。不同消息之间允许切换目录。"""
    paths = {}
    for row in records:
        for path in _event_directories(row):
            if path is None or path == "":
                continue
            if not isinstance(path, str) or not path.strip() or "\x00" in path:
                raise ValueError("invalid_directory")
            paths.setdefault(os.path.normcase(os.path.normpath(path)), path)
    if len(paths) > 1:
        # _sql_group 在遍历结束后才会交付，抛出异常可以拦住同会话已读的行。
        raise ValueError("project_mismatch")
    return next(iter(paths.values()), "")


def _sql_origin_valid(value, expected):
    """列、消息及其元数据的角色必须相容。正文完整也不能免除来源核对。"""
    allowed = ("user", "human", "user_explicit") if expected == "user" else ("assistant", "model")
    pending = [*card_events.carriers(value), _mapping(value.get("_echo_columns"))]
    while pending:
        origin = pending.pop()
        if (not isinstance(origin, dict) or _hidden(origin) or card_events.subagent(origin)
                or any(origin.get(k) is not None and _text(origin[k]).casefold() not in allowed
                       for k in ("source", "author", "role", "sender"))
                or any(k in origin for k in ("tool_result", "toolResult", "functionCall", "tool_calls"))
                or any(origin.get(k) for k in ("attachment", "attachments", "images", "local_images", "files"))):
            return False
        if "provenance" in origin:
            provenance = _mapping(origin["provenance"])
            if provenance.get("type") != expected:
                return False
            pending.append(provenance)
        pending.extend(origin[k] for k in ("metadata", "internal_chat_message_metadata_passthrough") if k in origin)
    return True


def _sql_message_fields(value, default_role=None):
    """仅按已知表或原生消息类型补足 NULL。不同来源或多个候选正文不作推断。"""
    tag = value.get("type")
    payload = _mapping(value.get("payload"))
    nested = _mapping(value.get("message"))
    if tag == "event_msg":
        role = {"user_message":"user", "agent_message":"assistant"}.get(_text(payload.get("type")))
    elif tag == "response_item":
        if payload.get("type") in ("function_call", "custom_tool_call", "function_call_output", "custom_tool_call_output"):
            return default_role is None
        role = payload.get("role")
    else:
        role = value.get("role")
        if role is None:
            role = value.get("sender") or nested.get("role") or default_role
    if role in ("user", "human"):
        expected = "user"
    elif role in ("assistant", "model"):
        expected = "assistant"
    else:
        return False
    if (default_role and expected != default_role) or not _sql_origin_valid(value, expected):
        return False
    if tag in ("response_item", "event_msg"):
        return True
    value["role"] = role
    if nested:
        # 显式内层消息仍由正文读取器按角色与可见性解释。
        return nested.get("role") in ("user", "human", "assistant", "model")
    if value.get("content") is None:
        if "parts" in value:
            value["content"] = value["parts"]
            return True
        fields = ("prompt", "text", "message", "body") if expected == "user" else ("text", "message", "body")
        texts = [value[k] for k in fields if value.get(k) is not None]
        if not texts or any(not _text(t).strip() or t != texts[0] for t in texts):
            return False
        value["content"] = texts[0]
    return True


_SQL_ROLES = {"userMessage": "user", "agentMessage": "assistant", "user": "user", "human": "user",
              "user_message": "user", "usermessage": "user", "user_input": "user",
              "assistant": "assistant", "model": "assistant", "agent_message": "assistant"}
_SQL_ROLES_CF = {k.casefold(): v for k, v in _SQL_ROLES.items()}
_SQL_VISIBLE_CF = frozenset({*_SQL_ROLES_CF, "message", "response_item", "event_msg"})


def _sql_role_for(tag) -> str | None:
    return _SQL_ROLES_CF.get(tag.casefold()) if isinstance(tag, str) and tag else None


def _sql_is_visible_tag(tag) -> bool:
    return isinstance(tag, str) and tag.casefold() in _SQL_VISIBLE_CF


def _sql_rows(
    con,
    table,
    keys,
    sid_col,
    order,
    sid,
    issues,
    *,
    echoes=None,
    logical_sid=None,
    is_oversize=False,
    journal_path: Path | None = None,
):
    q = store.core.quote_sqlite_ident
    fields = ",".join(map(card_events.UserEchoes.sql_column, keys))
    where = f" WHERE {q(sid_col)} COLLATE BINARY=?" if sid_col else ""
    query = f"SELECT {fields} FROM {q(table)}{where} ORDER BY {order}"
    echoes = echoes or card_events.UserEchoes()
    eff_logical_sid = logical_sid or sid
    cursor = con.execute(query, (sid,) if sid_col else ())
    while True:
        batch = cursor.fetchmany(256) if is_oversize else cursor.fetchall()
        if not batch:
            break
        if is_oversize and journal_path is not None:
            store.core._check_sqlite_journal(journal_path, allow_zero_nlink=False)
        for row in batch:
            value = dict(zip(keys, row))
            kind = value.get("item_type")
            if _hidden(value) or card_events.sidechain(value):
                echoes.mask_sql(kind or value.get("role"))
                continue
            if kind and not _sql_is_visible_tag(kind):
                continue
            if "item_json" in value:
                try:
                    parsed = json.loads(value.pop("item_json"))
                except (ValueError, TypeError, RecursionError):
                    parsed = None
                if not isinstance(parsed, dict):
                    echoes.mask_sql(kind)
                    issues.append("invalid_sqlite_message")
                    continue
                if _hidden(parsed) or card_events.sidechain(parsed):
                    echoes.mask_sql(kind or parsed.get("type") or parsed.get("role"))
                    continue
                directory = _sql_directory(value, parsed)
                echoes.bind_sql_origin(parsed, value)
                if value.get("sender") is not None:
                    parsed["_echo_columns"]["sender"] = value["sender"]
                for key in echoes.sql_fields:
                    if key not in ("role", "source", "author") or value.get(key) is None:
                        value.pop(key, None)
                value.update(parsed)
            else:
                directory = _sql_directory(value)
            if value.get("type") is None:
                value["type"] = kind
            tag = value["type"]
            if tag and not _sql_is_visible_tag(tag):
                echoes.mask_sql(kind)
                continue
            expected = "user" if table in ("user_prompts", "prompts") else _sql_role_for(kind)
            typed = _sql_role_for(tag)
            if (expected and typed and expected != typed) or not _sql_message_fields(value, expected or typed):
                echoes.mask_sql(kind or tag or value.get("role"))
                continue
            if directory:
                value["cwd"] = directory
            try:
                declared = card_events.declared_session_id(value)
            except ValueError:
                issues.append("mixed_session")
                continue
            if sid and declared and declared not in (sid, eff_logical_sid):
                issues.append("mixed_session")
                continue
            if eff_logical_sid and eff_logical_sid != sid:
                for skey in ("thread_id", "threadId", "session_id", "sessionId"):
                    if value.get(skey) == sid:
                        value[skey] = eff_logical_sid
            yield value


def _sql_group(rows, sid, db, cfg, issues, reference, *, echoes=None, thread_hint: dict | None = None):
    counts = collections.Counter(reference["counts"]) if reference else collections.Counter()
    suppressed = set(reference.get("suppressed", ())) if reference else set()
    meta = {"sid": sid, "file": str(db)}
    missing = bool(reference and "_previous_scope" in reference)
    if not missing and thread_hint:
        for hkey in ("cwd", "branch", "remote"):
            hval = _text(thread_hint.get(hkey)).strip()
            if hval:
                meta.setdefault(hkey, hval)
                if hkey == "cwd":
                    meta.setdefault("_directories", {})[os.path.normpath(hval)] = None
        if thread_hint.get("subagent"):
            meta["subagent"] = True
    data, size, day = {}, 0, ""
    if missing:
        cfg.setdefault("_missing_sql_sessions", set()).add(store.digest("session", "codex", sid, ""))
    origin = None
    eff_excl = store.effective_exclusions(cfg)
    for event in parse(rows, meta, issues, exclusions=eff_excl, echoes=echoes, with_origin=missing):
        day = event[2][:10] or day or meta.get("stamp", "")[:10]
        signature = store.digest(*event[:2])
        if signature in suppressed:
            continue
        if counts[signature] > 0:
            counts[signature] -= 1
            continue
        if missing:
            # 被去重的旧行即使带有目录，也不能作为新增发言的归属依据。
            current = event[4]
            event = event[:4]
            if origin is None:
                origin = current
            elif current != origin and project(current, cfg) != project(origin, cfg):
                raise ValueError("project_mismatch")
        size += len(event[1].encode("utf8")) + 128
        if size > store.MAX_DOCUMENT:
            raise ValueError("oversize_session")
        data.setdefault(day, []).append(event)
    if not data or meta.get("_denied") or _denied_cwd([meta.get("cwd")], eff_excl):
        return
    if missing:
        meta.pop("cwd", None)
        meta.pop("remote", None)
        meta.update(origin)
    scope = reference.get("scope") if reference else None
    if scope and meta.get("cwd") and list(project(meta, cfg)) != scope:
        issues.append("sqlite_project_mismatch")
        return
    if eff_excl and not scope and not meta.get("cwd"):
        issues.append("sql_project_unconfirmed")
    for day, events in data.items():
        item, doc = session_doc(cfg, {**meta, "stamp": events[0][2] or day}, "codex", events, sid)
        if scope:
            previous = item["project"]
            item["kind"], item["project"] = scope
            store.label(item["project"])
            doc = doc.replace(f"项目 `{previous}`", f"项目 `{item['project']}`", 1)
        # 数据库可能只有可见消息，没有分支和工具摘要。即使本次找不到原转录，
        # 也不得用数据库记录替换历史库中已有的完整转录。
        item["key"] = "sql-" + item["key"]
        if day:
            item["key"] = day + "-" + item["key"]
        if missing and item["kind"] == "独立对话":
            kind, name = reference["_previous_scope"]
            if kind != item["kind"]:
                # 缺源后仅用旧路径与摘要判断是否已交付过同一补录，不向旧项目追加。
                prior = store.make_path({**item, "kind": kind, "project": name})
                previous = reference["_previous_docs"].get(prior)
                if previous is not None:
                    original = doc.replace("项目 `unassigned`", f"项目 `{name}`", 1)
                    if store.fingerprint(original.encode("utf8")) != previous.get("sha256"):
                        issues.append("sqlite_project_mismatch")
                    continue
        yield item, doc


_CODEX_ROLLOUT_NAME_RE = re.compile(
    r"^rollout-(\d{4}-\d{2}-\d{2}(?:T\d{2}-\d{2}-\d{2}(?:\.\d+)?)?)-(.+)$",
    re.I,
)
_CODEX_ROLLOUT_SUFFIXES = (".jsonl.zst", ".jsonl.zstd", ".jsonl", ".zst", ".zstd")
_CODEX_SID_TOKEN_RE = re.compile(r"^[0-9A-Za-z][0-9A-Za-z.-]{7,127}$")
_CODEX_STATE_DB_RE = re.compile(r"^state_(\d+)\.sqlite$", re.I)
_CODEX_HISTORY_DB_RE = re.compile(r"^thread_history_(\d+)\.sqlite$", re.I)


def _strip_rollout_suffix(name: str) -> str | None:
    low = name.casefold()
    for sfx in _CODEX_ROLLOUT_SUFFIXES:
        if low.endswith(sfx):
            return name[: -len(sfx)]
    return None


def _parse_codex_rollout_stem(name: str) -> tuple[str, str, str] | None:
    """解析 Codex rollout 文件名，返回 (不含扩展名的完整 stem, rollout 时间戳串, 会话或分片尾段)。"""
    stem = _strip_rollout_suffix(name)
    if not stem or not stem.casefold().startswith("rollout-"):
        return None
    m = _CODEX_ROLLOUT_NAME_RE.match(stem)
    if m:
        return stem, m.group(1), m.group(2)
    return stem, "", stem[len("rollout-"):]


def _extract_epoch_for_sid(rest: str, base_sid: str) -> str:
    if base_sid and rest.startswith(base_sid + "_"):
        ep = rest[len(base_sid) + 1 :]
        return ep.strip() if ep and ep.strip() == ep else ""
    return ""


def _clean_db_fs_path_str(raw) -> str:
    s = _text(raw).strip()
    if not s or "\x00" in s:
        return ""
    return str(store.core.strip_win_extended_drive(Path(s)))


def _discover_codex_sqlite_files(codex_dir: Path) -> list[Path]:
    """按版本号降序发现 thread_history_*.sqlite 与 state_*.sqlite；仅当顶层旧版 codex.db 实际存在时兼容读取。"""
    fs_dir = store.core.win_fs_path(codex_dir)
    if not os.path.lexists(fs_dir) or not fs_dir.is_dir():
        return []
    hist_dbs: list[tuple[int, Path]] = []
    state_dbs: list[tuple[int, Path]] = []
    try:
        entries = list(fs_dir.iterdir())
    except OSError:
        return []
    legacy_db: Path | None = None
    for entry in entries:
        clean = store.core.strip_win_extended_drive(entry)
        m_hist = _CODEX_HISTORY_DB_RE.match(clean.name)
        if m_hist:
            hist_dbs.append((int(m_hist.group(1), 10), clean))
            continue
        m_st = _CODEX_STATE_DB_RE.match(clean.name)
        if m_st:
            state_dbs.append((int(m_st.group(1), 10), clean))
            continue
        if clean.name.casefold() == "codex.db":
            legacy_db = clean
    hist_dbs.sort(key=lambda pair: pair[0], reverse=True)
    state_dbs.sort(key=lambda pair: pair[0], reverse=True)
    found = [p for _, p in hist_dbs]
    if legacy_db is not None:
        found.append(legacy_db)
    found.extend(p for _, p in state_dbs)
    return found


def _read_threads_table_into(con, threads_meta: dict[str, dict], epoch_to_sid: dict[str, str], path_to_sid: dict[str, str]) -> None:
    q = store.core.quote_sqlite_ident
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND rootpage>0")}
    if "threads" not in tables:
        return
    tcols = {r[1] for r in con.execute(f"PRAGMA table_info({q('threads')})")}
    if "id" not in tcols:
        return
    want = [
        c for c in ("id", "rollout_path", "cwd", "git_branch", "git_origin_url", "thread_source")
        if c in tcols
    ]
    for row in con.execute(f"SELECT {','.join(q(c) for c in want)} FROM {q('threads')}"):
        rec = dict(zip(want, row))
        tid = _text(rec.get("id")).strip()
        if not tid:
            continue
        cwd_clean = _clean_db_fs_path_str(rec.get("cwd"))
        rpath_clean = _clean_db_fs_path_str(rec.get("rollout_path"))
        info = threads_meta.setdefault(tid, {"sid": tid})
        if cwd_clean:
            info.setdefault("cwd", cwd_clean)
        branch = _text(rec.get("git_branch")).strip()
        if branch:
            info.setdefault("branch", branch)
        remote = _text(rec.get("git_origin_url")).strip()
        if remote:
            info.setdefault("remote", remote)
        if _text(rec.get("thread_source")).strip().casefold() == "subagent":
            info["subagent"] = True
        if rpath_clean:
            rp = Path(os.path.normpath(rpath_clean))
            path_to_sid.setdefault(os.path.normcase(str(rp)), tid)
            for zext in (".zst", ".zstd"):
                path_to_sid.setdefault(os.path.normcase(str(rp) + zext), tid)
            parsed_stem = _parse_codex_rollout_stem(rp.name)
            if parsed_stem is not None:
                ep = _extract_epoch_for_sid(parsed_stem[2], tid)
                if ep:
                    epoch_to_sid.setdefault(ep, tid)
                    threads_meta.setdefault(ep, dict(info))


def _load_codex_threads_index(codex_dir: Path, cfg: dict) -> tuple[dict[str, dict], dict[str, str], dict[str, str]]:
    """从 state_*.sqlite（及含 threads 表的库）只读提取线程工作目录与 <sid>_<epoch_id> 分片关联表。"""
    threads_meta: dict[str, dict] = {}
    epoch_to_sid: dict[str, str] = {}
    path_to_sid: dict[str, str] = {}
    codex_dir = store.policy_path(codex_dir)
    if private_session_tree(codex_dir):
        return threads_meta, epoch_to_sid, path_to_sid
    ext_state = cfg.get("_ext_snap_state")
    ext_ws = (ext_state / ".ext-sqlite-snap") if isinstance(ext_state, Path) else None
    eff_excl = store.effective_exclusions(cfg)
    for db in _discover_codex_sqlite_files(codex_dir):
        if not (_CODEX_STATE_DB_RE.match(db.name) or _CODEX_HISTORY_DB_RE.match(db.name)):
            continue
        paths = [db.with_name(db.name + ext) for ext in ("", "-wal", "-shm", "-journal")]
        if any(store.is_excluded_path(p, eff_excl) for p in paths):
            continue
        try:
            if not os.path.lexists(store.core.win_fs_path(store.safe_path(db))):
                continue
            with store.open_external_sqlite(
                db,
                workspace_dir=ext_ws,
                state=ext_state,
                cfg=cfg,
                side=cfg.get("_sync_side") or cfg.get("side"),
                scheduled=bool(cfg.get("_scheduled", False)),
                in_memory_if_clean=bool(cfg.get("_ext_dry", False)),
                allow_oversize_readonly=True,
                warnings_out=cfg.get("_storage_warnings"),
            ) as con:
                _read_threads_table_into(con, threads_meta, epoch_to_sid, path_to_sid)
        except (store.StorageBudgetError, *_SAFE_FAILURES):
            continue
    return threads_meta, epoch_to_sid, path_to_sid


def _sql_table_indexed_lead_cols(con, table: str, info_rows: list) -> set[str]:
    q = store.core.quote_sqlite_ident
    indexed: set[str] = {r[1] for r in info_rows if r[5] == 1}
    for idx_row in con.execute(f"PRAGMA index_list({q(table)})"):
        if len(idx_row) >= 5 and idx_row[4]:
            continue
        idx_name = idx_row[1]
        if not isinstance(idx_name, str) or not idx_name:
            continue
        idx_cols = list(con.execute(f"PRAGMA index_info({q(idx_name)})"))
        if idx_cols and isinstance(idx_cols[0][2], str):
            indexed.add(idx_cols[0][2])
    return indexed


def _sql_layouts(con, db, issues, *, is_oversize=False):
    """恢复与归档共用表优先级、会话键和列白名单。不从视图或虚拟表取正文。"""
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND rootpage>0")}
    candidates = ("thread_items", "messages", "user_prompts", "prompts")
    is_state_db = bool(_CODEX_STATE_DB_RE.match(db.name))
    if not tables.intersection(candidates) and not (is_state_db and "threads" in tables):
        issues.append("unsupported_sqlite")
    q = store.core.quote_sqlite_ident
    for table in candidates:
        if table not in tables:
            continue
        info_rows = list(con.execute(f"PRAGMA table_info({q(table)})"))
        columns = {r[1] for r in info_rows}
        sid_col = next((x for x in ("thread_id", "session_id") if x in columns), None)
        has_prompt = table in ("user_prompts", "prompts") and columns.intersection({"prompt", "content", "text"})
        plain = columns.intersection({"role", "sender"}) and columns.intersection({"content", "text", "body"})
        if not sid_col or not ("item_json" in columns or plain or has_prompt):
            issues.append("unsupported_sqlite")
            continue
        if is_oversize and sid_col not in _sql_table_indexed_lead_cols(con, table, info_rows):
            issues.append("sqlite_oversize")
            continue
        keys = [k for k in ("item_json", "item_type", "role", "sender", "content", "prompt", "text", "body",
                            "cwd", "project_path", "workspacePath", "created_at_ms", "timestamp", "session_id", "thread_id",
                            "hidden", "isHidden", "isMeta", "isCompactSummary", "isSidechain", "thought", "visible",
                            "visibility", "channel", "source", "author") if k in columns]
        keys.extend(k for k in card_events.UserEchoes.sql_fields if k in columns and k not in keys)
        order_cols = [q(k) for k in ("rollout_ordinal", "created_at_ms", "timestamp") if k in columns]
        if is_oversize and order_cols:
            order = order_cols[0]
        else:
            order = ",".join(order_cols) or "rowid"
        yield table, keys, sid_col, order


def _iter_distinct_sql_sids(con, table: str, sid_col: str, *, is_oversize: bool):
    q = store.core.quote_sqlite_ident
    if not is_oversize:
        for (sid,) in con.execute(f"SELECT DISTINCT {q(sid_col)} COLLATE BINARY FROM {q(table)}"):
            yield sid
        return
    if con.execute(
        f"SELECT 1 FROM {q(table)} WHERE {q(sid_col)} IS NULL OR {q(sid_col)} COLLATE BINARY = '' LIMIT 1"
    ).fetchone():
        yield ""
    last_sid = ""
    step_sql = (
        f"SELECT {q(sid_col)} FROM {q(table)} "
        f"WHERE {q(sid_col)} IS NOT NULL AND {q(sid_col)} COLLATE BINARY > ? "
        f"ORDER BY {q(sid_col)} COLLATE BINARY ASC LIMIT 1"
    )
    while True:
        row = con.execute(step_sql, (last_sid,)).fetchone()
        if row is None:
            break
        cur_sid = row[0]
        yield cur_sid
        if not isinstance(cur_sid, str) or cur_sid <= last_sid:
            break
        last_sid = cur_sid


def _sql_documents(
    con,
    db,
    cfg,
    issues,
    seen,
    *,
    is_oversize=False,
    threads_meta: dict[str, dict] | None = None,
    epoch_to_sid: dict[str, str] | None = None,
):
    restricted = _restricted_sql(cfg)
    claimed = set()
    journal_path = db.with_name(db.name + "-journal") if is_oversize else None
    for table, keys, sid_col, order in _sql_layouts(con, db, issues, is_oversize=is_oversize):
        for raw_sid in _iter_distinct_sql_sids(con, table, sid_col, is_oversize=is_oversize):
            if not _text(raw_sid):
                issues.append("invalid_sqlite_session")
                continue
            # 按会话选择最高优先级的表。已屏蔽或读取失败的会话不能由旧表补回。
            if raw_sid in claimed:
                continue
            claimed.add(raw_sid)
            logical_sid = (epoch_to_sid or {}).get(raw_sid, raw_sid)
            raw_identity = store.digest("codex", raw_sid)
            logical_identity = store.digest("codex", logical_sid)
            if (raw_identity in seen and seen[raw_identity] is None) or (
                logical_identity in seen and seen[logical_identity] is None
            ):
                continue
            tmeta = (threads_meta or {}).get(raw_sid) or (threads_meta or {}).get(logical_sid) or {}
            if tmeta.get("cwd") and _denied_cwd([tmeta["cwd"]], store.effective_exclusions(cfg)):
                continue
            if tmeta.get("subagent"):
                continue
            reference = seen.get(raw_identity) if raw_identity in seen else seen.get(logical_identity)
            # 仅有已屏蔽回显的转录不提供课题归属，不能扩大有排除规则时的可读范围。
            if restricted and (reference is None or not reference.get("scope")):
                issues.append("sql_unmapped_omitted")
                continue
            echoes = card_events.UserEchoes()
            rows = _sql_rows(
                con,
                table,
                keys,
                sid_col,
                order,
                raw_sid,
                issues,
                echoes=echoes,
                logical_sid=logical_sid,
                is_oversize=is_oversize,
                journal_path=journal_path,
            )
            try:
                yield from _sql_group(
                    rows,
                    logical_sid,
                    db,
                    cfg,
                    issues,
                    reference,
                    echoes=echoes,
                    thread_hint=tmeta,
                )
            except _SAFE_FAILURES as error:
                if is_oversize and isinstance(error, ValueError) and (
                    "回滚日志" in str(error) or str(error) == "sqlite_pending_journal"
                ):
                    raise
                # 局部异常不能中断其他会话，也不在公开报告中附带敏感的 SQLite 内容。
                cause = str(error)
                issues.append("sqlite_" + cause if cause in {"unsafe_text", "oversize_session",
                                                           "invalid_directory", "project_mismatch"} else
                              "unreadable_sqlite_session")


def _classify_external_sqlite_issue(error: Exception) -> str:
    if reason := _space_failure(error):
        raise store.StorageBudgetError(reason) from error
    if isinstance(error, sqlite3.OperationalError) and store._classify_sqlite_error(error) == "index_busy":
        return "sqlite_busy"
    code = str(error)
    if "超出体积上限" in code:
        return "sqlite_oversize"
    if "身份变化" in code:
        return "sqlite_source_changed"
    if "回滚日志" in code:
        return "sqlite_pending_journal"
    if code in {"sqlite_source_changed", "sqlite_oversize", "sqlite_pending_journal", "sqlite_invalid_wal",
                "sqlite_integrity", "sqlite_preview_requires_snapshot", "sqlite_busy"}:
        return code
    return "unreadable_sqlite"


def _sql_sessions(codex, cfg, issues, seen=None, *, threads_index=None):
    """经 L0 只读快照（或超阈值受限只读 URI 游标）读取 Codex 已提交消息，不在源库创建日志、索引或锁。"""
    codex = store.policy_path(codex)
    if private_session_tree(codex):
        return
    if threads_index is not None:
        threads_meta, epoch_to_sid, _ = threads_index
    else:
        threads_meta, epoch_to_sid, _ = _load_codex_threads_index(codex, cfg)
    eff_excl = store.effective_exclusions(cfg)
    for db in _discover_codex_sqlite_files(codex):
        paths = [db.with_name(db.name + ext) for ext in ("", "-wal", "-shm", "-journal")]
        if any(store.is_excluded_path(p, eff_excl) for p in paths):
            continue
        try:
            if not os.path.lexists(store.core.win_fs_path(store.safe_path(db))):
                continue
            ext_state = cfg.get("_ext_snap_state")
            ext_ws = (ext_state / ".ext-sqlite-snap") if isinstance(ext_state, Path) else None
            open_meta: dict = {}
            with store.open_external_sqlite(
                db,
                workspace_dir=ext_ws,
                state=ext_state,
                cfg=cfg,
                side=cfg.get("_sync_side") or cfg.get("side"),
                scheduled=bool(cfg.get("_scheduled", False)),
                in_memory_if_clean=bool(cfg.get("_ext_dry", False)),
                allow_oversize_readonly=True,
                meta_out=open_meta,
                warnings_out=cfg.get("_storage_warnings"),
            ) as con:
                _read_threads_table_into(con, threads_meta, epoch_to_sid, {})
                yield from _sql_documents(
                    con,
                    db,
                    cfg,
                    issues,
                    seen or {},
                    is_oversize=bool(open_meta.get("oversize")),
                    threads_meta=threads_meta,
                    epoch_to_sid=epoch_to_sid,
                )
        except store.StorageBudgetError:
            raise
        except _SAFE_FAILURES as error:
            issues.append(_classify_external_sqlite_issue(error))


def _opencode_is_archived(raw) -> bool:
    if raw is None or raw is False or raw == 0:
        return False
    if isinstance(raw, str):
        s = raw.strip()
        return bool(s) and s != "0"
    return bool(raw)


def _opencode_flag_true(raw) -> bool:
    if raw is None or raw is False or raw == 0:
        return False
    if isinstance(raw, str):
        return raw.strip().casefold() not in ("", "0", "false", "no", "off")
    return bool(raw)


def _opencode_parse_json_dict(raw, issues=None) -> dict | None:
    if raw is None:
        return {}
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, (bytes, bytearray)):
        try:
            raw = bytes(raw).decode("utf-8")
        except UnicodeDecodeError:
            if issues is not None:
                issues.append("invalid_sqlite_message")
            return None
    if not isinstance(raw, str):
        if issues is not None:
            issues.append("invalid_sqlite_message")
        return None
    if not raw.strip():
        return {}
    try:
        parsed = json.loads(raw)
    except (ValueError, RecursionError):
        parsed = None
    if not isinstance(parsed, dict):
        if issues is not None:
            issues.append("invalid_sqlite_message")
        return None
    return parsed


def _opencode_visible_part(prec: dict, issues) -> tuple[str, dict] | None:
    """按分段列和载荷的可见性标记筛选正文与工具调用。"""
    if (
        _opencode_flag_true(prec.get("synthetic"))
        or _opencode_flag_true(prec.get("ignored"))
        or _opencode_flag_true(prec.get("hidden"))
    ):
        return None
    pdata = _opencode_parse_json_dict(prec.get("data"), issues)
    ptype = (_text((pdata or {}).get("type")).strip() or _text(prec.get("type")).strip()).casefold()
    is_text = ptype in ("text", "input_text", "output_text")
    if pdata is None:
        # 载荷损坏且列中没有分段类型时，无法确认正文完整性。
        return ("unresolved", {}) if is_text or not ptype else None
    is_tool = ptype in ("tool", "tool-invocation", "tool_call", "tool_use")
    if ptype and not is_tool and not is_text:
        return None
    merged = pdata if "type" in pdata else {"type": ptype, **pdata}
    if card_events.opencode_hidden(merged, allow_tool_role=is_tool):
        return None
    if not ptype or (is_text and not isinstance(pdata.get("text"), str)):
        return "unresolved", {}
    return ("tool" if is_tool else "text"), pdata


def _opencode_inline_blocks(mdata):
    """无独立分段时，内联文字与独立文字分段共用可见性和正文类型检查。"""
    if "text" not in mdata and "content" not in mdata:
        return
    text = mdata.get("text")
    raw = mdata.get("content") if text is None else text
    if isinstance(raw, str):
        yield "text", raw
    elif text is not None or not isinstance(raw, list):
        yield "unresolved", ""
    else:
        for item in raw:
            if (isinstance(item, dict) and "functionCall" not in item and not item.get("thought")
                    and item.get("type", "text") in ("text", "input_text", "output_text")):
                visible = _opencode_visible_part({"data": item, "type": "text"}, None)
                if visible:
                    yield visible[0], visible[1].get("text", "")
            else:
                yield from _blocks([item])


def _opencode_has_text(parts, mdata=None) -> bool:
    if not parts and mdata:
        return any(kind == "unresolved" or (kind == "text" and _clean(body))
                   for kind, body in _opencode_inline_blocks(mdata))
    for prec in parts:
        visible = _opencode_visible_part(prec, None)
        if visible and (visible[0] == "unresolved" or (visible[0] == "text" and _clean(visible[1]["text"]))):
            return True
    return False


def _opencode_extract_session_events(con, sid, msg_cols, part_cols, sess_stamp, issues, *, meta=None, exclusions=()):
    """按 time_created ASC, seq ASC 与 ordinal ASC 提取单条 OpenCode 会话的可见事件。"""
    q = store.core.quote_sqlite_ident
    msg_want = [
        c
        for c in ("id", "role", "type", "seq", "synthetic", "ignored", "hidden", "time_created", "time_updated", "data")
        if c in msg_cols
    ]
    msg_order_parts = []
    if "time_created" in msg_cols:
        msg_order_parts.append(f"COALESCE({q('time_created')}, 0) ASC")
    if "seq" in msg_cols:
        msg_order_parts.append(f"COALESCE({q('seq')}, 0) ASC")
    msg_order_parts.append("rowid ASC")
    msg_sql = (
        f"SELECT {','.join(q(c) for c in msg_want)} FROM {q('session_message')} "
        f"WHERE {q('session_id')} COLLATE BINARY=? ORDER BY {', '.join(msg_order_parts)}"
    )
    msg_rows = con.execute(msg_sql, (sid,)).fetchall()

    part_want = [
        c
        for c in (
            "message_id",
            "seq",
            "ordinal",
            "type",
            "synthetic",
            "ignored",
            "hidden",
            "call_id",
            "time_created",
            "time_updated",
            "data",
        )
        if c in part_cols
    ]
    part_order_parts = []
    if "ordinal" in part_cols:
        part_order_parts.append(f"COALESCE({q('ordinal')}, 0) ASC")
    if "seq" in part_cols:
        part_order_parts.append(f"COALESCE({q('seq')}, 0) ASC")
    if "time_created" in part_cols:
        part_order_parts.append(f"COALESCE({q('time_created')}, 0) ASC")
    part_order_parts.append("rowid ASC")
    part_sql = (
        f"SELECT {','.join(q(c) for c in part_want)} FROM {q('session_part')} "
        f"WHERE {q('session_id')} COLLATE BINARY=? ORDER BY {', '.join(part_order_parts)}"
    )
    parts_by_msg: dict[str, list[dict]] = {}
    for prow in con.execute(part_sql, (sid,)):
        prec = dict(zip(part_want, prow))
        mid = _text(prec.get("message_id")).strip()
        parts_by_msg.setdefault(mid, []).append(prec)

    events = []
    unresolved_text = False
    for mrow in msg_rows:
        mrec = dict(zip(msg_want, mrow))
        mid = _text(mrec.get("id")).strip()
        # 隐藏消息也能证明分段归属，须先匹配，再按可见性筛选消息。
        msg_parts = parts_by_msg.pop(mid, ()) if mid else ()
        mdata = _opencode_parse_json_dict(mrec.get("data"), issues)
        invalid_data = mdata is None
        if mdata is None:
            mdata = {}
        mpath = _mapping(mdata.get("path"))
        raw_msg_dirs = (mpath.get("cwd"), mpath.get("root"), *_event_directories(mdata))
        if any(isinstance(d, str) and "\x00" in d for d in raw_msg_dirs):
            raise ValueError("invalid_directory")
        clean_msg_dirs = [
            d.strip()
            for d in raw_msg_dirs
            if isinstance(d, str) and d.strip() and d.strip() not in ("/", "\\")
        ]
        if clean_msg_dirs:
            if _denied_cwd(clean_msg_dirs, exclusions):
                if isinstance(meta, dict):
                    meta["_denied"] = True
                return []
            if isinstance(meta, dict):
                dir_map = meta.setdefault("_directories", {})
                for d_item in clean_msg_dirs:
                    norm_d = os.path.normpath(d_item)
                    dir_map[norm_d] = None
                    if Path(norm_d).is_absolute():
                        meta.setdefault("cwd", d_item)
        if (
            _opencode_flag_true(mrec.get("synthetic"))
            or _opencode_flag_true(mrec.get("ignored"))
            or _opencode_flag_true(mrec.get("hidden"))
        ):
            continue
        merged_mdata = {
            **{k: mrec[k] for k in ("role", "type") if mrec.get(k) is not None and k not in mdata},
            **mdata,
        }
        if card_events.opencode_hidden(merged_mdata) or mdata.get("summary") is True:
            continue
        raw_role = _text(mdata.get("role") or mrec.get("role") or mrec.get("type") or mdata.get("type")).strip().casefold()
        role = {"human": "user", "model": "assistant", "agent": "assistant"}.get(raw_role, raw_role)
        if role in ("", "message") or (invalid_data and role in ("user", "assistant")):
            # 先完成其余消息的目录排除检查。没有可见正文的坏消息不阻止保留同场有效消息。
            unresolved_text = unresolved_text or _opencode_has_text(msg_parts, mdata)
            continue
        if role not in ("user", "assistant"):
            continue
        mtime_obj = _mapping(mdata.get("time"))
        msg_stamp = _time(
            mrec.get("time_created")
            or mtime_obj.get("created")
            or mrec.get("time_updated")
            or sess_stamp
        ) or sess_stamp

        emitted: list[tuple[str, str, str, str]] = []
        if msg_parts:
            for prec in msg_parts:
                visible = _opencode_visible_part(prec, issues)
                if visible is None:
                    continue
                kind, pdata = visible
                if kind == "unresolved":
                    unresolved_text = True
                    continue
                ptime_obj = _mapping(pdata.get("time"))
                part_stamp = _time(
                    prec.get("time_created")
                    or ptime_obj.get("start")
                    or ptime_obj.get("created")
                    or prec.get("time_updated")
                ) or msg_stamp
                if kind == "text":
                    cleaned = _safe_message(_clean(pdata["text"], issues), issues)
                    if not cleaned:
                        continue
                    if emitted and emitted[-1][0] == role:
                        prev_role, prev_body, prev_stamp, prev_branch = emitted[-1]
                        emitted[-1] = (prev_role, prev_body + "\n" + cleaned, prev_stamp, prev_branch)
                    else:
                        emitted.append((role, cleaned, part_stamp, ""))
                else:
                    tname = card_events.opencode_tool_name(pdata)
                    clean_tool = _safe_message(_clean(tname, issues), issues) if tname else ""
                    tool_label = clean_tool if re.fullmatch(r"[\w.-]{1,100}", clean_tool) else "工具"
                    emitted.append(("tool", "调用工具: " + tool_label, part_stamp, ""))
        else:
            for btype, btext in _opencode_inline_blocks(mdata):
                if btype == "unresolved":
                    unresolved_text = True
                    continue
                cleaned = _safe_message(_clean(btext, issues), issues)
                if btype == "tool":
                    tool_label = cleaned if re.fullmatch(r"[\w.-]{1,100}", cleaned) else "工具"
                    emitted.append(("tool", "调用工具: " + tool_label if cleaned else "工具返回结果", msg_stamp, ""))
                elif cleaned:
                    if emitted and emitted[-1][0] == role:
                        prev_role, prev_body, prev_stamp, prev_branch = emitted[-1]
                        emitted[-1] = (prev_role, prev_body + "\n" + cleaned, prev_stamp, prev_branch)
                    else:
                        emitted.append((role, cleaned, msg_stamp, ""))
        events.extend(emitted)
    if unresolved_text:
        raise ValueError("unresolved_message")
    if any(_opencode_has_text(group) for group in parts_by_msg.values()):
        raise ValueError("orphan_text_part")
    return events


def _opencode_sessions(data_dir, cfg, issues, *, include_meta: bool = False):
    """经 L0 只读快照原语增量读取 OpenCode v2.6.5 会话库（opencode.db）。"""
    data_dir = store.policy_path(data_dir)
    if private_session_tree(data_dir):
        return
    eff_excl = store.effective_exclusions(cfg)
    db = data_dir / "opencode.db"
    paths = [db.with_name(db.name + ext) for ext in ("", "-wal", "-shm", "-journal")]
    if any(store.is_excluded_path(p, eff_excl) for p in paths):
        return
    try:
        if not os.path.lexists(store.core.win_fs_path(store.safe_path(db))):
            return
        ext_state = cfg.get("_ext_snap_state")
        ext_ws = (ext_state / ".ext-sqlite-snap") if isinstance(ext_state, Path) else None
        with store.open_external_sqlite(
            db,
            workspace_dir=ext_ws,
            state=ext_state,
            cfg=cfg,
            side=cfg.get("_sync_side") or cfg.get("side"),
            scheduled=bool(cfg.get("_scheduled", False)),
            in_memory_if_clean=bool(cfg.get("_ext_dry", False)),
            warnings_out=cfg.get("_storage_warnings"),
        ) as con:
            tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND rootpage>0")}
            q = store.core.quote_sqlite_ident
            required = {"session_v2", "session_message", "session_part"}
            if not required.issubset(tables):
                # 未初始化的库可能只有空表。任一会话表已有记录时，缺表意味着无法确认采集完整。
                if any(con.execute(f"SELECT 1 FROM {q(t)} LIMIT 1").fetchone() for t in required & tables):
                    issues.append("unsupported_sqlite")
                return
            project_worktrees: dict[str, str] = {}
            if "project" in tables:
                proj_cols = {r[1] for r in con.execute(f"PRAGMA table_info({q('project')})")}
                if {"id", "worktree"}.issubset(proj_cols):
                    for pid, wt in con.execute(f"SELECT {q('id')}, {q('worktree')} FROM {q('project')}"):
                        pid_s = _text(pid).strip()
                        wt_s = _text(wt).strip()
                        if pid_s and wt_s:
                            project_worktrees[pid_s] = wt_s

            scols = {r[1] for r in con.execute(f"PRAGMA table_info({q('session_v2')})")}
            mcols = {r[1] for r in con.execute(f"PRAGMA table_info({q('session_message')})")}
            pcols = {r[1] for r in con.execute(f"PRAGMA table_info({q('session_part')})")}
            if (
                "id" not in scols
                or not {"id", "session_id", "data"}.issubset(mcols)
                or not {"message_id", "session_id", "data"}.issubset(pcols)
            ):
                issues.append("unsupported_sqlite")
                return

            # 缺少会话行时无法确认目录和可见性。只核对标识，不读取无归属记录的正文。
            for table in ("session_message", "session_part"):
                if con.execute(
                    f"SELECT 1 FROM {q(table)} WHERE session_id IS NULL OR session_id COLLATE BINARY "
                    "NOT IN (SELECT id FROM session_v2 WHERE id IS NOT NULL) LIMIT 1"
                ).fetchone():
                    issues.append("sqlite_orphan_session")
                    break

            sess_want = [
                c for c in ("id", "project_id", "parent_id", "directory", "time_created", "time_updated", "time_archived")
                if c in scols
            ]
            sess_order = (
                f"COALESCE({q('time_created')}, 0) ASC, rowid ASC"
                if "time_created" in scols
                else "rowid ASC"
            )
            sess_rows = con.execute(
                f"SELECT {','.join(q(c) for c in sess_want)} FROM {q('session_v2')} ORDER BY {sess_order}"
            ).fetchall()

            for srow in sess_rows:
                srec = dict(zip(sess_want, srow))
                sid = _text(srec.get("id")).strip()
                if not sid:
                    continue
                if _text(srec.get("parent_id")).strip():
                    continue
                if _opencode_is_archived(srec.get("time_archived")):
                    continue
                proj_id = _text(srec.get("project_id")).strip()
                raw_dir = _text(srec.get("directory")).strip()
                worktree = project_worktrees.get(proj_id, "")
                if "\x00" in raw_dir or "\x00" in worktree:
                    issues.append("sqlite_invalid_directory")
                    continue
                if raw_dir in ("/", "\\"):
                    raw_dir = ""
                if worktree in ("/", "\\"):
                    worktree = ""
                candidate_dirs = [d for d in (raw_dir, worktree) if d]
                if _denied_cwd(candidate_dirs, eff_excl):
                    continue
                chosen_dir = raw_dir or worktree
                sess_stamp = _time(srec.get("time_created") or srec.get("time_updated"))
                meta = {"sid": sid, "file": str(db)}
                if sess_stamp:
                    meta["stamp"] = sess_stamp
                if chosen_dir:
                    meta["cwd"] = chosen_dir
                    meta["_directories"] = {os.path.normpath(d): None for d in candidate_dirs}
                    chosen_norm = Path(os.path.normpath(chosen_dir))
                    if chosen_norm.is_absolute():
                        matched_root = _match_project(chosen_norm, cfg["projects"])
                        if matched_root is not None:
                            meta["_project_root"] = matched_root
                sess_issue_start = len(issues)
                try:
                    events = _opencode_extract_session_events(
                        con, sid, mcols, pcols, sess_stamp, issues, meta=meta, exclusions=eff_excl
                    )
                    if meta.get("_denied") or _denied_cwd([meta.get("cwd")], eff_excl):
                        continue
                    if not meta.get("_project_root") and meta.get("cwd"):
                        cwd_norm = Path(os.path.normpath(meta["cwd"]))
                        if cwd_norm.is_absolute():
                            matched_root = _match_project(cwd_norm, cfg["projects"])
                            if matched_root is not None:
                                meta["_project_root"] = matched_root
                    if not events:
                        issues.append("no_visible_turns")
                        continue
                    data: dict[str, list[tuple[str, str, str, str]]] = {}
                    size = 0
                    day = ""
                    for ev in events:
                        size += len(ev[1].encode("utf8")) + 128
                        if size > store.MAX_DOCUMENT:
                            raise ValueError("oversize_session")
                        day = ev[2][:10] or day or sess_stamp[:10]
                        data.setdefault(day, []).append(ev)
                    extra_ids = (proj_id,) if len(proj_id) >= 12 else ()
                    meta["_clean"] = len(issues) == sess_issue_start
                    for ev_day, day_events in data.items():
                        item, doc = session_doc(
                            cfg,
                            {**meta, "stamp": day_events[0][2] or ev_day or sess_stamp},
                            "opencode",
                            day_events,
                            sid,
                            extra_ids=extra_ids,
                        )
                        if ev_day:
                            item["key"] = ev_day + "-" + item["key"]
                        if include_meta:
                            yield item, doc, meta
                        else:
                            yield item, doc
                except _SAFE_FAILURES as error:
                    cause = str(error)
                    issues.append(
                        "sqlite_" + cause
                        if cause in {"unsafe_text", "oversize_session", "invalid_directory", "project_mismatch",
                                     "orphan_text_part", "unresolved_message"}
                        else "unreadable_sqlite_session"
                    )
    except store.StorageBudgetError:
        raise
    except _SAFE_FAILURES as error:
        issues.append(_classify_external_sqlite_issue(error))


def _is_valid_agy_full_transcript(full_path: Path) -> bool:
    """校验 Antigravity transcript_full.jsonl 为非空安全普通文件、首行合法 JSON 且不含超 8 MiB 单行。"""
    if not store.core.is_safe_local_path(full_path):
        return False
    try:
        target = store.safe_path(full_path)
        fs_target = store.core.win_fs_path(target)
        st = store.regular(target)
        if st.st_size <= 0:
            return False
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        max_line = store.core.CODEX_META_MAX_LINE_BYTES
        with os.fdopen(os.open(fs_target, flags), "rb") as fp:
            if not os.path.samestat(st, os.fstat(fp.fileno())):
                return False
            saw_json = False
            while True:
                chunk = fp.readline(max_line + 1)
                if not chunk:
                    break
                if len(chunk) > max_line:
                    return False
                if not saw_json and chunk.strip():
                    obj = json.loads(chunk.decode("utf-8", errors="replace"))
                    if not isinstance(obj, dict):
                        return False
                    saw_json = True
                    if st.st_size <= max_line:
                        break
        return saw_json
    except (OSError, ValueError, UnicodeError, RecursionError):
        return False


def _transcripts(cfg, issues):
    eff_excl = store.effective_exclusions(cfg)
    folders = roots()
    headless = next((p.parent / "headless-sessions" for client, p in folders
                     if client == "dsh" and p.name == "sessions"), None)
    if headless and cfg.get("include_dsh_headless"):
        folders.append(("dsh", headless))
    elif headless and not store.is_excluded_path(headless, eff_excl):
        try:
            if store.core.win_fs_path(store.safe_path(headless)).is_dir():
                issues.append("dsh_headless_not_selected")
        except (OSError, ValueError):
            issues.append("dsh_headless_not_selected")
    for p in cfg['projects']:
        project_root = Path(p)
        for name, sub in [('generic', 'sessions'), ('generic', 'transcripts'), ('codex', '.codex/sessions'),
                         ('codex', '.codex/archived_sessions'), ('claude', '.claude/projects'),
                         ('dsh', '.dsh/sessions'), ('antigravity', '.gemini/antigravity/brain')]:
            folders.append((name, project_root / sub))
    seen = set()
    for client, root in folders:
        selected = client == "dsh" and root == headless and cfg.get("include_dsh_headless")
        for path in _walk(root, cfg, issues, allow_headless=selected):
            if path in seen:
                continue
            seen.add(path)
            fname = path.name.casefold()
            if root == headless and not _DSH_TRANSCRIPT.fullmatch(fname):
                continue
            if fname.endswith(('.pb', '.bin')):
                # 部分历史安装同时保留二进制和可见文本。两者内容不作等价断言。
                alternate = False
                if (client == 'antigravity' and root.name == 'conversations'
                        and re.fullmatch(r'[A-Za-z0-9_-]+', path.stem)):
                    directory = root.parent / "brain" / path.stem / ".system_generated"
                    if not store.is_excluded_path(directory, eff_excl):
                        alternate = any(
                            f.name.casefold() in ("transcript.jsonl", "transcript_full.jsonl")
                            and store.core.win_fs_path(f).is_file()
                            and not store.core.is_reparse_or_link(f)
                            for f in _walk(directory, cfg, issues)
                        )
                issues.append("binary_with_transcript" if alternate else "unsupported_binary")
                continue
            if not fname.endswith(_EXTENSIONS) or fname.endswith("_user_prompts.jsonl") or fname == "journal.jsonl":
                continue
            if client == 'antigravity' and '/brain/' in root.as_posix().casefold() + '/':
                if not fname.startswith('transcript'):
                    continue
                if fname == 'transcript.jsonl':
                    sibling_full = path.with_name('transcript_full.jsonl')
                    if (
                        not store.is_excluded_path(sibling_full.absolute(), eff_excl)
                        and _is_valid_agy_full_transcript(sibling_full)
                    ):
                        continue
                elif fname == 'transcript_full.jsonl':
                    sibling_compact = path.with_name('transcript.jsonl')
                    if (
                        store.core.is_safe_local_path(sibling_compact)
                        and store.core.win_fs_path(sibling_compact).is_file()
                        and not _is_valid_agy_full_transcript(path)
                    ):
                        continue
            if fname.endswith('.json') and not (
                fname.startswith(('session', 'sess-', 'sess_', 'rollout-', 'conversation', 'transcript'))
                or root.name == 'conversations'
            ):
                continue
            yield client, path, {}


def _session(path, cfg, client, decompress, meta, issues, expected_sid=''):
    eff_excl = store.effective_exclusions(cfg)
    meta["file"] = str(path)
    meta["_project_root"] = _match_project(path, cfg["projects"])
    headless = store.path_is_relative_to(path.absolute(), _dsh_home() / "headless-sessions")
    if headless and (not cfg.get("include_dsh_headless") or client != "dsh"
                     or not _DSH_TRANSCRIPT.fullmatch(path.name)):
        return
    if path.name.lower().startswith('agent-') or 'subagents' in path.parts:
        meta.update(subagent=True, child=store.digest(path.stem))
    if '.system_generated' in path.parts:
        meta.setdefault('sid', path.parts[path.parts.index('.system_generated')-1])
    elif client == 'dsh' and path.name.startswith('session.') and path.parent.name not in ('sessions', 'headless-sessions'):
        meta.setdefault('sid', path.parent.name)
    sessions = {}
    day = ""
    size = 0
    observed = set()

    def records():
        for row in read_events(path, decompress, issues):
            # 只区分已知的运行记录和未知结构，不保存原文。
            if isinstance(row, dict):
                kind = _text(row.get("type"))
                if headless:
                    # 仅采集 DSH 持久化事件，不从命令行输出、工具返回值或推理块推断发言。
                    if kind == "session":
                        header_id = _text(row.get("id"))
                        if header_id and meta.setdefault("sid", header_id) != header_id:
                            raise ValueError("mixed_session")
                    elif kind not in _DSH_VISIBLE:
                        continue
                if len(observed) < 128:
                    observed.add(kind)
            yield row

    for event in parse(records(), meta, issues, exclusions=eff_excl):
        size += len(event[1].encode('utf8')) + 128
        if size > store.MAX_DOCUMENT:
            raise ValueError("oversize_session")
        day = event[2][:10] or day or meta.get('stamp', '')[:10]
        sessions.setdefault(day, []).append(event)
    if (cfg.get("_require_origin") and not meta.get("_project_root")
            and not any(Path(p).is_absolute() for p in meta.get("_directories", ()))):
        meta["_denied"] = True
    if meta.get("_denied"):
        # 旧暂存可能没有记录嵌套的目录字段，按本次复查的原件路径补充排除。
        cfg.setdefault("_denied_sources", set()).add(Path(os.path.normpath(path)))
    if client == "codex" and meta.get("sid") and (sessions or meta.get("_echoes")):
        meta["_sql_seen"] = _sql_seen(meta, cfg, sessions)
    if not sessions:
        if expected_sid and not meta.get("sid") and not meta.get("_denied"):
            store.mask_stop_ids("", path, cfg, expected_sid)
        known = {
            "claude": {
                "started", "launched", "result", "failed", "ai-title", "api-request",
                "api-request-blob", "api-request-route", "api-request-shape", "atis-latch",
                "attachment", "call-started", "cost-state", "file-history-delta",
                "file-history-snapshot", "last-prompt", "mode", "queue-operation",
                "summary", "system", "tools-used",
            },
            "antigravity": {"SYSTEM_MESSAGE", "PLANNER_RESPONSE", "GENERIC", "CHECKPOINT", "ERROR_MESSAGE"},
            "dsh": {
                "session", "action-cards/decision", "agent-preset/selected", "agent/inbox/spliced",
                "approval/asked", "approval/decided", "approval/policy", "assistant/attempt",
                "assistant/message", "command/done", "command/run", "compaction/end",
                "compaction/prune", "compaction/start", "compaction/summary", "deliverables/presented",
                "developer/message", "feedback/message-delete", "feedback/message-put", "feedback/record",
                "goal/change", "hook/invoked", "hook/result", "image/offload",
                "job/registered", "job/settled", "llm/retry", "llm/retry-started",
                "model/selection", "permission/preset", "plan/mode", "request/context",
                "request/header", "sandbox/mode", "schedule/change", "session-log-deepseek/delivery-accepted",
                "session/end-seed", "session/title", "session/title-llm-request", "step/end",
                "step/start", "subagent/catalog", "subagent/descriptor", "subagent/model-selection-policy",
                "system/message", "team/member", "team/message/delivered", "team/message/queued",
                "team/mode", "team/task", "todo/write", "tool-workflow/agent-end",
                "tool-workflow/agent-start", "tool-workflow/run-end", "tool-workflow/run-start", "tool/call",
                "tool/ptc-dispatch", "tool/ptc-dispatch-start", "tool/result", "turn/end",
                "turn/start", "user/message", "web/deepseek-search-llm-request", "working-directory/change",
                "workspace-root/change", "workspace/changes",
            },
            "codex": {
                "session_meta", "response_item", "event_msg", "turn_context",
                "compacted", "token_usage_record", "world_state", "inter_agent_communication_metadata",
            },
        }
        if meta.get("_denied") or _denied_cwd([meta.get("cwd")], eff_excl):
            return None
        if observed and observed <= known.get(client, set()):
            issues.append("no_visible_turns")
        else:
            issues.append('empty_or_unrecognized')
        return None
    if expected_sid and meta.get('sid') and expected_sid != meta['sid']:
        issues.append('session_mismatch')
        return None
    if meta.get("_denied") or _denied_cwd([meta.get('cwd')], eff_excl):
        return None
    fallback = store.digest(os.path.normcase(str(path)))
    if client == 'codex' and path.name.startswith('rollout-'):
        fallback = path.name
    raw_stem = path.stem
    stem_id = (
        raw_stem
        if len(raw_stem) >= 12
        and raw_stem.casefold() not in ("transcript", "transcript_full")
        and not _DSH_TRANSCRIPT.fullmatch(path.name)
        and not _DSH_TRANSCRIPT.fullmatch(raw_stem)
        else ""
    )
    for day, events in sessions.items():
        metadata = {**meta, "stamp": events[0][2] or day}
        item, doc = session_doc(cfg, metadata, client, events, fallback, extra_ids=(stem_id,) if stem_id else ())
        if day:
            item["key"] = day + "-" + item["key"]
        yield item, store.mask_stop_ids(doc, path, cfg, expected_sid if not meta.get("sid") else "")


def _project_moves(cfg, meta, item, text, previous):
    """仅同一路径的旧缓存能证明归属变更。按旧项目重算整份正文摘要，不能只看会话键。"""
    if item.get("revision") or item.get("kind") != "项目" or "_moves" not in cfg:
        return
    root = meta.get("_project_root")
    if not root:
        # 全局转录的存放路径不能证明课题归属。须有明确会话和一致的绝对工作目录证据。
        directories = meta.get("_directories") or {}
        if not meta.get("sid") or not directories or any(not Path(p).is_absolute() for p in directories):
            return
        matches = {_match_project(p, cfg["projects"]) for p in directories}
        if len(matches) != 1 or None in matches:
            return
        root = matches.pop()
        alias = cfg["projects"][root]
        if item["project"] != alias + "-" + store.digest("alias", alias):
            return
    for parent, name in cfg["projects"].items():
        if parent == root or not store.path_is_relative_to(root, parent):
            continue
        old_project = name + "-" + store.digest("alias", name)
        if old_project == item["project"]:
            continue
        old = store.make_path({**item, "project": old_project})
        proof = previous.get(old)
        if proof:
            body = text.replace(f"项目 `{item['project']}`", f"项目 `{old_project}`", 1)
            if store.fingerprint(body.encode("utf8")) != proof:
                proof = None
        proposal = (store.make_path(item), proof)
        moves = cfg["_moves"]
        moves[old] = proposal if moves.get(old, proposal) == proposal else None


def _agy_brain_session_dir(path: Path, client: str) -> Path | None:
    if client != "antigravity" or ".system_generated" not in path.parts:
        return None
    idx = path.parts.index(".system_generated")
    if idx < 2:
        return None
    bdir = Path(*path.parts[:idx])
    if bdir.parent.name.casefold() != "brain":
        return None
    return bdir


def _agy_brain_plan_stat_sig(path: Path, cfg: dict, client: str) -> list:
    eff_excl = store.effective_exclusions(cfg)
    bdir = _agy_brain_session_dir(path, client)
    if bdir is None or store.is_excluded_path(bdir, eff_excl):
        return []
    sigs = []
    for pname in store.AGY_BRAIN_PLAN_FILES:
        cand = bdir / pname
        if store.is_excluded_path(cand, eff_excl):
            continue
        try:
            if store.core.is_safe_local_path(cand) and not store.core.is_reparse_or_link(cand):
                st = store.core.win_fs_path(cand).lstat()
                if store.stat.S_ISREG(st.st_mode) and 0 < st.st_size <= store.core.CODEX_META_MAX_LINE_BYTES:
                    sigs.append([pname, st.st_size, st.st_mtime_ns, st.st_ctime_ns])
        except OSError:
            continue
    return sigs


def _agy_brain_plan_docs(path: Path, cfg: dict, client: str, meta: dict, issues: list[str]):
    eff_excl = store.effective_exclusions(cfg)
    bdir = _agy_brain_session_dir(path, client)
    if bdir is None or store.is_excluded_path(bdir, eff_excl):
        return
    sid = meta.get("sid") or bdir.name
    for pname in store.AGY_BRAIN_PLAN_FILES:
        cand = bdir / pname
        if store.is_excluded_path(cand, eff_excl):
            continue
        try:
            if not store.core.is_safe_local_path(cand) or store.core.is_reparse_or_link(cand):
                continue
            fs_cand = store.core.win_fs_path(store.safe_path(cand))
            if not fs_cand.is_file():
                continue
            raw_txt = store.read_bytes(cand, store.core.CODEX_META_MAX_LINE_BYTES).decode("utf-8-sig", errors="replace").strip()
            if not raw_txt:
                continue
            clean_txt = _safe_message(raw_txt, issues)
            if not clean_txt.strip():
                continue
            key = store.digest("交接", "antigravity-brain", sid, pname)
            plan_meta = {**meta, "file": str(cand)}
            item = _item(cfg, plan_meta, "交接", key)
            body = f"# 交接 {key}\n\n## Antigravity 规划附件 `{pname}`\n\n{clean_txt}\n"
            yield item, store.redact(body, [sid, bdir.name])
        except _SAFE_FAILURES:
            issues.append("unreadable_project_document")


def _probe_codex_rollout_header(path: Path, decompress) -> dict:
    """有界读取 Codex rollout 首行元数据（同时支持 .jsonl 与 .jsonl.zst/.zstd），零整文件解压。"""
    info = {
        "sid": "",
        "base_tid": "",
        "ordinal": 0,
        "meta_ts": "",
        "has_history_base": False,
    }
    try:
        suffix = path.suffix.casefold()
        if suffix in (".zst", ".zstd"):
            probe_issues: list[str] = []
            gen = decompress(path, probe_issues)
            try:
                first_raw = next(gen, None)
            finally:
                gen.close()
        else:
            first_raw = store.core.read_bounded_first_line(path)
        if not first_raw or not first_raw.strip():
            return info
        obj = json.loads(first_raw)
        if not isinstance(obj, dict) or obj.get("type") != "session_meta":
            return info
        pay = _mapping(obj.get("payload"))
        info["sid"] = _text(pay.get("id")).strip()
        if type(obj.get("ordinal")) is int and obj["ordinal"] >= 0:
            info["ordinal"] = obj["ordinal"]
        info["meta_ts"] = _time(pay.get("timestamp") or obj.get("timestamp"))
        hbase = _mapping(pay.get("history_base"))
        if hbase:
            info["has_history_base"] = True
            info["base_tid"] = _text(hbase.get("thread_id")).strip()
    except (OSError, ValueError, TypeError, UnicodeError, RecursionError):
        pass
    return info


def _group_codex_rollout_shards(
    raw_items: list[tuple[str, Path, dict]],
    decompress,
    path_to_sid: dict[str, str],
    epoch_to_sid: dict[str, str],
) -> list[list[dict]]:
    """将扫描到的转录按单文件或同逻辑会话 Codex 多分片序列分组，保留同 stem 副本独立冲突校验。"""
    codex_indices = [
        idx for idx, (client, path, _) in enumerate(raw_items)
        if client == "codex" and _parse_codex_rollout_stem(path.name) is not None
    ]
    if len(codex_indices) < 2 and not any("_" in raw_items[i][1].name for i in codex_indices):
        return [[{"client": c, "path": p, "meta": m, "epoch_id": "", "logical_sid": ""}] for c, p, m in raw_items]

    probed: dict[int, dict] = {}
    known_sids: set[str] = set(path_to_sid.values()) | set(epoch_to_sid.values())
    for idx in codex_indices:
        _, path, _ = raw_items[idx]
        parsed_name = _parse_codex_rollout_stem(path.name)
        assert parsed_name is not None
        stem, rollout_ts, rest = parsed_name
        hdr = _probe_codex_rollout_header(path, decompress)
        norm_p = os.path.normcase(str(path.absolute()))
        logical_sid = hdr["sid"] or path_to_sid.get(norm_p) or ""
        if logical_sid:
            known_sids.add(logical_sid)
        probed[idx] = {
            "stem": stem,
            "rollout_ts": rollout_ts,
            "rest": rest,
            "hdr": hdr,
            "logical_sid": logical_sid,
            "epoch_id": "",
        }

    for idx, info in probed.items():
        rest = info["rest"]
        logical_sid = info["logical_sid"]
        hdr_sid = info["hdr"]["sid"]
        resolved_sid = ""
        resolved_ep = ""
        if logical_sid:
            ep = _extract_epoch_for_sid(rest, logical_sid)
            if ep:
                resolved_sid, resolved_ep = logical_sid, ep
        if not resolved_ep and "_" in rest:
            for cand_sid in sorted(known_sids, key=len, reverse=True):
                ep = _extract_epoch_for_sid(rest, cand_sid)
                if ep and (not logical_sid or logical_sid in (cand_sid, ep, f"{cand_sid}_{ep}")):
                    resolved_sid, resolved_ep = cand_sid, ep
                    break
            if not resolved_ep:
                cand_sid, _, ep = rest.partition("_")
                if (
                    _CODEX_SID_TOKEN_RE.fullmatch(cand_sid)
                    and _CODEX_SID_TOKEN_RE.fullmatch(ep)
                    and (not hdr_sid or hdr_sid in (cand_sid, ep, f"{cand_sid}_{ep}"))
                    and (not logical_sid or logical_sid in (cand_sid, ep, f"{cand_sid}_{ep}"))
                ):
                    resolved_sid, resolved_ep = cand_sid, ep
        if resolved_ep:
            info["logical_sid"] = resolved_sid
            info["epoch_id"] = resolved_ep
            known_sids.add(resolved_sid)
            epoch_to_sid.setdefault(resolved_ep, resolved_sid)
        elif logical_sid in epoch_to_sid:
            parent_sid = epoch_to_sid[logical_sid]
            info["epoch_id"] = logical_sid
            info["logical_sid"] = parent_sid

    by_sid: dict[str, list[int]] = {}
    for idx, info in probed.items():
        if info["logical_sid"]:
            by_sid.setdefault(info["logical_sid"], []).append(idx)

    grouped_first_idx: dict[int, list[dict]] = {}
    consumed: set[int] = set()
    for logical_sid, idx_list in by_sid.items():
        primary_by_stem: dict[str, int] = {}
        duplicate_indices: list[int] = []
        for idx in idx_list:
            stem_key = probed[idx]["stem"].casefold()
            if stem_key not in primary_by_stem:
                primary_by_stem[stem_key] = idx
            else:
                duplicate_indices.append(idx)
        distinct_indices = list(primary_by_stem.values())
        if len(distinct_indices) < 2 and not any(probed[i]["epoch_id"] for i in distinct_indices):
            continue
        distinct_indices.sort(
            key=lambda i: (
                probed[i]["hdr"]["meta_ts"] or probed[i]["rollout_ts"],
                probed[i]["hdr"]["ordinal"],
                1 if (probed[i]["epoch_id"] or probed[i]["hdr"]["has_history_base"]) else 0,
                probed[i]["rollout_ts"],
                raw_items[i][1].name,
            )
        )
        anchor = min(distinct_indices)
        grouped_first_idx[anchor] = [
            {
                "client": "codex",
                "path": raw_items[i][1],
                "meta": raw_items[i][2],
                "epoch_id": probed[i]["epoch_id"],
                "logical_sid": logical_sid,
            }
            for i in distinct_indices
        ]
        consumed.update(distinct_indices)

    batches: list[list[dict]] = []
    for idx, (client, path, meta) in enumerate(raw_items):
        if idx in grouped_first_idx:
            batches.append(grouped_first_idx[idx])
        elif idx not in consumed:
            p_info = probed.get(idx)
            batches.append([
                {
                    "client": client,
                    "path": path,
                    "meta": meta,
                    "epoch_id": p_info["epoch_id"] if p_info else "",
                    "logical_sid": p_info["logical_sid"] if p_info else "",
                }
            ])
    return batches


def _rewrite_codex_epoch_row_ids(row: dict, aliases: tuple[str, ...], logical_sid: str) -> dict:
    """将重跑分片内部携带的 epoch_id 或 <sid>_<epoch_id> 会话字段统一映射回逻辑主会话 sid。"""
    carrier_fields = ("thread_id", "threadId", "session_id", "sessionId", "conversation_id", "conversationId")
    out = row
    copied = False
    for skey in carrier_fields:
        if out.get(skey) in aliases:
            if not copied:
                out = dict(out)
                copied = True
            out[skey] = logical_sid
    if card_events.kind(out) == "session" and "data" not in out and "payload" not in out and out.get("id") in aliases:
        if not copied:
            out = dict(out)
            copied = True
        out["id"] = logical_sid
    for sub_key in ("payload", "data", "message", "userInput", "metadata", "internal_chat_message_metadata_passthrough"):
        sub = out.get(sub_key)
        if not isinstance(sub, dict):
            continue
        sub_fields = ("id", *carrier_fields) if (sub_key == "payload" and card_events.kind(out) == "session_meta") else carrier_fields
        sub_copied = False
        for skey in sub_fields:
            if sub.get(skey) in aliases:
                if not sub_copied:
                    sub = dict(sub)
                    sub_copied = True
                sub[skey] = logical_sid
        if sub_copied:
            if not copied:
                out = dict(out)
                copied = True
            out[sub_key] = sub
    return out


def _codex_merged_session(shards: list[dict], cfg: dict, decompress, meta: dict, issues: list[str], expected_sid: str = ""):
    """按分片时间与事件序去重拼接同一 Codex 逻辑会话的多份 rollout 分片，产出单一现役归档。"""
    logical_sid = shards[0]["logical_sid"]
    paths = [s["path"] for s in shards]
    meta["sid"] = logical_sid
    meta["file"] = str(paths[0])
    meta["_files"] = [str(p) for p in paths]
    for p in paths:
        matched_root = _match_project(p, cfg["projects"])
        if matched_root and not meta.get("_project_root"):
            meta["_project_root"] = matched_root

    sessions: dict[str, list[tuple[str, str, str, str]]] = {}
    day = ""
    size = 0
    observed: set[str] = set()
    emitted_counts: collections.Counter[tuple[str, str, str, str]] = collections.Counter()
    epoch_ids: list[str] = []

    for shard in shards:
        s_path: Path = shard["path"]
        ep_id: str = shard["epoch_id"]
        if ep_id and ep_id not in epoch_ids:
            epoch_ids.append(ep_id)
        s_meta: dict = {"sid": logical_sid}
        ep_aliases = (ep_id, f"{logical_sid}_{ep_id}") if ep_id else ()

        def shard_records(cur_path=s_path, aliases=ep_aliases):
            for row in read_events(cur_path, decompress, issues):
                if isinstance(row, dict):
                    kind = _text(row.get("type"))
                    if len(observed) < 128:
                        observed.add(kind)
                    if aliases:
                        row = _rewrite_codex_epoch_row_ids(row, aliases, logical_sid)
                        try:
                            decl = card_events.declared_session_id(row)
                        except ValueError:
                            decl = ""
                        if decl in aliases:
                            row = _rewrite_codex_epoch_row_ids(row, aliases, logical_sid)
                yield row

        remaining_overlap = emitted_counts.copy()
        in_untimed_prefix = bool(emitted_counts)
        shard_emitted: list[tuple[str, str, str, str]] = []
        eff_excl = store.effective_exclusions(cfg)
        for event in parse(shard_records(), s_meta, issues, exclusions=eff_excl):
            role, body, stamp, branch = event
            ev_sig = (role, body, stamp, branch)
            if stamp:
                if remaining_overlap[ev_sig] > 0:
                    remaining_overlap[ev_sig] -= 1
                    continue
                in_untimed_prefix = False
            else:
                if in_untimed_prefix and remaining_overlap[ev_sig] > 0:
                    remaining_overlap[ev_sig] -= 1
                    continue
                in_untimed_prefix = False
            size += len(body.encode("utf8")) + 128
            if size > store.MAX_DOCUMENT:
                raise ValueError("oversize_session")
            day = stamp[:10] or day or s_meta.get("stamp", "")[:10] or meta.get("stamp", "")[:10]
            sessions.setdefault(day, []).append(event)
            shard_emitted.append(ev_sig)
        for ev_sig in shard_emitted:
            emitted_counts[ev_sig] += 1

        if s_meta.get("_denied"):
            meta["_denied"] = True
        for d in s_meta.get("_directories", ()):
            meta.setdefault("_directories", {})[d] = None
        if s_meta.get("_tool_paths"):
            seen_tp = meta.setdefault("_tool_paths", [])
            if len(seen_tp) < 128:
                seen_tp.extend(s_meta["_tool_paths"][: 128 - len(seen_tp)])
        if s_meta.get("_echoes"):
            meta.setdefault("_echoes", set()).update(s_meta["_echoes"])
        for mkey in ("cwd", "remote", "parent", "stamp"):
            if s_meta.get(mkey):
                meta.setdefault(mkey, s_meta[mkey])
        if s_meta.get("branch"):
            meta["branch"] = s_meta["branch"]
        if s_meta.get("subagent"):
            meta["subagent"] = True

    if (cfg.get("_require_origin") and not meta.get("_project_root")
            and not any(Path(p).is_absolute() for p in meta.get("_directories", ()))):
        meta["_denied"] = True
    if meta.get("_denied"):
        denied_set = cfg.setdefault("_denied_sources", set())
        for p in paths:
            denied_set.add(Path(os.path.normpath(p)))
    meta["_epoch_ids"] = epoch_ids
    if logical_sid and (sessions or meta.get("_echoes")):
        base_seen = _sql_seen(meta, cfg, sessions)
        meta["_sql_seen"] = base_seen
        meta["_sql_seen_epochs"] = [
            {**base_seen, "id": store.digest("codex", ep)}
            for ep in epoch_ids
        ]
    if not sessions:
        known_codex = {
            "session_meta", "response_item", "event_msg", "turn_context",
            "compacted", "token_usage_record", "world_state", "inter_agent_communication_metadata",
        }
        if observed and observed <= known_codex:
            issues.append("no_visible_turns")
        else:
            issues.append("empty_or_unrecognized")
        return
    valid_expected = {logical_sid, *epoch_ids, *(f"{logical_sid}_{ep}" for ep in epoch_ids)}
    if expected_sid and logical_sid and expected_sid not in valid_expected:
        issues.append("session_mismatch")
        return
    if meta.get("_denied") or _denied_cwd([meta.get("cwd")], store.effective_exclusions(cfg)):
        return
    extra_stems = tuple(
        p.stem for p in paths if len(p.stem) >= 12
    ) + tuple(epoch_ids)
    for ev_day, day_events in sessions.items():
        metadata = {**meta, "stamp": day_events[0][2] or ev_day}
        item, doc = session_doc(cfg, metadata, "codex", day_events, paths[0].name, extra_ids=extra_stems)
        if ev_day:
            item["key"] = ev_day + "-" + item["key"]
        masked = doc
        for idx_p, p in enumerate(paths):
            masked = store.mask_stop_ids(masked, p, cfg, expected_sid if (idx_p == 0 and not logical_sid) else "")
        yield item, masked


def _find_codex_sibling_shards_for_stop(path: Path, sid: str, cfg: dict, issues: list[str], decompress) -> list[dict] | None:
    """在 on-stop 快速采集中定位同一 Codex 会话的相邻分片，防止单分片回写覆盖已合并主会话。"""
    parsed = _parse_codex_rollout_stem(path.name)
    if parsed is None:
        return None
    _, _, rest = parsed
    hdr = _probe_codex_rollout_header(path, decompress)
    candidate_sids: set[str] = set()
    for raw_tok in (hdr["sid"], sid, rest):
        tok = _text(raw_tok).strip()
        if not tok:
            continue
        if len(tok) >= 8:
            candidate_sids.add(tok)
        if "_" in tok:
            prefix = tok.split("_", 1)[0].strip()
            if len(prefix) >= 8:
                candidate_sids.add(prefix)
    if hdr["base_tid"] and (rest == hdr["base_tid"] or rest.startswith(hdr["base_tid"] + "_")):
        candidate_sids.add(hdr["base_tid"])
    if not candidate_sids:
        return None
    candidates: list[tuple[str, Path, dict]] = []
    seen_p: set[Path] = set()
    codex_roots = [r for c, r in roots() if c == "codex"] + [
        Path(p) / sub for p in cfg["projects"] for sub in (".codex/sessions", ".codex/archived_sessions")
    ]
    for croot in codex_roots:
        for cand in _walk(croot, cfg, issues):
            if cand in seen_p or not cand.name.casefold().endswith(_EXTENSIONS):
                continue
            if cand != path and not any(bs in cand.name for bs in candidate_sids):
                continue
            seen_p.add(cand)
            candidates.append(("codex", cand, {}))
    if len(candidates) < 2:
        return None
    for batch in _group_codex_rollout_shards(candidates, decompress, {}, {}):
        if len(batch) > 1 and any(s["path"] == path for s in batch):
            return batch
    return None


_NEGATIVE_STAT_ISSUE_CODES = frozenset({
    "oversize_session",
    "oversize_record",
    "unreadable_compressed",
    "malformed_record",
    "invalid_transcript",
    "empty_or_unrecognized",
    "unreadable_transcript",
})


def _mark_excluded_file(cfg: dict, path: Path, *, st: os.stat_result | None = None) -> None:
    cfg["_saw_excluded"] = True
    cfg.setdefault("_denied_sources", set()).add(Path(os.path.normpath(path)))
    state_obj = cfg.get("_state_dir")
    if isinstance(state_obj, Path) and not cfg.get("_ext_dry"):
        with store.contextlib.suppress(OSError, ValueError):
            rec = store.record_excluded_seen(state_obj, path, st=st)
            excl_map = cfg.get("_excluded_seen_map")
            if isinstance(excl_map, dict):
                excl_map[rec["path_sha256"]] = rec


def _stop_documents(cfg: dict, issues: list[str], decompress, stop: tuple):
    """处理 on-stop 钩子触发的单会话快速增量采集与同项目轻量文档更新。"""
    path_raw, cwd_raw, client, sid = stop
    path = store.policy_path(path_raw) if (path_raw is not None and str(path_raw).strip()) else None
    cwd = store.policy_path(cwd_raw) if (cwd_raw is not None and str(cwd_raw).strip()) else None
    eff_excl = store.effective_exclusions(cfg)
    state_obj = cfg.get("_state_dir")
    excl_map = cfg.get("_excluded_seen_map")
    stat_cache = cfg.get("_source_stat_cache")
    selected = (path and client == "dsh" and cfg.get("include_dsh_headless")
                and _DSH_TRANSCRIPT.fullmatch(path.name))

    if path is not None and not private_session_tree(path, allow_headless=selected):
        if store.is_excluded_path(path.absolute(), eff_excl):
            _mark_excluded_file(cfg, path)
            return
        if cwd is not None and _denied_cwd([str(cwd)], eff_excl):
            store.record_stop_cwd(path, cfg, str(cwd))
            _mark_excluded_file(cfg, path)
            return
        if client == "antigravity" and path.name.casefold() == "transcript.jsonl":
            sibling_full = path.with_name("transcript_full.jsonl")
            if (
                not store.is_excluded_path(sibling_full.absolute(), eff_excl)
                and _is_valid_agy_full_transcript(sibling_full)
            ):
                path = sibling_full
        allowed = any(store.path_is_relative_to(path.absolute(), r.absolute()) for _, r in roots())
        if selected:
            allowed = allowed or store.path_is_relative_to(path.absolute(), _dsh_home() / "headless-sessions")
        allowed = allowed or any(store.path_is_relative_to(path.absolute(), Path(x) / sub)
                                 for x in cfg["projects"] for sub in
                                 ("sessions", "transcripts", ".codex/sessions", ".codex/archived_sessions",
                                  ".claude/projects", ".dsh/sessions", ".gemini/antigravity/brain"))
        brain = _agy_brain_session_dir(path, client)
        if not allowed or not path.name.casefold().endswith(_EXTENSIONS):
            issues.append("unregistered_source")
        elif brain is not None and sid and brain.name != sid:
            issues.append("session_mismatch")
        elif cfg.get("_stop_cwd_issue") == "invalid_stop_cwds" and store.stop_mask_key(path) not in cfg["_stop_cwds"]:
            issues.append("invalid_stop_cwds")
        elif _denied_cwd(store.stop_directories(path, cfg), eff_excl):
            _mark_excluded_file(cfg, path)
            return
        else:
            try:
                path_st = store.regular(path)
            except _SAFE_FAILURES:
                issues.append("unreadable_transcript")
                path_st = None
            if path_st is not None:
                if eff_excl and isinstance(state_obj, Path) and store.is_excluded_seen_cached(
                    state_obj, path, path_st, cached_map=excl_map if isinstance(excl_map, dict) else None
                ):
                    cfg["_saw_excluded"] = True
                    return
                if isinstance(stat_cache, dict) and store.is_negative_stat_cached(stat_cache, path, path_st):
                    return
                codex_shards = (
                    _find_codex_sibling_shards_for_stop(path, sid, cfg, issues, decompress)
                    if client == "codex"
                    else None
                )
                shard_paths = [s["path"] for s in codex_shards] if codex_shards else [path]
                try:
                    total_stop_bytes = sum(store.regular(sp).st_size for sp in shard_paths)
                except _SAFE_FAILURES:
                    issues.append("unreadable_transcript")
                    total_stop_bytes = -1
                if total_stop_bytes > store.core.CODEX_META_MAX_LINE_BYTES:
                    for sp in shard_paths:
                        store.mask_stop_ids("", sp, cfg, sid if sp == path else "")
                        if cwd is not None:
                            store.record_stop_cwd(sp, cfg, str(cwd))
                    issues.append("deferred_to_sync")
                elif total_stop_bytes >= 0:
                    start_len = len(issues)
                    try:
                        meta = {"_directories": {str(cwd): None}} if cwd is not None else {}
                        yielded_stop = False
                        doc_iter = (
                            _codex_merged_session(codex_shards, cfg, decompress, meta, issues, sid)
                            if codex_shards
                            else _session(path, cfg, client, decompress, meta, issues, sid)
                        )
                        for doc_pair in doc_iter or ():
                            if not yielded_stop and cwd is not None:
                                for sp in shard_paths:
                                    store.record_stop_cwd(sp, cfg, str(cwd))
                            yielded_stop = True
                            yield doc_pair
                        if meta.get("_denied") or _denied_cwd([meta.get("cwd")], eff_excl):
                            for sp in shard_paths:
                                _mark_excluded_file(cfg, sp, st=path_st if sp == path else None)
                            return
                        if yielded_stop and not meta.get("_denied"):
                            yield from _agy_brain_plan_docs(path, cfg, client, meta, issues)
                        elif not yielded_stop and isinstance(stat_cache, dict):
                            neg_hit = next((x for x in issues[start_len:] if x in _NEGATIVE_STAT_ISSUE_CODES), "")
                            if neg_hit:
                                store.record_negative_stat_cache(stat_cache, path, path_st, neg_hit)
                                cfg["_stat_cache_dirty"] = True
                    except _SAFE_FAILURES as exc:
                        err_code = str(exc)
                        if isinstance(exc, ValueError) and err_code == "oversize_session" and cwd is not None:
                            for sp in shard_paths:
                                store.record_stop_cwd(sp, cfg, str(cwd))
                        issues.append("unreadable_transcript")
                        if isinstance(stat_cache, dict) and err_code != "source_changed":
                            store.record_negative_stat_cache(stat_cache, path, path_st, err_code or "unreadable_transcript")
                            cfg["_stat_cache_dirty"] = True
    if cwd is not None and not _denied_cwd([str(cwd)], eff_excl):
        matched_cwd = _match_project(cwd, cfg["projects"])
        if matched_cwd is not None:
            yield from _project_docs(Path(matched_cwd), cfg, issues, small=True)


def _documents(cfg, issues, decompress, legacy=None, stop=None, *, cache, available):
    if legacy is not None:
        yield from _legacy(legacy, cfg, issues)
        return
    if stop is not None:
        yield from _stop_documents(cfg, issues, decompress, stop)
        return
    # 数量较大的会话依次处理，不将整台设备的原文汇集在内存中。
    eff_excl = store.effective_exclusions(cfg)
    state_obj = cfg.get("_state_dir")
    excl_map = cfg.get("_excluded_seen_map")
    stat_cache = cfg.get("_source_stat_cache")
    local_docs_map = cfg.get("_local_docs_map") or {}
    is_full = bool(cfg.get("_full_scan", False))
    is_online = bool(cfg.get("_cloud_online", False))
    claimed = {}
    sql_seen = {}
    inputs = sorted(cfg["projects"].items()), sorted(eff_excl)
    policy = store.digest("visibility-v14", *inputs)
    if cfg.get("_require_origin"):
        policy = store.digest(policy, "explicit-origin")
    prior = cfg.get("_prior_cache", cache)
    present = set()
    codex_home = roots()[0][1].parent
    threads_meta, epoch_to_sid, path_to_sid = _load_codex_threads_index(codex_home, cfg)
    raw_transcripts = list(_transcripts(cfg, issues))
    grouped_batches = _group_codex_rollout_shards(raw_transcripts, decompress, path_to_sid, epoch_to_sid)

    for batch in grouped_batches:
        if len(batch) == 1 and not batch[0]["epoch_id"]:
            client = batch[0]["client"]
            path = batch[0]["path"]
            meta = batch[0]["meta"]
            before = None
            try:
                key = store.digest(client, os.path.normcase(str(path.absolute())))
                present.add(key)
                before = store.regular(path)
                if eff_excl and isinstance(state_obj, Path) and store.is_excluded_seen_cached(
                    state_obj, path, before, cached_map=excl_map if isinstance(excl_map, dict) else None
                ):
                    cfg["_saw_excluded"] = True
                    if client != "codex":
                        cfg.setdefault("_denied_sources", set()).add(path)
                        continue
                if not is_full and isinstance(stat_cache, dict) and store.is_negative_stat_cached(stat_cache, path, before):
                    continue
                stop_dirs = store.stop_directories(path, cfg)
                if _denied_cwd(stop_dirs, eff_excl):
                    meta["_denied"] = True
                    _mark_excluded_file(cfg, path, st=before)
                    # Codex 还要按会话标识阻止同源数据库副本补投。
                    if client != "codex":
                        denied = cfg.setdefault("_denied_sources", set())
                        denied.add(path)
                        brain = _agy_brain_session_dir(path, client)
                        if brain is not None:
                            denied.update(brain / name for name in store.AGY_BRAIN_PLAN_FILES)
                            denied.update(path.with_name(name) for name in ("transcript.jsonl", "transcript_full.jsonl"))
                        continue
                for directory in stop_dirs:
                    meta.setdefault("_directories", {})[os.path.normpath(directory)] = None
                plan_sigs = _agy_brain_plan_stat_sig(path, cfg, client)
                stat_sig = [before.st_size, before.st_mtime_ns, before.st_ctime_ns]
                prev = cache.get(key, {})
                masking = cfg.get("_stop_masks", {}).get(store.stop_mask_key(path))
                visible = policy
                if masking is not None:
                    visible = store.digest(visible, masking)
                context = store.digest(stop_dirs, plan_sigs) if stop_dirs or plan_sigs else None
                pos_key_policy = store.digest(visible, context or "")
                pos_hit = (
                    store.lookup_positive_stat_cache(stat_cache, path, before, pos_key_policy)
                    if (not is_full and isinstance(stat_cache, dict) and client != "codex")
                    else None
                )
                if (
                    pos_hit is not None
                    and all(local_docs_map.get(k, {}).get("sha256") == v for k, v in pos_hit["documents"].items())
                    and (not is_online or all(available.get(k, {}).get("sha256") == v for k, v in pos_hit["documents"].items()))
                ):
                    claimed.update(pos_hit["documents"])
                    continue
                if prev.get("stat") == stat_sig and isinstance(prev.get("sha256"), str):
                    fingerprint = prev["sha256"]
                elif pos_hit is not None and isinstance(pos_hit.get("sha256"), str):
                    fingerprint = pos_hit["sha256"]
                else:
                    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
                    with os.fdopen(os.open(store.core.win_fs_path(path), flags), "rb") as raw:
                        if not os.path.samestat(before, os.fstat(raw.fileno())):
                            raise ValueError("source_changed")
                        h_src = hashlib.file_digest(raw, "sha256")
                    fingerprint = h_src.hexdigest()
                if (prev.get("sha256") == fingerprint and prev.get("documents")
                        and prev.get("context") == context
                        and prev.get("policy") == visible and (client != "codex" or "sql_seen" in prev)
                        and all(available.get(k, {}).get("sha256") == v for k, v in prev["documents"].items())):
                    if prev.get("stat") != stat_sig:
                        cache[key] = {**prev, "stat": stat_sig}
                    claimed.update(prev["documents"])
                    if client == "codex":
                        _sql_merge(sql_seen, prev["sql_seen"])
                    continue
                start = len(issues)
                documents = {}
                session_docs = list(_session(path, cfg, client, decompress, meta, issues) or ())
                after = store.regular(path)
                if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                    raise ValueError("source_changed")
                if meta.get("_denied") or _denied_cwd([meta.get("cwd")], eff_excl):
                    _mark_excluded_file(cfg, path, st=after)
                    if isinstance(stat_cache, dict):
                        psha = store.source_path_sha256(path)
                        if psha in stat_cache:
                            stat_cache.pop(psha, None)
                            cfg["_stat_cache_dirty"] = True
                elif session_docs:
                    session_docs.extend(_agy_brain_plan_docs(path, cfg, client, meta, issues))
                elif isinstance(stat_cache, dict):
                    neg_hit = next((x for x in issues[start:] if x in _NEGATIVE_STAT_ISSUE_CODES), "")
                    if neg_hit:
                        store.record_negative_stat_cache(stat_cache, path, after, neg_hit)
                        cfg["_stat_cache_dirty"] = True
                for item, text in session_docs:
                    rel = store.make_path(item)
                    checksum = store.fingerprint(text.encode("utf8"))
                    if rel in claimed:
                        if checksum == claimed[rel]:
                            documents[rel] = checksum
                            continue
                        # 当前目录优先。已有同标识不同正文时，保留后读到的归档副本。
                        item = {**item, "revision": True, "sha256": checksum}
                        rel = store.make_path(item)
                    documents[rel] = checksum
                    claimed[rel] = checksum
                    old = prior.get(key, {})
                    if len(issues) == start:
                        _project_moves(cfg, meta, item, text,
                                       old.get("documents", {}) if old.get("sha256") == fingerprint else {})
                    yield item, text
                if client == "codex" and meta.get("sid"):
                    if meta.get("_denied") or _denied_cwd([meta.get("cwd")], eff_excl):
                        sql_seen[store.digest("codex", meta["sid"])] = None
                    else:
                        _sql_merge(sql_seen, meta.get("_sql_seen"))
                if documents and len(issues) == start:
                    cache[key] = {"sha256": fingerprint, "stat": stat_sig, "documents": documents, "policy": visible}
                    if context:
                        cache[key]["context"] = context
                    if client == "codex":
                        cache[key]["sql_seen"] = meta.get("_sql_seen")
                    if isinstance(stat_cache, dict):
                        store.record_positive_stat_cache(stat_cache, path, after, fingerprint, pos_key_policy, documents)
                        cfg["_stat_cache_dirty"] = True
            except _SAFE_FAILURES as exc:
                issues.append("unreadable_transcript")
                if before is not None and isinstance(stat_cache, dict) and str(exc) != "source_changed":
                    store.record_negative_stat_cache(stat_cache, path, before, str(exc) or "unreadable_transcript")
                    cfg["_stat_cache_dirty"] = True
            continue

        # 同一逻辑会话的 Codex 多分片（或带 _<epoch_id> 续接分片）合并归档
        try:
            shard_states: list[dict] = []
            all_stop_dirs: list[str] = []
            maskings: list = []
            meta = {}
            for shard in batch:
                s_path = shard["path"]
                s_key = store.digest("codex", os.path.normcase(str(s_path.absolute())))
                present.add(s_key)
                s_before = store.regular(s_path)
                s_stops = store.stop_directories(s_path, cfg)
                if _denied_cwd(s_stops, eff_excl):
                    meta["_denied"] = True
                    _mark_excluded_file(cfg, s_path, st=s_before)
                for directory in s_stops:
                    if directory not in all_stop_dirs:
                        all_stop_dirs.append(directory)
                    meta.setdefault("_directories", {})[os.path.normpath(directory)] = None
                s_stat = [s_before.st_size, s_before.st_mtime_ns, s_before.st_ctime_ns]
                s_prev = cache.get(s_key, {})
                if s_prev.get("stat") == s_stat and isinstance(s_prev.get("sha256"), str):
                    s_fp = s_prev["sha256"]
                else:
                    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
                    with os.fdopen(os.open(store.core.win_fs_path(s_path), flags), "rb") as raw:
                        if not os.path.samestat(s_before, os.fstat(raw.fileno())):
                            raise ValueError("source_changed")
                        s_fp = hashlib.file_digest(raw, "sha256").hexdigest()
                m_entry = cfg.get("_stop_masks", {}).get(store.stop_mask_key(s_path))
                if m_entry is not None:
                    maskings.append((s_key, m_entry))
                shard_states.append({
                    "shard": shard,
                    "path": s_path,
                    "key": s_key,
                    "before": s_before,
                    "stat": s_stat,
                    "fp": s_fp,
                    "prev": s_prev,
                })

            visible = store.digest(policy, maskings) if maskings else policy
            group_context = store.digest(
                "codex-shards-v1",
                [(ss["key"], ss["fp"]) for ss in shard_states],
                tuple(all_stop_dirs),
            )
            first_prev = shard_states[0]["prev"]
            if (
                not meta.get("_denied")
                and first_prev.get("documents")
                and all(
                    ss["prev"].get("sha256") == ss["fp"]
                    and ss["prev"].get("context") == group_context
                    and ss["prev"].get("policy") == visible
                    and "sql_seen" in ss["prev"]
                    and ss["prev"].get("documents") == first_prev["documents"]
                    for ss in shard_states
                )
                and all(available.get(k, {}).get("sha256") == v for k, v in first_prev["documents"].items())
            ):
                for ss in shard_states:
                    if ss["prev"].get("stat") != ss["stat"]:
                        cache[ss["key"]] = {**ss["prev"], "stat": ss["stat"]}
                    _sql_merge(sql_seen, ss["prev"]["sql_seen"])
                claimed.update(first_prev["documents"])
                continue

            start = len(issues)
            documents = {}
            session_docs = list(_codex_merged_session(batch, cfg, decompress, meta, issues) or ())
            for ss in shard_states:
                after = store.regular(ss["path"])
                if (ss["before"].st_size, ss["before"].st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                    raise ValueError("source_changed")
                if meta.get("_denied") or _denied_cwd([meta.get("cwd")], eff_excl):
                    _mark_excluded_file(cfg, ss["path"], st=after)
            for item, text in session_docs:
                rel = store.make_path(item)
                checksum = store.fingerprint(text.encode("utf8"))
                if rel in claimed:
                    if checksum == claimed[rel]:
                        documents[rel] = checksum
                        continue
                    item = {**item, "revision": True, "sha256": checksum}
                    rel = store.make_path(item)
                documents[rel] = checksum
                claimed[rel] = checksum
                old = prior.get(shard_states[0]["key"], {})
                if len(issues) == start:
                    _project_moves(cfg, meta, item, text, old.get("documents", {}))
                yield item, text

            logical_sid = meta.get("sid", "")
            epoch_ids = meta.get("_epoch_ids") or []
            if logical_sid:
                if meta.get("_denied") or _denied_cwd([meta.get("cwd")], eff_excl):
                    sql_seen[store.digest("codex", logical_sid)] = None
                    for ep in epoch_ids:
                        sql_seen[store.digest("codex", ep)] = None
                else:
                    _sql_merge(sql_seen, meta.get("_sql_seen"))
                    for ep_seen in meta.get("_sql_seen_epochs") or ():
                        _sql_merge(sql_seen, ep_seen)
            if documents and len(issues) == start:
                base_sql_seen = meta.get("_sql_seen")
                for ss in shard_states:
                    ep = ss["shard"]["epoch_id"]
                    shard_sql_seen = (
                        {**base_sql_seen, "id": store.digest("codex", ep)}
                        if (ep and base_sql_seen)
                        else base_sql_seen
                    )
                    cache[ss["key"]] = {
                        "sha256": ss["fp"],
                        "stat": ss["stat"],
                        "documents": documents,
                        "policy": visible,
                        "context": group_context,
                        "sql_seen": shard_sql_seen,
                    }
        except _SAFE_FAILURES:
            issues.append("unreadable_transcript")
    oc_sessions_docs: dict[str, dict[str, str]] = {}
    for item, text, oc_meta in _opencode_sessions(_opencode_data_dir(), cfg, issues, include_meta=True):
        rel = store.make_path(item)
        checksum = store.fingerprint(text.encode("utf8"))
        sid = oc_meta.get("sid", "")
        oc_key = store.digest("opencode-db", sid) if sid else ""
        if oc_key:
            present.add(oc_key)
        if rel in claimed:
            if checksum == claimed[rel]:
                if oc_key and oc_meta.get("_clean"):
                    oc_sessions_docs.setdefault(oc_key, {})[rel] = checksum
                continue
            item = {**item, "revision": True, "sha256": checksum}
            rel = store.make_path(item)
        claimed[rel] = checksum
        if oc_key and oc_meta.get("_clean"):
            oc_sessions_docs.setdefault(oc_key, {})[rel] = checksum
            old_docs = prior.get(oc_key, {}).get("documents", {})
            _project_moves(cfg, oc_meta, item, text, old_docs)
        yield item, text
    for oc_key, docs_map in oc_sessions_docs.items():
        if docs_map:
            cache[oc_key] = {"documents": docs_map, "policy": policy}
    # 仍有独立现役来源的父项目文档不能按旧副本处理。
    if "_moves" in cfg:
        for old in claimed:
            if old in cfg["_moves"] or "reclassified_to" in available.get(old, {}):
                cfg["_moves"][old] = None
    # 已删除本地转录时，仍可用本机先前验证过的发言摘要去重，不读取已排除的来源。
    if not eff_excl:
        old_policies = {
            store.digest(label, *inputs)
            for label in (
                "visibility-v6",
                "visibility-v7",
                "visibility-v8",
                "visibility-v9",
                "visibility-v10",
                "visibility-v11",
                "visibility-v12",
                "visibility-v13",
            )
        }
        previous_docs = cfg.get("_prior_docs", available)
        for key, saved in prior.items():
            old = saved.get("sql_seen")
            if (key not in present and old and old["id"] not in sql_seen
                    and (saved.get("policy") == policy or saved.get("policy") in old_policies)
                    and saved.get("documents")
                    and all(previous_docs.get(k, {}).get("sha256") == v for k, v in saved["documents"].items())):
                # 旧归属不再可靠，只使用可回证的发言计数。新增数据库消息自行判定归属。
                _sql_merge(sql_seen, {**old, "scope": None, "_previous_scope": old["scope"],
                                      "_previous_docs": previous_docs})
                cache[key] = saved
    for item, text in _sql_sessions(
        codex_home,
        cfg,
        issues,
        sql_seen,
        threads_index=(threads_meta, epoch_to_sid, path_to_sid),
    ):
        rel = store.make_path(item)
        legacy = store.make_path({**item, "key": item["key"].replace("sql-", "", 1)})
        if (rel not in available and available.get(legacy, {}).get("sha256") == store.fingerprint(text.encode())):
            continue
        if rel not in claimed:
            yield item, text
    for root in cfg["projects"]:
        yield from _project_docs(Path(root), cfg, issues)


def _source_cache(path, issues):
    """损坏的增量索引不能决定采集范围，重新检查来源。文件归属错误仍须停止。"""
    store.regular(path)
    try:
        cache = store.read_json(path)
        for key, item in cache.items():
            if not store._HEX.fullmatch(key) or not isinstance(item, dict):
                raise ValueError("bad_cache_row")
            docs = item["documents"]
            if not isinstance(docs, dict) or not all(isinstance(v, str) for v in docs.values()):
                raise ValueError("bad_cache_documents")
            stat_val = item.get("stat")
            if stat_val is not None and (
                not isinstance(stat_val, list)
                or len(stat_val) != 3
                or not all(type(n) is int for n in stat_val)
            ):
                raise ValueError("bad_cache_stat")
            sql = item.get("sql_seen")
            if sql is not None:
                scope, counts = sql["scope"], sql["counts"]
                suppressed = sql.get("suppressed", [])
                if (not isinstance(suppressed, list) or not all(store._HEX.fullmatch(k) for k in suppressed)
                        or not store._HEX.fullmatch(sql["id"]) or not isinstance(scope, list)
                        or len(scope) != 2 or not all(isinstance(x, str) for x in scope)
                        or not isinstance(counts, dict) or not all(
                            store._HEX.fullmatch(k) and type(v) is int and v > 0 for k, v in counts.items())):
                    raise ValueError("bad_cache_sql")
        return cache
    except (ValueError, TypeError, KeyError, RecursionError):
        issues.append("invalid_source_cache")
        return {}


_SCHEDULER_STATE_FILE = "scheduler_state.json"


def _parse_utc_iso(raw: object) -> dt.datetime | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        parsed = dt.datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
        return parsed.astimezone(dt.timezone.utc) if parsed.tzinfo else parsed.replace(tzinfo=dt.timezone.utc)
    except (ValueError, OverflowError):
        return None


def _validate_scheduled_params(interval_minutes: int | None, daily: str | None) -> tuple[int, str | None]:
    if daily is not None:
        if interval_minutes is not None or not isinstance(daily, str) or not re.fullmatch(
            r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", daily
        ):
            raise ValueError("invalid_schedule_timing")
        return 300, daily
    if interval_minutes is None:
        return 300, None
    if type(interval_minutes) is not int or not (1 <= interval_minutes <= 1439):
        raise ValueError("invalid_schedule_timing")
    return interval_minutes, None


def _read_schedule_state(path: Path) -> dict:
    sched = store.read_json(path, max_bytes=65536)
    attempt_id = sched.get("attempt_id")
    if (
        sched.get("schema") != 1
        or type(sched.get("running", False)) is not bool
        or ((sched.get("running") or attempt_id is not None) and not _text(attempt_id).strip())
        or type(sched.get("consecutive_failures", 0)) is not int
        or sched.get("consecutive_failures", 0) < 0
        or any(sched.get(k) is not None and _parse_utc_iso(sched[k]) is None
               for k in ("next_allowed_at", "last_success_at"))
    ):
        raise ValueError("corrupt_scheduler_state")
    return sched


def _schedule_issue(result: dict, reason: str) -> None:
    result.setdefault("issues", {})[reason] = 1
    if result["status"] == "ok":
        result["status"] = "partial"


def _save_schedule_result(path: Path, sched: dict, result: dict) -> None:
    try:
        store.save(path, sched)
    except (OSError, ValueError, TypeError, RecursionError):
        _schedule_issue(result, "schedule_state_save_failed")


def _begin_scheduled_sync(
    state: Path,
    cfg: dict,
    *,
    side: str,
    interval_minutes: int | None,
    daily: str | None,
) -> tuple[str | None, dict | None]:
    """定时补扫间隔冷却判定（无 24 小时指数退避锁死；仅在完整成功后的基础间隔窗口内跳过重复触发）。"""
    base_interval, daily_slot = _validate_scheduled_params(interval_minutes, daily)
    now_dt = dt.datetime.now(dt.timezone.utc)
    sched_path = store.safe_path(state / _SCHEDULER_STATE_FILE)
    fs_sched = store.core.win_fs_path(sched_path)
    sched: dict = {
        "schema": 1,
        "last_success_at": None,
        "last_attempt_at": None,
        "attempt_id": None,
        "running": False,
        "consecutive_failures": 0,
        "next_allowed_at": None,
        "last_failure": None,
        "last_daily_slot": None,
    }
    if os.path.lexists(fs_sched):
        try:
            sched.update(_read_schedule_state(sched_path))
        except (OSError, ValueError, TypeError, RecursionError):
            return None, {"status": "skipped", "reason": "schedule_state_corrupt"}

    last_success_dt = _parse_utc_iso(sched.get("last_success_at"))
    if not sched["running"] and int(sched.get("consecutive_failures", 0)) == 0:
        if daily_slot is not None:
            today_local = dt.datetime.now().astimezone().date().isoformat()
            if sched.get("last_daily_slot") == today_local:
                return None, {"status": "skipped", "reason": "schedule_cooldown"}
        elif last_success_dt is not None:
            elapsed = (now_dt - last_success_dt).total_seconds()
            if 0 <= elapsed < base_interval * 60:
                return None, {"status": "skipped", "reason": "schedule_cooldown"}

    cloud_configured = bool(isinstance(cfg.get("dest"), str) and cfg["dest"].strip())
    online = store.check_destination(cfg) if cloud_configured else False
    try:
        store.check_storage_budget(
            state, cfg, side=side, required_bytes=16 * 1024 * 1024, is_rebuild=False, scheduled=True
        )
    except store.StorageBudgetError as exc:
        sched.update(
            running=False,
            consecutive_failures=int(sched.get("consecutive_failures", 0)) + 1,
            last_failure=exc.reason,
            next_allowed_at=None,
            last_attempt_at=now_dt.isoformat(timespec="seconds"),
        )
        early_payload = {
            "status": "partial",
            "local_capture_ok": False,
            "local_index_ok": False,
            "cloud_sync_status": store.compute_cloud_sync_status(cfg, online=online, pending_cnt=0),
            "observations": {},
            "dry_run": False,
            "discovered": 0,
            "written": 0,
            "issues": {exc.reason: 1},
            "archive": {"status": "skipped", "confirmed": False, "written": 0},
            "index": {"status": "deferred", "reason": exc.reason, "current": False},
        }
        _save_schedule_result(sched_path, sched, early_payload)
        pending_issues: list[str] = []
        early_payload["pending"] = store.pending_count(state, pending_issues)
        early_payload["issues"].update(dict.fromkeys(pending_issues, 1))
        early_payload["cloud_visible"] = online
        if cloud_configured and not online:
            early_payload["offline_reason"] = store.diagnose_offline_reason(cfg)
        return None, early_payload

    attempt_id = secrets.token_hex(8)
    sched.update(
        running=True,
        attempt_id=attempt_id,
        next_allowed_at=None,
        last_attempt_at=now_dt.isoformat(timespec="seconds"),
    )
    store.save(sched_path, sched)
    return attempt_id, None


def _finish_scheduled_sync(
    state: Path,
    attempt_id: str,
    result: dict,
    *,
    interval_minutes: int | None,
    daily: str | None,
) -> None:
    base_interval, daily_slot = _validate_scheduled_params(interval_minutes, daily)
    now_dt = dt.datetime.now(dt.timezone.utc)
    try:
        sched_path = store.safe_path(state / _SCHEDULER_STATE_FILE)
        sched = _read_schedule_state(sched_path)
    except (OSError, ValueError, TypeError, RecursionError):
        _schedule_issue(result, "schedule_state_corrupt")
        return
    if not sched.get("running") or sched.get("attempt_id") != attempt_id:
        _schedule_issue(result, "schedule_state_conflict")
        return
    full_ok = (
        result.get("local_capture_ok") is True
        and result.get("local_index_ok") is True
        and result.get("status") == "ok"
    )
    if full_ok:
        next_dt = now_dt + dt.timedelta(minutes=base_interval)
        sched.update(
            running=False,
            last_success_at=now_dt.isoformat(timespec="seconds"),
            consecutive_failures=0,
            last_failure=None,
            next_allowed_at=next_dt.isoformat(timespec="seconds"),
        )
        if daily_slot is not None:
            sched["last_daily_slot"] = dt.datetime.now().astimezone().date().isoformat()
    else:
        sched.update(
            running=False,
            consecutive_failures=int(sched.get("consecutive_failures", 0)) + 1,
            last_failure=str(result.get("status") or "partial"),
            next_allowed_at=None,
        )
    _save_schedule_result(sched_path, sched, result)


def _filter_confirmed_source_cache(cache: dict, confirmed_docs: dict) -> dict:
    filtered: dict = {}
    for key, entry in cache.items():
        if not isinstance(entry, dict):
            continue
        docs_map = entry.get("documents")
        if isinstance(docs_map, dict) and docs_map and all(
            confirmed_docs.get(rel, {}).get("sha256") == sha for rel, sha in docs_map.items()
        ):
            filtered[key] = entry
    return filtered


def _commit_index(state, cfg, issues, *, force, side, scheduled=False, warnings_out=None):
    """以索引事务实际核验的清单代次记录进度。缺件、清单回退及状态保存失败时不发回执。"""
    index_issues = []
    count, generations, document_counts, document_bytes = store.reindex(
        state, cfg, index_issues, force=force, side=side, scheduled=scheduled, warnings_out=warnings_out,
    )
    if index_issues:
        issues.extend(index_issues)
        return {"status": "partial", "reason": "index_incomplete", "current": False, "indexed": count}, None
    store.mark_index_current(
        state, generations=generations, document_counts=document_counts, document_bytes=document_bytes,
    )
    remote = {key: value for key, value in generations.items() if key != store.owner(cfg)}
    return {"status": "ok", "current": True, "indexed": count}, remote


def _save_last_sync(state: Path, result: dict) -> None:
    with store.contextlib.suppress(OSError, ValueError):
        store.save(state / 'last.json', {**result, 'at': store.now()})


def _space_failure(exc: Exception) -> str | None:
    if isinstance(exc, store.StorageBudgetError):
        return exc.reason
    if isinstance(exc, OSError) and (exc.errno == store.errno.ENOSPC or getattr(exc, "winerror", None) in (39, 112)):
        return "insufficient_disk_space"
    return None


def _sync(state, cfg, decompress, *, dry=False, legacy=None, stop=None, full=False, side=None, scheduled=False):
    issues: list[str] = []
    candidates = 0
    written = 0
    local_written = 0
    pending = 0
    eff_side = side or cfg.get("side")
    eff_excl = store.effective_exclusions(cfg)
    cloud_configured = bool(isinstance(cfg.get("dest"), str) and cfg["dest"].strip())
    if not dry:
        store.ensure_state_layout(state)
        if stop is None:
            store.recover_index_state(state, cfg, issues, side=eff_side, scheduled=scheduled, strict_staging=False)
    online = store.check_destination(cfg) if cloud_configured else False
    masks = store.safe_path(state / "redactions/stop-masks.json")
    stop_cwds = store.safe_path(state / "redactions/stop-cwds.json")
    excluded_evicted = False
    try:
        bound_dirs, excluded_evicted = store.load_stop_cwds_state(stop_cwds)
        cwd_issue = (
            "stop_cwds_full"
            if bool(eff_excl)
            and (
                excluded_evicted
                or (
                    len(bound_dirs) >= store.STOP_CWD_LIMIT
                    and all(_denied_cwd([v], eff_excl) for v in bound_dirs.values())
                )
            )
            else None
        )
    except (OSError, ValueError, RecursionError):
        bound_dirs = {}
        excluded_evicted = False
        cwd_issue = "invalid_stop_cwds"
    if cwd_issue and stop is None and legacy is None:
        issues.append(cwd_issue)
    blocked_dsh_home = None if cfg.get("include_dsh_headless") else _dsh_home()
    storage_warnings: list[str] = []
    excluded_seen_map = store.load_excluded_seen(state) if os.path.lexists(store.core.win_fs_path(state)) else {}
    stat_cache = store.load_source_stat_cache(state) if os.path.lexists(store.core.win_fs_path(state)) else {}
    local_docs_map = store.load_local_docs(state) if os.path.lexists(store.core.win_fs_path(state)) else {}
    cfg = {
        **cfg,
        "_state_dir": state,
        "_stop_masks": store.load_stop_masks(masks),
        "_mask_path": masks if stop is not None and not dry else None,
        "_stop_cwds": bound_dirs,
        "_stop_cwds_excluded_evicted": excluded_evicted,
        "_stop_cwd_issue": cwd_issue,
        "_pending_stop_keys": set(),
        "_require_origin": bool(cwd_issue and eff_excl),
        "_cwd_map_path": stop_cwds if stop is not None and not dry else None,
        "_ext_snap_state": state if (not dry and stop is None) else None,
        "_ext_dry": bool(dry),
        "_sync_side": eff_side,
        "_unbound_pending_bytes": None,
        "_scheduled": bool(scheduled),
        "_storage_warnings": storage_warnings,
        "_excluded_seen_map": excluded_seen_map,
        "_source_stat_cache": stat_cache,
        "_stat_cache_dirty": False,
        "_local_docs_map": local_docs_map,
        "_full_scan": bool(full),
        "_cloud_online": bool(online),
        "_saw_excluded": False,
    }
    if not dry:
        purged = store.purge_excluded_pending(state, exclude=eff_excl, blocked_dsh_home=blocked_dsh_home, cfg=cfg)
        if purged > 0:
            cfg["_saw_excluded"] = True
    if stop is not None and not dry and len(bound_dirs) >= store.STOP_CWD_LIMIT:
        pending_stop_keys: set[str] = set()
        with store.contextlib.suppress(OSError, ValueError, TypeError, KeyError, RecursionError):
            for pfile in store._pending_files(state):
                pkt = store.read_json(pfile, max_bytes=store.MAX_PENDING_PACKET)
                for orig in pkt.get("origins") or ():
                    if isinstance(orig, str) and orig:
                        pending_stop_keys.add(store.stop_mask_key(orig))
        cfg["_pending_stop_keys"] = pending_stop_keys

    seen = {}
    cache_path = store.safe_path(state / 'sources.json')
    cache = {}
    available = {}
    storage_aborted = False
    upsert_attempted = False
    upsert_failed_reason = ""
    if online and stop is None and legacy is None:
        if len(cfg["projects"]) > 1:
            cfg["_moves"] = {}
        if store.core.win_fs_path(cache_path).exists():
            previous = _source_cache(cache_path, issues)
            ledger_docs = dict(store.load_ledger(cfg, store.owner(cfg))['docs'])
            # 离线期间出现 A→B→A 时，云端旧 A 不能替代暂存 B 后的当前快照。
            try:
                for rel in store.pending_paths(state):
                    ledger_docs[rel] = {}
            except (OSError, ValueError):
                # 无法核对待交付记录时停止本轮，避免按旧摘要跳过变更或将全部历史重新入队。
                issues.append("pending_unreadable")
                storage_aborted = True
            if full:
                # 回填仍须重读所有现存原件，旧摘要仅用于证明归属变更和缺源 SQL 去重。
                cfg.update(_prior_cache=previous, _prior_docs=ledger_docs)
            else:
                cache, available = previous, ledger_docs
    try:
        for item, text in (() if storage_aborted else _documents(
            cfg, issues, decompress, legacy, stop, cache=cache, available=available,
        )):
            rel = store.make_path(item)
            checksum = store.fingerprint(text.encode("utf-8"))
            if rel in seen:
                if seen[rel] != checksum:
                    issues.append("duplicate_source_conflict")
                continue
            item_origins = item.get("_sources") or ()
            if eff_excl and any(store.is_excluded_path(orig, eff_excl) for orig in item_origins):
                for orig in item.get("_source_files") or item_origins[:1]:
                    _mark_excluded_file(cfg, Path(orig))
                continue
            try:
                if cloud_configured and available.get(rel, {}).get('sha256') != checksum:
                    store.queue(
                        state,
                        item,
                        text,
                        dry,
                        exclude=eff_excl,
                        blocked_dsh_home=blocked_dsh_home,
                        cfg=cfg,
                        side=eff_side,
                        scheduled=scheduled,
                        warnings_out=storage_warnings,
                    )
                if not dry:
                    upsert_attempted = True
                    wm_res = store.record_capture_and_upsert(state, cfg, rel, item, text)
                    if wm_res.get("changed"):
                        local_written += 1
                    if not wm_res.get("local_index_ok", True):
                        upsert_failed_reason = str(wm_res.get("index_error") or "index_busy")
                        if upsert_failed_reason not in issues:
                            issues.append(upsert_failed_reason)
            except _SAFE_FAILURES as exc:
                if reason := _space_failure(exc):
                    if reason not in issues:
                        issues.append(reason)
                    storage_aborted = True
                    break
                if str(exc) == "excluded_source":
                    for orig in item.get("_source_files") or item_origins[:1]:
                        _mark_excluded_file(cfg, Path(orig))
                    continue
                issues.append("unreadable_document")
                continue
            # 只有通过当前来源核对的记录才可用于补建清单或确认旧 SQL 暂存。
            seen[rel] = checksum
            candidates += 1
    except store.StorageBudgetError as exc:
        if exc.reason not in issues:
            issues.append(exc.reason)
        storage_aborted = True

    if not dry and cfg.get("_stat_cache_dirty") and not storage_aborted:
        with store.contextlib.suppress(OSError, ValueError):
            store.save_source_stat_cache(state, stat_cache)
    if not dry:
        purged_after = store.purge_excluded_pending(state, exclude=eff_excl, blocked_dsh_home=blocked_dsh_home, cfg=cfg)
        if purged_after > 0:
            cfg["_saw_excluded"] = True
        if not storage_aborted and not upsert_attempted:
            drain_res = store.drain_dirty_index_docs(state, cfg)
            if not drain_res.get("local_index_ok", True):
                upsert_failed_reason = str(drain_res.get("index_error") or "index_busy")
                if upsert_failed_reason not in issues:
                    issues.append(upsert_failed_reason)

    notes = {"masked_message", "invalid_source_cache", "binary_with_transcript", "no_visible_turns", "dsh_headless_not_selected",
             "sql_unmapped_omitted", "sql_project_unconfirmed"}
    observations = collections.Counter(x for x in issues if x in notes)
    for w in storage_warnings:
        observations[w] += 1
    issues = [x for x in issues if x not in notes]

    archive_status: dict = {
        "status": "skipped" if dry else ("ok" if not cloud_configured else ("offline" if not online else "pending")),
        "confirmed": (not dry and not cloud_configured),
        "written": local_written if not cloud_configured else 0,
    }
    index_status: dict = {
        "status": "skipped" if dry else "ok",
        "current": not dry,
    }
    cache_status: dict = {"status": "skipped"}
    readback_status: dict = {"status": "skipped"}
    cloud_issues: list[str] = []

    if not dry:
        if storage_aborted:
            archive_status["status"] = "deferred"
            index_status = {"status": "deferred", "current": False}
        elif online:
            manifest_ok = False
            archive_clean = False
            pre_flush_idx = len(issues)
            try:
                written = store.flush(state, cfg, issues, selected=set(seen) if stop or legacy is not None else None,
                                      blocked_dsh_home=blocked_dsh_home,
                                      verified_sql=seen if eff_excl else None,
                                      verified_sources=seen, rebuild=full and not issues, observations=observations)
                flush_issues = issues[pre_flush_idx:]
                cloud_issues.extend(flush_issues)
                manifest_ok = not any(issue.startswith("owner_manifest_") or issue == "index_recovery_required" for issue in flush_issues)
                archive_clean = manifest_ok and not flush_issues
                archive_status = {
                    "status": "ok" if archive_clean else "partial",
                    "confirmed": archive_clean,
                    "written": written,
                }
            except _SAFE_FAILURES:
                issues.append("sync_incomplete")
                cloud_issues.append("sync_incomplete")
                online = store.check_destination(cfg)
                archive_status = {"status": "offline" if not online else "partial", "confirmed": False, "written": written}

            if manifest_ok and stop is None and legacy is None:
                try:
                    confirmed_docs = store.load_ledger(cfg, store.owner(cfg))["docs"]
                    confirmed_cache = _filter_confirmed_source_cache(cache, confirmed_docs)
                    store.save(cache_path, confirmed_cache, storage=cfg)
                    cache_status = {"status": "ok"}
                except _SAFE_FAILURES as exc:
                    issues.append("source_cache_save_failed")
                    cache_status = {"status": "deferred"}
                    if reason := _space_failure(exc):
                        cache_status["reason"] = reason
                        if reason not in issues:
                            issues.append(reason)

            if manifest_ok and stop is None:
                ack_to_publish = None
                try:
                    index_status, ack_to_publish = _commit_index(
                        state, cfg, issues, force=full, side=eff_side, scheduled=scheduled, warnings_out=storage_warnings,
                    )
                except _SAFE_FAILURES as exc:
                    idx_reason = store.classify_index_failure(exc)
                    if idx_reason not in issues:
                        issues.append(idx_reason)
                    online = store.check_destination(cfg)
                    index_status = {"status": "deferred", "reason": idx_reason, "current": False}

                if ack_to_publish is not None:
                    before_publish = len(issues)
                    try:
                        store.publish_readback(state, cfg, ack_to_publish, issues)
                    except _SAFE_FAILURES:
                        if "readback_publish_failed" not in issues:
                            issues.append("readback_publish_failed")
                        cloud_issues.append("readback_publish_failed")
                        online = store.check_destination(cfg)
                    readback_status = {"status": "ok" if len(issues) == before_publish else "deferred"}
                else:
                    readback_status = {"status": "deferred"}
            elif stop is None:
                index_status = {"status": "deferred", "reason": "archive_incomplete", "current": False}
            for w in storage_warnings:
                if w not in observations:
                    observations[w] += 1
        pending = store.pending_count(state, issues)

    if dry:
        wm_now = store.load_watermarks(state) if os.path.lexists(store.core.win_fs_path(state)) else {
            "capture_gen": 0, "index_gen": 0, "dirty_doc_ids": [],
        }
        local_index_ok = store.is_local_index_ok(wm_now)
    else:
        local_index_ok, idx_health_issue, wm_now = store._inspect_local_index_health_readonly(state)
        if not local_index_ok:
            reason_lbl = upsert_failed_reason or idx_health_issue or "index_watermark_behind"
            index_status = {"status": "deferred", "reason": reason_lbl, "current": False}
            if reason_lbl not in issues:
                issues.append(reason_lbl)
        elif stop is not None or not cloud_configured:
            index_status = {"status": "ok", "current": True}
        elif not online and index_status.get("status") not in ("deferred", "partial"):
            index_status = {"status": "ok", "current": True}

    local_capture_ok = not storage_aborted and not any(
        x in issues
        for x in ("pending_unreadable", "insufficient_disk_space", "host_disk_low", "host_disk_unknown", "unreadable_document")
    )
    cloud_sync_status = store.compute_cloud_sync_status(
        cfg,
        online=online,
        pending_cnt=pending,
        cloud_issues=cloud_issues,
    )
    eff_written = written if (cloud_configured and online) else local_written
    if not local_capture_ok or not local_index_ok or issues:
        top_status = "partial"
    elif cloud_configured and not online and not dry:
        top_status = "offline"
    else:
        top_status = "ok"

    result = {
        "status": top_status,
        "local_capture_ok": local_capture_ok,
        "local_index_ok": local_index_ok,
        "cloud_sync_status": cloud_sync_status,
        "watermarks": {
            "capture_gen": wm_now["capture_gen"],
            "index_gen": wm_now["index_gen"],
            "dirty_doc_ids": list(wm_now["dirty_doc_ids"]),
        },
        "is_excluded": bool(cfg.get("_saw_excluded") and candidates == 0),
        "observations": dict(observations),
        "dry_run": dry,
        "discovered": candidates,
        "written": eff_written,
        "local_written": local_written,
        "pending": pending,
        "cloud_visible": online,
        "issues": dict(collections.Counter(issues)),
        "archive": archive_status,
        "source_cache": cache_status,
        "index": index_status,
        "readback": readback_status,
    }
    if cloud_configured and not online:
        result["offline_reason"] = store.diagnose_offline_reason(cfg)
    if not dry and stop is None and not scheduled:
        _save_last_sync(state, result)
    return result


def _config(state):
    path = store.safe_path(state / 'config.json')
    if not store.core.win_fs_path(path).exists():
        return None
    cfg = store.read_json(path)
    raw_exclude = cfg.get("exclude", [])
    raw_globs = cfg.get("exclude_globs", [])
    raw_dest = cfg.get("dest", "")
    raw_lib = cfg.get("library", "")
    if (cfg.get("schema") != 1 or type(cfg.get("enabled")) is not bool or
            not isinstance(cfg.get("projects"), dict) or
            not isinstance(raw_exclude, list) or not isinstance(raw_globs, list) or
            type(cfg.get("include_dsh_headless", False)) is not bool or
            not isinstance(cfg.get("device"), str) or not isinstance(cfg.get("side"), str) or
            ("library_sha256" in cfg and not (isinstance(cfg["library_sha256"], str) and re.fullmatch(r"[0-9a-f]{64}", cfg["library_sha256"]))) or
            ("wsl_host_mount" in cfg and not (isinstance(cfg["wsl_host_mount"], str) and cfg["wsl_host_mount"].strip() and "\x00" not in cfg["wsl_host_mount"] and ".." not in Path(cfg["wsl_host_mount"]).parts)) or
            not isinstance(raw_dest, str) or "\x00" in raw_dest or
            (bool(raw_dest.strip()) and not Path(raw_dest).is_absolute()) or
            not isinstance(raw_lib, str) or
            (bool(raw_dest.strip()) and not store._HEX.fullmatch(raw_lib)) or
            (bool(raw_lib) and not store._HEX.fullmatch(raw_lib)) or
            any(not isinstance(x, str) or not x.strip() or "\x00" in x for x in (*raw_exclude, *raw_globs)) or
            any(not isinstance(k, str) or not k.strip() or "\x00" in k or not isinstance(v, str) or not v.strip()
                for k, v in cfg["projects"].items())):
        raise ValueError("invalid_config")
    store.owner(cfg)
    for alias in cfg["projects"].values():
        store.label(alias)
    dest_clean = raw_dest.strip()
    if ((dest_clean and _overlap(state, Path(dest_clean))) or
            _overlap(state, _opencode_data_dir()) or
            _overlap(state, _dsh_home() / "headless-sessions") or
            any(_overlap(state, x) for _, x in roots()) or
            any(not Path(p).is_absolute() or _overlap(Path(p), state) or (dest_clean and _overlap(Path(p), Path(dest_clean)))
                for p in cfg['projects'])):
        raise ValueError("unsafe_configuration")
    cfg['dest'] = dest_clean
    cfg['library'] = raw_lib
    cfg['exclude'] = sorted({store.normalize_exclude_rule(x) for x in raw_exclude})
    if raw_globs:
        cfg['exclude_globs'] = sorted({store.normalize_exclude_rule(x) for x in raw_globs})
    return cfg


def _overlap(a, b):
    a, b = store.policy_path(a), store.policy_path(b)
    return store.path_is_relative_to(a, b) or store.path_is_relative_to(b, a)


def _enable(state, args, prev, side):
    raw_arg_dest = _text(getattr(args, "dest", "")).strip()
    prev_dest = _text((prev or {}).get("dest", "")).strip()
    eff_dest_raw = raw_arg_dest or prev_dest
    dest = store.safe_path(store.policy_path(eff_dest_raw)) if eff_dest_raw else None
    headless = _dsh_home() / "headless-sessions"
    opencode_data = _opencode_data_dir()
    include = getattr(args, "include_dsh_headless", None)
    if include is None:
        include = (prev or {}).get("include_dsh_headless", False)
    if type(include) is not bool:
        raise ValueError("invalid_headless_selection")
    expected = (prev or {}).get("library_sha256")
    requested = getattr(args, "expect_library_sha256", None)
    if requested is not None:
        if dest is None:
            raise ValueError("missing_destination")
        if not re.fullmatch(r"[0-9A-Fa-f]{64}", _text(requested)):
            raise ValueError("invalid_library_digest")
        if expected and requested.lower() != expected:
            raise ValueError("wrong_library")
        expected = requested.lower()
    if (_overlap(state, headless) or _overlap(state, opencode_data) or any(_overlap(state, x) for _, x in roots())):
        raise ValueError("unsafe_configuration")
    if dest is not None and (
            _overlap(dest, state) or dest == Path.home() or dest == Path(dest.anchor)
            or {p.casefold() for p in dest.parts}.intersection({".codex", ".claude", ".gemini", ".dsh", ".opencode", ".git"})
            or _overlap(dest, headless) or _overlap(dest, opencode_data) or any(_overlap(dest, x) for _, x in roots())):
        raise ValueError("unsafe_destination")
    dev_label = store.label(args.device)
    if len(dev_label) > 28:
        raise ValueError('long_device_label')
    if prev and ((prev.get('alias') or prev['device'].rpartition('-')[0]) != dev_label or prev['side'] != side):
        raise ValueError("different_device")
    projects = prev['projects'].copy() if prev else {}
    for item in args.project:
        name, sep, folder = item.partition('=')
        if not sep or not folder or len(name) > 28:
            raise ValueError("bad_project")
        root = store.safe_path(store.policy_path(folder))
        if (not store.core.win_fs_path(root).is_dir() or root == Path.home() or root == Path(root.anchor)
                or _overlap(root, state) or (dest is not None and _overlap(root, dest)) or _overlap(root, headless)
                or _overlap(root, opencode_data)
                or any(_overlap(root, p) for _, p in roots())):
            raise ValueError("unsafe_project")
        projects[str(root)] = store.label(name)
    if dest is not None and any(_overlap(dest, Path(p)) for p in projects):
        raise ValueError("overlapping_destination")
    if dest is not None:
        library = store.enroll(dest, prev.get('library') if (prev and prev.get('library')) else None, args.dry_run,
                               expected_sha256=expected)
    else:
        library = (prev.get('library') if (prev and prev.get('library')) else None) or secrets.token_hex(12)
    merged_exclude = sorted(
        {store.normalize_exclude_rule(x) for x in (prev or {}).get('exclude', [])}
        | {store.normalize_exclude_rule(x) for x in getattr(args, 'exclude', ())}
    )
    cfg = {'schema': 1, 'enabled': True, 'device': prev['device'] if prev else dev_label + '-' + secrets.token_hex(8),
         'alias': dev_label, 'side': side, 'dest': str(dest) if dest is not None else "", 'projects': projects,
         'library': library, 'include_dsh_headless': include, 'exclude': merged_exclude}
    if prev and prev.get("exclude_globs"):
        cfg["exclude_globs"] = sorted({store.normalize_exclude_rule(x) for x in prev["exclude_globs"]})
    if prev and isinstance(prev.get("wsl_host_mount"), str) and prev["wsl_host_mount"].strip():
        cfg["wsl_host_mount"] = prev["wsl_host_mount"].strip()
    if expected and dest is not None:
        cfg["library_sha256"] = expected
        if not store.check_destination(cfg):
            raise ValueError("wrong_library")
    if not args.dry_run:
        store.ensure_state_layout(state)
        store.save(state / 'config.json', cfg)
    return cfg


def _checked_state(state_dir: str | Path | None = None) -> Path:
    if state_dir is not None:
        s_dir = str(state_dir).strip()
        if not s_dir:
            raise ValueError("invalid_state_dir")
        state_dir = Path(s_dir) if isinstance(state_dir, Path) else s_dir
    return store.safe_path(store.state_path(state_dir))


def run(args, side, decompress, *, state_dir: str | Path | None = None):
    if args.action == "schedule":
        raise ValueError("invalid_state_dir")
    if args.action == "since":
        store.validate_since_args(args)
    scheduled = bool(getattr(args, "scheduled", False))
    dry = bool(getattr(args, 'dry_run', False))
    sched_interval = getattr(args, "interval_minutes", None)
    sched_daily = getattr(args, "daily", None)
    if args.action == "sync":
        if scheduled:
            if dry:
                raise ValueError("scheduled_cannot_dry_run")
            _validate_scheduled_params(sched_interval, sched_daily)
        elif sched_interval is not None or sched_daily is not None:
            raise ValueError("timing_options_require_scheduled")

    def _norm_state_items(src) -> list[str | Path]:
        items = list(src) if isinstance(src, (list, tuple)) else [src]
        normed: list[str | Path] = []
        for item in items:
            s_item = str(item).strip()
            if not s_item:
                raise ValueError("invalid_state_dir")
            normed.append(Path(s_item) if isinstance(item, Path) else s_item)
        return normed

    arg_ov: list[str | Path] = []
    for attr_name in ("state_dir", "_sub_state_dir"):
        av = getattr(args, attr_name, None)
        if av is not None:
            arg_ov.extend(_norm_state_items(av))
    kw_ov = _norm_state_items(state_dir) if state_dir is not None else []
    eff_override: str | Path | None = kw_ov[-1] if kw_ov else (arg_ov[-1] if arg_ov else None)
    state = _checked_state(eff_override)
    if args.action != "init" and not store.core.win_fs_path(store.safe_path(state / "config.json")).is_file():
        return {"status": "skipped", "reason": "not_enabled"}
    readonly_action = args.action in ("since", "status", "search")

    def execute():
        cfg = _config(state)
        if args.action == 'init':
            cfg = _enable(state, args, cfg, side)
        if args.action == 'disable' and cfg:
            store.save(state / 'config.json', {**cfg, 'enabled': False})
            return {"status": "disabled"}
        if args.action == 'status' and cfg:
            return store.status(state, cfg)
        if not cfg or not cfg["enabled"]:
            return {"status": "skipped", "reason": "not_enabled"}
        if args.action == 'since':
            return store.since(state, cfg, args)
        if args.action == 'search':
            cloud_configured = bool(isinstance(cfg.get("dest"), str) and cfg["dest"].strip())
            online = store.check_destination(cfg) if cloud_configured else False
            index_path = store.resolve_readonly_index_path(state)
            fs_index = store.core.win_fs_path(index_path)
            has_any_index = os.path.lexists(fs_index) or any(
                os.path.lexists(fs_index.with_name(fs_index.name + ext)) for ext in ("-wal", "-shm", "-journal")
            )
            local_index_ok, _, wm = store._inspect_local_index_health_readonly(state)
            cloud_st = store.compute_cloud_sync_status(cfg, online=online, pending_cnt=store.pending_count(state, []))
            if not has_any_index:
                return {
                    'status': 'partial' if (online or not cloud_configured) else 'offline',
                    'local_capture_ok': True,
                    'local_index_ok': False,
                    'cloud_sync_status': cloud_st,
                    'reason': 'index_missing',
                    'count': 0,
                    'items': [],
                    'issues': ['index_missing'] if (online or not cloud_configured) else [],
                    'source': 'local_index',
                }
            try:
                data = store.search(state, args)
            except sqlite3.Error as exc:
                code = store._classify_sqlite_error(exc) if isinstance(exc, sqlite3.OperationalError) else 'index_unreadable'
                return {
                    'status': code,
                    'local_capture_ok': True,
                    'local_index_ok': False,
                    'cloud_sync_status': cloud_st,
                    'reason': code,
                    'count': 0,
                    'items': [],
                    'issues': [],
                    'source': 'local_index',
                }
            return {
                'status': 'ok' if (online or not cloud_configured) else 'offline',
                'local_capture_ok': True,
                'local_index_ok': local_index_ok,
                'cloud_sync_status': cloud_st,
                'watermarks': wm,
                'count': len(data),
                'items': data,
                'issues': [],
                'source': 'local_index',
            }
        if args.action == 'reindex':
            issues: list[str] = []
            cloud_configured = bool(isinstance(cfg.get("dest"), str) and cfg["dest"].strip())
            online = store.check_destination(cfg) if cloud_configured else False
            if cloud_configured and not online:
                drain_res = store.drain_dirty_index_docs(state, cfg)
                return {
                    'status': 'offline',
                    'local_capture_ok': True,
                    'local_index_ok': drain_res['local_index_ok'],
                    'cloud_sync_status': 'pending',
                    'watermarks': {
                        'capture_gen': drain_res['capture_gen'],
                        'index_gen': drain_res['index_gen'],
                        'dirty_doc_ids': drain_res['dirty_doc_ids'],
                    },
                    'indexed': 0,
                    'issues': issues,
                    'offline_reason': store.diagnose_offline_reason(cfg),
                }
            index_status, _ = _commit_index(state, cfg, issues, force=True, side=side)
            local_index_ok, _, wm = store._inspect_local_index_health_readonly(state)
            return {
                'status': 'partial' if issues else 'ok',
                'local_capture_ok': True,
                'local_index_ok': local_index_ok,
                'cloud_sync_status': store.compute_cloud_sync_status(
                    cfg, online=online, pending_cnt=store.pending_count(state, []),
                ),
                'watermarks': wm,
                'indexed': index_status["indexed"],
                'index': index_status,
                'issues': issues,
            }
        if scheduled and args.action == 'sync':
            attempt_id, early_res = _begin_scheduled_sync(
                state, cfg, side=side, interval_minutes=sched_interval, daily=sched_daily
            )
            if early_res is not None:
                return early_res
            assert attempt_id is not None
            try:
                res = _sync(state, cfg, decompress, dry=False, legacy=None, full=False, side=side, scheduled=True)
            except BaseException as exc:
                failure = {"status": store.classify_index_failure(exc) or "error"}
                _finish_scheduled_sync(state, attempt_id, failure, interval_minutes=sched_interval, daily=sched_daily)
                if failure.get("issues"):
                    _save_last_sync(state, failure)
                raise
            _finish_scheduled_sync(state, attempt_id, res, interval_minutes=sched_interval, daily=sched_daily)
            _save_last_sync(state, res)
            return res
        legacy = Path(args.source) if args.action == 'import-legacy' else None
        return _sync(
            state,
            cfg,
            decompress,
            dry=dry,
            legacy=legacy,
            full=args.action in ("init", "backfill"),
            side=side,
            scheduled=False,
        )

    if dry or readonly_action or (not store.core.win_fs_path(state).exists() and args.action != 'init'):
        return execute()
    with store.core.advisory_file_lock(state / 'history.lock', dir_mode=0o700):
        return execute()


def on_stop(path, cwd, client, sid, decompress, *, state_dir: str | Path | None = None):
    state = _checked_state(state_dir)
    if not store.core.win_fs_path(state).is_dir():
        return None
    if client not in _CLIENTS:
        client = 'generic'
    try:
        with store.core.advisory_file_lock(state / 'history.lock', dir_mode=0o700, timeout_sec=0.05):
            # 等锁期间可能已经停用采集或新增排除目录。
            cfg = _config(state)
            if cfg is None:
                return None
            if not cfg['enabled']:
                return {'status': 'skipped', 'total_exported': 0}
            data = _sync(state, cfg, decompress, stop=(path, cwd, client, sid))
            return {**data, "total_exported": data["written"]}
    except TimeoutError:
        return {"status": "skipped", "reason": "lock_busy", "total_exported": 0}
