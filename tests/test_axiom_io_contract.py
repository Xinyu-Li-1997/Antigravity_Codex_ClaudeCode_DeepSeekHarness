# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""保真包、核验报告，以及曾随旧调度器跳过的公理证据反例。"""

import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "template/user-guard/skills/cae-axioms/scripts"
sys.path.insert(0, str(SCRIPTS))
try:
    from _axiom_lib import evidence, lean_gate, replay
    from _axiom_lib.contract import GateError
finally:
    sys.path.pop(0)


class AxiomIO(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.project = self.root / "project"
        self.project.mkdir()
        self.packet = self.root / "packet"
        self.source = self.root / "ir.json"
        (self.project / "claim.md").write_bytes(b"P |- P\r\n")
        p = ["app", "P", []]
        self.ir = {
            "schema": "typed_sequent_dag_ir_v1",
            "operators": [{"name": "P", "params": [], "ret_sort": "Prop"}],
            "claimed_premises": [{"context": [], "formula": p}],
            "steps": [{"id": "h", "source": "open_premise", "output": p},
                      {"id": "goal", "source": "standard_sig", "rule": "id",
                       "input_steps": ["h"], "inputs": [p], "output": p}],
            "target_step_id": "goal",
            "source_files": ["claim.md"],
        }
        self.source.write_text(json.dumps(self.ir), encoding="utf-8")

    def cli(self, script, *args, expected=0):
        proc = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", str(SCRIPTS / script),
                               *map(str, args)], cwd=self.root, capture_output=True,
                              text=True, encoding="utf-8", timeout=25)
        self.assertEqual(proc.returncode, expected, (proc.stdout, proc.stderr))
        result = json.loads(proc.stdout)
        self.assertEqual(result["ok"], expected == 0)
        return result

    def kernel(self, command, *args, expected=0):
        return self.cli("axiom_kernel.py", command, "--ir", self.source,
                        "--project-root", self.project, *args, expected=expected)

    def export(self, expected=0):
        return self.kernel("export-faithfulness-packet", "--output-dir", self.packet, expected=expected)

    def test_invalid_target_never_creates_packet(self):
        """备份 B4，检查器与盲审包对步骤身份使用相同错误码。"""
        h, goal = self.ir["steps"]
        for case_id, (change, code) in enumerate((
            ({"target_step_id": "absent"}, "MISSING_TARGET_STEP"),
            ({"target_step_id": None}, "INVALID_IDENTIFIER"),
            ({"target_step_id": "forall"}, "INVALID_IDENTIFIER"),
            ({"target_step_id": "goal\n"}, "INVALID_IDENTIFIER"),
            ({"steps": [h, goal, goal]}, "INVALID_STEP"),
            ({"steps": [h, h, goal]}, "INVALID_STEP"),
            ({"steps": [h, 1]}, "INVALID_STEP"),
            ({"steps": [{"id": "bad id"}, goal]}, "INVALID_IDENTIFIER"),
            ({"steps": []}, "EMPTY_STEPS"),
            ({"steps": None}, "INVALID_SCHEMA"),
        )):
            with self.subTest(change=change):
                self.packet = self.root / f"packet-{case_id}"
                doc = {**self.ir, **change}
                if change.get("target_step_id", "") is None or change.get("steps") == []:
                    doc.pop("target_step_id")
                self.source.write_text(json.dumps(doc), encoding="utf-8")
                self.assertEqual(self.kernel("check", expected=2)["error_code"], code)
                self.assertEqual(self.export(expected=2)["error_code"], code)
                self.assertFalse(self.packet.exists())

    def test_bad_source_does_not_publish_partial_material(self):
        self.packet.mkdir()
        self.ir["source_files"].append("missing.md")
        self.source.write_text(json.dumps(self.ir), encoding="utf-8")
        self.assertEqual(self.export(expected=2)["error_code"], "INVALID_SOURCE_FILE")
        self.assertEqual(list(self.packet.iterdir()), [])

    def test_malformed_declarations_cannot_disappear_from_public_view(self):
        for field in ("sorts", "operators", "definitions", "claimed_premises"):
            with self.subTest(field=field):
                self.source.write_text(json.dumps({**self.ir, field: [None]}), encoding="utf-8")
                self.assertEqual(self.export(expected=2)["error_code"], "INVALID_SCHEMA")
                self.assertFalse(self.packet.exists())

    def test_unserializable_view_does_not_create_packet(self):
        self.ir["steps"][0]["output"] = "\udfff"
        self.source.write_text(json.dumps(self.ir), encoding="utf-8")
        self.assertEqual(self.export(expected=2)["error_code"], "INVALID_JSON")
        self.assertFalse(self.packet.exists())

    def test_duplicate_source_bytes_keep_both_paths_and_one_blob(self):
        (self.project / "copy.md").write_bytes((self.project / "claim.md").read_bytes())
        self.ir["source_files"].append("copy.md")
        self.source.write_text(json.dumps(self.ir), encoding="utf-8")
        self.export()
        entries = json.loads((self.packet / "manifest.json").read_bytes())["source_blobs"]
        self.assertEqual([row["path"] for row in entries], self.ir["source_files"])
        self.assertEqual(entries[0]["sha256"], entries[1]["sha256"])
        self.assertEqual(len(list((self.packet / "source_blobs").iterdir())), 1)

    def test_blind_view_preserves_target_without_kernel_verdict(self):
        """前提取假属适用性诊断，不能据此否定条件命题或向盲审泄露判决。"""
        model = {"domains": {}, "operators": {"P": {"table": [{"args": [], "value": False}]}}}
        self.ir["refutation_probes"] = [{"target_step_id": "h", "assignment": {}, "finite_model": model}]
        self.source.write_text(json.dumps(self.ir), encoding="utf-8")
        result = self.kernel("check", expected=2)
        self.assertEqual(result["verdict"], "REFUTED_DEPENDENCY")
        self.assertEqual([r["step_id"] for r in result["refuted_steps"]], ["h"])
        self.packet.mkdir()
        packet = self.export()
        raw = (self.packet / "manifest.json").read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), packet["packet_sha256"])
        doc = json.loads(raw)
        view_bytes = (self.packet / "ir_public_view.json").read_bytes()
        self.assertEqual(hashlib.sha256(view_bytes).hexdigest(), doc["ir_public_sha256"])
        checklist = (self.packet / "faithfulness_checklist.json").read_bytes()
        self.assertEqual(hashlib.sha256(checklist).hexdigest(), doc["checklist_sha256"])
        view = json.loads(view_bytes)
        self.assertEqual(view["target_step_id"], "goal")
        self.assertNotIn("refutation_probes", view)
        self.assertNotIn("verdict", view)
        self.assertEqual((self.packet / "source_blobs" / doc["source_blobs"][0]["sha256"]).read_bytes(),
                         (self.project / "claim.md").read_bytes())

    def test_report_separates_false_premise_from_target_counterexample(self):
        model = {"domains":{"D":[0]},"operators":{"P":{"table":[{"args":[],"value":False}]}}}
        report = self.root / "report.md"
        for direct in (False, True):
            # 声明 P 时由恒等规则得到 P。改为无声明前提、目标直接为 P 后才有目标反模型。
            ir = {**self.ir, "sorts":[{"name":"D"}],
                  "refutation_probes":[{"target_step_id":"h","assignment":{},"finite_model":model}]}
            if direct:
                ir.update(claimed_premises=[],target_step_id="h")
            self.source.write_text(json.dumps(ir),encoding="utf-8")
            result = self.kernel("check","--output-md",report,expected=2)
            self.assertEqual(result["verdict"],"REFUTED_BY_COUNTERMODEL" if direct else "REFUTED_DEPENDENCY")
            scope = result["countermodel_scope"]
            self.assertIs(scope["target_countermodel_found"], direct)
            self.assertEqual(scope["open_premise_steps"],[] if direct else ["h"])
            self.assertIn("目标反模型已确认" if direct else "不能据此前提反例否定条件推导",
                          report.read_text(encoding="utf-8"))

    def test_report_rejects_external_hardlink(self):
        report = self.root / "report.md"
        original = self.project / "claim.md"
        before = original.read_bytes()
        report.hardlink_to(original)
        result = self.kernel("check", "--output-md", report, expected=2)
        self.assertEqual(result["error_code"], "SYMLINK_REJECTED")
        self.assertEqual(original.read_bytes(), before)
        self.assertTrue(report.samefile(original))

    def test_report_cannot_overwrite_input_ir(self):
        before = self.source.read_bytes()
        result = self.kernel("check", "--output-md", self.source, expected=2)
        self.assertEqual(result["error_code"], "OUTPUT_OVERLAPS_INPUT")
        self.assertEqual(self.source.read_bytes(), before)

    def test_report_writes_normal_path_and_preserves_failure_verdict(self):
        report = self.root / "reports/summary.md"
        for target, expected in (("goal", 0), ("absent", 2)):
            self.source.write_text(json.dumps({**self.ir, "target_step_id": target}), encoding="utf-8")
            result = self.kernel("check", "--output-md", report, expected=expected)
            self.assertIn(result["verdict"], report.read_text(encoding="utf-8"))
            self.assertNotIn(b"\r", report.read_bytes())

    def test_unbound_probe_never_runs(self):
        """原 TestV330FullHardening.test_08 的未绑定脚本及错误绑定反例。"""
        (self.project / "dummy.py").write_bytes(b"x = 1\n")
        (self.project / "check.py").write_bytes(b'open("ran", "w").close()\n')
        shell = self.project / "run_probe.sh"
        shell.write_bytes(b"#!/bin/sh\ntouch ran\n")
        shell.chmod(0o755)
        case = self.root / "case.json"
        self.cli("axiom_gate.py", "init", "--profile", "core", "--case", case,
                 "--project-root", self.project, "--subject", "probe")
        for command, targets in (("python3 check.py", None), ("./run_probe.sh", None),
                                 ("sh -c 'python3 check.py'", None), ("python3 check.py", ["dummy.py"])):
            with self.subTest(command=command, targets=targets):
                probe = {"type": "probe_exec", "command": command, "execute": True, "expected_exit_code": 0}
                if targets:
                    probe["target_files"] = targets
                body = {"wellformed_guards": [{"expression": "v==1", "status": "satisfied",
                                               "witnesses": [probe]}], "witnesses": [probe]}
                payload = self.root / "payload.json"
                payload.write_text(json.dumps(body), encoding="utf-8")
                result = self.cli("axiom_gate.py", "advance", "--case", case, "--stage", "L0_WELLFORMED",
                                  "--payload", payload, "--allow-probe-exec", expected=2)
                self.assertEqual(result["error_code"], "PROBE_TARGET_UNANCHORED")
                self.assertFalse((self.project / "ran").exists())

    def test_tree_normalizes_line_endings(self):
        trees = []
        for name, newline in (("lf", "\n"), ("crlf", "\r\n")):
            root = self.root / name
            root.mkdir()
            (root / "solver.py").write_text("x = 1\ny = 2\n", encoding="utf-8", newline=newline)
            trees.append(replay._collect_project_file_tree_hashes(root))
        self.assertTrue(trees[0])
        self.assertEqual(trees[0], trees[1])


