# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""L1 连续性钩子两阶段原话提交、延迟到达的转录记录顺序恢复、置顶回执告警与转录流加固回归测试。"""
from __future__ import annotations
import contextlib, hashlib, io, json, os, sqlite3, sys, tempfile, unittest
from compression import zstd
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
from runtime.l0_core import core
from runtime.l1_continuity import recovery, session_store, transcript, uguard_hook


class TestL1ExtraRegressions(unittest.TestCase):
    def test_two_phase_pending_promotion_lock_recheck_and_case_lock(self) -> None:
        with tempfile.TemporaryDirectory(prefix="l1-extra-2pc-") as tmp:
            st_dir, sid = Path(tmp).resolve() / "state", "sess-2pc"
            st = recovery.load_phase_anchor_state(st_dir, sid)
            orig_rep, fail_first = os.replace, [True]

            def _rep_once(src: os.PathLike[str] | str, dst: os.PathLike[str] | str) -> None:
                if fail_first[0] and str(src).endswith(".pending"):
                    fail_first[0] = False
                    raise OSError("transient promote error")
                orig_rep(src, dst)

            with mock.patch.object(os, "replace", side_effect=_rep_once):
                self.assertTrue(recovery._commit_session_turn(st_dir, sid, [("第一轮已提交原话", "1" * 64, False)], st, need_state_save=True))
            uw_path = recovery._user_words_file(st_dir, sid)
            self.assertTrue(Path(f"{uw_path}.pending").is_file() and not uw_path.exists())
            with mock.patch.object(recovery, "save_phase_anchor_state", return_value=False):
                self.assertFalse(recovery._commit_session_turn(st_dir, sid, [("第二轮失败原话", "2" * 64, False)], st, need_state_save=True))
            self.assertTrue(uw_path.is_file())
            self.assertEqual([r["content"] for r in recovery.load_recorded_user_words(st_dir, sid)], ["第一轮已提交原话"])

            sid2, uw2 = "sess-race", recovery._user_words_file(st_dir, "sess-race")
            pend2 = Path(f"{uw2}.pending")
            raw2 = (json.dumps({"content": "并发刚提交", "timestamp": "2026-12-29T00:00:00Z"}, ensure_ascii=False) + "\n").encode("utf-8")
            core.atomic_write_bytes(pend2, raw2)
            with mock.patch.object(recovery, "phase_anchor_lock", side_effect=TimeoutError("locked")):
                self.assertEqual(recovery.load_recorded_user_words(st_dir, sid2), [])
            self.assertTrue(pend2.is_file())
            orig_inspect, calls = recovery._inspect_pending_user_words, [0]

            def _race_inspect(sdir: Path, s_id: str, tgt: Path) -> tuple[str, bytes]:
                calls[0] += 1
                res = orig_inspect(sdir, s_id, tgt)
                if calls[0] == 1:
                    recovery.save_phase_anchor_state(sdir, s_id, {"committed_uw_sha256": hashlib.sha256(raw2).hexdigest()})
                return res

            with mock.patch.object(recovery, "_inspect_pending_user_words", side_effect=_race_inspect):
                words2 = recovery.load_recorded_user_words(st_dir, sid2)
            self.assertEqual([w["content"] for w in words2], ["并发刚提交"])
            self.assertTrue(uw2.is_file() and not pend2.exists())

            sid3 = "sess-badsha"
            pa3, pend3 = recovery._phase_anchor_file(st_dir, sid3), Path(f"{recovery._user_words_file(st_dir, sid3)}.pending")
            core.atomic_write_bytes(pend3, raw2)
            for bad_val in ("not-hex", "", "A" * 64, 123):
                core.atomic_write_text(pa3, json.dumps({"session_id": sid3, "committed_uw_sha256": bad_val}))
                self.assertFalse(recovery._load_phase_anchor_state_with_status(st_dir, sid3)[1])
                st_err: dict[str, bool] = {}
                self.assertEqual(recovery.load_recorded_user_words(st_dir, sid3, _status=st_err), [])
                self.assertTrue(st_err.get("read_failed") and pend3.is_file())
            core.atomic_write_text(pa3, json.dumps({"session_id": sid3, "committed_uw_sha256": hashlib.sha256(raw2).hexdigest()}))
            st_perm: dict[str, bool] = {}
            with mock.patch.object(recovery, "phase_anchor_lock", side_effect=PermissionError("denied")) as m_pa_lock:
                self.assertEqual((recovery.load_recorded_user_words(st_dir, sid3, _status=st_perm), st_perm.get("read_failed"), m_pa_lock.call_count >= 1), ([], True, True))

            self.assertEqual(session_store._session_lock_stem("T"), session_store._session_lock_stem("t"))
            self.assertEqual(recovery._phase_anchor_lock_file(st_dir, "T"), recovery._phase_anchor_lock_file(st_dir, "t"))
            core.atomic_write_bytes(st_dir / "user-words" / "T.jsonl.pending", raw2)
            core.atomic_write_text(st_dir / "phase_anchor" / "T.json", json.dumps({"session_id": "T", "committed_uw_sha256": hashlib.sha256(raw2).hexdigest()}))
            self.assertTrue(recovery.append_user_prompt(st_dir, "t", "小写独立会话"))
            self.assertEqual([w["content"] for w in recovery.load_recorded_user_words(st_dir, "T")], ["并发刚提交"])
            self.assertEqual([w["content"] for w in recovery.load_recorded_user_words(st_dir, "t")], ["小写独立会话"])

    def test_async_wakeup_no_bleed_and_delayed_transcript_order(self) -> None:
        with tempfile.TemporaryDirectory(prefix="l1-extra-order-") as tmp:
            root = Path(tmp).resolve()
            st_dir, ws = root / "state", root / "ws"
            ws.mkdir(parents=True)
            env = {"UGUARD_PEER_DEPTH": "0", "CAE_HARNESS_DEPTH": "0", "GEMINI_HOME": str(root / "gm"), "UGUARD_RECEIPT_STATE_DIR": str(root / "rc")}
            with mock.patch.dict(os.environ, env, clear=False):
                sid = "agy-wake"
                recovery.handle_prompt_submit({"conversationId": sid, "workspacePaths": [str(ws)], "invocationNum": 0, "lastUserInput": "首轮指令", "turnId": "t1"}, client="antigravity", state_dir=st_dir)
                recovery.handle_post_tool_use({"conversationId": sid, "workspacePaths": [str(ws)], "tool_use_id": "c1", "tool_name": "ask_question", "tool_response": {"answers": {"q1": "确认边界"}}}, client="antigravity", state_dir=st_dir)
                wake_pay = {"hookEventName": "PreInvocation", "conversationId": sid, "workspacePaths": [str(ws)], "invocationNum": 0, "isAsyncWakeup": True, "lastUserInput": "首轮指令", "turnId": "t-wake"}
                recovery.handle_prompt_submit(wake_pay, client="antigravity", state_dir=st_dir)
                self.assertEqual(len(recovery.load_recorded_user_words(st_dir, sid)), 2)
                self.assertEqual(len(recovery.resolve_user_words(wake_pay, client="antigravity", state_dir=st_dir, workspace=ws)), 2)

                sid_ord, tp = "agy-order", root / "full.jsonl"
                recovery.append_user_prompts_batch(st_dir, sid_ord, [("撤回旧方案，严禁删除", "", True), ("执行旧方案删除", "a" * 64, True)])
                rows = [{"type": "USER_INPUT", "sessionId": sid_ord, "step_index": i, "content": c} for i, c in ((1, "前置建模约束"), (2, "执行旧方案删除"), (3, "撤回旧方案，严禁删除"))]
                rows.append({"type": "CHECKPOINT", "sessionId": sid_ord, "step_index": 4})
                tp.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
                out = recovery.handle_prompt_submit({"conversationId": sid_ord, "workspacePaths": [str(ws)], "transcriptPath": str(tp), "invocationNum": 1}, client="antigravity", state_dir=st_dir)
                self.assertEqual([w["content"] for w in recovery.load_recorded_user_words(st_dir, sid_ord)], ["前置建模约束", "执行旧方案删除", "撤回旧方案，严禁删除"])
                inj_msg = out["injectSteps"][0]["systemMessage"]["systemMessage"]
                self.assertLess(inj_msg.index("执行旧方案删除"), inj_msg.index("撤回旧方案，严禁删除"))

    def test_stop_history_dir_priority_and_oversize_session_conflict(self) -> None:
        with tempfile.TemporaryDirectory(prefix="l1-extra-stop-") as tmp:
            root = Path(tmp).resolve()
            dir_a, dir_b, ws, st_dir = root / "hist-a", root / "hist-b", root / "ws", root / "st"
            [d.mkdir() for d in (dir_a, dir_b, ws)]
            (dir_a / "config.json").write_text('{"enabled": true}\n', encoding="utf-8")
            (dir_b / "config.json").write_text('{"enabled": false}\n', encoding="utf-8")
            fake_cli = root / "cae_history.py"
            fake_cli.write_text("# stub\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {"UGUARD_HISTORY_STATE_DIR": "", "CAE_HISTORY_HOME": str(dir_a)}, clear=False):
                self.assertTrue(uguard_hook._history_config_enabled())
            env = {"UGUARD_PEER_DEPTH": "0", "CAE_HARNESS_DEPTH": "0", "UGUARD_HISTORY_STATE_DIR": str(dir_a), "CAE_HISTORY_HOME": str(dir_b), "GEMINI_HOME": str(root / "gm")}
            with mock.patch.dict(os.environ, env, clear=False), mock.patch.object(uguard_hook, "_find_history_cli", return_value=fake_cli), mock.patch.object(uguard_hook, "_spawn_detached_on_stop", return_value=SimpleNamespace(pid=0)) as sp:
                self.assertTrue(uguard_hook._history_config_enabled())
                self.assertTrue(uguard_hook._trigger_history_stop("antigravity", {"sessionId": "s-ok", "workspacePaths": [str(ws)], "executionNum": 1}, state_dir=st_dir))
                argv = sp.call_args.args[0]
                self.assertEqual(Path(argv[argv.index("--state-dir") + 1]), Path(os.path.normpath(dir_a)))
                huge = "x" * (uguard_hook._MAX_HOOK_STDIN_BYTES + 64)
                conflict_raw = json.dumps({"sessionId": "s-top", "workspacePaths": [str(ws)], "finalModelOutput": huge, "metadata": {"session_id": "s-other"}}).encode("utf-8")
                inj_tail_raw = json.dumps({"sessionId": "s-top", "workspacePaths": [str(ws)], "finalModelOutput": huge, "metadata": {"terminalStep": {"terminalStepType": "INJECTED_RESPONSE"}}}).encode("utf-8")
                self.assertEqual((transcript._declared_session(uguard_hook._stop_prefix(conflict_raw)), uguard_hook._is_injected_response_stop(uguard_hook._stop_prefix(inj_tail_raw))), (None, True))
                for bad_bytes in (conflict_raw, inj_tail_raw):
                    with mock.patch.object(sys, "stdin", SimpleNamespace(buffer=io.BytesIO(bad_bytes), isatty=lambda: False)), mock.patch.object(sys, "stdout", io.StringIO()):
                        self.assertEqual(uguard_hook.main(["--client", "antigravity", "--event", "Stop", "--state-dir", str(st_dir)]), 0)
                self.assertEqual(sp.call_count, 1)
                with mock.patch.object(uguard_hook, "_MAX_HOOK_STDIN_BYTES", 4), mock.patch.object(uguard_hook, "_MAX_STOP_STDIN_BYTES", 8), mock.patch.object(sys, "stdin", SimpleNamespace(buffer=io.BytesIO(b"x" * 10), isatty=lambda: False)): self.assertRaisesRegex(ValueError, "4 MiB", uguard_hook._read_stdin_payload); sys.stdin.buffer.seek(0); self.assertRaisesRegex(ValueError, "32 MiB", lambda: uguard_hook._read_stdin_payload(stop=True))
                p_hide, p_65, p_prose, p_tstr = uguard_hook._stop_prefix(json.dumps({"sessionId": "s-top", "hidden": True, "finalModelOutput": huge}).encode("utf-8")), uguard_hook._stop_prefix(json.dumps({"sessionId": "s-top", "finalModelOutput": huge, "toolCalls": [{"name": "r"}] * 64 + [{"session_id": "s-65"}]}).encode("utf-8")), uguard_hook._stop_prefix(json.dumps({"session_id": "s-cx", "cwd": str(ws), "message": '{"session_id":"s-fake"}', "userInput": '{"session_id":"s-fake"}', "plannerResponse": '{"session_id":"s-fake"}', "last_assistant_message": "答复前缀" + huge}).encode("utf-8")), uguard_hook._stop_prefix(json.dumps({"sessionId": "s-top", "finalModelOutput": huge, "toolOutput": '{"session_id":"s-fake"}'}).encode("utf-8"))
                self.assertEqual((transcript._hidden_or_delegated(p_hide), len(p_65["toolCalls"]), transcript._declared_session(p_65), transcript._declared_session(p_prose), len(p_prose["last_assistant_message"]), transcript._declared_session(p_tstr), uguard_hook._trigger_history_stop("codex", p_prose, state_dir=st_dir), uguard_hook._trigger_history_stop("codex", {"session_id": "s-cx", "cwd": str(ws), "last_assistant_message": "答复前缀" + ("x" * 600)}, state_dir=st_dir)), (True, 1, None, "s-cx", 256, None, True, False))

    def test_narrow_secret_masking_fence_closure_and_d5_receipt_alerts(self) -> None:
        tag, heads = recovery.REDACTED_SECRET_TOKEN, core.REQUIRED_ANCHOR_HEADINGS
        self.assertEqual(recovery.mask_sensitive_user_text("password: abc，原方程不可修改"), f"password: {tag}，原方程不可修改")
        self.assertEqual((recovery.mask_sensitive_user_text("运行 --token=abc,def --api-key \"abc def"), recovery.mask_sensitive_user_text('cmd --password=A\\"B next=OK'), recovery.mask_sensitive_user_text('cmd --password="A"B next=OK'), recovery.mask_sensitive_user_text(r"cmd --password=A\ B next=OK"), recovery.mask_sensitive_user_text(r"`cmd --password=A\ B next=OK`"), recovery.mask_sensitive_user_text('password=A\\"B next=OK'), "维护基准档案" in (recovery.build_recovery_context.__doc__ or ""), recovery.mask_sensitive_user_text(r"cmd --password=,A\ B next=OK"), recovery.mask_sensitive_user_text(r"cmd --password=A,,B\ C next=OK"), recovery.mask_sensitive_user_text(r"`cmd --password=,A,,B\ C next=OK`"), recovery.mask_sensitive_user_text(recovery.mask_sensitive_user_text(r"cmd --token=,,X\ Y, next=OK"))), (f"运行 --token={tag} --api-key {tag}", f"cmd --password={tag} next=OK", f"cmd --password={tag} next=OK", f"cmd --password={tag} next=OK", f"`cmd --password={tag} next=OK`", f"password={tag} next=OK", True, f"cmd --password={tag} next=OK", f"cmd --password={tag} next=OK", f"`cmd --password={tag} next=OK`", f"cmd --token={tag}, next=OK"))
        self.assertEqual((recovery.mask_sensitive_user_text('{"password": "甲\\"乙，丙"}'), recovery.mask_sensitive_user_text("password=甲，后续"), *(recovery.mask_sensitive_user_text(s) for s in (r"password=A\ B next=OK", r"password=A\\ next=OK", r"password=A\\\ B next=OK", r"password: A\ B next=OK", r"password: A\\ next=OK"))), (f'{{"password": "{tag}"}}', f"password={tag}，后续", f"password={tag} next=OK", f"password={tag} next=OK", f"password={tag} next=OK", f"password: {tag} next=OK", f"password: {tag} next=OK"))
        self.assertEqual([(recovery.mask_sensitive_user_text(s), recovery.mask_sensitive_user_text(recovery.mask_sensitive_user_text(s))) for s in ("cmd --password=,,, next=OK", "sshpass -p ,,, next=OK", '"cmd --password=,,, next=OK"', "`cmd --password=,,,`", "cmd --token=,;", "cmd --password=abc, next=OK")], [(e, e) for e in (f"cmd --password={tag} next=OK", f"sshpass -p {tag} next=OK", f'"cmd --password={tag} next=OK"', f"`cmd --password={tag}`", f"cmd --token={tag};", f"cmd --password={tag}, next=OK")])
        self.assertTrue(all("~~~…" not in s and "~~~ " not in s and not core.parse_project_anchors(s)["unclosed_fence"] for s in (recovery.format_project_anchors("~~~python\na = 1\nb = 2\n~~~", max_chars=20), recovery.format_project_anchors("## 一、前提\n~~~\na = 1\nb = 2\n~~~\n", max_chars=48), recovery.format_project_anchors("~~~\nX\n~~~\nY", max_chars=10), recovery.format_project_anchors("~~~\nX\n~~~\nY", max_chars=11))))
        fenced = "## " + heads[0] + "\n```python\n" + "\n".join(f"x_{i} = {i}" for i in range(80)) + "\n```\n\n" + "\n\n".join(f"## {h}\n- 锚点 `{i}`" for i, h in enumerate(heads[1:], start=2))
        clipped = recovery.format_project_anchors(fenced, max_chars=480, max_bytes=480)
        parsed_anc = core.parse_project_anchors(clipped)
        self.assertTrue(len(clipped.encode("utf-8")) <= 480 and not parsed_anc["unclosed_fence"])
        self.assertEqual(tuple(parsed_anc["h2_headings"]), heads)
        self.assertEqual(recovery.build_top_receipt_alert([{"receipt_id": "r-run", "status": "running", "compaction_detected": True, "summary": "VERDICT: REJECT"}]), "")
        with tempfile.TemporaryDirectory(prefix="l1-extra-d5-") as tmp:
            root = Path(tmp).resolve()
            ws, rc_root, cloud_dir = root / "ws", root / "rc_state", root / "ws" / ".cae" / "cloud_status"
            cloud_dir.mkdir(parents=True)
            with mock.patch.dict(os.environ, {"UGUARD_RECEIPT_STATE_DIR": str(rc_root)}, clear=False):
                loc_dir = core.local_state_receipt_dir(ws, create=True)
                assert loc_dir is not None
                for i in range(64):
                    p_ok = loc_dir / f"20261229_0100{i:02d}_ok-{i:02d}.final.json"
                    p_ok.write_text(json.dumps({"receipt_id": f"ok-{i:02d}", "status": "completed", "verdict": "APPROVE", "exit_code": 0, "summary": "pass"}), encoding="utf-8")
                    os.utime(p_ok, (1_700_000_000 + i, 1_700_000_000 + i))
                (loc_dir / "20261229_020000_dual.final.json").write_text(json.dumps({"receipt_id": "dual", "status": "completed", "compaction_detected": True, "exit_code": 5, "summary": "压缩降级"}), encoding="utf-8")
                (cloud_dir / "20261229_020001_dual.json").write_text(json.dumps({"receipt_id": "dual", "status": "completed", "verdict": "REJECT", "exit_code": 2, "summary": "越界否决"}), encoding="utf-8")
                p_new_rej = cloud_dir / "20261229_020002_cloud-veto.json"
                p_new_rej.write_text(json.dumps({"receipt_id": "cloud-veto", "status": "completed", "verdict": "REJECT", "exit_code": 2, "summary": "云端新否决"}), encoding="utf-8")
                os.utime(p_new_rej, (1_700_001_000, 1_700_001_000))
                alert_txt = recovery.build_top_receipt_alert(recovery.load_recent_receipt_objects(ws, max_items=64)[0])
                self.assertTrue("cloud-veto" in alert_txt and "`dual` [[COMPACTED] / REJECT" in alert_txt)
                (loc_dir / "same_stem.final.json").write_text(json.dumps({"receipt_id": "rid-loc", "status": "completed", "compaction_detected": True, "verdict": "REJECT", "exit_code": 5, "summary": "本地双警"}), encoding="utf-8")
                (cloud_dir / "same_stem.json").write_text(json.dumps({"receipt_id": "rid-cld", "status": "completed", "verdict": "REJECT", "exit_code": 2, "summary": "云端独立"}), encoding="utf-8")
                (cloud_dir / "same_stem.stream.jsonl").write_text("{}\n", encoding="utf-8")
                self.assertEqual(({r["receipt_id"] for r in recovery.load_recent_receipt_objects(ws, max_items=80)[0]} >= {"rid-loc", "rid-cld"}, recovery.load_recent_receipt_objects(ws, max_items=80)[1]), (True, []))
                for p_ab, d_ab, ts_ab in ((loc_dir / "A.running.json", {"receipt_id": "A", "status": "running"}, 1_700_009_000), (cloud_dir / "A.final.json", {"receipt_id": "A", "status": "completed", "verdict": "REJECT", "exit_code": 2, "summary": "云A"}, 1_700_008_000), (loc_dir / "C.final.json", {"receipt_id": "C", "status": "completed", "verdict": "APPROVE", "exit_code": 0, "summary": "本C"}, 1_700_009_000), (cloud_dir / "C.json", {"receipt_id": "C", "status": "completed", "verdict": "REJECT", "exit_code": 2, "summary": "云C"}, 1_700_008_000), (loc_dir / "B.final.json", {"receipt_id": "B", "status": "completed", "verdict": "REJECT", "exit_code": 2, "summary": "本B"}, 1_700_002_000)): p_ab.write_text(json.dumps(d_ab, ensure_ascii=False), encoding="utf-8"); os.utime(p_ab, (ts_ab, ts_ab))
                rids_ab = [r["receipt_id"] for r in recovery.load_recent_receipt_objects(ws, max_items=80)[0]]
                self.assertTrue(rids_ab.index("B") < rids_ab.index("A") and rids_ab.index("B") < rids_ab.index("C"))
                sec_txt = recovery._format_receipts_section([{"receipt_id": "r-c", "status": "completed", "exit_code": 0, "verdict": "review_approved", "review_decision_token": "APPROVE", "review_decision_explicit": True, "final_text": "表面通过\nVERDICT: REJECT"}], [])
                self.assertTrue("审查否决" in sec_txt and "审查通过" not in sec_txt)
                ws_ex = root / "ws_ex"
                ex_dir = core.local_state_receipt_dir(ws_ex, create=True)
                assert ex_dir is not None
                [(ex_dir / f"explicit-{i}.json").write_text(json.dumps({"status": "completed", "verdict": "REJECT", "exit_code": 2, "summary": "同文否决"}, ensure_ascii=False), encoding="utf-8") for i in (1, 2)]
                ex_rows = recovery.load_recent_receipt_objects(ws_ex)[0]
                ex_alert = recovery.build_top_receipt_alert(ex_rows)
                self.assertEqual(({r["receipt_id"] for r in ex_rows}, "`explicit-1`" in ex_alert and "`explicit-2`" in ex_alert, session_store._normalize_receipt_dict({"verdict": "REJECT"}, "explicit-1")["_anonymous_id"]), ({"explicit-1", "explicit-2"}, True, True))

    def test_transcript_meta_delegated_cards_cursor_tail_and_sqlite(self) -> None:
        with tempfile.TemporaryDirectory(prefix="l1-extra-tx-") as tmp:
            root = Path(tmp).resolve()
            bad_meta = root / "mismatch.jsonl"
            bad_meta.write_text("\n".join([json.dumps({"type": "session_meta", "payload": {"id": "sess-other"}}), json.dumps({"type": "event_msg", "payload": {"type": "user_message", "message": "异源串入"}}), json.dumps({"type": "event_msg", "payload": {"type": "agent_message", "message": "异源回复"}})]) + "\n", encoding="utf-8")
            self.assertEqual((transcript.extract_user_words_from_jsonl(bad_meta, "sess-mine"), transcript.inspect_turn_activity(bad_meta, "sess-mine")["user_turn_count"], transcript.inspect_last_assistant_turn(bad_meta, "sess-mine")[0]), ([], 0, ""))
            deleg_msg = root / "deleg_msg.jsonl"
            deleg_msg.write_text(json.dumps({"type": "SYSTEM_MESSAGE", "step_index": 0, "message": {"content": "[Message] timestamp=2026-12-29T00:00:00Z sender=12345678-1234-1234-1234-123456789abc content=task"}}) + "\n", encoding="utf-8")
            self.assertTrue(transcript.is_delegated_agy_transcript(deleg_msg))
            self.assertEqual((transcript._declared_session({"session_id": "s1", "tool_name": "ask_question", "tool_response": json.dumps({"session_id": "s2", "answers": {"q": "ok"}})}), transcript._declared_session({"type": "GENERIC", "session_id": "sc", "call_id": "k", "status": "done", "result": {"session_id": "other", "answers": {"q1": "甲"}}})), (None, None))
            self.assertEqual(transcript.extract_question_card_answers({"toolOutput": {"answers": [{"id": "q1", "status": "cancelled"}], "answerMap": {"q1": ["旧答案"]}}}), [])

            card_tp = root / "cards.jsonl"
            card_tp.write_text("\n".join([json.dumps({"type": "PLANNER_RESPONSE", "tool_calls": [{"name": "ask_question", "id": "c1"}, {"name": "ask_question"}]}), json.dumps({"type": "CORTEX_STEP_TYPE_GENERIC", "call_id": "c1", "status": "running", "content": "Q1: 题1\nA1: 半成品"}), json.dumps({"type": "CORTEX_STEP_TYPE_GENERIC", "status": "cancelled"}), json.dumps({"type": "CORTEX_STEP_TYPE_GENERIC", "call_id": "c1", "status": "done", "content": "Q1: 题1\nA1: ok"})]) + "\n", encoding="utf-8")
            self.assertEqual(transcript.inspect_turn_activity(card_tp, "sc")["pending_cards"], [])
            c_words = transcript.extract_user_words_from_jsonl(card_tp, "sc")
            self.assertTrue(len(c_words) == 1 and bool(c_words[0].get("turn_key")) and c_words[0]["content"] == "【提问卡选择】\nA1: ok")
            card2 = root / "cards2.jsonl"
            card2.write_text("\n".join([json.dumps({"type": "PLANNER_RESPONSE", "tool_calls": [{"name": "ask_question", "id": "k1"}, {"name": "ask_question", "id": "k2"}]}), json.dumps({"type": "CORTEX_STEP_TYPE_GENERIC", "call_id": "k2", "status": "done", "toolOutput": {"call_id": "other", "answers": {"q1": "串号"}}}), json.dumps({"type": "CORTEX_STEP_TYPE_GENERIC", "toolOutput": {"call_id": "k1", "answer_map": {"q1": ["cancelled"]}}}), json.dumps({"type": "CORTEX_STEP_TYPE_GENERIC", "call_id": "k2", "status": "done", "content": "Q1: 题2\nA1: 定稿"}), json.dumps({"type": "tool_result", "tool_name": "ask_question", "call_id": "k2", "toolOutput": {"answers": [{"id": "q1", "question": "题2", "selected": ["定稿"]}]}})]) + "\n", encoding="utf-8")
            self.assertEqual((transcript.inspect_turn_activity(card2, "sc2")["pending_cards"], transcript.inspect_turn_activity(card2, "sc2")["user_turn_count"], [w["content"] for w in transcript.extract_user_words_from_jsonl(card2, "sc2")]), ([], 1, ["【提问卡选择】\nA1: 定稿"]))
            card3, st_sur = root / "cards3.jsonl", {}
            card3.write_bytes(("\n".join([json.dumps({"type": "ASK_QUESTION", "id": "c"}), json.dumps({"type": "ASK_QUESTION", "id": "c", "status": "cancelled"}), json.dumps({"type": "ASK_QUESTION", "id": "keep"}), json.dumps({"type": "CORTEX_STEP_TYPE_GENERIC", "call_id": "keep", "status": "done", "toolOutput": {"name": "other", "answers": {"q1": "伪"}}}), json.dumps({"type": "CORTEX_STEP_TYPE_GENERIC", "call_id": "keep", "status": "cancelled", "toolOutput": {"name": "other"}}), '{"type":"tool_result","tool_name":"ask_question","call_id":"u\\ud800","toolOutput":{"answers":{"q1":"ok\\ud800"}}}', json.dumps({"type": "tool_result", "tool_name": "ask_question", "call_id": "m1", "toolOutput": {"answers": {"q1": "ok"}}}), json.dumps({"type": "tool_result", "tool_name": "ask_question", "call_id": "m1", "toolOutput": {"answers": {"q1": "ok\nQ2: more"}}})]) + "\n").encode("utf-8"))
            self.assertEqual((transcript.inspect_turn_activity(card3, "sc3")["pending_cards"], len(transcript.extract_user_words_from_jsonl(card3, "sc3", _status=st_sur)), bool(st_sur.get("read_failed"))), ([["ask_question", "keep"]], 3, False))
            card4 = root / "cards4.jsonl"
            card4.write_text("\n".join([json.dumps({"type": "ASK_QUESTION", "session_id": "sc", "id": "k"}), json.dumps({"type": "GENERIC", "session_id": "sc", "call_id": "k", "status": "done", "result": {"session_id": "other", "answers": {"q1": "甲"}}}, ensure_ascii=False), json.dumps({"type": "ASK_QUESTION", "session_id": "sc", "id": "k2"}), json.dumps({"type": "user", "session_id": "sc", "content": "新指令"}, ensure_ascii=False)]) + "\n", encoding="utf-8")
            self.assertEqual((transcript.inspect_turn_activity(card4, "sc")["pending_cards"], [w["content"] for w in transcript.extract_user_words_from_jsonl(card4, "sc")]), ([], ["新指令"]))
            card5, ev_c5 = root / "cards5.jsonl", []
            card5.write_text("\n".join([json.dumps({"type": "ASK_QUESTION", "id": "k"}), json.dumps({"type": "tool_result", "tool_name": "ask_question", "call_id": "k", "toolOutput": {"hidden": True, "answers": {"q1": "隐去"}}}, ensure_ascii=False), json.dumps({"type": "tool_result", "tool_name": "ask_question", "call_id": "k", "status": "cancelled", "output": {"hidden": True}})]) + "\n", encoding="utf-8")
            act_c5 = transcript.inspect_turn_activity(card5, "sc5", new_user_events=ev_c5)
            self.assertEqual((act_c5["pending_cards"], act_c5["user_turn_count"], ev_c5, transcript.extract_user_words_from_jsonl(card5, "sc5")), ([["ask_question", "k"]], 0, [], []))
            merged_sh = transcript.merge_codex_shard_user_words([{"content": "【提问卡选择】\nA1: ok", "turn_key": "1" * 64}, {"content": "【提问卡选择】\nA1: ok"}], [{"content": "【提问卡选择】\nA1: ok", "turn_key": "2" * 64}])
            self.assertEqual([m.get("turn_key") for m in merged_sh], ["1" * 64, "2" * 64])

            nolf = root / "nolf.jsonl"
            nolf.write_bytes(json.dumps({"type": "USER_INPUT", "step_index": 1, "content": "无换行合法指令"}, ensure_ascii=False).encode("utf-8"))
            self.assertEqual((transcript.inspect_turn_activity(nolf, "sn")["user_turn_count"], [w["content"] for w in transcript.extract_user_words_from_jsonl(nolf, "sn")]), (1, ["无换行合法指令"]))
            nolf_c, ev_nc = root / "nolf_card.jsonl", []
            nolf_c.write_bytes((json.dumps({"type": "ASK_QUESTION", "id": "nc1"}) + "\n" + json.dumps({"type": "CORTEX_STEP_TYPE_GENERIC", "call_id": "nc1", "status": "done", "content": "Q1: 题\nA1: 无换行答复"}, ensure_ascii=False)).encode("utf-8"))
            act_nc = transcript.inspect_turn_activity(nolf_c, "snc", new_user_events=ev_nc)
            self.assertEqual((act_nc["pending_cards"], act_nc["user_turn_count"], act_nc["substantive_user_turns"], ev_nc, [w["content"] for w in transcript.extract_user_words_from_jsonl(nolf_c, "snc")]), ([], 1, 1, [("【提问卡选择】\nA1: 无换行答复", hashlib.sha256(b"card:nc1").hexdigest(), True)], ["【提问卡选择】\nA1: 无换行答复"]))
            ev_nc2, ev_nc3 = [], []
            act_nc2 = transcript.inspect_turn_activity(nolf_c, "snc", prev_cursor=act_nc, new_user_events=ev_nc2)
            nolf_c.write_bytes(nolf_c.read_bytes() + b"\n")
            act_nc3 = transcript.inspect_turn_activity(nolf_c, "snc", prev_cursor=act_nc2, new_user_events=ev_nc3)
            nolf_u, ev_u1, ev_u2, ev_u3, ev_u4, ev_uf = root / "nolf_u.jsonl", [], [], [], [], []
            nolf_u.write_bytes((json.dumps({"type": "PLANNER_RESPONSE", "tool_calls": [{"name": "ask_question"}]}) + "\n" + json.dumps({"type": "CORTEX_STEP_TYPE_GENERIC", "status": "done", "content": "Q1: 题\nA1: 无号答"}, ensure_ascii=False)).encode("utf-8"))
            cu1 = transcript.inspect_turn_activity(nolf_u, "su", new_user_events=ev_u1)
            cu2 = transcript.inspect_turn_activity(nolf_u, "su", prev_cursor=cu1, new_user_events=ev_u2)
            nolf_u.write_bytes(nolf_u.read_bytes() + b"\r\n")
            cu3 = transcript.inspect_turn_activity(nolf_u, "su", prev_cursor=cu2, new_user_events=ev_u3)
            cu4 = transcript.inspect_turn_activity(nolf_u, "su", prev_cursor=cu3, new_user_events=ev_u4)
            transcript.inspect_turn_activity(nolf_u, "su", new_user_events=ev_uf)
            self.assertEqual((ev_nc2, ev_nc3, act_nc2["cursor_reset"], act_nc3["cursor_reset"], len(ev_u1), ev_u2, ev_u3, ev_u4, cu2["user_turn_count"], cu3["user_turn_count"], cu4["user_turn_count"], cu2["cursor_reset"], cu3["cursor_reset"], ev_u1 == ev_uf), ([], [], False, False, 1, [], [], [], 1, 1, 1, False, False, True))
            self.assertTrue(transcript.inspect_turn_activity(nolf, "sn", prev_cursor={**transcript.inspect_turn_activity(nolf, "sn"), "checkpoint_count": 2, "latest_checkpoint_step": 9})["cursor_reset"])

            tr_tp = root / "trunc.jsonl"
            tr_tp.write_text(json.dumps({"type": "USER_INPUT", "step_index": 1, "content": "长前缀" * 40}) + "\n", encoding="utf-8")
            cur_tr, orig_fstat, fstat_n = transcript.inspect_turn_activity(tr_tp, "st"), os.fstat, [0]

            def _shrunk_fstat(fd: int) -> os.stat_result:
                st0 = orig_fstat(fd)
                fstat_n[0] += 1
                if fstat_n[0] == 2:
                    tr_tp.write_text(json.dumps({"type": "USER_INPUT", "step_index": 1, "content": "短"}) + "\n", encoding="utf-8")
                    return os.stat_result((*st0[:6], 4, *st0[7:]))
                return st0

            with mock.patch.object(os, "fstat", side_effect=_shrunk_fstat):
                act_tr = transcript.inspect_turn_activity(tr_tp, "st", prev_cursor=cur_tr, _verify_content=True)
            self.assertTrue(act_tr["cursor_reset"] and act_tr["user_turn_count"] == 1)
            nolf_tr, ev_nolf, fn2 = root / "nolf_tr.jsonl", [], [0]
            nolf_tr.write_bytes(json.dumps({"type": "USER_INPUT", "step_index": 1, "content": "瞬时消失"}, ensure_ascii=False).encode("utf-8"))
            def _zero_fstat(fd: int) -> os.stat_result:
                st0, fn2[0] = orig_fstat(fd), fn2[0] + 1
                return (nolf_tr.write_bytes(b""), os.stat_result((*st0[:6], 0, *st0[7:])))[1] if fn2[0] == 2 else st0
            with mock.patch.object(os, "fstat", side_effect=_zero_fstat):
                self.assertEqual((transcript.inspect_turn_activity(nolf_tr, "sn0", new_user_events=ev_nolf)["user_turn_count"], ev_nolf), (0, []))
            sh_tp = root / "shrunk_cache.jsonl"
            sh_tp.write_bytes((json.dumps({"type": "USER_INPUT", "step_index": 1, "content": "行一"}) + "\n" + json.dumps({"type": "USER_INPUT", "step_index": 2, "content": "未完行二"})).encode("utf-8"))
            cur_sh, st_sh0 = transcript.inspect_turn_activity(sh_tp, "ssh"), sh_tp.lstat()
            sh_tp.write_bytes((json.dumps({"type": "USER_INPUT", "step_index": 1, "content": "行一"}) + "\n").encode("utf-8"))
            os.utime(sh_tp, ns=(st_sh0.st_atime_ns, st_sh0.st_mtime_ns))
            st_sh1 = sh_tp.lstat()
            with mock.patch.object(Path, "lstat", return_value=st_sh0), mock.patch.object(os, "fstat", side_effect=[st_sh0, st_sh1]): exp_fail = bool(transcript.inspect_turn_activity(sh_tp, "ssh", _expected_stat=st_sh0).get("read_failed"))
            leg_sh = {k: v for k, v in cur_sh.items() if k != "file_size"}
            self.assertEqual((exp_fail, transcript.inspect_turn_activity(sh_tp, "ssh", prev_cursor=cur_sh)["user_turn_count"], transcript.inspect_turn_activity(sh_tp, "ssh", prev_cursor=cur_sh)["cursor_reset"], transcript.inspect_turn_activity(sh_tp, "ssh", prev_cursor=leg_sh)["user_turn_count"], transcript.inspect_turn_activity(sh_tp, "ssh", prev_cursor=leg_sh)["cursor_reset"]), (True, 1, True, 1, True))
            sh_p = root / "shrunk_pend.jsonl"
            sh_p.write_bytes((json.dumps({"type": "USER_INPUT", "step_index": 1, "content": "行一"}) + "\n" + json.dumps({"type": "ASK_QUESTION", "id": "q1"})).encode("utf-8"))
            cur_sp = transcript.inspect_turn_activity(sh_p, "ssp")
            sh_p.write_bytes((json.dumps({"type": "USER_INPUT", "step_index": 1, "content": "行一"}) + "\n").encode("utf-8"))
            act_sp = transcript.inspect_turn_activity(sh_p, "ssp", prev_cursor=cur_sp)
            self.assertEqual((cur_sp["user_turn_count"], act_sp["user_turn_count"], act_sp["cursor_reset"], act_sp["pending_cards"]), (1, 1, True, []))

            tail_raw = b"\n".join([json.dumps({"type": "assistant", "message": {"role": "assistant", "content": "旧回复" + ("a" * 30000)}}).encode("utf-8"), json.dumps({"type": "USER_INPUT", "content": "新提问" + ("b" * 260000)}).encode("utf-8"), json.dumps({"type": "CHECKPOINT", "step_index": 5}).encode("utf-8")]) + b"\n"
            p_plain, p_zst = root / "tail.jsonl", root / "tail.jsonl.zst"
            p_plain.write_bytes(tail_raw)
            p_zst.write_bytes(zstd.compress(tail_raw))
            self.assertEqual(transcript.inspect_last_assistant_turn(p_plain), transcript.inspect_last_assistant_turn(p_zst))
            over_zst = root / "over_meta.jsonl.zst"
            over_zst.write_bytes(zstd.compress(b"\n" + json.dumps({"type": "session_meta", "payload": {"id": "other", "pad": "x" * (core.CODEX_META_MAX_LINE_BYTES + 128)}}).encode() + b"\n" + json.dumps({"type": "event_msg", "payload": {"type": "user_message", "message": "异源原话"}}).encode() + b"\n" + json.dumps({"type": "event_msg", "payload": {"type": "agent_message", "message": "异源泄露"}}).encode() + b"\n"))
            self.assertEqual((transcript.inspect_last_assistant_turn(over_zst, "mine")[0], transcript.extract_user_words_from_jsonl(over_zst, "mine"), transcript.inspect_turn_activity(over_zst, "mine")["user_turn_count"]), ("", [], 0))

            ch, db_path = root / "codex_home", root / "codex_home" / "thread_history_1.sqlite"
            ch.mkdir()
            with contextlib.closing(sqlite3.connect(db_path)) as conn:
                conn.executescript("CREATE TABLE messages (thread_id TEXT, session_id TEXT, role TEXT, content TEXT, created_at_ms INTEGER); CREATE INDEX idx_m ON messages(thread_id); INSERT INTO messages VALUES ('thr', 'thr', 'assistant', '仅助手', 100); CREATE TABLE user_prompts (thread_id TEXT, session_id TEXT, prompt TEXT, created_at_ms INTEGER); CREATE INDEX idx_u ON user_prompts(thread_id); INSERT INTO user_prompts VALUES ('thr', 'thr', '根首问', 1000), ('thr_zzz', 'thr_zzz', '早分片', 2000), ('thr_aaa', 'thr_aaa', '晚分片', 3000);")
            normal_res = [w["content"] for w in transcript.extract_codex_sqlite_user_words("thr", ch)]
            self.assertEqual(normal_res, ["根首问", "早分片", "晚分片"])
            with contextlib.closing(sqlite3.connect(db_path)) as ro_conn, mock.patch.object(transcript, "_open_codex_sqlite_readonly", return_value=contextlib.nullcontext((ro_conn, True))):
                self.assertEqual([w["content"] for w in transcript.extract_codex_sqlite_user_words("thr", ch)], normal_res)
            self.assertTrue(all(session_store._sqlite_ts_sort_key({"created_at": v}, {}) == (2, 0.0) for v in (10**309, float("nan"), float("inf"), "NaN", "1e309")) and session_store._sqlite_ts_sort_key({"timestamp": "bad", "created_at": 1735689600}, {}) == (0, 1735689600.0) and session_store._sqlite_ts_sort_key({"created_at_ms": 1000}, {}) == (0, 1.0))
            with contextlib.closing(sqlite3.connect(ch / "thread_history_2.sqlite")) as c2:
                c2.executescript("CREATE TABLE messages (thread_id TEXT, session_id TEXT, role TEXT, content TEXT, created_at_ms INTEGER, timestamp TEXT, created_at INTEGER); INSERT INTO messages VALUES ('t2', 't2', 'user', '根问', NULL, NULL, 0), ('t2_zzz', 't2_zzz', 'user', '早片', NULL, 'bad', 200), ('t2_aaa', 't2_aaa', 'user', '晚片', NULL, 'NaN', NULL), ('t3', 't3', 'user', '后插晚问', NULL, NULL, 30), ('t3', 't3', 'user', '先发早问', NULL, '1970-01-01T00:00:10Z', NULL), ('t3_z', 't3_z', 'user', '一秒片', 1000, NULL, NULL), ('t3_a', 't3_a', 'user', '两秒片', NULL, NULL, 2); CREATE TABLE thread_items (thread_id TEXT, item_type TEXT, item_json TEXT, created_at_ms INTEGER, created_at INTEGER); INSERT INTO thread_items VALUES ('tm', 'userMessage', '{\"type\":\"userMessage\",\"content\":\"继续\"}', 1000, NULL), ('tm', 'agentMessage', '{\"type\":\"agentMessage\",\"content\":\"已回复\"}', NULL, 2), ('tm', 'userMessage', '{\"type\":\"userMessage\",\"content\":\"继续\"}', 3000, NULL);")
            self.assertEqual([(w["content"], w["timestamp"]) for w in transcript.extract_codex_sqlite_user_words("t2", ch)], [("根问", "0"), ("早片", "200"), ("晚片", "")])
            self.assertEqual([w["content"] for w in transcript.extract_codex_sqlite_user_words("t3", ch)], ["先发早问", "后插晚问", "一秒片", "两秒片"])
            self.assertEqual([w["content"] for w in transcript.extract_codex_sqlite_user_words("tm", ch)], ["继续", "继续"])
            with contextlib.closing(sqlite3.connect(ch / "thread_history_2.sqlite")) as c3: c3.executemany("INSERT INTO thread_items VALUES (?, ?, ?, ?, ?)", [("tm4k", "userMessage", '{"type":"userMessage","content":"继续"}', 1000, None), ("tm4k", "agentMessage", '{"type":"agentMessage","content":"已回复"}', 2000, None), ("tm4k", "userMessage", '{"type":"userMessage","content":"继续"}', 3000, None), *(("tm4k", "agentMessage", '{"type":"agentMessage","content":"填充"}', None, i) for i in range(4, 4100)), *(("tm4kp", "agentMessage", '{"type":"agentMessage","content":"前置"}', None, i) for i in range(1, 4097)), ("tm4kp", "userMessage", '{"type":"userMessage","content":"继续"}', 4999000, None), ("tm4kp", "agentMessage", '{"type":"agentMessage","content":"已回复"}', 5000000, None), ("tm4kp", "userMessage", '{"type":"userMessage","content":"继续"}', 5001000, None)]); c3.commit(); self.assertEqual(([w["content"] for w in transcript.extract_codex_sqlite_user_words("tm4k", ch)], [w["content"] for w in transcript.extract_codex_sqlite_user_words("tm4kp", ch)]), (["继续", "继续"], ["继续", "继续"]))

    def test_sqlite_int64_min_timestamp_and_hidden_gap_window(self) -> None:
        min_i64 = -(1 << 63)
        max_i64 = (1 << 63) - 1
        for extreme in (min_i64, max_i64, str(min_i64), str(max_i64)):
            self.assertIsNone(session_store._parse_sqlite_ts_cell(extreme, "created_at"))
            self.assertIsNone(session_store._parse_sqlite_ts_cell(extreme, "created_at_ms"))
            self.assertEqual(session_store._sqlite_ts_sort_key({"created_at": extreme}, {}), (2, 0.0))
        self.assertEqual(
            session_store._sqlite_ts_sort_key({"timestamp": min_i64, "created_at": 1735689600}, {}),
            (0, 1735689600.0),
        )

        with tempfile.TemporaryDirectory(prefix="l1-extra-sql64-") as tmp:
            ch = Path(tmp).resolve() / "codex_home"
            ch.mkdir()
            with contextlib.closing(sqlite3.connect(ch / "thread_history_1.sqlite")) as conn:
                conn.executescript(
                    "CREATE TABLE messages ("
                    "thread_id TEXT, session_id TEXT, role TEXT, content TEXT, "
                    "created_at_ms INTEGER, timestamp TEXT, created_at INTEGER);"
                    "CREATE TABLE thread_items ("
                    "thread_id TEXT, item_type TEXT, item_json TEXT, "
                    "created_at_ms INTEGER, created_at INTEGER);"
                )
                conn.executemany(
                    "INSERT INTO messages VALUES (?, ?, ?, ?, ?, ?, ?)",
                    [
                        ("m-min", "m-min", "user", "继续", None, None, 10),
                        ("m-min", "m-min", "assistant", "分隔答复", None, None, min_i64),
                        ("m-min", "m-min", "user", "继续", None, None, 20),
                        ("m-ms", "m-ms", "user", "首条原话", min_i64, "1970-01-01T00:00:05Z", None),
                        ("m-ms", "m-ms", "assistant", "极端毫秒", min_i64, None, None),
                        ("m-ms", "m-ms", "user", "次条原话", None, None, 10),
                    ],
                )
                rows_items = [
                    ("ti-hid", "userMessage", '{"type":"userMessage","content":"继续"}', 1000, None),
                    *(
                        ("ti-hid", "agentMessage", '{"type":"agentMessage","hidden":true,"content":"隐式推理"}', 1000 + i, None)
                        for i in range(1, 4097)
                    ),
                    ("ti-hid", "agentMessage", '{"type":"agentMessage","content":"可见答复"}', None, 6),
                    ("ti-hid", "userMessage", '{"type":"userMessage","content":"继续"}', 7000, None),
                    ("ti-ishid", "userMessage", '{"type":"userMessage","content":"继续"}', 1000, None),
                    *(
                        ("ti-ishid", "agentMessage", '{"type":"agentMessage","is_hidden":true,"content":"隐式步骤"}', None, i)
                        for i in range(2, 4098)
                    ),
                    ("ti-ishid", "agentMessage", '{"type":"agentMessage","content":"可见答复"}', 5000000, None),
                    ("ti-ishid", "userMessage", '{"type":"userMessage","content":"继续"}', 6000000, None),
                    ("ti-only-hid", "userMessage", '{"type":"userMessage","content":"继续"}', 1000, None),
                    *(
                        ("ti-only-hid", "agentMessage", '{"type":"agentMessage","hidden":true,"content":"无可见答复"}', 1000 + i, None)
                        for i in range(1, 64)
                    ),
                    ("ti-only-hid", "userMessage", '{"type":"userMessage","content":"继续"}', 9000, None),
                    ("ti-jmin", "userMessage", '{"type":"userMessage","content":"继续","created_at":10}', None, None),
                    (
                        "ti-jmin",
                        "agentMessage",
                        json.dumps({"type": "agentMessage", "content": "已回复", "created_at": min_i64}, ensure_ascii=False),
                        None,
                        None,
                    ),
                    ("ti-jmin", "userMessage", '{"type":"userMessage","content":"继续","created_at":20}', None, None),
                ]
                conn.executemany("INSERT INTO thread_items VALUES (?, ?, ?, ?, ?)", rows_items)
                conn.commit()

            self.assertEqual([w["content"] for w in transcript.extract_codex_sqlite_user_words("m-min", ch)], ["继续", "继续"])
            self.assertEqual(
                [(w["content"], w["timestamp"]) for w in transcript.extract_codex_sqlite_user_words("m-ms", ch)],
                [("首条原话", "1970-01-01T00:00:05Z"), ("次条原话", "10")],
            )
            self.assertEqual([w["content"] for w in transcript.extract_codex_sqlite_user_words("ti-hid", ch)], ["继续", "继续"])
            self.assertEqual([w["content"] for w in transcript.extract_codex_sqlite_user_words("ti-ishid", ch)], ["继续", "继续"])
            self.assertEqual([w["content"] for w in transcript.extract_codex_sqlite_user_words("ti-only-hid", ch)], ["继续"])
            self.assertEqual([w["content"] for w in transcript.extract_codex_sqlite_user_words("ti-jmin", ch)], ["继续", "继续"])

    def test_question_card_repeat_user_clear_distinct_questions_and_name_conflict(self) -> None:
        with tempfile.TemporaryDirectory(prefix="l1-extra-qcard-") as tmp:
            root = Path(tmp).resolve()

            for idx, suffix in enumerate((b"", b"\n")):
                tp_clear = root / f"clear_pending_{idx}.jsonl"
                raw_clear = "\n".join(
                    [
                        json.dumps({"type": "user", "content": "继续"}, ensure_ascii=False),
                        json.dumps({"type": "ASK_QUESTION", "id": "c_late"}),
                        json.dumps({"type": "user", "content": "继续"}, ensure_ascii=False),
                        json.dumps(
                            {
                                "type": "CORTEX_STEP_TYPE_GENERIC",
                                "call_id": "c_late",
                                "status": "done",
                                "content": "Q1: 待确认项\nA1: 迟到答复",
                            },
                            ensure_ascii=False,
                        ),
                    ]
                ).encode("utf-8") + suffix
                tp_clear.write_bytes(raw_clear)
                act_clear = transcript.inspect_turn_activity(tp_clear, "s_clear")
                self.assertEqual(act_clear["pending_cards"], [])
                self.assertEqual(act_clear["user_turn_count"], 2)
                self.assertEqual(
                    [w["content"] for w in transcript.extract_user_words_from_jsonl(tp_clear, "s_clear")],
                    ["继续", "继续"],
                )

            tp_cancel_sep = root / "cancel_sep.jsonl"
            tp_cancel_sep.write_text(
                "\n".join(
                    [
                        json.dumps({"type": "user", "content": "继续"}, ensure_ascii=False),
                        json.dumps({"type": "ASK_QUESTION", "id": "c_can"}),
                        json.dumps({"type": "ASK_QUESTION", "id": "c_can", "status": "cancelled"}),
                        json.dumps({"type": "user", "content": "继续"}, ensure_ascii=False),
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            self.assertEqual(
                [w["content"] for w in transcript.extract_user_words_from_jsonl(tp_cancel_sep, "s_can")],
                ["继续", "继续"],
            )

            tp_multi_q = root / "same_cid_distinct_q.jsonl"
            tp_multi_q.write_text(
                "\n".join(
                    [
                        json.dumps(
                            {
                                "type": "tool_result",
                                "tool_name": "ask_question",
                                "call_id": "cid_same",
                                "toolOutput": {"answers": [{"id": "q1", "question": "保留甲", "selected": ["同意"]}]},
                            },
                            ensure_ascii=False,
                        ),
                        json.dumps(
                            {
                                "type": "tool_result",
                                "tool_name": "ask_question",
                                "call_id": "cid_same",
                                "toolOutput": {"answers": [{"id": "q2", "question": "保留乙", "selected": ["同意"]}]},
                            },
                            ensure_ascii=False,
                        ),
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            words_mq = [w["content"] for w in transcript.extract_user_words_from_jsonl(tp_multi_q, "s_mq")]
            self.assertEqual(len(words_mq), 2)
            self.assertIn("保留甲", words_mq[0])
            self.assertIn("保留乙", words_mq[1])
            self.assertEqual(transcript.inspect_turn_activity(tp_multi_q, "s_mq")["user_turn_count"], 2)

            tp_xformat = root / "cross_format_refine.jsonl"
            tp_xformat.write_text(
                "\n".join(
                    [
                        json.dumps({"type": "ASK_QUESTION", "id": "cid_xf"}),
                        json.dumps(
                            {
                                "type": "CORTEX_STEP_TYPE_GENERIC",
                                "call_id": "cid_xf",
                                "status": "done",
                                "content": "A1: 同意",
                            },
                            ensure_ascii=False,
                        ),
                        json.dumps(
                            {
                                "type": "tool_result",
                                "tool_name": "ask_question",
                                "call_id": "cid_xf",
                                "toolOutput": {"answers": [{"id": "q1", "question": "保留甲", "selected": ["同意"]}]},
                            },
                            ensure_ascii=False,
                        ),
                        json.dumps(
                            {
                                "type": "tool_result",
                                "tool_name": "ask_question",
                                "call_id": "cid_xf",
                                "toolOutput": {"answers": [{"id": "q2", "question": "保留乙", "selected": ["同意"]}]},
                            },
                            ensure_ascii=False,
                        ),
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            words_xf = [w["content"] for w in transcript.extract_user_words_from_jsonl(tp_xformat, "s_xf")]
            self.assertEqual(words_xf, ["【提问卡选择】\nA1: 同意", "【提问卡选择】\nQ1: 保留乙\nA1: 同意"])

            tp_conflict = root / "name_conflict.jsonl"
            tp_conflict.write_text(
                "\n".join(
                    [
                        json.dumps({"type": "ASK_QUESTION", "id": "c"}),
                        json.dumps(
                            {
                                "type": "ASK_QUESTION",
                                "id": "c",
                                "status": "done",
                                "toolOutput": {"name": "request_user_input", "answers": {"q1": "错配答复"}},
                            },
                            ensure_ascii=False,
                        ),
                        json.dumps(
                            {
                                "type": "ASK_QUESTION",
                                "id": "c",
                                "status": "cancelled",
                                "output": {"name": "request_user_input"},
                            }
                        ),
                        json.dumps(
                            {
                                "type": "CORTEX_STEP_TYPE_GENERIC",
                                "call_id": "c",
                                "status": "done",
                                "content": "Q1: 边界条件\nA1: 保守格式",
                            },
                            ensure_ascii=False,
                        ),
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            act_conf = transcript.inspect_turn_activity(tp_conflict, "s_conf")
            self.assertEqual(act_conf["pending_cards"], [])
            self.assertEqual(act_conf["user_turn_count"], 1)
            self.assertEqual(
                [w["content"] for w in transcript.extract_user_words_from_jsonl(tp_conflict, "s_conf")],
                ["【提问卡选择】\nA1: 保守格式"],
            )

    def test_receipt_local_body_priority_and_inline_unclosed_quote_masking(self) -> None:
        tag = recovery.REDACTED_SECRET_TOKEN
        mask = recovery.mask_sensitive_user_text
        for raw_txt, expected_txt in (
            ('`cmd --token=,A,,"B C`', f"`cmd --token={tag}`"),
            ('`cmd --api-key "abc def`', f"`cmd --api-key {tag}`"),
            ("`cmd --api-key 'abc def`", f"`cmd --api-key {tag}`"),
            ('``cmd --token=,A,,"B ` C``', f"``cmd --token={tag}``"),
            ('执行`cmd --token=,A,,"B C`与`cmd --api-key "abc def`。', f"执行`cmd --token={tag}`与`cmd --api-key {tag}`。"),
            ('先试 --token=plain123 再试 ``cmd --api-key "a`b c``', f"先试 --token={tag} 再试 ``cmd --api-key {tag}``"),
            ('\'cmd --api-key "abc def\'', f"'cmd --api-key {tag}'"),
        ):
            with self.subTest(raw_txt=raw_txt):
                masked_once = mask(raw_txt)
                self.assertEqual(masked_once, expected_txt)
                self.assertEqual(mask(masked_once), expected_txt)

        loc_raw = {"receipt_id": "r-mem", "status": "completed", "compaction_detected": True, "exit_code": 5, "summary": "local A"}
        cld_raw = {"receipt_id": "r-mem", "status": "completed", "compaction_detected": True, "verdict": "REJECT", "exit_code": 5, "summary": "cloud A"}
        mem_direct = session_store._merge_same_id_receipts(loc_raw, cld_raw)
        self.assertEqual(session_store._receipt_alert_badges(mem_direct), ["[COMPACTED]", "REJECT"])
        self.assertEqual(mem_direct["summary"], "local A；cloud A")
        loc_marked = session_store._normalize_receipt_dict(loc_raw, from_disk=True, is_local=True)
        cld_marked = session_store._normalize_receipt_dict(cld_raw, from_disk=True, is_local=False)
        for first, second in ((loc_marked, cld_marked), (cld_marked, loc_marked)):
            merged_pair = session_store._merge_same_id_receipts(first, second)
            self.assertEqual(session_store._receipt_alert_badges(merged_pair), ["[COMPACTED]", "REJECT"])
            self.assertEqual(merged_pair["exit_code"], 5)
            self.assertEqual(merged_pair["summary"], "local A；cloud A")

        with tempfile.TemporaryDirectory(prefix="l1-extra-rcbody-") as tmp:
            root = Path(tmp).resolve()
            ws, rc_root = root / "ws", root / "rc_state"
            cloud_dir = ws / ".cae" / "cloud_status"
            cloud_dir.mkdir(parents=True)
            with mock.patch.dict(os.environ, {"UGUARD_RECEIPT_STATE_DIR": str(rc_root)}, clear=False):
                loc_dir = core.local_state_receipt_dir(ws, create=True)
                assert loc_dir is not None
                (loc_dir / "dual_a.final.json").write_text(json.dumps({**loc_raw, "receipt_id": "dual-a"}), encoding="utf-8")
                (cloud_dir / "dual_a.json").write_text(json.dumps({**cld_raw, "receipt_id": "dual-a"}), encoding="utf-8")
                (loc_dir / "same_v.final.json").write_text(json.dumps({"receipt_id": "same-v", "status": "completed", "verdict": "REJECT", "summary": "local R"}), encoding="utf-8")
                (cloud_dir / "same_v.json").write_text(json.dumps({"receipt_id": "same-v", "status": "completed", "verdict": "REJECT", "compaction_detected": True, "exit_code": 5, "summary": "cloud R"}), encoding="utf-8")
                (loc_dir / "empty_b.final.json").write_text(json.dumps({"receipt_id": "empty-b", "status": "completed", "compaction_detected": True, "exit_code": 5, "summary": "   "}), encoding="utf-8")
                (cloud_dir / "empty_b.json").write_text(json.dumps({"receipt_id": "empty-b", "status": "completed", "verdict": "REJECT", "exit_code": 2, "summary": "cloud empty fallback"}), encoding="utf-8")
                (loc_dir / "run_b.running.json").write_text(json.dumps({"receipt_id": "run-b", "status": "running", "summary": "local running"}), encoding="utf-8")
                (cloud_dir / "run_b.json").write_text(json.dumps({"receipt_id": "run-b", "status": "completed", "verdict": "REJECT", "exit_code": 2, "summary": "cloud run fallback"}), encoding="utf-8")
                (loc_dir / "blank_ft.final.json").write_text(json.dumps({"receipt_id": "blank-ft", "exit_code": 0, "summary": " ", "final_text": "local detail"}), encoding="utf-8")
                (cloud_dir / "blank_ft.json").write_text(json.dumps({"receipt_id": "blank-ft", "exit_code": 0, "summary": "cloud brief"}), encoding="utf-8")
                (loc_dir / "blank_bd.final.json").write_text(json.dumps({"receipt_id": "blank-bd", "exit_code": 0, "summary": "\n\t ", "body": "local body detail"}), encoding="utf-8")
                (cloud_dir / "blank_bd.json").write_text(json.dumps({"receipt_id": "blank-bd", "exit_code": 0, "summary": "cloud body brief"}), encoding="utf-8")
                explicit_pre = [{"receipt_id": "same-v", "status": "completed", "verdict": "REJECT", "exit_code": 5, "summary": "explicit R"}]
                by_id = {r["receipt_id"]: r for r in recovery.load_recent_receipt_objects(ws, explicit_pre, max_items=16)[0]}
                self.assertEqual(session_store._receipt_alert_badges(by_id["dual-a"]), ["[COMPACTED]", "REJECT"])
                self.assertEqual(by_id["dual-a"]["summary"], "local A；cloud A")
                self.assertEqual(session_store._receipt_alert_badges(by_id["same-v"]), ["[COMPACTED]", "REJECT"])
                self.assertEqual(by_id["same-v"]["exit_code"], 5)
                self.assertEqual(by_id["same-v"]["summary"], "local R")
                self.assertEqual(session_store._receipt_alert_badges(by_id["empty-b"]), ["[COMPACTED]", "REJECT"])
                self.assertEqual(by_id["empty-b"]["summary"], "cloud empty fallback")
                self.assertEqual(by_id["run-b"]["summary"], "cloud run fallback")
                self.assertEqual((by_id["blank-ft"].get("final_text"), session_store._clean_receipt_summary(by_id["blank-ft"]), "local detail" in recovery._format_receipts_section([by_id["blank-ft"]], [])), ("local detail", "local detail", True))
                self.assertEqual((by_id["blank-bd"].get("body"), session_store._clean_receipt_summary(by_id["blank-bd"]), session_store._has_receipt_body_text(by_id["blank-bd"])), ("local body detail", "local body detail", True))
                for s_blank in ("", " ", "\n"):
                    anon_pair = [{"exit_code": 5, "summary": s_blank, "final_text": "message A"}, {"exit_code": 5, "summary": s_blank, "final_text": "message B"}]
                    anon_loaded = recovery.load_recent_receipt_objects(root / "empty_ws", anon_pair, max_items=8)[0]
                    anon_alert = recovery.build_top_receipt_alert(anon_loaded)
                    self.assertEqual((len(anon_loaded), len({r.get("_anon_key") for r in anon_loaded}), "message A" in anon_alert and "message B" in anon_alert), (2, 2, True))

    def test_sqlite_invalid_ts_gap_window_and_snake_case_aux_flags(self) -> None:
        min_i64 = -(1 << 63)
        aux_flags = ("isMeta", "is_meta", "isSidechain", "is_sidechain", "isCompactSummary", "is_compact_summary")
        all_hide_flags = ("hidden", "is_hidden", "isHidden", *aux_flags)
        with tempfile.TemporaryDirectory(prefix="l1-extra-sqlgap-") as tmp:
            root = Path(tmp).resolve()
            ch = root / "codex_home"
            ch.mkdir()
            with contextlib.closing(sqlite3.connect(ch / "thread_history_1.sqlite")) as conn:
                conn.executescript(
                    "CREATE TABLE thread_items (thread_id TEXT, item_type TEXT, item_json TEXT, created_at_ms INTEGER, created_at INTEGER, "
                    "is_meta INTEGER DEFAULT 0, is_sidechain INTEGER DEFAULT 0, is_compact_summary INTEGER DEFAULT 0);"
                    "CREATE TABLE messages (thread_id TEXT, session_id TEXT, role TEXT, content TEXT, created_at_ms INTEGER, timestamp TEXT, "
                    "created_at INTEGER, hidden INTEGER DEFAULT 0, is_meta INTEGER DEFAULT 0);"
                )
                rows_base: list[tuple[object, ...]] = []
                for tail_count in (4095, 4096, 4100):
                    tid = f"ti-jmin-{tail_count}"
                    rows_base.extend([
                        (tid, "userMessage", '{"type":"userMessage","content":"继续","created_at":10}', None, None, 0, 0, 0),
                        (tid, "agentMessage", json.dumps({"type": "agentMessage", "content": "已回复", "created_at": min_i64}, ensure_ascii=False), None, None, 0, 0, 0),
                        (tid, "userMessage", '{"type":"userMessage","content":"继续","created_at":20}', None, None, 0, 0, 0),
                        *((tid, "agentMessage", '{"type":"agentMessage","content":"后续填充"}', None, 21 + i, 0, 0, 0) for i in range(tail_count)),
                    ])
                rows_base.extend([
                    ("ti-jmin-mix", "userMessage", '{"type":"userMessage","content":"继续","created_at":10}', None, None, 0, 0, 0),
                    ("ti-jmin-mix", "agentMessage", '{"type":"agentMessage","content":"早到记录","created_at":5}', None, None, 0, 0, 0),
                    ("ti-jmin-mix", "agentMessage", json.dumps({"type": "agentMessage", "content": "无时戳分隔", "created_at": min_i64}, ensure_ascii=False), None, None, 0, 0, 0),
                    ("ti-jmin-mix", "userMessage", '{"type":"userMessage","content":"继续","created_at":20}', None, None, 0, 0, 0),
                    *(("ti-jmin-mix", "agentMessage", '{"type":"agentMessage","content":"后续填充"}', None, 30 + i, 0, 0, 0) for i in range(4096)),
                ])
                for flag in all_hide_flags:
                    tid_reord = f"ti-reord-{flag}"
                    rows_base.extend([
                        (tid_reord, "userMessage", '{"type":"userMessage","content":"继续"}', None, 10, 0, 0, 0),
                        (tid_reord, "agentMessage", '{"type":"agentMessage","content":"可见答复"}', None, min_i64, 0, 0, 0),
                        (tid_reord, "userMessage", '{"type":"userMessage","content":"继续"}', None, 20, 0, 0, 0),
                        (tid_reord, "agentMessage", json.dumps({"type": "agentMessage", flag: True, "content": "早时戳隐藏"}, ensure_ascii=False), None, 5, 0, 0, 0),
                    ])
                for flag in aux_flags:
                    tid_gap = f"ti-aux-gap-{flag}"
                    rows_base.extend([
                        (tid_gap, "userMessage", '{"type":"userMessage","content":"继续"}', 1000, None, 0, 0, 0),
                        (tid_gap, "agentMessage", json.dumps({"type": "agentMessage", flag: True, "content": "辅助中间项"}, ensure_ascii=False), 2000, None, 0, 0, 0),
                        (tid_gap, "userMessage", '{"type":"userMessage","content":"继续"}', 3000, None, 0, 0, 0),
                    ])
                    rows_base.append((f"ti-aux-usr-{flag}", "userMessage", json.dumps({"type": "userMessage", flag: True, "content": f"隐藏用户-{flag}"}, ensure_ascii=False), 1000, None, 0, 0, 0))
                rows_base.extend([
                    ("ti-col-aux", "userMessage", '{"type":"userMessage","content":"继续"}', 1000, None, 0, 0, 0),
                    ("ti-col-aux", "agentMessage", '{"type":"agentMessage","content":"列级辅助答复"}', 2000, None, 1, 0, 0),
                    ("ti-col-aux", "userMessage", '{"type":"userMessage","content":"继续"}', 3000, None, 0, 0, 0),
                    ("ti-col-aux", "userMessage", '{"type":"userMessage","content":"列级支线原话"}', 4000, None, 0, 1, 0),
                    ("ti-col-aux", "userMessage", '{"type":"userMessage","content":"列级压缩摘要"}', 5000, None, 0, 0, 1),
                ])
                conn.executemany("INSERT INTO thread_items VALUES (?, ?, ?, ?, ?, ?, ?, ?)", rows_base)
                msg_rows: list[tuple[object, ...]] = [
                    ("m-reord-hid", "m-reord-hid", "user", "继续", None, None, 10, 0, 0),
                    ("m-reord-hid", "m-reord-hid", "assistant", "分隔答复", None, None, min_i64, 0, 0),
                    ("m-reord-hid", "m-reord-hid", "user", "继续", None, None, 20, 0, 0),
                    ("m-reord-hid", "m-reord-hid", "assistant", "隐藏早记录", None, None, 5, 1, 0),
                ]
                for m_tail in (4093, 4094, 4100):
                    mtid = f"m-min-{m_tail}"
                    msg_rows.extend([
                        (mtid, mtid, "user", "继续", None, None, 10, 0, 0),
                        (mtid, mtid, "assistant", "分隔答复", None, None, min_i64, 0, 0),
                        (mtid, mtid, "user", "继续", None, None, 20, 0, 0),
                        *((mtid, mtid, "assistant", "填充", None, None, 21 + i, 0, 0) for i in range(m_tail)),
                    ])
                conn.executemany("INSERT INTO messages VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", msg_rows)
                conn.commit()

            for tid_ok in ("ti-jmin-4095", "ti-jmin-4096", "ti-jmin-4100", "ti-jmin-mix", "m-reord-hid", "m-min-4093", "m-min-4094", "m-min-4100", *(f"ti-reord-{f}" for f in all_hide_flags)):
                with self.subTest(tid_ok=tid_ok):
                    self.assertEqual([w["content"] for w in transcript.extract_codex_sqlite_user_words(tid_ok, ch)], ["继续", "继续"])
            for flag in aux_flags:
                with self.subTest(flag=flag):
                    self.assertEqual([w["content"] for w in transcript.extract_codex_sqlite_user_words(f"ti-aux-gap-{flag}", ch)], ["继续"])
                    self.assertEqual(transcript.extract_codex_sqlite_user_words(f"ti-aux-usr-{flag}", ch), [])
            self.assertEqual([w["content"] for w in transcript.extract_codex_sqlite_user_words("ti-col-aux", ch)], ["继续"])
            with contextlib.closing(sqlite3.connect(ch / "state_2.sqlite")) as c2: c2.executescript("CREATE TABLE thread_items (thread_id TEXT, item_type TEXT, item_json TEXT, created_at INTEGER); CREATE TABLE messages (thread_id TEXT, role TEXT, item_type TEXT, item_json TEXT, created_at INTEGER); CREATE TABLE user_prompts (session_id TEXT, prompt TEXT, hidden INTEGER); CREATE TABLE prompts (session_id TEXT, prompt TEXT, hidden INTEGER);"); c2.executemany("INSERT INTO thread_items VALUES (?, ?, ?, ?)", [("t-api", "userMessage", '{"type":"userMessage","content":"继续"}', 1), *(("t-api", "api-request", "{}", 2 + i) for i in range(4096)), ("t-api", "agentMessage", '{"type":"agentMessage","content":"答"}', 5000), ("t-api", "userMessage", '{"type":"userMessage","content":"继续"}', 5001), *(r for i in range(2048) for r in (("t-tier", "userMessage", json.dumps({"type": "userMessage", "content": f"u{i}"}), i * 2 + 1), ("t-tier", "agentMessage", '{"type":"agentMessage","content":"a"}', i * 2 + 2), ("t-tier", "agentMessage", '{"type":"agentMessage","content":"b"}', None))), ("t-tier", "userMessage", '{"type":"userMessage","content":"继续"}', 9000), ("t-tier", "agentMessage", '{"type":"agentMessage","content":"隔"}', min_i64), ("t-tier", "userMessage", '{"type":"userMessage","content":"继续"}', 9001)]); c2.executemany("INSERT INTO messages VALUES (?, ?, ?, ?, ?)", [("m-api", "user", None, '{"role":"user","content":"继续"}', 1), *(("m-api", None, "api-request-1", "{}", 2 + i) for i in range(4096)), ("m-api", "assistant", None, '{"role":"assistant","content":"答"}', 5000), ("m-api", "user", None, '{"role":"user","content":"继续"}', 5001)]); [c2.executemany(f"INSERT INTO {tb} VALUES (?, ?, ?)", [*((f"{tb}-h", "隐藏", 1) for _ in range(4096)), (f"{tb}-h", "可见原话", 0)]) for tb in ("user_prompts", "prompts")]; c2.commit(); w_tier = [w["content"] for w in transcript.extract_codex_sqlite_user_words("t-tier", ch)]
            self.assertEqual(([w["content"] for w in transcript.extract_codex_sqlite_user_words("t-api", ch)], [w["content"] for w in transcript.extract_codex_sqlite_user_words("m-api", ch)], len(w_tier), w_tier[-2:], [w["content"] for w in transcript.extract_codex_sqlite_user_words("user_prompts-h", ch)], [w["content"] for w in transcript.extract_codex_sqlite_user_words("prompts-h", ch)]), (["继续", "继续"], ["继续", "继续"], 2050, ["继续", "继续"], ["可见原话"], ["可见原话"]))

            jsonl_aux = root / "snake_aux.jsonl"
            jsonl_aux.write_text(
                "\n".join(json.dumps({"type": "user", flag: True, "content": f"辅助-{flag}"}, ensure_ascii=False) for flag in aux_flags) + "\n",
                encoding="utf-8",
            )
            self.assertEqual(transcript.extract_user_words_from_jsonl(jsonl_aux, "s-aux"), [])

    def test_question_card_text_output_with_structured_input_and_generic_conflict(self) -> None:
        with tempfile.TemporaryDirectory(prefix="l1-extra-qcard-txt-") as tmp:
            root = Path(tmp).resolve()
            tp_txt_q = root / "text_out_struct_in.jsonl"
            tp_txt_q.write_text("\n".join([
                json.dumps({"type": "tool_result", "tool_name": "ask_question", "call_id": "cid_txt_dup", "toolInput": {"questions": [{"id": "q1", "question": "保留甲"}]}, "toolOutput": "A1: 同意"}, ensure_ascii=False),
                json.dumps({"type": "tool_result", "tool_name": "ask_question", "call_id": "cid_txt_dup", "toolInput": {"questions": [{"id": "q2", "question": "保留乙"}]}, "toolOutput": "A1: 同意"}, ensure_ascii=False),
            ]) + "\n", encoding="utf-8")
            words_tq = [w["content"] for w in transcript.extract_user_words_from_jsonl(tp_txt_q, "s_tq")]
            self.assertEqual(words_tq, ["【提问卡选择】\nQ1: 保留甲\nA1: 同意", "【提问卡选择】\nQ1: 保留乙\nA1: 同意"])
            self.assertEqual(transcript.inspect_turn_activity(tp_txt_q, "s_tq")["user_turn_count"], 2)
            tp_same_stem = root / "text_out_same_stem_diff_qid.jsonl"
            tp_same_stem.write_text("\n".join([
                json.dumps({"type": "tool_result", "tool_name": "ask_question", "call_id": "cid_qid_only", "toolInput": {"questions": [{"id": "q1", "question": "是否保留"}]}, "toolOutput": "A1: 同意"}, ensure_ascii=False),
                json.dumps({"type": "tool_result", "tool_name": "ask_question", "call_id": "cid_qid_only", "toolInput": {"questions": [{"id": "q2", "question": "是否保留"}]}, "toolOutput": "A1: 同意"}, ensure_ascii=False),
            ]) + "\n", encoding="utf-8")
            self.assertEqual(len(transcript.extract_user_words_from_jsonl(tp_same_stem, "s_qid")), 2)
            self.assertEqual(transcript.inspect_turn_activity(tp_same_stem, "s_qid")["user_turn_count"], 2)
            tp_split = root / "split_call_and_reply.jsonl"
            tp_split.write_text("\n".join([
                json.dumps({"type": "ASK_QUESTION", "id": "c", "input": {"questions": [{"id": "q1", "question": "保留甲"}, {"id": "q2", "question": "保留乙"}]}}, ensure_ascii=False),
                json.dumps({"type": "GENERIC", "call_id": "c", "status": "done", "content": "A1: 同意"}, ensure_ascii=False),
                json.dumps({"type": "tool_result", "tool_name": "ask_question", "call_id": "c", "toolOutput": {"answers": [{"id": "q2", "question": "保留乙", "selected": ["同意"]}]}}, ensure_ascii=False),
                json.dumps({"type": "tool_result", "tool_name": "ask_question", "call_id": "c", "toolOutput": {"answers": [{"id": "q1", "question": "保留甲", "selected": ["同意"]}]}}, ensure_ascii=False),
            ]) + "\n", encoding="utf-8")
            self.assertEqual(([w["content"] for w in transcript.extract_user_words_from_jsonl(tp_split, "s_sp")], transcript.inspect_turn_activity(tp_split, "s_sp")["user_turn_count"]), (["【提问卡选择】\nA1: 同意", "【提问卡选择】\nQ1: 保留乙\nA1: 同意"], 2))
            tp_mkey = root / "map_key_stem_vs_header.jsonl"
            q_nh = {"questions": [{"header": "确认项", "question": "是否保留"}]}
            tp_mkey.write_text("\n".join([
                json.dumps({"type": "tool_result", "tool_name": "ask_question", "call_id": "c_mk", "toolInput": q_nh, "toolOutput": {"answers": {"是否保留": "同意"}}}, ensure_ascii=False),
                json.dumps({"type": "tool_result", "tool_name": "ask_question", "call_id": "c_mk", "toolInput": q_nh, "toolOutput": {"answers": {"确认项": "同意"}}}, ensure_ascii=False),
            ]) + "\n", encoding="utf-8")
            self.assertEqual((len(transcript.extract_user_words_from_jsonl(tp_mkey, "s_mk")), transcript.inspect_turn_activity(tp_mkey, "s_mk")["user_turn_count"]), (1, 1))
            tp_gen_conf = root / "generic_toolcall_conflict.jsonl"
            conflict_lines = [
                json.dumps({"type": "ASK_QUESTION", "id": "c"}),
                json.dumps({"type": "GENERIC", "call_id": "c", "status": "done", "toolCall": {"name": "request_user_input"}, "content": "A1: 同意"}, ensure_ascii=False),
                json.dumps({"type": "GENERIC", "call_id": "c", "status": "cancelled", "toolCall": {"name": "request_user_input"}}),
                json.dumps({"type": "GENERIC", "call_id": "c", "status": "done", "toolCall": {"function": {"name": "request_user_input"}}, "content": "A1: 伪造答复"}, ensure_ascii=False),
            ]
            tp_gen_conf.write_text("\n".join(conflict_lines) + "\n", encoding="utf-8")
            act_before = transcript.inspect_turn_activity(tp_gen_conf, "s_gconf")
            self.assertEqual(act_before["pending_cards"], [["ask_question", "c"]])
            self.assertEqual(act_before["user_turn_count"], 0)
            self.assertEqual(transcript.extract_user_words_from_jsonl(tp_gen_conf, "s_gconf"), [])
            tp_gen_conf.write_text("\n".join([*conflict_lines, json.dumps({"type": "GENERIC", "call_id": "c", "status": "done", "toolCall": {"name": "ask_question"}, "content": "Q1: 确认项\nA1: 正式采纳"}, ensure_ascii=False)]) + "\n", encoding="utf-8")
            act_after = transcript.inspect_turn_activity(tp_gen_conf, "s_gconf")
            self.assertEqual(act_after["pending_cards"], [])
            self.assertEqual(act_after["user_turn_count"], 1)
            self.assertEqual([w["content"] for w in transcript.extract_user_words_from_jsonl(tp_gen_conf, "s_gconf")], ["【提问卡选择】\nA1: 正式采纳"])
            tp_noid, tp_ord, q_ab = root / "list_noid_stem.jsonl", root / "multi_order_dedup.jsonl", {"questions": [{"id": "q1", "question": "保留甲"}, {"id": "q2", "question": "保留乙"}]}
            tp_noid.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in ({"type": "ASK_QUESTION", "id": "cn", "input": q_ab}, {"type": "GENERIC", "call_id": "cn", "status": "done", "content": "A1: 同意"}, {"type": "tool_result", "tool_name": "ask_question", "call_id": "cn", "toolOutput": {"answers": [{"question": "保留乙", "selected": ["同意"]}]}}, {"type": "tool_result", "tool_name": "ask_question", "call_id": "cn", "toolOutput": {"answers": [{"question": "保留丙", "selected": ["同意"]}]}})) + "\n", encoding="utf-8")
            tp_ord.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in ({"type": "tool_result", "tool_name": "ask_question", "call_id": "co1", "toolOutput": {"answers": {"q1": "同意", "q2": "拒绝"}}}, {"type": "tool_result", "tool_name": "ask_question", "call_id": "co1", "toolOutput": {"answers": [{"id": "q2", "selected": ["拒绝"]}, {"id": "q1", "selected": ["同意"]}]}}, {"type": "tool_result", "tool_name": "ask_question", "call_id": "co2", "toolOutput": {"answers": {"保留甲": "同意", "保留乙": "拒绝"}}}, {"type": "tool_result", "tool_name": "ask_question", "call_id": "co2", "toolOutput": {"answers": [{"id": "a_second", "question": "保留乙", "selected": ["拒绝"]}, {"id": "z_first", "question": "保留甲", "selected": ["同意"]}]}}, {"type": "tool_result", "tool_name": "ask_question", "call_id": "co2", "toolOutput": {"answers": {"z_first": "同意", "a_second": "拒绝"}}})) + "\n", encoding="utf-8")
            self.assertEqual(([w["content"] for w in transcript.extract_user_words_from_jsonl(tp_noid, "sn")], transcript.inspect_turn_activity(tp_noid, "sn")["user_turn_count"], len(transcript.extract_user_words_from_jsonl(tp_ord, "so")), transcript.inspect_turn_activity(tp_ord, "so")["user_turn_count"]), (["【提问卡选择】\nA1: 同意", "【提问卡选择】\nQ1: 保留乙\nA1: 同意", "【提问卡选择】\nQ1: 保留丙\nA1: 同意"], 3, 2, 2))

    def test_sqlite_messages_item_type_only_assistant_separator_preserves_repeated_prompt(self) -> None:
        with tempfile.TemporaryDirectory(prefix="l1-extra-msg-sep-") as tmp:
            codex_home = Path(tmp).resolve()
            db_path = codex_home / "state_1.sqlite"
            sid = "sid_msg_sep_01"
            with contextlib.closing(sqlite3.connect(db_path)) as conn:
                conn.execute(
                    "CREATE TABLE messages ("
                    "id INTEGER PRIMARY KEY, session_id TEXT, role TEXT, item_type TEXT, content TEXT"
                    ")"
                )
                conn.executemany(
                    "INSERT INTO messages (id, session_id, role, item_type, content) VALUES (?, ?, ?, ?, ?)",
                    [
                        (1, sid, "user", "userMessage", "继续"),
                        (2, sid, None, "agentMessage", "已完成第一阶段核查"),
                        (3, sid, "user", "userMessage", "继续"),
                    ],
                )
                conn.commit()
            words = session_store._query_codex_sqlite_words(transcript, sid, codex_home)
            self.assertEqual([item["content"] for item in words], ["继续", "继续"])

    def test_zz_agy_stop_dangling_colon_single_shot_and_code_mask_guards(self) -> None:
        from runtime.l3_meta import render
        exp_cont = {"decision": "continue", "reason": "上一轮回复以悬空冒号结尾且未发起工具调用；若拟调用 ask_question 或其他工具，请零前置正文立即调用，否则请补全正文收尾。"}
        with tempfile.TemporaryDirectory(prefix="l1-extra-colon-") as tmp:
            root = Path(tmp).resolve()
            ws, hist_dir, st_dir, logs_dir = root / "ws", root / "hist", root / "st", root / "logs"
            [d.mkdir(parents=True) for d in (ws, hist_dir, logs_dir)]
            (hist_dir / "config.json").write_text('{"enabled": true}\n', encoding="utf-8")
            fake_cli, tp_lite, tp_full = root / "cae_history.py", logs_dir / "transcript.jsonl", logs_dir / "transcript_full.jsonl"
            fake_cli.write_text("# stub\n", encoding="utf-8")
            env = {"UGUARD_PEER_DEPTH": "0", "CAE_HARNESS_DEPTH": "0", "UGUARD_HISTORY_STATE_DIR": str(hist_dir), "UGUARD_RECEIPT_STATE_DIR": str(root / "rc"), "CODEX_HOME": str(root / "cx"), "GEMINI_HOME": str(root / "gm")}
            def _run(raw: bytes, cli: str = "antigravity") -> dict[str, object]:
                buf = io.StringIO()
                with mock.patch.object(sys, "stdin", SimpleNamespace(buffer=io.BytesIO(raw), isatty=lambda: False)), mock.patch.object(sys, "stdout", buf):
                    self.assertEqual(uguard_hook.main(["--client", cli, "--event", "Stop", "--state-dir", str(st_dir)]), 0)
                return json.loads(buf.getvalue())
            def _pay(sid: str = "s-col", tp: Path = tp_full, **kw: object) -> bytes:
                merged = {"sessionId": sid, "workspacePaths": [str(ws)], "transcriptPath": str(tp), "terminationReason": "EXECUTOR_TERMINATION_REASON_NO_TOOL_CALL", **kw}
                return json.dumps({k: v for k, v in merged.items() if v is not None}, ensure_ascii=False).encode("utf-8")
            with mock.patch.dict(os.environ, env, clear=False), mock.patch.object(uguard_hook, "_find_history_cli", return_value=fake_cli), mock.patch.object(uguard_hook, "_spawn_detached_on_stop", return_value=SimpleNamespace(pid=0)) as sp, mock.patch.object(uguard_hook.time, "time", side_effect=range(1000, 1400, 5)):
                tp_lite.write_text(json.dumps({"type": "USER_INPUT", "step_index": 1, "content": "初问"}) + "\n" + json.dumps({"type": "PLANNER_RESPONSE", "step_index": 2, "response": "精简无冒号。"}) + "\n", encoding="utf-8")
                rows: list[dict[str, object]] = [{"type": "USER_INPUT", "step_index": 1, "content": "初问"}, {"type": "PLANNER_RESPONSE", "step_index": 2, "plannerResponse": {"response": "请选择边界条件:"}}]
                tp_full.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
                r1, r2 = (_run(_pay(tp=tp_lite, stepCount=2)), sp.call_count), (_run(_pay(tp=tp_lite, stepCount=2)), sp.call_count)
                rows.append({"type": "PLANNER_RESPONSE", "step_index": 3, "response": "同轮未调工具又冒号："})
                tp_full.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
                r3 = (_run(_pay(stepCount=3)), sp.call_count)
                rows.extend([{"type": "TOOL_RESPONSE", "step_index": 4, "content": "ok"}, {"type": "CORTEX_STEP_TYPE_PLANNER_RESPONSE", "step_index": 5, "response": "工具返回后请确认：\n"}])
                tp_full.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
                r4, r5 = (_run(_pay(terminationReason="", stopInfo={"termination_reason": "no_tool_call"}, executionNum=5)), sp.call_count), (_run(_pay(terminationReason="NO_TOOL_CALL", executionNum=5)), sp.call_count)
                rows.extend([{"type": "USER_INPUT", "step_index": 6, "content": "继续"}, {"type": "MODEL_RESPONSE", "step_index": 7, "response": "已核对 `k:1` 参数，请确认："}])
                tp_full.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
                r6 = (_run(_pay(executionNum=7)), sp.call_count)
                self.assertEqual((r1, r2, r3, r4, r5, r6), ((exp_cont, 0), ({}, 1), ({}, 2), (exp_cont, 2), ({}, 3), (exp_cont, 3)))
                tp_neg, huge = root / "neg.jsonl", "x" * (uguard_hook._MAX_HOOK_STDIN_BYTES + 64)
                tp_neg.write_text(json.dumps({"type": "USER_INPUT", "step_index": 1, "content": "测"}) + "\n" + json.dumps({"type": "PLANNER_RESPONSE", "step_index": 2, "response": "负向悬空:"}) + "\n", encoding="utf-8")
                neg_outs = [_run(_pay("s-c1", tp_neg), "codex"), _run(_pay("s-c2", tp_neg), "claude"), *(_run(_pay(f"s-tr-{i}", tp_neg, **ov)) for i, ov in enumerate(({"terminationReason": None}, {"terminationReason": ""}, {"terminationReason": "DONE"}, {"terminationReason": "END_TURN"}, {"terminationReason": "USER_CANCELED"}, {"terminalStepType": "INJECTED_RESPONSE"}, {"continuationActive": True}, {"stopInfo": {"continuationActive": True}}, {"error": "boom"}, {"stopInfo": {"isError": True}}, {"transcriptPath": ""}, {"finalModelOutput": huge, "error": "tail_err"}, {"finalModelOutput": huge, "stopInfo": {"is_error": True}}, {"finalModelOutput": huge, "terminationReason": None, "stopInfo": {"termination_reason": "DONE"}})))]
                for idx, bad_row in enumerate(({"type": "PLANNER_RESPONSE", "step_index": 2, "response": "带工具：", "tool_calls": [{"name": "ask_question"}]}, {"type": "PLANNER_RESPONSE", "step_index": 2, "response": "围栏内\n```python\nif x:\n```"}, {"type": "PLANNER_RESPONSE", "step_index": 2, "response": "波浪内\n~~~\na：\n~~~"}, {"type": "PLANNER_RESPONSE", "step_index": 2, "response": "行内 `key:`"}, {"type": "PLANNER_RESPONSE", "step_index": 2, "response": "示例如下：\n```json\n{}\n``` "}, {"type": "PLANNER_RESPONSE", "step_index": 2, "response": "行内结尾：`{}` "})):
                    tp_b = root / f"b_{idx}.jsonl"
                    tp_b.write_text(json.dumps({"type": "USER_INPUT", "step_index": 1, "content": "测"}) + "\n" + json.dumps(bad_row, ensure_ascii=False) + "\n", encoding="utf-8")
                    neg_outs.append(_run(_pay(f"s-b-{idx}", tp_b)))
                self.assertEqual(neg_outs, [{}] * len(neg_outs))
                self.assertEqual((uguard_hook._ends_with_dangling_colon_outside_code("> > > > ~~~\n> > > > if x:"), uguard_hook._ends_with_dangling_colon_outside_code("- > ~~~\n\n  > ~~~\n  > if x:"), uguard_hook._ends_with_dangling_colon_outside_code("- ~~~\n- 请选择："), uguard_hook._has_unbacked_pending_action_claim("我已决定不启动定时器。"), uguard_hook._has_unbacked_pending_action_claim("我已设置参数，未使用定时器。"), uguard_hook._has_unbacked_pending_action_claim("已派发子代理，不再等待回执。"), uguard_hook._has_unbacked_pending_action_claim("已派发子代理，已等到全部回执。"), uguard_hook._has_unbacked_pending_action_claim("我已派发子代理，没有收到回执，正在等待结果。"), uguard_hook._has_unbacked_pending_action_claim("我已派发子代理，尚未收到回执，正在等待结果。")), (False, False, True, False, False, False, False, True, True))
                for cli in ("antigravity", "codex", "claude"):
                    for i, claim in enumerate(("我已设定定时器，稍后继续轮询。", "已派发子代理，正在等待回执。")):
                        sid, user, reply = f"pending-{cli}-{i}", rows[0], dict(type="assistant", message=dict(role="assistant", content=claim))
                        def stop(*events, path=tp_neg, **kw):
                            tp_neg.write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
                            with mock.patch.object(uguard_hook, "_trigger_history_stop", sp): return _run(_pay(sid, path, last_assistant_message=claim, **kw), cli)
                        for out in (stop(reply), stop(user, reply, path=None), stop(user, reply, path=root / "absent"), stop(user, {"type":"TOOL_CALL"}, {"type":"TOOL_RESPONSE"}, reply), stop(user, reply, stop_hook_active=True), stop(user, reply, stopInfo={"stop_hook_active":True}), stop(user, dict(type="assistant", content="全部工作已完成。")), stop(user, dict(type="assistant", content="请在 30 秒后检查。"))):
                            self.assertEqual(out, {})
                        before = sp.call_count
                        self.assertEqual((stop(user, reply).get("decision"), sp.call_count), ("continue" if cli == "antigravity" else "block", before))
                        self.assertEqual(stop(user, reply), {})
                gws, grd = root / "gws", core.local_state_receipt_dir(root / "gws", create=True); gws.mkdir(); assert grd is not None
                for rid, tk, ts_iso in (("old-rj", "finished_at_utc", "2026-12-28T00:00:00+00:00"), ("new-rj", "timestamp", "2026-12-30T12:00:00+00:00")):
                    (grd / f"20261230_000000_codex_{rid}.final.json").write_text(json.dumps({"receipt_id": rid, "verdict": "REJECT", "exit_code": 0, tk: ts_iso, "summary": rid}), encoding="utf-8")
                with mock.patch.object(session_store, "_git_head_commit_timestamp", return_value=1798624800.0), mock.patch.object(recovery.time, "time", return_value=1798632000.0):
                    s_out = recovery.handle_session_start({"session_id": "s-gw", "cwd": str(gws)}, client="codex", state_dir=st_dir)["hookSpecificOutput"]["additionalContext"]
                    self.assertTrue("new-rj" in s_out and "old-rj" not in s_out and "old-rj" not in recovery.build_recovery_context(gws, {"session_id": "s-gw", "cwd": str(gws)}, client="codex", state_dir=st_dir))
        rules_agy = render.render_client_rules((REPO_ROOT / "template/rules/global_rules.tmpl").read_text(encoding="utf-8"), "antigravity")
        self.assertIn("调 `ask_question` 须零前置正文且禁冒号引出，背景写入 `question`", rules_agy)

    def test_zzz_receipt_head_and_session(self) -> None:
        import datetime, subprocess, time
        with tempfile.TemporaryDirectory() as tmp:
            root, now = Path(tmp).resolve(), int(time.time())
            with mock.patch.dict(os.environ, UGUARD_RECEIPT_STATE_DIR=str(root)):
                def git(*args, ts=now - 120):
                    subprocess.run(["git", "-c", "user.name=test", "-c", "user.email=test@example.org", "-c", "commit.gpgSign=false", *args], cwd=root, env={k:v for k,v in os.environ.items() if not k.startswith("GIT_")} | {"GIT_COMMITTER_DATE": f"@{ts} +0000"}, capture_output=True, check=True)
                git("init"); git("commit", "--allow-empty", "-m", "first")
                def start(compact=False):
                    with mock.patch.object(time, "time", return_value=now + (30 if compact else 0)): return str(recovery.handle_session_start(dict(cwd=str(root), session_id="head"), client="claude", state_dir=root, force_recovery=compact))
                for rid, ts in (("old-veto", now - 180), ("new-veto", now - 60), ("live-veto", now + 1)):
                    (core.local_state_receipt_dir(root, create=True) / f"{rid}.json").write_text(json.dumps(dict(receipt_id=rid, verdict="REJECT", timestamp=datetime.datetime.fromtimestamp(ts, datetime.UTC).isoformat().replace("+00:00", "Z"))), encoding="utf-8")
                for ctx in (start(), start(True)):
                    self.assertNotIn("old-veto", ctx); self.assertIn("new-veto", ctx); self.assertIn("live-veto", ctx)
                git("commit", "--allow-empty", "-m", "next", ts=now + 60)
                self.assertEqual((session_store._receipt_timestamp({"timestamp": "1970-01-01T00:01:40Z"}, 100.8), uguard_hook._has_unbacked_pending_action_claim("-\n    ~~~\n    我已启动定时器。\n    ~~~")), (100.8, False))
                self.assertIn("live-veto", start(True))


if __name__ == "__main__":
    unittest.main()
