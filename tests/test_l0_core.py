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
            # 补充验证：空串、拉丁上标保留设备、CONIN$ 与 CONOUT$ 与 CLOCK$、设备及 UNC 前缀与无跳变 \\?\ 命名空间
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
                # POSIX 跨平台模拟合法 Windows 盘符路径正向通过，但严防 CWD 同名 'D:' 实体目录或软链绕过及词法越界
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
        # 完整四节课题基准文件（双向覆盖新默认通用四节标题与旧版四节标题，含 Frontmatter、尾闭合井号、NBSP 排除、引用块与 HTML 注释及缩进伪标题与 GFM 表）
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
                # 1. 持续保留 .lock 锁文件（解锁后不删除 .lock）与并发互斥计数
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
                # 4. 加锁后二次 fstat 与 lstat samestat 失配时立即解锁关闭旧 fd 并在 deadline 内重开重试成功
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
                # 1. 验证 mkdtemp 与 workspace_dir 两种模式均严格先写入 owner.json 再复制主库及 -wal、-shm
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
            # 2. 重解析点标签白名单矩阵（放行 Cloud、WOF、Dedup，拒绝 Junction、Symlink 与未知标签）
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

    def test_f2_d4_l0_regressions_and_audit_project_anchors_lite(self) -> None:
        import errno
        import io
        import subprocess
        import install as install_mod

        # 1. parse_version_key: 同一 (major, minor, patch) 下带任意预发布尾缀严格低于正式版，且 1.2.3-a123456 不误剥离
        self.assertLess(core.parse_version_key("1.0.0--rc1"), core.parse_version_key("1.0.0"))
        self.assertEqual(core.parse_version_key("1.2.3-g1234567"), core.parse_version_key("1.2.3"))
        ver_seq = ["1.2.3-dev.1", "1.2.3-0", "1.2.3-1", "1.2.3-2", "1.2.3-10", "1.2.3--", "1.2.3-a123456", "1.2.3-a20261230", "1.2.3-alpha.1", "1.2.3-b20261230", "1.2.3-f123456", "1.2.3-rc.1", "1.2.3"]
        vkeys = [core.parse_version_key(v) for v in ver_seq]
        for idx_v in range(len(vkeys) - 1):
            self.assertLess(vkeys[idx_v], vkeys[idx_v + 1], f"{ver_seq[idx_v]} !< {ver_seq[idx_v + 1]}")
        for lo_v, hi_v in (("1.2.3-rc.1", "1.2.3-rc-1"), ("1.2.3-2", "1.2.3-1-1"), ("1.2.3-A", "1.2.3-a"), ("3.14.5rc1", "3.14.5rc2"), ("3.14.5rc2", "3.14.5rc10")):
            self.assertLess(core.parse_version_key(lo_v), core.parse_version_key(hi_v), f"{lo_v} !< {hi_v}")
        # 2. parse_project_anchors: 四空格缩进代码段结束后紧接波浪线或反引号围栏不误计入标题
        fence_after_indent = "\n".join([
            "---", "active_batch_id: N/A", "last_reorganized_at: 2026-12-29T20:00:00Z", "---",
            f"## {core.REQUIRED_ANCHOR_HEADINGS[0]}", "- P1: ok", "", "    indented_stmt = 1",
            "~~~", "## demo_tilde", "~~~", "", "    indented_stmt_2 = 2", "", "```python", "## demo_bt", "```",
            f"## {core.REQUIRED_ANCHOR_HEADINGS[1]}", "- N/A",
            f"## {core.REQUIRED_ANCHOR_HEADINGS[2]}", "- B1",
            f"## {core.REQUIRED_ANCHOR_HEADINGS[3]}", "- R1",
        ])
        parsed_ind = core.parse_project_anchors(fence_after_indent)
        self.assertTrue(parsed_ind["valid"])
        self.assertEqual(tuple(parsed_ind["h2_headings"]), core.REQUIRED_ANCHOR_HEADINGS)
        p_lf = core.parse_project_anchors("- ~~~\n  ## literal\n  ~~~\n1. ```\n   ## lit2\n   ```\n## real\n")
        self.assertTrue(p_lf["valid"] and not p_lf["unclosed_fence"] and p_lf["h2_headings"] == ["real"])
        for md_c in ("- a\n  - b\n\n  ~~~\n    ~~~\n## ok\n", "> ~~~\n> <!--\n> ~~~\n## ok\n"):
            self.assertTrue((rc_m := core.parse_project_anchors(md_c))["valid"] and not rc_m["unclosed_fence"] and rc_m["h2_headings"] == ["ok"])

        with tempfile.TemporaryDirectory(prefix="test-l0-f2-d4-") as tmp:
            root = Path(tmp).resolve()
            # 3. atomic_write_bytes: FileExistsError 时不误删他人同名临时文件；fsync EIO 不被吞掉
            tgt = root / "atomic_target.txt"
            tgt.write_bytes(b"keep-orig")
            foreign_tmp = root / ".tdeadbeef00"
            foreign_tmp.write_bytes(b"foreign-data")
            with mock.patch("uuid.uuid4") as m_uuid:
                m_uuid.return_value.hex = "deadbeef00112233"
                with self.assertRaises(FileExistsError):
                    core.atomic_write_bytes(tgt, b"overwrite")
            self.assertEqual(foreign_tmp.read_bytes(), b"foreign-data")
            self.assertEqual(tgt.read_bytes(), b"keep-orig")
            with mock.patch("os.fsync", side_effect=OSError(errno.EIO, "simulated_eio")):
                with self.assertRaises(OSError) as eio_cm:
                    core.atomic_write_bytes(tgt, b"bad-sync")
            self.assertEqual(eio_cm.exception.errno, errno.EIO)
            self.assertEqual(tgt.read_bytes(), b"keep-orig")
            wnb_p, orig_fdo = root / "wnb_clean.bin", os.fdopen
            with mock.patch("os.fdopen", side_effect=RuntimeError("pre_own")), mock.patch("os.close", wraps=os.close) as m_cls:
                with self.assertRaises(RuntimeError): core.write_new_bytes(wnb_p, b"x")
                self.assertGreaterEqual(m_cls.call_count, 1)
            class _KiWriter:
                def __init__(self, rfp): self._rfp = rfp
                def __enter__(self): return self
                def close(self, *a): self._rfp.close()
                __exit__ = close
                def write(self, _b): raise KeyboardInterrupt()
            with mock.patch("os.fdopen", side_effect=lambda fd, m: _KiWriter(orig_fdo(fd, m))), self.assertRaises(KeyboardInterrupt): core.write_new_bytes(wnb_p, b"x")
            self.assertFalse(wnb_p.exists())
            # 4. advisory_file_lock: 非争用底层 EIO 直接向外抛出而非伪装成 TimeoutError
            eio_lock, (lock_mod, lock_fn) = root / "eio.lock", (("msvcrt", "locking") if os.name == "nt" else ("fcntl", "flock"))
            with mock.patch(f"{lock_mod}.{lock_fn}", side_effect=OSError(errno.EIO, "disk_eio")), self.assertRaises(OSError) as lk_cm:
                with core.advisory_file_lock(eio_lock, timeout_sec=0.2): pass
            self.assertNotIsInstance(lk_cm.exception, TimeoutError); self.assertEqual(lk_cm.exception.errno, errno.EIO)
            if os.name == "nt":
                with mock.patch("msvcrt.locking", side_effect=PermissionError(errno.EACCES, "denied", str(eio_lock), 5)), self.assertRaises(PermissionError) as w5_cm:
                    with core.advisory_file_lock(eio_lock, timeout_sec=0.2): pass
                self.assertEqual(w5_cm.exception.winerror, 5)
                with mock.patch("os.lseek", side_effect=OSError(errno.EACCES, "seek_err")), self.assertRaises(OSError) as sk_cm:
                    with core.advisory_file_lock(eio_lock, timeout_sec=0.2): pass
                self.assertNotIsInstance(sk_cm.exception, TimeoutError)

            # 5. clean_sqlite_snapshot_workspace 损坏 owner.json 超阈值回收 & readonly_sqlite_snapshot 首次出现 -wal 重试
            db_ok, corrupt_ws = root / "snap_ok.db", root / "corrupt_owner_ws"
            with contextlib.closing(sqlite3.connect(db_ok)) as c0:
                c0.execute("CREATE TABLE t (x INT)"); c0.execute("INSERT INTO t VALUES (7)"); c0.commit()
            corrupt_ws.mkdir(); (corrupt_ws / "owner.json").write_bytes(b'{"schema": 1, "pid": 999999999')
            with self.assertRaises(ValueError): core.clean_sqlite_snapshot_workspace(corrupt_ws)
            old_ts = time.time() - 120.0; os.utime(corrupt_ws / "owner.json", (old_ts, old_ts)); os.utime(corrupt_ws, (old_ts, old_ts))
            with mock.patch.object(core, "_is_pid_alive", return_value=True), self.assertRaises(ValueError): core.clean_sqlite_snapshot_workspace(corrupt_ws)
            with mock.patch.object(core, "_is_pid_alive", return_value=False), core.readonly_sqlite_snapshot(db_ok, workspace_dir=corrupt_ws) as c_rec:
                self.assertEqual(c_rec.execute("SELECT x FROM t").fetchone(), (7,))
            self.assertFalse(corrupt_ws.exists())
            orig_copy_mem = core._copy_sqlite_member
            first_wal_hit = {"n": 0}
            def _transient_new_wal_exceed(src: Path, dst: Path, **kw) -> int:
                if str(src).endswith("-wal") and first_wal_hit["n"] == 0:
                    first_wal_hit["n"] += 1
                    raise core._SqliteMemberBudgetExceeded("transient new wal")
                return orig_copy_mem(src, dst, **kw)
            with mock.patch.object(core, "_copy_sqlite_member", side_effect=_transient_new_wal_exceed):
                with core.readonly_sqlite_snapshot(db_ok, max_bytes=db_ok.stat().st_size) as c_wal:
                    self.assertEqual(c_wal.execute("SELECT x FROM t").fetchone(), (7,))
            self.assertEqual(first_wal_hit["n"], 1)
            (shm_p := Path(f"{db_ok}-shm")).write_bytes(b"s"); orig_sig, orig_open, w_seq = core._sqlite_stat_sig, os.open, iter([(1, 1, 999999), None] * 4)
            with mock.patch("os.open", side_effect=lambda p, *a, **k: (_ for _ in ()).throw(PermissionError(errno.EACCES, "busy", str(p))) if str(p).endswith("-shm") else orig_open(p, *a, **k)), core.readonly_sqlite_snapshot(db_ok) as c_s: self.assertEqual(c_s.execute("SELECT x FROM t").fetchone(), (7,))
            with mock.patch.object(core, "_sqlite_stat_sig", side_effect=lambda p, **k: (1, time.time_ns(), 1) if str(p).endswith("-shm") else orig_sig(p, **k)), mock.patch.object(Path, "unlink", side_effect=PermissionError("u")), self.assertRaises(core.SnapshotConsistencyError):
                with core.readonly_sqlite_snapshot(db_ok): pass
            shm_p.unlink(); m_sz = db_ok.stat().st_size
            with mock.patch.object(core, "_sqlite_stat_sig", side_effect=lambda p, **k: next(w_seq) if str(p).endswith("-wal") else orig_sig(p, **k)), self.assertRaises(core.SnapshotConsistencyError):
                with core.readonly_sqlite_snapshot(db_ok, max_bytes=m_sz): pass

            # 6. D4 audit_project_anchors_lite、core.py CLI 与 install.py 及 install.sh 关键契约
            repo = root / "proj"
            (repo / ".cae").mkdir(parents=True)
            (repo / "docs").mkdir()
            (repo / "docs" / "spec.md").write_text("# Spec\n", encoding="utf-8")
            anc = repo / ".cae" / "project_anchors.md"
            def _build_anc(batch: str = "BATCH-1", ts: str = "2026-12-29T20:00:00Z", sec2: str = "- 批次 `BATCH-1` 见 [规范](../docs/spec.md)", pad: int = 0) -> str:
                return "\n".join([
                    "---", f"active_batch_id: {batch}", f"last_reorganized_at: {ts}", "---",
                    f"## {core.REQUIRED_ANCHOR_HEADINGS[0]}", "- 前提 A" + ("；补充" * pad),
                    f"## {core.REQUIRED_ANCHOR_HEADINGS[1]}", sec2,
                    f"## {core.REQUIRED_ANCHOR_HEADINGS[2]}", "- 边界 B",
                    f"## {core.REQUIRED_ANCHOR_HEADINGS[3]}", "- 否决 C", "",
                ])
            anc.write_bytes(_build_anc().encode("utf-8"))
            rep_ok = core.audit_project_anchors_lite(anc, repo_root=repo)
            self.assertTrue(rep_ok["ok"] and rep_ok["warnings"] == [] and rep_ok["checked_links"] == ["../docs/spec.md"])
            anc.write_bytes(_build_anc(batch="N/A", sec2="- 尚无批次 [规范](../docs/spec.md)", pad=320).encode("utf-8"))
            rep_warn = core.audit_project_anchors_lite(anc, repo_root=repo)
            self.assertTrue(rep_warn["ok"] and any(w["code"] == "ANCHOR_RECOVERY_TRUNCATION_WARNING" for w in rep_warn["warnings"]))
            cli_help = subprocess.run([sys.executable, "-B", "-X", "utf8", str(REPO_ROOT / "runtime/l0_core/core.py"), "audit-anchors", "--help"], capture_output=True, text=True, encoding="utf-8", errors="replace")
            self.assertEqual(cli_help.returncode, 0)
            cli_ok = subprocess.run([sys.executable, "-B", "-X", "utf8", str(REPO_ROOT / "runtime/l0_core/core.py"), "audit-anchors", "--anchors", str(anc), "--repo-root", str(repo)], capture_output=True, text=True, encoding="utf-8", errors="replace")
            self.assertEqual(cli_ok.returncode, 0)
            for b_id, s2_ok in (("R1_", "- 批次 `R1_` 见 [规范](../docs/spec.md)"), ("B1", "- Batch B1. 见 [规范](../docs/spec.md)"), ("B1", '- 批次 B1。见 [规范][r]\n[r]:\n  ../docs/spec.md\n  "文献 \\"摘录\\" B9"')):
                with self.subTest(b_id=b_id, s2_ok=s2_ok): anc.write_bytes(_build_anc(batch=b_id, sec2=s2_ok).encode("utf-8")); self.assertTrue(core.audit_project_anchors_lite(anc, repo_root=repo)["ok"])
            for b_id, s2_bad in (("b01", "- 见 [规范](../docs/spec.md)\n[b01]: ../README.md"), ("R1_", "- 批次 `R1_2` 见 [规范](../docs/spec.md)"), ("B1", "- 批次 B1α 见 [规范](../docs/spec.md)"), ("B1", "- 批次 B1.2 见 [规范](../docs/spec.md)"), ("B1", '- 见 [规范][r]\n[r]:\n  ../docs/spec.md\n  "文献 \\"摘录\\" B1"'), ("B1", r"- 见 [规范][r]" + "\n" + r"[r]: ../docs/spec.md (文献 \(摘录\) B1)")):
                with self.subTest(b_id=b_id, s2_bad=s2_bad): anc.write_bytes(_build_anc(batch=b_id, sec2=s2_bad).encode("utf-8")); self.assertEqual([v["code"] for v in core.audit_project_anchors_lite(anc, repo_root=repo)["violations"]], ["ANCHOR_BATCH_ID_NOT_IN_SEC2"])
            for bad_payload in (
                b"\xef\xbb\xbf" + _build_anc().encode("utf-8"),
                _build_anc(ts="2026-12-29T20:00Z").encode("utf-8"),
                _build_anc(sec2="- 仅链接 [规范](../docs/spec.md)").encode("utf-8"),
                _build_anc(sec2="- 批次 `BATCH-1` [越界](../../atomic_target.txt)").encode("utf-8"),
                _build_anc(sec2="- 批次 `BATCH-1` [断链](../docs/missing.md)").encode("utf-8"),
                _build_anc(batch='"N/A', sec2="- 尚无批次 [规范](../docs/spec.md)").encode("utf-8"),
                _build_anc(sec2="- 段一 `未闭合\n\n- 批次 `BATCH-1` [断链](../docs/missing.md)\n\n- 段三 `未闭合").encode("utf-8"),
                _build_anc(sec2="- 批次 `BATCH-1` `孤立1\n~~~\nx\n~~~\n- [断链](../docs/missing.md) `孤立2").encode("utf-8"),
                (_build_anc() + "```python\nunclosed\n").encode("utf-8"),
            ): anc.write_bytes(bad_payload); self.assertFalse(core.audit_project_anchors_lite(anc, repo_root=repo)["ok"])
            with mock.patch.object(core, "read_bounded_bytes", side_effect=FileNotFoundError("race")): self.assertEqual(core.audit_project_anchors_lite(anc, repo_root=repo)["violations"][0]["code"], "ANCHOR_FILE_NOT_FOUND")
            cli_bad = subprocess.run([sys.executable, "-B", "-X", "utf8", str(REPO_ROOT / "runtime/l0_core/core.py"), "audit-anchors", "--anchors", str(anc), "--repo-root", str(repo)], capture_output=True, text=True, encoding="utf-8", errors="replace")
            self.assertEqual(cli_bad.returncode, 1)
            with self.assertRaises(SystemExit) as bad_cli_cm, contextlib.redirect_stderr(io.StringIO()): install_mod.main(["--verify-charter", "--uninstall"])
            self.assertEqual(bad_cli_cm.exception.code, 2)
            with mock.patch.object(install_mod.deploy, "apply_plan", return_value={"ok": True, "dry_run": False}) as m_ap, contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(install_mod.main(["--app", "dsh", "--dsh-home", str(root / "dsh_custom"), "--runtime-only", "--no-zotero", "--skip-test", "--yes"]), 0)
                self.assertIs(m_ap.call_args.kwargs["sandbox"], False)
                self.assertEqual((install_mod.main(["--panorama-output=", "--yes"]), install_mod.main(["--export-panorama", "--panorama-output="]), m_ap.call_count), (1, 1, 1))
            with (mock.patch.object(install_mod, "_should_cascade_wsl", return_value=True),
                  mock.patch.object(install_mod.deploy, "build_install_plan", return_value=object()),
                  mock.patch.object(install_mod.deploy, "apply_plan", return_value={"ok": True, "dry_run": False}),
                  mock.patch.object(install_mod.deploy.ChangeSet, "rollback") as m_rb,
                  contextlib.redirect_stdout(io.StringIO())):
                with mock.patch.object(install_mod, "_run_wsl_cascade", side_effect=[{"ok": True, "dry_run": True}, KeyboardInterrupt()]):
                    self.assertEqual(install_mod.main(["--app", "dsh", "--skip-test", "--yes"]), 130)
                    self.assertEqual(m_rb.call_count, 1)
                with mock.patch.object(install_mod, "_run_wsl_cascade", side_effect=[{"ok": True, "dry_run": True}, {"ok": True, "dry_run": True}]):
                    self.assertEqual(install_mod.main(["--app", "dsh", "--skip-test", "--yes"]), 1)
                    self.assertEqual(m_rb.call_count, 2)
            sh_txt = (REPO_ROOT / "install.sh").read_text(encoding="utf-8")
            self.assertNotIn("done <<<", sh_txt); self.assertGreaterEqual(sh_txt.count("read -r -u 3"), 2); self.assertTrue("pwd -P" in sh_txt and "is_safe_path_candidate" in sh_txt)
            bash_bin = shutil.which("bash") if os.name != "nt" else next((str(p) for p in (Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Git/bin/bash.exe",) if p.is_file()), None)
            if bash_bin: (sh_w := root / "sh_cwd/bin").mkdir(parents=True); (sh_s := root / "sh_safe").mkdir(); [(p.write_bytes(b"#!/bin/sh\necho 1 > hijacked\necho user-guard-py314-ok\n"), p.chmod(0o755)) for p in (sh_w.parent / "python3.14", sh_w / "python3.14")]; (sp := sh_s / "python3.14").write_bytes(b'#!/bin/sh\nfor a in "$@"; do [ "$a" = "-I" ] && { echo user-guard-py314-ok; exit 0; }; done\necho SAFE_PY\n'); sp.chmod(0o755); sr = subprocess.run([bash_bin, "-c", 'w="$(cd "$1" && pwd -P)"; s="$(cd "$2" && pwd -P)"; cd "$w" && PATH=".:bin:$w:$w/bin:$s:/usr/bin:/bin" HOME="$w/no_home" bash "$3"', "_", str(sh_w.parent), str(sh_s), str(REPO_ROOT / "install.sh")], capture_output=True, text=True, encoding="utf-8", timeout=15); self.assertEqual((sr.returncode, sr.stdout.strip(), (sh_w.parent / "hijacked").exists()), (0, "SAFE_PY", False))

    def test_anchor_lite_batch_boundaries_quote_ref_and_bom_skip_scan(self) -> None:
        from tests import run_mutation_gate

        for empty_quote in (">", "> ", "  >  ", "> >"):
            self.assertIsNone(core._LITE_REF_DEST_RE.match(empty_quote))

        with tempfile.TemporaryDirectory(prefix="test-l0-aa2-") as tmp:
            root = Path(tmp).resolve()
            repo = root / "proj"
            (repo / ".cae").mkdir(parents=True)
            (repo / "docs").mkdir()
            (repo / "docs" / "spec.md").write_text("# Spec\n", encoding="utf-8")
            anc = repo / ".cae" / "project_anchors.md"

            def _write_anc(sec2: str, sec3: str = "- 边界 B") -> dict[str, object]:
                payload = "\n".join([
                    "---",
                    "active_batch_id: B1",
                    "last_reorganized_at: 2026-12-30T05:00:00Z",
                    "---",
                    f"## {core.REQUIRED_ANCHOR_HEADINGS[0]}",
                    "- 前提 A",
                    f"## {core.REQUIRED_ANCHOR_HEADINGS[1]}",
                    sec2,
                    f"## {core.REQUIRED_ANCHOR_HEADINGS[2]}",
                    sec3,
                    f"## {core.REQUIRED_ANCHOR_HEADINGS[3]}",
                    "- 否决 C",
                    "",
                ])
                anc.write_bytes(payload.encode("utf-8"))
                return core.audit_project_anchors_lite(anc, repo_root=repo)

            for sec2_allowed in (
                "- 批次B1 见 [规范](../docs/spec.md)",
                "- B1已更新，见 [规范](../docs/spec.md)",
                "- Batch B1. 见 [规范](../docs/spec.md)",
                "- Batch B1。见 [规范](../docs/spec.md)",
            ):
                with self.subTest(sec2_allowed=sec2_allowed):
                    rep = _write_anc(sec2_allowed)
                    self.assertTrue(rep["ok"], rep["violations"])

            for sec2_rejected in (
                "- 章节 #B1 见 [规范](../docs/spec.md)",
                "- 标识 XX-.B1 见 [规范](../docs/spec.md)",
                "- 批次 B1_ 见 [规范](../docs/spec.md)",
                "- 批次 B1- 见 [规范](../docs/spec.md)",
                "- 批次 B1A 见 [规范](../docs/spec.md)",
                "- 批次 B1α 见 [规范](../docs/spec.md)",
                "- 批次 B1.2 见 [规范](../docs/spec.md)",
            ):
                with self.subTest(sec2_rejected=sec2_rejected):
                    rep = _write_anc(sec2_rejected)
                    self.assertEqual([v["code"] for v in rep["violations"]], ["ANCHOR_BATCH_ID_NOT_IN_SEC2"])

            quote_blank_rep = _write_anc(
                "- 批次B1 见 [规范](../docs/spec.md)",
                sec3='> [r]:\n>\n> "A \\"B\\" T"',
            )
            self.assertTrue(quote_blank_rep["ok"], quote_blank_rep["violations"])

            cross_quote_rep = _write_anc("- 批次B1 见 [规范][r]\n> [r]:\n> > ../docs/spec.md")
            self.assertEqual(cross_quote_rep["checked_links"], [])

            bom_tests = root / "bom_suite" / "tests"
            bom_tests.mkdir(parents=True)
            bom_file = bom_tests / "test_bom_sample.py"
            bom_ok_src = (
                "import unittest\n"
                "PLATFORM_SKIP_ALLOWLIST = frozenset({'T.test_allowed'})\n"
                "class T(unittest.TestCase):\n"
                "    def test_allowed(self):\n"
                "        self.skipTest('ok')\n"
                "    def test_pass(self):\n"
                "        self.assertEqual(1, 1)\n"
            )
            bom_file.write_bytes(b"\xef\xbb\xbf" + bom_ok_src.encode("utf-8"))
            allowed_out: set[str] = set()
            self.assertEqual(run_mutation_gate._scan_unexpected_skips(bom_tests, allowed_out), [])
            self.assertEqual(allowed_out, {"test_bom_sample.T.test_allowed"})

            bom_bad_src = bom_ok_src + "    def test_unlisted(self):\n        self.skipTest('unlisted')\n"
            bom_file.write_bytes(b"\xef\xbb\xbf" + bom_bad_src.encode("utf-8"))
            self.assertEqual(run_mutation_gate._scan_unexpected_skips(bom_tests), ["test_bom_sample.py:T.test_unlisted"])

    def test_anchor_link_label_adjacency_and_angle_autolinks(self) -> None:
        from runtime.axioms import anchor_audit

        with tempfile.TemporaryDirectory(prefix="test-l0-ac2-") as tmp:
            root = Path(tmp).resolve()
            repo = root / "proj"
            (repo / ".cae").mkdir(parents=True)
            (repo / "README.md").write_text("# README\n", encoding="utf-8")
            anc = repo / ".cae" / "project_anchors.md"

            def _audit_both(
                sec2: str,
                *,
                batch: str = "B1",
                sec4: str = "- 否决 C",
            ) -> tuple[dict[str, object], dict[str, object]]:
                payload = "\n".join([
                    "---", f"active_batch_id: {batch}", "last_reorganized_at: 2026-12-30T08:00:00Z", "---",
                    f"## {core.REQUIRED_ANCHOR_HEADINGS[0]}", "- 前提 A", f"## {core.REQUIRED_ANCHOR_HEADINGS[1]}", sec2,
                    f"## {core.REQUIRED_ANCHOR_HEADINGS[2]}", "- 边界 B", f"## {core.REQUIRED_ANCHOR_HEADINGS[3]}", sec4, "",
                ])
                anc.write_bytes(payload.encode("utf-8"))
                return core.audit_project_anchors_lite(anc, repo_root=repo), anchor_audit.audit_project_anchors(anc, repo_root=repo)

            # 1. 链接与图片标签去方括号及成对强调装饰后的可见正文邻接判定（拒绝粘连后缀，放行独立批次标识与扩展区汉字邻接）
            for bad_adj in (
                "- 批次[B1](../README.md)-old", "- 批次![B1](../README.md)-old",
                "- 批次[B1][r]-old\n[r]: ../README.md", "- 批次[B1]-old\n[b1]: ../README.md",
                "- 批次 **B1**-old 见 [规范](../README.md)", "- 批次 **B1**.3 见 [规范](../README.md)",
                "- 批次 __B1__-old 见 [规范](../README.md)", "- 批次 ~~B1~~-old 与 `B1`-old 见 [规范](../README.md)",
                '- 当前批次待确认<a id="B1"></a>。[规范](../README.md)', '- 批次[B1](../README.md\n"说明")-old',
            ):
                with self.subTest(bad_adj=bad_adj):
                    rep_lite, rep_full = _audit_both(bad_adj)
                    self.assertEqual([v["code"] for v in rep_lite["violations"]], ["ANCHOR_BATCH_ID_NOT_IN_SEC2"])
                    self.assertEqual([v["code"] for v in rep_full["violations"]], ["ANCHOR_BATCH_ID_NOT_IN_SEC2"])

            for good_adj in (
                "- 批次 [B1](../README.md)。", "- 批次 ![B1](../README.md)。", "- 批次 [B1][r]。\n[r]: ../README.md",
                "- 批次 **B1**。见 [规范](../README.md)", "- 批次 __B1__。见 [规范](../README.md)", "- 𠮷B1 见 [规范](../README.md)",
                '- 批次 <a id="x">B1</a>。[规范](../README.md)', r"- 批次 B1 [说明][数据\[1\]]" + "\n" + r"[数据\[1\]]: ../README.md",
            ):
                with self.subTest(good_adj=good_adj):
                    rep_lite, rep_full = _audit_both(good_adj)
                    self.assertTrue(rep_lite["ok"], rep_lite["violations"])
                    self.assertTrue(rep_full["ok"], rep_full["violations"])
                    self.assertEqual(rep_lite["checked_links"], ["../README.md"])
                    self.assertEqual(rep_full["checked_links"], ["../README.md"])

            # 第四节归档批次链接标签与强调装饰邻接一致性及列表围栏后跨行引用定义保持
            for s2_mix, s4_mix in (
                ("- 当前批次 RUN-01，残留 [RUN-01](../README.md)-old。", "- 归档批次[RUN-01](../README.md)-old 已否决。"),
                ("- 当前批次 RUN-01，残留 **RUN-01**-old [说明](../README.md)。", "- 归档批次**RUN-01**-old 已否决。"),
            ):
                _, rep_sec4_mix = _audit_both(s2_mix, batch="RUN-01", sec4=s4_mix)
                self.assertEqual([v["code"] for v in rep_sec4_mix["violations"]], ["ANCHOR_SEC2_MIXES_RETIRED_BATCH"])
                self.assertEqual(rep_sec4_mix["violations"][0]["retired_batch_id"], "RUN-01-old")

            _, rep_sec4_ok = _audit_both(
                "- 当前批次 RUN-02，演进标识 [RUN-01](../README.md)-next。",
                batch="RUN-02",
                sec4="- 归档批次 [RUN-01](../README.md) 已否决。",
            )
            self.assertTrue(rep_sec4_ok["ok"], rep_sec4_ok["violations"])
            _, rep_list_fence = _audit_both("100. 批次 B1 [说明][ref]\n\n     ~~~\n     示例\n     ~~~\n\n     [ref]:\n     <../README.md>")
            self.assertTrue(rep_list_fence["ok"] and rep_list_fence["checked_links"] == ["../README.md"], rep_list_fence)

            # 2. 引用标签反引号统一、转义反引号与尖括号自动链接提取：非豁免协议拦截对比 https 与邮箱豁免放行
            for bad_auto, exp_tgt in (
                ("- 批次 B1 见 [规范](../README.md) 与 <doi:10.1000/1>", "doi:10.1000/1"),
                ("- 批次 B1 见 [规范](../README.md) 与 [书目](doi:10.1000/1)", "doi:10.1000/1"),
                ("- 批次 B1 见 [规范](../README.md) 与 <file:///note.md>", "file:///note.md"),
                ("- 批次 B1 [手册][`r`]\n\n[`r`]: doi:test", "doi:test"),
                ("- 批次 B1 [`r`]\n\n[`r`]: doi:test", "doi:test"),
                (r"- 批次 B1 [规范](../README.md) \` <ftp://example.org/data> \`", "ftp://example.org/data"),
                ("- 批次 B1 见 [规范](../README.md) 与 <a:b>", "a:b"),
                (r"- 批次 B1 [说明][数据\[1\]]" + "\n\n" + r"[数据\[1\]]: file:note.md", "file:note.md"),
            ):
                with self.subTest(bad_auto=bad_auto):
                    rep_lite, rep_full = _audit_both(bad_auto)
                    self.assertEqual([(v["code"], v.get("target")) for v in rep_lite["violations"]], [("ANCHOR_SEC2_NON_RELATIVE_LINK", exp_tgt)])
                    self.assertIn(("ANCHOR_SEC2_NON_RELATIVE_LINK", exp_tgt), {(v["code"], v.get("target")) for v in rep_full["violations"]})

            for ok_auto in (
                "- 批次 B1 见 [规范](../README.md) 与 <https://example.org>",
                "- 批次 B1 见 [规范](../README.md) 与 <user@example.org>",
                "- 批次 B1 见 [规范](../README.md) 与 <a/b@example.org>",
                "- 批次 B1 见 [规范](../README.md) 与 <mailto:user@example.org>",
                "- 批次 B1 见 [规范](../README.md) 与 `<doi:10.1000/1>` 及 <a id=\"sec2\"></a>",
            ):
                with self.subTest(ok_auto=ok_auto):
                    rep_lite, rep_full = _audit_both(ok_auto)
                    self.assertTrue(rep_lite["ok"], rep_lite["violations"])
                    self.assertTrue(rep_full["ok"], rep_full["violations"])
            r_es_l, r_es_f = _audit_both(r"- 批次 B1 [说明][数据\[1\]]" + "\n" + r"[数据\[1\]]: ../../note.md"); r_mf_l, r_mf_f = _audit_both("- 批次 B1 [x][missing]\n\n[x]: ../README.md"); _, r_ml_f = _audit_both('- 批次 B1 [通过](../README.md\n"说明")率为90%'); self.assertEqual(([v["code"] for v in r_es_l["violations"]], "ANCHOR_SEC2_LINK_ESCAPES_ROOT" in {v["code"] for v in r_es_f["violations"]}, r_mf_l["checked_links"], [v["code"] for v in r_mf_f["violations"]], [v["code"] for v in r_ml_f["violations"]], anchor_audit._unwrap_md_links_to_text('<a id="x">[通过\n测试](a.md\n"说明")</a>率为90%', {})), (["ANCHOR_SEC2_LINK_ESCAPES_ROOT"], True, [], ["ANCHOR_SEC2_NO_FILE_POINTER"], ["ANCHOR_SEC2_VOLATILE_COUNT"], "通过\n测试率为90%"))

if __name__ == "__main__":
    unittest.main()
