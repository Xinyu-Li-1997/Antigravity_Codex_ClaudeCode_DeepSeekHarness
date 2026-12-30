# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""历史归档的可见文本、凭据脱敏、路径排除与轮次编解码。"""
from __future__ import annotations

import datetime as dt
import fnmatch
import glob
import hashlib
import json
import ntpath
import os
import posixpath
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True

try:
    from runtime.l0_core import core
except ModuleNotFoundError as _exc:
    if not (_exc.name == "runtime" or (_exc.name or "").startswith("runtime.")):
        raise
    _here = str(Path(__file__).resolve().parent)
    if _here not in sys.path:
        sys.path.insert(0, _here)
    import core


__all__ = (
    "safe_message",
    "clean",
    "clean_stateful",
    "decode_lenient_escape_body",
    "decode_lenient_json_str",
    "is_hidden_kv",
    "is_sensitive_or_internal_key",
    "check_escaped_fragment_keys",
    "check_alt_keys_in_gap",
    "safe_redact_finish_str",
    "has_hidden_kv_fragment",
    "has_mismatched_brackets",
    "is_self_contained_subslice",
    "scan_json_container_span",
    "redact_with_ctrl_fold",
    "scrub_finish_obj",
    "parse_meta_float",
    "redact_lenient_finish_val",
    "redact",
    "scrub",
)


MAX_DOCUMENT = 64 * 1024 * 1024


ANTIGRAVITY_PRODUCTS = ("antigravity", "antigravity-ide", "antigravity-cli")


_MASK = "[REDACTED]"


# 仅完整同名的标准边界可整块替换。残缺头尾的检测接受制表符、换行及缺失空格。
# 算法名中的单连字符不能跨越下一段分隔线，否则密文中的 END 会错误匹配正常尾标。
_KEY_LABEL = r"[A-Z0-9_\s]*(?:-(?!-)[A-Z0-9_\s]*)*PRIVATE\s*KEY(?:\s*BLOCK)?"
_KEY_EDGE = r"(?<!-)-{3,}+\s*"
PRIVATE_KEY_RE = re.compile(
    r"(?i)-----BEGIN ([A-Z0-9 _-]*PRIVATE KEY(?: BLOCK)?)-----"
    rf"(?:[^-BbEe]++|-(?!-{{2,}}\s*(?:BEGIN|END){_KEY_LABEL})"
    rf"|b(?!egin{_KEY_LABEL}\s*-{{3,}})"
    rf"|e(?!nd{_KEY_LABEL}\s*-{{3,}}))*?"
    r"-----END \1-----"
)


_PRIVATE_KEY_MARKER_RE = re.compile(
    rf"(?i){_KEY_EDGE}(?:BEGIN|END){_KEY_LABEL}|PRIVATE\s*KEY(?:\s*BLOCK)?\s*-{{3,}}"
)


_AUTH_BEARER_RE = re.compile(
    r"(?i)(?<![A-Za-z0-9_-])((?:Authorization[ \t]*:(?:[ \t]*\r?\n[ \t]*|[ \t]*))?(?:Bearer|(Basic))(?:[ \t]*\r?\n[ \t]*|[ \t]+))"
    r"(?(2)(?=[A-Za-z0-9._~+/=-]{4})[A-Za-z0-9._~+/-]+|[A-Za-z0-9._~+/-]{6,})=*(?![A-Za-z0-9_-])"
)


_TOKEN_SECRET_RE = re.compile(
    r"(?<![A-Za-z0-9_-])(?:"
    r"(?i:(?:sk-proj-|sk-ant-|sk-)[A-Za-z0-9_-]{8,})"
    r"|(?i:(?:gh[pousr]_|github_pat_|glpat-|hf_|xox[baprs]-)[A-Za-z0-9_-]{8,})"
    r"|(?i:ya29\.[A-Za-z0-9._-]{12,})"
    r"|eyJ[A-Za-z0-9_-]{6,}\.eyJ[A-Za-z0-9_-]{6,}\.[A-Za-z0-9_-]{6,}=*"
    r"|(?:AKIA|ASIA)[0-9A-Z]{16}"
    r"|AIza[0-9A-Za-z_-]{35}"
    r")(?![A-Za-z0-9_-])"
)


_SECRET_VALUE = (
    r"""(?:(?:"(?:\\[^\r\n]|[^"\\\r\n])*+"?|'(?:\\[^\r\n]|[^'\\\r\n])*+'?)[^\s,;}\]]*"""
    r"""|(?:\\[^\r\n]|[^\s\\])++)"""
)


_ENV_SECRET_VALUE = (
    r"""(?:(?:"(?:\\[^\r\n]|[^"\\\r\n])*+"?|'(?:\\[^\r\n]|[^'\\\r\n])*+'?)[^\s,;}\]]*"""
    r"""|(?:\\[^\r\n]|[^\s\\,;}\]])++)"""
)


_MULTILINE_QUOTED_SECRET_VALUE = (
    r"""(?:"(?:\\[\s\S]|[^"\\])*+"|'(?:\\[\s\S]|[^'\\])*+')[^\s,;}\]]*"""
)


_CLI_FLAG_SECRET_RE = re.compile(
    r"(?i)(?<![A-Za-z0-9_-])(?:"
    rf"sshpass[ \t]+-p[ \t]*{_SECRET_VALUE}"
    rf"|--(?:password|passwd|api[_-]?key|secret|token)(?:[ \t]+|=){_SECRET_VALUE}"
    r"""|send(?:[ \t]+--)?[ \t]+(?:"(?:\\[^\r\n]|[^"\\\r\n])*\\r"|'(?:\\[^\r\n]|[^'\\\r\n])*\\r')"""
    r")"
)


_CLI_FLAG_ML_SECRET_RE = re.compile(
    r"(?i)(?<![A-Za-z0-9_-])(?:"
    rf"sshpass[ \t]+-p[ \t]*{_MULTILINE_QUOTED_SECRET_VALUE}"
    rf"|--(?:password|passwd|api[_-]?key|secret|token)(?:[ \t]+|=){_MULTILINE_QUOTED_SECRET_VALUE}"
    r"""|send(?:[ \t]+--)?[ \t]+(?:"(?:\\[\s\S]|[^"\\])*\\r"|'(?:\\[\s\S]|[^'\\])*\\r')"""
    r")"
)


_NON_CRED_CAMEL_PASS_PREFIX = (
    r"(?<!(?<![A-Za-z])[Bb]y)"
    r"(?<!(?<![A-Za-z])(?:[Ll]ow|[Aa]ll|[Cc]om))"
    r"(?<!(?<![A-Za-z])(?:[Hh]igh|[Bb]and))"
    r"(?<!By)(?<!Low|All|Com)(?<!High|Band)"
)


_ENV_KV_PREFIX_PAT = (
    r"(?i)(?<![A-Za-z0-9_.-])"
    r"(['\"]?(?:(?:[A-Za-z0-9_.-]{0,96}?[_.-])?"
    r"(?:api[_-]?key|access[_-]?key(?:[_-]?id)?|secret(?:[_-]?access[_-]?key|[_-]?key)?|"
    r"private[_-]?key|client[_-]?secret|passwd|password|passphrase|passcode|passkey|pass|"
    r"credential|auth[_-]?header|auth[_-]?token|access[_-]?token|refresh[_-]?token|"
    r"session[_-]?id|conversation[_-]?id|thread[_-]?id|token|secret)"
    rf"|(?-i:(?:[A-Za-z0-9_.-]{{0,96}}?[_.-])?[A-Za-z0-9]{{0,95}}[a-z0-9]{_NON_CRED_CAMEL_PASS_PREFIX}Pass))"
    r"['\"]?[ \t]*[:=][ \t]*+)"
)


_ENV_KV_SECRET_RE = re.compile(
    rf"{_ENV_KV_PREFIX_PAT}(?!\[REDACTED\](?:[\s,;}}\]]|$)){_ENV_SECRET_VALUE}"
)


_ENV_KV_ML_SECRET_RE = re.compile(
    rf"{_ENV_KV_PREFIX_PAT}(?!\[REDACTED\](?:[\s,;}}\]]|$)){_MULTILINE_QUOTED_SECRET_VALUE}"
)


_LABEL = re.compile(r"[\w][\w .-]{0,59}")


_UUID = re.compile(
    r"(?i)(?<![A-Za-z0-9_-])[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}(?![A-Za-z0-9_-])"
)


_HOME_PREP_STOP = r"(?:in|at|on|to|for|with|from|and|or|of|by|as|is|into|under|vs)"


_HOME_SEG = r"""[^\\/\s`"')\]}>,;]+"""


