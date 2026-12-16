# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""L3 分层边界 AST 导入边界测试、动态代理卡片渲染与四端沙箱安装、迁移、清理及卸载全周期测试。"""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from runtime.l3_meta import deploy, render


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
    def test_strict_one_way_layer_dependencies_ast(self) -> None:
        rules: dict[str, set[str]] = {
            "l0_core": {"runtime.l0_core"},
            "l1_continuity": {"runtime.l0_core", "runtime.l1_continuity"},
            "history": {"runtime.l0_core", "runtime.history"},
            "l2_interop": {"runtime.l0_core", "runtime.l2_interop"},
            "axioms": {"runtime.l0_core", "runtime.axioms"},
            "l3_meta": {"runtime.l0_core", "runtime.l1_continuity", "runtime.history", "runtime.l2_interop", "runtime.l3_meta"},
        }
        for layer, allowed in rules.items():
            layer_dir = REPO_ROOT / "runtime" / layer
            self.assertTrue(layer_dir.is_dir(), f"缺少层目录: {layer_dir}")
            for py_file in sorted(layer_dir.glob("*.py")):
                imports = _imported_top_packages(py_file)
                for imp in imports:
                    self.assertFalse(imp == "isolated" or imp.startswith("isolated."), f"{py_file} 禁止导入 isolated: {imp}")
                    if imp == "runtime" or imp.startswith("runtime."):
                        parts = imp.split(".")
                        pkg = ".".join(parts[:2]) if len(parts) >= 2 else imp
                        self.assertIn(pkg, allowed, f"违反单向分层约束: {py_file.relative_to(REPO_ROOT)} 导入了 {imp}")

        # 入口 install.py 同样绝不导入 isolated
        for imp in _imported_top_packages(REPO_ROOT / "install.py"):
            self.assertFalse(imp == "isolated" or imp.startswith("isolated."), f"install.py 禁止导入 isolated: {imp}")

    def test_dynamic_agent_cards_and_no_pretooluse_hooks(self) -> None:
        spec = REPO_ROOT / "template" / "_shared" / "agents_spec.json"
        agy_cards = render.render_agent_cards(spec, "antigravity")
        self.assertNotIn("peer-agy.md", agy_cards)
        self.assertIn("peer-codex.md", agy_cards)
        self.assertIn("readonly-auditor.md", agy_cards)

        codex_cards = render.render_agent_cards(spec, "codex")
        self.assertNotIn("peer-codex.toml", codex_cards)
        for fname, text in codex_cards.items():
            parsed = tomllib.loads(text)
            self.assertEqual(parsed["name"], Path(fname).stem)

        # 验证三端 hooks.json 无 PreToolUse 且正斜杠引号规范；DSH 显式返回空对象
        self.assertEqual(render.render_hooks_json("dsh", r"C:\Python314\python.exe", Path("/tmp/demo")), {})
        for client in ("antigravity", "codex", "claude"):
            h = render.render_hooks_json(client, r"C:\Python314\python.exe", Path("/tmp/demo space"))
            blob = json.dumps(h, ensure_ascii=False)
            self.assertNotIn("PreToolUse", blob)
            if client == "antigravity":
                cmd = h["user-guard-lifecycle"]["SessionStart"][0]["command"]
            else:
                cmd = h["hooks"]["SessionStart"][0]["hooks"][0]["command"]
            self.assertTrue(cmd.startswith('"C:/Python314/python.exe" '), cmd)
            self.assertIn('"/tmp/demo space/hooks/uguard_hook.py"', cmd)

    def test_per_client_and_platform_render_matrix_isolation(self) -> None:
        for plat in ("windows", "posix"):
            py_sim = "C:/Users/demo user/Python 3.14/python.exe" if plat == "windows" else "/home/demo user/.local/bin/python3.14"
            base = Path("C:/Users/demo user/sim_root") if plat == "windows" else Path("/home/demo user/sim_root")
            targets = deploy.ClientTargets(
                antigravity=base / "agy" / "plugins" / "user-guard",
                codex=base / "codex",
                claude=base / "claude",
                dsh=base / "dsh",
            )
            plan = deploy.build_install_plan(
                REPO_ROOT,
                targets,
                clients=list(deploy.ALL_CLIENTS),
                python_exe=py_sim,
                no_zotero=True,
                target_platform=plat,
            )

            # 四端全局规则均严禁出现客户端斜杠命令列举；仅 Antigravity 保留 ask_question 工具提醒
            agy_rules = plan.writes[targets.antigravity / "rules/AGENTS.md"].decode("utf-8")
            codex_rules = plan.writes[targets.codex / "AGENTS.md"].decode("utf-8")
            claude_rules = plan.writes[targets.claude / "CLAUDE.md"].decode("utf-8")
            dsh_rules = plan.writes[targets.dsh / "AGENTS.md"].decode("utf-8")
            self.assertIn("ask_question", agy_rules)
            for all_r in (agy_rules, codex_rules, claude_rules, dsh_rules):
                for bad_slash in ("/swarm", "/boost", "/browser", "/teamwork", "/grill-me", "/plan", "/goal", "GOAL_CANCELLED"):
                    self.assertNotIn(bad_slash, all_r)
            for other in (codex_rules, claude_rules, dsh_rules):
                self.assertNotIn("ask_question", other)
                self.assertNotIn("run_workflow", other)
            for non_dsh in (agy_rules, codex_rules, claude_rules):
                self.assertNotIn("native_file_sandbox", non_dsh)
            self.assertNotIn("自动注入的历轮原话", dsh_rules)
            self.assertIn("无外部生命周期钩子", dsh_rules)

            # --runtime-only 模式下全局规则自动裁剪 cae-writing 与 cae-axioms 引用
            rt_plan = deploy.build_install_plan(
                REPO_ROOT,
                targets,
                clients=list(deploy.ALL_CLIENTS),
                python_exe=py_sim,
                runtime_only=True,
                no_zotero=True,
                target_platform=plat,
            )
            for c, rel_r in (("antigravity", "rules/AGENTS.md"), ("codex", "AGENTS.md"), ("claude", "CLAUDE.md"), ("dsh", "AGENTS.md")):
                rtxt = rt_plan.writes[getattr(targets, c) / rel_r].decode("utf-8")
                self.assertNotIn("cae-writing", rtxt)
                self.assertNotIn("cae-axioms", rtxt)

            # DSH 不分发 hooks 或 agents，且案例库一并随 cae-axioms 分发
            dsh_rels = {p.relative_to(targets.dsh).as_posix() for p in plan.writes if p.is_relative_to(targets.dsh)}
            self.assertIn("skills/cae-axioms/cases/cases.jsonl", dsh_rels)
            self.assertFalse(any(r == "hooks.json" or r.startswith(("hooks/", "agents/")) for r in dsh_rels))

            # 跨端技能示例不指向自身，且平台代码块与绑定命令一致
            codex_interop = plan.writes[targets.codex / "skills/cae-interop/SKILL.md"].decode("utf-8")
            dsh_interop = plan.writes[targets.dsh / "skills/cae-interop/SKILL.md"].decode("utf-8")
            self.assertIn("--target claude", codex_interop)
            self.assertNotIn("--target codex", codex_interop)
            self.assertIn("--target codex", dsh_interop)
            self.assertNotIn("--target dsh", dsh_interop)
            if plat == "windows":
                self.assertIn("```powershell", codex_interop)
                self.assertNotIn("```bash", codex_interop)
            else:
                self.assertIn("```bash", codex_interop)
                self.assertNotIn("```powershell", codex_interop)

    def test_sandbox_full_lifecycle_migration_and_preservation(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l3-sandbox-") as tmp:
            base = Path(tmp).resolve()
            targets = deploy.ClientTargets(
                antigravity=base / "agy" / "plugins" / "user-guard",
                codex=base / "codex",
                claude=base / "claude",
                dsh=base / "dsh",
            )

            # 预置：区段外自定义规则、旧版 cae-harness/fleet_profile.local.json、旧版 cae-axioms 遗留文件、Claude 供应商配置与旧 PreToolUse
            targets.codex.mkdir(parents=True)
            (targets.codex / "AGENTS.md").write_text("# My Custom Codex Rule\nKeep this.\n", encoding="utf-8")
            old_local = targets.codex / "skills" / "cae-harness" / "fleet_profile.local.json"
            old_local.parent.mkdir(parents=True)
            old_local.write_text('{"runtime_tunables":{"machine_tag":"mybox"}}\n', encoding="utf-8")
            legacy_axiom_gate = targets.codex / "skills" / "cae-axioms" / "scripts" / "axiom_gate.py"
            legacy_axiom_gate.parent.mkdir(parents=True)
            legacy_axiom_gate.write_text("# legacy gate\n", encoding="utf-8")
            legacy_axiom_lib = targets.codex / "skills" / "cae-axioms" / "scripts" / "_axiom_lib" / "old.py"
            legacy_axiom_lib.parent.mkdir(parents=True)
            legacy_axiom_lib.write_text("# legacy lib\n", encoding="utf-8")
            user_local_cases = targets.codex / "skills" / "cae-axioms" / "cases" / "cases.local.jsonl"
            user_local_cases.parent.mkdir(parents=True)
            user_local_cases.write_text('{"schema":1,"case_id":"CAE-L3-9001"}\n', encoding="utf-8")

            targets.claude.mkdir(parents=True)
            (targets.claude / "settings.json").write_text(
                json.dumps({
                    "env": {"ANTHROPIC_MODEL": "k3.1-pro[1m]"},
                    "hooks": {
                        "PreToolUse": [{"hooks": [{"type": "command", "command": "python status_guard.py"}]}],
                        "Notification": [{"hooks": [{"type": "command", "command": "echo user-custom referencing uguard_hook.py docs"}]}],
                    },
                }),
                encoding="utf-8",
            )

            # 1. 安装四端
            plan = deploy.build_install_plan(REPO_ROOT, targets, clients=list(deploy.ALL_CLIENTS), no_zotero=True)
            res = deploy.apply_plan(plan, dry_run=False, sandbox=True)
            self.assertTrue(res["ok"])
            self.assertEqual(res["migrated"], 1)

            # 验证迁移、旧版 cae-axioms 遗留清理、新版就位与无 PreToolUse
            new_local = targets.codex / "skills" / "cae-interop" / "fleet_profile.local.json"
            self.assertTrue(new_local.is_file())
            self.assertIn("mybox", new_local.read_text(encoding="utf-8"))
            self.assertFalse((targets.codex / "skills" / "cae-harness").exists())
            self.assertFalse(legacy_axiom_gate.exists())
            self.assertFalse(legacy_axiom_lib.parent.exists())
            self.assertTrue(user_local_cases.is_file(), "升级时严禁误删用户自建的 cases.local.jsonl")
            self.assertTrue((targets.codex / "skills" / "cae-axioms" / "scripts" / "cae_axioms.py").is_file())
            self.assertTrue((targets.codex / "skills" / "cae-axioms" / "lean" / "GeneratedLexicon.lean").is_file())
            self.assertIn("My Custom Codex Rule", (targets.codex / "AGENTS.md").read_text(encoding="utf-8"))

            claude_cfg = json.loads((targets.claude / "settings.json").read_text(encoding="utf-8"))
            self.assertEqual(claude_cfg["env"]["ANTHROPIC_MODEL"], "k3.1-pro[1m]")
            self.assertNotIn("PreToolUse", claude_cfg["hooks"])
            self.assertIn("Notification", claude_cfg["hooks"])

            # 2. 零写入、零 __pycache__ 一致性核对
            clean_env = {k: v for k, v in os.environ.items() if k != "PYTHONDONTWRITEBYTECODE"}
            audit_proc = subprocess.run(
                [
                    sys.executable, "-X", "utf8", str(REPO_ROOT / "install.py"), "--audit-upgrade",
                    "--target-dir", str(targets.antigravity),
                    "--codex-home", str(targets.codex),
                    "--claude-home", str(targets.claude),
                    "--dsh-home", str(targets.dsh),
                ],
                cwd=REPO_ROOT,
                env=clean_env,
                check=True,
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            audit = json.loads(audit_proc.stdout)
            self.assertTrue(audit["summary"]["all_aligned"], audit)
            self.assertEqual(list(REPO_ROOT.rglob("__pycache__")), [])

            # 3. 精确卸载：移除全部受管技能（含 cae-axioms），保留自定义规则、fleet_profile.local.json 与 cases.local.jsonl
            deploy.uninstall_clients(REPO_ROOT, targets, clients=list(deploy.ALL_CLIENTS), dry_run=False)
            self.assertFalse(targets.antigravity.exists())
            self.assertFalse((targets.codex / "skills" / "cae-axioms" / "SKILL.md").exists())
            self.assertTrue(user_local_cases.is_file(), "卸载时亦须保留用户自建的 cases.local.jsonl")
            self.assertTrue(new_local.is_file())
            self.assertIn("My Custom Codex Rule", (targets.codex / "AGENTS.md").read_text(encoding="utf-8"))
            self.assertNotIn("user-guard:managed:start", (targets.codex / "AGENTS.md").read_text(encoding="utf-8"))
            claude_after = json.loads((targets.claude / "settings.json").read_text(encoding="utf-8"))
            self.assertEqual(claude_after["env"]["ANTHROPIC_MODEL"], "k3.1-pro[1m]")
            self.assertIn("Notification", claude_after["hooks"])

            # 4. --runtime-only 仅安装运行域技能，跳过 cae-writing 与 cae-axioms
            rt_targets = deploy.ClientTargets(
                antigravity=base / "rt_agy",
                codex=base / "rt_codex",
                claude=base / "rt_claude",
                dsh=base / "rt_dsh",
            )
            rt_plan = deploy.build_install_plan(REPO_ROOT, rt_targets, clients=["dsh"], runtime_only=True, no_zotero=True)
            deploy.apply_plan(rt_plan, dry_run=False, sandbox=True)
            self.assertTrue((rt_targets.dsh / "skills" / "cae-interop" / "SKILL.md").is_file())
            self.assertTrue((rt_targets.dsh / "skills" / "cae-history" / "SKILL.md").is_file())
            self.assertFalse((rt_targets.dsh / "skills" / "cae-writing").exists())
            self.assertFalse((rt_targets.dsh / "skills" / "cae-axioms").exists())

    def test_agy_plugin_enabled_merge_and_wsl_cascade_boundaries(self) -> None:
        # 1. merge_agy_plugin_enabled: 首次补齐、幂等、尊重显式 false、remove_only 清理
        fresh = render.merge_agy_plugin_enabled(None)
        self.assertIsNotNone(fresh)
        self.assertEqual(json.loads(fresh)["plugins"]["user-guard"]["enabled"], True)

        self.assertIsNone(render.merge_agy_plugin_enabled(fresh))
        explicit_off = json.dumps({"plugins": {"user-guard": {"enabled": False}, "swarm": {"enabled": True}}})
        self.assertIsNone(render.merge_agy_plugin_enabled(explicit_off))

        removed = render.merge_agy_plugin_enabled(explicit_off, remove_only=True)
        self.assertIsNotNone(removed)
        parsed_rm = json.loads(removed)
        self.assertNotIn("user-guard", parsed_rm["plugins"])
        self.assertTrue(parsed_rm["plugins"]["swarm"]["enabled"])

        # 2. deploy 沙箱安装自动补齐 config.json 中的 user-guard.enabled，卸载时精确移除
        with tempfile.TemporaryDirectory(prefix="test-l3-agycfg-") as tmp:
            base = Path(tmp).resolve()
            cfg_dir = base / "gemini_cfg"
            targets = deploy.ClientTargets(
                antigravity=cfg_dir / "plugins" / "user-guard",
                codex=base / "codex",
                claude=base / "claude",
                dsh=base / "dsh",
            )
            cfg_dir.mkdir(parents=True)
            (cfg_dir / "config.json").write_text(json.dumps({"userSettings": {"themeMode": "DARK"}}), encoding="utf-8")

            plan = deploy.build_install_plan(REPO_ROOT, targets, clients=["antigravity"], no_zotero=True)
            deploy.apply_plan(plan, dry_run=False, sandbox=True)
            after_install = json.loads((cfg_dir / "config.json").read_text(encoding="utf-8"))
            self.assertTrue(after_install["plugins"]["user-guard"]["enabled"])
            self.assertEqual(after_install["userSettings"]["themeMode"], "DARK")

            # 二次计划中 config.json 不再产生重复写入
            plan2 = deploy.build_install_plan(REPO_ROOT, targets, clients=["antigravity"], no_zotero=True)
            self.assertNotIn(cfg_dir / "config.json", plan2.writes)

            deploy.uninstall_clients(REPO_ROOT, targets, clients=["antigravity"], dry_run=False)
            after_uninst = json.loads((cfg_dir / "config.json").read_text(encoding="utf-8"))
            self.assertNotIn("plugins", after_uninst)
            self.assertEqual(after_uninst["userSettings"]["themeMode"], "DARK")

        # 3. install.py Windows -> WSL 联动条件与参数转发（沙箱与 --local-only 均隔离不跨侧）
        import contextlib
        import io
        import install as inst_mod
        from unittest import mock

        ns_default = inst_mod._build_parser().parse_args(["--audit-upgrade", "--app", "codex"])
        ns_local = inst_mod._build_parser().parse_args(["--audit-upgrade", "--app", "codex", "--local-only"])
        with (
            mock.patch.object(inst_mod.os, "name", "nt"),
            mock.patch.object(inst_mod.shutil, "which", return_value="C:/Windows/System32/wsl.exe"),
        ):
            self.assertTrue(inst_mod._should_cascade_wsl(ns_default, sandbox=False))
            self.assertFalse(inst_mod._should_cascade_wsl(ns_default, sandbox=True))
            self.assertFalse(inst_mod._should_cascade_wsl(ns_local, sandbox=False))

        captured_cmds: list[list[str]] = []

        def _fake_run(cmd, *a, **kw):
            captured_cmds.append(list(cmd))
            if "--audit-upgrade" in cmd:
                out = json.dumps({"summary": {"all_aligned": True}})
            else:
                out = "[*] note\n" + json.dumps({"ok": True, "written": 0})
            return subprocess.CompletedProcess(cmd, 0, stdout=out, stderr="")

        with (
            mock.patch.object(inst_mod, "_should_cascade_wsl", side_effect=lambda a, *, sandbox: (not sandbox and not a.local_only)),
            mock.patch.object(inst_mod.subprocess, "run", side_effect=_fake_run),
            mock.patch.object(deploy, "audit_upgrade", side_effect=lambda *a, **kw: {"summary": {"evaluated_clients": ["codex"], "all_aligned": True}}),
            mock.patch.object(deploy, "build_install_plan", return_value=deploy.DeployPlan()),
            mock.patch.object(deploy, "apply_plan", return_value={"ok": True, "dry_run": True, "written": 0}),
            mock.patch.object(deploy, "uninstall_clients", return_value={"ok": True, "dry_run": True, "removed": 0}),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            rc_audit = inst_mod.main(["--audit-upgrade", "--app", "codex"])
            self.assertEqual(rc_audit, 0)
            rc_inst = inst_mod.main(["--app", "codex", "--dry-run", "--yes", "--runtime-only"])
            self.assertEqual(rc_inst, 0)
            rc_uninst = inst_mod.main(["--uninstall", "--app", "codex", "--dry-run", "--yes"])
            self.assertEqual(rc_uninst, 0)
            self.assertEqual(len(captured_cmds), 3)
            self.assertIn("--audit-upgrade", captured_cmds[0])
            self.assertIn("--local-only", captured_cmds[0])
            self.assertIn("--runtime-only", captured_cmds[1])
            self.assertIn("--skip-test", captured_cmds[1])
            self.assertIn("--uninstall", captured_cmds[2])

            captured_cmds.clear()
            self.assertEqual(inst_mod.main(["--audit-upgrade", "--app", "codex", "--local-only"]), 0)
            self.assertEqual(inst_mod.main(["--audit-upgrade", "--app", "codex", "--codex-home", str(REPO_ROOT / "tmp_sb")]), 0)
            self.assertEqual(captured_cmds, [])

    def test_antigravity_uninstall_preserves_custom_rules_and_toml_escapes(self) -> None:
        # 1. render._toml_str 正确转义回车与制表符且可通过 tomllib 解析
        escaped = render._toml_str("第一行\r\n第二行\t缩进\"引号\"")
        parsed = tomllib.loads(f"v = {escaped}\n")
        self.assertEqual(parsed["v"], "第一行\r\n第二行\t缩进\"引号\"")

        # 2. Antigravity 卸载保留受管区段外的用户自定义规则；无自定义内容时清空文件
        with tempfile.TemporaryDirectory(prefix="test-l3-agy-uninst-") as tmp:
            root = Path(tmp).resolve()
            targets = deploy.ClientTargets(
                antigravity=root / ".gemini" / "config" / "plugins" / "user-guard",
                codex=root / ".codex",
                claude=root / ".claude",
                dsh=root / ".dsh",
            )
            plan = deploy.build_install_plan(REPO_ROOT, targets, clients=["antigravity"], no_zotero=True)
            res = deploy.apply_plan(plan, dry_run=False, sandbox=True)
            self.assertTrue(res["ok"])

            rules_file = targets.antigravity / "rules" / "AGENTS.md"
            self.assertTrue(rules_file.is_file())
            custom_note = "\n# 本机自定义补充规则\n- 仅保留在受管区段之外。\n"
            rules_file.write_text(rules_file.read_text(encoding="utf-8") + custom_note, encoding="utf-8")

            uninst = deploy.uninstall_clients(REPO_ROOT, targets, clients=["antigravity"], dry_run=False)
            self.assertTrue(uninst["ok"])
            self.assertTrue(rules_file.is_file())
            remaining = rules_file.read_text(encoding="utf-8")
            self.assertIn("本机自定义补充规则", remaining)
            self.assertNotIn(render.MANAGED_START, remaining)


if __name__ == "__main__":
    unittest.main()
