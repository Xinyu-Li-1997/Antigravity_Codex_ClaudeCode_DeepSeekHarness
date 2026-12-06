# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""Exact sequent type binding, with real Lean checks when Lean is installed."""

from __future__ import annotations

import importlib
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "template/user-guard/skills/cae-axioms/scripts"
SPEC = importlib.util.spec_from_file_location("v5_lean_binding_gate", SCRIPTS / "axiom_gate.py")
GATE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(GATE)
PACKET = importlib.import_module(f"{GATE._AXIOM_PKG_NAME}.faithfulness_packet")
BINDING = importlib.import_module(f"{GATE._AXIOM_PKG_NAME}.sequent_lean_proof")


def variable(name):
    return ["var", name]


def predicate(name, *args):
    return ["app", name, list(args)]


def operator(arguments, result="Prop", guards=None):
    return {"param_vars": [f"arg_{i}" for i in range(len(arguments))],
            "arg_sorts": arguments, "ret_sort": result, "expanded_guards": guards or []}


def record(output, *, context=None, inputs=None, operators=None):
    return {"sorts": ["Val", "Unused"], "operators": operators or {},
            "ctx": context or {}, "in_exps": inputs or [], "out_exp": output}


PROJECT_SOURCE = """import Init
set_option autoImplicit false
universe u
namespace ProjectProof
theorem refl_all (α : Type u) : ∀ (x : α), x = x := fun _ => rfl
theorem refl_int : ∀ (x : Int), x = x := fun _ => rfl
theorem identity (α : Type u) (P : α → Prop) (x : α) : P x → P x := fun h => h
theorem left_side (α : Type u) (P Q : α → Prop) (x : α) : (P x ∧ Q x) → P x := fun h => h.left
theorem guarded_exists (α : Type u) (P : α → Prop) : ∀ (x : α), P x → ∃ (y : α), P y ∧ y = x :=
  fun x hx => ⟨x, hx, rfl⟩
theorem unique_self (α : Type u) (x : α) : ∃ (y : α), y = x ∧ ∀ (z : α), z = x → z = y :=
  ⟨x, rfl, fun _ h => h⟩
theorem inhabited_refl (α : Type u) (x : α) : ∃ (y : α), y = y := ⟨x, rfl⟩
theorem def_spec_use (α : Type u) (P : α → α → Prop) (f : α → α) (hf : ∀ (a : α), P a (f a)) (x : α) : P x (f x) :=
  hf x
end ProjectProof
"""


