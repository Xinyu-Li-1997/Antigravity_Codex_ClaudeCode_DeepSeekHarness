# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""L3 分层边界 AST 导入边界测试、动态代理卡片渲染与五端沙箱安装、迁移、清理及卸载全周期测试。"""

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

from runtime.l3_meta import charter_check, deploy, probe, render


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
        for layer, allowed in rules.items():
            layer_dir = REPO_ROOT / "runtime" / layer
            self.assertTrue(layer_dir.is_dir(), f"缺少层目录: {layer_dir}")
            for py_file in sorted(layer_dir.rglob("*.py")):
                if "__pycache__" in py_file.parts:
                    continue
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
        expected_ro_stems = {"readonly-auditor", "readonly-collaborator", "readonly-reader", "readonly-clean"}

        agy_cards = render.render_agent_cards(spec, "antigravity")
        self.assertEqual(set(agy_cards), {f"{s}.md" for s in expected_ro_stems})
        self.assertFalse(any(k.startswith("peer-") for k in agy_cards), agy_cards.keys())
        for cname, ctxt in agy_cards.items():
            self.assertNotIn('"finish"', ctxt, cname)
            self.assertIn("subagent: true\n", ctxt, cname)
            self.assertIn("mainAgent: false\n", ctxt, cname)
        self.assertIn("inheritCustomizations: false\n", agy_cards["readonly-clean.md"])
        self.assertIn("inheritMcp: false\n", agy_cards["readonly-clean.md"])
        self.assertIn('tools: ["read_file", "send_message", "update_focus"]\n', agy_cards["readonly-clean.md"])

        codex_cards = render.render_agent_cards(spec, "codex")
        self.assertEqual(set(codex_cards), {f"{s}.toml" for s in expected_ro_stems})
        for fname, text in codex_cards.items():
            parsed = tomllib.loads(text)
            self.assertEqual(parsed["name"], Path(fname).stem)
            self.assertEqual(parsed["sandbox_mode"], "read-only")

        claude_cards = render.render_agent_cards(spec, "claude")
        self.assertEqual(set(claude_cards), {f"{s}.md" for s in expected_ro_stems})
        self.assertIn("permissionMode: dontAsk\n", claude_cards["readonly-clean.md"])
        self.assertIn("disallowedTools: Write, Edit, MultiEdit, NotebookEdit, Bash\n", claude_cards["readonly-clean.md"])

        oc_cards = render.render_agent_cards(spec, "opencode")
        self.assertEqual(set(oc_cards), {f"{s}.md" for s in expected_ro_stems})
        self.assertIn("mode: all\n", oc_cards["readonly-auditor.md"])
        self.assertIn('  - action: "*"\n    resource: "*"\n    effect: deny\n', oc_cards["readonly-auditor.md"])
        self.assertIn('  - action: read\n    resource: "*.env"\n    effect: deny\n', oc_cards["readonly-auditor.md"])
        self.assertIn("- action: edit\n", oc_cards["readonly-auditor.md"])
        self.assertIn("mode: subagent\n", oc_cards["readonly-collaborator.md"])
        self.assertIn('  - action: "*"\n    resource: "*"\n    effect: deny\n', oc_cards["readonly-collaborator.md"])
        self.assertIn("mode: all\n", oc_cards["readonly-clean.md"])
        self.assertIn("hidden: true\n", oc_cards["readonly-clean.md"])
        self.assertIn('  - action: "*"\n    resource: "*"\n    effect: deny\n', oc_cards["readonly-clean.md"])
        self.assertIn('  - action: read\n    resource: "*.env"\n    effect: deny\n', oc_cards["readonly-clean.md"])
        self.assertIn('  - action: skill\n    resource: "*"\n    effect: deny\n', oc_cards["readonly-clean.md"])

        spec_raw = json.loads(spec.read_text(encoding="utf-8-sig"))
        self.assertEqual(set(spec_raw["agents"]), expected_ro_stems)
        for aname, acfg in spec_raw["agents"].items():
            self.assertNotIn("finish", acfg["antigravity"]["tools"], aname)

        cmd_dir = REPO_ROOT / "template" / "commands"
        oc_cmds = render.render_command_templates(cmd_dir, "opencode")
        claude_cmds = render.render_command_templates(cmd_dir, "claude")
        self.assertEqual(set(oc_cmds), set(render.MANAGED_COMMAND_FILES))
        self.assertEqual(set(claude_cmds), set(render.MANAGED_COMMAND_FILES))
        self.assertIn("self-check.md", oc_cmds)
        self.assertIn("agent: plan\n", oc_cmds["self-check.md"])
        self.assertIn("subagent: false\n", oc_cmds["self-check.md"])
        self.assertIn("agent: readonly-clean\n", oc_cmds["clean-review.md"])
        self.assertIn("subagent: true\n", oc_cmds["clean-review.md"])
        self.assertNotIn("agent: readonly-clean", claude_cmds["clean-review.md"])
        self.assertIn("--card", oc_cmds["peer-card.md"])
        self.assertEqual(render.render_command_templates(cmd_dir, "codex"), {})

        # 验证三端 hooks.json 无 PreToolUse；AGY 采用相对路径 ./hooks/uguard_hook.py，DSH 与 OpenCode 显式返回空对象
        self.assertEqual(render.render_hooks_json("dsh", r"C:\Python314\python.exe", Path("/tmp/demo")), {})
        self.assertEqual(render.render_hooks_json("opencode", r"C:\Python314\python.exe", Path("/tmp/demo")), {})
        for client in ("antigravity", "codex", "claude"):
            h = render.render_hooks_json(client, r"C:\Python314\python.exe", Path("/tmp/demo space"))
            blob = json.dumps(h, ensure_ascii=False)
            self.assertNotIn("PreToolUse", blob)
            if client == "antigravity":
                cmd = h["user-guard-lifecycle"]["SessionStart"][0]["command"]
                self.assertTrue(cmd.startswith('"C:/Python314/python.exe" '), cmd)
                self.assertIn(" ./hooks/uguard_hook.py ", cmd)
                self.assertNotIn("/tmp/demo space", cmd)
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
                opencode=base / "opencode",
            )
            plan = deploy.build_install_plan(
                REPO_ROOT,
                targets,
                clients=list(deploy.ALL_CLIENTS),
                python_exe=py_sim,
                no_zotero=True,
                target_platform=plat,
            )

            # 五端全局规则均严禁出现客户端斜杠命令列举；各端专属能力提示互不混入
            agy_rules = plan.writes[targets.antigravity / "rules/AGENTS.md"].decode("utf-8")
            codex_rules = plan.writes[targets.codex / "AGENTS.md"].decode("utf-8")
            claude_rules = plan.writes[targets.claude / "CLAUDE.md"].decode("utf-8")
            dsh_rules = plan.writes[targets.dsh / "AGENTS.md"].decode("utf-8")
            oc_rules = plan.writes[targets.opencode / "AGENTS.md"].decode("utf-8")
            self.assertIn("ask_question", agy_rules)
            self.assertIn("request_user_input", codex_rules)
            self.assertIn("AskUserQuestion", claude_rules)
            self.assertIn("native_file_sandbox", dsh_rules)
            self.assertIn("subagent_depth=1", oc_rules)
            for all_r in (agy_rules, codex_rules, claude_rules, dsh_rules, oc_rules):
                self.assertLessEqual(len(all_r.encode("utf-8")), 2560)
                self.assertIn("cae-numerical", all_r)
                for bad_slash in ("/swarm", "/boost", "/browser", "/teamwork", "/grill-me", "/plan", "/goal", "GOAL_CANCELLED"):
                    self.assertNotIn(bad_slash, all_r)
            for other in (codex_rules, claude_rules, dsh_rules, oc_rules):
                self.assertNotIn("ask_question", other)
                self.assertNotIn("run_workflow", other)
            for non_dsh in (agy_rules, codex_rules, claude_rules, oc_rules):
                self.assertNotIn("native_file_sandbox", non_dsh)
            for non_oc in (agy_rules, codex_rules, claude_rules, dsh_rules):
                self.assertNotIn("subagent_depth=1", non_oc)
            for hookless_r in (dsh_rules, oc_rules):
                self.assertNotIn("自动注入的历轮原话", hookless_r)
                self.assertIn("无外部生命周期钩子", hookless_r)

            # --runtime-only 模式下全局规则自动裁剪 cae-writing、cae-numerical 与 cae-axioms 引用且同样 <= 2560 字节
            rt_plan = deploy.build_install_plan(
                REPO_ROOT,
                targets,
                clients=list(deploy.ALL_CLIENTS),
                python_exe=py_sim,
                runtime_only=True,
                no_zotero=True,
                target_platform=plat,
            )
            for c, rel_r in (
                ("antigravity", "rules/AGENTS.md"),
                ("codex", "AGENTS.md"),
                ("claude", "CLAUDE.md"),
                ("dsh", "AGENTS.md"),
                ("opencode", "AGENTS.md"),
            ):
                rtxt = rt_plan.writes[getattr(targets, c) / rel_r].decode("utf-8")
                self.assertLessEqual(len(rtxt.encode("utf-8")), 2560)
                self.assertNotIn("cae-writing", rtxt)
                self.assertNotIn("cae-numerical", rtxt)
                self.assertNotIn("cae-axioms", rtxt)

            # DSH 不分发 hooks 或 agents；OpenCode 不分发 hooks，但分发 opencode.json、V2 agents 与 commands
            dsh_rels = {p.relative_to(targets.dsh).as_posix() for p in plan.writes if p.is_relative_to(targets.dsh)}
            self.assertIn("skills/cae-axioms/cases/cases.jsonl", dsh_rels)
            self.assertFalse(any(r == "hooks.json" or r.startswith(("hooks/", "agents/", "commands/")) for r in dsh_rels))

            oc_rels = {p.relative_to(targets.opencode).as_posix() for p in plan.writes if p.is_relative_to(targets.opencode)}
            self.assertIn("opencode.json", oc_rels)
            self.assertIn("agents/readonly-clean.md", oc_rels)
            self.assertNotIn("agents/peer-opencode.md", oc_rels)
            self.assertFalse(any(r == "hooks.json" or r.startswith("hooks/") for r in oc_rels))
            for cname in render.MANAGED_COMMAND_FILES:
                self.assertIn(f"commands/{cname}", oc_rels)
                self.assertIn(targets.claude / "commands" / cname, plan.writes)

            # 跨端技能示例不指向自身，且平台代码块与绑定命令一致
            codex_interop = plan.writes[targets.codex / "skills/cae-interop/SKILL.md"].decode("utf-8")
            dsh_interop = plan.writes[targets.dsh / "skills/cae-interop/SKILL.md"].decode("utf-8")
            oc_interop = plan.writes[targets.opencode / "skills/cae-interop/SKILL.md"].decode("utf-8")
            self.assertIn("--target claude", codex_interop)
            self.assertNotIn("--target codex", codex_interop)
            self.assertIn("--target codex", dsh_interop)
            self.assertNotIn("--target dsh", dsh_interop)
            self.assertIn("--target codex", oc_interop)
            self.assertNotIn("--target opencode", oc_interop)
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
                opencode=base / "opencode",
            )

            # 预置：区段外自定义规则、旧版 cae-harness/fleet_profile.local.json、旧版 cae-axioms 遗留文件、Claude 供应商配置与旧 PreToolUse、OpenCode 既有 MCP 与自定义命令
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
            claude_custom_cmd = targets.claude / "commands" / "my-claude-cmd.md"
            claude_custom_cmd.parent.mkdir(parents=True)
            claude_custom_cmd.write_text("# User Custom Claude Command\n", encoding="utf-8")

            user_oc_obj = {
                "model": "openai/gpt-6.3-astra#max",
                "mcp": {"browse": {"type": "local", "command": ["npx", "browse-mcp"]}},
                "experimental": {"batch_tool": True},
                "plugins": ["my-custom-oc-plugin"],
                "providers": {"custom-gw": {"baseURL": "https://gw.example/v1"}},
            }
            targets.opencode.mkdir(parents=True)
            (targets.opencode / "opencode.json").write_text(
                json.dumps(user_oc_obj, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            oc_custom_cmd = targets.opencode / "commands" / "my-oc-cmd.md"
            oc_custom_cmd.parent.mkdir(parents=True)
            oc_custom_cmd.write_text("# User Custom OpenCode Command\n", encoding="utf-8")

            # 1. 安装五端
            plan = deploy.build_install_plan(REPO_ROOT, targets, clients=list(deploy.ALL_CLIENTS), no_zotero=True)
            res = deploy.apply_plan(plan, dry_run=False, sandbox=True)
            self.assertTrue(res["ok"])
            self.assertEqual(res["migrated"], 1)

            # 验证迁移、旧版 cae-axioms 遗留清理、新版就位、无 PreToolUse 及 OpenCode 非破坏性合并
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
            self.assertTrue((targets.claude / "commands" / "grill-me.md").is_file())
            self.assertTrue(claude_custom_cmd.is_file())

            oc_cfg = json.loads((targets.opencode / "opencode.json").read_text(encoding="utf-8"))
            self.assertEqual(oc_cfg["mcp"], user_oc_obj["mcp"])
            self.assertEqual(oc_cfg["experimental"], {**user_oc_obj["experimental"], "subagent_depth": 1})
            self.assertEqual(oc_cfg["model"], user_oc_obj["model"])
            self.assertIn("my-custom-oc-plugin", oc_cfg["plugins"])
            self.assertIn("-opencode.provider.openai-context-caps", oc_cfg["plugins"])
            self.assertEqual(oc_cfg["providers"]["custom-gw"], user_oc_obj["providers"]["custom-gw"])
            self.assertEqual(
                oc_cfg["providers"]["openai"]["models"]["gpt-6.3-astra"]["limit"],
                {"context": 1050000, "input": 922000, "output": 128000},
            )
            self.assertTrue((targets.opencode / "commands" / "grill-me.md").is_file())
            self.assertTrue((targets.opencode / "agents" / "readonly-clean.md").is_file())
            self.assertTrue(oc_custom_cmd.is_file())

            # 2. 零写入、零 __pycache__ 一致性核对
            clean_env = {k: v for k, v in os.environ.items() if k != "PYTHONDONTWRITEBYTECODE"}
            audit_proc = subprocess.run(
                [
                    sys.executable, "-X", "utf8", str(REPO_ROOT / "install.py"), "--audit-upgrade", "--no-zotero",
                    "--target-dir", str(targets.antigravity),
                    "--codex-home", str(targets.codex),
                    "--claude-home", str(targets.claude),
                    "--dsh-home", str(targets.dsh),
                    "--opencode-home", str(targets.opencode),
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

            # 3. 精确卸载：移除全部受管技能与受管命令，无损还原用户 opencode.json、自定义命令、自定义规则与 *.local.*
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
            self.assertFalse((targets.claude / "commands" / "grill-me.md").exists())
            self.assertTrue(claude_custom_cmd.is_file())
            oc_after = json.loads((targets.opencode / "opencode.json").read_text(encoding="utf-8"))
            self.assertEqual(oc_after, user_oc_obj)
            self.assertFalse((targets.opencode / "commands" / "grill-me.md").exists())
            self.assertFalse((targets.opencode / "agents" / "readonly-clean.md").exists())
            self.assertTrue(oc_custom_cmd.is_file())

            # 4. --runtime-only 仅安装运行域技能，跳过 cae-writing 与 cae-axioms
            rt_targets = deploy.ClientTargets(
                antigravity=base / "rt_agy",
                codex=base / "rt_codex",
                claude=base / "rt_claude",
                dsh=base / "rt_dsh",
                opencode=base / "rt_opencode",
            )
            rt_plan = deploy.build_install_plan(REPO_ROOT, rt_targets, clients=["dsh", "opencode"], runtime_only=True, no_zotero=True)
            deploy.apply_plan(rt_plan, dry_run=False, sandbox=True)
            self.assertTrue((rt_targets.dsh / "skills" / "cae-interop" / "SKILL.md").is_file())
            self.assertTrue((rt_targets.dsh / "skills" / "cae-history" / "SKILL.md").is_file())
            self.assertFalse((rt_targets.dsh / "skills" / "cae-writing").exists())
            self.assertFalse((rt_targets.dsh / "skills" / "cae-axioms").exists())
            self.assertTrue((rt_targets.opencode / "skills" / "cae-interop" / "SKILL.md").is_file())
            self.assertFalse((rt_targets.opencode / "skills" / "cae-axioms").exists())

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
                opencode=base / "opencode",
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
                opencode=root / ".config" / "opencode",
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
            "[other]\nhooks=false\n", "features.hooks=false\n", "features.codex_hooks=false\n",
            "[features] # 遗留迁移\ncodex_hooks = true\nother = true\n",
            "[other]\ncodex_hooks = true\n\n[features]\ncodex_hooks = true\nother = true\n",
            "features.codex_hooks = true\n",
            "features = {codex_hooks = true, other = true}\n",
            '[mcp_servers.zotero] # 用户设置\ncommand="personal"\n',
            '[mcp_servers.Zotero] # 大小写变体\ncommand="personal"\n',
            'mcp_servers = {other = {command="x"}}\n',
            'mcp_servers = {}\n',
            'mcp_servers.other = {command="x"}\n',
            '[mcp_servers]\nother = {command="x"}\n',
            'note = """\n[features]\n"""\n',
            "# trailing comment without newline",
        ):
            parsed = tomllib.loads(original)
            merged = render.merge_codex_config_toml(original, zotero_exe="test")
            feats = parsed.setdefault("features", {})
            if "hooks" not in feats:
                if feats.get("codex_hooks") is True:
                    feats.pop("codex_hooks")
                    feats["hooks"] = True
                elif "codex_hooks" not in feats:
                    feats["hooks"] = True
            result = tomllib.loads(merged)
            self.assertEqual(result["features"], feats)
            z_key = "Zotero" if "Zotero" in parsed.get("mcp_servers", {}) else "zotero"
            self.assertEqual(result["mcp_servers"][z_key]["command"], "personal" if "personal" in original else "test")
            if z_key == "Zotero":
                self.assertNotIn("zotero", result["mcp_servers"])
            self.assertEqual(
                {k: v for k, v in result["mcp_servers"].items() if k.casefold() != "zotero"},
                {k: v for k, v in parsed.get("mcp_servers", {}).items() if k.casefold() != "zotero"},
            )
            self.assertEqual(render.merge_codex_config_toml(merged, zotero_exe="test"), merged)
            if "note" in parsed:
                self.assertEqual(result["note"], parsed["note"])
        self.assertIsNone(render.merge_agy_zotero_mcp('{"mcpServers":{"Zotero":{"command":"x"}}}', "test"))
        self.assertIsNone(render.merge_agy_zotero_mcp('{"mcpServers":{"custom":{"command":"/bin/zotero-mcp"}}}', "test"))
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
                self.assertEqual(config.read_bytes(), b"\xef\xbb\xbf[features] # comment\r\nhooks = true\r\nother = true\r\n")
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
                    "python": "3.14", "clients": {n: {} for n in ("agy", "claude", "codex", "dsh", "opencode")}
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
            targets = deploy.ClientTargets(
                base / "agy/plugins/user-guard",
                base / "codex",
                base / "claude",
                base / "dsh",
                base / "opencode",
            )
            clients = ["codex", "antigravity"]
            without = deploy.build_install_plan(REPO_ROOT, targets, clients=clients, no_zotero=True)
            deploy.apply_plan(without, sandbox=True)
            self.assertTrue(deploy.audit_upgrade(REPO_ROOT, targets, clients=clients, no_zotero=True)["summary"]["all_aligned"])
            default = deploy.audit_upgrade(REPO_ROOT, targets, clients=clients, no_zotero=False)
            from runtime.l3_meta import evolve
            with mock.patch.object(evolve.catalog, "discover_fleet", return_value={
                "python": "3.14", "clients": {n: {} for n in ("agy", "claude", "codex", "dsh", "opencode")}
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

    def test_expand_apps_comma_aliases_symmetric_mode_switch_and_isolated_flat_cli(self) -> None:
        from contextlib import closing
        import sqlite3

        # 1. --app 逗号组合与短别名解析
        self.assertEqual(deploy.expand_apps("agy,codex"), ["antigravity", "codex"])
        self.assertEqual(deploy.expand_apps("oc,agy"), ["antigravity", "opencode"])
        self.assertEqual(deploy.expand_apps("dsh, claude, agy"), ["antigravity", "claude", "dsh"])
        self.assertEqual(deploy.expand_apps("both"), ["antigravity", "codex"])
        self.assertEqual(deploy.expand_apps("all"), list(deploy.ALL_CLIENTS))
        for bad_app in ("", "agy,", ",codex", "unknown"):
            with self.assertRaises(ValueError):
                deploy.expand_apps(bad_app)

        # 2. full <-> --runtime-only 对称切换、cases.local.jsonl / personal.py / .pyc 保护、平铺部署隔离执行与卸载无残留
        with tempfile.TemporaryDirectory(prefix="test-l3-modeswitch-") as tmp:
            base = Path(tmp).resolve()
            targets = deploy.ClientTargets(
                antigravity=base / "agy" / "plugins" / "user-guard",
                codex=base / "codex",
                claude=base / "claude",
                dsh=base / "dsh",
                opencode=base / "opencode",
            )
            clients = list(deploy.ALL_CLIENTS)
            full_plan = deploy.build_install_plan(REPO_ROOT, targets, clients=clients, no_zotero=True)
            deploy.apply_plan(full_plan, sandbox=True)

            # 在已部署目录之外以 -I -B 隔离运行平铺脚本，确保无 REPO_ROOT 依赖且零 __pycache__
            for rel_cli in (
                targets.codex / "skills/cae-axioms/scripts/cae_axioms.py",
                targets.codex / "skills/cae-history/scripts/cae_history.py",
                targets.codex / "skills/cae-interop/scripts/peer_agent.py",
                targets.codex / "hooks/uguard_hook.py",
            ):
                proc = subprocess.run(
                    [sys.executable, "-I", "-B", "-X", "utf8", str(rel_cli), "--help"],
                    cwd=base,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    timeout=15,
                    check=False,
                )
                self.assertEqual(proc.returncode, 0, f"{rel_cli}: {proc.stderr}")
            self.assertEqual(list(base.rglob("__pycache__")), [])

            # 注入用户私有 cases.local.jsonl、personal.py 与字节码缓存（含受管同名词干扩展 core.local.cpython-314.pyc）
            full_plugin_obj = json.loads((targets.antigravity / "plugin.json").read_text(encoding="utf-8"))
            self.assertTrue(any("cae-writing" in p for p in full_plugin_obj["suggestedPrompts"]))
            self.assertTrue(any("cae_axioms.py" in p for p in full_plugin_obj["suggestedPrompts"]))

            local_cases = targets.codex / "skills/cae-axioms/cases/cases.local.jsonl"
            local_cases.write_text('{"case_id":"LOCAL-0001"}\n', encoding="utf-8")
            personal_py = targets.codex / "skills/cae-axioms/scripts/personal.py"
            personal_py.write_text("X = 1\n", encoding="utf-8")
            pycache_dir = personal_py.parent / "__pycache__"
            pycache_dir.mkdir(parents=True)
            managed_pyc = pycache_dir / "cae_axioms.cpython-314.pyc"
            managed_core_pyc = pycache_dir / "core.cpython-314.pyc"
            core_local_pyc = pycache_dir / "core.local.cpython-314.pyc"
            personal_pyc = pycache_dir / "personal.cpython-314.pyc"
            managed_pyc.write_bytes(b"pyc-managed")
            managed_core_pyc.write_bytes(b"pyc-managed-core")
            core_local_pyc.write_bytes(b"pyc-core-local")
            personal_pyc.write_bytes(b"pyc-personal")

            # 切换前 --audit-upgrade --runtime-only 必须检出仍留在磁盘上的受管科研技能
            pre_rt_audit = deploy.audit_upgrade(REPO_ROOT, targets, clients=clients, runtime_only=True, no_zotero=True)
            self.assertFalse(pre_rt_audit["summary"]["all_aligned"])

            # 执行 full -> --runtime-only 切换
            rt_plan = deploy.build_install_plan(REPO_ROOT, targets, clients=clients, runtime_only=True, no_zotero=True)
            deploy.apply_plan(rt_plan, sandbox=True)
            self.assertFalse((targets.antigravity / "skills/cae-axioms").exists())
            self.assertFalse((targets.antigravity / "skills/cae-writing").exists())
            self.assertFalse((targets.codex / "skills/cae-axioms/SKILL.md").exists())
            self.assertFalse(managed_pyc.exists())
            self.assertFalse(managed_core_pyc.exists())
            self.assertTrue(core_local_pyc.is_file())
            self.assertTrue(local_cases.is_file())
            self.assertTrue(personal_py.is_file())
            self.assertTrue(personal_pyc.is_file())

            rt_plugin_raw = (targets.antigravity / "plugin.json").read_bytes()
            self.assertNotIn(b"\r", rt_plugin_raw)
            rt_plugin_txt = rt_plugin_raw.decode("utf-8")
            self.assertNotIn("cae_axioms.py", rt_plugin_txt)
            self.assertNotIn("cae-writing", rt_plugin_txt)
            rt_plugin_obj = json.loads(rt_plugin_txt)
            self.assertEqual(len(rt_plugin_obj["suggestedPrompts"]), 2)

            # 切换后尽管含 cases.local.jsonl、personal.py 与 core.local.cpython-314.pyc，--audit-upgrade --runtime-only 必须精确返回 all_aligned=True
            post_rt_audit = deploy.audit_upgrade(REPO_ROOT, targets, clients=clients, runtime_only=True, no_zotero=True)
            self.assertTrue(post_rt_audit["summary"]["all_aligned"], post_rt_audit)

            # 即便在完整安装后直接运行 --uninstall --runtime-only，也不得残留孤儿科研技能目录，且须保留 core.local.cpython-314.pyc
            full_plan_2 = deploy.build_install_plan(REPO_ROOT, targets, clients=["antigravity"], no_zotero=True)
            deploy.apply_plan(full_plan_2, sandbox=True)
            self.assertTrue((targets.antigravity / "skills/cae-axioms/SKILL.md").is_file())
            deploy.uninstall_clients(REPO_ROOT, targets, clients=clients, runtime_only=True)
            self.assertFalse(targets.antigravity.exists())
            self.assertTrue(local_cases.is_file())
            self.assertTrue(personal_py.is_file())
            self.assertTrue(core_local_pyc.is_file())

            # 3. CC Switch Zotero MCP 只读归属判定与损坏配置路径上下文报错
            fake_db = base / "cc-switch.db"
            with closing(sqlite3.connect(fake_db)) as conn:
                conn.execute("CREATE TABLE mcp_servers (id TEXT PRIMARY KEY, name TEXT, enabled_codex INTEGER)")
                conn.execute("INSERT INTO mcp_servers VALUES ('zotero', 'Zotero MCP', 0)")
                conn.commit()
            mtime_before = fake_db.stat().st_mtime_ns
            self.assertTrue(probe.ccswitch_owns_zotero_mcp(fake_db))
            self.assertEqual(fake_db.stat().st_mtime_ns, mtime_before)

            bad_codex = base / "bad_codex"
            bad_codex.mkdir()
            bad_toml = bad_codex / "config.toml"
            bad_toml.write_text("[features\nbroken", encoding="utf-8")
            bad_targets = deploy.ClientTargets(base / "b_agy", bad_codex, base / "b_claude", base / "b_dsh", base / "b_oc")
            with self.assertRaises(ValueError) as ctx:
                deploy.build_install_plan(REPO_ROOT, bad_targets, clients=["codex"], no_zotero=True)
            self.assertIn(str(bad_toml), str(ctx.exception))

    def test_stage2b_probe_fallback_bounded_deploy_and_wsl_token_redaction(self) -> None:
        from contextlib import closing
        import shutil
        import sqlite3
        import install
        from unittest import mock

        with tempfile.TemporaryDirectory(prefix="test-rt4-l3-") as tmp:
            base = Path(tmp).resolve()

            # 1. probe.ccswitch_owns_zotero_mcp 回退直查 SQLite 分支解析 server_config.command（支持 Windows/POSIX 路径）
            fb_db = base / "cc-switch-fallback.db"
            with closing(sqlite3.connect(fb_db)) as conn:
                conn.execute(
                    'CREATE TABLE mcp_servers ("id" TEXT PRIMARY KEY, "name" TEXT, "server_config" TEXT)'
                )
                conn.execute(
                    "INSERT INTO mcp_servers VALUES (?, ?, ?)",
                    ("lit", "Literature", json.dumps({"command": r"C:\Tools\zotero-mcp.exe"})),
                )
                conn.commit()
            # 传入不含 mcp_servers 列表的 cc_info 强制进入直接 SQLite 回退分支
            self.assertTrue(probe.ccswitch_owns_zotero_mcp(fb_db, cc_info={"db_present": True}))

            other_db = base / "cc-switch-other.db"
            with closing(sqlite3.connect(other_db)) as conn:
                conn.execute('CREATE TABLE mcp_servers ("id" TEXT PRIMARY KEY, "name" TEXT, "server_config" TEXT)')
                conn.execute(
                    "INSERT INTO mcp_servers VALUES (?, ?, ?)",
                    ("fs", "Filesystem", json.dumps({"command": "npx"})),
                )
                conn.commit()
            self.assertFalse(probe.ccswitch_owns_zotero_mcp(other_db, cc_info={"db_present": True}))

            # probe 复用 core.readonly_sqlite_snapshot 与 core.quote_sqlite_ident，默认上限为 512 MiB
            self.assertFalse(hasattr(probe, "_copy_bounded_nofollow"))
            self.assertFalse(hasattr(probe, "_qident"))
            self.assertEqual(probe._CCSWITCH_DB_MAX_BYTES, 512 * 1024 * 1024)
            with self.assertRaises(ValueError):
                with deploy.core.readonly_sqlite_snapshot(fb_db, max_bytes=16):
                    pass

            # 2. deploy._read_file 委托 core.read_bounded_bytes（缺失返回 None，正常返回原文，超限抛 ValueError）
            self.assertIsNone(deploy._read_file(base / "nonexistent.txt"))
            reg_file = base / "regular.txt"
            reg_file.write_bytes(b"hello-deploy\n")
            self.assertEqual(deploy._read_file(reg_file), b"hello-deploy\n")
            with mock.patch.object(deploy, "_MANAGED_FILE_MAX_BYTES", 4):
                with self.assertRaises(ValueError):
                    deploy._read_file(reg_file)

            # 3. deploy._backup_root(sandbox=True) 沙箱备份目录创建与 POSIX UID/0o700 归属保护
            bdir = deploy._backup_root(sandbox=True)
            try:
                self.assertTrue(bdir.is_dir())
                if os.name != "nt" and hasattr(os, "getuid"):
                    self.assertEqual(bdir.parent.name, f"cae-runtime-sandbox-backups-{os.getuid()}")
                    self.assertEqual(bdir.parent.lstat().st_mode & 0o077, 0)
            finally:
                shutil.rmtree(bdir, ignore_errors=True)

            # 4. install._run_wsl_cascade 仅脱敏 240 字符错误尾部中的密钥令牌，保留本机排障路径（R4）
            tok_sk = "sk-proj-" + ("X" * 24)
            tok_gh = "ghp_" + ("Y" * 24)
            local_diag_path = r"C:\Users\demo\work\config.toml"
            fake_stderr = f"WSL failed at {local_diag_path} with token {tok_sk} and {tok_gh}"
            fake_proc = subprocess.CompletedProcess(["wsl"], 1, stdout="", stderr=fake_stderr)
            with mock.patch.object(install.subprocess, "run", return_value=fake_proc):
                casc = install._run_wsl_cascade(["--audit-upgrade", "--local-only"])
            self.assertFalse(casc["ok"])
            self.assertIn(local_diag_path, casc["error"])
            self.assertNotIn(tok_sk, casc["error"])
            self.assertNotIn(tok_gh, casc["error"])
            self.assertIn("<REDACTED>", casc["error"])

    def test_v605_full_legacy_tree_upgrade_zero_residual_and_boundary_safety(self) -> None:
        """模拟 V5.x-V6.0.5（含 V6.1.3 内联备份与 V6.3.0 分层案例包）全量旧目录跨代升级归零及极端边界保护。"""
        import hashlib
        from unittest import mock

        with tempfile.TemporaryDirectory(prefix="t-l3-mig-") as tmp:
            deep_cn = Path(tmp).resolve() / "跨代升级中文深层目录_流固耦合课题组" / "沙箱客户端状态"
            targets = deploy.ClientTargets(
                antigravity=deep_cn / "agy" / "plugins" / "user-guard",
                codex=deep_cn / "codex",
                claude=deep_cn / "claude",
                dsh=deep_cn / "dsh",
                opencode=deep_cn / "opencode",
            )

            # 1. 铺设 V5.x-V6.0.5 + V6.1.3 + V6.3.0 全量历史受管残留文件与 __pycache__ 字节码
            for cli in deploy.ALL_CLIENTS:
                croot = getattr(targets, cli)
                sdir = croot / "skills"
                for rel in deploy._RETIRED_SKILL_FILES:
                    fp = sdir / rel
                    deploy.core.atomic_write_text(fp, "# historical managed skill asset\n")
                    if fp.suffix == ".py":
                        deploy.core.atomic_write_bytes(
                            fp.parent / "__pycache__" / f"{fp.stem}.cpython-314.pyc",
                            b"\x00\x00\x00\x00",
                        )
                for rel in deploy.RETIRED_AXIOM_FILES:
                    deploy.core.atomic_write_text(sdir / "cae-axioms" / rel, "# historical axiom asset\n")
                for rel in deploy._RETIRED_CLIENT_EXTRA_FILES.get(cli, ()):
                    deploy.core.atomic_write_text(croot / rel, "# historical extra asset\n")
                if cli not in ("dsh", "opencode"):
                    # [M-B5] 预置旧版非空 hooks/_lib/__init__.py，验证升级后原子覆写为空字节包标记
                    deploy.core.atomic_write_bytes(croot / "hooks" / "_lib" / "__init__.py", b"# legacy v6.0.4 non-empty init\n")
                    for rel in deploy.RETIRED_HOOK_FILES:
                        fp = croot / "hooks" / rel
                        deploy.core.atomic_write_text(fp, "# historical hook asset\n")
                        if fp.suffix == ".py":
                            deploy.core.atomic_write_bytes(
                                fp.parent / "__pycache__" / f"{fp.stem}.cpython-314.pyc",
                                b"\x00\x00\x00\x00",
                            )

                # V6.1.3 内容寻址内联备份 .user-guard-backup/<sha256>/...
                old_bytes = b"# v6.0.4 backed up skill\n"
                old_sha = hashlib.sha256(old_bytes).hexdigest()
                deploy.core.atomic_write_bytes(
                    sdir / "cae-harness" / ".user-guard-backup" / old_sha / "SKILL.md",
                    old_bytes,
                )
            deep_bak_bytes = b"# v6.1.3 antigravity root deep inline backup\n"
            deep_bak_sha = hashlib.sha256(deep_bak_bytes).hexdigest()
            deploy.core.atomic_write_bytes(
                targets.antigravity
                / ".user-guard-backup"
                / deep_bak_sha
                / "skills"
                / "cae-harness"
                / "scripts"
                / "coverage_gate.py",
                deep_bak_bytes,
            )

            deploy.core.atomic_write_text(
                targets.antigravity / "plugin.json",
                json.dumps({"name": "user-guard", "version": "6.0.4"}),
            )

            # 2. 预置用户私有文件与 ATK1-ATK8 极端边界样本（必须 100% 保留）
            deploy.core.atomic_write_text(
                targets.codex / "skills" / "cae-harness" / "fleet_profile.local.json",
                '{"runtime_tunables":{"tag":"keep-me"}}\n',
            )
            local_cases = targets.codex / "skills" / "cae-axioms" / "cases" / "cases.local.jsonl"
            deploy.core.atomic_write_text(local_cases, '{"case_id":"LOCAL-001"}\n')
            private_layer3 = (
                targets.claude
                / "skills"
                / "cfd-sciml-research-dossier"
                / "references"
                / "layer3-private-turbulence-notes.md"
            )
            deploy.core.atomic_write_text(private_layer3, "# Private Layer 3 Research Notes\n")
            custom_user_script = targets.antigravity / "skills" / "my-custom-solver" / "run.py"
            deploy.core.atomic_write_text(custom_user_script, "print('custom')\n")

            # [ATK1] 用户在现役 hooks/_lib 下自建空子目录，以及在无层号残留的 dsh cases/packs 下自建空子目录，均严禁误删
            user_empty_hook_pkg = targets.codex / "hooks" / "_lib" / "my_user_pkg"
            deploy.core.win_fs_path(user_empty_hook_pkg).mkdir(parents=True, exist_ok=True)
            for lvl in ("L0", "L1", "L2H", "L2E"):
                lvl_dir = targets.dsh / "skills" / "cae-axioms" / "cases" / "packs" / lvl
                for f_fs in list(deploy.core.win_fs_path(lvl_dir).glob("*")):
                    f_fs.unlink()
                deploy.core.win_fs_path(lvl_dir).rmdir()
            user_empty_pack_dir = targets.dsh / "skills" / "cae-axioms" / "cases" / "packs" / "my_user_pack"
            deploy.core.win_fs_path(user_empty_pack_dir).mkdir(parents=True, exist_ok=True)

            # Claude V5.x 旧路由目录（用户改写过的 router.json 严格保留）
            router_dir = targets.claude / "router"
            for rname in deploy.RETIRED_CLAUDE_ROUTER_FILES:
                content = (
                    "# Claude Code 本地轻量路由器\nccswitch_db = ''\n"
                    if rname == "router.py"
                    else json.dumps(deploy._HISTORICAL_DEFAULT_ROUTER_CONFIGS[0])
                    if rname.endswith(".json")
                    else "# legacy router file\n"
                )
                deploy.core.atomic_write_text(router_dir / rname, content)
            custom_router_json = router_dir / "router.json"
            deploy.core.atomic_write_text(
                custom_router_json,
                json.dumps({"listen": "127.0.0.1", "port": 18240, "custom_route": True}),
            )

            # [ATK3 / ATK4 / ATK5] Claude settings.json 与独立 hooks.json 混合边界：
            # - 跨机用户主目录旧钩子 C:/Users/demo/.claude/hooks/status_guard.py -> 必须清理
            # - 工作区项目级钩子 C:/work/myproj/.claude/hooks/status_guard.py -> 必须保留（ATK5）
            # - echo 文本含 policy.json / __init__.py / personal/status_guard.py -> 不得误豁免旧文件退役（ATK3）
            # - 独立 claude/hooks.json 引用 bash <claude>/hooks/background_status.py -> 必须保护磁盘同名脚本（ATK4）
            proj_custom_hook = {"type": "command", "command": "python3 C:/work/myproj/.claude/hooks/status_guard.py"}
            echo_noise_hook = {
                "type": "command",
                "command": "echo 'using policy.json and mypkg/__init__.py and personal/status_guard.py'",
            }
            standalone_bash_hook = {
                "type": "command",
                "command": f"bash {(targets.claude / 'hooks' / 'background_status.py').as_posix()}",
            }
            deploy.core.atomic_write_text(
                targets.claude / "settings.json",
                json.dumps({
                    "hooks": {
                        "PreToolUse": [{"hooks": [
                            {"type": "command", "command": "python3 C:/Users/demo/.claude/hooks/status_guard.py"},
                            proj_custom_hook,
                        ]}],
                        "Notification": [{"hooks": [echo_noise_hook]}],
                    }
                }),
            )
            deploy.core.atomic_write_text(
                targets.claude / "hooks.json",
                json.dumps({
                    "hooks": {
                        "Stop": [{"hooks": [
                            {"type": "command", "command": "python3 /home/example/.claude/hooks/handoff_gate.py"},
                            standalone_bash_hook,
                        ]}],
                    }
                }),
            )

            # 3. [M-B1] 按当前宿主平台在无 dsh 可执行文件模拟下执行五端升级与一致性核查
            with mock.patch("shutil.which", return_value=None):
                plan = deploy.build_install_plan(
                    REPO_ROOT,
                    targets,
                    clients=list(deploy.ALL_CLIENTS),
                    no_zotero=True,
                )
                self.assertNotIn(targets.codex / "hooks" / "_lib", plan.retire_dirs)
                self.assertNotIn(user_empty_hook_pkg, plan.retire_dirs)
                self.assertNotIn(user_empty_pack_dir, plan.retire_dirs)
                applied = deploy.apply_plan(plan, dry_run=False, sandbox=True)
                self.assertTrue(applied["ok"])

                audit = deploy.audit_upgrade(
                    REPO_ROOT,
                    targets,
                    clients=list(deploy.ALL_CLIENTS),
                    no_zotero=True,
                )

            # 4. 断言五端升级后 legacy_files 全部归零且 all_aligned 为 True
            for cli in deploy.ALL_CLIENTS:
                self.assertEqual(audit[cli]["legacy_files"], [], f"{cli} 仍残留旧文件: {audit[cli]['legacy_files']}")
                self.assertTrue(audit[cli]["aligned"], audit[cli])
            self.assertTrue(audit["summary"]["all_aligned"], audit)

            # 5. 断言旧资产清空、_lib/__init__.py 覆写为空包标记，且私有文件与 ATK1/3/4/5 边界全部成立
            self.assertFalse(deploy.core.win_fs_path(targets.codex / "skills" / "cae-harness").exists())
            self.assertFalse(deploy.core.win_fs_path(targets.codex / "skills" / "fleet-evolve").exists())
            self.assertFalse(deploy.core.win_fs_path(targets.codex / "skills" / "cfd-sciml-research-dossier").exists())
            self.assertFalse(deploy.core.win_fs_path(targets.codex / "skills" / "cae-axioms" / "cases" / "packs").exists())
            self.assertEqual(deploy._read_file(targets.codex / "hooks" / "_lib" / "__init__.py"), b"")
            self.assertFalse(deploy.core.win_fs_path(targets.codex / "hooks" / "_lib" / "shell_lex.py").exists())
            self.assertTrue(deploy.core.win_fs_path(targets.codex / "hooks" / "_lib" / "core.py").is_file())
            self.assertTrue(deploy.core.win_fs_path(user_empty_hook_pkg).is_dir())
            self.assertTrue(deploy.core.win_fs_path(user_empty_pack_dir).is_dir())
            self.assertTrue(deploy.core.win_fs_path(targets.codex / "skills" / "cae-interop" / "fleet_profile.local.json").is_file())
            self.assertTrue(deploy.core.win_fs_path(local_cases).is_file())
            self.assertTrue(deploy.core.win_fs_path(private_layer3).is_file())
            self.assertFalse(deploy.core.win_fs_path(targets.claude / "skills" / "cfd-sciml-research-dossier" / "SKILL.md").exists())
            self.assertTrue(deploy.core.win_fs_path(custom_user_script).is_file())
            self.assertTrue(deploy.core.win_fs_path(custom_router_json).is_file())
            self.assertFalse(deploy.core.win_fs_path(router_dir / "router.py").exists())
            # [ATK3] 现役或旧版 handoff/policy.json 须无损保留；echo 命令不豁免旧脚本 status_guard.py 退役
            for client_root in (targets.antigravity, targets.codex, targets.claude):
                policy = client_root / "hooks" / "state" / "handoff" / "policy.json"
                self.assertEqual(deploy._read_file(policy), b"# historical hook asset\n")
            self.assertFalse(deploy.core.win_fs_path(targets.claude / "hooks" / "status_guard.py").exists())
            # [ATK4] claude/hooks.json 自定义引用的同名脚本保留，跨机旧钩子清除
            self.assertTrue(deploy.core.win_fs_path(targets.claude / "hooks" / "background_status.py").is_file())
            merged_claude = json.loads(deploy._read_file(targets.claude / "settings.json").decode("utf-8"))
            self.assertEqual(merged_claude["hooks"]["PreToolUse"][0]["hooks"], [proj_custom_hook])
            self.assertEqual(merged_claude["hooks"]["Notification"][0]["hooks"], [echo_noise_hook])
            merged_standalone = json.loads(deploy._read_file(targets.claude / "hooks.json").decode("utf-8"))
            self.assertEqual(merged_standalone["hooks"]["Stop"][0]["hooks"], [standalone_bash_hook])

            # 6. 断言默认未修改 router.json 整目录退场、ATK2 无关 router/README.md 保留、ATK7/ATK8 归属保护及卸载清空 _lib
            default_router_claude = deep_cn / "claude_default_router"
            deploy.core.atomic_write_text(default_router_claude / "router" / "router.py", "# Xinyu Li\nccswitch_db = ''\n")
            deploy.core.atomic_write_text(
                default_router_claude / "router" / "router.json",
                json.dumps(deploy._HISTORICAL_DEFAULT_ROUTER_CONFIGS[1]),
            )
            t2 = deploy.ClientTargets(
                antigravity=deep_cn / "clean_agy",
                codex=deep_cn / "clean_codex",
                claude=default_router_claude,
                dsh=deep_cn / "clean_dsh",
                opencode=deep_cn / "clean_oc",
            )
            p_cl = deploy.build_install_plan(REPO_ROOT, t2, clients=["codex", "claude"], no_zotero=True)
            deploy.apply_plan(p_cl, dry_run=False, sandbox=True)
            self.assertFalse(deploy.core.win_fs_path(default_router_claude / "router").exists())
            deploy.uninstall_clients(REPO_ROOT, t2, clients=["codex"], dry_run=False)
            self.assertFalse(deploy.core.win_fs_path(t2.codex / "hooks" / "_lib").exists())

            # [ATK2] 无 router.py 且无专属签名文件的无关用户 router/README.md 绝不误删
            atk2_claude = deep_cn / "claude_atk2"
            atk2_readme = atk2_claude / "router" / "README.md"
            deploy.core.atomic_write_text(atk2_readme, "# My unrelated Go router notes\n")
            t_atk2 = deploy.ClientTargets(deep_cn / "a_atk2", deep_cn / "c_atk2", atk2_claude, deep_cn / "d_atk2", deep_cn / "o_atk2")
            p_atk2 = deploy.build_install_plan(REPO_ROOT, t_atk2, clients=["claude"], no_zotero=True)
            deploy.apply_plan(p_atk2, dry_run=False, sandbox=True)
            self.assertTrue(deploy.core.win_fs_path(atk2_readme).is_file())

            # [ATK7 & ATK8] 非 user-guard 插件目录、含无关 README.md 或仅含空 skills/ 的第三方目录均严格拒绝覆盖与卸载
            foreign_plugin = deep_cn / "foreign_plugin"
            deploy.core.atomic_write_text(foreign_plugin / "plugin.json", json.dumps({"name": "other-third-party-plugin"}))
            deploy.core.atomic_write_text(foreign_plugin / "README.md", "Do not touch\n")
            t_foreign = deploy.ClientTargets(foreign_plugin, deep_cn / "fc", deep_cn / "fcl", deep_cn / "fd", deep_cn / "fo")
            with self.assertRaises(ValueError):
                deploy.build_install_plan(REPO_ROOT, t_foreign, clients=["antigravity"], no_zotero=True)
            with self.assertRaises(ValueError):
                deploy.uninstall_clients(REPO_ROOT, t_foreign, clients=["antigravity"], dry_run=False)
            self.assertEqual(deploy._read_file(foreign_plugin / "README.md"), b"Do not touch\n")

            unmarked_dir = deep_cn / "unmarked_third_party"
            deploy.core.win_fs_path(unmarked_dir / "skills").mkdir(parents=True, exist_ok=True)
            deploy.core.atomic_write_text(unmarked_dir / "README.md", "Project docs\n")
            t_unmarked = deploy.ClientTargets(unmarked_dir, deep_cn / "uc", deep_cn / "ucl", deep_cn / "ud", deep_cn / "uo")
            with self.assertRaises(ValueError):
                deploy.build_install_plan(REPO_ROOT, t_unmarked, clients=["antigravity"], no_zotero=True)
            with self.assertRaises(ValueError):
                deploy.uninstall_clients(REPO_ROOT, t_unmarked, clients=["antigravity"], dry_run=False)
            self.assertEqual(deploy._read_file(unmarked_dir / "README.md"), b"Project docs\n")

            # 7. [ATK6 & M-H3] Windows \\?\ 本地扩展盘符路径与 >= 260 字符深层中文路径验证
            if os.name == "nt":
                self.assertFalse(deploy.core.is_safe_local_path(Path(r"\\?\C:")))
                self.assertFalse(deploy.core.is_safe_local_path(Path(r"\\?\C:\foo\..\bar")))
                self.assertFalse(deploy.core.is_safe_local_path(Path(r"\\?\UNC\server\share\file.txt")))
                ext_repo = Path("\\\\?\\" + str(REPO_ROOT))
                self.assertTrue(deploy.core.is_safe_local_path(ext_repo))

                pad_base = Path(tmp).resolve() / ("深层中文超长路径边界验证_" * 14)
                long_targets = deploy.ClientTargets(
                    antigravity=pad_base / "agy" / "plugins" / "user-guard",
                    codex=pad_base / "codex",
                    claude=pad_base / "claude",
                    dsh=pad_base / "dsh",
                    opencode=pad_base / "opencode",
                )
                long_plan = deploy.build_install_plan(REPO_ROOT, long_targets, clients=["dsh"], runtime_only=True, no_zotero=True)
                self.assertGreaterEqual(max(len(str(p)) for p in long_plan.writes), 260)
                deploy.apply_plan(long_plan, dry_run=False, sandbox=True)
                long_audit = deploy.audit_upgrade(REPO_ROOT, long_targets, clients=["dsh"], runtime_only=True, no_zotero=True)
                self.assertTrue(long_audit["summary"]["all_aligned"], long_audit)
                deploy.uninstall_clients(REPO_ROOT, long_targets, clients=["dsh"], runtime_only=True, dry_run=False)

                # probe.ccswitch_owns_zotero_mcp 与 catalog.read_ccswitch_readonly 在 >= 260 字符深层路径下正常只读识别
                import sqlite3
                from contextlib import closing

                seed_db = Path(tmp).resolve() / "seed_cc.db"
                with closing(sqlite3.connect(seed_db)) as conn:
                    conn.execute(
                        "CREATE TABLE mcp_servers (id TEXT PRIMARY KEY, name TEXT, server_config TEXT, enabled_codex INTEGER)"
                    )
                    conn.execute(
                        "INSERT INTO mcp_servers VALUES ('lit', 'Zotero', '{\"command\":\"zotero-mcp\"}', 1)"
                    )
                    conn.commit()
                long_db = pad_base / "ccswitch_深层只读配置目录" / "cc-switch.db"
                deploy.core.win_fs_path(long_db.parent).mkdir(parents=True, exist_ok=True)
                deploy.core.win_fs_path(long_db).write_bytes(seed_db.read_bytes())
                self.assertGreaterEqual(len(str(long_db)), 260)
                self.assertTrue(probe.ccswitch_owns_zotero_mcp(long_db))
                self.assertTrue(probe.ccswitch_owns_zotero_mcp(long_db, cc_info={}))

    def test_all_git_tags_managed_templates_zero_omission_diff(self) -> None:
        """遍历本仓全部 Git 历史标签的 template/ 与历史动态注入清单，校验现役写入集 + 退役白名单零遗漏。"""
        if not (REPO_ROOT / ".git").exists():
            self.skipTest("当前源码树不含 .git 历史库，跳过标签全遍历校验")
        tag_proc = subprocess.run(
            ["git", "tag", "-l"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        if tag_proc.returncode != 0 or not tag_proc.stdout.strip():
            self.skipTest("git tag 不可用或无历史标签")
        tags = sorted(t.strip() for t in tag_proc.stdout.splitlines() if t.strip())
        if len(tags) < 50:
            shallow_proc = subprocess.run(
                ["git", "rev-parse", "--is-shallow-repository"],
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
            if shallow_proc.returncode == 0 and shallow_proc.stdout.strip().lower() == "true":
                self.skipTest("当前为浅克隆仓库，跳过全量历史标签遍历校验")
        self.assertGreaterEqual(len(tags), 50)

        sim_root = Path("C:/Users/demo/sim") if os.name == "nt" else Path("/sim")
        sim_targets = deploy.ClientTargets(
            antigravity=sim_root / "agy" / "plugins" / "user-guard",
            codex=sim_root / "codex",
            claude=sim_root / "claude",
            dsh=sim_root / "dsh",
            opencode=sim_root / "opencode",
        )
        active_plan = deploy.build_install_plan(
            REPO_ROOT,
            sim_targets,
            clients=list(deploy.ALL_CLIENTS),
            python_exe="/usr/bin/python3.14",
            runtime_only=False,
            no_zotero=True,
            target_platform="posix",
        )
        active_rels: dict[str, set[str]] = {}
        for cli in deploy.ALL_CLIENTS:
            croot = getattr(sim_targets, cli)
            active_rels[cli] = {
                p.relative_to(croot).as_posix()
                for p in active_plan.writes
                if p.is_relative_to(croot)
            }

        retired_skill_set = set(deploy._RETIRED_SKILL_FILES)
        retired_axiom_set = set(deploy.RETIRED_AXIOM_FILES)
        retired_hook_set = set(deploy.RETIRED_HOOK_FILES)
        retired_router_set = {f"router/{name}" for name in deploy.RETIRED_CLAUDE_ROUTER_FILES}

        def _is_covered(client: str, rel: str) -> bool:
            if rel in active_rels[client]:
                return True
            if rel.startswith("skills/") and rel.removeprefix("skills/") in retired_skill_set:
                return True
            if rel.startswith("skills/cae-axioms/") and rel.removeprefix("skills/cae-axioms/") in retired_axiom_set:
                return True
            if client not in ("dsh", "opencode") and rel.startswith("hooks/") and rel.removeprefix("hooks/") in retired_hook_set:
                return True
            if client == "claude" and rel in retired_router_set:
                return True
            if rel in deploy._RETIRED_CLIENT_EXTRA_FILES.get(client, ()):
                return True
            return False

        repo_only_templates = {
            "template/_shared/agents_spec.json",
            "template/_shared/legacy-assets.json",
            "template/rules/global_rules.tmpl",
        }
        all_historical_templates: set[str] = set()
        for tag in tags:
            ls_proc = subprocess.run(
                ["git", "ls-tree", "-r", "--name-only", tag, "template"],
                cwd=REPO_ROOT,
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=True,
            )
            all_historical_templates.update(ln.strip() for ln in ls_proc.stdout.splitlines() if ln.strip())

        uncovered: list[tuple[str, str, str]] = []
        for tpath in sorted(all_historical_templates):
            if tpath in repo_only_templates:
                continue
            if tpath.startswith("template/skills/cae-axioms/cases/packs/") and "/L" not in tpath:
                continue
            mapped: list[tuple[str, str]] = []
            if tpath.startswith("template/user-guard/"):
                rel = tpath.removeprefix("template/user-guard/")
                mapped.append(("antigravity", rel))
                if rel.startswith("hooks/"):
                    mapped.extend((("codex", rel), ("claude", rel)))
                elif rel.startswith("skills/"):
                    mapped.extend((cli, rel) for cli in ("codex", "claude", "dsh", "opencode"))
            elif tpath.startswith("template/skills/"):
                rel = "skills/" + tpath.removeprefix("template/skills/")
                mapped.extend((cli, rel) for cli in deploy.ALL_CLIENTS)
            elif tpath.startswith("template/commands/"):
                rel = "commands/" + tpath.removeprefix("template/commands/")
                mapped.extend((cli, rel) for cli in ("claude", "opencode"))
            elif tpath.startswith("template/codex/"):
                mapped.append(("codex", tpath.removeprefix("template/codex/")))
            elif tpath.startswith("template/claude/"):
                sub = tpath.removeprefix("template/claude/")
                if sub == "hooks.json":
                    continue
                mapped.append(("claude", "hooks/ccswitch_admin.py" if sub == "ccswitch_admin.py" else sub))
            elif tpath.startswith("template/cloud-gemini/"):
                rel = "skills/" + tpath.removeprefix("template/cloud-gemini/")
                mapped.extend((cli, rel) for cli in deploy.ALL_CLIENTS)
            else:
                uncovered.append(("unknown", tpath, tpath))
                continue

            for cli, rel in mapped:
                if not _is_covered(cli, rel):
                    uncovered.append((cli, rel, tpath))

        dynamic_injections = [
            *(
                (cli, "skills/cae-harness/scripts/_harness/uguard_core.py", "dynamic:_extra_mirror_files")
                for cli in deploy.ALL_CLIENTS
            ),
            *(
                (cli, "skills/fleet-evolve/scripts/uguard_core.py", "dynamic:export_cloud_skills")
                for cli in deploy.ALL_CLIENTS
            ),
            ("codex", "hooks/state/handoff/policy.json", "dynamic:_handoff_policy_file_change"),
            ("claude", "hooks/state/handoff/policy.json", "dynamic:_handoff_policy_file_change"),
            ("claude", "router/uguard_core.py", "dynamic:_uninstall_claude_router_managed_files"),
        ]
        for cli, rel, origin in dynamic_injections:
            if not _is_covered(cli, rel):
                uncovered.append((cli, rel, origin))

        self.assertEqual(uncovered, [], f"发现未被现役写入集或退役白名单覆盖的历史受管资产: {uncovered}")

    def test_windows_transient_delete_pending_retry_in_unlink_and_prune(self) -> None:
        """验证 Windows 目录监听导致的短暂句柄占用（WinError 5/32/145）经有界退避重试后可干净回收。"""
        from unittest import mock

        with tempfile.TemporaryDirectory(prefix="t-win-retry-") as tmp:
            base = Path(tmp).resolve()
            nested_dir = base / ".user-guard-backup" / ("a" * 64) / "skills"
            nested_file = nested_dir / "coverage_gate.py"
            deploy.core.atomic_write_text(nested_file, "# transient lock test\n")

            orig_unlink = Path.unlink
            orig_rmdir = Path.rmdir
            unlink_attempts = {"n": 0}
            rmdir_attempts = {"n": 0}

            def flaky_unlink(self_path: Path, *args, **kwargs):
                if self_path.name == "coverage_gate.py" and unlink_attempts["n"] == 0:
                    unlink_attempts["n"] += 1
                    err = PermissionError("短暂文件句柄占用")
                    err.winerror = 32
                    raise err
                return orig_unlink(self_path, *args, **kwargs)

            def flaky_rmdir(self_path: Path, *args, **kwargs):
                if self_path.name == "skills" and rmdir_attempts["n"] == 0:
                    rmdir_attempts["n"] += 1
                    err = OSError("子目录句柄尚处 DELETE_PENDING")
                    err.winerror = 145
                    raise err
                return orig_rmdir(self_path, *args, **kwargs)

            with (
                mock.patch.object(deploy.os, "name", "nt"),
                mock.patch.object(deploy.time, "sleep"),
                mock.patch.object(Path, "unlink", flaky_unlink),
                mock.patch.object(Path, "rmdir", flaky_rmdir),
            ):
                deploy._unlink_file(nested_file)
                deploy._prune_empty({nested_dir, nested_dir.parent, nested_dir.parent.parent})

            self.assertEqual(unlink_attempts["n"], 1)
            self.assertEqual(rmdir_attempts["n"], 1)
            self.assertFalse(deploy.core.win_fs_path(base / ".user-guard-backup").exists())

    def test_opencode_config_merge_strip_home_resolution_and_linux_uninstalled_compat(self) -> None:
        from unittest import mock

        # 1. 空配置合成 -> 幂等 -> strip 完全清空为 {}
        fresh = render.merge_opencode_config(None)
        parsed_fresh = json.loads(fresh)
        self.assertEqual(parsed_fresh["$schema"], "https://opencode.ai/config.json")
        self.assertEqual(parsed_fresh["share"], "disabled")
        self.assertIs(parsed_fresh["warming"], False)
        self.assertEqual(parsed_fresh["experimental"], {"subagent_depth": 1})
        self.assertEqual(parsed_fresh["compaction"], {"auto": True, "buffer": "15%"})
        self.assertEqual(parsed_fresh["plugins"], ["-opencode.provider.openai-context-caps"])
        self.assertEqual(
            parsed_fresh["providers"]["google-ai-plan"]["models"]["gemini-4-neon"]["limit"],
            {"context": 1048576, "output": 65536},
        )
        self.assertEqual(
            parsed_fresh["providers"]["deepseek"]["models"]["deepseek-flash"]["limit"],
            {"context": 1048576, "output": 393216},
        )
        self.assertEqual(
            parsed_fresh["providers"]["opencode"]["models"]["deepseek-v4.1-flash-free"]["limit"],
            {"context": 200000, "output": 32000},
        )
        self.assertEqual(render.merge_opencode_config(fresh), fresh)
        self.assertEqual(json.loads(render.merge_opencode_config(fresh, strip=True)), {})

        # 2. 用户已自定义 experimental.subagent_depth=2 与 baseURL 时，merge 不覆盖，strip 亦不误删用户修改项
        user_override = {
            "experimental": {"subagent_depth": 2},
            "mcp": {"browse": {"type": "local"}},
            "providers": {
                "deepseek": {"baseURL": "https://custom-proxy.example/v1"},
            },
        }
        merged_custom = render.merge_opencode_config(json.dumps(user_override))
        parsed_mc = json.loads(merged_custom)
        self.assertEqual(parsed_mc["experimental"]["subagent_depth"], 2)

        # 缺失归属清单时，不得误删用户手写的 share 与 warming
        user_manual_raw = json.dumps({"share": "disabled", "warming": False}, ensure_ascii=False, indent=2) + "\n"
        kept_manual, del_manual = render.strip_opencode_config_with_ownership(user_manual_raw, None)
        self.assertFalse(del_manual)
        self.assertEqual(json.loads(kept_manual), {"share": "disabled", "warming": False})
        self.assertEqual(parsed_mc["providers"]["deepseek"]["baseURL"], "https://custom-proxy.example/v1")
        self.assertEqual(
            parsed_mc["providers"]["deepseek"]["models"]["deepseek-v4-pro"]["limit"]["output"],
            393216,
        )
        stripped_custom = json.loads(render.merge_opencode_config(merged_custom, strip=True))
        self.assertEqual(stripped_custom, user_override)

        for bad_json in ('{"plugins":"not-list"}', '{"compaction":[]}', '{"providers":1}', '{"a":1,"a":2}'):
            with self.assertRaises(ValueError):
                render.merge_opencode_config(bad_json)

        # 3. default_opencode_home 单源复用 catalog.resolve_opencode_config_dir（无参尊重环境变量，显式 home 沙箱隔离）与 POSIX/WSL 安全兼容
        from types import SimpleNamespace

        fake_home = Path("/home/demo")
        with mock.patch.dict(os.environ, {"OPENCODE_CONFIG_DIR": "/tmp/custom_oc", "XDG_CONFIG_HOME": "/tmp/xdg"}, clear=False):
            self.assertTrue(deploy.default_opencode_home().as_posix().endswith("/tmp/custom_oc"))
            self.assertTrue(render.make_render_context("opencode").client_home.as_posix().endswith("/tmp/custom_oc"))
            self.assertTrue(deploy.default_opencode_home(fake_home).as_posix().endswith("/home/demo/.config/opencode"))
        fake_posix_os = SimpleNamespace(
            name="posix",
            environ={**os.environ, "OPENCODE_CONFIG_DIR": "", "XDG_CONFIG_HOME": "/tmp/xdg"},
        )
        with mock.patch.object(deploy.catalog, "os", fake_posix_os):
            self.assertTrue(deploy.default_opencode_home().as_posix().endswith("/tmp/xdg/opencode"))

        with tempfile.TemporaryDirectory(prefix="t-oc-uninst-empty-") as tmp:
            base = Path(tmp).resolve()
            targets = deploy.ClientTargets(
                antigravity=base / "agy",
                codex=base / "codex",
                claude=base / "claude",
                dsh=base / "dsh",
                opencode=base / "missing_config" / "opencode",
            )
            # 目录最初不存在（如 WSL 未装 OpenCode）时卸载零报错跳过，安装自动建目录且卸载纯受管 opencode.json 后清空
            uninst_noop = deploy.uninstall_clients(REPO_ROOT, targets, clients=["opencode"], dry_run=False)
            self.assertTrue(uninst_noop["ok"])
            self.assertEqual(uninst_noop["removed"], 0)

            plan = deploy.build_install_plan(REPO_ROOT, targets, clients=["opencode"], runtime_only=True, no_zotero=True)
            deploy.apply_plan(plan, dry_run=False, sandbox=True)
            self.assertTrue((targets.opencode / "opencode.json").is_file())
            deploy.uninstall_clients(REPO_ROOT, targets, clients=["opencode"], runtime_only=True, dry_run=False)
            self.assertFalse((targets.opencode / "opencode.json").exists())
            self.assertFalse((targets.opencode / render.OPENCODE_OWNERSHIP_FILE).exists())

    def test_opencode_depth_migration_preserves_user_ownership(self) -> None:
        """迁移字段位置时，用户已有的值与安装器补入的默认值需要分别核对。"""
        legacy = ["subagent_depth"]
        target = ["experimental", "subagent_depth"]
        user = {
            "share": "disabled",
            "warming": False,
            "plugins": ["-opencode.provider.openai-context-caps", "user-plugin"],
            "mcp": {"local_srv": {"type": "local"}},
            "providers": {"custom": {"models": {"example": {}}}},
        }
        # 依次列出旧值、新位置的用户值、旧清单记录、迁移有效值及卸载后应保留的值。
        for old, current, paths, effective, retained in (
            (1, None, None, 1, 1),
            (1, None, [], 1, 1),
            (2, None, [], 2, 2),
            (1, None, [legacy], 1, None),
            (2, None, [legacy], 2, 2),
            (1, 1, [legacy], 1, 1),
            (1, 2, [legacy], 2, 2),
            (None, 1, [legacy], 1, 1),
            (1, 1, [target], 1, 1),
            (2, 1, [target], 2, 2),
        ):
            with self.subTest(old=old, current=current, paths=paths):
                initial = {**user, "experimental": {"user_feature": True}}
                if old is not None:
                    initial["subagent_depth"] = old
                if current is not None:
                    initial["experimental"]["subagent_depth"] = current
                previous = None if paths is None else json.dumps({
                    "schema": 1, "created_file": False, "added_plugin": False, "added_paths": paths,
                })
                merged, manifest = render.build_opencode_ownership(json.dumps(initial), previous)
                self.assertNotIn("subagent_depth", json.loads(merged))
                self.assertEqual(json.loads(merged)["experimental"], {"user_feature": True, "subagent_depth": effective})
                self.assertEqual(render.build_opencode_ownership(merged, manifest), (merged, manifest))
                stripped, delete = render.strip_opencode_config_with_ownership(merged, manifest)
                self.assertFalse(delete)
                expected = {**user, "experimental": {"user_feature": True}}
                if retained is not None:
                    expected["experimental"]["subagent_depth"] = retained
                self.assertEqual(json.loads(stripped), expected)
                added = json.loads(manifest)["added_paths"]
                self.assertNotIn(legacy, added)
                self.assertEqual(target in added, retained is None)

    def test_opencode_depth_and_ownership_version_validation(self) -> None:
        manifest = {"schema": 1, "added_paths": [], "created_file": False, "added_plugin": False}
        for value in (True, "1", 1.0, None):
            for data in ({"subagent_depth": value}, {"experimental": {"subagent_depth": value}}):
                with self.subTest(data=data):
                    with self.assertRaises(ValueError):
                        render.build_opencode_ownership(json.dumps(data))
                    with self.assertRaises(ValueError):
                        render.strip_opencode_config_with_ownership(json.dumps(data), json.dumps(manifest))

        for schema in (0, 2, True, "1", 1.0, None):
            with self.subTest(schema=schema):
                raw = json.dumps({**manifest, "schema": schema})
                with self.assertRaises(ValueError):
                    render.build_opencode_ownership("{}", raw)
                with self.assertRaises(ValueError):
                    render.strip_opencode_config_with_ownership("{}", raw)

        # 即使主配置已经移除，未知版本的归属清单仍须保留。
        with tempfile.TemporaryDirectory(prefix="oc-orphan-") as tmp:
            root = Path(tmp).resolve()
            oc = root / "opencode"
            oc.mkdir()
            targets = deploy.ClientTargets(root / "agy", root / "codex", root / "claude", root / "dsh", oc)
            own = oc / render.OPENCODE_OWNERSHIP_FILE
            original = json.dumps({**manifest, "schema": 2}).encode()
            own.write_bytes(original)
            with self.assertRaises(ValueError):
                deploy.build_install_plan(REPO_ROOT, targets, clients=["opencode"], runtime_only=True, no_zotero=True)
            with self.assertRaises(ValueError):
                deploy.uninstall_clients(REPO_ROOT, targets, clients=["opencode"], runtime_only=True)
            self.assertEqual(own.read_bytes(), original)
            self.assertFalse((oc / "opencode.json").exists())

    def test_opencode_uninstall_requires_ownership_evidence(self) -> None:
        # 默认字段或插件可清理，用户在安装前显式创建的空容器应保留。
        for original in (
            {"experimental": {}},
            {"plugins": []},
            {"compaction": {}, "providers": {"openai": {"models": {}}}},
        ):
            with self.subTest(original=original):
                merged, manifest = render.build_opencode_ownership(json.dumps(original))
                self.assertEqual(render.build_opencode_ownership(merged, manifest), (merged, manifest))
                stripped, delete = render.strip_opencode_config_with_ownership(merged, manifest)
                self.assertFalse(delete)
                self.assertEqual(json.loads(stripped), original)

        # 插件名和默认值不能证明字段的归属。缺清单时，不应改写内容或删除原文件。
        for depth in ({"subagent_depth": 1}, {"experimental": {"subagent_depth": 1}}):
            with self.subTest(depth=depth):
                raw = json.dumps({
                    **depth,
                    "share": "disabled",
                    "warming": False,
                    "plugins": ["-opencode.provider.openai-context-caps", "my-plugin"],
                    "compaction": {"auto": True, "buffer": "15%"},
                    "providers": {"custom": {"models": {"example": {}}}},
                })
                self.assertEqual(render.strip_opencode_config_with_ownership(raw, None), (raw, False))

        # 直接卸载旧版时只回退清单所指的旧字段，不能连带删除用户写入的新字段。
        own = json.dumps({
            "schema": 1, "created_file": False, "added_plugin": False, "added_paths": [["subagent_depth"]],
        })
        for value in (1, 2):
            with self.subTest(legacy_value=value):
                original = {"subagent_depth": value, "experimental": {"subagent_depth": 1}}
                stripped, delete = render.strip_opencode_config_with_ownership(json.dumps(original), own)
                self.assertFalse(delete)
                self.assertEqual(json.loads(stripped), {"experimental": original["experimental"]} if value == 1 else original)

    def test_opencode_depth_upgrade_and_conflict_in_sandbox(self) -> None:
        """直接检验部署入口的冲突保护、重复安装和卸载后的用户文件。"""
        with tempfile.TemporaryDirectory(prefix="oc-a2-") as tmp:
            root = Path(tmp).resolve()
            oc = root / "opencode"
            oc.mkdir()
            targets = deploy.ClientTargets(root / "agy", root / "codex", root / "claude", root / "dsh", oc)
            cfg = oc / "opencode.json"
            own = oc / render.OPENCODE_OWNERSHIP_FILE

            def plan():
                return deploy.build_install_plan(
                    REPO_ROOT, targets, clients=["opencode"], runtime_only=True, no_zotero=True
                )

            # 用户在两处自行写入不同值，安装器无依据替用户选择。
            with self.subTest(case="用户值冲突"):
                original = b'{"subagent_depth":2,"experimental":{"subagent_depth":1}}'
                cfg.write_bytes(original)
                with self.assertRaises(ValueError):
                    plan()
                self.assertEqual(cfg.read_bytes(), original)
                self.assertFalse(own.exists())

            with self.subTest(case="无效清单"):
                broken = b'{"schema":1,"created_file":false,"added_paths":[[]],"added_plugin":false}'
                own.write_bytes(broken)
                cfg.write_bytes(b'{"subagent_depth":1}')
                with self.assertRaises(ValueError):
                    plan()
                with self.assertRaises(ValueError):
                    deploy.uninstall_clients(REPO_ROOT, targets, clients=["opencode"], runtime_only=True)
                self.assertEqual(cfg.read_bytes(), b'{"subagent_depth":1}')
                self.assertEqual(own.read_bytes(), broken)

            own.unlink()
            cfg.write_bytes(b'{"subagent_depth":1,"mcp":{"local_srv":{"type":"local"}}}')
            self.assertTrue(deploy.apply_plan(plan(), sandbox=True)["ok"])
            self.assertEqual(deploy.apply_plan(plan(), sandbox=True)["written"], 0)
            audit = deploy.audit_upgrade(
                REPO_ROOT, targets, clients=["opencode"], runtime_only=True, no_zotero=True
            )
            self.assertTrue(audit["summary"]["all_aligned"], audit)
            deploy.uninstall_clients(REPO_ROOT, targets, clients=["opencode"], runtime_only=True)
            self.assertFalse(own.exists())
            self.assertEqual(json.loads(cfg.read_bytes()), {
                "experimental": {"subagent_depth": 1}, "mcp": {"local_srv": {"type": "local"}},
            })

            # 清单丢失后仍要校验配置。配置损坏应阻止整次卸载，保留原有受管命令。
            command = oc / "commands" / "review.md"
            payload = (render.MANAGED_COMMAND_MARKER + "\n").encode()
            for bad in (b'{"broken":', b'{"plugins":false}', b'{"experimental":{"subagent_depth":true}}'):
                with self.subTest(bad=bad):
                    cfg.write_bytes(bad)
                    command.parent.mkdir(exist_ok=True)
                    command.write_bytes(payload)
                    with self.assertRaises(ValueError):
                        deploy.uninstall_clients(REPO_ROOT, targets, clients=["opencode"], runtime_only=True)
                    self.assertEqual(cfg.read_bytes(), bad)
                    self.assertEqual(command.read_bytes(), payload)
                    self.assertFalse(own.exists())

    def test_a11_a12_a13_opencode_ownership_managed_commands_and_render_quoting(self) -> None:
        from contextlib import closing
        import sqlite3

        with tempfile.TemporaryDirectory(prefix="test-l3-a11-a13-") as tmp:
            base = Path(tmp).resolve()
            targets = deploy.ClientTargets(
                antigravity=base / "agy" / "plugins" / "user-guard",
                codex=base / "codex",
                claude=base / "claude",
                dsh=base / "dsh",
                opencode=base / "opencode",
            )
            targets.claude.mkdir(parents=True)
            targets.opencode.mkdir(parents=True)

            # A11: 用户原有 opencode.json 中与受管默认值同值的字段/插件在卸载后必须保留
            pre_oc = {
                "share": "disabled",
                "experimental": {"subagent_depth": 1},
                "plugins": ["-opencode.provider.openai-context-caps", "user-plugin"],
                "mcp": {"local_srv": {"type": "local"}},
            }
            (targets.opencode / "opencode.json").write_text(
                json.dumps(pre_oc, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )

            # A12: 预置无受管标记的同名用户自建 commands/review.md
            custom_claude_rev = targets.claude / "commands" / "review.md"
            custom_oc_rev = targets.opencode / "commands" / "review.md"
            for p in (custom_claude_rev, custom_oc_rev):
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text("# My Custom Review Command\n", encoding="utf-8")

            plan = deploy.build_install_plan(
                REPO_ROOT,
                targets,
                clients=["claude", "opencode"],
                runtime_only=True,
                no_zotero=True,
            )
            applied = deploy.apply_plan(plan, dry_run=False, sandbox=True)
            self.assertTrue(applied["ok"])

            # A12 安装保护与 --audit-upgrade 零误报漂移
            self.assertEqual(custom_claude_rev.read_text(encoding="utf-8"), "# My Custom Review Command\n")
            self.assertEqual(custom_oc_rev.read_text(encoding="utf-8"), "# My Custom Review Command\n")
            self.assertIn(render.MANAGED_COMMAND_MARKER, (targets.claude / "commands" / "grill-me.md").read_text(encoding="utf-8"))
            self.assertIn(render.MANAGED_COMMAND_MARKER, (targets.opencode / "commands" / "grill-me.md").read_text(encoding="utf-8"))

            own_path = targets.opencode / render.OPENCODE_OWNERSHIP_FILE
            self.assertTrue(own_path.is_file())
            own_data = json.loads(own_path.read_text(encoding="utf-8"))
            self.assertFalse(own_data["created_file"])
            self.assertFalse(own_data["added_plugin"])
            self.assertNotIn(["share"], own_data["added_paths"])
            self.assertNotIn(["experimental", "subagent_depth"], own_data["added_paths"])
            self.assertIn(["warming"], own_data["added_paths"])
            self.assertIn(
                ["providers", "opencode", "models", "deepseek-v4.1-flash-free", "limit", "context"],
                own_data["added_paths"],
            )

            # 重复安装幂等 written==0 且 audit_upgrade 完全对齐
            repeat_plan = deploy.build_install_plan(
                REPO_ROOT, targets, clients=["claude", "opencode"], runtime_only=True, no_zotero=True
            )
            repeat_res = deploy.apply_plan(repeat_plan, dry_run=False, sandbox=True)
            self.assertEqual(repeat_res["written"], 0)
            audit = deploy.audit_upgrade(
                REPO_ROOT, targets, clients=["claude", "opencode"], runtime_only=True, no_zotero=True
            )
            self.assertTrue(audit["summary"]["all_aligned"], audit)

            # 安装后用户修改某受管新增字段 compaction.buffer -> "20%"，卸载时须保留该修改
            oc_edited = json.loads((targets.opencode / "opencode.json").read_text(encoding="utf-8"))
            oc_edited["compaction"]["buffer"] = "20%"
            (targets.opencode / "opencode.json").write_text(
                json.dumps(oc_edited, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )

            deploy.uninstall_clients(REPO_ROOT, targets, clients=["claude", "opencode"], runtime_only=True, dry_run=False)
            # A12 卸载保留无标记同名用户命令、删除受管命令
            self.assertEqual(custom_claude_rev.read_text(encoding="utf-8"), "# My Custom Review Command\n")
            self.assertEqual(custom_oc_rev.read_text(encoding="utf-8"), "# My Custom Review Command\n")
            self.assertFalse((targets.claude / "commands" / "grill-me.md").exists())
            self.assertFalse((targets.opencode / "commands" / "grill-me.md").exists())
            # A11 卸载还原：保留原有同值字段/插件与用户后改字段，剥离其余受管新增默认项并清理归属清单
            self.assertFalse(own_path.exists())
            oc_after = json.loads((targets.opencode / "opencode.json").read_text(encoding="utf-8"))
            self.assertEqual(oc_after, {**pre_oc, "compaction": {"buffer": "20%"}})

            # A11: 预置空 {} 的 opencode.json 安装后 created_file=False，卸载后保留 {} 文件而不误删
            empty_oc_dir = base / "opencode_empty_pre"
            empty_oc_dir.mkdir()
            (empty_oc_dir / "opencode.json").write_text("{}\n", encoding="utf-8")
            t_empty = deploy.ClientTargets(base / "ea", base / "ec", base / "ecl", base / "ed", empty_oc_dir)
            deploy.apply_plan(
                deploy.build_install_plan(REPO_ROOT, t_empty, clients=["opencode"], runtime_only=True, no_zotero=True),
                dry_run=False,
                sandbox=True,
            )
            deploy.uninstall_clients(REPO_ROOT, t_empty, clients=["opencode"], runtime_only=True, dry_run=False)
            self.assertTrue((empty_oc_dir / "opencode.json").is_file())
            self.assertEqual(json.loads((empty_oc_dir / "opencode.json").read_text(encoding="utf-8")), {})
            self.assertFalse((empty_oc_dir / render.OPENCODE_OWNERSHIP_FILE).exists())

            # render.py 拒绝控制字符/引号并安全引号化含 shell 特殊字符的脚本路径
            for bad_py, bad_home in (
                ("python\n-c x", Path("/tmp/c")),
                ('python"bad', Path("/tmp/c")),
                ("python\x00", Path("/tmp/c")),
                ("python3", Path('/tmp/bad"dir')),
            ):
                with self.assertRaises(ValueError):
                    render.render_hooks_json("codex", bad_py, bad_home)
            self.assertIn(" ./hooks/uguard_hook.py ", render._quoted_cmd("python3", "./hooks/uguard_hook.py", "--client antigravity"))
            special_cmd = render._quoted_cmd("python3", "/tmp/dir(1)&$'`/hooks/uguard_hook.py", "--client codex")
            self.assertIn('"/tmp/dir(1)&$\'`/hooks/uguard_hook.py"', special_cmd)

            # A13: ccswitch_owns_zotero_mcp 透传 max_bytes 至 catalog.read_ccswitch_readonly
            z_db = base / "zotero_cc.db"
            with closing(sqlite3.connect(z_db)) as conn:
                conn.execute("CREATE TABLE mcp_servers (id TEXT PRIMARY KEY, name TEXT, server_config TEXT)")
                conn.execute("INSERT INTO mcp_servers VALUES ('lit', 'Zotero', '{\"command\":\"zotero-mcp\"}')")
                conn.commit()
            self.assertTrue(probe.ccswitch_owns_zotero_mcp(z_db))
            self.assertFalse(probe.ccswitch_owns_zotero_mcp(z_db, max_bytes=16))

    def test_v650_r4_ownership_reset_observed_commands_zotero_wsl_tty_ci_and_shallow_skip(self) -> None:
        from unittest import mock
        import install

        # 1. 陈旧 .user-guard-opencode.json (created_file=false) 但磁盘无 opencode.json 时重装须重置 created_file=true 并在卸载后删除空文件
        stale_own = json.dumps({"schema": 1, "created_file": False, "added_paths": [["warming"]], "added_plugin": False})
        _merged_oc, reset_own_raw = render.build_opencode_ownership(None, stale_own)
        reset_own = render.parse_opencode_ownership(reset_own_raw)
        assert reset_own is not None
        self.assertTrue(reset_own["created_file"])
        self.assertTrue(reset_own["added_plugin"])
        _stripped, should_del = render.strip_opencode_config_with_ownership(_merged_oc, reset_own_raw)
        self.assertTrue(should_del)

        # 2. build_install_plan 与 uninstall_clients 记录 commands/*.md 快照，并发替换为自建命令文件时 apply_plan 拒绝覆盖/删除
        with tempfile.TemporaryDirectory(prefix="t-r4-cmd-race-") as tmp:
            base = Path(tmp).resolve()
            targets = deploy.ClientTargets(
                antigravity=base / "agy",
                codex=base / "codex",
                claude=base / "claude",
                dsh=base / "dsh",
                opencode=base / "opencode",
            )
            plan = deploy.build_install_plan(REPO_ROOT, targets, clients=["opencode"], runtime_only=True, no_zotero=True)
            race_cmd = targets.opencode / "commands" / "self-check.md"
            self.assertIn(race_cmd, plan.observed)
            race_cmd.parent.mkdir(parents=True, exist_ok=True)
            race_cmd.write_text("# User created self-check concurrently\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                deploy.apply_plan(plan, dry_run=False, sandbox=True)
            self.assertEqual(race_cmd.read_text(encoding="utf-8"), "# User created self-check concurrently\n")

        # 3. probe.detect_zotero_mcp 在 POSIX/WSL 下拒绝 /mnt/<盘符>/ 与 .exe/.cmd 跨侧包装器
        with tempfile.TemporaryDirectory(prefix="t-r4-zotero-") as tmp:
            zroot = Path(tmp).resolve()
            win_exe = zroot / "zotero-mcp.exe"
            linux_bin = zroot / "zotero-mcp"
            win_exe.write_bytes(b"MZ")
            linux_bin.write_bytes(b"#!/bin/sh\n")
            self.assertTrue(probe._is_cross_side_zotero_path(Path("/mnt/c/Users/demo/bin/zotero-mcp"), is_windows=False))
            self.assertTrue(probe._is_cross_side_zotero_path(win_exe, is_windows=False))
            self.assertFalse(probe._is_cross_side_zotero_path(linux_bin, is_windows=False))
            from types import SimpleNamespace

            fake_probe_os = SimpleNamespace(
                name="posix",
                environ={**os.environ, "PATH": f"/mnt/c/Users/demo/bin{os.pathsep}{zroot}", "APPDATA": str(zroot)},
                pathsep=os.pathsep,
                path=os.path,
            )
            with (
                mock.patch.object(probe, "os", fake_probe_os),
                mock.patch.object(probe.shutil, "which", side_effect=lambda name, path=None: str(linux_bin) if path == str(zroot) else "/mnt/c/Users/demo/bin/zotero-mcp"),
            ):
                self.assertIsNone(probe.detect_zotero_mcp(str(win_exe)))
                self.assertEqual(probe.detect_zotero_mcp(), str(linux_bin))

        # 4. install.py 非交互保护同时校验 stdin.isatty() 与 stdout.isatty()；install.ps1 捕获分支关闭 StandardInput；ci.yml 全历史标签拉取
        with (
            mock.patch.object(install.sys.stdin, "isatty", return_value=True),
            mock.patch.object(install.sys.stdout, "isatty", return_value=False),
        ):
            with self.assertRaises(ValueError):
                install._main(["--app", "dsh", "--dsh-home", str(REPO_ROOT / "state" / "dummy_dsh")])
        ps1_txt = (REPO_ROOT / "install.ps1").read_text(encoding="utf-8-sig")
        self.assertIn("RedirectStandardInput = $true", ps1_txt)
        self.assertIn("$proc.StandardInput.Close()", ps1_txt)
        ci_txt = (REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
        self.assertIn("fetch-depth: 0", ci_txt)
        self.assertIn("fetch-tags: true", ci_txt)

        # 5. 单标签浅克隆环境下 test_all_git_tags_managed_templates_zero_omission_diff 安全调用 skipTest 而非中断安装自测
        def _fake_git_run(cmd, *a, **kw):
            if cmd[:3] == ["git", "tag", "-l"]:
                return subprocess.CompletedProcess(cmd, 0, stdout="V6.5.0\n", stderr="")
            if cmd[:3] == ["git", "rev-parse", "--is-shallow-repository"]:
                return subprocess.CompletedProcess(cmd, 0, stdout="true\n", stderr="")
            raise AssertionError(f"unexpected subprocess.run: {cmd}")

        with mock.patch.object(subprocess, "run", side_effect=_fake_git_run):
            with self.assertRaises(unittest.SkipTest):
                self.test_all_git_tags_managed_templates_zero_omission_diff()

    def test_v700_wave2_budgets_5skills_peer_retirement_selfcheck_and_42b_protections(self) -> None:
        """覆盖 V7.0.0 第 2 波全部硬性指标：规则预算、5 技能切换回收、技能负向边界、4 端 readonly-clean 与 peer-* 退役、plugin.json Schema、AGY self-check 零断链及 4.2-B 归属保护。"""
        import re as _re

        # 1. 根 AGENTS.md <= 3584 B，且 20 组合渲染全局规则均 <= 2560 B
        root_agents_bytes = (REPO_ROOT / "AGENTS.md").read_bytes()
        self.assertLessEqual(len(root_agents_bytes), 3584)

        for ro in (False, True):
            for plat in ("windows", "posix"):
                py_sim = "C:/Users/demo user/Python 3.14/python.exe" if plat == "windows" else "/home/demo user/.local/bin/python3.14"
                base = Path("C:/Users/demo user/sim_root") if plat == "windows" else Path("/home/demo user/sim_root")
                sim_t = deploy.ClientTargets(base / "agy/plugins/user-guard", base / "codex", base / "claude", base / "dsh", base / "opencode")
                plan = deploy.build_install_plan(
                    REPO_ROOT, sim_t, clients=list(deploy.ALL_CLIENTS), python_exe=py_sim,
                    runtime_only=ro, no_zotero=True, target_platform=plat,
                )
                for cli in deploy.ALL_CLIENTS:
                    croot = getattr(sim_t, cli)
                    rrel = {"antigravity": "rules/AGENTS.md", "claude": "CLAUDE.md"}.get(cli, "AGENTS.md")
                    rbytes = plan.writes[croot / rrel]
                    self.assertLessEqual(len(rbytes), 2560, f"{cli}/{plat}/ro={ro}: {len(rbytes)} B > 2560 B")

                    # 检查该端全部分发 .md 文件零仓外相对断链
                    cfiles = {p.relative_to(croot).as_posix(): raw for p, raw in plan.writes.items() if p.is_relative_to(croot)}
                    for rel_md, raw_md in cfiles.items():
                        if not rel_md.endswith(".md"):
                            continue
                        in_fence = False
                        parent_parts = Path(rel_md).parent.parts
                        for ln in raw_md.decode("utf-8").splitlines():
                            if ln.strip().startswith("```"):
                                in_fence = not in_fence
                                continue
                            if in_fence:
                                continue
                            for m in charter_check._MD_INLINE_OR_CODE_RE.finditer(ln):
                                link_tgt = m.group(1) or m.group(2)
                                if not link_tgt or link_tgt.startswith(("http://", "https://", "mailto:", "file://", "conversation://", "#")):
                                    continue
                                path_part = link_tgt.split("#", 1)[0]
                                if not path_part:
                                    continue
                                norm_parts: list[str] = list(parent_parts)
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
                                self.assertFalse(escaped, f"仓外越界相对链接 [{cli}/{plat}/ro={ro}/{rel_md}] -> {link_tgt}")
                                self.assertIn(resolved_rel, cfiles, f"分发产物断链 [{cli}/{plat}/ro={ro}/{rel_md}] -> {link_tgt} (resolved={resolved_rel})")

        # 2. 5 项核心受管技能（含 cae-numerical）description <= 480 字符且含显式负向排除句；plugin.json Schema 校验
        self.assertEqual(
            deploy.ACTIVE_SKILLS,
            ("cae-interop", "cae-history", "cae-writing", "cae-numerical", "cae-axioms"),
        )
        self.assertEqual(deploy.RUNTIME_SKILLS, ("cae-interop", "cae-history"))
        for sname in deploy.ACTIVE_SKILLS:
            sm_path = REPO_ROOT / "template" / "skills" / sname / "SKILL.md"
            self.assertTrue(sm_path.is_file(), f"缺少受管技能: {sm_path}")
            raw_sm = sm_path.read_text(encoding="utf-8")
            m_fm = _re.match(r"^---\n([\s\S]*?)\n---\n", raw_sm)
            self.assertIsNotNone(m_fm, sname)
            assert m_fm is not None
            desc_lines: list[str] = []
            in_desc = False
            for ln in m_fm.group(1).splitlines():
                if ln.startswith("description:"):
                    in_desc = True
                    tail = ln.split(":", 1)[1].strip()
                    if tail not in ("", ">", ">-", "|", "|-"):
                        desc_lines.append(tail.strip('"').strip("'"))
                elif in_desc:
                    if ln.startswith((" ", "\t")):
                        desc_lines.append(ln.strip())
                    else:
                        in_desc = False
            desc_text = " ".join(desc_lines).strip()
            self.assertGreater(len(desc_text), 20, sname)
            self.assertLessEqual(len(desc_text), 480, f"{sname}: len={len(desc_text)}")
            if sname == "cae-numerical":
                self.assertLessEqual(len(desc_text), 240, f"{sname}: len={len(desc_text)}")
            self.assertRegex(desc_text, r"(?:勿加载|切勿加载|严禁加载|勿在)", f"{sname} 缺少显式负向排除句: {desc_text}")

        pjson = json.loads((REPO_ROOT / "template" / "user-guard" / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(pjson["version"], "7.0.0")
        self.assertLessEqual(len(pjson["description"]), 160)
        self.assertLessEqual(len(pjson["suggestedPrompts"]), 3)
        self.assertGreaterEqual(len(pjson["suggestedPrompts"]), 1)

        # 3. 沙箱实装：full 5 技能 <-> runtime 2 技能切换回收、AGY self-check (disable-model-invocation: true)、旧 peer-* 清扫、4.2-B config.json 与 policy.json 保护
        with tempfile.TemporaryDirectory(prefix="t-v700-w2-") as tmp:
            root = Path(tmp).resolve()
            targets = deploy.ClientTargets(
                antigravity=root / "agy_cfg" / "plugins" / "user-guard",
                codex=root / "codex",
                claude=root / "claude",
                dsh=root / "dsh",
                opencode=root / "opencode",
            )
            # 预置四端全部旧 peer-* 卡片与 handoff/policy.json
            for p_rel in ("peer-agy.md", "peer-codex.md", "peer-claude.md", "peer-dsh.md", "peer-opencode.md"):
                deploy.core.atomic_write_text(targets.antigravity / "agents" / p_rel, "# old peer\n")
                deploy.core.atomic_write_text(targets.claude / "agents" / p_rel, "# old peer\n")
                deploy.core.atomic_write_text(targets.opencode / "agents" / p_rel, "# old peer\n")
            for p_toml in ("peer-agy.toml", "peer-codex.toml", "peer-claude.toml", "peer-dsh.toml", "peer-opencode.toml"):
                deploy.core.atomic_write_text(targets.codex / "agents" / p_toml, 'name = "old"\n')
            deploy.core.atomic_write_text(targets.antigravity / "plugin.json", '{"name":"user-guard","version":"6.5.2"}\n')
            policy_path = targets.codex / "hooks" / "state" / "handoff" / "policy.json"
            deploy.core.atomic_write_bytes(policy_path, b'{"mode":"advisory","compact_limit":5}')

            # 4.2-B: 用户安装前已在 config.json 显式设置 user-guard.enabled = False 时，安装与卸载均不得篡改或删除该配置
            agy_cfg_file = root / "agy_cfg" / "config.json"
            user_pre_cfg = {"plugins": {"user-guard": {"enabled": False, "note": "keep"}}}
            deploy.core.atomic_write_text(agy_cfg_file, json.dumps(user_pre_cfg))

            full_plan = deploy.build_install_plan(REPO_ROOT, targets, clients=list(deploy.ALL_CLIENTS), no_zotero=True)
            deploy.apply_plan(full_plan, sandbox=True)

            # 旧 peer-* 在四端全部被清扫，仅存 4 张 readonly-* 卡
            for cli, ext in (("antigravity", ".md"), ("codex", ".toml"), ("claude", ".md"), ("opencode", ".md")):
                adir = getattr(targets, cli) / "agents"
                actual_cards = {p.name for p in adir.iterdir() if p.is_file()}
                self.assertEqual(
                    actual_cards,
                    {f"readonly-auditor{ext}", f"readonly-collaborator{ext}", f"readonly-reader{ext}", f"readonly-clean{ext}"},
                    cli,
                )

            # AGY self-check 技能具备 disable-model-invocation: true，且 full 模式下 cae-numerical 已分发
            agy_sc = (targets.antigravity / "skills" / "self-check" / "SKILL.md").read_text(encoding="utf-8")
            self.assertIn("disable-model-invocation: true\n", agy_sc)
            self.assertTrue((targets.antigravity / "skills" / "cae-numerical" / "SKILL.md").is_file())
            self.assertTrue((targets.codex / "skills" / "cae-numerical" / "SKILL.md").is_file())
            self.assertEqual(json.loads(agy_cfg_file.read_text(encoding="utf-8")), user_pre_cfg)
            self.assertEqual(policy_path.read_bytes(), b'{"mode":"advisory","compact_limit":5}')

            # 切换 --runtime-only 自动精确回收 cae-numerical、cae-writing、cae-axioms，且 audit_upgrade 对齐
            rt_plan = deploy.build_install_plan(REPO_ROOT, targets, clients=list(deploy.ALL_CLIENTS), runtime_only=True, no_zotero=True)
            deploy.apply_plan(rt_plan, sandbox=True)
            self.assertFalse((targets.antigravity / "skills" / "cae-numerical").exists())
            self.assertFalse((targets.codex / "skills" / "cae-numerical").exists())
            self.assertTrue((targets.antigravity / "skills" / "self-check" / "SKILL.md").is_file())
            rt_audit = deploy.audit_upgrade(REPO_ROOT, targets, clients=list(deploy.ALL_CLIENTS), runtime_only=True, no_zotero=True)
            self.assertTrue(rt_audit["summary"]["all_aligned"], rt_audit)

            # 卸载后保留用户原有 config.json 与 handoff/policy.json
            deploy.uninstall_clients(REPO_ROOT, targets, clients=list(deploy.ALL_CLIENTS), runtime_only=True)
            self.assertEqual(json.loads(agy_cfg_file.read_text(encoding="utf-8")), user_pre_cfg)
            self.assertEqual(policy_path.read_bytes(), b'{"mode":"advisory","compact_limit":5}')

            # 4.2-B 补充：安装器补入 enabled=True 后用户手动改为 False，再升级与卸载均保留用户的 False 与空容器结构
            for initial, edited in ((True, False), (None, True), (None, False)):
                sub_cfg_dir = root / f"sw_{initial}_{edited}"
                sub_t = deploy.ClientTargets(sub_cfg_dir / "plugins/user-guard", root / "c1", root / "c2", root / "c3", root / "c4")
                sub_cfg = sub_cfg_dir / "config.json"
                orig_obj: dict[str, object] = {"plugins": {"user-guard": {"note": "keep"}}}
                if initial is not None:
                    orig_obj["plugins"]["user-guard"]["enabled"] = initial  # type: ignore[index]
                deploy.core.atomic_write_text(sub_cfg, json.dumps(orig_obj))
                deploy.apply_plan(deploy.build_install_plan(REPO_ROOT, sub_t, clients=["antigravity"], runtime_only=True, no_zotero=True), sandbox=True)
                cur_obj = json.loads(sub_cfg.read_text(encoding="utf-8"))
                self.assertIs(cur_obj["plugins"]["user-guard"]["enabled"], True)
                if edited:
                    cur_obj["plugins"]["user-guard"]["enabled"] = False
                    orig_obj["plugins"]["user-guard"]["enabled"] = False  # type: ignore[index]
                    deploy.core.atomic_write_text(sub_cfg, json.dumps(cur_obj))
                deploy.apply_plan(deploy.build_install_plan(REPO_ROOT, sub_t, clients=["antigravity"], runtime_only=True, no_zotero=True), sandbox=True)
                deploy.uninstall_clients(REPO_ROOT, sub_t, clients=["antigravity"], runtime_only=True)
                self.assertEqual(json.loads(sub_cfg.read_text(encoding="utf-8")), orig_obj)

    def test_v700_wave2b_cleanroom_frontmatter_readme_help_and_custom_target_uninstall(self) -> None:
        import install

        with tempfile.TemporaryDirectory(prefix="t-w2b-custom-agy-") as tmp:
            root = Path(tmp).resolve()
            custom_agy = root / "custom_parent" / "user-guard"
            targets = deploy.ClientTargets(
                antigravity=custom_agy,
                codex=root / "codex",
                claude=root / "claude",
                dsh=root / "dsh",
                opencode=root / "opencode",
            )
            full_plan = deploy.build_install_plan(
                REPO_ROOT,
                targets,
                clients=["antigravity", "codex", "claude", "opencode"],
                runtime_only=False,
                no_zotero=True,
            )

            codex_clean_raw = full_plan.writes[targets.codex / "agents" / "readonly-clean.toml"].decode("utf-8")
            parsed_codex_clean = render.tomllib.loads(codex_clean_raw)
            self.assertIs(parsed_codex_clean.get("features", {}).get("skip_host_skill_discovery"), True)
            self.assertIn("skip_host_skill_discovery = true", codex_clean_raw)

            claude_clean_raw = full_plan.writes[targets.claude / "agents" / "readonly-clean.md"].decode("utf-8")
            claude_auditor_raw = full_plan.writes[targets.claude / "agents" / "readonly-auditor.md"].decode("utf-8")
            self.assertIn("\nomitClaudeMd: true\n", claude_clean_raw)
            self.assertNotIn("omitClaudeMd", claude_auditor_raw)

            claude_cmd_raw = full_plan.writes[targets.claude / "commands" / "clean-review.md"].decode("utf-8")
            oc_cmd_raw = full_plan.writes[targets.opencode / "commands" / "clean-review.md"].decode("utf-8")
            expected_lead = "优先委派或启用 `readonly-clean` 只读净室子代理（零技能先验、零文件写入、零脚本执行）对以下目标开展独立缺陷证伪审查"
            self.assertIn(expected_lead, claude_cmd_raw)
            self.assertIn(expected_lead, oc_cmd_raw)

            agy_readme = full_plan.writes[custom_agy / "README.md"].decode("utf-8")
            self.assertIn(
                "4 张本端只读与净室盲审代理卡片（`readonly-auditor`、`readonly-collaborator`、`readonly-reader`、`readonly-clean`）",
                agy_readme,
            )
            self.assertIn("`skills/cae-numerical/`", agy_readme)
            self.assertIn("`skills/self-check/`", agy_readme)
            self.assertIn("精简模式（`--runtime-only`）跳过 `cae-writing`、`cae-numerical` 与 `cae-axioms` 三项科研域技能", agy_readme)

            rt_action = next(a for a in install._build_parser()._actions if "--runtime-only" in a.option_strings)
            self.assertEqual(
                rt_action.help,
                "仅安装运行域（规则、钩子、cae-interop 与 cae-history），跳过 cae-writing、cae-numerical 与 cae-axioms",
            )

            # 自定义非 plugins 父目录名 --target-dir 卸载后不得残留 .user-guard-antigravity.json
            rt_plan = deploy.build_install_plan(REPO_ROOT, targets, clients=["antigravity"], runtime_only=True, no_zotero=True)
            deploy.apply_plan(rt_plan, sandbox=True)
            marker = custom_agy / render.AGY_OWNERSHIP_FILE
            deploy.core.atomic_write_text(
                marker,
                json.dumps({"schema": 1, "added_enabled": True, "created_from": "enabled"}, indent=2) + "\n",
            )
            self.assertTrue(marker.is_file())
            deploy.uninstall_clients(REPO_ROOT, targets, clients=["antigravity"], runtime_only=True)
            self.assertFalse(marker.exists())
            self.assertFalse(custom_agy.exists())


if __name__ == "__main__":
    unittest.main()
