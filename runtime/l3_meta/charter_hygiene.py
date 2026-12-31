# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""总纲核验平铺卫生子模块（规范 5 至规范 8：废止术语与体积上限、文档链接与静态 SVG、单源版本与资产许可、隐私与私钥脱敏）。"""

from __future__ import annotations

import ast
import hashlib
from html.parser import HTMLParser
import json
import math
import os
from pathlib import Path
import posixpath
import re
import string
import subprocess
import sys
import tomllib
from typing import Any, Iterator
import unicodedata
from urllib.parse import unquote
import xml.etree.ElementTree as ET

sys.dont_write_bytecode = True

from runtime.l0_core import core

ALLOWED_PLUGIN_JSON_KEYS: frozenset[str] = frozenset({
    "name",
    "displayName",
    "version",
    "description",
    "author",
    "homepage",
    "repository",
    "logo",
    "suggestedPrompts",
    "disabled",
})

_STAGGERED_C0_BANNED: tuple[str, ...] = (
    "Staggered" + "C0",
    "staggered_c0_" + "reference",
    "错开" + "参考",
    "C0 " + "错开",
)

_RETIRED_TOKENS: tuple[str, ...] = (
    "isolated/",
    "ccswitch_admin.py",
    "status_guard.py",
    "handoff_gate.py",
    "handoff.py",
    "coverage_gate.py",
    "release_gate.py",
    "axiom_gate.py",
    "axiom_kernel.py",
    "DissipationGeneric",
    "layer2m",
    "axiom-machine-panorama.html",
    "runtime-architecture-panorama.html",
    "docs/axiom-column/",
    "axiom-column/",
    ".lexlock.json",
    "CoreSignatures.lean",
    "GeneratedLexicon.lean",
    "CaseWitnesses.lean",
    "KernelAudit.lean",
    "concepts.jsonl",
    "grammar_core.json",
    "vv_gates.py",
    "vv_attacks.json",
    "vv-reference-and-premises.md",
    "runtime/numerical",
)

_SVG_RETIRED_TOKENS: tuple[str, ...] = (
    *_RETIRED_TOKENS,
    *_STAGGERED_C0_BANNED,
    "cae-harness",
    "cae_harness",
    "sync-mirror",
    "2M",
)

# ASCII 环视隐私与凭据检测规则（覆盖紧邻中日韩文字或 Base64 尾缀 = 的令牌及各平台真实用户主目录）
_PRIVACY_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "windows_user_path",
        re.compile(
            r"""[A-Za-z]:(?:\\{1,2}|/+)Users(?:\\{1,2}|/+)"""
            r"""(?:(?!(?:demo(?:[ ]+user)?|example|user|u)(?:\\{1,2}|/+)|<)[^\s"'`\\/:<>|,;()\[\]，。；：！？、】）》]+(?:[ ]+[^\s"'`\\/:<>|,;()\[\]，。；：！？、】）》]+){0,3}(?:\\{1,2}|/+)"""
            r"""|(?!(?:demo(?:[ ]+user)?|example|user|u)(?:\\{1,2}|/+|["'`\s),;\]，。；：！？、】）》]|$)|<)[^\s"'`\\/:<>|,;()\[\]，。；：！？、】）》]+)""",
            re.I,
        ),
    ),
    (
        "unix_user_path",
        re.compile(
            r"""(?<![A-Za-z0-9_])/(?:home|Users)/"""
            r"""(?:(?!(?:demo(?:[ ]+user)?|example|user|u)/|<)[^\s"'`\\/:<>|,;()\[\]，。；：！？、】）》]+(?:[ ]+[^\s"'`\\/:<>|,;()\[\]，。；：！？、】）》]+){0,3}/"""
            r"""|(?!(?:demo(?:[ ]+user)?|example|user|u)(?:/|["'`\s),;\]，。；：！？、】）》]|$)|<)[^\s"'`\\/:<>|,;()\[\]，。；：！？、】）》]+(?=$|[\s"'`),;\]，。；：！？、】）》]))"""
        ),
    ),
    (
        "wsl_mnt_windows_user_path",
        re.compile(
            r"""(?<![A-Za-z0-9_])/mnt/[A-Za-z]/Users/"""
            r"""(?:(?!(?:demo(?:[ ]+user)?|example|user|u)/|<)[^\s"'`\\/:<>|,;()\[\]，。；：！？、】）》]+(?:[ ]+[^\s"'`\\/:<>|,;()\[\]，。；：！？、】）》]+){0,3}/"""
            r"""|(?!(?:demo(?:[ ]+user)?|example|user|u)(?:/|["'`\s),;\]，。；：！？、】）》]|$)|<)[^\s"'`\\/:<>|,;()\[\]，。；：！？、】）》]+(?=$|[\s"'`),;\]，。；：！？、】）》]))""",
            re.I,
        ),
    ),
    (
        "wsl_unc_home_path",
        re.compile(
            r"""(?:\\{2}|/{2})wsl(?:\.localhost|\$)(?:\\{1,2}|/+)[^\\/\s]+(?:\\{1,2}|/+)home(?:\\{1,2}|/+)"""
            r"""(?:(?!(?:demo(?:[ ]+user)?|example|user|u)(?:\\{1,2}|/+)|<)[^\s"'`\\/:<>|,;()\[\]，。；：！？、】）》]+(?:[ ]+[^\s"'`\\/:<>|,;()\[\]，。；：！？、】）》]+){0,3}(?:\\{1,2}|/+)"""
            r"""|(?!(?:demo(?:[ ]+user)?|example|user|u)(?:\\{1,2}|/+|["'`\s),;\]，。；：！？、】）》]|$)|<)[^\s"'`\\/:<>|,;()\[\]，。；：！？、】）》]+)""",
            re.I,
        ),
    ),
    ("private_key_block", re.compile(
        r"-----" + r"BEGIN[ \t]+(?:[A-Z0-9][A-Z0-9-]*[ \t]+)*PRIVATE[ \t]+KEY(?:[ \t]+BLOCK)?-----", re.I
    )),
    ("real_sk_token", re.compile(r"(?<![A-Za-z0-9_-])(?i:sk-(?:proj-|ant-)?[A-Za-z0-9_-]{24,})(?![A-Za-z0-9_-])")),
    ("github_pat_token", re.compile(r"(?<![A-Za-z0-9_-])(?:gh[pousr]_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{22,})(?![A-Za-z0-9_-])")),
    ("cloud_api_token", re.compile(r"(?<![A-Za-z0-9_-])(?:AIza[0-9A-Za-z_-]{35}|(?:AKIA|ASIA)[0-9A-Z]{16})(?![A-Za-z0-9_-])")),
)

_IGNORE_DIRS = {
    ".git",
    "__pycache__",
    ".timestamps",
    ".agents",
    "state",
    "tmp_handoff",
    ".integration-evidence",
    "codex临时计划",
}
_RUNTIME_RECEIPT_DIRS = frozenset({"subagent_receipts", "_gemini_handoff", ".cae_ref_inputs"})
_TEXT_EXTS = {
    ".py", ".md", ".tmpl", ".json", ".jsonl", ".tsv", ".lean",
    ".yml", ".yaml", ".ps1", ".sh", ".cff", ".toml", ".svg", ".html",
}
_PRIVACY_TEXT_EXTS = _TEXT_EXTS | {".log", ".txt", ".out", ".csv", ".ini", ".cfg", ".conf"}
_EXTENSIONLESS_TEXT_FILES = frozenset({"NOTICE", "LICENSE", "VERSION"})
_BUDGETED_EXTS = frozenset({".py", ".lean", ".tmpl", ".ps1", ".sh", ".md"})
_ALLOWED_SOURCE_EXTS = frozenset({".py", ".lean", ".ps1", ".sh"})
_SVG_2M_RE = re.compile(r"(?:^|[^0-9a-z])l?2m(?![a-z])", re.I)
_SVG_EXTERNAL_CSS_URL_RE = re.compile(
    r"""url\(\s*['"]?\s*(?:https?:|ftp:|//|javascript:|vbscript:|data:text/html)""",
    re.I,
)
_SVG_CSS_IMPORT_RE = re.compile(r"""@import\b""", re.I)

_SVG_NUMBER_RE = re.compile(r"^[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?$")
_MD_INLINE_OR_CODE_RE = re.compile(
    r"""`+[^`]*`+|!?\[[^\]]*\]\([ \t]*(?:\r?\n[ \t]*)?(?:<([^>\r\n]+)>|((?:\\.|[^()\s\\]|\((?:\\.|[^()\s\\])*\))+))(?:[ \t]*(?:\r?\n[ \t]*)?(?:"(?:\\.|[^"\\\r\n]|\r?\n(?![ \t]*\r?\n))*"|'(?:\\.|[^'\\\r\n]|\r?\n(?![ \t]*\r?\n))*'|\((?:\\.|[^()\\\r\n]|\r?\n(?![ \t]*\r?\n))*\)))?[ \t]*(?:\r?\n[ \t]*)?\)"""
)
_MD_REF_DEF_RE = re.compile(
    r"""^[ \t]{0,3}\[([^\[\]\r\n]+)\]:[ \t]*(?:\r?\n[ \t]*)?(?:<([^><\r\n]+)>|([^\s<>]+))(?:(?:[ \t]+|[ \t]*\r?\n[ \t]*)(?:"(?:\\.|[^"\\\r\n]|\r?\n(?![ \t]*\r?\n))*"|'(?:\\.|[^'\\\r\n]|\r?\n(?![ \t]*\r?\n))*'|\((?:\\.|[^()\\\r\n]|\r?\n(?![ \t]*\r?\n))*\)))?[ \t]*$"""
)
_MD_REF_LABEL_HEAD_RE = re.compile(r"""^[ \t]{0,3}\[([^\[\]\r\n]+)\]:[ \t]*$""")
_MD_REF_USE_RE = re.compile(r"""!?\[([^\[\]]+)\]\[([^\[\]]*)\]""")
_MD_SHORTCUT_REF_RE = re.compile(r"""(?<!\])!?\[([^\[\]\n]+)\](?![\[\(])""")
_SETEXT_UNDERLINE_RE = re.compile(r"^ {0,3}(=+|-+)[ \t]*$")
_THEMATIC_BREAK_RE = re.compile(r"^ {0,3}(?:(?:\*[ \t]*){3,}|(?:_[ \t]*){3,}|(?:-[ \t]*){3,})$")
_PEM_FULL_OR_HEAD_RE = re.compile(
    r"-----"
    + r"BEGIN[ \t]+(?:[A-Z0-9][A-Z0-9-]*[ \t]+)*PRIVATE[ \t]+KEY(?:[ \t]+BLOCK)?-----"
    + r"([\s\S]*?)(?:-----"
    + r"END[ \t]+(?:[A-Z0-9][A-Z0-9-]*[ \t]+)*PRIVATE[ \t]+KEY(?:[ \t]+BLOCK)?-----|$)",
    re.I,
)
_SYNTHETIC_PEM_MARKERS = (
    "0123456789abcdefgh",
    "abcdefghijklmnop",
    "example",
    "synthetic",
    "fake",
    "dummy",
    "redacted",
)


def is_in_ignored_dir(
    rel_parts: tuple[str, ...] | list[str],
    ignore_dirs: set[str] | frozenset[str] = _IGNORE_DIRS,
    *,
    is_dir: bool = False,
) -> bool:
    """判断相对路径是否位于受忽略目录内（文件仅检查父目录层级，目录检查全部目录层级）。"""
    dir_parts = rel_parts if is_dir else rel_parts[:-1]
    return any(part in ignore_dirs for part in dir_parts)


def mask_inline_code_spans(text: str) -> str:
    """按 CommonMark 同长度反引号串规则将行内代码段替换为空格（保留换行），防止误提取代码段内的伪标签或伪链接。"""
    out: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        if text[i] == "`":
            j = i
            while j < n and text[j] == "`":
                j += 1
            tick_len = j - i
            close_pos = -1
            p = j
            while p < n:
                if text[p] == "`":
                    q = p
                    while q < n and text[q] == "`":
                        q += 1
                    if q - p == tick_len:
                        close_pos = q
                        break
                    p = q
                else:
                    p += 1
            if close_pos >= 0:
                out.extend("\n" if ch == "\n" else " " for ch in text[i:close_pos])
                i = close_pos
            else:
                out.append(text[i:j])
                i = j
        else:
            out.append(text[i])
            i += 1
    return "".join(out)


def _managed_files(repo: Path) -> Iterator[Path]:
    """受管文件含发布证据。Git 工作树根的 .git 是指针文件。"""
    ignored = _IGNORE_DIRS - {".timestamps"}
    for path in sorted(repo.rglob("*")):
        if path.is_file() and path != repo / ".git" and not is_in_ignored_dir(path.relative_to(repo).parts, ignored):
            yield path


def _check_terminology_and_retired_residue(repo: Path) -> dict[str, Any]:
    """核查已删除旧模块、旧 HTML 资产与已废止简称零残留，以及受管源码单文件 120 KiB 字节上限。"""
    issues: list[str] = []
    skip_retired_files = {
        "CHANGELOG.md",
        "CHARTER.md",
        "runtime/axioms/cae_axioms.py",
        "runtime/l3_meta/charter_check.py",
        "runtime/l3_meta/charter_hygiene.py",
        "runtime/l3_meta/deploy.py",
        "runtime/l3_meta/render.py",
        "runtime/l3_meta/legacy_v7_hashes.json",
    }
    exempt_banned_self = {"runtime/l3_meta/charter_check.py", "runtime/l3_meta/charter_hygiene.py"}
    hist_changelog_re = re.compile(r"(?m)^##\s+\[6\.4\.0\]")
    for f in _managed_files(repo):
        rel_parts = f.relative_to(repo).parts
        rel = f.relative_to(repo).as_posix()
        if rel != "CHANGELOG.md" and f.suffix.lower() in _BUDGETED_EXTS:
            size = f.stat().st_size
            if size > 120 * 1024:
                issues.append(f"受管源码 {rel} 为 {size} B，超过 120 KiB (122880 B)")
        if ".timestamps" in rel_parts or (f.suffix.lower() not in _TEXT_EXTS and f.name not in _EXTENSIONLESS_TEXT_FILES):
            continue
        txt = f.read_text(encoding="utf-8-sig", errors="replace")

        if rel == "CHANGELOG.md":
            active_changelog = _extract_active_changelog_prefix(txt, hist_changelog_re)
            for word in _STAGGERED_C0_BANNED:
                if word in active_changelog:
                    issues.append(f"废止术语残留 [{rel} 现役节]: 命中 '{word}'")
        elif rel == "template/skills/cae-writing/references/prose-baseline.md":
            kept_prose_lines: list[str] = []
            for ln in txt.splitlines():
                lstripped = ln.lstrip()
                if lstripped.startswith("|") and lstripped.count("|") >= 3:
                    tparts = lstripped.split("|")
                    kept_prose_lines.append("| " + " | ".join(tparts[2:]))
                else:
                    kept_prose_lines.append(ln)
            non_left_col_txt = "\n".join(kept_prose_lines)
            for word in _STAGGERED_C0_BANNED:
                if word in non_left_col_txt:
                    issues.append(f"废止术语残留 [{rel} 非左栏反例区]: 命中 '{word}'")
        elif rel not in exempt_banned_self and not rel.startswith("tests/"):
            for word in _STAGGERED_C0_BANNED:
                if word in txt:
                    issues.append(f"废止术语残留 [{rel}]: 命中 '{word}'")

        if rel not in skip_retired_files and not rel.startswith("tests/"):
            low_txt = txt.lower()
            for tok in _RETIRED_TOKENS:
                if tok.lower() in low_txt:
                    issues.append(f"退役资产残留 [{rel}]: 命中 '{tok}'")
            if f.name == "NOTICE" and "cae-harness" in low_txt:
                issues.append(f"退役资产残留 [{rel}]: 命中旧项目名 'cae-harness'")
    return {"ok": not issues, "issues": issues}


