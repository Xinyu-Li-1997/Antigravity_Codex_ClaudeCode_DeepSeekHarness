# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""Regression coverage for discovery and scratch files in the standard test entry point."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]


class TestFixtureIsolation(unittest.TestCase):
    def test_platform_simulation_does_not_change_native_environment_api(self):
        if __package__:
            from ._fixture_environment import patch_environ
        else:
            from _fixture_environment import patch_environ
        other = 'nt' if os.name == 'posix' else 'posix'
        with mock.patch.object(os, 'name', other), patch_environ({'TEST_NATIVE_EMPTY': ''}):
            child = subprocess.run([sys.executable, '-c',
                                    "import os; assert os.getenv('TEST_NATIVE_EMPTY') == ''"], capture_output=True)
            self.assertEqual(child.returncode, 0, child.stderr)

    def test_nested_decorator_restores_environment_for_each_call(self):
        if __package__:
            from ._fixture_environment import patch_environ
        else:
            from _fixture_environment import patch_environ
        key = 'TEST_REENTRANT_FIXTURE'
        with patch_environ({key: 'outer'}):
            @patch_environ({key: 'inner'})
            def visit(depth):
                self.assertEqual(os.environ[key], 'inner')
                os.environ[key] = 'changed'
                if depth:
                    visit(depth - 1)
                    self.assertEqual(os.environ[key], 'changed')
            visit(2)
            self.assertEqual(os.environ[key], 'outer')

    def test_native_git_keeps_valid_empty_config_through_import_and_fixture(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_CONFIG_")}
        env.update(GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="example.empty",
                   GIT_CONFIG_VALUE_0="", GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        script = """
import subprocess, sys
sys.path.insert(0, 'tests')
def native_git(stage):
    p = subprocess.run(['git', 'config', '--get', 'example.empty'], capture_output=True)
    assert p.returncode == 0 and not p.stdout.strip(), (stage, p.returncode, p.stderr)
native_git('initial')
import test_claude_and_router_offline as suite
native_git('discovery')
case = suite.OfflineSandbox()
try:
    case.setUp()
finally:
    case.doCleanups()
native_git('after fixture')
"""
        proc = subprocess.run([sys.executable, "-B", "-X", "utf8", "-c", script],
                              cwd=ROOT, env=env, capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_source_archive_excludes_evidence_and_concurrent_scratch(self):
        try:
            import test_e2e_integration as e2e
        except ImportError:
            from tests import test_e2e_integration as e2e

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("docs/new.md", ".integration-evidence/readback.md",
                         ".pytest_cache/run-a/bill.md", ".pytest_cache/run-b/bill.md"):
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("content", encoding="utf-8")
            with mock.patch.object(e2e, "REPO_ROOT", root):
                self.assertEqual(e2e.TestEndToEndIntegration()._managed_repo_files("*.md"),
                                 ["docs/new.md"])
