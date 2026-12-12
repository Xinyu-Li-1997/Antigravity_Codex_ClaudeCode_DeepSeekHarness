#!/usr/bin/env python3
# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""tests.test_v60_sync_mirror_offline - L2-mirror 全四端云盘动静分离提纯镜像器离线单测。"""

from __future__ import annotations

import argparse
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
_HOOKS_DIR = _REPO_ROOT / "template" / "user-guard" / "hooks"
_LIB_DIR = _HOOKS_DIR / "_lib"
_HARNESS_SCRIPT = _REPO_ROOT / "template" / "user-guard" / "skills" / "cae-harness" / "scripts" / "cae_harness.py"

if str(_HOOKS_DIR) not in sys.path:
    sys.path.insert(0, str(_HOOKS_DIR))
if str(_LIB_DIR) not in sys.path:
    sys.path.insert(0, str(_LIB_DIR))
if str(_HARNESS_SCRIPT.parent) not in sys.path:
    sys.path.insert(0, str(_HARNESS_SCRIPT.parent))

from _lib.sync_mirror import (
    _deep_sanitize_dict,
    _detect_os_side,
    _sanitize_yaml_content,
    export_artifacts_plate,
    export_cc_switch_plate,
    export_conversations_plate,
    export_project_plate,
    format_turns_to_markdown,
    parse_and_denoise_transcript,
    resolve_sync_config,
    run_sync_mirror,
    sync_mirror_batch,
    sync_mirror_incremental,
)
from cae_harness import cmd_sync_mirror
from uguard_hook import dispatch_hook_event


class TestSyncMirrorConfigAndNoOp(unittest.TestCase):
    """测试云盘未配置时的静默安全 no-op 及配置解析。"""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="test_sync_mirror_cfg_"))
        self._orig_env_dir = os.environ.get("UGUARD_CLOUD_SYNC_DIR")
        self._orig_env_tag = os.environ.get("UGUARD_MACHINE_TAG")
        self._orig_local_prof = os.environ.get("CAE_FLEET_PROFILE_LOCAL")
        os.environ["CAE_FLEET_PROFILE_LOCAL"] = str(self.tmp / "nonexistent_local.json")
        if "UGUARD_CLOUD_SYNC_DIR" in os.environ:
            del os.environ["UGUARD_CLOUD_SYNC_DIR"]
        if "UGUARD_MACHINE_TAG" in os.environ:
            del os.environ["UGUARD_MACHINE_TAG"]

    def tearDown(self) -> None:
        if self._orig_local_prof is not None:
            os.environ["CAE_FLEET_PROFILE_LOCAL"] = self._orig_local_prof
        else:
            os.environ.pop("CAE_FLEET_PROFILE_LOCAL", None)
        if self._orig_env_dir is not None:
            os.environ["UGUARD_CLOUD_SYNC_DIR"] = self._orig_env_dir
        elif "UGUARD_CLOUD_SYNC_DIR" in os.environ:
            del os.environ["UGUARD_CLOUD_SYNC_DIR"]

        if self._orig_env_tag is not None:
            os.environ["UGUARD_MACHINE_TAG"] = self._orig_env_tag
        elif "UGUARD_MACHINE_TAG" in os.environ:
            del os.environ["UGUARD_MACHINE_TAG"]
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_noop_when_cloud_sync_dir_empty(self) -> None:
        """未配置 cloud_sync_dir 时，返回 status=skipped 且 0 导出。"""
        res = sync_mirror_batch(repo_root=self.tmp)
        self.assertEqual(res.get("status"), "skipped")
        self.assertEqual(res.get("total_exported"), 0)
        self.assertIn("not configured", res.get("reason", ""))

    def test_config_resolution_priority(self) -> None:
        """测试目标目录与 machine_tag 优先级（显式参数 > 环境变量 > 缺省值）。"""
        # 1. 默认缺省
        dest, tag = resolve_sync_config(self.tmp)
        self.assertIsNone(dest)
        self.assertEqual(tag, "desktop")

        # 2. 环境变量
        os.environ["UGUARD_CLOUD_SYNC_DIR"] = str(self.tmp / "cloud_env")
        os.environ["UGUARD_MACHINE_TAG"] = "wsl_node_1"
        dest, tag = resolve_sync_config(self.tmp)
        self.assertEqual(dest, self.tmp / "cloud_env")
        self.assertEqual(tag, "wsl_node_1")

        # 3. 显式参数覆盖环境变量
        explicit_dest = self.tmp / "cloud_explicit"
        dest, tag = resolve_sync_config(self.tmp, target_dir=explicit_dest, machine_tag="laptop_node")
        self.assertEqual(dest, explicit_dest)
        self.assertEqual(tag, "laptop_node")


