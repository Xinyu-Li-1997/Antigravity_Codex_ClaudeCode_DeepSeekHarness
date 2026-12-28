# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""L3 分层边界、跨 Shell 安全转义、历史哈希账本零误删升级、全局载体契约与五端隔离部署全周期测试。"""
from __future__ import annotations
import ast, contextlib, hashlib, inspect, io, itertools, json
import os, re, shlex, shutil, sqlite3, subprocess, sys
import tempfile, tomllib, unittest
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
_CODEX_HOOKS_ALLOWED_ENTRY_KEYS = frozenset(
    "type command commandWindows timeout async statusMessage onFailure includeWorkspaceRoots additionalContextLimit".split())

def _imported_top_packages(py_file: Path) -> set[str]:
    nodes = list(ast.walk(ast.parse(py_file.read_text(encoding="utf-8-sig"), filename=str(py_file))))
    return ({a.name for n in nodes if isinstance(n, ast.Import) for a in n.names}
            | {n.module for n in nodes if isinstance(n, ast.ImportFrom) and n.module})

def _targets(base: Path, agy: str | None = None, *, prefix="") -> deploy.ClientTargets:
    if agy is None:
        return deploy.ClientTargets(*(base / f"{prefix}{cli}" for cli in deploy.ALL_CLIENTS))
    return deploy.ClientTargets(base / agy, base / "codex", base / "claude", base / "dsh", base / "opencode")

def _seed(path: Path, data: bytes | str, *, new_parent=False) -> Path:
    path.parent.mkdir(parents=True, exist_ok=not new_parent)
    if isinstance(data, bytes):
        path.write_bytes(data)
    else:
        path.write_text(data, encoding="utf-8")
    return path

def _plan(targets, *clients, no_zotero=True, **options):
    return deploy.build_install_plan(REPO_ROOT, targets, clients=list(clients), no_zotero=no_zotero, **options)

def _read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))

