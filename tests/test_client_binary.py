# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""CLI 候选解析只使用临时目录和模拟版本输出。"""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "template/user-guard/skills/cae-harness/scripts"))
from _harness import client_binary as cli


class ClientBinaryTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.versions = {}
        self.path = []
        self.enterContext(patch.object(cli, "_dsh_override", return_value=""))
        self.enterContext(patch.object(cli, "_search_dirs", side_effect=lambda: self.path))
        self.enterContext(patch.object(cli, "_system_dirs", return_value=()))
        self.probe = self.enterContext(patch.object(cli.subprocess, "run", side_effect=self.run_version))

    def run_version(self, args, **options):
        self.assertEqual(args[1:], ["--version"])
        self.assertGreater(options["timeout"], 0)
        self.assertLessEqual(options["timeout"], 3)
        self.assertEqual(options["stdin"], subprocess.DEVNULL)
        self.assertNotIn("OPENAI_API_KEY", options["env"])
        self.assertNotIn("ANTHROPIC_API_KEY", options["env"])
        value = self.versions[Path(args[0])]
        if isinstance(value, Exception):
            raise value
        if isinstance(value, tuple):
            return subprocess.CompletedProcess(args, *value)
        return subprocess.CompletedProcess(args, 0, value, "")

    def add(self, directory, output, name="codex"):
        path = self.home / directory / (name + (".exe" if cli._WINDOWS else ""))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
        path.chmod(0o700)
        self.versions[path] = output
        return path

    def resolve(self, name="codex", **kwargs):
        return cli.resolve_client_binary(name, home=self.home, **kwargs)

    def test_codex_compares_installed_path_and_additional_candidates(self):
        standalone = self.add(".local/share/codex-package/bin", "codex-cli 0.175.0")
        path = self.add("path", "codex-cli 0.177.1")
        latest = self.add("resources", "codex-cli 0.177.3")
        self.path[:] = [path.parent, standalone.parent, path.parent]
        out = self.resolve(candidates=[("msix", latest)])
        self.assertEqual((out["status"], out["path"], out["version"]), ("ok", str(latest), "0.177.3"))
        self.assertEqual({c["version"] for c in out["candidates"]}, {"0.175.0", "0.177.1", "0.177.3"})
        self.assertEqual(self.probe.call_count, 3)
        self.assertIn("msix", {c["source"] for c in out["candidates"]})

    def test_stable_numerical_order_and_path_tie(self):
        for version in ("0.99.9", "0.177.3", "0.178.0-alpha.1", "0.177.3+build.12"):
            path = self.add(version, "codex-cli " + version)
            self.path.append(path.parent)
        self.assertEqual(self.resolve()["version"], "0.177.3")
        self.path.reverse()
        self.assertEqual(self.resolve()["version"], "0.177.3+build.12")

    def test_codex_prerelease_only_does_not_become_stable(self):
        path = self.add("beta", "codex-cli 0.180.0-beta.2")
        out = self.resolve(candidates=[path])
        self.assertEqual(out["status"], "prerelease_only")
        self.assertIsNone(out["path"])
        self.assertEqual(out["candidates"][0]["version"], "0.180.0-beta.2")

    def test_bad_candidates_stay_visible(self):
        paths = [self.add("timeout", subprocess.TimeoutExpired("codex", 1)),
                 self.add("error", (1, "codex-cli 9.0.0", "private error")),
                 self.add("junk", "update available: 9.0.0")]
        out = self.resolve(candidates=paths)
        self.assertEqual(out["status"], "unverified")
        self.assertIsNone(out["version"])
        self.assertNotIn("private error", str(out))
        self.assertEqual({c["status"] for c in out["candidates"]}, {"timeout", "exit_error", "unknown_version"})
        verified = self.add("working", "codex-cli 0.177.1")
        mixed = self.resolve(candidates=[*paths, verified])
        self.assertEqual((mixed["status"], mixed["version"]), ("partial", "0.177.1"))

    def test_equal_versions_preserve_path_priority(self):
        for name, banner, version in (("claude", "2.1.339 (Claude Code)", "2.1.339"),
                                      ("agy", "agy version 1.5.27", "1.5.27"),
                                      ("dsh", "0.2.2-rc.5", "0.2.2-rc.5")):
            with self.subTest(name=name):
                path = self.add("first", banner, name)
                other = self.add("other", banner, name)
                self.path[:] = [path.parent, other.parent]
                out = self.resolve(name)
                self.assertEqual((out["path"], out["version"]), (str(path), version))

    def test_stable_beats_path_and_preview_for_claude_and_agy(self):
        for name, old, new in (("claude", "2.1.330", "2.1.339"), ("agy", "1.5.26", "1.5.27")):
            with self.subTest(name=name):
                self.path[:] = [self.add("first", old, name).parent]
                self.add("other", "3.0.0-alpha.1", name)
                self.path.append(self.home / "other")
                wanted = self.add(".local/bin", new, name)
                out = self.resolve(name)
                self.assertEqual((out["path"], out["version"]), (str(wanted), new))

    def test_agy_protocol_variants(self):
        for banner in ("agy version 1.5.30\r\n", "Antigravity CLI v1.5.30\n", "1.5.30"):
            with self.subTest(banner=banner):
                path = self.add(".gemini/bin", banner, "agy")
                self.assertEqual(self.resolve("agy")["version"], "1.5.30")
                self.assertEqual(self.probe.call_args.args[0], [str(path), "--version"])

    def test_dsh_release_channel_and_explicit_override(self):
        previews = self.add("first", "0.3.0-alpha.1", "dsh")
        paths = [previews, self.add("stable", "0.2.1", "dsh"),
                 self.add("rc1", "0.2.2-rc.4", "dsh"), self.add("rc2", "0.2.2-rc.5", "dsh")]
        self.assertEqual(self.resolve("dsh", candidates=paths)["version"], "0.2.2-rc.5")
        paths.append(self.add("rc3", "0.2.2-rc.10", "dsh"))
        self.assertEqual(self.resolve("dsh", candidates=paths)["version"], "0.2.2-rc.10")
        paths.append(self.add("stable2", "0.2.2", "dsh"))
        self.assertEqual(self.resolve("dsh", candidates=paths)["version"], "0.2.2")
        with patch.object(cli, "_dsh_override", return_value=str(previews)):
            out = self.resolve("dsh", candidates=paths)
            self.assertEqual((out["path"], out["version"]), (str(previews), "0.3.0-alpha.1"))
            self.assertEqual(len(out["candidates"]), 1)

    def test_working_directory_and_desktop_symlinks_are_not_probed(self):
        self.path[:] = [self.add("project", "0.9.0").parent]
        self.path.append(self.add("project/tools", "0.9.1").parent)
        with patch.object(Path, "cwd", return_value=self.path[0]):
            self.assertEqual(self.resolve()["status"], "not_found")
        if os.name != "nt":
            desktop = self.add("desktop", "0.9.0", "antigravity")
            (self.path[0] / "agy").symlink_to(desktop)
            self.assertEqual(self.resolve("agy")["status"], "not_found")
        self.probe.assert_not_called()

    def test_wall_budget_skips_remaining_probe_after_expiry(self):
        paths = [self.add("first", "0.175.0"), self.add("second", "0.177.3")]
        with patch.object(cli.time, "monotonic", side_effect=[0.0, 1.0, 10.0]):
            out = self.resolve(candidates=paths)
        self.assertEqual(out["status"], "partial")
        self.assertEqual(out["candidates"][1]["status"], "budget_exhausted")
        self.assertEqual(self.probe.call_count, 1)

    def test_ignore_desktop_aliases_and_foreign_paths_before_stat(self):
        with patch.object(cli, "_WINDOWS", True):
            self.assertFalse(cli._allowed("codex", r"C:\Program Files\WindowsApps\OpenAI.Codex_1\app\Codex.exe"))
            self.assertFalse(cli._allowed("codex", r"C:\Microsoft\WindowsApps\codex.exe"))
            self.assertFalse(cli._allowed("codex", r"\\host\share\codex.exe"))
            self.assertFalse(cli._allowed("agy", r"C:\Programs\Antigravity\Antigravity.exe"))
            self.assertTrue(cli._allowed("codex", r"C:\Program Files\WindowsApps\OpenAI.Codex_1\app\resources\codex.exe"))
        with patch.object(cli, "_WINDOWS", False):
            self.assertFalse(cli._allowed("codex", "/mnt/c/bin/codex"))
            self.assertFalse(cli._allowed("codex", "/usr/bin/codex.exe"))
            self.assertFalse(cli._allowed("codex", "codex"))
            self.assertTrue(cli._allowed("codex", "/usr/bin/codex"))
        self.probe.assert_not_called()

    def test_missing_or_invalid_client(self):
        self.assertEqual(self.resolve()["status"], "not_found")
        with self.assertRaises(ValueError):
            self.resolve("antigravity")
        self.probe.assert_not_called()
