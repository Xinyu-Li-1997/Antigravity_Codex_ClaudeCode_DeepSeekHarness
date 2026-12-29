# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""L0 安全底座、红队边缘样例集与三大跨模块冻结契约单元测试。"""
from __future__ import annotations
import argparse
import ast
import contextlib
import ctypes
import json
import os
import shutil
import sqlite3
import stat
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock
REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
from runtime.l0_core import core
EDGE_CASES_FIXTURE = REPO_ROOT / "tests" / "fixtures" / "l0" / "edge_cases.json"
PLATFORM_SKIP_ALLOWLIST: frozenset[str] = frozenset({"test_posix_flock_unlink_race"})

class TestL0Core(unittest.TestCase):
    def _platform_skip(self, reason: str) -> None:
        self.assertIn(self._testMethodName, PLATFORM_SKIP_ALLOWLIST, f"禁止无白名单 skipTest: {self._testMethodName}")
        self.skipTest(reason)

    def test_no_unallowlisted_skiptest_in_module(self) -> None:
        tree = ast.parse(Path(__file__).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"):
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Attribute) and sub.attr == "skipTest":
                        self.fail(f"{node.name} 直接调用了 skipTest，必须通过 _platform_skip 受白名单管控")

    def test_edge_cases_fixture_path_validation(self) -> None:
        fixture = json.loads(EDGE_CASES_FIXTURE.read_text(encoding="utf-8"))
        cases = fixture["path_validation"]
        self.assertEqual(len(cases), 22)
        with tempfile.TemporaryDirectory(prefix="test-l0-path-fx-") as tmp:
            root = Path(tmp).resolve()
            for case in cases:
                cid = case["id"]
                raw = case["input_path"]
                expected = case["expected_valid"]
                with self.subTest(case_id=cid, vector=case["attack_vector"]):
                    if "segment_length" in case:
                        self.assertEqual(len(raw), case["segment_length"])
                    if "total_length" in case:
                        self.assertEqual(len(raw), case["total_length"])
                    self.assertEqual(core.is_safe_path_string(raw), expected)
                    self.assertEqual(core.is_safe_path_string(Path(raw)), expected)
                    self.assertEqual(core.is_safe_local_path(Path(raw)), expected)
                    if ":" not in raw:
                        joined_str = f"{root}{os.sep}{raw}"
                        self.assertEqual(core.is_safe_path_string(joined_str), expected)
                        self.assertEqual(core.is_safe_local_path(Path(joined_str)), expected)
                    if not expected:
                        self.assertTrue(core.is_reparse_or_link(Path(raw)))
                        with self.assertRaises(ValueError):
                            core.read_bounded_bytes(Path(raw), 64)
                        with self.assertRaises(ValueError):
                            core.atomic_write_bytes(Path(raw), b"blocked")
            # 补充验证：空串、拉丁上标保留设备、CONIN$/CONOUT$/CLOCK$、设备/UNC 前缀与无跳变 \\?\ 命名空间
            extra_rejected = [
                "",
                "   ",
                "..",
                "cases/../Claim.lean",
                "COM\xb9",
                "COM\xb2.txt",
                "cases/com\xb3/a.lean",
                "LPT\xb9",
                "lpt\xb2.log",
                "LPT\xb3.lean.bak",
                "CONIN$",
                "CONOUT$.txt",
                "CLOCK$",
                "AUX .txt",
                r"\\.\CON",
                r"//./NUL",
                r"\\?\UNC\server\share\a.txt",
                r"\\?\GLOBALROOT\Device\HarddiskVolume1",
                r"\\?\C:",
                r"\\?\C:relative.txt",
                r"\\?\C:\alpha\..\beta\a.txt",
                r"\??\C:\Windows\win.ini",
            ]
            for bad in extra_rejected:
                with self.subTest(extra_bad=repr(bad)):
                    self.assertFalse(core.is_safe_path_string(bad))
                    self.assertFalse(core.is_safe_local_path(bad))  # type: ignore[arg-type]
                    if bad != "":
                        self.assertFalse(core.is_safe_local_path(Path(bad)))
            self.assertTrue(core.is_safe_path_string("."))
            self.assertTrue(core.is_safe_path_string(".cae/project_anchors.md"))
            short_f = root / "short.txt"
            short_f.write_text("ok", encoding="utf-8")
            if os.name == "nt":
                # 短路径 (< 240) 与长路径 (>= 260) 统一转换为 \\?\X:\...，彻底消除 240 字符阈值跳变
                self.assertLess(len(str(short_f)), 200)
                self.assertTrue(str(core.win_fs_path(short_f)).startswith("\\\\?\\"))
                ext_short = Path("\\\\?\\" + os.path.normpath(str(short_f)))
                self.assertEqual(core.strip_win_extended_drive(ext_short), short_f)
                self.assertTrue(core.is_safe_local_path(ext_short))
            else:
                # POSIX 跨平台模拟合法 Windows 盘符路径正向通过，但严防 CWD 同名 'D:' 实体目录/软链绕过及词法越界
                self.assertTrue(core.is_safe_local_path(Path("D:/ug_sim_root/agy/plugins/user-guard")))
                self.assertFalse(core.is_reparse_or_link(Path("D:/ug_sim_root/agy/plugins/user-guard")))
                with mock.patch.object(core.os, "open", side_effect=AssertionError("禁止在 POSIX 打开模拟盘符路径")):
                    with self.assertRaises(FileNotFoundError):
                        core.read_bounded_bytes(Path("D:/nonexistent.txt"), 64)
                    self.assertIsNone(core.read_bounded_first_line(Path("D:/nonexistent.txt")))
                for bad_win_sim in (
                    Path("D:/ug_sim_root/../escape"),
                    Path("D:/ug_sim_root/file.txt:ads"),
                    Path("D:/ug_sim_root/CON/a.txt"),
                    Path("D:/ug_sim_root/trailing. /a.txt"),
                    Path("/tmp/D:/ug_sim_root"),
                ):
                    self.assertFalse(core.is_safe_local_path(bad_win_sim), str(bad_win_sim))
                    self.assertTrue(core.is_reparse_or_link(bad_win_sim), str(bad_win_sim))
                plain_cwd = root / "posix_drive_plain_cwd"
                (plain_cwd / "D:").mkdir(parents=True, exist_ok=True)
                (plain_cwd / "D:" / "short.txt").write_text("untrusted_entity", encoding="utf-8")
                decoy_cwd = root / "posix_drive_symlink_cwd"
                decoy_cwd.mkdir(parents=True, exist_ok=True)
                (decoy_cwd / "D:").symlink_to(root)
                old_cwd = os.getcwd()
                try:
                    for unsafe_cwd in (plain_cwd, decoy_cwd):
                        os.chdir(unsafe_cwd)
                        self.assertFalse(core.is_safe_local_path(Path("D:/short.txt")))
                        self.assertFalse(core.is_safe_local_path(Path(r"D:\short.txt")))
                        self.assertTrue(core.is_reparse_or_link(Path("D:/short.txt")))
                        self.assertTrue(core.is_reparse_or_link(Path(r"D:\short.txt")))
                        with self.assertRaises(ValueError):
                            core.read_bounded_bytes(Path("D:/short.txt"), 64)
                        self.assertIsNone(core.read_bounded_first_line(Path("D:/short.txt")))
                finally:
                    os.chdir(old_cwd)

    def test_edge_cases_fixture_extract_trailing_json_object(self) -> None:
        fixture = json.loads(EDGE_CASES_FIXTURE.read_text(encoding="utf-8"))
        cases = fixture["extract_trailing_json_object"]
        self.assertEqual(len(cases), 6)
        for case in cases:
            with self.subTest(case_id=case["id"], vector=case["attack_vector"]):
                got = core.extract_trailing_json_object(case["raw_output"])
                self.assertEqual(got, case["expected_extracted"])
        # 正向多行 JSONL 前缀、纯粹 JSON、深层截断与防退化线性扫描
        self.assertEqual(core.extract_trailing_json_object('{"ok": true, "n": 1}'), {"ok": True, "n": 1})
        self.assertEqual(
            core.extract_trailing_json_object('{"step": 1}\n[info] [1, 2, 3]\n{"final": "done", "rc": 0}\n'),
            {"final": "done", "rc": 0},
        )
        self.assertIsNone(core.extract_trailing_json_object('[{"a": [1, {"b": {"c": 2}'))
        self.assertIsNone(core.extract_trailing_json_object(""))
        self.assertIsNone(core.extract_trailing_json_object("   "))
        t0 = time.monotonic()
        linear_res = core.extract_trailing_json_object(("[" * 8000) + "not_json\n" + '{"fast": true}')
        self.assertEqual(linear_res, {"fast": True})
        self.assertLess(time.monotonic() - t0, 1.0)

    def test_edge_cases_fixture_project_anchors_parsing(self) -> None:
        fixture = json.loads(EDGE_CASES_FIXTURE.read_text(encoding="utf-8"))
        cases = fixture["project_anchors_parsing"]
        self.assertEqual(len(cases), 6)
        for case in cases:
            with self.subTest(case_id=case["id"], vector=case["attack_vector"]):
                parsed = core.parse_project_anchors(case["markdown_content"])
                self.assertEqual(parsed["valid"], case["expected_valid"])
                self.assertEqual(parsed["h2_headings"], case["expected_h2_sections"])
                self.assertEqual(parsed["modeling_premise_items"], case["expected_modeling_premises"])
        # 完整四节课题基准文件（双向覆盖新默认通用四节标题与旧版四节标题，含 Frontmatter、尾闭合井号、NBSP 排除、引用块/HTML 注释/缩进伪标题与 GFM 表）
        heading_sets = (
            ("required", list(core.REQUIRED_ANCHOR_HEADINGS)),
            ("legacy", list(core.LEGACY_ANCHOR_HEADINGS)),
        )
        for expected_kind, h_set in heading_sets:
            with self.subTest(headings=h_set[0], kind=expected_kind):
                full_md = "\n".join([
                    "---",
                    "active_batch_id: BATCH-2026-12-V8",
                    "last_reorganized_at: 2026-12-25T08:00:00Z",
                    "---",
                    "",
                    "# 课题基准文件 ##",
                    "",
                    f"## {h_set[0]} ###   ",
                    "- 守恒域假设: 有限控制体通量可加",
                    "```inline_triple_backtick_not_a_fence```",
                    "",
                    "    ## 4 空格缩进代码块内伪标题",
                    "    - FAKE_INDENTED_ITEM: ignored",
                    "",
                    "##\u00a0不换行空格非标准ATX标题不应拆节",
                    "",
                    "| 假设键 | 约束值 |",
                    "| --- | --- |",
                    "| `mach_regime` | low_mach |",
                    "",
                    f"## {h_set[1]}",
                    "- 当前批次：`BATCH-2026-12-V8`",
                    "",
                    f"## {h_set[2]}   ####",
                    "- 待定时间步长系数 `cfl_pending`",
                    "> ## 引用块伪标题",
                    "<!--",
                    "## HTML 多行注释伪标题",
                    "-->",
                    "",
                    f"## {h_set[3]}",
                    "- 否决非守恒线性外推方案 R1",
                ])
                res = core.parse_project_anchors(full_md)
                self.assertTrue(res["valid"])
                self.assertFalse(res["unclosed_fence"])
                self.assertEqual(res["active_batch_id"], "BATCH-2026-12-V8")
                self.assertEqual(res["last_reorganized_at"], "2026-12-25T08:00:00Z")
                self.assertEqual(res["frontmatter_end_line"], 4)
                self.assertEqual(res["frontmatter_errors"], [])
                self.assertEqual(res["h1_lines"], [6])
                self.assertEqual(res["h2_headings"], h_set)
                self.assertEqual(res["heading_set_kind"], expected_kind)
                self.assertEqual(res["modeling_premise_items"], ["守恒域假设: 有限控制体通量可加"])
                self.assertEqual(res["modeling_premises"], {"守恒域假设": "有限控制体通量可加", "mach_regime": "low_mach"})
                self.assertEqual(res["pending_parameters"], ["待定时间步长系数 `cfl_pending`"])
                self.assertEqual(res["rejected_branches"], ["否决非守恒线性外推方案 R1"])
        mixed_res = core.parse_project_anchors(
            f"## {core.REQUIRED_ANCHOR_HEADINGS[0]}\n- A\n## {core.LEGACY_ANCHOR_HEADINGS[1]}\n- B\n"
            f"## {core.REQUIRED_ANCHOR_HEADINGS[2]}\n- C\n## {core.REQUIRED_ANCHOR_HEADINGS[3]}\n- D\n"
        )
        self.assertTrue(mixed_res["valid"])
        self.assertIsNone(mixed_res["heading_set_kind"])
        unclosed_fm = core.parse_project_anchors("---\nactive_batch_id: B1\n## modeling_premises\n- P1\n")
        self.assertFalse(unclosed_fm["valid"])
        self.assertEqual(unclosed_fm["frontmatter_errors"][0]["code"], "ANCHOR_UNCLOSED_FRONTMATTER")

    def test_frozen_contracts_version_on_stop_and_receipt_constants(self) -> None:
        version_path = REPO_ROOT / "VERSION"
        self.assertEqual(version_path.read_bytes(), b"8.1.0\n")
        self.assertEqual(core.read_repo_version(), "8.1.0")
        self.assertEqual(core.read_repo_version(REPO_ROOT), "8.1.0")
        with tempfile.TemporaryDirectory(prefix="test-l0-ver-") as tmp:
            troot = Path(tmp)
            for bad_bytes in (b"", b"   \n", b"\xef\xbb\xbf8.0.0\n", b"8.0.0\n8.0.1\n", b"invalid_ver\n"):
                (troot / "VERSION").write_bytes(bad_bytes)
                with self.assertRaises(ValueError):
                    core.read_repo_version(troot)
            (troot / "VERSION").write_bytes(b"8.1.0-rc.1\n")
            self.assertEqual(core.read_repo_version(troot), "8.1.0-rc.1")
        self.assertEqual(core.ON_STOP_CLI_ARGS, ("on-stop", "--client", "--session-id", "--cwd", "--transcript-path"))
        self.assertEqual(core.PEER_EXIT_CODES, frozenset({0, 1, 2, 3, 4, 5, 124, 130}))
        self.assertEqual(
            core.SUBAGENT_RECEIPT_KEYS,
            (
                "schema_version",
                "client",
                "model",
                "preset",
                "status",
                "verdict",
                "review_decision_token",
                "compaction_detected",
                "peak_input_tokens",
                "exit_code",
                "process_exit_code",
                "error_code",
            ),
        )
        hist_script = REPO_ROOT / "runtime" / "history" / "cae_history.py"
        argv = core.build_on_stop_argv(
            sys.executable,
            hist_script,
            client="codex",
            session_id="-leading-dash-sid",
            cwd="",
            transcript_path="-leading-dash-tp.jsonl",
        )
        self.assertEqual(argv[:5], [sys.executable, "-I", "-B", "-X", "utf8"])
        self.assertEqual(tuple(tok.split("=", 1)[0] for tok in argv[6:]), core.ON_STOP_CLI_ARGS)
        p = argparse.ArgumentParser()
        sub = p.add_subparsers(dest="action", required=True)
        s = sub.add_parser("on-stop")
        s.add_argument("--client", required=True)
        s.add_argument("--session-id", default="")
        s.add_argument("--cwd", required=True)
        s.add_argument("--transcript-path", default="")
        ns = p.parse_args(argv[6:])
        self.assertEqual(ns.client, "codex")
        self.assertEqual(ns.session_id, "-leading-dash-sid")
        self.assertEqual(ns.cwd, "")
        self.assertEqual(ns.transcript_path, "-leading-dash-tp.jsonl")
        with self.assertRaises(ValueError):
            core.build_on_stop_argv(sys.executable, hist_script, client="codex", session_id="bad\x00id", cwd=".")

    def test_advisory_file_lock_anchor_83_short_path_and_post_lock_reverify(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test_l0_lock_long_directory_name_") as tmp:
            root = Path(tmp).resolve()
            env_patch = {"LOCALAPPDATA": str(root / "localappdata"), "XDG_STATE_HOME": str(root / "xdg_state")}
            with mock.patch.dict(os.environ, env_patch, clear=False):
                # 1. 永久锁锚点（解锁后永不删除 .lock）与并发互斥计数
                sub_dir = root / "sub_long_lock_holder"
                sub_dir.mkdir()
                lock_path = sub_dir / "item_anchor.lock"
                with core.advisory_file_lock(lock_path, timeout_sec=1.0):
                    self.assertTrue(lock_path.is_file())
                    with self.assertRaises(TimeoutError):
                        with core.advisory_file_lock(lock_path, timeout_sec=0.05):
                            pass
                self.assertTrue(lock_path.is_file(), "解锁后必须永久保留 .lock 锚点文件")
                # 2. Windows 8.3 短路径与完整长路径归一到同一把锁，消除双锁分裂
                if os.name == "nt":
                    buf = ctypes.create_unicode_buffer(512)
                    n = ctypes.windll.kernel32.GetShortPathNameW(str(sub_dir), buf, 512)
                    if n > 0:
                        short_dir = Path(buf.value)
                        short_lock = short_dir / "new_83_split_probe.lock"
                        long_lock = sub_dir / "new_83_split_probe.lock"
                        self.assertEqual(core._effective_lock_path(short_lock), core._effective_lock_path(long_lock))
                        with core.advisory_file_lock(long_lock, timeout_sec=1.0):
                            with self.assertRaises(TimeoutError):
                                with core.advisory_file_lock(short_lock, timeout_sec=0.05):
                                    pass
                # 3. 多线程并发争用零丢失
                race_lock = sub_dir / "race.lock"
                counter_file = sub_dir / "count.json"
                barrier = threading.Barrier(4)
                def _bump() -> None:
                    barrier.wait(timeout=2.0)
                    with core.advisory_file_lock(race_lock, timeout_sec=3.0):
                        cur = json.loads(counter_file.read_text(encoding="utf-8"))["n"] if counter_file.is_file() else 0
                        core.atomic_write_json(counter_file, {"n": cur + 1})
                with ThreadPoolExecutor(max_workers=4) as pool:
                    for fut in [pool.submit(_bump) for _ in range(4)]:
                        fut.result()
                self.assertEqual(json.loads(counter_file.read_text(encoding="utf-8"))["n"], 4)
                self.assertTrue(race_lock.is_file())
                # 4. 加锁后二次 fstat/lstat samestat 失配时立即解锁关闭旧 fd 并在 deadline 内重开重试成功
                reverify_lock = sub_dir / "reverify.lock"
                orig_samestat = os.path.samestat
                samestat_calls = {"n": 0}
                def _flaky_post_lock_samestat(s1, s2) -> bool:
                    samestat_calls["n"] += 1
                    # 第 1 次为加锁前校验（放行），第 2 次为首次加锁后校验（模拟被并发替换），后续重试放行
                    if samestat_calls["n"] == 2:
                        return False
                    return orig_samestat(s1, s2)
                with mock.patch.object(os.path, "samestat", side_effect=_flaky_post_lock_samestat):
                    with core.advisory_file_lock(reverify_lock, timeout_sec=1.0):
                        self.assertGreaterEqual(samestat_calls["n"], 4)
                # 若持续被替换直至超时，须抛 TimeoutError 且不泄漏句柄（后续仍可正常删除目录）
                with mock.patch.object(os.path, "samestat", return_value=False):
                    with self.assertRaises(TimeoutError):
                        with core.advisory_file_lock(reverify_lock, timeout_sec=0.05):
                            pass
                # 5. 硬链接锁文件拒绝（ValueError）与云盘锁路径本机重定向
                hl_a = sub_dir / "hl_a.lock"
                hl_b = sub_dir / "hl_b.lock"
                hl_a.write_bytes(b"")
                os.link(hl_a, hl_b)
                with self.assertRaises(ValueError):
                    with core.advisory_file_lock(hl_b, timeout_sec=0.2):
                        pass
                for folder in ("My Drive", "OneDrive - Lab", "我的云端硬盘"):
                    cloud_lock = root / folder / "proj" / "sync.lock"
                    self.assertTrue(core._is_cloud_sync_path(cloud_lock))
                    eff = core._effective_lock_path(cloud_lock)
                    self.assertTrue(str(eff).startswith(str(root / "localappdata" if os.name == "nt" else root / "xdg_state")))
                    self.assertFalse(cloud_lock.exists())

    def test_posix_flock_unlink_race(self) -> None:
        if os.name == "nt":
            self._platform_skip("POSIX flock unlink 真实 inode 竞态仅在 POSIX 内核支持打开状态 unlink 时运行")
        import fcntl
        with tempfile.TemporaryDirectory(prefix="test-l0-posix-flock-") as tmp:
            lock_p = Path(tmp) / "posix_race.lock"
            old_fd = os.open(lock_p, os.O_RDWR | os.O_CREAT, 0o600)
            try:
                fcntl.flock(old_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                entered = threading.Event()
                done = threading.Event()
                errors: list[BaseException] = []
                def _waiter() -> None:
                    try:
                        with core.advisory_file_lock(lock_p, timeout_sec=2.0):
                            entered.set()
                            done.wait(timeout=2.0)
                    except BaseException as exc:
                        errors.append(exc)
                t = threading.Thread(target=_waiter)
                t.start()
                time.sleep(0.06)
                os.unlink(lock_p)
                fcntl.flock(old_fd, fcntl.LOCK_UN)
            finally:
                os.close(old_fd)
            self.assertTrue(entered.wait(timeout=1.5), f"waiter 未重绑新 inode: {errors}")
            # waiter 持锁期间，主线程在新路径上再次尝试加锁必须被互斥阻塞
            with self.assertRaises(TimeoutError):
                with core.advisory_file_lock(lock_p, timeout_sec=0.05):
                    pass
            done.set()
            t.join(timeout=2.0)
            self.assertEqual(errors, [])

    def test_sqlite_snapshot_owner_first_quick_check_retry_and_orphan_cleanup(self) -> None:
        self.assertTrue(issubclass(core.SnapshotConsistencyError, ValueError))
        with tempfile.TemporaryDirectory(prefix="test-l0-sql-v8-") as tmp:
            root = Path(tmp).resolve()
            db = root / "wal_sample.db"
            writer = sqlite3.connect(db)
            try:
                writer.execute("PRAGMA journal_mode = WAL")
                writer.execute("PRAGMA wal_autocheckpoint = 0")
                writer.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, body TEXT)")
                writer.execute("INSERT INTO items VALUES (1, ?)", ("alpha_" * 1000,))
                writer.commit()
                wal = Path(str(db) + "-wal")
                shm = Path(str(db) + "-shm")
                self.assertTrue(wal.is_file())
                # 1. 验证 mkdtemp 与 workspace_dir 两种模式均严格先落盘 owner.json 再复制主库/-wal/-shm
                orig_copy = core._copy_sqlite_member
                owner_checked_modes: list[str] = []
                def _assert_owner_before_copy(src: Path, dst: Path, **kwargs) -> int:
                    owner_f = dst.parent / "owner.json"
                    self.assertTrue(core.win_fs_path(owner_f).is_file(), f"复制 {dst.name} 前必须已存在 owner.json")
                    owner_meta = json.loads(owner_f.read_text(encoding="utf-8"))
                    self.assertEqual(owner_meta["purpose"], "uguard-readonly-sqlite-snapshot")
                    owner_checked_modes.append(dst.name)
                    return orig_copy(src, dst, **kwargs)
                ws_dir = root / "managed_snap_ws"
                with mock.patch.object(core, "_copy_sqlite_member", side_effect=_assert_owner_before_copy):
                    with core.readonly_sqlite_snapshot(db) as conn:
                        self.assertEqual(conn.execute("PRAGMA query_only").fetchone()[0], 1)
                        self.assertEqual(conn.execute("SELECT COUNT(*) FROM items").fetchone()[0], 1)
                    owner_checked_modes.clear()
                    with core.readonly_sqlite_snapshot(db, workspace_dir=ws_dir) as conn:
                        self.assertEqual(conn.execute("SELECT COUNT(*) FROM items").fetchone()[0], 1)
                self.assertTrue(owner_checked_modes)
                self.assertFalse(ws_dir.exists())
                # 2. 活动写事务占用期间只读快照无损可见已提交帧且隔离未提交帧
                writer.execute("BEGIN IMMEDIATE")
                writer.execute("INSERT INTO items VALUES (2, 'uncommitted')")
                with core.readonly_sqlite_snapshot(db) as conn:
                    self.assertEqual(conn.execute("SELECT id FROM items").fetchall(), [(1,)])
                writer.commit()
                with core.readonly_sqlite_snapshot(db) as conn:
                    self.assertEqual(conn.execute("SELECT id FROM items ORDER BY id").fetchall(), [(1,), (2,)])
                # 3. 复制前后文件签名变化：前 3 次变化、第 4 次稳定可成功；4 次全变化抛 SnapshotConsistencyError 并清理全部目录
                orig_sig = core._sqlite_stat_sig
                created_dirs: list[Path] = []
                orig_mkdtemp = tempfile.mkdtemp
                def _spy_mkdtemp(*args, **kwargs) -> str:
                    d = orig_mkdtemp(*args, **kwargs)
                    created_dirs.append(Path(d))
                    return d
                wal_Counter = {"n": 0}
                def _recover_on_4th_sig(p: Path, *, optional: bool):
                    real = orig_sig(p, optional=optional)
                    if str(p).endswith("-wal"):
                        wal_Counter["n"] += 1
                        if wal_Counter["n"] in (2, 4, 6) and real is not None:
                            return (real[0], real[1] + wal_Counter["n"], real[2] + 64)
                    return real
                with (
                    mock.patch("tempfile.mkdtemp", side_effect=_spy_mkdtemp),
                    mock.patch.object(core, "_sqlite_stat_sig", side_effect=_recover_on_4th_sig),
                ):
                    with core.readonly_sqlite_snapshot(db) as conn:
                        self.assertEqual(len(created_dirs), 4)
                        self.assertEqual(conn.execute("SELECT COUNT(*) FROM items").fetchone()[0], 2)
                self.assertTrue(all(not d.exists() for d in created_dirs))
                created_dirs.clear()
                wal_Counter["n"] = 0
                def _always_torn_sig(p: Path, *, optional: bool):
                    real = orig_sig(p, optional=optional)
                    if str(p).endswith("-wal"):
                        wal_Counter["n"] += 1
                        if wal_Counter["n"] % 2 == 0 and real is not None:
                            return (real[0], real[1] + 99, real[2] + 64)
                    return real
                with (
                    mock.patch("tempfile.mkdtemp", side_effect=_spy_mkdtemp),
                    mock.patch.object(core, "_sqlite_stat_sig", side_effect=_always_torn_sig),
                ):
                    with self.assertRaises(core.SnapshotConsistencyError):
                        with core.readonly_sqlite_snapshot(db):
                            pass
                self.assertEqual(len(created_dirs), 4)
                self.assertTrue(all(not d.exists() for d in created_dirs))
                # 4. 总预算 max_bytes（主库 + -wal + -shm）超限与热 -journal 阻断
                db_sz = db.stat().st_size
                wal_sz = wal.stat().st_size
                shm_sz = shm.stat().st_size if shm.exists() else 0
                with self.assertRaises(ValueError):
                    with core.readonly_sqlite_snapshot(db, max_bytes=max(db_sz, wal_sz) + 1):
                        pass
                self.assertGreaterEqual(db_sz + wal_sz + shm_sz, max(db_sz, wal_sz) + 1)
            finally:
                writer.close()
            # 5. 损坏数据库（非法文件头及篡改 B-tree 页导致 quick_check(1) != 'ok'）有界重试 4 次后抛 SnapshotConsistencyError
            corrupt_db = root / "corrupt.db"
            corrupt_db.write_bytes(b"corrupted-sqlite-header-payload" * 64)
            corrupt_dirs: list[Path] = []
            orig_mkd = tempfile.mkdtemp
            def _spy_corrupt_mkd(*args, **kwargs) -> str:
                d = orig_mkd(*args, **kwargs)
                corrupt_dirs.append(Path(d))
                return d
            with mock.patch("tempfile.mkdtemp", side_effect=_spy_corrupt_mkd):
                with self.assertRaises(core.SnapshotConsistencyError):
                    with core.readonly_sqlite_snapshot(corrupt_db):
                        pass
            self.assertEqual(len(corrupt_dirs), 4)
            self.assertTrue(all(not d.exists() for d in corrupt_dirs))
            # 构造页级损坏库（sqlite_master 可打开但数据页 B-tree 损坏，由 PRAGMA quick_check(1) 拦截）
            btree_bad = root / "btree_corrupt.db"
            with contextlib.closing(sqlite3.connect(btree_bad)) as c_bad:
                c_bad.execute("PRAGMA page_size = 4096")
                c_bad.execute("PRAGMA journal_mode = DELETE")
                c_bad.execute("CREATE TABLE big (id INTEGER PRIMARY KEY, payload TEXT)")
                for i in range(60):
                    c_bad.execute("INSERT INTO big VALUES (?, ?)", (i, "Z" * 300))
                c_bad.commit()
            raw_db = bytearray(btree_bad.read_bytes())
            self.assertGreaterEqual(len(raw_db), 8192)
            # 破坏第 2 页（B-tree 数据页，保留第 1 页文件头与 sqlite_master）
            raw_db[4096:4200] = b"\xff" * 104
            btree_bad.write_bytes(bytes(raw_db))
            ws_corrupt = root / "ws_corrupt_check"
            with self.assertRaises(core.SnapshotConsistencyError):
                with core.readonly_sqlite_snapshot(btree_bad, workspace_dir=ws_corrupt):
                    pass
            self.assertFalse(ws_corrupt.exists())
            # 6. clean_sqlite_snapshot_workspace：无 owner.json 的空目录在 mtime > 60s 时自动回收，<= 60s 或非空仍拒绝
            valid_plain = root / "plain_ok.db"
            with contextlib.closing(sqlite3.connect(valid_plain)) as c_ok:
                c_ok.execute("CREATE TABLE k (v TEXT)")
                c_ok.execute("INSERT INTO k VALUES ('recovered')")
                c_ok.commit()
            orphan_ws = root / "orphan_empty_ws"
            orphan_ws.mkdir()
            # 刚创建的无 owner.json 空目录（mtime <= 60s）不得误删
            with self.assertRaises(ValueError):
                core.clean_sqlite_snapshot_workspace(orphan_ws)
            self.assertTrue(orphan_ws.is_dir())
            # mtime 距当前超过 60s 的崩溃孤儿空目录自动回收，且 readonly_sqlite_snapshot 直接自愈可用
            stale_ts = time.time() - 120.0
            os.utime(orphan_ws, (stale_ts, stale_ts))
            with core.readonly_sqlite_snapshot(valid_plain, workspace_dir=orphan_ws) as conn:
                self.assertEqual(conn.execute("SELECT v FROM k").fetchall(), [("recovered",)])
            self.assertFalse(orphan_ws.exists())
            # 含未登记文件的旧目录即使 mtime > 60s 也严禁删除
            unmarked_ws = root / "unmarked_nonempty_ws"
            unmarked_ws.mkdir()
            (unmarked_ws / "user_note.txt").write_text("keep", encoding="utf-8")
            os.utime(unmarked_ws, (stale_ts, stale_ts))
            with self.assertRaises(ValueError):
                core.clean_sqlite_snapshot_workspace(unmarked_ws)
            self.assertTrue((unmarked_ws / "user_note.txt").is_file())
            # 非空热回滚日志 -journal 拒绝
            journal = Path(str(valid_plain) + "-journal")
            journal.write_bytes(b"\xd9\xd5\x05\xf9\x20\xa1\x63\xd7" + b"\x00" * 32)
            try:
                with self.assertRaises(ValueError):
                    with core.readonly_sqlite_snapshot(valid_plain):
                        pass
            finally:
                journal.unlink(missing_ok=True)

    def test_atomic_writes_bounded_reads_jsonl_profile_verdict_and_long_paths(self) -> None:
        self.assertEqual(core.quote_sqlite_ident('a"b'), '"a""b"')
        self.assertEqual(core.sanitize_surrogates("头\ud800尾"), "头\ufffd尾".replace("\ufffd", "?"))
        core.ensure_utf8_stdio()
        # 语义版本比较序与 Git SHA 剥离
        ordered_vers = ["0.3.0-dev.1", "0.3.0-nightly.2", "0.3.0-alpha.1", "0.3.0-beta.1", "0.3.0-rc.1", "0.3.0", "0.3.0-e712547946"]
        keys = [core.parse_version_key(v) for v in ordered_vers]
        for i in range(len(keys) - 2):
            self.assertLess(keys[i], keys[i + 1])
        self.assertEqual(keys[-2], keys[-1])
        # parse_terminal_verdict 对称修饰严格末行语义
        self.assertEqual(core.parse_terminal_verdict("分析完毕\n**VERDICT: APPROVE**\n  "), "APPROVE")
        self.assertEqual(core.parse_terminal_verdict("`VERDICT: needs_evidence`"), "NEEDS_EVIDENCE")
        for bad_verdict in ("", "**VERDICT: APPROVE`", "VERDICT: APPROVE\n附加备注", "> VERDICT: REJECT"):
            self.assertIsNone(core.parse_terminal_verdict(bad_verdict))
        with tempfile.TemporaryDirectory(prefix="test-l0-prim-") as tmp:
            root = Path(tmp).resolve()
            # 1. 原子写、独占写、硬链接拦截与 read_bounded_bytes limit + 1 超限判定
            f_txt = root / "nested" / "doc.txt"
            core.atomic_write_text(f_txt, "行一\n行二\n", reject_hardlink=True)
            self.assertEqual(core.read_bounded_bytes(f_txt, 100).decode("utf-8"), "行一\n行二\n")
            raw_len = f_txt.stat().st_size
            self.assertEqual(len(core.read_bounded_bytes(f_txt, raw_len)), raw_len)
            with self.assertRaises(ValueError):
                core.read_bounded_bytes(f_txt, raw_len - 1)
            # 模拟初始 lstat 未超限但 fp.read(limit + 1) 读出 limit + 1 字节的并发膨胀
            grow_f = root / "grow.bin"
            grow_f.write_bytes(b"0123456789")
            orig_lstat = Path.lstat
            class _ShrinkStatProxy:
                def __init__(self, st: os.stat_result) -> None:
                    self._st = st
                    self.st_size = 5
                def __getattr__(self, name: str):
                    return getattr(self._st, name)
            def _shrunk_lstat(p: Path):
                st = orig_lstat(p)
                if core.strip_win_extended_drive(p).resolve() == grow_f.resolve():
                    return _ShrinkStatProxy(st)
                return st
            with mock.patch.object(Path, "lstat", _shrunk_lstat):
                with self.assertRaises(ValueError):
                    core.read_bounded_bytes(grow_f, 5)
            excl = root / "once.bin"
            core.write_new_bytes(excl, b"once")
            with self.assertRaises(FileExistsError):
                core.write_new_bytes(excl, b"twice")
            hl_target = root / "hl_doc.txt"
            os.link(f_txt, hl_target)
            with self.assertRaises(ValueError):
                core.atomic_write_text(hl_target, "tamper", reject_hardlink=True)
            with self.assertRaises(ValueError):
                core.read_bounded_bytes(hl_target, 100, allow_zero_nlink=True)
            # 2. 重解析点标签白名单矩阵（放行 Cloud/WOF/Dedup，拒绝 Junction/Symlink/未知标签）
            real_st = grow_f.lstat()
            reparse_attr = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
            class _FakeReparseStat:
                def __init__(self, tag):
                    self.st_mode = real_st.st_mode
                    self.st_file_attributes = reparse_attr
                    self.st_reparse_tag = tag
            for safe_tag in (0x80000013, 0x80000017, 0x9000001A, 0x9000101A):
                with mock.patch.object(Path, "lstat", return_value=_FakeReparseStat(safe_tag)):
                    self.assertFalse(core.is_reparse_or_link(grow_f))
            for bad_tag in (0xA0000003, 0xA000000C, None, True):
                with mock.patch.object(Path, "lstat", return_value=_FakeReparseStat(bad_tag)):
                    self.assertTrue(core.is_reparse_or_link(grow_f))
            # 3. iter_jsonl_lf_lines 超长行单调偏移与 read_bounded_first_line
            j_path = root / "stream.jsonl"
            l1 = b'{"a":1}\n'
            l2_big = b'{"x":"' + (b"Q" * 64) + b'"}\n'
            l3 = b'{"b":3}'
            j_path.write_bytes(l1 + l2_big + l3)
            with j_path.open("rb") as fp:
                rows = list(core.iter_jsonl_lf_lines(fp, max_line_bytes=24))
            self.assertEqual(
                rows,
                [
                    (0, len(l1), l1, True),
                    (len(l1), len(l1) + len(l2_big), b"", True),
                    (len(l1) + len(l2_big), len(l1) + len(l2_big) + len(l3), l3, False),
                ],
            )
            self.assertEqual(core.read_bounded_first_line(j_path), l1)
            self.assertIsNone(core.read_bounded_first_line(root))
            hl_jsonl = root / "hl_stream.jsonl"
            os.link(j_path, hl_jsonl)
            self.assertIsNone(core.read_bounded_first_line(hl_jsonl))
            hl_jsonl.unlink()
            self.assertEqual(core.read_bounded_first_line(j_path), l1)
            # 4. 配置深度合并与本机回执状态目录（全部隔离在 TemporaryDirectory 内）
            prof = root / "fleet_profile.json"
            prof_local = root / "fleet_profile.local.json"
            core.atomic_write_json(prof, {"a": {"x": 1, "y": 2}, "b": 3})
            core.atomic_write_json(prof_local, {"a": {"y": 99}, "c": True})
            with mock.patch.dict(os.environ, {"CAE_FLEET_PROFILE_LOCAL": ""}, clear=False):
                self.assertEqual(core.load_profile_with_local(prof), {"a": {"x": 1, "y": 99}, "b": 3, "c": True})
            rcpt_override = root / "rcpt_state"
            with mock.patch.dict(os.environ, {"UGUARD_RECEIPT_STATE_DIR": str(rcpt_override)}, clear=False):
                ro_rcpt = core.local_state_receipt_dir(root, create=False)
                self.assertIsNotNone(ro_rcpt)
                assert ro_rcpt is not None
                self.assertFalse(ro_rcpt.exists())
                rw_rcpt = core.local_state_receipt_dir(root, create=True)
                self.assertEqual(rw_rcpt, ro_rcpt)
                self.assertTrue(ro_rcpt.is_dir())
            # 5. >= 260 字符超长中文路径全链路读写、加锁与 SQLite 快照
            deep = root
            idx = 0
            while len(str(deep)) < 265:
                deep = deep / f"科学计算长路径核验段_{idx:02d}"
                idx += 1
            long_file = deep / "样本.txt"
            core.atomic_write_text(long_file, "长路径通过\n", reject_hardlink=True)
            self.assertEqual(core.read_bounded_bytes(long_file, 128).decode("utf-8"), "长路径通过\n")
            with core.advisory_file_lock(deep / "deep.lock", timeout_sec=1.0):
                self.assertTrue(core.win_fs_path(deep / "deep.lock").is_file())

if __name__ == "__main__":
    unittest.main()
