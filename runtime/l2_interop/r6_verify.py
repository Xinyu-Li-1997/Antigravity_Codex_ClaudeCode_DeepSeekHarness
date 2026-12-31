#!/usr/bin/env python3
# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""无先验审查提示词与引用行号核验脚本（Python 3.14 标准库）。"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
import tempfile
import urllib.parse
from pathlib import Path, PureWindowsPath
from typing import Any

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

# 统一通过 CommonMark 行内链接扫描器剥离非 file: 外链并提取本地行号引用，再按真实外部协议剥离裸外部 URI。
_EXT_SCHEME_PAT = r"(?!(?i:file):|[A-Za-z]:(?:\\|/(?!/)))[A-Za-z][A-Za-z0-9+.-]*:"
_EXT_SCHEME_RE = re.compile(rf"^{_EXT_SCHEME_PAT}")
_BARE_EXT_SCHEME_PAT = (
    r"(?:(?!(?i:file)://)[A-Za-z][A-Za-z0-9+.-]*://|(?i:mailto|data|urn|tel|about|blob|javascript|conversation):)"
)
_BLANK_LINE_RE = re.compile(r"\r?\n[ \t]*\r?\n")
_DEST_LINE_CITE_RE = re.compile(r"^(?P<path>[^#]+)#L(?P<s>\d+)(?:-L?(?P<e>\d+))?(?P<inc>.+)?$", re.S)
_CM_ASCII_PUNCT: frozenset[str] = frozenset("!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~")
_HTML_ENTITY_PAT = r"&(?:#[0-9]+|#[xX][0-9A-Fa-f]+|[A-Za-z][A-Za-z0-9]{1,31});"
_HTML_ENTITY_RE = re.compile(_HTML_ENTITY_PAT)
_BARE_EXT_URI_RE = re.compile(
    rf"""(?<![A-Za-z0-9+._/#-]){_BARE_EXT_SCHEME_PAT}(?:(?!{_HTML_ENTITY_PAT})[^\s<>"\x60“”‘’、，。；：！？【】（）《》「」『』|])+"""
)
_BARE_MD_EMPH_RE = re.compile(
    r"(?<![A-Za-z0-9/\\*])(\*{1,3})(?!\s|\*)([^\r\n*]+?)(?<!\s|\*)\1(?![A-Za-z0-9#/\\*])"
)
_HARD_CITE_DELIMS: frozenset[str] = frozenset("、，。；：！？【】（）《》「」『』‘’“”,;|<>\"'`\u2014\u2013\u2015\u2212\u2026\u301c\uff5e!?")
_LINE_ANCHOR_ITER_RE = re.compile(r"#L\d+")
_HAS_LINE_ANCHOR_RE = re.compile(r"#L\d")
_MANAGED_EXTENSIONLESS_PAT = r"(?:VERSION|LICENSE|NOTICE|Makefile|Dockerfile)"
_BASE_PATH_CHAR_PAT = r"""[^\s#*()\[\]{}"'<>`,;:、，。；：！？|【】（）《》「」『』‘’“”]"""
_BAL_PATH_GROUP_PAT = rf"""(?:\({_BASE_PATH_CHAR_PAT}*\)|\[{_BASE_PATH_CHAR_PAT}*\]|\{{{_BASE_PATH_CHAR_PAT}*\}})"""
_PATH_UNIT_PAT = (
    rf"""(?:{_BASE_PATH_CHAR_PAT}|\((?:{_BASE_PATH_CHAR_PAT}|{_BAL_PATH_GROUP_PAT})*\)"""
    rf"""|\[(?:{_BASE_PATH_CHAR_PAT}|{_BAL_PATH_GROUP_PAT})*\]|\{{(?:{_BASE_PATH_CHAR_PAT}|{_BAL_PATH_GROUP_PAT})*\}})"""
)
_FILE_URI_BASE_PAT = r"""[^\s#*()\[\]{}"'<>`,;|【】（）《》「」『』‘’“”]"""
_FILE_URI_BAL_PAT = rf"""(?:\({_FILE_URI_BASE_PAT}*\)|\[{_FILE_URI_BASE_PAT}*\]|\{{{_FILE_URI_BASE_PAT}*\}})"""
_FILE_URI_UNIT_PAT = (
    rf"""(?:{_FILE_URI_BASE_PAT}|\((?:{_FILE_URI_BASE_PAT}|{_FILE_URI_BAL_PAT})*\)"""
    rf"""|\[(?:{_FILE_URI_BASE_PAT}|{_FILE_URI_BAL_PAT})*\]|\{{(?:{_FILE_URI_BASE_PAT}|{_FILE_URI_BAL_PAT})*\}})"""
)
_BARE_CITATION_TOKEN_RE = re.compile(
    rf"""(?<![^\s(\[{{"'‘’“”,;:、，。；：！？<>|`【】（）《》「」『』\u2014\u2013\u2015\u2212\u2026\u301c\uff5e!?])(?<![A-Za-z0-9+.-]:)(?:详见(?=[A-Za-z0-9_.]))?(?P<uni_path>(?:(?i:file://(?:localhost)?)/{_FILE_URI_UNIT_PAT}+|(?:[A-Za-z]:(?=[/\\]))?(?![/\\]{{2}}){_PATH_UNIT_PAT}*?\.[A-Za-z0-9_][A-Za-z0-9_-]*|(?:[A-Za-z]:(?=[/\\]))?(?![/\\]{{2}})(?:{_PATH_UNIT_PAT}*[/\\])?{_MANAGED_EXTENSIONLESS_PAT}))#L(?P<uni_s>\d+)(?:-L?(?P<uni_e>\d+))?(?P<incomplete>(?:[A-Za-z0-9_%&#/~+\u2013\u2014\u2212\uff10-\uff19\uff21-\uff3a\uff41-\uff5a-]|(?=\.[^\s*)\]}}"'<>`,;:、，。；：！？|【】（）《》「」『』‘’“”])\.)[^\s*)\]}}"'<>`,;:、，。；：！？|【】（）《》「」『』‘’“”]*)?"""
)
_BRACKET_PAIRS: dict[str, str] = {"(": ")", "[": "]", "{": "}"}


