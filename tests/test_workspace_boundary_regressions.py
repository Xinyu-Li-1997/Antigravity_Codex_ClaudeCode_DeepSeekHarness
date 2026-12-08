# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0

import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
GUARD = ROOT / "template" / "user-guard"
sys.path.insert(0, str(GUARD / "hooks"))
sys.path.insert(0, str(GUARD / "skills" / "cae-harness" / "scripts"))

from _harness import engines
import status_guard


class WorkspaceBoundaryRegressions(unittest.TestCase):
    def test_snapshot_sync_staging_excludes_only_top_level_directories(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in (".tmp.driveupload", ".tmp.drivedownload"):
                for parent in (root, root / "src"):
                    folder = parent / name
                    folder.mkdir(parents=True)
                    (folder / "sample").write_bytes(b"x")
            for settings in ({}, {"snapshot_ignored_dirs": []}, {"snapshot_ignored_dirs": ["build"]}):
                with self.subTest(settings=settings), patch.object(engines, "_headless_tunables", return_value=settings):
                    result = engines.snapshot_files(root)
                    for name in (".tmp.driveupload", ".tmp.drivedownload"):
                        self.assertNotIn(f"{name}/sample", result)
                        self.assertIn(f"src/{name}/sample", result)
                    include_source = engines._snapshot_ignore_dirs_for([".tmp.driveupload/sample"])
                    self.assertIn(".tmp.driveupload/sample", engines.snapshot_files(root, ignore_dirs=include_source))

    def test_boundary_log_uses_dispatched_log_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = root / "project"
            project.mkdir()
            payload = {
                "workspacePaths": [str(project)], "conversationId": "log-directory-test",
                "toolCall": {"name": "run_command", "args": {"CommandLine": "git push origin main"}},
            }
            state, logs = root / "state", root / "logs"
            with patch.object(status_guard, "get_data_dirs", return_value=(state, logs)), patch.object(
                status_guard.user_words, "append_lifecycle_log", side_effect=AssertionError("unexpected fallback"),
            ), patch.object(status_guard._core, "human_locks_path", return_value=root / "policy" / "locks.json"):
                response = status_guard.handle_pre_tool_use(payload)
            self.assertEqual(response["decision"], "force_ask")
            entries = [json.loads(row) for row in (logs / "lifecycle.log").read_text(encoding="utf-8").splitlines()]
            self.assertTrue(any(entry["client"] == "antigravity" and entry["event"] == "PreToolUse:workspace_boundary"
                                for entry in entries))

    def test_git_queries_parse_all_options_and_positionals(self):
        for args in ([], ["--sort=-version:refname"], ["--sort", "-version:refname", "--"],
                     ["--format=%(refname)", "--list", "release-*"], ["-v", "V1.2.3"], ["-n5"]):
            with self.subTest(args=args):
                self.assertTrue(status_guard._git_tag_is_readonly(args))
        for args in (["V1.2.3", "--"], ["--sort=version:refname", "--", "V1.2.3"], ["-d", "V1.2.3"],
                     ["--contains", "--force", "V1.2.3"], ["--list", "--delete", "V1.2.3"]):
            with self.subTest(args=args):
                self.assertFalse(status_guard._git_tag_is_readonly(args))
        self.assertTrue(status_guard._git_push_is_readonly(["--dry-run", "origin", "main"]))
        self.assertFalse(status_guard._git_push_is_readonly(["--dry-run", "--no-dry-run", "origin", "main"]))
        self.assertFalse(status_guard._git_push_is_readonly(["origin", "--", "--dry-run"]))

    def test_patch_command_reports_outside_move_source(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = root / "project"
            project.mkdir()
            payload = {"cwd": str(project)}
            context = status_guard._collect_boundary_context(payload, root / "state", root / "logs")
            outside = root / "source.txt"
            inside = project / "destination.txt"
            args = {"command": f"*** Begin Patch\n*** Update File: {outside}\n*** Move to: {inside}\n*** End Patch"}
            hits, _ = status_guard._check_tool_boundary(
                "apply_patch", "apply_patch", args, args, "", payload, context, native=True,
            )
            self.assertEqual(len(hits), 1)
            self.assertEqual(hits[0][1], str(outside))
            self.assertIn("Move to", hits[0][0])
            self.assertEqual(status_guard._extract_tool_candidate_paths("apply_patch", args, args, ""),
                             [str(outside), str(inside)])
            state = root / "state"
            state.mkdir()
            (state / "patch_deny_paths.json").write_text(
                json.dumps({"deny_write_paths": [str(outside)]}), encoding="utf-8",
            )
            decision, _ = status_guard._check_unc_and_deny_paths("apply_patch", args, args, "", context, state, "patch")
            self.assertEqual(decision[0], "deny")
            self.assertIn("显式禁写", decision[1])


if __name__ == "__main__":
    unittest.main()
