# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0

import asyncio
import contextlib
import io
import json
from pathlib import Path
from unittest import mock

import test_v51_resilient_orchestration_offline as fixture


class WorkflowContracts(fixture._V51BaseTestCase):
    def setUp(self):
        super().setUp()
        self.repo = self.root / "repo"
        self.repo.mkdir()
        for name in ("a.py", "b.py"):
            (self.repo / name).write_text("value = 12\n", encoding="utf-8")
        fixture._init_git_repo(self.repo)
        backends = self.four_backends()
        self.enterContext(mock.patch.object(fixture.READ_PLAN, "probe_backends", return_value=backends))
        self.enterContext(mock.patch.object(fixture.DISPATCH, "_args_backends", return_value=backends))
        self.options = ["--caller", "antigravity", "--session-id", "contracts", "--plan-dir", str(self.plan_dir)]

    def read_plan(self, *extra):
        rc, result = self.capture(fixture.READ_PLAN.cmd_read_plan, self.args(
            "read-plan", "--target", str(self.repo), "--engines", "codex:gpt-6.2-sol",
            "--caller", "antigravity", "--plan-dir", str(self.plan_dir), *extra,
        ))
        self.assertEqual(rc, 0)
        return result

    def approved(self, spec_file):
        rc, ticket = self.capture(fixture.DISPATCH.cmd_plan, self.args(
            "plan", *self.options, "--spec-file", str(spec_file), "--save-ticket",
            "--workflow-bg", "bg", "--workflow-goal", "goal", "--workflow-impact", "impact",
        ))
        self.assertEqual(rc, 0)
        tid = ticket["ticket_id"]
        rc, _ = self.capture(fixture.DISPATCH.cmd_plan, self.args("plan", *self.options, "--approve-ticket", tid))
        self.assertEqual(rc, 0)
        return tid

    def batch(self, tid, *extra):
        return self.capture(fixture.DISPATCH.cmd_batch, self.args("batch", *self.options, "--ticket", tid, *extra))

    def test_summary_is_not_used_as_read_plan_denominator(self):
        summary_path = self.root / "summary.json"
        out = self.read_plan("--output", str(summary_path))
        receipt = {"streams": [{"stream_id": "S1", "engine": "codex:gpt-6.2-sol", "status": "ok",
                                "planned_files": ["a.py"], "citation_audit": {"inlined_files": ["a.py"]}}]}
        full = json.loads(Path(out["plan_json_file"]).read_text(encoding="utf-8"))
        verified = fixture.READ_PLAN.build_cross_check_report(self.repo, receipts=[receipt], read_plan=full)
        self.assertIn("b.py", verified["shared_blind_spots"])
        receipt["streams"][0]["citation_audit"]["inlined_files"].append("unplanned.py")
        verified = fixture.READ_PLAN.build_cross_check_report(self.repo, receipts=[receipt], read_plan=full)
        self.assertEqual(verified["counts"]["denominator_files"], 2)
        self.assertIn("unplanned.py", verified["unplanned_receipt_files"])
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        with self.assertRaisesRegex(fixture.CONFIG.HarnessError, "plan_json_file"):
            fixture.READ_PLAN.build_cross_check_report(self.repo, receipts=[receipt], read_plan=summary)

    def workflow(self, source):
        roles = []
        async def agent(**kwargs):
            roles.append(kwargs)
            return {"summary": "read", "findings": [], "read_files": ["a.py", "b.py"], "unread_files": []}
        async def parallel(items, fn):
            return list(await asyncio.gather(*(fn(it) for it in items)))
        ns = {"WORKSPACES": [str(self.repo)], "args": {"checkpoint_dir": str(self.root / "native")},
              "phase": lambda _: None, "agent": agent, "parallel": parallel, "log": lambda _: None}
        wrapped = "async def main():\n" + "\n".join("    " + row for row in source.splitlines())
        exec(compile(wrapped, "<offline emitted workflow>", "exec"), ns)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            asyncio.run(ns["main"]())
        return json.loads(buf.getvalue()), roles

    def test_exported_external_review_uses_production_schema_and_keeps_source(self):
        wf = self.root / "boost.py"
        receipt = self.root / "external.json"
        for level in ("full", "no_skills", "hooks_only", "clean_room"):
            with self.subTest(level=level):
                self.read_plan("--workflow-mode", "heterogeneous-boost", "--isolation", level,
                               "--emit-native-workflow", str(wf))
                p1, _ = self.workflow(wf.read_text(encoding="utf-8"))
                spec_file = Path(p1["boost_external_spec_file"])
                streams = json.loads(spec_file.read_text(encoding="utf-8"))
                self.assertEqual([s.get("isolation") for s in streams], [level])
                self.assertEqual(streams[0]["clean_room"], level == "clean_room")
                passed_levels = []
                def capture_level(*args, isolation, **kw):
                    passed_levels.append(isolation)
                    return {"summary": "clear", "findings": [], "read_files": ["a.py", "b.py"], "unread_files": []}
                with mock.patch.object(fixture.DISPATCH, "invoke_engine", side_effect=capture_level):
                    rc, _ = self.batch(self.approved(spec_file))
                self.assertEqual(rc, 0)
                self.assertEqual(passed_levels, [level])
        tid = self.approved(spec_file)
        finding = {"file": "a.py", "line_start": 1, "line_end": 1, "category": "input",
                   "severity": "high", "description": "only external", "evidence": "value = 12"}
        schemas = []
        def worker(engine, root, prompt, backends, schema, *a, **kw):
            schemas.append(schema)
            result = {"summary": "external", "findings": [finding], "read_files": ["a.py"], "unread_files": []}
            fixture.ENGINES._validate_schema(result, schema)
            return result
        with mock.patch.object(fixture.DISPATCH, "invoke_engine", side_effect=worker):
            rc, report = self.batch(tid)
        self.assertEqual(schemas, [fixture.CONFIG.AUDIT_JSON_SCHEMA])
        self.assertEqual(rc, 0, report)
        receipt.write_text(json.dumps(report), encoding="utf-8")
        self.read_plan("--workflow-mode", "heterogeneous-boost", "--external-receipt", str(receipt),
                       "--emit-native-workflow", str(wf))
        p2, roles = self.workflow(wf.read_text(encoding="utf-8"))
        self.assertEqual(p2["external_findings_count"], 1)
        checked = [r["prompt"] for r in roles if r["role"].startswith("Verify #")]
        self.assertEqual(len(checked), 1)
        self.assertIn("only external", checked[0])
        self.assertIn(streams[0]["stream_id"], checked[0])
        receipt.write_text(json.dumps({"streams": [{"stream_id": "old", "result": {"content": "text only"}}]}),
                           encoding="utf-8")
        legacy, _ = self.workflow(wf.read_text(encoding="utf-8"))
        self.assertFalse(legacy["external_audit_complete"])
        self.assertIn("old", legacy["unstructured_external_streams"])
        receipt.write_text(json.dumps({"streams": [{"stream_id": "other", "result": {"findings": [finding]}}]}),
                           encoding="utf-8")
        partial, _ = self.workflow(wf.read_text(encoding="utf-8"))
        self.assertFalse(partial["external_audit_complete"])
        self.assertEqual(partial["missing_external_streams"], [streams[0]["stream_id"]])
        self.assertEqual(partial["external_findings_count"], 0)
        wrong_file = dict(finding, file="other-paper.tex")
        receipt.write_text(json.dumps({"streams": [{"stream_id": streams[0]["stream_id"],
                                                    "result": {"findings": [wrong_file]}}]}), encoding="utf-8")
        stale, _ = self.workflow(wf.read_text(encoding="utf-8"))
        self.assertFalse(stale["external_audit_complete"])
        self.assertEqual(stale["external_findings_count"], 0)

    def test_reference_and_read_source_freshness_for_checkpoint_and_retry(self):
        ref = self.root / "reference.csv"
        ref.write_text("12\n", encoding="utf-8")
        spec = self.root / "streams.json"
        spec.write_text(json.dumps([
            {"stream_id": sid, "kind": "review", "target": str(self.repo), "engine": "codex:gpt-6.2-sol",
             "files": [name], "ref_files": [str(ref)] if sid == "A" else [], "subtask": "compare"}
            for sid, name in (("A", "a.py"), ("B", "b.py"))
        ]), encoding="utf-8")
        tid = self.approved(spec)
        calls = []
        def worker(*args, stream_id, **kwargs):
            calls.append(stream_id)
            if stream_id == "B":
                raise fixture.CONFIG.HarnessError("fixture timeout", "timeout")
            return dict(fixture.TASK_OK)
        with mock.patch.object(fixture.DISPATCH, "invoke_engine", side_effect=worker):
            rc, first = self.batch(tid)
            self.assertNotEqual(rc, 0)
            for tail in ((), ("--retry-failed", first["run_id"])):
                calls.clear()
                self.batch(tid, *tail)
                self.assertEqual(calls, ["B"])
            ref.write_text("18\n", encoding="utf-8")
            calls.clear()
            self.batch(tid)
            self.assertCountEqual(calls, ["A", "B"])
            with self.assertRaises(fixture.CONFIG.HarnessError) as exc:
                self.batch(tid, "--retry-failed", first["run_id"])
            self.assertEqual(exc.exception.status, "retry_baseline_drifted")
            ref.write_text("12\n", encoding="utf-8")
            (self.repo / "a.py").write_text("value = 18\n", encoding="utf-8")
            with self.assertRaises(fixture.CONFIG.HarnessError) as exc:
                self.batch(tid, "--retry-failed", first["run_id"])
            self.assertEqual(exc.exception.status, "retry_baseline_drifted")
