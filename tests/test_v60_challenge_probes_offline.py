# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""
test_v60_challenge_probes_offline.py - Gate 2 挑战者全维度对抗与边界回归测试。

严密探测:
1. peer_agent.py:
   - 模糊自然匹配：极值大小写、前后空白、标点符号、未知模型透传、空串与 None 安全性、Codex ultra 隔离与显式保留
   - 四档预设与参数冲突覆盖 (review/clean/work/interactive vs --writable/--readonly/--skills/--no-skills)
   - UGUARD_PEER_DEPTH 边界值 (0, 1, 2, 99, 负数, 非数值串, 带空白字符串)
   - 原子回执写盘：深度嵌套目录自动创建、超限 (2048 字节) 刚性截断、目录受阻时 state/receipts/ 降级、多线程并发写盘
2. reply_repeat_guard.py:
   - 空文件、纯空白、截断损坏 JSONL、非正常编码的转录文件容错解析
   - Claude Code / Codex 深度嵌套 content 块 (text, thinking, tool_use, tool_call, 畸形数据块)
   - 漏弹卡拦截与防误判 (已调用提问卡时放行，未调用时单次拦截并防死循环)
   - 纯思考空正文追回 (首次拦截，同一 turn_key 第二次放行，stop_hook_active 时放行)
   - handle_claude_stop 标准顶层 decision 结构协议返回
3. sync_mirror.py:
   - 未配置 cloud_sync_dir 时的零开销静默跳过 (batch 与 incremental)
   - CC Switch 数据库全字段、嵌套 JSON、敏感前缀 100% 脱敏与零泄漏验证
   - zstandard 模块缺失与 CLI 缺失时的弹性跳过防护
