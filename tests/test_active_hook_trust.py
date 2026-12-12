# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""脱离已退役的路由器，核对安装副本的钩子信任、交接策略与个人配置。"""
from contextlib import redirect_stderr
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import tomllib
import unittest

if __package__:
    from ._fixture_environment import patch_environ
else:
    from _fixture_environment import patch_environ

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import install


class ActiveHookTrustTests(unittest.TestCase):
    policy = "hooks/state/handoff/policy.json"
    slots = ("session_start", "post_compact", "user_prompt_submit", "pre_tool_use", "stop")

    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.codex = self.home / "Codex test"
        self.claude = self.home / "Claude test"
        self.config = self.codex / "config.toml"
        self.hooks = self.codex / "hooks.json"
        self.settings = self.claude / "settings.json"
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith(
            ("USER_GUARD_", "UGUARD_", "CAE_", "CODEX_", "CLAUDE_", "DSH_", "ANTHROPIC_", "XDG_"))}
        env.update(HOME=str(self.home), USERPROFILE=str(self.home), LOCALAPPDATA=str(self.home),
                   APPDATA=str(self.home), CAE_FLEET_PROFILE_LOCAL=str(self.home / "absent.json"))
        self.enterContext(patch_environ(env, clear=True))

    def install_clients(self, *options):
        proc = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", str(ROOT/"install.py"),
             "--codex-home", str(self.codex), "--claude-home", str(self.claude),
             "--yes", "--no-zotero", "--skip-test", *options],
            cwd=self.home, capture_output=True, encoding="utf-8", timeout=90,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        return proc

    def audit(self, *, custom_command=False):
        with redirect_stderr(io.StringIO()) as diagnostics:
            report = install.audit_upgrade_status(
                ROOT, codex_root=self.codex, claude_root=self.claude, detection={}, is_sandbox_run=True,
            )
        self.assertNotIn(str(self.home), diagnostics.getvalue())
        if custom_command:
            self.assertIn("<codex>/hooks.json", diagnostics.getvalue())
        self.assertCountEqual(report["summary"]["evaluated_clients"], ["codex", "claude"])
        self.assertNotIn(json.dumps(str(self.home))[1:-1], json.dumps(report))
        return report

    def test_codex_trust_requires_all_managed_slots_and_matching_commands(self):
        self.install_clients()
        base = self.config.read_text(encoding="utf-8")
        records = [
            f"\n[hooks.state.{json.dumps(str(self.hooks) + ':' + event + ':0:0')}]\n"
            'trusted_hash = "sha256:fixture"\n'
            for event in self.slots
        ]

        def check(status, count, *, aligned=True):
            report = self.audit(custom_command=not aligned)
            info = report["codex"]
            trust = info["hooks_trust"]
            self.assertEqual(trust["status"], status)
            self.assertEqual((trust["managed_count"], trust["trusted_count"]), (5, count))
            self.assertIs(trust["hash_verified"], False)
            self.assertIs(report["summary"]["codex_hash_verified"], False)
            self.assertIs(info["hooks_aligned"], aligned)
            self.assertEqual("review_codex_hook_trust" in report["summary"]["recommended_actions"],
                             status == "untrusted_or_partial")
            return trust

        check("unrecorded", 0)
        # 同一合成目录按已具备信任功能的宿主解释时，缺失记录应触发复核。
        host = install._audit_codex_hook_trust(
            self.codex, self.hooks, json.loads(self.hooks.read_bytes()), tomllib.loads(base),
            codex_version="0.171.0", is_sandbox_run=False,
        )
        self.assertEqual(host["status"], "untrusted_or_partial")
        self.assertEqual(len(host["missing_entries"]), 5)

        self.config.write_text(base + "".join(records[:-1]), encoding="utf-8")
        missing = check("untrusted_or_partial", 4)
        self.assertEqual(missing["missing_entries"], ["<codex>/hooks.json:stop:0:0"])
        blank = records[-1].replace("sha256:fixture", " ")
        self.config.write_text(base + "".join(records[:-1]) + blank, encoding="utf-8")
        check("untrusted_or_partial", 4)
        self.config.write_text(base + "".join(records), encoding="utf-8")
        full = check("slots_recorded", 5)
        self.assertEqual(full["missing_entries"], [])
        self.assertEqual(full["orphan_entries"], [])

        doc = json.loads(self.hooks.read_bytes())
        doc["hooks"]["Stop"][0]["hooks"][0]["command"] += " --extra-drift"
        self.hooks.write_text(json.dumps(doc), encoding="utf-8")
        check("untrusted_or_partial", 5, aligned=False)
        self.assertIn(str(self.hooks), self.install_clients("--dry-run").stderr)

    def test_missing_or_invalid_policy_is_reported_without_rewriting_it(self):
        self.install_clients()
        clients = {"codex": self.codex, "claude": self.claude}
        for name, home in clients.items():
            path = home / self.policy
            original = path.read_bytes()
            for content in (None, b"{", b'{"mode":"unknown","compact_limit":0}',
                            b'{"mode":"enforce","compact_limit":true}',
                            b'{"mode":"enforce","compact_limit":-1}'):
                with self.subTest(client=name, content=content):
                    if content is None:
                        path.unlink()
                    else:
                        path.write_bytes(content)
                    report = self.audit()
                    for other in clients:
                        self.assertIs(report[other]["hooks_aligned"], True)
                        self.assertEqual(self.policy in report[other]["drift_files"], other == name)
                        self.assertEqual("sync_" + other in report["summary"]["recommended_actions"],
                                         other == name)
                    self.assertEqual(path.read_bytes() if path.exists() else None, content)
            path.write_bytes(original)

        self.install_clients("--codex-handoff-mode", "off", "--claude-handoff-mode", "off")
        report = self.audit()
        for name, home in clients.items():
            self.assertEqual(json.loads((home/self.policy).read_bytes())["mode"], "off")
            self.assertNotIn("sync_" + name, report["summary"]["recommended_actions"])

    def test_first_install_and_upgrade_preserve_personal_settings(self):
        self.codex.mkdir()
        self.claude.mkdir()
        self.config.write_text('model = "personal"\nmodel_reasoning_effort = "low"\n', encoding="utf-8")
        custom = [{"hooks": [{"type": "command", "command": "personal-hook"}]}]
        self.hooks.write_text(json.dumps({"hooks": {"Notification": custom}}), encoding="utf-8")
        settings = {"env": {"PERSONAL_SETTING": "keep"}, "effortLevel": "low",
                    "hooks": {"Notification": custom}}
        self.settings.write_text(json.dumps(settings), encoding="utf-8")
        policy = {"mode": "enforce", "compact_limit": 8}
        for home in (self.codex, self.claude):
            path = home / self.policy
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps(policy), encoding="utf-8")
        for stage in ("install", "upgrade"):
            with self.subTest(stage=stage):
                self.install_clients()
                cfg = tomllib.loads(self.config.read_text(encoding="utf-8"))
                self.assertEqual((cfg["model"], cfg["model_reasoning_effort"]), ("personal", "low"))
                cl = json.loads(self.settings.read_bytes())
                self.assertEqual(cl["env"], settings["env"])
                self.assertEqual(cl["effortLevel"], "low")
                for doc in (json.loads(self.hooks.read_bytes()), cl):
                    self.assertEqual(doc["hooks"]["Notification"], custom)
                report = self.audit()
                for name, home in (("codex", self.codex), ("claude", self.claude)):
                    self.assertEqual(json.loads((home/self.policy).read_bytes()), policy)
                    self.assertTrue(report[name]["hooks_aligned"])
                    self.assertNotIn("sync_" + name, report["summary"]["recommended_actions"])
