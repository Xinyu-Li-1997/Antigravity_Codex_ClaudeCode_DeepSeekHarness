# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""V6.0.0 里程碑 3 离线验收测试：钩子微内核化、三源压缩回看与 Stop 漏弹卡拦截。

100% 纯离线执行，零外部 API 计费请求，全面覆盖：
1. status_guard.py：
   - 显式读写禁区 (deny_read_paths / deny_write_paths) 硬拦截与自锁防护；
   - 跨机 UNC 网络共享硬拦截与 \\r\\n、\\t 转义字面量豁免 (笔记本 commit 8e3a1e5)；
   - 破坏性清盘/格式化命令 (rm -rf /, rmdir /s /q C:\\, Format-Volume) 硬阻断；
   - 未确认的 git push / git tag 与裸跑交互式分页器 (缺少 --no-pager) 拦截；
   - Codex 原生子线程 (无 USER_INPUT) 及 peer_agent.py 顺畅放行（零 ticket / 零账单）。
2. 三源压缩回看 (session_context_loader.py / user_words.py)：
   - SessionStart(compact/resume) 与 PostCompact 紧凑注入三大板块：
     * 用户对话历史 (历轮原话)
     * 主会话决策与课题锚点 (.cae/project_anchors.md)
     * 子代理执行摘要 (subagent_receipts/*.json)
   - 字符预算刚性约束 (总计 <= 8,000 字符)；
   - 损坏 / 异常 JSON 回执的容错降级能力。
3. reply_repeat_guard.py 与 Stop 门禁：
   - 空正文追回 (纯思考无可见文本拦截)；
   - 漏弹卡兜底：助手回复末尾 <= 300 字符包含选择题决策提问却未调用提问卡片工具时，拦截 Stop；
   - 单次记忆防死循环：同一输入轮次最多拦截 1 次；
   - 合法回复 (无决策索要或已调用提问卡片工具) 正常放行。
4. 钩子文件尺寸约束：
   - template/user-guard/hooks/ 下 5 大核心钩子文件均 <= 45 KB (46,080 字节)。
"""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
PLUGIN = Path(os.environ.get("USER_GUARD_INSTALLED_DIR") or ROOT / "template/user-guard").resolve()
HOOKS_DIR = PLUGIN / "hooks"
if str(HOOKS_DIR) not in sys.path:
    sys.path.insert(0, str(HOOKS_DIR))


def _load_hook_module(name: str):
    if name.startswith("_lib."):
        file_path = HOOKS_DIR / "_lib" / f"{name[5:]}.py"
    else:
        file_path = HOOKS_DIR / f"{name}.py"
    if not file_path.is_file():
        raise FileNotFoundError(f"钩子文件未找到: {file_path}")
    spec = importlib.util.spec_from_file_location(name, file_path)
    if spec is None or spec.loader is None:
        raise ImportError(f"无法加载模块 spec: {file_path}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    if Path(mod.__file__).resolve() != file_path.resolve():
        raise AssertionError(f"模块未从指定副本加载: {name}")
    return mod


# ─────────────────────────────────────────────────────────────────────────────
# 1. status_guard 微内核拦截验收
# ─────────────────────────────────────────────────────────────────────────────

class TestV60StatusGuardMicrokernel(unittest.TestCase):
    """测试 status_guard.py 微内核的禁区保护、UNC 过滤、破坏性命令与放行契约。"""

    def setUp(self):
        self.mod = _load_hook_module("status_guard")

    def test_deny_paths_blocking(self):
        """核验 deny_read_paths 与 deny_write_paths 的硬拦截规则与纯读取放行逻辑。"""
        with tempfile.TemporaryDirectory() as tmp_base:
            base_dir = Path(tmp_base)
            state_dir = base_dir / "state"
            state_dir.mkdir(parents=True, exist_ok=True)
            work_dir = base_dir / "workspace"
            work_dir.mkdir(parents=True, exist_ok=True)
            session_id = "test-session-deny-001"

            # 禁区目录置于工作区之外 (避免触发 self_lock)
            secret_dir = base_dir / "confidential"
            secret_dir.mkdir(parents=True, exist_ok=True)
            secret_file = secret_dir / "api_key.pem"
            secret_file.write_text("SECRET", encoding="utf-8")

            config_dir = base_dir / "protected_cfg"
            config_dir.mkdir(parents=True, exist_ok=True)
            config_file = config_dir / "runtime.json"
            config_file.write_text("{}", encoding="utf-8")

            # 配置禁区
            deny_cfg = {
                "deny_read_paths": [str(secret_dir)],
                "deny_write_paths": [str(config_dir)],
            }
            (state_dir / f"{session_id}_deny_paths.json").write_text(json.dumps(deny_cfg), encoding="utf-8")

            # 1. 访问 deny_read_paths (读与写均应被拒)
            read_secret_res = self.mod.evaluate_tool_invocation(
                "read_file",
                {"Path": str(secret_file)},
                cwd=str(work_dir),
                session_id=session_id,
                state_dir=state_dir,
            )
            self.assertEqual(read_secret_res.get("decision"), "deny")
            self.assertIn("只读禁区", read_secret_res.get("reason", ""))

            # 2. 写入 deny_write_paths (写应被拒)
            write_cfg_res = self.mod.evaluate_tool_invocation(
                "write_file",
                {"Path": str(config_file), "Content": "{}"},
                cwd=str(work_dir),
                session_id=session_id,
                state_dir=state_dir,
            )
            self.assertEqual(write_cfg_res.get("decision"), "deny")
            self.assertIn("写禁区", write_cfg_res.get("reason", ""))

            # 3. 读取 deny_write_paths (纯读取放行)
            read_cfg_res = self.mod.evaluate_tool_invocation(
                "read_file",
                {"Path": str(config_file)},
                cwd=str(work_dir),
                session_id=session_id,
                state_dir=state_dir,
            )
            self.assertEqual(read_cfg_res.get("decision"), "allow")

            # 4. 正常非禁区文件写入放行
            normal_file = work_dir / "normal.txt"
            normal_res = self.mod.evaluate_tool_invocation(
                "write_file",
                {"Path": str(normal_file), "Content": "ok"},
                cwd=str(work_dir),
                session_id=session_id,
                state_dir=state_dir,
            )
            self.assertEqual(normal_res.get("decision"), "allow")

    def test_unc_path_blocking_and_escape_tolerance(self):
        """核验 UNC 检测：真实跨机 UNC 硬拦截；\\r\\n、\\t 转义字面量豁免 (commit 8e3a1e5)。"""
        # 1. 真实远程 UNC 路径拦截 (Antigravity 下为 force_ask 阻断直接运行，非 AGY 为 deny)
        real_unc_args = {"CommandLine": "copy \\\\remote-server\\share\\data.bin ."}
        res_real = self.mod.evaluate_tool_invocation("run_command", real_unc_args)
        self.assertIn(res_real.get("decision"), ("deny", "force_ask"))
        self.assertIn("UNC", res_real.get("reason", ""))

        real_unc_posix = {"CommandLine": "dir //fileserver/data/file.txt"}
        res_posix = self.mod.evaluate_tool_invocation("run_command", real_unc_posix)
        self.assertIn(res_posix.get("decision"), ("deny", "force_ask"))

        # 2. 转义字面量豁免（代码中的 b'\\r\\n\\\\host\\share' 不应被误判为 UNC）
        escaped_literal_args = {
            "CommandLine": 'python -c "content = b\'\\r\\n\\\\host\\share\'"'
        }
        res_escaped = self.mod.evaluate_tool_invocation("run_command", escaped_literal_args)
        self.assertNotEqual(res_escaped.get("decision"), "deny", "转义字面量 \\r\\n\\\\ 不应误触发 UNC 拦截！")

        # 3. 本地与 WSL 路径放行
        local_unc_args = {"CommandLine": "dir \\\\localhost\\c$\\temp"}
        self.assertEqual(self.mod.evaluate_tool_invocation("run_command", local_unc_args).get("decision"), "allow")

        wsl_unc_args = {"CommandLine": "dir \\\\wsl.localhost\\Ubuntu\\home"}
        self.assertEqual(self.mod.evaluate_tool_invocation("run_command", wsl_unc_args).get("decision"), "allow")

    def test_catastrophic_commands_blocked(self):
        """核验清盘、清格式化灾难性命令硬拦截。"""
        dangerous_cmds = [
            "rmdir /s /q C:\\",
            "rd -s -q c:\\",
            "Format-Volume -DriveLetter C",
            "format c:",
            "rm -rf /",
            "rm -rf /*",
            "drop database production",
        ]
        for cmd in dangerous_cmds:
            with self.subTest(cmd=cmd):
                res = self.mod.evaluate_tool_invocation("run_command", {"CommandLine": cmd})
                self.assertEqual(res.get("decision"), "deny", f"命令未被拦截: {cmd}")
                self.assertIn("清盘", res.get("reason", ""))

        # 本地相对目录删除正常放行
        safe_rm = self.mod.evaluate_tool_invocation("run_command", {"CommandLine": "rm -rf ./build"})
        self.assertEqual(safe_rm.get("decision"), "allow")

    def test_git_push_tag_and_bare_pager_blocked(self):
        """核验 git push/tag 拦截需人机确认，以及伪终端裸跑缺少 --no-pager 拦截。"""
        # git push / git tag -> force_ask
        push_res = self.mod.evaluate_tool_invocation("run_command", {"CommandLine": "git push origin main"})
        self.assertIn(push_res.get("decision"), ("force_ask", "ask"))

        tag_res = self.mod.evaluate_tool_invocation("run_command", {"CommandLine": "git tag V6.0.0"})
        self.assertIn(tag_res.get("decision"), ("force_ask", "ask"))

        # git diff 缺少 --no-pager -> deny
        diff_res = self.mod.evaluate_tool_invocation("run_command", {"CommandLine": "git diff HEAD~1"})
        self.assertEqual(diff_res.get("decision"), "deny")
        self.assertIn("--no-pager", diff_res.get("reason", ""))

        # 带 --no-pager 放行
        diff_safe = self.mod.evaluate_tool_invocation("run_command", {"CommandLine": "git --no-pager diff HEAD~1"})
        self.assertEqual(diff_safe.get("decision"), "allow")

        # 前置 GIT_PAGER=cat 放行
        diff_pager_cat = self.mod.evaluate_tool_invocation("run_command", {"CommandLine": "GIT_PAGER=cat git diff"})
        self.assertEqual(diff_pager_cat.get("decision"), "allow")

    def test_codex_subthreads_and_peer_agent_bypass(self):
        """核验 Codex 原生子线程 (无 USER_INPUT) 及 peer_agent 调用顺畅放行，无 ticket / bill 阻碍。"""
        # 1. 废除的 ack-bill 命令拦截
        ack_res = self.mod.evaluate_tool_invocation("run_command", {"CommandLine": "cae_harness ack-bill --ticket 123"})
        self.assertEqual(ack_res.get("decision"), "deny")
        self.assertIn("已废除", ack_res.get("reason", ""))

        # 2. peer_agent.py 调用放行
        peer_res = self.mod.evaluate_tool_invocation(
            "run_command",
            {"CommandLine": "python -B peer_agent.py --target codex --prompt 'test' --dry-run"},
        )
        self.assertEqual(peer_res.get("decision"), "allow")

        # 3. Claude/Codex 挂载入口 handle_claude_pre_tool_use 行为
        with tempfile.TemporaryDirectory() as tmp_state, tempfile.TemporaryDirectory() as tmp_logs:
            payload = {
                "_client": "codex",
                "tool_name": "Bash",
                "tool_input": {"command": "git --no-pager status"},
            }
            claude_res = self.mod.handle_claude_pre_tool_use(payload, Path(tmp_state), Path(tmp_logs))
            hso = claude_res.get("hookSpecificOutput") or {}
            self.assertEqual(hso.get("permissionDecision"), "allow")


# ─────────────────────────────────────────────────────────────────────────────
# 2. 三源压缩回看 (session_context_loader)
# ─────────────────────────────────────────────────────────────────────────────

class TestV60CompactionThreeSourceRecall(unittest.TestCase):
    """测试压缩记忆恢复时的三源信息注入、8,000 字符预算及回执容错。"""

    def setUp(self):
        self.mod = _load_hook_module("session_context_loader")

    def test_compaction_recall_headers_and_budget(self):
        """核验压缩恢复事件注入三大标题板块且总字符数 <= 8,000。"""
        with tempfile.TemporaryDirectory() as tmp_dir:
            work_dir = Path(tmp_dir)

            # 1. 创建课题三行锚点
            cae_dir = work_dir / ".cae"
            cae_dir.mkdir(parents=True, exist_ok=True)
            anchor_file = cae_dir / "project_anchors.md"
            anchor_file.write_text(
                "## 核心数学总纲\nNavier-Stokes 有限体积守恒型离散。\n"
                "## 已否决路线\n非守恒形式插值。\n"
                "## 现役数据批次\nbatch_20261209_01\n",
                encoding="utf-8"
            )

            # 2. 创建工兵回执
            receipts_dir = work_dir / "subagent_receipts"
            receipts_dir.mkdir(parents=True, exist_ok=True)
            receipt_data = {
                "schema_version": 1,
                "receipt_id": "rcpt_20261209_073000_agy_01",
                "timestamp": "2026-12-09T07:30:00Z",
                "target": "antigravity",
                "exit_code": 0,
                "summary": "边界相容性审查完成，确认无漏轴。",
            }
            (receipts_dir / "20261209_073000_agy_01.json").write_text(
                json.dumps(receipt_data, ensure_ascii=False), encoding="utf-8"
            )

            # 3. 构造 SessionStart 压缩触发事件
            payload = {
                "source": "compact",
                "session_id": "session-compact-test",
                "cwd": str(work_dir),
            }

            # 执行上下文提取
            if hasattr(self.mod, "build_compaction_context"):
                context_text = self.mod.build_compaction_context(work_dir, payload)
            elif hasattr(self.mod, "handle_session_start"):
                res = self.mod.handle_session_start(payload)
                context_text = str((res.get("hookSpecificOutput") or {}).get("additionalContext") or res.get("systemMessage") or "")
            else:
                res = self.mod.handle_context_check(payload, event_name="SessionStart")
                context_text = str((res.get("hookSpecificOutput") or {}).get("additionalContext") or res.get("systemMessage") or "")

            self.assertTrue(len(context_text) > 0, "未生成压缩记忆注入内容")
            # 刚性字符预算
            self.assertLessEqual(len(context_text), 8000, f"压缩记忆恢复超出 8,000 字符上限: {len(context_text)}")

            # 三源标题校验
            self.assertTrue(
                "用户对话历史" in context_text or "用户原话" in context_text,
                "缺少用户对话历史板块"
            )
            self.assertTrue(
                "主会话决策与课题锚点" in context_text or "project_anchors" in context_text,
                "缺少主会话决策与课题锚点板块"
            )
            self.assertTrue(
                "子代理执行摘要" in context_text or "subagent_receipts" in context_text or "边界相容性" in context_text,
                "缺少子代理执行摘要板块"
            )

    def test_subagent_receipts_corrupted_json_fault_tolerance(self):
        """核验 subagent_receipts/ 目录下存在损坏 JSON 或非 JSON 文件时安全容错，不抛出异常。"""
        with tempfile.TemporaryDirectory() as tmp_dir:
            work_dir = Path(tmp_dir)
            receipts_dir = work_dir / "subagent_receipts"
            receipts_dir.mkdir(parents=True, exist_ok=True)

            # 写入一个损坏的 JSON
            (receipts_dir / "broken.json").write_text("{invalid json content, missing quote", encoding="utf-8")
            # 写入一个空文件
            (receipts_dir / "empty.json").write_text("", encoding="utf-8")
            # 写入一个非 JSON 文本
            (receipts_dir / "notes.txt").write_text("random plain text", encoding="utf-8")
            # 写入一个有效回执
            valid_receipt = {
                "schema_version": 1,
                "receipt_id": "rcpt_valid_01",
                "timestamp": "2026-12-09T07:35:00Z",
                "target": "codex",
                "exit_code": 0,
                "summary": "有效工兵回执摘要内容",
            }
            (receipts_dir / "valid.json").write_text(json.dumps(valid_receipt, ensure_ascii=False), encoding="utf-8")

            if hasattr(self.mod, "_collect_subagent_receipt_summaries"):
                summaries = self.mod._collect_subagent_receipt_summaries(work_dir)
                self.assertIsInstance(summaries, list)
                joined = "\n".join(summaries)
                self.assertIn("有效工兵回执摘要内容", joined)
            else:
                payload = {"source": "compact", "session_id": "session-fault-tol", "cwd": str(work_dir)}
                res = self.mod.handle_context_check(payload, event_name="SessionStart")
                self.assertIsNotNone(res)

    def test_receipts_from_dot_agents_subagent_receipts_and_deduplication(self):
        """核验优先从 .agents/subagent_receipts/ 读取回执并与旧目录无缝去重。"""
        uw = _load_hook_module("user_words")
        loader = self.mod
        with tempfile.TemporaryDirectory() as tmp_dir:
            work_dir = Path(tmp_dir)

            new_rdir = work_dir / ".agents" / "subagent_receipts"
            new_rdir.mkdir(parents=True, exist_ok=True)
            old_rdir = work_dir / "subagent_receipts"
            old_rdir.mkdir(parents=True, exist_ok=True)

            # 1. 新目录中的回执
            r1 = {
                "schema_version": 1,
                "receipt_id": "rcpt_new_01",
                "target": "antigravity",
                "exit_code": 0,
                "summary": "新目录工兵任务完成",
            }
            (new_rdir / "rcpt_new_01.json").write_text(json.dumps(r1), encoding="utf-8")

            # 2. 旧目录中的遗留回执
            r2 = {
                "schema_version": 1,
                "receipt_id": "rcpt_old_02",
                "target": "codex",
                "exit_code": 0,
                "summary": "旧目录工兵任务完成",
            }
            (old_rdir / "rcpt_old_02.json").write_text(json.dumps(r2), encoding="utf-8")

            # 3. 两边均有的同名文件（应去重）
            (old_rdir / "rcpt_new_01.json").write_text(json.dumps(r1), encoding="utf-8")

            # user_words.load_subagent_receipts_summary 检验
            summary_txt = uw.load_subagent_receipts_summary(work_dir)
            self.assertIn("新目录工兵任务完成", summary_txt)
            self.assertIn("旧目录工兵任务完成", summary_txt)
            # 确认无重复 rcpt_new_01
            self.assertEqual(summary_txt.count("rcpt_new_01"), 1)

            # session_context_loader._collect_subagent_receipt_summaries 检验
            col_summaries = loader._collect_subagent_receipt_summaries(work_dir)
            joined = "\n".join(col_summaries)
            self.assertIn("新目录工兵任务完成", joined)
            self.assertIn("旧目录工兵任务完成", joined)
            self.assertEqual(joined.count("rcpt_new_01"), 1)

    def test_codex_sqlite_and_incremental_prompt_recall(self):
        """核验在无 JSONL transcript 时，通过 Codex SQLite 及 UserPromptSubmit 增量记录恢复三源记忆。"""
        import sqlite3
        ta = _load_hook_module("_lib.transcript_adapter")

        with tempfile.TemporaryDirectory() as tmp_dir:
            work_dir = Path(tmp_dir)
            state_dir = work_dir / "state"
            state_dir.mkdir()

            # 1. 创建模拟 Codex SQLite (含 thread_items)
            db_path = work_dir / "codex_history.sqlite"
            conn = sqlite3.connect(db_path)
            conn.execute(
                "CREATE TABLE thread_items (thread_id TEXT, turn_id TEXT, item_id TEXT, "
                "rollout_ordinal INTEGER, created_at_ms INTEGER, item_json TEXT, item_type TEXT)"
            )
            user_msg = {
                "type": "userMessage",
                "content": [{"type": "text", "text": "计算跨音速三维机翼气动升力线斜率"}]
            }
            conn.execute(
                "INSERT INTO thread_items VALUES (?, ?, ?, ?, ?, ?, ?)",
                ("session_cx_99", "turn_1", "item_1", 1, 1000, json.dumps(user_msg), "userMessage")
            )
            conn.commit()
            conn.close()

            # 验证 transcript_adapter 直接提取
            recs = ta.read_codex_sqlite_user_words(db_path, "session_cx_99")
            self.assertEqual(len(recs), 1)
            self.assertIn("跨音速三维机翼气动升力线斜率", recs[0]["content"])

            # 2. 模拟 UserPromptSubmit 增量写入
            ta.append_incremental_user_prompt(state_dir, "session_inc_88", "核查边界层网格 y+ 尺度")
            inc_recs = ta.read_incremental_user_prompts(state_dir, "session_inc_88")
            self.assertEqual(len(inc_recs), 1)
            self.assertIn("y+ 尺度", inc_recs[0]["content"])

            # 3. 验证三源压缩回看在仅有增量记录且无 transcript 时的恢复
            ctx = self.mod.build_compaction_context(
                work_dir,
                {"session_id": "session_inc_88", "source": "compact", "stateDir": str(state_dir)}
            )
            self.assertIn("y+ 尺度", ctx)
            self.assertLessEqual(len(ctx), 8000)


# ─────────────────────────────────────────────────────────────────────────────
# 3. reply_repeat_guard 与 Stop 门禁
# ─────────────────────────────────────────────────────────────────────────────

class TestV60ReplyRepeatGuardAndStopHook(unittest.TestCase):
    """测试 Stop 门禁的纯空正文追回、漏弹卡拦截（末尾 <= 300 字符）与单次记忆防死循环。"""

    def setUp(self):
        self.mod = _load_hook_module("reply_repeat_guard")

    def test_empty_response_blocks_stop(self):
        """核验助手仅有思考、无可见正文输出时，拦截 Stop 提示补充内容。"""
        with tempfile.TemporaryDirectory() as tmp_state:
            payload = {
                "conversationId": "test-empty-resp-001",
                "terminationReason": "model_stop",
                "latestAssistantText": "",  # 空正文
                "thought": "Thinking deeply about Navier-Stokes...",
                "stateDir": str(tmp_state),
            }
            res = self.mod.handle_stop_repeat_guard(payload)
            # 应拦截或返回 block
            decision = res.get("decision")
            self.assertIn(decision, ("block", "deny"))
            msg = str(res.get("systemMessage") or res.get("reason") or "")
            self.assertTrue("空" in msg or "思考" in msg or "正文" in msg or "内容" in msg)

    def test_empty_response_stop_hook_active_allows(self):
        """核验当 payload.stop_hook_active 为 True 时，直接放行避免无限递归。"""
        payload = {
            "conversationId": "test-empty-active-001",
            "terminationReason": "model_stop",
            "latestAssistantText": "",
            "thought": "Thinking deeply...",
            "stop_hook_active": True,
        }
        res = self.mod.handle_stop_repeat_guard(payload)
        self.assertEqual(res.get("decision"), "allow")

    def test_empty_response_single_turn_anti_loop(self):
        """核验空正文追回在同一回合中只拦截 1 次，再次触发时安全放行。"""
        with tempfile.TemporaryDirectory() as tmp_state:
            payload = {
                "conversationId": "test-empty-anti-loop-001",
                "turnId": "turn_empty_01",
                "terminationReason": "model_stop",
                "latestAssistantText": "",
                "thought": "Thinking deeply...",
                "stateDir": str(tmp_state),
            }
            res1 = self.mod.handle_stop_repeat_guard(payload)
            self.assertEqual(res1.get("decision"), "block")

            res2 = self.mod.handle_stop_repeat_guard(payload)
            self.assertEqual(res2.get("decision"), "allow", "同一轮次第二次空正文触发必须放行防死循环！")

    def test_handle_claude_stop_block_response_structure(self):
        """核验 handle_claude_stop 拦截时返回标准 Claude/Codex 顶层 decision: block 协议字典。"""
        with tempfile.TemporaryDirectory() as tmp_state, tempfile.TemporaryDirectory() as tmp_log:
            state_p = Path(tmp_state)
            log_p = Path(tmp_log)
            payload = {
                "conversationId": "test-claude-stop-block",
                "turnId": "turn_cs_01",
                "latestAssistantText": "",
                "thought": "Thinking...",
            }
            res = self.mod.handle_claude_stop(payload, state_p, log_p)
            self.assertEqual(res.get("decision"), "block")
            reason = res.get("reason")
            self.assertIsInstance(reason, str)
            self.assertTrue(len(reason) > 0)
            self.assertEqual(res.get("systemMessage"), reason)
            hso = res.get("hookSpecificOutput")
            self.assertIsInstance(hso, dict)
            self.assertEqual(hso.get("permissionDecision"), "deny")
            self.assertEqual(hso.get("permissionDecisionReason"), reason)

            # 正常放行时返回空字典
            safe_payload = {
                "conversationId": "test-claude-stop-allow",
                "latestAssistantText": "正常可见回复",
                "thought": "",
            }
            res_safe = self.mod.handle_claude_stop(safe_payload, state_p, log_p)
            self.assertEqual(res_safe, {})

    def test_extract_transcript_content_blocks_nested_and_card_avoid_block(self):
        """核验解析 Claude Code/Codex 真实嵌套 transcript 并提取提问卡避免误阻断。"""
        with tempfile.TemporaryDirectory() as tmp_dir:
            work_dir = Path(tmp_dir)
            tp_file = work_dir / "transcript.jsonl"
            # 写入嵌套 Claude Code 格式 JSONL：
            # 轮次 1: user
            # 轮次 2: assistant content 包含 thinking + tool_use(AskUserQuestion) + text
            events = [
                {
                    "type": "user",
                    "message": {
                        "role": "user",
                        "content": "请对网格划分给出方案选项"
                    }
                },
                {
                    "type": "assistant",
                    "message": {
                        "role": "assistant",
                        "content": [
                            {"type": "thinking", "thinking": "Let me ponder mesh discretization..."},
                            {"type": "tool_use", "id": "tu_1", "name": "AskUserQuestion", "input": {"prompt": "选择网格方案"}},
                            {"type": "text", "text": "分析完成。\n请确认以下选项：\n1. 结构网格\n2. 非结构网格"}
                        ]
                    }
                }
            ]
            tp_file.write_text("\n".join(json.dumps(e, ensure_ascii=False) for e in events) + "\n", encoding="utf-8")

            # 1. 验证 extract_transcript_content_blocks 抽取结果
            text_str, has_thought, called_tools = self.mod.extract_transcript_content_blocks(tp_file)
            self.assertIn("请确认以下选项", text_str)
            self.assertTrue(has_thought)
            self.assertIn("AskUserQuestion", called_tools)

            # 2. 验证 handle_stop_repeat_guard 通过 transcriptPath 解析到 AskUserQuestion 后不触发漏弹卡误拦截
            payload = {
                "conversationId": "test-transcript-card-001",
                "transcriptPath": str(tp_file),
                "stateDir": str(work_dir),
            }
            res = self.mod.handle_stop_repeat_guard(payload)
            self.assertEqual(res.get("decision"), "allow", "本轮已调用 AskUserQuestion 提问卡，绝不应误报漏弹卡！")

    def test_choice_elicitation_without_tool_blocks_stop(self):
        """核验尾段 300 字符内出现明确选择题决策特征但未调提问卡片工具时，拦截 Stop。"""
        with tempfile.TemporaryDirectory() as tmp_state:
            state_dir = Path(tmp_state)
            turn_state_file = state_dir / "turn_state.json"

            trailing_text = "经过上述推导，当前存在两套边界离散方案。\n请确认以下选项：\n1. 采用二阶迎风格式\n2. 采用中心差分加人工粘性\n请拍板选择："
            payload = {
                "conversationId": "test-missing-card-001",
                "terminationReason": "model_stop",
                "latestAssistantText": "前面两千字的分析论述..." + trailing_text,
                "calledToolsInTurn": ["run_command"],  # 未调用 ask_question / AskUserQuestion
                "stateDir": str(state_dir),
            }

            res = self.mod.handle_stop_repeat_guard(payload)
            self.assertEqual(res.get("decision"), "block")
            msg = str(res.get("systemMessage") or res.get("reason") or "")
            self.assertTrue("提问" in msg or "卡片" in msg or "ask_question" in msg or "选项" in msg)

    def test_choice_elicitation_single_shot_anti_loop(self):
        """核验漏弹卡拦截在同一回合最多触发 1 次，再次触发时必须放行以彻底防止死循环。"""
        with tempfile.TemporaryDirectory() as tmp_state:
            state_dir = Path(tmp_state)
            trailing_text = "请确认以下选项：\n1. 方案 A\n2. 方案 B"
            payload = {
                "conversationId": "test-anti-loop-001",
                "turnId": "turn_12345",
                "terminationReason": "model_stop",
                "latestAssistantText": trailing_text,
                "calledToolsInTurn": [],
                "stateDir": str(state_dir),
            }

            # 第 1 次：拦截并提示
            res1 = self.mod.handle_stop_repeat_guard(payload)
            self.assertEqual(res1.get("decision"), "block")

            # 第 2 次（同一输入轮次或模型再次触发 Stop）：防死循环放行
            res2 = self.mod.handle_stop_repeat_guard(payload)
            self.assertEqual(res2.get("decision"), "allow", "同一轮次第二次触发 Stop 必须放行，防止死循环！")

    def test_choice_elicitation_single_shot_anti_loop_regenerated_text(self):
        """核验模型在同一轮次重新生成不同文本时，凭借 turnId 或 prompt_hash 仍能防死循环放行。"""
        with tempfile.TemporaryDirectory() as tmp_state:
            state_dir = Path(tmp_state)
            payload1 = {
                "conversationId": "test-anti-loop-regen",
                "turnId": "current",
                "prompt": "请帮我决定后续步骤",
                "terminationReason": "model_stop",
                "latestAssistantText": "请从以下选项中选择：\n1. 方案 A\n2. 方案 B",
                "calledToolsInTurn": [],
                "stateDir": str(state_dir),
            }
            # 第 1 次：拦截并提示
            res1 = self.mod.handle_stop_repeat_guard(payload1)
            self.assertEqual(res1.get("decision"), "block")

            # 第 2 次：模型重新生成了不同字面的文本，但属同一 prompt 轮次
            payload2 = {
                "conversationId": "test-anti-loop-regen",
                "turnId": "current",
                "prompt": "请帮我决定后续步骤",
                "terminationReason": "model_stop",
                "latestAssistantText": "请确认以下选项：\n1. 方案 1\n2. 方案 2",
                "calledToolsInTurn": [],
                "stateDir": str(state_dir),
            }
            res2 = self.mod.handle_stop_repeat_guard(payload2)
            self.assertEqual(res2.get("decision"), "allow", "模型重新生成不同文本时，同一 prompt 轮次仍应安全放行防止死循环！")

    def test_state_dir_fallback_without_payload_statedir(self):
        """核验 payload 缺少 stateDir 且环境变量未设置时，安全回退到默认数据目录并能正常写盘。"""
        with tempfile.TemporaryDirectory() as tmp_state:
            state_dir = Path(tmp_state)
            with mock.patch.object(self.mod.user_words, "resolve_data_dirs", return_value=(state_dir, state_dir)):
                payload = {
                    "conversationId": "test-no-statedir-001",
                    "turnId": "turn_nostatedir",
                    "terminationReason": "model_stop",
                    "latestAssistantText": "请确认以下选项：\n1. 方案 A\n2. 方案 B",
                    "calledToolsInTurn": [],
                }
                res1 = self.mod.handle_stop_repeat_guard(payload)
                self.assertEqual(res1.get("decision"), "block")
                # 状态文件应写入 fallback state_dir
                state_file = state_dir / "test-no-statedir-001_turn_state.json"
                self.assertTrue(state_file.is_file())
                # 再次调用，能从回退目录中读到状态并放行
                res2 = self.mod.handle_stop_repeat_guard(payload)
                self.assertEqual(res2.get("decision"), "allow")

    def test_anti_loop_holds_when_assistant_text_changes(self):
        """核验当同一回合中模型重试生成了不同措辞文本时，单次防死循环拦截仍然生效放行。"""
        with tempfile.TemporaryDirectory() as tmp_state:
            state_dir = Path(tmp_state)
            conv_id = "test-anti-loop-text-change-001"
            turn_id = "turn_retry_999"

            # 第一次模型生成：措辞 A
            payload1 = {
                "conversationId": conv_id,
                "turnId": turn_id,
                "prompt": "请评估网格收敛性",
                "terminationReason": "model_stop",
                "latestAssistantText": "第一版回复分析完毕。\n请确认以下选项：\n1. 细化网格\n2. 保持粗网格",
                "calledToolsInTurn": [],
                "stateDir": str(state_dir),
            }
            res1 = self.mod.handle_stop_repeat_guard(payload1)
            self.assertEqual(res1.get("decision"), "block")

            # 第二次模型生成：措辞 B（文本完全变化，但属于同一 turn/prompt）
            payload2 = {
                "conversationId": conv_id,
                "turnId": turn_id,
                "prompt": "请评估网格收敛性",
                "terminationReason": "model_stop",
                "latestAssistantText": "经重新核算雅可比行列式，建议调整方案。\n请拍板选择：\n- 方案一\n- 方案二",
                "calledToolsInTurn": [],
                "stateDir": str(state_dir),
            }
            res2 = self.mod.handle_stop_repeat_guard(payload2)
            self.assertEqual(res2.get("decision"), "allow", "同轮次即使助手文本变化，亦必须依据 turnId/prompt 触发防死循环放行！")

    def test_state_persistence_without_state_dir_or_env_vars(self):
        """核验当 payload 无 stateDir 且环境变量未设置时，回退至 resolve_data_dirs 并成功持久化状态。"""
        with mock.patch.dict(os.environ, {}, clear=True):
            # 确保环境变量剥离
            os.environ.pop("PLUGIN_DATA", None)
            os.environ.pop("USER_GUARD_STATE_DIR", None)

            with tempfile.TemporaryDirectory() as tmp_user_data:
                fake_data_dir = Path(tmp_user_data) / "fallback_state"
                fake_data_dir.mkdir(parents=True, exist_ok=True)

                with mock.patch.object(self.mod.user_words, "resolve_data_dirs", return_value=(fake_data_dir, fake_data_dir)):
                    conv_id = "test-fallback-state-001"
                    payload = {
                        "conversationId": conv_id,
                        "turnId": "turn_fallback_01",
                        "terminationReason": "model_stop",
                        "latestAssistantText": "分析完成。\n请选择：\n1. A\n2. B",
                        "calledToolsInTurn": [],
                    }
                    res = self.mod.handle_stop_repeat_guard(payload)
                    self.assertEqual(res.get("decision"), "block")

                    # 验证回退状态文件已成功落盘
                    expected_state_file = fake_data_dir / f"{conv_id}_turn_state.json"
                    self.assertTrue(expected_state_file.is_file(), f"未在回退目录落盘状态文件: {expected_state_file}")
                    state_data = json.loads(expected_state_file.read_text(encoding="utf-8"))
                    self.assertIn("missing_card_nudge_shown", state_data)

    def test_choice_elicitation_not_triggered_by_mid_text(self):
        """核验提问关键词仅出现在正文中部、尾部 300 字符为正常阐述时，严禁误触发拦截。"""
        mid_text = "在早先的架构评审中，团队曾提出'请确认以下选项'的讨论分支。\n"
        tail_text = "最终经实机算例核算，守恒残差已收敛至 1.0e-7，全部离线单测通过，符合工程交付验收标准。"
        full_text = mid_text + ("详细推导数据 " * 50) + tail_text

        payload = {
            "conversationId": "test-mid-text-001",
            "terminationReason": "model_stop",
            "latestAssistantText": full_text,
            "calledToolsInTurn": [],
        }
        res = self.mod.handle_stop_repeat_guard(payload)
        self.assertEqual(res.get("decision"), "allow", "提问词在正文中部时绝不应触发漏弹卡拦截！")

    def test_legitimate_response_with_question_card_passes_stop(self):
        """核验已正确调用提问卡片工具时，正常放行 Stop。"""
        payload = {
            "conversationId": "test-legit-001",
            "terminationReason": "model_stop",
            "latestAssistantText": "请确认以下选项：\n1. 方案 A\n2. 方案 B",
            "calledToolsInTurn": ["ask_question"],  # 已调用提问工具
        }
        res = self.mod.handle_stop_repeat_guard(payload)
        self.assertEqual(res.get("decision"), "allow")


class TestV60HandoffGateMicrokernel(unittest.TestCase):
    """测试 handoff_gate.py 微内核的原生交接处理与事件参数提取。"""

    def setUp(self):
        self.mod = _load_hook_module("handoff_gate")

    def test_native_handoff_pre_tool_use_no_name_error(self):
        """核验 PreToolUse 事件调用 _handle_native_handoff 时正确提取 ev，不发生 NameError。"""
        with tempfile.TemporaryDirectory() as tmp_dir:
            handoff_dir = Path(tmp_dir)
            payload = {
                "hook_event_name": "PreToolUse",
                "session_id": "test_pre_tool_session",
                "turn_count": 5,
            }
            res = self.mod._handle_native_handoff(
                payload=payload,
                handoff_dir=handoff_dir,
                mode="advisory",
                limit=15,
                client="claude",
            )
            self.assertEqual(res, {})

    def test_native_handoff_session_start_reminder(self):
        """核验 SessionStart 事件调用时输出交接同步提醒。"""
        with tempfile.TemporaryDirectory() as tmp_dir:
            handoff_dir = Path(tmp_dir)
            payload = {
                "hookEventName": "SessionStart",
                "session_id": "test_start_session",
            }
            res = self.mod._handle_native_handoff(
                payload=payload,
                handoff_dir=handoff_dir,
                mode="advisory",
                limit=15,
                client="codex",
            )
            self.assertIn("systemMessage", res)
            self.assertIn("Codex", res["systemMessage"])


# ─────────────────────────────────────────────────────────────────────────────
# 4. 钩子微内核文件体积约束 (<= 45 KB)
# ─────────────────────────────────────────────────────────────────────────────

class TestV60HookFileSizeConstraint(unittest.TestCase):
    """测试 5 大核心钩子文件尺寸均 <= 45 KB (46,080 字节)。"""

    MAX_HOOK_BYTES = 46080  # 45 KB

    HOOK_FILES = [
        "status_guard.py",
        "session_context_loader.py",
        "user_words.py",
        "reply_repeat_guard.py",
        "handoff_gate.py",
    ]

    def test_hook_files_under_45kb_limit(self):
        """核验 5 个核心钩子文件体积全部严格限制在 45 KB 刚性预算以内。"""
        oversized = []
        for name in self.HOOK_FILES:
            target = HOOKS_DIR / name
            self.assertTrue(target.is_file(), name)
            size = target.stat().st_size
            if size > self.MAX_HOOK_BYTES:
                oversized.append(f"{name} ({size} 字节 > {self.MAX_HOOK_BYTES} 字节)")

        self.assertEqual(
            oversized, [],
            f"以下核心钩子文件超出 45 KB 微内核体积预算：\n" + "\n".join(oversized)
        )


# ─────────────────────────────────────────────────────────────────────────────
# 5. 端到端 uguard_hook 调度与异常防回归
# ─────────────────────────────────────────────────────────────────────────────

class TestV60UguardHookDispatch(unittest.TestCase):
    """测试 uguard_hook 单入口分发调度与 _run_native_handoff 零 NameError / 零未定义变量。"""

    def setUp(self):
        self.mod = _load_hook_module("uguard_hook")

    def test_dispatch_hook_event_claude_and_codex_end_to_end(self):
        """测试 claude 与 codex 在 PreToolUse / SessionStart / Stop 下的端到端分发无 NameError 异常。"""
        with tempfile.TemporaryDirectory() as tmp_dir:
            base_p = Path(tmp_dir)
            state_p = base_p / "hooks" / "state"
            state_p.mkdir(parents=True, exist_ok=True)
            log_p = base_p / "hooks" / "logs"
            log_p.mkdir(parents=True, exist_ok=True)

            clients = ["claude", "codex"]
            events = ["PreToolUse", "SessionStart", "Stop"]

            for client in clients:
                for event in events:
                    with self.subTest(client=client, event=event):
                        payload: Dict[str, Any] = {
                            "session_id": f"test-dispatch-{client}-{event}",
                            "hook_event_name": event,
                            "_client": client,
                            "cwd": str(base_p),
                        }
                        if event == "PreToolUse":
                            payload["tool_name"] = "Bash"
                            payload["tool_input"] = {"command": "git --no-pager status"}
                        elif event == "SessionStart":
                            payload["source"] = "startup"
                        elif event == "Stop":
                            payload["latestAssistantText"] = "分析完毕，守恒残差收敛正常。"
                            payload["calledToolsInTurn"] = []

                        # 执行分派，绝不允许抛出 NameError 或未捕获异常
                        try:
                            res = self.mod.dispatch_hook_event(
                                client=client,
                                event=event,
                                payload=payload,
                                state_dir_str=str(state_p),
                                log_dir_str=str(log_p),
                            )
                        except Exception as exc:
                            self.fail(f"dispatch_hook_event({client}, {event}) 抛出异常: {type(exc).__name__}: {exc}")

                        self.assertIsInstance(res, dict)

    def test_run_native_handoff_no_name_error_for_ev(self):
        """核验 _run_native_handoff 无论输入何种事件，内部均无 NameError(ev)。"""
        with tempfile.TemporaryDirectory() as tmp_handoff:
            handoff_dir = Path(tmp_handoff)

            for ev_name in ["PreToolUse", "SessionStart", "Stop", "PostCompact"]:
                payload = {
                    "session_id": "test-handoff-ev-001",
                    "hook_event_name": ev_name,
                }
                try:
                    res = self.mod._run_native_handoff(
                        payload,
                        ev_name,
                        "claude",
                        handoff_dir,
                        cli_mode="advisory",
                        cli_limit=0,
                    )
                except NameError as ne:
                    self.fail(f"_run_native_handoff 抛出 NameError: {ne}")
                except Exception as exc:
                    self.fail(f"_run_native_handoff 抛出未知异常: {type(exc).__name__}: {exc}")

                self.assertIsInstance(res, dict)


class TestV60MainSessionAuditHardening(unittest.TestCase):
    """主会话 R6 复核补齐回归：工作区内子禁区防误报自锁、三源回看含主对话与原生子代理、R3.6 防谎报。"""

    def test_workspace_subdir_deny_read_does_not_false_self_lock(self):
        """核验将工作区内的敏感子目录设为 deny_read_paths 时不误触发自锁，且兄弟正常文件放行、父目录递归检索拦截。"""
        sg = _load_hook_module("status_guard")
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            ws = base / "project"
            secret_sub = ws / "secrets"
            secret_sub.mkdir(parents=True)
            (secret_sub / "token.txt").write_text("sec", encoding="utf-8")
            normal_f = ws / "solver.py"
            normal_f.write_text("x = 1\n", encoding="utf-8")
            state_dir = base / "state"
            state_dir.mkdir()
            sid = "sub-deny-001"
            (state_dir / f"{sid}_deny_paths.json").write_text(
                json.dumps({"deny_read_paths": [str(secret_sub)]}), encoding="utf-8"
            )

            # 1. 读取工作区内其他正常兄弟文件必须放行（绝不能误报自锁或被 SearchPath or 分支误拦）
            ok_res = sg.evaluate_tool_invocation("read_file", {"Path": str(normal_f)}, cwd=str(ws), session_id=sid, state_dir=state_dir)
            self.assertEqual(ok_res.get("decision"), "allow", f"正常兄弟文件被误拦: {ok_res}")

            # 2. 直接读取子禁区文件必须硬拦截
            deny_res = sg.evaluate_tool_invocation("read_file", {"Path": str(secret_sub / "token.txt")}, cwd=str(ws), session_id=sid, state_dir=state_dir)
            self.assertEqual(deny_res.get("decision"), "deny")

            # 3. 对整个工作区根目录执行递归 SearchPath 检索（会覆盖子禁区）必须拦截
            grep_res = sg.evaluate_tool_invocation("grep_search", {"SearchPath": str(ws)}, cwd=str(ws), session_id=sid, state_dir=state_dir)
            self.assertEqual(grep_res.get("decision"), "deny")

    def test_three_source_recall_includes_main_dialogue_and_native_subagent_from_transcript(self):
        """核验压缩恢复时从 transcript 同时提取用户原话、主对话近期进展要点及同端原生子代理汇报。"""
        loader = _load_hook_module("session_context_loader")
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            tp = ws / "transcript.jsonl"
            events = [
                {"type": "USER_INPUT", "content": "请检查通量守恒性"},
                {"type": "PLANNER_RESPONSE", "content": "已完成有限体积界面通量核对，离散守恒残差达机器精度。"},
                {"type": "USER_INPUT", "content": "[Message] sender=subagent99 content=子代理完成网格收敛阶复核，二阶精度达标。"},
            ]
            tp.write_text("\n".join(json.dumps(e, ensure_ascii=False) for e in events), encoding="utf-8")
            ctx = loader.build_compaction_context(ws, {"source": "compact", "transcriptPath": str(tp)})
            self.assertIn("请检查通量守恒性", ctx)
            self.assertIn("主对话近期进展要点", ctx)
            self.assertIn("离散守恒残差达机器精度", ctx)
            self.assertIn("native:subagent99", ctx)
            self.assertLessEqual(len(ctx), 8000)

    def test_r36_false_all_pass_claim_blocked_once(self):
        """核验携带失败测试退出码却宣称全套通过时，Stop 钩子按 R3.6 单次阻断并防死循环。"""
        rg = _load_hook_module("reply_repeat_guard")
        with tempfile.TemporaryDirectory() as st_tmp:
            payload = {
                "conversationId": "conv-r36",
                "turnId": "turn-01",
                "stateDir": st_tmp,
                "lastTestExitCode": 1,
                "latestAssistantText": "单元测试已执行完毕，全套通过，可随时发版。",
            }
            first = rg.handle_stop_repeat_guard(payload)
            self.assertEqual(first.get("decision"), "block")
            self.assertIn("R3.6", first.get("reason", ""))
            second = rg.handle_stop_repeat_guard(payload)
            self.assertEqual(second.get("decision"), "allow")

    def test_antigravity_stop_protojson_strict_two_key_contract_and_grill_me_intro(self):
        """核验 Antigravity Stop 严格输出 protojson 双键 {"decision": "continue", "reason": ...}，捕获冒号悬空漏弹卡并兼容 continuationActive。"""
        uh = _load_hook_module("uguard_hook")
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            tp = base / "transcript.jsonl"
            tp.write_text(
                "\n".join([
                    json.dumps({"step_index": 1, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "/grill-me 按你建议计划做好"}),
                    json.dumps({
                        "step_index": 2,
                        "source": "MODEL",
                        "type": "PLANNER_RESPONSE",
                        "content": "下面按 /grill-me 逐题对齐设计分支（每次 1 题），先确认第一个决策点：",
                    }),
                ]) + "\n",
                encoding="utf-8",
            )
            stop_payload = {
                "conversationId": "conv-agy-proto-001",
                "hookEventName": "Stop",
                "terminationReason": "NO_TOOL_CALL",
                "continuationActive": False,
                "lastUserInput": "/grill-me 按你建议计划做好",
                "transcriptPath": str(tp),
                "stateDir": str(base),
            }
            out1 = uh.dispatch_hook_event("antigravity", "Stop", stop_payload)
            self.assertEqual(out1.get("decision"), "continue", f"Antigravity Stop 必须返回 continue 才能阻止停机: {out1}")
            self.assertEqual(set(out1.keys()), {"decision", "reason"}, f"protojson 严禁输出 systemMessage 等额外键: {out1}")
            self.assertIn("ask_question", out1["reason"])

            # continuationActive=True 时必须立即放行且仅含 {"decision": "allow"}
            out_cont = uh.dispatch_hook_event(
                "antigravity",
                "Stop",
                {**stop_payload, "lastUserInput": "新的一轮输入", "continuationActive": True},
            )
            self.assertEqual(out_cont, {"decision": "allow"})

            # USER_CANCELED / ERROR 等非正常终止绝不强行 continue
            out_cancel = uh.dispatch_hook_event(
                "antigravity",
                "Stop",
                {**stop_payload, "lastUserInput": "又一轮输入", "terminationReason": "USER_CANCELED"},
            )
            self.assertEqual(out_cancel, {"decision": "allow"})

            # 当 transcript 中已存在 CORTEX_STEP_TYPE_ASK_QUESTION 时，绝不误拦
            tp_ok = base / "transcript_with_card.jsonl"
            tp_ok.write_text(
                "\n".join([
                    json.dumps({"step_index": 1, "source": "USER_EXPLICIT", "type": "USER_INPUT", "content": "/grill-me"}),
                    json.dumps({"step_index": 2, "source": "MODEL", "type": "PLANNER_RESPONSE", "content": "现在正式弹出 /grill-me 第 1 题（共 4 题，逐题确认）："}),
                    json.dumps({"step_index": 3, "type": "CORTEX_STEP_TYPE_ASK_QUESTION", "askQuestion": {"questions": []}}),
                ]) + "\n",
                encoding="utf-8",
            )
            out_ok = uh.dispatch_hook_event(
                "antigravity",
                "Stop",
                {**stop_payload, "conversationId": "conv-agy-proto-002", "transcriptPath": str(tp_ok)},
            )
            self.assertEqual(out_ok, {"decision": "allow"})

            # 普通单句礼貌结语不误拦
            out_polite = uh.dispatch_hook_event(
                "antigravity",
                "Stop",
                {
                    "conversationId": "conv-agy-proto-003",
                    "terminationReason": "NO_TOOL_CALL",
                    "lastUserInput": "检查完成",
                    "latestAssistantText": "全部离线门禁均已通过。如需将当前工作区改动在本地分支归档提交，请告知。",
                    "stateDir": str(base),
                },
            )
            self.assertEqual(out_polite, {"decision": "allow"})


if __name__ == '__main__':
    unittest.main()