class TestDialogueDenoising(unittest.TestCase):
    """测试四端会话日志去噪提纯为 Markdown。"""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="test_sync_denoise_"))

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_claude_code_denoising(self) -> None:
        """测试 Claude Code 嵌套 content 块与超大工具输出去噪。"""
        transcript_file = self.tmp / "claude_session.jsonl"
        huge_output = "X" * 100000  # 100KB 噪声输出
        records = [
            {
                "type": "user",
                "message": {
                    "role": "user",
                    "content": "请计算二维对流扩散方程的迎风格式残差",
                },
            },
            {
                "type": "assistant",
                "message": {
                    "role": "assistant",
                    "content": [
                        {"type": "thinking", "thinking": "这是中间思考过程，不应作为正式主回复污染镜像"},
                        {"type": "tool_use", "name": "run_command", "input": {"cmd": "pytest tests/test_solver.py"}},
                        {"type": "text", "text": "迎风格式的一阶离散格式满足最大值原理与单调性，无虚假数值振荡。"},
                    ],
                },
            },
            {
                "type": "user",
                "message": {
                    "role": "user",
                    "content": [
                        {"type": "tool_result", "content": huge_output},
                    ],
                },
            },
        ]
        with open(transcript_file, "w", encoding="utf-8") as fh:
            for r in records:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")

        turns = parse_and_denoise_transcript(transcript_file, client="claude")
        self.assertGreaterEqual(len(turns), 1)
        first_turn = turns[0]
        self.assertIn("二维对流扩散方程", first_turn["user"])
        self.assertIn("最大值原理", first_turn["assistant"])
        # 确保 100KB 噪声被完全剥离
        md_text = format_turns_to_markdown(turns, "test_session_1", "claude")
        self.assertNotIn(huge_output, md_text)
        self.assertIn("调用工具: run_command", md_text)
        self.assertIn("# 会话对话提纯: test_session_1", md_text)

    def test_agy_and_codex_denoising(self) -> None:
        """测试 Antigravity parts 与 Codex role 结构去噪。"""
        agy_file = self.tmp / "agy_session.jsonl"
        with open(agy_file, "w", encoding="utf-8") as fh:
            fh.write(json.dumps({
                "author": "USER",
                "parts": [{"text": "核查公理系统 Lean 4 证明"}],
            }, ensure_ascii=False) + "\n")
            fh.write(json.dumps({
                "author": "MODEL",
                "parts": [
                    {"functionCall": {"name": "read_file", "args": {"path": "kernel.lean"}}},
                    {"text": "Lean 证明已核对，四份骨架类型签名零削弱通过。"},
                ],
            }, ensure_ascii=False) + "\n")

        turns = parse_and_denoise_transcript(agy_file, client="antigravity")
        self.assertEqual(len(turns), 1)
        self.assertIn("Lean 4 证明", turns[0]["user"])
        self.assertIn("零削弱通过", turns[0]["assistant"])
        self.assertIn("调用工具: read_file", turns[0]["tools"])

    def test_zstd_graceful_degradation(self) -> None:
        """测试 DSH .jsonl.zstd 在不支持时的优雅降级，普通 .jsonl 正常处理。"""
        zstd_file = self.tmp / "fake_compressed.jsonl.zstd"
        # 写入随机字节伪装不可解压的 zstd 文件
        zstd_file.write_bytes(b"\x28\xb5\x2f\xfd\x00\x00\x00\x00corrupt-data")

        # 正常未压缩 jsonl 文件
        normal_file = self.tmp / "dsh_normal.jsonl"
        with open(normal_file, "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"role": "user", "content": "DSH 普通会话请求"}) + "\n")
            fh.write(json.dumps({"role": "assistant", "content": "DSH 普通会话回复"}) + "\n")

        dest_dir = self.tmp / "conversations_out"
        count = export_conversations_plate([self.tmp], dest_dir, dry_run=False)
        # 损坏的 zstd 不抛出异常崩溃，正常的 jsonl 被正常提纯
        self.assertEqual(count, 1)
        out_files = list(dest_dir.glob("*.md"))
        self.assertEqual(len(out_files), 1)
        content = out_files[0].read_text(encoding="utf-8")
        self.assertIn("DSH 普通会话请求", content)


class TestCCSwitchSecretStripping(unittest.TestCase):
    """测试 CC Switch 供应商卡片 100% 抹除机密凭据。"""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="test_cc_switch_strip_"))
        self.db_path = self.tmp / "cc-switch.db"

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_cc_switch_secret_redaction(self) -> None:
        """测试 export_cc_switch_plate 100% 抹除所有真实 API Key 与敏感 Token。"""
        # 动态拼接构造测试用的伪造凭据字串，避免静态代码安全扫描将测试夹具误判为泄漏真实凭据
        raw_api_key = "sk" + "-ant-api03-VERY-SENSITIVE-PRODUCTION-TOKEN-12345678"
        raw_password = "Super" + "SecretPassword999!"
        raw_bearer = "Bearer " + "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.dummy_secret_jwt_token"

        from contextlib import closing
        with closing(sqlite3.connect(str(self.db_path))) as con:
            con.execute("""
                CREATE TABLE providers (
                    id TEXT PRIMARY KEY,
                    app_type TEXT,
                    name TEXT,
                    settings_config TEXT,
                    is_current INTEGER,
                    sort_index INTEGER
                )
            """)
            cfg = {
                "apiKey": raw_api_key,
                "apiBaseUrl": "https://api.anthropic.com",
                "primaryModel": "claude-3-7-sonnet",
                "env": {
                    "ANTHROPIC_API_KEY": raw_api_key,
                    "DATABASE_PASSWORD": raw_password,
                    "AUTH_HEADER": raw_bearer,
                    "ANTHROPIC_MODEL": "claude-3-7-sonnet",
                },
                "headers": {
                    "Authorization": raw_bearer,
                },
            }
            con.execute(
                "INSERT INTO providers VALUES (?, ?, ?, ?, ?, ?)",
                ("card-claude-test", "claude", "测试 Claude 卡片", json.dumps(cfg), 1, 0),
            )
            con.commit()

        dest_dir = self.tmp / "cc_switch_sanitized"
        count = export_cc_switch_plate(self.db_path, dest_dir, dry_run=False)
        self.assertEqual(count, 1)

        # 检查导出的 JSON 与 MD
        json_file = dest_dir / "cc_switch_cards.json"
        md_file = dest_dir / "cc_switch_cards.md"
        self.assertTrue(json_file.is_file())
        self.assertTrue(md_file.is_file())

        json_text = json_file.read_text(encoding="utf-8")
        md_text = md_file.read_text(encoding="utf-8")

        # 核心断言：绝对不能出现原始敏感字串
        self.assertNotIn(raw_api_key, json_text)
        self.assertNotIn(raw_api_key, md_text)
        self.assertNotIn(raw_password, json_text)
        self.assertNotIn(raw_password, md_text)
        self.assertNotIn(raw_bearer, json_text)
        self.assertNotIn(raw_bearer, md_text)

        # 核心断言：必须替换为 [REDACTED]
        self.assertIn("[REDACTED]", json_text)
        doc = json.loads(json_text)
        p0 = doc["providers"][0]
        cfg_out = p0["settings_config"]
        self.assertEqual(cfg_out.get("apiKey"), "[REDACTED]")
        self.assertEqual(cfg_out["env"].get("ANTHROPIC_API_KEY"), "[REDACTED]")
        self.assertEqual(cfg_out["env"].get("DATABASE_PASSWORD"), "[REDACTED]")
        self.assertEqual(cfg_out["env"].get("AUTH_HEADER"), "[REDACTED]")
        self.assertEqual(cfg_out["headers"].get("Authorization"), "[REDACTED]")
        self.assertEqual(cfg_out.get("primaryModel"), "claude-3-7-sonnet")


