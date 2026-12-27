# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""仓库卫生校验：install.ps1 UTF-8 BOM 与其余受管文件无 BOM 纯 LF 校验、Markdown 零断链、单源 VERSION、资产清单与全仓脱敏。"""
from __future__ import annotations
import ast
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
from runtime.l0_core import core
from runtime.l3_meta import charter_check
_IGNORE_DIRS = {".git", "__pycache__", ".timestamps", ".agents", "state", "tmp_handoff", ".integration-evidence", "codex临时计划"}
_ACTIVE_IGNORE_DIRS = _IGNORE_DIRS - {".timestamps"}
_BINARY_SUFFIXES = {".tsq", ".tsr"}
_FORBIDDEN_STAGGERED_TERMS: tuple[str, ...] = ("StaggeredC0", "staggered_c0_reference", "错开参考", "C0 错开")
_STAGGERED_RULE_DEFINITION_FILES = frozenset({"tests/test_repo_hygiene.py", "runtime/l3_meta/charter_check.py", "tests/test_evolve_and_charter.py"})
PLATFORM_SKIP_ALLOWLIST: frozenset[str] = frozenset({"test_windows_powershell_51_static_parser_accepts_install_ps1"})

def _strip_prose_baseline_left_column(md_text: str) -> str:
    """仅剥离 prose-baseline.md 中 Markdown 表格首列（左栏反面示例），保留其余列与全部正文段落供卫生检查。"""
    kept_lines: list[str] = []
    for line in md_text.splitlines():
        stripped = line.lstrip()
        if stripped.startswith("|") and stripped.count("|") >= 3:
            parts = stripped.split("|")
            kept_lines.append("| " + " | ".join(parts[2:]))
        else:
            kept_lines.append(line)
    return "\n".join(kept_lines)

def _extract_changelog_above_640(md_text: str) -> str:
    """仅提取 CHANGELOG.md 中 ## [6.4.0] 之前的现役版本记录，豁免 <= 6.4.0 的历史归档段落。"""
    m = re.search(r"(?m)^## \[6\.4\.0\]", md_text)
    return md_text[: m.start()] if m else md_text

