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
            legacy_catalog = targets.codex / "skills" / "cae-harness" / "scripts" / "_harness" / "catalog.py"
            legacy_catalog.parent.mkdir(parents=True)
            legacy_catalog.write_text("# V6.0.x legacy catalog\n", encoding="utf-8")
            legacy_axiom_gate = targets.codex / "skills" / "cae-axioms" / "scripts" / "axiom_gate.py"
            legacy_axiom_gate.parent.mkdir(parents=True)
            legacy_axiom_gate.write_text("# legacy gate\n", encoding="utf-8")
            legacy_axiom_lib = targets.codex / "skills" / "cae-axioms" / "scripts" / "_axiom_lib" / "case.py"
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
            self.assertFalse(legacy_catalog.exists())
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
                    sys.executable, "-X", "utf8", str(REPO_ROOT / "install.py"), "--audit-upgrade", "--no-zotero",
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

            # 预演同样要求每个选定客户端指定独立自定义目录
            partial_out = io.StringIO()
            with contextlib.redirect_stdout(partial_out):
                rc_partial = inst_mod.main(
                    ["--app", "all", "--target-dir", str(REPO_ROOT / "tmp_sb"), "--dry-run"]
                )
            self.assertEqual(rc_partial, 1)
            self.assertIn("自定义安装目录时，须为每个选定客户端指定目录", partial_out.getvalue())

            # WSL 联动失败且本地回滚未能全部恢复时，仍输出备份位置与回滚错误
            class _PartialUndo:
                def rollback(self) -> None:
                    raise RuntimeError("部分文件无法自动恢复，请按备份清单核对: ['demo']")

            wsl_results = [
                subprocess.CompletedProcess(["wsl"], 0, stdout=json.dumps({"ok": True}), stderr=""),
                subprocess.CompletedProcess(["wsl"], 1, stdout="", stderr="sync failed"),
            ]
            rollback_out = io.StringIO()
            with (
                mock.patch.object(inst_mod, "_should_cascade_wsl", return_value=True),
                mock.patch.object(inst_mod.subprocess, "run", side_effect=wsl_results),
                mock.patch.object(deploy, "build_install_plan", return_value=deploy.DeployPlan()),
                mock.patch.object(
                    deploy,
                    "apply_plan",
                    return_value={"ok": True, "dry_run": False, "written": 1, "backup_dir": "C:/bk/demo"},
                ),
                mock.patch.object(deploy, "ChangeSet", return_value=_PartialUndo()),
                contextlib.redirect_stdout(rollback_out),
            ):
                rc_rollback = inst_mod.main(["--app", "codex", "--yes", "--skip-test"])
            self.assertEqual(rc_rollback, 1)
            rollback_payload = json.loads(rollback_out.getvalue())
            self.assertFalse(rollback_payload["ok"])
            self.assertEqual(rollback_payload["backup_dir"], "C:/bk/demo")
            self.assertFalse(rollback_payload["local_rolled_back"])
            self.assertIn("无法自动恢复", rollback_payload["rollback_error"])
            self.assertFalse(rollback_payload["wsl_sync"]["ok"])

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


    def test_rules_toml_and_mixed_hooks_roundtrip(self) -> None:
        block = f"{render.MANAGED_START}\n受管正文\n{render.MANAGED_END}\n"
        for text in ("  前言  \r\n\r\n  后记  ", "\ufeff# 原文\n\n末行", "  \n", "\ufeff\r\n"):
            merged = render.merge_managed_fence(text, block)
            self.assertEqual(render.merge_managed_fence(merged, block), merged)
            self.assertEqual(render.strip_managed_fence(merged), text)
        for broken in (render.MANAGED_START, render.MANAGED_END, block + block,
                       render.MANAGED_END + "\n" + render.MANAGED_START):
            with self.assertRaises(ValueError):
                render.merge_managed_fence(broken, block)
            with self.assertRaises(ValueError):
                render.strip_managed_fence(broken)

        for original in (
            "[features] # 私有设置\nother=true\n", '["features"] # 引号\nother=true\n',
            "features.other = true\n", "features = {other=true}\n",
            "[other]\ncodex_hooks=false\n", "features.codex_hooks=false\n",
            '[mcp_servers.zotero] # 用户设置\ncommand="personal"\n',
            'mcp_servers = {other = {command="x"}}\n',
            'mcp_servers = {}\n',
            'mcp_servers.other = {command="x"}\n',
            '[mcp_servers]\nother = {command="x"}\n',
            'note = """\n[features]\n"""\n',
        ):
            parsed = tomllib.loads(original)
            merged = render.merge_codex_config_toml(original, zotero_exe="test")
            expected = parsed.setdefault("features", {}).setdefault("codex_hooks", True)
            result = tomllib.loads(merged)
            self.assertEqual(result["features"]["codex_hooks"], expected)
            self.assertEqual(result["features"], parsed["features"])
            self.assertEqual(result["mcp_servers"]["zotero"]["command"], "personal" if "personal" in original else "test")
            self.assertEqual(
                {k: v for k, v in result["mcp_servers"].items() if k != "zotero"},
                {k: v for k, v in parsed.get("mcp_servers", {}).items() if k != "zotero"},
            )
            self.assertEqual(render.merge_codex_config_toml(merged, zotero_exe="test"), merged)
            if "note" in parsed:
                self.assertEqual(result["note"], parsed["note"])
        with self.assertRaises(tomllib.TOMLDecodeError):
            render.merge_codex_config_toml("[features")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            clients = list(deploy.ALL_CLIENTS)
            targets = deploy.ClientTargets(*(root / name for name in clients))
            private = {"type": "command", "command": "python personal/uguard_hook.py"}
            personal = {"matcher": "*", "hooks": [private]}
            for name in ("codex", "claude"):
                home = getattr(targets, name)
                home.mkdir()
                target = home / ("hooks.json" if name == "codex" else "settings.json")
                target.write_text(json.dumps({"extra": "personal", "hooks": {"Stop": [
                    {"matcher": "*", "hooks": [private, {"type": "command", "command": "python hooks/uguard_hook.py"}]}
                ]}}), encoding="utf-8")
            before = b"\xef\xbb\xbf  # Personal\r\n\r\nKeep.  "
            (targets.codex / "AGENTS.md").write_bytes(before)
            config = targets.codex / "config.toml"
            config.write_bytes(b"\xef\xbb\xbf[features] # comment\r\nother = true\r\n")
            settings = targets.claude / "settings.json"
            settings.write_bytes(b"\xef\xbb\xbf" + settings.read_bytes() + b"\r\n")
            for idx in range(2):
                plan = deploy.build_install_plan(REPO_ROOT, targets, clients=clients, no_zotero=True)
                applied = deploy.apply_plan(plan, sandbox=True)
                self.assertEqual(config.read_bytes(), b"\xef\xbb\xbf[features] # comment\r\ncodex_hooks = true\r\nother = true\r\n")
                self.assertTrue(settings.read_bytes().startswith(b"\xef\xbb\xbf"))
                self.assertNotIn(b"\n", settings.read_bytes().replace(b"\r\n", b""))
                if idx:
                    self.assertEqual(applied["written"], 0)
                for path in (targets.codex / "hooks.json", targets.claude / "settings.json"):
                    current = json.loads(path.read_bytes())
                    self.assertEqual(current["hooks"]["Stop"][0], personal)
                    self.assertEqual(len(current["hooks"]["Stop"]), 2)
            deploy.uninstall_clients(REPO_ROOT, targets, clients=clients)
            for path in (targets.codex / "hooks.json", targets.claude / "settings.json"):
                self.assertEqual(json.loads(path.read_bytes()), {"extra": "personal", "hooks": {"Stop": [personal]}})
            self.assertEqual((targets.codex / "AGENTS.md").read_bytes(), before)
            self.assertTrue(settings.read_bytes().startswith(b"\xef\xbb\xbf"))
            self.assertNotIn(b"\n", settings.read_bytes().replace(b"\r\n", b""))

    def test_audit_and_dry_run_report_empty_legacy_directories(self) -> None:
        import contextlib
        import io
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            targets = deploy.ClientTargets(*(root / name for name in deploy.ALL_CLIENTS))
            legacy_dir = targets.codex / "skills" / "cae-harness"
            legacy_dir.mkdir(parents=True)
            plan = deploy.build_install_plan(REPO_ROOT, targets, clients=["codex"], no_zotero=True)
            self.assertIn(legacy_dir, plan.retire_dirs)
            report = deploy.audit_upgrade(REPO_ROOT, targets, clients=["codex"], no_zotero=True)
            self.assertIn(str(legacy_dir), report["codex"]["legacy_files"])
            self.assertFalse(report["summary"]["all_aligned"])
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                deploy.apply_plan(plan, dry_run=True, sandbox=True)
            self.assertIn(f"[Dry-Run RETIRE DIR] {legacy_dir}", out.getvalue().splitlines())

    def test_runtime_only_audit_full_scan_and_private_files(self) -> None:
        from runtime.l3_meta import evolve
        from unittest import mock
        for runtime_only in (False, True):
            with self.subTest(runtime_only=runtime_only), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp).resolve()
                clients = list(deploy.ALL_CLIENTS)
                targets = deploy.ClientTargets(*(root / name for name in clients))
                extra_files = (
                    targets.claude / "skills/cae-history/scripts/personal.py",
                    targets.codex / "skills/cae-axioms/scripts/_axiom_lib/old.py",
                    targets.codex / "skills/cae-axioms/scripts/_axiom_lib/notes.local.txt",
                    targets.codex / "skills/cae-interop/extra.local.yaml",
                    targets.dsh / "skills/fleet-evolve/work.txt",
                    targets.antigravity / "hooks/_lib/local_module.py",
                )
                for p in extra_files:
                    p.parent.mkdir(parents=True, exist_ok=True)
                    p.write_bytes(b"custom")
                opts = dict(clients=clients, runtime_only=runtime_only, no_zotero=True)
                plan = deploy.build_install_plan(REPO_ROOT, targets, **opts)
                deploy.apply_plan(plan, sandbox=True)
                before = {p: p.stat().st_mtime_ns for p in root.rglob("*")}
                check = deploy.audit_upgrade(REPO_ROOT, targets, **opts)
                self.assertTrue(check["summary"]["all_aligned"], check)
                self.assertEqual(check["summary"]["runtime_only"], runtime_only)
                with mock.patch.object(evolve.catalog, "discover_fleet", return_value={
                    "python": "3.14", "clients": {n: {} for n in ("agy", "claude", "codex", "dsh")}
                }):
                    scan = evolve.full_scan(REPO_ROOT, targets, app="codex", local_only=True, offline=True,
                                            runtime_only=runtime_only, no_zotero=opts['no_zotero'], probe_cli_help=False)
                self.assertTrue(scan["summary"]["local_upgrade_aligned"])
                self.assertEqual(scan["upgrade_audit"]["summary"]["evaluated_clients"], ["codex"])
                self.assertEqual(before, {p: p.stat().st_mtime_ns for p in root.rglob("*")})
                if runtime_only:
                    self.assertFalse(deploy.audit_upgrade(REPO_ROOT, targets, no_zotero=True)["summary"]["all_aligned"])
                deploy.uninstall_clients(REPO_ROOT, targets, clients=clients, runtime_only=runtime_only)
                for p in extra_files:
                    self.assertEqual(p.read_bytes(), b"custom")

    def test_preflight_rollback_and_backup_manifest(self) -> None:
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            targets = deploy.ClientTargets(*(root / name for name in deploy.ALL_CLIENTS))
            targets.dsh.mkdir()
            invalid = targets.dsh / "AGENTS.md"
            invalid.write_text(render.MANAGED_END, encoding="utf-8")
            for dry in (True, False):
                with self.assertRaises(ValueError):
                    deploy.build_install_plan(REPO_ROOT, targets, clients=["codex", "dsh"], no_zotero=True)
                self.assertFalse(targets.codex.exists())
                targets.codex.mkdir()
                marker = targets.codex / "hooks.json"
                marker.write_bytes(b"{}")
                with self.assertRaises(ValueError):
                    deploy.uninstall_clients(REPO_ROOT, targets, clients=["codex", "dsh"], dry_run=dry)
                self.assertEqual(marker.read_bytes(), b"{}")
                marker.unlink()
                targets.codex.rmdir()
            invalid.write_bytes(b"original")
            new = root / "nested/test"
            later = root / "will-fail"
            plan = deploy.DeployPlan(writes={invalid: b"updated", new: b"created", later: b"unreachable"})
            writer = deploy.core.atomic_write_bytes

            def fail_once(path, data, **kwargs):
                if path == later:
                    raise OSError("模拟后续文件写入失败")
                return writer(path, data, **kwargs)

            with mock.patch.object(deploy.core, "atomic_write_bytes", side_effect=fail_once):
                with self.assertRaises(OSError):
                    deploy.apply_plan(plan, sandbox=True)
            self.assertEqual(invalid.read_bytes(), b"original")
            self.assertFalse(new.parent.exists())
            self.assertFalse(later.exists())
            with mock.patch.object(deploy, "_backup_root", return_value=root / "backup"):
                res = deploy.apply_plan(plan, sandbox=True)
            backup = Path(res["backup_dir"])
            manifest = json.loads((backup / "manifest.json").read_bytes())
            self.assertEqual((backup / manifest[0]["original"]).read_bytes(), b"original")
            self.assertIsNone(manifest[1]["original"])

    def test_shared_configuration_validation_and_legacy_hook_preservation(self) -> None:
        self.assertIsNone(render.merge_agy_zotero_mcp('{"mcpServers":{"zotero":{}}}', "test"))
        for config in ('{"plugins":[]}', '{"plugins":{"user-guard":1}}',
                       '{"plugins":{"user-guard":{"enabled":"no"}}}', '{"a":1,"a":2}', '{"v":NaN}'):
            with self.assertRaises(ValueError):
                render.merge_agy_plugin_enabled(config)
        with self.assertRaises(ValueError):
            render.merge_settings_hooks('{"hooks":{"Stop":[]},"hooks":{}}', {})
        for blank in ("", "  \n"):
            merged = render.merge_settings_hooks(blank, {"hooks": {"Stop": [{"hooks": []}]}})
            self.assertEqual(json.loads(merged), {"hooks": {"Stop": [{"hooks": []}]}})
            self.assertIn("mcpServers", json.loads(render.merge_agy_zotero_mcp(blank, "test")))
            self.assertTrue(json.loads(render.merge_agy_plugin_enabled(blank))["plugins"]["user-guard"]["enabled"])
        keep = {"plugins": {"user-guard": {"other": 1}}}
        enabled = render.merge_agy_plugin_enabled(json.dumps(keep))
        self.assertEqual(json.loads(render.merge_agy_plugin_enabled(enabled, remove_only=True)), keep)
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            targets = deploy.ClientTargets(*(base / name for name in deploy.ALL_CLIENTS))
            targets.claude.mkdir()
            legacy = targets.claude / "hooks.json"
            user = {"type": "command", "command": "python my_custom.py"}
            group = {"hooks": {"Stop": [{"matcher": ".*", "hooks": [user, {"command": "python status_guard.py"}]}]}}
            legacy.write_text(json.dumps(group), encoding="utf-8")
            plan = deploy.build_install_plan(REPO_ROOT, targets, clients=["claude"], no_zotero=True)
            deploy.apply_plan(plan, sandbox=True)
            group["hooks"]["Stop"][0]["hooks"] = [user]
            self.assertEqual(json.loads(legacy.read_bytes()), group)
            deploy.uninstall_clients(REPO_ROOT, targets, clients=["claude"])
            self.assertEqual(json.loads(legacy.read_bytes()), group)

    def test_zotero_optional_components_follow_same_mode(self) -> None:
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(deploy.probe, "detect_zotero_mcp", return_value="demo-zotero"):
            base = Path(tmp).resolve()
            targets = deploy.ClientTargets(base / "agy/plugins/user-guard", base / "codex", base / "claude", base / "dsh")
            clients = ["codex", "antigravity"]
            without = deploy.build_install_plan(REPO_ROOT, targets, clients=clients, no_zotero=True)
            deploy.apply_plan(without, sandbox=True)
            self.assertTrue(deploy.audit_upgrade(REPO_ROOT, targets, clients=clients, no_zotero=True)["summary"]["all_aligned"])
            default = deploy.audit_upgrade(REPO_ROOT, targets, clients=clients, no_zotero=False)
            from runtime.l3_meta import evolve
            with mock.patch.object(evolve.catalog, "discover_fleet", return_value={
                "python": "3.14", "clients": {n: {} for n in ("agy", "claude", "codex", "dsh")}
            }):
                report = evolve.full_scan(REPO_ROOT, targets, app="codex", local_only=True, offline=True, probe_cli_help=False)
                self.assertFalse(report["summary"]["local_upgrade_aligned"])
                self.assertIn(str(targets.codex / "config.toml"), report["upgrade_audit"]["codex"]["drift_files"])
            self.assertFalse(default["summary"]["all_aligned"])
            self.assertIn(str(base / "agy/mcp_config.json"), default["antigravity"]["missing_files"])
            self.assertIn(str(targets.codex / "config.toml"), default["codex"]["drift_files"])
            with_mcp = deploy.build_install_plan(REPO_ROOT, targets, clients=clients, no_zotero=False)
            deploy.apply_plan(with_mcp, sandbox=True)
            self.assertTrue(deploy.audit_upgrade(REPO_ROOT, targets, clients=clients, no_zotero=False)["summary"]["all_aligned"])

    def test_cascade_modes_and_noninteractive_safety(self) -> None:
        import contextlib
        import io
        import install
        from unittest import mock
        with (mock.patch.object(install, "_should_cascade_wsl", return_value=True),
              mock.patch.object(install, "_run_wsl_cascade", return_value={"ok": True}) as peer,
              mock.patch.object(deploy, "audit_upgrade", return_value={"summary": {"all_aligned": True}}),
              mock.patch.object(install.sys, "stdin", io.StringIO()), contextlib.redirect_stdout(io.StringIO())):
            args = ["--app", "codex", "--runtime-only", "--no-zotero"]
            self.assertEqual(install.main(["--audit-upgrade", *args]), 0)
            self.assertIn("--runtime-only", peer.call_args.args[0])
            self.assertIn("--no-zotero", peer.call_args.args[0])
            for flags in ([], ["--uninstall"], ["--check"], ["--offline"]):
                self.assertNotEqual(install.main(flags), 0)
            self.assertEqual(peer.call_count, 1)
            with tempfile.TemporaryDirectory() as tmp:
                target = Path(tmp).resolve() / "file"
                target.write_bytes(b"original")
                plan = deploy.DeployPlan(writes={target: b"change"})
                peer.side_effect = [{"ok": True}, {"ok": False}]
                with (mock.patch.object(deploy, "build_install_plan", return_value=plan),
                      mock.patch.object(deploy, "_backup_root", return_value=target.parent / "backups")):
                    self.assertNotEqual(install.main([*args, "--yes", "--skip-test"]), 0)
                self.assertEqual(target.read_bytes(), b"original")

    def test_v631_toml_str_escapes_backspace_and_formfeed(self) -> None:
        raw = "a\bb\fc\td\ne\\f\"g"
        escaped = render._toml_str(raw)
        self.assertIn(r"\b", escaped)
        self.assertIn(r"\f", escaped)
        parsed = render.tomllib.loads(f"v = {escaped}\n")
        self.assertEqual(parsed["v"], raw)


if __name__ == "__main__":
    unittest.main()
