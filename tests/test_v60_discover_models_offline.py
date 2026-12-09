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

_REPO_ROOT = Path(__file__).resolve().parents[1]
_HARNESS_SCRIPT = _REPO_ROOT / "template" / "user-guard" / "skills" / "cae-harness" / "scripts" / "cae_harness.py"
_SCRIPTS_DIR = _HARNESS_SCRIPT.parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from _harness.upstream_audit import discover_installed_models
from cae_harness import cmd_discover_models


class TestDiscoverInstalledModelsUnit(unittest.TestCase):
    """验证 discover_installed_models 离线扫描与回退机制。"""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="test_discover_models_"))

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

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

        # 校验 DSH
        dsh = clients["dsh"]
        self.assertTrue(dsh["installed"])
        self.assertIn("native_file_sandbox", dsh["signals"])
        self.assertIn("credentials_present", dsh["signals"])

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


class TestCmdDiscoverModels(unittest.TestCase):
    """验证 cmd_discover_models 命令行处理函数与格式化输出。"""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="test_cmd_discover_"))

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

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


class TestCliDiscoverModelsSubprocess(unittest.TestCase):
    """验证真实子进程 CLI 调用 cae_harness.py discover-models。"""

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