class TestRepoHygiene(unittest.TestCase):
    def _platform_skip(self, reason: str) -> None:
        self.assertIn(self._testMethodName, PLATFORM_SKIP_ALLOWLIST, f"禁止无白名单 skipTest: {self._testMethodName}")
        self.skipTest(reason)

    def test_no_unallowlisted_skiptest_in_module(self) -> None:
        tree = ast.parse(Path(__file__).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Attribute) and sub.attr == "skipTest":
                        self.fail(f"{node.name} 直接调用了 skipTest，必须通过 _platform_skip 受白名单管控")

    def test_ignore_dirs_aligned_with_charter_check(self) -> None:
        self.assertEqual(charter_check._IGNORE_DIRS, _IGNORE_DIRS)
        self.assertTrue({".integration-evidence", "tmp_handoff", "codex临时计划"}.issubset(_IGNORE_DIRS))
        self.assertFalse(charter_check.is_in_ignored_dir(("tmp_handoff",), _IGNORE_DIRS))
        self.assertTrue(charter_check.is_in_ignored_dir(("tmp_handoff", "note.md"), _IGNORE_DIRS))
        self.assertTrue(charter_check.is_in_ignored_dir(("tmp_handoff",), _IGNORE_DIRS, is_dir=True))

    def test_equivalence_checker_self_test(self) -> None:
        proc = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", "tests/check_test_equivalence.py", "--self-test"],
            cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", timeout=60,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)
        report = json.loads(proc.stdout)
        self.assertTrue(report["ok"], report)
        self.assertEqual(len(report["groups"]), 7)

    def test_python_314_baseline_and_syntax(self) -> None:
        self.assertGreaterEqual(sys.version_info[:2], (3, 14), "测试须在 Python 3.14+ 环境下运行")
        py_files = [
            p for p in REPO_ROOT.rglob("*.py")
            if p.is_file() and not charter_check.is_in_ignored_dir(p.relative_to(REPO_ROOT).parts, _ACTIVE_IGNORE_DIRS)
        ]
        self.assertGreaterEqual(len(py_files), 25)
        for pf in py_files:
            ast.parse(pf.read_text(encoding="utf-8"), filename=str(pf))
        json_files = [
            p for p in REPO_ROOT.rglob("*.json")
            if p.is_file()
            and not charter_check.is_in_ignored_dir(p.relative_to(REPO_ROOT).parts, _ACTIVE_IGNORE_DIRS)
            and not p.name.endswith(".local.json")
        ]
        self.assertGreaterEqual(len(json_files), 10)
        for jf in json_files:
            json.loads(jf.read_text(encoding="utf-8"))
        jsonl_files = [
            p for p in REPO_ROOT.rglob("*.jsonl")
            if p.is_file()
            and not charter_check.is_in_ignored_dir(p.relative_to(REPO_ROOT).parts, _ACTIVE_IGNORE_DIRS)
            and not p.name.endswith(".local.jsonl")
        ]
        for jlf in jsonl_files:
            for lineno, line in enumerate(jlf.read_text(encoding="utf-8").splitlines(), start=1):
                if line.strip():
                    json.loads(line)

    def test_install_ps1_carries_utf8_bom_and_other_managed_files_use_bom_free_lf(self) -> None:
        ps1_path = REPO_ROOT / "install.ps1"
        self.assertTrue(ps1_path.is_file(), "缺少根目录 install.ps1")
        ps1_raw = ps1_path.read_bytes()
        self.assertTrue(ps1_raw.startswith(b"\xef\xbb\xbf"), "install.ps1 必须携带 UTF-8 BOM (0xEF 0xBB 0xBF) 以确保 Windows PowerShell 5.1 正确解析中文")
        ps1_raw[3:].decode("utf-8")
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

    def test_windows_powershell_51_static_parser_accepts_install_ps1(self) -> None:
        if os.name != "nt" or not shutil.which("powershell"):
            self._platform_skip("仅在具备 Windows PowerShell 5.1 的 Windows 环境执行 Parser::ParseFile 校验")
        ps1_file = str((REPO_ROOT / "install.ps1").resolve())
        ps_cmd = (
            "$t=$null; $e=$null; "
            f"[void][System.Management.Automation.Language.Parser]::ParseFile({ps1_file!r}, [ref]$t, [ref]$e); "
            "if ($e.Count -gt 0) { Write-Error ($e | Out-String); exit 1 }"
        )
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_cmd],
            cwd=REPO_ROOT,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_single_source_version_and_asset_licenses_aligned(self) -> None:
        repo_ver = core.read_repo_version(REPO_ROOT)
        self.assertEqual(repo_ver, "8.0.1")
        ver_raw = (REPO_ROOT / "VERSION").read_bytes()
        self.assertFalse(ver_raw.startswith(b"\xef\xbb\xbf"))
        self.assertNotIn(b"\r", ver_raw)
        res = charter_check._check_version_and_asset_manifest(REPO_ROOT)
        self.assertTrue(res["ok"], f"单源 VERSION 或 asset-licenses.json 校验未通过: {res['issues']}")
        self.assertEqual(res["version"], repo_ver)
        citation = (REPO_ROOT / "CITATION.cff").read_text(encoding="utf-8")
        self.assertRegex(citation, r'(?m)^date-released:\s*"\d{4}-\d{2}-\d{2}"\s*$')

    def test_excluded_assets_require_sha256(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-asset-sha-") as tmp:
            repo = Path(tmp)
            files = ["CHARTER.md", "VERSION", "CHANGELOG.md", "CITATION.cff", "template/user-guard/plugin.json"]
            for rel in files:
                (repo / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(REPO_ROOT / rel, repo / rel)
            target = repo / "external.txt"
            target.write_bytes(b"external\n")
            sha = hashlib.sha256(target.read_bytes()).hexdigest()

            def check(exclusions):
                data = {"project_files": [*files, "asset-licenses.json"], "excluded_from_project_license": exclusions}
                (repo / "asset-licenses.json").write_bytes(json.dumps(data).encode("utf-8"))
                return charter_check._check_version_and_asset_manifest(repo)

            good = check({target.name: {"sha256": sha}})
            self.assertTrue(good["ok"], good["issues"])
            for meta in ({}, None, {"sha256": 0}, {"sha256": sha.upper()}, {"sha256": sha + " "},
                         {"sha256": sha[:-1]}, {"sha256": "g" * 64}, {"sha256": "0" * 64}):
                with self.subTest(meta=meta):
                    bad = check({target.name: meta})
                    self.assertFalse(bad["ok"])
                    self.assertIn(target.name, str(bad["issues"]))
                    if meta == {}:
                        self.assertIn("sha256", str(bad["issues"]))
            for invalid in (None, [], [target.name]):
                with self.subTest(exclusions=invalid):
                    self.assertIn("excluded_from_project_license", str(check(invalid)["issues"]))
            missing = check({target.name: {"sha256": sha}, "absent.txt": {"sha256": sha}})
            self.assertFalse(missing["ok"])
            self.assertIn("absent.txt", str(missing["issues"]))

    def test_privacy_scans_config_and_charter_checker(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-privacy-") as tmp:
            repo = Path(tmp)
            checker = "runtime/l3_meta/charter_check.py"
            (repo / checker).parent.mkdir(parents=True)
            shutil.copyfile(REPO_ROOT / checker, repo / checker)
            clean = charter_check._check_privacy_and_redaction(repo)
            self.assertTrue(clean["ok"], clean["issues"])
            headers = {
                "managed.ini": "PRIVATE KEY", "managed.cfg": "RSA PRIVATE KEY",
                "managed.conf": "pgp private key block", checker: "OPENSSH PRIVATE KEY",
            }
            for rel, header in headers.items():
                with (repo / rel).open("a", encoding="utf-8", newline="\n") as stream:
                    stream.write(f"-----BEGIN {header}-----\n")
            bad = charter_check._check_privacy_and_redaction(repo)
            self.assertFalse(bad["ok"])
            self.assertCountEqual(bad["issues"], [f"脱敏违规 [{rel}]: private_key_block" for rel in headers])

    def test_markdown_relative_links_and_static_svgs_zero_broken(self) -> None:
        self.assertLessEqual(len((REPO_ROOT / "AGENTS.md").read_bytes()), 3584)
        res = charter_check._check_docs_links_and_svgs(REPO_ROOT)
        self.assertTrue(res["ok"], f"Markdown 相对链接、章节锚点或静态 SVG 校验未通过: {res['issues']}")
        self.assertEqual(res["panorama_count"], 2)

    def test_no_local_paths_or_credentials_in_active_repo(self) -> None:
        res = charter_check._check_privacy_and_redaction(REPO_ROOT)
        self.assertTrue(res["ok"], f"检出敏感信息或宿主机用户名路径泄漏: {res['issues']}")

    def test_no_retired_staggered_c0_terminology_in_active_files(self) -> None:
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

    def test_readme_inbound_anchors_five_client_guide_and_prose_hygiene(self) -> None:
        readme_path = REPO_ROOT / "README.md"
        readme_txt = readme_path.read_text(encoding="utf-8")
        anchors = charter_check._collect_md_anchors(readme_path)
        for req_anchor in (
            "一环境准备与安装",
            "三形式化前提溯源构造性计算验证与技术写作规范",
            "1-资助致谢",
        ):
            self.assertIn(req_anchor, anchors, f"README.md 缺失入站锚点: {req_anchor}")
        for req_token in (
            '<a id="一环境准备与安装"></a>',
            "## 一、环境准备与安装",
            "## 三、形式化前提溯源、构造性计算验证与技术写作规范",
            "### 1. 资助致谢",
            "### 2. English Overview",
            "fleet_profile.local.json",
            "cae_history.py init",
            ".cae/project_anchors.md",
            "--runtime-only",
            "--no-zotero",
            "--uninstall --dry-run",
            "--full-scan",
            "adaptation_audit",
            "llm_recommendations",
            "### 五客户端完整用法速查表",
            "### 仓库目录结构速览",
        ):
            self.assertIn(req_token, readme_txt, f"README.md 缺少必需章节或参数说明: {req_token}")
        in_fence = False
        slash_violations: list[str] = []
        for lineno, ln in enumerate(readme_txt.splitlines(), start=1):
            if ln.strip().startswith("```"):
                in_fence = not in_fence
                continue
            if in_fence:
                continue
            clean = re.sub(r"`[^`]*`", "", ln)
            clean = re.sub(r"\]\([^)]*\)", "]", clean)
            clean = re.sub(r"</?a\b[^>]*>", "", clean)
            if "/" in clean:
                slash_violations.append(f"L{lineno}: {clean.strip()}")
        self.assertEqual(slash_violations, [], f"README.md 正文存在非规范斜杠拼接: {slash_violations}")

if __name__ == "__main__":
    unittest.main()
