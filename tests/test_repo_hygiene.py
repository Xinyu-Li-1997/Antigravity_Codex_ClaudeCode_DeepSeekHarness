# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""仓库卫生校验：脱敏防泄漏、源码与配置语法校验、三处版本号一致性核对。"""

from __future__ import annotations

import ast
import json
import re
import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from runtime.l3_meta import charter_check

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
_ACTIVE_IGNORE_DIRS = _IGNORE_DIRS - {".timestamps"}
_BINARY_SUFFIXES = {".tsq", ".tsr"}
_FORBIDDEN_STAGGERED_TERMS: tuple[str, ...] = (
    "StaggeredC0",
    "staggered_c0_reference",
    "错开参考",
    "C0 错开",
)
_STAGGERED_RULE_DEFINITION_FILES = frozenset({
    "tests/test_repo_hygiene.py",
    "runtime/l3_meta/charter_check.py",
    "tests/test_evolve_and_charter.py",
})


def _strip_prose_baseline_left_column(md_text: str) -> str:
    """仅剥离 prose-baseline.md 中 Markdown 表格首列（左栏反面示例），保留其余列与全部正文段落供卫生检查。"""
    kept_lines: list[str] = []
    for line in md_text.splitlines():
        stripped = line.lstrip()
        if stripped.startswith("|") and stripped.count("|") >= 3:
            parts = stripped.split("|")
            # parts[0] 为首竖线前空串，parts[1] 为左栏负面示例单元格，parts[2:] 为规范推荐用语及说明列
            kept_lines.append("| " + " | ".join(parts[2:]))
        else:
            kept_lines.append(line)
    return "\n".join(kept_lines)


def _extract_changelog_above_640(md_text: str) -> str:
    """仅提取 CHANGELOG.md 中 ## [6.4.0] 之前的活跃版本记录，豁免 <= 6.4.0 的历史归档段落。"""
    m = re.search(r"(?m)^## \[6\.4\.0\]", md_text)
    if not m:
        return md_text
    return md_text[: m.start()]