def _gfm_heading_slug(heading: str) -> str:
    s = re.sub(r"`([^`]*)`", r"\1", heading.strip())
    s = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", s)
    s = s.lower()
    out: list[str] = []
    for ch in s:
        if ch.isalnum() or ch in ("-", "_") or ("\u4e00" <= ch <= "\u9fff"):
            out.append(ch)
        elif ch in (" ", "\t"):
            out.append("-")
    return "".join(out)


def _md_body_lines(txt: str, *, skip_frontmatter: bool) -> tuple[list[str], int]:
    norm = txt.replace("\r\n", "\n").replace("\r", "\n")
    lines = norm.split("\n")
    start_idx = 0
    if skip_frontmatter and lines and lines[0].strip() == "---":
        for idx in range(1, len(lines)):
            if lines[idx].strip() == "---":
                start_idx = idx + 1
                break
    return lines[start_idx:], start_idx


def _iter_non_fenced_md_lines(txt: str, *, skip_frontmatter: bool = False) -> list[str]:
    lines, _ = _md_body_lines(txt, skip_frontmatter=skip_frontmatter)
    out: list[str] = []
    fence_ch = ""
    fence_n = 0
    for line in lines:
        stripped = line.lstrip(" ")
        ind = len(line) - len(stripped)
        if ind <= 3 and stripped.startswith(("```", "~~~")):
            ch = stripped[0]
            run_len = len(stripped) - len(stripped.lstrip(ch))
            if not fence_ch:
                if ch == "~" or "`" not in stripped[run_len:]:
                    fence_ch = ch
                    fence_n = run_len
                    continue
            elif ch == fence_ch and run_len >= fence_n and not stripped[run_len:].strip():
                fence_ch = ""
                fence_n = 0
                continue
        if not fence_ch:
            out.append(line)
    return out


def _strip_md_html_comments(text: str) -> str:
    """在保留行内代码段与原始换行布局的前提下，剥除单行与跨行 HTML 注释内容。"""
    out: list[str] = []
    i, n = 0, len(text)
    while i < n:
        if text[i] == "`":
            j = i
            while j < n and text[j] == "`":
                j += 1
            tick_len = j - i
            p = j
            close_pos = -1
            while p < n:
                if text[p] == "`":
                    q = p
                    while q < n and text[q] == "`":
                        q += 1
                    if q - p == tick_len:
                        close_pos = q
                        break
                    p = q
                else:
                    p += 1
            if close_pos >= 0:
                out.append(text[i:close_pos])
                i = close_pos
            else:
                out.append(text[i:j])
                i = j
        elif text.startswith("<!--", i):
            end_c = text.find("-->", i + 4)
            end_pos = len(text) if end_c < 0 else (end_c + 3)
            out.append("\n".join([" "] * (text[i:end_pos].count("\n") + 1)))
            i = end_pos
        else:
            out.append(text[i])
            i += 1
    return "".join(out)


def _extract_active_changelog_prefix(txt: str, boundary_re: re.Pattern[str]) -> str:
    """在围栏代码块与 HTML 注释之外定位 CHANGELOG.md 历史边界标题并返回现役节前缀。"""
    norm = txt.replace("\r\n", "\n").replace("\r", "\n")
    raw_lines = norm.split("\n")
    fence_ch = ""
    fence_n = 0
    in_comment = False
    for idx, line in enumerate(raw_lines):
        stripped = line.lstrip(" ")
        ind = len(line) - len(stripped)
        if not in_comment and ind <= 3 and stripped.startswith(("```", "~~~")):
            ch = stripped[0]
            run_len = len(stripped) - len(stripped.lstrip(ch))
            if not fence_ch:
                if ch == "~" or "`" not in stripped[run_len:]:
                    fence_ch = ch
                    fence_n = run_len
                    continue
            elif ch == fence_ch and run_len >= fence_n and not stripped[run_len:].strip():
                fence_ch = ""
                fence_n = 0
                continue
        if fence_ch:
            continue
        masked = mask_inline_code_spans(line)
        pos = 0
        clean_parts: list[str] = []
        while pos < len(masked):
            if in_comment:
                end_c = masked.find("-->", pos)
                if end_c < 0:
                    clean_parts.append(" ")
                    pos = len(masked)
                else:
                    clean_parts.append(" ")
                    in_comment = False
                    pos = end_c + 3
            else:
                start_c = masked.find("<!--", pos)
                if start_c < 0:
                    clean_parts.append(line[pos:])
                    pos = len(masked)
                else:
                    clean_parts.append(line[pos:start_c])
                    clean_parts.append(" ")
                    in_comment = True
                    pos = start_c + 4
        if boundary_re.match("".join(clean_parts)):
            return "\n".join(raw_lines[:idx])
    return txt


def _leading_indent_cols(line: str) -> int:
    cols = 0
    for ch in line:
        if ch == " ":
            cols += 1
        elif ch == "\t":
            cols += 4 - (cols % 4)
        else:
            break
    return cols


class _HtmlAnchorParser(HTMLParser):
    """基于标准库 HTMLParser 提取非代码与非注释段落中的 HTML 标签锚点标识。"""

    CDATA_CONTENT_ELEMENTS = ()

    def __init__(self, out: set[str]) -> None:
        super().__init__(convert_charrefs=True)
        self._out = out

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        seen_keys: set[str] = set()
        for attr_k, attr_v in attrs:
            if attr_k in seen_keys:
                continue
            seen_keys.add(attr_k)
            if attr_v is not None and (attr_k == "id" or (tag == "a" and attr_k == "name")):
                aid = attr_v.strip().lower()
                if aid:
                    self._out.add(aid)


_HTML_TAG_HEAD_RE = re.compile(r"<(?:/([A-Za-z][A-Za-z0-9-]*)[ \t\r\n]*>|([A-Za-z][A-Za-z0-9-]*)(?=[ \t\r\n/>]))")


def _extract_html_anchors_into(chunk: str, slugs: set[str]) -> None:
    masked = mask_inline_code_spans(chunk)
    if "<" not in masked:
        return
    safe_parts: list[str] = []
    pos, n = 0, len(masked)
    while pos < n:
        lt = masked.find("<", pos)
        if lt < 0:
            safe_parts.append(masked[pos:])
            break
        if lt > pos:
            safe_parts.append(masked[pos:lt])
        m_head = _HTML_TAG_HEAD_RE.match(masked, lt)
        if m_head is None:
            safe_parts.append("&lt;")
            pos = lt + 1
            continue
        if m_head.group(1) is not None:
            safe_parts.append(m_head.group(0))
            pos = m_head.end()
            continue
        k = m_head.end()
        quote = ""
        after_eq = False
        end_k = -1
        while k < n:
            ch = masked[k]
            if quote:
                if ch == quote:
                    quote = ""
                    after_eq = False
            elif ch == "=":
                after_eq = True
            elif ch in " \t\r\n\f":
                pass
            elif after_eq and ch in ('"', "'"):
                quote = ch
                after_eq = False
            elif ch == "<":
                break
            elif ch == ">":
                end_k = k + 1
                break
            else:
                after_eq = False
            k += 1
        if end_k > 0:
            safe_parts.append(masked[lt:end_k])
            pos = end_k
        else:
            safe_parts.append("&lt;")
            pos = lt + 1
    parser = _HtmlAnchorParser(slugs)
    parser.feed("".join(safe_parts))
    parser.close()


def _collect_md_anchors_from_text(txt: str) -> set[str]:
    slugs: set[str] = set()

    def _add_heading_slug(raw_heading: str) -> None:
        base = _gfm_heading_slug(raw_heading)
        if not base:
            return
        slug = base
        k = 1
        while slug in slugs:
            slug = f"{base}-{k}"
            k += 1
        slugs.add(slug)

    non_fenced_lines = _iter_non_fenced_md_lines(txt, skip_frontmatter=True)
    raw_non_fenced = "\n".join(non_fenced_lines)
    body_lines = _strip_md_html_comments(raw_non_fenced).split("\n")
    para_lines: list[str] = []
    html_para: list[str] = []
    skip_ref_until_idx = -1

    def _flush_html_para() -> None:
        if html_para:
            _extract_html_anchors_into("\n".join(html_para), slugs)
            html_para.clear()

    for idx, (raw_line, line) in enumerate(zip(non_fenced_lines, body_lines)):
        if idx <= skip_ref_until_idx:
            para_lines.clear()
            _flush_html_para()
            continue
        stripped = line.strip()
        if not stripped:
            para_lines.clear()
            _flush_html_para()
            continue

        raw_ind_cols = _leading_indent_cols(raw_line)
        if raw_ind_cols >= 4:
            para_lines.clear()
            _flush_html_para()
            continue

        m_setext = _SETEXT_UNDERLINE_RE.match(line)
        if m_setext and para_lines:
            _add_heading_slug(" ".join(p.strip() for p in para_lines))
            para_lines.clear()
            _flush_html_para()
            continue

        parsed_h = None if raw_line.lstrip(" ").startswith("<!--") else core.extract_atx_heading(line)
        if parsed_h is not None:
            para_lines.clear()
            if parsed_h[1]:
                _add_heading_slug(parsed_h[1])
            html_para.append(line)
        else:
            ref_hit = _match_md_ref_def(body_lines, idx)
            if ref_hit is not None and ref_hit[2] > 1:
                skip_ref_until_idx = idx + ref_hit[2] - 1
            if ref_hit is not None:
                para_lines.clear()
                _flush_html_para()
                continue
            if (
                re.match(r"^ {0,3}(?:>|[-*+][ \t]|\d{1,9}[.)][ \t])", line)
                or _THEMATIC_BREAK_RE.match(line)
                or (stripped.startswith("|") and stripped.endswith("|"))
            ):
                para_lines.clear()
            else:
                para_lines.append(line)
            html_para.append(line)
    _flush_html_para()
    return slugs


def _collect_md_anchors(md_file: Path) -> set[str]:
    return _collect_md_anchors_from_text(md_file.read_text(encoding="utf-8-sig", errors="replace"))


def _skip_md_inline_ws_no_blank_line(text: str, pos: int) -> int | None:
    """在 CommonMark 内联链接结构内跳过空白（最多允许跨单次换行，遇到空行段落边界立即返回 None）。"""
    n = len(text)
    newlines = 0
    while pos < n and text[pos] in " \t\r\n":
        if text[pos] == "\n":
            newlines += 1
            if newlines >= 2:
                return None
        pos += 1
    return pos


def _has_md_blank_line_at(text: str, nl_idx: int) -> bool:
    """判断位于 nl_idx 的换行符后是否紧接仅含水平空白的空行。"""
    n = len(text)
    p = nl_idx + 1
    while p < n and text[p] in " \t\r":
        p += 1
    return p < n and text[p] == "\n"


def _parse_md_raw_dest(text: str, pos: int, *, stop_at_outer_close_paren: bool) -> tuple[str, int] | None:
    """从 pos 处按尖括号或平衡圆括号解析 CommonMark 链接目标，返回 (dest, end_pos)。"""
    n = len(text)
    if pos >= n:
        return None
    if text[pos] == "<":
        q = pos + 1
        chars: list[str] = []
        while q < n:
            ch = text[q]
            if ch == "\\" and q + 1 < n and text[q + 1] in "<>()\\":
                chars.append(text[q + 1])
                q += 2
                continue
            if ch == ">":
                return "".join(chars).strip(), q + 1
            if ch in ("\n", "<"):
                return None
            chars.append(ch)
            q += 1
        return None
    q, depth, chars = pos, 0, []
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
                if stop_at_outer_close_paren:
                    break
                return None
            depth -= 1
            chars.append(ch)
            q += 1
        else:
            chars.append(ch)
            q += 1
    if depth != 0 or not chars:
        return None
    return "".join(chars).strip(), q


def _parse_md_link_title(text: str, pos: int) -> int | None:
    """从引号或 '(' 起始解析 CommonMark 链接标题（圆括号标题禁止未转义嵌套括号，允许无空行换行，遇空行中止）。"""
    n = len(text)
    if pos >= n:
        return None
    opener = text[pos]
    p = pos + 1
    if opener in ('"', "'"):
        while p < n:
            if text[p] == "\\" and p + 1 < n and text[p + 1] not in "\r\n":
                p += 2
                continue
            if text[p] == "\n" and _has_md_blank_line_at(text, p):
                return None
            if text[p] == opener:
                return p + 1
            p += 1
        return None
    if opener == "(":
        while p < n:
            if text[p] == "\\" and p + 1 < n and text[p + 1] not in "\r\n":
                p += 2
                continue
            if text[p] == "\n" and _has_md_blank_line_at(text, p):
                return None
            if text[p] == "(":
                return None
            if text[p] == ")":
                return p + 1
            p += 1
        return None
    return None


def _parse_balanced_md_dest(text: str, paren_idx: int) -> tuple[str, int] | None:
    """从 '(' 起始按任意层数平衡圆括号或尖括号解析 CommonMark 内联链接目标与可选标题（圆括号标题禁止未转义嵌套括号，遇空行立即中止）。"""
    n = len(text)
    if paren_idx >= n or text[paren_idx] != "(":
        return None
    p_after_open = _skip_md_inline_ws_no_blank_line(text, paren_idx + 1)
    if p_after_open is None:
        return None
    p = p_after_open
    if p < n and text[p] == ")":
        return "", p + 1
    parsed_d = _parse_md_raw_dest(text, p, stop_at_outer_close_paren=True)
    if parsed_d is None:
        return None
    dest, p = parsed_d

    ws_start = p
    p_after_dest = _skip_md_inline_ws_no_blank_line(text, p)
    if p_after_dest is None:
        return None
    p = p_after_dest
    if p < n and text[p] == ")":
        return dest, p + 1
    if p == ws_start or p >= n:
        return None

    t_end = _parse_md_link_title(text, p)
    if t_end is None:
        return None
    p_after_title = _skip_md_inline_ws_no_blank_line(text, t_end)
    if p_after_title is None:
        return None
    p = p_after_title
    return (dest, p + 1) if (p < n and text[p] == ")") else None