_HOME_TAIL_SEG = r"""[^\\/\s`")\]}>,;]+"""


_HOME_TAIL_NAME_WORD = r"""(?-i:[A-Z0-9\u00c0-\u00de])[A-Za-z0-9.'\u00c0-\u024f-]*"""


_HOME_QUOTED_SPACE = re.compile(
    rf"""(?i)(?<=["'`=])(?:[a-z]:[\\/]+users[\\/]+|/mnt/[a-z]/users/|/Users/){_HOME_SEG}"""
    rf"""(?: (?!{_HOME_PREP_STOP}\b)[A-Za-z0-9.'\u00c0-\u024f-]+){{1,4}}(?=["'`\r\n])"""
)


_HOME = re.compile(
    rf"(?i)(?:"
    rf"[a-z]:\\+users\\+(?:{_HOME_SEG}(?: (?!{_HOME_PREP_STOP}\b)[\w.'-]+){{0,4}}(?=\\)|{_HOME_SEG}(?: (?!{_HOME_PREP_STOP}\b){_HOME_TAIL_NAME_WORD}){{1,4}}|{_HOME_TAIL_SEG})"
    rf"|(?:[a-z]:/+users/+|/mnt/[a-z]/users/|/Users/)(?:{_HOME_SEG}(?: (?!{_HOME_PREP_STOP}\b)[\w.'-]+){{0,4}}(?=/)|{_HOME_SEG}(?: (?!{_HOME_PREP_STOP}\b){_HOME_TAIL_NAME_WORD}){{1,4}}|{_HOME_TAIL_SEG})"
    rf"|/home/(?:{_HOME_SEG}(?=/)|{_HOME_TAIL_SEG})"
    rf"|[\\/]{{2,4}}wsl(?:\.localhost|\$)[\\/]{{1,2}}{_HOME_SEG}[\\/]{{1,2}}home[\\/]{{1,2}}(?:{_HOME_SEG}(?=[\\/])|{_HOME_TAIL_SEG})"
    rf")"
)


_IPV6_NO_PREV_HEXTET = (
    r"(?<!(?<![A-Za-z0-9_])[0-9a-f]:)"
    r"(?<!(?<![A-Za-z0-9_])[0-9a-f]{2}:)"
    r"(?<!(?<![A-Za-z0-9_])[0-9a-f]{3}:)"
    r"(?<!(?<![A-Za-z0-9_])[0-9a-f]{4}:)"
)


_LOCATION = re.compile(
    r"(?i)(?<![0-9.])(?:(?:10|127)(?:\.\d{1,3}){3}"
    r"|(?:192\.168|172\.(?:1[6-9]|2\d|3[01])|169\.254|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7]))(?:\.\d{1,3}){2})(?![0-9]|\.\d)"
    rf"|(?<![0-9a-f])(?<!::){_IPV6_NO_PREV_HEXTET}(?:f[cd][0-9a-f]{{2}}|fe[89ab][0-9a-f])"
    r"(?:::[0-9a-f]{0,4}(?::[0-9a-f]{1,4})*|(?::[0-9a-f]{1,4})+(?:::[0-9a-f]{0,4}(?::[0-9a-f]{1,4})*)?)(?:%[A-Za-z0-9_.-]+)?(?![0-9a-f]|:[0-9a-f])"
    r"|(?<![0-9a-f])(?<!(?<![A-Za-z0-9_])[0-9a-f]{2}[:-])[0-9a-f]{2}([:-])(?:[0-9a-f]{2}\1){4}[0-9a-f]{2}(?![0-9a-f]|\1[0-9a-f]{2}(?![A-Za-z0-9_]))"
)


# 链接采用纯 ASCII 协议头与环视，允许主机名起始处出现合法 IPv6 方括号字面量，并按平衡圆括号续扫嵌套参数。
_URL_CHAR = r"!#-&*-;=?-Z\\^_a-z{|}~"
_URL_PAREN_CHAR = r"!#-&*-;=?-_a-z{|}~"
_IPV6_HOST_PAT = r"\[(?=[0-9A-Fa-f:.]*:)[0-9A-Fa-f:.]+(?:%25[A-Za-z0-9_.-]+)?\]"
_LINK = re.compile(
    rf"(?<![A-Za-z0-9_.+-])[A-Za-z][A-Za-z0-9+.-]*://"
    rf"(?:[A-Za-z0-9._~:%+!$&'()*+,;=-]+@)?(?:{_IPV6_HOST_PAT}[{_URL_CHAR}]*|[{_URL_CHAR}]+)"
    rf"(?:\([{_URL_PAREN_CHAR}]*\)[{_URL_CHAR}]*)*"
)
_URL_CHAR_RUN_RE = re.compile(rf"[{_URL_CHAR}]+")
_URL_PAREN_CHAR_RUN_RE = re.compile(rf"[{_URL_PAREN_CHAR}]+")
_URL_PAREN_SEG_RE = re.compile(rf"[{_URL_PAREN_CHAR}()']+")
_URL_PCT_HEX_TAIL_RE = re.compile(r"%[0-9A-Fa-f]{2}\Z")


_SENSITIVE_FRAGMENT_RE = re.compile(
    r"#.*(?:token|secret|key|password|passwd|auth|code|state|session|credential|signature|sig|jwt)\s*=",
    re.ASCII | re.I,
)


_CASE_INSENSITIVE_POSIX_RE = re.compile(r"^(?:/mnt/[a-zA-Z](?:/|$)|//wsl(?:\.localhost|\$)/)", re.I)


_EMAIL = re.compile(
    r"(?i)(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]{1,100}@"
    r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*\.[A-Za-z]{2,24}"
    r"(?![A-Za-z0-9_-])"
)


_FIELD = re.compile(
    r"(?i:key|token|secret|password|passwd|passphrase|passcode|passkey|auth|credential|private|bearer|hash"
    r"|(?:session|thread|conversation)[_-]?id)"
    rf"|(?<=[a-z0-9]){_NON_CRED_CAMEL_PASS_PREFIX}Pass(?![a-z])"
    r"|(?i:(?<![A-Za-z0-9])pass(?![A-Za-z]))"
)


def _fold_text_case(text: str) -> str:
    return text.upper().casefold()


def lexical_path_key(raw: str | Path) -> str:
    """生成用于路径排除与项目标识比较的规范词法键（在 Windows 与 WSL 跨盘路径上大小写不敏感）。"""
    val = core.strip_win_extended_drive(Path(raw)) if os.name == "nt" else raw
    text = os.path.normpath(str(val)).replace("\\", "/")
    if os.name == "nt" or _CASE_INSENSITIVE_POSIX_RE.match(text):
        return _fold_text_case(text)
    return text


def path_is_relative_to(path: str | Path, base: str | Path) -> bool:
    """词法判断 path 是否位于 base 目录之内，在 Windows 与 WSL `/mnt/<drive>` 挂载路径上大小写不敏感。"""
    p_str = lexical_path_key(path)
    b_str = lexical_path_key(base)
    if p_str == b_str:
        return True
    p_norm = p_str.rstrip("/")
    b_norm = b_str.rstrip("/")
    if not b_norm:
        return p_str.startswith("/")
    return p_norm == b_norm or p_norm.startswith(b_norm + "/")


def _is_sensitive_url(url: str) -> bool:
    return "@" in url or "?" in url or bool(_SENSITIVE_FRAGMENT_RE.search(url))


def _is_odd_backslash_escaped(text: str, idx: int, bound: int = 0) -> bool:
    bs = 0
    cur = idx - 1
    while cur >= bound and text[cur] == "\\":
        bs += 1
        cur -= 1
    return (bs % 2) == 1


