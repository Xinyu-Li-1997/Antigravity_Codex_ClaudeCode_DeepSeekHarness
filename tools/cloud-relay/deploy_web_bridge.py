#!/usr/bin/env python3
# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""User-run Windows deployment of the local Gemini MCP bridge."""

from __future__ import annotations

import argparse
import contextlib
from datetime import datetime, timezone
import importlib.util
import json
import os
from pathlib import Path, PureWindowsPath
import shutil
import stat
import subprocess
import sys
import time
import urllib.request
import uuid


REPO_ROOT = Path(__file__).resolve().parents[2]
PROXY_PACKAGE = "@srbhptl39/mcp-superassistant-proxy"
PROXY_VERSION = "0.1.9"
IS_WINDOWS = os.name == "nt"


class DeploymentError(ValueError):
    """An unsafe deployment request or an unmet deployment precondition."""


def _is_unsafe_reparse_stat(info: os.stat_result) -> bool:
    if stat.S_ISLNK(info.st_mode):
        return True
    if not (getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)):
        return False
    tag = getattr(info, "st_reparse_tag", None)
    if not isinstance(tag, int) or isinstance(tag, bool) or tag == 0:
        return True
    if tag in (0x80000013, 0x80000017) or (0x9000001A <= tag <= 0x9000F01A and (tag & 0xFFFF0FFF) == 0x9000001A):
        return False
    return True


def _strip_win_drive_prefix(raw: str) -> str:
    if IS_WINDOWS and raw.startswith("\\\\?\\") and len(raw) >= 6 and raw[5] == ":":
        return raw[4:]
    return raw


def load_core():
    path = REPO_ROOT / "template/user-guard/hooks/_lib/uguard_core.py"
    for item in (*reversed(path.parents), path):
        info = item.lstat()
        if _is_unsafe_reparse_stat(info):
            raise DeploymentError(f"linked safety core path: {item}")
    spec = importlib.util.spec_from_file_location("web_deploy_uguard_core", path)
    if spec is None or spec.loader is None:
        raise DeploymentError("cannot load the repository safety core")
    core = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(core)
    return core


def checked_path(value, core, *, directory=False, file=False):
    raw_text = str(value)
    path = Path(value).expanduser()
    if not path.is_absolute() or ".." in path.parts:
        raise DeploymentError("paths must be absolute and cannot contain parent traversal")
    if IS_WINDOWS and (raw_text.startswith(("\\\\", "//")) or str(path).startswith("\\\\") or ":" in str(path)[2:]):
        raise DeploymentError("network paths and alternate data streams are not accepted")
    for item in (*reversed(path.parents), path):
        if core.is_reparse_or_link(item):
            raise DeploymentError(f"linked or unsafe reparse path: {item}")
    resolved_raw = path.resolve()
    for item in (*reversed(resolved_raw.parents), resolved_raw):
        if core.is_reparse_or_link(item):
            raise DeploymentError(f"linked or unsafe reparse path: {item}")
    resolved = Path(_strip_win_drive_prefix(str(resolved_raw)))
    if IS_WINDOWS and hasattr(core, "_expand_windows_short_path"):
        expected = Path(_strip_win_drive_prefix(core._expand_windows_short_path(str(path))))
    else:
        expected = path
    if resolved != expected:
        raise DeploymentError(f"path must use its canonical spelling: {path}")
    if directory and not resolved.is_dir():
        raise DeploymentError(f"directory does not exist: {resolved}")
    if file and (not resolved.is_file() or resolved.stat().st_nlink != 1):
        raise DeploymentError(f"independent regular file required: {resolved}")
    return resolved


def overlaps(left, right):
    return left.is_relative_to(right) or right.is_relative_to(left)


def utc_time(value):
    if not isinstance(value, str):
        raise DeploymentError("process start must be an ISO 8601 timestamp with an offset")
    try:
        instant = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (TypeError, ValueError) as exc:
        raise DeploymentError("process start must be an ISO 8601 timestamp with an offset") from exc
    if instant.tzinfo is None:
        raise DeploymentError("process start timestamp requires a timezone offset")
    return instant.astimezone(timezone.utc)