def _match_md_ref_def(lines: list[str], start_idx: int) -> tuple[str, str, int] | None:
    """按与内联链接一致的 CommonMark 规则解析引用式链接定义（含平衡括号目标及无空行跨行转义标题），返回 (label, dest, 消费行数)。"""
    if start_idx >= len(lines):
        return None
    m_lbl = re.match(r"^[ \t]{0,3}\[((?:\\.|[^\[\]\\\r\n])+)\]:", lines[start_idx])
    if m_lbl is None or not m_lbl.group(1).strip():
        return None
    end_idx = start_idx + 1
    while end_idx < len(lines) and lines[end_idx].strip():
        end_idx += 1
    chunk = "\n".join(lines[start_idx : min(len(lines), end_idx + 1)])
    p_dest = _skip_md_inline_ws_no_blank_line(chunk, m_lbl.end())
    if p_dest is None or p_dest >= len(chunk):
        return None
    parsed_d = _parse_md_raw_dest(chunk, p_dest, stop_at_outer_close_paren=False)
    if parsed_d is None:
        return None
    dest, p_after_d = parsed_d
    n_chunk = len(chunk)
    q_eol = p_after_d
    while q_eol < n_chunk and chunk[q_eol] in " \t\r":
        q_eol += 1
    if q_eol == n_chunk or chunk[q_eol] == "\n":
        dest_lines = chunk[:q_eol].count("\n") + 1
        if q_eol < n_chunk and not _has_md_blank_line_at(chunk, q_eol):
            t_pos = q_eol + 1
            while t_pos < n_chunk and chunk[t_pos] in " \t\r":
                t_pos += 1
            if t_pos < n_chunk and chunk[t_pos] in ('"', "'", "("):
                t_end = _parse_md_link_title(chunk, t_pos)
                if t_end is not None:
                    t_eol = t_end
                    while t_eol < n_chunk and chunk[t_eol] in " \t\r":
                        t_eol += 1
                    if t_eol == n_chunk or chunk[t_eol] == "\n":
                        return m_lbl.group(1), dest, chunk[:t_eol].count("\n") + 1
        return m_lbl.group(1), dest, dest_lines
    if q_eol > p_after_d and chunk[q_eol] in ('"', "'", "("):
        t_end = _parse_md_link_title(chunk, q_eol)
        if t_end is None:
            return None
        t_eol = t_end
        while t_eol < n_chunk and chunk[t_eol] in " \t\r":
            t_eol += 1
        if t_eol == n_chunk or chunk[t_eol] == "\n":
            return m_lbl.group(1), dest, chunk[:t_eol].count("\n") + 1
    return None


def extract_markdown_link_targets(txt: str) -> tuple[list[str], list[str]]:
    """提取非围栏、非行内代码区的全部内联链接与图片目标（含外嵌链接内外两层与多层圆括号）及引用式链接目标。"""
    non_fenced = _iter_non_fenced_md_lines(txt, skip_frontmatter=False)
    ref_defs: dict[str, str] = {}
    targets: list[str] = []
    unresolved_refs: list[str] = []
    content_lines: list[str] = []
    idx, n_lines = 0, len(non_fenced)
    while idx < n_lines:
        ref_hit = _match_md_ref_def(non_fenced, idx)
        if ref_hit is not None:
            raw_lbl, r_target, consumed = ref_hit
            r_label = re.sub(r"\s+", " ", raw_lbl).strip().casefold()
            if r_label and r_target:
                ref_defs.setdefault(r_label, r_target)
                targets.append(r_target)
            content_lines.extend([""] * consumed)
            idx += consumed
        else:
            content_lines.append(non_fenced[idx])
            idx += 1

    masked_body = mask_inline_code_spans("\n".join(content_lines))

    def _scan_segment(seg: str) -> None:
        i, n = 0, len(seg)
        while i < n:
            ch = seg[i]
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == "!" and i + 1 < n and seg[i + 1] == "[":
                b_open = i + 1
            elif ch == "[":
                b_open = i
            else:
                i += 1
                continue

            j, bdepth, valid_lbl, has_inner_bracket = b_open + 1, 1, True, False
            while j < n and bdepth > 0:
                if seg[j] == "\\" and j + 1 < n and seg[j + 1] not in "\r\n":
                    j += 2
                    continue
                if seg[j] == "\n" and _has_md_blank_line_at(seg, j):
                    valid_lbl = False
                    break
                if seg[j] == "[":
                    bdepth += 1
                    has_inner_bracket = True
                elif seg[j] == "]":
                    bdepth -= 1
                    if bdepth == 0:
                        break
                    if j + 1 < n and seg[j + 1] == "(":
                        inner_dest = _parse_balanced_md_dest(seg, j + 1)
                        if inner_dest is not None:
                            j = inner_dest[1]
                            continue
                j += 1

            if not valid_lbl or bdepth != 0 or j >= n:
                i = b_open + 1
                continue

            label_slice = seg[b_open + 1 : j]
            if j + 1 < n and seg[j + 1] == "(":
                parsed = _parse_balanced_md_dest(seg, j + 1)
                if parsed is not None:
                    dest, close_after = parsed
                    if has_inner_bracket:
                        _scan_segment(label_slice)
                    if dest:
                        targets.append(dest)
                    i = close_after
                    continue

            if j + 1 < n and seg[j + 1] == "[":
                k, ref_ok = j + 2, True
                while k < n:
                    if seg[k] == "\\" and k + 1 < n and seg[k + 1] not in "\r\n":
                        k += 2
                        continue
                    if seg[k] == "[" or (seg[k] == "\n" and _has_md_blank_line_at(seg, k)):
                        ref_ok = False
                        break
                    if seg[k] == "]":
                        break
                    k += 1
                if ref_ok and k < n and seg[k] == "]":
                    if has_inner_bracket:
                        _scan_segment(label_slice)
                    raw_ref = re.sub(r"\s+", " ", seg[j + 2 : k]).strip()
                    lbl_raw = raw_ref if raw_ref else ("" if has_inner_bracket else re.sub(r"\s+", " ", label_slice).strip())
                    lbl_key = lbl_raw.casefold()
                    if lbl_key and lbl_key in ref_defs:
                        targets.append(ref_defs[lbl_key])
                    elif lbl_raw and not lbl_raw.startswith("^"):
                        unresolved_refs.append(lbl_raw)
                    i = k + 1
                    continue

            if not has_inner_bracket and ref_defs and "\n" not in label_slice:
                s_key = label_slice.strip().casefold()
                if s_key and s_key in ref_defs:
                    targets.append(ref_defs[s_key])
                    i = j + 1
                    continue

            i = b_open + 1

    _scan_segment(masked_body)
    return targets, unresolved_refs


def _local_tag_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


_GFM_ESCAPED_PUNCT = re.compile(r"\\[" + re.escape(string.punctuation) + r"]")
_GFM_UNSUPPORTED_SPACE_MACRO = re.compile(r"\\(?:med|thick)space(?![A-Za-z])")
_GFM_ASCII_WORD = re.compile(r"[A-Za-z0-9_]")
_GFM_ANCHOR = re.compile(r"""<a\s+(?:id|name)\s*=\s*(?:"[^"]+"|'[^']+')\s*>\s*</a>""", re.I)
_GFM_BLOCK_START = re.compile(r"^(?:#{1,6}(?:\s|$)|>|(?:[-+*]|[0-9]{1,9}[.)])(?:\s|$)|\|)")
_GFM_CONTAINER = re.compile(r"(?:>|(?:[-+*]|[0-9]{1,9}[.)])(?=[ \t]))[ \t]*")


def _gfm_quote_and_list(line: str) -> tuple[int, bool, str]:
    s = line.lstrip(" \t")
    q_depth, has_list, pos = 0, False, 0
    while marker := _GFM_CONTAINER.match(s, pos):
        if s[pos] == ">":
            q_depth += 1
        else:
            has_list = True
        pos = marker.end()
    return q_depth, has_list, s[pos:]


def _gfm_unprefixed(line: str) -> str:
    return _gfm_quote_and_list(line)[2]


def _is_gfm_table_delim_line(raw_line: str) -> bool:
    s = _gfm_unprefixed(raw_line).strip()
    if "|" not in s:
        return False
    has_outer = s.startswith("|") and s.endswith("|")
    inner = s[1:-1] if has_outer else s.strip("|")
    cells = [c.strip() for c in inner.split("|")]
    return bool(cells) and (len(cells) >= 2 or has_outer) and all(bool(re.fullmatch(r":?-+?", c) or re.fullmatch(r":?-+:?", c)) for c in cells)


def _strip_md_link_dests_for_emphasis(prose: str) -> str:
    out: list[str] = []
    i, n = 0, len(prose)
    while i < n:
        if prose[i] == "]" and i + 1 < n and prose[i + 1] == "(":
            parsed = _parse_balanced_md_dest(prose, i + 1)
            if parsed is not None:
                out.append("]()")
                i = parsed[1]
                continue
        out.append(prose[i])
        i += 1
    return "".join(out)


def _gfm_math_errors(body: str, *, inline: bool) -> Iterator[str]:
    if _GFM_ESCAPED_PUNCT.search(body):
        yield "反斜杠紧接 ASCII 标点会被 CommonMark 反转义"
    if _GFM_UNSUPPORTED_SPACE_MACRO.search(body):
        yield r"MathJax 不支持 \medspace 或 \thickspace，请改用 \thinspace 或 \quad"
    if re.search(r"(?:^|[})\]])_|\s_(?!\s)", body):
        yield "闭合标点或空白后的下划线两侧均须留空格"
    if "*" in body:
        yield r"裸星号须改用 \ast 或 \star"
    if re.search(r"<[A-Za-z!/?]", body):
        yield "小于号后须留空格以免解析为 HTML"
    if inline:
        if not body or body != body.strip():
            yield "行内公式为空或首尾有空白"
        if r"\begin{" in body:
            yield r"行内公式含 \begin{"


def _gfm_italic_math(prose: str) -> bool:
    """公式已折叠为单个美元符。剥离链接目标后按 CommonMark 6.2 左右侧翼规则配对单字符强调标记。"""
    clean = _strip_md_link_dests_for_emphasis(prose)
    opened: dict[str, list[int]] = {"*": [], "_": []}
    last_math = -1
    for token in re.finditer(r"(?m)^[ \t]{0,3}[*+-][ \t]|[*]+|_+|\$", clean):
        mark, pos = token.group(), token.start()
        if mark not in ("*", "_", "$") or core._has_odd_backslashes(clean, pos):
            continue
        if mark == "$":
            last_math = pos
            continue
        left = clean[pos - 1] if pos else " "
        right = clean[pos + 1 : pos + 2] or " "
        l_ws, r_ws = left.isspace(), right.isspace()
        l_punct = not l_ws and not left.isalnum()
        r_punct = not r_ws and not right.isalnum()
        left_flank = (not r_ws) and (not r_punct or l_ws or l_punct)
        right_flank = (not l_ws) and (not l_punct or r_ws or r_punct)
        if mark == "*":
            can_open, can_close = left_flank, right_flank
        else:
            can_open = left_flank and (not right_flank or l_punct)
            can_close = right_flank and (not left_flank or r_punct)
        stack = opened[mark]
        if can_close and stack:
            if stack.pop() < last_math:
                return True
        elif can_open:
            stack.append(pos)
    return False


def _gfm_inline_errors(line: str, *, in_table: bool = False) -> tuple[list[str], str]:
    errs: list[str] = []
    marks = [i for i, ch in enumerate(line) if ch == "$" and not core._has_odd_backslashes(line, i)]
    if len(marks) % 2:
        return ["行内美元符未配对"], line
    if not marks:
        return errs, line
    if any(marks[i] == marks[i - 1] + 1 for i in range(1, len(marks))):
        return ["禁止单行或空的 $$ 公式"], line
    parts: list[str] = []
    pos = 0
    pipe_in_math = False
    for start, end in zip(marks[::2], marks[1::2], strict=True):
        parts.extend((line[pos:start], "$"))
        pos = end + 1
        if start and (line[start - 1] in "（）()、，。：；！？【】《》“”‘’—" or _GFM_ASCII_WORD.match(line[start - 1])):
            errs.append("开美元符与前方标点或 ASCII 单词之间须留空格")
        if _GFM_ASCII_WORD.match(line, pos):
            errs.append("闭美元符与后方 ASCII 单词之间须留空格")
        body = line[start + 1:end]
        errs.extend(_gfm_math_errors(body, inline=True))
        pipe_in_math |= "|" in body
    parts.append(line[pos:])
    prose = "".join(parts)
    unp = _gfm_unprefixed(prose).strip()
    is_tbl_row = in_table or (unp.startswith("|") and unp.endswith("|") and len(unp) >= 2)
    if pipe_in_math and is_tbl_row:
        errs.append("表格行内公式含裸竖线")
    cells = re.split(r"(?<!\\)\|", unp) if is_tbl_row else [unp]
    if any(_gfm_italic_math(c) for c in cells):
        errs.append("单星号或单下划线斜体包裹行内公式")
    return errs, prose