def _build_url_paren_close_map(text: str) -> dict[int, tuple[int, bool]]:
    close_at: dict[int, tuple[int, bool]] = {}
    for seg in _URL_PAREN_SEG_RE.finditer(text):
        chunk = seg.group(0)
        if "(" not in chunk or ")" not in chunk:
            continue
        base = seg.start()
        seg_end = seg.end()
        stack: list[list[int | bool]] = []
        for offset, ch in enumerate(chunk):
            pos = base + offset
            if ch == "(":
                stack.append([pos, -1, False, False])
            elif ch == ")":
                if not stack:
                    continue
                open_idx, _, had_comma_sq, comma_after_sq = stack.pop()
                close_at[int(open_idx)] = (pos, bool(had_comma_sq or comma_after_sq))
            elif ch == "'" and stack:
                if _is_odd_backslash_escaped(text, pos, base):
                    continue
                if int(stack[-1][1]) < 0:
                    if (
                        pos > base and text[pos - 1].isascii() and text[pos - 1].isalnum()
                        and pos + 1 < seg_end and text[pos + 1].isascii() and text[pos + 1].isalnum()
                    ):
                        continue
                    stack[-1][1] = pos
                    stack[-1][3] = False
                else:
                    sp = int(stack[-1][1])
                    if stack[-1][3]:
                        valid_inner_sq = (
                            sp > base
                            and (
                                text[sp - 1] in "(=,:+&?#/;!~*$["
                                or _URL_PCT_HEX_TAIL_RE.search(text, base, sp) is not None
                            )
                            and text[sp + 1 : pos].strip(",") != ""
                            and not (
                                pos + 1 < seg_end
                                and text[pos + 1].isascii()
                                and text[pos + 1].isalnum()
                            )
                        )
                        if not valid_inner_sq:
                            stack[-1][2] = True
                    stack[-1][1] = -1
                    stack[-1][3] = False
            elif ch == "," and stack and int(stack[-1][1]) >= 0:
                stack[-1][3] = True
    return close_at


def _match_url_single_quoted_seg(
    text: str, start_sq: int, close_at: dict[int, tuple[int, bool]] | None
) -> int | None:
    n = len(text)
    if start_sq >= n or text[start_sq] != "'":
        return None
    cur = start_sq + 1
    while cur < n:
        if m := _URL_PAREN_CHAR_RUN_RE.match(text, cur):
            cur = m.end()
            continue
        ch = text[cur]
        if ch == "'":
            if _is_odd_backslash_escaped(text, cur, start_sq + 1):
                cur += 1
                continue
            return cur + 1
        if ch == "(" and close_at is not None and (hit := close_at.get(cur)) is not None:
            cur = hit[0] + 1
            continue
        return None
    return None


def _is_url_param_sq_prefix(text: str, start: int, idx: int) -> bool:
    return ("?" in text[start:idx] or "#" in text[start:idx]) and (
        text[idx - 1] in "=,:+&?#/;!~*$"
        or _URL_PCT_HEX_TAIL_RE.search(text, start, idx) is not None
    )


def _outer_sq_continues_to_close(
    text: str, start: int, sq_end: int, close_at: dict[int, tuple[int, bool]] | None
) -> bool:
    n = len(text)
    cur = sq_end
    if cur < n and text[cur] == "'" and not _is_odd_backslash_escaped(text, cur, start):
        return True
    advanced = False
    while cur < n:
        if tail_m := _URL_CHAR_RUN_RE.match(text, cur):
            cur = tail_m.end()
            advanced = True
            continue
        if close_at and (hit := close_at.get(cur)) is not None and not hit[1]:
            cur = hit[0] + 1
            advanced = True
            continue
        if text[cur] == "'":
            if _is_odd_backslash_escaped(text, cur, start):
                cur += 1
                advanced = True
                continue
            if (
                advanced
                and _is_url_param_sq_prefix(text, start, cur)
                and (nxt := _match_url_single_quoted_seg(text, cur, close_at)) is not None
                and text[cur + 1 : nxt - 1].strip(",:;") != ""
            ):
                if nxt < n and text[nxt] == "'" and not _is_odd_backslash_escaped(text, nxt, start):
                    return True
                if nxt < n and (
                    _URL_CHAR_RUN_RE.match(text, nxt) is not None
                    or (close_at is not None and (nh := close_at.get(nxt)) is not None and not nh[1])
                ):
                    cur = nxt
                    continue
            return advanced
        return False
    return False


def _iter_link_spans(text: str):
    if "://" not in text:
        return
    close_at = _build_url_paren_close_map(text) if ("(" in text and ")" in text) else None
    pos = 0
    n = len(text)
    while pos < n:
        m = _LINK.search(text, pos)
        if m is None:
            return
        start, end = m.span()
        outer_sq = start > 0 and text[start - 1] == "'"
        while end < n:
            if tail_m := _URL_CHAR_RUN_RE.match(text, end):
                end = tail_m.end()
                continue
            if close_at and (hit := close_at.get(end)) is not None:
                close_idx, had_comma_sq = hit
                if not (outer_sq and had_comma_sq):
                    end = close_idx + 1
                    continue
            if text[end] == "'":
                if _is_odd_backslash_escaped(text, end, start):
                    end += 1
                    continue
                if _is_url_param_sq_prefix(text, start, end):
                    if (sq_end := _match_url_single_quoted_seg(text, end, close_at)) is not None:
                        if not outer_sq:
                            end = sq_end
                            while end < n and text[end] == "'" and (
                                sq_next := _match_url_single_quoted_seg(text, end, close_at)
                            ) is not None:
                                end = sq_next
                            continue
                        if (
                            text[end + 1 : sq_end - 1].strip(",:;") != ""
                            and _outer_sq_continues_to_close(text, start, sq_end, close_at)
                        ):
                            end = sq_end
                            continue
                if not outer_sq and (
                    end > start and text[end - 1].isascii() and text[end - 1].isalnum()
                    and end + 1 < n and text[end + 1].isascii() and text[end + 1].isalnum()
                ):
                    end += 1
                    continue
            break
        yield start, end
        pos = end


def _redact_link(match: re.Match[str]) -> str:
    url = match.group(0)
    return _MASK if _is_sensitive_url(url) else url


def _redact_links(text: str) -> str:
    spans = [sp for sp in _iter_link_spans(text) if _is_sensitive_url(text[sp[0]:sp[1]])]
    if not spans:
        return text
    parts: list[str] = []
    pos = 0
    for rs, re_ in spans:
        if rs > pos:
            parts.append(text[pos:rs])
        parts.append(_MASK)
        pos = re_
    if pos < len(text):
        parts.append(text[pos:])
    return "".join(parts)


def redact(text: str, identifiers=()) -> str:
    """只导出可见文本。采用 ASCII 字符类环视精准脱敏中日韩毗邻凭据，未闭合私钥块拒绝放行。"""
    text = PRIVATE_KEY_RE.sub(_MASK, text)
    if _PRIVATE_KEY_MARKER_RE.search(text) or "\x00" in text:
        raise ValueError("unsafe_text")
    text.encode("utf8")
    ml_spans: list[tuple[int, int]] = []
    if ("\n" in text or "\r" in text) and ('"' in text or "'" in text):
        ml_spans.extend(m.span() for m in _CLI_FLAG_ML_SECRET_RE.finditer(text))
        ml_spans.extend((m.end(1), m.end()) for m in _ENV_KV_ML_SECRET_RE.finditer(text))
    if ml_spans:
        single_spans: list[tuple[int, int]] = list(ml_spans)
        single_spans.extend(m.span() for m in _CLI_FLAG_SECRET_RE.finditer(text))
        single_spans.extend((m.end(1), m.end()) for m in _ENV_KV_SECRET_RE.finditer(text))
        text = _apply_merged_spans(text, single_spans)
    text = _redact_links(text)
    text = _AUTH_BEARER_RE.sub(rf"\1{_MASK}", text)
    text = _TOKEN_SECRET_RE.sub(_MASK, text)
    text = _CLI_FLAG_SECRET_RE.sub(_MASK, text)
    text = _ENV_KV_SECRET_RE.sub(rf"\1{_MASK}", text)
    for pattern in (_HOME_QUOTED_SPACE, _HOME, _LOCATION, _EMAIL, _UUID):
        text = pattern.sub(_MASK, text)
    ids = [v for v in dict.fromkeys(identifiers) if isinstance(v, str) and v and v in text]
    if ids:
        joined = "|".join(re.escape(v) for v in sorted(ids, key=len, reverse=True))
        text = re.sub(rf"(?<![A-Za-z0-9_-])(?:{joined})(?![A-Za-z0-9_-])", _MASK, text)
    return text


_GLOB_MAGIC_RE = re.compile(r"[*?[]")


_GLOB_RE_CACHE: dict[str, re.Pattern[str]] = {}


def has_glob_magic(pattern: str) -> bool:
    return bool(isinstance(pattern, str) and _GLOB_MAGIC_RE.search(pattern))


def normalize_exclude_rule(raw: str | Path) -> str:
    s = str(raw).strip()
    if not s or "\x00" in s:
        raise ValueError("invalid_exclude_rule")
    if s.startswith(("\\\\", "//", "\\??\\")):
        if not s.startswith("\\\\?\\") or not core.is_safe_path_string(s):
            raise ValueError("invalid_exclude_rule")
        s = s[4:]
    if re.match(r"^[A-Za-z]:(?![/\\])", s):
        raise ValueError("invalid_exclude_rule")
    if has_glob_magic(s):
        if s == "~" or s.startswith(("~/", "~\\")):
            s = os.path.expanduser(s)
        return s.replace("\\", "/")
    if re.match(r"^/mnt/[A-Za-z](?:/|$)|^[A-Za-z]:[/\\]", s):
        return posixpath.normpath(s.replace("\\", "/"))
    return str(policy_path(s))