def powershell_json(script):
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
        check=True, capture_output=True, encoding="utf-8", errors="strict",
    )
    return json.loads(result.stdout)


def listeners():
    return powershell_json(
        "$ErrorActionPreference = 'Stop'; "
        "[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false); "
        "$connections = @(Get-NetTCPConnection -State Listen -ErrorAction Stop | "
        "Where-Object { $_.LocalPort -eq 3006 }); "
        "$rows = @(foreach ($procId in ($connections.OwningProcess | Sort-Object -Unique)) { "
        "$process = Get-Process -Id $procId -ErrorAction Stop; "
        "[PSCustomObject]@{ pid = $process.Id; name = $process.ProcessName; "
        "started_at = $process.StartTime.ToUniversalTime().ToString('o'); "
        "addresses = @($connections | Where-Object { $_.OwningProcess -eq $procId } | "
        "Select-Object -ExpandProperty LocalAddress) } }); "
        "ConvertTo-Json -InputObject $rows -Depth 4 -Compress"
    )


def check_old_listener(rows, expected_pid, expected_start):
    if not isinstance(rows, list):
        raise DeploymentError("invalid listener query response")
    if not rows:
        return None
    if len(rows) != 1 or expected_pid is None or expected_start is None:
        raise DeploymentError("port 3006 requires one explicitly identified existing node process")
    row = rows[0]
    if (row.get("pid") != expected_pid or str(row.get("name", "")).lower() != "node"
            or utc_time(row.get("started_at")) != utc_time(expected_start)):
        raise DeploymentError("port 3006 process identity differs from the approved PID/start time")
    return row


def wsl_path(path):
    parsed = PureWindowsPath(str(path))
    if len(parsed.drive) != 2 or parsed.drive[1] != ":":
        raise DeploymentError("WSL synchronization requires a local Windows drive path")
    return "/mnt/" + parsed.drive[0].lower() + "/" + "/".join(parsed.parts[1:])


