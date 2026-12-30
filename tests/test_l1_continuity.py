# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""L1 零阻断连续性钩子、三端真实 Wire Schema 对齐、四节结构化保活锚点与回执置顶告警单元测试。"""
from __future__ import annotations
import ast
import contextlib
import copy
import errno
import io
import json
import os
import sqlite3
import stat
import subprocess
import sys
import tempfile
import unittest
from compression import zstd
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest import mock
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
from runtime.l0_core import core
from runtime.l1_continuity import recovery, transcript, uguard_hook
WIRE_ATTACKS_FIXTURE = REPO_ROOT / "tests" / "fixtures" / "l1" / "wire_attacks.json"
PLATFORM_SKIP_ALLOWLIST: frozenset[str] = frozenset({"test_posix_live_fs_script_ownership"})

def _substitute_workspace(obj: Any, workspace_str: str) -> Any:
    if isinstance(obj, str):
        return obj.replace("<WORKSPACE>", workspace_str)
    if isinstance(obj, list):
        return [_substitute_workspace(x, workspace_str) for x in obj]
    if isinstance(obj, dict):
        return {k: _substitute_workspace(v, workspace_str) for k, v in obj.items()}
    return obj

def _invoke_hook_main(client: str, event: str, payload: dict[str, Any], state_dir: Path, extra_argv: list[str] | None=None) -> tuple[int, str]:
    raw_in = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    fake_stdin = SimpleNamespace(buffer=io.BytesIO(raw_in), isatty=lambda: False)
    out_buf = io.StringIO()
    argv = ["--client", client, "--event", event, "--state-dir", str(state_dir)]
    if extra_argv:
        argv.extend(extra_argv)
    with (mock.patch.object(sys, "stdin", fake_stdin), mock.patch.object(sys, "stdout", out_buf)):
        rc = uguard_hook.main(argv)
    return rc, out_buf.getvalue()