def _check_gfm_math_and_layout(rel: str, txt: str, issues: list[str]) -> None:
    """保留源行号，先分离围栏与缩进代码块，再校验行间公式、表格与段落行内公式及独立 HTML 锚点。"""
    if rel == "CHANGELOG.md":
        txt = _extract_active_changelog_prefix(txt, re.compile(r"(?m)^##\s+\[8\.1\.0\]"))
    lines, offset = _md_body_lines(txt, skip_frontmatter=True)

    def report(i: int, reason: str) -> None:
        issues.append(f"GFM [{rel}:{offset + i + 1}] {reason}")

    # 列表标记后直接接引用时，将首行标记换成等宽缩进，使引用与续行采用同一列。
    list_quote = re.compile(r"^([ \t]*(?:(?:[-+*]|[0-9]{1,9}[.)])[ \t]+)+)(?=>)")
    scan_lines = [list_quote.sub(lambda m: " " * min(3, m.end()), line) for line in lines]
    records, _ = core._scan_commonmark_body_lines(scan_lines, offset + 1)
    visible: list[str] = []
    math_start: int | None = None
    nonempty = False
    for i, rec in enumerate(records):
        raw = lines[i]
        if math_start is not None:
            visible.append("")
            if rec["is_fence_delim"]:
                if not nonempty:
                    report(math_start, "math 围栏内容为空")
                if raw != raw.lstrip():
                    report(i, "math 闭围栏须顶层零缩进")
                if i + 1 < len(lines) and lines[i + 1].strip():
                    report(i, "math 围栏后须有空行")
                math_start = None
            else:
                nonempty |= bool(raw.strip())
            continue
        if (rec["in_fence"] and not rec["is_fence_delim"]) or rec.get("in_indented_code"):
            visible.append("")
            continue
        visible.append(rec["visible"])
        candidate = _gfm_unprefixed(raw if rec["is_fence_delim"] else rec["visible"])
        fence = re.fullmatch(r"(`{3,}|~{3,})(.*)", candidate)
        if fence and fence[2].strip().lower() == "math":
            if candidate != raw:
                report(i, "math 围栏须顶层零缩进，不能位于引用或列表中")
            elif rec["is_fence_delim"]:
                if i and lines[i - 1].strip():
                    report(i, "math 围栏前须有空行")
                math_start, nonempty = i, False
                visible[-1] = ""
    if math_start is not None:
        report(math_start, "math 围栏未闭合")

    masked = core._mask_inline_code_for_links("\n".join(visible)).split("\n")
    table_rows = [False] * len(masked)
    in_tbl, tbl_q = False, 0
    for i, ln in enumerate(masked):
        q_t, l_t, rest_t = _gfm_quote_and_list(ln)
        s = rest_t.strip()
        if not s:
            in_tbl = False
        elif not in_tbl and "|" in s and i + 1 < len(masked) and _is_gfm_table_delim_line(masked[i + 1]):
            q2, l2, _ = _gfm_quote_and_list(masked[i + 1])
            if q2 == q_t and not l2:
                in_tbl, tbl_q, table_rows[i] = True, q_t, True
        elif in_tbl and q_t == tbl_q and not l_t and (
            _is_gfm_table_delim_line(ln)
            or (core.extract_atx_heading(s) is None and not re.fullmatch(r"(?:[-*_][ \t]*){3,}", s))
        ):
            table_rows[i] = True
        else:
            in_tbl = False

    display: int | None = None
    para_buf: list[tuple[int, str]] = []
    para_qdepth = 0

    def flush_para() -> None:
        if len(para_buf) > 1 and any("$" in p for _, p in para_buf):
            if _gfm_italic_math("\n".join(p for _, p in para_buf)):
                report(para_buf[-1][0], "单星号或单下划线斜体包裹行内公式")
        para_buf.clear()

    for i, line in enumerate(masked):
        q_depth, is_list, raw_rest = _gfm_quote_and_list(line)
        content = raw_rest.rstrip()
        if content == "$$":
            flush_para()
            if line.rstrip() != "$$":
                report(i, "$$ 行须顶层零缩进，不能位于引用或列表中")
                continue
            if display is None:
                display, nonempty = i, False
                if i and lines[i - 1].strip():
                    report(i, "$$ 块前须有空行")
            else:
                if not nonempty:
                    report(display, "$$ 块内容为空")
                if i + 1 < len(lines) and lines[i + 1].strip():
                    report(i, "$$ 块后须有空行")
                display = None
            continue
        if display is not None:
            nonempty |= bool(line.strip())
            for reason in _gfm_math_errors(line, inline=False):
                report(i, reason)
            continue
        prose_line = line
        if "$" in line:
            errs, prose_line = _gfm_inline_errors(line, in_table=table_rows[i])
            for reason in dict.fromkeys(errs):
                report(i, reason)
        c_strip = content.strip()
        if not c_strip or table_rows[i] or core.extract_atx_heading(content.lstrip()) is not None or re.fullmatch(r"(?:[-*_][ \t]*){3,}", c_strip):
            flush_para()
        else:
            if is_list or (para_buf and q_depth > para_qdepth):
                flush_para()
            if not para_buf:
                para_qdepth = q_depth
            para_buf.append((i, _gfm_unprefixed(prose_line)))
        if _GFM_ANCHOR.fullmatch(line.strip()) and i + 1 < len(masked):
            nxt = masked[i + 1].lstrip()
            if _GFM_BLOCK_START.match(nxt) or ("|" in nxt and i + 2 < len(masked)
                    and re.fullmatch(r"[ \t:|-]+", masked[i + 2]) and "|" in masked[i + 2]):
                report(i, "独立 HTML 锚点与后续标题、表格、列表或引用之间须留空行")
    flush_para()
    if display is not None:
        report(display, "$$ 块未闭合")


def _check_docs_links_and_svgs(repo: Path) -> dict[str, Any]:
    """校验 AGENTS.md 字节预算、全仓 Markdown 相对文件、图片与引用链接及章节片段标识零断链，以及双域确定性静态 SVG 规范。"""
    issues: list[str] = []
    root_agents = repo / "AGENTS.md"
    if root_agents.is_file():
        root_agents_bytes = len(root_agents.read_bytes())
        if root_agents_bytes > 3584:
            issues.append(f"根目录 AGENTS.md UTF-8 字节数超限: {root_agents_bytes} > 3584")
    anchor_cache: dict[Path, set[str]] = {}
    repo_resolved = repo.resolve()
    docs_ignore = _IGNORE_DIRS - {".timestamps"}
    for md in sorted(repo.rglob("*.md")):
        if not md.is_file():
            continue
        if is_in_ignored_dir(md.relative_to(repo).parts, docs_ignore):
            continue
        rel = md.relative_to(repo).as_posix()
        txt = md.read_text(encoding="utf-8-sig", errors="replace")
        _check_gfm_math_and_layout(rel, txt, issues)
        raw_targets, unresolved_refs = extract_markdown_link_targets(txt)
        for bad_ref in unresolved_refs:
            issues.append(f"未定义的引用式链接 [{rel}] -> [{bad_ref}]")
        for raw in raw_targets:
            if raw.startswith(("http://", "https://", "mailto:", "file://", "conversation://", "//")):
                if raw.startswith("//"):
                    issues.append(f"断裂或协议相对外链 [{rel}] -> {raw}")
                continue
            if "#" in raw:
                path_part, frag = raw.split("#", 1)
            else:
                path_part, frag = raw, ""
            decoded_path = unquote(path_part)
            target = (md.parent / decoded_path).resolve() if decoded_path else md.resolve()
            if not target.is_relative_to(repo_resolved):
                issues.append(f"链接越出仓库根目录 [{rel}] -> {raw}")
                continue
            if not target.exists():
                issues.append(f"断裂链接 [{rel}] -> {raw}")
                continue
            if target.is_relative_to(repo_resolved) and is_in_ignored_dir(
                target.relative_to(repo_resolved).parts,
                docs_ignore,
                is_dir=target.is_dir(),
            ):
                issues.append(f"链接指向受忽略的临时或运行态目录 [{rel}] -> {raw}")
                continue
            if frag and target.suffix.lower() == ".md":
                anchors = anchor_cache.get(target)
                if anchors is None:
                    anchors = _collect_md_anchors(target)
                    anchor_cache[target] = anchors
                norm_frag = unquote(frag).strip().lower()
                if norm_frag and norm_frag not in anchors:
                    issues.append(f"断裂章节锚点 [{rel}] -> {raw}")

    assets_dir = repo / "docs" / "assets"
    expected_panoramas = (
        "axiom-machine-panorama.svg",
        "runtime-architecture-panorama.svg",
    )
    found_panoramas: list[str] = []
    for pname in expected_panoramas:
        pfile = assets_dir / pname
        if not pfile.is_file():
            issues.append(f"缺少双域确定性静态全貌 SVG: docs/assets/{pname}")
        else:
            found_panoramas.append(pname)

    if assets_dir.is_dir() and (repo / "CHARTER.md").is_file():
        extras = sorted(
            f.name for f in assets_dir.iterdir()
            if f.is_file() and f.name not in expected_panoramas
        )
        if extras:
            issues.append(f"docs/assets/ 仅允许存放两份静态全景 SVG，检出冗余或已退役资产: {extras}")

    svgs = [
        p for p in sorted(repo.rglob("*.svg"))
        if p.is_file() and not is_in_ignored_dir(p.relative_to(repo).parts, docs_ignore)
    ]
    for svg in svgs:
        rel = svg.relative_to(repo).as_posix()
        raw = svg.read_text(encoding="utf-8-sig")
        root_elem = None
        try:
            root_elem = ET.fromstring(raw)
        except ET.ParseError as exc:
            issues.append(f"SVG XML 解析失败 [{rel}]: {exc}")
        decoded_text = ""
        if root_elem is not None:
            if root_elem.tag not in ("svg", "{http://www.w3.org/2000/svg}svg"):
                issues.append(f"SVG 根元素非法 [{rel}]: {root_elem.tag}")
            raw_vb = (root_elem.attrib.get("viewBox") or "").strip(" \t\r\n")
            if not raw_vb or re.search(r"^,|,$|,[ \t\r\n]*,", raw_vb):
                issues.append(f"SVG 缺少有效 viewBox [{rel}]")
            else:
                vb = re.split(r"(?:[ \t\r\n]*,[ \t\r\n]*|[ \t\r\n]+)", raw_vb)
                if len(vb) != 4:
                    issues.append(f"SVG 缺少有效 viewBox [{rel}]")
                elif not all(_SVG_NUMBER_RE.fullmatch(x) for x in vb):
                    issues.append(f"SVG viewBox 含非数值项 [{rel}]")
                else:
                    vb_nums = [float(x) for x in vb]
                    if not all(math.isfinite(x) for x in vb_nums) or vb_nums[2] <= 0 or vb_nums[3] <= 0:
                        issues.append(f"SVG 缺少有效 viewBox [{rel}]")
            decoded_parts: list[str] = []
            lead_space_flagged = False
            css_ext_flagged = False
            for elem in root_elem.iter():
                ltag = _local_tag_name(elem.tag).lower()
                if ltag in ("script", "foreignobject", "iframe"):
                    issues.append(f"SVG 禁止包含可执行或外部嵌入标签 <{ltag}> [{rel}]")
                for attr_k, attr_v in elem.attrib.items():
                    ak_low = _local_tag_name(attr_k).lower()
                    av_raw = str(attr_v)
                    av_str = av_raw.strip().lower()
                    if ak_low.startswith("on"):
                        issues.append(f"SVG 禁止包含内联事件属性 {attr_k} [{rel}]")
                    if ak_low in ("href", "src") and av_str.startswith(
                        ("//", "http://", "https://", "ftp://", "javascript:", "vbscript:", "data:text/html")
                    ):
                        issues.append(f"SVG 禁止包含外链或脚本协议引用 ({attr_k}={attr_v!r}) [{rel}]")
                    if not css_ext_flagged and (_SVG_EXTERNAL_CSS_URL_RE.search(av_raw) or _SVG_CSS_IMPORT_RE.search(av_raw)):
                        issues.append(f"SVG 禁止包含外链或脚本协议引用 (CSS url() 或 @import) [{rel}]")
                        css_ext_flagged = True
                if elem.text:
                    decoded_parts.append(elem.text)
                if elem.tail:
                    decoded_parts.append(elem.tail)
                if not lead_space_flagged and elem.tag in ("text", "{http://www.w3.org/2000/svg}text"):
                    if elem.text and re.match(r"^[ \t]+\S", elem.text):
                        issues.append(f"SVG <text> 含前导空格缩进 [{rel}]")
                        lead_space_flagged = True
            decoded_text = "\n".join(decoded_parts)
            if not css_ext_flagged and (_SVG_EXTERNAL_CSS_URL_RE.search(decoded_text) or _SVG_CSS_IMPORT_RE.search(decoded_text)):
                issues.append(f"SVG 禁止包含外链或脚本协议引用 (CSS url() 或 @import) [{rel}]")
        elif _SVG_EXTERNAL_CSS_URL_RE.search(raw) or _SVG_CSS_IMPORT_RE.search(raw):
            issues.append(f"SVG 禁止包含外链或脚本协议引用 (CSS url() 或 @import) [{rel}]")
        if re.search(r"<text\b[^>]*>[ \t]+\S", raw):
            if not any(f"SVG <text> 含前导空格缩进 [{rel}]" == it for it in issues):
                issues.append(f"SVG <text> 含前导空格缩进 [{rel}]")
        low = raw.lower()
        decoded_low = decoded_text.lower()
        for tok in _SVG_RETIRED_TOKENS:
            if tok == "2M":
                if _SVG_2M_RE.search(raw) or _SVG_2M_RE.search(decoded_text):
                    issues.append(f"SVG 残留退役词 [{rel}]: {tok}")
            elif tok.lower() in low or tok.lower() in decoded_low:
                issues.append(f"SVG 残留退役词 [{rel}]: {tok}")
    return {"ok": not issues, "issues": issues, "svg_count": len(svgs), "panorama_count": len(found_panoramas)}


def _is_forbidden_tracked_runtime_path(rel_str: str, rel_parts: tuple[str, ...], active_ignore: set[str], is_dir: bool) -> bool:
    if is_in_ignored_dir(rel_parts, active_ignore | _RUNTIME_RECEIPT_DIRS, is_dir=is_dir):
        return True
    norm = rel_str.replace("\\", "/").lstrip("/")
    low = norm.lower()
    if low == "fleet_profile.local.json" or low.endswith("/fleet_profile.local.json"):
        return True
    if low.startswith(("template/user-guard/hooks/state/", "template/user-guard/hooks/logs/", ".tmp.drive", "diag-lock-")):
        return True
    if "/state/receipts/" in f"/{low}":
        return True
    return False


def _first_non_fenced_changelog_version(changelog_text: str) -> str | None:
    raw_non_fenced = "\n".join(_iter_non_fenced_md_lines(changelog_text, skip_frontmatter=False))
    for line in _strip_md_html_comments(raw_non_fenced).split("\n"):
        m = re.match(r"^##\s+\[([^\]]+)\]", line)
        if m:
            return m.group(1).strip()
    return None


def _extract_top_level_cff_versions(citation_text: str) -> list[str]:
    versions: list[str] = []
    for raw_ln in citation_text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        m = re.match(r"^version[ \t]*:[ \t]*(.*?)[ \t]*$", raw_ln)
        if not m:
            continue
        val = m.group(1)
        if not val:
            versions.append("")
            continue
        if val[0] in ('"', "'"):
            q = val[0]
            end_q = val.find(q, 1)
            if end_q < 0:
                versions.append(val)
                continue
            inner = val[1:end_q]
            tail = val[end_q + 1 :].strip()
            if tail and not tail.startswith("#"):
                versions.append(val)
                continue
            versions.append(inner)
        else:
            val_no_comment = re.sub(r"[ \t]+#.*$", "", val).strip()
            versions.append(val_no_comment)
    return versions


