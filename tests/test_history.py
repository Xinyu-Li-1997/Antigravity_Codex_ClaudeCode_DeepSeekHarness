# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""cae-history 三平面代数水位、排除零正文残留、最新优先游标分页、中日韩环视脱敏与 XML 定时任务单测。"""
from __future__ import annotations
import argparse
import ast
import compression.zstd as zstd
import contextlib
import datetime as dt
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import xml.etree.ElementTree as ET
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
from runtime.l0_core import core
from runtime.history import cae_history, history_core, history_query, history_schedule, history_store
STATE_ATTACKS_FIXTURE = REPO_ROOT / "tests" / "fixtures" / "history" / "state_attacks.json"
PLATFORM_SKIP_ALLOWLIST: frozenset[str] = frozenset()

def _files(root):
    for entry in root.iterdir():
        if entry.is_dir():
            yield from _files(entry)
        elif entry.is_file():
            yield entry
        else:
            raise OSError("无法核验状态文件")

class HistorySandboxTestCase(unittest.TestCase):
    """全隔离临时目录沙盒基类：重定向全部客户端与历史状态环境变量，严禁触碰宿主机真实目录或计划任务。"""

    def _platform_skip(self, reason: str) -> None:
        self.assertIn(self._testMethodName, PLATFORM_SKIP_ALLOWLIST, f"禁止无白名单 skipTest: {self._testMethodName}")
        self.skipTest(reason)

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="cae-hist-ut-")
        self.addCleanup(self._tmp.cleanup)
        super().setUp()
        self.root = Path(self._tmp.name).resolve()
        self.home_dir = self.root / "home"
        self.state_dir = self.root / "history_state"
        self.cloud_dir = self.root / "cloud_drive"
        self.codex_dir = self.home_dir / ".codex"
        self.claude_dir = self.home_dir / ".claude"
        self.dsh_dir = self.home_dir / ".dsh"
        self.opencode_dir = self.home_dir / ".local" / "share" / "opencode"
        self.local_appdata = self.home_dir / "AppData" / "Local"
        for folder in (self.home_dir, self.cloud_dir, self.codex_dir / "sessions", self.claude_dir / "projects",
                       self.dsh_dir / "sessions", self.opencode_dir, self.local_appdata):
            folder.mkdir(parents=True, exist_ok=True)
        env_overrides = {
            "UGUARD_RECEIPT_STATE_DIR": str(self.root / "receipts"),
            "HOME": str(self.home_dir), "USERPROFILE": str(self.home_dir),
            "LOCALAPPDATA": str(self.local_appdata),
            "XDG_DATA_HOME": str(self.home_dir / ".local" / "share"),
            "CAE_HISTORY_HOME": str(self.state_dir), "UGUARD_HISTORY_STATE_DIR": str(self.state_dir),
            "CODEX_HOME": str(self.codex_dir), "CLAUDE_CONFIG_DIR": str(self.claude_dir), "DSH_HOME": str(self.dsh_dir),
            "OPENCODE_DATA_DIR": str(self.opencode_dir),
        }
        self._env_patch = mock.patch.dict(os.environ, env_overrides, clear=False)
        self._env_patch.start()
        self.addCleanup(self._env_patch.stop)

    def run_cli(self, argv: list[str]) -> tuple[int, dict | None, str]:
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cae_history.main(argv)
        raw = buf.getvalue().strip()
        payload = json.loads(raw) if raw else None
        return rc, payload, raw

    def build_stop_cli_args(self, *, client: str, session_id: str, cwd: str, transcript_path: str) -> list[str]:
        script = REPO_ROOT / "runtime" / "history" / "cae_history.py"
        full_argv = core.build_on_stop_argv(sys.executable, script, client=client, session_id=session_id, cwd=cwd, transcript_path=transcript_path)
        self.assertEqual(full_argv[:7], [sys.executable, "-I", "-B", "-X", "utf8", str(script), "on-stop"])
        return full_argv[6:]

    def write_codex_jsonl(self, rel_name: str, sid: str, cwd: str | Path, turns: list[tuple[str, str, str]], *, compress_zst: bool=False) -> Path:
        stamp = turns[0][2] if turns else "2026-04-10T08:00:00Z"
        rows = [{"type": "session_meta", "timestamp": stamp, "payload": {"id": sid, "cwd": str(cwd), "timestamp": stamp}}]
        for role, text, stamp in turns:
            ev_type = "user_message" if role == "user" else "agent_message"
            rows.append({"type": "event_msg", "timestamp": stamp, "payload": {"type": ev_type, "message": text}})
        raw_bytes = ("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n").encode("utf-8")
        target = self.codex_dir / "sessions" / rel_name
        target.parent.mkdir(parents=True, exist_ok=True)
        if compress_zst:
            target.write_bytes(zstd.compress(raw_bytes))
        else:
            target.write_bytes(raw_bytes)
        return target

