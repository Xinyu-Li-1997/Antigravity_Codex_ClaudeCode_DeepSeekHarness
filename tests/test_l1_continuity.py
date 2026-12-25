# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""L1 连续性钩子（原话提取、Codex 只读 SQLite 快照、压缩静默恢复、空回复检测）单元测试。"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from runtime.l1_continuity import handoff, recovery, transcript, uguard_hook


class TestL1Continuity(unittest.TestCase):
    def test_extract_user_words_and_clean_blocks(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l1-words-") as tmp:
            tp = Path(tmp) / "transcript.jsonl"
            lines = [
                json.dumps({"type": "USER_INPUT", "content": "<USER_REQUEST>先核对 Galerkin 有限元弱形式通量守恒</USER_REQUEST><ADDITIONAL_METADATA>meta</ADDITIONAL_METADATA>"}),
                json.dumps({"type": "event_msg", "payload": {"type": "user_message", "message": "第二轮指令：导出收敛阶表格"}}),
                json.dumps({"type": "user", "message": {"role": "user", "content": [{"type": "text", "text": "第三轮：检查边界条件"}]}}),
            ]
            tp.write_text("\n".join(lines) + "\n", encoding="utf-8")
            words = transcript.extract_user_words_from_jsonl(tp)
            self.assertEqual([w["content"] for w in words], [
                "先核对 Galerkin 有限元弱形式通量守恒",
                "第二轮指令：导出收敛阶表格",
                "第三轮：检查边界条件",
            ])

    def test_codex_sqlite_readonly_recovery_without_history_module(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l1-codex-") as tmp:
            codex_home = Path(tmp) / ".codex"
            codex_home.mkdir()
            db = codex_home / "thread_history_1.sqlite"
            conn = sqlite3.connect(db)
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("CREATE TABLE thread_items (thread_id TEXT, rollout_ordinal INTEGER, item_json TEXT)")
            conn.execute(
                "INSERT INTO thread_items VALUES (?, ?, ?)",
                ("thr-001", 1, json.dumps({"type": "event_msg", "payload": {"type": "user_message", "message": "验证网格独立性"}})),
            )
            conn.commit()
            conn.close()

            mtime_before = db.stat().st_mtime_ns
            records = transcript.extract_codex_sqlite_user_words("thr-001", codex_home=codex_home)
            self.assertEqual(len(records), 1)
            self.assertEqual(records[0]["content"], "验证网格独立性")
            self.assertEqual(db.stat().st_mtime_ns, mtime_before)
            # 在独立干净子进程中导入 L1，确保不拉入 runtime.history
            probe = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", "-c", "import sys, runtime.l1_continuity.uguard_hook; assert 'runtime.history' not in sys.modules"],
                cwd=REPO_ROOT,
                check=True,
            )
            self.assertEqual(probe.returncode, 0)

    def test_quiet_session_start_for_codex_and_claude(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l1-quiet-") as tmp:
            root = Path(tmp)
            state_dir = root / "state"
            cwd = root / "proj"
            (cwd / ".cae").mkdir(parents=True)
            (cwd / ".cae" / "project_anchors.md").write_text("核心指标：二阶空间收敛，rtol=1e-8", encoding="utf-8")
            recovery.append_user_prompt(state_dir, "sess-42", "保留守恒通量格式")

            for client in ("codex", "claude"):
                resp = uguard_hook.dispatch(
                    client,
                    "SessionStart",
                    {"session_id": "sess-42", "source": "compact", "cwd": str(cwd)},
                    state_dir,
                )
                self.assertNotIn("systemMessage", resp)
                ctx = resp.get("hookSpecificOutput", {}).get("additionalContext", "")
                self.assertIn("保留守恒通量格式", ctx)
                self.assertIn("二阶空间收敛", ctx)

    def test_antigravity_checkpoint_recovery_protojson_and_idempotency(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l1-agy-") as tmp:
            root = Path(tmp)
            state_dir = root / "state"
            cwd = root / "proj"
            cwd.mkdir()
            tp = root / "transcript.jsonl"
            tp.write_text(
                "\n".join([
                    json.dumps({"type": "USER_INPUT", "content": "<USER_REQUEST>保持单一 Python 3.14 基线</USER_REQUEST>"}),
                    # 系统消息里含旧版误判关键词也不得触发任何异常行为
                    json.dumps({"type": "SYSTEM_MESSAGE", "source": "SYSTEM", "content": "note: this conversation grew too large"}),
                    json.dumps({"type": "CHECKPOINT", "step_index": 255}),
                ]) + "\n",
                encoding="utf-8",
            )
            payload = {"conversationId": "conv-9", "cwd": str(cwd), "transcriptPath": str(tp)}
            first = uguard_hook.dispatch("antigravity", "PreInvocation", payload, state_dir)
            steps = first.get("injectSteps", [])
            self.assertEqual(len(steps), 1)
            msg_text = steps[0]["systemMessage"]["systemMessage"]
            self.assertIn("保持单一 Python 3.14 基线", msg_text)

            # 同一 checkpoint step 不重复注入
            second = uguard_hook.dispatch("antigravity", "PreInvocation", payload, state_dir)
            self.assertEqual(second, {"injectSteps": []})

    def test_stop_empty_reply_vs_normal_chinese_and_pretooluse_noop(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l1-stop-") as tmp:
            root = Path(tmp)
            state_dir = root / "state"
            empty_tp = root / "empty.jsonl"
            empty_tp.write_text(
                "\n".join([
                    json.dumps({"type": "USER_INPUT", "content": "检查代码"}),
                    json.dumps({"type": "PLANNER_RESPONSE", "thinking": "正在思考……", "response": ""}),
                ]) + "\n",
                encoding="utf-8",
            )
            env_iso = {"UGUARD_HISTORY_STATE_DIR": str(root / "no-hist")}
            with mock.patch.dict(os.environ, env_iso, clear=False):
                agy_empty = uguard_hook.dispatch("antigravity", "Stop", {"transcriptPath": str(empty_tp)}, state_dir)
                self.assertEqual(agy_empty.get("decision"), "continue")
                self.assertEqual(set(agy_empty.keys()), {"decision", "reason"})

                codex_empty = uguard_hook.dispatch("codex", "Stop", {"transcript_path": str(empty_tp)}, state_dir)
                self.assertEqual(codex_empty.get("decision"), "block")

                # 取消态直接放行
                agy_cancel = uguard_hook.dispatch(
                    "antigravity",
                    "Stop",
                    {"transcriptPath": str(empty_tp), "terminationReason": "USER_CANCELED"},
                    state_dir,
                )
                self.assertEqual(agy_cancel, {"decision": "allow"})

                # Codex 纯文本冒号提示正常放行（命令行模式未必具备交互提问工具）
                codex_prompt_payload = {
                    "transcript_path": str(empty_tp),
                    "last_assistant_message": "可选方案如下：\n1. 方案 A\n2. 方案 B\n请确认：",
                }
                self.assertEqual(uguard_hook.dispatch("codex", "Stop", codex_prompt_payload, state_dir), {})

                # Antigravity 正常中文句号回复直接放行
                agy_normal = {
                    "conversationId": "conv-normal",
                    "latestAssistantText": "已完成全部检查并输出核对结果。",
                }
                self.assertEqual(uguard_hook.dispatch("antigravity", "Stop", agy_normal, state_dir), {"decision": "allow"})

                # Antigravity 悬空冒号结尾且无工具调用：单次触发 continue，同轮第二次去重放行
                colon_payload = {
                    "conversationId": "conv-colon",
                    "latestAssistantText": "下面我们逐项确认两处关键取舍：",
                }
                first_colon = uguard_hook.dispatch("antigravity", "Stop", colon_payload, state_dir)
                self.assertEqual(first_colon.get("decision"), "continue")
                self.assertIn("ask_question", first_colon.get("reason", ""))
                second_colon = uguard_hook.dispatch("antigravity", "Stop", colon_payload, state_dir)
                self.assertEqual(second_colon, {"decision": "allow"})

                # continuationActive 与 MAX_FORCED_INVOCATIONS 绝不循环触发
                self.assertEqual(
                    uguard_hook.dispatch(
                        "antigravity",
                        "Stop",
                        {"conversationId": "conv-c2", "latestAssistantText": "请确认：", "continuationActive": True},
                        state_dir,
                    ),
                    {"decision": "allow"},
                )
                self.assertEqual(
                    uguard_hook.dispatch(
                        "antigravity",
                        "Stop",
                        {"conversationId": "conv-c3", "latestAssistantText": "请确认：", "terminationReason": "MAX_FORCED_INVOCATIONS"},
                        state_dir,
                    ),
                    {"decision": "allow"},
                )

                # 已包含工具调用或位于未闭合代码块内的冒号不误触发
                tool_tp = root / "with_tool.jsonl"
                tool_tp.write_text(
                    "\n".join([
                        json.dumps({"type": "USER_INPUT", "content": "继续"}),
                        json.dumps({"type": "PLANNER_RESPONSE", "response": "请确认：", "toolCalls": [{"name": "ask_question"}]}),
                    ]) + "\n",
                    encoding="utf-8",
                )
                self.assertEqual(
                    uguard_hook.dispatch(
                        "antigravity",
                        "Stop",
                        {"conversationId": "conv-tool", "transcriptPath": str(tool_tp), "latestAssistantText": "请确认："},
                        state_dir,
                    ),
                    {"decision": "allow"},
                )
                self.assertEqual(
                    uguard_hook.dispatch(
                        "antigravity",
                        "Stop",
                        {"conversationId": "conv-fence", "latestAssistantText": "示例：\n```python\ndef f():"},
                        state_dir,
                    ),
                    {"decision": "allow"},
                )

                # 任何遗留 PreToolUse 事件直接静默放行
                self.assertEqual(uguard_hook.dispatch("codex", "PreToolUse", {"tool_name": "Bash"}, state_dir), {})

    def test_handoff_compaction_counter(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l1-handoff-") as tmp:
            state_dir = Path(tmp) / "state"
            policy = state_dir / "handoff" / "policy.json"
            policy.parent.mkdir(parents=True)
            policy.write_text(json.dumps({"mode": "advisory", "compact_limit": 2}), encoding="utf-8")
            c1, n1 = handoff.record_compaction(state_dir, "s-1")
            self.assertEqual((c1, n1), (1, ""))
            c2, n2 = handoff.record_compaction(state_dir, "s-1")
            self.assertEqual(c2, 2)
            self.assertIn("已压缩 2 次", n2)

    def test_high_signal_user_window_preserves_middle_constraints_past_long_quotes_and_pings(self) -> None:
        records = [
            {"content": "第1轮：理解本仓库整体架构并开始整理。", "timestamp": ""},
            {"content": "第2轮：保持 Python 3.14 单一基线，代码尽量减少。", "timestamp": ""},
            {"content": "第3轮：私人历史库独立成轻量模块。", "timestamp": ""},
            {"content": "第4轮：参考这段外部文稿“" + ("背景材料示例" * 500) + "”再结合讨论。", "timestamp": ""},
            {"content": "继续", "timestamp": ""},
            {"content": "第6轮：审查公理词表用词，不要出现自造词。", "timestamp": ""},
            {"content": "好的", "timestamp": ""},
            {"content": "第8轮：严禁在全局插件里写死 Antigravity 独有斜杠命令！", "timestamp": ""},
            {"content": "第9轮：建立单向总控核验器防止返工。", "timestamp": ""},
            {"content": "第10轮：地毯式排查生硬直译词如契约。", "timestamp": ""},
            {"content": "第11轮：公理案例库必须支持本地长期扩充，升级不得误删。", "timestamp": ""},
            {"content": "没卡死吧？", "timestamp": ""},
            {"content": "第13轮：把四端无感调用与挂起缺陷一并修好。", "timestamp": ""},
        ]
        window = recovery._format_user_window(records, limit=2200)
        self.assertLessEqual(len(window), 2200)
        self.assertIn("转贴", window)
        self.assertIn("严禁在全局插件里写死 Antigravity 独有斜杠命令", window)
        self.assertIn("公理案例库必须支持本地长期扩充", window)
        self.assertIn("把四端无感调用与挂起缺陷一并修好", window)

    def test_phase_boundary_reanchoring_and_single_latch_stop_reconciliation(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l1-phase-") as tmp:
            root = Path(tmp)
            state_dir = root / "state"
            cwd = root / "proj"
            (cwd / ".cae").mkdir(parents=True)
            (cwd / ".cae" / "project_anchors.md").write_text("基准：零斜杠命令，零隐式参数", encoding="utf-8")

            # 0. Antigravity 子代理载荷（rootConversationId != conversationId）必须完全静默
            self.assertTrue(
                transcript.is_subagent_payload({"conversationId": "sub-1", "rootConversationId": "root-1"})
            )
            self.assertEqual(
                uguard_hook.dispatch(
                    "antigravity",
                    "PreInvocation",
                    {"conversationId": "sub-1", "rootConversationId": "root-1", "cwd": str(cwd)},
                    state_dir,
                ),
                {"injectSteps": []},
            )

            # 1. Antigravity PreInvocation：清单进行中即使连续调用 12+ 步工具也必须零中途打扰
            tp = root / "agy_phase.jsonl"
            rows: list[str] = [
                json.dumps({"type": "USER_INPUT", "content": "第1轮：严禁把斜杠命令写入全局插件。"}),
                json.dumps({"type": "PLANNER_RESPONSE", "response": "明白。"}),
                json.dumps({"type": "USER_INPUT", "content": "第2轮：开始分步重构并保护本地案例文件。"}),
                json.dumps({
                    "type": "PLANNER_RESPONSE",
                    "tool_calls": [{
                        "name": "update_steps",
                        "args": {
                            "steps": [
                                {"title": "步骤一", "status": "done"},
                                {"title": "步骤二", "status": "in_progress"},
                                {"title": "步骤三", "status": "pending"},
                            ]
                        },
                    }],
                }),
            ]
            for i in range(14):
                rows.append(json.dumps({"type": "PLANNER_RESPONSE", "tool_calls": [{"name": f"tool_{i}"}]}))
            tp.write_text("\n".join(rows) + "\n", encoding="utf-8")

            payload = {"conversationId": "conv-phase", "rootConversationId": "conv-phase", "cwd": str(cwd), "transcriptPath": str(tp)}
            # 首轮仅注入一次课题基准，随后工具推进中途完全静默（绝不触发 phase-reanchor）
            r_first = uguard_hook.dispatch("antigravity", "PreInvocation", payload, state_dir)
            self.assertEqual(len(r_first.get("injectSteps", [])), 1)
            self.assertIn("零斜杠命令", r_first["injectSteps"][0]["systemMessage"]["systemMessage"])
            self.assertNotIn("phase-reanchor", r_first["injectSteps"][0]["systemMessage"]["systemMessage"])

            with tp.open("a", encoding="utf-8") as fp:
                fp.write(json.dumps({"type": "PLANNER_RESPONSE", "tool_calls": [{"name": "tool_14"}]}) + "\n")
            r_mid = uguard_hook.dispatch("antigravity", "PreInvocation", payload, state_dir)
            self.assertEqual(r_mid, {"injectSteps": []})

            # 清单全部变为 done/skipped 后，零压缩会话中的 PreInvocation 保持零重注（不再触发已废弃的 phase-reanchor）
            with tp.open("a", encoding="utf-8") as fp:
                fp.write(json.dumps({
                    "type": "PLANNER_RESPONSE",
                    "tool_calls": [{
                        "name": "update_steps",
                        "args": {
                            "steps": [
                                {"title": "步骤一", "status": "done"},
                                {"title": "步骤二", "status": "done"},
                                {"title": "步骤三", "status": "skipped"},
                            ]
                        },
                    }],
                }) + "\n")
            r_done = uguard_hook.dispatch("antigravity", "PreInvocation", payload, state_dir)
            self.assertEqual(r_done, {"injectSteps": []})

            # 同一清单完成后重复调用仍保持零注入
            self.assertEqual(uguard_hook.dispatch("antigravity", "PreInvocation", payload, state_dir), {"injectSteps": []})

            # 未满 20 步工具的常规回合，Stop 直接放行，不引发二次回复
            with tp.open("a", encoding="utf-8") as fp:
                fp.write(json.dumps({"type": "PLANNER_RESPONSE", "response": "阶段已完成。"}) + "\n")
            env_iso = {"UGUARD_HISTORY_STATE_DIR": str(root / "no-hist")}
            with mock.patch.dict(os.environ, env_iso, clear=False):
                stop_recent = uguard_hook.dispatch(
                    "antigravity",
                    "Stop",
                    {"conversationId": "conv-phase", "cwd": str(cwd), "transcriptPath": str(tp), "latestAssistantText": "阶段已完成。"},
                    state_dir,
                )
            self.assertEqual(stop_recent, {"decision": "allow"})

            # 收到 [plan review] 时，零压缩会话 PreInvocation 亦不再重注历史原话
            with tp.open("a", encoding="utf-8") as fp:
                fp.write(json.dumps({"type": "SYSTEM_MESSAGE", "step_index": 88, "content": "[plan review] Plan mode is on"}) + "\n")
            r_rev = uguard_hook.dispatch("antigravity", "PreInvocation", payload, state_dir)
            self.assertEqual(r_rev, {"injectSteps": []})

            # 2. Codex：未满 20 步工具不打扰 Stop；满 20 步重度无清单回合 Stop 严格单次触发，同轮第二次无条件放行
            codex_tp = root / "codex_phase.jsonl"
            crows = [
                json.dumps({"type": "event_msg", "payload": {"type": "user_message", "message": "第1轮：所有全局规则禁写斜杠命令。"}}),
                json.dumps({"type": "event_msg", "payload": {"type": "agent_message", "message": "已记录。"}}),
                json.dumps({"type": "event_msg", "payload": {"type": "user_message", "message": "第2轮：升级 deploy 保护本地案例文件。"}}),
            ]
            for i in range(12):
                crows.append(json.dumps({"type": "response_item", "payload": {"type": "function_call", "name": f"cmd_{i}"}}))
            crows.append(json.dumps({"type": "event_msg", "payload": {"type": "agent_message", "message": "中等回合已完成。"}}))
            codex_tp.write_text("\n".join(crows) + "\n", encoding="utf-8")
            cpay = {"session_id": "codex-p1", "cwd": str(cwd), "transcript_path": str(codex_tp), "last_assistant_message": "中等回合已完成。"}
            with mock.patch.dict(os.environ, env_iso, clear=False):
                self.assertEqual(uguard_hook.dispatch("codex", "Stop", cpay, state_dir), {})

            # 追加至 20 步重度无清单回合
            with codex_tp.open("a", encoding="utf-8") as fp:
                for i in range(12, 20):
                    fp.write(json.dumps({"type": "response_item", "payload": {"type": "function_call", "name": f"cmd_{i}"}}) + "\n")
                fp.write(json.dumps({"type": "event_msg", "payload": {"type": "agent_message", "message": "已全部改完。"}}) + "\n")
            cpay_heavy = {**cpay, "last_assistant_message": "已全部改完。"}
            with mock.patch.dict(os.environ, env_iso, clear=False):
                s1 = uguard_hook.dispatch("codex", "Stop", cpay_heavy, state_dir)
                self.assertEqual(s1.get("decision"), "block")
                self.assertIn("所有全局规则禁写斜杠命令", s1.get("reason", ""))
                # 同用户轮次第二次 Stop 无论正文怎么变都无条件放行（0% 死锁）
                s2 = uguard_hook.dispatch("codex", "Stop", {**cpay_heavy, "last_assistant_message": "再次确认已核对全部条目。"}, state_dir)
                self.assertEqual(s2, {})

            # 3. Codex 与 Claude UserPromptSubmit：首轮注入课题基准后，后续常规轮次保持零额外注入以保护前缀缓存
            for cli_name in ("codex", "claude"):
                big_tp = root / f"{cli_name}_big.jsonl"
                brows = [
                    json.dumps({"type": "event_msg", "payload": {"type": "user_message", "message": "第1轮：保留本地私有覆盖。"}}),
                    json.dumps({"type": "event_msg", "payload": {"type": "user_message", "message": "第2轮：核对双侧环境。"}}),
                ]
                big_tp.write_text("\n".join(brows) + "\n", encoding="utf-8")
                u_first = uguard_hook.dispatch(
                    cli_name,
                    "UserPromptSubmit",
                    {"session_id": f"{cli_name}-b1", "cwd": str(cwd), "transcript_path": str(big_tp), "prompt": "核对双侧环境"},
                    state_dir,
                )
                self.assertIn("零斜杠命令", u_first["hookSpecificOutput"]["additionalContext"])
                with big_tp.open("a", encoding="utf-8") as fp:
                    fp.write(json.dumps({"type": "event_msg", "payload": {"type": "agent_message", "message": "日志" + ("A" * 52000)}}) + "\n")
                u_next = uguard_hook.dispatch(
                    cli_name,
                    "UserPromptSubmit",
                    {"session_id": f"{cli_name}-b1", "cwd": str(cwd), "transcript_path": str(big_tp), "prompt": "继续下一阶段"},
                    state_dir,
                )
                self.assertEqual(u_next, {})

    def test_stop_cursor_reset_clears_stale_phase_markers(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l1-reset-") as tmp:
            root = Path(tmp)
            state_dir = root / "state"
            cwd = root / "proj"
            cwd.mkdir()
            tp = root / "codex_reset.jsonl"
            tp.write_text(
                json.dumps({"type": "event_msg", "payload": {"type": "user_message", "message": "旧会话内容"}}) + "\n",
                encoding="utf-8",
            )
            old_act = transcript.inspect_turn_activity(tp, "codex-reset")
            stale = recovery.load_phase_anchor_state(state_dir, "codex-reset")
            stale.update({
                "last_checkpoint_step": 99,
                "last_plan_review_step": 99,
                "last_checklist_completed_seq": 99,
                "last_injected_tool_steps": 99,
                "last_injected_user_turn": 0,
                "cursor": recovery._cursor_snapshot(old_act),
            })
            recovery.save_phase_anchor_state(state_dir, "codex-reset", stale)

            rows = [
                json.dumps({"type": "event_msg", "payload": {"type": "user_message", "message": "第1轮：所有全局规则禁写斜杠命令。"}}),
                json.dumps({"type": "event_msg", "payload": {"type": "agent_message", "message": "已记录。"}}),
                json.dumps({"type": "event_msg", "payload": {"type": "user_message", "message": "第2轮：核对双侧环境并保留私有文件。"}}),
            ]
            for i in range(20):
                rows.append(json.dumps({"type": "response_item", "payload": {"type": "function_call", "name": f"cmd_{i}"}}))
            rows.append(json.dumps({"type": "event_msg", "payload": {"type": "agent_message", "message": "全部完成。"}}))
            tp.write_text("\n".join(rows) + "\n", encoding="utf-8")

            env_iso = {"UGUARD_HISTORY_STATE_DIR": str(root / "no-hist")}
            with mock.patch.dict(os.environ, env_iso, clear=False):
                reminder = handoff.check_stop_incomplete_reply(
                    {
                        "session_id": "codex-reset",
                        "cwd": str(cwd),
                        "transcript_path": str(tp),
                        "last_assistant_message": "全部完成。",
                    },
                    client="codex",
                    state_dir=state_dir,
                )
            self.assertIsNotNone(reminder)
            self.assertIn("所有全局规则禁写斜杠命令", reminder)
            saved = recovery.load_phase_anchor_state(state_dir, "codex-reset")
            self.assertEqual(saved["last_checkpoint_step"], -1)
            self.assertEqual(saved["last_plan_review_step"], -1)
            self.assertEqual(saved["last_checklist_completed_seq"], -1)
            self.assertEqual(saved["last_injected_tool_steps"], 0)
            self.assertEqual(saved["last_injected_user_turn"], 2)

    def test_incremental_transcript_cursor_and_truncation_reset(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l1-cursor-") as tmp:
            tp = Path(tmp) / "inc.jsonl"
            tp.write_text(
                "\n".join([
                    json.dumps({"type": "USER_INPUT", "content": "第1轮：核对通量守恒"}),
                    json.dumps({"type": "PLANNER_RESPONSE", "tool_calls": [{"name": "read_file"}]}),
                    json.dumps({"type": "CHECKPOINT", "step_index": 42}),
                ]) + "\n",
                encoding="utf-8",
            )
            a1 = transcript.inspect_turn_activity(tp)
            self.assertEqual(a1["user_turn_count"], 1)
            self.assertEqual(a1["turn_tool_steps"], 1)
            self.assertEqual(a1["latest_checkpoint_step"], 42)
            self.assertEqual(a1["scan_offset"], tp.stat().st_size)

            # 文件无增长时传入游标直接 O(1) 返回，不再打开文件读取
            with mock.patch.object(Path, "open", side_effect=AssertionError("未变化文件不应重读")):
                a_same = transcript.inspect_turn_activity(tp, prev_cursor=a1)
            self.assertEqual(a_same["latest_checkpoint_step"], 42)
            self.assertEqual(a_same["turn_tool_steps"], 1)

            # 追加新行后仅从 scan_offset 增量解析
            with tp.open("a", encoding="utf-8") as fp:
                fp.write(json.dumps({"type": "PLANNER_RESPONSE", "tool_calls": [{"name": "run_command"}]}) + "\n")
            a2 = transcript.inspect_turn_activity(tp, prev_cursor=a1)
            self.assertEqual(a2["turn_tool_steps"], 2)
            self.assertEqual(a2["latest_checkpoint_step"], 42)
            self.assertGreater(a2["scan_offset"], a1["scan_offset"])

            # 文件被截断缩小后自动安全回退全量重扫
            tp.write_text(json.dumps({"type": "USER_INPUT", "content": "全新会话"}) + "\n", encoding="utf-8")
            a3 = transcript.inspect_turn_activity(tp, prev_cursor=a2)
            self.assertEqual(a3["user_turn_count"], 1)
            self.assertEqual(a3["turn_tool_steps"], 0)
            self.assertEqual(a3["latest_checkpoint_step"], -1)

    def test_cursor_replacement_long_turn_and_session_identity(self) -> None:
        def row(**kw):
            return (json.dumps(kw, ensure_ascii=False) + "\n").encode()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            tp = root / "turn.jsonl"
            long = "核查边界收支及收敛阶" * 3000
            original = row(type="USER_INPUT", content=long, thread_id="thread-A")
            tp.write_bytes(original)
            first = transcript.inspect_turn_activity(tp, "thread-A")
            state = {"cursor": recovery._cursor_snapshot(first)}
            recovery.save_phase_anchor_state(root, "thread-A", state)
            mark = recovery._phase_anchor_file(root, "thread-A")
            self.assertLess(mark.stat().st_size, 2048)
            self.assertNotIn(long[:12], mark.read_text(encoding="utf-8"))
            prev = recovery.load_phase_anchor_state(root, "thread-A")["cursor"]
            self.assertEqual(prev["scan_offset"], len(original))
            with tp.open("ab") as fp:
                fp.write(original)
            dup = transcript.inspect_turn_activity(tp, "thread-A", prev_cursor=prev)
            self.assertEqual(dup["user_turn_count"], 1)
            self.assertFalse(dup["cursor_reset"])
            other = transcript.inspect_turn_activity(tp, "thread-B", prev_cursor=dup)
            self.assertTrue(other["cursor_reset"])
            self.assertEqual(other["user_turn_count"], 0)
            self.assertEqual(transcript.extract_user_words_from_jsonl(tp, "thread-B"), [])

            # 长度相同的替换，以及同一文件被截断后在两次检查之间增长。
            replacement = root / "new.jsonl"
            cp = row(type="CHECKPOINT", step_index=3)
            replacement.write_bytes(cp.rstrip() + b" " * (tp.stat().st_size - len(cp)) + b"\n")
            replacement.replace(tp)
            reset = transcript.inspect_turn_activity(tp, "thread-A", prev_cursor=dup)
            self.assertTrue(reset["cursor_reset"])
            self.assertEqual(reset["user_turn_count"], 0)
            self.assertEqual(reset["latest_checkpoint_step"], 3)
            tp.write_bytes(original * 3)
            final = transcript.inspect_turn_activity(tp, "thread-A", prev_cursor=reset)
            self.assertTrue(final["cursor_reset"])
            self.assertEqual(final["latest_checkpoint_step"], -1)
            self.assertEqual(final["user_turn_count"], 1)
            with tp.open("ab") as fp:
                fp.write(cp[:-1])
            partial = transcript.inspect_turn_activity(tp, "thread-A", prev_cursor=final)
            self.assertEqual(partial["scan_offset"], final["scan_offset"])
            with tp.open("ab") as fp:
                fp.write(b"\n")
            self.assertEqual(transcript.inspect_turn_activity(tp, "thread-A", partial)["latest_checkpoint_step"], 3)

            # 等长替换保留修改时间时仍触发重读；等长分支同时核对系统记录的变更或创建时间
            same = root / "same_len.jsonl"
            a_row = row(type="USER_INPUT", content="第一轮：核对通量", thread_id="thread-S")
            b_row = row(type="USER_INPUT", content="第二轮：核对正性", thread_id="thread-S")
            self.assertEqual(len(a_row), len(b_row))
            same.write_bytes(a_row)
            before_stat = same.stat()
            c_before = transcript.inspect_turn_activity(same, "thread-S")
            self.assertEqual(recovery._cursor_snapshot(c_before)["ctime_ns"], before_stat.st_ctime_ns)
            stale_ctime = {**c_before, "ctime_ns": c_before["ctime_ns"] + 1}
            c_stale = transcript.inspect_turn_activity(same, "thread-S", prev_cursor=stale_ctime)
            self.assertTrue(c_stale["cursor_reset"])
            repl = root / "same_len_repl.jsonl"
            repl.write_bytes(b_row)
            os.utime(repl, ns=(before_stat.st_atime_ns, before_stat.st_mtime_ns))
            repl.replace(same)
            self.assertEqual(same.stat().st_size, before_stat.st_size)
            self.assertEqual(same.stat().st_mtime_ns, before_stat.st_mtime_ns)
            c_after = transcript.inspect_turn_activity(same, "thread-S", prev_cursor=c_before)
            self.assertTrue(c_after["cursor_reset"])
            self.assertNotEqual(c_after["last_user_digest"], c_before["last_user_digest"])
            self.assertEqual(c_after["user_turn_count"], 1)

    def test_unflushed_current_prompt_and_missing_transcript_path_fallback(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l1-timing-") as tmp:
            root = Path(tmp)
            state_dir = root / "state"
            cwd = root / "proj"
            cwd.mkdir()

            # 1. transcript.jsonl 已有前 2 轮但尚未刷入当轮第 3 轮提交原话时，resolve_user_words 须补齐第 3 轮且不重复第 2 轮
            tp = root / "lagging.jsonl"
            tp.write_text(
                "\n".join([
                    json.dumps({"type": "event_msg", "payload": {"type": "user_message", "message": "第1轮：固定使用 Python 3.14 标准库。"}}),
                    json.dumps({"type": "event_msg", "payload": {"type": "user_message", "message": "第2轮：保持 Lean 4.36.0 全显式参数。"}}),
                ]) + "\n",
                encoding="utf-8",
            )
            payload = {
                "session_id": "sess-lag",
                "cwd": str(cwd),
                "transcript_path": str(tp),
                "prompt": "第3轮：核查边界通量守恒。",
            }
            recovery.append_user_prompt(state_dir, "sess-lag", payload["prompt"])
            resolved = recovery.resolve_user_words(payload, client="codex", state_dir=state_dir)
            self.assertEqual(
                [r["content"] for r in resolved],
                [
                    "第1轮：固定使用 Python 3.14 标准库。",
                    "第2轮：保持 Lean 4.36.0 全显式参数。",
                    "第3轮：核查边界通量守恒。",
                ],
            )
            # 当 transcript 已含全部 3 轮而本地记录只停留在第 2 轮时，不得把旧的第 2 轮重复追加到末尾
            recovery.append_user_prompt(state_dir, "sess-lag-stale", "第1轮：固定使用 Python 3.14 标准库。")
            recovery.append_user_prompt(state_dir, "sess-lag-stale", "第2轮：保持 Lean 4.36.0 全显式参数。")
            with tp.open("a", encoding="utf-8") as fp:
                fp.write(json.dumps({"type": "event_msg", "payload": {"type": "user_message", "message": "第3轮：核查边界通量守恒。"}}) + "\n")
            resolved_no_dup = recovery.resolve_user_words(
                {"session_id": "sess-lag-stale", "cwd": str(cwd), "transcript_path": str(tp)},
                client="antigravity",
                state_dir=state_dir,
            )
            self.assertEqual(len(resolved_no_dup), 3)
            self.assertEqual(resolved_no_dup[-1]["content"], "第3轮：核查边界通量守恒。")

            # 2. UserPromptSubmit 省略 transcript_path 时：常规提问静默记录至 user-words/{sid}.jsonl（零额外注入），压缩恢复时完整召回
            r1 = uguard_hook.dispatch(
                "codex",
                "UserPromptSubmit",
                {"session_id": "sess-notp", "cwd": str(cwd), "prompt": "第1轮：严禁写入全局斜杠命令。"},
                state_dir,
            )
            self.assertEqual(r1, {})
            r2 = uguard_hook.dispatch(
                "codex",
                "UserPromptSubmit",
                {"session_id": "sess-notp", "cwd": str(cwd), "prompt": "第2轮：长上下文补充说明 " + ("B" * 52000)},
                state_dir,
            )
            self.assertEqual(r2, {})
            rec = uguard_hook.dispatch(
                "codex",
                "SessionStart",
                {"session_id": "sess-notp", "source": "compact", "cwd": str(cwd)},
                state_dir,
            )
            ctx_rec = rec.get("hookSpecificOutput", {}).get("additionalContext", "")
            self.assertIn("严禁写入全局斜杠命令", ctx_rec)
            self.assertIn("长上下文补充说明", ctx_rec)

    def test_agy_grill_me_missing_ask_question_continues_once_without_loop(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l1-grill-") as tmp:
            root = Path(tmp)
            state_dir = root / "state"
            tp = root / "grill.jsonl"
            tp.write_text(
                "\n".join([
                    json.dumps({
                        "type": "USER_INPUT",
                        "content": "<USER_REQUEST>先帮我理清重构方案</USER_REQUEST><ADDITIONAL_METADATA><GRILL_ME>interview</GRILL_ME></ADDITIONAL_METADATA>",
                    }),
                    json.dumps({"type": "PLANNER_RESPONSE", "response": "我将逐项核对核心设计取舍。"}),
                ]) + "\n",
                encoding="utf-8",
            )
            has_gm, called_aq, uoff = transcript.inspect_agy_question_obligation(tp)
            self.assertTrue(has_gm)
            self.assertFalse(called_aq)
            self.assertEqual(uoff, 0)

            env_iso = {"UGUARD_HISTORY_STATE_DIR": str(root / "no-hist")}
            with mock.patch.dict(os.environ, env_iso, clear=False):
                first = uguard_hook.dispatch(
                    "antigravity",
                    "Stop",
                    {
                        "conversationId": "conv-grill-1",
                        "transcriptPath": str(tp),
                        "latestAssistantText": "我将逐项核对核心设计取舍。",
                    },
                    state_dir,
                )
                self.assertEqual(first, {"decision": "continue", "reason": handoff.QUESTION_CARD_REMINDER})

                # 同轮追加新文本导致转录体积增长后，再次 Stop 必须返回 None / allow 不循环
                with tp.open("a", encoding="utf-8") as fp:
                    fp.write(json.dumps({"type": "PLANNER_RESPONSE", "response": "补充一段新的正文说明。"}) + "\n")
                second_rem = handoff.check_stop_incomplete_reply(
                    {
                        "conversationId": "conv-grill-1",
                        "transcriptPath": str(tp),
                        "latestAssistantText": "补充一段新的正文说明。",
                    },
                    client="antigravity",
                    state_dir=state_dir,
                )
                self.assertIsNone(second_rem)
                second_disp = uguard_hook.dispatch(
                    "antigravity",
                    "Stop",
                    {
                        "conversationId": "conv-grill-1",
                        "transcriptPath": str(tp),
                        "latestAssistantText": "补充一段新的正文说明。",
                    },
                    state_dir,
                )
                self.assertEqual(second_disp, {"decision": "allow"})

                # 用户显式结束访谈时，即使元数据仍含 <GRILL_ME> 也不应强制要求提问卡
                with tp.open("a", encoding="utf-8") as fp:
                    fp.write(
                        json.dumps({
                            "type": "USER_INPUT",
                            "content": "<USER_REQUEST>结束访谈，直接出方案</USER_REQUEST><ADDITIONAL_METADATA><GRILL_ME>interview</GRILL_ME></ADDITIONAL_METADATA>",
                        }) + "\n"
                    )
                    fp.write(json.dumps({"type": "PLANNER_RESPONSE", "response": "以下为完整实施方案。"}) + "\n")
                has_gm_end, called_aq_end, uoff_end = transcript.inspect_agy_question_obligation(tp)
                self.assertFalse(has_gm_end)
                self.assertFalse(called_aq_end)
                self.assertGreater(uoff_end, 0)
                self.assertIsNone(
                    handoff.check_stop_incomplete_reply(
                        {
                            "conversationId": "conv-grill-1",
                            "transcriptPath": str(tp),
                            "latestAssistantText": "以下为完整实施方案。",
                        },
                        client="antigravity",
                        state_dir=state_dir,
                    )
                )

    def test_agy_dangling_question_lead_period_triggers_once(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l1-lead-") as tmp:
            root = Path(tmp)
            state_dir = root / "state"
            tp = root / "lead.jsonl"
            tp.write_text(
                "\n".join([
                    json.dumps({"type": "USER_INPUT", "content": "请给出顶层路线供我选择"}),
                    json.dumps({"type": "PLANNER_RESPONSE", "response": "请先在下方确认顶层路线。"}),
                ]) + "\n",
                encoding="utf-8",
            )
            env_iso = {"UGUARD_HISTORY_STATE_DIR": str(root / "no-hist")}
            with mock.patch.dict(os.environ, env_iso, clear=False):
                # 1) 句号结尾“请先在下方确认顶层路线。”（带转录路径）触发单次 continue，同轮追加文本后不再触发
                r1 = uguard_hook.dispatch(
                    "antigravity",
                    "Stop",
                    {
                        "conversationId": "conv-lead-1",
                        "transcriptPath": str(tp),
                        "latestAssistantText": "请先在下方确认顶层路线。",
                    },
                    state_dir,
                )
                self.assertEqual(r1, {"decision": "continue", "reason": handoff.QUESTION_CARD_REMINDER})

                with tp.open("a", encoding="utf-8") as fp:
                    fp.write(json.dumps({"type": "PLANNER_RESPONSE", "response": "请先在下方确认顶层路线，随后继续。"}) + "\n")
                r1_repeat = uguard_hook.dispatch(
                    "antigravity",
                    "Stop",
                    {
                        "conversationId": "conv-lead-1",
                        "transcriptPath": str(tp),
                        "latestAssistantText": "请先在下方确认顶层路线，随后继续。",
                    },
                    state_dir,
                )
                self.assertEqual(r1_repeat, {"decision": "allow"})

                # 2) 句号结尾“请确认你倾向采用哪种方式。”（无转录路径回退 visible 哈希）触发单次 continue
                p2 = {
                    "conversationId": "conv-lead-2",
                    "latestAssistantText": "请确认你倾向采用哪种方式。",
                }
                r2 = uguard_hook.dispatch("antigravity", "Stop", p2, state_dir)
                self.assertEqual(r2, {"decision": "continue", "reason": handoff.QUESTION_CARD_REMINDER})
                self.assertEqual(uguard_hook.dispatch("antigravity", "Stop", p2, state_dir), {"decision": "allow"})

                # 未闭合代码块内与非 Antigravity 客户端均不触发
                self.assertEqual(
                    uguard_hook.dispatch(
                        "antigravity",
                        "Stop",
                        {"conversationId": "conv-lead-fence", "latestAssistantText": "```text\n请先在下方确认顶层路线。"},
                        state_dir,
                    ),
                    {"decision": "allow"},
                )
                self.assertEqual(
                    uguard_hook.dispatch(
                        "codex",
                        "Stop",
                        {"session_id": "codex-lead", "last_assistant_message": "请先在下方确认顶层路线。"},
                        state_dir,
                    ),
                    {},
                )

    def test_agy_turn_with_prior_ask_question_does_not_retrigger(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l1-asked-") as tmp:
            root = Path(tmp)
            state_dir = root / "state"
            tool_variants = [
                {"type": "PLANNER_RESPONSE", "tool_calls": [{"name": "ask_question"}]},
                {"type": "PLANNER_RESPONSE", "toolCalls": [{"name": "ask_question"}]},
                {"type": "CORTEX_STEP_TYPE_PLANNER_RESPONSE", "plannerResponse": {"tool_calls": [{"name": "ask_question"}]}},
                {"type": "PLANNER_RESPONSE", "toolCall": {"name": "ask_question"}},
                {"type": "cortex_step_type_tool_call", "name": "ask_question"},
            ]
            env_iso = {"UGUARD_HISTORY_STATE_DIR": str(root / "no-hist")}
            with mock.patch.dict(os.environ, env_iso, clear=False):
                for idx, tool_step in enumerate(tool_variants):
                    tp = root / f"asked_{idx}.jsonl"
                    tp.write_text(
                        "\n".join([
                            json.dumps({
                                "type": "cortex_step_type_user_input",
                                "userInput": {
                                    "items": [
                                        {"text": "<USER_REQUEST>继续访谈确认需求</USER_REQUEST><ADDITIONAL_METADATA><GRILL_ME>on</GRILL_ME></ADDITIONAL_METADATA>"}
                                    ]
                                },
                            }),
                            json.dumps(tool_step),
                            json.dumps({"type": "PLANNER_RESPONSE", "response": "已收到你的选择，接下来按所选方向推进。"}),
                        ]) + "\n",
                        encoding="utf-8",
                    )
                    has_gm, called_aq, uoff = transcript.inspect_agy_question_obligation(tp)
                    self.assertTrue(has_gm, f"variant {idx} should detect <GRILL_ME>")
                    self.assertTrue(called_aq, f"variant {idx} should detect ask_question")
                    self.assertEqual(uoff, 0)
                    disp = uguard_hook.dispatch(
                        "antigravity",
                        "Stop",
                        {
                            "conversationId": f"conv-asked-{idx}",
                            "transcriptPath": str(tp),
                            "latestAssistantText": "已收到你的选择，接下来按所选方向推进。",
                        },
                        state_dir,
                    )
                    self.assertEqual(disp, {"decision": "allow"})

    def test_agy_normal_declarative_reply_does_not_trigger_question_card(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l1-decl-") as tmp:
            root = Path(tmp)
            state_dir = root / "state"
            tp = root / "decl.jsonl"
            tp.write_text(
                "\n".join([
                    json.dumps({"type": "USER_INPUT", "content": "核对 Galerkin 有限元网格收敛阶并总结结果"}),
                    json.dumps({"type": "PLANNER_RESPONSE", "response": "已完成网格收敛阶核对，二阶空间精度与理论预期一致。"}),
                ]) + "\n",
                encoding="utf-8",
            )
            env_iso = {"UGUARD_HISTORY_STATE_DIR": str(root / "no-hist")}
            with mock.patch.dict(os.environ, env_iso, clear=False):
                self.assertIsNone(
                    handoff.check_stop_incomplete_reply(
                        {
                            "conversationId": "conv-decl-1",
                            "transcriptPath": str(tp),
                            "latestAssistantText": "已完成网格收敛阶核对，二阶空间精度与理论预期一致。",
                        },
                        client="antigravity",
                        state_dir=state_dir,
                    )
                )
                self.assertEqual(
                    uguard_hook.dispatch(
                        "antigravity",
                        "Stop",
                        {
                            "conversationId": "conv-decl-2",
                            "latestAssistantText": "全部静态校验与单元测试均已执行完毕，详见上述结果。",
                        },
                        state_dir,
                    ),
                    {"decision": "allow"},
                )

    def test_readonly_plan_turn_skips_phase_reconcile_and_dangling_plan_exit_nudges_once(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l1-plan-fix-") as tmp:
            root = Path(tmp)
            state_dir = root / "state"
            tp_plan = root / "plan_turn.jsonl"
            rows = [
                json.dumps({
                    "type": "cortex_step_type_user_input",
                    "userInput": {"items": [{"text": "<USER_REQUEST>/plan 请先只读调查并给出重构方案</USER_REQUEST><ADDITIONAL_METADATA><PLAN>on</PLAN></ADDITIONAL_METADATA>"}]},
                }),
                json.dumps({"type": "USER_INPUT", "content": "补充检查分册模块设计并输出计划"}),
            ]
            for i in range(22):
                rows.append(json.dumps({"type": "PLANNER_RESPONSE", "tool_calls": [{"name": "read_file", "args": {"Path": f"f{i}.py"}}]}))
            rows.append(json.dumps({"type": "PLANNER_RESPONSE", "response": "已完成全量调查，完整实施方案如下所述。"}))
            tp_plan.write_text("\n".join(rows) + "\n", encoding="utf-8")

            act = transcript.inspect_turn_activity(tp_plan, "conv-plan-1")
            self.assertTrue(act["turn_is_readonly_plan"])
            env_iso = {"UGUARD_HISTORY_STATE_DIR": str(root / "no-hist")}
            with mock.patch.dict(os.environ, env_iso, clear=False):
                # 只读 /plan 回合即使超 20 步也不应被 phase_reconcile 强行续接折叠计划
                self.assertIsNone(
                    handoff.check_stop_incomplete_reply(
                        {
                            "conversationId": "conv-plan-1",
                            "cwd": str(root),
                            "transcriptPath": str(tp_plan),
                            "latestAssistantText": "已完成全量调查，完整实施方案如下所述。",
                        },
                        client="antigravity",
                        state_dir=state_dir,
                    )
                )

                # 句尾悬空 exit_plan_mode 引出且未发工具调用时，应单次触发提醒并去重
                tp_exit = root / "dangling_exit.jsonl"
                tp_exit.write_text(
                    "\n".join([
                        json.dumps({"type": "cortex_step_type_user_input", "userInput": {"items": [{"text": "照着计划开始执行"}]}}),
                        json.dumps({"type": "PLANNER_RESPONSE", "response": "现立即通过 exit_plan_mode 移交完整执行规范启动实施。"}),
                    ]) + "\n",
                    encoding="utf-8",
                )
                first = handoff.check_stop_incomplete_reply(
                    {
                        "conversationId": "conv-exit-1",
                        "transcriptPath": str(tp_exit),
                        "latestAssistantText": "现立即通过 exit_plan_mode 移交完整执行规范启动实施。",
                    },
                    client="antigravity",
                    state_dir=state_dir,
                )
                self.assertEqual(first, handoff.PLAN_EXIT_REMINDER)
                second = handoff.check_stop_incomplete_reply(
                    {
                        "conversationId": "conv-exit-1",
                        "transcriptPath": str(tp_exit),
                        "latestAssistantText": "现立即通过 exit_plan_mode 移交完整执行规范启动实施。",
                    },
                    client="antigravity",
                    state_dir=state_dir,
                )
                self.assertIsNone(second)

    def test_ephemeral_plan_file_writes_and_claude_plan_mode_preserve_readonly_state(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l1-ephemeral-plan-") as tmp:
            root = Path(tmp)
            state_dir = root / "state"
            # 1. Antigravity 规划回合写入侧边栏临时计划文件 implementation_plan.md 不应提前清零只读规划态
            tp_agy = root / "agy_plan_artifact.jsonl"
            agy_rows = [
                json.dumps({
                    "type": "cortex_step_type_user_input",
                    "userInput": {"items": [{"text": "<USER_REQUEST>/plan 先编制完整重构计划</USER_REQUEST>"}]},
                }),
                json.dumps({
                    "type": "PLANNER_RESPONSE",
                    "tool_calls": [{
                        "name": "write_file",
                        "args": {"Path": "C:/Users/demo/.gemini/antigravity/brain/conv-1/implementation_plan.md", "Content": "# 计划"},
                    }],
                }),
            ]
            tp_agy.write_text("\n".join(agy_rows) + "\n", encoding="utf-8")
            act_agy = transcript.inspect_turn_activity(tp_agy, "conv-agy-ephem")
            self.assertTrue(act_agy["plan_mode_requested"])
            self.assertFalse(act_agy["turn_has_write_or_exit"])
            self.assertTrue(act_agy["turn_is_readonly_plan"])

            # 写入真实工作区文件后，立即退出只读规划态
            with tp_agy.open("a", encoding="utf-8") as fp:
                fp.write(json.dumps({
                    "type": "PLANNER_RESPONSE",
                    "tool_calls": [{"name": "write_file", "args": {"Path": "d:/proj/solver.py", "Content": "pass"}}],
                }) + "\n")
            act_agy_after = transcript.inspect_turn_activity(tp_agy, "conv-agy-ephem")
            self.assertFalse(act_agy_after["turn_is_readonly_plan"])
            self.assertTrue(act_agy_after["turn_has_write_or_exit"])

            # 2. Claude Code permissionMode == "plan" 且写入 ~/.claude/plans/*.md 保持只读态，ExitPlanMode 后恢复
            tp_cc = root / "claude_plan.jsonl"
            cc_rows = [
                json.dumps({"type": "user", "permissionMode": "plan", "message": {"role": "user", "content": "请先给出架构重构方案"}}),
                json.dumps({
                    "type": "assistant",
                    "permissionMode": "plan",
                    "message": {
                        "role": "assistant",
                        "content": [{
                            "type": "tool_use",
                            "name": "Write",
                            "input": {"file_path": "/home/demo/.claude/plans/refactor-plan.md", "content": "# 方案"},
                        }],
                    },
                }),
            ]
            tp_cc.write_text("\n".join(cc_rows) + "\n", encoding="utf-8")
            act_cc = transcript.inspect_turn_activity(tp_cc, "conv-cc-plan")
            self.assertTrue(act_cc["turn_is_readonly_plan"])
            with tp_cc.open("a", encoding="utf-8") as fp:
                fp.write(json.dumps({
                    "type": "assistant",
                    "message": {
                        "role": "assistant",
                        "content": [{"type": "tool_use", "name": "ExitPlanMode", "input": {}}],
                    },
                }) + "\n")
            act_cc_exit = transcript.inspect_turn_activity(tp_cc, "conv-cc-plan")
            self.assertFalse(act_cc_exit["turn_is_readonly_plan"])
            self.assertTrue(act_cc_exit["turn_has_write_or_exit"])

            # 3. 长句（>120 字含多个分句）尾悬空调用 exit_plan_mode 仍能被 400 字窗口准确捕获
            tp_long_exit = root / "long_exit.jsonl"
            long_reply = (
                "接下来立即调用 `exit_plan_mode` 移交完整重构方案，"
                "方案涵盖波次零规划钩子临时文件豁免、核心签名非平凡推导重构、词表纵向母线合流、"
                "自然数学汉语重写、参考手册单源精简、八篇纵深专栏改写以及多端分级验收与十二项确定性核查。"
            )
            tp_long_exit.write_text(
                "\n".join([
                    json.dumps({"type": "cortex_step_type_user_input", "userInput": {"items": [{"text": "确认计划后开始执行"}]}}),
                    json.dumps({"type": "PLANNER_RESPONSE", "response": long_reply}),
                ]) + "\n",
                encoding="utf-8",
            )
            env_iso = {"UGUARD_HISTORY_STATE_DIR": str(root / "no-hist")}
            with mock.patch.dict(os.environ, env_iso, clear=False):
                rem = handoff.check_stop_incomplete_reply(
                    {
                        "conversationId": "conv-long-exit",
                        "transcriptPath": str(tp_long_exit),
                        "latestAssistantText": long_reply,
                    },
                    client="antigravity",
                    state_dir=state_dir,
                )
                self.assertEqual(rem, handoff.PLAN_EXIT_REMINDER)

                # 4. Codex 净室审查边界回归：
                # (a) brain/ 下 explanation.md 不应被误判为临时计划文件
                self.assertFalse(
                    transcript._is_ephemeral_plan_file_target({"Path": "/home/demo/.gemini/antigravity/brain/u/explanation.md"})
                )
                self.assertTrue(
                    transcript._is_ephemeral_plan_file_target({"Path": ".claude/plans/refactor.md"})
                )
                # (b) Claude permissionMode 显式切回 default 后立即退出只读规划态
                tp_cc_def = root / "claude_back_default.jsonl"
                tp_cc_def.write_text(
                    "\n".join([
                        json.dumps({"type": "user", "permissionMode": "plan", "message": {"role": "user", "content": "先给方案"}}),
                        json.dumps({"type": "user", "permissionMode": "default", "message": {"role": "user", "content": "开始写代码"}}),
                    ]) + "\n",
                    encoding="utf-8",
                )
                self.assertFalse(transcript.inspect_turn_activity(tp_cc_def, "conv-cc-def")["turn_is_readonly_plan"])
                # (c) 单数 toolCall 已发出 exit_plan_mode 时不应再误报悬空引出
                tp_single_tc = root / "single_tc.jsonl"
                tp_single_tc.write_text(
                    "\n".join([
                        json.dumps({"type": "USER_INPUT", "content": "开始执行"}),
                        json.dumps({
                            "type": "PLANNER_RESPONSE",
                            "response": "现立即调用 exit_plan_mode 移交计划。",
                            "toolCall": {"name": "exit_plan_mode", "args": {"plan": "done"}},
                        }),
                    ]) + "\n",
                    encoding="utf-8",
                )
                self.assertIsNone(
                    handoff.check_stop_incomplete_reply(
                        {
                            "conversationId": "conv-single-tc",
                            "transcriptPath": str(tp_single_tc),
                            "latestAssistantText": "现立即调用 exit_plan_mode 移交计划。",
                        },
                        client="antigravity",
                        state_dir=state_dir,
                    )
                )
                # (d) 否定语境、已完成陈述或跨句号已取消声明不得误触发 PLAN_EXIT_REMINDER
                for benign in (
                    "现在不要调用 exit_plan_mode。",
                    "现在不能调用 exit_plan_mode。",
                    "现在已调用 exit_plan_mode。",
                    "现已通过 `exit_plan_mode` 提交计划。",
                    "现在已经通过 exit_plan_mode 移交计划。",
                    "现在调用 exit_plan_mode。已取消。",
                ):
                    self.assertIsNone(
                        handoff.check_stop_incomplete_reply(
                            {"conversationId": f"conv-benign-{hash(benign)}", "latestAssistantText": benign},
                            client="antigravity",
                            state_dir=state_dir,
                        )
                    )

    def test_stage2_orthogonal_tool_calls_boundaries_and_subagent_isolation(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l1-orth-") as tmp:
            root = Path(tmp)
            state_dir = root / "state"

            # 1. default_api:update_steps、单数 plannerResponse.toolCall 与 cortex_step_type_tool_call 清单核对
            variants = [
                {
                    "type": "PLANNER_RESPONSE",
                    "tool_calls": [{"name": "default_api:update_steps", "args": {"steps": [{"title": "A", "status": "done"}]}}],
                },
                {
                    "type": "CORTEX_STEP_TYPE_PLANNER_RESPONSE",
                    "plannerResponse": {"toolCall": {"name": "update_steps", "args": {"steps": [{"title": "A", "status": "done"}]}}},
                },
                {
                    "type": "cortex_step_type_tool_call",
                    "name": "default_api:update_steps",
                    "args": {"steps": [{"title": "A", "status": "done"}]},
                },
            ]
            for idx, step_row in enumerate(variants):
                tp = root / f"chk_{idx}.jsonl"
                tp.write_text(
                    "\n".join([
                        json.dumps({"type": "USER_INPUT", "content": "执行核对"}),
                        json.dumps(step_row),
                    ]) + "\n",
                    encoding="utf-8",
                )
                act = transcript.inspect_turn_activity(tp, f"conv-chk-{idx}")
                self.assertTrue(act["checklist_seen_in_turn"], f"variant {idx} failed")
                self.assertFalse(act["checklist_in_progress"], f"variant {idx} failed")
                self.assertGreater(act["checklist_completed_seq"], 0, f"variant {idx} failed")

            # 2. default_api:ask_question 识别与“不要结束访谈”否定保护
            tp_gm = root / "gm_neg.jsonl"
            tp_gm.write_text(
                "\n".join([
                    json.dumps({
                        "type": "USER_INPUT",
                        "content": "<USER_REQUEST>不要结束访谈，继续提问</USER_REQUEST><ADDITIONAL_METADATA><GRILL_ME>on</GRILL_ME></ADDITIONAL_METADATA>",
                    }),
                    json.dumps({"type": "PLANNER_RESPONSE", "tool_calls": [{"name": "default_api:ask_question"}]}),
                ]) + "\n",
                encoding="utf-8",
            )
            has_gm, called_aq, _ = transcript.inspect_agy_question_obligation(tp_gm)
            self.assertTrue(has_gm)
            self.assertTrue(called_aq)

            # 3. 临时计划文件路径拒绝 .. 越级遍历
            self.assertFalse(transcript._is_ephemeral_plan_file_target({"Path": ".claude/plans/../solver.py"}))
            self.assertFalse(transcript._is_ephemeral_plan_file_target({"Path": "brain/u/../../src/implementation_plan.md"}))

            # 4. condense_user_instruction 遵循自定义 quote_threshold 折叠中文与英文长引文
            condensed = transcript.condense_user_instruction("前文：“" + ("甲" * 60) + "”", quote_threshold=40)
            self.assertIn("已折叠", condensed)

            # 5. inspect_last_assistant_turn 精确 262144 字节窗口边界不丢弃首行且识别 Codex agent_reasoning
            tp_tail = root / "tail_exact.jsonl"
            prefix_line = (json.dumps({"type": "event_msg", "payload": {"type": "user_message", "message": "P" * 400}}) + "\n").encode("utf-8")
            reason_line = (json.dumps({"type": "event_msg", "payload": {"type": "agent_reasoning", "text": "内部推导"}}) + "\n").encode("utf-8")
            filler_template = json.dumps({"type": "event_msg", "payload": {"type": "noop", "pad": ""}}) + "\n"
            pad_len = 262144 - len(reason_line) - len(filler_template.encode("utf-8"))
            filler_line = (json.dumps({"type": "event_msg", "payload": {"type": "noop", "pad": "Z" * pad_len}}) + "\n").encode("utf-8")
            self.assertEqual(len(reason_line) + len(filler_line), 262144)
            tp_tail.write_bytes(prefix_line + reason_line + filler_line)
            vis_tail, has_thought, has_tc, was_intr = transcript.inspect_last_assistant_turn(tp_tail)
            self.assertEqual(vis_tail, "")
            self.assertTrue(has_thought)
            self.assertFalse(has_tc)
            self.assertFalse(was_intr)

            # 6. inspect_turn_activity 跨过带换行超长行后仍继续扫描后续工具调用
            tp_big = root / "big_line.jsonl"
            tp_big.write_text(
                "\n".join([
                    json.dumps({"type": "USER_INPUT", "content": "开始"}),
                    json.dumps({"type": "PLANNER_RESPONSE", "response": "Y" * 200}),
                    json.dumps({"type": "PLANNER_RESPONSE", "tool_calls": [{"name": "write_file", "args": {"Path": "src/a.py"}}]}),
                ]) + "\n",
                encoding="utf-8",
            )
            orig_iter = transcript.core.iter_jsonl_lf_lines
            with mock.patch.object(
                transcript.core,
                "iter_jsonl_lf_lines",
                side_effect=lambda fp, start_offset=0, max_line_bytes=120: orig_iter(fp, start_offset=start_offset, max_line_bytes=120),
            ):
                act_big = transcript.inspect_turn_activity(tp_big, "conv-big")
            self.assertTrue(act_big["turn_has_write_or_exit"])

            # 7. 原生子代理 Stop 与 PostCompact 跳过历史归档子进程触发与压缩恢复注入，主会话采用非阻塞 Popen
            with (
                mock.patch.object(uguard_hook, "_history_config_enabled", return_value=True),
                mock.patch.object(uguard_hook, "_find_history_cli", return_value=root / "fake_hist.py"),
                mock.patch.object(uguard_hook.subprocess, "Popen") as mock_sub_popen,
            ):
                sub_stop = uguard_hook.dispatch(
                    "claude",
                    "Stop",
                    {"session_id": "sub-1", "agent_id": "child-agent", "last_assistant_message": ""},
                    state_dir,
                )
                self.assertEqual(sub_stop, {})
                mock_sub_popen.assert_not_called()

                main_stop = uguard_hook.dispatch(
                    "claude",
                    "Stop",
                    {"session_id": "main-1", "cwd": str(root), "last_assistant_message": "任务已完成。"},
                    state_dir,
                )
                self.assertEqual(main_stop, {})
                mock_sub_popen.assert_called_once()
                self.assertIs(mock_sub_popen.call_args.kwargs.get("close_fds"), True)
                self.assertIs(mock_sub_popen.call_args.kwargs.get("stdin"), subprocess.DEVNULL)
            sub_pc = uguard_hook.dispatch(
                "claude",
                "PostCompact",
                {"session_id": "sub-1", "agent_id": "child-agent"},
                state_dir,
            )
            self.assertEqual(sub_pc, {})

            # 8. _claim_single_stop_nudge 写入 OSError 时返回 False（防无限循环）
            with mock.patch.object(handoff.core, "atomic_write_json", side_effect=OSError("disk full")):
                self.assertFalse(handoff._claim_single_stop_nudge(state_dir, "antigravity", "s-err", "tag", "fp"))

    def test_v631_peer_subagent_bypass_clean_system_msg_apply_patch_and_card_exemption(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l1-v631-") as tmp:
            root = Path(tmp).resolve()
            state_dir = root / "state"

            # 1. UGUARD_PEER_DEPTH=1 时 uguard_hook._in_peer_subagent 短路放行
            with mock.patch.dict(os.environ, {"UGUARD_PEER_DEPTH": "1"}, clear=False):
                self.assertTrue(uguard_hook._in_peer_subagent())
                self.assertEqual(
                    uguard_hook.dispatch("antigravity", "Stop", {"conversationId": "p1", "latestAssistantText": ""}, state_dir),
                    {"decision": "allow"},
                )
                self.assertEqual(
                    uguard_hook.dispatch("claude", "Stop", {"session_id": "p2", "last_assistant_message": ""}, state_dir),
                    {},
                )

            # 2. clean_user_text 剥离尾部注入的 <SYSTEM_MESSAGE>
            cleaned = transcript.clean_user_text("请核查收敛阶\n<SYSTEM_MESSAGE>hook injected</SYSTEM_MESSAGE>")
            self.assertEqual(cleaned, "请核查收敛阶")

            # 3. apply_patch 计入写工具调用
            self.assertIn("apply_patch", transcript._WORKSPACE_WRITE_TOOLS)
            tp_patch = root / "patch.jsonl"
            tp_patch.write_text(
                "\n".join([
                    json.dumps({"type": "USER_INPUT", "content": "应用补丁"}),
                    json.dumps({"type": "PLANNER_RESPONSE", "tool_calls": [{"name": "apply_patch", "args": {"input": "*** Begin Patch"}}]}),
                ]) + "\n",
                encoding="utf-8",
            )
            act_patch = transcript.inspect_turn_activity(tp_patch, "conv-patch")
            self.assertTrue(act_patch["turn_has_write_or_exit"])

            # 4. <GRILL_ME> 与 <TEAMWORK> 并存且调用 teamwork 子代理时不强制触发未调用 ask_question 续接
            tp_gt = root / "grill_team.jsonl"
            tp_gt.write_text(
                "\n".join([
                    json.dumps({
                        "type": "USER_INPUT",
                        "content": "<USER_REQUEST>/grill-me /teamwork 请梳理仓库问题</USER_REQUEST><ADDITIONAL_METADATA><GRILL_ME>on</GRILL_ME><TEAMWORK>on</TEAMWORK></ADDITIONAL_METADATA>",
                    }),
                    json.dumps({"type": "PLANNER_RESPONSE", "tool_calls": [{"name": "invoke_subagent", "args": {"TypeName": "teamwork"}}]}),
                    json.dumps({"type": "PLANNER_RESPONSE", "response": "已完成第一轮全面盘点并输出结论。"}),
                ]) + "\n",
                encoding="utf-8",
            )
            has_gm, called_aq, _ = transcript.inspect_agy_question_obligation(tp_gt)
            self.assertFalse(has_gm)
            self.assertFalse(called_aq)

            # 5. --card 返回的离线选型卡 file:/// 链接豁免末尾悬空续接
            card_reply = "已生成离线跨端选型卡，请点击打开选型：\nfile:///C:/Users/demo/AppData/Local/Temp/peer-card.html"
            self.assertIsNone(
                handoff.check_stop_incomplete_reply(
                    {"conversationId": "conv-card", "latestAssistantText": card_reply},
                    client="antigravity",
                    state_dir=state_dir,
                )
            )
            card_lead = "已生成选型卡 file:///C:/Users/demo/AppData/Local/Temp/peer-card-20261218-a1b2c3.html ，请在下方选择组合。"
            self.assertIsNone(
                handoff.check_stop_incomplete_reply(
                    {"conversationId": "conv-card-lead", "latestAssistantText": card_lead},
                    client="antigravity",
                    state_dir=state_dir,
                )
            )

            # 6. 普通文件引用链接不得豁免句尾悬空选项引出检测
            file_ref_lead = "修改详情见 [notes.md](file:///D:/repo/docs/notes.md)。请在下方选择处理方式。"
            self.assertIsNotNone(
                handoff.check_stop_incomplete_reply(
                    {"conversationId": "conv-file-ref-lead", "latestAssistantText": file_ref_lead},
                    client="antigravity",
                    state_dir=state_dir,
                )
            )

    def test_wave1b_swarm_workflow_reactive_wakeups_api_request_and_concurrency(self) -> None:
        from concurrent.futures import ThreadPoolExecutor
        import io

        with tempfile.TemporaryDirectory(prefix="test-l1-w1b-") as tmp:
            root = Path(tmp).resolve()
            state_dir = root / "state"
            cwd = root / "proj"
            (cwd / ".cae").mkdir(parents=True)
            (cwd / ".cae" / "project_anchors.md").write_text("基准：保持单向依赖边界", encoding="utf-8")

            # 1. 惰性导入 sqlite3：干净子进程加载 uguard_hook 不提前载入 sqlite3
            lazy_probe = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "-X",
                    "utf8",
                    "-c",
                    "import sys, runtime.l1_continuity.uguard_hook; assert 'sqlite3' not in sys.modules",
                ],
                cwd=REPO_ROOT,
                check=True,
            )
            self.assertEqual(lazy_probe.returncode, 0)

            # 2. _in_peer_subagent 在 main() 早期快速返回，不读取标准输入
            with (
                mock.patch.dict(os.environ, {"UGUARD_PEER_DEPTH": "1"}, clear=False),
                mock.patch.object(uguard_hook, "_read_stdin_payload", side_effect=AssertionError("不得读取 stdin")),
            ):
                out_buf = io.StringIO()
                with mock.patch("sys.stdout", out_buf):
                    rc = uguard_hook.main(["--client", "antigravity", "--event", "Stop"])
                self.assertEqual(rc, 0)
                self.assertEqual(json.loads(out_buf.getvalue()), {"decision": "allow"})

            # 3. _find_history_cli 遵循 CODEX_HOME 与 CLAUDE_CONFIG_DIR
            custom_codex = root / "custom_codex"
            hist_script = custom_codex / "skills" / "cae-history" / "scripts" / "cae_history.py"
            hist_script.parent.mkdir(parents=True)
            hist_script.write_text("# stub\n", encoding="utf-8")
            with (
                mock.patch.object(uguard_hook, "HOOKS_DIR", root / "isolated_hooks"),
                mock.patch.dict(
                    os.environ,
                    {
                        "CODEX_HOME": str(custom_codex),
                        "CLAUDE_CONFIG_DIR": str(root / "empty_claude"),
                        "DSH_HOME": str(root / "empty_dsh"),
                    },
                    clear=False,
                ),
            ):
                self.assertEqual(uguard_hook._find_history_cli(), hist_script)

            # 4. is_delegated_agy_transcript（含 >4KB 长任务书）与 is_subagent_payload 联动静默放行
            delegated_tp = root / "swarm_worker.jsonl"
            long_brief = "任务细则 " * 1200
            delegated_tp.write_text(
                "\n".join([
                    json.dumps({
                        "step_index": 0,
                        "source": "SYSTEM",
                        "type": "SYSTEM_MESSAGE",
                        "content": (
                            "The following is a <SYSTEM_MESSAGE> not actually sent by the user.\n\n"
                            "<SYSTEM_MESSAGE>\n"
                            "[Message] timestamp=2026-12-19T00:36:06Z sender=573e54b4-75f4-4ead-843c-defc5b1c50b6 "
                            f"priority=HIGH content=You have just started. {long_brief}\n"
                            "</SYSTEM_MESSAGE>"
                        ),
                    }, ensure_ascii=False),
                    json.dumps({"type": "PLANNER_RESPONSE", "response": "检查结论如下："}),
                ]) + "\n",
                encoding="utf-8",
            )
            self.assertTrue(transcript.is_delegated_agy_transcript(delegated_tp))
            delegated_payload = {
                "conversationId": "wf-1",
                "rootConversationId": "wf-1",
                "transcriptPath": str(delegated_tp),
                "latestAssistantText": "检查结论如下：",
            }
            self.assertTrue(transcript.is_subagent_payload(delegated_payload))
            with mock.patch.object(uguard_hook.subprocess, "Popen") as mock_popen:
                self.assertEqual(
                    uguard_hook.dispatch("antigravity", "PreInvocation", delegated_payload, state_dir),
                    {"injectSteps": []},
                )
                self.assertEqual(
                    uguard_hook.dispatch("antigravity", "Stop", delegated_payload, state_dir),
                    {"decision": "allow"},
                )
                mock_popen.assert_not_called()

            # 5. 异步 [Message] timestamp= SYSTEM_MESSAGE 唤醒重置 inspect_last_assistant_turn 与 <GRILL_ME>
            wakeup_tp = root / "reactive_wakeup.jsonl"
            wakeup_tp.write_text(
                "\n".join([
                    json.dumps({
                        "type": "USER_INPUT",
                        "content": "<USER_REQUEST>/grill-me 先访谈再启动</USER_REQUEST><ADDITIONAL_METADATA><GRILL_ME>on</GRILL_ME></ADDITIONAL_METADATA>",
                    }),
                    json.dumps({"type": "PLANNER_RESPONSE", "response": "上一轮悬空冒号："}),
                    json.dumps({
                        "type": "SYSTEM_MESSAGE",
                        "content": "<SYSTEM_MESSAGE>\n[Message] timestamp=2026-12-19T01:00:00Z sender=0cf51f43-1111-2222-3333-444455556666 content=@coordinator [done]\n</SYSTEM_MESSAGE>",
                    }),
                    json.dumps({"type": "PLANNER_RESPONSE", "response": "已汇总后台节点结果。"}),
                ]) + "\n",
                encoding="utf-8",
            )
            vis, _th, _tc, _intr = transcript.inspect_last_assistant_turn(wakeup_tp)
            self.assertEqual(vis, "已汇总后台节点结果。")
            has_gm_w, _aq_w, uoff_w = transcript.inspect_agy_question_obligation(wakeup_tp)
            self.assertFalse(has_gm_w)
            self.assertGreater(uoff_w, 0)

            # 6. _GRILL_ME_SLASH_RE 仅匹配命令起始位置，正文提及 /grill-me 不误触；多代理与规划移交工具清除访谈义务
            prose_tp = root / "prose_grill.jsonl"
            prose_tp.write_text(
                "\n".join([
                    json.dumps({"type": "USER_INPUT", "content": "Audit how /grill-me hooks behave under swarm"}),
                    json.dumps({"type": "PLANNER_RESPONSE", "response": "已完成审查。"}),
                ]) + "\n",
                encoding="utf-8",
            )
            self.assertEqual(transcript.inspect_agy_question_obligation(prose_tp)[:2], (False, False))

            for idx, tool_row in enumerate([
                {"type": "PLANNER_RESPONSE", "tool_calls": [{"name": "swarm", "args": {"action": "add"}}]},
                {"type": "PLANNER_RESPONSE", "tool_calls": [{"name": "swarm_wait", "args": {"since": 1}}]},
                {"type": "PLANNER_RESPONSE", "tool_calls": [{"name": "post_message", "args": {"text": "ok"}}]},
                {"type": "PLANNER_RESPONSE", "tool_calls": [{"name": "run_workflow", "args": {"Script": "pass"}}]},
                {"type": "PLANNER_RESPONSE", "tool_calls": [{"name": "exit_plan_mode", "args": {}}]},
                {"type": "PLANNER_RESPONSE", "tool_calls": [{"name": "invoke_subagent", "args": {"TypeName": "deep_coder"}}]},
            ]):
                orch_tp = root / f"orch_{idx}.jsonl"
                orch_tp.write_text(
                    "\n".join([
                        json.dumps({
                            "type": "USER_INPUT",
                            "content": "<USER_REQUEST>先推进任务</USER_REQUEST><ADDITIONAL_METADATA><GRILL_ME>on</GRILL_ME><BOOST>on</BOOST></ADDITIONAL_METADATA>",
                        }),
                        json.dumps(tool_row),
                        json.dumps({"type": "PLANNER_RESPONSE", "response": "已启动执行。"}),
                    ]) + "\n",
                    encoding="utf-8",
                )
                self.assertFalse(transcript.inspect_agy_question_obligation(orch_tp)[0], f"orch {idx}")

            # 7. _is_ephemeral_plan_file_target 豁免 brain/<id>/scratch/* 与 task.md，保持 explanation.md 为 False
            self.assertTrue(
                transcript._is_ephemeral_plan_file_target(
                    {"Path": "C:/Users/demo/.gemini/antigravity/brain/conv-1/scratch/wave1.md"}
                )
            )
            self.assertTrue(
                transcript._is_ephemeral_plan_file_target(
                    {"Path": "/home/demo/.gemini/antigravity/brain/conv-1/task.md"}
                )
            )
            self.assertFalse(
                transcript._is_ephemeral_plan_file_target(
                    {"Path": "/home/demo/.gemini/antigravity/brain/conv-1/explanation.md"}
                )
            )

            # 8. Claude api-request-* 遥测行在原话提取、工具步统计与末轮检查中全部忽略
            cc_api_tp = root / "claude_api_req.jsonl"
            cc_api_tp.write_text(
                "\n".join([
                    json.dumps({"type": "user", "message": {"role": "user", "content": "真实用户指令"}}),
                    json.dumps({
                        "type": "assistant",
                        "message": {"role": "assistant", "content": [{"type": "tool_use", "name": "Read", "input": {}}]},
                    }),
                    json.dumps({
                        "type": "api-request-blob",
                        "error": True,
                        "message": {"role": "user", "content": "缓存请求遥测伪用户文本"},
                    }),
                    json.dumps({
                        "type": "api-request-shape",
                        "message": {"role": "assistant", "content": [{"type": "tool_use", "name": "Bash", "input": {}}]},
                    }),
                    json.dumps({
                        "type": "assistant",
                        "message": {"role": "assistant", "content": [{"type": "text", "text": "最终可见答复。"}]},
                    }),
                ]) + "\n",
                encoding="utf-8",
            )
            self.assertEqual([r["content"] for r in transcript.extract_user_words_from_jsonl(cc_api_tp)], ["真实用户指令"])
            act_cc_api = transcript.inspect_turn_activity(cc_api_tp, "cc-api-1")
            self.assertEqual(act_cc_api["user_turn_count"], 1)
            self.assertEqual(act_cc_api["turn_tool_steps"], 1)
            self.assertEqual(transcript.inspect_last_assistant_turn(cc_api_tp), ("最终可见答复。", False, False, False))

            # 9. lastUserInput 提取、invocationNum > 0 跳过原话写锁与 O(1) 尾部去重
            self.assertEqual(transcript.submitted_user_text({"lastUserInput": "<USER_REQUEST>驼峰输入</USER_REQUEST>"}), "驼峰输入")
            uguard_hook.dispatch(
                "antigravity",
                "PreInvocation",
                {"conversationId": "conv-inv", "cwd": str(cwd), "lastUserInput": "不应写入", "invocationNum": 2},
                state_dir,
            )
            self.assertEqual(recovery.load_recorded_user_words(state_dir, "conv-inv"), [])
            uguard_hook.dispatch(
                "antigravity",
                "PreInvocation",
                {"conversationId": "conv-inv", "cwd": str(cwd), "lastUserInput": "首步写入", "invocationNum": 0},
                state_dir,
            )
            self.assertEqual([x["content"] for x in recovery.load_recorded_user_words(state_dir, "conv-inv")], ["首步写入"])
            self.assertFalse(recovery.append_user_prompt(state_dir, "conv-inv", "首步写入"))
            self.assertTrue(recovery.append_user_prompt(state_dir, "conv-inv", "第二步写入"))
            self.assertEqual(
                [x["content"] for x in recovery.load_recorded_user_words(state_dir, "conv-inv")],
                ["首步写入", "第二步写入"],
            )

            # 10. 空 sid 按 transcriptPath 哈希隔离，避免碰撞到 default；fullyIdle=False 抑制 grill_me 与 phase_reconcile
            tp_a = root / "no_sid_a.jsonl"
            tp_b = root / "no_sid_b.jsonl"
            for tp_x in (tp_a, tp_b):
                tp_x.write_text(
                    "\n".join([
                        json.dumps({"type": "USER_INPUT", "content": "测试"}),
                        json.dumps({"type": "PLANNER_RESPONSE", "response": "悬空冒号："}),
                    ]) + "\n",
                    encoding="utf-8",
                )
            self.assertNotEqual(transcript.safe_session_key("", str(tp_a)), transcript.safe_session_key("", str(tp_b)))
            self.assertIsNotNone(
                handoff.check_stop_incomplete_reply({"transcriptPath": str(tp_a)}, client="antigravity", state_dir=state_dir)
            )
            self.assertIsNotNone(
                handoff.check_stop_incomplete_reply({"transcriptPath": str(tp_b)}, client="antigravity", state_dir=state_dir)
            )

            tp_idle = root / "not_idle.jsonl"
            idle_rows = [
                json.dumps({
                    "type": "USER_INPUT",
                    "content": "<USER_REQUEST>第一轮实质任务</USER_REQUEST><ADDITIONAL_METADATA><GRILL_ME>on</GRILL_ME></ADDITIONAL_METADATA>",
                }),
                json.dumps({
                    "type": "USER_INPUT",
                    "content": "<USER_REQUEST>第二轮启动后台工作并等待</USER_REQUEST><ADDITIONAL_METADATA><GRILL_ME>on</GRILL_ME></ADDITIONAL_METADATA>",
                }),
            ]
            for i in range(21):
                idle_rows.append(json.dumps({"type": "PLANNER_RESPONSE", "tool_calls": [{"name": f"read_{i}"}]}))
            idle_rows.append(json.dumps({"type": "PLANNER_RESPONSE", "response": "后台任务运行中，等待异步完成通知。"}))
            tp_idle.write_text("\n".join(idle_rows) + "\n", encoding="utf-8")
            self.assertIsNone(
                handoff.check_stop_incomplete_reply(
                    {
                        "conversationId": "conv-not-idle",
                        "cwd": str(cwd),
                        "transcriptPath": str(tp_idle),
                        "fullyIdle": False,
                    },
                    client="antigravity",
                    state_dir=state_dir,
                )
            )
            # fullyIdle=False 仍保留 trailing_colon 检测
            self.assertEqual(
                handoff.check_stop_incomplete_reply(
                    {
                        "conversationId": "conv-not-idle-colon",
                        "latestAssistantText": "等待中：",
                        "fullyIdle": False,
                    },
                    client="antigravity",
                    state_dir=state_dir,
                ),
                handoff.TRAILING_COLON_REMINDER,
            )

            # 11. phase_anchor_lock 并发读改写互斥（20 轮屏障同步压测），不丢失各自更新字段
            for round_idx in range(20):
                race_sid = f"race-sid-{round_idx}"
                barrier = threading.Barrier(2)

                def _worker_a(sid_val: str = race_sid, bar: threading.Barrier = barrier) -> None:
                    bar.wait(timeout=2.0)
                    with recovery.phase_anchor_lock(state_dir, sid_val):
                        s = recovery.load_phase_anchor_state(state_dir, sid_val)
                        s["last_checkpoint_step"] = 77 + round_idx
                        recovery.save_phase_anchor_state(state_dir, sid_val, s)

                def _worker_b(sid_val: str = race_sid, bar: threading.Barrier = barrier) -> None:
                    bar.wait(timeout=2.0)
                    with recovery.phase_anchor_lock(state_dir, sid_val):
                        s = recovery.load_phase_anchor_state(state_dir, sid_val)
                        s["last_injected_user_turn"] = 5 + round_idx
                        recovery.save_phase_anchor_state(state_dir, sid_val, s)

                with ThreadPoolExecutor(max_workers=2) as pool:
                    fa = pool.submit(_worker_a)
                    fb = pool.submit(_worker_b)
                    fa.result()
                    fb.result()
                merged_st = recovery.load_phase_anchor_state(state_dir, race_sid)
                self.assertEqual(merged_st["last_checkpoint_step"], 77 + round_idx)
                self.assertEqual(merged_st["last_injected_user_turn"], 5 + round_idx)

            with self.assertRaises(ValueError):
                with recovery.phase_anchor_lock(state_dir, "err-prop-sid"):
                    raise ValueError("调用方异常应原样抛出而非触发二次 yield")

    def test_stage2b_lock_failclosed_retry_clear_quoted_req_agy_failopen_and_dash_args(self) -> None:
        import io

        with tempfile.TemporaryDirectory(prefix="test-l1-s2b-") as tmp:
            root = Path(tmp).resolve()
            state_dir = root / "state"
            cwd = root / "proj"
            (cwd / ".cae").mkdir(parents=True)
            (cwd / ".cae" / "project_anchors.md").write_text("基准：守恒格式与单向依赖", encoding="utf-8")

            # 1. phase_anchor_lock 超时或符号链接异常必须 fail-closed（绝不无锁进入临界区），
            #    而上层调用方在锁超时下 fail-open 返回且不覆写既有状态文件
            recovery.save_phase_anchor_state(
                state_dir,
                "locked-sid",
                {**recovery.load_phase_anchor_state(state_dir, "locked-sid"), "last_checkpoint_step": 42},
            )
            with mock.patch.object(recovery.core, "advisory_file_lock", side_effect=TimeoutError("lock busy")):
                entered = False
                with self.assertRaises(TimeoutError):
                    with recovery.phase_anchor_lock(state_dir, "other-locked-sid"):
                        entered = True
                self.assertFalse(entered)

                res_ps = recovery.handle_prompt_submit(
                    {"conversationId": "locked-sid", "cwd": str(cwd), "lastUserInput": "测试锁超时"},
                    client="antigravity",
                    state_dir=state_dir,
                )
                self.assertEqual(res_ps, {"injectSteps": []})
                self.assertEqual(
                    recovery.load_phase_anchor_state(state_dir, "locked-sid")["last_checkpoint_step"],
                    42,
                )
                self.assertIsNone(
                    handoff.check_stop_incomplete_reply(
                        {
                            "conversationId": "locked-sid",
                            "cwd": str(cwd),
                            "transcriptPath": str(cwd / ".cae" / "project_anchors.md"),
                            "latestAssistantText": "正常完成。",
                        },
                        client="antigravity",
                        state_dir=state_dir,
                    )
                )

            with mock.patch.object(handoff.core, "advisory_file_lock", side_effect=TimeoutError("handoff busy")):
                self.assertEqual(handoff.record_compaction(state_dir, "locked-sid"), (0, ""))

            with mock.patch.object(recovery.core, "advisory_file_lock", side_effect=ValueError("reparse rejected")):
                with self.assertRaises(ValueError):
                    with recovery.phase_anchor_lock(state_dir, "reparse-sid"):
                        pass
                out_reparse = io.StringIO()
                in_reparse = io.BytesIO(json.dumps({"conversationId": "reparse-sid", "cwd": str(cwd)}).encode("utf-8"))
                fake_stdin = mock.MagicMock()
                fake_stdin.isatty.return_value = False
                fake_stdin.buffer = in_reparse
                with mock.patch("sys.stdout", out_reparse), mock.patch("sys.stdin", fake_stdin):
                    rc_rep = uguard_hook.main(
                        ["--client", "antigravity", "--event", "PreInvocation", "--state-dir", str(state_dir)]
                    )
                self.assertEqual(rc_rep, 0)
                self.assertEqual(json.loads(out_reparse.getvalue()), {"injectSteps": []})

            # 2. inspect_last_assistant_turn：中途 HTTP 429 ERROR_MESSAGE 或 tool_use 后恢复 DONE 步骤必须清除 interrupted，
            #    而末尾真实 ERROR_MESSAGE 仍保持 interrupted=True
            tp_recovered = root / "recovered_retry.jsonl"
            tp_recovered.write_text(
                "\n".join([
                    json.dumps({"type": "USER_INPUT", "content": "计算残差范数"}),
                    json.dumps({
                        "type": "ERROR_MESSAGE",
                        "source": "SYSTEM",
                        "status": "DONE",
                        "error": "API error (attempt 1): Error 429 rate limit",
                    }),
                    json.dumps({
                        "type": "PLANNER_RESPONSE",
                        "source": "MODEL",
                        "status": "DONE",
                        "response": "重试成功，请确认参数：",
                    }),
                ]) + "\n",
                encoding="utf-8",
            )
            vis_r, th_r, tc_r, intr_r = transcript.inspect_last_assistant_turn(tp_recovered)
            self.assertEqual((vis_r, th_r, tc_r, intr_r), ("重试成功，请确认参数：", False, False, False))
            self.assertEqual(
                handoff.check_stop_incomplete_reply(
                    {"conversationId": "conv-rec", "transcriptPath": str(tp_recovered)},
                    client="antigravity",
                    state_dir=state_dir,
                ),
                handoff.TRAILING_COLON_REMINDER,
            )

            tp_terminal_err = root / "terminal_err.jsonl"
            tp_terminal_err.write_text(
                "\n".join([
                    json.dumps({"type": "USER_INPUT", "content": "继续计算"}),
                    json.dumps({"type": "PLANNER_RESPONSE", "source": "MODEL", "status": "DONE", "response": "半截输出："}),
                    json.dumps({"type": "ERROR_MESSAGE", "source": "SYSTEM", "error": "Fatal upstream disconnect"}),
                ]) + "\n",
                encoding="utf-8",
            )
            self.assertTrue(transcript.inspect_last_assistant_turn(tp_terminal_err)[3])
            self.assertIsNone(
                handoff.check_stop_incomplete_reply(
                    {"conversationId": "conv-term-err", "transcriptPath": str(tp_terminal_err)},
                    client="antigravity",
                    state_dir=state_dir,
                )
            )

            # 3. latest_user_turn_offset 绑定 empty_reply turn_sig：同轮追加推理不重复触发，新用户轮次正常重新触发
            tp_empty_turns = root / "empty_turns.jsonl"
            tp_empty_turns.write_text(
                "\n".join([
                    json.dumps({"type": "USER_INPUT", "content": "第一轮提问"}),
                    json.dumps({"type": "PLANNER_RESPONSE", "thinking": "思考片段一", "response": ""}),
                ]) + "\n",
                encoding="utf-8",
            )
            self.assertEqual(transcript.latest_user_turn_offset(tp_empty_turns), 0)
            self.assertEqual(
                handoff.check_stop_incomplete_reply(
                    {"conversationId": "conv-emp-uoff", "transcriptPath": str(tp_empty_turns)},
                    client="antigravity",
                    state_dir=state_dir,
                ),
                handoff.EMPTY_REPLY_REMINDER,
            )
            with tp_empty_turns.open("a", encoding="utf-8", newline="\n") as afp:
                afp.write(json.dumps({"type": "PLANNER_RESPONSE", "thinking": "同轮追加思考片段二", "response": ""}) + "\n")
            self.assertIsNone(
                handoff.check_stop_incomplete_reply(
                    {"conversationId": "conv-emp-uoff", "transcriptPath": str(tp_empty_turns)},
                    client="antigravity",
                    state_dir=state_dir,
                )
            )
            with tp_empty_turns.open("a", encoding="utf-8", newline="\n") as afp:
                afp.write(json.dumps({"type": "USER_INPUT", "content": "第二轮新提问"}) + "\n")
                afp.write(json.dumps({"type": "PLANNER_RESPONSE", "thinking": "第二轮仅思考", "response": ""}) + "\n")
            self.assertGreater(transcript.latest_user_turn_offset(tp_empty_turns), 0)
            self.assertEqual(
                handoff.check_stop_incomplete_reply(
                    {"conversationId": "conv-emp-uoff", "transcriptPath": str(tp_empty_turns)},
                    client="antigravity",
                    state_dir=state_dir,
                ),
                handoff.EMPTY_REPLY_REMINDER,
            )

            # 4. clean_user_text 仅剥离外层完整匹配 <USER_REQUEST> 信封，完整保留正文内引用的 <USER_REQUEST> 示例
            raw_quoted = "请排查 <USER_REQUEST>示例</USER_REQUEST> 在解析后丢失前后文的问题"
            self.assertEqual(transcript.clean_user_text(raw_quoted), raw_quoted)
            agy_quoted = (
                f"<USER_REQUEST>{raw_quoted}</USER_REQUEST>"
                "<ADDITIONAL_METADATA><GRILL_ME>off</GRILL_ME></ADDITIONAL_METADATA>"
            )
            self.assertEqual(transcript.clean_user_text(agy_quoted), raw_quoted)
            two_siblings = "<USER_REQUEST>甲</USER_REQUEST> 对比 <USER_REQUEST>乙</USER_REQUEST>"
            self.assertEqual(transcript.clean_user_text(two_siblings), two_siblings)

            # 5. Antigravity JSON fail-open 协议（跨端嵌套 SessionStart 与 PreInvocation 事件、损坏或超限标准输入与 _lib 平铺隔离部署）
            flat_hooks = root / "deployed_hooks"
            (flat_hooks / "_lib").mkdir(parents=True)
            (flat_hooks / "uguard_hook.py").write_bytes((REPO_ROOT / "runtime" / "l1_continuity" / "uguard_hook.py").read_bytes())
            (flat_hooks / "_lib" / "core.py").write_bytes((REPO_ROOT / "runtime" / "l0_core" / "core.py").read_bytes())
            for mod_n in ("handoff.py", "recovery.py", "transcript.py"):
                (flat_hooks / "_lib" / mod_n).write_bytes((REPO_ROOT / "runtime" / "l1_continuity" / mod_n).read_bytes())

            for ev_name, expected_json in (
                ("SessionStart", {"injectSteps": []}),
                ("PreInvocation", {"injectSteps": []}),
                ("Stop", {"decision": "allow"}),
            ):
                p_peer = subprocess.run(
                    [
                        sys.executable,
                        "-I",
                        "-B",
                        "-X",
                        "utf8",
                        str(flat_hooks / "uguard_hook.py"),
                        "--client",
                        "antigravity",
                        "--event",
                        ev_name,
                    ],
                    cwd=flat_hooks,
                    env={**os.environ, "UGUARD_PEER_DEPTH": "1"},
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    check=True,
                )
                self.assertEqual(json.loads(p_peer.stdout), expected_json, ev_name)

                p_bad = subprocess.run(
                    [
                        sys.executable,
                        "-I",
                        "-B",
                        "-X",
                        "utf8",
                        str(flat_hooks / "uguard_hook.py"),
                        "--client",
                        "antigravity",
                        "--event",
                        ev_name,
                    ],
                    cwd=flat_hooks,
                    input="{malformed json",
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    check=True,
                )
                self.assertEqual(json.loads(p_bad.stdout), expected_json, ev_name)

            oversize_stdin = mock.MagicMock()
            oversize_stdin.isatty.return_value = False
            oversize_stdin.buffer = io.BytesIO(b'{"a":"' + (b"x" * (4 * 1024 * 1024 + 32)) + b'"}')
            out_over = io.StringIO()
            with mock.patch("sys.stdin", oversize_stdin), mock.patch("sys.stdout", out_over):
                self.assertEqual(uguard_hook.main(["--client", "antigravity", "--event", "Stop"]), 0)
            self.assertEqual(json.loads(out_over.getvalue()), {"decision": "allow"})
            self.assertEqual(oversize_stdin.buffer.read(), b"")
            self.assertFalse((flat_hooks / "__pycache__").exists())
            self.assertFalse((flat_hooks / "_lib" / "__pycache__").exists())

            # 6. valid_session_id 保留名拒绝、{"subagent": None} 语义、_is_auxiliary_row 与 --session-id=-leading-dash 参数保护
            for bad_sid in (".", "..", ".hidden", "foo.", "CON", "nul", "COM1", "LPT9", "aux.json"):
                self.assertFalse(transcript.valid_session_id(bad_sid), bad_sid)
                self.assertRegex(transcript.safe_session_key(bad_sid), r"^[0-9a-f]{16}$")
            self.assertFalse(transcript.is_subagent_payload({"source": {"subagent": None}}))
            self.assertFalse(transcript.is_subagent_payload({"source": {"subagent": False}}))
            self.assertTrue(transcript.is_subagent_payload({"source": {"subagent": "reviewer"}}))
            for aux_type in (
                "CHECKPOINT",
                "CORTEX_STEP_TYPE_CHECKPOINT",
                "SYSTEM_MESSAGE",
                "CORTEX_STEP_TYPE_SYSTEM_MESSAGE",
            ):
                self.assertTrue(transcript._is_auxiliary_row({"type": aux_type}), aux_type)
            self.assertTrue(transcript._is_auxiliary_row({"type": "assistant", "isSidechain": True}))

            tp_side_cp = root / "sidechain_cp.jsonl"
            tp_side_cp.write_text(
                "\n".join([
                    json.dumps({"type": "CORTEX_STEP_TYPE_USER_INPUT", "content": "主任务"}),
                    json.dumps({"type": "CORTEX_STEP_TYPE_CHECKPOINT", "step_index": 7}),
                    json.dumps({
                        "type": "CORTEX_STEP_TYPE_SYSTEM_MESSAGE",
                        "step_index": 9,
                        "content": "[plan review] 请核对方案",
                    }),
                    json.dumps({
                        "type": "assistant",
                        "isSidechain": True,
                        "message": {"role": "assistant", "content": [{"type": "tool_use", "name": "Bash", "input": {}}]},
                    }),
                ]) + "\n",
                encoding="utf-8",
            )
            act_sc = transcript.inspect_turn_activity(tp_side_cp, "sc-1")
            self.assertEqual(act_sc["latest_checkpoint_step"], 7)
            self.assertEqual(act_sc["latest_plan_review_step"], 9)
            self.assertEqual(act_sc["turn_tool_steps"], 0)

            with (
                mock.patch.object(uguard_hook, "_history_config_enabled", return_value=True),
                mock.patch.object(uguard_hook, "_find_history_cli", return_value=REPO_ROOT / "runtime" / "history" / "cae_history.py"),
                mock.patch.object(uguard_hook.subprocess, "Popen") as mock_dash_popen,
            ):
                uguard_hook._trigger_history_stop(
                    "codex",
                    {
                        "workspace": str(cwd),
                        "session_id": "-leading-dash-sid",
                        "transcript_path": "-leading-dash-tp.jsonl",
                    },
                )
                mock_dash_popen.assert_called_once()
                spawned_cmd = mock_dash_popen.call_args.args[0]
                self.assertIn(f"--cwd={cwd}", spawned_cmd)
                self.assertIn("--session-id=-leading-dash-sid", spawned_cmd)
                self.assertIn("--transcript=-leading-dash-tp.jsonl", spawned_cmd)
                if os.name == "nt":
                    flags = mock_dash_popen.call_args.kwargs.get("creationflags", 0)
                    self.assertTrue(flags & getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
                    self.assertFalse(flags & getattr(subprocess, "DETACHED_PROCESS", 0))

    def test_long_path_continuity_bool_guard_and_swarm_grill_boundaries(self) -> None:
        from runtime.l0_core import core

        with tempfile.TemporaryDirectory(prefix="test-l1-lp-") as tmp:
            root = Path(tmp).resolve()
            deep = root
            idx = 0
            while len(str(deep)) < 265:
                deep = deep / f"连续性钩子长路径核验{idx:02d}_数值求解"
                idx += 1
            state_dir = deep / "状态目录"
            cwd = deep / "课题工作区"
            self.assertGreaterEqual(len(str(state_dir)), 260)

            # 1. 深层中文长路径下连续追加原话不得覆盖前序记录，课题基准与子代理回执正常加载
            core.atomic_write_text(cwd / ".cae" / "project_anchors.md", "基准：二阶守恒离散格式\n")
            core.atomic_write_json(
                cwd / ".agents" / "subagent_receipts" / "rcpt-01.json",
                {"target": "codex", "receipt_id": "rcpt-01", "exit_code": 0, "summary": "长路径回执核验通过"},
            )
            self.assertTrue(recovery.append_user_prompt(state_dir, "lp-sess", "第一轮深层长路径指令"))
            self.assertFalse(recovery.append_user_prompt(state_dir, "lp-sess", "第一轮深层长路径指令"))
            self.assertTrue(recovery.append_user_prompt(state_dir, "lp-sess", "第二轮深层长路径补充"))
            recorded = recovery.load_recorded_user_words(state_dir, "lp-sess")
            self.assertEqual([r["content"] for r in recorded], ["第一轮深层长路径指令", "第二轮深层长路径补充"])
            self.assertIn("二阶守恒离散格式", recovery.load_project_anchors(cwd))
            self.assertIn("长路径回执核验通过", recovery.collect_recent_receipts(cwd))

            # 2. 长路径下阶段状态读写、Stop 单次去重与 /swarm 委托子会话检测全链路有效
            st = recovery.load_phase_anchor_state(state_dir, "lp-sess")
            st["last_checkpoint_step"] = 18
            recovery.save_phase_anchor_state(state_dir, "lp-sess", st)
            self.assertEqual(recovery.load_phase_anchor_state(state_dir, "lp-sess")["last_checkpoint_step"], 18)

            self.assertTrue(handoff._claim_single_stop_nudge(state_dir, "antigravity", "lp-sess", "uoff_0", "trailing_colon"))
            self.assertFalse(handoff._claim_single_stop_nudge(state_dir, "antigravity", "lp-sess", "uoff_0", "trailing_colon"))

            swarm_tp = deep / "swarm_worker_long.jsonl"
            core.atomic_write_text(
                swarm_tp,
                "\n".join([
                    json.dumps({
                        "step_index": 0,
                        "type": "SYSTEM_MESSAGE",
                        "content": "<SYSTEM_MESSAGE>\n[Message] timestamp=2026-12-19T10:00:00Z sender=11111111-2222-3333-4444-555555555555 content=You have just started.\n</SYSTEM_MESSAGE>",
                    }),
                    json.dumps({"type": "PLANNER_RESPONSE", "response": "等待汇总："}),
                ]) + "\n",
            )
            self.assertTrue(transcript.is_delegated_agy_transcript(swarm_tp))
            self.assertIsNone(
                handoff.check_stop_incomplete_reply(
                    {"conversationId": "lp-swarm", "transcriptPath": str(swarm_tp), "latestAssistantText": "等待汇总："},
                    client="antigravity",
                    state_dir=state_dir,
                )
            )

            # 3. Windows \\?\ 扩展前缀路径在 load_project_anchors、phase_anchor_lock 与 transcript 解析中完全等价
            if os.name == "nt":
                ext_cwd = Path("\\\\?\\" + os.path.normpath(str(cwd)))
                ext_state = Path("\\\\?\\" + os.path.normpath(str(state_dir)))
                ext_tp = Path("\\\\?\\" + os.path.normpath(str(swarm_tp)))
                self.assertIn("二阶守恒离散格式", recovery.load_project_anchors(ext_cwd))
                self.assertTrue(transcript.is_delegated_agy_transcript(ext_tp))
                self.assertEqual(transcript.safe_session_key("", str(swarm_tp)), transcript.safe_session_key("", str(ext_tp)))
                with recovery.phase_anchor_lock(state_dir, "lp-reenter"):
                    with recovery.phase_anchor_lock(ext_state, "lp-reenter"):
                        self.assertEqual(recovery.load_phase_anchor_state(ext_state, "lp-sess")["last_checkpoint_step"], 18)

            # 4. <GRILL_ME> 同轮先命中 trailing_colon 后，续接回复未调 ask_question 须被 agy_reply_continue 去重放行
            grill_tp = deep / "grill_cross_kind.jsonl"
            core.atomic_write_text(
                grill_tp,
                "\n".join([
                    json.dumps({
                        "type": "USER_INPUT",
                        "content": "<USER_REQUEST>/grill-me 梳理接口边界</USER_REQUEST><ADDITIONAL_METADATA><GRILL_ME>on</GRILL_ME></ADDITIONAL_METADATA>",
                    }),
                    json.dumps({"type": "PLANNER_RESPONSE", "response": "先核对以下两项取舍："}),
                ]) + "\n",
            )
            r_first = handoff.check_stop_incomplete_reply(
                {"conversationId": "lp-grill", "transcriptPath": str(grill_tp), "latestAssistantText": "先核对以下两项取舍："},
                client="antigravity",
                state_dir=state_dir,
            )
            self.assertEqual(r_first, handoff.TRAILING_COLON_REMINDER)
            r_second = handoff.check_stop_incomplete_reply(
                {"conversationId": "lp-grill", "transcriptPath": str(grill_tp), "latestAssistantText": "我将继续补充设计说明。"},
                client="antigravity",
                state_dir=state_dir,
            )
            self.assertIsNone(r_second)

            # 5. policy.json 与压缩计数拒绝以布尔值替代整数
            core.atomic_write_json(state_dir / "handoff" / "policy.json", {"mode": "advisory", "compact_limit": True})
            self.assertEqual(handoff.load_handoff_policy(state_dir), ("advisory", 0))
            core.atomic_write_json(state_dir / "handoff" / "bool-sess.json", {"session_id": "bool-sess", "compactions": True})
            cnt, notice = handoff.record_compaction(state_dir, "bool-sess")
            self.assertEqual((cnt, notice), (1, ""))

    def test_wave4_multistep_empty_reply_repeated_digest_session_anchors_truncation_and_cli_failopen(self) -> None:
        import io

        with tempfile.TemporaryDirectory(prefix="test-l1-w4-") as tmp:
            root = Path(tmp).resolve()
            state_dir = root / "state"
            cwd = root / "proj"
            (cwd / ".cae").mkdir(parents=True)
            (cwd / ".cae" / "project_anchors.md").write_text("基准：零静默降级，守恒通量核验", encoding="utf-8")

            # 1. 三端“工具调用（附带冒号结尾过渡语）+ 工具回执 + 末步仅推理无可见正文”均须检出空回复而非残留前序文本或跳过
            agy_multi = root / "agy_multi_empty.jsonl"
            agy_multi.write_text(
                "\n".join([
                    json.dumps({"type": "USER_INPUT", "content": "检查配置文件"}),
                    json.dumps({
                        "type": "PLANNER_RESPONSE",
                        "response": "我先读取配置文件：",
                        "toolCalls": [{"name": "read_file", "args": {"Path": "cfg.toml"}}],
                    }),
                    json.dumps({"type": "CORTEX_STEP_TYPE_TOOL_RESPONSE", "output": "ok"}),
                    json.dumps({"type": "PLANNER_RESPONSE", "thinking": "已确认内容，准备回答但未输出正文", "response": ""}),
                ]) + "\n",
                encoding="utf-8",
            )
            self.assertEqual(transcript.inspect_last_assistant_turn(agy_multi), ("", True, False, False))
            self.assertEqual(
                handoff.check_stop_incomplete_reply(
                    {"conversationId": "w4-agy-m1", "transcriptPath": str(agy_multi)},
                    client="antigravity",
                    state_dir=state_dir,
                ),
                handoff.EMPTY_REPLY_REMINDER,
            )

            codex_multi = root / "codex_multi_empty.jsonl"
            codex_multi.write_text(
                "\n".join([
                    json.dumps({"type": "event_msg", "payload": {"type": "user_message", "message": "运行核验"}}),
                    json.dumps({"type": "event_msg", "payload": {"type": "agent_message", "message": "我先执行检查："}}),
                    json.dumps({"type": "response_item", "payload": {"type": "function_call", "name": "shell"}}),
                    json.dumps({"type": "response_item", "payload": {"type": "function_call_output", "output": "rc=0"}}),
                    json.dumps({"type": "event_msg", "payload": {"type": "agent_reasoning", "text": "仅推理无可见消息"}}),
                ]) + "\n",
                encoding="utf-8",
            )
            self.assertEqual(transcript.inspect_last_assistant_turn(codex_multi), ("", True, False, False))
            self.assertEqual(
                handoff.check_stop_incomplete_reply(
                    {"session_id": "w4-codex-m1", "transcript_path": str(codex_multi)},
                    client="codex",
                    state_dir=state_dir,
                ),
                handoff.EMPTY_REPLY_REMINDER,
            )

            # Codex 缺少显式 function_call_output 行而直接进入末步 agent_reasoning 时同样须复位 has_tool_call
            codex_no_out = root / "codex_no_out_empty.jsonl"
            codex_no_out.write_text(
                "\n".join([
                    json.dumps({"type": "event_msg", "payload": {"type": "user_message", "message": "再次运行核验"}}),
                    json.dumps({"type": "response_item", "payload": {"type": "function_call", "name": "shell"}}),
                    json.dumps({"type": "event_msg", "payload": {"type": "agent_reasoning", "text": "末步推理"}}),
                ]) + "\n",
                encoding="utf-8",
            )
            self.assertEqual(transcript.inspect_last_assistant_turn(codex_no_out), ("", True, False, False))

            claude_multi = root / "claude_multi_empty.jsonl"
            claude_multi.write_text(
                "\n".join([
                    json.dumps({"type": "user", "message": {"role": "user", "content": "核对单元测试"}}),
                    json.dumps({
                        "type": "assistant",
                        "message": {
                            "role": "assistant",
                            "content": [
                                {"type": "text", "text": "我先读取测试文件："},
                                {"type": "tool_use", "id": "tu_1", "name": "Read", "input": {"file_path": "t.py"}},
                            ],
                        },
                    }),
                    json.dumps({
                        "type": "user",
                        "message": {
                            "role": "user",
                            "content": [{"type": "tool_result", "tool_use_id": "tu_1", "content": "content"}],
                        },
                    }),
                    json.dumps({
                        "type": "assistant",
                        "message": {
                            "role": "assistant",
                            "content": [{"type": "thinking", "thinking": "仅内部思考无正文块"}],
                        },
                    }),
                ]) + "\n",
                encoding="utf-8",
            )
            self.assertEqual(transcript.inspect_last_assistant_turn(claude_multi), ("", True, False, False))
            self.assertEqual(
                handoff.check_stop_incomplete_reply(
                    {"session_id": "w4-claude-m1", "transcript_path": str(claude_multi)},
                    client="claude",
                    state_dir=state_dir,
                ),
                handoff.EMPTY_REPLY_REMINDER,
            )

            # 2. inspect_turn_activity 跨轮重复相同用户指令在经过助手消息或工具派发后正常递增轮次，同轮相邻重复仍合并
            rep_tp = root / "repeat_turns.jsonl"
            rep_rows = [
                json.dumps({"type": "event_msg", "payload": {"type": "user_message", "message": "执行边界通量核验"}}),
                json.dumps({"type": "response_item", "payload": {"type": "message", "role": "user", "content": "执行边界通量核验"}}),
                json.dumps({"type": "response_item", "payload": {"type": "function_call", "name": "cmd_0"}}),
                json.dumps({"type": "event_msg", "payload": {"type": "agent_message", "message": "第一轮核验完成。"}}),
            ]
            rep_tp.write_text("\n".join(rep_rows) + "\n", encoding="utf-8")
            c1 = transcript.inspect_turn_activity(rep_tp, "rep-sid")
            self.assertEqual(c1["user_turn_count"], 1)
            self.assertEqual(c1["substantive_user_turns"], 1)
            self.assertEqual(c1["last_user_digest"], "")

            with rep_tp.open("a", encoding="utf-8") as fp:
                fp.write(json.dumps({"type": "event_msg", "payload": {"type": "user_message", "message": "执行边界通量核验"}}) + "\n")
                for i in range(20):
                    fp.write(json.dumps({"type": "response_item", "payload": {"type": "function_call", "name": f"step_{i}"}}) + "\n")
                fp.write(json.dumps({"type": "event_msg", "payload": {"type": "agent_message", "message": "第二轮重度核验完成。"}}) + "\n")
            c2 = transcript.inspect_turn_activity(rep_tp, "rep-sid", prev_cursor=recovery._cursor_snapshot(c1))
            self.assertEqual(c2["user_turn_count"], 2)
            self.assertEqual(c2["substantive_user_turns"], 2)
            self.assertEqual(c2["turn_tool_steps"], 20)

            # 假定上一轮 user_turn_count==1 已触发过核对，第二轮输入相同指令满 20 步时仍须单次触发阶段收尾核对
            recovery.save_phase_anchor_state(
                state_dir,
                "rep-sid",
                {
                    **recovery.load_phase_anchor_state(state_dir, "rep-sid"),
                    "last_injected_user_turn": 1,
                    "cursor": recovery._cursor_snapshot(c1),
                },
            )
            reconcile_msg = handoff.check_stop_incomplete_reply(
                {
                    "session_id": "rep-sid",
                    "cwd": str(cwd),
                    "transcript_path": str(rep_tp),
                    "last_assistant_message": "第二轮重度核验完成。",
                },
                client="codex",
                state_dir=state_dir,
            )
            self.assertIsNotNone(reconcile_msg)
            self.assertIn("阶段收尾核对", reconcile_msg or "")

            # 3. SessionStart 已注入课题基准声明后同步持久化 anchors_injected=True，首轮 UserPromptSubmit 不重复注入
            ss_resp = uguard_hook.dispatch(
                "claude",
                "SessionStart",
                {"session_id": "ss-dedup-1", "cwd": str(cwd)},
                state_dir,
            )
            self.assertIn("守恒通量核验", ss_resp.get("hookSpecificOutput", {}).get("additionalContext", ""))
            self.assertTrue(recovery.load_phase_anchor_state(state_dir, "ss-dedup-1")["anchors_injected"])

            with mock.patch.object(recovery, "load_recorded_user_words", side_effect=AssertionError("无转录路径不应全量重读 user-words")):
                ups_resp = uguard_hook.dispatch(
                    "claude",
                    "UserPromptSubmit",
                    {"session_id": "ss-dedup-1", "cwd": str(cwd), "prompt": "首轮提问"},
                    state_dir,
                )
            self.assertEqual(ups_resp, {})
            self.assertNotIn("last_injected_bytes", recovery.load_phase_anchor_state(state_dir, "ss-dedup-1"))

            # 若 SessionStart(compact) 时工作区尚无 project_anchors.md（仅恢复原话），后续新建 project_anchors.md 后首轮仍可正常注入
            bare_cwd = root / "bare_proj"
            bare_cwd.mkdir()
            recovery.append_user_prompt(state_dir, "ss-no-anchor", "历史原话约束")
            ss_words_only = uguard_hook.dispatch(
                "codex",
                "SessionStart",
                {"session_id": "ss-no-anchor", "source": "compact", "cwd": str(bare_cwd)},
                state_dir,
            )
            self.assertIn("历史原话约束", ss_words_only.get("hookSpecificOutput", {}).get("additionalContext", ""))
            self.assertFalse(recovery.load_phase_anchor_state(state_dir, "ss-no-anchor")["anchors_injected"])
            (bare_cwd / "project_anchors.md").write_text("后补课题基准", encoding="utf-8")
            ups_after_add = uguard_hook.dispatch(
                "codex",
                "UserPromptSubmit",
                {"session_id": "ss-no-anchor", "cwd": str(bare_cwd), "prompt": "继续推进"},
                state_dir,
            )
            self.assertIn("后补课题基准", ups_after_add.get("hookSpecificOutput", {}).get("additionalContext", ""))

            # 4. 转录文件截断或轮转后已写入新发言时，resolve_user_words 保留本地已记录的前序原话前缀与未刷入尾项
            rot_tp = root / "rotated.jsonl"
            for item in (
                "第1轮：保留单向依赖边界。",
                "继续",
                "第3轮：严禁弱化数值容差。",
                "继续",
                "第5轮：轮转后已刷入转录的新指令。",
                "第6轮：尚未刷入转录的尾部新指令。",
            ):
                recovery.append_user_prompt(state_dir, "rot-sid", item)
            rot_tp.write_text(
                "\n".join([
                    json.dumps({"type": "USER_INPUT", "content": "继续"}),
                    json.dumps({"type": "USER_INPUT", "content": "第5轮：轮转后已刷入转录的新指令。"}),
                ]) + "\n",
                encoding="utf-8",
            )
            merged_rot = recovery.resolve_user_words(
                {"session_id": "rot-sid", "transcriptPath": str(rot_tp)},
                client="antigravity",
                state_dir=state_dir,
            )
            self.assertEqual(
                [r["content"] for r in merged_rot],
                [
                    "第1轮：保留单向依赖边界。",
                    "继续",
                    "第3轮：严禁弱化数值容差。",
                    "继续",
                    "第5轮：轮转后已刷入转录的新指令。",
                    "第6轮：尚未刷入转录的尾部新指令。",
                ],
            )

            # 轮转后新转录发言尚未同步至 user-words 时，同样保留 user-words 全部历史前缀
            rot_unrecorded = root / "rotated_unrec.jsonl"
            recovery.append_user_prompt(state_dir, "rot-unrec", "前序第1轮约束")
            recovery.append_user_prompt(state_dir, "rot-unrec", "前序第2轮约束")
            rot_unrecorded.write_text(
                json.dumps({"type": "USER_INPUT", "content": "轮转后独立新轮次"}) + "\n",
                encoding="utf-8",
            )
            self.assertEqual(
                [
                    r["content"]
                    for r in recovery.resolve_user_words(
                        {"session_id": "rot-unrec", "transcriptPath": str(rot_unrecorded)},
                        client="antigravity",
                        state_dir=state_dir,
                    )
                ],
                ["前序第1轮约束", "前序第2轮约束", "轮转后独立新轮次"],
            )

            # 5. uguard_hook.main 命令行参数缺失或非法时，走 _infer_cli_client_event 回退放行并返回退出码 0
            for bad_argv, expected_obj in (
                (["--client", "antigravity", "--event", "Stop", "--state-dir"], {"decision": "allow"}),
                (["--event=PreInvocation", "--state-dir"], {"injectSteps": []}),
                (["--client", "invalid-client", "--event", "Stop"], None),
                (["--client", "antigravity"], None),
            ):
                out_cli = io.StringIO()
                err_cli = io.StringIO()
                with mock.patch("sys.stdout", out_cli), mock.patch("sys.stderr", err_cli):
                    rc_cli = uguard_hook.main(bad_argv)
                self.assertEqual(rc_cli, 0, f"argv={bad_argv}")
                if expected_obj is None:
                    self.assertEqual(out_cli.getvalue().strip(), "", f"argv={bad_argv}")
                else:
                    self.assertEqual(json.loads(out_cli.getvalue()), expected_obj, f"argv={bad_argv}")

    def test_v651_default_handoff_policy_and_custom_override(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l1-v651-pol-") as tmp:
            state_dir = Path(tmp) / "state"
            # 1. 默认无 policy.json 时返回 ("advisory", 2)，第 2 次压缩返回交接建议
            self.assertEqual(handoff.load_handoff_policy(state_dir), ("advisory", 2))
            c1, n1 = handoff.record_compaction(state_dir, "def-sess")
            self.assertEqual((c1, n1), (1, ""))
            c2, n2 = handoff.record_compaction(state_dir, "def-sess")
            self.assertEqual(c2, 2)
            self.assertIn("已压缩 2 次", n2)

            # 2. 显式自定义 policy.json (mode / compact_limit) 100% 兼容
            policy_file = state_dir / "handoff" / "policy.json"
            policy_file.parent.mkdir(parents=True, exist_ok=True)
            policy_file.write_text(json.dumps({"mode": "advisory", "compact_limit": 4}), encoding="utf-8")
            self.assertEqual(handoff.load_handoff_policy(state_dir), ("advisory", 4))
            self.assertEqual(handoff.record_compaction(state_dir, "cust-sess"), (1, ""))
            self.assertEqual(handoff.record_compaction(state_dir, "cust-sess"), (2, ""))
            self.assertEqual(handoff.record_compaction(state_dir, "cust-sess"), (3, ""))
            c4, n4 = handoff.record_compaction(state_dir, "cust-sess")
            self.assertEqual(c4, 4)
            self.assertIn("已压缩 4 次", n4)

            policy_file.write_text(json.dumps({"mode": "advisory", "compact_limit": 0}), encoding="utf-8")
            self.assertEqual(handoff.load_handoff_policy(state_dir), ("advisory", 0))
            self.assertEqual(handoff.record_compaction(state_dir, "zero-sess"), (1, ""))
            self.assertEqual(handoff.record_compaction(state_dir, "zero-sess"), (2, ""))

            policy_file.write_text(json.dumps({"mode": "off", "compact_limit": 1}), encoding="utf-8")
            self.assertEqual(handoff.load_handoff_policy(state_dir), ("off", 1))
            self.assertEqual(handoff.record_compaction(state_dir, "off-sess"), (0, ""))

            # 3. 存在显式 policy.json 但省略 compact_limit 时保持旧语义 ("advisory", 0)
            policy_file.write_text(json.dumps({"mode": "advisory"}), encoding="utf-8")
            self.assertEqual(handoff.load_handoff_policy(state_dir), ("advisory", 0))
            self.assertEqual(handoff.record_compaction(state_dir, "omit-sess"), (1, ""))
            self.assertEqual(handoff.record_compaction(state_dir, "omit-sess"), (2, ""))

    def test_v651_activity_tokens_total_steps_and_nonblocking_saturation_advisories(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l1-v651-sat-") as tmp:
            root = Path(tmp).resolve()
            state_dir = root / "state"
            cwd = root / "proj"
            (cwd / ".cae").mkdir(parents=True)
            (cwd / ".cae" / "project_anchors.md").write_text("基准：二阶守恒离散与严格单向依赖", encoding="utf-8")
            env_iso = {"UGUARD_HISTORY_STATE_DIR": str(root / "no-hist")}

            # 1. 三端单步上下文 token 口径、跨轮累计 total_tool_steps、checkpoint_count、游标持久化与 cursor_reset
            agy_tp = root / "agy_tokens.jsonl"
            agy_tp.write_text(
                "\n".join([
                    json.dumps({"type": "USER_INPUT", "content": "第1轮：检查边界通量"}),
                    json.dumps({
                        "type": "PLANNER_RESPONSE",
                        "input_tokens": 55_000,
                        "cache_read_tokens": 120_000,
                        "output_tokens": 900,
                        "tool_calls": [{"name": "read_file"}],
                    }),
                    json.dumps({"type": "CHECKPOINT", "step_index": 10}),
                ]) + "\n",
                encoding="utf-8",
            )
            a1 = transcript.inspect_turn_activity(agy_tp, "agy-t1")
            self.assertEqual(a1["total_tool_steps"], 1)
            self.assertEqual(a1["turn_tool_steps"], 1)
            self.assertEqual(a1["checkpoint_count"], 1)
            self.assertEqual(a1["latest_context_tokens"], 175_000)

            snap1 = recovery._cursor_snapshot(a1)
            self.assertEqual(snap1["total_tool_steps"], 1)
            self.assertEqual(snap1["checkpoint_count"], 1)
            self.assertEqual(snap1["latest_context_tokens"], 175_000)

            with agy_tp.open("a", encoding="utf-8") as fp:
                fp.write(json.dumps({"type": "USER_INPUT", "content": "第2轮：补充验证收敛阶"}) + "\n")
                fp.write(json.dumps({
                    "type": "PLANNER_RESPONSE",
                    "input_tokens": 62_000,
                    "cache_read_tokens": 310_000,
                    "tool_calls": [{"name": "run_command"}],
                }) + "\n")
                fp.write(json.dumps({"type": "PLANNER_RESPONSE", "response": "已完成单步验证。"}) + "\n")
            a2 = transcript.inspect_turn_activity(agy_tp, "agy-t1", prev_cursor=snap1)
            self.assertEqual(a2["turn_tool_steps"], 1)
            self.assertEqual(a2["total_tool_steps"], 2)
            self.assertEqual(a2["checkpoint_count"], 1)
            self.assertEqual(a2["latest_context_tokens"], 372_000)

            # Claude message.usage 口径: input_tokens + cache_read_input_tokens + cache_creation_input_tokens
            cc_tp = root / "claude_tokens.jsonl"
            cc_tp.write_text(
                "\n".join([
                    json.dumps({"type": "user", "message": {"role": "user", "content": "核对算子谱半径"}}),
                    json.dumps({
                        "type": "assistant",
                        "message": {
                            "role": "assistant",
                            "usage": {
                                "input_tokens": 8_000,
                                "cache_read_input_tokens": 330_000,
                                "cache_creation_input_tokens": 25_000,
                                "output_tokens": 1_200,
                            },
                            "content": [{"type": "text", "text": "谱半径已核对。"}],
                        },
                    }),
                ]) + "\n",
                encoding="utf-8",
            )
            act_cc = transcript.inspect_turn_activity(cc_tp, "cc-t1")
            self.assertEqual(act_cc["latest_context_tokens"], 363_000)

            # Codex token_count 口径: 仅取 info.last_token_usage.input_tokens，绝不误取累计计费 total_token_usage
            cx_tp = root / "codex_tokens.jsonl"
            cx_tp.write_text(
                "\n".join([
                    json.dumps({"type": "event_msg", "payload": {"type": "user_message", "message": "第1轮：检查时间推进"}}),
                    json.dumps({
                        "type": "event_msg",
                        "payload": {
                            "type": "token_count",
                            "info": {
                                "total_token_usage": {"input_tokens": 980_000, "output_tokens": 45_000},
                                "last_token_usage": {"input_tokens": 140_000, "cached_input_tokens": 120_000, "output_tokens": 800},
                            },
                        },
                    }),
                    json.dumps({"type": "event_msg", "payload": {"type": "agent_message", "message": "第一轮正常完成。"}}),
                ]) + "\n",
                encoding="utf-8",
            )
            act_cx_below = transcript.inspect_turn_activity(cx_tp, "cx-t1")
            self.assertEqual(act_cx_below["latest_context_tokens"], 140_000)

            # cursor_reset 重置累计字段
            agy_tp_reset = root / "agy_reset_chk.jsonl"
            agy_tp_reset.write_text(json.dumps({"type": "USER_INPUT", "content": "新会话首轮"}) + "\n", encoding="utf-8")
            act_reset = transcript.inspect_turn_activity(agy_tp_reset, "agy-t1", prev_cursor=recovery._cursor_snapshot(a2))
            self.assertTrue(act_reset["cursor_reset"])
            self.assertEqual(act_reset["total_tool_steps"], 0)
            self.assertEqual(act_reset["checkpoint_count"], 0)
            self.assertEqual(act_reset["latest_context_tokens"], 0)

            # 2. 跨越阈值时普通 Stop (< 20 步) 绝不单独强行触发 continue/block 额外模型轮次
            with mock.patch.dict(os.environ, env_iso, clear=False):
                self.assertEqual(
                    uguard_hook.dispatch(
                        "antigravity",
                        "Stop",
                        {"conversationId": "agy-t1", "cwd": str(cwd), "transcriptPath": str(agy_tp), "latestAssistantText": "已完成单步验证。"},
                        state_dir,
                    ),
                    {"decision": "allow"},
                )
                self.assertEqual(
                    uguard_hook.dispatch(
                        "claude",
                        "Stop",
                        {"session_id": "cc-t1", "cwd": str(cwd), "transcript_path": str(cc_tp), "last_assistant_message": "谱半径已核对。"},
                        state_dir,
                    ),
                    {},
                )

            # 3. 当 Stop 已命中 20 步 phase_reconcile 且跨越阈值（如 >= 360k tokens 或 >= 400 步）时，交接提示附于核对尾部
            heavy_tp = root / "codex_heavy_sat.jsonl"
            h_rows = [
                json.dumps({"type": "event_msg", "payload": {"type": "user_message", "message": "第1轮：保持通量离散守恒。"}}),
                json.dumps({"type": "event_msg", "payload": {"type": "agent_message", "message": "明白。"}}),
                json.dumps({"type": "event_msg", "payload": {"type": "user_message", "message": "第2轮：批量核查全部网格算例。"}}),
            ]
            for i in range(20):
                h_rows.append(json.dumps({"type": "response_item", "payload": {"type": "function_call", "name": f"step_{i}"}}))
            h_rows.append(json.dumps({
                "type": "event_msg",
                "payload": {
                    "type": "token_count",
                    "info": {
                        "total_token_usage": {"input_tokens": 1_200_000},
                        "last_token_usage": {"input_tokens": 375_000},
                    },
                },
            }))
            h_rows.append(json.dumps({"type": "event_msg", "payload": {"type": "agent_message", "message": "全部算例已核查完毕。"}}))
            heavy_tp.write_text("\n".join(h_rows) + "\n", encoding="utf-8")
            with mock.patch.dict(os.environ, env_iso, clear=False):
                heavy_stop = uguard_hook.dispatch(
                    "codex",
                    "Stop",
                    {
                        "session_id": "cx-heavy-sat",
                        "cwd": str(cwd),
                        "transcript_path": str(heavy_tp),
                        "last_assistant_message": "全部算例已核查完毕。",
                    },
                    state_dir,
                )
            self.assertEqual(heavy_stop.get("decision"), "block")
            self.assertIn("<!-- user-guard:phase-reanchor -->", heavy_stop.get("reason", ""))
            self.assertIn("<!-- user-guard:session-health -->", heavy_stop.get("reason", ""))
            # H07 跨入口单会话去重：重度 Stop 已发出健康提示后，紧随的 UserPromptSubmit 不重复注入
            self.assertTrue(
                recovery.load_phase_anchor_state(state_dir, "cx-heavy-sat", str(heavy_tp))["saturation_advisory_emitted"]
            )
            post_heavy_ups = uguard_hook.dispatch(
                "codex",
                "UserPromptSubmit",
                {"session_id": "cx-heavy-sat", "cwd": str(cwd), "transcript_path": str(heavy_tp), "prompt": "核对后继续"},
                state_dir,
            )
            # 首轮尚未注入课题基准时仅注入基准，不再重复附带 session-health；再下一轮完全静默
            post_heavy_ctx = post_heavy_ups.get("hookSpecificOutput", {}).get("additionalContext", "")
            self.assertNotIn("<!-- user-guard:session-health -->", post_heavy_ctx)
            self.assertEqual(
                uguard_hook.dispatch(
                    "codex",
                    "UserPromptSubmit",
                    {"session_id": "cx-heavy-sat", "cwd": str(cwd), "transcript_path": str(heavy_tp), "prompt": "再下一轮"},
                    state_dir,
                ),
                {},
            )

            # 4. Antigravity CHECKPOINT 同步调用 record_compaction，第 2 次压缩恢复在 build_recovery_context 中附带交接提示
            cp_tp = root / "agy_two_cp.jsonl"
            cp_tp.write_text(
                "\n".join([
                    json.dumps({"type": "USER_INPUT", "content": "保持有限体积通量配对抵消"}),
                    json.dumps({"type": "CHECKPOINT", "step_index": 50}),
                ]) + "\n",
                encoding="utf-8",
            )
            cp_pay = {"conversationId": "agy-cp-2", "cwd": str(cwd), "transcriptPath": str(cp_tp)}
            cp_r1 = uguard_hook.dispatch("antigravity", "PreInvocation", cp_pay, state_dir)
            cp1_text = cp_r1["injectSteps"][0]["systemMessage"]["systemMessage"]
            self.assertIn("<!-- user-guard:recovery -->", cp1_text)
            self.assertNotIn("<!-- user-guard:session-health -->", cp1_text)

            with cp_tp.open("a", encoding="utf-8") as fp:
                fp.write(json.dumps({"type": "CHECKPOINT", "step_index": 120}) + "\n")
                # B08: 重复 step_index 的 CHECKPOINT 不重复累加 checkpoint_count，且合并外层与 plannerResponse token
                fp.write(json.dumps({"type": "CHECKPOINT", "step_index": 120}) + "\n")
                fp.write(json.dumps({
                    "type": "CORTEX_STEP_TYPE_PLANNER_RESPONSE",
                    "input_tokens": 50_000,
                    "plannerResponse": {"cacheReadTokens": 110_000, "response": "ok"},
                }) + "\n")
            act_merged = transcript.inspect_turn_activity(cp_tp, "agy-cp-2")
            self.assertEqual(act_merged["checkpoint_count"], 2)
            self.assertEqual(act_merged["latest_context_tokens"], 160_000)

            cp_r2 = uguard_hook.dispatch("antigravity", "PreInvocation", cp_pay, state_dir)
            cp2_msg = cp_r2["injectSteps"][0]["systemMessage"]
            cp2_text = cp2_msg["systemMessage"]
            self.assertIn("<!-- user-guard:recovery -->", cp2_text)
            self.assertNotIn("<!-- user-guard:session-health -->", cp2_text)
            cp2_md = cp2_msg.get("metadata", {}).get("user_markdown", "")
            self.assertIn("已压缩 2 次", cp2_md)

            # V7.0.0: 第 3 次 CHECKPOINT 模型上下文仍保持零健康警告干扰，且 metadata.user_markdown 升级为新增压缩分级提示
            with cp_tp.open("a", encoding="utf-8") as fp:
                fp.write(json.dumps({"type": "CHECKPOINT", "step_index": 200}) + "\n")
            cp_r3 = uguard_hook.dispatch("antigravity", "PreInvocation", cp_pay, state_dir)
            cp3_msg = cp_r3["injectSteps"][0]["systemMessage"]
            cp3_text = cp3_msg["systemMessage"]
            self.assertIn("<!-- user-guard:recovery -->", cp3_text)
            self.assertNotIn("<!-- user-guard:session-health -->", cp3_text)
            cp3_md = cp3_msg.get("metadata", {}).get("user_markdown", "")
            self.assertIn("已压缩 3 次", cp3_md)
            self.assertNotEqual(cp2_md, cp3_md)

            # H08: V6.5.0 旧游标缺少 3 个新增累计键且文件无增长时，不触发 cursor_reset 但从 0 完整补扫并立即持久化新游标
            cur_after_cp3 = transcript.inspect_turn_activity(cp_tp, "agy-cp-2")
            v650_legacy_cursor = {
                k: v
                for k, v in recovery._cursor_snapshot(cur_after_cp3).items()
                if k not in ("total_tool_steps", "checkpoint_count", "latest_context_tokens")
            }
            migrated_act = transcript.inspect_turn_activity(cp_tp, "agy-cp-2", prev_cursor=v650_legacy_cursor)
            self.assertFalse(migrated_act["cursor_reset"])
            self.assertEqual(migrated_act["checkpoint_count"], 3)
            self.assertEqual(migrated_act["latest_context_tokens"], 160_000)

            st_legacy = recovery.load_phase_anchor_state(state_dir, "agy-cp-2", str(cp_tp))
            st_legacy["cursor"] = v650_legacy_cursor
            recovery.save_phase_anchor_state(state_dir, "agy-cp-2", st_legacy, str(cp_tp))
            uguard_hook.dispatch("antigravity", "PreInvocation", cp_pay, state_dir)
            persisted_cur = recovery.load_phase_anchor_state(state_dir, "agy-cp-2", str(cp_tp))["cursor"]
            for req_k in ("total_tool_steps", "checkpoint_count", "latest_context_tokens"):
                self.assertIn(req_k, persisted_cur)
            self.assertEqual(persisted_cur["checkpoint_count"], 3)

            # 5. handle_prompt_submit 首次跨越 latest_context_tokens >= 360_000 或 total_tool_steps >= 400 单次注入尾部提示，后续常规轮次恢复零注入
            steps_tp = root / "codex_400_steps.jsonl"
            s_rows = [json.dumps({"type": "event_msg", "payload": {"type": "user_message", "message": "初始设置"}})]
            for i in range(402):
                s_rows.append(json.dumps({"type": "response_item", "payload": {"type": "function_call", "name": f"t_{i}"}}))
            steps_tp.write_text("\n".join(s_rows) + "\n", encoding="utf-8")
            # 先预设 anchors_injected=True 模拟会话中后段常规轮次
            pre_st = recovery.load_phase_anchor_state(state_dir, "cx-400")
            pre_st["anchors_injected"] = True
            recovery.save_phase_anchor_state(state_dir, "cx-400", pre_st)

            u_hit = uguard_hook.dispatch(
                "codex",
                "UserPromptSubmit",
                {"session_id": "cx-400", "cwd": str(cwd), "transcript_path": str(steps_tp), "prompt": "继续推进下一子项"},
                state_dir,
            )
            hit_ctx = u_hit.get("hookSpecificOutput", {}).get("additionalContext", "")
            self.assertIn("<!-- user-guard:session-health -->", hit_ctx)
            self.assertTrue(recovery.load_phase_anchor_state(state_dir, "cx-400")["saturation_advisory_emitted"])

            # 后续常规轮次恢复零注入
            u_after = uguard_hook.dispatch(
                "codex",
                "UserPromptSubmit",
                {"session_id": "cx-400", "cwd": str(cwd), "transcript_path": str(steps_tp), "prompt": "再核对一处边界"},
                state_dir,
            )
            self.assertEqual(u_after, {})

            # H07: 普通提问已发出健康提示后，后续触发 SessionStart(compact/resume) 恢复上下文时不再重复附加健康提示
            ss_after_hit = uguard_hook.dispatch(
                "codex",
                "SessionStart",
                {"session_id": "cx-400", "source": "compact", "cwd": str(cwd), "transcript_path": str(steps_tp)},
                state_dir,
            )
            ss_after_ctx = ss_after_hit.get("hookSpecificOutput", {}).get("additionalContext", "")
            self.assertIn("<!-- user-guard:recovery -->", ss_after_ctx)
            self.assertNotIn("<!-- user-guard:session-health -->", ss_after_ctx)

            # H07: 非空 sid 会话内发生转录截断 cursor_reset 时，保留会话级 saturation_advisory_emitted 不重发
            steps_tp.write_text("\n".join(s_rows) + "\n\n", encoding="utf-8")
            with steps_tp.open("w", encoding="utf-8") as fp:
                fp.write(json.dumps({"type": "event_msg", "payload": {"type": "user_message", "message": "轮转后新头部"}}) + "\n")
                for i in range(401):
                    fp.write(json.dumps({"type": "response_item", "payload": {"type": "function_call", "name": f"r_{i}"}}) + "\n")
            u_rot = uguard_hook.dispatch(
                "codex",
                "UserPromptSubmit",
                {"session_id": "cx-400", "cwd": str(cwd), "transcript_path": str(steps_tp), "prompt": "轮转后继续"},
                state_dir,
            )
            self.assertEqual(u_rot, {})
            self.assertTrue(recovery.load_phase_anchor_state(state_dir, "cx-400", str(steps_tp))["saturation_advisory_emitted"])

            # B12: policy.json 设为 mode == "off" 时，即使跨越令牌与步数阈值也完全抑制健康度交接提示
            (state_dir / "handoff").mkdir(parents=True, exist_ok=True)
            (state_dir / "handoff" / "policy.json").write_text(json.dumps({"mode": "off"}), encoding="utf-8")
            off_st = recovery.load_phase_anchor_state(state_dir, "cx-off-mode")
            off_st["anchors_injected"] = True
            recovery.save_phase_anchor_state(state_dir, "cx-off-mode", off_st)
            u_off = uguard_hook.dispatch(
                "codex",
                "UserPromptSubmit",
                {"session_id": "cx-off-mode", "cwd": str(cwd), "transcript_path": str(steps_tp), "prompt": "关闭交接建议模式"},
                state_dir,
            )
            self.assertEqual(u_off, {})

    def test_v651_agy_queued_interjection_prompt_digest_dedup(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l1-v651-queue-") as tmp:
            root = Path(tmp).resolve()
            state_dir = root / "state"
            cwd = root / "proj"
            cwd.mkdir()

            # invocationNum == 0 记录初始原话并写入 last_recorded_prompt_digest
            uguard_hook.dispatch(
                "antigravity",
                "PreInvocation",
                {"conversationId": "agy-q1", "cwd": str(cwd), "invocationNum": 0, "prompt": "第一条：启动网格加密测试"},
                state_dir,
            )
            st0 = recovery.load_phase_anchor_state(state_dir, "agy-q1")
            self.assertTrue(st0.get("last_recorded_prompt_digest"))
            self.assertEqual(
                [r["content"] for r in recovery.load_recorded_user_words(state_dir, "agy-q1")],
                ["第一条：启动网格加密测试"],
            )

            # invocationNum > 0 且 prompt 未变化：绝不重复写盘
            with mock.patch.object(recovery, "append_user_prompt", side_effect=AssertionError("相同 prompt 不得重复写盘")):
                uguard_hook.dispatch(
                    "antigravity",
                    "PreInvocation",
                    {"conversationId": "agy-q1", "cwd": str(cwd), "invocationNum": 1, "prompt": "第一条：启动网格加密测试"},
                    state_dir,
                )

            # invocationNum > 0 但等待期间用户发送新队列插话：摘要变化，立即记入 user-words
            uguard_hook.dispatch(
                "antigravity",
                "PreInvocation",
                {"conversationId": "agy-q1", "cwd": str(cwd), "invocationNum": 2, "prompt": "插话补充：严禁改动松弛系数"},
                state_dir,
            )
            self.assertEqual(
                [r["content"] for r in recovery.load_recorded_user_words(state_dir, "agy-q1")],
                ["第一条：启动网格加密测试", "插话补充：严禁改动松弛系数"],
            )

            # 紧接着同插话的后续工具步 invocationNum == 3 仍去重跳过
            with mock.patch.object(recovery, "append_user_prompt", side_effect=AssertionError("相同插话不得重复写盘")):
                uguard_hook.dispatch(
                    "antigravity",
                    "PreInvocation",
                    {"conversationId": "agy-q1", "cwd": str(cwd), "invocationNum": 3, "prompt": "插话补充：严禁改动松弛系数"},
                    state_dir,
                )

            # B09: 单行超 16 KiB 历史原话且无缓存摘要时回退 load_recorded_user_words，仍能检测后续插话变化
            long_prompt = "超长历史原话说明：" + ("甲乙丙丁" * 4500)
            self.assertTrue(recovery.append_user_prompt(state_dir, "agy-long-q", long_prompt))
            uguard_hook.dispatch(
                "antigravity",
                "PreInvocation",
                {"conversationId": "agy-long-q", "cwd": str(cwd), "invocationNum": 2, "prompt": "超长原话后的新队列插话"},
                state_dir,
            )
            self.assertEqual(
                [r["content"] for r in recovery.load_recorded_user_words(state_dir, "agy-long-q")],
                [long_prompt, "超长原话后的新队列插话"],
            )

    def test_v651_narrow_credential_masking_and_zero_false_positives(self) -> None:
        pem_hdr = "-----BEGIN " + "OPENSSH PRIVATE KEY-----"
        pem_ftr = "-----END " + "OPENSSH PRIVATE KEY-----"
        pem_block = f"{pem_hdr}\nb3BlbnNzaC1rZXktdjEAAAAABG5vbmU=\n{pem_ftr}"
        tok_sk = "sk-" + "proj-" + ("A9b8" * 7)
        tok_ghp = "ghp_" + ("K7m2" * 9)
        tok_gho = "gho_" + ("Q3p5" * 9)
        tok_pat = "github_pat_" + ("Z8x1_" * 6)
        tok_aiza = "AIza" + ("SyD4e5F" * 5)
        tok_akia = "AKIA" + "IOSFODNN7EXAMPLE"
        tok_ya29 = "ya29." + ("a0AfH6SM" * 4)
        url_cred = "ssh://cfd_user:" + "Sup3rS3cret!" + "@198.51.100.10:2222/data/runs"
        cn_pwd = "登录密码：" + "MyLab#2026"
        cn_pass2 = "访问口令 = " + "Tok_998877"
        en_pwd = "password: " + "SecValue_42"
        en_passwd = "passwd=" + "RootPass_77"
        json_pwd = '{"password": "' + "JsonSec_55" + '", "passwd": \'' + "SingleQ_66" + "'}"
        spaced_pwd = '{"password": "' + "alpha beta" + '"}'
        compact_pwd = '{"password":' + "123" + ',"name":"demo"}'

        raw_secret_msg = (
            f"请连接 {url_cred}，{cn_pwd}，{cn_pass2}，{en_pwd}，{en_passwd}，"
            f"配置 {json_pwd} 与 {spaced_pwd} 及 {compact_pwd}；"
            f"备用令牌 {tok_sk} / {tok_ghp} / {tok_gho} / {tok_pat} / {tok_aiza} / {tok_akia} / {tok_ya29}。\n"
            f"密钥如下：\n{pem_block}\n"
        )
        masked = recovery.mask_sensitive_user_text(raw_secret_msg)
        self.assertIn("<REDACTED_SECRET>", masked)
        self.assertIn("ssh://cfd_user:<REDACTED_SECRET>@198.51.100.10:2222/data/runs", masked)
        self.assertIn('{"password": "<REDACTED_SECRET>", "passwd": \'<REDACTED_SECRET>\'}', masked)
        self.assertIn('{"password": "<REDACTED_SECRET>"}', masked)
        self.assertIn('{"password":<REDACTED_SECRET>,"name":"demo"}', masked)
        self.assertNotIn("alpha beta", masked)
        for secret_piece in (
            "OPENSSH PRIVATE KEY",
            "b3BlbnNzaC1rZXktdjE",
            tok_sk,
            tok_ghp,
            tok_gho,
            tok_pat,
            tok_aiza,
            tok_akia,
            tok_ya29,
            "Sup3rS3cret!",
            "MyLab#2026",
            "Tok_998877",
            "SecValue_42",
            "RootPass_77",
            "JsonSec_55",
            "SingleQ_66",
        ):
            self.assertNotIn(secret_piece, masked)

        # 对 RFC 5737 测试地址、端口、无口令 URL、合成 UUID、40 位 Git SHA、数学公式、函数调用与类型注解零误伤
        benign_scientific = (
            "节点 198.51.100.10:2222 与 http://203.0.113.8:8080/metrics 及 ssh://ubuntu@198.51.100.10:22 连通；"
            "测试会话 UUID 00000000-0000-4000-8000-000000000001，基准提交 7625cbd16dfe17beacfffeb95243a538edb362a7；"
            "收敛指标 ||u - u_h||_{L^2} <= C * h^2 (rtol=1e-8, alpha_k = beta_k / (1 + gamma_k))；"
            "标识符 mask_sensitive_user_text、task-notification-dispatcher-v2、sk_learn_adapter、"
            "password = getpass()、passwd = read_secret(ctx)、"
            "def f(password: str, a: float, b: list, c: dict, d: set, e: tuple): pass、"
            "password_retry_limit = 3、if password == expected_password: pass。"
        )
        self.assertEqual(recovery.mask_sensitive_user_text(benign_scientific), benign_scientific)

        # 在 append_user_prompt 与 _format_user_window 均生效
        with tempfile.TemporaryDirectory(prefix="test-l1-v651-mask-") as tmp:
            state_dir = Path(tmp) / "state"
            self.assertTrue(recovery.append_user_prompt(state_dir, "mask-s1", raw_secret_msg))
            disk_raw = (state_dir / "user-words" / "mask-s1.jsonl").read_text(encoding="utf-8")
            self.assertNotIn("MyLab#2026", disk_raw)
            self.assertNotIn(tok_sk, disk_raw)
            self.assertIn("<REDACTED_SECRET>", disk_raw)

            win_out = recovery._format_user_window(
                [{"content": f"直接从转录读取的原话：{tok_ghp}，口令: RawTok_123，测试地址 198.51.100.10:8080", "timestamp": ""}],
                limit=1200,
            )
            self.assertNotIn(tok_ghp, win_out)
            self.assertNotIn("RawTok_123", win_out)
            self.assertIn("<REDACTED_SECRET>", win_out)
            self.assertIn("198.51.100.10:8080", win_out)

    def test_v651_project_anchors_2048_budget_and_receipt_diagnostics(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l1-v651-anc-rcpt-") as tmp:
            root = Path(tmp).resolve()
            state_dir = root / "state"
            cwd = root / "proj"
            (cwd / ".cae").mkdir(parents=True)

            # 1. H09: 同一份恰好 2048 字符与 2049 字符的四节活档案同时在 audit_project_anchors 与 load_project_anchors / build_recovery_context 零误差对齐
            from runtime.axioms import anchor_audit

            (cwd / "docs").mkdir(parents=True, exist_ok=True)
            (cwd / "docs" / "spec.md").write_text("# 课题单源规范\n", encoding="utf-8")
            sec_prefix = (
                "---\nactive_batch_id: BATCH-2026-12-V651\nlast_reorganized_at: 2026-12-21T08:00:00Z\n---\n\n"
                "# 课题活档案\n\n"
                "## 一、上位问题与核心建模假设\n"
            )
            sec_tail = (
                "\n\n## 二、现役数据批次与单源指针\n"
                "- 现役批次 `BATCH-2026-12-V651`，规范见 [说明](../docs/spec.md)。\n\n"
                "## 三、下位实现约定与表示边界\n"
                "- 采用局部双线性参考单元与两级加密网格误差比核验。\n\n"
                "## 四、已否决支线与待提纯反例\n"
                "- [已否决] 弯曲流形切向显式单步外推支线（TAIL_SEC4_SENTINEL_KEEP_INTACT）。"
            )
            recovery.append_user_prompt(state_dir, "anc-2048-s", "核对第四节已否决支线是否完整保留")
            anc_file = cwd / ".cae" / "project_anchors.md"
            for body_len, expect_fold_and_warn in ((1900, False), (2048, False), (2049, True)):
                pad_needed = body_len - len(sec_prefix) - len(sec_tail)
                self.assertGreater(pad_needed, 100)
                body_str = (
                    sec_prefix
                    + "- "
                    + ("守恒变分弱形式假设条目说明" * ((pad_needed // 13) + 2))[: pad_needed - 2]
                    + sec_tail
                )
                self.assertEqual(len(body_str), body_len)
                anc_file.write_text(body_str + "\n", encoding="utf-8")

                aud = anchor_audit.audit_project_anchors(anc_file, repo_root=cwd)
                self.assertTrue(aud["ok"], (body_len, aud["violations"]))
                loaded_anc = recovery.load_project_anchors(cwd)
                rec_ctx = recovery.build_recovery_context(
                    cwd,
                    {"conversationId": "anc-2048-s"},
                    client="antigravity",
                    state_dir=state_dir,
                    max_total_chars=7600,
                )
                if expect_fold_and_warn:
                    self.assertIn("ANCHOR_RECOVERY_TRUNCATION_WARNING", [w["code"] for w in aud["warnings"]])
                    self.assertIn("中段已折叠", loaded_anc)
                else:
                    self.assertEqual(aud["warnings"], [], body_len)
                    self.assertNotIn("中段已折叠", loaded_anc)
                    self.assertIn("TAIL_SEC4_SENTINEL_KEEP_INTACT", loaded_anc)
                    self.assertNotIn("中段已折叠", rec_ctx)
                    self.assertIn("TAIL_SEC4_SENTINEL_KEEP_INTACT", rec_ctx)

            # B11: 超大损坏整数 PID 不触发 OverflowError，安全判为已退出
            self.assertFalse(recovery._is_pid_alive(10**25))
            self.assertFalse(recovery._is_pid_alive(0x80000000))

            # 2. collect_recent_receipts 识别 running(存活/已退出)、孤儿 *.stream.jsonl 与 verify_exit_code != 0
            rdir = cwd / ".agents" / "subagent_receipts"
            rdir.mkdir(parents=True)
            # (a) status=running 且 PID 存活 (当前测试进程自身 PID)
            (rdir / "20261221_080001_opencode_alive01.json").write_text(
                json.dumps({"target": "opencode", "receipt_id": "alive01", "status": "running", "pid": os.getpid()}),
                encoding="utf-8",
            )
            (rdir / "20261221_080001_opencode_alive01.stream.jsonl").write_text('{"type":"start"}\n', encoding="utf-8")

            # (b) status=running 但 PID 已退出
            exited_proc = subprocess.Popen([sys.executable, "-c", "pass"])
            exited_proc.wait(timeout=5)
            dead_pid = exited_proc.pid
            # 关闭底层句柄后验证已退出 PID
            del exited_proc
            (rdir / "20261221_080002_codex_dead02.json").write_text(
                json.dumps({"target": "codex", "receipt_id": "dead02", "status": "running", "pid": dead_pid}),
                encoding="utf-8",
            )

            # (c) 无配套 .json 的孤儿 *.stream.jsonl
            (rdir / "20261221_080003_claude_orphan03.stream.jsonl").write_text('{"type":"chunk"}\n', encoding="utf-8")

            # (d) verify_exit_code != 0
            (rdir / "20261221_080004_codex_vfail04.json").write_text(
                json.dumps({
                    "target": "codex",
                    "receipt_id": "vfail04",
                    "status": "completed",
                    "exit_code": 1,
                    "verify_exit_code": 2,
                    "summary": "修改后宿主自检未通过",
                }),
                encoding="utf-8",
            )

            with mock.patch.dict(os.environ, {"UGUARD_RECEIPT_STATE_DIR": str(Path(tmp) / "empty_rstate")}, clear=False):
                rcpt_text = recovery.collect_recent_receipts(cwd, max_items=10)
            self.assertIn("alive01", rcpt_text)
            self.assertIn("运行中", rcpt_text)
            # alive01 有配套 .json，其 .stream.jsonl 不得重复计为孤儿
            self.assertEqual(rcpt_text.count("alive01"), 1)
            self.assertIn("dead02", rcpt_text)
            self.assertIn("中断未完成", rcpt_text)
            self.assertIn("orphan03", rcpt_text)
            self.assertIn("中断无终态回执", rcpt_text)
            self.assertIn("vfail04", rcpt_text)
            self.assertIn("自检失败 rc=2", rcpt_text)

    def test_v652_agy_step_dedup_question_card_setext_veto_and_cli_mask(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l1-v652-") as tmp:
            root = Path(tmp).resolve()
            cwd = root / "proj"
            (cwd / ".cae").mkdir(parents=True)
            (cwd / ".agents" / "subagent_receipts").mkdir(parents=True)

            # 1. 课题基准开头 YAML 分隔线不与标题粘连为 Setext 二级标题
            (cwd / ".cae" / "project_anchors.md").write_text(
                "---\nactive_batch_id: BATCH-V652\n---\n\n# 课题活档案\n- 守恒弱形式检验\n",
                encoding="utf-8",
            )
            anc_loaded = recovery.load_project_anchors(cwd)
            self.assertTrue(anc_loaded.startswith("### 课题基准声明\n\n---\n"), anc_loaded)

            # 2. AGY v2.42.0 同 step_index 重复 USER_INPUT 去重、提问卡答复提取与跨轮同文保留
            tp = root / "transcript_full.jsonl"
            rows = [
                {
                    "type": "CORTEX_STEP_TYPE_USER_INPUT",
                    "step_index": 1,
                    "content": "<USER_REQUEST>撤销</USER_REQUEST>",
                },
                {
                    "type": "CORTEX_STEP_TYPE_PLANNER_RESPONSE",
                    "step_index": 2,
                    "plannerResponse": {
                        "response": "请确认要撤销的范围",
                        "toolCalls": [{"id": "call_q1", "name": "ask_question", "args": {}}],
                    },
                },
                {
                    "type": "CORTEX_STEP_TYPE_USER_INPUT",
                    "step_index": 1,
                    "content": "<USER_REQUEST>撤销</USER_REQUEST>",
                },
                {
                    "type": "CORTEX_STEP_TYPE_GENERIC",
                    "step_index": 3,
                    "tool_call_id": "call_q1",
                    "name": "ask_question",
                    "status": "done",
                    "content": "Q1: 选择范围\nA1: 仅回退上一提交\n<ADDITIONAL_METADATA>meta</ADDITIONAL_METADATA>",
                },
                {
                    "type": "CORTEX_STEP_TYPE_USER_INPUT",
                    "step_index": 4,
                    "content": "<USER_REQUEST>撤销</USER_REQUEST>",
                },
            ]
            tp.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows[:3]) + "\n", encoding="utf-8")
            act = transcript.inspect_turn_activity(tp)
            self.assertEqual(act["user_turn_count"], 1, act)
            self.assertGreaterEqual(act["turn_tool_steps"], 1, act)

            tp.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
            words = [w["content"] for w in transcript.extract_user_words_from_jsonl(tp)]
            self.assertEqual(words, ["撤销", "【提问卡选择】\nA1: 仅回退上一提交", "撤销"])

            # 3. 回执审查否决识别、.final.json 覆盖 .running.json 以及超大损坏 JSON 流日志回退
            rdir = cwd / ".agents" / "subagent_receipts"
            (rdir / "run_veto.running.json").write_text(
                json.dumps({"receipt_id": "run_veto", "status": "running", "pid": os.getpid(), "target": "codex"}),
                encoding="utf-8",
            )
            (rdir / "run_veto.final.json").write_text(
                json.dumps(
                    {
                        "receipt_id": "run_veto",
                        "target": "codex",
                        "preset": "review",
                        "exit_code": 0,
                        "summary": "发现两处边界通量未配平，暂不建议封版。",
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            (rdir / "run_big.json").write_text("{" + ("x" * 70000), encoding="utf-8")
            (rdir / "run_big.stream.jsonl").write_text(
                json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "流日志回退摘要已恢复"}}, ensure_ascii=False)
                + "\n",
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {"UGUARD_RECEIPT_STATE_DIR": str(root / "rstate")}, clear=False):
                rec_summary = recovery.collect_recent_receipts(cwd)
            self.assertIn("审查否决", rec_summary)
            self.assertNotIn("运行中", rec_summary)
            self.assertIn("回执超限或损坏，回退流日志", rec_summary)
            self.assertIn("run_big.stream.jsonl", rec_summary)

            # 4. 命令行凭据参数与自动化交互口令掩码
            masked = recovery.mask_sensitive_user_text(
                "执行 ssh" + "pass -p 'S3cretCliPass#9' ssh host && send \"Exp3ctPass!2\\r\""
            )
            self.assertNotIn("S3cretCliPass#9", masked)
            self.assertNotIn("Exp3ctPass!2", masked)


    def test_receipt_recovery_never_infers_approval_or_rollback(self) -> None:
        # 恢复层读到的是已持久化的回执，不能重新根据进程退出状态授予技术批准。
        for label, record in (
            ("进程失败", {"exit_code": 1, "verdict": "failed_process", "review_decision_token": "APPROVE"}),
            ("缺失退出码", {"review_decision_token": "APPROVE"}),
            ("旧查询回执", {"exit_code": 0, "verdict": "review_approved", "summary": "6.5.2"}),
            ("旧版默认批准", {
                "schema_version": 3, "exit_code": 0, "verdict": "review_approved",
                "review_decision_token": "APPROVE", "summary": "6.5.2",
            }),
            ("旧版引用示例", {
                "schema_version": 3, "exit_code": 0, "verdict": "review_approved",
                "review_decision_token": "APPROVE", "summary": "例如 VERDICT: APPROVE",
            }),
            ("自检失败", {"exit_code": 0, "verify_exit_code": 3, "review_decision_token": "APPROVE"}),
        ):
            with self.subTest(case=label):
                status = recovery._classify_receipt_status(record, record.get("summary", ""))
                self.assertNotIn("审查通过", status)
                self.assertNotEqual(status, "成功")

        timeout = {"exit_code": 124, "error_code": "timeout", "verdict": "rejected_timeout_dirty"}
        for state in (None, "not_required", "unavailable", "partial_failed", "rolled_back"):
            with self.subTest(rollback=state):
                record = dict(timeout)
                if state is not None:
                    record["rollback_status"] = state
                status = recovery._classify_receipt_status(record, "")
                self.assertIn("超时", status)
                self.assertEqual("已回滚" in status, state == "rolled_back", status)

        for code, decision, expected in ((0, "APPROVE", "审查通过"), (0, "REJECT", "审查否决"),
                                          (1, "REJECT", "审查否决"), (0, "NEEDS_EVIDENCE", "待补证据")):
            with self.subTest(code=code, decision=decision):
                status = recovery._classify_receipt_status(
                    {"review_decision_token": decision, "exit_code": code}, "VERDICT: " + decision
                )
                self.assertIn(expected, status)

    def test_scope_violation_and_timeout_remain_visible_together(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l1-scope-timeout-") as tmp:
            root = Path(tmp).resolve()
            record = {
                "receipt_id": "limit", "exit_code": 3, "status": "completed", "timed_out": True,
                "scope_violation": True, "verdict": "rejected_scope_violation", "rollback_status": "not_attempted_shared",
            }
            for dest in (".agents/subagent_receipts/limit.json", ".cae/cloud_status/receipt_limit_finished.json"):
                with self.subTest(dest=dest), mock.patch.dict(os.environ, {"UGUARD_RECEIPT_STATE_DIR": str(root / "state")}):
                    path = root / dest
                    path.parent.mkdir(parents=True)
                    path.write_text(json.dumps(record), encoding="utf-8")
                    summary = recovery.collect_recent_receipts(root)
                    self.assertIn("越界", summary)
                    self.assertIn("超时", summary)
                    self.assertNotIn("已回滚", summary)
                    path.unlink()

    def test_explicit_no_timeout_takes_precedence_over_exit_124(self) -> None:
        record = {
            "exit_code": 124, "process_exit_code": 124, "error_code": "process_failed",
            "verdict": "failed_process", "timed_out": False,
        }
        status = recovery._classify_receipt_status(record, "")
        self.assertNotIn("超时", status)
        self.assertIn("124", status)


class TestV700Wave1AContinuity(unittest.TestCase):
    def setUp(self) -> None:
        tmp = self.enterContext(tempfile.TemporaryDirectory(prefix="test-l1-v700-1a-"))
        env_keys = (
            "TEMP", "TMP", "LOCALAPPDATA", "HOME", "USERPROFILE", "APPDATA",
            "CODEX_HOME", "XDG_STATE_HOME", "UGUARD_RECEIPT_STATE_DIR", "UGUARD_HISTORY_STATE_DIR",
        )
        self.enterContext(mock.patch.dict(os.environ, dict.fromkeys(env_keys, tmp), clear=False))
        self.root = Path(tmp).resolve()
        self.state_dir = self.root / "state"
        self.cwd = self.root / "proj"
        (self.cwd / ".cae").mkdir(parents=True)

    def test_agy_preinvocation_nonzero_fast_path_and_midturn_checkpoint_recovery(self) -> None:
        (self.cwd / ".cae" / "project_anchors.md").write_text(
            "---\nactive_batch_id: BATCH-V700\nlast_reorganized_at: 2026-12-24T00:00:00Z\n---\n\n# 课题基准\n",
            encoding="utf-8",
        )
        tp = self.root / "agy_fast.jsonl"
        tp.write_text(
            "\n".join([
                json.dumps({"type": "USER_INPUT", "step_index": 1, "content": "核查网格雅可比行列式正定性"}),
                json.dumps({"type": "PLANNER_RESPONSE", "step_index": 2, "toolCalls": [{"name": "read_file"}]}),
            ]) + "\n",
            encoding="utf-8",
        )
        pay_step2 = {
            "conversationId": "agy-fast-1",
            "cwd": str(self.cwd),
            "transcriptPath": str(tp),
            "invocationNum": 2,
            "lastUserInput": "核查网格雅可比行列式正定性",
        }
        # invocationNum != 0 且无新 CHECKPOINT：快路径直接返回空 injectSteps，不阻塞加载课题基准或全量活动扫描
        with (
            mock.patch.object(recovery, "load_project_anchors", side_effect=AssertionError("续步快路径不得读基准")),
            mock.patch.object(transcript, "inspect_turn_activity", side_effect=AssertionError("续步快路径不得全量扫轨迹")),
        ):
            res_fast = uguard_hook.dispatch("antigravity", "PreInvocation", pay_step2, self.state_dir)
        self.assertEqual(res_fast, {"injectSteps": []})

        # 续步中途突然发生宿主 CHECKPOINT 压缩时，仍须切入完整恢复注入
        with tp.open("a", encoding="utf-8") as fp:
            fp.write(json.dumps({"type": "CORTEX_STEP_TYPE_CHECKPOINT", "step_index": 60}) + "\n")
        res_cp = uguard_hook.dispatch("antigravity", "PreInvocation", pay_step2, self.state_dir)
        self.assertEqual(len(res_cp["injectSteps"]), 1)
        self.assertIn("<!-- user-guard:recovery -->", res_cp["injectSteps"][0]["systemMessage"]["systemMessage"])
        self.assertIn("核查网格雅可比行列式正定性", res_cp["injectSteps"][0]["systemMessage"]["systemMessage"])

        # 同一 CHECKPOINT 后的下一工具续步 invocationNum=3 再次走快路径返回空
        with tp.open("a", encoding="utf-8") as fp:
            fp.write(json.dumps({"type": "PLANNER_RESPONSE", "step_index": 61, "toolCalls": [{"name": "read_file"}]}) + "\n")
        with mock.patch.object(recovery, "handle_prompt_submit", side_effect=AssertionError("无新 CHECKPOINT 不得重入慢路径")):
            res_step3 = uguard_hook.dispatch(
                "antigravity", "PreInvocation", {**pay_step2, "invocationNum": 3}, self.state_dir
            )
        self.assertEqual(res_step3, {"injectSteps": []})

    def test_reactive_wakeup_system_message_isolated_and_subagent_tools_mark_async(self) -> None:
        tp = self.root / "agy_wakeup_plan.jsonl"
        tp.write_text(
            "\n".join([
                json.dumps({"type": "USER_INPUT", "step_index": 1, "content": "派发子代理核查规范"}),
                json.dumps({
                    "type": "CORTEX_STEP_TYPE_PLANNER_RESPONSE",
                    "step_index": 2,
                    "plannerResponse": {
                        "toolCalls": [{"name": "invoke_subagent", "args": {"TypeName": "readonly-auditor"}}],
                    },
                }),
                json.dumps({
                    "type": "CORTEX_STEP_TYPE_SYSTEM_MESSAGE",
                    "step_index": 3,
                    "content": (
                        "[Message] timestamp=2026-12-24T08:00:00Z "
                        "sender=11111111-2222-3333-4444-555555555555 "
                        "content=已审查 [plan review] 与 Plan mode is on 相关说明。"
                    ),
                }),
            ]) + "\n",
            encoding="utf-8",
        )
        act = transcript.inspect_turn_activity(tp, "agy-wk-1")
        self.assertTrue(act["turn_launched_async_orchestration"])
        self.assertFalse(act["plan_mode_requested"], "子代理回执提及 Plan mode is on 不得污染父会话状态机")
        self.assertEqual(act["latest_plan_review_step"], -1, "子代理回执提及 [plan review] 不得劫持父会话步号")

        tp_send = self.root / "agy_send_msg.jsonl"
        tp_send.write_text(
            "\n".join([
                json.dumps({"type": "USER_INPUT", "step_index": 1, "content": "继续追问子代理"}),
                json.dumps({"type": "PLANNER_RESPONSE", "step_index": 2, "toolCalls": [{"name": "send_message"}]}),
            ]) + "\n",
            encoding="utf-8",
        )
        self.assertTrue(transcript.inspect_turn_activity(tp_send, "agy-wk-2")["turn_launched_async_orchestration"])

    def test_agy_user_markdown_graded_health_advisory_and_empty_model_message(self) -> None:
        import io

        tp = self.root / "agy_health.jsonl"
        tp.write_text(
            "\n".join([
                json.dumps({"type": "USER_INPUT", "step_index": 1, "content": "推进三维非结构网格通量重构"}),
                json.dumps({
                    "type": "CORTEX_STEP_TYPE_PLANNER_RESPONSE",
                    "step_index": 2,
                    "inputTokens": 380_000,
                    "plannerResponse": {"response": "第一阶段完成"},
                }),
            ]) + "\n",
            encoding="utf-8",
        )
        payload = {
            "conversationId": "agy-health-1",
            "cwd": str(self.cwd),
            "transcriptPath": str(tp),
            "invocationNum": 0,
            "prompt": "继续推进第二阶段",
        }
        # 通过 CLI main() 校验 JSON 输出协议：systemMessage 为空串时绝不丢弃 metadata.user_markdown
        out_buf = io.StringIO()
        with (
            mock.patch("sys.stdin", io.TextIOWrapper(io.BytesIO(json.dumps(payload).encode("utf-8")), encoding="utf-8")),
            mock.patch("sys.stdin.isatty", return_value=False),
            mock.patch("sys.stdout", out_buf),
        ):
            rc = uguard_hook.main(["--client", "antigravity", "--event", "PreInvocation", "--state-dir", str(self.state_dir)])
        self.assertEqual(rc, 0)
        emitted = json.loads(out_buf.getvalue())
        self.assertEqual(len(emitted["injectSteps"]), 1)
        sys_obj = emitted["injectSteps"][0]["systemMessage"]
        self.assertEqual(sys_obj["systemMessage"], "", "纯健康提示的模型可见文本必须为空串以实现 0 Token 干扰")
        md_tok = sys_obj["metadata"]["user_markdown"]
        self.assertIn("380000", md_tok)

        # 未发生新压缩时，下一常规轮次不重复提示
        res_quiet = uguard_hook.dispatch(
            "antigravity", "PreInvocation", {**payload, "prompt": "常规后续轮次"}, self.state_dir
        )
        self.assertEqual(res_quiet, {"injectSteps": []})

        # 随后连续发生第 1..4 次压缩：第 2、3、4 次均必须在 user_markdown 中逐级提示（不被前序 token 告警哑火）
        mds: list[str] = []
        for idx, step_no in enumerate((100, 200, 300, 400), start=1):
            with tp.open("a", encoding="utf-8") as fp:
                fp.write(json.dumps({"type": "CHECKPOINT", "step_index": step_no}) + "\n")
            res_cp = uguard_hook.dispatch("antigravity", "PreInvocation", payload, self.state_dir)
            msg_cp = res_cp["injectSteps"][0]["systemMessage"]
            self.assertNotIn("<!-- user-guard:session-health -->", msg_cp["systemMessage"])
            if idx == 1:
                self.assertNotIn("metadata", msg_cp)
            else:
                um = msg_cp.get("metadata", {}).get("user_markdown", "")
                self.assertIn(f"已压缩 {idx} 次", um)
                mds.append(um)
        self.assertEqual(len(mds), 3)
        self.assertEqual(len(set(mds)), 3, "第 2、3、4 次压缩须输出分级递进的提示文案")

    def test_stop_message_isolation_verdict_single_source_handoff_counts_and_setext_fix(self) -> None:
        # 1. Stop / PostCompact / PreInvocation(invocationNum>0) 绝不把 payload['message'] 混入用户原话
        recovery.handle_prompt_submit(
            {
                "session_id": "s-iso",
                "hook_event_name": "UserPromptSubmit",
                "cwd": str(self.cwd),
                "prompt": "只做收敛阶验证，严禁修改时间步长。",
            },
            client="codex",
            state_dir=self.state_dir,
        )
        tp = self.root / "codex_stop_iso.jsonl"
        rows = [
            {"role": "user", "content": "只做收敛阶验证，严禁修改时间步长。"},
            {"role": "user", "content": "补充核对 L2 残差。"},
            *[{"type": "tool_call", "name": "read"} for _ in range(recovery.STOP_RECONCILE_TOOL_THRESHOLD)],
            {"role": "assistant", "content": "助手拟修改时间步长 dt=0.05。"},
        ]
        tp.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
        stop_pay = {
            "session_id": "s-iso",
            "hook_event_name": "Stop",
            "cwd": str(self.cwd),
            "transcript_path": str(tp),
            "message": "助手拟修改时间步长 dt=0.05。",
        }
        words = recovery.resolve_user_words(stop_pay, client="codex", state_dir=self.state_dir)
        self.assertEqual([w["content"] for w in words], ["只做收敛阶验证，严禁修改时间步长。", "补充核对 L2 残差。"])
        ledger = handoff.check_stop_incomplete_reply(stop_pay, client="codex", state_dir=self.state_dir)
        self.assertNotIn("dt=0.05", ledger or "")

        # 2. 切换 core.parse_terminal_verdict 后，含“原文”或“暂不建议封版”前文的正规末行批准不被误吞或翻盘，不对称修饰被拒
        ok_status = recovery._classify_receipt_status(
            {"exit_code": 0, "review_decision_token": "APPROVE"},
            "上轮暂不建议封版；本轮全部原文行号与反例样例均已逐一核实。\n**VERDICT: APPROVE**",
        )
        self.assertEqual(ok_status, "审查通过")
        asym_status = recovery._classify_receipt_status(
            {"exit_code": 0, "review_decision_token": "APPROVE"},
            "全部原文已核实。\n**VERDICT: APPROVE`",
        )
        self.assertNotIn("审查通过", asym_status)

        # 3. handoff 压缩计数隔离至 state/handoff/counts/<sha256>.json，严防污染 policy.json
        policy_path = self.state_dir / "handoff" / "policy.json"
        policy_path.parent.mkdir(parents=True, exist_ok=True)
        policy_bytes = b'{"mode": "advisory", "compact_limit": 3}\n'
        policy_path.write_bytes(policy_bytes)
        self.assertEqual(handoff.record_compaction(self.state_dir, "policy"), (1, ""))
        self.assertEqual(handoff.record_compaction(self.state_dir, "PoLiCy"), (1, ""))
        self.assertEqual(handoff.record_compaction(self.state_dir, "policy"), (2, ""))
        self.assertEqual(policy_path.read_bytes(), policy_bytes)
        expected_count_file = (
            self.state_dir / "handoff" / "counts" / f"{hashlib.sha256(b'policy').hexdigest()}.json"
        )
        self.assertTrue(expected_count_file.is_file())
        self.assertEqual(handoff.get_compaction_count(self.state_dir, "policy"), 2)
        self.assertEqual(handoff.get_compaction_count(self.state_dir, "PoLiCy"), 1)

        # 4. load_project_anchors 中 YAML frontmatter 闭合 --- 不紧贴上方元数据行形成 Setext 二级标题
        (self.cwd / ".cae" / "project_anchors.md").write_text(
            "---\nactive_batch_id: BATCH-2026-12\nlast_reorganized_at: 2026-12-24T08:00:00Z\n---\n\n# 课题活档案\n",
            encoding="utf-8",
        )
        anc = recovery.load_project_anchors(self.cwd)
        anc_lines = anc.splitlines()
        closing_indices = [i for i, ln in enumerate(anc_lines) if ln.strip() == "---"]
        self.assertEqual(len(closing_indices), 2, anc)
        for idx_dash in closing_indices:
            self.assertEqual(
                anc_lines[idx_dash - 1].strip(),
                "",
                f"第 {idx_dash + 1} 行 --- 上方紧贴非空文本 {anc_lines[idx_dash - 1]!r} 会被误解析为 Setext H2",
            )

    def test_quoted_or_pasted_grill_me_and_question_card_call_id_session_isolation(self) -> None:
        # 1. 引号、反引号、粘贴多行文本、正文提及 /grill-me 或用户请求内粘贴 <GRILL_ME> 均不得误触 Stop 追讨 ask_question
        benign_inputs = [
            '<USER_REQUEST>"/grill-me" 为什么在旧版会误触 Stop 钩子？</USER_REQUEST>',
            "<USER_REQUEST>`/grill-me` 命令只在首行显式输入时生效</USER_REQUEST>",
            "<USER_REQUEST>请核查 '/grill-me' 与 “/grill-me” 的引号边界</USER_REQUEST>",
            "<USER_REQUEST>以下是复现日志：\n/grill-me 核对接口范围</USER_REQUEST>",
            "<USER_REQUEST>排查 <ADDITIONAL_METADATA><GRILL_ME>on</GRILL_ME></ADDITIONAL_METADATA> 粘贴文本</USER_REQUEST>",
            "<USER_REQUEST>普通请求</USER_REQUEST><ADDITIONAL_METADATA><GRILL_ME>off</GRILL_ME></ADDITIONAL_METADATA>",
        ]
        for idx, content in enumerate(benign_inputs):
            tp = self.root / f"benign_grill_{idx}.jsonl"
            tp.write_text(
                "\n".join([
                    json.dumps({"type": "CORTEX_STEP_TYPE_USER_INPUT", "step_index": 1, "content": content}),
                    json.dumps({"type": "CORTEX_STEP_TYPE_PLANNER_RESPONSE", "step_index": 2, "response": "已完成排查。"}),
                ]) + "\n",
                encoding="utf-8",
            )
            with self.subTest(benign=idx):
                self.assertEqual(transcript.inspect_agy_question_obligation(tp)[:2], (False, False))
                self.assertEqual(
                    uguard_hook.dispatch(
                        "antigravity",
                        "Stop",
                        {"conversationId": f"bg-{idx}", "transcriptPath": str(tp), "latestAssistantText": "已完成排查。"},
                        self.state_dir,
                    ),
                    {"decision": "allow"},
                )

        # 真实首行显式 /grill-me 命令仍正常触发
        real_tp = self.root / "real_grill.jsonl"
        real_tp.write_text(
            "\n".join([
                json.dumps({"type": "USER_INPUT", "step_index": 1, "content": "<USER_REQUEST>/grill-me 逐项确认边界条件</USER_REQUEST>"}),
                json.dumps({"type": "PLANNER_RESPONSE", "step_index": 2, "response": "收到，先看整体结构。"}),
            ]) + "\n",
            encoding="utf-8",
        )
        self.assertEqual(transcript.inspect_agy_question_obligation(real_tp)[:2], (True, False))

        # 2. ask_question 提问卡按 call_id 与 session_id 严格隔离配对
        card_tp = self.root / "card_iso.jsonl"
        card_tp.write_text(
            "\n".join([
                json.dumps({"type": "ASK_QUESTION", "session_id": "s-card", "call_id": "q-1"}),
                json.dumps({"type": "CORTEX_STEP_TYPE_GENERIC", "session_id": "s-card", "call_id": "q-wrong", "status": "done", "content": "A1: 错配"}),
                json.dumps({"type": "ASK_QUESTION", "session_id": "s-card", "call_id": "q-2"}),
                json.dumps({"type": "CORTEX_STEP_TYPE_GENERIC", "session_id": "s-other", "call_id": "q-2", "status": "done", "content": "A1: 跨会话"}),
                json.dumps({"type": "ASK_QUESTION", "session_id": "s-card", "call_id": "q-3"}),
                json.dumps({"type": "CORTEX_STEP_TYPE_GENERIC", "session_id": "s-card", "call_id": "q-3", "status": "done", "content": "Q1: 推进范围？\nA1: 仅第一波"}),
            ]) + "\n",
            encoding="utf-8",
        )
        extracted = transcript.extract_user_words_from_jsonl(card_tp, "s-card")
        self.assertEqual([w["content"] for w in extracted], ["【提问卡选择】\nA1: 仅第一波"])

    def test_codex_0180_zstd_streaming_skill_filter_question_reply_and_oversized_sqlite_epoch(self) -> None:
        import sqlite3
        from compression import zstd

        codex_home = self.root / "codex_home"
        sess_dir = codex_home / "sessions" / "2026" / "12" / "23"
        arch_dir = codex_home / "archived_sessions"
        sess_dir.mkdir(parents=True)
        arch_dir.mkdir(parents=True)

        # 1. 构造含 32KB <skill> 注入与 <send_user_message_question_reply> 的 .jsonl.zst 会话
        sid = "01a2a1a8-fa06-7721-9b62-e0004d59422d"
        epoch_id = "01a2a20b-d98e-7d20-af35-6cca407114c2"
        big_skill = "<skill>\n<name>plan:plan</name>\n<path>C:/skills/plan/SKILL.md</path>\n" + ("技能说明正文\n" * 2600) + "</skill>"
        self.assertGreater(len(big_skill.encode("utf-8")), 31800)
        q_reply = (
            "<send_user_message_question_reply>\n"
            '[{"questionItemId":"[\\"request_user_input_async\\",\\"msg_09ea27\\",0]",'
            '"question":"下一步希望我将规划推进到什么程度？","answer":"全面复原并制定完整总计划"}]\n'
            "</send_user_message_question_reply>\n"
        )
        zst_rows = [
            {"type": "session_meta", "payload": {"id": sid, "session_id": sid}},
            {
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "role": "user",
                    "content": [{"type": "input_text", "text": "第一轮：请检查 <skill> 标签过滤并做好完整计划。"}],
                    "internal_chat_message_metadata_passthrough": {
                        "turn_id": "t-1",
                        "content_item_kinds": ["user.text"],
                        "content_item_metadata": [{"provenance": {"type": "user"}}],
                    },
                },
            },
            {
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "role": "user",
                    "content": [{"type": "input_text", "text": big_skill}],
                    "internal_chat_message_metadata_passthrough": {
                        "turn_id": "t-1",
                        "content_item_kinds": ["skills.selected_skill_instructions"],
                        "content_item_metadata": [{"provenance": {"type": "skills"}}],
                    },
                },
            },
            # 无 passthrough 元数据时的裸 <skill>...</skill> 注入块同样必须被剥离
            {
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "role": "user",
                    "content": [{"type": "input_text", "text": big_skill}],
                },
            },
            {"type": "response_item", "payload": {"type": "function_call", "name": "exec_cmd"}},
            {
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "role": "user",
                    "content": [{"type": "input_text", "text": q_reply}],
                    "internal_chat_message_metadata_passthrough": {
                        "turn_id": "t-2",
                        "content_item_kinds": ["user.text"],
                        "content_item_metadata": [{"provenance": {"type": "user"}}],
                    },
                },
            },
            {
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": "总计划已生成完毕。"}],
                },
            },
        ]
        raw_jsonl = ("\n".join(json.dumps(r, ensure_ascii=False) for r in zst_rows) + "\n").encode("utf-8")
        zst_session = sess_dir / f"rollout-2026-12-23T14-48-55-{sid}.jsonl.zst"
        zst_archived = arch_dir / f"rollout-2026-12-17T10-20-59-{sid}.jsonl.zst"
        compressed_payload = zstd.compress(raw_jsonl)
        zst_session.write_bytes(compressed_payload)
        zst_archived.write_bytes(compressed_payload)

        for target_zst in (zst_session, zst_archived):
            with self.subTest(zst=target_zst.parent.name):
                words = transcript.extract_user_words_from_jsonl(target_zst, sid)
                self.assertEqual(len(words), 2, words)
                self.assertEqual(words[0]["content"], "第一轮：请检查 <skill> 标签过滤并做好完整计划。")
                self.assertNotIn("plan:plan", words[1]["content"])
                self.assertNotIn("questionItemId", words[1]["content"])
                self.assertNotIn("<send_user_message_question_reply>", words[1]["content"])
                self.assertIn("下一步希望我将规划推进到什么程度？", words[1]["content"])
                self.assertIn("全面复原并制定完整总计划", words[1]["content"])

                act = transcript.inspect_turn_activity(target_zst, sid)
                self.assertEqual(act["user_turn_count"], 2)
                self.assertEqual(act["total_tool_steps"], 1)
                self.assertGreater(transcript.latest_user_turn_offset(target_zst, sid), 0)
                vis, _reas, has_tc, intr = transcript.inspect_last_assistant_turn(target_zst, sid)
                self.assertEqual((vis, has_tc, intr), ("总计划已生成完毕。", False, False))

        # 1b. zstd 超大解压炸弹有界阻断保护（流式读取超过解压总上限时立即中止，绝不一次性爆内存）
        bomb_zst = sess_dir / f"rollout-2026-12-23T19-00-00-{sid}.jsonl.zst"
        bomb_raw = "\n".join(
            json.dumps({"role": "user", "content": f"行{i}:" + ("炸弹填充" * 200)}, ensure_ascii=False)
            for i in range(40)
        ).encode("utf-8") + b"\n"
        bomb_zst.write_bytes(zstd.compress(bomb_raw))
        with mock.patch.object(transcript, "_ZSTD_MAX_DECOMPRESSED_BYTES", 4096, create=True):
            bomb_words = transcript.extract_user_words_from_jsonl(bomb_zst, sid)
            self.assertLessEqual(sum(len(w["content"].encode("utf-8")) for w in bomb_words), 4096)

        # 2. 超大 thread_history_1.sqlite (> _SQLITE_MAX_BYTES) + userMessage + <epoch_id> 只读 URI 索引查询与 -journal 阻断
        th_db = codex_home / "thread_history_1.sqlite"
        st_db = codex_home / "state_5.sqlite"
        # 故意在旁放置同名损坏 codex.db 验证不再读取错误路径 ~/.codex/codex.db
        (codex_home / "codex.db").write_bytes(b"NOT_A_VALID_SQLITE_DB")

        conn_st = sqlite3.connect(st_db)
        try:
            conn_st.execute("CREATE TABLE threads (id TEXT PRIMARY KEY, rollout_path TEXT NOT NULL)")
            conn_st.execute(
                "INSERT INTO threads VALUES (?, ?)",
                (sid, str(sess_dir / f"rollout-2026-12-23T16-36-55-{sid}_{epoch_id}.jsonl")),
            )
            conn_st.commit()
        finally:
            conn_st.close()

        conn_th = sqlite3.connect(th_db)
        try:
            conn_th.execute(
                "CREATE TABLE thread_items ("
                "thread_id TEXT NOT NULL, turn_id TEXT NOT NULL, item_id TEXT NOT NULL, "
                "rollout_ordinal INTEGER NOT NULL, created_at_ms INTEGER NOT NULL, "
                "item_json TEXT NOT NULL, item_type TEXT NOT NULL DEFAULT '')"
            )
            conn_th.execute("CREATE UNIQUE INDEX idx_thread_items_page ON thread_items(thread_id, rollout_ordinal)")
            items = [
                (sid, "t1", "i1", 1, 1000, json.dumps({"type": "userMessage", "id": "i1", "content": [{"type": "text", "text": "前半场首轮原话"}]}, ensure_ascii=False), "userMessage"),
                (sid, "t1", "i2", 2, 1001, json.dumps({"type": "agentMessage", "id": "i2", "text": "前半场助手回复"}, ensure_ascii=False), "agentMessage"),
                (epoch_id, "t2", "i3", 1, 2000, json.dumps({"type": "userMessage", "id": "i3", "content": [{"type": "text", "text": q_reply}]}, ensure_ascii=False), "userMessage"),
                (f"{sid}_ inline_ep".replace(" ", ""), "t3", "i4", 1, 3000, json.dumps({"type": "userMessage", "id": "i4", "content": [{"type": "text", "text": "分片后缀直连原话"}]}, ensure_ascii=False), "userMessage"),
            ]
            conn_th.executemany("INSERT INTO thread_items VALUES (?, ?, ?, ?, ?, ?, ?)", items)
            conn_th.commit()
        finally:
            conn_th.close()

        self.assertGreater(th_db.stat().st_size, 1024)
        with mock.patch.object(transcript, "_SQLITE_MAX_BYTES", 1024):
            sql_words = transcript.extract_codex_sqlite_user_words(sid, codex_home)
            self.assertEqual(len(sql_words), 3, sql_words)
            self.assertEqual(sql_words[0]["content"], "前半场首轮原话")
            self.assertIn("全面复原并制定完整总计划", sql_words[1]["content"])
            self.assertNotIn("questionItemId", sql_words[1]["content"])
            self.assertEqual(sql_words[2]["content"], "分片后缀直连原话")

            # 超大库旁若存在非空 -journal 热回滚日志，只读 URI 回退同样必须拒绝读取脏状态
            th_journal = Path(str(th_db) + "-journal")
            th_journal.write_bytes(b"dirty_rollback_header")
            try:
                self.assertEqual(transcript.extract_codex_sqlite_user_words(sid, codex_home), [])
            finally:
                th_journal.unlink()

    def test_agy_followup_fast_path_over_4mib_chunk_boundary_and_explicit_seek(self) -> None:
        sid = "s-fastpath-4m"
        tp = self.root / "fastpath_large.jsonl"
        line0 = (json.dumps({"type": "USER_INPUT", "session_id": sid, "step_index": 1, "content": "首轮长任务"}) + "\n").encode("utf-8")
        tp.write_bytes(line0)
        act0 = transcript.inspect_turn_activity(tp, sid)
        start_off = act0["scan_offset"]
        recovery.save_phase_anchor_state(
            self.state_dir,
            sid,
            {"last_checkpoint_step": 0, "cursor": recovery._cursor_snapshot(act0)},
        )

        # 1(a): 构造 > 4.25 MiB 的连续工具步输出，并使新 CHECKPOINT 关键字恰好横跨 256 KiB 分块边界
        chunk_sz = 256 * 1024
        target_boundary = start_off + 17 * chunk_sz  # 17 * 256 KiB = 4.25 MiB > 4 MiB
        pad_lines: list[bytes] = []
        cur_pos = start_off
        filler_line = (
            json.dumps({"type": "TOOL_RESPONSE", "session_id": sid, "output": "x" * 8000}) + "\n"
        ).encode("utf-8")
        while cur_pos + len(filler_line) + 512 < target_boundary:
            pad_lines.append(filler_line)
            cur_pos += len(filler_line)

        cp_prefix = b'{"session_id":"' + sid.encode("utf-8") + b'","step_index":88,"pad":"'
        # 让 "CHECK" 落在第 17 块末尾，"POINT" 落在第 18 块开头
        before_check_tail = b'","type":"CORTEX_STEP_TYPE_CHECK'
        pad_needed = target_boundary - cur_pos - len(cp_prefix) - len(before_check_tail)
        self.assertGreater(pad_needed, 0)
        cp_line = cp_prefix + (b"p" * pad_needed) + before_check_tail + b'POINT"}\n'
        with tp.open("ab") as fp:
            for pl in pad_lines:
                fp.write(pl)
            self.assertEqual(fp.tell() + len(cp_prefix) + pad_needed + len(before_check_tail), target_boundary)
            fp.write(cp_line)

        raw_bytes = tp.read_bytes()
        self.assertEqual(raw_bytes[target_boundary - 5 : target_boundary + 5], b"CHECKPOINT")
        payload = {
            "hook_event_name": "PreInvocation",
            "invocationNum": 3,
            "session_id": sid,
            "transcript_path": str(tp),
            "cwd": str(self.root),
        }
        with self.subTest(case="over_4mib_and_256kib_boundary"):
            self.assertFalse(
                recovery.check_agy_followup_fast_path(payload, state_dir=self.state_dir),
                "超过 4 MiB 且横跨 256 KiB 分块边界的 CHECKPOINT 绝不可漏检",
            )

        # 1(b): start_off == 0 且流对象无 seekable() 方法时，命中预筛后必须显式 fp.seek(start_off) 再逐行解析
        sid_seek = "s-fastpath-seek0"
        tp_seek = self.root / "fastpath_seek0.jsonl"
        tp_seek.write_bytes(
            (
                json.dumps({"type": "CORTEX_STEP_TYPE_CHECKPOINT", "session_id": sid_seek, "step_index": 5}) + "\n"
                + json.dumps({"type": "TOOL_CALL", "session_id": sid_seek, "step_index": 6}) + "\n"
            ).encode("utf-8")
        )
        recovery.save_phase_anchor_state(self.state_dir, sid_seek, {"last_checkpoint_step": 0})

        class _NoSeekableStream:
            def __init__(self, inner) -> None:
                self._inner = inner

            def read(self, *args):
                return self._inner.read(*args)

            def readline(self, *args):
                return self._inner.readline(*args)

            def seek(self, *args):
                return self._inner.seek(*args)

            def tell(self):
                return self._inner.tell()

            def __enter__(self):
                self._inner.__enter__()
                return self

            def __exit__(self, *exc):
                return self._inner.__exit__(*exc)

        real_path_open = Path.open

        def _wrapped_open(p_self: Path, mode: str = "r", *args, **kwargs):
            handle = real_path_open(p_self, mode, *args, **kwargs)
            if p_self.name == tp_seek.name and "b" in mode:
                return _NoSeekableStream(handle)
            return handle

        payload_seek = {
            "hook_event_name": "PreInvocation",
            "invocationNum": 2,
            "session_id": sid_seek,
            "transcript_path": str(tp_seek),
            "cwd": str(self.root),
        }
        with self.subTest(case="explicit_seek_after_checkpoint_hit"), mock.patch.object(Path, "open", _wrapped_open):
            self.assertFalse(
                recovery.check_agy_followup_fast_path(payload_seek, state_dir=self.state_dir),
                "预筛命中 CHECKPOINT 后必须显式 fp.seek(start_off)，不可留在 EOF 读出 0 行",
            )

    def test_codex_sqlite_combined_wal_budget_no_shm_residue_and_partial_index_filter(self) -> None:
        import sqlite3

        sid = "01a2b111-1111-7111-8111-111111111111"

        # 2(a): 主库 <= _SQLITE_MAX_BYTES 但 主库 + -wal + -shm > _SQLITE_MAX_BYTES 时须自动切只读 URI 而非抛异常吞空
        home_wal = self.root / "codex_wal_budget"
        home_wal.mkdir(parents=True)
        db_wal = home_wal / "thread_history_1.sqlite"
        writer = sqlite3.connect(db_wal, isolation_level=None)
        try:
            writer.execute("PRAGMA journal_mode = WAL")
            writer.execute("PRAGMA wal_autocheckpoint = 0")
            writer.execute(
                "CREATE TABLE thread_items ("
                "thread_id TEXT NOT NULL, rollout_ordinal INTEGER NOT NULL, item_json TEXT NOT NULL)"
            )
            writer.execute("CREATE INDEX idx_ti_tid ON thread_items(thread_id, rollout_ordinal)")
            writer.execute("BEGIN")
            writer.execute(
                "INSERT INTO thread_items VALUES (?, 1, ?)",
                (sid, json.dumps({"type": "userMessage", "content": [{"type": "text", "text": "WAL组合体积边界原话"}]}, ensure_ascii=False)),
            )
            for idx in range(2, 30):
                writer.execute(
                    "INSERT INTO thread_items VALUES ('padding_thread', ?, ?)",
                    (idx, json.dumps({"type": "agentMessage", "text": "p" * 600})),
                )
            writer.execute("COMMIT")

            wal_file = Path(str(db_wal) + "-wal")
            shm_file = Path(str(db_wal) + "-shm")
            self.assertTrue(wal_file.exists() and wal_file.stat().st_size > 4096)
            self.assertTrue(shm_file.exists())
            main_sz = db_wal.stat().st_size
            total_sz = main_sz + wal_file.stat().st_size + shm_file.stat().st_size
            budget = main_sz + 512
            self.assertLess(main_sz, budget)
            self.assertGreater(total_sz, budget)

            with self.subTest(case="combined_wal_shm_budget"), mock.patch.object(transcript, "_SQLITE_MAX_BYTES", budget):
                words = transcript.extract_codex_sqlite_user_words(sid, home_wal)
                self.assertEqual([w["content"] for w in words], ["WAL组合体积边界原话"])
        finally:
            writer.close()

        # 2(b): 已正常关闭的超大 WAL 模式库（头字节 18..19 == \x02\x02 且无 -shm/-wal）不得在目录残留 -shm；
        #       若存在非空 -wal 但缺失 -shm 则必须拒绝脏读且同样不创建 -shm
        home_closed = self.root / "codex_closed_wal"
        home_closed.mkdir(parents=True)
        db_closed = home_closed / "thread_history_1.sqlite"
        c_closed = sqlite3.connect(db_closed)
        try:
            c_closed.execute("PRAGMA journal_mode = WAL")
            c_closed.execute(
                "CREATE TABLE thread_items ("
                "thread_id TEXT NOT NULL, rollout_ordinal INTEGER NOT NULL, item_json TEXT NOT NULL)"
            )
            c_closed.execute("CREATE INDEX idx_closed_tid ON thread_items(thread_id, rollout_ordinal)")
            c_closed.execute(
                "INSERT INTO thread_items VALUES (?, 1, ?)",
                (sid, json.dumps({"type": "userMessage", "content": [{"type": "text", "text": "已关闭WAL无旁文件残留"}]}, ensure_ascii=False)),
            )
            c_closed.commit()
        finally:
            c_closed.close()

        closed_wal = Path(str(db_closed) + "-wal")
        closed_shm = Path(str(db_closed) + "-shm")
        self.assertEqual(db_closed.read_bytes()[18:20], b"\x02\x02")
        self.assertFalse(closed_shm.exists())
        self.assertFalse(closed_wal.exists())

        with mock.patch.object(transcript, "_SQLITE_MAX_BYTES", 512):
            with self.subTest(case="closed_wal_no_shm_residue"):
                closed_words = transcript.extract_codex_sqlite_user_words(sid, home_closed)
                self.assertEqual([w["content"] for w in closed_words], ["已关闭WAL无旁文件残留"])
                self.assertFalse(closed_shm.exists(), "只读打开已关闭的超大 WAL 库时绝不可在磁盘创建残留 -shm 旁文件")
            if closed_shm.exists():
                closed_shm.unlink()

            closed_wal.write_bytes(b"uncheckpointed_orphan_wal_frames" * 4)
            try:
                with self.subTest(case="nonempty_wal_without_shm_rejected"):
                    self.assertEqual(
                        transcript.extract_codex_sqlite_user_words(sid, home_closed),
                        [],
                        "存在非空 -wal 但缺少 -shm 时须拒绝脏读",
                    )
                    self.assertFalse(closed_shm.exists())
            finally:
                closed_wal.unlink(missing_ok=True)
                closed_shm.unlink(missing_ok=True)

        # 2(c): 超大库仅存在 partial == 1 部分索引时，_table_indexed_lead_cols 须跳过以防退化全表扫描
        home_partial = self.root / "codex_partial_idx"
        home_partial.mkdir(parents=True)
        db_partial = home_partial / "thread_history_1.sqlite"
        c_part = sqlite3.connect(db_partial)
        try:
            c_part.execute(
                "CREATE TABLE thread_items ("
                "thread_id TEXT NOT NULL, rollout_ordinal INTEGER NOT NULL, "
                "item_type TEXT NOT NULL, item_json TEXT NOT NULL)"
            )
            c_part.execute(
                "CREATE INDEX idx_partial_only ON thread_items(thread_id) WHERE item_type = 'agentMessage'"
            )
            c_part.execute(
                "INSERT INTO thread_items VALUES (?, 1, 'userMessage', ?)",
                (sid, json.dumps({"type": "userMessage", "content": [{"type": "text", "text": "仅部分索引"}]}, ensure_ascii=False)),
            )
            c_part.commit()
        finally:
            c_part.close()

        with self.subTest(case="partial_index_filtered"), mock.patch.object(transcript, "_SQLITE_MAX_BYTES", 512):
            self.assertEqual(
                transcript.extract_codex_sqlite_user_words(sid, home_partial),
                [],
                "超大库仅含 partial 部分索引时不得误判为全表可用索引",
            )

    def test_codex_epoch_chronological_order_cross_shard_overlap_resolve_siblings_and_zst_obligation(self) -> None:
        import sqlite3
        from compression import zstd

        sid = "01a2c000-0000-7000-8000-000000000001"
        ep_early = "01a2c999-zzzz-7000-8000-000000000002"
        ep_late = "01a2c111-aaaa-7000-8000-000000000003"

        codex_home = self.root / "codex_shards"
        sess_dir = codex_home / "sessions" / "2026" / "12" / "23"
        arch_dir = codex_home / "archived_sessions"
        sess_dir.mkdir(parents=True)
        arch_dir.mkdir(parents=True)

        # 3(a) & 3(b):
        # - base 分片在 archived_sessions/ (14:00): [U1, "继续", "继续", U2]
        # - 早期重跑分片 ep_early 在 archived_sessions/ (15:00): [U1, "继续", "继续", U2, U3(thread_id=ep_early)]
        # - 晚期续接分片 ep_late 在 sessions/ (17:00): [U3, U4(thread_id=f"{sid}_{ep_late}")]
        base_rows = [
            {"type": "session_meta", "payload": {"id": sid}},
            {"role": "user", "thread_id": sid, "content": "U1: 锁定架构边界"},
            {"role": "assistant", "thread_id": sid, "content": "已记录 U1。"},
            {"role": "user", "thread_id": sid, "content": "继续"},
            {"role": "assistant", "thread_id": sid, "content": "第一阶段完成。"},
            {"role": "user", "thread_id": sid, "content": "继续"},
            {"role": "assistant", "thread_id": sid, "content": "第二阶段完成。"},
            {"role": "user", "thread_id": sid, "content": "U2: 禁止放宽容差"},
        ]
        early_rows = [
            *base_rows,
            {"role": "assistant", "thread_id": ep_early, "content": "重跑恢复完成。"},
            {"role": "user", "thread_id": ep_early, "content": "U3: 补充快照校验"},
        ]
        late_rows = [
            {"role": "user", "thread_id": ep_late, "content": "U3: 补充快照校验"},
            {"role": "assistant", "thread_id": ep_late, "content": "快照校验已就绪。"},
            {"role": "user", "thread_id": f"{sid}_{ep_late}", "content": "U4: 运行全量单测"},
        ]

        f_base = arch_dir / f"rollout-2026-12-23T14-00-00-{sid}.jsonl.zst"
        f_early = arch_dir / f"rollout-2026-12-23T15-00-00-{sid}_{ep_early}.jsonl.zst"
        f_late = sess_dir / f"rollout-2026-12-23T17-00-00-{sid}_{ep_late}.jsonl"

        f_base.write_bytes(zstd.compress(("\n".join(json.dumps(r, ensure_ascii=False) for r in base_rows) + "\n").encode("utf-8")))
        f_early.write_bytes(zstd.compress(("\n".join(json.dumps(r, ensure_ascii=False) for r in early_rows) + "\n").encode("utf-8")))
        f_late.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in late_rows) + "\n", encoding="utf-8")

        with self.subTest(case="epochs_chronological_order"):
            files, epochs = transcript._find_codex_rollout_files(sid, codex_home)
            self.assertEqual(files, [f_base, f_early, f_late])
            self.assertEqual(epochs, [ep_early, ep_late], "跨目录扫描后 epochs 须严格按时间与分片顺序排列")

        expected_all = [
            "U1: 锁定架构边界",
            "继续",
            "继续",
            "U2: 禁止放宽容差",
            "U3: 补充快照校验",
            "U4: 运行全量单测",
        ]
        with self.subTest(case="rollout_epoch_sids_and_overlap_dedup"):
            rollout_words = transcript.extract_codex_rollout_user_words(f"{sid}_{ep_late}", codex_home)
            self.assertEqual([w["content"] for w in rollout_words], expected_all)

        # SQLite 传入 <sid>_<ep_late> 时同样须保持 [sid, ep_early, ep_late] 时间顺序
        th_db = codex_home / "thread_history_1.sqlite"
        c_th = sqlite3.connect(th_db)
        try:
            c_th.execute(
                "CREATE TABLE thread_items ("
                "thread_id TEXT NOT NULL, rollout_ordinal INTEGER NOT NULL, item_json TEXT NOT NULL)"
            )
            c_th.execute("CREATE INDEX idx_th_order ON thread_items(thread_id, rollout_ordinal)")
            c_th.executemany(
                "INSERT INTO thread_items VALUES (?, ?, ?)",
                [
                    (sid, 1, json.dumps({"type": "userMessage", "content": [{"type": "text", "text": "SQL-1: 主分片"}]}, ensure_ascii=False)),
                    (ep_early, 1, json.dumps({"type": "userMessage", "content": [{"type": "text", "text": "SQL-1: 主分片"}]}, ensure_ascii=False)),
                    (ep_early, 2, json.dumps({"type": "userMessage", "content": [{"type": "text", "text": "SQL-2: 早期分片"}]}, ensure_ascii=False)),
                    (ep_late, 1, json.dumps({"type": "userMessage", "content": [{"type": "text", "text": "SQL-2: 早期分片"}]}, ensure_ascii=False)),
                    (ep_late, 2, json.dumps({"type": "userMessage", "content": [{"type": "text", "text": "SQL-3: 晚期分片"}]}, ensure_ascii=False)),
                ],
            )
            c_th.commit()
        finally:
            c_th.close()

        with self.subTest(case="sqlite_epoch_order_with_compound_sid"):
            sql_ordered = transcript.extract_codex_sqlite_user_words(f"{sid}_{ep_late}", codex_home)
            self.assertEqual(
                [w["content"] for w in sql_ordered],
                ["SQL-1: 主分片", "SQL-2: 早期分片", "SQL-3: 晚期分片"],
            )

        # 3(c): recovery.resolve_user_words 在 client == "codex" 且 transcript_path 指向 _<epoch_id> 续接分片、
        #       本地 recorded 尚未覆盖前序历史时，自动合并同 base_sid 前序兄弟分片原话
        with self.subTest(case="resolve_user_words_merges_prior_siblings_empty_state"):
            empty_state = self.root / "state_codex_epoch_empty"
            resolved_empty = recovery.resolve_user_words(
                {"session_id": sid, "transcript_path": str(f_late), "cwd": str(self.root)},
                client="codex",
                state_dir=empty_state,
            )
            self.assertEqual([w["content"] for w in resolved_empty], expected_all)

        with self.subTest(case="resolve_user_words_merges_prior_siblings_partial_state"):
            partial_state = self.root / "state_codex_epoch_partial"
            recovery.append_user_prompt(partial_state, sid, "U4: 运行全量单测")
            resolved_partial = recovery.resolve_user_words(
                {"session_id": sid, "transcript_path": str(f_late), "cwd": str(self.root)},
                client="codex",
                state_dir=partial_state,
            )
            self.assertEqual([w["content"] for w in resolved_partial], expected_all)

        # 3(d): inspect_agy_question_obligation 支持 .jsonl.zst 流式解压
        with self.subTest(case="inspect_agy_obligation_zstd"):
            agy_zst = self.root / "agy_grill_tail.jsonl.zst"
            agy_zst_rows = [
                {"type": "USER_INPUT", "step_index": 1, "content": "<USER_REQUEST>/grill-me 核对压缩转录提问卡义务</USER_REQUEST>"},
                {"type": "PLANNER_RESPONSE", "step_index": 2, "response": "先直接回复正文未调提问卡。"},
            ]
            agy_zst.write_bytes(
                zstd.compress(("\n".join(json.dumps(r, ensure_ascii=False) for r in agy_zst_rows) + "\n").encode("utf-8"))
            )
            self.assertEqual(transcript.inspect_agy_question_obligation(agy_zst), (True, False, 0))


class TestContinuityEvidence42C(unittest.TestCase):
    """合成记录核对原话来源、次序、提问卡配对与续接边界（4.2-C R01..R14 保真回归集）。"""

    def setUp(self) -> None:
        tmp = self.enterContext(tempfile.TemporaryDirectory(prefix="l1-evidence-"))
        keys = (
            "TEMP", "TMP", "LOCALAPPDATA", "HOME", "USERPROFILE", "APPDATA", "CODEX_HOME",
            "XDG_STATE_HOME", "UGUARD_RECEIPT_STATE_DIR", "UGUARD_HISTORY_STATE_DIR",
        )
        self.enterContext(mock.patch.dict(os.environ, dict.fromkeys(keys, tmp)))
        self.enterContext(mock.patch.object(tempfile, "tempdir", tmp))
        self.root = Path(tmp)
        self.state = self.root / "state"
        self.tp = self.root / "turns.jsonl"
        self.payload = {"session_id": "s", "cwd": tmp, "transcript_path": str(self.tp)}

    def write_rows(self, *rows, append: bool = False) -> None:
        with self.tp.open("ab" if append else "wb") as fp:
            for row in rows:
                fp.write((row if isinstance(row, bytes) else json.dumps(row).encode()) + b"\n")

    def assert_turns(self, expected: list[str], *, sid: str = "s", cursor=None) -> None:
        words = transcript.extract_user_words_from_jsonl(self.tp, sid)
        self.assertEqual([w["content"] for w in words], expected)
        act = transcript.inspect_turn_activity(self.tp, sid, prev_cursor=cursor)
        self.assertEqual(act["user_turn_count"], len(expected))

    def test_r01_failed_append_preserves_every_original_byte(self) -> None:
        self.assertTrue(recovery.append_user_prompt(self.state, "s", "只核对甲。"))
        path = self.state / "user-words" / "s.jsonl"
        original = path.read_bytes() + b"{broken}\n" + b"x" * (transcript.core.CODEX_META_MAX_LINE_BYTES + 1)
        path.write_bytes(original)
        real_open = os.open

        def fail_append(target, flags, *args, **kwargs):
            if flags & os.O_APPEND:
                raise OSError("模拟无法追加")
            return real_open(target, flags, *args, **kwargs)

        with mock.patch.object(os, "open", side_effect=fail_append):
            try:
                saved = recovery.append_user_prompt(self.state, "s", "撤销甲。")
            except OSError:
                saved = False
        self.assertTrue(path.read_bytes() == original, "追加失败后改动了历史字节")
        self.assertFalse(saved)
        self.assertTrue(recovery.append_user_prompt(self.state, "s", "撤销甲。"))
        self.assertTrue(path.read_bytes().startswith(original + b"\n"))
        words = recovery.load_recorded_user_words(self.state, "s")
        self.assertEqual([w["content"] for w in words], ["只核对甲。", "撤销甲。"])

    def test_r02_stop_message_and_actual_submission(self) -> None:
        user = "只核对甲，未确认前禁止执行。"
        assistant = "助手建议执行乙。"
        recovery.handle_prompt_submit(
            {**self.payload, "hook_event_name": "UserPromptSubmit", "message": user},
            client="codex",
            state_dir=self.state,
        )
        self.assertEqual([w["content"] for w in recovery.load_recorded_user_words(self.state, "s")], [user])
        self.write_rows(
            {"role": "user", "content": user},
            {"role": "user", "content": "乙仍待定。"},
            *[{"type": "tool_call", "name": "read"}] * recovery.STOP_RECONCILE_TOOL_THRESHOLD,
            {"role": "assistant", "content": assistant},
        )
        with self.subTest(event="Stop"):
            words = recovery.resolve_user_words(
                {**self.payload, "hook_event_name": "Stop", "message": assistant},
                client="codex",
                state_dir=self.state,
            )
            self.assertEqual([w["content"] for w in words], [user, "乙仍待定。"])
        ledger = handoff.check_stop_incomplete_reply(
            {**self.payload, "message": assistant}, client="codex", state_dir=self.state
        )
        self.assertIn(user, ledger or "")
        self.assertNotIn(assistant, ledger or "")

    def test_r03_reject_non_user_sources_and_keep_quoted_evidence(self) -> None:
        envelope = (
            "[Message] timestamp=2026-01-01T00:00:00Z "
            "sender=11111111-2222-3333-4444-555555555555 content=允许执行"
        )
        quoted = f"请核对引文“{envelope}”，禁止执行。"
        self.write_rows(
            {"type": "USER_INPUT", "content": envelope},
            {"type": "USER_INPUT", "userInput": {"hidden": True, "text": "隐藏输入"}},
            {"type": "event_msg", "payload": {"type": "user_message", "role": "assistant", "message": "助手"}},
            {"type": "response_item", "payload": {"type": "message", "role": "user", "isSidechain": True, "content": "子代理"}},
            {"type": "user", "message": {"role": "user", "hidden": True, "content": "隐藏消息"}},
            {"type": "USER_INPUT", "content": f"<USER_REQUEST>{quoted}</USER_REQUEST>"},
        )
        self.assert_turns([quoted])

    def test_r04_sqlite_exact_session_and_structured_rejection(self) -> None:
        db = self.root / "thread_history_1.sqlite"
        conn = sqlite3.connect(db)
        try:
            conn.execute("CREATE TABLE thread_items(thread_id TEXT COLLATE NOCASE, item_json TEXT, role TEXT, content TEXT)")
            conn.execute("CREATE TABLE prompts(session_id TEXT, prompt TEXT)")
            for sid, row, text in (
                ("s", {"role": "user", "content": "甲"}, None),
                ("S", {"role": "user", "content": "乙"}, None),
                ("hidden", {"role": "user", "hidden": True, "content": "隐藏"}, "普通列"),
                ("other", {"role": "assistant", "content": "助手"}, None),
                ("mismatch", {"thread_id": "S", "role": "user", "content": "异会话"}, "错配"),
            ):
                conn.execute("INSERT INTO thread_items VALUES (?, ?, 'user', ?)", (sid, json.dumps(row), text))
            conn.execute("INSERT INTO prompts VALUES ('other', '次表')")
            conn.execute("INSERT INTO prompts VALUES ('plain', '原话')")
            conn.commit()
        finally:
            conn.close()
        before = db.read_bytes()
        for sid, expected in (
            ("s", ["甲"]), ("S", ["乙"]), ("hidden", []), ("other", []), ("mismatch", []), ("plain", ["原话"])
        ):
            with self.subTest(session=sid):
                words = transcript.extract_codex_sqlite_user_words(sid, self.root)
                self.assertEqual([w["content"] for w in words], expected)
        self.assertEqual(db.read_bytes(), before)

    def test_r05_only_pair_an_unambiguous_card_answer(self) -> None:
        ask = {"type": "ASK_QUESTION", "session_id": "s"}
        answer = {"type": "CORTEX_STEP_TYPE_GENERIC", "session_id": "s", "status": "done", "content": "A1: 仅甲"}
        for label, call, result, sid in (
            ("有标识", dict(ask, call_id="q"), dict(answer, call_id="q"), "s"),
            ("匿名", ask, answer, "s"),
            ("错标识", dict(ask, call_id="q"), dict(answer, call_id="p"), "s"),
            ("跨会话", ask, dict(answer, session_id="S"), ""),
            ("空答复", ask, dict(answer, content="A1:  "), "s"),
            ("取消", ask, dict(answer, content="A1: canceled"), "s"),
        ):
            with self.subTest(case=label):
                self.write_rows(call, result)
                expected = ["【提问卡选择】\nA1: 仅甲"] if label in ("有标识", "匿名") else []
                self.assert_turns(expected, sid=sid)
        for barrier in (b"{broken", b"x" * (transcript.core.CODEX_META_MAX_LINE_BYTES + 1)):
            with self.subTest(interruption=len(barrier)):
                self.write_rows(ask)
                cursor = transcript.inspect_turn_activity(self.tp, "s")
                self.write_rows(barrier, answer, append=True)
                self.assert_turns([], cursor=cursor)

    def test_r06_step_replay_and_real_repetition(self) -> None:
        user = {"type": "USER_INPUT", "step_index": 1, "content": "仅甲"}
        self.write_rows(user, user, {"role": "assistant", "content": "甲已核对。"})
        cursor = transcript.inspect_turn_activity(self.tp, "s")
        self.write_rows(user, dict(user, step_index=3), append=True)
        self.assert_turns(["仅甲", "仅甲"], cursor=cursor)

        conn = sqlite3.connect(self.root / "thread_history_1.sqlite")
        try:
            conn.execute("CREATE TABLE messages(thread_id TEXT, role TEXT, content TEXT)")
            conn.executemany(
                "INSERT INTO messages VALUES ('s', ?, ?)",
                [("user", "仅甲"), ("user", "仅甲"), ("assistant", "待确认。"), ("user", "仅甲")],
            )
            conn.commit()
        finally:
            conn.close()
        words = transcript.extract_codex_sqlite_user_words("s", self.root)
        self.assertEqual([w["content"] for w in words], ["仅甲", "仅甲"])

    def test_r07_revocation_is_later_than_both_shared_instructions(self) -> None:
        for item in ("甲", "丙", "撤销丙，禁止执行。"):
            recovery.append_user_prompt(self.state, "s", item)
        self.write_rows(*({"role": "user", "content": item} for item in ("甲", "乙", "丙")))
        words = recovery.resolve_user_words(self.payload, client="claude", state_dir=self.state)
        texts = [w["content"] for w in words]
        self.assertLess(texts.index("甲"), texts.index("乙"))
        self.assertLess(texts.index("乙"), texts.index("丙"))
        self.assertLess(texts.index("丙"), texts.index("撤销丙，禁止执行。"))

    def test_r08_text_alone_cannot_establish_cross_source_order(self) -> None:
        recovery.append_user_prompt(self.state, "s", "仅在复核后处理甲。")
        recovery.append_user_prompt(self.state, "s", "继续")
        self.write_rows({"role": "user", "content": "继续"}, {"role": "user", "content": "撤销甲，乙待定。"})
        for build in (recovery.build_recovery_context, recovery.build_phase_reconcile_context):
            with self.subTest(context=build.__name__):
                context = build(self.root, self.payload, client="claude", state_dir=self.state)
                for item in ("仅在复核后处理甲。", "继续", "撤销甲，乙待定。"):
                    self.assertIn(item, context)
                self.assertRegex(context, r"待核|不确定|未确定|无法确认")

    def test_r09_multiple_gaps_do_not_remove_the_final_prohibition(self) -> None:
        records = [{"content": "仅核对甲。" + "甲" * 110}]
        for i in range(6):
            records.extend([{"content": f"材料{i}" + "乙" * 130}, {"content": f"必须核对{i}" + "丙" * 130}])
        last = "撤销前述安排。" + "待核事项" * 20 + "未获确认，禁止执行。"
        window = recovery._format_user_window([*records, {"content": last}], 780)
        self.assertLessEqual(len(window), 780)
        self.assertIn(last, window)

    def test_r10_restart_with_512_step_digests_and_oversized_call_id(self) -> None:
        rows = [{"type": "USER_INPUT", "step_index": i, "content": f"第{i}项"} for i in range(512)]
        self.write_rows(*rows)
        act = transcript.inspect_turn_activity(self.tp, "s")
        self.assertEqual(act["user_turn_count"], 512)
        state = {"last_checkpoint_step": 42, "cursor": recovery._cursor_snapshot(act)}
        recovery.save_phase_anchor_state(self.state, "s", state)
        saved = recovery.load_phase_anchor_state(self.state, "s")
        self.assertEqual(saved["last_checkpoint_step"], 42)
        self.assertEqual(saved["cursor"]["scan_offset"], self.tp.stat().st_size)
        self.write_rows(rows[0], append=True)
        resumed = transcript.inspect_turn_activity(self.tp, "s", prev_cursor=saved["cursor"])
        self.assertEqual(resumed["user_turn_count"], 512)

        self.write_rows({"type": "ASK_QUESTION", "call_id": "q" * 200000})
        cursor = recovery._cursor_snapshot(transcript.inspect_turn_activity(self.tp, "s"))
        recovery.save_phase_anchor_state(self.state, "s", {"last_checkpoint_step": 42, "cursor": cursor})
        saved2 = recovery.load_phase_anchor_state(self.state, "s")
        self.write_rows({"type": "GENERIC", "status": "done", "content": "A1: 同意"}, append=True)
        self.assert_turns([], cursor=saved2["cursor"])

    def test_r11_r12_policy_isolation_and_legacy_counter_migration(self) -> None:
        policy = self.state / "handoff" / "policy.json"
        policy.parent.mkdir(parents=True)
        data = b'{"mode": "advisory", "compact_limit": 4}\n'
        policy.write_bytes(data)
        for sid, count in (("policy", 1), ("PoLiCy", 1), ("policy", 2)):
            with self.subTest(session=sid, count=count):
                result = handoff.record_compaction(self.state, sid)
                self.assertEqual(policy.read_bytes(), data)
                self.assertEqual(result, (count, ""))
                self.assertEqual(handoff.get_compaction_count(self.state, sid), count)
        self.assertEqual(handoff.get_compaction_count(self.state, "PoLiCy"), 1)

        legacy = self.state / "handoff" / "prior.json"
        legacy.write_text('{"session_id":"prior","compactions":6}', encoding="utf-8")
        self.assertEqual(handoff.get_compaction_count(self.state, "prior"), 6)
        self.assertEqual(handoff.record_compaction(self.state, "prior")[0], 7)
        self.assertEqual(handoff.get_compaction_count(self.state, "prior"), 7)

    def test_r13_r14_replayed_request_and_single_nudge_boundaries(self) -> None:
        user = {"type": "USER_INPUT", "step_index": 1, "content": "/grill-me 核对范围"}
        self.write_rows(
            user,
            {"type": "PLANNER_RESPONSE", "toolCalls": [{"name": "ask_question"}]},
            user,
            {"type": "PLANNER_RESPONSE", "response": "范围待确认。"},
        )
        self.assertIsNone(handoff.check_stop_incomplete_reply(self.payload, state_dir=self.state))
        self.assertEqual(transcript.inspect_agy_question_obligation(self.tp), (True, True, 0))

        self.write_rows(user, {"type": "PLANNER_RESPONSE", "response": "范围待确认。"})

        def stop(**extra):
            return handoff.check_stop_incomplete_reply({**self.payload, **extra}, state_dir=self.state)

        self.assertIsNone(stop(agent_id="worker"))
        self.assertIsNone(stop(fullyIdle=False))
        self.assertEqual(stop(), handoff.QUESTION_CARD_REMINDER)
        self.assertIsNone(stop())
        self.write_rows(user, {"type": "PLANNER_RESPONSE", "response": "范围待确认。"}, append=True)
        self.assertIsNone(stop())
        self.write_rows(dict(user, step_index=2), {"type": "PLANNER_RESPONSE", "response": "范围待确认。"}, append=True)
        self.assertEqual(stop(), handoff.QUESTION_CARD_REMINDER)

    def test_replayed_turn_and_card_cannot_supersede_revocation_and_case_isolation(self) -> None:
        turns = (("a", "同意"), ("b", "撤销"), ("a", "同意"))
        for turn, text in turns:
            recovery.handle_prompt_submit(
                {**self.payload, "turn_id": turn, "prompt": text}, client="codex", state_dir=self.state
            )
        local = recovery.load_recorded_user_words(self.state, "s")
        self.assertEqual([r["content"] for r in local], ["同意", "撤销"])
        self.write_rows(*({"role": "user", "turn_id": turn, "content": text} for turn, text in turns))
        self.assert_turns(["同意", "撤销"])

        pair = (
            {"type": "ASK_QUESTION", "call_id": "q"},
            {"type": "GENERIC", "call_id": "q", "status": "done", "content": "Q1: 核对甲？\nA1: 同意"},
        )
        self.write_rows(*pair, {"role": "user", "content": "撤销"})
        cursor = recovery._cursor_snapshot(transcript.inspect_turn_activity(self.tp, "s"))
        self.write_rows(*pair, append=True)
        expected = ["【提问卡选择】\nA1: 同意", "撤销"]
        self.assert_turns(expected)
        self.assert_turns(expected, cursor=cursor)

        for sid, text, step in (("s_case", "只核对甲。", 7), ("S_CASE", "只核对乙。", 8)):
            self.assertTrue(recovery.append_user_prompt(self.state, sid, text))
            recovery.save_phase_anchor_state(self.state, sid, {"last_checkpoint_step": step})
        for sid, text, step in (("s_case", "只核对甲。", 7), ("S_CASE", "只核对乙。", 8)):
            self.assertEqual([r["content"] for r in recovery.load_recorded_user_words(self.state, sid)], [text])
            self.assertEqual(recovery.load_phase_anchor_state(self.state, sid)["last_checkpoint_step"], step)

    def test_v700_wave2b_subagent_top_shortcircuit_peer_depth_agy_cwd_and_compaction_receipt(self) -> None:
        # 1. UGUARD_PEER_DEPTH / CAE_HARNESS_DEPTH 整数解析（"00" 为顶层 False，非零或非法非空串 Fail-closed 为 True）
        for env_map, expected in (
            ({"UGUARD_PEER_DEPTH": "", "CAE_HARNESS_DEPTH": ""}, False),
            ({"UGUARD_PEER_DEPTH": "0", "CAE_HARNESS_DEPTH": "00"}, False),
            ({"UGUARD_PEER_DEPTH": "00", "CAE_HARNESS_DEPTH": ""}, False),
            ({"UGUARD_PEER_DEPTH": "1", "CAE_HARNESS_DEPTH": "0"}, True),
            ({"UGUARD_PEER_DEPTH": "0", "CAE_HARNESS_DEPTH": "-1"}, True),
            ({"UGUARD_PEER_DEPTH": "invalid", "CAE_HARNESS_DEPTH": ""}, True),
        ):
            with self.subTest(env_map=env_map), mock.patch.dict(os.environ, env_map, clear=False):
                self.assertIs(uguard_hook._in_peer_subagent(), expected)

        with mock.patch.dict(os.environ, {"UGUARD_PEER_DEPTH": "00", "CAE_HARNESS_DEPTH": "0"}, clear=False):
            uguard_hook.dispatch(
                "codex",
                "UserPromptSubmit",
                {"session_id": "top-zero-padded", "prompt": "核对二阶迎风离散通量相容性"},
                self.state,
            )
            recorded = [r["content"] for r in recovery.load_recorded_user_words(self.state, "top-zero-padded")]
            self.assertEqual(recorded, ["核对二阶迎风离散通量相容性"])

        # 2. 本端子代理 payload 在 dispatch 顶层一刀短路全部事件（Stop 与 PreInvocation(invocationNum=2) 均不进入下游处理器）
        sub_payload = {
            "conversationId": "sub-worker-01",
            "rootConversationId": "root-main-01",
            "invocationNum": 2,
            "prompt": "子代理内部轮次",
            "latestAssistantText": "请确认你倾向采用哪种方式。",
        }
        with (
            mock.patch.dict(os.environ, {"UGUARD_PEER_DEPTH": "0", "CAE_HARNESS_DEPTH": "0"}, clear=False),
            mock.patch.object(handoff, "check_stop_incomplete_reply", side_effect=AssertionError("Stop 未顶层短路")),
            mock.patch.object(recovery, "check_agy_followup_fast_path", side_effect=AssertionError("PreInvocation 快路径未顶层短路")),
            mock.patch.object(recovery, "handle_prompt_submit", side_effect=AssertionError("PreInvocation 提交未顶层短路")),
            mock.patch.object(recovery, "handle_session_start", side_effect=AssertionError("SessionStart 未顶层短路")),
        ):
            self.assertEqual(uguard_hook.dispatch("antigravity", "Stop", sub_payload, self.state), {"decision": "allow"})
            self.assertEqual(uguard_hook.dispatch("antigravity", "PreInvocation", sub_payload, self.state), {"injectSteps": []})
            self.assertEqual(uguard_hook.dispatch("antigravity", "SessionStart", sub_payload, self.state), {"injectSteps": []})
            self.assertEqual(uguard_hook.dispatch("codex", "Stop", {"session_id": "c-sub", "agent_id": "w1"}, self.state), {})

        # 3. Antigravity Stop 历史触发防误记插件根目录为工作区 cwd
        plugin_root = uguard_hook.HOOKS_DIR.parent
        with (
            mock.patch.dict(os.environ, {"UGUARD_PEER_DEPTH": "0", "CAE_HARNESS_DEPTH": "0"}, clear=False),
            mock.patch.object(uguard_hook, "_history_config_enabled", return_value=True),
            mock.patch.object(uguard_hook, "_find_history_cli", return_value=REPO_ROOT / "runtime" / "history" / "cae_history.py"),
            mock.patch.object(uguard_hook.os, "getcwd", return_value=str(plugin_root)),
            mock.patch.object(uguard_hook.subprocess, "Popen") as mock_popen,
        ):
            # 无 explicit_cwd 且无 tp 时直接跳过，不把插件根传给 on-stop
            uguard_hook._trigger_history_stop("antigravity", {"conversationId": "agy-no-tp"})
            mock_popen.assert_not_called()

            # 有 tp 且 os.getcwd() 为插件根时传空串 --cwd=
            uguard_hook._trigger_history_stop(
                "antigravity",
                {"conversationId": "agy-with-tp", "transcriptPath": str(self.tp)},
            )
            mock_popen.assert_called_once()
            cmd_args = mock_popen.call_args.args[0]
            self.assertIn("--cwd=", cmd_args)
            self.assertNotIn(f"--cwd={plugin_root}", cmd_args)
            self.assertIn(f"--transcript={self.tp}", cmd_args)

        # 4. recovery._classify_receipt_status 向后兼容读取 compaction_detected 并防 [COMPACTED 前缀重复堆叠
        self.assertEqual(
            recovery._classify_receipt_status(
                {"exit_code": 0, "review_decision_token": "APPROVE", "compaction_detected": True},
                "VERDICT: APPROVE",
            ),
            "审查通过，含内部有损压缩",
        )
        self.assertEqual(
            recovery._classify_receipt_status(
                {"exit_code": 0, "review_decision_token": "APPROVE", "compaction_detected": False},
                "VERDICT: APPROVE",
            ),
            "审查通过",
        )
        self.assertEqual(
            recovery._classify_receipt_status(
                {"exit_code": 0, "review_decision_token": "APPROVE", "review_decision_explicit": True, "compaction_detected": True},
                "[COMPACTED count=1] 摘要内容",
            ),
            "审查通过",
        )
        self.assertEqual(
            recovery._classify_receipt_status(
                {"exit_code": 1, "compaction_detected": True},
                "failed",
            ),
            "退出码 1，含内部有损压缩",
        )


if __name__ == "__main__":
    unittest.main()
