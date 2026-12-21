# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""CommonMark 代码块与跨行链接结构扫描及课题四节活档案前提边界核验模块。"""

from __future__ import annotations

import datetime
import re
import sys
from pathlib import Path
from typing import Any
from urllib.parse import unquote

sys.dont_write_bytecode = True

try:
    from runtime.l0_core import core
    from runtime.axioms import lexicon_core
except ModuleNotFoundError as _exc:
    if not (_exc.name == "runtime" or (_exc.name or "").startswith("runtime.")):
        raise
    import core  # type: ignore[no-redef]
    import lexicon_core  # type: ignore[no-redef]

_ANCHOR_BANNED_TERMS = lexicon_core._ANCHOR_BANNED_TERMS
_ANCHOR_MATH_EXTREMUM_GUARD_RE = lexicon_core._ANCHOR_MATH_EXTREMUM_GUARD_RE
_HTTP_URI_RE = lexicon_core._HTTP_URI_RE
_normalize_scan_text = lexicon_core._normalize_scan_text
load_grammar_core = lexicon_core.load_grammar_core

# 课题层活档案 (.cae/project_anchors.md) 规范常量
ANCHOR_RECOVERY_MAX_CHARS = 2048
REQUIRED_ANCHOR_HEADINGS: tuple[str, ...] = (
    "一、上位问题与核心建模假设",
    "二、现役数据批次与单源指针",
    "三、下位实现约定与表示边界",
    "四、已否决支线与待提纯反例",
)
_STACKED_PATCH_HEADING_RE = re.compile(
    r"(?:补充更新|临时补丁|追加说明|增量补充|后续补丁|热修说明|补丁记录|增量追加|临时追加)"
)
_ANCHOR_TZ_DATETIME_RE = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2})(?:\.(\d{1,6}))?)?(Z|([+-])(\d{2}):(\d{2}))$"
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
    r"(?:上位|所有|全部).{0,14}(?:载体|类型|域).{0,10}(?:Int|Bool|Nat|整数|布尔值?|自然数)"
)
_ANCHOR_RETIRED_BATCH_RE = re.compile(
    r"(?<![A-Za-z0-9_.#-])(?:BATCH|RUN|EXP|TRIAL)[-_][A-Za-z0-9_-]{2,}(?![A-Za-z0-9_-]|\.[A-Za-z0-9_-])",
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
    """严格校核带时区 ISO-8601 时间戳（验证真实日历、时分秒范围及合法时区偏移 HH∈[0,14], MM∈[0,59]）。"""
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


def _find_matching_backticks_in_line(line: str, start: int, k: int) -> int:
    """在单行内从 start 起查找长度恰好为 k 的闭合反引号串，返回闭合串之后的位置，未找到返回 -1。"""
    n = len(line)
    p = start
    while p < n:
        if line[p] == "`":
            q = p
            while q < n and line[q] == "`":
                q += 1
            if q - p == k:
                return q
            p = q
        else:
            p += 1
    return -1


def _mask_inline_code_spans(text: str) -> str:
    """按 CommonMark 规则精确屏蔽单反引号与多反引号行内代码（含跨行段落内代码），用空格替换并保留换行符与字符偏移。"""
    out: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        if text[i] == "`":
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
    """剥离表格单元格或表头中的 Markdown 强调标记（**、__、*、_、`、~~），保留正文字符。"""
    return re.sub(r"[*_`~]+", "", cell).strip()


def _split_gfm_table_cells(line: str) -> list[str]:
    """按 GFM 规则切分表格行单元格，忽略反斜杠转义 \\|、行内代码跨度与 $...$/$$...$$ 数学跨度内的竖线。"""
    s = line.strip()
    if not s:
        return []
    n = len(s)
    raw_cells: list[str] = []
    cur: list[str] = []
    saw_leading_pipe = False
    saw_trailing_pipe = False
    i = 0
    while i < n:
        ch = s[i]
        if ch == "\\" and i + 1 < n:
            cur.append(s[i : i + 2])
            i += 2
            continue
        if ch == "`":
            j = i
            while j < n and s[j] == "`":
                j += 1
            k = j - i
            close_pos = _find_matching_backticks_in_line(s, j, k)
            if close_pos >= 0:
                cur.append(s[i:close_pos])
                i = close_pos
            else:
                cur.append(s[i:j])
                i = j
            continue
        if ch == "$":
            delim_len = 2 if (i + 1 < n and s[i + 1] == "$") else 1
            p = i + delim_len
            close_pos = -1
            while p < n:
                if s[p] == "\\" and p + 1 < n:
                    p += 2
                    continue
                if delim_len == 2 and s[p] == "$" and p + 1 < n and s[p + 1] == "$":
                    close_pos = p + 2
                    break
                if delim_len == 1 and s[p] == "$" and not (p + 1 < n and s[p + 1] == "$"):
                    close_pos = p + 1
                    break
                p += 1
            if close_pos >= 0:
                cur.append(s[i:close_pos])
                i = close_pos
            else:
                cur.append(s[i : i + delim_len])
                i += delim_len
            continue
        if ch == "|":
            if i == 0 and not raw_cells and not cur:
                saw_leading_pipe = True
            raw_cells.append("".join(cur))
            cur = []
            if i == n - 1:
                saw_trailing_pipe = True
            i += 1
            continue
        cur.append(ch)
        i += 1
    raw_cells.append("".join(cur))
    if saw_leading_pipe and raw_cells and raw_cells[0] == "":
        raw_cells = raw_cells[1:]
    if saw_trailing_pipe and raw_cells and raw_cells[-1] == "":
        raw_cells = raw_cells[:-1]
    return [c.strip() for c in raw_cells]


def _is_gfm_sep_row(cells: list[str]) -> bool:
    return len(cells) >= 2 and all(bool(re.match(r"^:?-{2,}:?$", c)) for c in cells)


def _norm_ref_label(label: str) -> str:
    return re.sub(r"\s+", " ", label.strip()).lower()


def _parse_yaml_scalar(raw: str) -> tuple[bool, str]:
    """严格解析单行 YAML 标量（拒绝空值、null、集合或映射字面量、未闭合引号及尖括号占位符）。"""
    s = raw.strip()
    if not s:
        return False, ""
    if s[0] in ("[", "{") or s in ("[]", "{}"):
        return False, ""
    if s[0] in ('"', "'"):
        quote = s[0]
        if len(s) < 2 or not s.endswith(quote) or quote in s[1:-1]:
            return False, ""
        s = s[1:-1].strip()
    elif '"' in s or "'" in s:
        return False, ""
    if not s:
        return False, ""
    if s.lower() in ("null", "none", "~", "tbd", "n/a", "todo", "fixme"):
        return False, ""
    if "<" in s and ">" in s:
        return False, ""
    return True, s


def _leading_indent_columns(line: str) -> int:
    """按 CommonMark 规则计算行首缩进列宽（空格计 1 列，制表符按 4 列对齐）。"""
    cols = 0
    for ch in line:
        if ch == " ":
            cols += 1
        elif ch == "\t":
            cols += 4 - (cols % 4)
        else:
            break
    return cols


def _scan_markdown_lines(lines: list[str], start_lineno: int) -> list[dict[str, Any]]:
    """单趟统一扫描 Markdown 围栏、4 空格或制表符缩进代码块、行内代码、多行 HTML 注释与引用块。"""
    records: list[dict[str, Any]] = []
    in_fence = False
    fence_char = ""
    fence_len = 0
    in_comment = False
    in_inline_code = 0
    in_indented_code = False
    prev_block_break = True
    list_content_col: int | None = None
    total_lines = len(lines)
    list_item_re = re.compile(r"^([ \t]*)(?:[-*+]|\d{1,9}[.)])([ \t]+)")

    for idx, raw_line in enumerate(lines):
        lineno = start_lineno + idx
        if not in_fence:
            m_open = re.match(r"^ {0,3}(`{3,}|~{3,})", raw_line)
            if m_open and not in_comment and in_inline_code == 0 and not in_indented_code:
                in_fence = True
                fence_char = m_open.group(1)[0]
                fence_len = len(m_open.group(1))
                list_content_col = None
                prev_block_break = False
                records.append({
                    "lineno": lineno,
                    "raw": raw_line,
                    "visible": "",
                    "in_fence": True,
                    "is_fence_delim": True,
                    "in_indented_code": False,
                    "in_quote": False,
                })
                continue
        else:
            m_close = re.match(rf"^ {{0,3}}{re.escape(fence_char)}{{{fence_len},}}\s*$", raw_line)
            if m_close:
                in_fence = False
                fence_char = ""
                fence_len = 0
                prev_block_break = True
                records.append({
                    "lineno": lineno,
                    "raw": raw_line,
                    "visible": "",
                    "in_fence": True,
                    "is_fence_delim": True,
                    "in_indented_code": False,
                    "in_quote": False,
                })
                continue
            records.append({
                "lineno": lineno,
                "raw": raw_line,
                "visible": "",
                "in_fence": True,
                "is_fence_delim": False,
                "in_indented_code": False,
                "in_quote": False,
            })
            continue

        # 识别 CommonMark 4 空格 / Tab 缩进代码块（排除列表项续行与嵌套列表）
        if not in_comment and in_inline_code == 0:
            if not raw_line.strip():
                prev_block_break = True
                records.append({
                    "lineno": lineno,
                    "raw": raw_line,
                    "visible": "",
                    "in_fence": False,
                    "is_fence_delim": False,
                    "in_indented_code": False,
                    "in_quote": False,
                })
                continue
            indent_cols = _leading_indent_columns(raw_line)
            code_threshold = (list_content_col + 4) if list_content_col is not None else 4
            if indent_cols >= code_threshold and (prev_block_break or in_indented_code):
                in_indented_code = True
                prev_block_break = False
                records.append({
                    "lineno": lineno,
                    "raw": raw_line,
                    "visible": raw_line,
                    "in_fence": False,
                    "is_fence_delim": False,
                    "in_indented_code": True,
                    "in_quote": False,
                })
                continue
            in_indented_code = False

        # 优先跟踪单/多反引号行内代码跨度，避免行内代码中的 `<!--` 误开启 HTML 注释
        visible_chars: list[str] = []
        pos = 0
        n = len(raw_line)
        while pos < n:
            if in_inline_code > 0:
                close_bt = _find_matching_backticks_in_line(raw_line, pos, in_inline_code)
                if close_bt < 0:
                    visible_chars.append(raw_line[pos:])
                    pos = n
                else:
                    visible_chars.append(raw_line[pos:close_bt])
                    pos = close_bt
                    in_inline_code = 0
            elif in_comment:
                end_c = raw_line.find("-->", pos)
                if end_c < 0:
                    pos = n
                else:
                    in_comment = False
                    pos = end_c + 3
            else:
                start_c = raw_line.find("<!--", pos)
                bt_pos = raw_line.find("`", pos)
                if bt_pos >= 0 and (start_c < 0 or bt_pos < start_c):
                    visible_chars.append(raw_line[pos:bt_pos])
                    bt_end = bt_pos
                    while bt_end < n and raw_line[bt_end] == "`":
                        bt_end += 1
                    k = bt_end - bt_pos
                    close_same = _find_matching_backticks_in_line(raw_line, bt_end, k)
                    if close_same >= 0:
                        visible_chars.append(raw_line[bt_pos:close_same])
                        pos = close_same
                    else:
                        found_later = False
                        for la_idx in range(idx + 1, total_lines):
                            la_line = lines[la_idx]
                            if not la_line.strip() or re.match(r"^ {0,3}(`{3,}|~{3,})", la_line):
                                break
                            if _find_matching_backticks_in_line(la_line, 0, k) >= 0:
                                found_later = True
                                break
                        if found_later:
                            in_inline_code = k
                            visible_chars.append(raw_line[bt_pos:])
                            pos = n
                        else:
                            visible_chars.append(raw_line[bt_pos:bt_end])
                            pos = bt_end
                elif start_c < 0:
                    visible_chars.append(raw_line[pos:])
                    pos = n
                else:
                    visible_chars.append(raw_line[pos:start_c])
                    in_comment = True
                    pos = start_c + 4
        visible = "".join(visible_chars)
        in_quote = bool(re.match(r"^ {0,3}>", visible))
        if not visible.strip():
            prev_block_break = True
        elif re.match(r"^ {0,3}#{1,6}\s+", visible):
            list_content_col = None
            prev_block_break = True
        else:
            m_li = list_item_re.match(visible)
            if m_li:
                marker_col = _leading_indent_columns(m_li.group(1))
                list_content_col = marker_col + len(m_li.group(0)) - len(m_li.group(1))
                prev_block_break = False
            else:
                cur_indent = _leading_indent_columns(visible)
                if list_content_col is not None and cur_indent < list_content_col:
                    list_content_col = None
                prev_block_break = False
        records.append({
            "lineno": lineno,
            "raw": raw_line,
            "visible": visible,
            "in_fence": False,
            "is_fence_delim": False,
            "in_indented_code": False,
            "in_quote": in_quote,
        })
    return records


def _parse_inline_dest_and_title(text: str, paren_open_idx: int) -> tuple[str, int] | None:
    """解析 CommonMark 内联链接 `(...)` 内部（支持跨行、平衡括号路径、尖括号目标以及 \"\"/''/() 三种标题）。"""
    n = len(text)
    if paren_open_idx >= n or text[paren_open_idx] != "(":
        return None
    p = paren_open_idx + 1
    while p < n and text[p] in " \t\r\n":
        p += 1
    if p < n and text[p] == ")":
        return "", p + 1
    if p >= n:
        return None

    dest = ""
    if text[p] == "<":
        q = p + 1
        chars: list[str] = []
        while q < n:
            ch = text[q]
            if ch == "\\" and q + 1 < n:
                chars.append(text[q + 1])
                q += 2
                continue
            if ch == ">":
                dest = "".join(chars).strip()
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
            if ch == "\\" and q + 1 < n:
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
        p += 1
    if p < n and text[p] == ")":
        return dest, p + 1
    if p == ws_start or p >= n:
        return None

    # 解析可选链接标题："..."、'...' 或 (...)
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
        p += 1
    if p < n and text[p] == ")":
        return dest, p + 1
    return None


def _extract_markdown_links_from_chunk(
    chunk_recs: list[dict[str, Any]],
    ref_defs: dict[str, str],
    ref_def_linenos: set[int],
) -> tuple[list[tuple[int, str, str]], str]:
    """从连续可见块提取全语法 Markdown 链接（跨行内联、平衡括号、圆括号标题以及完整、折叠与简写引用），并返回剥离目标后的批次匹配正文。"""
    if not chunk_recs:
        return [], ""
    chunk_linenos = [int(r["lineno"]) for r in chunk_recs]
    orig_lines = [str(r["visible"]) for r in chunk_recs]
    # 引用定义行仅用于解析目标，既不作为简写引用匹配，也不参与批次号正文匹配
    cleaned_lines = [
        (" " * len(ln)) if lineno in ref_def_linenos else ln
        for ln, lineno in zip(orig_lines, chunk_linenos)
    ]
    chunk_text = "\n".join(cleaned_lines)
    scan_text = _mask_inline_code_spans(chunk_text)
    n = len(scan_text)

    found: list[tuple[int, str, str]] = []
    dest_spans: list[tuple[int, int]] = []

    def _lineno_at(offset: int) -> int:
        return chunk_linenos[chunk_text.count("\n", 0, offset)]

    i = 0
    while i < n:
        ch = scan_text[i]
        if ch == "\\" and i + 1 < n:
            i += 2
            continue
        if ch != "[":
            i += 1
            continue

        # 扫描平衡的标签内容 [label]（允许嵌套方括号但不跨空行）
        j = i + 1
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
            j += 1
        if not valid_label or bdepth != 0 or j >= n:
            i += 1
            continue

        label_text = scan_text[i + 1:j]
        lineno = _lineno_at(i)

        # 1. 内联链接 [label](dest [title])
        if j + 1 < n and scan_text[j + 1] == "(":
            parsed = _parse_inline_dest_and_title(scan_text, j + 1)
            if parsed is not None:
                dest, close_after = parsed
                dest_spans.append((j + 1, close_after))
                if dest:
                    found.append((lineno, dest, "inline"))
                i = close_after
                continue

        # 2. 完整/折叠引用式链接 [label][ref] 或 [label][]
        if j + 1 < n and scan_text[j + 1] == "[":
            k = j + 2
            ref_ok = True
            while k < n:
                if scan_text[k] == "\\" and k + 1 < n:
                    k += 2
                    continue
                if scan_text[k] == "[":
                    ref_ok = False
                    break
                if scan_text[k] == "\n" and k + 1 < n and scan_text[k + 1] == "\n":
                    ref_ok = False
                    break
                if scan_text[k] == "]":
                    break
                k += 1
            if ref_ok and k < n and scan_text[k] == "]":
                ref_key = _norm_ref_label(scan_text[j + 2:k]) or _norm_ref_label(label_text)
                if ref_key and ref_key in ref_defs:
                    dest_spans.append((j + 1, k + 1))
                    found.append((lineno, ref_defs[ref_key], "reference"))
                    i = k + 1
                    continue

        # 3. 简写引用式链接 [label]
        shortcut_key = _norm_ref_label(label_text)
        if shortcut_key and shortcut_key in ref_defs:
            found.append((lineno, ref_defs[shortcut_key], "shortcut_reference"))
            i = j + 1
            continue

        i += 1

    # 生成剥离内联链接目标 `(dest ...)` 与裸 HTTP URL 后的正文（保留行内代码中的批次号）
    prose_chars = list(chunk_text)
    for ds, de in dest_spans:
        for pos in range(ds, de):
            if prose_chars[pos] != "\n":
                prose_chars[pos] = " "
    prose_no_dest = _HTTP_URI_RE.sub("", "".join(prose_chars))
    return found, prose_no_dest


def audit_project_anchors(
    anchors_path: Path,
    repo_root: Path | None = None,
    lexicon_dir: Path | None = None,
) -> dict[str, Any]:
    """核验课题层活档案 (.cae/project_anchors.md) 的符号链接与仓库边界、元数据、四节结构、上下位隔离与单源指针。"""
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

    # 先基于未解析逻辑路径确定预期仓库边界，确认真实路径不越界后才允许读取文件内容
    logical_abs = anchors_path.absolute()
    if repo_root is not None:
        root_bound = repo_root.resolve()
    elif logical_abs.parent.name == ".cae":
        root_bound = logical_abs.parent.parent.resolve()
    else:
        root_bound = logical_abs.parent.resolve()

    resolved_anchors = anchors_path.resolve()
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
    all_lines = norm_text.split("\n")

    # 1. 严格要求首行起止 `---` 包裹的两键头部元数据（仅允许 active_batch_id 与 last_reorganized_at，严格标量）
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
            for i in range(1, close_idx):
                ln = all_lines[i].strip()
                if not ln or ln.startswith("#"):
                    continue
                m_kv = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)\s*:\s*(.*)$", ln)
                if not m_kv:
                    violations.append({"code": "ANCHOR_INVALID_FRONTMATTER_LINE", "line": i + 1, "text": ln[:80]})
                    continue
                k, raw_v = m_kv.group(1), m_kv.group(2)
                if k not in allowed_meta_keys:
                    violations.append({"code": "ANCHOR_UNKNOWN_METADATA_KEY", "key": k, "line": i + 1})
                    continue
                meta_key_counts[k] = meta_key_counts.get(k, 0) + 1
                if meta_key_counts[k] > 1:
                    violations.append({"code": "ANCHOR_DUPLICATE_METADATA_KEY", "key": k, "line": i + 1})
                ok_sc, scalar_val = _parse_yaml_scalar(raw_v)
                if not ok_sc:
                    violations.append({"code": "ANCHOR_INVALID_METADATA_VALUE", "key": k, "line": i + 1, "value": raw_v.strip()})
                else:
                    metadata[k] = scalar_val
            body_start_idx = close_idx + 1

    # 2. 单趟统一 Markdown 扫描（围栏长度、多反引号行内代码、多行 HTML 注释与引用块完全一致）
    scanned = _scan_markdown_lines(all_lines[body_start_idx:], body_start_idx + 1)

    # 收集全篇可见行中的引用式链接定义 [ref]: dest（支持单行与双行定义以及 ""/''/() 标题）
    ref_defs: dict[str, str] = {}
    ref_def_lines: list[tuple[int, str, str]] = []
    ref_def_linenos: set[int] = set()
    ref_def_re = re.compile(
        r"^ {0,3}\[([^\]]+)\]:\s*(?:<([^>\n]+)>|(\S+))(?:\s+(?:\"[^\"]*\"|'[^']*'|\([^)]*\)))?\s*$"
    )
    ref_def_head_re = re.compile(r"^ {0,3}\[([^\]]+)\]:\s*$")
    ref_def_dest_re = re.compile(r"^\s*(?:<([^>\n]+)>|(\S+))(?:\s+(?:\"[^\"]*\"|'[^']*'|\([^)]*\)))?\s*$")
    s_i = 0
    while s_i < len(scanned):
        rec = scanned[s_i]
        if rec["in_fence"] or rec["in_indented_code"] or rec["in_quote"]:
            s_i += 1
            continue
        m_rd = ref_def_re.match(rec["visible"])
        if m_rd:
            rkey = _norm_ref_label(m_rd.group(1))
            rtarget = (m_rd.group(2) or m_rd.group(3) or "").strip()
            if rkey and rkey not in ref_defs:
                ref_defs[rkey] = rtarget
            ref_def_lines.append((rec["lineno"], rkey, rtarget))
            ref_def_linenos.add(int(rec["lineno"]))
            s_i += 1
            continue
        m_rh = ref_def_head_re.match(rec["visible"])
        if m_rh and s_i + 1 < len(scanned):
            nxt = scanned[s_i + 1]
            if not nxt["in_fence"] and not nxt["in_indented_code"] and not nxt["in_quote"]:
                m_dest = ref_def_dest_re.match(nxt["visible"])
                if m_dest:
                    rkey = _norm_ref_label(m_rh.group(1))
                    rtarget = (m_dest.group(1) or m_dest.group(2) or "").strip()
                    if rkey and rkey not in ref_defs:
                        ref_defs[rkey] = rtarget
                    ref_def_lines.append((rec["lineno"], rkey, rtarget))
                    ref_def_linenos.add(int(rec["lineno"]))
                    ref_def_linenos.add(int(nxt["lineno"]))
                    s_i += 2
                    continue
        s_i += 1

    h1_lines: list[int] = []
    h2_entries: list[tuple[int, int, str]] = []  # (scanned_idx, abs_lineno, heading)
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

        m_h = re.match(r"^ {0,3}(#{1,6})\s+(.+?)\s*$", vis)
        if m_h:
            level = len(m_h.group(1))
            htext = m_h.group(2).strip()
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
            k = m_meta.group(1)
            violations.append({"code": "ANCHOR_METADATA_OUTSIDE_FRONTMATTER", "key": k, "line": lineno})
            continue

        if not h2_entries and int(lineno) not in ref_def_linenos:
            preamble_lines.append((lineno, stripped))

    if len(h1_lines) > 1:
        violations.append({"code": "ANCHOR_MULTIPLE_H1_TITLES", "lines": h1_lines})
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
    if tuple(found_headings) != REQUIRED_ANCHOR_HEADINGS:
        violations.append({
            "code": "ANCHOR_SECTION_STRUCTURE_INVALID",
            "expected": list(REQUIRED_ANCHOR_HEADINGS),
            "found": found_headings,
        })

    # 基于单趟扫描结果切分各节记录
    section_recs: dict[str, list[dict[str, Any]]] = {}
    for idx_h, (start_sidx, _, heading) in enumerate(h2_entries):
        end_sidx = h2_entries[idx_h + 1][0] if idx_h + 1 < len(h2_entries) else len(scanned)
        if heading not in section_recs:
            section_recs[heading] = scanned[start_sidx + 1:end_sidx]

    for req_h in REQUIRED_ANCHOR_HEADINGS:
        if req_h in section_recs:
            has_visible_content = any(
                (not r["in_fence"] and r["visible"].strip()) or (r["in_fence"] and not r["is_fence_delim"] and r["raw"].strip())
                for r in section_recs[req_h]
            )
            if not has_visible_content:
                violations.append({"code": "ANCHOR_EMPTY_SECTION", "section": req_h})

    # 载入可选语法核心表中的禁用无定量修饰词（显式提供 lexicon_dir 时失效关闭诊断）
    grammar_deg: list[str] = [
        "足够小", "很大", "极小", "极大", "低速", "高速", "极快", "近似地", "显然", "天然", "本质上",
    ]
    if lexicon_dir is not None:
        g_file = lexicon_dir / "grammar_core.json"
        if (
            not core.is_safe_local_path(lexicon_dir)
            or not core.win_fs_path(lexicon_dir).is_dir()
            or not core.is_safe_local_path(g_file)
            or not core.win_fs_path(g_file).is_file()
        ):
            violations.append({
                "code": "ANCHOR_INVALID_LEXICON_DIR",
                "path": str(lexicon_dir),
                "detail": "指定的词表目录或 grammar_core.json 不存在或路径不安全",
            })
        else:
            try:
                g = load_grammar_core(lexicon_dir)
                grammar_deg = [str(x) for x in (g.get("banned_degree_modifiers") or grammar_deg)]
            except (ValueError, OSError, UnicodeDecodeError) as exc:
                violations.append({
                    "code": "ANCHOR_INVALID_GRAMMAR_CORE",
                    "path": str(g_file),
                    "detail": str(exc),
                })

    # 3. 第一节：上位问题与核心建模假设（严禁下位代码行号、源码路径、CLI 命令、不当引入具体算术载体与含混跨尺度推导）
    sec1_name = REQUIRED_ANCHOR_HEADINGS[0]
    if sec1_name in section_recs:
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
            if m_lc:
                violations.append({"code": "ANCHOR_SEC1_CODE_LINE_CITATION", "line": lineno, "match": m_lc.group(0)})
            clean_for_impl = (
                _ANCHOR_SEC1_LINE_CITE_RE.sub(lambda m: " " * len(m.group(0)), clean_no_http)
                if m_lc
                else clean_no_http
            )
            m_impl = _ANCHOR_SEC1_IMPL_PATH_RE.search(clean_for_impl)
            if m_impl:
                # 若为 Markdown 链接内的 docs/ 说明文件，不误报；源码后缀 (.py/.cpp 等) 在第一节一律禁止
                violations.append({"code": "ANCHOR_SEC1_CODE_LINE_CITATION", "line": lineno, "match": m_impl.group(0)})
            m_cli = _ANCHOR_SEC1_CLI_RE.search(clean_no_http)
            if m_cli:
                violations.append({"code": "ANCHOR_SEC1_CLI_COMMAND", "line": lineno, "match": m_cli.group(0).strip()})
            m_cc = _ANCHOR_SEC1_CONCRETE_CARRIER_RE.search(clean_no_http)
            if m_cc:
                violations.append({"code": "ANCHOR_SEC1_CONCRETE_CARRIER", "line": lineno, "match": m_cc.group(0)})
            m_vd = _ANCHOR_SEC1_VAGUE_DERIV_RE.search(clean_no_http)
            if m_vd:
                violations.append({"code": "ANCHOR_SEC1_VAGUE_DERIVATION", "line": lineno, "term": m_vd.group(0)})
            # 保护数学专名“极小值原理/极大值原理/极小化/极大似然”不被误报为无定量修饰词
            clean_deg = _ANCHOR_MATH_EXTREMUM_GUARD_RE.sub("", clean_no_http)
            for term in grammar_deg:
                if term in clean_deg:
                    violations.append({"code": "ANCHOR_SEC1_VAGUE_DERIVATION", "line": lineno, "term": term})

    # 4. 第二节：现役数据批次与单源指针（完整标识符匹配批次号、全语法相对文件指针核验、拦截易老化统计）
    sec2_name = REQUIRED_ANCHOR_HEADINGS[1]
    checked_links: list[str] = []
    valid_file_links: list[str] = []

    def _validate_sec2_link(lineno: int, raw_target: str, *, count_as_pointer: bool = True) -> None:
        if raw_target.startswith(("http://", "https://", "mailto:")):
            return
        path_no_frag = raw_target.split("#", 1)[0].split("?", 1)[0]
        decoded_rel = unquote(path_no_frag)
        second_dec = unquote(decoded_rel)
        low_raw = raw_target.lower()
        low_dec = decoded_rel.lower()
        has_ctrl = any(ord(ch) < 32 for ch in decoded_rel) or any(ord(ch) < 32 for ch in raw_target)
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
            or re.match(r"^[A-Za-z]:", decoded_rel)
            or re.match(r"^[A-Za-z]:", raw_target)
            or has_ctrl
            or has_double_enc_traversal
        ):
            violations.append({"code": "ANCHOR_SEC2_NON_RELATIVE_LINK", "line": lineno, "target": raw_target})
            return

        if not decoded_rel:
            return

        candidate = anchors_path.parent / decoded_rel
        try:
            resolved_target = candidate.resolve()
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
        elif not resolved_target.is_file():
            violations.append({"code": "ANCHOR_SEC2_LINK_NOT_FILE", "line": lineno, "target": raw_target})
        elif count_as_pointer:
            valid_file_links.append(raw_target)

    sec2_lineno_set = {r["lineno"] for r in section_recs.get(sec2_name, [])}
    sec2_link_targets: list[str] = []
    if sec2_name in section_recs:
        sec2_recs = section_recs[sec2_name]
        # 将第二节连续非代码块（非围栏且非 4 空格/Tab 缩进代码块）可见行分块，执行跨行全语法链接解析并同步剥离链接目标与隐藏引用标签
        sec2_prose_parts: list[str] = []
        cur_chunk: list[dict[str, Any]] = []
        for rec in sec2_recs:
            if rec["in_fence"] or rec["in_indented_code"]:
                if cur_chunk:
                    chunk_links, chunk_prose = _extract_markdown_links_from_chunk(cur_chunk, ref_defs, ref_def_linenos)
                    for lk_ln, lk_target, _ in chunk_links:
                        sec2_link_targets.append(lk_target)
                        _validate_sec2_link(lk_ln, lk_target, count_as_pointer=True)
                    sec2_prose_parts.append(chunk_prose)
                    cur_chunk = []
            else:
                cur_chunk.append(rec)
        if cur_chunk:
            chunk_links, chunk_prose = _extract_markdown_links_from_chunk(cur_chunk, ref_defs, ref_def_linenos)
            for lk_ln, lk_target, _ in chunk_links:
                sec2_link_targets.append(lk_target)
                _validate_sec2_link(lk_ln, lk_target, count_as_pointer=True)
            sec2_prose_parts.append(chunk_prose)

        for def_ln, _rkey, rtarget in ref_def_lines:
            if def_ln in sec2_lineno_set:
                sec2_link_targets.append(rtarget)

        sec2_visible_prose = "\n".join(sec2_prose_parts)
        active_batch = metadata.get("active_batch_id", "")
        if active_batch:
            batch_pat = re.compile(
                rf"(?<![A-Za-z0-9_.#-]){re.escape(active_batch)}(?![A-Za-z0-9_-]|\.[A-Za-z0-9_-])"
            )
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

            # 校验易老化测试/断言/加速比计数（覆盖正文与 GFM 表格，均剥离 Markdown 强调标记）
            norm_ln = _normalize_scan_text(vis)
            m_vol = _ANCHOR_VOLATILE_PROSE_RE.search(norm_ln) or _ANCHOR_VOLATILE_PROSE_RE.search(_strip_md_emphasis(norm_ln))
            if m_vol:
                violations.append({"code": "ANCHOR_SEC2_VOLATILE_COUNT", "line": lineno, "match": m_vol.group(0)})

            if "|" in st and not st.startswith(">"):
                cells = _split_gfm_table_cells(st)
                if not in_table:
                    if len(cells) >= 2 and rec_idx + 1 < len(sec2_recs):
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
                    if len(cells) >= 2:
                        if _is_gfm_sep_row(cells):
                            continue
                        for c_idx, cell_val in enumerate(cells):
                            hdr = _strip_md_emphasis(table_header_cols[c_idx]) if c_idx < len(table_header_cols) else ""
                            clean_cell = _strip_md_emphasis(cell_val)
                            if hdr and _ANCHOR_VOLATILE_TABLE_KEY_RE.search(hdr) and _ANCHOR_NUMERIC_CELL_RE.match(clean_cell):
                                violations.append({
                                    "code": "ANCHOR_SEC2_VOLATILE_COUNT",
                                    "line": lineno,
                                    "match": f"{hdr}: {clean_cell}",
                                })
                        c0 = _strip_md_emphasis(cells[0])
                        c1 = _strip_md_emphasis(cells[1])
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

        # 核查第四节中已否决/已暂停批次号不得混入第二节现役数据批次正文或链接目标
        sec4_name = REQUIRED_ANCHOR_HEADINGS[3]
        if sec4_name in section_recs:
            sec4_visible = "\n".join(
                rec["visible"] for rec in section_recs[sec4_name]
                if not rec["in_fence"] and not rec["in_indented_code"]
            )
            retired_batches = {
                m.group(0)
                for m in _ANCHOR_RETIRED_BATCH_RE.finditer(sec4_visible)
                if m.group(0) != active_batch
            }
            for rb in sorted(retired_batches):
                rb_pat = re.compile(
                    rf"(?<![A-Za-z0-9_.#-]){re.escape(rb)}(?![A-Za-z0-9_-]|\.[A-Za-z0-9_-])"
                )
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

                if rb_pat.search(sec2_visible_prose) or any(
                    _target_hits_retired(t) for t in sec2_link_targets
                ):
                    violations.append({
                        "code": "ANCHOR_SEC2_MIXES_RETIRED_BATCH",
                        "retired_batch_id": rb,
                        "active_batch_id": active_batch,
                    })

    # 校验第二节内部定义的引用式目标（不计入有效已渲染指针，仅防越界/绝对路径）
    for def_ln, _rkey, rtarget in ref_def_lines:
        if def_ln in sec2_lineno_set:
            _validate_sec2_link(def_ln, rtarget, count_as_pointer=False)

    # 5. 全文原始行扫描（覆盖头部元数据注释、HTML 注释与围栏代码块内部！）：未替换占位符、本机绝对路径泄露与禁用包装词
    for lineno, raw_line in enumerate(all_lines, start=1):
        clean_ln = _normalize_scan_text(raw_line)
        if not clean_ln.strip():
            continue
        clean_no_http = _HTTP_URI_RE.sub("", clean_ln)
        m_ph = _ANCHOR_PLACEHOLDER_TOKEN_RE.search(clean_no_http)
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
