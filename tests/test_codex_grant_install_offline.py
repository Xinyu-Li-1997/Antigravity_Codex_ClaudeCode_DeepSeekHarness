# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from uuid import uuid4

from test_e2e_integration import INSTALLER, REPO_ROOT, _build_subprocess_cmd, _should_strip_host_env


class CodexGrantInstallTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="grant-install-"))).resolve()
        self.source = root / "source"
        self.source.mkdir()
        shutil.copy2(REPO_ROOT / "install.py", self.source / "install.py")
        shutil.copytree(REPO_ROOT / "template", self.source / "template",
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "logs", "state"))
        self.home = root / "home"
        self.home.mkdir()
        self.codex = self.home / ".codex"
        self.hooks = self.codex / "hooks"
        self.project = root / "project"
        self.project.mkdir()
        self.env = {k: v for k, v in os.environ.items()
                    if not _should_strip_host_env(k, v) and not k.startswith("GIT_")}
        self.env.update({
            "HOME": str(self.home), "USERPROFILE": str(self.home), "CODEX_HOME": str(self.codex),
            "LOCALAPPDATA": str(self.home / "local"), "APPDATA": str(self.home / "roaming"),
            "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_TERMINAL_PROMPT": "0",
        })

    def command(self, args, *, data=None, expected=0):
        result = subprocess.run(args, cwd=self.project, env=self.env, input=data,
                                text=True, encoding="utf-8", capture_output=True, timeout=40)
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        return result

    def install(self, *extra, expected=0):
        return self.command([sys.executable, "-B", "-X", "utf8", str(self.source / "install.py"),
                             "--app", "codex", "--codex-home", str(self.codex), "--skip-test",
                             "--no-zotero", "--yes", *extra], expected=expected)

    def test_registered_hooks_consume_once_after_upgrade_and_uninstall_revokes(self):
        self.command(["git", "init", "-b", "main"])
        self.command(["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                      "commit", "--allow-empty", "-m", "fixture"])
        remote = self.project.parent / "remote.git"
        self.command(["git", "init", "--bare", str(remote)])
        self.command(["git", "remote", "add", "origin", str(remote)])
        self.install()
        registry = self.codex / "hooks.json"
        original = registry.read_bytes()
        doc = json.loads(original)
        names = ("action_grants.py", "grant_git.py")
        assets = {rel: src for src, rel in INSTALLER._client_asset_sources("codex", self.source)}
        for name in names:
            installed = self.hooks / "_lib" / name
            self.assertEqual(installed.read_bytes(), assets[f"hooks/_lib/{name}"].read_bytes())
            installed.unlink()
        self.install()
        self.assertEqual(registry.read_bytes(), original)
        sid, turn = str(uuid4()), str(uuid4())
        trace = self.codex / "sessions" / "2026" / "01" / "01" / f"rollout-2026-01-01T00-00-00-{sid}.jsonl"
        trace.parent.mkdir(parents=True)
        header = {"id": sid, "source": "vscode", "cwd": str(self.project)}
        trace.write_text(json.dumps({"type": "session_meta", "payload": header}) + "\n", encoding="utf-8")

        def event(name, **fields):
            if name == "PreToolUse":
                fields["tool_use_id"] = str(uuid4())
            cmd = doc["hooks"][name][0]["hooks"][0]["command"]
            payload = {"hook_event_name": name, "session_id": sid, "turn_id": turn,
                       "transcript_path": str(trace), "cwd": str(self.project), **fields}
            response = self.command(_build_subprocess_cmd(cmd), data=json.dumps(payload))
            return json.loads(response.stdout)

        def submit(prompt):
            nonlocal turn
            turn = str(uuid4())
            event("UserPromptSubmit", prompt=prompt)
            # 宿主可以在钩子返回后写入真人消息，到 PreToolUse 才可复核。
            item = {
                "type": "message", "role": "user",
                "content": [{"type": "input_text", "text": prompt}],
                "internal_chat_message_metadata_passthrough": {
                    "turn_id": turn, "content_item_metadata": [{"provenance": {"type": "user"}}],
                },
            }
            with trace.open("a", encoding="utf-8") as log:
                log.write(json.dumps({"type": "response_item", "payload": item}) + "\n")

        tool = {"tool_name": "Bash", "tool_input": {"command": "git push --no-follow-tags origin HEAD:refs/heads/main"}}
        self.assertEqual(event("PreToolUse", **tool)["hookSpecificOutput"]["permissionDecision"], "deny")
        submit("授权推送 main 分支")
        self.assertEqual(event("PreToolUse", **tool), {})
        self.assertEqual(event("PreToolUse", **tool)["hookSpecificOutput"]["permissionDecision"], "deny")

        # 卸载时保留自定义事件、状态文件，但应撤销仍有效的会话授权。
        submit("授权推送 main 分支")
        grant_file = self.hooks / "state" / "action_grants" / f"{sid}.json"
        self.assertTrue(grant_file.is_file())
        doc["hooks"]["Stop"].append({"hooks": [{"type": "command", "command": "echo custom"}]})
        registry.write_text(json.dumps(doc), encoding="utf-8")
        custom_state = self.hooks / "state" / "custom.txt"
        custom_state.write_bytes(b"custom")
        self.install("--uninstall")
        for name in names:
            self.assertFalse((self.hooks / "_lib" / name).exists())
        self.assertFalse(grant_file.exists())
        self.assertEqual(custom_state.read_bytes(), b"custom")
        self.assertIn("echo custom", registry.read_text(encoding="utf-8"))
        self.assertFalse((self.source / "template/user-guard/hooks/logs").exists())

    def test_incomplete_source_aborts_before_hook_registration(self):
        (self.source / "template/user-guard/hooks/_lib/action_grants.py").unlink()
        self.assertIn("action_grants.py", self.install(expected=2).stderr)
        self.assertFalse((self.codex / "hooks.json").exists())


if __name__ == "__main__":
    unittest.main()
