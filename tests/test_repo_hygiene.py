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

_IGNORE_DIRS = {".git", "__pycache__", ".timestamps", ".agents", "state", "tmp_handoff"}


class TestRepoHygiene(unittest.TestCase):
    def test_python_314_baseline_and_syntax(self) -> None:
        self.assertGreaterEqual(sys.version_info[:2], (3, 14), "测试须在 Python 3.14+ 环境下运行")
        py_files = [
            p for p in REPO_ROOT.rglob("*.py")
            if not any(part in _IGNORE_DIRS for part in p.relative_to(REPO_ROOT).parts)
        ]
        self.assertGreaterEqual(len(py_files), 15)
        for pf in py_files:
            ast.parse(pf.read_text(encoding="utf-8-sig"), filename=str(pf))

        json_files = [
            p for p in REPO_ROOT.rglob("*.json")
            if not any(part in _IGNORE_DIRS for part in p.relative_to(REPO_ROOT).parts)
            and p.name != "fleet_profile.local.json"
        ]
        for jf in json_files:
            json.loads(jf.read_text(encoding="utf-8-sig"))

    def test_no_local_paths_or_credentials_in_active_repo(self) -> None:
        res = charter_check._check_privacy_and_redaction(REPO_ROOT)
        self.assertTrue(res["ok"], f"检出敏感信息或本机路径泄漏: {res['issues']}")

    def test_version_anchors_aligned(self) -> None:
        plugin_ver = json.loads((REPO_ROOT / "template" / "user-guard" / "plugin.json").read_text(encoding="utf-8-sig"))["version"]
        changelog = (REPO_ROOT / "CHANGELOG.md").read_text(encoding="utf-8-sig")
        citation = (REPO_ROOT / "CITATION.cff").read_text(encoding="utf-8-sig")
        self.assertIn(f"## [{plugin_ver}]", changelog)
        self.assertRegex(citation, rf'(?m)^version:\s*"{re.escape(plugin_ver)}"\s*$')

    def test_managed_non_ps1_files_use_lf_line_endings(self) -> None:
        crlf_files: list[str] = []
        for path in sorted(REPO_ROOT.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(REPO_ROOT)
            if any(part in _IGNORE_DIRS for part in rel.parts):
                continue
            if path.suffix.lower() == ".ps1":
                continue
            raw = path.read_bytes()
            if b"\x00" in raw:
                continue
            if b"\r" in raw:
                crlf_files.append(rel.as_posix())
        self.assertEqual(crlf_files, [], f"检出非 .ps1 受管文本文件含 CR/CRLF 行尾: {crlf_files}")


if __name__ == "__main__":
    unittest.main()
