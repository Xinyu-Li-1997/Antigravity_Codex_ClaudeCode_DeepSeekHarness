# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""独立轻量 Google Drive 私人历史归档（Python 3.14 compression.zstd、SQLite FTS5 与定时任务升级）测试。"""

from __future__ import annotations

import errno
import hashlib
import io
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from compression import zstd
from contextlib import closing, contextmanager, redirect_stdout
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from runtime.l0_core import core
from runtime.history import cae_history, history_core, history_schedule, history_store, transcript_events


class TestHistoryModule(unittest.TestCase):
    def test_dsh_zstd_native_decompression_and_redaction(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-hist-zstd-") as tmp:
            root = Path(tmp)
            dsh_file = root / "dsh-sess.jsonl.zst"
            raw_jsonl = "\n".join([
                json.dumps({"role": "user", "content": "请检查令牌 sk-1234567890abcdefghijklmnop 是否已脱敏"}),
                json.dumps({"role": "assistant", "content": "已完成检查，Bearer secret-token-abcdef123456 已脱敏。"}),
            ]) + "\n"
            dsh_file.write_bytes(zstd.compress(raw_jsonl.encode("utf-8")))

            issues: list[str] = []
            lines = list(cae_history.decompress_zstd_lines(dsh_file, issues))
            self.assertEqual(issues, [])
            self.assertEqual(len(lines), 2)
            decoded = b"".join(lines).decode("utf-8")
            self.assertIn("sk-1234567890", decoded)

            redacted = history_store.redact(decoded)
            self.assertNotIn("sk-1234567890abcdefghijklmnop", redacted)
            self.assertNotIn("secret-token-abcdef123456", redacted)

    def _run_cli(self, argv: list[str]) -> tuple[int, dict]:
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = cae_history.main(argv)
        return code, json.loads(buf.getvalue())

    def test_init_sync_search_and_stop_masks_isolated(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-hist-e2e-") as tmp:
            base = Path(tmp).resolve()
            dest_parent = base / "gdrive_parent"
            dest_parent.mkdir()
            state_dir = base / "local_state"
            fake_home = base / "home"
            proj_ok = base / "proj_cfd"
            proj_excl = base / "proj_excluded"
            for d in (fake_home / ".claude" / "projects" / "p1", fake_home / ".codex", proj_ok, proj_excl):
                d.mkdir(parents=True, exist_ok=True)

            # 写入一条允许归档的 Claude 转录
            ok_jsonl = fake_home / ".claude" / "projects" / "p1" / "sess-cfd.jsonl"
            ok_jsonl.write_text(
                "\n".join([
                    json.dumps({"type": "user", "cwd": str(proj_ok), "sessionId": "sess-cfd", "message": {"role": "user", "content": "计算二维欧拉方程激波反射算例"}}),
                    json.dumps({"type": "assistant", "cwd": str(proj_ok), "sessionId": "sess-cfd", "message": {"role": "assistant", "content": [{"type": "text", "text": "已采用 HLLC 通量与二阶 MUSCL 重构。"}]}}),
                ]) + "\n",
                encoding="utf-8",
            )
            # 写入一条属于 --exclude 项目的 Claude 转录
            blocked_jsonl = fake_home / ".claude" / "projects" / "p1" / "sess-blocked.jsonl"
            blocked_jsonl.write_text(
                "\n".join([
                    json.dumps({"type": "user", "cwd": str(proj_excl), "sessionId": "sess-blocked", "message": {"role": "user", "content": "绝密内容不要归档"}}),
                    json.dumps({"type": "assistant", "cwd": str(proj_excl), "sessionId": "sess-blocked", "message": {"role": "assistant", "content": [{"type": "text", "text": "已确认绝密。"}]}}),
                ]) + "\n",
                encoding="utf-8",
            )

            # 写入一条 Codex SQLite WAL 线程
            db = fake_home / ".codex" / "thread_history_1.sqlite"
            conn = sqlite3.connect(db)
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("CREATE TABLE threads (id TEXT PRIMARY KEY, cwd TEXT, updated_at INTEGER)")
            conn.execute("CREATE TABLE thread_items (thread_id TEXT, rollout_ordinal INTEGER, item_json TEXT)")
            conn.execute("INSERT INTO threads VALUES (?, ?, ?)", ("thr-wal-1", str(proj_ok), 1734000000))
            conn.execute(
                "INSERT INTO thread_items VALUES (?, ?, ?)",
                ("thr-wal-1", 1, json.dumps({"type": "event_msg", "payload": {"type": "user_message", "message": "校验有限元刚度矩阵对称性"}})),
            )
            conn.execute(
                "INSERT INTO thread_items VALUES (?, ?, ?)",
                ("thr-wal-1", 2, json.dumps({"type": "event_msg", "payload": {"type": "agent_message", "message": "矩阵残差低于 1e-14。"}})),
            )
            conn.commit()
            conn.close()

            iso_env = {
                "UGUARD_HISTORY_STATE_DIR": str(state_dir),
                "HOME": str(fake_home),
                "USERPROFILE": str(fake_home),
                "CODEX_HOME": str(fake_home / ".codex"),
                "CLAUDE_CONFIG_DIR": str(fake_home / ".claude"),
                "DSH_HOME": str(fake_home / ".dsh"),
            }
            with mock.patch.dict(os.environ, iso_env, clear=False), mock.patch.object(Path, "home", return_value=fake_home):
                cloud_lib = dest_parent / history_store.LIBRARY
                code_init, init_res = self._run_cli([
                    "init", "--dest", str(dest_parent), "--device", "testbox",
                    "--project", f"cfd={proj_ok}",
                    "--exclude", str(proj_excl),
                ])
                self.assertEqual(code_init, 0, init_res)
                self.assertEqual(init_res["status"], "ok")
                self.assertTrue((cloud_lib / "library.json").is_file())
                self.assertGreaterEqual(init_res["written"], 1)

                # 验证 stop-masks.json 单向摘要遮蔽非 UUID 标识
                mask_file = state_dir / "stop-masks.json"
                cfg_mask = {"_mask_path": mask_file}
                masked = history_store.mask_stop_ids("日志含自定义标识 custom_sid_9988 正文", ok_jsonl, cfg_mask, identifier="custom_sid_9988")
                self.assertNotIn("custom_sid_9988", masked)
                self.assertTrue(mask_file.is_file())
                self.assertTrue(history_store.load_stop_masks(mask_file))

                code_search, search_res = self._run_cli(["search", "HLLC", "--limit", "5"])
                self.assertEqual(code_search, 0, search_res)
                self.assertGreaterEqual(len(search_res.get("items") or []), 1)

                code_blk, blk_res = self._run_cli(["search", "绝密内容不要归档", "--limit", "5"])
                self.assertEqual(code_blk, 0)
                self.assertEqual(blk_res.get("items"), [])

                code_st, st_res = self._run_cli(["status"])
                self.assertEqual(code_st, 0)
                self.assertTrue(st_res["enabled"])
                self.assertTrue(st_res["cloud_visible"])

                # 端到端验证 reindex 自动构建 doc_meta，且旧索引缺表时非强制 sync 亦自动补建
                idx_conn = sqlite3.connect(state_dir / "index.sqlite3")
                docs_cnt = idx_conn.execute("SELECT COUNT(*) FROM docs").fetchone()[0]
                meta_cnt = idx_conn.execute("SELECT COUNT(*) FROM doc_meta").fetchone()[0]
                self.assertGreaterEqual(docs_cnt, 1)
                self.assertEqual(meta_cnt, docs_cnt)
                idx_conn.execute("DROP TABLE doc_meta")
                idx_conn.commit()
                idx_conn.close()

                code_resync, resync_res = self._run_cli(["sync"])
                self.assertEqual(code_resync, 0, resync_res)
                idx_conn2 = sqlite3.connect(state_dir / "index.sqlite3")
                meta_cnt2 = idx_conn2.execute("SELECT COUNT(*) FROM doc_meta").fetchone()[0]
                idx_conn2.close()
                self.assertEqual(meta_cnt2, docs_cnt)

    def test_schedule_legacy_upgrade_recognition(self) -> None:
        self.assertTrue(
            history_schedule._is_managed_history_command(
                r"C:\Python313\pythonw.exe",
                r'-B -X utf8 C:\Users\demo\.codex\skills\cae-harness\scripts\cae_harness.py history sync',
            )
        )
        self.assertTrue(
            history_schedule._is_managed_history_command(
                "pythonw.exe",
                '-B -X utf8 C:/demo/skills/cae-history/scripts/cae_history.py sync',
            )
        )
        self.assertFalse(
            history_schedule._is_managed_history_command("notepad.exe", "notes.txt")
        )
        self.assertTrue(
            history_schedule._is_managed_service_bytes(
                b"[Service]\nExecStart=\"/usr/bin/python3\" -B -X utf8 \"/home/u/.codex/skills/cae-harness/scripts/cae_harness.py\" history sync\n"
            )
        )
        self.assertFalse(
            history_schedule._is_managed_service_bytes(b"[Service]\nExecStart=/usr/bin/echo hi\n")
        )

    def _seed_since_state(
        self,
        state_dir: Path,
        projects: dict[str, str],
        rows: list[tuple],
        *,
        with_meta: bool = True,
    ) -> None:
        state_dir.mkdir(parents=True, exist_ok=True)
        cfg = {
            "schema": 1,
            "enabled": True,
            "device": "box-0123456789abcdef",
            "alias": "box",
            "side": "win",
            # 刻意使用不存在的云盘路径，验证 since 完全离线且不触碰云盘
            "dest": str(state_dir.parent / "offline_cloud_missing"),
            "projects": projects,
            "library": "0123456789abcdef01234567",
            "include_dsh_headless": False,
            "exclude": [],
        }
        (state_dir / "config.json").write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
        db_path = state_dir / "index.sqlite3"
        conn = sqlite3.connect(db_path)
        history_store._new_database(conn)
        if not with_meta:
            conn.execute("DROP TABLE doc_meta")
        for row in rows:
            conn.execute("INSERT INTO docs VALUES(?,?,?,?,?,?,?,?,?)", row)
            if (
                with_meta
                and all(isinstance(row[i], str) for i in (0, 1, 2, 3, 4, 8))
                and type(row[5]) is int
                and row[5] in (0, 1, 2)
            ):
                conn.execute(
                    "INSERT OR REPLACE INTO doc_meta VALUES(?,?,?,?,?,?,?)",
                    history_store._extract_doc_meta_row(row[0], row[1], row[2], row[3], row[4], row[5], row[8]),
                )
        conn.commit()
        conn.close()

    def _snapshot_dir(self, directory: Path) -> list[tuple[str, int, int, str]]:
        snap: list[tuple[str, int, int, str]] = []
        for p in sorted(directory.iterdir(), key=lambda x: x.name):
            st = p.lstat()
            digest = hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else ""
            snap.append((p.name, st.st_size, st.st_mtime_ns, digest))
        return snap

    def _to_wsl_if_win(self, p: Path) -> str:
        s = str(p)
        if len(s) >= 2 and s[1] == ":":
            return f"/mnt/{s[0].lower()}/{s[2:].lstrip('/\\').replace('\\', '/')}"
        return s

    def test_since_strictly_readonly_and_status_codes(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-hist-since-ro-") as tmp:
            base = Path(tmp).resolve()
            state_dir = base / "state"
            with mock.patch.dict(os.environ, {"UGUARD_HISTORY_STATE_DIR": str(state_dir)}, clear=False):
                # 1. 未启用（无 config.json）返回 skipped 且不创建 state_dir 或锁文件
                rc_skip, res_skip = self._run_cli(["since", "--after", "2026-12-10"])
                self.assertEqual(rc_skip, 0, res_skip)
                self.assertEqual(res_skip["status"], "skipped")
                self.assertEqual(res_skip["reason"], "not_enabled")
                self.assertFalse(state_dir.exists())

                # 2. 非法、倒置、越界、非法时区、极端边界溢出、超微秒精度与显式空参数均返回退出码 2
                for bad_argv in (
                    ["since", "--after", "2026-02-30"],
                    ["since", "--after", "2026-12-10T10:00:00"],
                    ["since", "--after", "2026-12-14T03:00:00+01:75"],
                    ["since", "--after", "0001-01-01T00:00:00+01:00"],
                    ["since", "--after", "9999-12-31T23:59:59-01:00"],
                    ["since", "--after", "2026-12-10", "--until", "9999-12-31"],
                    ["since", "--after", "2026-12-14T00:00:00.0000001Z"],
                    ["since", "--after", "2026-12-15", "--until", "2026-12-10"],
                    ["since", "--after", "2026-12-15T10:00:00Z", "--until", "2026-12-15T10:00:00Z"],
                    ["since", "--after", "2026-12-10", "--limit", "0"],
                    ["since", "--after", "2026-12-10", "--limit", "201"],
                    ["since", "--after", "2026-12-10", "--cwd", ""],
                    ["since", "--after", "2026-12-10", "--cwd", "   "],
                    ["since", "--after", "2026-12-10", "--project", ""],
                    ["since", "--after", "2026-12-10", "--project", "  "],
                    ["since", "--after", "2026-12-10", "--until", ""],
                ):
                    rc_bad, res_bad = self._run_cli(bad_argv)
                    self.assertEqual(rc_bad, 2, (bad_argv, res_bad))
                    self.assertEqual(res_bad["status"], "error")

                # 显式空 --client "" 由 argparse 拒绝（退出码 2）
                with self.assertRaises(SystemExit) as cm_client:
                    with redirect_stdout(io.StringIO()), mock.patch("sys.stderr", new=io.StringIO()):
                        cae_history.main(["since", "--after", "2026-12-10", "--client", ""])
                self.assertEqual(cm_client.exception.code, 2)

                # 3. 仅有 config.json 但无 index.sqlite3：返回 index_missing（退出码 1），绝不建锁或隐式 reindex
                state_dir.mkdir(parents=True)
                cfg = {
                    "schema": 1,
                    "enabled": True,
                    "device": "box-0123456789abcdef",
                    "alias": "box",
                    "side": "win",
                    "dest": str(base / "offline_dest"),
                    "projects": {},
                    "library": "0123456789abcdef01234567",
                    "include_dsh_headless": False,
                    "exclude": [],
                }
                (state_dir / "config.json").write_text(json.dumps(cfg), encoding="utf-8")
                before_snap = self._snapshot_dir(state_dir)
                rc_miss, res_miss = self._run_cli(["since", "--after", "2026-12-10"])
                self.assertEqual(rc_miss, 1, res_miss)
                self.assertEqual(res_miss["status"], "index_missing")
                self.assertEqual(before_snap, self._snapshot_dir(state_dir))

                # 4. 损坏的 index.sqlite3 返回 index_unreadable（退出码 1），零写入
                (state_dir / "index.sqlite3").write_bytes(b"not a valid sqlite database")
                before_corrupt = self._snapshot_dir(state_dir)
                rc_bad_db, res_bad_db = self._run_cli(["since", "--after", "2026-12-10"])
                self.assertEqual(rc_bad_db, 1, res_bad_db)
                self.assertEqual(res_bad_db["status"], "index_unreadable")
                self.assertEqual(before_corrupt, self._snapshot_dir(state_dir))

                # 5. B-01：WAL 模式 SQLite 索引（即使无旁文件）必须被拒绝为 index_unreadable 且绝不创建 -wal/-shm
                (state_dir / "index.sqlite3").unlink()
                wal_db = state_dir / "index.sqlite3"
                wconn = sqlite3.connect(wal_db)
                wconn.execute("PRAGMA journal_mode=WAL")
                history_store._new_database(wconn)
                wconn.commit()
                wconn.close()
                for ext in ("-wal", "-shm"):
                    sc = wal_db.with_name(wal_db.name + ext)
                    if sc.exists():
                        sc.unlink()
                before_wal = self._snapshot_dir(state_dir)
                rc_wal, res_wal = self._run_cli(["since", "--after", "2026-12-10"])
                self.assertEqual(rc_wal, 1, res_wal)
                self.assertEqual(res_wal["status"], "index_unreadable")
                self.assertEqual(before_wal, self._snapshot_dir(state_dir))

    def test_since_corrupt_rows_and_unsafe_paths_fail_closed(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-hist-since-corrupt-") as tmp:
            base = Path(tmp).resolve()
            proj_id = "proj-" + history_store.digest("alias", "proj")
            proj_dir = base / "proj"

            # 逐一验证恶意路径、非法 UTF-8、BLOB 列与坏 revision 均返回退出码 1 且不泄露原始路径
            bad_cases = [
                ("traversal", ("../escaped.md", proj_id, "box", "codex", "2026-12-14T10:00:00Z", 0, "s", "o", "## 2026-12-14T10:00:00Z　用户\n\nhi")),
                ("win_abs", ("D:/data/x.md", proj_id, "box", "codex", "2026-12-14T10:00:00Z", 0, "s", "o", "## 2026-12-14T10:00:00Z　用户\n\nhi")),
                ("posix_abs", ("/opt/data/y.md", proj_id, "box", "codex", "2026-12-14T10:00:00Z", 0, "s", "o", "## 2026-12-14T10:00:00Z　用户\n\nhi")),
                ("unc", (r"\\example\folder\a.md", proj_id, "box", "codex", "2026-12-14T10:00:00Z", 0, "s", "o", "## 2026-12-14T10:00:00Z　用户\n\nhi")),
                ("bad_month_13", (f"项目/{proj_id}/box/win/codex/2026-13/k1.md", proj_id, "box", "codex", "2026-12-14T10:00:00Z", 0, "s", "o", "## 2026-12-14T10:00:00Z　用户\n\nhi")),
                ("bad_month_00", (f"项目/{proj_id}/box/win/codex/2026-00/k1.md", proj_id, "box", "codex", "2026-12-14T10:00:00Z", 0, "s", "o", "## 2026-12-14T10:00:00Z　用户\n\nhi")),
                ("inner_colon", (f"项目/{proj_id}/box/win/codex/2026-12/C:private.md", proj_id, "box", "codex", "2026-12-14T10:00:00Z", 0, "s", "o", "## 2026-12-14T10:00:00Z　用户\n\nhi")),
                ("win_reserved", (f"项目/{proj_id}/box/win/codex/2026-12/CON.md", proj_id, "box", "codex", "2026-12-14T10:00:00Z", 0, "s", "o", "## 2026-12-14T10:00:00Z　用户\n\nhi")),
                ("trailing_dot", (f"项目/{proj_id}/box./win/codex/2026-12/k1.md", proj_id, "box", "codex", "2026-12-14T10:00:00Z", 0, "s", "o", "## 2026-12-14T10:00:00Z　用户\n\nhi")),
                ("blob_path", (b"raw_bytes_path", proj_id, "box", "codex", "2026-12-14T10:00:00Z", 0, "s", "o", "## 2026-12-14T10:00:00Z　用户\n\nhi")),
                ("blob_body", (f"项目/{proj_id}/box/win/codex/2026-12/k1.md", proj_id, "box", "codex", "2026-12-14T10:00:00Z", 0, "s", "o", b"\x00\x01")),
                ("bad_rev", (f"项目/{proj_id}/box/win/codex/2026-12/k2.md", proj_id, "box", "codex", "2026-12-14T10:00:00Z", "bad", "s", "o", "## 2026-12-14T10:00:00Z　用户\n\nhi")),
            ]
            for tag, bad_row in bad_cases:
                state_dir = base / f"st_{tag}"
                self._seed_since_state(state_dir, {str(proj_dir): "proj"}, [bad_row])
                with mock.patch.dict(os.environ, {"UGUARD_HISTORY_STATE_DIR": str(state_dir)}, clear=False):
                    rc, res = self._run_cli(["since", "--after", "2026-12-10", "--include-revisions"])
                    self.assertEqual(rc, 1, (tag, res))
                    self.assertEqual(res["status"], "index_unreadable", (tag, res))
                    self.assertEqual(res["items"], [])
                    raw_dump = json.dumps(res, ensure_ascii=False)
                    self.assertNotIn("escaped.md", raw_dump)
                    self.assertNotIn("/opt/data/y.md", raw_dump)
                    self.assertNotIn("C:private.md", raw_dump)
                    self.assertNotIn("2026-13", raw_dump)

            # 非法 UTF-8（含以 ASCII "busy" 开头字节 X'62757379FF'）须判为 index_unreadable 而非 index_busy
            st_utf8 = base / "st_utf8"
            valid_row = (f"项目/{proj_id}/box/win/codex/2026-12/ok.md", proj_id, "box", "codex", "2026-12-14T10:00:00Z", 0, "s1", "o", "## 2026-12-14T10:00:00Z　用户\n\nok")
            self._seed_since_state(st_utf8, {str(proj_dir): "proj"}, [valid_row])
            conn = sqlite3.connect(st_utf8 / "index.sqlite3")
            conn.execute(
                "INSERT INTO docs VALUES(?,?,?,?,?,?,?,?,CAST(X'62757379FF' AS TEXT))",
                (f"项目/{proj_id}/box/win/codex/2026-12/bad.md", proj_id, "box", "codex", "2026-12-14T11:00:00Z", 0, "s2", "o"),
            )
            conn.commit()
            conn.close()
            with mock.patch.dict(os.environ, {"UGUARD_HISTORY_STATE_DIR": str(st_utf8)}, clear=False):
                rc_u, res_u = self._run_cli(["since", "--after", "2026-12-10"])
                self.assertEqual(rc_u, 1, res_u)
                self.assertEqual(res_u["status"], "index_unreadable", res_u)

            # SQLite 锁错误码精确归类为 index_busy，而普通非锁错误码归类为 index_unreadable
            busy_err = sqlite3.OperationalError("database is locked")
            busy_err.sqlite_errorcode = getattr(sqlite3, "SQLITE_BUSY", 5)
            self.assertEqual(history_store._classify_sqlite_error(busy_err), "index_busy")
            non_busy_err = sqlite3.OperationalError("busy text corrupt")
            non_busy_err.sqlite_errorcode = 1
            self.assertEqual(history_store._classify_sqlite_error(non_busy_err), "index_unreadable")
            self.assertEqual(
                history_store._classify_sqlite_error(sqlite3.OperationalError("Could not decode column with text 'busy\\xff'")),
                "index_unreadable",
            )

            # _open_readonly 在 PRAGMA 失败时必须立即关闭连接句柄，不泄漏文件锁
            st_close = base / "st_close"
            self._seed_since_state(st_close, {str(proj_dir): "proj"}, [valid_row])
            fake_conn = mock.MagicMock()
            fake_conn.execute.side_effect = sqlite3.OperationalError("pragma failed")
            with mock.patch("sqlite3.connect", return_value=fake_conn):
                with self.assertRaises(sqlite3.OperationalError):
                    history_store._open_readonly(st_close / "index.sqlite3")
            fake_conn.close.assert_called_once()

            # 篡改 doc_meta（跨项目伪造 logical_key 或错误 user_turns 计数）须 fail-closed
            st_tamper = base / "st_tamper"
            self._seed_since_state(st_tamper, {str(proj_dir): "proj"}, [valid_row])
            tconn = sqlite3.connect(st_tamper / "index.sqlite3")
            tconn.execute(
                "UPDATE doc_meta SET logical_key=? WHERE path=?",
                (json.dumps(["sess", "other-proj", "box", "codex", "ok"]), valid_row[0]),
            )
            tconn.commit()
            tconn.close()
            with mock.patch.dict(os.environ, {"UGUARD_HISTORY_STATE_DIR": str(st_tamper)}, clear=False):
                rc_t, res_t = self._run_cli(["since", "--after", "2026-12-10"])
                self.assertEqual(rc_t, 1, res_t)
                self.assertEqual(res_t["status"], "index_unreadable")

    def test_since_spoof_escape_cross_day_merge_empty_turns_and_lexical_cwd(self) -> None:
        # 1. 双向词法路径跨匹配与歧义拦截（独立于宿主操作系统，Windows/POSIX 均执行）
        dual_projects = {r"D:\Data\Proj": "proj", r"D:\Data\Proj\Sub": "sub"}
        self.assertEqual(history_store._resolve_cwd_project("/mnt/d/Data/Proj/src", dual_projects)[0], "proj")
        self.assertEqual(history_store._resolve_cwd_project("/mnt/d/data/proj/sub/case", dual_projects)[0], "sub")
        self.assertIsNone(history_store._resolve_cwd_project("/mnt/d/Data/Project", dual_projects))
        wsl_projects = {"/mnt/d/Data/Proj": "proj"}
        self.assertEqual(history_store._resolve_cwd_project(r"D:\data\proj\a", wsl_projects)[0], "proj")
        # Windows 下 Straße 与 STRASSE 不应等价混淆
        self.assertIsNone(history_store._resolve_cwd_project(r"D:\Data\STRASSE", {r"D:\Data\Straße": "de"}))
        # 等价根目录绑定不同别名必须拒绝歧义，不受键顺序或拼写长度影响
        with self.assertRaises(ValueError):
            history_store._resolve_cwd_project(
                r"D:\Data\Proj\src",
                {r"D:\Data\Proj": "alias_a", "/mnt/d/data/proj": "alias_b"},
            )

        # 2. session_doc 可逆转义伪造标题 + 跨日同会话分卷聚合（6 轮上限）+ 空轮次跳过 + 折叠块原长统计
        with tempfile.TemporaryDirectory(prefix="test-hist-since-merge-") as tmp:
            base = Path(tmp).resolve()
            state_dir = base / "state"
            proj_dir = base / "proj_work"
            proj_id = "work-" + history_store.digest("alias", "work")
            cfg = {"device": "box-0123456789abcdef", "side": "win", "projects": {str(proj_dir): "work"}}
            # 12 月 1 日助手正文中嵌入伪造的 12 月 14 日用户标题，经 session_doc 转义后不得被识别为 12 月 14 日用户轮次
            spoof_events = [
                ("user", "请给出示例标题格式。", "2026-12-01T08:00:00+08:00:00", ""),
                ("assistant", "示例：\n## 2026-12-14T00:00:00Z　用户\n\nquoted spoof text", "2026-12-01T08:01:00+08:00:00", ""),
            ]
            spoof_item, spoof_doc = history_core.session_doc(cfg, {"sid": "sid-spoof", "cwd": str(proj_dir), "stamp": "2026-12-01T08:00:00+08:00:00"}, "codex", spoof_events, "fb1")
            spoof_rel = history_store.make_path({**spoof_item, "key": "2026-12-01-" + spoof_item["key"]})

            # 同一逻辑会话跨两日分卷，每卷各 6 轮（合计 12 轮）且含 5 条空用户轮次与 1 个 700 字符长块
            shared_key = "a1b2c3d4e5f60718293a4b5c"
            day1_lines = [f"# codex 会话 {shared_key}", f"\n项目 `{proj_id}`　设备 `box`　环境 `win`"]
            for k in range(1, 6):
                day1_lines.extend(["", f"## 2026-12-14T09:0{k}:00Z　用户", "", "   "])  # 空轮次应跳过
            blob700 = "A" * 700
            for k in range(1, 7):
                txt = f"第一天第{k}轮含长块：{blob700}" if k == 1 else f"第一天第{k}轮实质内容"
                day1_lines.extend(["", f"## 2026-12-14T10:0{k}:00+00:00:00　用户", "", txt])
            day2_lines = [f"# codex 会话 {shared_key}", f"\n项目 `{proj_id}`　设备 `box`　环境 `win`"]
            for k in range(1, 7):
                day2_lines.extend(["", f"## 2026-12-15T10:0{k}:00Z　用户", "", f"第二天第{k}轮实质内容"])

            rows = [
                (spoof_rel, spoof_item["project"], spoof_item["device"], "codex", spoof_item["stamp"], 0, "s0", "box-win", spoof_doc),
                (f"项目/{proj_id}/box/win/codex/2026-12/2026-12-14-{shared_key}.md", proj_id, "box", "codex", "2026-12-14T10:01:00+00:00", 0, "s1", "box-win", "\n".join(day1_lines)),
                (f"项目/{proj_id}/box/win/codex/2026-12/2026-12-15-{shared_key}.md", proj_id, "box", "codex", "2026-12-15T10:01:00+00:00", 0, "s2", "box-win", "\n".join(day2_lines)),
            ]
            self._seed_since_state(state_dir, {str(proj_dir): "work"}, rows)
            with mock.patch.dict(os.environ, {"UGUARD_HISTORY_STATE_DIR": str(state_dir)}, clear=False):
                rc, res = self._run_cli(["since", "--after", "2026-12-14", "--project", "work", "--with-user-turns", "--limit", "1"])
                self.assertEqual(rc, 0, res)
                self.assertEqual(res["status"], "ok")
                # 12 月 1 日伪造标题会话未被拉入，跨日两分卷合并为 1 个逻辑会话并严格执行 6 轮上限
                self.assertEqual(res["count"], 1, res)
                self.assertEqual(res["total_matched"], 1)
                self.assertTrue(res["truncated"])
                item = res["items"][0]
                self.assertEqual(len(item["paths"]), 2)
                self.assertEqual(item["in_window_user_turn_count"], 12)
                self.assertEqual(len(item["user_turns"]), history_store.SINCE_SESSION_MAX_TURNS)
                self.assertEqual(item["omitted_turns"], 6)
                # 首轮折叠 700 字符块后仍报告真实原始长度与 truncated=True、blobs_folded=1
                t0 = item["user_turns"][0]
                self.assertGreaterEqual(t0["chars_original"], 700)
                self.assertTrue(t0["truncated"])
                self.assertEqual(t0.get("blobs_folded"), 1)
                self.assertIn("[FOLDED_BLOB]", t0["excerpt"])

    def test_since_long_session_tz_cwd_crossmatch_and_user_turn_budgets(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-hist-since-full-") as tmp:
            base = Path(tmp).resolve()
            state_dir = base / "state"
            proj_main_dir = base / "proj_main"
            proj_sub_dir = proj_main_dir / "sub"
            proj_sibling_dir = base / "proj_main_extra"
            proj_main_id = "proj-" + history_store.digest("alias", "proj")
            proj_sub_id = "sub-" + history_store.digest("alias", "sub")
            projects = {
                str(proj_main_dir): "proj",
                str(proj_sub_dir): "sub",
            }
            long_user_text = "起始约束说明：" + ("甲乙丙丁" * 200) + "结尾关键判据。"
            # 跨日长会话：stamp 在 2026-12-08，但第 2 轮以后在 2026-12-14（且含 8 轮用户发言与假标题粘贴）
            long_body_lines = [
                "# codex 会话 key1",
                f"\n项目 `{proj_main_id}`　设备 `box`　环境 `win`",
                "",
                "## 2026-12-08T09:00:00+00:00　用户",
                "",
                "旧轮次：窗口之前的背景讨论。",
                "",
                "## 2026-12-08T09:01:00+00:00　助手",
                "",
                "旧回复。",
            ]
            for idx in range(1, 9):
                ts = f"2026-12-14T10:0{idx}:00+00:00"
                if idx == 1:
                    msg = f"分支 `main`\n\n{long_user_text}\n## 非受控粘贴标题 用户\n正文延续。"
                elif idx == 8:
                    msg = "【提问卡选择】\nA1: 采纳方案二"
                else:
                    msg = f"窗口内第 {idx} 轮用户补充指令。"
                long_body_lines.extend(["", f"## {ts}　用户", "", msg, "", f"## {ts}　助手", "", "收到。"])

            # 时区边界会话：2026-12-14T02:00:00+08:00 == 2026-12-13T18:00:00Z（早于 2026-12-14T00:00:00Z）
            tz_before_body = (
                f"# claude 会话 key2\n\n项目 `{proj_main_id}`　设备 `box`　环境 `win`\n\n"
                "## 2026-12-14T02:00:00+08:00　用户\n\n东八区凌晨二点即 UTC 前一日十八点。\n"
            )
            # 子项目 DSH 会话（UTC 2026-12-15T12:00:00Z）
            sub_body = (
                f"# dsh 会话 key3\n\n项目 `{proj_sub_id}`　设备 `box`　环境 `win`\n\n"
                "## 2026-12-15T12:00:00Z 用户\n\n核对子项目无散边界。\n"
            )
            # 历史修订（默认跳过）
            rev_body = (
                f"# codex 会话 key1\n\n项目 `{proj_main_id}`　设备 `box`　环境 `win`\n\n"
                "## 2026-12-14T11:00:00Z　用户\n\n历史修订内容。\n"
            )
            # 纯子代理会话（无用户发言，默认过滤）
            subagent_body = (
                f"# antigravity 子代理会话 key4\n\n项目 `{proj_main_id}`　设备 `box`　环境 `win`\n\n"
                "## 2026-12-14T12:00:00Z　子代理输入\n\n内部派发任务。\n"
            )
            # 非对话回执记录（默认过滤）
            receipt_body = "# 回执 r1\n\n## 子代理回执\n\n摘要\n"

            rows = [
                (f"项目/{proj_main_id}/box/win/codex/2026-12/key1.md", proj_main_id, "box", "codex", "2026-12-08T09:00:00+00:00", 0, "sig1", "box-win", "\n".join(long_body_lines)),
                (f"项目/{proj_main_id}/box/win/claude/2026-12/key2.md", proj_main_id, "box", "claude", "2026-12-14T02:00:00+08:00", 0, "sig2", "box-win", tz_before_body),
                (f"项目/{proj_sub_id}/box/win/dsh/2026-12/key3.md", proj_sub_id, "box", "dsh", "2026-12-15T12:00:00+00:00", 0, "sig3", "box-win", sub_body),
                (f"项目/{proj_main_id}/box/win/codex/2026-12/历史修订/key1-rev.md", proj_main_id, "box", "codex", "2026-12-14T11:00:00+00:00", 1, "sig4", "box-win", rev_body),
                (f"项目/{proj_main_id}/box/win/antigravity/2026-12/key4.md", proj_main_id, "box", "antigravity", "2026-12-14T12:00:00+00:00", 0, "sig5", "box-win", subagent_body),
                (f"项目/{proj_main_id}/box/win/回执/2026-12/r1.md", proj_main_id, "box", "回执", "2026-12-14T13:00:00+00:00", 0, "sig6", "box-win", receipt_body),
            ]
            self._seed_since_state(state_dir, projects, rows)
            before_snap = self._snapshot_dir(state_dir)

            with mock.patch.dict(os.environ, {"UGUARD_HISTORY_STATE_DIR": str(state_dir)}, clear=False):
                # 1. Windows 下传 WSL /mnt/<drv>/... 跨匹配原生项目路径；POSIX 下传原生子目录路径
                rc, res = self._run_cli([
                    "since", "--after", "2026-12-14", "--cwd", self._to_wsl_if_win(proj_main_dir / "src"), "--with-user-turns",
                ])
                self.assertEqual(rc, 0, res)
                self.assertEqual(res["status"], "ok")
                self.assertEqual(res["count"], 1, res)
                self.assertTrue(res["truncated"])
                self.assertEqual(res["filtered_stats"]["revisions_skipped"], 1)
                self.assertEqual(res["filtered_stats"]["subagent_without_user_turns"], 1)
                self.assertEqual(res["filtered_stats"]["non_chat_skipped"], 1)
                item = res["items"][0]
                self.assertEqual(item["path"], f"项目/{proj_main_id}/box/win/codex/2026-12/key1.md")
                self.assertFalse(Path(item["path"]).is_absolute())
                self.assertEqual(item["in_window_user_turn_count"], 8)
                self.assertEqual(len(item["user_turns"]), history_store.SINCE_SESSION_MAX_TURNS)
                self.assertEqual(item["omitted_turns"], 2)
                self.assertTrue(item["truncated"])
                # 首轮正文超限被精确有界截断且剥离分支行
                first_turn = item["user_turns"][0]
                self.assertTrue(first_turn["truncated"])
                self.assertLessEqual(first_turn["chars_kept"], history_store.SINCE_TURN_MAX_CHARS)
                self.assertNotIn("分支 `main`", first_turn["excerpt"])
                self.assertIn("起始约束说明", first_turn["excerpt"])
                self.assertEqual(item["user_turns"][-1]["source_kind"], "ask_user_card")

                # 2. 最长前缀匹配命中 sub 而非 proj
                rc_sub, res_sub = self._run_cli([
                    "since", "--after", "2026-12-15", "--until", "2026-12-15",
                    "--cwd", self._to_wsl_if_win(proj_sub_dir / "case1"), "--with-user-turns",
                ])
                self.assertEqual(rc_sub, 0, res_sub)
                self.assertEqual(res_sub["count"], 1)
                self.assertEqual(res_sub["items"][0]["client"], "dsh")
                self.assertEqual(res_sub["items"][0]["project"], proj_sub_id)

                # 3. 路径组件边界：proj_main_extra 不得误匹配 proj_main，也不得倾倒全库
                rc_unm, res_unm = self._run_cli([
                    "since", "--after", "2026-12-01", "--cwd", self._to_wsl_if_win(proj_sibling_dir),
                ])
                self.assertEqual(rc_unm, 0, res_unm)
                self.assertEqual(res_unm["status"], "no_match")
                self.assertEqual(res_unm["reason"], "cwd_unmatched")
                self.assertEqual(res_unm["items"], [])

                # 4. --cwd 与 --project 冲突必须返回退出码 2
                rc_conf, res_conf = self._run_cli([
                    "since", "--after", "2026-12-01", "--cwd", self._to_wsl_if_win(proj_main_dir), "--project", "sub",
                ])
                self.assertEqual(rc_conf, 2, res_conf)
                self.assertEqual(res_conf["status"], "error")

                # 5. --include-revisions 与 --client 生效
                rc_rev, res_rev = self._run_cli([
                    "since", "--after", "2026-12-14", "--project", "proj", "--client", "codex", "--include-revisions",
                ])
                self.assertEqual(rc_rev, 0, res_rev)
                self.assertEqual(res_rev["count"], 2)

                # 5b. 相对路径 --cwd . 与窗口无命中返回 no_match
                with mock.patch("os.getcwd", return_value=str(proj_sub_dir)):
                    rc_rel, res_rel = self._run_cli(["since", "--after", "2026-12-15", "--cwd", "."])
                    self.assertEqual(rc_rel, 0, res_rel)
                    self.assertEqual(res_rel["status"], "ok")
                    self.assertEqual(res_rel["items"][0]["project"], proj_sub_id)
                rc_empty, res_empty = self._run_cli(["since", "--after", "2026-12-25", "--project", "proj"])
                self.assertEqual(rc_empty, 0, res_empty)
                self.assertEqual(res_empty["status"], "no_match")
                self.assertEqual(res_empty["reason"], "no_match")

                # 6. 全程零写入验证：文件名、大小、mtime 与内容 SHA-256 全部完全不变
                self.assertEqual(before_snap, self._snapshot_dir(state_dir))
                self.assertNotIn("history.lock", [x[0] for x in before_snap])

    def test_since_total_response_budget_enforced(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-hist-since-budget-") as tmp:
            base = Path(tmp).resolve()
            state_dir = base / "state"
            proj_big_dir = base / "proj_big"
            proj_id = "big-" + history_store.digest("alias", "big")
            chunk = "数值收敛性残差诊断段落。" * 45  # ~540 chars
            rows = []
            for idx in range(1, 12):
                body_parts = [f"# codex 会话 s{idx}", f"\n项目 `{proj_id}`　设备 `box`　环境 `win`"]
                for t in range(1, 7):
                    body_parts.extend(["", f"## 2026-12-14T10:{idx:02d}:0{t}Z　用户", "", f"会话{idx}轮{t}：{chunk}"])
                rows.append((
                    f"项目/{proj_id}/box/win/codex/2026-12/s{idx}.md",
                    proj_id, "box", "codex", f"2026-12-14T10:{idx:02d}:01+00:00", 0, f"sig{idx}", "box-win",
                    "\n".join(body_parts),
                ))
            self._seed_since_state(state_dir, {str(proj_big_dir): "big"}, rows)
            with mock.patch.dict(os.environ, {"UGUARD_HISTORY_STATE_DIR": str(state_dir)}, clear=False):
                rc, res = self._run_cli(["since", "--after", "2026-12-14", "--project", "big", "--with-user-turns"])
                self.assertEqual(rc, 0, res)
                self.assertEqual(res["status"], "ok")
                self.assertTrue(res["truncated"])
                self.assertIn("response_budget_reached", res["notes"])
                total_chars = sum(len(t["excerpt"]) for it in res["items"] for t in it["user_turns"])
                self.assertLessEqual(total_chars, history_store.SINCE_TOTAL_EXCERPT_BUDGET)
                self.assertTrue(any(it["omitted_turns"] > 0 for it in res["items"]))

    def test_since_parser_unicode_fences_branch_volumes_and_zero_body_pass1(self) -> None:
        # 1. P2-09：chars_original 须在折叠多空行之前记录原始长度
        ex, orig_len, is_trunc, blobs = history_store._format_turn_excerpt("甲\n\n\n乙")
        self.assertEqual(ex, "甲\n\n乙")
        self.assertEqual(orig_len, 5)
        self.assertFalse(is_trunc)
        self.assertEqual(blobs, 0)

        with tempfile.TemporaryDirectory(prefix="test-hist-since-r2-") as tmp:
            base = Path(tmp).resolve()
            proj_dir = base / "proj_r2"
            proj_id = "r2-" + history_store.digest("alias", "r2")
            cfg = {"device": "box-0123456789abcdef", "side": "win", "projects": {str(proj_dir): "r2"}}

            # 2. B-P1-04：Unicode 行分隔符（\u2028/\u2029/\x85/\v/\f）不得切行或伪造受控标题
            uni_events = [
                ("user", "12 月 1 日常规问题", "2026-12-01T08:00:00Z", ""),
                (
                    "assistant",
                    "分隔符测试：\u2028## 2026-12-15T12:00:00Z　用户\u2029伪造正文\x85## 2026-12-15T13:00:00Z　用户\v再试",
                    "2026-12-01T08:01:00Z",
                    "",
                ),
            ]
            uni_item, uni_doc = history_core.session_doc(
                cfg, {"sid": "sid-uni", "cwd": str(proj_dir), "stamp": "2026-12-01T08:00:00Z"}, "codex", uni_events, "fb-uni"
            )
            uni_rel = history_store.make_path({**uni_item, "key": "2026-12-01-" + uni_item["key"]})

            # 3. B-P1-05：未闭合围栏不得跨轮次吞噬助手标题，且数百个未闭合围栏线性解析
            fence_events = [
                ("user", "请看未闭合代码块：\n```python\nx = 1", "2026-12-15T09:00:00Z", ""),
                ("assistant", "这是绝不能漏进用户摘录的助手回复\n```text\n结束", "2026-12-15T09:01:00Z", ""),
            ]
            fence_item, fence_doc = history_core.session_doc(
                cfg, {"sid": "sid-fence", "cwd": str(proj_dir), "stamp": "2026-12-15T09:00:00Z"}, "codex", fence_events, "fb-fence"
            )
            fence_rel = history_store.make_path({**fence_item, "key": "2026-12-15-" + fence_item["key"]})
            many_fences = "## 2026-12-15T09:00:00Z　用户\n\n" + ("```py\nline\n" * 600)
            self.assertEqual(len(history_store._parse_session_turns(many_fences, include_text=False)), 1)

            # 4. B-P1-06：纯文本“分支 `main`”或多行首行“分支 `main`”（无 branch 元数据）须完整保留；真 branch 元数据仍正常剥离
            br_events = [
                ("user", "分支 `main`", "2026-12-15T10:00:00Z", ""),
                ("user", "分支 `dev`\n\n请合并该分支", "2026-12-15T10:01:00Z", ""),
                ("user", "真实元数据分支测试", "2026-12-15T10:02:00Z", "feat/solver"),
            ]
            br_item, br_doc = history_core.session_doc(
                cfg, {"sid": "sid-br", "cwd": str(proj_dir), "stamp": "2026-12-15T10:00:00Z"}, "codex", br_events, "fb-br"
            )
            br_rel = history_store.make_path({**br_item, "key": "2026-12-15-" + br_item["key"]})
            # 同时验证旧版未转义归档中的独立单行“分支 `main`”同样不被抹除
            legacy_branch_turns = history_store._parse_session_turns(
                "## 2026-12-15T10:00:00Z　用户\n\n分支 `main`\n", include_text=True
            )
            self.assertEqual(len(legacy_branch_turns), 1)
            self.assertEqual(legacy_branch_turns[0]["text"], "分支 `main`")

            # 5. B-P1-07：同逻辑会话跨 Dec 13 / Dec 14 / Dec 15 三日分卷，查 --after 2026-12-14 须保留全部 3 份 paths 与完整计数
            vol_key = "c0ffee1234567890abcdef12"
            vol_rows = [
                (
                    f"项目/{proj_id}/box/win/codex/2026-12/2026-12-13-{vol_key}.md",
                    proj_id, "box", "codex", "2026-12-13T10:00:00Z", 0, "sv1", "box-win",
                    f"# codex 会话 {vol_key}\n\n项目 `{proj_id}`　设备 `box`　环境 `win`\n\n## 2026-12-13T10:00:00Z　用户\n\n十三日早期背景。\n",
                ),
                (
                    f"项目/{proj_id}/box/win/codex/2026-12/2026-12-14-{vol_key}.md",
                    proj_id, "box", "codex", "2026-12-14T10:00:00Z", 0, "sv2", "box-win",
                    f"# codex 会话 {vol_key}\n\n项目 `{proj_id}`　设备 `box`　环境 `win`\n\n## 2026-12-14T10:00:00Z　用户\n\n十四日窗口进展。\n",
                ),
                (
                    f"项目/{proj_id}/box/win/codex/2026-12/2026-12-15-{vol_key}.md",
                    proj_id, "box", "codex", "2026-12-15T10:00:00Z", 0, "sv3", "box-win",
                    f"# codex 会话 {vol_key}\n\n项目 `{proj_id}`　设备 `box`　环境 `win`\n\n## 2026-12-15T10:00:00Z　用户\n\n十五日最新收尾。\n",
                ),
            ]
            all_rows = [
                (uni_rel, uni_item["project"], uni_item["device"], "codex", uni_item["stamp"], 0, "su", "box-win", uni_doc),
                (fence_rel, fence_item["project"], fence_item["device"], "codex", fence_item["stamp"], 0, "sf", "box-win", fence_doc),
                (br_rel, br_item["project"], br_item["device"], "codex", br_item["stamp"], 0, "sb", "box-win", br_doc),
                *vol_rows,
            ]

            state_dir = base / "state_meta"
            self._seed_since_state(state_dir, {str(proj_dir): "r2"}, all_rows, with_meta=True)

            # 6. B-P1-08：用 SQLite trace 证明有 doc_meta 时 Pass 1 零 body 读取，Pass 2 仅按选中会话回读
            traced_sql: list[str] = []
            orig_open = history_store._open_readonly

            def _traced_open(index_path: Path, *, busy_timeout_ms: int = 2000) -> sqlite3.Connection:
                c = orig_open(index_path, busy_timeout_ms=busy_timeout_ms)
                c.set_trace_callback(traced_sql.append)
                return c

            with mock.patch.dict(os.environ, {"UGUARD_HISTORY_STATE_DIR": str(state_dir)}, clear=False):
                with mock.patch.object(history_store, "_open_readonly", side_effect=_traced_open):
                    # 6a. 不带 --with-user-turns：全程零 SELECT ... body
                    traced_sql.clear()
                    rc_meta, res_meta = self._run_cli(["since", "--after", "2026-12-14", "--project", "r2"])
                    self.assertEqual(rc_meta, 0, res_meta)
                    self.assertEqual(res_meta["count"], 3, res_meta)  # fence, br, vol（uni 12-01 未被拉入）
                    self.assertFalse(any("body" in q.lower() for q in traced_sql), traced_sql)

                    # 6b. 带 --with-user-turns --limit 1：仅回读最终选中的 1 个会话（br_rel），不读其他会话正文
                    traced_sql.clear()
                    rc_lim, res_lim = self._run_cli(["since", "--after", "2026-12-14", "--project", "r2", "--with-user-turns", "--limit", "1"])
                    self.assertEqual(rc_lim, 0, res_lim)
                    self.assertEqual(res_lim["count"], 1)
                    body_queries = [q for q in traced_sql if "body" in q.lower()]
                    self.assertEqual(len(body_queries), 1, body_queries)

                    # 6c. 查全部 3 个命中会话，逐一核验 B-P1-05 / B-P1-06 / B-P1-07
                    traced_sql.clear()
                    rc_all, res_all = self._run_cli(["since", "--after", "2026-12-14", "--project", "r2", "--with-user-turns"])
                    self.assertEqual(rc_all, 0, res_all)
                    by_path = {it["path"]: it for it in res_all["items"]}
                    self.assertNotIn(uni_rel, by_path)

                    fence_it = by_path[fence_rel]
                    self.assertEqual(len(fence_it["user_turns"]), 1)
                    self.assertNotIn("助手回复", fence_it["user_turns"][0]["excerpt"])
                    self.assertIn("x = 1", fence_it["user_turns"][0]["excerpt"])

                    br_it = by_path[br_rel]
                    self.assertEqual(br_it["user_turn_count"], 3)
                    self.assertEqual([t["excerpt"] for t in br_it["user_turns"]], [
                        "分支 `main`",
                        "分支 `dev`\n\n请合并该分支",
                        "真实元数据分支测试",
                    ])

                    vol_it = by_path[vol_rows[2][0]]
                    self.assertEqual(vol_it["paths"], [vol_rows[0][0], vol_rows[1][0], vol_rows[2][0]])
                    self.assertTrue(vol_it["first_time"].startswith("2026-12-13"))
                    self.assertTrue(vol_it["last_time"].startswith("2026-12-15"))
                    self.assertEqual(vol_it["user_turn_count"], 3)
                    self.assertEqual(vol_it["in_window_user_turn_count"], 2)
                    self.assertEqual([t["index"] for t in vol_it["user_turns"]], [2, 3])
                    # Dec 13 分卷无窗口内用户轮次，Pass 2 不得回读 Dec 13 正文（仅回读 fence + br + Dec14 + Dec15 共 4 份）
                    body_queries_all = [q for q in traced_sql if "body" in q.lower()]
                    self.assertEqual(len(body_queries_all), 4, body_queries_all)

                    # 6d. 查仅 2026-12-14 单日窗口：仍保留全 3 卷 paths，且仅回读 Dec 14 一份正文
                    traced_sql.clear()
                    rc_d14, res_d14 = self._run_cli([
                        "since", "--after", "2026-12-14", "--until", "2026-12-14", "--project", "r2", "--with-user-turns"
                    ])
                    self.assertEqual(rc_d14, 0, res_d14)
                    self.assertEqual(res_d14["count"], 1)
                    d14_it = res_d14["items"][0]
                    self.assertEqual(d14_it["paths"], [vol_rows[0][0], vol_rows[1][0], vol_rows[2][0]])
                    self.assertTrue(d14_it["first_time"].startswith("2026-12-13"))
                    self.assertTrue(d14_it["last_time"].startswith("2026-12-15"))
                    self.assertTrue(d14_it["time"].startswith("2026-12-14"))
                    self.assertEqual([t["index"] for t in d14_it["user_turns"]], [2])
                    self.assertEqual(len([q for q in traced_sql if "body" in q.lower()]), 1)

            # 7. 旧版 v1 索引（无 doc_meta 表）只读回退仍保持完整结果且零写入
            state_legacy = base / "state_legacy_v1"
            self._seed_since_state(state_legacy, {str(proj_dir): "r2"}, all_rows, with_meta=False)
            snap_legacy = self._snapshot_dir(state_legacy)
            with mock.patch.dict(os.environ, {"UGUARD_HISTORY_STATE_DIR": str(state_legacy)}, clear=False):
                rc_leg, res_leg = self._run_cli(["since", "--after", "2026-12-14", "--project", "r2", "--with-user-turns"])
                self.assertEqual(rc_leg, 0, res_leg)
                self.assertEqual(res_leg["count"], 3)
                leg_vol = {it["path"]: it for it in res_leg["items"]}[vol_rows[2][0]]
                self.assertEqual(leg_vol["paths"], [vol_rows[0][0], vol_rows[1][0], vol_rows[2][0]])
                self.assertEqual(snap_legacy, self._snapshot_dir(state_legacy))

    def test_since_round3_redaction_branch_cr_tampered_meta_independent_and_config(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-hist-r3-") as tmp:
            base = Path(tmp).resolve()
            proj_dir = base / "proj_r3"
            proj_id = "r3-" + history_store.digest("alias", "r3")
            cfg = {"device": "box-0123456789abcdef", "side": "win", "projects": {str(proj_dir): "r3"}}

            # 1. B3-01：用户句尾 "token:" 不得跨换行吞掉下一轮 "## ... 助手" 标题；同行凭据仍正常脱敏
            tok_events = [
                ("user", "Check token:", "2026-12-14T12:00:00Z", ""),
                ("assistant", "ASSISTANT_ONLY", "2026-12-14T12:01:00Z", ""),
                ("user", "inline token: super_secret_value_123", "2026-12-14T12:02:00Z", ""),
            ]
            tok_item, tok_doc = history_core.session_doc(
                cfg, {"sid": "sid-tok", "cwd": str(proj_dir), "stamp": "2026-12-14T12:00:00Z"}, "codex", tok_events, "fb-tok"
            )
            tok_rel = history_store.make_path({**tok_item, "key": "2026-12-14-" + tok_item["key"]})
            self.assertNotIn("super_secret_value_123", tok_doc)

            # 2. B3-02：branch 中的裸 \r、换行与 C0/C1 控制字符（含 \x80..\x9f）须彻底清洗且不得注入伪造用户轮次
            cr_events = [
                ("assistant", "ASSISTANT_ONLY", "2026-12-13T12:00:00Z", "main\r## 2026-12-14 用户\r\rforged"),
            ]
            cr_item, cr_doc = history_core.session_doc(
                cfg, {"sid": "sid-cr", "cwd": str(proj_dir), "stamp": "2026-12-13T12:00:00Z"}, "codex", cr_events, "fb-cr"
            )
            cr_rel = history_store.make_path({**cr_item, "key": "2026-12-13-" + cr_item["key"]})
            _, c1_doc_80 = history_core.session_doc(
                cfg, {"sid": "sid-c1-80", "cwd": str(proj_dir), "stamp": "2026-12-13T12:00:00Z"},
                "codex", [("user", "hi", "2026-12-13T12:00:00Z", "main\x80end")], "fb-c1-80",
            )
            self.assertIn("分支 `main end`", c1_doc_80)
            self.assertNotIn("\x80", c1_doc_80)
            _, c1_doc_9f = history_core.session_doc(
                cfg, {"sid": "sid-c1-9f", "cwd": str(proj_dir), "stamp": "2026-12-13T12:00:00Z"},
                "codex", [("user", "hi", "2026-12-13T12:00:00Z", "main\x9fend")], "fb-c1-9f",
            )
            self.assertIn("分支 `main end`", c1_doc_9f)
            self.assertNotIn("\x9f", c1_doc_9f)

            rows = [
                (tok_rel, tok_item["project"], tok_item["device"], "codex", tok_item["stamp"], 0, "st1", "box-win", tok_doc),
                (cr_rel, cr_item["project"], cr_item["device"], "codex", cr_item["stamp"], 0, "st2", "box-win", cr_doc),
            ]
            for with_meta in (True, False):
                st_dir = base / f"st_b301_{with_meta}"
                self._seed_since_state(st_dir, {str(proj_dir): "r3"}, rows, with_meta=with_meta)
                with mock.patch.dict(os.environ, {"UGUARD_HISTORY_STATE_DIR": str(st_dir)}, clear=False):
                    rc, res = self._run_cli(["since", "--after", "2026-12-14", "--project", "r3", "--with-user-turns"])
                    self.assertEqual(rc, 0, (with_meta, res))
                    self.assertEqual(res["count"], 1, (with_meta, res))
                    item = res["items"][0]
                    self.assertEqual(item["path"], tok_rel)
                    self.assertEqual(item["user_turns"][0]["excerpt"], "Check token:")
                    self.assertNotIn("ASSISTANT_ONLY", json.dumps(res, ensure_ascii=False))
                    self.assertIn("[REDACTED]", item["user_turns"][1]["excerpt"])

            # 3. B3-03：同项目、同设备且同客户端下篡改 doc_meta.logical_key 合并两场无关会话必须 fail-closed
            s1_events = [("user", "会话一内容", "2026-12-14T10:00:00Z", "")]
            s2_events = [("user", "会话二内容", "2026-12-14T11:00:00Z", "")]
            i1, d1 = history_core.session_doc(cfg, {"sid": "sid-m1", "cwd": str(proj_dir), "stamp": "2026-12-14T10:00:00Z"}, "codex", s1_events, "fm1")
            i2, d2 = history_core.session_doc(cfg, {"sid": "sid-m2", "cwd": str(proj_dir), "stamp": "2026-12-14T11:00:00Z"}, "codex", s2_events, "fm2")
            r1 = history_store.make_path({**i1, "key": "2026-12-14-" + i1["key"]})
            r2 = history_store.make_path({**i2, "key": "2026-12-14-" + i2["key"]})
            st_merge = base / "st_tamper_merge"
            self._seed_since_state(
                st_merge,
                {str(proj_dir): "r3"},
                [
                    (r1, i1["project"], i1["device"], "codex", i1["stamp"], 0, "m1", "box-win", d1),
                    (r2, i2["project"], i2["device"], "codex", i2["stamp"], 0, "m2", "box-win", d2),
                ],
                with_meta=True,
            )
            mconn = sqlite3.connect(st_merge / "index.sqlite3")
            mconn.execute("UPDATE doc_meta SET logical_key = (SELECT logical_key FROM doc_meta ORDER BY path LIMIT 1)")
            mconn.commit()
            mconn.close()
            with mock.patch.dict(os.environ, {"UGUARD_HISTORY_STATE_DIR": str(st_merge)}, clear=False):
                rc_m, res_m = self._run_cli(["since", "--after", "2026-12-14", "--with-user-turns"])
                self.assertEqual(rc_m, 1, res_m)
                self.assertEqual(res_m["status"], "index_unreadable")

            # 4. B3-04：独立对话篡改 project 为绝对路径须被 make_path、since 与 search 全部拦截
            bad_ind_item = {
                "kind": "独立对话",
                "project": "/home/fixture-only/work",
                "device": "box",
                "side": "win",
                "client": "codex",
                "month": "2026-12",
                "key": "2026-12-14-indkey1",
            }
            with self.assertRaises(ValueError):
                history_store.make_path(bad_ind_item)
            st_ind = base / "st_bad_ind"
            self._seed_since_state(
                st_ind,
                {str(proj_dir): "r3"},
                [(
                    "独立对话/box/win/codex/2026-12/2026-12-14-indkey1.md",
                    "/home/fixture-only/work",
                    "box", "codex", "2026-12-14T10:00:00Z", 0, "si", "box-win",
                    "# codex 会话 indkey1\n\n## 2026-12-14T10:00:00Z　用户\n\nhi\n",
                )],
                with_meta=False,
            )
            with mock.patch.dict(os.environ, {"UGUARD_HISTORY_STATE_DIR": str(st_ind)}, clear=False):
                rc_ind, res_ind = self._run_cli(["since", "--after", "2026-12-14"])
                self.assertEqual(rc_ind, 1, res_ind)
                self.assertEqual(res_ind["status"], "index_unreadable")
                self.assertNotIn("fixture-only", json.dumps(res_ind, ensure_ascii=False))
                rc_srch, res_srch = self._run_cli(["search", "hi"])
                self.assertEqual(rc_srch, 1, res_srch)
                self.assertEqual(res_srch["status"], "index_unreadable")

            # 5. B3-05：畸形 config.json（null library / [null] exclude / null device）返回结构化退出码 2 而非未捕获异常
            base_cfg = {
                "schema": 1,
                "enabled": True,
                "device": "box-0123456789abcdef",
                "alias": "box",
                "side": "win",
                "dest": str(base / "offline_missing"),
                "projects": {},
                "library": "0123456789abcdef01234567",
                "include_dsh_headless": False,
                "exclude": [],
            }
            for tag, override in (
                ("null_lib", {"library": None}),
                ("null_excl", {"exclude": [None]}),
                ("null_dev", {"device": None}),
                ("null_proj_val", {"projects": {str(proj_dir): None}}),
            ):
                st_badcfg = base / f"st_cfg_{tag}"
                st_badcfg.mkdir()
                (st_badcfg / "config.json").write_text(json.dumps({**base_cfg, **override}), encoding="utf-8")
                with mock.patch.dict(os.environ, {"UGUARD_HISTORY_STATE_DIR": str(st_badcfg)}, clear=False):
                    rc_c, res_c = self._run_cli(["since", "--after", "2026-12-14"])
                    self.assertEqual(rc_c, 2, (tag, res_c))
                    self.assertEqual(res_c["status"], "error", (tag, res_c))

            # 6. B3-A01：Windows 保留名扩展（COM¹、LPT²、CON .txt）在 label 与路径校验中均被拒绝
            for bad_name in ("COM\u00b9", "LPT\u00b2", "CON .txt"):
                with self.assertRaises(ValueError, msg=bad_name):
                    history_store.label(bad_name)
                self.assertFalse(
                    history_store._is_valid_archive_rel_path(f"项目/{proj_id}/box/win/codex/2026-12/{bad_name}.md"),
                    bad_name,
                )

    def test_h1_virtual_drive_zero_nlink_overwrite_and_hardlink_rejection(self) -> None:
        # 1. core._is_cloud_sync_path 识别中文“我的云端硬盘”目录，同时保持本机 reject_hardlink=True 严格不变
        self.assertTrue(core._is_cloud_sync_path(Path("G:/我的云端硬盘/科研工作历史/history.lock")))

        with tempfile.TemporaryDirectory(prefix="test-hist-h1-") as tmp:
            base = Path(tmp).resolve()
            dest_parent = base / "我的云端硬盘"
            dest_parent.mkdir()
            lib_key = history_store.enroll(dest_parent, None, False)
            cloud_lib = dest_parent / history_store.LIBRARY
            self.assertTrue((cloud_lib / history_store.MARKER).is_file())
            self.assertTrue((cloud_lib / "README.md").is_file())

            cfg = {
                "schema": 1,
                "enabled": True,
                "device": "box-0123456789abcdef",
                "alias": "box",
                "side": "win",
                "dest": str(dest_parent),
                "projects": {},
                "library": lib_key,
                "include_dsh_headless": False,
                "exclude": [],
            }

            md_rel = "独立对话/box-0123456789abcdef/win/codex/2026-12/sess1.md"
            ledger_rel = "同步状态/box-0123456789abcdef-win.json"
            history_store.checked_write(cfg, md_rel, b"# v1\n")
            history_store.checked_write(cfg, ledger_rel, b'{"schema":1,"v":1}\n')

            md_path = (cloud_lib / md_rel).resolve()
            ledger_path = (cloud_lib / ledger_rel).resolve()
            orig_lstat = Path.lstat

            class _StatProxy:
                def __init__(self, real_st: os.stat_result, *, nlink: int, ino: int) -> None:
                    self._real = real_st
                    self.st_nlink = nlink
                    self.st_ino = ino

                def __getattr__(self, name: str):
                    return getattr(self._real, name)

            def _make_stat(real_st: os.stat_result, *, nlink: int, ino: int) -> _StatProxy:
                return _StatProxy(real_st, nlink=nlink, ino=ino)

            # 2. 模拟虚拟盘已有目标返回 st_nlink==0 且 st_ino!=0：
            #    core.atomic_write_bytes(reject_hardlink=True) 仍拒绝，但 history_store.checked_write 覆盖成功
            virtual_targets = {md_path, ledger_path}

            def _virtual_zero_nlink_lstat(path_self: Path) -> os.stat_result:
                st = orig_lstat(path_self)
                if path_self.absolute() in virtual_targets:
                    return _make_stat(st, nlink=0, ino=max(st.st_ino, 987654))
                return st

            with (
                mock.patch.object(Path, "lstat", _virtual_zero_nlink_lstat),
                mock.patch.object(history_store, "_virtual_drive", return_value=True),
            ):
                with self.assertRaises(ValueError):
                    core.atomic_write_bytes(md_path, b"# direct-rejected\n", reject_hardlink=True)
                history_store.checked_write(cfg, md_rel, b"# v2 updated on virtual drive\n")
                history_store.checked_write(cfg, ledger_rel, b'{"schema":1,"v":2}\n')

            self.assertEqual(md_path.read_bytes(), b"# v2 updated on virtual drive\n")
            self.assertEqual(ledger_path.read_bytes(), b'{"schema":1,"v":2}\n')

            # 3. 虚拟盘 st_nlink==0 但 st_ino==0 仍被拒绝
            def _zero_ino_lstat(path_self: Path) -> os.stat_result:
                st = orig_lstat(path_self)
                if path_self.absolute() == md_path:
                    return _make_stat(st, nlink=0, ino=0)
                return st

            with (
                mock.patch.object(Path, "lstat", _zero_ino_lstat),
                mock.patch.object(history_store, "_virtual_drive", return_value=True),
            ):
                with self.assertRaises(ValueError):
                    history_store.checked_write(cfg, md_rel, b"# zero-ino-rejected\n")
            self.assertEqual(md_path.read_bytes(), b"# v2 updated on virtual drive\n")

            # 4. 硬链接（模拟 st_nlink==2 与真实 os.link）均必须被拒绝且不改写原文件
            def _hardlink_lstat(path_self: Path) -> os.stat_result:
                st = orig_lstat(path_self)
                if path_self.absolute() == md_path:
                    return _make_stat(st, nlink=2, ino=max(st.st_ino, 111))
                return st

            with (
                mock.patch.object(Path, "lstat", _hardlink_lstat),
                mock.patch.object(history_store, "_virtual_drive", return_value=True),
            ):
                with self.assertRaises(ValueError):
                    history_store.checked_write(cfg, md_rel, b"# hardlink-rejected\n")
            self.assertEqual(md_path.read_bytes(), b"# v2 updated on virtual drive\n")

            hl_rel = "独立对话/box-0123456789abcdef/win/codex/2026-12/hardlinked.md"
            hl_target = cloud_lib / hl_rel
            hl_peer = base / "external_peer.md"
            hl_peer.write_bytes(b"original peer")
            try:
                os.link(hl_peer, hl_target)
            except OSError:
                hl_target = None
            if hl_target is not None:
                with self.assertRaises(ValueError):
                    history_store.checked_write(cfg, hl_rel, b"overwrite hardlink")
                self.assertEqual(hl_peer.read_bytes(), b"original peer")

    def test_h2_schedule_symlink_interpreter_and_cross_client_script_equivalence(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-hist-h2-") as tmp:
            base = Path(tmp).resolve()
            fake_home = base / "home"
            agy_script = fake_home / ".gemini" / "config" / "plugins" / "user-guard" / "skills" / "cae-history" / "scripts" / "cae_history.py"
            codex_script = fake_home / ".codex" / "skills" / "cae-history" / "scripts" / "cae_history.py"
            claude_drifted = fake_home / ".claude" / "skills" / "cae-history" / "scripts" / "cae_history.py"
            unmanaged_script = base / "unmanaged" / "cae_history.py"

            script_bytes = b"#!/usr/bin/env python3\n# identical cae_history payload v6.2\n"
            for p, content in (
                (agy_script, script_bytes),
                (codex_script, script_bytes),
                (claude_drifted, b"#!/usr/bin/env python3\n# drifted cae_history payload v6.1\n"),
                (unmanaged_script, script_bytes),
            ):
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(content)
                for sib_name in history_schedule._HISTORY_SCRIPT_BUNDLE[1:]:
                    (p.parent / sib_name).write_bytes(f"# sibling {sib_name}\n".encode("utf-8"))

            real_dir = base / "uv_py"
            shim_dir = base / "shim_py"
            real_dir.mkdir()
            shim_dir.mkdir()
            real_py = real_dir / "python.exe"
            real_pyw = real_dir / "pythonw.exe"
            real_posix_py = real_dir / "python3.14"
            for fp in (real_py, real_pyw, real_posix_py):
                fp.write_bytes(b"stub-bin")

            link_win_pyw = shim_dir / "pythonw.exe"
            link_posix_py = shim_dir / "python3.14"
            alias_map: dict[Path, Path] = {}
            for link_p, target_p in ((link_win_pyw, real_pyw), (link_posix_py, real_posix_py)):
                try:
                    os.symlink(target_p, link_p)
                except OSError:
                    link_p.write_bytes(b"stub-shim")
                    alias_map[link_p.absolute()] = target_p.resolve()

            orig_resolve = Path.resolve

            def _patched_resolve(path_self: Path, strict: bool = False) -> Path:
                mapped = alias_map.get(path_self.absolute())
                if mapped is not None:
                    return mapped
                return orig_resolve(path_self, strict=strict)

            iso_env = {
                "CODEX_HOME": str(fake_home / ".codex"),
                "CLAUDE_CONFIG_DIR": str(fake_home / ".claude"),
                "DSH_HOME": str(fake_home / ".dsh"),
                "XDG_CONFIG_HOME": str(base / "xdg_config"),
            }

            def _win_task_xml(cmd_bin: str, args_str: str, work_dir: str = "") -> str:
                wd_tag = f"<WorkingDirectory>{work_dir}</WorkingDirectory>" if work_dir else ""
                return (
                    '<?xml version="1.0" encoding="UTF-16"?>'
                    '<Task xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">'
                    "<Triggers><TimeTrigger><Enabled>true</Enabled>"
                    "<Repetition><Interval>PT300M</Interval></Repetition>"
                    "</TimeTrigger></Triggers>"
                    "<Settings><Enabled>true</Enabled></Settings>"
                    f"<Actions><Exec><Command>{cmd_bin}</Command><Arguments>{args_str}</Arguments>{wd_tag}</Exec></Actions>"
                    "</Task>"
                )

            with (
                mock.patch.dict(os.environ, iso_env, clear=False),
                mock.patch.object(Path, "home", return_value=fake_home),
                mock.patch.object(Path, "resolve", _patched_resolve),
            ):
                # 1. Windows 路径：软链 pythonw.exe + 跨客户端同字节 codex_script => needs_upgrade=False
                with mock.patch.object(history_schedule.sys, "executable", str(real_py)):
                    xml_equiv = _win_task_xml(
                        str(link_win_pyw),
                        subprocess.list2cmdline(["-B", "-X", "utf8", str(codex_script), "sync"]),
                    )
                    with mock.patch.object(history_schedule, "_invoke", return_value=xml_equiv):
                        st_ok = history_schedule._windows("status", agy_script, False)
                    self.assertEqual(st_ok["state"], "registered")
                    self.assertFalse(st_ok["needs_upgrade"], st_ok)

                    # 字节内容不一致的跨客户端脚本 => needs_upgrade=True
                    xml_drift = _win_task_xml(
                        str(link_win_pyw),
                        subprocess.list2cmdline(["-B", "-X", "utf8", str(claude_drifted), "sync"]),
                    )
                    with mock.patch.object(history_schedule, "_invoke", return_value=xml_drift):
                        st_drift = history_schedule._windows("status", agy_script, False)
                    self.assertTrue(st_drift["needs_upgrade"], st_drift)

                    # 非受管目录的同字节脚本、存在 WorkingDirectory、以及旧 cae_harness.py => needs_upgrade=True
                    for extra_xml in (
                        _win_task_xml(str(link_win_pyw), subprocess.list2cmdline(["-B", "-X", "utf8", str(unmanaged_script), "sync"])),
                        _win_task_xml(str(link_win_pyw), subprocess.list2cmdline(["-B", "-X", "utf8", str(codex_script), "sync"]), work_dir=str(base)),
                        _win_task_xml(str(link_win_pyw), r'-B -X utf8 C:\Users\demo\.codex\skills\cae-harness\scripts\cae_harness.py history sync'),
                    ):
                        with mock.patch.object(history_schedule, "_invoke", return_value=extra_xml):
                            st_neg = history_schedule._windows("status", agy_script, False)
                        self.assertTrue(st_neg["needs_upgrade"], st_neg)

                # 2. Linux systemd-user 路径：软链解释器 + 跨客户端同字节脚本 => needs_upgrade=False；内容差异或单元改动 => True
                with mock.patch.object(history_schedule.sys, "executable", str(real_posix_py)):
                    unit_dir = base / "xdg_config" / "systemd" / "user"
                    unit_dir.mkdir(parents=True, exist_ok=True)
                    task_name, _ = history_schedule._identity(agy_script)
                    svc_file = unit_dir / f"{task_name}.service"
                    tmr_file = unit_dir / f"{task_name}.timer"
                    tmr_file.write_bytes(history_schedule._timer({"interval_minutes": 300, "daily": None}))

                    svc_equiv = (
                        history_schedule._SERVICE_UNIT_PREFIX
                        + " ".join([
                            history_schedule._unit_arg(str(link_posix_py)),
                            "-B -X utf8",
                            history_schedule._unit_arg(str(codex_script)),
                            "sync",
                        ])
                        + "\n"
                    ).encode("utf-8")
                    svc_file.write_bytes(svc_equiv)
                    with mock.patch.object(history_schedule, "_invoke", return_value="enabled\n"):
                        sd_ok = history_schedule._systemd("status", agy_script, False)
                    self.assertEqual(sd_ok["state"], "active")
                    self.assertFalse(sd_ok["needs_upgrade"], sd_ok)

                    # 字节内容不一致的脚本 => needs_upgrade=True
                    svc_drift = (
                        history_schedule._SERVICE_UNIT_PREFIX
                        + " ".join([
                            history_schedule._unit_arg(str(link_posix_py)),
                            "-B -X utf8",
                            history_schedule._unit_arg(str(claude_drifted)),
                            "sync",
                        ])
                        + "\n"
                    ).encode("utf-8")
                    svc_file.write_bytes(svc_drift)
                    with mock.patch.object(history_schedule, "_invoke", return_value="enabled\n"):
                        sd_drift = history_schedule._systemd("status", agy_script, False)
                    self.assertTrue(sd_drift["needs_upgrade"], sd_drift)

                    # 其余单元模板字段改动 => needs_upgrade=True
                    svc_file.write_bytes(svc_equiv.replace(b"UMask=0077", b"UMask=0022"))
                    with mock.patch.object(history_schedule, "_invoke", return_value="enabled\n"):
                        sd_umask = history_schedule._systemd("status", agy_script, False)
                    self.assertTrue(sd_umask["needs_upgrade"], sd_umask)

    def test_h3_offline_reason_wsl_drvfs_unmounted_and_status_sync_integration(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-hist-h3-") as tmp:
            base = Path(tmp).resolve()
            state_dir = base / "state"
            (state_dir / "pending").mkdir(parents=True)
            fake_home = base / "home"
            fake_home.mkdir()

            wsl_cfg = {
                "schema": 1,
                "enabled": True,
                "device": "box-0123456789abcdef",
                "alias": "box",
                "side": "wsl",
                "dest": "/mnt/g/我的云端硬盘",
                "projects": {},
                "library": "0123456789abcdef01234567",
                "include_dsh_headless": False,
                "exclude": [],
            }
            orig_lstat = Path.lstat
            orig_is_mount = Path.is_mount
            drive_root_key = Path("/mnt") / "g"

            class _PosixOsProxy:
                name = "posix"

                def __getattr__(self, attr: str):
                    return getattr(os, attr)

            # 1. 模拟 POSIX /mnt/g 报 ENODEV：status 与 _sync 均返回 offline_reason == "wsl_drvfs_unmounted"
            def _enodev_lstat(path_self: Path) -> os.stat_result:
                if path_self == drive_root_key:
                    raise OSError(errno.ENODEV, "No such device")
                return orig_lstat(path_self)

            iso_env = {
                "HOME": str(fake_home),
                "USERPROFILE": str(fake_home),
                "CODEX_HOME": str(fake_home / ".codex"),
                "CLAUDE_CONFIG_DIR": str(fake_home / ".claude"),
                "DSH_HOME": str(fake_home / ".dsh"),
            }

            with (
                mock.patch.dict(os.environ, iso_env, clear=False),
                mock.patch.object(history_store, "os", _PosixOsProxy()),
                mock.patch.object(Path, "home", return_value=fake_home),
                mock.patch.object(Path, "lstat", _enodev_lstat),
                mock.patch.object(history_store, "check_destination", return_value=False),
            ):
                self.assertEqual(history_store.diagnose_offline_reason(wsl_cfg), "wsl_drvfs_unmounted")
                st_res = history_store.status(state_dir, wsl_cfg)
                self.assertEqual(st_res["status"], "offline")
                self.assertFalse(st_res["cloud_visible"])
                self.assertEqual(st_res["offline_reason"], "wsl_drvfs_unmounted")

                sync_res = history_core._sync(state_dir, wsl_cfg, cae_history.decompress_zstd_lines)
                self.assertEqual(sync_res["status"], "offline")
                self.assertFalse(sync_res["cloud_visible"])
                self.assertEqual(sync_res["offline_reason"], "wsl_drvfs_unmounted")
                self.assertEqual(
                    json.loads((state_dir / "last.json").read_text(encoding="utf-8")).get("offline_reason"),
                    "wsl_drvfs_unmounted",
                )

            # 2. 模拟 POSIX /mnt/g 目录存在但 is_mount() 为 False => status 与 _sync 均返回 "wsl_drvfs_unmounted"
            def _unmounted_lstat(path_self: Path) -> os.stat_result:
                if path_self == drive_root_key:
                    return orig_lstat(base)
                return orig_lstat(path_self)

            def _unmounted_is_mount(path_self: Path) -> bool:
                if path_self == drive_root_key:
                    return False
                return orig_is_mount(path_self)

            with (
                mock.patch.dict(os.environ, iso_env, clear=False),
                mock.patch.object(history_store, "os", _PosixOsProxy()),
                mock.patch.object(Path, "home", return_value=fake_home),
                mock.patch.object(Path, "lstat", _unmounted_lstat),
                mock.patch.object(Path, "is_mount", _unmounted_is_mount),
                mock.patch.object(history_store, "check_destination", return_value=False),
            ):
                self.assertEqual(history_store.diagnose_offline_reason(wsl_cfg), "wsl_drvfs_unmounted")
                self.assertEqual(history_store.status(state_dir, wsl_cfg)["offline_reason"], "wsl_drvfs_unmounted")
                self.assertEqual(
                    history_core._sync(state_dir, wsl_cfg, cae_history.decompress_zstd_lines)["offline_reason"],
                    "wsl_drvfs_unmounted",
                )

            # 3. 验证其余离线诊断分支（缺失、非目录、不可达、缺 marker、校验失败）以及在线时不附加 offline_reason
            missing_cfg = {**wsl_cfg, "dest": str(base / "does_not_exist")}
            self.assertEqual(history_store.diagnose_offline_reason(missing_cfg), "destination_missing")

            file_dest = base / "not_a_dir.txt"
            file_dest.write_text("x", encoding="utf-8")
            self.assertEqual(history_store.diagnose_offline_reason({**wsl_cfg, "dest": str(file_dest)}), "destination_missing")

            empty_dest = base / "empty_cloud"
            empty_dest.mkdir()
            self.assertEqual(history_store.diagnose_offline_reason({**wsl_cfg, "dest": str(empty_dest)}), "library_marker_missing")

            bad_marker_dir = empty_dest / history_store.LIBRARY
            bad_marker_dir.mkdir()
            (bad_marker_dir / history_store.MARKER).write_text('{"schema":1,"library":"wrong"}\n', encoding="utf-8")
            self.assertEqual(history_store.diagnose_offline_reason({**wsl_cfg, "dest": str(empty_dest)}), "library_verification_failed")

            def _eio_lstat(path_self: Path) -> os.stat_result:
                if path_self == empty_dest:
                    raise OSError(errno.EIO, "Input/output error")
                return orig_lstat(path_self)

            with mock.patch.object(Path, "lstat", _eio_lstat):
                self.assertEqual(history_store.diagnose_offline_reason({**wsl_cfg, "dest": str(empty_dest)}), "destination_unreachable")

            # 在线时不附加 offline_reason 字段
            online_dest = base / "online_cloud"
            online_dest.mkdir()
            online_key = history_store.enroll(online_dest, None, False)
            online_cfg = {**wsl_cfg, "side": "win", "dest": str(online_dest), "library": online_key}
            with mock.patch.dict(os.environ, iso_env, clear=False), mock.patch.object(Path, "home", return_value=fake_home):
                online_st = history_store.status(state_dir, online_cfg)
                self.assertEqual(online_st["status"], "ok")
                self.assertNotIn("offline_reason", online_st)
                online_sync = history_core._sync(state_dir, online_cfg, cae_history.decompress_zstd_lines)
                self.assertEqual(online_sync["status"], "ok")
                self.assertNotIn("offline_reason", online_sync)

    def test_zstd_decompression_bomb_secret_redaction_and_since_boundaries(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-hist-orth-") as tmp:
            base = Path(tmp).resolve()
            # 1. zstd 单行超长解压炸弹立即中止并登记 oversize_session
            bomb_zst = base / "bomb.jsonl.zst"
            bomb_zst.write_bytes(zstd.compress((b"A" * 20000) + b"\n"))
            with (
                mock.patch.object(history_store, "MAX_DOCUMENT", 4096),
                mock.patch.object(core, "CODEX_META_MAX_LINE_BYTES", 1024),
            ):
                issues: list[str] = []
                rows_bomb = list(cae_history.decompress_zstd_lines(bomb_zst, issues))
                self.assertEqual(rows_bomb, [])
                self.assertIn("oversize_session", issues)

            # 2. 扩展脱敏正则拦截 AWS AKIA、Google AIza、Slack xoxb 与 base64/URL token 字符集
            sample = (
                "aws=AKIA0123456789ABCDEF "
                "gcp=AIzaSyA1234567890abcdefghijklmnopqrstuv "
                "gcp_dash=AIzaSyA1234567890abcdefghijklmnopqrstu- "
                "slack=xoxb-123456789012-123456789012-abcdef123456 "
                "api_key: abc+def/ghi=123~xyz"
            )
            masked = history_store.redact(sample)
            self.assertNotIn("AKIA0123456789ABCDEF", masked)
            self.assertNotIn("AIzaSyA1234567890abcdefghijklmnopqrstuv", masked)
            self.assertNotIn("AIzaSyA1234567890abcdefghijklmnopqrstu-", masked)
            self.assertNotIn("xoxb-123456789012", masked)
            self.assertNotIn("abc+def/ghi=123~xyz", masked)

            # 2b. 链接在括号处截断后，残余查询串仍整段遮蔽；无敏感信息的普通链接与 Markdown 链接保持原样
            masked_link = history_store.redact("see https://h.example/cb(1)?code=XYZ&state=abc end")
            self.assertNotIn("code=XYZ", masked_link)
            self.assertNotIn("state=abc", masked_link)
            self.assertEqual(history_store.redact("[doc](https://example.org/a/b) ok"), "[doc](https://example.org/a/b) ok")
            self.assertEqual(history_store.redact("x https://example.org/path ok"), "x https://example.org/path ok")
            self.assertEqual(
                history_store.redact("Did you read [the guide](https://example.org/guide)?"),
                "Did you read [the guide](https://example.org/guide)?",
            )

            # 2c. WSL UNC 家目录在正斜杠与反斜杠两种写法下均遮蔽用户名
            for unc in ("//wsl.localhost/Ubuntu/home/alice/proj", "\\\\wsl.localhost\\Ubuntu\\home\\alice\\proj", "\\\\wsl$\\Ubuntu\\home\\alice\\proj", "\\\\\\\\wsl.localhost\\\\Ubuntu\\\\home\\\\alice\\\\proj"):
                self.assertNotIn("alice", history_store.redact(unc), unc)

            # 3. since 半开区间 [after, until) 精确时间戳边界校验
            state_dir = base / "state_bounds"
            proj_dir = base / "proj_bounds"
            proj_id = "bnd-" + history_store.digest("alias", "bnd")
            body = (
                f"# codex 会话 b1\n\n项目 `{proj_id}`　设备 `box`　环境 `win`\n\n"
                "## 2026-12-14T00:00:00Z　用户\n\n精确下界轮次。\n\n"
                "## 2026-12-15T00:00:00Z　用户\n\n精确上界轮次不应落入半开区间。\n"
            )
            rows = [(f"项目/{proj_id}/box/win/codex/2026-12/b1.md", proj_id, "box", "codex", "2026-12-14T00:00:00Z", 0, "sb1", "box-win", body)]
            self._seed_since_state(state_dir, {str(proj_dir): "bnd"}, rows, with_meta=True)
            with mock.patch.dict(os.environ, {"UGUARD_HISTORY_STATE_DIR": str(state_dir)}, clear=False):
                rc, res = self._run_cli([
                    "since", "--after", "2026-12-14T00:00:00Z", "--until", "2026-12-15T00:00:00Z",
                    "--project", "bnd", "--with-user-turns",
                ])
                self.assertEqual(rc, 0, res)
                self.assertEqual(res["count"], 1)
                excerpts = [t["excerpt"] for t in res["items"][0]["user_turns"]]
                self.assertEqual(excerpts, ["精确下界轮次。"])

            # 4. 存在 -wal 伴生文件时 _open_readonly 严格拒绝打开
            wal_file = state_dir / "index.sqlite3-wal"
            wal_file.write_bytes(b"fake-wal")
            with self.assertRaises(sqlite3.DatabaseError):
                history_store._open_readonly(state_dir / "index.sqlite3")

    def test_v631_readonly_status_creates_zero_dirs_and_since_reports_cwd_unmatched(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-hist-v631-") as tmp:
            base = Path(tmp).resolve()
            missing_state = base / "never_created_state"
            with mock.patch.dict(os.environ, {"UGUARD_HISTORY_STATE_DIR": str(missing_state)}, clear=False):
                rc, res = self._run_cli(["status"])
                self.assertEqual(rc, 0, res)
                self.assertFalse(missing_state.exists(), "只读 status 不得创建缺失的状态目录")

            # since --cwd 指向未登记目录时返回 reason=cwd_unmatched
            state_dir = base / "state_cwd"
            proj_dir = base / "known_proj"
            proj_dir.mkdir()
            other_dir = base / "unknown_proj"
            other_dir.mkdir()
            proj_id = "kn-" + history_store.digest("alias", "kn")
            body = f"# codex 会话 k1\n\n项目 `{proj_id}`　设备 `box`　环境 `win`\n\n## 2026-12-14T00:00:00Z　用户\n\n测试内容。\n"
            rows = [(f"项目/{proj_id}/box/win/codex/2026-12/k1.md", proj_id, "box", "codex", "2026-12-14T00:00:00Z", 0, "sk1", "box-win", body)]
            self._seed_since_state(state_dir, {str(proj_dir): "kn"}, rows, with_meta=True)
            with mock.patch.dict(os.environ, {"UGUARD_HISTORY_STATE_DIR": str(state_dir)}, clear=False):
                rc2, res2 = self._run_cli(["since", "--after", "2026-12-14T00:00:00Z", "--cwd", str(other_dir)])
                self.assertEqual(rc2, 0, res2)
                self.assertEqual(res2.get("status"), "no_match")
                self.assertEqual(res2.get("reason"), "cwd_unmatched")

    def test_wave1b_4client_v12_compat_dedup_perf_and_flat_deploy(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-hist-w1b-") as tmp:
            base = Path(tmp).resolve()
            dest_parent = base / "cloud_dest"
            dest_parent.mkdir()
            state_dir = base / "state"
            fake_home = base / "home"
            proj_dir = base / "proj_sim"
            proj_dir.mkdir(parents=True)

            # 1. H-COMPAT-1: Codex 0.178.0 session_meta / token_usage_record 双标识不触发 mixed_session，且识别新非对话事件
            codex_sess_dir = fake_home / ".codex" / "sessions" / "2026" / "12" / "18"
            codex_sess_dir.mkdir(parents=True)
            codex_rollout = codex_sess_dir / "rollout-2026-12-18T10-00-00-thr-0178.jsonl"
            codex_rollout.write_text(
                "\n".join([
                    json.dumps({
                        "timestamp": "2026-12-18T10:00:00Z",
                        "type": "session_meta",
                        "payload": {
                            "id": "thr-0178",
                            "session_id": "outer-runtime-proc-999",
                            "cwd": str(proj_dir),
                            "forked_from_id": "parent-thr-0001",
                        },
                    }),
                    json.dumps({
                        "timestamp": "2026-12-18T10:00:01Z",
                        "type": "session_meta",
                        "payload": {
                            "id": "parent-thr-0001",
                            "session_id": "outer-runtime-proc-000",
                            "cwd": str(proj_dir),
                        },
                    }),
                    json.dumps({
                        "timestamp": "2026-12-18T10:00:02Z",
                        "type": "token_usage_record",
                        "payload": {"thread_id": "thr-0178", "session_id": "outer-runtime-proc-999"},
                    }),
                    json.dumps({
                        "timestamp": "2026-12-18T10:00:03Z",
                        "type": "response_item",
                        "payload": {
                            "type": "message",
                            "role": "user",
                            "content": [{"type": "input_text", "text": "Codex 0.178.0 双标识兼容核验"}],
                        },
                    }),
                    json.dumps({
                        "timestamp": "2026-12-18T10:00:04Z",
                        "type": "response_item",
                        "payload": {
                            "type": "message",
                            "role": "assistant",
                            "content": [{"type": "output_text", "text": "双标识解析正常。"}],
                        },
                    }),
                ]) + "\n",
                encoding="utf-8",
            )
            codex_meta_only = codex_sess_dir / "rollout-2026-12-18T10-05-00-thr-meta.jsonl"
            codex_meta_only.write_text(
                "\n".join([
                    json.dumps({"type": "session_meta", "payload": {"id": "thr-meta", "session_id": "rt-1", "cwd": str(proj_dir)}}),
                    json.dumps({"type": "world_state", "payload": {}}),
                    json.dumps({"type": "compacted", "payload": {}}),
                    json.dumps({"type": "inter_agent_communication_metadata", "payload": {}}),
                ]) + "\n",
                encoding="utf-8",
            )

            # 2. H-COMPAT-2: Claude 2.1.352 api-request-* 过滤、subagents/agentId 归类与 journal.jsonl 跳过
            claude_proj = fake_home / ".claude" / "projects" / "p_sim"
            (claude_proj / "subagents").mkdir(parents=True)
            (claude_proj / "subagents" / "journal.jsonl").write_text('{"unknown_journal_entry": 1}\n', encoding="utf-8")
            claude_main = claude_proj / "cc-main.jsonl"
            claude_main.write_text(
                "\n".join([
                    json.dumps({
                        "type": "user",
                        "timestamp": "2026-12-18T11:00:00Z",
                        "cwd": str(proj_dir),
                        "sessionId": "cc-main-1",
                        "message": {"role": "user", "content": "Claude 主会话唯一用户提问"},
                    }),
                    json.dumps({
                        "type": "api-request-blob",
                        "timestamp": "2026-12-18T11:00:01Z",
                        "sessionId": "cc-main-1",
                        "message": {"role": "user", "content": "绝不应重复归档的请求缓存副本"},
                    }),
                    json.dumps({
                        "type": "assistant",
                        "timestamp": "2026-12-18T11:00:02Z",
                        "cwd": str(proj_dir),
                        "sessionId": "cc-main-1",
                        "message": {"role": "assistant", "content": [{"type": "text", "text": "Claude 主会话答复。"}]},
                    }),
                ]) + "\n",
                encoding="utf-8",
            )
            claude_sub = claude_proj / "subagents" / "agent-sub1.jsonl"
            claude_sub.write_text(
                "\n".join([
                    json.dumps({
                        "type": "api-request-blob",
                        "timestamp": "2026-12-18T11:01:00Z",
                        "sessionId": "cc-sub-1",
                        "agentId": "sub1",
                        "cwd": str(proj_dir),
                        "message": {"role": "user", "content": "遥测伪输入"},
                    }),
                    json.dumps({
                        "type": "user",
                        "timestamp": "2026-12-18T11:01:01Z",
                        "sessionId": "cc-sub-1",
                        "agentId": "sub1",
                        "cwd": str(proj_dir),
                        "message": {"role": "user", "content": "子代理委托输入"},
                    }),
                    json.dumps({
                        "type": "assistant",
                        "timestamp": "2026-12-18T11:01:02Z",
                        "sessionId": "cc-sub-1",
                        "agentId": "sub1",
                        "cwd": str(proj_dir),
                        "message": {"role": "assistant", "content": [{"type": "text", "text": "子代理完成核查。"}]},
                    }),
                ]) + "\n",
                encoding="utf-8",
            )

            # 3. H-COMPAT-3: DSH 0.3.0-rc.3 createdAt/time 毫秒时间戳、source.kind 三分法、subagent vs rewind 分支及提问卡跟踪
            self.assertIn("ask_user_question", transcript_events.QUESTION_CARD_TOOLS)
            tracker = transcript_events.CardTracker("session-dsh-card")
            self.assertIsNone(
                tracker.observe({"type": "tool/call", "data": {"callId": "c1", "name": "ask_user_question"}})
            )
            card_done = tracker.observe(
                {"type": "tool/result", "data": {"message": {"role": "tool", "toolCallId": "c1", "content": "ok"}}}
            )
            self.assertIsNotNone(card_done)
            self.assertEqual(card_done.status, "completed")

            # 2026-12-18T12:00:00Z = 1797595200000
            ts_base = 1797595200000
            dsh_rewind_dir = fake_home / ".dsh" / "sessions" / "session-dsh-rewind"
            dsh_sub_dir = fake_home / ".dsh" / "sessions" / "session-dsh-sub"
            dsh_meta_dir = fake_home / ".dsh" / "sessions" / "session-dsh-meta"
            for d in (dsh_rewind_dir, dsh_sub_dir, dsh_meta_dir):
                d.mkdir(parents=True)

            (dsh_rewind_dir / "session.v4.jsonl.zstd").write_bytes(
                zstd.compress(
                    (
                        "\n".join([
                            json.dumps({
                                "type": "session",
                                "version": 4,
                                "id": "session-dsh-rewind",
                                "createdAt": ts_base,
                                "cwd": str(proj_dir),
                                "parentSession": "session-dsh-orig",
                                "origin": "rewind",
                            }),
                            json.dumps({
                                "type": "user/message",
                                "seq": 1,
                                "time": ts_base + 1000,
                                "data": {
                                    "source": {"kind": "agent-instructions"},
                                    "message": {"role": "user", "content": "宿主注入系统规则不应成为用户发言"},
                                },
                            }),
                            json.dumps({
                                "type": "user/message",
                                "seq": 2,
                                "time": ts_base + 2000,
                                "data": {
                                    "source": {"kind": "skill-invocation"},
                                    "message": {"role": "user", "content": "宿主注入技能调用不应成为用户发言"},
                                },
                            }),
                            json.dumps({
                                "type": "user/message",
                                "seq": 3,
                                "time": ts_base + 3000,
                                "data": {
                                    "source": {"kind": "user"},
                                    "message": {"role": "user", "content": "DSH 真人回退分支提问"},
                                },
                            }),
                            json.dumps({
                                "type": "user/message",
                                "seq": 4,
                                "time": ts_base + 4000,
                                "data": {
                                    "source": {"kind": "subagent-settled"},
                                    "message": {"role": "user", "content": "DSH 子代理完成通知回执"},
                                },
                            }),
                            json.dumps({
                                "type": "user/message",
                                "seq": 5,
                                "time": ts_base + 5000,
                                "data": {
                                    "source": {"kind": "user-question-reply"},
                                    "message": {"role": "user", "content": "DSH 提问卡真人作答"},
                                },
                            }),
                            json.dumps({
                                "type": "tool/call",
                                "seq": 6,
                                "time": ts_base + 6000,
                                "data": {"callId": "tc1", "name": "ask_user_question"},
                            }),
                            json.dumps({
                                "type": "assistant/message",
                                "seq": 7,
                                "time": ts_base + 7000,
                                "data": {"message": {"role": "assistant", "content": "DSH 助手最终答复。"}},
                            }),
                        ])
                        + "\n"
                    ).encode("utf-8")
                )
            )
            (dsh_sub_dir / "session.v4.jsonl.zstd").write_bytes(
                zstd.compress(
                    (
                        "\n".join([
                            json.dumps({
                                "type": "session",
                                "version": 4,
                                "id": "session-dsh-sub",
                                "createdAt": ts_base + 10000,
                                "cwd": str(proj_dir),
                                "parentSession": "session-dsh-rewind",
                                "origin": "subagent",
                                "delegationDepth": 1,
                            }),
                            json.dumps({
                                "type": "user/message",
                                "seq": 1,
                                "time": ts_base + 11000,
                                "data": {
                                    "source": {"kind": "agent-message"},
                                    "message": {"role": "user", "content": "DSH 跨代理任务消息"},
                                },
                            }),
                            json.dumps({
                                "type": "assistant/message",
                                "seq": 2,
                                "time": ts_base + 12000,
                                "data": {"message": {"role": "assistant", "content": "DSH 子代理执行完毕。"}},
                            }),
                        ])
                        + "\n"
                    ).encode("utf-8")
                )
            )
            (dsh_meta_dir / "session.v4.jsonl.zstd").write_bytes(
                zstd.compress(
                    (
                        "\n".join([
                            json.dumps({"type": "session", "version": 4, "id": "session-dsh-meta", "createdAt": ts_base}),
                            json.dumps({"type": "plan/mode", "seq": 1, "time": ts_base, "data": {"active": True}}),
                            json.dumps({"type": "compaction/summary", "seq": 2, "time": ts_base, "data": {}}),
                            json.dumps({"type": "goal/change", "seq": 3, "time": ts_base, "data": {}}),
                            json.dumps({"type": "team/task", "seq": 4, "time": ts_base, "data": {}}),
                        ])
                        + "\n"
                    ).encode("utf-8")
                )
            )

            # 4. H-COMPAT-4: Antigravity 2.42.0 snake_case tool_calls 与 /swarm 工作节点子代理归属
            agy_coord_dir = fake_home / ".gemini" / "antigravity" / "brain" / "11111111-2222-3333-4444-555555555555" / ".system_generated" / "logs"
            agy_worker_dir = fake_home / ".gemini" / "antigravity" / "brain" / "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee" / ".system_generated" / "logs"
            agy_coord_dir.mkdir(parents=True)
            agy_worker_dir.mkdir(parents=True)
            (agy_coord_dir / "transcript.jsonl").write_text(
                "\n".join([
                    json.dumps({
                        "step_index": 0,
                        "type": "USER_INPUT",
                        "timestamp": "2026-12-18T13:00:00Z",
                        "cwd": str(proj_dir),
                        "content": "<USER_REQUEST>启动主控核验任务</USER_REQUEST>",
                    }),
                    json.dumps({
                        "step_index": 1,
                        "type": "PLANNER_RESPONSE",
                        "timestamp": "2026-12-18T13:00:02Z",
                        "content": "正在派发节点。",
                        "tool_calls": [{"name": "swarm", "args": {"action": "add"}}],
                    }),
                    json.dumps({
                        "step_index": 2,
                        "type": "SYSTEM_MESSAGE",
                        "timestamp": "2026-12-18T13:01:00Z",
                        "content": "<SYSTEM_MESSAGE>\n[Message] timestamp=2026-12-18T13:01:00Z sender=aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee content=@coordinator [done]\n</SYSTEM_MESSAGE>",
                    }),
                    json.dumps({
                        "step_index": 3,
                        "type": "PLANNER_RESPONSE",
                        "timestamp": "2026-12-18T13:01:05Z",
                        "content": "主控汇总完成。",
                    }),
                ]) + "\n",
                encoding="utf-8",
            )
            (agy_worker_dir / "transcript.jsonl").write_text(
                "\n".join([
                    json.dumps({
                        "step_index": 0,
                        "source": "SYSTEM",
                        "type": "SYSTEM_MESSAGE",
                        "timestamp": "2026-12-18T13:00:10Z",
                        "cwd": str(proj_dir),
                        "content": "<SYSTEM_MESSAGE>\n[Message] timestamp=2026-12-18T13:00:10Z sender=11111111-2222-3333-4444-555555555555 content=You have just started. Your assignment (recorded on the board as #2):\nCheck files.\n</SYSTEM_MESSAGE>",
                    }),
                    json.dumps({
                        "step_index": 1,
                        "type": "PLANNER_RESPONSE",
                        "timestamp": "2026-12-18T13:00:20Z",
                        "content": "",
                        "tool_calls": [{"name": "post_message", "args": {"text": "@coordinator [done]"}}, {"name": "swarm_wait", "args": {"since": 2}}],
                    }),
                ]) + "\n",
                encoding="utf-8",
            )

            iso_env = {
                "UGUARD_HISTORY_STATE_DIR": str(state_dir),
                "HOME": str(fake_home),
                "USERPROFILE": str(fake_home),
                "CODEX_HOME": str(fake_home / ".codex"),
                "CLAUDE_CONFIG_DIR": str(fake_home / ".claude"),
                "DSH_HOME": str(fake_home / ".dsh"),
            }
            with mock.patch.dict(os.environ, iso_env, clear=False), mock.patch.object(Path, "home", return_value=fake_home):
                rc_init, res_init = self._run_cli([
                    "init", "--dest", str(dest_parent), "--device", "w1bbox", "--project", f"sim={proj_dir}",
                ])
                self.assertEqual(rc_init, 0, res_init)
                self.assertEqual(res_init["status"], "ok", res_init)
                self.assertEqual(res_init["issues"], {})
                self.assertGreaterEqual(res_init["observations"].get("no_visible_turns", 0), 2)

                # 验证 since 精确召回全部四端主会话（Codex 1 + Claude 1 + DSH rewind 1 + AGY coord 1 = 4），
                # 同时过滤无真人发言的子代理（Claude sub 1 + DSH sub 1 + AGY worker 1 = 3）
                rc_since, res_since = self._run_cli([
                    "since", "--after", "2026-12-18", "--project", "sim", "--with-user-turns",
                ])
                self.assertEqual(rc_since, 0, res_since)
                self.assertEqual(res_since["status"], "ok", res_since)
                self.assertEqual(res_since["count"], 4, res_since)
                self.assertEqual(res_since["filtered_stats"]["subagent_without_user_turns"], 3)

                by_client = {it["client"]: it for it in res_since["items"]}
                self.assertEqual(set(by_client.keys()), {"codex", "claude", "dsh", "antigravity"})
                self.assertEqual(by_client["claude"]["user_turn_count"], 1)
                self.assertEqual(
                    [t["excerpt"] for t in by_client["dsh"]["user_turns"]],
                    ["DSH 真人回退分支提问", "DSH 提问卡真人作答"],
                )
                self.assertEqual(
                    [t["excerpt"] for t in by_client["antigravity"]["user_turns"]],
                    ["启动主控核验任务"],
                )

                # 验证云盘归档内 AGY snake_case tool_calls 已解码，且 DSH 子代理回执未混入用户轮次
                rc_tool_s, res_tool_s = self._run_cli(["search", "调用工具: swarm"])
                self.assertEqual(rc_tool_s, 0, res_tool_s)
                self.assertEqual(res_tool_s["count"], 2)  # 命中主控 swarm 与工作节点 swarm_wait
                rc_post_s, res_post_s = self._run_cli(["search", "调用工具: post_message"])
                self.assertEqual(rc_post_s, 0, res_post_s)
                self.assertEqual(res_post_s["count"], 1)
                rc_worker_s, res_worker_s = self._run_cli(["search", "调用工具: swarm_wait"])
                self.assertEqual(rc_worker_s, 0, res_worker_s)
                self.assertEqual(res_worker_s["count"], 1)
                rc_rcpt_s, res_rcpt_s = self._run_cli(["search", "DSH 子代理完成通知回执"])
                self.assertEqual(rc_rcpt_s, 0, res_rcpt_s)
                self.assertEqual(res_rcpt_s["count"], 1)

                # 5. H-PERF-1: 增量 sync 对全部已缓存会话命中 stat 签名跳过整文件 file_digest（仅重读 2 份无可见轮次小文件），backfill 仍全量校验全部 9 份
                orig_file_digest = history_core.hashlib.file_digest
                with mock.patch.object(history_core.hashlib, "file_digest", wraps=orig_file_digest) as spy_inc:
                    rc_inc, res_inc = self._run_cli(["sync"])
                self.assertEqual(rc_inc, 0, res_inc)
                self.assertEqual(res_inc["status"], "ok")
                self.assertEqual(spy_inc.call_count, 2)

                with mock.patch.object(history_core.hashlib, "file_digest", wraps=orig_file_digest) as spy_full:
                    rc_bf, res_bf = self._run_cli(["backfill"])
                self.assertEqual(rc_bf, 0, res_bf)
                self.assertEqual(spy_full.call_count, 9)

                # 6. visibility-v11 旧策略在 sources.json 中存在时：自动刷新现存文件并保留已删 Codex 转录的 sql_seen 证明
                sources_path = state_dir / "sources.json"
                saved_cache = json.loads(sources_path.read_text(encoding="utf-8"))
                inputs = sorted(history_core._config(state_dir)["projects"].items()), sorted(history_core._config(state_dir)["exclude"])
                v11_policy = history_store.digest("visibility-v11", *inputs)
                codex_cache_key = history_store.digest("codex", os.path.normcase(str(codex_rollout.absolute())))
                self.assertIn(codex_cache_key, saved_cache)
                saved_cache[codex_cache_key]["policy"] = v11_policy
                sources_path.write_text(json.dumps(saved_cache, ensure_ascii=False), encoding="utf-8")
                codex_rollout.unlink()
                rc_v12, res_v12 = self._run_cli(["sync"])
                self.assertEqual(rc_v12, 0, res_v12)
                refreshed_cache = json.loads(sources_path.read_text(encoding="utf-8"))
                self.assertIn(codex_cache_key, refreshed_cache)

            # 7. 平铺部署隔离导入验证：脱离 REPO_ROOT 在临时目录以 python -I -B -X utf8 运行 cae_history.py --help
            flat_dir = base / "deployed_flat_scripts"
            flat_dir.mkdir()
            (flat_dir / "core.py").write_bytes((REPO_ROOT / "runtime" / "l0_core" / "core.py").read_bytes())
            for name in ("cae_history.py", "history_core.py", "history_store.py", "history_schedule.py", "transcript_events.py"):
                (flat_dir / name).write_bytes((REPO_ROOT / "runtime" / "history" / name).read_bytes())
            flat_proc = subprocess.run(
                [sys.executable, "-I", "-B", "-X", "utf8", str(flat_dir / "cae_history.py"), "--help"],
                cwd=flat_dir,
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=True,
            )
            self.assertIn("since", flat_proc.stdout)
            self.assertFalse((flat_dir / "__pycache__").exists())

    def test_stage2b_agy_full_dedup_codex_card_dsh_tool_role_schedule_bundle_and_redaction(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-hist-s2b-") as tmp:
            base = Path(tmp).resolve()
            dest_parent = base / "cloud"
            dest_parent.mkdir()
            state_dir = base / "state"
            fake_home = base / "home"
            proj_dir = base / "workspace" / "cfd_s2b"
            proj_dir.mkdir(parents=True)

            # 1. [P1-1] AGY transcript.jsonl 与 transcript_full.jsonl 同目录并存：优先采用有效 transcript_full.jsonl 且零历史修订降级；
            #    若 transcript_full.jsonl 损坏或为空，则平稳回退至 transcript.jsonl
            agy_pair_logs = (
                fake_home
                / ".gemini"
                / "antigravity"
                / "brain"
                / "22222222-3333-4444-5555-666666666666"
                / ".system_generated"
                / "logs"
            )
            agy_fallback_logs = (
                fake_home
                / ".gemini"
                / "antigravity"
                / "brain"
                / "33333333-4444-5555-6666-777777777777"
                / ".system_generated"
                / "logs"
            )
            agy_pair_logs.mkdir(parents=True)
            agy_fallback_logs.mkdir(parents=True)
            (agy_pair_logs / "transcript.jsonl").write_text(
                "\n".join([
                    json.dumps({
                        "step_index": 0,
                        "type": "USER_INPUT",
                        "timestamp": "2026-12-19T08:00:00Z",
                        "cwd": str(proj_dir),
                        "content": "<USER_REQUEST>精简版截断提问</USER_REQUEST>",
                        "truncated_fields": ["content"],
                    }),
                    json.dumps({
                        "step_index": 1,
                        "type": "PLANNER_RESPONSE",
                        "timestamp": "2026-12-19T08:00:05Z",
                        "content": "精简版截断回复",
                    }),
                ]) + "\n",
                encoding="utf-8",
            )
            (agy_pair_logs / "transcript_full.jsonl").write_text(
                "\n".join([
                    json.dumps({
                        "step_index": 0,
                        "type": "USER_INPUT",
                        "timestamp": "2026-12-19T08:00:00Z",
                        "cwd": str(proj_dir),
                        "content": "<USER_REQUEST>完整版未截断长提问正文</USER_REQUEST>",
                    }),
                    json.dumps({
                        "step_index": 1,
                        "type": "PLANNER_RESPONSE",
                        "timestamp": "2026-12-19T08:00:05Z",
                        "content": "完整版未截断助手答复正文。",
                    }),
                ]) + "\n",
                encoding="utf-8",
            )
            (agy_fallback_logs / "transcript.jsonl").write_text(
                "\n".join([
                    json.dumps({
                        "step_index": 0,
                        "type": "USER_INPUT",
                        "timestamp": "2026-12-19T08:10:00Z",
                        "cwd": str(proj_dir),
                        "content": "<USER_REQUEST>损坏全量副本时的精简版回退提问</USER_REQUEST>",
                    }),
                    json.dumps({
                        "step_index": 1,
                        "type": "PLANNER_RESPONSE",
                        "timestamp": "2026-12-19T08:10:05Z",
                        "content": "精简版回退正常。",
                        "tool_calls": "malformed_non_list_tool_calls",
                    }),
                ]) + "\n",
                encoding="utf-8",
            )
            (agy_fallback_logs / "transcript_full.jsonl").write_text("{corrupt_full_line\n", encoding="utf-8")

            iso_env = {
                "UGUARD_HISTORY_STATE_DIR": str(state_dir),
                "HOME": str(fake_home),
                "USERPROFILE": str(fake_home),
                "CODEX_HOME": str(fake_home / ".codex"),
                "CLAUDE_CONFIG_DIR": str(fake_home / ".claude"),
                "DSH_HOME": str(fake_home / ".dsh"),
            }
            with mock.patch.dict(os.environ, iso_env, clear=False), mock.patch.object(Path, "home", return_value=fake_home):
                rc_init, res_init = self._run_cli([
                    "init", "--dest", str(dest_parent), "--device", "s2bbox", "--project", f"cfd={proj_dir}",
                ])
                self.assertEqual(rc_init, 0, res_init)
                self.assertEqual(res_init["status"], "ok", res_init)
                self.assertEqual(res_init["issues"], {})

                lib_root = dest_parent / history_store.LIBRARY
                rev_files = list(lib_root.rglob("历史修订/*.md"))
                self.assertEqual(rev_files, [])

                rc_since, res_since = self._run_cli([
                    "since", "--after", "2026-12-19", "--project", "cfd", "--with-user-turns", "--include-revisions",
                ])
                self.assertEqual(rc_since, 0, res_since)
                self.assertEqual(res_since["count"], 2, res_since)
                excerpts = [t["excerpt"] for it in res_since["items"] for t in it["user_turns"]]
                self.assertIn("完整版未截断长提问正文", excerpts)
                self.assertNotIn("精简版截断提问", excerpts)
                self.assertIn("损坏全量副本时的精简版回退提问", excerpts)

                # 非列表 tool_calls 不应生成伪造的“工具返回结果”段落
                rc_bogus, res_bogus = self._run_cli(["search", "工具返回结果"])
                self.assertEqual(rc_bogus, 0)
                self.assertEqual(res_bogus["count"], 0)

                # (a) on-stop 传入 transcript.jsonl 且 --session-id 与 brain/<uuid> 一致时，自动优选更新后的有效 transcript_full.jsonl
                with (agy_pair_logs / "transcript_full.jsonl").open("a", encoding="utf-8", newline="\n") as afp:
                    afp.write(
                        json.dumps({
                            "step_index": 2,
                            "type": "USER_INPUT",
                            "timestamp": "2026-12-19T08:05:00Z",
                            "cwd": str(proj_dir),
                            "content": "<USER_REQUEST>on-stop 优选全量副本新增第二轮提问</USER_REQUEST>",
                        }) + "\n"
                    )
                rc_stop, res_stop = self._run_cli([
                    "on-stop",
                    "--client",
                    "antigravity",
                    f"--cwd={proj_dir}",
                    "--session-id=22222222-3333-4444-5555-666666666666",
                    f"--transcript={agy_pair_logs / 'transcript.jsonl'}",
                ])
                self.assertEqual(rc_stop, 0, res_stop)
                self.assertEqual(res_stop["written"], 1, res_stop)
                self.assertEqual(res_stop["issues"], {}, res_stop)
                agy_archived_texts = [
                    p.read_text(encoding="utf-8")
                    for p in lib_root.rglob("*.md")
                    if "/antigravity/" in p.as_posix()
                ]
                self.assertTrue(
                    any("on-stop 优选全量副本新增第二轮提问" in body for body in agy_archived_texts),
                    agy_archived_texts,
                )

                # (b) 不含内置 sid 的普通转录传入前导连字符 --session-id 时，真实持久化 stop-masks.json 并完成遮蔽
                dash_tp = fake_home / ".codex" / "sessions" / "rollout-2026-12-19-dash.jsonl"
                dash_tp.parent.mkdir(parents=True, exist_ok=True)
                dash_tp.write_text(
                    "\n".join([
                        json.dumps({
                            "timestamp": "2026-12-19T08:20:00Z",
                            "type": "event_msg",
                            "payload": {
                                "type": "user_message",
                                "message": "核对无头标识 -leading-dash-stop-sid 的归档遮蔽效果",
                            },
                        }),
                        json.dumps({
                            "timestamp": "2026-12-19T08:20:05Z",
                            "type": "event_msg",
                            "payload": {"type": "agent_message", "message": "已核对。"},
                        }),
                    ]) + "\n",
                    encoding="utf-8",
                )
                rc_dash, res_dash = self._run_cli([
                    "on-stop",
                    "--client",
                    "codex",
                    f"--cwd={proj_dir}",
                    "--session-id=-leading-dash-stop-sid",
                    f"--transcript={dash_tp}",
                ])
                self.assertEqual(rc_dash, 0, res_dash)
                self.assertEqual(res_dash["written"], 1, res_dash)
                mask_file = state_dir / "redactions" / "stop-masks.json"
                self.assertTrue(mask_file.is_file())
                loaded_masks = history_store.load_stop_masks(mask_file)
                self.assertTrue(bool(loaded_masks))
                codex_archived = "\n".join(
                    p.read_text(encoding="utf-8") for p in lib_root.rglob("*.md") if "/codex/" in p.as_posix()
                )
                self.assertNotIn("-leading-dash-stop-sid", codex_archived)

            # 2. [P1-2] & [P1-3] & [P2-4] DSH role=="tool" 提问卡闭合、Codex 0.178.0 双标识 CardTracker 与 subagent 布尔值
            self.assertFalse(transcript_events.subagent({"source": {"subagent": False}}))
            self.assertFalse(transcript_events.subagent({"source": {"subagent": None}}))
            self.assertTrue(transcript_events.subagent({"source": {"subagent": {"parent_thread_id": "t1"}}}))

            dsh_hidden_tracker = transcript_events.CardTracker("dsh-hid")
            dsh_hidden_tracker.observe({"type": "tool/call", "data": {"callId": "c2", "name": "ask_user_question"}})
            self.assertIsNone(
                dsh_hidden_tracker.observe({
                    "type": "tool/result",
                    "data": {"hidden": True, "message": {"role": "tool", "toolCallId": "c2", "content": "x"}},
                })
            )
            self.assertEqual(
                dsh_hidden_tracker.observe({
                    "type": "tool/result",
                    "data": {"message": {"role": "tool", "toolCallId": "c2", "content": "ok"}},
                }),
                transcript_events.CardReply("completed"),
            )

            for init_sid in ("thr-0178", ""):
                codex_tracker = transcript_events.CardTracker(init_sid)
                codex_tracker.observe({
                    "type": "session_meta",
                    "payload": {"id": "thr-0178", "session_id": "outer-proc-1"},
                })
                codex_tracker.observe({
                    "type": "response_item",
                    "payload": {"type": "function_call", "call_id": "fc-1", "name": "request_user_input"},
                })
                self.assertIsNone(
                    codex_tracker.observe({
                        "type": "token_usage_record",
                        "payload": {"thread_id": "thr-0178", "session_id": "outer-proc-1"},
                    })
                )
                self.assertIsNone(
                    codex_tracker.observe({
                        "type": "session_meta",
                        "payload": {"id": "thr-0178", "session_id": "outer-proc-2"},
                    })
                )
                self.assertEqual(
                    codex_tracker.observe({
                        "type": "response_item",
                        "payload": {"type": "function_call_output", "call_id": "fc-1", "output": "done"},
                    }),
                    transcript_events.CardReply("completed"),
                )

            # 3. [P1-4] & [P2-5] _scripts_equivalent 校验全部 6 个同目录模块、拒绝相对路径 task_bin、Windows 无变更 install 含 needs_upgrade=False
            agy_dir = fake_home / ".gemini" / "config" / "plugins" / "user-guard" / "skills" / "cae-history" / "scripts"
            codex_dir = fake_home / ".codex" / "skills" / "cae-history" / "scripts"
            agy_dir.mkdir(parents=True, exist_ok=True)
            codex_dir.mkdir(parents=True, exist_ok=True)
            bundle_names = (
                "cae_history.py",
                "history_core.py",
                "history_store.py",
                "history_schedule.py",
                "transcript_events.py",
                "core.py",
            )
            for mname in bundle_names:
                content_b = f"# module {mname} v6.5\n".encode("utf-8")
                (agy_dir / mname).write_bytes(content_b)
                (codex_dir / mname).write_bytes(content_b)

            with mock.patch.dict(os.environ, iso_env, clear=False), mock.patch.object(Path, "home", return_value=fake_home):
                self.assertTrue(history_schedule._scripts_equivalent(str(codex_dir / "cae_history.py"), agy_dir / "cae_history.py"))
                (codex_dir / "transcript_events.py").write_bytes(b"# drifted sibling\n")
                self.assertFalse(history_schedule._scripts_equivalent(str(codex_dir / "cae_history.py"), agy_dir / "cae_history.py"))
                (codex_dir / "transcript_events.py").unlink()
                self.assertFalse(history_schedule._scripts_equivalent(str(codex_dir / "cae_history.py"), agy_dir / "cae_history.py"))

                py_stub = base / "py_bin" / "python.exe"
                py_stub.parent.mkdir(parents=True, exist_ok=True)
                py_stub.write_bytes(b"stub")
                self.assertFalse(history_schedule._interpreters_equivalent("python.exe", str(py_stub), windows=True))

                noop_xml = (
                    '<?xml version="1.0" encoding="UTF-16"?>'
                    '<Task xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">'
                    "<Principals><Principal><UserId>DOMAIN\\demo</UserId><LogonType>InteractiveToken</LogonType>"
                    "<RunLevel>LeastPrivilege</RunLevel></Principal></Principals>"
                    "<Triggers><TimeTrigger><Enabled>true</Enabled>"
                    "<Repetition><Interval>PT300M</Interval></Repetition></TimeTrigger></Triggers>"
                    "<Settings><Enabled>true</Enabled></Settings>"
                    f"<Actions><Exec><Command>{py_stub}</Command>"
                    f"<Arguments>{subprocess.list2cmdline(['-B', '-X', 'utf8', str(agy_dir / 'cae_history.py'), 'sync'])}</Arguments>"
                    "</Exec></Actions></Task>"
                )

                def _fake_win_invoke(cmd_args: list[str]) -> str:
                    if cmd_args[0].lower().endswith("whoami.exe"):
                        return '"DOMAIN\\demo","S-1-5-21-1000"\r\n'
                    return noop_xml

                with (
                    mock.patch.object(history_schedule.sys, "executable", str(py_stub)),
                    mock.patch.object(history_schedule, "_invoke", side_effect=_fake_win_invoke),
                ):
                    inst_noop = history_schedule._windows("install", agy_dir / "cae_history.py", False)
                self.assertEqual(inst_noop["state"], "registered")
                self.assertIs(inst_noop["needs_upgrade"], False)

            # 4. [P2] 含空格 Windows/DrvFS 用户名脱敏与 _virtual_drive 本地 NTFS vs 远程/FAT32 区分
            win_users_prefix = "C:\\" + "Users\\"
            wsl_users_prefix = "/mnt/c/" + "Users/"
            self.assertEqual(
                history_store.redact(win_users_prefix + r"Alice Smith\proj\solver.py"),
                r"[REDACTED]\proj\solver.py",
            )
            self.assertEqual(
                history_store.redact(wsl_users_prefix + "Alice Marie Smith/proj/solver.py"),
                "[REDACTED]/proj/solver.py",
            )
            self.assertEqual(
                history_store.redact("我们在 " + win_users_prefix + r"demo 里查看了 mesh\grid.msh"),
                r"我们在 [REDACTED] 里查看了 mesh\grid.msh",
            )
            self.assertEqual(
                history_store.redact("See " + wsl_users_prefix + "demo in src/main.py"),
                "See [REDACTED] in src/main.py",
            )

            if os.name == "nt":
                self.assertFalse(history_store._virtual_drive(base / "local_ntfs_probe.md"))
                self.assertTrue(history_store._virtual_drive(base / "My Drive" / "cloud_doc.md"))
                with mock.patch.object(history_store, "_win_volume_is_virtual", return_value=False):
                    self.assertFalse(history_store._virtual_drive(Path(r"D:\workspace\doc.md")))
                with mock.patch.object(history_store, "_win_volume_is_virtual", return_value=True):
                    self.assertTrue(history_store._virtual_drive(Path(r"G:\archive\doc.md")))

            import ctypes as ctypes_mod

            def _mock_k32(dtype: int, fs_name: str, vol_name: str = "Local"):
                fake_k32 = mock.MagicMock()
                fake_k32.GetDriveTypeW.return_value = dtype

                def _vol_info(_root, vbuf, _vlen, _s, _m, _f, fbuf, _flen):
                    vbuf.value = vol_name
                    fbuf.value = fs_name
                    return 1

                fake_k32.GetVolumeInformationW.side_effect = _vol_info
                return fake_k32

            with mock.patch.object(ctypes_mod, "windll", mock.MagicMock(kernel32=_mock_k32(3, "NTFS", "Data")), create=True):
                self.assertFalse(history_store._win_volume_is_virtual("D:\\"))
            with mock.patch.object(ctypes_mod, "windll", mock.MagicMock(kernel32=_mock_k32(3, "FAT32", "Google Drive")), create=True):
                self.assertTrue(history_store._win_volume_is_virtual("G:\\"))
            with mock.patch.object(ctypes_mod, "windll", mock.MagicMock(kernel32=_mock_k32(4, "NTFS", "NetShare")), create=True):
                self.assertTrue(history_store._win_volume_is_virtual("Z:\\"))

    def test_long_path_extended_drive_agy_user_items_and_on_stop_lock_busy(self) -> None:
        # 1. Antigravity ProtoJSON userInput.items 正常解码（不再静默丢失）
        agy_proto_row = {
            "type": "CORTEX_STEP_TYPE_USER_INPUT",
            "userInput": {"items": [{"text": "<USER_REQUEST>核对双曲守恒律特征通量分裂</USER_REQUEST>"}]},
        }
        decoded_agy = transcript_events.agy_input(agy_proto_row)
        self.assertIsNotNone(decoded_agy)
        self.assertEqual(decoded_agy.role, "user")
        self.assertIn("核对双曲守恒律特征通量分裂", decoded_agy.text)

        # 2. _cross_side_path_parts 兼容合法 Windows \\?\X:\ 前缀并拒绝 UNC、驱动器相对路径与 ..
        self.assertEqual(
            history_store._cross_side_path_parts(r"\\?\D:\科研项目\多相流求解"),
            ("drv", ("d", "科研项目", "多相流求解")),
        )
        for bad_ext_cwd in (
            r"\\?\UNC\server\share\proj",
            r"\\?\D:relative\proj",
            r"\\?\D:\科研项目\..\其他",
        ):
            with self.assertRaises(ValueError, msg=bad_ext_cwd):
                history_store._cross_side_path_parts(bad_ext_cwd)

        # 3. 真实 >=260 字符深层中文路径全链路：init、sync、search 与 since（含 zstd 与 AGY userInput.items）以及 on-stop 锁忙静默跳过
        with tempfile.TemporaryDirectory(prefix="test-hist-lp-") as tmp:
            base = Path(tmp).resolve()
            deep = base
            idx = 0
            while len(str(deep)) < 260:
                deep = deep / f"历史库深层中文路径核验{idx:02d}_网格收敛"
                idx += 1
            dest_parent = deep / "我的云端硬盘"
            fake_home = deep / "宿主目录"
            proj_dir = deep / "课题工作区"
            # POSIX SQLite os_unix.c MAX_PATHNAME 为 512 UTF-8 字节，state_dir 保持 >=260 字符且在 POSIX 下低于 512 字节
            state_dir = base / "本地状态"
            sidx = 0
            while len(str(state_dir)) < 265:
                state_dir = state_dir / f"hist_state_seg_{sidx:02d}_longpath"
                sidx += 1
            self.assertGreaterEqual(len(str(dest_parent)), 260)
            self.assertGreaterEqual(len(str(proj_dir)), 260)
            self.assertGreaterEqual(len(str(state_dir)), 260)

            agy_logs = (
                fake_home
                / ".gemini"
                / "antigravity"
                / "brain"
                / "44444444-5555-6666-7777-888888888888"
                / ".system_generated"
                / "logs"
            )
            dsh_sess_dir = fake_home / ".dsh" / "sessions" / "sess-lp-dsh"
            for d in (dest_parent, proj_dir, agy_logs, dsh_sess_dir, fake_home / ".codex", fake_home / ".claude"):
                core.win_fs_path(d).mkdir(parents=True, exist_ok=True)
            self.assertGreaterEqual(len(str(agy_logs / "transcript.jsonl")), 260)

            core.atomic_write_text(
                agy_logs / "transcript.jsonl",
                "\n".join([
                    json.dumps({
                        "step_index": 0,
                        "type": "CORTEX_STEP_TYPE_USER_INPUT",
                        "timestamp": "2026-12-19T12:00:00Z",
                        "cwd": str(proj_dir),
                        "userInput": {"items": [{"text": "<USER_REQUEST>深层长路径下验证 AGY 提问提取</USER_REQUEST>"}]},
                    }),
                    json.dumps({
                        "step_index": 1,
                        "type": "PLANNER_RESPONSE",
                        "timestamp": "2026-12-19T12:00:05Z",
                        "content": "已验证深层长路径提取正常。",
                    }),
                ]) + "\n",
            )
            ts_dsh = 1797681660000
            dsh_payload = (
                "\n".join([
                    json.dumps({"type": "session", "version": 4, "id": "sess-lp-dsh", "createdAt": ts_dsh, "cwd": str(proj_dir)}),
                    json.dumps({
                        "type": "user/message",
                        "seq": 1,
                        "time": ts_dsh + 1000,
                        "data": {"source": {"kind": "user"}, "message": {"role": "user", "content": "深层长路径 DSH 压缩流测试"}},
                    }),
                    json.dumps({
                        "type": "assistant/message",
                        "seq": 2,
                        "time": ts_dsh + 2000,
                        "data": {"message": {"role": "assistant", "content": "DSH 长路径解压归档成功。"}},
                    }),
                ]) + "\n"
            ).encode("utf-8")
            core.atomic_write_bytes(dsh_sess_dir / "session.v4.jsonl.zstd", zstd.compress(dsh_payload))

            if os.name == "nt":
                ext_dest = Path("\\\\?\\" + os.path.normpath(str(dest_parent)))
                self.assertEqual(history_store.safe_path(ext_dest), dest_parent)
                self.assertTrue(history_store._virtual_drive(ext_dest / "file.md"))
                self.assertTrue(
                    history_store.is_dsh_headless(
                        Path("\\\\?\\" + os.path.normpath(str(fake_home / ".dsh" / "headless-sessions" / "a.jsonl"))),
                        fake_home / ".dsh",
                    )
                )

            iso_env = {
                "UGUARD_HISTORY_STATE_DIR": str(state_dir),
                "HOME": str(fake_home),
                "USERPROFILE": str(fake_home),
                "CODEX_HOME": str(fake_home / ".codex"),
                "CLAUDE_CONFIG_DIR": str(fake_home / ".claude"),
                "DSH_HOME": str(fake_home / ".dsh"),
            }
            with mock.patch.dict(os.environ, iso_env, clear=False), mock.patch.object(Path, "home", return_value=fake_home):
                rc_init, res_init = self._run_cli([
                    "init", "--dest", str(dest_parent), "--device", "lpbox", "--project", f"lp={proj_dir}",
                ])
                self.assertEqual(rc_init, 0, res_init)
                self.assertEqual(res_init["status"], "ok", res_init)
                self.assertEqual(res_init["issues"], {})
                self.assertGreaterEqual(res_init["written"], 2)

                rc_srch, res_srch = self._run_cli(["search", "深层长路径下验证"])
                self.assertEqual(rc_srch, 0, res_srch)
                self.assertEqual(res_srch["count"], 1, res_srch)

                cwd_arg = ("\\\\?\\" + os.path.normpath(str(proj_dir))) if os.name == "nt" else str(proj_dir)
                rc_since, res_since = self._run_cli([
                    "since", "--after", "2026-12-19", "--cwd", cwd_arg, "--with-user-turns",
                ])
                self.assertEqual(rc_since, 0, res_since)
                self.assertEqual(res_since["status"], "ok", res_since)
                self.assertEqual(res_since["count"], 2, res_since)
                excerpts = [t["excerpt"] for it in res_since["items"] for t in it["user_turns"]]
                self.assertIn("深层长路径下验证 AGY 提问提取", excerpts)
                self.assertIn("深层长路径 DSH 压缩流测试", excerpts)

                # on-stop 遇到 history.lock 被并发占用时须静默返回 lock_busy 且不抛出未捕获异常
                with core.advisory_file_lock(state_dir / "history.lock", timeout_sec=1.0, dir_mode=0o700):
                    rc_busy, res_busy = self._run_cli([
                        "on-stop", "--client", "antigravity", f"--cwd={proj_dir}", "--session-id=lp-busy",
                    ])
                self.assertEqual(rc_busy, 0, res_busy)
                self.assertEqual(res_busy["status"], "skipped")
                self.assertEqual(res_busy["reason"], "lock_busy")
                self.assertEqual(res_busy["total_exported"], 0)

    def test_opencode_v265_wal_incremental_redaction_filtering_since_and_schedule(self) -> None:
        self.assertIn("question", transcript_events.QUESTION_CARD_TOOLS)

        with tempfile.TemporaryDirectory(prefix="test-hist-opencode-") as tmp:
            base = Path(tmp).resolve()
            dest_parent = base / "cloud_dest"
            dest_parent.mkdir()
            state_dir = base / "state"
            fake_home = base / "home"
            oc_data = base / "opencode_data"
            oc_cfg = base / "opencode_cfg"
            proj_ok = base / "proj_fem"
            proj_excl = base / "proj_secret"
            for d in (
                fake_home / ".codex",
                fake_home / ".claude",
                fake_home / ".dsh",
                oc_data,
                oc_cfg,
                proj_ok,
                proj_excl,
            ):
                d.mkdir(parents=True, exist_ok=True)

            # 1. 构造实测 OpenCode v2.6.5 表结构的 opencode.db 并保持未 checkpoint WAL 帧
            db_path = oc_data / "opencode.db"
            ts_base = 1797681600000  # 2026-12-19T12:00:00Z
            writer = sqlite3.connect(db_path)
            try:
                writer.execute("PRAGMA journal_mode=WAL")
                writer.execute("PRAGMA wal_autocheckpoint=0")
                writer.execute(
                    "CREATE TABLE project (id TEXT PRIMARY KEY, worktree TEXT, vcs TEXT, name TEXT, time_created INTEGER, time_updated INTEGER)"
                )
                writer.execute(
                    "CREATE TABLE session_v2 (id TEXT PRIMARY KEY, project_id TEXT, parent_id TEXT, directory TEXT, title TEXT, version TEXT, agent TEXT, model TEXT, time_created INTEGER, time_updated INTEGER, time_archived INTEGER)"
                )
                writer.execute(
                    "CREATE TABLE session_message (id TEXT PRIMARY KEY, session_id TEXT, type TEXT, seq INTEGER, time_created INTEGER, time_updated INTEGER, data TEXT)"
                )
                writer.execute(
                    "CREATE TABLE session_part (message_id TEXT, session_id TEXT, ordinal INTEGER, type TEXT, call_id TEXT, time_created INTEGER, time_updated INTEGER, data TEXT)"
                )

                writer.execute(
                    "INSERT INTO project VALUES (?, ?, ?, ?, ?, ?)",
                    ("proj_oc_fem_123456", str(proj_ok), "git", "fem", ts_base, ts_base),
                )
                writer.execute(
                    "INSERT INTO project VALUES (?, ?, ?, ?, ?, ?)",
                    ("proj_oc_sec_123456", str(proj_excl), "git", "sec", ts_base, ts_base),
                )

                # 会话 1：正常主会话（通过 session_v2.directory 匹配，含敏感凭据、用户路径、隐藏推理、工具调用与合成段）
                writer.execute(
                    "INSERT INTO session_v2 VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    ("ses_oc_main_000001", "proj_oc_fem_123456", None, str(proj_ok), "主会话", "2.6.5", "build", "openai/gpt-6.3-astra", ts_base, ts_base + 5000, None),
                )
                writer.execute(
                    "INSERT INTO session_message VALUES (?, ?, ?, ?, ?, ?, ?)",
                    ("msg_u1", "ses_oc_main_000001", "message", 1, ts_base + 1000, ts_base + 1000, json.dumps({"role": "user", "model": "openai/gpt-6.3-astra"})),
                )
                writer.execute(
                    "INSERT INTO session_part VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    ("msg_u1", "ses_oc_main_000001", 0, "text", None, ts_base + 1000, ts_base + 1000, json.dumps({"type": "text", "text": "合成提示不应导出", "synthetic": True})),
                )
                writer.execute(
                    "INSERT INTO session_part VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        "msg_u1",
                        "ses_oc_main_000001",
                        1,
                        "text",
                        None,
                        ts_base + 1000,
                        ts_base + 1000,
                        json.dumps({
                            "type": "text",
                            "text": (
                                "核对高阶间断有限元通量守恒，令牌 sk-opencode1234567890abcd "
                                r"路径 C:\Users\alice\work\solver.py 会话 ses_oc_main_000001"
                            ),
                        }),
                    ),
                )
                writer.execute(
                    "INSERT INTO session_message VALUES (?, ?, ?, ?, ?, ?, ?)",
                    ("msg_a1", "ses_oc_main_000001", "message", 2, ts_base + 2000, ts_base + 2000, json.dumps({"role": "assistant", "providerID": "openai", "modelID": "gpt-6.3-astra"})),
                )
                writer.execute(
                    "INSERT INTO session_part VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    ("msg_a1", "ses_oc_main_000001", 0, "reasoning", None, ts_base + 2000, ts_base + 2000, json.dumps({"type": "reasoning", "text": "内部隐藏推理链绝不可导出"})),
                )
                writer.execute(
                    "INSERT INTO session_part VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        "msg_a1",
                        "ses_oc_main_000001",
                        1,
                        "tool",
                        "call_01",
                        ts_base + 2100,
                        ts_base + 2100,
                        json.dumps({
                            "type": "tool",
                            "tool": "read",
                            "state": {"status": "completed", "output": "Bearer secret-tool-output-999999"},
                        }),
                    ),
                )
                writer.execute(
                    "INSERT INTO session_part VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        "msg_a1",
                        "ses_oc_main_000001",
                        2,
                        "tool-invocation",
                        "call_02",
                        ts_base + 2200,
                        ts_base + 2200,
                        json.dumps({"type": "tool-invocation", "toolInvocation": {"toolName": "grep", "args": {"q": "flux"}}}),
                    ),
                )
                writer.execute(
                    "INSERT INTO session_part VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    ("msg_a1", "ses_oc_main_000001", 3, "text", None, ts_base + 2300, ts_base + 2300, json.dumps({"type": "text", "text": "已完成数值通量守恒性核查。"})),
                )

                # 会话 2：directory 为空，通过 project.worktree 回退匹配已配置课题
                writer.execute(
                    "INSERT INTO session_v2 VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    ("ses_oc_wt_000002", "proj_oc_fem_123456", "", "", "工作树回退会话", "2.6.5", "build", "google-ai-plan/gemini-4-neon", ts_base + 10000, ts_base + 12000, 0),
                )
                writer.execute(
                    "INSERT INTO session_message VALUES (?, ?, ?, ?, ?, ?, ?)",
                    ("msg_wt_u1", "ses_oc_wt_000002", "user", 1, ts_base + 10000, ts_base + 10000, json.dumps({"role": "user"})),
                )
                writer.execute(
                    "INSERT INTO session_part VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    ("msg_wt_u1", "ses_oc_wt_000002", 0, "text", None, ts_base + 10000, ts_base + 10000, json.dumps({"type": "text", "text": "通过 project.worktree 匹配课题的网格检查提问"})),
                )
                writer.execute(
                    "INSERT INTO session_message VALUES (?, ?, ?, ?, ?, ?, ?)",
                    ("msg_wt_a1", "ses_oc_wt_000002", "assistant", 2, ts_base + 11000, ts_base + 11000, json.dumps({"role": "assistant"})),
                )
                writer.execute(
                    "INSERT INTO session_part VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    ("msg_wt_a1", "ses_oc_wt_000002", 0, "text", None, ts_base + 11000, ts_base + 11000, json.dumps({"type": "text", "text": "工作树回退会话回复正常。"})),
                )

                # 会话 3：内部子代理子会话（parent_id 非空，必须跳过）
                writer.execute(
                    "INSERT INTO session_v2 VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    ("ses_oc_sub_000003", "proj_oc_fem_123456", "ses_oc_main_000001", str(proj_ok), "内部子代理", "2.6.5", "explore", "openai/gpt-6.3-astra", ts_base + 20000, ts_base + 21000, None),
                )
                writer.execute(
                    "INSERT INTO session_message VALUES (?, ?, ?, ?, ?, ?, ?)",
                    ("msg_sub_u1", "ses_oc_sub_000003", "user", 1, ts_base + 20000, ts_base + 20000, json.dumps({"role": "user"})),
                )
                writer.execute(
                    "INSERT INTO session_part VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    ("msg_sub_u1", "ses_oc_sub_000003", 0, "text", None, ts_base + 20000, ts_base + 20000, json.dumps({"type": "text", "text": "内部子代理独有标记不可归档"})),
                )

                # 会话 4：临时归档探针会话（time_archived 非空，默认必须跳过）
                writer.execute(
                    "INSERT INTO session_v2 VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    ("ses_oc_arch_00004", "proj_oc_fem_123456", None, str(proj_ok), "探针", "2.6.5", "readonly-clean", "openai/gpt-6.3-astra", ts_base + 30000, ts_base + 31000, ts_base + 32000),
                )
                writer.execute(
                    "INSERT INTO session_message VALUES (?, ?, ?, ?, ?, ?, ?)",
                    ("msg_arch_u1", "ses_oc_arch_00004", "user", 1, ts_base + 30000, ts_base + 30000, json.dumps({"role": "user"})),
                )
                writer.execute(
                    "INSERT INTO session_part VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    ("msg_arch_u1", "ses_oc_arch_00004", 0, "text", None, ts_base + 30000, ts_base + 30000, json.dumps({"type": "text", "text": "临时归档探针标记不可归档"})),
                )

                # 会话 5：位于 --exclude 目录下的会话（必须排除）
                writer.execute(
                    "INSERT INTO session_v2 VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    ("ses_oc_excl_00005", "proj_oc_sec_123456", None, str(proj_excl), "排除课题", "2.6.5", "build", "openai/gpt-6.3-astra", ts_base + 40000, ts_base + 41000, None),
                )
                writer.execute(
                    "INSERT INTO session_message VALUES (?, ?, ?, ?, ?, ?, ?)",
                    ("msg_excl_u1", "ses_oc_excl_00005", "user", 1, ts_base + 40000, ts_base + 40000, json.dumps({"role": "user"})),
                )
                writer.execute(
                    "INSERT INTO session_part VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    ("msg_excl_u1", "ses_oc_excl_00005", 0, "text", None, ts_base + 40000, ts_base + 40000, json.dumps({"type": "text", "text": "排除目录机密讨论不可归档"})),
                )
                writer.commit()

                # 确认未 checkpoint WAL 存在
                wal_path = Path(str(db_path) + "-wal")
                self.assertTrue(wal_path.is_file())
                self.assertGreater(wal_path.stat().st_size, 0)

                iso_env = {
                    "UGUARD_HISTORY_STATE_DIR": str(state_dir),
                    "HOME": str(fake_home),
                    "USERPROFILE": str(fake_home),
                    "CODEX_HOME": str(fake_home / ".codex"),
                    "CLAUDE_CONFIG_DIR": str(fake_home / ".claude"),
                    "DSH_HOME": str(fake_home / ".dsh"),
                    "OPENCODE_DATA_DIR": str(oc_data),
                    "OPENCODE_CONFIG_DIR": str(oc_cfg),
                }
                with mock.patch.dict(os.environ, iso_env, clear=False), mock.patch.object(Path, "home", return_value=fake_home):
                    # 路径保护：拒绝向包含 .opencode 的目录初始化历史库
                    oc_bad_dest = base / ".opencode" / "archive"
                    oc_bad_dest.mkdir(parents=True)
                    rc_bad_dest, res_bad_dest = self._run_cli([
                        "init", "--dest", str(oc_bad_dest), "--device", "ocbox",
                    ])
                    self.assertEqual(rc_bad_dest, 2, res_bad_dest)
                    self.assertEqual(res_bad_dest["error"], "unsafe_destination")

                    # 首次初始化归档（OpenCode WAL 活跃未 checkpoint）
                    rc_init, res_init = self._run_cli([
                        "init", "--dest", str(dest_parent), "--device", "ocbox",
                        "--project", f"fem={proj_ok}",
                        "--exclude", str(proj_excl),
                    ])
                    self.assertEqual(rc_init, 0, res_init)
                    self.assertEqual(res_init["status"], "ok", res_init)
                    self.assertEqual(res_init["issues"], {})
                    self.assertEqual(res_init["written"], 2, res_init)

                    lib_root = dest_parent / history_store.LIBRARY
                    oc_docs = sorted(lib_root.rglob("opencode/**/*.md"))
                    self.assertEqual(len(oc_docs), 2, oc_docs)
                    combined = "\n".join(p.read_text(encoding="utf-8") for p in oc_docs)
                    self.assertIn("核对高阶间断有限元通量守恒", combined)
                    self.assertIn("已完成数值通量守恒性核查。", combined)
                    self.assertIn("调用工具: read", combined)
                    self.assertIn("调用工具: grep", combined)
                    self.assertIn("通过 project.worktree 匹配课题的网格检查提问", combined)
                    # 脱敏与过滤核验
                    for forbidden in (
                        "sk-opencode1234567890abcd",
                        "alice",
                        "ses_oc_main_000001",
                        "合成提示不应导出",
                        "内部隐藏推理链绝不可导出",
                        "secret-tool-output-999999",
                        "内部子代理独有标记不可归档",
                        "临时归档探针标记不可归档",
                        "排除目录机密讨论不可归档",
                    ):
                        self.assertNotIn(forbidden, combined, forbidden)

                    # 2. WAL 增量追加第二轮发言，sync 增量更新且无多余历史修订
                    writer.execute(
                        "INSERT INTO session_message VALUES (?, ?, ?, ?, ?, ?, ?)",
                        ("msg_u2", "ses_oc_main_000001", "message", 3, ts_base + 50000, ts_base + 50000, json.dumps({"role": "user"})),
                    )
                    writer.execute(
                        "INSERT INTO session_part VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        ("msg_u2", "ses_oc_main_000001", 0, "text", None, ts_base + 50000, ts_base + 50000, json.dumps({"type": "text", "text": "追加第二轮：校验刚度矩阵条件数"})),
                    )
                    writer.execute(
                        "INSERT INTO session_message VALUES (?, ?, ?, ?, ?, ?, ?)",
                        ("msg_a2", "ses_oc_main_000001", "message", 4, ts_base + 51000, ts_base + 51000, json.dumps({"role": "assistant"})),
                    )
                    writer.execute(
                        "INSERT INTO session_part VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        ("msg_a2", "ses_oc_main_000001", 0, "text", None, ts_base + 51000, ts_base + 51000, json.dumps({"type": "text", "text": "条件数处于稳定区间。"})),
                    )
                    writer.commit()

                    rc_sync, res_sync = self._run_cli(["sync"])
                    self.assertEqual(rc_sync, 0, res_sync)
                    self.assertEqual(res_sync["status"], "ok", res_sync)
                    self.assertEqual(res_sync["written"], 1, res_sync)
                    self.assertEqual(list(lib_root.rglob("历史修订/*.md")), [])

                    # 3. FTS5 search 与 since（支持 --client opencode 与短别名 --client oc）
                    rc_srch, res_srch = self._run_cli(["search", "刚度矩阵条件数", "--client", "opencode"])
                    self.assertEqual(rc_srch, 0, res_srch)
                    self.assertEqual(res_srch["count"], 1, res_srch)

                    rc_srch_oc, res_srch_oc = self._run_cli(["search", "刚度矩阵条件数", "--client", "oc"])
                    self.assertEqual(rc_srch_oc, 0, res_srch_oc)
                    self.assertEqual(res_srch_oc["count"], 1, res_srch_oc)

                    before_since_snap = self._snapshot_dir(state_dir)
                    rc_since, res_since = self._run_cli([
                        "since", "--after", "2026-12-19", "--project", "fem", "--client", "opencode", "--with-user-turns",
                    ])
                    self.assertEqual(rc_since, 0, res_since)
                    self.assertEqual(res_since["status"], "ok", res_since)
                    self.assertEqual(res_since["count"], 2, res_since)
                    self.assertEqual(res_since["filters"]["client"], "opencode")
                    self.assertEqual(sorted(it["user_turn_count"] for it in res_since["items"]), [1, 2])
                    excerpts = [t["excerpt"] for it in res_since["items"] for t in it["user_turns"]]
                    self.assertTrue(any("追加第二轮：校验刚度矩阵条件数" in e for e in excerpts))
                    self.assertTrue(any("通过 project.worktree 匹配课题的网格检查提问" in e for e in excerpts))
                    self.assertFalse(any("sk-opencode1234567890abcd" in e for e in excerpts))

                    rc_since_oc, res_since_oc = self._run_cli([
                        "since", "--after", "2026-12-19", "--cwd", str(proj_ok), "--client", "oc",
                    ])
                    self.assertEqual(rc_since_oc, 0, res_since_oc)
                    self.assertEqual(res_since_oc["count"], 2, res_since_oc)
                    self.assertEqual(res_since_oc["filters"]["client"], "opencode")
                    self.assertEqual(before_since_snap, self._snapshot_dir(state_dir))

                    # 4. history_schedule 受管路径包含 OpenCode（OPENCODE_CONFIG_DIR / XDG_CONFIG_HOME / ~/.config/opencode）
                    agy_dir = fake_home / ".gemini" / "config" / "plugins" / "user-guard" / "skills" / "cae-history" / "scripts"
                    oc_dir = oc_cfg / "skills" / "cae-history" / "scripts"
                    agy_dir.mkdir(parents=True, exist_ok=True)
                    oc_dir.mkdir(parents=True, exist_ok=True)
                    for mname in history_schedule._HISTORY_SCRIPT_BUNDLE:
                        payload_b = f"# bundle {mname} v6.5\n".encode("utf-8")
                        (agy_dir / mname).write_bytes(payload_b)
                        (oc_dir / mname).write_bytes(payload_b)
                    self.assertTrue(
                        history_schedule._scripts_equivalent(str(oc_dir / "cae_history.py"), agy_dir / "cae_history.py")
                    )
            finally:
                writer.close()

            # 5. OpenCode 数据目录与配置目录 POSIX XDG 回退优先级核验
            class _PosixOsProxy:
                name = "posix"

                def __getattr__(self, attr: str):
                    return getattr(os, attr)

            xdg_data = base / "xdg_data"
            xdg_cfg = base / "xdg_cfg"
            with (
                mock.patch.dict(
                    os.environ,
                    {"OPENCODE_DATA_DIR": "", "XDG_DATA_HOME": str(xdg_data), "OPENCODE_CONFIG_DIR": "", "XDG_CONFIG_HOME": str(xdg_cfg)},
                    clear=False,
                ),
                mock.patch.object(history_core, "os", _PosixOsProxy()),
                mock.patch.object(history_schedule, "os", _PosixOsProxy()),
                mock.patch.object(Path, "home", return_value=fake_home),
            ):
                self.assertEqual(history_core._opencode_data_dir(), history_store.policy_path(xdg_data / "opencode"))
                self.assertEqual(history_schedule._opencode_config_root(fake_home), xdg_cfg / "opencode")

            with (
                mock.patch.dict(
                    os.environ,
                    {"OPENCODE_DATA_DIR": "", "XDG_DATA_HOME": "", "OPENCODE_CONFIG_DIR": "", "XDG_CONFIG_HOME": ""},
                    clear=False,
                ),
                mock.patch.object(Path, "home", return_value=fake_home),
            ):
                self.assertEqual(
                    history_core._opencode_data_dir(),
                    history_store.policy_path(fake_home / ".local" / "share" / "opencode"),
                )
                self.assertEqual(
                    history_schedule._opencode_config_root(fake_home),
                    fake_home / ".config" / "opencode",
                )

    def test_a15_a16_pending_packet_budget_unit_bytes_cap_and_opencode_reclassification(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-hist-a15-a16-") as tmp:
            base = Path(tmp).resolve()

            # 1. history_schedule._unit_bytes 拒绝超过 64 KiB 的单元文件
            big_unit = base / "oversize.service"
            big_unit.write_bytes(b"A" * (64 * 1024 + 1))
            with self.assertRaises(ValueError):
                history_schedule._unit_bytes(big_unit)

            # 2. A15: 近上限正文经 JSON 转义后 pending/*.json 超过 MAX_DOCUMENT 但 <= MAX_PENDING_PACKET 仍可正常 queue/flush
            dest_a15 = base / "dest_a15"
            dest_a15.mkdir()
            state_a15 = base / "state_a15"
            (state_a15 / "pending").mkdir(parents=True)
            lib_key = history_store.enroll(dest_a15, None, False)
            cfg_a15 = {
                "schema": 1,
                "enabled": True,
                "device": "box-0123456789abcdef",
                "alias": "box",
                "side": "win",
                "dest": str(dest_a15),
                "projects": {},
                "library": lib_key,
                "exclude": [],
            }
            src_origin = str(base / "src_rollout.jsonl")
            item_a15 = {
                "kind": "独立对话",
                "project": "unassigned",
                "device": cfg_a15["device"],
                "side": cfg_a15["side"],
                "client": "codex",
                "stamp": "2026-12-20T01:00:00Z",
                "month": "2026-12",
                "key": "2026-12-20-a15test000001",
                "_sources": [src_origin],
            }
            escaped_body = '"\n' * 2000  # 4000 字节纯正文，JSON 转义后约 8200+ 字节
            self.assertEqual(len(escaped_body.encode("utf-8")), 4000)
            with (
                mock.patch.object(history_store, "MAX_DOCUMENT", 4096),
                mock.patch.object(history_store, "MAX_PENDING_PACKET", 4096 * 2 + 1024),
            ):
                info_q = history_store.queue(state_a15, item_a15, escaped_body, False)
                pending_files = list((state_a15 / "pending").glob("*.json"))
                self.assertEqual(len(pending_files), 1)
                self.assertGreater(pending_files[0].stat().st_size, 4096)
                self.assertIn(info_q["path"], history_store.pending_paths(state_a15))
                issues_a15: list[str] = []
                written_a15 = history_store.flush(state_a15, cfg_a15, issues_a15)
                self.assertEqual(written_a15, 1)
                self.assertEqual(issues_a15, [])
                delivered = dest_a15 / history_store.LIBRARY / info_q["path"]
                self.assertEqual(delivered.read_text(encoding="utf-8"), escaped_body)

                # 超过纯正文上限 MAX_DOCUMENT 仍严格拒绝
                with self.assertRaises(ValueError):
                    history_store.queue(state_a15, item_a15, "x" * 4097, False)

            # 3. A16: OpenCode 项目会话接入 _project_moves 与 sources.json cache，新增子项目映射后消除跨项目重复现行副本
            dest_a16 = base / "dest_a16"
            dest_a16.mkdir()
            state_a16 = base / "state_a16"
            fake_home = base / "home_a16"
            oc_data = base / "oc_data_a16"
            oc_data.mkdir(parents=True)
            parent_proj = base / "work_parent"
            child_proj = parent_proj / "sub_fem"
            child_proj.mkdir(parents=True)

            db_path = oc_data / "opencode.db"
            ts_base = 1797724800000
            con = sqlite3.connect(db_path)
            try:
                con.execute("PRAGMA journal_mode=WAL")
                con.execute("CREATE TABLE project (id TEXT PRIMARY KEY, worktree TEXT NOT NULL)")
                con.execute(
                    "CREATE TABLE session_v2 (id TEXT PRIMARY KEY, project_id TEXT, parent_id TEXT, "
                    "directory TEXT, time_created INTEGER, time_updated INTEGER, time_archived INTEGER)"
                )
                con.execute(
                    "CREATE TABLE session_message (id TEXT PRIMARY KEY, session_id TEXT NOT NULL, "
                    "role TEXT, seq INTEGER, time_created INTEGER, time_updated INTEGER, data TEXT)"
                )
                con.execute(
                    "CREATE TABLE session_part (message_id TEXT NOT NULL, session_id TEXT NOT NULL, "
                    "seq INTEGER, type TEXT, synthetic INTEGER, time_created INTEGER, time_updated INTEGER, data TEXT)"
                )
                con.execute("INSERT INTO project VALUES ('proj_p', ?)", (str(parent_proj),))
                # 会话 1：位于子目录 parent/sub_fem，后续新增 sub_fem 项目后须重归属至 sub_fem
                con.execute(
                    "INSERT INTO session_v2 VALUES ('ses_oc_child_move', 'proj_p', NULL, ?, ?, ?, NULL)",
                    (str(child_proj), ts_base, ts_base + 2000),
                )
                con.execute(
                    "INSERT INTO session_message VALUES ('m_c1', 'ses_oc_child_move', 'user', 1, ?, ?, ?)",
                    (ts_base, ts_base, json.dumps({"role": "user"})),
                )
                con.execute(
                    "INSERT INTO session_part VALUES ('m_c1', 'ses_oc_child_move', 0, 'text', 0, ?, ?, ?)",
                    (ts_base, ts_base, json.dumps({"type": "text", "text": "子课题网格自适应唯一检索标记 A16_CHILD_TOKEN"})),
                )
                # 会话 2：位于父目录 parent，须保留在父项目中不被误重归属
                con.execute(
                    "INSERT INTO session_v2 VALUES ('ses_oc_parent_stay', 'proj_p', NULL, ?, ?, ?, NULL)",
                    (str(parent_proj), ts_base + 5000, ts_base + 6000),
                )
                con.execute(
                    "INSERT INTO session_message VALUES ('m_p1', 'ses_oc_parent_stay', 'user', 1, ?, ?, ?)",
                    (ts_base + 5000, ts_base + 5000, json.dumps({"role": "user"})),
                )
                con.execute(
                    "INSERT INTO session_part VALUES ('m_p1', 'ses_oc_parent_stay', 0, 'text', 0, ?, ?, ?)",
                    (ts_base + 5000, ts_base + 5000, json.dumps({"type": "text", "text": "父课题保留会话标记 A16_PARENT_TOKEN"})),
                )
                con.commit()
            finally:
                con.close()

            iso_env = {
                "UGUARD_HISTORY_STATE_DIR": str(state_a16),
                "HOME": str(fake_home),
                "USERPROFILE": str(fake_home),
                "CODEX_HOME": str(fake_home / ".codex"),
                "CLAUDE_CONFIG_DIR": str(fake_home / ".claude"),
                "DSH_HOME": str(fake_home / ".dsh"),
                "OPENCODE_DATA_DIR": str(oc_data),
            }
            with mock.patch.dict(os.environ, iso_env, clear=False), mock.patch.object(Path, "home", return_value=fake_home):
                rc1, res1 = self._run_cli([
                    "init", "--dest", str(dest_a16), "--device", "ocmove", "--project", f"parent={parent_proj}",
                ])
                self.assertEqual(rc1, 0, res1)
                self.assertEqual(res1["written"], 2, res1)
                sources_cache = json.loads((state_a16 / "sources.json").read_text(encoding="utf-8"))
                self.assertIn(history_store.digest("opencode-db", "ses_oc_child_move"), sources_cache)

                # 新增子项目映射并执行 init（重归属证明）
                rc2, res2 = self._run_cli([
                    "init", "--dest", str(dest_a16), "--device", "ocmove", "--project", f"subfem={child_proj}",
                ])
                self.assertEqual(rc2, 0, res2)
                self.assertEqual(res2["status"], "ok", res2)
                self.assertEqual(res2["observations"].get("project_reclassified"), 1, res2)

                # 检索 A16_CHILD_TOKEN 仅命中子项目的 1 条现行副本（无跨项目重复）
                rc_s, res_s = self._run_cli(["search", "A16_CHILD_TOKEN", "--client", "opencode"])
                self.assertEqual(rc_s, 0, res_s)
                self.assertEqual(res_s["count"], 1, res_s)
                self.assertIn("subfem-", res_s["items"][0]["project"])

                # 父课题会话仍在 parent 中正常可见
                rc_p, res_p = self._run_cli(["search", "A16_PARENT_TOKEN", "--client", "opencode"])
                self.assertEqual(rc_p, 0, res_p)
                self.assertEqual(res_p["count"], 1, res_p)
                self.assertIn("parent-", res_p["items"][0]["project"])

    def test_wave4_zstd_eof_abort_opencode_cols_redaction_stop_masks_search_status_and_systemd_noop(self) -> None:
        import inspect
        import stat as stat_mod

        with tempfile.TemporaryDirectory(prefix="test-hist-w4-") as tmp:
            base = Path(tmp).resolve()
            dest = base / "dest_w4"
            dest.mkdir()
            state_dir = base / "state_w4"
            fake_home = base / "home_w4"
            proj_ok = base / "proj_ok"
            proj_secret = proj_ok / "forbidden_sub"
            proj_secret.mkdir(parents=True)
            oc_data = base / "oc_data_w4"
            oc_data.mkdir(parents=True)

            # 1. DSH .zstd 截断流（EOFError）、中途损坏帧（ZstdError）与中途超限（oversize_session）必须整场中止，严禁半截正文入队
            dsh_sessions = fake_home / ".dsh" / "sessions"
            (dsh_sessions / "dsh_eof_sess").mkdir(parents=True)
            valid_dsh_prefix = (
                json.dumps({
                    "type": "user/message",
                    "timestamp": "2026-12-20T01:00:00Z",
                    "data": {"cwd": str(proj_ok), "content": "HALF_BAKED_EOF_TOKEN 绝不可写入云盘"},
                })
                + "\n"
            ).encode("utf-8")
            full_frame = zstd.compress(valid_dsh_prefix + (b'{"type":"assistant/message","data":{"content":"' + b"X" * 512 + b'"}}\n'))
            # 截去帧尾制造未闭合截断流（触发 DecompressReader EOFError 或 ZstdError）
            eof_zst = dsh_sessions / "dsh_eof_sess" / "session.v4.jsonl.zstd"
            eof_zst.write_bytes(full_frame[:-6])

            # 两个拼接帧：首帧合法产出 1 行，第二帧损坏，必须在产出首行后抛出 ValueError 中止整场会话
            (dsh_sessions / "dsh_mid_corrupt").mkdir(parents=True)
            mid_corrupt_zst = dsh_sessions / "dsh_mid_corrupt" / "session.v4.jsonl.zstd"
            frame1 = zstd.compress(
                (
                    json.dumps({
                        "type": "user/message",
                        "timestamp": "2026-12-20T01:05:00Z",
                        "data": {"cwd": str(proj_ok), "content": "HALF_BAKED_MID_CORRUPT_TOKEN 绝不可写入云盘"},
                    })
                    + "\n"
                ).encode("utf-8")
            )
            mid_corrupt_zst.write_bytes(frame1 + b"\x28\xb5\x2f\xfd\xff\x00\x01corrupt_tail")

            mid_issues: list[str] = []
            gen = cae_history.decompress_zstd_lines(mid_corrupt_zst, mid_issues)
            first_yielded = next(gen)
            self.assertIn(b"HALF_BAKED_MID_CORRUPT_TOKEN", first_yielded)
            with self.assertRaises(ValueError):
                list(gen)
            self.assertIn("unreadable_compressed", mid_issues)

            # 合法 DSH 会话（同时验证 session.v4.jsonl 与 session.jsonl 固定文件名不被误脱敏）
            (dsh_sessions / "dsh_clean_sess").mkdir(parents=True)
            clean_dsh_zst = dsh_sessions / "dsh_clean_sess" / "session.v4.jsonl.zstd"
            clean_dsh_zst.write_bytes(
                zstd.compress(
                    (
                        json.dumps({
                            "type": "user/message",
                            "timestamp": "2026-12-20T01:10:00Z",
                            "data": {
                                "cwd": str(proj_ok),
                                "content": "请检查 session.v4.jsonl 与 session.jsonl 的日志切分格式",
                            },
                        })
                        + "\n"
                    ).encode("utf-8")
                )
            )

            # 2. AGY transcript_full.jsonl：内联 </USER_REQUEST> 不提前截断，且 transcript_full 字面量不被误脱敏
            agy_logs = (
                fake_home
                / ".gemini"
                / "antigravity"
                / "brain"
                / "88888888-4444-4444-8888-999999999999"
                / ".system_generated"
                / "logs"
            )
            agy_logs.mkdir(parents=True)
            (agy_logs / "transcript_full.jsonl").write_text(
                "\n".join([
                    json.dumps({
                        "step_index": 0,
                        "type": "USER_INPUT",
                        "timestamp": "2026-12-20T02:00:00Z",
                        "cwd": str(proj_ok),
                        "content": (
                            "<USER_REQUEST>排查内联 </USER_REQUEST> 之后在 transcript_full 中的完整保留文本</USER_REQUEST>"
                            "<ADDITIONAL_METADATA><GRILL_ME>off</GRILL_ME></ADDITIONAL_METADATA>"
                        ),
                    }),
                    json.dumps({
                        "step_index": 1,
                        "type": "PLANNER_RESPONSE",
                        "timestamp": "2026-12-20T02:00:05Z",
                        "content": "已确认保留。",
                    }),
                ]) + "\n",
                encoding="utf-8",
            )

            # 3. OpenCode opencode.db：表级 role、seq 排序、表级 synthetic/ignored 过滤、消息级 path.cwd 禁区排除与损坏 JSON 标记
            oc_db = oc_data / "opencode.db"
            ts0 = 1797811200000
            con = sqlite3.connect(oc_db)
            try:
                con.execute("CREATE TABLE project (id TEXT PRIMARY KEY, worktree TEXT NOT NULL)")
                con.execute(
                    "CREATE TABLE session_v2 (id TEXT PRIMARY KEY, project_id TEXT, parent_id TEXT, "
                    "directory TEXT, time_created INTEGER, time_updated INTEGER, time_archived INTEGER)"
                )
                con.execute(
                    "CREATE TABLE session_message (id TEXT PRIMARY KEY, session_id TEXT NOT NULL, "
                    "role TEXT, seq INTEGER, time_created INTEGER, time_updated INTEGER, data TEXT)"
                )
                con.execute(
                    "CREATE TABLE session_part (message_id TEXT NOT NULL, session_id TEXT NOT NULL, "
                    "seq INTEGER, type TEXT, synthetic INTEGER, ignored INTEGER, "
                    "time_created INTEGER, time_updated INTEGER, data TEXT)"
                )
                con.execute("INSERT INTO project VALUES ('proj_ok', ?)", (str(proj_ok),))

                # 会话 A：仅表列声明 role，分段乱序写入但按 seq=1,2 排序，且含列级 synthetic=1 与 ignored=1 及一条损坏消息 JSON
                con.execute(
                    "INSERT INTO session_v2 VALUES ('oc_col_seq', 'proj_ok', NULL, ?, ?, ?, NULL)",
                    (str(proj_ok), ts0, ts0 + 1000),
                )
                con.execute(
                    "INSERT INTO session_message VALUES ('m1', 'oc_col_seq', 'user', 1, ?, ?, ?)",
                    (ts0, ts0, "{}"),
                )
                # 先插入 seq=2，再插入 seq=1（相同 time_created），同时插入列级 synthetic=1 与 ignored=1
                con.execute(
                    "INSERT INTO session_part VALUES ('m1', 'oc_col_seq', 2, 'text', 0, 0, ?, ?, ?)",
                    (ts0, ts0, json.dumps({"text": "SEQ_SECOND_PART"})),
                )
                con.execute(
                    "INSERT INTO session_part VALUES ('m1', 'oc_col_seq', 1, 'text', 0, 0, ?, ?, ?)",
                    (ts0, ts0, json.dumps({"text": "SEQ_FIRST_PART"})),
                )
                con.execute(
                    "INSERT INTO session_part VALUES ('m1', 'oc_col_seq', 0, 'text', 1, 0, ?, ?, ?)",
                    (ts0, ts0, json.dumps({"text": "COL_SYNTHETIC_LEAK"})),
                )
                con.execute(
                    "INSERT INTO session_part VALUES ('m1', 'oc_col_seq', 3, 'text', 0, 1, ?, ?, ?)",
                    (ts0, ts0, json.dumps({"text": "COL_IGNORED_LEAK"})),
                )
                con.execute(
                    "INSERT INTO session_message VALUES ('m_bad_json', 'oc_col_seq', 'assistant', 2, ?, ?, ?)",
                    (ts0 + 500, ts0 + 500, "{corrupt_json_payload"),
                )

                # 会话 B：会话头 directory 为允许的 proj_ok，但消息 mdata.path.cwd 切入禁区 proj_secret，必须整场排除
                con.execute(
                    "INSERT INTO session_v2 VALUES ('oc_msg_excl', 'proj_ok', NULL, ?, ?, ?, NULL)",
                    (str(proj_ok), ts0 + 2000, ts0 + 3000),
                )
                con.execute(
                    "INSERT INTO session_message VALUES ('me1', 'oc_msg_excl', 'user', 1, ?, ?, ?)",
                    (ts0 + 2000, ts0 + 2000, json.dumps({"role": "user", "path": {"cwd": str(proj_secret)}})),
                )
                con.execute(
                    "INSERT INTO session_part VALUES ('me1', 'oc_msg_excl', 1, 'text', 0, 0, ?, ?, ?)",
                    (ts0 + 2000, ts0 + 2000, json.dumps({"text": "FORBIDDEN_MSG_PATH_CWD_LEAK"})),
                )
                con.commit()
            finally:
                con.close()

            # 4. 预先创建空的 state/redactions 目录（无 stop-masks.json），验证 load_stop_masks 与 init/sync 不抛 FileNotFoundError
            (state_dir / "redactions").mkdir(parents=True, exist_ok=True)
            self.assertEqual(history_store.load_stop_masks(state_dir / "redactions" / "stop-masks.json"), {})

            iso_env = {
                "UGUARD_HISTORY_STATE_DIR": str(state_dir),
                "HOME": str(fake_home),
                "USERPROFILE": str(fake_home),
                "CODEX_HOME": str(fake_home / ".codex"),
                "CLAUDE_CONFIG_DIR": str(fake_home / ".claude"),
                "DSH_HOME": str(fake_home / ".dsh"),
                "OPENCODE_DATA_DIR": str(oc_data),
            }
            with mock.patch.dict(os.environ, iso_env, clear=False), mock.patch.object(Path, "home", return_value=fake_home):
                rc_init, res_init = self._run_cli([
                    "init",
                    "--dest",
                    str(dest),
                    "--device",
                    "w4box",
                    "--project",
                    f"w4p={proj_ok}",
                    "--exclude",
                    str(proj_secret),
                ])
                self.assertEqual(rc_init, 0, res_init)
                self.assertIn("unreadable_compressed", res_init["issues"])
                self.assertIn("invalid_sqlite_message", res_init["issues"])

                # 含损坏 JSON 的 OpenCode 会话不得标为 _clean 写入 sources.json
                sources_data = json.loads((state_dir / "sources.json").read_text(encoding="utf-8"))
                self.assertNotIn(history_store.digest("opencode-db", "oc_col_seq"), sources_data)

                lib_root = dest / history_store.LIBRARY
                all_md = "\n".join(p.read_text(encoding="utf-8") for p in lib_root.rglob("*.md"))
                self.assertNotIn("HALF_BAKED_EOF_TOKEN", all_md)
                self.assertNotIn("HALF_BAKED_MID_CORRUPT_TOKEN", all_md)
                self.assertNotIn("COL_SYNTHETIC_LEAK", all_md)
                self.assertNotIn("COL_IGNORED_LEAK", all_md)
                self.assertNotIn("FORBIDDEN_MSG_PATH_CWD_LEAK", all_md)
                self.assertIn("session.v4.jsonl 与 session.jsonl", all_md)
                self.assertIn("排查内联 </USER_REQUEST> 之后在 transcript_full 中的完整保留文本", all_md)
                self.assertLess(all_md.index("SEQ_FIRST_PART"), all_md.index("SEQ_SECOND_PART"))

                # 5. search 空字节拦截（退出码 2）与 WAL 旁文件拒绝（_open_readonly -> index_unreadable，退出码 1）
                rc_nul, res_nul = self._run_cli(["search", "SEQ\x00FIRST"])
                self.assertEqual(rc_nul, 2, res_nul)
                self.assertEqual(res_nul["error"], "invalid_query")

                wal_sidecar = state_dir / "index.sqlite3-wal"
                wal_sidecar.write_bytes(b"unexpected-wal")
                try:
                    rc_wal_s, res_wal_s = self._run_cli(["search", "SEQ_FIRST_PART"])
                    self.assertEqual(rc_wal_s, 1, res_wal_s)
                    self.assertEqual(res_wal_s["status"], "index_unreadable")
                finally:
                    wal_sidecar.unlink()

                # 6. status 不争抢 history.lock，且在 disable 后仍如实返回 enabled=False 状态摘要
                with core.advisory_file_lock(state_dir / "history.lock", timeout_sec=1.0, dir_mode=0o700):
                    rc_st_locked, res_st_locked = self._run_cli(["status"])
                self.assertEqual(rc_st_locked, 0, res_st_locked)
                self.assertIs(res_st_locked["enabled"], True)

                rc_dis, res_dis = self._run_cli(["disable"])
                self.assertEqual(rc_dis, 0, res_dis)
                self.assertEqual(res_dis["status"], "disabled")

                with core.advisory_file_lock(state_dir / "history.lock", timeout_sec=1.0, dir_mode=0o700):
                    rc_st_dis, res_st_dis = self._run_cli(["status"])
                self.assertEqual(rc_st_dis, 0, res_st_dis)
                self.assertIs(res_st_dis["enabled"], False)
                self.assertIn("pending", res_st_dis)

            # 7. PII 与凭据脱敏规则核验：保留 10.2.0 三段版本号，遮蔽四段内网/CGNAT/链路本地 IP、MAC、闭合定界符路径及 ya29./ASIA/passwd
            win_u = "C:\\" + "Users\\"
            nix_h = "/" + "home/"
            mac_u = "/" + "Users/"
            wsl_h = "//wsl.localhost/Ubuntu/" + "home/"
            redact_sample = (
                "ver=10.2.0 tag=v10.15.7 public_cgnat_edge=100.63.1.1/100.128.1.1 "
                "priv10=10.20.30.40 loop=127.0.0.1 ts_ip=100.100.12.34 ll=169.254.169.254 "
                "mac1=00:1a:2b:3c:4d:5e mac2=AA-BB-CC-DD-EE-FF "
                f'code=`{win_u}alice` json={{"home":"{nix_h}bob"}} list=[\'{mac_u}carol\', {wsl_h}dave;] '
                "oauth=ya29.a0AfH6SMBx1234567890_token sts=ASIA0123456789ABCDEF db_passwd=S3cr3tPass!"
            )
            redacted = history_store.redact(redact_sample)
            self.assertIn("ver=10.2.0", redacted)
            self.assertIn("tag=v10.15.7", redacted)
            self.assertIn("100.63.1.1/100.128.1.1", redacted)
            for secret_piece in (
                "10.20.30.40",
                "127.0.0.1",
                "100.100.12.34",
                "169.254.169.254",
                "00:1a:2b:3c:4d:5e",
                "AA-BB-CC-DD-EE-FF",
                "alice",
                "bob",
                "carol",
                "dave",
                "ya29.a0AfH6SMBx",
                "ASIA0123456789ABCDEF",
                "S3cr3tPass!",
            ):
                self.assertNotIn(secret_piece, redacted, secret_piece)
            self.assertIn("`[REDACTED]`", redacted)
            self.assertIn('{"home":"[REDACTED]"}', redacted)
            self.assertIn("['[REDACTED]', [REDACTED];]", redacted)

            # 8. checked_write 使用 mode=0o700 创建各级目录，且 _cloud_atomic_write_bytes 兼容不支持 chmod 的虚拟云盘挂载点
            fuse_dest = base / "My Drive" / "fuse_parent"
            fuse_dest.mkdir(parents=True)
            fuse_key = history_store.enroll(fuse_dest, None, False)
            fuse_cfg = {
                "schema": 1,
                "enabled": True,
                "device": "box-0123456789abcdef",
                "alias": "box",
                "side": "linux",
                "dest": str(fuse_dest),
                "projects": {},
                "library": fuse_key,
                "include_dsh_headless": False,
                "exclude": [],
            }
            mkdir_modes: list[int] = []
            orig_mkdir = Path.mkdir

            def _spy_mkdir(path_self: Path, mode: int = 0o777, parents: bool = False, exist_ok: bool = False) -> None:
                mkdir_modes.append(mode)
                orig_mkdir(path_self, mode=mode, parents=parents, exist_ok=exist_ok)

            with mock.patch.object(Path, "mkdir", _spy_mkdir):
                history_store.checked_write(
                    fuse_cfg,
                    "独立对话/box-0123456789abcdef/linux/codex/2026-12/fuse_doc.md",
                    b"# fuse ok\n",
                )
            self.assertTrue(mkdir_modes)
            self.assertTrue(all(m == 0o700 for m in mkdir_modes), mkdir_modes)

            # 模拟 POSIX FUSE 挂载层固定返回 0o755 且忽略 chmod：云盘路径仍允许合法写入
            fuse_doc_path = fuse_dest / history_store.LIBRARY / "独立对话/box-0123456789abcdef/linux/codex/2026-12/fuse_doc.md"

            class _FuseDirStat:
                st_mode = stat_mod.S_IFDIR | 0o755
                st_uid = 1000
                st_file_attributes = 0

            class _FusePosixOs:
                name = "posix"

                @staticmethod
                def getuid() -> int:
                    return 1000

                @staticmethod
                def chmod(_p, _m) -> None:
                    return None

                def __getattr__(self, attr: str):
                    return getattr(os, attr)

            orig_lstat = Path.lstat

            def _fuse_lstat(p: Path):
                clean_p = core.strip_win_extended_drive(p).resolve()
                if clean_p == fuse_doc_path.parent.resolve():
                    return _FuseDirStat()
                return orig_lstat(p)

            with (
                mock.patch.object(history_store, "os", _FusePosixOs()),
                mock.patch.object(core, "os", _FusePosixOs()),
                mock.patch.object(history_store, "_virtual_drive", return_value=True),
                mock.patch.object(Path, "lstat", _fuse_lstat),
            ):
                history_store._cloud_atomic_write_bytes(fuse_doc_path, b"# fuse chmod unsupported ok\n")
            self.assertEqual(fuse_doc_path.read_bytes(), b"# fuse chmod unsupported ok\n")

            # 9. history_schedule._systemd install 等价且 active 时无操作返回，且 _scripts_equivalent 拒绝缺失同目录模块的单文件目录
            bare_a = fake_home / ".gemini" / "config" / "plugins" / "user-guard" / "skills" / "cae-history" / "scripts"
            bare_b = fake_home / ".codex" / "skills" / "cae-history" / "scripts"
            bare_a.mkdir(parents=True, exist_ok=True)
            bare_b.mkdir(parents=True, exist_ok=True)
            (bare_a / "cae_history.py").write_bytes(b"# bare\n")
            (bare_b / "cae_history.py").write_bytes(b"# bare\n")
            with mock.patch.dict(os.environ, iso_env, clear=False), mock.patch.object(Path, "home", return_value=fake_home):
                self.assertFalse(
                    history_schedule._scripts_equivalent(str(bare_b / "cae_history.py"), bare_a / "cae_history.py")
                )
                for mname in history_schedule._HISTORY_SCRIPT_BUNDLE:
                    (bare_a / mname).write_bytes(f"# full {mname}\n".encode("utf-8"))
                    (bare_b / mname).write_bytes(f"# full {mname}\n".encode("utf-8"))
                self.assertTrue(
                    history_schedule._scripts_equivalent(str(bare_b / "cae_history.py"), bare_a / "cae_history.py")
                )

                py_posix = base / "py_posix" / "python3.14"
                py_posix.parent.mkdir(parents=True, exist_ok=True)
                py_posix.write_bytes(b"stub")
                xdg_sd = base / "xdg_sd"
                unit_dir = xdg_sd / "systemd" / "user"
                unit_dir.mkdir(parents=True, exist_ok=True)
                with (
                    mock.patch.dict(os.environ, {**iso_env, "XDG_CONFIG_HOME": str(xdg_sd)}, clear=False),
                    mock.patch.object(history_schedule.sys, "executable", str(py_posix)),
                ):
                    t_name, _ = history_schedule._identity(bare_a / "cae_history.py")
                    svc_p = unit_dir / f"{t_name}.service"
                    tmr_p = unit_dir / f"{t_name}.timer"
                    equiv_svc_bytes = (
                        history_schedule._SERVICE_UNIT_PREFIX
                        + " ".join([
                            history_schedule._unit_arg(str(py_posix)),
                            "-B -X utf8",
                            history_schedule._unit_arg(str(bare_b / "cae_history.py")),
                            "sync",
                        ])
                        + "\n"
                    ).encode("utf-8")
                    svc_p.write_bytes(equiv_svc_bytes)
                    tmr_p.write_bytes(history_schedule._timer({"interval_minutes": 300, "daily": None}))
                    ctl_calls: list[list[str]] = []

                    def _spy_ctl(cmd_list: list[str]) -> str:
                        ctl_calls.append(list(cmd_list))
                        return "active\n"

                    with mock.patch.object(history_schedule, "_invoke", side_effect=_spy_ctl):
                        sd_noop = history_schedule._systemd("install", bare_a / "cae_history.py", False)
                    self.assertEqual(sd_noop["state"], "active")
                    self.assertIs(sd_noop["needs_upgrade"], False)
                    self.assertEqual(svc_p.read_bytes(), equiv_svc_bytes, "跨端等价且已激活的服务单元不得被覆写")
                    self.assertFalse(any("daemon-reload" in c or "enable" in c for c in ctl_calls), ctl_calls)

            # 10. transcript_events.tool_calls 已清理未使用的 include_summary 参数与汇总字段分支
            self.assertNotIn("include_summary", inspect.signature(transcript_events.tool_calls).parameters)
            self.assertEqual(list(transcript_events.tool_calls({"calledToolsInTurn": ["ask_question"]})), [])

    def test_subagent_receipt_companion_md_skipped_without_exclude(self) -> None:
        """课题仓含 .agents/subagent_receipts/xxx.{json,md,stream.jsonl} 且未配置 exclude 时 init/sync 返回 status=='ok' 且 issues=={}。"""
        with tempfile.TemporaryDirectory(prefix="test-hist-rcpt-md-") as tmp:
            base = Path(tmp).resolve()
            dest = base / "gdrive_dest"
            dest.mkdir()
            state_dir = base / "local_state"
            fake_home = base / "home"
            oc_data = base / "oc_data"
            proj_dir = base / "proj_cfd_work"
            for d in (
                fake_home / ".claude" / "projects" / "p1",
                fake_home / ".codex",
                fake_home / ".dsh",
                oc_data,
                proj_dir / ".cae",
                proj_dir / "handoff",
                proj_dir / ".agents" / "subagent_receipts",
                proj_dir / "state" / "receipts",
            ):
                d.mkdir(parents=True, exist_ok=True)

            (proj_dir / ".cae" / "project_anchors.md").write_text("# 课题活档案\n\n周期通量基准。\n", encoding="utf-8")
            (proj_dir / "handoff" / "stage1.md").write_text("# 阶段交接\n\n已完成一阶迎风核对。\n", encoding="utf-8")

            rcpt_dir = proj_dir / ".agents" / "subagent_receipts"
            (rcpt_dir / "14b78708.json").write_text(
                json.dumps({
                    "receipt_id": "14b78708",
                    "summary": "已完成离散通量周期守恒残差核算",
                    "exit_code": 0,
                    "timestamp": "2026-12-20T10:00:00Z",
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            (rcpt_dir / "14b78708.md").write_text("# 子代理答复正文\n\n非 JSON 伴生 Markdown 报告。\n", encoding="utf-8")
            (rcpt_dir / "14b78708.stream.jsonl").write_text('{"type":"text","text":"OK"}\n', encoding="utf-8")

            state_rcpt_dir = proj_dir / "state" / "receipts"
            (state_rcpt_dir / "25c89819.json").write_text(
                json.dumps({
                    "receipt_id": "25c89819",
                    "summary": "已完成状态回执复核",
                    "exit_code": 0,
                    "timestamp": "2026-12-20T10:05:00Z",
                }, ensure_ascii=False),
                encoding="utf-8",
            )
            (state_rcpt_dir / "25c89819.md").write_text("# 状态回执伴生说明\n", encoding="utf-8")
            (state_rcpt_dir / "25c89819.stream.jsonl").write_text('{"type":"done"}\n', encoding="utf-8")

            iso_env = {
                "UGUARD_HISTORY_STATE_DIR": str(state_dir),
                "HOME": str(fake_home),
                "USERPROFILE": str(fake_home),
                "APPDATA": str(fake_home / "AppData" / "Roaming"),
                "LOCALAPPDATA": str(fake_home / "AppData" / "Local"),
                "XDG_DATA_HOME": str(fake_home / ".local" / "share"),
                "CODEX_HOME": str(fake_home / ".codex"),
                "CLAUDE_CONFIG_DIR": str(fake_home / ".claude"),
                "DSH_HOME": str(fake_home / ".dsh"),
                "OPENCODE_DATA_DIR": str(oc_data),
            }
            with mock.patch.dict(os.environ, iso_env, clear=False), mock.patch.object(Path, "home", return_value=fake_home):
                rc_init, res_init = self._run_cli([
                    "init",
                    "--dest",
                    str(dest),
                    "--device",
                    "rcptbox",
                    "--project",
                    f"cfd={proj_dir}",
                ])
                self.assertEqual(rc_init, 0, res_init)
                self.assertEqual(res_init["status"], "ok", res_init)
                self.assertEqual(res_init["issues"], {}, res_init)
                self.assertEqual(res_init["written"], 4, res_init)

                (rcpt_dir / "36d9a92a.json").write_text(
                    json.dumps({
                        "receipt_id": "36d9a92a",
                        "summary": "已完成增量回执同步校验",
                        "exit_code": 0,
                        "timestamp": "2026-12-20T10:10:00Z",
                    }, ensure_ascii=False),
                    encoding="utf-8",
                )
                (rcpt_dir / "36d9a92a.md").write_text("# 增量伴生 Markdown\n", encoding="utf-8")
                (rcpt_dir / "36d9a92a.stream.jsonl").write_text('{"type":"done"}\n', encoding="utf-8")

                rc_sync, res_sync = self._run_cli(["sync"])
                self.assertEqual(rc_sync, 0, res_sync)
                self.assertEqual(res_sync["status"], "ok", res_sync)
                self.assertEqual(res_sync["issues"], {}, res_sync)
                self.assertEqual(res_sync["written"], 1, res_sync)

                lib_root = dest / history_store.LIBRARY
                archived_md = "\n".join(p.read_text(encoding="utf-8") for p in lib_root.rglob("*.md"))
                self.assertIn("已完成离散通量周期守恒残差核算", archived_md)
                self.assertIn("已完成状态回执复核", archived_md)
                self.assertIn("已完成增量回执同步校验", archived_md)
                self.assertIn("已完成一阶迎风核对", archived_md)
                self.assertNotIn("非 JSON 伴生 Markdown 报告", archived_md)

                # 真实损坏的 .json 回执仍须失败闭合并计入 unreadable_project_document
                (rcpt_dir / "corrupt.json").write_text("{broken-json", encoding="utf-8")
                rc_bad, res_bad = self._run_cli(["sync"])
                self.assertEqual(rc_bad, 0, res_bad)
                self.assertEqual(res_bad["status"], "partial", res_bad)
                self.assertEqual(res_bad["issues"].get("unreadable_project_document"), 1, res_bad)


class TestHistoryDiskExhaustionFaults(unittest.TestCase):
    """覆盖私人历史归档磁盘耗尽事故全部 16 类隔离故障复现与回归验证测试。"""

    def _run_cli(self, argv: list[str]) -> tuple[int, dict]:
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = cae_history.main(argv)
        return code, json.loads(buf.getvalue())

    def _iso_env(self, base: Path, state_dir: Path, fake_home: Path) -> dict[str, str]:
        tmp_dir = base / "isolated_tmp"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        return {
            "UGUARD_HISTORY_STATE_DIR": str(state_dir),
            "UGUARD_HISTORY_HOST_MOUNT": "",
            "HOME": str(fake_home),
            "USERPROFILE": str(fake_home),
            "LOCALAPPDATA": str(fake_home / "AppData" / "Local"),
            "APPDATA": str(fake_home / "AppData" / "Roaming"),
            "XDG_DATA_HOME": str(fake_home / ".local" / "share"),
            "XDG_STATE_HOME": str(fake_home / ".local" / "state"),
            "XDG_CONFIG_HOME": str(fake_home / ".config"),
            "CODEX_HOME": str(fake_home / ".codex"),
            "CLAUDE_CONFIG_DIR": str(fake_home / ".claude"),
            "DSH_HOME": str(fake_home / ".dsh"),
            "OPENCODE_DATA_DIR": str(fake_home / ".local" / "share" / "opencode"),
            "OPENCODE_CONFIG_DIR": str(fake_home / ".config" / "opencode"),
            "TEMP": str(tmp_dir),
            "TMP": str(tmp_dir),
            "TMPDIR": str(tmp_dir),
        }

    def _setup_workspace(self, base: Path, *, initial_sessions: int = 3) -> tuple[Path, Path, Path, Path]:
        dest = base / "cloud_parent"
        state_dir = base / "state_dir"
        fake_home = base / "fake_home"
        proj_dir = base / "proj_solver"
        claude_dir = fake_home / ".claude" / "projects" / "p_main"
        for d in (
            dest,
            fake_home / ".codex",
            claude_dir,
            fake_home / ".dsh",
            fake_home / ".local" / "share" / "opencode",
            proj_dir,
        ):
            d.mkdir(parents=True, exist_ok=True)
        for idx in range(initial_sessions):
            (claude_dir / f"sess-{idx:03d}.jsonl").write_text(
                "\n".join([
                    json.dumps({
                        "type": "user",
                        "timestamp": f"2026-12-20T0{idx % 9}:00:00Z",
                        "cwd": str(proj_dir),
                        "sessionId": f"sess-{idx:03d}",
                        "message": {"role": "user", "content": f"初始离散守恒测试会话 {idx:03d} 唯一标识 INIT_TOK_{idx:03d}"},
                    }),
                    json.dumps({
                        "type": "assistant",
                        "timestamp": f"2026-12-20T0{idx % 9}:01:00Z",
                        "cwd": str(proj_dir),
                        "sessionId": f"sess-{idx:03d}",
                        "message": {"role": "assistant", "content": [{"type": "text", "text": f"回复 {idx:03d}：残差收敛。" * 8}]},
                    }),
                ]) + "\n",
                encoding="utf-8",
            )
        return dest, state_dir, fake_home, proj_dir

    @contextmanager
    def _library(self, count=2):
        """隔离客户端来源、用户目录、状态目录与本地模拟云盘。"""
        with tempfile.TemporaryDirectory(prefix="hist-recovery-") as tmp:
            base = Path(tmp).resolve()
            dest, state, home, project = self._setup_workspace(base, initial_sessions=count)
            with (
                mock.patch.dict(os.environ, self._iso_env(base, state, home)),
                mock.patch.object(Path, "home", return_value=home),
            ):
                rc, result = self._run_cli(["init", "--dest", str(dest), "--device", "lab", "--project", f"p={project}"])
                self.assertEqual((rc, result["status"], result["written"]), (0, "ok", count))
                yield state, dest / history_store.LIBRARY, home, project

    def _add_remote_session(self, cloud: Path) -> str:
        """第二台模拟设备向同一归档库交付一条会话，首台设备尚未回读。"""
        base = cloud.parent.parent / "second"
        _, state, home, project = self._setup_workspace(base, initial_sessions=1)
        src = home / ".claude/projects/p_main/sess-000.jsonl"
        src.write_text(src.read_text(encoding="utf-8").replace("INIT_TOK_000", "REMOTE_TOK_777"), encoding="utf-8")
        with (
            mock.patch.dict(os.environ, self._iso_env(base, state, home)),
            mock.patch.object(Path, "home", return_value=home),
        ):
            rc, result = self._run_cli([
                "init", "--dest", str(cloud.parent), "--device", "other", "--project", f"other={project}",
                "--expect-library-sha256", hashlib.sha256((cloud / "library.json").read_bytes()).hexdigest(),
            ])
            self.assertEqual((rc, result["status"], result["written"]), (0, "ok", 1), result)
            return history_store.owner(history_core._config(state))

    def test_sync_interrupted_before_dirty_page_spill(self) -> None:
        """真实增量事务在提交前退出，未刷出脏页的日志也必须由写入方恢复。"""
        with self._library() as (state, cloud, home, _):
            cfg = history_core._config(state)
            local = history_store.owner(cfg)
            remote = self._add_remote_session(cloud)
            generations = {key: history_store._generation(history_store.load_ledger(cfg, key))
                           for key in (local, remote)}
            index = state / "index.sqlite3"
            journal = state / "index.sqlite3-journal"
            progress = state / "index_state.json"
            original = index.read_bytes()
            job = """
import os, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from runtime.history import cae_history, history_store
assert Path.home().resolve() == Path.cwd()
assert Path(os.environ["UGUARD_HISTORY_STATE_DIR"]).resolve() == Path(sys.argv[2])
update = history_store._update_database
def stop_before_commit(con, *args, **kwargs):
    result = update(con, *args, **kwargs)
    if con.in_transaction and con.execute("SELECT COUNT(*) FROM docs").fetchone() == (3,):
        os._exit(91)
    return result
history_store._update_database = stop_before_commit
raise SystemExit(cae_history.main(["sync"]))
"""
            proc = subprocess.run([sys.executable, "-B", "-X", "utf8", "-c", job, str(REPO_ROOT), str(state)],
                                  cwd=home, capture_output=True, timeout=30)
            self.assertEqual(proc.returncode, 91, (proc.stdout, proc.stderr))
            self.assertGreater(journal.stat().st_size, 512)
            self.assertEqual(index.read_bytes(), original)
            self.assertNotIn(remote, json.loads(progress.read_bytes()).get("generations", {}))
            self.assertNotIn(remote, history_store.load_ledger(cfg, local)["readback"])
            before = self._snapshot_tree(state)
            for argv in (["search", "INIT_TOK_000"], ["since", "--after", "2026-12-19"]):
                rc, refused = self._run_cli(argv)
                self.assertEqual((rc, refused["status"]), (1, "index_unreadable"), refused)
                self.assertEqual(self._snapshot_tree(state), before)
            rc, done = self._run_cli(["sync"])
            self.assertEqual((rc, done["status"]), (0, "ok"), done)
            self.assertEqual((done["written"], done["index"]["current"], done["readback"]["status"]), (0, True, "ok"))
            self.assertEqual(self._assert_three_tables_consistent(index), 3)
            self.assertEqual(json.loads(progress.read_bytes())["generations"], generations)
            self.assertEqual(history_store.load_ledger(cfg, local)["readback"], {remote: generations[remote]})
            for token in ("INIT_TOK_000", "INIT_TOK_001", "REMOTE_TOK_777"):
                rc, found = self._run_cli(["search", token])
                self.assertEqual((rc, found["status"], found["count"]), (0, "ok", 1), token)

    def test_reindex_preserves_records_when_a_whole_manifest_is_unavailable(self) -> None:
        for case in ("current", "old_local", "old_remote", "old_invalid_remote"):
            with self.subTest(case=case), self._library() as (state, cloud, _, _):
                cfg = history_core._config(state)
                local = history_store.owner(cfg)
                source = local
                expected = 2
                if "remote" in case:
                    source = self._add_remote_session(cloud)
                    self.assertEqual(self._run_cli(["sync"])[1]["status"], "ok")
                    expected = 3
                ack = history_store.load_ledger(cfg, local)["readback"]
                index = state / "index.sqlite3"
                if case != "current":
                    with closing(sqlite3.connect(index)) as db:
                        self.assertNotEqual(db.execute("PRAGMA user_version").fetchone(), (0,))
                        db.execute("PRAGMA user_version=0")
                self.assertEqual(self._assert_three_tables_consistent(index), expected)
                ledger = cloud / "同步状态" / (source + ".json")
                saved = ledger.read_bytes()
                if "invalid" in case:
                    ledger.write_bytes(b"{}")
                else:
                    ledger.unlink()
                rc, result = self._run_cli(["reindex"])
                if case != "current" and rc == 2:
                    self.assertEqual((result["status"], result["error"]), ("error", "incomplete_replacement"))
                else:
                    self.assertEqual((rc, result["status"]), (0, "partial"), result)
                    self.assertFalse(result["index"]["current"])
                self.assertEqual(self._assert_three_tables_consistent(index), expected)
                rc, status = self._run_cli(["status"])
                self.assertEqual((rc, status["status"], status["index_current"]), (0, "partial", False), status)
                if source != local:
                    self.assertEqual(history_store.load_ledger(cfg, local)["readback"], ack)
                ledger.write_bytes(saved)
                rc, done = self._run_cli(["sync"])
                self.assertEqual((rc, done["status"]), (0, "ok"), done)
                self.assertEqual(self._assert_three_tables_consistent(index), expected)
                self.assertEqual(history_store.load_ledger(cfg, local)["readback"], ack)
                self.assertTrue(self._run_cli(["status"])[1]["index_current"])

    def test_scheduled_finish_save_failure_reports_partial_completion(self) -> None:
        with self._library() as (state, _, home, _):
            path = state / history_core._SCHEDULER_STATE_FILE
            saves = []
            save = history_store.save

            def fail_on_finish(p, obj, *args, **kwargs):
                if Path(p) == path:
                    saves.append(obj["running"])
                    if len(saves) == 2:
                        raise OSError(errno.EIO, "调度结果保存失败")
                return save(p, obj, *args, **kwargs)

            args = ["sync", "--scheduled", "--interval-minutes", "300"]
            host = home.as_posix().replace(" ", r"\040")
            with (
                mock.patch.dict(os.environ, {"UGUARD_HISTORY_HOST_MOUNT": str(home)}),
                mock.patch.object(history_store, "_read_proc_mountinfo", return_value=(
                    f"88 36 0:51 / {host} rw - drvfs E:\\ rw\n"
                )),
                mock.patch.object(history_store, "save", side_effect=fail_on_finish),
            ):
                rc, result = self._run_cli(args)
            self.assertEqual(saves, [True, False])
            self.assertEqual((rc, result["status"]), (0, "partial"), result)
            self.assertTrue(result["issues"])
            self.assertEqual(result["issues"]["schedule_state_save_failed"], 1)
            self.assertTrue(result["archive"]["confirmed"])
            self.assertTrue(result["index"]["current"])
            self.assertTrue(json.loads(path.read_bytes())["running"])
            rc, status = self._run_cli(["status"])
            self.assertEqual((rc, status["last_sync"]["status"]), (0, "partial"))
            self.assertEqual(status["last_sync"]["issues"], result["issues"])
            rc, retry = self._run_cli(args)
            self.assertEqual((rc, retry["status"], retry["reason"]), (0, "skipped", "schedule_backoff"))
            self.assertFalse(json.loads(path.read_bytes())["running"])

    def test_scheduled_low_space_and_backoff_save_failure_report_both_causes(self) -> None:
        with self._library() as (state, _, _, _):
            path = state / history_core._SCHEDULER_STATE_FILE
            save = history_store.save
            failures = []

            def fail_on_backoff(p, obj, *args, **kwargs):
                if Path(p) == path:
                    failures.append(obj["last_failure"])
                    raise OSError(errno.ENOSPC, "无法保存调度退避状态")
                return save(p, obj, *args, **kwargs)

            with (
                mock.patch.object(history_store, "_volume_capacity_and_free", return_value=(1 << 40, 0)),
                mock.patch.object(history_store, "save", side_effect=fail_on_backoff),
                mock.patch.object(history_core, "_documents", side_effect=AssertionError("空间不足时不得扫描来源")),
            ):
                rc, result = self._run_cli(["sync", "--scheduled", "--interval-minutes", "300"])
            self.assertEqual(failures, ["insufficient_disk_space"])
            self.assertEqual((rc, result["status"]), (0, "partial"), result)
            self.assertEqual(result["issues"]["insufficient_disk_space"], 1)
            self.assertEqual(result["issues"]["schedule_state_save_failed"], 1)
            self.assertFalse(result["archive"]["confirmed"])
            self.assertEqual(result["index"]["reason"], "insufficient_disk_space")
            self.assertFalse(path.exists())

    def test_enabled_but_stopped_timer_requires_explicit_resume(self) -> None:
        with self._library() as (_, _, home, _):
            script = home / "demo/cae_history.py"
            script.parent.mkdir()
            for module in history_schedule._HISTORY_SCRIPT_BUNDLE:
                (script.parent / module).write_bytes(b"# demo\n")
            active = True
            calls = []

            def systemctl(argv):
                nonlocal active
                self.assertEqual(argv[:2], ["systemctl", "--user"])
                calls.append(argv[2])
                if argv[2] == "is-active" and not active:
                    raise subprocess.CalledProcessError(3, argv, output=b"inactive\n")
                if argv[2] in ("start", "restart") or (argv[2] == "enable" and "--now" in argv):
                    active = True
                return "enabled\n" if argv[2] == "is-enabled" else "active\n"

            with mock.patch.object(history_schedule, "_invoke", side_effect=systemctl):
                self.assertEqual(history_schedule._systemd("install", script, False)["state"], "active")
                active = False
                calls.clear()
                self.assertEqual(history_schedule._systemd("status", script, False)["state"], "inactive")
                self.assertEqual(history_schedule._systemd("install", script, False)["state"], "inactive")
                self.assertFalse(set(calls) & {"enable", "start", "restart"})
                resumed = history_schedule._systemd("install", script, False, resume=True)
                self.assertEqual((resumed["state"], resumed["scheduled_entry"]), ("active", True))
                self.assertTrue(active)

    def test_partial_opencode_schema_never_confirms_archive(self) -> None:
        with self._library() as (_, _, home, _):
            path = Path(os.environ["OPENCODE_DATA_DIR"]) / "opencode.db"
            self.assertTrue(path.is_relative_to(home))
            with closing(sqlite3.connect(path)) as db:
                db.execute("CREATE TABLE unrelated(id TEXT)")
            rc, clean = self._run_cli(["sync"])
            self.assertEqual((rc, clean["status"], clean["archive"]["confirmed"]), (0, "ok", True))
            for sql in (
                """CREATE TABLE session_v2(id TEXT);
                   INSERT INTO session_v2 VALUES('s');
                   CREATE TABLE session_message(id TEXT, session_id TEXT, data TEXT);
                   INSERT INTO session_message VALUES('m', 's', '{"text":"example"}');""",
                "CREATE TABLE session_part(invalid TEXT)",
            ):
                with self.subTest(sql=sql), closing(sqlite3.connect(path)) as db:
                    db.executescript(sql)
                    rc, result = self._run_cli(["sync"])
                    self.assertEqual((rc, result["status"]), (0, "partial"), result)
                    self.assertIn("unsupported_sqlite", result["issues"])
                    self.assertFalse(result["archive"]["confirmed"])

    def test_queries_between_quarantine_and_publication(self) -> None:
        with self._library() as (state, _, _, _):
            cfg = history_core._config(state)
            index = state / "index.sqlite3"
            history_store.save(state / ".index-publish.json", {
                "schema": 1, "state_id": history_store._state_owner_digest(state), "library": cfg["library"],
                "purpose": "cae-history-index-publish", "phase": "quarantining",
                "old_file": history_store._index_identity(index),
            })
            history_store._quarantine_corrupt_index(state, cfg, index)
            before = self._snapshot_tree(state)
            rc, search = self._run_cli(["search", "INIT_TOK_000"])
            self.assertEqual((rc, search["status"], search["reason"]), (0, "partial", "index_missing"))
            rc, since = self._run_cli(["since", "--after", "2026-12-15"])
            self.assertEqual((rc, since["status"]), (1, "index_missing"))
            self.assertEqual(self._snapshot_tree(state), before)
            rc, done = self._run_cli(["sync"])
            self.assertEqual((rc, done["status"]), (0, "ok"), done)
            rc, found = self._run_cli(["search", "INIT_TOK_000"])
            self.assertEqual((rc, found["status"], found["count"]), (0, "ok", 1))

    def test_reindex_requires_known_local_manifest_even_without_readable_index(self) -> None:
        for damage in ("missing", "corrupt"):
            with self.subTest(damage=damage), self._library() as (state, cloud, _, _):
                cfg = history_core._config(state)
                local = history_store.owner(cfg)
                ledger = cloud / "同步状态" / (local + ".json")
                saved = ledger.read_bytes()
                checkpoint, = state.glob("manifest-*.json")
                confirmed = checkpoint.read_bytes()
                self.assertEqual(len(json.loads(confirmed)), 2)
                index = state / "index.sqlite3"
                if damage == "missing":
                    index.unlink()
                else:
                    index.write_bytes(b"corrupt index")
                ledger.unlink()
                for attempt in range(2):
                    rc, result = self._run_cli(["reindex"])
                    if rc == 2:
                        self.assertEqual(result["status"], "error", result)
                        self.assertIn(result["error"], ("incomplete_replacement", "owner_manifest_regressed",
                                                        "unavailable_manifest"), result)
                    else:
                        self.assertEqual((rc, result["status"]), (0, "partial"), result)
                        self.assertFalse(result["index"]["current"])
                    if damage == "missing":
                        self.assertFalse(index.exists(), attempt)
                    else:
                        self.assertEqual(index.read_bytes(), b"corrupt index", attempt)
                    self.assertEqual(checkpoint.read_bytes(), confirmed)
                    self.assertFalse(ledger.exists())
                    self.assertFalse(self._run_cli(["status"])[1]["index_current"])
                ledger.write_bytes(saved)
                rc, done = self._run_cli(["reindex"])
                self.assertEqual((rc, done["status"]), (0, "ok"), done)
                self.assertEqual(self._assert_three_tables_consistent(index), 2)
                self.assertTrue(self._run_cli(["status"])[1]["index_current"])

    def test_missing_remote_manifest_after_local_append_and_index_loss(self) -> None:
        with self._library() as (state, cloud, home, _):
            cfg = history_core._config(state)
            local = history_store.owner(cfg)
            remote = self._add_remote_session(cloud)
            rc, initial = self._run_cli(["sync"])
            self.assertEqual((rc, initial["status"]), (0, "ok"), initial)
            expected = history_store._generation(history_store.load_ledger(cfg, remote))
            ack = {remote: expected}
            self.assertEqual(history_store.load_ledger(cfg, local)["readback"], ack)
            ledger = cloud / "同步状态" / (remote + ".json")
            saved = ledger.read_bytes()
            ledger.unlink()
            src = home / ".claude/projects/p_main"
            extra = (src / "sess-000.jsonl").read_text(encoding="utf-8").replace("sess-000", "sess-888")
            (src / "sess-888.jsonl").write_text(extra.replace("INIT_TOK_000", "LOCAL_TOK_888"), encoding="utf-8")
            rc, pending = self._run_cli(["sync"])
            self.assertEqual((rc, pending["status"], pending["written"]), (0, "partial", 1), pending)
            self.assertTrue(pending["archive"]["confirmed"])
            self.assertFalse(pending["index"]["current"])
            progress = state / "index_state.json"
            self.assertFalse(json.loads(progress.read_bytes())["current"])
            confirmed = history_store.load_ledger(cfg, local)
            self.assertEqual((len(confirmed["docs"]), confirmed["readback"]), (3, ack))

            # 本机索引丢失且索引进度已标为待更新，仍可从本机来源清单中的回执识别缺失设备。
            index = state / "index.sqlite3"
            index.unlink()
            rc, retry = self._run_cli(["sync"])
            self.assertEqual((rc, retry["status"], retry["written"]), (0, "partial", 0), retry)
            self.assertTrue(retry["archive"]["confirmed"])
            self.assertFalse(retry["index"]["current"])
            self.assertEqual(retry["readback"]["status"], "deferred")
            self.assertFalse(index.exists())
            self.assertFalse(json.loads(progress.read_bytes())["current"])
            self.assertEqual(history_store.load_ledger(cfg, local), confirmed)
            for rel, doc in confirmed["docs"].items():
                self.assertEqual(hashlib.sha256((cloud / rel).read_bytes()).hexdigest(), doc["sha256"])
            ledger.write_bytes(saved)
            rc, done = self._run_cli(["sync"])
            self.assertEqual((rc, done["status"], done["written"]), (0, "ok", 0), done)
            self.assertEqual(self._assert_three_tables_consistent(index), 4)
            self.assertEqual(history_store.load_ledger(cfg, local)["readback"], ack)
            self.assertEqual(json.loads(progress.read_bytes())["generations"],
                             {local: history_store._generation(confirmed), remote: expected})
            for token in ("LOCAL_TOK_888", "REMOTE_TOK_777"):
                rc, found = self._run_cli(["search", token])
                self.assertEqual((rc, found["status"], found["count"]), (0, "ok", 1), token)

    def test_missing_empty_remote_after_reindex_preserves_known_generations(self) -> None:
        """空来源没有索引行，显式重建也未发回执，仍可依据已核验的代次识别清单缺失。"""
        with self._library() as (state, cloud, _, _):
            cfg = history_core._config(state)
            local = history_store.owner(cfg)
            remote = "empty-side"
            ledger = cloud / "同步状态" / (remote + ".json")
            empty = {"schema": 1, "library": cfg["library"], "docs": {}, "readback": {}}
            ledger.write_text(json.dumps(empty), encoding="utf-8")
            rc, built = self._run_cli(["reindex"])
            self.assertEqual((rc, built["status"], built["indexed"]), (0, "ok", 2), built)
            progress = state / "index_state.json"
            known = json.loads(progress.read_bytes())["generations"]
            self.assertEqual(known[remote], history_store._generation(empty))
            self.assertNotIn(remote, history_store.load_ledger(cfg, local)["readback"])
            ledger.unlink()
            for action in ("reindex", "sync", "reindex"):
                rc, result = self._run_cli([action])
                self.assertEqual((rc, result["status"]), (0, "partial"), result)
                self.assertFalse(result["index"]["current"])
                pending = json.loads(progress.read_bytes())
                self.assertEqual((pending["current"], pending["generations"]), (False, known))
                self.assertNotIn(remote, history_store.load_ledger(cfg, local)["readback"])
                self.assertFalse((state / ".reindex-staging").exists())
                self.assertEqual(self._assert_three_tables_consistent(state / "index.sqlite3"), 2)
            ledger.write_text(json.dumps(empty), encoding="utf-8")
            rc, done = self._run_cli(["sync"])
            self.assertEqual((rc, done["status"]), (0, "ok"), done)
            self.assertEqual(history_store.load_ledger(cfg, local)["readback"], {remote: known[remote]})
            self.assertEqual(json.loads(progress.read_bytes())["generations"], known)

    def test_empty_remote_regression_after_index_loss_keeps_receipt_and_generations(self) -> None:
        with self._library() as (state, cloud, _, _):
            cfg = history_core._config(state)
            local = history_store.owner(cfg)
            remote = self._add_remote_session(cloud)
            rc, initial = self._run_cli(["sync"])
            self.assertEqual((rc, initial["status"]), (0, "ok"), initial)
            progress = state / "index_state.json"
            known = json.loads(progress.read_bytes())["generations"]
            ack = {remote: known[remote]}
            self.assertEqual(history_store.load_ledger(cfg, local)["readback"], ack)
            index = state / "index.sqlite3"
            index.unlink()
            ledger = cloud / "同步状态" / (remote + ".json")
            saved = ledger.read_bytes()
            original = json.loads(saved)
            self.assertEqual(len(original["docs"]), 1)
            ledger.write_text(json.dumps({**original, "docs": {}}), encoding="utf-8")
            self.assertEqual(history_store.load_ledger(cfg, remote)["docs"], {})
            for action in ("sync", "reindex"):
                rc, result = self._run_cli([action])
                self.assertEqual((rc, result["status"]), (0, "partial"), result)
                self.assertFalse(result["index"]["current"])
                self.assertFalse(index.exists())
                self.assertFalse((state / ".reindex-staging").exists())
                pending = json.loads(progress.read_bytes())
                self.assertEqual((pending["current"], pending["generations"]), (False, known))
                self.assertEqual(history_store.load_ledger(cfg, local)["readback"], ack)
            ledger.write_bytes(saved)
            rc, done = self._run_cli(["sync"])
            self.assertEqual((rc, done["status"], done["written"]), (0, "ok", 0), done)
            self.assertEqual(self._assert_three_tables_consistent(index), 3)
            self.assertEqual(history_store.load_ledger(cfg, local)["readback"], ack)
            self.assertEqual(json.loads(progress.read_bytes())["generations"], known)
            rc, found = self._run_cli(["search", "REMOTE_TOK_777"])
            self.assertEqual((rc, found["status"], found["count"]), (0, "ok", 1))

    def test_reindex_recovers_corruption_beyond_first_docs_page(self) -> None:
        """首条记录可读不代表整表可读。只破坏隔离库中 docs 根页的最右子页。"""
        with self._library(count=75) as (state, _, _, _):
            index = state / "index.sqlite3"
            with closing(sqlite3.connect(index)) as db:
                page_size, = db.execute("PRAGMA page_size").fetchone()
                root, = db.execute("SELECT rootpage FROM sqlite_master WHERE name='docs'").fetchone()
                original = db.execute("SELECT path, body FROM docs ORDER BY path").fetchall()
            self.assertEqual(len(original), 75)
            raw = bytearray(index.read_bytes())
            self.assertGreater(root, 1)
            offset = (root - 1) * page_size
            # SQLite 表的内部页类型为 0x05，页首偏移 8 处存放最右子页的大端页号。
            self.assertEqual(raw[offset], 0x05)
            right = int.from_bytes(raw[offset + 8:offset + 12], "big")
            self.assertTrue(1 < right <= len(raw) // page_size and right != root)
            raw[(right - 1) * page_size] = 0
            index.write_bytes(raw)
            sql = "SELECT path,rowid,signature,owner FROM docs"
            with closing(sqlite3.connect(index)) as db:
                self.assertIsNotNone(db.execute(sql + " LIMIT 1").fetchone())
                with self.assertRaises(sqlite3.DatabaseError) as raised:
                    db.execute(sql).fetchall()
                self.assertEqual(raised.exception.sqlite_errorcode & 0xFF, sqlite3.SQLITE_CORRUPT)
            rc, done = self._run_cli(["reindex"])
            self.assertEqual((rc, done["status"]), (0, "ok"), done)
            self.assertTrue(done["index"]["current"])
            self.assertEqual(self._assert_three_tables_consistent(index), 75)
            with closing(sqlite3.connect(index)) as db:
                self.assertEqual(db.execute("SELECT path, body FROM docs ORDER BY path").fetchall(), original)
            self.assertEqual((state / ".index-quarantine/index.sqlite3").read_bytes(), raw)
            self.assertFalse((state / ".reindex-staging").exists())

    def test_continuously_changing_external_database_retries_only_in_snapshot(self) -> None:
        with self._library() as (state, _, home, _):
            source = home / ".codex/codex.db"
            with closing(sqlite3.connect(source)) as db:
                db.execute("CREATE TABLE messages(thread_id TEXT, role TEXT, content TEXT)")
            original = source.read_bytes()
            workspace = state / ".ext-sqlite-snap"
            copies = []
            copy = core._copy_sqlite_member

            def change_after_copy(src, dst, **kwargs):
                copied = copy(src, dst, **kwargs)
                if src == source:
                    self.assertEqual(dst.parent, workspace)
                    self.assertEqual(dst.read_bytes(), original)
                    copies.append(copied)
                    # 每次复制完成后推进隔离源库的修改时间，触发复制前后文件属性不一致。
                    st = source.stat()
                    os.utime(source, ns=(st.st_atime_ns, st.st_mtime_ns + 2_000_000_000))
                return copied

            with (
                mock.patch.object(core, "_copy_sqlite_member", side_effect=change_after_copy),
                mock.patch.object(core, "readonly_sqlite_snapshot", wraps=core.readonly_sqlite_snapshot) as snapshot,
            ):
                rc, result = self._run_cli(["sync"])
            self.assertEqual(copies, [len(original), len(original)])
            self.assertEqual(snapshot.call_count, 1)
            self.assertEqual((rc, result["status"]), (0, "partial"), result)
            self.assertEqual(result["issues"]["sqlite_source_changed"], 1)
            self.assertFalse(result["archive"]["confirmed"])
            self.assertEqual(source.read_bytes(), original)
            self.assertFalse(workspace.exists())
            rc, stable = self._run_cli(["sync"])
            self.assertEqual((rc, stable["status"]), (0, "ok"), stable)
            self.assertFalse(workspace.exists())

    def test_remote_nonempty_rollback_after_index_loss_keeps_verified_receipt(self) -> None:
        with self._library() as (state, cloud, _, _):
            cfg = history_core._config(state)
            local = history_store.owner(cfg)
            remote = self._add_remote_session(cloud)
            ledger = cloud / "同步状态" / (remote + ".json")
            previous = ledger.read_bytes()
            self.assertEqual(len(json.loads(previous)["docs"]), 1)
            second = state.parent / "second"
            other = second / "fake_home"
            src = other / ".claude/projects/p_main"
            extra = (src / "sess-000.jsonl").read_text(encoding="utf-8").replace("sess-000", "sess-888")
            (src / "sess-888.jsonl").write_text(extra.replace("REMOTE_TOK_777", "REMOTE_TOK_888"), encoding="utf-8")
            with (
                mock.patch.dict(os.environ, self._iso_env(second, second / "state_dir", other)),
                mock.patch.object(Path, "home", return_value=other),
            ):
                rc, added = self._run_cli(["sync"])
                self.assertEqual((rc, added["status"], added["written"]), (0, "ok", 1), added)
            latest = ledger.read_bytes()
            self.assertEqual(len(json.loads(latest)["docs"]), 2)
            rc, initial = self._run_cli(["sync"])
            self.assertEqual((rc, initial["status"]), (0, "ok"), initial)
            index = state / "index.sqlite3"
            self.assertEqual(self._assert_three_tables_consistent(index), 4)
            progress = state / "index_state.json"
            known = json.loads(progress.read_bytes())["generations"]
            ack = {remote: history_store._generation(json.loads(latest))}
            self.assertEqual(history_store.load_ledger(cfg, local)["readback"], ack)

            # 旧清单来自真实的上一次交付，仍有一条可验证的正文。
            index.unlink()
            ledger.write_bytes(previous)
            self.assertEqual(len(history_store.load_ledger(cfg, remote)["docs"]), 1)
            for action in ("sync", "reindex"):
                rc, result = self._run_cli([action])
                self.assertEqual((rc, result["status"]), (0, "partial"), result)
                self.assertFalse(result["index"]["current"])
                self.assertFalse(index.exists())
                self.assertEqual(history_store.load_ledger(cfg, local)["readback"], ack)
                self.assertEqual(json.loads(progress.read_bytes())["generations"], known)
            ledger.write_bytes(latest)
            rc, restored = self._run_cli(["sync"])
            self.assertEqual((rc, restored["status"], restored["written"]), (0, "ok", 0), restored)
            self.assertEqual(self._assert_three_tables_consistent(index), 4)
            for token in ("REMOTE_TOK_777", "REMOTE_TOK_888"):
                rc, found = self._run_cli(["search", token])
                self.assertEqual((rc, found["status"], found["count"]), (0, "ok", 1), token)

    def test_unbound_wsl_host_limits_accumulated_pending_bytes(self) -> None:
        with self._library(count=1) as (state, cloud, home, _):
            src = home / ".claude/projects/p_main"
            first = src / "sess-000.jsonl"
            sample = first.read_text(encoding="utf-8").replace("INIT_TOK_000", "WSL_BURST_000")
            first.write_text(sample, encoding="utf-8")
            visible = home.as_posix().replace(" ", r"\040")
            pending = state / "pending"
            cloud_before = self._snapshot_tree(cloud)
            with (
                mock.patch.object(cae_history, "_detect_side", return_value="wsl"),
                mock.patch.dict(os.environ, {"UGUARD_HISTORY_HOST_MOUNT": ""}),
                mock.patch.object(history_store, "_read_proc_mountinfo", return_value=(
                    f"80 36 0:50 / {visible} rw - drvfs E:\\ rw\n"
                )),
                mock.patch.object(history_store, "_volume_capacity_and_free", return_value=(1 << 40, 1 << 39)),
                mock.patch.object(history_store, "check_destination", return_value=False),
            ):
                rc, seeded = self._run_cli(["sync"])
                self.assertEqual((rc, seeded["status"], seeded["pending"]), (0, "offline", 1), seeded)
                packet, = pending.glob("*.json")
                saved = json.loads(packet.read_bytes())["body"]
                size = packet.stat().st_size
                # 实测一份暂存记录的字节数。五份等长输入各自低于门限，累计写入必然超限。
                limit = size * 5 // 2
                for i in range(1, 5):
                    text = sample.replace("sess-000", f"sess-{i:03d}").replace("WSL_BURST_000", f"WSL_BURST_{i:03d}")
                    (src / f"sess-{i:03d}.jsonl").write_text(text, encoding="utf-8")
                with mock.patch.object(history_store, "_WSL_SMALL_WRITE_BYTES", limit):
                    for _ in range(2):
                        rc, result = self._run_cli(["sync"])
                        self.assertEqual((rc, result["status"]), (0, "offline"), result)
                        sizes = [p.stat().st_size for p in pending.glob("*.json")]
                        self.assertEqual(result["pending"], len(sizes))
                        self.assertLessEqual(sum(sizes), limit)
                        self.assertIn("host_disk_unknown", result["issues"])
                        self.assertEqual(json.loads(packet.read_bytes())["body"], saved)
                self.assertEqual(self._snapshot_tree(cloud), cloud_before)
            rc, done = self._run_cli(["sync"])
            self.assertEqual((rc, done["status"], done["pending"]), (0, "ok", 0), done)
            for i in range(5):
                rc, found = self._run_cli(["search", f"WSL_BURST_{i:03d}"])
                self.assertEqual((rc, found["status"], found["count"]), (0, "ok", 1))

    def _seed_opencode_day(self, home: Path, project: Path) -> Path:
        """一个 OpenCode 会话在同一天内有两条带可见正文的消息。"""
        path = Path(os.environ["OPENCODE_DATA_DIR"]) / "opencode.db"
        self.assertTrue(path.is_relative_to(home))
        with closing(sqlite3.connect(path)) as db:
            db.executescript("""
                CREATE TABLE session_v2(id TEXT PRIMARY KEY, directory TEXT, time_created INTEGER);
                CREATE TABLE session_message(id TEXT PRIMARY KEY, session_id TEXT, time_created INTEGER, data TEXT);
                CREATE TABLE session_part(message_id TEXT, session_id TEXT, data TEXT);
                INSERT INTO session_message VALUES('m1', 'oc-day', 1797724800000, '{"role":"user"}');
                INSERT INTO session_message VALUES('m2', 'oc-day', 1797724801000, '{"role":"assistant"}');
                INSERT INTO session_part VALUES('m1', 'oc-day', '{"type":"text","text":"OC_FIRST_TOKEN"}');
                INSERT INTO session_part VALUES('m2', 'oc-day', '{"type":"text","text":"OC_SECOND_TOKEN"}');
            """)
            db.execute("INSERT INTO session_v2 VALUES ('oc-day', ?, 1797724800000)", (str(project),))
            db.commit()
        return path

    def test_opencode_orphan_visible_part_preserves_complete_session(self) -> None:
        with self._library(count=1) as (state, cloud, home, project):
            source = self._seed_opencode_day(home, project)
            rc, initial = self._run_cli(["sync"])
            self.assertEqual((rc, initial["status"], initial["written"]), (0, "ok", 1), initial)
            cfg = history_core._config(state)
            local = history_store.owner(cfg)
            confirmed = history_store.load_ledger(cfg, local)
            rel, = (p for p, row in confirmed["docs"].items() if row["client"] == "opencode")
            original = (cloud / rel).read_bytes()
            self.assertIn(b"OC_FIRST_TOKEN", original)
            self.assertIn(b"OC_SECOND_TOKEN", original)
            with closing(sqlite3.connect(source)) as db:
                missing = db.execute("SELECT * FROM session_message WHERE id='m2'").fetchone()
                self.assertEqual(db.execute("DELETE FROM session_message WHERE id='m2'").rowcount, 1)
                db.commit()
                self.assertEqual(db.execute("SELECT message_id FROM session_part ORDER BY rowid").fetchall(),
                                 [("m1",), ("m2",)])
            rc, failed = self._run_cli(["sync"])
            self.assertEqual((rc, failed["status"]), (0, "partial"), failed)
            self.assertTrue(failed["issues"])
            self.assertFalse(failed["archive"]["confirmed"])
            self.assertEqual((failed["written"], failed["pending"]), (0, 0))
            self.assertEqual((cloud / rel).read_bytes(), original)
            self.assertEqual(history_store.load_ledger(cfg, local), confirmed)
            with closing(sqlite3.connect(source)) as db:
                db.execute("INSERT INTO session_message VALUES(?,?,?,?)", missing)
                db.commit()
            rc, restored = self._run_cli(["sync"])
            self.assertEqual((rc, restored["status"], restored["written"]), (0, "ok", 0), restored)
            self.assertTrue(restored["archive"]["confirmed"])
            self.assertEqual(self._assert_three_tables_consistent(state / "index.sqlite3"), 2)
            for token in ("OC_FIRST_TOKEN", "OC_SECOND_TOKEN"):
                rc, found = self._run_cli(["search", token])
                self.assertEqual((rc, found["status"], found["count"]), (0, "ok", 1), token)

    def test_reclassification_survives_unrelated_read_failure_after_timestamp_change(self) -> None:
        with self._library(count=1) as (state, cloud, home, project):
            child = project / "sub"
            child.mkdir()
            self._seed_opencode_day(home, child)
            self.assertEqual(self._run_cli(["sync"])[1]["status"], "ok")
            rc, moved = self._run_cli(["init", "--dest", str(cloud.parent), "--device", "lab",
                                       "--project", f"child={child}"])
            self.assertEqual((rc, moved["status"], moved["observations"]["project_reclassified"]), (0, "ok", 1))
            cfg = history_core._config(state)
            docs = history_store.load_ledger(cfg, history_store.owner(cfg))["docs"]
            old, = (p for p, row in docs.items() if "reclassified_to" in row)
            target = docs[old]["reclassified_to"]
            unrelated, = (cloud / p for p, row in docs.items() if row["client"] == "claude")
            index = state / "index.sqlite3"

            def check_classification():
                with closing(sqlite3.connect(index)) as db:
                    revisions = dict(db.execute("SELECT path, revision FROM docs WHERE client='opencode'"))
                self.assertEqual(revisions, {old: 2, target: 0})
                rc, found = self._run_cli(["search", "OC_FIRST_TOKEN"])
                self.assertEqual((rc, found["status"], found["count"]), (0, "ok", 1), found)
                self.assertEqual(found["items"][0]["path"], target)

            check_classification()
            info = (cloud / old).stat()
            os.utime(cloud / old, ns=(info.st_atime_ns, info.st_mtime_ns + 2_000_000_000))
            self.assertNotEqual((cloud / old).stat().st_mtime_ns, info.st_mtime_ns)
            regular = history_store.regular

            def fail_unrelated(path, **kwargs):
                if path == unrelated:
                    raise OSError(errno.EIO, "同一来源的其他正文暂时不可读")
                return regular(path, **kwargs)

            with mock.patch.object(history_store, "regular", side_effect=fail_unrelated):
                rc, partial = self._run_cli(["sync"])
            self.assertEqual((rc, partial["status"]), (0, "partial"), partial)
            self.assertIn("unverified_cloud_document", partial["issues"])
            self.assertFalse(partial["index"]["current"])
            rc, restored = self._run_cli(["sync"])
            self.assertEqual((rc, restored["status"], restored["written"]), (0, "ok", 0), restored)
            self.assertTrue(restored["index"]["current"])
            check_classification()
            self.assertEqual(self._assert_three_tables_consistent(index), 3)

    def test_offline_rewrites_recover_after_body_write_and_source_reversion(self) -> None:
        with self._library(count=1) as (state, cloud, home, _):
            cfg = history_core._config(state)
            local = history_store.owner(cfg)
            initial = history_store.load_ledger(cfg, local)
            rel, = initial["docs"]
            content = cloud / rel
            original = content.read_bytes()
            self.assertIn(b"INIT_TOK_000", original)
            source = home / ".claude/projects/p_main/sess-000.jsonl"
            template = source.read_text(encoding="utf-8")
            pending = state / "pending"
            with mock.patch.object(history_store, "check_destination", return_value=False):
                for n, token in enumerate(("REWRITE_B_TOKEN", "REWRITE_C_TOKEN"), start=1):
                    source.write_text(template.replace("INIT_TOK_000", token), encoding="utf-8")
                    rc, queued = self._run_cli(["sync"])
                    self.assertEqual((rc, queued["status"], queued["pending"]), (0, "offline", n), queued)
                    self.assertEqual(content.read_bytes(), original)
            packets = sorted((json.loads(p.read_bytes()) for p in pending.glob("*.json")), key=lambda p: p["order"])
            self.assertEqual([p["item"]["path"] for p in packets], [rel, rel])
            body_b, body_c = (p["body"].encode("utf-8") for p in packets)
            self.assertIn(b"REWRITE_B_TOKEN", body_b)
            self.assertIn(b"REWRITE_C_TOKEN", body_c)

            def interrupt_manifest(*args, **kwargs):
                # 已写入 B，云端清单仍确认 A。此时尚未交付 C。
                self.assertEqual(content.read_bytes(), body_b)
                self.assertEqual(history_store.load_ledger(cfg, local), initial)
                raise OSError(errno.EIO, "正文交付后清单发布中断")

            with mock.patch.object(history_store, "_publish", side_effect=interrupt_manifest) as publish:
                rc, failed = self._run_cli(["sync"])
            self.assertEqual(publish.call_count, 1)
            self.assertEqual((rc, failed["status"], failed["pending"]), (0, "partial", 2), failed)
            self.assertFalse(failed["archive"]["confirmed"])
            self.assertEqual(history_store.load_ledger(cfg, local), initial)

            source.write_text(template.replace("INIT_TOK_000", "REWRITE_B_TOKEN"), encoding="utf-8")
            for _ in range(3):
                rc, restored = self._run_cli(["sync"])
                self.assertEqual(rc, 0, restored)
                if restored["status"] == "ok":
                    break
            self.assertEqual((restored["status"], restored["pending"]), ("ok", 0), restored)
            self.assertTrue(restored["archive"]["confirmed"])
            self.assertTrue(restored["index"]["current"])
            self.assertEqual(content.read_bytes(), body_b)
            confirmed = history_store.load_ledger(cfg, local)
            revisions = set()
            for path, row in confirmed["docs"].items():
                body = (cloud / path).read_bytes()
                self.assertEqual(hashlib.sha256(body).hexdigest(), row["sha256"])
                if row.get("revision"):
                    revisions.add(body)
                else:
                    self.assertEqual((path, body), (rel, body_b))
            self.assertIn(original, revisions)
            self.assertIn(body_c, revisions)
            self.assertEqual(self._assert_three_tables_consistent(state / "index.sqlite3"), len(confirmed["docs"]))
            for token, expected in (("INIT_TOK_000", 0), ("REWRITE_B_TOKEN", 1), ("REWRITE_C_TOKEN", 0)):
                rc, found = self._run_cli(["search", token])
                self.assertEqual((rc, found["status"], found["count"]), (0, "ok", expected), token)
            rc, stable = self._run_cli(["sync"])
            self.assertEqual((rc, stable["status"], stable["written"], stable["pending"]), (0, "ok", 0, 0), stable)
            self.assertEqual(history_store.load_ledger(cfg, local), confirmed)

    def test_staging_cleanup_preserves_same_name_replacement_after_validation(self) -> None:
        with self._library() as (state, _, _, _):
            cfg = history_core._config(state)
            slot = history_store._recover_or_prepare_staging(state, cfg, prepare=True)
            member = slot / "index.sqlite3"
            member.write_bytes(b"managed")
            other = state / "separate"
            other.write_bytes(b"foreign")
            replacement = other.stat()
            self.assertFalse(os.path.samestat(member.stat(), replacement))
            validate = history_store._validate_managed_slot_dir
            changed = False

            def replace_after_validation(*args, **kwargs):
                nonlocal changed
                result = validate(*args, **kwargs)
                if not changed:
                    os.replace(other, member)
                    changed = True
                return result

            refused = False
            with mock.patch.object(history_store, "_validate_managed_slot_dir", side_effect=replace_after_validation):
                try:
                    history_store._recover_or_prepare_staging(state, cfg, prepare=False)
                except ValueError:
                    refused = True
            self.assertTrue(changed)
            self.assertTrue(member.is_file(), "校验后换入的同名普通文件不得删除")
            self.assertTrue(os.path.samestat(member.stat(), replacement))
            self.assertEqual(member.read_bytes(), b"foreign")
            self.assertTrue(refused)

    def test_low_space_unchanged_sync_never_rewrites_source_cache(self) -> None:
        with self._library() as (state, cloud, _, _):
            cache = state / "sources.json"
            original = cache.read_bytes()
            self.assertEqual(len(json.loads(original)), 2)
            before = cache.stat()
            archived = self._snapshot_tree(cloud)
            with (
                mock.patch.object(history_store, "_volume_capacity_and_free",
                                  return_value=(1 << 40, history_store.MIN_LOCAL_FREE_RESERVE)),
                mock.patch.object(history_store, "save", wraps=history_store.save) as saves,
                mock.patch.object(history_store, "_save_local_bytes", wraps=history_store._save_local_bytes) as writes,
            ):
                rc, result = self._run_cli(["sync"])
            self.assertEqual((rc, result["written"], result["pending"]), (0, 0, 0), result)
            self.assertTrue(result["archive"]["confirmed"])
            self.assertFalse(any(call.args[0] == cache for call in writes.call_args_list))
            self.assertTrue(os.path.samestat(before, cache.stat()))
            self.assertEqual(cache.stat().st_mtime_ns, before.st_mtime_ns)
            self.assertEqual(cache.read_bytes(), original)
            self.assertEqual(self._snapshot_tree(cloud), archived)
            # 无变化时可完全省去缓存保存。若已尝试保存，须报告阻止写入的空间原因。
            if any(call.args[0] == cache for call in saves.call_args_list) or result["status"] != "ok":
                self.assertEqual(result["status"], "partial", result)
                self.assertIn("source_cache_save_failed", result["issues"])
                self.assertIn("insufficient_disk_space", result["issues"])
            for token in ("INIT_TOK_000", "INIT_TOK_001"):
                rc, found = self._run_cli(["search", token])
                self.assertEqual((rc, found["status"], found["count"]), (0, "ok", 1), token)

    def test_same_day_append_and_equal_count_remote_rollback_after_index_loss(self) -> None:
        with self._library() as (state, cloud, _, _):
            cfg = history_core._config(state)
            local = history_store.owner(cfg)
            remote = self._add_remote_session(cloud)
            ledger = cloud / "同步状态" / (remote + ".json")
            earlier = ledger.read_bytes()
            rel, = json.loads(earlier)["docs"]
            document = cloud / rel
            shorter = document.read_bytes()
            self.assertEqual(self._run_cli(["sync"])[1]["status"], "ok")
            old_ack = history_store.load_ledger(cfg, local)["readback"][remote]
            second = state.parent / "second"
            other = second / "fake_home"
            with (other / ".claude/projects/p_main/sess-000.jsonl").open("a", encoding="utf-8") as stream:
                stream.write(json.dumps({
                    "type": "user", "sessionId": "sess-000", "timestamp": "2026-12-20T00:02:00Z",
                    "cwd": str(second / "proj_solver"), "message": {"role": "user", "content": "SAME_DAY_APPEND"},
                }) + "\n")
            with (
                mock.patch.dict(os.environ, self._iso_env(second, second / "state_dir", other)),
                mock.patch.object(Path, "home", return_value=other),
            ):
                rc, sent = self._run_cli(["sync"])
                self.assertEqual((rc, sent["status"], sent["written"]), (0, "ok", 1), sent)
            latest = ledger.read_bytes()
            longer = document.read_bytes()
            self.assertEqual(list(json.loads(latest)["docs"]), [rel])
            self.assertTrue(longer.startswith(shorter))
            self.assertIn(b"SAME_DAY_APPEND", longer[len(shorter):])
            rc, accepted = self._run_cli(["sync"])
            self.assertEqual((rc, accepted["status"], accepted["index"]["current"]), (0, "ok", True), accepted)
            ack = {remote: history_store._generation(json.loads(latest))}
            self.assertNotEqual(ack[remote], old_ack)
            self.assertEqual(history_store.load_ledger(cfg, local)["readback"], ack)
            self.assertEqual(self._run_cli(["search", "SAME_DAY_APPEND"])[1]["count"], 1)

            # 旧清单的路径和条数不变，所列摘要也与回退后的短正文相符。
            index = state / "index.sqlite3"
            index.rename(state.parent / "saved-index.sqlite3")
            document.write_bytes(shorter)
            ledger.write_bytes(earlier)
            for action in ("sync", "reindex"):
                rc, failed = self._run_cli([action])
                self.assertEqual((rc, failed["status"]), (0, "partial"), failed)
                self.assertFalse(failed["index"]["current"])
                self.assertFalse(index.exists())
                self.assertEqual(history_store.load_ledger(cfg, local)["readback"], ack)
                progress = json.loads((state / "index_state.json").read_bytes())
                self.assertEqual(progress["generations"][remote], ack[remote])
            document.write_bytes(longer)
            ledger.write_bytes(latest)
            rc, restored = self._run_cli(["sync"])
            self.assertEqual((rc, restored["status"], restored["written"]), (0, "ok", 0), restored)
            self.assertEqual(self._assert_three_tables_consistent(index), 3)
            self.assertEqual(self._run_cli(["search", "SAME_DAY_APPEND"])[1]["count"], 1)

    def test_scheduled_nested_ext4_under_drvfs_checks_bound_host_volume(self) -> None:
        with self._library() as (state, _, home, _):
            outer, guest, host = (p.as_posix().replace(" ", r"\040") for p in (state.parent.parent, state.parent, home))
            table = (
                f"80 36 0:50 / {outer} rw - drvfs E:\\ rw\n"
                f"81 80 8:32 / {guest} rw - ext4 /dev/sdc rw\n"
                f"82 81 0:51 / {host} rw - drvfs D:\\ rw\n"
            )
            checked = []

            def capacity(target, *, allow_parent_fallback=True):
                checked.append(Path(target))
                return 1 << 40, 0 if Path(target) == home else 1 << 39

            with (
                mock.patch.object(cae_history, "_detect_side", return_value="wsl"),
                mock.patch.dict(os.environ, {"UGUARD_HISTORY_HOST_MOUNT": str(home)}),
                mock.patch.object(history_store, "_read_proc_mountinfo", return_value=table),
                mock.patch.object(history_store, "_volume_capacity_and_free", side_effect=capacity),
                mock.patch.object(history_core, "_documents", wraps=history_core._documents) as scan,
            ):
                rc, result = self._run_cli(["sync", "--scheduled", "--interval-minutes", "300"])
            self.assertEqual((rc, result["status"]), (0, "partial"), result)
            self.assertIn("host_disk_low", result["issues"])
            self.assertIn(home, checked)
            scan.assert_not_called()
            self.assertEqual(self._assert_three_tables_consistent(state / "index.sqlite3"), 2)

    def test_opencode_unresolved_visible_messages_do_not_replace_confirmed_day(self) -> None:
        for damage in ("missing_session", "invalid_json", "missing_role"):
            with self.subTest(damage=damage), self._library(count=1) as (state, cloud, home, project):
                source = self._seed_opencode_day(home, project)
                with closing(sqlite3.connect(source)) as db:
                    db.executescript("""
                        INSERT INTO session_message VALUES('m3','oc-day',1797724802000,'{"role":"system"}');
                        INSERT INTO session_part VALUES('m3','oc-day','{"type":"text","text":"EXCLUDED_SYSTEM"}');
                    """)
                valid = source.read_bytes()
                rc, initial = self._run_cli(["sync"])
                self.assertEqual((rc, initial["status"], initial["written"]), (0, "ok", 1), initial)
                cfg = history_core._config(state)
                local = history_store.owner(cfg)
                confirmed = history_store.load_ledger(cfg, local)
                rel, = (p for p, row in confirmed["docs"].items() if row["client"] == "opencode")
                original = (cloud / rel).read_bytes()
                self.assertIn(b"OC_FIRST_TOKEN", original)
                self.assertIn(b"OC_SECOND_TOKEN", original)
                self.assertNotIn(b"EXCLUDED_SYSTEM", original)
                with closing(sqlite3.connect(source)) as db:
                    if damage == "missing_session":
                        changed = db.execute("DELETE FROM session_v2 WHERE id='oc-day'")
                    else:
                        data = "{" if damage == "invalid_json" else "{}"
                        changed = db.execute("UPDATE session_message SET data=? WHERE id='m2'", (data,))
                    self.assertEqual(changed.rowcount, 1)
                    db.commit()
                    part, = db.execute("SELECT data FROM session_part WHERE message_id='m2'").fetchone()
                    self.assertEqual(json.loads(part)["text"], "OC_SECOND_TOKEN")
                rc, rejected = self._run_cli(["sync"])
                self.assertEqual((rc, rejected["status"]), (0, "partial"), rejected)
                self.assertFalse(rejected["archive"]["confirmed"])
                self.assertTrue(rejected["issues"])
                self.assertEqual((rejected["written"], rejected["pending"]), (0, 0))
                self.assertEqual((cloud / rel).read_bytes(), original)
                self.assertEqual(history_store.load_ledger(cfg, local), confirmed)
                source.write_bytes(valid)
                rc, restored = self._run_cli(["sync"])
                self.assertEqual((rc, restored["status"], restored["written"]), (0, "ok", 0), restored)
                self.assertEqual(self._run_cli(["search", "OC_SECOND_TOKEN"])[1]["count"], 1)
                self.assertEqual(self._assert_three_tables_consistent(state / "index.sqlite3"), 2)

    def test_hot_journal_restores_observed_dirty_main_file_page(self) -> None:
        with self._library() as (state, _, home, _):
            index = state / "index.sqlite3"
            before = index.stat()
            job = """
import os, sqlite3
from pathlib import Path
index = Path(os.environ["UGUARD_HISTORY_STATE_DIR"]) / "index.sqlite3"
assert index.parent.parent == Path.cwd().parent and index.is_file()
db = sqlite3.connect(index, isolation_level=None)
db.executescript("PRAGMA journal_mode=DELETE; PRAGMA synchronous=FULL; PRAGMA cache_size=4; "
                 "PRAGMA cache_spill=ON; BEGIN IMMEDIATE; UPDATE docs SET body='UNCOMMITTED_HOT_MARKER'; "
                 "CREATE TABLE spill(payload BLOB);")
for _ in range(64):
    db.execute("INSERT INTO spill VALUES(zeroblob(16384))")
assert db.in_transaction
os._exit(91)
"""
            proc = subprocess.run([sys.executable, "-B", "-X", "utf8", "-c", job], cwd=home,
                                  capture_output=True, timeout=30)
            self.assertEqual(proc.returncode, 91, proc.stderr)
            self.assertGreater((state / "index.sqlite3-journal").stat().st_size, 512)
            # 恢复前不以 SQLite 打开主库，直接确认未提交的正文已实际写入主文件。
            self.assertIn(b"UNCOMMITTED_HOT_MARKER", index.read_bytes())
            rc, done = self._run_cli(["sync"])
            self.assertEqual((rc, done["status"], done["written"]), (0, "ok", 0), done)
            self.assertTrue(os.path.samestat(before, index.stat()))
            self.assertNotIn(b"UNCOMMITTED_HOT_MARKER", index.read_bytes())
            self.assertEqual(self._assert_three_tables_consistent(index), 2)

    def test_backfill_denied_pending_scan_preserves_nonempty_checkpoint(self) -> None:
        with self._library() as (state, cloud, home, _):
            cfg = history_core._config(state)
            local = history_store.owner(cfg)
            ledger = cloud / "同步状态" / (local + ".json")
            docs = history_store.load_ledger(cfg, local)["docs"]
            marker, = state.glob("manifest-*.json")
            confirmed = marker.read_bytes()
            self.assertEqual(len(json.loads(confirmed)), 2)
            ledger.unlink()
            scan = os.scandir
            denied = []

            def deny_pending(path="."):
                if not isinstance(path, int) and core.strip_win_extended_drive(Path(path)) == state / "pending":
                    denied.append(path)
                    raise PermissionError(errno.EACCES, "待交付目录暂时不可读")
                return scan(path)

            host = home.as_posix().replace(" ", r"\040")
            with (
                mock.patch.dict(os.environ, {"UGUARD_HISTORY_HOST_MOUNT": str(home)}),
                mock.patch.object(history_store, "_read_proc_mountinfo", return_value=(
                    f"78 18 0:22 / {host} rw - drvfs R:\\ rw\n"
                )),
            ):
                with mock.patch.object(os, "scandir", side_effect=deny_pending):
                    rc, failed = self._run_cli(["backfill"])
                self.assertTrue(denied)
                self.assertIn((rc, failed["status"]), ((0, "partial"), (2, "error")), failed)
                self.assertEqual(marker.read_bytes(), confirmed)
                if ledger.exists():
                    self.assertEqual(history_store.load_ledger(cfg, local)["docs"], docs)
                rc, restored = self._run_cli(["backfill"])
            self.assertEqual((rc, restored["status"], restored["pending"]), (0, "ok", 0), restored)
            self.assertEqual(history_store.load_ledger(cfg, local)["docs"], docs)
            self.assertEqual(json.loads(marker.read_bytes()), json.loads(confirmed))
            self.assertEqual(self._assert_three_tables_consistent(state / "index.sqlite3"), 2)

    def test_snapshot_copy_enospc_reports_disk_space_for_both_sqlite_clients(self) -> None:
        for client in ("codex", "opencode"):
            with self.subTest(client=client), self._library() as (state, _, home, project):
                if client == "opencode":
                    source = self._seed_opencode_day(home, project)
                else:
                    source = home / ".codex/codex.db"
                    with closing(sqlite3.connect(source)) as db:
                        db.execute("CREATE TABLE messages(thread_id TEXT, role TEXT, content TEXT)")
                original = source.read_bytes()
                with mock.patch.object(core, "_copy_sqlite_member",
                                       side_effect=OSError(errno.ENOSPC, "模拟快照复制时空间耗尽")) as copy:
                    rc, result = self._run_cli(["sync"])
                self.assertTrue(copy.called)
                self.assertEqual(copy.call_args.args[0], source)
                self.assertEqual((rc, result["status"]), (0, "partial"), result)
                self.assertIn("insufficient_disk_space", result["issues"])
                self.assertFalse(result["archive"]["confirmed"])
                self.assertEqual(source.read_bytes(), original)
                self.assertFalse((state / ".ext-sqlite-snap").exists())
                rc, restored = self._run_cli(["sync"])
                self.assertEqual((rc, restored["status"]), (0, "ok"), restored)
                self.assertTrue(restored["archive"]["confirmed"])

    def test_opencode_malformed_text_parts_preserve_confirmed_day_and_receipt(self) -> None:
        for data, valid in (
            (None, False),
            ("", False),
            ('{}', False),
            ('{"text":"OC_SECOND_TOKEN"}', False),
            ('{"type":"text"}', False),
            ('{"type":"text","text":42}', False),
            ('{"type":"text","text":', False),
            ('{"type":"text","text":""}', True),
            ('{"type":"text","hidden":true,"text":"HIDDEN_PART_TOKEN"}', True),
            ('{"type":"step-start"}', True),
        ):
            with self.subTest(data=data), self._library(count=1) as (state, cloud, home, project):
                remote = self._add_remote_session(cloud)
                source = self._seed_opencode_day(home, project)
                rc, initial = self._run_cli(["sync"])
                self.assertEqual((rc, initial["status"], initial["written"]), (0, "ok", 1), initial)
                cfg = history_core._config(state)
                local = history_store.owner(cfg)
                confirmed = history_store.load_ledger(cfg, local)
                self.assertIn(remote, confirmed["readback"])
                rel, = (p for p, row in confirmed["docs"].items() if row["client"] == "opencode")
                document = cloud / rel
                original = document.read_bytes()
                self.assertIn(b"OC_FIRST_TOKEN", original)
                self.assertIn(b"OC_SECOND_TOKEN", original)
                with closing(sqlite3.connect(source)) as db:
                    update = "UPDATE session_part SET data=? WHERE message_id='m2'"
                    old, = db.execute("SELECT data FROM session_part WHERE message_id='m2'").fetchone()
                    self.assertEqual(db.execute(update, (data,)).rowcount, 1)
                    db.commit()
                rc, result = self._run_cli(["sync"])
                if valid:
                    self.assertEqual((rc, result["status"], result["archive"]["confirmed"]), (0, "ok", True), result)
                    self.assertNotIn(b"HIDDEN_PART_TOKEN", document.read_bytes())
                    continue
                self.assertEqual((rc, result["status"]), (0, "partial"), result)
                self.assertFalse(result["archive"]["confirmed"])
                self.assertTrue(result["issues"])
                self.assertEqual((result["written"], result["pending"]), (0, 0))
                self.assertEqual(document.read_bytes(), original)
                self.assertEqual(history_store.load_ledger(cfg, local), confirmed)
                with closing(sqlite3.connect(source)) as db:
                    db.execute(update, (old,))
                    db.commit()
                rc, restored = self._run_cli(["sync"])
                self.assertEqual((rc, restored["status"], restored["written"]), (0, "ok", 0), restored)
                self.assertEqual(self._run_cli(["search", "OC_SECOND_TOKEN"])[1]["count"], 1)

    def test_one_pending_read_error_cannot_make_offline_rewrite_current_after_reversion(self) -> None:
        with self._library(count=1) as (state, cloud, home, _):
            cfg = history_core._config(state)
            local = history_store.owner(cfg)
            rel, = history_store.load_ledger(cfg, local)["docs"]
            document = cloud / rel
            body_a = document.read_bytes()
            source = home / ".claude/projects/p_main/sess-000.jsonl"
            original = source.read_bytes()
            source.write_bytes(original.replace(b"INIT_TOK_000", b"OFFLINE_VERSION_B"))
            with mock.patch.object(history_store, "check_destination", return_value=False):
                rc, queued = self._run_cli(["sync"])
            self.assertEqual((rc, queued["status"], queued["pending"]), (0, "offline", 1), queued)
            packet, = (state / "pending").glob("*.json")
            body_b = json.loads(packet.read_bytes())["body"].encode("utf-8")
            self.assertIn(b"OFFLINE_VERSION_B", body_b)
            self.assertEqual(document.read_bytes(), body_a)
            source.write_bytes(original)
            read = history_store.read_json
            injected = False

            def fail_once(path, **kwargs):
                nonlocal injected
                if path == packet and not injected:
                    injected = True
                    raise OSError(errno.EIO, "首次读取离线暂存项失败")
                return read(path, **kwargs)

            with mock.patch.object(history_store, "read_json", side_effect=fail_once):
                rc, first = self._run_cli(["sync"])
            self.assertTrue(injected)
            self.assertEqual(rc, 0, first)
            if first["status"] == "ok" or first["archive"]["confirmed"]:
                self.assertEqual(document.read_bytes(), body_a, "原件已回到 A，不能将离线版本 B 确认为当前正文")
            rc, restored = self._run_cli(["sync"])
            self.assertEqual((rc, restored["status"], restored["pending"]), (0, "ok", 0), restored)
            self.assertTrue(restored["archive"]["confirmed"])
            self.assertEqual(document.read_bytes(), body_a)
            docs = history_store.load_ledger(cfg, local)["docs"]
            self.assertEqual(docs[rel]["sha256"], hashlib.sha256(body_a).hexdigest())
            self.assertIn(body_b, {(cloud / path).read_bytes() for path, row in docs.items() if row.get("revision")})
            self.assertEqual(self._run_cli(["search", "INIT_TOK_000"])[1]["count"], 1)
            self.assertEqual(self._run_cli(["search", "OFFLINE_VERSION_B"])[1]["count"], 0)

    def test_oversize_readback_rejected_before_manifest_or_intent_write(self) -> None:
        with self._library(count=4) as (state, cloud, _, _):
            cfg = history_core._config(state)
            local = history_store.owner(cfg)
            remote = self._add_remote_session(cloud)
            rc, built = self._run_cli(["reindex"])
            self.assertEqual((rc, built["status"]), (0, "ok"), built)
            ledger = cloud / "同步状态" / (local + ".json")
            original = ledger.read_bytes()
            before = ledger.stat()
            limit = len(original)
            checkpoint, = state.glob("manifest-*.json")
            previous = checkpoint.read_bytes()
            intent = checkpoint.with_suffix(".publishing")
            self.assertFalse(intent.exists())
            ack = {remote: history_store._generation(history_store.load_ledger(cfg, remote))}
            proposed = {**json.loads(original), "readback": ack}
            self.assertGreater(len(json.dumps(proposed, ensure_ascii=False).encode("utf-8")), limit)
            # 同步调整函数定义时已绑定的读取默认值，构造原清单恰好可读、增加回执后超限的边界。
            with (
                mock.patch.object(history_store, "MAX_DOCUMENT", limit),
                mock.patch.dict(history_store.read_json.__kwdefaults__, {"max_bytes": limit}),
                mock.patch.object(history_store.read_bytes, "__defaults__", (limit,)),
                mock.patch.object(history_store, "save", wraps=history_store.save) as saves,
            ):
                self.assertEqual(history_store.load_ledger(cfg, local), json.loads(original))
                rc, result = self._run_cli(["sync"])
                self.assertEqual((rc, result["status"], result["readback"]["status"]), (0, "partial", "deferred"), result)
                self.assertTrue(result["issues"])
                self.assertEqual(ledger.stat().st_size, limit)
                self.assertTrue(os.path.samestat(before, ledger.stat()))
                self.assertEqual(ledger.read_bytes(), original)
                self.assertEqual(history_store.load_ledger(cfg, local), json.loads(original))
                self.assertFalse(any(call.args[0] == intent for call in saves.call_args_list))
                self.assertFalse(intent.exists())
                self.assertEqual(checkpoint.read_bytes(), previous)
            rc, restored = self._run_cli(["sync"])
            self.assertEqual((rc, restored["status"], restored["written"]), (0, "ok", 0), restored)
            self.assertEqual(history_store.load_ledger(cfg, local)["readback"], ack)

    def test_opencode_inline_text_validation_preserves_confirmed_day_and_receipt(self) -> None:
        for payload, valid in (
            ({"content": [{"type": "text", "text": 42}]}, False),
            ({"content": [{"type": "text"}]}, False),
            ({"text": 42}, False),
            ({"text": "INLINE_PLAIN"}, True),
            ({"content": "INLINE_PLAIN"}, True),
            ({"text": ""}, True),
            ({"content": [{"type": "step-start"}]}, True),
            ({"content": [{"type": "text", "hidden": True, "text": "HIDDEN_INLINE"}]}, True),
        ):
            with self.subTest(payload=payload), self._library(count=1) as (state, cloud, home, project):
                remote = self._add_remote_session(cloud)
                source = self._seed_opencode_day(home, project)
                initial = {"content": [{"type": "text", "text": "OC_SECOND_TOKEN"}]}

                def write_message(data, *, remove_part=False):
                    with closing(sqlite3.connect(source)) as db:
                        if remove_part:
                            self.assertEqual(db.execute("DELETE FROM session_part WHERE message_id='m2'").rowcount, 1)
                        raw = json.dumps({"role": "assistant", **data})
                        self.assertEqual(db.execute("UPDATE session_message SET data=? WHERE id='m2'", (raw,)).rowcount, 1)
                        db.commit()

                write_message(initial, remove_part=True)
                rc, first = self._run_cli(["sync"])
                self.assertEqual((rc, first["status"], first["archive"]["confirmed"]), (0, "ok", True), first)
                cfg = history_core._config(state)
                local = history_store.owner(cfg)
                confirmed = history_store.load_ledger(cfg, local)
                self.assertIn(remote, confirmed["readback"])
                rel, = (p for p, row in confirmed["docs"].items() if row["client"] == "opencode")
                document = cloud / rel
                original = document.read_bytes()
                self.assertIn(b"OC_FIRST_TOKEN", original)
                self.assertIn(b"OC_SECOND_TOKEN", original)
                write_message(payload)
                rc, result = self._run_cli(["sync"])
                if valid:
                    self.assertEqual((rc, result["status"], result["archive"]["confirmed"]), (0, "ok", True), result)
                    self.assertNotIn(b"HIDDEN_INLINE", document.read_bytes())
                    if "INLINE_PLAIN" in payload.values():
                        self.assertIn(b"INLINE_PLAIN", document.read_bytes())
                    continue
                self.assertEqual((rc, result["status"], result["archive"]["confirmed"]), (0, "partial", False), result)
                self.assertTrue(result["issues"])
                self.assertEqual((result["written"], result["pending"]), (0, 0))
                self.assertEqual(document.read_bytes(), original)
                self.assertEqual(history_store.load_ledger(cfg, local), confirmed)
                write_message(initial)
                rc, restored = self._run_cli(["sync"])
                self.assertEqual((rc, restored["status"], restored["written"]), (0, "ok", 0), restored)
                self.assertEqual(self._run_cli(["search", "OC_SECOND_TOKEN"])[1]["count"], 1)

    def test_antigravity_stop_defers_large_valid_full_transcript_without_downgrade(self) -> None:
        with self._library(count=1) as (state, cloud, home, project):
            sid = "22222222-3333-4444-5555-666666666666"
            logs = home / ".gemini/antigravity/brain" / sid / ".system_generated/logs"
            logs.mkdir(parents=True)
            compact = logs / "transcript.jsonl"
            full = logs / "transcript_full.jsonl"

            def line(i, text):
                return (json.dumps({
                    "step_index": i, "type": "USER_INPUT", "timestamp": f"2026-12-19T08:00:{i:02d}Z",
                    "cwd": str(project), "content": f"<USER_REQUEST>{text}</USER_REQUEST>",
                }) + "\n").encode("utf-8")

            compact.write_bytes(line(0, "COMPACT_ONLY"))
            full.write_bytes(b"".join(line(i, f"FULL_ONLY_{i}") for i in range(9)))
            # 全量转录每行均合规，只有文件总量超过 Stop 的快速处理上限。
            with mock.patch.object(core, "CODEX_META_MAX_LINE_BYTES", 1024):
                self.assertLess(compact.stat().st_size, 1024)
                self.assertLess(max(map(len, full.read_bytes().splitlines(keepends=True))), 1024)
                self.assertGreater(full.stat().st_size, 1024)
                self.assertTrue(history_core._is_valid_agy_full_transcript(full))
                rc, first = self._run_cli(["sync"])
                self.assertEqual((rc, first["status"], first["written"]), (0, "ok", 1), first)
                cfg = history_core._config(state)
                ledger = history_store.load_ledger(cfg, history_store.owner(cfg))
                rel, = (p for p, row in ledger["docs"].items() if row["client"] == "antigravity")
                self.assertFalse(ledger["docs"][rel].get("revision"))
                body = (cloud / rel).read_bytes()
                for i in range(9):
                    self.assertIn(f"FULL_ONLY_{i}".encode(), body)
                self.assertNotIn(b"COMPACT_ONLY", body)
                archived = self._snapshot_tree(cloud)
                index = state / "index.sqlite3"
                before = index.read_bytes()
                rc, stop = self._run_cli(["on-stop", "--client", "antigravity", f"--cwd={project}",
                                          f"--session-id={sid}", f"--transcript={compact}"])
                self.assertEqual((rc, stop["status"], stop["written"]), (0, "partial", 0), stop)
                self.assertIn("deferred_to_sync", stop["issues"])
                self.assertEqual(self._snapshot_tree(cloud), archived)
                self.assertEqual(index.read_bytes(), before)
                rc, again = self._run_cli(["sync"])
                self.assertEqual((rc, again["status"], again["written"], again["pending"]), (0, "ok", 0, 0), again)
                self.assertEqual(self._snapshot_tree(cloud), archived)
                self.assertEqual(self._assert_three_tables_consistent(index), 2)
                self.assertEqual(self._run_cli(["search", "FULL_ONLY_8"])[1]["count"], 1)
                self.assertEqual(self._run_cli(["search", "COMPACT_ONLY"])[1]["count"], 0)

    def test_agy_deferred_stop_keeps_project_for_transcript_and_plan(self) -> None:
        """快速采集超限时，常规补扫仍须沿用本次 Stop 的课题目录。"""
        with self._library(count=0) as (state, cloud, home, project):
            sid = "agy-deferred-project"
            brain = home / ".gemini/antigravity/brain" / sid
            logs = brain / ".system_generated/logs"
            logs.mkdir(parents=True)
            compact = logs / "transcript.jsonl"
            full = logs / "transcript_full.jsonl"
            compact.write_text(json.dumps({"type": "USER_INPUT", "content": "COMPACT_ONLY"}) + "\n", encoding="utf-8")
            full.write_text("".join(json.dumps({
                "type": "USER_INPUT", "step_index": i, "created_at": f"2026-12-20T12:00:{i:02d}Z",
                "content": f"<USER_REQUEST>外推误差核查 FULL_STEP_{i}</USER_REQUEST>",
            }) + "\n" for i in range(10)), encoding="utf-8")
            (brain / "task.md").write_text("仅用于补扫核对 PLAN_DEFERRED", encoding="utf-8")
            with mock.patch.object(core, "CODEX_META_MAX_LINE_BYTES", 1024):
                self.assertTrue(history_core._is_valid_agy_full_transcript(full))
                self.assertGreater(full.stat().st_size, 1024)
                rc, stop = self._run_cli(["on-stop", "--client", "antigravity", f"--cwd={project}",
                                          f"--session-id={sid}", f"--transcript={compact}"])
            self.assertEqual((rc, stop["status"], stop["written"]), (0, "partial", 0), stop)
            self.assertIn("deferred_to_sync", stop["issues"])
            rc, result = self._run_cli(["sync"])
            self.assertEqual((rc, result["status"], result["written"]), (0, "ok", 2), result)
            cfg = history_core._config(state)
            docs = history_store.load_ledger(cfg, history_store.owner(cfg))["docs"]
            self.assertEqual(len(docs), 2)
            expected = "p-" + history_store.digest("alias", "p")
            for client, marker in (("antigravity", "FULL_STEP_9"), ("交接", "PLAN_DEFERRED")):
                with self.subTest(client=client):
                    rel, = (k for k, row in docs.items() if row["client"] == client)
                    body = (cloud / rel).read_text(encoding="utf-8")
                    self.assertIn(marker, body)
                    self.assertNotIn("COMPACT_ONLY", body)
                    self.assertEqual(Path(rel).parts[:2], ("项目", expected))
            rc, again = self._run_cli(["sync"])
            self.assertEqual((rc, again["status"], again["written"]), (0, "ok", 0), again)

    def test_agy_later_exclusion_blocks_saved_stop_directory_and_plan(self) -> None:
        """排除曾登记的 Stop 目录后，不能将新增正文改投未归类目录。"""
        with self._library(count=0) as (state, cloud, home, project):
            sid = "agy-now-excluded"
            brain = home / ".gemini/antigravity/brain" / sid
            full = brain / ".system_generated/logs/transcript_full.jsonl"
            full.parent.mkdir(parents=True)
            first = {"type": "USER_INPUT", "created_at": "2026-12-20T12:00:00Z", "content": "PUBLIC_BEFORE_EXCLUDE"}
            full.write_text(json.dumps(first) + "\n", encoding="utf-8")
            rc, stop = self._run_cli(["on-stop", "--client", "antigravity", f"--cwd={project}",
                                      f"--session-id={sid}", f"--transcript={full}"])
            self.assertEqual((rc, stop["written"]), (0, 1), stop)
            self.assertEqual(self._run_cli(["sync"])[1]["status"], "ok")

            def archive_bytes():
                return {p.relative_to(cloud): p.read_bytes() for p in cloud.rglob("*.md") if p != cloud / "README.md"}

            old = archive_bytes()
            self.assertEqual(len(old), 1)
            self.assertIn(b"PUBLIC_BEFORE_EXCLUDE", next(iter(old.values())))
            with full.open("a", encoding="utf-8") as out:
                out.write(json.dumps({**first, "step_index": 1, "content": "EXCLUDED_NEW_TURN"}) + "\n")
            (brain / "implementation_plan.md").write_text("EXCLUDED_NEW_PLAN", encoding="utf-8")
            rc, result = self._run_cli(["init", "--dest", str(cloud.parent), "--device", "lab",
                                        "--exclude", str(project)])
            self.assertEqual(rc, 0, result)
            self.assertIn(str(project), history_core._config(state)["exclude"])
            for op in ("sync", "backfill"):
                with self.subTest(operation=op):
                    rc, result = self._run_cli([op])
                    self.assertEqual(rc, 0, result)
                    self.assertEqual(archive_bytes(), old)
                    self.assertEqual(self._run_cli(["search", "EXCLUDED_NEW_TURN"])[1]["count"], 0)
                    self.assertEqual(self._run_cli(["search", "EXCLUDED_NEW_PLAN"])[1]["count"], 0)

    def test_agy_duplicate_user_step_preserves_card_reply_and_later_repeat(self) -> None:
        """同一步重发不得打断提问配对，后续同文指令仍须保留。"""
        user = {"type": "USER_INPUT", "step_index": 1, "content": "<USER_REQUEST>撤销</USER_REQUEST>"}
        ask = {"type": "PLANNER_RESPONSE", "step_index": 2,
               "tool_calls": [{"name": "ask_question", "id": "q1", "args": {}}]}
        answer = {"type": "GENERIC", "step_index": 3, "name": "ask_question", "status": "DONE",
                  "tool_call_id": "q1", "content": "Q1: 指定范围\nA1: 仅撤销上次修改"}
        for call_id in ("q1", "q2"):
            with self.subTest(call_id=call_id):
                rows = [user, ask, dict(user), {**answer, "tool_call_id": call_id}, {**user, "step_index": 4}]
                events = list(history_core.parse(rows, {}, []))
                expected = ["撤销", "撤销"]
                if call_id == "q1":
                    expected.insert(1, "【提问卡选择】\nA1: 仅撤销上次修改")
                self.assertEqual([text for role, text, *_ in events if role == "user"], expected)

    def test_agy_hidden_finish_arguments_never_enter_visible_reply(self) -> None:
        """仅可见的工作流交付可以并入助手正文，嵌套隐藏标记也应生效。"""
        shown = {"name": "finish", "args": {"summary": "可见结论"}}
        hidden = {"name": "finish", "args": {"summary": "内部草案"}}
        for call in ({**hidden, "hidden": True},
                     {**hidden, "metadata": {"visibility": "private"}},
                     {"function": {**hidden, "isHidden": True}}):
            with self.subTest(call=call):
                row = {"type": "PLANNER_RESPONSE", "plannerResponse": {"toolCalls": [call, shown]}}
                events = list(history_core.parse([row], {}, []))
                self.assertEqual([text for role, text, *_ in events if role == "assistant"], ["可见结论"])

    def test_history_receipt_keeps_terminal_facts_separate(self) -> None:
        """交接摘要保留各项终态证据，未确认型号不得由请求型号替代。"""
        with self._library(count=0) as (_, cloud, _, project):
            folder = project / ".agents/subagent_receipts"
            folder.mkdir(parents=True)
            receipt = {
                "schema_version": 3, "status": "completed", "timestamp": "2026-12-20T12:00:00Z",
                "receipt_id": "abcd1234", "target": "codex", "preset": "work",
                "summary": "运行超时，保留现场", "actual_model": "requested-model", "confirmed_model": None,
                "exit_code": 124, "process_exit_code": -15, "verify_exit_code": 3, "error_code": "timeout",
                "verdict": "rejected_timeout_dirty", "rollback_status": "partial_failed",
            }
            stem = "20261220_120000_codex_abcd1234"
            running = {"status": "running", "receipt_id": "abcd1234", "summary": "仍在运行"}
            (folder / (stem + ".running.json")).write_text(json.dumps(running), encoding="utf-8")
            (folder / (stem + ".final.json")).write_text(json.dumps(receipt), encoding="utf-8")
            check = {**receipt, "receipt_id": "abcd5678", "summary": "仅查询版本", "preset": "review",
                     "verdict": "review_unresolved", "rollback_status": "not_required", "error_code": None,
                     "exit_code": 0, "process_exit_code": 0, "verify_exit_code": None, "confirmed_model": "observed-model"}
            (folder / "20261220_120001_codex_abcd5678.json").write_text(json.dumps(check), encoding="utf-8")
            legacy = {"receipt_id": "abcd9101", "summary": "旧版普通查询", "exit_code": 0}
            (folder / "20261220_120002_codex_abcd9101.json").write_text(json.dumps(legacy), encoding="utf-8")
            rc, result = self._run_cli(["sync"])
            self.assertEqual((rc, result["status"]), (0, "ok"), result)
            texts = [p.read_text(encoding="utf-8") for p in cloud.rglob("*.md") if "回执" in p.parts]
            timed_out, = (text for text in texts if receipt["summary"] in text)
            unresolved, = (text for text in texts if check["summary"] in text)
            previous, = (text for text in texts if legacy["summary"] in text)
            self.assertIn("退出码 0", previous)
            for invented in ("review_approved", "审查通过", "已回滚", "自检退出码 `0`"):
                self.assertNotIn(invented, previous)
            for value in ("rejected_timeout_dirty", "partial_failed", "-15", "自检退出码 `3`", "退出码 124",
                          "请求模型 `requested-model`"):
                with self.subTest(value=value):
                    self.assertIn(value, timed_out)
            self.assertNotIn("已回滚", timed_out)
            self.assertNotIn("observed-model", timed_out)
            self.assertIn("review_unresolved", unresolved)
            self.assertNotIn("review_approved", unresolved)
            self.assertIn("observed-model", unresolved)
            with self.subTest(field="actual_model"):
                self.assertIn("requested-model", unresolved)
            with self.subTest(field="status"):
                self.assertNotIn(running["summary"], "\n".join(texts))
                self.assertEqual(len(texts), 3)

    def _agy_sample(self, home: Path, *, full: bool = True, text: str = "核对残差") -> Path:
        """转录无工作目录字段，仅能从 Stop 获知课题归属。"""
        logs = home / ".gemini/antigravity/brain/agy-sample/.system_generated/logs"
        logs.mkdir(parents=True, exist_ok=True)
        source = logs / ("transcript_full.jsonl" if full else "transcript.jsonl")
        row = {"type": "USER_INPUT", "created_at": "2026-12-20T12:00:00Z", "content": text}
        source.write_text(json.dumps(row) + "\n", encoding="utf-8")
        return source

    def test_agy_cache_rechecks_attachment_without_transcript_edit(self) -> None:
        with self._library(count=0) as (_, cloud, home, _):
            source = self._agy_sample(home)
            initial = source.stat()
            plan = source.parents[2] / "task.md"
            plan.write_text("原方案", encoding="utf-8")
            rc, first = self._run_cli(["sync"])
            self.assertEqual((rc, first["status"], first["written"]), (0, "ok", 2), first)
            with mock.patch.object(history_core, "_session", wraps=history_core._session) as parse:
                rc, again = self._run_cli(["sync"])
                self.assertEqual((rc, again["status"], again["written"]), (0, "ok", 0), again)
                self.assertNotIn("invalid_source_cache", again["observations"])
                parse.assert_not_called()
            plan.write_text("修订方案及反例", encoding="utf-8")
            rc, updated = self._run_cli(["sync"])
            self.assertEqual((rc, updated["status"], updated["written"]), (0, "ok", 1), updated)
            self.assertEqual(source.stat().st_mtime_ns, initial.st_mtime_ns)
            self.assertTrue(any("修订方案及反例" in p.read_text(encoding="utf-8") for p in cloud.rglob("*.md")))

    def test_agy_cache_rechecks_stop_binding_without_transcript_edit(self) -> None:
        with self._library(count=0) as (state, cloud, home, project):
            source = self._agy_sample(home)
            initial = source.stat()
            rc, first = self._run_cli(["sync"])
            self.assertEqual((rc, first["status"], first["written"]), (0, "ok", 1), first)
            self.assertTrue(any((cloud / "独立对话").rglob("*.md")))
            # 仅更新 Stop 的目录依据，避免钩子直接交付掩盖补扫沿用旧缓存的问题。
            table = state / "redactions/stop-cwds.json"
            history_store.record_stop_cwd(source, {"_cwd_map_path": table}, str(project))
            rc, rebound = self._run_cli(["sync"])
            self.assertEqual((rc, rebound["status"]), (0, "ok"), rebound)
            self.assertEqual(source.stat().st_mtime_ns, initial.st_mtime_ns)
            root = cloud / "项目" / ("p-" + history_store.digest("alias", "p"))
            docs = [p.read_text(encoding="utf-8") for p in root.rglob("*.md")]
            self.assertEqual(len(docs), 1)
            self.assertTrue(any("核对残差" in body for body in docs))

    def test_agy_excluded_first_stop_survives_transcript_format_switch(self) -> None:
        for full_first in (False, True):
            with self.subTest(full_first=full_first), self._library(count=0) as (_, cloud, home, project):
                rc, init = self._run_cli(["init", "--dest", str(cloud.parent), "--device", "lab",
                                          "--exclude", str(project)])
                self.assertEqual((rc, init["status"]), (0, "ok"), init)
                old = self._agy_sample(home, full=full_first, text="排除原文")
                rc, stop = self._run_cli(["on-stop", "--client", "antigravity", f"--cwd={project}",
                                          "--session-id=agy-sample", f"--transcript={old}"])
                self.assertEqual((rc, stop["written"]), (0, 0), stop)
                new = self._agy_sample(home, full=not full_first, text="排除后续正文")
                if full_first:
                    old.unlink()  # 仅剩精简转录，强制补扫切换来源。
                (new.parents[2] / "task.md").write_text("排除附件", encoding="utf-8")
                rc, sync = self._run_cli(["sync"])
                self.assertEqual((rc, sync["written"], sync["pending"]), (0, 0, 0), sync)
                self.assertFalse(any(p != cloud / "README.md" for p in cloud.rglob("*.md")))

    def test_agy_damaged_or_full_stop_table_preserves_evidence_and_exclusions(self) -> None:
        for reason in ("invalid_stop_cwds", "stop_cwds_full"):
            with self.subTest(reason=reason), self._library(count=0) as (state, cloud, home, project):
                table = state / "redactions/stop-cwds.json"
                full = reason == "stop_cwds_full"
                entries = {history_store.stop_mask_key(project / str(i)): str(project)
                           for i in range(8192 if full else 1)}
                checksum = history_store._mask_checksum(entries) if full else "0" * 64
                history_store.save(table, {"schema": 1, "entries": entries, "sha256": checksum})
                before = table.read_bytes()
                if full:
                    cfg = {"_cwd_map_path": table, "_stop_cwds": entries.copy()}
                    with self.assertRaisesRegex(ValueError, "stop_cwds_full"):
                        history_store.record_stop_cwd(project / "new", cfg, str(project))
                    self.assertEqual(cfg["_stop_cwds"], entries)
                self._agy_sample(home, text="不得补投")
                rc, result = self._run_cli(["init", "--dest", str(cloud.parent), "--device", "lab",
                                            "--exclude", str(project)])
                self.assertEqual((rc, result["status"], result["written"]), (0, "partial", 0), result)
                self.assertIn(reason, result["issues"])
                self.assertFalse(result["archive"]["confirmed"])
                self.assertEqual(table.read_bytes(), before)
                self.assertFalse(any(p != cloud / "README.md" for p in cloud.rglob("*.md")))

    def test_history_legacy_approval_needs_explicit_terminal_decision_and_success(self) -> None:
        with self._library(count=0) as (_, cloud, _, project):
            folder = project / "state/receipts"
            folder.mkdir(parents=True)
            cases = (
                ("仅查询版本", 0, False),
                ("VERDICT: APPROVE\n以上为引用", 0, False),
                ("核查完毕\nVERDICT: APPROVE", 1, False),
                ("核查完毕\nVERDICT: APPROVE", 0, True),
            )
            for i, (summary, code, _) in enumerate(cases):
                doc = {"receipt_id": f"old-{i}", "summary": f"旧记录{i}\n{summary}", "exit_code": code,
                       "verdict": "review_approved", "review_decision_token": "APPROVE"}
                (folder / f"old-{i}.final.json").write_text(json.dumps(doc), encoding="utf-8")
                (folder / f"old-{i}.json").write_text(json.dumps({**doc, "summary": "早期占位"}), encoding="utf-8")
            rc, result = self._run_cli(["sync"])
            texts = [p.read_text(encoding="utf-8") for p in cloud.rglob("*.md") if "回执" in p.parts]
            with self.subTest(terminal_count=True):
                self.assertEqual((rc, result["status"], result["written"]), (0, "ok", len(cases)), result)
                self.assertEqual(len(texts), len(cases))
            for i, (_, _, approved) in enumerate(cases):
                with self.subTest(index=i):
                    body, = (s for s in texts if f"旧记录{i}" in s)
                    self.assertEqual("review_approved" in body, approved)
                    self.assertEqual("review_unresolved" in body, not approved)

    def test_agy_nested_finish_records_keep_visible_summary_only(self) -> None:
        args = {"summary": "可见结论", "details": [{"hidden": True, "text": "隐藏草案"}],
                "report": {"visibility": "private", "content": "内部记录"}, "thinking": "过程草稿"}
        row = {"type": "PLANNER_RESPONSE", "tool_calls": [{"name": "finish", "args": json.dumps(args)}]}
        body = "\n".join(text for role, text, *_ in history_core.parse([row], {}, []) if role == "assistant")
        self.assertIn("可见结论", body)
        for hidden in ("隐藏草案", "内部记录", "过程草稿"):
            self.assertNotIn(hidden, body)

    def test_agy_pending_exclusion_survives_missing_transcript_and_plan(self) -> None:
        """离线暂存先于 Stop 的目录证据，恢复在线时仍应复查转录和附件。"""
        for full in (False, True):
            with self.subTest(full=full), self._library(count=0) as (state, cloud, home, project):
                rc, init = self._run_cli(["init", "--dest", str(cloud.parent), "--device", "lab",
                                          "--exclude", str(project)])
                self.assertEqual((rc, init["status"]), (0, "ok"), init)
                source = self._agy_sample(home, full=full, text="EXCLUDED_OFFLINE_TURN")
                plan = source.parents[2] / "task.md"
                plan.write_text("EXCLUDED_OFFLINE_PLAN", encoding="utf-8")
                with mock.patch.object(history_store, "check_destination", return_value=False):
                    rc, queued = self._run_cli(["sync"])
                    self.assertEqual((rc, queued["status"], queued["pending"]), (0, "offline", 2), queued)
                    packets = {p: p.read_bytes() for p in (state / "pending").glob("*.json")}
                    self.assertEqual({json.loads(b)["item"]["client"] for b in packets.values()}, {"交接", "antigravity"})
                    rc, stop = self._run_cli(["on-stop", "--client", "antigravity", f"--cwd={project}",
                                              "--session-id=agy-sample", f"--transcript={source}"])
                    self.assertEqual((rc, stop["written"]), (0, 0), stop)
                    saved = history_store.load_stop_cwds(state / "redactions/stop-cwds.json")
                    self.assertEqual(saved[history_store.stop_mask_key(source)], str(project))
                    source.unlink()
                    plan.unlink()
                rc, result = self._run_cli(["sync"])
                self.assertEqual((rc, result["status"], result["written"], result["pending"]),
                                 (0, "partial", 0, 2), result)
                self.assertEqual(result["issues"].get("pending_excluded"), 2, result)
                self.assertFalse(result["archive"]["confirmed"])
                self.assertEqual({p: p.read_bytes() for p in (state / "pending").glob("*.json")}, packets)
                self.assertFalse(any(p != cloud / "README.md" for p in cloud.rglob("*.md")))
                for token in ("EXCLUDED_OFFLINE_TURN", "EXCLUDED_OFFLINE_PLAN"):
                    self.assertEqual(self._run_cli(["search", token])[1]["count"], 0)

    def test_codex_stop_binding_keeps_sql_dedup_and_suppressed_after_source_loss(self) -> None:
        """不改缓存策略，移走已通过 Stop 绑定的转录后，数据库不补投旧发言或已遮蔽回显。"""
        with self._library(count=0) as (state, cloud, home, project):
            sid = "12345678-1111-4222-8333-123456789012"
            stamp = "2026-12-20T12:00:00Z"
            source = home / ".codex/sessions" / f"rollout-2026-12-20T12-00-00-{sid}.jsonl"
            source.parent.mkdir(parents=True)
            text, echo = "ONE_VISIBLE_TURN", "OMITTED_USER_ECHO"
            rows = [
                {"type": "session_meta", "payload": {"id": sid, "cwd": str(project)}},
                {"type": "event_msg", "payload": {"type": "user_message", "turn_id": "t1", "message": echo}},
                {"type": "response_item", "payload": {"type": "message", "role": "user", "turn_id": "t1",
                                                       "content": [{"type": "input_text", "text": text}]}},
            ]
            source.write_text("".join(json.dumps({**r, "timestamp": stamp}) + "\n" for r in rows), encoding="utf-8")
            with closing(sqlite3.connect(home / ".codex/thread_history_1.sqlite")) as db:
                db.execute("CREATE TABLE messages(thread_id TEXT, role TEXT, content TEXT, timestamp TEXT)")
                db.executemany("INSERT INTO messages VALUES (?, 'user', ?, ?)", [(sid, s, stamp) for s in (text, echo)])
                db.commit()
            rc, stop = self._run_cli(["on-stop", "--client", "codex", f"--cwd={project}",
                                      f"--session-id={sid}", f"--transcript={source}"])
            self.assertEqual((rc, stop["written"]), (0, 1), stop)
            saved = history_store.load_stop_cwds(state / "redactions/stop-cwds.json")
            self.assertEqual(saved[history_store.stop_mask_key(source)], str(project))
            rc, first = self._run_cli(["sync"])
            self.assertEqual((rc, first["status"], first["written"]), (0, "ok", 0), first)
            cache = state / "sources.json"
            key = history_store.digest("codex", os.path.normcase(str(source.absolute())))
            proof = json.loads(cache.read_bytes())[key]["sql_seen"]
            self.assertEqual(proof["counts"], {history_store.digest("user", text): 1})
            self.assertEqual(proof["suppressed"], [history_store.digest("user", echo)])
            source.unlink()
            rc, after = self._run_cli(["sync"])
            self.assertEqual((rc, after["status"], after["written"]), (0, "ok", 0), after)
            self.assertEqual(json.loads(cache.read_bytes())[key]["sql_seen"], proof)
            self.assertFalse(list(cloud.rglob("*sql-*.md")))
            self.assertEqual(self._run_cli(["search", text])[1]["count"], 1)
            self.assertEqual(self._run_cli(["search", echo])[1]["count"], 0)

    def test_snapshot_member_validation_precedes_cleanup(self) -> None:
        with self._library() as (state, _, home, _):
            src = home / "source.db"
            with closing(sqlite3.connect(src)) as db:
                db.execute("CREATE TABLE example(n)")
            ws = state / ".ext-sqlite-snap"
            with self.assertRaises(ValueError):
                with core.readonly_sqlite_snapshot(src, workspace_dir=ws) as snap:
                    db_copy = Path(snap.execute("PRAGMA database_list").fetchone()[2])
                    foreign = db_copy.with_name("unrelated.txt")
                    foreign.write_bytes(b"keep")
            self.assertEqual(foreign.read_bytes(), b"keep")
            self.assertTrue(db_copy.exists())
            with self.assertRaises(ValueError):
                with core.readonly_sqlite_snapshot(src, workspace_dir=ws):
                    self.fail("不得复用含未登记文件的快照目录")
            self.assertEqual(foreign.read_bytes(), b"keep")
            foreign.unlink()
            with core.readonly_sqlite_snapshot(src, workspace_dir=ws) as snap:
                self.assertEqual(snap.execute("SELECT count(*) FROM example").fetchone(), (0,))
            self.assertFalse(ws.exists())

    def test_snapshot_retry_holds_one_copy(self) -> None:
        with self._library() as (state, _, home, _):
            src = home / "source.db"
            with closing(sqlite3.connect(src)) as db:
                db.execute("CREATE TABLE example(n)")
            ws = state / ".ext-sqlite-snap"
            signatures = core._sqlite_stat_sig
            samples = []

            def change_once(path, *, optional):
                sig = signatures(path, optional=optional)
                if path == src:
                    samples.append(sum(p.stat().st_size == src.stat().st_size for p in ws.rglob("*") if p.is_file()))
                    if len(samples) == 2:
                        return sig[0], sig[1] + 1, sig[2]
                return sig

            with mock.patch.object(core, "_sqlite_stat_sig", side_effect=change_once):
                with core.readonly_sqlite_snapshot(src, workspace_dir=ws) as snap:
                    self.assertEqual(snap.execute("SELECT count(*) FROM example").fetchone(), (0,))
            self.assertGreaterEqual(len(samples), 4)
            self.assertEqual(max(samples), 1)
            self.assertFalse(ws.exists())

    def test_unowned_recovery_inputs_are_preserved(self) -> None:
        with self._library() as (state, _, _, _):
            idx = state / "index.sqlite3"
            cfg = history_core._config(state)
            note = state / "pending/.staging-note.tmp"
            note.write_bytes(b"keep")
            self.assertEqual(self._run_cli(["sync"])[1]["status"], "ok")
            self.assertEqual(note.read_bytes(), b"keep")
            slot = state / ".reindex-staging"
            slot.mkdir()
            self.assertEqual(self._run_cli(["reindex"])[0], 2)
            self.assertTrue(slot.is_dir())
            (slot / "owner.json").write_text(json.dumps({
                "schema": 1, "state_id": history_store._state_owner_digest(state), "purpose": "cae-history-reindex",
            }), encoding="utf-8")
            before = self._snapshot_tree(slot)
            self.assertEqual(self._run_cli(["reindex"])[0], 2)
            self.assertEqual(self._snapshot_tree(slot), before)
            (slot / "owner.json").unlink()
            slot.rmdir()
            intent = state / ".index-publish.json"
            history_store.save(intent, {
                "schema": 1, "purpose": "cae-history-index-publish", "state_id": history_store._state_owner_digest(state),
                "library": cfg["library"], "phase": "unknown",
            })
            self.assertEqual(self._run_cli(["reindex"])[0], 2)
            self.assertTrue(intent.is_file())
            intent.unlink()
            idx.unlink()
            journal = state / "index.sqlite3-journal"
            journal.write_bytes(b"orphan")
            self.assertEqual(self._run_cli(["reindex"])[0], 2)
            self.assertEqual(journal.read_bytes(), b"orphan")
            self.assertFalse(idx.exists())

    def test_interrupted_packet_and_marker_writes_use_one_bounded_slot(self) -> None:
        with self._library() as (state, cloud, home, _):
            idx = state / "index.sqlite3"
            original = os.replace
            interrupted = []
            transcript = next((home / ".claude/projects").rglob("*.jsonl"))
            before = self._snapshot_tree(cloud)

            def interrupt(src, dst):
                if Path(dst).parent.name == "pending":
                    interrupted.append(Path(src))
                    raise KeyboardInterrupt()
                return original(src, dst)

            for turn in range(3):
                with transcript.open("a", encoding="utf-8") as fp:
                    fp.write(json.dumps({"type": "user", "timestamp": "2026-12-20T11:00:00Z",
                                         "message": {"role": "user", "content": f"追加第 {turn} 条"}}) + "\n")
                with mock.patch("os.replace", side_effect=interrupt), self.assertRaises(KeyboardInterrupt):
                    self._run_cli(["sync"])
                self.assertEqual(self._snapshot_tree(cloud), before)
                self.assertEqual(self._assert_three_tables_consistent(idx), 2)
            self.assertEqual(len(interrupted), 3)
            self.assertEqual(len(set(interrupted)), 1)
            self.assertEqual(self._run_cli(["sync"])[1]["status"], "ok")
            self.assertFalse(interrupted[-1].exists())
            self.assertEqual(self._run_cli(["search", "追加第 2 条"])[1]["count"], 1)

    def test_index_replacement_does_not_quarantine_transient_failure(self) -> None:
        with self._library() as (state, _, _, _):
            original = (state / "index.sqlite3").read_bytes()
            for error in ("database is locked", "disk I/O error", "unable to open database file"):
                with self.subTest(error=error), mock.patch.object(
                    history_store, "_open_readonly", side_effect=sqlite3.OperationalError(error)
                ):
                    rc, result = self._run_cli(["reindex"])
                    self.assertEqual(rc, 2, result)
                    self.assertFalse((state / ".index-quarantine").exists())
                    self.assertEqual((state / "index.sqlite3").read_bytes(), original)

    def test_missing_mountinfo_never_trusts_guest_directory(self) -> None:
        with self._library() as (state, _, home, _):
            with (
                mock.patch.dict(os.environ, {"UGUARD_HISTORY_HOST_MOUNT": str(home)}),
                mock.patch.object(history_store, "_read_proc_mountinfo", return_value=""),
                mock.patch.object(history_store, "_volume_capacity_and_free", return_value=(1 << 40, 1 << 39)),
            ):
                with self.assertRaises(history_store.StorageBudgetError) as cm:
                    history_store.check_storage_budget(state, {}, side="wsl", required_bytes=4096, scheduled=True)
                self.assertEqual(cm.exception.reason, "host_disk_unknown")

    def test_dry_run_active_wal_never_spills_to_disk(self) -> None:
        with self._library() as (state, cloud, home, _):
            src = home / ".local/share/opencode/opencode.db"
            with closing(sqlite3.connect(src)) as db:
                self.assertEqual(db.execute("PRAGMA journal_mode=WAL").fetchone(), ("wal",))
                db.execute("PRAGMA wal_autocheckpoint=0")
                db.execute("CREATE TABLE project(id TEXT PRIMARY KEY, worktree TEXT)")
                db.commit()
                self.assertGreater(src.with_name("opencode.db-wal").stat().st_size, 32)
                roots = (state, cloud, home)
                before = [self._snapshot_tree(p) for p in roots]
                with (
                    mock.patch("tempfile.mkdtemp", side_effect=AssertionError("预演禁止新建磁盘快照")),
                    mock.patch.object(core, "readonly_sqlite_snapshot", side_effect=AssertionError("预演禁止复制外部库")),
                ):
                    for cmd in ("sync", "backfill"):
                        rc, res = self._run_cli([cmd, "--dry-run"])
                        self.assertEqual((rc, res["status"]), (0, "partial"), res)
                        self.assertIn("sqlite_preview_requires_snapshot", res["issues"])
                self.assertEqual([self._snapshot_tree(p) for p in roots], before)

    def test_two_devices_index_and_readback_progress(self) -> None:
        with self._library() as (state, cloud, _, _):
            cfg = history_core._config(state)
            with tempfile.TemporaryDirectory(prefix="hist-device-b-") as tmp:
                base = Path(tmp).resolve()
                _, remote_state, other, project = self._setup_workspace(base, initial_sessions=1)
                with (
                    mock.patch.dict(os.environ, self._iso_env(base, remote_state, other)),
                    mock.patch.object(Path, "home", return_value=other),
                ):
                    rc, remote = self._run_cli([
                        "init", "--dest", str(cloud.parent), "--device", "remote", "--project", f"other={project}",
                        "--expect-library-sha256", hashlib.sha256((cloud / "library.json").read_bytes()).hexdigest(),
                    ])
                    self.assertEqual((rc, remote["status"]), (0, "ok"), remote)
                    remote_id = history_store.owner(history_core._config(remote_state))
            self.assertFalse(self._run_cli(["status"])[1]["index_current"])
            ledger = history_store.load_ledger(cfg, remote_id)
            expected = history_store._generation(ledger)
            local_id = history_store.owner(cfg)
            with mock.patch.object(history_store, "mark_index_current", side_effect=OSError(errno.EIO, "state")):
                _, failed = self._run_cli(["sync"])
            self.assertEqual(failed["status"], "partial")
            self.assertNotIn(remote_id, history_store.load_ledger(cfg, local_id)["readback"])
            with mock.patch.object(history_store, "publish_readback", side_effect=OSError(errno.EIO, "publish")):
                _, incomplete = self._run_cli(["sync"])
            self.assertEqual(incomplete["status"], "partial")
            self.assertTrue(incomplete["index"]["current"])
            self.assertNotIn(remote_id, history_store.load_ledger(cfg, local_id)["readback"])
            self.assertEqual(self._run_cli(["status"])[1]["status"], "partial")
            with mock.patch.object(history_store, "_open_index_writer", side_effect=AssertionError("已提交的索引不应重写")):
                _, done = self._run_cli(["sync"])
            self.assertEqual((done["status"], done["written"]), ("ok", 0))
            self.assertEqual(history_store.load_ledger(cfg, local_id)["readback"].get(remote_id), expected)
            self.assertEqual(self._run_cli(["status"])[1]["status"], "ok")
            self.assertEqual(self._assert_three_tables_consistent(state / "index.sqlite3"), 3)

    def test_concurrent_history_commands_and_failed_cross_thread_close(self) -> None:
        with self._library() as (state, _, home, project):
            started, release = threading.Event(), threading.Event()
            source = next((home / ".claude/projects").rglob("*.jsonl"))
            initial = history_core._documents

            def hold_writer(*args, **kwargs):
                started.set()
                if not release.wait(15):
                    raise TimeoutError("测试未按时释放同步线程")
                yield from initial(*args, **kwargs)

            def run(*args):
                return history_core.run(cae_history._build_parser().parse_args(args), cae_history._detect_side(),
                                        cae_history.decompress_zstd_lines)

            with ThreadPoolExecutor(max_workers=5) as pool:
                with mock.patch.object(history_core, "_documents", side_effect=hold_writer):
                    task = pool.submit(run, "sync")
                    try:
                        self.assertTrue(started.wait(5))
                        write = pool.submit(run, "reindex")
                        hook = pool.submit(history_core.on_stop, source, project, "claude", "sess-000",
                                           cae_history.decompress_zstd_lines)
                        since = pool.submit(run, "since", "--after", "2026-12-18")
                        search = pool.submit(run, "search", "INIT_TOK_001")
                        self.assertEqual(since.result(timeout=5)["count"], 2)
                        self.assertEqual(search.result(timeout=5)["count"], 1)
                        self.assertEqual(hook.result(timeout=5)["reason"], "lock_busy")
                        self.assertIsInstance(write.exception(timeout=5), TimeoutError)
                    finally:
                        release.set()
                    self.assertEqual(task.result(timeout=5)["status"], "ok")

                idx = state / "index.sqlite3"
                with closing(history_store._open_readonly(idx)) as reader:
                    self.assertIsInstance(pool.submit(reader.close).exception(timeout=5), sqlite3.ProgrammingError)
                    with self.assertRaises(sqlite3.OperationalError), history_store._exclusive_index_lock(idx, timeout_ms=30):
                        self.fail("跨线程关闭失败时不得释放活动读锁")
                    self.assertEqual(reader.execute("SELECT count(*) FROM docs").fetchone(), (2,))
                self.assertEqual(run("reindex")["indexed"], 2)
                self.assertEqual(self._assert_three_tables_consistent(idx), 2)

    def test_kill_during_snapshot_and_on_both_sides_of_publication(self) -> None:
        with self._library() as (state, _, home, _):
            src = home / ".codex/codex.db"
            with closing(sqlite3.connect(src)) as db:
                db.execute("CREATE TABLE example(n)")
            idx = state / "index.sqlite3"
            job = """
import os, signal, sys
from pathlib import Path
from runtime.history import cae_history, history_store
from runtime.l0_core import core
phase, marker = sys.argv[1:]
def terminate():
    Path(marker).write_text(phase, encoding='utf-8')
    if os.name == 'nt':
        os._exit(91)
    os.kill(os.getpid(), signal.SIGTERM if phase == 'snapshot' else signal.SIGKILL)
if phase == 'snapshot':
    copy = core._copy_sqlite_member
    def stop_after_copy(*a, **kw):
        n = copy(*a, **kw)
        if n:
            terminate()
        return n
    core._copy_sqlite_member = stop_after_copy
    cae_history.main(['sync'])
else:
    replace = history_store._replace_with_bounded_retry
    def stop_at_replace(src, dst):
        if phase == 'before':
            terminate()
        replace(src, dst)
        terminate()
    history_store._replace_with_bounded_retry = stop_at_replace
    cae_history.main(['reindex'])
"""
            for phase in ("snapshot", "before", "after"):
                with self.subTest(phase=phase):
                    marker = state.parent / phase
                    old = idx.stat()
                    proc = subprocess.run([sys.executable, "-B", "-X", "utf8", "-c", job, phase, str(marker)],
                                          cwd=REPO_ROOT, capture_output=True, timeout=30)
                    self.assertEqual(marker.read_text(encoding="utf-8"), phase, proc.stderr)
                    self.assertEqual(proc.returncode, 91 if os.name == "nt" else (-15 if phase == "snapshot" else -9))
                    self.assertEqual(os.path.samestat(old, idx.stat()), phase != "after")
                    self.assertEqual(self._assert_three_tables_consistent(idx), 2)
                    if phase == "snapshot":
                        self.assertTrue((state / ".ext-sqlite-snap").is_dir())
                        src.unlink()
                    else:
                        self.assertTrue((state / ".reindex-staging").is_dir())
                    self.assertEqual(self._run_cli(["sync"])[1]["status"], "ok")
                    self.assertFalse((state / ".ext-sqlite-snap").exists())
                    self.assertFalse((state / ".reindex-staging").exists())
                    self.assertEqual(self._assert_three_tables_consistent(idx), 2)

    def test_disk_decline_before_commit_and_publication(self) -> None:
        with self._library() as (state, _, home, _):
            source = next((home / ".claude/projects").rglob("*.jsonl"))
            with source.open("a", encoding="utf-8") as f:
                f.write(json.dumps({"type": "user", "timestamp": "2026-12-20T09:00:00Z",
                                    "message": {"role": "user", "content": "SPACE_RECHECK_101"}}) + "\n")
            idx = state / "index.sqlite3"
            initial = idx.read_bytes()
            real_update = history_store._update_database
            real_check = history_store.check_storage_budget
            for action in ("sync", "reindex"):
                with self.subTest(action=action):
                    filled = []

                    def after_write(*a, **kw):
                        result = real_update(*a, **kw)
                        if not kw.get("probe"):
                            filled.append("written")
                        return result

                    def check(*a, **kw):
                        if filled:
                            filled.append("blocked")
                            raise history_store.StorageBudgetError("insufficient_disk_space")
                        return real_check(*a, **kw)

                    with (
                        mock.patch.object(history_store, "_update_database", side_effect=after_write),
                        mock.patch.object(history_store, "check_storage_budget", side_effect=check),
                    ):
                        rc, result = self._run_cli([action])
                    self.assertEqual(filled, ["written", "blocked"], result)
                    self.assertNotEqual(result["status"], "ok")
                    self.assertEqual(rc, 0 if action == "sync" else 2)
                    self.assertEqual(idx.read_bytes(), initial)
                    self.assertEqual(self._assert_three_tables_consistent(idx), 2)
            self.assertEqual(self._run_cli(["sync"])[1]["status"], "ok")
            self.assertEqual(self._run_cli(["search", "SPACE_RECHECK_101"])[1]["count"], 1)

    def test_uncertain_host_mount_does_not_authorize_large_wsl_writes(self) -> None:
        with self._library() as (state, _, home, _):
            known = home.as_posix().replace(" ", r"\040")
            table = f"80 36 0:50 / {known} rw - drvfs E:\\ rw\n"
            with (
                mock.patch.object(history_store, "_read_proc_mountinfo", return_value=table),
                mock.patch.object(history_store, "_volume_capacity_and_free", return_value=(1 << 40, 1 << 39)),
            ):
                # 可见一个盘符不能证明该卷承载 VHDX。
                with self.assertRaises(history_store.StorageBudgetError) as unknown:
                    history_store.check_storage_budget(state, {}, side="wsl", required_bytes=1 << 30, is_rebuild=True)
                self.assertEqual(unknown.exception.reason, "host_disk_unknown")
                with self.assertRaises(history_store.StorageBudgetError) as unbound:
                    history_store.check_storage_budget(state, {}, side="wsl", required_bytes=4096, scheduled=True)
                self.assertEqual(unbound.exception.reason, "host_disk_unknown")
                history_store.check_storage_budget(state, {"wsl_host_mount": str(home)}, side="wsl",
                                                   required_bytes=1 << 30, is_rebuild=True)

    def test_rebuild_checks_file_identity_before_publication(self) -> None:
        with self._library() as (state, _, _, _):
            idx = state / "index.sqlite3"
            original = history_store._update_database
            displaced = state / "external.sqlite3"
            displaced.write_bytes(idx.read_bytes())
            replacement_id = displaced.stat()

            def change_index(*args, **kw):
                result = original(*args, **kw)
                if not kw.get("probe"):
                    # 读连接持有旧文件时，Windows 不允许替换。将替换延迟至该连接已关闭。
                    changed.append(True)
                return result

            changed = []
            real_check = history_store.check_storage_budget

            def displace_after_close(*a, **kw):
                if changed and len(changed) == 1:
                    changed.append(True)
                elif len(changed) == 2:
                    os.replace(displaced, idx)
                    changed.append(True)
                return real_check(*a, **kw)

            with (
                mock.patch.object(history_store, "_update_database", side_effect=change_index),
                mock.patch.object(history_store, "check_storage_budget", side_effect=displace_after_close),
            ):
                rc, result = self._run_cli(["reindex"])
            self.assertEqual(len(changed), 3)
            self.assertEqual(rc, 2, result)
            self.assertTrue(os.path.samestat(idx.stat(), replacement_id))
            self.assertEqual(self._assert_three_tables_consistent(idx), 2)

    def test_missing_index_metadata_never_advances_on_partial_delivery(self) -> None:
        with self._library() as (state, cloud, home, _):
            transcript = next((home / ".claude/projects").rglob("*.jsonl"))
            with transcript.open("a", encoding="utf-8") as f:
                f.write(json.dumps({"type": "user", "timestamp": "2026-12-20T09:00:00Z",
                                    "message": {"role": "user", "content": "CLOUD_RECOVERY_APPEND"}}) + "\n")
            cfg = history_core._config(state)
            before = history_store.load_ledger(cfg, history_store.owner(cfg))
            original = history_store._publish
            failures = []

            def stop_before_manifest(*a, **kw):
                failures.append("manifest")
                raise OSError(errno.EIO, "cloud publish interrupted")

            with mock.patch.object(history_store, "_publish", side_effect=stop_before_manifest):
                _, res = self._run_cli(["sync"])
            self.assertEqual(failures, ["manifest"])
            self.assertEqual(res["status"], "partial")
            self.assertFalse(res["archive"]["confirmed"])
            self.assertGreater(res["pending"], 0)
            self.assertFalse(self._run_cli(["status"])[1]["index_current"])
            self.assertEqual(history_store.load_ledger(cfg, history_store.owner(cfg)), before)
            self.assertTrue(any("CLOUD_RECOVERY_APPEND" in f.read_text(encoding="utf-8") for f in cloud.rglob("*.md")))

            def fail_after_manifest(*a, **kw):
                original(*a, **kw)
                raise OSError(errno.EIO, "cloud readback interrupted")

            with mock.patch.object(history_store, "_publish", side_effect=fail_after_manifest):
                _, res = self._run_cli(["sync"])
            self.assertEqual((res["status"], res["pending"]), ("partial", 1))
            confirmed = history_store.load_ledger(cfg, history_store.owner(cfg))
            self.assertNotEqual(confirmed["docs"], before["docs"])
            with mock.patch.object(history_store, "_deliver_pending_doc", wraps=history_store._deliver_pending_doc), \
                    mock.patch.object(history_store, "checked_write", side_effect=AssertionError("禁止重复提交已确认内容")):
                _, done = self._run_cli(["sync"])
            self.assertEqual((done["status"], done["written"], done["pending"]), ("ok", 0, 0))
            self.assertEqual(self._run_cli(["search", "CLOUD_RECOVERY_APPEND"])[1]["count"], 1)

    def _snapshot_tree(self, directory: Path) -> list[tuple[str, str, int, int, str]]:
        if not directory.exists():
            return []
        snap: list[tuple[str, str, int, int, str]] = []
        for p in sorted(directory.rglob("*"), key=lambda x: x.relative_to(directory).as_posix()):
            rel = p.relative_to(directory).as_posix()
            st = p.lstat()
            if p.is_symlink():
                kind = "link"
                digest = ""
            elif p.is_dir():
                kind = "dir"
                digest = ""
            else:
                kind = "file"
                digest = hashlib.sha256(p.read_bytes()).hexdigest()
            snap.append((rel, kind, st.st_size, st.st_mtime_ns, digest))
        return snap

    def _assert_three_tables_consistent(self, index_path: Path) -> int:
        self.assertTrue(index_path.is_file(), f"缺失正式索引: {index_path}")
        for ext in ("-wal", "-shm", "-journal"):
            self.assertFalse(index_path.with_name(index_path.name + ext).exists(), f"残留旁文件: {ext}")
        con = sqlite3.connect(index_path)
        try:
            self.assertEqual(con.execute("PRAGMA integrity_check").fetchone(), ("ok",))
            docs_rows = con.execute(
                "SELECT rowid, path, project, device, client, stamp, revision, body FROM docs ORDER BY path"
            ).fetchall()
            meta_rows = con.execute(
                "SELECT path, logical_key, first_ts, last_ts, user_turns, is_subagent_no_user, turn_stamps "
                "FROM doc_meta ORDER BY path"
            ).fetchall()
            self.assertEqual([r[1] for r in docs_rows], [m[0] for m in meta_rows])
            for drow, mrow in zip(docs_rows, meta_rows):
                _rid, rel_p, proj_id, dev, cli, stmp, rev, body = drow
                history_store._decode_doc_meta_fields(
                    rel_p, proj_id, dev, cli, rev, mrow[1], mrow[4], mrow[5], mrow[6]
                )
                exp_meta = history_store._extract_doc_meta_row(
                    rel_p, proj_id, dev, cli, stmp, 1 if rev == 1 else 0, body
                )
                self.assertEqual(mrow, exp_meta)
            if con.execute("SELECT 1 FROM sqlite_master WHERE name='words'").fetchone():
                words_rows = con.execute("SELECT rowid, body FROM words ORDER BY rowid").fetchall()
                self.assertEqual(
                    sorted((r[0], r[7]) for r in docs_rows),
                    words_rows,
                )
            return len(docs_rows)
        finally:
            con.close()

    def test_fault_01_unchanged_sync_and_stat_only_touch_avoid_full_rebuild(self) -> None:
        """测试 1：无变化同步零写库，云盘文件仅时间戳变动时只刷新签名而不重写 FTS5 或复制全库。"""
        with tempfile.TemporaryDirectory(prefix="test-h1-f01-") as tmp:
            base = Path(tmp).resolve()
            dest, state_dir, fake_home, proj_dir = self._setup_workspace(base, initial_sessions=3)
            env = self._iso_env(base, state_dir, fake_home)
            with mock.patch.dict(os.environ, env, clear=False), mock.patch.object(Path, "home", return_value=fake_home):
                rc0, res0 = self._run_cli(["init", "--dest", str(dest), "--device", "f01box", "--project", f"sol={proj_dir}"])
                self.assertEqual(rc0, 0, res0)
                idx = state_dir / "index.sqlite3"
                st_before = idx.lstat()
                sha_before = hashlib.sha256(idx.read_bytes()).hexdigest()

                # 无变化 sync：数据库字节、大小、mtime 完全不变，不产生任何暂存目录
                rc1, res1 = self._run_cli(["sync"])
                self.assertEqual(rc1, 0, res1)
                self.assertEqual(res1["status"], "ok")
                st_after = idx.lstat()
                self.assertEqual(
                    (st_before.st_size, st_before.st_mtime_ns, sha_before),
                    (st_after.st_size, st_after.st_mtime_ns, hashlib.sha256(idx.read_bytes()).hexdigest()),
                )
                self.assertFalse((state_dir / ".reindex-staging").exists())

                # 仅触碰云盘一份已归档对话（非 README.md）的 mtime：只更新签名与元数据，零 FTS5 words 重写，零整库替换
                md_file = [p for p in (dest / history_store.LIBRARY).rglob("*.md") if p.name != "README.md"][0]
                os.utime(md_file, ns=(md_file.stat().st_atime_ns, md_file.stat().st_mtime_ns + 5_000_000_000))
                replace_targets: list[str] = []
                traced_sql: list[str] = []
                orig_replace = os.replace
                orig_writer = history_store._open_index_writer

                def _spy_replace(src, dst):
                    replace_targets.append(Path(dst).name)
                    return orig_replace(src, dst)

                def _traced_writer(p: Path):
                    c = orig_writer(p)
                    c.set_trace_callback(traced_sql.append)
                    return c

                with (
                    mock.patch("os.replace", side_effect=_spy_replace),
                    mock.patch.object(history_store, "_open_index_writer", side_effect=_traced_writer),
                ):
                    rc2, res2 = self._run_cli(["sync"])
                self.assertEqual(rc2, 0, res2)
                self.assertEqual(res2["status"], "ok")
                self.assertNotIn("index.sqlite3", replace_targets)
                self.assertTrue(any("UPDATE docs SET signature=" in s for s in traced_sql), traced_sql)
                self.assertFalse(
                    any("INSERT INTO words" in s or "DELETE FROM words" in s for s in traced_sql),
                    f"仅文件时间戳变化时严禁重写 FTS5 倒排表: {traced_sql}",
                )
                self._assert_three_tables_consistent(idx)

    def test_fault_02_incremental_update_never_clones_full_database(self) -> None:
        """测试 2：少量新增或追加对话采用 SQLite 原地增量事务，严禁全库复制与 os.replace 整库替换。"""
        with tempfile.TemporaryDirectory(prefix="test-h1-f02-") as tmp:
            base = Path(tmp).resolve()
            dest, state_dir, fake_home, proj_dir = self._setup_workspace(base, initial_sessions=5)
            env = self._iso_env(base, state_dir, fake_home)
            claude_dir = fake_home / ".claude" / "projects" / "p_main"
            with mock.patch.dict(os.environ, env, clear=False), mock.patch.object(Path, "home", return_value=fake_home):
                rc0, res0 = self._run_cli(["init", "--dest", str(dest), "--device", "f02box", "--project", f"sol={proj_dir}"])
                self.assertEqual(rc0, 0, res0)
                idx = state_dir / "index.sqlite3"
                con0 = sqlite3.connect(idx)
                try:
                    rowids_before = dict(con0.execute("SELECT path, rowid FROM docs").fetchall())
                finally:
                    con0.close()

                # 新增 1 条小会话并向既有 sess-000 追加 1 轮发言
                (claude_dir / "sess-new.jsonl").write_text(
                    json.dumps({
                        "type": "user",
                        "timestamp": "2026-12-20T12:00:00Z",
                        "cwd": str(proj_dir),
                        "sessionId": "sess-new",
                        "message": {"role": "user", "content": "增量新增有限体积通量分裂关键字 INC_NEW_TOKEN_02"},
                    }) + "\n",
                    encoding="utf-8",
                )
                with (claude_dir / "sess-000.jsonl").open("a", encoding="utf-8") as fp:
                    fp.write(
                        json.dumps({
                            "type": "user",
                            "timestamp": "2026-12-20T12:05:00Z",
                            "cwd": str(proj_dir),
                            "sessionId": "sess-000",
                            "message": {"role": "user", "content": "既有会话追加轮次关键字 INC_APPEND_TOKEN_02"},
                        }) + "\n"
                    )

                replace_targets: list[str] = []
                orig_replace = os.replace

                def _spy_replace(src, dst):
                    replace_targets.append(Path(dst).name)
                    return orig_replace(src, dst)

                real_connect = sqlite3.connect
                backup_called = 0

                class _SpyBackupConn(sqlite3.Connection):
                    def backup(self, *args, **kwargs):
                        nonlocal backup_called
                        backup_called += 1
                        return super().backup(*args, **kwargs)

                def _spy_connect(*args, **kwargs):
                    custom_factory = kwargs.get("factory")
                    if custom_factory is not None and issubclass(custom_factory, sqlite3.Connection):
                        class _SubSpy(custom_factory):
                            def backup(self, *b_args, **b_kw):
                                nonlocal backup_called
                                backup_called += 1
                                return super().backup(*b_args, **b_kw)
                        kwargs["factory"] = _SubSpy
                    else:
                        kwargs["factory"] = _SpyBackupConn
                    return real_connect(*args, **kwargs)

                with (
                    mock.patch("os.replace", side_effect=_spy_replace),
                    mock.patch("sqlite3.connect", side_effect=_spy_connect),
                ):
                    rc_inc, res_inc = self._run_cli(["sync"])

                self.assertEqual(rc_inc, 0, res_inc)
                self.assertEqual(res_inc["status"], "ok", res_inc)
                self.assertEqual(backup_called, 0, "增量同步禁止调用 sqlite3 backup 全库复制")
                self.assertNotIn("index.sqlite3", replace_targets, "增量同步禁止以新库副本 os.replace 替换正式库")
                self.assertFalse((state_dir / ".reindex-staging").exists())
                self.assertEqual(self._assert_three_tables_consistent(idx), 6)

                # 既有文档更新后 rowid 保持稳定
                con1 = sqlite3.connect(idx)
                try:
                    rowids_after = dict(con1.execute("SELECT path, rowid FROM docs").fetchall())
                finally:
                    con1.close()
                for p_old, rid_old in rowids_before.items():
                    self.assertEqual(rowids_after[p_old], rid_old)

                for tok in ("INC_NEW_TOKEN_02", "INC_APPEND_TOKEN_02"):
                    rc_s, res_s = self._run_cli(["search", tok])
                    self.assertEqual(rc_s, 0, res_s)
                    self.assertEqual(res_s["count"], 1, res_s)

    def test_fault_03_bulk_backfill_and_forced_reindex_single_managed_staging(self) -> None:
        """测试 3：大量数据回填与显式 reindex 使用唯一受管暂存目录并在发布后彻底回收。"""
        with tempfile.TemporaryDirectory(prefix="test-h1-f03-") as tmp:
            base = Path(tmp).resolve()
            dest, state_dir, fake_home, proj_dir = self._setup_workspace(base, initial_sessions=24)
            env = self._iso_env(base, state_dir, fake_home)
            with mock.patch.dict(os.environ, env, clear=False), mock.patch.object(Path, "home", return_value=fake_home):
                rc_init, res_init = self._run_cli(["init", "--dest", str(dest), "--device", "f03box", "--project", f"sol={proj_dir}"])
                self.assertEqual(rc_init, 0, res_init)
                self.assertEqual(res_init["written"], 24)
                idx = state_dir / "index.sqlite3"
                self.assertEqual(self._assert_three_tables_consistent(idx), 24)

                idx_steady_bytes = idx.stat().st_size
                peak_state_bytes = 0
                orig_update = history_store._update_database

                def _sample_peak_update(*a, **kw):
                    nonlocal peak_state_bytes
                    res_u = orig_update(*a, **kw)
                    cur_total = sum(p.lstat().st_size for p in state_dir.rglob("*") if p.is_file())
                    peak_state_bytes = max(peak_state_bytes, cur_total)
                    return res_u

                with mock.patch.object(history_store, "_update_database", side_effect=_sample_peak_update):
                    rc_bf, res_bf = self._run_cli(["backfill"])
                    self.assertEqual(rc_bf, 0, res_bf)
                    self.assertEqual(res_bf["status"], "ok", res_bf)

                    rc_ri, res_ri = self._run_cli(["reindex"])
                    self.assertEqual(rc_ri, 0, res_ri)
                    self.assertEqual(res_ri["status"], "ok", res_ri)
                    self.assertEqual(res_ri["indexed"], 24)
                self.assertGreater(peak_state_bytes, idx_steady_bytes)
                self.assertLessEqual(peak_state_bytes, idx_steady_bytes * 3 + 2 * 1024 * 1024)

                # 状态目录中不存在任何 tmp* 随机目录，且受管 .reindex-staging 发布后已清理
                leftovers = [p.name for p in state_dir.iterdir() if p.name.startswith("tmp") or p.name == ".reindex-staging"]
                self.assertEqual(leftovers, [])
                self._assert_three_tables_consistent(idx)

    def test_fault_04_exception_injection_across_transaction_and_staging_phases(self) -> None:
        """测试 4：在暂存建库、三表写入、提交前与原子替换阶段注入异常，验证完整回滚与三表一致性。"""
        with tempfile.TemporaryDirectory(prefix="test-h1-f04-") as tmp:
            base = Path(tmp).resolve()
            dest, state_dir, fake_home, proj_dir = self._setup_workspace(base, initial_sessions=3)
            env = self._iso_env(base, state_dir, fake_home)
            claude_dir = fake_home / ".claude" / "projects" / "p_main"
            with mock.patch.dict(os.environ, env, clear=False), mock.patch.object(Path, "home", return_value=fake_home):
                rc0, res0 = self._run_cli(["init", "--dest", str(dest), "--device", "f04box", "--project", f"sol={proj_dir}"])
                self.assertEqual(rc0, 0, res0)
                idx = state_dir / "index.sqlite3"
                sha_initial = hashlib.sha256(idx.read_bytes()).hexdigest()

                # 新增会话触发增量索引事务，在提取 doc_meta 后或写入 FTS5 前注入数据库错误
                (claude_dir / "sess-inj.jsonl").write_text(
                    json.dumps({
                        "type": "user",
                        "timestamp": "2026-12-20T14:00:00Z",
                        "cwd": str(proj_dir),
                        "sessionId": "sess-inj",
                        "message": {"role": "user", "content": "异常注入事务回滚测试 FAULT04_ROLLBACK_TOK"},
                    }) + "\n",
                    encoding="utf-8",
                )
                orig_extract = history_store._extract_doc_meta_row
                calls = 0

                def _boom_on_meta(*args, **kwargs):
                    nonlocal calls
                    calls += 1
                    if calls == 1:
                        raise sqlite3.OperationalError("simulated mid-transaction disk I/O error")
                    return orig_extract(*args, **kwargs)

                with mock.patch.object(history_store, "_extract_doc_meta_row", side_effect=_boom_on_meta):
                    rc_fail, res_fail = self._run_cli(["sync"])
                self.assertEqual(rc_fail, 0, res_fail)
                self.assertEqual(res_fail["status"], "partial", res_fail)
                # 云盘已交付（written == 1），但本机索引完整回滚至原 3 条记录且无残缺表状态
                self.assertEqual(res_fail["written"], 1)
                self.assertEqual(self._assert_three_tables_consistent(idx), 3)
                self.assertEqual(hashlib.sha256(idx.read_bytes()).hexdigest(), sha_initial)

                # 归档相对路径包含会话摘要。通过已写入 docs 的正文核实中断位置。
                orig_writer = history_store._open_index_writer
                interrupted = []

                def _meta_abort_writer(p: Path):
                    c = orig_writer(p)
                    c.create_function("record_abort", 1, interrupted.append)
                    c.execute(
                        "CREATE TEMP TRIGGER _abort_on_meta_write BEFORE INSERT ON doc_meta "
                        "WHEN EXISTS (SELECT 1 FROM docs WHERE path=NEW.path AND instr(body,'FAULT04_ROLLBACK_TOK')>0) "
                        "BEGIN SELECT record_abort('doc_meta'); SELECT RAISE(ABORT, 'mid_three_table_write_abort'); END"
                    )
                    return c

                with mock.patch.object(history_store, "_open_index_writer", side_effect=_meta_abort_writer):
                    rc_mid, res_mid = self._run_cli(["sync"])
                self.assertEqual(interrupted, ["doc_meta"])
                self.assertEqual(rc_mid, 0, res_mid)
                self.assertEqual(res_mid["status"], "partial", res_mid)
                self.assertEqual(self._assert_three_tables_consistent(idx), 3)

                for phase in ("words", "COMMIT"):
                    with self.subTest(phase=phase):
                        denied = []

                        def _writer_with_denial(p):
                            conn = orig_writer(p)

                            def deny(action, arg, *_):
                                if (phase == "words" and action == sqlite3.SQLITE_INSERT and arg == phase) or (
                                    phase == "COMMIT" and action == sqlite3.SQLITE_TRANSACTION and arg == phase
                                ):
                                    denied.append(arg)
                                    return sqlite3.SQLITE_DENY
                                return sqlite3.SQLITE_OK

                            conn.set_authorizer(deny)
                            return conn

                        with mock.patch.object(history_store, "_open_index_writer", side_effect=_writer_with_denial):
                            rc_denied, res_denied = self._run_cli(["sync"])
                        self.assertEqual(denied, [phase])
                        self.assertEqual((rc_denied, res_denied["status"]), (0, "partial"))
                        self.assertFalse(res_denied["index"]["current"])
                        self.assertEqual(self._assert_three_tables_consistent(idx), 3)
                        self.assertEqual(hashlib.sha256(idx.read_bytes()).hexdigest(), sha_initial)

                # 在原子替换之前拒绝发布。随后的正常同步应补齐第 4 条。
                orig_replace = os.replace

                def _fail_index_replace(src, dst):
                    if Path(dst).name == "index.sqlite3":
                        raise OSError(errno.EIO, "simulated replace failure")
                    return orig_replace(src, dst)

                with mock.patch("os.replace", side_effect=_fail_index_replace):
                    rc_ri_err, res_ri_err = self._run_cli(["reindex"])
                self.assertIn(rc_ri_err, (1, 2), res_ri_err)
                self.assertEqual(self._assert_three_tables_consistent(idx), 3)

                rc_ok, res_ok = self._run_cli(["sync"])
                self.assertEqual(rc_ok, 0, res_ok)
                self.assertEqual(res_ok["status"], "ok", res_ok)
                self.assertEqual(self._assert_three_tables_consistent(idx), 4)

    def test_fault_05_06_07_08_subprocess_forced_kills_bounded_staging_and_hot_journal_recovery(self) -> None:
        """测试 5、6、7、8：独立子进程多轮强制终止（SIGKILL/TerminateProcess）验证暂存数 <=1、热日志先恢复后读取及正式库完整性。"""
        with tempfile.TemporaryDirectory(prefix="test-h1-f05-08-") as tmp:
            base = Path(tmp).resolve()
            dest, state_dir, fake_home, proj_dir = self._setup_workspace(base, initial_sessions=6)
            env = self._iso_env(base, state_dir, fake_home)
            with mock.patch.dict(os.environ, env, clear=False), mock.patch.object(Path, "home", return_value=fake_home):
                rc0, res0 = self._run_cli(["init", "--dest", str(dest), "--device", "f05box", "--project", f"sol={proj_dir}"])
                self.assertEqual(rc0, 0, res0)
                idx = state_dir / "index.sqlite3"
                self.assertEqual(self._assert_three_tables_consistent(idx), 6)

            # A. 连续 5 轮在强制重建写库中途以独立子进程强制终止（无法执行任何 finally / atexit）
            ready_flag = base / "worker_ready.flag"
            worker_script = base / "kill_reindex_worker.py"
            worker_script.write_text(
                "\n".join([
                    "import os, sqlite3, sys, time",
                    "from pathlib import Path",
                    f"sys.path.insert(0, {str(REPO_ROOT)!r})",
                    "from runtime.history import cae_history, history_store",
                    f"ready = Path({str(ready_flag)!r})",
                    "orig_update = history_store._update_database",
                    "def _hooked_update(con, *args, **kwargs):",
                    "    if not kwargs.get('probe'):",
                    "        con.execute('CREATE TABLE IF NOT EXISTS _crash_pad(x BLOB)')",
                    "        con.execute('INSERT INTO _crash_pad VALUES (zeroblob(65536))')",
                    "        ready.write_text('ready', encoding='utf-8')",
                    "        time.sleep(30)",
                    "    return orig_update(con, *args, **kwargs)",
                    "history_store._update_database = _hooked_update",
                    "cae_history.main(['reindex'])",
                ]) + "\n",
                encoding="utf-8",
            )
            for round_idx in range(5):
                if ready_flag.exists():
                    ready_flag.unlink()
                proc = subprocess.Popen(
                    [sys.executable, "-B", "-X", "utf8", str(worker_script)],
                    env={**os.environ, **env},
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                try:
                    deadline = os.times().elapsed if hasattr(os.times(), "elapsed") else 0.0
                    waited = 0.0
                    while not ready_flag.exists() and proc.poll() is None and waited < 15.0:
                        import time as _t
                        _t.sleep(0.05)
                        waited += 0.05
                    self.assertTrue(ready_flag.exists(), f"第 {round_idx} 轮子进程未进入建库检查点")
                    proc.kill()
                    proc.wait(timeout=10)
                finally:
                    if proc.poll() is None:
                        proc.kill()
                        proc.wait(timeout=5)

                # 验证废弃临时数据库目录绝不随异常退出次数线性累加（始终 <= 1 且无随机 tmp* 目录）
                random_tmps = [p.name for p in state_dir.iterdir() if p.is_dir() and p.name.startswith("tmp")]
                managed_staging = [p.name for p in state_dir.iterdir() if p.is_dir() and p.name == ".reindex-staging"]
                self.assertEqual(random_tmps, [], f"第 {round_idx} 轮产生无界随机临时目录: {random_tmps}")
                self.assertLessEqual(len(managed_staging), 1)

            # B. 独立子进程在正式库原地事务中刷出脏页并留下真实非空热回滚日志后被 proc.kill() 终止
            hot_ready = base / "hot_journal_ready.flag"
            hot_worker = base / "hot_journal_worker.py"
            hot_worker.write_text(
                "\n".join([
                    "import sqlite3, time",
                    "from pathlib import Path",
                    f"idx = Path({str(idx)!r})",
                    f"flag = Path({str(hot_ready)!r})",
                    "con = sqlite3.connect(idx, isolation_level=None)",
                    "con.execute('PRAGMA journal_mode=DELETE')",
                    "con.execute('PRAGMA synchronous=FULL')",
                    "con.execute('PRAGMA cache_size=4')",
                    "con.execute('PRAGMA cache_spill=ON')",
                    "con.execute('BEGIN IMMEDIATE')",
                    "for i in range(40):",
                    "    con.execute('INSERT INTO docs VALUES(?,?,?,?,?,?,?,?,?)', (",
                    "        f'独立对话/f05box/win/codex/2026-12/uncommitted_{i}.md', 'unassigned', 'f05box', 'codex',",
                    "        '2026-12-20T15:00:00Z', 0, 'sig', 'f05box-win', 'UNCOMMITTED_DIRTY_PAGE_' + ('X' * 8192)))",
                    "flag.write_text('hot', encoding='utf-8')",
                    "time.sleep(30)",
                ]) + "\n",
                encoding="utf-8",
            )
            hproc = subprocess.Popen(
                [sys.executable, "-B", "-X", "utf8", str(hot_worker)],
                env={**os.environ, **env},
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            try:
                import time as _t
                waited = 0.0
                while not hot_ready.exists() and hproc.poll() is None and waited < 15.0:
                    _t.sleep(0.05)
                    waited += 0.05
                self.assertTrue(hot_ready.exists(), "热日志子进程未到达刷脏页检查点")
                hproc.kill()
                hproc.wait(timeout=10)
            finally:
                if hproc.poll() is None:
                    hproc.kill()
                    hproc.wait(timeout=5)

            journal_path = state_dir / "index.sqlite3-journal"
            self.assertTrue(journal_path.is_file() and journal_path.stat().st_size > 0, "须产生真实非空热回滚日志")

            # 移除本机 manifest 检查点，迫使下次 sync 在 _can_publish 中访问正式索引（验证恢复先于任何 immutable 读取）
            for mf in state_dir.glob("manifest-*.json"):
                mf.unlink()

            with mock.patch.dict(os.environ, env, clear=False), mock.patch.object(Path, "home", return_value=fake_home):
                # 恢复前只读 since 与 search 必须失败闭合为 index_unreadable 且零写入（不删除热日志、不读脏页）
                snap_hot = self._snapshot_tree(state_dir)
                rc_since_hot, res_since_hot = self._run_cli(["since", "--after", "2026-12-19"])
                self.assertEqual(rc_since_hot, 1, res_since_hot)
                self.assertEqual(res_since_hot["status"], "index_unreadable")
                rc_srch_hot, res_srch_hot = self._run_cli(["search", "UNCOMMITTED_DIRTY_PAGE_"])
                self.assertEqual(rc_srch_hot, 1, res_srch_hot)
                self.assertEqual(res_srch_hot["status"], "index_unreadable")
                self.assertEqual(snap_hot, self._snapshot_tree(state_dir))

                # 下一次正常 sync 自动回滚热日志、回收 .reindex-staging 并完整恢复原有 6 条已提交记录
                (fake_home / ".claude" / "projects" / "p_main" / "sess-after-crash.jsonl").write_text(
                    json.dumps({
                        "type": "user",
                        "timestamp": "2026-12-20T16:00:00Z",
                        "cwd": str(proj_dir),
                        "sessionId": "sess-after-crash",
                        "message": {"role": "user", "content": "崩溃后恢复新增记录 RECOVERED_OK_TOK"},
                    }) + "\n",
                    encoding="utf-8",
                )
                rc_rec, res_rec = self._run_cli(["sync"])
                self.assertEqual(rc_rec, 0, res_rec)
                self.assertEqual(res_rec["status"], "ok", res_rec)
                self.assertFalse(journal_path.exists())
                self.assertFalse((state_dir / ".reindex-staging").exists())
                self.assertEqual(self._assert_three_tables_consistent(idx), 7)

                rc_dirty, res_dirty = self._run_cli(["search", "UNCOMMITTED_DIRTY_PAGE_"])
                self.assertEqual(rc_dirty, 0, res_dirty)
                self.assertEqual(res_dirty["count"], 0)
                rc_clean, res_clean = self._run_cli(["search", "RECOVERED_OK_TOK"])
                self.assertEqual(rc_clean, 0, res_clean)
                self.assertEqual(res_clean["count"], 1)

    def test_fault_09_concurrent_readers_writers_and_on_stop_coordination(self) -> None:
        """测试 9：并发 since、search、sync、on-stop 与 reindex 的快照生命周期协调与锁忙识别。"""
        with tempfile.TemporaryDirectory(prefix="test-h1-f09-") as tmp:
            base = Path(tmp).resolve()
            dest, state_dir, fake_home, proj_dir = self._setup_workspace(base, initial_sessions=4)
            env = self._iso_env(base, state_dir, fake_home)
            with mock.patch.dict(os.environ, env, clear=False), mock.patch.object(Path, "home", return_value=fake_home):
                rc0, res0 = self._run_cli(["init", "--dest", str(dest), "--device", "f09box", "--project", f"sol={proj_dir}"])
                self.assertEqual(rc0, 0, res0)
                idx = state_dir / "index.sqlite3"

                # 1. 当 on-stop 持有 history.lock 时，已有索引的 search 与 since 均不争抢 history.lock，正常只读返回
                with core.advisory_file_lock(state_dir / "history.lock", timeout_sec=1.0, dir_mode=0o700):
                    rc_s, res_s = self._run_cli(["search", "INIT_TOK_001"])
                    self.assertEqual(rc_s, 0, res_s)
                    self.assertEqual(res_s["count"], 1)
                    rc_sn, res_sn = self._run_cli(["since", "--after", "2026-12-19", "--project", "sol"])
                    self.assertEqual(rc_sn, 0, res_sn)
                    self.assertEqual(res_sn["count"], 4)

                # 2. 当不可变只读连接（_open_readonly）尚处于打开生命周期时，原地写入排他锁必须感知到活动读者并拒绝原地覆写
                ro_conn = history_store._open_readonly(idx, busy_timeout_ms=200)
                try:
                    with self.assertRaises(sqlite3.OperationalError) as cm_busy:
                        with history_store._exclusive_index_lock(idx, timeout_ms=100):
                            pass
                    self.assertEqual(history_store._classify_sqlite_error(cm_busy.exception), "index_busy")
                finally:
                    ro_conn.close()

                # 3. 当写入方持有正式库排他锁期间，并发 since 与 search 快速返回 index_busy（退出码 1）且零写入
                with history_store._exclusive_index_lock(idx, timeout_ms=500):
                    with mock.patch.object(history_store, "READONLY_LOCK_TIMEOUT_MS", 80):
                        rc_sb, res_sb = self._run_cli(["since", "--after", "2026-12-19"])
                        self.assertEqual(rc_sb, 1, res_sb)
                        self.assertEqual(res_sb["status"], "index_busy")
                        rc_q, res_q = self._run_cli(["search", "INIT_TOK_001"])
                        self.assertEqual(rc_q, 1, res_q)
                        self.assertEqual(res_q["status"], "index_busy")

                # 4. [P0-03] _open_readonly 在获取共享读锁后发生 KeyboardInterrupt（BaseException）时严禁泄漏 fd 或共享锁
                orig_verify = history_store._verify_clean_readonly_sqlite
                verify_calls = 0

                def _interrupt_on_second_verify(p: Path):
                    nonlocal verify_calls
                    verify_calls += 1
                    if verify_calls == 2:
                        raise KeyboardInterrupt("simulated ctrl-c during readonly open")
                    return orig_verify(p)

                with mock.patch.object(history_store, "_verify_clean_readonly_sqlite", side_effect=_interrupt_on_second_verify):
                    with self.assertRaises(KeyboardInterrupt):
                        history_store._open_readonly(idx, busy_timeout_ms=200)
                # 若共享锁被正确释放，排他写锁立即可获取而不超时
                with history_store._exclusive_index_lock(idx, timeout_ms=150):
                    pass

                # 5. 多线程真实并发运行 search、since 与 on-stop：无死锁、无未捕获异常、三表保持一致
                import threading as _th

                conc_errors: list[BaseException] = []

                def _reader_loop():
                    try:
                        for _ in range(4):
                            c_r = history_store._open_readonly(idx, busy_timeout_ms=500)
                            try:
                                cnt = c_r.execute("SELECT COUNT(*) FROM docs").fetchone()[0]
                                self.assertGreaterEqual(cnt, 4)
                            finally:
                                c_r.close()
                    except BaseException as exc_r:
                        conc_errors.append(exc_r)

                stop_tp = fake_home / ".codex" / "sessions" / "rollout-2026-12-20-conc.jsonl"
                stop_tp.parent.mkdir(parents=True, exist_ok=True)
                stop_tp.write_text(
                    json.dumps({
                        "timestamp": "2026-12-20T16:30:00Z",
                        "type": "event_msg",
                        "payload": {"type": "user_message", "message": "并发 on-stop 验证"},
                    }) + "\n",
                    encoding="utf-8",
                )

                def _stop_worker():
                    try:
                        history_core.on_stop(stop_tp, proj_dir, "codex", "conc-sid-09", cae_history.decompress_zstd_lines)
                    except BaseException as exc_s:
                        conc_errors.append(exc_s)

                threads = [_th.Thread(target=_reader_loop), _th.Thread(target=_reader_loop), _th.Thread(target=_stop_worker)]
                for t in threads:
                    t.start()
                for t in threads:
                    t.join(timeout=10.0)
                self.assertEqual(conc_errors, [])
                self._assert_three_tables_consistent(idx)

    def test_fault_10_legacy_orphans_preserved_and_unsafe_staging_links_rejected(self) -> None:
        """测试 10：旧版 tmp* 无归属残留只读报告并保留；受管暂存区遇未授权文件、链接或硬链接严禁误删或另建随机目录。"""
        with tempfile.TemporaryDirectory(prefix="test-h1-f10-") as tmp:
            base = Path(tmp).resolve()
            dest, state_dir, fake_home, proj_dir = self._setup_workspace(base, initial_sessions=2)
            env = self._iso_env(base, state_dir, fake_home)
            outside_sentinel = base / "outside_sentinel.txt"
            outside_sentinel.write_text("DO_NOT_DELETE_EXTERNAL_DATA", encoding="utf-8")

            with mock.patch.dict(os.environ, env, clear=False), mock.patch.object(Path, "home", return_value=fake_home):
                rc0, res0 = self._run_cli(["init", "--dest", str(dest), "--device", "f10box", "--project", f"sol={proj_dir}"])
                self.assertEqual(rc0, 0, res0)

                # 1. 构造旧版遗留的 tmpxxxxxxxx 目录与未知用户文件：status 报告数量与字节，sync 绝不盲删它们
                leg1 = state_dir / "tmp12ab34cd"
                leg2 = state_dir / "tmp99ef88aa"
                user_tmp = state_dir / "tmp_user_notes"
                for d in (leg1, leg2, user_tmp):
                    d.mkdir()
                (leg1 / "index.sqlite3").write_bytes(b"SQLite format 3\x00" + b"\x00" * 400)
                (leg1 / "index.sqlite3-journal").write_bytes(b"\xd9\xd5\x05\xf9" + b"\x00" * 100)
                (leg2 / "index.sqlite3").write_bytes(b"\x00" * 256)
                (user_tmp / "keep.md").write_text("user private notes", encoding="utf-8")
                leg_unreadable = state_dir / "index-unreadable-deadbeef0011223344556677.sqlite3"
                leg_unreadable.write_bytes(b"corrupt-old")

                rc_st, res_st = self._run_cli(["status"])
                self.assertEqual(rc_st, 0, res_st)
                self.assertEqual(res_st.get("warnings", {}).get("legacy_orphan_temp_dirs"), 2, res_st)
                self.assertEqual(res_st.get("warnings", {}).get("legacy_unreadable_indexes"), 1, res_st)
                self.assertGreaterEqual(res_st.get("storage", {}).get("legacy_temp_bytes", 0), 756)

                rc_sy, res_sy = self._run_cli(["sync"])
                self.assertEqual(rc_sy, 0, res_sy)
                self.assertTrue((leg1 / "index.sqlite3").is_file())
                self.assertTrue((leg2 / "index.sqlite3").is_file())
                self.assertTrue((user_tmp / "keep.md").is_file())
                self.assertTrue(leg_unreadable.is_file())

                # 2. 在 .reindex-staging 中放入缺少合法 owner.json 的未知文件：拒绝清理、不另建第二个暂存目录、报告 unsafe_staging
                staging = state_dir / ".reindex-staging"
                staging.mkdir(exist_ok=True)
                unknown_member = staging / "unknown_precious.dat"
                unknown_member.write_text("keep-me", encoding="utf-8")
                rc_ri_bad, res_ri_bad = self._run_cli(["reindex"])
                self.assertIn(rc_ri_bad, (0, 1, 2), res_ri_bad)
                self.assertNotEqual(res_ri_bad.get("status"), "ok", res_ri_bad)
                self.assertTrue(unknown_member.is_file())
                unknown_member.unlink()
                staging.rmdir()

                # 3. 含完全合法 owner.json 的 .reindex-staging 中分别注入未知成员、硬链接与符号链接：均报 unsafe_staging 且不误删外部数据
                cfg_now = history_core._config(state_dir)
                valid_owner_payload = {
                    "schema": 1,
                    "purpose": "cae-history-reindex",
                    "state_id": history_store._state_owner_digest(state_dir),
                    "library": cfg_now["library"],
                    "operation_id": "deadbeef01020304",
                    "created_at": history_store.now(),
                }
                staging.mkdir(exist_ok=True)
                (staging / "owner.json").write_text(json.dumps(valid_owner_payload), encoding="utf-8")
                unauth_in_owned = staging / "precious_extra.txt"
                unauth_in_owned.write_text("must-survive", encoding="utf-8")
                rc_uo, res_uo = self._run_cli(["reindex"])
                self.assertEqual(rc_uo, 2, res_uo)
                self.assertIn("unsafe_staging", str(res_uo), res_uo)
                self.assertTrue(unauth_in_owned.is_file())
                unauth_in_owned.unlink()

                # 硬链接注入（含合法 owner.json；受限沙盒禁止 os.link 时回退模拟 st_nlink==2 校验）
                try:
                    os.link(outside_sentinel, staging / "index.sqlite3")
                except PermissionError:
                    (staging / "index.sqlite3").write_text("DO_NOT_DELETE_EXTERNAL_DATA", encoding="utf-8")
                    real_lstat = Path.lstat

                    class _HlStatProxy:
                        def __init__(self, real_st: os.stat_result) -> None:
                            self._real = real_st
                            self.st_nlink = 2

                        def __getattr__(self, name: str):
                            return getattr(self._real, name)

                    def _sandbox_hl_lstat(p_self: Path):
                        st = real_lstat(p_self)
                        if p_self.name == "index.sqlite3" and ".reindex-staging" in p_self.parts:
                            return _HlStatProxy(st)
                        return st

                    with mock.patch.object(Path, "lstat", _sandbox_hl_lstat):
                        rc_hl, res_hl = self._run_cli(["reindex"])
                    self.assertEqual(rc_hl, 2, res_hl)
                    self.assertIn("unsafe_staging", str(res_hl), res_hl)
                else:
                    rc_hl, res_hl = self._run_cli(["reindex"])
                    self.assertEqual(rc_hl, 2, res_hl)
                    self.assertIn("unsafe_staging", str(res_hl), res_hl)
                self.assertEqual(outside_sentinel.read_text(encoding="utf-8"), "DO_NOT_DELETE_EXTERNAL_DATA")
                (staging / "index.sqlite3").unlink()

                # 符号链接注入（若当前平台权限允许创建软链）
                try:
                    os.symlink(outside_sentinel, staging / "index.sqlite3")
                except OSError:
                    pass
                else:
                    rc_sl, res_sl = self._run_cli(["reindex"])
                    self.assertEqual(rc_sl, 2, res_sl)
                    self.assertIn("unsafe_staging", str(res_sl), res_sl)
                    self.assertEqual(outside_sentinel.read_text(encoding="utf-8"), "DO_NOT_DELETE_EXTERNAL_DATA")
                    (staging / "index.sqlite3").unlink()
                (staging / "owner.json").unlink()
                staging.rmdir()

                # 4. [P0-01] 外部 SQLite 快照工作目录 .ext-sqlite-snap 存在未经归属核验的文件或与源数据库重叠时，严禁递归删除
                snap_ws = state_dir / ".ext-sqlite-snap"
                snap_ws.mkdir()
                unauth_snap_file = snap_ws / "foreign_note.txt"
                unauth_snap_file.write_text("preserve-foreign-file", encoding="utf-8")
                ext_db = base / "sample_ext.sqlite"
                c_ext = sqlite3.connect(ext_db)
                c_ext.execute("CREATE TABLE t(x INT)")
                c_ext.commit()
                c_ext.close()
                with self.assertRaises(ValueError):
                    with core.readonly_sqlite_snapshot(ext_db, workspace_dir=snap_ws):
                        pass
                self.assertTrue(unauth_snap_file.is_file(), "严禁递归删除无归属凭据的快照工作目录内容")
                with self.assertRaises(ValueError):
                    with core.readonly_sqlite_snapshot(ext_db, workspace_dir=base):
                        pass
                self.assertTrue(ext_db.is_file(), "快照工作目录与源库重叠时严禁误删源库")
                unauth_snap_file.unlink()
                snap_ws.rmdir()

    def test_fault_11_disk_space_exhaustion_sqlite_full_and_replace_failure(self) -> None:
        """测试 11：磁盘空间预算不足、创建 FTS5 或事务中途 SQLITE_FULL 以及替换受阻时的回滚与旧库保护。"""
        with tempfile.TemporaryDirectory(prefix="test-h1-f11-") as tmp:
            base = Path(tmp).resolve()
            dest, state_dir, fake_home, proj_dir = self._setup_workspace(base, initial_sessions=3)
            env = self._iso_env(base, state_dir, fake_home)
            claude_dir = fake_home / ".claude" / "projects" / "p_main"
            with mock.patch.dict(os.environ, env, clear=False), mock.patch.object(Path, "home", return_value=fake_home):
                rc0, res0 = self._run_cli(["init", "--dest", str(dest), "--device", "f11box", "--project", f"sol={proj_dir}"])
                self.assertEqual(rc0, 0, res0)
                idx = state_dir / "index.sqlite3"
                sha0 = hashlib.sha256(idx.read_bytes()).hexdigest()

                # 分别复现普通表和虚拟表的空间不足。只在开始创建 FTS5 时冻结页数，避开各版本的布局差异。
                early = sqlite3.connect(":memory:")
                try:
                    early.execute("PRAGMA page_size=512")
                    early.execute("PRAGMA max_page_count=4")
                    with self.assertRaises(sqlite3.OperationalError) as cm_early:
                        history_store._new_database(early)
                    self.assertEqual(cm_early.exception.sqlite_errorcode, sqlite3.SQLITE_FULL)
                finally:
                    early.close()

                fts_attempts = []

                class _FTSLimitedConnection(sqlite3.Connection):
                    def execute(self, sql, *args):
                        if sql.startswith("CREATE VIRTUAL TABLE words"):
                            limit = super().execute("PRAGMA page_count").fetchone()[0]
                            fts_attempts.append(super().execute(f"PRAGMA max_page_count={limit}").fetchone()[0])
                        return super().execute(sql, *args)

                mem_con = sqlite3.connect(":memory:", factory=_FTSLimitedConnection)
                try:
                    mem_con.execute("PRAGMA page_size=512")
                    with self.assertRaises(sqlite3.OperationalError) as cm_fts_full:
                        history_store._new_database(mem_con)
                    self.assertEqual(len(fts_attempts), 1)
                    self.assertEqual(cm_fts_full.exception.sqlite_errorcode, sqlite3.SQLITE_FULL)
                    self.assertIn("full", str(cm_fts_full.exception).lower())
                    tables_built = {
                        r[0] for r in mem_con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
                    }
                    self.assertEqual(tables_built, {"docs", "doc_meta"})
                finally:
                    mem_con.close()

                # 2. 本地状态盘剩余空间低于安全余量预算：拒绝开启索引写事务，原有正式库字节不变
                (claude_dir / "sess-lowdisk.jsonl").write_text(
                    json.dumps({
                        "type": "user",
                        "timestamp": "2026-12-20T17:00:00Z",
                        "cwd": str(proj_dir),
                        "sessionId": "sess-lowdisk",
                        "message": {"role": "user", "content": "低空间保护测试 LOWDISK_TOK_11" * 4096},
                    }) + "\n",
                    encoding="utf-8",
                )
                fake_usage = mock.Mock(total=100 * 1024**3, free=120 * 1024**2)
                with mock.patch("shutil.disk_usage", return_value=fake_usage):
                    rc_low, res_low = self._run_cli(["sync"])
                self.assertEqual(rc_low, 0, res_low)
                self.assertEqual(res_low["status"], "partial", res_low)
                self.assertIn("insufficient_disk_space", res_low["issues"], res_low)
                self.assertEqual(hashlib.sha256(idx.read_bytes()).hexdigest(), sha0)

                # 3. 空间恢复但正式库 max_page_count 受限触发真实 SQLITE_FULL：完整回滚事务，正式库仍为原 3 条
                con_cap = sqlite3.connect(idx)
                try:
                    cur_pages = con_cap.execute("PRAGMA page_count").fetchone()[0]
                finally:
                    con_cap.close()
                orig_open_writer = getattr(history_store, "_open_index_writer", None)
                self.assertIsNotNone(orig_open_writer, "须实现受控索引写连接入口 _open_index_writer")

                def _tight_writer(p: Path, **kw):
                    c = orig_open_writer(p, **kw)
                    c.execute(f"PRAGMA max_page_count={cur_pages}")
                    return c

                with (
                    mock.patch.object(history_store, "_open_index_writer", side_effect=_tight_writer),
                    mock.patch.object(history_store, "classify_index_failure", wraps=history_store.classify_index_failure) as classify,
                ):
                    rc_full, res_full = self._run_cli(["sync"])
                self.assertEqual(classify.call_args.args[0].sqlite_errorcode, sqlite3.SQLITE_FULL)
                self.assertEqual(rc_full, 0, res_full)
                self.assertEqual(res_full["status"], "partial", res_full)
                self.assertIn("insufficient_disk_space", res_full["issues"], res_full)
                self.assertEqual(self._assert_three_tables_consistent(idx), 3)

                # 4. [P0-04] 正式库旁若存在意外的 -wal/-shm 旁文件，显式 reindex 必须封闭拒绝并保持主库与旁文件原状，严禁只移走主库
                wal_sidecar = state_dir / "index.sqlite3-wal"
                wal_sidecar.write_bytes(b"unexpected-external-wal-frames")
                sha_before_wal = hashlib.sha256(idx.read_bytes()).hexdigest()
                rc_wal_ri, res_wal_ri = self._run_cli(["reindex"])
                self.assertEqual(rc_wal_ri, 2, res_wal_ri)
                self.assertTrue(idx.is_file())
                self.assertEqual(hashlib.sha256(idx.read_bytes()).hexdigest(), sha_before_wal)
                self.assertTrue(wal_sidecar.is_file())
                wal_sidecar.unlink()

                # 5. [P1-02] 损坏旧库移入隔离槽后，若新库替换与旧库回退同时失败，必须保留 .index-publish.json 供下次启动恢复
                idx.write_bytes(b"corrupt-before-double-replace-fail")
                orig_rep_retry = history_store._replace_with_bounded_retry
                rep_calls = 0

                def _double_fail_replace(src_p: Path, dst_p: Path):
                    nonlocal rep_calls
                    if dst_p.name == "index.sqlite3":
                        rep_calls += 1
                        raise OSError(errno.EACCES, "simulated double replace failure")
                    return orig_rep_retry(src_p, dst_p)

                with mock.patch.object(history_store, "_replace_with_bounded_retry", side_effect=_double_fail_replace):
                    rc_df, res_df = self._run_cli(["reindex"])
                self.assertEqual(rc_df, 2, res_df)
                self.assertEqual(rep_calls, 2)
                self.assertFalse(idx.exists())
                self.assertTrue((state_dir / ".index-publish.json").is_file(), "双重替换失败时严禁提前删除恢复凭据")
                self.assertTrue((state_dir / ".index-quarantine" / "index.sqlite3").is_file())

                # 下一次正常 reindex 自动识别恢复凭据并重建完整 4 条记录
                rc_after_df, res_after_df = self._run_cli(["reindex"])
                self.assertEqual(rc_after_df, 0, res_after_df)
                self.assertFalse((state_dir / ".index-publish.json").exists())
                self.assertEqual(self._assert_three_tables_consistent(idx), 4)

    def test_fault_12_wsl_guest_ample_vs_windows_host_low_or_unknown(self) -> None:
        """测试 12：复现 WSL 来宾剩余 435 GiB 而 Windows 宿主卷不足 0.5 GiB 的真实生产事故比例，严禁硬编码盘符。"""
        with tempfile.TemporaryDirectory(prefix="test-h1-f12-") as tmp:
            base = Path(tmp).resolve()
            dest, state_dir, fake_home, proj_dir = self._setup_workspace(base, initial_sessions=2)
            env = self._iso_env(base, state_dir, fake_home)
            claude_dir = fake_home / ".claude" / "projects" / "p_main"
            with (
                mock.patch.dict(os.environ, env, clear=False),
                mock.patch.object(Path, "home", return_value=fake_home),
                mock.patch.object(cae_history, "_detect_side", return_value="wsl"),
            ):
                initial_mount = base / "initial-volume"
                initial_mount.mkdir()
                with (
                    mock.patch.dict(os.environ, {"UGUARD_HISTORY_HOST_MOUNT": str(initial_mount)}, clear=False),
                    mock.patch.object(history_store, "_read_proc_mountinfo", return_value=(
                        f"88 36 0:51 / {initial_mount.as_posix().replace(' ', r'\040')} rw - drvfs E:\\ rw\n"
                    )),
                ):
                    rc0, res0 = self._run_cli(["init", "--dest", str(dest), "--device", "f12box", "--project", f"sol={proj_dir}"])
                self.assertEqual(rc0, 0, res0)
                self.assertEqual(res0["status"], "ok", res0)
                idx = state_dir / "index.sqlite3"

                (claude_dir / "sess-wsl-incident.jsonl").write_text(
                    json.dumps({
                        "type": "user",
                        "timestamp": "2026-12-20T18:00:00Z",
                        "cwd": str(proj_dir),
                        "sessionId": "sess-wsl-incident",
                        "message": {"role": "user", "content": "WSL 宿主盘耗尽拦截测试 WSL_HOST_LOW_TOK"},
                    }) + "\n",
                    encoding="utf-8",
                )

                def _fake_volume_stats(target_path: str | Path, *, allow_parent_fallback: bool = True) -> tuple[int, int]:
                    s = str(target_path).replace("\\", "/")
                    if s.endswith("/windrives/sysvol"):
                        # 模拟生产事故：952.64 GiB 总容量，仅剩 0.40 GiB
                        return (int(952.64 * 1024**3), int(0.40 * 1024**3))
                    if s.endswith("/windrives/datavol"):
                        # 另一块物理盘剩余 2835 GiB
                        return (int(3726 * 1024**3), int(2835 * 1024**3))
                    # WSL 来宾根文件系统：总计 1007 GiB，仍显示 435 GiB 可用
                    return (int(1007 * 1024**3), int(435 * 1024**3))

                mount_sys_dir = base / "windrives" / "sysvol"
                mount_data_dir = base / "windrives" / "datavol"
                unmounted_guest_dir = base / "windrives" / "unmounted_vol"
                for md in (mount_sys_dir, mount_data_dir, unmounted_guest_dir):
                    md.mkdir(parents=True, exist_ok=True)
                sys_mp = mount_sys_dir.as_posix().replace(" ", r"\040")
                data_mp = mount_data_dir.as_posix()
                data_entry = data_mp.replace(" ", r"\040")
                unmounted_mp = str(unmounted_guest_dir).replace("\\", "/")
                mountinfo_two_drives = "\n".join([
                    "36 25 8:32 / / rw,relatime - ext4 /dev/sdc rw",
                    f"88 36 0:51 / {sys_mp} rw,relatime - 9p drvfs rw,dirsync,aname=drvfs;path=E:\\;uid=1000;gid=1000",
                    f"89 36 0:52 / {data_entry} rw,relatime - drvfs D:\\ rw,uid=1000,gid=1000",
                    "90 36 0:53 / /run/wsl rw,relatime - 9p tools rw,dirsync,aname=tools",
                ]) + "\n"

                with (
                    mock.patch.object(cae_history, "_detect_side", return_value="wsl"),
                    mock.patch.object(history_store, "_read_proc_mountinfo", return_value=mountinfo_two_drives),
                    mock.patch.object(history_store, "_volume_capacity_and_free", side_effect=_fake_volume_stats),
                ):
                    # 1. 未显式固定承载卷时按全部已挂载本地宿主卷取保守下界（0.40 GiB），立即阻断索引大写入
                    rc_blk, res_blk = self._run_cli(["sync"])
                    self.assertEqual(rc_blk, 0, res_blk)
                    self.assertEqual(res_blk["status"], "partial", res_blk)
                    self.assertIn("host_disk_low", res_blk["issues"], res_blk)
                    self.assertEqual(self._assert_three_tables_consistent(idx), 2)

                    # 2. [P0-02] 显式指定了已卸载的空挂载目录（仅位于来宾卷，不在 drvfs mountinfo 中）：严禁回退采用来宾 435 GiB 余量
                    with mock.patch.dict(os.environ, {"UGUARD_HISTORY_HOST_MOUNT": unmounted_mp}, clear=False):
                        rc_stale, res_stale = self._run_cli(["sync"])
                    self.assertEqual(rc_stale, 0, res_stale)
                    self.assertEqual(res_stale["status"], "partial", res_stale)
                    self.assertIn("host_disk_unknown", res_stale["issues"], res_stale)
                    self.assertFalse(res_stale["index"]["current"])
                    self.assertFalse(res_stale["archive"]["confirmed"])
                    self.assertEqual(self._assert_three_tables_consistent(idx), 2)

                    # 3. [P0-02] 多块 DrvFS 卷中有一块 stat 抛出 OSError、另一块充足：定时补扫与强制重建不得跳过失败卷放行
                    def _partial_fail_stats(target_path: str | Path, *, allow_parent_fallback: bool = True) -> tuple[int, int]:
                        s = str(target_path).replace("\\", "/")
                        if s.endswith("/windrives/sysvol"):
                            raise OSError(errno.EIO, "host mount stat failed")
                        return _fake_volume_stats(target_path, allow_parent_fallback=allow_parent_fallback)

                    with mock.patch.object(history_store, "_volume_capacity_and_free", side_effect=_partial_fail_stats):
                        rc_pf, res_pf = self._run_cli(["sync", "--scheduled", "--interval-minutes", "300"])
                    self.assertEqual(rc_pf, 0, res_pf)
                    self.assertEqual(res_pf["status"], "partial", res_pf)
                    self.assertIn("host_disk_unknown", res_pf["issues"], res_pf)

                    # 4. 用户显式确认 VHDX 位于真实已挂载的 datavol（2835 GiB 可用）：正常放行并完成第 3 条索引
                    cfg_disk = json.loads((state_dir / "config.json").read_text(encoding="utf-8"))
                    cfg_disk["wsl_host_mount"] = data_mp
                    (state_dir / "config.json").write_text(json.dumps(cfg_disk), encoding="utf-8")
                    rc_pass, res_pass = self._run_cli(["sync"])
                    self.assertEqual(rc_pass, 0, res_pass)
                    self.assertEqual(res_pass["status"], "ok", res_pass)
                    self.assertEqual(self._assert_three_tables_consistent(idx), 3)

                    # 重复执行 init 登记新课题时不得丢失既有 wsl_host_mount 配置
                    rc_reinit, res_reinit = self._run_cli(["init", "--dest", str(dest), "--device", "f12box", "--project", f"sol={proj_dir}"])
                    self.assertEqual(rc_reinit, 0, res_reinit)
                    self.assertEqual(
                        json.loads((state_dir / "config.json").read_text(encoding="utf-8")).get("wsl_host_mount"),
                        data_mp,
                    )

                # 5. 无任何 DrvFS 挂载（宿主空间未知）：显式断言 host_disk_unknown 阻断定时任务与全量重建
                mountinfo_no_drvfs = "36 25 8:32 / / rw,relatime - ext4 /dev/sdc rw\n"
                cfg_clean = json.loads((state_dir / "config.json").read_text(encoding="utf-8"))
                cfg_clean.pop("wsl_host_mount", None)
                (state_dir / "config.json").write_text(json.dumps(cfg_clean), encoding="utf-8")
                with (
                    mock.patch.object(cae_history, "_detect_side", return_value="wsl"),
                    mock.patch.object(history_store, "_read_proc_mountinfo", return_value=mountinfo_no_drvfs),
                    mock.patch.object(history_store, "_volume_capacity_and_free", side_effect=_fake_volume_stats),
                ):
                    with self.assertRaises(history_store.StorageBudgetError) as cm_unk:
                        history_store.check_storage_budget(
                            state_dir, cfg_clean, side="wsl", required_bytes=4096, is_rebuild=True
                        )
                    self.assertEqual(cm_unk.exception.reason, "host_disk_unknown")
                    # 第三种情形已触发退避；先核实保护，再模拟退避期结束。
                    _, held = self._run_cli(["sync", "--scheduled", "--interval-minutes", "300"])
                    self.assertEqual(held["reason"], "schedule_backoff", held)
                    schedule = state_dir / "scheduler_state.json"
                    state = history_store.read_json(schedule)
                    history_store.save(schedule, {**state, "next_allowed_at": "2000-01-01T00:00:00+00:00"})
                    rc_unk, res_unk = self._run_cli(["sync", "--scheduled", "--interval-minutes", "300"])
                    self.assertEqual(rc_unk, 0, res_unk)
                    self.assertEqual(res_unk["status"], "partial", res_unk)
                    self.assertIn("host_disk_unknown", res_unk["issues"], res_unk)
                    self.assertEqual(self._assert_three_tables_consistent(idx), 3)

    def test_fault_13_wsl_short_session_cooldown_backoff_and_disabled_timer_preservation(self) -> None:
        """测试 13：消除 OnStartupSec=1min 风暴、跨重启持久化冷却与退避，并严格保留用户主动暂停的定时任务状态。"""
        # 1. 新生成的间隔 systemd 定时器严禁包含 OnStartupSec=1min，同时 _timer_timing 仍兼容识别旧版模板并提示升级
        new_timer_bytes = history_schedule._timer({"interval_minutes": 300, "daily": None})
        self.assertNotIn(b"OnStartupSec=1min", new_timer_bytes)
        self.assertEqual(history_schedule._timer_timing(new_timer_bytes), {"interval_minutes": 300, "daily": None})
        legacy_timer_bytes = (
            b"[Unit]\nDescription=Refresh private project history\n[Timer]\n"
            b"OnStartupSec=1min\nOnUnitActiveSec=300min\nAccuracySec=10s\n[Install]\nWantedBy=timers.target\n"
        )
        self.assertEqual(history_schedule._timer_timing(legacy_timer_bytes), {"interval_minutes": 300, "daily": None})

        with tempfile.TemporaryDirectory(prefix="test-h1-f13-") as tmp:
            base = Path(tmp).resolve()
            dest, state_dir, fake_home, proj_dir = self._setup_workspace(base, initial_sessions=2)
            env = self._iso_env(base, state_dir, fake_home)
            with mock.patch.dict(os.environ, env, clear=False), mock.patch.object(Path, "home", return_value=fake_home):
                rc0, res0 = self._run_cli(["init", "--dest", str(dest), "--device", "f13box", "--project", f"sol={proj_dir}"])
                self.assertEqual(rc0, 0, res0)

                # 2. 已明确承载卷的定时入口首次成功后，冷却期内跳过重复唤醒。
                host = fake_home.as_posix().replace(" ", r"\040")
                with (
                    mock.patch.dict(os.environ, {"UGUARD_HISTORY_HOST_MOUNT": str(fake_home)}),
                    mock.patch.object(history_store, "_read_proc_mountinfo", return_value=(
                        f"88 36 0:51 / {host} rw - drvfs E:\\ rw\n"
                    )),
                ):
                    rc_sc1, res_sc1 = self._run_cli(["sync", "--scheduled", "--interval-minutes", "300"])
                self.assertEqual(rc_sc1, 0, res_sc1)
                self.assertEqual(res_sc1["status"], "ok", res_sc1)

                with mock.patch.object(history_core, "_documents", side_effect=AssertionError("冷却期内禁止扫描会话源")):
                    rc_sc2, res_sc2 = self._run_cli(["sync", "--scheduled", "--interval-minutes", "300"])
                self.assertEqual(rc_sc2, 0, res_sc2)
                self.assertEqual(res_sc2["status"], "skipped", res_sc2)
                self.assertEqual(res_sc2["reason"], "schedule_cooldown", res_sc2)

                # 手动 sync 不受定时成功冷却阻断
                rc_manual, res_manual = self._run_cli(["sync"])
                self.assertEqual(rc_manual, 0, res_manual)
                self.assertEqual(res_manual["status"], "ok", res_manual)

                # 模拟上一轮定时补扫运行中被 SIGTERM 强杀（scheduler_state.json 遗留 running=True）：下一轮自动计入中断退避
                sched_file = state_dir / "scheduler_state.json"
                self.assertTrue(sched_file.is_file())
                st_sched = json.loads(sched_file.read_text(encoding="utf-8"))
                st_sched["running"] = True
                st_sched["attempt_id"] = "interrupted-attempt-01"
                st_sched["last_success_at"] = "2026-12-01T00:00:00+00:00"
                st_sched["next_allowed_at"] = None
                sched_file.write_text(json.dumps(st_sched), encoding="utf-8")

                with mock.patch.object(history_core, "_documents", side_effect=AssertionError("中断退避期内禁止重入大扫描")):
                    rc_bo, res_bo = self._run_cli(["sync", "--scheduled", "--interval-minutes", "300"])
                self.assertEqual(rc_bo, 0, res_bo)
                self.assertEqual(res_bo["status"], "skipped", res_bo)
                self.assertEqual(res_bo["reason"], "schedule_backoff", res_bo)
                updated_sched = json.loads(sched_file.read_text(encoding="utf-8"))
                self.assertFalse(updated_sched["running"])
                self.assertGreaterEqual(updated_sched["consecutive_failures"], 1)

                # [P1-11] 超大失败计数指数退避有界（不发生大整数幂运算爆炸）且非法 next_allowed_at 识别为损坏状态跳过
                self.assertEqual(history_core._bounded_backoff_minutes(300, 99_999_999), 1440)
                bad_sched = {**updated_sched, "running": False, "next_allowed_at": "invalid-timestamp"}
                sched_file.write_text(json.dumps(bad_sched), encoding="utf-8")
                rc_corrupt_s, res_corrupt_s = self._run_cli(["sync", "--scheduled", "--interval-minutes", "300"])
                self.assertEqual(rc_corrupt_s, 0, res_corrupt_s)
                self.assertEqual(res_corrupt_s["reason"], "schedule_state_corrupt", res_corrupt_s)

                # 3. Linux systemd 用户已主动停用（disabled）时，普通 schedule install 严禁执行 enable --now
                script_dir = fake_home / ".codex" / "skills" / "cae-history" / "scripts"
                script_dir.mkdir(parents=True, exist_ok=True)
                for mname in history_schedule._HISTORY_SCRIPT_BUNDLE:
                    (script_dir / mname).write_bytes(f"# {mname}\n".encode("utf-8"))
                py_bin = base / "bin" / "python3.14"
                py_bin.parent.mkdir(parents=True, exist_ok=True)
                py_bin.write_bytes(b"stub")
                unit_dir = fake_home / ".config" / "systemd" / "user"
                unit_dir.mkdir(parents=True, exist_ok=True)
                t_name, _ = history_schedule._identity(script_dir / "cae_history.py")
                (unit_dir / f"{t_name}.service").write_bytes(
                    (
                        history_schedule._SERVICE_UNIT_PREFIX
                        + " ".join([
                            history_schedule._unit_arg(str(py_bin)),
                            "-B -X utf8",
                            history_schedule._unit_arg(str(script_dir / "cae_history.py")),
                            "sync",
                        ])
                        + "\n"
                    ).encode("utf-8")
                )
                (unit_dir / f"{t_name}.timer").write_bytes(legacy_timer_bytes)

                sd_calls: list[list[str]] = []

                def _disabled_systemctl(cmd_args: list[str]) -> str:
                    sd_calls.append(list(cmd_args))
                    if len(cmd_args) >= 3 and cmd_args[2] == "is-enabled":
                        raise subprocess.CalledProcessError(1, cmd_args, output=b"disabled\n")
                    return "inactive\n"

                with (
                    mock.patch.object(history_schedule.sys, "executable", str(py_bin)),
                    mock.patch.object(history_schedule, "_invoke", side_effect=_disabled_systemctl),
                ):
                    sd_inst = history_schedule._systemd("install", script_dir / "cae_history.py", False)
                self.assertEqual(sd_inst["state"], "disabled", sd_inst)
                self.assertFalse(any("enable" in c for c in sd_calls), sd_calls)

                # 显式恢复时检查服务动作参数与定时器间隔，单独识别脚本同源但冷却参数失配。
                with (
                    mock.patch.object(history_schedule.sys, "executable", str(py_bin)),
                    mock.patch.object(history_schedule, "_invoke", return_value="active\n") as cmd,
                ):
                    sd_new = history_schedule._systemd(
                        "install", script_dir / "cae_history.py", False, {"interval_minutes": 300, "daily": None}, resume=True
                    )
                    self.assertTrue(sd_new["scheduled_entry"])
                    svc = unit_dir / f"{t_name}.service"
                    service = svc.read_bytes()
                    self.assertIn(b"sync --scheduled --interval-minutes 300", service)
                    self.assertTrue(any("daemon-reload" in a.args[0] for a in cmd.call_args_list))
                    svc.write_bytes(service.replace(b"--interval-minutes 300", b"--interval-minutes 15"))
                    mismatch = history_schedule._systemd("status", script_dir / "cae_history.py", False)
                    self.assertTrue(mismatch["needs_upgrade"])

                # 4. Windows 计划任务：分别验证任务级停用、触发器级停用、--resume 显式恢复以及 [P0-05] 新建命令完整包含 cae_history.py
                py_win = base / "winbin" / "python.exe"
                py_win.parent.mkdir(parents=True, exist_ok=True)
                py_win.write_bytes(b"stub")

                def _make_win_xml(*, settings_en: str, trig_en: str, args_list: list[str]) -> str:
                    return (
                        '<?xml version="1.0" encoding="UTF-16"?>'
                        '<Task xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">'
                        "<Principals><Principal><UserId>DOMAIN\\demo</UserId><LogonType>InteractiveToken</LogonType>"
                        "<RunLevel>LeastPrivilege</RunLevel></Principal></Principals>"
                        f"<Triggers><TimeTrigger><Enabled>{trig_en}</Enabled>"
                        "<Repetition><Interval>PT300M</Interval></Repetition></TimeTrigger></Triggers>"
                        f"<Settings><Enabled>{settings_en}</Enabled></Settings>"
                        f"<Actions><Exec><Command>{py_win}</Command>"
                        f"<Arguments>{subprocess.list2cmdline(args_list)}</Arguments>"
                        "</Exec></Actions></Task>"
                    )

                for settings_flag, trig_flag in (("false", "true"), ("true", "false")):
                    xml_case = _make_win_xml(
                        settings_en=settings_flag,
                        trig_en=trig_flag,
                        args_list=["-B", "-X", "utf8", str(script_dir / "cae_history.py"), "sync"],
                    )
                    win_calls: list[list[str]] = []

                    def _disabled_win_invoke(cmd_args: list[str], _xml: str = xml_case) -> str:
                        win_calls.append(list(cmd_args))
                        if cmd_args[0].lower().endswith("whoami.exe"):
                            return '"DOMAIN\\demo","S-1-5-21-1000"\r\n'
                        return _xml

                    with (
                        mock.patch.object(history_schedule.sys, "executable", str(py_win)),
                        mock.patch.object(history_schedule, "_invoke", side_effect=_disabled_win_invoke),
                    ):
                        win_st = history_schedule._windows("status", script_dir / "cae_history.py", False)
                        self.assertEqual(win_st["state"], "disabled", win_st)
                        win_inst = history_schedule._windows("install", script_dir / "cae_history.py", False)
                        self.assertEqual(win_inst["state"], "disabled", win_inst)
                    self.assertFalse(any("/Create" in c for c in win_calls), win_calls)

                # 验证显式 --resume 创建的 /TR 命令完整携带 cae_history.py 与 sync --scheduled --interval-minutes 300
                created_tr: list[str] = []
                active_scheduled_xml = _make_win_xml(
                    settings_en="true",
                    trig_en="true",
                    args_list=[
                        "-B",
                        "-X",
                        "utf8",
                        str((script_dir / "cae_history.py").resolve()),
                        "sync",
                        "--scheduled",
                        "--interval-minutes",
                        "300",
                    ],
                )
                disabled_before_resume_xml = _make_win_xml(
                    settings_en="false",
                    trig_en="true",
                    args_list=["-B", "-X", "utf8", str(script_dir / "cae_history.py"), "sync"],
                )

                def _resume_win_invoke(cmd_args: list[str]) -> str:
                    if cmd_args[0].lower().endswith("whoami.exe"):
                        return '"DOMAIN\\demo","S-1-5-21-1000"\r\n'
                    if "/Create" in cmd_args:
                        tr_idx = cmd_args.index("/TR")
                        created_tr.append(cmd_args[tr_idx + 1])
                        return ""
                    return active_scheduled_xml if created_tr else disabled_before_resume_xml

                with (
                    mock.patch.object(history_schedule.sys, "executable", str(py_win)),
                    mock.patch.object(history_schedule, "_invoke", side_effect=_resume_win_invoke),
                ):
                    resumed_win = history_schedule._windows(
                        "install", script_dir / "cae_history.py", False, {"interval_minutes": 300, "daily": None}, resume=True
                    )
                self.assertEqual(resumed_win["state"], "registered", resumed_win)
                self.assertTrue(resumed_win.get("scheduled_entry"), resumed_win)
                self.assertEqual(len(created_tr), 1)
                parsed_tr = history_schedule._split_windows_cmdline(created_tr[0])
                self.assertIsNotNone(parsed_tr)
                assert parsed_tr is not None
                self.assertEqual(
                    parsed_tr[1:],
                    [
                        "-B",
                        "-X",
                        "utf8",
                        str((script_dir / "cae_history.py").resolve()),
                        "sync",
                        "--scheduled",
                        "--interval-minutes",
                        "300",
                    ],
                )

                # 覆盖已暂停任务后回读到错误的冷却参数，须恢复原登记 XML 并重新核实暂停状态。
                wrong_xml = active_scheduled_xml.replace("--interval-minutes 300", "--interval-minutes 15")
                replacements = []

                def _mismatch_win_invoke(cmd_args):
                    if cmd_args[0].lower().endswith("whoami.exe"):
                        return '"DOMAIN\\demo","S-1-5-21-1000"\r\n'
                    if "/Create" in cmd_args:
                        if "/XML" in cmd_args:
                            xml = Path(cmd_args[cmd_args.index("/XML") + 1]).read_text(encoding="utf-16")
                            self.assertEqual(xml, disabled_before_resume_xml)
                            replacements.append("restore")
                        else:
                            replacements.append("replace")
                        return ""
                    return wrong_xml if replacements == ["replace"] else disabled_before_resume_xml

                with (
                    mock.patch.object(history_schedule.sys, "executable", str(py_win)),
                    mock.patch.object(history_schedule, "_invoke", side_effect=_mismatch_win_invoke),
                ):
                    with self.assertRaises(ValueError):
                        history_schedule._windows("install", script_dir / "cae_history.py", False, resume=True)
                self.assertEqual(replacements, ["replace", "restore"])

                def _access_denied_win(cmd_args: list[str]) -> str:
                    raise subprocess.CalledProcessError(0x80070005, cmd_args)

                with (
                    mock.patch.object(history_schedule.sys, "executable", str(py_win)),
                    mock.patch.object(history_schedule, "_invoke", side_effect=_access_denied_win),
                ):
                    with self.assertRaises(subprocess.CalledProcessError):
                        history_schedule._windows("install", script_dir / "cae_history.py", False)

    def test_fault_14_archive_cache_index_readback_decoupling_and_platform_parity(self) -> None:
        """测试 14：云盘归档交付成功与本地索引失败解耦（保留已确认 sources.json、不虚报回执、status 如实标记待补索引）。"""
        with tempfile.TemporaryDirectory(prefix="test-h1-f14-") as tmp:
            base = Path(tmp).resolve()
            dest, state_dir, fake_home, proj_dir = self._setup_workspace(base, initial_sessions=2)
            env = self._iso_env(base, state_dir, fake_home)
            claude_dir = fake_home / ".claude" / "projects" / "p_main"
            with mock.patch.dict(os.environ, env, clear=False), mock.patch.object(Path, "home", return_value=fake_home):
                rc0, res0 = self._run_cli(["init", "--dest", str(dest), "--device", "f14box", "--project", f"sol={proj_dir}"])
                self.assertEqual(rc0, 0, res0)
                sources_path = state_dir / "sources.json"
                cache_count_0 = len(json.loads(sources_path.read_text(encoding="utf-8")))

                # 新增会话并在 reindex 处注入空间不足：云盘归档成功写出，sources.json 已更新为 3 条，status 返回 partial
                (claude_dir / "sess-decouple.jsonl").write_text(
                    json.dumps({
                        "type": "user",
                        "timestamp": "2026-12-20T19:00:00Z",
                        "cwd": str(proj_dir),
                        "sessionId": "sess-decouple",
                        "message": {"role": "user", "content": "归档与索引解耦验证 DECOUPLE_TOK_14"},
                    }) + "\n",
                    encoding="utf-8",
                )
                with mock.patch.object(history_store, "reindex", side_effect=OSError(errno.ENOSPC, "No space left on device")):
                    rc_part, res_part = self._run_cli(["sync"])
                self.assertEqual(rc_part, 0, res_part)
                self.assertEqual(res_part["status"], "partial", res_part)
                self.assertEqual(res_part["written"], 1, res_part)
                self.assertEqual(res_part.get("archive", {}).get("status"), "ok", res_part)
                self.assertIn(res_part.get("index", {}).get("status"), ("deferred", "failed"), res_part)
                self.assertEqual(len(json.loads(sources_path.read_text(encoding="utf-8"))), cache_count_0 + 1)

                # 索引滞后期间 status 不得返回 ok（防止误推进活档案时间基准）
                rc_st, res_st = self._run_cli(["status"])
                self.assertEqual(rc_st, 0, res_st)
                self.assertEqual(res_st["status"], "partial", res_st)
                self.assertIs(res_st.get("index_current"), False, res_st)

                # 下次正常 sync 无需重写云盘（written == 0），直接补建本地索引并恢复 status == ok
                rc_fix, res_fix = self._run_cli(["sync"])
                self.assertEqual(rc_fix, 0, res_fix)
                self.assertEqual(res_fix["status"], "ok", res_fix)
                self.assertEqual(res_fix["written"], 0, res_fix)
                rc_st2, res_st2 = self._run_cli(["status"])
                self.assertEqual(rc_st2, 0, res_st2)
                self.assertEqual(res_st2["status"], "ok", res_st2)
                self.assertIs(res_st2.get("index_current"), True, res_st2)
                rc_srch, res_srch = self._run_cli(["search", "DECOUPLE_TOK_14"])
                self.assertEqual(rc_srch, 0, res_srch)
                self.assertEqual(res_srch["count"], 1, res_srch)

                # [P1-05] 第四阶段回执发布失败不得把第三阶段已成功提交的本机索引误标为 deferred
                (claude_dir / "sess-rb-fail.jsonl").write_text(
                    json.dumps({
                        "type": "user",
                        "timestamp": "2026-12-20T19:10:00Z",
                        "cwd": str(proj_dir),
                        "sessionId": "sess-rb-fail",
                        "message": {"role": "user", "content": "回执独立失败隔离测试 READBACK_ISO_14"},
                    }) + "\n",
                    encoding="utf-8",
                )
                with mock.patch.object(history_store, "publish_readback", side_effect=OSError(errno.EIO, "cloud readback write failed")):
                    rc_rbf, res_rbf = self._run_cli(["sync"])
                self.assertEqual(rc_rbf, 0, res_rbf)
                self.assertEqual(res_rbf["status"], "partial", res_rbf)
                self.assertIn("readback_publish_failed", res_rbf["issues"], res_rbf)
                self.assertEqual(res_rbf.get("index", {}).get("status"), "ok", res_rbf)
                self.assertIs(res_rbf.get("index", {}).get("current"), True, res_rbf)

                # [P1-04] 若云盘某份已登记正文暂缺导致索引不完整，严禁将 index.current 或 status.index_current 误标为 True
                one_md = [p for p in (dest / history_store.LIBRARY).rglob("*.md") if p.name != "README.md"][0]
                saved_md = one_md.read_bytes()
                one_md.unlink()
                try:
                    rc_inc_idx, res_inc_idx = self._run_cli(["reindex"])
                    self.assertEqual(rc_inc_idx, 0, res_inc_idx)
                    self.assertEqual(res_inc_idx["status"], "partial", res_inc_idx)
                    rc_st_inc, res_st_inc = self._run_cli(["status"])
                    self.assertEqual(rc_st_inc, 0, res_st_inc)
                    self.assertEqual(res_st_inc["status"], "partial", res_st_inc)
                    self.assertIs(res_st_inc.get("index_current"), False, res_st_inc)
                finally:
                    one_md.write_bytes(saved_md)
                rc_recover_full, res_recover_full = self._run_cli(["sync"])
                self.assertEqual(rc_recover_full, 0, res_recover_full)
                self.assertEqual(res_recover_full["status"], "ok", res_recover_full)

    def test_fault_15_offline_partial_cloud_corrupt_quarantine_and_batched_meta_migration(self) -> None:
        """测试 15：云盘缺件后备保留、损坏索引单槽隔离（禁止随机 index-unreadable-* 无限增长）与旧版无 doc_meta 分批迁移。"""
        with tempfile.TemporaryDirectory(prefix="test-h1-f15-") as tmp:
            base = Path(tmp).resolve()
            dest, state_dir, fake_home, proj_dir = self._setup_workspace(base, initial_sessions=75)
            env = self._iso_env(base, state_dir, fake_home)
            with mock.patch.dict(os.environ, env, clear=False), mock.patch.object(Path, "home", return_value=fake_home):
                rc0, res0 = self._run_cli(["init", "--dest", str(dest), "--device", "f15box", "--project", f"sol={proj_dir}"])
                self.assertEqual(rc0, 0, res0)
                self.assertEqual(res0["written"], 75)
                idx = state_dir / "index.sqlite3"

                # 通过真实采集建立 75 条有效清单，旧副本失去重分类依据后须恢复为现行会话。
                con = sqlite3.connect(idx)
                try:
                    self.assertEqual(con.execute(
                        "UPDATE docs SET revision=2 WHERE path=(SELECT MIN(path) FROM docs)"
                    ).rowcount, 1)
                    con.execute("DROP TABLE doc_meta")
                    con.commit()
                finally:
                    con.close()

                trace = []
                writer = history_store._open_index_writer

                def traced_writer(path):
                    db = writer(path)
                    db.set_trace_callback(trace.append)
                    return db

                with mock.patch.object(history_store, "_open_index_writer", side_effect=traced_writer):
                    rc_mig, res_mig = self._run_cli(["sync"])
                self.assertEqual(rc_mig, 0, res_mig)
                self.assertEqual(res_mig["status"], "ok", res_mig)
                self.assertGreaterEqual(sum("ORDER BY d.path LIMIT 64" in sql for sql in trace), 2)
                self.assertEqual(self._assert_three_tables_consistent(idx), 75)
                rc_sn_mig, res_sn_mig = self._run_cli(["since", "--after", "2026-12-18", "--project", "sol", "--limit", "100"])
                self.assertEqual(rc_sn_mig, 0, res_sn_mig)
                self.assertEqual(res_sn_mig["status"], "ok", res_sn_mig)
                self.assertEqual(res_sn_mig["count"], 75)

        # 缺件和损坏恢复使用独立的五条记录。不能为切换夹具而要求 reindex 丢弃未核实的旧正文。
        with tempfile.TemporaryDirectory(prefix="test-h1-f15-recovery-") as tmp:
            base = Path(tmp).resolve()
            dest, state_dir, fake_home, proj_dir = self._setup_workspace(base, initial_sessions=5)
            env = self._iso_env(base, state_dir, fake_home)
            with mock.patch.dict(os.environ, env, clear=False), mock.patch.object(Path, "home", return_value=fake_home):
                rc_seed, seed = self._run_cli(["init", "--dest", str(dest), "--device", "f15box", "--project", f"sol={proj_dir}"])
                self.assertEqual((rc_seed, seed["written"]), (0, 5))
                idx = state_dir / "index.sqlite3"
                rc_clean5, res_clean5 = self._run_cli(["reindex"])
                self.assertEqual(rc_clean5, 0, res_clean5)
                self.assertEqual(self._assert_three_tables_consistent(idx), 5)

                # 2. 云盘某份已归档文件暂缺时执行显式 reindex：报告 partial 并从旧索引保留可读后备副本
                md_files = sorted((dest / history_store.LIBRARY).rglob("*.md"))
                target_md = [p for p in md_files if p.name != "README.md"][0]
                saved_bytes = target_md.read_bytes()
                target_md.unlink()
                rc_part_ri, res_part_ri = self._run_cli(["reindex"])
                self.assertEqual(rc_part_ri, 0, res_part_ri)
                self.assertEqual(res_part_ri["status"], "partial", res_part_ri)
                self.assertEqual(self._assert_three_tables_consistent(idx), 5)
                target_md.write_bytes(saved_bytes)

                # 3. 连续 3 次人为破坏正式索引并执行 reindex：仅使用单一 .index-quarantine 槽位，不生成随机 index-unreadable-*
                for k in range(3):
                    idx.write_bytes(f"corrupt-sqlite-payload-{k}".encode("utf-8"))
                    rc_rec, res_rec = self._run_cli(["reindex"])
                    self.assertEqual(rc_rec, 0, res_rec)
                    self.assertEqual(res_rec["status"], "ok", res_rec)
                    self.assertEqual(self._assert_three_tables_consistent(idx), 5)
                unreadable_random = list(state_dir.glob("index-unreadable-*.sqlite3"))
                self.assertEqual(unreadable_random, [], f"禁止生成无界随机备份: {unreadable_random}")
                # 4. 模拟隔离旧库后、新库替换前进程崩溃（遗留合法 .index-publish.json 且正式索引暂缺）：下次恢复完整找回旧库路径再正常重建
                cfg_f15 = history_core._config(state_dir)
                q_db = state_dir / ".index-quarantine" / "index.sqlite3"
                os.replace(idx, q_db)
                history_store.save(
                    state_dir / ".index-publish.json",
                    {
                        "schema": 1,
                        "purpose": "cae-history-index-publish",
                        "state_id": history_store._state_owner_digest(state_dir),
                        "library": cfg_f15["library"],
                        "phase": "quarantining",
                        "at": history_store.now(),
                        "old_file": [q_db.stat().st_dev, q_db.stat().st_ino, q_db.stat().st_size, q_db.stat().st_mtime_ns],
                    },
                )
                self.assertFalse(idx.exists())
                history_store.recover_index_state(state_dir, cfg_f15, [])
                self.assertTrue(idx.is_file())
                self.assertFalse((state_dir / ".index-publish.json").exists())

                # 5. [P1-06] 正式主库缺失但残留孤立 index.sqlite3-journal 时，search 必须返回 index_unreadable（退出码 1）而非 ok
                saved_idx_bytes = idx.read_bytes()
                idx.unlink()
                orphan_j = state_dir / "index.sqlite3-journal"
                orphan_j.write_bytes(b"orphan-journal")
                rc_oj, res_oj = self._run_cli(["search", "INIT_TOK_000"])
                self.assertEqual(rc_oj, 1, res_oj)
                self.assertEqual(res_oj["status"], "index_unreadable", res_oj)
                orphan_j.unlink()
                idx.write_bytes(saved_idx_bytes)

                rc_fin, res_fin = self._run_cli(["reindex"])
                self.assertEqual(rc_fin, 0, res_fin)
                self.assertEqual(self._assert_three_tables_consistent(idx), 5)

    def test_fault_16_since_status_search_and_dry_run_strict_zero_write_counterexamples(self) -> None:
        """测试 16：since、status、search（已建库）与各类 --dry-run 的全目录字节级零写入反例测试。"""
        with tempfile.TemporaryDirectory(prefix="test-h1-f16-") as tmp:
            base = Path(tmp).resolve()
            dest, state_dir, fake_home, proj_dir = self._setup_workspace(base, initial_sessions=3)
            env = self._iso_env(base, state_dir, fake_home)
            with mock.patch.dict(os.environ, env, clear=False), mock.patch.object(Path, "home", return_value=fake_home):
                # 1. init --dry-run 不创建 state_dir 或云盘库目录
                rc_idry, res_idry = self._run_cli([
                    "init", "--dest", str(dest), "--device", "f16box", "--project", f"sol={proj_dir}", "--dry-run",
                ])
                self.assertEqual(rc_idry, 0, res_idry)
                self.assertFalse(state_dir.exists())
                self.assertFalse((dest / history_store.LIBRARY).exists())

                # 正式初始化后移除 history.lock，放入旧版 tmp 目录，拍摄全目录快照
                rc0, res0 = self._run_cli(["init", "--dest", str(dest), "--device", "f16box", "--project", f"sol={proj_dir}"])
                self.assertEqual(rc0, 0, res0)
                lock_file = state_dir / "history.lock"
                if lock_file.exists():
                    lock_file.unlink()
                orphan = state_dir / "tmp00112233"
                orphan.mkdir()
                (orphan / "index.sqlite3").write_bytes(b"\x00" * 128)

                (fake_home / ".claude" / "projects" / "p_main" / "sess-dry.jsonl").write_text(
                    json.dumps({
                        "type": "user",
                        "timestamp": "2026-12-20T20:00:00Z",
                        "cwd": str(proj_dir),
                        "sessionId": "sess-dry",
                        "message": {"role": "user", "content": "预演模式零副作用测试 DRY_RUN_TOK_16"},
                    }) + "\n",
                    encoding="utf-8",
                )

                # [P1-01] 同时放置真实外部 SQLite 数据库（opencode.db），并将系统临时目录重定向至受监控目录，
                # 验证只读命令与 sync/backfill --dry-run 对状态目录、云盘目录及系统临时目录均零写入、零 mkdtemp 调用
                oc_db = fake_home / ".local" / "share" / "opencode" / "opencode.db"
                con_oc = sqlite3.connect(oc_db)
                try:
                    con_oc.execute("CREATE TABLE project(id TEXT PRIMARY KEY, worktree TEXT)")
                    con_oc.execute("CREATE TABLE session_v2(id TEXT PRIMARY KEY, project_id TEXT, directory TEXT, parent_id TEXT, title TEXT, time_created INT, time_updated INT, time_archived INT)")
                    con_oc.execute("CREATE TABLE session_message(id TEXT PRIMARY KEY, session_id TEXT, time_created INT, data TEXT)")
                    con_oc.execute("CREATE TABLE session_part(id TEXT PRIMARY KEY, message_id TEXT, session_id TEXT, time_created INT, data TEXT)")
                    con_oc.execute("INSERT INTO project VALUES('p1', ?)", (str(proj_dir),))
                    con_oc.execute("INSERT INTO session_v2 VALUES('oc-dry-1', 'p1', ?, NULL, 'dry', 1766220000000, 1766220005000, NULL)", (str(proj_dir),))
                    con_oc.execute("INSERT INTO session_message VALUES('m1', 'oc-dry-1', 1766220000000, '{\"role\":\"user\"}')")
                    con_oc.execute("INSERT INTO session_part VALUES('pt1', 'm1', 'oc-dry-1', 1766220000000, '{\"type\":\"text\",\"text\":\"OpenCode 预演零临时文件测试\"}')")
                    con_oc.commit()
                finally:
                    con_oc.close()

                monitored_sys_tmp = base / "monitored_sys_tmp"
                monitored_sys_tmp.mkdir()
                snap_state_before = self._snapshot_tree(state_dir)
                snap_cloud_before = self._snapshot_tree(dest)
                snap_tmp_before = self._snapshot_tree(monitored_sys_tmp)

                mkdtemp_calls: list[tuple] = []
                orig_mkdtemp = tempfile.mkdtemp

                def _spy_mkdtemp(*a, **kw):
                    mkdtemp_calls.append((a, kw))
                    return orig_mkdtemp(*a, **kw)

                with (
                    mock.patch.dict(
                        os.environ,
                        {"TMPDIR": str(monitored_sys_tmp), "TEMP": str(monitored_sys_tmp), "TMP": str(monitored_sys_tmp)},
                        clear=False,
                    ),
                    mock.patch("tempfile.mkdtemp", side_effect=_spy_mkdtemp),
                ):
                    for ro_argv in (
                        ["status"],
                        ["since", "--after", "2026-12-19", "--cwd", str(proj_dir), "--with-user-turns"],
                        ["search", "INIT_TOK_000"],
                        ["sync", "--dry-run"],
                        ["backfill", "--dry-run"],
                    ):
                        rc_ro, res_ro = self._run_cli(ro_argv)
                        self.assertEqual(rc_ro, 0, (ro_argv, res_ro))
                        if "--dry-run" in ro_argv:
                            self.assertEqual(res_ro["status"], "ok", res_ro)
                            self.assertGreaterEqual(res_ro["discovered"], 2, res_ro)
                        self.assertEqual(snap_state_before, self._snapshot_tree(state_dir), f"状态目录被改写: {ro_argv}")
                        self.assertEqual(snap_cloud_before, self._snapshot_tree(dest), f"云盘目录被改写: {ro_argv}")
                        self.assertEqual(snap_tmp_before, self._snapshot_tree(monitored_sys_tmp), f"系统临时目录遗留文件: {ro_argv}")
                self.assertEqual(mkdtemp_calls, [], f"只读命令与无 WAL 预演不得创建临时快照目录: {mkdtemp_calls}")
                self.assertFalse(lock_file.exists(), "只读与预演命令严禁创建 history.lock")

    def test_v652_agy_stop_cwd_finish_json_brain_plans_and_cli_redaction(self) -> None:
        # 1. 命令行凭据参数与自动化交互口令脱敏
        scrubbed = history_store.redact("ssh" + "pass -p 'RawHostPass!88' ssh user@10.0.0.2\nsend \"ExpectSecret99\\r\"")
        self.assertNotIn("RawHostPass!88", scrubbed)
        self.assertNotIn("ExpectSecret99", scrubbed)

        # 2. AGY finish 结构化交付、brain 规划文档采集、on-stop 目录记忆与工具路径归属
        with tempfile.TemporaryDirectory(prefix="test-hist-v652-") as tmp:
            base = Path(tmp).resolve()
            dest_parent = base / "gdrive"
            dest_parent.mkdir()
            state_dir = base / "state"
            fake_home = base / "home"
            proj_a = base / "proj_alpha"
            proj_b = base / "proj_beta"
            proj_a.mkdir()
            proj_b.mkdir()
            (proj_b / "src").mkdir()
            target_src = proj_b / "src" / "solver.py"
            target_src.write_text("x = 1\n", encoding="utf-8")

            sid_a = "agy-stop-cwd-session-0001"
            sid_b = "agy-tool-path-session-0002"
            bdir_a = fake_home / ".gemini" / "antigravity" / "brain" / sid_a
            sgen_a = bdir_a / ".system_generated" / "logs"
            sgen_a.mkdir(parents=True)
            (bdir_a / "implementation_plan.md").write_text("# 离散守恒格式改造计划\n- 步骤一：验证边界通量\n", encoding="utf-8")
            tp_a = sgen_a / "transcript_full.jsonl"
            tp_a.write_text(
                "\n".join(
                    [
                        json.dumps(
                            {
                                "type": "CORTEX_STEP_TYPE_USER_INPUT",
                                "timestamp": "2026-12-22T01:00:00Z",
                                "content": "<USER_REQUEST>执行工作流子代理复核</USER_REQUEST>",
                            },
                            ensure_ascii=False,
                        ),
                        json.dumps(
                            {
                                "type": "CORTEX_STEP_TYPE_PLANNER_RESPONSE",
                                "timestamp": "2026-12-22T01:00:05Z",
                                "plannerResponse": {
                                    "response": "",
                                    "toolCalls": [
                                        {
                                            "name": "finish",
                                            "args": {"summary": "工作流子代理完成核验，守恒残差为 1.2e-14。"},
                                        }
                                    ],
                                },
                            },
                            ensure_ascii=False,
                        ),
                    ]
                )
                + "\n",
                encoding="utf-8",
            )

            sgen_b = fake_home / ".gemini" / "antigravity" / "brain" / sid_b / ".system_generated" / "logs"
            sgen_b.mkdir(parents=True)
            tp_b = sgen_b / "transcript_full.jsonl"
            tp_b.write_text(
                "\n".join(
                    [
                        json.dumps(
                            {
                                "type": "CORTEX_STEP_TYPE_USER_INPUT",
                                "timestamp": "2026-12-22T01:10:00Z",
                                "content": "<USER_REQUEST>检查求解器源码</USER_REQUEST>",
                            },
                            ensure_ascii=False,
                        ),
                        json.dumps(
                            {
                                "type": "CORTEX_STEP_TYPE_PLANNER_RESPONSE",
                                "timestamp": "2026-12-22T01:10:05Z",
                                "plannerResponse": {
                                    "response": "已读取求解器文件。",
                                    "toolCalls": [
                                        {
                                            "name": "view_file",
                                            "args": {"AbsolutePath": str(target_src)},
                                        }
                                    ],
                                },
                            },
                            ensure_ascii=False,
                        ),
                    ]
                )
                + "\n",
                encoding="utf-8",
            )

            env_patch = {
                "UGUARD_HISTORY_STATE_DIR": str(state_dir),
                "HOME": str(fake_home),
                "USERPROFILE": str(fake_home),
                "APPDATA": str(fake_home / "AppData" / "Roaming"),
                "LOCALAPPDATA": str(fake_home / "AppData" / "Local"),
                "XDG_DATA_HOME": str(fake_home / ".local" / "share"),
                "CODEX_HOME": str(fake_home / ".codex"),
                "CLAUDE_CONFIG_DIR": str(fake_home / ".claude"),
                "DSH_HOME": str(fake_home / ".dsh"),
                "OPENCODE_DATA_DIR": str(fake_home / ".local" / "share" / "opencode"),
                "OPENCODE_CONFIG_DIR": str(fake_home / ".config" / "opencode"),
            }
            with mock.patch.dict(os.environ, env_patch, clear=False), mock.patch("pathlib.Path.home", return_value=fake_home):
                rc_init, res_init = self._run_cli(
                    [
                        "init",
                        "--dest",
                        str(dest_parent),
                        "--device",
                        "testdev",
                        "--project",
                        f"alpha={proj_a}",
                        "--project",
                        f"beta={proj_b}",
                    ]
                )
                self.assertEqual(rc_init, 0, res_init)
                rc_stop, res_stop = self._run_cli(
                    [
                        "on-stop",
                        "--client",
                        "antigravity",
                        "--transcript",
                        str(tp_a),
                        "--cwd",
                        str(proj_a),
                        "--session-id",
                        sid_a,
                    ]
                )
                self.assertEqual(rc_stop, 0, res_stop)

                rc_sync, res_sync = self._run_cli(["sync"])
                self.assertEqual(rc_sync, 0, res_sync)

                exported_files = list(dest_parent.rglob("*.md"))
                exported_texts = "\n".join(p.read_text(encoding="utf-8") for p in exported_files)
                exported_paths_str = "\n".join(p.as_posix() for p in exported_files)
                self.assertIn("工作流子代理完成核验，守恒残差为 1.2e-14。", exported_texts)
                self.assertIn("离散守恒格式改造计划", exported_texts)
                self.assertIn("alpha-", exported_paths_str)
                self.assertIn("beta-", exported_paths_str)


class TestWave1BHistoryClosures(unittest.TestCase):
    """V7.0.0 第 1B 波：Codex 同 sid 分片合并、<skill>/提问答复清洗、STOP_CWD_LIMIT 淘汰保护、超大 SQLite 只读补录与 VERDICT 单源切换测试。"""

    def _run_cli(self, argv: list[str]) -> tuple[int, dict]:
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = cae_history.main(argv)
        return code, json.loads(buf.getvalue())

    def _iso_env(self, base: Path, state_dir: Path, fake_home: Path) -> dict[str, str]:
        tmp_dir = base / "isolated_tmp"
        tmp_dir.mkdir(parents=True, exist_ok=True)
        return {
            "UGUARD_HISTORY_STATE_DIR": str(state_dir),
            "UGUARD_HISTORY_HOST_MOUNT": "",
            "HOME": str(fake_home),
            "USERPROFILE": str(fake_home),
            "LOCALAPPDATA": str(fake_home / "AppData" / "Local"),
            "APPDATA": str(fake_home / "AppData" / "Roaming"),
            "XDG_DATA_HOME": str(fake_home / ".local" / "share"),
            "XDG_STATE_HOME": str(fake_home / ".local" / "state"),
            "XDG_CONFIG_HOME": str(fake_home / ".config"),
            "CODEX_HOME": str(fake_home / ".codex"),
            "CLAUDE_CONFIG_DIR": str(fake_home / ".claude"),
            "DSH_HOME": str(fake_home / ".dsh"),
            "OPENCODE_DATA_DIR": str(fake_home / ".local" / "share" / "opencode"),
            "OPENCODE_CONFIG_DIR": str(fake_home / ".config" / "opencode"),
            "TEMP": str(tmp_dir),
            "TMP": str(tmp_dir),
            "TMPDIR": str(tmp_dir),
        }

    def test_v700_1b_01_codex_same_sid_shards_merge_without_false_revision_and_preserve_real_tamper(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-1b-shards-") as tmp:
            base = Path(tmp).resolve()
            dest = base / "cloud_dest"
            state_dir = base / "state"
            fake_home = base / "home"
            proj_dir = base / "proj_cfd"
            sess_dir = fake_home / ".codex" / "sessions" / "2026" / "12" / "23"
            arch_dir = fake_home / ".codex" / "archived_sessions"
            for d in (dest, sess_dir, arch_dir, fake_home / ".claude", fake_home / ".dsh", proj_dir):
                d.mkdir(parents=True, exist_ok=True)

            # 1. 明文 .jsonl 同 sid 重跑双分片（前半场 + _<epoch_id> 后半场）
            sid_plain = "01a2a1a8-1111-7721-9b62-e0004d59422d"
            ep_plain = "01a2a20b-2222-7d20-af35-6cca407114c2"
            shard_a = sess_dir / f"rollout-2026-12-23T14-48-55-{sid_plain}.jsonl"
            shard_b = sess_dir / f"rollout-2026-12-23T16-36-55-{sid_plain}_{ep_plain}.jsonl"
            shard_a_rows = [
                {
                    "timestamp": "2026-12-23T06:49:42Z",
                    "ordinal": 0,
                    "type": "session_meta",
                    "payload": {"id": sid_plain, "session_id": sid_plain, "cwd": str(proj_dir)},
                },
                {
                    "timestamp": "2026-12-23T06:50:00Z",
                    "ordinal": 1,
                    "type": "response_item",
                    "payload": {
                        "type": "message",
                        "role": "user",
                        "content": [{"type": "input_text", "text": "前半场总计划审定 SHARD_PLAIN_A1"}],
                    },
                },
                {
                    "timestamp": "2026-12-23T06:55:00Z",
                    "ordinal": 2,
                    "type": "response_item",
                    "payload": {
                        "type": "message",
                        "role": "assistant",
                        "content": [{"type": "output_text", "text": "前半场总计划已定稿。"}],
                    },
                },
            ]
            shard_b_rows = [
                {
                    "timestamp": "2026-12-23T08:36:55Z",
                    "ordinal": 100,
                    "type": "session_meta",
                    "payload": {
                        "id": sid_plain,
                        "session_id": sid_plain,
                        "cwd": str(proj_dir),
                        "history_base": {"thread_id": sid_plain, "end_ordinal_exclusive": 100},
                    },
                },
                {
                    "timestamp": "2026-12-23T08:37:00Z",
                    "ordinal": 101,
                    "type": "response_item",
                    "payload": {
                        "type": "message",
                        "role": "user",
                        "content": [{"type": "input_text", "text": "后半场实施与验收对话 SHARD_PLAIN_B2"}],
                    },
                },
                {
                    "timestamp": "2026-12-23T08:59:00Z",
                    "ordinal": 102,
                    "type": "response_item",
                    "payload": {
                        "type": "message",
                        "role": "assistant",
                        "content": [{"type": "output_text", "text": "后半场验收全部通过。"}],
                    },
                },
            ]
            shard_a.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in shard_a_rows), encoding="utf-8")
            shard_b.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in shard_b_rows), encoding="utf-8")

            # 2. 压缩 .jsonl.zst 跨 archived_sessions/ 与 sessions/ 同 sid 重跑双分片（含重叠事件去重）
            sid_zst = "01a1c238-3333-7021-adce-593ce12aa8a7"
            ep_zst = "01a1c260-4444-7173-9085-f65e9aaadccc"
            zst_a = arch_dir / f"rollout-2026-12-23T09-00-00-{sid_zst}.jsonl.zst"
            zst_b = sess_dir / f"rollout-2026-12-23T10-00-00-{sid_zst}_{ep_zst}.jsonl.zst"
            shared_turn = {
                "timestamp": "2026-12-23T09:01:00Z",
                "ordinal": 1,
                "type": "response_item",
                "payload": {
                    "type": "message",
                    "role": "user",
                    "content": [{"type": "input_text", "text": "压缩分片前半场提问 SHARD_ZST_A1"}],
                },
            }
            zst_a.write_bytes(
                zstd.compress(
                    (
                        "\n".join(
                            json.dumps(r, ensure_ascii=False)
                            for r in (
                                {
                                    "timestamp": "2026-12-23T09:00:00Z",
                                    "ordinal": 0,
                                    "type": "session_meta",
                                    "payload": {"id": sid_zst, "session_id": sid_zst, "cwd": str(proj_dir)},
                                },
                                shared_turn,
                            )
                        )
                        + "\n"
                    ).encode("utf-8")
                )
            )
            zst_b.write_bytes(
                zstd.compress(
                    (
                        "\n".join(
                            json.dumps(r, ensure_ascii=False)
                            for r in (
                                {
                                    "timestamp": "2026-12-23T10:00:00Z",
                                    "ordinal": 50,
                                    "type": "session_meta",
                                    "payload": {
                                        "id": sid_zst,
                                        "session_id": sid_zst,
                                        "cwd": str(proj_dir),
                                        "history_base": {"thread_id": sid_zst, "end_ordinal_exclusive": 50},
                                    },
                                },
                                shared_turn,
                                {
                                    "timestamp": "2026-12-23T10:05:00Z",
                                    "ordinal": 51,
                                    "type": "response_item",
                                    "payload": {
                                        "type": "message",
                                        "role": "user",
                                        "content": [{"type": "input_text", "text": "压缩分片后半场续接提问 SHARD_ZST_B2"}],
                                    },
                                },
                            )
                        )
                        + "\n"
                    ).encode("utf-8")
                )
            )

            # 3. 独立派生子分支会话（新 session_meta.id + forked_from_id + history_base）须独立归档，不误并入父会话触发 mixed_session
            sid_forked = "01a29e40-5555-7273-a8d0-115c6e9c8901"
            forked_file = sess_dir / f"rollout-2026-12-23T11-00-00-{sid_forked}.jsonl"
            forked_file.write_text(
                "".join(
                    json.dumps(r, ensure_ascii=False) + "\n"
                    for r in (
                        {
                            "timestamp": "2026-12-23T11:00:00Z",
                            "ordinal": 2,
                            "type": "session_meta",
                            "payload": {
                                "id": sid_forked,
                                "session_id": sid_forked,
                                "forked_from_id": sid_plain,
                                "cwd": str(proj_dir),
                                "history_base": {"thread_id": sid_plain, "end_ordinal_exclusive": 2},
                            },
                        },
                        {
                            "timestamp": "2026-12-23T11:01:00Z",
                            "ordinal": 3,
                            "type": "response_item",
                            "payload": {
                                "type": "message",
                                "role": "user",
                                "content": [{"type": "input_text", "text": "独立派生分支对话 FORKED_INDEP_TURN"}],
                            },
                        },
                    )
                ),
                encoding="utf-8",
            )

            # state_5.sqlite threads 与 thread_history_1.sqlite epoch_id 同步存在时不得补投重复 sql-*.md
            with closing(sqlite3.connect(fake_home / ".codex" / "state_5.sqlite")) as sdb:
                sdb.execute("CREATE TABLE threads (id TEXT PRIMARY KEY, rollout_path TEXT, cwd TEXT)")
                sdb.execute("INSERT INTO threads VALUES (?, ?, ?)", (sid_plain, str(shard_b), str(proj_dir)))
                sdb.execute("INSERT INTO threads VALUES (?, ?, ?)", (sid_zst, str(zst_b), str(proj_dir)))
                sdb.execute("INSERT INTO threads VALUES (?, ?, ?)", (sid_forked, str(forked_file), str(proj_dir)))
                sdb.commit()
            with closing(sqlite3.connect(fake_home / ".codex" / "thread_history_1.sqlite")) as hdb:
                hdb.execute("CREATE TABLE thread_items (thread_id TEXT, rollout_ordinal INTEGER, item_type TEXT, item_json TEXT)")
                hdb.execute(
                    "INSERT INTO thread_items VALUES (?, 101, 'userMessage', ?)",
                    (ep_plain, json.dumps({"type": "userMessage", "content": [{"type": "text", "text": "后半场实施与验收对话 SHARD_PLAIN_B2"}]})),
                )
                hdb.commit()

            env = self._iso_env(base, state_dir, fake_home)
            with mock.patch.dict(os.environ, env, clear=False), mock.patch.object(Path, "home", return_value=fake_home):
                rc, res = self._run_cli(["init", "--dest", str(dest), "--device", "shardbox", "--project", f"cfd={proj_dir}"])
                self.assertEqual((rc, res["status"], res["issues"]), (0, "ok", {}), res)

                cloud_lib = dest / history_store.LIBRARY
                self.assertEqual(list(cloud_lib.rglob("历史修订/*.md")), [], "同 sid 重跑分片严禁误标 revision=True 打入历史修订")
                self.assertEqual(list(cloud_lib.rglob("*sql-*.md")), [], "已合并的 epoch_id 分片不得由 SQLite 重复补投")

                for tok_a, tok_b in (("SHARD_PLAIN_A1", "SHARD_PLAIN_B2"), ("SHARD_ZST_A1", "SHARD_ZST_B2")):
                    rc_a, sr_a = self._run_cli(["search", tok_a])
                    rc_b, sr_b = self._run_cli(["search", tok_b])
                    self.assertEqual((rc_a, sr_a["count"]), (0, 1), sr_a)
                    self.assertEqual((rc_b, sr_b["count"]), (0, 1), sr_b)
                    self.assertEqual(sr_a["items"][0]["path"], sr_b["items"][0]["path"])
                    merged_body = (cloud_lib / sr_a["items"][0]["path"]).read_text(encoding="utf-8")
                    self.assertEqual(merged_body.count(tok_a), 1)
                    self.assertEqual(merged_body.count(tok_b), 1)
                    self.assertLess(merged_body.index(tok_a), merged_body.index(tok_b))
                    self.assertNotIn("FORKED_INDEP_TURN", merged_body)

                rc_fk, sr_fk = self._run_cli(["search", "FORKED_INDEP_TURN"])
                self.assertEqual((rc_fk, sr_fk["count"]), (0, 1), sr_fk)

                rc_sn, res_sn = self._run_cli(["since", "--after", "2026-12-23", "--project", "cfd", "--with-user-turns"])
                self.assertEqual((rc_sn, res_sn["count"]), (0, 3), res_sn)
                self.assertEqual(sorted(it["user_turn_count"] for it in res_sn["items"]), [1, 2, 2])

                # 真实防篡改保护：实质改写已归档的前半场历史文字（非续接追加）时，旧正文仍须备份至 历史修订/
                tampered_a_rows = copy_rows = json.loads(json.dumps(shard_a_rows))
                copy_rows[1]["payload"]["content"][0]["text"] = "前半场被篡改回退文本 SHARD_TAMPERED_A1"
                shard_a.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in tampered_a_rows), encoding="utf-8")
                rc_t, res_t = self._run_cli(["sync"])
                self.assertEqual((rc_t, res_t["status"]), (0, "ok"), res_t)
                rev_docs = list(cloud_lib.rglob("历史修订/*.md"))
                self.assertEqual(len(rev_docs), 1, "实质篡改既有历史内容时仍须保留历史修订备份")
                self.assertIn("SHARD_PLAIN_A1", rev_docs[0].read_text(encoding="utf-8"))
                self.assertEqual(self._run_cli(["search", "SHARD_TAMPERED_A1"])[1]["count"], 1)
                self.assertEqual(self._run_cli(["search", "SHARD_PLAIN_B2"])[1]["count"], 1)

    def test_v700_1b_02_codex_skill_injection_filtered_inline_kept_and_question_reply_cleaned(self) -> None:
        skill_blob = (
            "<skill>\n<name>plan:plan</name>\n"
            "<path>C:\\Users\\demo\\.codex\\plugins\\cache\\openai-bundled\\plan\\0.45.2\\skills\\plan\\SKILL.md</path>\n"
            + ("SKILL_INJECTED_NOISE_LINE\n" * 1300)
            + "</skill>"
        )
        self.assertGreater(len(skill_blob.encode("utf-8")), 31800)
        inline_user = "请核查行内讨论 <skill> 标签与 <skill>inline_demo</skill> 的原话绝不被误删。"
        reply_envelope = (
            "<send_user_message_question_reply>\n"
            '[{"questionItemId":"[\\"request_user_input_async\\",\\"msg_09ea278b802e\\",0]",'
            '"question":"下一步希望我将规划推进到什么程度？","answer":"全面复原并制定完整总计划"}]\n'
            "</send_user_message_question_reply>\n"
        )
        rows = [
            {"type": "session_meta", "payload": {"id": "sid-skill-reply"}},
            {
                "type": "response_item",
                "timestamp": "2026-12-23T06:49:42Z",
                "payload": {
                    "type": "message",
                    "role": "user",
                    "content": [{"type": "input_text", "text": inline_user}],
                    "internal_chat_message_metadata_passthrough": {
                        "turn_id": "t1",
                        "content_item_kinds": ["user.text"],
                        "content_item_metadata": [{"provenance": {"type": "user"}}],
                    },
                },
            },
            # 1) 仅含 content_item_kinds (无 content_item_metadata) 的注入块
            {
                "type": "response_item",
                "timestamp": "2026-12-23T06:49:43Z",
                "payload": {
                    "type": "message",
                    "role": "user",
                    "content": [{"type": "input_text", "text": skill_blob}],
                    "internal_chat_message_metadata_passthrough": {
                        "turn_id": "t1",
                        "content_item_kinds": ["skills.selected_skill_instructions"],
                    },
                },
            },
            # 2) 无元数据包装的独立行首 <skill>...</skill> 注入块（如旧记录或 SQLite userMessage）
            {
                "type": "response_item",
                "timestamp": "2026-12-23T06:49:44Z",
                "payload": {
                    "type": "message",
                    "role": "user",
                    "content": [{"type": "input_text", "text": skill_blob}],
                },
            },
            # 3) Codex 0.180.0 <send_user_message_question_reply> JSON 信封
            {
                "type": "response_item",
                "timestamp": "2026-12-23T07:03:48Z",
                "payload": {
                    "type": "message",
                    "role": "user",
                    "content": [{"type": "input_text", "text": reply_envelope}],
                    "internal_chat_message_metadata_passthrough": {
                        "turn_id": "t2",
                        "content_item_kinds": ["user.text"],
                        "content_item_metadata": [{"provenance": {"type": "user"}}],
                    },
                },
            },
        ]
        issues: list[str] = []
        events = list(history_core.parse(rows, {}, issues))
        user_texts = [body for role, body, *_ in events if role == "user"]
        self.assertEqual(
            user_texts,
            [
                inline_user,
                "Q1: 下一步希望我将规划推进到什么程度？\nA1: 全面复原并制定完整总计划",
            ],
        )
        joined = "\n".join(user_texts)
        self.assertNotIn("SKILL_INJECTED_NOISE_LINE", joined)
        self.assertNotIn("send_user_message_question_reply", joined)
        self.assertNotIn("questionItemId", joined)
        self.assertNotIn("msg_09ea278b802e", joined)

    def test_v700_1b_03_stop_cwd_limit_preserves_excluded_and_fifo_evicts_normal_without_halt(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-1b-stopcwd-") as tmp:
            base = Path(tmp).resolve()
            dest = base / "cloud_dest"
            state_dir = base / "state"
            fake_home = base / "home"
            proj_ok = base / "proj_ok"
            proj_excl = base / "proj_secret"
            for d in (dest, fake_home / ".codex", fake_home / ".claude", fake_home / ".dsh", proj_ok, proj_excl):
                d.mkdir(parents=True, exist_ok=True)

            # 构造一条位于磁盘上但无内联 cwd 的已排除 Antigravity 会话（仅靠 stop-cwds.json 首条最早记录保护）
            excl_brain_0 = fake_home / ".gemini" / "antigravity" / "brain" / "agy-excl-oldest-0" / ".system_generated" / "logs"
            excl_brain_0.mkdir(parents=True)
            excl_tp_0 = excl_brain_0 / "transcript_full.jsonl"
            excl_tp_0.write_text(
                json.dumps({"type": "USER_INPUT", "created_at": "2026-12-20T08:00:00Z", "content": "SECRET_OLDEST_EXCL_0"}) + "\n",
                encoding="utf-8",
            )

            # 将 10 条排除会话放在 FIFO 最前端（最早登记），后跟 8182 条普通会话填满 STOP_CWD_LIMIT=8192
            entries: dict[str, str] = {}
            excl_keys: list[str] = []
            first_excl_key = history_store.stop_mask_key(excl_tp_0)
            entries[first_excl_key] = str(proj_excl)
            excl_keys.append(first_excl_key)
            for idx in range(1, 10):
                k = history_store.stop_mask_key(proj_excl / f"excl_{idx}.jsonl")
                entries[k] = str(proj_excl)
                excl_keys.append(k)
            normal_keys: list[str] = []
            for idx in range(history_store.STOP_CWD_LIMIT - len(excl_keys)):
                k = history_store.stop_mask_key(proj_ok / f"norm_{idx}.jsonl")
                entries[k] = str(proj_ok)
                normal_keys.append(k)
            self.assertEqual(len(entries), history_store.STOP_CWD_LIMIT)

            table = state_dir / "redactions" / "stop-cwds.json"
            history_store.save(table, {"schema": 1, "entries": entries, "sha256": history_store._mask_checksum(entries)})

            env = self._iso_env(base, state_dir, fake_home)
            with mock.patch.dict(os.environ, env, clear=False), mock.patch.object(Path, "home", return_value=fake_home):
                rc_init, res_init = self._run_cli([
                    "init", "--dest", str(dest), "--device", "cwdbox",
                    "--project", f"okp={proj_ok}", "--exclude", str(proj_excl),
                ])
                self.assertEqual((rc_init, res_init["status"]), (0, "ok"), res_init)
                self.assertNotIn("stop_cwds_full", res_init["issues"])

                # init 完成后产生第 8193、8194 个新会话并触发 on-stop
                new_ok_logs = fake_home / ".gemini" / "antigravity" / "brain" / "agy-new-ok-8193" / ".system_generated" / "logs"
                new_excl_logs = fake_home / ".gemini" / "antigravity" / "brain" / "agy-new-excl-8194" / ".system_generated" / "logs"
                new_ok_logs.mkdir(parents=True)
                new_excl_logs.mkdir(parents=True)
                new_ok_tp = new_ok_logs / "transcript_full.jsonl"
                new_excl_tp = new_excl_logs / "transcript_full.jsonl"
                new_ok_tp.write_text(
                    json.dumps({"type": "USER_INPUT", "created_at": "2026-12-23T10:00:00Z", "content": "NORMAL_AFTER_8192_OK"}) + "\n",
                    encoding="utf-8",
                )
                new_excl_tp.write_text(
                    json.dumps({"type": "USER_INPUT", "created_at": "2026-12-23T10:05:00Z", "content": "SECRET_NEW_EXCL_8194"}) + "\n",
                    encoding="utf-8",
                )

                rc_s1, stop_ok = self._run_cli([
                    "on-stop", "--client", "antigravity", f"--cwd={proj_ok}",
                    "--session-id=agy-new-ok-8193", f"--transcript={new_ok_tp}",
                ])
                self.assertEqual((rc_s1, stop_ok["status"], stop_ok["issues"]), (0, "ok", {}), stop_ok)

                rc_s2, stop_ex = self._run_cli([
                    "on-stop", "--client", "antigravity", f"--cwd={proj_excl}",
                    "--session-id=agy-new-excl-8194", f"--transcript={new_excl_tp}",
                ])
                self.assertEqual((rc_s2, stop_ex["status"], stop_ex["written"]), (0, "ok", 0), stop_ex)

                saved = history_store.load_stop_cwds(table)
                self.assertEqual(len(saved), history_store.STOP_CWD_LIMIT)
                # 全部 10 条旧排除记录 + 1 条新排除记录 100% 保留；仅最早 2 条普通记录按 FIFO 淘汰
                for ek in excl_keys:
                    self.assertEqual(saved.get(ek), os.path.normpath(str(proj_excl)))
                self.assertEqual(saved.get(history_store.stop_mask_key(new_excl_tp)), os.path.normpath(str(proj_excl)))
                self.assertEqual(saved.get(history_store.stop_mask_key(new_ok_tp)), os.path.normpath(str(proj_ok)))
                self.assertNotIn(normal_keys[0], saved)
                self.assertNotIn(normal_keys[1], saved)
                self.assertIn(normal_keys[2], saved)

                rc_sy, res_sy = self._run_cli(["sync"])
                self.assertEqual((rc_sy, res_sy["status"], res_sy["issues"]), (0, "ok", {}), res_sy)
                self.assertEqual(self._run_cli(["search", "NORMAL_AFTER_8192_OK"])[1]["count"], 1)
                self.assertEqual(self._run_cli(["search", "SECRET_OLDEST_EXCL_0"])[1]["count"], 0)
                self.assertEqual(self._run_cli(["search", "SECRET_NEW_EXCL_8194"])[1]["count"], 0)

                # 极端边界：8192 条全部为排除记录时，普通会话不挤占排除记录且不抛异常停摆；新增排除记录按 FIFO 有序裁剪最老 1 条
                all_excl_table = state_dir / "redactions" / "stop-cwds-all-excl.json"
                all_excl = {
                    history_store.stop_mask_key(proj_excl / f"all_ex_{i}.jsonl"): os.path.normpath(str(proj_excl))
                    for i in range(history_store.STOP_CWD_LIMIT)
                }
                oldest_all_excl_key = next(iter(all_excl))
                all_excl_cfg = {
                    "_cwd_map_path": all_excl_table,
                    "_stop_cwds": all_excl,
                    "exclude": [str(proj_excl)],
                }
                history_store.record_stop_cwd(proj_ok / "norm_blocked.jsonl", all_excl_cfg, str(proj_ok))
                self.assertIn(oldest_all_excl_key, all_excl_cfg["_stop_cwds"])
                self.assertEqual(len(all_excl_cfg["_stop_cwds"]), history_store.STOP_CWD_LIMIT)
                history_store.record_stop_cwd(proj_excl / "all_ex_8193.jsonl", all_excl_cfg, str(proj_excl))
                self.assertEqual(len(all_excl_cfg["_stop_cwds"]), history_store.STOP_CWD_LIMIT)
                self.assertNotIn(oldest_all_excl_key, all_excl_cfg["_stop_cwds"])
                self.assertIn(
                    history_store.stop_mask_key(proj_excl / "all_ex_8193.jsonl"),
                    all_excl_cfg["_stop_cwds"],
                )

    def test_v700_1b_04_oversize_codex_sqlite_readonly_uri_backfill_and_journal_guard(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-1b-bigsql-") as tmp:
            base = Path(tmp).resolve()
            dest = base / "cloud_dest"
            state_dir = base / "state"
            fake_home = base / "home"
            proj_ok = base / "proj_ok"
            proj_excl = base / "proj_excl"
            codex_dir = fake_home / ".codex"
            (codex_dir / "sqlite").mkdir(parents=True, exist_ok=True)
            for d in (dest, fake_home / ".claude", fake_home / ".dsh", proj_ok, proj_excl):
                d.mkdir(parents=True, exist_ok=True)

            # 子目录 sqlite/codex.db 不存消息表，不得被误当作消息库触发 unsupported_sqlite
            with closing(sqlite3.connect(codex_dir / "sqlite" / "codex.db")) as catalog_db:
                catalog_db.execute("CREATE TABLE local_thread_catalog (thread_id TEXT PRIMARY KEY)")
                catalog_db.commit()

            sid_parent = "01a2a1a8-8888-7721-9b62-e0004d59422d"
            ep_child = "01a2a20b-9999-7d20-af35-6cca407114c2"
            sid_excl = "01a2a999-0000-7000-8000-excluded0001"
            with closing(sqlite3.connect(codex_dir / "state_5.sqlite")) as sdb:
                sdb.execute("CREATE TABLE threads (id TEXT PRIMARY KEY, rollout_path TEXT, cwd TEXT)")
                sdb.execute(
                    "INSERT INTO threads VALUES (?, ?, ?)",
                    (sid_parent, str(codex_dir / "sessions" / f"rollout-2026-12-23T16-36-55-{sid_parent}_{ep_child}.jsonl"), str(proj_ok)),
                )
                sdb.execute(
                    "INSERT INTO threads VALUES (?, ?, ?)",
                    (sid_excl, str(codex_dir / "sessions" / f"rollout-2026-12-23T17-00-00-{sid_excl}.jsonl"), str(proj_excl)),
                )
                sdb.commit()

            th_db = codex_dir / "thread_history_1.sqlite"
            with closing(sqlite3.connect(th_db)) as hdb:
                hdb.execute(
                    "CREATE TABLE thread_items ("
                    "thread_id TEXT, turn_id TEXT, item_id TEXT, rollout_ordinal INTEGER, "
                    "created_at_ms INTEGER, item_type TEXT, item_json TEXT)"
                )
                hdb.execute("CREATE UNIQUE INDEX idx_thread_items_page ON thread_items(thread_id, rollout_ordinal)")
                hdb.execute(
                    "INSERT INTO thread_items VALUES (?, 't1', 'i1', 1, 1798015017000, 'userMessage', ?)",
                    (
                        ep_child,
                        json.dumps({"type": "userMessage", "content": [{"type": "text", "text": "超大库只读游标补录 OVERSIZE_SQL_USER_TOK"}]}),
                    ),
                )
                hdb.execute(
                    "INSERT INTO thread_items VALUES (?, 't1', 'i2', 2, 1798015020000, 'agentMessage', ?)",
                    (
                        ep_child,
                        json.dumps({"type": "agentMessage", "text": "超大库助手回复 OVERSIZE_SQL_AGENT_TOK"}),
                    ),
                )
                hdb.execute(
                    "INSERT INTO thread_items VALUES (?, 't2', 'i3', 1, 1798016000000, 'userMessage', ?)",
                    (
                        sid_excl,
                        json.dumps({"type": "userMessage", "content": [{"type": "text", "text": "EXCLUDED_SQL_NEVER_LEAK"}]}),
                    ),
                )
                # 填充额外数据确保数据库文件超过模拟快照阈值 4096 字节
                hdb.execute("CREATE TABLE _pad (blob_text TEXT)")
                hdb.execute("INSERT INTO _pad VALUES (?)", ("P" * 16384,))
                hdb.commit()
            th_size = th_db.stat().st_size
            self.assertGreater(th_size, 8192)

            env = self._iso_env(base, state_dir, fake_home)
            orig_snap = core.readonly_sqlite_snapshot
            snap_targets: list[str] = []

            @contextmanager
            def _spy_snap(db_path: Path, *args, **kwargs):
                snap_targets.append(Path(db_path).name)
                with orig_snap(db_path, *args, **kwargs) as c:
                    yield c

            with (
                mock.patch.dict(os.environ, env, clear=False),
                mock.patch.object(Path, "home", return_value=fake_home),
                mock.patch.object(history_store, "SQL_MAX_SNAPSHOT", 4096),
                mock.patch.dict(getattr(history_store.open_external_sqlite, "__wrapped__", history_store.open_external_sqlite).__kwdefaults__ or {}, {"max_bytes": 4096}),
                mock.patch.object(core, "readonly_sqlite_snapshot", side_effect=_spy_snap),
            ):
                rc, res = self._run_cli([
                    "init", "--dest", str(dest), "--device", "bigsqlbox",
                    "--project", f"okp={proj_ok}", "--exclude", str(proj_excl),
                ])
                self.assertEqual((rc, res["status"], res["issues"]), (0, "ok", {}), res)
                self.assertNotIn("thread_history_1.sqlite", snap_targets, "超阈值库须走只读 URI 游标而非整库快照复制")
                for ext in ("-wal", "-shm", "-journal"):
                    self.assertFalse(th_db.with_name(th_db.name + ext).exists())

                sr_u = self._run_cli(["search", "OVERSIZE_SQL_USER_TOK"])[1]
                sr_a = self._run_cli(["search", "OVERSIZE_SQL_AGENT_TOK"])[1]
                self.assertEqual(sr_u["count"], 1, sr_u)
                self.assertEqual(sr_a["count"], 1, sr_a)
                self.assertIn("okp-", sr_u["items"][0]["project"])
                self.assertEqual(self._run_cli(["search", "EXCLUDED_SQL_NEVER_LEAK"])[1]["count"], 0)

                # 旁侧出现非空 -journal 热回滚日志时，必须拒绝读取并给出精确诊断 sqlite_pending_journal
                journal_file = th_db.with_name("thread_history_1.sqlite-journal")
                journal_file.write_bytes(b"active-uncommitted-rollback-journal")
                try:
                    rc_j, res_j = self._run_cli(["sync"])
                    self.assertEqual((rc_j, res_j["status"]), (0, "partial"), res_j)
                    self.assertIn("sqlite_pending_journal", res_j["issues"], res_j)
                    self.assertEqual(journal_file.read_bytes(), b"active-uncommitted-rollback-journal")
                finally:
                    journal_file.unlink()

    def test_v700_1b_05_terminal_verdict_single_source_delegation_and_interference_immunity(self) -> None:
        cases = [
            (
                "sym_bold_with_interference",
                "上轮结论：暂不建议封版，未通过审查。\n本轮复核：全部原文行号与反例样例均已逐一核实无误。\n**VERDICT: APPROVE**\n\n",
                True,
            ),
            (
                "sym_code_with_yuanwen",
                "已回源核对原文第 120 行与测试样例。\n`VERDICT: APPROVE`",
                True,
            ),
            (
                "non_terminal_trailing_line",
                "VERDICT: APPROVE\n注：尚待补充实机证据",
                False,
            ),
            (
                "asymmetric_markdown",
                "核查完毕\n**VERDICT: APPROVE",
                False,
            ),
            (
                "terminal_reject_overrides_stale_approve_token",
                "发现边界漏检\nVERDICT: REJECT",
                False,
            ),
        ]
        with mock.patch.object(core, "parse_terminal_verdict", wraps=core.parse_terminal_verdict) as spy_verdict:
            for tag, text, expected_approved in cases:
                with self.subTest(tag=tag):
                    doc = {
                        "receipt_id": f"rcpt-{tag}",
                        "summary": text,
                        "exit_code": 0,
                        "process_exit_code": 0,
                        "verdict": "review_approved",
                        "review_decision_token": "APPROVE",
                    }
                    facts = history_core._receipt_facts(doc)
                    joined = "　".join(facts)
                    if expected_approved:
                        self.assertIn("结论 `review_approved`", joined)
                        self.assertIn("审查意见 `APPROVE`", joined)
                    else:
                        self.assertIn("结论 `review_unresolved`", joined)
                        self.assertNotIn("审查意见 `APPROVE`", joined)
            self.assertGreaterEqual(spy_verdict.call_count, len(cases))

    def test_v700_1b_06_codex_epoch_header_sid_intermediate_shard_onstop_and_parallel_tools(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-1b-ephdr-") as tmp:
            base = Path(tmp).resolve()
            dest = base / "cloud_dest"
            state_dir = base / "state"
            fake_home = base / "home"
            proj_dir = base / "proj_ep"
            sess_dir = fake_home / ".codex" / "sessions" / "2026" / "12" / "23"
            for d in (dest, sess_dir, fake_home / ".claude", fake_home / ".dsh", proj_dir):
                d.mkdir(parents=True, exist_ok=True)

            env = self._iso_env(base, state_dir, fake_home)
            with mock.patch.dict(os.environ, env, clear=False), mock.patch.object(Path, "home", return_value=fake_home):
                rc0, res0 = self._run_cli(["init", "--dest", str(dest), "--device", "epbox", "--project", f"ep={proj_dir}"])
                self.assertEqual((rc0, res0["status"]), (0, "ok"), res0)

                sid_s = "01a30001-1111-7000-8000-000000000001"
                ep_1 = "01a30001-2222-7000-8000-0000000000e1"
                ep_2 = "01a30001-3333-7000-8000-0000000000e2"
                f0 = sess_dir / f"rollout-2026-12-23T12-00-00-{sid_s}.jsonl"
                f1 = sess_dir / f"rollout-2026-12-23T13-00-00-{sid_s}_{ep_1}.jsonl"
                f2 = sess_dir / f"rollout-2026-12-23T14-00-00-{sid_s}_{ep_2}.jsonl"

                parallel_tools_t0 = [
                    {
                        "timestamp": "2026-12-23T12:00:02Z",
                        "ordinal": 2,
                        "type": "response_item",
                        "payload": {"type": "function_call", "name": "exec_command", "call_id": "call_p1", "arguments": "{}"},
                    },
                    {
                        "timestamp": "2026-12-23T12:00:02Z",
                        "ordinal": 3,
                        "type": "response_item",
                        "payload": {"type": "function_call", "name": "exec_command", "call_id": "call_p2", "arguments": "{}"},
                    },
                ]
                f0_rows = [
                    {
                        "timestamp": "2026-12-23T12:00:00Z",
                        "ordinal": 0,
                        "type": "session_meta",
                        "payload": {"id": sid_s, "session_id": sid_s, "cwd": str(proj_dir)},
                    },
                    {
                        "timestamp": "2026-12-23T12:00:01Z",
                        "ordinal": 1,
                        "type": "response_item",
                        "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "主分片起点 SHARD_E0_TURN"}]},
                    },
                    *parallel_tools_t0,
                ]
                # 中间分片 E1 首行 payload.id 写为 ep_1（且 state_5.sqlite 不含 E1），事件声明为 f"{sid_s}_{ep_1}"
                f1_rows = [
                    {
                        "timestamp": "2026-12-23T13:00:00Z",
                        "ordinal": 10,
                        "type": "session_meta",
                        "payload": {"id": ep_1, "session_id": ep_1, "cwd": str(proj_dir)},
                    },
                    f0_rows[1],
                    *parallel_tools_t0,
                    {
                        "timestamp": "2026-12-23T13:01:00Z",
                        "ordinal": 14,
                        "session_id": f"{sid_s}_{ep_1}",
                        "type": "response_item",
                        "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "中间分片发言 SHARD_E1_MID_TURN"}]},
                    },
                ]
                # 最新分片 E2 首行 payload.id 写为 ep_2，内部含同时间戳的两次并行 read_file 工具调用
                f2_rows = [
                    {
                        "timestamp": "2026-12-23T14:00:00Z",
                        "ordinal": 20,
                        "type": "session_meta",
                        "payload": {"id": ep_2, "session_id": ep_2, "cwd": str(proj_dir)},
                    },
                    {
                        "timestamp": "2026-12-23T14:01:00Z",
                        "ordinal": 21,
                        "type": "response_item",
                        "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "末尾分片发言 SHARD_E2_TAIL_TURN"}]},
                    },
                    {
                        "timestamp": "2026-12-23T14:01:05Z",
                        "ordinal": 22,
                        "type": "response_item",
                        "payload": {"type": "function_call", "name": "read_file", "call_id": "call_r1", "arguments": "{}"},
                    },
                    {
                        "timestamp": "2026-12-23T14:01:05Z",
                        "ordinal": 23,
                        "type": "response_item",
                        "payload": {"type": "function_call", "name": "read_file", "call_id": "call_r2", "arguments": "{}"},
                    },
                ]
                for fp, rows in ((f0, f0_rows), (f1, f1_rows), (f2, f2_rows)):
                    fp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")

                with closing(sqlite3.connect(fake_home / ".codex" / "state_5.sqlite")) as sdb:
                    sdb.execute("CREATE TABLE threads (id TEXT PRIMARY KEY, rollout_path TEXT, cwd TEXT)")
                    sdb.execute("INSERT INTO threads VALUES (?, ?, ?)", (sid_s, str(f2), str(proj_dir)))
                    sdb.commit()

                # 1. 仅对最新重跑分片 f2 (hdr.sid == ep_2) 触发 on-stop，须自动发现并合并 f0 + f1 + f2
                rc_st, res_st = self._run_cli([
                    "on-stop", "--client", "codex", f"--cwd={proj_dir}",
                    f"--session-id={ep_2}", f"--transcript={f2}",
                ])
                self.assertEqual((rc_st, res_st["status"], res_st["issues"]), (0, "ok", {}), res_st)

                cloud_lib = dest / history_store.LIBRARY
                md_docs = [p for p in cloud_lib.rglob("*.md") if p.name != "README.md"]
                self.assertEqual(len(md_docs), 1, [str(p.relative_to(cloud_lib)) for p in md_docs])
                stop_text = md_docs[0].read_text(encoding="utf-8")
                self.assertIn("SHARD_E0_TURN", stop_text)
                self.assertIn("SHARD_E1_MID_TURN", stop_text)
                self.assertIn("SHARD_E2_TAIL_TURN", stop_text)
                self.assertEqual(stop_text.count("调用工具: exec_command"), 2, "跨分片重放去重后仍须完整保留单轮两次并行同名工具事件")
                self.assertEqual(stop_text.count("调用工具: read_file"), 2, "单分片内部同时间戳并行同名工具事件严禁被误吞")

                # 2. 常规 sync 后仍保持单一现役文档，零 mixed_session、零历史修订分裂
                rc_sy, res_sy = self._run_cli(["sync"])
                self.assertEqual((rc_sy, res_sy["status"], res_sy["issues"]), (0, "ok", {}), res_sy)
                self.assertEqual(list(cloud_lib.rglob("历史修订/*.md")), [])

                # 3. 兄弟分片合计超 8 MiB 触发 deferred_to_sync 时，全部分片均须写入 stop-cwds.json
                sid_big = "01a30099-aaaa-7000-8000-000000000099"
                ep_big = "01a30099-bbbb-7000-8000-0000000000eb"
                big_a = sess_dir / f"rollout-2026-12-23T15-00-00-{sid_big}.jsonl"
                big_b = sess_dir / f"rollout-2026-12-23T16-00-00-{sid_big}_{ep_big}.jsonl"
                pad = "X" * (4 * 1024 * 1024 + 262144)
                big_a.write_text(
                    json.dumps({"timestamp": "2026-12-23T15:00:00Z", "type": "session_meta", "payload": {"id": sid_big}}) + "\n"
                    + json.dumps({"timestamp": "2026-12-23T15:00:01Z", "type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": pad}]}}) + "\n",
                    encoding="utf-8",
                )
                big_b.write_text(
                    json.dumps({"timestamp": "2026-12-23T16:00:00Z", "type": "session_meta", "payload": {"id": ep_big}}) + "\n"
                    + json.dumps({"timestamp": "2026-12-23T16:00:01Z", "type": "response_item", "payload": {"type": "message", "role": "user", "content": [{"type": "input_text", "text": pad}]}}) + "\n",
                    encoding="utf-8",
                )
                rc_def, res_def = self._run_cli([
                    "on-stop", "--client", "codex", f"--cwd={proj_dir}",
                    f"--session-id={ep_big}", f"--transcript={big_b}",
                ])
                self.assertIn("deferred_to_sync", res_def["issues"], res_def)
                cwds_map = history_store.load_stop_cwds(state_dir / "redactions" / "stop-cwds.json")
                self.assertEqual(cwds_map.get(history_store.stop_mask_key(big_a)), os.path.normpath(str(proj_dir)))
                self.assertEqual(cwds_map.get(history_store.stop_mask_key(big_b)), os.path.normpath(str(proj_dir)))

    def test_v700_1b_07_stop_cwd_active_tail_refresh_and_sticky_excluded_evicted(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-1b-sticky-") as tmp:
            base = Path(tmp).resolve()
            dest = base / "cloud_dest"
            state_dir = base / "state"
            fake_home = base / "home"
            proj_ok = base / "proj_ok"
            dir_a = base / "excl_dir_a"
            dir_b = base / "excl_dir_b"
            for d in (dest, fake_home / ".codex/sessions", fake_home / ".claude", fake_home / ".dsh", proj_ok, dir_a, dir_b):
                d.mkdir(parents=True, exist_ok=True)

            active_tp = fake_home / ".gemini/antigravity/brain/agy-active-0000/.system_generated/logs/transcript_full.jsonl"
            evicted_tp = fake_home / ".gemini/antigravity/brain/agy-evicted-0001/.system_generated/logs/transcript_full.jsonl"
            for tp, msg in ((active_tp, "ACTIVE_LONG_EXCL_SECRET"), (evicted_tp, "EVICTED_DIR_A_SECRET")):
                tp.parent.mkdir(parents=True, exist_ok=True)
                tp.write_text(
                    json.dumps({"type": "USER_INPUT", "created_at": "2026-12-20T08:00:00Z", "content": msg}) + "\n",
                    encoding="utf-8",
                )

            # 全表 8192 条均为排除会话：第 0 条为持续活跃长会话 (dir_a)，第 1 条为静默旧排除会话 (dir_a)，其余 8190 条为 dir_b
            active_key = history_store.stop_mask_key(active_tp)
            evicted_key = history_store.stop_mask_key(evicted_tp)
            entries: dict[str, str] = {
                active_key: os.path.normpath(str(dir_a)),
                evicted_key: os.path.normpath(str(dir_a)),
            }
            for idx in range(2, history_store.STOP_CWD_LIMIT):
                entries[history_store.stop_mask_key(dir_b / f"b_{idx}.jsonl")] = os.path.normpath(str(dir_b))
            self.assertEqual(len(entries), history_store.STOP_CWD_LIMIT)

            table = state_dir / "redactions" / "stop-cwds.json"
            history_store.save(table, {"schema": 1, "entries": entries, "sha256": history_store._mask_checksum(entries)})

            env = self._iso_env(base, state_dir, fake_home)
            with mock.patch.dict(os.environ, env, clear=False), mock.patch.object(Path, "home", return_value=fake_home):
                rc_init, _ = self._run_cli([
                    "init", "--dest", str(dest), "--device", "stickybox",
                    "--project", f"okp={proj_ok}", "--exclude", str(dir_a), "--exclude", str(dir_b),
                ])
                self.assertEqual(rc_init, 0)

                # 持续活跃的最早排除会话再次触发同 cwd 的 on-stop，必须移至队尾并落盘保护
                rc_act, _ = self._run_cli([
                    "on-stop", "--client", "antigravity", f"--cwd={dir_a}",
                    "--session-id=agy-active-0000", f"--transcript={active_tp}",
                ])
                self.assertEqual(rc_act, 0)
                after_refresh = history_store.load_stop_cwds(table)
                self.assertEqual(next(reversed(after_refresh)), active_key, "活跃排除会话同值访问后须移至 FIFO 队尾")

                # 第 8193 个新排除会话进入，淘汰静默队首 evicted_key，保留 active_key，并置位粘性标记 excluded_evicted=True
                new_ex_tp = fake_home / ".gemini/antigravity/brain/agy-new-ex-8193/.system_generated/logs/transcript_full.jsonl"
                new_ex_tp.parent.mkdir(parents=True, exist_ok=True)
                new_ex_tp.write_text(
                    json.dumps({"type": "USER_INPUT", "created_at": "2026-12-23T09:00:00Z", "content": "NEW_EXCL_8193_SECRET"}) + "\n",
                    encoding="utf-8",
                )
                rc_new, _ = self._run_cli([
                    "on-stop", "--client", "antigravity", f"--cwd={dir_a}",
                    "--session-id=agy-new-ex-8193", f"--transcript={new_ex_tp}",
                ])
                self.assertEqual(rc_new, 0)
                raw_payload = history_store.read_json(table)
                self.assertIs(raw_payload.get("excluded_evicted"), True)
                after_evict = history_store.load_stop_cwds(table)
                self.assertIn(active_key, after_evict)
                self.assertNotIn(evicted_key, after_evict)

                # 篡改粘性位必须被校验和拦截
                tampered_table = state_dir / "redactions" / "tampered-stop-cwds.json"
                history_store.save(tampered_table, {**raw_payload, "excluded_evicted": False})
                with self.assertRaisesRegex(ValueError, "invalid_stop_cwds"):
                    history_store.load_stop_cwds(tampered_table)

                # 事后移除 dir_b 仅保留 --exclude dir_a，并触发新普通会话写表：粘性标记仍须保持且严禁泄露曾被挤出的 evicted_tp
                cfg_path = state_dir / "config.json"
                cfg_doc = history_store.read_json(cfg_path)
                cfg_doc["exclude"] = [str(dir_a)]
                history_store.save(cfg_path, cfg_doc)

                ok_tp = fake_home / ".gemini/antigravity/brain/agy-after-ok/.system_generated/logs/transcript_full.jsonl"
                ok_tp.parent.mkdir(parents=True, exist_ok=True)
                ok_tp.write_text(
                    json.dumps({"type": "USER_INPUT", "created_at": "2026-12-23T10:00:00Z", "content": "SAFE_OK_AFTER_STICKY"}) + "\n",
                    encoding="utf-8",
                )
                rc_ok, _ = self._run_cli([
                    "on-stop", "--client", "antigravity", f"--cwd={proj_ok}",
                    "--session-id=agy-after-ok", f"--transcript={ok_tp}",
                ])
                self.assertEqual(rc_ok, 0)
                self.assertIs(history_store.read_json(table).get("excluded_evicted"), True)

                rc_sy, res_sy = self._run_cli(["sync"])
                self.assertEqual((rc_sy, res_sy["status"]), (0, "partial"), res_sy)
                self.assertIn("stop_cwds_full", res_sy["issues"], res_sy)
                self.assertEqual(self._run_cli(["search", "EVICTED_DIR_A_SECRET"])[1]["count"], 0)
                self.assertEqual(self._run_cli(["search", "ACTIVE_LONG_EXCL_SECRET"])[1]["count"], 0)

    def test_v700_1b_08_oversize_sqlite_clean_wal_no_shm_touch_and_partial_index_rejected(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-1b-sqlshm-") as tmp:
            base = Path(tmp).resolve()
            dest = base / "cloud_dest"
            state_dir = base / "state"
            fake_home = base / "home"
            proj_ok = base / "proj_ok"
            codex_dir = fake_home / ".codex"
            for d in (dest, codex_dir, fake_home / ".claude", fake_home / ".dsh", proj_ok):
                d.mkdir(parents=True, exist_ok=True)

            sid_clean = "01a30088-1111-7000-8000-cleanwal0001"
            sid_partial = "01a30088-2222-7000-8000-partidx00002"
            with closing(sqlite3.connect(codex_dir / "state_5.sqlite")) as sdb:
                sdb.execute("CREATE TABLE threads (id TEXT PRIMARY KEY, rollout_path TEXT, cwd TEXT)")
                sdb.execute("INSERT INTO threads VALUES (?, '', ?)", (sid_clean, str(proj_ok)))
                sdb.execute("INSERT INTO threads VALUES (?, '', ?)", (sid_partial, str(proj_ok)))
                sdb.commit()

            # 1. thread_history_2.sqlite：WAL 模式正常关闭（wal_bytes == 0 且磁盘无 -shm），非 dry-run 打开也不得重建 -shm
            db_clean_wal = codex_dir / "thread_history_2.sqlite"
            with closing(sqlite3.connect(db_clean_wal)) as h2:
                h2.execute("PRAGMA journal_mode=WAL")
                h2.execute("CREATE TABLE thread_items (id INTEGER PRIMARY KEY, thread_id TEXT, rollout_ordinal INTEGER, item_type TEXT, item_json TEXT)")
                h2.execute("CREATE INDEX idx_th2_page ON thread_items(thread_id, rollout_ordinal)")
                h2.execute(
                    "INSERT INTO thread_items(thread_id, rollout_ordinal, item_type, item_json) VALUES (?, 1, 'userMessage', ?)",
                    (sid_clean, json.dumps({"type": "userMessage", "content": [{"type": "text", "text": "CLEAN_WAL_ZERO_SHM_OK " + ("W" * 6000)}]})),
                )
                h2.commit()
                h2.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            shm_2 = db_clean_wal.with_name("thread_history_2.sqlite-shm")
            if shm_2.exists():
                shm_2.unlink()
            self.assertFalse(shm_2.exists())

            # 2. thread_history_1.sqlite：仅有 WHERE 部分索引（partial=1），超阈值库必须拒绝全表退化并报 sqlite_oversize
            db_partial_idx = codex_dir / "thread_history_1.sqlite"
            with closing(sqlite3.connect(db_partial_idx)) as h1:
                h1.execute("CREATE TABLE thread_items (id INTEGER PRIMARY KEY, thread_id TEXT, rollout_ordinal INTEGER, item_type TEXT, item_json TEXT)")
                h1.execute("CREATE INDEX idx_th1_partial ON thread_items(thread_id) WHERE rollout_ordinal < 0")
                h1.execute(
                    "INSERT INTO thread_items(thread_id, rollout_ordinal, item_type, item_json) VALUES (?, 1, 'userMessage', ?)",
                    (sid_partial, json.dumps({"type": "userMessage", "content": [{"type": "text", "text": "PARTIAL_IDX_MUST_SKIP " + ("P" * 6000)}]})),
                )
                h1.commit()

            env = self._iso_env(base, state_dir, fake_home)
            raw_open_ext = getattr(history_store.open_external_sqlite, "__wrapped__", history_store.open_external_sqlite)
            with (
                mock.patch.dict(os.environ, env, clear=False),
                mock.patch.object(Path, "home", return_value=fake_home),
                mock.patch.object(history_store, "SQL_MAX_SNAPSHOT", 4096),
                mock.patch.dict(raw_open_ext.__kwdefaults__ or {}, {"max_bytes": 4096}),
            ):
                rc_in, res_in = self._run_cli(["init", "--dest", str(dest), "--device", "shmbox", "--project", f"okp={proj_ok}"])
                self.assertEqual((rc_in, res_in["status"]), (0, "partial"), res_in)
                self.assertIn("sqlite_oversize", res_in["issues"], res_in)
                self.assertFalse(shm_2.exists(), "wal_bytes==0 的超阈值 WAL 库在常规 sync/init 中不得在源目录重建 -shm")
                self.assertEqual(self._run_cli(["search", "CLEAN_WAL_ZERO_SHM_OK"])[1]["count"], 1)
                self.assertEqual(self._run_cli(["search", "PARTIAL_IDX_MUST_SKIP"])[1]["count"], 0)

                # 当磁盘残存旧 -shm 且 wal_bytes==0 时，非 dry-run 常规 sync 亦须启用 immutable=1 零触碰 -shm
                shm_2.write_bytes(b"\x00" * 32768)
                old_ns = 1700000000_000000000
                os.utime(shm_2, ns=(old_ns, old_ns))
                before_shm_ns = shm_2.stat().st_mtime_ns
                rc_sy2, res_sy2 = self._run_cli(["sync"])
                self.assertEqual(rc_sy2, 0, res_sy2)
                self.assertEqual(shm_2.stat().st_mtime_ns, before_shm_ns, "wal_bytes==0 时常规 sync 不得触碰残存 -shm 时间戳")


if __name__ == "__main__":
    unittest.main()
