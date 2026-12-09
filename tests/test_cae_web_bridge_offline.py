# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""Offline entry-point tests for the MCP bridge using a deterministic harness stub."""

from __future__ import annotations

import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "cloud-relay" / "cae_web_bridge.py"
CORE = ROOT / "template" / "user-guard" / "hooks" / "_lib" / "uguard_core.py"
SPEC = importlib.util.spec_from_file_location("cae_web_bridge_tested", SCRIPT)
BRIDGE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BRIDGE)


HARNESS_STUB = r'''
import hashlib
import json
from pathlib import Path
import sys
import time

args = sys.argv[1:]
def arg(flag):
    for item in args:
        if item.startswith(flag + "="):
            return item[len(flag) + 1:]
    return args[args.index(flag) + 1]
def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")
plan_dir = Path(arg("--plan-dir"))
if args[0] == "plan":
    if "--approve-ticket" in args:
        path = plan_dir / (arg("--approve-ticket") + ".json")
        ticket = json.loads(path.read_text(encoding="utf-8"))
        marker = plan_dir / "refreshed-once.txt"
        subtask = ticket["streams"][0]["subtask"]
        if subtask.startswith("refresh-") and not marker.exists():
            marker.write_text("refreshed")
            ticket["streams"][0]["model"] = "refreshed-model"
            ticket["streams"][0]["tier"] = "max"
            if subtask == "refresh-unsafe":
                ticket["streams"][0]["files"] = ["outside.txt"]
            ticket["plan_hash"] = hashlib.sha256(json.dumps(ticket["streams"]).encode()).hexdigest()
            ticket["chat_brief"] = "Review the refreshed model and effort."
            ticket["status"] = "PENDING"
            write(path, ticket)
            print(json.dumps({"status": "ticket_changed", "error": "review the refreshed plan"}))
            raise SystemExit(2)
        if subtask.startswith("approve-") and not marker.exists():
            marker.write_text("refreshed")
            stream = ticket["streams"][0]
            stream["execution_profile"]["model_catalog"].update(age_seconds=25, fetched_at="new-observation")
            stream["quota_summary"] = "within_quota weekly_window:62% resets_at=101"
            if subtask == "approve-model-drift":
                stream["model"] = "different-model"
            if subtask == "approve-scope-drift":
                stream["write_scope"] = ["different.txt"]
            if subtask == "approve-availability-drift":
                stream["currently_available"] = False
            if subtask == "approve-quota-exhausted":
                stream["quota_summary"] = "exhausted weekly_window:62% resets_at=101"
            ticket["plan_hash"] = hashlib.sha256(json.dumps(ticket["streams"]).encode()).hexdigest()
        ticket["status"] = "APPROVED"
        write(path, ticket)
    else:
        streams = json.loads(Path(arg("--spec-file")).read_text(encoding="utf-8"))
        request_task = streams[0]["subtask"]
        if request_task.startswith("shard-"):
            streams = json.loads((Path(streams[0]["target"]) / "derived.json").read_text(encoding="utf-8"))
        for stream in streams:
            stream["requested_engine"] = stream["engine"]
            stream["tier"] = "high"
            stream.setdefault("timeout", 30)
            stream["execution_profile"] = {"model_catalog": {"age_seconds": 62, "fetched_at": "old-observation"}}
            stream["quota_summary"] = "within_quota weekly_window:61% resets_at=100"
            stream["currently_available"] = True
        ticket_id = hashlib.sha256(arg("--spec-file").encode()).hexdigest()[:24]
        ticket = {"ticket_id": ticket_id, "session_id": arg("--session-id"), "status": "PENDING",
                  "streams": streams, "user_prompt": arg("--user-prompt"),
                  "is_heavy": request_task not in {"light", "shard-light"},
                  "expires_at": time.time() + 3600, "chat_brief": "Inspect this offline plan.",
                  "plan_hash": hashlib.sha256(json.dumps(streams).encode()).hexdigest()}
        write(plan_dir / (ticket_id + ".json"), ticket)
    print(json.dumps(ticket))
elif args[0] == "batch":
    plan_dir.mkdir(parents=True, exist_ok=True)
    if "--ticket" in args:
        ticket = json.loads((plan_dir / (arg("--ticket") + ".json")).read_text(encoding="utf-8"))
        assert ticket["status"] == "APPROVED"
    else:
        assert "--require-light" in args
        ticket = {"ticket_id": None, "session_id": arg("--session-id"),
                  "streams": json.loads(Path(arg("--spec-file")).read_text(encoding="utf-8"))}
        if (Path(ticket["streams"][0]["target"]) / "became-heavy.flag").exists():
            blocked = {"status": "blocked", "requires_ticket": True, "error": "task is no longer light"}
            write(Path(arg("--output")), blocked)
            print(json.dumps(blocked))
            raise SystemExit(2)
    counter = plan_dir / "execution-count.txt"
    count = int(counter.read_text()) if counter.exists() else 0
    counter.write_text(str(count + 1))
    rid = "offline-run-" + (ticket["ticket_id"] or "light")
    live = {"run_id": rid, "ticket_id": ticket["ticket_id"], "session_id": ticket["session_id"], "status": "running"}
    write(plan_dir / "live" / (rid + ".json"), live)
    time.sleep(0.3)
    status = "failed" if ticket["streams"][0]["subtask"] == "fail" else "ok"
    receipt = {"status": status, "run_id": rid, "delivery_outcome": status,
               "succeeded_count": int(status == "ok"), "failed_count": int(status != "ok")}
    if len(ticket["streams"]) > 1:
        receipt.update(ticket_id=ticket.get("ticket_id"), ticket_plan_hash=ticket.get("plan_hash"),
                       succeeded_count=len(ticket["streams"]), streams=[
                           {"stream_id": s["stream_id"], "planned_files": s["files"],
                            "file_line_ranges": s.get("file_line_ranges", {}), "kind": s["kind"],
                            "target": s["target"], "engine": s["engine"], "status": "ok", "succeeded": True,
                            "invocation": {"readonly": True, "isolation": s["isolation"]}}
                           for s in ticket["streams"]])
        if (Path(ticket["streams"][0]["target"]) / "partial.flag").exists():
            receipt["streams"].pop()
    write(Path(arg("--output")), receipt)
    live["status"] = status
    write(plan_dir / "live" / (rid + ".json"), live)
    print(json.dumps(receipt))
elif args[0] == "status":
    print((plan_dir / "live" / (arg("--run-id") + ".json")).read_text())
elif args[0] == "trace":
    print(json.dumps({"run_id": arg("--run-id"), "offset": int(arg("--offset")), "events": [], "eof": True}))
else:
    raise SystemExit(2)
'''


class WebBridgeTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="cae-web-bridge-")
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name).resolve()
        self.project = self.base / "project"
        self.project.mkdir()
        (self.project / "source.py").write_text("alpha\nbeta\ngamma\n", encoding="utf-8")
        self.stub = self.base / "harness.py"
        self.stub.write_text(HARNESS_STUB, encoding="utf-8")
        self.core_copy = self.base / "uguard_core.py"
        self.core_copy.write_bytes(CORE.read_bytes())
        self.config_path = self.base / "bridge.json"
        self.config = {"harness_path": str(self.stub), "core_path": str(self.core_copy),
                       "state_dir": str(self.base / "state"), "caller": "codex",
                       "session_id": "offline-web-session", "engine": "codex:default",
                       "allowed_roots": [{"path": str(self.project), "writable": True}],
                       "verification_profiles": {"unit": "python -B -m unittest"}}
        self.write_config()
        self.bridge = BRIDGE.Bridge(self.config_path)

    def write_config(self):
        self.config_path.write_text(json.dumps(self.config), encoding="utf-8")

    def plan(self, request_id="request-1", **kwargs):
        arguments = {"request_id": request_id, "target": str(self.project),
                     "task": "review the source", "files": ["source.py"]}
        arguments.update(kwargs)
        return self.bridge.plan_task(**arguments)

    def approved(self, request_id="request-1", **kwargs):
        plan = self.plan(request_id, **kwargs)
        return self.bridge.approve(request_id, plan["plan_hash"])

    def wait_done(self, request_id="request-1"):
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            result = self.bridge.task_status(request_id)
            if result["phase"] in {"completed", "failed"}:
                return result
            time.sleep(0.1)
        self.fail(f"worker did not finish: {result}")

    def derived_review(self, task):
        # Use the shipping planner's actual shard IDs, headings and overlapping ranges.
        scripts = ROOT / "template/user-guard/skills/cae-harness/scripts"
        with mock.patch.object(sys, "path", [str(scripts), *sys.path]):
            from _harness import dispatch
        from types import SimpleNamespace
        lines = []
        for i in range(16):
            lines.append(f"def solver_block_{i}(u):\n")
            lines.extend(["    u = u + 1.0 # padding line for realistic token weight\n"] * 199)
        (self.project / "source.py").write_text("".join(lines), encoding="utf-8")
        original = dict(stream_id="S1", channel="cae_harness_headless", kind="review", target=str(self.project),
                        files=["source.py"], subtask=task, engine="codex:default", agent_type="readonly-collaborator",
                        write_scope=[], verify_cmd="", isolation="full")
        shards = dispatch._expand_auto_micro_shards_for_plan(
            SimpleNamespace(caller="codex", target=str(self.project)), [original],
            {"codex": {"available": True, "models": [{"context_window": 120000}]}})
        self.assertGreater(len(shards), 1)
        (self.project / "derived.json").write_text(json.dumps(shards), encoding="utf-8")
        return shards

    def test_readonly_shards_bind_request_cover_all_lines_and_collect_receipts(self):
        for task in ("shard-heavy", "shard-light", "shard-incomplete"):
            with self.subTest(task=task):
                shards = self.derived_review(task)
                plan = self.plan(task, task=task)
                if task != "shard-light":
                    self.assertEqual(self.bridge.approve(task, plan["plan_hash"])["phase"], "approved")
                else:
                    self.assertEqual(plan["phase"], "ready")
                if task == "shard-incomplete":
                    (self.project / "partial.flag").touch()
                self.bridge.execute_task(task)
                done = self.wait_done(task)
                if task == "shard-incomplete":
                    self.assertEqual(done["phase"], "failed", done)
                    self.assertIn("receipt", done["error"])
                else:
                    self.assertEqual(done["phase"], "completed", done)
                    self.assertEqual({r["stream_id"] for r in done["receipt"]["streams"]},
                                     {s["stream_id"] for s in shards})
                    self.assertEqual(self.bridge.execute_task(task)["phase"], "completed")

    def test_invalid_derived_coverage_is_rejected_in_planning(self):
        import copy
        shards = self.derived_review("shard-review")
        path = self.project / "derived.json"
        for key in ("missing", "hole", "isolation", "engine", "scope", "target", "task", "parent", "id"):
            with self.subTest(key=key):
                rows = copy.deepcopy(shards)
                if key == "missing":
                    rows.pop()
                elif key == "hole":
                    rows[0]["file_line_ranges"]["source.py"][0] = 2
                elif key == "parent":
                    rows[0]["micro_shard_parent"] = "other-request"
                elif key == "id":
                    rows[0]["stream_id"] = rows[1]["stream_id"]
                else:
                    field, value = {"isolation": ("isolation", "no_skills"), "engine": ("engine", "claude:default"),
                                    "scope": ("write_scope", ["source.py"]), "target": ("target", str(self.base)),
                                    "task": ("subtask", "different task")}[key]
                    rows[0][field] = value
                path.write_text(json.dumps(rows), encoding="utf-8")
                with self.assertRaises(BRIDGE.BridgeError):
                    self.plan("shard-" + key, task="shard-review")

    def test_real_planner_shards_pass_bridge_and_input_drift_requires_new_plan(self):
        import contextlib
        with mock.patch.object(sys, "path", [str(Path(__file__).parent), *sys.path]):
            import test_v51_resilient_orchestration_offline as fixtures
        scope = fixtures._V51BaseTestCase()
        scope.setUp()
        self.addCleanup(scope.doCleanups)
        engines = scope.four_backends()
        self.derived_review("shard-real")

        def real_plan(command, *options, harness_sid=None):
            self.assertEqual(command, "plan")
            args = scope.args(command, "--caller", "codex", "--plan-dir", str(self.bridge.plan_dir), *options)
            out = io.StringIO()
            with mock.patch.object(fixtures.DISPATCH, "_args_backends", return_value=engines), contextlib.redirect_stdout(out):
                self.assertEqual(fixtures.DISPATCH.cmd_plan(args), 0, out.getvalue())
            return json.loads(out.getvalue())

        with mock.patch.object(self.bridge, "call_harness", side_effect=real_plan):
            plan = self.plan(task="shard-real", engine="codex:gpt-6.2-sol")
            self.assertEqual(plan["phase"], "awaiting_approval")
            self.assertEqual(self.bridge.approve("request-1", plan["plan_hash"])["phase"], "approved")
        job = self.bridge.load_job("request-1")
        self.assertEqual(self.bridge.execution_inputs(job), ["--ticket", plan["ticket_id"]])
        source = self.project / "source.py"
        source.write_bytes(source.read_bytes().replace(b"1.0", b"2.0"))
        with self.assertRaisesRegex(BRIDGE.BridgeError, "inputs changed"):
            self.bridge.execution_inputs(job)

    def test_stdio_entry_point_and_read_slice(self):
        messages = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {
                "name": "read_file_slice", "arguments": {"path": str(self.project / "source.py"), "start_line": 2, "end_line": 3}}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "approve", "arguments": {}}},
        ]
        result = subprocess.run([sys.executable, "-B", "-X", "utf8", str(SCRIPT), "--config", str(self.config_path), "serve"],
                                input="".join(json.dumps(m) + "\n" for m in messages),
                                capture_output=True, encoding="utf-8", timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        responses = [json.loads(line) for line in result.stdout.splitlines()]
        self.assertEqual(len(responses), 4)
        self.assertEqual(responses[0]["result"]["protocolVersion"], "2024-11-05")
        self.assertNotIn("approve", {tool["name"] for tool in responses[1]["result"]["tools"]})
        data = json.loads(responses[2]["result"]["content"][0]["text"])
        self.assertEqual(data["lines"], [{"line": 2, "text": "beta"}, {"line": 3, "text": "gamma"}])
        self.assertTrue(responses[3]["result"]["isError"])

    def test_paths_private_files_and_links_are_rejected(self):
        private_paths = [
            ".env", "fleet_profile.local.json", "auth.json", "secret.pem", ".git/config",
            ".pytest_cache/integration-evidence/client-read.log",
            "nested/.PyTeSt_CaChE/cache.json",
            ".integration-evidence/diagnostic.log",
            "nested/.INTEGRATION-EVIDENCE/state.json",
            ".tmp.driveupload/pending.json",
            "nested/.TMP.DRIVEUPLOAD/pending.json",
            ".cae_ref_inputs/references/paper.txt",
            "nested/.CAE_REF_INPUTS/reference.txt",
            "template/user-guard/hooks/state/user-words/session.json",
            "template/user-guard/hooks/logs/session-context/log.txt",
            "TEMPLATE/USER-GUARD/HOOKS/STATE/HANDOFF/session.json",
            "TEMPLATE/USER-GUARD/HOOKS/LOGS/PRIVATE/entry.txt",
        ]
        for name in private_paths:
            path = self.project / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("synthetic private fixture", encoding="utf-8")
            with self.subTest(name=name, operation="read"), self.assertRaises(BRIDGE.BridgeError):
                self.bridge.read_file_slice(str(path), 1, 1)
            with mock.patch.object(self.bridge, "call_harness") as harness:
                with self.subTest(name=name, operation="plan_files"), self.assertRaises(BRIDGE.BridgeError):
                    self.plan("private-files", files=[name])
                with self.subTest(name=name, operation="plan_write_scope"), self.assertRaises(BRIDGE.BridgeError):
                    self.plan("private-write", kind="gate", write_scope=[name], verification_profile="unit")
                harness.assert_not_called()
        with self.assertRaises(BRIDGE.BridgeError):
            self.plan("missing-private-output", kind="gate", write_scope=[".pytest_cache/new-output.txt"], verification_profile="unit")
        managed_root = self.project / "template" / "user-guard"
        with mock.patch.object(self.bridge, "roots", [(managed_root, True)]):
            with self.assertRaises(BRIDGE.BridgeError):
                self.bridge.read_file_slice(str(managed_root / "hooks/state/user-words/session.json"), 1, 1)
        public_paths = [
            ".gitignore", ".github/workflows/check.yml", ".pytest_cache-guide.txt",
            "docs/workflow-guide.md", "src/hooks/state/use_store.py", "logs/example.txt",
            "template/user-guard/hooks/_lib/hook_io.py", "template/user-guard/hooks/state-example.txt",
        ]
        for name in public_paths:
            path = self.project / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("synthetic public fixture", encoding="utf-8")
            with self.subTest(name=name, operation="public_read"):
                self.assertEqual(self.bridge.read_file_slice(str(path), 1, 1)["lines"][0]["text"],
                                 "synthetic public fixture")
        self.assertEqual(self.plan("public-files", files=public_paths)["phase"], "awaiting_approval")
        self.assertEqual(self.plan("public-write", kind="gate", files=["docs/workflow-guide.md"],
                                   write_scope=["docs/workflow-guide.md"], verification_profile="unit")["phase"],
                         "awaiting_approval")
        for path in [self.base / "project-other" / "file.txt", self.project / ".." / "harness.py"]:
            with self.subTest(path=path), self.assertRaises(BRIDGE.BridgeError):
                self.bridge.read_file_slice(str(path), 1, 1)
        linked = self.project / "alias.py"
        os.link(self.project / "source.py", linked)
        with self.assertRaises(BRIDGE.BridgeError):
            self.bridge.read_file_slice(str(linked), 1, 1)
        with mock.patch.object(self.bridge, "call_harness") as harness:
            with self.assertRaises(BRIDGE.BridgeError):
                self.plan("linked-write", kind="gate", files=["docs/workflow-guide.md"],
                          write_scope=["alias.py"], verification_profile="unit")
            harness.assert_not_called()
        linked.unlink()
        with mock.patch.object(self.bridge.core, "is_reparse_or_link", side_effect=lambda p: Path(p) == self.project):
            with self.assertRaises(BRIDGE.BridgeError):
                self.bridge.read_file_slice(str(self.project / "source.py"), 1, 1)

    def test_configuration_revocation_blocks_dispatched_reads_and_new_plans(self):
        replacement = self.base / "replacement-project"
        replacement.mkdir()
        self.config["allowed_roots"] = [{"path": str(replacement), "writable": False}]
        self.write_config()
        messages = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {
                "name": "read_file_slice", "arguments": {"path": str(self.project / "source.py"),
                                                            "start_line": 1, "end_line": 1}}},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {
                "name": "plan_task", "arguments": {"request_id": "revoked-root-plan",
                    "target": str(self.project), "task": "read source", "files": ["source.py"]}}},
        ]
        source = io.BytesIO("".join(json.dumps(message) + "\n" for message in messages).encode("utf-8"))
        destination = io.BytesIO()
        with mock.patch.object(self.bridge, "call_harness") as harness:
            BRIDGE.serve(self.bridge, source, destination)
            harness.assert_not_called()
        responses = [json.loads(line) for line in destination.getvalue().splitlines()]
        self.assertEqual(len(responses), 3)
        for response in responses[1:]:
            self.assertTrue(response["result"]["isError"])
            self.assertIn("configuration changed", response["result"]["content"][0]["text"])
        self.assertFalse((self.bridge.jobs_dir / "revoked-root-plan.json").exists())
        self.assertFalse((self.bridge.jobs_dir / "revoked-root-plan.spec.json").exists())

    def test_config_and_reader_bounds(self):
        self.config["state_dir"] = str(self.project / "state")
        self.write_config()
        with self.assertRaises(BRIDGE.BridgeError):
            BRIDGE.Bridge(self.config_path)
        for start, end in [(0, 1), (2, 1), (1, 500), (True, 2)]:
            with self.subTest(start=start, end=end), self.assertRaises(BRIDGE.BridgeError):
                self.bridge.read_file_slice(str(self.project / "source.py"), start, end)
        (self.project / "huge.txt").write_bytes(b"x" * (BRIDGE.MAX_TEXT_BYTES + 1))
        with self.assertRaises(BRIDGE.BridgeError):
            self.bridge.read_file_slice(str(self.project / "huge.txt"), 1, 1)

    def test_plan_idempotency_and_original_prompt_binding(self):
        original = "--Please use the local Codex to review source.py."
        first = self.plan(user_prompt=original)
        second = self.plan(user_prompt=original, timeout=None)
        self.assertEqual(first["ticket_id"], second["ticket_id"])
        job = self.bridge.load_job("request-1")
        spec = json.loads((self.bridge.jobs_dir / "request-1.spec.json").read_text(encoding="utf-8"))
        self.assertNotIn("timeout", job["request"])
        self.assertNotIn("timeout", spec[0])
        with self.assertRaises(BRIDGE.BridgeError):
            self.plan(task="different")
        with self.assertRaises(BRIDGE.BridgeError):
            self.bridge.execute_task("request-1")
        with self.assertRaises(BRIDGE.BridgeError):
            self.bridge.approve("request-1", "wrong-hash")
        path = self.bridge.plan_dir / (first["ticket_id"] + ".json")
        ticket = json.loads(path.read_text(encoding="utf-8"))
        ticket["user_prompt"] = "changed"
        path.write_text(json.dumps(ticket), encoding="utf-8")
        with self.assertRaises(BRIDGE.BridgeError):
            self.bridge.approve("request-1", first["plan_hash"])

    def test_engine_scope_and_verification_binding(self):
        with self.assertRaises(BRIDGE.BridgeError):
            self.plan(engine="claude:default")
        for timeout in [True, False, 0, -1, 1800.0]:
            with self.subTest(timeout=timeout), self.assertRaises(BRIDGE.BridgeError):
                self.plan(timeout=timeout)
        timed_plan = self.plan("timed-request", timeout=1800)
        timed_job = self.bridge.load_job("timed-request")
        timed_spec = json.loads((self.bridge.jobs_dir / "timed-request.spec.json").read_text(encoding="utf-8"))
        self.assertEqual(timed_job["request"]["timeout"], 1800)
        self.assertEqual(timed_spec[0]["timeout"], 1800)
        timed_ticket_path = self.bridge.plan_dir / (timed_plan["ticket_id"] + ".json")
        timed_ticket = json.loads(timed_ticket_path.read_text(encoding="utf-8"))
        self.assertEqual(timed_ticket["streams"][0]["timeout"], 1800)
        timed_ticket["streams"][0]["timeout"] = 1200
        timed_ticket_path.write_text(json.dumps(timed_ticket), encoding="utf-8")
        with self.assertRaises(BRIDGE.BridgeError):
            self.bridge.approve("timed-request", timed_plan["plan_hash"])
        for fields in [{"write_scope": ["source.py"]}, {"files": ["../harness.py"]},
                       {"files": ["."]}, {"kind": "gate", "write_scope": ["*.py"], "verification_profile": "unit"},
                       {"kind": "gate", "write_scope": ["source.py"], "verification_profile": "arbitrary-shell"}]:
            with self.subTest(fields=fields), self.assertRaises(BRIDGE.BridgeError):
                self.plan(**fields)
        plan = self.plan(kind="gate", write_scope=["source.py"], verification_profile="unit")
        ticket_path = self.bridge.plan_dir / (plan["ticket_id"] + ".json")
        ticket = json.loads(ticket_path.read_text(encoding="utf-8"))
        spec = json.loads((self.bridge.jobs_dir / "request-1.spec.json").read_text(encoding="utf-8"))
        self.assertEqual(spec[0]["agent_type"], "self")
        self.assertEqual(ticket["streams"][0]["agent_type"], "self")
        for key, altered in [("target", str(self.base)), ("files", []), ("write_scope", ["other.py"]),
                             ("verify_cmd", "unapproved"), ("requested_engine", "codex:other"),
                             ("engine", "claude:default"), ("subtask", "changed")]:
            changed = json.loads(json.dumps(ticket))
            changed["streams"][0][key] = altered
            ticket_path.write_text(json.dumps(changed), encoding="utf-8")
            with self.subTest(key=key), self.assertRaises(BRIDGE.BridgeError):
                self.bridge.approve("request-1", plan["plan_hash"])

    def test_approval_config_and_ticket_change_rejected(self):
        self.approved()
        job = self.bridge.load_job("request-1")
        path = self.bridge.plan_dir / (job["ticket_id"] + ".json")
        ticket = json.loads(path.read_text(encoding="utf-8"))
        ticket["extra"] = "changed after approval"
        path.write_text(json.dumps(ticket), encoding="utf-8")
        with self.assertRaises(BRIDGE.BridgeError):
            self.bridge.execute_task("request-1")
        self.config["engine"] = "codex:other"
        self.write_config()
        with self.assertRaises(BRIDGE.BridgeError):
            self.bridge.execute_task("request-1")
        changed = BRIDGE.Bridge(self.config_path)
        with self.assertRaises(BRIDGE.BridgeError):
            changed.task_status("request-1")

    def test_approval_refresh_requires_a_new_explicit_plan_hash(self):
        original = self.plan(task="refresh-plan")
        refreshed = self.bridge.approve("request-1", original["plan_hash"])
        self.assertEqual(refreshed["phase"], "awaiting_approval")
        self.assertNotEqual(refreshed["plan_hash"], original["plan_hash"])
        self.assertEqual(set(refreshed["approval_refresh"]["changed_fields"]),
                         {"streams[0].model", "streams[0].tier"})
        self.assertEqual(refreshed["approval_refresh"]["reason"], "ticket_changed")
        self.assertNotIn("approved_ticket_digest", self.bridge.load_job("request-1"))
        with self.assertRaises(BRIDGE.BridgeError):
            self.bridge.execute_task("request-1")
        with self.assertRaises(BRIDGE.BridgeError):
            self.bridge.approve("request-1", original["plan_hash"])
        approved = self.bridge.approve("request-1", refreshed["plan_hash"])
        self.assertEqual(approved["phase"], "approved")
        self.assertFalse((self.bridge.plan_dir / "execution-count.txt").exists())

    def test_approval_refresh_cannot_replace_original_scope(self):
        original = self.plan(task="refresh-unsafe")
        with self.assertRaises(BRIDGE.BridgeError):
            self.bridge.approve("request-1", original["plan_hash"])
        job = self.bridge.load_job("request-1")
        self.assertEqual(job["plan_hash"], original["plan_hash"])
        self.assertNotIn("approved_ticket_digest", job)

    def test_observation_refresh_keeps_original_confirmation_and_binds_full_ticket(self):
        original = self.plan(task="approve-observation")
        approved = self.bridge.approve("request-1", original["plan_hash"])
        self.assertEqual(approved["phase"], "approved")
        self.assertNotEqual(approved["plan_hash"], original["plan_hash"])
        self.assertEqual(approved["user_confirmed_plan_hash"], original["plan_hash"])
        self.assertEqual(approved["approval_observation_refresh"]["after"][0]["quota_summary"],
                         "within_quota weekly_window:62% resets_at=101")
        job = self.bridge.load_job("request-1")
        self.assertEqual(job["approved_ticket_digest"], BRIDGE.digest(self.bridge.ticket(job, approved=True)))
        self.assertEqual(self.bridge.execution_inputs(job), ["--ticket", job["ticket_id"]])

    def test_approval_rejects_changed_model_scope_and_quota_availability(self):
        for task in ["approve-model-drift", "approve-scope-drift", "approve-availability-drift", "approve-quota-exhausted"]:
            with self.subTest(task=task):
                marker = self.bridge.plan_dir / "refreshed-once.txt"
                if marker.exists():
                    marker.unlink()
                original = self.plan(task, task=task)
                if task == "approve-scope-drift":
                    with self.assertRaises(BRIDGE.BridgeError):
                        self.bridge.approve(task, original["plan_hash"])
                else:
                    refreshed = self.bridge.approve(task, original["plan_hash"])
                    self.assertEqual(refreshed["phase"], "awaiting_approval")
                self.assertNotIn("approved_ticket_digest", self.bridge.load_job(task))
                with self.assertRaises(BRIDGE.BridgeError):
                    self.bridge.execute_task(task)

    def test_approved_background_task_survives_server_recreation_and_runs_once(self):
        self.approved()
        first = self.bridge.execute_task("request-1")
        again = self.bridge.execute_task("request-1")
        self.assertEqual(first["request_id"], again["request_id"])
        self.bridge = BRIDGE.Bridge(self.config_path)
        result = self.wait_done()
        self.assertEqual(result["phase"], "completed", result)
        self.assertEqual(result["receipt"]["delivery_outcome"], "ok")
        self.assertEqual((self.bridge.plan_dir / "execution-count.txt").read_text(), "1")
        self.assertEqual(self.bridge.execute_task("request-1")["phase"], "completed")
        self.assertTrue(self.bridge.task_trace("request-1")["eof"])

    def test_failure_receipt_is_not_reported_as_success(self):
        self.approved(task="fail")
        self.bridge.execute_task("request-1")
        result = self.wait_done()
        self.assertEqual(result["phase"], "failed")
        self.assertEqual(result["receipt"]["failed_count"], 1)
        self.assertEqual(result["exit_code"], 0)

    def test_light_readonly_task_uses_spec_without_approval_or_ticket_execution(self):
        plan = self.plan(task="light")
        self.assertEqual(plan["phase"], "ready")
        self.assertFalse(plan["requires_approval"])
        ticket_path = self.bridge.plan_dir / (plan["ticket_id"] + ".json")
        self.bridge.execute_task("request-1")
        result = self.wait_done()
        self.assertEqual(result["phase"], "completed", result)
        self.assertEqual(json.loads(ticket_path.read_text())["status"], "PENDING")
        job = self.bridge.load_job("request-1")
        self.assertEqual((self.bridge.observation_dir(job) / "execution-count.txt").read_text(), "1")
        self.assertFalse((self.bridge.plan_dir / "execution-count.txt").exists())
        self.assertEqual(self.bridge.execute_task("request-1")["phase"], "completed")

    def test_light_spec_tampering_is_rejected_and_gate_still_requires_approval(self):
        self.plan(task="light")
        spec_path = self.bridge.jobs_dir / "request-1.spec.json"
        spec_path.write_text("[]", encoding="utf-8")
        with self.assertRaises(BRIDGE.BridgeError):
            self.bridge.execute_task("request-1")
        gate = self.plan("gate-1", task="light", kind="gate", write_scope=["source.py"], verification_profile="unit")
        self.assertTrue(gate["requires_approval"])
        with self.assertRaises(BRIDGE.BridgeError):
            self.bridge.execute_task("gate-1")

    def test_light_task_approval_drift_is_reported_without_execution_or_retry(self):
        self.plan(task="light")
        (self.project / "became-heavy.flag").write_text("changed input scope")
        self.bridge.execute_task("request-1")
        result = self.wait_done()
        self.assertEqual(result["phase"], "failed")
        self.assertEqual(result["exit_code"], 2)
        self.assertEqual(result["receipt"]["status"], "blocked")
        self.assertTrue(result["receipt"]["requires_ticket"])
        observation_dir = self.bridge.observation_dir(self.bridge.load_job("request-1"))
        self.assertFalse((observation_dir / "execution-count.txt").exists())
        self.assertEqual(self.bridge.execute_task("request-1")["phase"], "failed")

    def test_deep_json_request_returns_error_and_next_ping_still_works(self):
        initialize = b'{"jsonrpc":"2.0","id":1,"method":"initialize"}\n'
        nested = b'{"jsonrpc":"2.0","id":2,"params":' + b'[' * 2000 + b']' * 2000 + b'}\n'
        ping = b'{"jsonrpc":"2.0","id":3,"method":"ping"}\n'
        result = subprocess.run([sys.executable, "-B", "-X", "utf8", str(SCRIPT),
                                 "--config", str(self.config_path), "serve"],
                                input=initialize + nested + ping, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        responses = [json.loads(line) for line in result.stdout.splitlines()]
        self.assertEqual(len(responses), 3)
        self.assertEqual(responses[1]["error"]["code"], -32600)
        self.assertEqual(responses[2], {"jsonrpc": "2.0", "id": 3, "result": {}})

    def test_uncertain_start_is_never_automatically_replayed(self):
        self.approved()
        job = self.bridge.load_job("request-1")
        job.update(phase="starting", submitted_at=time.time() - 60)
        self.bridge.save_job(job)
        self.bridge = BRIDGE.Bridge(self.config_path)
        result = self.bridge.execute_task("request-1")
        self.assertEqual(result["phase"], "starting")
        self.assertEqual(result["observation"], "heartbeat_stale")
        self.assertFalse((self.bridge.plan_dir / "execution-count.txt").exists())

    def test_bad_mcp_messages_and_parameter_whitelist(self):
        source = io.BytesIO(b'{"jsonrpc":"2.0","id":1,"method":"tools/list"}\ninvalid\n')
        destination = io.BytesIO()
        BRIDGE.serve(self.bridge, source, destination)
        self.assertTrue(all("error" in json.loads(line) for line in destination.getvalue().splitlines()))
        with self.assertRaises(BRIDGE.BridgeError):
            self.bridge.call_tool("list_roots", {"command": "arbitrary"})
        with self.assertRaises(BRIDGE.BridgeError):
            self.bridge.call_tool("execute_task", {"request_id": "../outside"})

    def test_failed_plan_status_trace_and_worker_claim_failure_persist_failed(self):
        # X1-B5: planning / failed plan before requires_approval never crashes task_status, task_trace, or serve()
        with mock.patch.object(self.bridge, "call_harness", side_effect=BRIDGE.BridgeError("plan boom")):
            with self.assertRaises(BRIDGE.BridgeError):
                self.plan("plan-fail")
        status_failed = self.bridge.task_status("plan-fail")
        self.assertEqual(status_failed["phase"], "failed")
        self.assertNotIn("requires_approval", status_failed)
        trace_failed = self.bridge.task_trace("plan-fail")
        self.assertEqual(trace_failed["status"], "not_started")

        req_lines = (
            b'{"jsonrpc":"2.0","id":1,"method":"initialize"}\n'
            b'{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"task_status","arguments":{"request_id":"plan-fail"}}}\n'
            b'{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"task_trace","arguments":{"request_id":"plan-fail"}}}\n'
        )
        out_buf = io.BytesIO()
        BRIDGE.serve(self.bridge, io.BytesIO(req_lines), out_buf)
        resps = [json.loads(line) for line in out_buf.getvalue().splitlines()]
        self.assertEqual(len(resps), 3)
        self.assertFalse(resps[1]["result"].get("isError"))
        self.assertEqual(json.loads(resps[1]["result"]["content"][0]["text"])["phase"], "failed")
        self.assertFalse(resps[2]["result"].get("isError"))
        self.assertEqual(json.loads(resps[2]["result"]["content"][0]["text"])["status"], "not_started")

        # X1-B6: worker claim failure transitions job from starting to failed instead of hanging in starting
        self.approved("claim-fail")
        job = self.bridge.load_job("claim-fail")
        job.update(phase="starting", submitted_at=time.time())
        self.bridge.save_job(job)
        ticket_path = self.bridge.plan_dir / (job["ticket_id"] + ".json")
        tampered = json.loads(ticket_path.read_text(encoding="utf-8"))
        tampered["status"] = "EXPIRED"
        ticket_path.write_text(json.dumps(tampered), encoding="utf-8")
        with self.assertRaises(BRIDGE.BridgeError):
            self.bridge.worker("claim-fail")
        after = self.bridge.load_job("claim-fail")
        self.assertEqual(after["phase"], "failed")
        self.assertIn("error", after)

    def test_v401_per_request_session_isolation_and_core_path_write_block(self):
        # 1) Planning another request must NOT supersede an earlier pending/approved ticket
        light1 = self.plan("light-iso-1", task="light")
        self.assertEqual(light1["phase"], "ready")
        heavy_id = self.approved("heavy-iso-2")["ticket_id"]
        light3 = self.plan("light-iso-3", task="light")
        self.assertEqual(light3["phase"], "ready")
        self.assertNotEqual(
            self.bridge.load_job("light-iso-1")["harness_session_id"],
            self.bridge.load_job("heavy-iso-2")["harness_session_id"],
        )
        heavy_ticket = json.loads((self.bridge.plan_dir / f"{heavy_id}.json").read_text(encoding="utf-8"))
        self.assertEqual(heavy_ticket["status"], "APPROVED", "light request must not supersede approved heavy ticket")
        self.bridge.execute_task("heavy-iso-2")
        done_heavy = self.wait_done("heavy-iso-2")
        self.assertEqual(done_heavy["phase"], "completed", done_heavy)

        # 2) Writable allowed_roots overlapping core_path directory is rejected on startup
        bad_cfg = json.loads(self.config_path.read_text(encoding="utf-8"))
        bad_cfg["allowed_roots"].append({"path": str(Path(bad_cfg["core_path"]).parent), "writable": True})
        bad_cfg_path = self.base / "bad-core-overlap.json"
        bad_cfg_path.write_text(json.dumps(bad_cfg), encoding="utf-8")
        with self.assertRaises(BRIDGE.BridgeError):
            BRIDGE.Bridge(bad_cfg_path)


if __name__ == "__main__":
    unittest.main()
