# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""L3 分层边界、跨 Shell 安全转义、历史哈希账本零误删升级、全局载体契约与五端隔离部署全周期测试。"""
from __future__ import annotations
import ast
import contextlib
import hashlib
import inspect
import io
import json
import os
import re
import shlex
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import tomllib
import unittest
from contextlib import closing
from pathlib import Path, PurePosixPath
from unittest import mock
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
import install as install_mod
from runtime.l3_meta import charter_check, deploy, evolve, probe, render
L3_ATTACKS_FIXTURE = REPO_ROOT / "tests" / "fixtures" / "l3" / "deploy_and_render_attacks.json"
PLATFORM_SKIP_ALLOWLIST: frozenset[str] = frozenset({"test_windows_powershell51_ast_helpers_and_long_paths"})
_CODEX_HOOKS_ALLOWED_TOP_KEYS = frozenset({"hooks"})
_CODEX_HOOKS_ALLOWED_EVENTS = frozenset({"PreToolUse", "PostToolUse", "SessionStart", "UserPromptSubmit", "Stop"})
_CODEX_HOOKS_ALLOWED_GROUP_KEYS = frozenset({"matcher", "hooks"})
_CODEX_HOOKS_ALLOWED_ENTRY_KEYS = frozenset({
    "type",
    "command",
    "commandWindows",
    "timeout",
    "async",
    "statusMessage",
    "onFailure",
    "includeWorkspaceRoots",
    "additionalContextLimit",
})

def _imported_top_packages(py_file: Path) -> set[str]:
    tree = ast.parse(py_file.read_text(encoding="utf-8-sig"), filename=str(py_file))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            found.add(node.module)
    return found

