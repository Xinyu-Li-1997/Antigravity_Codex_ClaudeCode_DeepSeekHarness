# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""SSH release signatures and independent branch/tag CI, using disposable Git objects."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

if __package__:
    from ._fixture_environment import patch_environ
else:
    from _fixture_environment import patch_environ

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "template/user-guard/skills/cae-harness/scripts"))
sys.path.insert(0, str(ROOT / "template/user-guard/hooks"))
import release_gate as gate
from _lib import grant_git


class SignedReleaseTests(unittest.TestCase):
    tag = "V1.2.3"

    def git(self, *args, data=None):
        proc = subprocess.run(["git", *args], cwd=self.repo, capture_output=True, input=data, timeout=20)
        self.assertEqual(proc.returncode, 0, args[0])
        return proc.stdout.decode().strip()

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="signed-release-"))).resolve()
        self.repo = self.root / "project"
        self.repo.mkdir()
        self.trust = self.root / "trusted signers"
        self.enterContext(patch_environ({
            "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_COUNT": "0",
            "UGUARD_RELEASE_SIGNERS": str(self.trust),
        }))
        self.git("init", "-b", "main")
        self.git("remote", "add", "origin", "https://github.com/example/fixture.git")
        key = self.root / "signer"
        for name in ("signer", "different"):
            subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "fixture",
                            "-f", str(self.root / name)], check=True, capture_output=True, timeout=20)
        self.authorize("signer")
        for config, value in (("user.name", "Fixture"), ("user.email", "fixture@example.com"),
                              ("gpg.format", "ssh"), ("user.signingkey", str(key))):
            self.git("config", config, value)
        (self.repo / "install.py").write_text("", encoding="utf8")
        plugin = self.repo / "template/user-guard/plugin.json"
        plugin.parent.mkdir(parents=True)
        plugin.write_text('{"version":"1.2.3"}', encoding="utf8")
        (self.repo / "CHANGELOG.md").write_text("## [1.2.3] - 2026-01-02\n", encoding="utf8")
        (self.repo / "CITATION.cff").write_text('version: "1.2.3"\ndate-released: "2026-01-02"\n', encoding="utf8")
        self.git("add", ".")
        self.git("commit", "-S", "-m", "release")
        self.head = self.git("rev-parse", "HEAD")

    def authorize(self, name):
        key = (self.root / (name + ".pub")).read_text(encoding="utf8")
        self.trust.write_text("maintainer " + key, encoding="utf8")

    def signature_errors(self, obj=None, *, head=None):
        return {v["category"] for v in gate.verify_release_signatures(
            self.repo, head or self.head, self.tag, obj)}

    def test_trust_is_external_and_local_git_config_cannot_replace_it(self):
        self.assertFalse(self.signature_errors())
        self.git("config", "gpg.ssh.allowedSignersFile", str(self.trust))
        with patch_environ({"UGUARD_RELEASE_SIGNERS": ""}):
            self.assertIn("signers_missing", self.signature_errors())
        inside = self.repo / "allowed"
        inside.write_bytes(self.trust.read_bytes())
        with patch_environ({"UGUARD_RELEASE_SIGNERS": str(inside)}):
            self.assertIn("signers_unsafe", self.signature_errors())
        self.authorize("different")
        self.assertIn("commit_untrusted", self.signature_errors())
        self.authorize("signer")
        self.git("config", "gpg.ssh.program", "unavailable-tool")
        self.assertFalse(self.signature_errors())
        self.git("commit", "--allow-empty", "--no-gpg-sign", "-m", "unsigned")
        self.assertIn("commit_unsigned", self.signature_errors(head=self.git("rev-parse", "HEAD")))

    def test_signed_tag_name_direct_target_and_trust(self):
        self.git("tag", "-s", self.tag, "-m", "expected")
        signed = self.git("rev-parse", self.tag)
        self.assertFalse(self.signature_errors(signed))
        self.assertIn("tag_not_annotated", self.signature_errors(self.head))
        self.git("tag", "-s", "V1.2.4", "-m", "other")
        self.assertIn("tag_binding", self.signature_errors(self.git("rev-parse", "V1.2.4")))
        self.git("tag", "-f", "-s", self.tag, "-m", "nested", "V1.2.4")
        self.assertIn("tag_binding", self.signature_errors(self.git("rev-parse", self.tag)))
        self.git("tag", "-f", "-a", self.tag, "-m", "unsigned")
        self.assertIn("tag_unsigned", self.signature_errors(self.git("rev-parse", self.tag)))
        self.git("-c", "user.signingkey=" + str(self.root / "different"), "tag", "-f", "-s", self.tag, "-m", "other")
        self.assertIn("tag_untrusted", self.signature_errors(self.git("rev-parse", self.tag)))
        raw = self.git("cat-file", "tag", signed).replace("expected", "changed") + "\n"
        damaged = self.git("hash-object", "-t", "tag", "-w", "--stdin", data=raw.encode())
        self.assertIn("tag_invalid", self.signature_errors(damaged))

    def test_date_must_be_unique_valid_and_agree_with_changelog(self):
        cff = self.repo / "CITATION.cff"
        original = cff.read_text(encoding="utf8")
        for date_value in ("", "2026-01-03", "2026-01-02\ndate-released: 2026-01-02"):
            cff.write_text("version: 1.2.3\ndate-released: " + date_value + "\n", encoding="utf8")
            self.assertTrue(gate._check_upstream_version_anchors(self.repo, "1.2.3", formal=True))
        cff.write_text(original.replace("01-02", "02-30"), encoding="utf8")
        (self.repo / "CHANGELOG.md").write_text("## [1.2.3] - 2026-02-30\n", encoding="utf8")
        self.assertTrue(gate._check_upstream_version_anchors(self.repo, "1.2.3", formal=True))

    def test_preflight_reads_committed_version_even_if_file_is_assumed_unchanged(self):
        cff = self.repo / "CITATION.cff"
        original = cff.read_bytes()
        cff.write_bytes(original.replace(b"01-02", b"01-03"))
        self.git("commit", "-a", "-S", "-m", "invalid date")
        self.git("update-index", "--assume-unchanged", "CITATION.cff")
        cff.write_bytes(original)
        self.assertEqual(self.git("status", "--porcelain"), "")
        git = gate._run_git
        def local(repo, args, **kwargs):
            self.assertNotEqual(args[0], "ls-remote")
            return git(repo, args, **kwargs)
        with patch.object(gate, "_run_git", side_effect=local):
            report = gate.evaluate_release_gate(self.repo, tag=self.tag)
        self.assertFalse(report["production_release_ready"])
        self.assertIn("version_file_mismatch", [v["category"] for v in report["violations"]])

    def test_isolated_cli_scans_the_signed_commit_and_withholds_private_values(self):
        secret = "sentinel" + "@" + "lab.invalid"
        self.git("commit", "--allow-empty", "-S", "-m", secret)
        # 即使课题目录有同名脚本，也只能运行入口旁的受管脱敏模块。
        (self.root / "release_privacy.py").write_text("raise RuntimeError\n", encoding="utf8")
        result = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", gate.__file__, "check",
                                 "--repo", str(self.repo), "--tag", self.tag],
                                cwd=self.root, capture_output=True, encoding="utf8", timeout=25)
        self.assertEqual(result.returncode, 1)
        self.assertNotIn(secret, result.stdout + result.stderr)
        self.assertNotIn(str(self.root), result.stdout + result.stderr)
        report = json.loads(result.stdout)
        self.assertEqual(report["repo"], ".")
        self.assertIn("email", [row["category"] for row in report["violations"]])

    def test_release_requires_separate_complete_tag_run_and_private_check(self):
        self.git("tag", "-s", self.tag, "-m", "release")
        tag_obj = self.git("rev-parse", self.tag)
        git = gate._run_git
        state = {"tag_jobs": 6, "tag_id": 2}
        def local(repo, args, **kwargs):
            if args[0] == "ls-remote":
                return 0, self.head + "\trefs/heads/main\n" + tag_obj + "\trefs/tags/" + self.tag, ""
            return git(repo, args, **kwargs)
        def workflow(owner, repo, sha, branch, workflow):
            tagged = branch == self.tag
            rid = state["tag_id"] if tagged else 1
            matrix = gate.DEFAULT_REQUIRED_MATRIX_JOBS[:state["tag_jobs"] if tagged else 6]
            return (dict(workflow_id=7, path=".github/workflows/ci.yml", run_id=rid,
                         run_attempt=1, head_branch=branch),
                    [dict(name=name, run_id=rid, id=i, status="completed", conclusion="success", head_sha=sha)
                     for i, name in enumerate(matrix, 1)])
        def check():
            return gate.evaluate_release_gate(self.repo, tag=self.tag, stage="release_create")
        with patch.object(gate, "_run_git", side_effect=local), \
             patch.object(gate, "fetch_workflow_jobs", side_effect=workflow), \
             patch.object(gate, "_audit_release", wraps=gate._audit_release) as audit:
            report = check()
            self.assertTrue(report["production_release_ready"], report["violations"])
            audit.assert_called_once_with(self.repo, self.head, self.tag, "release_create")
            scope = {"head": self.head, "repo": str(self.repo)}
            self.assertTrue(grant_git._valid_report(scope, report, self.tag, "release_create", tag_obj))
            for key in ("signature", "tag_workflow", "privacy_checked"):
                self.assertFalse(grant_git._valid_report(scope, {**report, key: None},
                                                         self.tag, "release_create", tag_obj))
            state["tag_jobs"] = 5
            self.assertIn("missing_required_ci_job", [row["category"] for row in check()["violations"]])
            state.update(tag_jobs=6, tag_id=1)
            self.assertFalse(check()["ok"])
            state["tag_id"] = 2
            audit.return_value = [dict(category="private_data", item="fixture", reason="blocked")]
            self.assertFalse(check()["ok"])