def effective_exclusions(cfg: dict | None) -> tuple[str, ...]:
    if not isinstance(cfg, dict):
        return ()
    combined: list[str] = []
    for key in ("exclude", "exclude_globs"):
        vals = cfg.get(key)
        if isinstance(vals, (list, tuple, set, frozenset)):
            for item in vals:
                if isinstance(item, str) and item.strip():
                    combined.append(item.strip())
    return tuple(dict.fromkeys(combined))


def _canonical_glob_target(raw_path: str | Path) -> tuple[str, str]:
    s = str(core.strip_win_extended_drive(Path(raw_path)) if os.name == "nt" else raw_path).strip()
    s = s.replace("\\", "/")
    if re.match(r"^[A-Za-z]:(?:/|$)", s):
        drv = s[0].lower()
        rest = posixpath.normpath("/" + s[2:].lstrip("/")).lstrip("/")
        canon = f"/__drv__/{drv}" + (f"/{rest}" if rest else "")
        return canon, f"{drv}:/{rest}".rstrip("/") or f"{drv}:"
    if _CASE_INSENSITIVE_POSIX_RE.match(s) and s.lower().startswith("/mnt/"):
        parts = [p for p in posixpath.normpath(s).split("/") if p]
        if len(parts) >= 2 and len(parts[1]) == 1 and parts[1].isalpha():
            drv = parts[1].lower()
            rest = "/".join(parts[2:])
            canon = f"/__drv__/{drv}" + (f"/{rest}" if rest else "")
            return canon, f"{drv}:/{rest}".rstrip("/") or f"{drv}:"
    norm = posixpath.normpath(s)
    return norm, norm


def _glob_parts(pattern: str) -> tuple[bool, bool, list[str]]:
    norm_pat = pattern.strip().replace("\\", "/")
    case_fold = True
    if re.match(r"^[A-Za-z]:(?:/|$)", norm_pat):
        drv = norm_pat[0].lower()
        tail = norm_pat[2:].lstrip("/")
        norm_pat = f"/__drv__/{drv}" + (f"/{tail}" if tail else "")
    elif norm_pat.lower().startswith("/mnt/") and len(norm_pat) >= 6 and norm_pat[5].isalpha() and (len(norm_pat) == 6 or norm_pat[6] == "/"):
        drv = norm_pat[5].lower()
        tail = norm_pat[6:].lstrip("/")
        norm_pat = f"/__drv__/{drv}" + (f"/{tail}" if tail else "")
    elif _CASE_INSENSITIVE_POSIX_RE.match(norm_pat):
        pass
    elif os.name != "nt" and not norm_pat.startswith("**"):
        case_fold = False

    anchored = norm_pat.startswith("/")
    raw_segs = [seg for seg in norm_pat.split("/") if seg and seg != "."]
    segs: list[str] = []
    for seg in raw_segs:
        if seg == "**" and segs and segs[-1] == "**":
            continue
        segs.append(seg)

    if segs and segs[-1] == "**":
        segs.pop()
    return anchored, case_fold, segs


_GLOB_SEG_CACHE: dict[tuple[str, bool], re.Pattern[str]] = {}


def _compile_glob_segment(segment: str, case_fold: bool) -> re.Pattern[str]:
    key = (segment, case_fold)
    cached = _GLOB_SEG_CACHE.get(key)
    if cached is not None:
        return cached
    body = glob.translate(segment, recursive=False, include_hidden=True, seps="/")
    body = body.removesuffix(r"\z").removesuffix(r"\Z")
    body = re.sub(r"(?<!\\)\[(?!\^/])", "(?!/)[", body)
    compiled = re.compile(r"\A" + body + r"\Z", re.I if case_fold else 0)
    if len(_GLOB_SEG_CACHE) < 512:
        _GLOB_SEG_CACHE[key] = compiled
    return compiled


def _match_glob_segment(segment: str, part: str, case_fold: bool) -> bool:
    if not has_glob_magic(segment):
        return (_fold_text_case(segment) == _fold_text_case(part)) if case_fold else (segment == part)
    return _compile_glob_segment(segment, case_fold).fullmatch(part) is not None


def glob_overlaps_tree(pattern: str, root: Path) -> bool:
    """判断通配规则能否命中来源目录或其后代，不枚举禁读目录。"""
    anchored, case_fold, segs = _glob_parts(pattern)
    if not anchored:
        return True
    canonical, _ = _canonical_glob_target(root)
    for segment, part in zip(segs, [p for p in canonical.strip("/").split("/") if p]):
        if segment == "**":
            return True
        if not _match_glob_segment(segment, part, case_fold):
            return False
    return True


def _match_exclude_glob(pattern: str, target: str) -> bool:
    anchored, case_fold, segs = _glob_parts(pattern)
    if anchored and not target.startswith("/"):
        return False
    if not segs:
        return True
    parts = [p for p in target.split("/") if p and p != "."]
    n = len(parts)
    states = {0} if anchored else set(range(n + 1))
    for seg in segs:
        if not states:
            return False
        if seg == "**":
            states = set(range(min(states), n + 1))
        elif not has_glob_magic(seg):
            if case_fold:
                want = _fold_text_case(seg)
                states = {idx + 1 for idx in states if idx < n and _fold_text_case(parts[idx]) == want}
            else:
                states = {idx + 1 for idx in states if idx < n and parts[idx] == seg}
        else:
            seg_re = _compile_glob_segment(seg, case_fold)
            states = {idx + 1 for idx in states if idx < n and seg_re.fullmatch(parts[idx]) is not None}
    return bool(states)


def is_excluded_path(target_path: str | Path, exclusions) -> bool:
    if not exclusions or not target_path:
        return False
    s = str(target_path).strip()
    if not s or "\x00" in s:
        return False
    canon, alt = _canonical_glob_target(s)
    for blocked in exclusions:
        if not isinstance(blocked, str) or not blocked.strip():
            continue
        rule = blocked.strip()
        if has_glob_magic(rule):
            if _match_exclude_glob(rule, canon) or (alt != canon and _match_exclude_glob(rule, alt)):
                return True
        else:
            if path_is_relative_to(s, rule):
                return True
            if re.match(r"^[a-zA-Z]:", alt):
                _, rule_alt = _canonical_glob_target(rule)
                if re.match(r"^[a-zA-Z]:", rule_alt):
                    alt_cf, rule_cf = _fold_text_case(alt), _fold_text_case(rule_alt)
                    if alt_cf == rule_cf or alt_cf.startswith(rule_cf + "/"):
                        return True
    return False


def is_excluded_cwd(cwd_str: str, exclusions) -> bool:
    return is_excluded_path(cwd_str, exclusions)


def scrub(obj):
    if isinstance(obj, list):
        return [scrub(x) for x in obj]
    if isinstance(obj, dict):
        clean = {}
        next_number = {}
        for key, value in obj.items():
            name = redact(key)
            if name in clean or (name != key and name in obj):
                # 只使用脱敏后的名称和序号。保留输入中原本就有的同名字段及带序号的字段。
                base = name
                number = next_number.get(base, 2)
                while name in clean or name in obj:
                    name = f"{base} ({number})"
                    number += 1
                next_number[base] = number
            clean[name] = _MASK if _FIELD.search(key) else scrub(value)
        return clean
    return redact(obj) if isinstance(obj, str) else obj


def digest(*parts: str) -> str:
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()[:24]


_WIN_RESERVED_NAMES = frozenset({
    "CON", "PRN", "AUX", "NUL",
    *(f"{p}{n}" for p in ("COM", "LPT") for n in (*"0123456789", "\u00b9", "\u00b2", "\u00b3")),
})


def _is_win_reserved_segment(seg: str) -> bool:
    stem = seg.split(".", 1)[0].rstrip(" ").upper()
    if stem in _WIN_RESERVED_NAMES:
        return True
    isreserved = getattr(ntpath, "isreserved", None)
    return bool(isreserved and isreserved(seg))


def label(value: str) -> str:
    if not isinstance(value, str) or not _LABEL.fullmatch(value) or value != redact(value) or value.endswith((".", " ")):
        raise ValueError("invalid_label")
    if _is_win_reserved_segment(value):
        raise ValueError("reserved_label")
    return value


