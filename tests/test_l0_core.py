# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""L0 基础核心（原子写、锁、重解析点/路径安全、有界 LF JSONL、配置深合并）单元测试。"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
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
            with core.advisory_file_lock(lock_path, timeout_sec=1.0):
                pass

    def test_safe_local_path_and_bounded_read(self) -> None:
        with tempfile.TemporaryDirectory(prefix="test-l0-safe-") as tmp:
            root = Path(tmp)
            normal = root / "data.bin"
            normal.write_bytes(b"0123456789")
            self.assertTrue(core.is_safe_local_path(normal))
            self.assertEqual(core.read_bounded_bytes(normal, 16), b"0123456789")
            with self.assertRaises(ValueError):
                core.read_bounded_bytes(normal, 5)
            # 确认云盘安全重解析点标签集合包含 OneDrive / Cloud / WOF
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


if __name__ == "__main__":
    unittest.main()
