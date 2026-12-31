# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""CommonMark 代码块与跨行链接结构扫描及课题四节活档案前提边界核验模块。"""

from __future__ import annotations

import datetime
import os
import re
import stat
import sys
import unicodedata
from pathlib import Path
from typing import Any
from urllib.parse import unquote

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

_ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]")
_ORIG_PATH_EXISTS = Path.exists
_HTTP_URI_RE = re.compile(r"https?://[^\s<>()\"'`，。；：！？、）》】]+", re.I)
_ANCHOR_MATH_EXTREMUM_GUARD_RE = re.compile(
    r"极(?:小极大|大极小)(?:值(?:原理|定理|点|问题)?|原理|定理|点|问题|准则|对偶|不等式)?|"
    r"极(?:小|大)(?:值(?:原理|定理|点|问题)?|原理|定理|化|似然|后验|熵|作用量|多项式|曲面|"
    r"(?:左|右|双边|真|素|主|正则)*理想|(?:正规|阿贝尔|真|平凡)*子群|子环|子域|子模|子空间|子代数|子集|子图|"
    r"元(?:素)?|点|条件|性|前提|充分|模型|链|反链|团|独立集|匹配|生成树|森林|滤子|紧集|开集|闭集|"
    r"连通(?:子集|分支|分量)|不动点|存在区间|解(?:支)?|轨线|核|覆盖|零化子|生成(?:集|元))"
)
_ANCHOR_BANNED_TERMS: tuple[str, ...] = (
    "守卫",
    "唯一真源",
    "兜底",
    "护栏",
    "抓手",
    "闭环",
    "全绿",
    "落盘",
    "防套娃",
    "防串味",
    "硬契约",
    "配置漂移",
    "受管围栏",
    "薄入口",
    "幂等静默注入",
    "对称一等主控",
    "五层同构底座",
    "动静提纯镜像",
)
_BANNED_DEGREE_MODIFIERS: tuple[str, ...] = (
    "足够小",
    "很大",
    "极小",
    "极大",
    "低速",
    "高速",
    "极快",
    "近似地",
    "显然",
    "天然",
    "本质上",
)


def _normalize_scan_text(text: str) -> str:
    return unicodedata.normalize("NFC", _ZERO_WIDTH_RE.sub("", text or ""))


# 课题基准文件 (.cae/project_anchors.md) 规范常量（单源复用 L0 core）
ANCHOR_RECOVERY_MAX_CHARS = 2048
REQUIRED_ANCHOR_HEADINGS: tuple[str, ...] = core.REQUIRED_ANCHOR_HEADINGS
LEGACY_ANCHOR_HEADINGS: tuple[str, ...] = core.LEGACY_ANCHOR_HEADINGS
_STACKED_PATCH_HEADING_RE = re.compile(
    r"(?:补充更新|临时补丁|追加说明|增量补充|后续补丁|热修说明|补丁记录|增量追加|临时追加)"
)
_ANCHOR_TZ_DATETIME_RE = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.(\d{1,6}))?(Z|([+-])(\d{2}):(\d{2}))$"
)
_ANCHOR_CODE_EXT = (
    r"(?:py|c|cc|cpp|h|hpp|f90|f|jl|m|rs|go|js|jsx|ts|tsx|sh|ps1|lean|toml|yaml|yml|json|jsonl|cmake|md|txt)"
)
_ANCHOR_SEC1_LINE_CITE_RE = re.compile(
    rf"(?:[A-Za-z0-9_\u4e00-\u9fff./-]+\.{_ANCHOR_CODE_EXT}(?:#L\d+(?:-L?\d+)?|:\d+(?:-\d+)?|\(\d+\)|::[A-Za-z_][A-Za-z0-9_]*|"
    rf"\s*第\s*\d+\s*行|\s+lines?\s+\d+)|#L\d+(?:-L?\d+)?(?![A-Za-z0-9_])|(?:^|[\s（(：，])第\s*\d+\s*行)",
    re.I,
)
_ANCHOR_SEC1_IMPL_PATH_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:"
    r"(?:[A-Za-z0-9_\u4e00-\u9fff.*?-]+/)+[A-Za-z0-9_\u4e00-\u9fff.*?-]+\.(?:py|c|cc|cpp|h|hpp|f90|f|jl|m|rs|go|js|jsx|ts|tsx|sh|ps1)|"
    r"[A-Za-z0-9_\u4e00-\u9fff.*?-]+\.(?:py|cc|cpp|hpp|f90|jl|rs|go|js|jsx|ts|tsx|sh|ps1)"
    r")(?![A-Za-z0-9_])",
    re.I,
)
_ANCHOR_SEC1_CLI_RE = re.compile(
    r"(?:^|[\s`('\"：:；;，,。！？!?（])(?:"
    r"(?:python(?:3(?:\.\d+)?)?|pytest|git|cmake|make|bash|pwsh|powershell|mpirun|srun|uv|pip|cargo)\s+[-\w./\\]+|"
    r"\.[\\/][A-Za-z0-9_.-]+(?:\s+--?[A-Za-z0-9_-]+(?:=[^\s`'\"]+)?|\.(?:ps1|sh)))",
    re.I,
)
_ANCHOR_SEC1_VAGUE_DERIV_RE = re.compile(
    r"(?:定性跨尺度极限自动导出|低速极限自动导出|连续极限自动闭合|由母方程推出|直接推出不可压缩|自动导出|自动闭合|"
    r"临时步长|临时阈值|临时放宽|硬编码阈值|权宜补丁)"
)
_ANCHOR_SEC1_CONCRETE_CARRIER_RE = re.compile(
    r"(?:上位|核心|通用|抽象|公理|模型|所有|全部)[^。；！？\n，,]{0,14}(?:载体|类型|域)[^。；！？\n，,]{0,10}(?:Int|Bool|Nat|整数|布尔值?|自然数)"
)
_ANCHOR_SEC1_CARRIER_NEGATION_RE = re.compile(
    r"(?:不(?:限定|预设|固定|绑定|锁死|设为|取为|作为|采用|选用|限于|局限于|依赖|假定|假设|指定|等同|取|为|是|用|设|限|把|将)|"
    r"并非|非但|未(?:限定|预设|固定|绑定|设为|取为|将|把)|无须|无需|切勿|严禁|禁止|拒绝|排除|避免|不得|"
    r"不可(?:取|设|限|将|把|定|绑)|不能(?:取|设|限|将|把|定|绑)|独立于|脱离)"
)
_ID_CHAR = core._ID_CHAR


def _compile_batch_boundary_re(token_pat: str, flags: int = 0) -> re.Pattern[str]:
    return re.compile(
        rf"(?<!{_ID_CHAR}|#)(?<!{_ID_CHAR}\.){token_pat}(?!{_ID_CHAR}|\.{_ID_CHAR})",
        flags,
    )


_ANCHOR_RETIRED_BATCH_RE = _compile_batch_boundary_re(
    r"(?:BATCH|RUN|EXP|TRIAL)[-_][A-Za-z0-9_-]{2,}",
    re.I,
)
_ANCHOR_VOLATILE_PROSE_RE = re.compile(
    r"(?:\b\d+\s*(?:个|条|项|组|套|次)?\s*(?:单测|单元测试|测试用例|用例|断言|assertions?|unit\s*tests?|tests?|checks?)(?:通过|失败|pass(?:ed)?|fail(?:ed)?)?|"
    r"(?:单测|单元测试|测试用例|测试数|用例数|通过数|失败数|测试总数|测试条目|断言(?:数|条数|总数)?|tests?|assertions?)\s*(?:为|[:：=共约有])?\s*\d+(?![0-9])(?!\s*(?:维|阶|相|重|层|节|步))|"
    r"(?:单测|单元测试|测试用例|测试|用例|断言)\s*(?:通过|失败|完成|执行|覆盖)\s*(?:为|[:：=共约有])?\s*\d+(?![0-9])(?!\s*(?:维|阶|相|重|层|节|步))|"
    r"(?:当前|目前|共|累计)\s*(?:完成|通过|执行|运行|新增|包含)?\s*\d+\s*(?:个|条|项|组|套|次)?\s*(?:单测|单元测试|测试用例|测试|断言|用例|通过|失败)|"
    r"(?:通过率|覆盖率)\s*(?:为|[:：=])?\s*\d+(?:\.\d+)?%|"
    r"(?:加速比|提速|加速)\s*(?:为|达|约|[:：=])?\s*\d+(?:\.\d+)?\s*(?:倍|x|X|\u00d7)|"
    r"(?:耗时|运行时间)\s*(?:为|约|[:：=])?\s*\d+(?:\.\d+)?\s*(?:秒|分钟|小时|ms|s|min)|"
    r"\d+\s*/\s*\d+\s*(?:通过|pass(?:ed)?|单测|单元测试|测试|断言)|"
    r"(?:全部通过|零失败|0\s*failed))",
    re.I,
)
_ANCHOR_VOLATILE_TABLE_KEY_RE = re.compile(
    r"(?:单测|单元测试|测试数|测试用例|用例数|断言|通过数|失败数|覆盖率|通过率|加速比|耗时|assertions?|unit\s*tests?|tests?|passed|failed|speedup)",
    re.I,
)
_ANCHOR_NUMERIC_CELL_RE = re.compile(
    r"^\s*\d+(?:\.\d+)?(?:\s*/\s*\d+|%|\s*(?:个|条|项|组|套|倍|x|X|\u00d7|秒|s|ms))?\s*$"
)
_ANCHOR_PLACEHOLDER_TOKEN_RE = re.compile(
    r"(?:\b(?:TODO|FIXME|TBD|XXX)\b|\?\?\?|待补(?:充)?|待填(?:写)?|"
    r"<(?:[A-Z][A-Z0-9_:-]{1,30}|YYYY-MM-DD[^>]{0,20}|[^<>\s/]{0,16}(?:填|替换|路径|批次|日期|说明|课题|链接|名称|时间|待)[^<>]{0,16})>)"
)
_ANCHOR_LOCAL_ABS_PATH_RE = re.compile(
    r"(?:(?<![A-Za-z])[A-Za-z]:[/\\]|\\\\[A-Za-z0-9._-]+\\|"
    r"(?<![A-Za-z0-9_./-])/(?:home|Users|mnt/[a-z]|tmp|opt|var|etc|root|data|srv|proc|sys|dev|usr|bin|lib|Volumes)/|"
    r"(?<![A-Za-z0-9_./-])/[A-Za-z][A-Za-z0-9_.-]*/[A-Za-z0-9_.-]+|"
    r"~/|%LOCALAPPDATA%|file://)",
    re.I,
)