def _check_version_and_asset_manifest(repo: Path) -> dict[str, Any]:
    """以顶层 VERSION 为唯一单源基准核对 plugin.json、CITATION.cff、CHANGELOG.md 与 asset-licenses.json。"""
    issues: list[str] = []
    if not (repo / "CHARTER.md").is_file():
        issues.append("缺少根目录总纲 CHARTER.md")

    repo_resolved = repo.resolve()
    active_ignore = _IGNORE_DIRS - {".timestamps"}
    if (repo_resolved / ".git").exists():
        git_env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        git_env["GIT_CEILING_DIRECTORIES"] = str(repo_resolved.parent)
        try:
            raw_tracked = subprocess.check_output(
                ["git", "-c", f"safe.directory={repo_resolved.as_posix()}", "--no-optional-locks", "ls-files", "--cached", "-z"],
                cwd=repo_resolved,
                stderr=subprocess.PIPE,
                timeout=10,
                env=git_env,
            )
            tracked: set[str] = set()
            for entry in raw_tracked.split(b"\0"):
                if not entry:
                    continue
                rel_str = entry.decode("utf-8", errors="backslashreplace")
                rel_parts = tuple(part for part in rel_str.split("/") if part)
                if _is_forbidden_tracked_runtime_path(
                    rel_str, rel_parts, active_ignore, (repo_resolved / rel_str).is_dir()
                ):
                    tracked.add(rel_str)
            if tracked:
                issues.append(f"临时或私有证据及运行态回执目录文件已纳入版本控制: {sorted(tracked)}")
        except subprocess.CalledProcessError as exc:
            err_detail = (exc.stderr or b"").decode("utf-8", errors="backslashreplace").strip()
            suffix = f" ({err_detail})" if err_detail else ""
            issues.append(f"无法核查临时或私有证据目录的 Git 跟踪状态: {exc}{suffix}")
        except (OSError, subprocess.SubprocessError) as exc:
            issues.append(f"无法核查临时或私有证据目录的 Git 跟踪状态: {exc}")

    repo_ver = ""
    try:
        repo_ver = core.read_repo_version(repo)
    except (OSError, ValueError) as exc:
        issues.append(f"顶层 VERSION 单源读取失败: {exc}")

    plugin_path = repo / "template" / "user-guard" / "plugin.json"
    plugin_ver = ""
    if not plugin_path.is_file():
        issues.append("缺少 template/user-guard/plugin.json")
    else:
        try:
            plugin_obj = json.loads(plugin_path.read_text(encoding="utf-8-sig"))
        except ValueError as exc:
            issues.append(f"template/user-guard/plugin.json 非合法 JSON: {exc}")
            plugin_obj = {}
        if not isinstance(plugin_obj, dict):
            issues.append("template/user-guard/plugin.json 顶层必须为 JSON 对象")
            plugin_obj = {}
        else:
            extra_keys = sorted(set(plugin_obj.keys()) - ALLOWED_PLUGIN_JSON_KEYS)
            if extra_keys:
                issues.append(f"template/user-guard/plugin.json 含非官方顶层字段: {extra_keys}")
            plugin_ver = str(plugin_obj.get("version") or "").strip()
            if repo_ver and plugin_ver != repo_ver:
                issues.append(f"template/user-guard/plugin.json 版本 ({plugin_ver}) 与 VERSION ({repo_ver}) 不一致")
            p_desc = plugin_obj.get("description")
            if isinstance(p_desc, str) and len(p_desc) > 160:
                issues.append(f"template/user-guard/plugin.json description 超过 160 字符上限: {len(p_desc)}")
            p_prompts = plugin_obj.get("suggestedPrompts")
            if p_prompts is not None and (not isinstance(p_prompts, list) or len(p_prompts) > 3):
                issues.append("template/user-guard/plugin.json suggestedPrompts 须为不超过 3 项的列表")

    target_ver = repo_ver or plugin_ver
    changelog_path = repo / "CHANGELOG.md"
    citation_path = repo / "CITATION.cff"
    if not changelog_path.is_file():
        issues.append("缺少 CHANGELOG.md")
    else:
        changelog = changelog_path.read_text(encoding="utf-8-sig")
        first_ver = _first_non_fenced_changelog_version(changelog)
        if not first_ver or (target_ver and first_ver != target_ver):
            found_ver = first_ver if first_ver else "无"
            issues.append(f"CHANGELOG.md 最新版本节 ({found_ver}) 与 VERSION ({target_ver}) 不一致")

    if not citation_path.is_file():
        issues.append("缺少 CITATION.cff")
    else:
        citation = citation_path.read_text(encoding="utf-8-sig")
        cff_versions = _extract_top_level_cff_versions(citation)
        if len(cff_versions) > 1:
            issues.append(f"CITATION.cff 存在重复或冲突的顶层 version 字段: {cff_versions}")
        elif not cff_versions or (target_ver and cff_versions[0] != target_ver):
            issues.append(f"CITATION.cff 版本号与 VERSION ({target_ver}) 不一致")

    al_path = repo / "asset-licenses.json"
    if not al_path.is_file():
        issues.append("缺少 asset-licenses.json")
    else:
        try:
            al = json.loads(al_path.read_text(encoding="utf-8-sig"))
            if not isinstance(al, dict):
                raise ValueError("顶层必须为 JSON 对象")
            for key in ("source_extensions", "project_files"):
                if key == "source_extensions" and key not in al:
                    continue
                items = al.get(key)
                if not isinstance(items, list) or not all(isinstance(x, str) and x for x in items):
                    raise ValueError(f"{key} 必须为字符串列表")
        except (OSError, ValueError) as exc:
            issues.append(f"asset-licenses.json 校验失败: {exc}")
            al = {}
        src_exts = {ext.lower() for ext in al.get("source_extensions") or []}
        unexpected_src_exts = sorted(src_exts - _ALLOWED_SOURCE_EXTS)
        if unexpected_src_exts:
            issues.append(f"asset-licenses.json source_extensions 含非源码扩展名: {unexpected_src_exts}")
        project_files_set = set(al.get("project_files") or [])
        listed = set(project_files_set)
        actual_non_src = {p.relative_to(repo).as_posix() for p in _managed_files(repo) if p.suffix.lower() not in src_exts}

        excluded_map = al.get("excluded_from_project_license", {})
        if not isinstance(excluded_map, dict):
            issues.append("asset-licenses.json 的 excluded_from_project_license 必须为 JSON 对象")
        else:
            overlap = sorted(project_files_set & set(excluded_map.keys()))
            if overlap:
                issues.append(
                    f"asset-licenses.json 的 project_files 与 excluded_from_project_license 禁止存在交集: {overlap}"
                )
            for rel_path, meta in sorted(excluded_map.items()):
                if not isinstance(meta, dict):
                    issues.append(f"asset-licenses.json 排除项 [{rel_path}] 必须为含 sha256 的 JSON 对象")
                    continue
                expected_sha = meta.get("sha256")
                if not isinstance(expected_sha, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_sha):
                    issues.append(f"asset-licenses.json 排除项 [{rel_path}] 的 sha256 缺失或非 64 位小写十六进制字符串")
                    continue
                if rel_path not in actual_non_src:
                    issues.append(f"asset-licenses.json 排除项 [{rel_path}] 不存在或不属于受管非源码文件")
                    continue
                try:
                    actual_sha = hashlib.sha256((repo / rel_path).read_bytes()).hexdigest()
                except OSError as exc:
                    issues.append(f"asset-licenses.json 排除项 [{rel_path}] 无法读取以核对 sha256 ({type(exc).__name__})")
                    continue
                if actual_sha != expected_sha:
                    issues.append(
                        f"asset-licenses.json 摘要不一致 [{rel_path}]: 声明 {expected_sha[:12]} != 实测 {actual_sha[:12]}"
                    )
                else:
                    listed.add(rel_path)

        missing = sorted(actual_non_src - listed)
        stale = sorted(listed - actual_non_src)
        if missing:
            issues.append(f"asset-licenses.json 漏登非源码文件: {missing}")
        if stale:
            issues.append(f"asset-licenses.json 含已不存在的废项: {stale}")

    tpl_dir = repo / "template"
    if tpl_dir.is_dir():
        stray_locals = [
            p.relative_to(repo).as_posix()
            for p in tpl_dir.rglob("fleet_profile.local.json")
        ]
        if stray_locals:
            issues.append(f"template/ 下禁止保留私有覆盖文件: {stray_locals}")
    return {"ok": not issues, "version": target_ver, "issues": issues}


def _has_non_synthetic_pem_private_key(txt: str) -> bool:
    """识别非合成占位的真实 PEM 私钥块（即使位于 `tests/fixtures/` 亦严格阻断）。"""
    pem_hdr_pat = dict(_PRIVACY_PATTERNS)["private_key_block"]
    if not pem_hdr_pat.search(txt):
        return False
    for m in _PEM_FULL_OR_HEAD_RE.finditer(txt):
        body = m.group(1).replace("\\n", "").replace("\\r", "")
        compact = re.sub(r"\s+", "", body)
        low_compact = compact.lower()
        is_short_synthetic = len(compact) < 160 and any(mk in low_compact for mk in _SYNTHETIC_PEM_MARKERS)
        if not is_short_synthetic:
            return True
    return False


def _check_privacy_and_redaction(repo: Path) -> dict[str, Any]:
    """扫描全仓受管模板、源码、夹具与文档，确保零宿主机真实用户名绝对路径或真实私钥与凭据泄漏。"""
    issues: list[str] = []
    skip_code_test_files = {
        "tests/test_repo_hygiene.py",
        "tests/test_history.py",
        "tests/test_history_extra.py",
        "tests/test_l0_extra.py",
        "tests/test_l1_continuity.py",
        "tests/test_l1_extra.py",
        "tests/test_l2_interop.py",
        "tests/test_l2_extra.py",
        "tests/test_l3_extra.py",
        "tests/test_axioms_extra.py",
    }
    synthetic_token_fixtures = {
        "tests/fixtures/history/state_attacks.json",
        "tests/fixtures/l1/wire_attacks.json",
        "tests/fixtures/l2/stream_and_r6_attacks.json",
        "tests/fixtures/l3/deploy_and_render_attacks.json",
    }
    for f in _managed_files(repo):
        rel = f.relative_to(repo).as_posix()
        if rel in skip_code_test_files or (f.name == "fleet_profile.local.json" and not rel.startswith("template/")):
            continue
        if f.suffix:
            if f.suffix.lower() not in _PRIVACY_TEXT_EXTS:
                continue
            txt = f.read_text(encoding="utf-8-sig", errors="replace")
        else:
            raw = f.read_bytes()
            if b"\x00" in raw:
                continue
            txt = raw.decode("utf-8-sig", errors="replace")

        if rel in synthetic_token_fixtures or rel.startswith("tests/fixtures/"):
            if _has_non_synthetic_pem_private_key(txt):
                issues.append(f"脱敏违规 [{rel}]: private_key_block")
            if rel in synthetic_token_fixtures:
                continue
            for label, pat in _PRIVACY_PATTERNS:
                if label == "private_key_block":
                    continue
                if pat.search(txt):
                    issues.append(f"脱敏违规 [{rel}]: {label}")
            continue

        for label, pat in _PRIVACY_PATTERNS:
            if pat.search(txt):
                issues.append(f"脱敏违规 [{rel}]: {label}")
    return {"ok": not issues, "issues": issues}


_WIN_CMD_PCT_ESCAPE = "%%__CD__:~,0%"

CLAUDE_ALLOWED_TOP_KEYS: frozenset[str] = frozenset({
    "name",
    "description",
    "tools",
    "disallowedTools",
    "model",
    "permissionMode",
    "maxTurns",
    "omitClaudeMd",
})
CLAUDE_ALLOWED_READONLY_TOOLS: frozenset[str] = frozenset({"Read", "Grep", "Glob"})
CLAUDE_REQUIRED_DISALLOWED_TOOLS: frozenset[str] = frozenset({
    "Write",
    "Edit",
    "MultiEdit",
    "NotebookEdit",
    "Bash",
    "Agent",
    "WebFetch",
    "WebSearch",
})
OPENCODE_ALLOWED_TOP_KEYS: frozenset[str] = frozenset({
    "name",
    "description",
    "mode",
    "hidden",
    "permission",
})
CODEX_ALLOWED_TOP_KEYS: frozenset[str] = frozenset({
    "name",
    "description",
    "model_reasoning_effort",
    "sandbox_mode",
    "developer_instructions",
    "features",
})
CODEX_CLEAN_FORBIDDEN_TRUE_FEATURES: frozenset[str] = frozenset({
    "shell_tool",
    "request_permissions_tool",
    "browser_use",
    "computer_use",
    "apps",
    "plugins",
    "memories",
    "apply_patch_freeform",
    "unified_exec",
})

CLEAN_CARD_FORBIDDEN_CFD_TERMS: tuple[str, ...] = (
    "Roe",
    "HLLC",
    "AUSM",
    "WENO",
    "MUSCL",
    "Navier-Stokes",
    "SIMPLE",
    "PISO",
    "PIMPLE",
    "Lax-Friedrichs",
    "Godunov",
    "SUPG",
    "Crank-Nicolson",
    "k-epsilon",
    "k-omega",
)

_POSIX_DOUBLE_QUOTE_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r'"[^"]*`[^"]*"'),
    re.compile(r'"[^"]*\$\([^"]*"'),
    re.compile(r'"[^"]*\$[A-Za-z_{][^"]*"'),
)


def _extract_sample_hook_command(client: str, h_obj: Any) -> str | None:
    section = "user-guard-lifecycle" if client == "antigravity" else "hooks"
    events = h_obj.get(section) if isinstance(h_obj, dict) else None
    entries = events.get("SessionStart") if isinstance(events, dict) else None
    if not isinstance(entries, list) or not entries or not isinstance(entries[0], dict):
        return None
    if client != "antigravity":
        entries = entries[0].get("hooks")
        if not isinstance(entries, list) or not entries or not isinstance(entries[0], dict):
            return None
    cmd = entries[0].get("command")
    return cmd if isinstance(cmd, str) else None


def _extract_skill_frontmatter_description(raw_text: str) -> str | None:
    norm = raw_text.replace("\r\n", "\n").replace("\r", "\n")
    m_fm = re.match(r"^---\n([\s\S]*?)\n---\n", norm)
    if not m_fm:
        return None
    desc_lines: list[str] = []
    in_desc = False
    for ln in m_fm.group(1).splitlines():
        if ln.startswith("description:"):
            in_desc = True
            tail = ln.split(":", 1)[1].strip()
            if tail not in ("", ">", ">-", "|", "|-"):
                if tail.startswith('"') and tail.endswith('"'):
                    try:
                        desc_lines.append(str(json.loads(tail)))
                    except ValueError:
                        desc_lines.append(tail.strip('"'))
                else:
                    desc_lines.append(tail.strip("'"))
        elif in_desc:
            if ln.startswith((" ", "\t")):
                desc_lines.append(ln.strip())
            else:
                in_desc = False
    joined = " ".join(x for x in desc_lines if x).strip()
    return joined or None


def _split_frontmatter_and_body(raw_text: str) -> tuple[str, str]:
    norm = raw_text.replace("\r\n", "\n").replace("\r", "\n")
    if not norm.startswith("---\n"):
        return "", norm
    end_idx = norm.find("\n---\n", 4)
    if end_idx < 0:
        return "", norm
    return norm[4:end_idx], norm[end_idx + 5:]


def _has_forbidden_yaml_char(text: str) -> bool:
    return any(
        ch not in ("\t", "\n")
        and (
            unicodedata.category(ch) in ("Cc", "Cf", "Cs", "Zl", "Zp")
            or (ch.isspace() and ch not in (" ", "\t", "\n"))
        )
        for ch in text
    )