def _clean_citation_path(raw_path: str) -> str:
    cur = raw_path.strip()
    while cur:
        if len(cur) >= 2 and cur[0] in "\"'" and cur[-1] == cur[0]:
            cur = cur[1:-1].strip()
            continue
        if cur[0] in "\"'":
            cur = cur[1:].strip()
            continue
        if cur[0] in _BRACKET_PAIRS:
            open_ch, close_ch = cur[0], _BRACKET_PAIRS[cur[0]]
            depth = 0
            matched = False
            for ch in cur:
                if ch == open_ch:
                    depth += 1
                elif ch == close_ch:
                    depth -= 1
                    if depth == 0:
                        matched = True
                        break
            if not matched:
                cur = cur[1:].strip()
                continue
        break
    return cur


def _make_citation_record(raw_path: str, s_str: str, raw_e: str | None, incomplete: str | None) -> dict[str, Any]:
    e_str, clean_path = (raw_e or s_str), _clean_citation_path(raw_path)
    suffix = (f"#L{s_str}-L{raw_e}" if raw_e else f"#L{s_str}") + (incomplete or "")
    return {"path": clean_path, "start_line": int(s_str, 10), "end_line": None if incomplete else int(e_str, 10), "raw": f"{clean_path}{suffix}"}


def _is_backslash_escaped(text: str, pos: int) -> bool:
    bs, k = 0, pos - 1
    while k >= 0 and text[k] == "\\":
        bs, k = bs + 1, k - 1
    return (bs % 2) == 1


def _skip_link_ws(text: str, pos: int) -> int | None:
    n, k = len(text), pos
    while k < n and text[k] in " \t":
        k += 1
    if k < n and text[k] in "\r\n":
        k += 2 if (text[k] == "\r" and k + 1 < n and text[k + 1] == "\n") else 1
        while k < n and text[k] in " \t":
            k += 1
        if k < n and text[k] in "\r\n":
            return None
    return k


