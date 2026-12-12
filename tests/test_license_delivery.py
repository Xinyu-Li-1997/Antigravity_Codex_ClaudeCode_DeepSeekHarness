# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""用隔离的插件和技能副本核对许可来源、升级与精确卸载。"""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import install


ROOT = Path(__file__).resolve().parents[1]
SKILLS = ("cae-axioms", "cae-writing", "cae-harness")
NOTICES = ("LICENSE", "NOTICE")


class LicenseDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.targets = {
            "antigravity": ("--target-dir", self.base/"agy/plugins/user-guard"),
            "codex": ("--codex-home", self.base/"codex"),
            "claude": ("--claude-home", self.base/"claude"),
            "dsh": ("--dsh-home", self.base/"dsh"),
        }

    def invoke(self, client, *flags, success=True):
        selected = self.targets if client == "all" else [client]
        paths = [str(value) for name in selected for value in self.targets[name]]
        args = [sys.executable, "-B", "-X", "utf8", str(ROOT/"install.py"),
                "--app", client, *paths, "--skip-test", "--yes", "--no-zotero",
                "--no-sandbox-config", "--no-model-config", *flags]
        env = {k: v for k, v in os.environ.items() if not k.startswith((
            "CLAUDE_", "CODEX_", "DSH_", "UGUARD_", "USER_GUARD_", "CAE_", "GEMINI_"))}
        home = str(self.base/"home")
        env.update(HOME=home, USERPROFILE=home, LOCALAPPDATA=home, APPDATA=home)
        result = subprocess.run(args, cwd=self.base, env=env, capture_output=True, timeout=120,
                                text=True, encoding="utf8")
        self.assertEqual(result.returncode == 0, success, result.stderr)
        return result.stdout

    def copies(self):
        for client, (_, target) in self.targets.items():
            roots = [target/"skills"/s for s in SKILLS]
            if client == "antigravity":
                roots.append(target)
            for folder in roots:
                owner = target if client == "antigravity" else folder
                for doc in NOTICES:
                    yield folder/doc, owner

    def test_standalone_install_combined_audit_upgrade_uninstall(self):
        for client in self.targets:
            self.invoke(client)
        for client, (_, target) in self.targets.items():
            if client != "antigravity":
                for doc in NOTICES:
                    self.assertFalse((target/doc).exists())
            self.assertFalse((target/"skills/fleet-evolve").exists())
        entries = list(self.copies())
        self.assertEqual(len(entries), 26)
        for path, owner in entries:
            with self.subTest(dest=path.relative_to(self.base)):
                source = (ROOT/path.name).read_bytes()
                self.assertEqual(path.read_bytes(), source)
                self.assertFalse(path.samefile(ROOT/path.name))
                manifest = json.loads((owner/install._OWNED).read_bytes())
                self.assertEqual(manifest["files"][path.relative_to(owner).as_posix()],
                                 hashlib.sha256(source).hexdigest())
        for client, (_, root) in self.targets.items():
            (root/"skills/cae-writing/NOTICE").unlink()
        report = json.loads(self.invoke("all", "--audit-upgrade"))
        for client in self.targets:
            self.assertIn("skills/cae-writing/NOTICE", report[client]["drift_files"])
        self.invoke("all")
        report = json.loads(self.invoke("all", "--audit-upgrade"))
        for client in self.targets:
            self.assertFalse(report[client]["drift_files"])
        self.invoke("all", "--uninstall")
        self.assertFalse(any(p.exists() for p, _ in entries))

    def test_conflict_in_final_client_stops_all_before_writes(self):
        self.invoke("all")
        agy = self.targets["antigravity"][1]
        (agy/"NOTICE").unlink()
        local = self.targets["dsh"][1]/"skills/cae-writing/NOTICE"
        local.write_bytes(b"user notice")
        report = json.loads(self.invoke("all", "--audit-upgrade"))
        self.assertIn("NOTICE", report["antigravity"]["drift_files"])
        self.assertIn("skills/cae-writing/NOTICE", report["dsh"]["drift_files"])
        for flags in (("--dry-run",), ()):
            self.invoke("all", *flags, success=False)
            self.assertFalse((agy/"NOTICE").exists())
            self.assertEqual(local.read_bytes(), b"user notice")
        self.invoke("all", "--uninstall")
        self.assertEqual(local.read_bytes(), b"user notice")

    def test_no_skill_keeps_client_root_and_other_skills_private(self):
        for client in ("codex", "claude", "dsh"):
            root = self.targets[client][1]
            root.mkdir()
            (root/"NOTICE").write_bytes(b"local")
            flag = f"--no-{client}-skill"
            self.invoke(client, flag)
            self.assertFalse((root/"skills").exists())
            self.assertFalse((root/"LICENSE").exists())
            self.invoke(client, flag, "--uninstall")
            self.assertEqual((root/"NOTICE").read_bytes(), b"local")

    def test_legacy_skill_does_not_transfer_user_files_to_installer(self):
        target = self.targets["codex"][1]/"skills/cae-writing"
        self.invoke("codex")
        marker = target/install._OWNED
        marker.unlink()
        local = target/"NOTICE"
        local.write_bytes(b"personal")
        self.invoke("codex", success=False)
        self.assertFalse(marker.exists())
        self.assertEqual(local.read_bytes(), b"personal")
        local.write_bytes((ROOT/"NOTICE").read_bytes())
        (target/"LICENSE").unlink()
        self.invoke("codex")
        owned = json.loads(marker.read_bytes())["files"]
        self.assertNotIn("NOTICE", owned)
        self.assertIn("LICENSE", owned)
        self.invoke("codex", "--uninstall")
        self.assertEqual(local.read_bytes(), (ROOT/"NOTICE").read_bytes())
        self.assertFalse((target/"LICENSE").exists())

    def test_unmanaged_legacy_uninstall_never_deletes_matching_legal_text(self):
        self.invoke("dsh")
        target = self.targets["dsh"][1]/"skills/cae-axioms"
        (target/install._OWNED).unlink()
        self.invoke("dsh", "--uninstall")
        for name in NOTICES:
            self.assertEqual((target/name).read_bytes(), (ROOT/name).read_bytes())

    def test_versioned_notice_upgrade_and_link_checks(self):
        root = self.base/"source"
        tpl = root/"template/user-guard/skills/cae-writing"
        tpl.mkdir(parents=True)
        (tpl/"SKILL.md").write_bytes(b"skill")
        dest = self.base/"cae-writing"
        src = root/"NOTICE"
        self.assertEqual(len(install._plan_mirror(tpl, dest).writes), 1)
        (root/"install.py").write_bytes(b"installer")
        with self.assertRaises(ValueError):
            install._plan_mirror(tpl, dest)
        (root/"LICENSE").write_bytes(b"license")
        with self.assertRaises((FileNotFoundError, ValueError)):
            install._plan_mirror(tpl, dest)
        src.write_bytes(b"original")
        install.mirror_sync_plugin(tpl, dest)
        src.write_bytes(b"revised")
        install.mirror_sync_plugin(tpl, dest)
        self.assertEqual((dest/"NOTICE").read_bytes(), b"revised")
        for name in NOTICES:
            (root/name).unlink()
        with self.assertRaises(ValueError):
            install.mirror_sync_plugin(tpl, dest)
        self.assertEqual((dest/"NOTICE").read_bytes(), b"revised")
        (root/"LICENSE").write_bytes(b"license")
        src.write_bytes(b"revised")
        (tpl/"NOTICE").write_bytes(b"shadow")
        with self.assertRaises(ValueError):
            install._plan_mirror(tpl, dest)
        (tpl/"NOTICE").unlink()
        link = self.base/"other"
        link.hardlink_to(dest/"NOTICE")
        with self.assertRaises(ValueError):
            install._plan_mirror(tpl, dest)
        self.assertEqual(link.read_bytes(), b"revised")

    def test_retired_skill_cleans_only_unchanged_owned_notices(self):
        root = self.base/"source"
        plugin = root/"template/user-guard"
        old = plugin/"skills/old-skill"
        old.mkdir(parents=True)
        (old/"SKILL.md").write_bytes(b"old")
        for name in NOTICES:
            (root/name).write_bytes(name.encode())
        dest = self.base/"plugin"
        install.mirror_sync_plugin(plugin, dest)
        retired = dest/"skills/old-skill"
        self.assertEqual((retired/"LICENSE").read_bytes(), b"LICENSE")
        (retired/"NOTICE").write_bytes(b"local")
        (old/"SKILL.md").unlink()
        old.rmdir()
        install.mirror_sync_plugin(plugin, dest)
        self.assertFalse((retired/"LICENSE").exists())
        self.assertEqual((retired/"NOTICE").read_bytes(), b"local")