_YAML_DQ_ESCAPES: dict[str, str] = {
    "0": "\x00",
    "a": "\x07",
    "b": "\x08",
    "t": "\t",
    "\t": "\t",
    "n": "\n",
    "v": "\x0b",
    "f": "\x0c",
    "r": "\r",
    "e": "\x1b",
    " ": " ",
    '"': '"',
    "/": "/",
    "\\": "\\",
    "N": "\x85",
    "_": "\xa0",
    "L": "\u2028",
    "P": "\u2029",
}
_HEX_CHARS: frozenset[str] = frozenset("0123456789abcdefABCDEF")
_YAML_PLAIN_FORBIDDEN_INITIAL: frozenset[str] = frozenset("|>[{}]&*!%@`\"',#")


def _decode_yaml_double_quoted(s_atom: str) -> str | None:
    if len(s_atom) < 2 or s_atom[0] != '"' or s_atom[-1] != '"':
        return None
    out: list[str] = []
    idx = 1
    closed = False
    n_len = len(s_atom)
    while idx < n_len:
        ch = s_atom[idx]
        if ch == '"':
            if idx != n_len - 1:
                return None
            closed = True
            break
        if ch == "\\":
            idx += 1
            if idx >= n_len:
                return None
            esc = s_atom[idx]
            if esc in _YAML_DQ_ESCAPES:
                out.append(_YAML_DQ_ESCAPES[esc])
                idx += 1
            elif esc in ("x", "u", "U"):
                width = 2 if esc == "x" else (4 if esc == "u" else 8)
                hex_part = s_atom[idx + 1 : idx + 1 + width]
                if len(hex_part) != width or any(c not in _HEX_CHARS for c in hex_part):
                    return None
                cp = int(hex_part, 16)
                if cp > 0x10FFFF or 0xD800 <= cp <= 0xDFFF:
                    return None
                out.append(chr(cp))
                idx += 1 + width
            else:
                return None
        else:
            out.append(ch)
            idx += 1
    if not closed:
        return None
    decoded = "".join(out)
    if any(c in ("\r", "\n", "\t") for c in decoded) or _has_forbidden_yaml_char(decoded):
        return None
    return decoded


def _decode_yaml_single_quoted(s_atom: str) -> str | None:
    if re.fullmatch(r"'(?:''|[^'])*'", s_atom) is None:
        return None
    decoded = s_atom[1:-1].replace("''", "'")
    if any(c in ("\r", "\n", "\t") for c in decoded) or _has_forbidden_yaml_char(decoded):
        return None
    return decoded


def _unquote_yaml_atom(raw_atom: str) -> str:
    s_atom = raw_atom.strip(" \t")
    if s_atom.startswith('"'):
        decoded = _decode_yaml_double_quoted(s_atom)
        return decoded if decoded is not None else s_atom
    if s_atom.startswith("'"):
        decoded = _decode_yaml_single_quoted(s_atom)
        return decoded if decoded is not None else s_atom
    return s_atom


def _is_invalid_yaml_scalar(raw_val: str) -> bool:
    s_val = raw_val.strip(" \t")
    if not s_val:
        return False
    if s_val[0] == '"':
        return _decode_yaml_double_quoted(s_val) is None
    if s_val[0] == "'":
        return _decode_yaml_single_quoted(s_val) is None
    if s_val == "~" or s_val[0] in _YAML_PLAIN_FORBIDDEN_INITIAL or re.match(r"^[-?:](?:[ \t]|$)", s_val) or s_val.lower() in ("null", ".nan", ".inf", "+.inf", "-.inf"):
        return True
    return re.search(r"(?:[ \t]#|:(?:[ \t]|$))", s_val) is not None


def _strip_yaml_inline_comment(raw_line: str) -> tuple[str, bool]:
    """剥离 YAML 单行中位于闭合单双引号外部的行内注释，并返回引号是否正常闭合。"""
    in_single = False
    in_double = False
    escaped = False
    at_token_start = True
    seen_kv_colon = False
    bracket_depth = 0
    idx = 0
    n_len = len(raw_line)
    while idx < n_len:
        ch = raw_line[idx]
        if escaped:
            escaped = False
            idx += 1
            continue
        if in_double:
            if ch == "\\":
                escaped = True
            elif ch == '"':
                in_double = False
            idx += 1
            continue
        if in_single:
            if ch == "'":
                if idx + 1 < n_len and raw_line[idx + 1] == "'":
                    idx += 2
                    continue
                in_single = False
            idx += 1
            continue
        if ch in (" ", "\t"):
            idx += 1
            continue
        if ch == "#" and (idx == 0 or raw_line[idx - 1] in (" ", "\t")):
            return raw_line[:idx].rstrip(" \t"), True
        if at_token_start and ch in ('"', "'"):
            if ch == '"':
                in_double = True
            else:
                in_single = True
            at_token_start = False
            idx += 1
            continue
        if at_token_start and ch == "[":
            bracket_depth += 1
            idx += 1
            continue
        if bracket_depth > 0 and ch == "]":
            bracket_depth -= 1
            at_token_start = False
            idx += 1
            continue
        if bracket_depth > 0 and ch == ",":
            at_token_start = True
            idx += 1
            continue
        if (
            not seen_kv_colon
            and bracket_depth == 0
            and ch == ":"
            and (idx + 1 == n_len or raw_line[idx + 1] in (" ", "\t"))
        ):
            seen_kv_colon = True
            at_token_start = True
            idx += 1
            continue
        at_token_start = False
        idx += 1
    if in_single or in_double or escaped:
        return raw_line.rstrip(" \t"), False
    return raw_line.rstrip(" \t"), True


def _parse_agy_tools_flow_list(fm: str) -> tuple[list[str], bool]:
    m = re.search(r"(?m)^tools:[ \t]*(.+?)[ \t]*$", fm)
    if not m:
        return [], False
    raw = m.group(1)
    if not (raw.startswith("[") and raw.endswith("]")):
        return [], False
    inner = raw[1:-1].strip(" \t")
    if not inner or "[" in inner or "]" in inner:
        return [], False
    items: list[str] = []
    for part in inner.split(","):
        tok = part.strip(" \t")
        if not tok:
            return [], False
        if tok[0] in ('"', "'") or tok[-1] in ('"', "'"):
            dec = _decode_yaml_double_quoted(tok) if tok[0] == '"' else (_decode_yaml_single_quoted(tok) if tok[0] == "'" else None)
            if dec is None:
                return [], False
            tok = dec
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]+", tok):
            return [], False
        items.append(tok)
    return items, bool(items)