def _parse_tz_iso_timestamp(raw: str) -> tuple[bool, str]:
    val = raw.strip()
    if not val:
        return False, "empty"
    m = _ANCHOR_TZ_DATETIME_RE.match(val)
    if not m:
        return False, "requires_tz_aware_iso8601"
    year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
    hour, minute = int(m.group(4)), int(m.group(5))
    sec = int(m.group(6)) if m.group(6) is not None else 0
    if year < 2000 or year > 2090:
        return False, "placeholder_year"
    if m.group(8) != "Z":
        tz_h, tz_m = int(m.group(10)), int(m.group(11))
        if tz_h > 14 or tz_m > 59 or (tz_h == 14 and tz_m != 0):
            return False, "invalid_timezone_offset"
    try:
        datetime.datetime(year, month, day, hour, minute, sec)
    except ValueError:
        return False, "invalid_calendar_datetime"
    return True, "tz_datetime"


def _mask_inline_code_spans(text: str) -> str:
    out: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        if text[i] == "\\" and i + 1 < n:
            out.append(text[i : i + 2])
            i += 2
        elif text[i] == "`":
            j = i
            while j < n and text[j] == "`":
                j += 1
            k = j - i
            close_pos = -1
            p = j
            while p < n:
                if text[p] == "\n" and p + 1 < n and (
                    text[p + 1] == "\n" or (text[p + 1] == "\r" and p + 2 < n and text[p + 2] == "\n")
                ):
                    break
                if text[p] == "`":
                    q = p
                    while q < n and text[q] == "`":
                        q += 1
                    if q - p == k:
                        close_pos = q
                        break
                    p = q
                else:
                    p += 1
            if close_pos >= 0:
                for ch in text[i:close_pos]:
                    out.append(ch if ch in ("\n", "\r") else " ")
                i = close_pos
            else:
                out.append(text[i:j])
                i = j
        else:
            out.append(text[i])
            i += 1
    return "".join(out)


def _strip_md_emphasis(cell: str) -> str:
    preserved = re.sub(r"(?<=[A-Za-z0-9])_(?=[A-Za-z0-9])", "\x00", cell)
    return re.sub(r"[*_`~]+", "", preserved).replace("\x00", "_").strip()


def _norm_ref_label(label: str) -> str:
    return re.sub(r"\s+", " ", label.strip()).lower()


_parse_yaml_scalar = core._parse_frontmatter_scalar
_is_exact_na_frontmatter_scalar = core._is_exact_na_frontmatter_scalar
_split_gfm_table_cells = core._split_gfm_cells


def _is_gfm_sep_row(cells: list[str]) -> bool:
    if len(cells) == 1:
        return bool(re.fullmatch(r":?-{2,}:?", cells[0]))
    return core._is_gfm_delimiter_row(cells)


def _scan_markdown_lines(lines: list[str], start_lineno: int) -> tuple[list[dict[str, Any]], bool]:
    return core._scan_commonmark_body_lines(lines, start_lineno)


_CONTAINER_LIST_TOKEN_RE = re.compile(r"(?:[-*+]|\d{1,9}[.)])(?=[ \t]+)")


def _match_existing_containers(
    line: str,
    stack: list[tuple[Any, ...]],
) -> tuple[list[tuple[Any, ...]], int, int, int]:
    pos, col, base_col = 0, 0, 0
    n = len(line)
    matched_stack: list[tuple[Any, ...]] = []
    for entry in stack:
        if entry[0] == "quote":
            p_ws, c_ws = core._advance_ws_cols(line, pos, col)
            if c_ws - base_col <= 3 and p_ws < n and line[p_ws] == ">":
                matched_stack.append(entry)
                pos, col = p_ws + 1, c_ws + 1
                if pos < n and line[pos] == " ":
                    pos += 1
                    col += 1
                    base_col = col
                elif pos < n and line[pos] == "\t":
                    tab_end = col + (4 - (col % 4))
                    base_col = col + 1
                    pos += 1
                    col = tab_end
                else:
                    base_col = col
            else:
                break
        else:
            req_indent = int(entry[1])
            item_lineno = int(entry[2])
            had_content = bool(entry[3])
            p_ws, c_ws = core._advance_ws_cols(line, pos, col)
            if c_ws - base_col >= req_indent and line[p_ws:].strip():
                cur_p, cur_c = pos, col
                while cur_p < n and cur_c - base_col < req_indent:
                    if line[cur_p] == " ":
                        cur_c += 1
                        cur_p += 1
                    elif line[cur_p] == "\t":
                        nxt_c = cur_c + (4 - (cur_c % 4))
                        if nxt_c - base_col <= req_indent:
                            cur_c = nxt_c
                            cur_p += 1
                        else:
                            break
                    else:
                        break
                matched_stack.append(("list", req_indent, item_lineno, True))
                pos, col = cur_p, cur_c
                base_col = base_col + req_indent
            elif not line[p_ws:].strip() and had_content:
                matched_stack.append(("list", req_indent, item_lineno, True))
                pos, col = p_ws, c_ws
                base_col = col
            else:
                break
    return matched_stack, pos, col, base_col


def _push_new_containers(
    line: str,
    lineno: int,
    matched_stack: list[tuple[Any, ...]],
    pos: int,
    col: int,
    base_col: int,
    *,
    for_fence_open: bool = False,
) -> tuple[int, int, int]:
    n = len(line)
    while True:
        p_ws, c_ws = core._advance_ws_cols(line, pos, col)
        if c_ws - base_col > 3 or p_ws >= n:
            break
        if line[p_ws] == ">":
            matched_stack.append(("quote",))
            pos, col = p_ws + 1, c_ws + 1
            if pos < n and line[pos] == " ":
                pos += 1
                col += 1
                base_col = col
            elif pos < n and line[pos] == "\t":
                tab_end = col + (4 - (col % 4))
                base_col = col + 1
                pos += 1
                col = tab_end
            else:
                base_col = col
            continue
        m_lm = _CONTAINER_LIST_TOKEN_RE.match(line, p_ws)
        if m_lm:
            m_end_col = c_ws + (m_lm.end() - p_ws)
            next_p, next_c = core._advance_ws_cols(line, m_lm.end(), m_end_col)
            ws_cols = next_c - m_end_col
            if next_p >= n or ws_cols > 4:
                if for_fence_open:
                    break
                req = (m_end_col - base_col) + 1
                if m_lm.end() < n and line[m_lm.end()] == " ":
                    pos = m_lm.end() + 1
                    col = m_end_col + 1
                    base_col = col
                elif m_lm.end() < n and line[m_lm.end()] == "\t":
                    tab_end = m_end_col + (4 - (m_end_col % 4))
                    base_col = m_end_col + 1
                    pos = m_lm.end() + 1
                    col = tab_end
                else:
                    pos, col = m_lm.end(), m_end_col
                    base_col = col
            else:
                req = next_c - base_col
                pos, col = next_p, next_c
                base_col = col
            matched_stack.append(("list", req, lineno, for_fence_open))
            continue
        break
    return pos, col, base_col


def _compute_container_strips(
    scanned: list[dict[str, Any]],
    line_texts: list[str] | None = None,
) -> list[tuple[tuple[Any, ...], str, int]]:
    stack: list[tuple[Any, ...]] = []
    out: list[tuple[tuple[Any, ...], str, int]] = []
    was_in_fence = False
    fence_quote = False
    for idx, rec in enumerate(scanned):
        line = str(rec["visible"]) if line_texts is None else line_texts[idx]
        if rec["in_indented_code"]:
            was_in_fence = False
            stack, _, _, _ = _match_existing_containers(str(rec["raw"]), stack)
            out.append(((), line, 0))
            continue
        if rec["in_fence"]:
            if was_in_fence and fence_quote and not rec.get("in_quote"):
                was_in_fence = False
            if rec.get("is_fence_delim") and not was_in_fence:
                raw_ln = str(rec["raw"])
                matched_stack, pos, col, base_col = _match_existing_containers(raw_ln, stack)
                _push_new_containers(raw_ln, int(rec["lineno"]), matched_stack, pos, col, base_col, for_fence_open=True)
                stack = [(("list", e[1], e[2], True) if e[0] == "list" else e) for e in matched_stack]
                was_in_fence = True
                fence_quote = bool(rec.get("in_quote"))
            elif rec.get("is_fence_delim"):
                was_in_fence = False
            out.append(((), line, 0))
            continue
        was_in_fence = False
        matched_stack, pos, col, base_col = _match_existing_containers(line, stack)
        pos, col, base_col = _push_new_containers(line, int(rec["lineno"]), matched_stack, pos, col, base_col)
        p_rem, c_rem = core._advance_ws_cols(line, pos, col)
        if line[p_rem:].strip():
            matched_stack = [
                (("list", e[1], e[2], True) if e[0] == "list" else e)
                for e in matched_stack
            ]
        rem_spaces = max(0, c_rem - base_col)
        stripped = (" " * rem_spaces) + line[p_rem:]
        col_off = p_rem - rem_spaces
        stack = matched_stack
        sig = tuple((("list", e[1], e[2]) if e[0] == "list" else e) for e in stack)
        out.append((sig, stripped, col_off))
    return out


