#!/usr/bin/env python3
# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""tests.test_v60_discover_models_offline - L4 顶层元更新与模型自动发现离线单测。"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

if __package__:
    from ._fixture_environment import patch_environ
else:
    from _fixture_environment import patch_environ

_REPO_ROOT = Path(__file__).resolve().parents[1]
_HARNESS_SCRIPT = _REPO_ROOT / "template" / "user-guard" / "skills" / "cae-harness" / "scripts" / "cae_harness.py"
_SCRIPTS_DIR = _HARNESS_SCRIPT.parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from _harness import client_binary
from _harness.upstream_audit import discover_installed_models
from cae_harness import cmd_discover_models


class _IsolatedDiscovery(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="model-probe-"))).resolve()
        self.enterContext(patch_environ({
            "HOME": str(self.tmp), "USERPROFILE": str(self.tmp), "LOCALAPPDATA": str(self.tmp),
            "APPDATA": str(self.tmp), "PATH": str(self.tmp / "empty-bin"),
            "CODEX_HOME": "", "DSH_HOME": "", "CLAUDE_CONFIG_DIR": "",
            "CAE_FLEET_PROFILE": "", "CAE_FLEET_PROFILE_LOCAL": str(self.tmp / "absent.json"),
            "CAE_DSH_BINARY": "",
        }))

    def binaries(self, *, other_codex=None, **versions):
        def probe(name, *, home=None, candidates=()):
            if name not in versions:
                return {"path": None, "version": None, "status": "not_found", "candidates": []}
            item = {"path": str(home / "private-location" / name), "source": "user_bin",
                    "version": versions[name], "status": "ok" if versions[name] else "unverified"}
            items = [item]
            if name == "codex" and other_codex:
                items.append(dict(item, version=other_codex, source="path"))
            return dict(item, path=item["path"] if versions[name] else None, candidates=items)
        return self.enterContext(mock.patch.object(
            client_binary, "resolve_client_binary", side_effect=probe))