def _try_parse_link_tail(text: str, open_paren_pos: int) -> tuple[str, int] | None:
    """从 `](` 的 `(` 位置解析 CommonMark `(dest [title])`，返回 (dest, close_paren_end) 或 None。"""
    n = len(text)
    j = _skip_link_ws(text, open_paren_pos + 1)
    if j is None or j >= n:
        return None
    if text[j] == "<":
        k = j + 1
        dest_parts: list[str] = []
        closed_angle = False
        while k < n:
            ch = text[k]
            if ch in "\r\n<":
                return None
            if ch == ">":
                closed_angle = True
                j = k + 1
                break
            if ch == "\\" and k + 1 < n and text[k + 1] not in "\r\n":
                nxt = text[k + 1]
                dest_parts.append(nxt if nxt in _CM_ASCII_PUNCT else "\\" + nxt)
                k += 2
                continue
            dest_parts.append(ch)
            k += 1
        if not closed_angle:
            return None
        dest = "".join(dest_parts)
    else:
        k = j
        paren_depth = 0
        dest_parts = []
        while k < n:
            ch = text[k]
            if ch in " \t\r\n" or ord(ch) < 0x20 or ord(ch) == 0x7F:
                break
            if ch == "\\" and k + 1 < n and text[k + 1] not in " \t\r\n" and not (ord(text[k + 1]) < 0x20 or ord(text[k + 1]) == 0x7F):
                nxt = text[k + 1]
                dest_parts.append(nxt if nxt in _CM_ASCII_PUNCT else "\\" + nxt)
                k += 2
                continue
            if ch == "(":
                paren_depth += 1
                dest_parts.append(ch)
                k += 1
                continue
            if ch == ")":
                if paren_depth == 0:
                    break
                paren_depth -= 1
                dest_parts.append(ch)
                k += 1
                continue
            dest_parts.append(ch)
            k += 1
        if paren_depth != 0 or not dest_parts:
            return None
        dest = "".join(dest_parts)
        j = k

    if j < n and text[j] == ")":
        return dest, j + 1
    if j >= n or text[j] not in " \t\r\n":
        return None
    j_ws = _skip_link_ws(text, j)
    if j_ws is None or j_ws >= n:
        return None
    j = j_ws
    if text[j] == ")":
        return dest, j + 1
    if text[j] not in "\"'(":
        return None
    open_q = text[j]
    close_q = ")" if open_q == "(" else open_q
    k = j + 1
    closed_title = False
    while k < n:
        ch = text[k]
        if ch == "\\" and k + 1 < n and text[k + 1] not in "\r\n":
            k += 2
            continue
        if ch in "\r\n":
            k += 2 if (ch == "\r" and k + 1 < n and text[k + 1] == "\n") else 1
            m_ws = k
            while m_ws < n and text[m_ws] in " \t":
                m_ws += 1
            if m_ws < n and text[m_ws] in "\r\n":
                return None
            continue
        if open_q == "(" and ch == "(":
            return None
        if ch == close_q:
            closed_title = True
            j = k + 1
            break
        k += 1
    if not closed_title:
        return None
    j_end = _skip_link_ws(text, j)
    if j_end is None or j_end >= n or text[j_end] != ")":
        return None
    return dest, j_end + 1


def _scan_inline_markdown_links(
    text: str, *, extract_local: bool = True,
) -> tuple[str, list[tuple[int, dict[str, Any]]]]:
    """统一扫描 CommonMark 行内链接：剥离非 file: 外链，并在 extract_local=True 时提取带标题、换行或尖括号的本地行号引用。"""
    n = len(text)
    if "[" not in text or "](" not in text:
        return text, []
    buf = list(text)
    openers: list[tuple[int, bool, bool]] = []
    local_cites: list[tuple[int, dict[str, Any]]] = []
    mutated = False
    i = 0
    while i < n:
        ch = text[i]
        if ch == "\\" and i + 1 < n and text[i + 1] not in "\r\n":
            i += 2
            continue
        if ch == "`":
            tick_end = i
            while tick_end < n and text[tick_end] == "`":
                tick_end += 1
            tick_len = tick_end - i
            scan_pos = tick_end
            close_end = -1
            while scan_pos < n:
                nxt_tick = text.find("`", scan_pos)
                if nxt_tick < 0:
                    break
                if _BLANK_LINE_RE.search(text[tick_end:nxt_tick]):
                    break
                run_end = nxt_tick
                while run_end < n and text[run_end] == "`":
                    run_end += 1
                if run_end - nxt_tick == tick_len:
                    close_end = run_end
                    break
                scan_pos = run_end
            i = close_end if close_end > 0 else tick_end
            continue
        if ch == "[":
            is_img = i > 0 and text[i - 1] == "!" and not _is_backslash_escaped(text, i - 1)
            openers.append((i, is_img, False))
            i += 1
            continue
        if ch == "]":
            if not openers:
                i += 1
                continue
            b_start, is_img, has_inner_link = openers.pop()
            if i + 1 < n and text[i + 1] == "(":
                if _BLANK_LINE_RE.search(text[b_start + 1 : i]):
                    openers.clear()
                    i += 1
                    continue
                if (not is_img) and has_inner_link:
                    openers = [(op, oi, True) for op, oi, _ in openers]
                    i += 1
                    continue
                parsed = _try_parse_link_tail(text, i + 1)
                if parsed is not None:
                    dest, link_end = parsed
                    span_start = (b_start - 1) if is_img else b_start
                    if not is_img:
                        openers = [(op, oi, True) for op, oi, _ in openers]
                    dest_s = dest.strip()
                    dest_unent = html.unescape(dest_s).strip() if "&" in dest_s else dest_s
                    if _EXT_SCHEME_RE.match(dest_s) or _EXT_SCHEME_RE.match(dest_unent):
                        for idx_b in range(span_start, link_end):
                            buf[idx_b] = " "
                        mutated = True
                    elif extract_local:
                        m_lc = _DEST_LINE_CITE_RE.match(dest_unent)
                        if m_lc and m_lc.group("path").strip():
                            local_cites.append((
                                span_start,
                                _make_citation_record(
                                    m_lc.group("path"), m_lc.group("s"), m_lc.group("e"), m_lc.group("inc")
                                ),
                            ))
                            for idx_b in range(span_start, link_end):
                                buf[idx_b] = " "
                        else:
                            for idx_b in range(i + 1, link_end):
                                buf[idx_b] = " "
                        mutated = True
                    i = link_end
                    continue
        i += 1
    return ("".join(buf) if mutated else text), local_cites


