# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""Offline deployment orchestration tests. No installer or service is started."""

from __future__ import annotations

import argparse
from contextlib import redirect_stdout
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("tested_web_deployer", ROOT / "tools/cloud-relay/deploy_web_bridge.py")
DEPLOY = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(DEPLOY)
CORE = DEPLOY.load_core()


class TestWebBridgeDeployment(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="web-bridge-deploy-")
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name).resolve()
        self.repo = self.base / "repo"
        self.repo.mkdir()
        self.workspace = self.base / "workspace"
        self.workspace.mkdir()
        self.bridge_home = self.base / "bridge"
        self.user_home = self.base / "home"
        self.user_home.mkdir()
        npm_cli = self.base / "node_modules/npm/bin/npm-cli.js"
        npm_cli.parent.mkdir(parents=True)
        npm_cli.write_text("// npm fixture\n", encoding="utf-8")
        self.args = argparse.Namespace(
            bridge_home=str(self.bridge_home), workspace=str(self.workspace),
            writable_workspace=False, wsl_distribution=None,
            expected_proxy_pid=None, expected_proxy_start=None, dry_run=False,
        )
        self.start = "2026-12-04T16:02:35.4078210Z"
        self.listener = {"pid": 123, "name": "node", "started_at": self.start, "addresses": ["::1"]}
        self.patches = (
            mock.patch.object(DEPLOY, "REPO_ROOT", self.repo),
            mock.patch.object(DEPLOY.Path, "home", return_value=self.user_home),
            mock.patch.object(DEPLOY.shutil, "which", side_effect=lambda name: str(self.base / name)),
            mock.patch.object(DEPLOY, "listeners", return_value=[]),
        )
        for patch in self.patches:
            patch.start()
            self.addCleanup(patch.stop)

    def installed_files(self):
        for relative in (".codex/skills/cae-harness/scripts/cae_harness.py", ".codex/hooks/_lib/uguard_core.py"):
            path = self.user_home / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("# installed fixture\n", encoding="utf-8")

    def proxy_package(self):
        package = self.bridge_home / "node_modules" / DEPLOY.PROXY_PACKAGE
        (package / "dist").mkdir(parents=True)
        (package / "package.json").write_text(json.dumps({
            "name": DEPLOY.PROXY_PACKAGE, "version": DEPLOY.PROXY_VERSION,
        }), encoding="utf-8")
        (package / "dist/index.js").write_text("// proxy fixture\n", encoding="utf-8")

    def test_plan_is_readonly_and_selects_exact_commands(self):
        self.args.wsl_distribution = "Ubuntu-24.04"
        before = sorted(self.base.rglob("*"))
        with mock.patch.object(DEPLOY, "wsl_path", return_value="/mnt/d/source"):
            plan = DEPLOY.build_plan(self.args, CORE)
        self.assertEqual(before, sorted(self.base.rglob("*")))
        self.assertEqual(plan["sync_commands"][0][-4:], ["--app", "all", "--yes", "--skip-test"])
        self.assertEqual([cmd[-3] for cmd in plan["sync_commands"][1:]], ["codex", "claude", "antigravity"])
        self.assertTrue(all("--distribution" in cmd for cmd in plan["sync_commands"][1:]))
        self.assertEqual(plan["npm_command"][-1], "@srbhptl39/mcp-superassistant-proxy@0.1.9")
        self.assertIn("--ignore-scripts", plan["npm_command"])
        self.assertEqual(plan["npm_command"][3:5], ["--prefix", str(self.bridge_home)])
        self.assertFalse(plan["writable_workspace"])
        self.assertEqual(DEPLOY.wsl_path(r"D:\Data\sample repository"), "/mnt/d/Data/sample repository")

    def test_dry_run_entrypoint_never_deploys_or_installs(self):
        output = io.StringIO()
        with mock.patch.object(DEPLOY, "IS_WINDOWS", True), mock.patch.object(DEPLOY, "load_core", return_value=CORE), \
                mock.patch.object(DEPLOY, "deploy") as deploy, mock.patch.object(DEPLOY.subprocess, "run") as run, \
                redirect_stdout(output):
            result = DEPLOY.main(["--bridge-home", str(self.bridge_home), "--workspace", str(self.workspace), "--dry-run"])
        self.assertEqual(result, 0)
        self.assertTrue(json.loads(output.getvalue())["dry_run"])
        deploy.assert_not_called()
        run.assert_not_called()
        self.assertFalse(self.bridge_home.exists())

    def test_listener_identity_must_match_pid_name_and_start(self):
        self.assertEqual(DEPLOY.check_old_listener([self.listener], 123, self.start), self.listener)
        self.assertEqual(DEPLOY.check_old_listener([self.listener], 123, "2026-12-05T00:02:35.407821+08:00"), self.listener)
        self.assertIsNone(DEPLOY.check_old_listener([], None, None))
        for rows, pid, start in (
            ([self.listener], None, None), ([self.listener], 124, self.start),
            ([self.listener], 123, "2026-12-04T16:02:36+00:00"),
            ([{**self.listener, "name": "other"}], 123, self.start),
            ([self.listener, {**self.listener, "pid": 124}], 123, self.start),
        ):
            with self.subTest(rows=rows, pid=pid, start=start), self.assertRaises(DEPLOY.DeploymentError):
                DEPLOY.check_old_listener(rows, pid, start)

    def test_rejects_unsafe_control_paths_before_any_command(self):
        for path in (self.workspace / "control", self.repo / "control", self.user_home / ".codex/bridge", self.base):
            with self.subTest(path=path), self.assertRaises(DEPLOY.DeploymentError):
                DEPLOY.build_plan(argparse.Namespace(**{**vars(self.args), "bridge_home": str(path)}), CORE)
        with mock.patch.object(CORE, "is_reparse_or_link", side_effect=lambda path: path == self.bridge_home):
            with self.assertRaises(DEPLOY.DeploymentError):
                DEPLOY.build_plan(self.args, CORE)
        self.bridge_home.mkdir()
        config = self.bridge_home / "mcp-config.json"
        config.write_text("{}", encoding="utf-8")
        real_stat = Path.stat

        def linked_stat(path, *args, **kwargs):
            result = real_stat(path, *args, **kwargs)
            if path == config:
                values = list(result)
                values[3] = 2
                return os.stat_result(values)
            return result

        with mock.patch.object(DEPLOY.Path, "stat", linked_stat):
            with self.assertRaises(DEPLOY.DeploymentError):
                DEPLOY.build_plan(self.args, CORE)

    def test_configuration_preserves_session_and_scopes_verification(self):
        self.installed_files()
        plan = DEPLOY.build_plan(self.args, CORE)
        config, proxy = DEPLOY.configurations(plan, CORE)
        self.assertEqual(config["allowed_roots"], [{"path": str(self.workspace), "writable": False}])
        self.assertEqual(config["state_dir"], str(self.bridge_home / "state"))
        self.assertEqual(config["engine"], "codex:default")
        self.assertEqual(config["caller"], "codex")
        self.assertTrue(config["core_path"].endswith(str(Path(".codex/hooks/_lib/uguard_core.py"))))
        self.assertIn("--strict --doc-hygiene", config["verification_profiles"]["grounding"])
        full = config["verification_profiles"]["repo_full"]
        for text in ("GIT_CONFIG_COUNT=0", "GIT_CONFIG_GLOBAL=NUL", "GIT_CONFIG_NOSYSTEM=1", "unittest discover"):
            self.assertIn(text, full)
        self.assertEqual(proxy["mcpServers"]["cae_bridge"]["args"][-1], "serve")
        self.bridge_home.mkdir()
        (self.bridge_home / "bridge-config.json").write_text(json.dumps(config), encoding="utf-8")
        again, _ = DEPLOY.configurations(plan, CORE)
        self.assertEqual(again["session_id"], config["session_id"])

    def test_sync_failure_stops_before_npm_or_control_file_write(self):
        plan = DEPLOY.build_plan(self.args, CORE)
        with mock.patch.object(DEPLOY.subprocess, "run", side_effect=subprocess.CalledProcessError(2, "install")) as run:
            with self.assertRaises(subprocess.CalledProcessError):
                DEPLOY.deploy(plan, CORE)
        self.assertEqual(run.call_count, 1)
        self.assertFalse(self.bridge_home.exists())

    def test_restart_rechecks_identity_and_records_verified_service(self):
        self.installed_files()
        self.proxy_package()
        (self.bridge_home / "mcp-config.json").write_text('{"old": true}', encoding="utf-8")
        self.args.expected_proxy_pid, self.args.expected_proxy_start = 123, self.start
        plan = DEPLOY.build_plan(self.args, CORE)
        process = mock.Mock(pid=456)
        identity = {"pid": 456, "name": "node", "started_at": "2026-12-05T00:00:00Z", "addresses": ["127.0.0.1"]}
        with mock.patch.object(DEPLOY, "listeners", side_effect=[[self.listener], []]), \
                mock.patch.object(DEPLOY.subprocess, "run") as run, \
                mock.patch.object(DEPLOY.subprocess, "Popen", return_value=process) as popen, \
                mock.patch.object(DEPLOY, "wait_until_ready", return_value=identity):
            service = DEPLOY.deploy(plan, CORE)
        self.assertEqual(run.call_args_list[-1].args[0], ["taskkill.exe", "/PID", "123", "/T", "/F"])
        self.assertEqual(popen.call_args.kwargs["creationflags"], 0x08000000)
        self.assertIn("--host", service["command"])
        self.assertEqual(service["pid"], 456)
        self.assertEqual(json.loads((self.bridge_home / "service.json").read_text(encoding="utf-8"))["pid"], 456)
        backups = list(self.bridge_home.glob("mcp-config.json.*.bak"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_text(encoding="utf-8"), '{"old": true}')

    def test_changed_pid_is_never_killed(self):
        self.installed_files()
        self.proxy_package()
        self.args.expected_proxy_pid, self.args.expected_proxy_start = 123, self.start
        plan = DEPLOY.build_plan(self.args, CORE)
        with mock.patch.object(DEPLOY, "listeners", return_value=[{**self.listener, "pid": 999}]), \
                mock.patch.object(DEPLOY.subprocess, "run") as run, \
                mock.patch.object(DEPLOY.subprocess, "Popen") as popen:
            with self.assertRaises(DEPLOY.DeploymentError):
                DEPLOY.deploy(plan, CORE)
        self.assertFalse(any(call.args[0][0] == "taskkill.exe" for call in run.call_args_list))
        popen.assert_not_called()
        self.assertFalse((self.bridge_home / "bridge-config.json").exists())
        self.assertFalse((self.bridge_home / "mcp-config.json").exists())

    def test_partial_configuration_write_rolls_back_creation_and_previous_bytes(self):
        self.installed_files()
        self.proxy_package()
        plan = DEPLOY.build_plan(self.args, CORE)
        bridge = self.bridge_home / "bridge-config.json"
        proxy = self.bridge_home / "mcp-config.json"
        previous = b'{ "old_proxy": true }\r\n'
        proxy.write_bytes(previous)
        real = CORE.atomic_write_json

        def fail_after_second_write(path, value, **kwargs):
            real(path, value, **kwargs)
            if path == proxy:
                raise OSError("injected post-replace error")

        with mock.patch.object(DEPLOY.subprocess, "run"), mock.patch.object(DEPLOY.subprocess, "Popen") as popen, \
                mock.patch.object(CORE, "atomic_write_json", side_effect=fail_after_second_write):
            with self.assertRaisesRegex(OSError, "injected"):
                DEPLOY.deploy(plan, CORE)
        self.assertFalse(bridge.exists())
        self.assertEqual(proxy.read_bytes(), previous)
        popen.assert_not_called()
        state = json.loads((self.bridge_home / "service.json").read_text(encoding="utf-8"))
        self.assertEqual(state["status"], "failed")
        self.assertTrue(state["restored_backups"])

    def test_restore_failure_is_reported_and_recoverable_backup_survives(self):
        self.installed_files()
        self.proxy_package()
        proxy = self.bridge_home / "mcp-config.json"
        original = b'{"old": true}'
        proxy.write_bytes(original)
        plan = DEPLOY.build_plan(self.args, CORE)
        real = CORE.atomic_write_bytes

        def fail_restore(path, data, **kwargs):
            if path == proxy and data == original:
                raise PermissionError("restore unavailable")
            return real(path, data, **kwargs)

        with mock.patch.object(DEPLOY.subprocess, "run"), \
                mock.patch.object(DEPLOY.subprocess, "Popen", side_effect=OSError("start unavailable")), \
                mock.patch.object(CORE, "atomic_write_bytes", side_effect=fail_restore):
            with self.assertRaisesRegex(OSError, "start unavailable"):
                DEPLOY.deploy(plan, CORE)
        state = json.loads((self.bridge_home / "service.json").read_text(encoding="utf-8"))
        self.assertEqual(state["status"], "failed")
        self.assertFalse(state["restored_backups"])
        self.assertTrue(any("mcp-config.json" in item for item in state["recovery_errors"]))
        self.assertEqual(next(self.bridge_home.glob("mcp-config.json.*.bak")).read_bytes(), original)
        self.assertFalse((self.bridge_home / "bridge-config.json").exists())

    def test_npm_failure_prevents_control_files_and_restart(self):
        plan = DEPLOY.build_plan(self.args, CORE)
        with mock.patch.object(DEPLOY.subprocess, "run", side_effect=[None, subprocess.CalledProcessError(1, "npm")]), \
                mock.patch.object(DEPLOY.subprocess, "Popen") as popen:
            with self.assertRaises(subprocess.CalledProcessError):
                DEPLOY.deploy(plan, CORE)
        self.assertFalse((self.bridge_home / "mcp-config.json").exists())
        popen.assert_not_called()

    def test_health_failure_records_partial_deployment(self):
        self.installed_files()
        self.proxy_package()
        plan = DEPLOY.build_plan(self.args, CORE)
        process = mock.Mock(pid=456)
        process.poll.side_effect = [None, -9]
        process.wait.side_effect = subprocess.TimeoutExpired("node", 5)
        with mock.patch.object(DEPLOY.subprocess, "run") as run, \
                mock.patch.object(DEPLOY.subprocess, "Popen", return_value=process), \
                mock.patch.object(DEPLOY, "wait_until_ready", side_effect=DEPLOY.DeploymentError("health timeout")):
            with self.assertRaises(DEPLOY.DeploymentError):
                DEPLOY.deploy(plan, CORE)
        record = json.loads((self.bridge_home / "service.json").read_text(encoding="utf-8"))
        self.assertEqual(record["status"], "failed")
        self.assertEqual(record["pid"], 456)
        self.assertEqual(record["error"], "health timeout")
        self.assertTrue(record["cleanup_attempted"])
        self.assertEqual(record["exit_code"], -9)
        if os.name == "nt":
            self.assertEqual(run.call_args_list[-1].args[0], ["taskkill.exe", "/PID", "456", "/T", "/F"])
        else:
            process.terminate.assert_called_once()
        process.kill.assert_called_once()
        self.assertNotIn("verified_at", record)

    def test_start_failure_replaces_stale_ready_state(self):
        self.installed_files()
        self.proxy_package()
        self.args.expected_proxy_pid, self.args.expected_proxy_start = 123, self.start
        plan = DEPLOY.build_plan(self.args, CORE)
        service_path = self.bridge_home / "service.json"
        real_open = Path.open
        for failure_stage in ("log_open", "process_start"):
            with self.subTest(failure_stage=failure_stage):
                service_path.write_text(json.dumps({
                    "status": "ready", "pid": 123, "verified_at": self.start,
                    "started_at": self.start, "stop_command": ["old command"],
                }), encoding="utf-8")

                def open_log(path, *args, **kwargs):
                    if failure_stage == "log_open" and path.suffix == ".log" and args == ("xb",):
                        raise PermissionError("log open denied")
                    return real_open(path, *args, **kwargs)

                with mock.patch.object(DEPLOY, "listeners", side_effect=[[self.listener], []]), \
                        mock.patch.object(DEPLOY.subprocess, "run") as run, \
                        mock.patch.object(DEPLOY.Path, "open", open_log), \
                        mock.patch.object(DEPLOY.subprocess, "Popen", side_effect=OSError("spawn denied")) as popen:
                    with self.assertRaises(OSError):
                        DEPLOY.deploy(plan, CORE)
                self.assertEqual(run.call_args_list[-1].args[0], ["taskkill.exe", "/PID", "123", "/T", "/F"])
                if failure_stage == "log_open":
                    popen.assert_not_called()
                else:
                    popen.assert_called_once()
                record = json.loads(service_path.read_text(encoding="utf-8"))
                self.assertEqual(record["status"], "failed")
                self.assertIsNone(record["pid"])
                self.assertIsNone(record["exit_code"])
                self.assertIn("denied", record["error"])
                self.assertNotIn("verified_at", record)
                self.assertNotIn("started_at", record)
                self.assertNotIn("stop_command", record)

    def test_ready_requires_process_ownership_loopback_and_health(self):
        plan = DEPLOY.build_plan(self.args, CORE)
        process = mock.Mock(pid=456)
        process.poll.return_value = None
        identity = {"pid": 456, "name": "node", "started_at": self.start, "addresses": ["127.0.0.1"]}
        opener = mock.Mock()
        opener.open.return_value.__enter__ = mock.Mock(return_value=argparse.Namespace(status=200))
        opener.open.return_value.__exit__ = mock.Mock(return_value=False)
        with mock.patch.object(DEPLOY, "listeners", return_value=[identity]), \
                mock.patch.object(DEPLOY.urllib.request, "build_opener", return_value=opener):
            self.assertEqual(DEPLOY.wait_until_ready(process, plan), identity)
        for changed in ({**identity, "pid": 999}, {**identity, "addresses": ["0.0.0.0"]}):
            with mock.patch.object(DEPLOY, "listeners", return_value=[changed]), \
                    self.assertRaises(DEPLOY.DeploymentError):
                DEPLOY.wait_until_ready(process, plan)

    def test_final_ready_write_failure_cleans_up_proxy_and_no_redirects(self):
        self.assertIsNone(DEPLOY._NoRedirectHandler().redirect_request(None, None, 302, "Found", {}, "http://example.com"))
        self.installed_files()
        self.proxy_package()
        plan = DEPLOY.build_plan(self.args, CORE)
        process = mock.Mock(pid=789)
        process.poll.side_effect = [None, 0]
        identity = {"pid": 789, "name": "node", "started_at": self.start, "addresses": ["127.0.0.1"]}
        real_write_json = CORE.atomic_write_json
        calls = {"n": 0}

        def _fail_final_ready_write(path, data, **kw):
            if path.name == "service.json" and data.get("status") == "ready":
                calls["n"] += 1
                raise OSError("disk full")
            return real_write_json(path, data, **kw)

        with mock.patch.object(DEPLOY.subprocess, "run") as run, \
                mock.patch.object(DEPLOY.subprocess, "Popen", return_value=process), \
                mock.patch.object(DEPLOY, "wait_until_ready", return_value=identity), \
                mock.patch.object(CORE, "atomic_write_json", side_effect=_fail_final_ready_write):
            with self.assertRaises(OSError):
                DEPLOY.deploy(plan, CORE)
        self.assertEqual(calls["n"], 1)
        if os.name == "nt":
            self.assertEqual(run.call_args_list[-1].args[0], ["taskkill.exe", "/PID", "789", "/T", "/F"])
        else:
            process.terminate.assert_called_once()
        record = json.loads((self.bridge_home / "service.json").read_text(encoding="utf-8"))
        self.assertEqual(record["status"], "failed")
        self.assertTrue(record["cleanup_attempted"])
        self.assertNotIn("verified_at", record)

    def test_checked_path_accepts_windows_short_name_alias_and_returns_canonical(self):
        long_dir = self.base / "runneradmin_long_segment"
        long_dir.mkdir()
        target_bridge = long_dir / "bridge"
        short_alias = self.base / "RUNNER~1" / "bridge"
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes

            get_short = ctypes.windll.kernel32.GetShortPathNameW
            get_short.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD]
            get_short.restype = wintypes.DWORD
            needed = get_short(str(long_dir), None, 0)
            if needed > 0:
                buf = ctypes.create_unicode_buffer(needed + 1)
                if 0 < get_short(str(long_dir), buf, needed + 1) <= needed:
                    real_short = Path(buf.value) / "bridge"
                    self.assertEqual(DEPLOY.checked_path(str(real_short), CORE), target_bridge)
        with mock.patch.object(DEPLOY, "IS_WINDOWS", True), \
                mock.patch.object(CORE, "is_reparse_or_link", return_value=False), \
                mock.patch.object(CORE, "_expand_windows_short_path", return_value=str(target_bridge)), \
                mock.patch.object(DEPLOY.Path, "resolve", return_value=target_bridge):
            self.assertEqual(DEPLOY.checked_path(str(short_alias), CORE), target_bridge)

    def test_v401_config_backup_restored_on_write_failure(self):
        self.installed_files()
        self.proxy_package()
        self.bridge_home.mkdir(parents=True, exist_ok=True)
        orig_bridge = {"session_id": "keep-session-001", "sentinel": "orig-bridge"}
        orig_mcp = {"mcpServers": {"sentinel": "orig-mcp"}}
        (self.bridge_home / "bridge-config.json").write_text(json.dumps(orig_bridge), encoding="utf-8")
        (self.bridge_home / "mcp-config.json").write_text(json.dumps(orig_mcp), encoding="utf-8")
        plan = DEPLOY.build_plan(self.args, CORE)
        real_write_json = CORE.atomic_write_json

        def _fail_mcp_write(path, data, **kw):
            if path.name == "mcp-config.json":
                raise OSError("simulated mcp-config write failure")
            return real_write_json(path, data, **kw)

        with mock.patch.object(DEPLOY.subprocess, "run"), \
                mock.patch.object(CORE, "atomic_write_json", side_effect=_fail_mcp_write):
            with self.assertRaises(OSError):
                DEPLOY.deploy(plan, CORE)
        self.assertEqual(json.loads((self.bridge_home / "bridge-config.json").read_text(encoding="utf-8"))["sentinel"], "orig-bridge")
        self.assertEqual(json.loads((self.bridge_home / "mcp-config.json").read_text(encoding="utf-8"))["mcpServers"]["sentinel"], "orig-mcp")


if __name__ == "__main__":
    unittest.main()