def safe_path(p: Path) -> Path:
    clean = core.strip_win_extended_drive(p)
    if ".." in clean.parts or re.match(r"^[A-Za-z]:(?![/\\])", str(clean)):
        raise ValueError("unsafe_path")
    p = clean.expanduser().absolute()
    if (".." in p.parts or str(p).startswith(("//", "\\\\")) or
            any(core.is_reparse_or_link(x) for x in (*reversed(p.parents), p))):
        raise ValueError("unsafe_path")
    return p


def policy_path(value: str | Path) -> Path:
    """只作词法归一化，比较禁区时不访问规则中指定的目录。"""
    p = core.strip_win_extended_drive(Path(value))
    return Path(os.path.normpath(p.expanduser().absolute()))


def is_antigravity_scratch(path: Path) -> bool:
    """只匹配会话目录下的临时子树。检查路径组件，不跟随链接或访问来源。"""
    parts = core.strip_win_extended_drive(path).absolute().parts
    for i in range(4, len(parts)):
        if (parts[i].casefold() == "scratch" and parts[i - 2].casefold() == "brain"
                and parts[i - 3].casefold() in ANTIGRAVITY_PRODUCTS
                and parts[i - 4].casefold() == ".gemini"):
            return True
    return False


def is_dsh_headless(path: Path, dsh_home: Path, *, dsh_source=False) -> bool:
    """已知是 DSH 的源文件还可能来自以前指定的客户端目录。"""
    path = core.strip_win_extended_drive(path).absolute()
    dsh_abs = core.strip_win_extended_drive(dsh_home).absolute()
    return any(p.name.casefold() == "headless-sessions"
               and (dsh_source or p.parent.name.casefold() == ".dsh" or p.parent == dsh_abs)
               for p in (path, *path.parents))


_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


_TZ_OFFSET_PART = r"(?:[Zz]|[+-](?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d)?)"


_ISO_TZ_DT_RE = re.compile(
    rf"^(\d{{4}}-\d{{2}}-\d{{2}})[T ](\d{{2}}:\d{{2}}:\d{{2}})(?:\.(\d{{1,9}}))?({_TZ_OFFSET_PART})$"
)


_ISO_NAIVE_DT_RE = re.compile(
    r"^(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}:\d{2})(?:\.(\d{1,9}))?$"
)


_CONTROLLED_TURN_RE = re.compile(
    rf"^##[ \t\u3000]+(时间未知|\d{{4}}-\d{{2}}-\d{{2}}(?:[T ]\d{{2}}:\d{{2}}:\d{{2}}(?:\.\d{{1,9}})?(?:{_TZ_OFFSET_PART})?)?)"
    r"[ \t\u3000]+(用户|助手|子代理回执|子代理输入|执行摘要)[ \t\u3000]*$"
)


_ESCAPED_TURN_LINE_RE = re.compile(
    rf"^(\\*)##[ \t\u3000]+(时间未知|\d{{4}}-\d{{2}}-\d{{2}}(?:[T ]\d{{2}}:\d{{2}}:\d{{2}}(?:\.\d{{1,9}})?(?:{_TZ_OFFSET_PART})?)?)"
    r"[ \t\u3000]+(用户|助手|子代理回执|子代理输入|执行摘要)[ \t\u3000]*$"
)


_BRANCH_LINE_RE = re.compile(r"^分支 `[^`]*`[ \t]*$")


_ESCAPED_BRANCH_LINE_RE = re.compile(r"^\\*分支 `[^`]*`[ \t]*$")


def escape_turn_text(text: str) -> str:
    """对正文内与受控轮次标题或首行分支标记同形的行执行可逆转义，仅按 LF 断行。"""
    if "##" not in text and "分支 `" not in text and "\r" not in text:
        return text
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.split("\n")
    changed = normalized != text
    first_non_blank_seen = False
    for idx, line in enumerate(lines):
        if _ESCAPED_TURN_LINE_RE.match(line):
            lines[idx] = "\\" + line
            changed = True
            first_non_blank_seen = True
        elif not first_non_blank_seen and line.strip():
            first_non_blank_seen = True
            if _ESCAPED_BRANCH_LINE_RE.match(line):
                lines[idx] = "\\" + line
                changed = True
    return "\n".join(lines) if changed else text


def unescape_turn_text(text: str) -> str:
    """逆向还原由 escape_turn_text 转义的受控标题与首行分支前缀。"""
    if "\\##" not in text and "\\分支 `" not in text:
        return text
    lines = text.split("\n")
    changed = False
    first_non_blank_seen = False
    for idx, line in enumerate(lines):
        if line.startswith("\\") and _ESCAPED_TURN_LINE_RE.match(line):
            lines[idx] = line[1:]
            changed = True
            first_non_blank_seen = True
        elif not first_non_blank_seen and line.strip():
            first_non_blank_seen = True
            if line.startswith("\\") and _ESCAPED_BRANCH_LINE_RE.match(line):
                lines[idx] = line[1:]
                changed = True
    return "\n".join(lines) if changed else text


def _parse_iso_with_frac(
    date_part: str,
    time_part: str,
    frac_part: str | None,
    tz_part: str | None,
    *,
    strict_precision: bool = False,
) -> dt.datetime:
    if frac_part and len(frac_part) > 6 and frac_part[6:].strip("0"):
        if strict_precision:
            raise ValueError("invalid_dates")
    frac = f".{frac_part[:6].ljust(6, '0')}" if frac_part else ""
    tz = "+00:00" if tz_part in ("Z", "z") else (tz_part or "")
    try:
        parsed = dt.datetime.fromisoformat(f"{date_part}T{time_part}{frac}{tz}")
        if parsed.tzinfo is not None:
            return parsed.astimezone(dt.timezone.utc)
        return parsed.replace(tzinfo=dt.timezone.utc)
    except (ValueError, OverflowError) as exc:
        raise ValueError("invalid_dates") from exc


def _parse_record_timestamp(raw: str) -> tuple[dt.datetime | None, bool]:
    text = raw.strip() if isinstance(raw, str) else ""
    if not text or text == "时间未知":
        return None, False
    try:
        if _ISO_DATE_RE.fullmatch(text):
            day = dt.date.fromisoformat(text)
            return dt.datetime(day.year, day.month, day.day, tzinfo=dt.timezone.utc), True
        m_tz = _ISO_TZ_DT_RE.fullmatch(text)
        if m_tz:
            return _parse_iso_with_frac(m_tz.group(1), m_tz.group(2), m_tz.group(3), m_tz.group(4)), False
        m_naive = _ISO_NAIVE_DT_RE.fullmatch(text)
        if m_naive:
            return _parse_iso_with_frac(m_naive.group(1), m_naive.group(2), m_naive.group(3), None), True
    except (ValueError, OverflowError):
        return None, False
    return None, False


def _cross_side_path_parts(raw: str) -> tuple[str, tuple[str, ...]]:
    """纯词法归一化目录路径组件，跨匹配 Windows 盘符与 WSL `/mnt/<drive>` 而不访问文件系统。"""
    if not isinstance(raw, str):
        raise ValueError("invalid_cwd")
    text = raw.strip()
    if not text or "\x00" in text:
        raise ValueError("invalid_cwd")
    if text.startswith("\\\\?\\"):
        m_ext = re.match(r"^\\\\\?\\([A-Za-z]:\\.*)$", text)
        if not m_ext or ".." in m_ext.group(1).replace("/", "\\").split("\\"):
            raise ValueError("invalid_cwd")
        text = m_ext.group(1)
    if text.startswith(("\\\\", "//")):
        raise ValueError("invalid_cwd")
    if re.match(r"^[A-Za-z]:(?![/\\])", text):
        raise ValueError("invalid_cwd")
    if re.match(r"^[A-Za-z]:[/\\]", text):
        drive = text[0].lower()
        rest = text[2:].replace("\\", "/")
        norm = posixpath.normpath("/" + rest.lstrip("/"))
        parts = tuple(p.lower() for p in norm.split("/") if p)
        return "drv", (drive, *parts)
    if text.startswith("/"):
        norm = posixpath.normpath(text)
        raw_parts = tuple(p for p in norm.split("/") if p)
        if (len(raw_parts) >= 2 and raw_parts[0] == "mnt"
                and len(raw_parts[1]) == 1 and raw_parts[1].isascii() and raw_parts[1].isalpha()):
            drive = raw_parts[1].lower()
            rest_parts = tuple(p.lower() for p in raw_parts[2:])
            return "drv", (drive, *rest_parts)
        return "posix", raw_parts
    if text == "~" or text.startswith(("~/", "~\\")):
        expanded = os.path.expanduser(text)
        if expanded == text:
            raise ValueError("invalid_cwd")
        return _cross_side_path_parts(expanded)
    return _cross_side_path_parts(os.path.join(os.getcwd(), text))