def _strip_bare_external_uris(text: str) -> str:
    """确定性剥离裸 RFC 3986 外部 URI（等长替换为空格以保持偏移，支持括号嵌套与外包单引号边界截断）。"""
    out: list[str] = []
    outer_stack: list[str] = []
    last = pos = 0
    while m := _BARE_EXT_URI_RE.search(text, pos):
        for ch in text[last:m.start()]:
            if ch == "\n":
                outer_stack.clear()
            elif ch in "([":
                outer_stack.append(ch)
            elif ch in ")]" and outer_stack and outer_stack[-1] == ("(" if ch == ")" else "["):
                outer_stack.pop()
        raw = m.group(0)
        quoted = (
            m.start() > 0
            and text[m.start() - 1] == "'"
            and not (m.start() >= 2 and text[m.start() - 2].isascii() and text[m.start() - 2].isalnum())
        )
        if quoted:
            for idx, ch in enumerate(raw):
                if ch == "'" and (idx == len(raw) - 1 or raw[idx + 1] in ",;)]}"):
                    raw = raw[:idx]
                    break
        inner_stack: list[str] = []
        unmatched_close: set[int] = set()
        cut = len(raw)
        for idx, ch in enumerate(raw):
            if ch in "([":
                inner_stack.append(ch)
            elif ch in ")]":
                want = "(" if ch == ")" else "["
                if inner_stack and inner_stack[-1] == want:
                    inner_stack.pop()
                elif not inner_stack and outer_stack and outer_stack[-1] == want:
                    cut = idx
                    break
                else:
                    unmatched_close.add(idx)
        while cut > 0 and (cut - 1) in unmatched_close:
            cut -= 1
        out.append(text[last:m.start()])
        out.append(" " * max(1, cut))
        last = pos = m.start() + cut
    if not out:
        return text
    out.append(text[last:])
    return "".join(out)


def _strip_external_uris(text: str) -> str:
    """确定性剥离非 file: 协议 Markdown 外链与裸外部 URI。"""
    after_md, _ = _scan_inline_markdown_links(text, extract_local=False)
    return _strip_bare_external_uris(after_md)

_HOST_USER_PATH_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("windows_user_path", re.compile(r"[A-Za-z]:(?:\\+|/+)Users(?:\\+|/+)[^\s\"'`<>|]+", re.I)),
    ("posix_user_path", re.compile(r"(?<![A-Za-z0-9_])(?:/mnt/[A-Za-z]/Users|/(?:Users|home))/[^\s\"'`<>|]+", re.I)),
    ("wsl_unc_user_path", re.compile(r"(?:\\\\|//)wsl(?:\.localhost|\$)[\\/]+[^\\/\s]+[\\/]+home[\\/]+[^\s\"'`<>|]+", re.I)),
)

_PRIOR_BIAS_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "prior_round_conclusion",
        re.compile(r"根据(?:上[一]?轮|前[一]?轮|前序|既有|已有|先前|上次|主会话|作者)(?:的)?(?:审查|复核|分析|验证|测试|推导)?结论"),
    ),
    (
        "prior_verified_assertion",
        re.compile(
            r"(?:已知|假定|默认)(?:该|此|本|上述)?(?:算子|模块|实现|代码|函数|格式|方案|算法|定理)?[^。；\n]{0,24}?"
            r"(?:一定|必定|必然|肯定|已经)?(?:收敛|无缺陷|无误|正确|守恒|保正|稳定|没有问题|无问题)"
        ),
    ),
    (
        "previous_pass_endorsement",
        re.compile(r"(?:上[一]?轮|前[一]?轮|前序|先前)(?:审查|盲审|测试|验证)?已(?:确认|证明|验证|通过|核实)"),
    ),
    (
        "counterexample_suppression",
        re.compile(r"(?:无需|不必|不用|无须|切勿|不要)(?:再|重新)?(?:构造反例|寻找反例|排查缺陷|核对逻辑|复核推导)"),
    ),
    (
        "superficial_scope_restriction",
        re.compile(r"仅(?:需|限于)?核对(?:变量命名|排版|注释格式|代码风格)(?:即可|就行)"),
    ),
)