def _check_readonly_cards_contracts(
    client: str,
    plat: str,
    mode_tag: str,
    cfiles: dict[str, bytes],
) -> list[str]:
    """核验四端（antigravity、codex、claude、opencode）四张 readonly-* 卡片的权限隔离、巨型网格防爆与净室去领域化约束。"""
    issues: list[str] = []
    if client == "dsh":
        return issues

    card_ext = ".toml" if client == "codex" else ".md"
    card_stems = ("readonly-auditor", "readonly-collaborator", "readonly-reader", "readonly-clean")
    expected_cards = {f"agents/{stem}{card_ext}" for stem in card_stems}
    agent_cards = {rel for rel in cfiles if rel.startswith("agents/")}
    leaked_peers = sorted(rel for rel in agent_cards if Path(rel).name.startswith("peer-"))
    if leaked_peers:
        issues.append(f"{client}/{plat}/{mode_tag} 禁止分发已退役的 peer-* 包装卡片: {leaked_peers}")
    if agent_cards != expected_cards:
        issues.append(
            f"{client}/{plat}/{mode_tag} 代理卡片集合须恰为四张原生只读与净室卡: actual={sorted(agent_cards)}"
        )

    for stem in card_stems:
        crel = f"agents/{stem}{card_ext}"
        if crel not in cfiles:
            continue
        card = f"{plat}/{mode_tag}/{crel}"
        ctxt = cfiles[crel].decode("utf-8", errors="replace")

        for mesh_ext in (".vtk", ".cgns", ".h5"):
            if mesh_ext not in ctxt:
                issues.append(f"{client}/{card} 缺少巨型网格与二进制场文件读取保护 ({mesh_ext})")

        if stem == "readonly-clean":
            for cfd_term in CLEAN_CARD_FORBIDDEN_CFD_TERMS:
                if re.search(rf"(?<![A-Za-z]){re.escape(cfd_term)}(?![A-Za-z])", ctxt):
                    issues.append(
                        f"{client}/{card} 无先验独立只读审查卡须保持领域无关，禁止硬编码特定离散算子术语 '{cfd_term}'"
                    )

        if client == "antigravity":
            fm, _ = _split_frontmatter_and_body(ctxt)
            fm_no_desc = "\n".join(
                ln for ln in fm.splitlines() if not ln.lstrip().startswith("description:")
            )
            agy_tools, agy_tools_ok = _parse_agy_tools_flow_list(fm)
            if not agy_tools_ok:
                issues.append(f"Antigravity 卡片 tools 必须为非空工具名字符串列表（禁止裸字符串或单字符拆分） ({card})")
            if "finish" in agy_tools or re.search(r"(?<![A-Za-z0-9_-])finish(?![A-Za-z0-9_-])", fm_no_desc):
                issues.append(f"Antigravity 卡片禁止包含未映射挂起工具 finish ({card})")
            if "search_web" in agy_tools or re.search(r"(?<![A-Za-z0-9_-])search_web(?![A-Za-z0-9_-])", fm_no_desc):
                issues.append(f"Antigravity 只读卡片禁止授予外部联网工具 search_web ({card})")
            if not re.search(r"(?m)^subagent:\s*true\s*$", fm) or not re.search(r"(?m)^mainAgent:\s*false\s*$", fm):
                issues.append(f"Antigravity 卡片须声明 subagent: true 与 mainAgent: false ({card})")
            if not re.search(r"(?m)^inheritMcp:\s*false\s*$", fm):
                issues.append(f"Antigravity 四张只读卡片均须显式声明 inheritMcp: false ({card})")
            if stem == "readonly-clean" and not re.search(r"(?m)^inheritCustomizations:\s*false\s*$", fm):
                issues.append(f"Antigravity readonly-clean.md 须声明 inheritCustomizations: false ({plat}/{mode_tag})")

        elif client == "codex":
            try:
                parsed_toml = tomllib.loads(ctxt)
            except Exception as exc:
                issues.append(f"Codex 卡片 TOML 语法错误 ({card}): {exc}")
            else:
                if parsed_toml.get("sandbox_mode") != "read-only":
                    issues.append(f"Codex 卡片 sandbox_mode 必须为 read-only ({card})")
                if "model" in parsed_toml:
                    issues.append(f"Codex 卡片必须继承父会话模型，禁止硬编码 model ({card})")
                extra_cx_top = sorted(set(parsed_toml.keys()) - CODEX_ALLOWED_TOP_KEYS)
                if extra_cx_top:
                    issues.append(f"Codex 只读卡片包含未授权顶层配置或写权限字段 {extra_cx_top} ({card})")
                if "features" in parsed_toml:
                    feats = parsed_toml.get("features")
                    if not isinstance(feats, dict):
                        issues.append(f"Codex 卡片 features 必须为 TOML 表 ({card})")
                    elif stem == "readonly-clean":
                        bad_feats = sorted(
                            fk for fk, fv in feats.items()
                            if (
                                (fk in CODEX_CLEAN_FORBIDDEN_TRUE_FEATURES and fv is not False)
                                or (re.search(r"(?:shell|exec|write|patch|edit|perm|browser|computer)", str(fk), re.I) and fv is not False)
                            )
                        )
                        if bad_feats:
                            issues.append(f"Codex readonly-clean.toml 禁止启用写命令或外部执行特性 {bad_feats} ({card})")

        elif client == "claude":
            fm, _ = _split_frontmatter_and_body(ctxt)
            cl_kv: dict[str, str] = {}
            dup_cl_keys: list[str] = []
            bad_cl_lines = _has_forbidden_yaml_char(fm)
            for raw_ln in fm.split("\n"):
                clean_ln, quotes_ok = _strip_yaml_inline_comment(raw_ln)
                if not quotes_ok:
                    bad_cl_lines = True
                    continue
                if not clean_ln.strip(" \t"):
                    continue
                if clean_ln[0] in (" ", "\t"):
                    bad_cl_lines = True
                    continue
                m_top = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*)[ \t]*:[ \t]+(.+?)[ \t]*$", clean_ln)
                if not m_top:
                    bad_cl_lines = True
                    continue
                k_top, v_top = m_top.group(1), m_top.group(2)
                if not (k_top in ("tools", "disallowedTools") and v_top.startswith("[") and v_top.endswith("]")):
                    if _is_invalid_yaml_scalar(v_top):
                        bad_cl_lines = True
                if k_top in cl_kv:
                    dup_cl_keys.append(k_top)
                cl_kv[k_top] = v_top
            if bad_cl_lines:
                issues.append(f"Claude 卡片 frontmatter 存在非法缩进、空值或未闭合引号 ({card})")
            if dup_cl_keys:
                issues.append(
                    f"Claude 卡片 frontmatter 存在重复顶层键 {sorted(set(dup_cl_keys))} ({card})"
                )

            def _parse_claude_tools(raw_val: str) -> tuple[set[str], bool]:
                s_raw = raw_val.strip(" \t")
                if not s_raw:
                    return set(), False
                if s_raw.startswith("[") and s_raw.endswith("]"):
                    inner = s_raw[1:-1].strip(" \t")
                    if not inner or "[" in inner or "]" in inner:
                        return set(), False
                    raw_tokens = inner.split(",")
                    allow_quoted_item = True
                else:
                    if s_raw[0] in ('"', "'") or s_raw[-1] in ('"', "'") or "[" in s_raw or "]" in s_raw:
                        return set(), False
                    raw_tokens = s_raw.split(",")
                    allow_quoted_item = False
                parsed: set[str] = set()
                for raw_tok in raw_tokens:
                    tok = raw_tok.strip(" \t")
                    if not tok:
                        return set(), False
                    if tok[0] in ('"', "'") or tok[-1] in ('"', "'"):
                        if not allow_quoted_item:
                            return set(), False
                        dec = (
                            _decode_yaml_double_quoted(tok)
                            if tok[0] == '"'
                            else (_decode_yaml_single_quoted(tok) if tok[0] == "'" else None)
                        )
                        if dec is None:
                            return set(), False
                        tok = dec
                    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_.-]+", tok):
                        return set(), False
                    parsed.add(tok)
                return parsed, bool(parsed)

            dis_set, dis_ok = _parse_claude_tools(cl_kv.get("disallowedTools", ""))
            missing_dis = sorted(CLAUDE_REQUIRED_DISALLOWED_TOOLS - dis_set)
            if not dis_ok or missing_dis:
                issues.append(f"Claude 卡片 disallowedTools 格式非法或缺少禁用项 {missing_dis} ({card})")
            if "tools" not in cl_kv:
                issues.append(f"Claude 卡片必须显式声明 tools 受控白名单 ({card})")
            else:
                tool_set, tools_ok = _parse_claude_tools(cl_kv["tools"])
                extra_tools = sorted(tool_set - CLAUDE_ALLOWED_READONLY_TOOLS)
                if not tools_ok or not tool_set or extra_tools:
                    issues.append(
                        f"Claude 只读卡片 tools 格式非法或含未授权工具 {extra_tools} ({card})"
                    )
                elif not (tool_set - dis_set):
                    issues.append(f"Claude 卡片允许工具集扣除 disallowedTools 后不能为空 ({card})")
            extra_cl_top = sorted(set(cl_kv) - CLAUDE_ALLOWED_TOP_KEYS)
            if extra_cl_top:
                issues.append(f"Claude 卡片 frontmatter 含未授权顶层键 {extra_cl_top} ({card})")
            raw_nm = cl_kv.get("name", "").strip(" \t")
            unq_nm = _unquote_yaml_atom(raw_nm)
            if "name" not in cl_kv or not unq_nm or unq_nm != unq_nm.strip() or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]*", unq_nm):
                issues.append(f"Claude 卡片必须声明合法非空顶层 name ({card})")
            if "description" in cl_kv and _unquote_yaml_atom(cl_kv["description"]).strip(" \t") == "":
                issues.append(f"Claude 卡片顶层 description 不得为空 ({card})")
            if "model" in cl_kv:
                unq_md = _unquote_yaml_atom(cl_kv["model"])
                if not unq_md or unq_md != unq_md.strip():
                    issues.append(f"Claude 卡片顶层 model 不得为空或含首尾空白 ({card})")
            if cl_kv.get("maxTurns", "").strip(" \t") != "35":
                issues.append(f"Claude 卡片 maxTurns 必须为 35 ({card})")
            raw_pm = cl_kv.get("permissionMode", "").strip(" \t")
            if not raw_pm or _unquote_yaml_atom(raw_pm) != "dontAsk":
                issues.append(f"Claude 卡片必须显式声明 permissionMode: dontAsk ({card})")
            if "omitClaudeMd" in cl_kv and cl_kv["omitClaudeMd"].strip(" \t") not in ("true", "false"):
                issues.append(f"Claude 卡片 omitClaudeMd 必须为布尔字面量 ({card})")
            if stem == "readonly-clean" and cl_kv.get("omitClaudeMd", "").strip(" \t") != "true":
                issues.append(f"Claude readonly-clean.md 须声明 omitClaudeMd: true ({plat}/{mode_tag})")

        elif client == "opencode":
            fm, _ = _split_frontmatter_and_body(ctxt)
            top_keys_seen: set[str] = set()
            top_raw_kv: dict[str, str] = {}
            dup_top_keys: set[str] = set()
            perm_order: list[str] = []
            perm_vals: dict[str, list[str]] = {}
            read_items: list[tuple[int, str, str]] = []
            in_perm = False
            sub_map_key: str | None = None
            legacy_oc_array = False
            bad_oc_syntax = _has_forbidden_yaml_char(fm)
            for lno, raw_ln in enumerate(fm.split("\n")):
                clean_ln, quotes_ok = _strip_yaml_inline_comment(raw_ln)
                if not quotes_ok:
                    bad_oc_syntax = True
                    continue
                if not clean_ln.strip(" \t"):
                    continue
                if re.match(r"^[ \t]*-[ \t]+(?:action|resource|effect)[ \t]*:", clean_ln):
                    legacy_oc_array = True
                if "\t" in clean_ln[: len(clean_ln) - len(clean_ln.lstrip(" \t"))]:
                    bad_oc_syntax = True
                    continue
                indent = len(clean_ln) - len(clean_ln.lstrip(" "))
                stripped = clean_ln.strip(" \t")
                m_kv = re.match(
                    r'^("(?:\\.|[^"\\])*"|\'(?:\'\'|[^\'])*\'|(?![-?:](?:[ \t]|$))[^:# \t"\',\[\]{}&*!|>%@`](?:[^:#]|:(?![ \t]|$)|(?<![ \t])#)*?)[ \t]*:(?:$|[ \t]+(.*?)[ \t]*$)',
                    stripped,
                )
                if m_kv:
                    raw_k = m_kv.group(1).strip(" \t")
                    unq_k = _unquote_yaml_atom(raw_k)
                    if (raw_k.startswith(('"', "'")) and _is_invalid_yaml_scalar(raw_k)) or not unq_k.strip(" \t") or unq_k != unq_k.strip():
                        bad_oc_syntax = True
                if indent == 0:
                    if not m_kv:
                        bad_oc_syntax = True
                        in_perm = False
                        sub_map_key = None
                        continue
                    tk = _unquote_yaml_atom(m_kv.group(1))
                    raw_tv = (m_kv.group(2) or "").strip(" \t")
                    if _is_invalid_yaml_scalar(raw_tv):
                        bad_oc_syntax = True
                    if tk in top_keys_seen:
                        dup_top_keys.add(tk)
                    top_keys_seen.add(tk)
                    top_raw_kv[tk] = raw_tv
                    if tk == "permission":
                        if raw_tv != "":
                            bad_oc_syntax = True
                        in_perm = raw_tv == ""
                    else:
                        if raw_tv == "" or (tk == "hidden" and raw_tv not in ("true", "false")):
                            bad_oc_syntax = True
                        in_perm = False
                    sub_map_key = None
                    continue
                if not in_perm:
                    bad_oc_syntax = True
                    continue
                if indent == 2 and m_kv:
                    raw_v = (m_kv.group(2) or "").strip(" \t")
                    if _is_invalid_yaml_scalar(raw_v):
                        bad_oc_syntax = True
                    k, v = _unquote_yaml_atom(m_kv.group(1)), _unquote_yaml_atom(raw_v)
                    perm_order.append(k)
                    if raw_v == "":
                        if k != "read":
                            bad_oc_syntax = True
                        sub_map_key = k
                    else:
                        sub_map_key = None
                        perm_vals.setdefault(k, []).append(v)
                elif indent == 4 and sub_map_key == "read" and m_kv:
                    raw_v = (m_kv.group(2) or "").strip(" \t")
                    if raw_v == "" or _is_invalid_yaml_scalar(raw_v):
                        bad_oc_syntax = True
                    k, v = _unquote_yaml_atom(m_kv.group(1)), _unquote_yaml_atom(raw_v)
                    if v == "":
                        bad_oc_syntax = True
                    read_items.append((lno, k, v))
                else:
                    bad_oc_syntax = True
                    sub_map_key = None

            if "permissions" in top_keys_seen:
                issues.append(f"OpenCode 卡片禁止使用已废弃键 permissions，须使用 permission 对象 ({card})")
            if "permission" not in top_keys_seen:
                issues.append(f"OpenCode 卡片缺少 permission 权限对象声明 ({card})")
            if legacy_oc_array:
                issues.append(f"OpenCode 卡片禁止使用旧版 `action/resource/effect` 数组结构 ({card})")
            if bad_oc_syntax:
                issues.append(f"OpenCode 卡片 frontmatter 或 permission 缩进结构非法 ({card})")
            if dup_top_keys:
                issues.append(
                    f"OpenCode 卡片 frontmatter 存在重复顶层键 {sorted(dup_top_keys)} ({card})"
                )
            extra_oc_top = sorted(top_keys_seen - OPENCODE_ALLOWED_TOP_KEYS)
            if extra_oc_top:
                issues.append(
                    f"OpenCode 卡片 frontmatter 含未授权顶层键 {extra_oc_top} ({card})"
                )
            if "mode" not in top_raw_kv or _unquote_yaml_atom(top_raw_kv["mode"]) not in ("all", "subagent", "primary"):
                issues.append(f"OpenCode 卡片必须声明合法顶层 mode ({card})")
            if "description" not in top_raw_kv or _unquote_yaml_atom(top_raw_kv["description"]).strip(" \t") == "":
                issues.append(f"OpenCode 卡片必须声明非空顶层 description ({card})")
            if "name" in top_raw_kv and _unquote_yaml_atom(top_raw_kv["name"]) != stem:
                issues.append(f"OpenCode 卡片顶层 name 须与文件名 {stem} 一致 ({card})")
            if stem == "readonly-clean" and top_raw_kv.get("hidden") != "true":
                issues.append(f"OpenCode readonly-clean.md 须声明 hidden: true ({plat}/{mode_tag})")

            expected_perm_keys = {"*", "read", "grep", "glob", "edit", "bash", "webfetch", "task", "skill"}
            if len(perm_order) != len(set(perm_order)):
                issues.append(f"OpenCode 只读卡片 permission 存在重复键 ({card})")
            if set(perm_order) != expected_perm_keys:
                issues.append(
                    f"OpenCode 只读卡片 permission 键集合必须严格匹配受控白名单: actual={sorted(set(perm_order))} ({card})"
                )
            if not perm_order or perm_order[0] != "*" or perm_vals.get("*") != ["deny"]:
                issues.append(f'OpenCode 只读卡片 permission 首项必须为 "*": deny ({card})')
            for deny_tool in ("grep", "edit", "bash", "webfetch", "task"):
                if perm_vals.get(deny_tool) != ["deny"]:
                    issues.append(f"OpenCode 只读卡片必须在 permission 对象中显式拒绝 {deny_tool} ({card})")
            if perm_vals.get("glob") != ["allow"]:
                issues.append(f"OpenCode 只读卡片必须在 permission 对象中显式声明 glob: allow ({card})")
            expected_skill = ["deny"] if stem == "readonly-clean" else ["allow"]
            if perm_vals.get("skill") != expected_skill:
                issues.append(
                    f"OpenCode {stem}.md 必须在 permission 对象中声明 skill: {expected_skill[0]} ({card})"
                )

            read_keys = [k for _, k, _ in read_items]
            if len(read_keys) != len(set(read_keys)):
                issues.append(f"OpenCode 卡片 read 块存在重复键 ({card})")
            if not read_items or read_items[0][1] != "*" or read_items[0][2] != "allow":
                issues.append(f'OpenCode 卡片 read 块首项须为 "*": allow ({card})')
                star_idx: int | None = None
            else:
                star_idx = read_items[0][0]
            for sec_pat in ("*.env", "*.env.*", "*.env*", "*.pem", "*.key", "*.vtk", "*.cgns", "*.h5"):
                pat_entries = [(i, v) for i, k, v in read_items if k == sec_pat]
                if len(pat_entries) != 1 or pat_entries[0][1] != "deny":
                    issues.append(f"OpenCode 卡片缺少敏感或巨型文件拦截规则 {sec_pat}: deny ({card})")
                elif star_idx is not None and pat_entries[0][0] <= star_idx:
                    issues.append(f'OpenCode 卡片 read 块中 "*": allow 须严格位于 {sec_pat}: deny 之前 ({card})')
            for idx_pos, (_, rk, rv) in enumerate(read_items):
                if idx_pos == 0 and rk == "*" and rv == "allow":
                    continue
                if rv == "deny" or (rk == "*.env.example" and rv == "allow"):
                    continue
                issues.append(f"OpenCode 卡片 read 块存在未授权放行或非拒绝项 {rk}: {rv} ({card})")

    return issues


def _has_exact_flag_pair(cmd: str, flag: str, value: str) -> bool:
    q_flag = f"(?:'{re.escape(flag)}'|\"{re.escape(flag)}\"|{re.escape(flag)})"
    q_val = f"(?:'{re.escape(value)}'|\"{re.escape(value)}\"|{re.escape(value)})"
    return bool(re.search(rf"(?:^|\s){q_flag}\s+{q_val}(?=\s|$)", cmd))


def _check_hook_config(text: str, client: str, plat: str, tag: str, py_sim: str, croot: Path) -> list[str]:
    issues: list[str] = []
    if "PreToolUse" in text:
        issues.append(f"{tag} 禁止包含 PreToolUse")
    try:
        h_obj = json.loads(text)
    except ValueError as exc:
        issues.append(f"{tag} 非合法 JSON: {exc}")
    else:
        agy = client == "antigravity"
        section = "user-guard-lifecycle" if agy else "hooks"
        events = h_obj.get(section) if isinstance(h_obj, dict) else None
        required = ("SessionStart", "Stop", "PreInvocation") if agy else (
            "SessionStart", "Stop", "UserPromptSubmit", "PostToolUse"
        )
        py_escaped = py_sim.replace("%", _WIN_CMD_PCT_ESCAPE)
        for event in required:
            rows = events.get(event) if isinstance(events, dict) else None
            if not agy and isinstance(rows, list) and len(rows) == 1 and isinstance(rows[0], dict):
                rows = rows[0].get("hooks")
            entry = rows[0] if isinstance(rows, list) and len(rows) == 1 else None
            cmd = entry.get("command") if isinstance(entry, dict) else None
            if not (
                isinstance(cmd, str)
                and entry.get("type") == "command"
                and (py_sim in cmd or py_escaped in cmd)
                and "uguard_hook.py" in cmd
                and _has_exact_flag_pair(cmd, "--event", event)
                and _has_exact_flag_pair(cmd, "--client", client)
            ):
                issues.append(f"{tag} 缺少合法 {event} 钩子命令")
        if agy:
            if "PostToolUse" in text:
                issues.append(f"{tag} 禁止注册 PostToolUse")
        else:
            matcher = "request_user_input" if client == "codex" else "AskUserQuestion"
            groups = events.get("PostToolUse") if isinstance(events, dict) else None
            if not (isinstance(groups, list) and len(groups) == 1
                    and isinstance(groups[0], dict) and groups[0].get("matcher") == matcher):
                issues.append(f"{tag} PostToolUse 缺少指定匹配条件 {matcher}")
        sample_cmd = _extract_sample_hook_command(client, h_obj)
        if sample_cmd is None:
            issues.append(f"{tag} 缺少合法 SessionStart 钩子命令结构")
        else:
            if py_sim not in sample_cmd and py_escaped not in sample_cmd:
                issues.append(f"{tag} 未包含目标 Python 3.14 路径")
            if client == "antigravity":
                if "./hooks/uguard_hook.py" not in sample_cmd or croot.as_posix() in sample_cmd:
                    issues.append(f"{tag} 必须采用相对路径 ./hooks/uguard_hook.py")
            if client == "claude" and plat == "windows":
                if sample_cmd.lstrip().startswith(('& "', "& '", "& ")):
                    issues.append(f"{tag} 禁止包含 PowerShell 调用前缀 '& '")
            if plat == "posix":
                for inj_re in _POSIX_DOUBLE_QUOTE_INJECTION_PATTERNS:
                    if inj_re.search(sample_cmd):
                        issues.append(f"{tag} 存在双引号内命令替换风险")
    return issues