_URI_SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
_HTML_ANCHOR_TAG_RE = re.compile(r"<(?:a(?:\s[^<>]*)?|/a)>", re.I)
_AUTOLINK_URI_RE = re.compile(r"<([A-Za-z][A-Za-z0-9+.-]{0,31}:[^<>\s]+)>")
_AUTOLINK_EMAIL_RE = re.compile(
    r"<([A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*)>"
)


def _parse_inline_dest_and_title(
    text: str,
    paren_open_idx: int,
    limit: int | None = None,
) -> tuple[str, int, bool] | None:
    n = len(text) if limit is None else min(limit, len(text))
    if paren_open_idx >= n or text[paren_open_idx] != "(":
        return None
    p = paren_open_idx + 1
    has_leading_ws = p < n and text[p] in " \t\r\n"
    while p < n and text[p] in " \t\r\n":
        if text[p] == "\n" and p + 1 < n and text[p + 1] == "\n":
            return None
        p += 1
    if p < n and text[p] == ")":
        return "", p + 1, has_leading_ws
    if p >= n:
        return None

    dest = ""
    if text[p] == "<":
        q = p + 1
        chars: list[str] = []
        while q < n:
            ch = text[q]
            if ch == "\\" and q + 1 < n and text[q + 1] in "<>\\":
                chars.append(text[q + 1])
                q += 2
                continue
            if ch == ">":
                raw_inner = "".join(chars)
                if raw_inner[:1] in (" ", "\t"):
                    has_leading_ws = True
                dest = raw_inner.strip()
                p = q + 1
                break
            if ch in ("\n", "<"):
                return None
            chars.append(ch)
            q += 1
        else:
            return None
    else:
        q = p
        depth = 0
        chars = []
        while q < n:
            ch = text[q]
            if ch == "\\" and q + 1 < n and text[q + 1] in "()\\":
                chars.append(text[q + 1])
                q += 2
                continue
            if ch in " \t\r\n":
                break
            if ch == "(":
                depth += 1
                chars.append(ch)
                q += 1
            elif ch == ")":
                if depth == 0:
                    break
                depth -= 1
                chars.append(ch)
                q += 1
            else:
                chars.append(ch)
                q += 1
        if depth != 0 or not chars:
            return None
        dest = "".join(chars).strip()
        p = q

    ws_start = p
    while p < n and text[p] in " \t\r\n":
        if text[p] == "\n" and p + 1 < n and text[p + 1] == "\n":
            return None
        p += 1
    if p < n and text[p] == ")":
        return dest, p + 1, has_leading_ws
    if p == ws_start or p >= n:
        return None

    opener = text[p]
    if opener in ('"', "'"):
        p += 1
        while p < n:
            if text[p] == "\\" and p + 1 < n:
                p += 2
                continue
            if text[p] == "\n" and p + 1 < n and text[p + 1] == "\n":
                return None
            if text[p] == opener:
                p += 1
                break
            p += 1
        else:
            return None
    elif opener == "(":
        p += 1
        tdepth = 1
        while p < n and tdepth > 0:
            if text[p] == "\\" and p + 1 < n:
                p += 2
                continue
            if text[p] == "\n" and p + 1 < n and text[p + 1] == "\n":
                return None
            if text[p] == "(":
                tdepth += 1
            elif text[p] == ")":
                tdepth -= 1
            p += 1
        if tdepth != 0:
            return None
    else:
        return None

    while p < n and text[p] in " \t\r\n":
        if text[p] == "\n" and p + 1 < n and text[p + 1] == "\n":
            return None
        p += 1
    if p < n and text[p] == ")":
        return dest, p + 1, has_leading_ws
    return None


def _extract_markdown_links_from_chunk(
    chunk_recs: list[dict[str, Any]],
    ref_defs: dict[str, str],
    ref_def_linenos: set[int],
    *,
    prose_by_line: dict[int, str] | None = None,
) -> tuple[list[tuple[int, str, str]], str]:
    if not chunk_recs:
        return [], ""
    chunk_linenos = [int(r["lineno"]) for r in chunk_recs]
    orig_lines = [str(r["visible"]) for r in chunk_recs]
    cleaned_lines = [
        (" " * len(ln)) if lineno in ref_def_linenos else ln
        for ln, lineno in zip(orig_lines, chunk_linenos)
    ]
    chunk_text = "\n".join(cleaned_lines)
    scan_text = _mask_inline_code_spans(chunk_text)

    found: list[tuple[int, str, str]] = []
    remove_spans: list[tuple[int, int]] = []

    def _lineno_at(offset: int) -> int:
        return chunk_linenos[chunk_text.count("\n", 0, offset)]

    def _scan_range(seg_start: int, seg_end: int) -> None:
        i = seg_start
        while i < seg_end:
            ch = scan_text[i]
            if ch == "\\" and i + 1 < seg_end:
                i += 2
                continue
            if ch == "<":
                if m_tag := _HTML_ANCHOR_TAG_RE.match(scan_text, i, seg_end):
                    remove_spans.append((i, m_tag.end()))
                    i = m_tag.end()
                    continue
                if m_uri := _AUTOLINK_URI_RE.match(scan_text, i, seg_end):
                    found.append((_lineno_at(i), m_uri.group(1), "autolink"))
                    remove_spans.extend(((i, i + 1), (m_uri.end() - 1, m_uri.end())))
                    i = m_uri.end()
                    continue
                if m_mail := _AUTOLINK_EMAIL_RE.match(scan_text, i, seg_end):
                    found.append((_lineno_at(i), f"mailto:{m_mail.group(1)}", "autolink"))
                    remove_spans.extend(((i, i + 1), (m_mail.end() - 1, m_mail.end())))
                    i = m_mail.end()
                    continue
                i += 1
                continue

            is_bang = ch == "!" and i + 1 < seg_end and scan_text[i + 1] == "["
            b_open = (i + 1) if is_bang else i
            if scan_text[b_open] != "[":
                i += 1
                continue

            j = b_open + 1
            bdepth = 1
            valid_label = True
            while j < seg_end and bdepth > 0:
                if scan_text[j] == "\\" and j + 1 < seg_end:
                    j += 2
                    continue
                if scan_text[j] == "\n" and j + 1 < seg_end and scan_text[j + 1] == "\n":
                    valid_label = False
                    break
                if scan_text[j] == "[":
                    bdepth += 1
                elif scan_text[j] == "]":
                    bdepth -= 1
                    if bdepth == 0:
                        break
                    if j + 1 < seg_end and scan_text[j + 1] == "(":
                        if (in_d := _parse_inline_dest_and_title(scan_text, j + 1, seg_end)) is not None:
                            j = in_d[1]
                            continue
                j += 1
            if not valid_label or bdepth != 0 or j >= seg_end:
                i += 1
                continue

            label_text = scan_text[b_open + 1 : j]
            raw_label = chunk_text[b_open + 1 : j]
            lineno = _lineno_at(i)

            if j + 1 < seg_end and scan_text[j + 1] == "(":
                parsed = _parse_inline_dest_and_title(scan_text, j + 1, seg_end)
                if parsed is not None:
                    dest, close_after, has_leading_ws = parsed
                    remove_spans.extend(((i, b_open + 1), (j, close_after)))
                    if "[" in label_text or "<" in label_text:
                        _scan_range(b_open + 1, j)
                    if dest:
                        found.append((lineno, dest, "inline_leading_ws" if has_leading_ws else "inline"))
                    i = close_after
                    continue

            if j + 1 < seg_end and scan_text[j + 1] == "[":
                k = j + 2
                ref_ok = True
                while k < seg_end:
                    if scan_text[k] == "\\" and k + 1 < seg_end:
                        k += 2
                        continue
                    if scan_text[k] == "[":
                        ref_ok = False
                        break
                    if scan_text[k] == "\n" and k + 1 < seg_end and scan_text[k + 1] == "\n":
                        ref_ok = False
                        break
                    if scan_text[k] == "]":
                        break
                    k += 1
                if ref_ok and k < seg_end and scan_text[k] == "]":
                    ref_key = _norm_ref_label(chunk_text[j + 2 : k]) or _norm_ref_label(raw_label)
                    if ref_key and ref_key in ref_defs:
                        remove_spans.extend(((i, b_open + 1), (j, k + 1)))
                        if "[" in label_text or "<" in label_text:
                            _scan_range(b_open + 1, j)
                        found.append((lineno, ref_defs[ref_key], "reference"))
                        i = k + 1
                        continue
                    i += 1
                    continue

            shortcut_key = _norm_ref_label(raw_label)
            if shortcut_key and shortcut_key in ref_defs:
                remove_spans.extend(((i, b_open + 1), (j, j + 1)))
                if "[" in label_text or "<" in label_text:
                    _scan_range(b_open + 1, j)
                found.append((lineno, ref_defs[shortcut_key], "shortcut_reference"))
                i = j + 1
                continue

            i += 1

    _scan_range(0, len(scan_text))
    prose_chars = list(chunk_text)
    for rs, re_idx in remove_spans:
        for pos in range(rs, re_idx):
            prose_chars[pos] = ""
    if prose_by_line is not None:
        off = 0
        head_ln = chunk_linenos[0]
        acc: list[str] = []
        for idx_l, cln in enumerate(cleaned_lines):
            end_off = off + len(cln)
            acc.append("".join(prose_chars[off:end_off]))
            if idx_l + 1 < len(cleaned_lines):
                if prose_chars[end_off] == "\n":
                    prose_by_line[head_ln] = _HTTP_URI_RE.sub("", "".join(acc))
                    head_ln = chunk_linenos[idx_l + 1]
                    acc = []
                else:
                    prose_by_line[chunk_linenos[idx_l + 1]] = ""
                off = end_off + 1
        prose_by_line[head_ln] = _HTTP_URI_RE.sub("", "".join(acc))
    prose_no_dest = _HTTP_URI_RE.sub("", "".join(prose_chars))
    return found, prose_no_dest


