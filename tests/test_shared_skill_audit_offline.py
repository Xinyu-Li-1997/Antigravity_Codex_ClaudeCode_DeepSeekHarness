# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""Codex 共享技能发现目录的零写盘体检。"""

import contextlib
import io
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import install


class SharedSkillAuditTests(unittest.TestCase):
    def test_compare_only_present_known_skills_and_report_retired_skill(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            template = root / "template"
            original = template / "skills" / "cae-writing"
            original.mkdir(parents=True)
            (original / "SKILL.md").write_bytes(b"current")
            (original / "guide.md").write_bytes(b"reference")
            shared = root / ".agents" / "skills"
            unknown = shared / "personal"
            unknown.mkdir(parents=True)
            (unknown / "SKILL.md").write_bytes(b"private")
            ctx = install._AuditContext(root, template, root, {}, {}, False)

            names = ["cae-writing", "cae-axioms"]
            self.assertEqual(install._audit_codex_shared_skills(ctx, names), [])
            destination = shared / "cae-writing"
            shutil.copytree(original, destination)
            (destination / "fleet_profile.local.json").write_bytes(b"private")
            self.assertEqual(install._audit_codex_shared_skills(ctx, names), [])
            (destination / "SKILL.md").write_bytes(b"old")
            (destination / "guide.md").unlink()
            (destination / "retired.md").write_bytes(b"old")
            (shared / "fleet-evolve").mkdir()
            (shared / "fleet-evolve" / "SKILL.md").write_bytes(b"retired skill")
            self.assertCountEqual(install._audit_codex_shared_skills(ctx, names), [
                "skills/cae-writing/SKILL.md", "skills/cae-writing/guide.md",
                "skills/cae-writing/retired.md", "skills/fleet-evolve",
            ])
            self.assertEqual(ctx.errors, {})
            self.assertEqual((destination / "SKILL.md").read_bytes(), b"old")

    def test_host_report_requires_manual_review_and_sandbox_skips_discovery(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            skill = home / ".agents" / "skills" / "fleet-evolve"
            skill.mkdir(parents=True)
            (skill / "SKILL.md").write_bytes(b"retired")
            env = {"CODEX_HOME": str(home / ".codex"), "CLAUDE_CONFIG_DIR": str(home / ".claude"),
                   "DSH_HOME": str(home / ".dsh")}
            with mock.patch.object(Path, "home", return_value=home), mock.patch.dict(os.environ, env), \
                    mock.patch.object(install, "_audit_host_toolchain", return_value={}):
                cmd = ["install.py", "--app", "codex", "--codex-home", env["CODEX_HOME"],
                       "--no-zotero", "--skip-test", "--yes"]
                with mock.patch.object(sys, "argv", cmd), contextlib.redirect_stdout(io.StringIO()):
                    install.main()
                isolated = install.audit_upgrade_status(detection={}, app_scope="codex", is_sandbox_run=True)
                self.assertNotIn("shared_skill_drift", isolated["codex"])
                self.assertNotIn("sync_codex", isolated["summary"]["recommended_actions"])
                report = install.audit_upgrade_status(detection={}, app_scope="codex")
                self.assertEqual(report["codex"]["drift_files"], [])
                self.assertEqual(report["codex"]["shared_skill_drift"], ["skills/fleet-evolve"])
                self.assertEqual(report["summary"]["recommended_actions"].count("sync_codex"), 1)
                self.assertIn("fleet-evolve", report["summary"]["action_details"]["sync_codex"])
                self.assertFalse(report["summary"]["all_aligned"])
                (home / ".codex" / "skills" / "cae-writing" / "SKILL.md").unlink()
                both = install.audit_upgrade_status(detection={}, app_scope="codex")
                self.assertIn("skills/cae-writing/SKILL.md", both["codex"]["drift_files"])
                self.assertEqual(both["summary"]["recommended_actions"].count("sync_codex"), 1)
                with mock.patch.dict(os.environ, {"CODEX_HOME": str(home / ".agents")}):
                    same_root = install.audit_upgrade_status(detection={}, app_scope="codex")
                self.assertNotIn("shared_skill_drift", same_root["codex"])
                self.assertIn("skills/fleet-evolve", same_root["codex"]["drift_files"])
                self.assertNotIn("action_details", same_root["summary"])

    def test_custom_skills_only_audit_rejects_wrong_scope_before_probing(self):
        cmd = ["install.py", "--audit-upgrade", "--codex-skills-dir", "custom-skills"]
        errors = io.StringIO()
        with mock.patch.object(sys, "argv", cmd), mock.patch.object(install, "audit_upgrade_status") as audit, \
                contextlib.redirect_stderr(errors), self.assertRaises(SystemExit) as stopped:
            install.main()
        self.assertEqual(stopped.exception.code, 2)
        self.assertIn("--dry-run", errors.getvalue())
        audit.assert_not_called()