def cwd_prefix_token(raw: str | Path) -> str:
    kind, parts = _cross_side_path_parts(str(raw))
    return digest("cwd-prefix", kind, *parts)


def compute_cwd_prefix_tokens(paths) -> list[str]:
    tokens: list[str] = []
    seen: set[str] = set()
    for raw in paths or ():
        if not isinstance(raw, (str, Path)):
            continue
        s = str(raw).strip()
        if not s or "\x00" in s or s.startswith("legacy:"):
            continue
        try:
            kind, parts = _cross_side_path_parts(s)
        except ValueError:
            continue
        for depth in range(0 if kind == "posix" else 1, len(parts) + 1):
            tok = digest("cwd-prefix", kind, *parts[:depth])
            if tok not in seen:
                seen.add(tok)
                tokens.append(tok)
    return tokens


def _parse_session_turns(body: str, *, include_text: bool = True) -> list[dict]:
    """严格单遍 O(n) 按 LF 解析受控轮次，跳过空轮次，仅剥离后接空行与正文的元数据分支行。"""
    lines = body.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    turns: list[dict] = []
    cur_meta: dict | None = None
    buf: list[str] = []

    def _flush() -> None:
        nonlocal cur_meta, buf
        if cur_meta is None:
            return
        start = 0
        end = len(buf)
        while start < end and not buf[start].strip():
            start += 1
        while end > start and not buf[end - 1].strip():
            end -= 1
        if (
            start + 2 < end
            and _BRANCH_LINE_RE.fullmatch(buf[start])
            and buf[start + 1] == ""
        ):
            start += 2
            while start < end and not buf[start].strip():
                start += 1
        if start < end:
            if include_text:
                cur_meta["text"] = unescape_turn_text("\n".join(buf[start:end]))
            turns.append(cur_meta)
        cur_meta = None
        buf = []

    for line in lines:
        match = _CONTROLLED_TURN_RE.match(line)
        if match:
            _flush()
            stamp_dt, assumed = _parse_record_timestamp(match.group(1))
            cur_meta = {
                "raw_stamp": match.group(1),
                "role": match.group(2),
                "dt": stamp_dt,
                "assumed_utc": assumed,
            }
        elif cur_meta is not None:
            buf.append(line)
    _flush()
    return turns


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


_PRIVATE_KEY_BEGIN_RE = re.compile(rf"(?i){_KEY_EDGE}BEGIN{_KEY_LABEL}|BEGIN{_KEY_LABEL}\s*-{{3,}}")


_PRIVATE_KEY_END_RE = re.compile(rf"(?i){_KEY_EDGE}END{_KEY_LABEL}|END{_KEY_LABEL}\s*-{{3,}}")