class EvidenceRegressions(unittest.TestCase):
    """提取 TestV330FullHardening 的现役断言，不依赖已退役的任务调度器。"""

    def test_nonempty_witness_and_lean_lexer(self):
        for name in ("Empty", "PEmpty", "False"):
            self.assertFalse(lean_gate._match_strict_nonempty_type(f"Nonempty (MyStruct {name})", "MyStruct"))
        self.assertTrue(lean_gate._match_strict_nonempty_type("Nonempty (MyStruct Int)", "MyStruct"))
        lean = "def x : Char := 'a'\n" + 'def z := \'a\'\'"\' #exit "\'"\n'
        self.assertIn("#exit", lean_gate._strip_lean_comments_and_strings(lean))

    def test_probe_receipts_use_structured_integer_fields(self):
        parse = evidence._extract_receipt_exit_codes
        self.assertEqual(parse('{"exit_code":0,"stdout":"note: simulated exit_code=1"}'), [0])
        self.assertEqual(parse('{"msg":"simulated exit_code=0"}\n{"status":"crashed"}',
                               receipt_name="r.jsonl"), [])
        for content, name, code in (
            ('{"exit_code":true}', "r.json", "PROBE_RECEIPT_EXIT_MISMATCH"),
            ('[{"exit_code":0,"stdout":"exit_code=1"}]', "r.json", "PROBE_RECEIPT_INVALID_JSON"),
            ('{"msg":"exit_code=0", broken', "r.txt", "INVALID_JSON"),
        ):
            with self.subTest(content=content), self.assertRaises(GateError) as exc:
                parse(content, receipt_name=name)
            self.assertEqual(exc.exception.code, code)