def _unescape_entities_with_offsets(text: str) -> tuple[str, list[int] | None]:
    if "&" not in text:
        return text, None
    parts: list[str] = []
    offsets: list[int] = []
    last = 0
    changed = False
    for m in _HTML_ENTITY_RE.finditer(text):
        raw_ent = m.group(0)
        dec = html.unescape(raw_ent)
        if dec == raw_ent:
            continue
        changed = True
        if m.start() > last:
            parts.append(text[last:m.start()])
            offsets.extend(range(last, m.start()))
        safe_dec = "".join(" " if (ord(c) < 0x20 or ord(c) == 0x7F) else c for c in dec)
        if safe_dec:
            parts.append(safe_dec)
            offsets.extend([m.start()] * len(safe_dec))
        last = m.end()
    if not changed:
        return text, None
    if last < len(text):
        parts.append(text[last:])
        offsets.extend(range(last, len(text)))
    return "".join(parts), offsets


_CLOSE_TO_OPEN_BRACKET: dict[str, str] = {")": "(", "]": "[", "}": "{"}


def _is_bracket_balanced(segment: str) -> bool:
    stack: list[str] = []
    for ch in segment:
        if ch in _BRACKET_PAIRS:
            stack.append(ch)
        elif ch in _CLOSE_TO_OPEN_BRACKET:
            if not stack or stack[-1] != _CLOSE_TO_OPEN_BRACKET[ch]:
                return False
            stack.pop()
    return not stack


def _strip_single_cite_emphasis(text: str) -> str:
    n = len(text)
    chars = list(text)
    for m in _LINE_ANCHOR_ITER_RE.finditer(text):
        anchor = m.start()
        j = m.end()
        while j < n:
            ch = chars[j]
            if ch.isspace() or ch in _HARD_CITE_DELIMS or ch in "()[]{}:#":
                break
            if ch in ".!?" and chars[j - 1] in "*_":
                if ch != "." or j + 1 >= n or not (chars[j + 1].isascii() and (chars[j + 1].isalnum() or chars[j + 1] in "_/\\")):
                    break
            j += 1
        r_end = j
        r_start = r_end
        while r_start > m.end() and chars[r_start - 1] in "*_":
            r_start -= 1
        if r_start == r_end:
            continue
        i = anchor - 1
        while i >= 0:
            ch = chars[i]
            if ch.isspace() or ch in _HARD_CITE_DELIMS or ch == "#":
                break
            if ch == ":":
                is_scheme = i + 2 < anchor and text[i + 1 : i + 3] == "//"
                is_drive = i + 1 < anchor and chars[i + 1] in "/\\" and i > 0 and chars[i - 1].isascii() and chars[i - 1].isalpha()
                if not (is_scheme or is_drive):
                    break
            i -= 1
        pos = i + 1
        while pos < anchor:
            if chars[pos] not in "*_":
                pos += 1
                continue
            l_start = pos
            while pos < anchor and chars[pos] in "*_":
                pos += 1
            l_end = pos
            if l_start > 0:
                prev = chars[l_start - 1]
                if prev in ".*#/\\" or (prev.isascii() and prev.isalnum()):
                    continue
            core_path = "".join(chars[l_end:anchor])
            if not core_path or "*" in core_path or not _is_bracket_balanced(core_path):
                continue
            k = 0
            max_k = min(l_end - l_start, r_end - r_start)
            while k < max_k and chars[l_start + k] == chars[r_end - 1 - k]:
                k += 1
            if k > 0:
                for idx in range(l_start, l_start + k):
                    chars[idx] = " "
                for idx in range(r_end - k, r_end):
                    chars[idx] = " "
                break
    return "".join(chars)


def _strip_paired_emphasis_stars(text: str) -> str:
    """等长剥离外围成对 Markdown 强调星号与包裹引用词元的任意嵌套星号及下划线（替换为空格以保持原文偏移）。"""
    if "*" not in text and "_" not in text:
        return text
    cur = text

    def _repl_star(m: re.Match[str]) -> str:
        end = m.end()
        if (
            end + 1 < len(cur)
            and cur[end] == "."
            and cur[end + 1].isascii()
            and (cur[end + 1].isalnum() or cur[end + 1] in "_/\\")
            and not _HAS_LINE_ANCHOR_RE.search(m.group(2))
        ):
            return m.group(0)
        pad = " " * len(m.group(1))
        return pad + m.group(2) + pad

    for _ in range(3):
        nxt = _strip_single_cite_emphasis(cur)
        if "*" in nxt:
            cur = nxt
            nxt = _BARE_MD_EMPH_RE.sub(_repl_star, cur)
        if nxt == cur:
            break
        cur = nxt
    return cur