class ReleaseTagRunTests(unittest.TestCase):
    def test_tag_run_fallback_only_accepts_the_right_ref(self):
        head = "1" * 40
        tag = "V1.2.3"
        row = dict(id=1, workflow_id=7, run_number=1, run_attempt=1, head_sha=head, event="push",
                   head_branch="main", repository={"full_name": "example/fixture"},
                   path=".github/workflows/ci.yml", status="completed", conclusion="success")
        runs = [row]
        def pages(url, key, **kwargs):
            if key == "jobs":
                return [dict(name="job", id=1, head_sha=head, run_id=2, run_attempt=1)]
            return [] if "branch=" in url else runs
        with patch.object(gate, "_github_pages", side_effect=pages):
            with self.assertRaises(ValueError):
                gate.fetch_workflow_jobs("example", "fixture", head, tag, "ci.yml")
            runs.append({**row, "id": 2, "head_branch": tag})
            info, jobs = gate.fetch_workflow_jobs("example", "fixture", head, tag, "ci.yml")
            self.assertEqual(info["run_id"], 2)
            self.assertEqual(len(jobs), 1)

    def test_cli_error_does_not_echo_private_path(self):
        from contextlib import redirect_stdout
        from io import StringIO
        out = StringIO()
        with patch.object(gate, "evaluate_release_gate", side_effect=OSError("PRIVATE_SENTINEL")), redirect_stdout(out):
            self.assertEqual(gate.main(["check", "--repo", ".", "--tag", "V1.2.3"]), 2)
        self.assertNotIn("PRIVATE_SENTINEL", json.loads(out.getvalue())["error"])
