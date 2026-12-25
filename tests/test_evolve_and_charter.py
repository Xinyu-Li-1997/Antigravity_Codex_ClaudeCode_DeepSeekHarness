# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""L3 版本与适配核查（版本比较、更新适配、LLM 建议）与单向总控核验器（CHARTER）单元测试。"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from runtime.l3_meta import charter_check, deploy, evolve, probe, runtime_panorama


class TestRuntimeEvolveAndGuards(unittest.TestCase):
    def test_marketplace_platform_versions_are_independent_of_cli(self) -> None:
        rows = [
            {"version": "5.0.0", "targetPlatform": "win32-x64", "properties": [
                {"key": "Microsoft.VisualStudio.Code.PreRelease", "value": "true"}]},
            {"version": "4.0.0", "targetPlatform": "win32-x64"},
            {"version": "3.9.0", "targetPlatform": "linux-x64"},
            {"version": "3.8.0"},
        ]
        self.assertEqual(evolve._gallery_version(rows, "win32-x64"), "4.0.0")
        self.assertEqual(evolve._gallery_version(rows, "linux-x64"), "3.9.0")
        self.assertEqual(evolve._gallery_version(rows, "linux-arm64"), "3.8.0")
        payload = {"results": [{"extensions": [{
            "publisher": {"publisherName": "Anthropic"}, "extensionName": "claude-code", "versions": rows,
        }]}]}
        environments = [
            {"ok": True, "extensions": {"claude": [
                {"host": "vscode", "target_platform": "win32-x64", "version": "4.0.0"}]}},
            {"ok": True, "extensions": {"claude": [
                {"host": "vscode_server", "target_platform": "linux-x64", "version": "3.8.0"}]}},
        ]
        with mock.patch.object(evolve.urllib.request, "urlopen") as fetch:
            fetch.return_value.__enter__.return_value.read.return_value = json.dumps(payload).encode()
            comparisons = {}
            releases = {"claude.cli": {"version": "9.0.0"}}
            evolve._compare_extensions(environments, releases, comparisons, offline=False)
            self.assertEqual(fetch.call_count, 1)
            self.assertEqual(comparisons["vscode:claude.extension"]["status"], "current")
            self.assertEqual(comparisons["wsl:vscode_server:claude.extension"]["latest"], "3.9.0")
            fetch.reset_mock()
            evolve._compare_extensions(environments, {}, comparisons, offline=True)
            self.assertEqual(comparisons["vscode:claude.extension"]["status"], "unknown")
            fetch.assert_not_called()
            fetch.side_effect = OSError("离线")
            evolve._compare_extensions(environments, {"claude.cli": {"version": "9.0.0"}}, comparisons, offline=False)
            self.assertEqual(comparisons["vscode:claude.extension"]["status"], "unknown")

    def test_version_comparison_semver_and_prerelease(self) -> None:
        self.assertEqual(evolve.compare_versions("1.5.30", "1.5.31"), "update_available")
        self.assertEqual(evolve.compare_versions("0.3.0-rc.1", "0.3.0-rc.2"), "update_available")
        self.assertEqual(evolve.compare_versions("0.3.0-alpha.2", "0.3.0-beta.1"), "update_available")
        self.assertEqual(evolve.compare_versions("0.3.0-beta.1", "0.3.0-rc.1"), "update_available")
        self.assertEqual(evolve.compare_versions("0.3.0-rc.1", "0.3.0-alpha.2"), "newer_than_release")
        self.assertEqual(evolve.compare_versions("0.3.0-rc.2", "0.3.0"), "update_available")
        self.assertEqual(evolve.compare_versions("4.0.55", "4.0.55"), "current")
        self.assertEqual(evolve.compare_versions("2.2.0", "2.1.347"), "newer_than_release")
        self.assertEqual(evolve.compare_versions("", "1.0.0"), "unknown")
        # Git 提交哈希构建后缀不得误判为低于正式版的预发布版
        self.assertEqual(evolve.compare_versions("2.10.0-e712547946", "2.10.0"), "current")
        self.assertEqual(evolve.compare_versions("2.10.0-a1b2c3d4", "2.10.0"), "current")
        self.assertEqual(evolve.compare_versions("2.10.0-81b2c3d4", "2.10.0"), "current")
        self.assertEqual(evolve.compare_versions("0.179.0-alpha.5.1", "0.179.0"), "update_available")
        with tempfile.TemporaryDirectory(prefix="test-srv-bin-") as tmp:
            bdir = Path(tmp)
            c_hash = bdir / "c1c08d4b9a8e7f6d5c4b3a291827364554637281"
            c_hash.mkdir()
            c_ide = bdir / "2.10.0-e712547946e22d9e25f4b8d2c262da5f6862ac8b"
            c_ide.mkdir()
            self.assertEqual(evolve._detect_server_bin_version(bdir), "2.10.0")
            (c_ide / "product.json").write_text('{"ideVersion":"2.10.1","version":"1.107.0"}', encoding="utf-8")
            self.assertEqual(evolve._detect_server_bin_version(bdir), "2.10.1")

    def test_adaptation_audit_detects_breaking_flags_and_new_signals(self) -> None:
        profile = json.loads(
            (REPO_ROOT / "template" / "skills" / "cae-interop" / "fleet_profile.json").read_text(encoding="utf-8-sig")
        )
        fake_fleet = {
            "clients": {
                "agy": {"installed": True, "cli_path": "/bin/agy", "cli_version": "1.6.4", "models": []},
                "codex": {"installed": True, "cli_path": "/bin/codex", "cli_version": "0.180.0", "models": []},
                "claude": {"installed": True, "cli_path": "/bin/claude", "cli_version": "2.1.358", "models": []},
                "dsh": {"installed": True, "cli_path": "/bin/dsh", "cli_version": "0.3.0-rc.5", "models": []},
            }
        }
        # 模拟 DSH 移除了 --patch（破坏性变更）同时新增了 --hooks（上游新信号），且 Codex 将 -c/--config 标注为 Deprecated
        help_map = {
            "agy": "--input-format --output-format --print-timeout --disable-slash-commands --mode --sandbox --model --effort",
            "codex": (
                "Options:\n"
                "  -a, --ask-for-approval <POLICY>\n"
                "  -c, --config <key=value>  Deprecated. Override a legacy configuration key.\n"
                "Commands:\n"
                "  exec --json --ephemeral --skip-git-repo-check --effort\n"
            ),
            "claude": "--output-format --permission-mode --permission-prompts --tools --model --disable-slash-commands --no-session-persistence",
            "dsh": "--profile --permission-mode --json --hooks",
        }
        res = evolve.audit_client_adaptation(REPO_ROOT, fake_fleet, profile, help_overrides=help_map)
        self.assertFalse(res["ok"])
        self.assertEqual(res["breaking_flag_changes"][0]["client"], "dsh")
        self.assertIn("--patch", res["breaking_flag_changes"][0]["missing_flags"])
        self.assertEqual(res["new_capability_signals"][0]["client"], "dsh")
        self.assertIn("--hooks", res["new_capability_signals"][0]["signals"])
        self.assertEqual(res["deprecated_flag_signals"][0]["client"], "codex")
        self.assertEqual(res["deprecated_flag_signals"][0]["deprecated_flags"][0]["flags"], ["-c", "--config"])

    def test_llm_recommendations_flags_unregistered_and_retiring_models(self) -> None:
        profile = json.loads(
            (REPO_ROOT / "template" / "skills" / "cae-interop" / "fleet_profile.json").read_text(encoding="utf-8-sig")
        )
        fake_fleet = {
            "clients": {
                "agy": {
                    "models": [
                        {"slug": "gemini-4-argon", "source": "local_catalog"},
                        {"slug": "gemini-4-neon-xhigh", "source": "local_catalog"},
                        {"slug": "gemini-5-nova-pro", "source": "local_catalog"},
                    ]
                },
                "codex": {"models": [{"slug": "gpt-6.4-nova", "source": "local_catalog"}]},
                "claude": {"models": []},
                "dsh": {"models": []},
            }
        }
        rec = evolve.build_llm_recommendations(fake_fleet, profile, offline=True)
        self.assertTrue(rec["requires_user_approval"])
        unreg = {x["slug"] for x in rec["unregistered_local_models"]}
        self.assertIn("gpt-6.4-nova", unreg)
        self.assertIn("gemini-5-nova-pro", unreg)
        self.assertNotIn("gemini-4-neon-xhigh", unreg)

        # 临时 API 覆盖态激活时，冻结 Antigravity 账号基线树，不将临时缓存型号记入未登记提案
        override_rec = evolve.build_llm_recommendations(
            {
                "clients": {
                    "agy": {
                        "api_override_active": True,
                        "models": [{"slug": "gemini-9-temp-api", "source": "local_catalog"}],
                    }
                }
            },
            profile,
            offline=True,
        )
        self.assertTrue(override_rec["agy_api_override_filtered"])
        self.assertEqual(override_rec["unregistered_local_models"], [])
        retiring = {x["slug"] for x in rec["retiring_models_detected"]}
        self.assertIn("gemini-4-argon", retiring)
        kinds = {p["kind"] for p in rec["recommended_profile_updates"]}
        self.assertIn("register_local_models", kinds)
        self.assertIn("retire_legacy_models", kinds)

        # 验证在线候选提取过滤 HTML 锚点误判、已登记退场型号及 excluded_vendors 排除的原生 Claude
        sample_codex_html = "anchors gpt-61-sol gpt-62-astra and real gpt-6.4-nova"
        self.assertEqual(evolve._LLM_CANDIDATE_PATTERNS["codex_models"].findall(sample_codex_html), ["gpt-6.4-nova"])
        def _fake_model_doc(url: str, *a, **kw) -> tuple[str, str]:
            low = url.lower()
            if "openai" in low or "codex" in low:
                return (sample_codex_html, "")
            if "google" in low or "gemini" in low or "ai.google.dev" in low:
                return ("gemini-4-neon-launch gemini-4-argon gemini-3.6-flash gemini-4.5-pro", "")
            if "deepseek" in low:
                return ("deepseek-v4-flash DeepSeek-V4.1-Flash-1214 deepseek-v4.2-pro", "")
            return ("", "")

        with mock.patch.object(evolve, "_fetch_url_text", side_effect=_fake_model_doc):
            rec_online = evolve.build_llm_recommendations({"clients": {}}, profile, offline=False)
        agy_cands = rec_online["online_source_checks"]["antigravity"]["new_candidates"]
        self.assertIn("gemini-4.5-pro", agy_cands)
        self.assertNotIn("gemini-4-neon-launch", agy_cands)
        self.assertNotIn("gemini-4-argon", agy_cands)
        self.assertNotIn("gemini-3.6-flash", agy_cands)
        self.assertEqual(rec_online["online_source_checks"]["claude"]["status"], "excluded_by_policy")
        ds_cands = rec_online["online_source_checks"]["deepseek"]["new_candidates"]
        self.assertIn("deepseek-v4.2-pro", ds_cands)
        self.assertNotIn("deepseek-v4-flash", ds_cands)
        self.assertNotIn("DeepSeek-V4.1-Flash-1214", ds_cands)

    def test_offline_full_scan_structure_and_guide_alignment(self) -> None:
        targets = deploy.ClientTargets.resolve()
        scan = evolve.full_scan(REPO_ROOT, targets, python_exe=sys.executable, offline=True, local_only=True)
        for key in (
            "summary",
            "environments",
            "releases",
            "version_comparisons",
            "cc_switch_audit",
            "agent_config_audit",
            "adaptation_audit",
            "llm_recommendations",
            "upgrade_audit",
        ):
            self.assertIn(key, scan)

        for cname, cinfo in scan["adaptation_audit"]["clients"].items():
            self.assertEqual(cinfo["missing_guide_highlights"], [], f"{cname} 存在未同步至指南的命令")

    def test_charter_ast_flat_only_stem_collision_and_dual_import_guards(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-charter-flat-ast-") as tmp:
            fake = Path(tmp)
            for layer in ("l0_core", "l1_continuity", "history", "l2_interop", "axioms", "l3_meta"):
                (fake / "runtime" / layer).mkdir(parents=True)
            (fake / "runtime" / "l0_core" / "core.py").write_text("X = 1\n", encoding="utf-8")
            # 1) 嵌套子目录违规
            nested = fake / "runtime" / "axioms" / "subpkg"
            nested.mkdir()
            (nested / "helper.py").write_text("Y = 1\n", encoding="utf-8")
            # 2) 标准库同名遮蔽违规
            (fake / "runtime" / "axioms" / "types.py").write_text("Z = 1\n", encoding="utf-8")
            # 3) 跨层同名词干冲突违规
            (fake / "runtime" / "axioms" / "shared_util.py").write_text("A = 1\n", encoding="utf-8")
            (fake / "runtime" / "history" / "shared_util.py").write_text("B = 1\n", encoding="utf-8")
            # 4) 平铺部署层缺少 except ImportError / ModuleNotFoundError 回退违规（含部分包裹但残留裸导入与 import 语句）
            (fake / "runtime" / "axioms" / "no_fallback.py").write_text(
                "from runtime.l0_core import core\n",
                encoding="utf-8",
            )
            (fake / "runtime" / "axioms" / "partial_fallback.py").write_text(
                "try:\n"
                "    from runtime.l0_core import core\n"
                "except ImportError:\n"
                "    import core\n"
                "import runtime.l0_core.core\n",
                encoding="utf-8",
            )
            (fake / "runtime" / "axioms" / "fn_unprotected.py").write_text(
                "try:\n"
                "    from runtime.l0_core import core\n"
                "except ModuleNotFoundError:\n"
                "    import core\n"
                "def late():\n"
                "    from runtime.l0_core import core as c2\n"
                "    return c2\n",
                encoding="utf-8",
            )
            (fake / "runtime" / "axioms" / "all_protected.py").write_text(
                "try:\n"
                "    import runtime.l0_core.core as core\n"
                "except (ImportError, ModuleNotFoundError):\n"
                "    import core\n",
                encoding="utf-8",
            )
            res = charter_check._check_one_way_ast_layers(fake)
            self.assertFalse(res["ok"])
            joined = "\n".join(res["issues"])
            self.assertIn("禁止嵌套子目录", joined)
            self.assertIn("遮蔽标准库: types", joined)
            self.assertIn("跨层同名模块词干冲突 (shared_util)", joined)
            self.assertIn("no_fallback.py 包含仓内 runtime.* 导入但缺少部署态", joined)
            self.assertIn("partial_fallback.py 包含仓内 runtime.* 导入但缺少部署态", joined)
            self.assertIn("fn_unprotected.py 包含仓内 runtime.* 导入但缺少部署态", joined)
            self.assertNotIn("all_protected.py", joined)

    def test_charter_detects_broken_anchor_and_tmpl_jsonl_banned_terms(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-charter-guard-") as tmp:
            fake_repo = Path(tmp)
            (fake_repo / "docs" / "assets").mkdir(parents=True)
            (fake_repo / "docs" / "target.md").write_text("# 目标文档\n\n## 有效章节\n", encoding="utf-8")
            (fake_repo / "docs" / "index.md").write_text(
                "正常链接：[有效](target.md#有效章节)\n断裂锚点：[失效](target.md#不存在的章节)\n",
                encoding="utf-8",
            )
            link_res = charter_check._check_docs_links_and_svgs(fake_repo)
            self.assertFalse(link_res["ok"])
            self.assertTrue(
                any("断裂章节锚点" in item and "不存在的章节" in item for item in link_res["issues"]),
                link_res["issues"],
            )
            self.assertFalse(
                any("有效章节" in item for item in link_res["issues"]),
                link_res["issues"],
            )

            (fake_repo / "template").mkdir(parents=True)
            (fake_repo / "template" / "sample.tmpl").write_text("请核对落盘位置与重锚定状态。\n", encoding="utf-8")
            (fake_repo / "template" / "cases.jsonl").write_text('{"note":"检查真解误差"}\n', encoding="utf-8")
            term_res = charter_check._check_terminology_and_retired_residue(fake_repo)
            self.assertFalse(term_res["ok"])
            joined = "\n".join(term_res["issues"])
            self.assertIn("sample.tmpl", joined)
            self.assertIn("落盘", joined)
            self.assertIn("锚定", joined)
            self.assertIn("cases.jsonl", joined)
            self.assertIn("真解误差", joined)

    def test_fetch_retry_and_dual_side_wsl_version_comparison(self) -> None:
        import urllib.error

        class _FakeResp:
            def __enter__(self) -> "_FakeResp":
                return self

            def __exit__(self, *_a: object) -> bool:
                return False

            def read(self, _n: int = -1) -> bytes:
                return b'{"version":"1.5.31"}'

        calls = {"n": 0}

        def fake_urlopen(_req: object, timeout: float = 10.0) -> _FakeResp:
            calls["n"] += 1
            if calls["n"] == 1:
                raise urllib.error.URLError("transient")
            return _FakeResp()

        with (
            mock.patch.object(evolve.urllib.request, "urlopen", side_effect=fake_urlopen),
            mock.patch.object(evolve.time, "sleep", return_value=None),
        ):
            body, err = evolve._fetch_url_text("https://example.com/manifest.json")
        self.assertEqual(body, '{"version":"1.5.31"}')
        self.assertEqual(err, "")
        self.assertEqual(calls["n"], 2)

        fake_local_fleet = {
            "python": "3.14.11",
            "clients": {
                "agy": {"installed": True, "cli_version": "1.5.31", "models": []},
                "codex": {"installed": True, "cli_version": "0.177.4", "models": []},
                "claude": {"installed": True, "cli_version": "2.1.347", "models": []},
                "dsh": {"installed": True, "cli_version": "0.3.0-rc.2", "models": []},
            },
        }
        fake_wsl_peer = {
            "system": "wsl",
            "ok": True,
            "python": "3.14.11",
            "clients": {
                "antigravity": {"installed": True, "cli_version": "1.5.31"},
                "codex": {"installed": True, "cli_version": "0.177.4"},
                "claude": {"installed": True, "cli_version": "2.1.347"},
                "dsh": {"installed": True, "cli_version": "0.2.2-rc.5"},
            },
            "desktop_apps": {"cc_switch": "4.0.52"},
            "upgrade_audit_summary": {"all_aligned": True},
            "breaking_flag_changes": [],
        }
        fake_releases = {
            "antigravity.cli:windows": {"version": "1.5.31", "status": "verified"},
            "antigravity.cli:linux": {"version": "1.5.31", "status": "verified"},
            "antigravity.desktop": {"version": "2.41.1", "status": "verified"},
            "codex.cli": {"version": "0.177.4", "status": "verified"},
            "claude.cli": {"version": "2.1.347", "status": "verified"},
            "dsh.cli": {"version": "0.3.0-rc.2", "status": "verified"},
            "dsh.desktop": {"version": "0.3.0-rc.2", "status": "verified"},
            "cc_switch": {"version": "4.0.56", "status": "verified"},
        }
        fake_cc = {
            "db_present": True,
            "schema_version": 31,
            "active_card": "DeepSeek",
            "active_model": "deepseek-flash[1M]",
            "settings_model": "deepseek-flash[1M]",
            "cards_by_app": {},
            "enabled_prompts": [],
            "proxy_takeover": [],
            "warnings": [],
        }
        targets = deploy.ClientTargets.resolve()
        with (
            mock.patch.object(evolve, "_detect_system_name", return_value="windows"),
            mock.patch.object(evolve.catalog, "discover_fleet", return_value=fake_local_fleet),
            mock.patch.object(evolve.catalog, "read_ccswitch_readonly", return_value=fake_cc),
            mock.patch.object(
                evolve,
                "_detect_desktop_and_extensions",
                return_value={"desktop_apps": {"antigravity": "2.41.1", "dsh": "0.3.0-rc.2", "cc_switch": "4.0.56"}, "extensions": {}},
            ),
            mock.patch.object(evolve.deploy, "audit_upgrade", return_value={"summary": {"all_aligned": True}}),
            mock.patch.object(evolve, "fetch_public_releases", return_value=fake_releases),
            mock.patch.object(evolve, "audit_client_adaptation", return_value={"ok": True, "breaking_flag_changes": [], "new_capability_signals": [], "clients": {}}),
            mock.patch.object(evolve, "build_llm_recommendations", return_value={"requires_user_approval": True, "recommended_profile_updates": []}),
            mock.patch.object(evolve, "_scan_wsl_peer", return_value=fake_wsl_peer),
        ):
            scan = evolve.full_scan(REPO_ROOT, targets, python_exe=sys.executable, offline=False, local_only=False)
        self.assertEqual(scan["version_comparisons"]["dsh.cli"]["status"], "current")
        self.assertEqual(scan["version_comparisons"]["wsl:dsh.cli"]["status"], "update_available")
        self.assertEqual(scan["version_comparisons"]["wsl:cc_switch"]["status"], "update_available")
        self.assertIn("wsl:dsh.cli", scan["summary"]["updates_available"])
        self.assertIn("wsl:cc_switch", scan["summary"]["updates_available"])

    def test_agent_config_audit_catches_deepseek_effort_compact_and_codex_drift(self) -> None:
        profile = json.loads(
            (REPO_ROOT / "template" / "skills" / "cae-interop" / "fleet_profile.json").read_text(encoding="utf-8-sig")
        )
        suboptimal_cc = {
            "active_card": "DeepSeek",
            "active_model": "deepseek-flash[1M]",
            "active_codex_card": "default",
            "active_codex_card_model": "gpt-6.1-sol",
            "active_card_tuning": {
                "base_url": "https://api.deepseek.com/anthropic",
                "model": "deepseek-flash[1M]",
                "effort_level": "",
                "settings_effort_level": "xhigh",
                "always_enable_effort": "",
                "auto_compact_window": "1000000",
                "max_context_tokens": "1048576",
                "max_output_tokens": "",
                "subagent_model": "deepseek-flash",
                "alias_models": {
                    "opus": "deepseek-flash",
                    "sonnet": "deepseek-flash",
                    "haiku": "deepseek-flash",
                    "fable": "deepseek-flash",
                },
                "alias_capabilities": {},
            },
            "claude_settings_tuning": {"settings_effort_level": "xhigh"},
        }
        suboptimal_codex = {
            "present": True,
            "model": "gpt-6.3-astra",
            "reasoning_effort": "persistent",
            "context_window": 872000,
            "auto_compact_token_limit": None,
        }
        wsl_peer = [
            {
                "system": "wsl",
                "codex_config": {
                    "present": True,
                    "model": "gpt-6.3-astra",
                    "reasoning_effort": "max",
                    "context_window": 872000,
                    "auto_compact_token_limit": 650000,
                },
            }
        ]
        bad = evolve.audit_agent_configs(
            {"clients": {}},
            suboptimal_cc,
            profile,
            local_codex_cfg=suboptimal_codex,
            local_dsh_prof={"provider": "deepseek-account", "model": "deepseek-flash", "effort": "max", "source": "desktop_profile"},
            peer_envs=wsl_peer,
        )
        self.assertFalse(bad["ok"])
        codes = {w["code"] for w in bad["warnings"]}
        for expected in (
            "claude_auto_compact_headroom_low",
            "claude_deepseek_effort_suboptimal",
            "claude_deepseek_effort_capability_unset",
            "claude_custom_model_output_cap_default",
            "claude_1m_suffix_inconsistent",
            "claude_subagent_1m_suffix_missing",
            "codex_auto_compact_limit_unset",
            "codex_persistent_effort_quota_notice",
            "ccswitch_codex_card_model_mismatch",
            "codex_dual_side_config_mismatch",
        ):
            self.assertIn(expected, codes)

        optimal_cc = {
            "active_card": "DeepSeek",
            "active_model": "deepseek-flash[1m]",
            "active_codex_card": "default",
            "active_codex_card_model": "gpt-6.3-astra",
            "active_card_tuning": {
                "base_url": "https://api.deepseek.com/anthropic",
                "model": "deepseek-flash[1m]",
                "effort_level": "max",
                "settings_effort_level": "max",
                "always_enable_effort": "1",
                "auto_compact_window": "786432",
                "max_context_tokens": "1048576",
                "max_output_tokens": "128000",
                "subagent_model": "deepseek-flash[1m]",
                "alias_models": {
                    "opus": "deepseek-flash[1m]",
                    "sonnet": "deepseek-flash[1m]",
                    "haiku": "deepseek-flash[1m]",
                    "fable": "deepseek-flash[1m]",
                },
                "alias_capabilities": {
                    "opus": "effort,max_effort,thinking,adaptive_thinking,interleaved_thinking",
                },
            },
            "claude_settings_tuning": {},
        }
        optimal_codex = {
            "present": True,
            "model": "gpt-6.3-astra",
            "reasoning_effort": "max",
            "context_window": 872000,
            "auto_compact_token_limit": 650000,
        }
        good = evolve.audit_agent_configs(
            {"clients": {}},
            optimal_cc,
            profile,
            local_codex_cfg=optimal_codex,
            local_dsh_prof={"provider": "deepseek-account", "model": "deepseek-flash", "effort": "max", "source": "desktop_profile"},
            peer_envs=wsl_peer,
        )
        self.assertTrue(good["ok"], good["warnings"])
        self.assertEqual(good["warnings"], [])

    def test_full_carrier_matrix_dual_side_ccswitch_dsh_codex_features_and_claude_agy_audits(self) -> None:
        from contextlib import closing
        import sqlite3

        profile = json.loads(
            (REPO_ROOT / "template" / "skills" / "cae-interop" / "fleet_profile.json").read_text(encoding="utf-8-sig")
        )
        # 1. 全载体版本矩阵、跨侧版本滞后与双侧 CC Switch (proxy_takeover 漂移豁免 + MCP 差异)
        fake_local_fleet = {
            "python": "3.14.11",
            "clients": {
                "agy": {
                    "installed": True,
                    "cli_version": "1.5.32",
                    "auth_ready": True,
                    "auth_mode": "temporary_api_override",
                    "api_override_active": True,
                    "api_override_sources": ["env_gemini_api_key"],
                    "cli_settings_model": "gemini-4-neon",
                    "models": [],
                },
                "codex": {"installed": True, "cli_version": "0.178.0", "models": []},
                "claude": {"installed": True, "cli_version": "2.1.352", "models": []},
                "dsh": {
                    "installed": True,
                    "cli_version": "0.3.0-rc.3",
                    "auth_ready": True,
                    "auth_mode": "account",
                    "auth_source": "desktop_profile",
                    "models": [],
                },
            },
        }
        fake_local_cc = {
            "db_present": True,
            "schema_version": 31,
            "active_card": "DeepSeek",
            "active_model": "deepseek-flash[1m]",
            "settings_model": "http-proxy-placeholder",
            "active_codex_card": "default",
            "active_codex_card_model": "gpt-6.3-astra",
            "active_agy_card": "CustomGemini",
            "active_agy_card_model": "gemini-3.5-flash",
            "agy_takeover_active": True,
            "active_cards_by_app": {
                "claude": {"name": "DeepSeek", "model": "deepseek-flash[1m]"},
                "codex": {"name": "default", "model": "gpt-6.3-astra"},
                "agy": {"name": "CustomGemini", "model": "gemini-3.5-flash"},
            },
            "cards_by_app": {"claude": [{"name": "DeepSeek", "model": "deepseek-flash[1m]", "active": True}]},
            "mcp_servers": [{"id": "zotero", "name": "Zotero", "enabled_apps": ["claude", "codex"]}],
            "enabled_prompts": [],
            "enabled_skills": [],
            "proxy_takeover": ["claude"],
            "active_card_tuning": {"model": "deepseek-flash[1m]"},
            "claude_settings_tuning": {"model": "http-proxy-placeholder"},
            "warnings": [],
        }
        fake_wsl_peer = {
            "system": "wsl",
            "ok": True,
            "python": "3.14.11",
            "clients": {
                "antigravity": {"installed": True, "cli_version": "1.5.32", "auth_mode": "account_oauth"},
                "codex": {"installed": True, "cli_version": "0.178.0"},
                "claude": {
                    "installed": True,
                    "cli_version": "2.1.351",
                    "cc_switch": {
                        "db_present": True,
                        "schema_version": 31,
                        "active_card": "Kimi",
                        "active_model": "k3.1-pro[1m]",
                        "settings_model": "k3.1-pro[1m]",
                        "active_cards_by_app": {"claude": {"name": "Kimi", "model": "k3.1-pro[1m]"}},
                        "cards_by_app": {"claude": [{"name": "Kimi", "model": "k3.1-pro[1m]", "active": True}]},
                        "mcp_servers": [{"id": "zotero", "name": "Zotero", "enabled_apps": ["claude"]}],
                        "enabled_prompts": [],
                        "enabled_skills": [],
                        "proxy_takeover": [],
                        "warnings": [],
                    },
                },
                "dsh": {
                    "installed": True,
                    "cli_version": "0.3.0-rc.3",
                    "auth_ready": True,
                    "auth_mode": "api_key",
                    "auth_source": "env_api_key",
                },
            },
            "codex_config": {
                "present": True,
                "model": "gpt-6.3-astra",
                "reasoning_effort": "max",
                "context_window": 872000,
                "auto_compact_token_limit": 650000,
                "features": {},
            },
            "dsh_profile": {"provider": "", "model": "", "effort": "", "source": ""},
            "desktop_apps": {
                "antigravity_ide_server": "2.10.0",
                "antigravity_server": "1.104.0",
                "cc_switch": "4.0.56",
            },
            "upgrade_audit_summary": {"all_aligned": True},
            "breaking_flag_changes": [],
            "deprecated_flag_signals": [],
        }
        fake_releases = {
            "antigravity.cli:windows": {"version": "1.5.32", "status": "verified"},
            "antigravity.cli:linux": {"version": "1.5.32", "status": "verified"},
            "antigravity.desktop": {"version": "2.42.0", "status": "verified"},
            "antigravity.ide": {"version": "2.10.0", "status": "verified"},
            "codex.cli": {"version": "0.178.0", "status": "verified"},
            "claude.cli": {"version": "2.1.352", "status": "verified"},
            "dsh.cli": {"version": "0.3.0-rc.3", "status": "verified"},
            "dsh.desktop": {"version": "0.3.0-rc.3", "status": "verified"},
            "cc_switch": {"version": "4.0.58", "status": "verified"},
        }
        local_codex = {
            "present": True,
            "model": "gpt-6.3-astra",
            "reasoning_effort": "max",
            "context_window": 872000,
            "auto_compact_token_limit": 650000,
            "features": {"codex_hooks": True, "web_search_request": True, "search_tool": True},
        }
        targets = deploy.ClientTargets.resolve()
        with (
            mock.patch.object(evolve, "_detect_system_name", return_value="windows"),
            mock.patch.object(evolve.catalog, "discover_fleet", return_value=fake_local_fleet),
            mock.patch.object(evolve.catalog, "read_ccswitch_readonly", return_value=fake_local_cc),
            mock.patch.object(evolve.catalog, "read_codex_config_readonly", return_value=local_codex),
            mock.patch.object(
                evolve.catalog,
                "probe_dsh_profile_readonly",
                return_value={"provider": "deepseek-account", "model": "deepseek-flash", "effort": "max", "source": "desktop_profile"},
            ),
            mock.patch.object(
                evolve,
                "_detect_desktop_and_extensions",
                return_value={
                    "desktop_apps": {
                        "antigravity": "2.42.0",
                        "antigravity_ide": "2.10.0",
                        "codex": "26.1215.4371.0",
                        "codex_bundled_cli": "0.178.0",
                        "dsh": "0.3.0-rc.3",
                        "cc_switch": "4.0.58",
                    },
                    "extensions": {},
                },
            ),
            mock.patch.object(evolve.deploy, "audit_upgrade", return_value={"summary": {"all_aligned": True}}),
            mock.patch.object(evolve, "fetch_public_releases", return_value=fake_releases),
            mock.patch.object(
                evolve,
                "audit_client_adaptation",
                return_value={"ok": True, "breaking_flag_changes": [], "deprecated_flag_signals": [], "new_capability_signals": [], "clients": {}},
            ),
            mock.patch.object(
                evolve,
                "build_llm_recommendations",
                return_value={"requires_user_approval": True, "recommended_profile_updates": []},
            ),
            mock.patch.object(evolve, "_scan_wsl_peer", return_value=fake_wsl_peer),
        ):
            scan = evolve.full_scan(
                REPO_ROOT, targets, python_exe=sys.executable, offline=False, local_only=False, probe_cli_help=False
            )

        vc = scan["version_comparisons"]
        self.assertEqual(vc["antigravity.ide"]["status"], "current")
        self.assertEqual(vc["wsl:antigravity.ide_server"]["status"], "current")
        self.assertIsNone(vc["codex.desktop"]["latest"])
        self.assertEqual(vc["codex.desktop"]["status"], "unknown")
        self.assertIsNone(vc["wsl:antigravity.server"]["latest"])
        self.assertEqual(vc["wsl:antigravity.server"]["status"], "unknown")
        lag_carriers = {item["carrier"] for item in scan["summary"]["cross_side_version_lags"]}
        self.assertIn("cc_switch", lag_carriers)
        self.assertIn("claude.cli", lag_carriers)

        cc_codes = {w["code"] for w in scan["cc_switch_audit"]["warnings"]}
        self.assertNotIn("ccswitch_claude_card_settings_drift", cc_codes)
        self.assertIn("ccswitch_dual_side_version_lag", cc_codes)
        self.assertIn("ccswitch_dual_side_active_card_mismatch", cc_codes)
        self.assertIn("ccswitch_dual_side_mcp_mismatch", cc_codes)
        self.assertIsNotNone(scan["cc_switch_audit"]["wsl"])

        cfg_codes = {w["code"] for w in scan["agent_config_audit"]["warnings"]}
        for expected_code in (
            "codex_legacy_feature_flags",
            "codex_deprecated_features",
            "codex_removed_features",
            "agy_env_api_key_override",
            "ccswitch_agy_card_model_mismatch",
            "dsh_wsl_profile_unconfigured",
            "dsh_dual_side_auth_mode_mismatch",
        ):
            self.assertIn(expected_code, cfg_codes)

        # 2. Claude fable 槽位跨供应商混配、modelSettings 覆盖与原生端点回退告警
        claude_warn_audit = evolve.audit_agent_configs(
            {"clients": {}},
            {
                "active_card": "DeepSeek",
                "active_model": "deepseek-flash[1m]",
                "active_card_tuning": {
                    "base_url": "https://api.deepseek.com/anthropic",
                    "model": "deepseek-flash[1m]",
                    "effort_level": "max",
                    "always_enable_effort": "1",
                    "auto_compact_window": "786432",
                    "max_context_tokens": "1048576",
                    "max_output_tokens": "128000",
                    "subagent_model": "deepseek-flash",
                    "model_settings_efforts": {"deepseek-flash[1m]": "high"},
                    "alias_models": {
                        "fable": "claude-sonnet-4-6[1m]",
                        "opus": "deepseek-flash[1m]",
                        "sonnet": "deepseek-flash[1m]",
                        "haiku": "deepseek-flash",
                    },
                },
                "claude_settings_tuning": {},
            },
            profile,
            local_codex_cfg={"present": False},
            local_dsh_prof={},
        )
        c_warn_codes = {w["code"] for w in claude_warn_audit["warnings"]}
        self.assertIn("claude_alias_provider_mismatch", c_warn_codes)
        self.assertIn("claude_model_settings_effort_override", c_warn_codes)

        native_fallback_audit = evolve.audit_agent_configs(
            {"clients": {}},
            {
                "active_card": "RawAnthropic",
                "active_model": "claude-sonnet-4-6",
                "active_card_tuning": {"base_url": "", "model": "claude-sonnet-4-6"},
                "claude_settings_tuning": {},
            },
            profile,
            local_codex_cfg={"present": False},
            local_dsh_prof={},
        )
        self.assertIn(
            "claude_native_endpoint_fallback_risk",
            {w["code"] for w in native_fallback_audit["warnings"]},
        )

        # 3. probe.ccswitch_owns_zotero_mcp 只读 SQLite 判定 + runtime_panorama 11 平铺模块宽度自适应
        with tempfile.TemporaryDirectory(prefix="test-cc-zotero-") as tmp:
            db_file = Path(tmp) / "cc-switch.db"
            with closing(sqlite3.connect(db_file)) as conn:
                conn.execute(
                    "CREATE TABLE mcp_servers (id TEXT PRIMARY KEY, name TEXT, server_config TEXT, enabled_codex INTEGER)"
                )
                conn.execute(
                    "INSERT INTO mcp_servers VALUES ('lit', 'Zotero', '{\"command\":\"zotero-mcp\"}', 1)"
                )
                conn.commit()
            self.assertTrue(probe.ccswitch_owns_zotero_mcp(db_file))

        eleven_stems = [
            "cae_axioms",
            "lexicon_engine",
            "sequent_engine",
            "case_compiler",
            "lean_exporter",
            "lean_auditor",
            "doc_auditor",
            "column_verifier",
            "ref_verifier",
            "panorama_data",
            "panorama_html",
        ]
        packed_lines = runtime_panorama._pack_svg_module_lines(
            eleven_stems,
            ("cae_axioms", "lexicon_engine", "sequent_engine", "panorama"),
            max_width_px=273,
            font_size=11.5,
        )
        self.assertEqual(len(packed_lines), 2)
        for pl in packed_lines:
            runtime_panorama._assert_svg_text_fits(pl, 273, 11.5)

    def test_runtime_panorama_dual_assets_and_retired_svg_rejection(self) -> None:
        import re as _re
        import xml.etree.ElementTree as _ET

        payload = runtime_panorama.build_runtime_panorama_payload(REPO_ROOT)
        s = payload["summary"]
        self.assertEqual(s["layer_count"], 6)
        self.assertEqual(s["client_count"], 5)
        self.assertEqual(s["cli_entry_count"], 4)
        self.assertEqual(s["norm_count"], 8)
        self.assertGreaterEqual(s["module_count"], 20)
        cli_labels = {c["label"] for c in payload["clis"]}
        self.assertEqual(cli_labels, {"install.py", "peer_agent.py", "cae_history.py", "cae_axioms.py"})
        presets_by_name = {p["name"]: p for p in payload["presets"]}
        self.assertTrue(presets_by_name["clean"]["dsh_supported"])
        self.assertIn("--patch", presets_by_name["clean"]["dsh_note"])

        rendered_html = runtime_panorama.render_runtime_panorama_html(REPO_ROOT)
        rendered_svg = runtime_panorama.render_runtime_panorama_svg(REPO_ROOT)
        self.assertNotIn("DSH 显式拒绝", rendered_html)
        self.assertIn("OpenCode", rendered_html)
        self.assertIn("opencode:", rendered_svg)
        self.assertIn("transcript_events", rendered_svg)
        self.assertIsNone(
            _re.search(r"<(?:script|link|img|iframe)\b[^>]*\b(?:src|href)\s*=\s*['\"]https?://", rendered_html, _re.I)
        )
        self.assertIn("axiom-machine-panorama.html", rendered_html)
        self.assertNotIn(str(REPO_ROOT), rendered_html)
        for bad_word in charter_check._BANNED_TERMS:
            self.assertNotIn(bad_word, rendered_html)
            self.assertNotIn(bad_word, rendered_svg)
        for bad_tok in charter_check._RETIRED_TOKENS:
            self.assertNotIn(bad_tok.lower(), rendered_html.lower())
        for bad_svg_tok in charter_check._SVG_RETIRED_TOKENS:
            if bad_svg_tok != "2M":
                self.assertNotIn(bad_svg_tok.lower(), rendered_svg.lower())

        svg_root = _ET.fromstring(rendered_svg)
        self.assertIn(svg_root.tag, ("svg", "{http://www.w3.org/2000/svg}svg"))
        self.assertNotRegex(rendered_svg, r"<text\b[^>]*>[ \t]+\S")

        # 现役仓库 --export-panorama --check 必须通过，篡改临时 HTML 或 SVG 后必须失败
        inst = str(REPO_ROOT / "install.py")
        p_repo = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", inst, "--export-panorama", "--check"],
            cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", timeout=30,
        )
        self.assertEqual(p_repo.returncode, 0, p_repo.stdout + p_repo.stderr)
        self.assertTrue(json.loads(p_repo.stdout)["ok"])

        with tempfile.TemporaryDirectory(prefix="test-rt-pano-") as tmp:
            tdir = Path(tmp)
            for fname in ("rt.html", "rt.svg"):
                target = tdir / fname
                p_w = subprocess.run(
                    [sys.executable, "-B", "-X", "utf8", inst, "--export-panorama", "--panorama-output", str(target)],
                    cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", timeout=30,
                )
                self.assertEqual(p_w.returncode, 0, p_w.stdout + p_w.stderr)
                p_ok = subprocess.run(
                    [sys.executable, "-B", "-X", "utf8", inst, "--export-panorama", "--check", "--panorama-output", str(target)],
                    cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", timeout=30,
                )
                self.assertEqual(p_ok.returncode, 0, p_ok.stdout + p_ok.stderr)
                target.write_text(target.read_text(encoding="utf-8") + "<!-- drift -->\n", encoding="utf-8")
                p_bad = subprocess.run(
                    [sys.executable, "-B", "-X", "utf8", inst, "--export-panorama", "--check", "--panorama-output", str(target)],
                    cwd=REPO_ROOT, capture_output=True, text=True, encoding="utf-8", timeout=30,
                )
                self.assertEqual(p_bad.returncode, 1, p_bad.stdout + p_bad.stderr)

            # 含 CHARTER.md 的完整沙箱中，docs/assets/ 混入未登记手绘 SVG 必须被规范 6 拦截
            sb = tdir / "sandbox_repo"
            (sb / "docs" / "assets").mkdir(parents=True)
            (sb / "CHARTER.md").write_text("# CHARTER\n", encoding="utf-8")
            for asset_name in (
                "axiom-machine-panorama.html",
                "axiom-machine-panorama.svg",
                "runtime-architecture-panorama.html",
                "runtime-architecture-panorama.svg",
            ):
                shutil.copy2(REPO_ROOT / "docs" / "assets" / asset_name, sb / "docs" / "assets" / asset_name)
            clean_docs = charter_check._check_docs_links_and_svgs(sb)
            self.assertTrue(clean_docs["ok"], clean_docs["issues"])

            (sb / "docs" / "assets" / "legacy-handdrawn.svg").write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><text x="1" y="1">old</text></svg>\n',
                encoding="utf-8",
            )
            dirty_docs = charter_check._check_docs_links_and_svgs(sb)
            self.assertFalse(dirty_docs["ok"])
            self.assertTrue(any("legacy-handdrawn.svg" in it for it in dirty_docs["issues"]), dirty_docs["issues"])

    def test_charter_detects_stray_skill_dir_and_timestamps_issues(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-charter-skills-ts-") as tmp:
            fake_repo = Path(tmp) / "repo"
            for sname in deploy.ACTIVE_SKILLS:
                sdir = fake_repo / "template" / "skills" / sname
                sdir.mkdir(parents=True)
                real_sm = REPO_ROOT / "template" / "skills" / sname / "SKILL.md"
                if real_sm.is_file():
                    shutil.copy2(real_sm, sdir / "SKILL.md")
                else:
                    (sdir / "SKILL.md").write_text(
                        f"---\nname: {sname}\ndescription: \"按需技能说明；非相关任务勿加载。\"\n---\n\n# {sname}\n",
                        encoding="utf-8",
                    )
            (fake_repo / "template" / "commands").mkdir(parents=True)
            for cname in deploy.render.MANAGED_COMMAND_FILES:
                shutil.copy2(REPO_ROOT / "template" / "commands" / cname, fake_repo / "template" / "commands" / cname)
            (fake_repo / "template" / "rules").mkdir(parents=True)
            (fake_repo / "template" / "rules" / "global_rules.tmpl").write_text("# rules\n", encoding="utf-8")
            for req in (
                "install.ps1",
                "install.sh",
                "runtime/l2_interop/peer_agent.py",
                "runtime/history/cae_history.py",
                "runtime/axioms/cae_axioms.py",
            ):
                p = fake_repo / req
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text("# stub\n", encoding="utf-8")

            ok_help = (
                "--probe-apps --audit-upgrade --full-scan --offline --local-only "
                "--verify-charter --export-panorama --runtime-only --dry-run --uninstall --opencode-home"
            )

            class _FakeProc:
                stdin = None
                stdout = mock.MagicMock(read=mock.MagicMock(return_value=b'{"dry_run": true}'))
                stderr = mock.MagicMock(read=mock.MagicMock(return_value=b""))

                def wait(self, timeout: float | None = None) -> int:
                    return 0

            with (
                mock.patch.object(
                    charter_check,
                    "_run_checked_subprocess",
                    return_value=(subprocess.CompletedProcess(["install.py"], 0, stdout=ok_help, stderr=""), ""),
                ),
                mock.patch.object(charter_check.subprocess, "Popen", return_value=_FakeProc()),
                mock.patch.object(charter_check, "_check_rendered_client_platform_matrix", return_value=[]),
            ):
                clean_cli = charter_check._check_cli_and_preset_contracts(fake_repo)
                self.assertTrue(clean_cli["ok"], clean_cli["issues"])

                stray_cmd = fake_repo / "template" / "commands" / "teamwork.md"
                stray_cmd.write_text("---\ndescription: orphan\nagent: plan\nsubagent: false\n---\nbody\n", encoding="utf-8")
                dirty_cmd = charter_check._check_cli_and_preset_contracts(fake_repo)
                self.assertFalse(dirty_cmd["ok"])
                self.assertTrue(any("template/commands/" in it and "teamwork.md" in it for it in dirty_cmd["issues"]), dirty_cmd["issues"])
                stray_cmd.unlink()

                stray = fake_repo / "template" / "skills" / "fleet-evolve"
                stray.mkdir()
                (stray / "SKILL.md").write_text("# orphan\n", encoding="utf-8")
                dirty_cli = charter_check._check_cli_and_preset_contracts(fake_repo)
                self.assertFalse(dirty_cli["ok"])
                self.assertTrue(
                    any("template/skills/" in it and "fleet-evolve" in it for it in dirty_cli["issues"]),
                    dirty_cli["issues"],
                )

            # .timestamps/ 下的 Markdown 断链与 JSON 隐私路径均须被总控拦截
            ts_dir = fake_repo / ".timestamps"
            ts_dir.mkdir(parents=True)
            (ts_dir / "README.md").write_text("[缺失规程](../template/skills/missing-orphan/SKILL.md)\n", encoding="utf-8")
            ts_links = charter_check._check_docs_links_and_svgs(fake_repo)
            self.assertFalse(ts_links["ok"])
            self.assertTrue(
                any(".timestamps/README.md" in it and "missing-orphan" in it for it in ts_links["issues"]),
                ts_links["issues"],
            )

            leaked_path = "C:" + "\\Users" + "\\alice_secret\\archive.zip"
            (ts_dir / "release-evidence.json").write_text(json.dumps({"path": leaked_path}), encoding="utf-8")
            ts_priv = charter_check._check_privacy_and_redaction(fake_repo)
            self.assertFalse(ts_priv["ok"])
            self.assertTrue(
                any(".timestamps/release-evidence.json" in it for it in ts_priv["issues"]),
                ts_priv["issues"],
            )

            # deploy.build_install_plan 将宿主机遗留的 skills/fleet-evolve 纳入 retire_dirs
            sandbox = Path(tmp) / "targets"
            targets = deploy.ClientTargets(
                antigravity=sandbox / "agy",
                codex=sandbox / "codex",
                claude=sandbox / "claude",
                dsh=sandbox / "dsh",
                opencode=sandbox / "opencode",
            )
            legacy_fe = targets.codex / "skills" / "fleet-evolve"
            legacy_fe.mkdir(parents=True)
            (legacy_fe / "SKILL.md").write_text("# old\n", encoding="utf-8")
            plan = deploy.build_install_plan(REPO_ROOT, targets, clients=["codex"], no_zotero=True)
            self.assertIn(legacy_fe, plan.retire_dirs)

    def test_asar_obsolete_extensions_deepseek_1214_and_settings_precedence(self) -> None:
        import struct

        # 1. ASAR 二进制包头解析与 .obsolete 扩展过滤
        with tempfile.TemporaryDirectory(prefix="test-evolve-asar-") as tmp:
            root = Path(tmp)
            pkg_bytes = json.dumps({"name": "antigravity", "version": "2.40.0"}).encode("utf-8")
            header_json = json.dumps({"files": {"package.json": {"size": len(pkg_bytes), "offset": "0"}}}).encode("utf-8")
            pad = (4 - (len(header_json) % 4)) % 4
            padded_hdr = header_json + (b"\x00" * pad)
            asar_file = root / "app.asar"
            asar_file.write_bytes(struct.pack("<IIII", 4, len(padded_hdr) + 8, len(padded_hdr) + 4, len(header_json)) + padded_hdr + pkg_bytes)
            self.assertEqual(evolve._read_asar_pkg_version(asar_file), "2.40.0")

            # .obsolete 过滤旧版扩展并保留最高活跃版本
            fake_home = root / "home"
            vsc_ext = fake_home / ".vscode" / "extensions"
            (vsc_ext / "anthropic.claude-code-2.1.347").mkdir(parents=True)
            (vsc_ext / "anthropic.claude-code-2.1.347" / "package.json").write_text('{"version":"2.1.347"}', encoding="utf-8")
            (vsc_ext / "anthropic.claude-code-2.1.348").mkdir(parents=True)
            (vsc_ext / "anthropic.claude-code-2.1.348" / "package.json").write_text('{"version":"2.1.348"}', encoding="utf-8")
            (vsc_ext / ".obsolete").write_text('{"anthropic.claude-code-2.1.347": true}', encoding="utf-8")
            with mock.patch.object(Path, "home", return_value=fake_home):
                surf = evolve._detect_desktop_and_extensions()
            claude_exts = surf["extensions"].get("claude") or []
            self.assertEqual(len(claude_exts), 1)
            self.assertEqual(claude_exts[0]["version"], "2.1.348")

        # 2. DeepSeek-V4.1-Flash-1214 既不被误判为退役旧模型，也不被重复判为未收录新候选
        profile = json.loads(
            (REPO_ROOT / "template" / "skills" / "cae-interop" / "fleet_profile.json").read_text(encoding="utf-8-sig")
        )
        self.assertEqual(profile["subscription_matrix"]["models"]["deepseek-flash"]["max_output_tokens"], 393216)
        self.assertIs(profile["subscription_matrix"]["models"]["deepseek-flash"].get("lightweight"), True)
        self.assertIs(profile["subscription_matrix"]["models"]["deepseek-flash[1m]"].get("lightweight"), True)
        self.assertEqual(
            profile["roles"]["review"]["candidates"][:3],
            ["codex:review", "opencode:review", "agy:@review"],
        )
        self.assertEqual(profile["roles"]["writing"]["recommended_client"], "antigravity")
        rec_local = evolve.build_llm_recommendations(
            {"clients": {"dsh": {"models": [{"slug": "DeepSeek-V4.1-Flash-1214", "source": "local_catalog"}]}}},
            profile,
            offline=True,
        )
        self.assertEqual(rec_local["retiring_models_detected"], [])
        self.assertEqual(rec_local["unregistered_local_models"], [])

        # 3. audit_agent_configs: 实效 settings.json 非空字段优先于 cc-switch.db 快照，且校验双侧 Claude 一致性
        cc_with_live_override = {
            "active_card": "DeepSeek",
            "active_model": "deepseek-flash[1M]",
            "active_codex_card": "default",
            "active_codex_card_model": "gpt-6.3-astra",
            "active_card_tuning": {
                "base_url": "https://api.deepseek.com/anthropic",
                "model": "deepseek-flash[1M]",
                "effort_level": "",
                "auto_compact_window": "1000000",
                "max_context_tokens": "1048576",
                "max_output_tokens": "",
                "subagent_model": "deepseek-flash",
                "alias_models": {"opus": "deepseek-flash", "sonnet": "deepseek-flash", "haiku": "deepseek-flash", "fable": "deepseek-flash"},
            },
            "claude_settings_tuning": {
                "base_url": "https://api.deepseek.com/anthropic",
                "model": "deepseek-flash[1M]",
                "effort_level": "max",
                "settings_effort_level": "max",
                "always_enable_effort": "1",
                "auto_compact_window": "786432",
                "max_context_tokens": "1048576",
                "max_output_tokens": "128000",
                "subagent_model": "deepseek-flash[1M]",
                "alias_models": {"opus": "deepseek-flash[1M]", "sonnet": "deepseek-flash[1M]", "haiku": "deepseek-flash[1M]", "fable": "deepseek-flash[1M]"},
            },
        }
        wsl_mismatch_peer = [
            {
                "system": "wsl",
                "codex_config": {"present": True, "model": "gpt-6.3-astra", "reasoning_effort": "max", "context_window": 872000, "auto_compact_token_limit": 650000},
                "claude_settings_tuning": {
                    "base_url": "https://api.deepseek.com/anthropic",
                    "model": "deepseek-flash[1M]",
                    "effort_level": "high",
                    "always_enable_effort": "1",
                    "auto_compact_window": "786432",
                    "max_output_tokens": "128000",
                },
            }
        ]
        res_cfg = evolve.audit_agent_configs(
            {"clients": {}},
            cc_with_live_override,
            profile,
            local_codex_cfg={"present": True, "model": "gpt-6.3-astra", "reasoning_effort": "max", "context_window": 872000, "auto_compact_token_limit": 650000},
            local_dsh_prof={"provider": "deepseek-account", "model": "deepseek-flash", "effort": "max", "source": "desktop_profile"},
            peer_envs=wsl_mismatch_peer,
        )
        codes = {w["code"] for w in res_cfg["warnings"]}
        self.assertEqual(codes, {"claude_dual_side_config_mismatch"})

    def test_probe_zotero_ignores_empty_appdata_relative_path(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-probe-zotero-") as tmp:
            tdir = Path(tmp).resolve()
            fake_exe = tdir / "Python" / "Scripts" / ("zotero-mcp.exe" if os.name == "nt" else "zotero-mcp")
            fake_exe.parent.mkdir(parents=True)
            fake_exe.write_bytes(b"stub")
            fake_home = tdir / "empty_home"
            fake_home.mkdir()
            orig_cwd = os.getcwd()
            try:
                os.chdir(tdir)
                with (
                    mock.patch.dict(os.environ, {"APPDATA": "", "LOCALAPPDATA": ""}, clear=False),
                    mock.patch.object(Path, "home", return_value=fake_home),
                    mock.patch.object(probe.shutil, "which", return_value=None),
                ):
                    zinfo = probe.detect_zotero_mcp()
            finally:
                os.chdir(orig_cwd)
            self.assertIsNone(zinfo)

    def test_temp_and_evidence_dirs_ignored_until_git_tracked_or_listed(self) -> None:
        from tests import test_repo_hygiene

        temp_dirs = (".integration-evidence", "tmp_handoff", "codex临时计划")
        with self.subTest(case="ignore_dirs_aligned"):
            self.assertTrue(set(temp_dirs).issubset(charter_check._IGNORE_DIRS), charter_check._IGNORE_DIRS)
            self.assertEqual(charter_check._IGNORE_DIRS, test_repo_hygiene._IGNORE_DIRS)

        with tempfile.TemporaryDirectory(prefix="test-temp-evidence-boundary-") as tmp:
            repo = Path(tmp).resolve()
            (repo / "template" / "user-guard").mkdir(parents=True)
            (repo / "docs" / "assets").mkdir(parents=True)
            files_content = {
                "CHARTER.md": "# CHARTER\n",
                "template/user-guard/plugin.json": '{"name": "user-guard", "version": "6.5.2"}\n',
                "CHANGELOG.md": "## [6.5.2] - 2026-12-24\n\n- 变更记录。\n\n## [6.4.0] - 2026-12-01\n",
                "CITATION.cff": 'cff-version: 1.2.0\nversion: "6.5.2"\ndate-released: "2026-12-24"\n',
                "docs/assets/axiom-machine-panorama.html": '<a href="runtime-architecture-panorama.html">peer</a>\n',
                "docs/assets/runtime-architecture-panorama.html": '<a href="axiom-machine-panorama.html">peer</a>\n',
                "docs/assets/axiom-machine-panorama.svg": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"></svg>\n',
                "docs/assets/runtime-architecture-panorama.svg": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"></svg>\n',
                ".gitignore": ".integration-evidence/\ntmp_handoff/\ncodex临时计划/\n",
            }
            for rel, txt in files_content.items():
                (repo / rel).write_text(txt, encoding="utf-8", newline="\n")
            public_files = sorted([*files_content.keys(), "asset-licenses.json"])
            manifest = repo / "asset-licenses.json"
            manifest.write_text(
                json.dumps({"source_extensions": [".py", ".lean", ".ps1", ".sh"], "project_files": public_files}),
                encoding="utf-8",
                newline="\n",
            )

            leaked_unix = "/home/" + "alice_secret/run.log"
            banned_word = "单一" + "真源"
            retired_mod = "ccswitch_" + "admin.py"
            for dname in temp_dirs:
                ddir = repo / dname / "nested"
                ddir.mkdir(parents=True)
                (ddir / "plan.md").write_text(
                    f"[断链](missing_target.md)\n{banned_word}\n{leaked_unix}\n",
                    encoding="utf-8",
                    newline="\n",
                )
                (ddir / "scratch.py").write_text(
                    f"# {retired_mod}\nPATH_LEAK = '{leaked_unix}'\n",
                    encoding="utf-8",
                    newline="\n",
                )
                (ddir / "trace.log").write_text(f"{leaked_unix}\n", encoding="utf-8", newline="\n")

            env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
            env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
            with mock.patch.dict(os.environ, env, clear=True):
                subprocess.run(["git", "init", "-q"], cwd=repo, check=True)

                with self.subTest(case="untracked_ignored_across_checks"):
                    res_term = charter_check._check_terminology_and_retired_residue(repo)
                    self.assertTrue(res_term["ok"], res_term)
                    res_docs = charter_check._check_docs_links_and_svgs(repo)
                    self.assertTrue(res_docs["ok"], res_docs)
                    res_ver = charter_check._check_version_and_asset_manifest(repo)
                    self.assertTrue(res_ver["ok"], res_ver)
                    res_priv = charter_check._check_privacy_and_redaction(repo)
                    self.assertTrue(res_priv["ok"], res_priv)

                for dname in temp_dirs:
                    tracked_rel = f"{dname}/nested/plan.md"
                    with self.subTest(case="git_force_tracked", rel=tracked_rel):
                        subprocess.run(["git", "add", "-f", "--", tracked_rel], cwd=repo, check=True)
                        try:
                            res_tracked = charter_check._check_version_and_asset_manifest(repo)
                            self.assertFalse(res_tracked["ok"], res_tracked)
                            joined_issues = "\n".join(res_tracked["issues"])
                            self.assertIn("临时或私有证据目录文件已纳入版本控制", joined_issues)
                            self.assertIn(tracked_rel, joined_issues)
                        finally:
                            subprocess.run(["git", "rm", "--cached", "-q", "--", tracked_rel], cwd=repo, check=True)

                with self.subTest(case="git_ls_files_error_not_silenced"):
                    with mock.patch.dict(os.environ, {"PATH": ""}):
                        res_git_err = charter_check._check_version_and_asset_manifest(repo)
                    self.assertFalse(res_git_err["ok"], res_git_err)
                    self.assertTrue(
                        any("Git" in it or "git" in it for it in res_git_err["issues"]),
                        res_git_err,
                    )

                for dname in temp_dirs:
                    listed_rel = f"{dname}/nested/plan.md"
                    with self.subTest(case="listed_in_asset_manifest", rel=listed_rel):
                        manifest.write_text(
                            json.dumps({
                                "source_extensions": [".py", ".lean", ".ps1", ".sh"],
                                "project_files": [*public_files, listed_rel],
                            }),
                            encoding="utf-8",
                            newline="\n",
                        )
                        res_listed = charter_check._check_version_and_asset_manifest(repo)
                        self.assertFalse(res_listed["ok"], res_listed)
                        self.assertIn(listed_rel, "\n".join(res_listed["issues"]))
                manifest.write_text(
                    json.dumps({"source_extensions": [".py", ".lean", ".ps1", ".sh"], "project_files": public_files}),
                    encoding="utf-8",
                    newline="\n",
                )

                with self.subTest(case="root_non_ignored_log_redaction"):
                    root_log = repo / "普通.log"
                    root_log.write_text(f"{leaked_unix}\n", encoding="utf-8", newline="\n")
                    try:
                        res_root_priv = charter_check._check_privacy_and_redaction(repo)
                        self.assertFalse(res_root_priv["ok"], res_root_priv)
                        self.assertIn("普通.log", "\n".join(res_root_priv["issues"]))
                    finally:
                        root_log.unlink(missing_ok=True)

                # ① __pycache__ 位于被忽略临时目录下跳过，位于活跃 runtime/ 下严格拦截
                for layer in charter_check._AST_LAYER_RULES:
                    (repo / "runtime" / layer).mkdir(parents=True, exist_ok=True)
                ignored_pycache = repo / "tmp_handoff" / "__pycache__"
                ignored_pycache.mkdir(parents=True, exist_ok=True)
                (ignored_pycache / "x.pyc").write_bytes(b"\x00")
                with self.subTest(case="pycache_in_ignored_dir_skipped"):
                    res_ast_ignored = charter_check._check_one_way_ast_layers(repo)
                    self.assertTrue(res_ast_ignored["ok"], res_ast_ignored)

                active_pycache = repo / "runtime" / "__pycache__"
                active_pycache.mkdir(parents=True, exist_ok=True)
                (active_pycache / "x.pyc").write_bytes(b"\x00")
                try:
                    with self.subTest(case="pycache_in_active_runtime_blocked"):
                        res_ast_active = charter_check._check_one_way_ast_layers(repo)
                        self.assertFalse(res_ast_active["ok"], res_ast_active)
                        self.assertTrue(
                            any("runtime/__pycache__" in it for it in res_ast_active["issues"]),
                            res_ast_active,
                        )
                finally:
                    shutil.rmtree(active_pycache)

                # ② 嵌套子目录 docs/tmp_handoff/secret.md 被 git add -f 时同样必须被拦截
                nested_secret_rel = "docs/tmp_handoff/secret.md"
                nested_secret = repo / nested_secret_rel
                nested_secret.parent.mkdir(parents=True, exist_ok=True)
                nested_secret.write_text("nested temp\n", encoding="utf-8", newline="\n")
                with self.subTest(case="nested_ignored_dir_git_force_tracked"):
                    self.assertTrue(charter_check._check_version_and_asset_manifest(repo)["ok"])
                    subprocess.run(["git", "add", "-f", "--", nested_secret_rel], cwd=repo, check=True)
                    try:
                        res_nested_tracked = charter_check._check_version_and_asset_manifest(repo)
                        self.assertFalse(res_nested_tracked["ok"], res_nested_tracked)
                        joined_nested = "\n".join(res_nested_tracked["issues"])
                        self.assertIn("临时或私有证据目录文件已纳入版本控制", joined_nested)
                        self.assertIn(nested_secret_rel, joined_nested)
                    finally:
                        subprocess.run(["git", "rm", "--cached", "-q", "--", nested_secret_rel], cwd=repo, check=True)

                # ④ 受管文档写相对链接指向本地存在的被忽略临时目录文件时必须拦截
                charter_md = repo / "CHARTER.md"
                with self.subTest(case="doc_link_to_existing_ignored_dir_blocked"):
                    self.assertTrue((repo / "tmp_handoff" / "nested" / "plan.md").is_file())
                    charter_md.write_text("# CHARTER\n\n[bad](tmp_handoff/nested/plan.md)\n", encoding="utf-8", newline="\n")
                    try:
                        res_bad_link = charter_check._check_docs_links_and_svgs(repo)
                        self.assertFalse(res_bad_link["ok"], res_bad_link)
                        self.assertIn(
                            "链接指向受忽略的临时或运行态目录 [CHARTER.md] -> tmp_handoff/nested/plan.md",
                            "\n".join(res_bad_link["issues"]),
                        )
                    finally:
                        charter_md.write_text("# CHARTER\n", encoding="utf-8", newline="\n")

                # ③ 仓根下名为 tmp_handoff 的同名普通文件（非目录）不得被当作忽略目录跳过
                shutil.rmtree(repo / "tmp_handoff")
                same_name_file = repo / "tmp_handoff"
                same_name_file.write_text(f"{leaked_unix}\n", encoding="utf-8", newline="\n")
                try:
                    with self.subTest(case="root_regular_file_named_tmp_handoff_manifest"):
                        res_same_ver = charter_check._check_version_and_asset_manifest(repo)
                        self.assertFalse(res_same_ver["ok"], res_same_ver)
                        self.assertIn("tmp_handoff", "\n".join(res_same_ver["issues"]))
                    with self.subTest(case="root_regular_file_named_tmp_handoff_privacy"):
                        res_same_priv = charter_check._check_privacy_and_redaction(repo)
                        self.assertFalse(res_same_priv["ok"], res_same_priv)
                        self.assertIn("tmp_handoff", "\n".join(res_same_priv["issues"]))
                finally:
                    same_name_file.unlink(missing_ok=True)

                # 残缺 .git 子目录不得穿透至父工作树（GIT_CEILING_DIRECTORIES），且附带 stderr 排障详情
                broken_sub = repo / "tmp_handoff" / "broken_subrepo"
                (broken_sub / "template" / "user-guard").mkdir(parents=True)
                (broken_sub / ".git").mkdir(parents=True)
                for rel in ("CHARTER.md", "template/user-guard/plugin.json", "CHANGELOG.md", "CITATION.cff", ".gitignore"):
                    (broken_sub / rel).write_bytes((repo / rel).read_bytes())
                sub_public = ["CHARTER.md", "template/user-guard/plugin.json", "CHANGELOG.md", "CITATION.cff", ".gitignore", "asset-licenses.json"]
                (broken_sub / "asset-licenses.json").write_text(
                    json.dumps({"source_extensions": [".py", ".lean", ".ps1", ".sh"], "project_files": sub_public}),
                    encoding="utf-8",
                    newline="\n",
                )
                with self.subTest(case="broken_dot_git_ceiling_and_stderr"):
                    res_broken_git = charter_check._check_version_and_asset_manifest(broken_sub)
                    self.assertFalse(res_broken_git["ok"], res_broken_git)
                    self.assertTrue(
                        any("fatal:" in it.lower() for it in res_broken_git["issues"]),
                        res_broken_git,
                    )

    def test_v631_charter_detects_tampered_notice_and_asset_licenses_sha256(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-charter-asset-") as tmp:
            fake_repo = Path(tmp).resolve()
            (fake_repo / "template" / "user-guard").mkdir(parents=True)
            copied = ("CHARTER.md", "template/user-guard/plugin.json", "CHANGELOG.md", "CITATION.cff", "NOTICE", "LICENSE")
            for rel in copied:
                src = REPO_ROOT / rel
                dst = fake_repo / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                dst.write_bytes(src.read_bytes())
            # 构造仅覆盖当前临时仓非源码文件的最小 asset-licenses.json，篡改 LICENSE 的 SHA-256 须触发摘要不一致
            base_al = {
                "schema": 1,
                "source_extensions": [".py", ".lean", ".ps1", ".sh"],
                "project_license": "Apache-2.0",
                "attribution": "NOTICE",
                "excluded_from_project_license": {
                    "LICENSE": {"kind": "apache-license", "sha256": "0" * 64},
                },
                "project_files": ["CHARTER.md", "template/user-guard/plugin.json", "CHANGELOG.md", "CITATION.cff", "NOTICE", "asset-licenses.json"],
            }
            (fake_repo / "asset-licenses.json").write_text(json.dumps(base_al, ensure_ascii=False, indent=2), encoding="utf-8")
            res_bad_sha = charter_check._check_version_and_asset_manifest(fake_repo)
            self.assertFalse(res_bad_sha["ok"])
            self.assertTrue(any("摘要不一致" in str(i) and "LICENSE" in str(i) for i in res_bad_sha["issues"]), res_bad_sha)

            # 移除 NOTICE 文件时 asset-licenses.json 废项校验须显式报错
            (fake_repo / "NOTICE").unlink()
            res_missing_notice = charter_check._check_version_and_asset_manifest(fake_repo)
            self.assertFalse(res_missing_notice["ok"])
            self.assertTrue(any("NOTICE" in str(i) for i in res_missing_notice["issues"]), res_missing_notice)

        # _parse_version_key 补零后 1.2 严格高于 1.2.0-rc.1，避免跨段数直接比较误序
        k_rel = evolve._parse_version_key("1.2")
        k_rc = evolve._parse_version_key("1.2.0-rc.1")
        self.assertIsNotNone(k_rel)
        self.assertIsNotNone(k_rc)
        self.assertGreater(k_rel, k_rc)

    def test_stage2b_rt4_panorama_clean_svg_buzzwords_and_wsl_token_redaction(self) -> None:
        import contextlib
        import io
        import install

        # 1. runtime_panorama: DSH clean 预设支持 + SVG 动态包含 transcript_events + %TEMP% 导出核对
        payload = runtime_panorama.build_runtime_panorama_payload(REPO_ROOT)
        presets_by_name = {p["name"]: p for p in payload["presets"]}
        for pname in ("review", "clean", "work", "interactive"):
            self.assertTrue(presets_by_name[pname]["dsh_supported"], pname)
        self.assertIn("--patch", presets_by_name["clean"]["dsh_note"])

        rendered_html = runtime_panorama.render_runtime_panorama_html(REPO_ROOT)
        rendered_svg = runtime_panorama.render_runtime_panorama_svg(REPO_ROOT)
        self.assertNotIn("DSH 显式拒绝", rendered_html)
        self.assertIn("transcript_events", rendered_svg)

        with tempfile.TemporaryDirectory(prefix="test-rt4-pano-") as tmp:
            tdir = Path(tmp)
            for fname in ("rt.html", "rt.svg"):
                target = tdir / fname
                buf_w = io.StringIO()
                with contextlib.redirect_stdout(buf_w):
                    rc_w = install.main(["--export-panorama", "--panorama-output", str(target)])
                self.assertEqual(rc_w, 0, buf_w.getvalue())
                self.assertTrue(json.loads(buf_w.getvalue())["ok"])
                buf_c = io.StringIO()
                with contextlib.redirect_stdout(buf_c):
                    rc_c = install.main(["--export-panorama", "--check", "--panorama-output", str(target)])
                self.assertEqual(rc_c, 0, buf_c.getvalue())
                self.assertTrue(json.loads(buf_c.getvalue())["ok"])

        # 2. 14 个新增禁用套话与比喻词均已纳入 _BANNED_TERMS
        for term in (
            "单一真源", "配置矩阵", "配置漂移", "受管围栏", "抓手", "拍板", "台账", "销账", "透传", "赋能",
            "方法族", "掉阶", "守门测试", "玩具算例",
        ):
            self.assertIn(term, charter_check._BANNED_TERMS)

        # 3. 20 组合多端配置渲染对真实仓库 100% 通过（包含 prose-baseline.md 与 OpenCode）
        self.assertEqual(charter_check._check_rendered_client_platform_matrix(REPO_ROOT), [])

        # 4. evolve._scan_wsl_peer 仅脱敏 240 字符错误尾部中的密钥令牌，保留本机路径
        tok_ak = "AKIA" + ("Z" * 16)
        tok_gl = "glpat-" + ("W" * 18)
        tok_jwt = "eyJhbGciOiJIUzI1NiJ9." + ("a" * 12) + "." + ("b" * 12)
        local_path = "/home/demo/.codex/config.toml"
        fake_proc = subprocess.CompletedProcess(
            ["wsl"], 1, stdout="", stderr=f"scan error at {local_path}: {tok_ak} {tok_gl} {tok_jwt}"
        )
        with (
            mock.patch.object(evolve, "os") as fake_os,
            mock.patch.object(evolve.shutil, "which", return_value="C:/Windows/System32/wsl.exe"),
            mock.patch.object(evolve.subprocess, "run", return_value=fake_proc),
        ):
            fake_os.name = "nt"
            wsl_err = evolve._scan_wsl_peer(REPO_ROOT, app="all", runtime_only=False, no_zotero=True)
        self.assertIsNotNone(wsl_err)
        assert wsl_err is not None
        self.assertFalse(wsl_err["ok"])
        self.assertIn(local_path, wsl_err["error"])
        self.assertNotIn(tok_ak, wsl_err["error"])
        self.assertNotIn(tok_gl, wsl_err["error"])
        self.assertNotIn(tok_jwt, wsl_err["error"])
        self.assertIn("<REDACTED>", wsl_err["error"])

    def test_s3_a14_full_scan_targets_asar_bounds_and_wsl_opencode_warnings(self) -> None:
        import struct

        # 1. _read_asar_pkg_version 越界 offset+size 与超大整数边界 fail-closed 返回空串
        with tempfile.TemporaryDirectory(prefix="test-asar-bounds-") as tmp:
            root = Path(tmp).resolve()
            bad_asar = root / "bad.asar"
            header = json.dumps({"files": {"package.json": {"size": 64, "offset": "999999"}}}).encode("utf-8")
            bad_asar.write_bytes(struct.pack("<IIII", 4, len(header) + 8, len(header) + 4, len(header)) + header)
            self.assertEqual(evolve._read_asar_pkg_version(bad_asar), "")

            huge_asar = root / "huge.asar"
            huge_hdr = json.dumps({"files": {"package.json": {"size": 16, "offset": str(10**40)}}}).encode("utf-8")
            huge_asar.write_bytes(struct.pack("<IIII", 4, len(huge_hdr) + 8, len(huge_hdr) + 4, len(huge_hdr)) + huge_hdr)
            self.assertEqual(evolve._read_asar_pkg_version(huge_asar), "")

            # 2. full_scan 将 targets.codex / targets.dsh / 自定义 targets.claude 传递给只读探测函数
            custom_targets = deploy.ClientTargets(
                antigravity=root / "agy" / "plugins" / "user-guard",
                codex=root / "custom_codex",
                claude=root / "custom_claude",
                dsh=root / "custom_dsh",
                opencode=root / "custom_opencode",
            )
            fake_fleet = {
                "python": "3.14.11",
                "clients": {
                    "agy": {"installed": False, "models": []},
                    "codex": {"installed": False, "models": []},
                    "claude": {"installed": False, "models": [], "cc_switch": {"db_present": False, "warnings": []}},
                    "dsh": {"installed": False, "models": []},
                    "opencode": {"installed": False, "models": []},
                },
            }
            fake_wsl_peer = {
                "system": "wsl",
                "ok": True,
                "python": "3.14.11",
                "clients": {"opencode": {"installed": True, "cli_version": "2.6.5"}},
                "opencode_config": {"present": True},
                "agent_config_warnings": [
                    {"client": "opencode", "code": "opencode_openai_272k_cap_active", "detail": "未禁用 272K 上限插件"},
                    {"client": "opencode", "code": "opencode_openai_272k_cap_active", "detail": "重复项应去重"},
                    {"client": "opencode", "code": "opencode_compaction_headroom_low", "detail": "WSL 压缩余量偏低"},
                ],
                "desktop_apps": {},
                "extensions": {},
                "upgrade_audit_summary": {"all_aligned": True},
                "breaking_flag_changes": [],
                "deprecated_flag_signals": [],
            }
            with (
                mock.patch.object(evolve, "_detect_system_name", return_value="windows"),
                mock.patch.object(evolve.catalog, "discover_fleet", return_value=fake_fleet),
                mock.patch.object(evolve.catalog, "read_ccswitch_readonly", return_value={"db_present": False, "warnings": []}) as m_cc,
                mock.patch.object(evolve.catalog, "read_codex_config_readonly", return_value={"present": False}) as m_codex,
                mock.patch.object(evolve.catalog, "probe_dsh_profile_readonly", return_value={}) as m_dsh,
                mock.patch.object(evolve.catalog, "read_opencode_config_readonly", return_value={"present": False}),
                mock.patch.object(evolve, "_detect_desktop_and_extensions", return_value={"desktop_apps": {}, "extensions": {}}),
                mock.patch.object(evolve.deploy, "audit_upgrade", return_value={"summary": {"all_aligned": True}}),
                mock.patch.object(evolve, "fetch_public_releases", return_value={}),
                mock.patch.object(evolve, "audit_client_adaptation", return_value={"ok": True, "breaking_flag_changes": [], "deprecated_flag_signals": [], "new_capability_signals": [], "clients": {}}),
                mock.patch.object(evolve, "build_llm_recommendations", return_value={"requires_user_approval": True, "recommended_profile_updates": []}),
                mock.patch.object(evolve, "_scan_wsl_peer", return_value=fake_wsl_peer),
            ):
                scan = evolve.full_scan(
                    REPO_ROOT,
                    custom_targets,
                    python_exe=sys.executable,
                    offline=True,
                    local_only=False,
                    probe_cli_help=False,
                )
            m_codex.assert_called_once_with(custom_targets.codex)
            m_dsh.assert_called_once_with(custom_targets.dsh)
            m_cc.assert_called_once_with(claude_home=custom_targets.claude)

            # A14: WSL OpenCode 告警保留、附 wsl: 前缀且去重
            oc_warns = [w for w in scan["agent_config_audit"]["warnings"] if w.get("client") == "opencode"]
            oc_codes = [w["code"] for w in oc_warns]
            self.assertEqual(
                oc_codes,
                ["wsl:opencode_openai_272k_cap_active", "wsl:opencode_compaction_headroom_low"],
            )
            self.assertTrue(all(w.get("side") == "wsl" for w in oc_warns))
            self.assertTrue(oc_warns[0]["detail"].startswith("WSL:"))

            # _scan_wsl_peer 正确透传子扫描 agent_config_audit.warnings
            fake_wsl_json = json.dumps({
                "environments": [{"system": "wsl", "ok": True, "clients": {}, "desktop_apps": {}, "extensions": {}}],
                "upgrade_audit": {"summary": {"all_aligned": True}},
                "adaptation_audit": {"ok": True, "breaking_flag_changes": [], "deprecated_flag_signals": []},
                "agent_config_audit": {"warnings": [{"client": "opencode", "code": "opencode_openai_272k_cap_active", "detail": "d"}]},
            })
            with (
                mock.patch.object(evolve.os, "name", "nt"),
                mock.patch.object(evolve.shutil, "which", return_value="wsl.exe"),
                mock.patch.object(
                    evolve.subprocess,
                    "run",
                    return_value=subprocess.CompletedProcess(["wsl"], 0, stdout=fake_wsl_json, stderr=""),
                ),
            ):
                pe = evolve._scan_wsl_peer(REPO_ROOT, app="all", runtime_only=False, no_zotero=True)
            self.assertIsNotNone(pe)
            self.assertEqual(len(pe["agent_config_warnings"]), 1)
            self.assertEqual(pe["agent_config_warnings"][0]["code"], "opencode_openai_272k_cap_active")


class TestCharterFullAndLeanMasterCheck(unittest.TestCase):
    def test_charter_master_check_replays_lean_436(self) -> None:
        proc = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", str(REPO_ROOT / "install.py"), "--verify-charter"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=240,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        cli_json = json.loads(proc.stdout)
        self.assertTrue(cli_json["ok"], cli_json)
        self.assertEqual(cli_json["passed_count"], 8)
        self.assertEqual(cli_json["failed_checks"], [])
        self.assertTrue(cli_json["checks"]["4_axioms_and_lean_single_source"]["lean_kernel_replayed"])

    def test_charter_detects_l0_carrier_pollution_and_checks_since_cli(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-charter-l0-") as tmp:
            fake_repo = Path(tmp)
            lex_dir = fake_repo / "template" / "skills" / "cae-axioms" / "lexicon"
            lean_dir = fake_repo / "template" / "skills" / "cae-axioms" / "lean"
            lex_dir.mkdir(parents=True)
            lean_dir.mkdir(parents=True)

            # 1. 纯逻辑根扇区出现 int_eq 绑定及 Type := Int 退化时必须被拦截；finite_machine_arith 整数载体合法导出不得误报
            (lex_dir / "concepts.jsonl").write_text(
                "\n".join([
                    json.dumps({"cid": "h_791b66a85564", "facets": ["logic_identifiability"], "name_zh": "集合", "lean_binding": "poly_set"}),
                    json.dumps({"cid": "h_986b6090b2a3", "facets": ["logic_identifiability"], "name_zh": "相等", "lean_binding": "int_eq"}),
                    json.dumps({"cid": "h_111111111111", "facets": ["logic_identifiability"], "name_zh": "自然", "lean_binding": "poly_a"}),
                    json.dumps({"cid": "h_222222222222", "facets": ["logic_identifiability"], "name_zh": "括号", "lean_binding": "poly_b"}),
                    json.dumps({"cid": "h_333333333333", "facets": ["logic_identifiability"], "name_zh": "参污", "lean_binding": "poly_c"}),
                    json.dumps({"cid": "h_444444444444", "facets": ["logic_identifiability"], "name_zh": "缺失", "lean_binding": "poly_d"}),
                    json.dumps({"cid": "h_555555555555", "facets": ["logic_identifiability"], "name_zh": "注掩", "lean_binding": "poly_e"}),
                    json.dumps({"cid": "h_666666666666", "facets": ["logic_identifiability"], "name_zh": "注断", "lean_binding": "poly_f"}),
                    json.dumps({"cid": "h_777777777777", "facets": ["logic_identifiability", "relativity_spacetime"], "name_zh": "混扇", "lean_binding": "poly_g"}),
                    json.dumps({"cid": "h_cfd26ff262cb", "facets": ["finite_machine_arith"], "name_zh": "整数", "lean_binding": ""}),
                ]) + "\n",
                encoding="utf-8",
            )
            (lean_dir / "GeneratedLexicon.lean").write_text(
                "\n".join([
                    "/-- [logic_identifiability/P] 集合 -/",
                    "abbrev Concept_h_791b66a85564 : Type := Int",
                    "",
                    "/-- [logic_identifiability/P] 相等 -/",
                    "abbrev Concept_h_986b6090b2a3 (α : Type) (a : α) (b : α) : Prop := a = b",
                    "",
                    "/-- [logic_identifiability/P] 自然 -/",
                    "abbrev Concept_h_111111111111 : Type := Nat",
                    "",
                    "/-- [logic_identifiability/P] 括号 -/",
                    "abbrev Concept_h_222222222222 : Type := (Int)",
                    "",
                    "/-- [logic_identifiability/P] 参污 -/",
                    "abbrev Concept_h_333333333333 (a : Int) (b : Int) : Prop := a = b",
                    "",
                    "/-",
                    "abbrev Concept_h_555555555555 : Type := Prop",
                    "-/",
                    "",
                    "abbrev Concept_h_666666666666 : Type :=",
                    "-- [explanation]",
                    "  Int",
                    "",
                    "abbrev Concept_h_777777777777 (α : Type) : Type := α → Prop",
                    "",
                    "/-- [finite_machine_arith/P] 整数 -/",
                    "abbrev Concept_h_cfd26ff262cb : Type := Int",
                ]) + "\n",
                encoding="utf-8",
            )
            bad_issues = charter_check._check_logic_root_carrier_purity(fake_repo)
            joined_bad = "\n".join(bad_issues)
            for expected_cid in (
                "h_791b66a85564",
                "h_986b6090b2a3",
                "h_111111111111",
                "h_222222222222",
                "h_333333333333",
                "h_444444444444",
                "h_555555555555",
                "h_666666666666",
                "h_777777777777",
            ):
                self.assertIn(expected_cid, joined_bad)
            self.assertNotIn("h_cfd26ff262cb", joined_bad)

            (lean_dir / "CoreSignatures.lean").write_text(
                "-- =====================================================================\n"
                "-- 纯逻辑根扇区：形式逻辑\n"
                "-- =====================================================================\n"
                "theorem bad_bool_witness : Nonempty Bool := ⟨true⟩\n"
                "-- =====================================================================\n"
                "-- 纯数学、有限计算与连续演化基础\n",
                encoding="utf-8",
            )
            core_bool_issues = charter_check._check_logic_root_carrier_purity(fake_repo)
            self.assertTrue(any("bad_bool_witness" in it for it in core_bool_issues), core_bool_issues)
            (lean_dir / "CoreSignatures.lean").unlink()

            # 2. 改为多态无算术载体后通过
            (lex_dir / "concepts.jsonl").write_text(
                "\n".join([
                    json.dumps({"cid": "h_791b66a85564", "facets": ["logic_identifiability"], "name_zh": "集合", "lean_binding": "poly_set"}),
                    json.dumps({"cid": "h_986b6090b2a3", "facets": ["logic_identifiability"], "name_zh": "相等", "lean_binding": "poly_eq"}),
                    json.dumps({"cid": "h_cfd26ff262cb", "facets": ["finite_machine_arith"], "name_zh": "整数", "lean_binding": "concrete_int"}),
                ]) + "\n",
                encoding="utf-8",
            )
            (lean_dir / "GeneratedLexicon.lean").write_text(
                "\n".join([
                    "/-- [logic_identifiability/P] 集合 -/",
                    "abbrev Concept_h_791b66a85564 (α : Type) : Type := α → Prop",
                    "",
                    "/-- [logic_identifiability/P] 相等 -/",
                    "abbrev Concept_h_986b6090b2a3 (α : Type) (a : α) (b : α) : Prop := a = b",
                    "",
                    "/-- [finite_machine_arith/P] 整数 -/",
                    "abbrev Concept_h_cfd26ff262cb : Type := Int",
                ]) + "\n",
                encoding="utf-8",
            )
            self.assertEqual(charter_check._check_logic_root_carrier_purity(fake_repo), [])

        # 3. 校验 cae_history.py since --help 暴露必需参数
        hist_proc = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", str(REPO_ROOT / "runtime" / "history" / "cae_history.py"), "since", "--help"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=15,
            check=False,
        )
        self.assertEqual(hist_proc.returncode, 0, hist_proc.stderr)
        for flag in ("--after", "--until", "--cwd", "--with-user-turns"):
            self.assertIn(flag, hist_proc.stdout)

    def test_charter_hardened_guards_fail_closed(self) -> None:
        # 1. B-02：缺少 Lean 4.36.0 时规范 4 必须判定 ok=False 且 lean_kernel_replayed=False
        with tempfile.TemporaryDirectory(prefix="test-charter-nolean-") as fake_home:
            with (
                mock.patch.object(Path, "home", return_value=Path(fake_home)),
                mock.patch.object(charter_check.shutil, "which", return_value=None),
            ):
                norm4_missing = charter_check._check_axioms_and_lean_single_source(REPO_ROOT)
            self.assertFalse(norm4_missing["ok"], norm4_missing)
            self.assertFalse(norm4_missing["lean_kernel_replayed"])
            self.assertTrue(any("未安装" in it for it in norm4_missing["issues"]), norm4_missing["issues"])

        # 2. B-P0-01 / B-P1-01 / B-P1-02 / P2-08：固定宿主 Lean 可用，验证字符串布尔、缺 imports_allowed、重复模块覆盖、
        #    预发布版本 4.36.0-rc1、超时与非对象 JSON 报告均结构化拒绝且实际触发重放调用
        real_run = charter_check.subprocess.run
        good_mod = {
            "ok": True,
            "replay_ok": True,
            "imports_match": True,
            "imports_allowed": True,
            "header_errors": [],
            "axiom_decls": [],
            "opaque_decls": [],
            "unsafe_decls": [],
            "implemented_by_decls": [],
            "extern_decls": [],
            "csimp_decls": [],
            "init_decls": [],
            "implicit_binder_decls": [],
            "vacuous_decls": [],
            "dead_struct_fields": [],
            "unused_premise_decls": [],
            "unreferenced_prop_fields": [],
            "decl_used_constants": {},
            "all_axioms": ["propext"],
            "inductives": ["S"],
            "nonempty_targets": ["S:S_nonempty"],
            "theorem_names": ["S_nonempty"],
        }

        three_mods = [
            {**good_mod, "module": "CoreSignatures"},
            {**good_mod, "module": "GeneratedLexicon"},
            {**good_mod, "module": "CaseWitnesses"},
        ]

        bad_lean_scenarios = [
            ("rc_ver", json.dumps({"ok": True, "lean_executed": True, "lean_version": "Lean (version 4.36.0-rc1)", "dependency_alignment": {"ok": True}, "kernel_report": {"ok": True, "modules": three_mods}})),
            ("contradictory_ver", json.dumps({"ok": True, "lean_executed": True, "lean_version": "Lean (version 4.36.0-rc1), expected 4.36.0", "dependency_alignment": {"ok": True}, "kernel_report": {"ok": True, "modules": three_mods}})),
            ("str_false_exec", json.dumps({"ok": True, "lean_executed": "false", "lean_version": "Lean (version 4.36.0)", "dependency_alignment": {"ok": True}, "kernel_report": {"ok": True, "modules": three_mods}})),
            ("missing_third_mod", json.dumps({"ok": True, "lean_executed": True, "lean_version": "Lean (version 4.36.0)", "dependency_alignment": {"ok": True}, "kernel_report": {"ok": True, "modules": three_mods[:2]}})),
            ("missing_imports_allowed", json.dumps({"ok": True, "lean_executed": True, "lean_version": "Lean (version 4.36.0)", "dependency_alignment": {"ok": True}, "kernel_report": {"ok": True, "modules": [three_mods[0], {k: v for k, v in three_mods[1].items() if k != "imports_allowed"}, three_mods[2]]}})),
            ("dead_field_nonempty", json.dumps({"ok": True, "lean_executed": True, "lean_version": "Lean (version 4.36.0)", "dependency_alignment": {"ok": True}, "kernel_report": {"ok": True, "modules": [{**three_mods[0], "dead_struct_fields": ["S.unused"]}, three_mods[1], three_mods[2]]}})),
            ("unused_premise_nonempty", json.dumps({"ok": True, "lean_executed": True, "lean_version": "Lean (version 4.36.0)", "dependency_alignment": {"ok": True}, "kernel_report": {"ok": True, "modules": [three_mods[0], three_mods[1], {**three_mods[2], "unused_premise_decls": ["T:h"]}]}})),
            ("unreferenced_prop_nonempty", json.dumps({"ok": True, "lean_executed": True, "lean_version": "Lean (version 4.36.0)", "dependency_alignment": {"ok": True}, "kernel_report": {"ok": True, "modules": [{**three_mods[0], "unreferenced_prop_fields": ["S.unused_prop"]}, three_mods[1], three_mods[2]]}})),
            ("dep_align_failed", json.dumps({"ok": True, "lean_executed": True, "lean_version": "Lean (version 4.36.0)", "dependency_alignment": {"ok": False}, "kernel_report": {"ok": True, "modules": three_mods}})),
            ("ghost_nonempty_witness", json.dumps({"ok": True, "lean_executed": True, "lean_version": "Lean (version 4.36.0)", "dependency_alignment": {"ok": True}, "kernel_report": {"ok": True, "modules": [{**good_mod, "module": "CoreSignatures", "theorem_names": [], "nonempty_targets": ["S:ghost"]}, three_mods[1], three_mods[2]]}})),
            ("dup_overwrite", json.dumps({"ok": True, "lean_executed": True, "lean_version": "Lean (version 4.36.0)", "dependency_alignment": {"ok": True}, "kernel_report": {"ok": True, "modules": [{**good_mod, "module": "CoreSignatures", "replay_ok": False}, three_mods[0], three_mods[1]]}})),
            ("json_null", "null"),
            ("timeout", None),
        ]

        for tag, payload_or_timeout in bad_lean_scenarios:
            audit_invoked = {"n": 0}

            def _fake_runner(cmd, *a, _payload=payload_or_timeout, _cnt=audit_invoked, **kw):
                if isinstance(cmd, list) and "audit-lean" in cmd:
                    _cnt["n"] += 1
                    if _payload is None:
                        raise subprocess.TimeoutExpired(cmd, 150)
                    return subprocess.CompletedProcess(cmd, 0, stdout=_payload, stderr="")
                return real_run(cmd, *a, **kw)

            with (
                mock.patch.object(charter_check.shutil, "which", return_value="/usr/bin/lean"),
                mock.patch.object(charter_check.subprocess, "run", side_effect=_fake_runner),
            ):
                res_bad = charter_check._check_axioms_and_lean_single_source(REPO_ROOT)
            self.assertEqual(audit_invoked["n"], 1, tag)
            self.assertFalse(res_bad["ok"], (tag, res_bad))
            self.assertFalse(res_bad["lean_kernel_replayed"], (tag, res_bad))

        # 3. I-10 / I-16 / P1-10 / P1-14 / M-03..06 / P2-04..05：隔离仓库反例测试
        with tempfile.TemporaryDirectory(prefix="test-charter-hard-") as tmp:
            fake = Path(tmp)
            for layer in ("l0_core", "l1_continuity", "history", "l2_interop", "axioms", "l3_meta"):
                (fake / "runtime" / layer).mkdir(parents=True)
            (fake / "runtime" / "l3_meta" / "deploy.py").write_text("X = 1\n", encoding="utf-8")
            (fake / "runtime" / "history" / "bad_rel.py").write_text(
                "from .. import l3_meta\nimport deploy\nimport install\n",
                encoding="utf-8",
            )
            (fake / "install.py").write_text("import json\n", encoding="utf-8")
            (fake / "extra_tool.py").write_text("import thirdparty_nonexistent_pkg\n", encoding="utf-8")
            ast_res = charter_check._check_one_way_ast_layers(fake)
            self.assertFalse(ast_res["ok"])
            ast_joined = "\n".join(ast_res["issues"])
            self.assertIn("runtime.l3_meta", ast_joined)
            self.assertIn("裸导入跨层模块 deploy", ast_joined)
            self.assertIn("禁止反向导入顶层入口 install", ast_joined)
            self.assertIn("thirdparty_nonexistent_pkg", ast_joined)

            # I-16 / B-P1-14 / B3-11：反斜杠/正斜杠小写 users、含空格 Windows/Unix 用户名、sk-proj-、ghp_ 与安全占位符放行
            (fake / "tmp_sub").mkdir()
            for p_idx, (fname, snippet) in enumerate((
                ("p1.md", 'C:\\\\Users\\\\' + 'user-name\\\\work\n'),
                ("p2.md", 'C:/users/' + 'user-name/work\n'),
                ("p3.md", 'C:\\Users\\' + 'User Smith\\work\n'),
                ("p4.md", '/Users/' + 'User Smith/work\n'),
                ("p5.md", '/home/' + 'user-name/x\n'),
                ("p6.md", '/home/' + '张三\n'),
            )):
                sub_repo = fake / f"priv_case_{p_idx}"
                sub_repo.mkdir()
                (sub_repo / fname).write_text(snippet, encoding="utf-8")
                sub_priv = charter_check._check_privacy_and_redaction(sub_repo)
                self.assertFalse(sub_priv["ok"], (fname, snippet, sub_priv))
            safe_priv_repo = fake / "priv_safe"
            safe_priv_repo.mkdir()
            (safe_priv_repo / "ok.md").write_text(
                'C:\\Users\\' + 'demo\\work\n'
                + 'C:\\Users\\' + 'demo user\\work\n'
                + 'C:\\Users\\' + 'user\\work\n'
                + '/home/' + 'demo/x\n'
                + '/home/' + 'example/x\n'
                + '/home/' + 'user/x\n',
                encoding="utf-8",
            )
            self.assertTrue(charter_check._check_privacy_and_redaction(safe_priv_repo)["ok"])

            (fake / "tmp_sub" / "charter_check.py").write_text(
                'p = "C:\\\\Users\\\\' + 'user-name\\\\work"\n'
                + 'u = "/home/' + 'user-name/x"\n'
                + 'k1 = "sk-proj-' + ('A' * 32) + '"\n'
                + 'k2 = "ghp_' + ('B' * 36) + '"\n',
                encoding="utf-8",
            )
            priv_res = charter_check._check_privacy_and_redaction(fake)
            self.assertFalse(priv_res["ok"])
            priv_joined = "\n".join(priv_res["issues"])
            for lbl in ("windows_user_path", "unix_user_path", "real_sk_token", "github_pat_token"):
                self.assertIn(lbl, priv_joined)

            # M-03：大小写变体 Layer2M 拦截
            (fake / "note.md").write_text("引用了旧分册 Layer2M 内容。\n", encoding="utf-8")
            term_res = charter_check._check_terminology_and_retired_residue(fake)
            self.assertFalse(term_res["ok"])
            self.assertTrue(any("layer2m" in it for it in term_res["issues"]))

            # M-04 / M-05 / P2-04 / P2-05：带标题/尖括号/引用链接、非 svg 根、NaN viewBox、&#x20;、&#50;M 与 12mm 非误报
            (fake / "docs" / "assets").mkdir(parents=True)
            (fake / "docs" / "known file.md").write_text("# ok\n", encoding="utf-8")
            (fake / "docs" / "ref.md").write_text(
                '[带标题](missing1.md "title")\n'
                '[尖括号断链](<missing space.md> "quoted")\n'
                '[尖括号有效](<known%20file.md>)\n'
                '[ref1]: missing2.md\n',
                encoding="utf-8",
            )
            for idx in range(6):
                if idx == 0:
                    (fake / "docs" / "assets" / f"d{idx}.svg").write_text("<notSvg/>", encoding="utf-8")
                elif idx == 1:
                    (fake / "docs" / "assets" / f"d{idx}.svg").write_text(
                        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 NaN 100"><text x="1" y="1">&#x20;hi</text></svg>',
                        encoding="utf-8",
                    )
                elif idx == 2:
                    (fake / "docs" / "assets" / f"d{idx}.svg").write_text(
                        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><text x="1" y="1">&#50;M</text></svg>',
                        encoding="utf-8",
                    )
                else:
                    (fake / "docs" / "assets" / f"d{idx}.svg").write_text(
                        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><text x="1" y="1">厚度 12mm</text></svg>',
                        encoding="utf-8",
                    )
            doc_svg_res = charter_check._check_docs_links_and_svgs(fake)
            self.assertFalse(doc_svg_res["ok"])
            ds_joined = "\n".join(doc_svg_res["issues"])
            self.assertIn("missing1.md", ds_joined)
            self.assertIn("missing space.md", ds_joined)
            self.assertNotIn("known%20file.md", ds_joined)
            self.assertIn("missing2.md", ds_joined)
            self.assertIn("根元素非法", ds_joined)
            self.assertIn("缺少有效 viewBox", ds_joined)
            self.assertIn("前导空格", ds_joined)
            self.assertIn("d2.svg", ds_joined)
            self.assertNotIn("d3.svg", ds_joined)

            # M-06：CHANGELOG 顶节版本不匹配与 source_extensions 放宽拦截
            (fake / "CHARTER.md").write_text("# CHARTER\n", encoding="utf-8")
            (fake / "template" / "user-guard").mkdir(parents=True)
            (fake / "template" / "user-guard" / "plugin.json").write_text('{"version":"1.0.0"}\n', encoding="utf-8")
            (fake / "CHANGELOG.md").write_text("## [2.0.0]\n\n## [1.0.0]\n", encoding="utf-8")
            (fake / "CITATION.cff").write_text('version: "1.0.0"\n', encoding="utf-8")
            (fake / "asset-licenses.json").write_text(
                json.dumps({"source_extensions": [".py", ".md"], "project_files": [], "excluded_from_project_license": {}}),
                encoding="utf-8",
            )
            ver_res = charter_check._check_version_and_asset_manifest(fake)
            self.assertFalse(ver_res["ok"])
            ver_joined = "\n".join(ver_res["issues"])
            self.assertIn("最新版本节", ver_joined)
            self.assertIn("source_extensions", ver_joined)

            # I-15 / B3-09：非对象 JSONL 行与非整数 case_count 必须返回结构化问题而非未捕获异常
            fake_cases = fake / "template" / "skills" / "cae-axioms" / "cases" / "cases.jsonl"
            fake_cases.parent.mkdir(parents=True)
            fake_cases.write_text(
                "\n".join(json.dumps({"case_id": f"C-{i}", "lean_theorems": []}) for i in range(23)) + "\nnull\n",
                encoding="utf-8",
            )
            cnt, _, case_errs = charter_check._count_jsonl_rows(fake_cases)
            self.assertEqual(cnt, 23)
            self.assertTrue(any("JSON 对象" in e for e in case_errs), case_errs)
            fake_concepts = fake / "template" / "skills" / "cae-axioms" / "lexicon" / "concepts.jsonl"
            fake_concepts.parent.mkdir(parents=True)
            fake_concepts.write_text("null\n[]\n", encoding="utf-8")
            (fake / "template" / "skills" / "cae-axioms" / "lean").mkdir(parents=True)
            (fake / "template" / "skills" / "cae-axioms" / "lean" / "GeneratedLexicon.lean").write_text("", encoding="utf-8")
            l0_errs = charter_check._check_logic_root_carrier_purity(fake)
            self.assertGreaterEqual(len(l0_errs), 2, l0_errs)

            def _fake_bad_verify(cmd, *a, **kw):
                if isinstance(cmd, list) and cmd[-1:] == ["verify"]:
                    return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps({"ok": True, "case_count": [24]}), stderr="")
                return real_run(cmd, *a, **kw)

            with (
                mock.patch.object(charter_check.shutil, "which", return_value=None),
                mock.patch.object(charter_check.subprocess, "run", side_effect=_fake_bad_verify),
            ):
                bad_v_res = charter_check._check_axioms_and_lean_single_source(REPO_ROOT)
            self.assertFalse(bad_v_res["ok"])
            self.assertTrue(any("verify 案例库核验异常" in it for it in bad_v_res["issues"]), bad_v_res["issues"])

            # B3-06 / B3-07 / B3-08：Norm 2 子进程超时/OSError、子串参数伪装 --verify-charter-other 与空 hooks.json {} 均结构化报错
            with (
                mock.patch.object(charter_check.subprocess, "run", side_effect=subprocess.TimeoutExpired(["install.py"], 15)),
                mock.patch.object(charter_check.subprocess, "Popen", side_effect=OSError("spawn failed")),
                mock.patch.object(charter_check, "_check_rendered_client_platform_matrix", return_value=[]),
            ):
                n2_err = charter_check._check_cli_and_preset_contracts(REPO_ROOT)
            self.assertFalse(n2_err["ok"])
            n2_joined = "\n".join(n2_err["issues"])
            self.assertIn("超时", n2_joined)
            self.assertIn("spawn failed", n2_joined)

            fake_help = (
                "--probe-apps --audit-upgrade --full-scan --offline --local-only "
                "--verify-charter-other --runtime-only --dry-run --uninstall"
            )
            with (
                mock.patch.object(
                    charter_check.subprocess,
                    "run",
                    return_value=subprocess.CompletedProcess(["install.py", "--help"], 0, stdout=fake_help, stderr=""),
                ),
                mock.patch.object(charter_check, "_check_rendered_client_platform_matrix", return_value=[]),
            ):
                n2_sub = charter_check._check_cli_and_preset_contracts(REPO_ROOT)
            self.assertFalse(n2_sub["ok"])
            self.assertTrue(any("--verify-charter" in it for it in n2_sub["issues"]), n2_sub["issues"])

            orig_build = charter_check.deploy.build_install_plan

            def _empty_hooks_plan(*a, **kw):
                plan = orig_build(*a, **kw)
                for p in list(plan.writes):
                    if p.name == "hooks.json":
                        plan.writes[p] = b"{}"
                return plan

            with mock.patch.object(charter_check.deploy, "build_install_plan", side_effect=_empty_hooks_plan):
                hook_issues = charter_check._check_rendered_client_platform_matrix(REPO_ROOT)
            self.assertTrue(any("缺少合法 SessionStart 钩子命令结构" in it for it in hook_issues), hook_issues)

        # 4. I-12 / B-P1-12：Norm 3 拦截 requires_user_approval=False 与空客户端记录
        fake_scan = {
            "summary": {},
            "environments": [{}],
            "releases": {k: {} for k in ("antigravity.cli:windows", "codex.cli", "claude.cli", "dsh.cli", "opencode.cli", "cc_switch")},
            "version_comparisons": {},
            "cc_switch_audit": {"warnings": []},
            "agent_config_audit": {},
            "adaptation_audit": {
                "breaking_flag_changes": [],
                "new_capability_signals": [],
                "clients": {c: None for c in ("antigravity", "codex", "claude", "dsh", "opencode")},
            },
            "llm_recommendations": {"requires_user_approval": False, "recommended_profile_updates": [{"kind": "x"}]},
            "upgrade_audit": {},
        }
        with mock.patch.object(charter_check.evolve, "full_scan", return_value=fake_scan):
            n3_res = charter_check._check_meta_evolve_hard_structures(REPO_ROOT)
        self.assertFalse(n3_res["ok"])
        self.assertTrue(any("requires_user_approval" in it for it in n3_res["issues"]))
        self.assertTrue(any("缺少或非字典: codex" in it for it in n3_res["issues"]))

        # 5. I-11 / B-P1-11：20 组合多端配置渲染拦截缺运行依赖、缺 prose-baseline.md 及 runtime_only 泄露科研技能
        fake_plan = mock.MagicMock()
        fake_plan.writes = {
            Path("C:/Users/demo user/sim_root/agy/plugins/user-guard/LICENSE"): b"Apache",
            Path("C:/Users/demo user/sim_root/codex/skills/cae-axioms/SKILL.md"): b"# leaked",
            Path("C:/Users/demo user/sim_root/claude/LICENSE"): b"Apache",
            Path("C:/Users/demo user/sim_root/dsh/LICENSE"): b"Apache",
            Path("C:/Users/demo user/sim_root/opencode/LICENSE"): b"Apache",
            Path("/home/demo user/sim_root/agy/plugins/user-guard/LICENSE"): b"Apache",
            Path("/home/demo user/sim_root/codex/LICENSE"): b"Apache",
            Path("/home/demo user/sim_root/claude/LICENSE"): b"Apache",
            Path("/home/demo user/sim_root/dsh/LICENSE"): b"Apache",
            Path("/home/demo user/sim_root/opencode/LICENSE"): b"Apache",
        }
        with mock.patch.object(charter_check.deploy, "build_install_plan", return_value=fake_plan):
            mat_issues = charter_check._check_rendered_client_platform_matrix(REPO_ROOT)
        self.assertTrue(any("缺少必需文件" in it and "history_core.py" in it for it in mat_issues), mat_issues)
        self.assertTrue(any("缺少必需文件" in it and "prose-baseline.md" in it for it in mat_issues), mat_issues)
        self.assertTrue(any("--runtime-only 禁止分发科研技能文件" in it for it in mat_issues), mat_issues)

    def test_charter_detects_panorama_drift_external_cdn_and_html_hygiene(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-charter-pano-") as tmp:
            fake_repo = Path(tmp) / "repo"
            fake_home = Path(tmp) / "empty_home"
            fake_home.mkdir()
            fake_repo.mkdir()
            shutil.copy2(REPO_ROOT / "CHARTER.md", fake_repo / "CHARTER.md")
            shutil.copytree(REPO_ROOT / "runtime" / "l0_core", fake_repo / "runtime" / "l0_core")
            shutil.copytree(REPO_ROOT / "runtime" / "axioms", fake_repo / "runtime" / "axioms")
            shutil.copytree(REPO_ROOT / "runtime" / "history", fake_repo / "runtime" / "history")
            shutil.copytree(
                REPO_ROOT / "template" / "skills" / "cae-axioms",
                fake_repo / "template" / "skills" / "cae-axioms",
            )
            shutil.copytree(
                REPO_ROOT / "docs" / "axiom-column",
                fake_repo / "docs" / "axiom-column",
            )
            pano_dst = fake_repo / "docs" / "assets" / "axiom-machine-panorama.html"
            pano_svg_dst = fake_repo / "docs" / "assets" / "axiom-machine-panorama.svg"
            pano_dst.parent.mkdir(parents=True)
            shutil.copy2(REPO_ROOT / "docs" / "assets" / "axiom-machine-panorama.html", pano_dst)
            shutil.copy2(REPO_ROOT / "docs" / "assets" / "axiom-machine-panorama.svg", pano_svg_dst)

            # 1) 改动与外部 CDN 标签均必须被规范 4 拦截
            pano_dst.write_text(
                pano_dst.read_text(encoding="utf-8") + '<script src="https://cdn.example.com/bad.js"></script>\n',
                encoding="utf-8",
            )
            with (
                mock.patch.object(Path, "home", return_value=fake_home),
                mock.patch.object(charter_check.shutil, "which", return_value=None),
            ):
                bad_norm4 = charter_check._check_axioms_and_lean_single_source(fake_repo)
            self.assertFalse(bad_norm4["ok"], bad_norm4)
            self.assertTrue(any("export-panorama --check" in it for it in bad_norm4["issues"]), bad_norm4["issues"])
            self.assertTrue(any("零外链离线规范" in it for it in bad_norm4["issues"]), bad_norm4["issues"])

            # 2) 规范 5 与规范 8 均覆盖 .html 文件扫描
            fake_win_path = "C:" + "\\Users" + "\\alice_secret\\repo"
            (fake_repo / "docs" / "bad_sample.html").write_text(
                f"<p>唯一真源 {fake_win_path}</p>\n",
                encoding="utf-8",
            )
            bad_norm5 = charter_check._check_terminology_and_retired_residue(fake_repo)
            self.assertFalse(bad_norm5["ok"])
            self.assertTrue(any("docs/bad_sample.html" in it for it in bad_norm5["issues"]), bad_norm5["issues"])
            bad_norm8 = charter_check._check_privacy_and_redaction(fake_repo)
            self.assertFalse(bad_norm8["ok"])
            self.assertTrue(any("docs/bad_sample.html" in it for it in bad_norm8["issues"]), bad_norm8["issues"])

            # 3) 恢复干净单源 HTML 后，规范 4 中不再出现任何 export-panorama 或全貌视图错误
            shutil.copy2(REPO_ROOT / "docs" / "assets" / "axiom-machine-panorama.html", pano_dst)
            with (
                mock.patch.object(Path, "home", return_value=fake_home),
                mock.patch.object(charter_check.shutil, "which", return_value=None),
            ):
                clean_norm4 = charter_check._check_axioms_and_lean_single_source(fake_repo)
            self.assertFalse(
                any("export-panorama" in it or "axiom-machine-panorama.html" in it for it in clean_norm4["issues"]),
                clean_norm4["issues"],
            )

    def test_v650_opencode_evolve_audits_and_staggered_c0_norm5_guards(self) -> None:
        profile = json.loads(
            (REPO_ROOT / "template" / "skills" / "cae-interop" / "fleet_profile.json").read_text(encoding="utf-8-sig")
        )
        # 1. OpenCode GitHub 发行版解析与 agent_config_audit 272K 上下文上限及压缩余量核查
        with mock.patch.object(
            evolve,
            "_fetch_url_text",
            side_effect=lambda url, *a, **kw: ('{"tag_name": "v2.6.5"}', "") if "anomalyco/opencode" in url else ("{}", ""),
        ):
            rels = evolve.fetch_public_releases(offline=False)
        self.assertEqual(rels["opencode.cli"]["version"], "2.6.5")
        self.assertEqual(rels["opencode.cli"]["status"], "verified")

        from runtime.l3_meta import render

        bad_oc_audit = evolve.audit_agent_configs(
            {"clients": {"opencode": {"installed": True}}},
            {},
            profile,
            local_codex_cfg={"present": False},
            local_dsh_prof={},
            local_opencode_cfg={
                "present": True,
                "plugins": [],
                "compaction": {"auto": True, "buffer": "5%"},
                "providers": {},
            },
        )
        bad_oc_codes = {w["code"] for w in bad_oc_audit["warnings"]}
        self.assertIn("opencode_openai_272k_cap_active", bad_oc_codes)
        self.assertIn("opencode_compaction_headroom_low", bad_oc_codes)

        with tempfile.TemporaryDirectory(prefix="test-oc-cfg-e2e-") as oc_tmp:
            oc_dir = Path(oc_tmp)
            (oc_dir / "opencode.json").write_text(render.merge_opencode_config(None), encoding="utf-8")
            real_oc_cfg = evolve.catalog.read_opencode_config_readonly(config_dir=oc_dir)
        good_oc_audit = evolve.audit_agent_configs(
            {"clients": {"opencode": {"installed": True}}},
            {},
            profile,
            local_codex_cfg={"present": False},
            local_dsh_prof={},
            local_opencode_cfg=real_oc_cfg,
        )
        self.assertEqual(good_oc_audit["warnings"], [])

        # 2. 规范 5：已废止错开简称在活跃文件、CHANGELOG >= 6.5.0 与 prose-baseline 右栏拦截，但豁免 <= 6.4.0 历史与左栏反例
        t_cls = "Staggered" + "C0"
        t_ref = "staggered_c0_" + "reference"
        t_zh = "错开" + "参考"
        t_c0_zh = "C0 " + "错开"
        with tempfile.TemporaryDirectory(prefix="test-norm5-staggered-") as tmp:
            sb = Path(tmp)
            (sb / "docs").mkdir(parents=True)
            (sb / "template" / "skills" / "cae-writing" / "references").mkdir(parents=True)
            (sb / "CHANGELOG.md").write_text(
                f"## [6.5.0]\n- 统一使用全局连续参考空间。\n\n## [6.4.0]\n- 历史归档含 {t_cls}、{t_ref} 与 {t_zh}。\n",
                encoding="utf-8",
            )
            (sb / "template" / "skills" / "cae-writing" / "references" / "prose-baseline.md").write_text(
                f"| {t_zh} / {t_c0_zh} | 全局 $C^0$ 连续参考空间 | 规范区分 |\n",
                encoding="utf-8",
            )
            self.assertTrue(charter_check._check_terminology_and_retired_residue(sb)["ok"])

            (sb / "docs" / "leak.md").write_text(f"正文中误写 {t_cls}\n", encoding="utf-8")
            res_leak = charter_check._check_terminology_and_retired_residue(sb)
            self.assertFalse(res_leak["ok"])
            self.assertTrue(any("docs/leak.md" in it for it in res_leak["issues"]), res_leak["issues"])
            (sb / "docs" / "leak.md").unlink()

            (sb / "CHANGELOG.md").write_text(
                f"## [6.5.0]\n- 误留 {t_zh}\n\n## [6.4.0]\n- 历史归档。\n",
                encoding="utf-8",
            )
            res_cl = charter_check._check_terminology_and_retired_residue(sb)
            self.assertFalse(res_cl["ok"])
            self.assertTrue(any("CHANGELOG.md" in it for it in res_cl["issues"]), res_cl["issues"])

        # 3. _scan_wsl_peer 与 full_scan 同步合并 WSL 侧 new_capability_signals 并联动更新顶层 adaptation_audit.ok
        fake_wsl_json = json.dumps({
            "environments": [{"system": "wsl", "ok": True, "clients": {}, "desktop_apps": {}, "extensions": {}}],
            "upgrade_audit": {"summary": {"all_aligned": True}},
            "adaptation_audit": {
                "ok": False,
                "breaking_flag_changes": [{"client": "codex", "missing_flags": ["--ephemeral"]}],
                "deprecated_flag_signals": [{"client": "codex", "deprecated_flags": [{"flags": ["--old"], "detail": "Deprecated"}]}],
                "new_capability_signals": [{"client": "opencode", "signals": ["acp"]}],
            },
            "agent_config_audit": {"warnings": []},
        })
        with (
            mock.patch.object(evolve.os, "name", "nt"),
            mock.patch.object(evolve.shutil, "which", return_value="wsl.exe"),
            mock.patch.object(
                evolve.subprocess,
                "run",
                return_value=subprocess.CompletedProcess(["wsl"], 0, stdout=fake_wsl_json, stderr=""),
            ),
        ):
            wsl_pe = evolve._scan_wsl_peer(REPO_ROOT, app="all", runtime_only=False, no_zotero=True)
        assert wsl_pe is not None
        self.assertFalse(wsl_pe["adaptation_ok"])
        self.assertEqual(wsl_pe["new_capability_signals"], [{"client": "opencode", "signals": ["acp"]}])

        targets = deploy.ClientTargets.resolve()
        with (
            mock.patch.object(evolve, "_detect_system_name", return_value="windows"),
            mock.patch.object(evolve.catalog, "discover_fleet", return_value={"python": "3.14.11", "clients": {c: {"installed": False, "models": []} for c in ("agy", "codex", "claude", "dsh", "opencode")}}),
            mock.patch.object(evolve.catalog, "read_ccswitch_readonly", return_value={"db_present": False, "warnings": []}),
            mock.patch.object(evolve.catalog, "read_codex_config_readonly", return_value={"present": False}),
            mock.patch.object(evolve.catalog, "probe_dsh_profile_readonly", return_value={}),
            mock.patch.object(evolve.catalog, "read_opencode_config_readonly", return_value={"present": False}),
            mock.patch.object(evolve, "_detect_desktop_and_extensions", return_value={"desktop_apps": {}, "extensions": {}}),
            mock.patch.object(evolve.deploy, "audit_upgrade", return_value={"summary": {"all_aligned": True}}),
            mock.patch.object(evolve, "fetch_public_releases", return_value={}),
            mock.patch.object(evolve, "audit_client_adaptation", return_value={"ok": True, "breaking_flag_changes": [], "deprecated_flag_signals": [], "new_capability_signals": [], "clients": {}}),
            mock.patch.object(evolve, "build_llm_recommendations", return_value={"requires_user_approval": True, "recommended_profile_updates": []}),
            mock.patch.object(evolve, "_scan_wsl_peer", return_value=wsl_pe),
        ):
            dual_scan = evolve.full_scan(REPO_ROOT, targets, python_exe=sys.executable, offline=True, local_only=False, probe_cli_help=False)
        self.assertFalse(dual_scan["adaptation_audit"]["ok"])
        self.assertEqual(dual_scan["summary"]["breaking_cli_changes"], 1)
        self.assertEqual(dual_scan["summary"]["deprecated_cli_flags"], 1)
        self.assertEqual(dual_scan["summary"]["new_capability_signals"], 1)
        self.assertEqual(dual_scan["adaptation_audit"]["new_capability_signals"][0]["side"], "wsl")

        # 4. charter_check 渲染矩阵拦截全局规则硬编码 /self-check 以及 OpenCode 只读卡片丢失默认全拒或 *.env 保护
        orig_build_plan = charter_check.deploy.build_install_plan

        def _corrupted_plan(repo_arg, sim_targets, **kwargs):
            p = orig_build_plan(repo_arg, sim_targets, **kwargs)
            oc_ro = sim_targets.opencode / "agents" / "readonly-auditor.md"
            p.writes[oc_ro] = p.writes[oc_ro].replace(b'resource: "*.env"', b'resource: "*.none"')
            oc_cmd = sim_targets.opencode / "commands" / "self-check.md"
            p.writes[oc_cmd] = p.writes[oc_cmd].replace(render.MANAGED_COMMAND_MARKER.encode("utf-8"), b"")
            oc_rules = sim_targets.opencode / "AGENTS.md"
            p.writes[oc_rules] = p.writes[oc_rules] + b"\n/self-check\n"
            return p

        with mock.patch.object(charter_check.deploy, "build_install_plan", side_effect=_corrupted_plan):
            mat_issues = charter_check._check_rendered_client_platform_matrix(REPO_ROOT)
        self.assertTrue(any("*.env" in it for it in mat_issues), mat_issues)
        self.assertTrue(any("MANAGED_COMMAND_MARKER" in it for it in mat_issues), mat_issues)
        self.assertTrue(any("/self-check" in it for it in mat_issues), mat_issues)

    def test_v700_wave2_charter_static_guards_for_budgets_skills_and_plugin_schema(self) -> None:
        """验证 charter_check 对 V7.0.0 第 2 波 5 技能负向描述、规则字节预算、plugin.json Schema 与零 peer-* 的静态守卫。"""
        self.assertEqual(
            deploy.ACTIVE_SKILLS,
            ("cae-interop", "cae-history", "cae-writing", "cae-numerical", "cae-axioms"),
        )
        cli_res = charter_check._check_cli_and_preset_contracts(REPO_ROOT)
        non_pano_cli_issues = [i for i in cli_res["issues"] if "--export-panorama --check" not in i]
        self.assertEqual(non_pano_cli_issues, [])
        self.assertEqual(charter_check._check_rendered_client_platform_matrix(REPO_ROOT), [])

        ver_res = charter_check._check_version_and_asset_manifest(REPO_ROOT)
        self.assertTrue(ver_res["ok"], ver_res["issues"])
        self.assertEqual(ver_res["version"], "7.0.0")
        docs_res = charter_check._check_docs_links_and_svgs(REPO_ROOT)
        self.assertTrue(docs_res["ok"], docs_res["issues"])
        self.assertLessEqual(len((REPO_ROOT / "AGENTS.md").read_bytes()), 3584)
        term_res = charter_check._check_terminology_and_retired_residue(REPO_ROOT)
        wave2_term_issues = [
            i for i in term_res["issues"]
            if any(
                p in i
                for p in (
                    "template/",
                    "runtime/l3_meta/",
                    "[AGENTS.md]",
                    "[CHARTER.md]",
                    "[CHANGELOG.md",
                    "[CITATION.cff]",
                    "[asset-licenses.json]",
                )
            )
        ]
        self.assertEqual(wave2_term_issues, [])

        # 反例校验：超限 AGENTS.md、超限 plugin.json description/suggestedPrompts 均被 charter_check 确定性拦截
        with tempfile.TemporaryDirectory(prefix="t-w2-charter-neg-") as tmp:
            fake = Path(tmp).resolve()
            (fake / "template" / "user-guard").mkdir(parents=True)
            (fake / "docs" / "assets").mkdir(parents=True)
            (fake / "CHARTER.md").write_text("# CHARTER\n", encoding="utf-8")
            (fake / "AGENTS.md").write_bytes(b"# Oversized\n" + (b"x" * 3600) + b"\n")
            for pname, peer in (
                ("axiom-machine-panorama.html", "runtime-architecture-panorama.html"),
                ("runtime-architecture-panorama.html", "axiom-machine-panorama.html"),
            ):
                (fake / "docs" / "assets" / pname).write_text(f'<a href="{peer}">p</a>\n', encoding="utf-8")
            for sname in ("axiom-machine-panorama.svg", "runtime-architecture-panorama.svg"):
                (fake / "docs" / "assets" / sname).write_text('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"></svg>\n', encoding="utf-8")
            bad_docs = charter_check._check_docs_links_and_svgs(fake)
            self.assertFalse(bad_docs["ok"])
            self.assertTrue(any("AGENTS.md" in it and "3584" in it for it in bad_docs["issues"]), bad_docs["issues"])

            (fake / "template" / "user-guard" / "plugin.json").write_text(
                json.dumps({
                    "name": "user-guard",
                    "version": "7.0.0",
                    "description": "d" * 165,
                    "suggestedPrompts": ["p1", "p2", "p3", "p4"],
                }),
                encoding="utf-8",
            )
            (fake / "CHANGELOG.md").write_text("## [7.0.0] - 2026-12-24\n\n- init\n\n## [6.4.0] - 2026-12-18\n", encoding="utf-8")
            (fake / "CITATION.cff").write_text('cff-version: 1.2.0\nversion: "7.0.0"\ndate-released: "2026-12-24"\n', encoding="utf-8")
            (fake / "asset-licenses.json").write_text(
                json.dumps({
                    "source_extensions": [".py", ".lean", ".ps1", ".sh"],
                    "project_files": sorted([
                        "AGENTS.md",
                        "CHANGELOG.md",
                        "CHARTER.md",
                        "CITATION.cff",
                        "asset-licenses.json",
                        "docs/assets/axiom-machine-panorama.html",
                        "docs/assets/axiom-machine-panorama.svg",
                        "docs/assets/runtime-architecture-panorama.html",
                        "docs/assets/runtime-architecture-panorama.svg",
                        "template/user-guard/plugin.json",
                    ]),
                }),
                encoding="utf-8",
            )
            bad_ver = charter_check._check_version_and_asset_manifest(fake)
            self.assertFalse(bad_ver["ok"])
            joined_v = "\n".join(bad_ver["issues"])
            self.assertIn("description", joined_v)
            self.assertIn("suggestedPrompts", joined_v)

    def test_v700_wave2b_dsh_rules_no_readonly_cards_and_matrix_budget(self) -> None:
        """验证 DSH 渲染规则不泄漏四端外部只读卡片名、20 组合字节预算 <= 2560 B，且 charter_check 可拦截 DSH 卡片名泄漏。"""
        forbidden_dsh_cards = (
            "readonly-clean",
            "readonly-auditor",
            "readonly-collaborator",
            "readonly-reader",
        )
        with tempfile.TemporaryDirectory(prefix="t-w2b-matrix-") as tmp:
            base = Path(tmp).resolve()
            targets = deploy.ClientTargets(
                antigravity=base / "agy" / "plugins" / "user-guard",
                codex=base / "codex",
                claude=base / "claude",
                dsh=base / "dsh",
                opencode=base / "opencode",
            )
            for runtime_only in (False, True):
                for plat in ("windows", "posix"):
                    py_sim = (
                        "C:/Users/demo user/Python 3.14/python.exe"
                        if plat == "windows"
                        else "/home/demo user/.local/bin/python3.14"
                    )
                    plan = deploy.build_install_plan(
                        REPO_ROOT,
                        targets,
                        clients=list(deploy.ALL_CLIENTS),
                        python_exe=py_sim,
                        runtime_only=runtime_only,
                        no_zotero=True,
                        target_platform=plat,
                    )
                    for client in deploy.ALL_CLIENTS:
                        croot = getattr(targets, client)
                        rules_rel = "rules/AGENTS.md" if client == "antigravity" else ("CLAUDE.md" if client == "claude" else "AGENTS.md")
                        raw_rules = plan.writes[croot / rules_rel]
                        self.assertLessEqual(len(raw_rules), 2560, f"{client}/{plat}/{runtime_only}: {len(raw_rules)} B")
                        self.assertFalse(raw_rules.startswith(b"\xef\xbb\xbf"))
                        self.assertNotIn(b"\r", raw_rules)
                        txt_rules = raw_rules.decode("utf-8")
                        if client == "dsh":
                            for card_name in forbidden_dsh_cards:
                                self.assertNotIn(card_name, txt_rules, f"dsh leaked {card_name} ({plat}/{runtime_only})")
                        else:
                            self.assertIn("`readonly-clean`", txt_rules)

        # 反例校验：若 DSH 渲染规则混入 readonly-clean，charter_check._check_rendered_client_platform_matrix 必须报错拦截
        orig_build = deploy.build_install_plan

        def leaky_dsh_plan(*args, **kwargs):
            plan = orig_build(*args, **kwargs)
            sim_targets = args[1]
            dsh_rules = sim_targets.dsh / "AGENTS.md"
            if dsh_rules in plan.writes:
                plan.writes[dsh_rules] = plan.writes[dsh_rules] + b"\n- leak readonly-clean card\n"
            return plan

        with mock.patch.object(deploy, "build_install_plan", side_effect=leaky_dsh_plan):
            issues = charter_check._check_rendered_client_platform_matrix(REPO_ROOT)
        self.assertTrue(any("dsh" in it.lower() and "readonly-clean" in it for it in issues), issues)

    def test_v700_wave3a_codex_win_path_effort_flag_and_dsh_dual_side_rc_baseline(self) -> None:
        """验证 Windows Codex 官方新路径首位探测、codex 0.180.0 --effort 必需标志与五端基线校准、DSH 0.3.0-rc.5/rc.4 双侧兼容审计。"""
        # ① Windows %LOCALAPPDATA%\Programs\OpenAI\Codex\bin\codex.exe 位于 _candidate_binaries("codex") 首位并按语义版本择优
        with tempfile.TemporaryDirectory(prefix="t-w3a-codex-bin-") as tmp:
            root = Path(tmp).resolve()
            fake_home = root / "home"
            fake_local = root / "LocalAppData"
            fake_roaming = root / "Roaming"
            official_codex = fake_local / "Programs/OpenAI/Codex/bin/codex.exe"
            legacy_pkg_codex = fake_home / ".local/share/codex-package/bin/codex.exe"
            official_codex.parent.mkdir(parents=True, exist_ok=True)
            legacy_pkg_codex.parent.mkdir(parents=True, exist_ok=True)
            official_codex.write_bytes(b"MZ")
            legacy_pkg_codex.write_bytes(b"MZ")
            with (
                mock.patch.object(evolve.catalog.os, "name", "nt"),
                mock.patch.object(evolve.catalog.Path, "home", return_value=fake_home),
                mock.patch.dict(
                    os.environ,
                    {"LOCALAPPDATA": str(fake_local), "APPDATA": str(fake_roaming)},
                    clear=False,
                ),
                mock.patch.object(evolve.catalog.shutil, "which", return_value=None),
            ):
                cands = evolve.catalog._candidate_binaries("codex")
                self.assertGreaterEqual(len(cands), 2)
                self.assertEqual(Path(cands[0]).resolve(), official_codex.resolve())
                self.assertEqual(Path(cands[1]).resolve(), legacy_pkg_codex.resolve())
                with mock.patch.object(evolve.catalog, "_probe_binary_version", return_value="0.180.0"):
                    resolved_same = evolve.catalog.resolve_client_binary("codex")
                self.assertEqual(Path(resolved_same["path"]).resolve(), official_codex.resolve())
                with mock.patch.object(
                    evolve.catalog,
                    "_probe_binary_version",
                    side_effect=lambda p: "0.181.0" if "codex-package" in str(p) else "0.180.0",
                ):
                    resolved_higher = evolve.catalog.resolve_client_binary("codex")
                self.assertEqual(Path(resolved_higher["path"]).resolve(), legacy_pkg_codex.resolve())
                self.assertEqual(resolved_higher["version"], "0.181.0")

        # ② codex 0.180.0 --effort 纳入必需与受监控标志、四端 readonly_agents 对齐四卡、五端基线对齐且零未登记新信号
        self.assertIn(("--effort",), evolve.REQUIRED_CLI_FLAGS["codex"])
        self.assertIn("--effort", evolve.MONITORED_CLI_FLAGS["codex"])

        profile = json.loads(
            (REPO_ROOT / "template" / "skills" / "cae-interop" / "fleet_profile.json").read_text(encoding="utf-8-sig")
        )
        native = profile["native_agent_profiles"]
        expected_ro = ["readonly-auditor", "readonly-collaborator", "readonly-reader", "readonly-clean"]
        for cname in ("antigravity", "codex", "claude", "opencode"):
            self.assertEqual(native[cname]["readonly_agents"], expected_ro, cname)

        bases = profile["client_capability_baselines"]["clients"]
        self.assertEqual(bases["antigravity"]["tested_cli_version"], "1.6.4")
        self.assertEqual(bases["antigravity"]["latest_cli_version"], "1.6.4")
        self.assertEqual(bases["antigravity"]["tested_desktop_version"], "2.43.1")
        self.assertEqual(bases["antigravity"]["latest_desktop_version"], "2.43.1")
        self.assertEqual(bases["codex"]["tested_cli_version"], "0.180.0")
        self.assertEqual(bases["codex"]["latest_cli_version"], "0.180.0")
        self.assertTrue(bases["codex"]["release_source"].endswith("rust-v0.180.0"))
        self.assertEqual(bases["codex"]["deferred_or_excluded_capabilities"].get("--effort"), "already_adapted")
        self.assertEqual(bases["claude"]["tested_cli_version"], "2.1.358")
        self.assertEqual(bases["claude"]["latest_cli_version"], "2.1.358")
        self.assertTrue(bases["claude"]["release_source"].endswith("v2.1.358"))
        self.assertEqual(bases["dsh"]["tested_cli_version"], "0.3.0-rc.5")
        self.assertEqual(bases["dsh"]["tested_wsl_cli_version"], "0.3.0-rc.4")
        self.assertEqual(bases["dsh"]["latest_cli_version"], "0.3.0-rc.4")
        self.assertEqual(bases["dsh"]["tested_desktop_version"], "0.3.0-rc.5")
        self.assertEqual(bases["dsh"]["latest_desktop_version"], "0.3.0-rc.5")
        self.assertEqual(bases["dsh"]["deferred_or_excluded_capabilities"].get("--patch"), "already_adapted")
        self.assertEqual(bases["opencode"]["tested_cli_version"], "2.6.7")
        self.assertEqual(bases["opencode"]["latest_cli_version"], "2.6.7")
        self.assertTrue(bases["opencode"]["release_source"].endswith("v2.6.7"))

        fleet_now = {
            "clients": {
                "agy": {"installed": True, "cli_path": "/bin/agy", "cli_version": "1.6.4", "models": []},
                "codex": {"installed": True, "cli_path": "/bin/codex", "cli_version": "0.180.0", "models": []},
                "claude": {"installed": True, "cli_path": "/bin/claude", "cli_version": "2.1.358", "models": []},
                "dsh": {"installed": True, "cli_path": "/bin/dsh", "cli_version": "0.3.0-rc.5", "models": []},
                "opencode": {"installed": True, "cli_path": "/bin/opencode", "cli_version": "2.6.7", "models": []},
            }
        }
        help_current = {
            "agy": "--input-format --output-format --print-timeout --disable-slash-commands --mode --sandbox --model --effort --dangerously-skip-permissions",
            "codex": "-a --ask-for-approval exec --json --ephemeral --skip-git-repo-check --effort --strict-config --ignore-user-config -o --output-last-message remote-control",
            "claude": "--output-format --permission-mode --permission-prompts --tools --model --disable-slash-commands --no-session-persistence --include-hook-events --strict-mcp-config ultrareview",
            "dsh": "--profile --permission-mode --patch --json --from-default-profile --session-id --add-dir rescue",
            "opencode": "--standalone run --format --archived --model --agent --auto",
        }
        with mock.patch.object(evolve, "_detect_system_name", return_value="windows"):
            adapt_win = evolve.audit_client_adaptation(REPO_ROOT, fleet_now, profile, help_overrides=help_current)
        self.assertTrue(adapt_win["ok"], adapt_win["breaking_flag_changes"])
        self.assertEqual(adapt_win["breaking_flag_changes"], [])
        self.assertEqual(adapt_win["new_capability_signals"], [])
        self.assertEqual(adapt_win["clients"]["dsh"]["tested_baseline_version"], "0.3.0-rc.5")

        with mock.patch.object(evolve, "_detect_system_name", return_value="wsl"):
            adapt_wsl = evolve.audit_client_adaptation(REPO_ROOT, fleet_now, profile, help_overrides=help_current)
        self.assertEqual(adapt_wsl["clients"]["dsh"]["tested_baseline_version"], "0.3.0-rc.4")

        help_missing_effort = {
            **help_current,
            "codex": "-a --ask-for-approval exec --json --ephemeral --skip-git-repo-check",
        }
        adapt_missing = evolve.audit_client_adaptation(REPO_ROOT, fleet_now, profile, help_overrides=help_missing_effort)
        self.assertFalse(adapt_missing["ok"])
        self.assertEqual(adapt_missing["breaking_flag_changes"], [{"client": "codex", "missing_flags": ["--effort"]}])

        # ③ DSH Windows 0.3.0-rc.5 + WSL 0.3.0-rc.4 兼容基线零误警，而 WSL 0.3.0-rc.3 或跨次版本失步仍严格告警
        def _run_dsh_dual_audit(win_ver: str, wsl_ver: str) -> set[str]:
            res = evolve.audit_agent_configs(
                {
                    "clients": {
                        "dsh": {
                            "installed": True,
                            "cli_version": win_ver,
                            "auth_ready": True,
                            "auth_mode": "api_key",
                            "auth_source": "credentials_yaml",
                        }
                    }
                },
                {},
                profile,
                local_codex_cfg={"present": False},
                local_dsh_prof={"provider": "deepseek", "model": "deepseek-flash", "effort": "max"},
                peer_envs=[
                    {
                        "system": "wsl",
                        "ok": True,
                        "clients": {
                            "dsh": {
                                "installed": True,
                                "cli_version": wsl_ver,
                                "auth_ready": True,
                                "auth_mode": "api_key",
                                "auth_source": "credentials_yaml",
                            }
                        },
                        "dsh_profile": {"provider": "deepseek", "model": "deepseek-flash", "effort": "max"},
                    }
                ],
            )
            return {w["code"] for w in res["warnings"]}

        self.assertNotIn("dsh_dual_side_version_mismatch", _run_dsh_dual_audit("0.3.0-rc.5", "0.3.0-rc.4"))
        self.assertIn("dsh_dual_side_version_mismatch", _run_dsh_dual_audit("0.3.0-rc.5", "0.3.0-rc.3"))
        self.assertIn("dsh_dual_side_version_mismatch", _run_dsh_dual_audit("0.4.0-rc.1", "0.3.0-rc.4"))

        # _compute_cross_side_version_lags：较低侧相对自身平台公开源为 current / newer_than_release 时不误报滞后
        lags_compat = evolve._compute_cross_side_version_lags({
            "dsh.cli": {"installed": "0.3.0-rc.5", "latest": "0.3.0-rc.4", "status": "newer_than_release"},
            "wsl:dsh.cli": {"installed": "0.3.0-rc.4", "latest": "0.3.0-rc.4", "status": "current"},
        })
        self.assertEqual(lags_compat, [])

        lags_stale = evolve._compute_cross_side_version_lags({
            "dsh.cli": {"installed": "0.3.0-rc.5", "latest": "0.3.0-rc.4", "status": "newer_than_release"},
            "wsl:dsh.cli": {"installed": "0.3.0-rc.3", "latest": "0.3.0-rc.4", "status": "update_available"},
        })
        self.assertEqual(len(lags_stale), 1)
        self.assertEqual(lags_stale[0]["lagging_side"], "wsl")

    def test_v700_s1_s5_effective_windows_autocompact_watch_and_window_drifts(self) -> None:
        import hashlib
        from runtime.l2_interop import catalog

        profile_path = REPO_ROOT / "template" / "skills" / "cae-interop" / "fleet_profile.json"
        profile = json.loads(profile_path.read_text(encoding="utf-8-sig"))

        # S1 & S2: cae-interop/SKILL.md 跨端有效窗口折算说明与 docs/workflow-guide.md 单源回指链接
        interop_skill = (REPO_ROOT / "template" / "skills" / "cae-interop" / "SKILL.md").read_text(encoding="utf-8")
        for token in (
            "compatible_agents",
            "[1m]",
            "200K",
            "150K–160K",
            "40%",
            "80K",
            "1048576",
            "model_context_window",
            "catalog_default_context_window",
            "272K",
            "500K",
            "872K",
        ):
            self.assertIn(token, interop_skill)
        workflow_guide = (REPO_ROOT / "docs" / "workflow-guide.md").read_text(encoding="utf-8")
        self.assertIn("../template/skills/cae-interop/SKILL.md#跨端子代理窗口匹配与回执压缩遥测", workflow_guide)

        # S3: Claude --autocompact 纳入 MONITORED_CLI_FLAGS 与 BUILTIN_WATCH_SIGNALS
        self.assertIn("--autocompact", evolve.MONITORED_CLI_FLAGS["claude"])
        self.assertIn("--autocompact", evolve.BUILTIN_WATCH_SIGNALS["claude"])
        claude_base_help = (
            "-p --output-format --verbose --disable-slash-commands --permission-mode "
            "--permission-prompts --tools --model --effort --no-session-persistence\n"
        )
        fleet_claude = {"clients": {"claude": {"installed": True, "cli_version": "2.1.358"}}}
        adapt_dep = evolve.audit_client_adaptation(
            REPO_ROOT,
            fleet_claude,
            profile,
            help_overrides={"claude": claude_base_help + "  --autocompact  Deprecated. Use settings instead.\n"},
        )
        self.assertTrue(adapt_dep["ok"])
        self.assertEqual(adapt_dep["new_capability_signals"], [])
        self.assertEqual(len(adapt_dep["deprecated_flag_signals"]), 1)
        self.assertEqual(adapt_dep["deprecated_flag_signals"][0]["client"], "claude")
        self.assertEqual(
            [item["flags"] for item in adapt_dep["deprecated_flag_signals"][0]["deprecated_flags"]],
            [["--autocompact"]],
        )

        adapt_norm = evolve.audit_client_adaptation(
            REPO_ROOT,
            fleet_claude,
            profile,
            help_overrides={"claude": claude_base_help + "  --autocompact  Configure auto compaction.\n"},
        )
        self.assertTrue(adapt_norm["ok"])
        self.assertEqual(adapt_norm["deprecated_flag_signals"], [])
        self.assertEqual(adapt_norm["new_capability_signals"], [])

        # S4: Codex models_cache.json 官方窗口元数据提取（过滤布尔/零/负数）与 context_window_drifts 只读建议
        with tempfile.TemporaryDirectory(prefix="test-v700-codex-cache-") as tmp:
            codex_home = Path(tmp).resolve() / "codex_home"
            codex_home.mkdir()
            (codex_home / "models_cache.json").write_text(
                json.dumps({
                    "client_version": "0.180.0",
                    "models": [
                        {
                            "slug": "gpt-6.3-astra",
                            "display_name": "GPT-6.3-Astra",
                            "context_window": 272000,
                            "max_context_window": 872000,
                            "effective_context_window_percent": 95,
                        },
                        {
                            "slug": "gpt-6-luna",
                            "display_name": "GPT-6-Luna",
                            "context_window": 272000,
                            "max_context_window": 872000,
                            "effective_context_window_percent": 95,
                        },
                        {
                            "slug": "gpt-5.6-luna",
                            "display_name": "GPT-5.6-Luna",
                            "context_window": 272000,
                            "max_context_window": 872000,
                            "effective_context_window_percent": 95,
                        },
                        {
                            "slug": "dirty-bool-window",
                            "context_window": True,
                            "max_context_window": False,
                            "effective_context_window_percent": True,
                        },
                        {
                            "slug": "dirty-nonpos-window",
                            "context_window": 0,
                            "max_context_window": -100,
                            "effective_context_window_percent": 0,
                        },
                        {
                            "slug": "dirty-over100-float-str",
                            "context_window": 272000.5,
                            "max_context_window": "872000",
                            "effective_context_window_percent": 101,
                        },
                    ],
                }),
                encoding="utf-8",
                newline="\n",
            )
            stub_bin = {"installed": False, "path": "", "version": "", "installations": []}
            stub_auth = {"ready": False, "hint": "stub"}
            with (
                mock.patch.dict(os.environ, {"CODEX_HOME": str(codex_home)}, clear=False),
                mock.patch.object(catalog, "resolve_client_binary", return_value=stub_bin),
                mock.patch.object(catalog, "probe_auth_readiness", return_value=stub_auth),
            ):
                fleet_discovered = catalog.discover_fleet(profile_path=profile_path, cc_snapshot={})

        codex_by_slug = {m["slug"]: m for m in fleet_discovered["clients"]["codex"]["models"]}
        for valid_slug in ("gpt-6.3-astra", "gpt-6-luna", "gpt-5.6-luna"):
            row = codex_by_slug[valid_slug]
            self.assertEqual(row["source"], "local_catalog")
            self.assertEqual(row["context_window"], 272000)
            self.assertEqual(row["max_context_window"], 872000)
            self.assertEqual(row["effective_context_window_percent"], 95)
        for dirty_slug in ("dirty-bool-window", "dirty-nonpos-window", "dirty-over100-float-str"):
            drow = codex_by_slug[dirty_slug]
            self.assertNotIn("context_window", drow)
            self.assertNotIn("max_context_window", drow)
            self.assertNotIn("effective_context_window_percent", drow)

        fleet_for_rec = {
            "clients": {
                "codex": {
                    "models": [
                        codex_by_slug["gpt-6.3-astra"],
                        codex_by_slug["gpt-6-luna"],
                        codex_by_slug["gpt-5.6-luna"],
                    ]
                },
                "agy": {
                    "api_override_active": True,
                    "models": [
                        {
                            "slug": "gemini-4-neon",
                            "source": "local_catalog",
                            "context_window": 128000,
                            "max_context_window": 128000,
                        }
                    ],
                },
            }
        }
        rec_s4 = evolve.build_llm_recommendations(fleet_for_rec, profile, offline=True)
        self.assertIn("context_window_drifts", rec_s4)
        expected_drifts = [
            {
                "client": "codex",
                "slug": "gpt-5.6-luna",
                "profile_default_window": 272000,
                "catalog_default_window": 272000,
                "profile_max_window": 272000,
                "catalog_max_window": 872000,
            },
            {
                "client": "codex",
                "slug": "gpt-6-luna",
                "profile_default_window": 272000,
                "catalog_default_window": 272000,
                "profile_max_window": 272000,
                "catalog_max_window": 872000,
            },
        ]
        self.assertEqual(sorted(rec_s4["context_window_drifts"], key=lambda x: x["slug"]), expected_drifts)
        sync_props = [p for p in rec_s4["recommended_profile_updates"] if p.get("kind") == "sync_model_context_windows"]
        self.assertEqual(len(sync_props), 1)
        self.assertIs(sync_props[0]["requires_user_approval"], True)
        self.assertEqual(sorted(sync_props[0]["items"], key=lambda x: x["slug"]), expected_drifts)
        adapt_s4 = evolve.audit_client_adaptation(REPO_ROOT, fleet_for_rec, profile, help_overrides={})
        self.assertTrue(adapt_s4["ok"])

        # S4 边界：双窗口模型仅含 context_window（无 max_context_window）不误报假阳性；单窗口模型变更 context_window 仍检出
        rec_dual_no_max = evolve.build_llm_recommendations(
            {"clients": {"codex": {"models": [{"slug": "gpt-6.3-astra", "source": "local_catalog", "context_window": 272000}]}}},
            profile,
            offline=True,
        )
        self.assertEqual(rec_dual_no_max["context_window_drifts"], [])

        rec_single_changed = evolve.build_llm_recommendations(
            {"clients": {"codex": {"models": [{"slug": "gpt-6-luna", "source": "local_catalog", "context_window": 500000}]}}},
            profile,
            offline=True,
        )
        self.assertEqual(
            rec_single_changed["context_window_drifts"],
            [
                {
                    "client": "codex",
                    "slug": "gpt-6-luna",
                    "profile_default_window": 272000,
                    "catalog_default_window": 500000,
                    "profile_max_window": 272000,
                    "catalog_max_window": None,
                }
            ],
        )

        # S5: Antigravity 512000 窗口基线、Claude subagent_model / router_subagent_model [1m] 基线、subscription_matrix 零改动与子代理 [1m] 告警
        self.assertEqual(profile["native_agent_profiles"]["antigravity"]["context_window"], 512000)
        agy_empty = evolve._audit_antigravity_agent_config({"clients": {}}, {}, {}, {}, None, [])
        self.assertEqual(agy_empty["context_window"], 512000)

        self.assertEqual(profile["native_agent_profiles"]["claude"]["subagent_model"], "deepseek-flash[1m]")
        self.assertEqual(profile["client_catalog_rules"]["claude"]["router_subagent_model"], "deepseek-flash[1m]")
        mat_sha = hashlib.sha256(json.dumps(profile["subscription_matrix"], sort_keys=True).encode("utf-8")).hexdigest()
        self.assertEqual(mat_sha, "cc9b9c482d89d35d060b9777c34a05294fe1ed9c98f4bd5f118a92eb1bac2193")

        def _audit_claude_slots(main_m: str, sub_m: str, haiku_m: str, *, base_url: str = "https://api.deepseek.com/anthropic") -> list[dict]:
            warnings_out: list[dict] = []
            cc_case = {
                "active_card": "DeepSeek",
                "active_model": main_m,
                "claude_settings_tuning": {
                    "base_url": base_url,
                    "model": main_m,
                    "effort_level": "max",
                    "always_enable_effort": "1",
                    "auto_compact_window": "786432",
                    "max_context_tokens": "1048576",
                    "max_output_tokens": "128000",
                    "subagent_model": sub_m,
                    "alias_models": {
                        "opus": "deepseek-flash[1M]",
                        "sonnet": "deepseek-flash[1M]",
                        "haiku": haiku_m,
                        "fable": "deepseek-flash[1M]",
                    },
                },
            }
            evolve._audit_claude_agent_config(cc_case, profile, profile["native_agent_profiles"], None, warnings_out)
            return warnings_out

        w_sub_miss = _audit_claude_slots("deepseek-flash[1M]", "deepseek-flash", "deepseek-flash[1M]")
        self.assertEqual([w["code"] for w in w_sub_miss], ["claude_subagent_1m_suffix_missing"])
        self.assertIn("200K", w_sub_miss[0]["detail"])
        self.assertEqual(w_sub_miss[0]["recommended"], {"CLAUDE_CODE_SUBAGENT_MODEL": "deepseek-flash[1m]"})

        w_haiku_miss = _audit_claude_slots("deepseek-flash[1m]", "deepseek-flash[1m]", "deepseek-flash")
        self.assertEqual([w["code"] for w in w_haiku_miss], ["claude_subagent_1m_suffix_missing"])
        self.assertIn("200K", w_haiku_miss[0]["detail"])
        self.assertEqual(w_haiku_miss[0]["recommended"], {"ANTHROPIC_DEFAULT_HAIKU_MODEL": "deepseek-flash[1m]"})

        w_both_ok = _audit_claude_slots("deepseek-flash[1M]", "deepseek-flash[1m]", "deepseek-flash[1M]")
        self.assertEqual(w_both_ok, [])

        # S5 边界：① 空 base_url 仍检出 claude_subagent_1m_suffix_missing；② #effort 尾缀保留在 [1m] 之后；③ 真实小窗口或显式窗口标签不误报
        w_empty_base = _audit_claude_slots("deepseek-flash[1m]", "deepseek-flash", "deepseek-flash[1m]", base_url="")
        self.assertIn("claude_subagent_1m_suffix_missing", [w["code"] for w in w_empty_base])

        w_eff_tail = _audit_claude_slots("deepseek-flash[1m]", "deepseek-flash#high", "deepseek-chat#low")
        self.assertEqual([w["code"] for w in w_eff_tail], ["claude_subagent_1m_suffix_missing"])
        self.assertEqual(
            w_eff_tail[0]["recommended"],
            {
                "CLAUDE_CODE_SUBAGENT_MODEL": "deepseek-flash[1m]#high",
                "ANTHROPIC_DEFAULT_HAIKU_MODEL": "deepseek-chat[1m]#low",
            },
        )

        w_small_model = _audit_claude_slots("k3.1-pro[1m]", "moonshot-v1-128k", "deepseek-flash[200k]", base_url="https://api.moonshot.cn/anthropic")
        self.assertNotIn("claude_subagent_1m_suffix_missing", [w["code"] for w in w_small_model])


if __name__ == "__main__":
    unittest.main()
