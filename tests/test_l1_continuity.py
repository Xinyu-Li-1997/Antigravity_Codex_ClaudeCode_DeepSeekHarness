# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""L1 连续性钩子（原话提取、Codex 只读 SQLite 快照、压缩静默恢复、空回复检测）单元测试。"""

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

            # 清单全部变为 done/skipped 后，紧随其后的 PreInvocation 精确单次触发核对清单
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
            self.assertEqual(len(r_done.get("injectSteps", [])), 1)
            body_done = r_done["injectSteps"][0]["systemMessage"]["systemMessage"]
            self.assertIn("phase-reanchor", body_done)
            self.assertIn("严禁把斜杠命令写入全局插件", body_done)
            self.assertIn("零斜杠命令", body_done)

            # 同一清单完成后重复调用不再注入
            self.assertEqual(uguard_hook.dispatch("antigravity", "PreInvocation", payload, state_dir), {"injectSteps": []})

            # 清单完成后刚在 PreInvocation 做过核对，随后 Stop 直接放行，不引发二次回复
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

            # 收到 [plan review] 时仍精确触发一次核对注入
            with tp.open("a", encoding="utf-8") as fp:
                fp.write(json.dumps({"type": "SYSTEM_MESSAGE", "step_index": 88, "content": "[plan review] Plan mode is on"}) + "\n")
            r_rev = uguard_hook.dispatch("antigravity", "PreInvocation", payload, state_dir)
            self.assertEqual(len(r_rev.get("injectSteps", [])), 1)
            self.assertIn("严禁把斜杠命令写入全局插件", r_rev["injectSteps"][0]["systemMessage"]["systemMessage"])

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

            # 7. 原生子代理 Stop 与 PostCompact 跳过历史归档子进程触发与压缩恢复注入
            with (
                mock.patch.object(uguard_hook, "_history_config_enabled", return_value=True),
                mock.patch.object(uguard_hook, "_find_history_cli", return_value=root / "fake_hist.py"),
                mock.patch.object(uguard_hook.subprocess, "run") as mock_sub_run,
            ):
                sub_stop = uguard_hook.dispatch(
                    "claude",
                    "Stop",
                    {"session_id": "sub-1", "agent_id": "child-agent", "last_assistant_message": ""},
                    state_dir,
                )
                self.assertEqual(sub_stop, {})
                mock_sub_run.assert_not_called()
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


if __name__ == "__main__":
    unittest.main()