class TestArtifactsAndProjectGathering(unittest.TestCase):
    """测试工件汇聚、课题锚点与技能文档镜像。"""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="test_sync_art_"))
        self.mock_repo = self.tmp / "repo"
        self.mock_repo.mkdir()

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_artifacts_gathering_and_dsh_yaml_sanitizing(self) -> None:
        """测试四大客户端工件聚合与 DSH profile 脱敏。"""
        # 1. Antigravity 顶级工件
        agy_art_dir = self.mock_repo / "artifacts"
        agy_art_dir.mkdir()
        (agy_art_dir / "report.md").write_text("# 模拟收敛性分析报告", encoding="utf-8")

        # 2. Claude plans
        plans_dir = self.mock_repo / "plans"
        plans_dir.mkdir()
        (plans_dir / "implementation_plan.md").write_text("# 架构重构路线图", encoding="utf-8")

        # 3. Codex rules
        rules_dir = self.mock_repo / "rules"
        rules_dir.mkdir()
        (rules_dir / "codex_strict.rules").write_text("prefix_rule = true", encoding="utf-8")

        # 4. DSH profile 带敏感密钥（动态拼接构造测试样本）
        profiles_dir = self.mock_repo / "profiles"
        profiles_dir.mkdir()
        secret_token = "sk" + "-dsh-super-private-secret-999"
        raw_yaml = f"""# DSH Profile
model: deepseek-v4-pro
api_key: {secret_token}
timeout: 300
"""
        (profiles_dir / "prod.patch.yml").write_text(raw_yaml, encoding="utf-8")

        dest_art = self.tmp / "artifacts_out"
        count = export_artifacts_plate(self.mock_repo, dest_art, dry_run=False)
        self.assertEqual(count, 4)

        # 校验各端目录结构
        self.assertTrue((dest_art / "antigravity" / "report.md").is_file())
        self.assertTrue((dest_art / "claude" / "implementation_plan.md").is_file())
        self.assertTrue((dest_art / "codex" / "codex_strict.rules").is_file())
        dsh_out = dest_art / "dsh" / "prod.patch.yml"
        self.assertTrue(dsh_out.is_file())

        # 校验 DSH YAML 脱敏
        dsh_content = dsh_out.read_text(encoding="utf-8")
        self.assertNotIn(secret_token, dsh_content)
        self.assertIn("[REDACTED]", dsh_content)
        self.assertIn("deepseek-v4-pro", dsh_content)

    def test_project_plate_gathering(self) -> None:
        """测试课题锚点与纯 Markdown 技能复制。"""
        # 课题锚点
        cae_dir = self.mock_repo / ".cae"
        cae_dir.mkdir()
        (cae_dir / "project_anchors.md").write_text("# 课题三大锚点\n- 数学总纲\n", encoding="utf-8")

        # handoff
        handoff_dir = self.mock_repo / "handoff"
        handoff_dir.mkdir()
        (handoff_dir / "status_handoff.md").write_text("# 交接备忘", encoding="utf-8")

        dest_proj = self.tmp / "project_out"
        count = export_project_plate(self.mock_repo, dest_proj, dry_run=False)
        self.assertGreaterEqual(count, 2)
        self.assertTrue((dest_proj / "project_anchors.md").is_file())
        self.assertTrue((dest_proj / "handoff" / "status_handoff.md").is_file())


