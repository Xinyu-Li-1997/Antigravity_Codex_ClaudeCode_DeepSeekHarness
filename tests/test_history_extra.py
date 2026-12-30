# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""历史归档中断恢复、游标快照、停用态只读保留、五端采集边界与科学术语防误脱敏补充单测。"""
from __future__ import annotations
import contextlib, datetime as dt, json, os, sqlite3, subprocess, sys, unittest
from pathlib import Path
from unittest import mock
if (_ROOT := str(Path(__file__).resolve().parents[1])) not in sys.path: sys.path.insert(0, _ROOT)
from runtime.l0_core import core
from runtime.history import cae_history, history_collect, history_core, history_query, history_sanitize, history_schedule, history_sources, history_store, transcript_events
from tests.test_history import HistorySandboxTestCase

class TestHistoryExtraRegressions(HistorySandboxTestCase):
    def test_module_hygiene_and_bare_jwt_padding_redaction(self) -> None:
        src = Path(__file__).read_text(encoding="utf-8")
        self.assertLessEqual(len(src.splitlines()), 580)
        self.assertNotIn("skip" + "Test", src)
        out = history_sanitize.redact("令牌eyJhbGciOiJIUzI1NiJ9." + "eyJzdWIiOiJ1c2VyIn0.AbCdEfGhIjKlMnOpQrStUvWxYz123456==完毕")
        self.assertEqual((out, "==" in out), ("令牌[REDACTED]完毕", False))

    def test_archive_interrupt_recovery_revisions_hardlink_quarantine_and_budget(self) -> None:
        self.assertEqual(self.run_cli(["init", "--device", "recbox"])[0], 0)
        cfg = history_core._config(self.state_dir)
        self.assertIsNotNone(cfg)
        item = {"kind": "独立对话", "project": "unassigned", "device": cfg["device"], "side": cfg["side"], "client": "codex", "stamp": "2026-05-01T10:00:00+00:00", "month": "2026-05", "key": "k1"}
        did = history_store.make_path(item)
        body1 = f"# codex 会话 k1\n\n项目 `unassigned`　设备 `{cfg['device']}`　环境 `{cfg['side']}`\n\n## 2026-05-01T10:00:00+00:00　用户\n\nFIRST_REV_UNIQUE\n"
        body2 = body1.replace("FIRST_REV_UNIQUE", "SECOND_REWRITE_UNIQUE")
        with mock.patch.object(history_store, "save_local_docs", side_effect=OSError("crash_first")):
            self.assertRaises(OSError, history_store.record_capture_and_upsert, self.state_dir, cfg, did, item, body1)
        wm_crashed = history_store.load_watermarks(self.state_dir)
        self.assertTrue(wm_crashed["capture_gen"] > wm_crashed["index_gen"] and did in wm_crashed["dirty_doc_ids"])
        res1 = history_store.record_capture_and_upsert(self.state_dir, cfg, did, item, body1)
        self.assertEqual((res1["local_index_ok"], res1["dirty_doc_ids"]), (True, []))
        history_store.save_watermarks(self.state_dir, 5, 4, [])
        with mock.patch.object(history_store, "save_local_docs", side_effect=OSError("crash_rewrite")):
            self.assertRaises(OSError, history_store.record_capture_and_upsert, self.state_dir, cfg, did, item, body2)
        self.assertEqual(len(history_store.load_watermarks(self.state_dir)["dirty_doc_ids"]), 2)
        self.assertTrue(history_store.record_capture_and_upsert(self.state_dir, cfg, did, item, body2)["local_index_ok"])
        self.assertEqual((self.run_cli(["search", "FIRST_REV_UNIQUE"])[1]["count"], self.run_cli(["search", "FIRST_REV_UNIQUE", "--include-revisions"])[1]["count"],
                          self.run_cli(["since", "--after", "2026-05-01", "--include-revisions"])[1]["total_matched"]), (0, 1, 2))
        db_path = history_store.index_db_path(self.state_dir)
        with contextlib.closing(sqlite3.connect(db_path)) as con:
            con.execute("DELETE FROM docs WHERE revision=1")
            con.commit()
        self.assertEqual((self.run_cli(["search", "FIRST_REV_UNIQUE", "--include-revisions"])[1]["count"], self.run_cli(["backfill"])[0],
                          self.run_cli(["search", "FIRST_REV_UNIQUE", "--include-revisions"])[1]["count"]), (0, 0, 1))
        partner = db_path.with_name(".init-012345abcdef.db")
        os.link(db_path, partner)
        history_query.recover_index_state(self.state_dir, cfg)
        self.assertFalse(partner.exists())
        orig_id = history_query._index_identity(db_path)
        history_store.save(self.state_dir / history_store._PUBLISH_INTENT_NAME, {"schema": 1, "purpose": "cae-history-index-publish",
            "state_id": history_store._state_owner_digest(self.state_dir), "library": cfg["library"], "phase": "quarantining", "at": history_store.now(), "old_file": orig_id})
        history_query._quarantine_corrupt_index(self.state_dir, cfg, db_path)
        self.assertEqual((db_path.exists(), self.run_cli(["sync"])[0], history_query._index_identity(db_path) == orig_id), (False, 0, True))
        tfile = self.write_codex_jsonl("rollout-2026-05-02T01-00-00-low.jsonl", "sid-low", self.root, [("user", "LOW_DISK", "2026-05-02T01:00:00Z")])
        with mock.patch.object(history_store, "_volume_capacity_and_free", return_value=(10**9, 1024)):
            self.assertFalse(self.run_cli(["sync"])[1]["local_capture_ok"])
            self.assertFalse(self.run_cli(self.build_stop_cli_args(client="codex", session_id="sid-low", cwd=str(self.root), transcript_path=str(tfile)))[1]["local_capture_ok"])
            self.assertRaises(history_store.StorageBudgetError, history_query.reindex, self.state_dir, cfg, [], force=True)
        self.assertGreater(history_query._estimate_cloud_payload_bytes({**cfg, "dest": str(self.cloud_dir)}, self.cloud_dir / history_store.LIBRARY, state=self.state_dir), 0)

    def test_since_snapshot_subdir_cwd_interleaved_volumes_and_cli_validations(self) -> None:
        proj = self.root / "named_proj"
        sub_a, sub_b = proj / "sub_a", proj / "sub_b"
        sub_a.mkdir(parents=True)
        sub_b.mkdir(parents=True)
        for bad_cmd in (["search", "x", "--limit", "0"], ["search", "x", "--since", "2026-05-10", "--until", "2026-05-01"],
                        ["init", "--device", "qbox", "--project", f"unassigned={proj}"], ["import-legacy", "--source", "   "]):
            self.assertEqual(self.run_cli(bad_cmd)[0], 2, bad_cmd)
        self.assertEqual(self.run_cli(["init", "--device", "qbox", "--project", f"aero={proj}"])[0], 0)
        for idx, (folder, tag) in enumerate(((sub_a, "SUBA_1"), (sub_a, "SUBA_2"), (sub_b, "SUBB_1")), start=1):
            tf = self.write_codex_jsonl(f"rollout-2026-05-0{idx}T10-00-00-s{idx}.jsonl", f"sid-s{idx}", folder, [("user", f"记录 {tag}", f"2026-05-0{idx}T10:00:00Z")])
            self.assertEqual(self.run_cli(self.build_stop_cli_args(client="codex", session_id=f"sid-s{idx}", cwd=str(folder), transcript_path=str(tf)))[0], 0)
        rc_a, page1, _ = self.run_cli(["since", "--after", "2026-05-01", "--cwd", str(sub_a), "--limit", "1"])
        self.assertEqual((rc_a, page1["total_matched"], bool(page1["next_cursor"])), (0, 2, True))
        tf3 = self.write_codex_jsonl("rollout-2026-05-04T10-00-00-s4.jsonl", "sid-s4", sub_a, [("user", "SUBA_3", "2026-05-04T10:00:00Z")])
        self.assertEqual(self.run_cli(self.build_stop_cli_args(client="codex", session_id="sid-s4", cwd=str(sub_a), transcript_path=str(tf3)))[0], 0)
        rc_stale, stale_res, _ = self.run_cli(["since", "--after", "2026-05-01", "--cwd", str(sub_a), "--limit", "1", "--cursor", page1["next_cursor"]])
        self.assertEqual((rc_stale, stale_res["error"]), (2, "stale_cursor_index_changed"))
        cfg = history_core._config(self.state_dir)
        lkey = "interleavedkey01"
        hdr = f"# codex 会话 {lkey}\n\n项目 `unassigned`　设备 `{cfg['device']}`　环境 `{cfg['side']}`\n\n"
        for k_str, hrs in ((f"2026-05-05-{lkey}", (1, 5, 8)), (f"2026-05-06-{lkey}", (2, 3, 4, 6, 7))):
            body_t = "\n\n".join(f"## 2026-05-05T0{h}:00:00+00:00　用户\n\nTURN_H{h}" for h in hrs)
            it = {"kind": "独立对话", "project": "unassigned", "device": cfg["device"], "side": cfg["side"], "client": "codex", "stamp": "2026-05-05T01:00:00+00:00", "month": "2026-05", "key": k_str}
            history_store.record_capture_and_upsert(self.state_dir, cfg, history_store.make_path(it), it, hdr + body_t + "\n")
        _, il_res, _ = self.run_cli(["since", "--after", "2026-05-05", "--until", "2026-05-06", "--with-user-turns"])
        self.assertEqual([t["excerpt"] for t in il_res["items"][0]["user_turns"]], ["TURN_H1", "TURN_H4", "TURN_H5", "TURN_H6", "TURN_H7", "TURN_H8"])
        with mock.patch.object(history_store, "_pending_files", side_effect=OSError("perm")):
            _, s_bad, _ = self.run_cli(["search", "TURN_H1"])
            self.assertEqual((s_bad["local_capture_ok"], "pending_unreadable" in s_bad["issues"]), (False, True))

    def test_d4_disable_readonly_cloud_upgrade_and_fault_isolation(self) -> None:
        bad_cloud = self.root / "bad_cloud"
        bad_cloud.mkdir()
        self.assertEqual((self.run_cli(["init", "--dest", str(bad_cloud), "--device", "d4box", "--exclude", ""])[0], (bad_cloud / history_store.LIBRARY).exists()), (2, False))
        self.assertEqual(self.run_cli(["init", "--device", "d4box"])[0], 0)
        rc_up, up_res, _ = self.run_cli(["init", "--dest", str(self.cloud_dir), "--device", "d4box"])
        self.assertEqual((rc_up, up_res["cloud_sync_status"], self.run_cli(["init", "--device", "d4box"])[1].get("inherited_dest")), (0, "ok", True))
        state2 = self.root / "state2"
        self.assertEqual(self.run_cli(["--state-dir", str(state2), "init", "--device", "peerbox"])[0], 0)
        lib_sha = history_store.fingerprint((self.cloud_dir / history_store.LIBRARY / history_store.MARKER).read_bytes())
        self.assertEqual(self.run_cli(["--state-dir", str(state2), "init", "--device", "peerbox", "--dest", str(self.cloud_dir), "--expect-library-sha256", lib_sha])[0], 0)
        self.assertEqual(history_core._config(state2)["library"], history_core._config(self.state_dir)["library"])
        tf = self.write_codex_jsonl("rollout-2026-05-08T09-00-00-d4.jsonl", "sid-d4", self.root, [("user", "D4_READONLY_TOKEN", "2026-05-08T09:00:00Z")])
        self.assertEqual((self.run_cli(["sync"])[0], self.run_cli(["disable"])[1]["status"]), (0, "disabled"))
        for w_cmd in (["sync"], ["backfill"], self.build_stop_cli_args(client="codex", session_id="sid-d4", cwd=str(self.root), transcript_path=str(tf))):
            self.assertEqual(self.run_cli(w_cmd)[1]["status"], "skipped")
        self.assertEqual((self.run_cli(["status"])[1]["enabled"], self.run_cli(["search", "D4_READONLY_TOKEN"])[1]["count"],
                          self.run_cli(["since", "--after", "2026-05-08"])[1]["total_matched"]), (False, 1, 1))
        self.assertEqual(self.run_cli(["init", "--device", "d4box"])[0], 0)
        peer_m = self.cloud_dir / history_store.LIBRARY / "同步状态" / "broken-linux.json"
        peer_m.write_text(json.dumps({"schema": 1, "library": history_core._config(self.state_dir)["library"], "docs": {"x": {}}, "readback": {}}), encoding="utf-8")
        tf2 = self.write_codex_jsonl("rollout-2026-05-09T09-00-00-d4b.jsonl", "sid-d4b", self.root, [("user", "LOCAL_STILL_OK", "2026-05-09T09:00:00Z")])
        _, sy_res, _ = self.run_cli(["sync"])
        self.assertEqual((sy_res["local_capture_ok"], sy_res["cloud_sync_status"]), (True, "error"))
        peer_m.unlink()
        (self.state_dir / "pending" / "dummy.json").write_text("{}", encoding="utf-8")
        self.assertEqual(self.run_cli(["sync", "--dry-run"])[1]["pending"], 1)
        (self.state_dir / "pending" / "dummy.json").unlink()
        with mock.patch.object(history_core, "on_stop", side_effect=sqlite3.DatabaseError("corrupt_hdr")):
            rc_db, db_err, _ = self.run_cli(self.build_stop_cli_args(client="codex", session_id="sid-d4b", cwd=str(self.root), transcript_path=str(tf2)))
            self.assertEqual((rc_db, db_err["status"]), (2, "error"))
        j_side = history_store.index_db_path(self.state_dir).with_name("history.db-journal")
        j_side.write_bytes(b"journal")
        with mock.patch.object(history_store, "check_destination", return_value=False):
            self.assertFalse(self.run_cli(["reindex"])[1]["local_index_ok"])
        j_side.unlink()
        with mock.patch.object(history_sources, "read_events", side_effect=PermissionError("denied")):
            self.assertFalse(self.run_cli(self.build_stop_cli_args(client="codex", session_id="sid-d4b", cwd=str(self.root), transcript_path=str(tf2)))[1]["local_capture_ok"])

    def test_five_clients_exclusion_corruption_and_schedule_fixes(self) -> None:
        excl_dir = self.root / "secret_zone"
        excl_dir.mkdir()
        self.assertEqual(self.run_cli(["init", "--device", "fivebox", "--exclude", str(excl_dir)])[0], 0)
        cl_file = self.claude_dir / "projects/sess_excl.jsonl"
        cl_file.write_text('{"role":"user","content":"SECRET_LOCK_APPEND"}\n', encoding="utf-8")
        with core.advisory_file_lock(self.state_dir / "history.lock"):
            self.assertEqual(self.run_cli(self.build_stop_cli_args(client="claude", session_id="s-cl", cwd=str(excl_dir), transcript_path=str(cl_file)))[1]["reason"], "lock_busy")
        with cl_file.open("a", encoding="utf-8") as fp:
            fp.write('{"role":"assistant","content":"MORE_SECRET_LINES"}\n')
        agy_brain = self.home_dir / ".gemini/antigravity/brain/agysid"
        (agy_brain / ".system_generated/logs").mkdir(parents=True)
        task_md, excl_src, cfg0 = agy_brain / "task.md", excl_dir / "orig.jsonl", history_core._config(self.state_dir)
        task_md.write_text("SHORT_TASK", encoding="utf-8")
        excl_src.write_text("TINY", encoding="utf-8")
        for c_name, k_name, src_p, body_s in (("交接", "agytask", task_md, "SHORT_TASK"), ("codex", "ex1", excl_src, "P" * 512)):
            history_core.queue(self.state_dir, {"kind": "独立对话", "project": "unassigned", "device": cfg0["device"], "side": cfg0["side"],
                "client": c_name, "stamp": "", "month": "未知时间", "key": k_name, "_sources": [str(src_p)]}, body_s, False)
        (agy_brain / ".system_generated/logs/transcript.jsonl").write_text(json.dumps({"type": "USER_INPUT", "workspacePath": excl_dir.as_uri(), "content": "SECRET_AGY"}) + "\n", encoding="utf-8")
        self.assertEqual(self.run_cli(["sync"])[0], 0)
        self.assertEqual(history_store.load_excluded_seen(self.state_dir)[history_store.source_path_sha256(excl_src)]["size"], excl_src.stat().st_size)
        self.assertEqual((self.run_cli(["search", "SECRET_LOCK_APPEND"])[1]["count"], list((self.state_dir / "pending").glob("*.json"))), (0, []))
        (self.codex_dir / "plans/sub").mkdir(parents=True)
        (self.codex_dir / "plans/top.md").write_text("TOP_PLAN_OK", encoding="utf-8")
        (self.codex_dir / "plans/sub/nested.md").write_text("NESTED_PLAN_SKIP", encoding="utf-8")
        (self.codex_dir / "sessions/rollout-2026-05-10T10-00-00-shsid.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in [{"type": "session_meta", "payload": {"id": "shsid", "cwd": str(self.root), "timestamp": "2026-05-10T10:00:00+08:00"}}, {"type": "response_item", "turn_id": "t1", "hidden": True, "payload": {"type": "message", "role": "user", "content": "HIDDEN_PRIMARY"}}, {"type": "response_item", "payload": {"type": "function_call", "call_id": "c1", "name": "request_user_input", "arguments": json.dumps({"questions": [{"id": "q1", "question": "格式？"}]})}}, {"type": "response_item", "payload": {"type": "function_call_output", "call_id": "c1", "output": json.dumps({"answers": {"q1": {"answers": ["二进制"]}}})}}]) + "\n", encoding="utf-8")
        (self.codex_dir / "sessions/rollout-2026-05-10T03-00-00-shsid_ep2.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in [{"type": "session_meta", "payload": {"id": "shsid_ep2", "cwd": str(self.root), "timestamp": "2026-05-10T03:00:00Z"}}, {"type": "event_msg", "turn_id": "t1", "payload": {"type": "user_message", "message": "HIDDEN_ECHO_LEAK"}}, {"type": "response_item", "payload": {"type": "function_call", "call_id": "c2", "name": "finish", "arguments": '{"result":"FINISH_OK"}'}}]) + "\n", encoding="utf-8")
        with contextlib.closing(sqlite3.connect(self.codex_dir / "state_1.sqlite")) as con:
            con.execute("CREATE TABLE messages(thread_id TEXT, role TEXT, content TEXT, workspace_path TEXT)")
            con.execute("INSERT INTO messages VALUES('sqlws','user','SQL_WS_COL_OK',?)", (str(self.root),))
            con.commit()
        busy_op = sqlite3.OperationalError("database is locked")
        busy_op.sqlite_errorcode = sqlite3.SQLITE_BUSY
        with mock.patch.object(history_store, "open_external_sqlite", side_effect=busy_op):
            self.run_cli(["sync"])
            self.assertEqual(self.run_cli(["search", "FINISH_OK"])[1]["count"], 0)
        real_os_walk = os.walk
        with mock.patch("os.walk", side_effect=lambda p, *a, **kw: (_ for _ in ()).throw(PermissionError("denied")) if ".claude" in str(p) else real_os_walk(p, *a, **kw)):
            self.assertIn("unreadable_directory", self.run_cli(["sync"])[1]["issues"])
        for kw, exp in (("TOP_PLAN_OK", 1), ("二进制", 1), ("FINISH_OK", 1), ("SQL_WS_COL_OK", 1), ("NESTED_PLAN_SKIP", 0), ("HIDDEN_ECHO_LEAK", 0)):
            self.assertEqual(self.run_cli(["search", kw])[1]["count"], exp, kw)
        self.assertEqual(self.run_cli(["init", "--device", "fivebox", "--exclude", str(excl_dir), "--include-dsh-headless"])[0], 0)
        for sub, txt in (("dh1", '{"type":"session","id":"dh1"}\n{"type":"working-directory/change","data":{"cwd":' + json.dumps(str(excl_dir)) + '}}\n{"type":"user/message","data":{"message":{"content":"DSH_EXCL_LEAK"}}}\n'),
                         ("dh2", '{"type":"session","id":"dh2"}\n{"type":"user/message","data":{"message":{"sessionId":"wrong","content":"MIXED_SKIP"}}}\n{"type":"user/message","data":{"message":{"isSidechain":true,"content":"SIDE_IN"}}}\n{"type":"user/message","data":{"message":{"sessionId":"dh2","content":"DSH_MAIN_USER"}}}\n')):
            p = self.dsh_dir / f"headless-sessions/{sub}/session.jsonl"
            p.parent.mkdir(parents=True)
            p.write_text(txt, encoding="utf-8")
        oc_db = self.opencode_dir / "opencode.db"
        with contextlib.closing(sqlite3.connect(oc_db)) as con:
            con.execute("CREATE TABLE session_v2 (id TEXT PRIMARY KEY, project_id TEXT, parent_id TEXT, directory TEXT, time_created INTEGER, time_updated INTEGER, time_archived INTEGER)")
            con.execute("CREATE TABLE session_message (id TEXT PRIMARY KEY, session_id TEXT, role TEXT, seq INTEGER, synthetic INTEGER, ignored INTEGER, hidden INTEGER, time_created INTEGER, data TEXT)")
            con.execute("CREATE TABLE session_part (id TEXT PRIMARY KEY, message_id TEXT, session_id TEXT, ordinal INTEGER, type TEXT, synthetic INTEGER, ignored INTEGER, hidden INTEGER, time_created INTEGER, data TEXT)")
            con.execute("INSERT INTO session_v2 VALUES ('oc1','p1','',?,1780000000000,1780000000000,0)", (str(self.root),))
            con.executemany("INSERT INTO session_message VALUES (?,?,?,?,0,0,0,1780000000000,?)", [("m1", "oc1", "user", 1, json.dumps({"text": "OC_COMPLETE_ORIG"})), ("m2", "oc1", "assistant", 2, json.dumps({"role": "user", "content": [{"type": "text", "text": "OC_OUTER_ROLE_WIN"}, {"type": "text", "text": "OC_SIDE_DROP", "isSidechain": True}]}))])
            con.commit()
        agy2 = self.home_dir / ".gemini/antigravity/brain/agy2/.system_generated"
        (agy2 / "logs").mkdir(parents=True)
        (agy2 / "swarm").mkdir(parents=True)
        (agy2 / "logs/transcript_full.jsonl").write_text('{"type":"SYSTEM_MESSAGE","content":"only sys"}\n', encoding="utf-8")
        (agy2 / "logs/transcript.jsonl").write_text('{"type":"USER_INPUT","content":"AGY_COMPACT_SURVIVES"}\n{"type":"PLANNER_RESPONSE","plannerResponse":{"toolCall":{"name":"ask_question","id":"aq1"}}}\n{"type":"GENERIC","toolCallId":"aq1","name":"ask_question","status":"DONE","content":"Q1: 选？\\nA1: 单数卡通过"}\n', encoding="utf-8")
        (agy2 / "swarm/board.jsonl").write_text('{"message":"SWARM_U2028_\u2028_OK","thinking":"SWARM_COT_DROP"}\n{"is_hidden":true,"message":"SWARM_HID_DROP"}\n', encoding="utf-8")
        self.assertEqual(self.run_cli(["sync"])[0], 0)
        with contextlib.closing(sqlite3.connect(oc_db)) as con:
            con.execute("UPDATE session_message SET data='{corrupt' WHERE id='m2'")
            con.commit()
        self.run_cli(["sync"])
        for kw in ("DSH_MAIN_USER", "OC_COMPLETE_ORIG", "OC_OUTER_ROLE_WIN", "AGY_COMPACT_SURVIVES", "单数卡通过", "SWARM_U2028_"):
            self.assertEqual(self.run_cli(["search", kw])[1]["count"], 1, kw)
        for drop in ("DSH_EXCL_LEAK", "MIXED_SKIP", "OC_SIDE_DROP", "SWARM_COT_DROP", "SWARM_HID_DROP"):
            self.assertEqual(self.run_cli(["search", drop])[1]["count"], 0, drop)
        calls: list[list[str]] = []
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.root / "xdg")}, clear=False), mock.patch.object(
            history_schedule, "_invoke", side_effect=lambda a: (_ for _ in ()).throw(subprocess.CalledProcessError(1, a)) if (calls.append(list(a)) or "enable" in a) else ""):
            self.assertRaises(subprocess.CalledProcessError, history_schedule._systemd, "install", Path(cae_history.__file__).resolve(), False, {"interval_minutes": 5, "daily": None})
            self.assertEqual((list((self.root / "xdg/systemd/user").glob("*.timer")), any("disable" in c for c in calls)), ([], True))
        self.assertIn("--state-dir", history_schedule._scheduled_sync_args({"interval_minutes": 5, "daily": None}, self.state_dir))
        history_store.save(self.state_dir / "scheduler_state.json", {"schema": 1, "last_success_at": (dt.datetime.now(dt.timezone.utc) - dt.timedelta(seconds=50)).isoformat(timespec="seconds"), "last_attempt_at": None, "attempt_id": None, "running": False, "consecutive_failures": 0, "next_allowed_at": None, "last_failure": None, "last_daily_slot": None})
        self.assertIsNone(history_core._begin_scheduled_sync(self.state_dir, history_core._config(self.state_dir), side="win", interval_minutes=1, daily=None)[1])

    def test_d4_scientific_pass_terms_and_sanitize_boundaries(self) -> None:
        sci = {"bypass_ratio": "6.5", "passive_scalar": "Y_O2", "lowpass": "120Hz", "highpass": "10Hz", "bandpass": "ok", "compass": "N"}
        creds = {k: "sec_val" for k in ("pass", "passwd", "password", "passphrase", "passcode", "passkey", "user_pass", "DB_PASS", "smtp-pass", "dbPass", "userPass")}
        scrubbed = history_sanitize.scrub({**sci, **creds})
        for k, v in sci.items():
            self.assertEqual(scrubbed[k], v, k)
        for k in creds:
            self.assertEqual(scrubbed[k], "[REDACTED]", k)
        self.assertTrue(history_sanitize.is_excluded_path("C:/Straße/projekt/a.jsonl", ["C:/Straße/**"]))
        self.assertEqual(history_sanitize.redact('{"token":12345,"bypass_ratio":6.5}'), '{"token":[REDACTED],"bypass_ratio":6.5}')
        msg_out = history_sanitize.redact('API_KEY="SecA\nSecB"\nBearer\nTok_12345678\nMAC:aa:bb:' + 'cc:dd:ee:ff IPv6:fe80:' + ':1a2b C:/' + 'Users/Demo Name')
        for leak in ("SecA", "SecB", "Tok_12345678", "aa:bb:cc", "fe80::1a2b", "Demo Name"):
            self.assertNotIn(leak, msg_out, leak)
        for f_in in ("~~~xml\n<thinking>KEEP1</thinking>\n~~~\n~~~\nx\n~~~~", "~~~xml\n<thinking>KEEP2</thinking>\n~~~\n~~~~\nc\n~~~\n~~~~"):
            self.assertEqual(history_sanitize.clean(f_in), f_in)
        self.assertEqual(history_sanitize.clean("<system-reminder>x</system-reminder><skill>\n<name>s</name>\n</skill>\nVISIBLE_AFTER_SKILL"), "VISIBLE_AFTER_SKILL")
        evs = list(history_sources.parse([{"role": "assistant", "content": "前导\n<thinking>跨记录思考前半"}, {"role": "assistant", "content": "跨记录思考后半</thinking>\n最终可见结论"}], {}, []))
        self.assertEqual([e[1] for e in evs], ["前导", "最终可见结论"])

    def test_v4_counterexample_regressions(self) -> None:
        self.assertEqual(self.run_cli(["init", "--device", "v4box"])[0], 0)
        cfg, excl = history_core._config(self.state_dir), self.root / "v4_excl"
        excl.mkdir()
        it = {"kind": "独立对话", "project": "unassigned", "device": cfg["device"], "side": cfg["side"], "client": "codex", "stamp": "2026-05-01T10:00:00+00:00", "month": "2026-05", "key": "v4k1", "_cwd_candidates": [str(self.root)]}
        did, ba = history_store.make_path(it), f"# codex 会话 v4k1\n\n项目 `unassigned`　设备 `{cfg['device']}`　环境 `{cfg['side']}`\n\n## 2026-05-01T10:00:00+00:00　用户\n\nV4_A\n"
        for nxt in (ba, ba + "\n## 2026-05-01T10:05:00+00:00　助手\n\nV4_C\n", ba.replace("V4_A", "V4_B_FIN")):
            with (history_store.record_capture_and_upsert(self.state_dir, cfg, did, it, ba) and mock.patch.object(history_store, "save_local_docs", side_effect=OSError("cut"))): self.assertRaises(OSError, history_store.record_capture_and_upsert, self.state_dir, cfg, did, it, ba.replace("V4_A", "V4_B_TMP"))
            self.assertEqual((history_store.record_capture_and_upsert(self.state_dir, cfg, did, it, nxt)["local_index_ok"], history_store.load_watermarks(self.state_dir)["dirty_doc_ids"]), (True, []))
        history_store.save_watermarks(self.state_dir, 9, 8, [history_store.make_path({**it, "revision": True, "sha256": "a" * 64}), did])
        it2 = {**it, "key": "v4k2", "stamp": "2026-05-02T10:00:00+00:00"}
        self.assertEqual((history_store.drain_dirty_index_docs(self.state_dir, cfg)["dirty_doc_ids"], history_store.record_capture_and_upsert(self.state_dir, cfg, history_store.make_path(it2), it2, ba.replace("v4k1", "v4k2").replace("05-01", "05-02"))["local_index_ok"]), ([], True))
        db, cur1, iss_p, iss_s, oc_m, chg, crt, uf = history_store.index_db_path(self.state_dir), self.run_cli(["since", "--after", "2026-05-01", "--limit", "1"])[1]["next_cursor"], [], [], {}, [], set(), self.root / "u.service"
        with contextlib.closing(sqlite3.connect(db)) as c: c.execute("DELETE FROM docs WHERE revision=1"); c.execute("UPDATE doc_meta SET cwd_prefixes='[]'"); c.commit()
        with mock.patch.object(history_store, "upsert_index_single_or_batch", side_effect=sqlite3.OperationalError("database is locked")): self.assertFalse(history_store.drain_dirty_index_docs(self.state_dir, cfg, backfill_missing=True)["local_index_ok"])
        self.assertEqual((bool(history_store.load_watermarks(self.state_dir)["dirty_doc_ids"]), self.run_cli(["since", "--after", "2026-05-01", "--cursor", cur1])[0], history_store.drain_dirty_index_docs(self.state_dir, cfg)["local_index_ok"]), (True, 2, True))
        with contextlib.closing(sqlite3.connect(db)) as c: c.execute("UPDATE doc_meta SET cwd_prefixes=?", ("[" * 1500 + "]" * 1500,)); c.commit()
        with mock.patch.object(history_collect, "record_excluded_seen", side_effect=OSError("io")), contextlib.closing(sqlite3.connect(":memory:")) as oc, mock.patch.object(history_schedule, "_unit_snapshot", side_effect=[(None, None), OSError("rb")]): history_collect._mark_excluded_file({**cfg, "_state_dir": self.state_dir}, excl / "x.jsonl", denied_dirs=[excl], issues=iss_p); oc.execute("CREATE TABLE session_message(id TEXT,session_id TEXT,role TEXT,seq INT,data TEXT)"); oc.execute("CREATE TABLE session_part(message_id TEXT,session_id TEXT,ordinal INT,type TEXT,data TEXT)"); oc.execute("INSERT INTO session_message VALUES('1','s','user',1,?)", (json.dumps({"path": {"cwd": excl.as_uri()}, "text": "S"}),)); history_sources._opencode_extract_session_events(oc, "s", {"id", "session_id", "role", "seq", "data"}, {"message_id", "session_id", "ordinal", "type", "data"}, "", [], meta=oc_m, exclusions=(str(excl),)); self.assertRaises(OSError, history_schedule._change_unit, uf, (None, None), b"U", changed=chg, created=crt)
        evs_u = list(history_sources.parse([{"type": "session_meta", "payload": {"id": "ch1", "parent_thread_id": "pa1", "cwd": self.root.as_uri()}}, {"type": "session_meta", "payload": {"id": "pa1", "cwd": self.root.as_uri()}}, {"type": "event_msg", "payload": {"type": "agent_message", "message": "<think>t</think>OK"}}, {"type": "response_item", "payload": {"type": "message", "role": "assistant", "content": "OK"}}, {"type": "event_msg", "payload": {"type": "agent_message", "message": "OK"}}, "bad", {"type": "response_item", "payload": {"type": "message", "role": "assistant", "content": "OK"}}], {}, iss_s))
        self.assertEqual((self.run_cli(["since", "--after", "2026-05-01"])[0], self.run_cli(["reindex"])[0], iss_p, oc_m.get("_denied"), chg == [uf] and uf in crt, "mixed_session" not in iss_s, [e[1] for e in evs_u], history_sanitize.clean_stateful("~~~\n</think>\n~~~\nHID\n</think>\nVIS", ("think",))[0], history_sanitize.redact("https://a.example?k=1\U00020000完"), history_sanitize.is_excluded_path("C:/ß/a", ["C:/[ß]/**"]), history_sanitize.is_excluded_path("C:/s/a", ["C:/[ß]/**"]), history_sanitize.glob_overlaps_tree("C:/ı/**", Path("C:/I/s")), transcript_events._extract_codex_card_reply({"output": '{"answers":{"q9":"X"}}'}, [("q1", "Q?")]).answer, transcript_events._extract_codex_card_reply({"output": '{"answers":[{"id":"q9","answer":"X"},{"answer":"Y"}]}'}, [("q1", "Q?"), ("q2", "Q2?")]).answer), (1, 0, ["state_persist_failed"], True, True, True, ["OK", "OK", "OK"], "VIS", "[REDACTED]\U00020000完", True, False, True, "A1: X", "A1: X\nQ2: Q2?\nA2: Y"))

    def test_w4_boundary_counterexamples(self) -> None:
        self.assertEqual(self.run_cli(["init", "--device", "w4box"])[0], 0)
        cfg, real_lstat, real_fstat, real_wnb, real_awb = history_core._config(self.state_dir), Path.lstat, os.fstat, history_schedule._write_new_unit_bytes, history_schedule._atomic_write_unit_bytes
        for dv, ky in (("alpha-1111111111111111", "w4s"), ("alpha-5555555555555555", "w4s")):
            it = {"kind": "独立对话", "project": "unassigned", "device": dv, "side": cfg["side"], "client": "codex", "stamp": "2026-05-01T10:00:00+00:00", "month": "2026-05", "key": ky, "_cwd_candidates": [str(self.root)]}
            history_store.record_capture_and_upsert(self.state_dir, cfg, history_store.make_path(it), it, f"# codex 会话 {ky}\n\n项目 `unassigned`　设备 `{dv}`　环境 `{cfg['side']}`\n\n## 2026-05-01T10:00:00+00:00　用户\n\n{ky}\n")
        db, rev_did, unw_did = history_store.index_db_path(self.state_dir), history_store.make_path({"kind": "独立对话", "project": "unassigned", "device": "alpha-1111111111111111", "side": cfg["side"], "client": "codex", "month": "2026-05", "key": "w4s", "revision": True, "sha256": "b" * 64}), history_store.make_path({"kind": "独立对话", "project": "unassigned", "device": "alpha-1111111111111111", "side": cfg["side"], "client": "codex", "month": "2026-05", "key": "w4s", "revision": True, "sha256": "c" * 64})
        with contextlib.closing(sqlite3.connect(db)) as c: c.execute("UPDATE doc_meta SET cwd_prefixes='[]', logical_key='bad', turn_stamps='{}'"); c.commit()
        self.assertEqual((self.run_cli(["since", "--after", "2026-05-01", "--cwd", str(self.root)])[0], history_store.drain_dirty_index_docs(self.state_dir, cfg, backfill_missing=True)["local_index_ok"], self.run_cli(["since", "--after", "2026-05-01", "--cwd", str(self.root)])[1]["total_matched"]), (1, True, 2))
        c_p = sqlite3.connect(db)
        c_p.execute("UPDATE docs SET project='tampered'")
        c_p.commit()
        c_p.close()
        self.assertEqual((self.run_cli(["search", "w4s"])[0], history_store.drain_dirty_index_docs(self.state_dir, cfg, backfill_missing=True)["local_index_ok"], self.run_cli(["search", "w4s"])[1]["count"]), (1, True, 2))
        history_store.save_watermarks(self.state_dir, 9, 8, [unw_did, rev_did])
        agy_tr, iss_ok, iss_e, iss_v, xdg, xdg2, xdg3 = self.home_dir / ".gemini/antigravity/brain/w4g/.system_generated/logs/transcript.jsonl", [], [], [], self.root / "xdg_w4", self.root / "xdg_w4_upd", self.root / "xdg_w4_ino"
        agy_tr.parent.mkdir(parents=True)
        agy_tr.write_text("{}\n", encoding="utf-8")
        history_collect._mark_excluded_file({**cfg, "_state_dir": self.state_dir}, agy_tr, issues=iss_ok)
        with mock.patch.object(Path, "lstat", autospec=True, side_effect=lambda p: (_ for _ in ()).throw(NotADirectoryError(20, "nd")) if p.name == "w4s-" + "b" * 16 + ".md" else ((_ for _ in ()).throw(PermissionError("eio")) if p.name == "task.md" else real_lstat(p))), mock.patch.object(history_store, "record_stop_cwd", side_effect=ValueError("bad")): r_nd = history_store.drain_dirty_index_docs(self.state_dir, cfg); history_collect._mark_excluded_file({**cfg, "_state_dir": self.state_dir}, agy_tr, issues=iss_e); history_collect._mark_excluded_file({**cfg, "_state_dir": self.state_dir}, self.root / "ex.jsonl", denied_dirs=[self.root], issues=iss_v)
        blk_p = self.state_dir / "archive" / Path(rev_did).parent
        blk_p.parent.mkdir(parents=True, exist_ok=True)
        blk_p.write_bytes(b"F")
        r_blk = history_store.drain_dirty_index_docs(self.state_dir, cfg)
        blk_p.unlink()
        self.assertEqual((r_nd["local_index_ok"], r_blk["local_index_ok"], history_store.load_watermarks(self.state_dir)["dirty_doc_ids"], history_store.drain_dirty_index_docs(self.state_dir, cfg)["dirty_doc_ids"], iss_ok, iss_e, iss_v), (False, False, [rev_did], [], [], ["state_persist_failed"], ["state_persist_failed"]))
        cur0, xdg_u, ino_b, fds_s = self.run_cli(["since", "--after", "2026-05-01", "--limit", "1"])[1]["next_cursor"], [], [11], set()
        _st = lambda s, n: type("S", (), {k: (n if k == "st_ino" else getattr(s, k)) for k in ("st_mode", "st_ino", "st_dev", "st_nlink", "st_uid", "st_size", "st_mtime_ns", "st_ctime_ns")})()
        c_0 = sqlite3.connect(db)
        c_0.execute("UPDATE docs SET path=replace(path,'/w4s.md','/2026-05-01-w4s.md') WHERE device='alpha-5555555555555555'")
        c_0.execute("UPDATE doc_meta SET path=replace(path,'/w4s.md','/2026-05-01-w4s.md') WHERE path LIKE '%alpha-5555555555555555%'")
        c_0.commit()
        c_0.close()
        rc_p, res_p, _ = self.run_cli(["since", "--after", "2026-05-01", "--limit", "1", "--cursor", cur0])
        cur = self.run_cli(["since", "--after", "2026-05-01", "--limit", "1"])[1]["next_cursor"]
        c_1 = sqlite3.connect(db)
        c_1.execute("UPDATE docs SET path=replace(path,'alpha-1111111111111111','alpha-9999999999999999'),device='alpha-9999999999999999' WHERE device='alpha-1111111111111111'")
        c_1.execute("UPDATE doc_meta SET path=replace(path,'alpha-1111111111111111','alpha-9999999999999999'),logical_key=replace(logical_key,'alpha-1111111111111111','alpha-9999999999999999')")
        c_1.commit()
        c_1.close()
        real_open = os.open
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(xdg3)}, clear=False), mock.patch.object(os, "open", side_effect=lambda p, f, *a: (fd := real_open(p, f, *a), fds_s.add(fd) if str(p).endswith(".service") else fds_s.discard(fd))[0]), mock.patch.object(os, "fstat", side_effect=lambda fd: _st(real_fstat(fd), ino_b[0]) if fd in fds_s else real_fstat(fd)), mock.patch.object(Path, "lstat", autospec=True, side_effect=lambda p: _st(real_lstat(p), ino_b[0]) if p.suffix == ".service" else real_lstat(p)), mock.patch.object(history_schedule, "_invoke", side_effect=lambda a: (ino_b.__setitem__(0, 22), (_ for _ in ()).throw(subprocess.CalledProcessError(1, a))) if "enable" in a else ""): self.assertRaises(RuntimeError, history_schedule._systemd, "install", Path(cae_history.__file__).resolve(), False, {"interval_minutes": 5, "daily": None}); oc = sqlite3.connect(":memory:"); oc.execute("CREATE TABLE session_message(id TEXT,session_id TEXT,role TEXT,seq INT,data TEXT)"); oc.execute("CREATE TABLE session_part(message_id TEXT,session_id TEXT,ordinal INT,type TEXT,data TEXT)"); oc.execute("INSERT INTO session_message VALUES('1','s','assistant',1,?)", (json.dumps({"content": [{"type": "text", "text": "OC_T_OK", "thought": "note"}, {"type": "tool", "tool": "read"}, {"type": "tool_result", "content": "RAW_OUT"}]}),)); oc_ev = history_sources._opencode_extract_session_events(oc, "s", {"id", "session_id", "role", "seq", "data"}, {"message_id", "session_id", "ordinal", "type", "data"}, "", []); oc.close()
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(xdg)}, clear=False), mock.patch.object(history_schedule, "_invoke", return_value=""), mock.patch.object(history_schedule, "_write_new_unit_bytes", side_effect=lambda p, d, **k: (real_wnb(p, d, **k), Path(p).write_bytes(b"EXT"))[0] if xdg_u == [0] else real_wnb(p, d, **k)), mock.patch.object(history_schedule, "_atomic_write_unit_bytes", side_effect=lambda p, d, **k: (real_awb(p, d, **k), Path(p).write_bytes(b"EXT2") if xdg_u == [1] else None)[0]): xdg_u[:] = [0]; self.assertRaises(ValueError, history_schedule._systemd, "install", Path(cae_history.__file__).resolve(), False, {"interval_minutes": 5, "daily": None}); os.environ["XDG_CONFIG_HOME"] = str(xdg2); xdg_u[:] = []; history_schedule._systemd("install", Path(cae_history.__file__).resolve(), False, {"interval_minutes": 10, "daily": None}); xdg_u[:] = [1]; self.assertRaises(ValueError, history_schedule._systemd, "install", Path(cae_history.__file__).resolve(), False, {"interval_minutes": 5, "daily": None}); s1, ot = history_sanitize.clean_stateful("A\n<think>\n~~~\n"); s2, ot2 = history_sanitize.clean_stateful("</think>\n~~~\nHID\n</think>\nB", ot); c1, ct1 = history_sanitize.clean_stateful("<environment_context>\n~~~text\nL1"); c2, ct2 = history_sanitize.clean_stateful("HIDDEN\n</environment_context>", ct1); c3, ct3 = history_sanitize.clean_stateful("~~~\nINSIDE\n</environment_context>\nOUT", ct2); y1, yt1 = history_sanitize.clean_stateful("a<environment_context>\n~~~text\n</environment_context>"); y2, yt2 = history_sanitize.clean_stateful("HIDDEN", yt1); y3, yt3 = history_sanitize.clean_stateful("~~~\n</environment_context>b", yt2); m_sc = {}; ev_sc = list(history_sources.parse([{"role": "user", "isSidechain": "false", "content": "MAIN_OK"}], m_sc, [])); ev_t = [e[1] for e in history_sources.parse([{"type": "event_msg", "turn_id": "t1", "payload": {"type": "agent_message", "message": "OK"}}, {"type": "response_item", "turn_id": "t2", "payload": {"type": "message", "role": "assistant", "content": "OK"}}], {}, [])]; qs0 = transcript_events._extract_codex_questions({"arguments": '{"questions":[{"id":1,"question":"Q1?"},{"id":0,"question":"Q0?"}]}'}); rc_f, res_f, _ = self.run_cli(["since", "--after", "2026-05-01", "--limit", "1", "--cursor", cur]); self.assertEqual((rc_p, res_p["error"], rc_f, res_f["error"], list((xdg / "systemd/user").glob("*.service"))[0].read_bytes(), list((xdg2 / "systemd/user").glob("*.service"))[0].read_bytes(), (len(list((xdg3 / "systemd/user").glob("*.service"))), list((xdg3 / "systemd/user").glob("*.timer"))), [e[:2] for e in oc_ev], (s1, s2, ot2), (c1, c2, c3, ct3, bool(ct2)), (y1 + y2 + y3, yt3), history_sanitize.redact("300\u212ahttps://[2001:db8::1]/?q=abc[1]"), history_sanitize.redact("https://a1@[2001:db8::1]/?code=DEMO"), (history_sanitize.redact("https://u:X)Y@[2001:db8::1]/"), history_sanitize.redact("(https://example.org/?a=1)"), history_sanitize.redact("[x](https://example.org)")), history_sanitize.redact("DB_PASS=DEMO user_pass=DEMO PASS=DEMO bypass=1 lowpass=1 compass=north bypass_ratio=0.5"), history_sanitize.is_excluded_path("C:/STRASSE/a", ["C:/Straße/**"]), history_sanitize.is_excluded_path("C:/Straße/a", ["C:/STRASSE/**"]), history_sanitize.is_excluded_path("C:/I/a", ["C:/ı"]), bool(m_sc.get("subagent")), ev_sc[0][:2], ev_t, transcript_events._extract_codex_card_reply({"output": '{"answers":[{"id":0,"answer":"X"}]}'}, qs0).answer), (2, "stale_cursor_index_changed", 2, "stale_cursor_index_changed", b"EXT", b"EXT2", (1, []), [("assistant", "OC_T_OK"), ("tool", "调用工具: read")], ("A", "B", []), ("", "", "OUT", [], True), ("ab", []), "300\u212a[REDACTED][1]", "[REDACTED]", ("[REDACTED]", "([REDACTED])", "[x](https://example.org)"), "DB_PASS=[REDACTED] user_pass=[REDACTED] PASS=[REDACTED] bypass=1 lowpass=1 compass=north bypass_ratio=0.5", True, True, True, False, ("user", "MAIN_OK"), ["OK", "OK"], "Q1: Q0?\nA1: X")); st_z4, xdg4, real_rep, ext_rec = self.root / "st_z4", self.root / "xdg_z4", os.replace, []; self.assertEqual(self.run_cli(["--state-dir", str(st_z4), "init", "--device", "z4box"])[0], 0); cz4 = history_core._config(st_z4); itz = {"kind": "独立对话", "project": "unassigned", "device": cz4["device"], "side": cz4["side"], "client": "codex", "stamp": "2026-05-01T10:00:00+00:00", "month": "2026-05", "key": "z4s"}; history_store.record_capture_and_upsert(st_z4, cz4, history_store.make_path(itz), itz, f"# codex 会话 z4s\n\n项目 `unassigned`　设备 `{cz4['device']}`　环境 `{cz4['side']}`\n\n## 2026-05-01T10:00:00+00:00　用户\n\nz4u\n"); dbz = history_store.index_db_path(st_z4); z4_fix = [(sqlite3.connect(dbz).executescript(f"UPDATE {tb} SET {cl};").connection.close(), self.run_cli(["--state-dir", str(st_z4), "since", "--after", "2026-05-01"])[0], history_store.drain_dirty_index_docs(st_z4, cz4, backfill_missing=True)["local_index_ok"], (rz := self.run_cli(["--state-dir", str(st_z4), "since", "--after", "2026-05-01"]))[0], rz[1]["status"], rz[1]["total_matched"])[1:] for tb, cl in (("doc_meta", "is_subagent_no_user=1"), ("doc_meta", "user_turns=0"), ("docs", "revision=1"))]; _rep_z4 = lambda s, d: (real_rep(s, d), ((ep := Path(d).with_name("ext_same.tmp")).write_bytes(rb := Path(d).read_bytes()), ext_rec.extend([ep.lstat().st_ino, rb]), real_rep(ep, d)) if (ext_rec == [0] and str(d).endswith(".service")) else None)[0]; sc_p, cr_p = ("bypass_ratio", "passive_scalar", "lowpass", "lowPass", "highPass", "bandPass", "allPass", "byPass", "compass"), ("pass", "passwd", "passphrase", "passcode", "passkey", "user_pass", "DB_PASS", "dbPass", "userPass", "apiPass", "authPass")
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(xdg4)}, clear=False), mock.patch.object(history_schedule, "_invoke", side_effect=lambda a: (_ for _ in ()).throw(subprocess.CalledProcessError(1, a)) if (ext_rec and "enable" in a) else ""), mock.patch.object(os, "replace", side_effect=_rep_z4): history_schedule._systemd("install", Path(cae_history.__file__).resolve(), False, {"interval_minutes": 10, "daily": None}); ext_rec[:] = [0]; self.assertRaises(ValueError, history_schedule._systemd, "install", Path(cae_history.__file__).resolve(), False, {"interval_minutes": 5, "daily": None}); sv4 = list((xdg4 / "systemd/user").glob("*.service"))[0]; self.assertEqual((z4_fix, sv4.lstat().st_ino == ext_rec[1], sv4.read_bytes() == ext_rec[2], all((history_sanitize.redact(f"{k}=Sec9"), history_sanitize.scrub({k: "Sec9"})[k], history_sanitize.is_sensitive_or_internal_key(k)) == (f"{k}=Sec9", "Sec9", False) for k in sc_p), all((history_sanitize.redact(f"{k}=Sec9"), history_sanitize.scrub({k: "Sec9"})[k], history_sanitize.is_sensitive_or_internal_key(k)) == (f"{k}=[REDACTED]", "[REDACTED]", True) for k in cr_p)), ([(0, True, 0, "ok", 1), (1, True, 0, "ok", 1), (0, True, 0, "ok", 1)], True, True, True, True))

    def test_p6_body_backfill_disabled_commands_and_nested_url_redaction(self) -> None:
        self.assertEqual(self.run_cli(["init", "--device", "p6box"])[0], 0)
        cfg = history_core._config(self.state_dir)
        item = {"kind": "独立对话", "project": "unassigned", "device": cfg["device"], "side": cfg["side"],
                "client": "codex", "stamp": "2026-05-12T10:00:00+00:00", "month": "2026-05", "key": "p6body"}
        did = history_store.make_path(item)
        body = (f"# codex 会话 p6body\n\n项目 `unassigned`　设备 `{cfg['device']}`　环境 `{cfg['side']}`\n\n"
                "## 2026-05-12T10:00:00+00:00　用户\n\n校验词 CORRECT 保持归档与签名不变\n")
        self.assertTrue(history_store.record_capture_and_upsert(self.state_dir, cfg, did, item, body)["local_index_ok"])
        self.assertEqual((self.run_cli(["search", "CORRECT"])[1]["count"], self.run_cli(["search", "ANOTHER"])[1]["count"]), (1, 0))
        db_path = history_store.index_db_path(self.state_dir)
        with contextlib.closing(sqlite3.connect(db_path)) as con:
            rowid = con.execute("SELECT rowid FROM docs WHERE path=?", (did,)).fetchone()[0]
            tampered = body.replace("CORRECT", "ANOTHER")
            con.execute("UPDATE docs SET body=? WHERE rowid=?", (tampered, rowid))
            con.execute("DELETE FROM words WHERE rowid=?", (rowid,))
            con.execute("INSERT INTO words(rowid,body) VALUES(?,?)", (rowid, tampered))
            con.commit()
        self.assertEqual((self.run_cli(["search", "CORRECT"])[1]["count"], self.run_cli(["search", "ANOTHER"])[1]["count"]), (0, 1))
        repaired = history_store.drain_dirty_index_docs(self.state_dir, cfg, backfill_missing=True)
        self.assertEqual((repaired["local_index_ok"], repaired["dirty_doc_ids"]), (True, []))
        self.assertEqual((self.run_cli(["search", "CORRECT"])[1]["count"], self.run_cli(["search", "ANOTHER"])[1]["count"]), (1, 0))
        with contextlib.closing(sqlite3.connect(db_path)) as con:
            con.execute("UPDATE docs SET body=replace(body,'CORRECT','ANOTHER') WHERE path=?", (did,))
            con.commit()
        self.assertEqual(self.run_cli(["search", "CORRECT"])[1]["count"], 0)
        self.assertTrue(history_store.drain_dirty_index_docs(self.state_dir, cfg, backfill_missing=True)["local_index_ok"])
        self.assertEqual((self.run_cli(["search", "CORRECT"])[1]["count"], self.run_cli(["search", "ANOTHER"])[1]["count"]), (1, 0))
        legacy_src = self.root / "legacy_empty"
        legacy_src.mkdir()
        rc_dis, dis_res, _ = self.run_cli(["disable"])
        self.assertEqual((rc_dis, dis_res["status"]), (0, "disabled"))
        for manual_cmd in (["sync"], ["backfill"], ["import-legacy", "--source", str(legacy_src)], ["reindex"]):
            rc_m, res_m, _ = self.run_cli(manual_cmd)
            self.assertEqual((rc_m, res_m.get("status"), res_m.get("reason")), (0, "skipped", "disabled"), manual_cmd)
        self.assertEqual(history_sanitize.redact("https://[2001:db8::1]/p?q=a(b(c)d)"), "[REDACTED]")
        self.assertEqual(history_sanitize.redact("(https://[2001:db8::1]/p?q=a(b)c)"), "([REDACTED])")
        self.assertEqual(history_sanitize.redact("(https://[2001:db8::1]/p?q=a(b(c(d)e)f)g)"), "([REDACTED])")
        self.assertEqual(history_sanitize.redact("https://example.org/wiki/A_(B_(C))?token=demo"), "[REDACTED]")
        self.assertEqual(history_sanitize.redact("(https://example.org/wiki/A_(B_(C)))"), "(https://example.org/wiki/A_(B_(C)))")
        self.assertEqual(history_sanitize.redact_lenient_finish_val(
            r'"https:\/\/[2001:db8::1]\/p?q=a(b(c)d)"', "https://[2001:db8::1]/p?q=a(b(c)d)", True, False), "[REDACTED]")

    def test_p6_schedule_first_readback_rollback_and_zero_ino_stat(self) -> None:
        script_path = Path(cae_history.__file__).resolve()
        real_snap = history_schedule._unit_snapshot
        real_wnb = history_schedule._write_new_unit_bytes
        real_awb = history_schedule._atomic_write_unit_bytes
        xdg_new, xdg_over = self.root / "xdg_p6_new", self.root / "xdg_p6_over"
        arm_new = [0]
        with (
            mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(xdg_new)}, clear=False),
            mock.patch.object(history_schedule, "_invoke", return_value=""),
            mock.patch.object(history_schedule, "_write_new_unit_bytes", side_effect=lambda p, d: (res := real_wnb(p, d), arm_new.__setitem__(0, 1) if arm_new[0] == 0 else None)[0]),
            mock.patch.object(history_schedule, "_unit_snapshot", side_effect=lambda p: (arm_new.__setitem__(0, 2), (_ for _ in ()).throw(OSError("transient_new_read")))[1] if arm_new[0] == 1 else real_snap(p)),
        ):
            with self.assertRaisesRegex(OSError, "transient_new_read"):
                history_schedule._systemd("install", script_path, False, {"interval_minutes": 5, "daily": None})
        self.assertEqual(list((xdg_new / "systemd/user").glob("*")), [])
        arm_over = [0]
        with (
            mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(xdg_over)}, clear=False),
            mock.patch.object(history_schedule, "_invoke", return_value=""),
        ):
            history_schedule._systemd("install", script_path, False, {"interval_minutes": 10, "daily": None})
            svc_path = next((xdg_over / "systemd/user").glob("*.service"))
            tmr_path = next((xdg_over / "systemd/user").glob("*.timer"))
            orig_svc, orig_tmr = svc_path.read_bytes(), tmr_path.read_bytes()
            with (
                mock.patch.object(history_schedule, "_atomic_write_unit_bytes", side_effect=lambda p, d: (res := real_awb(p, d), arm_over.__setitem__(0, 1) if arm_over[0] == 0 else None)[0]),
                mock.patch.object(history_schedule, "_unit_snapshot", side_effect=lambda p: (arm_over.__setitem__(0, 2), (_ for _ in ()).throw(OSError("transient_overwrite_read")))[1] if arm_over[0] == 1 else real_snap(p)),
            ):
                with self.assertRaisesRegex(OSError, "transient_overwrite_read"):
                    history_schedule._systemd("install", script_path, False, {"interval_minutes": 5, "daily": None})
            self.assertEqual((svc_path.read_bytes() == orig_svc, tmr_path.read_bytes() == orig_tmr, b"10min" in tmr_path.read_bytes()), (True, True, True))
        real_lstat = Path.lstat
        real_st = real_lstat(svc_path)
        mk_st = lambda dev, ino, mtime: type("ZeroInoStat", (), {
            k: (dev if k == "st_dev" else (ino if k == "st_ino" else (mtime if k == "st_mtime_ns" else getattr(real_st, k))))
            for k in ("st_mode", "st_ino", "st_dev", "st_nlink", "st_uid", "st_size", "st_mtime_ns", "st_ctime_ns")
        })()
        for fake_dev in (real_st.st_dev, 0):
            z_st = mk_st(fake_dev, 0, real_st.st_mtime_ns)
            with mock.patch.object(Path, "lstat", autospec=True, side_effect=lambda p, zs=z_st: zs if p == svc_path else real_lstat(p)):
                snap_bytes, snap_ident = history_schedule._unit_snapshot(svc_path)
                resolved_pair = history_schedule._resolve_reg_dev_ino(svc_path, z_st)
            self.assertEqual(
                (snap_bytes == orig_svc, snap_ident[:2] == (real_st.st_dev, real_st.st_ino), snap_ident[1] != 0, resolved_pair == (real_st.st_dev, real_st.st_ino)),
                (True, True, True, True),
            )
        bad_mtime_st = mk_st(real_st.st_dev, 0, real_st.st_mtime_ns + 1000)
        with mock.patch.object(Path, "lstat", autospec=True, side_effect=lambda p: bad_mtime_st if p == svc_path else real_lstat(p)):
            self.assertRaises(ValueError, history_schedule._unit_snapshot, svc_path)

    def test_p7_backfill_orphan_cleanup_nested_quote_url_and_first_lstat_rollback(self) -> None:
        self.assertEqual(self.run_cli(["init", "--device", "p7box"])[0], 0)
        cfg = history_core._config(self.state_dir)
        item = {"kind": "独立对话", "project": "unassigned", "device": cfg["device"], "side": cfg["side"], "client": "codex", "stamp": "2026-05-15T10:00:00+00:00", "month": "2026-05", "key": "p7key"}
        did, db_path = history_store.make_path(item), history_store.index_db_path(self.state_dir)
        body = f"# codex 会话 p7key\n\n项目 `unassigned`　设备 `{cfg['device']}`　环境 `{cfg['side']}`\n\n## 2026-05-15T10:00:00+00:00　用户\n\nP7_LOCAL_BODY_ONLY\n"
        self.assertTrue(history_store.record_capture_and_upsert(self.state_dir, cfg, did, item, body)["local_index_ok"])
        with contextlib.closing(sqlite3.connect(db_path)) as con:
            con.executescript("UPDATE docs SET path=replace(path,'/p7key.md','/2026-05-15-p7key.md'); UPDATE doc_meta SET path=replace(path,'/p7key.md','/2026-05-15-p7key.md');")
        for _ in range(2):
            bf_res = history_store.drain_dirty_index_docs(self.state_dir, cfg, backfill_missing=True)
            with contextlib.closing(sqlite3.connect(db_path)) as con:
                self.assertEqual((bf_res["local_index_ok"], bf_res["dirty_doc_ids"], con.execute("SELECT path FROM docs").fetchall(),
                                  con.execute("SELECT path FROM doc_meta").fetchall(), con.execute("SELECT COUNT(*) FROM words").fetchone()[0]),
                                 (True, [], [(did,)], [(did,)], 1))
        cloud_did = "独立对话/peer-1111111111111111/linux/codex/2026-05/cpeer.md"
        cloud_body = "# codex 会话 cpeer\n\n项目 `unassigned`　设备 `peer-1111111111111111`　环境 `linux`\n\n## 2026-05-15T11:00:00+00:00　用户\n\nP7_CLOUD_REMOTE_KEEP\n"
        cloud_meta = history_store._extract_doc_meta_row(cloud_did, "unassigned", "peer-1111111111111111", "codex", "2026-05-15T11:00:00+00:00", 0, cloud_body)
        with contextlib.closing(sqlite3.connect(db_path)) as con:
            con.executescript("UPDATE docs SET path=replace(path,'/p7key.md','/2026-05-15-p7key.md'); UPDATE doc_meta SET path=replace(path,'/p7key.md','/2026-05-15-p7key.md');")
            c_cur = con.execute("INSERT INTO docs VALUES(?,?,?,?,?,?,?,?,?)", (cloud_did, "unassigned", "peer-1111111111111111", "codex", "2026-05-15T11:00:00+00:00", 0, "sig_cloud", "cloud", cloud_body))
            con.execute("INSERT OR REPLACE INTO doc_meta VALUES(?,?,?,?,?,?,?,?,?)", cloud_meta)
            con.execute("INSERT INTO words(rowid,body) VALUES(?,?)", (c_cur.lastrowid, cloud_body))
            l_cur = con.execute("INSERT INTO docs VALUES(?,?,?,?,?,?,?,?,?)", ("独立对话/loc/win/codex/2026-05/orphan.md", "unassigned", "loc", "codex", "", 0, "sig_loc", "local", "P7_ORPHAN_DROP"))
            con.execute("INSERT INTO words(rowid,body) VALUES(?,?)", (l_cur.lastrowid, "P7_ORPHAN_DROP"))
            con.execute("INSERT INTO words(rowid,body) VALUES(9999,'P7_DANGLING_FTS')")
            con.commit()
        with mock.patch.object(history_store, "upsert_index_single_or_batch", side_effect=sqlite3.OperationalError("database is locked")): self.assertFalse(history_store.drain_dirty_index_docs(self.state_dir, cfg, backfill_missing=True)["local_index_ok"])
        self.assertTrue(history_store.drain_dirty_index_docs(self.state_dir, cfg)["local_index_ok"])
        with contextlib.closing(sqlite3.connect(db_path)) as con:
            self.assertEqual((con.execute("SELECT path, owner FROM docs ORDER BY owner").fetchall(),
                              con.execute("SELECT path FROM doc_meta ORDER BY path").fetchall(), con.execute("SELECT COUNT(*) FROM words").fetchone()[0]),
                             ([(cloud_did, "cloud"), (did, history_store.owner(cfg))], sorted([(cloud_did,), (did,)]), 2))
            con.executescript("UPDATE docs SET path=replace(path,'/p7key.md','/2026-05-15-p7key.md'); UPDATE doc_meta SET path=replace(path,'/p7key.md','/2026-05-15-p7key.md'); INSERT INTO words(rowid,body) VALUES(9999,'P7_DANGLING_FTS');")
        with mock.patch.object(history_store, "upsert_index_single_or_batch", side_effect=sqlite3.OperationalError("database is locked")): self.assertFalse(history_store.drain_dirty_index_docs(self.state_dir, cfg, backfill_missing=True)["local_index_ok"])
        self.assertTrue(history_store.record_capture_and_upsert(self.state_dir, cfg, did, item, body)["local_index_ok"])
        with contextlib.closing(sqlite3.connect(db_path)) as con: self.assertEqual((con.execute("SELECT path, owner FROM docs ORDER BY owner").fetchall(), con.execute("SELECT COUNT(*) FROM doc_meta").fetchone()[0], con.execute("SELECT COUNT(*) FROM words").fetchone()[0], [self.run_cli(["search", kw])[1]["count"] for kw in ("P7_LOCAL_BODY_ONLY", "P7_CLOUD_REMOTE_KEEP", "P7_ORPHAN_DROP", "P7_DANGLING_FTS")]), ([(cloud_did, "cloud"), (did, history_store.owner(cfg))], 2, 2, [1, 1, 0, 0]))
        for raw_u, exp_u in (("https://example.org/p?q=a(b('demo')c)d", "[REDACTED]"), ("(https://example.org/p?q=a(b('demo')c)d)", "([REDACTED])"),
                             ("'https://example.org/p?q=1'", "'[REDACTED]'"), ("'https://example.org/p?q=a(b)c'", "'[REDACTED]'"),
                             ("'https://example.org/p?q=a(b('demo')c)d'", "'[REDACTED]'"), ("https://example.org/p?q='demo'&x=1", "[REDACTED]"),
                             ("https://example.org/p?q='a(b)'&x=1", "[REDACTED]"), ("'https://example.org/p?q=a(b('d,emo')c)d'", "'[REDACTED]'"),
                             ("['https://a.org?q=1', 'https://b.org?q=2']", "['[REDACTED]', '[REDACTED]']"), ("['Visit https://example.org/p?q=1','other']", "['Visit [REDACTED]','other']")):
            self.assertEqual(history_sanitize.redact(raw_u), exp_u, raw_u)
        self.assertEqual((list(history_sanitize._iter_link_spans("https://example.org/p?q='a(b)'&x=1")), list(history_sanitize._iter_link_spans("'https://example.org/p?q=a(b('d,emo')c)d'")), [(e[0], e[1]) for e in history_sources.parse([{"type": "event_msg", "payload": {"type": "user_message", "message": "yes"}}, {"type": "response_item", "payload": {"type": "message", "role": "assistant", "content": "first"}}, {"type": "turn_context", "payload": {"turn_id": "t2"}}, {"type": "response_item", "payload": {"type": "message", "role": "user", "content": "yes"}}, {"type": "response_item", "payload": {"type": "message", "role": "assistant", "content": "second"}}], {}, [])], [(e[0], e[1]) for e in history_sources.parse([{"type": "turn_context", "payload": {"turn_id": "t1"}}, {"type": "event_msg", "payload": {"type": "user_message", "message": "yes"}}, {"type": "response_item", "payload": {"type": "message", "role": "user", "content": "yes"}}, {"type": "event_msg", "payload": {"type": "agent_message", "message": "same"}}, {"type": "turn_context", "payload": {"turn_id": "t2"}}, {"type": "response_item", "payload": {"type": "message", "role": "user", "content": "yes"}}, {"type": "response_item", "payload": {"type": "message", "role": "assistant", "content": "same"}}], {}, [])]), ([(0, 34)], [(1, 40)], [("user", "yes"), ("assistant", "first"), ("user", "yes"), ("assistant", "second")], [("user", "yes"), ("assistant", "same"), ("user", "yes"), ("assistant", "same")]))
        self.assertEqual(history_sanitize.redact_lenient_finish_val(r'"https:\/\/example.org\/p?q=a(b(\'demo\')c)d"', "https://example.org/p?q=a(b('demo')c)d", True, False), "[REDACTED]")
        script_path, real_lstat, real_wnb, real_awb = Path(cae_history.__file__).resolve(), Path.lstat, history_schedule._write_new_unit_bytes, history_schedule._atomic_write_unit_bytes
        xdg_new, xdg_over, arm_new, arm_over = self.root / "xdg_p7_lstat_new", self.root / "xdg_p7_lstat_over", [0], [0]
        with (mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(xdg_new)}, clear=False), mock.patch.object(history_schedule, "_invoke", return_value=""),
              mock.patch.object(history_schedule, "_write_new_unit_bytes", side_effect=lambda p, d: (res := real_wnb(p, d), arm_new.__setitem__(0, 1) if arm_new[0] == 0 else None)[0]),
              mock.patch.object(Path, "lstat", autospec=True, side_effect=lambda p: (arm_new.__setitem__(0, 2), (_ for _ in ()).throw(OSError("transient_new_first_lstat")))[1] if (arm_new[0] == 1 and p.suffix == ".service") else real_lstat(p))):
            with self.assertRaisesRegex(OSError, "transient_new_first_lstat"):
                history_schedule._systemd("install", script_path, False, {"interval_minutes": 5, "daily": None})
        self.assertEqual(list((xdg_new / "systemd/user").glob("*")), [])
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(xdg_over)}, clear=False), mock.patch.object(history_schedule, "_invoke", return_value=""):
            history_schedule._systemd("install", script_path, False, {"interval_minutes": 10, "daily": None})
            svc_path, tmr_path = next((xdg_over / "systemd/user").glob("*.service")), next((xdg_over / "systemd/user").glob("*.timer"))
            orig_svc, orig_tmr = svc_path.read_bytes(), tmr_path.read_bytes()
            with (mock.patch.object(history_schedule, "_atomic_write_unit_bytes", side_effect=lambda p, d: (res := real_awb(p, d), arm_over.__setitem__(0, 1) if arm_over[0] == 0 else None)[0]),
                  mock.patch.object(Path, "lstat", autospec=True, side_effect=lambda p: (arm_over.__setitem__(0, 2), (_ for _ in ()).throw(OSError("transient_overwrite_first_lstat")))[1] if (arm_over[0] == 1 and p == svc_path) else real_lstat(p))):
                with self.assertRaisesRegex(OSError, "transient_overwrite_first_lstat"):
                    history_schedule._systemd("install", script_path, False, {"interval_minutes": 5, "daily": None})
            self.assertEqual((svc_path.read_bytes() == orig_svc, tmr_path.read_bytes() == orig_tmr, b"10min" in tmr_path.read_bytes()), (True, True, True))

    def test_ae4_counterexample_regressions(self) -> None:
        excl, real_seen, step = self.root / "ae4_excl", history_collect.record_excluded_seen, [1]
        excl.mkdir()
        tf = excl / "s.jsonl"
        tf.write_text("{}\n", encoding="utf-8")
        self.assertEqual(self.run_cli(["init", "--device", "ae4box", "--exclude", str(excl)])[0], 0)
        cfg, db = history_core._config(self.state_dir), history_store.index_db_path(self.state_dir)
        c0 = sqlite3.connect(db)
        r0 = c0.execute("INSERT INTO docs VALUES('独立对话/loc/win/codex/2026-05/orp.md','unassigned','loc','codex','',0,'s','local','AE4_ORP')").lastrowid
        c0.execute("INSERT INTO words(rowid,body) VALUES(?,'AE4_ORP')", (r0,))
        c0.commit()
        c0.close()
        ro_hold = history_store._open_readonly(db)
        r_b1 = history_store.drain_dirty_index_docs(self.state_dir, cfg, backfill_missing=True, lock_timeout_ms=10)
        wm_b1 = history_store.load_watermarks(self.state_dir)
        ro_hold.close()
        r_d1 = history_store.drain_dirty_index_docs(self.state_dir, cfg)
        c1 = sqlite3.connect(db)
        rem1 = (c1.execute("SELECT COUNT(*) FROM docs").fetchone()[0], c1.execute("SELECT COUNT(*) FROM words").fetchone()[0])
        r1 = c1.execute("INSERT INTO docs VALUES('独立对话/loc/win/codex/2026-05/orp2.md','unassigned','loc','codex','',0,'s','local','AE4_ORP2')").lastrowid
        c1.execute("INSERT INTO words(rowid,body) VALUES(?,'AE4_ORP2')", (r1,))
        c1.commit()
        c1.close()
        ro_h2 = history_store._open_readonly(db)
        r_b2 = history_store.drain_dirty_index_docs(self.state_dir, cfg, backfill_missing=True, lock_timeout_ms=10)
        ro_h2.close()
        history_store.save_watermarks(self.state_dir, 4, 3, [])
        r_miss = history_store.drain_dirty_index_docs(self.state_dir, cfg)
        history_store.save_watermarks(self.state_dir, 4, 3, [history_store._PRUNE_ORPHANS_SENTINEL])
        it = {"kind": "独立对话", "project": "unassigned", "device": cfg["device"], "side": cfg["side"], "client": "codex", "stamp": "2026-05-16T10:00:00+00:00", "month": "2026-05", "key": "ae4k"}
        did = history_store.make_path(it)
        r_up = history_store.record_capture_and_upsert(self.state_dir, cfg, did, it, f"# codex 会话 ae4k\n\n项目 `unassigned`　设备 `{cfg['device']}`　环境 `{cfg['side']}`\n\n## 2026-05-16T10:00:00+00:00　用户\n\nAE4_KEEP\n")
        c2 = sqlite3.connect(db)
        paths2 = c2.execute("SELECT path FROM docs").fetchall()
        c2.close()
        with core.advisory_file_lock(self.state_dir / "history.lock"), mock.patch.object(history_store, "record_stop_cwd", side_effect=lambda *a: (_ for _ in ()).throw(OSError("c")) if step[0] != 2 else None), mock.patch.object(history_collect, "record_excluded_seen", side_effect=lambda *a: (_ for _ in ()).throw(ValueError("e")) if step[0] != 1 else real_seen(*a)): rc_s1, rs1, _ = self.run_cli(self.build_stop_cli_args(client="claude", session_id="s1", cwd=str(excl), transcript_path=str(tf))); step[0] = 2; rs2 = history_core.on_stop(tf, excl, "claude", "s1", lambda p: (), state_dir=self.state_dir); step[0] = 3; rs3 = history_core.on_stop(tf, excl, "claude", "s1", lambda p: (), state_dir=self.state_dir); ua, ub, nb = "https://example.org/wiki/A_(B_('90s))?q=demo", "'https://example.org/p?q='a(b)'&x=1'", [{"type": "event_msg", "turn_id": "t1", "payload": {"type": "user_message", "message": "beta"}}, {"type": "response_item", "turn_id": "t1", "payload": {"type": "message", "role": "user", "content": "<subagent_notification>done</subagent_notification>"}}]; self.assertEqual((r_b1["local_index_ok"], wm_b1["dirty_doc_ids"], r_d1["local_index_ok"], r_d1["dirty_doc_ids"], rem1, r_b2["local_index_ok"], r_miss["local_index_ok"], r_up["local_index_ok"], paths2, rc_s1, rs1.get("warnings"), history_store.source_path_sha256(tf) in history_store.load_excluded_seen(self.state_dir), rs2.get("warnings"), rs3.get("warnings"), list(history_sanitize._iter_link_spans(ua)), history_sanitize.redact(ua), list(history_sanitize._iter_link_spans(ub)), history_sanitize.redact(ub), history_sanitize.redact("'https://a.org?q=1', 'https://b.org?q=2'"), history_sanitize.redact("['https://a.org?q=','https://b.org?q=2']"), [[(e[0], e[1]) for e in history_sources.parse([{"type": "response_item", ck: {"turn_id": "t1"}, "payload": {"type": "message", "role": "user", "content": "alpha"}}, {"type": "event_msg", ck: {"turn_id": "t1"}, "payload": {"type": "user_message", "message": "alpha"}}, {"type": "event_msg", ck: {"turn_id": "t2"}, "payload": {"type": "user_message", "message": "beta"}}], {}, [])] for ck in ("metadata", "_echo_columns")], [(e[0], e[1]) for e in history_sources.parse(nb, {}, [])], [(e[0], e[1]) for e in history_sources.parse(list(reversed(nb)), {}, [])]), (False, [history_store._PRUNE_ORPHANS_SENTINEL], True, [], (0, 0), False, False, True, [(did,)], 0, ["stop_cwd_persist_failed"], True, ["excluded_state_persist_failed"], ["stop_cwd_persist_failed", "excluded_state_persist_failed"], [(0, 44)], "[REDACTED]", [(1, 35)], "'[REDACTED]'", "'[REDACTED]', '[REDACTED]'", "['[REDACTED]','[REDACTED]']", [[("user", "alpha"), ("user", "beta")]] * 2, [("user", "beta"), ("receipt", "<subagent_notification>done</subagent_notification>")], [("receipt", "<subagent_notification>done</subagent_notification>"), ("user", "beta")]))

    def test_null_top_turn_id_forwards_valid_metadata_or_echo_column_turn(self) -> None:
        for carrier_key in ("metadata", "_echo_columns"):
            records = [
                {
                    "type": "response_item",
                    "turn_id": None,
                    carrier_key: {"turn_id": "t1"},
                    "payload": {"type": "message", "role": "user", "content": "alpha"},
                },
                {
                    "type": "event_msg",
                    "turn_id": None,
                    carrier_key: {"turn_id": "t1"},
                    "payload": {"type": "user_message", "message": "alpha"},
                },
                {
                    "type": "event_msg",
                    "turn_id": None,
                    "turnId": None,
                    carrier_key: {"turn_id": "t2"},
                    "payload": {"type": "user_message", "turnId": None, "message": "beta"},
                },
            ]
            parsed = [(ev[0], ev[1]) for ev in history_sources.parse(records, {}, [])]
            self.assertEqual(parsed, [("user", "alpha"), ("user", "beta")], carrier_key)
            self.assertIsNone(records[2]["turn_id"])
            self.assertIsNone(records[2]["payload"]["turnId"])

if __name__ == "__main__": unittest.main()