def _unwrap_md_links_to_text(text: str, ref_defs: dict[str, str]) -> str:
    if "[" not in text and "<" not in text:
        return text
    scan_text = _mask_inline_code_spans(text)
    n = len(scan_text)
    out: list[str] = []
    i = 0
    while i < n:
        ch = scan_text[i]
        if ch == "\\" and i + 1 < n:
            out.append(text[i : i + 2])
            i += 2
            continue
        if ch == "<":
            if m_tag := _HTML_ANCHOR_TAG_RE.match(scan_text, i):
                i = m_tag.end()
                continue
            out.append(text[i])
            i += 1
            continue
        is_bang = ch == "!" and i + 1 < n and scan_text[i + 1] == "["
        b_open = (i + 1) if is_bang else i
        if scan_text[b_open] != "[":
            out.append(text[i])
            i += 1
            continue
        j = b_open + 1
        bdepth = 1
        valid_label = True
        while j < n and bdepth > 0:
            if scan_text[j] == "\\" and j + 1 < n:
                j += 2
                continue
            if scan_text[j] == "\n" and j + 1 < n and scan_text[j + 1] == "\n":
                valid_label = False
                break
            if scan_text[j] == "[":
                bdepth += 1
            elif scan_text[j] == "]":
                bdepth -= 1
                if bdepth == 0:
                    break
                if j + 1 < n and scan_text[j + 1] == "(":
                    if (in_d := _parse_inline_dest_and_title(scan_text, j + 1, n)) is not None:
                        j = in_d[1]
                        continue
            j += 1
        if not valid_label or bdepth != 0 or j >= n:
            out.append(text[i])
            i += 1
            continue
        raw_label = text[b_open + 1 : j]
        if j + 1 < n and scan_text[j + 1] == "(":
            parsed = _parse_inline_dest_and_title(scan_text, j + 1)
            if parsed is not None:
                out.append(_unwrap_md_links_to_text(raw_label, ref_defs))
                i = parsed[1]
                continue
        if j + 1 < n and scan_text[j + 1] == "[":
            k = j + 2
            ref_ok = True
            while k < n:
                if scan_text[k] == "\\" and k + 1 < n:
                    k += 2
                    continue
                if scan_text[k] == "[" or (scan_text[k] == "\n" and k + 1 < n and scan_text[k + 1] == "\n"):
                    ref_ok = False
                    break
                if scan_text[k] == "]":
                    break
                k += 1
            if ref_ok and k < n and scan_text[k] == "]":
                ref_key = _norm_ref_label(text[j + 2 : k]) or _norm_ref_label(raw_label)
                if ref_key and ref_key in ref_defs:
                    out.append(_unwrap_md_links_to_text(raw_label, ref_defs))
                    i = k + 1
                    continue
                out.append(text[i])
                i += 1
                continue
        shortcut_key = _norm_ref_label(raw_label)
        if shortcut_key and shortcut_key in ref_defs:
            out.append(_unwrap_md_links_to_text(raw_label, ref_defs))
            i = j + 1
            continue
        out.append(text[i])
        i += 1
    return "".join(out)


def _clean_table_cell_text(cell: str, ref_defs: dict[str, str]) -> str:
    return _strip_md_emphasis(_unwrap_md_links_to_text(cell, ref_defs))


def _collect_angle_link_delim_cols(scanned: list[dict[str, Any]]) -> dict[int, set[int]]:
    if not scanned:
        return {}
    delim_cols: dict[int, set[int]] = {}
    masked_lines: list[str] = []
    in_comment = False
    for idx, rec in enumerate(scanned):
        raw_line = str(rec["raw"])
        if rec["in_fence"] or rec["in_indented_code"]:
            masked_lines.append(" " * len(raw_line))
            continue
        chars = list(raw_line)
        pos = 0
        n = len(raw_line)
        while pos < n:
            if in_comment:
                end_c = raw_line.find("-->", pos)
                if end_c < 0:
                    for c_i in range(pos, n):
                        chars[c_i] = " "
                    pos = n
                else:
                    for c_i in range(pos, end_c + 3):
                        chars[c_i] = " "
                    in_comment = False
                    pos = end_c + 3
            else:
                bt_pos = raw_line.find("`", pos)
                while bt_pos >= 0 and core._has_odd_backslashes(raw_line, bt_pos):
                    bt_pos = raw_line.find("`", bt_pos + 1)
                start_c = raw_line.find("<!--", pos)
                if bt_pos >= 0 and (start_c < 0 or bt_pos < start_c):
                    bt_end = bt_pos
                    while bt_end < n and raw_line[bt_end] == "`":
                        bt_end += 1
                    pos = bt_end
                elif start_c < 0:
                    break
                else:
                    in_comment = True
                    end_c = raw_line.find("-->", start_c + 4)
                    if end_c < 0:
                        for c_i in range(start_c, n):
                            chars[c_i] = " "
                        pos = n
                    else:
                        for c_i in range(start_c, end_c + 3):
                            chars[c_i] = " "
                        in_comment = False
                        pos = end_c + 3
        masked_lines.append("".join(chars))

    ref_title_pat = r"(?:\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*'|\((?:\\.|[^)\\\n])*\))"
    ref_single_re = re.compile(
        rf"^ {{0,3}}\[(?:\\.|[^\[\]\\])+\]:\s*(<)[^<>\n]+(>)(?:\s+{ref_title_pat})?\s*$"
    )
    ref_head_only_re = re.compile(r"^ {0,3}\[(?:\\.|[^\[\]\\])+\]:\s*$")
    ref_dest_angle_re = re.compile(
        rf"^\s*(<)[^<>\n]+(>)(?:\s+{ref_title_pat})?\s*$"
    )

    def _mark(lineno: int, col_a: int, col_b: int) -> None:
        bucket = delim_cols.setdefault(lineno, set())
        bucket.add(col_a)
        bucket.add(col_b)

    container_masked = _compute_container_strips(scanned, masked_lines)

    idx = 0
    while idx < len(scanned):
        rec = scanned[idx]
        if not rec["in_fence"] and not rec["in_indented_code"]:
            c_sig, mln, col_off = container_masked[idx]
            m_s = ref_single_re.match(mln)
            if m_s:
                _mark(int(rec["lineno"]), col_off + m_s.start(1), col_off + m_s.start(2))
                idx += 1
                continue
            if ref_head_only_re.match(mln) and idx + 1 < len(scanned):
                nxt = scanned[idx + 1]
                if not nxt["in_fence"] and not nxt["in_indented_code"]:
                    n_sig, n_mln, n_off = container_masked[idx + 1]
                    if n_sig == c_sig:
                        m_d = ref_dest_angle_re.match(n_mln)
                        if m_d:
                            _mark(int(nxt["lineno"]), n_off + m_d.start(1), n_off + m_d.start(2))
                            idx += 2
                            continue
        idx += 1

    def _scan_inline_chunk(c_indices: list[int]) -> None:
        if not c_indices:
            return
        c_raw = "\n".join(masked_lines[k] for k in c_indices)
        c_scan = _mask_inline_code_spans(c_raw)
        line_starts: list[tuple[int, int]] = []
        off = 0
        for k in c_indices:
            line_starts.append((off, int(scanned[k]["lineno"])))
            off += len(masked_lines[k]) + 1

        def _pos_to_ln_col(pos: int) -> tuple[int, int]:
            row_idx = c_raw.count("\n", 0, pos)
            start_off, ln = line_starts[row_idx]
            return ln, pos - start_off

        n = len(c_scan)
        p_i = 0
        while p_i < n:
            if c_scan[p_i] == "\\" and p_i + 1 < n:
                p_i += 2
                continue
            if c_scan[p_i] != "[":
                p_i += 1
                continue
            j = p_i + 1
            bdepth = 1
            ok_lbl = True
            while j < n and bdepth > 0:
                if c_scan[j] == "\\" and j + 1 < n:
                    j += 2
                    continue
                if c_scan[j] == "\n" and j + 1 < n and c_scan[j + 1] == "\n":
                    ok_lbl = False
                    break
                if c_scan[j] == "[":
                    bdepth += 1
                elif c_scan[j] == "]":
                    bdepth -= 1
                    if bdepth == 0:
                        break
                j += 1
            if not ok_lbl or bdepth != 0 or j >= n:
                p_i += 1
                continue
            if j + 1 < n and c_scan[j + 1] == "(":
                parsed = _parse_inline_dest_and_title(c_scan, j + 1)
                if parsed is not None:
                    p = j + 2
                    while p < n and c_scan[p] in " \t\r\n":
                        p += 1
                    if p < n and c_scan[p] == "<":
                        q = p + 1
                        while q < n:
                            if c_scan[q] == "\\" and q + 1 < n and c_scan[q + 1] in "<>\\":
                                q += 2
                                continue
                            if c_scan[q] == ">":
                                ln_o, col_o = _pos_to_ln_col(p)
                                ln_c, col_c = _pos_to_ln_col(q)
                                delim_cols.setdefault(ln_o, set()).add(col_o)
                                delim_cols.setdefault(ln_c, set()).add(col_c)
                                break
                            q += 1
                    p_i = parsed[1]
                    continue
            p_i += 1

    cur_indices: list[int] = []
    for k, rec in enumerate(scanned):
        if rec["in_fence"] or rec["in_indented_code"]:
            _scan_inline_chunk(cur_indices)
            cur_indices = []
        else:
            cur_indices.append(k)
    _scan_inline_chunk(cur_indices)
    return delim_cols