def build_plan(args, core):
    bridge_home = checked_path(args.bridge_home, core)
    if bridge_home.exists() and not bridge_home.is_dir():
        raise DeploymentError("bridge-home must be a directory")
    workspace = checked_path(args.workspace, core, directory=True)
    repo = checked_path(REPO_ROOT, core, directory=True)
    if workspace == Path(workspace.anchor) or bridge_home == Path(bridge_home.anchor):
        raise DeploymentError("filesystem roots cannot be deployment or workspace roots")
    if overlaps(bridge_home, workspace) or overlaps(bridge_home, repo):
        raise DeploymentError("bridge control files must be outside the workspace and source repository")
    raw_home = Path.home()
    home_variants = {raw_home}
    with contextlib.suppress(DeploymentError, OSError):
        home_variants.add(checked_path(raw_home, core, directory=True))
    with contextlib.suppress(OSError):
        home_variants.add(raw_home.resolve())
    for user_home in home_variants:
        if bridge_home == user_home or user_home.is_relative_to(bridge_home):
            raise DeploymentError("bridge-home cannot contain the user home directory")
        for client_home in (user_home / name for name in (".codex", ".claude", ".gemini", ".dsh")):
            if overlaps(bridge_home, client_home):
                raise DeploymentError("bridge-home cannot overlap a client configuration directory")
    for name in ("bridge-config.json", "mcp-config.json", "service.json", "package.json", "package-lock.json"):
        candidate = checked_path(bridge_home / name, core)
        if candidate.exists():
            checked_path(candidate, core, file=True)
    for name in ("state", "logs", "node_modules"):
        candidate = checked_path(bridge_home / name, core)
        if candidate.exists() and not candidate.is_dir():
            raise DeploymentError(f"directory required: {candidate}")
    checked_path(bridge_home / "node_modules" / PROXY_PACKAGE, core)
    if (args.expected_proxy_pid is None) != (args.expected_proxy_start is None):
        raise DeploymentError("expected PID and process start must be supplied together")
    if args.expected_proxy_pid is not None and args.expected_proxy_pid <= 0:
        raise DeploymentError("expected PID must be positive")
    if args.expected_proxy_start is not None:
        utc_time(args.expected_proxy_start)
    check_old_listener(listeners(), args.expected_proxy_pid, args.expected_proxy_start)
    node = shutil.which("node.exe")
    npm = shutil.which("npm.cmd")
    if not node or not npm:
        raise DeploymentError("installed node.exe and npm.cmd are required")
    npm_cli = checked_path(Path(npm).parent / "node_modules/npm/bin/npm-cli.js", core, file=True)
    commands = [[sys.executable, "-B", "-X", "utf8", str(repo / "install.py"),
                 "--app", "all", "--yes", "--skip-test"]]
    if args.wsl_distribution:
        for client in ("codex", "claude", "antigravity"):
            commands.append(["wsl.exe", "--distribution", args.wsl_distribution,
                             "--cd", wsl_path(repo), "--", "python3", "-B", "-X", "utf8",
                             "install.py", "--app", client, "--yes", "--skip-test"])
    npm_command = [node, str(npm_cli), "install", "--prefix", str(bridge_home),
                   "--save-exact", "--ignore-scripts", "--no-audit", "--no-fund",
                   f"{PROXY_PACKAGE}@{PROXY_VERSION}"]
    return {"bridge_home": str(bridge_home), "workspace": str(workspace),
            "writable_workspace": args.writable_workspace, "sync_commands": commands,
            "npm_command": npm_command, "node": node,
            "expected_proxy_pid": args.expected_proxy_pid, "expected_proxy_start": args.expected_proxy_start,
            "control_files": [str(bridge_home / name) for name in
                              ("bridge-config.json", "mcp-config.json", "service.json")],
            "endpoint": "http://127.0.0.1:3006/sse", "health_url": "http://127.0.0.1:3006/health"}


def configurations(plan, core):
    bridge_home = Path(plan["bridge_home"])
    config_path = checked_path(bridge_home / "bridge-config.json", core)
    previous = {}
    if config_path.exists():
        checked_path(config_path, core, file=True)
        previous = json.loads(config_path.read_text(encoding="utf-8"))
        if not isinstance(previous, dict):
            raise DeploymentError("existing bridge configuration must be an object")
    session_id = previous.get("session_id") or "gemini-web-" + uuid.uuid4().hex
    if not isinstance(session_id, str) or not session_id.strip() or session_id == "unknown_session":
        raise DeploymentError("existing bridge session ID is invalid")
    codex_home = checked_path(Path.home() / ".codex", core, directory=True)
    harness = checked_path(codex_home / "skills/cae-harness/scripts/cae_harness.py", core, file=True)
    safety_core = checked_path(codex_home / "hooks/_lib/uguard_core.py", core, file=True)
    python = sys.executable
    grounding = subprocess.list2cmdline([python, "-B", "-X", "utf8", str(harness), "check-grounding",
                                        "--target", ".", "--strict", "--doc-hygiene"])
    regression = subprocess.list2cmdline([python, "-B", "-X", "utf8", "-m", "unittest",
                                         "discover", "-s", "tests", "-p", "test_*.py"])
    config = {"harness_path": str(harness), "core_path": str(safety_core),
              "state_dir": str(bridge_home / "state"), "caller": "codex", "session_id": session_id,
              "engine": "codex:default", "allowed_roots": [
                  {"path": plan["workspace"], "writable": plan["writable_workspace"]}],
              "verification_profiles": {"grounding": grounding, "repo_full":
                  'set "GIT_CONFIG_COUNT=0" && set "GIT_CONFIG_GLOBAL=NUL" && '
                  'set "GIT_CONFIG_NOSYSTEM=1" && ' + regression}}
    proxy = {"mcpServers": {"cae_bridge": {"command": python,
             "args": ["-B", "-X", "utf8", str(REPO_ROOT / "tools/cloud-relay/cae_web_bridge.py"),
                      "--config", str(config_path), "serve"]}}}
    return config, proxy


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def wait_until_ready(process, plan, timeout=30):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirectHandler())
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise DeploymentError("new proxy exited before becoming ready; inspect its logs")
        rows = listeners()
        if rows:
            if len(rows) != 1 or rows[0].get("pid") != process.pid:
                raise DeploymentError("port 3006 belongs to a different process after startup")
            row = rows[0]
            if row.get("name", "").lower() != "node" or set(row.get("addresses", [])) != {"127.0.0.1"}:
                raise DeploymentError("new proxy must exclusively listen on 127.0.0.1:3006")
            try:
                with opener.open(plan["health_url"], timeout=1) as response:
                    if response.status == 200:
                        return row
            except OSError:
                pass
        time.sleep(0.25)
    raise DeploymentError("new proxy did not become healthy before timeout")


