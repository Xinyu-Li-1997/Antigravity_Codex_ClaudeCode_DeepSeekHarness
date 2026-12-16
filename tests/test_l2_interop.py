# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""L2 跨端协作（四端命令构造、纯只读 CC Switch、零上下文选型卡、全生命周期子进程管控）测试。"""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from runtime.l2_interop import catalog, peer_agent, select_card


class TestL2Interop(unittest.TestCase):
    def test_build_command_four_clients(self) -> None:
        c_agy = peer_agent.build_command("agy", model="gemini-4-neon", effort="high", readonly=True, skills=False, binary="/bin/agy")
        self.assertIn("--disable-slash-commands", c_agy)
        self.assertIn("--sandbox", c_agy)

        c_codex = peer_agent.build_command("codex", model="gpt-6.3-astra", effort="high", readonly=True, skills=False, cwd="/tmp/w", binary="/bin/codex")
        self.assertIn("exec", c_codex)
        self.assertIn("skip_host_skill_discovery", c_codex)
        self.assertIn("read-only", c_codex)

        c_claude = peer_agent.build_command("claude", model="k3.1-pro[1m]", readonly=False, skills=True, binary="/bin/claude")
        self.assertIn("stream-json", c_claude)
        self.assertIn("acceptEdits", c_claude)
        self.assertNotIn("--bare", c_claude)

        c_dsh = peer_agent.build_command(
            "dsh",
            model="deepseek-flash",
            effort="high",
            readonly=True,
            dsh_auth="saved",
            dsh_patch_path="/tmp/demo.patch.json",
            binary="/bin/dsh",
        )
        self.assertIn("--patch", c_dsh)
        self.assertEqual(c_dsh[c_dsh.index("--patch") + 1], "/tmp/demo.patch.json")
        self.assertIn("read-only", c_dsh)

        # DSH 不支持无技能 clean 组合，无头与前台模式均必须显式报错拒绝
        with self.assertRaises(ValueError):
            peer_agent.build_command("dsh", model="deepseek-flash", readonly=True, skills=False, headed=False, binary="/bin/dsh")
        with self.assertRaises(ValueError):
            peer_agent.build_command("dsh", model="deepseek-flash", readonly=True, skills=False, headed=True, binary="/bin/dsh")

    def test_dsh_auto_auth_detection_temp_patch_file_and_open_pipe_dry_run(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l2-dsh-") as tmp:
            root = Path(tmp).resolve()
            dsh_home = root / ".dsh"
            desktop_dir = dsh_home / "profiles" / "desktop"
            desktop_dir.mkdir(parents=True)
            (desktop_dir / "cordis.patch.yml").write_text(
                "\n".join([
                    "- id: agent-default-model",
                    "  config:",
                    "    provider: deepseek-account",
                    "    model: deepseek-flash",
                    "    reasoningEffort: max",
                    "",
                ]),
                encoding="utf-8",
            )

            prof = catalog.probe_dsh_profile_readonly(dsh_home)
            self.assertEqual(prof["provider"], "deepseek-account")
            self.assertEqual(prof["model"], "deepseek-flash")
            self.assertEqual(prof["effort"], "max")
            env_no_key = {k: v for k, v in os.environ.items() if k != "DEEPSEEK_API_KEY"}
            env_no_key["DSH_HOME"] = str(dsh_home)
            with mock.patch.dict(os.environ, env_no_key, clear=True):
                self.assertEqual(catalog.resolve_dsh_auth_mode("auto", dsh_home), "account")
                auth_info = catalog.probe_auth_readiness("dsh")
                self.assertTrue(auth_info["ready"])
                self.assertTrue(auth_info["auth_configured"])
                self.assertFalse(auth_info["auth_verified"])
                self.assertEqual(auth_info["auth_source"], "desktop_profile")
                self.assertIn("deepseek-account", auth_info["hint"])

            # 验证 run_peer 执行 DSH 时向 --patch 写入真实临时 JSON 文件并在结束后自动清理
            bin_dir = root / "bin"
            work_dir = root / "work"
            bin_dir.mkdir()
            work_dir.mkdir()
            seen_file = root / "seen_patch.json"
            mock_dsh = self._make_mock_cli(
                bin_dir,
                "mock_dsh",
                (
                    "import json, pathlib, sys\n"
                    "args = sys.argv[1:]\n"
                    "idx = args.index('--patch')\n"
                    "p = pathlib.Path(args[idx + 1])\n"
                    "data = json.loads(p.read_text(encoding='utf-8'))\n"
                    f"pathlib.Path({str(seen_file)!r}).write_text(json.dumps({{'path': str(p), 'overlay': data}}), encoding='utf-8')\n"
                    "_ = sys.stdin.read()\n"
                    "print(json.dumps({'type':'final','model':'deepseek-flash','text':'OK'}), flush=True)\n"
                ),
            )
            clean_env = {k: v for k, v in os.environ.items() if k not in ("UGUARD_PEER_DEPTH", "CAE_HARNESS_DEPTH", "DEEPSEEK_API_KEY")}
            clean_env["DSH_HOME"] = str(dsh_home)
            with mock.patch.dict(os.environ, clean_env, clear=True):
                code, res = peer_agent.run_peer(
                    target="dsh",
                    cwd=work_dir,
                    prompt="仅回复 OK",
                    preset="review",
                    model="deepseek-flash",
                    effort="high",
                    dsh_auth="auto",
                    binary_override=mock_dsh,
                )
            self.assertEqual(code, 0, res)
            self.assertEqual(res["final_text"], "OK")
            recorded = json.loads(seen_file.read_text(encoding="utf-8"))
            self.assertFalse(Path(recorded["path"]).exists(), "临时 DSH --patch 文件必须在结束后自动删除")
            ids = {item["id"] for item in recorded["overlay"]}
            self.assertEqual(ids, {"credentials", "authorization", "deepseek-account", "agent-default-model"})
            adm = next(item for item in recorded["overlay"] if item["id"] == "agent-default-model")
            self.assertEqual(adm["config"]["provider"], "deepseek-account")

            # 验证未关闭标准输入管道时 --dry-run 立即退出而不挂起
            proc = subprocess.Popen(
                [
                    sys.executable, "-B", "-X", "utf8",
                    str(REPO_ROOT / "runtime" / "l2_interop" / "peer_agent.py"),
                    "--target", "dsh",
                    "--cwd", str(work_dir),
                    "--preset", "review",
                    "--dry-run",
                ],
                cwd=work_dir,
                env=clean_env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            try:
                rc = proc.wait(timeout=8)
                out_txt = (proc.stdout.read() if proc.stdout else b"").decode("utf-8")
                self.assertEqual(rc, 0)
                payload = json.loads(out_txt)
                self.assertTrue(payload["dry_run"])
                self.assertEqual(payload["resolved_dsh_auth"], "account")
                self.assertEqual(payload["auth_source"], "desktop_profile")
                self.assertFalse(payload["auth_verified"])
                self.assertIn("dsh_patch_overlay", payload)
            finally:
                for stream in (proc.stdin, proc.stdout, proc.stderr):
                    if stream is not None:
                        stream.close()

    def test_default_model_prefers_native_main_over_alphabetical_legacy(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l2-pref-") as tmp:
            codex_home = Path(tmp) / ".codex"
            codex_home.mkdir()
            (codex_home / "models_cache.json").write_text(
                json.dumps({
                    "models": [
                        {"slug": "gpt-5.6-luna", "visibility": "list", "supported_reasoning_levels": [{"effort": "high"}]},
                        {"slug": "gpt-6.3-astra", "visibility": "list", "supported_reasoning_levels": [{"effort": "max"}]},
                    ]
                }),
                encoding="utf-8",
            )
            profile_path = REPO_ROOT / "template" / "skills" / "cae-interop" / "fleet_profile.json"
            with mock.patch.dict(os.environ, {"CODEX_HOME": str(codex_home)}):
                slug, eff, _src = catalog.resolve_model_and_effort("codex", "", "", profile_path=profile_path)
            self.assertEqual(slug, "gpt-6.3-astra")
            self.assertEqual(eff, "max")

    def test_read_ccswitch_readonly_never_mutates_db(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l2-cc-") as tmp:
            root = Path(tmp)
            claude_home = root / ".claude"
            claude_home.mkdir()
            (claude_home / "settings.json").write_text(json.dumps({"model": "fallback-m"}), encoding="utf-8")

            db = root / "cc-switch.db"
            conn = sqlite3.connect(db)
            conn.execute("PRAGMA user_version = 31")
            conn.execute("CREATE TABLE providers (name TEXT, app_type TEXT, is_current INTEGER, settings_config TEXT, category TEXT)")
            conn.execute(
                "INSERT INTO providers VALUES (?, ?, ?, ?, ?)",
                ("KimiCard", "claude", 1, json.dumps({"env": {"ANTHROPIC_MODEL": "k3.1-pro[1m]"}}), "third_party"),
            )
            conn.execute(
                "INSERT INTO providers VALUES (?, ?, ?, ?, ?)",
                ("DeepSeekCard", "claude", 0, json.dumps({"model": "deepseek-flash"}), "third_party"),
            )
            conn.execute(
                "INSERT INTO providers VALUES (?, ?, ?, ?, ?)",
                ("OpenAICard", "codex", 1, json.dumps({}), "official"),
            )
            conn.execute("CREATE TABLE prompts (app_type TEXT, name TEXT, enabled INTEGER)")
            conn.execute("INSERT INTO prompts VALUES ('claude', 'OldPrompt', 1)")
            conn.execute("CREATE TABLE skills (name TEXT, directory TEXT, enabled_claude INTEGER)")
            conn.execute("INSERT INTO skills VALUES ('cae-harness', 'cae-harness', 1)")
            conn.commit()
            conn.close()

            mtime_before = db.stat().st_mtime_ns
            info = catalog.read_ccswitch_readonly(claude_home=claude_home, db_path=db)
            self.assertTrue(info["db_present"])
            self.assertEqual(info["schema_version"], 31)
            self.assertEqual(info["active_card"], "KimiCard")
            self.assertEqual(info["active_model"], "k3.1-pro[1m]")
            self.assertEqual(len(info["cards"]), 2)
            self.assertIn("codex", info["cards_by_app"])
            warn_codes = {w["code"] for w in info["warnings"]}
            self.assertIn("ccswitch_enabled_prompts_override_risk", warn_codes)
            self.assertIn("ccswitch_legacy_skill_enabled", warn_codes)
            self.assertIn("claude_settings_card_model_mismatch", warn_codes)
            self.assertEqual(db.stat().st_mtime_ns, mtime_before)

    def test_zero_context_selection_card_under_200_bytes(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l2-card-") as tmp:
            out_dir = Path(tmp) / "cards"
            fake_fleet = {
                "timestamp": "2026-12-15T12:00:00+00:00",
                "python": "3.14.11",
                "clients": {
                    c: {
                        "installed": True,
                        "cli_path": f"/usr/bin/{c}",
                        "cli_version": "1.0.0",
                        "cache_client_version": "",
                        "auth_ready": True,
                        "auth_hint": "ok",
                        "models": [{"slug": f"{c}-model", "display": f"{c}-model", "source": "profile", "efforts": ["high"], "active": True}],
                    }
                    for c in catalog.CLIENTS
                },
            }
            with mock.patch.object(catalog, "discover_fleet", return_value=fake_fleet):
                card_path, uri, short_line = select_card.generate_selection_card(out_dir=out_dir)
            self.assertTrue(card_path.is_file())
            self.assertTrue(uri.startswith("file:///"))
            self.assertLess(len(short_line.encode("utf-8")), 200)
            html_body = card_path.read_text(encoding="utf-8")
            for c in catalog.CLIENTS:
                self.assertIn(f'data-client="{c}"', html_body)
            self.assertIn("function pick(", html_body)
            self.assertIn("function syncEfforts(", html_body)
            self.assertIn('onchange="syncEfforts(', html_body)
            self.assertIn('<option value="off">off</option>', html_body)
            self.assertIn('<option value="ultra">ultra</option>', html_body)

    def _make_mock_cli(self, directory: Path, name: str, script_body: str) -> str:
        script = directory / f"{name}.py"
        script.write_text(script_body, encoding="utf-8")
        if os.name == "nt":
            wrapper = directory / f"{name}.cmd"
            wrapper.write_text(f'@"{sys.executable}" -B -X utf8 "{script}" %*\r\n', encoding="utf-8")
            return str(wrapper)
        wrapper = directory / name
        wrapper.write_text(f'#!/bin/sh\nexec "{sys.executable}" -B -X utf8 "{script}" "$@"\n', encoding="utf-8")
        wrapper.chmod(0o755)
        return str(wrapper)

    def test_run_peer_lifecycle_success_timeout_quota_and_recursion(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l2-run-") as tmp:
            root = Path(tmp).resolve()
            bin_dir = root / "bin"
            work_dir = root / "work"
            bin_dir.mkdir()
            work_dir.mkdir()

            # 1. 成功流式回执（不截断正文 + 独立 .stream.jsonl 日志）
            ok_exe = self._make_mock_cli(
                bin_dir,
                "mock_ok",
                (
                    "import json, sys\n"
                    "prompt = sys.stdin.read().strip()\n"
                    "print(json.dumps({'type':'init','model':'gpt-6.3-astra'}), flush=True)\n"
                    "print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'完整审查结论：' + ('X'*1200) + ' ' + prompt}}), flush=True)\n"
                ),
            )
            clean_env = {k: v for k, v in os.environ.items() if k not in ("UGUARD_PEER_DEPTH", "CAE_HARNESS_DEPTH")}
            with mock.patch.dict(os.environ, clean_env, clear=True):
                code, res = peer_agent.run_peer(
                    target="codex",
                    cwd=work_dir,
                    prompt="核对边界条件",
                    preset="review",
                    model="gpt-6.3-astra",
                    binary_override=ok_exe,
                )
            self.assertEqual(code, 0)
            self.assertEqual(res["confirmed_model"], "gpt-6.3-astra")
            self.assertTrue(Path(res["stream_log"]).is_file())
            self.assertTrue(Path(res["answer_file"]).is_file())
            self.assertTrue(Path(res["receipt_file"]).is_file())
            self.assertIn("X" * 1200, Path(res["answer_file"]).read_text(encoding="utf-8"))

            # 2. 超时杀进程树（返回 124）
            hang_exe = self._make_mock_cli(bin_dir, "mock_hang", "import time\ntime.sleep(30)\n")
            with mock.patch.dict(os.environ, clean_env, clear=True):
                code_t, res_t = peer_agent.run_peer(
                    target="codex",
                    cwd=work_dir,
                    prompt="超时测试",
                    timeout=0.6,
                    binary_override=hang_exe,
                )
            self.assertEqual(code_t, 124)
            self.assertEqual(res_t["error_code"], "timeout")

            # 3. quota_exhausted 立即停机（返回 2）
            quota_exe = self._make_mock_cli(
                bin_dir,
                "mock_quota",
                "import time\nprint('{\"error\":\"quota_exhausted\"}', flush=True)\ntime.sleep(10)\n",
            )
            with mock.patch.dict(os.environ, clean_env, clear=True):
                code_q, res_q = peer_agent.run_peer(
                    target="codex",
                    cwd=work_dir,
                    prompt="配额测试",
                    timeout=5.0,
                    binary_override=quota_exe,
                )
            self.assertEqual(code_q, 2)
            self.assertEqual(res_q["error_code"], "quota_exhausted")

            # 4. 单层防递归阻断
            with mock.patch.dict(os.environ, {**clean_env, "UGUARD_PEER_DEPTH": "1"}, clear=True):
                code_r, res_r = peer_agent.run_peer(
                    target="codex",
                    cwd=work_dir,
                    prompt="嵌套调用",
                    binary_override=ok_exe,
                )
            self.assertEqual(code_r, 2)
            self.assertEqual(res_r["error"], "nested_peer_blocked")

            # 5. 无客户端二进制时：真实执行返回 binary_not_found，只读 --dry-run 返回 dry_run=True 且 cli_installed=False
            missing_bin = {"client": "codex", "installed": False, "path": None, "version": "", "candidates": []}
            with (
                mock.patch.dict(os.environ, clean_env, clear=True),
                mock.patch.object(catalog, "resolve_client_binary", return_value=missing_bin),
            ):
                code_miss, res_miss = peer_agent.run_peer(target="codex", cwd=work_dir, prompt="检查", dry_run=False)
                self.assertEqual(code_miss, 2)
                self.assertEqual(res_miss["error"], "binary_not_found")
                code_dry, res_dry = peer_agent.run_peer(target="codex", cwd=work_dir, prompt="", dry_run=True)
                self.assertEqual(code_dry, 0)
                self.assertTrue(res_dry["dry_run"])
                self.assertFalse(res_dry["cli_installed"])

    def test_candidate_binary_discovery_and_semver_selection(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l2-bin-") as tmp:
            fake_home = Path(tmp).resolve()
            ext = ".exe" if os.name == "nt" else ""
            agy_bin = fake_home / ".gemini" / "bin" / f"agy{ext}"
            codex_pkg = fake_home / ".local" / "share" / "codex-package" / "bin" / f"codex{ext}"
            codex_path = fake_home / "alt-bin" / f"codex{ext}"
            for fp in (agy_bin, codex_pkg, codex_path):
                fp.parent.mkdir(parents=True, exist_ok=True)
                fp.write_bytes(b"stub")

            ver_map = {
                str(agy_bin): "1.5.31",
                str(codex_pkg): "0.177.3",
                str(codex_path): "0.177.4",
            }

            def fake_which(name: str) -> str | None:
                return str(codex_path) if name == "codex" else None

            env_patch = {"LOCALAPPDATA": str(fake_home / "AppData" / "Local"), "APPDATA": str(fake_home / "AppData" / "Roaming")}
            with (
                mock.patch.dict(os.environ, env_patch, clear=False),
                mock.patch.object(catalog.Path, "home", return_value=fake_home),
                mock.patch.object(catalog.shutil, "which", side_effect=fake_which),
                mock.patch.object(catalog, "_probe_binary_version", side_effect=lambda p: ver_map.get(p, "")),
            ):
                agy_res = catalog.resolve_client_binary("agy")
                self.assertTrue(agy_res["installed"])
                self.assertEqual(agy_res["path"], str(agy_bin))
                self.assertEqual(agy_res["version"], "1.5.31")

                codex_res = catalog.resolve_client_binary("codex")
                self.assertTrue(codex_res["installed"])
                self.assertEqual(codex_res["path"], str(codex_path))
                self.assertEqual(codex_res["version"], "0.177.4")

                ver_map[str(codex_pkg)] = "0.177.4"
                codex_tie = catalog.resolve_client_binary("codex")
                self.assertEqual(codex_tie["path"], str(codex_pkg))


if __name__ == "__main__":
    unittest.main()
