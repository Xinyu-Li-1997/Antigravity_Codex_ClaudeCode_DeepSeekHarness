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


if __name__ == "__main__":
    unittest.main()
