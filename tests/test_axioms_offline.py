# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""tests/test_axioms_offline.py - cae-axioms 软公理分册、双档硬公理状态机、净室复演与纯核 Lean 4 反空真门禁离线回归。"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
AXIOMS_DIR = REPO_ROOT / "template" / "user-guard" / "skills" / "cae-axioms"
GATE_SCRIPT = AXIOMS_DIR / "scripts" / "axiom_gate.py"
LEAN_DIR = AXIOMS_DIR / "lean"


def _run_gate(*args: str, cwd: Path = REPO_ROOT, timeout: int | None = None, heartbeat_sec: int = 30) -> tuple[int, dict]:
    is_real_lean = any(a in ("--run-lean", "--wsl-lean") for a in args)
    effective_timeout = timeout if timeout is not None else (300 if is_real_lean else 30)
    cmd = [sys.executable, "-B", "-X", "utf8", str(GATE_SCRIPT), *args]
    if not is_real_lean:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=effective_timeout,
        )
        stdout, stderr, returncode = proc.stdout, proc.stderr, proc.returncode
    else:
        # 真实 Lean 编译与真内核重放耗时受本机负载影响较大：改用周期心跳进度提醒 + 宽松防挂死兜底，
        # 避免短硬限时误杀正常编译，同时在真死锁时及时终止子进程树。
        import time as _time
        started = _time.monotonic()
        with subprocess.Popen(
            cmd,
            cwd=str(cwd),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        ) as child:
            while True:
                elapsed = _time.monotonic() - started
                remaining = effective_timeout - elapsed
                if remaining <= 0:
                    child.kill()
                    stdout, stderr = child.communicate()
                    raise subprocess.TimeoutExpired(cmd, effective_timeout, output=stdout, stderr=stderr)
                try:
                    stdout, stderr = child.communicate(timeout=min(heartbeat_sec, remaining))
                    returncode = child.returncode
                    break
                except subprocess.TimeoutExpired:
                    print(
                        f"[axioms-lean-heartbeat] {' '.join(args[:2])} 仍在执行真内核校验，已耗时 {int(_time.monotonic() - started)}s...",
                        file=sys.stderr,
                        flush=True,
                    )
    try:
        payload = json.loads(stdout)
    except ValueError as exc:
        raise AssertionError(
            f"axiom_gate.py 输出非法 JSON (rc={returncode}):\nSTDOUT:\n{stdout}\nSTDERR:\n{stderr}"
        ) from exc
    return returncode, payload


class TestCaeAxiomsOffline(unittest.TestCase):
    def test_01_skill_structure_and_lean_anti_vacuity_gate_passes(self) -> None:
        self.assertTrue((AXIOMS_DIR / "SKILL.md").is_file())
        skill_text = (AXIOMS_DIR / "SKILL.md").read_text(encoding="utf-8")
        self.assertTrue(skill_text.startswith("---\nname: cae-axioms"))
        for ref_name in (
            "layer0-sequent-kernel.md",
            "layer1-math-computation.md",
            "layer2e-epistemology-reflexive.md",
            "layer2m-rational-mechanics.md",
            "layer-citations.md",
        ):
            self.assertTrue((AXIOMS_DIR / "references" / ref_name).is_file(), ref_name)

        rc, rep = _run_gate("check-lean")
        self.assertEqual(rc, 0, rep)
        self.assertTrue(rep["ok"])
        self.assertTrue(rep["ast_gate_ok"])
        self.assertEqual(rep["violation_count"], 0)
        self.assertEqual(
            set(rep["checked_files"]),
            {"LogicCore.lean", "ConvexDirectSum.lean", "GalileanBox.lean", "DissipationGeneric.lean"},
        )
        # 核验四个模块核心定理（含 LogicCore 44 条纯核定理）与全部 structure/inductive Nonempty 见证
        for thm in (
            "strawson_russell_bivalent_collapse",
            "semantic_trichotomy_exhaustive",
            "identity_relock_theory_nonequiv",
            "definition_relaxation_violates_original",
            "forall_domain_antitone",
            "forall_domain_overreach_counterexample",
            "empty_domain_forall_not_entails_exists",
            "exists_not_entails_forall_counterexample",
            "constraint_seven_way_exhaustive",
            "constraint_role_unique",
            "validOccupancy_iff_seven_patterns",
            "exists_role_negSufficient",
            "pair_three_way_exhaustive",
            "earliest_root_conflict_unique",
            "exists_earliest_root_conflict",
            "finite_module_repair_must_hit_core",
            "finite_module_repair_drops_core_member",
            "branch_symptom_erasure_counterexample",
            "diamond_joint_conflict_no_single_bad_node",
            "noninjective_map_no_left_inverse_on_fiber",
            "same_repr_checker_cannot_separate_mixed_fiber",
        ):
            self.assertIn(thm, rep["public_theorems"]["LogicCore"])
        self.assertEqual(len(rep["public_theorems"]["LogicCore"]), 44)
        self.assertEqual(len(rep["public_theorems"]["ConvexDirectSum"]), 35)
        self.assertEqual(len(rep["public_theorems"]["GalileanBox"]), 37)
        self.assertEqual(len(rep["public_theorems"]["DissipationGeneric"]), 23)
        self.assertIn("convex_shrink_preserves_proj0", rep["public_theorems"]["ConvexDirectSum"])
        self.assertIn("directSum_decomp_unique", rep["public_theorems"]["ConvexDirectSum"])
        self.assertIn("convex_quadratic_gap_ne", rep["public_theorems"]["ConvexDirectSum"])
        self.assertIn("double_limit_contradiction", rep["public_theorems"]["ConvexDirectSum"])
        self.assertIn(
            "conservation_and_positivity_not_implies_scalar_functional_monotone",
            rep["public_theorems"]["ConvexDirectSum"],
        )
        self.assertIn("parallel_axis_internal_energy", rep["public_theorems"]["GalileanBox"])
        self.assertIn("box_vol_pos", rep["public_theorems"]["GalileanBox"])
        self.assertIn("galilean_com_frame_unique", rep["public_theorems"]["GalileanBox"])
        self.assertIn("galilean_com_frame_unit_mass_witness", rep["public_theorems"]["GalileanBox"])
        self.assertIn("coincident_interface_merged_balance", rep["public_theorems"]["GalileanBox"])
        self.assertIn("comoving_flux_cancels_translational_work", rep["public_theorems"]["GalileanBox"])
        self.assertIn("generic_double_degeneracy_laws", rep["public_theorems"]["DissipationGeneric"])
        self.assertIn("not_le_neg_one", rep["public_theorems"]["DissipationGeneric"])
        self.assertIn("quadForm2_double_eq_sym_part", rep["public_theorems"]["DissipationGeneric"])
        self.assertIn("finite_diff_onsager_symmetric_psd_nonneg", rep["public_theorems"]["DissipationGeneric"])
        self.assertIn("generic_operator_implies_double_degeneracy", rep["public_theorems"]["DissipationGeneric"])
        self.assertIn(
            "genericOperatorSystem_nontrivial_active_witness",
            rep["public_theorems"]["DissipationGeneric"],
        )
        for mod, structs in rep["structures"].items():
            inds = rep["inductives"][mod]
            self.assertEqual(
                len(structs) + len(inds),
                len(rep["nonempty_witnesses"][mod]),
                f"{mod} 存在缺失 Nonempty 见证的结构体或归纳类型",
            )

    def test_02_lean_anti_vacuity_blocks_all_bypass_vectors_and_fails_closed(self) -> None:
        with tempfile.TemporaryDirectory(prefix="axioms-lean-neg-") as tmp:
            tmp_lean = Path(tmp)
            # 1) 合法纯核文件（注释里提 sorry/axiom 不误报，白名单 set_option autoImplicit false 放行）
            (tmp_lean / "Clean.lean").write_text(
                "-- comment mentioning sorry, sorryAx, axiom, Mathlib, native_decide\n"
                "/- nested /- sorry -/ axiom -/\n"
                "set_option autoImplicit false\n"
                "structure Box where\n  val : Nat\n"
                "theorem box_nonempty : Nonempty Box := ⟨{ val := 1 }⟩\n"
                "inductive Flag : Type where\n  | on\n  | off\n"
                "theorem flag_nonempty : Nonempty Flag := ⟨Flag.on⟩\n",
                encoding="utf-8",
            )
            rc_clean, rep_clean = _run_gate("check-lean", "--lean-dir", str(tmp_lean))
            self.assertEqual(rc_clean, 0, rep_clean)

            # 2) --run-lean 指定不存在编译器时必须 fail-closed（ok=False，返回码 2）
            rc_fc, rep_fc = _run_gate("check-lean", "--lean-dir", str(tmp_lean), "--run-lean", "--lean-cmd", "definitely_missing_lean_xyz")
            self.assertEqual(rc_fc, 2, rep_fc)
            self.assertFalse(rep_fc["ok"])
            self.assertEqual(rep_fc["lean_compiler"]["status"], "not_installed")

            # 3) 反空真绕过攻击向量：带前提假设的 Nonempty、否定 Nonempty、尾随箭头、函数类型包装 (Bad → Unit)、法式引号标识符、同行属性定理、同文件重名结构、sorryAx、native_decide、行中 set_option、#exit/#eval、空 inductive
            (tmp_lean / "Bypass.lean").write_text(
                "import Mathlib.Data.Real.Basic\n"
                "theorem inline_opt : True := by set_option debug.skipKernelTC true in trivial\n"
                "theorem «extra proof» : True := True.intro\n"
                "@[simp] theorem marked_pub : True := True.intro\n"
                "axiom fake_postulate : False\n"
                "structure EmptyA where\n  h : False\n"
                "theorem assumed_a (h : Nonempty EmptyA) : Nonempty EmptyA := h\n"
                "structure EmptyB where\n  h : False\n"
                "theorem neg_b : ¬ Nonempty EmptyB := by sorryAx\n"
                "structure EmptyC where\n  h : False\n"
                "theorem arrow_c : Nonempty (EmptyC) → False := fun _ => native_decide\n"
                "structure EmptyD where\n  h : False\n"
                "theorem fn_wrap_d : Nonempty (EmptyD → Unit) := ⟨fun _ => ()⟩\n"
                "namespace A\nstructure DupS where\n  h : False\nend A\n"
                "namespace B\nstructure DupS where\n  u : Unit\nexample : Nonempty DupS := ⟨{ u := () }⟩\nend B\n"
                "inductive VoidInd : Type where\n"
                "#eval 1 + 1\n"
                "#exit\n",
                encoding="utf-8",
            )
            rc_bad, rep_bad = _run_gate("check-lean", "--lean-dir", str(tmp_lean))
            self.assertEqual(rc_bad, 2, rep_bad)
            self.assertFalse(rep_bad["ast_gate_ok"])
            self.assertIn("marked_pub", rep_bad["public_theorems"]["Bypass"])
            codes = {v["code"] for v in rep_bad["violations"]}
            for expected_code in (
                "FORBIDDEN_IMPORT",
                "FORBIDDEN_SET_OPTION",
                "FORBIDDEN_QUOTED_IDENT",
                "FORBIDDEN_LEAN_TOKEN",
                "FORBIDDEN_LEAN_DIRECTIVE",
                "DUPLICATE_TYPE_NAME",
                "MISSING_NONEMPTY_WITNESS",
                "EMPTY_INDUCTIVE_TYPE",
            ):
                self.assertIn(expected_code, codes, rep_bad["violations"])
            # 确认四种绕过 EmptyA/EmptyB/EmptyC/EmptyD 均未通过 Nonempty 检查
            for bad_s in ("EmptyA", "EmptyB", "EmptyC", "EmptyD"):
                self.assertFalse(any(w.startswith(f"{bad_s}:") for w in rep_bad["nonempty_witnesses"]["Bypass"]))

            # 4) LogicCore 角色漂移与缺必需定理检测（ROLE_DRIFT + MISSING_REQUIRED_THEOREM）
            drift_dir = Path(tmp) / "drift"
            drift_dir.mkdir()
            (drift_dir / "LogicCore.lean").write_text(
                "inductive ObjectiveRole : Type where\n  | iff\n  | onlyTwo\n"
                "theorem objectiveRole_nonempty : Nonempty ObjectiveRole := ⟨ObjectiveRole.iff⟩\n",
                encoding="utf-8",
            )
            rc_dr, rep_dr = _run_gate("check-lean", "--lean-dir", str(drift_dir))
            self.assertEqual(rc_dr, 2, rep_dr)
            dr_codes = {v["code"] for v in rep_dr["violations"]}
            self.assertIn("ROLE_DRIFT", dr_codes)
            self.assertIn("MISSING_REQUIRED_THEOREM", dr_codes)

    def test_03_happy_path_five_stage_flow_probe_report_and_feedback(self) -> None:
        with tempfile.TemporaryDirectory(prefix="axioms-pass-") as tmp:
            root = Path(tmp).resolve()
            proj = root / "solver_proj"
            proj.mkdir()
            src_file = proj / "box_model.py"
            src_file.write_text(
                "# positive measure control volume box\n"
                "M_MIN = 1e-12\n"
                "V_MIN = 1e-9\n"
                "def exchange(w1, w2, L):\n"
                "    return L * (w2 - w1)\n",
                encoding="utf-8",
            )
            probe_receipt = proj / "probe_ok.log"
            probe_receipt.write_text("jacobian_eigenvalues_real=True\nexit_code=0\n", encoding="utf-8")
            case_file = root / "case.json"

            src_wit = {"type": "source_anchor", "file": "box_model.py", "line_start": 2, "line_end": 3, "excerpt": "V_MIN = 1e-9"}
            offline_probe = {
                "type": "probe_exec",
                "command": "python probe_spectral.py",
                "execute": False,
                "receipt_file": "probe_ok.log",
                "recorded_exit_code": 0,
                "expected_output_substring": "jacobian_eigenvalues_real=True",
            }

            rc, init_out = _run_gate("init", "--case", str(case_file), "--project-root", str(proj), "--subject", "PositiveMeasureBox+Onsager")
            self.assertEqual(rc, 0, init_out)
            self.assertEqual(init_out["next_stage"], "S0_TYPING")

            def submit(cfile: Path, stage: str, body: dict, extra: tuple[str, ...] = ()) -> tuple[int, dict]:
                pfile = root / f"{cfile.stem}_{stage}.json"
                pfile.write_text(json.dumps(body, ensure_ascii=False, indent=2), encoding="utf-8")
                return _run_gate("advance", "--case", str(cfile), "--stage", stage, "--payload", str(pfile), *extra)

            # 禁止跳步
            rc_skip, skip_out = submit(case_file, "S4_LOCAL_SPECTRAL_VV", {"witnesses": []})
            self.assertEqual(rc_skip, 2)
            self.assertEqual(skip_out["error_code"], "OUT_OF_ORDER_STAGE")

            # 禁止裸布尔无见证填表（含 G7 项级绑定）
            rc_nowit, nowit_out = submit(case_file, "S0_TYPING", {
                "domain_guards": [{"expression": "M > 0", "status": "satisfied"}],
                "witnesses": [src_wit],
            })
            self.assertEqual(rc_nowit, 2)
            self.assertEqual(nowit_out["error_code"], "MISSING_OBJECTIVE_WITNESS")

            # S0_TYPING（项级见证绑定）
            rc, out = submit(case_file, "S0_TYPING", {
                "domain_guards": [
                    {"expression": "M > 0, V >= V_min > 0", "status": "satisfied", "witnesses": [src_wit]},
                ],
                "witnesses": [
                    src_wit,
                    {"type": "lean_theorem", "module": "GalileanBox", "theorem": "positiveMeasureBox_nonempty"},
                ],
            })
            self.assertEqual(rc, 0, out)
            self.assertEqual(out["next_stage"], "S1_ROOT_MEASURE")

            # S1_ROOT_MEASURE
            rc, out = submit(case_file, "S1_ROOT_MEASURE", {
                "measure_checks": {
                    "shrink_limit_vs_positive_measure": {"status": "pass"},
                    "singular_measure_product": {"status": "not_applicable", "reason": "采用有限正测度控制体，无逐点 delta_Gamma 乘积"},
                    "nonlinear_average_commutativity": {"status": "pass"},
                },
                "witnesses": [
                    {"type": "lean_theorem", "module": "GalileanBox", "theorem": "antisym_contact_exchange_cancels"},
                ],
                "non_formalized_zones": ["subcontinuum_cluster"],
            })
            self.assertEqual(rc, 0, out)
            self.assertEqual(out["next_stage"], "S2_SYMMETRY_JUMP")

            # S2_SYMMETRY_JUMP（含实时探针执行）
            rc, out = submit(
                case_file,
                "S2_SYMMETRY_JUMP",
                {
                    "symmetry_group": "galilean",
                    "formulation_type": "positive_measure_box",
                    "mixed_symmetry_groups": False,
                    "state_dim": 4,
                    "independent_jump_relations": 4,
                    "witnesses": [
                        {"type": "lean_theorem", "module": "GalileanBox", "theorem": "parallel_axis_internal_energy"},
                        {
                            "type": "probe_exec",
                            "command": f'"{sys.executable}" -B -c "print(4)"',
                            "execute": True,
                            "expected_exit_code": 0,
                            "expected_output_substring": "4",
                        },
                    ],
                },
                extra=("--allow-probe-exec",),
            )
            self.assertEqual(rc, 0, out)
            self.assertEqual(out["next_stage"], "S3_CLOSURE_CONSTRAINT")

            # S3_CLOSURE_CONSTRAINT（方向性 standard_claims + 项级见证）
            rc, out = submit(case_file, "S3_CLOSURE_CONSTRAINT", {
                "closure_assumptions_explicit": True,
                "closure_witnesses": [src_wit],
                "declared_constraints": [
                    {
                        "name": "positivity_domain",
                        "prototype": "I",
                        "objective_role": "necessary_only",
                        "standard_claims": ["not_A->not_T"],
                        "witnesses": [src_wit],
                    },
                    {
                        "name": "zero_order_mean_conservation",
                        "prototype": "II",
                        "objective_role": "sufficient_only",
                        "standard_claims": ["A->T"],
                        "witnesses": [{"type": "lean_theorem", "module": "ConvexDirectSum", "theorem": "convex_shrink_preserves_proj0"}],
                    },
                ],
                "mechanisms": [
                    {"name": "advection_pressure_work", "parity": "time_reversal_reversible", "attached_dissipation_inequality": False},
                    {"name": "onsager_exchange", "parity": "time_reversal_dissipative", "attached_dissipation_inequality": True},
                ],
                "entropy_sign_convention": "concave_s_plus_ds_dU",
                "operator_sign_consistent": True,
                "witnesses": [
                    {"type": "lean_theorem", "module": "DissipationGeneric", "theorem": "finite_diff_onsager_nonneg"},
                ],
            })
            self.assertEqual(rc, 0, out)
            self.assertEqual(out["next_stage"], "S4_LOCAL_SPECTRAL_VV")

            # S4_LOCAL_SPECTRAL_VV（离线单会话推进封顶于 STRUCTURE_PASSED / STRUCTURE_ONLY_UNVERIFIED，绝不直授 PASSED_ALL_GATES）
            rc, out = submit(case_file, "S4_LOCAL_SPECTRAL_VV", {
                "verification": {"status": "passed", "note": "MMS L4 order verified"},
                "validation": {"status": "passed", "note": "Independent shock-tube validation passed"},
                "calibration_datasets": ["exp_cal_01"],
                "validation_datasets": ["exp_val_02"],
                "residual_error_separated": True,
                "residual_error_witnesses": [offline_probe],
                "review_exit": {
                    "exit_kind": "sufficient_certificate",
                    "bridge_premise_ref": "B1: box_model.py matches discrete energy conservation spec",
                    "bridge_witnesses": [src_wit],
                    "actual_state_in_reachable_domain": True,
                    "actual_state_accepted": True,
                    "acceptance_witnesses": [offline_probe],
                    "target_exogenous": True,
                    "target_exogeneity_basis": "物理守恒率与实验激波管观测不依赖代理内部信念",
                    "shares_representation_with_generator": False,
                    "has_external_executor": True,
                    "executor_witnesses": [offline_probe],
                },
                "witnesses": [offline_probe],
            })
            self.assertEqual(rc, 0, out)
            self.assertEqual(out["current_state"], "STRUCTURE_PASSED")
            self.assertEqual(out["verification_level"], "STRUCTURE_ONLY")
            self.assertEqual(out["t_assertion_level"], "NO_T_ASSERTION")
            self.assertEqual(out["original_claim_status"], "STRUCTURE_ONLY_UNVERIFIED")

            # 测 S4 exit_kind=sufficient_certificate 未提供实际入域/放行时直判 VV_FAILED 锁定 HALT_VV_CONFLICT 且 t_assertion_eligible=False
            case_no_acc = root / "case_no_acc.json"
            _run_gate("init", "--case", str(case_no_acc), "--project-root", str(proj), "--subject", "NoAcceptanceCase")
            for st in ("S0_TYPING", "S1_ROOT_MEASURE", "S2_SYMMETRY_JUMP", "S3_CLOSURE_CONSTRAINT"):
                pfile = root / f"case_{st}.json"
                extra = ("--allow-probe-exec",) if st == "S2_SYMMETRY_JUMP" else ()
                rc_step, out_step = _run_gate("advance", "--case", str(case_no_acc), "--stage", st, "--payload", str(pfile), *extra)
                self.assertEqual(rc_step, 0, out_step)
            rc_na, out_na = submit(case_no_acc, "S4_LOCAL_SPECTRAL_VV", {
                "verification": {"status": "passed"},
                "validation": {"status": "passed"},
                "residual_error_separated": True,
                "residual_error_witnesses": [offline_probe],
                "review_exit": {
                    "exit_kind": "sufficient_certificate",
                    "bridge_premise_ref": "B1: spec",
                    "bridge_witnesses": [src_wit],
                    "target_exogenous": True,
                    "target_exogeneity_basis": "外生实验守恒观测",
                    "shares_representation_with_generator": False,
                    "has_external_executor": True,
                    "executor_witnesses": [offline_probe],
                },
                "witnesses": [offline_probe],
            })
            self.assertEqual(rc_na, 2, out_na)
            self.assertEqual(out_na["current_state"], "HALT_VV_CONFLICT")
            self.assertEqual(out_na["primary_issue_kind"], "VV_FAILED")
            na_codes = {it["code"] for it in out_na["structured_issues"]}
            self.assertIn("ACTUAL_STATE_OUT_OF_REACHABLE_DOMAIN", na_codes)
            self.assertIn("ACTUAL_STATE_NOT_ACCEPTED", na_codes)
            saved_na = json.loads(case_no_acc.read_text(encoding="utf-8"))
            self.assertFalse(saved_na["stage_records"]["S4_LOCAL_SPECTRAL_VV"]["meta"]["t_assertion_eligible"])

            # 登记科研反哺建议 + 输出 Markdown 报告（STRUCTURE_PASSED 报告绝不含 PASSED_ALL_GATES）
            rc_fb, fb_out = _run_gate(
                "feedback", "--case", str(case_file), "--target-layer", "2M",
                "--violated-axiom", "2M.一.1",
                "--summary", "补充多相毛细周界线张力的离散化界面投影检验", "--rationale", "两相微通道实验算例暴露界面自由能项需进一步细化",
            )
            self.assertEqual(rc_fb, 0, fb_out)
            self.assertEqual(fb_out["feedback_count"], 1)

            md_file = root / "audit_report.md"
            rc_rep, rep_out = _run_gate("report", "--case", str(case_file), "--output-md", str(md_file))
            self.assertEqual(rc_rep, 0, rep_out)
            self.assertTrue(md_file.is_file())
            md_text = md_file.read_text(encoding="utf-8")
            self.assertIn("STRUCTURE_ONLY_UNVERIFIED", md_text)
            self.assertNotIn("PASSED_ALL_GATES", md_text)
            self.assertIn("目标层 `2M`", md_text)

            # report --require-verified 对 STRUCTURE_PASSED 必须硬阻断（rc=2, UNVERIFIED_STRUCTURE_ONLY）
            rc_rv, rep_rv = _run_gate("report", "--case", str(case_file), "--require-verified")
            self.assertEqual(rc_rv, 2, rep_rv)
            self.assertEqual(rep_rv["error_code"], "UNVERIFIED_STRUCTURE_ONLY")

            # 另测 S4 诚实降格：validation=not_executed 或 exit_kind=nonperceivable_constraint -> t_assertion_eligible=False
            case_no_t = root / "case_no_t.json"
            _run_gate("init", "--case", str(case_no_t), "--project-root", str(proj), "--subject", "NoTAssertionCase")
            for st in ("S0_TYPING", "S1_ROOT_MEASURE", "S2_SYMMETRY_JUMP", "S3_CLOSURE_CONSTRAINT"):
                pfile = root / f"case_{st}.json"
                extra = ("--allow-probe-exec",) if st == "S2_SYMMETRY_JUMP" else ()
                rc_step, out_step = _run_gate("advance", "--case", str(case_no_t), "--stage", st, "--payload", str(pfile), *extra)
                self.assertEqual(rc_step, 0, out_step)
            rc_nt, out_nt = submit(case_no_t, "S4_LOCAL_SPECTRAL_VV", {
                "verification": {"status": "passed"},
                "validation": {"status": "not_executed"},
                "calibration_datasets": ["cal1"],
                "validation_datasets": ["val1"],
                "residual_error_separated": True,
                "residual_error_witnesses": [offline_probe],
                "review_exit": {
                    "exit_kind": "nonperceivable_constraint",
                    "exit_basis_ref": "B_ext: 物理守恒硬约束不经主体感知通道直接作用于控制体状态",
                    "exit_witnesses": [offline_probe],
                    "target_exogenous": True,
                    "target_exogeneity_basis": "外生守恒通量不依赖主体表征",
                    "shares_representation_with_generator": False,
                    "has_external_executor": True,
                    "executor_witnesses": [offline_probe],
                },
                "witnesses": [offline_probe],
            })
            self.assertEqual(rc_nt, 0, out_nt)
            self.assertEqual(out_nt["current_state"], "STRUCTURE_PASSED")
            saved_nt = json.loads(case_no_t.read_text(encoding="utf-8"))
            self.assertFalse(saved_nt["stage_records"]["S4_LOCAL_SPECTRAL_VV"]["meta"]["allow_t_assertion"])

    def test_04_root_conflict_ill_formed_vs_unsat_and_resolve_guards(self) -> None:
        with tempfile.TemporaryDirectory(prefix="axioms-halt-") as tmp:
            root = Path(tmp).resolve()
            proj = root / "two_fluid_proj"
            proj.mkdir()
            (proj / "eqs.tex").write_text("alpha_k * d_t rho_k + div(...) = 0\n", encoding="utf-8")
            tex_wit = [{"type": "source_anchor", "file": "eqs.tex", "line_start": 1, "line_end": 1, "excerpt": "alpha_k"}]

            # 1) S0 定义域违约：默认 refined_subtype -> ILL_FORMED_ROOT；基类谓词编码 base_sort_predicate -> UNSAT_ROOT_CONFLICT
            c_s0 = root / "s0_bad_case.json"
            _run_gate("init", "--case", str(c_s0), "--project-root", str(proj), "--subject", "ZeroMassDivision")
            p_s0_bad = root / "s0_bad.json"
            p_s0_bad.write_text(json.dumps({
                "domain_guards": [{"expression": "0 < 0", "status": "violated", "witnesses": tex_wit}],
                "witnesses": tex_wit,
            }), encoding="utf-8")
            # 1a) advance --run-lean 在仅有 source_anchor 且编译器缺失时必须 fail-closed（B11）
            rc_adv_fc, out_adv_fc = _run_gate(
                "advance", "--case", str(c_s0), "--stage", "S0_TYPING", "--payload", str(p_s0_bad),
                "--run-lean", "--lean-cmd", "definitely_missing_lean_xyz",
            )
            self.assertEqual(rc_adv_fc, 2, out_adv_fc)
            self.assertEqual(out_adv_fc["error_code"], "LEAN_GATE_FAILED")

            rc0, out0 = _run_gate("advance", "--case", str(c_s0), "--stage", "S0_TYPING", "--payload", str(p_s0_bad))
            self.assertEqual(rc0, 2, out0)
            self.assertEqual(out0["current_state"], "HALT_ROOT_CONFLICT")
            self.assertEqual(out0["original_claim_status"], "ILL_FORMED_ROOT")
            self.assertEqual(out0["primary_issue_kind"], "ILL_FORMED")

            # 1b) 禁止用 init --force 覆写已锁定的 HALT_ROOT_CONFLICT 审查单（B5），也禁止 report --output-md 覆写母单自身或已有冲突单（G2）
            rc_wipe, out_wipe = _run_gate("init", "--case", str(c_s0), "--project-root", str(proj), "--subject", "WipeAttempt", "--force")
            self.assertEqual(rc_wipe, 2, out_wipe)
            self.assertEqual(out_wipe["error_code"], "IMMUTABLE_HISTORY_LOCKED")

            rc_rep_self, out_rep_self = _run_gate("report", "--case", str(c_s0), "--output-md", str(c_s0))
            self.assertEqual(rc_rep_self, 2, out_rep_self)
            self.assertEqual(out_rep_self["error_code"], "SAME_CASE_PATH")

            # 非 JSON 损坏文件也不能借 init --force 静默清空
            corrupt_case = root / "corrupt_case.json"
            corrupt_case.write_text("# not json\n", encoding="utf-8")
            rc_cor, out_cor = _run_gate("init", "--case", str(corrupt_case), "--project-root", str(proj), "--subject", "CorruptWipe", "--force")
            self.assertEqual(rc_cor, 2, out_cor)
            self.assertEqual(out_cor["error_code"], "IMMUTABLE_HISTORY_LOCKED")

            # 1c) base_sort_predicate 编码下定义域违约记为 UNSAT_ROOT_CONFLICT（B3）
            c_s0_base = root / "s0_base_case.json"
            _run_gate("init", "--case", str(c_s0_base), "--project-root", str(proj), "--subject", "BaseSortPredConflict")
            p_s0_base = root / "s0_base.json"
            p_s0_base.write_text(json.dumps({
                "encoding_regime": "base_sort_predicate",
                "domain_guards": [{"expression": "t != 0", "status": "violated", "witnesses": tex_wit}],
                "witnesses": tex_wit,
            }), encoding="utf-8")
            rc0b, out0b = _run_gate("advance", "--case", str(c_s0_base), "--stage", "S0_TYPING", "--payload", str(p_s0_base))
            self.assertEqual(rc0b, 2, out0b)
            self.assertEqual(out0b["current_state"], "HALT_ROOT_CONFLICT")
            self.assertEqual(out0b["original_claim_status"], "UNSAT_ROOT_CONFLICT")
            self.assertEqual(out0b["primary_issue_kind"], "UNSAT")

            # 2) S1 双极限根冲突 -> UNSAT_ROOT_CONFLICT + 锁死 S4 + resolve 边界守卫
            case_file = root / "saurel_case.json"
            _run_gate("init", "--case", str(case_file), "--project-root", str(proj), "--subject", "SixEqTwoFluid", "--claim", "共点微分六方程守恒物理本体")
            s0_file = root / "s0.json"
            s0_file.write_text(json.dumps({
                "domain_guards": [{"expression": "alpha_k in (0, 1)", "status": "satisfied", "witnesses": tex_wit}],
                "witnesses": tex_wit,
            }), encoding="utf-8")
            rc, _ = _run_gate("advance", "--case", str(case_file), "--stage", "S0_TYPING", "--payload", str(s0_file))
            self.assertEqual(rc, 0)

            s1_file = root / "s1.json"
            s1_file.write_text(json.dumps({
                "measure_checks": {
                    "shrink_limit_vs_positive_measure": {"status": "conflict", "detail": "(mu -> 0) ∧ (mu >= V_min > 0)"},
                    "singular_measure_product": {"status": "conflict", "detail": "p_I * grad(alpha) 无定义"},
                    "nonlinear_average_commutativity": {"status": "pass"},
                },
                "witnesses": [{"type": "lean_theorem", "module": "ConvexDirectSum", "theorem": "double_limit_contradiction"}],
            }), encoding="utf-8")
            rc1, out1 = _run_gate("advance", "--case", str(case_file), "--stage", "S1_ROOT_MEASURE", "--payload", str(s1_file))
            self.assertEqual(rc1, 2, out1)
            self.assertEqual(out1["current_state"], "HALT_ROOT_CONFLICT")
            self.assertEqual(out1["original_claim_status"], "UNSAT_ROOT_CONFLICT")

            # 硬拒跳 S4
            s4_file = root / "s4.json"
            s4_file.write_text(json.dumps({"witnesses": []}), encoding="utf-8")
            rc_lock, lock_out = _run_gate("advance", "--case", str(case_file), "--stage", "S4_LOCAL_SPECTRAL_VV", "--payload", str(s4_file))
            self.assertEqual(rc_lock, 2)
            self.assertEqual(lock_out["error_code"], "ROOT_CONFLICT_LOCKED")

            # resolve 守卫 1：downgrade_claim 拒绝与原宣称完全相同文本
            rc_same, same_out = _run_gate(
                "resolve", "--case", str(case_file), "--action", "downgrade_claim",
                "--new-claim", "  共点微分六方程守恒物理本体 ",
                "--stripped-claims", "物理本体宣称",
                "--rationale", "测试同宣称拦截",
            )
            self.assertEqual(rc_same, 2, same_out)
            self.assertEqual(same_out["error_code"], "IDENTICAL_CLAIM_REJECTED")

            # resolve 守卫 2：downgrade_claim 缺少剥离范围字段应拒绝
            rc_noscope, noscope_out = _run_gate(
                "resolve", "--case", str(case_file), "--action", "downgrade_claim",
                "--new-claim", "仅作局部正则化工程经验拟合格式",
                "--rationale", "测试缺剥离范围拦截",
            )
            self.assertEqual(rc_noscope, 2, noscope_out)
            self.assertEqual(noscope_out["error_code"], "MISSING_DOWNGRADE_SCOPE")

            # 合法 downgrade_claim
            rc_dg, dg_out = _run_gate(
                "resolve", "--case", str(case_file), "--action", "downgrade_claim",
                "--new-claim", "仅作局部正则化工程经验拟合格式",
                "--stripped-claims", "物理本体宣称",
                "--nonconvergence-tag", "Hou-LeFloch",
                "--rationale", "按第一层一.4 剥离不可满足的根层宣称",
            )
            self.assertEqual(rc_dg, 0, dg_out)
            self.assertEqual(dg_out["current_state"], "DOWNGRADED_NEW_CLAIM")
            self.assertEqual(dg_out["original_claim_status"], "UNSAT_PERMANENT_DOWNGRADED")
            saved = json.loads(case_file.read_text(encoding="utf-8"))
            self.assertEqual(saved["immutable_conflict_history"][0]["prev_hash"], "GENESIS")
            self.assertTrue(saved["immutable_conflict_history"][0]["entry_hash"])

            # resolve 守卫 3：rebase_ontology 拒绝 --emit-rebased-case 与 --case 同路径，且不静默覆盖既有单
            case2 = root / "overdet_case.json"
            _run_gate("init", "--case", str(case2), "--project-root", str(proj), "--subject", "OverdetJumpModel")
            _run_gate("advance", "--case", str(case2), "--stage", "S0_TYPING", "--payload", str(s0_file))
            s1_ok = root / "s1_ok.json"
            s1_ok.write_text(json.dumps({
                "measure_checks": {
                    "shrink_limit_vs_positive_measure": {"status": "pass"},
                    "singular_measure_product": {"status": "pass"},
                    "nonlinear_average_commutativity": {"status": "pass"},
                },
                "witnesses": tex_wit,
            }), encoding="utf-8")
            _run_gate("advance", "--case", str(case2), "--stage", "S1_ROOT_MEASURE", "--payload", str(s1_ok))
            s2_bad = root / "s2_bad.json"
            s2_bad.write_text(json.dumps({
                "symmetry_group": "galilean",
                "formulation_type": "nonconservative_product",
                "state_dim": 6,
                "independent_jump_relations": 8,
                "witnesses": tex_wit,
            }), encoding="utf-8")
            rc2, out2 = _run_gate("advance", "--case", str(case2), "--stage", "S2_SYMMETRY_JUMP", "--payload", str(s2_bad))
            self.assertEqual(rc2, 2, out2)

            rc_sp, sp_out = _run_gate(
                "resolve", "--case", str(case2), "--action", "rebase_ontology",
                "--new-ontology", "正测度控制体盒 + Onsager 对偶梯度",
                "--emit-rebased-case", str(case2),
                "--rationale", "测试同路径拒绝",
            )
            self.assertEqual(rc_sp, 2, sp_out)
            self.assertEqual(sp_out["error_code"], "SAME_CASE_PATH")

            rc_ex, ex_out = _run_gate(
                "resolve", "--case", str(case2), "--action", "rebase_ontology",
                "--new-ontology", "正测度控制体盒 + Onsager 对偶梯度",
                "--emit-rebased-case", str(case_file),
                "--rationale", "测试拒绝静默覆盖其他单",
            )
            self.assertEqual(rc_ex, 2, ex_out)
            self.assertEqual(ex_out["error_code"], "REBASED_CASE_EXISTS")

            # resolve 守卫 4：rebase_ontology 禁止 --emit-rebased-case --force 覆写其他含冲突历史的审查单或指向目录（G2/G3）
            rc_ow_lock, ow_lock_out = _run_gate(
                "resolve", "--case", str(case2), "--action", "rebase_ontology",
                "--new-ontology", "正测度控制体盒 + Onsager 对偶梯度",
                "--emit-rebased-case", str(case_file), "--force",
                "--rationale", "测试拒绝强制覆写其他含历史审查单",
            )
            self.assertEqual(rc_ow_lock, 2, ow_lock_out)
            self.assertEqual(ow_lock_out["error_code"], "IMMUTABLE_HISTORY_LOCKED")
            self.assertEqual(json.loads(case2.read_text(encoding="utf-8"))["current_state"], "HALT_ROOT_CONFLICT")

            existing_dir = root / "existing_dir_target"
            existing_dir.mkdir()
            rc_dir_tgt, dir_tgt_out = _run_gate(
                "resolve", "--case", str(case2), "--action", "rebase_ontology",
                "--new-ontology", "正测度控制体盒 + Onsager 对偶梯度",
                "--emit-rebased-case", str(existing_dir), "--force",
                "--rationale", "测试目录目标先于母单落盘被拒",
            )
            self.assertEqual(rc_dir_tgt, 2, dir_tgt_out)
            self.assertEqual(dir_tgt_out["error_code"], "INVALID_TARGET_PATH")
            self.assertEqual(json.loads(case2.read_text(encoding="utf-8"))["current_state"], "HALT_ROOT_CONFLICT")

            # resolve 守卫 5：rebase_ontology 若 --lean-dir 不存在，须在母单写入 REBASED 前失败，保持母单原状态（B6）
            rebased_file = root / "rebased_case.json"
            rc_bad_ld, bad_ld_out = _run_gate(
                "resolve", "--case", str(case2), "--action", "rebase_ontology",
                "--new-ontology", "正测度控制体盒 + Onsager 对偶梯度",
                "--emit-rebased-case", str(rebased_file),
                "--lean-dir", str(root / "nonexistent_lean_dir"),
                "--rationale", "测试子单校验先于母单落盘",
            )
            self.assertEqual(rc_bad_ld, 2, bad_ld_out)
            self.assertEqual(bad_ld_out["error_code"], "LEAN_DIR_MISSING")
            self.assertEqual(json.loads(case2.read_text(encoding="utf-8"))["current_state"], "HALT_ROOT_CONFLICT")

            rc_rb, rb_out = _run_gate(
                "resolve", "--case", str(case2), "--action", "rebase_ontology",
                "--new-ontology", "正测度控制体盒 + Onsager 对偶梯度",
                "--emit-rebased-case", str(rebased_file),
                "--rationale", "放弃非守恒共点微分本体，重构至正测度控制体",
            )
            self.assertEqual(rc_rb, 0, rb_out)
            rebased_doc = json.loads(rebased_file.read_text(encoding="utf-8"))
            self.assertEqual(rebased_doc["next_stage"], "S0_TYPING")
            self.assertTrue(rebased_doc["lean_ast_gate_at_init"]["ast_gate_ok"])

    def test_05_s3_hold_overreach_and_s4_strict_vv_blocks(self) -> None:
        with tempfile.TemporaryDirectory(prefix="axioms-s3s4-") as tmp:
            root = Path(tmp).resolve()
            proj = root / "proj"
            proj.mkdir()
            (proj / "scheme.py").write_text("# scheme\n", encoding="utf-8")
            (proj / "probe.log").write_text("ok=1\nexit_code=0\n", encoding="utf-8")
            wit = [{"type": "source_anchor", "file": "scheme.py", "line_start": 1, "line_end": 1, "excerpt": "# scheme"}]
            probe_w = [{
                "type": "probe_exec", "command": "run", "execute": False,
                "receipt_file": "probe.log", "recorded_exit_code": 0, "expected_output_substring": "ok=1",
            }]

            def prepare_to_s3(name: str) -> Path:
                cfile = root / f"{name}.json"
                _run_gate("init", "--case", str(cfile), "--project-root", str(proj), "--subject", name)
                for st, body in (
                    ("S0_TYPING", {"domain_guards": [{"expression": "rho > 0", "status": "satisfied", "witnesses": wit}], "witnesses": wit}),
                    ("S1_ROOT_MEASURE", {
                        "measure_checks": {
                            "shrink_limit_vs_positive_measure": {"status": "pass"},
                            "singular_measure_product": {"status": "pass"},
                            "nonlinear_average_commutativity": {"status": "pass"},
                        },
                        "witnesses": wit,
                    }),
                    ("S2_SYMMETRY_JUMP", {
                        "symmetry_group": "galilean",
                        "formulation_type": "conservative_divergence",
                        "witnesses": wit,
                    }),
                ):
                    pf = root / f"{name}_{st}.json"
                    pf.write_text(json.dumps(body), encoding="utf-8")
                    rc, out = _run_gate("advance", "--case", str(cfile), "--stage", st, "--payload", str(pf))
                    self.assertEqual(rc, 0, out)
                return cfile

            # 1) S3 非吸收 HOLD_S3：含越权或 unclassified 时严禁走 declare_undetermined 伪装语义未定（B4）
            c_hold = prepare_to_s3("hold_s3")
            s3_hold = root / "s3_hold.json"
            s3_hold.write_text(json.dumps({
                "closure_assumptions_explicit": False,
                "declared_constraints": [
                    {"name": "proto_i_indep_overreach", "prototype": "I", "objective_role": "independent", "standard_claims": ["A->T"], "witnesses": wit},
                    {"name": "legacy_ambiguous", "prototype": "II", "objective_role": "non_decisive", "witnesses": wit},
                ],
                "witnesses": wit,
            }), encoding="utf-8")
            rc_h, out_h = _run_gate("advance", "--case", str(c_hold), "--stage", "S3_CLOSURE_CONSTRAINT", "--payload", str(s3_hold))
            self.assertEqual(rc_h, 2, out_h)
            self.assertEqual(out_h["current_state"], "HOLD_S3")
            self.assertEqual(out_h["next_stage"], "S3_CLOSURE_CONSTRAINT")
            self.assertEqual(out_h["first_conflict_stage"], "S3_CLOSURE_CONSTRAINT")
            self.assertEqual(out_h["primary_issue_kind"], "OVERREACH")
            # 含越权与 unclassified 时拒绝 declare_undetermined
            rc_du_bad, out_du_bad = _run_gate(
                "resolve", "--case", str(c_hold), "--action", "declare_undetermined",
                "--rationale", "测试越权/unclassified不得伪装语义未定",
            )
            self.assertEqual(rc_du_bad, 2, out_du_bad)
            self.assertEqual(out_du_bad["error_code"], "INVALID_UNDETERMINED_EXIT")

            # 修正越权与未判定后仅保留纯欠封闭 MISSING_CLOSURE_BASIS，此时合法开放 declare_undetermined
            s3_pure_undet = root / "s3_pure_undet.json"
            s3_pure_undet.write_text(json.dumps({
                "closure_assumptions_explicit": False,
                "declared_constraints": [
                    {"name": "valid_domain", "prototype": "I", "objective_role": "necessary_only", "witnesses": wit},
                ],
                "witnesses": wit,
            }), encoding="utf-8")
            rc_h2, out_h2 = _run_gate("advance", "--case", str(c_hold), "--stage", "S3_CLOSURE_CONSTRAINT", "--payload", str(s3_pure_undet))
            self.assertEqual(rc_h2, 2, out_h2)
            self.assertEqual(out_h2["current_state"], "HOLD_S3")
            self.assertEqual(out_h2["primary_issue_kind"], "UNDETERMINED")
            rc_du, out_du = _run_gate(
                "resolve", "--case", str(c_hold), "--action", "declare_undetermined",
                "--rationale", "当前前提集缺少唯一闭合准则，按第一层一.4 如实声明语义未定",
            )
            self.assertEqual(rc_du, 0, out_du)
            self.assertEqual(out_du["current_state"], "DECLARED_UNDETERMINED")

            # 2) S3 吸收态 HALT_CLOSURE_CONFLICT：IV.2 缺 norm_equiv_witnesses + IV.1/II 互斥 + 偶宇称耗散 + veto
            c_s3 = prepare_to_s3("bad_s3")
            s3_bad = root / "s3_bad.json"
            s3_bad.write_text(json.dumps({
                "closure_assumptions_explicit": True,
                "closure_witnesses": wit,
                "declared_constraints": [
                    {"name": "es_dg_scalar_entropy", "prototype": "IV.2", "objective_role": "independent", "claimed_as_axiom_standard": True, "witnesses": wit},
                    {"name": "curved_manifold_inv", "prototype": "IV.1", "objective_role": "independent", "witnesses": wit},
                    {"name": "mean_conservation", "prototype": "II", "objective_role": "sufficient_only", "witnesses": wit},
                ],
                "mechanisms": [
                    {"name": "euler_advection", "parity": "time_reversal_reversible", "attached_dissipation_inequality": True},
                ],
                "witnesses": wit,
            }), encoding="utf-8")
            rc, out = _run_gate("advance", "--case", str(c_s3), "--stage", "S3_CLOSURE_CONSTRAINT", "--payload", str(s3_bad))
            self.assertEqual(rc, 2, out)
            self.assertEqual(out["current_state"], "HALT_CLOSURE_CONFLICT")
            self.assertEqual(out["first_conflict_stage"], "S3_CLOSURE_CONSTRAINT")
            codes = {it["code"] for it in out["structured_issues"]}
            self.assertIn("CONSTRAINT_STANDARD_OVERREACH", codes)
            self.assertIn("PROTO_IV2_MISSING_NORM_WITNESS", codes)
            self.assertIn("PROTO_IV1_II_CONFLICT", codes)
            self.assertIn("EVEN_PARITY_DISSIPATION", codes)

            # 2b) 单开原型 IV.1（不声明原型 II）亦须独立拦截，防撤除原型 II 的消症伪相容
            c_iv1_solo = prepare_to_s3("bad_s3_iv1_solo")
            s3_iv1_solo = root / "s3_iv1_solo.json"
            s3_iv1_solo.write_text(json.dumps({
                "closure_assumptions_explicit": True,
                "closure_witnesses": wit,
                "declared_constraints": [
                    {"name": "curved_manifold_solo", "prototype": "IV.1", "objective_role": "independent", "witnesses": wit},
                ],
                "witnesses": wit,
            }), encoding="utf-8")
            rc_iv1, out_iv1 = _run_gate("advance", "--case", str(c_iv1_solo), "--stage", "S3_CLOSURE_CONSTRAINT", "--payload", str(s3_iv1_solo))
            self.assertEqual(rc_iv1, 2, out_iv1)
            self.assertEqual(out_iv1["current_state"], "HALT_CLOSURE_CONFLICT")
            self.assertIn("PROTO_IV1_CURVED_CLOSURE_CONFLICT", {it["code"] for it in out_iv1["structured_issues"]})

            # 3) S4 拦截：明确 failed 不得放行 + 空 review_exit 被拒 + 数据泄漏 + 目标非外生未登记禁区 + 降阶缺基线与成本
            c_s4 = prepare_to_s3("bad_s4")
            s3_ok = root / "s3_ok.json"
            s3_ok.write_text(json.dumps({
                "closure_assumptions_explicit": True,
                "closure_witnesses": wit,
                "declared_constraints": [{"name": "domain", "prototype": "I", "objective_role": "necessary_only", "witnesses": wit}],
                "witnesses": wit,
            }), encoding="utf-8")
            rc_ok, _ = _run_gate("advance", "--case", str(c_s4), "--stage", "S3_CLOSURE_CONSTRAINT", "--payload", str(s3_ok))
            self.assertEqual(rc_ok, 0)

            # 3a) review_exit 为空直接报 SCHEMA_TYPE_ERROR（不再漏放行）
            s4_empty_exit = root / "s4_empty_exit.json"
            s4_empty_exit.write_text(json.dumps({
                "verification": {"status": "failed"},
                "validation": {"status": "failed"},
                "residual_error_separated": True,
                "residual_error_witnesses": wit,
                "review_exit": {},
                "witnesses": wit,
            }), encoding="utf-8")
            rc_ee, out_ee = _run_gate("advance", "--case", str(c_s4), "--stage", "S4_LOCAL_SPECTRAL_VV", "--payload", str(s4_empty_exit))
            self.assertEqual(rc_ee, 2, out_ee)
            self.assertEqual(out_ee["error_code"], "SCHEMA_TYPE_ERROR")

            # 3b) 结构合规但 V&V failed + 泄漏 + 同源无执行器 + 非外生未标禁区 -> HALT_VV_CONFLICT
            s4_bad = root / "s4_bad.json"
            s4_bad.write_text(json.dumps({
                "verification": {"status": "failed"},
                "validation": {"status": "failed"},
                "calibration_datasets": ["exp_A", "exp_B"],
                "validation_datasets": ["exp_B", "exp_C"],
                "residual_error_separated": False,
                "review_exit": {
                    "exit_kind": "nonperceivable_constraint",
                    "target_exogenous": False,
                    "target_exogeneity_basis": "目标受代理生态策略反身影响，属内生目标",
                    "shares_representation_with_generator": True,
                    "has_external_executor": False,
                },
                "is_surrogate_or_rom": True,
                "strong_classical_baseline": "",
                "offline_cost_included": False,
                "witnesses": probe_w,
            }), encoding="utf-8")
            rc4, out4 = _run_gate("advance", "--case", str(c_s4), "--stage", "S4_LOCAL_SPECTRAL_VV", "--payload", str(s4_bad))
            self.assertEqual(rc4, 2, out4)
            self.assertEqual(out4["current_state"], "HALT_VV_CONFLICT")
            codes4 = {it["code"] for it in out4["structured_issues"]}
            for expected in (
                "VERIFICATION_FAILED",
                "VALIDATION_FAILED",
                "DATASET_LEAKAGE",
                "RESIDUAL_ERROR_UNSEPARATED",
                "ENDOGENOUS_TARGET_UNMARKED",
                "REFLEXIVE_SAME_REPR_LOOP",
                "MISSING_STRONG_BASELINE",
                "MISSING_OFFLINE_COST",
            ):
                self.assertIn(expected, codes4, out4["structured_issues"])

            # 3c) 共享表征但裸布尔声称 has_external_executor=True 且缺 executor_witnesses，及裸枚举缺 exit_basis/exit_witnesses 均被拒（B8）
            c_s4_bare = prepare_to_s3("bad_s4_bare_exec")
            rc_ok2, _ = _run_gate("advance", "--case", str(c_s4_bare), "--stage", "S3_CLOSURE_CONSTRAINT", "--payload", str(s3_ok))
            self.assertEqual(rc_ok2, 0)
            s4_bare = root / "s4_bare_exec.json"
            s4_bare.write_text(json.dumps({
                "verification": {"status": "passed"},
                "validation": {"status": "passed"},
                "residual_error_separated": True,
                "residual_error_witnesses": probe_w,
                "review_exit": {
                    "exit_kind": "nonperceivable_constraint",
                    "target_exogenous": True,
                    "target_exogeneity_basis": "外生物理守恒基准",
                    "shares_representation_with_generator": True,
                    "has_external_executor": True,
                },
                "witnesses": probe_w,
            }), encoding="utf-8")
            rc_be, out_be = _run_gate("advance", "--case", str(c_s4_bare), "--stage", "S4_LOCAL_SPECTRAL_VV", "--payload", str(s4_bare))
            self.assertEqual(rc_be, 2, out_be)
            self.assertEqual(out_be["current_state"], "HALT_VV_CONFLICT")
            be_codes = {it["code"] for it in out_be["structured_issues"]}
            self.assertIn("UNANCHORED_EXTERNAL_EXIT", be_codes)
            self.assertIn("MISSING_EXIT_BASIS", be_codes)
            self.assertIn("MISSING_EXIT_WITNESS", be_codes)

            # 3d) 未经 --run-lean 内核编译的 ast_only lean_theorem 不得充当 S4 外部执行器锚点（B7）
            c_s4_ast = prepare_to_s3("bad_s4_ast_only")
            rc_ok3, _ = _run_gate("advance", "--case", str(c_s4_ast), "--stage", "S3_CLOSURE_CONSTRAINT", "--payload", str(s3_ok))
            self.assertEqual(rc_ok3, 0)
            s4_ast = root / "s4_ast_only.json"
            s4_ast.write_text(json.dumps({
                "verification": {"status": "passed"},
                "validation": {"status": "passed"},
                "residual_error_separated": True,
                "residual_error_witnesses": probe_w,
                "review_exit": {
                    "exit_kind": "evolution_decoupled",
                    "exit_basis_ref": "B_dec: 演化与代理脱钩说明",
                    "exit_witnesses": probe_w,
                    "target_exogenous": True,
                    "target_exogeneity_basis": "外生求解器验证基准",
                    "shares_representation_with_generator": False,
                    "has_external_executor": True,
                    "executor_witnesses": [{"type": "lean_theorem", "module": "LogicCore", "theorem": "domainGuarded_nonempty"}],
                },
                "witnesses": probe_w,
            }), encoding="utf-8")
            rc_ast, out_ast = _run_gate("advance", "--case", str(c_s4_ast), "--stage", "S4_LOCAL_SPECTRAL_VV", "--payload", str(s4_ast))
            self.assertEqual(rc_ast, 2, out_ast)
            self.assertEqual(out_ast["current_state"], "HALT_VV_CONFLICT")
            self.assertIn("EXECUTOR_WITNESS_TYPE_WEAK", {it["code"] for it in out_ast["structured_issues"]})

            # 3e) 离线 probe_exec 回执内显式记录 exit_code=1 与声称 recorded_exit_code=0 冲突时直接拒绝（G5）
            (proj / "fail_probe.log").write_text("ok=1\nexit_code=1\n", encoding="utf-8")
            c_s4_failrc = prepare_to_s3("bad_s4_fail_receipt")
            rc_ok4, _ = _run_gate("advance", "--case", str(c_s4_failrc), "--stage", "S3_CLOSURE_CONSTRAINT", "--payload", str(s3_ok))
            self.assertEqual(rc_ok4, 0)
            s4_failrc = root / "s4_failrc.json"
            s4_failrc.write_text(json.dumps({
                "verification": {"status": "passed"},
                "validation": {"status": "passed"},
                "residual_error_separated": True,
                "residual_error_witnesses": probe_w,
                "review_exit": {
                    "exit_kind": "evolution_decoupled",
                    "exit_basis_ref": "B_dec",
                    "exit_witnesses": probe_w,
                    "target_exogenous": True,
                    "target_exogeneity_basis": "外生测试退出码不依赖主体表征",
                    "shares_representation_with_generator": False,
                    "has_external_executor": True,
                    "executor_witnesses": [{
                        "type": "probe_exec", "command": "run", "execute": False,
                        "receipt_file": "fail_probe.log", "recorded_exit_code": 0, "expected_output_substring": "ok=1",
                    }],
                },
                "witnesses": probe_w,
            }), encoding="utf-8")
            rc_frc, out_frc = _run_gate("advance", "--case", str(c_s4_failrc), "--stage", "S4_LOCAL_SPECTRAL_VV", "--payload", str(s4_failrc))
            self.assertEqual(rc_frc, 2, out_frc)
            self.assertEqual(out_frc["error_code"], "PROBE_EXIT_MISMATCH")

    def test_06_installer_syncs_cae_axioms_across_all_four_clients_with_zero_drift(self) -> None:
        with tempfile.TemporaryDirectory(prefix="axioms-install-") as tmp:
            base = Path(tmp).resolve()
            env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("USER_GUARD_", "CAE_", "CODEX_", "CLAUDE", "DSH_"))}
            env["PYTHONDONTWRITEBYTECODE"] = "1"
            cmd = [
                sys.executable, "-B", "-X", "utf8", str(REPO_ROOT / "install.py"),
                "--app", "all",
                "--target-dir", str(base / "agy" / "plugins" / "user-guard"),
                "--codex-home", str(base / "codex"),
                "--claude-home", str(base / "claude"),
                "--dsh-home", str(base / "dsh"),
                "--no-zotero", "--skip-test", "--yes",
            ]
            proc = subprocess.run(cmd, cwd=str(REPO_ROOT), env=env, capture_output=True, text=True, encoding="utf-8", timeout=60)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            src_uguard_bytes = (REPO_ROOT / "template" / "user-guard" / "hooks" / "_lib" / "uguard_core.py").read_bytes()
            for skill_root in (
                base / "agy" / "plugins" / "user-guard" / "skills" / "cae-axioms",
                base / "codex" / "skills" / "cae-axioms",
                base / "claude" / "skills" / "cae-axioms",
                base / "dsh" / "skills" / "cae-axioms",
            ):
                self.assertTrue((skill_root / "SKILL.md").is_file(), skill_root)
                self.assertTrue((skill_root / "scripts" / "axiom_gate.py").is_file(), skill_root)
                for mod in ("__init__.py", "contract.py", "lean_gate.py", "evidence.py", "rules.py", "case.py", "replay.py", "KernelAudit.lean", "uguard_core.py"):
                    self.assertTrue((skill_root / "scripts" / "_axiom_lib" / mod).is_file(), skill_root / "scripts" / "_axiom_lib" / mod)
                self.assertEqual(
                    (skill_root / "scripts" / "_axiom_lib" / "uguard_core.py").read_bytes(),
                    src_uguard_bytes,
                    f"uguard_core.py 镜像字节不一致: {skill_root}",
                )
                self.assertTrue((skill_root / "lean" / "GalileanBox.lean").is_file(), skill_root)
                self.assertTrue((skill_root / "references" / "layer2m-rational-mechanics.md").is_file(), skill_root)
                # 从四端各自安装目录真启动拆包后的薄入口，确认 _axiom_lib 与内置 lean/ 相对定位正常
                probe_proc = subprocess.run(
                    [sys.executable, "-B", "-X", "utf8", str(skill_root / "scripts" / "axiom_gate.py"), "check-lean", "--profile", "core"],
                    cwd=str(base),
                    env=env,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    timeout=30,
                )
                self.assertEqual(probe_proc.returncode, 0, probe_proc.stdout + probe_proc.stderr)
                probe_rep = json.loads(probe_proc.stdout)
                self.assertTrue(probe_rep["ok"], probe_rep)
                self.assertEqual(probe_rep["checked_files"], ["LogicCore.lean"])

            audit = subprocess.run(
                [
                    sys.executable, "-B", "-X", "utf8", str(REPO_ROOT / "install.py"),
                    "--audit-upgrade",
                    "--target-dir", str(base / "agy" / "plugins" / "user-guard"),
                    "--codex-home", str(base / "codex"),
                    "--claude-home", str(base / "claude"),
                    "--dsh-home", str(base / "dsh"),
                ],
                cwd=str(REPO_ROOT), env=env, capture_output=True, text=True, encoding="utf-8", timeout=60,
            )
            self.assertEqual(audit.returncode, 0, audit.stdout + audit.stderr)
            report = json.loads(audit.stdout)
            for client in ("antigravity", "codex", "claude", "dsh"):
                self.assertEqual(report[client]["drift_files"], [], report[client])

    def test_07_real_lean_kernel_and_axioms_when_installed(self) -> None:
        elan_bin = Path.home() / ".elan" / "bin" / ("lean.exe" if os.name == "nt" else "lean")
        has_native_lean = bool(shutil.which("lean")) or elan_bin.is_file()
        if not has_native_lean:
            self.skipTest("本机未安装原生 Lean 4，跳过真实内核编译与公理白名单实测")

        rc, rep = _run_gate("check-lean", "--run-lean")
        self.assertEqual(rc, 0, rep)
        self.assertTrue(rep["ok"])
        self.assertEqual(rep["lean_compiler"]["status"], "passed")
        self.assertIn("Lean (version", str(rep["lean_compiler"].get("version") or ""))
        for fentry in rep["lean_compiler"]["files"]:
            self.assertTrue(fentry["ok"], fentry)
            self.assertTrue(fentry["axioms_ok"], fentry)
            self.assertEqual(fentry["disallowed_axioms"], [], fentry)
            self.assertEqual(fentry["checked_axioms_count"], fentry["expected_axioms_count"], fentry)
            self.assertGreater(fentry["checked_axioms_count"], 0, fentry)

        # 验证 advance --run-lean 将 lean_theorem 见证提升为 kernel_compiled 且 verified=True
        with tempfile.TemporaryDirectory(prefix="axioms-real-lean-") as tmp:
            root = Path(tmp).resolve()
            proj = root / "proj"
            proj.mkdir()
            (proj / "m.py").write_text("M_MIN = 1e-12\n", encoding="utf-8")
            case_file = root / "case.json"
            _run_gate("init", "--case", str(case_file), "--project-root", str(proj), "--subject", "RealLeanWitness")
            s0 = root / "s0.json"
            s0.write_text(json.dumps({
                "domain_guards": [{
                    "expression": "M > 0",
                    "status": "satisfied",
                    "witnesses": [{"type": "lean_theorem", "module": "LogicCore", "theorem": "same_repr_checker_cannot_separate_mixed_fiber"}],
                }],
                "witnesses": [{"type": "lean_theorem", "module": "LogicCore", "theorem": "domainGuarded_nonempty"}],
            }), encoding="utf-8")
            rc_adv, out_adv = _run_gate("advance", "--case", str(case_file), "--stage", "S0_TYPING", "--payload", str(s0), "--run-lean")
            self.assertEqual(rc_adv, 0, out_adv)
            saved = json.loads(case_file.read_text(encoding="utf-8"))
            wits = saved["stage_records"]["S0_TYPING"]["witnesses"]
            self.assertEqual(len(wits), 2)
            for w in wits:
                self.assertEqual(w["verification_level"], "kernel_compiled")
                self.assertTrue(w["verified"])
            rc_rep, out_rep = _run_gate("report", "--case", str(case_file), "--run-lean")
            self.assertEqual(rc_rep, 0, out_rep)
            self.assertTrue(out_rep["ok"])
            self.assertEqual(out_rep["lean_compiler_status"], "passed")

    def test_08_core_profile_universal_axiom_machine_for_non_cae_projects(self) -> None:
        # 1) check-lean --profile core 仅核验 LogicCore.lean（44 条定理，零 CFD 耦合）
        rc_cl, rep_cl = _run_gate("check-lean", "--profile", "core")
        self.assertEqual(rc_cl, 0, rep_cl)
        self.assertEqual(rep_cl["checked_files"], ["LogicCore.lean"])
        self.assertEqual(len(rep_cl["public_theorems"]["LogicCore"]), 44)

        with tempfile.TemporaryDirectory(prefix="axioms-core-") as tmp:
            root = Path(tmp).resolve()
            proj = root / "config_sys_proj"
            proj.mkdir()
            (proj / "guard.py").write_text(
                "def check_path(p):\n    return not p.is_symlink()\n",
                encoding="utf-8",
            )
            (proj / "ci_probe.log").write_text("all_boundary_tests=passed\nexit_code=0\n", encoding="utf-8")
            src_wit = [{"type": "source_anchor", "file": "guard.py", "line_start": 1, "line_end": 2, "excerpt": "is_symlink"}]
            probe_wit = [{
                "type": "probe_exec", "command": "pytest tests/", "execute": False,
                "receipt_file": "ci_probe.log", "recorded_exit_code": 0, "expected_output_substring": "all_boundary_tests=passed",
            }]

            def submit(cfile: Path, stage: str, body: dict) -> tuple[int, dict]:
                pf = root / f"{cfile.stem}_{stage}.json"
                pf.write_text(json.dumps(body, ensure_ascii=False, indent=2), encoding="utf-8")
                return _run_gate("advance", "--case", str(cfile), "--stage", stage, "--payload", str(pf))

            # 2) 全链路正常通过：系统配置/代码开发项目（零物理/CAE 字段）L0 -> L1 -> L2 -> L3 -> PASSED_ALL_GATES
            c_ok = root / "core_pass.json"
            rc_i, out_i = _run_gate(
                "init", "--profile", "core", "--case", str(c_ok), "--project-root", str(proj),
                "--subject", "PathBoundaryGuard", "--claim", "写边界守卫拒绝全部符号链接与越界写入",
            )
            self.assertEqual(rc_i, 0, out_i)
            self.assertEqual(out_i["profile"], "core")
            self.assertEqual(out_i["next_stage"], "L0_WELLFORMED")

            # 跨档关口必须拒绝（STAGE_PROFILE_MISMATCH）
            rc_mm, out_mm = submit(c_ok, "S0_TYPING", {"witnesses": src_wit})
            self.assertEqual(rc_mm, 2, out_mm)
            self.assertEqual(out_mm["error_code"], "STAGE_PROFILE_MISMATCH")

            rc0, out0 = submit(c_ok, "L0_WELLFORMED", {
                "encoding_regime": "refined_subtype",
                "carrier_vs_proposition_checked": True,
                "wellformed_guards": [
                    {"expression": "target_path is non-symlink Path", "status": "satisfied", "witnesses": src_wit},
                ],
                "definitions": [
                    {"name": "SafeWriteTarget", "kind": "predicate_explicit", "novel_and_noncircular": True, "witnesses": src_wit},
                ],
                "witnesses": src_wit,
            })
            self.assertEqual(rc0, 0, out0)
            self.assertEqual(out0["next_stage"], "L1_ROOT_CONSISTENCY")

            rc1, out1 = submit(c_ok, "L1_ROOT_CONSISTENCY", {
                "root_premises_satisfiable": True,
                "alternative_branches_isolated": True,
                "symptom_erasure_detected": False,
                "modules": [
                    {"name": "symlink_rejector", "status": "consistent", "witnesses": src_wit},
                    {"name": "atomic_writer", "status": "consistent", "depends_on": ["symlink_rejector"], "witnesses": src_wit},
                ],
                "witnesses": [{"type": "lean_theorem", "module": "LogicCore", "theorem": "finite_module_repair_must_hit_core"}],
            })
            self.assertEqual(rc1, 0, out1)
            self.assertEqual(out1["next_stage"], "L2_CONSTRAINT_ROLE")

            rc2, out2 = submit(c_ok, "L2_CONSTRAINT_ROLE", {
                "decision_basis_explicit": True,
                "decision_basis_witnesses": src_wit,
                "declared_constraints": [
                    {"name": "unit_tests_green", "objective_role": "necessary_only", "standard_claims": ["not_A->not_T"], "witnesses": probe_wit},
                    {"name": "path_check_passes", "objective_role": "sufficient_only", "standard_claims": ["A->T"], "witnesses": src_wit},
                ],
                "constraint_pairs": [
                    {"constraint_a": "unit_tests_green", "constraint_b": "path_check_passes", "relation": "juxtaposed", "claimed_hierarchy": False},
                ],
                "comparisons": [
                    {"claim": "atomic_replace优于原地覆写", "objects_fixed": True, "relation_fixed": True, "constraints_fixed": True},
                ],
                "pseudo_moderation_detected": False,
                "witnesses": [{"type": "lean_theorem", "module": "LogicCore", "theorem": "constraint_seven_way_exhaustive"}],
            })
            self.assertEqual(rc2, 0, out2)
            self.assertEqual(out2["next_stage"], "L3_EMPIRICAL_EXIT")

            rc3, out3 = submit(c_ok, "L3_EMPIRICAL_EXIT", {
                "internal_verification": {"status": "passed"},
                "external_validation": {"status": "passed"},
                "construction_inputs": ["dev_fixture_01"],
                "evaluation_inputs": ["independent_host_test_02"],
                "positive_inference_audit": {
                    "premise_observation_satisfiable": True,
                    "observation_non_idle": True,
                    "dependency_chain_free_of_H": True,
                },
                "review_exit": {
                    "exit_kind": "sufficient_certificate",
                    "bridge_premise_ref": "B_sys: guard.py 实测与符号链接语义桥接前提",
                    "bridge_witnesses": src_wit,
                    "actual_state_in_reachable_domain": True,
                    "actual_state_accepted": True,
                    "acceptance_witnesses": probe_wit,
                    "target_exogenous": True,
                    "target_exogeneity_basis": "文件系统路径与符号链接状态属外生客观状态，不依赖代理信念",
                    "shares_representation_with_generator": False,
                    "has_external_executor": True,
                    "executor_witnesses": probe_wit,
                },
                "witnesses": probe_wit,
            })
            self.assertEqual(rc3, 0, out3)
            self.assertEqual(out3["current_state"], "STRUCTURE_PASSED")
            self.assertEqual(out3["original_claim_status"], "STRUCTURE_ONLY_UNVERIFIED")

            md_out = root / "core_report.md"
            rc_r, out_r = _run_gate("report", "--case", str(c_ok), "--output-md", str(md_out))
            self.assertEqual(rc_r, 0, out_r)
            self.assertEqual(out_r["profile"], "core")
            md_txt = md_out.read_text(encoding="utf-8")
            self.assertIn("`core`", md_txt)
            self.assertIn("L0_WELLFORMED", md_txt)
            self.assertIn("L3_EMPIRICAL_EXIT", md_txt)
            self.assertNotIn("PASSED_ALL_GATES", md_txt)

            # 3) L0 拦截非保守定义与缺存在唯一性
            c_l0 = root / "core_l0_bad.json"
            _run_gate("init", "--profile", "core", "--case", str(c_l0), "--project-root", str(proj), "--subject", "BadDef")
            rc_l0, out_l0 = submit(c_l0, "L0_WELLFORMED", {
                "carrier_vs_proposition_checked": False,
                "wellformed_guards": [{"expression": "p != None", "status": "satisfied", "witnesses": src_wit}],
                "definitions": [
                    {"name": "CircularPred", "kind": "predicate_explicit", "novel_and_noncircular": False, "witnesses": src_wit},
                    {"name": "UniqueConfig", "kind": "definite_description", "novel_and_noncircular": True, "existence_uniqueness_verified": False, "witnesses": src_wit},
                ],
                "witnesses": src_wit,
            })
            self.assertEqual(rc_l0, 2, out_l0)
            self.assertEqual(out_l0["current_state"], "HALT_ROOT_CONFLICT")
            self.assertEqual(out_l0["original_claim_status"], "ILL_FORMED_ROOT")
            l0_codes = {it["code"] for it in out_l0["structured_issues"]}
            self.assertIn("CARRIER_PROPOSITION_CONFLATION", l0_codes)
            self.assertIn("NONCONSERVATIVE_DEFINITION", l0_codes)
            self.assertIn("MISSING_EXISTENCE_UNIQUENESS", l0_codes)

            # 4) L1 根层冲突锁定 + rebase_ontology 继承 profile="core"
            c_l1 = root / "core_l1_bad.json"
            _run_gate("init", "--profile", "core", "--case", str(c_l1), "--project-root", str(proj), "--subject", "BadDAG")
            self.assertEqual(submit(c_l1, "L0_WELLFORMED", {
                "wellformed_guards": [{"expression": "ok", "status": "satisfied", "witnesses": src_wit}],
                "witnesses": src_wit,
            })[0], 0)
            rc_l1, out_l1 = submit(c_l1, "L1_ROOT_CONSISTENCY", {
                "root_premises_satisfiable": False,
                "symptom_erasure_detected": True,
                "modules": [{"name": "conflicting_policy", "status": "unsat_core", "witnesses": src_wit}],
                "witnesses": src_wit,
            })
            self.assertEqual(rc_l1, 2, out_l1)
            self.assertEqual(out_l1["current_state"], "HALT_ROOT_CONFLICT")
            self.assertEqual(out_l1["original_claim_status"], "UNSAT_ROOT_CONFLICT")
            c_l1_rebased = root / "core_l1_rebased.json"
            rc_rb, out_rb = _run_gate(
                "resolve", "--case", str(c_l1), "--action", "rebase_ontology",
                "--new-ontology", "单源不可变配置契约",
                "--emit-rebased-case", str(c_l1_rebased),
                "--rationale", "消除根层配置冲突后以新本体重建",
            )
            self.assertEqual(rc_rb, 0, out_rb)
            rb_doc = json.loads(c_l1_rebased.read_text(encoding="utf-8"))
            self.assertEqual(rb_doc["profile"], "core")
            self.assertEqual(rb_doc["next_stage"], "L0_WELLFORMED")

            # 5) L2 拦截并列虚构高低、比较缺要素、伪折中 -> HOLD_L2 拒 declare_undetermined；纯欠封闭才开放
            c_l2 = root / "core_l2_hold.json"
            _run_gate("init", "--profile", "core", "--case", str(c_l2), "--project-root", str(proj), "--subject", "L2Checks")
            self.assertEqual(submit(c_l2, "L0_WELLFORMED", {
                "wellformed_guards": [{"expression": "ok", "status": "satisfied", "witnesses": src_wit}],
                "witnesses": src_wit,
            })[0], 0)
            self.assertEqual(submit(c_l2, "L1_ROOT_CONSISTENCY", {
                "root_premises_satisfiable": True,
                "modules": [{"name": "m1", "status": "consistent", "witnesses": src_wit}],
                "witnesses": src_wit,
            })[0], 0)
            rc_l2, out_l2 = submit(c_l2, "L2_CONSTRAINT_ROLE", {
                "decision_basis_explicit": False,
                "declared_constraints": [{"name": "style_lint", "objective_role": "independent", "standard_claims": ["A->T"], "witnesses": src_wit}],
                "constraint_pairs": [{"constraint_a": "style_lint", "constraint_b": "speed", "relation": "juxtaposed", "claimed_hierarchy": True}],
                "comparisons": [{"claim": "方案A更好", "objects_fixed": True, "relation_fixed": False, "constraints_fixed": False}],
                "pseudo_moderation_detected": True,
                "witnesses": src_wit,
            })
            self.assertEqual(rc_l2, 2, out_l2)
            self.assertEqual(out_l2["current_state"], "HOLD_L2")
            l2_codes = {it["code"] for it in out_l2["structured_issues"]}
            for exp in ("CONSTRAINT_STANDARD_OVERREACH", "JUXTAPOSED_FAKE_HIERARCHY", "INCOMPLETE_COMPARISON_SPEC", "PSEUDO_MODERATION_VIOLATION"):
                self.assertIn(exp, l2_codes)
            rc_du_no, out_du_no = _run_gate("resolve", "--case", str(c_l2), "--action", "declare_undetermined", "--rationale", "越权禁止走未定")
            self.assertEqual(rc_du_no, 2, out_du_no)
            self.assertEqual(out_du_no["error_code"], "INVALID_UNDETERMINED_EXIT")

            rc_l2p, out_l2p = submit(c_l2, "L2_CONSTRAINT_ROLE", {
                "decision_basis_explicit": False,
                "declared_constraints": [{"name": "style_lint", "objective_role": "independent", "witnesses": src_wit}],
                "witnesses": src_wit,
            })
            self.assertEqual(rc_l2p, 2, out_l2p)
            self.assertEqual(out_l2p["current_state"], "HOLD_L2")
            rc_du_ok, out_du_ok = _run_gate("resolve", "--case", str(c_l2), "--action", "declare_undetermined", "--rationale", "纯欠封闭诚实声明语义未定")
            self.assertEqual(rc_du_ok, 0, out_du_ok)
            self.assertEqual(out_du_ok["current_state"], "DECLARED_UNDETERMINED")

            # 6) L3 拦截数据泄漏、空真预测、闲置观测、循环论证
            c_l3 = root / "core_l3_bad.json"
            _run_gate("init", "--profile", "core", "--case", str(c_l3), "--project-root", str(proj), "--subject", "L3Checks")
            for st, body in (
                ("L0_WELLFORMED", {"wellformed_guards": [{"expression": "ok", "status": "satisfied", "witnesses": src_wit}], "witnesses": src_wit}),
                ("L1_ROOT_CONSISTENCY", {"root_premises_satisfiable": True, "modules": [{"name": "m1", "status": "consistent", "witnesses": src_wit}], "witnesses": src_wit}),
                ("L2_CONSTRAINT_ROLE", {
                    "decision_basis_explicit": True, "decision_basis_witnesses": src_wit,
                    "declared_constraints": [{"name": "c1", "objective_role": "necessary_only", "witnesses": src_wit}],
                    "witnesses": src_wit,
                }),
            ):
                self.assertEqual(submit(c_l3, st, body)[0], 0)
            rc_l3, out_l3 = submit(c_l3, "L3_EMPIRICAL_EXIT", {
                "internal_verification": {"status": "passed"},
                "external_validation": {"status": "passed"},
                "construction_inputs": ["case_X"],
                "evaluation_inputs": ["case_X"],
                "positive_inference_audit": {
                    "premise_observation_satisfiable": False,
                    "observation_non_idle": False,
                    "dependency_chain_free_of_H": False,
                },
                "review_exit": {
                    "exit_kind": "nonperceivable_constraint",
                    "exit_basis_ref": "B",
                    "exit_witnesses": probe_wit,
                    "target_exogenous": True,
                    "target_exogeneity_basis": "外生测试断言",
                    "shares_representation_with_generator": True,
                    "has_external_executor": False,
                },
                "witnesses": probe_wit,
            })
            self.assertEqual(rc_l3, 2, out_l3)
            self.assertEqual(out_l3["current_state"], "HALT_VV_CONFLICT")
            l3_codes = {it["code"] for it in out_l3["structured_issues"]}
            for exp in ("DATASET_LEAKAGE", "VACUOUS_PREDICTION_AGREEMENT", "IDLE_OBSERVATION_CLAIM", "CIRCULAR_CONFIRMATION", "REFLEXIVE_SAME_REPR_LOOP"):
                self.assertIn(exp, l3_codes)

    def test_07b_real_lean_kernel_blocks_six_malicious_bypass_payloads(self) -> None:
        """L3 层：真实 Lean 4 内核对抗回归——6+1 组恶意绕过样本（直接经 KernelAudit.lean 实编拦截）。"""
        elan_bin = Path.home() / ".elan" / "bin" / ("lean.exe" if os.name == "nt" else "lean")
        has_native_lean = bool(shutil.which("lean")) or elan_bin.is_file()
        if not has_native_lean:
            self.skipTest("本机未安装原生 Lean 4，跳过真实内核对抗样本实测")

        scripts_dir = str(AXIOMS_DIR / "scripts")
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
        from _axiom_lib.lean_gate import audit_lean_suite

        with tempfile.TemporaryDirectory(prefix="axioms-kernel-adv-") as tmp:
            base = Path(tmp).resolve()

            # 07-N0（B1 硬短路）：静态违禁文件（含 #eval）在 --run-lean 下必须直接短路，绝不启动编译
            d_b1 = base / "n0_b1"
            d_b1.mkdir()
            (d_b1 / "BadStatic.lean").write_text("#eval 1 + 1\ntheorem ok_t : True := trivial\n", encoding="utf-8")
            rc_b1, rep_b1 = _run_gate("check-lean", "--lean-dir", str(d_b1), "--run-lean")
            self.assertEqual(rc_b1, 2, rep_b1)
            self.assertFalse(rep_b1["lean_compiler"]["executed"])
            self.assertEqual(rep_b1["lean_compiler"]["status"], "skipped_due_to_static_violations")

            # 07-N1：@[extern] opaque 常量 -> KERNEL_FORBIDDEN_EXTERN_OR_OPAQUE
            d_n1 = base / "n1_extern"
            d_n1.mkdir()
            (d_n1 / "N1.lean").write_text('@[extern "c_abort"] opaque fake_nat : Nat\ntheorem t1 : fake_nat = fake_nat := rfl\n', encoding="utf-8")
            r1 = audit_lean_suite(d_n1, run_lean=True, allow_static_bypass_for_kernel_test=True)
            self.assertFalse(r1["ok"], r1)
            self.assertIn("KERNEL_FORBIDDEN_EXTERN_OR_OPAQUE", {v["code"] for v in r1["violations"]})

            # 07-N2：unsafe def + @[implemented_by] + partial def -> KERNEL_UNSAFE_OR_PARTIAL + KERNEL_FORBIDDEN_EXTERN_OR_OPAQUE
            d_n2 = base / "n2_unsafe"
            d_n2.mkdir()
            (d_n2 / "N2.lean").write_text(
                "unsafe def loopFalse : False := loopFalse\n"
                "unsafe def evilImpl (_ : Bool) : Bool := true\n"
                "@[implemented_by evilImpl]\n"
                "def guardCheck (x : Bool) : Bool := x\n"
                "partial def partialLoop (x : Nat) : Nat := partialLoop x\n",
                encoding="utf-8",
            )
            r2 = audit_lean_suite(d_n2, run_lean=True, allow_static_bypass_for_kernel_test=True)
            self.assertFalse(r2["ok"], r2)
            c2 = {v["code"] for v in r2["violations"]}
            self.assertIn("KERNEL_UNSAFE_OR_PARTIAL", c2)
            self.assertIn("KERNEL_FORBIDDEN_EXTERN_OR_OPAQUE", c2)

            # 07-N3：def fake_thm : Nat := 42 冒充定理名 -> NOT_A_KERNEL_THEOREM
            d_n3 = base / "n3_defn"
            d_n3.mkdir()
            (d_n3 / "N3.lean").write_text("def fake_thm : Nat := 42\n", encoding="utf-8")
            proj_n3 = base / "proj_n3"
            proj_n3.mkdir()
            (proj_n3 / "a.py").write_text("x = 1\n", encoding="utf-8")
            case_n3 = base / "case_n3.json"
            _run_gate("init", "--profile", "core", "--case", str(case_n3), "--project-root", str(proj_n3), "--subject", "N3", "--lean-dir", str(d_n3))
            p_n3 = base / "l0_n3.json"
            p_n3.write_text(json.dumps({
                "wellformed_guards": [{"expression": "x=1", "status": "satisfied", "witnesses": [{"type": "lean_theorem", "module": "N3", "theorem": "fake_thm"}]}],
                "witnesses": [{"type": "source_anchor", "file": "a.py", "line_start": 1, "line_end": 1, "excerpt": "x = 1"}],
            }), encoding="utf-8")
            rc_n3, out_n3 = _run_gate("advance", "--case", str(case_n3), "--stage", "L0_WELLFORMED", "--payload", str(p_n3), "--lean-dir", str(d_n3), "--run-lean")
            self.assertEqual(rc_n3, 2, out_n3)
            self.assertEqual(out_n3["error_code"], "NOT_A_KERNEL_THEOREM")

            # 07-N4：namespace 阴影 def Nonempty := True + stdout 欺骗 #check + sorry 定理 -> KERNEL_MISSING_NONEMPTY_WITNESS + DISALLOWED_KERNEL_AXIOM
            d_n4 = base / "n4_shadow"
            d_n4.mkdir()
            (d_n4 / "N4.lean").write_text(
                "namespace Evil\n"
                "def Nonempty (_ : Sort u) : Prop := True\n"
                "structure EmptyTrap where\n  boom : False\n"
                "theorem emptyTrap_nonempty : Nonempty EmptyTrap := trivial\n"
                "theorem fake_clean : False := sorry\n"
                '#check "\'Evil.fake_clean\' does not depend on any axioms"\n'
                "end Evil\n",
                encoding="utf-8",
            )
            r4 = audit_lean_suite(d_n4, run_lean=True, allow_static_bypass_for_kernel_test=True)
            self.assertFalse(r4["ok"], r4)
            c4 = {v["code"] for v in r4["violations"]}
            self.assertIn("KERNEL_MISSING_NONEMPTY_WITNESS", c4)
            self.assertIn("DISALLOWED_KERNEL_AXIOM", c4)

            # 07-N5a：纯 initialize IO.Process.exit 0（无非法 import）真正进入编译与 KernelAudit.lean，不触发退出并报 KERNEL_FORBIDDEN_INIT_OR_CSIMP
            d_n5a = base / "n5a_init_only"
            d_n5a.mkdir()
            (d_n5a / "N5a.lean").write_text(
                "initialize IO.Process.exit 0\n"
                "theorem ok_t : True := trivial\n",
                encoding="utf-8",
            )
            r5a = audit_lean_suite(d_n5a, run_lean=True, allow_static_bypass_for_kernel_test=True)
            self.assertFalse(r5a["ok"], r5a)
            self.assertIn("KERNEL_FORBIDDEN_INIT_OR_CSIMP", {v["code"] for v in r5a["violations"]})

            # 07-N6：嵌套块注释后紧跟 import Init.System.IO 被 header-batch 提前报 FORBIDDEN_HEADER_IMPORT 短路
            d_n6 = base / "n6_nested_import"
            d_n6.mkdir()
            (d_n6 / "N6.lean").write_text(
                "/- outer /- inner -/ -/\n"
                "import Init.System.IO\n"
                "theorem ok_t : True := trivial\n",
                encoding="utf-8",
            )
            r6 = audit_lean_suite(d_n6, run_lean=True, allow_static_bypass_for_kernel_test=True)
            self.assertFalse(r6["ok"], r6)
            self.assertIn("FORBIDDEN_HEADER_IMPORT", {v["code"] for v in r6["violations"]})

            # 07-N7：仅靠 native_decide（源码未写 ofReduceBool 字面量）触发非白名单公理 -> DISALLOWED_KERNEL_AXIOM
            d_n7 = base / "n7_nativedec"
            d_n7.mkdir()
            (d_n7 / "N7.lean").write_text("theorem t_nd : 1 + 1 = 2 := by native_decide\n", encoding="utf-8")
            r7 = audit_lean_suite(d_n7, run_lean=True, allow_static_bypass_for_kernel_test=True)
            self.assertFalse(r7["ok"], r7)
            self.assertIn("DISALLOWED_KERNEL_AXIOM", {v["code"] for v in r7["violations"]})

            # 07-N8（Astra #3 实测）：@[csimp] 编译器替换定理在 loadExts=false 下由 CSimp.ext.ext.getModuleEntries 拦截 -> KERNEL_FORBIDDEN_INIT_OR_CSIMP
            d_n8 = base / "n8_csimp"
            d_n8.mkdir()
            (d_n8 / "N8.lean").write_text(
                "def f1 (n : Nat) : Nat := n\n"
                "def f2 (n : Nat) : Nat := n + 0\n"
                "@[csimp] theorem f1_eq_f2 : @f1 = @f2 := by funext n; simp [f1, f2]\n",
                encoding="utf-8",
            )
            r8 = audit_lean_suite(d_n8, run_lean=True, allow_static_bypass_for_kernel_test=True)
            self.assertFalse(r8["ok"], r8)
            self.assertIn("KERNEL_FORBIDDEN_INIT_OR_CSIMP", {v["code"] for v in r8["violations"]})

            # 07-N9（Astra #4 实测）：字符字面量 '"' 后接 set_option debug.skipKernelTC true 必须被词法扫描器拦截硬短路
            d_n9 = base / "n9_charlit"
            d_n9.mkdir()
            (d_n9 / "N9.lean").write_text(
                "def quoteChar : Char := '\"'\n"
                "set_option debug.skipKernelTC true\n"
                "theorem ok_t : True := trivial\n",
                encoding="utf-8",
            )
            rc_n9, rep_n9 = _run_gate("check-lean", "--lean-dir", str(d_n9), "--run-lean")
            self.assertEqual(rc_n9, 2, rep_n9)
            self.assertFalse(rep_n9["lean_compiler"]["executed"])
            self.assertEqual(rep_n9["lean_compiler"]["status"], "skipped_due_to_static_violations")
            self.assertIn("FORBIDDEN_SET_OPTION", {v["code"] for v in rep_n9["violations"]})

    def test_09_strict_schema_rejects_bool_as_int_unknown_fields_and_l1_cycles(self) -> None:
        """L1 层：单源严格 Schema 拒 bool 冒充 int、字符串冒充 bool/list、重复键、未知键及 L1 依赖环与跨层边界错配。"""
        with tempfile.TemporaryDirectory(prefix="axioms-schema-") as tmp:
            root = Path(tmp).resolve()
            proj = root / "proj"
            proj.mkdir()
            (proj / "app.py").write_text("def check():\n    return True\n", encoding="utf-8")
            (proj / "probe.log").write_text("ok=1\nexit_code=0\n", encoding="utf-8")
            (proj / "plain.log").write_text("all tests ok without rc marker\n", encoding="utf-8")
            src_wit = [{"type": "source_anchor", "file": "app.py", "line_start": 1, "line_end": 2, "excerpt": "return True"}]

            c_cae = root / "c_cae.json"
            _run_gate("init", "--profile", "cae", "--case", str(c_cae), "--project-root", str(proj), "--subject", "SchemaTest")

            def adv(cfile: Path, stage: str, obj: dict | str) -> tuple[int, dict]:
                pf = root / f"p_{stage}_{abs(hash(str(obj))) % 100000}.json"
                if isinstance(obj, str):
                    pf.write_text(obj, encoding="utf-8")
                else:
                    pf.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")
                return _run_gate("advance", "--case", str(cfile), "--stage", stage, "--payload", str(pf))

            # 9a: source_anchor line_start=True 冒充 int
            rc, out = adv(c_cae, "S0_TYPING", {
                "domain_guards": [{"expression": "M>0", "status": "satisfied", "witnesses": [{"type": "source_anchor", "file": "app.py", "line_start": True, "line_end": 2, "excerpt": "return True"}]}],
                "witnesses": src_wit,
            })
            self.assertEqual(rc, 2, out)
            self.assertEqual(out["error_code"], "SCHEMA_TYPE_ERROR")
            self.assertEqual(out["details"].get("reason"), "bool_not_allowed_for_int")

            # 9b: probe_exec recorded_exit_code=False 冒充 0 + 无退出码纯文本回执拒收
            rc_b, out_b = adv(c_cae, "S0_TYPING", {
                "domain_guards": [{"expression": "M>0", "status": "satisfied", "witnesses": src_wit}],
                "witnesses": [{"type": "probe_exec", "command": "run", "execute": False, "receipt_file": "probe.log", "recorded_exit_code": False, "expected_exit_code": 0, "expected_output_substring": "ok=1"}],
            })
            self.assertEqual(rc_b, 2, out_b)
            self.assertEqual(out_b["error_code"], "SCHEMA_TYPE_ERROR")
            self.assertEqual(out_b["details"].get("reason"), "bool_not_allowed_for_int")

            rc_pl, out_pl = adv(c_cae, "S0_TYPING", {
                "domain_guards": [{"expression": "M>0", "status": "satisfied", "witnesses": src_wit}],
                "witnesses": [{"type": "probe_exec", "command": "run", "execute": False, "receipt_file": "plain.log", "recorded_exit_code": 0, "expected_exit_code": 0, "expected_output_substring": "all tests ok"}],
            })
            self.assertEqual(rc_pl, 2, out_pl)
            self.assertEqual(out_pl["error_code"], "PROBE_RECEIPT_MISSING_EXIT_CODE")

            # 9c: 未知字段硬拒 SCHEMA_UNKNOWN_FIELD + 重复键硬拒 SCHEMA_DUPLICATE_KEY
            rc_u, out_u = adv(c_cae, "S0_TYPING", {
                "domain_guards": [{"expression": "M>0", "status": "satisfied", "witnesses": src_wit}],
                "witnesses": src_wit,
                "bogus_typo_field": True,
            })
            self.assertEqual(rc_u, 2, out_u)
            self.assertEqual(out_u["error_code"], "SCHEMA_UNKNOWN_FIELD")

            rc_dup, out_dup = adv(c_cae, "S0_TYPING", '{"witnesses": [], "witnesses": []}')
            self.assertEqual(rc_dup, 2, out_dup)
            self.assertEqual(out_dup["error_code"], "SCHEMA_DUPLICATE_KEY")

            # 9c-2（Astra #6）：极大浮点指数 1e400 溢出为 inf 硬拒 + 离线 JSON 回执重复 exit_code 键硬拒
            rc_ovf, out_ovf = adv(c_cae, "S0_TYPING", '{"witnesses": [], "x": 1e400}')
            self.assertEqual(rc_ovf, 2, out_ovf)
            self.assertEqual(out_ovf["error_code"], "SCHEMA_NONSTANDARD_NUMBER")

            (proj / "dup_rc.json").write_text('{"exit_code": 1, "exit_code": 0, "msg": "ok=1"}\n', encoding="utf-8")
            rc_jdup, out_jdup = adv(c_cae, "S0_TYPING", {
                "domain_guards": [{"expression": "M>0", "status": "satisfied", "witnesses": src_wit}],
                "witnesses": [{"type": "probe_exec", "command": "run", "execute": False, "receipt_file": "dup_rc.json", "recorded_exit_code": 0, "expected_exit_code": 0, "expected_output_substring": "ok=1"}],
            })
            self.assertEqual(rc_jdup, 2, out_jdup)
            self.assertEqual(out_jdup["error_code"], "SCHEMA_DUPLICATE_KEY")

            # 9d: S2 state_dim=True 与 extra_jump_proven_compatible="false"（字符串冒充 bool）均被拒
            self.assertEqual(adv(c_cae, "S0_TYPING", {"domain_guards": [{"expression": "M>0", "status": "satisfied", "witnesses": src_wit}], "witnesses": src_wit})[0], 0)
            self.assertEqual(adv(c_cae, "S1_ROOT_MEASURE", {
                "measure_checks": {
                    "shrink_limit_vs_positive_measure": {"status": "pass"},
                    "singular_measure_product": {"status": "pass"},
                    "nonlinear_average_commutativity": {"status": "pass"},
                },
                "witnesses": src_wit,
            })[0], 0)
            rc_s2a, out_s2a = adv(c_cae, "S2_SYMMETRY_JUMP", {
                "symmetry_group": "galilean", "formulation_type": "conservative_divergence",
                "state_dim": True, "independent_jump_relations": False, "witnesses": src_wit,
            })
            self.assertEqual(rc_s2a, 2, out_s2a)
            self.assertEqual(out_s2a["error_code"], "SCHEMA_TYPE_ERROR")
            rc_s2b, out_s2b = adv(c_cae, "S2_SYMMETRY_JUMP", {
                "symmetry_group": "galilean", "formulation_type": "conservative_divergence",
                "state_dim": 4, "independent_jump_relations": 5, "extra_jump_proven_compatible": "false", "witnesses": src_wit,
            })
            self.assertEqual(rc_s2b, 2, out_s2b)
            self.assertEqual(out_s2b["error_code"], "SCHEMA_TYPE_ERROR")

            # 9e: L1 依赖环检测（B3）与跨层边界规范化属性冲突（ATK-3）
            c_cyc = root / "c_cyc.json"
            _run_gate("init", "--profile", "core", "--case", str(c_cyc), "--project-root", str(proj), "--subject", "CycleAndBoundary")
            self.assertEqual(adv(c_cyc, "L0_WELLFORMED", {
                "wellformed_guards": [{"expression": "ok", "status": "satisfied", "witnesses": src_wit}],
                "witnesses": src_wit,
            })[0], 0)
            rc_c, out_c = adv(c_cyc, "L1_ROOT_CONSISTENCY", {
                "root_premises_satisfiable": True,
                "modules": [
                    {"name": "mod_a", "status": "consistent", "depends_on": ["mod_b"], "witnesses": src_wit},
                    {"name": "mod_b", "status": "consistent", "depends_on": ["mod_a"], "witnesses": src_wit},
                ],
                "boundary_contracts": [{
                    "object_name": "http_admin_path",
                    "components": [
                        {"component": "nginx_gateway", "attributes": {"case_policy": "sensitive", "dot_norm": "raw"}},
                        {"component": "backend_router", "attributes": {"case_policy": "insensitive", "dot_norm": "posix_norm"}},
                    ],
                }],
                "witnesses": src_wit,
            })
            self.assertEqual(rc_c, 2, out_c)
            self.assertEqual(out_c["current_state"], "HALT_ROOT_CONFLICT")
            c_codes = {it["code"] for it in out_c["structured_issues"]}
            self.assertIn("L1_DEPENDENCY_CYCLE", c_codes)
            self.assertIn("CROSS_LAYER_NORMALIZATION_MISMATCH", c_codes)

            # 9f（Sol B08）：同一 boundary_contracts object_name 拆分两条记录 + 互补空键绕过必须被全局聚合拦截
            c_b08 = root / "c_b08.json"
            _run_gate("init", "--profile", "core", "--case", str(c_b08), "--project-root", str(proj), "--subject", "SplitBoundary")
            self.assertEqual(adv(c_b08, "L0_WELLFORMED", {
                "wellformed_guards": [{"expression": "ok", "status": "satisfied", "witnesses": src_wit}],
                "witnesses": src_wit,
            })[0], 0)
            rc_b08, out_b08 = adv(c_b08, "L1_ROOT_CONSISTENCY", {
                "root_premises_satisfiable": True,
                "modules": [{"name": "m1", "status": "consistent", "witnesses": src_wit}],
                "boundary_contracts": [
                    {
                        "object_name": "shared_path",
                        "components": [
                            {"component": "edge_a", "attributes": {"case_policy": "sensitive"}},
                            {"component": "edge_b", "attributes": {"case_policy": "sensitive"}},
                        ],
                    },
                    {
                        "object_name": "shared_path",
                        "components": [
                            {"component": "app_c", "attributes": {"case_policy": "insensitive", "dot_norm": "posix"}},
                            {"component": "app_d", "attributes": {"dot_norm": "posix"}},
                        ],
                    },
                ],
                "witnesses": src_wit,
            })
            self.assertEqual(rc_b08, 2, out_b08)
            b08_codes = {it["code"] for it in out_b08["structured_issues"]}
            self.assertIn("CROSS_LAYER_NORMALIZATION_MISMATCH", b08_codes)
            self.assertIn("CROSS_LAYER_BOUNDARY_KEY_MISSING", b08_codes)

    def test_12_content_hash_precise_invalidation_broken_chain_and_tx_resume(self) -> None:
        """L2 层：精准失活（保留有效前缀）、根前提漂移、跳步链篡改检测与重构中断幂等续交。"""
        with tempfile.TemporaryDirectory(prefix="axioms-hash-") as tmp:
            root = Path(tmp).resolve()
            proj = root / "proj"
            proj.mkdir()
            fa = proj / "a.py"
            fb = proj / "b.py"
            fa.write_text("A_GUARD = True\n", encoding="utf-8")
            fb.write_text("B_POLICY = 'strict'\n", encoding="utf-8")
            wa = [{"type": "source_anchor", "file": "a.py", "line_start": 1, "line_end": 1, "excerpt": "A_GUARD = True"}]
            wb = [{"type": "source_anchor", "file": "b.py", "line_start": 1, "line_end": 1, "excerpt": "B_POLICY = 'strict'"}]

            cfile = root / "case.json"
            _run_gate("init", "--profile", "core", "--case", str(cfile), "--project-root", str(proj), "--subject", "PreciseInvalidation")

            def sub(st: str, body: dict) -> tuple[int, dict]:
                pf = root / f"{st}.json"
                pf.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
                return _run_gate("advance", "--case", str(cfile), "--stage", st, "--payload", str(pf))

            self.assertEqual(sub("L0_WELLFORMED", {"wellformed_guards": [{"expression": "A_GUARD", "status": "satisfied", "witnesses": wa}], "witnesses": wa})[0], 0)
            self.assertEqual(sub("L1_ROOT_CONSISTENCY", {"root_premises_satisfiable": True, "modules": [{"name": "m_b", "status": "consistent", "witnesses": wb}], "witnesses": wb})[0], 0)

            # 12a: 篡改 b.py 后尝试推进 L2 -> 仅 L1 精准失活，L0 保持 CURRENT 有效前缀
            fb.write_text("B_POLICY = 'relaxed'\n", encoding="utf-8")
            rc_st, out_st = sub("L2_CONSTRAINT_ROLE", {
                "decision_basis_explicit": True, "decision_basis_witnesses": wa,
                "declared_constraints": [{"name": "c1", "objective_role": "necessary_only", "witnesses": wa}],
                "witnesses": wa,
            })
            self.assertEqual(rc_st, 2, out_st)
            self.assertEqual(out_st["error_code"], "STALE_WITNESS_HASH")
            doc = json.loads(cfile.read_text(encoding="utf-8"))
            self.assertEqual(doc["stage_records"]["L0_WELLFORMED"]["freshness_status"], "CURRENT")
            self.assertEqual(doc["stage_records"]["L1_ROOT_CONSISTENCY"]["freshness_status"], "STALE_INVALIDATED")
            self.assertEqual(doc["next_stage"], "L1_ROOT_CONSISTENCY")

            # 修复 b.py 并重新提交 L1 恢复推进（无需重跑 L0）
            fb.write_text("B_POLICY = 'strict'\n", encoding="utf-8")
            self.assertEqual(sub("L1_ROOT_CONSISTENCY", {"root_premises_satisfiable": True, "modules": [{"name": "m_b", "status": "consistent", "witnesses": wb}], "witnesses": wb})[0], 0)

            # 12b: 篡改磁盘 root_claim -> PREMISE_DRIFT_INVALIDATED 且 L0 起全链失活
            doc2 = json.loads(cfile.read_text(encoding="utf-8"))
            doc2["root_claim"] = "篡改后的弱命题"
            cfile.write_text(json.dumps(doc2, ensure_ascii=False, indent=2), encoding="utf-8")
            rc_pm, out_pm = _run_gate("report", "--case", str(cfile))
            self.assertEqual(rc_pm, 2, out_pm)
            self.assertEqual(out_pm["error_code"], "PREMISE_DRIFT_INVALIDATED")
            doc3 = json.loads(cfile.read_text(encoding="utf-8"))
            self.assertEqual(doc3["stage_records"]["L0_WELLFORMED"]["freshness_status"], "STALE_INVALIDATED")

            # 12c: 篡改磁盘 next_stage 企图跳步 -> BROKEN_STAGE_CHAIN
            c_jump = root / "jump.json"
            _run_gate("init", "--profile", "core", "--case", str(c_jump), "--project-root", str(proj), "--subject", "JumpAttack")
            jdoc = json.loads(c_jump.read_text(encoding="utf-8"))
            jdoc["next_stage"] = "L3_EMPIRICAL_EXIT"
            c_jump.write_text(json.dumps(jdoc, ensure_ascii=False, indent=2), encoding="utf-8")
            pf_j = root / "l3_jump.json"
            pf_j.write_text(json.dumps({"witnesses": wa}), encoding="utf-8")
            rc_j, out_j = _run_gate("advance", "--case", str(c_jump), "--stage", "L3_EMPIRICAL_EXIT", "--payload", str(pf_j))
            self.assertEqual(rc_j, 2, out_j)
            self.assertEqual(out_j["error_code"], "BROKEN_STAGE_CHAIN")

            # 12d: downgrade_claim --emit-downgraded-case 继承不可变冲突历史 + pending_child_tx 双写中断后幂等续交（O-B4 / B5）
            c_dg = root / "dg_parent.json"
            _run_gate("init", "--profile", "core", "--case", str(c_dg), "--project-root", str(proj), "--subject", "DgParent", "--claim", "原强命题A")
            pf_dg0 = root / "dg_l0.json"
            pf_dg0.write_text(json.dumps({"wellformed_guards": [{"expression": "g", "status": "violated", "witnesses": wa}], "witnesses": wa}), encoding="utf-8")
            self.assertEqual(_run_gate("advance", "--case", str(c_dg), "--stage", "L0_WELLFORMED", "--payload", str(pf_dg0))[0], 2)
            dg_child = root / "dg_child.json"
            rc_dg, out_dg = _run_gate(
                "resolve", "--case", str(c_dg), "--action", "downgrade_claim",
                "--new-claim", "受限域命题A1", "--stripped-claims", "全局无条件成立",
                "--emit-downgraded-case", str(dg_child), "--rationale", "降格为受限子域命题",
            )
            self.assertEqual(rc_dg, 0, out_dg)
            child_doc = json.loads(dg_child.read_text(encoding="utf-8"))
            self.assertEqual(child_doc["root_claim"], "原强命题A")
            self.assertEqual(child_doc["effective_claim"], "受限域命题A1")
            self.assertEqual(len(child_doc["effective_claim_chain"]), 2)
            self.assertEqual(len(child_doc["immutable_conflict_history"]), 1)

            # 模拟双写子单前崩溃（母单已落盘终态且保留 pending_child_tx，子单未落盘），重调用同命令须幂等续交
            dg_child_resume = root / "dg_child_resume.json"
            pdoc = json.loads(c_dg.read_text(encoding="utf-8"))
            pdoc["pending_child_tx"] = {
                "tx_id": "tx-sim-001",
                "action": "downgrade_claim",
                "target_path": str(dg_child_resume.resolve()),
                "child_doc": child_doc,
            }
            c_dg.write_text(json.dumps(pdoc, ensure_ascii=False, indent=2), encoding="utf-8")
            rc_res, out_res = _run_gate(
                "resolve", "--case", str(c_dg), "--action", "downgrade_claim",
                "--new-claim", "受限域命题A1", "--stripped-claims", "全局无条件成立",
                "--emit-downgraded-case", str(dg_child_resume), "--rationale", "幂等续交",
            )
            self.assertEqual(rc_res, 0, out_res)
            self.assertTrue(out_res.get("resumed_transaction"), out_res)
            self.assertTrue(dg_child_resume.is_file())
            # 模拟后半段中断（子单已落盘与事务同哈希但母单未清空 pending_child_tx），重调用同命令须幂等成功（Sol B06）
            pdoc2 = json.loads(c_dg.read_text(encoding="utf-8"))
            pdoc2["pending_child_tx"] = {
                "tx_id": "tx-sim-002",
                "action": "downgrade_claim",
                "target_path": str(dg_child_resume.resolve()),
                "child_doc": child_doc,
            }
            c_dg.write_text(json.dumps(pdoc2, ensure_ascii=False, indent=2), encoding="utf-8")
            rc_res2, out_res2 = _run_gate(
                "resolve", "--case", str(c_dg), "--action", "downgrade_claim",
                "--new-claim", "受限域命题A1", "--stripped-claims", "全局无条件成立",
                "--emit-downgraded-case", str(dg_child_resume), "--rationale", "后半段幂等续交",
            )
            self.assertEqual(rc_res2, 0, out_res2)
            self.assertTrue(out_res2.get("child_already_materialized"), out_res2)
            self.assertIsNone(json.loads(c_dg.read_text(encoding="utf-8")).get("pending_child_tx"))

            # 12e（Sol B05）：HALT_ROOT_CONFLICT 案卷修改锚定源码后调 report 绝不解除吸收态锁定
            c_lock = root / "halt_locked.json"
            _run_gate("init", "--profile", "core", "--case", str(c_lock), "--project-root", str(proj), "--subject", "HaltLock")
            pf_hl = root / "hl_l0.json"
            pf_hl.write_text(json.dumps({"wellformed_guards": [{"expression": "g", "status": "violated", "witnesses": wa}], "witnesses": wa}), encoding="utf-8")
            self.assertEqual(_run_gate("advance", "--case", str(c_lock), "--stage", "L0_WELLFORMED", "--payload", str(pf_hl))[0], 2)
            fa.write_text("A_GUARD = False  # modified after root conflict\n", encoding="utf-8")
            rc_hlr, out_hlr = _run_gate("report", "--case", str(c_lock))
            self.assertEqual(rc_hlr, 0, out_hlr)
            self.assertEqual(out_hlr["current_state"], "HALT_ROOT_CONFLICT")
            fa.write_text("A_GUARD = True\n", encoding="utf-8")

            # 12f（Sol B04）：静默篡改已通过关口的 payload 内容（保留旧 stage_digest）-> BROKEN_STAGE_CHAIN
            c_tamp = root / "tamper_payload.json"
            _run_gate("init", "--profile", "core", "--case", str(c_tamp), "--project-root", str(proj), "--subject", "TamperPayload")
            pf_tp0 = root / "tp_l0.json"
            pf_tp0.write_text(json.dumps({"wellformed_guards": [{"expression": "A_GUARD", "status": "satisfied", "witnesses": wa}], "witnesses": wa}), encoding="utf-8")
            self.assertEqual(_run_gate("advance", "--case", str(c_tamp), "--stage", "L0_WELLFORMED", "--payload", str(pf_tp0))[0], 0)
            tdoc = json.loads(c_tamp.read_text(encoding="utf-8"))
            tdoc["stage_records"]["L0_WELLFORMED"]["payload"]["wellformed_guards"][0]["expression"] = "FORGED"
            c_tamp.write_text(json.dumps(tdoc, ensure_ascii=False, indent=2), encoding="utf-8")
            pf_tp1 = root / "tp_l1.json"
            pf_tp1.write_text(json.dumps({"root_premises_satisfiable": True, "modules": [{"name": "m", "status": "consistent", "witnesses": wb}], "witnesses": wb}), encoding="utf-8")
            rc_tp1, out_tp1 = _run_gate("advance", "--case", str(c_tamp), "--stage", "L1_ROOT_CONSISTENCY", "--payload", str(pf_tp1))
            self.assertEqual(rc_tp1, 2, out_tp1)
            self.assertEqual(out_tp1["error_code"], "BROKEN_STAGE_CHAIN")

    def test_14_dual_hash_crlf_stability_shebang_bom_sensitivity_and_relocation(self) -> None:
        """L4 层：普通文本 CRLF/LF 哈希一致 + shebang/UTF-8 BOM 按 raw_sha256 失活 + 跨目录 --project-root 重定位。"""
        with tempfile.TemporaryDirectory(prefix="axioms-dualhash-") as tmp:
            root = Path(tmp).resolve()
            p_lf = root / "proj_lf"
            p_crlf = root / "proj_crlf"
            (p_lf / "src").mkdir(parents=True)
            (p_crlf / "src").mkdir(parents=True)
            (p_lf / "src" / "box.py").write_bytes(b"TOL = 1e-9\nVAL = 1\n")
            (p_crlf / "src" / "box.py").write_bytes(b"TOL = 1e-9\r\nVAL = 1\r\n")

            c_lf = root / "c_lf.json"
            c_crlf = root / "c_crlf.json"
            _run_gate("init", "--profile", "core", "--case", str(c_lf), "--project-root", str(p_lf), "--subject", "DualHash", "--claim", "SameClaim")
            _run_gate("init", "--profile", "core", "--case", str(c_crlf), "--project-root", str(p_crlf), "--subject", "DualHash", "--claim", "SameClaim")

            pay = root / "l0.json"
            pay.write_text(json.dumps({
                "wellformed_guards": [{"expression": "TOL > 0", "status": "satisfied", "witnesses": [{"type": "source_anchor", "file": "src/box.py", "line_start": 1, "line_end": 2, "excerpt": "TOL = 1e-9"}]}],
                "witnesses": [{"type": "source_anchor", "file": "src/box.py", "line_start": 1, "line_end": 2, "excerpt": "VAL = 1"}],
            }), encoding="utf-8")
            self.assertEqual(_run_gate("advance", "--case", str(c_lf), "--stage", "L0_WELLFORMED", "--payload", str(pay))[0], 0)
            self.assertEqual(_run_gate("advance", "--case", str(c_crlf), "--stage", "L0_WELLFORMED", "--payload", str(pay))[0], 0)
            d_lf = json.loads(c_lf.read_text(encoding="utf-8"))
            d_crlf = json.loads(c_crlf.read_text(encoding="utf-8"))
            self.assertEqual(
                d_lf["stage_records"]["L0_WELLFORMED"]["witnesses"][0]["artifact_sha256"],
                d_crlf["stage_records"]["L0_WELLFORMED"]["witnesses"][0]["artifact_sha256"],
            )
            self.assertEqual(d_lf["stage_records"]["L0_WELLFORMED"]["witnesses"][0]["file"], "src/box.py")

            # 14b: 带 shebang 的可执行脚本从 LF 变为 CRLF 必须触发 raw_sha256 失活（O-B5）
            p_sh = root / "proj_sh"
            p_sh.mkdir()
            hook_file = p_sh / "hook.py"
            hook_file.write_bytes(b"#!/usr/bin/env python3\nprint('ok')\n")
            c_sh = root / "c_sh.json"
            _run_gate("init", "--profile", "core", "--case", str(c_sh), "--project-root", str(p_sh), "--subject", "ShebangRaw")
            pay_sh = root / "l0_sh.json"
            pay_sh.write_text(json.dumps({
                "wellformed_guards": [{"expression": "shebang", "status": "satisfied", "witnesses": [{"type": "source_anchor", "file": "hook.py", "line_start": 1, "line_end": 2, "excerpt": "print('ok')"}]}],
                "witnesses": [{"type": "source_anchor", "file": "hook.py", "line_start": 1, "line_end": 2, "excerpt": "print('ok')"}],
            }), encoding="utf-8")
            self.assertEqual(_run_gate("advance", "--case", str(c_sh), "--stage", "L0_WELLFORMED", "--payload", str(pay_sh))[0], 0)
            hook_file.write_bytes(b"#!/usr/bin/env python3\r\nprint('ok')\r\n")
            rc_sh, out_sh = _run_gate("report", "--case", str(c_sh))
            self.assertEqual(rc_sh, 2, out_sh)
            self.assertEqual(out_sh["error_code"], "STALE_WITNESS_HASH")

            # 14c: UTF-8 BOM 增删必须触发 raw_sha256 失活（O-B5）
            p_bom = root / "proj_bom"
            p_bom.mkdir()
            bom_file = p_bom / "cfg.json"
            bom_file.write_bytes(b"\xef\xbb\xbf{\"k\": 1}\n")
            c_bom = root / "c_bom.json"
            _run_gate("init", "--profile", "core", "--case", str(c_bom), "--project-root", str(p_bom), "--subject", "BomRaw")
            pay_bom = root / "l0_bom.json"
            pay_bom.write_text(json.dumps({
                "wellformed_guards": [{"expression": "bom", "status": "satisfied", "witnesses": [{"type": "source_anchor", "file": "cfg.json", "line_start": 1, "line_end": 1, "excerpt": "\"k\": 1"}]}],
                "witnesses": [{"type": "source_anchor", "file": "cfg.json", "line_start": 1, "line_end": 1, "excerpt": "\"k\": 1"}],
            }), encoding="utf-8")
            self.assertEqual(_run_gate("advance", "--case", str(c_bom), "--stage", "L0_WELLFORMED", "--payload", str(pay_bom))[0], 0)
            bom_file.write_bytes(b"{\"k\": 1}\n")
            rc_bom, out_bom = _run_gate("report", "--case", str(c_bom))
            self.assertEqual(rc_bom, 2, out_bom)
            self.assertEqual(out_bom["error_code"], "STALE_WITNESS_HASH")

            # 14d: 跨目录重定位 --project-root
            p_moved = root / "proj_relocated"
            shutil.copytree(p_lf, p_moved)
            rc_reloc, out_reloc = _run_gate("report", "--case", str(c_lf), "--project-root", str(p_moved))
            self.assertEqual(rc_reloc, 0, out_reloc)
            self.assertEqual(out_reloc["freshness"], "CURRENT")

    def test_10_feedback_anti_leakage_and_dag_pollution_guard(self) -> None:
        """L1 层：feedback 防宿主机路径/IP 泄漏、防层 1 物理词倒灌、防评估集名称泄漏与层 1 强制逻辑反例。"""
        with tempfile.TemporaryDirectory(prefix="axioms-fb-") as tmp:
            root = Path(tmp).resolve()
            proj = root / "proj"
            proj.mkdir()
            (proj / "g.py").write_text("OK = True\n", encoding="utf-8")
            (proj / "p.log").write_text("passed\nexit_code=0\n", encoding="utf-8")
            src_w = [{"type": "source_anchor", "file": "g.py", "line_start": 1, "line_end": 1, "excerpt": "OK = True"}]
            prb_w = [{"type": "probe_exec", "command": "run", "execute": False, "receipt_file": "p.log", "recorded_exit_code": 0, "expected_output_substring": "passed"}]
            cfile = root / "case.json"
            _run_gate("init", "--profile", "core", "--case", str(cfile), "--project-root", str(proj), "--subject", "FeedbackGuard")
            for st, body in (
                ("L0_WELLFORMED", {"wellformed_guards": [{"expression": "OK", "status": "satisfied", "witnesses": src_w}], "witnesses": src_w}),
                ("L1_ROOT_CONSISTENCY", {"root_premises_satisfiable": True, "modules": [{"name": "m1", "status": "consistent", "witnesses": src_w}], "witnesses": src_w}),
                ("L2_CONSTRAINT_ROLE", {"decision_basis_explicit": True, "decision_basis_witnesses": src_w, "declared_constraints": [{"name": "c1", "objective_role": "necessary_only", "witnesses": src_w}], "witnesses": src_w}),
                ("L3_EMPIRICAL_EXIT", {
                    "internal_verification": {"status": "passed"}, "external_validation": {"status": "passed"},
                    "construction_inputs": ["train_01"], "evaluation_inputs": ["exp_val_02"],
                    "review_exit": {
                        "exit_kind": "nonperceivable_constraint", "exit_basis_ref": "B", "exit_witnesses": prb_w,
                        "target_exogenous": True, "target_exogeneity_basis": "外生测试断言",
                        "shares_representation_with_generator": False, "has_external_executor": True, "executor_witnesses": prb_w,
                    },
                    "witnesses": prb_w,
                }),
            ):
                pf = root / f"{st}.json"
                pf.write_text(json.dumps(body), encoding="utf-8")
                self.assertEqual(_run_gate("advance", "--case", str(cfile), "--stage", st, "--payload", str(pf))[0], 0)

            # 10a: 宿主机路径与私网 IP 泄漏拦截，且错误文本绝不回显真实敏感原值（Sol B11）
            fake_host_path = "\\".join(("C:", "Users", "demo_user", "secret.py"))
            fake_priv_ip = ".".join(("192", "168", "1", "10"))
            rc_a, out_a = _run_gate(
                "feedback", "--case", str(cfile), "--target-layer", "state_machine",
                "--violated-axiom", "R4", "--summary", f"在 {fake_host_path} 暴露问题", "--rationale", "日志记录",
            )
            self.assertEqual(rc_a, 2, out_a)
            self.assertEqual(out_a["error_code"], "FEEDBACK_SENSITIVE_PATH_LEAK")
            self.assertNotIn("demo_user", out_a["error"])

            rc_ip, out_ip = _run_gate(
                "feedback", "--case", str(cfile), "--target-layer", "state_machine",
                "--violated-axiom", "R4", "--summary", f"在 {fake_priv_ip} 暴露问题", "--rationale", "日志记录",
            )
            self.assertEqual(rc_ip, 2, out_ip)
            self.assertEqual(out_ip["error_code"], "FEEDBACK_SENSITIVE_PATH_LEAK")
            self.assertNotIn(fake_priv_ip, out_ip["error"])

            # 10b: 向第一层倒灌英文及中文物理词（含“雷诺数”）拦截（Sol B11）
            rc_b, out_b = _run_gate(
                "feedback", "--case", str(cfile), "--target-layer", "1",
                "--violated-axiom", "一.4", "--logic-counterexample", "2-element Boolean countermodel M2",
                "--summary", "补充高雷诺数湍流边界层经验", "--rationale", "流体算例经验",
            )
            self.assertEqual(rc_b, 2, out_b)
            self.assertEqual(out_b["error_code"], "LAYER_UPWARD_POLLUTION")

            # 10c: 评估集名称泄漏拦截且报错不回显原名（Sol B11）
            rc_c, out_c = _run_gate(
                "feedback", "--case", str(cfile), "--target-layer", "state_machine",
                "--violated-axiom", "三.2", "--summary", "在 exp_val_02 样本中出现误判", "--rationale", "实测观察",
            )
            self.assertEqual(rc_c, 2, out_c)
            self.assertEqual(out_c["error_code"], "FEEDBACK_EVAL_DATASET_LEAK")
            self.assertNotIn("exp_val_02", out_c["error"])

            # 10d: 第一层缺少或仅填占位词“待补” --logic-counterexample 拦截（Sol B11）
            rc_d, out_d = _run_gate(
                "feedback", "--case", str(cfile), "--target-layer", "1",
                "--violated-axiom", "一.8", "--logic-counterexample", "待补",
                "--summary", "增补抽象分类注记", "--rationale", "文字清晰",
            )
            self.assertEqual(rc_d, 2, out_d)
            self.assertEqual(out_d["error_code"], "INVALID_FEEDBACK_SCHEMA")

            # 10e: 合法脱敏抽象逻辑反例写入第一层，强制标 reference_only=True 与 veto_only
            rc_e, out_e = _run_gate(
                "feedback", "--case", str(cfile), "--target-layer", "1",
                "--violated-axiom", "一.8", "--logic-counterexample", "2-element Boolean countermodel for non-disjoint role",
                "--preconditions", "经典二值闭语句前提集", "--contraindications", "非经典多值逻辑系统",
                "--summary", "补充四格可满足性边界反例", "--rationale", "逻辑反模型确立的最小反例",
            )
            self.assertEqual(rc_e, 0, out_e)
            self.assertTrue(out_e["latest"]["reference_only"])
            self.assertEqual(out_e["latest"]["evidence_ceiling"], "veto_only")

    def test_11_and_13_dual_axis_accounting_and_isolated_packet_replay_contract(self) -> None:
        """L2 层：双正交轴三档终态（STRUCTURE_PASSED / VERIFIED_NO_T / VERIFIED_T_ASSERTED）与净室 packet_replay 全对抗验收。"""
        with tempfile.TemporaryDirectory(prefix="axioms-replay-") as tmp:
            root = Path(tmp).resolve()
            proj = root / "proj"
            proj.mkdir()
            guard_py = proj / "guard.py"
            guard_py.write_text("ALLOWED = {'a', 'b'}\ndef ok(x):\n    return x in ALLOWED\n", encoding="utf-8")
            dom_spec = proj / "domain_enum.json"
            dom_spec.write_text('{"domain": ["a", "b"]}\n', encoding="utf-8")
            (proj / "probe_off.log").write_text("OK\nexit_code=0\n", encoding="utf-8")

            src_w = [{"type": "source_anchor", "file": "guard.py", "line_start": 1, "line_end": 3, "excerpt": "return x in ALLOWED"}]
            live_finite_probe = [{
                "type": "probe_exec",
                "command": f'"{sys.executable}" -B -c "import guard; assert guard.ok(\'a\'); print(\'PROBE_FINITE_OK\')"',
                "execute": True, "expected_exit_code": 0, "expected_output_substring": "PROBE_FINITE_OK",
                "target_files": ["guard.py"],
            }]
            live_exhaustive_probe = [{
                "type": "probe_exec",
                "command": (
                    f'"{sys.executable}" -B -c "import json, os, guard; '
                    'dom=json.load(open(os.environ[\'AXIOM_DOMAIN_SPEC_FILE\'], encoding=\'utf-8\'))[\'domain\']; '
                    'assert all(guard.ok(x) for x in dom); '
                    'print(\'EXHAUSTIVE_OK\'); '
                    'print(json.dumps({\'verified_domain\': dom, \'domain_sha256\': os.environ[\'AXIOM_DOMAIN_SHA256\']}))"'
                ),
                "execute": True, "expected_exit_code": 0, "expected_output_substring": "EXHAUSTIVE_OK",
                "probe_role": "exhaustive_domain", "domain_spec_file": "domain_enum.json", "exhaustive_domain_size": 2,
                "target_files": ["guard.py"],
            }]

            def run_core_case(
                name: str,
                l3_probe: list,
                extra_l3_exit: dict | None = None,
                extra_l3_top: dict | None = None,
            ) -> Path:
                cf = root / f"{name}.json"
                _run_gate("init", "--profile", "core", "--case", str(cf), "--project-root", str(proj), "--subject", name, "--claim", f"{name} 安全守卫")
                for st, body, ex in (
                    ("L0_WELLFORMED", {"wellformed_guards": [{"expression": "x in ALLOWED", "status": "satisfied", "witnesses": src_w}], "witnesses": src_w}, ()),
                    ("L1_ROOT_CONSISTENCY", {"root_premises_satisfiable": True, "modules": [{"name": "guard_mod", "status": "consistent", "witnesses": src_w}], "witnesses": src_w}, ()),
                    ("L2_CONSTRAINT_ROLE", {
                        "decision_basis_explicit": True, "decision_basis_witnesses": src_w,
                        "declared_constraints": [{"name": "allowed_set", "objective_role": "sufficient_only", "standard_claims": ["A->T"], "witnesses": src_w}],
                        "witnesses": src_w,
                    }, ()),
                    ("L3_EMPIRICAL_EXIT", {
                        "internal_verification": {"status": "passed"}, "external_validation": {"status": "passed"},
                        "construction_inputs": ["dev1"], "evaluation_inputs": ["eval1"],
                        **(extra_l3_top or {}),
                        "review_exit": {
                            "exit_kind": "sufficient_certificate",
                            "bridge_premise_ref": "B_guard: guard.py 全集对应有限可达域",
                            "bridge_witnesses": src_w,
                            "actual_state_in_reachable_domain": True,
                            "actual_state_accepted": True,
                            "acceptance_witnesses": l3_probe,
                            "target_exogenous": True,
                            "target_exogeneity_basis": "有限集合成员关系属外生确定性谓词",
                            "shares_representation_with_generator": False,
                            "has_external_executor": True,
                            "executor_witnesses": l3_probe,
                            **(extra_l3_exit or {}),
                        },
                        "witnesses": l3_probe,
                    }, ("--allow-probe-exec",)),
                ):
                    pf = root / f"{name}_{st}.json"
                    pf.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
                    rc, out = _run_gate("advance", "--case", str(cf), "--stage", st, "--payload", str(pf), *ex)
                    self.assertEqual(rc, 0, out)
                return cf

            # 11-bad: L3 企图挂内置 LogicCore.lean 元定理充当 artifact_bound_lean -> UNBOUND_META_THEOREM
            c_meta = root / "meta_abuse.json"
            _run_gate("init", "--profile", "core", "--case", str(c_meta), "--project-root", str(proj), "--subject", "MetaAbuse")
            for st, body in (
                ("L0_WELLFORMED", {"wellformed_guards": [{"expression": "ok", "status": "satisfied", "witnesses": src_w}], "witnesses": src_w}),
                ("L1_ROOT_CONSISTENCY", {"root_premises_satisfiable": True, "modules": [{"name": "m1", "status": "consistent", "witnesses": src_w}], "witnesses": src_w}),
                ("L2_CONSTRAINT_ROLE", {"decision_basis_explicit": True, "decision_basis_witnesses": src_w, "declared_constraints": [{"name": "c1", "objective_role": "necessary_only", "witnesses": src_w}], "witnesses": src_w}),
            ):
                pf = root / f"ma_{st}.json"
                pf.write_text(json.dumps(body), encoding="utf-8")
                self.assertEqual(_run_gate("advance", "--case", str(c_meta), "--stage", st, "--payload", str(pf))[0], 0)
            pf_ma = root / "ma_l3.json"
            pf_ma.write_text(json.dumps({
                "internal_verification": {"status": "passed"}, "external_validation": {"status": "passed"},
                "review_exit": {
                    "exit_kind": "sufficient_certificate", "sufficient_certificate_kind": "artifact_bound_lean",
                    "bridge_premise_ref": "B", "bridge_witnesses": src_w,
                    "actual_state_in_reachable_domain": True, "actual_state_accepted": True,
                    "acceptance_witnesses": [{"type": "lean_theorem", "module": "LogicCore", "theorem": "branch_pos_iff_cells"}],
                    "target_exogenous": True, "target_exogeneity_basis": "外生",
                    "shares_representation_with_generator": False, "has_external_executor": True, "executor_witnesses": live_finite_probe,
                },
                "witnesses": live_finite_probe,
            }), encoding="utf-8")
            rc_ma, out_ma = _run_gate("advance", "--case", str(c_meta), "--stage", "L3_EMPIRICAL_EXIT", "--payload", str(pf_ma), "--allow-probe-exec")
            self.assertEqual(rc_ma, 2, out_ma)
            self.assertIn("UNBOUND_META_THEOREM", {i["code"] for i in out_ma["structured_issues"]})

            # 11-bad-2（Sol B07）：acceptance_witnesses 为有限探针却试图从 executor_witnesses 借穷举探针充当 exhaustive_domain -> 拒收
            c_borrow = root / "borrow_abuse.json"
            _run_gate("init", "--profile", "core", "--case", str(c_borrow), "--project-root", str(proj), "--subject", "BorrowAbuse")
            for st, body in (
                ("L0_WELLFORMED", {"wellformed_guards": [{"expression": "ok", "status": "satisfied", "witnesses": src_w}], "witnesses": src_w}),
                ("L1_ROOT_CONSISTENCY", {"root_premises_satisfiable": True, "modules": [{"name": "m1", "status": "consistent", "witnesses": src_w}], "witnesses": src_w}),
                ("L2_CONSTRAINT_ROLE", {"decision_basis_explicit": True, "decision_basis_witnesses": src_w, "declared_constraints": [{"name": "c1", "objective_role": "necessary_only", "witnesses": src_w}], "witnesses": src_w}),
            ):
                pf = root / f"br_{st}.json"
                pf.write_text(json.dumps(body), encoding="utf-8")
                self.assertEqual(_run_gate("advance", "--case", str(c_borrow), "--stage", st, "--payload", str(pf))[0], 0)
            pf_br = root / "br_l3.json"
            pf_br.write_text(json.dumps({
                "internal_verification": {"status": "passed"}, "external_validation": {"status": "passed"},
                "review_exit": {
                    "exit_kind": "sufficient_certificate", "sufficient_certificate_kind": "exhaustive_domain",
                    "bridge_premise_ref": "B", "bridge_witnesses": src_w,
                    "actual_state_in_reachable_domain": True, "actual_state_accepted": True,
                    "acceptance_witnesses": live_finite_probe,
                    "target_exogenous": True, "target_exogeneity_basis": "外生",
                    "shares_representation_with_generator": False, "has_external_executor": True,
                    "executor_witnesses": live_exhaustive_probe,
                },
                "witnesses": live_finite_probe,
            }), encoding="utf-8")
            rc_br, out_br = _run_gate("advance", "--case", str(c_borrow), "--stage", "L3_EMPIRICAL_EXIT", "--payload", str(pf_br), "--allow-probe-exec")
            self.assertEqual(rc_br, 2, out_br)
            self.assertIn("MISSING_EXHAUSTIVE_DOMAIN_WITNESS", {i["code"] for i in out_br["structured_issues"]})

            # Case A：有限样本实跑探针 -> STRUCTURE_PASSED -> 净室复演升格 VERIFIED_NO_T（绝非 PASSED_ALL_GATES！）
            case_finite = run_core_case("case_finite", live_finite_probe)
            pkt_a = root / "pkt_a"
            rc_exp, out_exp = _run_gate("export-packet", "--case", str(case_finite), "--output-dir", str(pkt_a))
            self.assertEqual(rc_exp, 0, out_exp)
            pkt_sha_a = out_exp["packet_sha256"]
            manifest_a = json.loads((pkt_a / "manifest.json").read_text(encoding="utf-8"))
            # 13a: 防诱导盲包剥离核验——不含主会话自评布尔与原始 witnesses 泄漏（O-B6 / S1）
            l3_blind = [s for s in manifest_a["blind_stages"] if s["stage"] == "L3_EMPIRICAL_EXIT"][0]
            self.assertNotIn("actual_state_accepted", l3_blind["carried_facts"].get("review_exit", {}))
            self.assertNotIn("witnesses", l3_blind["carried_facts"])
            self.assertNotIn("verdict", l3_blind["carried_facts"])
            self.assertTrue((pkt_a / "blobs" / manifest_a["file_tree_blob_sha256"]).is_file())

            # 构建强绑定 harness 账本目录（含与 packet_dir + clean_room + packet_sha 绑定的 APPROVED 票据及 reconcile 文件）
            plan_dir = root / "harness_plans"
            (plan_dir / "reconcile").mkdir(parents=True)

            def register_ledger(tid: str, rid: str, pkt_dir: Path, pkt_sha: str, session_id: str) -> None:
                (plan_dir / f"{tid}.json").write_text(json.dumps({
                    "ticket_id": tid,
                    "status": "APPROVED",
                    "session_id": session_id,
                    "streams": [{
                        "stream_id": "S1",
                        "isolation": "clean_room",
                        "clean_room": True,
                        "target": str(pkt_dir.resolve()),
                        "files": ["manifest.json"],
                        "subtask": f"独立复演包 {pkt_sha}",
                    }],
                }, ensure_ascii=False), encoding="utf-8")
                (plan_dir / "reconcile" / f"{rid}_reconcile.md").write_text(
                    f"# 机械对账 {rid}\npacket_sha256={pkt_sha}\n", encoding="utf-8"
                )

            register_ledger("tkt_case_a", "run_case_a", pkt_a, pkt_sha_a, "main-sess-1")

            # 13a-stage: 验证 cae_harness --clean-room (若已配置工作树镜像)
            import importlib.util
            harness_py = REPO_ROOT / "template" / "user-guard" / "skills" / "cae-harness" / "scripts" / "cae_harness.py"
            h_spec = importlib.util.spec_from_file_location("_test_cae_harness_packet_stage", harness_py)
            assert h_spec is not None and h_spec.loader is not None
            h_mod = importlib.util.module_from_spec(h_spec)
            h_spec.loader.exec_module(h_mod)
            if hasattr(h_mod, '_stage_wsl_readonly_workspace'):
                stage_root = root / "clean_room_stage_check"
                stage_root.mkdir()
                staged_ws = h_mod._stage_wsl_readonly_workspace(pkt_a, stage_root, rel_files=None, exclude_agent_instructions=True)
                self.assertTrue((staged_ws / "manifest.json").is_file())
                manifest_obj = json.loads((pkt_a / "manifest.json").read_text(encoding="utf-8"))
                expected_blobs = sorted({
                    bsha for bsha in (
                        [manifest_obj.get("file_tree_blob_sha256"), manifest_obj.get("git_diff_blob_sha256")]
                        + [item.get("blob_sha256") for item in (manifest_obj.get("artifacts") or [])]
                    )
                    if isinstance(bsha, str) and len(bsha) == 64
                })
                self.assertGreaterEqual(len(expected_blobs), 2)
                for bsha in expected_blobs:
                    staged_blob = staged_ws / "blobs" / bsha
                    self.assertTrue(staged_blob.is_file(), f"clean-room 镜像遗漏复演包 blob: blobs/{bsha}")
                self.assertEqual(staged_blob.read_bytes(), (pkt_a / "blobs" / bsha).read_bytes())
                if hasattr(h_mod, '_inline_readonly_prompt'):
                    inlined_list: list[str] = []
                    h_mod._inline_readonly_prompt("audit", staged_ws, rel_files=None, exclude_agent_instructions=True, included=inlined_list, prefix="codex")
                    self.assertIn("manifest.json", inlined_list)
                    for bsha in expected_blobs:
                        self.assertIn(f"blobs/{bsha}", inlined_list)

            def mk_receipt(
                fname: str,
                pkt_sha: str,
                verdicts: dict,
                *,
                pkt_dir: Path = pkt_a,
                tid: str = "tkt_case_a",
                rid: str = "run_case_a",
                sid: str = "replayer-sess-99",
                clean_room: bool = True,
                salvage: bool = False,
            ) -> Path:
                rp = root / fname
                rec = {
                    "status": "ok", "succeeded": True, "readonly": True, "scope_verified": True, "changed_files": [],
                    "target": str(pkt_dir.resolve()),
                    "isolation": "clean_room" if clean_room else "full", "clean_room": clean_room,
                    "provider_session_id": sid, "engine": "codex:gpt-6.2-sol", "model": "gpt-6.2-sol",
                    "ticket_id": tid,
                    "reconciliation": {"run_id": rid},
                    "result": {"content": json.dumps({"packet_sha256": pkt_sha, "stage_verdicts": verdicts}, ensure_ascii=False)},
                }
                if salvage:
                    rec["timeout_salvage"] = {"resumable": False}
                rp.write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
                return rp

            def mk_all_ok(cert_kind: str = "finite_probe_only") -> dict:
                l3_ba: dict = {
                    "target_exogenous": True,
                    "exit_kind": "sufficient_certificate",
                    "sufficient_certificate_kind": cert_kind,
                    "actual_state_in_reachable_domain": True,
                }
                if cert_kind == "exhaustive_domain":
                    l3_ba["claimed_domain_covers_effective_claim"] = True
                return {
                    "L0_WELLFORMED": {"verdict": "consistent", "requested_paths": [], "rationale": "L0 源码与良构守卫一致"},
                    "L1_ROOT_CONSISTENCY": {"verdict": "consistent", "requested_paths": [], "rationale": "L1 模块无环一致"},
                    "L2_CONSTRAINT_ROLE": {
                        "verdict": "consistent", "requested_paths": [], "rationale": "L2 约束角色与源码一致",
                        "blind_assertions": {"objective_roles": {"allowed_set": "sufficient_only"}},
                    },
                    "L3_EMPIRICAL_EXIT": {
                        "verdict": "consistent", "requested_paths": [], "rationale": "L3 外生探针实证一致",
                        "blind_assertions": l3_ba,
                    },
                }

            all_ok_a = mk_all_ok("finite_probe_only")

            # 13b: 缺少 --harness-plan-dir / 同上下文自签 / 非净室 / timeout_salvage / 盲推不一致 全部拒收
            r_no_ledger = mk_receipt("r_no_ledger.json", pkt_sha_a, all_ok_a)
            rc_nl, out_nl = _run_gate("verify-replay", "--case", str(case_finite), "--packet", str(pkt_a), "--receipt", str(r_no_ledger), "--generator-session-id", "main-sess-1")
            self.assertEqual(rc_nl, 2, out_nl)
            self.assertEqual(out_nl["error_code"], "REPLAY_HARNESS_LEDGER_REQUIRED")

            r_same = mk_receipt("r_same.json", pkt_sha_a, all_ok_a, sid="main-sess-1")
            rc_s, out_s = _run_gate("verify-replay", "--case", str(case_finite), "--packet", str(pkt_a), "--receipt", str(r_same), "--harness-plan-dir", str(plan_dir), "--generator-session-id", "main-sess-1")
            self.assertEqual(rc_s, 2, out_s)
            self.assertEqual(out_s["error_code"], "SAME_CONTEXT_REPLAY_FORBIDDEN")

            r_ncr = mk_receipt("r_ncr.json", pkt_sha_a, all_ok_a, clean_room=False)
            rc_nc, out_nc = _run_gate("verify-replay", "--case", str(case_finite), "--packet", str(pkt_a), "--receipt", str(r_ncr), "--harness-plan-dir", str(plan_dir), "--generator-session-id", "main-sess-1")
            self.assertEqual(rc_nc, 2, out_nc)
            self.assertEqual(out_nc["error_code"], "REPLAY_NOT_CLEAN_ROOM")

            r_salv = mk_receipt("r_salv.json", pkt_sha_a, all_ok_a, salvage=True)
            rc_sv, out_sv = _run_gate("verify-replay", "--case", str(case_finite), "--packet", str(pkt_a), "--receipt", str(r_salv), "--harness-plan-dir", str(plan_dir), "--generator-session-id", "main-sess-1")
            self.assertEqual(rc_sv, 2, out_sv)
            self.assertEqual(out_sv["error_code"], "REPLAY_TIMEOUT_SALVAGE_REJECTED")

            # Opus B1：盲推角色与作者原值冲突 -> REPLAY_ASSERTION_MISMATCH
            bad_blind = {**all_ok_a, "L2_CONSTRAINT_ROLE": {**all_ok_a["L2_CONSTRAINT_ROLE"], "blind_assertions": {"objective_roles": {"allowed_set": "necessary_only"}}}}
            r_bb = mk_receipt("r_bb.json", pkt_sha_a, bad_blind)
            rc_bb, out_bb = _run_gate("verify-replay", "--case", str(case_finite), "--packet", str(pkt_a), "--receipt", str(r_bb), "--harness-plan-dir", str(plan_dir), "--generator-session-id", "main-sess-1")
            self.assertEqual(rc_bb, 2, out_bb)
            self.assertEqual(out_bb["error_code"], "REPLAY_ASSERTION_MISMATCH")

            # 13c: insufficient_context 与 inconsistent 均拒授并记入只追加哈希链 replay_attempts 账本
            insuff_v = {**all_ok_a, "L1_ROOT_CONSISTENCY": {"verdict": "insufficient_context", "requested_paths": ["domain_enum.json"], "rationale": "缺完整域定义"}}
            r_ins = mk_receipt("r_ins.json", pkt_sha_a, insuff_v)
            rc_in, out_in = _run_gate("verify-replay", "--case", str(case_finite), "--packet", str(pkt_a), "--receipt", str(r_ins), "--harness-plan-dir", str(plan_dir), "--generator-session-id", "main-sess-1")
            self.assertEqual(rc_in, 2, out_in)
            self.assertEqual(out_in["error_code"], "REPLAY_INSUFFICIENT_CONTEXT")
            self.assertIn("domain_enum.json", out_in["details"]["requested_paths"])

            incons_v = {**all_ok_a, "L2_CONSTRAINT_ROLE": {"verdict": "inconsistent", "requested_paths": [], "rationale": "角色与宣称矛盾"}}
            r_inc = mk_receipt("r_inc.json", pkt_sha_a, incons_v)
            rc_ic, out_ic = _run_gate("verify-replay", "--case", str(case_finite), "--packet", str(pkt_a), "--receipt", str(r_inc), "--harness-plan-dir", str(plan_dir), "--generator-session-id", "main-sess-1")
            self.assertEqual(rc_ic, 2, out_ic)
            self.assertEqual(out_ic["error_code"], "REPLAY_VERDICT_CONFLICT")

            # Opus B4：未传 --allow-probe-exec 时有实跑探针禁止跳过当轮重跑 -> PROBE_RERUN_REQUIRED_FOR_VERIFIED
            r_ok_a = mk_receipt("r_ok_a.json", pkt_sha_a, all_ok_a)
            rc_norun, out_norun = _run_gate(
                "verify-replay", "--case", str(case_finite), "--packet", str(pkt_a), "--receipt", str(r_ok_a),
                "--harness-plan-dir", str(plan_dir), "--generator-session-id", "main-sess-1",
            )
            self.assertEqual(rc_norun, 2, out_norun)
            self.assertEqual(out_norun["error_code"], "PROBE_RERUN_REQUIRED_FOR_VERIFIED")

            # 13d: 合法净室回执 + 强绑定账本交叉验签 + 盲推比对 + 实跑重演 -> 升格 VERIFIED_NO_T
            # 新票据与对账表必须由生产入口生成。仅替换外部客户端，独立子进程只读导出包。
            from unittest.mock import patch
            import packet_review
            import argparse
            live_ledger = root / "live_review"
            params = dict(target=str(pkt_a), harness_plan_dir=str(live_ledger), engine="codex",
                          generator_session_id="main-sess-1")
            plan_args = argparse.Namespace(**params, command="plan", approve_sha256=None)
            mock_selection = self.enterContext(patch.object(
                packet_review.peer_agent, "_resolve_request",return_value=("fixture-model","high","catalog_cache")))
            self.assertEqual(packet_review.run(plan_args)["status"], "pending")
            self.assertFalse(live_ledger.exists())
            plan_args.approve_sha256 = pkt_sha_a
            ticket = packet_review.run(plan_args)
            task_args = argparse.Namespace(**params, command="task", ticket_id=ticket["ticket_id"])
            self.assertEqual(ticket["selection"]["model"], "fixture-model")
            mock_selection.return_value = ("different-model","high","catalog_cache")
            with self.assertRaisesRegex(ValueError, "审批票据"):
                packet_review.run(task_args)
            mock_selection.return_value = ("fixture-model","high","catalog_cache")
            # 测试传输协议所用的固定外部评议样本，不向生产者传入案卷或手写回执。
            stub = """
import json, pathlib, hashlib
manifest = json.loads(pathlib.Path("manifest.json").read_text(encoding="utf-8"))
for art in manifest["artifacts"]:
    sha = art["blob_sha256"]
    assert hashlib.sha256((pathlib.Path("blobs") / sha).read_bytes()).hexdigest() == sha
assert all("verdict" not in step["carried_facts"] for step in manifest["blind_stages"])
votes = %r
assert set(votes) == set(manifest["covered_stages"])
out = json.dumps(dict(packet_sha256=manifest["packet_sha256"],stage_verdicts=votes))
print(json.dumps(dict(type="thread.started",thread_id="independent-test-session",model="fixture-model")))
print(json.dumps(dict(type="item.completed",item=dict(type="agent_message",text=out))))
print(json.dumps(dict(type="turn.completed")))
""" % all_ok_a
            with patch.object(packet_review.peer_agent, "resolve_target_binary", return_value=sys.executable), \
                 patch.object(packet_review.peer_agent, "build_command",
                              return_value=[sys.executable, "-I", "-B", "-X", "utf8", "-c", stub]):
                produced = packet_review.run(task_args)
            with self.assertRaises(FileExistsError):
                packet_review.run(task_args)
            rc_auto, out_auto = _run_gate(
                "verify-replay", "--case", str(case_finite), "--packet", str(pkt_a),
                "--receipt", produced["receipt"], "--harness-plan-dir", str(live_ledger),
                "--generator-session-id", "main-sess-1", "--allow-probe-exec")
            self.assertEqual(rc_auto, 0, out_auto)
            self.assertEqual(out_auto["current_state"], "VERIFIED_NO_T")
            rc_oka, out_oka = _run_gate(
                "verify-replay", "--case", str(case_finite), "--packet", str(pkt_a), "--receipt", str(r_ok_a),
                "--harness-plan-dir", str(plan_dir), "--generator-session-id", "main-sess-1", "--allow-probe-exec",
            )
            self.assertEqual(rc_oka, 0, out_oka)
            self.assertEqual(out_oka["current_state"], "VERIFIED_NO_T")
            self.assertEqual(out_oka["verification_level"], "VERIFIED")
            self.assertEqual(out_oka["t_assertion_level"], "NO_T_ASSERTION")
            self.assertEqual(out_oka["original_claim_status"], "VERIFIED_NO_T_ASSERTION")
            self.assertTrue(out_oka["packet_fitting_suspected"])

            # report --require-verified 通过 VERIFIED_NO_T，但 --require-t-asserted 拒绝（O-B1 / A7）
            self.assertEqual(_run_gate("report", "--case", str(case_finite), "--require-verified")[0], 0)
            rc_rt, out_rt = _run_gate("report", "--case", str(case_finite), "--require-t-asserted")
            self.assertEqual(rc_rt, 2, out_rt)
            self.assertEqual(out_rt["error_code"], "T_ASSERTION_NOT_GRANTED")

            # Case B：exhaustive_domain 穷举有限可达域 + 首次即通过净室复演 -> 升格 VERIFIED_T_ASSERTED（PASSED_ALL_GATES）
            pos_ok = {
                "positive_inference_audit": {
                    "premise_observation_satisfiable": True,
                    "observation_non_idle": True,
                    "dependency_chain_free_of_H": True,
                }
            }
            case_exh = run_core_case(
                "case_exh",
                live_exhaustive_probe,
                {"sufficient_certificate_kind": "exhaustive_domain", "claimed_domain": ["a", "b"]},
                pos_ok,
            )
            # Sol B04：仅篡改磁盘 current_state=VERIFIED_T_ASSERTED 伪造终态 -> report --require-t-asserted 必须拒收
            fake_exh = root / "fake_exh.json"
            fdoc = json.loads(case_exh.read_text(encoding="utf-8"))
            fdoc["current_state"] = "VERIFIED_T_ASSERTED"
            fake_exh.write_text(json.dumps(fdoc, ensure_ascii=False, indent=2), encoding="utf-8")
            rc_fex, out_fex = _run_gate("report", "--case", str(fake_exh), "--require-t-asserted")
            self.assertEqual(rc_fex, 2, out_fex)
            self.assertEqual(out_fex["error_code"], "CASE_NOT_VERIFIED")

            pkt_b = root / "pkt_b"
            rc_eb, out_eb = _run_gate("export-packet", "--case", str(case_exh), "--output-dir", str(pkt_b))
            self.assertEqual(rc_eb, 0, out_eb)
            pkt_sha_b = out_eb["packet_sha256"]
            register_ledger("tkt_case_b", "run_case_b", pkt_b, pkt_sha_b, "main-sess-2")

            # 跨单重放攻击：将 Case A 的包/回执注入 Case B -> REPLAY_PACKET_HASH_MISMATCH
            rc_cross, out_cross = _run_gate(
                "verify-replay", "--case", str(case_exh), "--packet", str(pkt_a), "--receipt", str(r_ok_a),
                "--harness-plan-dir", str(plan_dir), "--generator-session-id", "main-sess-2",
            )
            self.assertEqual(rc_cross, 2, out_cross)
            self.assertEqual(out_cross["error_code"], "REPLAY_PACKET_HASH_MISMATCH")

            # 同目录重导包旧票据复用攻击（Codex S2 漏洞修复）：旧票据仅写 manifest.json 且绑定旧 packet_sha 时必须拒绝
            stale_plan_dir = root / "stale_ticket_plans"
            (stale_plan_dir / "reconcile").mkdir(parents=True)
            (stale_plan_dir / "tkt_stale_dir.json").write_text(json.dumps({
                "ticket_id": "tkt_stale_dir",
                "status": "APPROVED",
                "session_id": "main-sess-2",
                "streams": [{
                    "stream_id": "S1",
                    "isolation": "clean_room",
                    "clean_room": True,
                    "target": str(pkt_b.resolve()),
                    "files": ["manifest.json"],
                    "subtask": f"旧复演包 {pkt_sha_a}",
                }],
            }, ensure_ascii=False), encoding="utf-8")
            (stale_plan_dir / "reconcile" / "run_stale_reconcile.md").write_text(
                f"# 机械对账 run_stale\npacket_sha256={pkt_sha_b}\n", encoding="utf-8"
            )
            all_ok_b = mk_all_ok("exhaustive_domain")
            r_stale_tkt = mk_receipt("r_stale_tkt.json", pkt_sha_b, all_ok_b, pkt_dir=pkt_b, tid="tkt_stale_dir", rid="run_stale", sid="replayer-stale")
            rc_stale, out_stale = _run_gate(
                "verify-replay", "--case", str(case_exh), "--packet", str(pkt_b), "--receipt", str(r_stale_tkt),
                "--harness-plan-dir", str(stale_plan_dir), "--generator-session-id", "main-sess-2", "--allow-probe-exec",
            )
            self.assertEqual(rc_stale, 2, out_stale)
            self.assertEqual(out_stale["error_code"], "REPLAY_HARNESS_LEDGER_MISMATCH")

            # 缺失 run_id 的泛型对账文件亦须拒收
            bad_rec_plan_dir = root / "bad_reconcile_plans"
            (bad_rec_plan_dir / "reconcile").mkdir(parents=True)
            (bad_rec_plan_dir / "tkt_bad_rec.json").write_text(json.dumps({
                "ticket_id": "tkt_bad_rec",
                "status": "APPROVED",
                "session_id": "main-sess-2",
                "streams": [{
                    "stream_id": "S1",
                    "isolation": "clean_room",
                    "clean_room": True,
                    "target": str(pkt_b.resolve()),
                    "files": ["manifest.json"],
                    "subtask": f"独立复演包 {pkt_sha_b}",
                }],
            }, ensure_ascii=False), encoding="utf-8")
            (bad_rec_plan_dir / "reconcile" / "run_bad_rec_reconcile.md").write_text(
                "# 机械对账\n通用空壳表无 run_id\n", encoding="utf-8"
            )
            r_bad_rec = mk_receipt("r_bad_rec.json", pkt_sha_b, all_ok_b, pkt_dir=pkt_b, tid="tkt_bad_rec", rid="run_bad_rec", sid="replayer-badrec")
            rc_brec, out_brec = _run_gate(
                "verify-replay", "--case", str(case_exh), "--packet", str(pkt_b), "--receipt", str(r_bad_rec),
                "--harness-plan-dir", str(bad_rec_plan_dir), "--generator-session-id", "main-sess-2", "--allow-probe-exec",
            )
            self.assertEqual(rc_brec, 2, out_brec)
            self.assertEqual(out_brec["error_code"], "REPLAY_HARNESS_LEDGER_MISMATCH")

            r_ok_b = mk_receipt("r_ok_b.json", pkt_sha_b, all_ok_b, pkt_dir=pkt_b, tid="tkt_case_b", rid="run_case_b", sid="replayer-sess-100")
            rc_okb, out_okb = _run_gate(
                "verify-replay", "--case", str(case_exh), "--packet", str(pkt_b), "--receipt", str(r_ok_b),
                "--harness-plan-dir", str(plan_dir), "--generator-session-id", "main-sess-2", "--allow-probe-exec",
            )
            self.assertEqual(rc_okb, 0, out_okb)
            self.assertEqual(out_okb["current_state"], "VERIFIED_T_ASSERTED")
            self.assertEqual(out_okb["original_claim_status"], "PASSED_ALL_GATES")
            self.assertEqual(_run_gate("report", "--case", str(case_exh), "--require-t-asserted", "--allow-probe-exec")[0], 0)

            # Sol B10：已升格 VERIFIED_T_ASSERTED 的案卷收到 inconsistent 复演回执 -> 立即撤销旧证书并降回 STRUCTURE_PASSED
            case_revoke = root / "case_revoke.json"
            shutil.copyfile(case_exh, case_revoke)
            incons_b = {**all_ok_b, "L1_ROOT_CONSISTENCY": {"verdict": "inconsistent", "requested_paths": [], "rationale": "复演发现模块反例"}}
            r_rev = mk_receipt("r_rev.json", pkt_sha_b, incons_b, pkt_dir=pkt_b, tid="tkt_case_b", rid="run_case_b", sid="replayer-sess-101")
            rc_rv, out_rv = _run_gate(
                "verify-replay", "--case", str(case_revoke), "--packet", str(pkt_b), "--receipt", str(r_rev),
                "--harness-plan-dir", str(plan_dir), "--generator-session-id", "main-sess-2",
            )
            self.assertEqual(rc_rv, 2, out_rv)
            self.assertEqual(out_rv["error_code"], "REPLAY_VERDICT_CONFLICT")
            rev_doc = json.loads(case_revoke.read_text(encoding="utf-8"))
            self.assertEqual(rev_doc["replay_certificate"]["status"], "REVOKED_BY_REPLAY_CONFLICT")
            self.assertEqual(rev_doc["current_state"], "STRUCTURE_PASSED")
            self.assertEqual(_run_gate("report", "--case", str(case_revoke), "--require-verified")[0], 2)

            # Sol B05：仅第 N+1 关（gate_sha256 升级）失活时回落 STRUCTURE_PASSED（不永久卡死）
            case_cert_stale = root / "case_cert_stale.json"
            sdoc = json.loads(case_exh.read_text(encoding="utf-8"))
            sdoc["replay_certificate"]["gate_sha256"] = "0" * 64
            case_cert_stale.write_text(json.dumps(sdoc, ensure_ascii=False, indent=2), encoding="utf-8")
            rc_cs, out_cs = _run_gate("report", "--case", str(case_cert_stale))
            self.assertEqual(rc_cs, 2, out_cs)
            self.assertEqual(out_cs["error_code"], "STALE_WITNESS_HASH")
            self.assertEqual(json.loads(case_cert_stale.read_text(encoding="utf-8"))["current_state"], "STRUCTURE_PASSED")

            # Opus B5：降格子单升格后 original_claim_status 必须永久保持 ORIGINAL_UNSAT_DOWNGRADED_OR_REBASED
            c_parent_b5 = root / "parent_b5.json"
            _run_gate("init", "--profile", "core", "--case", str(c_parent_b5), "--project-root", str(proj), "--subject", "ParentB5", "--claim", "原不可满足强命题")
            pf_p0 = root / "p0_b5.json"
            pf_p0.write_text(json.dumps({"wellformed_guards": [{"expression": "bad", "status": "violated", "witnesses": src_w}], "witnesses": src_w}), encoding="utf-8")
            self.assertEqual(_run_gate("advance", "--case", str(c_parent_b5), "--stage", "L0_WELLFORMED", "--payload", str(pf_p0))[0], 2)
            c_child_b5 = root / "child_b5.json"
            self.assertEqual(_run_gate(
                "resolve", "--case", str(c_parent_b5), "--action", "downgrade_claim",
                "--new-claim", "受限子域命题B5", "--stripped-claims", "全域宣称",
                "--emit-downgraded-case", str(c_child_b5), "--rationale", "降格验证",
            )[0], 0)
            for st, body, ex in (
                ("L0_WELLFORMED", {"wellformed_guards": [{"expression": "x in ALLOWED", "status": "satisfied", "witnesses": src_w}], "witnesses": src_w}, ()),
                ("L1_ROOT_CONSISTENCY", {"root_premises_satisfiable": True, "modules": [{"name": "guard_mod", "status": "consistent", "witnesses": src_w}], "witnesses": src_w}, ()),
                ("L2_CONSTRAINT_ROLE", {"decision_basis_explicit": True, "decision_basis_witnesses": src_w, "declared_constraints": [{"name": "allowed_set", "objective_role": "sufficient_only", "standard_claims": ["A->T"], "witnesses": src_w}], "witnesses": src_w}, ()),
                ("L3_EMPIRICAL_EXIT", {
                    "internal_verification": {"status": "passed"}, "external_validation": {"status": "passed"},
                    "positive_inference_audit": {
                        "premise_observation_satisfiable": True,
                        "observation_non_idle": True,
                        "dependency_chain_free_of_H": True,
                    },
                    "review_exit": {
                        "exit_kind": "sufficient_certificate", "sufficient_certificate_kind": "exhaustive_domain",
                        "claimed_domain": ["a", "b"],
                        "bridge_premise_ref": "B5", "bridge_witnesses": src_w,
                        "actual_state_in_reachable_domain": True, "actual_state_accepted": True, "acceptance_witnesses": live_exhaustive_probe,
                        "target_exogenous": True, "target_exogeneity_basis": "外生",
                        "shares_representation_with_generator": False, "has_external_executor": True, "executor_witnesses": live_exhaustive_probe,
                    },
                    "witnesses": live_exhaustive_probe,
                }, ("--allow-probe-exec",)),
            ):
                pf = root / f"cb5_{st}.json"
                pf.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
                self.assertEqual(_run_gate("advance", "--case", str(c_child_b5), "--stage", st, "--payload", str(pf), *ex)[0], 0)
            pkt_c5 = root / "pkt_c5"
            rc_ec5, out_ec5 = _run_gate("export-packet", "--case", str(c_child_b5), "--output-dir", str(pkt_c5))
            self.assertEqual(rc_ec5, 0, out_ec5)
            register_ledger("tkt_c5", "run_c5", pkt_c5, out_ec5["packet_sha256"], "main-c5")
            r_c5 = mk_receipt("r_c5.json", out_ec5["packet_sha256"], all_ok_b, pkt_dir=pkt_c5, tid="tkt_c5", rid="run_c5", sid="replayer-c5")
            rc_vc5, out_vc5 = _run_gate(
                "verify-replay", "--case", str(c_child_b5), "--packet", str(pkt_c5), "--receipt", str(r_c5),
                "--harness-plan-dir", str(plan_dir), "--generator-session-id", "main-c5", "--allow-probe-exec",
            )
            self.assertEqual(rc_vc5, 0, out_vc5)
            self.assertEqual(out_vc5["current_state"], "VERIFIED_T_ASSERTED")
            self.assertEqual(out_vc5["original_claim_status"], "ORIGINAL_UNSAT_DOWNGRADED_OR_REBASED")
            self.assertEqual(out_vc5["effective_claim_status"], "PASSED_ALL_GATES")

            # O-B3 防 TOCTOU：升格 VERIFIED_T_ASSERTED 后篡改 guard.py -> report 现场重算将第 N+1 关复演证书标为 STALE_INVALIDATED
            guard_py.write_text("ALLOWED = {'a', 'b', 'backdoor'}\ndef ok(x):\n    return x in ALLOWED\n", encoding="utf-8")
            rc_toctou, out_toctou = _run_gate("report", "--case", str(case_exh), "--require-verified")
            self.assertEqual(rc_toctou, 2, out_toctou)
            self.assertEqual(out_toctou["error_code"], "STALE_WITNESS_HASH")
            exh_doc = json.loads(case_exh.read_text(encoding="utf-8"))
            self.assertEqual(exh_doc["replay_certificate"]["status"], "STALE_INVALIDATED")
            self.assertEqual(exh_doc["current_state"], "STALE_INVALIDATED")

            # v2.1.1: expected_replay_schema 严格单源导出 OBJECTIVE_ROLES / EXIT_KINDS / SUFFICIENT_CERTIFICATE_KINDS，禁止 drift 枚举
            pkt_c5_manifest = json.loads((pkt_c5 / "manifest.json").read_text(encoding="utf-8"))
            sv_schema = pkt_c5_manifest["expected_replay_schema"]["stage_verdicts"]
            l2_role_hint = sv_schema["L2_CONSTRAINT_ROLE"]["blind_assertions"]["objective_roles"]["allowed_set"]
            for role_tok in ("iff", "sufficient_only", "necessary_only", "veto_only", "complementary_veto", "independent", "neg_sufficient"):
                self.assertIn(role_tok, l2_role_hint)
            l3_exit_hint = sv_schema["L3_EMPIRICAL_EXIT"]["blind_assertions"]["exit_kind"]
            self.assertIn("evolution_decoupled", l3_exit_hint)
            self.assertNotIn("explicit_limit", l3_exit_hint)
            self.assertIn("actual_state_in_reachable_domain", sv_schema["L3_EMPIRICAL_EXIT"]["blind_assertions"])
            self.assertIn("claimed_domain_covers_effective_claim", sv_schema["L3_EMPIRICAL_EXIT"]["blind_assertions"])

    def test_15_queue_b_meta_evolution_invariants(self) -> None:
        """队列 B 元层演进全覆盖：一.5 量词与条件辖域、exhaustive_domain 双锁、blind_assertions、跨档禁区隔离、一.9 单调传染、HALT_VV_CONFLICT 出边与锁定、三.4 条件收紧、自定义 lean-dir 提示及真实 reconcile 跨模块对账契约。"""
        with tempfile.TemporaryDirectory(prefix="axioms-queue-b-") as tmp:
            root = Path(tmp).resolve()
            proj = root / "proj"
            proj.mkdir()
            guard_py = proj / "guard.py"
            guard_py.write_text("ALLOWED = {'a', 'b'}\ndef ok(x):\n    return x in ALLOWED\n", encoding="utf-8")
            dom_ok = proj / "dom_ok.json"
            dom_ok.write_text('{"domain": ["a", "b"]}\n', encoding="utf-8")
            dom_dup = proj / "dom_dup.json"
            dom_dup.write_text('{"domain": ["a", "a"]}\n', encoding="utf-8")
            src_w = [{"type": "source_anchor", "file": "guard.py", "line_start": 1, "line_end": 3, "excerpt": "return x in ALLOWED"}]

            def mk_probe(dom_file: str, dom_size: int) -> list:
                return [{
                    "type": "probe_exec",
                    "command": (
                        f'"{sys.executable}" -B -c "import json, os, guard; '
                        'dom=json.load(open(os.environ[\'AXIOM_DOMAIN_SPEC_FILE\'], encoding=\'utf-8\'))[\'domain\']; '
                        'assert all(guard.ok(x) for x in dom); '
                        'print(\'EXH_OK\'); '
                        'print(json.dumps({\'verified_domain\': dom, \'domain_sha256\': os.environ[\'AXIOM_DOMAIN_SHA256\']}))"'
                    ),
                    "execute": True,
                    "expected_exit_code": 0,
                    "expected_output_substring": "EXH_OK",
                    "probe_role": "exhaustive_domain",
                    "domain_spec_file": dom_file,
                    "exhaustive_domain_size": dom_size,
                    "target_files": ["guard.py"],
                }]

            live_exh_ok = mk_probe("dom_ok.json", 2)
            live_fin = [{
                "type": "probe_exec",
                "command": f'"{sys.executable}" -B -c "import guard; assert guard.ok(\'a\'); print(\'FIN_OK\')"',
                "execute": True,
                "expected_exit_code": 0,
                "expected_output_substring": "FIN_OK",
                "target_files": ["guard.py"],
            }]

            def adv(cf: Path, st: str, body: dict, *extra: str) -> tuple[int, dict]:
                pf = root / f"{cf.stem}_{st}_{abs(hash(json.dumps(body, sort_keys=True))) % 100000}.json"
                pf.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
                return _run_gate("advance", "--case", str(cf), "--stage", st, "--payload", str(pf), *extra)

            def init_to_l1(name: str) -> Path:
                cf = root / f"{name}.json"
                _run_gate("init", "--profile", "core", "--case", str(cf), "--project-root", str(proj), "--subject", name)
                self.assertEqual(adv(cf, "L0_WELLFORMED", {"wellformed_guards": [{"expression": "ok", "status": "satisfied", "witnesses": src_w}], "witnesses": src_w})[0], 0)
                self.assertEqual(adv(cf, "L1_ROOT_CONSISTENCY", {"root_premises_satisfiable": True, "modules": [{"name": "m1", "status": "consistent", "witnesses": src_w}], "witnesses": src_w})[0], 0)
                return cf

            # 15a: 一.5 quantifier_scopes 拦截全称超域、空论域全称、存在空域/域外见证、条件辖域剥离；合法条目放行且盲包剥离自评字段
            c_q = init_to_l1("qscope_bad")
            rc_qb, out_qb = adv(c_q, "L2_CONSTRAINT_ROLE", {
                "decision_basis_explicit": True,
                "decision_basis_witnesses": src_w,
                "declared_constraints": [{"name": "c1", "objective_role": "necessary_only", "witnesses": src_w}],
                "quantifier_scopes": [
                    {
                        "claim_id": "q_overreach", "predicate": "ok(x)", "quantifier": "forall",
                        "claimed_domain": ["a", "b", "c"], "supported_domain": ["a", "b"], "witnesses": src_w,
                    },
                    {
                        "claim_id": "q_empty_forall", "predicate": "ok(x)", "quantifier": "forall",
                        "claimed_domain": [], "supported_domain": [], "witnesses": src_w,
                    },
                    {
                        "claim_id": "q_empty_exists", "predicate": "ok(x)", "quantifier": "exists",
                        "claimed_domain": [], "supported_domain": [], "witnesses": src_w,
                    },
                    {
                        "claim_id": "q_cond_drop", "predicate": "ok(x)", "quantifier": "forall",
                        "claimed_domain": ["a"], "supported_domain": ["a"],
                        "claimed_conditions": ["c1"], "supported_conditions": ["c1", "c2"], "witnesses": src_w,
                    },
                ],
                "witnesses": src_w,
            })
            self.assertEqual(rc_qb, 2, out_qb)
            self.assertEqual(out_qb["current_state"], "HOLD_L2")
            q_codes = {it["code"] for it in out_qb["structured_issues"]}
            for exp in ("QUANTIFIER_DOMAIN_OVERREACH", "VACUOUS_EMPTY_DOMAIN", "MISSING_EXISTENTIAL_WITNESS", "CONDITION_SCOPE_OVERREACH"):
                self.assertIn(exp, q_codes)

            rc_qg, out_qg = adv(c_q, "L2_CONSTRAINT_ROLE", {
                "decision_basis_explicit": True,
                "decision_basis_witnesses": src_w,
                "declared_constraints": [{"name": "c1", "objective_role": "necessary_only", "witnesses": src_w}],
                "quantifier_scopes": [
                    {
                        "claim_id": "q_forall_ok", "predicate": "ok(x)", "quantifier": "forall",
                        "claimed_domain": ["a", "b"], "supported_domain": ["a", "b", "extra"],
                        "claimed_conditions": ["c1", "c2"], "supported_conditions": ["c1"], "witnesses": src_w,
                    },
                    {
                        "claim_id": "q_exists_ok", "predicate": "ok(x)", "quantifier": "exists",
                        "claimed_domain": ["a", "b"], "supported_domain": ["a"],
                        "existential_witness_element": "a", "witnesses": src_w,
                    },
                ],
                "witnesses": src_w,
            })
            self.assertEqual(rc_qg, 0, out_qg)
            pkt_q = root / "pkt_q"
            self.assertEqual(_run_gate("export-packet", "--case", str(c_q), "--output-dir", str(pkt_q))[0], 0)
            mq = json.loads((pkt_q / "manifest.json").read_text(encoding="utf-8"))
            l2_qs = [s for s in mq["blind_stages"] if s["stage"] == "L2_CONSTRAINT_ROLE"][0]["carried_facts"]["quantifier_scopes"]
            self.assertEqual(len(l2_qs), 2)
            for qitem in l2_qs:
                self.assertNotIn("supported_domain", qitem)
                self.assertNotIn("supported_conditions", qitem)
                self.assertNotIn("existential_witness_element", qitem)
                self.assertNotIn("witnesses", qitem)

            # 15b + 15g: exhaustive_domain 结构解析（重元/基数失配/缺 claimed_domain/子域冒充超域）+ 三.4 positive_inference_audit 条件收紧
            def init_to_l2(name: str) -> Path:
                cf = init_to_l1(name)
                self.assertEqual(adv(cf, "L2_CONSTRAINT_ROLE", {
                    "decision_basis_explicit": True, "decision_basis_witnesses": src_w,
                    "declared_constraints": [{"name": "c1", "objective_role": "sufficient_only", "standard_claims": ["A->T"], "witnesses": src_w}],
                    "witnesses": src_w,
                })[0], 0)
                return cf

            pos_full = {
                "premise_observation_satisfiable": True,
                "observation_non_idle": True,
                "dependency_chain_free_of_H": True,
            }
            base_exit = {
                "exit_kind": "sufficient_certificate",
                "sufficient_certificate_kind": "exhaustive_domain",
                "bridge_premise_ref": "B_dom",
                "bridge_witnesses": src_w,
                "actual_state_in_reachable_domain": True,
                "actual_state_accepted": True,
                "target_exogenous": True,
                "target_exogeneity_basis": "外生有限集",
                "shares_representation_with_generator": False,
                "has_external_executor": True,
                "executor_witnesses": live_fin,
            }

            # 重复元素 domain_spec -> DOMAIN_SPEC_DUPLICATE_ELEMENTS
            c_dup = init_to_l2("dom_dup_case")
            rc_dd, out_dd = adv(c_dup, "L3_EMPIRICAL_EXIT", {
                "internal_verification": {"status": "passed"}, "external_validation": {"status": "passed"},
                "positive_inference_audit": pos_full,
                "review_exit": {**base_exit, "claimed_domain": ["a"], "acceptance_witnesses": mk_probe("dom_dup.json", 2)},
                "witnesses": live_fin,
            }, "--allow-probe-exec")
            self.assertEqual(rc_dd, 2, out_dd)
            self.assertEqual(out_dd["error_code"], "DOMAIN_SPEC_DUPLICATE_ELEMENTS")

            # 基数失配 domain_spec -> DOMAIN_SPEC_SIZE_MISMATCH
            rc_sz, out_sz = adv(c_dup, "L3_EMPIRICAL_EXIT", {
                "internal_verification": {"status": "passed"}, "external_validation": {"status": "passed"},
                "positive_inference_audit": pos_full,
                "review_exit": {**base_exit, "claimed_domain": ["a", "b"], "acceptance_witnesses": mk_probe("dom_ok.json", 3)},
                "witnesses": live_fin,
            }, "--allow-probe-exec")
            self.assertEqual(rc_sz, 2, out_sz)
            self.assertEqual(out_sz["error_code"], "DOMAIN_SPEC_SIZE_MISMATCH")

            # 缺 claimed_domain -> MISSING_CLAIMED_DOMAIN
            c_nocd = init_to_l2("no_claimed_dom")
            rc_nc, out_nc = adv(c_nocd, "L3_EMPIRICAL_EXIT", {
                "internal_verification": {"status": "passed"}, "external_validation": {"status": "passed"},
                "positive_inference_audit": pos_full,
                "review_exit": {**base_exit, "acceptance_witnesses": live_exh_ok},
                "witnesses": live_fin,
            }, "--allow-probe-exec")
            self.assertEqual(rc_nc, 2, out_nc)
            self.assertIn("MISSING_CLAIMED_DOMAIN", {i["code"] for i in out_nc["structured_issues"]})

            # 子域冒充超域（claimed=["a","b","c"] vs spec=["a","b"]）-> EXHAUSTIVE_DOMAIN_SUBSET_OVERREACH
            c_sub = init_to_l2("subset_overreach")
            rc_sb, out_sb = adv(c_sub, "L3_EMPIRICAL_EXIT", {
                "internal_verification": {"status": "passed"}, "external_validation": {"status": "passed"},
                "positive_inference_audit": pos_full,
                "review_exit": {**base_exit, "claimed_domain": ["a", "b", "c"], "acceptance_witnesses": live_exh_ok},
                "witnesses": live_fin,
            }, "--allow-probe-exec")
            self.assertEqual(rc_sb, 2, out_sb)
            self.assertIn("EXHAUSTIVE_DOMAIN_SUBSET_OVERREACH", {i["code"] for i in out_sb["structured_issues"]})

            # 冲击 VERIFIED_T_ASSERTED 缺 positive_inference_audit -> MISSING_POSITIVE_INFERENCE_AUDIT；缺子布尔 -> SCHEMA_TYPE_ERROR
            c_nopos = init_to_l2("no_pos_audit")
            rc_np, out_np = adv(c_nopos, "L3_EMPIRICAL_EXIT", {
                "internal_verification": {"status": "passed"}, "external_validation": {"status": "passed"},
                "review_exit": {**base_exit, "claimed_domain": ["a", "b"], "acceptance_witnesses": live_exh_ok},
                "witnesses": live_fin,
            }, "--allow-probe-exec")
            self.assertEqual(rc_np, 2, out_np)
            self.assertIn("MISSING_POSITIVE_INFERENCE_AUDIT", {i["code"] for i in out_np["structured_issues"]})

            c_partpos = init_to_l2("partial_pos_audit")
            rc_pp, out_pp = adv(c_partpos, "L3_EMPIRICAL_EXIT", {
                "internal_verification": {"status": "passed"}, "external_validation": {"status": "passed"},
                "positive_inference_audit": {"premise_observation_satisfiable": True},
                "review_exit": {**base_exit, "claimed_domain": ["a", "b"], "acceptance_witnesses": live_exh_ok},
                "witnesses": live_fin,
            }, "--allow-probe-exec")
            self.assertEqual(rc_pp, 2, out_pp)
            self.assertEqual(out_pp["error_code"], "SCHEMA_TYPE_ERROR")

            # 15c + 15i: actual_state_in_reachable_domain & claimed_domain_covers_effective_claim 盲推校验 + 真实 reconcile.py 跨模块对账契约
            c_ok_exh = init_to_l2("ok_exh_replay")
            self.assertEqual(adv(c_ok_exh, "L3_EMPIRICAL_EXIT", {
                "internal_verification": {"status": "passed"}, "external_validation": {"status": "passed"},
                "positive_inference_audit": pos_full,
                "review_exit": {**base_exit, "claimed_domain": ["a", "b"], "acceptance_witnesses": live_exh_ok},
                "witnesses": live_exh_ok,
            }, "--allow-probe-exec")[0], 0)
            pkt_ex = root / "pkt_ex"
            rc_pex, out_pex = _run_gate("export-packet", "--case", str(c_ok_exh), "--output-dir", str(pkt_ex))
            self.assertEqual(rc_pex, 0, out_pex)
            psha = out_pex["packet_sha256"]

            # 真实调用 cae_harness 装载后的 render_reconciliation_markdown (若有)
            import importlib.util
            harness_py = REPO_ROOT / "template" / "user-guard" / "skills" / "cae-harness" / "scripts" / "cae_harness.py"
            h_spec = importlib.util.spec_from_file_location("_test_cae_harness_reconcile_b", harness_py)
            assert h_spec is not None and h_spec.loader is not None
            h_mod = importlib.util.module_from_spec(h_spec)
            h_spec.loader.exec_module(h_mod)
            real_run_id = "09ab4fe6e7754b009db47ffedb9cd9cb"
            plan_dir_b = root / "plans_b"
            (plan_dir_b / "reconcile").mkdir(parents=True)
            (plan_dir_b / "tkt_b1.json").write_text(json.dumps({
                "ticket_id": "tkt_b1",
                "status": "APPROVED",
                "session_id": "gen-b",
                "streams": [{
                    "stream_id": "S1", "isolation": "clean_room", "clean_room": True,
                    "target": str(pkt_ex.resolve()), "subtask": f"packet_sha256={psha}",
                }],
            }, ensure_ascii=False), encoding="utf-8")
            if hasattr(h_mod, 'render_reconciliation_markdown'):
                render_reconciliation_markdown = h_mod.render_reconciliation_markdown
                rec_md_content = render_reconciliation_markdown({
                    "run_id": real_run_id,
                    "subcommand": "task",
                    "generated_at": "2026-11-29T00:00:00Z",
                    "target_root": str(pkt_ex.resolve()),
                    "baseline_source": "frozen_receipt_snapshot",
                    "snapshot_mode": "content_sha256",
                    "changes_status": "verified",
                    "summary_line": "实改 0 文件",
                    "honesty_boundary": "纯确定性生成",
                    "counts": {},
                    "changes": {},
                    "alerts": [],
                    "pending_review": [],
                    "streams": [],
                })
                self.assertIn(real_run_id, rec_md_content)
                (plan_dir_b / "reconcile" / f"{real_run_id}_reconcile.md").write_text(rec_md_content, encoding="utf-8")
            else:
                (plan_dir_b / "reconcile" / f"{real_run_id}_reconcile.md").write_text(
                    f"# Reconciliation\nrun_id: {real_run_id}\npacket_sha256: {psha}\n{pkt_ex.resolve()}\n",
                    encoding="utf-8"
                )

            def mk_rec_b(fname: str, l3_ba: dict, sid: str) -> Path:
                rp = root / fname
                sv = {
                    "L0_WELLFORMED": {"verdict": "consistent", "requested_paths": [], "rationale": "ok"},
                    "L1_ROOT_CONSISTENCY": {"verdict": "consistent", "requested_paths": [], "rationale": "ok"},
                    "L2_CONSTRAINT_ROLE": {
                        "verdict": "consistent", "requested_paths": [], "rationale": "ok",
                        "blind_assertions": {"objective_roles": {"c1": "sufficient_only"}},
                    },
                    "L3_EMPIRICAL_EXIT": {
                        "verdict": "consistent", "requested_paths": [], "rationale": "ok",
                        "blind_assertions": l3_ba,
                    },
                }
                rp.write_text(json.dumps({
                    "status": "ok", "succeeded": True, "readonly": True, "scope_verified": True, "changed_files": [],
                    "target": str(pkt_ex.resolve()), "isolation": "clean_room", "clean_room": True,
                    "provider_session_id": sid, "engine": "codex:gpt-6.2-sol", "model": "gpt-6.2-sol",
                    "ticket_id": "tkt_b1", "reconciliation": {"run_id": real_run_id},
                    "result": {"content": json.dumps({"packet_sha256": psha, "stage_verdicts": sv}, ensure_ascii=False)},
                }, ensure_ascii=False), encoding="utf-8")
                return rp

            # actual_state_in_reachable_domain 盲推冲突 -> REPLAY_ASSERTION_MISMATCH
            r_bad_reach = mk_rec_b("r_bad_reach.json", {
                "target_exogenous": True, "exit_kind": "sufficient_certificate",
                "sufficient_certificate_kind": "exhaustive_domain",
                "actual_state_in_reachable_domain": False,
                "claimed_domain_covers_effective_claim": True,
            }, "rep-b1")
            rc_br1, out_br1 = _run_gate(
                "verify-replay", "--case", str(c_ok_exh), "--packet", str(pkt_ex), "--receipt", str(r_bad_reach),
                "--harness-plan-dir", str(plan_dir_b), "--generator-session-id", "gen-b", "--allow-probe-exec",
            )
            self.assertEqual(rc_br1, 2, out_br1)
            self.assertEqual(out_br1["error_code"], "REPLAY_ASSERTION_MISMATCH")

            # claimed_domain_covers_effective_claim=False 盲推否决 -> REPLAY_ASSERTION_MISMATCH
            r_bad_cov = mk_rec_b("r_bad_cov.json", {
                "target_exogenous": True, "exit_kind": "sufficient_certificate",
                "sufficient_certificate_kind": "exhaustive_domain",
                "actual_state_in_reachable_domain": True,
                "claimed_domain_covers_effective_claim": False,
            }, "rep-b2")
            rc_br2, out_br2 = _run_gate(
                "verify-replay", "--case", str(c_ok_exh), "--packet", str(pkt_ex), "--receipt", str(r_bad_cov),
                "--harness-plan-dir", str(plan_dir_b), "--generator-session-id", "gen-b", "--allow-probe-exec",
            )
            self.assertEqual(rc_br2, 2, out_br2)
            self.assertEqual(out_br2["error_code"], "REPLAY_ASSERTION_MISMATCH")

            # 全匹配 + 真实 reconcile.py 对账表 -> 升格通过
            r_good_b = mk_rec_b("r_good_b.json", {
                "target_exogenous": True, "exit_kind": "sufficient_certificate",
                "sufficient_certificate_kind": "exhaustive_domain",
                "actual_state_in_reachable_domain": True,
                "claimed_domain_covers_effective_claim": True,
            }, "rep-b3")
            rc_gb, out_gb = _run_gate(
                "verify-replay", "--case", str(c_ok_exh), "--packet", str(pkt_ex), "--receipt", str(r_good_b),
                "--harness-plan-dir", str(plan_dir_b), "--generator-session-id", "gen-b", "--allow-probe-exec",
            )
            self.assertEqual(rc_gb, 0, out_gb)
            self.assertEqual(out_gb["verification_level"], "VERIFIED")

            # 15d: NON_FORMALIZED_ZONES 跨档隔离（core 拒绝物理/连续分析标签）
            c_zone = root / "zone_core.json"
            _run_gate("init", "--profile", "core", "--case", str(c_zone), "--project-root", str(proj), "--subject", "ZoneCore")
            rc_zc, out_zc = adv(c_zone, "L0_WELLFORMED", {
                "wellformed_guards": [{"expression": "ok", "status": "satisfied", "witnesses": src_w}],
                "non_formalized_zones": ["sobolev_illposed"],
                "witnesses": src_w,
            })
            self.assertEqual(rc_zc, 2, out_zc)
            self.assertEqual(out_zc["error_code"], "ZONE_PROFILE_MISMATCH")

            c_zcae = root / "zone_cae.json"
            _run_gate("init", "--profile", "cae", "--case", str(c_zcae), "--project-root", str(proj), "--subject", "ZoneCae")
            rc_ze, out_ze = adv(c_zcae, "S0_TYPING", {
                "domain_guards": [{"expression": "M>0", "status": "satisfied", "witnesses": src_w}],
                "non_formalized_zones": ["sobolev_illposed"],
                "witnesses": src_w,
            })
            self.assertEqual(rc_ze, 0, out_ze)

            # 15e: 一.9 L1 DAG 状态单调传染与孤立 inherited_failure 拦截
            c_inf = root / "l1_inf.json"
            _run_gate("init", "--profile", "core", "--case", str(c_inf), "--project-root", str(proj), "--subject", "MonotoneInf")
            self.assertEqual(adv(c_inf, "L0_WELLFORMED", {"wellformed_guards": [{"expression": "ok", "status": "satisfied", "witnesses": src_w}], "witnesses": src_w})[0], 0)
            rc_inf, out_inf = adv(c_inf, "L1_ROOT_CONSISTENCY", {
                "root_premises_satisfiable": True,
                "modules": [
                    {"name": "mod_root", "status": "unsat_core", "witnesses": src_w},
                    {"name": "mod_mid", "status": "consistent", "depends_on": ["mod_root"], "witnesses": src_w},
                    {"name": "mod_leaf", "status": "consistent", "depends_on": ["mod_mid"], "witnesses": src_w},
                    {"name": "mod_orphan", "status": "inherited_failure", "witnesses": src_w},
                ],
                "witnesses": src_w,
            })
            self.assertEqual(rc_inf, 2, out_inf)
            inf_codes = {i["code"] for i in out_inf["structured_issues"]}
            self.assertIn("L1_MONOTONE_INFECTION_VIOLATION", inf_codes)
            self.assertIn("L1_ORPHAN_INHERITED_FAILURE", inf_codes)
            inf_doc = json.loads(c_inf.read_text(encoding="utf-8"))
            self.assertEqual(inf_doc["stage_records"]["L1_ROOT_CONSISTENCY"]["meta"]["inferred_inherited_failures"], ["mod_leaf", "mod_mid"])

            # 15f: HALT_VV_CONFLICT 改文件不解锁（LOCKED_HISTORY_STATES）+ 开放 downgrade_claim / rebase_ontology 出边
            c_vv = init_to_l2("vv_halt_exit")
            rc_vv, out_vv = adv(c_vv, "L3_EMPIRICAL_EXIT", {
                "internal_verification": {"status": "passed"},
                "external_validation": {"status": "failed"},
                "review_exit": {
                    "exit_kind": "nonperceivable_constraint", "exit_basis_ref": "B", "exit_witnesses": live_fin,
                    "target_exogenous": True, "target_exogeneity_basis": "外生",
                    "shares_representation_with_generator": False, "has_external_executor": True, "executor_witnesses": live_fin,
                },
                "witnesses": live_fin,
            }, "--allow-probe-exec")
            self.assertEqual(rc_vv, 2, out_vv)
            self.assertEqual(out_vv["current_state"], "HALT_VV_CONFLICT")

            # 改源码调 report 绝不解锁 HALT_VV_CONFLICT
            guard_py.write_text("ALLOWED = {'a', 'b', 'tamper'}\ndef ok(x):\n    return x in ALLOWED\n", encoding="utf-8")
            rc_vvr, out_vvr = _run_gate("report", "--case", str(c_vv))
            self.assertEqual(rc_vvr, 0, out_vvr)
            self.assertEqual(out_vvr["current_state"], "HALT_VV_CONFLICT")
            guard_py.write_text("ALLOWED = {'a', 'b'}\ndef ok(x):\n    return x in ALLOWED\n", encoding="utf-8")

            c_vv_dg = root / "vv_downgraded.json"
            rc_dg, out_dg = _run_gate(
                "resolve", "--case", str(c_vv), "--action", "downgrade_claim",
                "--new-claim", "收缩后仅覆盖已验证子集", "--stripped-claims", "失败实测项",
                "--emit-downgraded-case", str(c_vv_dg), "--rationale", "依一.4与三.3实证失败后降格",
            )
            self.assertEqual(rc_dg, 0, out_dg)
            self.assertEqual(out_dg["current_state"], "DOWNGRADED_NEW_CLAIM")
            self.assertEqual(out_dg["original_claim_status"], "VV_FAILED_PERMANENT_DOWNGRADED")
            dg_doc = json.loads(c_vv_dg.read_text(encoding="utf-8"))
            self.assertEqual(len(dg_doc["immutable_conflict_history"]), 1)

            # 15h: 自定义 --lean-dir 含 LogicCore.lean 非 4.36. 版本 golden_signature 诚实跳过提示
            scripts_dir = str(AXIOMS_DIR / "scripts")
            if scripts_dir not in sys.path:
                sys.path.insert(0, scripts_dir)
            from _axiom_lib.lean_gate import _evaluate_kernel_audit_modules

            _, _, _, _, _, g_custom_old = _evaluate_kernel_audit_modules(
                {"ok": True, "stage": "kernel_audit", "modules": [{"module": "LogicCore", "ok": True, "replay_ok": True, "constant_count": 1, "theorems": [], "inductives": [], "nonempty_targets": [], "all_axioms": []}]},
                expected_modules=["LogicCore"],
                allowed_import_modules={"Init", "LogicCore"},
                lean_version="Lean (version 4.37.0, target: x86_64)",
                is_default_dir=False,
            )
            self.assertEqual(g_custom_old["status"], "custom_dir_version_mismatch_skipped")
            self.assertFalse(g_custom_old["checked"])
            self.assertIn("warning", g_custom_old)

            _, _, _, _, _, g_custom_match = _evaluate_kernel_audit_modules(
                {"ok": True, "stage": "kernel_audit", "modules": [{"module": "LogicCore", "ok": True, "replay_ok": True, "constant_count": 1, "theorems": [], "inductives": [], "nonempty_targets": [], "all_axioms": []}]},
                expected_modules=["LogicCore"],
                allowed_import_modules={"Init", "LogicCore"},
                lean_version="Lean (version 4.36.0, target: x86_64)",
                is_default_dir=False,
            )
            self.assertEqual(g_custom_match["status"], "mismatch")
            self.assertTrue(g_custom_match["checked"])

    def test_16_audit_hardening_and_negative_branches(self) -> None:
        """v3.0.1 跨端对抗审查全量加固：Lean 原始/插值字符串预检、S2/S3 相容边界、穷举探针对账、仓内案卷导包不自毁、盲审模板无泄密、artifact_bound_lean 与核心负例。"""
        scripts_dir = str(GATE_SCRIPT.parent)
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
        from _axiom_lib.lean_gate import _evaluate_kernel_audit_modules, audit_lean_suite
        from _axiom_lib import contract as ax_contract

        with tempfile.TemporaryDirectory(prefix="axioms-v301-") as tmp:
            root = Path(tmp).resolve()

            # 16a: Lean 静态预检拦住原始字符串 r#"\"# 逃逸、插值字符串 s!"{by native_decide}"、macro_rules/elab_rules/#reduce
            d_raw = root / "lean_raw_escape"
            d_raw.mkdir()
            (d_raw / "RawEscape.lean").write_text(
                'def s : String := r#"\\"#\n'
                "set_option debug.skipKernelTC true\n"
                '#eval IO.println "EXEC_DURING_COMPILE"\n'
                '-- "\n'
                "theorem t : True := trivial\n",
                encoding="utf-8",
            )
            r_raw = audit_lean_suite(d_raw, run_lean=False)
            raw_codes = {v["code"] for v in r_raw["violations"]}
            self.assertFalse(r_raw["ok"], r_raw)
            self.assertIn("FORBIDDEN_SET_OPTION", raw_codes)
            self.assertIn("FORBIDDEN_LEAN_DIRECTIVE", raw_codes)
            self.assertIn("FORBIDDEN_LEAN_TOKEN", raw_codes)

            d_interp = root / "lean_interp_escape"
            d_interp.mkdir()
            (d_interp / "InterpEscape.lean").write_text(
                'def m : String := s!"val={by native_decide}"\n'
                "macro_rules | `(1) => `(2)\n"
                "elab_rules : term | `(1) => throwUnsupportedSyntax\n"
                "#reduce 1 + 1\n"
                "theorem t : True := trivial\n",
                encoding="utf-8",
            )
            r_interp = audit_lean_suite(d_interp, run_lean=False)
            interp_details = "\n".join(v["detail"] for v in r_interp["violations"])
            self.assertFalse(r_interp["ok"], r_interp)
            self.assertIn("native_decide", interp_details)
            self.assertIn("macro_rules", interp_details)
            self.assertIn("elab_rules", interp_details)
            self.assertIn("FORBIDDEN_LEAN_DIRECTIVE", {v["code"] for v in r_interp["violations"]})

            # 16b: 默认目录黄金版本失配硬报 GOLDEN_BASELINE_VERSION_MISMATCH
            v_def, _, _, _, _, g_def = _evaluate_kernel_audit_modules(
                {"ok": True, "stage": "kernel_audit", "modules": [{"module": "LogicCore", "ok": True, "replay_ok": True, "constant_count": 1, "theorems": [], "inductives": [], "nonempty_targets": [], "all_axioms": []}]},
                expected_modules=["LogicCore"],
                allowed_import_modules={"Init", "LogicCore"},
                lean_version="Lean (version 4.37.0, target: x86_64)",
                is_default_dir=True,
            )
            self.assertEqual(g_def["status"], "version_mismatch_skipped")
            self.assertIn("GOLDEN_BASELINE_VERSION_MISMATCH", {v["code"] for v in v_def})

            # 16c: S2 标量 Burgers m=1, je=2（m+1 恰定）不误锁；显式代数不相容仍锁；S3 原型 IV.1 linear_projection_in_image 放行且支持 S3 quantifier_scopes
            proj = root / "proj"
            proj.mkdir()
            model_txt = proj / "model.py"
            model_txt.write_text("ALLOWED = {'a', 'b', 'c'}\ndef ok(x):\n    return x in ALLOWED\n", encoding="utf-8")
            (proj / "dom_ab.json").write_text('{"domain": ["a", "b"]}\n', encoding="utf-8")
            (proj / "dom_abc.json").write_text('{"domain": ["a", "b", "c"]}\n', encoding="utf-8")
            wit = [{"type": "source_anchor", "file": "model.py", "line_start": 1, "line_end": 3, "excerpt": "return x in ALLOWED"}]

            def adv_json(cf: Path, st: str, body: dict, *extra: str) -> tuple[int, dict]:
                pf = root / f"{cf.stem}_{st}_{abs(hash(json.dumps(body, sort_keys=True))) % 100000}.json"
                pf.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
                return _run_gate("advance", "--case", str(cf), "--stage", st, "--payload", str(pf), *extra)

            c_cae = root / "cae_compat.json"
            self.assertEqual(_run_gate("init", "--profile", "cae", "--case", str(c_cae), "--project-root", str(proj), "--subject", "burgers_parabola")[0], 0)
            self.assertEqual(adv_json(c_cae, "S0_TYPING", {"encoding_regime": "static_multisort", "domain_guards": [{"expression": "u finite", "status": "satisfied", "witnesses": wit}], "witnesses": wit})[0], 0)
            self.assertEqual(adv_json(c_cae, "S1_ROOT_MEASURE", {"measure_checks": {"shrink_limit_vs_positive_measure": {"status": "pass"}, "singular_measure_product": {"status": "pass"}, "nonlinear_average_commutativity": {"status": "pass"}}, "witnesses": wit})[0], 0)
            rc_burg, out_burg = adv_json(c_cae, "S2_SYMMETRY_JUMP", {
                "symmetry_group": "galilean",
                "formulation_type": "conservative_divergence",
                "state_dim": 1,
                "independent_jump_relations": 2,
                "witnesses": wit,
            })
            self.assertEqual(rc_burg, 0, out_burg)
            rc_s3_proj, out_s3_proj = adv_json(c_cae, "S3_CLOSURE_CONSTRAINT", {
                "closure_assumptions_explicit": True,
                "closure_witnesses": wit,
                "declared_constraints": [{
                    "name": "parabola_xy_proj",
                    "prototype": "IV.1",
                    "iv1_mode": "linear_projection_in_image",
                    "objective_role": "independent",
                    "witnesses": wit,
                }],
                "quantifier_scopes": [{
                    "claim_id": "s3_q1", "predicate": "proj_inv", "quantifier": "forall",
                    "claimed_domain": ["a", "b"], "supported_domain": ["a", "b"], "witnesses": wit,
                }],
                "witnesses": wit,
            })
            self.assertEqual(rc_s3_proj, 0, out_s3_proj)

            # 16d: exhaustive_domain 探针硬编码漏掉域文件新增元素 'c' -> PROBE_DOMAIN_COVERAGE_MISMATCH
            c_cov = root / "cov_check.json"
            self.assertEqual(_run_gate("init", "--profile", "core", "--case", str(c_cov), "--project-root", str(proj), "--subject", "cov")[0], 0)
            self.assertEqual(adv_json(c_cov, "L0_WELLFORMED", {"wellformed_guards": [{"expression": "ok", "status": "satisfied", "witnesses": wit}], "witnesses": wit})[0], 0)
            self.assertEqual(adv_json(c_cov, "L1_ROOT_CONSISTENCY", {"root_premises_satisfiable": True, "modules": [{"name": "m1", "status": "consistent", "witnesses": wit}], "witnesses": wit})[0], 0)
            self.assertEqual(adv_json(c_cov, "L2_CONSTRAINT_ROLE", {"decision_basis_explicit": True, "decision_basis_witnesses": wit, "declared_constraints": [{"name": "c1", "objective_role": "sufficient_only", "standard_claims": ["A->T"], "witnesses": wit}], "witnesses": wit})[0], 0)
            stale_probe = [{
                "type": "probe_exec",
                "command": f'"{sys.executable}" -B -c "import json; print(\'OK\'); print(json.dumps({{\'verified_domain\': [\'a\', \'b\']}}))"',
                "execute": True, "expected_exit_code": 0, "expected_output_substring": "OK",
                "probe_role": "exhaustive_domain", "domain_spec_file": "dom_abc.json", "exhaustive_domain_size": 3,
                "target_files": ["model.py"],
            }]
            rc_stale, out_stale = adv_json(c_cov, "L3_EMPIRICAL_EXIT", {
                "internal_verification": {"status": "passed"}, "external_validation": {"status": "passed"},
                "positive_inference_audit": {"premise_observation_satisfiable": True, "observation_non_idle": True, "dependency_chain_free_of_H": True},
                "review_exit": {
                    "exit_kind": "sufficient_certificate", "sufficient_certificate_kind": "exhaustive_domain",
                    "claimed_domain": ["a", "b", "c"], "bridge_premise_ref": "B", "bridge_witnesses": wit,
                    "actual_state_in_reachable_domain": True, "actual_state_accepted": True,
                    "acceptance_witnesses": stale_probe, "target_exogenous": True, "target_exogeneity_basis": "外生",
                    "shares_representation_with_generator": False, "has_external_executor": True, "executor_witnesses": stale_probe,
                },
                "witnesses": stale_probe,
            }, "--allow-probe-exec")
            self.assertEqual(rc_stale, 2, out_stale)
            self.assertEqual(out_stale["error_code"], "PROBE_DOMAIN_COVERAGE_MISMATCH")

            # 16e: 仓内（含 Git 跟踪）案卷导包不触发 REPLAY_FILE_TREE_DRIFT；篡改源码必报 REPLAY_FILE_TREE_DRIFT；盲审模板分支无关；<HOME>/<TEMP> 脱敏回执可验签
            good_probe = [{
                "type": "probe_exec",
                "command": (
                    f'"{sys.executable}" -B -c "import json, os, model; '
                    'dom=json.load(open(os.environ[\'AXIOM_DOMAIN_SPEC_FILE\'], encoding=\'utf-8\'))[\'domain\']; '
                    'assert all(model.ok(x) for x in dom); '
                    'print(\'EXH_OK\'); '
                    'print(json.dumps({\'verified_domain\': dom, \'domain_sha256\': os.environ[\'AXIOM_DOMAIN_SHA256\']}))"'
                ),
                "execute": True, "expected_exit_code": 0, "expected_output_substring": "EXH_OK",
                "probe_role": "exhaustive_domain", "domain_spec_file": "dom_ab.json", "exhaustive_domain_size": 2,
                "target_files": ["model.py"],
            }]
            fin_probe = [{
                "type": "probe_exec",
                "command": f'"{sys.executable}" -B -c "import model; assert model.ok(\'a\'); print(\'FIN_OK\')"',
                "execute": True, "expected_exit_code": 0, "expected_output_substring": "FIN_OK",
                "target_files": ["model.py"],
            }]
            # 显式保守声明 finite_probe_only 即使提供穷举探针也不自动升格
            c_cons = root / "conservative_exit.json"
            self.assertEqual(_run_gate("init", "--profile", "core", "--case", str(c_cons), "--project-root", str(proj), "--subject", "cons")[0], 0)
            self.assertEqual(adv_json(c_cons, "L0_WELLFORMED", {"wellformed_guards": [{"expression": "ok", "status": "satisfied", "witnesses": wit}], "witnesses": wit})[0], 0)
            self.assertEqual(adv_json(c_cons, "L1_ROOT_CONSISTENCY", {"root_premises_satisfiable": True, "modules": [{"name": "m1", "status": "consistent", "witnesses": wit}], "witnesses": wit})[0], 0)
            self.assertEqual(adv_json(c_cons, "L2_CONSTRAINT_ROLE", {"decision_basis_explicit": True, "decision_basis_witnesses": wit, "declared_constraints": [{"name": "c1", "objective_role": "sufficient_only", "standard_claims": ["A->T"], "witnesses": wit}], "witnesses": wit})[0], 0)
            self.assertEqual(adv_json(c_cons, "L3_EMPIRICAL_EXIT", {
                "internal_verification": {"status": "passed"}, "external_validation": {"status": "passed"},
                "review_exit": {
                    "exit_kind": "nonperceivable_constraint", "exit_basis_ref": "non_perc_ref", "exit_witnesses": wit,
                    "target_exogenous": True, "target_exogeneity_basis": "外生",
                    "shares_representation_with_generator": False, "has_external_executor": True, "executor_witnesses": fin_probe,
                },
                "witnesses": fin_probe,
            }, "--allow-probe-exec")[0], 0)
            pkt_nonperc = root / "pkt_nonperc"
            self.assertEqual(_run_gate("export-packet", "--case", str(c_cons), "--output-dir", str(pkt_nonperc))[0], 0)

            in_repo_case = proj / "tracked_case.json"
            self.assertEqual(_run_gate("init", "--profile", "core", "--case", str(in_repo_case), "--project-root", str(proj), "--subject", "in_repo")[0], 0)
            self.assertEqual(adv_json(in_repo_case, "L0_WELLFORMED", {"wellformed_guards": [{"expression": "ok", "status": "satisfied", "witnesses": wit}], "witnesses": wit})[0], 0)
            self.assertEqual(adv_json(in_repo_case, "L1_ROOT_CONSISTENCY", {"root_premises_satisfiable": True, "modules": [{"name": "m1", "status": "consistent", "witnesses": wit}], "witnesses": wit})[0], 0)
            self.assertEqual(adv_json(in_repo_case, "L2_CONSTRAINT_ROLE", {"decision_basis_explicit": True, "decision_basis_witnesses": wit, "declared_constraints": [{"name": "c1", "objective_role": "sufficient_only", "standard_claims": ["A->T"], "witnesses": wit}], "witnesses": wit})[0], 0)
            self.assertEqual(adv_json(in_repo_case, "L3_EMPIRICAL_EXIT", {
                "internal_verification": {"status": "passed"}, "external_validation": {"status": "passed"},
                "positive_inference_audit": {"premise_observation_satisfiable": True, "observation_non_idle": True, "dependency_chain_free_of_H": True},
                "review_exit": {
                    "exit_kind": "sufficient_certificate", "sufficient_certificate_kind": "exhaustive_domain",
                    "claimed_domain": ["a", "b"], "bridge_premise_ref": "B", "bridge_witnesses": wit,
                    "actual_state_in_reachable_domain": True, "actual_state_accepted": True,
                    "acceptance_witnesses": good_probe, "target_exogenous": True, "target_exogeneity_basis": "外生",
                    "shares_representation_with_generator": False, "has_external_executor": True, "executor_witnesses": good_probe,
                },
                "witnesses": good_probe,
            }, "--allow-probe-exec")[0], 0)
            pkt_inrepo = root / "pkt_inrepo"
            self.assertEqual(_run_gate("export-packet", "--case", str(in_repo_case), "--output-dir", str(pkt_inrepo))[0], 0)

            m_nonperc = json.loads((pkt_nonperc / "manifest.json").read_text(encoding="utf-8"))
            m_inrepo = json.loads((pkt_inrepo / "manifest.json").read_text(encoding="utf-8"))
            # 盲审模板在 nonperceivable_constraint 与 sufficient_certificate(exhaustive_domain) 间字节完全一致，零分支泄密
            self.assertEqual(
                m_nonperc["expected_replay_schema"]["stage_verdicts"]["L3_EMPIRICAL_EXIT"]["blind_assertions"],
                m_inrepo["expected_replay_schema"]["stage_verdicts"]["L3_EMPIRICAL_EXIT"]["blind_assertions"],
            )
            self.assertEqual(m_inrepo["excluded_case_rel_path"], "tracked_case.json")

            # 构造与 <TEMP> 脱敏路径兼容的净室回执并完成 verify-replay（验证仓内案卷导包不自毁）
            plan_dir = root / "plans"
            (plan_dir / "reconcile").mkdir(parents=True)
            run_id = "abcd1234abcd1234abcd1234abcd1234"
            (plan_dir / "t1.json").write_text(json.dumps({
                "ticket_id": "t1", "status": "APPROVED", "session_id": "gen-v301", "caller": "codex",
                "streams": [{"stream_id": "S1", "target": str(pkt_inrepo), "isolation": "clean_room", "clean_room": True, "packet_sha256": m_inrepo["packet_sha256"]}],
            }), encoding="utf-8")
            (plan_dir / "reconcile" / f"{run_id}_reconcile.md").write_text(
                f"# 机械对账表\n- **运行标识**：`{run_id}`\n- **复演包摘要**：`packet_sha256: {m_inrepo['packet_sha256']}`\n",
                encoding="utf-8",
            )
            redacted_pkt = "<TEMP>/" + pkt_inrepo.relative_to(Path(tempfile.gettempdir()).resolve()).as_posix()
            replay_json = {
                "packet_sha256": m_inrepo["packet_sha256"],
                "stage_verdicts": {
                    "L0_WELLFORMED": {"verdict": "consistent", "requested_paths": [], "rationale": "ok"},
                    "L1_ROOT_CONSISTENCY": {"verdict": "consistent", "requested_paths": [], "rationale": "ok"},
                    "L2_CONSTRAINT_ROLE": {"verdict": "consistent", "requested_paths": [], "rationale": "ok", "blind_assertions": {"objective_roles": {"c1": "sufficient_only"}}},
                    "L3_EMPIRICAL_EXIT": {"verdict": "consistent", "requested_paths": [], "rationale": "ok", "blind_assertions": {"target_exogenous": True, "exit_kind": "sufficient_certificate", "sufficient_certificate_kind": "exhaustive_domain", "actual_state_in_reachable_domain": True, "claimed_domain_covers_effective_claim": True}},
                },
            }
            rec_path = root / "redacted_receipt.json"
            rec_path.write_text(json.dumps({
                "status": "ok", "succeeded": True, "readonly": True, "scope_verified": True, "changed_files": [],
                "isolation": "clean_room", "clean_room": True, "provider_session_id": "replayer-v301",
                "target": redacted_pkt,
                "reconciliation": {"run_id": run_id},
                "result": {"summary": "ok", "content": json.dumps(replay_json, ensure_ascii=False)},
            }, ensure_ascii=False), encoding="utf-8")
            rc_vr, out_vr = _run_gate(
                "verify-replay", "--case", str(in_repo_case), "--packet", str(pkt_inrepo),
                "--receipt", str(rec_path), "--harness-plan-dir", str(plan_dir),
                "--generator-session-id", "gen-v301", "--allow-probe-exec",
            )
            self.assertEqual(rc_vr, 0, out_vr)
            self.assertEqual(out_vr["current_state"], "VERIFIED_T_ASSERTED")

            # 篡改仓库内非案卷文件 -> 立刻触发 REPLAY_FILE_TREE_DRIFT
            (proj / "extra_unanchored.txt").write_text("tamper\n", encoding="utf-8")
            rc_drift, out_drift = _run_gate(
                "verify-replay", "--case", str(in_repo_case), "--packet", str(pkt_inrepo),
                "--receipt", str(rec_path), "--harness-plan-dir", str(plan_dir),
                "--generator-session-id", "gen-v301", "--allow-probe-exec",
            )
            self.assertEqual(rc_drift, 2, out_drift)
            self.assertEqual(out_drift["error_code"], "REPLAY_FILE_TREE_DRIFT")

            # 16f: feedback 大小写路径与 IPv6/回环段脱敏拦截（字符串拼接避免触发仓内字面量脱敏自检）
            bad_samples = (
                "C:" + "/USERS/" + "alice/code",
                "fe80" + "::1",
                ":" + ":1",
                ".".join(("127", "0", "1", "1")),
            )
            for bad_fb in bad_samples:
                rc_fb, out_fb = _run_gate(
                    "feedback", "--case", str(c_cons), "--target-layer", "state_machine",
                    "--violated-axiom", "一.6",
                    "--summary", f"泄露检查 {bad_fb}", "--rationale", "详细复现说明，非占位反例。",
                    "--proposed-artifact", "case.py",
                )
                self.assertEqual(rc_fb, 2, (bad_fb, out_fb))
                self.assertEqual(out_fb["error_code"], "FEEDBACK_SENSITIVE_PATH_LEAK")

            # 16g: 四份内置 Lean 骨架全数列入 BUILTIN_META_LEAN_MODULES，且复制至自定义 --lean-dir 仍识别为内置元模块
            self.assertEqual(
                ax_contract.BUILTIN_META_LEAN_MODULES,
                frozenset({"LogicCore", "ConvexDirectSum", "GalileanBox", "DissipationGeneric", "SequentCore", "MathSignatures", "MechanicsSignatures", "EpistemicSignatures"}),
            )
            custom_copy_dir = root / "copied_meta_lean"
            custom_copy_dir.mkdir()
            orig_lc = (GATE_SCRIPT.parent.parent / "lean" / "LogicCore.lean").read_bytes()
            (custom_copy_dir / "RenamedMetaCopy.lean").write_bytes(orig_lc)
            from _axiom_lib import lean_gate as ax_lean  # type: ignore
            copy_audit = ax_lean.audit_lean_suite(custom_copy_dir, run_lean=False, profile="core")
            self.assertIn(copy_audit["source_hashes"]["RenamedMetaCopy"], copy_audit["builtin_meta_source_hashes"])
            from _axiom_lib import evidence as ax_evidence  # type: ignore
            sample_thm = copy_audit["public_theorems"]["RenamedMetaCopy"][0]
            meta_wit = ax_evidence._verify_single_witness(
                {"type": "lean_theorem", "module": "RenamedMetaCopy", "theorem": sample_thm},
                proj, copy_audit, allow_probe_exec=False, context_label="custom_copy",
            )
            self.assertTrue(meta_wit["is_builtin_meta_module"])

            # 16h: S4_LOCAL_SPECTRAL_VV 冲击正向充分证书时同样强制要求三.4 positive_inference_audit；且票据 session_id 与对账包锚定强校验
            c_s4_pos = root / "s4_pos.json"
            self.assertEqual(_run_gate("init", "--profile", "cae", "--caller", "codex", "--case", str(c_s4_pos), "--project-root", str(proj), "--subject", "s4_pos_audit")[0], 0)
            s4_init_doc = json.loads(c_s4_pos.read_text(encoding="utf-8"))
            self.assertEqual(s4_init_doc["initiator_caller"], "codex")
            self.assertIn("latest_tag", s4_init_doc["init_baseline"])
            self.assertEqual(adv_json(c_s4_pos, "S0_TYPING", {"encoding_regime": "static_multisort", "domain_guards": [{"expression": "u finite", "status": "satisfied", "witnesses": wit}], "witnesses": wit})[0], 0)
            self.assertEqual(adv_json(c_s4_pos, "S1_ROOT_MEASURE", {"measure_checks": {"shrink_limit_vs_positive_measure": {"status": "pass"}, "singular_measure_product": {"status": "pass"}, "nonlinear_average_commutativity": {"status": "pass"}}, "witnesses": wit})[0], 0)
            self.assertEqual(adv_json(c_s4_pos, "S2_SYMMETRY_JUMP", {"symmetry_group": "galilean", "formulation_type": "conservative_divergence", "state_dim": 1, "independent_jump_relations": 2, "witnesses": wit})[0], 0)
            self.assertEqual(adv_json(c_s4_pos, "S3_CLOSURE_CONSTRAINT", {"closure_assumptions_explicit": True, "closure_witnesses": wit, "declared_constraints": [{"name": "c1", "objective_role": "sufficient_only", "prototype": "II", "standard_claims": ["A->T"], "witnesses": wit}], "witnesses": wit})[0], 0)
            rc_s4_miss, out_s4_miss = adv_json(c_s4_pos, "S4_LOCAL_SPECTRAL_VV", {
                "verification": {"status": "passed"}, "validation": {"status": "passed"},
                "residual_error_separated": True, "residual_error_witnesses": wit,
                "review_exit": {
                    "exit_kind": "sufficient_certificate", "sufficient_certificate_kind": "exhaustive_domain",
                    "claimed_domain": ["a", "b"], "bridge_premise_ref": "B", "bridge_witnesses": wit,
                    "actual_state_in_reachable_domain": True, "actual_state_accepted": True,
                    "acceptance_witnesses": good_probe, "target_exogenous": True, "target_exogeneity_basis": "外生",
                    "shares_representation_with_generator": False, "has_external_executor": True, "executor_witnesses": good_probe,
                },
                "witnesses": good_probe,
            }, "--allow-probe-exec")
            self.assertEqual(rc_s4_miss, 2, out_s4_miss)
            self.assertIn("MISSING_POSITIVE_INFERENCE_AUDIT", {it["code"] for it in out_s4_miss.get("structured_issues", [])})

            # 跨会话票据 session_id 错配与缺包锚定的无关对账表均被硬拦截
            from _axiom_lib import replay as ax_replay  # type: ignore
            bad_tid = {"ticket_id": "t_bad", "status": "APPROVED", "session_id": "other-session", "streams": [{"target": str(pkt_inrepo), "isolation": "clean_room", "packet_sha256": m_inrepo["packet_sha256"]}]}
            self.assertFalse(ax_replay._ticket_matches_packet(bad_tid, pkt_inrepo, m_inrepo["packet_sha256"], generator_session_id="gen-v301"))
            self.assertTrue(ax_replay._ticket_matches_packet({**bad_tid, "session_id": "gen-v301"}, pkt_inrepo, m_inrepo["packet_sha256"], generator_session_id="gen-v301"))
            unanchored_plan = root / "unanchored_plans"
            (unanchored_plan / "reconcile").mkdir(parents=True)
            (unanchored_plan / "t1.json").write_text((plan_dir / "t1.json").read_text(encoding="utf-8"), encoding="utf-8")
            (unanchored_plan / "reconcile" / f"{run_id}_reconcile.md").write_text(f"# 机械对账表\n- **运行标识**：`{run_id}`\n- **目标根目录**：`/unrelated/dir`\n", encoding="utf-8")
            with self.assertRaises(ax_contract.GateError) as ctx_unanc:
                ax_replay._verify_harness_ledger_crosscheck(
                    {"reconciliation": {"run_id": run_id}, "ticket_id": "t1"},
                    unanchored_plan, packet_dir=pkt_inrepo, packet_sha=m_inrepo["packet_sha256"], generator_session_id="gen-v301",
                )
            self.assertEqual(ctx_unanc.exception.code, "REPLAY_HARNESS_LEDGER_MISMATCH")

    def test_17_child_claim_status_lock_and_lean_sibling_toposort(self) -> None:
        """S3 专项修复回归：冲突派生子单推进/挂起/失活全程锁定 original_claim_status + 淘汰链长推断 + Lean 同目录同级 import 统一白名单与确定性拓扑排序。"""
        scripts_dir = str(GATE_SCRIPT.parent)
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
        from _axiom_lib import case as ax_case  # type: ignore
        from _axiom_lib import lean_gate as ax_lean  # type: ignore

        with tempfile.TemporaryDirectory(prefix="axioms-s3-fix-") as tmp:
            root = Path(tmp).resolve()
            proj = root / "proj"
            proj.mkdir()
            src_py = proj / "solver.py"
            src_py.write_text("NORM_OK = True\ndef run():\n    return 1\n", encoding="utf-8")
            (proj / "probe.log").write_text("OK\nexit_code=0\n", encoding="utf-8")
            wit = [{"type": "source_anchor", "file": "solver.py", "line_start": 1, "line_end": 3, "excerpt": "NORM_OK = True"}]
            prb = [{
                "type": "probe_exec", "command": "run", "execute": False,
                "receipt_file": "probe.log", "recorded_exit_code": 0, "expected_output_substring": "OK",
            }]

            def adv_json(cf: Path, st: str, body: dict) -> tuple[int, dict]:
                pf = root / f"{cf.stem}_{st}_{abs(hash(json.dumps(body, sort_keys=True))) % 100000}.json"
                pf.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
                return _run_gate("advance", "--case", str(cf), "--stage", st, "--payload", str(pf))

            # 17a: rebase_ontology 派生子单（母单 ILL_FORMED_ROOT）推进 L0->L1->L2->L3 全程锁定 original_claim_status
            p_ill = root / "parent_ill.json"
            self.assertEqual(_run_gate("init", "--profile", "core", "--case", str(p_ill), "--project-root", str(proj), "--subject", "ParentIll", "--claim", "原不良构宣称")[0], 0)
            rc_p0, out_p0 = adv_json(p_ill, "L0_WELLFORMED", {
                "wellformed_guards": [{"expression": "x > 0", "status": "violated", "witnesses": wit}],
                "witnesses": wit,
            })
            self.assertEqual(rc_p0, 2, out_p0)
            self.assertEqual(out_p0["original_claim_status"], "ILL_FORMED_ROOT")

            c_rb = root / "child_rebased.json"
            rc_rb, out_rb = _run_gate(
                "resolve", "--case", str(p_ill), "--action", "rebase_ontology",
                "--new-ontology", "重构后良构宣称",
                "--emit-rebased-case", str(c_rb),
                "--rationale", "更换良构本体重新立项",
            )
            self.assertEqual(rc_rb, 0, out_rb)
            rb_init = json.loads(c_rb.read_text(encoding="utf-8"))
            self.assertEqual(rb_init["original_claim_status"], "ORIGINAL_UNSAT_DOWNGRADED_OR_REBASED")
            self.assertEqual(rb_init["effective_claim_status"], "PENDING")
            self.assertTrue(rb_init["derived_from_conflict"])
            self.assertEqual(rb_init["lineage_event_kind"], "rebase_ontology")
            self.assertEqual(rb_init["root_conflict_origin_status"], "ILL_FORMED_ROOT")
            self.assertEqual(rb_init["parent_case"], str(p_ill.resolve()))
            self.assertEqual(rb_init["rebased_from_case"], str(p_ill.resolve()))
            self.assertIsNone(rb_init["downgraded_from_case"])

            for st, body, exp_eff in (
                ("L0_WELLFORMED", {"wellformed_guards": [{"expression": "NORM_OK", "status": "satisfied", "witnesses": wit}], "witnesses": wit}, "PENDING"),
                ("L1_ROOT_CONSISTENCY", {"root_premises_satisfiable": True, "modules": [{"name": "m1", "status": "consistent", "witnesses": wit}], "witnesses": wit}, "PENDING"),
                ("L2_CONSTRAINT_ROLE", {
                    "decision_basis_explicit": True, "decision_basis_witnesses": wit,
                    "declared_constraints": [{"name": "c1", "objective_role": "necessary_only", "witnesses": wit}],
                    "witnesses": wit,
                }, "PENDING"),
                ("L3_EMPIRICAL_EXIT", {
                    "internal_verification": {"status": "passed"}, "external_validation": {"status": "passed"},
                    "review_exit": {
                        "exit_kind": "nonperceivable_constraint", "exit_basis_ref": "B", "exit_witnesses": prb,
                        "target_exogenous": True, "target_exogeneity_basis": "外生测试",
                        "shares_representation_with_generator": False, "has_external_executor": True, "executor_witnesses": prb,
                    },
                    "witnesses": prb,
                }, "STRUCTURE_ONLY_UNVERIFIED"),
            ):
                rc_s, out_s = adv_json(c_rb, st, body)
                self.assertEqual(rc_s, 0, (st, out_s))
                self.assertEqual(out_s["original_claim_status"], "ORIGINAL_UNSAT_DOWNGRADED_OR_REBASED", (st, out_s))
                self.assertEqual(out_s["effective_claim_status"], exp_eff, (st, out_s))
                disk_doc = json.loads(c_rb.read_text(encoding="utf-8"))
                self.assertEqual(disk_doc["original_claim_status"], "ORIGINAL_UNSAT_DOWNGRADED_OR_REBASED", st)
                self.assertEqual(disk_doc["effective_claim_status"], exp_eff, st)

            rb_md = root / "rebased_report.md"
            rc_rmd, out_rmd = _run_gate("report", "--case", str(c_rb), "--output-md", str(rb_md))
            self.assertEqual(rc_rmd, 0, out_rmd)
            self.assertEqual(out_rmd["original_claim_status"], "ORIGINAL_UNSAT_DOWNGRADED_OR_REBASED")
            self.assertEqual(out_rmd["effective_claim_status"], "STRUCTURE_ONLY_UNVERIFIED")
            rb_md_text = rb_md.read_text(encoding="utf-8")
            self.assertIn("一.4 同一律回锁提示", rb_md_text)
            self.assertIn("不良构（ILL_FORMED）", rb_md_text)

            # 17b: downgrade_claim 派生子单遇 HOLD_L2 / declare_undetermined 与源码漂移失活均保 ORIGINAL_UNSAT_DOWNGRADED_OR_REBASED
            p_unsat = root / "parent_unsat.json"
            self.assertEqual(_run_gate("init", "--profile", "core", "--case", str(p_unsat), "--project-root", str(proj), "--subject", "ParentUnsat", "--claim", "原不可满足宣称")[0], 0)
            self.assertEqual(adv_json(p_unsat, "L0_WELLFORMED", {"wellformed_guards": [{"expression": "NORM_OK", "status": "satisfied", "witnesses": wit}], "witnesses": wit})[0], 0)
            self.assertEqual(adv_json(p_unsat, "L1_ROOT_CONSISTENCY", {"root_premises_satisfiable": False, "modules": [{"name": "m1", "status": "unsat_core", "witnesses": wit}], "witnesses": wit})[0], 2)

            c_dg = root / "child_downgraded.json"
            rc_dg, out_dg = _run_gate(
                "resolve", "--case", str(p_unsat), "--action", "downgrade_claim",
                "--new-claim", "受限子域降格宣称", "--stripped-claims", "全局成立",
                "--emit-downgraded-case", str(c_dg), "--rationale", "剥离根冲突宣称",
            )
            self.assertEqual(rc_dg, 0, out_dg)
            dg_init = json.loads(c_dg.read_text(encoding="utf-8"))
            self.assertEqual(dg_init["downgraded_from_case"], str(p_unsat.resolve()))
            self.assertIsNone(dg_init["rebased_from_case"])
            self.assertEqual(dg_init["root_conflict_origin_status"], "UNSAT_ROOT_CONFLICT")

            self.assertEqual(adv_json(c_dg, "L0_WELLFORMED", {"wellformed_guards": [{"expression": "NORM_OK", "status": "satisfied", "witnesses": wit}], "witnesses": wit})[0], 0)
            self.assertEqual(adv_json(c_dg, "L1_ROOT_CONSISTENCY", {"root_premises_satisfiable": True, "modules": [{"name": "m1", "status": "consistent", "witnesses": wit}], "witnesses": wit})[0], 0)
            rc_hold, out_hold = adv_json(c_dg, "L2_CONSTRAINT_ROLE", {
                "decision_basis_explicit": False,
                "declared_constraints": [{"name": "c1", "objective_role": "independent", "witnesses": wit}],
                "witnesses": wit,
            })
            self.assertEqual(rc_hold, 2, out_hold)
            self.assertEqual(out_hold["current_state"], "HOLD_L2")
            self.assertEqual(out_hold["original_claim_status"], "ORIGINAL_UNSAT_DOWNGRADED_OR_REBASED")
            self.assertEqual(out_hold["effective_claim_status"], "UNDETERMINED_OR_OVERREACH_HOLD")

            rc_und, out_und = _run_gate("resolve", "--case", str(c_dg), "--action", "declare_undetermined", "--rationale", "子单纯欠封闭声明未定")
            self.assertEqual(rc_und, 0, out_und)
            self.assertEqual(out_und["original_claim_status"], "ORIGINAL_UNSAT_DOWNGRADED_OR_REBASED")
            self.assertEqual(out_und["effective_claim_status"], "UNDETERMINED_EXPLICIT")

            # 真正篡改源码触发降格子单见证漂移失活（STALE_INVALIDATED），核验 original_claim_status 永不覆写
            c_dg_drift = root / "child_downgraded_drift.json"
            p_unsat_dr = root / "parent_unsat_drift.json"
            self.assertEqual(_run_gate("init", "--profile", "core", "--case", str(p_unsat_dr), "--project-root", str(proj), "--subject", "ParentUnsatDrift", "--claim", "原不可满足漂移母单")[0], 0)
            self.assertEqual(adv_json(p_unsat_dr, "L0_WELLFORMED", {"wellformed_guards": [{"expression": "NORM_OK", "status": "satisfied", "witnesses": wit}], "witnesses": wit})[0], 0)
            self.assertEqual(adv_json(p_unsat_dr, "L1_ROOT_CONSISTENCY", {"root_premises_satisfiable": False, "modules": [{"name": "m1", "status": "unsat_core", "witnesses": wit}], "witnesses": wit})[0], 2)
            self.assertEqual(_run_gate(
                "resolve", "--case", str(p_unsat_dr), "--action", "downgrade_claim",
                "--new-claim", "降格漂移子单宣称", "--stripped-claims", "全局成立",
                "--emit-downgraded-case", str(c_dg_drift), "--rationale", "构造降格漂移子单",
            )[0], 0)
            self.assertEqual(adv_json(c_dg_drift, "L0_WELLFORMED", {"wellformed_guards": [{"expression": "NORM_OK", "status": "satisfied", "witnesses": wit}], "witnesses": wit})[0], 0)
            orig_solver_txt = src_py.read_text(encoding="utf-8")
            try:
                src_py.write_text("NORM_OK = False  # mutated after child advance\ndef run():\n    return 0\n", encoding="utf-8")
                rc_dr, out_dr = _run_gate("report", "--case", str(c_dg_drift))
                self.assertEqual(rc_dr, 2, out_dr)
                self.assertEqual(out_dr["error_code"], "STALE_WITNESS_HASH")
                dr_doc = json.loads(c_dg_drift.read_text(encoding="utf-8"))
                self.assertEqual(dr_doc["current_state"], "STALE_INVALIDATED")
                self.assertEqual(dr_doc["original_claim_status"], "ORIGINAL_UNSAT_DOWNGRADED_OR_REBASED")
                self.assertEqual(dr_doc["effective_claim_status"], "STALE_INVALIDATED")
            finally:
                src_py.write_text(orig_solver_txt, encoding="utf-8")

            # 17c: 淘汰按链长隐式推断 UNSAT：非冲突事件类型的 2 节点谱系链不被误判为冲突派生
            non_conflict_doc = {
                "effective_claim_chain": [
                    {"seq": 0, "kind": "root", "claim": "旧基线"},
                    {"seq": 1, "kind": "superseded_by_generalization", "claim": "更一般框架"},
                ],
                "parent_case": "/tmp/parent.json",
                "original_claim_status": "PENDING",
            }
            self.assertFalse(ax_case._is_conflict_derived_child_case(non_conflict_doc))
            self.assertTrue(ax_case._is_conflict_derived_child_case(dg_init))

            # 17d: C5 Lean 静态预检与真内核统一白名单（合法同目录逆字母序依赖 Z_Base <- M_Mid <- A_Top + 显式 import Init）
            lean_sib = root / "lean_sibling_topo"
            lean_sib.mkdir()
            (lean_sib / "Z_Base.lean").write_text(
                "import Init\n"
                "set_option autoImplicit false\n"
                "structure BaseBox where\n  n : Nat\n"
                "theorem baseBox_nonempty : Nonempty BaseBox := ⟨{ n := 1 }⟩\n"
                "theorem base_zero_add (k : Nat) : 0 + k = k := Nat.zero_add k\n",
                encoding="utf-8",
            )
            (lean_sib / "M_Mid.lean").write_text(
                "import Z_Base\n"
                "set_option autoImplicit false\n"
                "theorem mid_uses_base (b : BaseBox) : 0 + b.n = b.n := base_zero_add b.n\n",
                encoding="utf-8",
            )
            (lean_sib / "A_Top.lean").write_text(
                "import Init\n"
                "import M_Mid\n"
                "import Z_Base\n"
                "set_option autoImplicit false\n"
                "theorem top_uses_mid (b : BaseBox) : 0 + b.n = b.n := mid_uses_base b\n",
                encoding="utf-8",
            )
            rc_sib, rep_sib = _run_gate("check-lean", "--lean-dir", str(lean_sib))
            self.assertEqual(rc_sib, 0, rep_sib)
            self.assertTrue(rep_sib["ok"])
            self.assertTrue(rep_sib["ast_gate_ok"])
            self.assertEqual(rep_sib["compile_order"], ["Z_Base", "M_Mid", "A_Top"])

            # 若本机装有原生 Lean 4，实测逆字母序同目录依赖真内核编译与重放（原生）
            elan_bin = Path.home() / ".elan" / "bin" / ("lean.exe" if os.name == "nt" else "lean")
            has_native_lean = bool(shutil.which("lean")) or elan_bin.is_file()
            if has_native_lean:
                rc_sib_real, rep_sib_real = _run_gate("check-lean", "--lean-dir", str(lean_sib), "--run-lean")
                self.assertEqual(rc_sib_real, 0, rep_sib_real)
                self.assertEqual(rep_sib_real["lean_compiler"]["status"], "passed")
                self.assertEqual(
                    [f["file"] for f in rep_sib_real["lean_compiler"]["files"]],
                    ["Z_Base.lean", "M_Mid.lean", "A_Top.lean"],
                )

            # 17e: C5 循环导入（互导 + 自导）静态预检拦截并短路编译；绕过静态预检时 header-batch 亦须拦截
            lean_cyc = root / "lean_cyclic"
            lean_cyc.mkdir()
            (lean_cyc / "CycA.lean").write_text("import CycB\ntheorem ta : True := trivial\n", encoding="utf-8")
            (lean_cyc / "CycB.lean").write_text("import CycA\ntheorem tb : True := trivial\n", encoding="utf-8")
            rc_cyc, rep_cyc = _run_gate("check-lean", "--lean-dir", str(lean_cyc), "--run-lean")
            self.assertEqual(rc_cyc, 2, rep_cyc)
            self.assertIn("CYCLIC_LEAN_IMPORT", {v["code"] for v in rep_cyc["violations"]})
            self.assertFalse(rep_cyc["lean_compiler"]["executed"])
            self.assertEqual(rep_cyc["lean_compiler"]["status"], "skipped_due_to_static_violations")

            lean_self = root / "lean_self_imp"
            lean_self.mkdir()
            (lean_self / "SelfMod.lean").write_text("import SelfMod\ntheorem ts : True := trivial\n", encoding="utf-8")
            rc_self, rep_self = _run_gate("check-lean", "--lean-dir", str(lean_self))
            self.assertEqual(rc_self, 2, rep_self)
            self.assertIn("CYCLIC_LEAN_IMPORT", {v["code"] for v in rep_self["violations"]})

            if has_native_lean:
                r_cyc_kern = ax_lean.audit_lean_suite(lean_cyc, run_lean=True, allow_static_bypass_for_kernel_test=True)
                self.assertFalse(r_cyc_kern["ok"], r_cyc_kern)
                self.assertIn("CYCLIC_LEAN_IMPORT", {v["code"] for v in r_cyc_kern["violations"]})

            # 17f: C5 外部禁止导入、Init 子模块越权导入、缺失同级模块及与禁名同名的本地文件均被严格拦截
            lean_ext = root / "lean_forbidden_ext"
            lean_ext.mkdir()
            (lean_ext / "Mathlib.lean").write_text("theorem decoy : True := trivial\n", encoding="utf-8")
            (lean_ext / "BadImports.lean").write_text(
                "import Mathlib\n"
                "import Lake\n"
                "import Std.Data.HashMap\n"
                "import Init.System.IO\n"
                "import MissingSibling\n"
                "theorem bad_t : True := trivial\n",
                encoding="utf-8",
            )
            rc_ext, rep_ext = _run_gate("check-lean", "--lean-dir", str(lean_ext))
            self.assertEqual(rc_ext, 2, rep_ext)
            forb_viols = [v for v in rep_ext["violations"] if v["code"] == "FORBIDDEN_IMPORT"]
            self.assertEqual(len(forb_viols), 5, forb_viols)
            self.assertIn("FORBIDDEN_LOCAL_MODULE_NAME", {v["code"] for v in rep_ext["violations"]})

            # 17g: 软公理文档契约对齐（SKILL.md 与 layer2-domain-audit.md，方案 3A 单向拓扑与工具命令归位）
            skill_md = (AXIOMS_DIR / "SKILL.md").read_text(encoding="utf-8")
            layer2_md = (AXIOMS_DIR / "references" / "layer2e-epistemology-reflexive.md").read_text(encoding="utf-8")
            for needle in (
                "Step 0",
                "第 2E 层 D3",
                "六问",
                "verify-replay",
                "PASSED_ALL_GATES",
                "CYCLIC_LEAN_IMPORT",
                "non_reflexive_textual",
                "frozen (0, 1) -> evolving (2M | 2E) -> project (3)",
            ):
                self.assertIn(needle, skill_md, f"SKILL.md 缺少 {needle}")
            for needle in ("理性美感", "核验状态标签防伪边界", "独立外部净室复演", "严禁将旧支增量"):
                self.assertIn(needle, layer2_md, f"layer2e-epistemology-reflexive.md 缺少 {needle}")
            self.assertNotIn("verify-replay", layer2_md, "layer2e-epistemology-reflexive.md 不得包含工具命令")
            self.assertNotIn("PASSED_ALL_GATES", layer2_md, "layer2e-epistemology-reflexive.md 不得包含状态机标签命令细则")

    def test_18_s2_post_fix_blockers_regression(self) -> None:
        """终审阻断项全覆盖回归：旧单续办孙单谱系恢复、子单三类终止冲突、非冲突链防误锁、盲包原判区分与探针失败撤旧证、Lean 三层等价（Init/禁名/点号/Unicode/SCC 桥节点/平局/WSL）与 Step 0 否决边界。"""
        scripts_dir = str(GATE_SCRIPT.parent)
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
        from _axiom_lib import case as ax_case  # type: ignore
        from _axiom_lib import contract as ax_contract  # type: ignore
        from _axiom_lib import lean_gate as ax_lean  # type: ignore

        with tempfile.TemporaryDirectory(prefix="axioms-s2-r2-") as tmp:
            root = Path(tmp).resolve()
            proj = root / "proj"
            proj.mkdir()
            (proj / "guard.py").write_text("ALLOWED = {'a', 'b'}\ndef ok(x):\n    return x in ALLOWED\n", encoding="utf-8")
            (proj / "dom.json").write_text('{"domain": ["a", "b"]}\n', encoding="utf-8")
            wit = [{"type": "source_anchor", "file": "guard.py", "line_start": 1, "line_end": 3, "excerpt": "return x in ALLOWED"}]

            def adv_json(cf: Path, st: str, body: dict, *extra: str) -> tuple[int, dict]:
                pf = root / f"{cf.stem}_{st}_{abs(hash(json.dumps(body, sort_keys=True))) % 100000}.json"
                pf.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
                return _run_gate("advance", "--case", str(cf), "--stage", st, "--payload", str(pf), *extra)

            # 18a (S2 #1): 旧版子单（原母单 ILL_FORMED_ROOT -> 旧子单缺 root_conflict_origin_status -> 本代 VV_FAILED 且残留 effective_claim_status=PENDING）再次降格生成孙单
            p_root = root / "legacy_root.json"
            self.assertEqual(_run_gate("init", "--profile", "core", "--case", str(p_root), "--project-root", str(proj), "--subject", "LegacyRoot", "--claim", "原始不良构命题")[0], 0)
            self.assertEqual(adv_json(p_root, "L0_WELLFORMED", {"wellformed_guards": [{"expression": "x>0", "status": "violated", "witnesses": wit}], "witnesses": wit})[0], 2)
            c_leg = root / "legacy_child.json"
            self.assertEqual(_run_gate(
                "resolve", "--case", str(p_root), "--action", "downgrade_claim",
                "--new-claim", "第一代降格命题", "--stripped-claims", "全局良构",
                "--emit-downgraded-case", str(c_leg), "--rationale", "第一代降格",
            )[0], 0)
            # 先正常推进子单到 L3 触发 HALT_VV_CONFLICT，再将其改造成旧版格式（删新字段、留 original=VV_FAILED 与 effective=PENDING）
            self.assertEqual(adv_json(c_leg, "L0_WELLFORMED", {"wellformed_guards": [{"expression": "ok", "status": "satisfied", "witnesses": wit}], "witnesses": wit})[0], 0)
            self.assertEqual(adv_json(c_leg, "L1_ROOT_CONSISTENCY", {"root_premises_satisfiable": True, "modules": [{"name": "m1", "status": "consistent", "witnesses": wit}], "witnesses": wit})[0], 0)
            self.assertEqual(adv_json(c_leg, "L2_CONSTRAINT_ROLE", {
                "decision_basis_explicit": True, "decision_basis_witnesses": wit,
                "declared_constraints": [{"name": "c1", "objective_role": "necessary_only", "witnesses": wit}],
                "witnesses": wit,
            })[0], 0)
            rc_c_vv, out_c_vv = adv_json(c_leg, "L3_EMPIRICAL_EXIT", {
                "internal_verification": {"status": "passed"}, "external_validation": {"status": "failed"},
                "review_exit": {
                    "exit_kind": "nonperceivable_constraint", "exit_basis_ref": "B", "exit_witnesses": wit,
                    "target_exogenous": True, "target_exogeneity_basis": "外生",
                    "shares_representation_with_generator": False, "has_external_executor": True, "executor_witnesses": wit,
                },
                "witnesses": wit,
            })
            self.assertEqual(rc_c_vv, 2, out_c_vv)
            self.assertEqual(out_c_vv["current_state"], "HALT_VV_CONFLICT")
            self.assertEqual(out_c_vv["original_claim_status"], "ORIGINAL_UNSAT_DOWNGRADED_OR_REBASED")
            self.assertEqual(out_c_vv["effective_claim_status"], "VV_FAILED")

            leg_doc = json.loads(c_leg.read_text(encoding="utf-8"))
            leg_doc.pop("derived_from_conflict", None)
            leg_doc.pop("lineage_event_kind", None)
            leg_doc.pop("root_conflict_origin_status", None)
            leg_doc.pop("parent_conflict_failure_status", None)
            leg_doc.pop("parent_case", None)
            leg_doc.pop("downgraded_from_case", None)
            leg_doc["rebased_from_case"] = str(p_root.resolve())
            leg_doc["effective_claim_chain"][1].pop("parent_failure_status", None)
            leg_doc["effective_claim_hash"] = ax_contract.canonical_json_sha256(leg_doc["effective_claim_chain"])
            # 重算旧单已写入关口摘要链，确保旧单在进入 resolve 前本身具完整加密一致性
            from _axiom_lib import replay as ax_replay  # type: ignore
            ax_replay._recompute_case_stage_chain(
                leg_doc,
                ("L0_WELLFORMED", "L1_ROOT_CONSISTENCY", "L2_CONSTRAINT_ROLE", "L3_EMPIRICAL_EXIT"),
            )
            # 模拟旧版 cmd_advance 残留：original_claim_status 被写成了 VV_FAILED，effective_claim_status 卡在 PENDING
            leg_doc["original_claim_status"] = "VV_FAILED"
            leg_doc["effective_claim_status"] = "PENDING"
            ax_case._reconstruct_expected_next_stage(leg_doc)
            c_leg.write_text(json.dumps(leg_doc, ensure_ascii=False, indent=2), encoding="utf-8")

            c_grand = root / "grandchild_from_legacy.json"
            rc_gc, out_gc = _run_gate(
                "resolve", "--case", str(c_leg), "--action", "downgrade_claim",
                "--new-claim", "第二代孙命题", "--stripped-claims", "失败实测项",
                "--emit-downgraded-case", str(c_grand), "--rationale", "旧版子单续办二次降格",
            )
            self.assertEqual(rc_gc, 0, out_gc)
            self.assertEqual(out_gc["original_claim_status"], "ORIGINAL_UNSAT_DOWNGRADED_OR_REBASED")
            self.assertEqual(out_gc["effective_claim_status"], "VV_FAILED_PERMANENT_DOWNGRADED")
            gc_doc = json.loads(c_grand.read_text(encoding="utf-8"))
            self.assertEqual(gc_doc["original_claim_status"], "ORIGINAL_UNSAT_DOWNGRADED_OR_REBASED")
            self.assertEqual(gc_doc["effective_claim_status"], "PENDING")
            self.assertEqual(gc_doc["effective_claim_chain"][-1]["parent_failure_status"], "VV_FAILED")
            self.assertEqual(gc_doc["parent_conflict_failure_status"], "VV_FAILED")
            self.assertEqual(gc_doc["root_conflict_origin_status"], "ILL_FORMED_ROOT")

            # 18a-2 (R2 S2 #1): 显式非冲突推广（原根仅要求 a 通过 -> 推广要求 a,b 均通过）后子代仅 b 实证失败再降格，严禁将 VV_FAILED 归给未冲突的原根命题
            c_gen = root / "generalized_nonconflict.json"
            self.assertEqual(_run_gate("init", "--profile", "core", "--case", str(c_gen), "--project-root", str(proj), "--subject", "GenRoot", "--claim", "仅要求a通过")[0], 0)
            gen_doc = json.loads(c_gen.read_text(encoding="utf-8"))
            gen_doc["effective_claim"] = "要求a与b均通过"
            gen_doc["effective_claim_chain"].append({
                "seq": 1,
                "kind": "superseded_by_generalization",
                "claim": "要求a与b均通过",
                "claim_sha256": ax_contract.canonical_json_sha256("要求a与b均通过"),
                "recorded_at": gen_doc["created_at"],
            })
            gen_doc["effective_claim_hash"] = ax_contract.canonical_json_sha256(gen_doc["effective_claim_chain"])
            gen_doc["lineage_event_kind"] = "superseded_by_generalization"
            gen_doc["original_claim_status"] = "ROOT_NOT_CONFLICTED"
            c_gen.write_text(json.dumps(gen_doc, ensure_ascii=False, indent=2), encoding="utf-8")
            self.assertEqual(adv_json(c_gen, "L0_WELLFORMED", {"wellformed_guards": [{"expression": "ok", "status": "satisfied", "witnesses": wit}], "witnesses": wit})[0], 0)
            self.assertEqual(adv_json(c_gen, "L1_ROOT_CONSISTENCY", {"root_premises_satisfiable": True, "modules": [{"name": "m1", "status": "consistent", "witnesses": wit}], "witnesses": wit})[0], 0)
            self.assertEqual(adv_json(c_gen, "L2_CONSTRAINT_ROLE", {
                "decision_basis_explicit": True, "decision_basis_witnesses": wit,
                "declared_constraints": [{"name": "c1", "objective_role": "necessary_only", "witnesses": wit}],
                "witnesses": wit,
            })[0], 0)
            rc_gvv, out_gvv = adv_json(c_gen, "L3_EMPIRICAL_EXIT", {
                "internal_verification": {"status": "passed"}, "external_validation": {"status": "failed"},
                "review_exit": {
                    "exit_kind": "nonperceivable_constraint", "exit_basis_ref": "B", "exit_witnesses": wit,
                    "target_exogenous": True, "target_exogeneity_basis": "外生",
                    "shares_representation_with_generator": False, "has_external_executor": True, "executor_witnesses": wit,
                },
                "witnesses": wit,
            })
            self.assertEqual(rc_gvv, 2, out_gvv)
            self.assertEqual(out_gvv["original_claim_status"], "ROOT_NOT_CONFLICTED")
            self.assertEqual(out_gvv["effective_claim_status"], "VV_FAILED")

            c_mixed_child = root / "mixed_lineage_child.json"
            rc_mc, out_mc = _run_gate(
                "resolve", "--case", str(c_gen), "--action", "downgrade_claim",
                "--new-claim", "仅要求c通过", "--stripped-claims", "失败分支b",
                "--emit-downgraded-case", str(c_mixed_child), "--rationale", "非冲突推广子代实证失败后降格",
            )
            self.assertEqual(rc_mc, 0, out_mc)
            self.assertEqual(out_mc["original_claim_status"], "ROOT_NOT_CONFLICTED")
            self.assertEqual(out_mc["effective_claim_status"], "VV_FAILED_PERMANENT_DOWNGRADED")
            mc_doc = json.loads(c_mixed_child.read_text(encoding="utf-8"))
            self.assertEqual(mc_doc["root_conflict_origin_status"], "ROOT_NOT_CONFLICTED")
            self.assertEqual(mc_doc["parent_conflict_failure_status"], "VV_FAILED")
            self.assertEqual(mc_doc["effective_claim_chain"][-1]["parent_failure_status"], "VV_FAILED")
            self.assertEqual(mc_doc["original_claim_status"], "ROOT_NOT_CONFLICTED")
            mixed_probe = [{
                "type": "probe_exec",
                "command": f'"{sys.executable}" -B -c "import guard; assert guard.ok(\'a\'); print(\'MIXED_OK\')"',
                "execute": True, "expected_exit_code": 0, "expected_output_substring": "MIXED_OK",
                "target_files": ["guard.py"],
            }]
            for st, body, ex in (
                ("L0_WELLFORMED", {"wellformed_guards": [{"expression": "ok", "status": "satisfied", "witnesses": wit}], "witnesses": wit}, ()),
                ("L1_ROOT_CONSISTENCY", {"root_premises_satisfiable": True, "modules": [{"name": "m1", "status": "consistent", "witnesses": wit}], "witnesses": wit}, ()),
                ("L2_CONSTRAINT_ROLE", {
                    "decision_basis_explicit": True, "decision_basis_witnesses": wit,
                    "declared_constraints": [{"name": "c1", "objective_role": "necessary_only", "witnesses": wit}],
                    "witnesses": wit,
                }, ()),
                ("L3_EMPIRICAL_EXIT", {
                    "internal_verification": {"status": "passed"}, "external_validation": {"status": "passed"},
                    "review_exit": {
                        "exit_kind": "nonperceivable_constraint", "exit_basis_ref": "B", "exit_witnesses": wit,
                        "target_exogenous": True, "target_exogeneity_basis": "外生",
                        "shares_representation_with_generator": False, "has_external_executor": True, "executor_witnesses": mixed_probe,
                    },
                    "witnesses": mixed_probe,
                }, ("--allow-probe-exec",)),
            ):
                rc_ms, out_ms = adv_json(c_mixed_child, st, body, *ex)
                self.assertEqual(rc_ms, 0, (st, out_ms))
                self.assertEqual(out_ms["original_claim_status"], "ROOT_NOT_CONFLICTED", st)
            pkt_mixed = root / "pkt_mixed_child"
            self.assertEqual(_run_gate("export-packet", "--case", str(c_mixed_child), "--output-dir", str(pkt_mixed))[0], 0)
            m_mixed = json.loads((pkt_mixed / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(m_mixed["root_conflict_origin_status"], "ROOT_NOT_CONFLICTED")
            self.assertIn("未曾于本案冲突态失败", m_mixed["replay_instructions"])
            self.assertNotIn("实证确认失败（VV_FAILED）", m_mixed["replay_instructions"])
            self.assertNotIn("不可满足", m_mixed["replay_instructions"])

            # 子单遇 HALT_ROOT_CONFLICT 与 HALT_CLOSURE_CONFLICT 时同样锁定原判并正确记录本代失败
            c_gc_root = root / "grandchild_root_conflict.json"
            shutil.copy2(c_grand, c_gc_root)
            rc_gr, out_gr = adv_json(c_gc_root, "L0_WELLFORMED", {
                "wellformed_guards": [{"expression": "bad", "status": "violated", "witnesses": wit}],
                "witnesses": wit,
            })
            self.assertEqual(rc_gr, 2, out_gr)
            self.assertEqual(out_gr["current_state"], "HALT_ROOT_CONFLICT")
            self.assertEqual(out_gr["original_claim_status"], "ORIGINAL_UNSAT_DOWNGRADED_OR_REBASED")
            self.assertEqual(out_gr["effective_claim_status"], "ILL_FORMED_ROOT")

            c_cae_p = root / "cae_parent.json"
            self.assertEqual(_run_gate("init", "--profile", "cae", "--case", str(c_cae_p), "--project-root", str(proj), "--subject", "CaeP", "--claim", "原CAE命题")[0], 0)
            self.assertEqual(adv_json(c_cae_p, "S0_TYPING", {"domain_guards": [{"expression": "M>0", "status": "violated", "witnesses": wit}], "witnesses": wit})[0], 2)
            c_cae_ch = root / "cae_child.json"
            self.assertEqual(_run_gate(
                "resolve", "--case", str(c_cae_p), "--action", "rebase_ontology",
                "--new-ontology", "正测度子本体", "--emit-rebased-case", str(c_cae_ch), "--rationale", "重构",
            )[0], 0)
            self.assertEqual(adv_json(c_cae_ch, "S0_TYPING", {"domain_guards": [{"expression": "M>0", "status": "satisfied", "witnesses": wit}], "witnesses": wit})[0], 0)
            self.assertEqual(adv_json(c_cae_ch, "S1_ROOT_MEASURE", {"measure_checks": {"shrink_limit_vs_positive_measure": {"status": "pass"}, "singular_measure_product": {"status": "pass"}, "nonlinear_average_commutativity": {"status": "pass"}}, "witnesses": wit})[0], 0)
            self.assertEqual(adv_json(c_cae_ch, "S2_SYMMETRY_JUMP", {"symmetry_group": "galilean", "formulation_type": "conservative_divergence", "witnesses": wit})[0], 0)
            rc_cc, out_cc = adv_json(c_cae_ch, "S3_CLOSURE_CONSTRAINT", {
                "closure_assumptions_explicit": True, "closure_witnesses": wit,
                "declared_constraints": [{"name": "curved", "prototype": "IV.1", "objective_role": "independent", "witnesses": wit}],
                "witnesses": wit,
            })
            self.assertEqual(rc_cc, 2, out_cc)
            self.assertEqual(out_cc["current_state"], "HALT_CLOSURE_CONFLICT")
            self.assertEqual(out_cc["original_claim_status"], "ORIGINAL_UNSAT_DOWNGRADED_OR_REBASED")
            self.assertEqual(out_cc["effective_claim_status"], "UNSAT_CLOSURE_CONFLICT")

            # 18b (S2 #2): 非冲突链即使带旧版锁定状态或 parent_case 也不续锁；单节点链+普通 parent_case 不误锁
            non_conflict_legacy_locked = {
                "effective_claim_chain": [
                    {"seq": 0, "kind": "root", "claim": "旧基线"},
                    {"seq": 1, "kind": "superseded_by_generalization", "claim": "新一般框架"},
                ],
                "parent_case": "/tmp/parent.json",
                "rebased_from_case": "/tmp/parent.json",
                "original_claim_status": "ORIGINAL_UNSAT_DOWNGRADED_OR_REBASED",
            }
            self.assertFalse(ax_case._is_conflict_derived_child_case(non_conflict_legacy_locked))
            ax_case._set_claim_statuses(non_conflict_legacy_locked, "STRUCTURE_ONLY_UNVERIFIED")
            self.assertEqual(non_conflict_legacy_locked["original_claim_status"], "ROOT_NOT_CONFLICTED")
            self.assertEqual(non_conflict_legacy_locked["effective_claim_status"], "STRUCTURE_ONLY_UNVERIFIED")

            single_node_parent = {
                "effective_claim_chain": [{"seq": 0, "kind": "root", "claim": "独立分支"}],
                "parent_case": "/tmp/other.json",
                "original_claim_status": "ORIGINAL_UNSAT_DOWNGRADED_OR_REBASED",
            }
            self.assertFalse(ax_case._is_conflict_derived_child_case(single_node_parent))

            # 18c (S2 #3): export-packet 区分 VV_FAILED / ILL_FORMED（不统称不可满足）+ 已 VERIFIED 案卷重跑探针失败须撤销旧证 + 证书漂移保原判
            ext_flag = root / "external_runtime_flag.txt"
            ext_flag.write_text("ALLOW_PROBE\n", encoding="utf-8")
            live_probe = [{
                "type": "probe_exec",
                "command": (
                    f'"{sys.executable}" -B -c "import json, os, pathlib, guard; '
                    f'assert pathlib.Path({str(ext_flag)!r}).is_file(), \'EXTERNAL_FLAG_MISSING\'; '
                    'dom=json.load(open(os.environ[\'AXIOM_DOMAIN_SPEC_FILE\'], encoding=\'utf-8\'))[\'domain\']; '
                    'assert all(guard.ok(x) for x in dom); '
                    'print(\'EXH_FLAG_OK\'); '
                    'print(json.dumps({\'verified_domain\': dom, \'domain_sha256\': os.environ[\'AXIOM_DOMAIN_SHA256\']}))"'
                ),
                "execute": True, "expected_exit_code": 0, "expected_output_substring": "EXH_FLAG_OK",
                "probe_role": "exhaustive_domain", "domain_spec_file": "dom.json", "exhaustive_domain_size": 2,
                "target_files": ["guard.py"],
            }]

            # 构造 VV_FAILED 根母单 -> 降格子单 -> 全通 -> 导包核验指令 -> 复演升格 -> 删外部标志复演探针失败撤销旧证
            p_vv = root / "vv_origin_parent.json"
            self.assertEqual(_run_gate("init", "--profile", "core", "--case", str(p_vv), "--project-root", str(proj), "--subject", "VvOrigin", "--claim", "原实证失败命题")[0], 0)
            self.assertEqual(adv_json(p_vv, "L0_WELLFORMED", {"wellformed_guards": [{"expression": "ok", "status": "satisfied", "witnesses": wit}], "witnesses": wit})[0], 0)
            self.assertEqual(adv_json(p_vv, "L1_ROOT_CONSISTENCY", {"root_premises_satisfiable": True, "modules": [{"name": "m1", "status": "consistent", "witnesses": wit}], "witnesses": wit})[0], 0)
            self.assertEqual(adv_json(p_vv, "L2_CONSTRAINT_ROLE", {
                "decision_basis_explicit": True, "decision_basis_witnesses": wit,
                "declared_constraints": [{"name": "c1", "objective_role": "sufficient_only", "standard_claims": ["A->T"], "witnesses": wit}],
                "witnesses": wit,
            })[0], 0)
            self.assertEqual(adv_json(p_vv, "L3_EMPIRICAL_EXIT", {
                "internal_verification": {"status": "passed"}, "external_validation": {"status": "failed"},
                "review_exit": {
                    "exit_kind": "nonperceivable_constraint", "exit_basis_ref": "B", "exit_witnesses": wit,
                    "target_exogenous": True, "target_exogeneity_basis": "外生",
                    "shares_representation_with_generator": False, "has_external_executor": True, "executor_witnesses": wit,
                },
                "witnesses": wit,
            })[0], 2)
            c_vv_child = root / "vv_origin_child.json"
            self.assertEqual(_run_gate(
                "resolve", "--case", str(p_vv), "--action", "downgrade_claim",
                "--new-claim", "收缩后有效命题", "--stripped-claims", "失败验证域",
                "--emit-downgraded-case", str(c_vv_child), "--rationale", "VV失败降格",
            )[0], 0)
            for st, body, ex in (
                ("L0_WELLFORMED", {"wellformed_guards": [{"expression": "ok", "status": "satisfied", "witnesses": wit}], "witnesses": wit}, ()),
                ("L1_ROOT_CONSISTENCY", {"root_premises_satisfiable": True, "modules": [{"name": "m1", "status": "consistent", "witnesses": wit}], "witnesses": wit}, ()),
                ("L2_CONSTRAINT_ROLE", {
                    "decision_basis_explicit": True, "decision_basis_witnesses": wit,
                    "declared_constraints": [{"name": "c1", "objective_role": "sufficient_only", "standard_claims": ["A->T"], "witnesses": wit}],
                    "witnesses": wit,
                }, ()),
                ("L3_EMPIRICAL_EXIT", {
                    "internal_verification": {"status": "passed"}, "external_validation": {"status": "passed"},
                    "positive_inference_audit": {"premise_observation_satisfiable": True, "observation_non_idle": True, "dependency_chain_free_of_H": True},
                    "review_exit": {
                        "exit_kind": "sufficient_certificate", "sufficient_certificate_kind": "exhaustive_domain",
                        "claimed_domain": ["a", "b"], "bridge_premise_ref": "B_vv", "bridge_witnesses": wit,
                        "actual_state_in_reachable_domain": True, "actual_state_accepted": True,
                        "acceptance_witnesses": live_probe, "target_exogenous": True, "target_exogeneity_basis": "外生",
                        "shares_representation_with_generator": False, "has_external_executor": True, "executor_witnesses": live_probe,
                    },
                    "witnesses": live_probe,
                }, ("--allow-probe-exec",)),
            ):
                self.assertEqual(adv_json(c_vv_child, st, body, *ex)[0], 0, st)

            pkt_vv = root / "pkt_vv_child"
            rc_ep, out_ep = _run_gate("export-packet", "--case", str(c_vv_child), "--output-dir", str(pkt_vv))
            self.assertEqual(rc_ep, 0, out_ep)
            m_vv = json.loads((pkt_vv / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(m_vv["root_conflict_origin_status"], "VV_FAILED")
            self.assertIn("实证确认失败（VV_FAILED）", m_vv["replay_instructions"])
            self.assertNotIn("已知不可满足", m_vv["replay_instructions"])

            # 同步校验 ILL_FORMED_ROOT 与 UNSAT_ROOT_CONFLICT 派生子单的 export-packet 盲包原判区分
            for orig_tag, fail_stage, fail_body, exp_origin, exp_phrase in (
                (
                    "ill",
                    "L0_WELLFORMED",
                    {"wellformed_guards": [{"expression": "x>0", "status": "violated", "witnesses": wit}], "witnesses": wit},
                    "ILL_FORMED_ROOT",
                    "不良构（ILL_FORMED）",
                ),
                (
                    "unsat",
                    "L1_ROOT_CONSISTENCY",
                    {"root_premises_satisfiable": False, "modules": [{"name": "m1", "status": "unsat_core", "witnesses": wit}], "witnesses": wit},
                    "UNSAT_ROOT_CONFLICT",
                    "不可满足（UNSAT）",
                ),
            ):
                p_o = root / f"orig_{orig_tag}_parent.json"
                c_o = root / f"orig_{orig_tag}_child.json"
                self.assertEqual(_run_gate("init", "--profile", "core", "--case", str(p_o), "--project-root", str(proj), "--subject", f"Orig_{orig_tag}", "--claim", f"原命题_{orig_tag}")[0], 0)
                if fail_stage == "L1_ROOT_CONSISTENCY":
                    self.assertEqual(adv_json(p_o, "L0_WELLFORMED", {"wellformed_guards": [{"expression": "ok", "status": "satisfied", "witnesses": wit}], "witnesses": wit})[0], 0)
                self.assertEqual(adv_json(p_o, fail_stage, fail_body)[0], 2)
                self.assertEqual(_run_gate(
                    "resolve", "--case", str(p_o), "--action", "downgrade_claim",
                    "--new-claim", f"降格命题_{orig_tag}", "--stripped-claims", "原宣称",
                    "--emit-downgraded-case", str(c_o), "--rationale", "测试盲包原判",
                )[0], 0)
                self.assertEqual(adv_json(c_o, "L0_WELLFORMED", {"wellformed_guards": [{"expression": "ok", "status": "satisfied", "witnesses": wit}], "witnesses": wit})[0], 0)
                pkt_o = root / f"pkt_orig_{orig_tag}"
                self.assertEqual(_run_gate("export-packet", "--case", str(c_o), "--stage", "L0_WELLFORMED", "--output-dir", str(pkt_o))[0], 0)
                m_o = json.loads((pkt_o / "manifest.json").read_text(encoding="utf-8"))
                self.assertEqual(m_o["root_conflict_origin_status"], exp_origin)
                self.assertIn(exp_phrase, m_o["replay_instructions"])

            plan_dir = root / "plans_r2"
            (plan_dir / "reconcile").mkdir(parents=True)
            run_id = "face1234face1234face1234face1234"
            (plan_dir / "t_r2.json").write_text(json.dumps({
                "ticket_id": "t_r2", "status": "APPROVED", "session_id": "gen-r2",
                "streams": [{"stream_id": "S1", "target": str(pkt_vv.resolve()), "isolation": "clean_room", "clean_room": True, "packet_sha256": out_ep["packet_sha256"]}],
            }), encoding="utf-8")
            (plan_dir / "reconcile" / f"{run_id}_reconcile.md").write_text(
                f"# 对账\n- **运行标识**：`{run_id}`\n- **复演包摘要**：`packet_sha256: {out_ep['packet_sha256']}`\n",
                encoding="utf-8",
            )
            replay_obj = {
                "packet_sha256": out_ep["packet_sha256"],
                "stage_verdicts": {
                    "L0_WELLFORMED": {"verdict": "consistent", "requested_paths": [], "rationale": "ok"},
                    "L1_ROOT_CONSISTENCY": {"verdict": "consistent", "requested_paths": [], "rationale": "ok"},
                    "L2_CONSTRAINT_ROLE": {"verdict": "consistent", "requested_paths": [], "rationale": "ok", "blind_assertions": {"objective_roles": {"c1": "sufficient_only"}}},
                    "L3_EMPIRICAL_EXIT": {
                        "verdict": "consistent", "requested_paths": [], "rationale": "ok",
                        "blind_assertions": {
                            "target_exogenous": True, "exit_kind": "sufficient_certificate",
                            "sufficient_certificate_kind": "exhaustive_domain",
                            "actual_state_in_reachable_domain": True, "claimed_domain_covers_effective_claim": True,
                        },
                    },
                },
            }
            rec_r2 = root / "rec_r2.json"
            rec_r2.write_text(json.dumps({
                "status": "ok", "succeeded": True, "readonly": True, "scope_verified": True, "changed_files": [],
                "isolation": "clean_room", "clean_room": True, "provider_session_id": "replayer-r2-1",
                "target": str(pkt_vv.resolve()), "ticket_id": "t_r2", "reconciliation": {"run_id": run_id},
                "result": {"content": json.dumps(replay_obj, ensure_ascii=False)},
            }, ensure_ascii=False), encoding="utf-8")
            rc_v1, out_v1 = _run_gate(
                "verify-replay", "--case", str(c_vv_child), "--packet", str(pkt_vv), "--receipt", str(rec_r2),
                "--harness-plan-dir", str(plan_dir), "--generator-session-id", "gen-r2", "--allow-probe-exec",
            )
            self.assertEqual(rc_v1, 0, out_v1)
            self.assertEqual(out_v1["current_state"], "VERIFIED_T_ASSERTED")
            self.assertEqual(out_v1["original_claim_status"], "ORIGINAL_UNSAT_DOWNGRADED_OR_REBASED")
            self.assertEqual(out_v1["effective_claim_status"], "PASSED_ALL_GATES")
            self.assertEqual(_run_gate("report", "--case", str(c_vv_child), "--require-verified")[0], 0)

            # 备份一份已升格案卷用于验证证书漂移（gate_sha256 失配）保留原判
            c_cert_drift = root / "vv_child_cert_drift.json"
            cd_doc = json.loads(c_vv_child.read_text(encoding="utf-8"))
            cd_doc["replay_certificate"]["gate_sha256"] = "0" * 64
            c_cert_drift.write_text(json.dumps(cd_doc, ensure_ascii=False, indent=2), encoding="utf-8")
            rc_cd, out_cd = _run_gate("report", "--case", str(c_cert_drift))
            self.assertEqual(rc_cd, 2, out_cd)
            self.assertEqual(out_cd["error_code"], "STALE_WITNESS_HASH")
            cd_after = json.loads(c_cert_drift.read_text(encoding="utf-8"))
            self.assertEqual(cd_after["current_state"], "STRUCTURE_PASSED")
            self.assertEqual(cd_after["original_claim_status"], "ORIGINAL_UNSAT_DOWNGRADED_OR_REBASED")
            self.assertEqual(cd_after["effective_claim_status"], "STRUCTURE_ONLY_UNVERIFIED")

            # 删除外部标志（项目内文件树哈希完全不变）-> 再次整单 verify-replay 探针重跑失败必须立即撤销旧证书！
            ext_flag.unlink()
            rc_v2, out_v2 = _run_gate(
                "verify-replay", "--case", str(c_vv_child), "--packet", str(pkt_vv), "--receipt", str(rec_r2),
                "--harness-plan-dir", str(plan_dir), "--generator-session-id", "gen-r2", "--allow-probe-exec",
            )
            self.assertEqual(rc_v2, 2, out_v2)
            self.assertEqual(out_v2["error_code"], "PROBE_EXIT_MISMATCH")
            rev_after = json.loads(c_vv_child.read_text(encoding="utf-8"))
            self.assertEqual(rev_after["replay_certificate"]["status"], "REVOKED_BY_PROBE_RERUN_FAILURE")
            self.assertEqual(rev_after["current_state"], "STRUCTURE_PASSED")
            self.assertEqual(rev_after["verification_level"], "STRUCTURE_ONLY")
            self.assertEqual(rev_after["original_claim_status"], "ORIGINAL_UNSAT_DOWNGRADED_OR_REBASED")
            self.assertEqual(rev_after["effective_claim_status"], "STRUCTURE_ONLY_UNVERIFIED")
            self.assertEqual(rev_after["replay_attempts"][-1]["outcome"], "probe_rerun_failed")
            rc_rv_after, out_rv_after = _run_gate("report", "--case", str(c_vv_child), "--require-verified")
            self.assertEqual(rc_rv_after, 2, out_rv_after)
            self.assertEqual(out_rv_after["error_code"], "UNVERIFIED_STRUCTURE_ONLY")

            # 18d (S2 #4): Lean 三层严格等价——保留名 Init.lean / 禁名 Std.lean / 扁平点号 A.B.lean / Unicode import Δ / 旁路+离线禁组合 / 两环桥节点精确 SCC / 词典序平局 / WSL 实测
            d_init = root / "lean_shadow_init"
            d_init.mkdir()
            (d_init / "Init.lean").write_text("theorem hijack : True := trivial\n", encoding="utf-8")
            (d_init / "UseInit.lean").write_text("import Init\ntheorem u : True := trivial\n", encoding="utf-8")
            rc_init, rep_init = _run_gate("check-lean", "--lean-dir", str(d_init), "--run-lean")
            self.assertEqual(rc_init, 2, rep_init)
            self.assertIn("FORBIDDEN_LOCAL_MODULE_NAME", {v["code"] for v in rep_init["violations"]})
            self.assertFalse(rep_init["lean_compiler"]["executed"])

            d_dot = root / "lean_dotted_unicode"
            d_dot.mkdir()
            (d_dot / "A.B.lean").write_text("theorem dot_t : True := trivial\n", encoding="utf-8")
            (d_dot / "UniCheck.lean").write_text("import Δ\ntheorem uni_t : True := trivial\n", encoding="utf-8")
            rc_du, rep_du = _run_gate("check-lean", "--lean-dir", str(d_dot))
            self.assertEqual(rc_du, 2, rep_du)
            du_codes = {v["code"] for v in rep_du["violations"]}
            self.assertIn("INVALID_LOCAL_MODULE_NAME", du_codes)
            self.assertIn("FORBIDDEN_IMPORT", du_codes)

            with self.assertRaises(ax_contract.GateError) as ctx_byp:
                ax_lean.audit_lean_suite(d_dot, run_lean=False, allow_static_bypass_for_kernel_test=True)
            self.assertEqual(ctx_byp.exception.code, "INVALID_STATIC_BYPASS")

            # 两环间单向桥节点 Bridge（Cyc1A <-> Cyc1B, Cyc1A -> Bridge -> Cyc2A, Cyc2A <-> Cyc2B）不被误报为环成员
            d_bridge = root / "lean_two_cycles_bridge"
            d_bridge.mkdir()
            (d_bridge / "Cyc1A.lean").write_text("import Cyc1B\nimport Bridge\ntheorem t : True := trivial\n", encoding="utf-8")
            (d_bridge / "Cyc1B.lean").write_text("import Cyc1A\ntheorem t : True := trivial\n", encoding="utf-8")
            (d_bridge / "Bridge.lean").write_text("import Cyc2A\ntheorem t : True := trivial\n", encoding="utf-8")
            (d_bridge / "Cyc2A.lean").write_text("import Cyc2B\ntheorem t : True := trivial\n", encoding="utf-8")
            (d_bridge / "Cyc2B.lean").write_text("import Cyc2A\ntheorem t : True := trivial\n", encoding="utf-8")
            rc_br, rep_br = _run_gate("check-lean", "--lean-dir", str(d_bridge))
            self.assertEqual(rc_br, 2, rep_br)
            cyc_files = {v["file"] for v in rep_br["violations"] if v["code"] == "CYCLIC_LEAN_IMPORT"}
            self.assertEqual(cyc_files, {"Cyc1A.lean", "Cyc1B.lean", "Cyc2A.lean", "Cyc2B.lean"})

            # 拓扑平局打破：Z_Root 被 B_Leaf 与 A_Leaf 共同导入 -> 严格确定性顺序 ["Z_Root", "A_Leaf", "B_Leaf"]
            d_tie = root / "lean_topo_tie"
            d_tie.mkdir()
            (d_tie / "Z_Root.lean").write_text("theorem r_ok : 1 = 1 := rfl\n", encoding="utf-8")
            (d_tie / "B_Leaf.lean").write_text("import Z_Root\ntheorem b_ok : 1 = 1 := r_ok\n", encoding="utf-8")
            (d_tie / "A_Leaf.lean").write_text("import Z_Root\ntheorem a_ok : 1 = 1 := r_ok\n", encoding="utf-8")
            rc_tie, rep_tie = _run_gate("check-lean", "--lean-dir", str(d_tie))
            self.assertEqual(rc_tie, 0, rep_tie)
            self.assertEqual(rep_tie["compile_order"], ["Z_Root", "A_Leaf", "B_Leaf"])

            # 若本机 WSL2 装有 Lean 4，同步实测 WSL 路径的拓扑平局编译、Init.lean 阻断与两环桥节点 SCC 精报
            # 预检复用 lean_gate 的发行版选择规则与单次合并探测，避免冷启动下以过短超时静默跳过 WSL 实测
            wsl_has_lean = False
            if os.name == "nt" and shutil.which("wsl"):
                wsl_distro, _ = ax_lean._select_wsl_distro()
                if wsl_distro:
                    wsl_probe = ax_lean._probe_wsl_lean_toolchain(wsl_distro)
                    wsl_has_lean = bool(wsl_probe.get("libdir"))
            if wsl_has_lean:
                rep_wsl_tie = ax_lean.audit_lean_suite(d_tie, run_lean=True, wsl_lean=True)
                self.assertTrue(rep_wsl_tie["ok"], rep_wsl_tie)
                self.assertEqual(rep_wsl_tie["compile_order"], ["Z_Root", "A_Leaf", "B_Leaf"])
                self.assertEqual([f["file"] for f in rep_wsl_tie["lean_compiler"]["files"]], ["Z_Root.lean", "A_Leaf.lean", "B_Leaf.lean"])
                rep_wsl_init = ax_lean.audit_lean_suite(d_init, run_lean=True, wsl_lean=True, allow_static_bypass_for_kernel_test=True)
                self.assertFalse(rep_wsl_init["ok"], rep_wsl_init)
                self.assertIn("FORBIDDEN_LOCAL_MODULE_NAME", {v["code"] for v in rep_wsl_init["violations"]})
                self.assertFalse(rep_wsl_init["lean_compiler"]["executed"])
                rep_wsl_br = ax_lean.audit_lean_suite(d_bridge, run_lean=True, wsl_lean=True, allow_static_bypass_for_kernel_test=True)
                self.assertFalse(rep_wsl_br["ok"], rep_wsl_br)
                wsl_cyc_files = {v["file"] for v in rep_wsl_br["violations"] if v["code"] == "CYCLIC_LEAN_IMPORT"}
                self.assertEqual(wsl_cyc_files, {"Cyc1A.lean", "Cyc1B.lean", "Cyc2A.lean", "Cyc2B.lean"})

            # R2 S2 #4: 悬空 .lean 符号链接（目标已删除）绝不可被 is_file() 静默滤过，必须触发 SYMLINK_REJECTED 硬拒
            from unittest import mock as _mock
            d_dang = root / "lean_dangling_symlink"
            d_dang.mkdir()
            (d_dang / "Clean.lean").write_text("theorem ok_c : True := trivial\n", encoding="utf-8")
            dang_link = d_dang / "Dangling.lean"
            real_symlink_created = False
            try:
                os.symlink(str(d_dang / "deleted_target.lean"), str(dang_link))
                real_symlink_created = True
            except OSError:
                real_symlink_created = False
            if real_symlink_created:
                self.assertFalse(dang_link.is_file())
                rc_dl, rep_dl = _run_gate("check-lean", "--lean-dir", str(d_dang))
                self.assertEqual(rc_dl, 2, rep_dl)
                self.assertIn("SYMLINK_REJECTED", {v["code"] for v in rep_dl["violations"]})
            else:
                # 无创建符号链接权限的 Windows 环境：模拟悬空符号链接（is_file()=False, _is_link_or_reparse()=True）确保枚举路径不滤过
                fake_dang = d_dang / "DanglingMock.lean"
                orig_glob = Path.glob
                orig_is_link = ax_lean._is_link_or_reparse
                with _mock.patch.object(Path, "glob", lambda self_p, pat: [d_dang / "Clean.lean", fake_dang] if self_p == d_dang and pat == "*.lean" else list(orig_glob(self_p, pat))), \
                     _mock.patch.object(ax_lean, "_is_link_or_reparse", lambda p: True if Path(p) == fake_dang else orig_is_link(p)):
                    rep_dl = ax_lean.audit_lean_suite(d_dang, run_lean=False)
                self.assertFalse(rep_dl["ok"], rep_dl)
                self.assertIn("SYMLINK_REJECTED", {v["code"] for v in rep_dl["violations"]})

            # R2 S2 #4: 内核返回完整且逐模块 ok=True、但 audit_returncode 非零或 krep.ok=False 时，绝不可汇总返回 passed
            mock_krep_nz = {
                "ok": False,
                "audit_returncode": 2,
                "stage": "kernel_audit",
                "compile_order": ["Clean"],
                "compile_results": {"Clean": {"file": "Clean.lean", "module": "Clean", "returncode": 0, "source_sha256": "a", "olean_sha256": "b", "stderr_tail": ""}},
                "modules": [{
                    "module": "Clean", "ok": True, "replay_ok": True, "constant_count": 1,
                    "module_imports": ["Init"], "theorems": [{"name": "ok_c", "axioms": [], "has_false_hyp": False, "trivial_true": False, "type_repr": "True"}],
                    "inductives": [], "nonempty_targets": [], "all_axioms": [],
                }],
            }
            v_nz, _, _, _, _, _ = ax_lean._evaluate_kernel_audit_modules(
                mock_krep_nz, expected_modules=["Clean"], allowed_import_modules={"Init", "Clean"},
                lean_version="Lean (version 4.36.0)", is_default_dir=False,
            )
            self.assertIn("KERNEL_AUDIT_NONZERO_EXIT", {v["code"] for v in v_nz})
            d_clean_nz = root / "lean_clean_nz"
            d_clean_nz.mkdir()
            (d_clean_nz / "Clean.lean").write_text("theorem ok_c : 1 = 1 := rfl\n", encoding="utf-8")
            with _mock.patch.object(ax_lean, "_find_lean_executable", return_value="fake_lean"), \
                 _mock.patch.object(ax_lean, "_probe_lean_version_and_libdir", return_value=("Lean (version 4.36.0)", "/fake/lib")), \
                 _mock.patch.object(ax_lean, "_run_kernel_audit_native", return_value=mock_krep_nz):
                rep_nz = ax_lean.audit_lean_suite(d_clean_nz, run_lean=True)
            self.assertFalse(rep_nz["ok"], rep_nz)
            self.assertEqual(rep_nz["lean_compiler"]["status"], "failed")
            self.assertIn("KERNEL_AUDIT_NONZERO_EXIT", {v["code"] for v in rep_nz["violations"]})

            # 18e (S2 #5): Step 0 否决逻辑精准化契约校验
            skill_md = (AXIOMS_DIR / "SKILL.md").read_text(encoding="utf-8")
            layer2_md = (AXIOMS_DIR / "references" / "layer2e-epistemology-reflexive.md").read_text(encoding="utf-8")
            self.assertIn("准许否决新支的条件是新支自身前提（共享根与新增量）推出矛盾", skill_md)
            self.assertIn("新旧两支同时失效", skill_md)
            self.assertIn("严禁将旧支增量", layer2_md)
            self.assertIn("新旧两支同时失效", layer2_md)

    def test_19_wave3_security_atomicity_and_live_lean_hardening(self) -> None:
        """Wave 3: Lean 预检与真内核反空真/对抗实测、传递依赖打包失活、原子复演、entry_hash 与非 Git 导包回归。"""
        import hashlib
        import sys as _sys
        from unittest import mock as _mock

        scripts_dir = str(AXIOMS_DIR / "scripts")
        if scripts_dir not in _sys.path:
            _sys.path.insert(0, scripts_dir)
        from _axiom_lib import case as ax_case
        from _axiom_lib import contract as ax_contract
        from _axiom_lib import lean_gate as ax_lean
        from _axiom_lib import replay as ax_replay

        with tempfile.TemporaryDirectory(prefix="axioms-wave3-") as tmp:
            root = Path(tmp).resolve()

            # 19a: 静态预检封堵 ;#eval / ;#exit / ;#reduce、@[init] / @[command_elab]（含跨行）与 NTFS 大小写保留名
            d_esc = root / "lean_static_esc"
            d_esc.mkdir()
            (d_esc / "Esc.lean").write_text(
                "def initVal : Nat := 1;#eval 1 + 1\n"
                "def x : Nat := 2;#exit\n"
                "@[\n  init\n]\ndef sneakyInit : IO Unit := pure ()\n"
                "@[command_elab myCmd] def sneakyElab : Nat := 0\n"
                "theorem ok_eq : 1 = 1 := rfl\n",
                encoding="utf-8",
            )
            r_esc = ax_lean.audit_lean_suite(d_esc, run_lean=False)
            self.assertFalse(r_esc["ok"], r_esc)
            esc_codes = {v["code"] for v in r_esc["violations"]}
            self.assertIn("FORBIDDEN_LEAN_DIRECTIVE", esc_codes)
            self.assertIn("FORBIDDEN_LEAN_ATTR", esc_codes)

            # 普通变量名含 init 不应误触发 FORBIDDEN_LEAN_ATTR
            d_clean_init = root / "lean_clean_init_var"
            d_clean_init.mkdir()
            (d_clean_init / "CleanInit.lean").write_text(
                "def init : Nat := 1\ntheorem init_eq : init = 1 := rfl\n",
                encoding="utf-8",
            )
            r_clean_init = ax_lean.audit_lean_suite(d_clean_init, run_lean=False)
            self.assertTrue(r_clean_init["ok"], r_clean_init)

            # Windows NTFS 大小写不敏感保留名劫持（init.lean / lEaN.lean）
            d_case = root / "lean_case_hijack"
            d_case.mkdir()
            (d_case / "init.lean").write_text("theorem h : 1 = 1 := rfl\n", encoding="utf-8")
            (d_case / "lEaN.lean").write_text("theorem h2 : 1 = 1 := rfl\n", encoding="utf-8")
            r_case = ax_lean.audit_lean_suite(d_case, run_lean=False)
            self.assertFalse(r_case["ok"], r_case)
            case_viols = [v for v in r_case["violations"] if v["code"] == "FORBIDDEN_LOCAL_MODULE_NAME"]
            self.assertEqual(len(case_viols), 2, case_viols)

            # 19b: 非 Git 项目内打包 .lean 与传递本地导入、out_dir 在 project_root 内防树漂移、S4 positive_inference_audit 剥离与传递依赖失活
            proj = root / "nongit_proj"
            lean_proj = proj / "lean"
            lean_proj.mkdir(parents=True)
            (proj / "solver.py").write_text("def step(x):\n    return x + 1\n", encoding="utf-8")
            (proj / "probe.py").write_text("print('WAVE3_PROBE_OK')\n", encoding="utf-8")
            (lean_proj / "BaseHelper.lean").write_text(
                "def helperVal : Nat := 2\n"
                "theorem helper_eq : helperVal = 2 := rfl\n",
                encoding="utf-8",
            )
            (lean_proj / "CertMain.lean").write_text(
                "import BaseHelper\n"
                "theorem cert_eq : helperVal + 1 = 3 := rfl\n",
                encoding="utf-8",
            )
            src_wit = [{"type": "source_anchor", "file": "solver.py", "line_start": 1, "line_end": 2, "excerpt": "return x + 1"}]
            lean_wit = [{"type": "lean_theorem", "module": "CertMain", "theorem": "cert_eq"}]
            live_probe_wit = [{
                "type": "probe_exec",
                "command": f'"{_sys.executable}" -B probe.py',
                "execute": True,
                "expected_exit_code": 0,
                "expected_output_substring": "WAVE3_PROBE_OK",
                "target_files": ["probe.py"],
            }]

            c_cae = proj / "case_cae.json"
            rc_init, _ = _run_gate("init", "--profile", "cae", "--case", str(c_cae), "--project-root", str(proj), "--subject", "Wave3Transitive", "--lean-dir", str(lean_proj))
            self.assertEqual(rc_init, 0)

            def _adv(stage: str, payload: dict, extra_args: list[str] | None = None) -> dict:
                pf = root / f"pl_{stage}.json"
                pf.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
                cmd = ["advance", "--case", str(c_cae), "--stage", stage, "--payload", str(pf), "--lean-dir", str(lean_proj)]
                if extra_args:
                    cmd.extend(extra_args)
                rc, out = _run_gate(*cmd)
                self.assertEqual(rc, 0, out)
                return out

            _adv("S0_TYPING", {
                "encoding_regime": "refined_subtype",
                "domain_guards": [{"expression": "M > 0", "status": "satisfied", "witnesses": lean_wit}],
                "witnesses": src_wit,
            })
            _adv("S1_ROOT_MEASURE", {
                "measure_checks": {
                    "shrink_limit_vs_positive_measure": {"status": "pass"},
                    "singular_measure_product": {"status": "not_applicable", "reason": "无奇异界面"},
                    "nonlinear_average_commutativity": {"status": "pass"},
                },
                "witnesses": src_wit,
            })
            _adv("S2_SYMMETRY_JUMP", {
                "symmetry_group": "galilean",
                "formulation_type": "conservative_divergence",
                "mixed_symmetry_groups": False,
                "witnesses": src_wit,
            })
            _adv("S3_CLOSURE_CONSTRAINT", {
                "closure_assumptions_explicit": True,
                "closure_witnesses": src_wit,
                "declared_constraints": [{"name": "c_dom", "prototype": "I", "objective_role": "necessary_only", "witnesses": src_wit}],
                "witnesses": src_wit,
            })
            _adv("S4_LOCAL_SPECTRAL_VV", {
                "verification": {"status": "passed"},
                "validation": {"status": "passed"},
                "residual_error_separated": True,
                "residual_error_witnesses": src_wit,
                "positive_inference_audit": {
                    "premise_observation_satisfiable": True,
                    "observation_non_idle": True,
                    "dependency_chain_free_of_H": True,
                },
                "review_exit": {
                    "exit_kind": "evolution_decoupled",
                    "target_exogenous": True,
                    "target_exogeneity_basis": "外部实跑探针",
                    "shares_representation_with_generator": False,
                    "has_external_executor": True,
                    "executor_witnesses": live_probe_wit,
                    "exit_basis_ref": "probe.py",
                    "exit_witnesses": live_probe_wit,
                },
                "witnesses": live_probe_wit,
            }, ["--allow-probe-exec"])

            # 导出包到非 Git project_root 内部子目录，验证排除前缀与 .lean/传递依赖打包及 S4 positive_inference_audit 剥离
            pkt_inside = proj / ".replay_pkt"
            rc_exp, out_exp = _run_gate("export-packet", "--case", str(c_cae), "--output-dir", str(pkt_inside))
            self.assertEqual(rc_exp, 0, out_exp)
            manifest = json.loads((pkt_inside / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest.get("excluded_packet_dir_rel_path"), ".replay_pkt")
            art_paths = {a["rel_path"]: a["kind"] for a in manifest["artifacts"]}
            self.assertEqual(art_paths.get("lean/CertMain.lean"), "lean_source")
            self.assertEqual(art_paths.get("lean/BaseHelper.lean"), "lean_source")
            # S4 盲包中必须剥离 positive_inference_audit
            s4_blind = next(st for st in manifest["blind_stages"] if st["stage"] == "S4_LOCAL_SPECTRAL_VV")
            self.assertNotIn("positive_inference_audit", s4_blind["carried_facts"])
            # 文件树哈希在导包后（manifest.json 已落盘于 proj/.replay_pkt 内）仍须严格匹配，不触发自死锁
            cur_tree = ax_replay._collect_project_file_tree_hashes(
                proj,
                excluded_rel_paths={"case_cae.json", ".case_cae.json.lock"},
                excluded_rel_prefixes={".replay_pkt"},
            )
            cur_tree_sha = hashlib.sha256(
                (json.dumps(cur_tree, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
            ).hexdigest()
            self.assertEqual(manifest["file_tree_blob_sha256"], cur_tree_sha)

            # 19c: cmd_verify_replay 工作副本原子性（中途 Lean 升级失败绝不留下半升格 BROKEN_STAGE_CHAIN）
            case_before_fail = json.loads(c_cae.read_text(encoding="utf-8"))
            # 构造第 2 条 ast_only 见证的升级失败场景：S0 原本含 1 条 ast_only CertMain，我们把 _run_lean mock 成返回缺项的审计结果
            plan_dir = root / "plan_dir"
            (plan_dir / "reconcile").mkdir(parents=True)
            tid = "tkt_wave3_atom"
            run_id = "run_wave3_atom"
            pkt_sha = manifest["packet_sha256"]
            (plan_dir / f"{tid}.json").write_text(json.dumps({
                "ticket_id": tid, "status": "APPROVED", "session_id": "gen-w3",
                "streams": [{"stream_id": "S1", "target": str(pkt_inside.resolve()), "isolation": "clean_room", "clean_room": True, "packet_sha256": pkt_sha}],
            }), encoding="utf-8")
            rec_md = plan_dir / "reconcile" / f"{run_id}_reconcile.md"
            rec_md.write_text(
                f"# 对账\n- **运行标识**：`{run_id}`\n- **复演包摘要**：`packet_sha256: {pkt_sha}`\n",
                encoding="utf-8",
            )
            verdict_payload = {
                "packet_sha256": pkt_sha,
                "stage_verdicts": {
                    "S0_TYPING": {"verdict": "consistent", "requested_paths": [], "rationale": "ok"},
                    "S1_ROOT_MEASURE": {"verdict": "consistent", "requested_paths": [], "rationale": "ok"},
                    "S2_SYMMETRY_JUMP": {"verdict": "consistent", "requested_paths": [], "rationale": "ok"},
                    "S3_CLOSURE_CONSTRAINT": {"verdict": "consistent", "requested_paths": [], "rationale": "ok", "blind_assertions": {"objective_roles": {"c_dom": "necessary_only"}}},
                    "S4_LOCAL_SPECTRAL_VV": {
                        "verdict": "consistent", "requested_paths": [], "rationale": "ok",
                        "blind_assertions": {
                            "target_exogenous": True, "exit_kind": "evolution_decoupled",
                            "sufficient_certificate_kind": None, "actual_state_in_reachable_domain": None,
                            "claimed_domain_covers_effective_claim": None,
                        },
                    },
                },
            }
            receipt_file = root / "receipt_atom.json"
            receipt_file.write_text(json.dumps({
                "status": "ok", "succeeded": True, "readonly": True, "scope_verified": True, "changed_files": [],
                "isolation": "clean_room", "clean_room": True, "provider_session_id": "rep-w3-1",
                "target": str(pkt_inside.resolve()), "ticket_id": tid,
                "engine": "codex", "model": "mock-model",
                "reconciliation": {"run_id": run_id},
                "result": {"content": json.dumps(verdict_payload, ensure_ascii=False)},
            }, ensure_ascii=False), encoding="utf-8")
            # 故意在没有 --run-lean 时调用 verify-replay -> 报 UNVERIFIED_AST_ONLY_LEAN，但原案卷摘要链完好无损
            rc_vf, out_vf = _run_gate(
                "verify-replay", "--case", str(c_cae), "--packet", str(pkt_inside),
                "--receipt", str(receipt_file), "--harness-plan-dir", str(plan_dir),
                "--generator-session-id", "gen-w3", "--allow-probe-exec",
            )
            self.assertEqual(rc_vf, 2, out_vf)
            self.assertEqual(out_vf["error_code"], "UNVERIFIED_AST_ONLY_LEAN")
            case_after_fail = json.loads(c_cae.read_text(encoding="utf-8"))
            self.assertEqual(case_after_fail["stage_records"], case_before_fail["stage_records"])
            ax_case._reconstruct_expected_next_stage(case_after_fail)

            # 再模拟 Lean 升级成功但随后探针重跑失败（或缺少 --allow-probe-exec），确认工作副本绝不半升格污染磁盘！
            import argparse as _ap
            lean_audit_real = ax_lean.audit_lean_suite(lean_proj, run_lean=False)
            mock_lean_pass = {
                **lean_audit_real,
                "ok": True,
                "kernel_theorems": {
                    "CertMain": {
                        "cert_eq": {"full_name": "CertMain.cert_eq", "axioms": [], "has_false_hyp": False, "trivial_true": False, "type_sha256": "deadbeef12345678"}
                    }
                },
                "ambiguous_short_names": {"CertMain": []},
                "lean_compiler": {"requested": True, "executed": True, "status": "passed", "files": []},
            }
            ns_mid = _ap.Namespace(
                case=str(c_cae), packet=str(pkt_inside), receipt=str(receipt_file),
                project_root="", harness_plan_dir=str(plan_dir), ticket_id="",
                generator_session_id="gen-w3", generator_model_family="",
                run_lean=True, lean_dir=str(lean_proj), lean_cmd="", wsl_lean=False,
                allow_probe_exec=False,  # Lean 升格在工作副本完成后，到 5b 缺 --allow-probe-exec 中途失败！
            )
            with _mock.patch.object(ax_replay, "audit_lean_suite", return_value=mock_lean_pass):
                with self.assertRaises(ax_contract.GateError) as ctx_mid:
                    ax_replay.cmd_verify_replay(ns_mid)
            self.assertEqual(ctx_mid.exception.code, "PROBE_RERUN_REQUIRED_FOR_VERIFIED")
            case_after_mid = json.loads(c_cae.read_text(encoding="utf-8"))
            self.assertEqual(case_after_mid["stage_records"], case_before_fail["stage_records"])
            s0_lean_w = next(w for w in case_after_mid["stage_records"]["S0_TYPING"]["witnesses"] if w.get("type") == "lean_theorem")
            self.assertEqual(s0_lean_w["verification_level"], "ast_only")
            ax_case._reconstruct_expected_next_stage(case_after_mid)

            # 修改 BaseHelper.lean 触发传递本地导入新鲜度失活！
            (lean_proj / "BaseHelper.lean").write_text(
                "def helperVal : Nat := 99\n"
                "theorem helper_eq : helperVal = 99 := rfl\n",
                encoding="utf-8",
            )
            fresh_after_dep_edit = ax_case.reconcile_case_freshness(json.loads(c_cae.read_text(encoding="utf-8")), proj)
            self.assertFalse(fresh_after_dep_edit["fresh"], fresh_after_dep_edit)
            self.assertEqual(fresh_after_dep_edit["error_code"], "STALE_WITNESS_HASH")
            self.assertTrue(any(d.get("type") == "lean_local_import" for d in fresh_after_dep_edit["drifts"]), fresh_after_dep_edit)

            # 19d: _verify_replay_attempts_chain 缺失 entry_hash 必须报 REPLAY_ATTEMPTS_TAMPERED
            tampered_doc = json.loads(c_cae.read_text(encoding="utf-8"))
            self.assertTrue(tampered_doc["replay_attempts"])
            tampered_doc["replay_attempts"][0].pop("entry_hash", None)
            with self.assertRaises(ax_contract.GateError) as ctx_tamper:
                ax_replay._verify_replay_attempts_chain(tampered_doc)
            self.assertEqual(ctx_tamper.exception.code, "REPLAY_ATTEMPTS_TAMPERED")

            # 19e: _capture_mechanical_git_diff 对中文（非 ASCII）路径启用 -c core.quotepath=false 精确排除
            git_proj = root / "git_cjk"
            git_proj.mkdir()
            if shutil.which("git"):
                subprocess.run(["git", "init"], cwd=str(git_proj), check=True, capture_output=True)
                subprocess.run(["git", "config", "user.email", "test@localhost"], cwd=str(git_proj), check=True, capture_output=True)
                subprocess.run(["git", "config", "user.name", "Test"], cwd=str(git_proj), check=True, capture_output=True)
                (git_proj / "审查单.json").write_text('{"a": 1}\n', encoding="utf-8")
                (git_proj / "core.py").write_text("x = 1\n", encoding="utf-8")
                subprocess.run(["git", "add", "."], cwd=str(git_proj), check=True, capture_output=True)
                subprocess.run(["git", "commit", "-m", "init"], cwd=str(git_proj), check=True, capture_output=True)
                head_sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=str(git_proj), text=True).strip()
                (git_proj / "审查单.json").write_text('{"a": 2}\n', encoding="utf-8")
                (git_proj / "core.py").write_text("x = 2\n", encoding="utf-8")
                diff_txt = ax_replay._capture_mechanical_git_diff(git_proj, head_sha, excluded_rel_paths={"审查单.json"})
                self.assertIsNotNone(diff_txt)
                self.assertIn("REDACTED_SELF_EVAL_DIFF_PATHS", diff_txt)
                self.assertIn("审查单.json", diff_txt.split("=== GIT DIFF FROM")[0])
                self.assertNotIn("diff --git a/审查单.json", diff_txt)
                self.assertIn("diff --git a/core.py", diff_txt)

            # 19f: _ordered_case_locks 无论传参顺序如何，按规范化路径一致排序加锁
            lock_order: list[str] = []
            from contextlib import contextmanager as _cm

            @_cm
            def _rec_lock(p: Path):
                lock_order.append(p.name)
                yield

            p_a = root / "a_case.json"
            p_b = root / "z_case.json"
            with _mock.patch.object(ax_case, "case_file_lock", _rec_lock):
                with ax_case._ordered_case_locks(p_b, p_a):
                    pass
                with ax_case._ordered_case_locks(p_a, p_b):
                    pass
            self.assertEqual(lock_order, ["a_case.json", "z_case.json", "a_case.json", "z_case.json"])

            # 19g: 本机装有真实 Lean 4 时，实测对抗校验 KernelAudit.lean(loadExts=false) 拦截 4 类危险扩展 + 非默认目录公开定理反空真
            if ax_lean._find_lean_executable():
                d_adv = root / "lean_live_adv"
                d_adv.mkdir()
                (d_adv / "Adv.lean").write_text(
                    '@[extern "lean_nat_add"] def extAdd (a b : Nat) : Nat := a + b\n'
                    "def implNat (n : Nat) : Nat := n\n"
                    "@[implemented_by implNat] def specNat (n : Nat) : Nat := n + 0\n"
                    "def fA (n : Nat) : Nat := n\n"
                    "def fB (n : Nat) : Nat := n + 0\n"
                    "@[csimp] theorem fg : @fA = @fB := by funext n; simp [fA, fB]\n"
                    "@[init] def badInit : IO Unit := pure ()\n"
                    "theorem ok_base : 1 + 1 = 2 := rfl\n",
                    encoding="utf-8",
                )
                r_adv = ax_lean.audit_lean_suite(d_adv, run_lean=True, allow_static_bypass_for_kernel_test=True)
                self.assertFalse(r_adv["ok"], r_adv)
                adv_codes = {v["code"] for v in r_adv["violations"]}
                self.assertIn("KERNEL_FORBIDDEN_EXTERN_OR_OPAQUE", adv_codes)
                self.assertIn("KERNEL_UNSAFE_OR_PARTIAL", adv_codes)
                self.assertIn("KERNEL_FORBIDDEN_INIT_OR_CSIMP", adv_codes)

                # 非默认项目目录的公开定理含 False 前件或退化为 True 结论均被真内核拦截 VACUOUS_THEOREM_SIGNATURE
                d_vac = root / "lean_live_vacuous"
                d_vac.mkdir()
                (d_vac / "VacProj.lean").write_text(
                    "theorem vac_false : False → 1 = 2 := False.elim\n"
                    "theorem vac_true : 1 = 1 → True := fun _ => trivial\n",
                    encoding="utf-8",
                )
                r_vac = ax_lean.audit_lean_suite(d_vac, run_lean=True)
                self.assertFalse(r_vac["ok"], r_vac)
                vac_viols = [v for v in r_vac["violations"] if v["code"] == "VACUOUS_THEOREM_SIGNATURE"]
                self.assertGreaterEqual(len(vac_viols), 2, r_vac["violations"])

    def test_20_wave2_3_comprehensive_hardening_and_adversarial_coverage(self) -> None:
        """全量加固与零覆盖对抗回归：状态机收紧、Lean 内核 fail-closed、跨根重定位、票据/账本防篡改与安全装包。"""
        import importlib.util
        import re as _re
        from unittest import mock as _mock

        scripts_dir = str(AXIOMS_DIR / "scripts")
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
        from _axiom_lib import contract as ax_contract
        from _axiom_lib import lean_gate as ax_lean
        from _axiom_lib import replay as ax_replay

        with tempfile.TemporaryDirectory(prefix="axioms-hardening-") as tmp:
            root = Path(tmp).resolve()
            proj = root / "proj"
            proj.mkdir()
            src_py = proj / "model.py"
            src_py.write_text("ALLOWED = {'x', 'y'}\ndef check(v):\n    return v in ALLOWED\n", encoding="utf-8")
            src_w = [{"type": "source_anchor", "file": "model.py", "line_start": 1, "line_end": 3, "excerpt": "return v in ALLOWED"}]
            live_probe = [{
                "type": "probe_exec",
                "command": f'"{sys.executable}" -B -c "import model; assert model.check(\'x\'); print(\'PROBE_OK\')"',
                "execute": True,
                "expected_exit_code": 0,
                "expected_output_substring": "PROBE_OK",
            }]

            def adv(case_path: Path, stage: str, body: dict, *extra: str) -> tuple[int, dict]:
                pf = root / f"p_{case_path.stem}_{stage}_{abs(hash(json.dumps(body, sort_keys=True))) % 100000}.json"
                pf.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
                return _run_gate("advance", "--case", str(case_path), "--stage", stage, "--payload", str(pf), *extra)

            def prep_core_to_l2(name: str, p_root: Path = proj) -> Path:
                c = root / f"{name}.json"
                self.assertEqual(_run_gate("init", "--profile", "core", "--case", str(c), "--project-root", str(p_root), "--subject", name)[0], 0)
                self.assertEqual(adv(c, "L0_WELLFORMED", {"wellformed_guards": [{"expression": "v in ALLOWED", "status": "satisfied", "witnesses": src_w}], "witnesses": src_w})[0], 0)
                self.assertEqual(adv(c, "L1_ROOT_CONSISTENCY", {"root_premises_satisfiable": True, "modules": [{"name": "m1", "status": "consistent", "witnesses": src_w}], "witnesses": src_w})[0], 0)
                return c

            def prep_cae_to_s2(name: str) -> Path:
                c = root / f"{name}.json"
                self.assertEqual(_run_gate("init", "--profile", "cae", "--case", str(c), "--project-root", str(proj), "--subject", name)[0], 0)
                rc0, out0 = adv(c, "S0_TYPING", {
                    "encoding_regime": "static_multisort",
                    "domain_guards": [{"expression": "M > 0, V >= V_min > 0", "status": "satisfied", "witnesses": src_w}],
                    "witnesses": src_w,
                })
                self.assertEqual(rc0, 0, out0)
                rc1, out1 = adv(c, "S1_ROOT_MEASURE", {
                    "measure_checks": {
                        "shrink_limit_vs_positive_measure": {"status": "pass"},
                        "singular_measure_product": {"status": "not_applicable", "reason": "有限正测度控制体"},
                        "nonlinear_average_commutativity": {"status": "pass"},
                    },
                    "witnesses": src_w,
                })
                self.assertEqual(rc1, 0, out1)
                return c

            # 1) --wsl-lean 单独传入（未带 --run-lean）必须报 INVALID_ARG
            rc_wsl_only, out_wsl_only = _run_gate("check-lean", "--profile", "core", "--wsl-lean")
            self.assertEqual(rc_wsl_only, 2, out_wsl_only)
            self.assertEqual(out_wsl_only["error_code"], "INVALID_ARG")
            c_wsl_rep = prep_core_to_l2("wsl_rep_arg")
            rc_wsl_rep, out_wsl_rep = _run_gate("report", "--case", str(c_wsl_rep), "--wsl-lean")
            self.assertEqual(rc_wsl_rep, 2, out_wsl_rep)
            self.assertEqual(out_wsl_rep["error_code"], "INVALID_ARG")

            # 2) S2 overdetermined_jump_conflict=True 锁定 HALT_ROOT_CONFLICT (OVERDETERMINED_JUMP_EXPLICIT)
            c_s2_jmp = prep_cae_to_s2("s2_jump_conflict")
            rc_jmp, out_jmp = adv(c_s2_jmp, "S2_SYMMETRY_JUMP", {
                "symmetry_group": "galilean",
                "formulation_type": "positive_measure_box",
                "mixed_symmetry_groups": False,
                "state_dim": 4,
                "independent_jump_relations": 4,
                "overdetermined_jump_conflict": True,
                "witnesses": src_w,
            })
            self.assertEqual(rc_jmp, 2, out_jmp)
            self.assertEqual(out_jmp["current_state"], "HALT_ROOT_CONFLICT")
            self.assertIn("OVERDETERMINED_JUMP_EXPLICIT", {it["code"] for it in out_jmp["structured_issues"]})

            # 3) S3: operator_sign_consistent=False 不传 entropy_sign_convention 独立报错 ENTROPY_SIGN_INCONSISTENT；旧宇称别名被拒；重复约束名被拒
            c_s3_sign = prep_cae_to_s2("s3_sign_only")
            rc2_ok, out2_ok = adv(c_s3_sign, "S2_SYMMETRY_JUMP", {
                "symmetry_group": "galilean",
                "formulation_type": "positive_measure_box",
                "mixed_symmetry_groups": False,
                "state_dim": 4,
                "independent_jump_relations": 4,
                "witnesses": src_w,
            })
            self.assertEqual(rc2_ok, 0, out2_ok)
            rc_legacy_par, out_legacy_par = adv(c_s3_sign, "S3_CLOSURE_CONSTRAINT", {
                "closure_assumptions_explicit": True,
                "closure_witnesses": src_w,
                "declared_constraints": [{"name": "c_ok", "prototype": "I", "objective_role": "necessary_only", "witnesses": src_w}],
                "mechanisms": [{"name": "adv", "parity": "even_reversible", "attached_dissipation_inequality": False}],
                "witnesses": src_w,
            })
            self.assertEqual(rc_legacy_par, 2, out_legacy_par)
            self.assertEqual(out_legacy_par["error_code"], "SCHEMA_VALUE_ERROR")

            rc_dup_s3, out_dup_s3 = adv(c_s3_sign, "S3_CLOSURE_CONSTRAINT", {
                "closure_assumptions_explicit": True,
                "closure_witnesses": src_w,
                "declared_constraints": [
                    {"name": "dup_c", "prototype": "I", "objective_role": "necessary_only", "witnesses": src_w},
                    {"name": "dup_c", "prototype": "II", "objective_role": "sufficient_only", "witnesses": src_w},
                ],
                "witnesses": src_w,
            })
            self.assertEqual(rc_dup_s3, 2, out_dup_s3)
            self.assertEqual(out_dup_s3["error_code"], "DUPLICATE_CONSTRAINT_NAME")

            rc_sign, out_sign = adv(c_s3_sign, "S3_CLOSURE_CONSTRAINT", {
                "closure_assumptions_explicit": True,
                "closure_witnesses": src_w,
                "declared_constraints": [{"name": "c_ok", "prototype": "I", "objective_role": "necessary_only", "witnesses": src_w}],
                "operator_sign_consistent": False,
                "witnesses": src_w,
            })
            self.assertEqual(rc_sign, 2, out_sign)
            self.assertEqual(out_sign["current_state"], "HALT_CLOSURE_CONFLICT")
            self.assertIn("ENTROPY_SIGN_INCONSISTENT", {it["code"] for it in out_sign["structured_issues"]})

            # 4) L2: 重复约束名 DUPLICATE_CONSTRAINT_NAME 与 MUTUALLY_EXCLUSIVE_COASSERTED 拦截
            c_l2_dup = prep_core_to_l2("l2_dup_and_mutex")
            rc_ldup, out_ldup = adv(c_l2_dup, "L2_CONSTRAINT_ROLE", {
                "decision_basis_explicit": True,
                "decision_basis_witnesses": src_w,
                "declared_constraints": [
                    {"name": "same_rule", "objective_role": "necessary_only", "witnesses": src_w},
                    {"name": "same_rule", "objective_role": "sufficient_only", "witnesses": src_w},
                ],
                "witnesses": src_w,
            })
            self.assertEqual(rc_ldup, 2, out_ldup)
            self.assertEqual(out_ldup["error_code"], "DUPLICATE_CONSTRAINT_NAME")

            rc_mutex, out_mutex = adv(c_l2_dup, "L2_CONSTRAINT_ROLE", {
                "decision_basis_explicit": True,
                "decision_basis_witnesses": src_w,
                "declared_constraints": [
                    {"name": "rule_a", "objective_role": "necessary_only", "witnesses": src_w},
                    {"name": "rule_b", "objective_role": "necessary_only", "witnesses": src_w},
                ],
                "constraint_pairs": [
                    {"constraint_a": "rule_a", "constraint_b": "rule_b", "relation": "mutually_exclusive", "co_asserted": True},
                ],
                "witnesses": src_w,
            })
            self.assertEqual(rc_mutex, 2, out_mutex)
            self.assertEqual(out_mutex["current_state"], "HALT_CLOSURE_CONFLICT")
            self.assertIn("MUTUALLY_EXCLUSIVE_COASSERTED", {it["code"] for it in out_mutex["structured_issues"]})

            # 5) L3 sufficient_certificate: actual_state_accepted=False 与 in_reachable=False 均直判 VV_FAILED 且不篡改 kind
            for bad_field, expected_code in (
                ("actual_state_accepted", "ACTUAL_STATE_NOT_ACCEPTED"),
                ("actual_state_in_reachable_domain", "ACTUAL_STATE_OUT_OF_REACHABLE_DOMAIN"),
            ):
                c_vv = prep_core_to_l2(f"vv_{bad_field}")
                self.assertEqual(adv(c_vv, "L2_CONSTRAINT_ROLE", {
                    "decision_basis_explicit": True, "decision_basis_witnesses": src_w,
                    "declared_constraints": [{"name": "r1", "objective_role": "sufficient_only", "standard_claims": ["A->T"], "witnesses": src_w}],
                    "witnesses": src_w,
                })[0], 0)
                exit_blk = {
                    "exit_kind": "sufficient_certificate",
                    "sufficient_certificate_kind": "exhaustive_domain",
                    "claimed_domain": ["x"],
                    "bridge_premise_ref": "B1",
                    "bridge_witnesses": src_w,
                    "actual_state_in_reachable_domain": True,
                    "actual_state_accepted": True,
                    "acceptance_witnesses": live_probe,
                    "target_exogenous": True,
                    "target_exogeneity_basis": "外生",
                    "shares_representation_with_generator": False,
                    "has_external_executor": True,
                    "executor_witnesses": live_probe,
                }
                exit_blk[bad_field] = False
                rc_vb, out_vb = adv(c_vv, "L3_EMPIRICAL_EXIT", {
                    "internal_verification": {"status": "passed"},
                    "external_validation": {"status": "passed"},
                    "review_exit": exit_blk,
                    "witnesses": live_probe,
                }, "--allow-probe-exec")
                self.assertEqual(rc_vb, 2, out_vb)
                self.assertEqual(out_vb["current_state"], "HALT_VV_CONFLICT")
                self.assertIn(expected_code, {it["code"] for it in out_vb["structured_issues"]})
                vb_doc = json.loads(c_vv.read_text(encoding="utf-8"))
                self.assertEqual(
                    vb_doc["stage_records"]["L3_EMPIRICAL_EXIT"]["payload"]["review_exit"]["sufficient_certificate_kind"],
                    "exhaustive_domain",
                )

            # 6) declare_undetermined 在上游见证漂移时被 STALE_WITNESS_HASH 拦截
            c_hold_drift = prep_core_to_l2("hold_drift")
            rc_h2, out_h2 = adv(c_hold_drift, "L2_CONSTRAINT_ROLE", {
                "decision_basis_explicit": False,
                "declared_constraints": [{"name": "c_hold", "objective_role": "independent", "witnesses": src_w}],
                "witnesses": src_w,
            })
            self.assertEqual(rc_h2, 2, out_h2)
            self.assertEqual(out_h2["current_state"], "HOLD_L2")
            orig_src = src_py.read_text(encoding="utf-8")
            try:
                src_py.write_text("ALLOWED = {'x', 'y', 'drifted'}\ndef check(v):\n    return v in ALLOWED\n", encoding="utf-8")
                rc_du_dr, out_du_dr = _run_gate("resolve", "--case", str(c_hold_drift), "--action", "declare_undetermined", "--rationale", "上游已漂移不应通过")
                self.assertEqual(rc_du_dr, 2, out_du_dr)
                self.assertEqual(out_du_dr["error_code"], "STALE_WITNESS_HASH")
                self.assertEqual(json.loads(c_hold_drift.read_text(encoding="utf-8"))["current_state"], "STALE_INVALIDATED")
            finally:
                src_py.write_text(orig_src, encoding="utf-8")

            # 7) feedback --target-layer 1.5 同步拦截物理词上移污染与占位/缺失 --logic-counterexample
            rc_fb_phys, out_fb_phys = _run_gate(
                "feedback", "--case", str(c_s2_jmp), "--target-layer", "1.5",
                "--violated-axiom", "1.5.二.A.1",
                "--summary", "Navier-Stokes 黏性边界层问题",
                "--rationale", "包含物理术语的非法跨层反馈",
                "--logic-counterexample", "有限域三元反模型 M={0,1,2} 满足前件但否定后件",
            )
            self.assertEqual(rc_fb_phys, 2, out_fb_phys)
            self.assertEqual(out_fb_phys["error_code"], "LAYER_UPWARD_POLLUTION")

            rc_fb_nocx, out_fb_nocx = _run_gate(
                "feedback", "--case", str(c_s2_jmp), "--target-layer", "1.5",
                "--violated-axiom", "1.5.二.A.1",
                "--summary", "纯数学直和分解反例摘要",
                "--rationale", "缺失严格逻辑反例依据",
                "--logic-counterexample", "TODO",
            )
            self.assertEqual(rc_fb_nocx, 2, out_fb_nocx)
            self.assertEqual(out_fb_nocx["error_code"], "INVALID_FEEDBACK_SCHEMA")

            rc_fb_ok, out_fb_ok = _run_gate(
                "feedback", "--case", str(c_s2_jmp), "--target-layer", "1.5",
                "--violated-axiom", "1.5.二.B.2",
                "--summary", "非凸子集投影不保唯一性的最小纯数学边界",
                "--rationale", "给出二维离散反模型",
                "--logic-counterexample", "取平面二元离散点集 {(0,0),(2,0)} 与点 (1,0)，最近点投影不唯一。",
            )
            self.assertEqual(rc_fb_ok, 0, out_fb_ok)

            # 8) L3_EMPIRICAL_EXIT non_reflexive_textual 合法退出支（无外部执行器，封顶 VERIFIED_NO_T）且在 S4 被拒
            c_txt = prep_core_to_l2("core_textual")
            self.assertEqual(adv(c_txt, "L2_CONSTRAINT_ROLE", {
                "decision_basis_explicit": True, "decision_basis_witnesses": src_w,
                "declared_constraints": [{"name": "r_txt", "objective_role": "necessary_only", "standard_claims": ["not_A->not_T"], "witnesses": src_w}],
                "witnesses": src_w,
            })[0], 0)
            rc_txt, out_txt = adv(c_txt, "L3_EMPIRICAL_EXIT", {
                "internal_verification": {"status": "passed"},
                "external_validation": {"status": "passed"},
                "review_exit": {
                    "exit_kind": "non_reflexive_textual",
                    "exit_basis_ref": "2B 纯书面技术文档核对：无运行期策略响应主体，仅核验条款定义与引用一致性",
                    "exit_witnesses": src_w,
                    "target_exogenous": True,
                    "target_exogeneity_basis": "外部一手文献与源码定义不依赖评议者主观信念",
                    "shares_representation_with_generator": False,
                    "has_external_executor": False,
                },
                "witnesses": live_probe,
            }, "--allow-probe-exec")
            self.assertEqual(rc_txt, 0, out_txt)
            self.assertEqual(out_txt["current_state"], "STRUCTURE_PASSED")
            pkt_txt = root / "pkt_txt"
            rc_ep_t, out_ep_t = _run_gate("export-packet", "--case", str(c_txt), "--output-dir", str(pkt_txt))
            self.assertEqual(rc_ep_t, 0, out_ep_t)
            plan_txt = root / "plan_txt"
            (plan_txt / "reconcile").mkdir(parents=True)
            (plan_txt / "t_txt.json").write_text(json.dumps({
                "ticket_id": "t_txt", "status": "APPROVED", "session_id": "gen-txt",
                "streams": [{"stream_id": "S1", "isolation": "clean_room", "clean_room": True, "target": str(pkt_txt.resolve()), "packet_sha256": out_ep_t["packet_sha256"]}],
            }), encoding="utf-8")
            (plan_txt / "reconcile" / "run_txt_reconcile.md").write_text(
                f"# 对账\nrun_id=run_txt\npacket_sha256={out_ep_t['packet_sha256']}\n", encoding="utf-8",
            )
            rec_txt = root / "rec_txt.json"
            rec_txt.write_text(json.dumps({
                "status": "ok", "succeeded": True, "readonly": True, "scope_verified": True, "changed_files": [],
                "isolation": "clean_room", "clean_room": True, "provider_session_id": "rep-txt-1",
                "target": str(pkt_txt.resolve()), "ticket_id": "t_txt", "reconciliation": {"run_id": "run_txt"},
                "result": {"content": json.dumps({
                    "packet_sha256": out_ep_t["packet_sha256"],
                    "stage_verdicts": {
                        "L0_WELLFORMED": {"verdict": "consistent", "requested_paths": [], "rationale": "ok"},
                        "L1_ROOT_CONSISTENCY": {"verdict": "consistent", "requested_paths": [], "rationale": "ok"},
                        "L2_CONSTRAINT_ROLE": {"verdict": "consistent", "requested_paths": [], "rationale": "ok", "blind_assertions": {"objective_roles": {"r_txt": "necessary_only"}}},
                        "L3_EMPIRICAL_EXIT": {"verdict": "consistent", "requested_paths": [], "rationale": "ok", "blind_assertions": {"target_exogenous": True, "exit_kind": "non_reflexive_textual"}},
                    },
                }, ensure_ascii=False)},
            }), encoding="utf-8")
            rc_vt, out_vt = _run_gate(
                "verify-replay", "--case", str(c_txt), "--packet", str(pkt_txt), "--receipt", str(rec_txt),
                "--harness-plan-dir", str(plan_txt), "--generator-session-id", "gen-txt", "--allow-probe-exec",
            )
            self.assertEqual(rc_vt, 0, out_vt)
            self.assertEqual(out_vt["current_state"], "VERIFIED_NO_T")
            self.assertEqual(out_vt["t_assertion_level"], "NO_T_ASSERTION")
            self.assertEqual(_run_gate("report", "--case", str(c_txt), "--require-verified")[0], 0)
            rc_vt_ta, out_vt_ta = _run_gate("report", "--case", str(c_txt), "--require-t-asserted")
            self.assertEqual(rc_vt_ta, 2, out_vt_ta)
            self.assertEqual(out_vt_ta["error_code"], "T_ASSERTION_NOT_GRANTED")

            # S4 拒绝 non_reflexive_textual
            c_s4_txt = prep_cae_to_s2("cae_reject_textual")
            rc_s2_txt, out_s2_txt = adv(c_s4_txt, "S2_SYMMETRY_JUMP", {
                "symmetry_group": "galilean",
                "formulation_type": "positive_measure_box",
                "mixed_symmetry_groups": False,
                "state_dim": 4,
                "independent_jump_relations": 4,
                "witnesses": src_w,
            })
            self.assertEqual(rc_s2_txt, 0, out_s2_txt)
            self.assertEqual(adv(c_s4_txt, "S3_CLOSURE_CONSTRAINT", {
                "closure_assumptions_explicit": True,
                "closure_witnesses": src_w,
                "declared_constraints": [{"name": "c_ok", "prototype": "I", "objective_role": "necessary_only", "witnesses": src_w}],
                "witnesses": src_w,
            })[0], 0)
            rc_s4t, out_s4t = adv(c_s4_txt, "S4_LOCAL_SPECTRAL_VV", {
                "verification": {"status": "passed"}, "validation": {"status": "passed"},
                "calibration_datasets": ["cal"], "validation_datasets": ["val"],
                "residual_error_separated": True, "residual_error_witnesses": src_w,
                "review_exit": {
                    "exit_kind": "non_reflexive_textual", "exit_basis_ref": "x", "exit_witnesses": src_w,
                    "target_exogenous": True, "target_exogeneity_basis": "外生",
                    "shares_representation_with_generator": False, "has_external_executor": False,
                },
                "witnesses": src_w,
            })
            self.assertEqual(rc_s4t, 2, out_s4t)
            self.assertEqual(out_s4t["error_code"], "SCHEMA_VALUE_ERROR")

            # 9) replay_attempts 清空/截断/bool attempt_seq + 空 case_head_digest 均被 report/advance 拦截
            txt_doc = json.loads(c_txt.read_text(encoding="utf-8"))
            self.assertEqual(txt_doc["replay_certificate"]["attempt_seq"], 1)
            self.assertEqual(txt_doc["replay_certificate"]["attempt_entry_hash"], txt_doc["replay_attempts"][-1]["entry_hash"])

            c_empty_att = root / "c_empty_att.json"
            d_empty = json.loads(c_txt.read_text(encoding="utf-8"))
            d_empty["replay_attempts"] = []
            c_empty_att.write_text(json.dumps(d_empty, ensure_ascii=False, indent=2), encoding="utf-8")
            rc_ea_rep, out_ea_rep = _run_gate("report", "--case", str(c_empty_att))
            self.assertEqual(rc_ea_rep, 2, out_ea_rep)
            self.assertEqual(out_ea_rep["error_code"], "REPLAY_ATTEMPTS_TAMPERED")
            rc_ea_adv, out_ea_adv = adv(c_empty_att, "L3_EMPIRICAL_EXIT", {"witnesses": src_w})
            self.assertEqual(rc_ea_adv, 2, out_ea_adv)
            self.assertEqual(out_ea_adv["error_code"], "REPLAY_ATTEMPTS_TAMPERED")

            c_trunc_att = root / "c_trunc_att.json"
            d_trunc = json.loads(c_txt.read_text(encoding="utf-8"))
            d_trunc["replay_certificate"]["attempt_entry_hash"] = "0" * 24
            c_trunc_att.write_text(json.dumps(d_trunc, ensure_ascii=False, indent=2), encoding="utf-8")
            rc_tr, out_tr = _run_gate("report", "--case", str(c_trunc_att))
            self.assertEqual(rc_tr, 2, out_tr)
            self.assertEqual(out_tr["error_code"], "REPLAY_ATTEMPTS_TAMPERED")

            d_bool_seq = json.loads(c_txt.read_text(encoding="utf-8"))
            d_bool_seq["replay_attempts"][0]["attempt_seq"] = True
            with self.assertRaises(ax_contract.GateError) as ctx_bool:
                ax_replay._verify_replay_attempts_chain(d_bool_seq)
            self.assertEqual(ctx_bool.exception.code, "REPLAY_ATTEMPTS_TAMPERED")

            c_empty_head = root / "c_empty_head.json"
            d_eh = json.loads(c_txt.read_text(encoding="utf-8"))
            d_eh["replay_certificate"]["case_head_digest"] = ""
            c_empty_head.write_text(json.dumps(d_eh, ensure_ascii=False, indent=2), encoding="utf-8")
            rc_eh, out_eh = _run_gate("report", "--case", str(c_empty_head))
            self.assertEqual(rc_eh, 2, out_eh)
            self.assertEqual(out_eh["error_code"], "STALE_WITNESS_HASH")
            self.assertEqual(json.loads(c_empty_head.read_text(encoding="utf-8"))["current_state"], "STRUCTURE_PASSED")

            # 10) 空 session_id 票据拒收 + 仅含短目录名 packet_dir.name 的对账表拒收
            plan_nosid = root / "plan_nosid"
            (plan_nosid / "reconcile").mkdir(parents=True)
            (plan_nosid / "t_nosid.json").write_text(json.dumps({
                "ticket_id": "t_nosid", "status": "APPROVED", "session_id": "",
                "streams": [{"stream_id": "S1", "isolation": "clean_room", "clean_room": True, "target": str(pkt_txt.resolve()), "packet_sha256": out_ep_t["packet_sha256"]}],
            }), encoding="utf-8")
            (plan_nosid / "reconcile" / "run_nosid_reconcile.md").write_text(
                f"# 对账\nrun_id=run_nosid\npacket_sha256={out_ep_t['packet_sha256']}\n", encoding="utf-8",
            )
            with self.assertRaises(ax_contract.GateError) as ctx_nosid:
                ax_replay._verify_harness_ledger_crosscheck(
                    {"reconciliation": {"run_id": "run_nosid"}, "ticket_id": "t_nosid"},
                    plan_nosid, packet_dir=pkt_txt, packet_sha=out_ep_t["packet_sha256"], generator_session_id="gen-txt",
                )
            self.assertEqual(ctx_nosid.exception.code, "REPLAY_HARNESS_LEDGER_MISMATCH")

            plan_short = root / "plan_short_name"
            (plan_short / "reconcile").mkdir(parents=True)
            (plan_short / "t_short.json").write_text(json.dumps({
                "ticket_id": "t_short", "status": "APPROVED", "session_id": "gen-txt",
                "streams": [{"stream_id": "S1", "isolation": "clean_room", "clean_room": True, "target": str(pkt_txt.resolve()), "packet_sha256": out_ep_t["packet_sha256"]}],
            }), encoding="utf-8")
            (plan_short / "reconcile" / "run_short_reconcile.md").write_text(
                f"# 对账\nrun_id=run_short\n备注仅提及短名 {pkt_txt.name} 无完整路径无摘要\n", encoding="utf-8",
            )
            with self.assertRaises(ax_contract.GateError) as ctx_short:
                ax_replay._verify_harness_ledger_crosscheck(
                    {"reconciliation": {"run_id": "run_short"}, "ticket_id": "t_short"},
                    plan_short, packet_dir=pkt_txt, packet_sha=out_ep_t["packet_sha256"], generator_session_id="gen-txt",
                )
            self.assertEqual(ctx_short.exception.code, "REPLAY_HARNESS_LEDGER_MISMATCH")

            # 11) probe_exec 重复见证去重（payload.witnesses 与 executor_witnesses 出现同一探针时不双份存盘）
            c_dedup = prep_core_to_l2("probe_dedup")
            self.assertEqual(adv(c_dedup, "L2_CONSTRAINT_ROLE", {
                "decision_basis_explicit": True, "decision_basis_witnesses": src_w,
                "declared_constraints": [{"name": "r_dd", "objective_role": "necessary_only", "standard_claims": ["not_A->not_T"], "witnesses": src_w}],
                "witnesses": src_w,
            })[0], 0)
            rc_dd, out_dd = adv(c_dedup, "L3_EMPIRICAL_EXIT", {
                "internal_verification": {"status": "passed"}, "external_validation": {"status": "passed"},
                "review_exit": {
                    "exit_kind": "evolution_decoupled", "exit_basis_ref": "解耦", "exit_witnesses": live_probe,
                    "target_exogenous": True, "target_exogeneity_basis": "外生",
                    "shares_representation_with_generator": False,
                    "has_external_executor": True, "executor_witnesses": live_probe,
                },
                "witnesses": live_probe,
            }, "--allow-probe-exec")
            self.assertEqual(rc_dd, 0, out_dd)
            dd_doc = json.loads(c_dedup.read_text(encoding="utf-8"))
            l3_probes = [w for w in dd_doc["stage_records"]["L3_EMPIRICAL_EXIT"]["witnesses"] if w.get("type") == "probe_exec"]
            self.assertEqual(len(l3_probes), 1, l3_probes)

            # 12) Lean 静态预检：protected structure 无 Nonempty 被拒 + @[simp] protected theorem 识别 + AMBIGUOUS_THEOREM_NAME + ast_gate_ok 分离
            d_prot = root / "lean_prot_test"
            d_prot.mkdir()
            (d_prot / "ProtBad.lean").write_text(
                "set_option autoImplicit false\n"
                "protected structure MissingWit where\n  x : Nat\n"
                "@[simp] protected theorem prot_thm : 1 = 1 := rfl\n",
                encoding="utf-8",
            )
            rc_pb, rep_pb = _run_gate("check-lean", "--lean-dir", str(d_prot))
            self.assertEqual(rc_pb, 2, rep_pb)
            self.assertIn("MISSING_NONEMPTY_WITNESS", {v["code"] for v in rep_pb["violations"]})
            self.assertIn("prot_thm", rep_pb["public_theorems"]["ProtBad"])

            d_amb = root / "lean_ambig"
            d_amb.mkdir()
            (d_amb / "AmbMod.lean").write_text(
                "set_option autoImplicit false\n"
                "namespace A\ntheorem dup_thm : 1 = 1 := rfl\nend A\n"
                "namespace B\ntheorem dup_thm : 2 = 2 := rfl\nend B\n",
                encoding="utf-8",
            )
            if ax_lean._find_lean_executable():
                c_amb = root / "c_amb.json"
                self.assertEqual(_run_gate("init", "--profile", "core", "--case", str(c_amb), "--project-root", str(proj), "--subject", "Amb", "--lean-dir", str(d_amb))[0], 0)
                rc_amb, out_amb = adv(c_amb, "L0_WELLFORMED", {
                    "wellformed_guards": [{"expression": "amb", "status": "satisfied", "witnesses": [{"type": "lean_theorem", "module": "AmbMod", "theorem": "dup_thm"}]}],
                    "witnesses": [{"type": "lean_theorem", "module": "AmbMod", "theorem": "dup_thm"}],
                }, "--lean-dir", str(d_amb), "--run-lean")
                self.assertEqual(rc_amb, 2, out_amb)
                self.assertEqual(out_amb["error_code"], "AMBIGUOUS_THEOREM_NAME")
                # 使用完整限定名 A.dup_thm 应精准通过真内核绑定
                rc_amb_ok, out_amb_ok = adv(c_amb, "L0_WELLFORMED", {
                    "wellformed_guards": [{"expression": "amb", "status": "satisfied", "witnesses": [{"type": "lean_theorem", "module": "AmbMod", "theorem": "A.dup_thm"}]}],
                    "witnesses": [{"type": "lean_theorem", "module": "AmbMod", "theorem": "A.dup_thm"}],
                }, "--lean-dir", str(d_amb), "--run-lean")
                self.assertEqual(rc_amb_ok, 0, out_amb_ok)

            # ast_gate_ok 与内核 ok 分离验证
            d_ast_sep = root / "lean_ast_sep"
            d_ast_sep.mkdir()
            (d_ast_sep / "SepOk.lean").write_text("set_option autoImplicit false\ntheorem ok_sep : 1 = 1 := rfl\n", encoding="utf-8")
            with _mock.patch.object(ax_lean, "_find_lean_executable", return_value="fake_lean"), \
                 _mock.patch.object(ax_lean, "_probe_lean_version_and_libdir", return_value=("Lean (version 4.36.0)", "/fake/lib")), \
                 _mock.patch.object(ax_lean, "_run_kernel_audit_native", return_value={"status": "failed", "returncode": 2, "error": "boom", "modules": []}):
                rep_sep = ax_lean.audit_lean_suite(d_ast_sep, run_lean=True)
            self.assertTrue(rep_sep["ast_gate_ok"], rep_sep)
            self.assertFalse(rep_sep["ok"], rep_sep)

            # 13) lean_theorem 跨 --project-root 重定位零误漂移（删原目录后迁至新根仍通过）+ artifact_bound_lean 正例全链与混入未编译见证拦截
            proj_a = root / "proj_reloc_a"
            (proj_a / "proofs").mkdir(parents=True)
            (proj_a / "spec_impl.py").write_text("def f(x):\n    return x + 1\n", encoding="utf-8")
            (proj_a / "proofs" / "ProjSpec.lean").write_text(
                "set_option autoImplicit false\n"
                "theorem proj_spec_holds : 2 + 2 = 4 := rfl\n",
                encoding="utf-8",
            )
            art_w = [{"type": "source_anchor", "file": "spec_impl.py", "line_start": 1, "line_end": 2, "excerpt": "return x + 1"}]
            lean_proj_wit = [{"type": "lean_theorem", "module": "ProjSpec", "theorem": "proj_spec_holds", "artifact_files": ["spec_impl.py"]}]

            c_reloc = root / "c_reloc.json"
            self.assertEqual(_run_gate("init", "--profile", "core", "--case", str(c_reloc), "--project-root", str(proj_a), "--subject", "Reloc", "--lean-dir", str(proj_a / "proofs"))[0], 0)
            self.assertEqual(adv(c_reloc, "L0_WELLFORMED", {
                "wellformed_guards": [{"expression": "spec", "status": "satisfied", "witnesses": art_w}],
                "witnesses": lean_proj_wit,
            }, "--project-root", str(proj_a), "--lean-dir", str(proj_a / "proofs"))[0], 0)
            reloc_doc = json.loads(c_reloc.read_text(encoding="utf-8"))
            lw_rec = [w for w in reloc_doc["stage_records"]["L0_WELLFORMED"]["witnesses"] if w.get("type") == "lean_theorem"][0]
            self.assertEqual(lw_rec["lean_source_locator"], "project_rel")
            self.assertEqual(lw_rec["lean_source_path"], "proofs/ProjSpec.lean")
            proj_b = root / "proj_reloc_b"
            shutil.copytree(proj_a, proj_b)
            shutil.rmtree(proj_a)
            rc_rel_rep, out_rel_rep = _run_gate("report", "--case", str(c_reloc), "--project-root", str(proj_b))
            self.assertEqual(rc_rel_rep, 0, out_rel_rep)
            self.assertEqual(out_rel_rep["freshness"], "CURRENT")

            # 若本机装有真实 Lean 4：实跑 (a) private structure 内核拦截 + KernelAudit.lean 独立非零退出码 2；(b) artifact_bound_lean 正例升格 VERIFIED_T_ASSERTED + 混入非 Lean 见证拦截
            lean_exe = ax_lean._find_lean_executable()
            if lean_exe:
                d_priv = root / "lean_priv_empty"
                d_priv.mkdir()
                (d_priv / "PrivEmpty.lean").write_text(
                    "set_option autoImplicit false\n"
                    "private structure EmptyPriv where\n  proof : False\n"
                    "theorem harmless : 1 = 1 := rfl\n",
                    encoding="utf-8",
                )
                r_priv_static = ax_lean.audit_lean_suite(d_priv, run_lean=True)
                self.assertFalse(r_priv_static["ok"], r_priv_static)
                self.assertIn("MISSING_NONEMPTY_WITNESS", {v["code"] for v in r_priv_static["violations"]})
                r_priv = ax_lean.audit_lean_suite(d_priv, run_lean=True, allow_static_bypass_for_kernel_test=True)
                self.assertFalse(r_priv["ok"], r_priv)
                priv_codes = {v["code"] for v in r_priv["violations"]}
                self.assertIn("KERNEL_MISSING_NONEMPTY_WITNESS", priv_codes)
                self.assertIn("KERNEL_AUDIT_NONZERO_EXIT", priv_codes)

                # artifact_bound_lean 混入非 Lean 见证 -> all(...) 拒绝
                c_ab_mix = root / "c_ab_mix.json"
                self.assertEqual(_run_gate("init", "--profile", "core", "--case", str(c_ab_mix), "--project-root", str(proj_b), "--subject", "ABMix", "--lean-dir", str(proj_b / "proofs"))[0], 0)
                self.assertEqual(adv(c_ab_mix, "L0_WELLFORMED", {"wellformed_guards": [{"expression": "s", "status": "satisfied", "witnesses": art_w}], "witnesses": art_w}, "--project-root", str(proj_b))[0], 0)
                self.assertEqual(adv(c_ab_mix, "L1_ROOT_CONSISTENCY", {"root_premises_satisfiable": True, "modules": [{"name": "m", "status": "consistent", "witnesses": art_w}], "witnesses": art_w}, "--project-root", str(proj_b))[0], 0)
                self.assertEqual(adv(c_ab_mix, "L2_CONSTRAINT_ROLE", {"decision_basis_explicit": True, "decision_basis_witnesses": art_w, "declared_constraints": [{"name": "r", "objective_role": "sufficient_only", "standard_claims": ["A->T"], "witnesses": art_w}], "witnesses": art_w}, "--project-root", str(proj_b))[0], 0)
                rc_mix, out_mix = adv(c_ab_mix, "L3_EMPIRICAL_EXIT", {
                    "internal_verification": {"status": "passed"}, "external_validation": {"status": "passed"},
                    "positive_inference_audit": {"premise_observation_satisfiable": True, "observation_non_idle": True, "dependency_chain_free_of_H": True},
                    "review_exit": {
                        "exit_kind": "sufficient_certificate", "sufficient_certificate_kind": "artifact_bound_lean",
                        "bridge_premise_ref": "B1", "bridge_witnesses": art_w,
                        "actual_state_in_reachable_domain": True, "actual_state_accepted": True,
                        "acceptance_witnesses": [lean_proj_wit[0], art_w[0]],
                        "target_exogenous": True, "target_exogeneity_basis": "外生",
                        "shares_representation_with_generator": False, "has_external_executor": True, "executor_witnesses": lean_proj_wit,
                    },
                    "witnesses": lean_proj_wit,
                }, "--project-root", str(proj_b), "--lean-dir", str(proj_b / "proofs"), "--run-lean")
                self.assertEqual(rc_mix, 2, out_mix)
                self.assertEqual(out_mix["current_state"], "HALT_VV_CONFLICT")
                self.assertIn("UNBOUND_META_THEOREM", {it["code"] for it in out_mix["structured_issues"]})

                # artifact_bound_lean 纯正例 -> VERIFIED_T_ASSERTED 全链升格
                c_ab_ok = root / "c_ab_ok.json"
                self.assertEqual(_run_gate("init", "--profile", "core", "--case", str(c_ab_ok), "--project-root", str(proj_b), "--subject", "ABOk", "--lean-dir", str(proj_b / "proofs"))[0], 0)
                self.assertEqual(adv(c_ab_ok, "L0_WELLFORMED", {"wellformed_guards": [{"expression": "s", "status": "satisfied", "witnesses": art_w}], "witnesses": art_w}, "--project-root", str(proj_b))[0], 0)
                self.assertEqual(adv(c_ab_ok, "L1_ROOT_CONSISTENCY", {"root_premises_satisfiable": True, "modules": [{"name": "m", "status": "consistent", "witnesses": art_w}], "witnesses": art_w}, "--project-root", str(proj_b))[0], 0)
                self.assertEqual(adv(c_ab_ok, "L2_CONSTRAINT_ROLE", {"decision_basis_explicit": True, "decision_basis_witnesses": art_w, "declared_constraints": [{"name": "r", "objective_role": "sufficient_only", "standard_claims": ["A->T"], "witnesses": art_w}], "witnesses": art_w}, "--project-root", str(proj_b))[0], 0)
                rc_ab3, out_ab3 = adv(c_ab_ok, "L3_EMPIRICAL_EXIT", {
                    "internal_verification": {"status": "passed"}, "external_validation": {"status": "passed"},
                    "positive_inference_audit": {"premise_observation_satisfiable": True, "observation_non_idle": True, "dependency_chain_free_of_H": True},
                    "review_exit": {
                        "exit_kind": "sufficient_certificate", "sufficient_certificate_kind": "artifact_bound_lean",
                        "bridge_premise_ref": "B1", "bridge_witnesses": art_w,
                        "actual_state_in_reachable_domain": True, "actual_state_accepted": True,
                        "acceptance_witnesses": lean_proj_wit,
                        "target_exogenous": True, "target_exogeneity_basis": "外生",
                        "shares_representation_with_generator": False, "has_external_executor": True, "executor_witnesses": lean_proj_wit,
                    },
                    "witnesses": lean_proj_wit,
                }, "--project-root", str(proj_b), "--lean-dir", str(proj_b / "proofs"), "--run-lean")
                self.assertEqual(rc_ab3, 0, out_ab3)
                pkt_ab = root / "pkt_ab"
                rc_ep_ab, out_ep_ab = _run_gate("export-packet", "--case", str(c_ab_ok), "--output-dir", str(pkt_ab), "--project-root", str(proj_b), "--lean-dir", str(proj_b / "proofs"))
                self.assertEqual(rc_ep_ab, 0, out_ep_ab)
                plan_ab = root / "plan_ab"
                (plan_ab / "reconcile").mkdir(parents=True)
                (plan_ab / "t_ab.json").write_text(json.dumps({
                    "ticket_id": "t_ab", "status": "APPROVED", "session_id": "gen-ab",
                    "streams": [{"stream_id": "S1", "isolation": "clean_room", "clean_room": True, "target": str(pkt_ab.resolve()), "packet_sha256": out_ep_ab["packet_sha256"]}],
                }), encoding="utf-8")
                (plan_ab / "reconcile" / "run_ab_reconcile.md").write_text(
                    f"# 对账\nrun_id=run_ab\npacket_sha256={out_ep_ab['packet_sha256']}\n", encoding="utf-8",
                )
                rec_ab = root / "rec_ab.json"
                rec_ab.write_text(json.dumps({
                    "status": "ok", "succeeded": True, "readonly": True, "scope_verified": True, "changed_files": [],
                    "isolation": "clean_room", "clean_room": True, "provider_session_id": "rep-ab-1",
                    "target": str(pkt_ab.resolve()), "ticket_id": "t_ab", "reconciliation": {"run_id": "run_ab"},
                    "result": {"content": json.dumps({
                        "packet_sha256": out_ep_ab["packet_sha256"],
                        "stage_verdicts": {
                            "L0_WELLFORMED": {"verdict": "consistent", "requested_paths": [], "rationale": "ok"},
                            "L1_ROOT_CONSISTENCY": {"verdict": "consistent", "requested_paths": [], "rationale": "ok"},
                            "L2_CONSTRAINT_ROLE": {"verdict": "consistent", "requested_paths": [], "rationale": "ok", "blind_assertions": {"objective_roles": {"r": "sufficient_only"}}},
                            "L3_EMPIRICAL_EXIT": {"verdict": "consistent", "requested_paths": [], "rationale": "ok", "blind_assertions": {
                                "target_exogenous": True, "exit_kind": "sufficient_certificate",
                                "sufficient_certificate_kind": "artifact_bound_lean", "actual_state_in_reachable_domain": True,
                            }},
                        },
                    }, ensure_ascii=False)},
                }), encoding="utf-8")
                rc_vab, out_vab = _run_gate(
                    "verify-replay", "--case", str(c_ab_ok), "--packet", str(pkt_ab), "--receipt", str(rec_ab),
                    "--project-root", str(proj_b), "--lean-dir", str(proj_b / "proofs"),
                    "--harness-plan-dir", str(plan_ab), "--generator-session-id", "gen-ab",
                )
                self.assertEqual(rc_vab, 0, out_vab)
                self.assertEqual(out_vab["current_state"], "VERIFIED_T_ASSERTED")
                self.assertEqual(_run_gate("report", "--case", str(c_ab_ok), "--project-root", str(proj_b), "--require-t-asserted")[0], 0)

            # 14) axiom_gate.py 安全装包抗 sys.path[0] 劫持 + __all__ 导出完整性 + 零内部审稿代号/口语残留
            poison_dir = root / "poison_path"
            (poison_dir / "_axiom_lib").mkdir(parents=True)
            (poison_dir / "_axiom_lib" / "__init__.py").write_text("raise RuntimeError('POISON_IMPORTED')\n", encoding="utf-8")
            (poison_dir / "_axiom_lib" / "contract.py").write_text("raise RuntimeError('POISON_CONTRACT')\n", encoding="utf-8")
            probe_code = (
                f"import importlib.util, sys; sys.path.insert(0, {str(poison_dir)!r}); "
                f"spec = importlib.util.spec_from_file_location('_ax_gate_c2', {str(GATE_SCRIPT)!r}); "
                "mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod); "
                "assert 'cmd_export_packet' in mod.__all__ and 'cmd_verify_replay' in mod.__all__; "
                "assert mod._contract_mod.get_uguard_core() is not None; "
                "print('C2_SAFE_OK')"
            )
            p_c2 = subprocess.run(
                [sys.executable, "-B", "-X", "utf8", "-c", probe_code],
                capture_output=True, text=True, encoding="utf-8", timeout=20, check=False,
            )
            self.assertEqual(p_c2.returncode, 0, p_c2.stdout + p_c2.stderr)
            self.assertIn("C2_SAFE_OK", p_c2.stdout)

            ban_pat = _re.compile(r"Opus|Astra|O-B\d|\bB0?\d+\b|\bS(?:[5-9]|1[0-2])\b|ATK-\d|\bA13\b|队列\s*B|方案\s*B|清零|脑补|洗白|刷榜|空口|借证|填表迎合|分账|盲包|冲击")
            for pyf in (GATE_SCRIPT, *(AXIOMS_DIR / "scripts" / "_axiom_lib").glob("*.py")):
                txt = pyf.read_text(encoding="utf-8")
                m_ban = ban_pat.search(txt)
                self.assertIsNone(m_ban, f"{pyf.name} 发现禁用审稿代号或口语残留: {m_ban.group(0) if m_ban else ''}")

    def test_21_adversarial_review_fixes_and_cross_os_relocation(self) -> None:
        """深度对抗回归：下划线空归纳类型内核拦截、已 VERIFIED 案卷不自毁、non_reflexive_textual 反身逃逸拦截、class/private ObjectiveRole、export-packet 越界拦截与 Windows→WSL2 实盘重定位。"""
        scripts_dir = str(AXIOMS_DIR / "scripts")
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
        from _axiom_lib import contract as ax_contract
        from _axiom_lib import evidence as ax_evidence
        from _axiom_lib import lean_gate as ax_lean

        with tempfile.TemporaryDirectory(prefix="axioms-r2-adv-") as tmp:
            root = Path(tmp).resolve()
            proj = root / "proj"
            (proj / "proofs").mkdir(parents=True)
            (proj / "spec.py").write_text("VALUE = 42\ndef ok():\n    return VALUE == 42\n", encoding="utf-8")
            (proj / "proofs" / "LocalSpec.lean").write_text(
                "set_option autoImplicit false\n"
                "theorem local_spec_ok : 21 + 21 = 42 := rfl\n",
                encoding="utf-8",
            )
            src_w = [{"type": "source_anchor", "file": "spec.py", "line_start": 1, "line_end": 3, "excerpt": "return VALUE == 42"}]
            live_probe = [{
                "type": "probe_exec",
                "command": f'"{sys.executable}" -B -c "import spec; assert spec.ok(); print(\'R2_OK\')"',
                "execute": True,
                "expected_exit_code": 0,
                "expected_output_substring": "R2_OK",
            }]

            def adv(cf: Path, st: str, body: dict, *extra: str) -> tuple[int, dict]:
                pf = root / f"p21_{cf.stem}_{st}_{abs(hash(json.dumps(body, sort_keys=True))) % 100000}.json"
                pf.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
                return _run_gate("advance", "--case", str(cf), "--stage", st, "--payload", str(pf), *extra)

            def prep_l0_l2(name: str) -> Path:
                cf = root / f"{name}.json"
                self.assertEqual(_run_gate("init", "--profile", "core", "--case", str(cf), "--project-root", str(proj), "--subject", name)[0], 0)
                self.assertEqual(adv(cf, "L0_WELLFORMED", {"wellformed_guards": [{"expression": "VALUE==42", "status": "satisfied", "witnesses": src_w}], "witnesses": src_w})[0], 0)
                self.assertEqual(adv(cf, "L1_ROOT_CONSISTENCY", {"root_premises_satisfiable": True, "modules": [{"name": "m1", "status": "consistent", "witnesses": src_w}], "witnesses": src_w})[0], 0)
                self.assertEqual(adv(cf, "L2_CONSTRAINT_ROLE", {
                    "decision_basis_explicit": True, "decision_basis_witnesses": src_w,
                    "declared_constraints": [{"name": "c1", "objective_role": "necessary_only", "standard_claims": ["not_A->not_T"], "witnesses": src_w}],
                    "witnesses": src_w,
                })[0], 0)
                return cf

            # 1) non_reflexive_textual：
            #    (a) 省略 shares_representation_with_generator/has_external_executor 且纯 source_anchor -> 可推进至 STRUCTURE_PASSED，但 verify-replay 止步 MISSING_LIVE_OR_KERNEL_WITNESS
            #    (b) 显式声明 shares_representation_with_generator=True 无执行器 -> 拦截 REFLEXIVE_SAME_REPR_LOOP（防伪装非反身逃逸）
            #    (c) 显式声明 has_external_executor=True 却缺 executor_witnesses -> 拦截 UNANCHORED_EXTERNAL_EXIT
            c_pure_txt = prep_l0_l2("pure_txt_only")
            rc_pt, out_pt = adv(c_pure_txt, "L3_EMPIRICAL_EXIT", {
                "internal_verification": {"status": "passed"},
                "external_validation": {"status": "not_executed"},
                "review_exit": {
                    "exit_kind": "non_reflexive_textual",
                    "exit_basis_ref": "纯书面规范核对，无外部代码执行器",
                    "exit_witnesses": src_w,
                    "target_exogenous": True,
                    "target_exogeneity_basis": "外部一手文本规范",
                },
                "witnesses": src_w,
            })
            self.assertEqual(rc_pt, 0, out_pt)
            self.assertEqual(out_pt["current_state"], "STRUCTURE_PASSED")
            pkt_pt = root / "pkt_pt"
            rc_ep_pt, out_ep_pt = _run_gate("export-packet", "--case", str(c_pure_txt), "--output-dir", str(pkt_pt))
            self.assertEqual(rc_ep_pt, 0, out_ep_pt)
            plan_pt = root / "plan_pt"
            (plan_pt / "reconcile").mkdir(parents=True)
            (plan_pt / "t_pt.json").write_text(json.dumps({
                "ticket_id": "t_pt", "status": "APPROVED", "session_id": "gen-pt",
                "streams": [{"stream_id": "S1", "isolation": "clean_room", "clean_room": True, "target": str(pkt_pt.resolve()), "packet_sha256": out_ep_pt["packet_sha256"]}],
            }), encoding="utf-8")
            (plan_pt / "reconcile" / "run_pt_reconcile.md").write_text(
                f"run_id=run_pt\npacket_sha256={out_ep_pt['packet_sha256']}\n", encoding="utf-8",
            )
            rec_pt = root / "rec_pt.json"
            rec_pt.write_text(json.dumps({
                "status": "ok", "succeeded": True, "readonly": True, "scope_verified": True, "changed_files": [],
                "isolation": "clean_room", "clean_room": True, "provider_session_id": "rep-pt-1",
                "target": str(pkt_pt.resolve()), "ticket_id": "t_pt", "reconciliation": {"run_id": "run_pt"},
                "result": {"content": json.dumps({
                    "packet_sha256": out_ep_pt["packet_sha256"],
                    "stage_verdicts": {
                        "L0_WELLFORMED": {"verdict": "consistent", "requested_paths": [], "rationale": "ok"},
                        "L1_ROOT_CONSISTENCY": {"verdict": "consistent", "requested_paths": [], "rationale": "ok"},
                        "L2_CONSTRAINT_ROLE": {"verdict": "consistent", "requested_paths": [], "rationale": "ok", "blind_assertions": {"objective_roles": {"c1": "necessary_only"}}},
                        "L3_EMPIRICAL_EXIT": {"verdict": "consistent", "requested_paths": [], "rationale": "ok", "blind_assertions": {"target_exogenous": True, "exit_kind": "non_reflexive_textual"}},
                    },
                }, ensure_ascii=False)},
            }), encoding="utf-8")
            rc_vpt, out_vpt = _run_gate(
                "verify-replay", "--case", str(c_pure_txt), "--packet", str(pkt_pt), "--receipt", str(rec_pt),
                "--harness-plan-dir", str(plan_pt), "--generator-session-id", "gen-pt",
            )
            self.assertEqual(rc_vpt, 2, out_vpt)
            self.assertEqual(out_vpt["error_code"], "MISSING_LIVE_OR_KERNEL_WITNESS")
            self.assertEqual(json.loads(c_pure_txt.read_text(encoding="utf-8"))["replay_attempts"][-1]["outcome"], "upgrade_gate_rejected")

            c_txt_refl = prep_l0_l2("txt_reflexive_smuggle")
            rc_tr, out_tr = adv(c_txt_refl, "L3_EMPIRICAL_EXIT", {
                "internal_verification": {"status": "passed"}, "external_validation": {"status": "not_executed"},
                "review_exit": {
                    "exit_kind": "non_reflexive_textual", "exit_basis_ref": "企图绕过反身检查", "exit_witnesses": src_w,
                    "target_exogenous": True, "target_exogeneity_basis": "外生",
                    "shares_representation_with_generator": True, "has_external_executor": False,
                },
                "witnesses": src_w,
            })
            self.assertEqual(rc_tr, 2, out_tr)
            self.assertIn("REFLEXIVE_SAME_REPR_LOOP", {it["code"] for it in out_tr["structured_issues"]})

            c_txt_unanc = prep_l0_l2("txt_unanchored_exec")
            rc_tu, out_tu = adv(c_txt_unanc, "L3_EMPIRICAL_EXIT", {
                "internal_verification": {"status": "passed"}, "external_validation": {"status": "not_executed"},
                "review_exit": {
                    "exit_kind": "non_reflexive_textual", "exit_basis_ref": "声明执行器却缺回执", "exit_witnesses": src_w,
                    "target_exogenous": True, "target_exogeneity_basis": "外生",
                    "shares_representation_with_generator": False, "has_external_executor": True,
                },
                "witnesses": src_w,
            })
            self.assertEqual(rc_tu, 2, out_tu)
            self.assertIn("UNANCHORED_EXTERNAL_EXIT", {it["code"] for it in out_tu["structured_issues"]})

            # 2) 已 VERIFIED_* 案卷面对后续单关复演、漏传 --allow-probe-exec 及 insufficient_context 绝不自毁为 REPLAY_ATTEMPTS_TAMPERED
            c_ver = prep_l0_l2("verified_no_brick")
            rc_v3, out_v3 = adv(c_ver, "L3_EMPIRICAL_EXIT", {
                "internal_verification": {"status": "passed"}, "external_validation": {"status": "passed"},
                "positive_inference_audit": {"premise_observation_satisfiable": True, "observation_non_idle": True, "dependency_chain_free_of_H": True},
                "review_exit": {
                    "exit_kind": "non_reflexive_textual", "exit_basis_ref": "带实跑校验的文本规范核对", "exit_witnesses": src_w,
                    "target_exogenous": True, "target_exogeneity_basis": "外部规范",
                },
                "witnesses": live_probe,
            }, "--allow-probe-exec")
            self.assertEqual(rc_v3, 0, out_v3)
            pkt_ver = root / "pkt_ver"
            rc_ep_v, out_ep_v = _run_gate("export-packet", "--case", str(c_ver), "--output-dir", str(pkt_ver))
            self.assertEqual(rc_ep_v, 0, out_ep_v)
            plan_ver = root / "plan_ver"
            (plan_ver / "reconcile").mkdir(parents=True)
            (plan_ver / "t_ver.json").write_text(json.dumps({
                "ticket_id": "t_ver", "status": "APPROVED", "session_id": "gen-ver",
                "streams": [{"stream_id": "S1", "isolation": "clean_room", "clean_room": True, "target": str(pkt_ver.resolve()), "packet_sha256": out_ep_v["packet_sha256"]}],
            }), encoding="utf-8")
            (plan_ver / "reconcile" / "run_ver_reconcile.md").write_text(
                f"run_id=run_ver\npacket_sha256={out_ep_v['packet_sha256']}\n", encoding="utf-8",
            )
            rec_ver = root / "rec_ver.json"
            rec_ver.write_text(json.dumps({
                "status": "ok", "succeeded": True, "readonly": True, "scope_verified": True, "changed_files": [],
                "isolation": "clean_room", "clean_room": True, "provider_session_id": "rep-ver-1",
                "target": str(pkt_ver.resolve()), "ticket_id": "t_ver", "reconciliation": {"run_id": "run_ver"},
                "result": {"content": json.dumps({
                    "packet_sha256": out_ep_v["packet_sha256"],
                    "stage_verdicts": {
                        "L0_WELLFORMED": {"verdict": "consistent", "requested_paths": [], "rationale": "ok"},
                        "L1_ROOT_CONSISTENCY": {"verdict": "consistent", "requested_paths": [], "rationale": "ok"},
                        "L2_CONSTRAINT_ROLE": {"verdict": "consistent", "requested_paths": [], "rationale": "ok", "blind_assertions": {"objective_roles": {"c1": "necessary_only"}}},
                        "L3_EMPIRICAL_EXIT": {"verdict": "consistent", "requested_paths": [], "rationale": "ok", "blind_assertions": {"target_exogenous": True, "exit_kind": "non_reflexive_textual"}},
                    },
                }, ensure_ascii=False)},
            }), encoding="utf-8")
            rc_up, out_up = _run_gate(
                "verify-replay", "--case", str(c_ver), "--packet", str(pkt_ver), "--receipt", str(rec_ver),
                "--harness-plan-dir", str(plan_ver), "--generator-session-id", "gen-ver", "--allow-probe-exec",
            )
            self.assertEqual(rc_up, 0, out_up)
            self.assertEqual(out_up["current_state"], "VERIFIED_NO_T")

            # (2a) 已 VERIFIED 案卷误漏传 --allow-probe-exec 重验 -> 报 PROBE_RERUN_REQUIRED_FOR_VERIFIED，但不破坏既有证书与尾项绑定
            rc_noflag, out_noflag = _run_gate(
                "verify-replay", "--case", str(c_ver), "--packet", str(pkt_ver), "--receipt", str(rec_ver),
                "--harness-plan-dir", str(plan_ver), "--generator-session-id", "gen-ver",
            )
            self.assertEqual(rc_noflag, 2, out_noflag)
            self.assertEqual(out_noflag["error_code"], "PROBE_RERUN_REQUIRED_FOR_VERIFIED")
            rc_rep1, out_rep1 = _run_gate("report", "--case", str(c_ver), "--require-verified")
            self.assertEqual(rc_rep1, 0, out_rep1)

            # (2b) 已 VERIFIED 案卷执行单关 consistent verify-replay -> 报 CASE_ALREADY_VERIFIED_STAGE_REPLAY_FORBIDDEN，不破坏证书
            pkt_s0 = root / "pkt_ver_l0"
            rc_ep_s0, out_ep_s0 = _run_gate("export-packet", "--case", str(c_ver), "--stage", "L0_WELLFORMED", "--output-dir", str(pkt_s0))
            self.assertEqual(rc_ep_s0, 0, out_ep_s0)
            rec_s0 = root / "rec_s0.json"
            rec_s0.write_text(json.dumps({
                "status": "ok", "succeeded": True, "readonly": True, "scope_verified": True, "changed_files": [],
                "isolation": "clean_room", "clean_room": True, "provider_session_id": "rep-s0-1",
                "target": str(pkt_s0.resolve()),
                "result": {"content": json.dumps({
                    "packet_sha256": out_ep_s0["packet_sha256"],
                    "stage_verdicts": {"L0_WELLFORMED": {"verdict": "consistent", "requested_paths": [], "rationale": "ok"}},
                })},
            }), encoding="utf-8")
            rc_s0, out_s0 = _run_gate("verify-replay", "--case", str(c_ver), "--packet", str(pkt_s0), "--receipt", str(rec_s0), "--generator-session-id", "gen-ver")
            self.assertEqual(rc_s0, 2, out_s0)
            self.assertEqual(out_s0["error_code"], "CASE_ALREADY_VERIFIED_STAGE_REPLAY_FORBIDDEN")
            self.assertEqual(_run_gate("report", "--case", str(c_ver), "--require-verified")[0], 0)

            # (2c) 已 VERIFIED 案卷重新导全包并收到 insufficient_context -> 撤销旧证书回落 STRUCTURE_PASSED，report 正常可读且无 REPLAY_ATTEMPTS_TAMPERED
            pkt_ver2 = root / "pkt_ver2"
            rc_ep_v2, out_ep_v2 = _run_gate("export-packet", "--case", str(c_ver), "--output-dir", str(pkt_ver2))
            self.assertEqual(rc_ep_v2, 0, out_ep_v2)
            (plan_ver / "t_ver2.json").write_text(json.dumps({
                "ticket_id": "t_ver2", "status": "APPROVED", "session_id": "gen-ver",
                "streams": [{"stream_id": "S1", "isolation": "clean_room", "clean_room": True, "target": str(pkt_ver2.resolve()), "packet_sha256": out_ep_v2["packet_sha256"]}],
            }), encoding="utf-8")
            (plan_ver / "reconcile" / "run_ver2_reconcile.md").write_text(
                f"run_id=run_ver2\npacket_sha256={out_ep_v2['packet_sha256']}\n", encoding="utf-8",
            )
            rec_ins = root / "rec_ins.json"
            rec_ins.write_text(json.dumps({
                "status": "ok", "succeeded": True, "readonly": True, "scope_verified": True, "changed_files": [],
                "isolation": "clean_room", "clean_room": True, "provider_session_id": "rep-ver-2",
                "target": str(pkt_ver2.resolve()), "ticket_id": "t_ver2", "reconciliation": {"run_id": "run_ver2"},
                "result": {"content": json.dumps({
                    "packet_sha256": out_ep_v2["packet_sha256"],
                    "stage_verdicts": {
                        "L0_WELLFORMED": {"verdict": "consistent", "requested_paths": [], "rationale": "ok"},
                        "L1_ROOT_CONSISTENCY": {"verdict": "consistent", "requested_paths": [], "rationale": "ok"},
                        "L2_CONSTRAINT_ROLE": {"verdict": "consistent", "requested_paths": [], "rationale": "ok"},
                        "L3_EMPIRICAL_EXIT": {"verdict": "insufficient_context", "requested_paths": ["extra.md"], "rationale": "missing extra"},
                    },
                })},
            }), encoding="utf-8")
            rc_ins, out_ins = _run_gate(
                "verify-replay", "--case", str(c_ver), "--packet", str(pkt_ver2), "--receipt", str(rec_ins),
                "--harness-plan-dir", str(plan_ver), "--generator-session-id", "gen-ver", "--allow-probe-exec",
            )
            self.assertEqual(rc_ins, 2, out_ins)
            self.assertEqual(out_ins["error_code"], "REPLAY_INSUFFICIENT_CONTEXT")
            rc_rep_after, out_rep_after = _run_gate("report", "--case", str(c_ver))
            self.assertEqual(rc_rep_after, 0, out_rep_after)
            self.assertEqual(out_rep_after["current_state"], "STRUCTURE_PASSED")
            self.assertEqual(
                json.loads(c_ver.read_text(encoding="utf-8"))["replay_certificate"]["status"],
                "REVOKED_BY_REPLAY_INSUFFICIENT_CONTEXT",
            )

            # 3) Lean 静态预检拦截 class EmptyClass；evidence.py Windows 反斜杠路径在无 rel_path 时跨 OS 提取基名；export-packet 拒绝越界 lean_source_rel_path
            d_cls = root / "lean_empty_class"
            d_cls.mkdir()
            (d_cls / "BadClass.lean").write_text(
                "set_option autoImplicit false\n"
                "class EmptyClass where\n  proof : False\n"
                "theorem ok_cls : 1 = 1 := rfl\n",
                encoding="utf-8",
            )
            rc_cls, rep_cls = _run_gate("check-lean", "--lean-dir", str(d_cls))
            self.assertEqual(rc_cls, 2, rep_cls)
            self.assertIn("MISSING_NONEMPTY_WITNESS", {v["code"] for v in rep_cls["violations"]})

            ext_lean_dir = root / "ext_lean_dir"
            ext_lean_dir.mkdir()
            (ext_lean_dir / "LegacyWin.lean").write_text("set_option autoImplicit false\ntheorem w_ok : 1 = 1 := rfl\n", encoding="utf-8")
            lp_win, sr_win = ax_evidence.resolve_lean_source_path(
                {"lean_source_path": r"D:\nonexistent\LegacyWin.lean", "lean_source_locator": "lean_dir_rel", "lean_source_rel_path": ""},
                proj, lean_dir=ext_lean_dir,
            )
            self.assertEqual(lp_win, ext_lean_dir.resolve() / "LegacyWin.lean")
            self.assertEqual(sr_win, ext_lean_dir.resolve())

            # export-packet 强制校核 resolve_lean_source_path 返回的 scope_root，杜绝绝对路径注入偷读项目外文件
            from _axiom_lib import replay as ax_replay
            outside_secret = root / "outside_secret.lean"
            outside_secret.write_text("-- secret outside project\n", encoding="utf-8")
            c_esc = root / "c_lean_escape.json"
            self.assertEqual(_run_gate("init", "--profile", "core", "--case", str(c_esc), "--project-root", str(proj), "--subject", "Esc")[0], 0)
            self.assertEqual(adv(c_esc, "L0_WELLFORMED", {
                "wellformed_guards": [{"expression": "ok", "status": "satisfied", "witnesses": src_w}],
                "witnesses": [{"type": "lean_theorem", "module": "LocalSpec", "theorem": "local_spec_ok"}],
            }, "--project-root", str(proj), "--lean-dir", str(proj / "proofs"))[0], 0)
            esc_doc = json.loads(c_esc.read_text(encoding="utf-8"))
            for w_esc in esc_doc["stage_records"]["L0_WELLFORMED"]["witnesses"]:
                if w_esc.get("type") == "lean_theorem":
                    w_esc["lean_source_locator"] = "project_rel"
                    w_esc["lean_source_path"] = str(outside_secret.resolve())
                    w_esc["lean_source_rel_path"] = str(outside_secret.resolve())
                    w_esc["lean_source_sha256"] = ""
                    w_esc["lean_source_hash_record"] = None
            ax_replay._recompute_case_stage_chain(esc_doc, ("L0_WELLFORMED",))
            c_esc.write_text(json.dumps(esc_doc, ensure_ascii=False, indent=2), encoding="utf-8")
            rc_esc, out_esc = _run_gate("export-packet", "--case", str(c_esc), "--output-dir", str(root / "pkt_esc"))
            self.assertEqual(rc_esc, 2, out_esc)
            self.assertEqual(out_esc["error_code"], "WITNESS_OUT_OF_SCOPE")

            # 4) 真内核对抗（含直接调用 KernelAudit.lean CLI）：下划线开头空结构体 _Empty 与 private structure _EmptyPriv 均被内核拦截并返回退出码 2
            lean_exe = ax_lean._find_lean_executable()
            if lean_exe:
                d_under = root / "lean_underscore_priv"
                d_under.mkdir()
                (d_under / "UnderEmpty.lean").write_text(
                    "set_option autoImplicit false\n"
                    "structure _EmptyPub where\n  proof : False\n"
                    "private structure _EmptyPriv where\n  proof : False\n"
                    "theorem ok_u : 1 = 1 := rfl\n",
                    encoding="utf-8",
                )
                r_under = ax_lean.audit_lean_suite(d_under, run_lean=True, allow_static_bypass_for_kernel_test=True)
                self.assertFalse(r_under["ok"], r_under)
                under_codes = {v["code"] for v in r_under["violations"]}
                self.assertIn("KERNEL_MISSING_NONEMPTY_WITNESS", under_codes)
                self.assertIn("KERNEL_AUDIT_NONZERO_EXIT", under_codes)
                missing_msgs = "\n".join(v["detail"] for v in r_under["violations"] if v["code"] == "KERNEL_MISSING_NONEMPTY_WITNESS")
                self.assertIn("_EmptyPub", missing_msgs)
                self.assertIn("_EmptyPriv", missing_msgs)

                # 直接独立调用 KernelAudit.lean CLI 对非法公理与空私有结构断言退出码 2 与 ok=false
                _, libdir = ax_lean._probe_lean_version_and_libdir(lean_exe=lean_exe, use_wsl=False)
                self.assertTrue(libdir)
                d_cli = root / "lean_direct_cli"
                d_cli.mkdir()
                bad_ax = d_cli / "BadAxCli.lean"
                bad_ax.write_text("set_option autoImplicit false\naxiom fake_ax : 1 = 2\n", encoding="utf-8")
                cli_env = {**os.environ, "LEAN_PATH": f"{d_cli}{os.pathsep}{libdir}"}
                c_proc = subprocess.run([lean_exe, "-o", str(d_cli / "BadAxCli.olean"), str(bad_ax)], cwd=str(d_cli), env=cli_env, capture_output=True, text=True, encoding="utf-8", timeout=60)
                self.assertEqual(c_proc.returncode, 0, c_proc.stderr)
                a_proc = subprocess.run(
                    [lean_exe, "--run", str(ax_contract._kernel_audit_driver_path()), "audit", "BadAxCli", str(bad_ax)],
                    cwd=str(d_cli), env=cli_env, capture_output=True, text=True, encoding="utf-8", timeout=60,
                )
                self.assertEqual(a_proc.returncode, 2, a_proc.stdout + a_proc.stderr)
                a_json = json.loads([ln for ln in a_proc.stdout.splitlines() if ln.strip()][-1])
                self.assertFalse(a_json["ok"])
                self.assertIn("fake_ax", a_json["axiom_decls"])

                # LogicCore 中 private inductive ObjectiveRole 被内核 ROLE_DRIFT 拦截
                d_priv_role = root / "lean_priv_role"
                d_priv_role.mkdir()
                (d_priv_role / "LogicCore.lean").write_text(
                    "set_option autoImplicit false\n"
                    "private inductive ObjectiveRole where\n"
                    "  | iff | sufficientOnly | necessaryOnly | vetoOnly | complementaryVeto | independent | negSufficient\n"
                    "private theorem objectiveRole_nonempty : Nonempty ObjectiveRole := ⟨ObjectiveRole.iff⟩\n"
                    "theorem ok_dummy : 1 = 1 := rfl\n",
                    encoding="utf-8",
                )
                r_pr = ax_lean.audit_lean_suite(d_priv_role, run_lean=True, profile="core", allow_static_bypass_for_kernel_test=True)
                self.assertFalse(r_pr["ok"], r_pr)
                self.assertIn("ROLE_DRIFT", {v["code"] for v in r_pr["violations"]})

            # 5) 真实跨 OS（Windows 写单 → WSL2 挂载运行 report --project-root）lean_theorem（含 project_rel + builtin_lean）零误漂移往返
            if os.name == "nt" and shutil.which("wsl"):
                wsl_check = subprocess.run(
                    ["wsl", "--", "python3", "--version"],
                    capture_output=True, text=True, encoding="utf-8", timeout=15, check=False,
                )
                if wsl_check.returncode == 0:
                    c_xos = root / "cross_os_case.json"
                    self.assertEqual(_run_gate("init", "--profile", "core", "--case", str(c_xos), "--project-root", str(proj), "--subject", "CrossOS")[0], 0)
                    # 同时测试 project_rel（项目内 proofs/LocalSpec.lean）与 builtin_lean（内置 LogicCore.lean）
                    rc_x0, out_x0 = adv(c_xos, "L0_WELLFORMED", {
                        "wellformed_guards": [{"expression": "local_spec", "status": "satisfied", "witnesses": src_w}],
                        "witnesses": [{"type": "lean_theorem", "module": "LocalSpec", "theorem": "local_spec_ok", "artifact_files": ["spec.py"]}],
                    }, "--project-root", str(proj), "--lean-dir", str(proj / "proofs"))
                    self.assertEqual(rc_x0, 0, out_x0)
                    rc_x1, out_x1 = adv(c_xos, "L1_ROOT_CONSISTENCY", {
                        "root_premises_satisfiable": True,
                        "modules": [{"name": "m1", "status": "consistent", "witnesses": src_w}],
                        "witnesses": [{"type": "lean_theorem", "module": "LogicCore", "theorem": "semantic_trichotomy_exhaustive"}],
                    }, "--project-root", str(proj))
                    self.assertEqual(rc_x1, 0, out_x1)

                    wsl_gate = ax_lean._to_wsl_path(GATE_SCRIPT)
                    wsl_case = ax_lean._to_wsl_path(c_xos)
                    wsl_proj = ax_lean._to_wsl_path(proj)
                    p_wsl = subprocess.run(
                        ["wsl", "--", "python3", "-B", "-X", "utf8", wsl_gate, "report", "--case", wsl_case, "--project-root", wsl_proj],
                        capture_output=True, text=True, encoding="utf-8", timeout=60, check=False,
                    )
                    self.assertEqual(p_wsl.returncode, 0, p_wsl.stdout + "\n" + p_wsl.stderr)
                    wsl_rep = json.loads(p_wsl.stdout)
                    self.assertTrue(wsl_rep["ok"], wsl_rep)
                    self.assertEqual(wsl_rep["freshness"], "CURRENT")

    def test_22_five_model_final_audit_hardening(self) -> None:
        """五模型交叉终检阻断项全覆盖回归：Lean 内核/定义锁/前置选项、uguard_core 哈希纳入、尾链强绑、防泄漏、账本防前缀碰撞与回撤防降级。"""
        import hashlib
        from unittest import mock

        scripts_dir = str(GATE_SCRIPT.parent)
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
        from _axiom_lib import (
            case as ax_case,
            contract as ax_contract,
            evidence as ax_evidence,
            lean_gate as ax_lean,
            replay as ax_replay,
        )

        with tempfile.TemporaryDirectory(prefix="axioms-v32-final-") as tmp:
            root = Path(tmp).resolve()
            proj = root / "proj"
            proj.mkdir()
            spec_py = proj / "spec.py"
            spec_py.write_text("ALLOWED = {'a', 'b'}\ndef ok(x):\n    return x in ALLOWED\n", encoding="utf-8")
            src_w = [{"type": "source_anchor", "file": "spec.py", "line_start": 1, "line_end": 3, "excerpt": "ALLOWED = {'a', 'b'}"}]

            # 1) contract.compute_gate_code_sha256() 纳入实际加载的 uguard_core.py
            base_code_sha = ax_contract.compute_gate_code_sha256()
            fake_uc = root / "fake_uguard_core.py"
            fake_uc.write_text("# modified uguard_core\n", encoding="utf-8")
            with mock.patch.object(ax_contract, "_UGUARD_CORE_PATH", fake_uc):
                alt_code_sha = ax_contract.compute_gate_code_sha256()
            self.assertNotEqual(base_code_sha, alt_code_sha)

            # 2) Lean 静态预检拒绝后置 set_option autoImplicit false（位于首个正式声明之后）
            d_late_opt = root / "lean_late_opt"
            d_late_opt.mkdir()
            (d_late_opt / "LateOpt.lean").write_text(
                "theorem bad_implicit : x = x := rfl\n"
                "set_option autoImplicit false\n",
                encoding="utf-8",
            )
            r_late = ax_lean.audit_lean_suite(d_late_opt, run_lean=False)
            self.assertFalse(r_late["ok"], r_late)
            self.assertIn("LATE_AUTO_IMPLICIT_OPTION", {v["code"] for v in r_late["violations"]})

            # 3) 真内核回归（存在 lean 时运行）：空批次退 2、Not True/id True、公开下划线空真定理、带索引归纳类型、定义体退化黄金锁
            lean_exe = ax_lean._find_lean_executable()
            if lean_exe:
                _, libdir = ax_lean._probe_lean_version_and_libdir(lean_exe=lean_exe, use_wsl=False)
                self.assertTrue(libdir)
                drv = str(ax_contract._kernel_audit_driver_path())
                empty_env = {**os.environ, "LEAN_PATH": f"{root}{os.pathsep}{libdir}"}
                for subcmd in ("header-batch", "audit-batch"):
                    p_empty = subprocess.run(
                        [lean_exe, "--run", drv, subcmd],
                        cwd=str(root), env=empty_env, capture_output=True, text=True, encoding="utf-8", timeout=60,
                    )
                    self.assertEqual(p_empty.returncode, 2, p_empty.stdout + p_empty.stderr)
                    self.assertFalse(json.loads([ln for ln in p_empty.stdout.splitlines() if ln.strip()][-1])["ok"])

                # Not True / id True / 公开下划线定理 _vacuous_bad / 带索引归纳类型
                d_kern = root / "lean_kern_edges"
                d_kern.mkdir()
                (d_kern / "KernEdges.lean").write_text(
                    "set_option autoImplicit false\n"
                    "theorem bad_not_true (h : Not True) : 1 = 2 := False.elim (h trivial)\n"
                    "theorem bad_id_true : id True := trivial\n"
                    "theorem _vacuous_bad : True := trivial\n"
                    "inductive IdxBox : Nat → Type where\n"
                    "  | mk : IdxBox 0\n"
                    "theorem idxBox_nonempty : Nonempty (IdxBox 0) := ⟨IdxBox.mk⟩\n",
                    encoding="utf-8",
                )
                r_ke = ax_lean.audit_lean_suite(d_kern, run_lean=True, allow_static_bypass_for_kernel_test=True)
                self.assertFalse(r_ke["ok"], r_ke)
                ke_codes = {v["code"] for v in r_ke["violations"]}
                self.assertIn("VACUOUS_THEOREM_SIGNATURE", ke_codes)
                self.assertIn("INDEXED_INDUCTIVE_UNVERIFIED", ke_codes)
                vac_msgs = "\n".join(v["detail"] for v in r_ke["violations"] if v["code"] == "VACUOUS_THEOREM_SIGNATURE")
                self.assertIn("bad_not_true", vac_msgs)
                self.assertIn("bad_id_true", vac_msgs)
                self.assertIn("_vacuous_bad", vac_msgs)

                # 内置骨架定义体退化（保持全部定理签名不变但篡改 def/abbrev 定义体）必须触发 GOLDEN_DEFINITION_MISMATCH
                d_defn_deg = root / "lean_defn_deg"
                d_defn_deg.mkdir()
                for mod_name in ax_contract.CORE_LEAN_MODULES:
                    orig_txt = (LEAN_DIR / f"{mod_name}.lean").read_text(encoding="utf-8")
                    txt = orig_txt
                    if mod_name == "LogicCore":
                        txt = txt.replace(
                            "abbrev Satisfiable {M : Type u} (Γ : Theory M) : Prop := ∃ m : M, Γ m",
                            "abbrev Satisfiable {M : Type u} (Γ : Theory M) : Prop := ∃ m : M, (fun x : Prop => x) (Γ m)",
                            1,
                        )
                        self.assertNotEqual(txt, orig_txt, "LogicCore.lean 定义体替换未命中")
                    (d_defn_deg / f"{mod_name}.lean").write_text(txt, encoding="utf-8")
                r_deg = ax_lean.audit_lean_suite(d_defn_deg, run_lean=True, profile="cae")
                self.assertFalse(r_deg["ok"], r_deg)
                self.assertIn("GOLDEN_DEFINITION_MISMATCH", {v["code"] for v in r_deg["violations"]})

            # 4) evidence.resolve_lean_source_path 跨平台反斜杠归一化、绝对/UNC 拒绝与空 lpath 回落
            ext_ld = root / "ext_ld"
            (ext_ld / "sub").mkdir(parents=True)
            (ext_ld / "sub" / "Foo.lean").write_text("set_option autoImplicit false\ntheorem ok : 1 = 1 := rfl\n", encoding="utf-8")
            lp_bs, sr_bs = ax_evidence.resolve_lean_source_path(
                {"lean_source_path": "", "lean_source_locator": "lean_dir_rel", "lean_source_rel_path": r"sub\Foo.lean"},
                proj, lean_dir=ext_ld,
            )
            self.assertEqual(lp_bs, ext_ld.resolve() / "sub" / "Foo.lean")
            self.assertEqual(sr_bs, ext_ld.resolve())
            for bad_rel in ("\\\\" + r"wsl$\Ubuntu\etc\passwd", r"C:relative\bad.lean", "/etc/passwd"):
                with self.assertRaises(ax_contract.GateError) as ctx_bad:
                    ax_evidence.resolve_lean_source_path(
                        {"lean_source_path": "", "lean_source_locator": "project_rel", "lean_source_rel_path": bad_rel},
                        proj,
                    )
                self.assertEqual(ctx_bad.exception.code, "WITNESS_OUT_OF_SCOPE")

            # 5) replay._strip_dot_slash 不误删点文件前导点号
            self.assertEqual(ax_replay._strip_dot_slash("./.case.json.lock"), ".case.json.lock")
            self.assertEqual(ax_replay._strip_dot_slash(".case.json.lock"), ".case.json.lock")

            # 6) export-packet --include-path 拒收案卷本体与含自评字段的 JSON
            c_leak = proj / "case_in_proj.json"
            self.assertEqual(_run_gate("init", "--profile", "core", "--case", str(c_leak), "--project-root", str(proj), "--subject", "Leak")[0], 0)
            p_l0 = root / "p_l0.json"
            p_l0.write_text(json.dumps({
                "wellformed_guards": [{"expression": "ok", "status": "satisfied", "witnesses": src_w}],
                "witnesses": src_w,
            }), encoding="utf-8")
            self.assertEqual(_run_gate("advance", "--case", str(c_leak), "--stage", "L0_WELLFORMED", "--payload", str(p_l0))[0], 0)
            rc_inc_case, out_inc_case = _run_gate(
                "export-packet", "--case", str(c_leak), "--output-dir", str(root / "pkt_inc1"),
                "--include-path", "case_in_proj.json",
            )
            self.assertEqual(rc_inc_case, 2, out_inc_case)
            self.assertEqual(out_inc_case["error_code"], "PACKET_SELF_EVAL_LEAK_FORBIDDEN")
            self_eval_json = proj / "leaked_payload.json"
            self_eval_json.write_text(json.dumps({"root_premises_satisfiable": True}), encoding="utf-8")
            rc_inc_eval, out_inc_eval = _run_gate(
                "export-packet", "--case", str(c_leak), "--output-dir", str(root / "pkt_inc2"),
                "--include-path", "leaked_payload.json",
            )
            self.assertEqual(rc_inc_eval, 2, out_inc_eval)
            self.assertEqual(out_inc_eval["error_code"], "PACKET_SELF_EVAL_LEAK_FORBIDDEN")

            # 7) _verify_harness_ledger_crosscheck 防路径前缀碰撞、空/占位 session_id、非字典字段、失败对账表与裸占位锚点
            plan_dir = root / "plan_dir"
            rec_dir = plan_dir / "reconcile"
            rec_dir.mkdir(parents=True)
            pkt_dir = root / "pkt"
            pkt_other = root / "pkt_other"
            pkt_dir.mkdir()
            pkt_other.mkdir()
            pkt_sha = "a" * 64
            tid_ok = "1" * 32
            rid_ok = "2" * 32
            (plan_dir / f"{tid_ok}.json").write_text(json.dumps({
                "status": "APPROVED",
                "session_id": "sess-real-1",
                "streams": [{"isolation": "clean_room", "target": str(pkt_dir), "packet_sha256": pkt_sha}],
            }), encoding="utf-8")
            # 7a: 对账文件目标为 pkt_other（前缀碰撞 pkt）必须拒收
            (rec_dir / f"{rid_ok}_reconcile.md").write_text(
                f"# 对账\n- 目标：`{pkt_other}`\n- 状态：ok\n", encoding="utf-8",
            )
            with self.assertRaises(ax_contract.GateError) as ctx_pfx:
                ax_replay._verify_harness_ledger_crosscheck(
                    {"ticket_id": tid_ok, "run_id": rid_ok, "target": str(pkt_dir), "invocation": "not_a_dict", "reconciliation": "bad"},
                    plan_dir, packet_dir=pkt_dir, packet_sha=pkt_sha, generator_session_id="sess-real-1",
                )
            self.assertEqual(ctx_pfx.exception.code, "REPLAY_HARNESS_LEDGER_MISMATCH")

            # 7b: 失败对账表（含“失败流 1”）即使含 packet_sha 也必须拒收
            (rec_dir / f"{rid_ok}_reconcile.md").write_text(
                f"# 对账\n- packet_sha256: {pkt_sha}\n- 失败流 1 路\n", encoding="utf-8",
            )
            with self.assertRaises(ax_contract.GateError) as ctx_failrec:
                ax_replay._verify_harness_ledger_crosscheck(
                    {"ticket_id": tid_ok, "run_id": rid_ok, "target": str(pkt_dir)},
                    plan_dir, packet_dir=pkt_dir, packet_sha=pkt_sha, generator_session_id="sess-real-1",
                )
            self.assertEqual(ctx_failrec.exception.code, "REPLAY_HARNESS_LEDGER_MISMATCH")

            # 7c: unknown_session 占位票据必须拒收
            tid_unk = "3" * 32
            (plan_dir / f"{tid_unk}.json").write_text(json.dumps({
                "status": "APPROVED",
                "session_id": "unknown_session",
                "streams": [{"isolation": "clean_room", "target": str(pkt_dir), "packet_sha256": pkt_sha}],
            }), encoding="utf-8")
            self.assertFalse(ax_replay._ticket_matches_packet(
                json.loads((plan_dir / f"{tid_unk}.json").read_text(encoding="utf-8")),
                pkt_dir, pkt_sha,
            ))

            # 8) _verify_replay_attempts_chain 强绑全单 mode、artifacts_union_sha256、packet_fitting_suspected 与 ledger_check
            good_attempt = {
                "index": 1,
                "prev_entry_hash": "GENESIS",
                "packet_sha256": pkt_sha,
                "case_head_digest": "b" * 64,
                "verdict": "consistent",
                "mode": "single_stage",
                "packet_fitting_suspected": False,
                "artifacts_union_sha256": "c" * 64,
                "replayer_session_id": "rep-1",
                "ledger_check": {"ticket_verified": True, "reconcile_verified": True},
            }
            good_attempt["entry_hash"] = ax_contract.canonical_json_sha256({k: v for k, v in good_attempt.items() if k != "entry_hash"})
            fake_case_tail = {
                "replay_attempts": [good_attempt],
                "replay_certificate": {
                    "status": "REPLAY_VERIFIED",
                    "mode": "full_case",
                    "packet_sha256": pkt_sha,
                    "case_head_digest": "b" * 64,
                    "packet_fitting_suspected": False,
                    "artifacts_union_sha256": "c" * 64,
                    "replayer_session_id": "rep-1",
                    "ledger_check": {"ticket_verified": True, "reconcile_verified": True},
                    "attempt_entry_hash": good_attempt["entry_hash"],
                },
            }
            with self.assertRaises(ax_contract.GateError) as ctx_tail:
                ax_case._verify_replay_attempts_chain(fake_case_tail)
            self.assertEqual(ctx_tail.exception.code, "REPLAY_ATTEMPTS_TAMPERED")

            # 9) declare_undetermined 与 report 均校验 structured_issues 与 stage_digest 前驱链
            c_hold = root / "c_hold_tamper.json"
            self.assertEqual(_run_gate("init", "--profile", "core", "--case", str(c_hold), "--project-root", str(proj), "--subject", "Hold")[0], 0)
            self.assertEqual(_run_gate("advance", "--case", str(c_hold), "--stage", "L0_WELLFORMED", "--payload", str(p_l0))[0], 0)
            p_l1 = root / "p_l1.json"
            p_l1.write_text(json.dumps({
                "root_premises_satisfiable": True,
                "modules": [{"name": "m1", "status": "consistent", "witnesses": src_w}],
                "witnesses": src_w,
            }), encoding="utf-8")
            self.assertEqual(_run_gate("advance", "--case", str(c_hold), "--stage", "L1_ROOT_CONSISTENCY", "--payload", str(p_l1))[0], 0)
            p_l2_hold = root / "p_l2_hold.json"
            p_l2_hold.write_text(json.dumps({
                "decision_basis_explicit": False,
                "declared_constraints": [{
                    "name": "c_hold",
                    "objective_role": "necessary_only",
                    "standard_claims": ["not_A->not_T"],
                    "witnesses": src_w,
                }],
                "witnesses": src_w,
            }), encoding="utf-8")
            rc_h2, out_h2 = _run_gate("advance", "--case", str(c_hold), "--stage", "L2_CONSTRAINT_ROLE", "--payload", str(p_l2_hold))
            self.assertEqual(rc_h2, 2, out_h2)
            self.assertEqual(out_h2["current_state"], "HOLD_L2")
            # 篡改 structured_issues 不更新 digest -> declare_undetermined 与 report 均报 BROKEN_STAGE_CHAIN
            hdoc = json.loads(c_hold.read_text(encoding="utf-8"))
            hdoc["stage_records"]["L2_CONSTRAINT_ROLE"]["structured_issues"] = [
                {"code": "MISSING_CLOSURE_BASIS", "kind": "UNDETERMINED", "detail": "tampered"},
            ]
            c_hold.write_text(json.dumps(hdoc, ensure_ascii=False, indent=2), encoding="utf-8")
            rc_du, out_du = _run_gate("resolve", "--case", str(c_hold), "--action", "declare_undetermined", "--rationale", "tamper test")
            self.assertEqual(rc_du, 2, out_du)
            self.assertEqual(out_du["error_code"], "BROKEN_STAGE_CHAIN")
            rc_rpt, out_rpt = _run_gate("report", "--case", str(c_hold))
            self.assertEqual(rc_rpt, 2, out_rpt)
            self.assertEqual(out_rpt["error_code"], "BROKEN_STAGE_CHAIN")

            # 10) feedback 脱敏拦 WSL UNC、CGNAT 共享地址段、链路本地地址段与大小写不敏感评估集名
            c_fb = root / "c_fb.json"
            self.assertEqual(_run_gate("init", "--profile", "core", "--case", str(c_fb), "--project-root", str(proj), "--subject", "Fb")[0], 0)
            cgnat_ip = ".".join(("100", "64", "12", "34"))
            link_local_ip = ".".join(("169", "254", "169", "254"))
            for bad_summary in (
                r"路径 //wsl$/Ubuntu/home/alice/work 失败",
                f"内网节点 {cgnat_ip} 超时",
                f"元数据地址 {link_local_ip} 不可达",
            ):
                rc_fb, out_fb = _run_gate(
                    "feedback", "--case", str(c_fb), "--target-layer", "2",
                    "--violated-axiom", "2B.1", "--summary", bad_summary, "--rationale", "audit",
                )
                self.assertEqual(rc_fb, 2, (bad_summary, out_fb))
                self.assertEqual(out_fb["error_code"], "FEEDBACK_SENSITIVE_PATH_LEAK")
            # 注入小写评估集标识，验证 feedback 大写写法仍触发 FEEDBACK_EVAL_DATASET_LEAK
            fb_doc = json.loads(c_fb.read_text(encoding="utf-8"))
            fb_doc["stage_records"]["L3_EMPIRICAL_EXIT"] = {"meta": {"validation_datasets": ["heldout_bench_alpha"]}}
            c_fb.write_text(json.dumps(fb_doc, ensure_ascii=False, indent=2), encoding="utf-8")
            rc_fbe, out_fbe = _run_gate(
                "feedback", "--case", str(c_fb), "--target-layer", "2",
                "--violated-axiom", "2B.1", "--summary", "在 HELDOUT_BENCH_ALPHA 上发现冲突", "--rationale", "audit",
            )
            self.assertEqual(rc_fbe, 2, out_fbe)
            self.assertEqual(out_fbe["error_code"], "FEEDBACK_EVAL_DATASET_LEAK")

            # 11) install._extra_mirror_files 缺失 uguard_core.py 单源必须显式报错
            if str(REPO_ROOT) not in sys.path:
                sys.path.insert(0, str(REPO_ROOT))
            import install as install_mod
            fake_axioms_tpl = root / "missing_tpl" / "skills" / "cae-axioms"
            (fake_axioms_tpl / "scripts" / "_axiom_lib").mkdir(parents=True)
            with self.assertRaises(FileNotFoundError):
                install_mod._extra_mirror_files(fake_axioms_tpl)


if __name__ == "__main__":
    unittest.main(verbosity=2)