class TestL3MetaInstall(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.attacks = _read_json(L3_ATTACKS_FIXTURE)

    def _assert_absent(self, container, keys, *message):
        for key in keys:
            self.assertNotIn(key, container, *message)

    def _platform_skip(self, reason: str) -> None:
        self.assertIn(self._testMethodName, PLATFORM_SKIP_ALLOWLIST, f"禁止未登记于 PLATFORM_SKIP_ALLOWLIST 的 skipTest: {self._testMethodName}")
        self.skipTest(reason)

    def test_strict_one_way_layer_dependencies_and_skip_allowlist_ast(self) -> None:
        ast_audit = charter_check._check_one_way_ast_layers(REPO_ROOT)
        self.assertTrue(ast_audit["ok"], f"AST 单向分层或平铺规范校验未通过: {ast_audit['issues']}")
        runtime = REPO_ROOT / "runtime"
        layers = ("l1_continuity", "history", "l2_interop")
        rules = {name: {"runtime.l0_core", f"runtime.{name}"} for name in ("l0_core", *layers, "axioms", "l3_meta")}
        rules["l3_meta"].update(f"runtime.{name}" for name in layers)
        self.assertEqual({p.name for p in runtime.iterdir() if p.is_dir() and p.name != "__pycache__"}, set(rules))
        for layer, allowed in rules.items():
            layer_dir = runtime / layer
            self.assertTrue(layer_dir.is_dir(), f"缺少层目录: {layer_dir}")
            for py_file in sorted(p for p in layer_dir.rglob("*.py") if "__pycache__" not in p.parts):
                for imp in _imported_top_packages(py_file):
                    self.assertFalse(imp == "isolated" or imp.startswith("isolated."), f"{py_file} 禁止导入 isolated")
                    if imp == "runtime" or imp.startswith("runtime."):
                        self.assertIn(".".join(imp.split(".")[:2]), allowed, f"违反单向分层约束: {py_file.relative_to(REPO_ROOT)} -> {imp}")
        banned = ("isolated.", "runtime.axioms", "runtime.numerical")
        for imp in _imported_top_packages(REPO_ROOT / "install.py"):
            self.assertFalse(imp == "isolated" or imp.startswith(banned), f"install.py 违反域隔离导入: {imp}")
        self_tree = ast.parse(Path(__file__).read_text(encoding="utf-8"), filename=__file__)
        for fn in (n for n in ast.walk(self_tree) if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")):
            if any(isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "skipTest" for n in ast.walk(fn)):
                self.fail(f"{fn.name} 必须通过 _platform_skip 并在 PLATFORM_SKIP_ALLOWLIST 登记")

    def test_fixture_group1_shell_quoting_cwd_probe_and_hook_wire_schema(self) -> None:
        sq = self.attacks["shell_quoting_attacks"]
        def start_cmd(cli, hooks):
            event = hooks["user-guard-lifecycle" if cli == "antigravity" else "hooks"]["SessionStart"][0]
            return (event if cli == "antigravity" else event["hooks"][0])["command"]

        posix = sq["posix_backtick_and_dollar_injection"]
        expected = posix["expected"]
        direct = render.format_posix_command(posix["python_path"], posix["script_path"])
        self.assertEqual(direct, expected["expected_rendered_posix_command"])
        forbidden = [re.compile(pat) for pat in expected["forbidden_regex_patterns"]]
        def check_command(cmd, label):
            for rx in forbidden:
                self.assertIsNone(rx.search(cmd), f"{label}: {cmd}")
        cmd_tpl = "{{PEER_CMD}}\n{{SLICE_BUDGET_CMD}}\n{{R6_VERIFY_CMD}}\n{{HISTORY_CMD}}\n{{AXIOMS_CMD}}\n"
        with self.assertRaises(ValueError):
            ctx = render.make_render_context("codex", python_exe="python3.14", client_home=Path("/opt/c"), platform_name="posix")
            render.render_text("{{NUMERICAL_CMD}}", ctx)
        for variant in (dict(posix, case_id="primary"), *posix["adversarial_variants"]):
            py, script, case = variant["python_path"], variant["script_path"], variant["case_id"]
            home, direct = Path(script).parent, render.format_posix_command(py, script)
            self.assertEqual(shlex.split(direct, posix=True), [py, script], case)
            check_command(direct, case)
            for cli in ("antigravity", "codex", "claude"):
                hooks = render.render_hooks_json(cli, py, home, platform_name="posix")
                self._assert_absent(json.dumps(hooks, ensure_ascii=False), ("PostCompact", "PreToolUse", "--log-dir"))
                cmd = start_cmd(cli, hooks)
                check_command(cmd, f"{cli}/{case}")
                tokens = shlex.split(cmd, posix=True)
                self.assertEqual(tokens[0], py)
                self.assertIn("./hooks/uguard_hook.py" if cli == "antigravity" else f"{home.as_posix()}/hooks/uguard_hook.py", tokens)
            for cli in deploy.ALL_CLIENTS:
                ctx = render.make_render_context(cli, python_exe=py, client_home=home, platform_name="posix")
                for line in render.render_text(cmd_tpl, ctx).strip().splitlines():
                    check_command(line, f"{cli}/{case}")
                    self.assertEqual(shlex.split(line, posix=True)[0], py)
        for cli, home in (("dsh", "/tmp/d"), ("opencode", "/tmp/o")):
            self.assertEqual(render.render_hooks_json(cli, "/usr/bin/python3.14", Path(home)), {})
        for bad_py in ("python\n-c x", "python\x00", "python\r"):
            with self.assertRaises(ValueError):
                render.render_hooks_json("codex", bad_py, Path("/tmp/c"), platform_name="posix")
        codex_h = render.render_hooks_json("codex", "/opt/py/bin/python3.14", Path("/opt/codex_home"), platform_name="posix")
        self.assertTrue(set(codex_h) <= {"hooks"})
        events = codex_h["hooks"]
        self.assertEqual(set(events), {"SessionStart", "UserPromptSubmit", "Stop"})
        self.assertTrue(set(events) <= {"PreToolUse", "PostToolUse", "SessionStart", "UserPromptSubmit", "Stop"})
        self.assertNotIn("matcher", events["SessionStart"][0])
        for group in itertools.chain.from_iterable(events.values()):
            self.assertTrue(set(group) <= {"matcher", "hooks"})
            for entry in group["hooks"]:
                self.assertTrue(set(entry) <= _CODEX_HOOKS_ALLOWED_ENTRY_KEYS)

        win = sq["windows_claude_git_bash_no_powershell_call_op"]
        py, script, platform = win["python_path"], win["script_path"], win["platform"]
        home = Path(script).parent.parent
        def check_bash(cmd):
            for prefix in win["client_expectations"]["claude"]["forbidden_prefixes"]:
                self.assertFalse(cmd.lstrip().startswith(prefix), cmd)
        def skill_text(cli, exe):
            ctx = render.make_render_context(cli, python_exe=exe, client_home=home, platform_name=platform)
            return render.render_text("```{{SHELL}}\n{{PEER_CMD}} --card\n```\n", ctx)
        for exe in (py, win["python_path_backslash_variant"]):
            cmd = start_cmd("claude", render.render_hooks_json("claude", exe, home, platform_name=platform))
            check_bash(cmd)
            for path in (py, script): self.assertIn(f'"{path}"', cmd)
            tokens = shlex.split(cmd, posix=True)
            self.assertEqual(tokens[0], py)
            self.assertIn(script, tokens)
            txt = skill_text("claude", exe)
            self._assert_absent(txt, ("```powershell", "```bash"))
            line = txt.splitlines()[1]
            check_bash(line)
            self.assertEqual(shlex.split(line, posix=True)[0], py)
            for cli in ("antigravity", "codex"):
                txt = skill_text(cli, exe)
                self.assertIn("```powershell\n", txt)
                self.assertTrue(txt.splitlines()[1].startswith(f'& "{py}" '))
                self.assertIn(f'"{py}"', start_cmd(cli, render.render_hooks_json(cli, exe, home, platform_name=platform)))

        cwd_case = sq["windows_cwd_hijack_probe"]
        with tempfile.TemporaryDirectory(prefix="t-l3-cwd-hijack-") as tmp:
            cwd, trusted = (Path(tmp).resolve() / d for d in ("untrusted_cwd", "trusted_bin"))
            for directory in (cwd, trusted): directory.mkdir()
            for name in (*cwd_case["decoy_cwd_binaries"], *cwd_case["decoy_cwd_pathext_scripts"], "zotero-mcp.exe", "zotero-mcp.cmd"):
                (cwd / name).write_bytes(b"MZ-DECOY")
            path = ";".join([*cwd_case["polluted_path_prefixes"], str(cwd), str(trusted)])
            self.assertEqual(probe.sanitize_windows_search_dirs(path, cwd=cwd, is_windows=True), [str(trusted)])
            for stem in ("agy", "codex", "python", "zotero-mcp"):
                self.assertIsNone(probe.safe_which(stem, path=path, cwd=cwd, is_windows=True), f"CWD 诱饵不得被命中: {stem}")
            for name in ("agy.exe", "zotero-mcp.exe"): (trusted / name).write_bytes(b"MZ-TRUSTED")
            self.assertEqual(probe.safe_which("agy", path=path, cwd=cwd, is_windows=True), str(trusted / "agy.exe"))
            self.assertFalse(probe.is_resolved_in_cwd(trusted / "agy.exe", cwd=cwd, is_windows=True))
            self.assertTrue(probe.is_resolved_in_cwd(cwd / "agy.exe", cwd=cwd, is_windows=True))

            def record(*entries, **extra):
                files = [dict(path=p, version=v) for p, v in entries]
                return dict(installed=True, **extra, cli_path=files[0]["path"], cli_version=files[0]["version"], cli_installations=files)
            fake = record((str(cwd / "codex.exe"), "9.9.9"), cli_installed=True)
            scrub = probe._scrub_client_probe_cwd_hits
            result = scrub(fake, cwd=cwd, is_windows=True)
            self.assertFalse(result["installed"])
            self.assertFalse(result["cli_installed"])
            self.assertIsNone(result["cli_path"])
            self.assertTrue(scrub(fake, cwd=cwd, is_windows=False)["installed"])
            bad, good, win_cwd = (r"C:\bad\codex.exe", "9.9.9"), (r"C:\bin\codex.exe", "1.2.3"), Path(r"C:\bad")
            self.assertTrue(probe.is_resolved_in_cwd(bad[0], cwd=win_cwd, is_windows=True))
            self.assertFalse(probe.is_resolved_in_cwd(good[0], cwd=None, is_windows=True))
            result = scrub(record(bad), cwd=win_cwd, is_windows=True)
            self.assertFalse(result["installed"])
            self.assertIsNone(result["cli_path"])
            self.assertEqual(result["cli_installations"], [])
            for entries, current in (((bad, good), win_cwd), ((good,), None)):
                result = scrub(record(*entries), cwd=current, is_windows=True)
                self.assertTrue(result["installed"])
                self.assertEqual(result["cli_path"], good[0])
                if current is not None:
                    self.assertEqual(result["cli_version"], good[1])

    def test_fixture_group2_hash_ledger_upgrade_and_agy_h10_boundary(self) -> None:
        scenarios = self.attacks["safe_upgrade_ledger_scenarios"]
        v7_case = scenarios["v7_legacy_hash_exact_match_vs_user_files"]
        old, note, changed = (v7_case["files"][key] for key in ("unmodified_v7_managed", "user_custom_note", "user_modified_legacy_file"))
        for data, key in ((old, ""), (changed, "base_v7_")):
            self.assertEqual(hashlib.sha256(data[key + "content"].encode()).hexdigest(), data[key + "sha256"])
        self.assertNotEqual(hashlib.sha256(changed["content"].encode()).hexdigest(), changed["base_v7_sha256"])
        # 模拟账本核对预演、实际升级和复查三阶段的保留项。
        with tempfile.TemporaryDirectory(prefix="t-l3-v7-mock-ledger-") as tmp:
            t = _targets(Path(tmp).resolve())
            retired, custom, edited = (_seed(t.codex / f["relpath"], f["content"]) for f in (old, note, changed))
            def check_preserved(report):
                for path in (custom, edited): self.assertIn(str(path), report["preserved_user_files"])
            self.assertFalse((t.codex / v7_case["missing_manifest_filename"]).exists())
            ledger = v7_case["mock_v7_historical_ledger"]
            before = deploy.audit_upgrade(REPO_ROOT, t, clients=["codex"], no_zotero=True, historical_ledger=ledger)["codex"]
            self.assertIn(str(retired), before["planned_deletions"])
            self._assert_absent(before["planned_deletions"], (str(custom), str(edited)))
            check_preserved(before)
            plan = _plan(t, "codex", historical_ledger=ledger)
            with contextlib.redirect_stdout(io.StringIO()):
                dry = deploy.apply_plan(plan, dry_run=True, sandbox=True)
            self.assertEqual(dry["planned_deletions"], [str(retired)])
            check_preserved(dry)
            self.assertTrue(retired.is_file())
            self.assertTrue(deploy.apply_plan(plan, dry_run=False, sandbox=True)["ok"])
            self.assertFalse(retired.exists())
            self.assertFalse(retired.parent.exists(), "腾出的空旧技能目录须自动安全清理")
            for path, data in ((custom, note), (edited, changed)):
                self.assertTrue(path.is_file())
                self.assertEqual(path.read_text(encoding="utf-8"), data["content"])
            self.assertTrue((t.codex / render.USER_GUARD_MANIFEST_FILE).is_file())
            after = deploy.audit_upgrade(REPO_ROOT, t, clients=["codex"], no_zotero=True)
            self.assertTrue(after["summary"]["all_aligned"], after)
            self.assertEqual(after["codex"]["planned_deletions"], [])
            check_preserved(after["codex"])

        # 使用内置账本，切换到仅运行期安装时只清理内容匹配的旧文件。
        real = deploy.load_legacy_v7_ledger(REPO_ROOT)["codex"]
        license_bytes = (REPO_ROOT / "LICENSE").read_bytes()
        licenses = ("skills/cae-axioms/LICENSE", "skills/cae-writing/LICENSE")
        for rel in licenses:
            self.assertIn(hashlib.sha256(license_bytes).hexdigest(), real[rel])
        with tempfile.TemporaryDirectory(prefix="t-l3-v7-real-ledger-") as tmp:
            t = _targets(Path(tmp).resolve())
            modified = license_bytes + changed["user_modification_suffix"].encode()
            retired = _seed(t.codex / licenses[0], license_bytes)
            edited = _seed(t.codex / licenses[1], modified)
            custom = _seed(t.codex / note["relpath"], note["content"])
            plan = _plan(t, "codex", runtime_only=True)
            self.assertIn(retired, plan.planned_deletions)
            for path in (edited, custom): self.assertIn(path, plan.preserved_user_files)
            deploy.apply_plan(plan, dry_run=False, sandbox=True)
            self.assertFalse(retired.exists())
            self.assertFalse(retired.parent.exists())
            self.assertEqual(edited.read_bytes(), modified)
            self.assertEqual(custom.read_text(encoding="utf-8"), note["content"])
            audit = deploy.audit_upgrade(REPO_ROOT, t, clients=["codex"], runtime_only=True, no_zotero=True)
            self.assertEqual(audit["summary"]["all_aligned"], True, audit)

        with tempfile.TemporaryDirectory(prefix="t-l3-foreign-and-collision-") as tmp:
            t = _targets(Path(tmp).resolve(), "foreign_plugin")
            foreign = b'{"name": "other-plugin", "version": "1.0.0"}\n'
            plugin = _seed(t.antigravity / "plugin.json", foreign, new_parent=True)
            with self.assertRaises(ValueError): _plan(t, "antigravity")
            with self.assertRaises(ValueError):
                deploy.uninstall_clients(REPO_ROOT, t, clients=["antigravity"])
            self.assertEqual(plugin.read_bytes(), foreign)
            content = b"# User Preexisting Custom Verification Notes\n"
            # 分别覆盖无清单、已有清单和生成计划后才出现同名文件的情况。
            for cli, options in (("codex", {}), ("dsh", {"runtime_only": False}), ("claude", {"runtime_only": False})):
                if cli == "dsh":
                    deploy.apply_plan(_plan(t, cli, runtime_only=True), sandbox=True)
                pending = _plan(t, cli, **options) if cli == "claude" else None
                path = _seed(getattr(t, cli) / "skills/cae-numerical/references/verification-baseline.md", content)
                with self.assertRaises(ValueError):
                    if cli == "claude":
                        deploy.apply_plan(pending, sandbox=True)
                    else:
                        _plan(t, cli, **options)
                self.assertEqual(path.read_bytes(), content)
                if cli == "codex":
                    result = deploy.uninstall_clients(REPO_ROOT, t, clients=[cli])
                    self.assertTrue(result["ok"])
                    self.assertTrue(path.is_file())
                    self.assertEqual(path.read_bytes(), content)
                    self.assertIn(str(path), result["preserved_user_files"])

        # Antigravity 的宿主配置只允许在显式卸载时清理遗留键。
        h10_case = scenarios["agy_official_default_enabled_no_host_config_mutation"]
        with tempfile.TemporaryDirectory(prefix="t-l3-agy-h10-") as tmp:
            t = _targets(Path(tmp).resolve(), ".gemini/config/plugins/user-guard")
            cfg, mcp = hosts = tuple(t.antigravity.parents[1] / name for name in ("config.json", "mcp_config.json"))
            with mock.patch.object(deploy.probe, "detect_zotero_mcp", return_value="demo-zotero"):
                deploy.apply_plan(_plan(t, "antigravity", no_zotero=False), sandbox=True)
            for path in hosts: self.assertFalse(path.exists())
            fixtures = {p: h10_case["preexisting_host_config_fixtures"][f"~/.gemini/config/{p.name}"].encode() for p in hosts}
            for path, raw in fixtures.items():
                path.write_bytes(raw)
                os.utime(path, (1_700_000_000, 1_700_000_000))
            mtimes = {p: p.stat().st_mtime_ns for p in hosts}
            def audit_host():
                return deploy.audit_upgrade(REPO_ROOT, t, clients=["antigravity"], runtime_only=True)["antigravity"]
            with mock.patch.object(deploy.probe, "detect_zotero_mcp", return_value="demo-zotero"):
                plan = _plan(t, "antigravity", runtime_only=True, no_zotero=False)
                self._assert_absent(plan.writes, hosts)
                deploy.apply_plan(plan, sandbox=True)
                audit = audit_host()
            for path, raw in fixtures.items(): self.assertEqual(path.read_bytes(), raw)
            for path, mtime in mtimes.items(): self.assertEqual(path.stat().st_mtime_ns, mtime)
            self.assertEqual(audit["legacy_host_config_keys"], [])
            _seed(cfg, json.dumps({"customUserFlag": True, "plugins": {"user-guard": {"enabled": True}, "other": {"enabled": True}}}))
            _seed(mcp, json.dumps({"mcpServers": {"user-local-mcp": {"command": "node"}, "user-guard": {"command": "old"}}}))
            self.assertEqual(len(audit_host()["legacy_host_config_keys"]), 2)
            self.assertIn("user-guard", _read_json(cfg)["plugins"])
            deploy.uninstall_clients(REPO_ROOT, t, clients=["antigravity"])
            self.assertFalse(t.antigravity.exists())
            self.assertEqual(_read_json(cfg), {"customUserFlag": True, "plugins": {"other": {"enabled": True}}})
            self.assertEqual(_read_json(mcp), {"mcpServers": {"user-local-mcp": {"command": "node"}}})

    def test_fixture_group3_4_5_rules_cards_selfcheck_and_plugin_manifest(self) -> None:
        hyg = self.attacks["global_rules_20_combo_hygiene"]
        platforms = (("windows", "C:/Users/demo user", "Python 3.14/python.exe"),
                     ("posix", "/home/demo user", ".local/bin/python3.14"))
        required = ("主会话专注现场核查、方案统筹、分片调度与原文件行号及退出码复核", "超 2 轮未收敛的调试循环",
                    "严禁主会话亲自反复试改代码或直读长日志挤占主窗口", "<= 40%", "<= 240 KiB", "<= 120 KiB", "<= 4,096 B")
        full_only = ("不得诉诸文献共识", "展开至底层数学定义并核查未验证前提")
        combo_count = 0
        for ro in (False, True):
            for plat, home, exe in platforms:
                targets = _targets(Path(home) / "sim_root", "agy/plugins/user-guard")
                plan = _plan(targets, *hyg["clients"], python_exe=f"{home}/{exe}", runtime_only=ro, target_platform=plat)
                if plat == "windows":
                    ext_plan = deploy.DeployPlan(writes={Path(r"\\?\C:\Users\demo\codex\AGENTS.md"): b"# test\n"})
                    with mock.patch.object(deploy.os, "name", "posix") if os.name == "nt" else contextlib.nullcontext():
                        for invalid in (plan, ext_plan):
                            with self.assertRaises(ValueError):
                                deploy.apply_plan(invalid, dry_run=False, sandbox=True)
                    if os.name != "nt":
                        self.assertFalse((Path.cwd() / "C:").exists())
                for cli in hyg["clients"]:
                    combo_count += 1
                    root, label = getattr(targets, cli), f"{cli}/{plat}/ro={ro}"
                    raw = plan.writes[root / {"antigravity": "rules/AGENTS.md", "claude": "CLAUDE.md"}.get(cli, "AGENTS.md")]
                    txt = raw.decode("utf-8")
                    for limit in (hyg["max_utf8_bytes"], hyg["target_refined_utf8_bytes"]):
                        self.assertLessEqual(len(raw), limit, f"{label}: {len(raw)} B > {limit} B")
                    self.assertNotIn("edit_file", txt, f"{label} 混入单端编辑工具名 edit_file")
                    for reason, tokens in (("串入禁用词", hyg["client_exclusive_tool_bleed_rules"][cli]),
                                           ("泄漏宿主路径", hyg["forbidden_host_path_patterns"])):
                        for token in tokens:
                            self.assertNotIn(token, txt, f"{label} {reason} {token}")
                    if ro:
                        for ref in hyg["runtime_only_forbidden_skill_refs"]:
                            self.assertNotIn(ref, txt, f"{cli}/{plat} runtime_only 残留 {ref}")
                    for phrase in (required if ro else full_only + required):
                        self.assertIn(phrase, txt)
                    files = {p.relative_to(root).as_posix(): b for p, b in plan.writes.items() if p.is_relative_to(root)}
                    for prefix in ("commands/", "skills/self-check/"):
                        self.assertFalse(any(rel.startswith(prefix) for rel in files), f"{label} 不应生成 {prefix}")
                    self.assertNotIn("skills/cae-interop/references/author-inquiry-checklist.md", files)
                    self._check_links(cli, files)
        self.assertEqual(combo_count, hyg["total_combinations"])
        self.assertFalse((REPO_ROOT / "template" / "commands").exists())
        self.assertTrue((REPO_ROOT / "docs" / "author-inquiry-checklist.md").is_file())

        cards_fx = self.attacks["readonly_agent_cards_security"]
        spec_path = REPO_ROOT / "template/_shared/agents_spec.json"
        agents = _read_json(spec_path)["agents"]
        self.assertEqual(set(agents), set(cards_fx["card_names"]))
        extensions = {"antigravity": "md", "codex": "toml", "claude": "md", "opencode": "md"}
        rendered = {}
        for cli, ext in extensions.items():
            fx = cards_fx[f"{cli}_all_4_cards"]
            rendered[cli] = render.render_agent_cards(spec_path, cli)
            for stem in fx["cards"]:
                txt = rendered[cli][f"{stem}.{ext}"]
                if cli == "antigravity":
                    self.assertIn("\ninheritMcp: false\n", txt, stem)
                    self._assert_absent(txt, fx["forbidden_tools"], stem)
                elif cli == "codex":
                    parsed = tomllib.loads(txt)
                    self.assertEqual(parsed["sandbox_mode"], fx["expected_sandbox_mode"])
                    self.assertNotIn("model", parsed, stem)
                    self._assert_absent(txt, fx["forbidden_hardcoded_models"], stem)
                elif cli == "claude":
                    self.assertIn(f"\nmaxTurns: {fx['expected_max_turns']}\n", txt, stem)
                    match = re.search(r"(?m)^disallowedTools:\s*(.+)$", txt)
                    self.assertIsNotNone(match, stem)
                    assert match is not None
                    items = {x.strip() for x in match.group(1).split(",") if x.strip()}
                    self.assertTrue(set(fx["required_disallowed_tools"]).issubset(items), stem)
                else:
                    spec, key = agents[stem]["opencode"], fx["required_permission_key"]
                    self.assertIn(key, spec)
                    self.assertIsInstance(spec[key], dict)
                    self._assert_absent(spec, fx["forbidden_deprecated_keys"])
                    self.assertIn("\npermission:\n", txt)
                    self._assert_absent(txt, ("\npermissions:", "- action:"))
                    for pat in fx["required_blocked_secret_patterns"]:
                        self.assertIn(pat, txt, f"{stem}: missing {pat}")
        self.assertIn("  skill: deny\n", rendered["opencode"]["readonly-clean.md"])
        mesh = cards_fx["all_cards_massive_mesh_gate"]
        clean = mesh["readonly_clean_domain_agnostic_gate"]
        for cli in mesh["clients"]:
            for stem in mesh["cards"]:
                txt = rendered[cli][f"{stem}.{extensions[cli]}"]
                for ext in mesh["required_massive_mesh_extensions_guard"]:
                    self.assertIn(ext, txt, f"{cli}/{stem} missing {ext}")
                if stem == clean["card"]:
                    for term in clean["forbidden_cfd_pde_discrete_operator_terms"]:
                        self.assertIsNone(re.search(rf"(?<![A-Za-z]){re.escape(term)}(?![A-Za-z])", txt), f"{cli}/{stem} leaked {term}")
        pj_fx = self.attacks["evolve_wsl_and_plugin_manifest_checks"]["plugin_json_allowed_keys_only"]
        pj_obj = _read_json(REPO_ROOT / pj_fx["target_path"])
        repo_ver = (REPO_ROOT / "VERSION").read_text(encoding="utf-8").strip()
        self.assertEqual(repo_ver, "8.0.1")
        self.assertEqual(pj_obj["version"], repo_ver)
        self.assertTrue(set(pj_obj.keys()).issubset(set(pj_fx["allowed_official_top_level_keys"])))
        self._assert_absent(pj_obj, (*pj_fx["forbidden_unofficial_keys"], *pj_fx["additional_forbidden_leak_keys"]))

    def _check_links(self, cli, files):
        for rel in (p for p in files if p.endswith(".md")):
            text = files[rel].decode("utf-8")
            self.assertNotIn("disable-model-invocation", text, f"{cli}/{rel}")
            in_fence = False
            for line in text.splitlines():
                if line.strip().startswith(("```", "~~~")):
                    in_fence = not in_fence
                elif not in_fence:
                    for match in charter_check._MD_INLINE_OR_CODE_RE.finditer(line):
                        tgt = match.group(1) or match.group(2)
                        if not tgt or tgt.startswith(("http://", "https://", "mailto:", "file://", "conversation://", "#")):
                            continue
                        parts = list(Path(rel).parent.parts)
                        for seg in tgt.split("#", 1)[0].split("/"):
                            if seg == "..":
                                self.assertTrue(parts, f"越界链接: {cli}/{rel} -> {tgt}")
                                parts.pop()
                            elif seg and seg != ".":
                                parts.append(seg)
                        self.assertIn("/".join(parts), files, f"断链: {cli}/{rel} -> {tgt}")

    def test_sandbox_detached_5skills_execution_uninstall_codex_opencode_and_rollback(self) -> None:
        self.assertNotIn("runtime_only", inspect.signature(deploy.uninstall_clients).parameters)
        with tempfile.TemporaryDirectory(prefix="t-l3-full-sandbox-") as tmp:
            base = Path(tmp).resolve()
            isolated_cwd = base / "detached_cwd"
            isolated_cwd.mkdir()
            t = _targets(base, "agy_cfg/plugins/user-guard")
            clients = deploy.ALL_CLIENTS
            # 卸载后逐个检查带 BOM、注释和 CRLF 的原文件。
            originals = {t.codex / "AGENTS.md": b"\xef\xbb\xbf# Personal Codex Rule\r\nKeep.\r\n",
                         t.codex / "config.toml": b"\xef\xbb\xbf[features] # keep comment\r\nother = true\r\n"}
            t.codex.mkdir(parents=True)
            for path, data in originals.items():
                path.write_bytes(data)
            local = t.codex / "skills/cae-harness/fleet_profile.local.json"
            _seed(local, '{"runtime_tunables":{"machine_tag":"lab-box"}}\n', new_parent=True)
            hooks = {"PostCompact": [{"hooks": [{"type": "command", "command": "python hooks/uguard_hook.py"}]}],
                     "Notification": [{"hooks": [{"type": "command", "command": "echo custom-claude-hook"}]}]}
            claude = {"env": {"ANTHROPIC_MODEL": "claude-sonnet-4-6"}, "hooks": hooks}
            settings = _seed(t.claude / "settings.json", json.dumps(claude), new_parent=True)
            pre_oc = {"share": "disabled", "experimental": {"subagent_depth": 1},
                      "plugins": ["-opencode.provider.openai-context-caps", "user-oc-plugin"], "mcp": {"local_srv": {"type": "local"}}}
            config = _seed(t.opencode / "opencode.json", json.dumps(pre_oc, indent=2) + "\n", new_parent=True)
            custom_cmd = _seed(t.opencode / "commands/review.md", "# User Custom Review\n", new_parent=True)
            with mock.patch.object(deploy.probe, "detect_zotero_mcp", return_value="demo-zotero"):
                res = deploy.apply_plan(_plan(t, *clients, no_zotero=False), sandbox=True)
            self.assertTrue(res["ok"])
            self.assertEqual(res["migrated"], 1)
            skills = t.codex / "skills"
            self.assertTrue((skills / "cae-interop/fleet_profile.local.json").is_file())
            self.assertFalse((t.codex / "hooks/_lib/handoff.py").exists())
            self.assertNotIn("PostCompact", _read_json(settings)["hooks"])
            env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME")}
            env.update(PYTHONDONTWRITEBYTECODE="1", PYTHONNOUSERSITE="1")
            for rel in ("cae-writing/SKILL.md", "cae-numerical/references/verification-baseline.md"):
                self.assertTrue((skills / rel).is_file())
            self.assertFalse((skills / "cae-numerical/scripts").exists())
            fixture = "tests/fixtures/l2/stream_and_r6_attacks.json"
            (skills / fixture).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(REPO_ROOT / fixture, skills / fixture)
            interop = skills / "cae-interop/scripts"
            runs = ((interop / "peer_agent.py", ["--help"], ""), (interop / "slice_budget.py", ["--self-test"], ""),
                    (interop / "r6_verify.py", ["--self-test"], ""), (skills / "cae-history/scripts/cae_history.py", ["--help"], ""),
                    (skills / "cae-axioms/scripts/cae_axioms.py", ["--help"], ""),
                    (t.codex / "hooks/uguard_hook.py", ["--client", "codex", "--event", "SessionStart"], "{}"))
            for script, args, stdin in runs:
                self.assertTrue(script.is_file(), f"缺少已部署脚本: {script}")
                proc = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", str(script), *args], cwd=isolated_cwd,
                                      env=env, input=stdin, capture_output=True, text=True, encoding="utf-8", timeout=30, check=False)
                self.assertEqual(proc.returncode, 0, f"{script.name} failed: {proc.stdout}\n{proc.stderr}")
            shutil.rmtree(skills / "tests")
            self.assertEqual(list(t.codex.rglob("__pycache__")), [])
            with mock.patch.object(deploy.probe, "detect_zotero_mcp", return_value="demo-zotero"):
                audit = deploy.audit_upgrade(REPO_ROOT, t, clients=list(clients), no_zotero=False)
                self.assertTrue(audit["summary"]["all_aligned"], audit)
                repeat = deploy.apply_plan(_plan(t, *clients, no_zotero=False), sandbox=True)
            self.assertEqual(repeat["written"], 0)
            deploy.uninstall_clients(REPO_ROOT, t, clients=list(clients))
            self.assertFalse(t.antigravity.exists())
            for path, data in originals.items(): self.assertEqual(path.read_bytes(), data)
            self.assertEqual(_read_json(config), pre_oc)
            self.assertEqual(custom_cmd.read_text(encoding="utf-8"), "# User Custom Review\n")
            self.assertFalse((t.opencode / "commands/grill-me.md").exists())

            fresh = _targets(base, prefix="fresh_")
            deploy.apply_plan(_plan(fresh, "codex", runtime_only=True), sandbox=True)
            self.assertTrue((fresh.codex / "config.toml").is_file())
            deploy.uninstall_clients(REPO_ROOT, fresh, clients=["codex"])
            self.assertFalse((fresh.codex / "config.toml").exists())
            self.assertFalse(fresh.codex.exists())
            race = _targets(base, prefix="race_")
            plan = _plan(race, "opencode", runtime_only=True)
            config = _seed(race.opencode / "opencode.json", '{"share":"manual"}\n')
            with self.assertRaises(ValueError): deploy.apply_plan(plan, sandbox=True)
            self.assertEqual(config.read_text(encoding="utf-8"), '{"share":"manual"}\n')

            existing_f = _seed(base / "rollback_existing.txt", b"original-bytes")
            new_f, fail_f = base / "rollback_sub/new.txt", base / "rollback_fail.txt"
            rb_plan = deploy.DeployPlan(writes={existing_f: b"mutated", new_f: b"created", fail_f: b"boom"})
            orig_write = deploy.core.atomic_write_bytes
            def _fail_on_third(path: Path, data: bytes, **kw: object) -> None:
                if path == fail_f:
                    raise OSError("simulated disk write failure")
                orig_write(path, data, **kw)  # type: ignore[arg-type]
            with mock.patch.object(deploy.core, "atomic_write_bytes", side_effect=_fail_on_third), self.assertRaises(OSError):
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
            with (mock.patch.object(install_mod.probe, "safe_which", return_value=r"C:\Windows\System32\wsl.exe"),
                  mock.patch.object(install_mod.subprocess, "run", return_value=fake_proc)):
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
        checklist, chk_bytes = "skills/cae-interop/references/author-inquiry-checklist.md", b"# Legacy Retired Checklist\n"
        chk_sha = hashlib.sha256(chk_bytes).hexdigest()
        ledger_chk = {c: {k: set(v) for k, v in m.items()} for c, m in real_ledger.items()}
        for cli in deploy.ALL_CLIENTS:
            self.assertGreaterEqual(len(real_ledger[cli].get(checklist, set())), 6)
            ledger_chk[cli].setdefault(checklist, set()).add(chk_sha)
        for mode in ("upgrade_no_manifest", "upgrade_with_manifest", "uninstall_no_manifest", "uninstall_with_manifest"):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory(prefix=f"t-l3-ret-{mode}-") as tmp:
                base = Path(tmp).resolve()
                t = _targets(base, "agy/plugins/user-guard")
                t_arg = deploy.ClientTargets(*(base / name for name in ("a2", "x2", "c2", "d2", "o2")))
                seeds = {t.opencode / "commands/peer-card.md": oc_pc.encode(), t.opencode / "commands/self-check.md": oc_sc.encode(),
                         t.opencode / checklist: chk_bytes, t.claude / "commands/peer-card.md": cl_pc.encode(),
                         t.claude / "commands/custom.md": b"# User Custom\n",
                         t.claude / "commands/self-check.md": oc_sc.replace("逐项执行", "按定制流程执行").encode(),
                         t_arg.opencode / "commands/peer-card.md": oc_pc.replace(" --card\n```", " --card --extra\n```").encode(),
                         t.antigravity / "skills/self-check/SKILL.md": agy_sc.encode(), t.antigravity / checklist: chk_bytes,
                         t.antigravity / render.AGY_OWNERSHIP_FILE: b'{"schema":1,"plugin":"user-guard"}\n'}
                for path, raw in seeds.items(): _seed(path, raw)
                if "with_manifest" in mode:
                    manifest = json.dumps({"schema": 1, "files": {checklist: chk_sha}})
                    for root in (t.opencode, t.claude, t.antigravity, t_arg.opencode):
                        (root / render.USER_GUARD_MANIFEST_FILE).write_text(manifest, encoding="utf-8")
                with mock.patch.object(deploy, "load_legacy_v7_ledger", return_value=ledger_chk):
                    cases = ((t, ["opencode", "claude", "antigravity"], {}), (t_arg, ["opencode"], {"runtime_only": True}))
                    for targets, clients, options in cases:
                        if mode.startswith("upgrade"):
                            deploy.apply_plan(_plan(targets, *clients, **options), sandbox=True)
                        else:
                            deploy.uninstall_clients(REPO_ROOT, targets, clients=clients)
                self.assertFalse((t.opencode / "commands").exists() or (t.opencode / checklist).exists())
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
        for key, value, expected in (("user-r1", {"limit": {"context": 65536}}, ["user-r1"]), ("apiKey", "env:CUSTOM_DS_KEY", "env:CUSTOM_DS_KEY")):
            user_v7 = json.loads(v7_raw)
            provider = user_v7["providers"]["deepseek"]
            dest = provider["models"] if key == "user-r1" else provider
            dest[key] = value
            u_raw = json.dumps(user_v7, ensure_ascii=False, indent=2) + "\n"
            s_txt, s_del = render.strip_opencode_config_with_ownership(u_raw, v7_own)
            for lbl, out_obj, del_flag in (("upgrade", json.loads(render.build_opencode_ownership(u_raw, v7_own)[0]), False), ("strip_own", json.loads(s_txt), s_del), ("strip_fb", json.loads(render.merge_opencode_config(u_raw, strip=True)), False)):
                self.assertFalse(del_flag, lbl)
                self.assertEqual(set(out_obj["providers"].keys()), {"deepseek"}, lbl)
                ds = out_obj["providers"]["deepseek"]
                self.assertTrue({"package", "baseURL", "env", "compatibility"} <= set(ds.keys()), lbl)
                self.assertEqual(list(ds["models"]) if key == "user-r1" else ds.get("apiKey"), expected, lbl)

    def test_install_ps1_utf8_bom_and_stdin_close_static_invariants(self) -> None:
        raw = (REPO_ROOT / "install.ps1").read_bytes()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"), "install.ps1 必须以 UTF-8 with BOM (0xEF 0xBB 0xBF) 保存")
        txt = raw.decode("utf-8-sig")
        for token in ("RedirectStandardInput = $true", ".StandardInput.Close()"):
            self.assertGreaterEqual(txt.count(token), 2)
        for name in ("Sort-UvPythonDirectories", "ConvertTo-NormalizedCliArgs"):
            self.assertIn(f"function {name}", txt)
        sh_raw = (REPO_ROOT / "install.sh").read_bytes()
        self.assertFalse(sh_raw.startswith(b"\xef\xbb\xbf"))
        self.assertNotIn(b"\r", sh_raw)

    def test_windows_powershell51_ast_helpers_and_long_paths(self) -> None:
        if os.name != "nt":
            self._platform_skip("仅在 Windows 宿主实跑 PowerShell 5.1 原生 AST 解析器与超长扩展路径测试")
        ps_exe = shutil.which("powershell.exe") or r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
        ps1_file = str(REPO_ROOT / "install.ps1")
        def uv_dirs(*versions):
            return [f"cpython-3.14.{v}-windows-x86_64-none" for v in versions]
        dirs = uv_dirs("0rc2", "0", "1b1", "1rc2", "1rc10", "1", "11")
        ps_check_script = ("$ErrorActionPreference = 'Stop'\n$tokens = $null; $errors = $null\n"
            f"$ast = [System.Management.Automation.Language.Parser]::ParseFile('{ps1_file}', [ref]$tokens, [ref]$errors)\n"
            "if ($errors.Count -gt 0) { throw ($errors | Out-String) }\n"
            "$fnDefs = $ast.FindAll({ param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] }, $false)\n"
            "foreach ($fn in $fnDefs) { Invoke-Expression $fn.Extent.Text }\n"
            "$normArgs = ConvertTo-NormalizedCliArgs @('--app', @('codex', 'claude'), '--dry-run')\n"
            "$sortedUv = Sort-UvPythonDirectories @(\n    '" + "',\n    '".join(dirs) + "'\n)\n"
            "@{ parse_errors = $errors.Count; norm_args = $normArgs; sorted_uv = $sortedUv } | ConvertTo-Json -Compress\n")
        proc = subprocess.run([ps_exe, "-NoProfile", "-NonInteractive", "-Command", ps_check_script], stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, encoding="utf-8", timeout=20, check=True)
        ps_res = json.loads(proc.stdout.strip())
        self.assertEqual(ps_res["parse_errors"], 0)
        self.assertEqual(ps_res["norm_args"], ["--app", "codex,claude", "--dry-run"])
        self.assertEqual(ps_res["sorted_uv"], uv_dirs("11", "1", "1rc10", "1rc2", "1b1", "0", "0rc2"))
        # 实测 >= 260 字符深层中文路径部署、对齐审计与精确卸载
        with tempfile.TemporaryDirectory(prefix="t-win-long-") as tmp:
            pad_base = Path(tmp).resolve() / ("深层中文超长路径边界验证_" * 14)
            long_t = _targets(pad_base)
            long_plan = _plan(long_t, "dsh", runtime_only=True)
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