class TestIncrementalAndHookIntegration(unittest.TestCase):
    """测试增量导出及 uguard_hook 联动。"""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="test_sync_hook_"))

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_incremental_export_when_configured(self) -> None:
        """测试配置有效 cloud_sync_dir 时增量导出。"""
        sync_dir = self.tmp / "cloud_sync"
        session_file = self.tmp / "test_session.jsonl"
        with open(session_file, "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"role": "user", "content": "增量任务输入"}) + "\n")
            fh.write(json.dumps({"role": "assistant", "content": "增量任务输出完成"}) + "\n")

        payload = {
            "session_id": "inc_sess_101",
            "transcript_path": str(session_file),
            "_client": "codex",
        }
        orig_loc = os.environ.get("CAE_FLEET_PROFILE_LOCAL")
        os.environ["CAE_FLEET_PROFILE_LOCAL"] = str(self.tmp / "nonexistent_local.json")
        os.environ.pop("UGUARD_CLOUD_SYNC_DIR", None)
        os.environ.pop("UGUARD_MACHINE_TAG", None)
        try:
            res = sync_mirror_incremental(
                "Stop",
                payload,
                self.tmp,
                work_dir=self.tmp,
            )
            # 未配置时 skipped
            self.assertEqual(res.get("status"), "skipped")

            # 设置环境变量后触发
            os.environ["UGUARD_CLOUD_SYNC_DIR"] = str(sync_dir)
            res2 = sync_mirror_incremental(
                "Stop",
                payload,
                self.tmp,
            )
            self.assertEqual(res2.get("status"), "ok")
            self.assertGreaterEqual(res2.get("total_exported"), 1)
            # 检查输出
            import hashlib
            key = hashlib.sha256(os.fsencode(os.path.normcase(str(self.tmp.resolve())))).hexdigest()[:24]
            base = sync_dir / "mirrors" / "desktop"
            self.assertFalse((base / "conversations").exists())
            conv_md = base / _detect_os_side() / key / "conversations" / "codex_inc_sess_101.md"
            self.assertTrue(conv_md.is_file())
            content = conv_md.read_text(encoding="utf-8")
            self.assertIn("增量任务输入", content)
            self.assertIn("增量任务输出完成", content)
        finally:
            os.environ.pop("UGUARD_CLOUD_SYNC_DIR", None)
            if orig_loc is not None:
                os.environ["CAE_FLEET_PROFILE_LOCAL"] = orig_loc
            else:
                os.environ.pop("CAE_FLEET_PROFILE_LOCAL", None)

    def test_uguard_hook_dispatch_with_sync_mirror(self) -> None:
        """测试 uguard_hook dispatch_hook_event 在 Stop / SessionEnd 时平滑调用。"""
        # Antigravity Stop
        resp = dispatch_hook_event("antigravity", "Stop", {"source": "test"})
        self.assertIsInstance(resp, dict)

        # Antigravity SessionEnd
        resp2 = dispatch_hook_event("antigravity", "SessionEnd", {"source": "test"})
        self.assertIsInstance(resp2, dict)

        # Claude Stop
        resp3 = dispatch_hook_event("claude", "Stop", {"source": "test"})
        self.assertIsInstance(resp3, dict)

        # Claude SessionEnd
        resp4 = dispatch_hook_event("claude", "SessionEnd", {"source": "test"})
        self.assertIsInstance(resp4, dict)


class TestCLISubprocessAndBatch(unittest.TestCase):
    """测试 CLI 命令行子进程调用。"""

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="test_sync_cli_"))

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_cli_subproc_noop(self) -> None:
        """测试 CLI 无参数调用时静默退出码 0。"""
        env = dict(os.environ)
        env.pop("UGUARD_CLOUD_SYNC_DIR", None)
        env["CAE_FLEET_PROFILE_LOCAL"] = str(self.tmp / "nonexistent_local.json")
        res = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", str(_HARNESS_SCRIPT), "sync-mirror", "--json"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
        )
        self.assertEqual(res.returncode, 0, f"CLI stderr: {res.stderr}")
        data = json.loads(res.stdout)
        self.assertEqual(data.get("status"), "skipped")

    def test_cli_subproc_with_dest_and_dry_run(self) -> None:
        """测试 CLI 传入 --dest 与 --dry-run 正常运行且退出码 0（沙箱隔离 HOME 避免扫真实宿主机海量历史）。"""
        dest_dir = self.tmp / "cli_cloud_mirror"
        fake_home = self.tmp / "isolated_home"
        fake_home.mkdir(parents=True, exist_ok=True)
        env = dict(os.environ)
        env["USERPROFILE"] = str(fake_home)
        env["HOME"] = str(fake_home)
        env["CAE_FLEET_PROFILE_LOCAL"] = str(self.tmp / "nonexistent_local.json")
        res = subprocess.run(
            [
                sys.executable, "-B", "-X", "utf8", str(_HARNESS_SCRIPT), "sync-mirror",
                "--root", str(self.tmp),
                "--dest", str(dest_dir),
                "--machine-tag", "ci_runner",
                "--dry-run",
                "--json",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
        )
        self.assertEqual(res.returncode, 0, f"CLI stderr: {res.stderr}")
        data = json.loads(res.stdout)
        self.assertEqual(data.get("status"), "ok")
        self.assertEqual(data.get("machine_tag"), "ci_runner")
        self.assertTrue(data.get("dry_run"))

    def test_antigravity_brain_distinct_conv_ids_and_codex_rollout_denoising(self) -> None:
        """核验 Antigravity brain/<conv_id>/.system_generated/logs/transcript.jsonl 不发生 transcript.md 撞名覆盖，且正确解析 Codex response_item。"""
        fake_brain = self.tmp / ".gemini" / "antigravity" / "brain"
        for cid, q_txt, a_txt in (
            ("conv-alpha-001", "核查一维黎曼问题激波速度", "Rankine-Hugoniot 跳跃条件已核实。"),
            ("conv-beta-002", "核查二维紧致差分色散误差", "傅里叶修正波数分析已完成。"),
        ):
            log_dir = fake_brain / cid / ".system_generated" / "logs"
            log_dir.mkdir(parents=True)
            (log_dir / "transcript.jsonl").write_text(
                "\n".join([
                    json.dumps({"step_index": 0, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": f"<USER_REQUEST>\n{q_txt}\n</USER_REQUEST>\n<ADDITIONAL_METADATA>noise</ADDITIONAL_METADATA>"}, ensure_ascii=False),
                    json.dumps({"step_index": 1, "source": "MODEL", "type": "PLANNER_RESPONSE", "content": a_txt}, ensure_ascii=False),
                ]) + "\n",
                encoding="utf-8",
            )
            (log_dir / "transcript_full.jsonl").write_text("{}", encoding="utf-8")

        codex_sess = self.tmp / ".codex" / "sessions"
        codex_sess.mkdir(parents=True)
        (codex_sess / "rollout-2026-12-09-cx01.jsonl").write_text(
            "\n".join([
                json.dumps({"type": "response_item", "payload": {"role": "user", "content": [{"type": "input_text", "text": "<environment_context>skip</environment_context>"}]}}),
                json.dumps({"type": "response_item", "payload": {"role": "user", "content": [{"type": "input_text", "text": "推导离散守恒律"}]}}),
                json.dumps({"type": "response_item", "payload": {"role": "assistant", "content": [{"type": "output_text", "text": "有限体积通量对消成立。"}]}}),
            ]) + "\n",
            encoding="utf-8",
        )

        out_conv = self.tmp / "out_conversations"
        exported = export_conversations_plate([fake_brain, codex_sess], out_conv, dry_run=False)
        self.assertEqual(exported, 3)
        self.assertTrue((out_conv / "antigravity_conv-alpha-001.md").is_file())
        self.assertTrue((out_conv / "antigravity_conv-beta-002.md").is_file())
        self.assertNotIn("ADDITIONAL_METADATA", (out_conv / "antigravity_conv-alpha-001.md").read_text(encoding="utf-8"))
        cx_md = (out_conv / "codex_rollout-2026-12-09-cx01.md").read_text(encoding="utf-8")
        self.assertIn("推导离散守恒律", cx_md)
        self.assertNotIn("environment_context", cx_md)

    def test_four_quadrant_win_wsl_isolation_and_cross_side_auto_adapt(self) -> None:
        """核验 PC/Laptop × WIN/WSL 四象限配置隔离：共享同一份配置文件时 WIN 与 WSL 自动解析到各自独立目录与标签。"""
        from _lib.sync_mirror import _adapt_cross_side_path_and_tag
        d_wsl, t_wsl = _adapt_cross_side_path_and_tag(r"G:\我的云端硬盘\PC\WIN\AgentMirror", "pc-win", "wsl")
        self.assertEqual(d_wsl, "/mnt/g/我的云端硬盘/PC/WSL/AgentMirror")
        self.assertEqual(t_wsl, "pc-wsl")

        d_win, t_win = _adapt_cross_side_path_and_tag("/mnt/g/我的云端硬盘/Laptop/WSL/AgentMirror", "laptop-wsl", "win")
        self.assertEqual(d_win, r"G:\我的云端硬盘\Laptop\WIN\AgentMirror")
        self.assertEqual(t_win, "laptop-win")


if __name__ == "__main__":
    unittest.main()