def extract_line_citations(text: str) -> list[dict[str, Any]]:
    """仅提取本地 Markdown 链接和裸路径的行号引用（按原文出现位置有序合并）。"""
    if not isinstance(text, str) or not text:
        return []
    after_md, md_cites = _scan_inline_markdown_links(text, extract_local=True)
    cleaned = _strip_bare_external_uris(after_md)
    decoded, offsets = _unescape_entities_with_offsets(cleaned)
    decoded = _strip_paired_emphasis_stars(decoded)
    found: list[tuple[int, dict[str, Any]]] = list(md_cites)
    for match in _BARE_CITATION_TOKEN_RE.finditer(decoded):
        orig_start = offsets[match.start()] if (offsets is not None and match.start() < len(offsets)) else match.start()
        found.append((
            orig_start,
            _make_citation_record(
                match.group("uni_path"), match.group("uni_s"), match.group("uni_e"), match.group("incomplete")
            ),
        ))
    found.sort(key=lambda item: item[0])
    return [cite for _, cite in found]


def verify_cleanroom_prompt(prompt_text: str) -> dict[str, Any]:
    """扫描无先验独立只读审查提示词是否夹带先验定性诱导句式或本机用户名绝对路径。"""
    text = str(prompt_text or "")
    violations: list[dict[str, str]] = []
    for kind, pat in _PRIOR_BIAS_PATTERNS:
        m = pat.search(text)
        if m:
            snippet = m.group(0)
            for _, host_path in _HOST_USER_PATH_PATTERNS:
                snippet = host_path.sub("<HOST_USER_PATH>", snippet)
            violations.append({"kind": kind, "snippet": snippet[:80]})
    for kind, pat in _HOST_USER_PATH_PATTERNS:
        m = pat.search(text)
        if m:
            violations.append({"kind": kind, "snippet": "<HOST_USER_PATH>"})
    if violations:
        return {
            "ok": False,
            "reason": "cleanroom_prompt_polluted",
            "violations": violations,
        }
    return {"ok": True, "reason": None, "violations": []}


def _resolve_citation_file(repo_root: Path, raw_target: str) -> Path | None:
    """将引用目标路径安全映射至 repo_root 下的真实本地普通文件；越界或不存在时返回 None。"""
    cleaned = (raw_target or "").strip()
    if not cleaned or "\x00" in cleaned:
        return None
    root_clean = core.strip_win_extended_drive(repo_root).expanduser().resolve()
    if cleaned.lower().startswith("file://"):
        parsed = urllib.parse.urlsplit(cleaned)
        if parsed.netloc.lower() not in ("", "localhost"):
            return None
        url_path = urllib.parse.unquote(parsed.path or "")
        if re.match(r"^/[A-Za-z]:/", url_path):
            url_path = url_path[1:]
        cand = Path(url_path)
    else:
        unquoted = urllib.parse.unquote(cleaned).replace("\\", "/")
        while unquoted.startswith("./"):
            unquoted = unquoted[2:]
        if not unquoted or unquoted.startswith("/") or re.match(r"^[A-Za-z]:", unquoted):
            return None
        if ".." in unquoted.split("/"):
            return None
        cand = root_clean / unquoted

    if not core.is_safe_path_string(cand) or not core.is_safe_local_path(cand):
        return None
    try:
        resolved = core.strip_win_extended_drive(cand.resolve())
    except (OSError, RuntimeError, ValueError):
        return None
    if not resolved.is_relative_to(root_clean):
        return None
    if not core.is_safe_local_path(resolved) or not core.win_fs_path(resolved).is_file():
        return None
    return resolved


class _AnswerFileUnreadableError(Exception):
    """JSON 回执显式声明了非空 answer_file，但目标文件缺失、路径越界不安全、不可读或超限。"""


def _read_declared_answer_file(raw_ans: Any) -> str:
    if not isinstance(raw_ans, str) or not raw_ans.strip() or "\x00" in raw_ans:
        raise _AnswerFileUnreadableError
    cleaned = raw_ans.strip()
    if not core.is_safe_path_string(cleaned):
        raise _AnswerFileUnreadableError
    try:
        ap_cand = core.strip_win_extended_drive(Path(cleaned).expanduser())
        if not core.is_safe_local_path(ap_cand) or core.is_reparse_or_link(ap_cand):
            raise _AnswerFileUnreadableError
        ap = core.strip_win_extended_drive(ap_cand.resolve())
        if not core.is_safe_local_path(ap) or core.is_reparse_or_link(ap) or not core.win_fs_path(ap).is_file():
            raise _AnswerFileUnreadableError
        return core.read_bounded_bytes(ap, 8 * 1024 * 1024).decode("utf-8-sig", errors="replace")
    except (OSError, ValueError, RuntimeError) as exc:
        raise _AnswerFileUnreadableError from exc