class TestDiscoverInstalledModelsUnit(_IsolatedDiscovery):
    """验证 discover_installed_models 离线扫描与回退机制。"""

    def test_discover_real_workspace(self) -> None:
        """测试在当前工作区运行只读扫描，结构完整且类型合规。"""
        res = discover_installed_models(repo_root=_REPO_ROOT)
        self.assertEqual(res.get("status"), "ok")
        self.assertIn("timestamp", res)
        clients = res.get("clients", {})
        self.assertIn("antigravity", clients)
        self.assertIn("codex", clients)
        self.assertIn("claude", clients)
        self.assertIn("dsh", clients)

        for cname in ("antigravity", "codex", "claude", "dsh"):
            info = clients[cname]
            self.assertIsInstance(info.get("installed"), bool)
            self.assertTrue(info.get("version") is None or isinstance(info.get("version"), str))
            self.assertIsInstance(info.get("models"), list)
            self.assertIsInstance(info.get("signals"), list)
            for m in info.get("models"):
                self.assertIsInstance(m, dict)
                self.assertIn("slug", m)
                self.assertIsInstance(m["slug"], str)

    def test_discover_mocked_isolated_environment(self) -> None:
        """测试在模拟的孤立用户主目录下准确提取各端缓存与卡片。"""
        mock_home = self.tmp / "user_home"
        mock_home.mkdir(parents=True, exist_ok=True)

        # 1. 模拟 Codex models_cache.json
        cx_dir = mock_home / ".codex"
        cx_dir.mkdir(parents=True, exist_ok=True)
        cx_cache = {
            "client_version": "0.199.0-test",
            "models": [
                {
                    "slug": "gpt-6.9-hyper",
                    "display_name": "GPT-6.9 Hyper",
                    "context_window": 1000000,
                    "max_context_window": 2000000,
                    "supported_reasoning_levels": [{"effort": "low"}, {"effort": "ultra"}],
                }
            ],
        }
        (cx_dir / "models_cache.json").write_text(json.dumps(cx_cache), encoding="utf-8")
        (cx_dir / "hooks.json").write_text("{}", encoding="utf-8")

        # 2. 模拟 Antigravity cae_models_cache.json
        agy_cli_cache = mock_home / ".gemini" / "antigravity-cli" / "cache"
        agy_cli_cache.mkdir(parents=True, exist_ok=True)
        agy_cache = {
            "models": [
                {"slug": "gemini-5-carbon-high", "display_name": "Gemini 5 Carbon (High)"},
                {"slug": "gemini-5-neon-xhigh", "display_name": "Gemini 5 Neon (XHigh)"},
            ]
        }
        (agy_cli_cache / "cae_models_cache.json").write_text(json.dumps(agy_cache), encoding="utf-8")

        # 3. 模拟 CC Switch sqlite 数据库与 Claude settings.json
        cc_dir = mock_home / ".cc-switch"
        cc_dir.mkdir(parents=True, exist_ok=True)
        db_path = cc_dir / "cc-switch.db"
        con = sqlite3.connect(str(db_path))
        con.execute(
            "CREATE TABLE providers (id INTEGER PRIMARY KEY, app_type TEXT, name TEXT, settings_config TEXT)"
        )
        card_env = json.dumps({
            "env": {
                "ANTHROPIC_MODEL": "claude-custom-opus-1m",
                "CLAUDE_CODE_SUBAGENT_MODEL": "claude-custom-sonnet-fast",
            }
        })
        con.execute(
            "INSERT INTO providers (app_type, name, settings_config) VALUES ('claude', 'MockCard', ?)",
            (card_env,),
        )
        con.commit()
        con.close()

        cl_dir = mock_home / ".claude"
        cl_dir.mkdir(parents=True, exist_ok=True)
        (cl_dir / "settings.json").write_text(json.dumps({
            "env": {"ANTHROPIC_MODEL": "claude-from-settings"}
        }), encoding="utf-8")

        # 4. 模拟 DSH 凭据
        dsh_dir = mock_home / ".dsh"
        dsh_dir.mkdir(parents=True, exist_ok=True)
        (dsh_dir / ".credentials.yaml").write_text("token: test", encoding="utf-8")

        self.binaries(codex="0.199.0-test", claude="2.0.0", agy="1.0.0", dsh="0.1.0")
        res = discover_installed_models(repo_root=_REPO_ROOT, home=mock_home)
        self.assertEqual(res.get("status"), "ok")
        clients = res["clients"]

        # 校验 Codex
        cx = clients["codex"]
        self.assertTrue(cx["installed"])
        self.assertEqual(cx["version"], "0.199.0-test")
        cx_slugs = [m["slug"] for m in cx["models"]]
        self.assertIn("gpt-6.9-hyper", cx_slugs)
        self.assertIn("ultra_delegation_present", cx["signals"])
        self.assertIn("hooks_json_active", cx["signals"])

        # 校验 Antigravity
        ag = clients["antigravity"]
        self.assertTrue(ag["installed"])
        ag_slugs = [m["slug"] for m in ag["models"]]
        self.assertIn("gemini-5-carbon-high", ag_slugs)
        self.assertIn("gemini-5-neon-xhigh", ag_slugs)
        self.assertIn("carbon_available", ag["signals"])
        self.assertIn("neon_available", ag["signals"])

        # 校验 Claude
        cl = clients["claude"]
        self.assertTrue(cl["installed"])
        cl_slugs = [m["slug"] for m in cl["models"]]
        self.assertIn("claude-custom-opus-1m", cl_slugs)
        self.assertIn("claude-custom-sonnet-fast", cl_slugs)
        self.assertIn("claude-from-settings", cl_slugs)
        self.assertIn("cc_switch_detected", cl["signals"])
        self.assertNotIn("MockCard", json.dumps(cl))

        # 校验 DSH
        dsh = clients["dsh"]
        self.assertTrue(dsh["installed"])
        self.assertIn("native_file_sandbox", dsh["signals"])
        self.assertIn("credentials_present", dsh["signals"])
        self.assertNotIn("token: test", json.dumps(dsh))

    def test_cli_and_catalog_versions_have_distinct_sources(self):
        codex = self.tmp / ".codex"
        codex.mkdir()
        (codex / "models_cache.json").write_text(json.dumps({
            "client_version": "0.120.0",
            "models": [{"slug": "sample-cached", "supported_reasoning_levels": ["max"]}],
        }), encoding="utf-8")
        probe = self.binaries(codex="0.140.0", other_codex="0.101.0", agy="1.5.0")
        clients = discover_installed_models(home=self.tmp)["clients"]
        cx = clients["codex"]
        self.assertEqual(cx["version"], "0.140.0")
        self.assertEqual(cx["cli_version"], "0.140.0")
        self.assertEqual(cx["cache_client_version"], "0.120.0")
        self.assertTrue(cx["version_conflict"])
        self.assertEqual({item["version"] for item in cx["cli_candidates"]}, {"0.101.0", "0.140.0"})
        self.assertEqual(cx["models"][0]["evidence"], "local_catalog")
        self.assertFalse(cx["execution_verified"])
        self.assertNotIn("private-location", json.dumps(clients))
        self.assertEqual(clients["antigravity"]["version"], "1.5.0")
        probe.assert_any_call("agy", home=self.tmp)

    def test_standard_cli_outside_path_and_prerelease_only(self):
        for relative, name in ((".gemini/bin", "agy"), (".local/share/codex-package/bin", "codex")):
            folder = self.tmp / relative
            folder.mkdir(parents=True)
            path = folder / (name + ".exe" if os.name == "nt" else name)
            path.write_bytes(b"synthetic binary; never executed")
            path.chmod(0o755)

        def fake_version(name, path, timeout):
            self.assertTrue(path.is_relative_to(self.tmp))
            return ("1.5.0" if name == "agy" else "0.199.0-beta.1", "ok")

        with mock.patch.object(client_binary, "_probe", side_effect=fake_version), \
                mock.patch.object(client_binary, "_system_dirs", return_value=()):
            clients = discover_installed_models(home=self.tmp)["clients"]
        self.assertTrue(clients["antigravity"]["cli_selected"])
        self.assertEqual(clients["antigravity"]["version"], "1.5.0")
        self.assertTrue(clients["codex"]["installed"])
        self.assertFalse(clients["codex"]["cli_selected"])
        self.assertIsNone(clients["codex"]["version"])
        self.assertEqual(clients["codex"]["cli_status"], "prerelease_only")

    def test_config_only_and_failed_version_are_not_executions(self):
        self.binaries(codex=None)
        for name in (".dsh", ".claude", ".codex", ".gemini"):
            (self.tmp / name).mkdir()
        (self.tmp / ".codex/models_cache.json").write_text(
            '{"client_version":"0.111.0", "models":[]}', encoding="utf-8")
        clients = discover_installed_models(home=self.tmp)["clients"]
        self.assertIsNone(clients["codex"]["version"])
        self.assertEqual(clients["codex"]["cli_status"], "unverified")
        for name in ("dsh", "claude", "antigravity"):
            with self.subTest(name=name):
                self.assertFalse(clients[name]["installed"])
                self.assertTrue(clients[name]["configuration_present"])
                self.assertFalse(clients[name]["execution_verified"])
                self.assertFalse(any(s.endswith("_available") for s in clients[name]["signals"]))
        self.assertNotIn("native_file_sandbox", clients["dsh"]["signals"])
        self.assertTrue(clients["dsh"]["models"])
        for model in clients["dsh"]["models"]:
            self.assertEqual(model["evidence"], "profile_candidate")

    def test_named_root_and_user_directories_are_isolated(self):
        self.binaries()
        foreign = self.tmp / "different-user"
        foreign.mkdir()
        (foreign / "models_cache.json").write_text('{"models":[{"slug":"foreign"}]}', encoding="utf-8")
        with patch_environ({"CODEX_HOME": str(foreign)}):
            report = discover_installed_models(repo_root=self.tmp, home=self.tmp)
        self.assertNotIn("foreign", json.dumps(report))
        self.assertEqual(report["clients"]["antigravity"]["models"], [])

    def test_malformed_catalog_and_private_fields(self):
        self.binaries()
        cx = self.tmp / ".codex"
        cx.mkdir()
        (cx / "models_cache.json").write_text(json.dumps({
            "client_version": "Bearer PRIVATE_SENTINEL", "models": [
                {"slug": ["ignore"]}, {"slug": "https://example.invalid/?token=PRIVATE_SENTINEL"},
                {"slug": "valid", "display_name": "Bearer PRIVATE_SENTINEL",
                 "context_window": "PRIVATE_SENTINEL", "supported_reasoning_levels": [
                     {"effort": "Bearer PRIVATE_SENTINEL"}, "max"]},
            ]}), encoding="utf-8")
        report = discover_installed_models(home=self.tmp)
        self.assertNotIn("PRIVATE_SENTINEL", json.dumps(report))
        model = report["clients"]["codex"]["models"][0]
        self.assertEqual(model["slug"], "valid")
        self.assertEqual(model["supported_efforts"], ["max"])
        self.assertIsNone(report["clients"]["codex"]["cache_client_version"])

    def test_failed_sqlite_probe_never_reopens_for_writing(self):
        self.binaries()
        db = self.tmp / ".cc-switch/cc-switch.db"
        db.parent.mkdir()
        db.write_bytes(b"synthetic database")
        with mock.patch.object(sqlite3, "connect", side_effect=sqlite3.OperationalError("read failure")) as probe:
            clients = discover_installed_models(home=self.tmp)["clients"]
        probe.assert_called_once()
        self.assertTrue(probe.call_args.kwargs["uri"])
        self.assertIn("mode=ro", probe.call_args.args[0])
        self.assertIn("cc_switch_unreadable", clients["claude"]["issues"])
        self.assertEqual(db.read_bytes(), b"synthetic database")

    def test_profile_override_respects_disabled_models(self):
        self.binaries()
        path = self.tmp / "fleet_profile.json"
        profile = {
            "schema_version": 1,
            "client_catalog_rules": {"dsh": {"builtin_models": [{"slug": "disabled"}]}},
            "subscription_matrix": {"models": {
                "disabled": {"agent": "dsh", "enabled": False},
                "selected": {"agent": "codex", "enabled": True},
            }},
        }
        path.write_text(json.dumps(profile), encoding="utf-8")
        with patch_environ({"CAE_FLEET_PROFILE": str(path)}):
            clients = discover_installed_models(home=self.tmp)["clients"]
        self.assertEqual(clients["dsh"]["models"], [])
        self.assertEqual([m["slug"] for m in clients["codex"]["models"]], ["selected"])
        self.assertEqual(clients["codex"]["models"][0]["source"], "subscription_matrix")

    def test_discover_empty_fallback_to_fleet_profile(self) -> None:
        """测试在完全无本地缓存的空环境下优雅回退至 fleet_profile.json 基线。"""
        empty_home = self.tmp / "empty_user_home"
        empty_home.mkdir(parents=True, exist_ok=True)

        res = discover_installed_models(repo_root=_REPO_ROOT, home=empty_home)
        self.assertEqual(res.get("status"), "ok")
        clients = res["clients"]

        # 检查是否回退至公共基线模型
        dsh_slugs = [m["slug"] for m in clients["dsh"]["models"]]
        self.assertIn("deepseek-v4-pro", dsh_slugs)

        codex_slugs = [m["slug"] for m in clients["codex"]["models"]]
        self.assertIn("gpt-6.2-sol", codex_slugs)

        agy_slugs = [m["slug"] for m in clients["antigravity"]["models"]]
        self.assertTrue(any("carbon" in s for s in agy_slugs))

    def test_profile_default_absent_from_cache_stays_a_candidate(self):
        self.binaries(codex="0.140.0")
        directory = self.tmp / ".codex"
        directory.mkdir()
        (directory / "models_cache.json").write_text(
            '{"client_version":"0.140.0","models":[{"slug":"previous-cached"}]}', encoding="utf-8")
        clients = discover_installed_models(repo_root=_REPO_ROOT, home=self.tmp)["clients"]
        profile = json.loads((_SCRIPTS_DIR.parent / "fleet_profile.json").read_text(encoding="utf-8"))
        for name, native in profile["native_agent_profiles"].items():
            with self.subTest(name=name):
                rows = clients[name]["models"]
                if "main_model" in native:
                    candidates = [row for row in rows if row["slug"] == native["main_model"]]
                else:
                    candidates = [row for row in rows if native["main_model_family"] in row["slug"]]
                self.assertTrue(candidates)
                self.assertTrue(all(row["evidence"] == "profile_candidate" for row in candidates))
        observed = [row["slug"] for row in clients["codex"]["models"] if row["evidence"] == "local_catalog"]
        self.assertEqual(observed, ["previous-cached"])
        self.assertFalse(clients["codex"]["version_conflict"])


