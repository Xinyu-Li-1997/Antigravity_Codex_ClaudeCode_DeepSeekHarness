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
import unittest
from compression import zstd
from contextlib import redirect_stdout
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


if __name__ == "__main__":
    unittest.main()
