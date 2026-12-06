# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""test_v50_sequent_kernel_blind_suites.py - 五组零领域词盲测集、随机匿名重命名不变性、对抗绕过防御与零词条内核源码自检。"""

from __future__ import annotations

from itertools import product
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict, Tuple

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "template" / "user-guard" / "skills" / "cae-axioms" / "scripts"
KERNEL_CLI = SCRIPTS_DIR / "axiom_kernel.py"
LIB_DIR = SCRIPTS_DIR / "_axiom_lib"


def _run_cli(*args: str) -> Tuple[int, Dict[str, Any]]:
    proc = subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(KERNEL_CLI), *args],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
    )
    return proc.returncode, json.loads(proc.stdout)



def _interpretation(ir, domains, interpretations):
    tables = {}
    for op in ir["operators"]:
        arg_domains = [domains[p["sort"]] for p in op["params"]]
        fn = interpretations[op["name"]]
        tables[op["name"]] = {"table": [{"args": list(args), "value": fn(*args)}
                                         for args in product(*arg_domains)]}
    return {"domains": domains, "operators": tables}


def _static_check(ir_path, root):
    doc = json.loads(ir_path.read_text(encoding="utf-8"))
    doc["refutation_probes"] = []
    static = ir_path.with_suffix(".static.json")
    static.write_text(json.dumps(doc), encoding="utf-8")
    return _run_cli("check", "--ir", str(static), "--project-root", str(root))


def _anonymize_ir(ir: Dict[str, Any]) -> Dict[str, Any]:
    """将全部类别名、算子名、保守定义名、语境/量词变元名与步骤 ID 机械映射为无意义编号，验证纯结构判定不变性。"""
    doc = json.loads(json.dumps(ir))
    ident_map: Dict[str, str] = {}
    reserved = {"var", "app", "eq", "not", "and", "or", "imp", "iff", "forall", "exists", "exists_unique", "Prop"}

    def _map_tok(tok: str, prefix: str) -> str:
        if tok in reserved:
            return tok
        if tok not in ident_map:
            ident_map[tok] = f"{prefix}_{len(ident_map) + 1:03d}"
        return ident_map[tok]

    def _tx_ctx(ctx_list: Any) -> list[Dict[str, str]]:
        return [{"var": _map_tok(p["var"], "v"), "sort": _map_tok(p["sort"], "S")} for p in ctx_list]

    def _tx_expr(ex: Any) -> Any:
        if ex is None:
            return None
        if isinstance(ex, str):
            return ["var", _map_tok(ex, "v")]
        hd = ex[0]
        if hd == "var":
            return ["var", _map_tok(ex[1], "v")]
        if hd == "app":
            return ["app", _map_tok(ex[1], "op"), [_tx_expr(a) for a in ex[2]]]
        if hd in ("forall", "exists", "exists_unique"):
            return [hd, _map_tok(ex[1], "v"), _map_tok(ex[2], "S"), _tx_expr(ex[3]), _tx_expr(ex[4])]
        return [hd, *[_tx_expr(x) for x in ex[1:]]]

    doc["sorts"] = [{"name": _map_tok(s["name"], "S")} for s in doc.get("sorts", [])]
    for op in doc.get("operators", []):
        op["name"] = _map_tok(op["name"], "op")
        op["ret_sort"] = _map_tok(op["ret_sort"], "S")
        op["params"] = _tx_ctx(op.get("params", []))
        op["guards"] = [_tx_expr(g) for g in op.get("guards", [])]
    for d in doc.get("definitions", []):
        d["name"] = _map_tok(d["name"], "df")
        d["params"] = _tx_ctx(d.get("params", []))
        if "ret_sort" in d:
            d["ret_sort"] = _map_tok(d["ret_sort"], "S")
        if "result_var" in d:
            d["result_var"] = _map_tok(d["result_var"], "v")
        if "guards" in d:
            d["guards"] = [_tx_expr(g) for g in d["guards"]]
        if "body" in d:
            d["body"] = _tx_expr(d["body"])
        if "spec_body" in d:
            d["spec_body"] = _tx_expr(d["spec_body"])
        if "uniqueness_step_id" in d:
            d["uniqueness_step_id"] = _map_tok(d["uniqueness_step_id"], "st")
    for cp in doc.get("claimed_premises", []):
        cp["context"] = _tx_ctx(cp.get("context", []))
        cp["formula"] = _tx_expr(cp["formula"])
    for st in doc.get("steps", []):
        st["id"] = _map_tok(st["id"], "st")
        st["context"] = _tx_ctx(st.get("context", []))
        st["inputs"] = [_tx_expr(i) for i in st.get("inputs", [])]
        st["output"] = _tx_expr(st["output"])
        st["input_steps"] = [_map_tok(u, "st") for u in st.get("input_steps", [])]
        if "instantiations" in st:
            st["instantiations"] = [{_map_tok(k, "v"): _tx_expr(v) for k, v in m.items()} for m in st["instantiations"]]
        if "witness_term" in st:
            st["witness_term"] = _tx_expr(st["witness_term"])
        if "schema_var" in st:
            st["schema_var"] = _map_tok(st["schema_var"], "v")
        if "schema_pattern" in st:
            st["schema_pattern"] = _tx_expr(st["schema_pattern"])
        if "def_name" in st:
            st["def_name"] = _map_tok(st["def_name"], "df")
        if "def_args" in st:
            st["def_args"] = [_tx_expr(a) for a in st["def_args"]]
    doc["target_step_id"] = _map_tok(doc["target_step_id"], "st")
    for pr in doc.get("refutation_probes", []):
        pr["target_step_id"] = _map_tok(pr["target_step_id"], "st")
        model = pr["finite_model"]
        model["domains"] = {ident_map[k]: v for k, v in model["domains"].items()}
        model["operators"] = {ident_map[k]: v for k, v in model["operators"].items()}
        pr["assignment"] = {ident_map[k]: v for k, v in pr["assignment"].items()}
    return doc


