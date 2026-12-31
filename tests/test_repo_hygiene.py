# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""仓库卫生校验：install.ps1 UTF-8 BOM 与其余受管文件无 BOM 纯 LF 校验、Markdown 零断链、单源 VERSION、资产清单与全仓脱敏。"""
from __future__ import annotations
import ast
import contextlib
import io
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
from runtime.l0_core import core
from runtime.l2_interop import catalog, peer_agent, peer_overlays, peer_stream, peer_worktree, r6_verify, select_card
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
            for lineno, line in enumerate(jlf.read_text(encoding="utf-8").split("\n"), start=1):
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
        ps1_file = str((REPO_ROOT / "install.ps1").resolve()).replace("'", "''")
        ps_cmd = (
            "$t=$null\n$e=$null\n"
            f"[void][System.Management.Automation.Language.Parser]::ParseFile('{ps1_file}', [ref]$t, [ref]$e)\n"
            "if ($e.Count -gt 0) {\nWrite-Error ($e | Out-String)\nexit 1\n}"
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
        self.assertEqual(repo_ver, "8.1.2")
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

    def test_codex_clean_preserves_windows_sandbox_driver(self) -> None:
        import types

        with tempfile.TemporaryDirectory(prefix="test-codex-winsb-") as tmp:
            root = Path(tmp).resolve()
            wrapper = root / "codex.cmd"
            wrapper.write_text("@echo off\r\n", encoding="utf-8")
            for mode, expected in (
                ("elevated", 'windows.sandbox="elevated"'),
                ("unelevated", 'windows.sandbox="unelevated"'),
                ('evil" & calc', ""),
            ):
                chome = root / f"home_{ len(expected) }_{1 if mode == 'elevated' else 0}"
                chome.mkdir(parents=True, exist_ok=True)
                (chome / "config.toml").write_text(
                    f'model = "gpt-6.3-astra"\n[windows]\nsandbox = {json.dumps(mode)}\n',
                    encoding="utf-8",
                )
                info = catalog.read_codex_config_readonly(chome)
                self.assertEqual(info["windows_sandbox"], mode if expected else "")
                nt_os = types.SimpleNamespace(**{**vars(os), "name": "nt"})
                with mock.patch.dict(os.environ, {"CODEX_HOME": str(chome)}), mock.patch.object(peer_overlays, "os", nt_os):
                    cmd = peer_overlays.build_command(
                        "codex",
                        model="gpt-6.3-astra",
                        effort="ultra",
                        binary=str(wrapper),
                        readonly=True,
                        skills=False,
                    )
                self.assertIn("--ignore-user-config", cmd)
                if expected:
                    self.assertIn(expected, cmd)
                else:
                    self.assertFalse(any(a.startswith("windows.sandbox=") for a in cmd))

    def test_cleanroom_counterexample_regressions(self) -> None:
        import time
        from runtime.axioms import meta_audit
        from runtime.l1_continuity import transcript, uguard_hook
        from runtime.l2_interop import catalog, peer_agent, peer_overlays, peer_worktree, select_card

        # 1. Oversized Stop JSON with trailing terminalStepType=INJECTED_RESPONSE or truncated closing brace
        pad = "x" * (uguard_hook._MAX_HOOK_STDIN_BYTES + 32)
        trailing_inj = (
            '{"sessionId":"sid-tail","cwd":".","finalModelOutput":"'
            + pad
            + '","terminalStepType":"INJECTED_RESPONSE"}'
        ).encode("utf-8")
        parsed_inj = uguard_hook._stop_prefix(trailing_inj)
        self.assertTrue(uguard_hook._is_injected_response_stop(parsed_inj))
        self.assertEqual(uguard_hook._stop_prefix(trailing_inj[:-1]), {})

        # 2. Blank line in JSONL transcript preserves pending question cards
        uf = transcript._UserFrames("s1")
        uf.pending.append(("ask_question", "call-1"))
        uf.pending_session = "s1"
        uf.consume(b"\n")
        self.assertEqual(uf.pending, [("ask_question", "call-1")])

        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, UGUARD_PEER_DEPTH="0", CAE_HARNESS_DEPTH="0")
        with tempfile.TemporaryDirectory(prefix="test-cleanroom-reg-") as tmp, mock.patch.dict(os.environ, env, clear=True):
            root = Path(tmp).resolve()
            # 3. Managed card, receipt, and KMA cache pruners preserve non-managed files/dirs
            cards_dir = root / "cards"
            cards_dir.mkdir()
            manual_card = cards_dir / "c-notes.html"
            manual_card.write_text("keep", encoding="utf-8")
            old_ts = time.time() - 3 * 86400
            os.utime(manual_card, (old_ts, old_ts))
            cur_card = cards_dir / "c-a1b2c3.html"
            cur_card.write_text("cur", encoding="utf-8")
            select_card._prune_selection_cards(cur_card)
            self.assertTrue(manual_card.is_file())

            rdir = root / "receipts"
            rdir.mkdir()
            foreign_stream = rdir / "metrics.stream.jsonl"
            foreign_stream.write_bytes(b"k" * 1024)
            os.utime(foreign_stream, (old_ts - 10 * 86400, old_ts - 10 * 86400))
            peer_worktree._prune_receipt_dir(rdir)
            self.assertTrue(foreign_stream.is_file())

            kma_parent = root / "kma"
            active_kma = kma_parent / "0123456789abcdef-fedcba987654-4.36.0"
            notes_dir = kma_parent / "notes"
            active_kma.mkdir(parents=True)
            notes_dir.mkdir(parents=True)
            os.utime(notes_dir, (old_ts, old_ts))
            meta_audit._prune_auditor_cache(active_kma)
            self.assertTrue(notes_dir.is_dir())

            # 4. npm .cmd shim ignores REM commented-out node entry
            shim_dir = root / "shim"
            shim_dir.mkdir()
            (shim_dir / "node.exe").write_bytes(b"MZ")
            (shim_dir / "old.js").write_text("// old\n", encoding="utf-8")
            (shim_dir / "main.js").write_text("// main\n", encoding="utf-8")
            shim_cmd = shim_dir / "tool.cmd"
            shim_cmd.write_text(
                '@ REM ELECTRON_RUN_AS_NODE=1 & node "%~dp0\\old.js" %*\r\n"%~dp0\\node.exe" "%~dp0\\main.js" %*\r\n',
                encoding="utf-8",
            )
            resolved_shim = peer_overlays._resolve_npm_cmd_shim(str(shim_cmd))
            self.assertIsNotNone(resolved_shim)
            self.assertEqual(Path(resolved_shim[1]).name, "main.js")
            self.assertEqual(
                catalog._codex_net_window({}, 272_000, {}, {"context_window": 128_000, "max_context_window": 128_000, "effective_context_window_percent": 95}),
                121_600,
            )

            # 5. Pre-ignored file renamed to untracked ?? and Windows case-only untracked rename preserved
            g_hooks = root / "hooks"
            g_hooks.mkdir()
            repo = root / "repo"
            repo.mkdir()
            g_cmd = [
                "git", "-c", f"core.hooksPath={g_hooks}", "-c", "commit.gpgSign=false",
                "-c", "user.name=T", "-c", "user.email=t@e",
            ]
            (repo / ".gitignore").write_text("*.tmp\n", encoding="utf-8")
            (repo / "allowed.py").write_text("x = 1\n", encoding="utf-8")
            (repo / "locked.txt").write_text("orig\n", encoding="utf-8")
            subprocess.run([*g_cmd, "init", "-q"], cwd=repo, check=True, capture_output=True)
            subprocess.run([*g_cmd, "add", "--", ".gitignore", "allowed.py", "locked.txt"], cwd=repo, check=True, capture_output=True)
            subprocess.run([*g_cmd, "commit", "-q", "-m", "init"], cwd=repo, check=True, capture_output=True)
            (repo / "keep.tmp").write_text(" precious \n", encoding="utf-8")
            (repo / "draft.txt").write_text("draft_v1\n", encoding="utf-8")
            case_sensitive = not (repo / "DRAFT.txt").exists()
            cli_py = root / "fake_cli.py"
            cli_py.write_text(
                "import json, pathlib, sys\nsys.stdin.read()\n"
                "pathlib.Path('keep.tmp').rename('keep.txt')\n"
                "pathlib.Path('draft.txt').rename('Draft.txt')\n"
                "pathlib.Path('locked.txt').write_text('bad\\n', encoding='utf-8')\n"
                "print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'OK'}}))\n",
                encoding="utf-8",
            )
            cli_wrap = root / ("fake_cli.cmd" if os.name == "nt" else "fake_cli")
            cli_wrap.write_text(
                f'@"{sys.executable}" -B -X utf8 "{cli_py}" %*\r\n'
                if os.name == "nt"
                else f'#!/bin/sh\nexec "{sys.executable}" -B -X utf8 "{cli_py}" "$@"\n',
                encoding="utf-8",
            )
            if os.name != "nt":
                cli_wrap.chmod(0o755)
            rc_p, rec_p = peer_agent.run_peer(
                target="codex",
                cwd=repo,
                prompt="测试改名保护",
                preset="work",
                allow_write=["allowed.py"],
                isolated_candidate=True,
                receipt_dir=root / "peer_rcpts",
                binary_override=str(cli_wrap),
            )
            self.assertEqual(rc_p, 3)
            self.assertIn(rec_p["rollback_status"], ("partial_failed", "unavailable"))
            self.assertEqual((repo / "locked.txt").read_text(encoding="utf-8"), "orig\n")
            names = sorted(p.name for p in repo.iterdir() if p.name.lower() == "draft.txt")
            self.assertEqual(names, ["Draft.txt", "draft.txt"] if case_sensitive else ["draft.txt"])
            if case_sensitive:
                self.assertEqual((repo / "Draft.txt").read_text(encoding="utf-8"), "draft_v1\n")
            self.assertTrue((repo / "keep.txt").is_file())
            self.assertEqual((repo / "keep.txt").read_text(encoding="utf-8"), " precious \n")
            self.assertTrue((repo / "draft.txt").is_file())
            self.assertEqual((repo / "draft.txt").read_text(encoding="utf-8"), "draft_v1\n")

