# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""Offline regression & red-team tests for cae-axioms carrier_propagation, ontology_mode, 2A.5.c/d, and 2B portfolio."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
AXIOM_GATE = REPO_ROOT / "template" / "user-guard" / "skills" / "cae-axioms" / "scripts" / "axiom_gate.py"


def _run_gate(*args: str) -> tuple[int, dict]:
    proc = subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(AXIOM_GATE), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise AssertionError(
            f"Non-JSON output (rc={proc.returncode}):\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        ) from exc
    return proc.returncode, payload


class TestAxiomsPortfolioAndCarrierOffline(unittest.TestCase):
    def _make_anchor(self, tdir: Path, name: str = "paper.txt") -> dict:
        src = tdir / name
        src.write_text("Eq(30) omits jumps\nCode uses full matrix\nLHS stays in span\n", encoding="utf-8")
        return {
            "type": "source_anchor",
            "file": name,
            "line_start": 1,
            "line_end": 2,
            "excerpt": "Code uses full matrix",
        }

    def _build_passed_core_case(self, tdir: Path, filename: str, anchor: dict, *, with_pair: bool = False) -> Path:
        cf = tdir / filename
        rc, out = _run_gate("init", "--profile", "core", "--case", str(cf), "--project-root", str(tdir), "--subject", filename)
        self.assertEqual(rc, 0, out)
        l2_payload = {
            "decision_basis_explicit": True,
            "decision_basis_witnesses": [anchor],
            "declared_constraints": [
                {"name": "c1", "objective_role": "necessary_only", "witnesses": [anchor]},
                {"name": "c2", "objective_role": "necessary_only", "witnesses": [anchor]},
            ],
            "witnesses": [anchor],
        }
        if with_pair:
            l2_payload["constraint_pairs"] = [
                {
                    "constraint_a": "c1",
                    "constraint_b": "c2",
                    "relation": "juxtaposed",
                    "claimed_hierarchy": False,
                    "explicit_preference_declared": True,
                }
            ]
        stages = [
            ("L0_WELLFORMED", {"wellformed_guards": [{"expression": "g", "status": "satisfied", "witnesses": [anchor]}], "witnesses": [anchor]}),
            ("L1_ROOT_CONSISTENCY", {"root_premises_satisfiable": True, "modules": [{"name": "m", "status": "consistent", "witnesses": [anchor]}], "witnesses": [anchor]}),
            ("L2_CONSTRAINT_ROLE", l2_payload),
            (
                "L3_EMPIRICAL_EXIT",
                {
                    "internal_verification": {"status": "passed"},
                    "external_validation": {"status": "not_executed"},
                    "review_exit": {
                        "exit_kind": "non_reflexive_textual",
                        "target_exogenous": True,
                        "target_exogeneity_basis": "text",
                        "exit_basis_ref": "B",
                        "exit_witnesses": [anchor],
                    },
                    "witnesses": [anchor],
                },
            ),
        ]
        for st, pl in stages:
            pf = tdir / f"{filename}_{st}.json"
            pf.write_text(json.dumps(pl), encoding="utf-8")
            rc, out = _run_gate("advance", "--case", str(cf), "--stage", st, "--payload", str(pf))
            self.assertEqual(rc, 0, out)
        return cf

    def test_01_carrier_propagation_and_ontology_mode(self) -> None:
        with tempfile.TemporaryDirectory(prefix="axioms-vnext-") as td:
            tdir = Path(td)
            anchor = self._make_anchor(tdir)

            # isolated_carrier_erratum without witnesses -> fail
            c1 = tdir / "c1.json"
            _run_gate("init", "--profile", "cae", "--case", str(c1), "--project-root", str(tdir), "--subject", "c1")
            p0_bad = tdir / "p0_bad.json"
            p0_bad.write_text(json.dumps({
                "domain_guards": [{"expression": "T>0", "status": "satisfied", "witnesses": [anchor]}],
                "carrier_propagation": "isolated_carrier_erratum",
                "witnesses": [anchor],
            }), encoding="utf-8")
            rc, out = _run_gate("advance", "--case", str(c1), "--stage", "S0_TYPING", "--payload", str(p0_bad))
            self.assertNotEqual(rc, 0)
            self.assertEqual(out["error_code"], "MISSING_OBJECTIVE_WITNESS")

            # isolated_carrier_erratum + verdict="conflict" -> CONTRADICTORY_CARRIER_ISOLATION
            p0_contra = tdir / "p0_contra.json"
            p0_contra.write_text(json.dumps({
                "domain_guards": [{"expression": "T>0", "status": "satisfied", "witnesses": [anchor]}],
                "carrier_propagation": "isolated_carrier_erratum",
                "carrier_isolation_witnesses": [anchor],
                "verdict": "conflict",
                "witnesses": [anchor],
            }), encoding="utf-8")
            rc, out = _run_gate("advance", "--case", str(c1), "--stage", "S0_TYPING", "--payload", str(p0_contra))
            self.assertNotEqual(rc, 0)
            self.assertEqual(out["error_code"], "CONTRADICTORY_CARRIER_ISOLATION")

            # unverified -> non-locking UNVERIFIED_CARRIER_PROPAGATION (case stays INIT)
            p0_unv = tdir / "p0_unv.json"
            p0_unv.write_text(json.dumps({
                "domain_guards": [{"expression": "T>0", "status": "satisfied", "witnesses": [anchor]}],
                "carrier_propagation": "unverified",
                "witnesses": [anchor],
            }), encoding="utf-8")
            rc, out = _run_gate("advance", "--case", str(c1), "--stage", "S0_TYPING", "--payload", str(p0_unv))
            self.assertNotEqual(rc, 0)
            self.assertEqual(out["error_code"], "UNVERIFIED_CARRIER_PROPAGATION")
            _, rep = _run_gate("report", "--case", str(c1), "--readonly")
            self.assertEqual(rep["current_state"], "INIT")

            # isolated_carrier_erratum with witnesses -> pass S0, discrete_operator_or_rom S1, block mode switch at S2
            p0_ok = tdir / "p0_ok.json"
            p0_ok.write_text(json.dumps({
                "domain_guards": [{"expression": "T>0", "status": "satisfied", "witnesses": [anchor]}],
                "carrier_propagation": "isolated_carrier_erratum",
                "carrier_isolation_witnesses": [anchor],
                "witnesses": [anchor],
            }), encoding="utf-8")
            rc, out = _run_gate("advance", "--case", str(c1), "--stage", "S0_TYPING", "--payload", str(p0_ok))
            self.assertEqual(rc, 0, out)

            p1_ok = tdir / "p1_ok.json"
            p1_ok.write_text(json.dumps({
                "ontology_mode": "discrete_operator_or_rom",
                "modules": [{"name": "dg", "status": "consistent", "witnesses": [anchor]}],
                "witnesses": [anchor],
            }), encoding="utf-8")
            rc, out = _run_gate("advance", "--case", str(c1), "--stage", "S1_ROOT_MEASURE", "--payload", str(p1_ok))
            self.assertEqual(rc, 0, out)

            p2_switch = tdir / "p2_switch.json"
            p2_switch.write_text(json.dumps({
                "ontology_mode": "continuum_thermo",
                "symmetry_group": "galilean",
                "formulation_type": "conservative_divergence",
                "witnesses": [anchor],
            }), encoding="utf-8")
            rc, out = _run_gate("advance", "--case", str(c1), "--stage", "S2_SYMMETRY_JUMP", "--payload", str(p2_switch))
            self.assertNotEqual(rc, 0)
            self.assertEqual(out["error_code"], "ONTOLOGY_MODE_MISMATCH")

    def test_02_s4_rom_subclauses_and_witnesses(self) -> None:
        with tempfile.TemporaryDirectory(prefix="axioms-s4-") as td:
            tdir = Path(td)
            anchor = self._make_anchor(tdir)
            cf = tdir / "c_s4.json"
            _run_gate("init", "--profile", "cae", "--case", str(cf), "--project-root", str(tdir), "--subject", "s4")
            for st, pl in [
                ("S0_TYPING", {"domain_guards": [{"expression": "T>0", "status": "satisfied", "witnesses": [anchor]}], "witnesses": [anchor]}),
                ("S1_ROOT_MEASURE", {"ontology_mode": "discrete_operator_or_rom", "modules": [{"name": "m1", "status": "consistent", "witnesses": [anchor]}], "witnesses": [anchor]}),
                ("S2_SYMMETRY_JUMP", {"ontology_mode": "discrete_operator_or_rom", "witnesses": [anchor]}),
                ("S3_CLOSURE_CONSTRAINT", {"closure_assumptions_explicit": True, "closure_witnesses": [anchor], "declared_constraints": [{"name": "c", "prototype": "II", "objective_role": "necessary_only", "witnesses": [anchor]}], "witnesses": [anchor]}),
            ]:
                pf = tdir / f"{st}.json"
                pf.write_text(json.dumps(pl), encoding="utf-8")
                rc, out = _run_gate("advance", "--case", str(cf), "--stage", st, "--payload", str(pf))
                self.assertEqual(rc, 0, out)

            base_s4 = {
                "verification": {"status": "passed"},
                "validation": {"status": "not_executed"},
                "residual_error_separated": True,
                "residual_error_witnesses": [anchor],
                "review_exit": {
                    "exit_kind": "sufficient_certificate",
                    "target_exogenous": True,
                    "target_exogeneity_basis": "physics",
                    "shares_representation_with_generator": False,
                    "has_external_executor": True,
                    "executor_witnesses": [{"type": "lean_theorem", "module": "LogicCore", "theorem": "unsat_monotone_superset"}],
                    "bridge_premise_ref": "B",
                    "bridge_witnesses": [anchor],
                    "actual_state_in_reachable_domain": True,
                    "actual_state_accepted": True,
                    "acceptance_witnesses": [anchor],
                    "sufficient_certificate_kind": "finite_probe_only",
                },
                "witnesses": [anchor],
            }
            s4_ready_case = cf.read_bytes()
            (tdir / "probe.log").write_text("ok=1\nexit_code=0\n", encoding="utf-8")
            valid_s4 = {
                **base_s4,
                "review_exit": {
                    **base_s4["review_exit"],
                    "executor_witnesses": [{
                        "type": "probe_exec",
                        "command": "run",
                        "execute": False,
                        "receipt_file": "probe.log",
                        "recorded_exit_code": 0,
                        "expected_output_substring": "ok=1",
                    }],
                },
            }
            valid_rom = {
                **valid_s4,
                "is_surrogate_or_rom": True,
                "strong_classical_baseline": "CMFD",
                "offline_cost_included": True,
                "offline_cost_witnesses": [anchor],
                "online_complexity_decoupled": True,
                "online_complexity_witnesses": [anchor],
                "subspace_coverage_verified": True,
                "subspace_coverage_witnesses": [anchor],
            }
            required_claims = {
                "online_complexity_decoupled": "ONLINE_COMPLEXITY_NOT_DECOUPLED",
                "subspace_coverage_verified": "SUBSPACE_COVERAGE_UNBOUNDED",
            }
            claim_groups = (
                tuple(required_claims),
                ("online_complexity_decoupled",),
                ("subspace_coverage_verified",),
            )
            for absent_fields in claim_groups:
                for absence_kind in ("omitted", "null"):
                    with self.subTest(absent_fields=absent_fields, absence_kind=absence_kind):
                        cf.write_bytes(s4_ready_case)
                        payload = dict(valid_rom)
                        for field in absent_fields:
                            if absence_kind == "omitted":
                                payload.pop(field)
                            else:
                                payload[field] = None
                        incomplete = tdir / "s4_incomplete.json"
                        incomplete.write_text(json.dumps(payload), encoding="utf-8")
                        rc, out = _run_gate("advance", "--case", str(cf), "--stage", "S4_LOCAL_SPECTRAL_VV", "--payload", str(incomplete))
                        self.assertNotEqual(rc, 0, out)
                        codes = {item["code"] for item in out["structured_issues"]}
                        self.assertTrue({required_claims[field] for field in absent_fields} <= codes, out)

            for name, payload in (("rom", valid_rom), ("nonrom", valid_s4)):
                with self.subTest(valid_payload=name):
                    cf.write_bytes(s4_ready_case)
                    valid = tdir / "s4_valid.json"
                    valid.write_text(json.dumps(payload), encoding="utf-8")
                    rc, out = _run_gate("advance", "--case", str(cf), "--stage", "S4_LOCAL_SPECTRAL_VV", "--payload", str(valid))
                    self.assertEqual(rc, 0, out)
                    self.assertEqual(out["current_state"], "STRUCTURE_PASSED")

            cf.write_bytes(s4_ready_case)
            p_non_rom = tdir / "s4_nonrom.json"
            p_non_rom.write_text(json.dumps({**base_s4, "is_surrogate_or_rom": False, "online_complexity_decoupled": True}), encoding="utf-8")
            rc, out = _run_gate("advance", "--case", str(cf), "--stage", "S4_LOCAL_SPECTRAL_VV", "--payload", str(p_non_rom))
            self.assertNotEqual(rc, 0)
            self.assertEqual(out["error_code"], "SCHEMA_VALUE_ERROR")

            p_no_wit = tdir / "s4_nowit.json"
            p_no_wit.write_text(json.dumps({
                **base_s4,
                "is_surrogate_or_rom": True,
                "strong_classical_baseline": "CMFD",
                "offline_cost_included": True,
                "offline_cost_witnesses": [anchor],
                "online_complexity_decoupled": True,
            }), encoding="utf-8")
            rc, out = _run_gate("advance", "--case", str(cf), "--stage", "S4_LOCAL_SPECTRAL_VV", "--payload", str(p_no_wit))
            self.assertNotEqual(rc, 0)
            self.assertEqual(out["error_code"], "MISSING_OBJECTIVE_WITNESS")

            p_fail = tdir / "s4_fail.json"
            p_fail.write_text(json.dumps({
                **base_s4,
                "is_surrogate_or_rom": True,
                "strong_classical_baseline": "CMFD",
                "offline_cost_included": True,
                "offline_cost_witnesses": [anchor],
                "online_complexity_decoupled": False,
                "subspace_coverage_verified": False,
            }), encoding="utf-8")
            rc, out = _run_gate("advance", "--case", str(cf), "--stage", "S4_LOCAL_SPECTRAL_VV", "--payload", str(p_fail))
            self.assertNotEqual(rc, 0)
            codes = {it["code"] for it in out["structured_issues"]}
            self.assertTrue({"ONLINE_COMPLEXITY_NOT_DECOUPLED", "SUBSPACE_COVERAGE_UNBOUNDED"} <= codes)

    def test_03_portfolio_transitive_bleaching_and_clean_room_isolation(self) -> None:
        with tempfile.TemporaryDirectory(prefix="axioms-port-") as td:
            tdir = Path(td)
            anchor = self._make_anchor(tdir)

            # A = HALT_ROOT_CONFLICT (derivation_propagated), B = INIT, C = STRUCTURE_PASSED with constraint_pairs
            c_a = tdir / "case_a.json"
            _run_gate("init", "--profile", "cae", "--case", str(c_a), "--project-root", str(tdir), "--subject", "A")
            p_a = tdir / "p_a.json"
            p_a.write_text(json.dumps({
                "domain_guards": [{"expression": "T>0", "status": "satisfied", "witnesses": [anchor]}],
                "carrier_propagation": "derivation_propagated",
                "witnesses": [anchor],
            }), encoding="utf-8")
            _run_gate("advance", "--case", str(c_a), "--stage", "S0_TYPING", "--payload", str(p_a))

            c_b = tdir / "case_b.json"
            _run_gate("init", "--profile", "core", "--case", str(c_b), "--project-root", str(tdir), "--subject", "B")
            c_c = self._build_passed_core_case(tdir, "case_c.json", anchor, with_pair=True)

            port = tdir / "portfolio.json"
            _run_gate("portfolio-init", "--portfolio", str(port), "--project-root", str(tdir), "--subject", "rt")
            # Register A as carrier_erratum to test H4 anti-bleaching + H3 2-hop transitive propagation
            _run_gate("portfolio-register", "--portfolio", str(port), "--claim-id", "A", "--claim-kind", "carrier_erratum", "--case", str(c_a))
            _run_gate("portfolio-register", "--portfolio", str(port), "--claim-id", "B", "--claim-kind", "core_proposition", "--case", str(c_b), "--depends-on", "A")
            _run_gate("portfolio-register", "--portfolio", str(port), "--claim-id", "C", "--claim-kind", "core_proposition", "--case", str(c_c), "--depends-on", "B")

            rc, out = _run_gate("portfolio-check", "--portfolio", str(port))
            self.assertNotEqual(rc, 0)
            codes = {it["code"] for it in out["issues"]}
            self.assertIn("PORTFOLIO_CARRIER_ERRATUM_PROPAGATED", codes)
            self.assertTrue(
                any(it["code"] == "PORTFOLIO_UPSTREAM_CONFLICT_INHERITED" and it["claim_id"] == "C" and it["upstream_claim_id"] == "A" for it in out["issues"])
            )

            # H1: relation stripped in blind_stages; sibling exclusion works; H2 rejects non-case file; M2 rejects portfolio.json include
            pkt = tdir / "pkt_c"
            rc, out = _run_gate("export-packet", "--case", str(c_c), "--output-dir", str(pkt), "--portfolio", str(port))
            self.assertEqual(rc, 0, out)
            mf = json.loads((pkt / "manifest.json").read_text(encoding="utf-8"))
            l2 = next(s for s in mf["blind_stages"] if s.get("stage") == "L2_CONSTRAINT_ROLE")
            self.assertNotIn("relation", l2["carried_facts"]["constraint_pairs"][0])
            self.assertIn("portfolio.json", mf["excluded_sibling_paths"])

            rc, out_h2 = _run_gate("export-packet", "--case", str(c_c), "--output-dir", str(tdir / "pkt_h2"), "--exclude-sibling-case", str(tdir / "paper.txt"))
            self.assertNotEqual(rc, 0)
            self.assertIn(out_h2["error_code"], {"INVALID_JSON", "UNSUPPORTED_SCHEMA_VERSION", "PORTFOLIO_SCHEMA_ERROR"})

            rc, out_m2 = _run_gate("export-packet", "--case", str(c_c), "--output-dir", str(tdir / "pkt_m2"), "--include-path", "portfolio.json")
            self.assertNotEqual(rc, 0)
            self.assertEqual(out_m2["error_code"], "PACKET_SELF_EVAL_LEAK_FORBIDDEN")

            # H7: effective_claim_hash swap detection
            c_data = json.loads(c_c.read_text(encoding="utf-8"))
            c_data["effective_claim_hash"] = "0" * 64
            c_c.write_text(json.dumps(c_data), encoding="utf-8")
            rc, out_h7 = _run_gate("portfolio-check", "--portfolio", str(port))
            self.assertNotEqual(rc, 0)
            self.assertTrue(any(it["code"] == "PORTFOLIO_CASE_EFFECTIVE_CLAIM_MISMATCH" for it in out_h7["issues"]))


if __name__ == "__main__":
    unittest.main()