class TestL3MetaInstall(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.attacks = json.loads(L3_ATTACKS_FIXTURE.read_text(encoding="utf-8"))

    def _platform_skip(self, reason: str) -> None:
        self.assertIn(self._testMethodName, PLATFORM_SKIP_ALLOWLIST, f"禁止未登记于 PLATFORM_SKIP_ALLOWLIST 的 skipTest: {self._testMethodName}")
        self.skipTest(reason)

    def test_strict_one_way_layer_dependencies_and_skip_allowlist_ast(self) -> None:
        ast_audit = charter_check._check_one_way_ast_layers(REPO_ROOT)
        self.assertTrue(ast_audit["ok"], f"AST 单向分层或平铺规范校验未通过: {ast_audit['issues']}")
        rules: dict[str, set[str]] = {
            "l0_core": {"runtime.l0_core"},
            "l1_continuity": {"runtime.l0_core", "runtime.l1_continuity"},
            "history": {"runtime.l0_core", "runtime.history"},
            "l2_interop": {"runtime.l0_core", "runtime.l2_interop"},
            "axioms": {"runtime.l0_core", "runtime.axioms"},
            "l3_meta": {"runtime.l0_core", "runtime.l1_continuity", "runtime.history", "runtime.l2_interop", "runtime.l3_meta"},
        }
        actual_runtime_pkgs = {
            p.name for p in (REPO_ROOT / "runtime").iterdir() if p.is_dir() and p.name != "__pycache__"
        }
        self.assertEqual(actual_runtime_pkgs, set(rules.keys()))
        for layer, allowed in rules.items():
            layer_dir = REPO_ROOT / "runtime" / layer
            self.assertTrue(layer_dir.is_dir(), f"缺少层目录: {layer_dir}")
            for py_file in sorted(layer_dir.rglob("*.py")):
                if "__pycache__" in py_file.parts:
                    continue
                for imp in _imported_top_packages(py_file):
                    self.assertFalse(imp == "isolated" or imp.startswith("isolated."), f"{py_file} 禁止导入 isolated")
                    if imp == "runtime" or imp.startswith("runtime."):
                        parts = imp.split(".")
                        pkg = ".".join(parts[:2]) if len(parts) >= 2 else imp
                        self.assertIn(pkg, allowed, f"违反单向分层约束: {py_file.relative_to(REPO_ROOT)} -> {imp}")
        for imp in _imported_top_packages(REPO_ROOT / "install.py"):
            self.assertFalse(
                imp == "isolated"
                or imp.startswith(("isolated.", "runtime.axioms", "runtime.numerical")),
                f"install.py 违反域隔离导入: {imp}",
            )
        # 确保本测试文件不存在绕过 _platform_skip 的裸 self.skipTest 调用
        self_tree = ast.parse(Path(__file__).read_text(encoding="utf-8"), filename=__file__)
        for fn in ast.walk(self_tree):
            if isinstance(fn, ast.FunctionDef) and fn.name.startswith("test_"):
                for sub in ast.walk(fn):
                    if (isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute) and sub.func.attr == "skipTest"):
                        self.fail(f"{fn.name} 必须通过 _platform_skip 并在 PLATFORM_SKIP_ALLOWLIST 登记")

    def test_fixture_group1_shell_quoting_cwd_probe_and_hook_wire_schema(self) -> None:
        sq = self.attacks["shell_quoting_attacks"]
        # 1. POSIX 单引号安全转义（反引号、$(...)、$VAR、嵌套单引号与管道分号元字符）
        posix_case = sq["posix_backtick_and_dollar_injection"]
        expected_posix = posix_case["expected"]
        self.assertEqual(
            render.format_posix_command(posix_case["python_path"], posix_case["script_path"]),
            expected_posix["expected_rendered_posix_command"],
        )
        forbidden_res = [re.compile(pat) for pat in expected_posix["forbidden_regex_patterns"]]
        all_posix_variants = [
            {"case_id": "primary", "python_path": posix_case["python_path"], "script_path": posix_case["script_path"]},
            *posix_case["adversarial_variants"],
        ]
        cmd_tpl = "{{PEER_CMD}}\n{{SLICE_BUDGET_CMD}}\n{{R6_VERIFY_CMD}}\n{{HISTORY_CMD}}\n{{AXIOMS_CMD}}\n"
        with self.assertRaises(ValueError):
            render.render_text("{{NUMERICAL_CMD}}", render.make_render_context("codex", python_exe="python3.14", client_home=Path("/opt/c"), platform_name="posix"))
        for variant in all_posix_variants:
            py_p = variant["python_path"]
            sc_p = variant["script_path"]
            client_home = Path(sc_p).parent
            direct_cmd = render.format_posix_command(py_p, sc_p)
            self.assertEqual(shlex.split(direct_cmd, posix=True), [py_p, sc_p], variant["case_id"])
            for rx in forbidden_res:
                self.assertIsNone(rx.search(direct_cmd), f"{variant['case_id']}: {direct_cmd}")
            for cli in ("antigravity", "codex", "claude"):
                hooks_obj = render.render_hooks_json(cli, py_p, client_home, platform_name="posix")
                blob = json.dumps(hooks_obj, ensure_ascii=False)
                self.assertNotIn("PostCompact", blob)
                self.assertNotIn("PreToolUse", blob)
                self.assertNotIn("--log-dir", blob)
                cmd_str = (
                    hooks_obj["user-guard-lifecycle"]["SessionStart"][0]["command"]
                    if cli == "antigravity"
                    else hooks_obj["hooks"]["SessionStart"][0]["hooks"][0]["command"]
                )
                for rx in forbidden_res:
                    self.assertIsNone(rx.search(cmd_str), f"{cli}/{variant['case_id']}: {cmd_str}")
                parsed_tokens = shlex.split(cmd_str, posix=True)
                self.assertEqual(parsed_tokens[0], py_p)
                expected_hook = "./hooks/uguard_hook.py" if cli == "antigravity" else f"{client_home.as_posix()}/hooks/uguard_hook.py"
                self.assertIn(expected_hook, parsed_tokens)
            for cli in deploy.ALL_CLIENTS:
                ctx = render.make_render_context(cli, python_exe=py_p, client_home=client_home, platform_name="posix")
                rendered_cmds = render.render_text(cmd_tpl, ctx)
                for line in rendered_cmds.strip().splitlines():
                    for rx in forbidden_res:
                        self.assertIsNone(rx.search(line), f"{cli}/{variant['case_id']}: {line}")
                    toks = shlex.split(line, posix=True)
                    self.assertEqual(toks[0], py_p)
        # 校验控制字符在各平台均被严格拦截，且 DSH/OpenCode 钩子为空字典
        self.assertEqual(render.render_hooks_json("dsh", "/usr/bin/python3.14", Path("/tmp/d")), {})
        self.assertEqual(render.render_hooks_json("opencode", "/usr/bin/python3.14", Path("/tmp/o")), {})
        for bad_py in ("python\n-c x", "python\x00", "python\r"):
            with self.assertRaises(ValueError):
                render.render_hooks_json("codex", bad_py, Path("/tmp/c"), platform_name="posix")
        # 校验 Codex hooks.json Draft-07 additionalProperties: false 官方键集与全源 SessionStart
        codex_h = render.render_hooks_json("codex", "/opt/py/bin/python3.14", Path("/opt/codex_home"), platform_name="posix")
        self.assertTrue(set(codex_h.keys()) <= _CODEX_HOOKS_ALLOWED_TOP_KEYS)
        self.assertEqual(set(codex_h["hooks"].keys()), {"SessionStart", "UserPromptSubmit", "Stop"})
        self.assertTrue(set(codex_h["hooks"].keys()) <= _CODEX_HOOKS_ALLOWED_EVENTS)
        self.assertNotIn("matcher", codex_h["hooks"]["SessionStart"][0])
        for groups in codex_h["hooks"].values():
            for grp in groups:
                self.assertTrue(set(grp.keys()) <= _CODEX_HOOKS_ALLOWED_GROUP_KEYS)
                for ent in grp["hooks"]:
                    self.assertTrue(set(ent.keys()) <= _CODEX_HOOKS_ALLOWED_ENTRY_KEYS)
        # 2. Windows 按客户端实际执行器 Shell 区分（Claude Git Bash 严禁 PowerShell '& ' 前缀）
        win_case = sq["windows_claude_git_bash_no_powershell_call_op"]
        claude_exp = win_case["client_expectations"]["claude"]
        win_client_home = Path(win_case["script_path"]).parent.parent
        for py_variant in (win_case["python_path"], win_case["python_path_backslash_variant"]):
            cl_hooks = render.render_hooks_json("claude", py_variant, win_client_home, platform_name=win_case["platform"])
            cl_cmd = cl_hooks["hooks"]["SessionStart"][0]["hooks"][0]["command"]
            for bad_prefix in claude_exp["forbidden_prefixes"]:
                self.assertFalse(cl_cmd.lstrip().startswith(bad_prefix), cl_cmd)
            self.assertIn(f'"{win_case["python_path"]}"', cl_cmd)
            self.assertIn(f'"{win_case["script_path"]}"', cl_cmd)
            cl_toks = shlex.split(cl_cmd, posix=True)
            self.assertEqual(cl_toks[0], win_case["python_path"])
            self.assertIn(win_case["script_path"], cl_toks)
            cl_ctx = render.make_render_context("claude", python_exe=py_variant, client_home=win_client_home, platform_name=win_case["platform"])
            cl_skill_txt = render.render_text("```{{SHELL}}\n{{PEER_CMD}} --card\n```\n", cl_ctx)
            self.assertNotIn("```powershell", cl_skill_txt)
            self.assertNotIn("```bash", cl_skill_txt)
            skill_cmd_line = cl_skill_txt.splitlines()[1]
            for bad_prefix in claude_exp["forbidden_prefixes"]:
                self.assertFalse(skill_cmd_line.lstrip().startswith(bad_prefix), skill_cmd_line)
            self.assertEqual(shlex.split(skill_cmd_line, posix=True)[0], win_case["python_path"])
            for ps_cli in ("antigravity", "codex"):
                ps_ctx = render.make_render_context(ps_cli, python_exe=py_variant, client_home=win_client_home, platform_name=win_case["platform"])
                ps_skill_txt = render.render_text("```{{SHELL}}\n{{PEER_CMD}} --card\n```\n", ps_ctx)
                self.assertIn("```powershell\n", ps_skill_txt)
                self.assertTrue(ps_skill_txt.splitlines()[1].startswith(f'& "{win_case["python_path"]}" '))
                ps_hooks = render.render_hooks_json(ps_cli, py_variant, win_client_home, platform_name=win_case["platform"])
                ps_hcmd = (
                    ps_hooks["user-guard-lifecycle"]["SessionStart"][0]["command"]
                    if ps_cli == "antigravity"
                    else ps_hooks["hooks"]["SessionStart"][0]["hooks"][0]["command"]
                )
                self.assertIn(f'"{win_case["python_path"]}"', ps_hcmd)
        # 3. Windows 防 CWD 二进制劫持探测（剥离 ""、"."、".\"、"./" 与 CWD 真实路径）
        cwd_case = sq["windows_cwd_hijack_probe"]
        with tempfile.TemporaryDirectory(prefix="t-l3-cwd-hijack-") as tmp:
            base = Path(tmp).resolve()
            decoy_cwd = base / "untrusted_cwd"
            trusted_bin = base / "trusted_bin"
            decoy_cwd.mkdir()
            trusted_bin.mkdir()
            for decoy_name in (*cwd_case["decoy_cwd_binaries"], *cwd_case["decoy_cwd_pathext_scripts"], "zotero-mcp.exe", "zotero-mcp.cmd"):
                (decoy_cwd / decoy_name).write_bytes(b"MZ-DECOY")
            polluted_entries = [*cwd_case["polluted_path_prefixes"], str(decoy_cwd), str(trusted_bin)]
            polluted_path = ";".join(polluted_entries)
            clean_dirs = probe.sanitize_windows_search_dirs(polluted_path, cwd=decoy_cwd, is_windows=True)
            self.assertEqual(clean_dirs, [str(trusted_bin)])
            for stem in ("agy", "codex", "python", "zotero-mcp"):
                self.assertIsNone(probe.safe_which(stem, path=polluted_path, cwd=decoy_cwd, is_windows=True), f"CWD 诱饵不得被命中: {stem}")
            real_agy = trusted_bin / "agy.exe"
            real_zotero = trusted_bin / "zotero-mcp.exe"
            real_agy.write_bytes(b"MZ-TRUSTED")
            real_zotero.write_bytes(b"MZ-TRUSTED")
            hit_agy = probe.safe_which("agy", path=polluted_path, cwd=decoy_cwd, is_windows=True)
            self.assertEqual(hit_agy, str(real_agy))
            self.assertFalse(probe.is_resolved_in_cwd(real_agy, cwd=decoy_cwd, is_windows=True))
            self.assertTrue(probe.is_resolved_in_cwd(decoy_cwd / "agy.exe", cwd=decoy_cwd, is_windows=True))
            fake_rec = {
                "installed": True,
                "cli_installed": True,
                "cli_path": str(decoy_cwd / "codex.exe"),
                "cli_version": "9.9.9",
                "cli_installations": [{"path": str(decoy_cwd / "codex.exe"), "version": "9.9.9"}],
            }
            scrubbed = probe._scrub_client_probe_cwd_hits(fake_rec, cwd=decoy_cwd, is_windows=True)
            self.assertFalse(scrubbed["installed"])
            self.assertFalse(scrubbed["cli_installed"])
            self.assertIsNone(scrubbed["cli_path"])
            kept_posix = probe._scrub_client_probe_cwd_hits(fake_rec, cwd=decoy_cwd, is_windows=False)
            self.assertTrue(kept_posix["installed"])
            # 跨平台 Windows 反斜杠路径 CWD 诱饵剔除、多候选安全回退及 cwd=None 下合法 C:\bin\codex.exe 免误杀校验
            self.assertTrue(probe.is_resolved_in_cwd(r"C:\bad\codex.exe", cwd=Path(r"C:\bad"), is_windows=True))
            self.assertFalse(probe.is_resolved_in_cwd(r"C:\bin\codex.exe", cwd=None, is_windows=True))
            win_decoy_only = {
                "installed": True,
                "cli_path": r"C:\bad\codex.exe",
                "cli_version": "9.9.9",
                "cli_installations": [{"path": r"C:\bad\codex.exe", "version": "9.9.9"}],
            }
            scrub_win_only = probe._scrub_client_probe_cwd_hits(win_decoy_only, cwd=Path(r"C:\bad"), is_windows=True)
            self.assertFalse(scrub_win_only["installed"])
            self.assertIsNone(scrub_win_only["cli_path"])
            self.assertEqual(scrub_win_only["cli_installations"], [])
            win_fallback = {
                "installed": True,
                "cli_path": r"C:\bad\codex.exe",
                "cli_version": "9.9.9",
                "cli_installations": [
                    {"path": r"C:\bad\codex.exe", "version": "9.9.9"},
                    {"path": r"C:\bin\codex.exe", "version": "1.2.3"},
                ],
            }
            scrub_fb = probe._scrub_client_probe_cwd_hits(win_fallback, cwd=Path(r"C:\bad"), is_windows=True)
            self.assertTrue(scrub_fb["installed"])
            self.assertEqual(scrub_fb["cli_path"], r"C:\bin\codex.exe")
            self.assertEqual(scrub_fb["cli_version"], "1.2.3")
            win_legit = {
                "installed": True,
                "cli_path": r"C:\bin\codex.exe",
                "cli_version": "1.2.3",
                "cli_installations": [{"path": r"C:\bin\codex.exe", "version": "1.2.3"}],
            }
            scrub_legit = probe._scrub_client_probe_cwd_hits(win_legit, cwd=None, is_windows=True)
            self.assertTrue(scrub_legit["installed"])
            self.assertEqual(scrub_legit["cli_path"], r"C:\bin\codex.exe")

    def test_fixture_group2_hash_ledger_upgrade_and_agy_h10_boundary(self) -> None:
        scenarios = self.attacks["safe_upgrade_ledger_scenarios"]
        v7_case = scenarios["v7_legacy_hash_exact_match_vs_user_files"]
        f_unmod = v7_case["files"]["unmodified_v7_managed"]
        f_note = v7_case["files"]["user_custom_note"]
        f_mod = v7_case["files"]["user_modified_legacy_file"]
        self.assertEqual(hashlib.sha256(f_unmod["content"].encode("utf-8")).hexdigest(), f_unmod["sha256"])
        self.assertEqual(hashlib.sha256(f_mod["base_v7_content"].encode("utf-8")).hexdigest(), f_mod["base_v7_sha256"])
        self.assertNotEqual(hashlib.sha256(f_mod["content"].encode("utf-8")).hexdigest(), f_mod["base_v7_sha256"])
        # A. 原样加载 fixture mock_v7_historical_ledger 在无 manifest 目录实测升级核销与保护
        with tempfile.TemporaryDirectory(prefix="t-l3-v7-mock-ledger-") as tmp:
            base = Path(tmp).resolve()
            targets = deploy.ClientTargets(*(base / c for c in deploy.ALL_CLIENTS))
            croot = targets.codex
            p_unmod = croot / f_unmod["relpath"]
            p_note = croot / f_note["relpath"]
            p_mod = croot / f_mod["relpath"]
            for p, content in ((p_unmod, f_unmod["content"]), (p_note, f_note["content"]), (p_mod, f_mod["content"])):
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(content, encoding="utf-8")
            self.assertFalse((croot / v7_case["missing_manifest_filename"]).exists())
            audit_pre = deploy.audit_upgrade(
                REPO_ROOT,
                targets,
                clients=["codex"],
                no_zotero=True,
                historical_ledger=v7_case["mock_v7_historical_ledger"],
            )
            self.assertIn(str(p_unmod), audit_pre["codex"]["planned_deletions"])
            self.assertNotIn(str(p_note), audit_pre["codex"]["planned_deletions"])
            self.assertNotIn(str(p_mod), audit_pre["codex"]["planned_deletions"])
            self.assertIn(str(p_note), audit_pre["codex"]["preserved_user_files"])
            self.assertIn(str(p_mod), audit_pre["codex"]["preserved_user_files"])
            plan = deploy.build_install_plan(
                REPO_ROOT,
                targets,
                clients=["codex"],
                no_zotero=True,
                historical_ledger=v7_case["mock_v7_historical_ledger"],
            )
            with contextlib.redirect_stdout(io.StringIO()):
                dry_res = deploy.apply_plan(plan, dry_run=True, sandbox=True)
            self.assertEqual(dry_res["planned_deletions"], [str(p_unmod)])
            self.assertIn(str(p_note), dry_res["preserved_user_files"])
            self.assertIn(str(p_mod), dry_res["preserved_user_files"])
            self.assertTrue(p_unmod.is_file())
            live_res = deploy.apply_plan(plan, dry_run=False, sandbox=True)
            self.assertTrue(live_res["ok"])
            self.assertFalse(p_unmod.exists())
            self.assertFalse(p_unmod.parent.exists(), "腾出的空旧技能目录须自动安全清理")
            self.assertTrue(p_note.is_file())
            self.assertEqual(p_note.read_text(encoding="utf-8"), f_note["content"])
            self.assertTrue(p_mod.is_file())
            self.assertEqual(p_mod.read_text(encoding="utf-8"), f_mod["content"])
            self.assertTrue((croot / render.USER_GUARD_MANIFEST_FILE).is_file())
            audit_post = deploy.audit_upgrade(REPO_ROOT, targets, clients=["codex"], no_zotero=True)
            self.assertTrue(audit_post["summary"]["all_aligned"], audit_post)
            self.assertEqual(audit_post["codex"]["planned_deletions"], [])
            self.assertIn(str(p_note), audit_post["codex"]["preserved_user_files"])
            self.assertIn(str(p_mod), audit_post["codex"]["preserved_user_files"])
        # B. 绑定内置真实 runtime/l3_meta/legacy_v7_hashes.json（零 mock）从无 manifest 的 V7 目录升级至 V8
        real_v7_ledger = deploy.load_legacy_v7_ledger(REPO_ROOT)
        lic_bytes = (REPO_ROOT / "LICENSE").read_bytes()
        lic_sha = hashlib.sha256(lic_bytes).hexdigest()
        self.assertIn(lic_sha, real_v7_ledger["codex"]["skills/cae-axioms/LICENSE"])
        self.assertIn(lic_sha, real_v7_ledger["codex"]["skills/cae-writing/LICENSE"])
        with tempfile.TemporaryDirectory(prefix="t-l3-v7-real-ledger-") as tmp:
            base = Path(tmp).resolve()
            targets = deploy.ClientTargets(*(base / c for c in deploy.ALL_CLIENTS))
            croot = targets.codex
            # 在无 .user-guard-manifest.json 的目录放置真实 V7 哈希匹配的退役路径文件、手改过的旧文件及用户自建笔记
            real_retired_v7 = croot / "skills/cae-axioms/LICENSE"
            real_modified_v7 = croot / "skills/cae-writing/LICENSE"
            real_user_note = croot / f_note["relpath"]
            real_retired_v7.parent.mkdir(parents=True, exist_ok=True)
            real_retired_v7.write_bytes(lic_bytes)
            modified_bytes = lic_bytes + f_mod["user_modification_suffix"].encode("utf-8")
            real_modified_v7.parent.mkdir(parents=True, exist_ok=True)
            real_modified_v7.write_bytes(modified_bytes)
            real_user_note.parent.mkdir(parents=True, exist_ok=True)
            real_user_note.write_text(f_note["content"], encoding="utf-8")
            # 执行 --runtime-only 升级（cae-axioms 与 cae-writing 均退出写入集，完全走内置 legacy_v7_hashes.json 比对）
            rt_plan = deploy.build_install_plan(REPO_ROOT, targets, clients=["codex"], runtime_only=True, no_zotero=True)
            self.assertIn(real_retired_v7, rt_plan.planned_deletions)
            self.assertIn(real_modified_v7, rt_plan.preserved_user_files)
            self.assertIn(real_user_note, rt_plan.preserved_user_files)
            deploy.apply_plan(rt_plan, dry_run=False, sandbox=True)
            self.assertFalse(real_retired_v7.exists())
            self.assertFalse(real_retired_v7.parent.exists())
            self.assertEqual(real_modified_v7.read_bytes(), modified_bytes)
            self.assertEqual(real_user_note.read_text(encoding="utf-8"), f_note["content"])
            rt_audit = deploy.audit_upgrade(REPO_ROOT, targets, clients=["codex"], runtime_only=True, no_zotero=True)
            self.assertEqual(rt_audit["summary"]["all_aligned"], True, rt_audit)
        # B2. 异源 Antigravity 插件目录归属保护与无清单环境新路径同名冲突拒绝及安全卸载保留
        with tempfile.TemporaryDirectory(prefix="t-l3-foreign-and-collision-") as tmp:
            base = Path(tmp).resolve()
            foreign_agy = base / "foreign_plugin"
            foreign_agy.mkdir(parents=True)
            foreign_pj_bytes = b'{"name": "other-plugin", "version": "1.0.0"}\n'
            (foreign_agy / "plugin.json").write_bytes(foreign_pj_bytes)
            t_foreign = deploy.ClientTargets(
                antigravity=foreign_agy,
                codex=base / "codex",
                claude=base / "claude",
                dsh=base / "dsh",
                opencode=base / "opencode",
            )
            with self.assertRaises(ValueError):
                deploy.build_install_plan(REPO_ROOT, t_foreign, clients=["antigravity"], no_zotero=True)
            with self.assertRaises(ValueError):
                deploy.uninstall_clients(REPO_ROOT, t_foreign, clients=["antigravity"])
            self.assertEqual((foreign_agy / "plugin.json").read_bytes(), foreign_pj_bytes)

            # 无 .user-guard-manifest.json 时，若用户预先自建了 V7 历史账本未登记的同名文件 verification-baseline.md，升级拒绝覆盖且卸载原样保留
            user_vb = t_foreign.codex / "skills/cae-numerical/references/verification-baseline.md"
            user_vb_bytes = b"# User Preexisting Custom Verification Notes\n"
            user_vb.parent.mkdir(parents=True, exist_ok=True)
            user_vb.write_bytes(user_vb_bytes)
            with self.assertRaises(ValueError):
                deploy.build_install_plan(REPO_ROOT, t_foreign, clients=["codex"], no_zotero=True)
            self.assertEqual(user_vb.read_bytes(), user_vb_bytes)
            un_res = deploy.uninstall_clients(REPO_ROOT, t_foreign, clients=["codex"])
            self.assertTrue(un_res["ok"])
            self.assertTrue(user_vb.is_file())
            self.assertEqual(user_vb.read_bytes(), user_vb_bytes)
            self.assertIn(str(user_vb), un_res["preserved_user_files"])

            # 已安装 --runtime-only（含 .user-guard-manifest.json）后，若用户自建了未受管的 verification-baseline.md，升级完整模式同样拒绝覆盖；生成计划后新建同名文件亦触发 TOCTOU 保护
            deploy.apply_plan(deploy.build_install_plan(REPO_ROOT, t_foreign, clients=["dsh"], runtime_only=True, no_zotero=True), sandbox=True)
            dsh_vb = t_foreign.dsh / "skills/cae-numerical/references/verification-baseline.md"
            dsh_vb.parent.mkdir(parents=True, exist_ok=True)
            dsh_vb.write_bytes(user_vb_bytes)
            with self.assertRaises(ValueError):
                deploy.build_install_plan(REPO_ROOT, t_foreign, clients=["dsh"], runtime_only=False, no_zotero=True)
            self.assertEqual(dsh_vb.read_bytes(), user_vb_bytes)
            cl_plan = deploy.build_install_plan(REPO_ROOT, t_foreign, clients=["claude"], runtime_only=False, no_zotero=True)
            cl_vb = t_foreign.claude / "skills/cae-numerical/references/verification-baseline.md"
            cl_vb.parent.mkdir(parents=True, exist_ok=True)
            cl_vb.write_bytes(user_vb_bytes)
            with self.assertRaises(ValueError):
                deploy.apply_plan(cl_plan, sandbox=True)
            self.assertEqual(cl_vb.read_bytes(), user_vb_bytes)
        # C. Antigravity 官方默认启用边界（H10）：安装与升级零读写宿主 config.json / mcp_config.json
        h10_case = scenarios["agy_official_default_enabled_no_host_config_mutation"]
        with tempfile.TemporaryDirectory(prefix="t-l3-agy-h10-") as tmp:
            base = Path(tmp).resolve()
            gemini_cfg = base / ".gemini" / "config"
            targets = deploy.ClientTargets(
                antigravity=gemini_cfg / "plugins" / "user-guard",
                codex=base / "codex",
                claude=base / "claude",
                dsh=base / "dsh",
                opencode=base / "opencode",
            )
            host_cfg = gemini_cfg / "config.json"
            host_mcp = gemini_cfg / "mcp_config.json"
            # 1) 宿主配置文件不存在时：安装与升级均绝不创建
            with mock.patch.object(deploy.probe, "detect_zotero_mcp", return_value="demo-zotero"):
                p1 = deploy.build_install_plan(REPO_ROOT, targets, clients=["antigravity"], no_zotero=False)
                deploy.apply_plan(p1, sandbox=True)
            self.assertFalse(host_cfg.exists())
            self.assertFalse(host_mcp.exists())
            # 2) 宿主配置文件已存在时：安装与升级绝不改动字节或 mtime
            pre_fixtures = h10_case["preexisting_host_config_fixtures"]
            raw_cfg_fixture = pre_fixtures["~/.gemini/config/config.json"].encode("utf-8")
            raw_mcp_fixture = pre_fixtures["~/.gemini/config/mcp_config.json"].encode("utf-8")
            host_cfg.write_bytes(raw_cfg_fixture)
            host_mcp.write_bytes(raw_mcp_fixture)
            old_ts = 1_700_000_000
            os.utime(host_cfg, (old_ts, old_ts))
            os.utime(host_mcp, (old_ts, old_ts))
            cfg_mtime_before = host_cfg.stat().st_mtime_ns
            mcp_mtime_before = host_mcp.stat().st_mtime_ns
            with mock.patch.object(deploy.probe, "detect_zotero_mcp", return_value="demo-zotero"):
                p2 = deploy.build_install_plan(REPO_ROOT, targets, clients=["antigravity"], runtime_only=True, no_zotero=False)
                self.assertNotIn(host_cfg, p2.writes)
                self.assertNotIn(host_mcp, p2.writes)
                deploy.apply_plan(p2, sandbox=True)
                audit_h10 = deploy.audit_upgrade(REPO_ROOT, targets, clients=["antigravity"], runtime_only=True)
            self.assertEqual(host_cfg.read_bytes(), raw_cfg_fixture)
            self.assertEqual(host_mcp.read_bytes(), raw_mcp_fixture)
            self.assertEqual(host_cfg.stat().st_mtime_ns, cfg_mtime_before)
            self.assertEqual(host_mcp.stat().st_mtime_ns, mcp_mtime_before)
            self.assertEqual(audit_h10["antigravity"]["legacy_host_config_keys"], [])
            # 3) 存在旧版残留 user-guard 键时：--audit-upgrade 只读报告，仅显式 --uninstall 时精准清理
            host_cfg.write_text(
                json.dumps({"customUserFlag": True, "plugins": {"user-guard": {"enabled": True}, "other": {"enabled": True}}}),
                encoding="utf-8",
            )
            host_mcp.write_text(
                json.dumps({"mcpServers": {"user-local-mcp": {"command": "node"}, "user-guard": {"command": "old"}}}),
                encoding="utf-8",
            )
            audit_legacy = deploy.audit_upgrade(REPO_ROOT, targets, clients=["antigravity"], runtime_only=True)
            self.assertEqual(len(audit_legacy["antigravity"]["legacy_host_config_keys"]), 2)
            self.assertIn("user-guard", json.loads(host_cfg.read_text(encoding="utf-8"))["plugins"])
            deploy.uninstall_clients(REPO_ROOT, targets, clients=["antigravity"])
            self.assertFalse(targets.antigravity.exists())
            cleaned_cfg = json.loads(host_cfg.read_text(encoding="utf-8"))
            cleaned_mcp = json.loads(host_mcp.read_text(encoding="utf-8"))
            self.assertEqual(cleaned_cfg, {"customUserFlag": True, "plugins": {"other": {"enabled": True}}})
            self.assertEqual(cleaned_mcp, {"mcpServers": {"user-local-mcp": {"command": "node"}}})

    def test_fixture_group3_4_5_rules_cards_selfcheck_and_plugin_manifest(self) -> None:
        # 1. 第 3 组：20 组合全局规则字节上限 <= 2160 B（严守总纲 <= 2560 B）、主会话职责边界、零工具串味、零宿主路径与零死链
        hyg = self.attacks["global_rules_20_combo_hygiene"]
        combo_count = 0
        for ro in (False, True):
            for plat in ("windows", "posix"):
                py_sim = ("C:/Users/demo user/Python 3.14/python.exe" if plat == "windows" else "/home/demo user/.local/bin/python3.14")
                base = Path("C:/Users/demo user/sim_root") if plat == "windows" else Path("/home/demo user/sim_root")
                sim_t = deploy.ClientTargets(base / "agy/plugins/user-guard", base / "codex", base / "claude", base / "dsh", base / "opencode")
                plan = deploy.build_install_plan(
                    REPO_ROOT,
                    sim_t,
                    clients=list(hyg["clients"]),
                    python_exe=py_sim,
                    runtime_only=ro,
                    no_zotero=True,
                    target_platform=plat,
                )
                if plat == "windows":
                    ext_plan = deploy.DeployPlan(writes={Path(r"\\?\C:\Users\demo\codex\AGENTS.md"): b"# test\n"})
                    if os.name != "nt":
                        with self.assertRaises(ValueError):
                            deploy.apply_plan(plan, dry_run=False, sandbox=True)
                        with self.assertRaises(ValueError):
                            deploy.apply_plan(ext_plan, dry_run=False, sandbox=True)
                        self.assertFalse((Path.cwd() / "C:").exists())
                    else:
                        with mock.patch.object(deploy.os, "name", "posix"):
                            with self.assertRaises(ValueError):
                                deploy.apply_plan(plan, dry_run=False, sandbox=True)
                            with self.assertRaises(ValueError):
                                deploy.apply_plan(ext_plan, dry_run=False, sandbox=True)
                for cli in hyg["clients"]:
                    combo_count += 1
                    croot = getattr(sim_t, cli)
                    rrel = {"antigravity": "rules/AGENTS.md", "claude": "CLAUDE.md"}.get(cli, "AGENTS.md")
                    rbytes = plan.writes[croot / rrel]
                    rtxt = rbytes.decode("utf-8")
                    self.assertLessEqual(
                        len(rbytes),
                        hyg["max_utf8_bytes"],
                        f"{cli}/{plat}/ro={ro}: {len(rbytes)} B > {hyg['max_utf8_bytes']} B",
                    )
                    self.assertLessEqual(
                        len(rbytes),
                        hyg["target_refined_utf8_bytes"],
                        f"{cli}/{plat}/ro={ro}: {len(rbytes)} B > {hyg['target_refined_utf8_bytes']} B",
                    )
                    self.assertNotIn("edit_file", rtxt, f"{cli}/{plat}/ro={ro} 混入单端编辑工具名 edit_file")
                    for bleed_tok in hyg["client_exclusive_tool_bleed_rules"][cli]:
                        self.assertNotIn(bleed_tok, rtxt, f"{cli}/{plat}/ro={ro} 串入禁用词 {bleed_tok}")
                    for host_pat in hyg["forbidden_host_path_patterns"]:
                        self.assertNotIn(host_pat, rtxt, f"{cli}/{plat}/ro={ro} 泄漏宿主路径 {host_pat}")
                    if ro:
                        for sk_ref in hyg["runtime_only_forbidden_skill_refs"]:
                            self.assertNotIn(sk_ref, rtxt, f"{cli}/{plat} runtime_only 残留 {sk_ref}")
                    else:
                        self.assertIn("不得诉诸文献共识", rtxt)
                        self.assertIn("展开至底层数学定义并核查未验证前提", rtxt)
                    self.assertIn("主会话专注现场核查、方案统筹、分片调度与原文件行号及退出码复核", rtxt)
                    self.assertIn("超 2 轮未收敛的调试循环", rtxt)
                    self.assertIn("严禁主会话亲自反复试改代码或直读长日志挤占主窗口", rtxt)
                    self.assertIn("<= 40%", rtxt)
                    self.assertIn("<= 240 KiB", rtxt)
                    self.assertIn("<= 120 KiB", rtxt)
                    self.assertIn("<= 4,096 B", rtxt)
                    # 验证五端 20 组合新装零输出已退役命令、self-check 技能与跨目录自检清单，且全部 Markdown 零死链
                    cfiles = {p.relative_to(croot).as_posix(): raw for p, raw in plan.writes.items() if p.is_relative_to(croot)}
                    self.assertFalse(any(rel.startswith("commands/") for rel in cfiles), f"{cli}/{plat}/ro={ro} 不应生成 commands/")
                    self.assertFalse(any(rel.startswith("skills/self-check/") for rel in cfiles), f"{cli}/{plat}/ro={ro} 不应生成 skills/self-check/")
                    self.assertNotIn("skills/cae-interop/references/author-inquiry-checklist.md", cfiles)
                    for rel_md, raw_md in cfiles.items():
                        if not rel_md.endswith(".md"):
                            continue
                        md_txt = raw_md.decode("utf-8")
                        self.assertNotIn("disable-model-invocation", md_txt, f"{cli}/{rel_md}")
                        in_fence = False
                        parent_parts = list(Path(rel_md).parent.parts)
                        for ln in md_txt.splitlines():
                            if ln.strip().startswith(("```", "~~~")):
                                in_fence = not in_fence
                                continue
                            if in_fence:
                                continue
                            for m in charter_check._MD_INLINE_OR_CODE_RE.finditer(ln):
                                tgt = m.group(1) or m.group(2)
                                if not tgt or tgt.startswith(("http://", "https://", "mailto:", "file://", "conversation://", "#")):
                                    continue
                                path_part = tgt.split("#", 1)[0]
                                if not path_part:
                                    continue
                                norm_parts = list(parent_parts)
                                for seg in path_part.split("/"):
                                    if not seg or seg == ".":
                                        continue
                                    if seg == "..":
                                        self.assertTrue(norm_parts, f"越界链接: {cli}/{rel_md} -> {tgt}")
                                        norm_parts.pop()
                                    else:
                                        norm_parts.append(seg)
                                self.assertIn("/".join(norm_parts), cfiles, f"断链: {cli}/{rel_md} -> {tgt}")
        self.assertEqual(combo_count, hyg["total_combinations"])
        # 验证仓库态已裁撤 template/commands/，仓内保留 docs/author-inquiry-checklist.md
        self.assertFalse((REPO_ROOT / "template" / "commands").exists())
        self.assertTrue((REPO_ROOT / "docs" / "author-inquiry-checklist.md").is_file())
        # 2. 第 4 组：四端 4 张只读与净室代理卡片安全边界
        cards_fx = self.attacks["readonly_agent_cards_security"]
        spec_path = REPO_ROOT / "template" / "_shared" / "agents_spec.json"
        spec_obj = json.loads(spec_path.read_text(encoding="utf-8"))
        self.assertEqual(set(spec_obj["agents"].keys()), set(cards_fx["card_names"]))
        agy_fx = cards_fx["antigravity_all_4_cards"]
        agy_cards = render.render_agent_cards(spec_path, "antigravity")
        for stem in agy_fx["cards"]:
            txt = agy_cards[f"{stem}.md"]
            self.assertIn("\ninheritMcp: false\n", txt, stem)
            for fb_tool in agy_fx["forbidden_tools"]:
                self.assertNotIn(fb_tool, txt, stem)
        codex_fx = cards_fx["codex_all_4_cards"]
        codex_cards = render.render_agent_cards(spec_path, "codex")
        for stem in codex_fx["cards"]:
            txt = codex_cards[f"{stem}.toml"]
            parsed = tomllib.loads(txt)
            self.assertEqual(parsed["sandbox_mode"], codex_fx["expected_sandbox_mode"])
            self.assertNotIn("model", parsed, stem)
            for fb_m in codex_fx["forbidden_hardcoded_models"]:
                self.assertNotIn(fb_m, txt, stem)
        claude_fx = cards_fx["claude_all_4_cards"]
        claude_cards = render.render_agent_cards(spec_path, "claude")
        for stem in claude_fx["cards"]:
            txt = claude_cards[f"{stem}.md"]
            self.assertIn(f"\nmaxTurns: {claude_fx['expected_max_turns']}\n", txt, stem)
            m_dis = re.search(r"(?m)^disallowedTools:\s*(.+)$", txt)
            self.assertIsNotNone(m_dis, stem)
            assert m_dis is not None
            dis_items = {x.strip() for x in m_dis.group(1).split(",") if x.strip()}
            self.assertTrue(set(claude_fx["required_disallowed_tools"]).issubset(dis_items), stem)
        oc_fx = cards_fx["opencode_all_4_cards"]
        oc_cards = render.render_agent_cards(spec_path, "opencode")
        for stem in oc_fx["cards"]:
            oc_spec = spec_obj["agents"][stem]["opencode"]
            self.assertIn(oc_fx["required_permission_key"], oc_spec)
            self.assertIsInstance(oc_spec[oc_fx["required_permission_key"]], dict)
            for dep_k in oc_fx["forbidden_deprecated_keys"]:
                self.assertNotIn(dep_k, oc_spec)
            txt = oc_cards[f"{stem}.md"]
            self.assertIn("\npermission:\n", txt)
            self.assertNotIn("\npermissions:", txt)
            self.assertNotIn("- action:", txt)
            for sec_pat in oc_fx["required_blocked_secret_patterns"]:
                self.assertIn(sec_pat, txt, f"{stem}: missing {sec_pat}")
        self.assertIn("  skill: deny\n", oc_cards["readonly-clean.md"])
        mesh_fx = cards_fx["all_cards_massive_mesh_gate"]
        clean_gate = mesh_fx["readonly_clean_domain_agnostic_gate"]
        rendered_by_client = {"antigravity": agy_cards, "codex": codex_cards, "claude": claude_cards, "opencode": oc_cards}
        for cli in mesh_fx["clients"]:
            ext = ".toml" if cli == "codex" else ".md"
            for stem in mesh_fx["cards"]:
                card_txt = rendered_by_client[cli][f"{stem}{ext}"]
                for mesh_ext in mesh_fx["required_massive_mesh_extensions_guard"]:
                    self.assertIn(mesh_ext, card_txt, f"{cli}/{stem} missing {mesh_ext}")
                if stem == clean_gate["card"]:
                    for cfd_term in clean_gate["forbidden_cfd_pde_discrete_operator_terms"]:
                        self.assertIsNone(
                            re.search(rf"(?<![A-Za-z]){re.escape(cfd_term)}(?![A-Za-z])", card_txt),
                            f"{cli}/{stem} leaked {cfd_term}",
                        )
        # 3. 第 5 组 plugin_json_allowed_keys_only 与 VERSION 单源对齐
        pj_fx = self.attacks["evolve_wsl_and_plugin_manifest_checks"]["plugin_json_allowed_keys_only"]
        pj_obj = json.loads((REPO_ROOT / pj_fx["target_path"]).read_text(encoding="utf-8"))
        repo_ver = (REPO_ROOT / "VERSION").read_text(encoding="utf-8").strip()
        self.assertEqual(repo_ver, "8.0.1")
        self.assertEqual(pj_obj["version"], repo_ver)
        self.assertTrue(set(pj_obj.keys()).issubset(set(pj_fx["allowed_official_top_level_keys"])))
        for bad_k in (*pj_fx["forbidden_unofficial_keys"], *pj_fx["additional_forbidden_leak_keys"]):
            self.assertNotIn(bad_k, pj_obj)

    def test_sandbox_detached_5skills_execution_uninstall_codex_opencode_and_rollback(self) -> None:
        # 确认 uninstall_clients 已移除 runtime_only 死参
        uninst_params = inspect.signature(deploy.uninstall_clients).parameters
        self.assertNotIn("runtime_only", uninst_params)
        with tempfile.TemporaryDirectory(prefix="t-l3-full-sandbox-") as tmp:
            base = Path(tmp).resolve()
            isolated_cwd = base / "detached_cwd"
            isolated_cwd.mkdir()
            targets = deploy.ClientTargets(
                antigravity=base / "agy_cfg/plugins/user-guard",
                codex=base / "codex",
                claude=base / "claude",
                dsh=base / "dsh",
                opencode=base / "opencode",
            )
            # 预置用户自定义规则、旧版 cae-harness/fleet_profile.local.json、Codex 注释与 BOM、Claude 自定义钩子、OpenCode 原有配置
            targets.codex.mkdir(parents=True)
            codex_rules_before = b"\xef\xbb\xbf# Personal Codex Rule\r\nKeep.\r\n"
            (targets.codex / "AGENTS.md").write_bytes(codex_rules_before)
            codex_cfg_before = b"\xef\xbb\xbf[features] # keep comment\r\nother = true\r\n"
            (targets.codex / "config.toml").write_bytes(codex_cfg_before)
            old_local = targets.codex / "skills/cae-harness/fleet_profile.local.json"
            old_local.parent.mkdir(parents=True)
            old_local.write_text('{"runtime_tunables":{"machine_tag":"lab-box"}}\n', encoding="utf-8")
            targets.claude.mkdir(parents=True)
            custom_hook = {"type": "command", "command": "echo custom-claude-hook"}
            (targets.claude / "settings.json").write_text(
                json.dumps({
                    "env": {"ANTHROPIC_MODEL": "claude-sonnet-4-6"},
                    "hooks": {
                        "PostCompact": [{"hooks": [{"type": "command", "command": "python hooks/uguard_hook.py"}]}],
                        "Notification": [{"hooks": [custom_hook]}],
                    },
                }),
                encoding="utf-8",
            )
            pre_oc = {
                "share": "disabled",
                "experimental": {"subagent_depth": 1},
                "plugins": ["-opencode.provider.openai-context-caps", "user-oc-plugin"],
                "mcp": {"local_srv": {"type": "local"}},
            }
            targets.opencode.mkdir(parents=True)
            (targets.opencode / "opencode.json").write_text(json.dumps(pre_oc, indent=2) + "\n", encoding="utf-8")
            custom_cmd = targets.opencode / "commands/review.md"
            custom_cmd.parent.mkdir(parents=True)
            custom_cmd.write_text("# User Custom Review\n", encoding="utf-8")
            with mock.patch.object(deploy.probe, "detect_zotero_mcp", return_value="demo-zotero"):
                plan = deploy.build_install_plan(REPO_ROOT, targets, clients=list(deploy.ALL_CLIENTS), no_zotero=False)
                res = deploy.apply_plan(plan, sandbox=True)
            self.assertTrue(res["ok"])
            self.assertEqual(res["migrated"], 1)
            self.assertTrue((targets.codex / "skills/cae-interop/fleet_profile.local.json").is_file())
            self.assertFalse((targets.codex / "hooks/_lib/handoff.py").exists())
            self.assertNotIn("PostCompact", json.loads((targets.claude / "settings.json").read_text(encoding="utf-8"))["hooks"])
            # 剥离仓库 PYTHONPATH 在隔离临时目录直接运行全部已部署技能脚本与钩子脚本
            clean_env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME")}
            clean_env["PYTHONDONTWRITEBYTECODE"] = "1"
            clean_env["PYTHONNOUSERSITE"] = "1"
            deployed_skills = targets.codex / "skills"
            self.assertTrue((deployed_skills / "cae-writing/SKILL.md").is_file())
            self.assertTrue((deployed_skills / "cae-numerical/references/verification-baseline.md").is_file())
            self.assertFalse((deployed_skills / "cae-numerical/scripts").exists())
            l2_fx_src = REPO_ROOT / "tests/fixtures/l2/stream_and_r6_attacks.json"
            l2_fx_dst = deployed_skills / "tests/fixtures/l2/stream_and_r6_attacks.json"
            l2_fx_dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(l2_fx_src, l2_fx_dst)
            cli_runs: tuple[tuple[Path, list[str], str], ...] = (
                (deployed_skills / "cae-interop/scripts/peer_agent.py", ["--help"], ""),
                (deployed_skills / "cae-interop/scripts/slice_budget.py", ["--self-test"], ""),
                (deployed_skills / "cae-interop/scripts/r6_verify.py", ["--self-test"], ""),
                (deployed_skills / "cae-history/scripts/cae_history.py", ["--help"], ""),
                (deployed_skills / "cae-axioms/scripts/cae_axioms.py", ["--help"], ""),
                (targets.codex / "hooks/uguard_hook.py", ["--client", "codex", "--event", "SessionStart"], "{}"),
            )
            for script_path, sargs, stdin_text in cli_runs:
                self.assertTrue(script_path.is_file(), f"缺少已部署脚本: {script_path}")
                proc = subprocess.run(
                    [sys.executable, "-I", "-B", "-X", "utf8", str(script_path), *sargs],
                    cwd=isolated_cwd,
                    env=clean_env,
                    input=stdin_text,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    timeout=30,
                    check=False,
                )
                self.assertEqual(proc.returncode, 0, f"{script_path.name} failed: {proc.stdout}\n{proc.stderr}")
            shutil.rmtree(deployed_skills / "tests")
            self.assertEqual(list(targets.codex.rglob("__pycache__")), [])
            # 一致性核对与幂等重装
            with mock.patch.object(deploy.probe, "detect_zotero_mcp", return_value="demo-zotero"):
                audit = deploy.audit_upgrade(REPO_ROOT, targets, clients=list(deploy.ALL_CLIENTS), no_zotero=False)
                self.assertTrue(audit["summary"]["all_aligned"], audit)
                repeat = deploy.apply_plan(
                    deploy.build_install_plan(REPO_ROOT, targets, clients=list(deploy.ALL_CLIENTS), no_zotero=False),
                    sandbox=True,
                )
            self.assertEqual(repeat["written"], 0)
            # 精确卸载：验证 Codex config.toml 受管区段（hooks 与 mcp_servers.zotero）精确剥离且保留原有注释/BOM/CRLF，OpenCode 保留同值用户配置
            deploy.uninstall_clients(REPO_ROOT, targets, clients=list(deploy.ALL_CLIENTS))
            self.assertFalse(targets.antigravity.exists())
            self.assertEqual((targets.codex / "AGENTS.md").read_bytes(), codex_rules_before)
            self.assertEqual((targets.codex / "config.toml").read_bytes(), codex_cfg_before)
            self.assertEqual(json.loads((targets.opencode / "opencode.json").read_text(encoding="utf-8")), pre_oc)
            self.assertEqual(custom_cmd.read_text(encoding="utf-8"), "# User Custom Review\n")
            self.assertFalse((targets.opencode / "commands/grill-me.md").exists())
            # 全新空目录安装 Codex 后再卸载：由安装器新建的 config.toml 剥离后为空时整文件清理，目录不留残余
            fresh_t = deploy.ClientTargets(*(base / f"fresh_{c}" for c in deploy.ALL_CLIENTS))
            deploy.apply_plan(deploy.build_install_plan(REPO_ROOT, fresh_t, clients=["codex"], runtime_only=True, no_zotero=True), sandbox=True)
            self.assertTrue((fresh_t.codex / "config.toml").is_file())
            deploy.uninstall_clients(REPO_ROOT, fresh_t, clients=["codex"])
            self.assertFalse((fresh_t.codex / "config.toml").exists())
            self.assertFalse(fresh_t.codex.exists())
            # 并发 TOCTOU 篡改保护与中途写入失败原子回滚
            race_t = deploy.ClientTargets(*(base / f"race_{c}" for c in deploy.ALL_CLIENTS))
            race_plan = deploy.build_install_plan(REPO_ROOT, race_t, clients=["opencode"], runtime_only=True, no_zotero=True)
            race_cfg = race_t.opencode / "opencode.json"
            race_cfg.parent.mkdir(parents=True, exist_ok=True)
            race_cfg.write_text('{"share":"manual"}\n', encoding="utf-8")
            with self.assertRaises(ValueError):
                deploy.apply_plan(race_plan, sandbox=True)
            self.assertEqual(race_cfg.read_text(encoding="utf-8"), '{"share":"manual"}\n')
            existing_f = base / "rollback_existing.txt"
            existing_f.write_bytes(b"original-bytes")
            new_f = base / "rollback_sub/new.txt"
            fail_f = base / "rollback_fail.txt"
            rb_plan = deploy.DeployPlan(writes={existing_f: b"mutated", new_f: b"created", fail_f: b"boom"})
            orig_write = deploy.core.atomic_write_bytes
            def _fail_on_third(path: Path, data: bytes, **kw: object) -> None:
                if path == fail_f:
                    raise OSError("simulated disk write failure")
                orig_write(path, data, **kw)  # type: ignore[arg-type]
            with mock.patch.object(deploy.core, "atomic_write_bytes", side_effect=_fail_on_third):
                with self.assertRaises(OSError):
                    deploy.apply_plan(rb_plan, sandbox=True)
            self.assertEqual(existing_f.read_bytes(), b"original-bytes")
            self.assertFalse(new_f.parent.exists())
            # CC Switch 只读归属判定与 install.py WSL 错误令牌脱敏
            cc_db = base / "cc-switch.db"
            with closing(sqlite3.connect(cc_db)) as conn:
                conn.execute("CREATE TABLE mcp_servers (id TEXT PRIMARY KEY, name TEXT, server_config TEXT)")
                conn.execute("INSERT INTO mcp_servers VALUES ('lit', 'Zotero', '{\"command\":\"zotero-mcp\"}')")
                conn.commit()
            db_mtime = cc_db.stat().st_mtime_ns
            self.assertTrue(probe.ccswitch_owns_zotero_mcp(cc_db))
            self.assertFalse(probe.ccswitch_owns_zotero_mcp(cc_db, max_bytes=16))
            self.assertEqual(cc_db.stat().st_mtime_ns, db_mtime)
            tok_sk = "sk-proj-" + ("A" * 28)
            fake_proc = subprocess.CompletedProcess(["wsl"], 1, stdout="", stderr=f"failed with {tok_sk}")
            with (
                mock.patch.object(install_mod.probe, "safe_which", return_value=r"C:\Windows\System32\wsl.exe"),
                mock.patch.object(install_mod.subprocess, "run", return_value=fake_proc),
            ):
                casc = install_mod._run_wsl_cascade(["--audit-upgrade", "--local-only"])
            self.assertFalse(casc["ok"])
            self.assertNotIn(tok_sk, casc["error"])
            self.assertIn("<REDACTED>", casc["error"])

    def test_retired_commands_recovery_and_opencode_provider_strip_atomicity(self) -> None:
        pc_body = "请直接执行以下只读命令生成本机跨客户端离线 HTML 选型卡：\n\n```{{SHELL}}\n{{PEER_CMD}} --card\n```\n\n执行要求：\n1. 仅向用户原样返回该命令输出的本地离线 HTML `file:///` 链接与单行就绪摘要（标准输出严格低于 200 字节），严禁将模型目录或账号列表展开写入对话上下文。\n2. 待用户在浏览器选型卡中点选目标客户端、模型、推理挡位与预设并粘贴短指令后，结合附加任务说明 `$ARGUMENTS`（若未指定具体参数，则结合当前会话待办任务）先以 `--dry-run` 预演参数，再按确认范围执行跨端调用。\n"
        sc_body = "请在不修改任何代码与文档文件的只读前提下，针对目标任务 `$ARGUMENTS`（若未指定参数，则针对当前工作区待规划或待验收的变更）逐项执行维护者元思维自检：\n\n1. **大逻辑单向性与防堆叠瘦身**：核查模块职责是否维持严格单向无环依赖；先行只读读取[维护者元思维自检清单]({{CHK_LINK}})（本机已分发路径 `{{SKILLS_DIR}}/cae-interop/references/author-inquiry-checklist.md`）以及课题内 `.cae/project_anchors.md`（若存在）并逐条对照。评估新增功能是否引入重复抽象层或可同步精简的旧分支，防止功能堆叠。\n2. **原生能力匹配与边界保护**：核查配置、权限、上下文窗口及跨模块接口是否充分利用当前环境原生机制，升级、回退与异常路径是否保护用户既有数据与显式前提，严禁静默降级。\n3. **公理与数学物理严格性（涉及形式化核验、算法推导或数值计算时）**：排查是否存在结论前置写入假设、未消费中间前提、跨结构无共享项并置或单点退化模型见证；严格区分纯数学定理与可选建模假设，区分真值误差、可测离散残差与可识别偏差窗口。\n4. **单源表述与实证分层**：检查同一机制是否仅在基准位置详述一次（R0）、术语与书面语是否准确平实（R1、R2），并明确列出遗漏的决策盲点、推荐方案及区分“源码静态核对、离线单测、实机或算例实测”的验证清单。\n"
        mk = render.MANAGED_COMMAND_MARKER
        oc_pc = ('---\ndescription: "生成低于 200 字节标准输出的本机离线跨客户端模型选型卡链接"\nagent: build\nsubagent: false\n---\n' + pc_body + f"\n{mk}\n").replace("{{SHELL}}", "sh").replace("{{PEER_CMD}}", "'/opt/o'\\''brien/python3.14' -B -X utf8 '/opt/o'\\''brien/oc/skills/cae-interop/scripts/peer_agent.py'")
        cl_pc = ('---\ndescription: "生成低于 200 字节标准输出的本机离线跨客户端模型选型卡链接"\n---\n' + pc_body + f"\n{mk}\n").replace("{{SHELL}}", "powershell").replace("{{PEER_CMD}}", '& "D:/demo user/py/python.exe" -B -X utf8 "D:/demo user/claude/skills/cae-interop/scripts/peer_agent.py"')
        oc_sc = ('---\ndescription: "按维护者元思维自检清单审视当前需求、架构瘦身、公理严格性与验证边界，完成确认前不修改文件"\nagent: plan\nsubagent: false\n---\n' + sc_body.replace("{{CHK_LINK}}", "../skills/cae-interop/references/author-inquiry-checklist.md") + f"\n{mk}\n").replace("{{SKILLS_DIR}}", "/opt/o'brien/oc/skills")
        agy_sc = ('---\nname: self-check\ndescription: "按维护者元思维自检清单审视当前需求、架构瘦身、公理严格性与验证边界，完成确认前不修改文件。仅在用户显式点名自检时手动触发；常规自动推理回合勿加载。"\n---\n# 维护者元思维自检技能\n\n' + sc_body.replace("{{CHK_LINK}}", "../cae-interop/references/author-inquiry-checklist.md")).replace("{{SKILLS_DIR}}", "D:/demo user/agy/skills")
        real_ledger = deploy.load_legacy_v7_ledger(REPO_ROOT)
        for cli in deploy.ALL_CLIENTS:
            self.assertGreaterEqual(len(real_ledger[cli].get("skills/cae-interop/references/author-inquiry-checklist.md", set())), 6)
        chk_bytes = b"# Legacy Retired Checklist\n"
        chk_sha = hashlib.sha256(chk_bytes).hexdigest()
        ledger_chk = {c: {k: set(v) for k, v in m.items()} for c, m in real_ledger.items()}
        for c in deploy.ALL_CLIENTS:
            ledger_chk[c].setdefault("skills/cae-interop/references/author-inquiry-checklist.md", set()).add(chk_sha)
        for mode in ("upgrade_no_manifest", "upgrade_with_manifest", "uninstall_no_manifest", "uninstall_with_manifest"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory(prefix=f"t-l3-ret-{mode}-") as tmp:
                base = Path(tmp).resolve()
                t = deploy.ClientTargets(base / "agy/plugins/user-guard", base / "codex", base / "claude", base / "dsh", base / "opencode")
                t_arg = deploy.ClientTargets(base / "a2", base / "x2", base / "c2", base / "d2", base / "o2")
                seeds = {
                    t.opencode / "commands/peer-card.md": oc_pc.encode("utf-8"), t.opencode / "commands/self-check.md": oc_sc.encode("utf-8"),
                    t.opencode / "skills/cae-interop/references/author-inquiry-checklist.md": chk_bytes,
                    t.claude / "commands/peer-card.md": cl_pc.encode("utf-8"), t.claude / "commands/custom.md": b"# User Custom\n",
                    t.claude / "commands/self-check.md": oc_sc.replace("逐项执行", "按定制流程执行").encode("utf-8"),
                    t_arg.opencode / "commands/peer-card.md": oc_pc.replace(" --card\n```", " --card --extra\n```").encode("utf-8"),
                    t.antigravity / "skills/self-check/SKILL.md": agy_sc.encode("utf-8"),
                    t.antigravity / "skills/cae-interop/references/author-inquiry-checklist.md": chk_bytes,
                    t.antigravity / render.AGY_OWNERSHIP_FILE: b'{"schema":1,"plugin":"user-guard"}\n',
                }
                for p, raw in seeds.items():
                    p.parent.mkdir(parents=True, exist_ok=True)
                    p.write_bytes(raw)
                if "with_manifest" in mode:
                    for root in (t.opencode, t.claude, t.antigravity, t_arg.opencode):
                        (root / render.USER_GUARD_MANIFEST_FILE).write_text(json.dumps({"schema": 1, "files": {"skills/cae-interop/references/author-inquiry-checklist.md": chk_sha}}), encoding="utf-8")
                with mock.patch.object(deploy, "load_legacy_v7_ledger", return_value=ledger_chk):
                    if mode.startswith("upgrade"):
                        deploy.apply_plan(deploy.build_install_plan(REPO_ROOT, t, clients=["opencode", "claude", "antigravity"], no_zotero=True), sandbox=True)
                        deploy.apply_plan(deploy.build_install_plan(REPO_ROOT, t_arg, clients=["opencode"], runtime_only=True, no_zotero=True), sandbox=True)
                    else:
                        deploy.uninstall_clients(REPO_ROOT, t, clients=["opencode", "claude", "antigravity"])
                        deploy.uninstall_clients(REPO_ROOT, t_arg, clients=["opencode"])
                self.assertFalse((t.opencode / "commands").exists() or (t.opencode / "skills/cae-interop/references/author-inquiry-checklist.md").exists())
                self.assertFalse((t.claude / "commands/peer-card.md").exists() or (t.antigravity / "skills/self-check").exists() or (t.antigravity / "skills/cae-interop/references").exists())
                self.assertTrue((t.claude / "commands/custom.md").is_file() and "按定制流程执行" in (t.claude / "commands/self-check.md").read_text(encoding="utf-8"))
                self.assertIn("--card --extra", (t_arg.opencode / "commands/peer-card.md").read_text(encoding="utf-8"))
        # OpenCode 升级、归属卸载与 merge_opencode_config(strip=True) 供应商协议元数据原子保留/剥离
        v7_raw = json.dumps({**render._OPENCODE_MANAGED_DEFAULTS, "plugins": [render._OPENCODE_MANAGED_PLUGIN], **render._OPENCODE_RETIRED_DEFAULTS}, ensure_ascii=False, indent=2) + "\n"
        v7_own = json.dumps({"schema": 1, "created_file": True, "added_plugin": True, "added_paths": sorted(render._collect_all_leaf_paths(render._OPENCODE_MANAGED_DEFAULTS) + render._collect_all_leaf_paths(render._OPENCODE_RETIRED_DEFAULTS))})
        up_oc, up_own = render.build_opencode_ownership(v7_raw, v7_own)
        self.assertTrue("providers" not in json.loads(up_oc) and not any(p[0] == "providers" for p in json.loads(up_own)["added_paths"]))
        self.assertTrue(render.strip_opencode_config_with_ownership(up_oc, up_own)[1] and render.strip_opencode_config_with_ownership(v7_raw, v7_own)[1])
        self.assertEqual(json.loads(render.merge_opencode_config(v7_raw, strip=True)), {})
        for mutate_kind in ("custom_model", "api_key"):
            user_v7 = json.loads(v7_raw)
            if mutate_kind == "custom_model":
                user_v7["providers"]["deepseek"]["models"]["user-r1"] = {"limit": {"context": 65536}}
            else:
                user_v7["providers"]["deepseek"]["apiKey"] = "env:CUSTOM_DS_KEY"
            u_raw = json.dumps(user_v7, ensure_ascii=False, indent=2) + "\n"
            s_txt, s_del = render.strip_opencode_config_with_ownership(u_raw, v7_own)
            for lbl, out_obj, del_flag in (("upgrade", json.loads(render.build_opencode_ownership(u_raw, v7_own)[0]), False), ("strip_own", json.loads(s_txt), s_del), ("strip_fb", json.loads(render.merge_opencode_config(u_raw, strip=True)), False)):
                self.assertFalse(del_flag, lbl)
                self.assertEqual(set(out_obj["providers"].keys()), {"deepseek"}, lbl)
                ds = out_obj["providers"]["deepseek"]
                self.assertTrue({"package", "baseURL", "env", "compatibility"} <= set(ds.keys()), lbl)
                self.assertEqual(list(ds["models"].keys()) if mutate_kind == "custom_model" else ds.get("apiKey"), ["user-r1"] if mutate_kind == "custom_model" else "env:CUSTOM_DS_KEY", lbl)

    def test_install_ps1_utf8_bom_and_stdin_close_static_invariants(self) -> None:
        ps1_path = REPO_ROOT / "install.ps1"
        raw = ps1_path.read_bytes()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"), "install.ps1 必须以 UTF-8 with BOM (0xEF 0xBB 0xBF) 保存")
        txt = raw.decode("utf-8-sig")
        self.assertGreaterEqual(txt.count("RedirectStandardInput = $true"), 2)
        self.assertGreaterEqual(txt.count(".StandardInput.Close()"), 2)
        self.assertIn("function Sort-UvPythonDirectories", txt)
        self.assertIn("function ConvertTo-NormalizedCliArgs", txt)
        sh_raw = (REPO_ROOT / "install.sh").read_bytes()
        self.assertFalse(sh_raw.startswith(b"\xef\xbb\xbf"))
        self.assertNotIn(b"\r", sh_raw)

    def test_windows_powershell51_ast_helpers_and_long_paths(self) -> None:
        if os.name != "nt":
            self._platform_skip("仅在 Windows 宿主实跑 PowerShell 5.1 原生 AST 解析器与超长扩展路径测试")
        ps_exe = shutil.which("powershell.exe") or r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
        ps1_file = str(REPO_ROOT / "install.ps1")
        ps_check_script = (
            "$ErrorActionPreference = 'Stop'\n"
            "$tokens = $null; $errors = $null\n"
            f"$ast = [System.Management.Automation.Language.Parser]::ParseFile('{ps1_file}', [ref]$tokens, [ref]$errors)\n"
            "if ($errors.Count -gt 0) { throw ($errors | Out-String) }\n"
            "$fnDefs = $ast.FindAll({ param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] }, $false)\n"
            "foreach ($fn in $fnDefs) { Invoke-Expression $fn.Extent.Text }\n"
            "$normArgs = ConvertTo-NormalizedCliArgs @('--app', @('codex', 'claude'), '--dry-run')\n"
            "$sortedUv = Sort-UvPythonDirectories @(\n"
            "    'cpython-3.14.0rc2-windows-x86_64-none',\n"
            "    'cpython-3.14.0-windows-x86_64-none',\n"
            "    'cpython-3.14.1b1-windows-x86_64-none',\n"
            "    'cpython-3.14.1rc2-windows-x86_64-none',\n"
            "    'cpython-3.14.1rc10-windows-x86_64-none',\n"
            "    'cpython-3.14.1-windows-x86_64-none',\n"
            "    'cpython-3.14.11-windows-x86_64-none'\n"
            ")\n"
            "@{ parse_errors = $errors.Count; norm_args = $normArgs; sorted_uv = $sortedUv } | ConvertTo-Json -Compress\n"
        )
        proc = subprocess.run(
            [ps_exe, "-NoProfile", "-NonInteractive", "-Command", ps_check_script],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=20,
            check=True,
        )
        ps_res = json.loads(proc.stdout.strip())
        self.assertEqual(ps_res["parse_errors"], 0)
        self.assertEqual(ps_res["norm_args"], ["--app", "codex,claude", "--dry-run"])
        self.assertEqual(
            ps_res["sorted_uv"],
            [
                "cpython-3.14.11-windows-x86_64-none",
                "cpython-3.14.1-windows-x86_64-none",
                "cpython-3.14.1rc10-windows-x86_64-none",
                "cpython-3.14.1rc2-windows-x86_64-none",
                "cpython-3.14.1b1-windows-x86_64-none",
                "cpython-3.14.0-windows-x86_64-none",
                "cpython-3.14.0rc2-windows-x86_64-none",
            ],
        )
        # 实测 >= 260 字符深层中文路径部署、对齐审计与精确卸载
        with tempfile.TemporaryDirectory(prefix="t-win-long-") as tmp:
            pad_base = Path(tmp).resolve() / ("深层中文超长路径边界验证_" * 14)
            long_t = deploy.ClientTargets(*(pad_base / c for c in deploy.ALL_CLIENTS))
            long_plan = deploy.build_install_plan(REPO_ROOT, long_t, clients=["dsh"], runtime_only=True, no_zotero=True)
            self.assertGreaterEqual(max(len(str(p)) for p in long_plan.writes), 260)
            deploy.apply_plan(long_plan, sandbox=True)
            self.assertTrue(deploy.audit_upgrade(REPO_ROOT, long_t, clients=["dsh"], runtime_only=True, no_zotero=True)["summary"]["all_aligned"])
            deploy.uninstall_clients(REPO_ROOT, long_t, clients=["dsh"])

    def test_t1_b1_4_opencode_grep_denied_and_wsl_cwd_hijack_blocked(self) -> None:
        oc_cards = render.render_agent_cards(REPO_ROOT / "template/_shared/agents_spec.json", "opencode")
        expected_cards = ("readonly-auditor.md", "readonly-collaborator.md", "readonly-reader.md", "readonly-clean.md")
        self.assertEqual(set(oc_cards.keys()), set(expected_cards))
        for card in expected_cards:
            with self.subTest(case="opencode_grep_deny", card=card):
                fm, _ = charter_check._split_frontmatter_and_body(oc_cards[card])
                m_perm = re.search(r"(?m)^permission:\n((?:  .+\n?)+)", fm)
                self.assertIsNotNone(m_perm)
                perm_block = m_perm.group(1) if m_perm else ""
                self.assertRegex(perm_block, r'(?m)^  "?glob"?:\s*"?allow"?\s*$')
                m_read = re.search(r'(?m)^  "?read"?:\n((?:    .+\n?)+)', perm_block)
                self.assertIsNotNone(m_read)
                read_block = m_read.group(1) if m_read else ""
                self.assertNotIn("  grep:", read_block)
                for pat in ("*.env*", "*.pem", "*.key"):
                    self.assertRegex(read_block, rf'(?m)^    ["\']?{re.escape(pat)}["\']?:\s*"?deny"?\s*$')
                self.assertRegex(perm_block, r'(?m)^  "?grep"?:\s*"?deny"?\s*$')
                self.assertNotRegex(perm_block, r'(?m)^  "?grep"?:\s*"?allow"?\s*$')
        with self.subTest(case="should_cascade_wsl_blocks_cwd_hijack"):
            args = install_mod.argparse.Namespace(local_only=False)
            with (
                mock.patch.object(install_mod.os, "name", "nt"),
                mock.patch.object(install_mod.probe, "safe_which", return_value=None),
                mock.patch.object(install_mod.shutil, "which", return_value=r"D:\fake_cwd\wsl.exe"),
            ):
                self.assertFalse(install_mod._should_cascade_wsl(args, sandbox=False))
        sys_wsl = r"C:\Windows\System32\wsl.exe"
        with self.subTest(case="run_wsl_cascade_uses_safe_abs_path"):
            ok_proc = subprocess.CompletedProcess([sys_wsl], 0, stdout='{"ok": true}\n', stderr="")
            with (
                mock.patch.object(install_mod.probe, "safe_which", return_value=sys_wsl),
                mock.patch.object(install_mod.subprocess, "run", return_value=ok_proc) as m_run,
            ):
                res = install_mod._run_wsl_cascade(["--audit-upgrade", "--local-only"])
            self.assertTrue(res["ok"])
            m_run.assert_called_once()
            self.assertEqual(m_run.call_args.args[0][0], sys_wsl)
            self.assertNotEqual(m_run.call_args.args[0][0], "wsl")
        with self.subTest(case="run_wsl_cascade_aborts_when_safe_which_none"):
            ok_proc = subprocess.CompletedProcess(["wsl"], 0, stdout='{"ok": true}\n', stderr="")
            with (
                mock.patch.object(install_mod.probe, "safe_which", return_value=None),
                mock.patch.object(install_mod.subprocess, "run", return_value=ok_proc) as m_run,
            ):
                res_none = install_mod._run_wsl_cascade(["--audit-upgrade", "--local-only"])
            self.assertFalse(res_none["ok"])
            m_run.assert_not_called()
        with self.subTest(case="probe_strips_rel_subdir_and_non_pathext"), tempfile.TemporaryDirectory() as tmp:
            cwd_d, sys_d = Path(tmp).resolve() / "cwd", Path(tmp).resolve() / "sys32"
            (cwd_d / "bin").mkdir(parents=True)
            sys_d.mkdir()
            (cwd_d / "bin" / "wsl.exe").write_bytes(b"MZ-DECOY")
            (sys_d / "wsl").write_bytes(b"TEXT-NOT-PE")
            bad_p = f".\\bin;bin;C:bin;{cwd_d / 'bin'};{sys_d}"
            self.assertEqual(probe.scrubbed_path_entries(bad_p, cwd=cwd_d, is_windows=True), [str(sys_d)])
            for pext in (None, ".;.EXE", "."):
                self.assertIsNone(probe.safe_which("wsl", path=bad_p, pathext=pext, cwd=cwd_d, is_windows=True))
            self.assertTrue(probe.is_resolved_in_cwd(r"bin\wsl.exe", cwd=cwd_d, is_windows=True) and probe.is_resolved_in_cwd(cwd_d / "bin" / "wsl.exe", cwd=cwd_d, is_windows=True))
            _, _, w_cwd, w_sys = (cwd_d / "bin" / "ok.exe").write_bytes(b"B"), (sys_d / "ok.exe").write_bytes(b"G"), *((cwd_d, sys_d) if os.name == "nt" else (Path(r"D:\w"), Path(r"C:\Windows\System32")))
            ext_p = f"\\\\?\\{w_cwd}\\aux.bin;\\\\.\\{w_cwd}\\bin;//?/{str(w_cwd).replace('\\', '/')}/aux.bin;//./{str(w_cwd).replace('\\', '/')}/bin;\\??\\{w_cwd}\\bin;\\GLOBAL??\\{w_cwd}\\bin;\\DosDevices\\{w_cwd}\\bin;\\\\??\\{w_cwd}\\bin;\\\\GLOBAL??\\{w_cwd}\\bin;\\\\DosDevices\\{w_cwd}\\bin;\\\\??\\{w_sys};\\??\\{w_sys}"
            self.assertEqual(probe.sanitize_windows_search_dirs(ext_p, cwd=w_cwd, is_windows=True), [str(w_sys)])
            self.assertTrue(probe.is_resolved_in_cwd(f"\\\\?\\{w_cwd}\\aux.bin\\wsl.exe", cwd=w_cwd, is_windows=True) and probe.is_resolved_in_cwd(f"\\\\.\\{w_cwd}\\bin\\wsl.exe", cwd=w_cwd, is_windows=True) and probe.is_resolved_in_cwd(f"\\??\\{w_cwd}\\bin\\wsl.exe", cwd=w_cwd, is_windows=True) and probe.is_resolved_in_cwd(f"\\\\??\\{w_cwd}\\bin\\wsl.exe", cwd=w_cwd, is_windows=True) and not probe.is_resolved_in_cwd(f"\\??\\{w_sys}\\wsl.exe", cwd=w_cwd, is_windows=True) and not probe.is_resolved_in_cwd(f"\\\\??\\{w_sys}\\wsl.exe", cwd=w_cwd, is_windows=True) and probe.safe_which("ok", path=f"{cwd_d / 'bin'}{os.pathsep if os.name != 'nt' else ';'}{sys_d}", pathext=".EXE", cwd=cwd_d, is_windows=True) == str(sys_d / "ok.exe") and (os.name != "nt" or probe.safe_which("ok", path=f"\\\\??\\{cwd_d}\\bin;\\??\\{cwd_d}\\bin;\\\\??\\{sys_d}", pathext=".EXE", cwd=cwd_d, is_windows=True) == str(sys_d / "ok.exe")))
            p_dw, p_unc_w, p_ccwd, p_unc_sh, p_wk, p_root = Path(r"D:\w"), Path(r"\\srv\sh\w"), Path(r"C:\cwd"), Path(r"\\server\share"), (Path("/work") if os.name != "nt" else PurePosixPath("/work")), (Path("/") if os.name != "nt" else PurePosixPath("/"))
            with mock.patch.object(probe.os, "name", "posix"), mock.patch.object(probe.os, "pathsep", ":"), mock.patch.object(probe, "Path", type(cwd_d)), mock.patch.object(probe.os.path, "abspath", side_effect=lambda s, _ab=os.path.abspath: "/" if s in ("/", "\\") else _ab(s)):
                self.assertEqual((probe.sanitize_windows_search_dirs(r"\\?\D:\w\aux.bin;\\.\D:\w\bin;\\?\Global\D:\w\bin;\\.\Global\Global\D:\w\bin;\\?\GLOBALROOT\??\D:\w\bin;\??\D:\w\bin;\GLOBAL??\D:\w\bin;\DosDevices\D:\w\bin;\\??\D:\w\bin;\\GLOBAL??\D:\w\bin;\\DosDevices\D:\w\bin;\\??\C:\Windows\System32;\??\C:\Windows\System32", cwd=p_dw, is_windows=True), probe.sanitize_windows_search_dirs(r"\\?\UNC\srv\sh\w\aux.bin;\\?\Global\UNC\srv\sh\w\bin;\\?\GLOBALROOT\GLOBAL??\UNC\srv\sh\w\bin;\??\UNC\srv\sh\w\bin;\\??\UNC\srv\sh\w\bin;\\GLOBAL??\UNC\srv\sh\w\bin;\\DosDevices\UNC\srv\sh\w\bin;\\.\UNC\srv\sh\bin", cwd=p_unc_w, is_windows=True), probe.sanitize_windows_search_dirs("/tools;\\\\.\\UNC\\srv\\sh\\bin", cwd=Path("//srv/sh/w"), is_windows=True), probe.sanitize_windows_search_dirs("/DosDevices/C:bin", cwd=p_wk, is_windows=True)), ([r"C:\Windows\System32"], [r"\\srv\sh\bin"], [r"\\srv\sh\bin"], []))
                self.assertEqual((probe.sanitize_windows_search_dirs(r"\\srv\sh\bin", cwd=p_root, is_windows=True), not probe.is_resolved_in_cwd(r"\\srv\sh\bin\wsl.exe", cwd=p_root, is_windows=True)), ([r"\\srv\sh\bin"], True))
                self.assertTrue(probe.is_resolved_in_cwd(r"\\?\GLOBALROOT\??\C:\cwd\wsl.exe", cwd=p_ccwd, is_windows=True) and probe.is_resolved_in_cwd(r"\\?\GLOBALROOT\GLOBAL??\UNC\server\share\wsl.exe", cwd=p_unc_sh, is_windows=True) and probe.is_resolved_in_cwd(r"\??\C:\cwd\wsl.exe", cwd=p_ccwd, is_windows=True) and probe.is_resolved_in_cwd(r"\\??\C:\cwd\wsl.exe", cwd=p_ccwd, is_windows=True) and probe.is_resolved_in_cwd(r"\\GLOBAL??\C:\cwd\wsl.exe", cwd=p_ccwd, is_windows=True) and probe.is_resolved_in_cwd(r"\\DosDevices\C:\cwd\wsl.exe", cwd=p_ccwd, is_windows=True) and probe.is_resolved_in_cwd(r"\\DosDevices\UNC\server\share\wsl.exe", cwd=p_unc_sh, is_windows=True) and not probe.is_resolved_in_cwd(r"\??\C:\Windows\System32\wsl.exe", cwd=p_dw, is_windows=True) and not probe.is_resolved_in_cwd(r"\\??\C:\Windows\System32\wsl.exe", cwd=p_dw, is_windows=True))
        with self.subTest(case="evolve_scan_wsl_peer_uses_safe_which"):
            ok_wsl = subprocess.CompletedProcess([sys_wsl], 0, stdout='{"environments":[{"system":"wsl","ok":true}]}\n', stderr="")
            with mock.patch.object(evolve.os, "name", "nt"), mock.patch.object(evolve.shutil, "which", return_value=r"D:\cwd\wsl.exe"), mock.patch.object(evolve.subprocess, "run", return_value=ok_wsl) as m_ew:
                with mock.patch.object(evolve.probe, "safe_which", return_value=None):
                    self.assertIsNone(evolve._scan_wsl_peer(REPO_ROOT, app="codex", runtime_only=True, no_zotero=True))
                with mock.patch.object(evolve.probe, "safe_which", return_value=sys_wsl):
                    self.assertIsNotNone(evolve._scan_wsl_peer(REPO_ROOT, app="codex", runtime_only=True, no_zotero=True))
                    self.assertEqual(m_ew.call_args.args[0][0], sys_wsl)
        with self.subTest(case="charter_cards_order_and_omit_claudemd"):
            oc_map = {f"agents/{k}": v.encode("utf-8") for k, v in oc_cards.items()}
            aud = oc_cards["readonly-auditor.md"]
            oc_muts = (
                aud.replace('    "*": allow\n', "").replace('    "*.env*": deny\n', '    "*.env*": deny\n    "*": allow\n'), aud.replace('"*.env*": deny', '"*.env*": allow'),
                aud.replace("  bash: deny", "  bash: allow"), aud.replace('    "*.vtk": deny\n', ""), aud.replace('  "*": deny\n', ""),
                aud.replace('  "*": deny\n', "").replace("  skill: allow\n", '  skill: allow\n  "*": deny\n'), aud.replace("  skill: allow\n", "  skill: allow\n  websearch: allow\n"),
                aud.replace("  skill: allow\n", "  skill: allow\n  glob: allow\n"), aud.replace("  skill: allow\n", "  skill: deny\n"), aud.replace('    "*.pem": deny\n', '    "*.pem": deny\n    "*.pem": deny\n'),
                aud.replace('    "*.env.example": allow\n', '    "*.env.example": allow\n    "sample.key": allow\n'), aud.replace('    "*.env.example": allow\n', '    "*.env.example": allow\n    report#1: allow\n'), aud.replace('    "*.env.example": allow\n', '    "*.env.example": allow\n    "**": allow\n'),
                re.sub(r"(?m)^description: .+$", 'description:unauth: "1"', aud), aud.replace("  grep: deny", "  grep:deny"), aud.replace("  grep: deny", '  grep: " deny "'), aud.replace('    "*": allow\n', '    "*": allow # \u2028').replace('\n    "*.env', '\u2028    "*.env'), aud.replace("  grep: deny", "  grep:\u00a0deny"), aud.replace("  grep: deny", "  grep: \u00a0deny"), aud.replace("  grep: deny", "  grep: \u3000deny"), aud.replace("  grep: deny", "  grep: \x1fdeny"),
                aud.replace("mode: all", "mode: all # \x80"), aud.replace("mode: all", "mode: all # \ufeff"), aud.replace('description: "', 'description: "\u200b'), aud.replace("mode: all\n", ""), aud.replace("mode: all", 'mode: " all "'), aud.replace("mode: all", 'mode: ""'), re.sub(r"(?m)^description: .+\n", "", aud), re.sub(r"(?m)^description: .+$", 'description: "  "', aud), aud.replace("mode: all\n", 'name: " readonly-auditor "\nmode: all\n'), aud.replace("mode: all\n", "name: wrong\nmode: all\n"),
                *(re.sub(r"(?m)^description: .+$", lambda _, v=v: f"description: {v}", aud) for v in (r'"ro\u200b"', r'"ro\u202e"', r'"ro\x1f"', r'"ro\u00a0"', r'"ro\_"', r'"ro\L"', r'"ro\q"', r'"ro\n2"', r'"\u0020"', r'"\ "', r'"\t"', "|-", ">", "~", "-", "- x", "?", "null", "[]", "{}")), aud.replace("mode: all", r'"mode\u200b": all'), aud.replace("mode: all", r'"mode\q": all'), aud.replace("  grep: deny", r'  "grep\u200b": deny'),
            )
            for idx, mut in enumerate((*oc_muts, aud.replace("mode: all\n", 'mode: all\ntools: "bash"\n'))):
                self.assertTrue(charter_check._check_readonly_cards_contracts("opencode", "posix", "full", {**oc_map, "agents/readonly-auditor.md": mut.encode("utf-8")}), f"oc_mut[{idx}]")
            self.assertEqual(charter_check._check_readonly_cards_contracts("opencode", "posix", "full", {**oc_map, "agents/readonly-auditor.md": aud.replace("mode: all\n", "name: readonly-auditor\nmode: all\n").encode("utf-8")}), [])
            self.assertEqual([charter_check._check_readonly_cards_contracts("opencode", "posix", "full", {**oc_map, "agents/readonly-auditor.md": m.encode("utf-8")}) for m in (aud.replace("permission:\n", '"permission":\n'), aud.replace("permission:\n", '"\\x70ermission":\n'), re.sub(r"(?m)^description: .+$", 'description: "checks resource: x and effect: y"', aud), re.sub(r"(?m)^description: .+$", "description: Readonly agent don't ask # note", aud), re.sub(r"(?m)^description: .+$", "description: Readonly C# agent don't#1 # note", aud), re.sub(r"(?m)^description: .+$", "description: 'Readonly don''t # literal'", aud), re.sub(r"(?m)^description: .+$", "description: Release:'24 # note", aud), aud.replace('    "*.env.example": allow\n', '    "*.env.example": allow\n    report#1: deny\n'), aud.replace('    "*.env.example": allow\n', '    "*.env.example": allow\n    -resource: deny\n'), re.sub(r"(?m)^description: .+$", "description: -v:'24 # note", aud), re.sub(r"(?m)^description: .+$", "description: ~note # note", aud))], [[], [], [], [], [], [], [], [], [], [], []])
            self.assertTrue(any("禁止使用已废弃键 permissions" in x for x in charter_check._check_readonly_cards_contracts("opencode", "posix", "full", {**oc_map, "agents/readonly-auditor.md": aud.replace("permission:\n", '"permissions":\n').encode("utf-8")})) and any("action/resource/effect" in x for x in charter_check._check_readonly_cards_contracts("opencode", "posix", "full", {**oc_map, "agents/readonly-auditor.md": aud.replace("permission:\n", "permission:\n  - resource: x\n").encode("utf-8")})))
            for c_mut in (oc_cards["readonly-clean.md"].replace("hidden: true\n", ""), oc_cards["readonly-clean.md"].replace("hidden: true", 'hidden: "true"')):
                self.assertTrue(charter_check._check_readonly_cards_contracts("opencode", "posix", "full", {**oc_map, "agents/readonly-clean.md": c_mut.encode("utf-8")}))
            cl_map = {f"agents/{k}": v.encode("utf-8") for k, v in render.render_agent_cards(REPO_ROOT / "template/_shared/agents_spec.json", "claude").items()}
            cl_clean = cl_map["agents/readonly-clean.md"].decode("utf-8")
            cl_extra = (cl_clean.replace("tools: Read, Grep, Glob", "tools: Read, Grep, Glob,#,Skill"), cl_clean.replace("permissionMode: dontAsk", "permissionMode:dontAsk:#x"), re.sub(r"(?m)^disallowedTools: (.+)$", r'disallowedTools: "[\1]"', cl_clean), cl_clean.replace("tools: Read, Grep, Glob", "tools: '[Read, Grep, Glob]'"), cl_clean.replace("tools: Read, Grep, Glob\n", ""), cl_clean.replace("tools: Read, Grep, Glob", "tools: Read, ExtraTool"), cl_clean.replace("permissionMode: dontAsk\n", ""),
                        re.sub(r"(?m)^disallowedTools: (.+)$", r"disallowedTools:\1, x: #x", cl_clean), cl_clean.replace("omitClaudeMd: true", "omitClaudeMd:true"), cl_clean.replace("omitClaudeMd: true", "omitClaudeMd:\u00a0true"), cl_clean.replace("permissionMode: dontAsk", "permissionMode: \u00a0dontAsk"), cl_clean.replace("name: readonly-clean\n", "name: readonly-clean # \u2028"), re.sub(r"(?m)^disallowedTools: (.+)$", lambda m: f'disallowedTools: [{", ".join(json.dumps(f" {x.strip()} " if x.strip() == "Bash" else x.strip()) for x in m.group(1).split(","))}]', cl_clean), re.sub(r"(?m)^disallowedTools: (.+)$", lambda m: f'disallowedTools: [{", ".join(json.dumps(x.strip()) for x in (*m.group(1).split(","), "x:"))}]', cl_clean),
                        cl_clean.replace("name: readonly-clean", "name: readonly-clean # \x9f"), cl_clean.replace("name: readonly-clean", "name: readonly-clean # \ufeff"), cl_clean.replace("name: readonly-clean\n", ""), cl_clean.replace("name: readonly-clean", 'name: " readonly-clean "'), cl_clean.replace("name: readonly-clean", 'name: ""'),
                        *(re.sub(r"(?m)^description: .+$", lambda _, v=v: f"description: {v}", cl_clean) for v in (r'"ro\u200b"', r'"\u0020"', r'"\ "', r'"\t"', "|-", ">", "~", "-", "- x", "?", "null", "[]", "{}")), *(cl_clean.replace("model: inherit", f"model: {v}") for v in (r'"inherit\u200b"', '""', r'"\u0020"', '" inherit "')), cl_clean.replace("model: inherit\n", "model: inherit\nextraKey: 1\n"), cl_clean.replace("tools: Read, Grep, Glob", r'tools: ["Read", "\x42ash"]'), re.sub(r"(?m)^description: .+$", "description: 'Readonly don''t unclosed", cl_clean))
            for idx, cl_mut in enumerate((cl_clean.replace("omitClaudeMd: true\n", ""), cl_clean.replace("omitClaudeMd: true\n", "omitClaudeMd: true\nomitClaudeMd: false\n"), cl_clean.replace("omitClaudeMd: true\n", "omitClaudeMd: false\nomitClaudeMd: true\n"), cl_clean.replace("WebFetch, WebSearch", "WebFetch # comment, WebSearch"), cl_clean.replace("permissionMode: dontAsk", "permissionMode: acceptEdits"), cl_clean.replace("tools: Read, Grep, Glob", "tools: Read, Grep, Glob, Skill"), *cl_extra)):
                self.assertTrue(charter_check._check_readonly_cards_contracts("claude", "posix", "full", {**cl_map, "agents/readonly-clean.md": cl_mut.encode("utf-8")}), f"cl_mut[{idx}]")
            self.assertEqual([charter_check._check_readonly_cards_contracts("claude", "posix", "full", {**cl_map, "agents/readonly-clean.md": m.encode("utf-8")}) for m in (cl_clean.replace("tools: Read, Grep, Glob", r'tools: ["\x52ead", "Grep", "Glob"]'), cl_clean.replace("tools: Read, Grep, Glob", "tools: ['Read', 'Grep', 'Glob']"), re.sub(r"(?m)^description: .+$", "description: Readonly agent don't ask # note", cl_clean), re.sub(r"(?m)^description: .+$", "description: Readonly C# agent don't#1 # note", cl_clean), re.sub(r"(?m)^description: .+$", "description: 'Readonly don''t # literal'", cl_clean), re.sub(r"(?m)^description: .+$", "description: Release:'24 # note", cl_clean), re.sub(r"(?m)^description: .+$", "description: Readonly don't 'unclosed", cl_clean), re.sub(r"(?m)^description: .+$", "description: -v:'24 # note", cl_clean), re.sub(r"(?m)^description: .+$", "description: ~note # note", cl_clean))], [[], [], [], [], [], [], [], [], []])
            self.assertTrue(charter_check._is_invalid_yaml_scalar("#lead") and charter_check._is_invalid_yaml_scalar("~") and charter_check._is_invalid_yaml_scalar("-") and charter_check._is_invalid_yaml_scalar("- x") and not charter_check._is_invalid_yaml_scalar("Readonly C# agent don't#1") and not charter_check._is_invalid_yaml_scalar("-v:'24") and not charter_check._is_invalid_yaml_scalar("~note"))

if __name__ == "__main__":
    unittest.main()