class TestL2Boundaries(unittest.TestCase):
    def test_citation_integrity(self):
        path = "runtime/l2_interop/r6_verify.py"
        for ref in ("错" + path + "#L2", path + "#L2-L", path + "#L2-", "[x](" + path + "#L2-L)", "README.md#L1," + path + "#L0", "README.md#L1,install.py#L9999"):
            with self.subTest(ref=ref):
                self.assertFalse(r6_verify.verify_r6(REPO_ROOT, receipt_text=path + "#L1 " + ref)["ok"])
        self.assertTrue(r6_verify.verify_r6(REPO_ROOT, receipt_text="README.md#L1,install.py#L1")["ok"])
        report = r6_verify.verify_cleanroom_prompt("已知代码 /" + "home/demo_ident/a 正确")
        self.assertEqual(len(report["violations"]), 2)
        self.assertNotIn("demo_ident", str(report))
    def test_fixture_contract(self):
        def run(name, lines, ok, reason):
            vec = dict(id="probe", mock_files={name: dict(line_count=len(lines), lines=lines)}, receipt_text="a.py#L1", expected=dict(ok=ok, reason=reason))
            raw = json.dumps(dict(r6_verify_vectors=[vec])).encode()
            read = core.read_bounded_bytes
            with mock.patch.object(core, "read_bounded_bytes", side_effect=lambda p, n: raw if p == Path("fixture") else read(p, n)):
                return r6_verify.run_self_test(Path("fixture"))["ok"]
        with mock.patch.object(core, "atomic_write_text") as write:
            with self.assertRaises(ValueError):
                run("../sibling.py", [], False, "citation_file_not_found")
            write.assert_not_called()
        self.assertTrue(run("a.py", [], False, "line_range_out_of_bounds"))
        self.assertFalse(run("a.py", ["a"], "false", None))
    def test_scope_and_snapshot(self):
        w = peer_worktree
        self.assertEqual(w._find_out_of_scope_files(["straße.txt"], ["strasse.txt"]), ["straße.txt"])
        with mock.patch.object(w.os, "name", "posix"):
            for name in (".GITIGNORE", r"docs\.gitignore"):
                self.assertFalse(w._is_gitignore_relpath(name))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            leaf = root / "data"
            leaf.write_bytes(b"test")
            status, flags = subprocess.CompletedProcess([], 0, b"?? data\0"), subprocess.CompletedProcess([], 0, b"S state/receipts/item.md\0")
            with mock.patch.object(w, "_resolve_git_root", return_value=root), mock.patch.object(w.subprocess, "run", side_effect=[status, flags] * 2):
                before = w._git_worktree_snapshot(root)
                try:
                    leaf.chmod(0o444)
                    after = w._git_worktree_snapshot(root)
                finally:
                    leaf.chmod(0o666)
            self.assertEqual(set(before), {"data"})
            self.assertNotEqual(before["data"], after["data"])
    def test_shared_rollback_keeps_original_directory(self):
        w = peer_worktree
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            parent = root / "existing"
            parent.mkdir()
            baseline = w._directory_baseline(root)
            self.assertIn(parent, baseline)
            (parent / "created").mkdir()
            rel = "existing/created/new"
            (root / rel).write_bytes(b"x")
            after = {rel: ("??", 1, 0, hashlib.sha256(b"x").hexdigest(), 0o644)}
            with mock.patch.object(w, "_index_identity", return_value=b"same"), mock.patch.object(w, "_git_worktree_snapshot", side_effect=[after, {}]):
                status = w._rollback_changed_files(root, root, [rel], {}, after, {}, b"same", expect_full_restore=False, all_changed_files=[rel], directories_before=baseline)
            self.assertEqual(status, "rolled_back")
            self.assertTrue(parent.is_dir())
            self.assertFalse((parent / "created").exists())
            self.assertFalse((root / rel).exists())
    def test_opencode_overlay_limits_and_card(self):
        for raw in ('{"x":1e400}', '{"mcp":{"servers":{"s":{"a":' + "[" * 500 + "]" * 500 + "}}}}"):
            with self.subTest(size=len(raw)), self.assertRaises(ValueError):
                peer_overlays._build_opencode_env_overlay(headless=True, readonly=True, skills=False, config_dir=REPO_ROOT, base_env={"OPENCODE_CONFIG_CONTENT": raw})
        with self.assertRaises(ValueError):
            peer_overlays.format_opencode_model_selector("", "high")
        page = select_card._render_html({"clients": {}})
        for name in ("opencode", "dsh"):
            card = page.split(f'data-client="{name}"', 1)[1].split("</section>", 1)[0]
            self.assertIn('class="sel-effort" disabled', card)
    def test_stream_failure_precedence(self):
        evaluate = peer_stream.evaluate_stream_telemetry
        good = json.dumps(dict(type="item.completed", item=dict(type="agent_message", text="VERDICT: APPROVE")))
        for sep in ("\u2028", "\x85"):
            lines = [good, json.dumps(dict(type="turn.failed", message="a" + sep + "b"), ensure_ascii=False)]
            with self.subTest(sep=sep):
                self.assertEqual(evaluate("codex", "\n".join(lines)), evaluate("codex", lines))
                self.assertEqual(evaluate("codex", lines)["mapped_exit_code"], 1)
        failed = evaluate("codex", good, process_exit_code=1)
        self.assertEqual(failed["raw_verdict"], "APPROVE")
        self.assertEqual(failed["effective_verdict"], "failed_process")
        retry = dict(type="response.failed", event="retry", error="invalid_api_key")
        self.assertEqual(evaluate("codex", [json.dumps(retry), good])["error_code"], "missing_credential")
        msg = dict(type="item.completed", item=dict(type="error", message="Codex is ignoring invalid_api_key"))
        self.assertTrue(evaluate("codex", [json.dumps(msg), good])["ok"])
    def test_stream_roles_and_error_aliases(self):
        evaluate = peer_stream.evaluate_stream_telemetry
        def part(role, decision):
            return json.dumps(dict(type="text", part=dict(role=role, messageID=role, text="VERDICT: " + decision)))
        for role in ("user", "tool"):
            with self.subTest(role=role):
                self.assertEqual(evaluate("opencode", [part("assistant", "REJECT"), part(role, "APPROVE")])["verdict"], "review_rejected")
        for marker in (dict(event="result"), dict(type="result"), dict(type="session.result")):
            for nested in (False, True):
                with self.subTest(marker=marker, nested=nested):
                    data = dict(status="ERROR" if nested else "SUCCESS", error="invalid_api_key", response="VERDICT: APPROVE")
                    self.assertEqual(evaluate("agy", json.dumps(marker | (dict(result=data) if nested else data)))["error_code"], "missing_credential")
    def test_stream_diagnostic_and_bounds(self):
        for raw in (r'password="a\"TEST_SUFFIX"', "Authorization: bearer FAKE_TEST_SUFFIX"):
            with self.subTest(raw=raw):
                self.assertNotIn("TEST_SUFFIX", peer_stream._redact_diagnostic_text(raw))
        buf = peer_stream._BoundedLineBuffer(1024)
        for _ in range(10000):
            buf.append("")
        self.assertEqual(buf.total_count, 10000)
        self.assertLessEqual(max(len(buf.lines), len(buf._sizes)), 1024)
        for extract in (peer_stream._extract_agy_conversation_id, peer_stream._extract_opencode_session_id):
            self.assertEqual(extract("[" * 20000 + "]" * 20000), "")
        for code in (False, True, 0.0, 1.0):
            with self.subTest(code=code), self.assertRaises(ValueError):
                peer_stream._ensure_receipt_contract({}, client="codex", model="", preset="review", status="finished", verdict="", exit_code=code, process_exit_code=0, error_code=None)
    @contextlib.contextmanager
    def _peer_process(self):
        event = dict(type="item.completed", item=dict(type="agent_message", text="VERDICT: APPROVE"))
        proc = mock.Mock(stdin=io.StringIO(), stdout=io.StringIO(json.dumps(event)), stderr=io.StringIO(), returncode=0)
        proc.poll.side_effect = [None, 0]
        proc.wait.return_value = 0
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            work = root / "work"
            work.mkdir()
            env = dict(UGUARD_PEER_DEPTH="0", CAE_HARNESS_DEPTH="0", UGUARD_RECEIPT_STATE_DIR=str(root / "state"))
            with (mock.patch.dict(os.environ, env), mock.patch.object(tempfile, "tempdir", str(root)), mock.patch.object(subprocess, "Popen", return_value=proc),
                  mock.patch.object(catalog, "resolve_model_and_effort", return_value=("demo", "", "test")), mock.patch.object(catalog, "probe_auth_readiness", return_value=dict(ready=True, hint="ok")),
                  mock.patch.multiple(peer_agent, _attach_win_job=mock.DEFAULT, _resolve_git_root=mock.Mock(return_value=work), _git_head_state=mock.Mock(return_value=(True, "x", "", ())),
                                      _git_ignored_entries=mock.Mock(return_value=frozenset()), _git_index_entries=mock.Mock(return_value={}), _index_identity=mock.Mock(return_value=b"i"), _git_worktree_snapshot=mock.Mock(return_value={}))):
                yield dict(cwd=work, binary_override="demo", receipt_dir=root / "receipts", context_window_override=200000), proc
    def test_peer_cleanup_interrupted(self):
        paths, remove = [], shutil.rmtree
        def interrupted(path):
            paths.append(path)
            if len(paths) == 1:
                raise peer_agent._SignalInterrupt(2)
            remove(path)
        with self._peer_process() as (args, _), mock.patch.object(shutil, "rmtree", side_effect=interrupted), mock.patch.object(peer_agent, "_rollback_changed_files", return_value="rolled_back") as rollback:
            peer_agent._git_worktree_snapshot.side_effect = [{}, {"other": ("??", 1, 1, "x", 0o644)}]
            rc, data = peer_agent.run_peer(**args, target="dsh", prompt="x", preset="work", dsh_auth="native", isolated_candidate=True, allow_write=["allowed"])
            rollback.assert_called_once()
            self.assertEqual((rc, data["cleanup_status"], data["rollback_status"]), (3, "removed", "rolled_back"))
            self.assertFalse(paths[0].exists())
    def test_peer_answer_and_wait(self):
        with self._peer_process() as (args, proc), mock.patch.object(core, "atomic_write_text", side_effect=PermissionError):
            rc, data = peer_agent.run_peer(**args, target="codex", prompt="x")
            self.assertEqual((rc, data["ok"], data["answer_file"]), (1, False, None))
            self.assertEqual(data["error_code"], "answer_write_failed")
            self.assertEqual(json.loads(Path(data["receipt_file"]).read_text())["exit_code"], rc)
            proc.wait.assert_called_once_with(timeout=None)
    def test_peer_fd_interrupted(self):
        seen, real = [], os.fdopen
        def interrupt(fd, *args, **kw):
            if not seen:
                seen.append(fd)
                raise KeyboardInterrupt
            return real(fd, *args, **kw)
        with self._peer_process() as (args, _), mock.patch.object(os, "fdopen", side_effect=interrupt):
            rc, _ = peer_agent.run_peer(**args, target="codex", prompt="x")
            self.assertEqual(rc, 130)
            try:
                os.fstat(seen[0])
            except OSError as exc:
                self.assertEqual(exc.errno, peer_agent.errno.EBADF)
            else:
                os.close(seen[0])
                self.fail("中断后仍持有流文件描述符")
    def test_peer_arguments(self):
        with self._peer_process() as (args, _):
            for path in ("源文件/*", "D:\\src\\*", "src/[ab].py"):
                with self.subTest(path=path):
                    self.assertEqual(peer_agent.run_peer(**args, target="codex", prompt="@" + path, dry_run=True)[0], 4)
            for timeout in (float("nan"), float("inf")):
                with self.subTest(timeout=timeout):
                    self.assertEqual(peer_agent.run_peer(**args, target="codex", prompt="x", dry_run=True, timeout=timeout)[0], 2)
            for source in ("--prompt", "--prompt-file"):
                with self.subTest(source=source), mock.patch.object(Path, "expanduser", side_effect=RuntimeError), contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(peer_agent.main(["--target", "codex", "--dry-run", "--cwd", "~", source, "x"]), 2)
    def test_flat_import_under_isolated_python(self):
        script = "\n".join([
            "import sys; from pathlib import Path; root = Path(sys.argv[1])",
            'sys.path[:0] = [str(root / "runtime" / name) for name in ("l2_interop", "l0_core")]; sys.modules["runtime"] = None',
            "import peer_agent, slice_budget",
            "assert peer_agent._evaluate_slice_budget is slice_budget.evaluate_slice_budget and peer_agent._preflight_slice_files is slice_budget.preflight_slice_files",
            'assert slice_budget.core.__name__ == "core"',
            'print(peer_agent._eval_slice_budget_check("x", effective_net_window_tokens=100, audit_mode=True, fanout=1, slice_files=["VERSION#L1-L1"], cwd=root)["raw_utf8_bytes"])',
        ])
        result = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", "-c", script, str(REPO_ROOT)], capture_output=True, check=True, timeout=15)
        self.assertEqual(int(result.stdout), len((REPO_ROOT / "VERSION").read_bytes()) + 1)
    def test_catalog_binary_paths(self):
        bad, good = REPO_ROOT / "Antigravity IDE/bin/agy.cmd", REPO_ROOT / "cli/bin/agy.cmd"
        nt = mock.Mock(wraps=os, name="nt")
        nt.name, nt.path, nt.pathsep = "nt", os.path, os.pathsep
        nt.environ = {"PATH": os.pathsep.join(map(str, (bad.parent, good.parent)))}
        def which(command, **kw):
            return str(good if "cli" in str(kw.get("path", command)) else bad)
        with mock.patch.object(catalog, "os", nt), mock.patch.object(shutil, "which", side_effect=which), mock.patch.object(Path, "is_file", lambda p: p in (good, bad)):
            self.assertIn(str(good), catalog._candidate_binaries("agy"))
        posix = mock.Mock(wraps=os)
        posix.name, posix.path, posix.environ, posix.X_OK, posix.pathsep = "posix", os.path, {"PATH": ""}, os.X_OK, os.pathsep
        posix.access.return_value = False
        with mock.patch.object(catalog, "os", posix), mock.patch.object(Path, "is_file", return_value=True), mock.patch.object(shutil, "which", return_value=None), mock.patch.object(catalog, "_is_gui_wrapper_path", return_value=False):
            self.assertEqual(catalog._candidate_binaries("dsh"), [])
        shallow = Path(REPO_ROOT.anchor) / "flat/catalog.py"
        with mock.patch.object(catalog, "__file__", str(shallow)), mock.patch.object(Path, "is_file", return_value=False):
            self.assertEqual(catalog.default_profile_path(), shallow.parent.parent / "fleet_profile.json")
    def test_catalog_diagnostics(self):
        self.assertNotIn("probe", catalog._redact_url("https://probeUser:probePass@[bad/v1?probeQuery#probeFrag"))
        for path in ("/" + "home/probeUser/db", "D:" + "\\Users\\probeUser\\db"):
            with self.subTest(path=path), mock.patch.object(core, "readonly_sqlite_snapshot", side_effect=PermissionError(path)) as read:
                report = catalog.read_ccswitch_readonly(REPO_ROOT, REPO_ROOT / "VERSION")
                self.assertEqual(read.call_count, 2)
                self.assertTrue(report["read_error"])
                self.assertNotIn("probeUser", str(report))
    def test_catalog_bounded_inputs(self):
        with mock.patch.object(Path, "is_file", return_value=True):
            for reader, prefix in ((catalog.read_codex_config_readonly, "x="), (catalog.read_opencode_config_readonly, "")):
                with self.subTest(reader=reader.__name__), mock.patch.object(core, "read_bounded_bytes", return_value=(prefix + "[" * 15000 + "]" * 15000).encode()):
                    self.assertFalse(reader(REPO_ROOT)["present"])
            with self.subTest(kind="oversize"), mock.patch.object(core, "read_bounded_bytes", side_effect=ValueError("limit")):
                self.assertFalse(catalog.probe_dsh_profile_readonly(REPO_ROOT)["source"])
            for value in ("# placeholder", "null", "~", "NULL # comment"):
                with self.subTest(value=value), mock.patch.object(core, "read_bounded_bytes", return_value=f"- id: agent-default-model\n  config:\n    model: {value}\n".encode()):
                    self.assertEqual(catalog.probe_dsh_profile_readonly(REPO_ROOT)["model"], "")
            for value, expected in ((True, []), ("KEY_ENV", ["KEY_ENV"]), (["ENV"], ["ENV"])):
                with self.subTest(env=value), mock.patch.object(core, "read_bounded_bytes", return_value=json.dumps({"provider": {"test": {"env": value}}}).encode()):
                    self.assertEqual(catalog.read_opencode_config_readonly(REPO_ROOT)["providers"]["test"]["env_vars"], expected)
    def test_catalog_credentials(self):
        for val in ("false", "0", "off", "true"):
            with self.subTest(val=val):
                self.assertEqual(catalog._extract_agy_ccswitch_card({"env": {"GOOGLE_GENAI_USE_VERTEXAI": val}})["has_api_override"], val == "true")
        raw = json.dumps({"openai": {"type": "api", "key": ""}, "valid": {"type": "oauth", "access": "example"}}).encode()
        with mock.patch.object(Path, "is_file", return_value=True), mock.patch.object(core, "read_bounded_bytes", return_value=raw):
            with self.subTest(source="json"):
                self.assertEqual(catalog._probe_opencode_auth_json_files(data_dir=REPO_ROOT, home=None)[1], [("valid", "auth_json:oauth")])
        with contextlib.closing(sqlite3.connect(":memory:")) as db:
            db.execute("CREATE TABLE credential (integration_id, active, value)")
            db.executemany("INSERT INTO credential VALUES (?,1,?)", [("empty", None), ("blank", " "), ("metadata", '{"type":"api","key":""}'), ("valid", '{"type":"api","key":"example"}')])
            self.assertEqual(catalog._read_opencode_credentials(db, {"credential"})["ready"], [("valid", "db:api")])
    def test_catalog_current_cards(self):
        with contextlib.closing(sqlite3.connect(":memory:")) as db:
            db.execute("CREATE TABLE providers (name, is_current, settings_config)")
            db.executemany("INSERT INTO providers VALUES (?,1,?)", [("one", '{"env":{"ANTHROPIC_MODEL":"claude-a","ANTHROPIC_BASE_URL":"https://example.invalid"}}'), ("two", "{}")])
            info = catalog._read_ccswitch_tables(db, {"providers"})
            self.assertEqual(info["active_model"], info["active_cards_by_app"]["claude"]["model"])
            self.assertNotIn("example.invalid", str(info["active_card_tuning"]))
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "", "ANTHROPIC_AUTH_TOKEN": ""}), mock.patch.object(catalog, "read_ccswitch_readonly", side_effect=AssertionError("不应重新采样")):
            self.assertIn("ready", catalog.probe_auth_readiness("claude", cc_snapshot={}))
            self.assertIn("models", catalog._build_client_catalog("claude", {}, cc_snapshot={}))
    def test_catalog_profile_fields(self):
        with self.subTest(key="subscription_matrix"):
            self.assertEqual(catalog._profile_models_map({"subscription_matrix": [1]}), {})
        for key in ("selection_policy", "client_catalog_rules"):
            with self.subTest(key=key):
                self.assertEqual(catalog._client_selection_rules({key: [1]}, "codex"), {})
        for target, slug, expected in (("opencode", "opencode/demo-free", 200000), ("claude", "claude-demo[1m]", 1048576)):
            for val in (True, -1, "bad", None, 300):
                with self.subTest(target=target, val=val):
                    self.assertEqual(catalog.resolve_effective_net_window(target, slug, profile={"model_families": {slug: {"effective_net_window_tokens": val}}}), 300 if val == 300 else expected)
    def test_catalog_auto_selection(self):
        path = REPO_ROOT / "VERSION"
        with mock.patch.object(catalog, "_codex_models_cache", return_value=("", {})) as cache, mock.patch.object(catalog, "read_codex_config_readonly", return_value={"model": "-flag"}), mock.patch.object(core, "load_profile_with_local", return_value={}):
            with self.subTest(model="invalid"):
                self.assertEqual(catalog.resolve_model_and_effort("codex", profile_path=path)[0], "")
            for builtins in (None, [dict(slug="demo", enabled=False)], [dict(slug="demo", auto_selectable=False)]):
                with self.subTest(builtins=builtins):
                    rows = catalog._build_client_catalog("codex", {"selection_policy": {"clients": {"codex": {"builtin_models": builtins}}}})["models"]
                    self.assertFalse(any(m["auto_selectable"] and m["slug"] == "demo" for m in rows))
            cache.return_value = ("", {"demo": dict(slug="demo", supported_reasoning_levels=1)})
            self.assertEqual(catalog.resolve_model_and_effort("codex", profile_path=path)[0], "demo")
    def test_catalog_explicit_selection(self):
        cc = dict(catalog._ccswitch_defaults(), active_card="Anthropic", settings_model="claude-default", claude_settings_tuning=dict(base_url="https://api.anthropic.com"), cards=[dict(model="deepseek-chat", active=False)])
        with mock.patch.object(core, "load_profile_with_local", return_value={}):
            for query in ("deepseek-chat", "\n", "claude-demo\n"):
                with self.subTest(query=query), self.assertRaises(ValueError):
                    catalog.resolve_model_and_effort("claude", query, cc_snapshot=cc, profile_path=REPO_ROOT / "VERSION")
            cc["proxy_takeover"] = ["claude"]
            self.assertEqual(catalog.resolve_model_and_effort("claude", "deepseek-chat", cc_snapshot=cc, profile_path=REPO_ROOT / "VERSION")[0], "deepseek-chat")
    def test_post_repair_cleanroom_regressions(self):
        from runtime.l3_meta import deploy, evolve, render
        for cmd in (r'python "hooks\uguard_hook.py" --event Stop', r"python hooks\uguard_hook.py --event Stop", r"python runtime\l1_continuity\uguard_hook.py"):
            with self.subTest(cmd=cmd):
                self.assertTrue(render._managed_command(cmd, Path(r"runtime\l1_continuity") if "runtime" in cmd else None))
        self.assertEqual(render.strip_codex_config_toml_with_ownership("x = nan\n", None), ("x = nan\n", False))
        self.assertNotIn("--agent", peer_overlays.build_command("agy", "x", skills=False, readonly=True))
        self.assertEqual(evolve._parse_compaction_buffer_ratio(1, 10**309), 0.0)
        warns: list[dict] = []
        evolve._audit_opencode_agent_config({"clients": {"opencode": {"installed": True}}}, {}, {"present": True, "model": "OpenAI/m", "plugins": ["-opencode.provider.openai-context-caps"], "providers": {"openai": {"models": {"m": {"limit": {"context": 2000000}}}}}, "compaction": {"auto": True, "buffer": 200000}}, None, warns)
        self.assertTrue(any(w["code"] == "opencode_compaction_headroom_low" for w in warns))
        with self._peer_process() as (args, _), mock.patch.object(peer_agent, "_close_process_io", side_effect=OSError("poll_err")):
            rc_p, data_p = peer_agent.run_peer(**args, target="dsh", prompt="x", preset="clean", dsh_auth="native")
            self.assertEqual((rc_p, data_p["cleanup_status"]), (1, "removed"))
            self.assertEqual([p for p in Path(args["receipt_dir"]).parent.iterdir() if p.name.startswith("cae-dsh")], [])
        with tempfile.TemporaryDirectory() as tmp:
            broot = Path(tmp) / "bkp"
            broot.mkdir()
            f1, f2 = Path(tmp) / "a.txt", Path(tmp) / "b.txt"
            f1.write_bytes(b"old1")
            f2.write_bytes(b"old2")
            plan = deploy.DeployPlan(writes={f1: b"new1", f2: b"new2"}, observed={f1: b"old1", f2: b"old2"})
            orig_w = deploy.core.atomic_write_bytes
            def fail_second_and_rollback(p, data, **kw):
                if p == f2 or (p == f1 and data == b"old1"):
                    raise OSError("disk_full")
                return orig_w(p, data, **kw)
            with mock.patch.object(deploy, "_backup_root", return_value=broot), mock.patch.object(deploy.core, "atomic_write_bytes", side_effect=fail_second_and_rollback):
                with self.assertRaisesRegex(RuntimeError, "备份清单"):
                    deploy.apply_plan(plan, sandbox=True)
            self.assertTrue((broot / "manifest.json").is_file())