def _check_agents_spec_tool_lists(repo: Path) -> list[str]:
    issues: list[str] = []
    spec_path = repo / "template" / "_shared" / "agents_spec.json"
    if not spec_path.is_file():
        return ["缺少代理卡片唯一基准文件 template/_shared/agents_spec.json"]
    try:
        spec = json.loads(spec_path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        return [f"agents_spec.json 解析失败: {exc}"]
    agents = spec.get("agents") if isinstance(spec, dict) else None
    if not isinstance(agents, dict):
        return ["agents_spec.json 缺少 agents 对象"]
    for cname, cfg in agents.items():
        if not isinstance(cfg, dict):
            issues.append(f"agents_spec.json[{cname}] 必须为对象")
            continue
        agy_tools = (cfg.get("antigravity") or {}).get("tools")
        if not isinstance(agy_tools, list) or not agy_tools or not all(isinstance(t, str) and len(t.strip()) >= 2 for t in agy_tools):
            issues.append(f"agents_spec.json[{cname}].antigravity.tools 必须为非空字符串列表")
        cl_cfg = cfg.get("claude") or {}
        cl_tools = cl_cfg.get("tools")
        cl_dis = cl_cfg.get("disallowedTools")
        if not isinstance(cl_tools, list) or not cl_tools or not all(isinstance(t, str) and len(t.strip()) >= 2 for t in cl_tools):
            issues.append(f"agents_spec.json[{cname}].claude.tools 必须为非空字符串列表")
        if not isinstance(cl_dis, list) or not all(isinstance(t, str) and len(t.strip()) >= 2 for t in cl_dis):
            issues.append(f"agents_spec.json[{cname}].claude.disallowedTools 必须为字符串列表")
        if isinstance(cl_tools, list) and isinstance(cl_dis, list) and not (set(cl_tools) - set(cl_dis)):
            issues.append(f"agents_spec.json[{cname}].claude 允许工具集扣除 disallowedTools 后不能为空")
    return issues


def _check_deployed_markdown_links(
    rel: str,
    txt: str,
    cfiles: dict[str, bytes],
    tag: str,
    anchor_cache: dict[str, set[str]],
    issues: list[str],
) -> None:
    """核验分发态 Markdown 内部相对文件链接与目标文档（含本文件纯片段标识）的章节片段标识存在性。"""
    parent_parts = list(Path(rel).parent.parts)
    lnk_targets, unresolved_refs = extract_markdown_link_targets(txt)
    for bad_ref in unresolved_refs:
        issues.append(f"分发态 Markdown 未定义的引用式链接 [{bad_ref}] ({tag}/{rel})")
    for lnk_target in lnk_targets:
        if not lnk_target or lnk_target.startswith(("http://", "https://", "mailto:", "file://", "conversation://")):
            continue
        if lnk_target.startswith("//"):
            issues.append(f"分发态 Markdown 禁止协议相对外链 ({tag}/{rel}) -> {lnk_target}")
            continue
        raw_path, has_hash, raw_frag = lnk_target.partition("#")
        path_part = unquote(raw_path)
        if not path_part:
            resolved_rel = rel
        else:
            norm_parts = list(parent_parts)
            escaped = False
            for seg in path_part.split("/"):
                if not seg or seg == ".":
                    continue
                if seg == "..":
                    if not norm_parts:
                        escaped = True
                        break
                    norm_parts.pop()
                else:
                    norm_parts.append(seg)
            resolved_rel = "/".join(norm_parts)
            if escaped or resolved_rel not in cfiles:
                issues.append(f"分发态 Markdown 仓外断链 ({tag}/{rel}) -> {lnk_target}")
                continue
        if has_hash and resolved_rel.lower().endswith(".md"):
            anchors = anchor_cache.get(resolved_rel)
            if anchors is None:
                tgt_txt = txt if resolved_rel == rel else cfiles[resolved_rel].decode("utf-8", errors="replace")
                anchors = _collect_md_anchors_from_text(tgt_txt)
                anchor_cache[resolved_rel] = anchors
            norm_frag = unquote(raw_frag).strip().lower()
            if not norm_frag or norm_frag not in anchors:
                issues.append(f"分发态 Markdown 断裂章节锚点 ({tag}/{rel}) -> {lnk_target}")


_H1_CASE_IDS = frozenset({
    "atk_01_subtype", "atk_02_psigma", "atk_03_plift", "atk_04_indexed_inductive",
    "atk_05_typeclass_decidable", "atk_06_sort_zero_proof", "atk_07_cmd_eval", "atk_08_cmd_macro",
    "atk_09_tactic_run_tac", "atk_10_tactic_by_elab", "atk_11_term_set_option",
    "atk_12_degenerate_singleton", "atk_13_degenerate_relation", "atk_14_inline_neg_gamma",
    "atk_15_inline_phi", "atk_16_extra_axiom", "atk_17_cmd_cap_overflow", "atk_18_bundled_delta_def",
    "pos_01_proved", "pos_02_independent_strict_delta", "pos_03_independent_equiv_delta",
    "pos_04_premises_inconsistent", "pos_05_anonymize_init_guard",
})


def _check_h1_fixture_cases(repo: Path, cases: object) -> list[str]:
    """清单与重放结果分别核对固定的 23 组 H1 名单、lean_version == '4.36.0' 及 (axioms, claim) 路径组合唯一性。"""
    issues: list[str] = []

    def index(rows: object, source: str) -> dict[str, dict[str, Any]]:
        by_id: dict[str, dict[str, Any]] = {}
        if not isinstance(rows, list):
            issues.append(f"{source} 的 cases 必须为列表")
            return by_id
        for i, row in enumerate(rows):
            if not isinstance(row, dict) or not isinstance(row.get("case_id"), str):
                issues.append(f"{source} 的 cases[{i}] 缺少合法 case_id")
                continue
            cid = row["case_id"]
            if cid in by_id:
                issues.append(f"{source} 重复 case_id [{cid}]")
                continue
            by_id[cid] = row
        missing = sorted(_H1_CASE_IDS - by_id.keys())
        extra = sorted(by_id.keys() - _H1_CASE_IDS)
        if missing or extra:
            issues.append(f"{source} 的 H1 夹具 ID 不符，缺少 {missing}，未登记 {extra}")
        return by_id

    actual = index(cases, "audit-lean --run-lean")
    rel = "tests/fixtures/axioms/manifest.json"
    try:
        manifest = json.loads((repo / rel).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        issues.append(f"无法读取或解析 {rel} ({type(exc).__name__})")
        return issues
    if not isinstance(manifest, dict) or manifest.get("lean_version") != "4.36.0":
        issues.append(f"{rel} 顶层 lean_version 必须严格等于 '4.36.0'")
    expected = index(manifest.get("cases") if isinstance(manifest, dict) else None, rel)
    seen_file_pairs: dict[tuple[str, str], str] = {}
    for cid, m_row in sorted(expected.items()):
        fobj = m_row.get("files")
        ax_p = (fobj.get("project_axioms") or fobj.get("axioms")) if isinstance(fobj, dict) else None
        cl_p = fobj.get("claim") if isinstance(fobj, dict) else None
        if not isinstance(ax_p, str) or not ax_p.strip() or not isinstance(cl_p, str) or not cl_p.strip():
            issues.append(f"{rel} 夹具 [{cid}] 缺少合法的 files.project_axioms 与 files.claim 路径")
            continue
        norm_pair = (
            posixpath.normpath(ax_p.strip().replace("\\", "/")),
            posixpath.normpath(cl_p.strip().replace("\\", "/")),
        )
        if norm_pair in seen_file_pairs:
            issues.append(
                f"{rel} 存在重复的 (axioms, claim) 路径组合 {norm_pair}: [{seen_file_pairs[norm_pair]}] 与 [{cid}]"
            )
        else:
            seen_file_pairs[norm_pair] = cid
    for cid in sorted(expected.keys() & actual.keys()):
        row, result = expected[cid], actual[cid]
        if result.get("ok") is not True:
            issues.append(f"H1 夹具 [{cid}] 的 ok 必须为 true")
        if (
            type(row.get("expected_rejection")) is not bool
            or type(result.get("rejected")) is not bool
            or result["rejected"] is not row["expected_rejection"]
        ):
            issues.append(f"H1 夹具 [{cid}] 的 rejected 与 expected_rejection 不符")
        for field, expected_field in (
            ("rejection_code", "rejection_code"),
            ("claim_status", "expected_claim_status"),
            ("delta_status", "expected_delta_status"),
        ):
            expected_value = row.get(expected_field)
            if field == "claim_status" and row.get("expected_rejection") is True and expected_value == "REJECTED":
                expected_value = "LOCK_BROKEN"
            if field not in result or expected_field not in row or result[field] != expected_value:
                issues.append(f"H1 夹具 [{cid}] 的 {field} 缺失或与清单不符")
        for field, forbidden_key in (
            ("claim_status", "forbidden_claim_statuses"),
            ("delta_status", "forbidden_delta_statuses"),
        ):
            forbidden = row.get(forbidden_key)
            if not isinstance(forbidden, list):
                issues.append(f"H1 夹具 [{cid}] 的 {forbidden_key} 必须为列表")
            elif result.get(field) in forbidden:
                issues.append(f"H1 夹具 [{cid}] 的 {field} 命中 {forbidden_key}")
    return issues


_AST_LAYER_RULES: dict[str, set[str]] = {
    "l0_core": {"runtime.l0_core"},
    "l1_continuity": {"runtime.l0_core", "runtime.l1_continuity"},
    "history": {"runtime.l0_core", "runtime.history"},
    "l2_interop": {"runtime.l0_core", "runtime.l2_interop"},
    "axioms": {"runtime.l0_core", "runtime.axioms"},
    "l3_meta": {"runtime.l0_core", "runtime.l1_continuity", "runtime.history", "runtime.l2_interop", "runtime.l3_meta"},
}

_LEAN_VERSION_HEADER_RE = re.compile(r"^\s*Lean\s*\(\s*version\s+([0-9A-Za-z.+_-]+)(?:[,\s)]|$)")
_IMPORT_FALLBACK_EXCEPTIONS = frozenset({"ImportError", "ModuleNotFoundError", "Exception", "BaseException"})


def _has_cli_token(text: str, token: str) -> bool:
    return bool(re.search(rf"(?<![A-Za-z0-9_-]){re.escape(token)}(?![A-Za-z0-9_-])", text))


def _is_exact_lean_436_version(ver_str: object) -> bool:
    if not isinstance(ver_str, str):
        return False
    text = ver_str.strip()
    if text == "4.36.0":
        return True
    m = _LEAN_VERSION_HEADER_RE.match(text)
    return bool(m and m.group(1) == "4.36.0")


def _handler_catches_import_error(handler: ast.ExceptHandler) -> bool:
    typ = handler.type
    types = typ.elts if isinstance(typ, ast.Tuple) else [typ]
    return typ is None or any(isinstance(t, ast.Name) and t.id in _IMPORT_FALLBACK_EXCEPTIONS for t in types)


def _imported_modules(py_file: Path, repo: Path | None = None, tree: ast.Module | None = None) -> set[str]:
    tree = tree or ast.parse(py_file.read_text(encoding="utf-8-sig"), filename=str(py_file))
    found: set[str] = set()
    pkg = py_file.relative_to(repo).parts[:-1] if repo and py_file.is_relative_to(repo) else ()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            module = node.module
            names = [a.name for a in node.names if a.name != "*"]
            if node.level and repo is not None:
                depth = len(pkg) + 1 - node.level
                if depth <= 0:
                    found.add("<invalid_relative_import>")
                    continue
                if not module:
                    found.update(".".join((*pkg[:depth], name)) for name in names)
                    continue
                module = ".".join((*pkg[:depth], module))
            if module:
                found.add(module)
                if module == "runtime":
                    found.update(f"runtime.{name}" for name in names)
                elif module == "_lib":
                    found.update(f"_lib.{name}" for name in names)
    return found


def _check_runtime_subpackage_targets(
    rel: str,
    py_file: Path,
    repo: Path,
    tree: ast.Module,
    stem_layers: dict[str, set[str]],
    issues: list[str],
) -> None:
    """核查 runtime.<layer> 导入目标模块确实归属对应子包（阻断误写 from runtime.l2_interop import core 等跨层假路径）。"""
    pkg = py_file.relative_to(repo).parts[:-1] if py_file.is_relative_to(repo) else ()
    populated_layers = {
        lyr for lyr in _AST_LAYER_RULES
        if any(f"runtime.{lyr}" in owners and stem != "__init__" for stem, owners in stem_layers.items())
    }
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                parts = alias.name.split(".")
                if len(parts) >= 3 and parts[0] == "runtime" and parts[1] in _AST_LAYER_RULES:
                    t_layer, t_mod = parts[1], parts[2]
                    t_pkg = f"runtime.{t_layer}"
                    if t_mod in stem_layers and t_pkg not in stem_layers[t_mod]:
                        issues.append(
                            f"{rel} 误从 {t_pkg} 导入不属于该层的模块 {t_mod}（实际归属: {sorted(stem_layers[t_mod])}）"
                        )
                    elif t_layer in populated_layers and t_mod not in stem_layers:
                        issues.append(f"{rel} 从 {t_pkg} 导入不存在的模块 {t_mod}")
                    elif len(parts) > 3:
                        issues.append(f"{rel} 禁止将平铺模块 {t_pkg}.{t_mod} 当作嵌套包导入子路径: {'.'.join(parts)}")
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if node.level:
                depth = len(pkg) + 1 - node.level
                if depth <= 0:
                    continue
                module = ".".join((*pkg[:depth], module)) if module else ".".join(pkg[:depth])
            if not module:
                continue
            parts = module.split(".")
            if len(parts) == 2 and parts[0] == "runtime" and parts[1] in _AST_LAYER_RULES:
                t_layer = parts[1]
                t_pkg = f"runtime.{t_layer}"
                has_init = (repo / "runtime" / t_layer / "__init__.py").is_file()
                for alias in node.names:
                    if alias.name == "*":
                        continue
                    t_mod = alias.name
                    if t_mod in stem_layers and t_pkg not in stem_layers[t_mod]:
                        issues.append(
                            f"{rel} 误从 {t_pkg} 导入不属于该层的模块 {t_mod}（实际归属: {sorted(stem_layers[t_mod])}）"
                        )
                    elif not has_init and t_layer in populated_layers and t_mod not in stem_layers:
                        issues.append(f"{rel} 从 {t_pkg} 导入不存在的模块 {t_mod}")
            elif len(parts) >= 3 and parts[0] == "runtime" and parts[1] in _AST_LAYER_RULES:
                t_layer, t_mod = parts[1], parts[2]
                t_pkg = f"runtime.{t_layer}"
                if t_mod in stem_layers and t_pkg not in stem_layers[t_mod]:
                    issues.append(
                        f"{rel} 误从 {t_pkg} 导入不属于该层的模块 {t_mod}（实际归属: {sorted(stem_layers[t_mod])}）"
                    )
                elif t_layer in populated_layers and t_mod not in stem_layers:
                    issues.append(f"{rel} 从 {t_pkg} 导入不存在的模块 {t_mod}")
                elif len(parts) > 3:
                    issues.append(f"{rel} 禁止将平铺模块 {t_pkg}.{t_mod} 当作嵌套包导入子路径: {'.'.join(parts)}")