class TestHistoryHygieneAndFixtures(HistorySandboxTestCase):
    """模块行数预算、平台跳过白名单与 state_attacks.json 全量原样验收。"""

    def test_module_line_budget_and_no_unallowlisted_skiptest(self) -> None:
        source_text = Path(__file__).read_text(encoding="utf-8")
        line_count = len(source_text.splitlines())
        self.assertLessEqual(line_count, 1100, f"test_history.py 行数超上限: {line_count} > 1100")
        tree = ast.parse(source_text)
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Attribute) and sub.attr == "skipTest":
                        self.fail(f"{node.name} 直接调用了 skipTest，必须通过 _platform_skip 受白名单管控")

    def test_state_path_default_and_overrides(self) -> None:
        with mock.patch.dict(os.environ, {"CAE_HISTORY_HOME": "", "UGUARD_HISTORY_STATE_DIR": ""}, clear=False):
            default_p = history_store.state_path()
            self.assertEqual(default_p.parts[-2:], ("cae-harness", "history"))
            explicit_p = history_store.state_path(self.root / "custom_state")
            self.assertEqual(explicit_p, history_store.policy_path(self.root / "custom_state"))

    def test_fixture_all_ten_redaction_vectors(self) -> None:
        fixture = json.loads(STATE_ATTACKS_FIXTURE.read_text(encoding="utf-8"))
        self.assertEqual(fixture["schema_version"], "2.0")
        vectors = fixture["redaction_vectors"]
        self.assertEqual(len(vectors), 10)
        rc, init_res, _ = self.run_cli(["init", "--device", "labbox"])
        self.assertEqual(rc, 0)
        self.assertEqual(init_res["cloud_sync_status"], "unconfigured")
        proj_dir = self.root / "cfd_redaction_check"
        proj_dir.mkdir(parents=True, exist_ok=True)
        for idx, vec in enumerate(vectors):
            vid = vec["id"]
            raw_in = vec["input"]
            with self.subTest(vector_id=vid, category=vec["category"]):
                redacted = history_store.redact(raw_in)
                if not vec["should_redact"]:
                    self.assertEqual(redacted, vec["expected_exact_output"])
                else:
                    self.assertNotEqual(redacted, raw_in)
                    for keep in vec.get("must_preserve_substrings", ()):
                        self.assertIn(keep, redacted, f"{vid} 误伤了应保留文本: {keep}")
                    for forbid in vec.get("forbidden_substrings", ()):
                        self.assertNotIn(forbid, redacted, f"{vid} 泄露了敏感子串: {forbid}")
                    if "forbidden_trailing_suffix" in vec:
                        self.assertFalse(redacted.endswith(vec["forbidden_trailing_suffix"]), f"{vid} 残留了禁止后缀: {redacted}")
                # 同步验证端到端 on-stop 采集归档与 SQLite FTS5 落库后的正文脱敏一致性
                sid = f"sid-vec-{idx:02d}"
                tfile = self.write_codex_jsonl(f"rollout-2026-04-11T10-00-{idx:02d}-{sid}.jsonl", sid, proj_dir,
                                              [("user", raw_in, f"2026-04-11T10:00:{idx:02d}Z")])
                argv = self.build_stop_cli_args(client="codex", session_id=sid, cwd=str(proj_dir), transcript_path=str(tfile))
                stop_rc, stop_res, _ = self.run_cli(argv)
                self.assertEqual(stop_rc, 0)
                self.assertTrue(stop_res["local_capture_ok"])
                self.assertTrue(stop_res["local_index_ok"])
        # 扫描落库后的全部归档与 SQLite 数据库文件，确认全部 8 条攻击向量的禁止词零残留、2 条科学术语完整可搜
        index_db = self.state_dir / "index" / "history.db"
        with contextlib.closing(sqlite3.connect(index_db.as_uri() + "?mode=ro", uri=True)) as con:
            bodies = dict(con.execute("SELECT path,body FROM docs"))
            self.assertEqual(len(bodies), len(vectors))
            self.assertEqual(bodies, dict(con.execute("SELECT d.path,w.body FROM docs d JOIN words w ON w.rowid=d.rowid")))
        archive = self.state_dir / "archive"
        self.assertEqual(bodies, {p.relative_to(archive).as_posix(): p.read_text("utf8") for p in _files(archive)})
        by_key = {Path(path).stem.rsplit("-", 1)[-1]: body for path, body in bodies.items()}
        for idx, vec in enumerate(vectors):
            with self.subTest(persisted=vec["id"]):
                body = by_key[history_store.digest("session", "codex", f"sid-vec-{idx:02d}", "")]
                self.assertEqual([t["text"] for t in history_store._parse_session_turns(body)], [history_store.redact(vec["input"])])
                if "forbidden_trailing_suffix" in vec:
                    self.assertNotIn(vec["forbidden_trailing_suffix"], body)
        all_bodies = "\n".join(bodies.values())
        for vec in vectors:
            if vec["should_redact"]:
                for forbid in vec.get("forbidden_substrings", ()):
                    if forbid != "==":
                        self.assertNotIn(forbid, all_bodies)
            else:
                self.assertIn(vec["expected_exact_output"], all_bodies)
        s_rc, s_res, _ = self.run_cli(["search", "Runge-Kutta-4"])
        self.assertEqual(s_rc, 0)
        self.assertEqual(s_res["count"], 1)
        s_rc2, s_res2, _ = self.run_cli(["search", "k-omega-SST"])
        self.assertEqual(s_rc2, 0)
        self.assertEqual(s_res2["count"], 1)

    def test_runtime_constructed_gitlab_token_redacted_without_static_push_literal(self) -> None:
        raw_fixture_text = STATE_ATTACKS_FIXTURE.read_text(encoding="utf-8")
        gl_prefix = "gl" + "pat-"
        self.assertNotIn(gl_prefix, raw_fixture_text, "静态 JSON 夹具中不得硬编码触发 GitHub Push Protection (GH013) 的字面量")
        dyn_gl_tok = gl_prefix + "xYz1234567890" + "AbCdEfG"
        dyn_hf_tok = ("h" + "f_") + ("AbCd1234" * 3)
        dyn_xox_tok = ("xox" + "b-") + "1234567890-abcdefghij"
        dyn_ya_tok = ("ya" + "29.") + "SyntheticOAuthToken_987654"
        for tok in (dyn_gl_tok, dyn_hf_tok, dyn_xox_tok, dyn_ya_tok):
            self.assertIsNotNone(history_store._TOKEN_SECRET_RE.search(tok), tok)
            cjk_in = f"集群凭证{tok}切勿外传"
            cjk_out = history_store.redact(cjk_in)
            self.assertIn("集群凭证", cjk_out)
            self.assertIn("切勿外传", cjk_out)
            self.assertNotIn(tok, cjk_out)
            self.assertNotIn(tok[-8:], cjk_out)
        dotenv_in = f"# .env.local\nCLUSTER_TOKEN={dyn_gl_tok}\n"
        dotenv_out = history_store.redact(dotenv_in)
        self.assertNotIn(dyn_gl_tok, dotenv_out)
        self.assertNotIn("xYz1234567890", dotenv_out)

    def test_fixture_scenario_1_excluded_zero_content_retention(self) -> None:
        fixture = json.loads(STATE_ATTACKS_FIXTURE.read_text(encoding="utf-8"))
        scenario = next(s for s in fixture["state_machine_scenarios"] if s["id"] == "excluded_zero_content_retention")
        expected = scenario["expected"]
        forbidden_secret = expected["forbidden_persisted_substring_in_all_files"]
        rc, _, _ = self.run_cli(["init", "--device", "secnode"])
        self.assertEqual(rc, 0)
        # 将 fixture 中的 exclude_globs 原样写入配置
        cfg_path = self.state_dir / "config.json"
        cfg_data = json.loads(cfg_path.read_text(encoding="utf-8"))
        cfg_data["exclude_globs"] = list(scenario["config"]["exclude_globs"])
        cfg_path.write_text(json.dumps(cfg_data, ensure_ascii=False), encoding="utf-8")
        # 构造一个历史遗留于 pending/ 的敏感暂存包（验证命中排除规则时立即物理清除 pending/ 残留）
        stale_pending = self.state_dir / "pending" / "sess-excl-9981.json"
        stale_pending.parent.mkdir(parents=True, exist_ok=True)
        stale_pending.write_text(json.dumps(scenario["incoming_session"], ensure_ascii=False), encoding="utf-8")
        # 将 incoming_session 原样写入客户端会话目录，依次经 on-stop 与 sync 实测
        incoming = scenario["incoming_session"]
        src_file = self.codex_dir / "sessions" / f"{incoming['session_id']}.json"
        src_file.write_text(json.dumps(incoming, ensure_ascii=False), encoding="utf-8")
        stop_argv = self.build_stop_cli_args(client="codex", session_id=incoming["session_id"],
                                             cwd=incoming["workspace_path"], transcript_path=str(src_file))
        rc_stop, stop_res, _ = self.run_cli(stop_argv)
        self.assertEqual(rc_stop, 0)
        self.assertEqual(stop_res["is_excluded"], expected["is_excluded"])
        self.assertEqual(stop_res["local_capture_ok"], expected["local_capture_ok"])
        self.assertEqual(stop_res["status"], "ok")
        self.assertNotIn("pending_excluded", stop_res["issues"])
        rc_sync, sync_res, _ = self.run_cli(["sync"])
        self.assertEqual(rc_sync, 0)
        self.assertEqual(sync_res["local_capture_ok"], expected["local_capture_ok"])
        self.assertEqual(sync_res["status"], "ok")
        self.assertNotIn("pending_excluded", sync_res["issues"])
        # 逐项核验 audited_state_files 与零正文残留契约
        for rel_audit in expected["audited_state_files"]:
            audit_target = self.state_dir / rel_audit.rstrip("/")
            self.assertTrue(audit_target.exists(), f"缺少受审状态路径: {rel_audit}")
        pending_files = list(_files(self.state_dir / "pending"))
        archive_files = list(_files(self.state_dir / "archive"))
        self.assertEqual(len(pending_files), expected["pending_file_count"])
        self.assertEqual(len(archive_files), expected["archive_file_count"])
        with contextlib.closing(sqlite3.connect((self.state_dir / "index" / "history.db").as_uri() + "?mode=ro", uri=True)) as con:
            doc_cnt = con.execute("SELECT COUNT(*) FROM docs").fetchone()[0]
        self.assertEqual(doc_cnt, expected["indexed_doc_count"])
        # 校验 state/excluded_seen.json 仅含 4 个非内容统计字段且具备 7 天 TTL 自动过期清理
        excl_json = json.loads((self.state_dir / "state" / "excluded_seen.json").read_text(encoding="utf-8"))
        entries = excl_json.get("entries", {})
        self.assertGreaterEqual(len(entries), 1)
        allowed_fields = {"path_sha256", "size", "mtime_ns", "expires_at"}
        for entry in entries.values():
            self.assertEqual(set(entry.keys()), allowed_fields)
        future_8d = dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=8)
        self.assertEqual(history_store.load_excluded_seen(self.state_dir, now_dt=future_8d), {})
        # 全状态目录原始字节级扫描（含 SQLite 二进制页与全部 JSON 状态文件），严禁出现半个字节的机密正文
        forbidden_bytes = forbidden_secret.encode("utf-8")
        scanned_files = 0
        for fpath in _files(self.state_dir):
            scanned_files += 1
            raw = fpath.read_bytes()
            self.assertNotIn(forbidden_bytes, raw, f"机密排除正文泄漏至状态文件: {fpath.relative_to(self.state_dir).as_posix()}")
        self.assertGreaterEqual(scanned_files, 3)

    def test_fixture_scenario_2_sqlite_busy_honest_false_watermark(self) -> None:
        fixture = json.loads(STATE_ATTACKS_FIXTURE.read_text(encoding="utf-8"))
        scenario = next(s for s in fixture["state_machine_scenarios"] if s["id"] == "sqlite_busy_honest_false_watermark")
        init_st = scenario["initial_state"]
        step1, step2 = scenario["transitions"]
        rc, _, _ = self.run_cli(["init", "--device", "wmnode"])
        self.assertEqual(rc, 0)
        cfg = history_core._config(self.state_dir)
        assert cfg is not None
        # 构造初始状态 capture_gen=3, index_gen=3, dirty_doc_ids=[]
        history_store.save_watermarks(self.state_dir, init_st["capture_gen"], init_st["index_gen"], list(init_st["dirty_doc_ids"]))
        st0 = history_store.status(self.state_dir, cfg)
        self.assertEqual(st0["local_capture_ok"], init_st["local_capture_ok"])
        self.assertEqual(st0["local_index_ok"], init_st["local_index_ok"])
        self.assertEqual(st0["watermarks"]["capture_gen"], 3)
        self.assertEqual(st0["watermarks"]["index_gen"], 3)
        # Step 1: 采集成功写入本机 archive/，但单文档 SQLite UPSERT 遭遇 SQLITE_BUSY
        doc_id = step1["doc_id"]
        doc_item = {"kind": "独立对话", "project": "unassigned", "device": cfg["device"], "side": cfg["side"],
                    "client": "codex", "stamp": "2026-04-12T09:00:00+00:00", "month": "2026-04", "key": doc_id}
        doc_body = (
            f"# codex 会话 {doc_id}\n\n项目 `unassigned`　设备 `{cfg['device']}`　环境 `{cfg['side']}`\n\n"
            "## 2026-04-12T09:00:00+00:00　用户\n\n验证 SQLITE_BUSY 代数水位翻转\n"
        )
        busy_err = sqlite3.OperationalError("database is locked")
        busy_err.sqlite_errorcode = sqlite3.SQLITE_BUSY
        with mock.patch.object(history_store, "upsert_index_single_or_batch", side_effect=busy_err):
            res1 = history_store.record_capture_and_upsert(self.state_dir, cfg, doc_id, doc_item, doc_body)
        exp1 = step1["expected_state"]
        self.assertEqual(res1["capture_gen"], exp1["capture_gen"])
        self.assertEqual(res1["index_gen"], exp1["index_gen"])
        self.assertEqual(res1["dirty_doc_ids"], exp1["dirty_doc_ids"])
        self.assertEqual(res1["local_capture_ok"], exp1["local_capture_ok"])
        self.assertEqual(res1["local_index_ok"], exp1["local_index_ok"])
        self.assertTrue((self.state_dir / "archive" / doc_id).is_file())
        st1 = history_store.status(self.state_dir, cfg)
        self.assertEqual(st1["local_capture_ok"], exp1["local_capture_ok"])
        self.assertEqual(st1["local_index_ok"], exp1["local_index_ok"])
        self.assertEqual(st1["watermarks"], {
            "capture_gen": exp1["capture_gen"],
            "index_gen": exp1["index_gen"],
            "dirty_doc_ids": exp1["dirty_doc_ids"],
        })
        # Step 2: 锁释放后重放排空 dirty_doc_ids，index_gen 追平 capture_gen，local_index_ok 恢复为 True
        self.assertFalse(history_store.is_local_index_ok({"capture_gen": 4, "index_gen": 4, "dirty_doc_ids": [doc_id]}))
        res2 = history_store.drain_dirty_index_docs(self.state_dir, cfg)
        exp2 = step2["expected_state"]
        self.assertEqual(res2["capture_gen"], exp2["capture_gen"])
        self.assertEqual(res2["index_gen"], exp2["index_gen"])
        self.assertEqual(res2["dirty_doc_ids"], exp2["dirty_doc_ids"])
        self.assertEqual(res2["local_capture_ok"], exp2["local_capture_ok"])
        self.assertEqual(res2["local_index_ok"], exp2["local_index_ok"])
        st2 = history_store.status(self.state_dir, cfg)
        self.assertTrue(st2["local_capture_ok"])
        self.assertTrue(st2["local_index_ok"])
        self.assertEqual(st2["status"], "ok")
        with contextlib.closing(sqlite3.connect((self.state_dir / "index" / "history.db").as_uri() + "?mode=ro", uri=True)) as con:
            row = con.execute("SELECT body FROM docs WHERE path=?", (doc_id,)).fetchone()
        self.assertIsNotNone(row)
        self.assertIn("验证 SQLITE_BUSY 代数水位翻转", row[0])