def _fallback_parse_project_anchors(text: str) -> dict[str, Any]:
    """当 L0 core.parse_project_anchors 尚未合入时的兼容结构化解析回退。"""
    norm = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = norm.split("\n")
    meta: dict[str, str] = {}
    body_idx = 0
    if lines and lines[0].strip() == "---":
        for idx in range(1, len(lines)):
            if lines[idx].strip() == "---":
                for fm_line in lines[1:idx]:
                    s = fm_line.strip()
                    if s and not s.startswith("#") and ":" in s:
                        k, v = s.split(":", 1)
                        ok_s, sv = _parse_yaml_scalar(v)
                        if ok_s:
                            meta[k.strip()] = sv
                body_idx = idx + 1
                break
    scanned, unclosed = _scan_markdown_lines(lines[body_idx:], body_idx + 1)
    headings = [
        ph[1]
        for rec in scanned
        if not rec["in_fence"] and not rec["in_indented_code"] and not rec["in_quote"]
        for ph in (core.extract_atx_heading(rec["visible"]),)
        if ph is not None and ph[0] == 2
    ]
    return {"valid": not unclosed, "unclosed_fence": unclosed, "metadata": meta, "headings": headings}


def parse_project_anchors_compat(text: str) -> Any:
    """优先调用 core.parse_project_anchors，确保并行开发与合入后单源一致。"""
    core_fn = getattr(core, "parse_project_anchors", None)
    if callable(core_fn):
        return core_fn(text)
    return _fallback_parse_project_anchors(text)