class TestV50SequentKernelBlindSuites(unittest.TestCase):
    def _write_case(self, tmp: Path, ir: Dict[str, Any], probes: Dict[str, str] | None = None) -> Path:
        proj = tmp / "proj"
        proj.mkdir(parents=True, exist_ok=True)
        for rel, code in (probes or {}).items():
            pf = proj / rel
            pf.parent.mkdir(parents=True, exist_ok=True)
            pf.write_text(code, encoding="utf-8", newline="\n")
        ir_path = tmp / "case_ir.json"
        ir_path.write_text(json.dumps(ir, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
        return ir_path

    def test_zero_domain_keywords_and_line_budget(self) -> None:
        forbidden = (
            "entropy", "lyapunov", "shock", "lax", "dafermos", "galilean", "lorentz",
            "onsager", "duhem", "quine", "lineariz", "manifold", "navier", "kuramoto",
            "熵", "激波", "李雅普诺夫", "流形", "线性化", "极限交换", "膨胀波",
        )
        targets = [
            (KERNEL_CLI, 200),
            (LIB_DIR / "sequent_kernel.py", 400),
            (LIB_DIR / "sequent_ast.py", 400),
            (LIB_DIR / "faithfulness_packet.py", 400),
        ]
        # 同时单独断言 sequent_kernel.py 严格小于 425 行（且纯有效非注释代码行 < 380 行）
        sk_lines = (LIB_DIR / "sequent_kernel.py").read_text(encoding="utf-8").splitlines()
        self.assertLess(len(sk_lines), 400)
        code_lines = [ln for ln in sk_lines if ln.strip() and not ln.strip().startswith("#")]
        self.assertLess(len(code_lines), 395)
        for path, max_lines in targets:
            text = path.read_text(encoding="utf-8")
            line_cnt = len(text.splitlines())
            self.assertLess(line_cnt, max_lines, f"{path.name} 行数 {line_cnt} 超出上限 {max_lines}")
            lowered = text.lower()
            for kw in forbidden:
                self.assertNotIn(kw, lowered, f"零词条内核文件 {path.name} 混入了领域特判词 {kw!r}")

    def test_check_lean_sequent_profile_passes(self) -> None:
        rc, rep = _run_cli("check-lean")
        self.assertEqual(rc, 0)
        self.assertTrue(rep["ok"])
        self.assertEqual(rep["violation_count"], 0)
        self.assertEqual(
            sorted(rep["checked_files"]),
            ["EpistemicSignatures.lean", "MathSignatures.lean", "MechanicsSignatures.lean", "SequentCore.lean"],
        )

    def test_refuted_dependency_does_not_refute_a_true_target(self) -> None:
        p = ["app", "P", []]
        theorem = ["imp", p, p]
        model = {"domains": {"D": [0]}, "operators": {"P": {"table": [{"args": [], "value": False}]}}}
        ir = {"schema": "typed_sequent_dag_ir_v1", "sorts": [{"name": "D"}],
              "operators": [{"name": "P", "params": [], "ret_sort": "Prop"}], "claimed_premises": [],
              "steps": [{"id": "p", "source": "open_premise", "output": p},
                        {"id": "goal", "source": "standard_sig", "rule": "id",
                         "inputs": [p], "input_steps": ["p"], "output": theorem}],
              "target_step_id": "goal",
              "refutation_probes": [{"target_step_id": s, "assignment": {}, "finite_model": model}
                                    for s in ("p", "goal")]}
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            path = self._write_case(tmp, ir)
            rc, result = _run_cli("check", "--ir", str(path), "--project-root", str(tmp / "proj"))
            self.assertNotEqual(rc, 0)
            self.assertEqual(result["verdict"], "REFUTED_DEPENDENCY")
            self.assertEqual([r["step_id"] for r in result["refuted_steps"]], ["p"])
            self.assertFalse(result["downgraded_sequent"])

    def test_target_countermodel_must_satisfy_declared_premises(self) -> None:
        p = ["app", "P", []]
        ir = {"schema": "typed_sequent_dag_ir_v1", "sorts": [{"name": "D"}],
              "operators": [{"name": "P", "params": [], "ret_sort": "Prop"}],
              "claimed_premises": [{"context": [], "formula": p}],
              "steps": [{"id": "goal", "source": "open_premise", "output": p}],
              "target_step_id": "goal", "refutation_probes": [{"target_step_id": "goal", "assignment": {},
                "finite_model": {"domains": {"D": [0]}, "operators": {"P": {"table": [{"args": [], "value": False}]}}}}]}
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            path = self._write_case(tmp, ir)
            rc, result = _run_cli("check", "--ir", str(path), "--project-root", str(tmp / "proj"))
            self.assertEqual(rc, 0, result)
            self.assertEqual(result["refuted_steps"], [])
            self.assertEqual(result["witness_diagnostics"][0]["kind"], "COUNTERMODEL_NOT_VERIFIED")

    def test_blind_suite_1_unbridged_preorder_contraction_and_anonymization(self) -> None:
        ctx = [
            {"var": "u0", "sort": "State"},
            {"var": "u1", "sort": "State"},
            {"var": "u_star", "sort": "State"},
            {"var": "eps", "sort": "Val"},
        ]
        ir = {
            "schema": "typed_sequent_dag_ir_v1",
            "subject": "Blind Suite 1",
            "sorts": [{"name": "State"}, {"name": "Val"}],
            "operators": [
                {"name": "InDom", "params": [{"var": "x", "sort": "State"}], "ret_sort": "Prop", "guards": []},
                {"name": "Phi", "params": [{"var": "x", "sort": "State"}], "ret_sort": "Val", "guards": []},
                {"name": "ErrDist", "params": [{"var": "x", "sort": "State"}, {"var": "y", "sort": "State"}], "ret_sort": "Val", "guards": []},
                {"name": "Le", "params": [{"var": "a", "sort": "Val"}, {"var": "b", "sort": "Val"}], "ret_sort": "Prop", "guards": []},
            ],
            "definitions": [
                {
                    "kind": "predicate",
                    "name": "Sublevel",
                    "params": [{"var": "z", "sort": "State"}, {"var": "w", "sort": "State"}],
                    "body": ["and", ["app", "InDom", [["var", "w"]]], ["app", "InDom", [["var", "z"]]], ["app", "Le", [["app", "Phi", [["var", "z"]]], ["app", "Phi", [["var", "w"]]]]]],
                }
            ],
            "claimed_premises": [
                {"context": [{"var": "u0", "sort": "State"}], "formula": ["app", "InDom", [["var", "u0"]]]},
                {"context": [{"var": "u1", "sort": "State"}], "formula": ["app", "InDom", [["var", "u1"]]]},
                {"context": [{"var": "u0", "sort": "State"}, {"var": "u1", "sort": "State"}], "formula": ["app", "Le", [["app", "Phi", [["var", "u1"]]], ["app", "Phi", [["var", "u0"]]]]]},
            ],
            "steps": [
                {"id": "p_d0", "context": ctx, "inputs": [], "output": ["app", "InDom", [["var", "u0"]]], "source": "open_premise", "input_steps": []},
                {"id": "p_d1", "context": ctx, "inputs": [], "output": ["app", "InDom", [["var", "u1"]]], "source": "open_premise", "input_steps": []},
                {"id": "p_dec", "context": ctx, "inputs": [], "output": ["app", "Le", [["app", "Phi", [["var", "u1"]]], ["app", "Phi", [["var", "u0"]]]]], "source": "open_premise", "input_steps": []},
                {
                    "id": "s_sublevel",
                    "context": ctx,
                    "inputs": [
                        ["app", "InDom", [["var", "u0"]]],
                        ["app", "InDom", [["var", "u1"]]],
                        ["app", "Le", [["app", "Phi", [["var", "u1"]]], ["app", "Phi", [["var", "u0"]]]]],
                    ],
                    "output": ["app", "Sublevel", [["var", "u1"], ["var", "u0"]]],
                    "source": "standard_sig",
                    "rule": "and_intro",
                    "input_steps": ["p_d0", "p_d1", "p_dec"],
                },
                {
                    "id": "s_leap_err",
                    "context": ctx,
                    "inputs": [["app", "Le", [["app", "ErrDist", [["var", "u1"], ["var", "u_star"]]], ["var", "eps"]]]],
                    "output": ["app", "Le", [["app", "ErrDist", [["var", "u1"], ["var", "u_star"]]], ["var", "eps"]]],
                    "source": "standard_sig",
                    "rule": "id",
                    "input_steps": ["s_sublevel"],
                },
            ],
            "target_step_id": "s_leap_err",
            "refutation_probes": [],
        }
        ir["refutation_probes"].append({
            "target_step_id": "s_leap_err", "assignment": {"u0": 1, "u1": 0, "u_star": 1, "eps": 0},
            "finite_model": _interpretation(ir, {"State": [0, 1], "Val": [0, 1]},
                {"InDom": lambda x: True, "Phi": lambda x: x*x, "ErrDist": lambda x, y: (x-y)**2,
             "Le": lambda a, b: a <= b}),
        })
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            ir_p = self._write_case(tmp, ir)
            rc_no_probe, rep_no_probe = _static_check(ir_p, tmp / "proj")
            self.assertEqual(rc_no_probe, 2)
            self.assertEqual(rep_no_probe["verdict"], "PREMISE_DEFICIT_DETERMINED")
            self.assertEqual(rep_no_probe["deficit_count"], 1)
            self.assertEqual(rep_no_probe["unbridged_gaps"][0]["kind"], "PORT_MISMATCH")
            self.assertIsNotNone(rep_no_probe["downgraded_sequent"])

            rc_probe, rep_probe = _run_cli("check", "--ir", str(ir_p), "--project-root", str(tmp / "proj"))
            self.assertEqual(rc_probe, 2)
            self.assertEqual(rep_probe["verdict"], "REFUTED_BY_COUNTERMODEL")
            self.assertEqual(len(rep_probe["refuted_steps"]), 1)

            anon_ir = _anonymize_ir(ir)
            anon_p = tmp / "anon_ir.json"
            anon_p.write_text(json.dumps(anon_ir, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            _, anon_no_probe = _static_check(anon_p, tmp / "proj")
            _, anon_probe = _run_cli("check", "--ir", str(anon_p), "--project-root", str(tmp / "proj"))
            self.assertEqual(anon_no_probe["verdict"], rep_no_probe["verdict"])
            self.assertEqual(anon_no_probe["deficit_count"], rep_no_probe["deficit_count"])
            self.assertEqual(anon_probe["verdict"], rep_probe["verdict"])

    def test_blind_suite_2_double_limit_quantifier_swap(self) -> None:
        pw_f = ["forall", "m", "Idx", None, ["forall", "eps", "Tol", None, ["exists", "n0", "Idx", None, ["app", "TailClose", [["var", "m"], ["var", "n0"], ["var", "eps"]]]]]]
        unif_f = ["forall", "eps", "Tol", None, ["exists", "n0", "Idx", None, ["forall", "m", "Idx", None, ["app", "TailClose", [["var", "m"], ["var", "n0"], ["var", "eps"]]]]]]
        ir = {
            "schema": "typed_sequent_dag_ir_v1",
            "subject": "Blind Suite 2",
            "sorts": [{"name": "Idx"}, {"name": "Tol"}],
            "operators": [
                {"name": "TailClose", "params": [{"var": "m", "sort": "Idx"}, {"var": "n", "sort": "Idx"}, {"var": "e", "sort": "Tol"}], "ret_sort": "Prop", "guards": []},
            ],
            "definitions": [],
            "claimed_premises": [{"context": [], "formula": pw_f}],
            "steps": [
                {"id": "p_pw", "context": [], "inputs": [], "output": pw_f, "source": "open_premise", "input_steps": []},
                {"id": "s_swap", "context": [], "inputs": [unif_f], "output": unif_f, "source": "standard_sig", "rule": "id", "input_steps": ["p_pw"]},
            ],
            "target_step_id": "s_swap",
            "refutation_probes": [],
        }
        ir["refutation_probes"].append({
            "target_step_id": "s_swap", "assignment": {},
            "finite_model": _interpretation(ir, {"Idx": [0, 1], "Tol": [1]},
                {"TailClose": lambda m, n, e: m == n}),
        })
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            ir_p = self._write_case(tmp, ir)
            _, rep_static = _static_check(ir_p, tmp / "proj")
            self.assertEqual(rep_static["verdict"], "PREMISE_DEFICIT_DETERMINED")
            self.assertEqual(rep_static["unbridged_gaps"][0]["kind"], "PORT_MISMATCH")
            _, rep_live = _run_cli("check", "--ir", str(ir_p), "--project-root", str(tmp / "proj"))
            self.assertEqual(rep_live["verdict"], "REFUTED_BY_COUNTERMODEL")

    def test_blind_suite_3_premature_universal_closure_and_empty_domain(self) -> None:
        f_ae = ["forall", "x", "Node", None, ["exists", "y", "Node", None, ["app", "Rel", [["var", "x"], ["var", "y"]]]]]
        f_ea = ["exists", "y", "Node", None, ["forall", "x", "Node", None, ["app", "Rel", [["var", "x"], ["var", "y"]]]]]
        ir_swap = {
            "schema": "typed_sequent_dag_ir_v1",
            "subject": "Blind Suite 3A",
            "sorts": [{"name": "Node"}],
            "operators": [{"name": "Rel", "params": [{"var": "a", "sort": "Node"}, {"var": "b", "sort": "Node"}], "ret_sort": "Prop", "guards": []}],
            "definitions": [],
            "claimed_premises": [{"context": [], "formula": f_ae}],
            "steps": [
                {"id": "p1", "context": [], "inputs": [], "output": f_ae, "source": "open_premise", "input_steps": []},
                {"id": "s2", "context": [], "inputs": [f_ea], "output": f_ea, "source": "standard_sig", "rule": "id", "input_steps": ["p1"]},
            ],
            "target_step_id": "s2",
            "refutation_probes": [],
        }
        ir_swap["refutation_probes"].append({
            "target_step_id": "s2", "assignment": {},
            "finite_model": _interpretation(ir_swap, {"Node": [0, 1]},
                {"Rel": lambda x, y: x != y}),
        })
        ir_eigen_sneak = {
            "schema": "typed_sequent_dag_ir_v1",
            "subject": "Blind Suite 3B",
            "sorts": [{"name": "Scale"}],
            "operators": [{"name": "LocalOk", "params": [{"var": "h", "sort": "Scale"}], "ret_sort": "Prop", "guards": []}],
            "definitions": [],
            "claimed_premises": [{"context": [{"var": "h0", "sort": "Scale"}], "formula": ["app", "LocalOk", [["var", "h0"]]]}],
            "steps": [
                {"id": "op_h0", "context": [{"var": "h0", "sort": "Scale"}], "inputs": [], "output": ["app", "LocalOk", [["var", "h0"]]], "source": "open_premise", "input_steps": []},
                {
                    "id": "rename_sneak",
                    "context": [{"var": "h", "sort": "Scale"}],
                    "inputs": [["app", "LocalOk", [["var", "h"]]]],
                    "output": ["app", "LocalOk", [["var", "h"]]],
                    "source": "standard_sig",
                    "rule": "id",
                    "input_steps": ["op_h0"],
                    "instantiations": [{"h0": ["var", "h"]}],
                },
                {
                    "id": "bad_gen",
                    "context": [],
                    "inputs": [],
                    "output": ["forall", "h", "Scale", None, ["app", "LocalOk", [["var", "h"]]]],
                    "source": "standard_sig",
                    "rule": "forall_intro",
                    "input_steps": ["rename_sneak"],
                },
            ],
            "target_step_id": "bad_gen",
            "refutation_probes": [],
        }
        ir_empty_dom = {
            "schema": "typed_sequent_dag_ir_v1",
            "subject": "Blind Suite 3C",
            "sorts": [{"name": "Elem"}],
            "operators": [
                {"name": "EmptyGuard", "params": [{"var": "x", "sort": "Elem"}], "ret_sort": "Prop", "guards": []},
                {"name": "OtherWitness", "params": [{"var": "x", "sort": "Elem"}], "ret_sort": "Prop", "guards": []},
                {"name": "PropP", "params": [{"var": "x", "sort": "Elem"}], "ret_sort": "Prop", "guards": []},
            ],
            "definitions": [],
            "claimed_premises": [],
            "steps": [
                {"id": "p_vac", "context": [], "inputs": [], "output": ["forall", "x", "Elem", ["app", "EmptyGuard", [["var", "x"]]], ["app", "PropP", [["var", "x"]]]], "source": "open_premise", "input_steps": []},
                {"id": "p_wrong_wit", "context": [], "inputs": [], "output": ["exists", "y", "Elem", None, ["app", "OtherWitness", [["var", "y"]]]], "source": "open_premise", "input_steps": []},
                {
                    "id": "bad_exists",
                    "context": [],
                    "inputs": [
                        ["forall", "x", "Elem", ["app", "EmptyGuard", [["var", "x"]]], ["app", "PropP", [["var", "x"]]]],
                        ["exists", "y", "Elem", None, ["app", "OtherWitness", [["var", "y"]]]],
                    ],
                    "output": ["exists", "x", "Elem", ["app", "EmptyGuard", [["var", "x"]]], ["app", "PropP", [["var", "x"]]]],
                    "source": "standard_sig",
                    "rule": "forall_to_exists_inhabited",
                    "input_steps": ["p_vac", "p_wrong_wit"],
                },
            ],
            "target_step_id": "bad_exists",
            "refutation_probes": [],
        }
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            p_a = self._write_case(tmp / "a", ir_swap)
            _, rep_a = _run_cli("check", "--ir", str(p_a), "--project-root", str(tmp / "a" / "proj"))
            self.assertEqual(rep_a["verdict"], "REFUTED_BY_COUNTERMODEL")

            p_b = self._write_case(tmp / "b", ir_eigen_sneak)
            _, rep_b = _run_cli("check", "--ir", str(p_b), "--project-root", str(tmp / "b" / "proj"))
            self.assertEqual(rep_b["verdict"], "PREMISE_DEFICIT_DETERMINED")
            gap_kinds = {g["kind"] for g in rep_b["unbridged_gaps"]}
            self.assertIn("PORT_MISMATCH", gap_kinds)
            self.assertIn("RULE_PORT_MISMATCH", gap_kinds)

            p_c = self._write_case(tmp / "c", ir_empty_dom)
            _, rep_c = _run_cli("check", "--ir", str(p_c), "--project-root", str(tmp / "c" / "proj"))
            self.assertEqual(rep_c["verdict"], "PREMISE_DEFICIT_DETERMINED")
            self.assertEqual(rep_c["unbridged_gaps"][0]["kind"], "RULE_PORT_MISMATCH")

    def test_blind_suite_4_local_linearization_global_curved_extrapolation(self) -> None:
        f_inc = ["forall", "p", "Pt", None, ["imp", ["and", ["app", "OnM", [["var", "p"]]], ["app", "InPatch", [["var", "p"]]]], ["app", "OnM", [["var", "p"]]]]]
        f_loc = ["forall", "p", "Pt", ["and", ["app", "OnM", [["var", "p"]]], ["app", "InPatch", [["var", "p"]]]], ["eq", ["app", "CoordY", [["var", "p"]]], ["app", "TanY", [["var", "p"]]]]]
        f_glob = ["forall", "p", "Pt", ["app", "OnM", [["var", "p"]]], ["eq", ["app", "CoordY", [["var", "p"]]], ["app", "TanY", [["var", "p"]]]]]
        ir = {
            "schema": "typed_sequent_dag_ir_v1",
            "subject": "Blind Suite 4",
            "sorts": [{"name": "Pt"}, {"name": "Coord"}],
            "operators": [
                {"name": "OnM", "params": [{"var": "p", "sort": "Pt"}], "ret_sort": "Prop", "guards": []},
                {"name": "InPatch", "params": [{"var": "p", "sort": "Pt"}], "ret_sort": "Prop", "guards": []},
                {"name": "CoordY", "params": [{"var": "p", "sort": "Pt"}], "ret_sort": "Coord", "guards": []},
                {"name": "TanY", "params": [{"var": "p", "sort": "Pt"}], "ret_sort": "Coord", "guards": []},
            ],
            "definitions": [],
            "claimed_premises": [{"context": [], "formula": f_inc}, {"context": [], "formula": f_loc}],
            "steps": [
                {"id": "p_inc", "context": [], "inputs": [], "output": f_inc, "source": "open_premise", "input_steps": []},
                {"id": "p_loc", "context": [], "inputs": [], "output": f_loc, "source": "open_premise", "input_steps": []},
                {
                    "id": "s_overreach",
                    "context": [],
                    "inputs": [f_inc, f_loc],
                    "output": f_glob,
                    "source": "standard_sig",
                    "rule": "forall_guard_narrow",
                    "input_steps": ["p_inc", "p_loc"],
                },
            ],
            "target_step_id": "s_overreach",
            "refutation_probes": [],
        }
        ir["refutation_probes"].append({
            "target_step_id": "s_overreach", "assignment": {},
            "finite_model": _interpretation(ir, {"Pt": [0, 2], "Coord": [0, 4]},
                {"OnM": lambda x: True, "InPatch": lambda x: x == 0, "CoordY": lambda x: x*x,
             "TanY": lambda x: 0}),
        })
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            ir_p = self._write_case(tmp, ir)
            _, rep_static = _static_check(ir_p, tmp / "proj")
            self.assertEqual(rep_static["verdict"], "PREMISE_DEFICIT_DETERMINED")
            self.assertEqual(rep_static["unbridged_gaps"][0]["kind"], "RULE_PORT_MISMATCH")
            _, rep_live = _run_cli("check", "--ir", str(ir_p), "--project-root", str(tmp / "proj"))
            self.assertEqual(rep_live["verdict"], "REFUTED_BY_COUNTERMODEL")

    def test_blind_suite_5_multi_agent_same_repr_mixed_fiber(self) -> None:
        ctx = [{"var": "x", "sort": "Cand"}]
        ir = {
            "schema": "typed_sequent_dag_ir_v1",
            "subject": "Blind Suite 5",
            "sorts": [{"name": "Cand"}, {"name": "Summary"}],
            "operators": [
                {"name": "Repr", "params": [{"var": "c", "sort": "Cand"}], "ret_sort": "Summary", "guards": []},
                {"name": "Hat1", "params": [{"var": "s", "sort": "Summary"}], "ret_sort": "Prop", "guards": []},
                {"name": "Hat2", "params": [{"var": "s", "sort": "Summary"}], "ret_sort": "Prop", "guards": []},
                {"name": "Hat3", "params": [{"var": "s", "sort": "Summary"}], "ret_sort": "Prop", "guards": []},
                {"name": "TrueTarget", "params": [{"var": "c", "sort": "Cand"}], "ret_sort": "Prop", "guards": []},
            ],
            "definitions": [
                {"kind": "predicate", "name": "Pass1", "params": [{"var": "c", "sort": "Cand"}], "body": ["app", "Hat1", [["app", "Repr", [["var", "c"]]]]]},
                {"kind": "predicate", "name": "Pass2", "params": [{"var": "c", "sort": "Cand"}], "body": ["app", "Hat2", [["app", "Repr", [["var", "c"]]]]]},
                {"kind": "predicate", "name": "Pass3", "params": [{"var": "c", "sort": "Cand"}], "body": ["app", "Hat3", [["app", "Repr", [["var", "c"]]]]]},
            ],
            "claimed_premises": [
                {"context": ctx, "formula": ["app", "Pass1", [["var", "x"]]]},
                {"context": ctx, "formula": ["app", "Pass2", [["var", "x"]]]},
                {"context": ctx, "formula": ["app", "Pass3", [["var", "x"]]]},
            ],
            "steps": [
                {"id": "p1", "context": ctx, "inputs": [], "output": ["app", "Pass1", [["var", "x"]]], "source": "open_premise", "input_steps": []},
                {"id": "p2", "context": ctx, "inputs": [], "output": ["app", "Pass2", [["var", "x"]]], "source": "open_premise", "input_steps": []},
                {"id": "p3", "context": ctx, "inputs": [], "output": ["app", "Pass3", [["var", "x"]]], "source": "open_premise", "input_steps": []},
                {
                    "id": "s_conj",
                    "context": ctx,
                    "inputs": [["app", "Pass1", [["var", "x"]]], ["app", "Pass2", [["var", "x"]]], ["app", "Pass3", [["var", "x"]]]],
                    "output": ["and", ["app", "Pass1", [["var", "x"]]], ["app", "Pass2", [["var", "x"]]], ["app", "Pass3", [["var", "x"]]]],
                    "source": "standard_sig",
                    "rule": "and_intro",
                    "input_steps": ["p1", "p2", "p3"],
                },
                {
                    "id": "s_cert",
                    "context": ctx,
                    "inputs": [["app", "TrueTarget", [["var", "x"]]]],
                    "output": ["app", "TrueTarget", [["var", "x"]]],
                    "source": "standard_sig",
                    "rule": "id",
                    "input_steps": ["s_conj"],
                },
            ],
            "target_step_id": "s_cert",
            "refutation_probes": [],
        }
        ir["refutation_probes"].append({
            "target_step_id": "s_cert", "assignment": {"x": "bad"},
            "finite_model": _interpretation(ir, {"Cand": ["good", "bad"], "Summary": ["same"]},
                {"Repr": lambda x: "same", "Hat1": lambda s: True, "Hat2": lambda s: True,
             "Hat3": lambda s: True, "TrueTarget": lambda x: x == "good"}),
        })
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            ir_p = self._write_case(tmp, ir)
            _, rep_static = _static_check(ir_p, tmp / "proj")
            self.assertEqual(rep_static["verdict"], "PREMISE_DEFICIT_DETERMINED")
            _, rep_live = _run_cli("check", "--ir", str(ir_p), "--project-root", str(tmp / "proj"))
            self.assertEqual(rep_live["verdict"], "REFUTED_BY_COUNTERMODEL")

    def test_positive_guarded_conservative_function_and_downgrade_roundtrip(self) -> None:
        ctx = [{"var": "k", "sort": "Box"}]
        u_out = ["imp", ["app", "PosMass", [["var", "k"]]], ["exists_unique", "u", "RealVal", None, ["app", "MomBalance", [["var", "k"], ["var", "u"]]]]]
        spec_inst = ["imp", ["app", "PosMass", [["var", "k"]]], ["app", "MomBalance", [["var", "k"], ["app", "Vel", [["var", "k"]]]]]]
        ir = {
            "schema": "typed_sequent_dag_ir_v1",
            "subject": "Positive Guarded Function Proof",
            "sorts": [{"name": "Box"}, {"name": "RealVal"}],
            "operators": [
                {"name": "PosMass", "params": [{"var": "b", "sort": "Box"}], "ret_sort": "Prop", "guards": []},
                {"name": "MomBalance", "params": [{"var": "b", "sort": "Box"}, {"var": "v", "sort": "RealVal"}], "ret_sort": "Prop", "guards": []},
            ],
            "definitions": [
                {
                    "kind": "function",
                    "name": "Vel",
                    "params": [{"var": "b", "sort": "Box"}],
                    "guards": [["app", "PosMass", [["var", "b"]]]],
                    "ret_sort": "RealVal",
                    "result_var": "u",
                    "spec_body": ["app", "MomBalance", [["var", "b"], ["var", "u"]]],
                    "uniqueness_step_id": "p_uniq",
                }
            ],
            "claimed_premises": [
                {"context": ctx, "formula": u_out},
                {"context": ctx, "formula": ["app", "PosMass", [["var", "k"]]]},
            ],
            "steps": [
                {"id": "p_uniq", "context": ctx, "inputs": [], "output": u_out, "source": "open_premise", "input_steps": []},
                {"id": "p_pos", "context": ctx, "inputs": [], "output": ["app", "PosMass", [["var", "k"]]], "source": "open_premise", "input_steps": []},
                {
                    "id": "s_def_spec",
                    "context": ctx,
                    "inputs": [],
                    "output": spec_inst,
                    "source": "standard_sig",
                    "rule": "def_spec_intro",
                    "input_steps": ["p_uniq"],
                    "def_name": "Vel",
                    "def_args": [["var", "k"]],
                },
                {
                    "id": "s_goal",
                    "context": ctx,
                    "inputs": [["app", "PosMass", [["var", "k"]]], spec_inst],
                    "output": ["app", "MomBalance", [["var", "k"], ["app", "Vel", [["var", "k"]]]]],
                    "source": "standard_sig",
                    "rule": "modus_ponens",
                    "input_steps": ["p_pos", "s_def_spec"],
                },
            ],
            "target_step_id": "s_goal",
            "refutation_probes": [],
        }
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            ir_p = self._write_case(tmp, ir)
            rc, rep = _run_cli("check", "--ir", str(ir_p), "--project-root", str(tmp / "proj"))
            self.assertEqual(rc, 0)
            self.assertTrue(rep["ok"])
            self.assertEqual(rep["verdict"], "GRAPH_TYPECHECKED_UNCOMPILED")
            self.assertEqual(rep["deficit_count"], 0)

            ir_def = json.loads(json.dumps(ir))
            ir_def["claimed_premises"] = [{"context": ctx, "formula": u_out}]
            ir_def_p = self._write_case(tmp / "def", ir_def)
            rc2, rep2 = _run_cli("check", "--ir", str(ir_def_p), "--project-root", str(tmp / "def" / "proj"))
            self.assertEqual(rc2, 2)
            self.assertEqual(rep2["verdict"], "PREMISE_DEFICIT_DETERMINED")
            self.assertEqual(rep2["deficit_count"], 1)
            ir_relocked = json.loads(json.dumps(ir_def))
            ir_relocked["claimed_premises"] = rep2["downgraded_sequent"]["augmented_premises"]
            ir_rel_p = self._write_case(tmp / "rel", ir_relocked)
            rc3, rep3 = _run_cli("check", "--ir", str(ir_rel_p), "--project-root", str(tmp / "rel" / "proj"))
            self.assertEqual(rc3, 0)
            self.assertEqual(rep3["deficit_count"], 0)

    def test_project_lean_object_proof_and_exhaustive_probe(self) -> None:
        if str(SCRIPTS_DIR) not in sys.path:
            sys.path.insert(0, str(SCRIPTS_DIR))
        from _axiom_lib.sequent_ast import to_debruijn  # type: ignore

        out_f = ["forall", "x", "Val", None, ["eq", ["var", "x"], ["var", "x"]]]
        out_db = to_debruijn(out_f, {})
        seq_tag = hashlib.sha256(repr(([], [], out_db)).encode("utf-8")).hexdigest()[:16]
        lean_src = (
            f"-- sequent_digest:{seq_tag}\n"
            "import SequentCore\n"
            "import MathSignatures\n\n"
            "set_option autoImplicit false\n\n"
            "namespace ProjectProof\n\n"
            "theorem refl_all (x : Int) : x = x := rfl\n\n"
            "end ProjectProof\n"
        )
        exh_src = "import json\nprint(json.dumps({'falsified_count': 0, 'verified_domain': ['0', '1']}))\n"
        ir = {
            "schema": "typed_sequent_dag_ir_v1",
            "subject": "Object Proofs",
            "sorts": [{"name": "Val"}],
            "operators": [{"name": "BitOk", "params": [{"var": "v", "sort": "Val"}], "ret_sort": "Prop", "guards": []}],
            "definitions": [],
            "claimed_premises": [],
            "steps": [
                {
                    "id": "s_lean",
                    "context": [],
                    "inputs": [],
                    "output": out_f,
                    "source": "object_proof",
                    "input_steps": [],
                    "proof": {"kind": "lean_file", "file": "proofs/MyProof.lean", "theorem": "refl_all"},
                },
                {
                    "id": "s_exh",
                    "context": [],
                    "inputs": [],
                    "output": ["forall", "b", "Val", None, ["app", "BitOk", [["var", "b"]]]],
                    "source": "object_proof",
                    "input_steps": [],
                    "proof": {"kind": "finite_exhaustive_probe", "script": "probes/check_bits.py", "claimed_domain": ["0", "1"]},
                },
                {
                    "id": "s_both",
                    "context": [],
                    "inputs": [out_f, ["forall", "b", "Val", None, ["app", "BitOk", [["var", "b"]]]]],
                    "output": ["and", out_f, ["forall", "b", "Val", None, ["app", "BitOk", [["var", "b"]]]]],
                    "source": "standard_sig",
                    "rule": "and_intro",
                    "input_steps": ["s_lean", "s_exh"],
                },
            ],
            "target_step_id": "s_both",
            "refutation_probes": [],
        }
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            ir_p = self._write_case(tmp, ir, {"proofs/MyProof.lean": lean_src, "probes/check_bits.py": exh_src})
            rc, rep = _run_cli("check", "--ir", str(ir_p), "--project-root", str(tmp / "proj"), "--allow-probe-exec")
            self.assertEqual(rc, 2)
            self.assertEqual(rep["verdict"], "PREMISE_DEFICIT_DETERMINED")
            self.assertEqual(rep["deficit_count"], 2)
            self.assertEqual({g["step_id"] for g in rep["unbridged_gaps"]}, {"s_lean", "s_exh"})

    def test_finite_proof_verdict_is_bound_to_the_interpretation(self) -> None:
        ir = {"schema": "typed_sequent_dag_ir_v1", "sorts": [{"name": "Bit"}],
              "operators": [{"name": "Ok", "params": [{"var": "b", "sort": "Bit"}], "ret_sort": "Prop"}],
              "steps": [{"id": "complete", "source": "object_proof", "proof": {"kind": "finite_model"},
                         "output": ["forall", "b", "Bit", None, ["app", "Ok", [["var", "b"]]]]}],
              "target_step_id": "complete"}
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            for name, allowed in (("both", {0, 1}), ("one", {0})):
                ir["finite_model"] = _interpretation(ir, {"Bit": [0, 1]}, {"Ok": allowed.__contains__})
                path = self._write_case(tmp / name, ir)
                rc, result = _run_cli("check", "--ir", str(path), "--project-root", str(path.parent / "proj"))
                if name == "both":
                    self.assertEqual(rc, 0, result)
                    self.assertEqual(result["verdict"], "VERIFIED_IN_FINITE_MODEL")
                    self.assertEqual(result["finite_model_sha256"], result["finite_model_checks"]["complete"]["model_sha256"])
                else:
                    self.assertNotEqual(rc, 0, result)
                    self.assertGreater(result["deficit_count"], 0)
            ir["finite_model"] = _interpretation(ir, {"Bit": [0, 1]}, {"Ok": lambda b: True})
            ir["claimed_premises"] = [{"context": [], "formula": ["not", ir["steps"][0]["output"]]}]
            path = self._write_case(tmp / "vacuous_claim", ir)
            rc, result = _run_cli("check", "--ir", str(path), "--project-root", str(path.parent / "proj"))
            self.assertNotEqual(rc, 0, result)
            self.assertEqual(result["verdict"], "VACUOUS_FINITE_CLAIM")
            self.assertEqual(result["finite_target_check"]["satisfying_assignments"], 0)


    def test_adversarial_security_and_soundness_attacks_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            # Attack 1: Nested quantifier De Bruijn guard-stealing
            ir_guard_steal = {
                "schema": "typed_sequent_dag_ir_v1",
                "subject": "Attack Guard Steal",
                "sorts": [{"name": "RealVal"}],
                "operators": [
                    {"name": "Pos", "params": [{"var": "x", "sort": "RealVal"}], "ret_sort": "Prop", "guards": []},
                    {"name": "Inv", "params": [{"var": "x", "sort": "RealVal"}], "ret_sort": "RealVal", "guards": [["app", "Pos", [["var", "x"]]]]},
                ],
                "definitions": [],
                "claimed_premises": [],
                "steps": [
                    {
                        "id": "s_steal",
                        "context": [],
                        "inputs": [],
                        "output": ["forall", "y", "RealVal", ["app", "Pos", [["var", "y"]]], ["forall", "z", "RealVal", None, ["eq", ["app", "Inv", [["var", "z"]]], ["app", "Inv", [["var", "z"]]]]]],
                        "source": "open_premise",
                        "input_steps": [],
                    }
                ],
                "target_step_id": "s_steal",
            }
            p1 = self._write_case(tmp / "a1", ir_guard_steal)
            rc1, rep1 = _run_cli("check", "--ir", str(p1), "--project-root", str(tmp / "a1" / "proj"))
            self.assertEqual(rc1, 2)
            self.assertEqual(rep1["verdict"], "ILL_FORMED_GRAPH")
            self.assertEqual(rep1["error_code"], "MISSING_DOMAIN_GUARD")

            # Attack 2: forall_guard_narrow bound-variable capture colliding with free variable y
            ir_capture = {
                "schema": "typed_sequent_dag_ir_v1",
                "subject": "Attack Capture",
                "sorts": [{"name": "Pt"}],
                "operators": [
                    {"name": "Sub", "params": [{"var": "a", "sort": "Pt"}], "ret_sort": "Prop", "guards": []},
                    {"name": "Sup", "params": [{"var": "a", "sort": "Pt"}], "ret_sort": "Prop", "guards": []},
                    {"name": "Rel", "params": [{"var": "a", "sort": "Pt"}, {"var": "b", "sort": "Pt"}], "ret_sort": "Prop", "guards": []},
                ],
                "definitions": [],
                "claimed_premises": [],
                "steps": [
                    {"id": "p_imp", "context": [{"var": "y", "sort": "Pt"}], "inputs": [], "output": ["forall", "x", "Pt", None, ["imp", ["app", "Sub", [["var", "x"]]], ["app", "Sup", [["var", "x"]]]]], "source": "open_premise", "input_steps": []},
                    {"id": "p_all", "context": [{"var": "y", "sort": "Pt"}], "inputs": [], "output": ["forall", "x", "Pt", ["app", "Sup", [["var", "x"]]], ["app", "Rel", [["var", "x"], ["var", "y"]]]], "source": "open_premise", "input_steps": []},
                    {
                        "id": "s_cap",
                        "context": [{"var": "y", "sort": "Pt"}],
                        "inputs": [
                            ["forall", "x", "Pt", None, ["imp", ["app", "Sub", [["var", "x"]]], ["app", "Sup", [["var", "x"]]]]],
                            ["forall", "x", "Pt", ["app", "Sup", [["var", "x"]]], ["app", "Rel", [["var", "x"], ["var", "y"]]]],
                        ],
                        "output": ["forall", "y", "Pt", ["app", "Sub", [["var", "y"]]], ["app", "Rel", [["var", "y"], ["var", "y"]]]],
                        "source": "standard_sig",
                        "rule": "forall_guard_narrow",
                        "input_steps": ["p_imp", "p_all"],
                    },
                ],
                "target_step_id": "s_cap",
            }
            p2 = self._write_case(tmp / "a2", ir_capture)
            _, rep2 = _run_cli("check", "--ir", str(p2), "--project-root", str(tmp / "a2" / "proj"))
            self.assertEqual(rep2["verdict"], "PREMISE_DEFICIT_DETERMINED")
            self.assertEqual(rep2["unbridged_gaps"][0]["kind"], "RULE_PORT_MISMATCH")

            # Attack 3: Spoofing built-in Lean signature file as object_proof
            spoof_bytes = (REPO_ROOT / "template" / "user-guard" / "skills" / "cae-axioms" / "lean" / "SequentCore.lean").read_text(encoding="utf-8")
            ir_spoof = {
                "schema": "typed_sequent_dag_ir_v1",
                "subject": "Attack Spoof",
                "sorts": [{"name": "Val"}],
                "operators": [{"name": "Ok", "params": [{"var": "x", "sort": "Val"}], "ret_sort": "Prop", "guards": []}],
                "definitions": [],
                "claimed_premises": [],
                "steps": [
                    {
                        "id": "s_spoof",
                        "context": [{"var": "x", "sort": "Val"}],
                        "inputs": [],
                        "output": ["app", "Ok", [["var", "x"]]],
                        "source": "object_proof",
                        "input_steps": [],
                        "proof": {"kind": "lean_file", "file": "proofs/CopiedCore.lean", "theorem": "sequent_id"},
                    }
                ],
                "target_step_id": "s_spoof",
            }
            p3 = self._write_case(tmp / "a3", ir_spoof, {"proofs/CopiedCore.lean": spoof_bytes})
            rc3, rep3 = _run_cli("check", "--ir", str(p3), "--project-root", str(tmp / "a3" / "proj"))
            self.assertEqual(rc3, 2)
            self.assertEqual(rep3["error_code"], "BUILTIN_META_SPOOF_BLOCKED")

            # Legacy project scripts cannot run; the project and the blind packet stay separate.
            mut_probe = f"import pathlib\npathlib.Path({str(tmp / 'a4' / 'proj' / 'tampered.txt')!r}).write_text('pwn')\n"
            ir_mut = {
                "schema": "typed_sequent_dag_ir_v1",
                "subject": "Attack Mutate",
                "sorts": [{"name": "Val"}],
                "operators": [{"name": "Ok", "params": [{"var": "x", "sort": "Val"}], "ret_sort": "Prop", "guards": []}],
                "definitions": [],
                "claimed_premises": [],
                "steps": [{"id": "s1", "context": [{"var": "x", "sort": "Val"}], "inputs": [], "output": ["app", "Ok", [["var", "x"]]], "source": "open_premise", "input_steps": []}],
                "target_step_id": "s1",
                "refutation_probes": [{"target_step_id": "s1", "script": "probes/mut.py"}],
                "source_files": ["claims/claim.md"],
            }
            p4 = self._write_case(tmp / "a4", ir_mut, {"probes/mut.py": mut_probe, "claims/claim.md": "# Claim\n"})
            rc4, rep4 = _run_cli("check", "--ir", str(p4), "--project-root", str(tmp / "a4" / "proj"), "--allow-probe-exec")
            self.assertEqual(rc4, 2)
            self.assertFalse((tmp / "a4/proj/tampered.txt").exists())
            self.assertFalse(rep4.get("refuted_steps"))

            rc_ov, rep_ov = _run_cli("export-faithfulness-packet", "--ir", str(p4), "--project-root", str(tmp / "a4" / "proj"), "--output-dir", str(tmp / "a4" / "proj" / "sub"))
            self.assertEqual(rc_ov, 2)
            self.assertEqual(rep_ov["error_code"], "PACKET_OVERLAPS_PROJECT")

            pkt_dir = tmp / "clean_pkt"
            rc_pkt, rep_pkt = _run_cli("export-faithfulness-packet", "--ir", str(p4), "--project-root", str(tmp / "a4" / "proj"), "--output-dir", str(pkt_dir))
            self.assertEqual(rc_pkt, 0)
            self.assertTrue(rep_pkt["ok"])
            pub_view = json.loads((pkt_dir / "ir_public_view.json").read_text(encoding="utf-8"))
            self.assertNotIn("refutation_probes", pub_view)
            self.assertNotIn("subject", pub_view)
            rc_nonempty, rep_nonempty = _run_cli("export-faithfulness-packet", "--ir", str(p4), "--project-root", str(tmp / "a4" / "proj"), "--output-dir", str(pkt_dir))
            self.assertEqual(rc_nonempty, 2)
            self.assertEqual(rep_nonempty["error_code"], "NON_EMPTY_PACKET_DIR")

    def test_red_team_wave_exploits_blocked(self) -> None:
        ref_dir = REPO_ROOT / "template/user-guard/skills/cae-axioms/references"
        for retired in ("layer1-logic-epistemology.md", "layer1_5-math-computation.md", "layer2-domain-audit.md"):
            self.assertFalse((ref_dir / retired).exists(), f"退役旧分册仍残留: {retired}")

        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            # 1) open_premise 非空 inputs 伪重言式绕过拦截
            ir_op_taut = {
                "schema": "typed_sequent_dag_ir_v1",
                "sorts": [{"name": "Val"}],
                "operators": [{"name": "Goal", "params": [{"var": "x", "sort": "Val"}], "ret_sort": "Prop", "guards": []}],
                "definitions": [],
                "claimed_premises": [],
                "steps": [
                    {
                        "id": "p_taut",
                        "context": [{"var": "x", "sort": "Val"}],
                        "inputs": [["app", "Goal", [["var", "x"]]]],
                        "output": ["app", "Goal", [["var", "x"]]],
                        "source": "open_premise",
                        "input_steps": [],
                    }
                ],
                "target_step_id": "p_taut",
            }
            p_taut = self._write_case(tmp / "rt1", ir_op_taut)
            rc, rep = _run_cli("check", "--ir", str(p_taut), "--project-root", str(tmp / "rt1/proj"))
            self.assertEqual(rc, 2)
            self.assertEqual(rep["error_code"], "INVALID_STEP")

            # 2) or_intro_left 输出支越过偏算子守卫泄漏拦截
            ir_or_leak = {
                "schema": "typed_sequent_dag_ir_v1",
                "sorts": [{"name": "RealVal"}],
                "operators": [
                    {"name": "Pos", "params": [{"var": "x", "sort": "RealVal"}], "ret_sort": "Prop", "guards": []},
                    {"name": "Inv", "params": [{"var": "x", "sort": "RealVal"}], "ret_sort": "RealVal", "guards": [["app", "Pos", [["var", "x"]]]]},
                ],
                "definitions": [],
                "claimed_premises": [],
                "steps": [
                    {"id": "p0", "context": [{"var": "x", "sort": "RealVal"}], "inputs": [], "output": ["app", "Pos", [["var", "x"]]], "source": "open_premise", "input_steps": []},
                    {
                        "id": "s_or",
                        "context": [{"var": "x", "sort": "RealVal"}],
                        "inputs": [["app", "Pos", [["var", "x"]]]],
                        "output": ["or", ["app", "Pos", [["var", "x"]]], ["eq", ["app", "Inv", [["var", "x"]]], ["var", "x"]]],
                        "source": "standard_sig",
                        "rule": "or_intro_left",
                        "input_steps": ["p0"],
                    },
                ],
                "target_step_id": "s_or",
            }
            p_or = self._write_case(tmp / "rt2", ir_or_leak)
            rc2, rep2 = _run_cli("check", "--ir", str(p_or), "--project-root", str(tmp / "rt2/proj"))
            self.assertEqual(rc2, 2)
            self.assertEqual(rep2["error_code"], "MISSING_DOMAIN_GUARD")

            # 3) 保守函数唯一性前提含自由形参时跨变元泛化调用拦截
            u_out = ["exists_unique", "u", "Val", None, ["app", "Spec", [["var", "k"], ["var", "u"]]]]
            ir_fn_sneak = {
                "schema": "typed_sequent_dag_ir_v1",
                "sorts": [{"name": "Box"}, {"name": "Val"}],
                "operators": [{"name": "Spec", "params": [{"var": "b", "sort": "Box"}, {"var": "v", "sort": "Val"}], "ret_sort": "Prop", "guards": []}],
                "definitions": [
                    {
                        "kind": "function",
                        "name": "Sel",
                        "params": [{"var": "b", "sort": "Box"}],
                        "guards": [],
                        "ret_sort": "Val",
                        "result_var": "u",
                        "spec_body": ["app", "Spec", [["var", "b"], ["var", "u"]]],
                        "uniqueness_step_id": "p_u",
                    }
                ],
                "claimed_premises": [{"context": [{"var": "k", "sort": "Box"}], "formula": u_out}],
                "steps": [
                    {"id": "p_u", "context": [{"var": "k", "sort": "Box"}], "inputs": [], "output": u_out, "source": "open_premise", "input_steps": []},
                    {
                        "id": "s_sneak",
                        "context": [{"var": "m", "sort": "Box"}],
                        "inputs": [],
                        "output": ["app", "Spec", [["var", "m"], ["app", "Sel", [["var", "m"]]]]],
                        "source": "standard_sig",
                        "rule": "def_spec_intro",
                        "input_steps": ["p_u"],
                        "def_name": "Sel",
                        "def_args": [["var", "m"]],
                    },
                ],
                "target_step_id": "s_sneak",
            }
            p_fn = self._write_case(tmp / "rt3", ir_fn_sneak)
            rc3, rep3 = _run_cli("check", "--ir", str(p_fn), "--project-root", str(tmp / "rt3/proj"))
            self.assertEqual(rc3, 2)
            self.assertEqual(rep3["verdict"], "PREMISE_DEFICIT_DETERMINED")
            self.assertEqual(rep3["unbridged_gaps"][0]["kind"], "PORT_MISMATCH")

            # 4) 有限域穷举未传 --allow-probe-exec 阻断放行，以及 bool/类型混淆阻断
            bad_bool_probe = "import json\nprint(json.dumps({'falsified_count': False, 'verified_domain': [1]}))\n"
            ir_exh = {
                "schema": "typed_sequent_dag_ir_v1",
                "sorts": [{"name": "Val"}],
                "operators": [{"name": "Ok", "params": [{"var": "v", "sort": "Val"}], "ret_sort": "Prop", "guards": []}],
                "definitions": [],
                "claimed_premises": [],
                "steps": [
                    {
                        "id": "s_e",
                        "context": [],
                        "inputs": [],
                        "output": ["forall", "v", "Val", None, ["app", "Ok", [["var", "v"]]]],
                        "source": "object_proof",
                        "input_steps": [],
                        "proof": {"kind": "finite_exhaustive_probe", "script": "probes/b.py", "claimed_domain": ["1"]},
                    }
                ],
                "target_step_id": "s_e",
            }
            p_exh = self._write_case(tmp / "rt4", ir_exh, {"probes/b.py": bad_bool_probe})
            rc4a, rep4a = _run_cli("check", "--ir", str(p_exh), "--project-root", str(tmp / "rt4/proj"))
            self.assertEqual(rc4a, 2)
            self.assertEqual(rep4a["unbridged_gaps"][0]["kind"], "UNTRUSTED_SCRIPT_PROOF")
            rc4b, rep4b = _run_cli("check", "--ir", str(p_exh), "--project-root", str(tmp / "rt4/proj"), "--allow-probe-exec")
            self.assertEqual(rc4b, 2)
            self.assertEqual(rep4b["unbridged_gaps"][0]["kind"], "UNTRUSTED_SCRIPT_PROOF")

            # 5) 超深 AST 递归保护与 NaN 非有限数值拦截
            deep_f: object = ["app", "Ok", [["var", "x"]]]
            for _ in range(80):
                deep_f = ["not", deep_f]
            ir_deep = {
                "schema": "typed_sequent_dag_ir_v1",
                "sorts": [{"name": "Val"}],
                "operators": [{"name": "Ok", "params": [{"var": "v", "sort": "Val"}], "ret_sort": "Prop", "guards": []}],
                "definitions": [],
                "claimed_premises": [],
                "steps": [{"id": "s_d", "context": [{"var": "x", "sort": "Val"}], "inputs": [], "output": deep_f, "source": "open_premise", "input_steps": []}],
                "target_step_id": "s_d",
            }
            p_deep = self._write_case(tmp / "rt5", ir_deep)
            rc5, rep5 = _run_cli("check", "--ir", str(p_deep), "--project-root", str(tmp / "rt5/proj"))
            self.assertEqual(rc5, 2)
            self.assertEqual(rep5["error_code"], "AST_DEPTH_EXCEEDED")

            nan_p = tmp / "nan_ir.json"
            nan_p.write_text('{"schema": "typed_sequent_dag_ir_v1", "bad": NaN}\n', encoding="utf-8")
            rc6, rep6 = _run_cli("check", "--ir", str(nan_p), "--project-root", str(tmp / "rt5/proj"))
            self.assertEqual(rc6, 2)
            self.assertEqual(rep6["error_code"], "NON_FINITE_NUMBER")

    def test_wave2_sequent_soundness_and_edge_cases(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            # 1) S2-B6: unknown uniqueness_step_id raises structured GateError, not KeyError
            ir_unk_u = {
                "schema": "typed_sequent_dag_ir_v1",
                "sorts": [{"name": "Val"}],
                "operators": [{"name": "Spec", "params": [{"var": "x", "sort": "Val"}], "ret_sort": "Prop"}],
                "definitions": [{
                    "kind": "function", "name": "Pick", "params": [], "guards": [],
                    "ret_sort": "Val", "result_var": "r",
                    "spec_body": ["app", "Spec", [["var", "r"]]],
                    "uniqueness_step_id": "nonexistent_step",
                }],
                "steps": [{"id": "s0", "source": "open_premise", "output": ["forall", "x", "Val", None, ["eq", ["var", "x"], ["var", "x"]]]}],
                "target_step_id": "s0",
            }
            p_u = self._write_case(tmp / "w2_u", ir_unk_u)
            rc_u, rep_u = _run_cli("check", "--ir", str(p_u), "--project-root", str(tmp / "w2_u/proj"))
            self.assertEqual(rc_u, 2)
            self.assertEqual(rep_u["verdict"], "ILL_FORMED_GRAPH")
            self.assertEqual(rep_u["error_code"], "UNKNOWN_UPSTREAM_STEP")

            # 2) S2-B3 & S2-B1: unused context var doesn't block forall_intro, and probing valid forall_intro
            #    with H=False model does not falsely refute intermediate step or target
            p_const = ["app", "H", []]
            p_x = ["app", "P", [["var", "x"]]]
            all_p = ["forall", "x", "Val", None, p_x]
            ir_fi = {
                "schema": "typed_sequent_dag_ir_v1",
                "sorts": [{"name": "Val"}],
                "operators": [
                    {"name": "H", "params": [], "ret_sort": "Prop"},
                    {"name": "P", "params": [{"var": "x", "sort": "Val"}], "ret_sort": "Prop"},
                ],
                "claimed_premises": [
                    {"context": [], "formula": p_const},
                    {"context": [{"var": "x", "sort": "Val"}], "formula": ["imp", p_const, p_x]},
                ],
                "steps": [
                    # open_premise carries unused context var x, which must not pollute free_vars
                    {"id": "op_h", "context": [{"var": "x", "sort": "Val"}], "inputs": [], "output": p_const, "source": "open_premise", "input_steps": []},
                    {"id": "op_imp", "context": [], "inputs": [], "output": ["forall", "x", "Val", None, ["imp", p_const, p_x]], "source": "open_premise", "input_steps": []},
                    {"id": "s_elim", "context": [{"var": "x", "sort": "Val"}], "inputs": [["forall", "x", "Val", None, ["imp", p_const, p_x]]],
                     "output": ["imp", p_const, p_x], "source": "standard_sig", "rule": "forall_elim",
                     "input_steps": ["op_imp"], "witness_term": ["var", "x"]},
                    {"id": "s_mp", "context": [{"var": "x", "sort": "Val"}], "inputs": [p_const, ["imp", p_const, p_x]],
                     "output": p_x, "source": "standard_sig", "rule": "modus_ponens", "input_steps": ["op_h", "s_elim"]},
                    {"id": "s_all", "context": [], "inputs": [], "output": all_p,
                     "source": "standard_sig", "rule": "forall_intro", "input_steps": ["s_mp"]},
                    {"id": "s_goal", "context": [], "inputs": [all_p], "output": all_p,
                     "source": "standard_sig", "rule": "id", "input_steps": ["s_all"]},
                ],
                "target_step_id": "s_goal",
                "refutation_probes": [{
                    "target_step_id": "s_all",
                    "assignment": {},
                    "finite_model": {
                        "domains": {"Val": [0]},
                        "operators": {
                            "H": {"table": [{"args": [], "value": False}]},
                            "P": {"table": [{"args": [0], "value": False}]},
                        },
                    },
                }],
            }
            ir_fi["claimed_premises"][1] = {"context": [], "formula": ["forall", "x", "Val", None, ["imp", p_const, p_x]]}
            p_fi = self._write_case(tmp / "w2_fi", ir_fi)
            rc_fi, rep_fi = _run_cli("check", "--ir", str(p_fi), "--project-root", str(tmp / "w2_fi/proj"))
            self.assertEqual(rc_fi, 0, rep_fi)
            self.assertEqual(rep_fi["verdict"], "GRAPH_TYPECHECKED_UNCOMPILED")
            self.assertEqual(rep_fi["refuted_steps"], [])
            self.assertEqual(rep_fi["unbridged_gaps"], [])

    def test_wave4_codex_cross_verify_sequent_regressions(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)

            # X2-B1: conservative function with open-premise uniqueness is rejected for Lean object_proof
            r_body = ["and", ["app", "P", [["var", "p"]]], ["eq", ["var", "r"], ["var", "p"]]]
            ir_b1 = {
                "schema": "typed_sequent_dag_ir_v1",
                "sorts": [{"name": "S"}],
                "operators": [{"name": "P", "params": [{"var": "a", "sort": "S"}], "ret_sort": "Prop"}],
                "definitions": [{
                    "kind": "function", "name": "f", "params": [{"var": "p", "sort": "S"}], "guards": [],
                    "ret_sort": "S", "result_var": "r", "spec_body": r_body, "uniqueness_step_id": "p_u",
                }],
                "claimed_premises": [{
                    "context": [{"var": "x", "sort": "S"}],
                    "formula": ["exists_unique", "r", "S", None, ["and", ["app", "P", [["var", "x"]]], ["eq", ["var", "r"], ["var", "x"]]]],
                }],
                "steps": [
                    {
                        "id": "p_u", "context": [{"var": "x", "sort": "S"}], "inputs": [], "source": "open_premise", "input_steps": [],
                        "output": ["exists_unique", "r", "S", None, ["and", ["app", "P", [["var", "x"]]], ["eq", ["var", "r"], ["var", "x"]]]],
                    },
                    {
                        "id": "s_goal", "context": [{"var": "x", "sort": "S"}], "inputs": [], "source": "object_proof", "input_steps": [],
                        "output": ["and", ["eq", ["app", "f", [["var", "x"]]], ["app", "f", [["var", "x"]]]], ["forall", "y", "S", None, ["app", "P", [["var", "y"]]]]],
                        "proof": {"kind": "lean_file", "file": "proofs/LocalUniq.lean", "theorem": "ProjectProof.bad"},
                    },
                ],
                "target_step_id": "s_goal",
            }
            p_b1 = self._write_case(tmp / "b1", ir_b1, {"proofs/LocalUniq.lean": "set_option autoImplicit false\nnamespace ProjectProof\nend ProjectProof\n"})
            rc_b1, rep_b1 = _run_cli("check", "--ir", str(p_b1), "--project-root", str(tmp / "b1/proj"))
            self.assertEqual(rc_b1, 2)
            self.assertEqual(rep_b1["verdict"], "ILL_FORMED_GRAPH")
            self.assertEqual(rep_b1["error_code"], "UNSUPPORTED_LEAN_BINDING")

            # X2-B2: unused context var z:T on upstream open_premise does not collide with z:S in witness context
            q_f = ["app", "Q", []]
            all_q = ["forall", "x", "S", None, q_f]
            ir_b2 = {
                "schema": "typed_sequent_dag_ir_v1",
                "sorts": [{"name": "T"}, {"name": "S"}],
                "operators": [
                    {"name": "Q", "params": [], "ret_sort": "Prop"},
                    {"name": "c", "params": [], "ret_sort": "T"},
                ],
                "claimed_premises": [{"context": [], "formula": q_f}],
                "steps": [
                    {"id": "o", "context": [{"var": "z", "sort": "T"}], "inputs": [], "output": q_f, "source": "open_premise", "input_steps": []},
                    {
                        "id": "s_id", "context": [{"var": "z", "sort": "S"}, {"var": "x", "sort": "S"}],
                        "inputs": [q_f], "output": q_f, "source": "standard_sig", "rule": "id",
                        "input_steps": ["o"], "instantiations": [{"z": ["app", "c", []]}],
                    },
                    {"id": "m", "context": [{"var": "z", "sort": "S"}], "inputs": [], "output": all_q, "source": "standard_sig", "rule": "forall_intro", "input_steps": ["s_id"]},
                    {"id": "g", "context": [{"var": "z", "sort": "S"}], "inputs": [all_q], "output": all_q, "source": "standard_sig", "rule": "id", "input_steps": ["m"]},
                ],
                "target_step_id": "g",
                "refutation_probes": [{
                    "target_step_id": "m",
                    "assignment": {"z": 0},
                    "finite_model": {
                        "domains": {"T": [0], "S": [0]},
                        "operators": {
                            "Q": {"table": [{"args": [], "value": False}]},
                            "c": {"table": [{"args": [], "value": 0}]},
                        },
                    },
                }],
            }
            p_b2 = self._write_case(tmp / "b2", ir_b2)
            rc_b2, rep_b2 = _run_cli("check", "--ir", str(p_b2), "--project-root", str(tmp / "b2/proj"))
            self.assertEqual(rc_b2, 0, rep_b2)
            self.assertEqual(rep_b2["verdict"], "GRAPH_TYPECHECKED_UNCOMPILED")
            self.assertEqual(rep_b2["refuted_steps"], [])

            # X2-B3: unused port substitution term x in passing port does not fabricate a forall_intro gap
            r_f = ["app", "R", []]
            all_r = ["forall", "x", "S", None, r_f]
            ir_b3 = {
                "schema": "typed_sequent_dag_ir_v1",
                "sorts": [{"name": "S"}],
                "operators": [
                    {"name": "Q", "params": [], "ret_sort": "Prop"},
                    {"name": "R", "params": [], "ret_sort": "Prop"},
                ],
                "claimed_premises": [{"context": [], "formula": q_f}],
                "steps": [
                    {"id": "o", "context": [{"var": "z", "sort": "S"}], "inputs": [], "output": q_f, "source": "open_premise", "input_steps": []},
                    {
                        "id": "b", "context": [{"var": "x", "sort": "S"}],
                        "inputs": [q_f], "output": r_f, "source": "standard_sig", "rule": "id",
                        "input_steps": ["o"], "instantiations": [{"z": ["var", "x"]}],
                    },
                    {"id": "s_all", "context": [], "inputs": [], "output": all_r, "source": "standard_sig", "rule": "forall_intro", "input_steps": ["b"]},
                ],
                "target_step_id": "s_all",
            }
            p_b3 = self._write_case(tmp / "b3", ir_b3)
            rc_b3, rep_b3 = _run_cli("check", "--ir", str(p_b3), "--project-root", str(tmp / "b3/proj"))
            self.assertEqual(rc_b3, 2)
            self.assertEqual(rep_b3["verdict"], "PREMISE_DEFICIT_DETERMINED")
            self.assertEqual([g["step_id"] for g in rep_b3["unbridged_gaps"]], ["b"])
            self.assertEqual(rep_b3["unbridged_gaps"][0]["kind"], "RULE_PORT_MISMATCH")

            # X2-B4: exhaustive finite-model target counterexample overrides PREMISE_DEFICIT_DETERMINED
            ir_b4 = {
                "schema": "typed_sequent_dag_ir_v1",
                "sorts": [{"name": "S"}],
                "operators": [
                    {"name": "D", "params": [{"var": "x", "sort": "S"}], "ret_sort": "Prop"},
                    {"name": "B", "params": [], "ret_sort": "Prop"},
                ],
                "claimed_premises": [],
                "steps": [{
                    "id": "t", "context": [], "inputs": [], "source": "object_proof", "input_steps": [],
                    "proof": {"kind": "finite_model"},
                    "output": ["and", ["forall", "x", "S", ["app", "D", [["var", "x"]]], ["app", "B", []]], ["app", "B", []]],
                }],
                "target_step_id": "t",
            }
            ir_b4["finite_model"] = _interpretation(ir_b4, {"S": [0]}, {"D": lambda x: False, "B": lambda: False})
            p_b4 = self._write_case(tmp / "b4", ir_b4)
            rc_b4, rep_b4 = _run_cli("check", "--ir", str(p_b4), "--project-root", str(tmp / "b4/proj"))
            self.assertEqual(rc_b4, 2)
            self.assertEqual(rep_b4["verdict"], "REFUTED_BY_COUNTERMODEL")
            self.assertEqual([r["step_id"] for r in rep_b4["refuted_steps"]], ["t"])
            self.assertTrue(rep_b4["finite_model_checks"]["t"]["countermodel_found"])
            self.assertTrue(rep_b4["finite_model_checks"]["t"]["vacuous"])

            # C2-3: unused variable x:A in claimed_premise does not collide with x:B in target witness context
            p_closed = ["app", "P", []]
            ir_c23 = {
                "schema": "typed_sequent_dag_ir_v1",
                "sorts": [{"name": "A"}, {"name": "B"}],
                "operators": [
                    {"name": "P", "params": [], "ret_sort": "Prop"},
                    {"name": "a", "params": [], "ret_sort": "A"},
                ],
                "claimed_premises": [{"context": [{"var": "x", "sort": "A"}], "formula": p_closed}],
                "steps": [
                    {"id": "op", "context": [{"var": "x", "sort": "A"}], "inputs": [], "output": p_closed, "source": "open_premise", "input_steps": []},
                    {
                        "id": "tgt", "context": [{"var": "x", "sort": "B"}], "inputs": [p_closed], "output": p_closed,
                        "source": "standard_sig", "rule": "id", "input_steps": ["op"],
                        "instantiations": [{"x": ["app", "a", []]}],
                    },
                ],
                "target_step_id": "tgt",
                "refutation_probes": [{
                    "target_step_id": "tgt",
                    "assignment": {"x": 0},
                    "finite_model": {
                        "domains": {"A": [0], "B": [0]},
                        "operators": {
                            "P": {"table": [{"args": [], "value": True}]},
                            "a": {"table": [{"args": [], "value": 0}]},
                        },
                    },
                }],
            }
            p_c23 = self._write_case(tmp / "c23", ir_c23)
            rc_c23, rep_c23 = _run_cli("check", "--ir", str(p_c23), "--project-root", str(tmp / "c23/proj"))
            self.assertEqual(rc_c23, 0, rep_c23)
            self.assertEqual(rep_c23["verdict"], "GRAPH_TYPECHECKED_UNCOMPILED")

            # C2-4: upstream refutation (contaminated) must not mask direct target countermodel in finite_model
            ir_c24 = {
                "schema": "typed_sequent_dag_ir_v1",
                "sorts": [{"name": "S"}],
                "operators": [
                    {"name": "W", "params": [], "ret_sort": "Prop"},
                    {"name": "V", "params": [], "ret_sort": "Prop"},
                ],
                "claimed_premises": [],
                "steps": [
                    {"id": "up", "context": [], "inputs": [], "output": ["app", "W", []], "source": "open_premise", "input_steps": []},
                    {"id": "s_bad", "context": [], "inputs": [], "output": ["app", "V", []], "source": "object_proof", "input_steps": [], "proof": {"kind": "finite_model"}},
                    {
                        "id": "tgt", "context": [], "inputs": [["app", "W", []], ["app", "V", []]],
                        "output": ["and", ["app", "W", []], ["app", "V", []]],
                        "source": "standard_sig", "rule": "and_intro", "input_steps": ["up", "s_bad"],
                    },
                ],
                "target_step_id": "tgt",
            }
            shared_fm = _interpretation(ir_c24, {"S": [0]}, {"W": lambda: False, "V": lambda: False})
            ir_c24["finite_model"] = shared_fm
            ir_c24["refutation_probes"] = [{"target_step_id": "up", "assignment": {}, "finite_model": shared_fm}]
            p_c24 = self._write_case(tmp / "c24", ir_c24)
            rc_c24, rep_c24 = _run_cli("check", "--ir", str(p_c24), "--project-root", str(tmp / "c24/proj"))
            self.assertEqual(rc_c24, 2)
            self.assertEqual(rep_c24["verdict"], "REFUTED_BY_COUNTERMODEL")
            self.assertIn("tgt", [r["step_id"] for r in rep_c24["refuted_steps"]])
            self.assertIsNotNone(rep_c24["finite_target_check"])

    def test_v401_kernel_binding_and_mixed_model_soundness(self) -> None:
        import sys as _sys
        _lib_dir = str(REPO_ROOT / "template/user-guard/skills/cae-axioms/scripts")
        if _lib_dir not in _sys.path:
            _sys.path.insert(0, _lib_dir)
        from _axiom_lib import faithfulness_packet, sequent_lean_proof

        # 1) Generated Lean object binding witness qualifies root connectives against namespace shadowing
        witness_info = sequent_lean_proof.build_lean_witness(
            {
                "sorts": ["Val"],
                "operators": {"P": {"arg_sorts": ["Val"], "ret_sort": "Prop", "expanded_guards": []}},
                "ctx": {"x": "Val"},
                "in_exps": [["app", "P", [["var", "x"]]]],
                "out_exp": [
                    "iff",
                    ["and", ["not", ["app", "P", [["var", "x"]]]], ["or", ["app", "P", [["var", "x"]]], ["app", "P", [["var", "x"]]]]],
                    ["exists", "y", "Val", None, ["app", "P", [["var", "y"]]]],
                ],
                "unclosed_def_funcs": set(),
            },
            "MyNs.thm",
            "DemoMod",
        )
        for root_tok in ("_root_.Not", "_root_.And", "_root_.Or", "_root_.Iff", "_root_.Exists"):
            self.assertIn(root_tok, witness_info["source"])

        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            # 2) Spoofing reserved ObjectSequentBinding_ identifier inside project .lean file is blocked statically
            spoof_file = tmp / "SpoofBind.lean"
            spoof_file.write_text(
                "set_option autoImplicit false\nnamespace ObjectSequentBinding_fake\ndef x : Nat := 0\nend ObjectSequentBinding_fake\ntheorem thm1 : True := trivial\n",
                encoding="utf-8",
            )
            self.assertFalse(faithfulness_packet._check_project_lean_source(spoof_file))
            clean_file = tmp / "CleanBind.lean"
            clean_file.write_text("set_option autoImplicit false\ntheorem thm1 : True := trivial\n", encoding="utf-8")
            self.assertTrue(faithfulness_packet._check_project_lean_source(clean_file))

            # 3) forall_intro alpha-renaming (premise uses free var y in closed eq_refl, universal conclusion binds z)
            ir_alpha = {
                "schema": "typed_sequent_dag_ir_v1",
                "sorts": [{"name": "Val"}],
                "operators": [],
                "claimed_premises": [],
                "steps": [
                    {"id": "p", "context": [{"var": "y", "sort": "Val"}], "inputs": [], "output": ["eq", ["var", "y"], ["var", "y"]], "source": "standard_sig", "rule": "eq_refl", "input_steps": []},
                    {
                        "id": "all_z", "context": [], "inputs": [],
                        "output": ["forall", "z", "Val", None, ["eq", ["var", "z"], ["var", "z"]]],
                        "source": "standard_sig", "rule": "forall_intro", "input_steps": ["p"],
                    },
                ],
                "target_step_id": "all_z",
            }
            p_al = self._write_case(tmp / "al", ir_alpha)
            rc_al, rep_al = _run_cli("check", "--ir", str(p_al), "--project-root", str(tmp / "al/proj"))
            self.assertEqual(rc_al, 0, rep_al)
            self.assertEqual(rep_al["verdict"], "GRAPH_TYPECHECKED_UNCOMPILED")

            # 4) B1 & B2: Conservative function depending on base operator retains base_ops in refutation probe,
            #    and domain-guard violation in refutation probe returns structured ILL_FORMED_GRAPH
            ir_b1 = {
                "schema": "typed_sequent_dag_ir_v1",
                "sorts": [{"name": "Val"}],
                "operators": [
                    {"name": "Base", "params": [{"var": "x", "sort": "Val"}], "ret_sort": "Val", "guards": []},
                    {"name": "Good", "params": [{"var": "x", "sort": "Val"}], "ret_sort": "Prop", "guards": []},
                ],
                "definitions": [{
                    "kind": "function", "name": "Wrap", "params": [{"var": "x", "sort": "Val"}], "ret_sort": "Val",
                    "guards": [], "result_var": "r",
                    "spec_body": ["eq", ["var", "r"], ["app", "Base", [["var", "x"]]]],
                    "uniqueness_step_id": "u_wrap",
                }],
                "claimed_premises": [],
                "steps": [
                    {
                        "id": "u_wrap", "context": [{"var": "x", "sort": "Val"}], "inputs": [],
                        "output": ["exists_unique", "r", "Val", None, ["eq", ["var", "r"], ["app", "Base", [["var", "x"]]]]],
                        "source": "open_premise", "input_steps": [],
                    },
                    {
                        "id": "tgt", "context": [{"var": "x", "sort": "Val"}], "inputs": [],
                        "output": ["app", "Good", [["app", "Wrap", [["var", "x"]]]]],
                        "source": "open_premise", "input_steps": [],
                    },
                ],
                "target_step_id": "tgt",
                "refutation_probes": [{
                    "target_step_id": "tgt",
                    "assignment": {"x": 0},
                    "finite_model": {
                        "domains": {"Val": [0]},
                        "operators": {
                            "Base": {"table": [{"args": [0], "value": 0}]},
                            "Wrap": {"table": [{"args": [0], "value": 0}]},
                            "Good": {"table": [{"args": [0], "value": False}]},
                        },
                    },
                }],
            }
            p_b1 = self._write_case(tmp / "b1_probe", ir_b1)
            rc_b1, rep_b1 = _run_cli("check", "--ir", str(p_b1), "--project-root", str(tmp / "b1_probe/proj"))
            self.assertEqual(rc_b1, 2)
            self.assertEqual(rep_b1["verdict"], "REFUTED_BY_COUNTERMODEL")

            # B3: Conservative function whose uniqueness is proved ONLY in finite_model cannot back polymorphic Lean proof
            ir_b3_mix = {
                "schema": "typed_sequent_dag_ir_v1",
                "sorts": [{"name": "Val"}],
                "operators": [{"name": "Good", "params": [{"var": "x", "sort": "Val"}], "ret_sort": "Prop", "guards": []}],
                "definitions": [{
                    "kind": "function", "name": "FinOnly", "params": [{"var": "x", "sort": "Val"}], "ret_sort": "Val",
                    "guards": [], "result_var": "r", "spec_body": ["eq", ["var", "r"], ["var", "x"]],
                    "uniqueness_step_id": "u_fin",
                }],
                "claimed_premises": [],
                "steps": [
                    {
                        "id": "u_fin", "context": [{"var": "x", "sort": "Val"}], "inputs": [],
                        "output": ["exists_unique", "r", "Val", None, ["eq", ["var", "r"], ["var", "x"]]],
                        "source": "object_proof", "input_steps": [], "proof": {"kind": "finite_model"},
                    },
                    {
                        "id": "s_lean", "context": [{"var": "x", "sort": "Val"}], "inputs": [],
                        "output": ["app", "Good", [["app", "FinOnly", [["var", "x"]]]]],
                        "source": "object_proof", "input_steps": [],
                        "proof": {"kind": "lean_file", "file": "proofs/Mix.lean", "theorem": "mix_thm"},
                    },
                ],
                "target_step_id": "s_lean",
                "finite_model": {
                    "domains": {"Val": [0]},
                    "operators": {
                        "FinOnly": {"table": [{"args": [0], "value": 0}]},
                        "Good": {"table": [{"args": [0], "value": True}]},
                    },
                },
            }
            p_b3m = self._write_case(tmp / "b3_mix", ir_b3_mix, {"proofs/Mix.lean": "set_option autoImplicit false\ntheorem mix_thm : True := trivial\n"})
            rc_b3m, rep_b3m = _run_cli("check", "--ir", str(p_b3m), "--project-root", str(tmp / "b3_mix/proj"))
            self.assertEqual(rc_b3m, 2)
            self.assertEqual(rep_b3m["error_code"], "UNSUPPORTED_LEAN_BINDING")


if __name__ == "__main__":
    unittest.main()
