# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""声明式有限解释的正证、反例、类型和资源边界回归。"""

from __future__ import annotations

import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "template/user-guard/skills/cae-axioms/scripts"
DEFAULT_MODEL = object()
sys.path.insert(0, str(SCRIPTS))
from _axiom_lib.contract import GateError
from _axiom_lib import finite_model
from _axiom_lib.faithfulness_packet import (
    export_faithfulness_packet, run_isolated_py_probe, verify_object_proof_step, verify_refutation_probes,
)


class FiniteModelTests(unittest.TestCase):
    def setUp(self):
        self.signature = {"P": {"param_vars": ["x"], "arg_sorts": ["Val"],
                                "ret_sort": "Prop", "expanded_guards": []}}
        self.model = {"domains": {"Val": [0, 1]}, "operators": {
            "P": {"table": [{"args": [0], "value": True}, {"args": [1], "value": True}]}}}
        self.rec = {"sorts": ["Val"], "operators": self.signature, "ctx": {}, "in_exps": [],
                    "out_exp": ["forall", "x", "Val", None, ["app", "P", [["var", "x"]]]]}

    def validate(self, model=DEFAULT_MODEL, signature=None):
        return finite_model.validate_finite_model(self.model if model is DEFAULT_MODEL else model,
            sorts=["Val"], operators=self.signature if signature is None else signature)

    def proof(self, rec, proof=None, allow=True):
        return verify_object_proof_step("goal", {"context": [], "proof": proof or {"kind": "finite_model"}},
            rec, Path.cwd(), set(), allow_probe_exec=allow, run_lean=False, lean_cmd="", wsl_lean=False)

    def test_explicit_model_positive_and_full_quantifier_domain(self):
        rec = {**self.rec, "finite_model": self.model}
        gap, compiled = self.proof(rec)
        self.assertIsNone(gap)
        self.assertFalse(compiled)
        verified = rec["finite_model_verification"]
        self.assertTrue(verified["positive_verified"])
        self.assertEqual(verified["scope"], "declared_finite_model")
        self.assertEqual(verified["domain_sizes"], {"Val": 2})
        self.model["operators"]["P"]["table"][1]["value"] = False
        gap, _ = self.proof({**self.rec, "finite_model": self.model})
        self.assertEqual(gap["kind"], "FINITE_MODEL_COUNTEREXAMPLE")

    def test_single_model_cannot_prove_unbound_sort_statement(self):
        gap, compiled = self.proof(self.rec)
        self.assertEqual(gap["kind"], "MISSING_FINITE_MODEL_BINDING")
        gap, _ = self.proof(self.rec, {"kind": "finite_model", "finite_model": self.model})
        self.assertEqual(gap["kind"], "MISSING_FINITE_MODEL_BINDING")
        self.assertFalse(compiled)

    def test_domain_and_operator_table_schema_is_complete_and_typed(self):
        variants = []
        model = copy.deepcopy(self.model); model["domains"]["Val"] = []; variants.append(model)
        model = copy.deepcopy(self.model); model["domains"]["Val"] = [0, 0]; variants.append(model)
        model = copy.deepcopy(self.model); model["operators"]["P"]["table"].pop(); variants.append(model)
        model = copy.deepcopy(self.model); model["operators"]["P"]["table"][1]["args"] = [0]; variants.append(model)
        model = copy.deepcopy(self.model); model["operators"]["P"]["table"][0]["value"] = 1; variants.append(model)
        model = copy.deepcopy(self.model); model["operators"]["P"]["table"][0]["args"] = [False]; variants.append(model)
        model = copy.deepcopy(self.model); model["operators"]["extra"] = {"table": []}; variants.append(model)
        model = copy.deepcopy(self.model); model["falsified_count"] = 0; variants.append(model)
        for index, value in enumerate([{}, None, *variants]):
            with self.subTest(index=index), self.assertRaises(GateError):
                self.validate(value)

    def test_model_hash_ignores_listing_order_but_preserves_values(self):
        first = self.validate()["model_sha256"]
        permuted = copy.deepcopy(self.model)
        permuted["domains"]["Val"].reverse()
        permuted["operators"]["P"]["table"].reverse()
        self.assertEqual(first, self.validate(permuted)["model_sha256"])
        permuted["operators"]["P"]["table"][0]["value"] = False
        self.assertNotEqual(first, self.validate(permuted)["model_sha256"])

    def test_countermodel_checks_premises_output_and_assignment(self):
        signature = {**self.signature, "Q": copy.deepcopy(self.signature["P"])}
        model = copy.deepcopy(self.model)
        model["operators"]["Q"] = {"table": [{"args": [0], "value": False}, {"args": [1], "value": True}]}
        rec = {**self.rec, "operators": signature, "ctx": {"x": "Val"},
               "in_exps": [["app", "P", [["var", "x"]]]], "out_exp": ["app", "Q", [["var", "x"]]]}
        diagnostics = []
        probe = {"target_step_id": "goal", "finite_model": model, "assignment": {"x": 0}}
        result = verify_refutation_probes([probe], {"goal": {}}, Path.cwd(), allow_probe_exec=False,
                                         step_records={"goal": rec}, diagnostics=diagnostics)
        self.assertEqual(result["goal"]["witness"], {"x": 0})
        self.assertEqual(diagnostics, [])
        probe["assignment"] = {"x": 1}
        self.assertEqual(verify_refutation_probes([probe], {"goal": {}}, Path.cwd(), allow_probe_exec=True,
                         step_records={"goal": rec}, diagnostics=diagnostics), {})
        self.assertEqual(diagnostics[-1]["kind"], "COUNTERMODEL_NOT_VERIFIED")
        model["operators"]["P"]["table"][0]["value"] = False
        probe["assignment"] = {"x": 0}
        self.assertEqual(verify_refutation_probes([probe], {"goal": {}}, Path.cwd(), allow_probe_exec=False,
                         step_records={"goal": rec}), {})
        for assignment in [{}, {"x": 2}, {"x": True}, {"x": 0, "extra": 0}]:
            with self.subTest(assignment=assignment), self.assertRaises(GateError):
                finite_model.evaluate_finite_sequent(model, rec, assignment=assignment)

    def test_countermodel_must_match_explicit_target_interpretation(self):
        rec = {**self.rec, "finite_model": copy.deepcopy(self.model)}
        self.model["operators"]["P"]["table"][1]["value"] = False
        probe = {"target_step_id": "goal", "finite_model": self.model, "assignment": {}}
        with self.assertRaises(GateError) as failure:
            verify_refutation_probes([probe], {"goal": {}}, Path.cwd(), allow_probe_exec=False,
                                     step_records={"goal": rec})
        self.assertEqual(failure.exception.code, "COUNTERMODEL_SEMANTICS_MISMATCH")

    def test_vacuous_positive_is_retained_as_a_gap(self):
        model = copy.deepcopy(self.model)
        for row in model["operators"]["P"]["table"]:
            row["value"] = False
        rec = {**self.rec, "ctx": {"x": "Val"}, "in_exps": [["app", "P", [["var", "x"]]]],
               "finite_model": model, "out_exp": ["eq", ["var", "x"], ["var", "x"]]}
        gap, _ = self.proof(rec)
        self.assertEqual(gap["kind"], "FINITE_MODEL_VACUOUS")
        rec = {**self.rec, "finite_model": model,
               "out_exp": ["forall", "x", "Val", ["app", "P", [["var", "x"]]],
                           ["eq", ["var", "x"], ["var", "x"]]]}
        gap, _ = self.proof(rec)
        self.assertEqual(gap["kind"], "FINITE_MODEL_VACUOUS")

        # 空守卫下全称式空真，但其否定有真正的反例。
        negative = {**rec, "out_exp": ["not", rec["out_exp"]]}
        gap, _ = self.proof(negative)
        self.assertEqual(gap["kind"], "FINITE_MODEL_COUNTEREXAMPLE")

    def test_declared_assumption_and_target_countermodel_scopes(self):
        """记录冻结核的诊断差异，前提取假不能推翻条件结论。"""
        from _axiom_lib.sequent_kernel import evaluate_sequent_ir
        p = ["app","P",[]]
        model = {"domains":{"D":[0]}, "operators":{"P":{"table":[{"args":[],"value":False}]}}}
        ir = {"schema":"typed_sequent_dag_ir_v1","sorts":[{"name":"D"}],
              "operators":[{"name":"P","params":[],"ret_sort":"Prop"}],
              "claimed_premises":[{"context":[],"formula":p}],
              "steps":[{"id":"h","source":"open_premise","output":p},
                       {"id":"t","source":"standard_sig","rule":"id","input_steps":["h"],
                        "inputs":[p],"output":p}], "target_step_id":"t"}
        for where in (None,"h","t"):
            probes = [] if where is None else [{"target_step_id":where,"assignment":{},"finite_model":model}]
            result = evaluate_sequent_ir(dict(ir,refutation_probes=probes), ROOT)
            self.assertNotEqual(result["verdict"],"REFUTED_BY_COUNTERMODEL")
            if where != "h":
                self.assertEqual(result["verdict"],"GRAPH_TYPECHECKED_UNCOMPILED")
            else:
                # 仅锁定现有诊断，不把它作为前提已被证明或最终命题为假的判据。
                self.assertEqual(result["verdict"],"REFUTED_DEPENDENCY")
                self.assertEqual([r["step_id"] for r in result["refuted_steps"]], ["h"])

    def test_exists_unique_and_capture_scopes(self):
        self.model["operators"]["P"]["table"][1]["value"] = False
        for quantifier in ["exists", "exists_unique"]:
            rec = {**self.rec, "out_exp": [quantifier, "x", "Val", None, ["app", "P", [["var", "x"]]]]}
            self.assertTrue(finite_model.evaluate_finite_sequent(self.model, rec, exhaustive=True)["positive_verified"])
        rec = {**self.rec, "out_exp": ["forall", "x", "Val", None,
                ["exists", "x", "Val", None, ["app", "P", [["var", "x"]]]]]}
        self.assertTrue(finite_model.evaluate_finite_sequent(self.model, rec, exhaustive=True)["positive_verified"])
        self.model["operators"]["P"]["table"][1]["value"] = True
        rec["out_exp"] = ["exists_unique", "x", "Val", None, ["app", "P", [["var", "x"]]]]
        self.assertFalse(finite_model.evaluate_finite_sequent(self.model, rec, exhaustive=True)["positive_verified"])

    def test_conservative_function_interpretation_must_satisfy_unique_spec(self):
        signature = {**self.signature, "pick": {"param_vars": [], "arg_sorts": [], "ret_sort": "Val",
            "expanded_guards": [], "result_var": "r", "expanded_spec": ["app", "P", [["var", "r"]]]}}
        self.model["operators"]["P"]["table"][1]["value"] = False
        self.model["operators"]["pick"] = {"table": [{"args": [], "value": 0}]}
        self.validate(self.model, signature)
        self.model["operators"]["pick"]["table"][0]["value"] = 1
        with self.assertRaises(GateError):
            self.validate(self.model, signature)

    def test_guarded_operator_and_work_limits(self):
        signature = {**self.signature, "f": {"param_vars": ["x"], "arg_sorts": ["Val"], "ret_sort": "Val",
            "expanded_guards": [["app", "P", [["var", "x"]]]]}}
        model = copy.deepcopy(self.model)
        model["operators"]["P"]["table"][1]["value"] = False
        model["operators"]["f"] = {"table": [{"args": [0], "value": 0}, {"args": [1], "value": 1}]}
        rec = {**self.rec, "operators": signature, "ctx": {"x": "Val"},
               "in_exps": [["app", "P", [["var", "x"]]]],
               "out_exp": ["eq", ["app", "f", [["var", "x"]]], ["var", "x"]]}
        self.assertTrue(finite_model.evaluate_finite_sequent(model, rec, exhaustive=True)["positive_verified"])
        with self.assertRaises(GateError):
            finite_model.evaluate_finite_sequent(model, {**rec, "in_exps": []}, assignment={"x": 1})
        with mock.patch.object(finite_model, "MAX_EVALUATION_STEPS", 5), self.assertRaises(GateError) as failure:
            finite_model.evaluate_finite_sequent(self.model, self.rec, exhaustive=True)
        self.assertEqual(failure.exception.code, "FINITE_MODEL_BUDGET_EXCEEDED")

    def test_legacy_scripts_never_execute_or_receive_proof_effect(self):
        legacy = {"kind": "finite_exhaustive_probe", "script": "legacy.py", "claimed_domain": [0, 1]}
        with mock.patch("subprocess.run", side_effect=AssertionError("external execution forbidden")):
            for flag in [False, True]:
                gap, compiled = self.proof(self.rec, legacy, allow=flag)
                self.assertEqual(gap["kind"], "UNTRUSTED_SCRIPT_PROOF")
                self.assertFalse(compiled)
                diagnostics = []
                result = verify_refutation_probes([{"target_step_id": "goal", "script": "legacy.py"}],
                    {"goal": {}}, Path.cwd(), allow_probe_exec=flag, step_records={"goal": self.rec}, diagnostics=diagnostics)
                self.assertEqual(result, {})
                self.assertEqual(diagnostics[0]["kind"], "UNTRUSTED_SCRIPT_REFUTATION")
            with self.assertRaises(GateError) as failure:
                run_isolated_py_probe(Path("legacy.py"), Path.cwd())
            self.assertEqual(failure.exception.code, "SCRIPT_EXECUTION_DISABLED")

    def test_disjunction_order_invariance_and_counterexample_beats_vacuous(self):
        model = copy.deepcopy(self.model)
        for row in model["operators"]["P"]["table"]:
            row["value"] = False
        empty_all = ["forall", "x", "Val", ["app", "P", [["var", "x"]]], ["eq", ["var", "x"], ["var", "x"]]]
        taut = ["forall", "x", "Val", None, ["eq", ["var", "x"], ["var", "x"]]]
        r_left = finite_model.evaluate_finite_sequent(model, {**self.rec, "out_exp": ["or", taut, empty_all]}, exhaustive=True)
        r_right = finite_model.evaluate_finite_sequent(model, {**self.rec, "out_exp": ["or", empty_all, taut]}, exhaustive=True)
        self.assertTrue(r_left["vacuous"])
        self.assertTrue(r_right["vacuous"])
        self.assertEqual(r_left["positive_verified"], r_right["positive_verified"])
        self.assertFalse(r_left["positive_verified"])

        # U ⊢ F where U is vacuously true and F is false must classify as COUNTEREXAMPLE, not VACUOUS
        rec_uf = {**self.rec, "finite_model": model, "in_exps": [empty_all], "out_exp": ["app", "P", [["var", "z"]]], "ctx": {"z": "Val"}}
        gap, _ = self.proof(rec_uf)
        self.assertEqual(gap["kind"], "FINITE_MODEL_COUNTEREXAMPLE")

    def test_public_packet_preserves_model_scope_and_omits_counterexample(self):
        with tempfile.TemporaryDirectory(prefix="finite-model-") as directory:
            root = Path(directory); project = root / "project"; project.mkdir()
            ir = {"schema": "typed_sequent_dag_ir_v1", "finite_model": self.model,
                  "sorts": [{"name": "Val"}], "source_files": [],
                  "operators": [{"name": "P", "params": [{"var": "x", "sort": "Val"}], "ret_sort": "Prop"}],
                  "steps": [{"id": "goal", "source": "object_proof", "output": self.rec["out_exp"],
                             "proof": {"kind": "finite_model"}}],
                  "target_step_id": "goal",
                  "refutation_probes": [{"target_step_id": "goal", "finite_model": self.model, "assignment": {}}]}
            source = root / "ir.json"; source.write_text(json.dumps(ir), encoding="utf-8")
            export_faithfulness_packet(source, project, root / "packet")
            public = json.loads((root / "packet/ir_public_view.json").read_text(encoding="utf-8"))
            self.assertEqual(public["finite_model"], self.model)
            self.assertNotIn("refutation_probes", public)


if __name__ == "__main__":
    unittest.main()