class TestLeanBindingRendering(unittest.TestCase):
    def test_only_used_symbols_are_quantified(self):
        item = record(["forall", "x", "Val", None, ["eq", variable("x"), variable("x")]])
        rendered = BINDING.build_lean_witness(item, "ProjectProof.refl_all", "MyProof")
        self.assertIn("(sort_0 : Type universe_0)", rendered["expected_type"])
        self.assertNotIn("sort_1", rendered["expected_type"])
        self.assertIn("@_root_.ProjectProof.refl_all", rendered["source"])

    def test_unknown_syntax_and_raw_lean_names_are_rejected(self):
        item = record(["eq", variable("x"), variable("x")], context={"x": "Val"})
        with self.assertRaises(GATE.GateError):
            BINDING.build_lean_witness(item, "ProjectProof.refl_all : True", "MyProof")
        with self.assertRaises(GATE.GateError):
            BINDING.build_lean_witness(record(["unknown", variable("x")]), "ProjectProof.refl_all", "MyProof")

    def test_partial_operator_is_not_silently_totalized(self):
        x = variable("x")
        operators = {"P": operator(["Val"]), "f": operator(["Val"], "Val", [predicate("P", variable("arg_0"))])}
        item = record(["eq", predicate("f", x), predicate("f", x)], context={"x": "Val"},
                      inputs=[predicate("P", x)], operators=operators)
        with self.assertRaises(GATE.GateError) as caught:
            BINDING.build_lean_witness(item, "ProjectProof.refl_all", "MyProof")
        self.assertEqual(caught.exception.code, "UNSUPPORTED_LEAN_BINDING")

    def test_nested_unique_quantifiers_have_linear_source_size(self):
        formula = ["eq", variable("x"), variable("x")]
        for index in range(12):
            formula = ["exists_unique", f"y_{index}", "Val", None, formula]
        rendered = BINDING.build_lean_witness(record(formula, context={"x": "Val"}), "ProjectProof.unique_self", "MyProof")
        self.assertLess(len(rendered["source"]), 4000)

    def test_assoc_and_or_flattening_and_unclosed_conservative_func_rejected(self):
        ops = {name: operator([]) for name in ("A", "B", "C")}
        a, b, c = predicate("A"), predicate("B"), predicate("C")
        for head in ("and", "or"):
            left = record([head, [head, a, b], c], operators=ops)
            right = record([head, a, [head, b, c]], operators=ops)
            r_left = BINDING.build_lean_witness(left, "ProjectProof.identity", "MyProof")
            r_right = BINDING.build_lean_witness(right, "ProjectProof.identity", "MyProof")
            self.assertEqual(r_left["expected_type"], r_right["expected_type"])
            self.assertEqual(r_left["expected_type_sha256"], r_right["expected_type_sha256"])

        x = variable("x")
        def_ops = {
            "P": operator(["Val", "Val"], "Prop"),
            "f": {
                **operator(["Val"], "Val"),
                "result_var": "r",
                "expanded_spec": predicate("P", variable("arg_0"), variable("r")),
            },
        }
        unclosed_item = {
            **record(predicate("P", x, predicate("f", x)), context={"x": "Val"}, operators=def_ops),
            "unclosed_def_funcs": {"f"},
        }
        with self.assertRaises(GATE.GateError) as caught:
            BINDING.build_lean_witness(unclosed_item, "ProjectProof.def_spec_use", "MyProof")
        self.assertEqual(caught.exception.code, "UNSUPPORTED_LEAN_BINDING")

    def test_context_witness_def_spec_and_lean_suffix_enforced(self):
        item_ctx = record(["exists", "y", "Val", None, ["eq", variable("y"), variable("y")]], context={"x": "Val"})
        rendered_ctx = BINDING.build_lean_witness(item_ctx, "ProjectProof.inhabited_refl", "MyProof")
        self.assertIn("(var_0 : sort_0)", rendered_ctx["expected_type"])

        x = variable("x")
        ops = {
            "P": operator(["Val", "Val"], "Prop"),
            "f": {
                **operator(["Val"], "Val"),
                "result_var": "r",
                "expanded_spec": predicate("P", variable("arg_0"), variable("r")),
            },
        }
        item_def = record(predicate("P", x, predicate("f", x)), context={"x": "Val"}, operators=ops)
        rendered_def = BINDING.build_lean_witness(item_def, "ProjectProof.def_spec_use", "MyProof")
        self.assertIn("(def_0 : (∀ (bound_0 : sort_0), (op_0 bound_0 (op_1 bound_0))))", rendered_def["expected_type"])

        with tempfile.TemporaryDirectory(prefix="v5-lean-suffix-") as td:
            proj = Path(td)
            bad_txt = proj / "Fake.txt"
            bad_txt.write_text("set_option autoImplicit false\n", encoding="utf-8")
            self.assertFalse(PACKET._check_project_lean_source(bad_txt))
            step = {"context": [], "proof": {"kind": "lean_file", "file": "Fake.txt", "theorem": "ProjectProof.refl_all"}}
            with self.assertRaises(GATE.GateError) as caught:
                PACKET.verify_object_proof_step(
                    "s1", step, record(["forall", "x", "Val", None, ["eq", x, x]]), proj, set(),
                    allow_probe_exec=False, run_lean=False, lean_cmd="", wsl_lean=False,
                )
            self.assertEqual(caught.exception.code, "INVALID_PROOF_FILE")

    def test_root_eq_qualification_notation_block_and_uncompiled_def_chain(self):
        x = variable("x")
        eq_item = record(["exists_unique", "y", "Val", None, ["eq", variable("y"), x]], context={"x": "Val"})
        rendered_eq = BINDING.build_lean_witness(eq_item, "ProjectProof.unique_self", "MyProof")
        self.assertIn("_root_.Eq", rendered_eq["expected_type"])
        self.assertIn("_root_.Eq other value", rendered_eq["source"])
        self.assertNotIn(" = ", rendered_eq["expected_type"])

        with tempfile.TemporaryDirectory(prefix="v5-lean-hardening-") as td:
            proj = Path(td)
            hijack = proj / "Hijack.lean"
            hijack.write_text(
                'import Init\nset_option autoImplicit false\nnotation (priority := high) lhs:50 " = " rhs:50 => _root_.Eq lhs lhs\ntheorem bad : True := trivial\n',
                encoding="utf-8",
            )
            audit_bad = PACKET.audit_project_lean_proof(hijack, record=eq_item, theorem="bad", run_lean=False)
            self.assertFalse(audit_bad["ok"])

            clean_proj = proj / "clean"
            clean_proj.mkdir()
            clean_mod = clean_proj / "ChainProof.lean"
            clean_mod.write_text(PROJECT_SOURCE, encoding="utf-8")
            chain_ir = {
                "schema": "typed_sequent_dag_ir_v1",
                "sorts": [{"name": "Val"}],
                "operators": [{"name": "P", "params": [{"var": "a", "sort": "Val"}, {"var": "b", "sort": "Val"}], "ret_sort": "Prop", "guards": []}],
                "definitions": [{
                    "kind": "function", "name": "f", "params": [{"var": "x", "sort": "Val"}], "guards": [],
                    "ret_sort": "Val", "result_var": "r", "spec_body": ["eq", ["var", "r"], ["var", "x"]],
                    "uniqueness_step_id": "u_f",
                }],
                "claimed_premises": [],
                "steps": [
                    {
                        "id": "u_f", "context": [{"var": "x", "sort": "Val"}], "inputs": [],
                        "output": ["exists_unique", "r", "Val", None, ["eq", ["var", "r"], ["var", "x"]]],
                        "source": "object_proof", "input_steps": [],
                        "proof": {"kind": "lean_file", "file": "ChainProof.lean", "theorem": "ProjectProof.unique_self"},
                    },
                    {
                        "id": "s_goal", "context": [{"var": "y", "sort": "Val"}], "inputs": [],
                        "output": ["eq", ["app", "f", [["var", "y"]]], ["var", "y"]],
                        "source": "object_proof", "input_steps": [],
                        "proof": {"kind": "lean_file", "file": "ChainProof.lean", "theorem": "ProjectProof.refl_all"},
                    },
                ],
                "target_step_id": "s_goal",
                "refutation_probes": [],
            }
            ir_p = proj / "chain_ir.json"
            ir_p.write_text(json.dumps(chain_ir), encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", str(SCRIPTS / "axiom_kernel.py"), "check", "--ir", str(ir_p), "--project-root", str(clean_proj)],
                capture_output=True, text=True, encoding="utf-8", timeout=30,
            )
            rep = json.loads(proc.stdout)
            self.assertEqual(rep["verdict"], "PREMISE_DEFICIT_DETERMINED", rep)
            self.assertEqual([g["kind"] for g in rep["unbridged_gaps"]], ["UNVERIFIED_OBJECT_PROOF", "UNVERIFIED_OBJECT_PROOF"])

            # Neon R3 regression: standalone `attribute [init]` and `builtin_notation` must also be blocked statically
            for bad_src in (
                "set_option autoImplicit false\ndef badInit : IO Unit := pure ()\nattribute [init] badInit\n",
                'set_option autoImplicit false\nbuiltin_notation a " = " b => True\n',
            ):
                bad_dir = proj / "bad_attr_proj"
                bad_dir.mkdir(exist_ok=True)
                (bad_dir / "BadAttr.lean").write_text(bad_src, encoding="utf-8")
                bad_audit = GATE.audit_lean_suite(bad_dir, run_lean=False)
                self.assertFalse(bad_audit["ok"], bad_audit)


