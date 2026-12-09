# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "template" / "user-guard" / "hooks"))
from _lib import grant_git


class ReleaseGrantBindingTests(unittest.TestCase):
    def setUp(self):
        self.repo = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.git("init", "-q", "-b", "main")
        self.git("remote", "add", "origin", "https://github.com/example/grant-test.git")
        self.commit("one")
        self.scope = grant_git.git_scope(self.repo)
        self.assertIsNotNone(self.scope)

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=Fixture",
                               "-c", "user.email=fixture@example.invalid", "-c", "commit.gpgSign=false",
                               *args], capture_output=True, check=True)

    def commit(self, message):
        self.git("commit", "-q", "--allow-empty", "-m", message)

    def test_repo_head_and_endpoint_bound_at_issuance(self):
        child = self.repo / "src"
        child.mkdir()
        self.assertEqual(grant_git.git_scope(child), self.scope)
        self.assertEqual(self.scope["git_dir"], str(self.repo / ".git"))
        self.assertEqual(self.scope["repo"], str(self.repo))
        self.commit("two")
        self.assertNotEqual(grant_git.git_scope(self.repo)["head"], self.scope["head"])
        self.git("remote", "set-url", "origin", "https://github.com/example/other.git")
        self.assertNotEqual(grant_git.git_scope(self.repo)["origin"], self.scope["origin"])
        self.git("remote", "set-url", "--add", "--push", "origin", "https://github.com/example/second.git")
        self.assertIsNone(grant_git.git_scope(self.repo))

    def test_branch_source_and_single_ref(self):
        action = {"kind": "push_branch", "source": "main", "ref": "refs/heads/main", "no_follow_tags": False}
        self.assertTrue(grant_git.release_precondition(self.scope, action))
        self.git("branch", "previous")
        self.commit("two")
        scope = grant_git.git_scope(self.repo)
        self.assertFalse(grant_git.release_precondition(scope, {**action, "source": "previous"}))
        self.git("config", "push.followTags", "true")
        self.assertFalse(grant_git.release_precondition(scope, action))
        self.assertTrue(grant_git.release_precondition(scope, {**action, "no_follow_tags": True}))
        self.git("config", "remote.origin.mirror", "true")
        self.assertFalse(grant_git.release_precondition(scope, {**action, "no_follow_tags": True}))

    def test_production_gate_report_must_match_tag_branch_sha_and_repository(self):
        tag = "V1.2.3"
        report = {"ok": True, "production_release_ready": True, "fixture_mode": False,
                  "stage": "tag_create", "local_tag_object": None, "remote_tag_object": None,
                  "workflow": {"run_id": 123, "run_attempt": 1, "workflow_id": 456, "path": ".github/workflows/ci.yml"},
                  "branch": "main", "repo": str(self.repo), "remote": "origin", "tag": tag,
                  "remote_branch_sha": self.scope["head"], "head_sha": self.scope["head"]}
        def result(doc, rc=0):
            return subprocess.CompletedProcess([], rc, json.dumps(doc), "")

        with patch.object(grant_git.subprocess, "run", return_value=result(report)) as run:
            self.assertTrue(grant_git._production_gate(self.scope, tag))
            cmd = run.call_args.args[0]
            self.assertIn("-I", cmd)
            self.assertIn(str(ROOT / "template/user-guard/skills/cae-harness/scripts/release_gate.py"), cmd)
            self.assertNotIn("--api-json-file", cmd)
        for field, value in (("production_release_ready", False), ("fixture_mode", True),
                             ("head_sha", "a" * 40), ("remote_branch_sha", "b" * 40),
                             ("tag", "V1.2.4"), ("repo", ""), ("remote", "other"), ("branch", "other")):
            with self.subTest(field=field), patch.object(grant_git.subprocess, "run", return_value=result({**report, field: value})):
                self.assertFalse(grant_git._production_gate(self.scope, tag))
        with patch.object(grant_git.subprocess, "run", return_value=result(report, 1)):
            self.assertFalse(grant_git._production_gate(self.scope, tag))

    def test_publish_steps_require_correct_local_and_remote_objects(self):
        head = self.scope["head"]
        ref = "refs/tags/V1.2.3"
        main = head + "\trefs/heads/main"
        real_git = grant_git._git
        push = {"kind": "push_tag", "source": ref, "ref": ref, "no_follow_tags": True}
        publish = {"kind": "release_create", "ref": ref, "repo_arg": "github.com/example/grant-test"}
        def remote_rows(*rows):
            def read(repo, *args, **kwargs):
                if args[0] == "ls-remote":
                    return 0, "\n".join(rows), ""
                return real_git(repo, *args, **kwargs)
            return patch.object(grant_git, "_git", side_effect=read)

        with remote_rows(main):
            self.assertFalse(grant_git.release_precondition(self.scope, push))
            self.git("update-ref", ref, head)
            self.assertTrue(grant_git.release_precondition(self.scope, push))
            self.assertFalse(grant_git.release_precondition(self.scope, publish))
        with remote_rows(main, head + "\t" + ref):
            self.assertFalse(grant_git.release_precondition(self.scope, push))
            self.assertTrue(grant_git.release_precondition(self.scope, publish))
            self.assertFalse(grant_git.release_precondition(self.scope, {**publish, "repo_arg": "example/other"}))
        for rows in ([main, "a" * 40 + "\t" + ref], ["b" * 40 + "\trefs/heads/main", head + "\t" + ref],
                     [main, head + "\t" + ref.lower()]):
            with remote_rows(*rows):
                self.assertFalse(grant_git.release_precondition(self.scope, publish))

    def test_notes_file_must_match_committed_blob(self):
        notes = self.repo / "notes.md"
        notes.write_bytes(b"approved\n")
        self.git("add", "notes.md")
        self.commit("notes")
        scope = grant_git.git_scope(self.repo)
        self.assertTrue(grant_git._committed_notes(scope, self.repo, notes.name))
        notes.write_bytes(b"changed\n")
        self.assertFalse(grant_git._committed_notes(scope, self.repo, notes.name))
        self.assertFalse(grant_git._committed_notes(scope, self.repo, ".git/config"))