class TestRepoHygiene(unittest.TestCase):
    def test_ignore_dirs_aligned_with_charter_check(self) -> None:
        self.assertEqual(charter_check._IGNORE_DIRS, _IGNORE_DIRS)
        self.assertTrue({".integration-evidence", "tmp_handoff", "codex临时计划"}.issubset(_IGNORE_DIRS))
        self.assertFalse(charter_check.is_in_ignored_dir(("tmp_handoff",), _IGNORE_DIRS))
        self.assertTrue(charter_check.is_in_ignored_dir(("tmp_handoff", "note.md"), _IGNORE_DIRS))
        self.assertTrue(charter_check.is_in_ignored_dir(("tmp_handoff",), _IGNORE_DIRS, is_dir=True))

    def test_python_314_baseline_and_syntax(self) -> None:
        self.assertGreaterEqual(sys.version_info[:2], (3, 14), "测试须在 Python 3.14+ 环境下运行")
        py_files = [
            p for p in REPO_ROOT.rglob("*.py")
            if p.is_file() and not charter_check.is_in_ignored_dir(p.relative_to(REPO_ROOT).parts, _ACTIVE_IGNORE_DIRS)
        ]
        self.assertGreaterEqual(len(py_files), 40)
        for pf in py_files:
            ast.parse(pf.read_text(encoding="utf-8"), filename=str(pf))

        json_files = [
            p for p in REPO_ROOT.rglob("*.json")
            if p.is_file()
            and not charter_check.is_in_ignored_dir(p.relative_to(REPO_ROOT).parts, _ACTIVE_IGNORE_DIRS)
            and not p.name.endswith(".local.json")
        ]
        for jf in json_files:
            json.loads(jf.read_text(encoding="utf-8"))

        jsonl_files = [
            p for p in REPO_ROOT.rglob("*.jsonl")
            if p.is_file()
            and not charter_check.is_in_ignored_dir(p.relative_to(REPO_ROOT).parts, _ACTIVE_IGNORE_DIRS)
            and not p.name.endswith(".local.jsonl")
        ]
        self.assertGreaterEqual(len(jsonl_files), 10)
        for jlf in jsonl_files:
            for lineno, line in enumerate(jlf.read_text(encoding="utf-8").splitlines(), start=1):
                if line.strip():
                    try:
                        json.loads(line)
                    except json.JSONDecodeError as exc:
                        self.fail(f"{jlf.relative_to(REPO_ROOT).as_posix()}:{lineno} JSONL 语法错误: {exc}")

    def test_no_local_paths_or_credentials_in_active_repo(self) -> None:
        res = charter_check._check_privacy_and_redaction(REPO_ROOT)
        self.assertTrue(res["ok"], f"检出敏感信息或本机路径泄漏: {res['issues']}")

    def test_version_anchors_aligned(self) -> None:
        plugin_ver = json.loads((REPO_ROOT / "template" / "user-guard" / "plugin.json").read_text(encoding="utf-8"))["version"]
        changelog = (REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        citation = (REPO_ROOT / "CITATION.cff").read_text(encoding="utf-8")
        self.assertIn(f"## [{plugin_ver}]", changelog)
        self.assertRegex(citation, rf'(?m)^version:\s*"{re.escape(plugin_ver)}"\s*$')
        self.assertRegex(citation, r'(?m)^date-released:\s*"\d{4}-\d{2}-\d{2}"\s*$')

    def test_managed_non_ps1_files_use_lf_line_endings(self) -> None:
        crlf_files: list[str] = []
        bom_files: list[str] = []
        for path in sorted(REPO_ROOT.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(REPO_ROOT)
            if charter_check.is_in_ignored_dir(rel.parts, _ACTIVE_IGNORE_DIRS):
                continue
            if path.suffix.lower() in {".ps1", *_BINARY_SUFFIXES}:
                continue
            raw = path.read_bytes()
            if b"\x00" in raw:
                continue
            if raw.startswith(b"\xef\xbb\xbf"):
                bom_files.append(rel.as_posix())
            if b"\r" in raw:
                crlf_files.append(rel.as_posix())
        self.assertEqual(bom_files, [], f"检出非 .ps1 受管文本文件含 UTF-8 BOM: {bom_files}")
        self.assertEqual(crlf_files, [], f"检出非 .ps1 受管文本文件含 CR/CRLF 行尾: {crlf_files}")

    def test_no_retired_staggered_c0_terminology_in_active_files(self) -> None:
        # 先自检辅助剥离逻辑：左栏负面示例可豁免，但右栏推荐列与 6.5.0+ 日志段若出现违规词必须被检出
        sample_table = "| 错开参考 / C0 错开参考 | 全局 $C^0$ 连续参考空间 | 说明 |\n| 正常项 | 错开参考泄露 | 说明 |\n"
        stripped_sample = _strip_prose_baseline_left_column(sample_table)
        self.assertNotIn("C0 错开参考", stripped_sample)
        self.assertIn("错开参考泄露", stripped_sample)

        changelog_raw = (REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertRegex(changelog_raw, r"(?m)^## \[6\.4\.0\]", "CHANGELOG.md 缺少 ## [6.4.0] 历史分界标题")

        violations: list[str] = []
        for path in sorted(REPO_ROOT.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(REPO_ROOT)
            if charter_check.is_in_ignored_dir(rel.parts, _IGNORE_DIRS):
                continue
            rel_posix = rel.as_posix()
            if rel_posix in _STAGGERED_RULE_DEFINITION_FILES:
                continue
            if path.suffix.lower() in _BINARY_SUFFIXES or path.name.endswith((".local.json", ".local.jsonl", ".local.md")):
                continue
            raw = path.read_bytes()
            if b"\x00" in raw:
                continue
            txt = raw.decode("utf-8", errors="replace")
            if rel_posix == "CHANGELOG.md":
                txt = _extract_changelog_above_640(txt)
            elif rel_posix == "template/skills/cae-writing/references/prose-baseline.md":
                txt = _strip_prose_baseline_left_column(txt)
            for term in _FORBIDDEN_STAGGERED_TERMS:
                if term in txt:
                    violations.append(f"{rel_posix}: 命中已废止术语 '{term}'")
        self.assertEqual(violations, [], f"活跃文件残留已废止的错开参考术语: {violations}")


if __name__ == "__main__":
    unittest.main()