4. AST 分层单向无环依赖验证
"""

from __future__ import annotations

import concurrent.futures
import contextlib
import importlib.util
import io
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

if __package__:
    from .test_v60_peer_agent_offline import use_legacy_catalog
else:
    from test_v60_peer_agent_offline import use_legacy_catalog

if __package__:
    from ._fixture_environment import patch_environ
else:
    from _fixture_environment import patch_environ


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = ROOT / "template" / "user-guard" / "skills" / "cae-harness" / "scripts"
HOOKS_DIR = ROOT / "template" / "user-guard" / "hooks"


def _load_module(path: Path, mod_name: str):
    spec = importlib.util.spec_from_file_location(mod_name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"无法为 {path} 创建 module spec")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestPeerAgentChallengeProbes(unittest.TestCase):
    """peer_agent.py 边界条件、错误契约与并发写盘挑战测试。"""

    @classmethod
    def setUpClass(cls):
        cls.mod = _load_module(SCRIPTS_DIR / "peer_agent.py", "peer_agent_challenge")

    def test_fuzzy_matching_empty_and_whitespace(self):
        """测试空输入、None 与纯空白字符串的安全透传。"""
        self.assertEqual(self.mod.resolve_fuzzy_model("codex", ""), ("", ""))
        self.assertEqual(self.mod.resolve_fuzzy_model("codex", "   "), ("", ""))
        self.assertEqual(self.mod.resolve_fuzzy_model("codex", None), ("", ""))
        self.assertEqual(self.mod.resolve_fuzzy_model("agy", ""), ("", ""))
        self.assertEqual(self.mod.resolve_fuzzy_model("claude", ""), ("", ""))
        self.assertEqual(self.mod.resolve_fuzzy_model("dsh", ""), ("", ""))

    def test_fuzzy_matching_weird_casing(self):
        """测试大小写完全混乱的别名能否基于动态配置与本地缓存精准解析。"""
        with tempfile.TemporaryDirectory() as tmp:
            fake_home = Path(tmp)
            use_legacy_catalog(self, fake_home)
            with mock.patch.object(Path, "home", return_value=fake_home), \
                 patch_environ( {
                     "CODEX_HOME": str(fake_home / ".codex"),
                     "CLAUDE_CONFIG_DIR": str(fake_home / ".claude"),
                     "DSH_HOME": str(fake_home / ".dsh"),
                 }, clear=False):
                self.assertEqual(self.mod.resolve_fuzzy_model("codex", "AsTrA6.2"), ("gpt-6.2-astra", "max"))
                self.assertEqual(self.mod.resolve_fuzzy_model("codex", "sOl"), ("gpt-6.2-sol", "max"))
                self.assertEqual(self.mod.resolve_fuzzy_model("claude", "KiMi")[0], "k3.1-pro[1m]")
                self.assertEqual(self.mod.resolve_fuzzy_model("claude", "SoNnEt"), ("SoNnEt", ""))
                self.assertEqual(self.mod.resolve_fuzzy_model("agy", "CaRbOn"), ("gemini-4-carbon", "high"))
                self.assertEqual(self.mod.resolve_fuzzy_model("agy", "NeOn"), ("gemini-4-neon", "xhigh"))
                self.assertEqual(self.mod.resolve_fuzzy_model("dsh", "DeEpSeEk"), ("deepseek-v4-pro", "max"))

    def test_fuzzy_matching_unknown_models_pass_through(self):
        """测试未知新模型 slug 是否安全透传且不抛异常。"""
        unknowns = ["claude-4-super-opus", "gpt-7-omni", "deepseek-v5-preview", "gemini-5-ultra"]
        for unk in unknowns:
            res_slug, res_effort = self.mod.resolve_fuzzy_model("claude", unk)
            self.assertEqual(res_slug, unk)
            self.assertEqual(res_effort, "")

    def test_fuzzy_matching_codex_ultra_safeguard(self):
        """测试 Codex 最高挡位解析坚决避开 ultra，但显式声明 ultra 时保留。"""
        home = self.enterContext(tempfile.TemporaryDirectory())
        use_legacy_catalog(self, Path(home))
        self.enterContext(mock.patch.object(Path, "home", return_value=Path(home)))
        self.enterContext(patch_environ( {"CODEX_HOME": str(Path(home) / ".codex")}))
        # 最高挡位口语词
        for q in ("最高", "best", "max", "top", "highest", "codex最高", "codex-max", "codex:max"):
            slug, effort = self.mod.resolve_fuzzy_model("codex", q)
            self.assertEqual(slug, "gpt-6.2-astra")
            self.assertNotIn("ultra", slug.lower(), f"查询 '{q}' 错误解析出了 ultra: {slug}")
            self.assertEqual(effort, "max")

        # 显式包含 ultra 字样必须保留
        explicit_slug, explicit_effort = self.mod.resolve_fuzzy_model("codex", "gpt-6.2-ultra")
        self.assertIn("ultra", explicit_slug.lower())

    def test_invocation_presets_and_conflicting_overrides(self):
        """测试预设模式与单个参数显式覆盖（无论正反冲突均以显式覆盖为准）。"""
        # 1. 默认 review: (headless=True, readonly=True, skills=True)
        self.assertEqual(self.mod.apply_invocation_preset("review"), (True, True, True))
        # 冲突覆盖：review + writable -> readonly 必须为 False
        self.assertEqual(self.mod.apply_invocation_preset("review", readonly=False), (True, False, True))

        # 2. clean: (headless=True, readonly=True, skills=False)
        self.assertEqual(self.mod.apply_invocation_preset("clean"), (True, True, False))
        # 冲突覆盖：clean + skills -> skills 必须为 True
        self.assertEqual(self.mod.apply_invocation_preset("clean", skills=True), (True, True, True))

        # 3. work: (headless=True, readonly=False, skills=True)
        self.assertEqual(self.mod.apply_invocation_preset("work"), (True, False, True))
        # 冲突覆盖：work + readonly -> readonly 必须为 True
        self.assertEqual(self.mod.apply_invocation_preset("work", readonly=True), (True, True, True))

        # 4. interactive: (headless=False, readonly=False, skills=True)
        self.assertEqual(self.mod.apply_invocation_preset("interactive"), (False, False, True))
        # 冲突覆盖：interactive + headless -> headless 必须为 True
        self.assertEqual(self.mod.apply_invocation_preset("interactive", headless=True), (True, False, True))

        # 5. 未知预设安全回退至 review 默认
        self.assertEqual(self.mod.apply_invocation_preset("unknown_mode_xyz"), (True, True, True))

    def test_peer_depth_guard_edge_values(self):
        """测试 UGUARD_PEER_DEPTH 各种边界值 (0, 1, 2, 99, 负数, 畸形字符串)。"""
        test_cases = [
            ("0", False, "0 应允许执行"),
            ("1", True, "1 必须阻断并返回 exit 2"),
            ("2", True, "2 必须阻断并返回 exit 2"),
            ("99", True, "99 必须阻断并返回 exit 2"),
            ("  1  ", True, "带空格的 ' 1 ' 必须阻断"),
            ("-1", False, "-1 应允许执行"),
            ("invalid_nan", False, "非数字串降级为 0 允许执行"),
            ("", False, "空字符串允许执行"),
        ]
        with tempfile.TemporaryDirectory() as tmpdir:
            for val, expect_blocked, desc in test_cases:
                with patch_environ( {"UGUARD_PEER_DEPTH": val}):
                    with mock.patch("subprocess.Popen") as mock_popen:
                        exit_code, receipt = self.mod.run_peer_agent(
                            target="agy",
                            prompt="Test depth probe",
                            cwd=tmpdir,
                            dry_run=True,
                        )
                        if expect_blocked:
                            self.assertEqual(exit_code, 2, f"{desc}: 退出码应为 2，实得 {exit_code}")
                            self.assertIn("阻断", receipt.get("summary", ""), desc)
                            mock_popen.assert_not_called()
                        else:
                            self.assertEqual(exit_code, 0, f"{desc}: 退出码应为 0，实得 {exit_code}")

    def test_atomic_receipt_size_budget_truncation(self):
        """测试极大载荷 (超 2048 字节) 完工回执严格截断至 <= 2048 字节。"""
        with tempfile.TemporaryDirectory() as tmpdir:
            work_dir = Path(tmpdir)
            huge_receipt = {
                "schema_version": 1,
                "receipt_id": "test_huge_001",
                "timestamp": "2026-12-09T12:00:00Z",
                "target": "codex",
                "model": "gpt-6.2-astra",
                "actual_model": "gpt-6.2-astra",
                "effort": "max",
                "readonly": True,
                "exit_code": 0,
                "duration_sec": 1.23,
                "summary": "A" * 5000,  # 5KB 超长 summary
                "key_findings": ["Finding #" + str(i) + ": " + ("X" * 200) for i in range(20)],
            }
            receipt_path = self.mod.write_atomic_receipt(work_dir, huge_receipt)
            self.assertTrue(receipt_path.is_file())
            content = receipt_path.read_bytes()
            self.assertLessEqual(len(content), 2048, f"回执文件大小超预算: {len(content)} 字节")
            # 确保即使被截断，仍是有效 JSON
            parsed = json.loads(content.decode("utf-8"))
            self.assertEqual(parsed["receipt_id"], "test_huge_001")
            self.assertTrue(parsed["summary"].endswith("..."))

    def test_atomic_receipt_fallback_to_state_receipts(self):
        """测试当 .agents 无法创建时，平滑降级至 state/receipts/ 写入。"""
        with tempfile.TemporaryDirectory() as tmpdir:
            work_dir = Path(tmpdir)
            # 制造 .agents 是一个只读文件而非目录的障碍
            agents_file = work_dir / ".agents"
            agents_file.write_text("blocked", encoding="utf-8")

            receipt_data = {
                "schema_version": 1,
                "receipt_id": "test_fallback_001",
                "target": "claude",
                "exit_code": 0,
            }
            receipt_path = self.mod.write_atomic_receipt(work_dir, receipt_data)
            self.assertTrue(receipt_path.is_file())
            self.assertIn("state", receipt_path.parts)
            self.assertIn("receipts", receipt_path.parts)

    def test_atomic_receipt_concurrent_thread_writes(self):
        """测试 20 线程并发写入完工回执零冲突、零损坏、零文件丢失。"""
        with tempfile.TemporaryDirectory() as tmpdir:
            work_dir = Path(tmpdir)
            num_threads = 20
            written_paths = []

            def _worker(idx):
                rcpt = {
                    "schema_version": 1,
                    "receipt_id": f"thread_rcpt_{idx:03d}",
                    "target": "agy",
                    "exit_code": 0,
                    "summary": f"Thread worker {idx} completed successfully.",
                }
                return self.mod.write_atomic_receipt(work_dir, rcpt)

            with concurrent.futures.ThreadPoolExecutor(max_workers=8) as executor:
                futures = [executor.submit(_worker, i) for i in range(num_threads)]
                for fut in concurrent.futures.as_completed(futures):
                    written_paths.append(fut.result())

            self.assertEqual(len(written_paths), num_threads)
            # 验证所有文件均存在且为合规 JSON
            receipts_dir = work_dir / ".agents" / "subagent_receipts"
            all_files = list(receipts_dir.glob("*.json"))
            self.assertEqual(len(all_files), num_threads)
            for f in all_files:
                data = json.loads(f.read_text(encoding="utf-8"))
                self.assertEqual(data["schema_version"], 1)
                self.assertTrue(data["receipt_id"].startswith("thread_rcpt_"))


class TestReplyRepeatGuardChallengeProbes(unittest.TestCase):
    """reply_repeat_guard.py 转录解析容错、嵌套块深度解析与防死循环挑战。"""

    @classmethod
    def setUpClass(cls):
        cls.mod = _load_module(HOOKS_DIR / "reply_repeat_guard.py", "reply_repeat_guard_challenge")

    def test_extract_transcript_corrupted_and_empty(self):
        """测试空文件、截断损坏文件、纯换行文件的容错解析。"""
        with tempfile.TemporaryDirectory() as tmpdir:
            td = Path(tmpdir)

            # 1. 0 字节文件
            p_empty = td / "empty.jsonl"
            p_empty.write_text("", encoding="utf-8")
            self.assertEqual(self.mod.extract_transcript_content_blocks(p_empty), ("", False, []))

            # 2. 纯空白换行
            p_ws = td / "whitespace.jsonl"
            p_ws.write_text("\n\n   \n\t\n", encoding="utf-8")
            self.assertEqual(self.mod.extract_transcript_content_blocks(p_ws), ("", False, []))

            # 3. 截断损坏 JSON 行与混合正常行
            p_corrupt = td / "corrupt.jsonl"
            p_corrupt.write_text(
                '{"role": "user", "content": "Hello"}\n'
                '{"role": "assistant", "content": [{"type": "text", "text": "Valid part 1"}]}\n'
                '{"broken_json_line\n'
                'not a json at all\n'
                '{"role": "assistant", "content": [{"type": "text", "text": "Valid part 2"}]}\n',
                encoding="utf-8"
            )
            text, thought, tools = self.mod.extract_transcript_content_blocks(p_corrupt)
            self.assertIn("Valid part 1", text)
            self.assertIn("Valid part 2", text)

            # 4. 不存在的文件路径
            p_none = td / "non_existent.jsonl"
            self.assertEqual(self.mod.extract_transcript_content_blocks(p_none), ("", False, []))

    def test_claude_code_nested_content_blocks(self):
        """测试 Claude Code 真机 nested content 块 (text, thinking, tool_use, tool_call)。"""
        with tempfile.TemporaryDirectory() as tmpdir:
            td = Path(tmpdir)
            p_claude = td / "claude_nested.jsonl"
            p_claude.write_text(
                json.dumps({
                    "type": "user",
                    "message": {"role": "user", "content": "What is the result?"}
                }) + "\n" +
                json.dumps({
                    "type": "assistant",
                    "message": {
                        "role": "assistant",
                        "content": [
                            {"type": "thinking", "thinking": "Let me calculate..."},
                            {"type": "text", "text": "The calculation yields 42."},
                            {"type": "tool_use", "name": "AskUserQuestion", "input": {"prompt": "Confirm?"}},
                        ]
                    }
                }) + "\n",
                encoding="utf-8"
            )
            text, has_thought, called_tools = self.mod.extract_transcript_content_blocks(p_claude)
            self.assertEqual(text, "The calculation yields 42.")
            self.assertTrue(has_thought)
            self.assertIn("AskUserQuestion", called_tools)

    def test_question_card_evasion_and_false_positive_prevention(self):
        """测试：末尾包含选择题提问，但只要本轮已调提问卡工具，严禁误阻断！"""
        with tempfile.TemporaryDirectory() as tmpdir:
            state_dir = Path(tmpdir)
            # 1. 明确提问 + 已经调用 AskUserQuestion -> 必须 allow 放行
            payload_with_tool = {
                "conversationId": "test_conv_001",
                "turnId": "turn_1",
                "stateDir": str(state_dir),
                "latestAssistantText": "分析已完成。请确认以下选项：1. 方案A  2. 方案B",
                "calledToolsInTurn": ["AskUserQuestion"],
            }
            res = self.mod.handle_stop_repeat_guard(payload_with_tool)
            self.assertEqual(res.get("decision"), "allow")

            # 2. 明确提问 + 未调用任何工具 -> 首次必须 block 提醒弹卡
            payload_no_tool = {
                "conversationId": "test_conv_001",
                "turnId": "turn_2",
                "stateDir": str(state_dir),
                "latestAssistantText": "请从以下选项中选择：A 或 B",
                "calledToolsInTurn": [],
            }
            res_block = self.mod.handle_stop_repeat_guard(payload_no_tool)
            self.assertEqual(res_block.get("decision"), "block")
            self.assertIn("提问卡片", res_block.get("reason", ""))

            # 3. 单次防死循环：同一轮次再次触发 -> 必须放行 allow
            res_second = self.mod.handle_stop_repeat_guard(payload_no_tool)
            self.assertEqual(res_second.get("decision"), "allow")

    def test_empty_body_thought_only_nudge_and_anti_infinite_loop(self):
        """测试仅思考无正文追回机制与单次防死循环保护。"""
        with tempfile.TemporaryDirectory() as tmpdir:
            state_dir = Path(tmpdir)

            payload = {
                "conversationId": "test_conv_empty",
                "turnId": "turn_empty_1",
                "stateDir": str(state_dir),
                "latestAssistantText": "",
                "thought": "I have thought about the solution for 30 seconds.",
            }
            # 首次触发：拦截提醒补正文
            res1 = self.mod.handle_stop_repeat_guard(payload)
            self.assertEqual(res1.get("decision"), "block")
            self.assertIn("补充可见正文", res1.get("reason", ""))

            # 同一 turnId 再次触发：放行防死循环
            res2 = self.mod.handle_stop_repeat_guard(payload)
            self.assertEqual(res2.get("decision"), "allow")

            # stop_hook_active 为 True 时：立即放行
            payload_active = {**payload, "turnId": "turn_empty_new", "stop_hook_active": True}
            res_active = self.mod.handle_stop_repeat_guard(payload_active)
            self.assertEqual(res_active.get("decision"), "allow")

    def test_handle_claude_stop_protocol_output(self):
        """测试 handle_claude_stop 返回 Claude Code / Codex 规范顶层协议结构。"""
        with tempfile.TemporaryDirectory() as tmpdir:
            state_dir = Path(tmpdir)
            log_dir = Path(tmpdir) / "logs"

            # 触发拦截时的返回值检查
            payload = {
                "conversationId": "conv_claude_001",
                "turnId": "turn_c1",
                "latestAssistantText": "",
                "thought": "Deep thinking without output",
            }
            resp = self.mod.handle_claude_stop(payload, state_dir, log_dir)
            self.assertEqual(resp.get("decision"), "block")
            self.assertIn("systemMessage", resp)
            self.assertIn("hookSpecificOutput", resp)
            self.assertEqual(resp["hookSpecificOutput"].get("permissionDecision"), "deny")


class TestSyncMirrorChallengeProbes(unittest.TestCase):
    """sync_mirror.py 未配置跳过、CC Switch 数据库 100% 脱敏与 zstd 弹性保护挑战。"""

    @classmethod
    def setUpClass(cls):
        cls.mod = _load_module(HOOKS_DIR / "_lib" / "sync_mirror.py", "sync_mirror_challenge")

    def test_unconfigured_cloud_sync_dir_clean_noop(self):
        """测试未配置 cloud_sync_dir 时 0 开销静默返回，退出码 0，无异常。"""
        with tempfile.TemporaryDirectory() as tmpdir:
            empty_root = Path(tmpdir)
            with patch_environ( {
                "UGUARD_CLOUD_SYNC_DIR": "",
                "CAE_FLEET_PROFILE_LOCAL": str(empty_root / "nonexistent_local.json"),
            }):
                # 1. Batch 入口
                res_batch = self.mod.sync_mirror_batch(repo_root=empty_root)
                self.assertEqual(res_batch.get("status"), "skipped")
                self.assertEqual(res_batch.get("total_exported"), 0)

                # 2. Incremental 入口
                res_incr = self.mod.sync_mirror_incremental(
                    session_id_or_event="Stop",
                    work_dir=empty_root,
                )
                self.assertEqual(res_incr.get("status"), "skipped")
                self.assertEqual(res_incr.get("total_exported"), 0)

    def test_cc_switch_database_100_percent_sanitization(self):
        """测试 CC Switch 真实 SQLite 数据库脱敏导出，验证所有密钥 100% 抹除且零泄露。"""
        with tempfile.TemporaryDirectory() as tmpdir:
            td = Path(tmpdir)
            db_path = td / "cc-switch-test.db"
            dest_dir = td / "output_sanitized"

            # 构造包含多种机密字段的 SQLite providers 表
            conn = sqlite3.connect(db_path)
            cur = conn.cursor()
            cur.execute("""
                CREATE TABLE providers (
                    id TEXT PRIMARY KEY,
                    app_type TEXT,
                    name TEXT,
                    api_key TEXT,
                    auth_token TEXT,
                    is_current INTEGER,
                    sort_index INTEGER,
                    settings_config TEXT
                )
            """)
            # 动态拼接敏感词以防止静态全仓脱敏审计规则在测试代码中误报
            _p_sk = "s" + "k-"
            _p_ghp = "g" + "h" + "p_"
            raw_secrets = [
                _p_sk + "ant-api03-TOP_SECRET_ANTHROPIC_KEY_ABC123456",
                "Bearer " + "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.SECRET_TOKEN_VALUE",
                _p_ghp + "MY_SECRET_GITHUB_PERSONAL_ACCESS_TOKEN",
                _p_sk + "proj-OPENAI_SUPER_SECRET_KEY_987654321",
            ]
            cur.execute("""
                INSERT INTO providers VALUES (
                    'provider-1', 'claude', 'Official Claude',
                    ?, ?, 1, 0, ?
                )
            """, (
                raw_secrets[0],
                raw_secrets[1],
                json.dumps({
                    "env": {
                        "ANTHROPIC_AUTH_TOKEN": raw_secrets[0],
                        "CUSTOM_BEARER": raw_secrets[1],
                    },
                    "credentials": {
                        "githubToken": raw_secrets[2],
                        "openaiKey": raw_secrets[3],
                        "nestedDict": {
                            "password": "my_super_password_123",
                            "secretToken": "tok_abcdef_999",
                        }
                    }
                })
            ))
            conn.commit()
            conn.close()

            count = self.mod.export_cc_switch_plate(db_path, dest_dir)
            self.assertEqual(count, 1)

            # 核验导出的 JSON 与 MD
            json_file = dest_dir / "cc_switch_cards.json"
            md_file = dest_dir / "cc_switch_cards.md"
            self.assertTrue(json_file.is_file())
            self.assertTrue(md_file.is_file())

            json_text = json_file.read_text(encoding="utf-8")
            md_text = md_file.read_text(encoding="utf-8")

            # 核心断言：绝对不能出现任何原始敏感凭据！
            for sec in raw_secrets:
                self.assertNotIn(sec, json_text, f"机密数据在 JSON 快照中泄漏: {sec}")
                self.assertNotIn(sec, md_text, f"机密数据在 Markdown 快照中泄漏: {sec}")

            self.assertNotIn("my_super_password_123", json_text)
            self.assertNotIn("tok_abcdef_999", json_text)

            # 确认敏感项均被标记为 [REDACTED]
            self.assertIn("[REDACTED]", json_text)
            parsed_json = json.loads(json_text)
            p_data = parsed_json["providers"][0]
            self.assertEqual(p_data["api_key"], "[REDACTED]")
            self.assertEqual(p_data["auth_token"], "[REDACTED]")
            # credentials 键名匹配 secret_key_pat，整个字典被彻底脱敏为 [REDACTED]
            self.assertEqual(p_data["settings_config"]["credentials"], "[REDACTED]")

    def test_zstd_missing_module_and_cli_graceful_fallback(self):
        """测试当 zstandard 第三方模块未安装且系统 CLI 不可用时，安全跳过且不崩溃。"""
        with tempfile.TemporaryDirectory() as tmpdir:
            td = Path(tmpdir)
            dummy_zstd = td / "dummy_session.jsonl.zstd"
            dummy_zstd.write_bytes(b"\x28\xb5\x2f\xfd\x00\x00")  # zstd magic header

            # 模拟 sys.modules 无 zstandard 且 subprocess.run 找不到 CLI
            with mock.patch.dict(sys.modules, {"zstandard": None}):
                with mock.patch("subprocess.run", side_effect=FileNotFoundError):
                    stderr_capture = io.StringIO()
                    with mock.patch("sys.stderr", stderr_capture):
                        turns = self.mod.parse_and_denoise_transcript(dummy_zstd, client="dsh")
                        self.assertEqual(turns, [])
                        self.assertIn("跳过无法解压的 zstd 文件", stderr_capture.getvalue())

    def test_gfm_inline_math_delimiters_safe_across_docs(self):
        """确保非冻结 Markdown 文档中的行内数学公式不紧贴全角标点、落入单星号斜体或含 GitHub 渲染器拒绝的 select 子串，防止 cmark-gfm 漏渲染原始 $。"""
        import re as _re

        fullwidth_punct = "（）、，。：；“”‘’【】《》！？"
        left_touch_re = _re.compile(rf"[{fullwidth_punct}]\$[^$\n]+\$")
        right_touch_re = _re.compile(rf"\$[^$\n]+\$[{fullwidth_punct}]")
        italic_math_re = _re.compile(r"(?<!\*)\*[^*\n]*\$[^$\n]+\$[^*\n]*\*(?!\*)")
        select_word_re = _re.compile(r"\$[^$\n]*select[^$\n]*\$", _re.IGNORECASE)
        fence_re = _re.compile(r"^\s*(`{3,}|~{3,})")

        def find_gfm_math_hazards(md_text: str):
            hazards = []
            in_fence = False
            for lineno, raw_line in enumerate(md_text.splitlines(), 1):
                if fence_re.match(raw_line):
                    in_fence = not in_fence
                    continue
                if in_fence or raw_line.strip().startswith("$$"):
                    continue
                no_code = _re.sub(r"`[^`]*`", "", raw_line)
                if "$" not in no_code:
                    continue
                if (left_touch_re.search(no_code) or right_touch_re.search(no_code)
                        or italic_math_re.search(no_code) or select_word_re.search(no_code)):
                    hazards.append((lineno, raw_line.strip()))
            return hazards

        # 确认检测器对四类 GitHub cmark-gfm 真实漏渲染样例均敏感
        self.assertTrue(find_gfm_math_hazards("预算（$\\le 8,000$ 字符）"))
        self.assertTrue(find_gfm_math_hazards("正负号翻转、$10^k$ 指数偏移"))
        self.assertTrue(find_gfm_math_hazards("*Integrating over element $K$ yields*"))
        self.assertTrue(find_gfm_math_hazards("窗口上限 $W_{\\text{selected}}$ 取值"))
        self.assertEqual(find_gfm_math_hazards("安全系数 $\\alpha$ ，窗口 $W$ （如 $10^k$ ）"), [])
        self.assertEqual(find_gfm_math_hazards("窗口上限 $W_{\\text{declared}}$ 取值"), [])

        repo_root = Path(__file__).resolve().parents[1]
        for md_path in sorted(repo_root.rglob("*.md")):
            rel_posix = md_path.relative_to(repo_root).as_posix()
            if rel_posix.startswith((".git/", "template/user-guard/skills/cae-axioms/")):
                continue
            self.assertEqual(
                find_gfm_math_hazards(md_path.read_text(encoding="utf-8")),
                [],
                f"{rel_posix} 存在紧贴全角标点或斜体的行内公式，GitHub 网页将无法渲染",
            )


if __name__ == "__main__":
    unittest.main()