class TestL1Continuity(unittest.TestCase):

    def _platform_skip(self, reason: str) -> None:
        self.assertIn(self._testMethodName, PLATFORM_SKIP_ALLOWLIST, f"禁止无白名单 skipTest: {self._testMethodName}"); self.skipTest(reason)

    def test_no_unallowlisted_skiptest_in_module(self) -> None:
        tree = ast.parse(Path(__file__).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Attribute) and sub.attr == "skipTest":
                        self.fail(f"{node.name} 直接调用了 skipTest，须经 _platform_skip 受白名单约束")

    def test_l1_module_purity_and_deleted_dead_code(self) -> None:
        l1_dir = REPO_ROOT / "runtime" / "l1_continuity"; self.assertFalse((l1_dir / "handoff.py").exists(), "handoff.py 已退役，严禁重建")
        forbidden_tokens = (
            "handoff",
            "latestAssistantText",
            "lastAssistantMessage",
            "last_checklist_completed_seq",
            "last_plan_review_step",
            "last_injected_tool_steps",
            "--log-dir",
            "_merge_user_words",
            "两处同文",
            "order_uncertain",
            "recovery-context",
        )
        for py_file in sorted(l1_dir.glob("*.py")):
            src = py_file.read_text(encoding="utf-8")
            for tok in forbidden_tokens:
                if tok in ("latestAssistantText", "lastAssistantMessage"):
                    tree = ast.parse(src, filename=str(py_file)); literals = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str) and tok in n.value]; self.assertEqual(literals, [], f"{py_file.name} 代码字面量中不得读取诱捕旧键 {tok}")
                elif tok == "handoff" and py_file.name == "recovery.py":
                    # 仅允许只读兼容用户遗留 policy.json 路径，禁止导入 handoff 模块
                    tree = ast.parse(src, filename=str(py_file))
                    for node in ast.walk(tree):
                        if isinstance(node, ast.Import):
                            self.assertNotIn("handoff", [a.name for a in node.names])
                        elif isinstance(node, ast.ImportFrom):
                            self.assertNotEqual(node.module, "handoff"); self.assertNotIn("handoff", [a.name for a in node.names])
                else:
                    self.assertNotIn(tok, src, f"{py_file.name} 残留已删除死代码标识: {tok}")
        probe = subprocess.run(
            [sys.executable, "-I", "-B", "-X", "utf8", "-c",
             "import sys\nsys.path.insert(0, sys.argv[1])\nimport runtime.l1_continuity.uguard_hook\n"
             "forbidden = ('runtime.history', 'runtime.l2_interop', 'runtime.axioms', 'runtime.l3_meta')\n"
             "if any(m in sys.modules for m in forbidden):\n    raise AssertionError(forbidden)",
             str(REPO_ROOT)],
            cwd=REPO_ROOT, check=True,
        )
        self.assertEqual(probe.returncode, 0)

    def test_wire_attacks_fixture_all_six_scenarios(self) -> None:
        fixture = json.loads(WIRE_ATTACKS_FIXTURE.read_text(encoding="utf-8")); cases = fixture["cases"]; self.assertEqual([c["id"] for c in cases], ["agy_stop_final_model_output_zero_block", "agy_stop_injected_response_skip", "agy_stop_user_canceled_archive", "agy_preinvocation_async_wakeup_no_bleed", "multi_question_card_answers", "compact_anchor_four_sections_and_polluted_receipt"])
        with tempfile.TemporaryDirectory(prefix="test-l1-wire-fx-") as tmp:
            root = Path(tmp).resolve(); state_dir, hist_dir, rcpt_root, gem_home = root / "state", root / "hist-state", root / "receipt-state", root / "gemini-home"; hist_dir.mkdir(parents=True); (hist_dir / "config.json").write_text('{"enabled": true}\n', encoding="utf-8")
            fake_cli = root / "cae_history.py"; fake_cli.write_text("# stub\n", encoding="utf-8")
            if os.name != "nt": os.chmod(root, 0o755); os.chmod(fake_cli, 0o755)
            env_iso = {"UGUARD_PEER_DEPTH": "0", "CAE_HARNESS_DEPTH": "0", "UGUARD_HISTORY_STATE_DIR": str(hist_dir), "UGUARD_RECEIPT_STATE_DIR": str(rcpt_root), "GEMINI_HOME": str(gem_home)}
            with mock.patch.dict(os.environ, env_iso, clear=False):
                for case in cases[:3]:
                    ws_dir = root / f"ws_{case['id']}"; ws_dir.mkdir(parents=True, exist_ok=True); payload = _substitute_workspace(copy.deepcopy(case["payload"]), str(ws_dir))
                    with (self.subTest(case_id=case["id"]), mock.patch.object(uguard_hook, "_find_history_cli", return_value=fake_cli), mock.patch.object(uguard_hook.subprocess, "Popen") as mock_popen):
                        mock_popen.return_value.pid = 0; rc, out = _invoke_hook_main(case["client"], case["hook_event"], payload, state_dir); self.assertEqual(rc, case["expected_exit_code"]); self.assertEqual(out, case["expected_hook_stdout"])
                        for bad_out in case.get("forbidden_hook_stdout", []): self.assertNotEqual(out, bad_out)
                        if "expected_min_stdout_bytes" in case: self.assertGreaterEqual(len(out.encode("utf-8")), case["expected_min_stdout_bytes"])
                        parsed_out = json.loads(out); is_blocking = parsed_out.get("decision") in ("block", "continue", "deny"); self.assertIs(is_blocking, case["expected_block_decision"]); self.assertIs(mock_popen.called, case["expected_trigger_on_stop"])
                        if case["expected_trigger_on_stop"]:
                            spawned_argv = mock_popen.call_args.args[0]; self.assertIn(core.ON_STOP_CLI_ARGS[0], spawned_argv); self.assertIn(f"{core.ON_STOP_CLI_ARGS[1]}={case['client']}", spawned_argv); self.assertIn(f"{core.ON_STOP_CLI_ARGS[2]}={payload['sessionId']}", spawned_argv); self.assertIn(f"{core.ON_STOP_CLI_ARGS[3]}={core.strip_win_extended_drive(ws_dir)}", spawned_argv)
                        extracted = transcript.extract_assistant_output(payload, client=case["client"])
                        if "expected_extracted_assistant_output" in case: self.assertEqual(extracted, case["expected_extracted_assistant_output"])
                        for forbidden_sub in case.get("forbidden_extracted_substrings", []): self.assertNotIn(forbidden_sub, extracted)
                c4 = cases[3]; ws4 = root / f"ws_{c4['id']}"; ws4.mkdir(parents=True, exist_ok=True); sid4 = c4["frames"][0]["payload"]["sessionId"]; prev_count = 0
                for frame in c4["frames"]:
                    f_payload = _substitute_workspace(copy.deepcopy(frame["payload"]), str(ws4)); rc, out = _invoke_hook_main(c4["client"], c4["hook_event"], f_payload, state_dir); self.assertEqual(rc, 0); self.assertEqual(out, frame["expected_hook_stdout"]); cur_words = recovery.load_recorded_user_words(state_dir, sid4); appended = len(cur_words) > prev_count; self.assertIs(appended, frame["expected_append_new_user_turn"]); prev_count = len(cur_words)
                final_words4 = recovery.load_recorded_user_words(state_dir, sid4); self.assertEqual(len(final_words4), c4["expected_total_recorded_user_turns"]); self.assertEqual([w["content"] for w in final_words4], c4["expected_recorded_user_inputs"]); rc_w0, out_w0 = _invoke_hook_main("antigravity", "PreInvocation", {"hookEventName": "PreInvocation", "sessionId": sid4, "workspacePaths": [str(ws4)], "invocationNum": 0, "isAsyncWakeup": True, "wakeupReason": "SUBAGENT_COMPLETED", "lastUserInput": "初始用户指令"}, state_dir)
                self.assertEqual((rc_w0, out_w0), (0, "{}\n")); self.assertEqual(len(recovery.load_recorded_user_words(state_dir, sid4)), 1); c5 = cases[4]; ws5 = root / f"ws_{c5['id']}"; ws5.mkdir(parents=True, exist_ok=True); p5 = _substitute_workspace(copy.deepcopy(c5["payload"]), str(ws5)); extracted_q = transcript.extract_question_card_answers(p5); self.assertEqual(len(extracted_q), c5["expected_preserved_question_count"])
                rc5, out5 = _invoke_hook_main(c5["client"], c5["hook_event"], p5, state_dir); self.assertEqual((rc5, out5), (0, c5["expected_hook_stdout"])); sid5 = p5["sessionId"]; saved5 = recovery.load_recorded_user_words(state_dir, sid5); self.assertEqual(len(saved5), 1); merged5 = saved5[0]["content"]
                for req_sub in c5["expected_required_substrings"]: self.assertIn(req_sub, merged5)
                for ans_item in p5["toolOutput"]["answers"]: self.assertIn(ans_item["question"], merged5); self.assertIn(ans_item["notes"], merged5)
                card_tp = root / "multi_card_stream.jsonl"; card_tp.write_text("\n".join([json.dumps(p5, ensure_ascii=False), json.dumps({"type": "ASK_QUESTION", "sessionId": sid5, "call_id": "mc-2"}), json.dumps({"type": "CORTEX_STEP_TYPE_GENERIC", "sessionId": sid5, "call_id": "mc-2", "status": "done", "content": "Q1: 网格阶数？\nA1: P2\nQ2: 通量格式？\nA2: Ismail-Roe"}, ensure_ascii=False)]) + "\n", encoding="utf-8"); stream_cards = transcript.extract_user_words_from_jsonl(card_tp, sid5); self.assertEqual(len(stream_cards), 2)
                for req_sub in c5["expected_required_substrings"]: self.assertIn(req_sub, stream_cards[0]["content"])
                self.assertIn("Ismail-Roe", stream_cards[1]["content"]); c6 = cases[5]; ws6 = root / f"ws_{c6['id']}"; anc_path6 = ws6 / c6["project_anchors_path"]; anc_path6.parent.mkdir(parents=True, exist_ok=True); self.assertGreaterEqual(len(c6["project_anchors_md"]), c6["expected_min_source_anchor_chars"]); anc_path6.write_text(c6["project_anchors_md"], encoding="utf-8"); rdir6 = core.local_state_receipt_dir(ws6, create=True); self.assertIsNotNone(rdir6); assert rdir6 is not None
                for idx, rcpt_obj in enumerate(c6["recent_subagent_receipts"], start=1):
                    (rdir6 / f"20261225_09150{idx}_{rcpt_obj['receipt_id']}.final.json").write_text(json.dumps(rcpt_obj, ensure_ascii=False), encoding="utf-8")
                p6 = {"hookEventName": c6["hook_event"], "sessionId": "agy-sess-2026-w2-006", "workspacePaths": [str(ws6)], "injection_budget_chars": c6["injection_budget_chars"]}; rc6, out6 = _invoke_hook_main(c6["client"], c6["hook_event"], p6, state_dir); self.assertEqual(rc6, 0); ctx6 = json.loads(out6)["injectSteps"][0]["systemMessage"]["systemMessage"]; self.assertLessEqual(len(ctx6), c6["injection_budget_chars"]); self.assertNotIn("中段已折叠", ctx6)
                if c6["expected_must_preserve_all_four_sections"]:
                    for heading_prefix in ("## 1.", "## 2.", "## 3.", "## 4."): self.assertIn(heading_prefix, ctx6)
                self.assertRegex(ctx6, r"\.cae/project_anchors\.md#L\d+-L\d+")
                for req_sub in c6["expected_required_substrings"]: self.assertIn(req_sub, ctx6)
                if c6["expected_top_alert_pinned"]: self.assertTrue(ctx6.startswith(recovery.RECEIPT_ALERT_MARKER))
                anchor_pos = ctx6.index("### 课题基准声明"); alert_segment = ctx6[:anchor_pos]
                if c6["expected_top_alert_must_precede_anchor_body"]: self.assertGreater(anchor_pos, 0)
                for indicator in c6["expected_top_alert_required_indicators"]: self.assertIn(indicator, alert_segment)
                for tok_a in ("[COMPACTED]", "磁盘原文件", "优先级高于自动压缩摘要"): self.assertIn(tok_a, alert_segment)
                proc_stop = subprocess.run([sys.executable, "-B", "-X", "utf8", str(REPO_ROOT / "runtime" / "l1_continuity" / "uguard_hook.py"), "--client", "antigravity", "--event", "Stop", "--state-dir", str(state_dir)], input=json.dumps(_substitute_workspace(copy.deepcopy(cases[1]["payload"]), str(ws_dir))), text=True, encoding="utf-8", capture_output=True, env={**os.environ, **env_iso}, check=True); self.assertEqual(proc_stop.stdout, "{}\n")

    def test_agy_parallel_cards_followup_without_checkpoint(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"UGUARD_PEER_DEPTH": "0", "CAE_HARNESS_DEPTH": "0"}):
            root = Path(tmp); tp, state, sid = root / "transcript_full.jsonl", root / "state", "agy-parallel"; hook = {"conversationId": sid, "workspacePaths": [tmp], "transcriptPath": str(tp), "invocationNum": 1}; calls = [{"name": "update_focus", "id": "f"}, {"name": "ask_question", "id": "a"}, {"name": "ask_question", "id": "b"}]; planner = {"type": "PLANNER_RESPONSE", "sessionId": sid, "plannerResponse": {"toolCalls": calls}}
            def advance(*rows: dict[str, Any]) -> dict[str, Any]:
                with tp.open("a", encoding="utf-8") as fp:
                    for row in rows: fp.write(json.dumps(row) + "\n")
                self.assertEqual(_invoke_hook_main("antigravity", "PreInvocation", hook, state), (0, "{}\n"))
                return recovery.load_phase_anchor_state(state, sid)["cursor"]
            cur = advance(planner); self.assertEqual(cur["pending_cards"], [["ask_question", "a"], ["ask_question", "b"]]); generic, timed = {"type": "CORTEX_STEP_TYPE_GENERIC", "status": "done"}, "Created At: 12:00\r\nCompleted At: 12:01\r\nDuration: 60s\r\n\r\nQ1: 方法？\r\nA1: "; cur = advance({**generic, "call_id": "f", "content": "完成"}, {**generic, "sessionId": "child", "agentId": "child", "call_id": "a", "is_error": True}, {**generic, "call_id": "b", "content": timed + "乙"}); self.assertEqual(cur["pending_cards"], [["ask_question", "a"]])
            legacy = dict(cur); legacy["pending_card"] = legacy.pop("pending_cards")[0]; cur = advance({**generic, "call_id": "a", "content": timed + "甲"}); self.assertEqual(cur["pending_cards"], []); self.assertEqual(transcript.inspect_turn_activity(tp, sid, legacy)["user_turn_count"], 2); advance(); words = [w["content"] for w in recovery.load_recorded_user_words(state, sid)]; self.assertEqual(words, ["【提问卡选择】\nA1: 乙", "【提问卡选择】\nA1: 甲"])
            for got in (transcript.extract_user_words_from_jsonl(tp, sid), transcript.extract_user_words_from_jsonl(tp), recovery.resolve_user_words(hook, client="antigravity", state_dir=state)):
                self.assertEqual(words, [w["content"] for w in got])
            no_ids = {"type": "PLANNER_RESPONSE", "tool_calls": [{"name": c["name"]} for c in calls]}; self.assertEqual(advance(no_ids)["pending_cards"], [["ask_question", ""]] * 2); self.assertEqual(advance({**generic, "content": timed + "一"})["pending_cards"], [["ask_question", ""]]); self.assertEqual(advance({**generic, "content": timed + "二"})["pending_cards"], [])

    def test_agy_empty_initial_and_user_steps(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"UGUARD_PEER_DEPTH": "0", "CAE_HARNESS_DEPTH": "0", "UGUARD_RECEIPT_STATE_DIR": tmp, "GEMINI_HOME": tmp}):
            root = Path(tmp); state, tp = root / "state", root / "transcript_full.jsonl"; tp.touch()
            def submit(sid: str, num: int, text: str, **extra: Any) -> list[str]:
                hook = {"conversationId": sid, "invocationNum": num, "lastUserInput": text, "workspacePaths": [tmp], **extra}; self.assertEqual(_invoke_hook_main("antigravity", "PreInvocation", hook, state), (0, "{}\n"))
                return [w["content"] for w in recovery.load_recorded_user_words(state, sid)]
            args = {"transcriptPath": str(tp)}; self.assertEqual(submit("steps", 0, "", **args), [])
            for step, text in [(1, "第一条"), (3, "继续"), (4, "继续")]:
                with tp.open("a", encoding="utf-8") as fp: fp.write(json.dumps({"type": "USER_INPUT", "step_index": step, "content": text}) + "\n")
                words = submit("steps", step, text, **args)
                with tp.open("a", encoding="utf-8") as fp: fp.write(json.dumps({"type": "SYSTEM_MESSAGE", "step_index": step + 1}) + "\n")
                self.assertEqual(submit("steps", step + 1, "第一条", **args), words)
            self.assertEqual(words, ["第一条", "继续", "继续"])
            for num_s, txt_s, exp_s in ((0, "", []), (1, "首条", ["首条"]), (2, "首条", ["首条"]), (3, "新增", ["首条", "新增"])):
                self.assertEqual(submit("synthetic", num_s, txt_s), exp_s)
            delayed = root / "delayed.jsonl"; self.assertEqual(submit("delayed", 0, "继续", transcriptPath=str(delayed)), ["继续"]); delayed.write_text("".join(json.dumps({"type": "USER_INPUT", "content": "继续", "step_index": n}) + "\n" for n in (0, 1)), encoding="utf-8"); self.assertEqual(submit("delayed", 1, "继续", transcriptPath=str(delayed)), ["继续", "继续"])
            with delayed.open("a", encoding="utf-8") as fp: fp.write(json.dumps({"type": "USER_INPUT", "content": "旧步重发", "step_index": 1}) + "\n")
            self.assertEqual(submit("delayed", 2, "旧步重发", transcriptPath=str(delayed)), ["继续", "继续"]); self.assertEqual([x["content"] for x in transcript.extract_user_words_from_jsonl(delayed)], ["继续", "继续"])

    def test_codex_post_tool_use_ids_and_json_answers(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp); sid = "codex-card"
            payload = {
                "session_id": sid, "tool_use_id": "call-1", "tool_name": "request_user_input",
                "tool_input": {"questions": [{"id": "x", "question": "方法？"}, {"id": "y", "question": "步长？"}]},
                "tool_response": json.dumps({"answers": {"x": {"answers": ["甲", "乙"]}, "z": {"answers": ["丙"]}}}),
            }
            items = transcript.extract_question_card_answers(payload); self.assertEqual([i["selected"] for i in items], [["甲", "乙"], ["丙"]]); self.assertEqual(items[0]["question"], "方法？"); self.assertNotIn("步长", items[1]["question"]); as_list = json.dumps([{"id": "unknown", "answer": "第四项"}]); self.assertEqual(transcript.extract_question_card_answers({**payload, "tool_response": as_list})[0]["question"], "")
            for bad in ('{"answers":', "[" * 2000, '{"is_error": true, "answers": {"x": "错"}}'):
                self.assertEqual(transcript.extract_question_card_answers({**payload, "tool_response": bad}), [])
            for name in ("", "shell", "read_file"):
                ordinary = {**payload, "tool_name": name, "tool_response": {"answers": {"x": "误录"}}}; recovery.handle_post_tool_use(ordinary, client="codex", state_dir=state)
            self.assertEqual(recovery.load_recorded_user_words(state, sid), [])
            for call in ("call-1", "call-1", "call-2"):
                recovery.handle_post_tool_use({**payload, "tool_use_id": call}, client="codex", state_dir=state)
            rows = recovery.load_recorded_user_words(state, sid); self.assertEqual(len(rows), 2); self.assertNotEqual(rows[0]["turn_key"], rows[1]["turn_key"]); self.assertIn("甲；乙", rows[0]["content"])

    def test_codex_sqlite_filter_before_limit_and_epoch_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp); db = sqlite3.connect(home / "thread_history_1.sqlite")
            try:
                db.execute("CREATE TABLE thread_items (thread_id TEXT, item_type TEXT, item_json TEXT)")
                db.executemany("INSERT INTO thread_items VALUES (?, 'agentMessage', '{}')",
                               ((sid,) for sid in ("A", "A_B") for _ in range(4096)))
                for sid in ("A", "A_B", "B"):
                    msg = json.dumps({"type": "userMessage", "content": sid}); db.execute("INSERT INTO thread_items VALUES (?, 'userMessage', ?)", (sid, msg))
                db.commit()
            finally:
                db.close()
            for sid in ("A", "A_B"):
                words = transcript.extract_codex_sqlite_user_words(sid, home); self.assertEqual([w["content"] for w in words], ["A", "A_B"])
            self.assertEqual(transcript._SQLITE_MAX_BYTES, 1024**3)

    def test_malformed_transcript_fields(self):
        for mode in ("rb", "r+b"):
            with self.subTest(mode=mode), mock.patch.object(os, "fdopen", side_effect=PermissionError) as fdopen:
                with self.assertRaises(PermissionError), transcript._open_binary(Path(__file__), os.O_RDONLY, mode):
                    self.fail("fdopen 失败后不应进入读取分支")
                with self.assertRaises(OSError):
                    os.fstat(fdopen.call_args.args[0])
        for key in ("tool_response", "tool_result"):
            self.assertFalse(transcript._same_session({"session_id": "A", key: {"session_id": "B"}}, "A"))
        for dirname in ("logs_old", "brainstorm"):
            self.assertFalse(transcript.is_antigravity_session_log_path(f".gemini/antigravity/{dirname}/note"))
        self.assertNotEqual(transcript.resolve_workspace_cwd({"cwd": __file__}), Path(__file__)); self.assertEqual(transcript._user_body(["系统", "用户"], {"content_item_kinds": ["system"]}), ""); self.assertEqual(transcript._user_body(["系统", "用户"], {"content_item_kinds": ["system", "user"]}), "用户"); tag = "send_user_message_question_reply"; self.assertEqual(transcript.clean_user_text(f'<{tag}>[{{"answers":[null]}}]</{tag}>'), ""); self.assertEqual(transcript._parse_text_card_items("A" + "9" * 4301 + ": x"), [])
        self.assertIsNone(transcript._tool_call_entry_args({"args": "[" * 20000 + "]" * 20000})); self.assertRegex(transcript.safe_session_key("\ud800"), r"^[a-f0-9]{16}$")

    def test_sqlite_session_columns_and_repetition(self):
        with contextlib.closing(sqlite3.connect(":memory:")) as db:
            db.execute("CREATE TABLE thread_items(thread_id TEXT,session_id TEXT,item_type TEXT,item_json TEXT)"); db.execute("CREATE INDEX bad ON thread_items(thread_id COLLATE NOCASE)"); info = list(db.execute("PRAGMA table_info(thread_items)")); self.assertNotIn("thread_id", transcript._table_indexed_lead_cols(db, "thread_items", info)); db.execute("CREATE INDEX good ON thread_items(thread_id)")
            for sid, kind in (("B", "userMessage"), ("A", "userMessage"), ("A", "agentMessage"), ("A", "userMessage")):
                item = json.dumps(dict(type=kind, content=sid)); db.execute("INSERT INTO thread_items VALUES ('A',?,?,?)", (sid, kind, item))
            for oversize in (False, True):
                with self.subTest(oversize=oversize), mock.patch.object(transcript, "_discover_codex_db_files", side_effect=[[], [Path()]]), \
                        mock.patch.object(transcript, "_open_codex_sqlite_readonly", return_value=contextlib.nullcontext((db, oversize))):
                    rows = transcript.extract_codex_sqlite_user_words("A", REPO_ROOT); self.assertEqual([r["content"] for r in rows], ["A", "A"])

    def test_shard_cursor_and_compressed_tail(self):
        with tempfile.TemporaryDirectory() as tmp:
            tp = Path(tmp) / "A_e.jsonl"; rows = [dict(type="CHECKPOINT", step_index=v) for v in (True, float("inf"))]
            for sid in ("A", "A_e"):
                rows.extend([dict(type="USER_INPUT", session_id=sid, content=sid),
                             dict(type="assistant", session_id=sid, message=dict(role="assistant", content=sid, stop_reason="max_tokens"))])
            raw = b"".join(json.dumps(row).encode() + b"\n" for row in rows); tp.write_bytes(raw); cursor = transcript.inspect_turn_activity(tp, "A"); self.assertEqual((cursor["user_turn_count"], cursor["latest_checkpoint_step"]), (2, -1))
            for field, value in (("checkpoint_count", None), ("user_turn_count", -1)):
                act = transcript.inspect_turn_activity(tp, "A", prev_cursor={**cursor, field: value}); self.assertEqual(act["user_turn_count"], 2)
            self.assertEqual(transcript.inspect_last_assistant_turn(tp, "A"), ("A_e", False, False, True)); comp = tp.with_suffix(".jsonl.zst"); comp.write_bytes(zstd.compress(raw + b"{}\n"))
            with mock.patch.object(transcript, "_ZSTD_MAX_DECOMPRESSED_BYTES", len(raw)):
                self.assertEqual(transcript.inspect_last_assistant_turn(comp, "A")[0], "")
            head = dict(type="SYSTEM_MESSAGE", content="[Message] timestamp=1 sender=12345678-1234-1234-1234-123456789abc"); comp.write_bytes(zstd.compress(json.dumps(head).encode() + b"\n")); self.assertTrue(transcript.is_delegated_agy_transcript(comp))

    def test_recovery_boundaries_and_turn_keys(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, GEMINI_HOME=tmp, CODEX_HOME=tmp, UGUARD_RECEIPT_STATE_DIR=tmp):
            root = Path(tmp); args = dict(client="antigravity", state_dir=root); hook = dict(sessionId="s", cwd=tmp, hookEventName="PreInvocation"); recovery.save_phase_anchor_state(root, "s", dict(cursor=dict(scan_offset=None))); self.assertIsNone(recovery.load_phase_anchor_state(root, "s")["cursor"])
            for num, word in ((0, "旧输入"), (0, "新输入"), (2, "旧输入")):
                recovery.handle_prompt_submit(dict(hook, invocationNum=num, lastUserInput=word), **args)
            self.assertEqual([r["content"] for r in recovery.load_recorded_user_words(root, "s")], ["旧输入", "新输入"])
            for i, word in enumerate(("首条", "测" * 17000, "末条")):
                self.assertTrue(recovery.append_user_prompt(root, "log", word, turn_key=str(i) * 64))
            self.assertFalse(recovery.append_user_prompt(root, "log", "首条", turn_key="0" * 64)); prior, current = [dict(content="同文", turn_key=k * 64) for k in "ab"]
            with mock.patch.object(transcript, "resolve_payload_transcript_path", return_value=root), \
                    mock.patch.object(transcript, "extract_user_words_from_jsonl", return_value=[current]), \
                    mock.patch.object(transcript, "extract_codex_prior_shard_user_words", return_value=[prior]), \
                    mock.patch.object(recovery, "load_recorded_user_words", return_value=[current]):
                self.assertEqual(len(recovery.resolve_user_words(hook, client="codex", state_dir=root)), 2)

    def test_receipt_budget_and_injection_state(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, UGUARD_RECEIPT_STATE_DIR=tmp):
            root = Path(tmp); rd = core.local_state_receipt_dir(root, create=True)
            for name, data in (("A.stream.jsonl", "{}"), ("A.final.json", "{}"), ("B.json", "[" * 30000 + "]" * 30000)):
                (rd / ("receipt_" + name)).write_text(data, encoding="utf-8")
            self.assertEqual(recovery.load_recent_receipt_objects(root)[1], []); alerts = [dict(receipt_id=f"case{i:02}", verdict="REJECT", summary="x" * 130) for i in range(8)]; args = dict(client="claude", state_dir=root); payload = dict(cwd=tmp, session_id="s", recent_subagent_receipts=alerts)
            for source in ("startup", "resume"):
                res = recovery.handle_session_start(dict(payload, source=source, injection_budget_chars=64), **args); self.assertEqual(res, {}); self.assertLessEqual(len(res.get("hookSpecificOutput", {}).get("additionalContext", "")), 64)
            recovery.append_user_prompt(root, "s", "### 课题基准声明\n" + recovery.SESSION_HEALTH_MARKER)
            for val in ("false", "0", False, 0):
                res = recovery.handle_session_start(dict(payload, source="resume", isCompaction=val), **args); ctx = res["hookSpecificOutput"]["additionalContext"]; self.assertTrue(all(r["receipt_id"] in ctx for r in alerts)); state = recovery.load_phase_anchor_state(root, "s"); self.assertEqual(state["compaction_count"], 0); self.assertFalse(state["anchors_injected"] or state["saturation_advisory_emitted"])

    def test_unkeyed_repeated_short_turns(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); tp = root / "transcript_full.jsonl"; tp.write_text((json.dumps({"type": "USER_INPUT", "content": "继续"}) + "\n") * 2, encoding="utf-8"); recovery.append_user_prompt(root, "repeat", "继续")
            words = recovery.resolve_user_words({"sessionId": "repeat", "transcriptPath": str(tp)},
                                                client="antigravity", state_dir=root)
            self.assertEqual([w["content"] for w in words], ["继续", "继续"]); first = {"content": "继续", "timestamp": "2026-12-25T00:00:00Z"}; second = {"content": "继续", "timestamp": "2026-12-25T00:01:00Z"}; self.assertEqual(recovery._reconcile_transcript_and_local_words([second], [first]), [first, second]); self.assertEqual(recovery._reconcile_transcript_and_local_words([first, second], [first, second]), [first, second]); history = [{"content": "起始"}, {"content": "核对"}, first, second]
            self.assertEqual(recovery._reconcile_transcript_and_local_words(history, [first, second]), history); self.assertEqual(recovery._reconcile_transcript_and_local_words(history, [second]), history); self.assertEqual(recovery._reconcile_transcript_and_local_words([first], [first, second]), [first, second])

    def test_agy_long_cursor_retains_pending_cards(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp); sid = "long-cursor"
            cursor = recovery._cursor_snapshot({
                "scan_offset": 90000, "latest_user_step": 1000,
                "seen_user_step_keys": [f"{n}:" + "a" * 64 for n in range(1001)],
                "pending_cards": [["ask_question", "a"]], "pending_card_session": sid,
            })
            recovery.save_phase_anchor_state(state, sid, {"cursor": cursor}); saved = recovery.load_phase_anchor_state(state, sid)["cursor"]
            for key in ("latest_user_step", "scan_offset", "pending_cards", "pending_card_session"):
                self.assertEqual(saved[key], cursor[key])
            self.assertEqual(saved["seen_user_step_keys"][-1], cursor["seen_user_step_keys"][-1])

    def test_local_receipt_alert_has_priority_over_legacy(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"UGUARD_RECEIPT_STATE_DIR": tmp}):
            ws = Path(tmp) / "workspace"; old = ws / ".agents" / "subagent_receipts"; old.mkdir(parents=True); current = core.local_state_receipt_dir(ws, create=True); self.assertIsNotNone(current); (current / "now.final.json").write_text('{"receipt_id":"now","verdict":"REJECT"}', encoding="utf-8"); legacy = old / "legacy.final.json"; legacy.write_text('{"receipt_id":"legacy","verdict":"REJECT"}', encoding="utf-8"); os.utime(legacy, (legacy.stat().st_mtime + 5,) * 2); rows, _ = recovery.load_recent_receipt_objects(ws, max_items=1)
            self.assertIn("now", recovery.build_top_receipt_alert(rows)); rows, _ = recovery.load_recent_receipt_objects(ws); self.assertEqual([r["receipt_id"] for r in rows], ["now", "legacy"])

    def test_anchor_byte_budget_and_physical_line_numbers(self) -> None:
        heads = [f"## {h}" for h in core.REQUIRED_ANCHOR_HEADINGS]
        md = "\n\n" + heads[0] + "\n\n首行\n" + "数据🧪" * 1200 + "\n\n" + "\n\n".join(heads[1:]); minimum = len("\n\n".join(heads).encode())
        for limit in (minimum, minimum + 1, minimum + 5, 512, 2048):
            text = recovery.format_project_anchors(md, max_bytes=limit); self.assertLessEqual(len(text.encode()), limit); self.assertNotIn("\ufffd", text)
            for head in heads:
                self.assertIn(head, text.splitlines())
            if limit >= 512:
                self.assertIn("project_anchors.md#L6-L6", text)
                self.assertIn("本节 #L3-L6", text)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); (root / "project_anchors.md").write_text(md, encoding="utf-8"); wrapped = recovery.load_project_anchors(root)
            self.assertTrue(wrapped.startswith("### 课题基准声明\n\n"))
            self.assertLessEqual(len(wrapped.encode()), recovery.DEFAULT_ANCHOR_BUDGET)
            self.assertIn("project_anchors.md#L6-L6", wrapped)
            self.assertIn("本节 #L3-L6", wrapped)

    def test_chinese_four_section_headings_and_exact_2048_boundary(self) -> None:
        for h_tuple in (core.REQUIRED_ANCHOR_HEADINGS, core.LEGACY_ANCHOR_HEADINGS):
            with self.subTest(h0=h_tuple[0]):
                sec_head = f"---\nactive_batch_id: BATCH-CN-2026\nlast_reorganized_at: 2026-12-25T08:00:00Z\n---\n\n# 课题基准文件\n\n## {h_tuple[0]}\n"
                sec2_body = "\n".join([
                    "- 活跃批次：`BATCH-CN-2026`，主规范见 `docs/spec.md#L10-L48`。",
                    *[f"- 基准索引条目 {k:02d}：指向工作区核心模块 `src/module_{k:02d}.py` 与验证配置 `docs/case_{k:02d}.md`。" for k in range(1, 14)],
                ])
                sec3_body = "- 内部工作表示与回退约定：试算步拒绝时原子回退状态缓冲区，待定系数 `alpha_param = TBD_CALIB`。"; sec4_body = "- [已否决] 支线 `BRANCH-UNSAFE-V1`：无回退原位覆盖污染已提交状态，记录见 `docs/rejected-v1.md`。"
                sec_tail = f"\n\n## {h_tuple[1]}\n{sec2_body}\n\n## {h_tuple[2]}\n{sec3_body}\n\n## {h_tuple[3]}\n{sec4_body}"
                self.assertGreater(len(sec2_body), 600, "第 2 节长度超过 2048//4，用于检验两步保底后三节优先分配"); exact_pad = 2048 - len(sec_head) - len(sec_tail); exact_md = sec_head + "- " + ("原问题定义与未缩放独立终验条件\n- " * 200)[: exact_pad - 2] + sec_tail; self.assertEqual(len(exact_md), 2048); rendered_exact = recovery.format_project_anchors(exact_md, max_chars=2048); self.assertEqual(len(rendered_exact), 2048); self.assertNotIn("尾部已截断", rendered_exact); huge_md = sec_head + ("\n".join(f"- 前提约束条目 {i:03d}：在给定输入信息权限下直接回到未缩放原问题定义核验可行性与残差上界。" for i in range(1, 110))) + sec_tail
                self.assertGreater(len(huge_md), 5000); rendered_huge = recovery.format_project_anchors(huge_md, max_chars=2048); self.assertLessEqual(len(rendered_huge), 2048)
                self.assertIn(f"## {h_tuple[0]}", rendered_huge)
                self.assertIn(f"## {h_tuple[1]}\n{sec2_body}", rendered_huge)
                self.assertIn(f"## {h_tuple[2]}\n{sec3_body}", rendered_huge)
                self.assertIn(f"## {h_tuple[3]}\n{sec4_body}", rendered_huge)
                self.assertRegex(rendered_huge, r"\.cae/project_anchors\.md#L\d+-L\d+")
                for short_budget in (120, 175):
                    rendered_short = recovery.format_project_anchors(huge_md, max_chars=short_budget); self.assertLessEqual(len(rendered_short), short_budget)
                    for h_item in h_tuple:
                        self.assertIn(f"## {h_item}", rendered_short)
                indented_sec2 = " - B1 [x](test_axioms.py)"
                indented_md = f"# 基准\n\n## {h_tuple[0]}\n" + ("- 超长前提项内容用于填满第 1 节预算。\n" * 130) + f"\n## {h_tuple[1]}\n{indented_sec2}\n\n## {h_tuple[2]}\n- 表示\n\n## {h_tuple[3]}\n- 反例\n"
                rendered_indented = recovery.format_project_anchors(indented_md, max_chars=2048)
                self.assertIn(f"## {h_tuple[1]}\n{indented_sec2}\n\n## {h_tuple[2]}", rendered_indented)

    def test_three_client_wire_schema_and_postcompact_retirement(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l1-schema-") as tmp:
            root = Path(tmp).resolve(); state_dir, cwd, rcpt_root, hist_dir = root / "state", root / "proj", root / "rcpts", root / "no-hist"; (cwd / ".cae").mkdir(parents=True)
            (cwd / ".cae" / "project_anchors.md").write_text("# 基准\n\n## 1. 假设\n- 守恒格式\n\n## 2. 批次\n- `B-1`\n\n## 3. 参数\n- `c = TBD`\n\n## 4. 否决\n- `OLD-1`\n", encoding="utf-8")
            env_iso = {"UGUARD_PEER_DEPTH": "0", "CAE_HARNESS_DEPTH": "0", "UGUARD_RECEIPT_STATE_DIR": str(rcpt_root), "UGUARD_HISTORY_STATE_DIR": str(hist_dir), "CODEX_HOME": str(root / "ch")}
            with mock.patch.dict(os.environ, env_iso, clear=False):
                for cli in ("antigravity", "codex", "claude"):
                    rc, out = _invoke_hook_main(cli, "PostCompact", {"session_id": f"{cli}-pc"}, state_dir); self.assertEqual((rc, out), (0, "{}\n"))
                recovery.append_user_prompt(state_dir, "codex-s1", "保持二阶迎风能量稳定"); recovery.append_user_prompt(state_dir, "claude-s1", "核查奇异雅可比单元")
                for cli, sid in (("codex", "codex-s1"), ("claude", "claude-s1")):
                    for src in ("startup", "compact", "resume"):
                        rc, out = _invoke_hook_main(cli, "SessionStart", {"session_id": sid, "source": src, "cwd": str(cwd)}, state_dir); self.assertEqual(rc, 0); obj = json.loads(out); self.assertEqual(set(obj.keys()), {"hookSpecificOutput"}); hso = obj["hookSpecificOutput"]; self.assertEqual(set(hso.keys()), {"hookEventName", "additionalContext"}); self.assertEqual(hso["hookEventName"], "SessionStart"); self.assertIn("`B-1`", hso["additionalContext"])
                        if src in ("compact", "resume"): self.assertIn("本会话用户原话", hso["additionalContext"])
                    self.assertFalse((state_dir / "recovery-context").exists())
                tp = root / "agy_28.jsonl"; rows = [json.dumps({"type": "USER_INPUT", "content": "第1轮：检查网格正交性"}), *(json.dumps({"type": "PLANNER_RESPONSE", "tool_calls": [{"name": f"t_{i}"}]}) for i in range(28)), json.dumps({"type": "PLANNER_RESPONSE", "response": "请确认下一步："})]; tp.write_text("\n".join(rows) + "\n", encoding="utf-8"); rc_pi, out_pi = _invoke_hook_main("antigravity", "PreInvocation", {"conversationId": "agy-p1", "workspacePaths": [str(cwd)], "transcriptPath": str(tp), "invocationNum": 0, "lastUserInput": "检查网格正交性"}, state_dir)
                self.assertEqual(rc_pi, 0); obj_pi = json.loads(out_pi); self.assertEqual(set(obj_pi.keys()), {"injectSteps"}); self.assertIn("`B-1`", obj_pi["injectSteps"][0]["systemMessage"]["systemMessage"]); rc_pi2, out_pi2 = _invoke_hook_main("antigravity", "PreInvocation", {"conversationId": "agy-p1", "workspacePaths": [str(cwd)], "transcriptPath": str(tp), "invocationNum": 0, "lastUserInput": "继续核查边界层"}, state_dir); self.assertEqual((rc_pi2, out_pi2), (0, "{}\n"))
                rc_st, out_st = _invoke_hook_main("antigravity", "Stop", {"conversationId": "agy-p1", "workspacePaths": [str(cwd)], "transcriptPath": str(tp), "stepCount": 28, "finalModelOutput": "请确认下一步："}, state_dir); self.assertEqual((rc_st, out_st), (0, "{}\n")); rdir = core.local_state_receipt_dir(cwd, create=True); assert rdir is not None; (rdir / "20261225_100000_rcpt-veto-99.final.json").write_text(json.dumps({"receipt_id": "rcpt-veto-99", "review_decision_token": "REJECT", "exit_code": 2, "summary": "发现通量雅可比符号反转。"}), encoding="utf-8")
                with tp.open("a", encoding="utf-8") as fp:
                    fp.write(json.dumps({"type": "CHECKPOINT", "step_index": 64}) + "\n")
                rc_cp, out_cp = _invoke_hook_main("antigravity", "PreInvocation", {"conversationId": "agy-p1", "workspacePaths": [str(cwd)], "transcriptPath": str(tp), "invocationNum": 1}, state_dir); self.assertEqual(rc_cp, 0); cp_txt = json.loads(out_cp)["injectSteps"][0]["systemMessage"]["systemMessage"]; self.assertTrue(cp_txt.startswith(recovery.RECEIPT_ALERT_MARKER))
                self.assertLess(cp_txt.index("rcpt-veto-99"), cp_txt.index("### 课题基准声明"))
                self.assertIn("继续核查边界层", cp_txt)

    def test_stop_real_fields_and_oversize_prefix(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(
            os.environ, {"UGUARD_PEER_DEPTH": "0", "CAE_HARNESS_DEPTH": "0", "GEMINI_HOME": tmp}
        ):
            root = Path(tmp); state = root / "state"
            payload = {"sessionId": "stop-real", "workspacePaths": [tmp], "executionNum": 3,
                       "terminationReason": "DONE", "fullyIdle": False, "continuationActive": True}
            with (
                mock.patch.object(uguard_hook, "_history_config_enabled", return_value=True),
                mock.patch.object(uguard_hook, "_find_history_cli", return_value=root / "cae_history.py"),
                mock.patch.object(uguard_hook, "_spawn_detached_on_stop", return_value=SimpleNamespace(pid=0)) as spawn,
                mock.patch.object(uguard_hook.time, "time", return_value=1000),
            ):
                for change in ({}, {"executionNum": 4}, {"terminationReason": "USER_CANCELED"},
                               {"fullyIdle": True}, {"continuationActive": False}):
                    payload.update(change); self.assertTrue(uguard_hook._trigger_history_stop("antigravity", payload, state_dir=state)); self.assertFalse(uguard_hook._trigger_history_stop("antigravity", payload, state_dir=state))
                huge = "测" * (uguard_hook._MAX_HOOK_STDIN_BYTES // 3 + 1)
                oversized = {"nested": {"sessionId": "wrong"}, **payload, "sessionId": "stop-large",
                             "finalModelOutput": huge}
                self.assertEqual(_invoke_hook_main("antigravity", "Stop", oversized, state), (0, "{}\n")); self.assertEqual(spawn.call_count, 6); cmd = spawn.call_args.args[0]; self.assertIn("--session-id=stop-large", cmd); self.assertIn("--cwd=" + str(core.strip_win_extended_drive(Path(tmp))), cmd); self.assertNotIn("--session-id=wrong", cmd); sub = {"agentId": "child", **oversized, "sessionId": "child-stop"}; self.assertEqual(_invoke_hook_main("antigravity", "Stop", sub, state), (0, "{}\n"))
                injected = {**oversized, "sessionId": "injected", "terminationReason": "INJECTED_RESPONSE"}; self.assertEqual(_invoke_hook_main("antigravity", "Stop", injected, state), (0, "{}\n")); self.assertEqual(spawn.call_count, 6); self.assertEqual(uguard_hook._stop_prefix(b'{"body":{"sessionId":"wrong"},"output":"...'), {}); self.assertEqual(uguard_hook._stop_prefix(b'{"sessionId":"a","sessionId":"b","output":"...'), {})

    def test_windows_breakaway_job_fallback_and_single_instance_on_stop(self) -> None:
        cmd = ["python.exe", "-I", "-B", "-X", "utf8", "cae_history.py", "on-stop"]; primary_expected = uguard_hook._WIN_CREATE_BREAKAWAY_FROM_JOB | uguard_hook._WIN_CREATE_NEW_PROCESS_GROUP | uguard_hook._WIN_DETACHED_PROCESS; fallback_expected = uguard_hook._WIN_CREATE_NEW_PROCESS_GROUP | uguard_hook._WIN_DETACHED_PROCESS
        with (mock.patch.object(uguard_hook.os, "name", "nt"), mock.patch.object(uguard_hook.subprocess, "Popen") as mp_ok):
            mp_ok.return_value = SimpleNamespace(pid=43210); proc = uguard_hook._spawn_detached_on_stop(cmd); self.assertIsNotNone(proc); mp_ok.assert_called_once_with(cmd, creationflags=primary_expected, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)
        win_err5 = PermissionError(errno.EACCES, "Access is denied")
        win_err5.winerror = 5  # type: ignore[attr-defined]
        fallback_proc = SimpleNamespace(pid=43211)
        with (mock.patch.object(uguard_hook.os, "name", "nt"), mock.patch.object(uguard_hook.subprocess, "Popen", side_effect=[win_err5, fallback_proc]) as mp_fb):
            proc = uguard_hook._spawn_detached_on_stop(cmd); self.assertIs(proc, fallback_proc); self.assertEqual(mp_fb.call_count, 2); self.assertEqual(mp_fb.call_args_list[0].kwargs["creationflags"], primary_expected); self.assertEqual(mp_fb.call_args_list[1].kwargs["creationflags"], fallback_expected)
        with tempfile.TemporaryDirectory(prefix="test-l1-onstop-") as tmp:
            root = Path(tmp).resolve(); state_dir, ws, hist_dir = root / "state", root / "workspace", root / "hist"; ws.mkdir(); hist_dir.mkdir(); (hist_dir / "config.json").write_text('{"enabled": true}\n', encoding="utf-8"); fake_cli = root / "cae_history.py"
            fake_cli.write_text("# stub\n", encoding="utf-8")
            if os.name != "nt":
                os.chmod(root, 0o755); os.chmod(fake_cli, 0o755)
            plugin_root = uguard_hook.HOOKS_DIR.parent; env_iso = {"UGUARD_PEER_DEPTH": "0", "CAE_HARNESS_DEPTH": "0", "UGUARD_HISTORY_STATE_DIR": str(hist_dir), "GEMINI_HOME": str(root / "isolated-gemini")}
            with (mock.patch.dict(os.environ, env_iso, clear=False), mock.patch.object(uguard_hook, "_find_history_cli", return_value=fake_cli), mock.patch.object(uguard_hook.os, "getcwd", return_value=str(plugin_root)), mock.patch.object(uguard_hook, "_spawn_detached_on_stop") as mock_spawn):
                self.assertFalse(uguard_hook._trigger_history_stop("antigravity", {"sessionId": "agy-plug"}, state_dir=state_dir)); mock_spawn.assert_not_called(); picked_ws = transcript.resolve_workspace_cwd({"workspacePaths": ["../unsafe", str(root / "missing_ws"), str(plugin_root), str(ws)]}, plugin_root=plugin_root); self.assertEqual(picked_ws, core.strip_win_extended_drive(ws)); mock_spawn.return_value = SimpleNamespace(pid=os.getpid()); p_stop = {"sessionId": "agy-live", "workspacePaths": [str(ws)], "stepCount": 4, "finalModelOutput": "完成"}
                self.assertTrue(uguard_hook._trigger_history_stop("antigravity", p_stop, state_dir=state_dir)); self.assertEqual(mock_spawn.call_count, 1); p_stop_next = {**p_stop, "stepCount": 5}; self.assertFalse(uguard_hook._trigger_history_stop("antigravity", p_stop_next, state_dir=state_dir)); self.assertEqual(mock_spawn.call_count, 1)
                for sid in ("QATest", "qatest"):
                    self.assertTrue(uguard_hook._trigger_history_stop("antigravity", dict(p_stop, sessionId=sid), state_dir=state_dir))
                meta = state_dir / "on_stop" / "antigravity_agy-live.json"; meta.write_text('{"wall":null}', encoding="utf-8"); self.assertTrue(uguard_hook._trigger_history_stop("antigravity", p_stop_next, state_dir=state_dir)); self.assertIs(type(json.loads(meta.read_bytes())["wall"]), float)
        if os.name == "nt":
            with subprocess.Popen([sys.executable, "-I", "-B", "-c", "raise SystemExit(259)"]) as child:
                self.assertEqual(child.wait(timeout=10), 259); self.assertFalse(recovery._is_pid_alive(child.pid))

    def test_posix_uid_zero_privilege_escalation_blocked(self) -> None:
        script = Path("/opt/uguard/skills/cae-history/scripts/cae_history.py"); _fake_stat = lambda uid, mode: SimpleNamespace(st_uid=uid, st_mode=mode)
        cases = (
            (0, 1000, stat.S_IFREG | 0o755, 0, stat.S_IFDIR | 0o755, False), (0, 0, stat.S_IFREG | 0o775, 0, stat.S_IFDIR | 0o755, False),
            (0, 0, stat.S_IFREG | 0o757, 0, stat.S_IFDIR | 0o755, False), (0, 0, stat.S_IFREG | 0o755, 1000, stat.S_IFDIR | 0o755, False),
            (0, 0, stat.S_IFREG | 0o755, 0, stat.S_IFDIR | 0o777, False), (0, 0, stat.S_IFREG | 0o755, 0, stat.S_IFDIR | 0o755, True),
            (1000, 1000, stat.S_IFREG | 0o755, 1000, stat.S_IFDIR | 0o700, True), (1000, 0, stat.S_IFREG | 0o755, 0, stat.S_IFDIR | 0o755, True),
            (1000, 1001, stat.S_IFREG | 0o755, 1000, stat.S_IFDIR | 0o755, False), (1000, 1000, stat.S_IFLNK | 0o755, 1000, stat.S_IFDIR | 0o755, False),
        )
        for euid, f_uid, f_mode, d_uid, d_mode, expected in cases:
            with self.subTest(euid=euid, f_uid=f_uid, f_mode=oct(f_mode), d_uid=d_uid, d_mode=oct(d_mode)):
                stats = [_fake_stat(f_uid, f_mode), _fake_stat(d_uid, d_mode)]
                with (mock.patch.object(uguard_hook.os, "name", "posix"), mock.patch.object(uguard_hook.os, "geteuid", create=True, return_value=euid), mock.patch.object(Path, "lstat", side_effect=stats)):
                    self.assertIs(uguard_hook._verify_posix_script_ownership(script), expected)

    def test_posix_live_fs_script_ownership(self) -> None:
        if os.name == "nt":
            self._platform_skip("Windows NTFS 不具备 POSIX uid/0o022 权限位语义")
        with tempfile.TemporaryDirectory(prefix="test-l1-posix-own-") as tmp:
            pdir = Path(tmp) / "scripts"; pdir.mkdir(mode=0o755); os.chmod(pdir, 0o755)
            script = pdir / "cae_history.py"; script.write_text("# ok\n", encoding="utf-8"); os.chmod(script, 0o755)
            self.assertTrue(uguard_hook._verify_posix_script_ownership(script)); os.chmod(script, 0o777); self.assertFalse(uguard_hook._verify_posix_script_ownership(script)); os.chmod(script, 0o755); os.chmod(pdir, 0o777); self.assertFalse(uguard_hook._verify_posix_script_ownership(script))

    def test_antigravity_product_log_dirs_subagent_and_session_isolation(self) -> None:
        for prod in ("antigravity", "antigravity-cli", "antigravity-ide"):
            sample = f"/workspace/.gemini/{prod}/brain/sess-101/.system_generated/logs/transcript.jsonl"; self.assertTrue(transcript.is_antigravity_session_log_path(sample), prod)
        with tempfile.TemporaryDirectory(prefix="test-l1-agy-dirs-") as tmp:
            root = Path(tmp).resolve(); state_dir = root / "state"; gem_home = root / ".gemini"
            for idx, prod in enumerate(("antigravity", "antigravity-cli", "antigravity-ide"), start=1):
                sid = f"agy-prod-{idx}"; tp = gem_home / prod / "brain" / sid / ".system_generated" / "logs" / "transcript.jsonl"; tp.parent.mkdir(parents=True, exist_ok=True); tp.write_text(json.dumps({"type": "USER_INPUT", "sessionId": sid, "content": f"来自 {prod} 的指令"}) + "\n", encoding="utf-8"); found = transcript.resolve_payload_transcript_path({"sessionId": sid, "hookEventName": "SessionStart"}, client="antigravity", gemini_home=gem_home); self.assertEqual(found, core.strip_win_extended_drive(tp))
            with mock.patch.dict(os.environ, {"UGUARD_PEER_DEPTH": "1"}, clear=False):
                self.assertEqual(_invoke_hook_main("codex", "UserPromptSubmit", {"session_id": "s1", "prompt": "x"}, state_dir), (0, "{}\n"))
            sub_pay = {"conversationId": "sub-1", "rootConversationId": "root-1", "lastUserInput": "内部子任务"}
            with mock.patch.dict(os.environ, {"UGUARD_PEER_DEPTH": "0", "CAE_HARNESS_DEPTH": "0"}, clear=False):
                self.assertEqual(uguard_hook.dispatch("antigravity", "PreInvocation", sub_pay, state_dir), {}); self.assertEqual(uguard_hook.dispatch("antigravity", "Stop", sub_pay, state_dir), {})
            for sid, text, cp_step in (("sess_alpha", "仅处理甲分区", 7), ("SESS_ALPHA", "仅处理乙分区", 19)):
                self.assertTrue(recovery.append_user_prompt(state_dir, sid, text)); recovery.save_phase_anchor_state(state_dir, sid, {"last_checkpoint_step": cp_step})
            for sid, text, cp_step in (("sess_alpha", "仅处理甲分区", 7), ("SESS_ALPHA", "仅处理乙分区", 19)):
                self.assertEqual([r["content"] for r in recovery.load_recorded_user_words(state_dir, sid)], [text]); st = recovery.load_phase_anchor_state(state_dir, sid); self.assertEqual(st["session_id"], sid); self.assertEqual(st["last_checkpoint_step"], cp_step)

    def test_codex_zstd_sqlite_shards_cursor_and_credential_masking(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l1-codex-zst-") as tmp, mock.patch.dict(os.environ, {"CODEX_HOME": str(Path(tmp).resolve() / ".codex")}):
            root = Path(tmp).resolve(); state_dir = root / "state"; codex_home = root / ".codex"; sess_dir = codex_home / "sessions" / "2026" / "12"; sess_dir.mkdir(parents=True); s1 = sess_dir / "rollout-2026-12-25T08-00-00-thr-zst.jsonl.zst"; s2 = sess_dir / "rollout-2026-12-25T09-00-00-thr-zst_ep2.jsonl"
            with zstd.open(s1, "wb") as zfp:
                zfp.write((json.dumps({"type": "event_msg", "thread_id": "thr-zst", "payload": {"type": "user_message", "message": "第一轮：核对离散质量守恒"}}) + "\n").encode("utf-8"))
            s2.write_text("\n".join([
                json.dumps({"type": "event_msg", "thread_id": "thr-zst", "payload": {"type": "user_message", "message": "第一轮：核对离散质量守恒"}}),
                json.dumps({"type": "event_msg", "thread_id": "thr-zst_ep2", "payload": {"type": "user_message", "message": "第二轮：检查高马赫数激波正性"}}),
            ]) + "\n", encoding="utf-8")
            merged_words = recovery.resolve_user_words({"session_id": "thr-zst", "transcript_path": str(s2)}, client="codex", state_dir=state_dir); self.assertEqual([w["content"] for w in merged_words], ["第一轮：核对离散质量守恒", "第二轮：检查高马赫数激波正性"])
            for w in merged_words:
                self.assertNotEqual(w.get("source"), "两处同文"); self.assertNotIn("order_uncertain", w)
            with zstd.open(s1, "ab") as zfp:
                zfp.write((json.dumps(dict(type="USER_INPUT", thread_id="thr-zst", content="压缩分片独有")) + "\n").encode())
            self.assertIn("压缩分片独有", [w["content"] for w in transcript.extract_user_words_from_jsonl(s1, "thr-zst")]); merged = recovery.resolve_user_words({"session_id": "thr-zst", "transcript_path": str(s2)}, client="codex", state_dir=state_dir); self.assertIn("压缩分片独有", [w["content"] for w in merged]); db = codex_home / "thread_history_1.sqlite"
            with contextlib.closing(sqlite3.connect(db)) as conn:
                conn.execute("PRAGMA journal_mode=WAL"); conn.execute("CREATE TABLE thread_items (thread_id TEXT, rollout_ordinal INTEGER, item_json TEXT)"); conn.execute("INSERT INTO thread_items VALUES (?, ?, ?)", ("thr-sql", 1, json.dumps({"type": "event_msg", "payload": {"type": "user_message", "message": "验证网格加密二阶收敛"}}))); conn.commit()
            mtime_before = db.stat().st_mtime_ns; sql_words = transcript.extract_codex_sqlite_user_words("thr-sql", codex_home=codex_home); self.assertEqual([w["content"] for w in sql_words], ["验证网格加密二阶收敛"]); self.assertEqual(db.stat().st_mtime_ns, mtime_before); inc_tp = root / "inc.jsonl"; inc_tp.write_text("\n".join([json.dumps({"type": "USER_INPUT", "content": "核对通量"}), json.dumps({"type": "CHECKPOINT", "step_index": 12})]) + "\n", encoding="utf-8"); a1 = transcript.inspect_turn_activity(inc_tp)
            self.assertEqual((a1["user_turn_count"], a1["latest_checkpoint_step"]), (1, 12))
            with mock.patch.object(Path, "open", side_effect=AssertionError("未变化文件不应重读")):
                a_cached = transcript.inspect_turn_activity(inc_tp, prev_cursor=a1)
            self.assertEqual(a_cached["latest_checkpoint_step"], 12); inc_tp.write_text(json.dumps({"type": "USER_INPUT", "content": "重置后首轮"}) + "\n", encoding="utf-8"); a_reset = transcript.inspect_turn_activity(inc_tp, prev_cursor=a1); self.assertTrue(a_reset["cursor_reset"]); self.assertEqual(a_reset["latest_checkpoint_step"], -1); fake_sk, fake_ghp = "sk-" + ("A9b8" * 7), "ghp_" + ("K7m2" * 9); fake_pem = "-----BEGIN" + " RSA PRIVATE KEY-----\nMIIBOgIBAAJBA\n-----END" + " RSA PRIVATE KEY-----"
            raw_sec = f"令牌 {fake_sk} 与 {fake_ghp}，私钥 {fake_pem}，连接 https://solver:MyS3cret!@db.internal:5432/cfd --api-key SuperTok99 同时保留类型注解 password: str 与公式 p_inf = 1e5。"; masked = recovery.mask_sensitive_user_text(raw_sec)
            for bad_tok in (fake_sk, fake_ghp, "MIIBOgIBAAJBA", "MyS3cret!", "SuperTok99"): self.assertNotIn(bad_tok, masked)
            self.assertIn("password: str", masked); self.assertIn("p_inf = 1e5", masked); fake_proj_sk, sid_mask = "sk-proj-" + ("M8n7" * 6), "sess_prompt_disk_mask"; self.assertTrue(recovery.append_user_prompt(state_dir, sid_mask, f"请排查密钥{fake_proj_sk}在配置中的引用")); disk_jsonl = state_dir / "user-words" / f"{sid_mask}.jsonl"; self.assertTrue(disk_jsonl.is_file()); raw_disk_bytes = disk_jsonl.read_bytes(); self.assertNotIn(fake_proj_sk.encode("utf-8"), raw_disk_bytes); self.assertIn(recovery.REDACTED_SECRET_TOKEN.encode("utf-8"), raw_disk_bytes)

    def test_private_key_masking_per_record(self) -> None:
        mask, tag = recovery.mask_sensitive_user_text, recovery.REDACTED_SECRET_TOKEN
        for label in ("openssh private key", "PGP PRIVATE KEY BLOCK", "RSA-PSS SHA-256 PRIVATE KEY"):
            block = f"-----begin {label}-----\nhidden\n-----end {label.upper()}-----"; self.assertEqual(mask(f"前文{block}后文"), f"前文{tag}后文")
        broken = "-----BEGIN" + " RSA PRIVATE KEY-----\nhidden\n-----END EC PRIVATE KEY-----\nhidden-tail"; marker = tag + "[UNCLOSED_PRIVATE_KEY]"; self.assertEqual(mask(broken + "\n-----END RSA PRIVATE KEY-----"), tag)
        window = recovery._format_user_window([
            {"source": "--token=hidden", "question": broken, "content": "首轮" + broken},
            {"content": "独立后轮"},
        ], 1024)
        self.assertIn("首轮" + marker, window); self.assertEqual(window.count(marker), 2); self.assertIn("独立后轮", window); self.assertNotIn("hidden", window); receipts = [{"receipt_id": broken, "target": "--secret=hidden", "exit_code": 5, "summary": "保留摘要"}]
        for text in (recovery.build_top_receipt_alert(receipts), recovery._format_receipts_section(receipts, [broken])):
            self.assertIn(marker, text); self.assertIn("保留摘要", text); self.assertNotIn("hidden", text)

    def test_credential_masking_and_python_annotations(self) -> None:
        mask, tag = recovery.mask_sensitive_user_text, recovery.REDACTED_SECRET_TOKEN
        for prefix in ("Authorization: Bearer ", "Bearer "):
            self.assertEqual(mask(prefix + "Ab9-" * 4), prefix + tag)
        short = "Bearer " + "x" * 15; self.assertEqual(mask(short), short); options = ("api-key", "token", "password", "secret", "client-secret", "access-token")
        for name in options:
            for sep in ("=", " "):
                prefix = f"--{name}{sep}"; self.assertEqual(mask(prefix + "demo"), prefix + tag)
        query = "?token=demo&api_key=demo&password=demo&secret=demo&access_token=demo&client_secret=demo&keep=1#ok"
        self.assertEqual(mask(query), query.replace("demo", tag))
        hints = ("password: typing.Optional[str]", "password: tuple[str, int]", "password: str | None",
                 "passwd: Annotated[str, ...]", "password: Sequence[str]")
        for hint in hints:
            self.assertEqual(mask(hint), hint); self.assertEqual(mask(f"`{hint}`"), f"`{hint}`")
        for pair in ('"password": "MySecret"', "password=MySecret", "password: MyS3cret!99"):
            self.assertEqual(mask(pair), pair.replace("MySecret", tag).replace("MyS3cret!99", tag))

    def test_password_annotation_boundaries_and_sshpass(self) -> None:
        mask, tag = recovery.mask_sensitive_user_text, recovery.REDACTED_SECRET_TOKEN
        for value in (
            "pass:S3cret!99", "str=MyS3cret!99", "str = 'MyS3cret!99'",
            "int|MyS3cret!99", "pass`S3cret!99",
        ):
            with self.subTest(value=value):
                self.assertEqual(mask("password: " + value), "password: " + tag)
        self.assertEqual(mask("执行sshpass -p Secret"), "执行sshpass -p " + tag); signature = "def f(password: typing.Optional[str] = None, passwd: tuple[str, int] | None = None)"; self.assertEqual(mask(signature), signature)

    def test_password_quoted_token_boundaries(self) -> None:
        mask, tag = recovery.mask_sensitive_user_text, recovery.REDACTED_SECRET_TOKEN
        for text in (
            "password: Optional[str]`S3cret!99",
            "`password: str | None`S3cret!99",
            "password: int | pass`S3cret!99",
            "password: str = `S3cret!99",
            'password: str = "S3cret!99',
        ):
            with self.subTest(text=text):
                masked = mask(text); self.assertNotIn("S3cret", masked); self.assertEqual(masked, text[:text.index(": ") + 2] + tag)
        for quote in ("'", '"', "`"):
            with self.subTest(quote=quote):
                self.assertEqual(mask(f"password: str = {quote}a b{quote}S3cret!99)， 后文"), f"password: {tag})， 后文"); self.assertEqual(mask(f"password: str = {quote}a b S3cret!99\r\n下行"), f"password: {tag}\r\n下行"); self.assertEqual(mask(f"password={quote}a b{quote}S3cret!99 后文"), f"password={tag} 后文"); self.assertEqual(mask(f"password: {quote}a b S3cret!99\n下行"), f"password: {tag}\n下行")
        self.assertEqual(mask('password="a",passwd="b"'), f'password="{tag}",passwd="{tag}"'); example = "保留 `password: str | None` 与 def f(password: Optional[str] = None):"; self.assertEqual(mask(example), example)
        for sep in ",.;:!?，。；：！？、)]}":
            hint = f"`password: str`{sep}后文"; self.assertEqual(mask(hint), hint)

    def test_credentials_after_chinese_text(self) -> None:
        mask, tag = recovery.mask_sensitive_user_text, recovery.REDACTED_SECRET_TOKEN; self.assertEqual(mask("请求Bearer Tok_Abcdef1234567890"), "请求Bearer " + tag); self.assertEqual(mask("参数--api-key=Key_9876543210abcdef"), "参数--api-key=" + tag); self.assertEqual(mask("地址https://api.local/run?token=UrlTok_123456789"), "地址https://api.local/run?token=" + tag)

    def test_compaction_and_saturation_recovery_coordinator_duty_reminder(self) -> None:
        jd = json.dumps; ac = lambda o: json.loads(o)["hookSpecificOutput"]["additionalContext"]; sm = lambda o: json.loads(o)["injectSteps"][0]["systemMessage"]["systemMessage"]
        with tempfile.TemporaryDirectory(prefix="test-l1-coord-duty-") as tmp:
            root = Path(tmp).resolve(); state_dir, cwd, agy_tp, agy_sid, codex_tp, codex_sid = root / "state", root / "proj", root / "agy_sat.jsonl", "agy-coord-sat", root / "codex_sat.jsonl", "codex-sat-1"; hm = lambda c, e, p: _invoke_hook_main(c, e, p, state_dir); (cwd / ".cae").mkdir(parents=True)
            (cwd / ".cae" / "project_anchors.md").write_text("# 基准\n\n## 一、研究命题与前提假设\n- 守恒检验\n\n## 二、当前数据批次与基准文件索引\n- `B-2026`\n\n## 三、工作表示、实现约定与适用边界\n- 状态回退\n\n## 四、已否决方案与待抽提反例\n- `OLD-X`\n", encoding="utf-8")
            env_iso = {"UGUARD_PEER_DEPTH": "0", "CAE_HARNESS_DEPTH": "0", "UGUARD_RECEIPT_STATE_DIR": str(root / "rcpts"), "UGUARD_HISTORY_STATE_DIR": str(root / "no-hist"), "CODEX_HOME": str(root / "ch")}
            with mock.patch.dict(os.environ, env_iso, clear=False):
                rc_st, out_st = hm("codex", "SessionStart", {"session_id": "codex-coord-1", "source": "startup", "cwd": str(cwd)}); self.assertEqual(rc_st, 0); startup_ctx = ac(out_st); self.assertIn("`B-2026`", startup_ctx); self.assertNotIn("禁止亲自循环编辑大文件", startup_ctx); self.assertEqual(hm("codex", "UserPromptSubmit", {"session_id": "codex-coord-1", "cwd": str(cwd), "prompt": "核查通量模块行号"}), (0, "{}\n"))
                for src in ("compact", "resume"):
                    rc_cp, out_cp = hm("codex", "SessionStart", {"session_id": "codex-coord-1", "source": src, "cwd": str(cwd)}); self.assertEqual(rc_cp, 0); cp_ctx = ac(out_cp); self.assertIn("禁止亲自循环编辑大文件", cp_ctx); self.assertIn("短分片委派子代理", cp_ctx)
                recovery.save_phase_anchor_state(state_dir, agy_sid, {"anchors_injected": True}); agy_tp.write_text("\n".join([jd({"type": "USER_INPUT", "sessionId": agy_sid, "content": "首轮现场核查"}), jd({"type": "PLANNER_RESPONSE", "sessionId": agy_sid, "inputTokens": 380000, "tool_calls": [{"name": "read_file"}]})]) + "\n", encoding="utf-8"); rc_a0, out_a0 = hm("antigravity", "PreInvocation", {"conversationId": agy_sid, "workspacePaths": [str(cwd)], "transcriptPath": str(agy_tp), "invocationNum": 0, "lastUserInput": "首轮现场核查"})
                self.assertEqual(rc_a0, 0); msg_a0 = json.loads(out_a0)["injectSteps"][0]["systemMessage"]; self.assertEqual(msg_a0["systemMessage"], ""); self.assertIn("user-guard 会话提醒", msg_a0["metadata"]["user_markdown"])
                with agy_tp.open("a", encoding="utf-8") as fp: fp.write(jd({"type": "CHECKPOINT", "sessionId": agy_sid, "step_index": 10}) + "\n" + jd({"type": "CHECKPOINT", "sessionId": agy_sid, "step_index": 20}) + "\n")
                rc_acp, out_acp = hm("antigravity", "PreInvocation", {"conversationId": agy_sid, "workspacePaths": [str(cwd)], "transcriptPath": str(agy_tp), "invocationNum": 1}); self.assertEqual(rc_acp, 0); msg_acp = json.loads(out_acp)["injectSteps"][0]["systemMessage"]; self.assertIn("禁止亲自循环编辑大文件", msg_acp["systemMessage"]); self.assertIn("短分片委派子代理", msg_acp["systemMessage"]); self.assertIn("已压缩 2 次", msg_acp["metadata"]["user_markdown"])
                codex_tp.write_text(jd({"type": "USER_INPUT", "session_id": codex_sid, "content": "执行长回归检查"}) + "\n" + jd({"type": "event_msg", "thread_id": codex_sid, "payload": {"type": "token_count", "info": {"last_token_usage": {"input_tokens": 370000}}}}) + "\n", encoding="utf-8"); recovery.save_phase_anchor_state(state_dir, codex_sid, {"anchors_injected": True}); rc_cs, out_cs = hm("codex", "UserPromptSubmit", {"session_id": codex_sid, "cwd": str(cwd), "transcript_path": str(codex_tp), "prompt": "继续排查"})
                self.assertEqual(rc_cs, 0); sat_ctx = ac(out_cs); self.assertIn(recovery.SESSION_HEALTH_MARKER, sat_ctx); self.assertIn("禁止亲自循环编辑大文件", sat_ctx)
                for case, call_start, mid_rcpt, test_compact in (
                    ("a_session_start_dedup", True, None, False), ("b_direct_preinv_dedup", False, None, False),
                    ("c_changed_alert_reinject", True, {"receipt_id": "rcpt-c2", "compaction_detected": True, "exit_code": 5, "summary": "有损压缩"}, False),
                    ("d_compact_and_checkpoint_recover", True, None, True),
                ):
                    with self.subTest(case=case):
                        ws_na, tp_na, agy_id, cdx_id = root / f"na_{case}", root / f"tp_{case}.jsonl", f"agy-{case}", f"cdx-{case}"; ws_na.mkdir(); tp_na.write_text(jd({"type": "USER_INPUT", "sessionId": agy_id, "step_index": 1, "content": f"指令-{case}"}) + "\n", encoding="utf-8"); self.assertFalse((ws_na / ".cae" / "project_anchors.md").exists()); rdir_na, r1_id = core.local_state_receipt_dir(ws_na, create=True), f"rcpt-{case[:1]}1"; assert rdir_na is not None
                        (rdir_na / f"20261229_090000_{r1_id}.final.json").write_text(jd({"receipt_id": r1_id, "verdict": "REJECT", "summary": "否决基线"}), encoding="utf-8"); agy_base = {"conversationId": agy_id, "workspacePaths": [str(ws_na)], "transcriptPath": str(tp_na), "invocationNum": 0, "lastUserInput": f"指令-{case}"}
                        if call_start:
                            rc_s1, out_s1 = hm("antigravity", "SessionStart", {"conversationId": agy_id, "workspacePaths": [str(ws_na)]}); rc_s2, out_s2 = hm("codex", "SessionStart", {"session_id": cdx_id, "source": "startup", "cwd": str(ws_na)}); self.assertEqual((rc_s1, rc_s2), (0, 0)); self.assertIn(r1_id, sm(out_s1)); self.assertIn(r1_id, ac(out_s2)); self.assertFalse(recovery.load_phase_anchor_state(state_dir, agy_id)["anchors_injected"])
                            self.assertEqual(hm("codex", "UserPromptSubmit", {"session_id": cdx_id, "cwd": str(ws_na), "prompt": "首轮跟进"}), (0, "{}\n"))
                        else:
                            rc_p0, out_p0 = hm("antigravity", "PreInvocation", agy_base); self.assertEqual(rc_p0, 0); self.assertIn(r1_id, sm(out_p0))
                        self.assertEqual(hm("antigravity", "PreInvocation", agy_base), (0, "{}\n")); self.assertEqual(hm("antigravity", "PreInvocation", {**agy_base, "isAsyncWakeup": True, "wakeupReason": "SUBAGENT_COMPLETED"}), (0, "{}\n"))
                        if mid_rcpt is not None:
                            (rdir_na / f"20261229_090500_{mid_rcpt['receipt_id']}.final.json").write_text(jd(mid_rcpt), encoding="utf-8"); rc_m, out_m = hm("antigravity", "PreInvocation", agy_base); rc_cm, out_cm = hm("codex", "UserPromptSubmit", {"session_id": cdx_id, "cwd": str(ws_na), "prompt": "中途新告警"}); self.assertEqual((rc_m, rc_cm), (0, 0)); self.assertIn(mid_rcpt["receipt_id"], sm(out_m)); self.assertIn(mid_rcpt["receipt_id"], ac(out_cm)); self.assertEqual(hm("antigravity", "PreInvocation", agy_base), (0, "{}\n"))
                            self.assertEqual(hm("codex", "UserPromptSubmit", {"session_id": cdx_id, "cwd": str(ws_na), "prompt": "中途次轮"}), (0, "{}\n"))
                        if test_compact:
                            with tp_na.open("a", encoding="utf-8") as fp: fp.write(jd({"type": "CHECKPOINT", "sessionId": agy_id, "step_index": 9}) + "\n")
                            rc_ck, out_ck = hm("antigravity", "PreInvocation", {**agy_base, "invocationNum": 1}); self.assertEqual(rc_ck, 0); self.assertIn(r1_id, sm(out_ck)); self.assertEqual(hm("antigravity", "PreInvocation", agy_base), (0, "{}\n")); (rdir_na / "20261229_091000_rcpt-d2.final.json").write_text(jd({"receipt_id": "rcpt-d2", "verdict": "REJECT", "summary": "压缩前新否决"}), encoding="utf-8"); rc_cc, out_cc = hm("codex", "SessionStart", {"session_id": cdx_id, "source": "compact", "cwd": str(ws_na)})
                            self.assertEqual(rc_cc, 0); self.assertIn("rcpt-d2", ac(out_cc)); self.assertEqual(hm("codex", "UserPromptSubmit", {"session_id": cdx_id, "cwd": str(ws_na), "prompt": "压缩后继续"}), (0, "{}\n"))

    _DROW = '{"type":"SYSTEM_MESSAGE","step_index":0,"content":"[Message] timestamp=2026-12-29T16:00:00Z sender=00000000-0000-4000-8000-000000000001 content=d"}\n'

    def _a(self)->Any: return self.assertEqual,self.assertIn,self.assertNotIn,self.assertTrue,self.assertFalse,self.assertIs
    def _env(self,name:str="c")->Any:
     if _prev:=getattr(self,"_es",None): _prev()
     _td=tempfile.TemporaryDirectory();self.addCleanup(_td.cleanup);cd=Path(_td.name).resolve()/name;st,ws,_rcd,_gm,ch=(cd/k for k in("st","ws","rc","gm","ch"));ws.mkdir(parents=True,exist_ok=True);ch.mkdir(parents=True,exist_ok=True);jd,_rc=json.dumps,recovery;_flt=lambda d:{k:v for k,v in d.items()if v is not None};wt=lambda p,s:p.write_text(s,encoding="utf-8",newline="\n");zc=lambda x:zstd.compress(x.encode()if isinstance(x,str)else x)
     _p=mock.patch.dict(os.environ,{"UGUARD_PEER_DEPTH":"0","CAE_HARNESS_DEPTH":"0","UGUARD_RECEIPT_STATE_DIR":str(_rcd),"GEMINI_HOME":str(_gm),"CODEX_HOME":str(ch)});_p.start()
     def _sp()->None:
      if getattr(self,"_es",None)is _sp: self._es=None;_p.stop()
     self._es=_sp;self.addCleanup(_sp);lpa,luw=_rc.load_phase_anchor_state,_rc.load_recorded_user_words
     ap=lambda s,w=ws,t=None,r=None,*,src=None,inv=None,lu=None,ad=None,ib=None,**k:{**_flt({"conversationId":s,"workspacePaths":[str(w)],"transcriptPath":str(t)if t else None,"recent_subagent_receipts":r,"source":src or None,"invocationNum":inv,"lastUserInput":lu,"artifactDirectoryPath":str(ad)if ad else None,"injection_budget_chars":ib}),**k}
     cp=lambda s,w=ws,t=None,r=None,*,src=None,pr=None,ib=None,**k:{**_flt({"session_id":s,"cwd":str(w),"transcript_path":str(t)if t else None,"recent_subagent_receipts":r,"source":src or None,"prompt":pr,"injection_budget_chars":ib}),**k}
     rj=lambda i,s,*,ec=None,cd=None,**k:{**_flt({"receipt_id":i,"verdict":"REJECT","summary":s,"exit_code":ec,"compaction_detected":cd}),**k};ui=lambda s,c,idx=None,**k:jd({**_flt({"type":"USER_INPUT","sessionId":s,"content":c,"step_index":idx}),**k})+"\n";ck,cu=lambda s,i:jd({"type":"CHECKPOINT","sessionId":s,"step_index":i})+"\n",lambda s,c:jd({"type":"USER_INPUT","thread_id":s,"content":c})+"\n"
     tok=lambda cli,s,n=380000:jd({"type":"PLANNER_RESPONSE","sessionId":s,"inputTokens":n}if cli=="agy"else({"type":"event_msg","thread_id":s,"payload":{"type":"token_count","info":{"last_token_usage":{"input_tokens":n}}}}if cli=="codex"else{"session_id":s,"message":{"role":"assistant","usage":{"input_tokens":n}}}))+"\n"
     anc=lambda w=ws:(d:=w/".cae",d.mkdir(exist_ok=True),wt(d/"project_anchors.md","# 基\n\n## 1. 假\n- 守\n\n## 2. 批\n- `B-3`\n\n## 3. 参\n- `k=1`\n\n## 4. 否\n- `X-9`\n"))
     jf=lambda fn,s="":(p:=cd/fn,wt(p,s),p)[2];zf=lambda fn,s:(p:=cd/fn,p.write_bytes(zc(s)),p)[2];roll=lambda p:(zp:=Path(f"{p}.zst"),zp.write_bytes(zc(p.read_bytes())),p.unlink(),zp)[3]
     sa,pa=lambda pay,**k:_rc.handle_session_start(pay,client="antigravity",state_dir=st,**k),lambda pay:_rc.handle_prompt_submit(pay,client="antigravity",state_dir=st);sc,pc=lambda pay,c="codex",**k:_rc.handle_session_start(pay,client=c,state_dir=st,**k),lambda pay,c="codex":_rc.handle_prompt_submit(pay,client=c,state_dir=st)
     _km={"cp":"last_checkpoint_step","cc":"compaction_count","ak":"alerted_receipt_keys","cu":"cursor","sa":"saturation_advisory_emitted"};pk=lambda s,*ks:(d:=lpa(st,s),d[_km.get(ks[0],ks[0])]if len(ks)==1 else tuple(d[_km.get(k,k)]for k in ks))[1]
     def ow(path:Path,text:str,st0:os.stat_result)->None:
      with open(path,"r+b")as fp: fp.seek(0);fp.write(text.encode());fp.truncate()
      os.utime(path,ns=(st0.st_atime_ns,st0.st_mtime_ns))
     shards=lambda sid,e1=".jsonl":(sd:=ch/"sessions"/"26",sd.mkdir(parents=True,exist_ok=True),sd/f"rollout-2026-12-25T08-00-00-{sid}{e1}",sd/f"rollout-2026-12-25T09-00-00-{sid}_ep2.jsonl")[2:];logs=lambda sub="ad":(ad:=cd/sub,lg:=ad/".system_generated"/"logs",lg.mkdir(parents=True,exist_ok=True),(ad,lg))[3]
     lrd=lambda w=ws:core.local_state_receipt_dir(w,create=True);sm=lambda r:r["injectSteps"][0]["systemMessage"]["systemMessage"];ac=lambda r:r["hookSpecificOutput"]["additionalContext"];um=lambda r:r["injectSteps"][0]["systemMessage"]["metadata"]["user_markdown"]
     ca=lambda s,w=ws,t=None,r=None,**k:sa(ap(s,w,t,r,src="compact",**k));rsa=lambda s,w=ws,t=None,r=None,**k:sa(ap(s,w,t,r,src="resume",**k));p1=lambda s,w=ws,t=None,r=None,**k:pa(ap(s,w,t,r,inv=1,**k));p0=lambda s,w=ws,t=None,r=None,**k:pa(ap(s,w,t,r,inv=0,**k));ccx=lambda s,w=ws,t=None,r=None,c="codex",**k:sc(cp(s,w,t,r,src="compact",**k),c);rsc=lambda s,w=ws,t=None,r=None,c="codex",**k:sc(cp(s,w,t,r,src="resume",**k),c)
     uw=lambda s:[w["content"]for w in luw(st,s)];uwp=lambda s:st/"user-words"/f"{s}.jsonl";pap=lambda s:st/"phase_anchor"/f"{s}.json";dsp=lambda evn,pay,cli="antigravity":uguard_hook.dispatch(cli,evn,pay,st);ptu=lambda pay,cli="antigravity":_rc.handle_post_tool_use(pay,client=cli,state_dir=st)
     card=lambda s,tid="c1",ans="a",**k:{"sessionId":s,"workspacePaths":[str(ws)],"tool_use_id":tid,"tool_name":"ask_question","tool_response":{"answers":{"q":ans}},**k}
     return SimpleNamespace(**{k:v for k,v in locals().items()if k not in("self","name")and not k.startswith("_")})
    @staticmethod
    @contextlib.contextmanager
    def _fp(attr:str,match:Any,at:int=1,exc:BaseException|None=None,exact:bool=False)->Any:
     orig,cnt,err=getattr(Path,attr),[0],exc or OSError(errno.EIO,"io");pred=(lambda p:p.name==match)if isinstance(match,str)else match
     def _w(p:Path,*a:Any,**k:Any)->Any:
      if pred(p):
       cnt[0]+=1
       if(cnt[0]==at)if exact else(cnt[0]>=at): raise err
      return orig(p,*a,**k)
     with mock.patch.object(Path,attr,_w): yield cnt
    def _fpe(self,attr:str,match:Any,fn:Any,at:int=1,exc:BaseException|None=None)->None:
     with self._fp(attr,match,at,exc,exact=True)as cnt: self.assertEqual(fn(),{})
     self.assertEqual(cnt[0],at)

    def test_r1_alerts_and_cp(self)-> None:
     e,(eq,ai,*_),hm,rc=self._env("r1"),self._a(),_invoke_hook_main,recovery;w1,w2=(e.cd/n for n in("w1","w2"));rd1,rd2=[(d.mkdir(),e.lrd(d))[1]for d in(w1,w2)]
     for i,(rid,v)in enumerate([("v-old","REJECT"),("v-keep","REJECT"),*((f"p-{k}","APPROVE")for k in range(7))]):
      if i==2: ai("v-old",e.ac(json.loads(hm("codex","SessionStart",e.cp("s-w",w1,src="startup"),e.st)[1])))
      fp=rd1/f"20261229_080{i:03d}_{rid}.final.json";e.wt(fp,e.jd({"receipt_id":rid,"verdict":v,"summary":rid}));os.utime(fp,(1_700_000_000+i,1_700_000_000+i))
     ai("v-old",e.ac(e.ccx("w64",w1)));e.wt(rd2/"20261229_081000_v-long.final.json",e.jd(e.rj("v-long","LONG_ALERT_"*30)));tp=e.jf("agy.jsonl",e.ui("agy-c9","守恒",1)+e.ck("agy-c9",9));eq(hm("codex","UserPromptSubmit",e.cp("s-w",w1,pr="窗"),e.st),(0,"{}\n"))
     for cli,evn,pay,sub in(("codex","SessionStart",e.cp("s-b",w2,src="startup",ib=260),"v-long"),("codex","UserPromptSubmit",e.cp("s-b",w2,pr="宽"),""),("antigravity","SessionStart",e.ap("agy-c9",w2,tp,src="compact"),"守恒"),("antigravity","PreInvocation",e.ap("agy-c9",w2,tp,inv=1),""),("antigravity","PreInvocation",e.ap("agy-c9",w2,tp,inv=0),"")):
      res=e.dsp(evn,pay,cli);ai(sub,e.jd(res,ensure_ascii=False))if sub else eq(res,{})
     rc.save_phase_anchor_state(e.st,"s-k",{"alerted_receipt_keys":["BAD",1,True,"0123456789abcdef\n",*(f"{n:016x}"for n in range(134))]})
     eq(([r["receipt_id"]for r in rc.load_recent_receipt_objects(w1,max_items=8)[0]][-1],e.pk("agy-c9","cc","cp"),e.pk("s-k","ak")),("p-1",(1,9),[f"{n:016x}"for n in range(6,134)]))

    def test_r2_exclude_and_cloud(self)-> None:
     e,(eq,ai,ani,*_),po,rc=self._env("r2"),self._a(),mock.patch.object,recovery;wc=e.cd/"wc";wc.mkdir();ra,rb=e.rj("rcpt-A","A"),{"receipt_id":"rcpt-B","exit_code":5,"summary":"B"};pcl=lambda s,rs,pr:e.pc(e.cp(s,r=rs,pr=pr),"claude")
     ai("rcpt-A",e.ac(e.sc(e.cp("s-ab",r=[ra],src="startup"),"claude")));eq((e.sc(e.cp("s-ab",r=[ra],src="startup"),"claude"),pcl("s-ab",[ra],"0")),({},{}))
     o_ab=e.ac(pcl("s-ab",[ra,rb],"1"));ai("rcpt-B",o_ab);ani("rcpt-A",o_ab);eq(pcl("s-ab",[ra,rb],"2"),{})
     a1,a2=e.rj(None,"ANON_A"),e.rj(None,"ANON_B");ai("ANON_A",e.ac(pcl("s-an",[a1],"1")));o_an=e.ac(pcl("s-an",[a2,a1],"2"));ai("ANON_B",o_an);ani("ANON_A",o_an)
     for sk,fe in(("p2c","PreInvocation"),("c2c","SessionStart")):
      tk=e.jf(f"{sk}.jsonl",e.ui(sk,"FLUX",1)+e.ck(sk,9));ek={"invocationNum":1}if fe=="PreInvocation"else{"source":"compact"};eq((e.dsp(fe,e.ap(sk,t=tk,ib=32,**ek)),e.pk(sk,"cp","cc")),({},(-1,0)));ai("FLUX",e.sm(e.dsp(fe,e.ap(sk,t=tk,**ek))));eq((e.ca(sk,t=tk),e.pk(sk,"cc","cp")),({},(1,9)))
     orb,pf=core.read_bounded_bytes,rc._phase_anchor_file(e.st,"p2c")
     with po(core,"read_bounded_bytes",side_effect=lambda p,*a,**kw:(_ for _ in()).throw(OSError("io"))if p.name==pf.name else orb(p,*a,**kw)):
      eq((e.p0("p2c",t=e.cd/"p2c.jsonl",r=[ra]),e.sa(e.ap("p2c",r=[ra],src="startup")),e.ca("p2c",t=e.cd/"p2c.jsonl")),({},{},{}))
     eq(e.pk("p2c","cp","cc"),(9,1));e.wt(e.lrd(wc)/"20261229_090500_r2f.final.json",e.jd(e.rj("r2f","DISK_FIN",status="finished")));mx=e.ac(e.pc(e.cp("s-cl",wc,r=[None],pr="2",recentSubagentReceipts=[{"receipt_id":"r2f","status":"running","summary":"OLD_RUN"},e.rj("rcpt-camel","CML")])))
     ai("rcpt-camel",mx);ai("DISK_FIN",mx);ani("OLD_RUN",mx)

    def test_r3_direct_edges(self)-> None:
     e,(eq,ai,_,*_,ais),po,rc,tr=self._env("r3"),self._a(),mock.patch.object,recovery,transcript;ws1,ws2,ws3=(e.cd/k for k in("w1","w2","w3"));[d.mkdir()for d in(ws1,ws2,ws3)];e.anc(ws2)
     e.p0("p11",ws1,lu="U1");tp1=e.jf("p11.jsonl",e.ui("p11","U1",1)+e.ui("p11","U2",2)+e.ck("p11",8));ai("U2",e.sm(e.ca("p11",ws1,tp1)));eq(e.uw("p11"),["U1","U2"]);tp1.unlink();r_res=e.sm(e.rsa("p11",ws1));ai("U1",r_res);ai("U2",r_res)
     tsh=e.jf("sh.jsonl",e.ui("sh","OLD_"*20,1)+e.ck("sh",11));e.ca("sh",ws1,tsh);e.wt(tsh,e.ui("sh","SHORT",1)+e.ck("sh",4));ai("SHORT",e.sm(e.ca("sh",ws1,tsh)));eq((e.pk("sh","cp"),rc.build_top_receipt_alert([e.rj("r-64","否")],max_chars=64)),(4,""))
     e.wt(e.lrd(ws2)/"20261229_100000_r-st2.final.json",e.jd(e.rj("r-st2","关键否决项")));tp2=e.jf("p12.jsonl",e.ui("p12","离散熵不等式"*4,1)+e.ck("p12",9))
     for bs in(64,140): eq((e.ca("p12",ws2,tp2,ib=bs),e.p1("p12",ws2,tp2,ib=bs),e.pk("p12","cp","cc","ak")),({},{},(-1,0,[])))
     f12=e.sm(e.p1("p12",ws2,tp2));[ai(tok,f12)for tok in("r-st2","`B-3`","离散熵不等式")];eq(e.pk("p12","cp","cc"),(9,1));wh=e.cd/"wh";wh.mkdir();e.wt(e.lrd(wh)/f"receipt_{'o'*50}.stream.jsonl","{}\n");eq((e.ccx("hdr",wh,ib=245),e.pk("hdr","cc")),({},0))
     tp3=e.jf("p13.jsonl",e.ui("p13","BW",1)+e.ck("p13",7));ai("BW",e.sm(e.ca("p13",ws1,tp3)));cur3=e.pk("p13","cu")
     with self._fp("stat","p13.jsonl"): ais(tr.inspect_turn_activity(tp3,"p13",prev_cursor=cur3,_path_verified=True).get("read_failed"),True);eq((e.p1("p13",ws1,tp3),e.ca("p13",ws1,tp3)),({},{}))
     eq(e.pk("p13","cc","cp","cu"),(1,7,cur3));tp4=e.jf("p14.jsonl",e.ui("p14","W14",1)+e.ck("p14",6))
     with po(rc,"save_phase_anchor_state",return_value=False): eq((e.p1("p14",ws2,tp4),e.ca("p14",ws2,tp4),e.sc(e.cp("c14",ws2,src="startup"))),({},{},{}))
     ai("W14",e.sm(e.p1("p14",ws2,tp4)));eq(e.p1("p14",ws2,tp4),{})
     with po(core,"advisory_file_lock",side_effect=TimeoutError("t")): eq((e.ccx("lck",ws2),e.pc(e.cp("lck",ws2,pr="x"))),({},{}))
     bsf=rc._phase_anchor_file(e.st,"cor");bsf.parent.mkdir(parents=True,exist_ok=True);e.wt(bsf,"{bad");eq(e.ccx("cor",ws2),{})
     cl3=ws3/".cae"/"cloud_status";cl3.mkdir(parents=True);loc3,cld3=e.lrd(ws3)/"rcpt-bi.final.json",cl3/"rcpt-bi.json";b1={"receipt_id":"rcpt-bi","exit_code":5,"verdict":"pending_review","summary":"VERDICT: REJECT"};b2={"receipt_id":"rcpt-bi","exit_code":5,"verdict":"pending_review","review_decision_token":"REJECT"}
     e.wt(loc3,e.jd(b1));ai("rcpt-bi",e.ac(e.sc(e.cp("bi1",ws3,src="startup"))));loc3.unlink();e.wt(cld3,e.jd(b2));eq(e.pc(e.cp("bi1",ws3,pr="1")),{});ai("rcpt-bi",e.ac(e.sc(e.cp("bi2",ws3,src="startup"))));cld3.unlink();e.wt(loc3,e.jd(b1));eq(e.pc(e.cp("bi2",ws3,pr="2")),{})
     da,ea,eb=e.rj(None,"DUP_ANON"),e.rj("ex-a","SAME"),e.rj("ex-b","SAME");px=e.cp("cl-e",ws1,r=[da,ea],pr="1",recentSubagentReceipts=[dict(da),eb]);eq(len(rc.load_recent_receipt_objects(ws1,rc._extract_explicit_receipts(px))[0]),3);ce=e.ac(e.pc(px,"claude"));eq(ce.count("DUP_ANON"),1);ai("ex-a",ce);ai("ex-b",ce);eq(e.pc(px,"claude"),{})

    def test_r4_rank_and_health(self)-> None:
     rc,tr,po=recovery,transcript,mock.patch.object;spa,bta,lrr,ita=rc.save_phase_anchor_state,rc.build_top_receipt_alert,rc.load_recent_receipt_objects,tr.inspect_turn_activity;eq,ai,ani,_,af,ais=self._a()
     e=self._env("p1_1");vr,tr0=e.rj(None,"EQ_A"),{"review_decision_token":"REJECT","summary":"EQ_A"};[(eq(bta(seq).count("EQ_A"),1),eq(len(lrr(e.ws,seq)[0]),1))for seq in([vr,tr0],[tr0,vr])];ok0,rj0={"exit_code":0,"summary":"Z0"},{"exit_code":0,"review_decision_token":"REJECT","summary":"Z0"}
     for ix,sq0 in enumerate(([ok0,rj0],[rj0,ok0])): eq(len(lrr(e.ws,sq0)[0]),2);c0=e.ac(e.pc(e.cp(f"s0-{ix}",r=sq0,pr="1"),"claude"));eq(c0.count("Z0"),1);ai("REJECT",c0);eq(e.pc(e.cp(f"s0-{ix}",r=sq0,pr="2"),"claude"),{})
     e=self._env("p1_2");[af(rc._is_terminal_receipt(dict(receipt_id="x",**kw)))for kw in(dict(status="finished"),dict(status="completed"),dict(status="finished",verdict="running",summary="r"),dict(verdict="in_progress",summary="p"))];rd,cpd=e.lrd(),e.ws/".agents"/"subagent_receipts";cpd.mkdir(parents=True)
     for p,obj in((rd/"d1.final.json",{"receipt_id":"d1","status":"finished"}),(cpd/"d1.json",e.rj("d1","UP1",status="finished")),(rd/"d2.final.json",{"receipt_id":"d2","status":"completed","exit_code":0,"summary":"ok"}),(cpd/"d2.json",e.rj("d2","UP2",status="completed")),(rd/"foo.json",{"receipt_id":"foo","status":"running","summary":"RUN_OLD"}),(cpd/"foo.json",e.rj("foo","UP5",status="completed"))): e.wt(p,e.jd(obj))
     crk=e.ac(e.pc(e.cp("rk",r=[{"receipt_id":"foo"},{"receipt_id":"e1","status":"finished"},e.rj("e1","UP3",status="finished"),{"receipt_id":"e2","status":"finished","verdict":"running","summary":"r"},e.rj("e2","UP4",status="finished")],pr="1")));[ai(t,crk)for t in("UP1","UP2","UP3","UP4","UP5")];ani("RUN_OLD",crk)
     e=self._env("p1_3");tl=e.jf("ls.jsonl",e.ui("als","LS_W",1)+e.ck("als",7));ai("LS_W",e.sm(e.ca("als",t=tl)));cur=e.pk("als","cu")
     with self._fp("lstat",lambda p:p.name.lower().endswith(("ls.jsonl","ls.jsonl.zst","ls.jsonl.zstd","m_err.jsonl.zst"))):
      sp:dict[str,Any]={};self.assertIsNone(tr.resolve_payload_transcript_path({"transcriptPath":str(e.cd/"m_err.jsonl")},client="antigravity",_status=sp));eq(sp,{"read_failed":True});ais(ita(tl,"als",prev_cursor=cur).get("read_failed"),True);eq((e.p0("als",t=tl,lu="LS_W"),e.ca("als",t=tl),e.rsa("als",t=tl)),({},{},{}))
     eq((e.pk("als","cc","cp","cu"),e.uw("als")),((1,7,cur),["LS_W"]))
     e=self._env("p1_4")
     for md,se,pre,kw in(("compact","ec1",b"",{}),("prompt","ec2",b"\n",{"turnId":"tp1"})):
      tpe=e.cd/f"{se}.jsonl";e.p0(se,lu="ONLY_W",**kw);tpe.write_bytes(pre);ai("ONLY_W",e.sm(e.rsa(se,t=tpe)));eq((e.pk(se,"cu")["user_turn_count"],e.pk(se,"cu")["scan_offset"]),(0,len(pre)));e.wt(tpe,pre.decode()+e.ui(se,"ONLY_W",1)+e.ck(se,5));ai("ONLY_W",e.sm(e.ca(se,t=tpe)if md=="compact"else e.p1(se,t=tpe)));eq(e.uw(se),["ONLY_W"])
     e=self._env("p1_5");ha,hc=e.jf("ha.jsonl",e.ui("ahs","L",1)+e.tok("agy","ahs")),e.jf("hc.jsonl",e.tok("codex","chs",370000));[spa(e.st,sh,{"anchors_injected":True})for sh in("ahs","chs")]
     with po(rc,"save_phase_anchor_state",return_value=False): eq((e.p0("ahs",t=ha),e.pc(e.cp("chs",t=hc,pr="1"))),({},{}))
     af(e.pk("ahs","sa"));ai("user-guard 会话提醒",e.um(e.p0("ahs",t=ha)));af(e.pk("chs","sa"));ai(rc.SESSION_HEALTH_MARKER,e.ac(e.pc(e.cp("chs",t=hc,pr="2"))))
     e=self._env("p2_1");eq(rc._MAX_ALERTED_KEYS,128);f72=[e.rj(f"fix-{k:03d}",f"F{k:03d}")for k in range(72)];outs=[e.pc(e.cp("s72",r=f72,pr=f"{t}"),"claude").get("hookSpecificOutput",{}).get("additionalContext","")for t in range(14)];fe=outs.index("");self.assertGreater(fe,0);eq(outs[fe:],[""]*(14-fe));hits=[f"fix-{k:03d}"for out in outs[:fe]for k in range(72)if f"fix-{k:03d}"in out];eq((len(hits),len(set(hits))),(64,64))

    def test_r5_cand_and_rid(self)-> None:
     rc,tr,fnf=recovery,transcript,FileNotFoundError(errno.ENOENT,"gone");bta,lrr,(eq,ai,_,_,_,ais)=rc.build_top_receipt_alert,rc.load_recent_receipt_objects,self._a()
     e=self._env("c1");ad,lg=e.logs("art");row=e.ui("ac1","MAIN_W",1)+e.ck("ac1",7);[e.wt(lg/fn,row)for fn in("transcript_full.jsonl","transcript.jsonl")];mj=e.jf("m.jsonl",row);e.zf("m.jsonl.zst",row);ai("MAIN_W",e.sm(e.ca("ac1",ad=ad)));c0=e.pk("ac1","cu")
     with self._fp("lstat",lambda p:p.name.lower().endswith(("transcript_full.jsonl","m.jsonl"))): s1,s2={},{};self.assertIsNone(tr.discover_antigravity_transcript("ac1",artifact_dir=str(ad),_status=s1));self.assertIsNone(tr.resolve_transcript_target(mj,_status=s2));eq((s1,s2,e.ca("ac1",ad=ad),e.p1("ac1",ad=ad)),({"read_failed":True},{"read_failed":True},{},{}))
     with self._fp("stat",mj.name,1,fnf,exact=True): s3={};eq((tr._probe_safe_transcript_file(mj,_status=s3),s3),((False,True),{"read_failed":True}))
     self._fpe("stat","transcript_full.jsonl",lambda:e.ca("ac1",ad=ad),1,fnf);eq(e.pk("ac1","cc","cp","cu"),(1,7,c0))
     e=self._env("c2");tp=e.jf("u.jsonl",e.ui("au","A"));e.p0("au",t=tp,lu="A")
     with tp.open("a",encoding="utf-8")as fp: fp.write(e.ui("au","B"))
     e.p0("au",t=tp,lu="B");self._fpe("stat","u.jsonl",lambda:e.p0("au",t=tp,lu="A"));eq(e.uw("au"),["A","B"])
     e=self._env("c3");ai("rk",e.ac(e.sc(e.cp("cm",r=[e.rj("rk","否")],src="startup"))));k0=e.pk("cm","ak");tp=e.jf("cm.jsonl",e.jd({"type":"event_msg","thread_id":"cm","payload":{"type":"user_message","message":"MID_W"}})+"\n")
     with self._fp("open","cm.jsonl"):
      mt:dict[str,Any]={};rc.build_recovery_context(e.ws,{"session_id":"cm","transcript_path":str(tp)},client="codex",state_dir=e.st,_meta=mt);ais(mt.get("read_failed"),True)
      for fn_c in(e.ccx,e.rsc): eq((fn_c("cm",t=tp),e.pk("cm","cc","ak")),({},(0,k0)))
     ai("MID_W",e.ac(e.ccx("cm",t=tp)));eq(e.pk("cm","cc"),1)
     e=self._env("c5");m9=[*(e.rj(f"{'m'*28}{k:04d}","L")for k in range(8)),e.rj("s-9","S")];a180=bta(m9,max_chars=180);ai("s-9",a180);self.assertLessEqual(len(a180),180);lr,ak=[e.rj("L"*900,"ID",ec=5,cd=True)],[];a160=bta(lr,max_chars=160,_alert_keys=ak);ai("LLLL…",a160);self.assertLessEqual(len(a160),160);fk=[rc._alert_item_key(lr[0],["[COMPACTED]","REJECT"],"ID")];tp=e.jf("lr.jsonl",e.ui("alr","GO",1)+e.ck("alr",6));ai("…",e.sm(e.p1("alr",t=tp,r=lr)));self.assertNotEqual(ak,fk);eq((e.pk("alr","cp","ak"),e.p0("alr",t=tp,r=lr)),((6,fk),{}))
     e=self._env("c7");rb,fn={"receipt_id":"r1","status":"running","compaction_detected":True,"summary":"R"},{"receipt_id":"r1","status":"completed","verdict":"APPROVE","exit_code":0,"summary":"FIN"};self.assertGreater(rc._receipt_rank(fn),rc._receipt_rank(rb));[eq(lrr(e.ws,sq)[0][0]["summary"],"FIN")for sq in([rb,fn],[fn,rb])];rd,cpd=e.lrd(),e.ws/".agents"/"subagent_receipts";cpd.mkdir(parents=True);e.wt(rd/"b2.final.json",e.jd({"receipt_id":"b2","status":"completed","compaction_detected":True,"exit_code":5,"summary":"B1"}));e.wt(cpd/"b2.json",e.jd(e.rj("b2","B2_VETO",status="completed",cd=True,ec=5)));cb2=e.ac(e.pc(e.cp("cb2",pr="1")));ai("[COMPACTED] / REJECT",cb2);ai("B2_VETO",cb2)

    def test_r6_round6_edges(self)-> None:
     rc,tr=recovery,transcript;ok=lambda i,s:{"receipt_id":i,"status":"completed","verdict":"APPROVE","exit_code":0,"summary":s};spa,ita,euw,(eq,ai,ani,at,af,ais)=rc.save_phase_anchor_state,tr.inspect_turn_activity,tr.extract_user_words_from_jsonl,self._a()
     e=self._env("b2");e.anc();k128,tp,rp=[f"{i:016x}"for i in range(128)],e.jf("r2.jsonl",e.ui("a2","H")),[e.rj("rp","X")];[spa(e.st,s,{"alerted_receipt_keys":k128})for s in("cl2","cx2","a2")]
     with self._fp("open","r2.jsonl"): [eq(e.rsc(s,t=tp,r=rp,c=cli),{})for cli,s in(("claude","cl2"),("codex","cx2"))];eq(e.rsa("a2",t=tp,r=rp),{})
     for s in("cl2","cx2","a2"): eq(e.pk(s,"ak","cc","anchors_injected"),(k128,0,False))
     e=self._env("b3");s1,s2=e.shards("cxs",".jsonl.zst");v1,v2=e.zc(e.cu("cxs","SH_A")),e.zc(b"{}\n");s1.write_bytes(v1);e.wt(s2,e.cu("cxs_ep2","SH_B"));spa(e.st,"cxs",{"alerted_receipt_keys":["0"*15+"a"]})
     with self._fp("iterdir","26"): eq((e.ccx("cxs",t=s2),e.rsc("cxs")),({},{}))
     self._fpe("lstat",s1.name,lambda:e.ccx("cxs",t=s2),2);self._fpe("lstat",s1.name,lambda:e.rsc("cxs"),2)
     s1.write_bytes(v1+v2[:6]);eq((e.ccx("cxs",t=s2),e.pk("cxs","cc","ak")),({},(0,["0"*15+"a"])));s1.write_bytes(v1);oo=e.ac(e.ccx("cxs",t=s2));ai("SH_A",oo);ai("SH_B",oo)
     e=self._env("e1");e.p0("agz",lu="A");rc.append_user_prompt(e.st,"agz","B",turn_key="b"*64);tz,sz=e.cd/"u2.jsonl.zst",{};tz.write_bytes(e.zc(e.ui("agz","A"))+e.zc(b'{"type":"USER_INPUT","content":"B2"}\n')[:8]);ais(ita(tz,"agz").get("read_failed"),True);eq((euw(tz,"agz",_status=sz),sz,e.p0("agz",t=tz,lu="A"),e.uw("agz")),([],{"read_failed":True},{},["A","B"]))
     e=self._env("e3");rh=ok("R"*1600,"LID");sec=rc._format_receipts_section([rh],[f"- [codex] {'P'*1600} (中断无终态回执): 流日志 receipt_{'P'*1600}.stream.jsonl"],max_chars=1600);ai("s2",rc._format_receipts_section([ok("w1","W"*120),ok("s2","S")],[],max_chars=95));ai("RRRR…",sec);ai("PPPP…",sec);ai("LID",e.ac(e.ccx("cx16",r=[rh])))
     e=self._env("e4");r1,r2=[{"receipt_id":"rup","exit_code":5,"compaction_detected":True,"summary":"C"}],[e.rj("rup","CR",ec=5,cd=True)];c1=e.ac(e.pc(e.cp("clu",r=r1,pr="1"),"claude"));ai("rup",c1);ani("REJECT",c1);eq(e.pc(e.cp("clu",r=r1,pr="1b"),"claude"),{});ai("[COMPACTED] / REJECT",e.ac(e.pc(e.cp("clu",r=r2,pr="2"),"claude")));eq(e.pc(e.cp("clu",r=r2,pr="3"),"claude"),{})
     e=self._env("e5");tp=e.jf("ah.jsonl",e.ui("agh","W",1)+e.ck("agh",10)+e.ck("agh",20));ai("已压缩 2 次",e.um(e.p1("agh",t=tp)));af(e.pk("agh","sa"))
     with tp.open("a",encoding="utf-8")as fp: fp.write(e.tok("agy","agh"))
     ai("380000 tokens",e.um(e.p0("agh",t=tp)));at(e.pk("agh","sa"))

    def test_r7_round7_edges(self)-> None:
     rc,tr,po=recovery,transcript,mock.patch.object;frc,ita,euw,(eq,ai,ani,at,af,ais)={"hook_event":"SessionRestoreAfterCompaction","force_recovery":True},tr.inspect_turn_activity,tr.extract_user_words_from_jsonl,self._a()
     e=self._env("p2");r1,r2,sz=e.ck("z7",5).encode(),e.ui("z7","T",6).encode(),{};tz=e.zf("c.jsonl.zst",r1+r2)
     with po(tr,"_ZSTD_MAX_DECOMPRESSED_BYTES",len(r1)+2): ais(ita(tz,"z7").get("read_failed"),True);eq((euw(tz,"z7",_status=sz),sz,e.p1("z7",t=tz),e.ca("z7",t=tz)),([],{"read_failed":True},{},{}))
     with po(os.path,"samestat",return_value=False): ais(ita(tz,"z7").get("read_failed"),True)
     eq(e.pk("z7","cp"),-1)
     e=self._env("p3");e.p0("b1",r=[e.rj("rk","否")],lu="W1");k0=e.pk("b1","ak");tb=e.jf("b1.jsonl",e.ui("b1","W1",1)+e.ui("b1","W2_KEEP",2)+e.ck("b1",9));self._fpe("open","b1.jsonl",lambda:e.p1("b1",t=tb),2);eq(e.pk("b1","cp","cc","ak"),(-1,0,k0));ai("W2_KEEP",e.sm(e.p1("b1",t=tb)))
     tp=e.jf("d.jsonl",e.ui("a7","STALE",1)+e.ck("a7",7));self._fpe("open","d.jsonl",lambda:e.p1("a7",t=tp),2);self._fpe("open","d.jsonl",lambda:e.sa(e.ap("a7",t=tp),**frc),2);self._fpe("open","d.jsonl",lambda:e.sc(e.cp("c7",t=tp),**frc),2)
     eq((e.luw(e.st,"a7"),e.pk("a7","cc"),e.pk("c7","cc")),([],0,0));e.wt(tp,e.ui("a7","CORRECT",1)+e.ck("a7",7));oks=e.sm(e.sa(e.ap("a7",t=tp),**frc));ai("CORRECT",oks);ani("STALE",oks);eq(e.uw("a7"),["CORRECT"]);rc.append_user_prompt(e.st,"cl7","LOC");ai("LOC",e.ac(e.sc(e.cp("cl7"),"claude",**frc)))
     e=self._env("p4");tp,rp=e.jf("p0.jsonl",e.ui("p0","W",1)+e.ck("p0",4)),[e.rj("rp0","否")];self._fpe("open","p0.jsonl",lambda:e.p0("p0",t=tp,r=rp,lu="I"))
     eq((e.luw(e.st,"p0"),e.pk("p0","ak")),([],[]));ai("rp0",e.sm(e.p0("p0",t=tp,r=rp)));eq(e.p0("p0",t=tp,r=rp),{})
     e=self._env("p5")
     for cli in("codex","claude"):
      ur=lambda s:e.jd({"type":"USER_INPUT","session_id":s,"content":"W"})+"\n";sa1,sb1=f"{cli}-a",f"{cli}-b";ta,tb=e.jf(f"{cli}a.jsonl",ur(sa1)),e.jf(f"{cli}b.jsonl",ur(sb1)+e.tok(cli,sb1));e.ccx(sa1,t=ta,c=cli);ai("已压缩 2 次",e.ac(e.ccx(sa1,t=ta,c=cli)));af(e.pk(sa1,"sa"))
      with ta.open("a",encoding="utf-8")as fp: fp.write(e.tok(cli,sa1))
      ai("380000 tokens",e.ac(e.pc(e.cp(sa1,t=ta,pr="1"),cli)));at(e.pk(sa1,"sa"));ai("380000 tokens",e.ac(e.pc(e.cp(sb1,t=tb,pr="1"),cli)));ani(rc.SESSION_HEALTH_MARKER,e.ac(e.ccx(sb1,t=tb,c=cli)));ai("已压缩 2 次",e.ac(e.ccx(sb1,t=tb,c=cli)));eq(e.pk(sb1,"last_health_advisory_compaction"),2)
     e=self._env("e6");e.p0("ag6",lu="W1");(gd:=e.ws/".gemini"/"antigravity"/"ag6").mkdir(parents=True);e.wt(gd/"transcript.jsonl",e.ui("ag6","LOW"));s_a,s_b,s_u,tp={},{},{},e.jf("ex.jsonl",e.ui("cx6","EX"))
     with po(os,"getcwd",side_effect=FileNotFoundError(errno.ENOENT,"cwd")): self.assertIsNone(tr._clean_candidate_root("rel.jsonl",_status=s_a));self.assertIsNone(tr.discover_antigravity_transcript("ag6",artifact_dir="rel_ad",workspace=e.ws,_status=s_b));eq((s_a,s_b,e.p0("ag6",ad="rel_ad",lu="BAD")),({"read_failed":True},{"read_failed":True},{}))
     eq(e.uw("ag6"),["W1"])
     with self._fp("open","ex.jsonl"),po(tr,"extract_codex_rollout_user_words",side_effect=AssertionError("r")),po(tr,"extract_codex_sqlite_user_words",side_effect=AssertionError("s")): eq((rc.resolve_user_words(e.cp("cx6",t=tp,pr="1"),client="codex",state_dir=e.st,_status=s_u),s_u),([],{"read_failed":True}))
     e=self._env("e7");lr=[e.rj("L"*900,"D",ec=5,cd=True)];c1=e.ac(e.sc(e.cp("cb",r=lr,src="startup",ib=160),"claude"));ai("[REJECT]",c1);ani("COMPACT",c1);ai("[COMPACTED] / REJECT",e.ac(e.pc(e.cp("cb",r=lr,pr="1"),"claude")));eq(e.pc(e.cp("cb",r=lr,pr="2"),"claude"),{})
     ts,tp,td,evs=e.jf("k.jsonl",e.ui("ag12","继续",1)+e.ui("ag12","继续",2)),e.cd/"s12.jsonl",e.cd/"td.jsonl",[];ita(ts,"ag12",new_user_events=evs);at(evs[0][1].startswith("step:"));rc.append_user_prompt(e.st,"ag12","继续",turn_key=evs[0][1]);tp.write_bytes(b"\n");e.rsa("ag12",t=tp);e.wt(tp,"\n"+e.ui("ag12","继续",1)+e.ui("ag12","继续",2)+e.ck("ag12",5));eq((e.sm(e.p1("ag12",t=tp)).count("继续"),e.uw("ag12")),(2,["继续","继续"]))
     e.p0("agt",turnId="t1",lu="SAME");td.write_bytes(b"\n");e.rsa("agt",t=td);e.wt(td,"\n"+e.ui("agt","SAME",2,turnId="t2")+e.ck("agt",5));eq((e.sm(e.p1("agt",t=td)).count("SAME"),e.uw("agt")),(2,["SAME","SAME"]))

    def test_r8_rollover_vanish_and_budget(self) -> None:
        fnf, tr, mp = FileNotFoundError(errno.ENOENT, "vanished"), transcript, mock.patch.object
        eq, ai, ani, _at, af, ais = self._a()
        e = self._env("r8_roll")
        for sid, use_p1 in (("r8p", True), ("r8s", False)):
            e.p0(sid, turnId="t1", lu="R8_INIT")
            tp = e.jf(f"{sid}.jsonl", e.ui(sid, "R8_INIT", 1) + e.ck(sid, 5))
            trig = e.p1 if use_p1 else e.ca
            ai("R8_INIT", e.sm(trig(sid, t=tp)))
            tz = e.roll(tp)
            eq((e.p1(sid, t=tp), e.ca(sid, t=tp)), ({}, {}))
            ai("R8_INIT", e.sm(e.rsa(sid, t=tp)))
            eq((e.pk(sid, "cp", "cc"), e.uw(sid)), ((5, 1), ["R8_INIT"]))
            tz.write_bytes(e.zc(e.ui(sid, "R8_TRUNC", 1) + e.ck(sid, 2)))
            ai("R8_TRUNC", e.sm(trig(sid, t=tp)))
            eq(e.pk(sid, "cp"), 2)

        e = self._env("r8_cwd")
        rp, s1, s2 = [e.rj("r", "X")], {}, {}
        with mp(os, "getcwd", side_effect=fnf):
            af(tr.is_delegated_agy_transcript(Path("r.jsonl"), _status=s1))
            af(tr.is_subagent_payload({"transcriptPath": "r.jsonl"}, _status=s2))
            eq((s1, s2, e.dsp("PreInvocation", e.ap("m8", t="r.jsonl", r=rp, inv=0, lu="X"))), ({"read_failed": True}, {"read_failed": True}, {}))

        for tag, bz in (("samestat", False), ("badzst", True)):
            e = self._env(f"r8_{tag}")
            rp = [e.rj("r", "X")]
            if bz:
                tgt = e.cd / "b.jsonl.zst"
                tgt.write_bytes(b"bad-zst")
                pctx: Any = contextlib.nullcontext()
            else:
                tgt = e.jf("s.jsonl", e.ui("m8", "NO", 1) + e.ck("m8", 4))
                pctx = mp(os.path, "samestat", return_value=False)
            with pctx:
                sx: dict[str, Any] = {}
                af(tr.is_delegated_agy_transcript(tgt, _status=sx))
                eq((sx, e.p0("m8", t=tgt, r=rp, lu="X"), e.ca("m8", t=tgt, r=rp), e.ptu(e.card("m8", transcriptPath=str(tgt)))), ({"read_failed": True}, {}, {}, {}))
            eq((e.luw(e.st, "m8"), e.pk("m8", "ak", "cc")), ([], ([], 0)))
        e = self._env("r8_vanish")
        sh1, sh2 = e.shards("cx8")
        ad, lg = e.logs("ad")
        tf = lg / "transcript_full.jsonl"
        e.wt(sh1, e.cu("cx8", "A"))
        e.wt(sh2, e.cu("cx8_ep2", "B"))
        e.wt(tf, e.ui("ag8", "HI", 1) + e.ck("ag8", 6))
        e.wt(lg / "transcript.jsonl", e.ui("ag8", "LO", 1))
        recovery.save_phase_anchor_state(e.st, "cx8", {"alerted_receipt_keys": ["0" * 15 + "c"]})
        self._fpe("lstat", sh1.name, lambda: e.ccx("cx8", t=sh2), 2, fnf)
        self._fpe("lstat", sh1.name, lambda: e.rsc("cx8"), 2, fnf)
        self._fpe("open", sh1.name, lambda: e.ccx("cx8", t=sh2), 1, fnf)
        self._fpe("lstat", tf.name, lambda: e.ca("ag8", ad=ad), 2, fnf)
        self._fpe("open", tf.name, lambda: e.p1("ag8", ad=ad), 2, fnf)
        eq((e.pk("cx8", "cc", "ak"), e.luw(e.st, "ag8"), e.pk("ag8", "cc", "cp")), ((0, ["0" * 15 + "c"]), [], (0, -1)))
        e = self._env("r8_b160_zst")
        rs = [e.rj("A" * 900, "D", ec=5, cd=True), e.rj("B" * 900, "R", ec=2)]
        c1, c2, c3 = (e.ac(e.sc(e.cp("c160", r=rs, src="startup", ib=160), "claude")) for _ in range(3))
        self.assertLessEqual(max(len(c1), len(c2), len(c3)), 160)
        ai("[REJECT]", c1)
        ai("[COMPACT]", c2)
        ai("BBBB…", c3)
        ani("AAAA", c3)
        eq((e.sc(e.cp("c160", r=rs, src="startup", ib=160), "claude"), e.pc(e.cp("c160", r=rs, pr="1"), "claude")), ({}, {}))
        tz = e.zf("s.jsonl.zst", e.ui("zs8", "W", 1) + e.ck("zs8", 5))
        s0 = tz.stat()
        bad = os.stat_result((*s0[:6], s0.st_size + 1, *s0[7:]))
        with self.assertRaises(OSError):
            list(tr._iter_zstd_lf_lines(tz, _expected_stat=bad))
        ols, n_ls = Path.lstat, 0

        def _drift(p: Path, *a: Any, **kw: Any) -> Any:
            nonlocal n_ls
            n_ls += int(p.name == tz.name)
            return bad if (p.name == tz.name and n_ls == 2) else ols(p, *a, **kw)

        with mp(Path, "lstat", _drift):
            ais(tr.inspect_turn_activity(tz, "zs8").get("read_failed"), True)

    def test_r9_subagent_eio_and_batch(self) -> None:
        eio = OSError(errno.EIO, "io")
        tr, rc, mp = transcript, recovery, mock.patch.object
        eq, ai, _ani, at, af, _ais = self._a()
        e = self._env("r9_sub")
        dg = e.jf("dg.jsonl", self._DROW)
        nm = e.jf("nm.jsonl", e.ui("s9", "OK", 1) + e.ck("s9", 3))
        ad, lg = e.logs("ad")
        e.wt(lg / "transcript_full.jsonl", self._DROW)
        at(tr.is_subagent_payload(e.ap("s9", t=dg, transcript_path=str(nm))))
        af(tr.is_subagent_payload(e.ap("s9", t=nm, transcript_path=str(dg))))
        pw = e.ap("sd", t="   ", transcript_path=str(dg), inv=0, lu="X")
        pn = e.ap("s9", t=" \t ", transcript_path=str(nm), src="compact")
        eq((tr._explicit_transcript_str(pw), tr.is_subagent_payload(pw), e.pa(pw)), (str(dg), True, {}))
        ai("OK", e.sm(e.sa(pn)))
        pad = e.ap("s9", r=[e.rj("r9", "X")], ad=ad, src="compact", inv=0, lu="X")
        pt = e.card("s9", artifactDirectoryPath=str(ad))
        at(tr.is_subagent_payload(pad))
        eq((e.dsp("SessionStart", pad), e.dsp("PreInvocation", pad), e.dsp("PostToolUse", pt)), ({}, {}, {}))
        with mp(os, "getcwd", side_effect=eio):
            eq((e.dsp("SessionStart", {"conversationId": "s9"}), e.ptu(pt)), ({}, {}))

        e = self._env("r9_eio_probe")
        dg0 = e.jf("d2.jsonl", self._DROW + e.ui("m9", "LEAK", 1) + e.ck("m9", 9))
        st_out: dict[str, Any] = {}
        with self._fp("lstat", dg0.name, 1, eio, exact=True) as cnt0:
            af(tr.is_delegated_agy_transcript(dg0, _status=st_out))
        eq((cnt0[0], st_out), (1, {"read_failed": True}))
        for kind, call in (
            ("dsp", lambda x, d, r: x.dsp("PreInvocation", x.ap("m9", t=d, r=r, inv=0, lu="X"))),
            ("p0", lambda x, d, r: x.p0("m9", t=d, r=r, lu="X")),
            ("ca", lambda x, d, r: x.ca("m9", t=d, r=r)),
            ("ptu", lambda x, d, _r: x.ptu(x.card("m9", transcriptPath=str(d)))),
        ):
            e = self._env(f"r9_eio_{kind}")
            dg = e.jf("d2.jsonl", self._DROW + e.ui("m9", "LEAK", 1) + e.ck("m9", 9))
            self._fpe("lstat", dg.name, lambda: call(e, dg, [e.rj("r2", "X")]), 1, eio)
            eq(e.luw(e.st, "m9"), [])

        e = self._env("r9_batch")
        evs: list[tuple[str, str, bool]] = []
        e.p0("s6", lu="H_A")
        tp6 = e.jf("p6.jsonl", e.ui("s6", "T_B", 1) + e.ui("s6", "T_C", 2) + e.ck("s6", 5))
        e.ca("s6", t=tp6)
        tz6 = e.roll(tp6)
        o6 = e.sm(e.rsa("s6", t=tp6))
        eq((o6.count("H_A"), o6.count("T_B"), o6.count("T_C")), (1, 1, 1))
        tr.inspect_turn_activity(tz6, "s6", new_user_events=evs)
        rw = rc.resolve_user_words(e.ap("s6"), client="antigravity", state_dir=e.st, _pending_prompts=evs, _transcript_path=None)
        eq([r["content"] for r in rw], ["H_A", "T_B", "T_C"])
        tp7 = e.jf("p7.jsonl", e.ui("s7", "B1", 1) + e.ui("s7", "B2", 2) + e.ck("s7", 6))
        with mp(rc.core, "atomic_write_bytes", side_effect=eio):
            eq((e.p1("s7", t=tp7), e.ca("s7", t=tp7)), ({}, {}))
        af(rc.append_user_prompts_batch(e.st, "s7", [("B1", "1" * 64), ("X" * (core.CODEX_META_MAX_LINE_BYTES + 10), "2" * 64)]))
        eq((e.luw(e.st, "s7"), e.pk("s7", "cp", "cc")), ([], (-1, 0)))
        ai("B2", e.sm(e.p1("s7", t=tp7)))
        eq(e.uw("s7"), ["B1", "B2"])

    def test_r10_identity_sensitivity_and_swap(self) -> None:
        eio, tr, mp = OSError(errno.EIO, "io"), transcript, mock.patch.object
        oid = tr.is_delegated_agy_transcript
        eq, ai, _ani, at, _af, _ais = self._a()
        for md, sens in (("preinv", True), ("preinv", False), ("compact", False)):
            e = self._env(f"r10_ino_{md}_{int(sens)}")
            b0 = e.ui("sb", "ORIG_WORD_12345678", 1) + e.ck("sb", 50)
            fg = e.ui("sb", "FOREIGN_INODE_SWAP", 1) + e.ck("sb", 88)
            eq(len(b0.encode()), len(fg.encode()))
            al, t1 = e.jf("al.jsonl", fg), e.jf("t1.jsonl", b0)
            s1 = t1.lstat()

            def _sw(*a: Any, **kw: Any) -> bool:
                r = oid(*a, **kw)
                os.utime(al, ns=(s1.st_atime_ns, s1.st_mtime_ns))
                os.replace(al, t1)
                return r

            scx = mp(os.path, "samestat", return_value=True) if sens else contextlib.nullcontext()
            with scx, mp(tr, "is_delegated_agy_transcript", side_effect=_sw):
                got = e.p1("sb", t=t1) if md == "preinv" else e.ca("sb", t=t1)
            if sens:
                ai("FOREIGN_INODE_SWAP", e.sm(got))
                eq(e.pk("sb", "cp"), 88)
            else:
                eq((got, e.luw(e.st, "sb"), e.pk("sb", "cp", "cc")), ({}, [], (-1, 0)))
        for md, sens in (("preinv", True), ("preinv", False), ("compact", False), ("codex", False)):
            e = self._env(f"r10_inp_{md}_{int(sens)}")
            dlg = self._DROW + e.ui("sdg", "DELEG_LEAK", 1, thread_id="sdg") + e.ck("sdg", 99)
            nrm = e.ui("sdg", "N" * (10 + len(self._DROW)), 1, thread_id="sdg") + e.ck("sdg", 10)
            eq(len(nrm.encode()), len(dlg.encode()))
            tp = e.jf("ip.jsonl", nrm)
            s0 = tp.lstat()
            if md == "codex":
                e.ow(tp, dlg, s0)
                at(os.path.samestat(s0, tp.lstat()))
                se: dict[str, Any] = {}
                eq((e.ccx("sdg", t=tp), tr.extract_user_words_from_jsonl(tp, "sdg", _status=se), se), ({}, [], {"read_failed": True}))
                eq((e.luw(e.st, "sdg"), e.pk("sdg", "cp", "cc")), ([], (-1, 0)))
            else:
                def _af(*a: Any, **kw: Any) -> bool:
                    r = oid(*a, **kw)
                    e.ow(tp, dlg, s0)
                    return r

                scx = mp(tr, "_is_delegated_first_row", return_value=False) if sens else contextlib.nullcontext()
                with scx, mp(tr, "is_delegated_agy_transcript", side_effect=_af):
                    got = e.p1("sdg", t=tp) if md == "preinv" else e.ca("sdg", t=tp)
                at(os.path.samestat(s0, tp.lstat()))
                if sens:
                    ai("DELEG_LEAK", e.sm(got))
                    eq(e.pk("sdg", "cp"), 99)
                else:
                    eq((got, e.luw(e.st, "sdg"), e.pk("sdg", "cp", "cc")), ({}, [], (-1, 0)))

        e = self._env("r10_dup_roll")
        for ix, (k1, k2, use_p1) in enumerate((({"turnId": "t1"}, {}, True), ({}, {"turnId": "t2"}, False))):
            s = f"sd{ix}"
            r0 = e.ui(s, "继续", 1, **k1) + e.ck(s, 5)
            tp_d = e.jf(f"d{ix}.jsonl", r0)
            _ = e.p1(s, t=tp_d) if use_p1 else e.ca(s, t=tp_d)
            e.zf(f"d{ix}.jsonl.zst", r0 + e.ui(s, "继续", 2, **k2) + e.ck(s, 9))
            tp_d.unlink()
            out_d = e.sm(e.p1(s, t=tp_d) if use_p1 else e.ca(s, t=tp_d))
            eq((out_d.count("继续"), e.uw(s)), (2, ["继续", "继续"]))

        for md in ("lstat", "open"):
            e = self._env(f"r10_uw_{md}")
            tp_e = e.jf("e.jsonl", e.ui("se", "H_A", 1) + e.ui("se", "H_B", 2) + e.ck("se", 5))
            ai("H_B", e.sm(e.ca("se", t=tp_e)))
            t2_e = e.jf("e2.jsonl", e.ui("se", "H_A", 1) + e.ui("se", "H_B", 2) + e.ui("se", "N_C", 3) + e.ck("se", 9))
            self._fpe(md, "se.jsonl", lambda: e.p1("se", t=t2_e), 1, eio)
            self._fpe(md, "se.jsonl", lambda: e.ca("se", t=t2_e), 1, eio)
            eq((e.uw("se"), e.pk("se", "cp", "cc")), (["H_A", "H_B"], (5, 1)))

    def test_r11_p1_01_02_lock_and_pending(self) -> None:
        import threading

        eio, rc, mp = OSError(errno.EIO, "io"), recovery, mock.patch.object
        eq, ai, ani, at, af, _ais = self._a()
        e = self._env("p1_01_lock")
        sid = "conc-card"
        e.p0(sid, lu="BASE_INIT")
        tp = e.jf("conc.jsonl", e.ui(sid, "BASE_INIT", 1) + e.ui(sid, "ABORTED", 2) + e.ck(sid, 8))
        ev1, ev2, out_p = threading.Event(), threading.Event(), []

        def _slow(*_a: Any, **_kw: Any) -> bool:
            ev1.set()
            ev2.wait(timeout=5.0)
            return False

        def _run() -> None:
            with mp(rc, "save_phase_anchor_state", side_effect=_slow):
                out_p.append(e.p1(sid, t=tp))

        t_p = threading.Thread(target=_run)
        t_c = threading.Thread(target=lambda: e.ptu(e.card(sid, "c99", "CARD_KEEP")))
        t_p.start()
        at(ev1.wait(timeout=5.0))
        t_c.start()
        t_c.join(timeout=0.05)
        at(t_c.is_alive())
        ev2.set()
        t_p.join(timeout=5.0)
        t_c.join(timeout=5.0)
        ws = e.uw(sid)
        eq((out_p, len(ws), ws[0]), ([{}], 2, "BASE_INIT"))
        ai("CARD_KEEP", ws[1])
        ani("ABORTED", "\n".join(ws))
        with mp(rc, "phase_anchor_lock", side_effect=TimeoutError("busy")):
            eq(e.ptu(e.card(sid, "cto", "SKIP_TO")), {})
        ani("SKIP_TO", "\n".join(e.uw(sid)))

        for md in ("corrupt", "eio"):
            e = self._env(f"p1_01_bad_{md}")
            sid = "bad-state"
            pf = rc._phase_anchor_file(e.st, sid)
            pf.parent.mkdir(parents=True, exist_ok=True)
            tp = e.jf("bs.jsonl", e.ui(sid, "NO_STEAL", 1) + e.ck(sid, 7))
            cp = e.card(sid, "cbs", "NO_CARD")
            if md == "corrupt":
                e.wt(pf, "{bad")
                eq((e.p0(sid, lu="FB"), e.p1(sid, t=tp), e.ptu(cp)), ({}, {}, {}))
            else:
                e.wt(pf, '{"session_id":"bad-state"}')
                self._fpe("lstat", pf.name, lambda: e.p1(sid, t=tp), 1, eio)
                self._fpe("lstat", pf.name, lambda: e.ptu(cp), 1, eio)
            af(e.uwp(sid).exists())
            eq(e.luw(e.st, sid), [])

        e = self._env("p1_02_orphan")
        sid = "double-eio"
        e.p0(sid, lu="BASE_OK")
        uw_f = e.uwp(sid)
        pend, base_b = Path(f"{uw_f}.pending"), uw_f.read_bytes()
        tp = e.jf("de.jsonl", e.ui(sid, "BASE_OK", 1) + e.ui(sid, "DIRTY", 2) + e.ck(sid, 11))
        with mp(rc, "save_phase_anchor_state", return_value=False):
            self._fpe("unlink", pend.name, lambda: e.p1(sid, t=tp), 1, eio)
        eq((uw_f.read_bytes(), pend.exists()), (base_b, True))
        eq((e.uw(sid), pend.exists()), (["BASE_OK"], False))
        res_txt = e.sm(e.rsa(sid))
        ai("BASE_OK", res_txt)
        ani("DIRTY", res_txt)

        e = self._env("p1_02_heal")
        sid = "p-heal"
        tp = e.jf("ph.jsonl", e.ui(sid, "PEND_OK", 1) + e.ck(sid, 6))
        uf = e.uwp(sid)
        pend, orep, hits = Path(f"{uf}.pending"), os.replace, 0

        def _f1(s: Any, d: Any, *a: Any, **kw: Any) -> Any:
            nonlocal hits
            if Path(str(s)).name == pend.name and Path(str(d)).name == uf.name:
                hits += 1
                if hits == 1:
                    raise eio
            return orep(s, d, *a, **kw)

        with mp(os, "replace", side_effect=_f1):
            inj = e.sm(e.p1(sid, t=tp))
        eq((hits, pend.exists(), uf.exists()), (1, True, False))
        ai("PEND_OK", inj)
        eq((e.uw(sid), uf.is_file(), pend.exists()), (["PEND_OK"], True, False))

    def test_r11_p1_03_win_case_eio(self) -> None:
        eio, rc = OSError(errno.EIO, "io"), recovery
        eq, _ai, _ani, at, _af, _ais = self._a()
        uj, pj = "alpha.jsonl", "alpha.json"
        cases = (
            ("read", uj, lambda x, _t: (s := {}, (rc.load_recorded_user_words(x.st, "alpha", _status=s), s))[1], ([], {"read_failed": True})),
            ("single", uj, lambda x, _t: rc.append_user_prompt(x.st, "alpha", "low"), False),
            ("batch", uj, lambda x, _t: rc.append_user_prompts_batch(x.st, "alpha", [("low", "")]), False),
            ("hook", pj, lambda x, t: x.p1("alpha", t=t), {}),
            ("save", pj, lambda x, _t: rc.save_phase_anchor_state(x.st, "alpha", {"compaction_count": 9}), False),
            ("load", pj, lambda x, _t: rc._load_phase_anchor_state_with_status(x.st, "alpha")[1], False),
        )
        for op, tgt, fn, exp in cases:
            e = self._env(f"p1_03_{op}")
            at(rc.append_user_prompt(e.st, "Alpha", "UP_SEC"))
            at(rc.save_phase_anchor_state(e.st, "Alpha", {"compaction_count": 3}))
            ub, pb = e.uwp("Alpha").read_bytes(), e.pap("Alpha").read_bytes()
            tp = e.jf("low.jsonl", e.ui("alpha", "lh", 1) + e.ck("alpha", 5))
            with self._fp("lstat", tgt, 1, eio, exact=True) as cnt:
                eq(fn(e, tp), exp)
            eq((cnt[0], e.uwp("Alpha").read_bytes(), e.pap("Alpha").read_bytes()), (1, ub, pb))
        e = self._env("p1_03_clean")
        at(rc.append_user_prompt(e.st, "Alpha", "UP"))
        at(rc.append_user_prompt(e.st, "alpha", "LO"))
        eq((e.uw("Alpha"), e.uw("alpha")), (["UP"], ["LO"]))

    def test_r11_p1_04_05_06_fd_verify_head(self) -> None:
        import hashlib

        tr, mp = transcript, mock.patch.object
        eq, ai, _ani, at, af, _ais = self._a()
        e = self._env("p1_04_fd")
        r1 = e.ui("st4", "ROUND_1", 1) + e.ck("st4", 3)
        tp = e.jf("tear.jsonl", r1)
        c1 = recovery._cursor_snapshot(tr.inspect_turn_activity(tp, "st4"))
        r2 = r1 + e.ui("st4", "ROUND_2", 2) + e.ck("st4", 7)
        mut = e.ui("st4", "MUTAT_1", 1) + e.ck("st4", 3) + e.ui("st4", "MUTAT_2", 2) + e.ck("st4", 7)
        eq(len(r2.encode()), len(mut.encode()))
        e.wt(tp, r2)
        oo, oc = Path.open, 0

        def _o1(p: Path, *a: Any, **kw: Any) -> Any:
            nonlocal oc
            fh = oo(p, *a, **kw)
            if p.name == tp.name:
                oc += 1
                if oc == 1:
                    fh.peek(1)
                    with oo(tp, "r+b") as w:
                        w.seek(0)
                        w.write(mut.encode())
            return fh

        with mp(Path, "open", _o1):
            a2 = tr.inspect_turn_activity(tp, "st4", prev_cursor=c1)
        eq((oc, a2.get("read_failed", False)), (1, False))
        eb, ec, off = r2.encode(), "", 0
        for ln in eb.splitlines(keepends=True):
            ec = tr._chain_step(ec, off, ln)
            off += len(ln)
        eq((a2["boundary_digest"], a2["chain_digest"]), (hashlib.sha256(eb).hexdigest(), ec))

        e = self._env("p1_05_verify")
        ra = e.ui("s5j", "ALPHA_W", 1) + e.ck("s5j", 5)
        rb = e.ui("s5j", "OMEGA_W", 1) + e.ck("s5j", 9)
        eq(len(ra.encode()), len(rb.encode()))
        tp = e.jf("pi.jsonl", ra)
        ai("ALPHA_W", e.sm(e.p1("s5j", t=tp)))
        e.ow(tp, rb, tp.lstat())
        oj = e.sm(e.p1("s5j", t=tp))
        ai("ALPHA_W", oj)
        ai("OMEGA_W", oj)
        eq(e.pk("s5j", "cp", "cc"), (9, 2))
        za = e.zc(e.ui("s5z", "Z_ALPHA", 1) + e.ck("s5z", 5))
        zb = e.zc(e.ui("s5z", "Z_OMEGA", 1) + e.ck("s5z", 9))
        tz = e.cd / "piz.jsonl.zst"
        tz.write_bytes(za)
        ai("Z_ALPHA", e.sm(e.p1("s5z", t=tz)))
        sz = tz.lstat()
        tz.write_bytes(zb)
        os.utime(tz, ns=(sz.st_atime_ns, sz.st_mtime_ns))
        ols = Path.lstat
        with mp(Path, "lstat", lambda p, *a, **kw: sz if (p.name == tz.name and len(za) == len(zb)) else ols(p, *a, **kw)):
            oz = e.sm(e.p1("s5z", t=tz))
        ai("Z_ALPHA", oz)
        ai("Z_OMEGA", oz)
        eq(e.pk("s5z", "cp", "cc"), (9, 2))

        e = self._env("p1_06_head")
        for n in (4097, 12000):
            dg = e.jf(f"pad_{n}.jsonl", (" " * n) + self._DROW + e.ui("sp6", "DB", 1) + e.ck("sp6", 77))
            sd: dict[str, Any] = {}
            at(tr.is_delegated_agy_transcript(dg, _status=sd))
            pay = e.ap("sp6", t=dg, inv=1)
            at(tr.is_subagent_payload(pay))
            eq((sd, e.dsp("PreInvocation", pay), e.p1("sp6", t=dg), e.ca("sp6", t=dg), e.luw(e.st, "sp6")), ({}, {}, {}, {}, []))
        hg, sh = e.cd / "huge.jsonl", {}
        hg.write_bytes(b" " * (core.CODEX_META_HEAD_BYTES + 128) + b'{"type":"USER_INPUT","content":"X"}')
        af(tr.is_delegated_agy_transcript(hg, _status=sh))
        eq((sh, e.p1("sh6", t=hg), e.ca("sh6", t=hg)), ({"read_failed": True}, {}, {}))

    def test_r11_p2_01_02_03_offset_fb_65k(self) -> None:
        rc, tr = recovery, transcript
        eq, ai, ani, at, af, ais = self._a()
        e = self._env("p2_01_off")
        sid, ocp = "p2-zt", e.ck("p2-zt", 6)
        at(rc.append_user_prompt(e.st, sid, "继续"))
        tp = e.jf("zt.jsonl", ocp)
        ai("继续", e.sm(e.ca(sid, t=tp)))
        cur = e.pk(sid, "cu")
        eq(cur["user_turn_count"], 0)
        self.assertGreater(cur["scan_offset"], 0)
        af(rc._is_unadvanced_cursor(cur))
        e.zf("zt.jsonl.zst", ocp + e.ui(sid, "继续", 7) + e.ck(sid, 10))
        tp.unlink()
        eq((e.sm(e.p1(sid, t=tp)).count("继续"), e.uw(sid)), (2, ["继续", "继续"]))

        e = self._env("p2_02_fb")
        sid = "p2-fb"
        e.p0(sid, turnId="turn-beta", lu="BETA")
        uwp = e.uwp(sid)
        ais(json.loads(uwp.read_text(encoding="utf-8").strip()).get("fallback"), True)
        tp = e.jf("fb.jsonl", e.ck(sid, 2))
        ai("BETA", e.sm(e.ca(sid, t=tp)))
        e.wt(tp, e.ck(sid, 2) + e.ui(sid, "BETA", 3) + e.ck(sid, 8))
        eq((e.sm(e.p1(sid, t=tp)).count("BETA"), e.uw(sid)), (1, ["BETA"]))
        up = json.loads(uwp.read_text(encoding="utf-8").strip())
        ani("fallback", up)
        at(str(up.get("turn_key") or "").startswith("step:"))
        tg = e.jf("gamma.jsonl", e.ui("p2-on", "GAMMA", 1) + e.ui("p2-on", "GAMMA", 2) + e.ck("p2-on", 5))
        eq((e.sm(e.p1("p2-on", t=tg)).count("GAMMA"), e.uw("p2-on")), (2, ["GAMMA", "GAMMA"]))

        e = self._env("p2_03_65k")
        sid = "p2-4097"
        tp = e.jf("t4097.jsonl", "".join(e.ui(sid, f"M_{i:04d}", i, turnId=f"tid-{i:04d}") for i in range(1, 4098)) + e.ck(sid, 5000))
        ai("M_4097", e.sm(e.ca(sid, t=tp)))
        cur0 = e.pk(sid, "cu")
        eq((len(cur0["seen_user_step_keys"]), cur0.get("seen_trimmed"), len(e.uw(sid))), (512, True, 4097))
        with tp.open("a", encoding="utf-8", newline="\n") as fp:
            fp.write(e.ui(sid, "M_0001", 5001, turnId="tid-0001") + e.ck(sid, 5002))
        ia = tr.inspect_turn_activity(tp, sid, prev_cursor=cur0)
        fa = tr.inspect_turn_activity(tp, sid)
        eq((ia["cursor_reset"], ia["prefix_chain_matched"]), (False, True))
        ai("M_4097", e.sm(e.p1(sid, t=tp)))
        rw = rc.resolve_user_words(e.ap(sid, t=tp), client="antigravity", state_dir=e.st)
        eq((ia["user_turn_count"], fa["user_turn_count"], len(e.uw(sid)), len(rw)), (4097, 4097, 4097, 4097))
        e.roll(tp)
        eq((e.ca(sid, t=tp), e.p1(sid, t=tp), e.pk(sid, "cc")), ({}, {}, 2))


if __name__ == "__main__":
    unittest.main()