class TestGfmMathAndLayout(unittest.TestCase):
    def test_gfm_math_and_layout(self) -> None:
        from runtime.l3_meta.charter_hygiene import _check_gfm_math_and_layout as check
        for bad in (r"$\{x$", r"$x\|y$", "$x^{2}_i$", "$x^{2} _i$", "$x^{2}_ i$", "$_ i$", r"$a\medspace b$", "$a*b$", "，$x$", "| $a|b$ |", "A | B\n--- | ---\n#1 | $a|b$", "A | B\n--- | ---\n1\n$a|b$", "前文\n```math\nx\n```", "```math\nx\n```\n后文", " ```math\nx\n ```", "$a<b$", "*见 $x$*", "*先取\n$x$*", "- *先取\n  $x$*", "(_a)，_见 $x_1$_", '<a id="x"></a>\n# 标题', "$$x$$", "$$\n<p>=0\n$$", "> ```math\n> x\n> ```"):
            check("doc.md", bad, issues := [])
            self.assertTrue(issues, bad)
        check("CHANGELOG.md", "---\nx: $x\n---\n<!-- $x --> ``$x`` $x$。[甲](hooks/_lib/a.py) $x^{2} _ i$ [乙](hooks/_lib/b.py) 分隔符 | 令 $\\lvert x \\rvert=1$。\n- 项一 (_a)\n- 项二 $x$ (b_)\n\n前文 (_a)\n> 引用 $x$ (b_)\n\nA | B\n--- | ---\n*甲 | $x$*\n\n    echo \"$HOME\"\n\n```math\n\\{x\\|y}_i *\n```\n\n~~~py\n$bad\n~~~\n## [8.1.0]\n，$x$", issues := [])
        self.assertEqual(issues, [])
if __name__ == "__main__":
    unittest.main()