class TestThreePlaneOnStopAndCloudStates(HistorySandboxTestCase):
    """连续 3 轮 on-stop 即时单文档 UPSERT、L0 build_on_stop_argv 兼容与三平面正交云同步状态测试。"""

    def test_three_consecutive_on_stop_rounds_and_busy_recovery_end_to_end(self) -> None:
        proj_dir = self.root / "rotor_aero_case"
        proj_dir.mkdir(parents=True, exist_ok=True)
        rc, init_res, _ = self.run_cli(["init", "--dest", str(self.cloud_dir), "--device", "workstation", "--project", f"rotor={proj_dir}"])
        self.assertEqual(rc, 0)
        self.assertTrue(init_res["local_capture_ok"])
        self.assertTrue(init_res["local_index_ok"])
        self.assertEqual(init_res["cloud_sync_status"], "ok")
        # 校验 core.ON_STOP_CLI_ARGS 与 core.build_on_stop_argv 参数契约（含空 --cwd= 与前导短横线 session_id）
        self.assertEqual(core.ON_STOP_CLI_ARGS, ("on-stop", "--client", "--session-id", "--cwd", "--transcript-path"))
        sid = "-round-session-01"
        tpath = self.codex_dir / "sessions" / "rollout-2026-04-15T10-00-00-round01.jsonl"
        turns: list[tuple[str, str, str]] = []
        for round_no in (1, 2, 3):
            token = f"ROUND_MARKER_OMEGA_{round_no}"
            turns.append(("user", f"第 {round_no} 轮激波捕捉网格加密判据 {token}", f"2026-04-15T10:0{round_no}:00Z"))
            turns.append(("assistant", f"已完成第 {round_no} 轮通量分裂残差核对", f"2026-04-15T10:0{round_no}:10Z"))
            self.write_codex_jsonl(tpath.name, sid, proj_dir, turns)
            argv = self.build_stop_cli_args(client="codex", session_id=sid, cwd="" if round_no == 2 else str(proj_dir), transcript_path=str(tpath))
            rc_stop, stop_res, _ = self.run_cli(argv)
            self.assertEqual(rc_stop, 0)
            self.assertTrue(stop_res["local_capture_ok"])
            self.assertTrue(stop_res["local_index_ok"])
            self.assertEqual(stop_res["cloud_sync_status"], "ok")
            self.assertEqual(stop_res["watermarks"]["capture_gen"], round_no)
            self.assertEqual(stop_res["watermarks"]["index_gen"], round_no)
            self.assertEqual(stop_res["watermarks"]["dirty_doc_ids"], [])
            # 无需额外执行 sync 或 reindex，on-stop 结束后立即在 SQLite FTS5 search 与 since 中可见
            rc_s, s_res, _ = self.run_cli(["search", token])
            self.assertEqual(rc_s, 0)
            self.assertEqual(s_res["count"], 1)
        # 第 4 轮注入 SQLITE_BUSY：验证 on-stop 如实把 local_index_ok 翻转为 False，随后 sync 自动排空恢复为 True
        turns.append(("user", "第 4 轮时间步长 CFL=0.8 稳定性复核 ROUND_MARKER_OMEGA_4", "2026-04-15T10:04:00Z"))
        self.write_codex_jsonl(tpath.name, sid, proj_dir, turns)
        busy_err = sqlite3.OperationalError("database is locked")
        busy_err.sqlite_errorcode = sqlite3.SQLITE_BUSY
        with mock.patch.object(history_store, "upsert_index_single_or_batch", side_effect=busy_err):
            rc_b, busy_res, _ = self.run_cli(
                self.build_stop_cli_args(client="codex", session_id=sid, cwd=str(proj_dir), transcript_path=str(tpath))
            )
        self.assertEqual(rc_b, 0)
        self.assertTrue(busy_res["local_capture_ok"])
        self.assertFalse(busy_res["local_index_ok"])
        self.assertEqual(busy_res["status"], "partial")
        self.assertEqual(busy_res["watermarks"]["capture_gen"], 4)
        self.assertEqual(busy_res["watermarks"]["index_gen"], 3)
        self.assertEqual(len(busy_res["watermarks"]["dirty_doc_ids"]), 1)
        rc_st, st_mid, _ = self.run_cli(["status"])
        self.assertEqual(rc_st, 0)
        self.assertTrue(st_mid["local_capture_ok"])
        self.assertFalse(st_mid["local_index_ok"])
        rc_rec, rec_res, _ = self.run_cli(["sync"])
        self.assertEqual(rc_rec, 0)
        self.assertTrue(rec_res["local_capture_ok"])
        self.assertTrue(rec_res["local_index_ok"])
        self.assertEqual(rec_res["watermarks"]["capture_gen"], 4)
        self.assertEqual(rec_res["watermarks"]["index_gen"], 4)
        self.assertEqual(rec_res["watermarks"]["dirty_doc_ids"], [])
        rc_s4, s4_res, _ = self.run_cli(["search", "ROUND_MARKER_OMEGA_4"])
        self.assertEqual(rc_s4, 0)
        self.assertEqual(s4_res["count"], 1)
        cfg = history_core._config(self.state_dir)
        for force in (False, True):
            with self.subTest(force=force):
                token = f"LOCAL_PENDING_{int(force)}"
                updated_turns = [*turns, ("user", token, f"2026-04-15T10:0{5 + int(force)}:00Z")]
                self.write_codex_jsonl(tpath.name, sid, proj_dir, updated_turns)
                with mock.patch.object(history_store, "check_destination", return_value=False), mock.patch.object(
                        history_store, "upsert_index_single_or_batch", side_effect=busy_err):
                    self.assertTrue(self.run_cli(argv)[1]["watermarks"]["dirty_doc_ids"])
                issues = []
                history_query.reindex(self.state_dir, cfg, issues, force=force)
                self.assertEqual(issues, [])
                self.assertEqual(self.run_cli(["search", token])[1]["count"], 1)

    def test_orthogonal_cloud_sync_planes_offline_and_error(self) -> None:
        proj_dir = self.root / "turbine_stage"
        proj_dir.mkdir(parents=True, exist_ok=True)
        rc, _, _ = self.run_cli(["init", "--dest", str(self.cloud_dir), "--device", "nodea"])
        self.assertEqual(rc, 0)
        # 模拟云盘离线：本机采集与本机 FTS5 索引依然 100% 为 True，cloud_sync_status 为 "pending"
        offline_backup = self.root / "cloud_unmounted_bak"
        self.cloud_dir.rename(offline_backup)
        tpath = self.write_codex_jsonl("rollout-2026-04-16T08-00-00-off1.jsonl", "sid-offline-01", proj_dir,
            [("user", "云盘离线期间的叶栅通道总压损失算例 OFFLINE_LOCAL_INDEX_OK", "2026-04-16T08:00:00Z")])
        rc_stop, stop_res, _ = self.run_cli(self.build_stop_cli_args(
            client="codex", session_id="sid-offline-01", cwd=str(proj_dir), transcript_path=str(tpath)))
        self.assertEqual(rc_stop, 0)
        self.assertTrue(stop_res["local_capture_ok"])
        self.assertTrue(stop_res["local_index_ok"])
        self.assertEqual(stop_res["cloud_sync_status"], "pending")
        self.assertGreaterEqual(stop_res["pending"], 1)
        # 离线状态下本机全文检索与时间窗口盘点均立即可用
        rc_q, q_res, _ = self.run_cli(["search", "OFFLINE_LOCAL_INDEX_OK"])
        self.assertEqual(rc_q, 0)
        self.assertEqual(q_res["count"], 1)
        # 云盘恢复挂载并执行 sync：暂存队列清空，cloud_sync_status 恢复 "ok"
        offline_backup.rename(self.cloud_dir)
        rc_sync, sync_res, _ = self.run_cli(["sync"])
        self.assertEqual(rc_sync, 0)
        self.assertTrue(sync_res["local_capture_ok"])
        self.assertTrue(sync_res["local_index_ok"])
        self.assertEqual(sync_res["cloud_sync_status"], "ok")
        self.assertEqual(sync_res["pending"], 0)
        # 在云盘放入损坏的对端设备清单：本机索引与采集仍为 True，cloud_sync_status 如实报告 "error"
        peer_manifest = self.cloud_dir / history_store.LIBRARY / "同步状态" / "corruptpeer-linux.json"
        peer_manifest.parent.mkdir(parents=True, exist_ok=True)
        peer_manifest.write_text("{corrupt-json", encoding="utf-8")
        rc_err, err_st, _ = self.run_cli(["status"])
        self.assertEqual(rc_err, 0)
        self.assertTrue(err_st["local_capture_ok"])
        self.assertTrue(err_st["local_index_ok"])
        self.assertEqual(err_st["cloud_sync_status"], "error")

class TestSinceNewestFirstAndCursorPagination(HistorySandboxTestCase):
    """未预先登记课题的 since --cwd 规范化前缀匹配、最新优先降序与 --cursor 确定性翻页测试。"""

    def test_unregistered_project_since_cwd_newest_first_cursor_pagination(self) -> None:
        # 初始化时不登记任何 --project，直接测试未登记新课题目录及其子目录的 --cwd 前缀检索
        rc, _, _ = self.run_cli(["init", "--device", "pagelab", "-- state-dir".replace("-- ", "--"), str(self.state_dir)])
        self.assertEqual(rc, 0)
        unreg_root = self.root / "unregistered_hypersonic_nozzle"
        unreg_sub = unreg_root / "chem_noneq_subcase"
        other_root = self.root / "unrelated_structural_fem"
        unreg_sub.mkdir(parents=True, exist_ok=True)
        other_root.mkdir(parents=True, exist_ok=True)
        # 写入 5 条归属未登记课题（含子目录）的会话 T1..T5 与 1 条其他课题会话
        for idx in range(1, 6):
            target_cwd = unreg_sub if idx % 2 == 0 else unreg_root
            sid = f"sid-unreg-{idx:02d}"
            stamp = f"2026-05-0{idx}T12:00:00Z"
            tfile = self.write_codex_jsonl(f"rollout-2026-05-0{idx}T12-00-00-{sid}.jsonl", sid, target_cwd,
                [("user", f"未登记喷管课题第 {idx} 阶段化学非平衡收敛记录 SESSION_TAG_{idx}", stamp)])
            rc_s, _, _ = self.run_cli(self.build_stop_cli_args(client="codex", session_id=sid, cwd=str(target_cwd), transcript_path=str(tfile)))
            self.assertEqual(rc_s, 0)
        other_file = self.write_codex_jsonl("rollout-2026-05-06T12-00-00-other.jsonl", "sid-other-99", other_root,
            [("user", "无关结构有限元算例 OTHER_TOPIC_99", "2026-05-06T12:00:00Z")])
        rc_other, _, _ = self.run_cli(self.build_stop_cli_args(
            client="codex", session_id="sid-other-99", cwd=str(other_root), transcript_path=str(other_file)))
        self.assertEqual(rc_other, 0)
        self.assertEqual(self.run_cli(["search", "OTHER_TOPIC_99"])[1]["count"], 1)
        # 使用 limit=2 + --cursor 连续翻页，核验零 cwd_unmatched、最新会话优先（T5->T4->T3->T2->T1）及完整遍历
        collected_times, collected_excerpts = [], []
        cursor, pages = None, 0
        while True:
            argv = ["since", "--after", "2026-05-01", "--cwd", str(unreg_root), "--limit", "2", "--with-user-turns"]
            if cursor is not None:
                argv.extend(["--cursor", cursor])
            rc_p, page, _ = self.run_cli(argv)
            self.assertEqual(rc_p, 0)
            self.assertEqual(page["status"], "ok")
            self.assertEqual(page["total_matched"], 5)
            pages += 1
            for item in page["items"]:
                collected_times.append(item["time"])
                collected_excerpts.append(item["user_turns"][0]["excerpt"])
            cursor = page["next_cursor"]
            if cursor is None:
                self.assertFalse(page["truncated"])
                self.assertEqual(page["omitted_sessions"], 0)
                break
            self.assertTrue(page["truncated"])
        self.assertEqual(pages, 3)
        self.assertEqual(len(collected_times), 5)
        self.assertEqual(collected_times, sorted(collected_times, reverse=True))
        self.assertEqual(
            [any(f"SESSION_TAG_{i}" in ex for ex in [collected_excerpts[pos]]) for pos, i in enumerate((5, 4, 3, 2, 1))],
            [True, True, True, True, True],
        )
        # 跨侧路径（Windows 盘符 <-> WSL /mnt/<drive>）前缀同样零阻断匹配同一未登记课题
        win_root = core.strip_win_extended_drive(unreg_root)
        if os.name == "nt" and len(win_root.drive) == 2 and win_root.drive[1] == ":":
            wsl_cwd = f"/mnt/{win_root.drive[0].lower()}/{win_root.relative_to(win_root.anchor).as_posix()}"
            rc_x, x_res, _ = self.run_cli(["since", "--after", "2026-05-01", "--cwd", wsl_cwd])
            self.assertEqual(rc_x, 0)
            self.assertEqual(x_res["count"], 5)
        # 预算防饿死验证：收紧总摘录预算时，最新会话 T5 优先获得完整摘录并生成指向后续旧会话的 next_cursor
        with mock.patch.object(history_store, "SINCE_TOTAL_EXCERPT_BUDGET", 45):
            rc_b, b_page1, _ = self.run_cli(["since", "--after", "2026-05-01", "--cwd", str(unreg_root), "--with-user-turns"])
            self.assertEqual(rc_b, 0)
            self.assertEqual(b_page1["count"], 1)
            self.assertIn("SESSION_TAG_5", b_page1["items"][0]["user_turns"][0]["excerpt"])
            self.assertIsNotNone(b_page1["next_cursor"])
            self.assertEqual(b_page1["omitted_sessions"], 4)
        # 篡改或跨过滤条件复用游标必须返回退出码 2
        rc_bad, bad_res, _ = self.run_cli(["since", "--after", "2026-05-01", "--cwd", str(unreg_root), "--cursor", "invalid_opaque_token_@@@"])
        self.assertEqual(rc_bad, 2)
        self.assertEqual(bad_res["status"], "error")