def _load_receipt_content(receipt_file: Path) -> str:
    raw_target = core.strip_win_extended_drive(Path(receipt_file).expanduser())
    if not core.is_safe_local_path(raw_target):
        raise ValueError(f"unsafe_receipt_file: {receipt_file}")
    raw_text = core.read_bounded_bytes(raw_target, 8 * 1024 * 1024).decode("utf-8-sig", errors="replace")
    if raw_target.suffix.lower() == ".json":
        try:
            obj = json.loads(raw_text)
        except json.JSONDecodeError:
            return raw_text
        if isinstance(obj, dict):
            full_parts = [
                str(obj.get(k) or "")
                for k in ("final_text", "receipt_text", "answer")
                if isinstance(obj.get(k), str) and obj.get(k).strip()
            ]
            ans_file = obj.get("answer_file")
            if ans_file is not None and ans_file != "":
                ans_text = _read_declared_answer_file(ans_file)
                if not full_parts:
                    full_parts.append(ans_text)
            if full_parts:
                return "\n".join(full_parts)
            summary_str = obj.get("summary")
            if isinstance(summary_str, str) and summary_str.strip():
                return summary_str
    return raw_text


def verify_r6(
    repo_root: Path | str,
    *,
    receipt_text: str = "",
    receipt_file: Path | str | None = None,
    cleanroom_prompt: str | None = None,
    require_citations: bool = False,
) -> dict[str, Any]:
    """核对原文件引用行号及范围，可选检查提示词中的诱导语句和本机用户路径。"""
    raw_root = core.strip_win_extended_drive(Path(repo_root).expanduser())
    if not core.is_safe_local_path(raw_root):
        return {"ok": False, "reason": "invalid_repo_root", "citations": []}
    try:
        root_path = core.strip_win_extended_drive(raw_root.resolve())
    except (OSError, RuntimeError):
        return {"ok": False, "reason": "invalid_repo_root", "citations": []}
    if not core.is_safe_local_path(root_path) or not core.win_fs_path(root_path).is_dir():
        return {"ok": False, "reason": "invalid_repo_root", "citations": []}

    if cleanroom_prompt is not None:
        prompt_res = verify_cleanroom_prompt(cleanroom_prompt)
        if not prompt_res["ok"]:
            return {
                "ok": False,
                "reason": "cleanroom_prompt_polluted",
                "prompt_violations": prompt_res["violations"],
                "citations": [],
            }

    texts: list[str] = []
    if receipt_file is not None:
        try:
            texts.append(_load_receipt_content(Path(receipt_file)))
        except _AnswerFileUnreadableError:
            return {"ok": False, "reason": "answer_file_unreadable", "citations": []}
    if receipt_text:
        texts.append(receipt_text)
    combined = "\n".join(texts)

    citations = extract_line_citations(combined)
    if require_citations and not citations:
        return {"ok": False, "reason": "missing_line_citations", "citations": []}

    line_count_cache: dict[Path, int] = {}
    checked: list[dict[str, Any]] = []

    for cite in citations:
        if cite["end_line"] is None:
            return {"ok": False, "reason": "invalid_line_range", "failed_citation": cite, "citations": checked}
        start_ln = int(cite["start_line"])
        end_ln = int(cite["end_line"])
        if end_ln < start_ln:
            return {
                "ok": False,
                "reason": "inverted_line_range",
                "failed_citation": cite,
                "citations": checked,
            }
        resolved = _resolve_citation_file(root_path, str(cite["path"]))
        if resolved is None:
            return {
                "ok": False,
                "reason": "citation_file_not_found",
                "failed_citation": cite,
                "citations": checked,
            }
        total_lines = line_count_cache.get(resolved)
        if total_lines is None:
            content = core.read_bounded_bytes(resolved, 16 * 1024 * 1024).decode("utf-8-sig", errors="replace")
            total_lines = 0 if not content else (len(content.split("\n")) - (1 if content.endswith("\n") else 0))
            line_count_cache[resolved] = total_lines
        if start_ln < 1 or end_ln > total_lines:
            return {
                "ok": False,
                "reason": "line_range_out_of_bounds",
                "failed_citation": {**cite, "file_line_count": total_lines},
                "citations": checked,
            }
        checked.append({**cite, "file_line_count": total_lines, "verified": True})

    return {
        "ok": True,
        "reason": None,
        "checked_count": len(checked),
        "citations": checked,
    }