class TestCmdDiscoverModels(_IsolatedDiscovery):
    """验证 cmd_discover_models 命令行处理函数与格式化输出。"""

    def test_cmd_json_flag(self) -> None:
        """测试 --json 输出标准 JSON 字符串。"""
        buf = io.StringIO()
        args = argparse.Namespace(json=True, root=str(_REPO_ROOT), output="")
        with contextlib.redirect_stdout(buf):
            ret = cmd_discover_models(args)
        self.assertEqual(ret, 0)
        out = buf.getvalue().strip()
        data = json.loads(out)
        self.assertEqual(data.get("status"), "ok")
        self.assertIn("antigravity", data.get("clients", {}))

    def test_cmd_summary_output(self) -> None:
        """测试未指定 --json 时输出友好摘要文本。"""
        buf = io.StringIO()
        args = argparse.Namespace(json=False, root=str(_REPO_ROOT), output="")
        with contextlib.redirect_stdout(buf):
            ret = cmd_discover_models(args)
        self.assertEqual(ret, 0)
        out = buf.getvalue().strip()
        self.assertIn("4-Client Discovery", out)
        self.assertIn("antigravity", out)
        self.assertIn("codex", out)
        self.assertIn("未调用模型", out)
        self.assertIn("基线候选", out)

    def test_cmd_file_output(self) -> None:
        """测试 --output 参数正确落盘 JSON 文件。"""
        out_file = self.tmp / "discovery_report.json"
        args = argparse.Namespace(json=False, root=str(_REPO_ROOT), output=str(out_file))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            ret = cmd_discover_models(args)
        self.assertEqual(ret, 0)
        self.assertTrue(out_file.is_file())
        file_data = json.loads(out_file.read_text(encoding="utf-8"))
        self.assertEqual(file_data.get("status"), "ok")