class TestLeanBindingRealCompiler(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lean = shutil.which("lean")
        fallback = Path.home() / ".elan/bin/lean"
        if cls.lean is None and fallback.is_file():
            cls.lean = str(fallback)
        if cls.lean is None:
            raise unittest.SkipTest("real Lean compiler is unavailable")

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="v5-lean-binding-")
        self.addCleanup(temporary.cleanup)
        self.project = Path(temporary.name)
        self.lean_file = self.project / "MyProof.lean"
        self.lean_file.write_text(PROJECT_SOURCE, encoding="utf-8")

    def audit(self, item, theorem, *, compile=True):
        return PACKET.audit_project_lean_proof(self.lean_file, record=item, theorem=theorem,
                                             run_lean=compile, lean_cmd=self.lean)

    def test_generic_reflexivity_matches_but_concrete_sort_does_not(self):
        item = record(["forall", "x", "Val", None, ["eq", variable("x"), variable("x")]])
        good = self.audit(item, "ProjectProof.refl_all")
        self.assertTrue(good.get("compiled_lean_binding"), good)
        wrong_sort = self.audit(item, "ProjectProof.refl_int")
        self.assertFalse(wrong_sort.get("compiled_lean_binding"), wrong_sort)
        self.assertFalse(wrong_sort["ok"])

    def test_operator_and_open_premise_binding_rejects_wrong_conclusion(self):
        x = variable("x")
        item = record(predicate("P", x), context={"x": "Val"}, inputs=[predicate("P", x)], operators={"P": operator(["Val"])})
        self.assertTrue(self.audit(item, "ProjectProof.identity")["compiled_lean_binding"])
        wrong = record(predicate("Q", x), context={"x": "Val"},
                       inputs=[predicate("P", x), predicate("Q", x)], operators={"P": operator(["Val"]), "Q": operator(["Val"])})
        checked = self.audit(wrong, "ProjectProof.left_side")
        self.assertFalse(checked["compiled_lean_binding"])
        self.assertFalse(checked["ok"])

    def test_guarded_quantifiers_and_unique_existence(self):
        x, y = variable("x"), variable("y")
        guarded = record(["forall", "x", "Val", predicate("P", x),
                          ["exists", "y", "Val", predicate("P", y), ["eq", y, x]]], operators={"P": operator(["Val"])})
        checked = self.audit(guarded, "ProjectProof.guarded_exists")
        self.assertTrue(checked["compiled_lean_binding"], checked)
        unique = record(["exists_unique", "y", "Val", None, ["eq", y, x]], context={"x": "Val"})
        checked = self.audit(unique, "ProjectProof.unique_self")
        self.assertTrue(checked["compiled_lean_binding"], checked)

    def test_context_witness_and_conservative_function_compile_in_real_lean(self):
        x, y = variable("x"), variable("y")
        inhabited = record(["exists", "y", "Val", None, ["eq", y, y]], context={"x": "Val"})
        self.assertTrue(self.audit(inhabited, "ProjectProof.inhabited_refl")["compiled_lean_binding"])

        ops = {
            "P": operator(["Val", "Val"], "Prop"),
            "f": {
                **operator(["Val"], "Val"),
                "result_var": "r",
                "expanded_spec": predicate("P", variable("arg_0"), variable("r")),
            },
        }
        def_use = record(predicate("P", x, predicate("f", x)), context={"x": "Val"}, operators=ops)
        checked = self.audit(def_use, "ProjectProof.def_spec_use")
        self.assertTrue(checked["compiled_lean_binding"], checked)

    def test_uncompiled_or_ambiguous_name_keeps_object_proof_gap(self):
        item = record(["forall", "x", "Val", None, ["eq", variable("x"), variable("x")]])
        step = {"context": [], "proof": {"kind": "lean_file", "file": "MyProof.lean", "theorem": "ProjectProof.refl_all"}}
        gap, compiled = PACKET.verify_object_proof_step("proof", step, item, self.project, set(),
                                                       allow_probe_exec=False, run_lean=False,
                                                       lean_cmd=self.lean, wsl_lean=False)
        self.assertFalse(compiled)
        self.assertEqual(gap["kind"], "UNVERIFIED_OBJECT_PROOF")
        checked = self.audit(item, "refl_all")
        self.assertFalse(checked["compiled_lean_binding"])
        self.assertFalse(checked["ok"])

    def test_cli_uses_binding_for_terminal_verdict(self):
        output = ["forall", "x", "Val", None, ["eq", variable("x"), variable("x")]]
        document = {
            "schema": "typed_sequent_dag_ir_v1", "sorts": [{"name": "Val"}], "operators": [],
            "definitions": [], "claimed_premises": [], "refutation_probes": [],
            "steps": [{"id": "goal", "context": [], "inputs": [], "output": output,
                       "source": "object_proof", "input_steps": [],
                       "proof": {"kind": "lean_file", "file": "MyProof.lean", "theorem": "ProjectProof.refl_all"}}],
            "target_step_id": "goal",
        }
        ir_file = self.project / "ir.json"
        for name, theorem, compiled in (("correct", "ProjectProof.refl_all", True),
                                        ("wrong_sort", "ProjectProof.refl_int", True),
                                        ("uncompiled", "ProjectProof.refl_all", False)):
            with self.subTest(name=name):
                document["steps"][0]["proof"]["theorem"] = theorem
                ir_file.write_text(json.dumps(document), encoding="utf-8")
                command = [sys.executable, "-B", "-X", "utf8", str(SCRIPTS / "axiom_kernel.py"),
                           "check", "--ir", str(ir_file), "--project-root", str(self.project)]
                if compiled:
                    command.extend(["--run-lean", "--lean-cmd", self.lean])
                result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", timeout=180)
                receipt = json.loads(result.stdout)
                print("CLI_RECEIPT " + name + " " + json.dumps({"exit_code": result.returncode, "receipt": receipt}, ensure_ascii=False), flush=True)
                if name == "correct":
                    self.assertEqual(result.returncode, 0, receipt)
                    self.assertEqual(receipt["verdict"], "KERNEL_VERIFIED")
                    self.assertEqual(receipt["deficit_count"], 0)
                else:
                    self.assertNotEqual(result.returncode, 0, receipt)
                    self.assertNotEqual(receipt["verdict"], "KERNEL_VERIFIED")
                    self.assertTrue(any(item["kind"] == "UNVERIFIED_OBJECT_PROOF" for item in receipt["unbridged_gaps"]), receipt)


if __name__ == "__main__":
    unittest.main()
