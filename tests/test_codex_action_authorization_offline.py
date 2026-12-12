# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0

from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4


if __package__:
    from ._fixture_environment import patch_environ
else:
    from _fixture_environment import patch_environ


ROOT = Path(__file__).resolve().parents[1]
HOOKS = ROOT / "template" / "user-guard" / "hooks"
sys.path.insert(0, str(HOOKS))
sys.path.insert(0, str(HOOKS.parent / "skills" / "cae-harness" / "scripts"))

from _lib import action_grants
import status_guard
import uguard_hook


class CodexActionAuthorizationTests(unittest.TestCase):
    sid = "session-grants"
    push = "git push origin HEAD:refs/heads/main"
    release_commands = (
        "git tag -a V5.1.1 -m x",
        "git push origin refs/tags/V5.1.1",
        "gh release create V5.1.1 --repo example/fixture --verify-tag --title t --notes n",
    )

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="action-grants-"))).resolve()
        self.project = self.root / "project"
        self.outside = self.root / "outside with spaces"
        self.sibling = self.root / "outside with spaces-extra"
        self.state = self.root / "state"
        self.logs = self.root / "logs"
        self.policy = self.root / "policy"
        codex_home = self.root / "codex"
        self.trace = codex_home / "sessions" / "rollout.jsonl"
        self.trace.parent.mkdir(parents=True)
        self.meta = {"id": self.sid, "cwd": str(self.project), "source": "vscode"}
        self.trace.write_text(json.dumps({"type": "session_meta", "payload": self.meta}) + "\n", encoding="utf-8")
        self.turn = str(uuid4())
        for directory in (self.project, self.outside, self.sibling, self.state, self.logs, self.policy):
            directory.mkdir()
        self.enterContext(patch_environ({
            "CAE_HARNESS_DEPTH": "0", "LOCALAPPDATA": str(self.root), "CODEX_HOME": str(codex_home),
            "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_COUNT": "0",
        }))
        for args in (("init", "-b", "main"), ("-c", "user.name=Tester", "-c", "user.email=ci@example.invalid",
                                               "commit", "--allow-empty", "-m", "fixture"),
                     ("remote", "add", "origin", "https://github.com/example/fixture.git")):
            proc = subprocess.run(["git", *args], cwd=self.project, capture_output=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
        self.enterContext(patch.object(status_guard, "get_data_dirs", return_value=(self.state, self.logs)))
        # 独立的 Git 绑定测试核验生产门禁与标签对象，此处模拟已满足发布前提。
        self.enterContext(patch("_lib.grant_git.release_precondition", return_value=True))

    def event(self, event, extra=None, *, client="codex", sid=None, handoff_mode="off"):
        base = {"cwd": str(self.project), "session_id": sid or self.sid, "turn_id": self.turn,
                "transcript_path": str(self.trace)}
        return uguard_hook.dispatch_hook_event(
            client, event, {**base, **(extra or {})},
            state_dir_str=str(self.state), log_dir_str=str(self.logs), handoff_mode=handoff_mode,
        )

    def append_record(self, prompt, provenance="user"):
        row = {"type": "response_item", "payload": {
            "type": "message", "role": "user", "content": [{"type": "input_text", "text": prompt}],
            "internal_chat_message_metadata_passthrough": {"turn_id": self.turn,
                "content_item_metadata": [{"provenance": {"type": provenance}}]},
        }}
        with self.trace.open("a", encoding="utf-8") as log:
            log.write(json.dumps(row) + "\n")

    def prompt(self, prompt, **kwargs):
        self.turn = str(uuid4())
        response = self.event("UserPromptSubmit", {"prompt": prompt}, **kwargs)
        self.append_record(prompt)
        return response

    def pre(self, command=None, *, client="codex", tool="exec_command", args=None, **kwargs):
        if client == "antigravity":
            return self.event("PreToolUse", {
                "conversationId": self.sid, "workspacePaths": [str(self.project)],
                "toolCall": {"name": "run_command", "args": {"CommandLine": command}},
            }, client=client)
        if tool == "exec_command" and client == "claude":
            tool = "Bash"
        return self.event("PreToolUse", {
            "tool_name": tool, "tool_input": {"command": command} if args is None else args,
        }, client=client, **kwargs)

    def assert_denied(self, response, reason=None):
        specific = response.get("hookSpecificOutput", {})
        self.assertEqual(specific.get("permissionDecision"), "deny", response)
        if reason:
            self.assertIn(reason, specific["permissionDecisionReason"])

    def write(self, path):
        return self.pre(tool="Write", args={"file_path": str(path), "content": "x"})

    def test_push_and_release_grants_are_independently_single_use(self):
        prompt = "授权推送 main 分支"
        self.prompt(prompt)
        self.assertEqual(self.pre(self.push), {})
        self.assert_denied(self.pre(self.push), "授权已过期或已使用")
        self.prompt("授权发布 V5.1.1")
        for command in self.release_commands:
            with self.subTest(command=command):
                self.assertEqual(self.pre(command), {})
                self.assert_denied(self.pre(command), "授权已过期或已使用")
        entries = json.loads((self.state / "action_grants" / f"{self.sid}.json").read_text(encoding="utf-8"))
        self.assertEqual(entries[0]["prompt_sha256"], hashlib.sha256(prompt.encode()).hexdigest())
        self.assertTrue(all(entry["uses_left"] == 0 and entry["expires_at"] - entry["issued_at"] == 14400
                            for entry in entries))


    def test_scope_and_revocation(self):
        self.prompt("授权推送 main 分支")
        self.assert_denied(self.pre("git push origin HEAD:refs/heads/other"))
        with patch("_lib.grant_git.release_precondition", return_value=False):
            self.assert_denied(self.pre(self.push))
        self.prompt("撤回授权")
        self.assert_denied(self.pre(self.push))
        self.prompt("授权推送 main 分支")
        subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t@example.invalid",
                        "commit", "--allow-empty", "-m", "next"], cwd=self.project, capture_output=True, check=True)
        self.assert_denied(self.pre(self.push))

    def test_expiration_and_non_user(self):
        text = "授权推送 main 分支"
        self.event("UserPromptSubmit", {"prompt":text})
        self.append_record(text, provenance="system")
        self.assert_denied(self.pre(self.push))
        self.prompt(text)
        with patch("time.time", return_value=4102444800):
            self.assert_denied(self.pre(self.push))

    def test_directory_grant_single_use(self):
        self.prompt(f'授权写入 "{self.outside}"')
        self.assert_denied(self.write(self.sibling / "file.txt"))
        self.assertEqual(self.write(self.outside / "one.txt"), {})
        self.assert_denied(self.write(self.outside / "two.txt"))

    def test_unknown_forms_and_mixed_revocation(self):
        self.assert_denied(self.pre("git.exe push origin main"))
        self.assert_denied(self.pre("git --no-pager push origin main"))
        self.prompt("授权推送 main 分支")
        self.prompt("撤回授权。请继续只读审查。")
        self.assert_denied(self.pre(self.push))
        self.assert_denied(self.pre(tool="apply_patch", args="invalid patch"))
        text = f"*** Begin Patch\n*** Update File: a.txt\n*** Move to: {self.outside / 'a.txt'}\n*** End Patch"
        self.assert_denied(self.pre(tool="apply_patch", args={"input":text}))
