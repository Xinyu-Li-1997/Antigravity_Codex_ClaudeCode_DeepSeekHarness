# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""合成提交、独立引用与不完整仓库的邮箱自查。"""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "template/user-guard/skills/fleet-evolve/scripts/history_privacy.py"
PRIVATE = "unpublished" + "@" + "mail.invalid"


class HistoryPrivacyTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.repo = self.root / "unlisted-project"
        self.repo.mkdir()
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
                        GIT_AUTHOR_NAME="Unlisted Author", GIT_AUTHOR_EMAIL="author@example.com",
                        GIT_COMMITTER_NAME="Unlisted Committer", GIT_COMMITTER_EMAIL="maintainer@example.org")
        self.git("init", "-b", "main")
        self.git("commit", "--allow-empty", "-m", "initial")
        self.first = self.git("rev-parse", "HEAD")

    def git(self, *args, **env):
        return subprocess.check_output(["git", *args], cwd=self.repo, env={**self.env, **env},
                                       stderr=subprocess.DEVNULL, timeout=20).decode().strip()

    def check(self, expected, *args):
        proc = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", str(SCRIPT),
                               "--repo", str(self.repo), *args], env=self.env, timeout=30,
                              capture_output=True, encoding="utf8")
        self.assertEqual(proc.returncode, expected)
        self.assertFalse(proc.stderr)
        # 任何输出均不能包含可定位个人、路径、引用或对象的线索。
        for token in ("unpublished", "mail.invalid", "Unlisted", self.repo.name, self.first[:7],
                      self.git("rev-parse", "HEAD")[:7], "unlisted-branch", "V1.2.3"):
            self.assertNotIn(token, proc.stdout)
        doc = json.loads(proc.stdout)
        self.assertEqual(doc["complete"], expected != 2)
        self.assertEqual(doc["ok"], expected == 0)
        return doc

    def test_private_author_and_clean_version(self):
        self.git("commit", "--allow-empty", "-m", "work", GIT_AUTHOR_EMAIL=PRIVATE)
        self.git("commit", "--allow-empty", "-m", "publication")
        self.git("tag", "-a", "V1.2.3", "-m", "release")
        record = self.check(1)
        self.assertEqual(record["findings"]["author"], 1)
        self.assertIsNone(record["snapshot_ok"])
        for ref in ("V1.2.3", self.git("rev-parse", "HEAD")):
            result = self.check(0, "--snapshot", ref)
            self.assertTrue(result["snapshot_ok"])
            self.assertFalse(result["history_ok"])
            self.assertFalse(result["full_history_ok"])

    def test_removed_content_and_reference_names(self):
        name = PRIVATE + ".txt"
        (self.repo / name).write_text(PRIVATE.replace("@", "%40"), encoding="utf8")
        self.git("add", name)
        self.git("commit", "-m", "message " + PRIVATE, GIT_COMMITTER_EMAIL=PRIVATE)
        self.git("tag", "-a", "V1.2.3", "-m", "contact " + PRIVATE, GIT_COMMITTER_EMAIL=PRIVATE)
        self.git("branch", PRIVATE)
        self.git("rm", name)
        self.git("commit", "-m", "remove")
        hit = self.check(1, "--snapshot", "V1.2.3")
        self.assertFalse(hit["snapshot_ok"])
        self.assertEqual(hit["findings"]["snapshot_blobs"], 1)
        self.assertEqual(hit["findings"]["snapshot_trees"], 1)
        for field in ("committer", "tagger", "messages", "blobs", "trees", "refs"):
            self.assertGreater(hit["findings"][field], 0)
        clean = self.check(0, "--snapshot", self.git("rev-parse", "HEAD"))
        self.assertFalse(clean["history_ok"])

    def test_disjoint_backup_and_public_aliases(self):
        self.git("commit", "--allow-empty", "-m", "public",
                 GIT_AUTHOR_EMAIL="author" + "@users.noreply." + "github.com",
                 GIT_COMMITTER_EMAIL="noreply" + "@github." + "com")
        self.git("tag", "V1.2.3")
        orphan = self.git("commit-tree", "HEAD^{tree}", "-m", "private", GIT_AUTHOR_EMAIL=PRIVATE)
        self.git("update-ref", "refs/backup/unlisted-branch", orphan)
        summary = self.check(0, "--scope", "main", "--snapshot", "V1.2.3")
        self.assertTrue(summary["history_ok"])
        self.assertFalse(summary["full_history_ok"])
        self.assertEqual(summary["counts"]["commits"], 2)
        self.assertEqual(self.check(1)["counts"]["commits"], 3)
        self.check(2, "--scope", "main", "--snapshot", orphan)
        self.git("update-ref", "-d", "refs/backup/unlisted-branch")
        self.assertTrue(self.check(0)["full_history_ok"])

    def test_replaced_shallow_and_missing_objects(self):
        self.git("commit", "--allow-empty", "-m", "another")
        self.git("replace", "HEAD", self.first)
        self.check(2)
        self.git("replace", "-d", "HEAD")
        shallow = self.repo / ".git/shallow"
        shallow.write_text(self.git("rev-parse", "HEAD") + "\n", encoding="ascii")
        self.check(2)
        shallow.unlink()
        obj = self.repo / ".git/objects" / self.first[:2] / self.first[2:]
        obj.chmod(0o600)  # Windows 的松散对象可能带只读属性。
        obj.unlink()
        self.check(2)

    def test_exact_snapshot_only(self):
        for ref in ("HEAD", self.first[:8], "V1.2.3", "unlisted-branch", PRIVATE):
            self.assertFalse(self.check(2, "--snapshot", ref)["history_ok"])

    def test_local_address_and_public_robot(self):
        self.git("commit", "--allow-empty", "-m", "automated",
                 GIT_AUTHOR_EMAIL="noreply" + "@anthropic." + "com")
        self.assertTrue(self.check(0)["full_history_ok"])
        self.git("commit", "--allow-empty", "-m", "internal",
                 GIT_AUTHOR_EMAIL="unpublished" + "@" + "local")
        self.assertEqual(self.check(1)["findings"]["author"], 1)


if __name__ == "__main__":
    unittest.main()