def _default_fixture_path() -> Path:
    here = Path(__file__).resolve()
    if len(here.parents) > 2:
        repo_cand = here.parents[2] / "tests" / "fixtures" / "l2" / "stream_and_r6_attacks.json"
        if core.win_fs_path(repo_cand).is_file():
            return repo_cand
    if len(here.parents) > 1:
        pkg_cand = here.parents[1] / "fixtures" / "stream_and_r6_attacks.json"
        if core.win_fs_path(pkg_cand).is_file():
            return pkg_cand
    base = here.parents[2] if len(here.parents) > 2 else here.parent
    return base / "tests" / "fixtures" / "l2" / "stream_and_r6_attacks.json"


def run_self_test(fixture_path: Path | None = None) -> dict[str, Any]:
    """在临时目录中生成测试文件，逐条核对原文件引用行号边界与无先验审查提示词检查结果。"""
    fpath = fixture_path or _default_fixture_path()
    data = json.loads(core.read_bounded_bytes(fpath, 4 * 1024 * 1024).decode("utf-8-sig"))
    vectors = data.get("r6_verify_vectors")
    if not isinstance(vectors, list) or not vectors:
        raise ValueError(f"未在 {fpath} 中找到非空 r6_verify_vectors")

    results: list[dict[str, Any]] = []
    passed = 0
    for vec in vectors:
        vid = str(vec["id"])
        with tempfile.TemporaryDirectory(prefix="r6-selftest-") as tmp:
            troot = Path(tmp).resolve()
            for rel_path, fspec in (vec.get("mock_files") or {}).items():
                lines = list(fspec.get("lines") or [])
                if "line_count" in fspec and len(lines) != int(fspec["line_count"]):
                    raise AssertionError(f"{vid}: mock_files[{rel_path}] 行数不匹配")
                rel = PureWindowsPath(rel_path)
                if not rel.parts or rel.anchor or ".." in rel.parts or ":" in rel_path:
                    raise ValueError(f"{vid}: mock_files 路径越界")
                dest = troot / rel_path
                if not dest.resolve().is_relative_to(troot) or not core.is_safe_local_path(dest):
                    raise ValueError(f"{vid}: mock_files 路径不安全")
                dest.parent.mkdir(parents=True, exist_ok=True)
                core.atomic_write_text(dest, "".join(line + "\n" for line in lines))

            res = verify_r6(
                troot,
                receipt_text=str(vec.get("receipt_text") or ""),
                cleanroom_prompt=vec.get("cleanroom_prompt"),
                require_citations=True,
            )
            exp = vec["expected"]
            sub_ok = (res["ok"] is exp["ok"]) and (res["reason"] == exp["reason"])

            for p_prompt in vec.get("polluted_prompts") or []:
                p_chk = verify_cleanroom_prompt(str(p_prompt))
                if p_chk["ok"] or p_chk["reason"] != "cleanroom_prompt_polluted":
                    sub_ok = False

        if sub_ok:
            passed += 1
        results.append({
            "id": vid,
            "ok": sub_ok,
            "actual_ok": res["ok"],
            "actual_reason": res["reason"],
            "expected": exp,
        })

    return {
        "ok": passed == len(vectors),
        "cases_passed": passed,
        "cases_total": len(vectors),
        "results": results,
    }


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="回执源码精确行号核验与无先验审查提示词检查器")
    p.add_argument("--self-test", action="store_true", help="运行内置攻击测试向量自检")
    p.add_argument("--repo-root", default=".", help="待核验源码所在的工作树根目录")
    p.add_argument("--receipt-file", default="", help="待核验的子代理回执 JSON 或 Markdown 文件路径")
    p.add_argument("--receipt-text", default="", help="直接传入待核验的回执或汇报文本")
    p.add_argument("--cleanroom-prompt", default=None, help="可选传入派发给无先验独立审查角色的提示词文本，检查是否夹带诱导结论或本机路径")
    p.add_argument("--require-citations", action="store_true", help="要求回执中至少包含一处有效行号引用")
    return p


def main(argv: list[str] | None = None) -> int:
    core.ensure_utf8_stdio()
    args = _build_parser().parse_args(argv)
    if args.self_test:
        report = run_self_test()
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["ok"] else 1
    try:
        res = verify_r6(
            args.repo_root,
            receipt_text=args.receipt_text,
            receipt_file=Path(args.receipt_file) if args.receipt_file else None,
            cleanroom_prompt=args.cleanroom_prompt,
            require_citations=args.require_citations,
        )
    except (OSError, ValueError, RuntimeError) as exc:
        print(json.dumps({"ok": False, "reason": "io_or_parse_error", "error": str(exc)}, ensure_ascii=False))
        return 2
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
