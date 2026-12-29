# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""L3 演进核查（实机 CLI 动态子集核对、WSL 崩溃防洗白、版本与适配检查）、静态全景 SVG 与总纲核验器单元测试。"""
from __future__ import annotations
import ast
from http.client import IncompleteRead
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
from runtime.l0_core import core
from runtime.l3_meta import charter_check, deploy, evolve, probe, render, runtime_panorama
L3_ATTACKS_FIXTURE = REPO_ROOT / "tests" / "fixtures" / "l3" / "deploy_and_render_attacks.json"
PLATFORM_SKIP_ALLOWLIST: frozenset[str] = frozenset()

class _AllowlistedSkipTestCase(unittest.TestCase):
    def _platform_skip(self, reason: str) -> None:
        self.assertIn(self._testMethodName, PLATFORM_SKIP_ALLOWLIST, f"禁止无白名单 skipTest: {self._testMethodName}")
        self.skipTest(reason)

class TestRuntimeEvolveAndGuards(_AllowlistedSkipTestCase):
    def test_no_unallowlisted_skiptest_in_module(self) -> None:
        tree = ast.parse(Path(__file__).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Attribute) and sub.attr == "skipTest":
                        self.fail(f"{node.name} 直接调用了 skipTest，必须通过 _platform_skip 受白名单管控")

    def test_runtime_panorama_static_svg_deterministic_and_zero_html_spa(self) -> None:
        self.assertFalse(hasattr(runtime_panorama, "render_runtime_panorama_html"))
        self.assertFalse(hasattr(runtime_panorama, "_sanitize_charter_text"))
        payload = runtime_panorama.build_runtime_panorama_payload(REPO_ROOT)
        self.assertEqual(payload["version"], core.read_repo_version(REPO_ROOT))
        self.assertEqual(payload["version"], "8.1.0")
        self.assertEqual(len(payload["layers"]), 6)
        self.assertNotIn("numerical", payload["layers"])
        self.assertIn("axioms", payload["layers"])
        self.assertEqual(payload["render_combinations"], 20)
        svg_a = runtime_panorama.render_runtime_panorama_svg(REPO_ROOT)
        svg_b = runtime_panorama.render_runtime_panorama_svg(REPO_ROOT)
        self.assertEqual(svg_a, svg_b)
        root_el = ET.fromstring(svg_a)
        self.assertIn(root_el.tag, ("svg", "{http://www.w3.org/2000/svg}svg"))
        self.assertEqual(root_el.attrib.get("viewBox"), "0 0 1200 740")
        self.assertNotIn("<script", svg_a.lower())
        self.assertNotIn(".html", svg_a.lower())
        self.assertNotRegex(svg_a, r"<text\b[^>]*>[ \t]+\S")
        with tempfile.TemporaryDirectory(prefix="test-rt-pano-svg-") as tmp:
            out_svg = Path(tmp) / "runtime-architecture-panorama.svg"
            exp = runtime_panorama.export_or_check_panorama_svg(out_svg, repo=REPO_ROOT, check=False)
            self.assertTrue(exp["ok"])
            chk_ok = runtime_panorama.export_or_check_panorama_svg(out_svg, repo=REPO_ROOT, check=True)
            self.assertTrue(chk_ok["ok"])
            out_svg.write_text(out_svg.read_text(encoding="utf-8") + "<!-- drift -->\n", encoding="utf-8")
            chk_drift = runtime_panorama.export_or_check_panorama_svg(out_svg, repo=REPO_ROOT, check=True)
            self.assertFalse(chk_drift["ok"])
            self.assertEqual(chk_drift["reason"], "content_drift")

    def test_wsl_crash_missing_adaptation_ok_fixture_vectors(self) -> None:
        fx = json.loads(L3_ATTACKS_FIXTURE.read_text(encoding="utf-8"))
        wsl_spec = fx["evolve_wsl_and_plugin_manifest_checks"]["wsl_crash_missing_adaptation_ok"]
        self.assertEqual(evolve.is_peer_adaptation_ok(wsl_spec["primary_crash_payload"]), wsl_spec["expected_primary_ok"])
        self.assertEqual(len(wsl_spec["adversarial_probe_cases"]), 6)
        targets = deploy.ClientTargets.resolve()
        empty_fleet = {
            "python": "3.14.11",
            "clients": {c: {"installed": False, "models": []} for c in ("agy", "codex", "claude", "dsh", "opencode")},
        }
        for case in wsl_spec["adversarial_probe_cases"]:
            cid = case["case_id"]
            probe_payload = dict(case["probe_result"])
            expected_ok = bool(case["expected_ok"])
            with self.subTest(case_id=cid):
                self.assertIs(evolve.is_peer_adaptation_ok(probe_payload), expected_ok)
                wsl_peer = {"system": "wsl", **probe_payload}
                with (
                    mock.patch.object(evolve, "_detect_system_name", return_value="windows"),
                    mock.patch.object(evolve.catalog, "discover_fleet", return_value=empty_fleet),
                    mock.patch.object(evolve.catalog, "read_ccswitch_readonly", return_value={"db_present": False, "warnings": []}),
                    mock.patch.object(evolve.catalog, "read_codex_config_readonly", return_value={"present": False}),
                    mock.patch.object(evolve.catalog, "probe_dsh_profile_readonly", return_value={}),
                    mock.patch.object(evolve.catalog, "read_opencode_config_readonly", return_value={"present": False}),
                    mock.patch.object(evolve, "_detect_desktop_and_extensions", return_value={"desktop_apps": {}, "extensions": {}}),
                    mock.patch.object(evolve.deploy, "audit_upgrade", return_value={"summary": {"all_aligned": True}}),
                    mock.patch.object(evolve, "fetch_public_releases", return_value={}),
                    mock.patch.object(
                        evolve,
                        "audit_client_adaptation",
                        return_value={"ok": True, "breaking_flag_changes": [], "deprecated_flag_signals": [], "new_capability_signals": [], "clients": {}},
                    ),
                    mock.patch.object(
                        evolve,
                        "build_llm_recommendations",
                        return_value={"requires_user_approval": True, "live_cli_reconciliation": {}, "recommended_profile_updates": []},
                    ),
                    mock.patch.object(evolve, "_scan_wsl_peer", return_value=wsl_peer),
                ):
                    scan = evolve.full_scan(REPO_ROOT, targets, python_exe=sys.executable, offline=True, local_only=False, probe_cli_help=False)
                self.assertIs(scan["adaptation_audit"]["ok"], expected_ok, f"{cid}: {scan['adaptation_audit']}")

    def test_evolve_dynamic_cli_subset_reconciliation_and_no_self_certification(self) -> None:
        self.assertFalse(hasattr(evolve, "_LLM_CANDIDATE_PATTERNS"))
        profile = json.loads((REPO_ROOT / "template" / "skills" / "cae-interop" / "fleet_profile.json").read_text(encoding="utf-8-sig"))
        self.assertEqual(profile["schema_version"], 2)
        self.assertIn("model_families", profile)
        # 1) 未探测实机 CLI 时，agy live_subset_reconciled 必须为 False（消除硬编码 baseline_model_tree_locked: True 假绿灯）
        unprobed_cfg = evolve.audit_agent_configs(
            {"clients": {"agy": {"installed": True, "discovery_completeness": "unprobed", "models": []}}},
            {},
            profile,
            local_codex_cfg={"present": False},
            local_dsh_prof={},
        )
        agy_rep = unprobed_cfg["clients"]["antigravity"]
        self.assertNotIn("baseline_model_tree_locked", agy_rep)
        self.assertFalse(agy_rep["live_subset_reconciled"])
        # 2) 原生 Anthropic 端点合法放行，零单一供应商排他说教
        native_claude_cfg = evolve.audit_agent_configs(
            {"clients": {}},
            {
                "active_card": "AnthropicOfficial",
                "active_model": "claude-sonnet-4-6",
                "active_card_tuning": {"base_url": "https://api.anthropic.com", "model": "claude-sonnet-4-6"},
                "claude_settings_tuning": {},
            },
            profile,
            local_codex_cfg={"present": False},
            local_dsh_prof={},
        )
        self.assertNotIn("claude_native_endpoint_fallback_risk", {w["code"] for w in native_claude_cfg["warnings"]})
        # 3) 核对现役型号、缺失项和陈旧项，并区分窗口一致与偏移。
        fake_fleet = {
            "clients": {
                "agy": {
                    "discovery_completeness": "complete",
                    "live_cli_models": ["gemini-4-neon-xhigh", "gemini-5-experimental"],
                    "missing_live_models": ["gemini-5-missing-from-cat"],
                    "models": [
                        {"slug": "gemini-4-neon-xhigh", "source": "live_cli"},
                        {"slug": "gemini-5-experimental", "source": "live_cli"},
                        {"slug": "gemini-4-carbon", "source": "profile"},
                        {"slug": "phantom-profile-only", "source": "profile"},
                    ],
                },
                "codex": {
                    "discovery_completeness": "unprobed",
                    "models": [{"slug": "gpt-6-luna", "source": "local_catalog", "context_window": 272000, "max_context_window": 872000}],
                },
            }
        }
        rec = evolve.build_llm_recommendations(fake_fleet, profile, offline=True)
        self.assertTrue(rec["requires_user_approval"])
        unreg_slugs = {x["slug"] for x in rec["unregistered_local_models"]}
        self.assertIn("gemini-5-experimental", unreg_slugs)
        self.assertIn("gemini-5-missing-from-cat", unreg_slugs)
        self.assertIn("phantom-profile-only", unreg_slugs)
        self.assertNotIn("gemini-4-neon-xhigh", unreg_slugs)
        stale_slugs = {x["slug"] for x in rec["stale_profile_models"]}
        self.assertIn("gemini-4-carbon", stale_slugs)
        self.assertFalse(rec["live_cli_reconciliation"]["agy"]["subset_reconciled"])
        self.assertEqual(rec["context_window_drifts"], [])
        self.assertNotIn("sync_model_context_windows", {p["kind"] for p in rec["recommended_profile_updates"]})
        # 仅更改模拟目录中的上限，确认仍能检出真实偏移。
        fake_fleet["clients"]["codex"]["models"][0]["max_context_window"] = 872001
        drifted = evolve.build_llm_recommendations(fake_fleet, profile, offline=True)
        self.assertEqual([d["slug"] for d in drifted["context_window_drifts"]], ["gpt-6-luna"])

    def test_ascii_lookaround_secret_redaction_and_version_helpers(self) -> None:
        tok_sk = "sk-proj-" + ("A" * 24)
        tok_b64 = "eyJhbGciOiJIUzI1NiJ9." + ("b" * 10) + "." + ("c" * 10) + "=="
        raw_msg = f"路径 /opt/work/run.log 报错{tok_sk}密钥，授权头 Authorization: Bearer {tok_b64} 失败"
        redacted = evolve.redact_secret_tokens(raw_msg)
        self.assertIn("/opt/work/run.log", redacted)
        self.assertNotIn(tok_sk, redacted)
        self.assertNotIn(tok_b64, redacted)
        self.assertNotIn("==", redacted)
        self.assertEqual(evolve.compare_versions("1.5.30", "1.5.31"), "update_available")
        self.assertEqual(evolve.compare_versions("0.3.0-alpha.2", "0.3.0-rc.1"), "update_available")
        self.assertEqual(evolve.compare_versions("2.10.0-e712547946", "2.10.0"), "current")
        with tempfile.TemporaryDirectory(prefix="test-asar-bounds-") as tmp:
            root = Path(tmp)
            pkg = json.dumps({"version": "2.43.1"}).encode("utf-8")
            hdr = json.dumps({"files": {"package.json": {"size": len(pkg), "offset": "0"}}}).encode("utf-8")
            pad = (4 - (len(hdr) % 4)) % 4
            good_asar = root / "good.asar"
            good_asar.write_bytes(struct.pack("<IIII", 4, len(hdr) + pad + 8, len(hdr) + pad + 4, len(hdr)) + hdr + (b"\x00" * pad) + pkg)
            self.assertEqual(evolve._read_asar_pkg_version(good_asar), "2.43.1")
            bad_hdr = json.dumps({"files": {"package.json": {"size": 64, "offset": "999999"}}}).encode("utf-8")
            bad_asar = root / "bad.asar"
            bad_asar.write_bytes(struct.pack("<IIII", 4, len(bad_hdr) + 8, len(bad_hdr) + 4, len(bad_hdr)) + bad_hdr)
            self.assertEqual(evolve._read_asar_pkg_version(bad_asar), "")

    def test_adaptation_and_agent_config_audits(self) -> None:
        profile = json.loads((REPO_ROOT / "template" / "skills" / "cae-interop" / "fleet_profile.json").read_text(encoding="utf-8-sig"))
        fake_fleet = {
            "clients": {
                "agy": {"installed": True, "cli_path": "/bin/agy", "cli_version": "1.6.4", "models": []},
                "codex": {"installed": True, "cli_path": "/bin/codex", "cli_version": "0.180.0", "models": []},
                "claude": {"installed": True, "cli_path": "/bin/claude", "cli_version": "2.1.358", "models": []},
                "dsh": {"installed": True, "cli_path": "/bin/dsh", "cli_version": "0.3.0-rc.5", "models": []},
                "opencode": {"installed": True, "cli_path": "/bin/opencode", "cli_version": "2.6.7", "models": []},
            }
        }
        help_map = {
            "agy": "--input-format --output-format --print-timeout --disable-slash-commands --mode --sandbox --model --effort",
            "codex": (
                "Options:\n"
                "  -a, --ask-for-approval <POLICY>\n"
                "  -c, --config <key=value>  Deprecated. Legacy override.\n"
                "Commands:\n"
                "  exec --json --ephemeral --skip-git-repo-check --effort --no-subagents --disable\n"
            ),
            "claude": "--output-format --permission-mode --permission-prompts --tools --model --disable-slash-commands --no-session-persistence",
            "dsh": "--profile --permission-mode --json",
            "opencode": "--standalone run --format --archived --model --agent --auto --hooks",
        }
        adapt = evolve.audit_client_adaptation(REPO_ROOT, fake_fleet, profile, help_overrides=help_map)
        self.assertFalse(adapt["ok"])
        self.assertEqual(adapt["breaking_flag_changes"], [{"client": "dsh", "missing_flags": ["--patch"]}])
        self.assertEqual(adapt["deprecated_flag_signals"][0]["client"], "codex")
        self.assertEqual(adapt["new_capability_signals"], [{"client": "opencode", "signals": ["--hooks"]}])
        bad_oc = evolve.audit_agent_configs(
            {"clients": {"opencode": {"installed": True}}},
            {},
            profile,
            local_codex_cfg={"present": True, "model": "gpt-6.3-astra", "context_window": 872000, "auto_compact_token_limit": None},
            local_dsh_prof={},
            local_opencode_cfg={"present": True, "plugins": [], "compaction": {"auto": True, "buffer": "5%"}, "providers": {}},
        )
        codes = {w["code"] for w in bad_oc["warnings"]}
        self.assertIn("codex_auto_compact_limit_unset", codes)
        self.assertIn("opencode_openai_272k_cap_active", codes)
        self.assertIn("opencode_compaction_headroom_low", codes)
        self.assertFalse(bad_oc["clients"]["opencode"]["openai_272k_cap_lifted"])
        self.assertFalse(bad_oc["clients"]["opencode"]["openai_cap_plugin_disabled"])
        # 禁用内置 272K 上下文上限插件且 providers 为空时不告警；仅当 providers.openai.models 显式 <= 272000 时告警
        oc_base = {"present": True, "plugins": ["-opencode.provider.openai-context-caps"], "compaction": {"auto": True, "buffer": "15%"}}
        good_oc = evolve.audit_agent_configs({"clients": {"opencode": {"installed": True}}}, {}, profile, local_codex_cfg={"present": False}, local_dsh_prof={}, local_opencode_cfg={**oc_base, "providers": {}})
        self.assertNotIn("opencode_openai_272k_cap_active", {w["code"] for w in good_oc["warnings"]})
        self.assertEqual((good_oc["clients"]["opencode"]["openai_272k_cap_lifted"], good_oc["clients"]["opencode"]["openai_cap_plugin_disabled"], good_oc["clients"]["opencode"]["openai_capped_models"]), (True, True, []))
        cap_oc = evolve.audit_agent_configs({"clients": {"opencode": {"installed": True}}}, {}, profile, local_codex_cfg={"present": False}, local_dsh_prof={}, local_opencode_cfg={**oc_base, "providers": {"openai": {"models": {"custom-oai": {"limit": {"context": 272000}}}}}})
        self.assertIn("opencode_openai_272k_cap_active", {w["code"] for w in cap_oc["warnings"]})
        self.assertEqual((cap_oc["clients"]["opencode"]["openai_272k_cap_lifted"], cap_oc["clients"]["opencode"]["openai_capped_models"]), (False, ["custom-oai"]))

    def test_charter_ast_6_layer_strict_set_and_domain_isolation(self) -> None:
        real_ast = charter_check._check_one_way_ast_layers(REPO_ROOT)
        self.assertTrue(real_ast["ok"], real_ast["issues"])
        with tempfile.TemporaryDirectory(prefix="test-charter-ast6-") as tmp:
            fake = Path(tmp)
            for layer in ("l0_core", "l1_continuity", "history", "l2_interop", "axioms", "l3_meta", "unregistered_extra"):
                (fake / "runtime" / layer).mkdir(parents=True)
            (fake / "runtime" / "l0_core" / "core.py").write_text("import runtime.history\n", encoding="utf-8")
            (fake / "runtime" / "l2_interop" / "cross_bad.py").write_text(
                "try:\n    from runtime.numerical import vv_gates\nexcept ImportError:\n    pass\n",
                encoding="utf-8",
            )
            (fake / "runtime" / "l3_meta" / "l3_bad.py").write_text("from runtime.numerical import vv_gates\n", encoding="utf-8")
            (fake / "runtime" / "axioms" / "no_fallback.py").write_text("from runtime.l0_core import core\n", encoding="utf-8")
            (fake / "install.py").write_text(
                "import sys\nsys.dont_write_bytecode = True\nfrom runtime.axioms import cae_axioms\nimport runtime.numerical\n",
                encoding="utf-8",
            )
            res = charter_check._check_one_way_ast_layers(fake)
            self.assertFalse(res["ok"])
            joined = "\n".join(res["issues"])
            self.assertIn("未登记子包: ['unregistered_extra']", joined)
            self.assertIn("runtime/l0_core/core.py 违反单向依赖导入 runtime.history", joined)
            self.assertIn("runtime/l2_interop/cross_bad.py 违反单向依赖导入", joined)
            self.assertIn("runtime/l3_meta/l3_bad.py 违反单向依赖导入", joined)
            self.assertIn("no_fallback.py 包含仓内 runtime.* 导入但缺少部署态", joined)
            self.assertIn("install.py 禁止直接导入 runtime.axioms", joined)
            self.assertIn("install.py 禁止直接导入 runtime.numerical", joined)

    def test_charter_plugin_manifest_version_single_source_and_fixture_keys(self) -> None:
        fx = json.loads(L3_ATTACKS_FIXTURE.read_text(encoding="utf-8"))
        p_spec = fx["evolve_wsl_and_plugin_manifest_checks"]["plugin_json_allowed_keys_only"]
        self.assertEqual(set(p_spec["allowed_official_top_level_keys"]), set(charter_check.ALLOWED_PLUGIN_JSON_KEYS))
        with tempfile.TemporaryDirectory(prefix="test-charter-ver-") as tmp:
            fake = Path(tmp).resolve()
            (fake / "template" / "user-guard").mkdir(parents=True)
            (fake / "CHARTER.md").write_text("# CHARTER\n", encoding="utf-8")
            (fake / "VERSION").write_text("8.0.0\n", encoding="utf-8", newline="\n")
            (fake / "CHANGELOG.md").write_text("## [8.0.0] - 2026-12-25\n\n- ok\n", encoding="utf-8")
            (fake / "CITATION.cff").write_text('cff-version: 1.2.0\nversion: "8.0.0"\ndate-released: "2026-12-25"\n', encoding="utf-8")
            base_plugin = {"name": "user-guard", "displayName": "User Guard", "version": "8.0.0", "description": "Clean official plugin manifest."}
            (fake / "template" / "user-guard" / "plugin.json").write_text(json.dumps(base_plugin), encoding="utf-8")
            public_files = sorted(["CHARTER.md", "VERSION", "CHANGELOG.md", "CITATION.cff", "asset-licenses.json", "template/user-guard/plugin.json"])
            (fake / "asset-licenses.json").write_text(
                json.dumps({"source_extensions": [".py", ".lean", ".ps1", ".sh"], "project_files": public_files}),
                encoding="utf-8",
            )
            ok_res = charter_check._check_version_and_asset_manifest(fake)
            self.assertTrue(ok_res["ok"], ok_res["issues"])
            self.assertEqual(ok_res["version"], "8.0.0")
            for bad_key in (*p_spec["forbidden_unofficial_keys"], *p_spec["additional_forbidden_leak_keys"]):
                with self.subTest(bad_key=bad_key):
                    dirty_plugin = {**base_plugin, bad_key: "leaked"}
                    (fake / "template" / "user-guard" / "plugin.json").write_text(json.dumps(dirty_plugin), encoding="utf-8")
                    bad_res = charter_check._check_version_and_asset_manifest(fake)
                    self.assertFalse(bad_res["ok"])
                    self.assertTrue(any(bad_key in it for it in bad_res["issues"]), bad_res["issues"])
            # VERSION 单源失步必须报错
            (fake / "template" / "user-guard" / "plugin.json").write_text(json.dumps({**base_plugin, "version": "7.0.0"}), encoding="utf-8")
            drift_res = charter_check._check_version_and_asset_manifest(fake)
            self.assertFalse(drift_res["ok"])
            self.assertTrue(any("VERSION" in it for it in drift_res["issues"]), drift_res["issues"])

    def test_charter_20_combo_hygiene_and_readonly_cards_attack_fixtures(self) -> None:
        fx = json.loads(L3_ATTACKS_FIXTURE.read_text(encoding="utf-8"))
        hygiene_fx = fx["global_rules_20_combo_hygiene"]
        cards_fx = fx["readonly_agent_cards_security"]
        for client, bleed_tokens in hygiene_fx["client_exclusive_tool_bleed_rules"].items():
            self.assertTrue(set(bleed_tokens).issubset(set(charter_check.CLIENT_EXCLUSIVE_TOOL_BLEED_RULES[client])), client)
        # 构造最小合规四端卡片集合并验证每类违规均被 _check_readonly_cards_contracts 精确捕获
        mesh_note = "禁止全量读取 .vtk、.cgns、.h5 巨型网格文件。"
        good_agy = (
            "---\nname: readonly-clean\nsubagent: true\nmainAgent: false\n"
            "inheritCustomizations: false\ninheritMcp: false\ntools: [read_file]\n---\n" + mesh_note
        ).encode("utf-8")
        good_agy_std = (
            "---\nname: readonly-auditor\nsubagent: true\nmainAgent: false\n"
            "inheritMcp: false\ntools: [read_file]\n---\n" + mesh_note
        ).encode("utf-8")
        agy_map = {
            "agents/readonly-auditor.md": good_agy_std,
            "agents/readonly-collaborator.md": good_agy_std,
            "agents/readonly-reader.md": good_agy_std,
            "agents/readonly-clean.md": good_agy,
        }
        self.assertEqual(charter_check._check_readonly_cards_contracts("antigravity", "posix", "full", agy_map), [])
        # Antigravity 漏写 inheritMcp: false、混入 search_web 或 readonly-clean 混入 CFD 算子词必须被拦截
        bad_agy_map = dict(agy_map)
        bad_agy_map["agents/readonly-reader.md"] = (
            "---\nname: readonly-reader\nsubagent: true\nmainAgent: false\ntools: [read_file, search_web]\n---\n" + mesh_note
        ).encode("utf-8")
        bad_agy_map["agents/readonly-clean.md"] = good_agy + f"\n检查 {cards_fx['all_cards_massive_mesh_gate']['readonly_clean_domain_agnostic_gate']['forbidden_cfd_pde_discrete_operator_terms'][0]} 通量\n".encode("utf-8")
        agy_issues = "\n".join(charter_check._check_readonly_cards_contracts("antigravity", "posix", "full", bad_agy_map))
        self.assertIn("inheritMcp: false", agy_issues)
        self.assertIn("search_web", agy_issues)
        self.assertIn("领域无关", agy_issues)
        # Codex 硬编码 gpt-6.3-astra 必须被拦截
        codex_card = f'name = "readonly-auditor"\ndescription = "ro"\nsandbox_mode = "read-only"\ndeveloper_instructions = """{mesh_note}"""\n'.encode("utf-8")
        codex_map = {f"agents/{c}.toml": codex_card for c in cards_fx["card_names"]}
        self.assertEqual(charter_check._check_readonly_cards_contracts("codex", "posix", "full", codex_map), [])
        bad_codex = dict(codex_map)
        bad_codex["agents/readonly-auditor.toml"] = b'model = "gpt-6.3-astra"\n' + codex_card
        self.assertTrue(any("继承父会话模型" in it for it in charter_check._check_readonly_cards_contracts("codex", "posix", "full", bad_codex)))
        # Claude 缺少 8 项禁用工具或 maxTurns != 35 必须被拦截
        dis_str = ", ".join(cards_fx["claude_all_4_cards"]["required_disallowed_tools"])
        claude_card = f"---\nname: ro\ntools: Read, Grep, Glob\ndisallowedTools: {dis_str}\npermissionMode: dontAsk\nmaxTurns: 35\n---\n{mesh_note}\n".encode("utf-8")
        claude_clean = f"---\nname: ro\ntools: Read, Grep, Glob\ndisallowedTools: {dis_str}\npermissionMode: dontAsk\nmaxTurns: 35\nomitClaudeMd: true\n---\n{mesh_note}\n".encode("utf-8")
        claude_map = {f"agents/{c}.md": (claude_clean if c == "readonly-clean" else claude_card) for c in cards_fx["card_names"]}
        self.assertEqual(charter_check._check_readonly_cards_contracts("claude", "posix", "full", claude_map), [])
        bad_claude = dict(claude_map)
        bad_claude["agents/readonly-auditor.md"] = f"---\nname: ro\ntools: Read, Grep, Glob\ndisallowedTools: Write, Edit\npermissionMode: dontAsk\nmaxTurns: 20\n---\n{mesh_note}\n".encode("utf-8")
        c_issues = "\n".join(charter_check._check_readonly_cards_contracts("claude", "posix", "full", bad_claude))
        self.assertIn("WebSearch", c_issues)
        self.assertIn("maxTurns 必须为 35", c_issues)
        # OpenCode 使用已废弃 permissions 数组或缺少 *.pem / *.key 必须被拦截
        oc_base = (
            '---\ndescription: "ro"\nmode: subagent\npermission:\n  "*": deny\n  read:\n    "*": allow\n'
            '    "*.env": deny\n    "*.env.*": deny\n    "*.env*": deny\n    "*.pem": deny\n    "*.key": deny\n'
            '    "*.vtk": deny\n    "*.cgns": deny\n    "*.h5": deny\n'
            '  grep: deny\n  glob: allow\n  edit: deny\n  bash: deny\n  webfetch: deny\n  task: deny\n'
            '  skill: allow\n---\n' + mesh_note
        ).encode("utf-8")
        oc_clean = oc_base.replace(b"mode: subagent\n", b"mode: all\nhidden: true\n").replace(b"skill: allow", b"skill: deny")
        oc_map = {
            "agents/readonly-auditor.md": oc_base,
            "agents/readonly-collaborator.md": oc_base,
            "agents/readonly-reader.md": oc_base,
            "agents/readonly-clean.md": oc_clean,
        }
        self.assertEqual(charter_check._check_readonly_cards_contracts("opencode", "posix", "full", oc_map), [])
        bad_oc = dict(oc_map)
        bad_oc["agents/readonly-auditor.md"] = (
            f'---\ndescription: "ro"\npermissions:\n  - action: "*"\n    resource: "*"\n    effect: deny\n---\n{mesh_note}\n'
        ).encode("utf-8")
        oc_issues = "\n".join(charter_check._check_readonly_cards_contracts("opencode", "posix", "full", bad_oc))
        self.assertIn("禁止使用已废弃键 permissions", oc_issues)
        self.assertIn("*.pem", oc_issues)

    def test_charter_docs_links_svg_script_ban_and_privacy_guards(self) -> None:
        real_docs = charter_check._check_docs_links_and_svgs(REPO_ROOT)
        self.assertTrue(real_docs["ok"], real_docs["issues"])
        self.assertEqual(real_docs["panorama_count"], 2)
        with tempfile.TemporaryDirectory(prefix="test-charter-svg-priv-") as tmp:
            sb = Path(tmp).resolve()
            (sb / "docs" / "assets").mkdir(parents=True)
            (sb / "CHARTER.md").write_text("# CHARTER\n~~~\n[example](fake.md)\n~~~\n"
                                             "````\n```\n````\n[broken](docs/missing.md)\n", encoding="utf-8")
            (sb / "AGENTS.md").write_bytes(b"# Huge\n" + (b"x" * 3600))
            (sb / "docs" / "assets" / "axiom-machine-panorama.svg").write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><script>alert(1)</script></svg>\n',
                encoding="utf-8",
            )
            (sb / "docs" / "assets" / "runtime-architecture-panorama.svg").write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><a href="https://evil.example.com">x</a></svg>\n',
                encoding="utf-8",
            )
            (sb / "docs" / "assets" / "runtime-architecture-panorama.html").write_text("<html></html>\n", encoding="utf-8")
            res_svg = charter_check._check_docs_links_and_svgs(sb)
            self.assertFalse(res_svg["ok"])
            joined = "\n".join(res_svg["issues"])
            self.assertIn("AGENTS.md UTF-8 字节数超限", joined)
            self.assertIn("docs/missing.md", joined)
            self.assertNotIn("fake.md", joined)
            self.assertIn("<script>", joined)
            self.assertIn("外链或脚本协议引用", joined)
            self.assertIn("runtime-architecture-panorama.html", joined)
            tok_sk = "sk-proj-" + ("Z" * 28)
            win_leak = "C:\\Users\\" + "secret_alice\\work"
            (sb / "leaked.md").write_text(f"中文紧贴{tok_sk}令牌与 {win_leak}\n", encoding="utf-8")
            priv = charter_check._check_privacy_and_redaction(sb)
            self.assertFalse(priv["ok"])
            p_joined = "\n".join(priv["issues"])
            self.assertIn("real_sk_token", p_joined)
            self.assertIn("windows_user_path", p_joined)

    def test_offline_scan_read_failures(self):
        with mock.patch.object(evolve.urllib.request, "urlopen", side_effect=IncompleteRead(b"abc")):
            self.assertEqual(evolve._fetch_url_text("https://example.org", retries=1), (None, "IncompleteRead"))
            self.assertEqual(evolve._extension_release("x.y", "vscode", offline=False)["error"], "IncompleteRead")
        with mock.patch.object(os, "fdopen", side_effect=PermissionError) as stream:
            self.assertEqual(evolve._read_asar_pkg_version(REPO_ROOT / "VERSION"), "")
            with self.assertRaises(OSError):
                os.fstat(stream.call_args.args[0])
        with (mock.patch.object(os, "name", "posix"), mock.patch.object(shutil, "which", return_value="dpkg-query"),
              mock.patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "1.2.3-rc.1-1"))):
            self.assertEqual(evolve._detect_linux_dpkg_version("pkg"), "1.2.3-rc.1")

    def test_scan_peer_structure_and_stages(self):
        for env, audit in (({}, {}), ({"clients": {"codex": None}}, {}), ({"clients": {}}, [1]),
                           ({"clients": {"codex": {"cli_installations": [{}, {}]}}}, {})):
            payload = {"environments": [{"system": "wsl", "ok": True, **env} if env else {}],
                       "upgrade_audit": audit, "adaptation_audit": {"ok": True}}
            with (mock.patch.object(os, "name", "nt"), mock.patch.object(probe, "safe_which", return_value="wsl"),
                  mock.patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, json.dumps(payload)))):
                peer = evolve._scan_wsl_peer(REPO_ROOT, app="codex", runtime_only=False, no_zotero=True)
                self.assertFalse(peer["ok"])
                self.assertFalse(peer["adaptation_ok"])
        with mock.patch.object(evolve, "_run_help_text", return_value="remote_control stable true\nmulti_agent removed true"):
            stages = evolve._probe_codex_feature_stages("codex")
            self.assertNotIn("remote_control", stages["removed"])
            self.assertNotIn("multi_agent", stages["deprecated"])
            self.assertIn("multi_agent", stages["removed"])
        audit = evolve.audit_client_adaptation(REPO_ROOT, {}, {}, help_overrides={"dsh": "  --profile  Deprecated"})
        self.assertTrue(audit["deprecated_flag_signals"])

    def test_compaction_precision_and_model_selection(self):
        self.assertEqual(evolve._parse_token_count("256.001k"), 256001)
        for val in ("NaN%", "Inf%", "9" * 309, 10**309):
            self.assertIsNone(evolve._parse_compaction_buffer_ratio(val))
        warnings = []
        evolve._audit_claude_agent_config({"claude_settings_tuning": {"auto_compact_window": "190000"}}, {}, [], warnings)
        self.assertIn("claude_auto_compact_headroom_low", [w["code"] for w in warnings])
        codex = {"present": True, "context_window": 500000}
        warnings = []
        evolve._audit_codex_agent_config({}, {}, {}, codex, [], None, warnings)
        self.assertLessEqual(warnings[0]["recommended"]["model_auto_compact_token_limit"], 425000)
        for order in ("ab", "ba"):
            models = {k: {"limit": {"context": 500000 if k == "a" else 1000000}} for k in order}
            cfg = {"present": True, "model": "openai/b", "providers": {"openai": {"models": models}},
                   "compaction": {"buffer": 100000}}
            warnings = []
            evolve._audit_opencode_agent_config({}, {}, cfg, [], warnings)
            self.assertIn("opencode_compaction_headroom_low", [w["code"] for w in warnings])

    def test_charter_rejects_invalid_imports_hooks_and_assets(self):
        imports = charter_check._imported_modules(REPO_ROOT / "runtime/abc/x.py", REPO_ROOT, ast.parse("from ... import core"))
        self.assertIn("<invalid_relative_import>", imports)
        tree = ast.parse("try:\n import runtime.l0_core.core\nexcept ModuleNotFoundError:\n import core")
        self.assertFalse(charter_check._has_deployed_dual_import_fallback(tree))
        for client, event in (("codex", "Stop"), ("antigravity", "PreInvocation"), ("claude", "UserPromptSubmit"),
                              ("codex", "PostToolUse")):
            config = render.render_hooks_json(client, "/bin/python", REPO_ROOT, platform_name="posix")
            if event == "PostToolUse":
                config["hooks"][event][0]["hooks"].clear()
            else:
                del config["hooks"][event]
            issues = charter_check._check_hook_config(json.dumps(config), client, "posix", client, "/bin/python", REPO_ROOT)
            self.assertTrue(any(event in i for i in issues))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for raw in ("{", "null", '{"source_extensions":[null]}', '{"project_files":[1,{}],"source_extensions":[]}'):
                (root / "asset-licenses.json").write_text(raw, encoding="utf-8")
                issues = charter_check._check_version_and_asset_manifest(root)["issues"]
                self.assertTrue(any("asset-licenses.json" in i for i in issues))
            (root / ".git").write_text("gitdir: C:\\Users\\" + "demo\\repo\n", encoding="utf-8")
            self.assertTrue(charter_check._check_privacy_and_redaction(root)["ok"])