def audit_project_anchors(
    anchors_path: Path,
    repo_root: Path | None = None,
) -> dict[str, Any]:
    """核验课题层活档案 (.cae/project_anchors.md) 的路径边界、元数据、四节结构、上下位隔离与单源指针。"""
    try:
        anchors_path = core.strip_win_extended_drive(Path(anchors_path).expanduser())
    except (OSError, RuntimeError):
        anchors_path = Path(anchors_path)
    violations: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    if anchors_path.is_symlink() or not core.is_safe_local_path(anchors_path):
        return {
            "ok": False,
            "file": str(anchors_path),
            "repo_root": str(repo_root) if repo_root else "",
            "metadata": {},
            "sections": [],
            "checked_links": [],
            "violation_count": 1,
            "violations": [{"code": "ANCHOR_FILE_IS_SYMLINK", "path": str(anchors_path)}],
            "warnings": [],
        }

    if not anchors_path.exists():
        return {
            "ok": False,
            "file": str(anchors_path),
            "repo_root": str(repo_root) if repo_root else "",
            "metadata": {},
            "sections": [],
            "checked_links": [],
            "violation_count": 1,
            "violations": [{"code": "ANCHOR_FILE_NOT_FOUND", "path": str(anchors_path)}],
            "warnings": [],
        }
    if not anchors_path.is_file():
        return {
            "ok": False,
            "file": str(anchors_path),
            "repo_root": str(repo_root) if repo_root else "",
            "metadata": {},
            "sections": [],
            "checked_links": [],
            "violation_count": 1,
            "violations": [{"code": "ANCHOR_NOT_REGULAR_FILE", "path": str(anchors_path)}],
            "warnings": [],
        }

    logical_abs = anchors_path.absolute()
    if repo_root is not None:
        try:
            raw_repo = core.strip_win_extended_drive(Path(repo_root).expanduser())
        except (OSError, RuntimeError):
            raw_repo = Path(repo_root)
        if not core.is_safe_local_path(raw_repo):
            return {
                "ok": False,
                "file": str(anchors_path),
                "repo_root": str(raw_repo),
                "metadata": {},
                "sections": [],
                "checked_links": [],
                "violation_count": 1,
                "violations": [{
                    "code": "ANCHOR_FILE_OUTSIDE_REPO_ROOT",
                    "path": str(anchors_path),
                    "repo_root": str(raw_repo),
                }],
                "warnings": [],
            }
        root_bound = core.strip_win_extended_drive(raw_repo.resolve())
    elif logical_abs.parent == logical_abs.parent.parent / ".cae":
        root_bound = core.strip_win_extended_drive(logical_abs.parent.parent.resolve())
    else:
        root_bound = core.strip_win_extended_drive(logical_abs.parent.resolve())

    resolved_anchors = core.strip_win_extended_drive(anchors_path.resolve())
    if not resolved_anchors.is_relative_to(root_bound):
        return {
            "ok": False,
            "file": str(anchors_path),
            "repo_root": str(root_bound),
            "metadata": {},
            "sections": [],
            "checked_links": [],
            "violation_count": 1,
            "violations": [{
                "code": "ANCHOR_FILE_OUTSIDE_REPO_ROOT",
                "path": str(anchors_path),
                "repo_root": str(root_bound),
            }],
            "warnings": [],
        }

    try:
        raw_bytes = core.read_bounded_bytes(anchors_path, 256 * 1024)
    except (ValueError, OSError) as exc:
        return {
            "ok": False,
            "file": str(anchors_path),
            "repo_root": str(root_bound),
            "metadata": {},
            "sections": [],
            "checked_links": [],
            "violation_count": 1,
            "violations": [{
                "code": "ANCHOR_FILE_READ_FAILED",
                "path": str(anchors_path),
                "detail": str(exc),
            }],
            "warnings": [],
        }
    if b"\x00" in raw_bytes:
        violations.append({"code": "ANCHOR_CONTAINS_NUL_BYTE"})
    try:
        raw_text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError:
        raw_text = raw_bytes.decode("utf-8-sig", errors="replace")
        violations.append({"code": "ANCHOR_INVALID_UTF8"})

    if raw_text.startswith("\ufeff"):
        warnings.append({"code": "ANCHOR_UTF8_BOM_WARNING"})
        raw_text = raw_text.lstrip("\ufeff")

    norm_text = raw_text.replace("\r\n", "\n").replace("\r", "\n")
    parsed_compat = parse_project_anchors_compat(norm_text)
    compat_valid_false = isinstance(parsed_compat, dict) and parsed_compat.get("valid") is False
    compat_unclosed_fence = isinstance(parsed_compat, dict) and parsed_compat.get("unclosed_fence") is True
    all_lines = norm_text.split("\n")

    allowed_meta_keys = frozenset({"active_batch_id", "last_reorganized_at"})
    metadata: dict[str, str] = {}
    meta_key_counts: dict[str, int] = {}
    body_start_idx = 0
    if not all_lines or all_lines[0].strip() != "---":
        violations.append({"code": "ANCHOR_MISSING_FRONTMATTER", "line": 1})
    else:
        close_idx = -1
        for i in range(1, len(all_lines)):
            if all_lines[i].strip() == "---":
                close_idx = i
                break
        if close_idx < 0:
            violations.append({"code": "ANCHOR_UNCLOSED_FRONTMATTER", "line": 1})
        else:
            fm_errors: list[dict[str, Any]] = []
            for i in range(1, close_idx):
                ln = all_lines[i].strip()
                if not ln or ln.startswith("#"):
                    continue
                m_kv = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\s*:\s*(.*)$", ln)
                if not m_kv:
                    fm_errors.append({"code": "ANCHOR_INVALID_FRONTMATTER_LINE", "line": i + 1, "text": ln[:80]})
                    continue
                k, raw_v = m_kv.group(1), m_kv.group(2)
                if k not in allowed_meta_keys:
                    fm_errors.append({"code": "ANCHOR_UNKNOWN_METADATA_KEY", "key": k, "line": i + 1})
                    continue
                meta_key_counts[k] = meta_key_counts.get(k, 0) + 1
                if meta_key_counts[k] > 1:
                    fm_errors.append({"code": "ANCHOR_DUPLICATE_METADATA_KEY", "key": k, "line": i + 1})
                ok_sc, scalar_val = _parse_yaml_scalar(raw_v)
                if not ok_sc:
                    fm_errors.append({"code": "ANCHOR_INVALID_METADATA_VALUE", "key": k, "line": i + 1, "value": raw_v.strip()})
                else:
                    metadata[k] = scalar_val
            for fm_err in fm_errors:
                if (
                    fm_err.get("code") == "ANCHOR_INVALID_METADATA_VALUE"
                    and fm_err.get("key") == "active_batch_id"
                    and _is_exact_na_frontmatter_scalar(fm_err.get("value"))
                    and not any(
                        e.get("code") == "ANCHOR_DUPLICATE_METADATA_KEY" and e.get("key") == "active_batch_id"
                        for e in fm_errors
                    )
                ):
                    metadata["active_batch_id"] = "N/A"
                    continue
                violations.append(fm_err)
            body_start_idx = close_idx + 1

    scanned, unclosed_fence = _scan_markdown_lines(all_lines[body_start_idx:], body_start_idx + 1)
    if unclosed_fence or compat_unclosed_fence:
        violations.append({"code": "ANCHOR_UNCLOSED_CODE_FENCE", "line": scanned[-1]["lineno"] if scanned else len(all_lines)})

    ref_defs: dict[str, str] = {}
    ref_def_lines: list[tuple[int, str, str]] = []
    ref_def_linenos: set[int] = set()
    ref_label_pat = r"((?:\\.|[^\[\]\\])+)"
    ref_title_pat = r"(?:\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*'|\((?:\\.|[^)\\\n])*\))"
    ref_def_re = re.compile(
        rf"^ {{0,3}}\[{ref_label_pat}\]:\s*(?:<([^>\n]+)>|(\S+))(?:\s+{ref_title_pat})?\s*$"
    )
    ref_def_no_title_re = re.compile(rf"^ {{0,3}}\[{ref_label_pat}\]:\s*(?:<([^>\n]+)>|(\S+))\s*$")
    ref_def_title_only_re = re.compile(rf"^\s*{ref_title_pat}\s*$")
    ref_def_head_re = re.compile(rf"^ {{0,3}}\[{ref_label_pat}\]:\s*$")
    ref_def_dest_re = re.compile(rf"^\s*(?:<([^>\n]+)>|(\S+))(?:\s+{ref_title_pat})?\s*$")
    ref_def_dest_no_title_re = re.compile(r"^\s*(?:<([^>\n]+)>|(\S+))\s*$")

    container_vis = _compute_container_strips(scanned)

    def _consume_optional_title_line(base_sig: tuple[Any, ...], next_idx: int) -> int:
        if next_idx < len(scanned):
            nxt_t = scanned[next_idx]
            if not nxt_t["in_fence"] and not nxt_t["in_indented_code"]:
                t_sig, t_vis, _ = container_vis[next_idx]
                if t_sig == base_sig and ref_def_title_only_re.match(t_vis):
                    ref_def_linenos.add(int(nxt_t["lineno"]))
                    return 1
        return 0

    s_i = 0
    while s_i < len(scanned):
        rec = scanned[s_i]
        if rec["in_fence"] or rec["in_indented_code"]:
            s_i += 1
            continue
        c_sig, u_vis, _ = container_vis[s_i]
        m_rd = ref_def_re.match(u_vis)
        if m_rd:
            rkey = _norm_ref_label(m_rd.group(1))
            rtarget = (m_rd.group(2) or m_rd.group(3) or "").strip()
            if rkey and rkey not in ref_defs:
                ref_defs[rkey] = rtarget
            ref_def_lines.append((rec["lineno"], rkey, rtarget))
            ref_def_linenos.add(int(rec["lineno"]))
            extra = _consume_optional_title_line(c_sig, s_i + 1) if ref_def_no_title_re.match(u_vis) else 0
            s_i += 1 + extra
            continue
        m_rh = ref_def_head_re.match(u_vis)
        if m_rh and s_i + 1 < len(scanned):
            nxt = scanned[s_i + 1]
            if not nxt["in_fence"] and not nxt["in_indented_code"]:
                nxt_sig, nxt_vis, _ = container_vis[s_i + 1]
                if nxt_sig == c_sig:
                    m_dest = ref_def_dest_re.match(nxt_vis)
                    if m_dest:
                        rkey = _norm_ref_label(m_rh.group(1))
                        rtarget = (m_dest.group(1) or m_dest.group(2) or "").strip()
                        if rkey and rkey not in ref_defs:
                            ref_defs[rkey] = rtarget
                        ref_def_lines.append((rec["lineno"], rkey, rtarget))
                        ref_def_linenos.add(int(rec["lineno"]))
                        ref_def_linenos.add(int(nxt["lineno"]))
                        extra = (
                            _consume_optional_title_line(c_sig, s_i + 2)
                            if ref_def_dest_no_title_re.match(nxt_vis)
                            else 0
                        )
                        s_i += 2 + extra
                        continue
        s_i += 1

    h1_lines: list[int] = []
    h2_entries: list[tuple[int, int, str]] = []
    meta_redecl_re = re.compile(r"^(?:[-*]\s*)?(?:`?)(active_batch_id|last_reorganized_at)(?:`?)\s*[:：]\s*(.*)$")
    preamble_lines: list[tuple[int, str]] = []

    for s_idx, rec in enumerate(scanned):
        if rec["in_fence"] or rec["in_indented_code"] or rec["in_quote"]:
            continue
        vis = rec["visible"]
        stripped = vis.strip()
        lineno = rec["lineno"]
        if not stripped:
            continue

        parsed_h = core.extract_atx_heading(vis)
        if parsed_h is not None:
            level, htext = parsed_h
            if level == 1:
                h1_lines.append(lineno)
            elif level == 2:
                h2_entries.append((s_idx, lineno, htext))
            if level >= 2 and _STACKED_PATCH_HEADING_RE.search(htext):
                violations.append({"code": "ANCHOR_STACKED_PATCH_HEADING", "line": lineno, "text": htext[:80]})
            continue

        if re.match(r"^\*\*[^*]+\*\*\s*$", stripped) and _STACKED_PATCH_HEADING_RE.search(stripped):
            violations.append({"code": "ANCHOR_STACKED_PATCH_HEADING", "line": lineno, "text": stripped[:80]})

        m_meta = meta_redecl_re.match(stripped)
        if m_meta:
            violations.append({"code": "ANCHOR_METADATA_OUTSIDE_FRONTMATTER", "key": m_meta.group(1), "line": lineno})
            continue

        if not h2_entries and int(lineno) not in ref_def_linenos:
            preamble_lines.append((lineno, stripped))

    if len(h1_lines) > 1:
        violations.append({"code": "ANCHOR_MULTIPLE_H1_TITLES", "lines": h1_lines})
    if h1_lines and h2_entries:
        first_h2_ln = h2_entries[0][1]
        late_h1 = [ln for ln in h1_lines if ln > first_h2_ln]
        if late_h1:
            violations.append({"code": "ANCHOR_H1_AFTER_H2", "lines": late_h1, "first_h2_line": first_h2_ln})
    if preamble_lines:
        violations.append({
            "code": "ANCHOR_PREAMBLE_PROSE",
            "line": preamble_lines[0][0],
            "text": preamble_lines[0][1][:80],
        })

    for req_key in ("active_batch_id", "last_reorganized_at"):
        if req_key not in metadata:
            if not any(v.get("code") == "ANCHOR_INVALID_METADATA_VALUE" and v.get("key") == req_key for v in violations):
                violations.append({"code": "ANCHOR_MISSING_METADATA", "key": req_key})
    if "last_reorganized_at" in metadata:
        ok_dt, dt_reason = _parse_tz_iso_timestamp(metadata["last_reorganized_at"])
        if not ok_dt:
            violations.append({
                "code": "ANCHOR_INVALID_METADATA_VALUE",
                "key": "last_reorganized_at",
                "value": metadata["last_reorganized_at"],
                "reason": dt_reason,
            })

    found_headings = [h for _, _, h in h2_entries]
    found_tuple = tuple(found_headings)
    if found_tuple == REQUIRED_ANCHOR_HEADINGS:
        active_headings = REQUIRED_ANCHOR_HEADINGS
    elif found_tuple == LEGACY_ANCHOR_HEADINGS:
        active_headings = LEGACY_ANCHOR_HEADINGS
    else:
        active_headings = REQUIRED_ANCHOR_HEADINGS
        violations.append({
            "code": "ANCHOR_SECTION_STRUCTURE_INVALID",
            "expected": list(REQUIRED_ANCHOR_HEADINGS),
            "legacy_expected": list(LEGACY_ANCHOR_HEADINGS),
            "found": found_headings,
        })

    section_recs: dict[str, list[dict[str, Any]]] = {}
    for idx_h, (start_sidx, _, heading) in enumerate(h2_entries):
        end_sidx = h2_entries[idx_h + 1][0] if idx_h + 1 < len(h2_entries) else len(scanned)
        if heading not in section_recs:
            section_recs[heading] = scanned[start_sidx + 1 : end_sidx]

    def _resolve_slot_heading(slot_idx: int) -> str:
        cand = active_headings[slot_idx]
        if cand in section_recs:
            return cand
        alt = (
            LEGACY_ANCHOR_HEADINGS[slot_idx]
            if cand == REQUIRED_ANCHOR_HEADINGS[slot_idx]
            else REQUIRED_ANCHOR_HEADINGS[slot_idx]
        )
        return alt if alt in section_recs else cand

    for slot_idx in range(4):
        slot_h = _resolve_slot_heading(slot_idx)
        if slot_h in section_recs:
            has_visible_content = any(
                (r["in_fence"] and not r["is_fence_delim"] and r["raw"].strip())
                or (r["in_indented_code"] and r["raw"].strip())
                or (
                    not r["in_fence"]
                    and not r["in_indented_code"]
                    and re.sub(r"^(?:\s*>)+", "", str(r["visible"])).strip()
                )
                for r in section_recs[slot_h]
                if r["lineno"] not in ref_def_linenos
            )
            if not has_visible_content:
                violations.append({"code": "ANCHOR_EMPTY_SECTION", "section": slot_h})

    sec1_name = _resolve_slot_heading(0)
    if sec1_name in section_recs:
        sec1_seen_cites: set[tuple[int, str]] = set()
        refs, _ = _extract_markdown_links_from_chunk(
            [r for r in section_recs[sec1_name] if not r["in_fence"] and not r["in_indented_code"]],
            ref_defs, ref_def_linenos,
        )
        for lineno, dest, _kind in refs:
            local = _HTTP_URI_RE.sub("", _normalize_scan_text(unquote(dest)))
            cite = _ANCHOR_SEC1_LINE_CITE_RE.search(local) or _ANCHOR_SEC1_IMPL_PATH_RE.search(local)
            if cite and (lineno, cite.group(0)) not in sec1_seen_cites:
                sec1_seen_cites.add((lineno, cite.group(0)))
                violations.append({"code": "ANCHOR_SEC1_CODE_LINE_CITATION", "line": lineno, "match": cite.group(0)})
        was_in_fence = False
        for rec in section_recs[sec1_name]:
            lineno = rec["lineno"]
            if rec["in_fence"]:
                if rec["is_fence_delim"]:
                    if not was_in_fence:
                        violations.append({"code": "ANCHOR_SEC1_CLI_COMMAND", "line": lineno, "detail": "fenced_code_in_sec1"})
                        was_in_fence = True
                    else:
                        was_in_fence = False
                continue
            was_in_fence = False
            if rec["in_indented_code"]:
                violations.append({"code": "ANCHOR_SEC1_CLI_COMMAND", "line": lineno, "detail": "indented_code_in_sec1"})
                continue
            clean_ln = _normalize_scan_text(rec["visible"])
            if not clean_ln.strip():
                continue
            clean_no_http = _HTTP_URI_RE.sub("", clean_ln)
            m_lc = _ANCHOR_SEC1_LINE_CITE_RE.search(clean_no_http)
            if m_lc and (lineno, m_lc.group(0)) not in sec1_seen_cites:
                sec1_seen_cites.add((lineno, m_lc.group(0)))
                violations.append({"code": "ANCHOR_SEC1_CODE_LINE_CITATION", "line": lineno, "match": m_lc.group(0)})
            clean_for_impl = (
                _ANCHOR_SEC1_LINE_CITE_RE.sub(lambda m: " " * len(m.group(0)), clean_no_http)
                if m_lc
                else clean_no_http
            )
            m_impl = _ANCHOR_SEC1_IMPL_PATH_RE.search(clean_for_impl)
            if m_impl and (lineno, m_impl.group(0)) not in sec1_seen_cites:
                sec1_seen_cites.add((lineno, m_impl.group(0)))
                violations.append({"code": "ANCHOR_SEC1_CODE_LINE_CITATION", "line": lineno, "match": m_impl.group(0)})
            m_cli = _ANCHOR_SEC1_CLI_RE.search(clean_no_http)
            if m_cli:
                violations.append({"code": "ANCHOR_SEC1_CLI_COMMAND", "line": lineno, "match": m_cli.group(0).strip()})
            for clause in re.split(r"[。；！？\n，,]", clean_no_http):
                m_cc = _ANCHOR_SEC1_CONCRETE_CARRIER_RE.search(clause)
                if m_cc:
                    prefix_ctx = clause[max(0, m_cc.start() - 12) : m_cc.start()]
                    if not _ANCHOR_SEC1_CARRIER_NEGATION_RE.search(prefix_ctx + m_cc.group(0)):
                        violations.append({"code": "ANCHOR_SEC1_CONCRETE_CARRIER", "line": lineno, "match": m_cc.group(0)})
                        break
            m_vd = _ANCHOR_SEC1_VAGUE_DERIV_RE.search(clean_no_http)
            if m_vd:
                violations.append({"code": "ANCHOR_SEC1_VAGUE_DERIVATION", "line": lineno, "term": m_vd.group(0)})
            clean_deg = _ANCHOR_MATH_EXTREMUM_GUARD_RE.sub(" ", clean_no_http)
            for term in _BANNED_DEGREE_MODIFIERS:
                if term in clean_deg:
                    violations.append({"code": "ANCHOR_SEC1_VAGUE_DERIVATION", "line": lineno, "term": term})

    sec2_name = _resolve_slot_heading(1)
    checked_links: list[str] = []
    valid_file_links: list[str] = []

    def _validate_sec2_link(lineno: int, raw_target: str, *, count_as_pointer: bool = True) -> None:
        if raw_target.lower().startswith(("http://", "https://", "mailto:")):
            return
        path_no_frag = raw_target.split("#", 1)[0].split("?", 1)[0]
        decoded_rel = unquote(path_no_frag)
        second_dec = unquote(decoded_rel)
        low_raw = raw_target.lower()
        low_dec = decoded_rel.lower()
        has_ctrl = any(ord(ch) < 32 or ord(ch) == 127 for ch in decoded_rel + raw_target)
        has_double_enc_traversal = (
            "%2e%2e" in low_dec
            or "%2e%2e" in second_dec.lower()
            or second_dec.startswith(("/", "\\", "~"))
            or (
                second_dec != decoded_rel
                and Path(second_dec).parts.count("..") > Path(decoded_rel).parts.count("..")
            )
        )

        if (
            low_raw.startswith(("file://", "conversation://", "//", "\\\\"))
            or low_dec.startswith(("file:", "//", "\\\\"))
            or decoded_rel.startswith(("/", "\\", "~", "%"))
            or _URI_SCHEME_RE.match(raw_target)
            or _URI_SCHEME_RE.match(decoded_rel)
            or has_ctrl
            or has_double_enc_traversal
        ):
            violations.append({"code": "ANCHOR_SEC2_NON_RELATIVE_LINK", "line": lineno, "target": raw_target})
            return

        if not decoded_rel:
            return

        has_trailing_dir_or_dot = re.split(r"[/\\]", decoded_rel)[-1] in ("", ".", "..")
        raw_segs = re.split(r"[/\\]+", decoded_rel)
        for seg in raw_segs:
            if not seg or seg in (".", ".."):
                continue
            stem = seg.rstrip(". ").split(".", 1)[0].rstrip(". ").upper()
            if ":" in seg or seg.endswith((".", " ")) or stem in core._WIN_RESERVED_DEVICE_NAMES:
                violations.append({"code": "ANCHOR_SEC2_UNSAFE_LINK_PATH", "line": lineno, "target": raw_target})
                return

        cur_step = resolved_anchors.parent
        for seg in raw_segs:
            if not seg or seg == ".":
                continue
            if seg == "..":
                cur_step = cur_step.parent
            else:
                cur_step = cur_step / seg
            if cur_step.is_relative_to(root_bound) and core.is_reparse_or_link(cur_step):
                violations.append({"code": "ANCHOR_SEC2_UNSAFE_LINK_TARGET", "line": lineno, "target": raw_target})
                return

        if not cur_step.is_relative_to(root_bound):
            violations.append({
                "code": "ANCHOR_SEC2_LINK_ESCAPES_ROOT",
                "line": lineno,
                "target": raw_target,
                "repo_root": str(root_bound),
            })
            return

        try:
            resolved_target = core.strip_win_extended_drive(core.win_fs_path(cur_step).resolve())
        except OSError:
            violations.append({"code": "ANCHOR_SEC2_BROKEN_LINK", "line": lineno, "target": raw_target})
            return

        if not resolved_target.is_relative_to(root_bound):
            violations.append({
                "code": "ANCHOR_SEC2_LINK_ESCAPES_ROOT",
                "line": lineno,
                "target": raw_target,
                "repo_root": str(root_bound),
            })
            return

        if count_as_pointer:
            checked_links.append(raw_target)
        if not resolved_target.exists():
            violations.append({"code": "ANCHOR_SEC2_BROKEN_LINK", "line": lineno, "target": raw_target})
            return
        fs_target = core.win_fs_path(resolved_target)
        try:
            st_tgt: os.stat_result | None = fs_target.lstat()
        except FileNotFoundError:
            if Path.exists is _ORIG_PATH_EXISTS:
                violations.append({"code": "ANCHOR_SEC2_BROKEN_LINK", "line": lineno, "target": raw_target})
                return
            st_tgt = None
        except OSError:
            violations.append({"code": "ANCHOR_SEC2_UNSAFE_LINK_TARGET", "line": lineno, "target": raw_target})
            return
        if st_tgt is not None and (stat.S_ISLNK(st_tgt.st_mode) or core.is_reparse_or_link(resolved_target)):
            violations.append({"code": "ANCHOR_SEC2_UNSAFE_LINK_TARGET", "line": lineno, "target": raw_target})
        elif (
            has_trailing_dir_or_dot
            or not resolved_target.is_file()
            or (
                st_tgt is not None
                and not core._valid_regular_nlink(
                    st_tgt, allow_zero_nlink=core._is_cloud_sync_path(resolved_target)
                )
            )
        ):
            violations.append({"code": "ANCHOR_SEC2_LINK_NOT_FILE", "line": lineno, "target": raw_target})
        elif count_as_pointer:
            valid_file_links.append(raw_target)

    def _extract_section_links_and_prose(
        recs: list[dict[str, Any]],
    ) -> tuple[list[tuple[int, str, str]], dict[int, str], str]:
        links_out: list[tuple[int, str, str]] = []
        prose_by_line: dict[int, str] = {}
        stripped_chunks: list[str] = []
        cur_chunk: list[dict[str, Any]] = []
        for r in recs:
            if r["in_fence"] or r["in_indented_code"]:
                if cur_chunk:
                    c_links, c_prose = _extract_markdown_links_from_chunk(
                        cur_chunk, ref_defs, ref_def_linenos, prose_by_line=prose_by_line
                    )
                    links_out.extend(c_links)
                    stripped_chunks.append(core._strip_paired_inline_md(c_prose))
                    cur_chunk = []
            else:
                cur_chunk.append(r)
        if cur_chunk:
            c_links, c_prose = _extract_markdown_links_from_chunk(
                cur_chunk, ref_defs, ref_def_linenos, prose_by_line=prose_by_line
            )
            links_out.extend(c_links)
            stripped_chunks.append(core._strip_paired_inline_md(c_prose))
        return links_out, prose_by_line, "\n".join(stripped_chunks)

    sec2_lineno_set = {r["lineno"] for r in section_recs.get(sec2_name, [])}
    sec2_link_targets: list[str] = []
    if sec2_name in section_recs:
        sec2_recs = section_recs[sec2_name]
        sec2_extracted_links, sec2_prose_by_line, sec2_visible_prose = _extract_section_links_and_prose(sec2_recs)
        for lk_ln, lk_target, lk_kind in sec2_extracted_links:
            sec2_link_targets.append(lk_target)
            _validate_sec2_link(lk_ln, lk_target, count_as_pointer=(lk_kind != "inline_leading_ws"))

        for def_ln, _rkey, rtarget in ref_def_lines:
            if def_ln in sec2_lineno_set:
                sec2_link_targets.append(rtarget)
        active_batch = metadata.get("active_batch_id", "")
        if active_batch and active_batch.strip().upper() != "N/A":
            batch_pat = _compile_batch_boundary_re(re.escape(active_batch))
            if not batch_pat.search(sec2_visible_prose):
                violations.append({"code": "ANCHOR_BATCH_ID_NOT_IN_SEC2", "active_batch_id": active_batch})

        table_header_cols: list[str] = []
        in_table = False
        skip_sep_idx = -1
        for rec_idx, rec in enumerate(sec2_recs):
            if rec["in_fence"] or rec["in_indented_code"]:
                in_table = False
                table_header_cols = []
                continue
            lineno = rec["lineno"]
            vis = rec["visible"]
            st = vis.strip()

            prose_ln = sec2_prose_by_line.get(int(lineno), vis)
            norm_ln = re.sub(r"(?<![A-Za-z0-9_])#[A-Za-z0-9_.-]+", " ", _normalize_scan_text(prose_ln))
            unwrapped_ln = re.sub(
                r"(?<![A-Za-z0-9_])#[A-Za-z0-9_.-]+",
                " ",
                _normalize_scan_text(_HTTP_URI_RE.sub("", _unwrap_md_links_to_text(prose_ln, ref_defs))),
            ) if int(lineno) not in ref_def_linenos else norm_ln
            m_vol = (
                _ANCHOR_VOLATILE_PROSE_RE.search(norm_ln)
                or _ANCHOR_VOLATILE_PROSE_RE.search(_strip_md_emphasis(norm_ln))
                or _ANCHOR_VOLATILE_PROSE_RE.search(unwrapped_ln)
                or _ANCHOR_VOLATILE_PROSE_RE.search(_strip_md_emphasis(unwrapped_ln))
            )
            if m_vol:
                violations.append({"code": "ANCHOR_SEC2_VOLATILE_COUNT", "line": lineno, "match": m_vol.group(0)})

            if "|" in st and not st.startswith(">"):
                cells = _split_gfm_table_cells(st)
                if not in_table:
                    if cells and rec_idx + 1 < len(sec2_recs):
                        nxt_rec = sec2_recs[rec_idx + 1]
                        if not nxt_rec["in_fence"] and not nxt_rec["in_indented_code"]:
                            nxt_st = nxt_rec["visible"].strip()
                            if "|" in nxt_st and not nxt_st.startswith(">"):
                                sep_cells = _split_gfm_table_cells(nxt_st)
                                if len(sep_cells) == len(cells) and _is_gfm_sep_row(sep_cells):
                                    table_header_cols = cells
                                    in_table = True
                                    skip_sep_idx = rec_idx + 1
                else:
                    if rec_idx == skip_sep_idx:
                        continue
                    if cells:
                        if _is_gfm_sep_row(cells):
                            continue
                        for c_idx, cell_val in enumerate(cells):
                            hdr = _clean_table_cell_text(table_header_cols[c_idx], ref_defs) if c_idx < len(table_header_cols) else ""
                            clean_cell = _clean_table_cell_text(cell_val, ref_defs)
                            if hdr and _ANCHOR_VOLATILE_TABLE_KEY_RE.search(hdr) and _ANCHOR_NUMERIC_CELL_RE.match(clean_cell):
                                violations.append({
                                    "code": "ANCHOR_SEC2_VOLATILE_COUNT",
                                    "line": lineno,
                                    "match": f"{hdr}: {clean_cell}",
                                })
                        c0 = _clean_table_cell_text(cells[0], ref_defs)
                        c1 = _clean_table_cell_text(cells[1], ref_defs) if len(cells) > 1 else ""
                        if _ANCHOR_VOLATILE_TABLE_KEY_RE.search(c0) and _ANCHOR_NUMERIC_CELL_RE.match(c1):
                            violations.append({
                                "code": "ANCHOR_SEC2_VOLATILE_COUNT",
                                "line": lineno,
                                "match": f"{c0}: {c1}",
                            })
                    else:
                        in_table = False
                        table_header_cols = []
            else:
                in_table = False
                table_header_cols = []

        if not valid_file_links:
            violations.append({"code": "ANCHOR_SEC2_NO_FILE_POINTER"})

        sec4_name = _resolve_slot_heading(3)
        if sec4_name in section_recs:
            _, _, sec4_visible = _extract_section_links_and_prose(section_recs[sec4_name])
            active_cf = active_batch.casefold()
            retired_batches = {
                m.group(0)
                for m in _ANCHOR_RETIRED_BATCH_RE.finditer(sec4_visible)
                if m.group(0).casefold() != active_cf
            }
            for rb in sorted(retired_batches):
                rb_pat = _compile_batch_boundary_re(re.escape(rb), re.I)

                def _target_hits_retired(raw_tgt: str) -> bool:
                    dec_tgt = unquote(raw_tgt)
                    if rb_pat.search(raw_tgt) or rb_pat.search(dec_tgt):
                        return True
                    path_only = re.split(r"[#?]", dec_tgt, maxsplit=1)[0]
                    for seg in re.split(r"[/\\]+", path_only):
                        stem = re.sub(r"\.[A-Za-z]{1,6}$", "", seg)
                        if rb_pat.search(stem):
                            return True
                    return False

                if rb_pat.search(sec2_visible_prose) or any(_target_hits_retired(t) for t in sec2_link_targets):
                    violations.append({
                        "code": "ANCHOR_SEC2_MIXES_RETIRED_BATCH",
                        "retired_batch_id": rb,
                        "active_batch_id": active_batch,
                    })

    for def_ln, _rkey, rtarget in ref_def_lines:
        if def_ln in sec2_lineno_set:
            _validate_sec2_link(def_ln, rtarget, count_as_pointer=False)

    angle_link_delim_cols = _collect_angle_link_delim_cols(scanned)
    for lineno, raw_line in enumerate(all_lines, start=1):
        clean_ln = _normalize_scan_text(raw_line)
        if not clean_ln.strip():
            continue
        clean_no_http = _HTTP_URI_RE.sub("", clean_ln)
        if lineno in angle_link_delim_cols:
            ph_chars = list(raw_line)
            for dcol in angle_link_delim_cols[lineno]:
                if 0 <= dcol < len(ph_chars) and ph_chars[dcol] in ("<", ">"):
                    ph_chars[dcol] = " "
            ph_scan_ln = _HTTP_URI_RE.sub("", _normalize_scan_text("".join(ph_chars)))
        else:
            ph_scan_ln = clean_no_http
        m_ph = _ANCHOR_PLACEHOLDER_TOKEN_RE.search(ph_scan_ln)
        if m_ph:
            violations.append({"code": "ANCHOR_UNRESOLVED_PLACEHOLDER", "line": lineno, "token": m_ph.group(0)})
        m_abs = _ANCHOR_LOCAL_ABS_PATH_RE.search(clean_no_http)
        if m_abs:
            violations.append({"code": "ANCHOR_LOCAL_ABSOLUTE_PATH", "line": lineno, "match": m_abs.group(0)})
        for bword in _ANCHOR_BANNED_TERMS:
            if bword in clean_ln:
                violations.append({"code": "ANCHOR_BANNED_TERM", "line": lineno, "term": bword})

    norm_stripped_len = len(norm_text.strip())
    if norm_stripped_len > ANCHOR_RECOVERY_MAX_CHARS:
        warnings.append({
            "code": "ANCHOR_RECOVERY_TRUNCATION_WARNING",
            "chars": norm_stripped_len,
            "max_chars": ANCHOR_RECOVERY_MAX_CHARS,
        })
    if len(raw_bytes) > 8192:
        warnings.append({"code": "ANCHOR_LARGE_FILE_WARNING", "bytes": len(raw_bytes)})

    if compat_valid_false and not violations:
        violations.append({"code": "ANCHOR_INVALID_STRUCTURE"})

    return {
        "ok": len(violations) == 0,
        "file": str(anchors_path),
        "repo_root": str(root_bound),
        "metadata": metadata,
        "sections": found_headings,
        "checked_links": checked_links,
        "violation_count": len(violations),
        "violations": violations,
        "warnings": warnings,
    }