def deploy(plan, core):
    for command in plan["sync_commands"]:
        print(subprocess.list2cmdline(command), flush=True)
        subprocess.run(command, cwd=REPO_ROOT, check=True)
    bridge_home = checked_path(plan["bridge_home"], core)
    bridge_home.mkdir(parents=True, exist_ok=True)
    with core.advisory_file_lock(checked_path(bridge_home / "deploy.lock", core)):
        return _replace_proxy(plan, core, bridge_home)


def _replace_proxy(plan, core, bridge_home):
    subprocess.run(plan["npm_command"], cwd=bridge_home, check=True)
    proxy_dir = bridge_home / "node_modules" / PROXY_PACKAGE
    package_file = checked_path(proxy_dir / "package.json", core, file=True)
    package = json.loads(package_file.read_text(encoding="utf-8"))
    if package.get("name") != PROXY_PACKAGE or package.get("version") != PROXY_VERSION:
        raise DeploymentError("installed proxy package identity does not match the pinned dependency")
    proxy_entry = checked_path(proxy_dir / "dist/index.js", core, file=True)
    config, proxy = configurations(plan, core)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex[:8]
    logs = bridge_home / "logs"
    stdout_path = logs / f"proxy-{stamp}.stdout.log"
    stderr_path = logs / f"proxy-{stamp}.stderr.log"
    command = [plan["node"], str(proxy_entry), "--config", str(bridge_home / "mcp-config.json"),
               "--outputTransport", "sse", "--host", "127.0.0.1", "--port", "3006",
               "--healthEndpoint", "/health"]
    service = {"status": "starting", "pid": None, "command": command, "cwd": str(bridge_home),
               "endpoint": plan["endpoint"], "health_url": plan["health_url"],
               "stdout_log": str(stdout_path), "stderr_log": str(stderr_path),
               "proxy_package": PROXY_PACKAGE, "proxy_version": PROXY_VERSION,
               "session_id": config["session_id"]}
    process = None
    touched = []
    stage = "prepare_configuration"
    old_stopped = False
    try:
        changes = []
        for name, value in (("bridge-config.json", config), ("mcp-config.json", proxy)):
            path = checked_path(bridge_home / name, core)
            original = None
            if path.exists():
                original = checked_path(path, core, file=True).read_bytes()
                core.atomic_write_bytes(bridge_home / f"{name}.{stamp}.bak", original, reject_hardlink=True)
            changes.append((path, original, value))
        stage = "check_old_listener"
        old = check_old_listener(listeners(), plan["expected_proxy_pid"], plan["expected_proxy_start"])
        if old is not None:
            stage = "stop_old_listener"
            subprocess.run(["taskkill.exe", "/PID", str(old["pid"]), "/T", "/F"], check=True)
            old_stopped = True
        if listeners():
            raise DeploymentError("port 3006 is still occupied after stopping the identified old service")
        stage = "replace_configuration"
        for path, original, value in changes:
            current = checked_path(path, core, file=True).read_bytes() if path.exists() else None
            if current != original:
                raise DeploymentError(f"configuration changed during deployment: {path.name}")
            touched.append((path, original, value))
            core.atomic_write_json(path, value, reject_hardlink=True)
        stage = "start_proxy"
        core.atomic_write_json(bridge_home / "service.json", service, reject_hardlink=True)
        checked_path(logs, core)
        logs.mkdir(exist_ok=True)
        with stdout_path.open("xb") as stdout, stderr_path.open("xb") as stderr:
            process = subprocess.Popen(command, cwd=bridge_home, stdin=subprocess.DEVNULL,
                                       stdout=stdout, stderr=stderr,
                                       creationflags=0x08000000)  # CREATE_NO_WINDOW
        service["pid"] = process.pid
        core.atomic_write_json(bridge_home / "service.json", service, reject_hardlink=True)
        stage = "verify_proxy"
        identity = wait_until_ready(process, plan)
        service.update(identity)
        service.update(status="ready", verified_at=datetime.now(timezone.utc).isoformat(),
                       stop_command=["taskkill.exe", "/PID", str(identity["pid"]), "/T", "/F"])
        core.atomic_write_json(bridge_home / "service.json", service, reject_hardlink=True)
    except (DeploymentError, OSError, ValueError, subprocess.SubprocessError) as exc:
        cleanup_attempted = False
        if process is not None and process.poll() is None:
            cleanup_attempted = True
            try:
                if os.name == "nt":
                    subprocess.run(["taskkill.exe", "/PID", str(process.pid), "/T", "/F"], check=False)
                else:
                    process.terminate()
                try:
                    process.wait(timeout=5)
                except (OSError, subprocess.SubprocessError):
                    with contextlib.suppress(OSError):
                        process.kill()
                    with contextlib.suppress(OSError, subprocess.SubprocessError):
                        process.wait(timeout=2)
            except (OSError, subprocess.SubprocessError):
                pass
        recovery_errors = []
        for path, original, value in reversed(touched):
            try:
                current = checked_path(path, core, file=True).read_bytes() if path.exists() else None
                if current == original:
                    continue
                if current is not None and json.loads(current.decode("utf-8")) != value:
                    raise DeploymentError("configuration was edited after replacement")
                if original is None:
                    path.unlink(missing_ok=True)
                else:
                    core.atomic_write_bytes(path, original, reject_hardlink=True)
            except (OSError, ValueError) as recovery_error:
                recovery_errors.append(f"{path.name}: {recovery_error}")
        service.update(status="failed", error=str(exc),
                       pid=process.pid if process is not None else None,
                       exit_code=process.poll() if process is not None else None,
                       cleanup_attempted=cleanup_attempted,
                       failure_stage=stage, old_service_stopped=old_stopped,
                       restored_backups=not recovery_errors, recovery_errors=recovery_errors)
        service.pop("verified_at", None)
        service.pop("stop_command", None)
        try:
            core.atomic_write_json(bridge_home / "service.json", service, reject_hardlink=True)
        except (OSError, ValueError) as record_error:
            raise DeploymentError(f"{exc}; could not record failed service state: {record_error}; "
                                  f"configuration recovery errors: {recovery_errors}") from exc
        raise
    return service


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--bridge-home", required=True)
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--wsl-distribution")
    parser.add_argument("--writable-workspace", action="store_true")
    parser.add_argument("--expected-proxy-pid", type=int)
    parser.add_argument("--expected-proxy-start")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    try:
        if not IS_WINDOWS:
            raise DeploymentError("run this deployment entry point in a normal Windows terminal")
        core = load_core()
        plan = build_plan(args, core)
        result = {"dry_run": True, "plan": plan} if args.dry_run else {"ok": True, "service": deploy(plan, core)}
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (DeploymentError, OSError, ValueError, subprocess.SubprocessError) as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
