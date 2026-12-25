# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""L2 跨端协作（五端命令构造、纯只读 CC Switch 与 OpenCode、零上下文选型卡、全生命周期子进程管控）测试。"""

from __future__ import annotations

import contextlib
import inspect
import io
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

from runtime.l0_core import core
from runtime.l2_interop import catalog, peer_agent, select_card


class TestL2Interop(unittest.TestCase):
    def test_build_command_four_clients(self) -> None:
        c_agy = peer_agent.build_command("agy", model="gemini-4-neon", effort="high", readonly=True, skills=False, binary="/bin/agy")
        self.assertIn("--disable-slash-commands", c_agy)
        self.assertIn("--sandbox", c_agy)
        c_agy_off = peer_agent.build_command("agy", model="gemini-4-neon", effort="off", readonly=True, skills=True, binary="/bin/agy")
        self.assertEqual(c_agy_off[c_agy_off.index("--effort") + 1], "none")

        c_codex = peer_agent.build_command("codex", model="gpt-6.3-astra", effort="high", readonly=True, skills=False, cwd="/tmp/w", binary="/bin/codex")
        self.assertIn("exec", c_codex)
        self.assertIn("-a", c_codex)
        self.assertEqual(c_codex[c_codex.index("-a") + 1], "never")
        self.assertLess(c_codex.index("-a"), c_codex.index("exec"))
        self.assertNotIn('approval_policy="never"', c_codex)
        self.assertNotIn('model_reasoning_effort="high"', c_codex)
        self.assertLess(c_codex.index("exec"), c_codex.index("--effort"))
        self.assertEqual(c_codex[c_codex.index("--effort") + 1], "high")
        self.assertIn("skip_host_skill_discovery", c_codex)
        self.assertIn("read-only", c_codex)

        c_codex_headed = peer_agent.build_command(
            "codex", model="gpt-6.3-astra", effort="high", headed=True, readonly=True, cwd="/tmp/w", binary="/bin/codex"
        )
        self.assertNotIn("exec", c_codex_headed)
        self.assertNotIn("--effort", c_codex_headed)
        self.assertIn('model_reasoning_effort="high"', c_codex_headed)

        c_claude = peer_agent.build_command("claude", model="deepseek-flash[1m]", readonly=False, skills=True, binary="/bin/claude")
        self.assertIn("stream-json", c_claude)
        self.assertIn("acceptEdits", c_claude)
        self.assertIn("--permission-prompts", c_claude)
        self.assertEqual(c_claude[c_claude.index("--permission-prompts") + 1], "none")
        for forbidden in ("--bare", "--restricted", "--safe-mode"):
            self.assertNotIn(forbidden, c_claude)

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

        # DSH 后台模式经临时 --patch 支持 clean（禁用技能插件），仅前台交互 web 模式拒绝 skills=False
        c_dsh_clean = peer_agent.build_command(
            "dsh",
            model="deepseek-flash",
            readonly=True,
            skills=False,
            headed=False,
            dsh_patch_path="/tmp/clean.patch.json",
            binary="/bin/dsh",
        )
        self.assertIn("--patch", c_dsh_clean)
        self.assertEqual(c_dsh_clean[c_dsh_clean.index("--patch") + 1], "/tmp/clean.patch.json")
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
                    "sp = next(item for item in data if item.get('id') == 'session-persistence-jsonl')\n"
                    "sess_root = pathlib.Path(sp['config']['root'])\n"
                    "sess_dir = sess_root / 'mock-proj'\n"
                    "sess_dir.mkdir(parents=True, exist_ok=True)\n"
                    "(sess_dir / 'session.v1.jsonl.zst').write_bytes(b'ephemeral')\n"
                    f"pathlib.Path({str(seen_file)!r}).write_text(json.dumps({{'path': str(p), 'sess_root': str(sess_root), 'overlay': data}}), encoding='utf-8')\n"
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
            self.assertFalse(Path(recorded["sess_root"]).exists(), "临时 DSH session-persistence-jsonl 目录必须在结束后自动清理")
            self.assertFalse((dsh_home / "sessions").exists(), "无头 DSH 调用绝不得向 DSH_HOME/sessions 写入持久化会话")
            ids = {item["id"] for item in recorded["overlay"]}
            self.assertEqual(
                ids,
                {
                    "credentials",
                    "authorization",
                    "deepseek-account",
                    "agent-default-model",
                    "session-persistence-jsonl",
                    "spill-local",
                    "storage-json",
                },
            )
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
                found = {i["version"] for i in codex_res["installations"]}
                self.assertTrue({"0.177.3", "0.177.4"} <= found)

                ver_map[str(codex_pkg)] = "0.177.4"
                codex_tie = catalog.resolve_client_binary("codex")
                self.assertEqual(codex_tie["path"], str(codex_pkg))

    def test_stop_error_ignores_tool_result_semver_prerelease_and_card_persistent(self) -> None:
        # 1. _detect_stop_error 忽略 tool_result 中的字面文本，但对真实错误事件与纯文本诊断行保持即停
        tool_result_line = json.dumps({
            "type": "user",
            "message": {
                "role": "user",
                "content": [{
                    "type": "tool_result",
                    "tool_use_id": "t1",
                    "content": "规则说明：遇 quota_exhausted、insufficient_balance 或 missing_credential 立即停止重试。",
                }],
            },
        }, ensure_ascii=False)
        self.assertEqual(peer_agent._detect_stop_error(tool_result_line), "")

        assistant_quote_line = json.dumps({
            "type": "assistant",
            "message": {"role": "assistant", "content": [{"type": "text", "text": "源码包含 quota_exhausted 正则。"}]},
        }, ensure_ascii=False)
        self.assertEqual(peer_agent._detect_stop_error(assistant_quote_line), "")

        self.assertEqual(peer_agent._detect_stop_error('{"error":"quota_exhausted"}'), "quota_exhausted")
        self.assertEqual(
            peer_agent._detect_stop_error('{"type":"error","code":"insufficient_balance"}'),
            "insufficient_balance",
        )
        self.assertEqual(
            peer_agent._detect_stop_error('{"type":"result","is_error":true,"result":"insufficient_balance"}'),
            "insufficient_balance",
        )
        self.assertEqual(
            peer_agent._detect_stop_error('{"type":"turn.failed","error":{"message":"missing_credential"}}'),
            "missing_credential",
        )
        # 普通 stdout 非 JSON 行及 is_error=true 的 tool_result 不得误判为停机错误；stderr 诊断行实时触发
        self.assertEqual(peer_agent._detect_stop_error("普通 stdout 提及 quota_exhausted"), "")
        self.assertEqual(
            peer_agent._detect_stop_error('{"type":"tool_result","is_error":true,"content":"missing_credential"}'),
            "",
        )
        self.assertEqual(peer_agent._detect_stop_error("Error: 429 quota_exhausted", from_stderr=True), "quota_exhausted")

        # stderr 实时停机验证（子进程向 stderr 报 quota_exhausted 后立刻被回收，不等待 sleep）
        with tempfile.TemporaryDirectory(prefix="test-l2-stderr-stop-") as tmp:
            root = Path(tmp).resolve()
            bin_dir = root / "bin"
            work_dir = root / "work"
            bin_dir.mkdir()
            work_dir.mkdir()
            stderr_exe = self._make_mock_cli(
                bin_dir,
                "mock_stderr_quota",
                "import sys, time\nprint('Error: quota_exhausted', file=sys.stderr, flush=True)\ntime.sleep(15)\n",
            )
            clean_env = {k: v for k, v in os.environ.items() if k not in ("UGUARD_PEER_DEPTH", "CAE_HARNESS_DEPTH")}
            with mock.patch.dict(os.environ, clean_env, clear=True):
                code_s, res_s = peer_agent.run_peer(
                    target="codex",
                    cwd=work_dir,
                    prompt="stderr 实时停机测试",
                    timeout=10.0,
                    binary_override=stderr_exe,
                )
            self.assertEqual(code_s, 2)
            self.assertEqual(res_s["error_code"], "quota_exhausted")
            self.assertLess(res_s["duration_sec"], 5.0)

        # 2. _version_rank 保留预发布标签先后序
        self.assertLess(catalog._version_rank("0.3.0-alpha.2"), catalog._version_rank("0.3.0-beta.1"))
        self.assertLess(catalog._version_rank("0.3.0-beta.1"), catalog._version_rank("0.3.0-rc.1"))
        self.assertLess(catalog._version_rank("0.3.0-rc.1"), catalog._version_rank("0.3.0"))

        # 3. 选型卡包含 persistent 推理挡位，与 fleet_profile.json 保持一致
        sample_html = select_card._render_html({
            "timestamp": "2026-12-16T00:00:00Z",
            "clients": {
                c: {"installed": True, "auth_ready": True, "cli_version": "1.0", "auth_hint": "ok", "models": []}
                for c in catalog.CLIENTS
            },
        })
        self.assertIn('<option value="persistent">persistent</option>', sample_html)

    def test_empty_output_protocol_failure_and_diagnostics(self) -> None:
        events = [
            ("codex", {"type": "item.completed", "item": {
                "type": "agent_message", "text": "still reading", "phase": "commentary"}}, "no_output"),
            ("codex", {"type": "turn.failed", "error": {"message": "closed"}}, "peer_error"),
            ("codex", {"type": "item.completed", "item": {"type": "error", "message": "server failed"}}, "peer_error"),
            ("claude", {"type": "result", "subtype": "error_max_turns", "is_error": True,
                        "result": "maximum reached"}, "peer_error"),
            ("dsh", {"type": "final", "text": "diagnostic", "reason": {"kind": "failed"}}, "peer_error"),
            ("agy", {"event": "result", "result": {"status": "ERROR", "response": "diagnostic"}}, "peer_error"),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            clean = {k: v for k, v in os.environ.items() if k not in ("UGUARD_PEER_DEPTH", "CAE_HARNESS_DEPTH")}
            for idx, (target, event, expected) in enumerate(events):
                with self.subTest(target=target, idx=idx), mock.patch.dict(os.environ, clean, clear=True):
                    program = self._make_mock_cli(root, f"mock_empty_{idx}", (
                        "import sys, json\n"
                        "sys.stdin.read()\n"
                        "print('startup diagnostic')\n"
                        f"print({json.dumps(event)!r})\n"
                        "print('diagnostic', file=sys.stderr)\n"
                    ))
                    rc, result = peer_agent.run_peer(target=target, cwd=root, prompt="复核",
                                                      model="test", preset="review", binary_override=program)
                    self.assertNotEqual(rc, 0)
                    saved = json.loads(Path(result["receipt_file"]).read_bytes())
                    self.assertEqual(saved["error_code"], expected)
                    self.assertEqual(saved["exit_code"], rc)
                    self.assertEqual(saved["process_exit_code"], 0)
                    self.assertGreaterEqual(saved["stderr_line_count"], 1)
                    self.assertFalse(result["final_text"])
                    self.assertTrue(Path(saved["stream_log"]).is_file())
                    self.assertIn("未返回可见正文", Path(saved["answer_file"]).read_text(encoding="utf-8"))
                    if target == "dsh":
                        self.assertEqual(saved["cleanup_status"], "removed")

        def answer(text):
            return json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": text}})

        parsed = peer_agent._extract_stream_info("codex", [answer("正文")], stderr_lines=[answer("诊断")])
        self.assertEqual(parsed["final_text"], "正文")

        # Codex 0.178 启动时会以 item.completed/error 输出配置告警，不得误判为失败
        benign = [
            json.dumps({"type": "item.completed", "item": {
                "type": "error", "message": "Codex is ignoring 1 unrecognized configuration setting. Check for typos or deprecated settings."}}),
            json.dumps({"type": "item.completed", "item": {
                "type": "error", "message": "`[features].codex_hooks` is deprecated. Use `[features].hooks` instead."}}),
            json.dumps({"type": "item.completed", "item": {
                "type": "error", "message": "Under-development features enabled: skip_host_skill_discovery."}}),
            answer("正常结论"),
        ]
        benign_info = peer_agent._extract_stream_info("codex", benign)
        self.assertEqual(benign_info["error_code"], "")
        self.assertEqual(benign_info["final_text"], "正常结论")
        # 真正的失败或中止事件即使已有正文也应判失败
        fatal_item = [answer("正文"), json.dumps({"type": "item.completed", "item": {"type": "error", "message": "server failed"}})]
        self.assertEqual(peer_agent._extract_stream_info("codex", fatal_item)["error_code"], "peer_error")
        aborted = [answer("正文"), json.dumps({"type": "event_msg", "payload": {"type": "turn_aborted", "reason": "interrupted"}})]
        self.assertEqual(peer_agent._extract_stream_info("codex", aborted)["error_code"], "peer_error")

    def test_stateless_no_resume_and_four_client_session_isolation(self) -> None:
        # 1. --resume 与 resume 参数已彻底移除，不留会话持久化绕过后门
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            peer_agent._build_parser().parse_args(["--target", "codex", "--resume", "sess-1"])
        self.assertNotIn("resume", inspect.signature(peer_agent.build_command).parameters)
        self.assertNotIn("resume", inspect.signature(peer_agent.run_peer).parameters)

        # 2. 四端无头命令无条件保持无状态隔离参数与协议校准
        c_codex = peer_agent.build_command("codex", binary="/bin/codex")
        self.assertIn("--ephemeral", c_codex)
        self.assertNotIn("resume", c_codex)

        c_claude = peer_agent.build_command("claude", binary="/bin/claude")
        self.assertIn("--no-session-persistence", c_claude)
        self.assertNotIn("--resume", c_claude)

        # DSH 即使 native 认证且未指定模型/挡位也必须带 --patch 重定向持久化与溢出目录
        c_dsh = peer_agent.build_command("dsh", dsh_auth="native", binary="/bin/dsh")
        self.assertIn("--patch", c_dsh)
        self.assertNotIn("--session-id", c_dsh)

        # agy 无头使用 --input-format stream-json 且不带冲突的 -p；标准输入使用 event=user 协议
        c_agy = peer_agent.build_command("agy", model="gemini-4-neon", effort="high", readonly=True, skills=False, binary="/bin/agy")
        self.assertNotIn("-p", c_agy)
        self.assertNotIn("--resume", c_agy)
        self.assertIn("--input-format", c_agy)
        self.assertIn("--output-format", c_agy)
        agy_stdin = json.loads(peer_agent._prepare_stdin_payload("agy", "核查边界"))
        self.assertEqual(agy_stdin, {"event": "user", "message": {"content": "核查边界"}})
        self.assertEqual(
            peer_agent._detect_stop_error('{"event":"result","result":{"status":"ERROR","error":"quota_exhausted"}}'),
            "quota_exhausted",
        )

        # 3. agy 无头调用正常结束与超时中断时均按流式 conversation_id 精确调用 conversations clean --yes
        with tempfile.TemporaryDirectory(prefix="test-l2-agy-iso-") as tmp:
            root = Path(tmp).resolve()
            bin_dir = root / "bin"
            work_dir = root / "work"
            store_dir = root / "agy_store"
            bin_dir.mkdir()
            work_dir.mkdir()
            store_dir.mkdir()
            cleaned_log = root / "cleaned.txt"
            cid_ok = "c3b66b04-872b-4fbe-a3a4-058a026ef20a"
            cid_to = "9ec58bfd-4d67-4f5e-83a5-9d907e9c6b1f"

            mock_agy = self._make_mock_cli(
                bin_dir,
                "mock_agy",
                (
                    "import json, pathlib, sys, time\n"
                    f"store = pathlib.Path({str(store_dir)!r})\n"
                    f"clog = pathlib.Path({str(cleaned_log)!r})\n"
                    "args = sys.argv[1:]\n"
                    "if len(args) >= 4 and args[0] == 'conversations' and args[1] == 'clean' and args[2] == '--yes':\n"
                    "    cid = args[3]\n"
                    "    (store / f'{cid}.db').unlink(missing_ok=True)\n"
                    "    with clog.open('a', encoding='utf-8') as fp:\n"
                    "        fp.write(cid + '\\n')\n"
                    "    sys.exit(0)\n"
                    "raw = sys.stdin.read().strip()\n"
                    "msg = json.loads(raw)\n"
                    "assert msg.get('event') == 'user' and isinstance(msg.get('message', {}).get('content'), str), msg\n"
                    "prompt = msg['message']['content']\n"
                    f"cid = {cid_to!r} if 'SLEEP' in prompt else {cid_ok!r}\n"
                    "(store / f'{cid}.db').write_bytes(b'sqlite-session')\n"
                    "print(json.dumps({'event':'init','conversation_id':cid,'init':{'model':'gemini-4-neon'}}), flush=True)\n"
                    "if 'SLEEP' in prompt:\n"
                    "    time.sleep(15)\n"
                    "print(json.dumps({'event':'result','result':{'conversation_id':cid,'status':'SUCCESS','response':'AGY_OK'}}), flush=True)\n"
                ),
            )
            clean_env = {k: v for k, v in os.environ.items() if k not in ("UGUARD_PEER_DEPTH", "CAE_HARNESS_DEPTH")}
            with mock.patch.dict(os.environ, clean_env, clear=True):
                code_ok, res_ok = peer_agent.run_peer(
                    target="agy",
                    cwd=work_dir,
                    prompt="正常核查",
                    preset="clean",
                    model="gemini-4-neon",
                    effort="high",
                    binary_override=mock_agy,
                )
                self.assertEqual(code_ok, 0, res_ok)
                self.assertEqual(res_ok["final_text"], "AGY_OK")
                self.assertFalse((store_dir / f"{cid_ok}.db").exists(), "agy 正常结束后必须清理单次临时会话")

                code_to, res_to = peer_agent.run_peer(
                    target="agy",
                    cwd=work_dir,
                    prompt="SLEEP 超时清理测试",
                    preset="clean",
                    model="gemini-4-neon",
                    effort="high",
                    timeout=0.8,
                    binary_override=mock_agy,
                )
                self.assertEqual(code_to, 124, res_to)
                self.assertFalse((store_dir / f"{cid_to}.db").exists(), "agy 超时回收后仍必须按 init conversation_id 清理临时会话")

            cleaned_ids = cleaned_log.read_text(encoding="utf-8").splitlines()
            self.assertEqual(cleaned_ids, [cid_ok, cid_to])

            # 4. 若本机装有真实 dsh 且在当前测试环境下可正常启动，以只读 --dump-config 实测覆盖层与 DSH Cordis schema 100% 兼容（零 API 调用）
            real_dsh = catalog.resolve_client_binary("dsh")
            dsh_runnable = False
            if real_dsh["installed"] and real_dsh["path"]:
                try:
                    ver_chk = subprocess.run(
                        [real_dsh["path"], "--version"],
                        stdin=subprocess.DEVNULL,
                        capture_output=True,
                        timeout=10,
                        check=False,
                    )
                    dsh_runnable = ver_chk.returncode == 0
                except (OSError, subprocess.SubprocessError):
                    dsh_runnable = False
            if dsh_runnable and real_dsh["path"]:
                ephem_dir = root / "dsh_real_check"
                ov = peer_agent.build_dsh_patch_overlay(
                    model="deepseek-flash",
                    effort="low",
                    dsh_auth="native",
                    ephemeral_root=ephem_dir,
                    skills=False,
                )
                pfile = root / "real_overlay.json"
                pfile.write_text(json.dumps(ov, ensure_ascii=False), encoding="utf-8")
                chk = subprocess.run(
                    [real_dsh["path"], "--profile", "headless", "--patch", str(pfile), "--dump-config"],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=20,
                )
                self.assertEqual(chk.returncode, 0, chk.stderr)
                self.assertIn("session-persistence-jsonl", chk.stdout)
                self.assertIn("storage-json", chk.stdout)
                self.assertIn("deepseek-official", chk.stdout)
                self.assertIn(str(ephem_dir / "sessions"), chk.stdout)

    def test_v631_compatible_agents_writing_role_and_ccswitch_effective_model(self) -> None:
        profile = json.loads(catalog.default_profile_path().read_text(encoding="utf-8"))
        # 1. compatible_agents 使 deepseek-flash 同时服务 claude 与 dsh，且两款 flash 均标记 lightweight: true
        matrix_models = (profile.get("subscription_matrix") or {}).get("models") or {}
        ds_flash = matrix_models["deepseek-flash"]
        ds_flash_1m = matrix_models["deepseek-flash[1m]"]
        self.assertTrue(ds_flash.get("lightweight"), ds_flash)
        self.assertTrue(catalog.model_supports_client(ds_flash, "claude"))
        self.assertTrue(catalog.model_supports_client(ds_flash, "dsh"))
        self.assertTrue(ds_flash_1m.get("lightweight"), ds_flash_1m)
        self.assertTrue(catalog.model_supports_client(ds_flash_1m, "claude"))
        # 2. roles 包含锁定至 antigravity 的 writing 角色
        roles = profile.get("roles") or {}
        self.assertIn("writing", roles)
        self.assertEqual(roles["writing"].get("recommended_client"), "antigravity")

        # 3. read_ccswitch_readonly 同时保留 active_model 并输出 effective_model
        with tempfile.TemporaryDirectory(prefix="test-l2-eff-") as tmp:
            home = Path(tmp).resolve()
            claude_dir = home / ".claude"
            claude_dir.mkdir(parents=True)
            (claude_dir / "settings.json").write_text(
                json.dumps({"env": {"ANTHROPIC_MODEL": "deepseek-flash[1m]", "ANTHROPIC_BASE_URL": "https://api.deepseek.com/anthropic"}}),
                encoding="utf-8",
            )
            info = catalog.read_ccswitch_readonly(claude_home=claude_dir, db_path=home / "no-cc-switch.db")
            self.assertEqual(info.get("effective_model"), "deepseek-flash[1m]")
            self.assertEqual(info.get("active_model"), "deepseek-flash[1m]")

        # 4. 默认/auto 选型路径同样拦截所选模型不支持的显式 --effort 挡位
        with mock.patch.object(
            catalog,
            "_load_models_for_client",
            return_value=([{"slug": "deepseek-flash", "display": "deepseek-flash", "source": "profile", "efforts": ["off", "low", "high", "max"], "active": True}], ""),
        ):
            with self.assertRaises(ValueError):
                catalog.resolve_model_and_effort("dsh", "auto", "persistent")

    def test_dsh_clean_overlay_native_provider_web_fallback_and_auth_stop_errors(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l2-dsh-clean-") as tmp:
            root = Path(tmp).resolve()
            ov = peer_agent.build_dsh_patch_overlay(
                model="deepseek-flash",
                effort="low",
                dsh_auth="native",
                ephemeral_root=root / "ephem",
                skills=False,
            )
            by_id = {item["id"]: item for item in ov}
            self.assertEqual(by_id["agent-default-model"]["config"]["provider"], "deepseek-official")
            self.assertEqual(by_id["storage-json"]["config"]["root"], str((root / "ephem") / "storages"))
            for plugin_id in ("skill", "skill-filesystem", "tool-skill", "upstream-skills"):
                self.assertIn(plugin_id, by_id)
                self.assertTrue(by_id[plugin_id]["disabled"])

            # web profile fallback
            dsh_home = root / ".dsh"
            web_dir = dsh_home / "profiles" / "web"
            web_dir.mkdir(parents=True)
            (web_dir / "cordis.patch.yml").write_text(
                "- id: agent-default-model\n  config:\n    provider: deepseek-account\n    model: deepseek-flash\n",
                encoding="utf-8",
            )
            prof = catalog.probe_dsh_profile_readonly(dsh_home)
            self.assertEqual(prof["source"], "web_profile")
            self.assertEqual(prof["provider"], "deepseek-account")

        # 实机 DSH 认证停机错误匹配
        self.assertEqual(
            peer_agent._detect_stop_error("Error: ACCOUNT_SIGN_IN_REQUIRED", from_stderr=True),
            "missing_credential",
        )
        self.assertEqual(
            peer_agent._detect_stop_error('{"type":"error","message":"Authentication Fails (governor)"}'),
            "missing_credential",
        )

    def test_agy_flat_terminal_envelope_and_hex_semver(self) -> None:
        cid = "c3b66b04-872b-4fbe-a3a4-058a026ef20a"
        flat_ok = json.dumps({"conversation_id": cid, "status": "SUCCESS", "response": "FLAT_OK", "model": "gemini-4-neon"})
        self.assertEqual(peer_agent._extract_agy_conversation_id(flat_ok), cid)
        info_ok = peer_agent._extract_stream_info("agy", [flat_ok])
        self.assertEqual(info_ok["final_text"], "FLAT_OK")
        self.assertEqual(info_ok["confirmed_model"], "gemini-4-neon")
        self.assertEqual(info_ok["error_code"], "")

        # 正常终态正文引用停机错误关键词不得误报
        flat_quote = json.dumps({"conversation_id": cid, "status": "SUCCESS", "response": "规则包含 quota_exhausted"})
        self.assertEqual(peer_agent._detect_stop_error(flat_quote), "")

        flat_err = json.dumps({"conversation_id": cid, "status": "ERROR", "error": "quota_exhausted"})
        self.assertEqual(peer_agent._detect_stop_error(flat_err), "quota_exhausted")
        self.assertEqual(peer_agent._extract_stream_info("agy", [flat_err])["error_code"], "quota_exhausted")

        flat_cancel = json.dumps({"conversation_id": cid, "status": "CANCELED", "response": "aborted"})
        self.assertEqual(peer_agent._extract_stream_info("agy", [flat_cancel])["error_code"], "peer_error")

        # 十六进制提交哈希后缀不得被当作预发布版
        self.assertEqual(catalog._version_rank("2.10.0-e712547946"), catalog._version_rank("2.10.0"))
        self.assertLess(catalog._version_rank("0.179.0-alpha.5.1"), catalog._version_rank("0.179.0"))

    def test_redact_ccswitch_label_and_extended_ccswitch_readonly(self) -> None:
        self.assertEqual(catalog.redact_ccswitch_label("K3.1主+DS子代理"), "K3.1主+DS子代理")
        self.assertEqual(catalog.redact_ccswitch_label("OpenAI · Alice Smith"), "OpenAI · <REDACTED>")
        self.assertEqual(catalog.redact_ccswitch_label("alice@example.com"), "<EMAIL>")
        self.assertIn("<PHONE>", catalog.redact_ccswitch_label("账号 13800138000"))
        self.assertIn("<REDACTED_KEY>", catalog.redact_ccswitch_label("key sk-proj-abc1234567890"))
        self.assertIn("<USER_HOME>", catalog.redact_ccswitch_label(r"C:\Users\demo\cfg"))
        self.assertIn("<USER_HOME>", catalog.redact_ccswitch_label("/home/demo/cfg"))
        self.assertEqual(catalog.redact_ccswitch_label("张三个人"), "<REDACTED>个人")
        self.assertEqual(catalog.redact_ccswitch_label("PersonalProfile", "codex-acct-999"), "<REDACTED>")
        self.assertEqual(catalog.redact_ccswitch_label("managed:secretuser"), "managed:<REDACTED>")

        with tempfile.TemporaryDirectory(prefix="test-l2-cc-ext-") as tmp:
            root = Path(tmp).resolve()
            claude_home = root / ".claude"
            claude_home.mkdir()
            (claude_home / "settings.json").write_text(
                json.dumps({
                    "env": {
                        "ANTHROPIC_BASE_URL": "https://api.deepseek.com/anthropic",
                        "ANTHROPIC_MODEL": "deepseek-flash[1m]",
                        "ANTHROPIC_DEFAULT_FABLE_MODEL": "deepseek-flash[1m]",
                        "ANTHROPIC_DEFAULT_FABLE_MODEL_SUPPORTED_CAPABILITIES": "effort,max_effort",
                    },
                    "modelSettings": {
                        "deepseek-flash[1m]": {"effortLevel": "max"},
                        "deepseek-flash": {"effortLevel": "high"},
                    },
                }),
                encoding="utf-8",
            )
            db = root / "cc-switch.db"
            conn = sqlite3.connect(db)
            conn.execute("PRAGMA user_version = 31")
            conn.execute("CREATE TABLE providers (id TEXT, name TEXT, app_type TEXT, is_current INTEGER, settings_config TEXT, category TEXT)")
            conn.execute(
                "INSERT INTO providers VALUES (?, ?, ?, ?, ?, ?)",
                ("p-ds", "DeepSeek", "claude", 1, json.dumps({"env": {"ANTHROPIC_MODEL": "deepseek-flash[1m]", "ANTHROPIC_BASE_URL": "https://api.deepseek.com/anthropic"}}), "third_party"),
            )
            conn.execute(
                "INSERT INTO providers VALUES (?, ?, ?, ?, ?, ?)",
                ("codex-acct-1", "Codex · Bob Lee", "codex", 1, json.dumps({"config": 'model = "gpt-6.3-astra"\n'}), "official"),
            )
            conn.execute(
                "INSERT INTO providers VALUES (?, ?, ?, ?, ?, ?)",
                ("default", "Google Official", "agy", 1, json.dumps({"env": {}, "config": {"model": {"name": "Gemini 4 Carbon (High)"}}}), "official"),
            )
            conn.execute("CREATE TABLE mcp_servers (id TEXT, name TEXT, server_config TEXT, enabled_claude INTEGER, enabled_codex INTEGER)")
            conn.execute(
                "INSERT INTO mcp_servers VALUES (?, ?, ?, ?, ?)",
                ("zotero", "zotero", json.dumps({"type": "stdio", "command": r"C:\Users\demo\bin\uvx.exe", "env": {"API_KEY": "sk-secret12345678"}}), 1, 1),
            )
            conn.execute("CREATE TABLE proxy_config (app_type TEXT, enabled INTEGER, proxy_enabled INTEGER, live_takeover_active INTEGER, auto_failover_enabled INTEGER)")
            conn.execute("INSERT INTO proxy_config VALUES ('claude', 1, 1, 0, 0)")
            conn.execute("INSERT INTO proxy_config VALUES ('agy', 0, 0, 0, 0)")
            conn.commit()
            conn.close()

            info = catalog.read_ccswitch_readonly(claude_home=claude_home, db_path=db)
            self.assertEqual(info["read_error"], "")
            self.assertEqual(info["claude_settings_tuning"]["alias_models"]["fable"], "deepseek-flash[1m]")
            self.assertEqual(info["claude_settings_tuning"]["alias_capabilities"]["fable"], "effort,max_effort")
            self.assertEqual(info["claude_settings_tuning"]["model_settings_efforts"]["deepseek-flash"], "high")
            self.assertEqual(info["active_codex_card"], "Codex · <REDACTED>")
            self.assertEqual(info["active_agy_card"], "Google Official")
            self.assertEqual(info["active_agy_card_model"], "Gemini 4 Carbon (High)")
            self.assertFalse(info["agy_takeover_active"])
            # proxy_takeover 严格只看 live_takeover_active != 0
            self.assertEqual(info["proxy_takeover"], [])
            self.assertTrue(info["proxy_configs"]["claude"]["proxy_enabled"])
            self.assertFalse(info["proxy_configs"]["claude"]["live_takeover_active"])
            self.assertEqual(len(info["mcp_servers"]), 1)
            self.assertEqual(info["mcp_servers"][0]["command_name"], "uvx.exe")
            self.assertEqual(info["mcp_servers"][0]["enabled_apps"], ["claude", "codex"])
            self.assertNotIn("sk-secret", json.dumps(info, ensure_ascii=False))
            self.assertNotIn("Bob Lee", json.dumps(info, ensure_ascii=False))

            # 损坏 DB 触发重试并报告 read_error + ccswitch_db_read_failed 告警
            bad_db = root / "corrupt.db"
            bad_db.write_bytes(b"not-a-valid-sqlite-database-file")
            bad_info = catalog.read_ccswitch_readonly(claude_home=claude_home, db_path=bad_db)
            self.assertTrue(bad_info["db_present"])
            self.assertTrue(bad_info["read_error"])
            self.assertIn("ccswitch_db_read_failed", {w["code"] for w in bad_info["warnings"]})

            # read_codex_config_readonly 提取 features 布尔表
            codex_home = root / ".codex"
            codex_home.mkdir()
            (codex_home / "config.toml").write_text(
                'model = "gpt-6.3-astra"\n[features]\nhooks = true\nskip_host_skill_discovery = false\n',
                encoding="utf-8",
            )
            ccfg = catalog.read_codex_config_readonly(codex_home)
            self.assertEqual(ccfg["features"], {"hooks": True, "skip_host_skill_discovery": False})

    def test_codex_and_agy_auth_dual_state_tree_lock_and_claude_family_lock(self) -> None:
        profile_path = REPO_ROOT / "template" / "skills" / "cae-interop" / "fleet_profile.json"
        profile = json.loads(profile_path.read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory(prefix="test-l2-dual-") as tmp:
            root = Path(tmp).resolve()
            codex_home = root / ".codex"
            codex_home.mkdir()
            base_env = {
                k: v for k, v in os.environ.items()
                if k not in ("CODEX_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "GOOGLE_GEMINI_BASE_URL", "AGY_ADC_AUTH", "GOOGLE_GENAI_USE_VERTEXAI")
            }
            base_env["CODEX_HOME"] = str(codex_home)
            base_env["XDG_CONFIG_HOME"] = str(root / ".config")

            # 1. Codex 认证就绪：仅 OPENAI_API_KEY 不可就绪并给明确提示；CODEX_API_KEY 或 auth.json 就绪
            with mock.patch.dict(os.environ, base_env, clear=True):
                self.assertFalse(catalog.probe_auth_readiness("codex")["ready"])
            with mock.patch.dict(os.environ, {**base_env, "OPENAI_API_KEY": "sk-only-openai"}, clear=True):
                r_oai = catalog.probe_auth_readiness("codex")
                self.assertFalse(r_oai["ready"])
                self.assertIn("CODEX_API_KEY", r_oai["hint"])
            with mock.patch.dict(os.environ, {**base_env, "CODEX_API_KEY": "sk-codex"}, clear=True):
                self.assertTrue(catalog.probe_auth_readiness("codex")["ready"])

            # 2. AGY 空目录不得假阳性 ready=True
            (root / ".gemini" / "antigravity").mkdir(parents=True)
            (root / ".gemini" / "antigravity-cli").mkdir(parents=True)
            empty_cc = {"agy_takeover_active": False}
            with mock.patch.dict(os.environ, base_env, clear=True):
                st_empty = catalog.probe_agy_auth_dual_state_readonly(home=root, cc_snapshot=empty_cc)
                self.assertFalse(st_empty["ready"])
                self.assertEqual(st_empty["auth_mode"], "none")

                # Windows cmdkey 原始字节（含非 UTF-8 GBK 中文头字节）双态识别（跨平台安全，不覆盖全局 os.name）
                gbk_cmdkey = "目标: LegacyGeneric:target=gemini:antigravity-unified\r\n目标: LegacyGeneric:target=antigravity.byok:gemini_api_key\r\n".encode("gbk")
                parsed_targets = catalog._parse_windows_cmdkey_bytes(gbk_cmdkey)
                self.assertEqual(parsed_targets, (True, True))
                if os.name == "nt":
                    fake_proc = subprocess.CompletedProcess(["cmdkey", "/list"], 0, stdout=gbk_cmdkey, stderr=b"")
                    with mock.patch.object(catalog.subprocess, "run", return_value=fake_proc):
                        st_win = catalog.probe_agy_auth_dual_state_readonly(home=root, cc_snapshot=empty_cc, check_win_cred=True)
                else:
                    with mock.patch.object(catalog, "_probe_windows_cmdkey_targets", return_value=parsed_targets):
                        st_win = catalog.probe_agy_auth_dual_state_readonly(home=root, cc_snapshot=empty_cc, check_win_cred=True)
                self.assertTrue(st_win["ready"])
                self.assertTrue(st_win["account_oauth_present"])
                self.assertTrue(st_win["api_override_active"])
                self.assertIn("desktop_app_byok", st_win["api_override_sources"])
                self.assertEqual(st_win["auth_mode"], "temporary_api_override")

                # Linux/WSL byok-secrets.json 体积判定（<=2 字节不视为 BYOK，>2 字节触发）
                byok_path = root / ".config" / "antigravity" / "byok-secrets.json"
                byok_path.parent.mkdir(parents=True, exist_ok=True)
                byok_path.write_text("{}", encoding="utf-8")
                self.assertFalse(catalog.probe_agy_auth_dual_state_readonly(home=root, cc_snapshot=empty_cc)["api_override_active"])
                byok_path.write_text('{"gemini":"x"}', encoding="utf-8")
                st_lin = catalog.probe_agy_auth_dual_state_readonly(home=root, cc_snapshot=empty_cc)
                self.assertTrue(st_lin["api_override_active"])
                self.assertIn("desktop_app_byok", st_lin["api_override_sources"])

                # 3. AGY 目录树锁定：api_override_active=True 冻结 local_catalog；常规 OAuth 态清洗后缀与禁用项并锁定 Neon->Carbon->Hydrogen
                (root / ".gemini" / "antigravity" / "model_catalog.json").write_text(
                    json.dumps({
                        "models": [
                            {"slug": "gemini-9-api-only"},
                            {"slug": "gemini-helium-high"},
                            {"slug": "claude-opus-5-5-high"},
                            {"slug": "gemini-pro-orchestrator"},
                            {"slug": "gemini-api://gemini-2.5-pro"},
                            {"slug": "gemini-4-hydrogen-high"},
                            {"slug": "gemini-4-neon-xhigh"},
                        ]
                    }),
                    encoding="utf-8",
                )
                with mock.patch.object(catalog.Path, "home", return_value=root):
                    frozen_models, _ = catalog._load_models_for_client("agy", profile, agy_auth={"api_override_active": True})
                    self.assertEqual([m["slug"] for m in frozen_models], ["gemini-4-neon", "gemini-4-carbon", "gemini-4-hydrogen"])

                    oauth_models, _ = catalog._load_models_for_client("agy", profile, agy_auth={"api_override_active": False})
                    self.assertEqual([m["slug"] for m in oauth_models[:3]], ["gemini-4-neon", "gemini-4-carbon", "gemini-4-hydrogen"])
                    slugs_set = {m["slug"] for m in oauth_models}
                    for excluded in ("gemini-helium", "gemini-helium-high", "claude-opus-5-5", "claude-opus-5-5-high", "gemini-pro-orchestrator", "gemini-4-neon-xhigh"):
                        self.assertNotIn(excluded, slugs_set)
                    # local_catalog 不得抹空 profile supported_efforts
                    neon_row = next(m for m in oauth_models if m["slug"] == "gemini-4-neon")
                    self.assertIn("high", neon_row["efforts"])
                    self.assertIn("xhigh", neon_row["efforts"])

                    # 默认解析偏好 main_tier="high"；停用模型 gemini-helium 原样传递并校验挡位
                    with mock.patch.object(catalog, "probe_agy_auth_dual_state_readonly", return_value={"api_override_active": True}):
                        m_def, e_def, _ = catalog.resolve_model_and_effort("agy", "", "", profile_path=profile_path)
                        self.assertEqual((m_def, e_def), ("gemini-4-neon", "high"))
                        m_he, e_he, src_he = catalog.resolve_model_and_effort("agy", "gemini-helium", "high", profile_path=profile_path)
                        self.assertEqual((m_he, e_he, src_he), ("gemini-helium", "high", "explicit_passthrough"))
                        with self.assertRaises(ValueError):
                            catalog.resolve_model_and_effort("agy", "gemini-helium", "persistent", profile_path=profile_path)

            # 4. Claude DeepSeek 家族锁定：排除未激活 Kimi 卡片、拦截已知跨供应商模型，保留 model="test" 原样传递
            ds_cc = {
                "settings_model": "deepseek-flash[1m]",
                "active_card": "DeepSeek",
                "active_model": "deepseek-flash[1m]",
                "effective_model": "deepseek-flash[1m]",
                "proxy_takeover": [],
                "agy_takeover_active": False,
                "claude_settings_tuning": {
                    "base_url": "https://api.deepseek.com/anthropic",
                    "model": "deepseek-flash[1m]",
                    "subagent_model": "deepseek-flash",
                    "alias_models": {"opus": "deepseek-flash[1m]", "sonnet": "deepseek-flash[1m]", "haiku": "deepseek-flash"},
                },
                "active_card_tuning": {"base_url": "https://api.deepseek.com/anthropic", "model": "deepseek-flash[1m]"},
                "cards": [
                    {"name": "DeepSeek", "model": "deepseek-flash[1m]", "active": True},
                    {"name": "Kimi", "model": "k3.1-pro[1m]", "active": False},
                ],
            }
            with mock.patch.object(catalog, "read_ccswitch_readonly", return_value=ds_cc):
                cl_models, _ = catalog._load_models_for_client("claude", profile, cc_snapshot=ds_cc)
                cl_slugs = {m["slug"] for m in cl_models}
                self.assertIn("deepseek-flash[1m]", cl_slugs)
                self.assertNotIn("k3.1-pro[1m]", cl_slugs)
                for blocked in ("kimi", "k3.1-pro[1m]", "claude-sonnet-4-6", "gpt-6.3-astra", "gemini-4-neon"):
                    with self.assertRaises(ValueError, msg=blocked):
                        catalog.resolve_model_and_effort("claude", blocked, "", profile_path=profile_path)
                self.assertEqual(
                    catalog.resolve_model_and_effort("claude", "test", "", profile_path=profile_path),
                    ("test", "", "explicit_passthrough"),
                )

            # 5. discover_fleet 单次读取 CC Switch 并暴露 agy/dsh 认证字段；select_card 剥离 cc_switch 与 auth_hint 卡片名并开放 DSH clean 与 none 挡位
            ds_cc_with_leak = {
                **ds_cc,
                "active_card": "SECRET_CARD_LEAK_MARKER · alice@example.com sk-proj-abc1234567890",
            }
            with (
                mock.patch.dict(os.environ, base_env, clear=True),
                mock.patch.object(catalog, "read_ccswitch_readonly", return_value=ds_cc_with_leak) as m_cc,
                mock.patch.object(catalog, "resolve_client_binary", return_value={"installed": False, "path": None, "version": "", "installations": []}),
                mock.patch.object(catalog, "_probe_windows_cmdkey_targets", return_value=(False, False)),
                mock.patch.object(catalog.Path, "home", return_value=root),
            ):
                fleet = catalog.discover_fleet(profile_path=profile_path)
            self.assertEqual(m_cc.call_count, 1)
            self.assertIn("auth_mode", fleet["clients"]["agy"])
            self.assertIn("api_override_active", fleet["clients"]["agy"])
            self.assertIn("api_override_sources", fleet["clients"]["agy"])
            self.assertIn("auth_mode", fleet["clients"]["dsh"])
            self.assertIn("auth_source", fleet["clients"]["dsh"])
            self.assertIn("auth_provider", fleet["clients"]["dsh"])
            self.assertNotIn("alice@example.com", fleet["clients"]["claude"]["auth_hint"])
            self.assertNotIn("sk-proj-abc1234567890", fleet["clients"]["claude"]["auth_hint"])

            fleet["clients"]["claude"]["cc_switch"] = {"active_card": "SECRET_CARD_LEAK_MARKER", "cards": [{"name": "alice@example.com"}]}
            fleet["clients"]["claude"]["auth_hint"] = "CC Switch: SECRET_CARD_LEAK_MARKER alice@example.com sk-proj-abc1234567890"
            fleet["clients"]["agy"]["cli_path"] = r"C:\Users\demo\.gemini\bin\agy.exe"
            html_out = select_card._render_html(fleet)
            self.assertNotIn("SECRET_CARD_LEAK_MARKER", html_out)
            self.assertNotIn("alice@example.com", html_out)
            self.assertNotIn("sk-proj-abc1234567890", html_out)
            self.assertNotIn(r"\.gemini\bin\agy.exe", html_out)
            self.assertIn('<option value="none">none</option>', html_out)
            self.assertNotIn('option value="clean" disabled', html_out)

            # 6. Windows GUI wrapper 排除 antigravity.cmd 与 antigravity-ide*（跨平台安全，不覆盖全局 os.name）
            local_app = root / "AppData" / "Local"
            gui_dir = local_app / "Programs" / "Antigravity" / "bin"
            ide_dir = local_app / "Programs" / "Antigravity IDE" / "bin"
            gui_dir.mkdir(parents=True, exist_ok=True)
            ide_dir.mkdir(parents=True, exist_ok=True)
            (gui_dir / "antigravity.cmd").write_bytes(b"gui")
            (ide_dir / "antigravity-ide.cmd").write_bytes(b"gui")
            real_agy = root / ".gemini" / "bin" / ("agy.exe" if os.name == "nt" else "agy")
            real_agy.parent.mkdir(parents=True, exist_ok=True)
            real_agy.write_bytes(b"cli")
            self.assertTrue(catalog._is_gui_wrapper_path(gui_dir / "antigravity.cmd", is_windows=True))
            self.assertTrue(catalog._is_gui_wrapper_path(ide_dir / "antigravity-ide.cmd", is_windows=True))
            self.assertTrue(catalog._is_gui_wrapper_path(ide_dir / "antigravity-ide.exe", is_windows=True))
            self.assertFalse(catalog._is_gui_wrapper_path(real_agy, is_windows=True))
            if os.name == "nt":
                with (
                    mock.patch.dict(os.environ, {"LOCALAPPDATA": str(local_app), "APPDATA": str(root / "AppData" / "Roaming")}, clear=False),
                    mock.patch.object(catalog.Path, "home", return_value=root),
                    mock.patch.object(catalog.shutil, "which", return_value=str(ide_dir / "antigravity-ide.cmd")),
                ):
                    cands = catalog._candidate_binaries("agy")
                self.assertIn(str(real_agy), cands)
                self.assertFalse(any(Path(c).name.lower() in ("antigravity.cmd", "antigravity-ide.cmd") for c in cands))
                self.assertFalse(any("antigravity ide" in c.lower() for c in cands))
            else:
                npm_codex = root / ".npm-global" / "bin" / "codex"
                npm_codex.parent.mkdir(parents=True, exist_ok=True)
                npm_codex.write_bytes(b"cli")
                with (
                    mock.patch.object(catalog.Path, "home", return_value=root),
                    mock.patch.object(catalog.shutil, "which", return_value=None),
                ):
                    cands_agy = catalog._candidate_binaries("agy")
                    cands_codex = catalog._candidate_binaries("codex")
                self.assertIn(str(real_agy), cands_agy)
                self.assertIn(str(npm_codex), cands_codex)

    def test_p0_1_model_effort_validation_codex_separator_and_cmd_shim_hardening(self) -> None:
        # 1. 模型标识允许 [1m] 方括号后缀，拒绝前导连字符与 shell/控制元字符
        for ok_model in ("deepseek-flash[1m]", "deepseek-v4-pro[1m]", "k3.1-pro[1m]", "gpt-6.3-astra", "gemini-4-neon"):
            self.assertEqual(catalog.validate_model_name(ok_model), ok_model)
        for bad_model in (
            "--dangerously-skip-permissions",
            "-m",
            'm"&echo SPLIT>x&rem ',
            "model\ninjected",
            "model;id",
        ):
            with self.assertRaises(ValueError, msg=bad_model):
                peer_agent.build_command("claude", "hi", model=bad_model, binary="/bin/claude")
            with self.assertRaises(ValueError, msg=bad_model):
                catalog.resolve_model_and_effort("claude", bad_model, "")

        # 2. 推理挡位拒绝 TOML/控制字符注入，同时放行合法挡位含 persistent 与 agy off->none（codex 无头 exec 用 --effort，交互用 -c）
        for bad_effort in ('high"\nmodel="x', "--flag", "high&calc", "unknown_tier"):
            with self.assertRaises(ValueError, msg=bad_effort):
                peer_agent.build_command("codex", "hi", effort=bad_effort, binary="/bin/codex")
        c_codex_pers = peer_agent.build_command("codex", model="gpt-6.3-astra", effort="persistent", binary="/bin/codex")
        self.assertEqual(c_codex_pers[c_codex_pers.index("--effort") + 1], "persistent")
        c_codex_pers_headed = peer_agent.build_command(
            "codex", model="gpt-6.3-astra", effort="persistent", headed=True, binary="/bin/codex"
        )
        self.assertIn('model_reasoning_effort="persistent"', c_codex_pers_headed)

        # 3. Codex 前台交互模式在提示词前插入 "--" 阻断选项注入
        c_headed = peer_agent.build_command(
            "codex",
            "--dangerously-bypass-approvals-and-sandbox",
            headed=True,
            binary="/bin/codex",
        )
        self.assertEqual(c_headed[-2:], ["--", "--dangerously-bypass-approvals-and-sandbox"])

        # 4. Windows .cmd 包装器：拦截 cmd.exe 元字符；标准 npm .cmd shim 直接解析为 [node_exe, entry_js]
        with tempfile.TemporaryDirectory(prefix="test-l2-cmd-") as tmp:
            root = Path(tmp).resolve()
            plain_cmd = root / "mock_peer.cmd"
            plain_cmd.write_text("@echo off\r\necho ARGS=%*\r\n", encoding="utf-8")

            # 非 npm .cmd 拒绝含 cmd.exe 元字符的 headed prompt、cwd 与 dsh_patch_path
            with self.assertRaises(ValueError):
                peer_agent.build_command("codex", 'hello"&echo SPLIT>m&rem ', headed=True, binary=str(plain_cmd))
            with self.assertRaises(ValueError):
                peer_agent.build_command("agy", "hi&calc", headed=True, binary=str(plain_cmd))
            with self.assertRaises(ValueError):
                peer_agent.build_command("codex", "hi", cwd=str(root / "bad&dir"), binary=str(plain_cmd))
            with self.assertRaises(ValueError):
                peer_agent.build_command("dsh", "", dsh_patch_path=str(root / "bad&patch.json"), binary=str(plain_cmd))
            # 合法 codex effort="high"（交互 -c 与无头 --effort）与 dry-run 占位符在 .cmd 下继续放行
            c_safe_cmd_headed = peer_agent.build_command(
                "codex", model="gpt-6.3-astra", effort="high", headed=True, cwd=str(root), binary=str(plain_cmd)
            )
            self.assertIn('model_reasoning_effort="high"', c_safe_cmd_headed)
            c_safe_cmd_exec = peer_agent.build_command(
                "codex", model="gpt-6.3-astra", effort="high", headed=False, cwd=str(root), binary=str(plain_cmd)
            )
            self.assertEqual(c_safe_cmd_exec[c_safe_cmd_exec.index("--effort") + 1], "high")
            c_dsh_dry = peer_agent.build_command("dsh", model="deepseek-flash", effort="high", cwd=str(root), binary=str(plain_cmd))
            self.assertIn("<temp_dsh_overlay.json>", c_dsh_dry)

            # 标准 npm .cmd shim 直接解析为 [node_exe, entry_js] 绕过 cmd.exe
            npm_dir = root / "npm"
            entry_js = npm_dir / "node_modules" / "@openai" / "codex" / "bin" / "codex.js"
            entry_js.parent.mkdir(parents=True, exist_ok=True)
            entry_js.write_text("console.log('ok');\n", encoding="utf-8")
            fake_node = npm_dir / "node.exe"
            fake_node.write_bytes(b"node")
            npm_shim = npm_dir / "codex.cmd"
            npm_shim.write_text(
                "\r\n".join([
                    "@ECHO off",
                    "GOTO start",
                    ":find_dp0",
                    "SET dp0=%~dp0",
                    "EXIT /b",
                    ":start",
                    "SETLOCAL",
                    "CALL :find_dp0",
                    'IF EXIST "%dp0%\\node.exe" (',
                    '  SET "_prog=%dp0%\\node.exe"',
                    ") ELSE (",
                    '  SET "_prog=node"',
                    "  SET PATHEXT=%PATHEXT:;.JS;=;%",
                    ")",
                    'endLocal & goto #_undefined_# 2>NUL || title %COMSPEC% & "%_prog%"  "%dp0%\\node_modules\\@openai\\codex\\bin\\codex.js" %*',
                    "",
                ]),
                encoding="utf-8",
            )
            c_npm = peer_agent.build_command("codex", "hello&world", headed=True, cwd=str(root), binary=str(npm_shim))
            self.assertEqual(c_npm[0], str(fake_node))
            self.assertEqual(c_npm[1], str(entry_js.resolve()))
            self.assertEqual(c_npm[-2:], ["--", "hello&world"])

            # Electron dsh.cmd（含 ELECTRON_RUN_AS_NODE）不得被误解析为纯 Node shim
            electron_cmd = npm_dir / "dsh.cmd"
            electron_cmd.write_text(
                '@echo off\r\nset "ELECTRON_RUN_AS_NODE=1"\r\n"%~dp0\\node.exe" "%~dp0\\node_modules\\@openai\\codex\\bin\\codex.js" %*\r\n',
                encoding="utf-8",
            )
            self.assertIsNone(peer_agent._resolve_npm_cmd_shim(str(electron_cmd)))

    def test_p0_2_sqlite_column_injection_blocked_and_url_redacted(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l2-sqli-") as tmp:
            root = Path(tmp).resolve()
            claude_home = root / ".claude"
            claude_home.mkdir()
            (claude_home / "settings.json").write_text(
                json.dumps({
                    "env": {
                        "ANTHROPIC_BASE_URL": "https://user:topsecret@proxy.example.invalid:8443/v1?api_key=sk-fake987654321#frag",
                        "ANTHROPIC_MODEL": "deepseek-flash[1m]",
                    }
                }),
                encoding="utf-8",
            )
            db = root / "cc-switch.db"
            conn = sqlite3.connect(db)
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA user_version = 31")
            conn.execute("CREATE TABLE providers (id TEXT, name TEXT, app_type TEXT, is_current INTEGER, settings_config TEXT, category TEXT)")
            conn.execute(
                "INSERT INTO providers VALUES (?, ?, ?, ?, ?, ?)",
                (
                    "p1",
                    "DeepSeek Official",
                    "claude",
                    1,
                    json.dumps({
                        "env": {
                            "ANTHROPIC_AUTH_TOKEN": "CUSTOM_SECRET_VAL_XYZ987654",
                            "ANTHROPIC_BASE_URL": "https://alice:pw123@relay.example.invalid/sk-proj-abc1234567890/anthropic?token=secret",
                            "ANTHROPIC_MODEL": "deepseek-flash[1m]",
                        }
                    }),
                    "third_party",
                ),
            )
            # 在 skills 与 mcp_servers 中注入恶意 enabled_* 列名企图 UNION SELECT providers.settings_config
            conn.execute(
                'CREATE TABLE skills (name TEXT, directory TEXT, enabled_claude INTEGER, '
                '"enabled_1 FROM skills UNION SELECT name,settings_config,1,1 FROM providers --" INTEGER)'
            )
            conn.execute("INSERT INTO skills VALUES ('safe-skill', 'safe-dir', 1, 1)")
            conn.execute(
                'CREATE TABLE mcp_servers (id TEXT, name TEXT, server_config TEXT, enabled_claude INTEGER, '
                '"enabled_1 FROM mcp_servers UNION SELECT id,settings_config,\'{}\',1,1 FROM providers --" INTEGER)'
            )
            conn.execute("INSERT INTO mcp_servers VALUES ('m1', 'zotero', '{\"type\":\"stdio\",\"command\":\"uvx\"}', 1, 1)")
            conn.commit()
            conn.close()

            info = catalog.read_ccswitch_readonly(claude_home=claude_home, db_path=db)
            dumped = json.dumps(info, ensure_ascii=False)
            self.assertEqual(info["read_error"], "")
            self.assertNotIn("CUSTOM_SECRET_VAL_XYZ987654", dumped)
            self.assertNotIn("topsecret", dumped)
            self.assertNotIn("pw123", dumped)
            self.assertNotIn("sk-fake987654321", dumped)
            self.assertNotIn("sk-proj-abc1234567890", dumped)
            self.assertEqual(info["claude_settings_tuning"]["base_url"], "https://proxy.example.invalid:8443/v1")
            self.assertEqual(info["active_card_tuning"]["base_url"], "https://relay.example.invalid/<REDACTED_KEY>/anthropic")
            self.assertEqual(info["active_cards_by_app"]["claude"]["base_url"], "https://relay.example.invalid/<REDACTED_KEY>/anthropic")
            self.assertEqual(len(info["enabled_skills"]), 1)
            self.assertEqual(info["enabled_skills"][0]["enabled_apps"], ["claude"])
            self.assertEqual(len(info["mcp_servers"]), 1)
            self.assertEqual(info["mcp_servers"][0]["enabled_apps"], ["claude"])

            # 复用 L0 core.readonly_sqlite_snapshot 与 core.quote_sqlite_ident，删除 catalog 本地重复实现
            self.assertFalse(hasattr(catalog, "_copy_bounded_safe_file"))
            self.assertFalse(hasattr(catalog, "_qident"))
            self.assertFalse(hasattr(catalog, "_SEMVER_RANK_RE"))

            # 超出大小上限的只读副本复制必须拒绝，且默认上限提升至 512 MiB 以容纳含代理日志的真实 cc-switch.db
            self.assertEqual(catalog._MAX_CCSWITCH_DB_BYTES, 512 * 1024 * 1024)
            with self.assertRaises(ValueError):
                with core.readonly_sqlite_snapshot(db, max_bytes=32):
                    pass

            # read_error 仅脱敏密钥与邮箱，绝不将中文排障正文与本机诊断路径损毁为 <REDACTED>副<REDACTED>
            fake_sk = "sk-proj-" + ("X" * 24)
            diag_err = (
                r"文件超出只读副本上限 (67108864 字节): C:\Users\demo\cc-switch.db "
                f"owner=alice@example.com key={fake_sk}"
            )
            with mock.patch.object(core, "readonly_sqlite_snapshot", side_effect=ValueError(diag_err)):
                err_info = catalog.read_ccswitch_readonly(claude_home=claude_home, db_path=db)
            self.assertIn("文件超出只读副本上限 (67108864 字节)", err_info["read_error"])
            self.assertIn(r"C:\Users\demo\cc-switch.db", err_info["read_error"])
            self.assertNotIn("<REDACTED>副<REDACTED>", err_info["read_error"])
            self.assertNotIn("alice@example.com", err_info["read_error"])
            self.assertNotIn(fake_sk, err_info["read_error"])
            self.assertIn("<EMAIL>", err_info["read_error"])
            self.assertIn("<REDACTED_KEY>", err_info["read_error"])

    def test_p1_wsl_wrapper_redaction_agy_off_and_card_limits(self) -> None:
        # 1. 非 Windows GUI 包装器与 WSL /mnt/[a-z]/ 路径过滤
        with tempfile.TemporaryDirectory(prefix="test-l2-p1-") as tmp:
            root = Path(tmp).resolve()
            app_root = root / "opt" / "Antigravity"
            (app_root / "bin").mkdir(parents=True)
            (app_root / "resources").mkdir(parents=True)
            (app_root / "resources" / "app.asar").write_bytes(b"asar")
            bin_agy_gui = app_root / "bin" / "antigravity"
            bin_agy_gui.write_bytes(b"#!/bin/sh\necho gui\n")
            self.assertTrue(catalog._is_gui_wrapper_path(bin_agy_gui, is_windows=False))

            wsl_sh = root / "win_agy" / "agy"
            wsl_sh.parent.mkdir(parents=True)
            wsl_sh.write_bytes(b"#!/bin/sh\nexec ../Antigravity.exe \"$@\"\n")
            self.assertTrue(catalog._is_gui_wrapper_path(wsl_sh, is_windows=False))
            self.assertTrue(catalog._is_gui_wrapper_path(root / "codex.cmd", is_windows=False))
            self.assertTrue(catalog._is_gui_wrapper_path(root / "codex.exe", is_windows=False))
            self.assertTrue(catalog._is_gui_wrapper_path(Path("/mnt/c/Users/demo/AppData/Roaming/npm/codex"), is_windows=False))
            self.assertTrue(catalog._is_gui_wrapper_path(Path("/mnt/c/Users/demo/AppData/Local/Programs/Antigravity/bin/antigravity"), is_windows=False))

            native_agy = root / ".gemini" / "bin" / "agy"
            native_agy.parent.mkdir(parents=True)
            native_agy.write_bytes(b"\x7fELFnative")
            self.assertFalse(catalog._is_gui_wrapper_path(native_agy, is_windows=False))

            # 2. redact_ccswitch_label 四项确定性补充，且不误伤合法 ASCII 标签
            self.assertEqual(catalog.redact_ccswitch_label("DeepSeek Official"), "DeepSeek Official")
            self.assertEqual(catalog.redact_ccswitch_label("Primary Router"), "Primary Router")
            self.assertEqual(catalog.redact_ccswitch_label("OpenAI · Alice Marie Smith"), "OpenAI · <REDACTED>")
            self.assertEqual(catalog.redact_ccswitch_label("Codex · Alice Smith (Plus)", "codex-acct-1"), "Codex · <REDACTED>")
            self.assertEqual(catalog.redact_ccswitch_label(r"C:\Users" + r"\Alice Smith\cfg"), r"<USER_HOME>\cfg")
            self.assertEqual(catalog.redact_ccswitch_label("/mnt/c/" + "Users/Alice Smith/cfg"), "<USER_HOME>/cfg")
            self.assertEqual(
                catalog.redact_ccswitch_label(r"\\wsl.localhost\Ubuntu-24.04\home" + r"\alice\cc-switch.db"),
                r"<USER_HOME>\cc-switch.db",
            )
            self.assertEqual(catalog.redact_ccswitch_label("//wsl$/Ubuntu/home" + "/alice/cfg"), "<USER_HOME>/cfg")
            for tok in (
                "AKIAIOSFODNN7EXAMPLE",
                "glpat-fake1234567890123456",
                "hf_fake12345678901234567890",
                "xoxb-123456789012-abcdef",
                "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJ0ZXN0In0.fakesig123456",
            ):
                self.assertEqual(catalog.redact_ccswitch_label(tok), "<REDACTED_KEY>", tok)

            # 3. agy off -> none 在 resolve_model_and_effort 前置校验前归一化
            with mock.patch.object(
                catalog,
                "_load_models_for_client",
                return_value=([{"slug": "gemini-4-neon", "display": "gemini-4-neon", "source": "local_catalog", "efforts": ["none", "low", "high"], "active": True}], ""),
            ):
                m_slug, m_eff, _m_src = catalog.resolve_model_and_effort("agy", "gemini-4-neon", "off")
                self.assertEqual((m_slug, m_eff), ("gemini-4-neon", "none"))
                m_pass, e_pass, s_pass = catalog.resolve_model_and_effort("agy", "custom-agy-model", "off")
                self.assertEqual((m_pass, e_pass, s_pass), ("custom-agy-model", "none", "explicit_passthrough"))

            # 4. select_card 中文深层路径仍严格保证 stdout < 200 UTF-8 字节，POSIX 默认目录按 UID 隔离且 0o700
            fake_fleet = {
                "timestamp": "2026-12-19T12:00:00+00:00",
                "python": "3.14.11",
                "clients": {
                    c: {
                        "installed": True,
                        "cli_path": f"/usr/bin/{c}",
                        "cli_version": "1.0.0",
                        "auth_ready": True,
                        "auth_hint": "CC Switch: SECRET_SHOULD_NOT_LEAK",
                        "models": [],
                    }
                    for c in catalog.CLIENTS
                },
            }
            cjk_dir = root / "中文超长选型卡输出目录测试路径"
            with mock.patch.object(catalog, "discover_fleet", return_value=fake_fleet):
                c_path, c_uri, c_line = select_card.generate_selection_card(out_dir=cjk_dir)
                self.assertTrue(c_path.is_file())
                self.assertLess(len(c_line.encode("utf-8")), 200)
                self.assertNotIn("SECRET_SHOULD_NOT_LEAK", c_path.read_text(encoding="utf-8"))
                if len(c_uri.encode("utf-8")) <= 198:
                    self.assertTrue(c_line.startswith("file:///"))

                if os.name == "posix" and hasattr(os, "getuid"):
                    fake_tmp = root / "posix_tmp"
                    fake_tmp.mkdir()
                    with mock.patch.object(select_card.tempfile, "gettempdir", return_value=str(fake_tmp)):
                        d_path, _d_uri, d_line = select_card.generate_selection_card()
                    self.assertEqual(d_path.parent.name, f"cae-peer-cards-{os.getuid()}")
                    self.assertEqual(d_path.parent.stat().st_mode & 0o777, 0o700)
                    self.assertLess(len(d_line.encode("utf-8")), 200)

            # 5. probe_agy_auth_dual_state_readonly 在指定沙箱 home 时忽略宿主 XDG_CONFIG_HOME
            host_xdg = root / "host_xdg"
            host_byok = host_xdg / "antigravity" / "byok-secrets.json"
            host_byok.parent.mkdir(parents=True)
            host_byok.write_text('{"gemini":"secret"}', encoding="utf-8")
            sandbox_home = root / "sandbox_home"
            sandbox_home.mkdir()
            with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(host_xdg)}, clear=False):
                st_iso = catalog.probe_agy_auth_dual_state_readonly(
                    home=sandbox_home,
                    cc_snapshot={"agy_takeover_active": False},
                    check_win_cred=False,
                )
            self.assertFalse(st_iso["api_override_active"])

    def test_p1_p2_process_tree_depth_snapshot_reuse_bounded_buf_and_secret_summary(self) -> None:
        # 1. Fail-closed 嵌套深度解析
        self.assertEqual(peer_agent._parse_peer_depth(None), 0)
        self.assertEqual(peer_agent._parse_peer_depth(""), 0)
        self.assertEqual(peer_agent._parse_peer_depth("0"), 0)
        self.assertEqual(peer_agent._parse_peer_depth("2"), 2)
        self.assertEqual(peer_agent._parse_peer_depth("abc"), 1)
        self.assertEqual(peer_agent._parse_peer_depth("-3"), 1)

        # 2. 有界内存缓冲按字节上限淘汰旧行但保持精确总计数
        buf = peer_agent._BoundedLineBuffer(max_bytes=1024)
        for idx in range(40):
            buf.append(f"line-{idx:02d}-" + ("A" * 60) + "\n")
        self.assertEqual(buf.total_count, 40)
        self.assertLessEqual(buf.total_bytes, 1024)
        self.assertIn("line-39-", buf.lines[-1])

        # 3. Windows taskkill 路径、超时与 CREATE_NO_WINDOW；POSIX 孤立孙进程组 SIGKILL 回收
        if sys.platform == "win32":
            with mock.patch.object(peer_agent.subprocess, "run") as m_run:
                peer_agent.terminate_process_tree(424242)
            self.assertEqual(m_run.call_count, 1)
            argv_called = m_run.call_args.args[0]
            self.assertTrue(argv_called[0].lower().endswith("taskkill.exe"))
            self.assertEqual(m_run.call_args.kwargs.get("timeout"), 5.0)
            self.assertEqual(
                m_run.call_args.kwargs.get("creationflags"),
                getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        else:
            with tempfile.TemporaryDirectory(prefix="test-l2-pgid-") as tmp:
                pid_file = Path(tmp) / "grandchild.pid"
                # 首进程响应 SIGTERM 立即退出，孙进程忽略 SIGTERM 继续驻留；_kill_and_reap 必须仍向 pgid 发送 SIGKILL
                script = (
                    "import os, pathlib, signal, subprocess, sys, time\n"
                    f"pf = pathlib.Path({str(pid_file)!r})\n"
                    "gc = subprocess.Popen([sys.executable, '-B', '-c', "
                    "'import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(30)'])\n"
                    "pf.write_text(str(gc.pid), encoding='utf-8')\n"
                    "signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))\n"
                    "time.sleep(30)\n"
                )
                proc = subprocess.Popen(
                    [sys.executable, "-B", "-c", script],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    text=True,
                    start_new_session=True,
                )
                import time as _t

                deadline = _t.monotonic() + 5.0
                while not pid_file.is_file() and _t.monotonic() < deadline:
                    _t.sleep(0.05)
                self.assertTrue(pid_file.is_file())
                gc_pid = int(pid_file.read_text(encoding="utf-8").strip())
                peer_agent._kill_and_reap(proc)
                # 等待内核完成 SIGKILL 回收（短轮询 2s）
                alive = True
                for _ in range(40):
                    try:
                        os.kill(gc_pid, 0)
                        _t.sleep(0.05)
                    except ProcessLookupError:
                        alive = False
                        break
                self.assertFalse(alive, f"孤立孙进程 {gc_pid} 未被进程组 SIGKILL 回收")

        # 4. run_peer 单次快照复用、异常 DEPTH 拦截及回执 summary 仅脱敏密钥而保留本地路径与中文
        with tempfile.TemporaryDirectory(prefix="test-l2-p2-") as tmp:
            root = Path(tmp).resolve()
            bin_dir = root / "bin"
            work_dir = root / "work"
            bin_dir.mkdir()
            work_dir.mkdir()
            clean_env = {k: v for k, v in os.environ.items() if k not in ("UGUARD_PEER_DEPTH", "CAE_HARNESS_DEPTH")}

            # 非数字 UGUARD_PEER_DEPTH 对真实执行阻断，对 dry-run 不崩溃
            with mock.patch.dict(os.environ, {**clean_env, "UGUARD_PEER_DEPTH": "abc"}, clear=True):
                rc_bad, res_bad = peer_agent.run_peer(target="codex", cwd=work_dir, prompt="检查", binary_override="/bin/codex")
                self.assertEqual(rc_bad, 2)
                self.assertEqual(res_bad["error"], "nested_peer_blocked")
                rc_dry, res_dry = peer_agent.run_peer(target="codex", cwd=work_dir, prompt="", dry_run=True, binary_override="/bin/codex")
                self.assertEqual(rc_dry, 0)
                self.assertTrue(res_dry["dry_run"])

            # 单次快照复用（claude 仅读 1 次 cc-switch.db；agy 仅读 1 次 cc-switch.db 与 1 次双态探测）
            fake_cc = {
                "settings_model": "deepseek-flash[1m]",
                "active_card": "DeepSeek Official",
                "active_model": "deepseek-flash[1m]",
                "effective_model": "deepseek-flash[1m]",
                "proxy_takeover": [],
                "agy_takeover_active": False,
                "claude_settings_tuning": {"base_url": "https://api.deepseek.com/anthropic", "model": "deepseek-flash[1m]"},
                "active_card_tuning": {},
                "cards": [{"name": "DeepSeek Official", "model": "deepseek-flash[1m]", "active": True}],
            }
            fake_agy_auth = {
                "ready": True,
                "hint": "Antigravity 账号 OAuth 登录态",
                "auth_mode": "account_oauth",
                "account_oauth_present": True,
                "api_override_active": False,
                "api_override_sources": [],
            }
            with (
                mock.patch.dict(os.environ, clean_env, clear=True),
                mock.patch.object(catalog, "read_ccswitch_readonly", return_value=fake_cc) as m_cc_cl,
            ):
                rc_cl, _ = peer_agent.run_peer(target="claude", cwd=work_dir, prompt="", dry_run=True, binary_override="/bin/claude")
                self.assertEqual(rc_cl, 0)
                self.assertEqual(m_cc_cl.call_count, 1)

            with (
                mock.patch.dict(os.environ, clean_env, clear=True),
                mock.patch.object(catalog, "read_ccswitch_readonly", return_value=fake_cc) as m_cc_ag,
                mock.patch.object(catalog, "probe_agy_auth_dual_state_readonly", return_value=fake_agy_auth) as m_ag_auth,
            ):
                rc_ag, res_ag = peer_agent.run_peer(
                    target="agy",
                    cwd=work_dir,
                    prompt="",
                    model="custom-agy",
                    effort="off",
                    dry_run=True,
                    binary_override="/bin/agy",
                )
                self.assertEqual(rc_ag, 0)
                self.assertEqual(m_cc_ag.call_count, 1)
                self.assertEqual(m_ag_auth.call_count, 1)
                self.assertEqual(res_ag["effort"], "none")
                self.assertEqual(res_ag["cmd"][res_ag["cmd"].index("--effort") + 1], "none")

            # 回执 summary 仅脱敏密钥（保留中文正文与精确本地路径）
            secret_exe = self._make_mock_cli(
                bin_dir,
                "mock_secret_summary",
                (
                    "import json, sys\n"
                    "sys.stdin.read()\n"
                    "print(json.dumps({'type':'init','model':'gpt-6.3-astra'}), flush=True)\n"
                    "msg = r'审查完成：检查 C:\\Users\\demo\\proj 发现 sk-proj-abc1234567890 与 AKIAIOSFODNN7EXAMPLE'\n"
                    "print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':msg}}, ensure_ascii=False), flush=True)\n"
                ),
            )
            with mock.patch.dict(os.environ, clean_env, clear=True):
                rc_sec, res_sec = peer_agent.run_peer(
                    target="codex",
                    cwd=work_dir,
                    prompt="核对密钥",
                    model="gpt-6.3-astra",
                    binary_override=secret_exe,
                )
            self.assertEqual(rc_sec, 0, res_sec)
            self.assertNotIn("sk-proj-abc1234567890", res_sec["summary"])
            self.assertNotIn("AKIAIOSFODNN7EXAMPLE", res_sec["summary"])
            self.assertIn("<REDACTED_KEY>", res_sec["summary"])
            self.assertIn("审查完成", res_sec["summary"])
            self.assertIn(r"C:\Users\demo\proj", res_sec["summary"])
            self.assertTrue(Path(res_sec["answer_file"]).is_file())
            self.assertTrue(Path(res_sec["stream_log"]).is_file())
            self.assertTrue(Path(res_sec["receipt_file"]).is_file())

            # 5. 渲染后的代理卡片仅包含 4 张原生 readonly-* 角色卡（peer-* 已退役），且 CLI --dry-run 返回 rc=0
            from runtime.l3_meta import render

            spec_path = REPO_ROOT / "template" / "_shared" / "agents_spec.json"
            spec_data = json.loads(spec_path.read_text(encoding="utf-8-sig"))
            peer_spec_count = sum(1 for k in (spec_data.get("agents") or {}) if k.startswith("peer-"))
            self.assertEqual(peer_spec_count, 0)
            host_clients = ("antigravity", "codex", "claude", "opencode")
            seen_readonly_cards = 0
            for host_client in host_clients:
                rendered_cards = render.render_agent_cards(spec_path, host_client)
                for card_name in rendered_cards:
                    self.assertFalse(card_name.startswith("peer-"), f"{host_client}/{card_name}")
                    self.assertTrue(card_name.startswith("readonly-"), f"{host_client}/{card_name}")
                    seen_readonly_cards += 1
            self.assertEqual(seen_readonly_cards, len(host_clients) * 4)

            dry_buf = io.StringIO()
            with (
                mock.patch.dict(os.environ, clean_env, clear=True),
                contextlib.redirect_stdout(dry_buf),
            ):
                rc_cli = peer_agent.main(
                    ["--target", "codex", "--cwd", str(work_dir), "--no-headless", "--no-readonly", "--dry-run"]
                )
            self.assertEqual(rc_cli, 0)
            dry_payload = json.loads(dry_buf.getvalue())
            self.assertTrue(dry_payload["dry_run"])
            self.assertFalse(dry_payload["headless"])
            self.assertFalse(dry_payload["readonly"])
            for legacy_flag in ("--headed", "--writable"):
                with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as cm:
                    peer_agent.main(["--target", "codex", "--cwd", str(work_dir), legacy_flag, "--dry-run"])
                self.assertEqual(cm.exception.code, 2)

            # 6. 深层中文目录（Windows >= 260 字符回执流路径与只读 CC Switch / 选型卡）
            deep_sub = Path(tmp).resolve() / ("深层跨端路径验证_" * 9)
            core.win_fs_path(deep_sub).mkdir(parents=True, exist_ok=True)
            card_p, card_u, card_s = select_card.generate_selection_card(out_dir=core.win_fs_path(deep_sub))
            self.assertTrue(core.win_fs_path(card_p).is_file())
            self.assertTrue(card_u.startswith("file:///"))
            self.assertLessEqual(len(card_s.encode("utf-8")), 200)
            self.assertNotIn("\\\\?\\", card_s)

            # 当 cwd 本身小于 Win32 CreateProcessW MAX_PATH 限制、但回执流路径 >= 260 字符时，run_peer 仍可正常创建流与回执
            med_cwd = Path(tmp).resolve()
            while len(str(med_cwd / ".agents" / "subagent_receipts" / "20261219_185105_codex_81ea3120.stream.jsonl")) < 268:
                next_cand = med_cwd / "跨端回执长路径子层"
                if os.name == "nt" and len(str(next_cand)) >= 242:
                    break
                med_cwd = next_cand
            core.win_fs_path(med_cwd).mkdir(parents=True, exist_ok=True)
            with mock.patch.dict(os.environ, clean_env, clear=True):
                rc_long, res_long = peer_agent.run_peer(
                    target="codex",
                    cwd=med_cwd,
                    prompt="核对长路径回执",
                    model="gpt-6.3-astra",
                    binary_override=secret_exe,
                )
            self.assertEqual(rc_long, 0, res_long)
            self.assertTrue(core.win_fs_path(Path(res_long["stream_log"])).is_file())
            self.assertTrue(core.win_fs_path(Path(res_long["receipt_file"])).is_file())

    def test_opencode_binary_discovery_gui_filter_and_model_variant_validation(self) -> None:
        self.assertEqual(catalog.CLIENTS, ("agy", "codex", "claude", "dsh", "opencode"))
        self.assertEqual(catalog.canonical_target("opencode"), "opencode")
        self.assertEqual(catalog.canonical_target("oc"), "opencode")
        self.assertEqual(catalog.canonical_target("OC"), "opencode")
        self.assertEqual(catalog._extract_version("opencode v2.6.5\n"), "2.6.5")
        self.assertEqual(catalog._extract_version("v0.3.0-rc.3"), "0.3.0-rc.3")
        self.assertEqual(catalog._extract_version("codex-cli 0.178.0"), "0.178.0")

        # 合法 provider/model 与可选 #variant 校验，严格拦截非法变体与元字符
        for ok_m in (
            "openai/gpt-6.3-astra",
            "openai/gpt-6.3-astra#max",
            "google-ai-plan/gemini-4-neon#xhigh",
            "deepseek/deepseek-flash#none",
            "opencode/deepseek-v4.1-flash-free#high",
        ):
            self.assertEqual(catalog.validate_model_name(ok_m), ok_m)
        self.assertEqual(
            catalog.split_model_and_variant("openai/gpt-6.3-astra#xhigh", "opencode"),
            ("openai/gpt-6.3-astra", "xhigh"),
        )
        for bad_m in (
            "--model",
            "-m",
            "#high",
            "openai/gpt-6.3-astra#",
            "openai/gpt-6.3-astra#bogus",
            "openai/gpt-6.3-astra#high#low",
            "openai/gpt-6.3-astra;id",
            "openai/gpt-6.3-astra\n#high",
            "openai/gpt-6.3-astra\x00#high",
        ):
            with self.assertRaises(ValueError, msg=bad_m):
                catalog.validate_model_name(bad_m)

        # GUI 过滤器拦截 opencode-desktop.exe / .cmd / AppImage 与 WSL /mnt/[a-z]/ 路径，放行 opencode-cli.exe / opencode.exe / opencode
        with tempfile.TemporaryDirectory(prefix="test-l2-oc-bin-") as tmp:
            root = Path(tmp).resolve()
            local_app = root / "AppData" / "Local"
            roaming = root / "AppData" / "Roaming"
            desk_dir = local_app / "Programs" / "ai.opencode.desktop"
            desk_dir.mkdir(parents=True, exist_ok=True)
            oc_cli = desk_dir / "opencode-cli.exe"
            oc_gui = desk_dir / "opencode-desktop.exe"
            oc_home = root / ".opencode" / "bin" / "opencode.exe"
            oc_npm = roaming / "npm" / "opencode.cmd"
            oc_scoop = root / "scoop" / "shims" / "opencode.exe"
            for fp in (oc_cli, oc_gui, oc_home, oc_npm, oc_scoop):
                fp.parent.mkdir(parents=True, exist_ok=True)
                fp.write_bytes(b"stub")

            self.assertTrue(catalog._is_gui_wrapper_path(oc_gui, is_windows=True))
            self.assertTrue(catalog._is_gui_wrapper_path(desk_dir / "opencode-desktop.cmd", is_windows=True))
            self.assertFalse(catalog._is_gui_wrapper_path(oc_cli, is_windows=True))
            self.assertFalse(catalog._is_gui_wrapper_path(oc_home, is_windows=True))
            self.assertTrue(catalog._is_gui_wrapper_path(Path("/mnt/c/Users/demo/.opencode/bin/opencode.exe"), is_windows=False))
            self.assertTrue(catalog._is_gui_wrapper_path(root / "opencode-desktop", is_windows=False))
            self.assertTrue(catalog._is_gui_wrapper_path(root / "OpenCode.AppImage", is_windows=False))

            posix_bin = root / ".opencode" / "bin" / "opencode"
            posix_bin.parent.mkdir(parents=True, exist_ok=True)
            posix_bin.write_bytes(b"\x7fELF")
            self.assertFalse(catalog._is_gui_wrapper_path(posix_bin, is_windows=False))

            if os.name == "nt":
                with (
                    mock.patch.dict(os.environ, {"LOCALAPPDATA": str(local_app), "APPDATA": str(roaming)}, clear=False),
                    mock.patch.object(catalog.Path, "home", return_value=root),
                    mock.patch.object(catalog.shutil, "which", return_value=str(oc_gui)),
                ):
                    cands = catalog._candidate_binaries("opencode")
                self.assertEqual(cands[0], str(oc_cli))
                self.assertIn(str(oc_home), cands)
                self.assertIn(str(oc_npm), cands)
                self.assertIn(str(oc_scoop), cands)
                self.assertNotIn(str(oc_gui), cands)
            else:
                bun_bin = root / ".bun" / "bin" / "opencode"
                bun_bin.parent.mkdir(parents=True, exist_ok=True)
                bun_bin.write_bytes(b"\x7fELF")
                with (
                    mock.patch.object(catalog.Path, "home", return_value=root),
                    mock.patch.object(catalog.shutil, "which", return_value="/mnt/c/Users/demo/opencode.exe"),
                ):
                    cands = catalog._candidate_binaries("opencode")
                self.assertEqual(cands[0], str(posix_bin))
                self.assertIn(str(bun_bin), cands)
                self.assertFalse(any(c.startswith("/mnt/") for c in cands))

    def test_opencode_readonly_credentials_provider_models_and_strict_efforts(self) -> None:
        profile_path = REPO_ROOT / "template" / "skills" / "cae-interop" / "fleet_profile.json"
        profile = json.loads(profile_path.read_text(encoding="utf-8-sig"))
        with tempfile.TemporaryDirectory(prefix="test-l2-oc-auth-") as tmp:
            root = Path(tmp).resolve()
            data_dir = root / "oc_data"
            cfg_dir = root / "oc_cfg"
            data_dir.mkdir()
            cfg_dir.mkdir()

            db_path = data_dir / "opencode.db"
            fake_secret = "sk-proj-" + ("S" * 24)
            fake_oauth = "ya29." + ("T" * 24)
            conn = sqlite3.connect(db_path)
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute(
                "CREATE TABLE credential (id TEXT PRIMARY KEY, integration_id TEXT, label TEXT, value TEXT, active INTEGER)"
            )
            conn.execute(
                "INSERT INTO credential VALUES (?, ?, ?, ?, ?)",
                ("c1", "openai", "Personal · alice@example.com", json.dumps({"type": "key", "key": fake_secret}), 1),
            )
            conn.execute(
                "INSERT INTO credential VALUES (?, ?, ?, ?, ?)",
                ("c2", "google-ai-plan", "Ultra · bob@example.com", json.dumps({"type": "oauth", "access": fake_oauth}), 1),
            )
            conn.execute(
                "INSERT INTO credential VALUES (?, ?, ?, ?, ?)",
                ("c3", "anthropic", "Disabled · carol@example.com", json.dumps({"type": "oauth", "access": fake_oauth}), 0),
            )
            conn.commit()
            conn.close()

            (cfg_dir / "opencode.json").write_text(
                json.dumps({
                    "providers": {
                        "deepseek": {
                            "baseURL": "https://user:pw@api.deepseek.com/v1?key=secret",
                            "env": ["DEEPSEEK_API_KEY"],
                            "models": {
                                "deepseek-flash": {"limit": {"context": 1048576, "output": 393216}},
                            },
                        }
                    }
                }),
                encoding="utf-8",
            )

            clean_env = {
                k: v for k, v in os.environ.items()
                if k not in (
                    "OPENAI_API_KEY",
                    "DEEPSEEK_API_KEY",
                    "GEMINI_API_KEY",
                    "GOOGLE_GENERATIVE_AI_API_KEY",
                    "OPENCODE_API_KEY",
                    "OPENCODE_DISABLE_FREE_MODELS",
                    "OPENCODE_DATA_DIR",
                    "OPENCODE_CONFIG_DIR",
                )
            }
            clean_env["OPENCODE_DATA_DIR"] = str(data_dir)
            clean_env["OPENCODE_CONFIG_DIR"] = str(cfg_dir)

            mtime_before = db_path.stat().st_mtime_ns
            with mock.patch.dict(os.environ, clean_env, clear=True):
                auth = catalog.probe_opencode_auth_readonly()
                models, _ = catalog._load_models_for_client("opencode", profile, opencode_auth=auth)
            self.assertEqual(db_path.stat().st_mtime_ns, mtime_before)
            self.assertTrue(auth["ready"])
            self.assertTrue(auth["db_present"])
            self.assertEqual(auth["ready_providers"], ["google-ai-plan", "openai", "opencode"])
            self.assertEqual(auth["db_credentials"]["openai"]["types"], ["key"])
            self.assertEqual(auth["db_credentials"]["google-ai-plan"]["types"], ["oauth"])
            self.assertEqual(auth["db_credentials"]["anthropic"]["active_count"], 0)
            # 绝不泄露密钥、令牌、邮箱或账号标签原文
            dumped = json.dumps(auth, ensure_ascii=False)
            for forbidden in (fake_secret, fake_oauth, "alice@example.com", "bob@example.com", "carol@example.com", "Personal", "pw"):
                self.assertNotIn(forbidden, dumped)

            by_slug = {m["slug"]: m for m in models}
            self.assertIn("openai/gpt-6.3-astra", by_slug)
            self.assertIn("openai/gpt-6.1-sol", by_slug)
            self.assertIn("persistent", by_slug["openai/gpt-6.3-astra"]["efforts"])
            self.assertIn("google-ai-plan/gemini-4-neon", by_slug)
            self.assertEqual(by_slug["google-ai-plan/gemini-4-carbon"]["efforts"], ["low", "medium", "high"])
            self.assertIn("opencode/deepseek-v4.1-flash-free", by_slug)
            # DEEPSEEK_API_KEY 未设置时不得导出 deepseek 模型
            self.assertNotIn("deepseek/deepseek-flash", by_slug)

            # 注入 DEEPSEEK_API_KEY 并禁用免费模型：deepseek 就绪、opencode free 退出
            with mock.patch.dict(
                os.environ,
                {**clean_env, "DEEPSEEK_API_KEY": "sk-test-ds", "OPENCODE_DISABLE_FREE_MODELS": "1"},
                clear=True,
            ):
                auth_ds = catalog.probe_opencode_auth_readonly()
                models_ds, _ = catalog._load_models_for_client("opencode", profile, opencode_auth=auth_ds)
                slugs_ds = {m["slug"]: m for m in models_ds}
                self.assertIn("deepseek/deepseek-flash", slugs_ds)
                self.assertIn("deepseek/deepseek-v4-pro", slugs_ds)
                self.assertEqual(slugs_ds["deepseek/deepseek-flash"]["efforts"], ["none", "low", "high", "max"])
                self.assertNotIn("opencode/deepseek-v4.1-flash-free", slugs_ds)

            # 无 DB、无环境变量且禁用免费模型 -> auth_ready=False、models=[]；仅 GEMINI_API_KEY -> 导出 Google 模型
            empty_data = root / "empty_data"
            empty_cfg = root / "empty_cfg"
            empty_data.mkdir()
            empty_cfg.mkdir()
            empty_env = {**clean_env, "OPENCODE_DATA_DIR": str(empty_data), "OPENCODE_CONFIG_DIR": str(empty_cfg)}
            with mock.patch.dict(os.environ, {**empty_env, "OPENCODE_DISABLE_FREE_MODELS": "1"}, clear=True):
                auth_none = catalog.probe_opencode_auth_readonly()
                self.assertFalse(auth_none["ready"])
                self.assertEqual(auth_none["ready_providers"], [])
                m_none, _ = catalog._load_models_for_client("opencode", profile, opencode_auth=auth_none)
                self.assertEqual(m_none, [])
            with mock.patch.dict(
                os.environ,
                {**empty_env, "GEMINI_API_KEY": "test-gem-key", "OPENCODE_DISABLE_FREE_MODELS": "1"},
                clear=True,
            ):
                auth_gem = catalog.probe_opencode_auth_readonly()
                self.assertTrue(auth_gem["ready"])
                self.assertTrue(catalog.is_opencode_provider_ready("google-ai-plan", auth_gem))
                m_gem, _ = catalog._load_models_for_client("opencode", profile, opencode_auth=auth_gem)
                gem_slugs = {m["slug"] for m in m_gem}
                self.assertTrue(
                    {"google-ai-plan/gemini-4-neon", "google-ai-plan/gemini-4-carbon", "google-ai-plan/gemini-4-hydrogen"} <= gem_slugs
                )

            # 别名映射、默认最高稳定挡位、内联 #variant 与 R3.1.1 严禁静默降级
            with mock.patch.dict(os.environ, clean_env, clear=True):
                self.assertEqual(
                    catalog.resolve_model_and_effort("opencode", "astra", "", profile_path=profile_path)[:2],
                    ("openai/gpt-6.3-astra", "max"),
                )
                self.assertEqual(
                    catalog.resolve_model_and_effort("opencode", "neon", "", profile_path=profile_path)[:2],
                    ("google-ai-plan/gemini-4-neon", "xhigh"),
                )
                self.assertEqual(
                    catalog.resolve_model_and_effort("opencode", "carbon", "", profile_path=profile_path)[:2],
                    ("google-ai-plan/gemini-4-carbon", "high"),
                )
                self.assertEqual(
                    catalog.resolve_model_and_effort("opencode", "deepseek-free", "", profile_path=profile_path)[:2],
                    ("opencode/deepseek-v4.1-flash-free", "max"),
                )
                self.assertEqual(
                    catalog.resolve_model_and_effort("opencode", "astra#persistent", "", profile_path=profile_path)[:2],
                    ("openai/gpt-6.3-astra", "persistent"),
                )
                # 不支持的显式挡位必须直接报错拒绝
                for q_bad, eff_bad in (
                    ("carbon", "xhigh"),
                    ("carbon", "max"),
                    ("google-ai-plan/gemini-4-neon#max", ""),
                    ("deepseek-free", "persistent"),
                    ("astra#low", "high"),
                ):
                    with self.assertRaises(ValueError, msg=(q_bad, eff_bad)):
                        catalog.resolve_model_and_effort("opencode", q_bad, eff_bad, profile_path=profile_path)

    def test_opencode_four_presets_bare_metal_overlay_and_missing_credential(self) -> None:
        # 1. 四种预设精确命令构造
        c_review = peer_agent.build_command(
            "opencode",
            model="openai/gpt-6.3-astra",
            effort="max",
            headed=False,
            readonly=True,
            skills=True,
            binary="/bin/opencode",
        )
        self.assertEqual(
            c_review,
            [
                "/bin/opencode",
                "run",
                "--standalone",
                "--format",
                "json",
                "--archived",
                "--agent",
                "readonly-auditor",
                "--model",
                "openai/gpt-6.3-astra#max",
            ],
        )

        c_clean = peer_agent.build_command(
            "oc",
            model="google-ai-plan/gemini-4-carbon",
            effort="high",
            headed=False,
            readonly=True,
            skills=False,
            binary="/bin/opencode",
        )
        self.assertEqual(
            c_clean,
            [
                "/bin/opencode",
                "run",
                "--standalone",
                "--format",
                "json",
                "--archived",
                "--agent",
                "readonly-clean",
                "--model",
                "google-ai-plan/gemini-4-carbon#high",
            ],
        )

        c_work = peer_agent.build_command(
            "opencode",
            model="openai/gpt-6.3-astra",
            effort="xhigh",
            headed=False,
            readonly=False,
            skills=True,
            binary="/bin/opencode",
        )
        self.assertEqual(
            c_work,
            [
                "/bin/opencode",
                "run",
                "--standalone",
                "--format",
                "json",
                "--archived",
                "--agent",
                "build",
                "--auto",
                "--model",
                "openai/gpt-6.3-astra#xhigh",
            ],
        )

        c_inter = peer_agent.build_command(
            "opencode",
            "核查边界条件",
            model="openai/gpt-6.3-astra",
            effort="max",
            headed=True,
            binary="/bin/opencode",
        )
        self.assertEqual(c_inter, ["/bin/opencode", "--prompt", "核查边界条件"])
        self.assertNotIn("--model", c_inter)
        c_inter_dash = peer_agent.build_command(
            "opencode",
            "-leading-dash",
            model="openai/gpt-6.3-astra",
            effort="max",
            headed=True,
            binary="/bin/opencode",
        )
        self.assertEqual(c_inter_dash, ["/bin/opencode", "--prompt=-leading-dash"])

        # 2. 裸机（未部署受管代理卡片）自动注入 V2 Permission.Ruleset 列表 overlay；交互模式经 OPENCODE_CONFIG_CONTENT 传递模型
        with tempfile.TemporaryDirectory(prefix="test-l2-oc-bare-") as tmp:
            root = Path(tmp).resolve()
            bare_cfg = root / "bare_cfg"
            bare_data = root / "bare_data"
            work_dir = root / "work"
            for d in (bare_cfg, bare_data, work_dir):
                d.mkdir()

            base_env = {
                k: v for k, v in os.environ.items()
                if k not in (
                    "UGUARD_PEER_DEPTH",
                    "CAE_HARNESS_DEPTH",
                    "OPENAI_API_KEY",
                    "DEEPSEEK_API_KEY",
                    "GEMINI_API_KEY",
                    "GOOGLE_GENERATIVE_AI_API_KEY",
                    "OPENCODE_API_KEY",
                    "OPENCODE_DISABLE_FREE_MODELS",
                    "OPENCODE_CONFIG_DIR",
                    "OPENCODE_DATA_DIR",
                    "OPENCODE_CONFIG_CONTENT",
                )
            }
            base_env["OPENCODE_CONFIG_DIR"] = str(bare_cfg)
            base_env["OPENCODE_DATA_DIR"] = str(bare_data)

            with mock.patch.dict(os.environ, base_env, clear=True):
                env_inter, ov_inter = peer_agent._build_opencode_env_overlay(
                    headless=False,
                    readonly=False,
                    skills=True,
                    model_selector="openai/gpt-6.3-astra#max",
                    base_env={"OPENCODE_CONFIG_CONTENT": '{"share":"disabled"}'},
                )
                self.assertEqual(ov_inter, {"model": "openai/gpt-6.3-astra#max"})
                self.assertEqual(
                    json.loads(env_inter["OPENCODE_CONFIG_CONTENT"]),
                    {"share": "disabled", "model": "openai/gpt-6.3-astra#max"},
                )

                env_rev, ov_rev = peer_agent._build_opencode_env_overlay(headless=True, readonly=True, skills=True)
                self.assertIn("OPENCODE_CONFIG_CONTENT", env_rev)
                self.assertIsNotNone(ov_rev)
                rev_perms = ov_rev["agents"]["readonly-auditor"]["permissions"]
                self.assertIsInstance(rev_perms, list)
                self.assertIn({"action": "edit", "resource": "*", "effect": "deny"}, rev_perms)
                self.assertIn({"action": "subagent", "resource": "*", "effect": "deny"}, rev_perms)
                self.assertIn({"action": "shell", "resource": "*", "effect": "deny"}, rev_perms)
                self.assertIn({"action": "skill", "resource": "*", "effect": "allow"}, rev_perms)
                self.assertIn({"action": "read", "resource": "*", "effect": "allow"}, rev_perms)

                env_clean, ov_clean = peer_agent._build_opencode_env_overlay(headless=True, readonly=True, skills=False)
                self.assertEqual(env_clean.get("OPENCODE_DISABLE_PROJECT_CONFIG"), "1")
                self.assertEqual(env_clean.get("OPENCODE_DISABLE_CLAUDE_CODE"), "1")
                self.assertIn("OPENCODE_CONFIG_CONTENT", env_clean)
                clean_perms = ov_clean["agents"]["readonly-clean"]["permissions"]
                self.assertIn({"action": "skill", "resource": "*", "effect": "deny"}, clean_perms)
                self.assertIn({"action": "edit", "resource": "*", "effect": "deny"}, clean_perms)
                self.assertIn({"action": "subagent", "resource": "*", "effect": "deny"}, clean_perms)
                self.assertIn({"action": "shell", "resource": "*", "effect": "deny"}, clean_perms)

                # 对应供应商凭据未就绪时（即使内置 free 可用），点名 openai/* 必须直接以 missing_credential 退出码 2 拒绝
                rc_miss, res_miss = peer_agent.run_peer(
                    target="opencode",
                    cwd=work_dir,
                    prompt="只读核查",
                    preset="clean",
                    model="openai/gpt-6.3-astra",
                    binary_override="/bin/opencode",
                )
                self.assertEqual(rc_miss, 2)
                self.assertEqual(res_miss["error"], "missing_credential")
                self.assertEqual(res_miss["provider"], "openai")

                # 前台交互模式在就绪凭据下启动：argv 不带顶层 --model，而是通过 OPENCODE_CONFIG_CONTENT 传递模型与挡位
                with (
                    mock.patch.dict(os.environ, {**base_env, "OPENAI_API_KEY": "sk-test-openai-inter"}, clear=True),
                    mock.patch.object(peer_agent.subprocess, "Popen") as m_popen,
                ):
                    rc_idry, res_idry = peer_agent.run_peer(
                        target="opencode",
                        cwd=work_dir,
                        prompt="交互审查",
                        preset="interactive",
                        model="astra",
                        dry_run=True,
                        binary_override="/bin/opencode",
                    )
                    self.assertEqual(rc_idry, 0)
                    self.assertEqual(res_idry["cmd"], ["/bin/opencode", "--prompt", "交互审查"])
                    self.assertEqual(res_idry["opencode_config_overlay"], {"model": "openai/gpt-6.3-astra#max"})
                    self.assertIn("OPENCODE_CONFIG_CONTENT", res_idry["opencode_env_overlay_keys"])

                    rc_i, res_i = peer_agent.run_peer(
                        target="opencode",
                        cwd=work_dir,
                        prompt="交互审查",
                        preset="interactive",
                        model="astra",
                        binary_override="/bin/opencode",
                    )
                    self.assertEqual(rc_i, 0)
                    self.assertTrue(res_i["launched_interactive"])
                    self.assertEqual(res_i["cmd"], ["/bin/opencode", "--prompt", "交互审查"])
                    self.assertEqual(m_popen.call_count, 1)
                    popen_env = m_popen.call_args.kwargs["env"]
                    self.assertEqual(json.loads(popen_env["OPENCODE_CONFIG_CONTENT"]), {"model": "openai/gpt-6.3-astra#max"})

                # 部署了 readonly-auditor.md 后不再重复注入 OPENCODE_CONFIG_CONTENT
                (bare_cfg / "agents").mkdir()
                (bare_cfg / "agents" / "readonly-auditor.md").write_text("---\nmode: all\n---\n", encoding="utf-8")
                env_dep, ov_dep = peer_agent._build_opencode_env_overlay(headless=True, readonly=True, skills=True)
                self.assertNotIn("OPENCODE_CONFIG_CONTENT", env_dep)
                self.assertIsNone(ov_dep)

    def test_opencode_stream_parsing_and_session_cleanup_lifecycle(self) -> None:
        # 1. OpenCode JSON 流解析：同 messageID 增量拼接、忽略 reasoning 与 tool_use 内部错误、取末步正文
        sid = "ses_019a2b3c4d5e6f7a8b9c"
        lines = [
            json.dumps({"type": "step_start", "sessionID": sid, "part": {"type": "step-start", "messageID": "m1"}}),
            json.dumps({"type": "reasoning", "sessionID": sid, "part": {"type": "reasoning", "messageID": "m1", "text": "内部思考"}}),
            json.dumps({"type": "text", "sessionID": sid, "part": {"type": "text", "messageID": "m1", "text": "正在读取文件..."}}),
            json.dumps({
                "type": "tool_use",
                "sessionID": sid,
                "part": {"type": "tool", "messageID": "m1", "tool": "read", "state": {"status": "error", "error": "missing_credential in sample text"}},
            }),
            json.dumps({"type": "step_finish", "sessionID": sid, "part": {"type": "step-finish", "messageID": "m1", "reason": "tool-calls"}}),
            json.dumps({"type": "step_start", "sessionID": sid, "part": {"type": "step-start", "messageID": "m2"}}),
            json.dumps({"type": "text", "sessionID": sid, "part": {"type": "text", "messageID": "m2", "text": "最终结论："}}),
            json.dumps({"type": "text", "sessionID": sid, "part": {"type": "text", "messageID": "m2", "text": "边界条件一致。"}}),
            json.dumps({"type": "step_finish", "sessionID": sid, "part": {"type": "step-finish", "messageID": "m2", "reason": "stop"}}),
        ]
        for ln in lines:
            self.assertEqual(peer_agent._detect_stop_error(ln), "")
        self.assertEqual(peer_agent._extract_opencode_session_id(lines[0]), sid)
        parsed = peer_agent._extract_stream_info("opencode", lines)
        self.assertEqual(parsed["error_code"], "")
        self.assertEqual(parsed["final_text"], "最终结论：边界条件一致。")

        # 错误事件与中止 step_finish 均按失败处理
        err_line = json.dumps({"type": "error", "sessionID": sid, "error": {"type": "rate_limit", "message": "quota_exhausted"}})
        self.assertEqual(peer_agent._detect_stop_error(err_line), "quota_exhausted")
        self.assertEqual(peer_agent._extract_stream_info("opencode", [err_line])["error_code"], "quota_exhausted")
        abort_lines = [
            json.dumps({"type": "text", "sessionID": sid, "part": {"type": "text", "messageID": "m1", "text": "残缺"}}),
            json.dumps({"type": "step_finish", "sessionID": sid, "part": {"type": "step-finish", "messageID": "m1", "reason": "aborted"}}),
        ]
        self.assertEqual(peer_agent._extract_stream_info("opencode", abort_lines)["error_code"], "peer_error")

        # 2. 端到端 run_peer 生命周期：净室 env + 裸机 V2 overlay + 正常与超时均执行 --standalone session delete + 回执记录 cleanup_status
        with tempfile.TemporaryDirectory(prefix="test-l2-oc-life-") as tmp:
            root = Path(tmp).resolve()
            bin_dir = root / "bin"
            work_dir = root / "work"
            cfg_dir = root / "oc_cfg"
            data_dir = root / "oc_data"
            for d in (bin_dir, work_dir, cfg_dir, data_dir):
                d.mkdir()
            cleaned_log = root / "oc_cleaned.txt"
            captured_env_file = root / "oc_env.json"
            sid_ok = "ses_ok_0001"
            sid_to = "ses_to_0002"
            sid_fail = "ses_fail_0003"

            mock_oc = self._make_mock_cli(
                bin_dir,
                "mock_opencode",
                (
                    "import json, os, pathlib, sys, time\n"
                    f"clog = pathlib.Path({str(cleaned_log)!r})\n"
                    f"efile = pathlib.Path({str(captured_env_file)!r})\n"
                    "args = sys.argv[1:]\n"
                    "if len(args) >= 4 and args[0] == '--standalone' and args[1] == 'session' and args[2] == 'delete':\n"
                    "    sid = args[3]\n"
                    "    with clog.open('a', encoding='utf-8') as fp:\n"
                    "        fp.write(sid + '\\n')\n"
                    f"    sys.exit(1 if sid == {sid_fail!r} else 0)\n"
                    "assert args[:5] == ['run', '--standalone', '--format', 'json', '--archived'], args\n"
                    "prompt = sys.stdin.read().strip()\n"
                    "efile.write_text(json.dumps({\n"
                    "    'disable_proj': os.environ.get('OPENCODE_DISABLE_PROJECT_CONFIG'),\n"
                    "    'disable_cc': os.environ.get('OPENCODE_DISABLE_CLAUDE_CODE'),\n"
                    "    'overlay': json.loads(os.environ.get('OPENCODE_CONFIG_CONTENT') or '{}'),\n"
                    "    'args': args,\n"
                    "}, ensure_ascii=False), encoding='utf-8')\n"
                    f"sid = {sid_to!r} if 'SLEEP' in prompt else ({sid_fail!r} if 'CLEANFAIL' in prompt else {sid_ok!r})\n"
                    "print(json.dumps({'type':'step_start','sessionID':sid,'part':{'type':'step-start','messageID':'m1'}}), flush=True)\n"
                    "if 'SLEEP' in prompt:\n"
                    "    time.sleep(15)\n"
                    "print(json.dumps({'type':'text','sessionID':sid,'part':{'type':'text','messageID':'m1','text':'OC_PART_1 '}}), flush=True)\n"
                    "print(json.dumps({'type':'text','sessionID':sid,'part':{'type':'text','messageID':'m1','text':'OC_PART_2'}}), flush=True)\n"
                    "print(json.dumps({'type':'step_finish','sessionID':sid,'part':{'type':'step-finish','messageID':'m1','reason':'stop'}}), flush=True)\n"
                ),
            )
            run_env = {
                k: v for k, v in os.environ.items()
                if k not in ("UGUARD_PEER_DEPTH", "CAE_HARNESS_DEPTH", "OPENCODE_DISABLE_FREE_MODELS", "OPENCODE_CONFIG_CONTENT")
            }
            run_env["OPENCODE_CONFIG_DIR"] = str(cfg_dir)
            run_env["OPENCODE_DATA_DIR"] = str(data_dir)
            run_env["OPENAI_API_KEY"] = "sk-test-openai-key"

            with mock.patch.dict(os.environ, run_env, clear=True):
                rc_ok, res_ok = peer_agent.run_peer(
                    target="opencode",
                    cwd=work_dir,
                    prompt="净室审查",
                    preset="clean",
                    model="astra",
                    binary_override=mock_oc,
                )
                self.assertEqual(rc_ok, 0, res_ok)
                self.assertEqual(res_ok["final_text"], "OC_PART_1 OC_PART_2")
                self.assertEqual(res_ok["cleanup_status"], "removed")
                self.assertEqual(res_ok["actual_model"], "openai/gpt-6.3-astra")
                self.assertEqual(res_ok["effort"], "max")
                cap = json.loads(captured_env_file.read_text(encoding="utf-8"))
                self.assertEqual(cap["disable_proj"], "1")
                self.assertEqual(cap["disable_cc"], "1")
                self.assertIn("readonly-clean", cap["overlay"].get("agents", {}))

                rc_to, res_to = peer_agent.run_peer(
                    target="opencode",
                    cwd=work_dir,
                    prompt="SLEEP 超时测试",
                    preset="clean",
                    model="astra",
                    timeout=0.8,
                    binary_override=mock_oc,
                )
                self.assertEqual(rc_to, 124, res_to)
                self.assertEqual(res_to["cleanup_status"], "removed")

                rc_cf, res_cf = peer_agent.run_peer(
                    target="opencode",
                    cwd=work_dir,
                    prompt="CLEANFAIL 清理失败测试",
                    preset="clean",
                    model="astra",
                    binary_override=mock_oc,
                )
                self.assertNotEqual(rc_cf, 0)
                self.assertEqual(res_cf["cleanup_status"], "failed")
                self.assertEqual(res_cf["error_code"], "cleanup_incomplete")

            self.assertEqual(cleaned_log.read_text(encoding="utf-8").splitlines(), [sid_ok, sid_to, sid_fail])

    def test_five_client_selection_card_and_fleet_profile_v65(self) -> None:
        # 1. 五端选型卡支持 OpenCode 多供应商分组点选且 stdout 严格 < 200 字节
        with tempfile.TemporaryDirectory(prefix="test-l2-5card-") as tmp:
            out_dir = Path(tmp) / "cards"
            fake_fleet = {
                "timestamp": "2026-12-20T00:00:00+00:00",
                "python": "3.14.11",
                "clients": {
                    "agy": {"installed": True, "cli_path": "/bin/agy", "cli_version": "1.5.32", "auth_ready": True, "auth_hint": "ok", "models": [{"slug": "gemini-4-neon", "display": "Neon", "source": "profile", "efforts": ["high", "xhigh"], "active": True}]},
                    "codex": {"installed": True, "cli_path": "/bin/codex", "cli_version": "0.178.0", "auth_ready": True, "auth_hint": "ok", "models": [{"slug": "gpt-6.3-astra", "display": "Astra", "source": "profile", "efforts": ["high", "max"], "active": True}]},
                    "claude": {"installed": True, "cli_path": "/bin/claude", "cli_version": "2.1.352", "auth_ready": True, "auth_hint": "ok", "models": [{"slug": "deepseek-flash[1m]", "display": "DS", "source": "profile", "efforts": ["high", "max"], "active": True}]},
                    "dsh": {"installed": True, "cli_path": "/bin/dsh", "cli_version": "0.3.0-rc.3", "auth_ready": True, "auth_hint": "ok", "models": [{"slug": "deepseek-flash", "display": "DS", "source": "profile", "efforts": ["high", "max"], "active": True}]},
                    "opencode": {
                        "installed": True,
                        "cli_path": "/bin/opencode",
                        "cli_version": "2.6.5",
                        "auth_ready": True,
                        "auth_hint": "就绪供应商: google-ai-plan, openai, opencode(free)",
                        "models": [
                            {"slug": "openai/gpt-6.3-astra", "display": "Astra", "source": "profile", "efforts": ["low", "medium", "high", "xhigh", "max", "persistent"], "active": True},
                            {"slug": "google-ai-plan/gemini-4-neon", "display": "Neon", "source": "profile", "efforts": ["low", "medium", "high", "xhigh"], "active": False},
                            {"slug": "opencode/deepseek-v4.1-flash-free", "display": "Free", "source": "profile", "efforts": ["low", "high", "max"], "active": False},
                        ],
                    },
                },
            }
            with mock.patch.object(catalog, "discover_fleet", return_value=fake_fleet):
                card_path, uri, short_line = select_card.generate_selection_card(out_dir=out_dir)
            self.assertTrue(card_path.is_file())
            self.assertTrue(uri.startswith("file:///"))
            self.assertLess(len(short_line.encode("utf-8")), 200)
            html_body = card_path.read_text(encoding="utf-8")
            self.assertIn("五端实时跨端选型卡", html_body)
            self.assertIn('data-client="opencode"', html_body)
            self.assertIn('<optgroup label="openai">', html_body)
            self.assertIn('<optgroup label="google-ai-plan">', html_body)
            self.assertIn('value="openai/gpt-6.3-astra"', html_body)

        # 2. fleet_profile.json 五端基线、teamwork 停用与 cc_switch 4.0.59 同步核对
        profile = json.loads(catalog.default_profile_path().read_text(encoding="utf-8-sig"))
        self.assertEqual(
            profile["symmetric_master_clients"],
            ["antigravity", "codex", "claude", "dsh", "opencode"],
        )
        agy_prof = profile["native_agent_profiles"]["antigravity"]
        self.assertNotIn("teamwork", agy_prof["native_modes"])
        for token in ("teamwork", "swarm", "run_workflow", "boost", "btw"):
            self.assertIn(token, agy_prof["notes"])
        agy_base = profile["client_capability_baselines"]["clients"]["antigravity"]
        self.assertNotIn("/teamwork", agy_base["documented_commands"]["cli"])
        self.assertIn("teamwork", agy_base["deferred_or_excluded_capabilities"])

        oc_prof = profile["native_agent_profiles"]["opencode"]
        self.assertEqual(oc_prof["main_model"], "openai/gpt-6.3-astra")
        self.assertEqual(oc_prof["context_window"], 1050000)
        oc_base = profile["client_capability_baselines"]["clients"]["opencode"]
        self.assertEqual(oc_base["tested_cli_version"], "2.6.7")
        self.assertEqual(profile["capability_ledger"]["auxiliary_releases"]["cc_switch"]["version"], "4.0.59")
        self.assertEqual(profile["capability_ledger"]["auxiliary_releases"]["cc_switch"]["tested_version"], "4.0.59")

    def test_a05_a06_a07_a08_a09_a10_opencode_effort_overlay_drain_oversize_and_card_guards(self) -> None:
        import queue as _queue
        import time

        profile_path = catalog.default_profile_path()
        with tempfile.TemporaryDirectory(prefix="test-l2-a05-a10-") as tmp:
            root = Path(tmp).resolve()
            cfg_dir = root / "oc_cfg"
            data_dir = root / "oc_data"
            bin_dir = root / "bin"
            work_dir = root / "work"
            for d in (cfg_dir, data_dir, bin_dir, work_dir):
                d.mkdir()

            # A07: opencode.json 中 model 内联挡位作为 configured_effort 优先于 AUTO_EFFORTS，非法挡位回退 AUTO_EFFORTS
            base_env = {
                k: v for k, v in os.environ.items()
                if k not in ("OPENAI_API_KEY", "DEEPSEEK_API_KEY", "OPENCODE_CONFIG_CONTENT", "UGUARD_PEER_DEPTH", "CAE_HARNESS_DEPTH")
            }
            base_env.update({
                "OPENCODE_CONFIG_DIR": str(cfg_dir),
                "OPENCODE_DATA_DIR": str(data_dir),
                "OPENAI_API_KEY": "sk-test-a07-key",
            })
            (cfg_dir / "opencode.json").write_text(
                json.dumps({"model": "openai/gpt-6.3-astra#high"}),
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, base_env, clear=True):
                self.assertEqual(
                    catalog.resolve_model_and_effort("opencode", "", "", profile_path=profile_path)[:2],
                    ("openai/gpt-6.3-astra", "high"),
                )
                self.assertEqual(
                    catalog.resolve_model_and_effort("opencode", "astra", "", profile_path=profile_path)[:2],
                    ("openai/gpt-6.3-astra", "high"),
                )
                self.assertEqual(
                    catalog.resolve_model_and_effort("opencode", "", "low", profile_path=profile_path)[:2],
                    ("openai/gpt-6.3-astra", "low"),
                )
                self.assertEqual(
                    catalog.resolve_model_and_effort("opencode", "astra#medium", "", profile_path=profile_path)[:2],
                    ("openai/gpt-6.3-astra", "medium"),
                )
            (cfg_dir / "opencode.json").write_text(
                json.dumps({"model": "openai/gpt-6.3-astra#ultra"}),
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, base_env, clear=True):
                self.assertEqual(
                    catalog.resolve_model_and_effort("opencode", "", "", profile_path=profile_path)[:2],
                    ("openai/gpt-6.3-astra", "max"),
                )

            # A08: 非法或非 JSON 对象的 OPENCODE_CONFIG_CONTENT 必须显式抛 ValueError
            for bad_content in ("{not-valid-json", "[1, 2, 3]", '"just-a-string"'):
                with self.assertRaises(ValueError, msg=bad_content):
                    peer_agent._build_opencode_env_overlay(
                        headless=True,
                        readonly=True,
                        skills=True,
                        config_dir=cfg_dir,
                        base_env={"OPENCODE_CONFIG_CONTENT": bad_content},
                    )

            # A09 & A10: select_card 含 minimal 挡位；超长目录回退至短临时目录且不截断，仍超限时抛 RuntimeError
            fake_fleet = {
                "timestamp": "2026-12-20T00:00:00+00:00",
                "python": "3.14.11",
                "clients": {
                    c: {"installed": True, "cli_path": f"/bin/{c}", "cli_version": "1.0.0", "auth_ready": True, "auth_hint": "ok", "models": []}
                    for c in catalog.CLIENTS
                },
            }
            rendered_html = select_card._render_html(fake_fleet)
            self.assertIn('<option value="minimal">minimal</option>', rendered_html)

            long_out = root / ("x" * 120) / ("y" * 100)
            long_out.mkdir(parents=True)
            with mock.patch.object(catalog, "discover_fleet", return_value=fake_fleet):
                fb_card, fb_uri, fb_line = select_card.generate_selection_card(out_dir=long_out)
                try:
                    self.assertTrue(fb_card.is_file())
                    self.assertTrue(fb_uri.startswith("file:///"))
                    self.assertLess(len(fb_line.encode("utf-8")), 200)
                    self.assertIn(fb_card.name, fb_line)
                finally:
                    fb_card.unlink(missing_ok=True)

                with mock.patch.object(select_card.tempfile, "gettempdir", return_value=str(long_out)):
                    with self.assertRaises(RuntimeError):
                        select_card.generate_selection_card(out_dir=long_out)

            # A06: 单行超限丢弃设置 dropped_oversize 并标记 output_line_oversize
            buf = peer_agent._BoundedLineBuffer(1024)
            buf.append("short\n")
            self.assertFalse(buf.dropped_oversize)
            buf.append("x" * 2048 + "\n")
            self.assertTrue(buf.dropped_oversize)

            oversize_cli = self._make_mock_cli(
                bin_dir,
                "mock_oversize_codex",
                (
                    "import json, sys\n"
                    "sys.stdin.read()\n"
                    "print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'EARLY_STALE'}}), flush=True)\n"
                    "print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'Z' * 2048}}), flush=True)\n"
                ),
            )
            with (
                mock.patch.dict(os.environ, {**base_env, "CODEX_API_KEY": "sk-codex-test"}, clear=True),
                mock.patch.object(peer_agent, "_MAX_BUFFERED_STDOUT_BYTES", 1024),
            ):
                rc_ov, res_ov = peer_agent.run_peer(
                    target="codex",
                    cwd=work_dir,
                    prompt="超长行检查",
                    preset="review",
                    model="gpt-6.3-astra",
                    binary_override=oversize_cli,
                )
            self.assertNotEqual(rc_ov, 0)
            self.assertEqual(res_ov["error_code"], "output_line_oversize")

            # A05: 提前停机跳出主循环后，finally 排空 ev_queue 剩余 stdout 事件以提取 sessionID 与 confirmed_model 并执行清理
            cleaned_sids = root / "drained_sids.txt"
            drain_sid = "ses_drained_queue_001"
            drain_cli = self._make_mock_cli(
                bin_dir,
                "mock_drain_oc",
                (
                    "import pathlib, sys\n"
                    f"log = pathlib.Path({str(cleaned_sids)!r})\n"
                    "args = sys.argv[1:]\n"
                    "if len(args) >= 4 and args[0] == '--standalone' and args[1] == 'session' and args[2] == 'delete':\n"
                    "    log.write_text(args[3], encoding='utf-8')\n"
                    "    sys.exit(0)\n"
                    "sys.stdin.read()\n"
                    "sys.exit(2)\n"
                ),
            )

            class _PreloadedDrainQueue(_queue.Queue):
                def __init__(self, *args, **kwargs):
                    super().__init__(*args, **kwargs)
                    self._served_err = False

                def get(self, block=True, timeout=None):
                    if not self._served_err:
                        self._served_err = True
                        self.put(("stdout", json.dumps({
                            "type": "step_start",
                            "sessionID": drain_sid,
                            "model": "openai/gpt-6.3-astra",
                            "part": {"type": "step-start", "messageID": "m1"},
                        }) + "\n"))
                        return ("stderr", "quota_exhausted\n")
                    return super().get(block=block, timeout=timeout)

            with (
                mock.patch.dict(os.environ, base_env, clear=True),
                mock.patch.object(peer_agent.queue, "Queue", _PreloadedDrainQueue),
            ):
                rc_dr, res_dr = peer_agent.run_peer(
                    target="opencode",
                    cwd=work_dir,
                    prompt="提前停机排空测试",
                    preset="clean",
                    model="astra",
                    binary_override=drain_cli,
                )
            self.assertEqual(rc_dr, 2)
            self.assertEqual(res_dr["error_code"], "quota_exhausted")
            self.assertEqual(res_dr["cleanup_status"], "removed")
            self.assertEqual(res_dr["confirmed_model"], "openai/gpt-6.3-astra")
            self.assertEqual(cleaned_sids.read_text(encoding="utf-8").strip(), drain_sid)

            # A04: 收尾 proc.wait 共用统一 deadline（stdout/stderr 先 EOF 后进程滞留时不额外多等 5s）
            linger_cli = self._make_mock_cli(
                bin_dir,
                "mock_linger_codex",
                (
                    "import os, sys, time\n"
                    "sys.stdin.read()\n"
                    "os.close(1)\n"
                    "os.close(2)\n"
                    "time.sleep(6)\n"
                ),
            )
            t0 = time.monotonic()
            with mock.patch.dict(os.environ, {**base_env, "CODEX_API_KEY": "sk-codex-test"}, clear=True):
                rc_lg, res_lg = peer_agent.run_peer(
                    target="codex",
                    cwd=work_dir,
                    prompt="收尾 deadline 测试",
                    preset="review",
                    model="gpt-6.3-astra",
                    timeout=0.35,
                    binary_override=linger_cli,
                )
            elapsed_lg = time.monotonic() - t0
            self.assertEqual(rc_lg, 124, res_lg)
            self.assertEqual(res_lg["error_code"], "timeout")
            self.assertLess(elapsed_lg, 4.0)

    def test_v650_r3_opencode_aliases_zero_cred_no_free_downgrade_disabled_slugs_and_peer_guards(self) -> None:
        profile_path = catalog.default_profile_path()
        profile = json.loads(profile_path.read_text(encoding="utf-8-sig"))
        self.assertEqual(select_card._MAX_SHORT_LINE_BYTES, 197)
        self.assertNotIn("窗侧", inspect.getdoc(catalog._is_gui_wrapper_path) or "")
        self.assertIn("Windows 侧", inspect.getdoc(catalog._is_gui_wrapper_path) or "")

        with tempfile.TemporaryDirectory(prefix="test-l2-v650-r3-") as tmp:
            root = Path(tmp).resolve()
            cfg_dir = root / "oc_cfg"
            data_dir = root / "oc_data"
            bin_dir = root / "bin"
            work_dir = root / "work"
            for d in (cfg_dir, data_dir, bin_dir, work_dir):
                d.mkdir()

            zero_env = {
                k: v for k, v in os.environ.items()
                if k not in (
                    "OPENAI_API_KEY",
                    "DEEPSEEK_API_KEY",
                    "GEMINI_API_KEY",
                    "GOOGLE_GENERATIVE_AI_API_KEY",
                    "OPENCODE_API_KEY",
                    "OPENCODE_DISABLE_FREE_MODELS",
                    "OPENCODE_CONFIG_DIR",
                    "OPENCODE_DATA_DIR",
                    "OPENCODE_CONFIG_CONTENT",
                    "UGUARD_PEER_DEPTH",
                    "CAE_HARNESS_DEPTH",
                )
            }
            zero_env["OPENCODE_CONFIG_DIR"] = str(cfg_dir)
            zero_env["OPENCODE_DATA_DIR"] = str(data_dir)

            # 1. 空 provider 不得回退读取含 builtin_free 的全局 ready；无 <provider>/ 的裸型号一律拒绝
            self.assertFalse(catalog.is_opencode_provider_ready("", {"ready": True, "ready_providers": ["opencode"]}))
            with self.assertRaises(ValueError):
                peer_agent.format_opencode_model_selector("bare-unprefixed-model", "high")
            with mock.patch.dict(os.environ, {**zero_env, "OPENAI_API_KEY": "sk-test-oai", "GEMINI_API_KEY": "gem-test", "DEEPSEEK_API_KEY": "sk-test-ds"}, clear=True):
                expected_aliases = {
                    "gpt": ("openai/gpt-6.3-astra", "max"),
                    "openai": ("openai/gpt-6.3-astra", "max"),
                    "gpt-6.2-astra": ("openai/gpt-6.2-astra", "max"),
                    "gpt-6.2-sol": ("openai/gpt-6.2-sol", "max"),
                    "gpt-6.1-terra": ("openai/gpt-6.1-terra", "max"),
                    "terra": ("openai/gpt-6.1-terra", "max"),
                    "gpt-6-luna": ("openai/gpt-6-luna", "max"),
                    "luna": ("openai/gpt-6-luna", "max"),
                    "gemini": ("google-ai-plan/gemini-4-neon", "xhigh"),
                    "ultra": ("google-ai-plan/gemini-4-neon", "xhigh"),
                    "google": ("google-ai-plan/gemini-4-neon", "xhigh"),
                    "google-ai-plan": ("google-ai-plan/gemini-4-neon", "xhigh"),
                    "flash": ("deepseek/deepseek-flash", "max"),
                    "pro": ("deepseek/deepseek-v4-pro", "max"),
                    "free": ("opencode/deepseek-v4.1-flash-free", "max"),
                }
                for alias_q, exp_pair in expected_aliases.items():
                    self.assertEqual(
                        catalog.resolve_model_and_effort("opencode", alias_q, "", profile_path=profile_path)[:2],
                        exp_pair,
                        alias_q,
                    )
                for bad_bare in ("unknown-bare", "openai/", "/gpt-6.3-astra"):
                    with self.assertRaises(ValueError, msg=bad_bare):
                        catalog.resolve_model_and_effort("opencode", bad_bare, "", profile_path=profile_path)

            # 2. 零凭据环境下默认自动选型不静默降级至公共免费端点，但显式点名 free 仍就绪可用；opencode.json 显式设 free 时允许自动选型
            with mock.patch.dict(os.environ, zero_env, clear=True):
                z_auth = catalog.probe_opencode_auth_readonly()
                self.assertFalse(z_auth["ready"])
                self.assertEqual(z_auth["ready_providers"], ["opencode"])
                for auto_q in ("", "auto", "best", "latest"):
                    self.assertEqual(
                        catalog.resolve_model_and_effort("opencode", auto_q, "", profile_path=profile_path)[0],
                        "",
                        auto_q,
                    )
                rc_zauto, res_zauto = peer_agent.run_peer(
                    target="opencode",
                    cwd=work_dir,
                    prompt="保密核查",
                    preset="clean",
                    model="",
                    binary_override="/bin/opencode",
                )
                self.assertEqual(rc_zauto, 2)
                self.assertEqual(res_zauto["error_code"], "missing_credential")

                rc_zfree_dry, res_zfree_dry = peer_agent.run_peer(
                    target="opencode",
                    cwd=work_dir,
                    prompt="",
                    preset="clean",
                    model="free",
                    dry_run=True,
                    binary_override="/bin/opencode",
                )
                self.assertEqual(rc_zfree_dry, 0)
                self.assertTrue(res_zfree_dry["auth_ready"])
                self.assertEqual(res_zfree_dry["actual_model"], "opencode/deepseek-v4.1-flash-free")

                (cfg_dir / "opencode.json").write_text(json.dumps({"model": "opencode/deepseek-v4.1-flash-free#high"}), encoding="utf-8")
                f_auth = catalog.probe_opencode_auth_readonly()
                self.assertTrue(f_auth["ready"])
                self.assertEqual(
                    catalog.resolve_model_and_effort("opencode", "", "", profile_path=profile_path)[:2],
                    ("opencode/deepseek-v4.1-flash-free", "high"),
                )
                (cfg_dir / "opencode.json").unlink()

            # 3. _load_models_for_client 尊重 subscription_matrix.models 的 enabled: false 停用项（含 dsh 与 opencode）
            custom_prof = json.loads(json.dumps(profile))
            custom_prof["subscription_matrix"]["models"]["deepseek-v4-pro"]["enabled"] = False
            custom_prof["subscription_matrix"]["models"]["openai/gpt-6.1-sol"]["enabled"] = False
            custom_prof["client_catalog_rules"]["dsh"]["builtin_models"] = [
                {"slug": "deepseek-v4-pro", "display_name": "Pro", "supported_efforts": ["high"]}
            ]
            dsh_models, _ = catalog._load_models_for_client("dsh", custom_prof)
            self.assertNotIn("deepseek-v4-pro", {m["slug"] for m in dsh_models})
            self.assertIn("deepseek-flash", {m["slug"] for m in dsh_models})
            with mock.patch.dict(os.environ, {**zero_env, "OPENAI_API_KEY": "sk-test-oai"}, clear=True):
                oc_models, _ = catalog._load_models_for_client("opencode", custom_prof)
                self.assertNotIn("openai/gpt-6.1-sol", {m["slug"] for m in oc_models})
                self.assertIn("openai/gpt-6.3-astra", {m["slug"] for m in oc_models})

            # 4. 前台交互模式（headed=True）对无法强制执行的 readonly=True 或 skills=False 显式抛 ValueError，默认 --preset interactive 正常放行
            for bad_t in ("opencode", "claude", "dsh"):
                with self.assertRaises(ValueError, msg=(bad_t, "readonly")):
                    peer_agent.build_command(bad_t, "hi", model="openai/gpt-6.3-astra" if bad_t == "opencode" else "", headed=True, readonly=True)
                with self.assertRaises(ValueError, msg=(bad_t, "no-skills")):
                    peer_agent.build_command(bad_t, "hi", model="openai/gpt-6.3-astra" if bad_t == "opencode" else "", headed=True, readonly=False, skills=False)
            with self.assertRaises(ValueError):
                peer_agent.build_command("agy", "hi", headed=True, readonly=False, skills=False)
            # 默认 interactive (readonly=False, skills=True) 五端均正常生成命令
            for ok_t in ("agy", "codex", "claude", "dsh", "opencode"):
                m_arg = "openai/gpt-6.3-astra" if ok_t == "opencode" else ""
                rc_id, res_id = peer_agent.run_peer(
                    target=ok_t,
                    cwd=work_dir,
                    prompt="交互预演",
                    preset="interactive",
                    model=m_arg,
                    dry_run=True,
                    binary_override=f"/bin/{ok_t}",
                )
                self.assertEqual(rc_id, 0, (ok_t, res_id))
                self.assertFalse(res_id["headless"])
                self.assertFalse(res_id["readonly"])
                self.assertTrue(res_id["skills"])

            # 5. dropped_oversize 清空残留 final_text；中途错误保留首步文本时回执 summary 与 CLI 尾部同时标出 error_code 与 cleanup_status；会话清理超时调用 _kill_and_reap
            stale_oversize = self._make_mock_cli(
                bin_dir,
                "mock_stale_oversize",
                (
                    "import json, sys\n"
                    "sys.stdin.read()\n"
                    "print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'STALE_STEP_1'}}), flush=True)\n"
                    "print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'W' * 2048}}), flush=True)\n"
                ),
            )
            with (
                mock.patch.dict(os.environ, {**zero_env, "CODEX_API_KEY": "sk-codex-test"}, clear=True),
                mock.patch.object(peer_agent, "_MAX_BUFFERED_STDOUT_BYTES", 1024),
            ):
                rc_so, res_so = peer_agent.run_peer(
                    target="codex",
                    cwd=work_dir,
                    prompt="超长清空残留测试",
                    preset="review",
                    model="gpt-6.3-astra",
                    binary_override=stale_oversize,
                )
            self.assertNotEqual(rc_so, 0)
            self.assertEqual(res_so["error_code"], "output_line_oversize")
            self.assertEqual(res_so["final_text"], "")
            self.assertNotIn("STALE_STEP_1", Path(res_so["answer_file"]).read_text(encoding="utf-8"))

            mid_fail_oc = self._make_mock_cli(
                bin_dir,
                "mock_mid_fail_oc",
                (
                    "import json, sys, time\n"
                    "args = sys.argv[1:]\n"
                    "if len(args) >= 4 and args[0] == '--standalone' and args[1] == 'session' and args[2] == 'delete':\n"
                    "    time.sleep(10)\n"
                    "    sys.exit(0)\n"
                    "sys.stdin.read()\n"
                    "print(json.dumps({'type':'text','sessionID':'ses_mid_01','part':{'type':'text','messageID':'m1','text':'STEP1_PROGRESS'}}), flush=True)\n"
                    "print(json.dumps({'type':'error','sessionID':'ses_mid_01','error':{'message':'quota_exhausted'}}), flush=True)\n"
                ),
            )
            orig_run_cleanup = peer_agent._run_cleanup_command
            out_buf = io.StringIO()
            with (
                mock.patch.dict(os.environ, {**zero_env, "OPENAI_API_KEY": "sk-test-oai"}, clear=True),
                mock.patch.object(
                    peer_agent,
                    "_run_cleanup_command",
                    side_effect=lambda cmd, *, cwd, env, timeout: orig_run_cleanup(cmd, cwd=cwd, env=env, timeout=0.2),
                ),
                mock.patch.object(peer_agent.catalog, "resolve_client_binary", return_value={"installed": True, "path": mid_fail_oc, "version": "2.6.5", "installations": []}),
                contextlib.redirect_stdout(out_buf),
            ):
                rc_main = peer_agent.main(["--target", "opencode", "--cwd", str(work_dir), "--preset", "clean", "--model", "gpt", "--prompt", "多步失败"])
            self.assertEqual(rc_main, 2)
            cli_out = out_buf.getvalue()
            self.assertIn("error=quota_exhausted", cli_out)
            self.assertIn("cleanup=failed", cli_out)
            latest_json = sorted((work_dir / ".agents" / "subagent_receipts").glob("*_opencode_*.json"))[-1]
            rcpt_obj = json.loads(latest_json.read_text(encoding="utf-8"))
            self.assertIn("quota_exhausted", rcpt_obj["summary"])
            self.assertIn("cleanup=failed", rcpt_obj["summary"])

    def test_v651_1_opencode_non_terminal_retry_does_not_abort(self) -> None:
        sid = "ses_v651_retry_01"
        retry_line = json.dumps({
            "type": "retry",
            "sessionID": sid,
            "attempt": 2,
            "nextRetryAt": 1797774792775,
            "error": {
                "type": "provider.rate-limit",
                "message": (
                    "rate_limit_exceeded: Rate limit reached for gpt-6.3-astra on tokens per min (TPM): "
                    "Limit 4000000, Used 3719309, Requested 715606. Please try again in 6.524s."
                ),
            },
        })
        self.assertEqual(peer_agent._detect_stop_error(retry_line), "")

        with tempfile.TemporaryDirectory(prefix="test-l2-v651-retry-") as tmp:
            root = Path(tmp).resolve()
            bin_dir = root / "bin"
            work_dir = root / "work"
            cfg_dir = root / "oc_cfg"
            data_dir = root / "oc_data"
            for d in (bin_dir, work_dir, cfg_dir, data_dir):
                d.mkdir()
            mock_oc = self._make_mock_cli(
                bin_dir,
                "mock_oc_retry",
                (
                    "import json, sys, time\n"
                    "args = sys.argv[1:]\n"
                    "if len(args) >= 4 and args[:3] == ['--standalone', 'session', 'delete']:\n"
                    "    sys.exit(0)\n"
                    "sys.stdin.read()\n"
                    f"sid = {sid!r}\n"
                    "print(json.dumps({'type':'step_start','sessionID':sid,'part':{'type':'step-start','messageID':'m1'}}), flush=True)\n"
                    f"print({retry_line!r}, flush=True)\n"
                    "time.sleep(0.15)\n"
                    "print(json.dumps({'type':'text','sessionID':sid,'part':{'type':'text','messageID':'m1','text':'RETRY_RECOVERED_OK'}}), flush=True)\n"
                    "print(json.dumps({'type':'step_finish','sessionID':sid,'part':{'type':'step-finish','messageID':'m1','reason':'stop'}}), flush=True)\n"
                ),
            )
            env = {
                k: v for k, v in os.environ.items()
                if k not in ("UGUARD_PEER_DEPTH", "CAE_HARNESS_DEPTH", "OPENCODE_CONFIG_CONTENT")
            }
            env["OPENCODE_CONFIG_DIR"] = str(cfg_dir)
            env["OPENCODE_DATA_DIR"] = str(data_dir)
            env["OPENAI_API_KEY"] = "sk-test-oai"
            with mock.patch.dict(os.environ, env, clear=True):
                rc, res = peer_agent.run_peer(
                    target="opencode",
                    cwd=work_dir,
                    prompt="验证非终态 retry 不中断",
                    preset="clean",
                    model="astra",
                    binary_override=mock_oc,
                )
            self.assertEqual(rc, 0, res)
            self.assertEqual(res["exit_code"], 0)
            self.assertIsNone(res["error_code"])
            self.assertEqual(res["final_text"], "RETRY_RECOVERED_OK")
            self.assertEqual(res["cleanup_status"], "removed")

    def test_v651_2_opencode_provider_quota_402_redacted_error_detail_and_summary(self) -> None:
        sid = "ses_v651_quota_402"
        fake_email = "user@example.com"
        fake_tok = "ya29." + "secret_tok_12345678901234567890"
        err_event = json.dumps({
            "type": "error",
            "sessionID": sid,
            "error": {
                "type": "provider.quota",
                "status": 402,
                "message": (
                    f"Your Google account ({fake_email}) doesn't have an eligible Google AI Ultra plan. "
                    f"Bearer token {fake_tok} rejected with HTTP 402."
                ),
            },
        })
        self.assertEqual(peer_agent._detect_stop_error(err_event), "quota_exhausted")

        with tempfile.TemporaryDirectory(prefix="test-l2-v651-q402-") as tmp:
            root = Path(tmp).resolve()
            bin_dir = root / "bin"
            work_dir = root / "work"
            cfg_dir = root / "oc_cfg"
            data_dir = root / "oc_data"
            for d in (bin_dir, work_dir, cfg_dir, data_dir):
                d.mkdir()
            mock_oc = self._make_mock_cli(
                bin_dir,
                "mock_oc_402",
                (
                    "import json, sys\n"
                    "args = sys.argv[1:]\n"
                    "if len(args) >= 4 and args[:3] == ['--standalone', 'session', 'delete']:\n"
                    "    sys.exit(0)\n"
                    "prompt = sys.stdin.read()\n"
                    f"sid = {sid!r}\n"
                    "print(json.dumps({'type':'step_start','sessionID':sid,'part':{'type':'step-start','messageID':'m1'}}), flush=True)\n"
                    "if 'WITH_TEXT' in prompt:\n"
                    "    print(json.dumps({'type':'text','sessionID':sid,'part':{'type':'text','messageID':'m1','text':'前序可见阶段输出'}}), flush=True)\n"
                    f"print({err_event!r}, flush=True)\n"
                ),
            )
            env = {
                k: v for k, v in os.environ.items()
                if k not in ("UGUARD_PEER_DEPTH", "CAE_HARNESS_DEPTH", "OPENCODE_CONFIG_CONTENT")
            }
            env["OPENCODE_CONFIG_DIR"] = str(cfg_dir)
            env["OPENCODE_DATA_DIR"] = str(data_dir)
            env["GEMINI_API_KEY"] = "gem-test-key"
            with mock.patch.dict(os.environ, env, clear=True):
                rc_empty, res_empty = peer_agent.run_peer(
                    target="opencode",
                    cwd=work_dir,
                    prompt="NO_TEXT 402 测试",
                    preset="clean",
                    model="neon",
                    binary_override=mock_oc,
                )
                rc_partial, res_partial = peer_agent.run_peer(
                    target="opencode",
                    cwd=work_dir,
                    prompt="WITH_TEXT 402 测试",
                    preset="clean",
                    model="neon",
                    binary_override=mock_oc,
                )

            for rc_cur, res_cur in ((rc_empty, res_empty), (rc_partial, res_partial)):
                self.assertEqual(rc_cur, 2, res_cur)
                self.assertEqual(res_cur["exit_code"], 2)
                self.assertEqual(res_cur["error_code"], "quota_exhausted")
                detail = res_cur.get("error_detail") or ""
                self.assertTrue(detail)
                self.assertIn("eligible Google AI Ultra plan", detail)
                self.assertNotIn(fake_email, detail)
                self.assertNotIn(fake_tok, detail)
                self.assertNotIn("secret_tok_1234567890", detail)
                saved_disk = json.loads(Path(res_cur["receipt_file"]).read_text(encoding="utf-8"))
                self.assertEqual(saved_disk["error_detail"], detail)
                self.assertNotIn(fake_email, json.dumps(saved_disk, ensure_ascii=False))
                self.assertNotIn("secret_tok_1234567890", json.dumps(saved_disk, ensure_ascii=False))

            # 无可见正文时 summary 同样保留可读原因并脱敏
            self.assertIn("eligible Google AI Ultra plan", res_empty["summary"])
            self.assertNotIn(fake_email, res_empty["summary"])
            self.assertNotIn("secret_tok_1234567890", res_empty["summary"])
            # 前几步有可见正文、末步触发 402 时保留正文与脱敏 error_detail
            self.assertEqual(res_partial["final_text"], "前序可见阶段输出")

    def test_v651_3_opencode_readonly_mcp_servers_disable_overlay(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l2-v651-mcp-") as tmp:
            root = Path(tmp).resolve()
            cfg_dir = root / "oc_cfg"
            data_dir = root / "oc_data"
            work_dir = root / "work"
            for d in (cfg_dir, data_dir, work_dir):
                d.mkdir()
            browse_cfg = {
                "type": "local",
                "command": ["browse.exe", "mcp"],
                "cwd": "/tmp/demo-browse",
            }
            orig_cfg = {
                "model": "openai/gpt-6.3-astra#high",
                "mcp": {
                    "servers": {
                        "browse": browse_cfg,
                        "already_off": {"type": "local", "command": ["off.exe"], "disabled": True},
                    }
                },
            }
            cfg_file = cfg_dir / "opencode.json"
            cfg_file.write_text(json.dumps(orig_cfg, indent=2), encoding="utf-8")
            orig_bytes = cfg_file.read_bytes()

            env = {
                k: v for k, v in os.environ.items()
                if k not in ("UGUARD_PEER_DEPTH", "CAE_HARNESS_DEPTH", "OPENCODE_CONFIG_CONTENT")
            }
            env["OPENCODE_CONFIG_DIR"] = str(cfg_dir)
            env["OPENCODE_DATA_DIR"] = str(data_dir)
            env["OPENAI_API_KEY"] = "sk-test-oai"

            with mock.patch.dict(os.environ, env, clear=True):
                # 1) 裸机（无 readonly-*.md）+ 启用态 mcp.servers.browse：同时注入只读代理覆盖与 MCP disabled 覆盖
                for preset_name in ("clean", "review"):
                    rc_dry, res_dry = peer_agent.run_peer(
                        target="opencode",
                        cwd=work_dir,
                        prompt="",
                        preset=preset_name,
                        model="astra",
                        dry_run=True,
                        binary_override="/bin/opencode",
                    )
                    self.assertEqual(rc_dry, 0)
                    self.assertIsNotNone(res_dry["opencode_readonly_overlay"])
                    self.assertEqual(
                        res_dry["opencode_config_overlay"]["mcp"]["servers"]["browse"],
                        {**browse_cfg, "disabled": True},
                    )
                    self.assertNotIn("already_off", res_dry["opencode_config_overlay"]["mcp"]["servers"])

                # 2) 已部署 agents/readonly-*.md + 启用态 mcp.servers.browse：opencode_readonly_overlay 为 None，opencode_config_overlay 仍注入 MCP 停用覆盖
                agents_dir = cfg_dir / "agents"
                agents_dir.mkdir()
                (agents_dir / "readonly-auditor.md").write_text("---\nmode: all\n---\n", encoding="utf-8")
                (agents_dir / "readonly-clean.md").write_text("---\nmode: all\n---\n", encoding="utf-8")

                for preset_name, skills_flag in (("clean", False), ("review", True)):
                    env_ov, ov = peer_agent._build_opencode_env_overlay(
                        headless=True,
                        readonly=True,
                        skills=skills_flag,
                    )
                    self.assertIn("OPENCODE_CONFIG_CONTENT", env_ov)
                    self.assertEqual(
                        json.loads(env_ov["OPENCODE_CONFIG_CONTENT"]),
                        {"mcp": {"servers": {"browse": {**browse_cfg, "disabled": True}}}},
                    )
                    self.assertEqual(ov, {"mcp": {"servers": {"browse": {**browse_cfg, "disabled": True}}}})

                    rc_dry2, res_dry2 = peer_agent.run_peer(
                        target="opencode",
                        cwd=work_dir,
                        prompt="",
                        preset=preset_name,
                        model="astra",
                        dry_run=True,
                        binary_override="/bin/opencode",
                    )
                    self.assertEqual(rc_dry2, 0)
                    self.assertIsNone(res_dry2["opencode_readonly_overlay"])
                    self.assertEqual(
                        res_dry2["opencode_config_overlay"],
                        {"mcp": {"servers": {"browse": {**browse_cfg, "disabled": True}}}},
                    )

                # 3) work 与 interactive 预设绝不注入 MCP 停启覆盖
                _, res_work = peer_agent.run_peer(
                    target="opencode",
                    cwd=work_dir,
                    prompt="",
                    preset="work",
                    model="astra",
                    dry_run=True,
                    binary_override="/bin/opencode",
                )
                self.assertIsNone(res_work["opencode_config_overlay"])
                self.assertNotIn("OPENCODE_CONFIG_CONTENT", res_work["opencode_env_overlay_keys"])

                _, res_inter = peer_agent.run_peer(
                    target="opencode",
                    cwd=work_dir,
                    prompt="交互",
                    preset="interactive",
                    model="astra",
                    dry_run=True,
                    binary_override="/bin/opencode",
                )
                self.assertNotIn("mcp", res_inter["opencode_config_overlay"] or {})

                self.assertEqual(cfg_file.read_bytes(), orig_bytes)

                # 4) 无活动 mcp.servers 且卡片存在时，不注入 OPENCODE_CONFIG_CONTENT
                cfg_file.write_text(
                    json.dumps({"mcp": {"servers": {"browse": {**browse_cfg, "disabled": True}}}}),
                    encoding="utf-8",
                )
                for skills_flag in (False, True):
                    env_idle, ov_idle = peer_agent._build_opencode_env_overlay(
                        headless=True,
                        readonly=True,
                        skills=skills_flag,
                    )
                    self.assertNotIn("OPENCODE_CONFIG_CONTENT", env_idle)
                    self.assertIsNone(ov_idle)

    def test_v651_4_prewritten_running_receipt_and_completed_overwrite(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l2-v651-running-") as tmp:
            root = Path(tmp).resolve()
            bin_dir = root / "bin"
            work_dir = root / "work"
            bin_dir.mkdir()
            work_dir.mkdir()
            mid_capture = root / "mid_receipt.json"

            mock_cli = self._make_mock_cli(
                bin_dir,
                "mock_codex_mid_rcpt",
                (
                    "import json, pathlib, sys\n"
                    "sys.stdin.read()\n"
                    f"rdir = pathlib.Path({str(work_dir / '.agents' / 'subagent_receipts')!r})\n"
                    "rcpts = sorted(rdir.glob('*_codex_*.json'))\n"
                    "if rcpts:\n"
                    f"    pathlib.Path({str(mid_capture)!r}).write_bytes(rcpts[-1].read_bytes())\n"
                    "print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'DONE_OK'}}), flush=True)\n"
                ),
            )

            pre_popen_snapshots: list[dict[str, object]] = []
            real_popen = peer_agent.subprocess.Popen

            def _checked_popen(*args, **kwargs):
                rdir = work_dir / ".agents" / "subagent_receipts"
                streams = list(rdir.glob("*_codex_*.stream.jsonl"))
                jsons = list(rdir.glob("*_codex_*.json"))
                if streams and jsons:
                    pre_popen_snapshots.append(json.loads(jsons[-1].read_text(encoding="utf-8")))
                return real_popen(*args, **kwargs)

            env = {k: v for k, v in os.environ.items() if k not in ("UGUARD_PEER_DEPTH", "CAE_HARNESS_DEPTH")}
            env["CODEX_API_KEY"] = "sk-test-codex"
            with (
                mock.patch.dict(os.environ, env, clear=True),
                mock.patch.object(peer_agent.subprocess, "Popen", side_effect=_checked_popen),
            ):
                rc, res = peer_agent.run_peer(
                    target="codex",
                    cwd=work_dir,
                    prompt="检查运行期占位回执",
                    preset="review",
                    model="gpt-6.3-astra",
                    binary_override=mock_cli,
                )

            self.assertEqual(rc, 0, res)
            self.assertEqual(len(pre_popen_snapshots), 1)
            self.assertEqual(pre_popen_snapshots[0]["status"], "running")
            self.assertIsInstance(pre_popen_snapshots[0]["pid"], int)
            self.assertGreater(int(pre_popen_snapshots[0]["pid"]), 0)

            self.assertTrue(mid_capture.is_file())
            mid_data = json.loads(mid_capture.read_text(encoding="utf-8"))
            self.assertEqual(mid_data["status"], "running")
            self.assertIsInstance(mid_data["pid"], int)
            self.assertGreater(mid_data["pid"], 0)

            final_disk = json.loads(Path(res["receipt_file"]).read_text(encoding="utf-8"))
            self.assertEqual(final_disk["status"], "completed")
            self.assertEqual(res["status"], "completed")

            # 验证 main() 注册的温和终止信号转发走完 finally 会话清理、写出 completed 回执并恢复原信号处理器
            sig_cleaned = root / "sig_cleaned.txt"
            sig_sid = "ses_sigterm_01"
            mock_sig_oc = self._make_mock_cli(
                bin_dir,
                "mock_oc_sigterm",
                (
                    "import json, pathlib, sys, time\n"
                    "args = sys.argv[1:]\n"
                    "if len(args) >= 4 and args[:3] == ['--standalone', 'session', 'delete']:\n"
                    f"    pathlib.Path({str(sig_cleaned)!r}).write_text(args[3], encoding='utf-8')\n"
                    "    sys.exit(0)\n"
                    "sys.stdin.read()\n"
                    f"print(json.dumps({{'type':'step_start','sessionID':{sig_sid!r},'part':{{'type':'step-start','messageID':'m1'}}}}), flush=True)\n"
                    "time.sleep(10)\n"
                ),
            )
            import signal as _signal
            import threading as _threading

            oc_cfg = root / "sig_oc_cfg"
            oc_data = root / "sig_oc_data"
            oc_cfg.mkdir()
            oc_data.mkdir()
            sig_env = {
                k: v for k, v in os.environ.items()
                if k not in ("UGUARD_PEER_DEPTH", "CAE_HARNESS_DEPTH", "OPENCODE_CONFIG_CONTENT")
            }
            sig_env["OPENCODE_CONFIG_DIR"] = str(oc_cfg)
            sig_env["OPENCODE_DATA_DIR"] = str(oc_data)
            sig_env["OPENAI_API_KEY"] = "sk-test-oai"
            prev_sigterm = _signal.getsignal(_signal.SIGTERM)

            sig_sent = _threading.Event()

            def _fire_sigterm_once_running() -> None:
                import time as _time

                deadline = _time.monotonic() + 5.0
                while _time.monotonic() < deadline:
                    if sig_cleaned.exists():
                        return
                    streams = list((work_dir / ".agents" / "subagent_receipts").glob("*_opencode_*.stream.jsonl"))
                    if streams and streams[-1].stat().st_size > 10:
                        sig_sent.set()
                        _signal.raise_signal(_signal.SIGTERM)
                        return
                    _time.sleep(0.03)

            before_sig_jsons = set((work_dir / ".agents" / "subagent_receipts").glob("*_opencode_*.json"))
            t_sig = _threading.Thread(target=_fire_sigterm_once_running, daemon=True)
            t_sig.start()
            with (
                mock.patch.dict(os.environ, sig_env, clear=True),
                mock.patch.object(
                    peer_agent.catalog,
                    "resolve_client_binary",
                    return_value={"installed": True, "path": mock_sig_oc, "version": "2.6.6", "installations": []},
                ),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                rc_sig = peer_agent.main([
                    "--target", "opencode",
                    "--cwd", str(work_dir),
                    "--preset", "clean",
                    "--model", "astra",
                    "--prompt", "温和终止清理验证",
                ])
            t_sig.join(timeout=2.0)
            self.assertEqual(_signal.getsignal(_signal.SIGTERM), prev_sigterm)
            self.assertTrue(sig_sent.is_set(), "流日志行缓冲开启后必须在子进程睡眠期间实际发出 SIGTERM")
            self.assertEqual(rc_sig, 128 + int(_signal.SIGTERM))
            self.assertEqual(sig_cleaned.read_text(encoding="utf-8").strip(), sig_sid)
            new_sig_jsons = list(set((work_dir / ".agents" / "subagent_receipts").glob("*_opencode_*.json")) - before_sig_jsons)
            self.assertEqual(len(new_sig_jsons), 1)
            oc_rcpt = json.loads(new_sig_jsons[0].read_text(encoding="utf-8"))
            self.assertEqual(oc_rcpt["status"], "completed")
            self.assertEqual(oc_rcpt["error_code"], "interrupted")
            self.assertEqual(oc_rcpt["cleanup_status"], "removed")

    def test_v651_5_git_worktree_diff_audit_and_readonly_violation(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l2-v651-git-") as tmp:
            root = Path(tmp).resolve()
            bin_dir = root / "bin"
            git_dir = root / "git_work"
            plain_dir = root / "plain_work"
            for d in (bin_dir, git_dir, plain_dir):
                d.mkdir()

            subprocess.run(["git", "init"], cwd=git_dir, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.email", "user@example.com"], cwd=git_dir, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.name", "Demo User"], cwd=git_dir, check=True, capture_output=True)
            (git_dir / "tracked.txt").write_text("clean_base\n", encoding="utf-8")
            (git_dir / "pre_dirty.txt").write_text("orig_000\n", encoding="utf-8")
            (git_dir / "stay_dirty.txt").write_text("orig_keep\n", encoding="utf-8")
            subprocess.run(["git", "add", "."], cwd=git_dir, check=True, capture_output=True)
            subprocess.run(["git", "commit", "-m", "init"], cwd=git_dir, check=True, capture_output=True)

            # 执行前预先构造两处已脏文件（同字节长度二次改写用于检验 SHA-256 差分）
            (git_dir / "pre_dirty.txt").write_text("dirty_v1\n", encoding="utf-8")
            (git_dir / "stay_dirty.txt").write_text("dirty_ok\n", encoding="utf-8")

            work_cli = self._make_mock_cli(
                bin_dir,
                "mock_codex_git_mut",
                (
                    "import json, pathlib, sys\n"
                    "prompt = sys.stdin.read()\n"
                    "cwd = pathlib.Path.cwd()\n"
                    "if 'MUTATE_WORK' in prompt:\n"
                    "    (cwd / 'tracked.txt').write_text('modified_now\\n', encoding='utf-8')\n"
                    "    (cwd / 'pre_dirty.txt').write_text('dirty_v2\\n', encoding='utf-8')\n"
                    "    (cwd / 'added_new.txt').write_text('brand_new\\n', encoding='utf-8')\n"
                    "    (cwd / 'state' / 'receipts').mkdir(parents=True, exist_ok=True)\n"
                    "    (cwd / 'state' / 'receipts' / 'ignored.json').write_text('{}', encoding='utf-8')\n"
                    "elif 'ROGUE_WRITE' in prompt:\n"
                    "    (cwd / 'rogue_escape.txt').write_text('illegal\\n', encoding='utf-8')\n"
                    "print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'GIT_STEP_DONE'}}), flush=True)\n"
                ),
            )
            env = {k: v for k, v in os.environ.items() if k not in ("UGUARD_PEER_DEPTH", "CAE_HARNESS_DEPTH")}
            env["CODEX_API_KEY"] = "sk-test-codex"
            with mock.patch.dict(os.environ, env, clear=True):
                rc_w, res_w = peer_agent.run_peer(
                    target="codex",
                    cwd=git_dir,
                    prompt="MUTATE_WORK",
                    preset="work",
                    model="gpt-6.3-astra",
                    binary_override=work_cli,
                )
                self.assertEqual(rc_w, 0, res_w)
                self.assertEqual(res_w["changed_files"], ["added_new.txt", "pre_dirty.txt", "tracked.txt"])
                self.assertEqual(res_w["changed_files_count"], 3)

                # readonly=True（如 clean / review）下违规写文件必须返回非零退出码与 readonly_violation
                rc_ro, res_ro = peer_agent.run_peer(
                    target="codex",
                    cwd=git_dir,
                    prompt="ROGUE_WRITE",
                    preset="clean",
                    model="gpt-6.3-astra",
                    binary_override=work_cli,
                )
                self.assertNotEqual(rc_ro, 0)
                self.assertEqual(res_ro["error_code"], "readonly_violation")
                self.assertEqual(res_ro["changed_files"], ["rogue_escape.txt"])
                self.assertEqual(res_ro["changed_files_count"], 1)

                # 非 Git 目录 changed_files 为 None 且不报错
                rc_ng, res_ng = peer_agent.run_peer(
                    target="codex",
                    cwd=plain_dir,
                    prompt="PLAIN_CHECK",
                    preset="review",
                    model="gpt-6.3-astra",
                    binary_override=work_cli,
                )
                self.assertEqual(rc_ng, 0, res_ng)
                self.assertIsNone(res_ng["changed_files"])
                self.assertIsNone(res_ng["changed_files_count"])

    def test_v651_6_verify_cmd_dry_run_pass_fail_and_dirty_timeout_or_quota(self) -> None:
        fake_email = "user@example.com"
        fake_tok = "ya29." + "secret_tok_12345678901234567890"
        with tempfile.TemporaryDirectory(prefix="test-l2-v651-vcmd-") as tmp:
            root = Path(tmp).resolve()
            bin_dir = root / "bin"
            git_dir = root / "git_work"
            bin_dir.mkdir()
            git_dir.mkdir()

            subprocess.run(["git", "init"], cwd=git_dir, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.email", "user@example.com"], cwd=git_dir, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.name", "Demo User"], cwd=git_dir, check=True, capture_output=True)
            (git_dir / "solver.cpp").write_text("int ok = 1;\n", encoding="utf-8")
            subprocess.run(["git", "add", "."], cwd=git_dir, check=True, capture_output=True)
            subprocess.run(["git", "commit", "-m", "init"], cwd=git_dir, check=True, capture_output=True)

            pass_script = root / "verify_ok.py"
            pass_script.write_text("import sys\nprint('VERIFY_PASS')\nsys.exit(0)\n", encoding="utf-8")
            fail_script = root / "verify_fail.py"
            fail_script.write_text(
                f"import sys\nprint('AST check failed for {fake_email} with {fake_tok}')\nsys.exit(3)\n",
                encoding="utf-8",
            )
            cmd_ok = f'"{sys.executable}" -B -X utf8 "{pass_script}"'
            cmd_fail = f'"{sys.executable}" -B -X utf8 "{fail_script}"'

            peer_cli = self._make_mock_cli(
                bin_dir,
                "mock_codex_verify",
                (
                    "import json, pathlib, sys, time\n"
                    "prompt = sys.stdin.read()\n"
                    "cwd = pathlib.Path.cwd()\n"
                    "if 'EDIT_OK' in prompt:\n"
                    "    (cwd / 'solver.cpp').write_text('int ok = 2;\\n', encoding='utf-8')\n"
                    "    print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'EDIT_DONE'}}), flush=True)\n"
                    "elif 'DIRTY_TIMEOUT' in prompt:\n"
                    "    (cwd / 'solver.cpp').write_text('int dirty_timeout = 1;\\n', encoding='utf-8')\n"
                    "    time.sleep(15)\n"
                    "elif 'DIRTY_QUOTA' in prompt:\n"
                    "    (cwd / 'solver.cpp').write_text('int dirty_quota = 1;\\n', encoding='utf-8')\n"
                    "    print(json.dumps({'error':'quota_exhausted'}), flush=True)\n"
                ),
            )
            env = {k: v for k, v in os.environ.items() if k not in ("UGUARD_PEER_DEPTH", "CAE_HARNESS_DEPTH")}
            env["CODEX_API_KEY"] = "sk-test-codex"

            with mock.patch.dict(os.environ, env, clear=True):
                # 1) --dry-run 回显 verify_cmd
                dry_out = io.StringIO()
                with contextlib.redirect_stdout(dry_out):
                    rc_dry = peer_agent.main([
                        "--target", "codex",
                        "--cwd", str(git_dir),
                        "--preset", "work",
                        "--verify-cmd", cmd_ok,
                        "--dry-run",
                    ])
                self.assertEqual(rc_dry, 0)
                self.assertEqual(json.loads(dry_out.getvalue())["verify_cmd"], cmd_ok)

                # 2) 可写预设下 --verify-cmd 返回 0 -> exit_code == 0, verify_exit_code == 0
                rc_pass, res_pass = peer_agent.run_peer(
                    target="codex",
                    cwd=git_dir,
                    prompt="EDIT_OK",
                    preset="work",
                    model="gpt-6.3-astra",
                    verify_cmd=cmd_ok,
                    binary_override=peer_cli,
                )
                self.assertEqual(rc_pass, 0, res_pass)
                self.assertEqual(res_pass["exit_code"], 0)
                self.assertEqual(res_pass["verify_exit_code"], 0)
                self.assertIsNone(res_pass["error_code"])

                # 3) --verify-cmd 返回非零 -> exit_code == 1, error_code == "verify_failed", 附脱敏输出摘要
                rc_vf, res_vf = peer_agent.run_peer(
                    target="codex",
                    cwd=git_dir,
                    prompt="EDIT_OK",
                    preset="work",
                    model="gpt-6.3-astra",
                    verify_cmd=cmd_fail,
                    binary_override=peer_cli,
                )
                self.assertEqual(rc_vf, 1, res_vf)
                self.assertEqual(res_vf["exit_code"], 1)
                self.assertEqual(res_vf["error_code"], "verify_failed")
                self.assertEqual(res_vf["verify_exit_code"], 3)
                for field_name in ("error_detail", "summary"):
                    val = res_vf.get(field_name) or ""
                    self.assertIn("AST check failed", val)
                    self.assertNotIn(fake_email, val)
                    self.assertNotIn(fake_tok, val)
                    self.assertNotIn("secret_tok_1234567890", val)

                # 4) 超时 (124) 但已产生 changed_files -> 仍执行 --verify-cmd，保留 exit_code=124 并标注 [verify_failed rc=3]
                rc_to, res_to = peer_agent.run_peer(
                    target="codex",
                    cwd=git_dir,
                    prompt="DIRTY_TIMEOUT",
                    preset="work",
                    model="gpt-6.3-astra",
                    timeout=0.6,
                    verify_cmd=cmd_fail,
                    binary_override=peer_cli,
                )
                self.assertEqual(rc_to, 124, res_to)
                self.assertEqual(res_to["exit_code"], 124)
                self.assertEqual(res_to["error_code"], "timeout")
                self.assertEqual(res_to["verify_exit_code"], 3)
                self.assertIn("solver.cpp", res_to["changed_files"])
                self.assertIn("[verify_failed rc=3]", res_to.get("error_detail") or "")
                self.assertIn("[verify_failed rc=3]", res_to["summary"])
                self.assertNotIn(fake_email, res_to.get("error_detail") or "")
                self.assertNotIn("secret_tok_1234567890", res_to["summary"])

                # 5) 配额耗尽 (2) 但已产生 changed_files -> 仍执行 --verify-cmd，保留 exit_code=2 并标注 [verify_failed rc=3]
                subprocess.run(["git", "checkout", "--", "solver.cpp"], cwd=git_dir, check=True, capture_output=True)
                rc_qt, res_qt = peer_agent.run_peer(
                    target="codex",
                    cwd=git_dir,
                    prompt="DIRTY_QUOTA",
                    preset="work",
                    model="gpt-6.3-astra",
                    verify_cmd=cmd_fail,
                    binary_override=peer_cli,
                )
                self.assertEqual(rc_qt, 2, res_qt)
                self.assertEqual(res_qt["exit_code"], 2)
                self.assertEqual(res_qt["error_code"], "quota_exhausted")
                self.assertEqual(res_qt["verify_exit_code"], 3)
                self.assertIn("solver.cpp", res_qt["changed_files"])
                self.assertIn("[verify_failed rc=3]", res_qt.get("error_detail") or "")
                self.assertIn("[verify_failed rc=3]", res_qt["summary"])

    def test_v651_7_blind_audit_h01_to_h06_and_b02_to_b07_closures(self) -> None:
        fake_tok = "ya29." + "secret_tok_12345678901234567890"
        with tempfile.TemporaryDirectory(prefix="test-l2-v651-r6-") as tmp:
            root = Path(tmp).resolve()
            bin_dir = root / "bin"
            git_dir = root / "git_work"
            sep_git_store = root / "sep_git_store"
            oc_cfg = root / "oc_cfg"
            oc_data = root / "oc_data"
            for d in (bin_dir, git_dir, oc_cfg, oc_data):
                d.mkdir()

            subprocess.run(
                ["git", "init", f"--separate-git-dir={sep_git_store}"],
                cwd=git_dir,
                check=True,
                capture_output=True,
            )
            subprocess.run(["git", "config", "user.email", "user@example.com"], cwd=git_dir, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.name", "Demo User"], cwd=git_dir, check=True, capture_output=True)
            (git_dir / "tracked_src.txt").write_text("tracked_body\n", encoding="utf-8")
            (git_dir / "中文算例.txt").write_text("初始内容\n", encoding="utf-8")
            subprocess.run(["git", "add", "."], cwd=git_dir, check=True, capture_output=True)
            subprocess.run(["git", "commit", "-m", "init"], cwd=git_dir, check=True, capture_output=True)

            env = {
                k: v for k, v in os.environ.items()
                if k not in ("UGUARD_PEER_DEPTH", "CAE_HARNESS_DEPTH", "OPENCODE_CONFIG_CONTENT")
            }
            env["CODEX_API_KEY"] = "sk-test-codex"
            env["OPENCODE_CONFIG_DIR"] = str(oc_cfg)
            env["OPENCODE_DATA_DIR"] = str(oc_data)
            env["OPENAI_API_KEY"] = "sk-test-oai"

            # 1) [H01] 只读模式禁止附加 --verify-cmd（含 --dry-run 与实际调用），绝不启动自检子进程
            v_marker = root / "readonly_verify_ran.txt"
            v_script = root / "v_touch.py"
            v_script.write_text(f"import pathlib\npathlib.Path({str(v_marker)!r}).write_text('ran')\n", encoding="utf-8")
            v_cmd = f'"{sys.executable}" -B -X utf8 "{v_script}"'
            noop_cli = self._make_mock_cli(
                bin_dir,
                "mock_noop_codex",
                "import json, sys\nsys.stdin.read()\nprint(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'OK'}}), flush=True)\n",
            )
            with mock.patch.dict(os.environ, env, clear=True):
                for preset_ro in ("review", "clean"):
                    for dry_flag in (True, False):
                        rc_ro_v, res_ro_v = peer_agent.run_peer(
                            target="codex",
                            cwd=git_dir,
                            prompt="只读禁跑自检",
                            preset=preset_ro,
                            verify_cmd=v_cmd,
                            dry_run=dry_flag,
                            binary_override=noop_cli,
                        )
                        self.assertEqual(rc_ro_v, 2, (preset_ro, dry_flag, res_ro_v))
                        self.assertEqual(res_ro_v["error_code"], "invalid_arguments")
                rc_inter_ro, res_inter_ro = peer_agent.run_peer(
                    target="codex",
                    cwd=git_dir,
                    prompt="显式只读参数",
                    preset="work",
                    readonly=True,
                    verify_cmd=v_cmd,
                    binary_override=noop_cli,
                )
                self.assertEqual(rc_inter_ro, 2)
                self.assertEqual(res_inter_ro["error_code"], "invalid_arguments")
            self.assertFalse(v_marker.exists())

            # 2) [H03 + H04] retry 冲突不豁免、挂起 retry 不误判成功、外层 status="failed" 不短路内层 "402"、同源 error_detail 绑定
            conflict_err = json.dumps({
                "type": "error",
                "event": "retry",
                "error": {"type": "provider.quota", "message": "quota hit"},
            })
            conflict_flag = json.dumps({
                "type": "retry",
                "is_error": True,
                "error": {"message": "quota_exhausted"},
            })
            self.assertEqual(peer_agent._detect_stop_error(conflict_err), "quota_exhausted")
            self.assertEqual(peer_agent._detect_stop_error(conflict_flag), "quota_exhausted")

            nested_str_402 = json.dumps({
                "type": "error",
                "status": "failed",
                "error": {
                    "status": "failed",
                    "data": {"error": {"statusCode": "402", "message": "Plan required for account"}},
                },
            })
            self.assertEqual(peer_agent._detect_stop_error(nested_str_402), "quota_exhausted")

            structured_auth_over_text = json.dumps({
                "type": "error",
                "error": {"type": "provider.auth", "message": "Auth invalid (see quota_exhausted doc)"},
            })
            self.assertEqual(peer_agent._detect_stop_error(structured_auth_over_text), "missing_credential")

            two_errors = [
                json.dumps({"type": "error", "message": "FIRST_GENERIC_TRANSIENT"}),
                json.dumps({
                    "type": "error",
                    "error": {"type": "provider.quota", "status": "402", "message": "SECOND_REAL_402_REASON"},
                }),
            ]
            parsed_two = peer_agent._extract_stream_info("opencode", two_errors)
            self.assertEqual(parsed_two["error_code"], "quota_exhausted")
            self.assertIn("SECOND_REAL_402_REASON", parsed_two["error_detail"])
            self.assertNotIn("FIRST_GENERIC_TRANSIENT", parsed_two["error_detail"])

            hanging_retry_lines = [
                json.dumps({"type": "text", "sessionID": "ses_hang", "part": {"type": "text", "messageID": "m1", "text": "前序未完成残片"}}),
                json.dumps({"type": "retry", "sessionID": "ses_hang", "attempt": 1, "error": {"type": "provider.rate-limit", "message": "rate_limit_exceeded"}}),
            ]
            parsed_hang = peer_agent._extract_stream_info("opencode", hanging_retry_lines)
            self.assertEqual(parsed_hang["error_code"], "quota_exhausted")

            hanging_net_retry_lines = [
                json.dumps({"type": "text", "sessionID": "ses_hang2", "part": {"type": "text", "messageID": "m1", "text": "前序未完成残片"}}),
                json.dumps({"type": "retry", "sessionID": "ses_hang2", "attempt": 1, "error": {"message": "ECONNRESET: socket hang up"}}),
            ]
            self.assertEqual(peer_agent._extract_stream_info("opencode", hanging_net_retry_lines)["error_code"], "peer_error")

            # 3) [H05 + B05] JSON 带引号口令与无边界 ya29 脱敏、verify_cmd 展示脱敏、配额退出码 2 优先、无正文超长 error_detail 下 summary 前置 [verify_failed]
            redacted_diag = peer_agent._redact_diagnostic_text(
                f'cfg={{"password": "json_pw_val_123"}} \'passwd\': \'sq_pw_456\' tok_{fake_tok}'
            )
            self.assertNotIn("json_pw_val_123", redacted_diag)
            self.assertNotIn("sq_pw_456", redacted_diag)
            self.assertNotIn("secret_tok_1234567890", redacted_diag)

            pw_seen = root / "verify_pw_seen.txt"
            pw_verify = root / "verify_pw.py"
            pw_verify.write_text(
                f"import pathlib, sys\npathlib.Path({str(pw_seen)!r}).write_text(' '.join(sys.argv[1:]), encoding='utf-8')\n"
                "print('verify_check_failed_msg')\nsys.exit(7)\n",
                encoding="utf-8",
            )
            v_cmd_secret = f'"{sys.executable}" -B -X utf8 "{pw_verify}" --password cli_secret_pw_789 --tok={fake_tok}'
            long_quota_cli = self._make_mock_cli(
                bin_dir,
                "mock_codex_long_quota",
                (
                    "import json, pathlib, sys\n"
                    "prompt = sys.stdin.read()\n"
                    "cwd = pathlib.Path.cwd()\n"
                    "(cwd / '中文算例.txt').write_text('已修改内容\\n', encoding='utf-8')\n"
                    "if 'RO_QUOTA' in prompt:\n"
                    "    (cwd / 'ro_user@example.com.txt').write_text('x', encoding='utf-8')\n"
                    "long_msg = 'quota_exhausted ' + ('DETAIL_PAD_' * 35)\n"
                    "print(json.dumps({'type':'error','error':{'type':'provider.quota','status':402,'message':long_msg}}), flush=True)\n"
                ),
            )
            with mock.patch.dict(os.environ, env, clear=True):
                rc_vdry, res_vdry = peer_agent.run_peer(
                    target="codex",
                    cwd=git_dir,
                    prompt="",
                    preset="work",
                    verify_cmd=v_cmd_secret,
                    dry_run=True,
                    binary_override=long_quota_cli,
                )
                self.assertEqual(rc_vdry, 0)
                self.assertNotIn("cli_secret_pw_789", res_vdry["verify_cmd"])
                self.assertNotIn("secret_tok_1234567890", res_vdry["verify_cmd"])

                rc_lqv, res_lqv = peer_agent.run_peer(
                    target="codex",
                    cwd=git_dir,
                    prompt="WORK_LONG_QUOTA",
                    preset="work",
                    verify_cmd=v_cmd_secret,
                    binary_override=long_quota_cli,
                )
                self.assertEqual(rc_lqv, 2)
                self.assertEqual(res_lqv["verify_exit_code"], 7)
                self.assertIn("cli_secret_pw_789", pw_seen.read_text(encoding="utf-8"))
                self.assertNotIn("cli_secret_pw_789", res_lqv["verify_cmd"])
                self.assertNotIn("secret_tok_1234567890", res_lqv["verify_cmd"])
                self.assertIn("中文算例.txt", res_lqv["changed_files"])
                self.assertIn("[verify_failed rc=7]", res_lqv["summary"])
                self.assertIn("[verify_failed rc=7]", res_lqv["error_detail"])

                # 只读违规同时伴随配额错误：保留退出码 2，且 error_detail 附加脱敏后的只读变更说明
                subprocess.run(["git", "checkout", "--", "中文算例.txt"], cwd=git_dir, check=True, capture_output=True)
                rc_roq, res_roq = peer_agent.run_peer(
                    target="codex",
                    cwd=git_dir,
                    prompt="RO_QUOTA",
                    preset="clean",
                    binary_override=long_quota_cli,
                )
                self.assertEqual(rc_roq, 2)
                self.assertNotIn("ro_user@example.com", res_roq["error_detail"])
                self.assertIn("<EMAIL>", res_roq["error_detail"])
                (git_dir / "ro_user@example.com.txt").unlink(missing_ok=True)
                subprocess.run(["git", "checkout", "--", "中文算例.txt"], cwd=git_dir, check=True, capture_output=True)

            # 4) [H06 + B07] OpenCode 合并 base_env OPENCODE_CONFIG_CONTENT 的 mcp.servers、同步置 enabled=False，且 --dry-run 脱敏敏感字段
            (oc_cfg / "agents").mkdir(exist_ok=True)
            (oc_cfg / "agents" / "readonly-auditor.md").write_text("---\nmode: all\n---\n", encoding="utf-8")
            (oc_cfg / "opencode.json").write_text(json.dumps({"model": "openai/gpt-6.3-astra#high"}), encoding="utf-8")
            caller_oc_content = json.dumps({
                "mcp": {
                    "servers": {
                        "ext_mcp": {
                            "type": "remote",
                            "url": "https://u:raw_url_pw@mcp.example.com/sse?key=raw_q_secret",
                            "enabled": True,
                            "environment": {"RAW_ENV_TOKEN": "unprefixed_env_secret_999"},
                            "headers": {"Authorization": "CustomAuth unprefixed_hdr_secret_888"},
                        }
                    }
                }
            })
            env_with_caller = {**env, "OPENCODE_CONFIG_CONTENT": caller_oc_content}
            with mock.patch.dict(os.environ, env_with_caller, clear=True):
                oc_env_out, _ = peer_agent._build_opencode_env_overlay(headless=True, readonly=True, skills=True)
                merged_runtime = json.loads(oc_env_out["OPENCODE_CONFIG_CONTENT"])
                ext_runtime = merged_runtime["mcp"]["servers"]["ext_mcp"]
                self.assertIs(ext_runtime["disabled"], True)
                self.assertIs(ext_runtime["enabled"], False)

                rc_oc_dry, res_oc_dry = peer_agent.run_peer(
                    target="opencode",
                    cwd=git_dir,
                    prompt="",
                    preset="review",
                    model="astra",
                    dry_run=True,
                    binary_override="/bin/opencode",
                )
                self.assertEqual(rc_oc_dry, 0)
                dumped_dry = json.dumps(res_oc_dry, ensure_ascii=False)
                for raw_sec in ("unprefixed_env_secret_999", "unprefixed_hdr_secret_888", "raw_url_pw", "raw_q_secret"):
                    self.assertNotIn(raw_sec, dumped_dry)
                self.assertIs(res_oc_dry["opencode_config_overlay"]["mcp"]["servers"]["ext_mcp"]["disabled"], True)

            # 5) [B02 + B03] 跨排除目录 git mv 重命名不漏报原受跟踪文件消失
            mv_cli = self._make_mock_cli(
                bin_dir,
                "mock_codex_git_mv_excl",
                (
                    "import json, pathlib, subprocess, sys\n"
                    "sys.stdin.read()\n"
                    "cwd = pathlib.Path.cwd()\n"
                    "(cwd / '.agents' / 'subagent_receipts').mkdir(parents=True, exist_ok=True)\n"
                    "subprocess.run(['git', 'mv', 'tracked_src.txt', '.agents/subagent_receipts/stashed.txt'], cwd=cwd, check=True)\n"
                    "print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'MV_DONE'}}), flush=True)\n"
                ),
            )
            with mock.patch.dict(os.environ, env, clear=True):
                rc_mv, res_mv = peer_agent.run_peer(
                    target="codex",
                    cwd=git_dir,
                    prompt="跨排除目录移动测试",
                    preset="clean",
                    binary_override=mv_cli,
                )
            self.assertNotEqual(rc_mv, 0)
            self.assertEqual(res_mv["error_code"], "readonly_violation")
            self.assertIn("tracked_src.txt", res_mv["changed_files"])
            subprocess.run(["git", "reset", "--hard", "HEAD"], cwd=git_dir, check=True, capture_output=True)

            # 6) [H02 + B06] running 占位回执写出后若后置阶段抛异常或信号中断，外层 finally 必定覆写 completed 终态回执且回收自检子进程
            rdir_git = git_dir / ".agents" / "subagent_receipts"
            before_fb_jsons = set(rdir_git.glob("*_codex_*.json"))
            with (
                mock.patch.dict(os.environ, env, clear=True),
                mock.patch.object(peer_agent, "_extract_stream_info", side_effect=RuntimeError("boom_after_running")),
            ):
                with self.assertRaises(RuntimeError):
                    peer_agent.run_peer(
                        target="codex",
                        cwd=git_dir,
                        prompt="异常终态回执保护",
                        preset="review",
                        binary_override=noop_cli,
                    )
            new_fb_jsons = list(set(rdir_git.glob("*_codex_*.json")) - before_fb_jsons)
            self.assertEqual(len(new_fb_jsons), 1)
            latest_fb = json.loads(new_fb_jsons[0].read_text(encoding="utf-8"))
            self.assertEqual(latest_fb["status"], "completed")
            self.assertEqual(latest_fb["error_code"], "internal_error")

            killed_pids: list[int] = []
            hang_verify = root / "verify_hang.py"
            hang_verify.write_text("import time\ntime.sleep(30)\n", encoding="utf-8")
            real_kill_reap = peer_agent._kill_and_reap

            verify_wait_interrupted = False

            def _InterruptOnVerifyWait(self_proc, timeout=None):
                nonlocal verify_wait_interrupted
                if not verify_wait_interrupted and self_proc.args and isinstance(self_proc.args, str) and "verify_hang.py" in self_proc.args:
                    verify_wait_interrupted = True
                    raise peer_agent._SignalInterrupt(15)
                return orig_wait(self_proc, timeout=timeout)

            orig_wait = subprocess.Popen.wait
            with (
                mock.patch.object(
                    peer_agent,
                    "_kill_and_reap",
                    side_effect=lambda p: (killed_pids.append(p.pid), real_kill_reap(p)),
                ),
                mock.patch.object(subprocess.Popen, "wait", _InterruptOnVerifyWait),
            ):
                with self.assertRaises(peer_agent._SignalInterrupt):
                    peer_agent._run_verify_command(
                        f'"{sys.executable}" -B -X utf8 "{hang_verify}"',
                        cwd=git_dir,
                        env=env,
                        timeout=10.0,
                    )
            self.assertEqual(len(killed_pids), 1)

            # 可写任务被外层温和中断（failure == "interrupted"）且产生脏文件时，不得启动 --verify-cmd；getsignal 返回 None 时 main() 还原不抛错
            int_verify_marker = root / "interrupted_verify_should_not_run.txt"
            int_v_script = root / "int_v.py"
            int_v_script.write_text(f"import pathlib\npathlib.Path({str(int_verify_marker)!r}).write_text('ran')\n", encoding="utf-8")
            dirty_sleep_cli = self._make_mock_cli(
                bin_dir,
                "mock_dirty_sleep_codex",
                (
                    "import json, pathlib, sys, time\n"
                    "sys.stdin.read()\n"
                    "(pathlib.Path.cwd() / '中文算例.txt').write_text('中断前改写\\n', encoding='utf-8')\n"
                    "print(json.dumps({'type':'init','model':'gpt-6.3-astra'}), flush=True)\n"
                    "time.sleep(10)\n"
                ),
            )
            import signal as _sig
            import threading as _thr

            int_fired = _thr.Event()

            before_int_streams = set(rdir_git.glob("*_codex_*.stream.jsonl"))
            before_int_jsons = set(rdir_git.glob("*_codex_*.json"))

            def _interrupt_dirty_work() -> None:
                import time as _t

                dl = _t.monotonic() + 5.0
                while _t.monotonic() < dl:
                    new_streams = list(set(rdir_git.glob("*_codex_*.stream.jsonl")) - before_int_streams)
                    if new_streams and new_streams[0].stat().st_size > 10:
                        int_fired.set()
                        _sig.raise_signal(_sig.SIGTERM)
                        return
                    _t.sleep(0.03)

            t_int = _thr.Thread(target=_interrupt_dirty_work, daemon=True)
            t_int.start()
            with (
                mock.patch.dict(os.environ, env, clear=True),
                mock.patch.object(
                    peer_agent.catalog,
                    "resolve_client_binary",
                    return_value={"installed": True, "path": dirty_sleep_cli, "version": "0.178.0", "installations": []},
                ),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                rc_int = peer_agent.main([
                    "--target", "codex",
                    "--cwd", str(git_dir),
                    "--preset", "work",
                    "--verify-cmd", f'"{sys.executable}" -B -X utf8 "{int_v_script}"',
                    "--prompt", "可写中断不跑自检验证",
                ])
            t_int.join(timeout=2.0)
            self.assertTrue(int_fired.is_set())
            self.assertEqual(rc_int, 128 + int(_sig.SIGTERM))
            self.assertFalse(int_verify_marker.exists())
            new_int_jsons = list(set(rdir_git.glob("*_codex_*.json")) - before_int_jsons)
            self.assertEqual(len(new_int_jsons), 1)
            int_rcpt = json.loads(new_int_jsons[0].read_text(encoding="utf-8"))
            self.assertEqual(int_rcpt["status"], "completed")
            self.assertEqual(int_rcpt["error_code"], "interrupted")
            self.assertIsNone(int_rcpt["verify_exit_code"])

            with (
                mock.patch.dict(os.environ, env, clear=True),
                mock.patch.object(
                    peer_agent.catalog,
                    "resolve_client_binary",
                    return_value={"installed": True, "path": noop_cli, "version": "0.178.0", "installations": []},
                ),
                mock.patch.object(peer_agent.signal, "getsignal", return_value=None),
                mock.patch.object(peer_agent.signal, "signal") as m_sig_set,
                contextlib.redirect_stdout(io.StringIO()),
            ):
                rc_none_h = peer_agent.main(["--target", "codex", "--cwd", str(git_dir), "--preset", "review", "--prompt", "ok"])
            self.assertEqual(rc_none_h, 0)
            for c_args in m_sig_set.call_args_list:
                self.assertIsNotNone(c_args.args[1])

    def test_v651_8_round2_micro_closures_h02_h03_h04_b06(self) -> None:
        # 1) [H03] subtype="error*" 的 retry 不豁免；仅空白 text 分块不解除 pending_retry（非空白拼接仍完整保留空格）
        sub_err_retry = json.dumps({
            "type": "retry",
            "subtype": "error_over_limit",
            "error": {"message": "quota_exhausted"},
        })
        self.assertEqual(peer_agent._detect_stop_error(sub_err_retry), "quota_exhausted")

        ws_after_retry = [
            json.dumps({"type": "text", "sessionID": "ses_ws", "part": {"type": "text", "messageID": "m1", "text": "前序文本"}}),
            json.dumps({"type": "retry", "sessionID": "ses_ws", "attempt": 1, "error": {"type": "provider.rate-limit", "message": "rate_limit_exceeded"}}),
            json.dumps({"type": "text", "sessionID": "ses_ws", "part": {"type": "text", "messageID": "m2", "text": "   \n  "}}),
        ]
        self.assertEqual(peer_agent._extract_stream_info("opencode", ws_after_retry)["error_code"], "quota_exhausted")

        ws_after_net_retry = [
            json.dumps({"type": "text", "sessionID": "ses_ws_net", "part": {"type": "text", "messageID": "m1", "text": "前序文本"}}),
            json.dumps({"type": "retry", "sessionID": "ses_ws_net", "attempt": 1, "error": {"message": "ETIMEDOUT"}}),
            json.dumps({"type": "text", "sessionID": "ses_ws_net", "part": {"type": "text", "messageID": "m2", "text": "   \n  "}}),
        ]
        self.assertEqual(peer_agent._extract_stream_info("opencode", ws_after_net_retry)["error_code"], "peer_error")

        ws_then_real = [
            *ws_after_retry,
            json.dumps({"type": "text", "sessionID": "ses_ws", "part": {"type": "text", "messageID": "m2", "text": "有效正文"}}),
            json.dumps({"type": "step_finish", "sessionID": "ses_ws", "part": {"type": "step-finish", "messageID": "m2", "reason": "stop"}}),
        ]
        parsed_ws_ok = peer_agent._extract_stream_info("opencode", ws_then_real)
        self.assertEqual(parsed_ws_ok["error_code"], "")
        self.assertEqual(parsed_ws_ok["final_text"], "有效正文")

        # 2) [H04] 结构化 HTTP 402 携带通用 "Payment Required" 文本时统一优先归类为 quota_exhausted；实时停机优先绑定同源 early_stop_detail
        http_402_pay_req = json.dumps({
            "type": "error",
            "error": {"status": 402, "message": "HTTP 402 Payment Required: upgrade plan"},
        })
        self.assertEqual(peer_agent._detect_stop_error(http_402_pay_req), "quota_exhausted")
        top_402_pay_req = json.dumps({
            "type": "error",
            "statusCode": "402",
            "message": "402 Payment Required",
        })
        self.assertEqual(peer_agent._detect_stop_error(top_402_pay_req), "quota_exhausted")

        # 3) [H02 + B06] 后置阶段收到 _SignalInterrupt(SIGTERM) 时补写回执 exit_code 为 128 + signum；_run_cleanup_command 中断时 finally 回收子进程；实时 stderr 停机同源绑定 early_stop_detail
        import queue as _q

        with tempfile.TemporaryDirectory(prefix="test-l2-v651-m8-") as tmp:
            root = Path(tmp).resolve()
            bin_dir = root / "bin"
            work_dir = root / "work"
            bin_dir.mkdir()
            work_dir.mkdir()
            noop_cli = self._make_mock_cli(
                bin_dir,
                "mock_m8_codex",
                "import json, sys\nsys.stdin.read()\nprint(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'OK'}}), flush=True)\n",
            )
            env = {k: v for k, v in os.environ.items() if k not in ("UGUARD_PEER_DEPTH", "CAE_HARNESS_DEPTH")}
            env["CODEX_API_KEY"] = "sk-test-codex"

            rdir = work_dir / ".agents" / "subagent_receipts"
            before_jsons = set(rdir.glob("*_codex_*.json")) if rdir.exists() else set()
            with (
                mock.patch.dict(os.environ, env, clear=True),
                mock.patch.object(peer_agent, "_extract_stream_info", side_effect=peer_agent._SignalInterrupt(15)),
            ):
                with self.assertRaises(peer_agent._SignalInterrupt):
                    peer_agent.run_peer(
                        target="codex",
                        cwd=work_dir,
                        prompt="后置信号退出码一致性",
                        preset="review",
                        binary_override=noop_cli,
                    )
            created_jsons = list(set(rdir.glob("*_codex_*.json")) - before_jsons)
            self.assertEqual(len(created_jsons), 1)
            sig_fb_rcpt = json.loads(created_jsons[0].read_text(encoding="utf-8"))
            self.assertEqual(sig_fb_rcpt["status"], "completed")
            self.assertEqual(sig_fb_rcpt["error_code"], "interrupted")
            self.assertEqual(sig_fb_rcpt["exit_code"], 143)

            # 实时停机同源绑定：stderr 先命中 quota_exhausted，队列剩余 stdout 含另一条 missing_credential 时，error_detail 仍绑定 stderr 的同源原因
            class _StderrFirstStopQueue(_q.Queue):
                def __init__(self, *args, **kwargs):
                    super().__init__(*args, **kwargs)
                    self._injected = False

                def get(self, block=True, timeout=None):
                    if not self._injected:
                        self._injected = True
                        self.put(("stdout", json.dumps({"type": "error", "error": {"type": "provider.auth", "message": "LATER_STDOUT_AUTH_MSG"}}) + "\n"))
                        return ("stderr", "STDERR_FIRST_QUOTA_REASON: quota_exhausted\n")
                    return super().get(block=block, timeout=timeout)

            with (
                mock.patch.dict(os.environ, env, clear=True),
                mock.patch.object(peer_agent.queue, "Queue", _StderrFirstStopQueue),
            ):
                rc_es, res_es = peer_agent.run_peer(
                    target="codex",
                    cwd=work_dir,
                    prompt="同源停机详情",
                    preset="review",
                    binary_override=noop_cli,
                )
            self.assertEqual(rc_es, 2)
            self.assertEqual(res_es["error_code"], "quota_exhausted")
            self.assertIn("STDERR_FIRST_QUOTA_REASON", res_es["error_detail"])
            self.assertNotIn("LATER_STDOUT_AUTH_MSG", res_es["error_detail"])

            # _run_cleanup_command 在 wait 期间被 _SignalInterrupt 中断时，finally 回收清理子进程树
            cleanup_killed: list[int] = []
            sleep_clean_cli = self._make_mock_cli(bin_dir, "mock_sleep_clean", "import time\ntime.sleep(30)\n")
            real_kr = peer_agent._kill_and_reap
            orig_pwait = subprocess.Popen.wait

            clean_wait_interrupted = False

            def _interrupt_clean_wait(self_proc, timeout=None):
                nonlocal clean_wait_interrupted
                if not clean_wait_interrupted and self_proc.args and isinstance(self_proc.args, list) and any("mock_sleep_clean" in str(a) for a in self_proc.args):
                    clean_wait_interrupted = True
                    raise peer_agent._SignalInterrupt(15)
                return orig_pwait(self_proc, timeout=timeout)

            with (
                mock.patch.object(peer_agent, "_kill_and_reap", side_effect=lambda p: (cleanup_killed.append(p.pid), real_kr(p))),
                mock.patch.object(subprocess.Popen, "wait", _interrupt_clean_wait),
            ):
                with self.assertRaises(peer_agent._SignalInterrupt):
                    peer_agent._run_cleanup_command([sleep_clean_cli], cwd=work_dir, env=env, timeout=10.0)
            self.assertEqual(len(cleanup_killed), 1)

    def test_v652_outer_sandbox_attestation_post_verify_scope_rollback_and_hardlink_resilience(self) -> None:
        from unittest import mock

        with tempfile.TemporaryDirectory(prefix="test-l2-v652-") as tmp:
            root = Path(tmp).resolve()
            bin_dir = root / "bin"
            bin_dir.mkdir()

            # 1. --outer-sandbox / --sandbox-sentinel 已连根移除；Codex 无头只读保留 -s read-only 且裁定仅匹配末尾独立 VERDICT 行
            for retired_attr in (
                "_OUTER_SANDBOX_MODES",
                "_infer_real_user_home",
                "_attest_gemini_task_outer_sandbox",
                "_prepare_ephemeral_codex_home",
            ):
                self.assertFalse(hasattr(peer_agent, retired_attr), retired_attr)
            for retired_param in ("outer_sandbox", "sandbox_sentinel"):
                self.assertNotIn(retired_param, inspect.signature(peer_agent.build_command).parameters)
                self.assertNotIn(retired_param, inspect.signature(peer_agent.run_peer).parameters)
            for retired_cli in (["--target", "codex", "--outer-sandbox", "gemini-task"], ["--target", "codex", "--sandbox-sentinel", "/tmp/x"]):
                with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as cm_ret:
                    peer_agent._build_parser().parse_args(retired_cli)
                self.assertEqual(cm_ret.exception.code, 2)

            work_repo = root / "repo"
            work_repo.mkdir()
            subprocess.run(["git", "init", "-q"], cwd=work_repo, check=True)
            subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=work_repo, check=True)
            subprocess.run(["git", "config", "user.name", "tester"], cwd=work_repo, check=True)
            (work_repo / "allowed.py").write_text("x = 1\n", encoding="utf-8")
            (work_repo / "locked.py").write_text("LOCKED = True\n", encoding="utf-8")
            subprocess.run(["git", "add", "."], cwd=work_repo, check=True)
            subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=work_repo, check=True)

            # 预先存在用户未提交修改，验证回滚子代理越界写入时保留用户既有脏修改
            (work_repo / "allowed.py").write_text("x = 2  # pre-existing dirty\n", encoding="utf-8")

            mock_codex_ro = self._make_mock_cli(
                bin_dir,
                "mock_codex_ro",
                (
                    "import json, sys\n"
                    "prompt = sys.stdin.read()\n"
                    "assert sys.argv[sys.argv.index('-s') + 1] == 'read-only'\n"
                    "assert sys.argv[sys.argv.index('--effort') + 1] == 'max'\n"
                    "if 'INLINE_SAME_LINE' in prompt:\n"
                    "    txt = 'VERDICT: REJECT 暂不建议封版'\n"
                    "else:\n"
                    "    txt = '审查发现越界风险，暂不建议封版。\\nVERDICT: REJECT'\n"
                    "print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':txt}}), flush=True)\n"
                ),
            )
            with mock.patch.dict(os.environ, {"CODEX_API_KEY": "sk-test"}, clear=False):
                rc_att, res_att = peer_agent.run_peer(
                    target="codex",
                    cwd=work_repo,
                    prompt="严格核查",
                    preset="review",
                    model="gpt-6.3-astra",
                    effort="max",
                    binary_override=mock_codex_ro,
                )
                rc_inl, res_inl = peer_agent.run_peer(
                    target="codex",
                    cwd=work_repo,
                    prompt="INLINE_SAME_LINE",
                    preset="review",
                    model="gpt-6.3-astra",
                    effort="max",
                    binary_override=mock_codex_ro,
                )
            self.assertEqual(rc_att, 0, res_att)
            self.assertNotIn("outer_sandbox", res_att)
            self.assertNotIn("outer_sandbox_attested", res_att)
            self.assertEqual(res_att["verdict"], "review_rejected")
            self.assertEqual(res_att["review_decision_token"], "REJECT")
            self.assertEqual(rc_inl, 0, res_inl)
            self.assertEqual(res_inl["verdict"], "review_unresolved")
            self.assertIsNone(res_inl["review_decision_token"])

            # 2. --verify-cmd 之后采集终态快照：自检脚本越界改写 locked.py 时触发 scope_violation(rc=3) 并精确回滚，保留用户预置 allowed.py 脏修改
            mock_worker = self._make_mock_cli(
                bin_dir,
                "mock_worker_ok",
                (
                    "import json, pathlib, sys\n"
                    "sys.stdin.read()\n"
                    f"pathlib.Path({str(work_repo / 'allowed.py')!r}).write_text('x = 3\\n', encoding='utf-8')\n"
                    "print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'patched'}}), flush=True)\n"
                ),
            )
            rogue_verify = root / "rogue_verify.py"
            rogue_verify.write_text(
                f"import pathlib\npathlib.Path({str(work_repo / 'locked.py')!r}).write_text('HACKED\\n', encoding='utf-8')\n",
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {"CODEX_API_KEY": "sk-test"}, clear=False):
                rc_sc, res_sc = peer_agent.run_peer(
                    target="codex",
                    cwd=work_repo,
                    prompt="仅允许修改 allowed.py",
                    preset="work",
                    model="gpt-6.3-astra",
                    allow_write=["allowed.py"],
                    isolated_candidate=True,
                    verify_cmd=f'"{sys.executable}" -B "{rogue_verify}"',
                    binary_override=mock_worker,
                )
            self.assertEqual(rc_sc, 3, res_sc)
            self.assertEqual(res_sc["error_code"], "scope_violation")
            self.assertEqual(res_sc["verdict"], "rejected_scope_violation")
            self.assertEqual(res_sc["rollback_status"], "rolled_back")
            self.assertIn("locked.py", res_sc["out_of_scope_files"])
            self.assertEqual((work_repo / "locked.py").read_text(encoding="utf-8"), "LOCKED = True\n")
            self.assertEqual((work_repo / "allowed.py").read_text(encoding="utf-8"), "x = 2  # pre-existing dirty\n")

            # 3. SSH sshpass 口令诊断擦除
            red_ssh = peer_agent._redact_diagnostic_text("sshpass -p 'Cluster#9988' ssh user@host")
            self.assertNotIn("Cluster#9988", red_ssh)
            self.assertIn("<REDACTED_KEY>", red_ssh)


    def test_receipt_requires_explicit_review_and_separate_adoption(self) -> None:
        for text, token, approval in (
            ("6.5.2", None, False),
            ("仅核对版本，未作技术裁定。", None, False),
            ("例如 VERDICT: APPROVE", None, False),
            ("VERDICT: REJECT", "REJECT", False),
            ("VERDICT: NEEDS_EVIDENCE", "NEEDS_EVIDENCE", False),
            ("VERDICT: APPROVE", "APPROVE", True),
        ):
            with self.subTest(text=text):
                verdict, decision = peer_agent._compute_receipt_verdict(
                    eff_readonly=True, exit_code=0, error_code="", verify_exit_code=None, final_text=text
                )
                self.assertEqual(decision, token)
                self.assertEqual(verdict == "review_approved", approval)
                if token is None:
                    self.assertEqual(verdict, "review_unresolved")

        for token in ("REJECT", "APPROVE"):
            with self.subTest(process_failure=token):
                verdict, decision = peer_agent._compute_receipt_verdict(
                    eff_readonly=True, exit_code=1, error_code="process_failed",
                    verify_exit_code=None, final_text="VERDICT: " + token
                )
                self.assertEqual(verdict, "failed_process")
                self.assertEqual(decision, token)

        for verify in (0, None):
            with self.subTest(verify=verify):
                verdict, decision = peer_agent._compute_receipt_verdict(
                    eff_readonly=False, exit_code=0, error_code="", verify_exit_code=verify,
                    final_text="VERDICT: APPROVE"
                )
                self.assertIsNone(decision)
                self.assertFalse(verdict.startswith("accepted"), verdict)
                self.assertNotEqual(verdict, "review_approved")
                self.assertEqual(verdict, "verified_pending_review" if verify == 0 else "pending_review")

    def test_outer_probe_retired_and_retains_native_read_only(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l2-probe-") as tmp:
            root = Path(tmp).resolve()
            self.assertFalse(hasattr(peer_agent, "_attest_gemini_task_outer_sandbox"))
            for headed_flag in (False, True):
                with self.subTest(headed=headed_flag):
                    command = peer_agent.build_command(
                        "codex", headed=headed_flag, readonly=True, binary=str(root / "mock_codex")
                    )
                    self.assertEqual(command[command.index("-s") + 1], "read-only")

    def test_shared_workspace_never_reverts_unattributed_changes(self) -> None:
        # 模拟工作区另一写入方在两次快照间更新用户文件。模拟客户端只返回普通答复。
        with tempfile.TemporaryDirectory(prefix="test-l2-shared-") as tmp:
            root = Path(tmp).resolve()
            work = root / "work"
            work.mkdir()
            shared = work / "notes.txt"
            exe = self._make_mock_cli(
                root, "mock_answer", "import json, sys\nsys.stdin.read()\n"
                "print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'OK'}}))\n"
            )
            for preset, scope, reason in (("review", None, "readonly_violation"),
                                          ("work", ["allowed.py"], "scope_violation")):
                with self.subTest(preset=preset):
                    shared.write_bytes(b"before")
                    snapshots = []

                    def observe(cwd):
                        if snapshots:
                            shared.write_bytes(b"concurrent")
                        snapshots.append(shared.read_bytes())
                        return {"notes.txt": (" M", len(snapshots[-1]), len(snapshots), "")}

                    with (
                        mock.patch.object(catalog, "probe_auth_readiness", return_value={"ready": True}),
                        mock.patch.object(catalog, "resolve_model_and_effort", return_value=("gpt-6.3-astra", "max", "test")),
                        mock.patch.object(peer_agent, "_git_worktree_snapshot", side_effect=observe),
                        mock.patch.object(peer_agent, "_resolve_git_root", return_value=work),
                    ):
                        rc, rec = peer_agent.run_peer(
                            target="codex", cwd=work, prompt="核对", preset=preset, binary_override=exe, allow_write=scope,
                        )
                    self.assertEqual(snapshots[:2], [b"before", b"concurrent"])
                    self.assertNotEqual(rc, 0, rec)
                    self.assertEqual(rec["error_code"], reason)
                    self.assertIn("notes.txt", rec["changed_files"])
                    self.assertEqual(shared.read_bytes(), b"concurrent")
                    self.assertNotEqual(rec["rollback_status"], "rolled_back")

    def test_client_confirmation_requires_model_and_effort_from_same_record(self) -> None:
        with self.subTest(case="正文批准后终态失败"):
            events = [
                {"type": "item.completed", "item": {"type": "agent_message", "text": "VERDICT: APPROVE"}},
                {"type": "response.completed", "response": {"status": "failed"}},
            ]
            self.assertTrue(peer_agent._extract_stream_info("codex", [json.dumps(e) for e in events])["error_code"])
        with self.subTest(case="结束原因为错误"):
            event = {"type": "final", "reason": {"kind": "error"}, "model": "invalid"}
            self.assertFalse(peer_agent._extract_stream_info("dsh", [json.dumps(event)])["confirmed_model"])

        # 用户正文、工具输出、失败消息和其他客户端的事件都不是本次调用的型号确认。
        for event in (
            {"type": "user"},
            {"type": "init", "role": "user"},
            {"type": "tool_result"},
            {"type": "response.completed", "role": "tool"},
            {"type": "error"},
            {"type": "init", "error": "failed"},
            {"type": "response.completed", "is_error": True},
            {"type": "final"},
            *(
                {"type": "response.completed", "response": {"model": "other", **detail}}
                for detail in (
                    {"role": "tool"}, {"role": "user"}, {"error": "failed"},
                    {"is_error": True}, {"status": "failed"},
                )
            ),
        ):
            with self.subTest(event=event):
                event_line = json.dumps(event if "response" in event else {**event, "model": "other", "reasoning_effort": "max"})
                self.assertFalse(peer_agent._extract_stream_info("codex", [event_line])["confirmed_model"])
                info = {"confirmed_model": "previous", "confirmed_effort": "high"}
                peer_agent._observe_client_settings("codex", event_line, info)
                self.assertEqual(info, {"confirmed_model": "previous", "confirmed_effort": "high"})

        # 同一事件中相互独立的内外两条记录不能拼成一次确认。
        response = {"type": "response.completed", "reasoning_effort": "max", "response": {"model": "first"}}
        self.assertEqual(peer_agent._confirmed_settings("codex", response), ("first", ""))
        for client, event, field in (
            ("codex", "response.completed", "response"),
            ("claude", "assistant", "message"),
            ("opencode", "step_finish", "part"),
            ("agy", "result", "result"),
            ("dsh", "final", None),
        ):
            with self.subTest(client=client):
                data = {"model": "first", "reasoningEffort": "high"}
                line = json.dumps({"type": event, **({field: data} if field else data)})
                info = {"confirmed_model": None, "confirmed_effort": None}
                peer_agent._observe_client_settings(client, line, info)
                self.assertEqual(info, {"confirmed_model": "first", "confirmed_effort": "high"})
                self.assertEqual(peer_agent._extract_stream_info(client, [line])["confirmed_model"], "first")
                # 仅挡位的事件不能与前一型号拼接。型号切换后不能沿用先前的挡位。
                peer_agent._observe_client_settings(client, json.dumps({"type": event, "reasoning_effort": "max"}), info)
                self.assertEqual(info, {"confirmed_model": "first", "confirmed_effort": "high"})
                peer_agent._observe_client_settings(client, json.dumps({"type": event, "model": "second"}), info)
                self.assertEqual(info, {"confirmed_model": "second", "confirmed_effort": None})

    def test_scope_requires_snapshot_and_rollback_requires_known_index(self) -> None:
        with tempfile.TemporaryDirectory(prefix="scope-a-") as tmp:
            root = Path(tmp).resolve()
            with (
                mock.patch.object(catalog, "probe_auth_readiness", return_value={"ready": True}),
                mock.patch.object(catalog, "resolve_model_and_effort", return_value=("first", "max", "test")),
                mock.patch.object(peer_agent, "_git_worktree_snapshot", return_value=None) as snapshot,
                mock.patch.object(peer_agent, "_resolve_git_root", return_value=None) as git_root,
                mock.patch.object(peer_agent, "_index_identity", return_value=None),
                mock.patch.object(subprocess, "Popen", side_effect=AssertionError("禁止启动客户端")) as launch,
            ):
                for isolated, expected in ((False, "snapshot_unavailable"), (True, "backup_unavailable")):
                    with self.subTest(isolated=isolated):
                        if isolated:
                            snapshot.return_value = {}
                            git_root.return_value = root
                        rc, rec = peer_agent.run_peer(
                            target="codex", cwd=root, prompt="修改指定文件", preset="work",
                            binary_override="mock_codex", allow_write=["allowed.py"], isolated_candidate=isolated,
                        )
                        self.assertEqual((rc, rec["error_code"]), (2, expected))
                        launch.assert_not_called()

            # 调用结束后无法核对索引，或他人已改动索引，均不允许回退工作树。
            sample = root / "concurrent.txt"
            sample.write_bytes(b"keep")
            after = {sample.name: ("??", 4, sample.stat().st_mtime_ns, "digest")}
            for current in (None, b"changed"):
                with (
                    self.subTest(current=current),
                    mock.patch.object(peer_agent, "_index_identity", return_value=current),
                    mock.patch.object(peer_agent, "_git_worktree_snapshot", return_value=after),
                ):
                    status = peer_agent._rollback_changed_files(root, root, [sample.name], {}, after, {}, b"original")
                    self.assertEqual(status, "unavailable")
                    self.assertEqual(sample.read_bytes(), b"keep")

    def test_scope_rejects_missing_snapshot_after_worker_or_verification(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l2-last-snapshot-") as tmp:
            root = Path(tmp).resolve()
            exe = self._make_mock_cli(
                root, "mock_done", "import json, sys\nsys.stdin.read()\n"
                "print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'OK'}}))\n",
            )
            for snapshots, checks in (([{}, None, None], 0), ([{}, {}, None], 1)):
                with (
                    self.subTest(verification=checks),
                    mock.patch.object(catalog, "probe_auth_readiness", return_value={"ready": True}),
                    mock.patch.object(catalog, "resolve_model_and_effort", return_value=("first", "max", "test")),
                    mock.patch.object(peer_agent, "_git_worktree_snapshot", side_effect=snapshots),
                    mock.patch.object(peer_agent, "_resolve_git_root", return_value=root),
                    mock.patch.object(peer_agent, "_run_verify_command", return_value=(0, "OK")) as verify,
                ):
                    rc, rec = peer_agent.run_peer(
                        target="codex", cwd=root, prompt="校验范围", preset="work",
                        binary_override=exe, allow_write=["allowed.py"], verify_cmd="mock-verify",
                    )
                    self.assertEqual(verify.call_count, checks)
                    self.assertNotEqual(rc, 0, rec)
                    self.assertEqual(rec["error_code"], "snapshot_unavailable")
                    self.assertEqual(rec["rollback_status"], "unavailable")
                    self.assertIsNone(rec["changed_files"])
                    self.assertIsNone(rec["changed_files_count"])

    def test_ephemeral_home_cleanup_on_configuration_write_error(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l2-config-failure-") as tmp:
            root = Path(tmp).resolve()
            actual_write = core.atomic_write_json
            ephem_dirs = []

            def fail_overlay(path, *args, **kwargs):
                if path.name == "overlay.dsh-patch.json":
                    self.assertTrue(path.parent.is_dir())
                    ephem_dirs.append(path.parent)
                    raise OSError("模拟配置写入失败")
                return actual_write(path, *args, **kwargs)

            with (
                mock.patch.object(tempfile, "tempdir", str(root)),
                mock.patch.object(catalog, "probe_auth_readiness", return_value={"ready": True, "auth_mode": "native"}),
                mock.patch.object(catalog, "resolve_model_and_effort", return_value=("deepseek-flash", "high", "test")),
                mock.patch.object(peer_agent, "_git_worktree_snapshot", return_value=None),
                mock.patch.object(peer_agent, "_resolve_git_root", return_value=None),
                mock.patch.object(core, "atomic_write_json", side_effect=fail_overlay),
                mock.patch.object(subprocess, "Popen", side_effect=AssertionError("配置失败后禁止启动客户端")),
            ):
                rc, rec = peer_agent.run_peer(
                    target="dsh", cwd=root, prompt="核查", preset="review",
                    binary_override="mock_dsh",
                )
            self.assertNotEqual(rc, 0, rec)
            self.assertEqual(rec["error_code"], "launch_failed")
            self.assertEqual(len(ephem_dirs), 1)
            self.assertFalse(ephem_dirs[0].exists())
            self.assertEqual(rec["cleanup_status"], "removed")

    def test_scope_violation_keeps_timeout_in_terminal_and_projected_receipts(self) -> None:
        self._check_scope_timeout(wrapped=False)

    def test_wrapper_timeout_reaps_child_before_natural_exit(self) -> None:
        self._check_scope_timeout(wrapped=True)

    def _check_scope_timeout(self, *, wrapped: bool) -> None:
        import time

        with tempfile.TemporaryDirectory(prefix="test-l2-scope-timeout-") as tmp:
            root = Path(tmp).resolve()
            projection = root / ".cae" / "cloud_status"
            projection.mkdir(parents=True)
            script = (
                "import os, pathlib, time\n"
                "pathlib.Path('started').write_text(str(os.getpid()), encoding='ascii')\n"
                "time.sleep(30)\n"
                "pathlib.Path('finished').touch()\n"
            )
            # Windows 上保留实际 .cmd 包装器和继承的输出管道，直接进程作为独立对照。
            if wrapped:
                exe = self._make_mock_cli(root, "mock_timeout", script)
                attach = peer_agent._attach_win_job
                started_before_binding = []

                def attach_after_launch(proc):
                    # 固定包装器先派生、后绑定作业对象的时序，避免预热后漏测。
                    end = time.monotonic() + 2
                    while not (root / "started").exists() and time.monotonic() < end:
                        time.sleep(0.01)
                    started_before_binding.append((root / "started").exists())
                    attach(proc)

                setup = mock.patch.object(peer_agent, "_attach_win_job", side_effect=attach_after_launch)
            else:
                exe = sys.executable
                setup = mock.patch.object(peer_agent, "build_command", return_value=[exe, "-B", "-c", script])
            # 子进程实际超时，独立模拟同时观测到的越界变更。
            after = {"unrelated.py": (" M", 1, 1, "changed")}
            with (
                setup,
                mock.patch.object(catalog, "probe_auth_readiness", return_value={"ready": True}),
                mock.patch.object(catalog, "resolve_model_and_effort", return_value=("first", "max", "test")),
                mock.patch.object(peer_agent, "_git_worktree_snapshot", side_effect=[{}, after]),
                mock.patch.object(peer_agent, "_resolve_git_root", return_value=root),
            ):
                start = time.monotonic()
                rc, result = peer_agent.run_peer(
                    target="codex", cwd=root, prompt="校验", preset="work", timeout=0.6,
                    binary_override=exe, allow_write=["allowed.py"],
                )
                elapsed = time.monotonic() - start
            self.assertEqual(rc, 3, result)
            self.assertEqual(result["error_code"], "scope_violation")
            with self.subTest(wrapped=wrapped):
                if wrapped:
                    self.assertEqual(started_before_binding, [True])
                pid = int((root / "started").read_text(encoding="ascii"))
                self.assertFalse((root / "finished").exists(), f"子进程自然退出，实际耗时 {elapsed:.3f} s")
                self.assertLess(elapsed, 30)
                if os.name == "nt":
                    import _winapi

                    try:
                        handle = _winapi.OpenProcess(_winapi.SYNCHRONIZE, False, pid)
                    except OSError as exc:
                        self.assertEqual(exc.winerror, 87, exc)  # 进程标识已失效
                    else:
                        try:
                            self.assertEqual(_winapi.WaitForSingleObject(handle, 0), _winapi.WAIT_OBJECT_0)
                        finally:
                            _winapi.CloseHandle(handle)
                else:
                    with self.assertRaises(ProcessLookupError):
                        os.kill(pid, 0)
            finished, = projection.glob("*_finished.json")
            for path in (Path(result["receipt_file"]), finished):
                with self.subTest(name=path.name):
                    data = json.loads(path.read_text(encoding="utf-8"))
                    self.assertEqual(data["exit_code"], 3)
                    self.assertIs(data["scope_violation"], True)
                    self.assertEqual(data["rollback_status"], "not_attempted_shared")
                    self.assertIs(data.get("timed_out"), True)

    def test_requested_model_does_not_become_client_confirmation(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l2-confirm-") as tmp:
            root = Path(tmp).resolve()
            for report in (False, True):
                with self.subTest(confirmed=report):
                    work = root / str(report)
                    projection = work / ".cae" / "cloud_status"
                    projection.mkdir(parents=True)
                    exe = self._make_mock_cli(
                        root, "mock_model", "import json, sys\nsys.stdin.read()\n"
                        + ("print(json.dumps({'type':'init','model':'gpt-6.3-astra'}))\n" if report else "")
                        + "print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'6.5.2'}}))\n"
                    )
                    with (
                        mock.patch.object(catalog, "probe_auth_readiness", return_value={"ready": True}),
                        mock.patch.object(catalog, "resolve_model_and_effort", return_value=("gpt-6.3-astra", "max", "test")),
                        mock.patch.object(peer_agent, "_git_worktree_snapshot", return_value=None),
                    ):
                        rc, result = peer_agent.run_peer(
                            target="codex", cwd=work, prompt="仅输出版本", preset="review",
                            model="gpt-6.3-astra", effort="max", binary_override=exe,
                        )
                    self.assertEqual(rc, 0, result)
                    receipt = json.loads(Path(result["receipt_file"]).read_text(encoding="utf-8"))
                    finished, = projection.glob("*_finished.json")
                    final = json.loads(finished.read_text(encoding="utf-8"))
                    for data in (result, receipt, final):
                        self.assertEqual(data["confirmed_model"], "gpt-6.3-astra" if report else None)
                        self.assertIsNone(data.get("confirmed_effort"))
                    self.assertEqual(receipt["verdict"], "review_unresolved")
                    self.assertEqual(final["verdict"], receipt["verdict"])


    @contextlib.contextmanager
    def _temporary_candidate(self):
        with tempfile.TemporaryDirectory(prefix="test-l2-candidate-") as tmp:
            root = Path(tmp).resolve()
            work = root / "candidate"
            work.mkdir()
            hooks = root / "empty-hooks"
            hooks.mkdir()
            env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
            env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_CEILING_DIRECTORIES=str(root))
            with (
                mock.patch.dict(os.environ, env, clear=True),
                mock.patch.object(catalog, "probe_auth_readiness", return_value={"ready": True}),
                mock.patch.object(catalog, "resolve_model_and_effort", return_value=("first", "max", "test")),
            ):
                def git(*args):
                    return subprocess.run(
                        ["git", "-c", f"core.hooksPath={hooks}", "-c", "commit.gpgSign=false",
                         "-c", "user.name=Test", "-c", "user.email=test@example.com", *args],
                        cwd=work, check=True, capture_output=True,
                    )

                git("init", "-q")
                (work / ".gitignore").write_bytes(b"hidden.txt\n")
                (work / "locked.txt").write_bytes(b"original")
                git("add", "--", ".gitignore", "locked.txt")
                git("commit", "-q", "-m", "init")
                yield root, work

    def test_unignored_existing_file_survives_isolated_rollback(self) -> None:
        with self._temporary_candidate() as (root, work):
            hidden = work / "hidden.txt"
            hidden.write_bytes(b"existing data")
            exe = self._make_mock_cli(
                root, "mock_rules", "import json, pathlib, sys\nsys.stdin.read()\n"
                "pathlib.Path('.gitignore').write_bytes(b'')\n"
                "print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'OK'}}))\n",
            )
            rc, rec = peer_agent.run_peer(
                target="codex", cwd=work, prompt="核查", preset="work", binary_override=exe,
                allow_write=["allowed.py"], isolated_candidate=True,
            )
            self.assertEqual(rc, 3, rec)
            self.assertIn(".gitignore", rec["changed_files"])
            self.assertTrue(hidden.exists(), rec)
            self.assertEqual(hidden.read_bytes(), b"existing data")

    def test_verify_interrupt_records_final_scope_and_rollback(self) -> None:
        for isolated, exc, code in ((True, KeyboardInterrupt(), 130), (False, peer_agent._SignalInterrupt(15), 143)):
            with self.subTest(isolated=isolated), self._temporary_candidate() as (root, work):
                locked = work / "locked.txt"
                projection = work / ".cae" / "cloud_status"
                projection.mkdir(parents=True)
                exe = self._make_mock_cli(
                    root, "mock_done", "import json, sys\nsys.stdin.read()\n"
                    "print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':'OK'}}))\n",
                )

                def interrupt(*args, **kwargs):
                    locked.write_bytes(b"changed during verification")
                    raise exc

                with mock.patch.object(peer_agent, "_run_verify_command", side_effect=interrupt) as verify:
                    with self.assertRaises(type(exc)):
                        peer_agent.run_peer(
                            target="codex", cwd=work, prompt="核查", preset="work", binary_override=exe,
                            verify_cmd="mock-verify", allow_write=["allowed.py"], isolated_candidate=isolated,
                        )
                verify.assert_called_once()
                receipt, = (work / ".agents" / "subagent_receipts").glob("*.json")
                cloud, = projection.glob("*_finished.json")
                terminal = json.loads(receipt.read_text(encoding="utf-8"))
                self.assertEqual(terminal["exit_code"], code)
                self.assertEqual(terminal["changed_files"], ["locked.txt"])
                for rec in (terminal, json.loads(cloud.read_text(encoding="utf-8"))):
                    self.assertEqual(rec["exit_code"], code)
                    self.assertIs(rec["scope_violation"], True)
                    self.assertEqual(rec["changed_files_count"], 1)
                    self.assertEqual(rec["rollback_status"], "rolled_back" if isolated else "not_attempted_shared")
                self.assertEqual(locked.read_bytes(), b"original" if isolated else b"changed during verification")

    def test_thread_start_failure_cleans_ephemeral_home(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l2-start-") as tmp:
            root = Path(tmp).resolve()
            exe = self._make_mock_cli(root, "mock_start", "pass\n")
            ephem_dirs = []
            original_error = None

            def fail_start(thread):
                ephem_dirs.extend(root.glob("dsh-peer-ephemeral-*"))
                raise RuntimeError("模拟线程启动失败")

            with (
                mock.patch.object(tempfile, "tempdir", str(root)),
                mock.patch.object(catalog, "probe_auth_readiness", return_value={"ready": True, "auth_mode": "native"}),
                mock.patch.object(catalog, "resolve_model_and_effort", return_value=("deepseek-flash", "high", "test")),
                mock.patch.object(peer_agent, "_git_worktree_snapshot", return_value=None),
                mock.patch.object(peer_agent, "_resolve_git_root", return_value=None),
                mock.patch.object(peer_agent.threading.Thread, "start", fail_start),
            ):
                try:
                    rc, rec = peer_agent.run_peer(
                        target="dsh", cwd=root, prompt="核查", preset="review",
                        binary_override=exe,
                    )
                except RuntimeError as failure:
                    original_error = str(failure)
                else:
                    self.assertNotEqual(rc, 0, rec)
            self.assertEqual(len(ephem_dirs), 1)
            self.assertFalse(ephem_dirs[0].exists())
            if original_error is not None:
                self.assertEqual(original_error, "模拟线程启动失败")
            receipt, = (root / ".agents" / "subagent_receipts").glob("*.json")
            terminal = json.loads(receipt.read_text(encoding="utf-8"))
            self.assertNotEqual(terminal["exit_code"], 0)
            self.assertEqual(terminal["cleanup_status"], "removed")
            self.assertEqual(terminal["status"], "completed")

    def test_client_exit_124_is_not_a_supervisor_timeout(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l2-code-") as tmp:
            root = Path(tmp).resolve()
            exe = self._make_mock_cli(root, "mock_exit", "import sys\nsys.exit(124)\n")
            with (
                mock.patch.object(catalog, "probe_auth_readiness", return_value={"ready": True}),
                mock.patch.object(catalog, "resolve_model_and_effort", return_value=("first", "max", "test")),
                mock.patch.object(peer_agent, "_git_worktree_snapshot", return_value=None),
                mock.patch.object(peer_agent, "_resolve_git_root", return_value=None),
            ):
                rc, rec = peer_agent.run_peer(target="codex", cwd=root, prompt="核查", binary_override=exe)
            terminal = json.loads(Path(rec["receipt_file"]).read_text(encoding="utf-8"))
            self.assertEqual(rc, 124)
            self.assertEqual(terminal["process_exit_code"], 124)
            self.assertEqual(terminal["error_code"], "process_failed")
            self.assertIs(terminal["timed_out"], False)

    def test_v700_single_source_verdict_and_local_state_dir_delegation(self) -> None:
        for legacy_re in ("_REVIEW_VETO_RE", "_REVIEW_APPROVE_RE", "_REVIEW_NEEDS_EVIDENCE_RE"):
            self.assertFalse(hasattr(peer_agent, legacy_re), legacy_re)

        # 正文中引用“审查否决/不建议封版”说明，但末行独立给出 **VERDICT: APPROVE** 时必须精确识别为批准
        prose_with_veto_words = "已逐行核对“审查否决”与“暂不建议封版”异常分支，逻辑正确。\n**VERDICT: APPROVE**"
        self.assertEqual(
            peer_agent._compute_receipt_verdict(
                eff_readonly=True, exit_code=0, error_code="", verify_exit_code=None, final_text=prose_with_veto_words
            ),
            ("review_approved", "APPROVE"),
        )
        # VERDICT: REJECT 不在末尾非空行（其后仍有附加段落）时按未裁定处理，禁止全文无锚点匹配
        mid_reject = "VERDICT: REJECT\n以上仅为旧日志摘录说明。"
        self.assertEqual(
            peer_agent._compute_receipt_verdict(
                eff_readonly=True, exit_code=0, error_code="", verify_exit_code=None, final_text=mid_reject
            ),
            ("review_unresolved", None),
        )
        # 反引号对称包裹的末行裁定同样经 core.parse_terminal_verdict 单源识别
        self.assertEqual(
            peer_agent._compute_receipt_verdict(
                eff_readonly=True, exit_code=0, error_code="", verify_exit_code=None, final_text="核查完毕。\n`VERDICT: NEEDS_EVIDENCE`"
            ),
            ("needs_evidence", "NEEDS_EVIDENCE"),
        )

        # _local_state_receipt_dir 单源委托给 core.local_state_receipt_dir(..., create=True)
        with tempfile.TemporaryDirectory(prefix="test-l2-l0dir-") as tmp:
            root = Path(tmp).resolve()
            delegated = root / "delegated_state_dir"
            delegated.mkdir()
            with mock.patch.object(core, "local_state_receipt_dir", return_value=delegated) as m_l0:
                got = peer_agent._local_state_receipt_dir(root)
            self.assertEqual(got, delegated)
            m_l0.assert_called_once_with(root, create=True)

    def test_v700_interactive_verify_rejected_retry_vs_rate_limit_and_opencode_card_yaml(self) -> None:
        from runtime.l3_meta import render

        with tempfile.TemporaryDirectory(prefix="test-l2-v700-p3-") as tmp:
            root = Path(tmp).resolve()
            work_dir = root / "work"
            oc_cfg = root / "oc_cfg"
            oc_data = root / "oc_data"
            for d in (work_dir, oc_cfg, oc_data):
                d.mkdir()

            # 1. 前台交互模式（--preset interactive 或 --no-headless）传入非空 --verify-cmd 必须在参数校验阶段拒绝
            with mock.patch.object(subprocess, "Popen") as m_popen:
                for dry_flag in (True, False):
                    rc_i1, res_i1 = peer_agent.run_peer(
                        target="codex",
                        cwd=work_dir,
                        prompt="交互禁自检",
                        preset="interactive",
                        verify_cmd="echo 1",
                        dry_run=dry_flag,
                        binary_override="/bin/codex",
                    )
                    self.assertEqual(rc_i1, 2)
                    self.assertEqual(res_i1["error_code"], "invalid_arguments")

                    rc_i2, res_i2 = peer_agent.run_peer(
                        target="codex",
                        cwd=work_dir,
                        prompt="显式关闭无头禁自检",
                        preset="work",
                        headless=False,
                        verify_cmd="echo 1",
                        dry_run=dry_flag,
                        binary_override="/bin/codex",
                    )
                    self.assertEqual(rc_i2, 2)
                    self.assertEqual(res_i2["error_code"], "invalid_arguments")
                m_popen.assert_not_called()

            # 2. 瞬时 retry 豁免继续运行 vs 终态 rate_limit_exceeded 按 quota_exhausted 即停
            transient_retry = json.dumps({
                "type": "retry",
                "attempt": 1,
                "error": {"type": "provider.rate-limit", "message": "rate_limit_exceeded: retry in 2s"},
            })
            self.assertEqual(peer_agent._detect_stop_error(transient_retry), "")
            for terminal_rl in (
                {"type": "error", "error": {"type": "provider.rate-limit", "message": "rate_limit_exceeded"}},
                {"type": "turn.failed", "error": {"code": "rate_limit_exceeded", "message": "TPM limit"}},
                {"type": "response.failed", "response": {"status": "failed", "error": {"code": "rate_limit_exceeded"}}},
                {"type": "result", "is_error": True, "result": "Error: rate_limit_exceeded"},
            ):
                line_rl = json.dumps(terminal_rl)
                self.assertEqual(peer_agent._detect_stop_error(line_rl), "quota_exhausted", line_rl)
                self.assertEqual(peer_agent._extract_stream_info("codex", [line_rl])["error_code"], "quota_exhausted")

            # 3. _check_opencode_card 按 frontmatter 键值结构校验权限边界，放行 YAML 注释、空行与键序变化，阻断越权篡改
            cards = render.render_agent_cards(REPO_ROOT / "template" / "_shared" / "agents_spec.json", "opencode")
            agents_dir = oc_cfg / "agents"
            agents_dir.mkdir()
            for agent_name, skills_flag in (("readonly-auditor", True), ("readonly-clean", False)):
                expected_perms = peer_agent.build_opencode_readonly_overlay(agent_name, skills=skills_flag)["agents"][agent_name]["permissions"]
                card_file = agents_dir / f"{agent_name}.md"
                card_file.write_text(cards[f"{agent_name}.md"], encoding="utf-8")
                self.assertTrue(peer_agent._check_opencode_card(card_file, expected_perms))

                # 插入 YAML 注释、空行、调整顶层键顺序及规则内键顺序、使用单引号资源串 -> 仍应通过校验
                relaxed_lines = [
                    "---",
                    "# OpenCode 只读卡片自定义注释",
                    "",
                    "mode: all  # 顶层可调用",
                    'description: "带注释与空白行的只读卡片"',
                    "",
                    "permissions:",
                ]
                for rule in expected_perms:
                    relaxed_lines.extend([
                        "  # 权限项注释",
                        f"  - effect: {rule['effect']}",
                        f"    action: '{rule['action']}'",
                        f"    resource: '{rule['resource']}'",
                        "",
                    ])
                relaxed_lines.extend(["---", "", "正文说明。"])
                card_file.write_text("\n".join(relaxed_lines) + "\n", encoding="utf-8")
                self.assertTrue(peer_agent._check_opencode_card(card_file, expected_perms), agent_name)

                # 篡改任意 deny -> allow 或缺失 permissions -> 校验失败并在启动前拒绝
                tampered_text = cards[f"{agent_name}.md"].replace("effect: deny", "effect: allow", 1)
                card_file.write_text(tampered_text, encoding="utf-8")
                self.assertFalse(peer_agent._check_opencode_card(card_file, expected_perms), agent_name)

            env_oc = {
                "HOME": str(root),
                "USERPROFILE": str(root),
                "OPENCODE_CONFIG_DIR": str(oc_cfg),
                "OPENCODE_DATA_DIR": str(oc_data),
                "OPENAI_API_KEY": "sk-test-oai",
            }
            with mock.patch.dict(os.environ, env_oc, clear=True), mock.patch.object(subprocess, "Popen") as m_oc_popen:
                rc_blk, res_blk = peer_agent.run_peer(
                    target="opencode",
                    cwd=work_dir,
                    prompt="应被未校验卡片阻断",
                    preset="clean",
                    model="astra",
                    binary_override="/bin/opencode",
                )
                self.assertEqual(rc_blk, 2)
                self.assertEqual(res_blk["error_code"], "readonly_config_unverified")
                m_oc_popen.assert_not_called()

    def test_v700_five_client_stream_telemetry_eviction_and_compaction_downgrade(self) -> None:
        # 1. 入口防污染过滤与 bool 拒绝（包括源码中的 "PostCompact" 字面量、tool_result、user、stderr）
        polluted_claude = [
            json.dumps({
                "type": "user",
                "isCompactSummary": True,
                "message": {"role": "user", "usage": {"input_tokens": 999999}, "content": [{"type": "tool_result", "tool_use_id": "t1", "content": '{"subtype":"compact_boundary","event":"PostCompact"}'}]},
            }),
            json.dumps({"type": "tool_result", "tool_use_id": "t2", "usage": {"input_tokens": 888888}, "subtype": "compact_boundary"}),
            json.dumps({"type": "assistant", "message": {"role": "assistant", "usage": {"input_tokens": True, "cache_read_input_tokens": False}}}),
            json.dumps({"type": "result", "result": "OK"}),
        ]
        info_pol = peer_agent._extract_stream_info(
            "claude",
            polluted_claude,
            stderr_lines=['{"type":"system","subtype":"compact_boundary","usage":{"input_tokens":777777}}'],
        )
        self.assertIsNone(info_pol["peak_input_tokens"])
        self.assertFalse(info_pol["compaction_detected"])

        # 2. Claude: 单步 input + cache_read + cache_creation 求和取峰值，隔离多轮 result 累计值；单轮 result 补充采用；压缩帧识别
        cl_multi = [
            json.dumps({"type": "assistant", "message": {"role": "assistant", "usage": {"input_tokens": 2000, "cache_read_input_tokens": 100000, "cache_creation_input_tokens": 18000}}}),
            json.dumps({"type": "system", "subtype": "microcompact_boundary"}),
            json.dumps({"type": "assistant", "message": {"role": "assistant", "usage": {"input_tokens": 3000, "cache_read_input_tokens": 60000, "cache_creation_input_tokens": 2000}}}),
            json.dumps({"type": "result", "num_turns": 2, "usage": {"input_tokens": 5000, "cache_read_input_tokens": 160000, "cache_creation_input_tokens": 20000}, "result": "DONE"}),
        ]
        info_cl = peer_agent._extract_stream_info("claude", cl_multi)
        self.assertEqual(info_cl["peak_input_tokens"], 120000)
        self.assertTrue(info_cl["compaction_detected"])

        cl_single_fb = [json.dumps({"type": "result", "num_turns": 1, "usage": {"input_tokens": 1000, "cache_read_input_tokens": 9000}, "result": "ONE"})]
        self.assertEqual(peer_agent._extract_stream_info("claude", cl_single_fb)["peak_input_tokens"], 10000)
        cl_multi_no_step = [json.dumps({"type": "result", "num_turns": 3, "usage": {"input_tokens": 1000, "cache_read_input_tokens": 9000}, "result": "MULTI"})]
        self.assertIsNone(peer_agent._extract_stream_info("claude", cl_multi_no_step)["peak_input_tokens"])

        # 3. Codex: input_tokens 已含 cached_input_tokens（禁重复加，禁读 total_token_usage）；有工具项时禁用 turn.completed 累计值
        cx_steps = [
            json.dumps({
                "type": "event_msg",
                "payload": {
                    "type": "token_count",
                    "info": {
                        "last_token_usage": {"input_tokens": 210000, "cached_input_tokens": 180000},
                        "total_token_usage": {"input_tokens": 950000, "cached_input_tokens": 800000},
                    },
                },
            }),
            json.dumps({"type": "item.completed", "item": {"type": "compaction"}}),
            json.dumps({"type": "response.completed", "response": {"usage": {"input_tokens": 140000, "cached_input_tokens": 120000}}}),
            json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "OK"}}),
            json.dumps({"type": "turn.completed", "usage": {"input_tokens": 350000, "cached_input_tokens": 300000}}),
        ]
        info_cx = peer_agent._extract_stream_info("codex", cx_steps)
        self.assertEqual(info_cx["peak_input_tokens"], 210000)
        self.assertTrue(info_cx["compaction_detected"])

        cx_single_turn = [
            json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "SINGLE"}}),
            json.dumps({"type": "turn.completed", "usage": {"input_tokens": 42000, "cached_input_tokens": 30000}}),
        ]
        self.assertEqual(peer_agent._extract_stream_info("codex", cx_single_turn)["peak_input_tokens"], 42000)

        cx_tool_cumulative = [
            json.dumps({"type": "item.completed", "item": {"type": "command_execution", "command": "pytest"}}),
            json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "AFTER_TOOL"}}),
            json.dumps({"type": "turn.completed", "usage": {"input_tokens": 420000, "cached_input_tokens": 300000}}),
        ]
        self.assertIsNone(peer_agent._extract_stream_info("codex", cx_tool_cumulative)["peak_input_tokens"])

        # 4. AGY: 分项求和 vs Gemini usageMetadata.promptTokenCount 直取；CHECKPOINT 绝不误判为压缩
        cid = "c3b66b04-872b-4fbe-a3a4-058a026ef20a"
        agy_ckpt = [
            json.dumps({"event": "step_update", "step_update": {"type": "CORTEX_STEP_TYPE_CHECKPOINT", "usageMetadata": {"promptTokenCount": 165000, "cachedContentTokenCount": 120000}}}),
            json.dumps({"event": "step_update", "step_update": {"type": "CHECKPOINT", "usage": {"inputTokens": 25000, "cacheReadTokens": 155000}}}),
            json.dumps({"event": "result", "result": {"conversation_id": cid, "status": "SUCCESS", "response": "AGY_CLEAN"}}),
        ]
        info_agy_clean = peer_agent._extract_stream_info("agy", agy_ckpt)
        self.assertEqual(info_agy_clean["peak_input_tokens"], 180000)
        self.assertFalse(info_agy_clean["compaction_detected"])

        agy_comp = [
            json.dumps({"event": "step_update", "step_update": {"type": "post_compact"}}),
            json.dumps({"event": "result", "result": {"conversation_id": cid, "status": "SUCCESS", "response": "AGY_COMP"}}),
        ]
        self.assertTrue(peer_agent._extract_stream_info("agy", agy_comp)["compaction_detected"])

        # 5. DSH: prompt_tokens 直取（不重复加 hit），无 prompt_tokens 时取 hit + miss；压缩帧识别
        dsh_lines = [
            json.dumps({"type": "step", "usage": {"prompt_tokens": 130000, "prompt_cache_hit_tokens": 100000, "prompt_cache_miss_tokens": 30000}}),
            json.dumps({"type": "step", "usage": {"prompt_cache_hit_tokens": 110000, "prompt_cache_miss_tokens": 45000}}),
            json.dumps({"type": "session/compacted"}),
            json.dumps({"type": "final", "text": "DSH_OK", "usage": {"prompt_tokens": 285000}}),
        ]
        info_dsh = peer_agent._extract_stream_info("dsh", dsh_lines)
        self.assertEqual(info_dsh["peak_input_tokens"], 155000)
        self.assertTrue(info_dsh["compaction_detected"])

        # 6. OpenCode: inp + cache.read + cache.write 且超出 total 时按 max(inp, total - output - reasoning) 封顶
        oc_lines = [
            json.dumps({
                "type": "step_finish",
                "sessionID": "ses_t1",
                "part": {"type": "step-finish", "tokens": {"input": 100000, "output": 5000, "reasoning": 2000, "total": 107000, "cache": {"read": 80000, "write": 0}}},
            }),
            json.dumps({
                "type": "step_finish",
                "sessionID": "ses_t1",
                "part": {"type": "step-finish", "tokens": {"input": 20000, "output": 3000, "reasoning": 0, "total": 128000, "cache": {"read": 95000, "write": 10000}}},
            }),
            json.dumps({"type": "session.compacted", "sessionID": "ses_t1"}),
            json.dumps({"type": "text", "sessionID": "ses_t1", "part": {"type": "text", "messageID": "m1", "text": "OC_OK"}}),
        ]
        info_oc = peer_agent._extract_stream_info("opencode", oc_lines)
        self.assertEqual(info_oc["peak_input_tokens"], 125000)
        self.assertTrue(info_oc["compaction_detected"])

        # 7. O(1) 流式增量观测抵抗 _BoundedLineBuffer 淘汰 + 只读审查安全降级 + 可写任务不误杀 + 云投射字段齐全
        with tempfile.TemporaryDirectory(prefix="test-l2-v700-tele-") as tmp:
            root = Path(tmp).resolve()
            bin_dir = root / "bin"
            work_dir = root / "work"
            bin_dir.mkdir()
            work_dir.mkdir()
            (work_dir / ".cae" / "cloud_status").mkdir(parents=True)

            verify_ok = root / "v_ok.py"
            verify_ok.write_text("import sys\nsys.exit(0)\n", encoding="utf-8")

            compacted_cli = self._make_mock_cli(
                bin_dir,
                "mock_codex_compacted",
                (
                    "import json, sys\n"
                    "sys.stdin.read()\n"
                    "print(json.dumps({'type':'token_count','info':{'last_token_usage':{'input_tokens':380000,'cached_input_tokens':300000}}}), flush=True)\n"
                    "print(json.dumps({'type':'thread.compacted'}), flush=True)\n"
                    "for _ in range(10):\n"
                    "    print(json.dumps({'type':'item.completed','item':{'type':'reasoning','text':'R'*350}}), flush=True)\n"
                    "body = ('审查详细记录段落。' * 45) + '\\nVERDICT: APPROVE'\n"
                    "print(json.dumps({'type':'item.completed','item':{'type':'agent_message','text':body}}, ensure_ascii=False), flush=True)\n"
                ),
            )
            env = {k: v for k, v in os.environ.items() if k not in ("UGUARD_PEER_DEPTH", "CAE_HARNESS_DEPTH")}
            env["CODEX_API_KEY"] = "sk-test-codex"

            with (
                mock.patch.dict(os.environ, env, clear=True),
                mock.patch.object(peer_agent, "_MAX_BUFFERED_STDOUT_BYTES", 2048),
            ):
                # (a) 只读审查检出压缩 + 原裁定 APPROVE -> exit_code=0, error_code=None, token="APPROVE", verdict="needs_evidence", summary 前置不可截断告警
                rc_ro, res_ro = peer_agent.run_peer(
                    target="codex",
                    cwd=work_dir,
                    prompt="只读长上下文审查",
                    preset="clean",
                    model="gpt-6.3-astra",
                    binary_override=compacted_cli,
                )
                self.assertEqual(rc_ro, 0, res_ro)
                self.assertIsNone(res_ro["error_code"])
                self.assertEqual(res_ro["peak_input_tokens"], 380000)
                self.assertIs(res_ro["compaction_detected"], True)
                self.assertEqual(res_ro["review_decision_token"], "APPROVE")
                self.assertEqual(res_ro["verdict"], "needs_evidence")
                self.assertTrue(
                    res_ro["summary"].startswith(
                        "[COMPACTED peak_in=380000 | 有损压缩风险:须主控按R6强复核或拆片重审]"
                    ),
                    res_ro["summary"],
                )

                # (b) 可写任务检出压缩且通过 --verify-cmd -> 不篡改 exit_code/error_code，保持 verified_pending_review
                rc_wk, res_wk = peer_agent.run_peer(
                    target="codex",
                    cwd=work_dir,
                    prompt="可写长上下文任务",
                    preset="work",
                    model="gpt-6.3-astra",
                    verify_cmd=f'"{sys.executable}" -B "{verify_ok}"',
                    binary_override=compacted_cli,
                )
                self.assertEqual(rc_wk, 0, res_wk)
                self.assertIsNone(res_wk["error_code"])
                self.assertEqual(res_wk["peak_input_tokens"], 380000)
                self.assertIs(res_wk["compaction_detected"], True)
                self.assertEqual(res_wk["verdict"], "verified_pending_review")

            proj_files = sorted((work_dir / ".cae" / "cloud_status").glob("*_finished.json"))
            self.assertEqual(len(proj_files), 2)
            proj_ro_path = next(p for p in proj_files if res_ro["receipt_id"] in p.name)
            proj_wk_path = next(p for p in proj_files if res_wk["receipt_id"] in p.name)
            proj_ro = json.loads(proj_ro_path.read_text(encoding="utf-8"))
            proj_wk = json.loads(proj_wk_path.read_text(encoding="utf-8"))
            self.assertEqual(proj_ro["peak_input_tokens"], 380000)
            self.assertIs(proj_ro["compaction_detected"], True)
            self.assertEqual(proj_ro["verdict"], "needs_evidence")
            self.assertEqual(proj_wk["peak_input_tokens"], 380000)
            self.assertIs(proj_wk["compaction_detected"], True)
            self.assertEqual(proj_wk["verdict"], "verified_pending_review")

    def test_v700_blind_audit_four_protocol_closures(self) -> None:
        from runtime.l3_meta import render

        # 1. Claude assistant 含内嵌 tool_use 块时不得漏记 message.usage（压缩前高水位往往发生于发起工具调用轮次）
        claude_tool_use_turn = [
            json.dumps({
                "type": "assistant",
                "message": {
                    "role": "assistant",
                    "content": [
                        {"type": "text", "text": "读取目标文件"},
                        {"type": "tool_use", "id": "toolu_01", "name": "Read", "input": {"file_path": "solver.py"}},
                    ],
                    "usage": {
                        "input_tokens": 3000,
                        "cache_read_input_tokens": 240000,
                        "cache_creation_input_tokens": 12000,
                        "output_tokens": 120,
                    },
                },
            }),
            json.dumps({
                "type": "user",
                "message": {
                    "role": "user",
                    "content": [{"type": "tool_result", "tool_use_id": "toolu_01", "content": "x = 1"}],
                },
            }),
            json.dumps({
                "type": "assistant",
                "message": {
                    "role": "assistant",
                    "content": [{"type": "text", "text": "VERDICT: APPROVE"}],
                    "usage": {"input_tokens": 1500, "cache_read_input_tokens": 80000, "cache_creation_input_tokens": 500},
                },
            }),
            json.dumps({
                "type": "result",
                "num_turns": 2,
                "usage": {"input_tokens": 4500, "cache_read_input_tokens": 320000, "cache_creation_input_tokens": 12500},
                "result": "VERDICT: APPROVE",
            }),
        ]
        info_cl_tu = peer_agent._extract_stream_info("claude", claude_tool_use_turn)
        self.assertEqual(info_cl_tu["peak_input_tokens"], 255000)

        # 若仅有含内嵌 tool_use 但缺失 usage 的 assistant 轮次，仍应标记多步以阻断终态 result 累计值误用
        claude_tu_no_step_usage = [
            json.dumps({
                "type": "assistant",
                "message": {"role": "assistant", "content": [{"type": "tool_use", "id": "t1", "name": "Read"}]},
            }),
            json.dumps({
                "type": "result",
                "usage": {"input_tokens": 90000, "cache_read_input_tokens": 10000},
                "result": "DONE",
            }),
        ]
        self.assertIsNone(peer_agent._extract_stream_info("claude", claude_tu_no_step_usage)["peak_input_tokens"])

        # 2. _parse_opencode_frontmatter / _check_opencode_card 拦截非常规换行符截断绕过、前导空格围栏、name 失配与兄弟键缩进错位
        with tempfile.TemporaryDirectory(prefix="test-l2-v700-fm-") as tmp:
            root = Path(tmp).resolve()
            cards = render.render_agent_cards(REPO_ROOT / "template" / "_shared" / "agents_spec.json", "opencode")
            clean_perms = peer_agent.build_opencode_readonly_overlay("readonly-clean", skills=False)["agents"]["readonly-clean"]["permissions"]
            valid_fm = cards["readonly-clean.md"].split("---\n", 2)[1]
            card_path = root / "readonly-clean.md"

            # 注入 # \u2028--- 企图让 Python splitlines() 提前闭合围栏并忽略后方 allow 规则
            for sep_ch in ("\u2028", "\u2029", "\x85", "\x0b", "\x0c", "\x1c", "\x1d", "\x1e", "\r"):
                smuggled = (
                    f"---\n{valid_fm}# comment{sep_ch}---\n"
                    "  - action: shell\n    resource: \"*\"\n    effect: allow\n---\n正文\n"
                )
                card_path.write_text(smuggled, encoding="utf-8")
                self.assertFalse(peer_agent._check_opencode_card(card_path, clean_perms), repr(sep_ch))

            # 前导空格围栏 "  ---" 必须拒绝
            indented_fence = f"  ---\n{valid_fm}---\n正文\n"
            card_path.write_text(indented_fence, encoding="utf-8")
            self.assertFalse(peer_agent._check_opencode_card(card_path, clean_perms))

            # 声明 name 与卡片文件名 stem 不一致必须拒绝；一致则放行
            card_path.write_text(f"---\nname: build\n{valid_fm}---\n正文\n", encoding="utf-8")
            self.assertFalse(peer_agent._check_opencode_card(card_path, clean_perms))
            card_path.write_text(f"---\nname: readonly-clean\n{valid_fm}---\n正文\n", encoding="utf-8")
            self.assertTrue(peer_agent._check_opencode_card(card_path, clean_perms))

            # 列表项内兄弟键列缩进不一致必须拒绝
            misaligned = cards["readonly-clean.md"].replace('    effect: deny', '      effect: deny', 1)
            card_path.write_text(misaligned, encoding="utf-8")
            self.assertFalse(peer_agent._check_opencode_card(card_path, clean_perms))

        # 3. OpenCode step_finish 缓存包含去重：当 output + reasoning >= cache.read 时仍精确还原真实输入 12000，且不伤分离记账
        oc_inclusive_heavy_reasoning = [
            json.dumps({
                "type": "step_finish",
                "sessionID": "ses_inc",
                "part": {
                    "type": "step-finish",
                    "tokens": {
                        "input": 12000,
                        "output": 2500,
                        "reasoning": 6500,
                        "total": 21000,
                        "cache": {"read": 8000, "write": 0},
                    },
                },
            }),
            json.dumps({"type": "text", "sessionID": "ses_inc", "part": {"type": "text", "messageID": "m1", "text": "OK"}}),
        ]
        self.assertEqual(peer_agent._extract_stream_info("opencode", oc_inclusive_heavy_reasoning)["peak_input_tokens"], 12000)

        oc_split_heavy_reasoning = [
            json.dumps({
                "type": "step_finish",
                "sessionID": "ses_spl",
                "part": {
                    "type": "step-finish",
                    "tokens": {
                        "input": 20000,
                        "output": 3000,
                        "reasoning": 5000,
                        "total": 133000,
                        "cache": {"read": 95000, "write": 10000},
                    },
                },
            }),
            json.dumps({"type": "text", "sessionID": "ses_spl", "part": {"type": "text", "messageID": "m1", "text": "OK"}}),
        ]
        self.assertEqual(peer_agent._extract_stream_info("opencode", oc_split_heavy_reasoning)["peak_input_tokens"], 125000)

        # 4. OpenCode part.error 嵌套未恢复 retry 精确归类、HTTP 402 Insufficient Balance 细分与 AGY is_agy_terminal 对齐
        oc_part_retry_429 = [
            json.dumps({
                "type": "retry",
                "sessionID": "ses_r429",
                "part": {
                    "type": "retry",
                    "attempt": 3,
                    "error": {"name": "APIError", "data": {"statusCode": 429, "message": "Rate limit reached on TPM"}},
                },
            })
        ]
        # 单帧瞬时 retry 在实时流中豁免（_detect_stop_error 返回 ""），但流结束仍未恢复时归类为 quota_exhausted 并提取详情
        self.assertEqual(peer_agent._detect_stop_error(oc_part_retry_429[0]), "")
        info_r429 = peer_agent._extract_stream_info("opencode", oc_part_retry_429)
        self.assertEqual(info_r429["error_code"], "quota_exhausted")
        self.assertIn("Rate limit reached on TPM", info_r429["error_detail"])

        oc_part_retry_402_bal = [
            json.dumps({
                "type": "retry",
                "sessionID": "ses_r402",
                "part": {
                    "type": "retry",
                    "attempt": 2,
                    "error": {"name": "APIError", "data": {"statusCode": 402, "message": "Insufficient Balance"}},
                },
            })
        ]
        info_r402 = peer_agent._extract_stream_info("opencode", oc_part_retry_402_bal)
        self.assertEqual(info_r402["error_code"], "insufficient_balance")
        self.assertIn("Insufficient Balance", info_r402["error_detail"])

        # DeepSeek HTTP 402 "Insufficient Balance" 终态错误归类为 insufficient_balance（区别于套餐受限 Payment Required）
        ds_402_bal = json.dumps({
            "type": "error",
            "error": {"status": 402, "type": "invalid_request_error", "message": "Insufficient Balance"},
        })
        self.assertEqual(peer_agent._detect_stop_error(ds_402_bal), "insufficient_balance")

        # AGY 扁平终态帧仅凭 conversation_id + status（无 response/error 且非预设状态枚举）时，遥测与流提取一致视为终态而不计入单步水位
        cid = "c3b66b04-872b-4fbe-a3a4-058a026ef20a"
        agy_flat_conv_term = [
            json.dumps({"conversation_id": cid, "status": "CUSTOM_TERMINAL", "usage": {"inputTokens": 999999}})
        ]
        info_agy_term = peer_agent._extract_stream_info("agy", agy_flat_conv_term)
        self.assertEqual(info_agy_term["error_code"], "peer_error")
        self.assertIsNone(info_agy_term["peak_input_tokens"])

    def test_codex_models_cache_window_metadata_preserved_across_active_config(self) -> None:
        profile = json.loads(catalog.default_profile_path().read_text(encoding="utf-8-sig"))
        with tempfile.TemporaryDirectory(prefix="test-l2-codex-win-") as tmp:
            codex_home = Path(tmp).resolve() / "codex"
            codex_home.mkdir()
            (codex_home / "config.toml").write_text('model = "gpt-6.3-astra"\n', encoding="utf-8", newline="\n")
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
                            "supported_efforts": ["high", "max"],
                        },
                        {
                            "slug": "gpt-6-luna",
                            "context_window": True,
                            "max_context_window": 0,
                            "effective_context_window_percent": -5,
                        },
                        {
                            "slug": "gpt-6-sol",
                            "context_window": 272000.0,
                            "max_context_window": "872000",
                            "effective_context_window_percent": 150,
                        },
                        {
                            "slug": "gpt-6.1-sol",
                            "context_window": 500000,
                            "max_context_window": 872000,
                            "effective_context_window_percent": "95",
                        },
                    ],
                }),
                encoding="utf-8",
                newline="\n",
            )
            with mock.patch.dict(os.environ, {"CODEX_HOME": str(codex_home)}, clear=False):
                models, cache_ver = catalog._load_models_for_client("codex", profile)
        self.assertEqual(cache_ver, "0.180.0")
        by_slug = {m["slug"]: m for m in models}
        astra = by_slug["gpt-6.3-astra"]
        self.assertTrue(astra["active"])
        self.assertEqual(astra["source"], "local_catalog")
        self.assertEqual(astra["context_window"], 272000)
        self.assertEqual(astra["max_context_window"], 872000)
        self.assertEqual(astra["effective_context_window_percent"], 95)
        for bad_slug in ("gpt-6-luna", "gpt-6-sol"):
            brow = by_slug[bad_slug]
            self.assertNotIn("context_window", brow)
            self.assertNotIn("max_context_window", brow)
            self.assertNotIn("effective_context_window_percent", brow)
        sol61 = by_slug["gpt-6.1-sol"]
        self.assertEqual(sol61["context_window"], 500000)
        self.assertEqual(sol61["max_context_window"], 872000)
        self.assertNotIn("effective_context_window_percent", sol61)


if __name__ == "__main__":
    unittest.main()