class TestStatCacheScheduleXmlAndMultiClient(HistorySandboxTestCase):
    """源文件正负双向 stat 缓存、无 24h 退避死锁、Windows Task XML 生成与多端压缩/数据库采集测试。"""

    def test_negative_stat_cache_and_zero_24h_backoff_deadlock(self) -> None:
        non_vhdx_side = "win" if os.name == "nt" else "linux"
        with mock.patch.object(cae_history, "_detect_side", return_value=non_vhdx_side):
            rc, _, _ = self.run_cli(["init", "--device", "statbox"])
            self.assertEqual(rc, 0)
            proj_dir = self.root / "les_combustor"
            proj_dir.mkdir(parents=True, exist_ok=True)
            bad_log = self.codex_dir / "sessions" / "rollout-2026-06-01T00-00-00-corrupt.jsonl"
            bad_log.write_text("{not-json-at-all\n", encoding="utf-8")
            self.write_codex_jsonl("rollout-2026-06-01T01-00-00-good.jsonl", "sid-good-les", proj_dir,
                [("user", "大涡模拟火焰面收敛历史 LES_GOOD_SESSION", "2026-06-01T01:00:00Z")])
            # 首次同步解析并登记损坏源文件的负向 stat 缓存，同时不影响健康会话入库
            rc1, res1, _ = self.run_cli(["sync"])
            self.assertEqual(rc1, 0)
            self.assertTrue(res1["local_capture_ok"])
            self.assertTrue(res1["local_index_ok"])
            stat_cache = history_store.load_source_stat_cache(self.state_dir)
            bad_sha = history_store.source_path_sha256(bad_log)
            self.assertEqual(stat_cache[bad_sha]["kind"], "negative")
            # 损坏文件未发生变化时，第二次同步命中负缓存直接跳过，不重复解析计错，顶层状态为 ok
            rc2, res2, _ = self.run_cli(["sync"])
            self.assertEqual(rc2, 0)
            self.assertEqual(res2["status"], "ok")
            self.assertEqual(res2["issues"], {})
            # 定时同步验证：部分问题或离线后绝不写入 24h 退避锁（next_allowed_at 保持 None，下一轮立即可跑）
            bad_log2 = self.codex_dir / "sessions" / "rollout-2026-06-01T02-00-00-corrupt2.jsonl"
            bad_log2.write_text("<<<broken-line>>>\n", encoding="utf-8")
            rc_sched1, sched_res1, _ = self.run_cli(["sync", "--scheduled", "--interval-minutes", "60"])
            self.assertEqual(rc_sched1, 0)
            self.assertEqual(sched_res1["status"], "partial")
            self.assertNotIn("host_disk_unknown", sched_res1["issues"])
            self.assertIn("malformed_record", sched_res1["issues"])
            sched_state = json.loads((self.state_dir / "scheduler_state.json").read_text(encoding="utf-8"))
            self.assertIsNone(sched_state["next_allowed_at"])
            # 紧接着再次触发定时补扫：既不被 schedule_backoff 锁死，且坏文件已被负缓存吸收，直接返回 ok
            rc_sched2, sched_res2, _ = self.run_cli(["sync", "--scheduled", "--interval-minutes", "60"])
            self.assertEqual(rc_sched2, 0)
            self.assertEqual(sched_res2["status"], "ok")
            self.assertEqual(sched_res2["issues"], {})
            # 当损坏日志文件被修复更新（size/mtime_ns 改变）后，双向缓存自动失效并立即采集入库
            self.write_codex_jsonl(bad_log.name, "sid-repaired-les", proj_dir, [("user", "修复后的燃烧室压力脉动频谱 REPAIRED_LOG_OK", "2026-06-01T03:00:00Z")])
            rc3, res3, _ = self.run_cli(["sync"])
            self.assertEqual(rc3, 0)
            self.assertEqual(res3["status"], "ok")
            rc_q, q_res, _ = self.run_cli(["search", "REPAIRED_LOG_OK"])
            self.assertEqual(rc_q, 0)
            self.assertEqual(q_res["count"], 1)

    def test_windows_task_xml_generation_and_mocked_registration(self) -> None:
        exe_str = r"C:\Program Files\Python314\python.exe"
        script_path = Path(r"D:\Data\科研 配置\skills\cae-history\scripts\cae_history.py")
        args_str = subprocess.list2cmdline(["-B", "-X", "utf8", str(script_path), "sync", "--scheduled", "--interval-minutes", "180"])
        xml_interval = history_schedule.build_windows_task_xml(exe_str, args_str,
            {"interval_minutes": 180, "daily": None}, user_id="S-1-5-21-100-200-300-1001")
        root_iv = ET.fromstring(xml_interval)
        ns = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}
        self.assertEqual(root_iv.findtext(".//t:Exec/t:Command", namespaces=ns), exe_str)
        self.assertIn("cae_history.py", root_iv.findtext(".//t:Exec/t:Arguments", namespaces=ns) or "")
        self.assertEqual(root_iv.findtext(".//t:Triggers/t:TimeTrigger/t:Repetition/t:Interval", namespaces=ns), "PT3H")
        self.assertEqual(root_iv.findtext(".//t:Principals/t:Principal/t:LogonType", namespaces=ns), "InteractiveToken")
        self.assertEqual(root_iv.findtext(".//t:Principals/t:Principal/t:RunLevel", namespaces=ns), "LeastPrivilege")
        parsed_iv, active_iv = history_schedule._windows_timing_with_state(root_iv)
        self.assertEqual(parsed_iv, {"interval_minutes": 180, "daily": None})
        self.assertTrue(active_iv)
        args_daily = subprocess.list2cmdline(["-B", "-X", "utf8", str(script_path), "sync", "--scheduled", "--daily", "03:30"])
        xml_daily = history_schedule.build_windows_task_xml(exe_str, args_daily, {"interval_minutes": None, "daily": "03:30"})
        root_day = ET.fromstring(xml_daily)
        parsed_day, active_day = history_schedule._windows_timing_with_state(root_day)
        self.assertEqual(parsed_day, {"interval_minutes": None, "daily": "03:30"})
        self.assertTrue(active_day)
        xml_target = self.state_dir / "cae-history-sync.xml"
        cmd = history_schedule.build_windows_create_command(r"C:\Windows\System32\schtasks.exe", "CAEHistorySync-demo", xml_target)
        self.assertEqual(cmd, [r"C:\Windows\System32\schtasks.exe", "/Create", "/XML", str(xml_target), "/TN", "CAEHistorySync-demo", "/F"])
        self.assertNotIn("/TR", cmd)
        # 全程 mock _invoke，严禁向真实宿主机注册计划任务，验证 install 写出 UTF-16 XML 并以 /XML 调用
        recorded_cmds: list[list[str]] = []
        captured_xml_texts: list[str] = []
        def _fake_invoke(argv: list[str]) -> str:
            recorded_cmds.append(list(argv))
            if "/Create" in argv:
                xml_idx = argv.index("/XML") + 1
                xml_file = Path(argv[xml_idx])
                self.assertTrue(xml_file.is_file())
                captured_xml_texts.append(xml_file.read_text(encoding="utf-16"))
                return "SUCCESS"
            if "/Query" in argv:
                if not captured_xml_texts:
                    raise subprocess.CalledProcessError(0x80070002, argv)
                return captured_xml_texts[-1]
            return ""
        real_script = REPO_ROOT / "runtime" / "history" / "cae_history.py"
        out_buf = io.StringIO()
        with (
            mock.patch.object(history_schedule, "_invoke", side_effect=_fake_invoke),
            mock.patch.object(history_schedule, "_query_windows_user_sid", return_value="S-1-5-21-100-200-300-1001"),
            mock.patch.object(history_schedule, "_windows_account", return_value=None),
            redirect_stdout(out_buf),
        ):
            res_win = history_schedule._windows("install", real_script, False, {"interval_minutes": 120, "daily": None})
        self.assertEqual(res_win["state"], "registered")
        self.assertTrue(res_win["scheduled_entry"])
        self.assertEqual(res_win["interval_minutes"], 120)
        self.assertEqual(len(captured_xml_texts), 1)
        self.assertIn("PT2H", captured_xml_texts[0])
        create_calls = [c for c in recorded_cmds if "/Create" in c]
        self.assertEqual(len(create_calls), 1)
        self.assertIn("/XML", create_calls[0])
        self.assertNotIn("/TR", create_calls[0])
        for failure in (subprocess.TimeoutExpired("create", 1), KeyboardInterrupt()):
            with self.subTest(failure=type(failure)), mock.patch.object(history_schedule, "_windows_account"), mock.patch.object(
                    history_schedule, "_query_windows_user_sid", return_value="S-1-5-21-100-200-300-1001"):
                previous = captured_xml_texts[-1]
                def interrupted(argv):
                    result = _fake_invoke(argv)
                    if "/Create" in argv and captured_xml_texts[-1] != previous:
                        raise failure
                    return result
                with mock.patch.object(history_schedule, "_invoke", side_effect=interrupted), self.assertRaises(type(failure)):
                    history_schedule._windows("install", real_script, False, history_schedule._timing(20))
                self.assertEqual(captured_xml_texts[-1], previous)
        self.assertNotIn("/F", create_calls[0])

    def test_zstd_opencode_sqlite_and_flat_isolated_deployment(self) -> None:
        rc, _, _ = self.run_cli(["init", "--device", "multibox"])
        self.assertEqual(rc, 0)
        proj_dir = self.root / "multiclient_fvm"
        proj_dir.mkdir(parents=True, exist_ok=True)
        # 1. Python 3.14 标准库 compression.zstd 压缩的 Codex 转录流式解压与采集
        self.write_codex_jsonl("rollout-2026-06-10T09-00-00-zstdsess.jsonl.zst", "sid-zstd-001", proj_dir,
            [("user", "压缩转录测试：高阶有限体积重构 ZSTD_STREAM_TOKEN", "2026-06-10T09:00:00Z")], compress_zst=True)
        # 2. OpenCode v2.6.5 SQLite 会话库经 L0 只读快照采集（过滤思考/隐藏分块）
        oc_db = self.opencode_dir / "opencode.db"
        with contextlib.closing(sqlite3.connect(oc_db)) as con:
            con.execute("CREATE TABLE session_v2 (id TEXT PRIMARY KEY, project_id TEXT, parent_id TEXT, "
                        "directory TEXT, time_created INTEGER, time_updated INTEGER, time_archived INTEGER)")
            con.execute("CREATE TABLE session_message (id TEXT PRIMARY KEY, session_id TEXT, role TEXT, "
                        "seq INTEGER, synthetic INTEGER, ignored INTEGER, hidden INTEGER, time_created INTEGER, data TEXT)")
            con.execute("CREATE TABLE session_part (id TEXT PRIMARY KEY, message_id TEXT, session_id TEXT, "
                        "ordinal INTEGER, type TEXT, synthetic INTEGER, ignored INTEGER, hidden INTEGER, time_created INTEGER, data TEXT)")
            ts_ms = 1781082000000
            con.execute("INSERT INTO session_v2 VALUES (?,?,?,?,?,?,?)", ("oc-sess-1", "proj-fvm", "", str(proj_dir), ts_ms, ts_ms, 0))
            con.execute("INSERT INTO session_message VALUES (?,?,?,?,?,?,?,?,?)",
                        ("m1", "oc-sess-1", "user", 1, 0, 0, 0, ts_ms, json.dumps({"role": "user"})))
            con.execute("INSERT INTO session_part VALUES (?,?,?,?,?,?,?,?,?,?)",
                        ("p1", "m1", "oc-sess-1", 1, "text", 0, 0, 0, ts_ms,
                         json.dumps({"type": "text", "text": "OpenCode 边界层网格正交性检查 OPENCODE_SQL_TOKEN"})))
            con.commit()
        rc_sync, sync_res, _ = self.run_cli(["sync"])
        self.assertEqual(rc_sync, 0)
        self.assertTrue(sync_res["local_capture_ok"])
        self.assertTrue(sync_res["local_index_ok"])
        for kw in ("ZSTD_STREAM_TOKEN", "OPENCODE_SQL_TOKEN"):
            rc_q, q_res, _ = self.run_cli(["search", kw])
            self.assertEqual(rc_q, 0)
            self.assertEqual(q_res["count"], 1)
        flat_dir = self.root / "deploy" / "scripts"
        flat_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO_ROOT / "runtime" / "l0_core" / "core.py", flat_dir / "core.py")
        for source in (REPO_ROOT / "runtime/history").glob("*.py"):
            if source.name != "__init__.py":
                shutil.copy2(source, flat_dir / source.name)
        probe = """import sys
from pathlib import Path
base = Path(sys.argv[1])
sys.path.insert(0, str(base))
import cae_history
for mod in (cae_history.core, cae_history.history_core, cae_history.history_schedule, cae_history.history_store):
    assert Path(mod.__file__).resolve().parent == base, mod.__name__
raise SystemExit(cae_history.main(sys.argv[2:]))
"""
        proc = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", "-c", probe, str(flat_dir), "--state-dir",
                               str(self.state_dir), "status"], cwd=str(self.root), capture_output=True, text=True,
                              encoding="utf-8", timeout=15, check=False)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        flat_status = json.loads(proc.stdout)
        self.assertTrue(flat_status["local_capture_ok"])
        self.assertTrue(flat_status["local_index_ok"])
        self.assertEqual(flat_status["cloud_sync_status"], "unconfigured")

    def test_t1_b1_2_private_key_finish_fence_and_schedule_isolation(self) -> None:
        with self.subTest("c1_pgp_and_lowercase_private_key"):
            pgp_full = "前缀\n-----BEGIN PGP PRIVATE KEY BLOCK-----\nlQOYBGtestSecretBody\n-----END PGP PRIVATE KEY BLOCK-----\n后缀"
            for out in (history_store.redact(pgp_full), history_core._safe_message(pgp_full, [])):
                self.assertNotIn("PGP PRIVATE KEY", out)
                self.assertNotIn("lQOYBGtestSecretBody", out)
            for unclosed in ("-----BEGIN PGP PRIVATE KEY BLOCK-----\nabc", "-----begin openssh private key-----\nabc"):
                with self.assertRaisesRegex(ValueError, "^unsafe_text$"):
                    history_store.redact(unclosed)
                with self.assertRaisesRegex(ValueError, "^unsafe_text$"):
                    history_core._safe_message(unclosed, [])
            low_full = "-----begin rsa private key-----\nMIIEtestBody\n-----end rsa private key-----"
            self.assertEqual(history_store.redact(low_full), "[REDACTED]")
            self.assertEqual(history_core._safe_message(low_full, []), "[REDACTED]")
            self.assertEqual(history_store.redact(f"{low_full}\n正文\n{low_full}"), "[REDACTED]\n正文\n[REDACTED]")
            for bad_pk in ("-----BEGIN PGP PRIVATE KEY BLOCK-----\n-----END RSA PRIVATE KEY-----\nSEC", "-----BEGIN PGP PRIVATE KEY BLOCK-----\nS1\n-----BEGIN PGP PRIVATE KEY BLOCK-----\nS2\n-----END PGP PRIVATE KEY BLOCK-----", "----BEGIN PGP PRIVATE KEY BLOCK-----\nSEC", "---BEGIN RSA PRIVATE KEY---\nSEC", "BEGIN PGP PRIVATE KEY BLOCK---\nS", "-----BEGIN RSA PRIVATE KEY-----\nX\nBEGIN PGP PRIVATE KEY BLOCK---\nY\n-----END RSA PRIVATE KEY-----\nS", "-----BEGIN RSA PRIVATE KEY-----\nEND RSA PRIVATE KEY-----\n-----END RSA PRIVATE KEY-----", "-----BEGIN RSA PRIVATE KEY-----\n---END RSA PRIVATE KEY-----\n-----END RSA PRIVATE KEY-----"):
                for fn in (history_store.redact, lambda s: history_core._safe_message(s, [])):
                    self.assertRaisesRegex(ValueError, "^unsafe_text$", fn, bad_pk)
            self.assertEqual((history_core._safe_message("END PGP PRIVATE KEY BLOCK---\nS", []), "---" in history_store.redact(history_core._safe_message("Configure Private Key\n---", []))), ("[REDACTED]", False))

        with self.subTest("c2_malformed_finish_arguments"):
            broken_finish = {
                "name": "finish",
                "arguments": (
                    '{"api_key": "custom_raw_secret_val_99", '
                    '"result": "Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxIn0.sig_abc", '
                    '"path": "C:/Users/alice/notes.md"'
                ),
            }
            out_broken = history_core._extract_finish_text(broken_finish)
            for secret in ("custom_raw_secret_val_99", "eyJhbGci", "C:/Users/alice"):
                self.assertNotIn(secret, out_broken)
            hidden_finish = {"name": "finish", "arguments": '{"hidden": true, "summary": "internal_secret_ leak'}
            out_hidden = history_core._extract_finish_text(hidden_finish)
            self.assertNotIn("internal_secret_", out_hidden)
            self.assertEqual(out_hidden, "")
            unclosed_quote_finish = {
                "name": "finish",
                "arguments": '{"result": "ok", "thinking": "internal_cot_88", "secret_key": "unclosed_tail_secret_77',
            }
            out_unclosed_q = history_core._extract_finish_text(unclosed_quote_finish)
            self.assertNotIn("internal_cot_88", out_unclosed_q)
            self.assertNotIn("unclosed_tail_secret_77", out_unclosed_q)
            for valid_payload in (
                json.dumps({"result": "C:/Users/alice/report.md"}),
                json.dumps("C:/Users/alice/direct_str.md"),
                json.dumps({"summary": "-----BEGIN PGP PRIVATE KEY BLOCK-----\nunclosed_body"}),
            ):
                out_valid = history_core._extract_finish_text({"name": "finish", "arguments": valid_payload})
                self.assertNotIn("C:/Users/alice", out_valid)
                self.assertNotIn("unclosed_body", out_valid)
            for hid_arg in (
                '{"visible": false, "summary": "INTERNAL_88', '{"visibility": "hidden", "summary": "INTERNAL_88',
                '{"channel": "thinking", "summary": "INTERNAL_88', '{"isCompactSummary": true, "summary": "INTERNAL_88',
                '{"hidden": 1, "summary": "INTERNAL_88',
            ):
                self.assertEqual(history_core._extract_finish_text({"name": "finish", "arguments": hid_arg}), "")
            for ds_arg in ('{"thinking": "查 "var_x" 推理尾", "result": "ok"}', '{"api_key": \'raw_secret_tail\', "result": "ok"}'):
                out_ds = history_core._extract_finish_text({"name": "finish", "arguments": ds_arg})
                for leak in ("var_x", "推理尾", "raw_secret_tail"):
                    self.assertNotIn(leak, out_ds)
            for h2 in ('{\\"hidden\\": true, \\"x\\": 1', '{"\\u0076isible": fals', '{"hidden": tru', '{"visibility": "\\u0068idden"'):
                self.assertEqual(history_core._extract_finish_text({"name": "finish", "arguments": h2}), "")
            self.assertIn("hidden", history_core._extract_finish_text({"name": "finish", "arguments": '{"result": "\\"hidden\\":true'}))
            self.assertNotIn("raw_sec_99", history_core._extract_finish_text({"name": "finish", "arguments": '{"result": "API_KEY=\\"raw_sec_99\\"", "x": 1'}))
            for lock_arg in ('{\\"api_key\\": \\"LEAK_3A\\"}', '{"thinking":"a"]LEAK_3D"}', '{"thinking":"查 \\"x", "推理尾_99"'):
                self.assertEqual(history_core._extract_finish_text({"name": "finish", "arguments": lock_arg}), "[REDACTED]")
            for h3 in ('{"summary":"' + ("a" * 131100) + '","hidden":true', '{"metadata":{"hidden":true},"summary":"S"', '{"metadata":{"is_hidden":true},"summary":"S"', '{"meta":{"hidden":true},"summary":"S"', r'{"is\_\u0068idden":true,"summary":"S"', r'{"r":"SEC","visibility":"hidden\n', '{"summary":"A,"hidden":true}', "{'summary':'a\"b','hidden':true}", '{"summary":"SEC","p":{"a":"1},"hidden":true}', '{"hid\nden":true,"r":"SEC"}', '{"visible":0e0,"r":"SEC', '{"hidden":1e0,"r":"SEC', '{"thought":1.0,"r":"SEC', '{"summary":"A,"visible":0e0}', '{"summary":"SEC","hidden":"1.0', '{"summary":"SEC","visible":"0.0', '{"summary":"SEC","hidden":"1e0', '{"summary":"SEC","hidden":"1.', '{"summary":"SEC","visible":"-0.', '{"summary":"S","thought":"1.0"', '{"summary":"S","thought":"1.0', '{"summary":"S","hidden":0.' + ("0" * 62) + "1}", '{"is_hidden":1e400,"summary":"SEC"}', '{"summary":"S","hidden":1e-400', '{"summary":"S","hidden":"1e-400', '{"r":"A,"hidden":"tru}', '{"r":"S","p":[{"a":1},"hidden":true}', '{"r":"S","p":{"hidden":true]', '{"summary":"SEC","hidden":0.' + ("0" * 330) + "1}", '[{"summary":"SEC","hidden":1e-400}]', '{"metadata":{"hidden":1e-400},"summary":"SEC"'):
                self.assertEqual(history_core._extract_finish_text({"name": "finish", "arguments": h3}), "")
            self.assertEqual(("OK" in history_core._extract_finish_text({"name": "finish", "arguments": '{"summary":"OK","visible":1e-400}'}), "OK" in history_core._extract_finish_text({"name": "finish", "arguments": '{"summary":"OK","visible":0.' + ("0" * 330) + "1}"}), "SEC" in history_core._extract_finish_text({"name": "finish", "arguments": '{"a":{"r":"SEC","hidden":1e-400},"b":"OK"}'}), history_core._extract_finish_text({"name": "finish", "arguments": r'{"r":"s\k-12345678-Sec9 10.0.0.1-Sec9"}'})), (True, True, False, '{"r":"[REDACTED] [REDACTED]-Sec9"}'))
            for lock2 in ('{"p":{"thinking":"x"} SEC"},"r":"ok"}', '{"p":{"hidden":tru,"thinking":"x"} SEC"}', '{"r":"ok","p":{"thinking":"a"},"k":"SEC"}}', 'x {"p":{"thinking":"a"}, SEC}', r'{"a\_\u006bey":"SEC"}', r'{"th\inking":"SEC"}', '{"summary":"A,"thinking":"COT_SEC"}', "{'a': 1}", '{"r":"ok","p":{"thinking":"a"}},{"x":"V"}', '["r":"V","p":{"thinking":"a"}]', '"r":"V"', ',{"r":"V"}', '{"sec\nret":"SEC"}', '{"r":"LEAK","secret_key":e99', '{"r":"LEAK","api_key":"bad\\x', '{"r":"V","x":1.e1', '{"r":"V","x":"bad\\x', '{"r":"SEC","x":1\uff12}', '{"r":"S","p":{"thinking":"x"]'):
                self.assertEqual(history_core._extract_finish_text({"name": "finish", "arguments": lock2}), "[REDACTED]")
            self.assertEqual([history_core._extract_finish_text({"name": "finish", "arguments": r'{"r":"D:\work\a \u0073k-12345678"}'}), *( "12345678" in history_core._extract_finish_text({"name": "finish", "arguments": a}) for a in (r'{"r":"D:\w\nsk-12345678"}', r'{"r":"10.0.0.1 s\k-12345678"}', r'{"api_key \u0073k-12345678":"x"') ), "Sec1" in history_core._extract_finish_text({"name": "finish", "arguments": json.dumps({"result": '10.0.0.1\nAPI_KEY="Sec1\\nSec2"'})[:-2]})], [r'{"r":"D:\\work\\a [REDACTED]"}', False, False, False, False])
            out_dual = history_core._extract_finish_text({"name": "finish", "arguments": r'{"r":"10.0.0.1 API_KEY=\"Sec1\nSec2\" \u00'})
            self.assertEqual([any(k in out_dual for k in ("10.0.0.1", "Sec1", "Sec2")), history_core._extract_finish_text({"name": "finish", "arguments": r'{"r":"D:\\proj\\notes \u00"}'}), history_core._extract_finish_text({"name": "finish", "arguments": r'{"r":"D:\\proj\\notes s\k-12345678"}'}), any("live_sec_999" in history_core._extract_finish_text({"name": "finish", "arguments": a}) for a in (r'{"result":"https://a.example?x=1\nBearer live_sec_999"}', r'{"result":"--token t1\nBearer live_sec_999"}', r'{"result":"https://a.example?x=1\nBearer live_sec_999"', r'{"result":"--token t1\nBearer live_sec_999"', r'{"result":"Bearer\nlive_sec_999"}'))], [False, r'{"r":"D:\\proj\\notes "}', r'{"r":"D:\\proj\\notes [REDACTED]"}', False])
            self.assertEqual([any(k in history_core._extract_finish_text({"name": "finish", "arguments": a}) for a in (r'{"r":"10.0.0.1 API_KEY=\"Sec1\nSec2\""}', r'{"p":{"r":"API_KEY=\"Sec1\nSec2\""},"x":') for k in ("10.0.0.1", "Sec1", "Sec2")), "secret99" in history_core._extract_finish_text({"name": "finish", "arguments": r'{"r":"note sk-12345678\secret99"}'}), any(k in history_core._extract_finish_text({"name": "finish", "arguments": r'{"r":"a\sk-12345678 s\k-87654321"}'}) for k in ("12345678", "87654321"))], [False, False, False])
            deep_fin: dict | list = {"r": "SEC"}
            for _ in range(1500): deep_fin = {"a": [deep_fin]}
            self.assertEqual([any("live_sec_999" in history_store.redact(s) for s in ('--token "unclosed\r--secret "live_sec_999""', 'API_KEY="unclosed\rSECRET="live_sec_999""')), history_core._extract_finish_text({"name": "finish", "arguments": '{"result":"Bearer\\n10.0.0.1-LiveSec999"}'}), any(w in history_core._extract_finish_text({"name": "finish", "arguments": a}) for a in ('{"result":"Bearer\\n10.0.0.1-LiveSec999","x":1}', r'{"result":"https://a.example?x=1\bBearer live_sec_999"}', r'{"result":"--token \"head\ntail\""}') for w in ("10.0.0.1", "LiveSec999", "live_sec_999", "head", "tail")), all("OK" in history_core._extract_finish_text({"name": "finish", "arguments": a}) for a in ('{"hidden":"0.0","summary":"OK"}', '{"a":{"hidden":"0.0","r":"OK"}}', '{"metadata":{"hidden":"0.0"},"r":"OK"', '{"visible":' + ("9" * 400) + ',"r":"OK"}')), history_core._extract_finish_text({"name": "finish", "arguments": '{"is_hidden":' + ("9" * 400) + ',"r":"SEC"}'}), history_core._extract_finish_text({"name": "finish", "arguments": deep_fin}), all(w in history_core._extract_finish_text({"name": "finish", "arguments": '[{"visible":1e-400,"r":"OK"},{"r":"B"}'}) for w in ("OK", "B")), all(("OK" in (o := history_core._extract_finish_text({"name": "finish", "arguments": a})) and "SEC" not in o) for a in ('[{"visible":1e-400,"r":"OK"},{"hidden":1e-400,"r":"SEC"}', '[{"visible":1e-400,"r":"OK"},{"hidden":1e-400,"r":"SEC"'))], [False, "Bearer\n[REDACTED]", False, True, "", "[REDACTED]", True, True])

        with self.subTest("c3_clean_preserves_fenced_code_blocks"):
            bt_doc = "前文说明\n```xml\n<thinking>\n示例未闭合标签\n```\n后续关键科研讨论结论"
            cleaned_bt = history_core._clean(f"<thinking>内部思考</thinking>\n{bt_doc}")
            self.assertNotIn("内部思考", cleaned_bt)
            self.assertIn("```xml\n<thinking>\n示例未闭合标签\n```", cleaned_bt)
            self.assertIn("后续关键科研讨论结论", cleaned_bt)
            tilde_doc = "前文\n~~~\n<analysis>\n示例\n~~~\n波浪线后正文"
            cleaned_tilde = history_core._clean(tilde_doc)
            self.assertIn("~~~\n<analysis>\n示例\n~~~", cleaned_tilde)
            self.assertIn("波浪线后正文", cleaned_tilde)
            unclosed_fence_with_host = "用户未闭合代码块\n```python\nx = 1\n<system-reminder>宿主内部提醒</system-reminder>\n<environment_context>cwd: /secret</environment_context>"
            cleaned_unclosed = history_core._clean(unclosed_fence_with_host)
            self.assertIn("用户未闭合代码块\n```python\nx = 1", cleaned_unclosed)
            self.assertNotIn("宿主内部提醒", cleaned_unclosed)
            self.assertNotIn("environment_context", cleaned_unclosed)
            for bridged in (
                "草稿\n```python\nx=1\n<environment_context>\ncwd: /sec\n```\ncmd\n```\n</environment_context>",
                "草稿\n```python\nx=1\n<system-reminder>内部指令</system-reminder>\n```bash\ncmd\n```",
                "草稿\n```python\nx=1\n<system-reminder>内部指令</system-reminder>\n``` bash\ncmd\n```",
            ):
                out_br = history_core._clean(bridged)
                self.assertIn("草稿\n```python\nx=1", out_br)
                for leak in ("environment_context", "/sec", "system-reminder", "内部指令"):
                    self.assertNotIn(leak, out_br)
            self.assertEqual(history_core._clean("前文\n~~~\n<environment_context>\n示例\n~~~\n后续结论"), "前文\n~~~\n<environment_context>\n示例\n~~~\n后续结论")
            self.assertEqual(( "LEAK_2A" in history_core._clean("~~~~\n<analysis>LEAK_2A</analysis>\n~~~"), history_core._clean("<analysis><analysis></analysis>LEAK_2C</analysis>\n正文2C") ), (False, "正文2C"))
            for p_br in ("x\n```py\n<thinking>SEC</thinking>\n```\na\n```\n```sh\nb\n```", "x\n```py\n<thinking>SEC</thinking>\n```\n~~~\n```\n```sh\nb\n```", "x\n```py\n<thinking>SEC</thinking>\n```\n~~~\n```\n~~~\nb\n~~~", "x\n```py\n<system-reminder>SEC</system-reminder>\n```\n~~~\n```\n~~~\n```sh\n~~~", "x\n```py\n<system-reminder>SEC</system-reminder>\n```\u00a0\nc\n```", "x\n```py\n<system-reminder>SEC</system-reminder>\n```\n~~~sh\n```", "x\n```py\n<system-reminder>SEC</system-reminder>\n```\n````sh\n```", "x\n```py\n<system-reminder>SEC</system-reminder>\n~~~sh\n```", "x\n```py\n<thinking>SEC</thinking>\n```\n~~~sh\n```\u00a0", "x\n```py\n<system-reminder>SEC</system-reminder>\n```\na\n```\n````\n```\n````", "x\n```py\n<system-reminder>SEC</system-reminder>\n```\n~~~\n```\n~~~\n```sh\n~~~\n```sh\nb\n```", "x\n```py\n<system-reminder>SEC</system-reminder>\n```\n~~~\n```\n~~~\n```sh\nb\n```", "x\n```py\n<system-reminder>SEC</system-reminder>\n````\n```sh\n````", "x\n```py\n<system-reminder>SEC</system-reminder>\n```\nb\n```\n~~~md\n```\n~~~", "a ` <system-reminder>`SEC`</system-reminder> `y`", "a `<system-reminder>`SEC`</system-reminder>`", "a `x<system-reminder>`SEC`</system-reminder>`"):
                self.assertNotIn("SEC", history_core._clean(p_br))
            self.assertEqual(("S" in history_core._clean("```md\n<thinking>S</thinking>\n~~~\n```"), history_core._clean("````md\n~~~md\n```xml\n<thinking>例</thinking>\n~~~\n````"), history_core._clean("前\n```xml\n<thinking>例</thinking>\n```\n~~~\n后"), history_core._clean("<thinking>\\``</thinking>`S</thinking>"), history_core._clean("<thinking>\\``x` <thinking> `y`</thinking>SEC</thinking>\n正文"), history_core._clean('<thinking><analysis a="</thinking>"/>S</thinking>\n正文'), history_core._clean("<thinking>\n```md\n</thinking>\n```py\nx=1\n```\nSEC\n</thinking>\n正文"), history_core._clean("<thinking>\n```xml\n</thinking>\nh\n```\nSEC\n```\nx")), (False, "````md\n~~~md\n```xml\n<thinking>例</thinking>\n~~~\n````", "前\n```xml\n<thinking>例</thinking>\n```\n~~~\n后", "", "正文", "正文", "正文", ""))
            self.assertEqual((history_core._clean("<thinking>\n```\n</thinking>\n```\nSEC\n</thinking>\n```py\nx"), history_core._clean("<thinking>\n```\n<analysis>\n</thinking>\n```\n</analysis> SEC\n</thinking>\n```\nx"), history_core._clean("<thinking>\n```\n</thinking>\n```\n```\na\n```\nSEC\n</thinking>\n```\nx"), history_core._clean("<thinking>\n```py\nx\n</thinking>\n正文"), history_core._clean("<thinking>\n<thinking>\n```py\nx\n</thinking>\nSEC\n</thinking>\n正文"), history_core._clean("<thinking>\n<thinking>\n```py\nx\n</thinking>\nSEC1\n```\nSEC2\n</thinking>\ny\n```\nd"), history_core._clean("<thinking>\n```xml\n</thinking>\nh\n```\nSEC\n</thinking>\n```\nx")), ("```py\nx", "```\nx", "```\nx", "正文", "正文", "y\n```\nd", "```\nx"))
            self.assertEqual((history_core._clean('<thinking><thinking\n a="1"></thinking>SEC</thinking>\nBODY'), history_core._clean("<thinking><thinking></thinking>SEC\n~~~py\n</thinking>\nBODY"), history_core._clean("<thinking><thinking></thinking>SEC"), history_core._clean("<thinking>前 `<thinking>例</thinking>` SEC_COT `<thinking>` 尾</thinking>\n正文"), history_core._clean("```md\n~~~xml\n<thinking>EX</thinking>\n~~~\n```")), ("BODY", "BODY", "", "正文", "```md\n~~~xml\n<thinking>EX</thinking>\n~~~\n```"))
            self.assertEqual(history_core._clean("A\n```xml\n<thinking>\n```\nB\n```xml\n</thinking>\n```\nC"), "A\n```xml\n<thinking>\n```\nB\n```xml\n</thinking>\n```\nC")
            self.assertEqual((history_core._clean("```md\n~~~xml\n<thinking>EX</thinking>\n~~~\n```\n~~~\n```xml\nhi\n```\n~~~"), history_core._clean("Why `<system-reminder>`?<system-reminder>No `</system-reminder>`! SEC</system-reminder>"), history_core._clean("<thinking>\n`\n</thinking>`\nSEC\n</thinking>\n正文"), history_core._clean("<thinking>\n`\n</thinking>`\nSEC"), history_core._clean("用户 ` 未闭合 <system-reminder>SEC `x`</system-reminder>"), history_core._clean("<thinking>Hmm ` cot\n</thinking>\n正文 `code` 尾"), "SEC" in history_core._clean("用户 ` 未闭合 <system-reminder>SEC `x`</system-reminder> 后 `"), "SEC" in history_core._clean("用户 ` 未闭合 <system-reminder>SEC</system-reminder> 后 `")), ("```md\n~~~xml\n<thinking>EX</thinking>\n~~~\n```\n~~~\n```xml\nhi\n```\n~~~", "Why `<system-reminder>`?", "正文", "", "用户 ` 未闭合 ", "正文 `code` 尾", False, False))
            self.assertEqual((history_core._clean("```xml\n<thinking>EX</thinking>\n```\n~~~\nx\n~~~~"), "内部指令" in history_core._clean("草稿\n````python\nx=1\n<system-reminder>内部指令</system-reminder>\n```bash\ncmd\n````"), history_core._clean("````md\n```xml\n<thinking>EX</thinking>\n```\n````"), history_core._clean("<thinking>\n```py\nx=1\n</thinking>\n正文\n```py\ny=2\n```"), history_core._clean('<thinking><thinking a="x/>y">内部</thinking>SEC</thinking>\n正文'), history_core._clean("<thinking>\\`<thinking>`</thinking>SEC</thinking>\n正文"), history_core._clean("<thinking><thinking>内 `\n# 标题\n</thinking>SEC `\n</thinking>\n正文"), "SEC" in history_core._clean("用户 ` 未闭合 <system-reminder>SEC `x`</system-reminder> `y`")), ("```xml\n<thinking>EX</thinking>\n```\n~~~\nx\n~~~~", False, "````md\n```xml\n<thinking>EX</thinking>\n```\n````", "正文\n```py\ny=2\n```", "正文", "正文", "正文", False))
            self.assertEqual(("SEC" in history_core._clean("</thinking a 'x\n<system-reminder>SEC</system-reminder>\n' y>"), history_core._clean("<thinking>a<b 'x</thinking>\n' y>正文"), history_core._clean("<thinking><thinking>a<b 'x</thinking>\n' y>S</thinking>\n正文"), history_core._clean('<thinking><a title="`"/><thinking>`</thinking>S</thinking>\n正文'), history_core._clean("<thinking>\n~~~md\n<thinking>\n~~~py\nx\n~~~\n</thinking>S</thinking>\n正文"), history_core._clean("<thinking>\n~~~md\n<thinking>\n~~~py\nx\n~~~\n</thinking>S"), history_core._clean("<thinking>\n```xml\n<thinking>\n```\nSEC\n</thinking>\n正文"), history_core._clean("A\n```xml\n<thinking>\n```\nB `</thinking>` C"), history_core._clean('查 `x="<thinking>"` 尾')), (False, "' y>正文", "正文", "正文", "正文", "", "正文", "A\n```xml\n<thinking>\n```\nB `</thinking>` C", '查 `x="<thinking>"` 尾'))
            self.assertEqual((history_core._clean("~~~xml\n<thinking>\n~~~\n示例 </thinking `x`>\n正文"), history_core._clean('查 `x="<thinking>"` 和 `</thinking>` 尾'), history_core._clean("<thinking>a ` b\n</thinking>正文 `c`"), history_core._clean("<thinking>a ` b\n</thinking>\n正文 `c` `d`\n<thinking>e `\n</thinking>\n尾"), history_core._clean("<thinking>\n~~~md\n</thinking><thinking><thinking>\n~~~py\n~~~\n</thinking>SEC</thinking>\n正文")), ("~~~xml\n<thinking>\n~~~\n示例 </thinking `x`>\n正文", '查 `x="<thinking>"` 和 `</thinking>` 尾', "正文 `c`", "正文 `c` `d`\n\n尾", "正文"))
            self.assertEqual((any("SEC" in history_core._clean(s) for s in ("```xml\n<thinking>\n```\n<thinking a=`x`>SEC</thinking>", "```xml\n<thinking>\n```\n<thinking `x`>SEC</thinking>", "```py\n<thinking>SEC</thinking>\n```\n```sh\n~~~md\n```\n~~~")), "正文" in history_core._clean("```xml\n<thinking>\n```\n</thinking\n```txt\nx\n```\n>\n正文"), history_core._clean("前<thinking flag>正文"), history_core._clean("<thinking>\n```md\n<thinking>\n```py\n</thinking>\n```\nA\n</thinking>\nSEC\n</thinking>\n正文"), history_core._clean("<thinking>\n~~~md\na `\n<thinking> `c`\n~~~py\n~~~\n</thinking>SEC</thinking>\n正文"), history_core._clean("<thinking>" + ("a `\n<thinking/> `x`\n\n" * 17) + "a `\n</thinking>正文 `c\nd` 尾")), (False, True, "前<thinking flag>正文", "正文", "正文", "正文 `c\nd` 尾"))

        with self.subTest("c4_schedule_rejects_non_host_state_dir"):
            tmp_state = self.root / "isolated_sched_state"
            tmp_state.mkdir(parents=True, exist_ok=True)
            buf = io.StringIO()
            with mock.patch.object(cae_history.history_schedule, "schedule_history", return_value=0) as mock_sched, redirect_stdout(buf):
                rc = cae_history.main(["--state-dir", str(tmp_state), "schedule", "install", "--interval-minutes", "60"])
            mock_sched.assert_not_called()
            self.assertNotEqual(rc, 0)
            raw_out = buf.getvalue().strip()
            self.assertTrue(raw_out)
            self.assertIs(json.loads(raw_out).get("ok"), False)
            buf_sub = io.StringIO()
            with mock.patch.object(cae_history.history_schedule, "schedule_history", return_value=0) as mock_sched_sub, redirect_stdout(buf_sub):
                rc_sub = cae_history.main(["schedule", "status", "--state-dir", str(tmp_state)])
            mock_sched_sub.assert_not_called()
            self.assertEqual(rc_sub, 2)
            self.assertIs(json.loads(buf_sub.getvalue().strip()).get("ok"), False)
            def_st = str(cae_history._host_default_state_path())
            for env_ov, argv_ov in (
                ({"CAE_HISTORY_HOME": str(tmp_state), "UGUARD_HISTORY_STATE_DIR": ""}, ["schedule", "status"]),
                ({"CAE_HISTORY_HOME": "", "UGUARD_HISTORY_STATE_DIR": str(tmp_state)}, ["schedule", "status"]), ({"CAE_HISTORY_HOME": def_st, "UGUARD_HISTORY_STATE_DIR": str(tmp_state)}, ["schedule", "status"]), ({"CAE_HISTORY_HOME": None, "UGUARD_HISTORY_STATE_DIR": str(tmp_state)}, ["schedule", "status"]),
                ({"CAE_HISTORY_HOME": "", "UGUARD_HISTORY_STATE_DIR": ""}, ["--state-dir", "   ", "schedule", "status"]), ({"CAE_HISTORY_HOME": None, "UGUARD_HISTORY_STATE_DIR": None}, ["--state-dir", "   ", "schedule", "status"]),
                ({"CAE_HISTORY_HOME": str(tmp_state), "UGUARD_HISTORY_STATE_DIR": def_st}, ["--state-dir", def_st, "schedule", "status"]), ({"CAE_HISTORY_HOME": "", "UGUARD_HISTORY_STATE_DIR": def_st}, ["--state-dir", def_st, "schedule", "status"]),
                ({"CAE_HISTORY_HOME": def_st, "UGUARD_HISTORY_STATE_DIR": def_st}, ["--state-dir", str(tmp_state), "--state-dir", def_st, "schedule", "status"]), ({"CAE_HISTORY_HOME": def_st, "UGUARD_HISTORY_STATE_DIR": def_st}, ["schedule", "status", "--state-dir", str(tmp_state), "--state-dir", def_st]),
            ):
                with mock.patch.dict(os.environ, {k: v for k, v in env_ov.items() if v is not None}, clear=False), mock.patch.object(cae_history.history_schedule, "schedule_history", return_value=0) as ms, redirect_stdout(io.StringIO()) as b3:
                    for k, v in env_ov.items(): _ = os.environ.pop(k, None) if v is None else None
                    self.assertEqual(cae_history.main(argv_ov), 2)
                    self.assertEqual((ms.call_count, json.loads(b3.getvalue().strip()).get("ok")), (0, False))
            for blank_argv in (["--state-dir", "   ", "status"], ["status", "--state-dir", "   "], ["--state-dir", "   ", "on-stop", "--client", "codex", "--cwd", str(tmp_state)]):
                rc_bl, bl_res, _ = self.run_cli(blank_argv)
                self.assertEqual((rc_bl, isinstance(bl_res, dict)), (2, True))
            for bad_run_kw in ({"args": cae_history._build_parser().parse_args(["schedule", "status"])}, {"args": cae_history._build_parser().parse_args(["--state-dir", "   ", "status", "--state-dir", str(self.state_dir)])}, {"args": argparse.Namespace(action="status", state_dir="   ", _sub_state_dir=str(self.state_dir))}, {"args": argparse.Namespace(action="status", state_dir=None, _sub_state_dir=None), "state_dir": "   "}, {"args": argparse.Namespace(action="status", state_dir="   ", _sub_state_dir=None), "state_dir": str(self.state_dir)}, {"args": argparse.Namespace(action="status", state_dir=Path("   "), _sub_state_dir=None)}, {"args": argparse.Namespace(action="status", state_dir=None, _sub_state_dir=None), "state_dir": Path("   ")}): self.assertRaisesRegex(ValueError, "^invalid_state_dir$", lambda kw=bad_run_kw: history_core.run(kw["args"], "win", cae_history.decompress_zstd_lines, state_dir=kw.get("state_dir")))
            self.assertEqual((self.run_cli(["init", "--device", "t1b12"])[0], history_core.run(cae_history._build_parser().parse_args(["--state-dir", str(tmp_state), "status", "--state-dir", f"  {self.state_dir}  "]), "win", cae_history.decompress_zstd_lines)["local_capture_ok"], history_core.run(argparse.Namespace(action="status", state_dir=None, _sub_state_dir=None), "win", cae_history.decompress_zstd_lines, state_dir=Path(f"  {self.state_dir}  "))["local_capture_ok"]), (0, True, True))

