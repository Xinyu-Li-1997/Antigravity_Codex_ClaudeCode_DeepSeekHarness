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

try:
    from _harness import engines
except ImportError:
    engines = None
import status_guard


@unittest.skipIf(engines is None, "_harness.engines retired in V6.0.0")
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

    def test_git_root_ancestor_allows_redirect_from_subdirectory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = root / "project"
            sub = project / "sub"
            logs = project / "logs"
            sub.mkdir(parents=True)
            logs.mkdir()
            (project / ".git").mkdir()
            context = status_guard._collect_boundary_context(
                {"cwd": str(sub)}, root / "state", root / "logs",
            )
            projects, roots, resolved, _, base = context
            self.assertIn(status_guard._normalize_cross_env_lexical(str(project)), projects)
            target = logs / "run.log"
            hit = status_guard._detect_command_external_mutation(
                f'echo hello > "{target}"', base, roots, resolved, True,
            )
            self.assertIsNone(hit)

    def test_filesystem_root_constant_is_not_a_policy_touch(self):
        # 真正的文件操作在规范化后仍保护策略目录的祖先。
        self.assertTrue(status_guard._policy_target("/", None, "/mnt/c/programdata/cae-harness"))
        self.assertTrue(status_guard._policy_target("C:\\", None, "/mnt/c/programdata/cae-harness"))
        self.assertTrue(status_guard._touches_policy(
            "/mnt/c/programdata", "/mnt/c/programdata/cae-harness",
        ))

    def test_printing_drive_root_and_absolute_syntax_checker(self):
        roots = status_guard._BoundaryRoots([], set(), "/mnt/c/project-policy")
        for literal in ("C:/", "/mnt/c"):
            with self.subTest(literal=literal):
                self.assertIsNone(status_guard._scan_inline_python_code(
                    f"print({literal!r})", str(ROOT), roots, [], False,
                ))
        self.assertTrue(status_guard._shell_prefix_is_syntax_check("/bin/bash -n "))
        self.assertTrue(status_guard._shell_prefix_is_syntax_check("bash -n "))
        self.assertFalse(status_guard._shell_prefix_is_syntax_check("bash "))

    def test_only_nearest_checkout_is_inferred_and_native_roots_are_retained(self):
        with tempfile.TemporaryDirectory() as tmp:
            outer = Path(tmp).resolve()
            inner = outer / "inner"
            (outer / ".git").mkdir()
            (outer / "AGENTS.md").touch()
            (inner / "src").mkdir(parents=True)
            for linked in (False, True):
                marker = inner / ".git"
                if linked:
                    marker.rmdir()
                    marker.write_text("gitdir: ../.git/worktrees/inner\n", encoding="utf-8")
                else:
                    marker.mkdir()
                for cwd in (inner, inner / "src"):
                    projects, *_ = status_guard._collect_boundary_context(
                        {"cwd": str(cwd)}, outer / "state", outer / "logs",
                    )
                    self.assertIn(status_guard._normalize_cross_env_lexical(str(inner)), projects)
                    self.assertNotIn(status_guard._normalize_cross_env_lexical(str(outer)), projects)
            payload = {"_client": "codex", "cwd": str(inner),
                       "workspacePaths": [str(inner), str(outer / "docs")], "tool_name": "Read"}
            with patch.object(status_guard, "_pre_tool_use", return_value={}) as dispatch:
                status_guard.handle_claude_pre_tool_use(payload, outer / "state", outer / "logs")
            self.assertEqual(dispatch.call_args.args[1]["workspacePaths"], payload["workspacePaths"])

    def test_network_working_directory_rejected_before_context_resolution(self):
        with patch.object(status_guard, "_collect_boundary_context", side_effect=AssertionError("filesystem probe")), \
             patch.object(status_guard._core, "read_human_locks", side_effect=AssertionError("lock probe")):
            result = status_guard.handle_claude_pre_tool_use(
                {"_client": "codex", "cwd": "//network-fixture/share", "tool_name": "Read"},
                Path("fixture-state"), Path("fixture-logs"),
            )
        self.assertEqual(result["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_latex_unit_strings_are_not_reported_as_unc(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = root / "project"
            project.mkdir()
            _, roots, resolved, _, base = status_guard._collect_boundary_context(
                {"cwd": str(project)}, root / "state", root / "logs",
            )
            code = r"x = r'The diameter is \\qty{12}{\\milli\\metre}.'"
            self.assertIsNone(status_guard._scan_inline_python_code(code, base, roots, resolved, True))
            self.assertIsNone(status_guard._extract_remote_unc_from_str(r"\\milli\\metre}.", prose=True))
            self.assertIsNotNone(status_guard._extract_remote_unc_from_str(r"\\milli\\metre}."))
            self.assertIsNotNone(status_guard._extract_remote_unc_from_str(r"\\server\share"))
            unc = status_guard._scan_inline_python_code(
                "open('//server/share/note.txt', 'w')", base, roots, resolved, True,
            )
            self.assertIsNotNone(unc)
            self.assertIn("UNC", unc[0])

    def test_bounded_inline_project_harness_allows_dynamic_subprocess_only(self):
        code = """import tempfile, subprocess, sys
from pathlib import Path
base = Path.cwd()
cli = base / 'template/user-guard/skills/cae-harness/scripts'
def run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='replace', **kw)
def gate(script, args):
    p = run([sys.executable, '-B', '-X', 'utf8', str(cli / script), *map(str, args)])
    return p
with tempfile.TemporaryDirectory() as tmp:
    t = Path(tmp).resolve()
    a, b = t / 'draft.tex', t / 'paper.tex'
    a.write_text('x')
    b.write_text('y')
    gate('cae_harness.py', ['check-grounding', '--root', t, '--target', b, '--before', a, '--strict'])
    gate('coverage_gate.py', ['check', '--spec', t / 'spec.json', '--target', t])
"""
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = root / "project"
            project.mkdir()
            _, roots, resolved, _, base = status_guard._collect_boundary_context(
                {"cwd": str(project)}, root / "state", root / "logs",
            )
            self.assertIsNone(status_guard._scan_inline_python_code(code, base, roots, resolved, True))
            for fragment in ("a = choose_report_path()\na.write_text('sample')",
                             "from extra_tools import *"):
                with self.subTest(fragment=fragment):
                    self.assertIsNotNone(status_guard._scan_inline_python_code(
                        code + "\n" + fragment, base, roots, resolved, True,
                    ))
            for label, variant in (
                ("outside script", code.replace("'cae_harness.py'", "'../../evil.py'")),
                ("wrapper keywords", code.replace(
                    "    p = run([sys.executable, '-B', '-X', 'utf8', str(cli / script), *map(str, args)])",
                    "    p = run(shell=True, cmd=[sys.executable, '-B', '-X', 'utf8', str(cli / script), *map(str, args)])",
                )),
                ("extra subprocess", code + "\nsubprocess.run(['echo', 'x'])\n"),
                ("literal outside write", code.replace(
                    "    a.write_text('x')",
                    "    Path('../outside.txt').write_text('x')",
                )),
            ):
                with self.subTest(label=label):
                    self.assertIsNotNone(
                        status_guard._scan_inline_python_code(variant, base, roots, resolved, True),
                    )

    def test_powershell_scoped_cleanup_allows_validated_children_only(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            project = root / "project"
            audit = project / ".integration-evidence" / "audit-x"
            audit.mkdir(parents=True)
            (audit / "one").mkdir()
            (audit / "two").mkdir()
            context = status_guard._collect_boundary_context(
                {"cwd": str(project)}, root / "state", root / "logs",
            )
            _, roots, resolved, _, base = context
            script = f"""$auditRoot = (Resolve-Path -LiteralPath '{audit.as_posix()}' -ErrorAction Stop).Path
$cleanupNames = @('one','two')
$cleanupItems = foreach ($name in $cleanupNames) {{
  $resolvedItem = (Resolve-Path -LiteralPath (Join-Path $auditRoot $name) -ErrorAction Stop).Path
  if (([IO.Path]::GetDirectoryName($resolvedItem) -ne $auditRoot) -or ([IO.Path]::GetFileName($resolvedItem) -ne $name)) {{ throw 'Unexpected cleanup target' }}
  $entry = Get-Item -LiteralPath $resolvedItem -Force -ErrorAction Stop
  if ($entry.Attributes -band [IO.FileAttributes]::ReparsePoint) {{ throw 'Unexpected reparse point' }}
  if ($entry.PSIsContainer -and (Get-ChildItem -LiteralPath $resolvedItem -Recurse -Force -Attributes ReparsePoint -ErrorAction Stop | Select-Object -First 1)) {{ throw 'Unexpected nested reparse point' }}
  $entry
}}
foreach ($entry in $cleanupItems) {{ Remove-Item -LiteralPath $entry.FullName -Recurse -Force -ErrorAction Stop }}"""
            self.assertIsNone(status_guard._detect_command_external_mutation(
                script, base, roots, resolved, True,
            ))
            validation_only = script.replace("throw 'Unexpected nested reparse point'",
                                             "Write-Output 'nested link'")
            self.assertIsNotNone(status_guard._detect_command_external_mutation(
                validation_only, base, roots, resolved, True,
            ))
            with patch.object(status_guard, "_load_raw_deny_lists", return_value=([], [str(audit / "one")], None)):
                decision, _ = status_guard._check_unc_and_deny_paths(
                    "shell", {"command": script}, {"command": script}, script, context, root, "fixture",
                )
            self.assertIsNotNone(decision)
            self.assertEqual(decision[0], "deny")
            outside = root / "outside"
            outside.mkdir()
            self.assertIsNotNone(status_guard._detect_command_external_mutation(
                script.replace(audit.as_posix(), outside.as_posix()), base, roots, resolved, True,
            ))
            missing_reparse_check = script.replace(
                "  if ($entry.PSIsContainer -and (Get-ChildItem -LiteralPath $resolvedItem -Recurse -Force -Attributes ReparsePoint -ErrorAction Stop | Select-Object -First 1)) { throw 'Unexpected nested reparse point' }\n",
                "",
            )
            self.assertIsNotNone(status_guard._detect_command_external_mutation(
                missing_reparse_check, base, roots, resolved, True,
            ))
            wrong_target = script.replace(
                "foreach ($entry in $cleanupItems) { Remove-Item -LiteralPath $entry.FullName",
                "foreach ($entry in $cleanupItems) { Remove-Item -LiteralPath $other.FullName",
            )
            self.assertIsNotNone(status_guard._detect_command_external_mutation(
                wrong_target, base, roots, resolved, True,
            ))
            self.assertIsNotNone(status_guard._detect_command_external_mutation(
                script + "; echo pwned", base, roots, resolved, True,
            ))
            self.assertIsNotNone(status_guard._detect_command_external_mutation(
                script + ' "$(echo pwned)"', base, roots, resolved, True,
            ))
            self.assertIsNotNone(status_guard._detect_command_external_mutation(
                "echo start; " + script, base, roots, resolved, True,
            ))


if __name__ == "__main__":
    unittest.main()