class TestCliDiscoverModelsSubprocess(_IsolatedDiscovery):
    """验证真实子进程 CLI 调用 cae_harness.py discover-models。"""

    def test_installed_skill_uses_its_own_profile_outside_repository(self):
        installed = self.tmp / "client/skills/cae-harness"
        shutil.copytree(_SCRIPTS_DIR, installed / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
        profile = {"schema_version": 1, "subscription_matrix": {"models": {
            "fixture-installed": {"agent": "codex", "enabled": True},
        }}}
        (installed / "fleet_profile.json").write_text(json.dumps(profile), encoding="utf-8")
        project = self.tmp / "project"
        project.mkdir()
        (project / "install.py").touch()
        foreign = project / "template/user-guard/skills/cae-harness/fleet_profile.json"
        foreign.parent.mkdir(parents=True)
        foreign.write_text(json.dumps(profile).replace("fixture-installed", "fixture-project"), encoding="utf-8")
        proc = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", str(installed / "scripts/cae_harness.py"),
             "discover-models", "--json"],
            cwd=project, capture_output=True, text=True, encoding="utf-8", timeout=10,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        rows = json.loads(proc.stdout)["clients"]["codex"]["models"]
        self.assertEqual([(m["slug"], m["evidence"]) for m in rows],
                         [("fixture-installed", "profile_candidate")])

    def test_cli_discover_models_json(self) -> None:
        cmd = [
            sys.executable,
            "-B",
            "-X",
            "utf8",
            str(_HARNESS_SCRIPT),
            "discover-models",
            "--json",
        ]
        p = subprocess.run(
            cmd,
            cwd=str(_REPO_ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=10,
        )
        self.assertEqual(p.returncode, 0, f"CLI error: {p.stderr}")
        data = json.loads(p.stdout)
        self.assertEqual(data.get("status"), "ok")
        self.assertIn("clients", data)
        self.assertIn("codex", data["clients"])

    def test_cli_discover_models_summary(self) -> None:
        cmd = [
            sys.executable,
            "-B",
            "-X",
            "utf8",
            str(_HARNESS_SCRIPT),
            "discover-models",
        ]
        p = subprocess.run(
            cmd,
            cwd=str(_REPO_ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=10,
        )
        self.assertEqual(p.returncode, 0, f"CLI error: {p.stderr}")
        self.assertIn("4-Client Discovery", p.stdout)

    def test_cli_discover_models_alias_with_underscore(self) -> None:
        cmd = [
            sys.executable,
            "-B",
            "-X",
            "utf8",
            str(_HARNESS_SCRIPT),
            "discover_models",
            "--json",
        ]
        p = subprocess.run(
            cmd,
            cwd=str(_REPO_ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=10,
        )
        self.assertEqual(p.returncode, 0, f"CLI error: {p.stderr}")
        data = json.loads(p.stdout)
        self.assertEqual(data.get("status"), "ok")


if __name__ == "__main__":
    unittest.main()