def safe_message(text, issues):
    """保留可核实的正文。私钥和示例中残缺的分隔符都不作为正文导出。"""
    if not _PRIVATE_KEY_MARKER_RE.search(text) and "\x00" not in text:
        return text
    stripped = PRIVATE_KEY_RE.sub("[REDACTED]", text)
    if _PRIVATE_KEY_BEGIN_RE.search(stripped):
        # 未闭合的密钥可能跨越多轮，后续内容也不能放行。
        raise ValueError("unsafe_text")
    issues.append("masked_message")
    if "\x00" in stripped or _PRIVATE_KEY_END_RE.search(stripped):
        return "[REDACTED]"
    line_scrubbed = "\n".join(
        "[REDACTED]" if _PRIVATE_KEY_MARKER_RE.search(line) else line
        for line in stripped.split("\n")
    )
    if _PRIVATE_KEY_MARKER_RE.search(line_scrubbed):
        line_scrubbed = _PRIVATE_KEY_MARKER_RE.sub("[REDACTED]", line_scrubbed)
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
    saw_same_short = False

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
            saw_same_short = False
        elif l_ch == active[0] and l_len >= active[1]:
            if not has_info:
                if close_len > flen and l_ch == ch and l_len >= close_len and active[1] < close_len:
                    return True
                if (
                    saw_inner_closed_bare
                    or (inner_alt is not None and _hits_closed(inner_alt[0], inner_alt[1]))
                ):
                    return True
                if not active[2] and l_len > active[1]:
                    escaped_alts.append((active[0], active[1]))
                if inner_alt is not None:
                    escaped_alts.append((inner_alt[0], inner_alt[1]))
                closed_chars.add(active[0])
                active = None
                inner_alt = None
                saw_inner_closed_bare = False
                saw_same_short = False
            elif not active[2] or rest_non_ws:
                return True
            elif _hits_closed(l_ch, l_len):
                saw_inner_closed_bare = True
        elif l_ch == active[0]:
            if has_info and _hits_closed(l_ch, l_len):
                saw_inner_closed_bare = True
            else:
                saw_same_short = True
        else:
            if has_info and not rest_non_ws and _hits_closed(l_ch, l_len):
                saw_inner_closed_bare = True
            if inner_alt is None:
                inner_alt = (l_ch, l_len, rest_non_ws)
            elif l_ch == inner_alt[0] and l_len >= inner_alt[1] and not has_info:
                if not inner_alt[2] and l_len > inner_alt[1]:
                    escaped_alts.append((inner_alt[0], inner_alt[1]))
                inner_alt = None
            elif _hits_closed(l_ch, l_len) or _hits_closed(inner_alt[0], inner_alt[1]):
                return True
    return active is not None and (
        (not active[2] and _hits_closed(active[0], active[1]))
        or saw_inner_closed_bare
        or (saw_same_short and _hits_closed(active[0], flen))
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


def _mask_valid_fences(text: str, *, stream: bool = False) -> str:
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
            if not _is_safe_top_inline_open_tag(text, cs, ce, t_cf, valid_fences, top_inline, stream=stream):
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


def _format_codex_question_reply(match: re.Match[str], issues=None) -> str:
    fenced = match.group("fenced")
    if fenced is not None:
        return fenced
    inner = (match.group("reply_inner") or "").strip()
    if not inner:
        return ""
    try:
        parsed = json.loads(inner)
    except (ValueError, RecursionError):
        if issues is not None:
            issues.append("masked_message")
        return ""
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
    *,
    stream: bool = False,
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
        close_sp = _find_host_close_span(text, te, t_cf, stream=stream)
        if close_sp is None:
            return True
        pos_chk = close_sp[1]
    return True


def _find_eof_open_fence_start(buf: str, start: int, end: int) -> int | None:
    active: tuple[str, int] | None = None
    active_start = 0
    pos = start
    first_partial = pos > 0 and pos < end and buf[pos - 1] != "\n"
    while pos < end:
        nl = buf.find("\n", pos, end)
        line_end = end if nl < 0 else nl + 1
        if not first_partial:
            parsed = _parse_fence_line(buf[pos : nl if nl >= 0 else end])
            if parsed is not None:
                l_ch, l_len, has_info = parsed
                if active is None:
                    active = (l_ch, l_len)
                    active_start = pos
                elif l_ch == active[0] and l_len >= active[1] and not has_info:
                    active = None
        first_partial = False
        pos = line_end
    return active_start if active is not None else None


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


def _find_host_close_span(
    text: str, host_open_end: int, tag_cf: str, *, stream: bool = False
) -> tuple[int, int] | None:
    if stream:
        eof_fs = _find_eof_open_fence_start(text, host_open_end, len(text))
        if eof_fs is not None:
            text = text[:eof_fs]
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


def _count_unclosed_host_depth(text: str, host_open_end: int, tag_cf: str) -> int:
    closed_fences = _scan_raw_closed_fences(text, host_open_end)
    _, inline_spans = _strip_stolen_crossline_bt(text, host_open_end, len(text), closed_fences, tag_cf)
    depth = 1
    cf_idx = 0
    ic_idx = 0
    pos = host_open_end
    n = len(text)
    while pos < n:
        while cf_idx < len(closed_fences) and closed_fences[cf_idx][1] <= pos:
            cf_idx += 1
        if cf_idx < len(closed_fences) and closed_fences[cf_idx][0] <= pos < closed_fences[cf_idx][1]:
            pos = closed_fences[cf_idx][1]
            continue
        while ic_idx < len(inline_spans) and inline_spans[ic_idx][1] <= pos:
            ic_idx += 1
        if ic_idx < len(inline_spans) and inline_spans[ic_idx][0] <= pos < inline_spans[ic_idx][1]:
            pos = inline_spans[ic_idx][1]
            continue
        next_cf = closed_fences[cf_idx][0] if (cf_idx < len(closed_fences) and closed_fences[cf_idx][0] > pos) else n
        tm = _ANY_TAG_TOKEN_RE.search(text, pos, next_cf)
        if tm is None:
            pos = next_cf
            continue
        ts, te = tm.span()
        while ic_idx < len(inline_spans) and inline_spans[ic_idx][1] <= ts:
            ic_idx += 1
        if ic_idx < len(inline_spans) and inline_spans[ic_idx][0] <= ts < inline_spans[ic_idx][1]:
            pos = inline_spans[ic_idx][0]
            continue
        is_cl, t_name, t_attrs = _unpack_any_tag(tm)
        if t_name == tag_cf:
            if is_cl:
                if depth > 1:
                    depth -= 1
            elif not t_attrs.rstrip().endswith("/"):
                depth += 1
        pos = te
    return max(1, depth)


def _encode_unclosed_host_state(text: str, host_open_end: int, tag_cf: str) -> list[str]:
    active: tuple[str, int, bool] | None = None
    active_start = 0
    pos = host_open_end
    n = len(text)
    first_partial = pos > 0 and pos < n and text[pos - 1] != "\n"
    while pos < n:
        nl = text.find("\n", pos, n)
        line_end = n if nl < 0 else nl + 1
        raw_line = text[pos : nl if nl >= 0 else n]
        if not first_partial:
            parsed = _parse_fence_line(raw_line)
            if parsed is not None:
                l_ch, l_len, has_info = parsed
                if active is None:
                    active = (l_ch, l_len, has_info)
                    active_start = pos
                elif l_ch == active[0] and l_len >= active[1] and not has_info:
                    active = None
        first_partial = False
        pos = line_end
    if active is None:
        return [tag_cf] * _count_unclosed_host_depth(text, host_open_end, tag_cf)
    f_ch, f_len, has_info = active
    state = [tag_cf] * _count_unclosed_host_depth(text[:active_start], host_open_end, tag_cf)
    state.append(f"fence:{f_ch * f_len}:1" if has_info else f"fence:{f_ch * f_len}")
    return state


def _extract_open_fence_state(
    open_tags: list[str] | tuple[str, ...],
) -> tuple[list[str], str, str, int] | None:
    outer_tags: list[str] = []
    for tok in open_tags:
        if not isinstance(tok, str) or not tok:
            continue
        if tok.startswith("fence:"):
            if not outer_tags:
                return None
            parts = tok.split(":")
            f_run = parts[1] if len(parts) >= 2 else ""
            if len(f_run) >= 3 and f_run[0] in ("`", "~") and f_run == f_run[0] * len(f_run):
                return outer_tags, tok, f_run[0], len(f_run)
            return None
        outer_tags.append(tok)
    return None


def _restore_open_tags_prefix(open_tags: list[str] | tuple[str, ...]) -> str:
    restored: list[str] = []
    saw_host = False
    for tok in open_tags:
        if not isinstance(tok, str) or not tok:
            continue
        if tok.startswith("fence:"):
            if not saw_host:
                continue
            parts = tok.split(":")
            f_run = parts[1] if len(parts) >= 2 else ""
            if len(f_run) >= 3 and f_run[0] in ("`", "~") and f_run == f_run[0] * len(f_run):
                restored.append(f"{f_run} x\n" if (len(parts) >= 3 and parts[2] == "1") else f"{f_run}\n")
        else:
            saw_host = True
            restored.append(f"<{tok}>\n")
    return "".join(restored)


def _strip_host_outside_valid_fences_stateful(
    text: str, issues=None, *, stream: bool = False
) -> tuple[str, list[str]]:
    if "<" not in text:
        return text, []
    valid_fences = _scan_valid_fence_spans(text)
    top_inline_spans = _top_single_line_inline_spans(text, valid_fences)
    ic_idx = 0
    ic_len = len(top_inline_spans)
    out: list[str] = []
    unclosed_out: list[str] = []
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
            if _is_safe_top_inline_open_tag(text, cs, ce, t_cf, valid_fences, top_inline_spans, stream=stream):
                pos = end
                continue
        if start > emit_pos:
            out.append(text[emit_pos:start])
        close_span = _find_host_close_span(text, end, t_cf, stream=stream)
        if close_span is None:
            if issues is not None:
                issues.append("masked_message")
            unclosed_out = _encode_unclosed_host_state(text, end, t_cf)
            emit_pos = n
            break
        emit_pos = pos = close_span[1]
    if emit_pos < n:
        out.append(text[emit_pos:])
    return "".join(out), unclosed_out


def _strip_host_outside_valid_fences(text: str, issues=None) -> str:
    return _strip_host_outside_valid_fences_stateful(text, issues, stream=False)[0]


def _clean_impl(
    text: str,
    open_tags: list[str] | tuple[str, ...] = (),
    issues=None,
    *,
    stream: bool = True,
) -> tuple[str, list[str]]:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if not open_tags and text.lstrip().startswith(("# AGENTS.md instructions", "<!-- user-guard:managed:start -->")):
        return "", []
    envelope = text.lstrip().startswith("<USER_REQUEST>") and "</USER_REQUEST>" in text
    if envelope:
        text = text.split("<USER_REQUEST>", 1)[1].rsplit("</USER_REQUEST>", 1)[0]
    eff_open = open_tags
    fence_state = _extract_open_fence_state(open_tags) if open_tags else None
    if fence_state is not None:
        outer_tags, fence_tok, f_ch, f_len = fence_state
        close_end = -1
        pos = 0
        n = len(text)
        while pos < n:
            nl = text.find("\n", pos, n)
            line_end = n if nl < 0 else nl + 1
            parsed = _parse_fence_line(text[pos : nl if nl >= 0 else n])
            if parsed is not None and parsed[0] == f_ch and parsed[1] >= f_len and not parsed[2]:
                close_end = line_end
                break
            pos = line_end
        if close_end < 0:
            if text and issues is not None:
                issues.append("masked_message")
            return "", [*outer_tags, fence_tok]
        text = text[close_end:]
        eff_open = outer_tags
    if eff_open:
        prefix = _restore_open_tags_prefix(eff_open)
        if prefix:
            text = prefix + text
    # 删除会把分散的标签片段拼成新的标签（含暴露出的 <skill> 块）。每次变化均缩短正文。
    pending_open: list[str] = []
    while True:
        nxt = text
        low = nxt.casefold()
        if "<skill" in low:
            nxt = _sub_outside_valid_fences(_FENCED_OR_SKILL_BLOCK_RE, nxt, lambda _m: "")
        if "<send_user_message_question_reply" in low:
            nxt = _sub_outside_valid_fences(
                _FENCED_OR_CODEX_REPLY_RE, nxt, lambda m: _format_codex_question_reply(m, issues)
            )
        nxt, rem_open = _strip_host_outside_valid_fences_stateful(nxt, issues, stream=stream)
        if rem_open:
            pending_open = rem_open
        if nxt == text:
            break
        text = nxt
    if text.lstrip().startswith(("# AGENTS.md instructions", "<!-- user-guard:managed:start -->")):
        return "", pending_open
    unmatched = _METADATA.search(_mask_valid_fences(text, stream=stream))
    if unmatched:
        if not envelope or not text[:unmatched.start()].strip():
            return "", pending_open
        # 在客户端明确标出的用户正文中保留首个未知边界之前的文字。
        text = text[:unmatched.start()] + "[REDACTED]"
        if issues is not None:
            issues.append("masked_message")
    return (text.strip("\n") if text.strip() else ""), pending_open


def clean_stateful(text: str, open_tags: list[str] | tuple[str, ...] = (), issues=None) -> tuple[str, list[str]]:
    return _clean_impl(text, open_tags, issues, stream=True)


def clean(text, issues=None):
    return _clean_impl(text, (), issues, stream=False)[0]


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
    r"""(?<!\\)\\++(["'])((?:[^\\]++|\\++(?!\1))*+)\\++\1\s*:\s*"""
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


def decode_lenient_escape_body(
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


def decode_lenient_json_str(raw_tok: str, *, drop_unknown_bs: bool = False) -> tuple[str, bool]:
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
    return decode_lenient_escape_body(body, quote=quote, drop_unknown_bs=drop_unknown_bs), closed


def _match_hidden_str_words(sv: str, words: tuple[str, ...], is_closed: bool) -> bool:
    return (sv in words) if is_closed else bool(sv and any(w.startswith(sv) for w in words))


def is_hidden_kv(key_cf: str, src: str, start: int = 0) -> bool:
    if key_cf not in _FINISH_POTENTIAL_HIDDEN_KEYS:
        return False
    ns = _FINISH_WS_RE.match(src, start).end()
    if ns >= len(src):
        return False
    ch0 = src[ns]
    if ch0 in ('"', "'"):
        sm = (_FINISH_JSON_STR_VAL_RE if ch0 == '"' else _FINISH_SINGLE_STR_VAL_RE).match(src, ns)
        tok = sm.group(0) if sm is not None else src[ns : ns + 256]
        decoded, is_closed = decode_lenient_json_str(tok, drop_unknown_bs=True)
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


def is_sensitive_or_internal_key(key: str) -> bool:
    return bool(_FIELD.search(key) or key.casefold() in _FINISH_INTERNAL_KEYS)


_FINISH_STR_OVERRIDE_HIDDEN_KEYS = _FINISH_HIDDEN_TRUTHY_KEYS | frozenset({"thought", "visible"})


def check_escaped_fragment_keys(fragment: str) -> str | None:
    saw_redact = False
    for em in _FINISH_ESCAPED_KEY_COLON_RE.finditer(fragment):
        raw_ekey = re.sub(r"\\+u([0-9a-fA-F]{4})", r"\\u\1", em.group(2))
        ekey = decode_lenient_escape_body(raw_ekey, drop_unknown_bs=False)
        enorm = decode_lenient_escape_body(raw_ekey, drop_unknown_bs=True)
        erest = fragment[em.end():].lstrip()
        m_eq = re.match(r"""\\+(["'])""", erest)
        if m_eq is not None:
            q = m_eq.group(1)
            vm = re.match(rf"\\++{q}((?:[^\\]++|\\++(?!{q}))*+)(?:\\++{q}|\Z)", erest)
            inner = vm.group(1) if vm is not None else erest[m_eq.end():]
            inner = re.sub(r"\\+u([0-9a-fA-F]{4})", r"\\u\1", inner)
            closed = bool(vm is not None and re.search(rf"\\+{re.escape(q)}\Z", erest[vm.start():vm.end()]))
            erest_check = f'"{inner}"' if closed else f'"{inner}'
        else:
            erest_check = erest
        if is_hidden_kv(ekey.casefold(), erest_check) or is_hidden_kv(enorm.casefold(), erest_check):
            return "hidden"
        if is_sensitive_or_internal_key(ekey) or is_sensitive_or_internal_key(enorm):
            saw_redact = True
    return "redact" if saw_redact else None


def check_alt_keys_in_gap(gap: str) -> str | None:
    esc_hit = check_escaped_fragment_keys(gap)
    if esc_hit == "hidden":
        return "hidden"
    saw_redact = esc_hit == "redact"
    stripped_gap = _FINISH_JSON_STR_VAL_RE.sub(
        lambda m: '"' + (" " * (len(m.group(0)) - 2)) + '"' if len(m.group(0)) >= 2 else " " * len(m.group(0)),
        gap,
    )
    for am in _FINISH_ALT_KEY_COLON_RE.finditer(stripped_gap):
        if am.group(1) is not None:
            akey = decode_lenient_escape_body(am.group(1), quote="'", drop_unknown_bs=False)
            anorm = decode_lenient_escape_body(am.group(1), quote="'", drop_unknown_bs=True)
        else:
            akey = anorm = am.group(2)
        if is_hidden_kv(akey.casefold(), gap, am.end()) or is_hidden_kv(anorm.casefold(), gap, am.end()):
            return "hidden"
        if is_sensitive_or_internal_key(akey) or is_sensitive_or_internal_key(anorm):
            saw_redact = True
    return "redact" if saw_redact else None


def safe_redact_finish_str(val: str) -> str:
    try:
        return redact(val)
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
        if is_hidden_kv(key_cf, cand, v_pos):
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


def has_hidden_kv_fragment(text: str) -> bool:
    if _scan_cand_hidden_kv_fragment(text):
        return True
    if "\\" not in text:
        return False
    collapsed_u = re.sub(r"\\+u([0-9a-fA-F]{4})", r"\\u\1", text)
    for drop_bs in (False, True):
        cand = decode_lenient_escape_body(collapsed_u, drop_unknown_bs=drop_bs, decode_ctrl=True)
        if cand != text and _scan_cand_hidden_kv_fragment(cand):
            return True
    return False


def has_mismatched_brackets(s: str) -> bool:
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


def is_self_contained_subslice(s: str) -> bool:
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


def scan_json_container_span(s: str, start: int) -> tuple[int, bool]:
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
    return scan_json_container_span(s, start)[0]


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
        parts.append(_MASK)
        pos = me
    if pos < len(src):
        parts.append(src[pos:])
    return "".join(parts)


def _redact_ctrl_fold_strict(s: str) -> str:
    if not _CTRL_FOLD_RE.search(s):
        return redact(s)
    id_map = [(i, i + 1) for i in range(len(s))]
    _, hits = _redacted_body_spans_for_path(s, id_map)
    if hits is None:
        raise ValueError("unsafe_text")
    if not hits:
        return redact(s)
    return redact(_apply_merged_spans(s, hits))


def redact_with_ctrl_fold(s: str) -> str:
    try:
        return _redact_ctrl_fold_strict(s)
    except ValueError:
        return "[REDACTED]"


def scrub_finish_obj(obj):
    if isinstance(obj, list):
        return [scrub_finish_obj(x) for x in obj]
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
            clean[nk] = _MASK if (isinstance(k, str) and _FIELD.search(k)) else scrub_finish_obj(v)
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


def parse_meta_float(tok: str) -> float:
    v = float(tok)
    if v == 0.0 and any(c in "123456789" for c in tok.partition("e")[0].partition("E")[0]):
        return 1e-300
    return v


def _redacted_body_spans_for_path(
    val: str,
    char_spans: list[tuple[int, int]],
) -> tuple[str, list[tuple[int, int]] | None]:
    mask = _MASK
    mask_map: list[tuple[int, int] | None] = [None] * len(mask)

    def _apply_spans(
        cur_s: str,
        cur_map: list[tuple[int, int] | None],
        spans: list[tuple[int, int]],
        out_hits: list[tuple[int, int]],
    ) -> tuple[str, list[tuple[int, int] | None]]:
        if not spans:
            return cur_s, cur_map
        s_parts: list[str] = []
        m_parts: list[tuple[int, int] | None] = []
        pos = 0
        changed = False
        for rs, re_ in spans:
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

    def _apply_re(
        cur_s: str,
        cur_map: list[tuple[int, int] | None],
        pat: re.Pattern[str],
        span_fn,
        out_hits: list[tuple[int, int]],
    ) -> tuple[str, list[tuple[int, int] | None]]:
        spans = [sp for m in pat.finditer(cur_s) if (sp := span_fn(m)) is not None]
        return _apply_spans(cur_s, cur_map, spans, out_hits)

    def _run_pass(
        cur_s: str,
        cur_map: list[tuple[int, int] | None],
        out_hits: list[tuple[int, int]],
    ) -> tuple[str, list[tuple[int, int] | None]] | None:
        cur_s, cur_map = _apply_re(cur_s, cur_map, PRIVATE_KEY_RE, lambda m: m.span(), out_hits)
        if _PRIVATE_KEY_MARKER_RE.search(cur_s) or "\x00" in cur_s:
            return None
        try:
            cur_s.encode("utf8")
        except UnicodeEncodeError:
            return None
        cur_s, cur_map = _apply_spans(
            cur_s,
            cur_map,
            [sp for sp in _iter_link_spans(cur_s) if _is_sensitive_url(cur_s[sp[0]:sp[1]])],
            out_hits,
        )
        cur_s, cur_map = _apply_re(cur_s, cur_map, _AUTH_BEARER_RE, lambda m: (m.end(1), m.end()), out_hits)
        cur_s, cur_map = _apply_re(cur_s, cur_map, _TOKEN_SECRET_RE, lambda m: m.span(), out_hits)
        cur_s, cur_map = _apply_re(cur_s, cur_map, _CLI_FLAG_SECRET_RE, lambda m: m.span(), out_hits)
        cur_s, cur_map = _apply_re(cur_s, cur_map, _ENV_KV_SECRET_RE, lambda m: (m.end(1), m.end()), out_hits)
        for pat in (_HOME_QUOTED_SPACE, _HOME, _LOCATION, _EMAIL, _UUID):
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


def redact_lenient_finish_val(raw_tok: str, decoded_val: str, is_closed: bool, val_clean: bool) -> str:
    red_cur = redact_with_ctrl_fold(decoded_val)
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
    return redact_with_ctrl_fold("".join(out_parts))
