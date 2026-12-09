# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""Exercise preflight and preservation through the normal sandbox installer."""
from __future__ import annotations

import codecs
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest

import install


ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "template/user-guard/rules/AGENTS.md"


class InstallPreservationTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.flags = ["--app", "all", "--no-zotero", "--skip-test", "--no-model-config",
                      "--target-dir", str(self.root / "agy/plugins/user-guard"),
                      "--codex-home", str(self.root / "codex"), "--claude-home", str(self.root / "claude"),
                      "--dsh-home", str(self.root / "dsh")]

    def run_install(self, *args):
        return subprocess.run([sys.executable, "-B", "-X", "utf8", str(ROOT / "install.py"), *self.flags, *args],
                              capture_output=True, text=True, encoding="utf-8", timeout=120)

    def test_unsigned_personal_rules_roundtrip_exactly(self):
        target = self.root / "AGENTS.md"
        for newline, bom in ((b"\n", b""), (b"\r\n", codecs.BOM_UTF8)):
            for heading in ("# My rules", "# 用户规则（全局生效）"):
                with self.subTest(newline=newline, heading=heading):
                    body = "\n\n".join((heading, "- **R0. My own rule**\n- **R5. My own convention**",
                                         "Keep double precision.  ", "## 工具与运行环境",
                                         "- R10. My own toolchain.", "Last line without a newline.  ")).encode()
                    original = bom + body.replace(b"\n", newline)
                    target.write_bytes(original)
                    for dry in (True, False, False):
                        install._sync_global_rules(TEMPLATE, target, "Codex", dry, client="codex")
                        self.assertIn(original[len(bom):], target.read_bytes())
                        if dry:
                            self.assertEqual(original, target.read_bytes())
                    self.assertTrue(install._rules_equal(target.read_bytes(), TEMPLATE.read_bytes(), client="codex"))
                    install._uninstall_global_rules(target, "Codex", False)
                    self.assertEqual(original, target.read_bytes())

    def test_existing_fences_preserve_custom_spacing_and_final_newline(self):
        target = self.root / "AGENTS.md"
        before = "  # Personal\r\n\r\n\r\n"
        after = "\r\n\r\n- **R10. Local compiler**\r\nR11. Keep this label.\r\n  Private tail.  "
        target.write_bytes(codecs.BOM_UTF8 + (before + install._MANAGED_RULES_START_MARKER +
                           "\r\nold\r\n" + install._MANAGED_RULES_END_MARKER + "\r\n" + after).encode())
        install._sync_global_rules(TEMPLATE, target, "Codex", False, client="codex")
        self.assertTrue(target.read_bytes().startswith(codecs.BOM_UTF8 + before.encode()))
        self.assertTrue(target.read_bytes().endswith(after.encode()))
        synced = target.read_bytes()
        self.assertTrue(install._rules_equal(synced, TEMPLATE.read_bytes(), client="codex"))
        changed = synced.replace(b"**R0.", b"**Z0.", 1)
        self.assertNotEqual(changed, synced)
        self.assertFalse(install._rules_equal(changed, TEMPLATE.read_bytes(), client="codex"))
        install._sync_global_rules(TEMPLATE, target, "Codex", False, client="codex")
        self.assertEqual(target.read_bytes(), synced)
        install._uninstall_global_rules(target, "Codex", False)
        self.assertEqual(target.read_bytes(), codecs.BOM_UTF8 + (before + after).encode())

    def test_bad_rules_leave_all_targets_untouched(self):
        for name, fname in (("codex", "AGENTS.md"), ("claude", "CLAUDE.md"), ("dsh", "AGENTS.md")):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as td:
                old_root = str(self.root)
                root = Path(td).resolve()
                flags = [x.replace(old_root, str(root)) for x in self.flags]
                file = root / name / fname
                file.parent.mkdir()
                file.write_text(install._MANAGED_RULES_END_MARKER + "\n", encoding="utf-8")
                for dry in (["--dry-run"], []):
                    proc = subprocess.run([sys.executable, "-B", "-X", "utf8", str(ROOT / "install.py"), *flags, *dry],
                                          capture_output=True, text=True, encoding="utf-8", timeout=120)
                    self.assertNotEqual(proc.returncode, 0, proc.stdout)
                    self.assertIn("围栏", proc.stderr)
                    self.assertEqual(set(root.rglob("*")), {file.parent, file})

    def test_local_hook_module_survives_install_repeat_and_uninstall(self):
        for client in ("codex", "claude"):
            hooks = self.root / client / "hooks"
            (hooks / "_lib").mkdir(parents=True)
            (hooks / "_lib/user_solver.py").write_bytes(b"VALUE = 64\n")
            (hooks / "solver_check.py").write_bytes(b"from _lib.user_solver import VALUE\nassert VALUE == 64\n")
        for args in ([], [], ["--uninstall"]):
            proc = self.run_install(*args)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            for client in ("codex", "claude"):
                hooks = self.root / client / "hooks"
                with self.subTest(client=client, stage=args):
                    self.assertEqual((hooks / "_lib/user_solver.py").read_bytes(), b"VALUE = 64\n")
                    subprocess.run([sys.executable, "-B", str(hooks / "solver_check.py")], check=True)

    def test_malformed_final_client_cannot_partially_uninstall_earlier_clients(self):
        result = self.run_install()
        self.assertEqual(result.returncode, 0, result.stderr)
        (self.root / "dsh/AGENTS.md").write_text(install._MANAGED_RULES_END_MARKER, encoding="utf-8")
        def snapshot():
            return {p.relative_to(self.root): p.read_bytes() if p.is_file() else None for p in self.root.rglob("*")}
        before = snapshot()
        result = self.run_install("--uninstall")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("围栏", result.stderr)
        self.assertTrue(snapshot() == before, "a later client's invalid rules changed earlier clients")

    def test_repeated_uninstall_preserves_only_private_plugin_remnant(self):
        self.assertEqual(self.run_install().returncode, 0)
        plugin = self.root / "agy/plugins/user-guard"
        private = plugin / "skills/cae-harness/fleet_profile.local.json"
        private.write_bytes(b'{"custom": true}\n')
        for _ in range(2):
            result = self.run_install("--uninstall")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(private.read_bytes(), b'{"custom": true}\n')
        foreign = plugin / "foreign.txt"
        foreign.write_bytes(b"owner data")
        self.assertNotEqual(self.run_install("--uninstall").returncode, 0)
        self.assertEqual(foreign.read_bytes(), b"owner data")

    @unittest.skip("router retired in V6.0.0")
    @unittest.skipUnless(os.name == "nt", "Windows read-only directory attribute")
    def test_readonly_router_directory_and_later_client_uninstall(self):
        result = self.run_install("--with-cc-router")
        self.assertEqual(result.returncode, 0, result.stderr)
        router = self.root / "claude/router"
        router.chmod(stat.S_IREAD)
        result = self.run_install("--with-cc-router", "--uninstall")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(router.exists())
        self.assertFalse((self.root / "dsh/skills/cae-harness").exists())