class TestHistoryArchiveBoundaries(HistorySandboxTestCase):
    def config(self):
        return {"device": "histcheck", "side": "win", "projects": {}, "exclude": [],
                "_source_stat_cache": {}, "_stop_cwds": {}, "_stop_masks": {}}

    def test_archive_failures_and_rebuild(self):
        state, cfg = self.state_dir, self.config()
        item = dict(cfg, kind="独立对话", project="unassigned", month="2026-05", client="codex", key="sample")
        did = history_store.make_path(item)
        history_store.record_capture_and_upsert(state, cfg, did, item, "first")
        archive, db = state / "archive" / did, history_store.index_db_path(state)
        write = core.atomic_write_bytes
        for error in (PermissionError, OSError):
            def fail_revision(path, *args, **kwargs):
                if "历史修订" in path.parts:
                    raise error
                return write(path, *args, **kwargs)
            with self.subTest(error=error), mock.patch.object(core, "atomic_write_bytes", side_effect=fail_revision):
                self.assertRaises(error, history_store.store_local_archive_doc, state, cfg, did, item, "rewrite")
                self.assertEqual(archive.read_text(), "first")
        for force in (False, True):
            with self.subTest(force=force):
                archive.write_text("wrong")
                history_store.save_watermarks(state, 2, 1, [did])
                self.assertFalse(history_store.drain_dirty_index_docs(state)["local_index_ok"])
                self.assertRaises(ValueError, history_query.reindex, state, cfg, [], force=force)
                self.assertEqual(history_store.load_watermarks(state)["dirty_doc_ids"], [did])
                self.assertTrue(history_store.record_capture_and_upsert(state, cfg, did, item, "first")["changed"])
                db.unlink()
                self.assertTrue(history_store.drain_dirty_index_docs(state)["local_index_ok"])
                self.assertEqual(history_query.reindex(state, cfg, [], force=force)[0], 1)
                with contextlib.closing(history_store._open_readonly(db)) as con:
                    self.assertEqual(con.execute("SELECT body FROM docs").fetchall(), [("first",)])
        before = db.read_bytes()
        for bad in ("{", "{}", '{"schema":1,"docs":{"a":[]}}'):
            with self.subTest(bad=bad):
                (state / history_store._LOCAL_DOCS_REL).write_text(bad)
                self.assertRaises(ValueError, history_query.reindex, state, cfg, [], force=True)
                self.assertEqual(db.read_bytes(), before)

    def test_cloud_index_boundaries(self):
        state = self.state_dir
        self.assertEqual(self.run_cli(["init", "--dest", str(self.cloud_dir), "--device", "local"])[0], 0)
        cfg = history_core._config(state)
        item = dict(kind="独立对话", project="unassigned", month="2026-05", device="remote", side="linux",
                    client="codex", key="sample", stamp="", sha256=history_store.fingerprint(b"first"))
        rel = history_store.make_path(item)
        root = self.cloud_dir / history_store.LIBRARY
        core.atomic_write_bytes(root / rel, b"first")
        history_store.save(root / "同步状态/remote-linux.json", dict(schema=1, library=cfg["library"],
                           docs={rel: dict(item, path=rel)}, readback={}))
        history_query.mark_index_current(state, generations={"remote-linux": "old"}, document_counts={"remote-linux": 1},
                                         document_bytes={"remote-linux": 12})
        for attempt in (1, 2):
            with self.subTest(attempt=attempt):
                issues = []
                self.assertEqual(history_query.reindex(state, cfg, issues)[0], 0)
                self.assertIn("remote_manifest_regressed", issues)

    def test_sqlite_layout_and_schedule_ownership(self):
        for collate, accepted in (("BINARY", True), ("NOCASE", False)):
            with self.subTest(collate=collate), contextlib.closing(sqlite3.connect(":memory:")) as db:
                db.execute(f"CREATE TABLE messages(thread_id TEXT COLLATE {collate} PRIMARY KEY,role,body) WITHOUT ROWID")
                db.execute("INSERT INTO messages VALUES('a','user','text')")
                order = next(history_query._sql_layouts(db, None, []))[-1]
                self.assertEqual(db.execute(f"SELECT body FROM messages ORDER BY {order}").fetchall(), [("text",)])
                self.assertEqual(bool(list(history_query._sql_layouts(db, None, [], is_oversize=True))), accepted)
        for args in ("other.py cae_history.py async", "cae_history.py async", "cae_history.py sync extra"):
            with self.subTest(args=args):
                self.assertFalse(history_schedule._is_managed_history_command(sys.executable, args))
                self.assertFalse(history_schedule._is_managed_service_bytes(f"ExecStart=/usr/bin/echo {args}\n".encode()))
        self.assertRaises(ValueError, history_query._resolve_cwd_project, "D:", {"D:/": "root"})

    def test_agy_paths_and_uri(self):
        private = self.root / "excluded"
        for tool, key in (("read_file", "Path"), ("edit_file", "Path"), ("write_file", "Path"),
                          ("run_workflow", "ScriptPath")):
            with self.subTest(tool=tool):
                call = {"name": tool, "arguments": json.dumps({key: (private / "a b.txt").as_uri()})}
                meta = {}
                list(history_core.parse([{"type": "PLANNER_RESPONSE", "toolCalls": [call]}],
                                        meta, [], exclusions=[str(private)]))
                self.assertTrue(meta.get("_denied"))
        for raw, expected in (("file://server/share/a%20b", "//server/share/a b"),
                              ("file:///tmp/a%00b", ""), ("file://server/share/%00", "")):
            with self.subTest(uri=raw):
                self.assertEqual(history_core._decode_file_uri_path(raw), expected)

    def test_agy_ordered_answers(self):
        def request(*names):
            return {"type": "PLANNER_RESPONSE", "toolCalls": [{"name": n} for n in names]}
        def result(body, **extra):
            timing = "Created At: 12:00\nCompleted At: 12:01\nDuration: 1m\n\n"
            return {"type": "GENERIC", "status": "DONE", "content": timing + body, **extra}
        ask = request("ask_question")
        parallel = request("update_focus", "ask_question")
        answers = "Q1: 网格？\nA1: 一阶\nQ2: 时间步？\nA2: 两秒"
        output = result("A1: 普通工具输出")
        for rows, wanted in (([parallel, output, result(answers)], answers), ([ask, result(answers)], answers),
                             ([ask, {"type": "SYSTEM_MESSAGE"}, output], ""),
                             ([parallel, output], ""), ([request("read_file"), output], ""),
                             ([ask, result("A1: 甲\nA1: 乙")], ""),
                             ([ask, result("A1: 甲", toolName="read_file")], "")):
            with self.subTest(rows=rows):
                users = [body for role, body, *_ in history_core.parse(rows, {}, []) if role == "user"]
                self.assertEqual(users, ["【提问卡选择】\n" + wanted] if wanted else [])

    def test_swarm_plans_and_receipt_roots(self):
        cfg = self.config()
        project = self.root / "work"
        project.mkdir()
        cfg["projects"][str(project)] = "lab"
        generated = self.home_dir / ".gemini/antigravity/brain/agytest/.system_generated"
        (generated / "logs").mkdir(parents=True)
        transcript = generated / "logs/transcript.jsonl"
        transcript.write_text('{"type":"USER_INPUT","content":"hello"}\n', encoding="utf-8")
        paths = [(generated / "swarm/board.jsonl", '{"message":"BOARD_TEXT"}'),
                 (generated / "swarm/plan.json", '{"title":"SWARM_TEXT"}'),
                 (self.codex_dir / "plans/plan.md", "CODEX_PLAN_TEXT"),
                 (self.codex_dir / "plans/no.txt", "IGNORE_TEXT")]
        for path, body in paths:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(body, encoding="utf-8")
        for idx, folder in enumerate((core.local_state_receipt_dir(project, create=True),
                                      project / ".agents/subagent_receipts", project / "state/receipts")):
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "job.json").write_text(json.dumps({"summary": f"RECEIPT_{idx}"}), encoding="utf-8")
        def collect():
            docs = history_core._documents(cfg, [], cae_history.decompress_zstd_lines, cache={}, available={})
            return "\n".join(text for _, text in docs)
        bodies = collect()
        for marker in ("BOARD_TEXT", "SWARM_TEXT", "CODEX_PLAN_TEXT", "RECEIPT_0", "RECEIPT_1", "RECEIPT_2"):
            with self.subTest(marker=marker):
                self.assertEqual(bodies.count(marker), 1)
        self.assertNotIn("IGNORE_TEXT", bodies)
        cfg["exclude"] = [str(paths[0][0]), str(paths[2][0])]
        self.assertNotRegex(collect(), "BOARD_TEXT|CODEX_PLAN_TEXT")
        cfg["exclude"] = []
        before = history_core._agy_brain_plan_stat_sig(transcript, cfg, "antigravity")
        paths[0][0].write_text('{"text":"CHANGE","token":"NEVER_EXPORT"}\n', encoding="utf-8")
        self.assertNotEqual(before, history_core._agy_brain_plan_stat_sig(transcript, cfg, "antigravity"))
        updated = collect()
        self.assertIn("CHANGE", updated)
        self.assertNotIn("NEVER_EXPORT", updated)

    def test_codex_db_and_origins(self):
        nested = self.codex_dir / "sqlite/codex.db"
        nested.parent.mkdir()
        con = sqlite3.connect(nested)
        try:
            con.execute("CREATE TABLE threads(id TEXT, source TEXT)")
            con.executemany("INSERT INTO threads VALUES (?,?)", [
                ("worker", json.dumps({"subagent": "guardian_review"})), ("normal", "cli")])
            con.execute("CREATE TABLE messages(thread_id TEXT, role TEXT, source TEXT, content TEXT, images TEXT)")
            con.executemany("INSERT INTO messages VALUES (?, 'user', 'cli', ?, 'PRIVATE_IMAGE')",
                            [("worker", "INTERNAL_REVIEW"), ("normal", "VISIBLE_BODY")])
            con.commit()
        finally:
            con.close()
        self.assertIn(nested, history_core._discover_codex_sqlite_files(self.codex_dir))
        threads, _, _ = history_core._load_codex_threads_index(self.codex_dir, self.config())
        self.assertTrue(threads["worker"]["subagent"])
        self.assertFalse(threads["normal"].get("subagent"))
        self.assertEqual(history_store.SQL_MAX_SNAPSHOT, 1024 * 1024 * 1024)
        issues = []
        bodies = [body for _, body in history_core._sql_sessions(self.codex_dir, self.config(), issues)]
        self.assertEqual(issues, [])
        self.assertEqual(len(bodies), 1)
        self.assertIn("VISIBLE_BODY", bodies[0])
        self.assertNotRegex(bodies[0], "INTERNAL_REVIEW|PRIVATE_IMAGE")
        for fields, valid in (({"source": "cli"}, True), ({"images": ["img"]}, True),
                              ({"attachments": ["file"]}, True), ({"source": "guardian_review"}, False),
                              ({"author": "cli"}, False), ({"source": "tool", "images": ["img"]}, False)):
            with self.subTest(fields=fields):
                self.assertEqual(history_core._sql_message_fields({"role": "user", "text": "正文", **fields}), valid)

    def test_stop_checks_all_shards_before_recording(self):
        sid = "long-thread-test"
        private = self.root / "private"
        files = [self.write_codex_jsonl(f"rollout-2026-05-0{i}T12-00-00-{sid}.jsonl", sid, self.root,
                 [("user", f"SHARD_{i}", f"2026-05-0{i}T12:00:00Z")]) for i in (1, 2)]
        for source, sibling in (files, files[::-1]):
            with self.subTest(source=source), mock.patch.object(history_store, "record_stop_cwd") as record:
                cfg = {**self.config(), "exclude": [str(private)], "_stop_cwds": {history_store.stop_mask_key(sibling): str(private)}}
                issues = []
                docs = list(history_core._stop_documents(cfg, issues, cae_history.decompress_zstd_lines, (source, self.root, "codex", sid)))
                self.assertEqual(issues, [])
                self.assertEqual(docs, [])
                record.assert_not_called()
                self.assertTrue(cfg["_saw_excluded"])

    def test_transient_read_errors_do_not_poison_cache(self):
        target = self.write_codex_jsonl("retry.jsonl", "retry-test", self.root,
                                       [("user", "RETRY_BODY", "2026-05-01T12:00:00Z")])
        for stop in (None, (target, self.root, "codex", "retry-test")):
            for error in (PermissionError("locked"), OSError("io"), sqlite3.OperationalError("busy")):
                cfg = self.config()
                def collect():
                    return list(history_core._documents(cfg, [], cae_history.decompress_zstd_lines,
                                                        stop=stop, cache={}, available={}))
                with self.subTest(stop=bool(stop), error=error):
                    with mock.patch.object(history_store, "stream_bounded_lines", side_effect=error):
                        self.assertEqual(collect(), [])
                    self.assertEqual(cfg["_source_stat_cache"], {})
                    self.assertTrue(any("RETRY_BODY" in text for _, text in collect()))

    def test_since_inherited_only_and_independent_turns(self):
        self.assertEqual(self.run_cli(["init", "--device", "ancestry"])[0], 0)
        shared = ("user", "PARENT_TURN", "2026-05-01T12:00:00Z")
        for sid, extra in (("parent-thread", []), ("inherited-child", []),
                           ("active-child", [("user", "OWN_TURN", "2026-05-02T12:00:00Z")])):
            f = self.write_codex_jsonl(sid + ".jsonl", sid, self.root, [shared, *extra])
            if sid != "parent-thread":
                rows = [json.loads(line) for line in f.read_text(encoding="utf-8").splitlines()]
                if sid == "inherited-child":
                    rows[0]["payload"]["source"] = {"subagent": {"thread_spawn": {"parent_thread_id": "parent-thread"}}}
                else:
                    rows[0]["payload"]["parent_thread_id"] = "parent-thread"
                f.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        self.assertEqual(self.run_cli(["sync"])[0], 0)
        rc, result, _ = self.run_cli(["since", "--after", "2026-05-01", "--with-user-turns"])
        self.assertEqual(rc, 0)
        self.assertEqual(result["total_matched"], 2)
        self.assertIn("OWN_TURN", str(result["items"]))
        self.assertEqual(sum(t["excerpt"] == "PARENT_TURN" for i in result["items"] for t in i["user_turns"]), 1)
        self.assertEqual(self.run_cli(["since", "--after", "2026-05-01"])[1]["total_matched"], 3)

    def test_malformed_key_whitespace(self):
        for name in ("RSA PRIVATE KEY", "OPENSSH PRIVATE KEY", "PGP PRIVATE KEY BLOCK"):
            block = f"-----BEGIN {name}-----\nabcEnd123\n-----end {name.lower()}-----"
            self.assertEqual(history_store.redact(block), "[REDACTED]")
            self.assertEqual(history_core._safe_message(block, []), "[REDACTED]")
        for name in ("RSA\tPRIVATE KEY", "openSSH PRIVATE  KEY", "pgp private\tkey block", "PRIVATE\nKEY"):
            for fn in (history_store.redact, lambda s: history_core._safe_message(s, [])):
                with self.subTest(name=name, fn=fn):
                    self.assertRaisesRegex(ValueError, "^unsafe_text$", fn, f"-----BEGIN {name}-----\nKEY_BODY")

if __name__ == "__main__":
    unittest.main()