def _check_with_replay(check):
    """每次在当前环境实际重放，避免跨工具链复用成功结果。"""
    return check(REPO_ROOT)


class TestCharterFullAndLeanMasterCheck(_AllowlistedSkipTestCase):
    def test_charter_h1_fixture_ids_and_results_offline(self) -> None:
        manifest_rel = "tests/fixtures/axioms/manifest.json"
        manifest = json.loads((REPO_ROOT / manifest_rel).read_bytes())
        expected = manifest["cases"]
        results = [
            {
                "case_id": row["case_id"], "ok": True, "rejected": row["expected_rejection"],
                "rejection_code": row["rejection_code"],
                "claim_status": (
                    "LOCK_BROKEN"
                    if row["expected_rejection"] is True and row["expected_claim_status"] == "REJECTED"
                    else row["expected_claim_status"]
                ),
                "delta_status": row["expected_delta_status"],
            }
            for row in expected
        ]
        self.assertEqual(len(results), 23)
        verify = {"ok": True, "lean_version": "4.36.0", "auditor_self_check": True}
        audit = {
            "ok": True, "lean_version": "4.36.0", "total_cases": 23, "passed_cases": 23,
            "anonymize_roundtrip_ok": True, "forged_olean_blocked": True, "failures": [],
        }

        def run(cmd, cwd, timeout):
            payload = audit if "--run-lean" in cmd else verify
            return subprocess.CompletedProcess(cmd, 0, json.dumps(payload), ""), ""

        with tempfile.TemporaryDirectory(prefix="test-charter-h1-") as tmp:
            repo = Path(tmp)
            for rel in ("template/skills/cae-axioms/lean/KernelMetaAudit.lean", "runtime/axioms/meta_audit.py"):
                (repo / rel).parent.mkdir(parents=True)
                shutil.copyfile(REPO_ROOT / rel, repo / rel)
            path = repo / manifest_rel
            path.parent.mkdir(parents=True)

            def check(rows, cases):
                path.write_bytes(json.dumps({**manifest, "cases": rows}).encode("utf-8"))
                audit["cases"] = cases
                with (
                    mock.patch.object(Path, "home", return_value=repo),
                    mock.patch.object(charter_check.shutil, "which", return_value="lean"),
                    mock.patch.object(charter_check, "_has_cli_token", return_value=True),
                    mock.patch.object(charter_check, "_run_checked_subprocess", side_effect=run),
                ):
                    return charter_check._check_axioms_and_lean_single_source(repo)

            good = check(expected, results[::-1])
            self.assertTrue(good["ok"], good["issues"])
            self.assertEqual(good["fixture_case_count"], 23)
            for source, rows in (("manifest", expected), ("audit", results)):
                renamed = {**rows[0], "case_id": "atk_01_unregistered"}
                for defect, changed in (
                    ("missing", rows[1:]), ("duplicate", rows + [rows[0]]),
                    ("extra", rows + [renamed]), ("renamed", [renamed, *rows[1:]]),
                ):
                    with self.subTest(source=source, defect=defect):
                        bad = check(changed, results) if source == "manifest" else check(expected, changed)
                        self.assertFalse(bad["ok"])
                        self.assertFalse(bad["lean_kernel_replayed"])
                        self.assertIn("atk_01_", str(bad["issues"]))
                key = "expected_rejection" if source == "manifest" else "rejected"
                for value, flag in (("false", True), (1, True), (0, False), (None, False)):
                    with self.subTest(field=key, value=value):
                        i = next(i for i, row in enumerate(rows) if row[key] is flag)
                        changed = rows.copy()
                        changed[i] = {**rows[i], key: value}
                        bad = check(changed, results) if source == "manifest" else check(expected, changed)
                        self.assertFalse(bad["ok"])
                        self.assertIn("rejected", str(bad["issues"]))
                        if source == "manifest" and flag:
                            self.assertIn("claim_status", str(bad["issues"]))
            for cid in ("atk_01_subtype", "atk_17_cmd_cap_overflow", "atk_18_bundled_delta_def"):
                with self.subTest(both_renamed=cid):
                    def rename(rows):
                        return [{**row, "case_id": "unknown"} if row["case_id"] == cid else row for row in rows]
                    bad = check(rename(expected), rename(results))
                    self.assertFalse(bad["ok"])
                    self.assertIn(cid, str(bad["issues"]))
            for key, value in (
                ("ok", 1), ("rejected", False), ("rejection_code", None),
                ("claim_status", "INDEPENDENT"), ("claim_status", "REJECTED"), ("delta_status", "UNWITNESSED"),
            ):
                with self.subTest(field=key, value=value):
                    bad = check(expected, [{**results[0], key: value}, *results[1:]])
                    self.assertFalse(bad["ok"])
                    self.assertIn(results[0]["case_id"], str(bad["issues"]))
            for field in ("claim_status", "delta_status"):
                with self.subTest(forbidden=field):
                    index = next(i for i, row in enumerate(results) if row["case_id"] == "pos_02_independent_strict_delta")
                    changed = expected.copy()
                    changed[index] = {**expected[index], f"forbidden_{field}es": [results[index][field]]}
                    bad = check(changed, results)
                    self.assertFalse(bad["ok"])
                    self.assertIn(results[index]["case_id"], str(bad["issues"]))

    def test_charter_private_key_headers_offline(self) -> None:
        pattern = dict(charter_check._PRIVACY_PATTERNS)["private_key_block"]
        for label in ("RSA-PSS PRIVATE KEY", "ECDSA-SK\tPRIVATE KEY"):
            with self.subTest(label=label):
                self.assertRegex("-----" + f"BEGIN {label}-----", pattern)

    def test_charter_norm4_fails_closed_without_lean_and_verifies_real_lean_436(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-nolean-home-") as fake_home:
            with (
                mock.patch.object(Path, "home", return_value=Path(fake_home)),
                mock.patch.object(charter_check.shutil, "which", return_value=None),
            ):
                missing_lean = charter_check._check_axioms_and_lean_single_source(REPO_ROOT)
            self.assertFalse(missing_lean["ok"])
            self.assertFalse(missing_lean["lean_kernel_replayed"])
        norm4 = _check_with_replay(charter_check._check_axioms_and_lean_single_source)
        self.assertTrue(norm4["ok"], norm4["issues"])
        self.assertTrue(norm4["lean_kernel_replayed"])
        self.assertEqual(norm4["fixture_case_count"], 23)

    def test_charter_master_check_all_eight_norms(self) -> None:
        report = _check_with_replay(charter_check.verify_charter)
        self.assertTrue(report["ok"], json.dumps(report, ensure_ascii=False, indent=2))
        self.assertEqual(report["passed_count"], 8)
        self.assertEqual(report["failed_checks"], [])

if __name__ == "__main__":
    unittest.main()
