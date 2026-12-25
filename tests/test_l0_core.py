# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""L0 基础核心（原子写、文件锁、路径安全、有界 LF JSONL、配置合并与公共解析器）单元测试。"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from runtime.l0_core import core


class TestL0Core(unittest.TestCase):
    def test_atomic_writes_and_create_exclusive(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l0-") as tmp:
            root = Path(tmp)
            txt = root / "nested" / "sample.txt"
            core.atomic_write_text(txt, "第一行\n第二行\n", reject_hardlink=True)
            self.assertEqual(txt.read_text(encoding="utf-8"), "第一行\n第二行\n")

            js = root / "meta.json"
            core.atomic_write_json(js, {"a": 1, "中文": "通过"}, reject_hardlink=True)
            self.assertEqual(json.loads(js.read_text(encoding="utf-8")), {"a": 1, "中文": "通过"})

            excl = root / "once.bin"
            core.write_new_bytes(excl, b"payload")
            self.assertEqual(excl.read_bytes(), b"payload")
            with self.assertRaises(FileExistsError):
                core.write_new_bytes(excl, b"overwrite")

    def test_reject_hardlink_on_atomic_write(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l0-hl-") as tmp:
            root = Path(tmp)
            a = root / "a.txt"
            b = root / "b.txt"
            a.write_text("orig", encoding="utf-8")
            try:
                os.link(a, b)
            except OSError:
                self.skipTest("当前文件系统不支持硬链接")
            with self.assertRaises(ValueError):
                core.atomic_write_text(b, "changed", reject_hardlink=True)

    def test_advisory_file_lock(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l0-lock-") as tmp:
            lock_path = Path(tmp) / "locks" / "item.lock"
            with core.advisory_file_lock(lock_path, timeout_sec=1.0):
                self.assertTrue(lock_path.exists())
                with self.assertRaises(TimeoutError):
                    with core.advisory_file_lock(lock_path, timeout_sec=0.05):
                        pass
            with core.advisory_file_lock(lock_path, timeout_sec=1.0):
                pass

            # 0 字节新建锁文件在并发争用下不应因预写字节触发 PermissionError 逃逸
            for round_idx in range(20):
                race_lock = Path(tmp) / "locks" / f"race-{round_idx}.lock"
                counter_file = Path(tmp) / "locks" / f"count-{round_idx}.json"
                barrier = threading.Barrier(4)

                def _bump() -> None:
                    barrier.wait(timeout=2.0)
                    with core.advisory_file_lock(race_lock, timeout_sec=3.0):
                        cur = json.loads(counter_file.read_text(encoding="utf-8"))["n"] if counter_file.is_file() else 0
                        core.atomic_write_json(counter_file, {"n": cur + 1})

                with ThreadPoolExecutor(max_workers=4) as pool:
                    futures = [pool.submit(_bump) for _ in range(4)]
                    for fut in futures:
                        fut.result()
                self.assertEqual(json.loads(counter_file.read_text(encoding="utf-8"))["n"], 4)

    def test_safe_local_path_and_bounded_read(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l0-safe-") as tmp:
            root = Path(tmp)
            normal = root / "data.bin"
            normal.write_bytes(b"0123456789")
            self.assertTrue(core.is_safe_local_path(normal))
            self.assertEqual(core.read_bounded_bytes(normal, 16), b"0123456789")
            with self.assertRaises(ValueError):
                core.read_bounded_bytes(normal, 5)
            # 确认云盘安全重解析点标签集合包含 OneDrive、Cloud 与 WOF
            self.assertIn(0x9000001A, core._WIN_SAFE_NONLINK_REPARSE_TAGS)
            self.assertIn(0x80000017, core._WIN_SAFE_NONLINK_REPARSE_TAGS)

            link = root / "sym.bin"
            try:
                os.symlink(normal, link)
            except OSError:
                return
            self.assertTrue(core.is_reparse_or_link(link))
            self.assertFalse(core.is_safe_local_path(link))

    def test_iter_jsonl_lf_lines(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l0-jsonl-") as tmp:
            p = Path(tmp) / "events.jsonl"
            p.write_bytes(b'{"a":1}\r\n{"b":2}\n{"partial":true}')
            with p.open("rb") as fp:
                rows = list(core.iter_jsonl_lf_lines(fp))
            self.assertEqual(len(rows), 3)
            self.assertEqual(rows[0][2].rstrip(b"\r\n"), b'{"a":1}')
            self.assertTrue(rows[0][3])
            self.assertEqual(rows[1][2].rstrip(b"\r\n"), b'{"b":2}')
            self.assertTrue(rows[1][3])
            self.assertEqual(rows[2][2], b'{"partial":true}')
            self.assertFalse(rows[2][3])

    def test_profile_deep_merge(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l0-prof-") as tmp:
            root = Path(tmp)
            base = root / "fleet_profile.json"
            local = root / "fleet_profile.local.json"
            base.write_text(json.dumps({"a": {"x": 1, "y": 2}, "b": 3}), encoding="utf-8")
            local.write_text(json.dumps({"a": {"y": 99}, "c": "ok"}), encoding="utf-8")
            merged = core.load_profile_with_local(base)
            self.assertEqual(merged, {"a": {"x": 1, "y": 99}, "b": 3, "c": "ok"})

    def test_oversize_jsonl_monotonic_offset_hardened_first_line_and_utils(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l0-orth-") as tmp:
            root = Path(tmp)
            # 1. 非首行超长行（带换行与不带换行）保持单调偏移且不阻断后续行扫描
            p = root / "oversize.jsonl"
            line1 = b'{"ok":1}\n'
            big_line = b'{"x":"' + (b"A" * 64) + b'"}\n'
            line3 = b'{"ok":3}\n'
            p.write_bytes(line1 + big_line + line3)
            with p.open("rb") as fp:
                rows = list(core.iter_jsonl_lf_lines(fp, max_line_bytes=32))
            self.assertEqual(len(rows), 3)
            self.assertEqual(rows[0], (0, len(line1), line1, True))
            self.assertEqual(rows[1], (len(line1), len(line1) + len(big_line), b"", True))
            self.assertEqual(rows[2], (len(line1) + len(big_line), len(line1) + len(big_line) + len(line3), line3, True))

            p_part = root / "oversize_partial.jsonl"
            p_part.write_bytes(line1 + b'{"x":"' + (b"B" * 64))
            with p_part.open("rb") as fp:
                rows_p = list(core.iter_jsonl_lf_lines(fp, max_line_bytes=32))
            self.assertEqual(len(rows_p), 2)
            self.assertEqual(rows_p[1][0], len(line1))
            self.assertEqual(rows_p[1][2], b"")
            self.assertFalse(rows_p[1][3])

            # 2. read_bounded_first_line 拒绝目录，正常读取首行字节
            self.assertIsNone(core.read_bounded_first_line(root))
            first_f = root / "first.txt"
            first_f.write_text("首行内容\n第二行\n", encoding="utf-8", newline="\n")
            self.assertEqual(core.read_bounded_first_line(first_f), "首行内容\n".encode("utf-8"))

            # 3. sanitize_surrogates 替换孤立代理码点为安全字符
            self.assertEqual(core.sanitize_surrogates("正常\ud800片段\udfff"), "正常?片段?")

            # 4. allow_zero_nlink=True 仍拒绝真实硬链接 (st_nlink >= 2)
            norm_f = root / "norm.txt"
            core.atomic_write_bytes(norm_f, b"v1\n", reject_hardlink=True, allow_zero_nlink=True)
            self.assertEqual(norm_f.read_bytes(), b"v1\n")
            hl_f = root / "hl.txt"
            try:
                os.link(norm_f, hl_f)
            except OSError:
                hl_f = None
            if hl_f is not None:
                with self.assertRaises(ValueError):
                    core.atomic_write_bytes(hl_f, b"v2\n", reject_hardlink=True, allow_zero_nlink=True)

            # 5. load_profile_with_local 环境变量覆盖与损坏 JSON 拒绝
            base = root / "fleet_profile.json"
            env_local = root / "custom.local.json"
            base.write_text(json.dumps({"k": 1}), encoding="utf-8")
            env_local.write_text(json.dumps({"k": 2, "extra": True}), encoding="utf-8")
            with mock.patch.dict(os.environ, {"CAE_FLEET_PROFILE_LOCAL": str(env_local)}, clear=False):
                self.assertEqual(core.load_profile_with_local(base), {"k": 2, "extra": True})
            env_local.write_text("{broken json", encoding="utf-8")
            with mock.patch.dict(os.environ, {"CAE_FLEET_PROFILE_LOCAL": str(env_local)}, clear=False):
                with self.assertRaises(ValueError):
                    core.load_profile_with_local(base)

    def test_parse_version_key_git_sha_and_prerelease_ordering(self) -> None:
        self.assertEqual(core.parse_version_key("2.10.0-e712547946"), ((2, 10, 0, 0), 1, "", ()))
        self.assertEqual(core.parse_version_key("2.10.0-a1b2c3d4"), ((2, 10, 0, 0), 1, "", ()))
        self.assertEqual(
            core.parse_version_key("2.10.0-e712547946e22d9e25f4b8d2c262da5f6862ac8b"),
            ((2, 10, 0, 0), 1, "", ()),
        )
        self.assertEqual(core.parse_version_key("2.10.0-" + ("f" * 64)), ((2, 10, 0, 0), 1, "", ()))
        self.assertEqual(core.parse_version_key("0.3.0-rc.3"), ((0, 3, 0, 0), 0, "rc", (3,)))
        self.assertEqual(core.parse_version_key("0.179.0-alpha.5.1"), ((0, 179, 0, 0), 0, "alpha", (5, 1)))
        self.assertEqual(core.parse_version_key("v4.36.0-rc1"), ((4, 36, 0, 0), 0, "rc", (1,)))
        self.assertIsNone(core.parse_version_key(None))
        self.assertIsNone(core.parse_version_key(""))
        self.assertIsNone(core.parse_version_key("e712547946e22d9e25f4b8d2c262da5f6862ac8b"))

        ordered = [
            "0.3.0-dev.1",
            "0.3.0-nightly.2",
            "0.3.0-alpha.1",
            "0.3.0-alpha.5.1",
            "0.3.0-beta.1",
            "0.3.0-rc.1",
            "0.3.0-rc.3",
            "0.3.0",
        ]
        keys = [core.parse_version_key(v) for v in ordered]
        for idx in range(len(keys) - 1):
            self.assertIsNotNone(keys[idx])
            self.assertIsNotNone(keys[idx + 1])
            self.assertLess(keys[idx], keys[idx + 1], f"{ordered[idx]} should sort before {ordered[idx + 1]}")

    def test_extract_trailing_json_object(self) -> None:
        self.assertEqual(core.extract_trailing_json_object('{"ok": true, "n": 1}'), {"ok": True, "n": 1})
        noisy = '[Dry-Run WRITE] a.txt\nwarning: {not json}\n{"summary": {"ok": true, "nested": {"k": 2}}, "rc": 0}\n'
        self.assertEqual(
            core.extract_trailing_json_object(noisy),
            {"summary": {"ok": True, "nested": {"k": 2}}, "rc": 0},
        )
        self.assertIsNone(core.extract_trailing_json_object(""))
        self.assertIsNone(core.extract_trailing_json_object("   "))
        self.assertIsNone(core.extract_trailing_json_object("[1, 2, 3]"))
        self.assertIsNone(core.extract_trailing_json_object('{"ok": true}\ntrailing text'))

    def test_stage2b_cloud_locks_reparse_matrix_zero_nlink_read_and_lock_fstat(self) -> None:
        import stat as stat_mod

        with tempfile.TemporaryDirectory(prefix="test-l0-s2b-") as tmp:
            root = Path(tmp).resolve()

            # 1. 云盘路径识别（含 My Drive / Shared drives / 共享云端硬盘 / .tmp.driveupload）与本机锁目录重定向
            for folder_name in ("My Drive", "Shared drives", "我的云端硬盘", "共享云端硬盘", "OneDrive - Lab"):
                cloud_file = root / folder_name / "proj" / "item.lock"
                self.assertTrue(core._is_cloud_sync_path(cloud_file), folder_name)
                redirected = core._effective_lock_path(cloud_file)
                self.assertEqual(redirected.parent, core._local_lock_root())
                self.assertFalse(cloud_file.exists())

            marker_dir = root / "plain_mount"
            (marker_dir / ".tmp.driveupload").mkdir(parents=True)
            self.assertTrue(core._is_cloud_sync_path(marker_dir / "sub" / "a.lock"))

            # 2. Windows 重解析点标签矩阵模拟：放行 WOF 与 Cloud，拒绝目录联接、未知标签及布尔值
            probe_f = root / "probe.txt"
            probe_f.write_text("ok", encoding="utf-8")
            real_st = probe_f.lstat()
            reparse_attr = getattr(stat_mod, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)

            class _FakeStat:
                def __init__(self, tag):
                    self.st_mode = real_st.st_mode
                    self.st_file_attributes = reparse_attr
                    self.st_reparse_tag = tag

            for safe_tag in (0x80000013, 0x80000017, 0x9000001A, 0x9000101A):
                with mock.patch.object(Path, "lstat", return_value=_FakeStat(safe_tag)):
                    self.assertFalse(core.is_reparse_or_link(probe_f), hex(safe_tag))

            for unsafe_tag in (0xA0000003, 0xA000000C, 0x8000001B, None, True):
                with mock.patch.object(Path, "lstat", return_value=_FakeStat(unsafe_tag)):
                    self.assertTrue(core.is_reparse_or_link(probe_f), repr(unsafe_tag))

            # 3. read_bounded_bytes(allow_zero_nlink=True) 放行 st_nlink==0 & st_ino!=0，拒绝 st_ino==0 与 st_nlink>=2
            class _NlinkProxy:
                def __init__(self, base_st: os.stat_result, nlink: int, ino: int) -> None:
                    self._base = base_st
                    self.st_nlink = nlink
                    self.st_ino = ino

                def __getattr__(self, item: str):
                    return getattr(self._base, item)

            orig_lstat = Path.lstat
            orig_fstat = os.fstat

            def _patch_nlink(nlink: int, ino: int):
                def _lstat(p: Path):
                    st = orig_lstat(p)
                    return _NlinkProxy(st, nlink, ino) if p.resolve() == probe_f.resolve() else st

                def _fstat(fd: int):
                    st = orig_fstat(fd)
                    return _NlinkProxy(st, nlink, ino) if os.path.samestat(st, real_st) else st

                return mock.patch.multiple(Path, lstat=_lstat), mock.patch.object(os, "fstat", _fstat)

            p1, p2 = _patch_nlink(0, max(real_st.st_ino, 12345))
            with p1, p2:
                with self.assertRaises(ValueError):
                    core.read_bounded_bytes(probe_f, 64, allow_zero_nlink=False)
                self.assertEqual(core.read_bounded_bytes(probe_f, 64, allow_zero_nlink=True), b"ok")

            p1, p2 = _patch_nlink(0, 0)
            with p1, p2:
                with self.assertRaises(ValueError):
                    core.read_bounded_bytes(probe_f, 64, allow_zero_nlink=True)

            p1, p2 = _patch_nlink(2, max(real_st.st_ino, 12345))
            with p1, p2:
                with self.assertRaises(ValueError):
                    core.read_bounded_bytes(probe_f, 64, allow_zero_nlink=True)

            # 4. advisory_file_lock 打开后 fstat 校验：拒绝硬链接锁文件并在异常时关闭描述符
            lock_a = root / "hl_a.lock"
            lock_b = root / "hl_b.lock"
            lock_a.write_bytes(b"")
            linked = True
            try:
                os.link(lock_a, lock_b)
            except OSError:
                linked = False
            if linked:
                with self.assertRaises(ValueError):
                    with core.advisory_file_lock(lock_b, timeout_sec=0.2):
                        pass

            # 5. POSIX dir_mode=0o700 拒绝异主或全局可写私有父目录
            priv_dir = root / "priv_check"
            priv_dir.mkdir()
            if os.name != "nt" and hasattr(os, "getuid"):
                os.chmod(priv_dir, 0o777)
                with self.assertRaises(ValueError):
                    core.atomic_write_text(priv_dir / "s.txt", "x", dir_mode=0o700)
                os.chmod(priv_dir, 0o700)
            else:
                class _ForeignDirStat:
                    st_mode = stat_mod.S_IFDIR | 0o700
                    st_uid = 9999
                    st_file_attributes = 0

                orig_ls = Path.lstat

                def _foreign_lstat(p: Path):
                    if p.resolve() == priv_dir.resolve():
                        return _ForeignDirStat()
                    return orig_ls(p)

                class _PosixOsProxy:
                    name = "posix"

                    @staticmethod
                    def getuid() -> int:
                        return 1000

                    def __getattr__(self, attr: str):
                        return getattr(os, attr)

                with (
                    mock.patch.object(core, "os", _PosixOsProxy()),
                    mock.patch.object(Path, "lstat", _foreign_lstat),
                ):
                    with self.assertRaises(ValueError):
                        core._ensure_safe_parent(priv_dir / "s.txt", dir_mode=0o700)

    def test_windows_extended_long_path_primitives(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l0-lp-") as tmp:
            root = Path(tmp).resolve()
            deep = root
            idx = 0
            while len(str(deep)) < 265:
                deep = deep / f"科学计算长路径目录片段{idx:02d}_边界核验"
                idx += 1
            sample = deep / "深层数据.txt"
            self.assertGreaterEqual(len(str(sample)), 260)

            core.atomic_write_text(sample, "深层长路径正文\n第二行\n", reject_hardlink=True)
            self.assertEqual(core.read_bounded_bytes(sample, 4096).decode("utf-8"), "深层长路径正文\n第二行\n")
            self.assertEqual(core.read_bounded_first_line(sample), "深层长路径正文\n".encode("utf-8"))

            excl = deep / "独占写入.bin"
            core.write_new_bytes(excl, b"long-path-bytes")
            self.assertEqual(core.read_bounded_bytes(excl, 4096), b"long-path-bytes")

            lock_f = deep / ".deep.lock"
            with core.advisory_file_lock(lock_f, timeout_sec=1.0):
                self.assertTrue(core.win_fs_path(lock_f).is_file())

            # 深层目录中的 Google Drive 同步标记须正常识别
            marker_dir = deep / "sync_probe"
            core.win_fs_path(marker_dir / ".tmp.driveupload").mkdir(parents=True, exist_ok=True)
            self.assertTrue(core._is_cloud_sync_path(marker_dir / "sub" / "doc.lock"))

            # fleet_profile.json 与本地覆盖在深层长路径下正常合并
            prof = deep / "fleet_profile.json"
            prof_local = deep / "fleet_profile.local.json"
            core.atomic_write_json(prof, {"a": 1, "b": {"x": 2}})
            core.atomic_write_json(prof_local, {"b": {"x": 9, "y": 3}})
            self.assertEqual(core.load_profile_with_local(prof), {"a": 1, "b": {"x": 9, "y": 3}})

            if os.name == "nt":
                ext_sample = Path("\\\\?\\" + os.path.normpath(str(sample)))
                self.assertEqual(core.strip_win_extended_drive(ext_sample), sample)
                self.assertTrue(core.is_safe_local_path(ext_sample))
                self.assertEqual(core.read_bounded_bytes(ext_sample, 4096).decode("utf-8"), "深层长路径正文\n第二行\n")
                self.assertTrue(core._is_cloud_sync_path(Path("\\\\?\\" + os.path.normpath(str(marker_dir / "sub" / "doc.lock")))))
                for bad_ext in (
                    Path(r"\\?\UNC\server\share\a.txt"),
                    Path(r"\\?\D:relative\a.txt"),
                    Path(r"\\?\D:\alpha\..\beta\a.txt"),
                ):
                    self.assertFalse(core.is_safe_local_path(bad_ext), str(bad_ext))
                    with self.assertRaises(ValueError):
                        core.read_bounded_bytes(bad_ext, 64)

    def test_quote_sqlite_ident_and_readonly_sqlite_snapshot(self) -> None:
        import sqlite3

        # 1. quote_sqlite_ident 安全转义双引号、空格与关键字
        self.assertEqual(core.quote_sqlite_ident("session_v2"), '"session_v2"')
        self.assertEqual(core.quote_sqlite_ident('a"b'), '"a""b"')
        self.assertEqual(core.quote_sqlite_ident("select name"), '"select name"')

        with tempfile.TemporaryDirectory(prefix="test-l0-sql-") as tmp:
            root = Path(tmp).resolve()
            db = root / "sample.db"

            # 2. 不存在的库抛 FileNotFoundError；目录、越界参数与含 '..' 路径抛 ValueError
            with self.assertRaises(FileNotFoundError):
                with core.readonly_sqlite_snapshot(root / "missing.db"):
                    pass
            with self.assertRaises(ValueError):
                with core.readonly_sqlite_snapshot(root):
                    pass
            with self.assertRaises(ValueError):
                with core.readonly_sqlite_snapshot(root / "sub" / ".." / "sample.db"):
                    pass
            with self.assertRaises(ValueError):
                with core.readonly_sqlite_snapshot(db, max_bytes=-1):
                    pass

            # 3. 构造 WAL 模式未 checkpoint 数据库，验证 WAL 帧可见性、只读写入拒绝、活动写锁兼容与临时目录彻底清理
            writer = sqlite3.connect(db)
            try:
                writer.execute("PRAGMA journal_mode=WAL")
                writer.execute("PRAGMA wal_autocheckpoint=0")
                writer.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, body TEXT)")
                writer.execute("INSERT INTO items VALUES (1, 'wal_frame_one')")
                writer.commit()
                wal = Path(str(db) + "-wal")
                self.assertTrue(wal.is_file())
                self.assertGreater(wal.stat().st_size, 0)

                created_dirs: list[Path] = []
                orig_mkdtemp = tempfile.mkdtemp

                def _spy_mkdtemp(*args, **kwargs) -> str:
                    res = orig_mkdtemp(*args, **kwargs)
                    created_dirs.append(Path(res))
                    return res

                mtime_before = db.stat().st_mtime_ns
                with mock.patch("tempfile.mkdtemp", side_effect=_spy_mkdtemp):
                    with core.readonly_sqlite_snapshot(db) as conn:
                        self.assertEqual(len(created_dirs), 1)
                        self.assertTrue(created_dirs[0].is_dir())
                        self.assertEqual(conn.execute("PRAGMA query_only").fetchone()[0], 1)
                        self.assertEqual(conn.execute("SELECT id, body FROM items").fetchall(), [(1, "wal_frame_one")])
                        with self.assertRaises(sqlite3.OperationalError):
                            conn.execute("INSERT INTO items VALUES (99, 'forbidden')")
                self.assertFalse(created_dirs[0].exists(), "快照退出后须彻底删除 ug_sql_ 临时目录")
                self.assertEqual(db.stat().st_mtime_ns, mtime_before)

                # 活动写事务占用锁期间（Windows 下锁住 -shm 锁区），仍可无损读取已提交 WAL 帧且不泄漏未提交行
                writer.execute("BEGIN IMMEDIATE")
                writer.execute("INSERT INTO items VALUES (2, 'uncommitted_row')")
                with core.readonly_sqlite_snapshot(db) as conn:
                    self.assertEqual(conn.execute("SELECT id, body FROM items").fetchall(), [(1, "wal_frame_one")])
                writer.commit()

                # 提交第二帧（仍未 checkpoint）后，新快照立即可见全部两行
                with core.readonly_sqlite_snapshot(db) as conn:
                    self.assertEqual(
                        conn.execute("SELECT id, body FROM items ORDER BY id").fetchall(),
                        [(1, "wal_frame_one"), (2, "uncommitted_row")],
                    )

                # 4. 超限拒绝：主库超限与 -wal 旁文件超限均抛 ValueError 并清理临时目录
                with self.assertRaises(ValueError):
                    with core.readonly_sqlite_snapshot(db, max_bytes=16):
                        pass

                wal_size = wal.stat().st_size
                db_size = db.stat().st_size
                if wal_size > db_size:
                    created_dirs.clear()
                    with mock.patch("tempfile.mkdtemp", side_effect=_spy_mkdtemp):
                        with self.assertRaises(ValueError):
                            with core.readonly_sqlite_snapshot(db, max_bytes=db_size):
                                pass
                    self.assertEqual(len(created_dirs), 1)
                    self.assertFalse(created_dirs[0].exists())

                # 5. 异常在上下文内抛出时仍须关闭连接并清理临时目录
                created_dirs.clear()
                with mock.patch("tempfile.mkdtemp", side_effect=_spy_mkdtemp):
                    with self.assertRaises(RuntimeError):
                        with core.readonly_sqlite_snapshot(db) as conn:
                            self.assertEqual(conn.execute("SELECT COUNT(*) FROM items").fetchone()[0], 2)
                            raise RuntimeError("caller_abort")
                self.assertEqual(len(created_dirs), 1)
                self.assertFalse(created_dirs[0].exists())
            finally:
                writer.close()

            # 6. 符号链接与硬链接拒绝（主库与 -wal 旁文件）
            plain_db = root / "plain.db"
            c_plain = sqlite3.connect(plain_db)
            c_plain.execute("CREATE TABLE k (v TEXT)")
            c_plain.execute("INSERT INTO k VALUES ('ok')")
            c_plain.commit()
            c_plain.close()

            # 模拟 -wal 旁文件为重解析点或符号链接，且确保临时目录被清理
            wal_fake = Path(str(plain_db) + "-wal")
            wal_fake.write_bytes(b"sidecar")
            orig_reparse = core.is_reparse_or_link

            def _wal_is_link(p: Path) -> bool:
                if core.strip_win_extended_drive(p).absolute() == wal_fake.absolute():
                    return True
                return orig_reparse(p)

            created_dirs_link: list[Path] = []
            orig_mkdtemp_link = tempfile.mkdtemp

            def _spy_mkdtemp_link(*args, **kwargs) -> str:
                res = orig_mkdtemp_link(*args, **kwargs)
                created_dirs_link.append(Path(res))
                return res

            with (
                mock.patch.object(core, "is_reparse_or_link", side_effect=_wal_is_link),
                mock.patch("tempfile.mkdtemp", side_effect=_spy_mkdtemp_link),
            ):
                with self.assertRaises(ValueError):
                    with core.readonly_sqlite_snapshot(plain_db):
                        pass
            if created_dirs_link:
                self.assertFalse(created_dirs_link[0].exists())
            wal_fake.unlink()

            sym_db = root / "sym.db"
            try:
                os.symlink(plain_db, sym_db)
            except OSError:
                sym_db = None
            if sym_db is not None:
                with self.assertRaises(ValueError):
                    with core.readonly_sqlite_snapshot(sym_db):
                        pass

            hl_db = root / "hardlink.db"
            try:
                os.link(plain_db, hl_db)
            except OSError:
                hl_db = None
            if hl_db is not None:
                with self.assertRaises(ValueError):
                    with core.readonly_sqlite_snapshot(hl_db, allow_zero_nlink=True):
                        pass

            # 7. allow_zero_nlink=True 放行虚拟盘 st_nlink==0 且 st_ino!=0，False 时拒绝
            real_st = plain_db.lstat()

            class _ZeroNlinkProxy:
                def __init__(self, base_st: os.stat_result) -> None:
                    self._base = base_st
                    self.st_nlink = 0
                    self.st_ino = max(base_st.st_ino, 54321)

                def __getattr__(self, item: str):
                    return getattr(self._base, item)

            orig_lstat = Path.lstat
            orig_fstat = os.fstat

            def _zero_lstat(p: Path):
                st = orig_lstat(p)
                return _ZeroNlinkProxy(st) if p.resolve() == plain_db.resolve() else st

            def _zero_fstat(fd: int):
                st = orig_fstat(fd)
                return _ZeroNlinkProxy(st) if os.path.samestat(st, real_st) else st

            with mock.patch.object(Path, "lstat", _zero_lstat), mock.patch.object(os, "fstat", _zero_fstat):
                with self.assertRaises(ValueError):
                    with core.readonly_sqlite_snapshot(plain_db, allow_zero_nlink=False):
                        pass
                with core.readonly_sqlite_snapshot(plain_db, allow_zero_nlink=True) as conn:
                    self.assertEqual(conn.execute("SELECT v FROM k").fetchall(), [("ok",)])

            # 8. 深层超长路径 (>=260 字符) SQLite 只读快照读取
            deep = root
            idx = 0
            while len(str(deep)) < 260:
                deep = deep / f"sqlite_long_path_segment_{idx:02d}_check"
                idx += 1
            core.win_fs_path(deep).mkdir(parents=True, exist_ok=True)
            long_db = deep / "long_snap.db"
            core.atomic_write_bytes(long_db, plain_db.read_bytes())
            self.assertGreaterEqual(len(str(long_db)), 260)
            with core.readonly_sqlite_snapshot(long_db) as conn:
                self.assertEqual(conn.execute("SELECT v FROM k").fetchall(), [("ok",)])

    def test_a01_a02_a03_sqlite_snapshot_total_budget_stat_retry_and_win_cleanup(self) -> None:
        import shutil
        import sqlite3

        with tempfile.TemporaryDirectory(prefix="test-l0-a01-a03-") as tmp:
            root = Path(tmp).resolve()
            db = root / "budget_retry.db"
            writer = sqlite3.connect(db)
            try:
                writer.execute("PRAGMA journal_mode = WAL")
                writer.execute("PRAGMA wal_autocheckpoint = 0")
                writer.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, body TEXT)")
                writer.execute("INSERT INTO items VALUES (1, ?)", ("x" * 12000,))
                writer.commit()
                wal = Path(str(db) + "-wal")
                self.assertTrue(wal.is_file())
                db_size = db.stat().st_size
                wal_size = wal.stat().st_size
                self.assertGreater(db_size, 0)
                self.assertGreater(wal_size, 0)

                # A02: 单文件均 <= budget，但主库 + -wal 合计 > budget，必须按总预算拒绝并清理临时目录
                budget = max(db_size, wal_size) + 1
                self.assertLess(budget, db_size + wal_size)
                created_dirs: list[Path] = []
                orig_mkdtemp = tempfile.mkdtemp

                def _spy_mkdtemp(*args, **kwargs) -> str:
                    d = orig_mkdtemp(*args, **kwargs)
                    created_dirs.append(Path(d))
                    return d

                with mock.patch("tempfile.mkdtemp", side_effect=_spy_mkdtemp):
                    with self.assertRaises(ValueError) as ctx:
                        with core.readonly_sqlite_snapshot(db, max_bytes=budget):
                            pass
                self.assertIn("超出体积上限", str(ctx.exception))
                self.assertEqual(len(created_dirs), 1)
                self.assertFalse(created_dirs[0].exists())

                shm = Path(str(db) + "-shm")
                shm_size = shm.stat().st_size if shm.exists() else 0
                with core.readonly_sqlite_snapshot(db, max_bytes=db_size + wal_size + shm_size + 4096) as conn:
                    self.assertEqual(conn.execute("SELECT COUNT(*) FROM items").fetchone()[0], 1)

                # A01: 首次复制期间 -wal 发生变化时清理旧临时目录并在新目录重试 1 次成功；两次均变化则报“身份变化”
                orig_sig = core._sqlite_stat_sig
                sig_calls = {"wal_n": 0}

                def _flaky_sig(path: Path, *, optional: bool):
                    real = orig_sig(path, optional=optional)
                    if str(path).endswith("-wal"):
                        sig_calls["wal_n"] += 1
                        if sig_calls["wal_n"] == 2 and real is not None:
                            return (real[0], real[1] + 1, real[2] + 64)
                    return real

                created_dirs.clear()
                with (
                    mock.patch("tempfile.mkdtemp", side_effect=_spy_mkdtemp),
                    mock.patch.object(core, "_sqlite_stat_sig", side_effect=_flaky_sig),
                ):
                    with core.readonly_sqlite_snapshot(db) as conn:
                        self.assertEqual(conn.execute("SELECT COUNT(*) FROM items").fetchone()[0], 1)
                        self.assertEqual(len(created_dirs), 2)
                        self.assertFalse(created_dirs[0].exists(), "首次重试前须清理旧临时目录")
                        self.assertTrue(created_dirs[1].exists())
                self.assertFalse(created_dirs[1].exists())

                # 两次均发生并发变化时失败并清理全部临时目录
                sig_calls["wal_n"] = 0

                def _always_mismatch_sig(path: Path, *, optional: bool):
                    real = orig_sig(path, optional=optional)
                    if str(path).endswith("-wal"):
                        sig_calls["wal_n"] += 1
                        if sig_calls["wal_n"] in (2, 4) and real is not None:
                            return (real[0], real[1] + 99, real[2] + 128)
                    return real

                created_dirs.clear()
                with (
                    mock.patch("tempfile.mkdtemp", side_effect=_spy_mkdtemp),
                    mock.patch.object(core, "_sqlite_stat_sig", side_effect=_always_mismatch_sig),
                ):
                    with self.assertRaises(ValueError) as ctx2:
                        with core.readonly_sqlite_snapshot(db):
                            pass
                self.assertIn("身份变化", str(ctx2.exception))
                self.assertEqual(len(created_dirs), 2)
                self.assertTrue(all(not d.exists() for d in created_dirs))

                # A03: Windows 短暂句柄占用触发 (0.01, 0.03, 0.08) 有界退避重试清理
                snap_target = root / "transient_snap_dir"
                snap_target.mkdir()
                (snap_target / "a.db").write_bytes(b"ok")
                orig_rmtree = shutil.rmtree
                rm_calls = {"n": 0}
                sleeps: list[float] = []

                def _flaky_rmtree(p, *args, **kwargs):
                    if not kwargs.get("ignore_errors") and rm_calls["n"] < 2:
                        rm_calls["n"] += 1
                        err = PermissionError("busy")
                        err.winerror = 32
                        raise err
                    return orig_rmtree(p, *args, **kwargs)

                with (
                    mock.patch.object(core.os, "name", "nt"),
                    mock.patch.object(core.time, "sleep", side_effect=sleeps.append),
                    mock.patch.object(shutil, "rmtree", side_effect=_flaky_rmtree),
                ):
                    core._rmtree_snap_dir(snap_target)
                self.assertEqual(sleeps, [0.01, 0.03])
                self.assertFalse(snap_target.exists())
            finally:
                writer.close()

    def test_wave4_shm_snapshot_recovery_and_posix_parent_topdown_guard(self) -> None:
        import sqlite3
        import stat as stat_mod

        with tempfile.TemporaryDirectory(prefix="test-l0-w4-") as tmp:
            root = Path(tmp).resolve()
            db = root / "shm_guard.db"
            writer = sqlite3.connect(db)
            try:
                writer.execute("PRAGMA journal_mode = WAL")
                writer.execute("PRAGMA wal_autocheckpoint = 0")
                writer.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, v TEXT)")
                writer.execute("INSERT INTO t VALUES (1, 'alpha')")
                writer.commit()
                wal = Path(str(db) + "-wal")
                shm = Path(str(db) + "-shm")
                self.assertTrue(wal.is_file())
                self.assertTrue(shm.is_file())
                db_size = db.stat().st_size
                wal_size = wal.stat().st_size
                shm_size = shm.stat().st_size
                self.assertGreater(shm_size, 0)

                # 1. 主库 + -wal 未超限但加上 -shm 超出总 max_bytes 预算时，拒绝快照并清理临时目录
                tight_budget = db_size + wal_size + (shm_size // 2)
                self.assertLess(tight_budget, db_size + wal_size + shm_size)
                with self.assertRaises(ValueError):
                    with core.readonly_sqlite_snapshot(db, max_bytes=tight_budget):
                        pass

                # 2. 复制前后仅 -shm 指纹变化（主库与 -wal 一致）：删除快照内临时 -shm 并单次打开成功
                orig_sig = core._sqlite_stat_sig
                shm_calls = {"n": 0}

                def _shm_changed_sig(path: Path, *, optional: bool):
                    real = orig_sig(path, optional=optional)
                    if str(path).endswith("-shm"):
                        shm_calls["n"] += 1
                        if shm_calls["n"] == 2 and real is not None:
                            return (real[0], real[1] + 7, real[2])
                    return real

                created_dirs: list[Path] = []
                orig_mkdtemp = tempfile.mkdtemp

                def _spy_mkdtemp(*args, **kwargs) -> str:
                    d = orig_mkdtemp(*args, **kwargs)
                    created_dirs.append(Path(d))
                    return d

                with (
                    mock.patch("tempfile.mkdtemp", side_effect=_spy_mkdtemp),
                    mock.patch.object(core, "_sqlite_stat_sig", side_effect=_shm_changed_sig),
                ):
                    with core.readonly_sqlite_snapshot(db) as conn:
                        self.assertEqual(len(created_dirs), 1)
                        self.assertEqual(conn.execute("SELECT v FROM t").fetchall(), [("alpha",)])
                self.assertFalse(created_dirs[0].exists())

                # 3. 首次 ?mode=ro 校验因快照 -shm 状态失配抛 OperationalError 时，移除临时 -shm 后重试打开成功
                orig_connect = sqlite3.connect
                connect_attempts = {"n": 0, "first_had_shm": False, "second_had_shm": True}

                def _flaky_shm_connect(uri_str: str, *args, **kwargs):
                    connect_attempts["n"] += 1
                    snap_shm_present = bool(created_dirs) and (created_dirs[-1] / "shm_guard.db-shm").exists()
                    if connect_attempts["n"] == 1:
                        connect_attempts["first_had_shm"] = snap_shm_present
                        raise sqlite3.OperationalError("unable to open shared memory index")
                    connect_attempts["second_had_shm"] = snap_shm_present
                    return orig_connect(uri_str, *args, **kwargs)

                created_dirs.clear()
                with (
                    mock.patch("tempfile.mkdtemp", side_effect=_spy_mkdtemp),
                    mock.patch.object(sqlite3, "connect", side_effect=_flaky_shm_connect),
                ):
                    with core.readonly_sqlite_snapshot(db) as conn:
                        self.assertEqual(conn.execute("SELECT v FROM t").fetchall(), [("alpha",)])
                self.assertEqual(connect_attempts["n"], 2)
                self.assertTrue(connect_attempts["first_had_shm"])
                self.assertFalse(connect_attempts["second_had_shm"])
                self.assertFalse(created_dirs[0].exists())
            finally:
                writer.close()

            # 4. POSIX _ensure_safe_parent 自顶向下逐级创建缺失父目录，并在 chmod 前通过 lstat 拦截中间层符号链接或异主替换
            mkdir_order: list[tuple[Path, int]] = []
            chmod_targets: list[Path] = []

            class _GoodDirStat:
                st_mode = stat_mod.S_IFDIR | 0o700
                st_uid = 1000
                st_file_attributes = 0

            class _SymlinkStat:
                st_mode = stat_mod.S_IFLNK | 0o777
                st_uid = 1000
                st_file_attributes = 0

            class _ForeignIntermediateStat:
                st_mode = stat_mod.S_IFDIR | 0o755
                st_uid = 2002
                st_file_attributes = 0

            existing_base = root / "posix_base"
            existing_base.mkdir()
            deep_target = existing_base / "mid_a" / "mid_b" / "state.json"
            created_set: set[Path] = set()

            class _PosixProxy:
                name = "posix"

                @staticmethod
                def getuid() -> int:
                    return 1000

                @staticmethod
                def mkdir(p, mode=0o777) -> None:
                    clean_p = core.strip_win_extended_drive(Path(p)).resolve()
                    mkdir_order.append((clean_p, mode))
                    created_set.add(clean_p)
                    os.mkdir(p, mode)

                @staticmethod
                def chmod(p, mode) -> None:
                    chmod_targets.append(core.strip_win_extended_drive(Path(p)).resolve())

                def __getattr__(self, attr: str):
                    return getattr(os, attr)

            orig_lstat = Path.lstat

            def _good_lstat(p: Path):
                rp = core.strip_win_extended_drive(p).resolve()
                if rp in created_set or rp == existing_base.resolve():
                    return _GoodDirStat()
                return orig_lstat(p)

            with (
                mock.patch.object(core, "os", _PosixProxy()),
                mock.patch.object(Path, "lstat", _good_lstat),
            ):
                resolved = core._ensure_safe_parent(deep_target, dir_mode=0o700)
            self.assertEqual(resolved, deep_target.absolute())
            self.assertEqual(
                mkdir_order,
                [
                    ((existing_base / "mid_a").resolve(), 0o700),
                    ((existing_base / "mid_a" / "mid_b").resolve(), 0o700),
                ],
            )
            self.assertEqual(
                chmod_targets,
                [
                    (existing_base / "mid_a").resolve(),
                    (existing_base / "mid_a" / "mid_b").resolve(),
                ],
            )

            # 中间层被并发替换为符号链接或异主目录时，必须在调用 os.chmod 前立即抛出 ValueError
            for idx_case, bad_stat in enumerate((_SymlinkStat(), _ForeignIntermediateStat())):
                race_base = root / f"race_base_{idx_case}"
                race_base.mkdir()
                mid_dir = (race_base / "attacked_mid").resolve()
                leaf_file = race_base / "attacked_mid" / "leaf_dir" / "item.json"
                chmod_race: list[Path] = []
                race_created: set[Path] = set()

                class _RacePosixProxy:
                    name = "posix"

                    @staticmethod
                    def getuid() -> int:
                        return 1000

                    @staticmethod
                    def mkdir(p, mode=0o777) -> None:
                        clean_p = core.strip_win_extended_drive(Path(p)).resolve()
                        race_created.add(clean_p)
                        raise FileExistsError(str(p))

                    @staticmethod
                    def chmod(p, mode) -> None:
                        chmod_race.append(core.strip_win_extended_drive(Path(p)).resolve())

                    def __getattr__(self, attr: str):
                        return getattr(os, attr)

                def _race_lstat(p: Path, target_mid: Path = mid_dir, injected=bad_stat, seen=race_created, base_d=race_base):
                    rp = core.strip_win_extended_drive(p).resolve()
                    if rp == target_mid and rp in seen:
                        return injected
                    if rp == base_d.resolve():
                        return _GoodDirStat()
                    return orig_lstat(p)

                with (
                    mock.patch.object(core, "os", _RacePosixProxy()),
                    mock.patch.object(Path, "lstat", _race_lstat),
                ):
                    with self.assertRaises(ValueError):
                        core._ensure_safe_parent(leaf_file, dir_mode=0o700)
                self.assertEqual(chmod_race, [], "中间层身份异常时严禁调用跟随符号链接的 os.chmod")


class TestV700Wave1ACore(unittest.TestCase):
    def test_parse_terminal_verdict_strict_last_line_and_symmetric_markdown(self) -> None:
        valid_cases = [
            ("VERDICT: APPROVE", "APPROVE"),
            ("verdict:\treject\n\n   \n", "REJECT"),
            ("前置分析完毕。\n**VERDICT: NEEDS_EVIDENCE**  ", "NEEDS_EVIDENCE"),
            ("结论如下：\n`VERDICT: approve`\n", "APPROVE"),
            ("上轮结论，暂不建议封版；本轮全部原文行号与反例样例均已核实无误。\nVERDICT: APPROVE", "APPROVE"),
            ("示例：VERDICT: REJECT\n**VERDICT: APPROVE**", "APPROVE"),
        ]
        for text, expected in valid_cases:
            with self.subTest(valid=text):
                self.assertEqual(core.parse_terminal_verdict(text), expected)

        invalid_cases = [
            "",
            "   \n\t\n",
            "**VERDICT: APPROVE`",
            "`VERDICT: APPROVE**",
            "``VERDICT: APPROVE`",
            "`VERDICT: APPROVE``",
            "**VERDICT: APPROVE*",
            "*VERDICT: APPROVE**",
            "*VERDICT: APPROVE*",
            "VERDICT: APPROVE\n补充一句收尾备注。",
            "VERDICT: REJECT\n以上是原文。",
            "> VERDICT: APPROVE",
            "- VERDICT: APPROVE",
            "示例：VERDICT: APPROVE",
            "VERDICT: APPROVE (附条件)",
            "```text\nVERDICT: APPROVE\n```",
            "VERDICT: UNKNOWN_TOKEN",
        ]
        for text in invalid_cases:
            with self.subTest(invalid=text):
                self.assertIsNone(core.parse_terminal_verdict(text))

    def test_local_state_receipt_dir_single_source_and_create_modes(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l0-rcpt-dir-") as tmp:
            root = Path(tmp).resolve()
            proj = root / "project_a"
            proj.mkdir()
            state_override = root / "receipt_state"
            with mock.patch.dict(os.environ, {"UGUARD_RECEIPT_STATE_DIR": str(state_override)}, clear=False):
                ro_dir = core.local_state_receipt_dir(proj)
                self.assertIsNotNone(ro_dir)
                assert ro_dir is not None
                self.assertEqual(ro_dir.parent, state_override)
                self.assertFalse(ro_dir.exists(), "默认只读查询不得创建目录")

                rw_dir = core.local_state_receipt_dir(proj, create=True)
                self.assertEqual(rw_dir, ro_dir)
                self.assertTrue(ro_dir.is_dir(), "create=True 须创建目录")

            bad_state = root / "unsafe_link_state"
            with (
                mock.patch.dict(os.environ, {"UGUARD_RECEIPT_STATE_DIR": str(bad_state)}, clear=False),
                mock.patch.object(core, "is_safe_local_path", return_value=False),
            ):
                self.assertIsNone(core.local_state_receipt_dir(proj))
                with self.assertRaises(ValueError):
                    core.local_state_receipt_dir(proj, create=True)

    def test_readonly_sqlite_snapshot_rejects_nonempty_or_unsafe_journal(self) -> None:
        import contextlib
        import sqlite3

        with tempfile.TemporaryDirectory(prefix="test-l0-journal-") as tmp:
            root = Path(tmp).resolve()
            db = root / "classic.db"
            with contextlib.closing(sqlite3.connect(db)) as conn:
                conn.execute("CREATE TABLE items (k INTEGER PRIMARY KEY, v TEXT)")
                conn.execute("INSERT INTO items VALUES (1, 'committed')")
                conn.commit()

            journal = Path(str(db) + "-journal")
            # 1. PERSIST 模式下残留的 0 字节独立普通文件允许只读快照
            journal.touch()
            with core.readonly_sqlite_snapshot(db) as conn:
                self.assertEqual(conn.execute("SELECT k, v FROM items").fetchall(), [(1, "committed")])
            journal.unlink()

            # 2. 复制前与复制后出现非空 -journal、目录或硬链接均须拒绝并清理临时目录
            orig_copy = core._copy_sqlite_member
            orig_mkdtemp = tempfile.mkdtemp

            for stage in ("before", "after"):
                for kind in ("nonempty", "directory"):
                    with self.subTest(stage=stage, kind=kind):
                        created_dirs: list[Path] = []

                        def _spy_mkdtemp(*args, **kwargs) -> str:
                            d = orig_mkdtemp(*args, **kwargs)
                            created_dirs.append(Path(d))
                            return d

                        def _make_journal() -> None:
                            if kind == "nonempty":
                                journal.write_bytes(b"\xd9\xd5\x05\xf9\x20\xa1\x63\xd7" + b"\x00" * 64)
                            else:
                                journal.mkdir()

                        if stage == "before":
                            _make_journal()

                        def _copy_hook(src: Path, dst: Path, **kwargs):
                            n = orig_copy(src, dst, **kwargs)
                            if stage == "after" and src == db and not journal.exists():
                                _make_journal()
                            return n

                        try:
                            with (
                                mock.patch("tempfile.mkdtemp", side_effect=_spy_mkdtemp),
                                mock.patch.object(core, "_copy_sqlite_member", side_effect=_copy_hook),
                            ):
                                with self.assertRaises(ValueError):
                                    with core.readonly_sqlite_snapshot(db):
                                        self.fail("存在热回滚日志 -journal 时不得返回脏快照")
                            self.assertTrue(all(not d.exists() for d in created_dirs), "失败后须清理快照临时目录")
                        finally:
                            if journal.is_dir():
                                journal.rmdir()
                            else:
                                journal.unlink(missing_ok=True)

    def test_readonly_sqlite_snapshot_closes_connection_on_base_exception(self) -> None:
        import contextlib
        import sqlite3

        with tempfile.TemporaryDirectory(prefix="test-l0-baseexc-") as tmp:
            root = Path(tmp).resolve()
            db = root / "baseexc.db"
            with contextlib.closing(sqlite3.connect(db)) as conn:
                conn.execute("CREATE TABLE items (k INTEGER PRIMARY KEY, v TEXT)")
                conn.execute("INSERT INTO items VALUES (1, 'ok')")
                conn.commit()

            real_connect = sqlite3.connect
            orig_mkdtemp = tempfile.mkdtemp
            created_dirs: list[Path] = []
            closed_flags: list[bool] = []

            def _spy_mkdtemp(*args, **kwargs) -> str:
                d = orig_mkdtemp(*args, **kwargs)
                created_dirs.append(Path(d))
                return d

            class _InterruptingConnProxy:
                def __init__(self, inner: sqlite3.Connection) -> None:
                    self._inner = inner

                def execute(self, sql: str, *args, **kwargs):
                    if "sqlite_master" in sql:
                        raise KeyboardInterrupt("模拟只读快照校验中途中断")
                    return self._inner.execute(sql, *args, **kwargs)

                def close(self) -> None:
                    closed_flags.append(True)
                    self._inner.close()

            def _interrupting_connect(*args, **kwargs):
                return _InterruptingConnProxy(real_connect(*args, **kwargs))

            with (
                mock.patch("tempfile.mkdtemp", side_effect=_spy_mkdtemp),
                mock.patch("sqlite3.connect", side_effect=_interrupting_connect),
            ):
                with self.assertRaises(KeyboardInterrupt):
                    with core.readonly_sqlite_snapshot(db):
                        self.fail("校验阶段抛出 KeyboardInterrupt 时不应进入上下文体")

            self.assertEqual(closed_flags, [True], "_open_ro_validated 在 BaseException 时必须关闭连接释放句柄")
            self.assertTrue(
                created_dirs and all(not d.exists() for d in created_dirs),
                f"句柄关闭后临时快照目录须在 Windows 上完整清理: {created_dirs}",
            )


if __name__ == "__main__":
    unittest.main()
