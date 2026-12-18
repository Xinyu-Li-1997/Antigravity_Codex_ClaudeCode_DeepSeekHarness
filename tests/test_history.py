# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""独立轻量 Google Drive 私人历史归档（Python 3.14 compression.zstd / SQLite FTS5 / 定时任务升级）测试。"""

from __future__ import annotations

import errno
import hashlib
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
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from runtime.l0_core import core
from runtime.history import cae_history, history_core, history_schedule, history_store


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
                    f"# codex 会话 {vol_key}\n\n项目 `{proj_id}`　设备 `box`　环境 `win`\n\n## 2026-12-15T10:00:00Z　用户\n\n十五日最新收口。\n",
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

            # 3. B3-03：同项目/设备/客户端下篡改 doc_meta.logical_key 合并两场无关会话必须 fail-closed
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

                    # 字节漂移的跨客户端脚本 => needs_upgrade=True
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

                # 2. Linux systemd-user 路径：软链解释器 + 跨客户端同字节脚本 => needs_upgrade=False；漂移或单元改动 => True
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

                    # 字节漂移脚本 => needs_upgrade=True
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


if __name__ == "__main__":
    unittest.main()
