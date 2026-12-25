# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""Lean 4.36.0 内核声明与案例见证扇区登记表、注释剥离器及公开定理与结构体字段扫描模块。"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

try:
    from runtime.l0_core import core
except ModuleNotFoundError as _exc:
    if not (_exc.name == "runtime" or (_exc.name or "").startswith("runtime.")):
        raise
    import core  # type: ignore[no-redef]

_LEAN_MOD_ONLY_RE = re.compile(r"^\s*(private|protected)\s*$")
_LEAN_DECL_RE = re.compile(
    r"^\s*(?:(private|protected)\s+)?(theorem|lemma)\s+([A-Za-z_][A-Za-z0-9_'.]*)(?=\s|[:(\[{]|$)"
)
_LEAN_NS_RE = re.compile(r"^\s*namespace\s+([A-Za-z_][A-Za-z0-9_'.]*)(?=\s|$)")
_LEAN_SEC_RE = re.compile(r"^\s*section(?:\s+([A-Za-z_][A-Za-z0-9_'.]*))?\s*$")
_LEAN_END_RE = re.compile(r"^\s*end(?:\s+([A-Za-z_][A-Za-z0-9_'.]*))?\s*$")

# CoreSignatures.lean 全量公开声明的结构扇区归属登记表（供内核常量无环、根逻辑零算术载体与物理防倒灌核查）
CORE_DECL_FACETS: dict[str, str] = {
    # logic_identifiability：数理逻辑、语义三态、爆炸原理、商映射可辨识、七分角色与载体勘误（零 Int、Nat、Bool 与机器载体）
    "CaeAxioms.Core.LogicTwoPoint": "logic_identifiability",
    "CaeAxioms.Core.logicTwoPoint_nonempty": "logic_identifiability",
    "CaeAxioms.Core.logicTwoPoint_left_ne_right": "logic_identifiability",
    "CaeAxioms.Core.Theory": "logic_identifiability",
    "CaeAxioms.Core.Predicate": "logic_identifiability",
    "CaeAxioms.Core.BinaryRel": "logic_identifiability",
    "CaeAxioms.Core.IsMapping": "logic_identifiability",
    "CaeAxioms.Core.Subset": "logic_identifiability",
    "CaeAxioms.Core.Disjoint": "logic_identifiability",
    "CaeAxioms.Core.DisjointUnion": "logic_identifiability",
    "CaeAxioms.Core.Injective": "logic_identifiability",
    "CaeAxioms.Core.Entails": "logic_identifiability",
    "CaeAxioms.Core.Satisfiable": "logic_identifiability",
    "CaeAxioms.Core.Unsat": "logic_identifiability",
    "CaeAxioms.Core.WithProp": "logic_identifiability",
    "CaeAxioms.Core.forall_domain_antitone": "logic_identifiability",
    "CaeAxioms.Core.forall_domain_overreach_counterexample": "logic_identifiability",
    "CaeAxioms.Core.empty_domain_forall_not_entails_exists": "logic_identifiability",
    "CaeAxioms.Core.exists_forall_implies_forall_exists": "logic_identifiability",
    "CaeAxioms.Core.forall_exists_not_implies_exists_forall_witness": "logic_identifiability",
    "CaeAxioms.Core.SemanticallyDetermined": "logic_identifiability",
    "CaeAxioms.Core.SemanticallyUndetermined": "logic_identifiability",
    "CaeAxioms.Core.semantic_trichotomy_exhaustive": "logic_identifiability",
    "CaeAxioms.Core.semantic_trichotomy_disjoint": "logic_identifiability",
    "CaeAxioms.Core.open_variable_undetermined_witness": "logic_identifiability",
    "CaeAxioms.Core.conjunction_contrapositive": "logic_identifiability",
    "CaeAxioms.Core.subordinate_conjunction_refutation_scope": "logic_identifiability",
    "CaeAxioms.Core.incompatible_hypotheses_explode": "logic_identifiability",
    "CaeAxioms.Core.subordinate_realization_failure_preserves_upper": "logic_identifiability",
    "CaeAxioms.Core.subordinate_failure_not_refutes_upper_witness": "logic_identifiability",
    "CaeAxioms.Core.subordinate_consequence_not_establishes_hypothesis_witness": "logic_identifiability",
    "CaeAxioms.Core.cross_regime_unification_open_undetermined": "logic_identifiability",
    "CaeAxioms.Core.FactorsThrough": "logic_identifiability",
    "CaeAxioms.Core.factorsThrough_indexed_forall": "logic_identifiability",
    "CaeAxioms.Core.ManyToOneChannel": "logic_identifiability",
    "CaeAxioms.Core.manyToOneChannel_nonempty": "logic_identifiability",
    "CaeAxioms.Core.many_to_one_indistinguishable": "logic_identifiability",
    "CaeAxioms.Core.RoleEquiv": "logic_identifiability",
    "CaeAxioms.Core.RoleSufficientOnly": "logic_identifiability",
    "CaeAxioms.Core.RoleNecessaryOnly": "logic_identifiability",
    "CaeAxioms.Core.RoleVetoOnly": "logic_identifiability",
    "CaeAxioms.Core.RoleComplementaryVeto": "logic_identifiability",
    "CaeAxioms.Core.RoleNegEstablishes": "logic_identifiability",
    "CaeAxioms.Core.RoleIndependent": "logic_identifiability",
    "CaeAxioms.Core.ObjectiveRoleSpec": "logic_identifiability",
    "CaeAxioms.Core.objectiveRoleSpec_nonempty": "logic_identifiability",
    "CaeAxioms.Core.objective_role_exhaustive_and_independent_exclusive": "logic_identifiability",
    "CaeAxioms.Core.necessary_only_countermodel_and_branch_equiv_completion": "logic_identifiability",
    "CaeAxioms.Core.CarrierErratumSpec": "logic_identifiability",
    "CaeAxioms.Core.carrierErratumSpec_nonempty": "logic_identifiability",
    "CaeAxioms.Core.carrier_erratum_not_refutes_target": "logic_identifiability",
    "CaeAxioms.Core.MultiHopPremiseStrippingSpec": "logic_identifiability",
    "CaeAxioms.Core.multiHopPremiseStrippingSpec_nonempty": "logic_identifiability",
    "CaeAxioms.Core.multi_hop_premise_stripping_breaks_entailment": "logic_identifiability",
    # algebra_operator：序锥、可消群、整环、线性子空间、凸组合、非对易算子交换子与步后分裂
    "CaeAxioms.Core.OrderedValueDomain": "algebra_operator",
    "CaeAxioms.Core.intOrderedValueDomain": "algebra_operator",
    "CaeAxioms.Core.orderedValueDomain_nonempty": "algebra_operator",
    "CaeAxioms.Core.AdditiveCancelGroup": "algebra_operator",
    "CaeAxioms.Core.intAdditiveCancelGroup": "algebra_operator",
    "CaeAxioms.Core.additiveCancelGroup_nonempty": "algebra_operator",
    "CaeAxioms.Core.antisymmetric_pair_sum_cancels": "algebra_operator",
    "CaeAxioms.Core.sumContactPairs": "algebra_operator",
    "CaeAxioms.Core.antisym_contact_exchange_cancels": "algebra_operator",
    "CaeAxioms.Core.IntegralDomain": "algebra_operator",
    "CaeAxioms.Core.intIntegralDomain": "algebra_operator",
    "CaeAxioms.Core.integralDomain_nonempty": "algebra_operator",
    "CaeAxioms.Core.integral_domain_mul_nonzero": "algebra_operator",
    "CaeAxioms.Core.integralDomainToGroup": "algebra_operator",
    "CaeAxioms.Core.OrderedIntegralDomain": "algebra_operator",
    "CaeAxioms.Core.intOrderedIntegralDomain": "algebra_operator",
    "CaeAxioms.Core.orderedIntegralDomain_nonempty": "algebra_operator",
    "CaeAxioms.Core.ordered_integral_domain_pos_ne_zero": "algebra_operator",
    "CaeAxioms.Core.additive_gauge_shift_preserves_diff_breaks_ratio": "algebra_operator",
    "CaeAxioms.Core.normalized_weighted_order_invariance_and_unnormalized_reversal": "algebra_operator",
    "CaeAxioms.Core.large_pedestal_dilutes_relative_error_preserves_increment_gap": "algebra_operator",
    "CaeAxioms.Core.sumList": "algebra_operator",
    "CaeAxioms.Core.sumList_nonneg": "algebra_operator",
    "CaeAxioms.Core.nonneg_sum_dominates_parts": "algebra_operator",
    "CaeAxioms.Core.nonneg_list_sum_dominates_member": "algebra_operator",
    "CaeAxioms.Core.repeatAdd": "algebra_operator",
    "CaeAxioms.Core.repeatAdd_nonneg": "algebra_operator",
    "CaeAxioms.Core.LinearSubspaceSpec": "algebra_operator",
    "CaeAxioms.Core.linearSubspaceSpec_nonempty": "algebra_operator",
    "CaeAxioms.Core.IdempotentLinearProj": "algebra_operator",
    "CaeAxioms.Core.idempotentLinearProj_nonempty": "algebra_operator",
    "CaeAxioms.Core.idempotent_proj_preserves_component": "algebra_operator",
    "CaeAxioms.Core.idempotent_proj_fixes_image_with_kernel_perturbation": "algebra_operator",
    "CaeAxioms.Core.idempotent_proj_induces_linear_subspace": "algebra_operator",
    "CaeAxioms.Core.idempotent_proj_group_direct_sum": "algebra_operator",
    "CaeAxioms.Core.SubspaceResidualPairing": "algebra_operator",
    "CaeAxioms.Core.subspaceResidualPairing_nonempty": "algebra_operator",
    "CaeAxioms.Core.subspace_orthog_sum_zero": "algebra_operator",
    "CaeAxioms.Core.ConstantModeConservationSpec": "algebra_operator",
    "CaeAxioms.Core.constantModeConservationSpec_nonempty": "algebra_operator",
    "CaeAxioms.Core.constant_mode_yields_conservation": "algebra_operator",
    "CaeAxioms.Core.constant_mode_zero_not_entails_pointwise_zero": "algebra_operator",
    "CaeAxioms.Core.ConnectedConvexSpec": "algebra_operator",
    "CaeAxioms.Core.connectedConvexSpec_nonempty": "algebra_operator",
    "CaeAxioms.Core.connected_convex_diagonal_exact": "algebra_operator",
    "CaeAxioms.Core.connected_convex_jensen_bound": "algebra_operator",
    "CaeAxioms.Core.connected_convex_four_point_jensen": "algebra_operator",
    "CaeAxioms.Core.OperatorCommutatorSpec": "algebra_operator",
    "CaeAxioms.Core.operatorCommutatorSpec_nonempty": "algebra_operator",
    "CaeAxioms.Core.nonzero_commutator_breaks_operator_exchange": "algebra_operator",
    "CaeAxioms.Core.PostStepSplittingSpec": "algebra_operator",
    "CaeAxioms.Core.postStepSplittingSpec_nonempty": "algebra_operator",
    "CaeAxioms.Core.post_step_splitting_ejects_fixed_point": "algebra_operator",
    "CaeAxioms.Core.post_step_commutator_breaks_step_invariance": "algebra_operator",
    # diff_geom_measure：抽象点集区域、分片边界跳跃配对、子集覆盖振荡界与双线性度规张量
    "CaeAxioms.Core.AbstractRegion": "diff_geom_measure",
    "CaeAxioms.Core.ZeroOnRegion": "diff_geom_measure",
    "CaeAxioms.Core.zero_on_region_list_sum_zero": "diff_geom_measure",
    "CaeAxioms.Core.SubsetCoverOscillationSpec": "diff_geom_measure",
    "CaeAxioms.Core.subsetCoverOscillationSpec_nonempty": "diff_geom_measure",
    "CaeAxioms.Core.subset_nonneg_with_cover_oscillation_bound": "diff_geom_measure",
    "CaeAxioms.Core.PiecewiseJumpPairingSpec": "diff_geom_measure",
    "CaeAxioms.Core.piecewiseOuterBdry": "diff_geom_measure",
    "CaeAxioms.Core.piecewiseInnerJump": "diff_geom_measure",
    "CaeAxioms.Core.piecewiseJumpPairingSpec_nonempty": "diff_geom_measure",
    "CaeAxioms.Core.piecewise_telescoping_jump_identity": "diff_geom_measure",
    "CaeAxioms.Core.piecewise_pairing_equals_outer_when_zero_jump": "diff_geom_measure",
    "CaeAxioms.Core.piecewise_pairing_equals_outer_iff_zero_jump": "diff_geom_measure",
    "CaeAxioms.Core.BilinearMetricTensorSpec": "diff_geom_measure",
    "CaeAxioms.Core.bilinearMetricTensorSpec_nonempty": "diff_geom_measure",
    "CaeAxioms.Core.indefinite_null_vector_violates_metric_identity": "diff_geom_measure",
    "CaeAxioms.Core.SymmetricBilinearFormSpec": "diff_geom_measure",
    "CaeAxioms.Core.symmetricBilinearFormSpec_nonempty": "diff_geom_measure",
    # param_manifold_nlp：弯曲约束子流形回缩、广义非线性规划局部驻点不可测、全局下界证书与分层约束界
    "CaeAxioms.Core.ManifoldRetractionSpec": "param_manifold_nlp",
    "CaeAxioms.Core.manifoldRetractionSpec_nonempty": "param_manifold_nlp",
    "CaeAxioms.Core.tangent_step_drifts_off_curved_manifold": "param_manifold_nlp",
    "CaeAxioms.Core.manifold_retraction_stays_on_manifold": "param_manifold_nlp",
    "CaeAxioms.Core.runRetractedSteps": "param_manifold_nlp",
    "CaeAxioms.Core.RetractedStepsTangent": "param_manifold_nlp",
    "CaeAxioms.Core.manifold_retraction_multistep_invariance": "param_manifold_nlp",
    "CaeAxioms.Core.curved_parabola_chord_off_manifold_counterexample": "param_manifold_nlp",
    "CaeAxioms.Core.GlobalLowerBoundCertSpec": "param_manifold_nlp",
    "CaeAxioms.Core.globalLowerBoundCertSpec_nonempty": "param_manifold_nlp",
    "CaeAxioms.Core.global_lower_bound_cert_bounds_optimality_gap": "param_manifold_nlp",
    "CaeAxioms.Core.product_slice_freeze_suboptimal_upper_bound": "param_manifold_nlp",
    "CaeAxioms.Core.implicit_multivalued_single_branch_suboptimal_bound": "param_manifold_nlp",
    "CaeAxioms.Core.product_envelope_lower_bound_asymmetric_margin": "param_manifold_nlp",
    "CaeAxioms.Core.sequential_projection_feasibility_and_lossy_margin_bound": "param_manifold_nlp",
    "CaeAxioms.Core.local_stationarity_many_to_one_unmeasurable_global_opt": "param_manifold_nlp",
    # functional_metric_space：赋距空间、最佳逼近下界、强制子水平集桥接、逆稳定、索引族一致收敛与两点差分余项界
    "CaeAxioms.Core.SubspaceApproxLowerBoundSpec": "functional_metric_space",
    "CaeAxioms.Core.subspaceApproxLowerBoundSpec_nonempty": "functional_metric_space",
    "CaeAxioms.Core.subspace_approx_not_below_best_bound": "functional_metric_space",
    "CaeAxioms.Core.orthog_decomp_induces_approx_lower_bound": "functional_metric_space",
    "CaeAxioms.Core.IsMetric": "functional_metric_space",
    "CaeAxioms.Core.SublevelStep": "functional_metric_space",
    "CaeAxioms.Core.sublevel_step_intro": "functional_metric_space",
    "CaeAxioms.Core.CoerciveBridge": "functional_metric_space",
    "CaeAxioms.Core.coerciveBridge_nonempty": "functional_metric_space",
    "CaeAxioms.Core.coercive_sublevel_to_error_bound": "functional_metric_space",
    "CaeAxioms.Core.unbridged_decrease_not_error_bound": "functional_metric_space",
    "CaeAxioms.Core.InverseStability": "functional_metric_space",
    "CaeAxioms.Core.inverseStability_nonempty": "functional_metric_space",
    "CaeAxioms.Core.discrete_error_upper_bound": "functional_metric_space",
    "CaeAxioms.Core.zero_residual_nonunique_counterexample": "functional_metric_space",
    "CaeAxioms.Core.UniformFamilyConvergenceSpec": "functional_metric_space",
    "CaeAxioms.Core.uniformFamilyConvergenceSpec_nonempty": "functional_metric_space",
    "CaeAxioms.Core.uniform_family_error_bound": "functional_metric_space",
    "CaeAxioms.Core.uniform_inverse_family_error_bound": "functional_metric_space",
    "CaeAxioms.Core.pointwise_not_uniform_quantifier_order": "functional_metric_space",
    "CaeAxioms.Core.per_index_bound_not_uniform_family_convergence": "functional_metric_space",
    "CaeAxioms.Core.uniform_value_approx_two_point_diff_bound": "functional_metric_space",
    # relativity_spacetime：无源刚性平直时空背景与广义相对论动态时空度规公设
    "CaeAxioms.Core.SourceFreeRigidFlatSpacetimeHyp": "relativity_spacetime",
    "CaeAxioms.Core.sourceFreeRigidFlatSpacetimeHyp_nonempty": "relativity_spacetime",
    "CaeAxioms.Core.source_free_rigid_flat_spacetime_zero_curvature": "relativity_spacetime",
    "CaeAxioms.Core.DynamicalSpacetimeMetricHyp": "relativity_spacetime",
    "CaeAxioms.Core.dynamicalSpacetimeMetricHyp_nonempty": "relativity_spacetime",
    "CaeAxioms.Core.dynamical_metric_nonzero_source_departs_flat_bg": "relativity_spacetime",
    # quantum_operator：量子力学非对易投影测量反作用公设
    "CaeAxioms.Core.QuantumProjectiveBackactionHyp": "quantum_operator",
    "CaeAxioms.Core.quantumProjectiveBackactionHyp_nonempty": "quantum_operator",
    "CaeAxioms.Core.quantum_projective_backaction_alters_trajectory": "quantum_operator",
    # rational_mechanics：理性力学控制体收支、伽利略惯性标架、奇异面通量跃度、可测本构、耗散输运、凸熵、REV、张量耗散与约化子模型
    "CaeAxioms.Core.PositiveVolumeRegion": "rational_mechanics",
    "CaeAxioms.Core.positiveVolumeRegion_nonempty": "rational_mechanics",
    "CaeAxioms.Core.positiveVolumeRegion_vol_ne_zero": "rational_mechanics",
    "CaeAxioms.Core.PartitionedAdditiveBalanceHyp": "rational_mechanics",
    "CaeAxioms.Core.partitionedAdditiveBalanceHyp_nonempty": "rational_mechanics",
    "CaeAxioms.Core.adjacent_control_volume_flux_cancels": "rational_mechanics",
    "CaeAxioms.Core.partitioned_jump_flux_defect_identity": "rational_mechanics",
    "CaeAxioms.Core.plugOpenFluxPort": "rational_mechanics",
    "CaeAxioms.Core.open_port_flux_insertion_conserves": "rational_mechanics",
    "CaeAxioms.Core.scaledInternalEnergy": "rational_mechanics",
    "CaeAxioms.Core.GalileanParallelAxisHyp": "rational_mechanics",
    "CaeAxioms.Core.galileanParallelAxisHyp_nonempty": "rational_mechanics",
    "CaeAxioms.Core.galilean_scaled_internal_energy_invariant": "rational_mechanics",
    "CaeAxioms.Core.MovingSingularSurfaceFluxJumpHyp": "rational_mechanics",
    "CaeAxioms.Core.movingSingularSurfaceFluxJumpHyp_nonempty": "rational_mechanics",
    "CaeAxioms.Core.singular_surface_flux_jump_identity": "rational_mechanics",
    "CaeAxioms.Core.sourceless_nonzero_flux_pressure_jump": "rational_mechanics",
    "CaeAxioms.Core.MeasurableEosClosureHyp": "rational_mechanics",
    "CaeAxioms.Core.measurableEosClosureHyp_nonempty": "rational_mechanics",
    "CaeAxioms.Core.measurable_eos_factors_through_obs_state": "rational_mechanics",
    "CaeAxioms.Core.measurable_eos_induces_factors_through": "rational_mechanics",
    "CaeAxioms.Core.measurable_eos_subdomain_closure_preservation": "rational_mechanics",
    "CaeAxioms.Core.SemidefiniteTransportHyp": "rational_mechanics",
    "CaeAxioms.Core.semidefiniteTransportHyp_nonempty": "rational_mechanics",
    "CaeAxioms.Core.semidefinite_transport_integrated_nonneg": "rational_mechanics",
    "CaeAxioms.Core.reversible_transport_zero_integrated_dissipation": "rational_mechanics",
    "CaeAxioms.Core.conserved_total_dissipation_allows_subterm_recovery": "rational_mechanics",
    "CaeAxioms.Core.conserved_inventory_horizon_safety_and_prefix_nonentailment": "rational_mechanics",
    "CaeAxioms.Core.ConvexEntropyDissipationHyp": "rational_mechanics",
    "CaeAxioms.Core.convexEntropyDissipationHyp_nonempty": "rational_mechanics",
    "CaeAxioms.Core.convex_entropy_step_dissipates": "rational_mechanics",
    "CaeAxioms.Core.coupled_balance_transport_entropy_error_bound": "rational_mechanics",
    "CaeAxioms.Core.PositiveMeasureRevHyp": "rational_mechanics",
    "CaeAxioms.Core.positiveMeasureRevHyp_nonempty": "rational_mechanics",
    "CaeAxioms.Core.positive_rev_excludes_subscale_volume": "rational_mechanics",
    "CaeAxioms.Core.rev_scale_separated_anisotropic_tensor_dissipation": "rational_mechanics",
    "CaeAxioms.Core.GuardedRegimeReductionHyp": "rational_mechanics",
    "CaeAxioms.Core.guardedRegimeReductionHyp_nonempty": "rational_mechanics",
    "CaeAxioms.Core.guarded_regime_reduction_forward": "rational_mechanics",
    "CaeAxioms.Core.reduced_equation_not_proves_regime_guard_witness": "rational_mechanics",
    # continuous_dae_pde：连续 DAE/PDE 演化约束残差系、唯一性开放待定与等变对称保持
    "CaeAxioms.Core.ContinuousDaePdeSystemSpec": "continuous_dae_pde",
    "CaeAxioms.Core.continuousDaePdeSystemSpec_nonempty": "continuous_dae_pde",
    "CaeAxioms.Core.dae_pde_zero_residual_uniqueness_undetermined": "continuous_dae_pde",
    "CaeAxioms.Core.HasUniqueSolution": "continuous_dae_pde",
    "CaeAxioms.Core.dae_pde_system_class_uniqueness_undetermined": "continuous_dae_pde",
    "CaeAxioms.Core.equivariant_unique_solution_preserves_symmetry": "continuous_dae_pde",
    # chaos_multiscale：混沌正李雅普诺夫跨尺度扰动放大与全域一致收缩互斥假设
    "CaeAxioms.Core.PositiveLyapunovCrossScaleHyp": "chaos_multiscale",
    "CaeAxioms.Core.positiveLyapunovCrossScaleHyp_nonempty": "chaos_multiscale",
    "CaeAxioms.Core.positive_lyapunov_step_inc": "chaos_multiscale",
    "CaeAxioms.Core.positive_lyapunov_step_envelope": "chaos_multiscale",
    "CaeAxioms.Core.positive_lyapunov_micro_perturbation_reaches_macro": "chaos_multiscale",
    "CaeAxioms.Core.GlobalUnboundedContractionHyp": "chaos_multiscale",
    "CaeAxioms.Core.globalUnboundedContractionHyp_nonempty": "chaos_multiscale",
    "CaeAxioms.Core.global_contraction_bounds_all_steps": "chaos_multiscale",
    "CaeAxioms.Core.positive_lyapunov_and_global_contraction_inconsistent": "chaos_multiscale",
    # finite_machine_arith：冯·诺依曼非结合浮点舍入、舍入摄动误差界与整数格点精确超累加器
    "CaeAxioms.Core.ApproxNonAssocAddSpec": "finite_machine_arith",
    "CaeAxioms.Core.approxNonAssocAddSpec_nonempty": "finite_machine_arith",
    "CaeAxioms.Core.approx_add_nonzero_gap_breaks_assoc": "finite_machine_arith",
    "CaeAxioms.Core.approx_nonassoc_clamped_witness": "finite_machine_arith",
    "CaeAxioms.Core.inexact_arithmetic_perturbed_error_bound": "finite_machine_arith",
    "CaeAxioms.Core.ExactLatticeSuperaccumulatorSpec": "finite_machine_arith",
    "CaeAxioms.Core.exactLatticeSuperaccumulatorSpec_nonempty": "finite_machine_arith",
    "CaeAxioms.Core.exact_lattice_superaccumulator_order_and_grouping_invariant": "finite_machine_arith",
    # carrier_poly_vv：晚绑定求积载体、全局连续参考空间对照、只读零回灌、消融归因、未测偏差与全周期摊销成本
    "CaeAxioms.Core.PositiveQuadratureCarrierHyp": "carrier_poly_vv",
    "CaeAxioms.Core.positiveQuadratureCarrierHyp_nonempty": "carrier_poly_vv",
    "CaeAxioms.Core.positive_quadrature_carrier_total_measure_nonneg": "carrier_poly_vv",
    "CaeAxioms.Core.ContinuousC0ProjectedReferenceSpec": "carrier_poly_vv",
    "CaeAxioms.Core.continuousC0ProjectedReferenceSpec_nonempty": "carrier_poly_vv",
    "CaeAxioms.Core.same_space_self_reference_blind_to_jump": "carrier_poly_vv",
    "CaeAxioms.Core.continuous_c0_reference_exposes_jump_and_decomposes_finest_shift": "carrier_poly_vv",
    "CaeAxioms.Core.c0_projected_discrepancy_not_equates_unknowable_true_error_witness": "carrier_poly_vv",
    "CaeAxioms.Core.UnmeasuredBiasConfidenceEscapeSpec": "carrier_poly_vv",
    "CaeAxioms.Core.unmeasuredBiasConfidenceEscapeSpec_nonempty": "carrier_poly_vv",
    "CaeAxioms.Core.unmeasured_bias_exceeding_halfwidth_escapes_confidence_interval": "carrier_poly_vv",
    "CaeAxioms.Core.same_repr_multi_checker_nonseparable": "carrier_poly_vv",
    "CaeAxioms.Core.injective_channel_restores_factors_through": "carrier_poly_vv",
    "CaeAxioms.Core.ReadOnlyObservationChannel": "carrier_poly_vv",
    "CaeAxioms.Core.readOnlyObservationChannel_nonempty": "carrier_poly_vv",
    "CaeAxioms.Core.iterateEvolution": "carrier_poly_vv",
    "CaeAxioms.Core.runDiagnosticSchedule": "carrier_poly_vv",
    "CaeAxioms.Core.readonly_schedule_trajectory_invariance": "carrier_poly_vv",
    "CaeAxioms.Core.feedback_perturbation_breaks_schedule_invariance_witness": "carrier_poly_vv",
    "CaeAxioms.Core.ReadOnlyZeroBackactionHyp": "carrier_poly_vv",
    "CaeAxioms.Core.readOnlyZeroBackactionHyp_nonempty": "carrier_poly_vv",
    "CaeAxioms.Core.readonly_zero_backaction_preserves_schedule": "carrier_poly_vv",
    "CaeAxioms.Core.HolisticAblationBundle": "carrier_poly_vv",
    "CaeAxioms.Core.holisticAblationBundle_nonempty": "carrier_poly_vv",
    "CaeAxioms.Core.holistic_mismatch_negates_conjunction": "carrier_poly_vv",
    "CaeAxioms.Core.single_factor_ablation_isolates_fault": "carrier_poly_vv",
    "CaeAxioms.Core.CalibrationValidationSeparation": "carrier_poly_vv",
    "CaeAxioms.Core.calibrationValidationSeparation_nonempty": "carrier_poly_vv",
    "CaeAxioms.Core.validation_sample_not_in_calibration": "carrier_poly_vv",
    "CaeAxioms.Core.SymmetricBaselineSpec": "carrier_poly_vv",
    "CaeAxioms.Core.symmetricBaselineSpec_nonempty": "carrier_poly_vv",
    "CaeAxioms.Core.symmetric_baseline_preserves_qualification": "carrier_poly_vv",
    "CaeAxioms.Core.AmortizedLifecycleCostSpec": "carrier_poly_vv",
    "CaeAxioms.Core.amortizedLifecycleCostSpec_nonempty": "carrier_poly_vv",
    "CaeAxioms.Core.amortized_lifecycle_cost_bounds": "carrier_poly_vv",
    "CaeAxioms.Core.amortized_n_query_cost_bounds": "carrier_poly_vv",
    "CaeAxioms.Core.leakage_free_amortized_qualification": "carrier_poly_vv",
    "CaeAxioms.Core.readonly_heldout_amortized_qualification": "carrier_poly_vv",
    # 高维数学基础扩展：局部层重叠粘合与莱布尼茨导子
    "CaeAxioms.Core.SheafOverlapGluingSpec": "algebra_operator",
    "CaeAxioms.Core.sheafOverlapGluingSpec_nonempty": "algebra_operator",
    "CaeAxioms.Core.sheaf_overlap_agreement_glues_unique_global_section": "algebra_operator",
    "CaeAxioms.Core.LeibnizDerivationSpec": "algebra_operator",
    "CaeAxioms.Core.leibnizDerivationSpec_nonempty": "algebra_operator",
    "CaeAxioms.Core.leibniz_derivation_zero_and_square_rule": "algebra_operator",
    # 高维数学基础扩展：外微分幂零、广义斯托克斯配对、参数形变拓扑度与黎曼正定度规
    "CaeAxioms.Core.ExteriorStokesDualitySpec": "diff_geom_measure",
    "CaeAxioms.Core.exteriorStokesDualitySpec_nonempty": "diff_geom_measure",
    "CaeAxioms.Core.exterior_nilpotent_stokes_exact_boundary_vanishes": "diff_geom_measure",
    "CaeAxioms.Core.ContinuousDeformationDegreeSpec": "diff_geom_measure",
    "CaeAxioms.Core.continuousDeformationDegreeSpec_nonempty": "diff_geom_measure",
    "CaeAxioms.Core.admissible_deformation_preserves_boundary_degree": "diff_geom_measure",
    "CaeAxioms.Core.RiemannianPositiveMetricSpec": "diff_geom_measure",
    "CaeAxioms.Core.riemannianPositiveMetricSpec_nonempty": "diff_geom_measure",
    "CaeAxioms.Core.riemannian_metric_excludes_nonzero_null_vectors": "diff_geom_measure",
    # 高维数学基础扩展（measure_stochastic）：可加测度、单调滤子鞅塔律、光滑零二次变差与布朗正二次变差伊藤修正及有限路径扩散待定
    "CaeAxioms.Core.AdditiveMeasureSpaceSpec": "measure_stochastic",
    "CaeAxioms.Core.additiveMeasureSpaceSpec_nonempty": "measure_stochastic",
    "CaeAxioms.Core.additive_measure_monotone_on_disjoint_extension": "measure_stochastic",
    "CaeAxioms.Core.FilteredMartingaleSpec": "measure_stochastic",
    "CaeAxioms.Core.filteredMartingaleSpec_nonempty": "measure_stochastic",
    "CaeAxioms.Core.filtered_martingale_tower_expectation_conservation": "measure_stochastic",
    "CaeAxioms.Core.SmoothZeroQuadVarHyp": "measure_stochastic",
    "CaeAxioms.Core.smoothZeroQuadVarHyp_nonempty": "measure_stochastic",
    "CaeAxioms.Core.smooth_zero_qv_eliminates_second_order_ito_drift": "measure_stochastic",
    "CaeAxioms.Core.BrownianPositiveQuadVarHyp": "measure_stochastic",
    "CaeAxioms.Core.brownianPositiveQuadVarHyp_nonempty": "measure_stochastic",
    "CaeAxioms.Core.brownian_positive_qv_forces_nonzero_ito_correction": "measure_stochastic",
    "CaeAxioms.Core.MarginalProjectionMeasureIndistinguishableSpec": "measure_stochastic",
    "CaeAxioms.Core.marginalProjectionMeasureIndistinguishableSpec_nonempty": "measure_stochastic",
    "CaeAxioms.Core.marginal_projection_measure_indistinguishable": "measure_stochastic",
    # 高维汇合综合定理
    "CaeAxioms.Core.sheaf_stokes_c0_single_valued_synthesis": "carrier_poly_vv",
    # 十四扇区四环三级防倒灌扩充：第 1 环纯数学核心（algebra_operator、diff_geom_measure、param_manifold_nlp）
    "CaeAxioms.Core.EquivariantZeroKernelSpec": "algebra_operator",
    "CaeAxioms.Core.equivariantZeroKernelSpec_nonempty": "algebra_operator",
    "CaeAxioms.Core.equivariant_zero_kernel_unique_root_preserves_symmetry": "algebra_operator",
    "CaeAxioms.Core.SummationByPartsAdjointSpec": "algebra_operator",
    "CaeAxioms.Core.summationByPartsAdjointSpec_nonempty": "algebra_operator",
    "CaeAxioms.Core.sbp_grad_neg_div_adjoint_preserves_work": "algebra_operator",
    "CaeAxioms.Core.ZerothModeFilterDecouplingSpec": "algebra_operator",
    "CaeAxioms.Core.zerothModeFilterDecouplingSpec_nonempty": "algebra_operator",
    "CaeAxioms.Core.zeroth_mode_unfiltered_conservation_direct_sum": "algebra_operator",
    "CaeAxioms.Core.OriginDerivativePerturbationAmplificationSpec": "algebra_operator",
    "CaeAxioms.Core.originDerivativePerturbationAmplificationSpec_nonempty": "algebra_operator",
    "CaeAxioms.Core.origin_large_slope_amplifies_small_perturbation": "algebra_operator",
    "CaeAxioms.Core.MetricInducedVolumeMeasureSpec": "diff_geom_measure",
    "CaeAxioms.Core.metricInducedVolumeMeasureSpec_nonempty": "diff_geom_measure",
    "CaeAxioms.Core.metric_induced_volume_pullback_invariant_and_positive_weight": "diff_geom_measure",
    "CaeAxioms.Core.SubdomainSharedInterfaceJumpOmissionSpec": "diff_geom_measure",
    "CaeAxioms.Core.subdomainSharedInterfaceJumpOmissionSpec_nonempty": "diff_geom_measure",
    "CaeAxioms.Core.subdomain_ibp_omitting_shared_interface_jump_mismatch": "diff_geom_measure",
    "CaeAxioms.Core.RealSlackManifoldStationaritySpec": "param_manifold_nlp",
    "CaeAxioms.Core.realSlackManifoldStationaritySpec_nonempty": "param_manifold_nlp",
    "CaeAxioms.Core.real_slack_manifold_complementarity_and_unblocked_tangent": "param_manifold_nlp",
    "CaeAxioms.Core.AffineInvariantMonotoneStepSpec": "param_manifold_nlp",
    "CaeAxioms.Core.affineInvariantMonotoneStepSpec_nonempty": "param_manifold_nlp",
    "CaeAxioms.Core.affine_invariant_monotone_step_invariance_and_progress": "param_manifold_nlp",
    # 十四扇区四环三级防倒灌扩充：第 2 环支线 B（statistical_thermodynamics，与动力学支线 A 上游正交）
    "CaeAxioms.Core.StaticEquilibriumEnsembleMeasureHyp": "statistical_thermodynamics",
    "CaeAxioms.Core.staticEquilibriumEnsembleMeasureHyp_nonempty": "statistical_thermodynamics",
    "CaeAxioms.Core.HomogeneousConcaveEntropyDualSpec": "statistical_thermodynamics",
    "CaeAxioms.Core.homogeneousConcaveEntropyDualSpec_nonempty": "statistical_thermodynamics",
    "CaeAxioms.Core.homogeneous_concave_entropy_intensive_potential_duality": "statistical_thermodynamics",
    "CaeAxioms.Core.PhaseReferenceAffineGaugeSpec": "statistical_thermodynamics",
    "CaeAxioms.Core.phaseReferenceAffineGaugeSpec_nonempty": "statistical_thermodynamics",
    "CaeAxioms.Core.phase_reference_affine_shift_intensive_diff_invariant": "statistical_thermodynamics",
    "CaeAxioms.Core.ConjugateGradientDissipationMismatchSpec": "statistical_thermodynamics",
    "CaeAxioms.Core.conjugateGradientDissipationMismatchSpec_nonempty": "statistical_thermodynamics",
    "CaeAxioms.Core.conjugate_intensive_gradient_psd_vs_raw_mismatch": "statistical_thermodynamics",
    # 十四扇区四环三级防倒灌扩充：第 2 环时空、混沌与连续 DAE/PDE 双支线交汇
    "CaeAxioms.Core.GalileanFoliatedSpacetimeHyp": "relativity_spacetime",
    "CaeAxioms.Core.galileanFoliatedSpacetimeHyp_nonempty": "relativity_spacetime",
    "CaeAxioms.Core.galilean_foliated_spacetime_zero_curvature_and_self_null": "relativity_spacetime",
    "CaeAxioms.Core.ZeroMeasurePointwiseConstitutiveHyp": "continuous_dae_pde",
    "CaeAxioms.Core.zeroMeasurePointwiseConstitutiveHyp_nonempty": "continuous_dae_pde",
    "CaeAxioms.Core.static_ensemble_and_zero_measure_pointwise_contradict": "continuous_dae_pde",
    "CaeAxioms.Core.MacroRelativeCompleteClosureHyp": "continuous_dae_pde",
    "CaeAxioms.Core.macroRelativeCompleteClosureHyp_nonempty": "continuous_dae_pde",
    "CaeAxioms.Core.macro_relative_complete_closure_budget_nonneg": "continuous_dae_pde",
    "CaeAxioms.Core.FiniteHorizonLipschitzClosureHyp": "continuous_dae_pde",
    "CaeAxioms.Core.finiteHorizonLipschitzClosureHyp_nonempty": "continuous_dae_pde",
    "CaeAxioms.Core.finite_horizon_lipschitz_bounds_endpoint": "continuous_dae_pde",
    "CaeAxioms.Core.DoubleLimitNonCommutingSpec": "continuous_dae_pde",
    "CaeAxioms.Core.doubleLimitNonCommutingSpec_nonempty": "continuous_dae_pde",
    "CaeAxioms.Core.singular_perturbation_double_limit_noncommuting": "continuous_dae_pde",
    "CaeAxioms.Core.FiniteOrderTruncationNonclosureSpec": "continuous_dae_pde",
    "CaeAxioms.Core.finiteOrderTruncationNonclosureSpec_nonempty": "continuous_dae_pde",
    "CaeAxioms.Core.finite_order_truncation_nonclosure_violates_full_system": "continuous_dae_pde",
    "CaeAxioms.Core.FiniteWindowApertureSpec": "chaos_multiscale",
    "CaeAxioms.Core.finiteWindowApertureSpec_nonempty": "chaos_multiscale",
    "CaeAxioms.Core.finite_aperture_window_nonconfirmable": "chaos_multiscale",
    # 十四扇区四环三级防倒灌扩充：第 3 环有限计算机器与晚绑定可识别偏差确认
    "CaeAxioms.Core.EndToEndPipelineCostLowerBoundSpec": "finite_machine_arith",
    "CaeAxioms.Core.endToEndPipelineCostLowerBoundSpec_nonempty": "finite_machine_arith",
    "CaeAxioms.Core.end_to_end_prep_evol_readout_lower_bound": "finite_machine_arith",
    "CaeAxioms.Core.OutOfCoreDormantTileFixedPointSpec": "finite_machine_arith",
    "CaeAxioms.Core.outOfCoreDormantTileFixedPointSpec_nonempty": "finite_machine_arith",
    "CaeAxioms.Core.out_of_core_dormant_tiles_zero_dirty_writeback": "finite_machine_arith",
    "CaeAxioms.Core.FiveLayerDiscrepancyWindowSpec": "carrier_poly_vv",
    "CaeAxioms.Core.fiveLayerDiscrepancyWindowSpec_nonempty": "carrier_poly_vv",
    "CaeAxioms.Core.five_layer_discrepancy_window_envelope_and_model_detect": "carrier_poly_vv",
    "CaeAxioms.Core.five_layer_discrepancy_window_within_budget": "carrier_poly_vv",
    "CaeAxioms.Core.NoHyperReductionFineScanCostSpec": "carrier_poly_vv",
    "CaeAxioms.Core.noHyperReductionFineScanCostSpec_nonempty": "carrier_poly_vv",
    "CaeAxioms.Core.no_hyper_reduction_fine_scan_inverts_amortized_cost": "carrier_poly_vv",
    "CaeAxioms.Core.CrossSplitTargetNormLeakageSpec": "carrier_poly_vv",
    "CaeAxioms.Core.crossSplitTargetNormLeakageSpec_nonempty": "carrier_poly_vv",
    "CaeAxioms.Core.cross_split_target_normalization_leaks_validation_stat": "carrier_poly_vv",
}
_ORIG_CORE_DECL_FACETS: dict[str, str] = CORE_DECL_FACETS

_LEAN_ANY_DECL_RE = re.compile(
    r"^\s*(?:(private|protected)\s+)?(?:noncomputable\s+)?(theorem|lemma|structure|inductive|def|abbrev)\s+([A-Za-z_][A-Za-z0-9_'.]*)(?=\s|[:(\[{]|$)"
)

# CaseWitnesses.lean 全部 98 条构造见证定理的主扇区登记表
WITNESS_DECL_FACETS: dict[str, str] = {
    "CaeAxioms.Witnesses.open_premise_false_not_refutes_implication": "logic_identifiability",
    "CaeAxioms.Witnesses.intermediate_lemma_failure_not_refutes_target": "logic_identifiability",
    "CaeAxioms.Witnesses.source_openness_necessary_for_audit_independent_of_truth": "logic_identifiability",
    "CaeAxioms.Witnesses.scalar_sum_obs_collapses_component_fiber": "carrier_poly_vv",
    "CaeAxioms.Witnesses.disconnected_piecewise_convex_violates_jensen": "param_manifold_nlp",
    "CaeAxioms.Witnesses.nlp_local_stationary_trap_vs_lower_bound_cert_witness": "param_manifold_nlp",
    "CaeAxioms.Witnesses.nonsmooth_limiter_newton_two_cycle_witness": "param_manifold_nlp",
    "CaeAxioms.Witnesses.lumped_row_sum_negative_diagonal_witness": "algebra_operator",
    "CaeAxioms.Witnesses.missing_constant_mode_breaks_balance_despite_flux_cancel": "algebra_operator",
    "CaeAxioms.Witnesses.saddle_pressure_residual_zero_not_divergence_free": "algebra_operator",
    "CaeAxioms.Witnesses.span_sampling_trapped_in_subspace_orthogonal_complement": "functional_metric_space",
    "CaeAxioms.Witnesses.subspace_baseline_improvement_below_fixed_ref_not_below_best_bound": "functional_metric_space",
    "CaeAxioms.Witnesses.post_filter_shifts_fixed_point_with_step_size": "continuous_dae_pde",
    "CaeAxioms.Witnesses.minkowski_null_cone_nonzero_displacement_zero_interval_witness": "diff_geom_measure",
    "CaeAxioms.Witnesses.piecewise_discontinuous_omits_interior_jump_error": "diff_geom_measure",
    "CaeAxioms.Witnesses.relaxation_limit_order_sound_speed_inequality": "rational_mechanics",
    "CaeAxioms.Witnesses.rev_positive_measure_blocks_pointwise_zero_volume_limit": "rational_mechanics",
    "CaeAxioms.Witnesses.chaotic_doubling_micro_perturbation_crosses_macro_witness": "chaos_multiscale",
    "CaeAxioms.Witnesses.nonassoc_rounding_breaks_reflection_symmetry": "finite_machine_arith",
    "CaeAxioms.Witnesses.lobatto_nodes_positive_interior_negative_witness": "carrier_poly_vv",
    "CaeAxioms.Witnesses.dg_zeroth_moment_eq_unmodified_yet_trajectory_coupled": "carrier_poly_vv",
    "CaeAxioms.Witnesses.confounded_two_factor_change_blocks_unique_attribution": "carrier_poly_vv",
    "CaeAxioms.Witnesses.weak_baseline_inflates_apparent_speedup_and_breakeven": "carrier_poly_vv",
    "CaeAxioms.Witnesses.c0_continuous_reference_exposes_broken_interface_jump_witness": "carrier_poly_vv",
    "CaeAxioms.Witnesses.riemannian_pos_def_vs_lorentzian_null_cone_witness": "diff_geom_measure",
    "CaeAxioms.Witnesses.ito_vs_stratonovich_quadratic_variation_drift_witness": "measure_stochastic",
    "CaeAxioms.Witnesses.presheaf_coboundary_jump_blocks_global_c0_section_witness": "algebra_operator",
    "CaeAxioms.Witnesses.necessary_only_branch_countermodel_witness": "logic_identifiability",
    "CaeAxioms.Witnesses.product_slice_freeze_bilinear_suboptimal_witness": "param_manifold_nlp",
    "CaeAxioms.Witnesses.uniform_value_approx_constant_slope_loss_witness": "functional_metric_space",
    "CaeAxioms.Witnesses.dae_pde_system_class_uniqueness_undetermined_witness": "continuous_dae_pde",
    "CaeAxioms.Witnesses.equivariant_symmetry_breaking_double_root_witness": "continuous_dae_pde",
    "CaeAxioms.Witnesses.conserved_energy_subterm_recovery_vs_loss_witness": "rational_mechanics",
    "CaeAxioms.Witnesses.shared_bias_inter_model_zero_diff_witness": "carrier_poly_vv",
    "CaeAxioms.Witnesses.product_slice_extrapolation_orthogonal_unidentifiable_witness": "carrier_poly_vv",
    "CaeAxioms.Witnesses.additive_gauge_shift_breaks_ratio_witness": "algebra_operator",
    "CaeAxioms.Witnesses.antisymmetric_kernel_mode_zero_integral_nonzero_local_witness": "algebra_operator",
    "CaeAxioms.Witnesses.overdetermined_similarity_groups_low_dof_witness": "rational_mechanics",
    "CaeAxioms.Witnesses.degenerate_steady_slice_argmin_false_dynamic_equiv_witness": "param_manifold_nlp",
    "CaeAxioms.Witnesses.disjoint_eos_subdomain_cross_regime_mismatch_witness": "rational_mechanics",
    "CaeAxioms.Witnesses.proper_subset_residual_hides_violation_witness": "carrier_poly_vv",
    "CaeAxioms.Witnesses.conjugate_one_sided_boundary_nonclosure_witness": "rational_mechanics",
    "CaeAxioms.Witnesses.implicit_multivalued_two_branch_missed_optimum_witness": "param_manifold_nlp",
    "CaeAxioms.Witnesses.projected_stationary_truncation_suboptimal_witness": "param_manifold_nlp",
    "CaeAxioms.Witnesses.product_envelope_asymmetric_margin_order_reversal_witness": "param_manifold_nlp",
    "CaeAxioms.Witnesses.dangling_param_projection_tautology_zero_sensitivity_witness": "carrier_poly_vv",
    "CaeAxioms.Witnesses.small_margin_perturbation_exits_safe_subdomain_witness": "rational_mechanics",
    "CaeAxioms.Witnesses.conserved_inventory_prefix_safe_horizon_breach_witness": "rational_mechanics",
    "CaeAxioms.Witnesses.intervened_pulse_trajectory_not_autonomous_stability_witness": "rational_mechanics",
    "CaeAxioms.Witnesses.negative_covariance_nonmonotone_endpoint_worse_witness": "param_manifold_nlp",
    "CaeAxioms.Witnesses.constant_half_weight_blend_boundary_jump_witness": "diff_geom_measure",
    "CaeAxioms.Witnesses.coarse_gof_nonrejection_hides_positive_tail_risk_witness": "measure_stochastic",
    "CaeAxioms.Witnesses.in_sample_tuned_resistance_and_bias_escape_witness": "carrier_poly_vv",
    "CaeAxioms.Witnesses.oblique_rank_one_tensor_truncation_and_negative_inv_dissipation_witness": "rational_mechanics",
    "CaeAxioms.Witnesses.discontinuous_weight_inside_divergence_spurious_jump_witness": "rational_mechanics",
    "CaeAxioms.Witnesses.zero_interior_viscosity_loses_second_order_shear_witness": "rational_mechanics",
    "CaeAxioms.Witnesses.sequential_greedy_empty_fiber_witness": "param_manifold_nlp",
    "CaeAxioms.Witnesses.lossy_downstream_drift_breaches_safety_margin_witness": "param_manifold_nlp",
    "CaeAxioms.Witnesses.unnormalized_multiscale_unit_reversal_witness": "algebra_operator",
    "CaeAxioms.Witnesses.large_pedestal_dilutes_relative_error_witness": "algebra_operator",
    "CaeAxioms.Witnesses.section_extrema_match_hides_flux_profile_mismatch_witness": "carrier_poly_vv",
    "CaeAxioms.Witnesses.double_counted_equivalence_source_term_breaks_conservation_witness": "rational_mechanics",
    "CaeAxioms.Witnesses.unidirectional_calibration_blind_to_reverse_branch_witness": "carrier_poly_vv",
    "CaeAxioms.Witnesses.validation_feedback_reconstruction_breaks_blind_separation_witness": "carrier_poly_vv",
    "CaeAxioms.Witnesses.non_exact_path_integral_breaks_state_function_witness": "rational_mechanics",
    "CaeAxioms.Witnesses.two_distinct_closures_same_balance_witness": "rational_mechanics",
    "CaeAxioms.Witnesses.inviscid_multivalued_weak_solution_selection_witness": "rational_mechanics",
    # 十四扇区四环三级防倒灌扩展见证（31 条）
    "CaeAxioms.Witnesses.definitional_submanifold_postulate_not_asymptotic_derivation_witness": "logic_identifiability",
    "CaeAxioms.Witnesses.multi_hop_premise_stripping_distorts_claim_witness": "logic_identifiability",
    "CaeAxioms.Witnesses.formula_denominator_caption_erratum_truth_independent_witness": "logic_identifiability",
    "CaeAxioms.Witnesses.three_node_positive_quadratic_interior_negative_witness": "carrier_poly_vv",
    "CaeAxioms.Witnesses.dyadic_convex_hull_mean_preserving_positivity_pullback_witness": "carrier_poly_vv",
    "CaeAxioms.Witnesses.quartic_convex_subgrid_secant_positive_bias_witness": "param_manifold_nlp",
    "CaeAxioms.Witnesses.subdomain_ibp_omitted_shared_interface_jump_witness": "diff_geom_measure",
    "CaeAxioms.Witnesses.coupled_all_mode_post_filter_breaks_zeroth_conservation_witness": "algebra_operator",
    "CaeAxioms.Witnesses.dg_zeroth_mode_unfiltered_direct_sum_conservation_witness": "algebra_operator",
    "CaeAxioms.Witnesses.nonadjoint_reconstructed_grad_div_spurious_work_vs_sbp_witness": "algebra_operator",
    "CaeAxioms.Witnesses.anisotropic_curvature_euclid_proj_stall_witness": "param_manifold_nlp",
    "CaeAxioms.Witnesses.real_slack_manifold_tangent_glide_unlocks_descent_witness": "param_manifold_nlp",
    "CaeAxioms.Witnesses.affine_invariant_natural_step_monotonicity_witness": "param_manifold_nlp",
    "CaeAxioms.Witnesses.high_order_poly_sign_origin_slope_amplification_witness": "algebra_operator",
    "CaeAxioms.Witnesses.singular_perturbation_double_limit_order_collapse_witness": "continuous_dae_pde",
    "CaeAxioms.Witnesses.straight_chord_polygon_area_deficit_vs_curved_quadrature_witness": "carrier_poly_vv",
    "CaeAxioms.Witnesses.static_ensemble_time_derivative_domain_mismatch_witness": "continuous_dae_pde",
    "CaeAxioms.Witnesses.sub_vmin_mesh_refinement_pointwise_eos_violation_witness": "continuous_dae_pde",
    "CaeAxioms.Witnesses.phase_reference_shift_corrupts_energy_jump_preserves_intensive_diff_witness": "statistical_thermodynamics",
    "CaeAxioms.Witnesses.nonuniform_stiffness_raw_gradient_spurious_negative_dissipation_witness": "statistical_thermodynamics",
    "CaeAxioms.Witnesses.conjugate_intensive_potential_psd_dissipation_and_duality_witness": "statistical_thermodynamics",
    "CaeAxioms.Witnesses.cross_split_global_norm_target_leakage_witness": "carrier_poly_vv",
    "CaeAxioms.Witnesses.no_hyper_reduction_fine_scan_lifecycle_inversion_witness": "carrier_poly_vv",
    "CaeAxioms.Witnesses.out_of_core_dormant_tile_zero_dirty_pages_witness": "finite_machine_arith",
    "CaeAxioms.Witnesses.macro_closure_five_layer_discrepancy_window_witness": "carrier_poly_vv",
    "CaeAxioms.Witnesses.finite_aperture_window_rearrangement_nonconfirmable_witness": "chaos_multiscale",
    "CaeAxioms.Witnesses.finite_order_truncation_higher_coupling_divergence_witness": "continuous_dae_pde",
    "CaeAxioms.Witnesses.quantum_prep_postselect_readout_lower_bound_witness": "finite_machine_arith",
    "CaeAxioms.Witnesses.galilean_boost_breaks_4d_euclidean_distance_witness": "relativity_spacetime",
    "CaeAxioms.Witnesses.unweighted_chart_pullback_integral_mismatch_witness": "diff_geom_measure",
    "CaeAxioms.Witnesses.metric_induced_volume_measure_pullback_invariance_witness": "diff_geom_measure",
}
_ORIG_WITNESS_DECL_FACETS: dict[str, str] = WITNESS_DECL_FACETS

# CaseWitnesses.lean 中归属纯逻辑根且严禁引入算术或布尔载体的见证声明集合（由 WITNESS_DECL_FACETS 单源派生）
LOGIC_ROOT_WITNESS_DECLS: frozenset[str] = frozenset(
    k for k, v in WITNESS_DECL_FACETS.items() if v == "logic_identifiability"
)
_ORIG_LOGIC_ROOT_WITNESS_DECLS: frozenset[str] = LOGIC_ROOT_WITNESS_DECLS

_LEAN_STRUCT_START_RE = re.compile(
    r"^\s*(?:(?:private|protected)\s+)?structure\s+([A-Za-z_][A-Za-z0-9_'.]*)\b.*\bwhere\s*$"
)
_LEAN_STRUCT_FIELD_RE = re.compile(r"^[ \t]+([A-Za-z_][A-Za-z0-9_']*)\s*:")


def _active_core_decl_facets() -> dict[str, str]:
    """动态读取当前生效的内核声明扇区登记表，兼容测试期对 lean_registry 或 lexicon_engine 中 CORE_DECL_FACETS 的属性替换与原地字典补丁。"""
    if CORE_DECL_FACETS is not _ORIG_CORE_DECL_FACETS:
        return CORE_DECL_FACETS
    le_mod = sys.modules.get("runtime.axioms.lexicon_engine") or sys.modules.get("lexicon_engine")
    if le_mod is not None:
        override = getattr(le_mod, "CORE_DECL_FACETS", None)
        if isinstance(override, dict):
            return override
    return CORE_DECL_FACETS


def _active_witness_decl_facets() -> dict[str, str]:
    """动态读取当前生效的见证声明扇区登记表，兼容测试期属性替换与原地字典补丁。"""
    if WITNESS_DECL_FACETS is not _ORIG_WITNESS_DECL_FACETS:
        return WITNESS_DECL_FACETS
    le_mod = sys.modules.get("runtime.axioms.lexicon_engine") or sys.modules.get("lexicon_engine")
    if le_mod is not None:
        override = getattr(le_mod, "WITNESS_DECL_FACETS", None)
        if isinstance(override, dict):
            return override
    return WITNESS_DECL_FACETS


def _active_logic_root_witness_decls() -> frozenset[str]:
    """动态读取当前生效的纯逻辑根见证声明集合，兼容测试期属性替换。"""
    if LOGIC_ROOT_WITNESS_DECLS is not _ORIG_LOGIC_ROOT_WITNESS_DECLS:
        return frozenset(LOGIC_ROOT_WITNESS_DECLS)
    le_mod = sys.modules.get("runtime.axioms.lexicon_engine") or sys.modules.get("lexicon_engine")
    if le_mod is not None:
        override = getattr(le_mod, "LOGIC_ROOT_WITNESS_DECLS", None)
        if isinstance(override, (set, frozenset)):
            return frozenset(override)
    return LOGIC_ROOT_WITNESS_DECLS


def _lean_ident(cid: str) -> str:
    return cid.replace("-", "_")


def _indent_lean_block(text: str, spaces: int = 2) -> list[str]:
    prefix = " " * spaces
    return [f"{prefix}{ln}" if ln.strip() else "" for ln in text.replace("\r\n", "\n").splitlines()]


def _format_lean_universe_max(uvars: list[str]) -> str:
    if not uvars:
        return "Type"
    if len(uvars) == 1:
        return f"Type {uvars[0]}"
    expr = uvars[-1]
    for u in reversed(uvars[:-1]):
        expr = f"(max {u} {expr})"
    return f"Type {expr}"


def _core_top_symbol(const_name: str) -> str | None:
    """将 CaeAxioms.Core.<Top>[.<proj>] 归一为顶层核心声明名 CaeAxioms.Core.<Top>。"""
    prefix = "CaeAxioms.Core."
    if not const_name.startswith(prefix):
        return None
    tail = const_name[len(prefix):]
    top = tail.split(".", 1)[0]
    return f"{prefix}{top}" if top else None


def _strip_lean_comments_and_strings(src: str) -> str:
    """移除 Lean 行注释、可嵌套块注释并抹空字符串字面量内容，保留换行结构以便精确解析公开声明。"""
    out: list[str] = []
    i = 0
    n = len(src)
    depth = 0
    in_str = False
    while i < n:
        ch = src[i]
        nxt = src[i + 1] if i + 1 < n else ""
        if depth > 0:
            if ch == "/" and nxt == "-":
                depth += 1
                i += 2
            elif ch == "-" and nxt == "/":
                depth -= 1
                i += 2
            else:
                if ch == "\n":
                    out.append("\n")
                i += 1
            continue
        if in_str:
            if ch == "\\" and i + 1 < n:
                if nxt == "\n":
                    out.append("\n")
                i += 2
                continue
            if ch == '"':
                in_str = False
                out.append('"')
            elif ch == "\n":
                out.append("\n")
            else:
                out.append(" ")
            i += 1
            continue
        if ch == '"':
            in_str = True
            out.append('"')
            i += 1
        elif ch == "/" and nxt == "-":
            depth = 1
            i += 2
        elif ch == "-" and nxt == "-":
            while i < n and src[i] != "\n":
                i += 1
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def _pop_lean_end_scope(scope_stack: list[tuple[str, str]], end_arg: str) -> None:
    """按 Lean 作用域语义弹出单段或多段 end 名称（支持 `end A.B` 逐段弹出）。"""
    if not scope_stack:
        return
    if not end_arg:
        scope_stack.pop()
        return
    parts = [p for p in end_arg.split(".") if p]
    if not parts:
        scope_stack.pop()
        return
    for seg in reversed(parts):
        if not scope_stack:
            break
        if scope_stack[-1][1] == seg:
            scope_stack.pop()
        else:
            idx = -1
            for k in range(len(scope_stack) - 1, -1, -1):
                if scope_stack[k][1] == seg:
                    idx = k
                    break
            if idx >= 0:
                del scope_stack[idx:]
            else:
                scope_stack.pop()


def _extract_lean_decls_from_file(fpath: Path, decl_re: re.Pattern[str]) -> set[str]:
    out: set[str] = set()
    if not fpath.is_file():
        return out
    raw_src = core.read_bounded_bytes(fpath, 4 * 1024 * 1024).decode("utf-8-sig").replace("\r\n", "\n")
    cleaned_lines = _strip_lean_comments_and_strings(raw_src).splitlines()

    scope_stack: list[tuple[str, str]] = []
    pending_vis = ""
    for line in cleaned_lines:
        stripped = line.strip()
        if not stripped:
            continue
        m_mod = _LEAN_MOD_ONLY_RE.match(line)
        if m_mod:
            pending_vis = m_mod.group(1)
            continue
        m_ns = _LEAN_NS_RE.match(line)
        if m_ns:
            pending_vis = ""
            for p in (seg for seg in m_ns.group(1).split(".") if seg):
                scope_stack.append(("namespace", p))
            continue
        m_sec = _LEAN_SEC_RE.match(line)
        if m_sec:
            pending_vis = ""
            sec_name = m_sec.group(1) or ""
            scope_stack.append(("section", sec_name))
            continue
        m_end = _LEAN_END_RE.match(line)
        if m_end:
            pending_vis = ""
            _pop_lean_end_scope(scope_stack, m_end.group(1) or "")
            continue
        m_decl = decl_re.match(line)
        if m_decl:
            vis = m_decl.group(1) or pending_vis
            pending_vis = ""
            if vis == "private":
                continue
            name = m_decl.group(3)
            prefix = ".".join(seg for kind, seg in scope_stack if kind == "namespace" and seg)
            qname = f"{prefix}.{name}" if prefix else name
            out.add(qname)
        else:
            if not stripped.startswith("@[") and stripped not in ("noncomputable", "unsafe", "partial"):
                pending_vis = ""
    return out


def _extract_lean_decls_with_re(lean_dir: Path, decl_re: re.Pattern[str]) -> set[str]:
    """从 CoreSignatures.lean、GeneratedLexicon.lean 与 CaseWitnesses.lean 提取全部匹配公开声明限定名。"""
    out: set[str] = set()
    for fname in ("CoreSignatures.lean", "GeneratedLexicon.lean", "CaseWitnesses.lean"):
        out.update(_extract_lean_decls_from_file(lean_dir / fname, decl_re))
    return out


def extract_lean_public_theorems(lean_dir: Path) -> set[str]:
    """从 CoreSignatures.lean、GeneratedLexicon.lean 与 CaseWitnesses.lean 提取全部公开定理的完整限定名。"""
    return _extract_lean_decls_with_re(lean_dir, _LEAN_DECL_RE)


def extract_lean_public_decls(lean_dir: Path) -> set[str]:
    """从 CoreSignatures.lean、GeneratedLexicon.lean 与 CaseWitnesses.lean 提取全部公开声明（定理、结构体、定义与缩写）。"""
    return _extract_lean_decls_with_re(lean_dir, _LEAN_ANY_DECL_RE)


def _resolve_theorem_facet(
    thm: str,
    by_cid: dict[str, dict[str, Any]],
) -> str | None:
    core_facets = _active_core_decl_facets()
    if thm in core_facets:
        return core_facets[thm]
    witness_facets = _active_witness_decl_facets()
    if thm in witness_facets:
        return witness_facets[thm]
    if thm.startswith("CaeAxioms.Generated."):
        tail = thm[len("CaeAxioms.Generated."):]
        m_thm = re.match(r"^(?:Concept|Pred|Hyp|thm|hyp)_(h_[0-9a-f]{12})(?:_nonempty)?$", tail)
        if m_thm:
            node = by_cid.get(m_thm.group(1))
            if node and isinstance(node.get("facets"), list) and node["facets"]:
                nfacets = [str(f).strip() for f in node["facets"] if str(f).strip()]
                if not nfacets:
                    return None
                if nfacets[0] == "logic_identifiability" and nfacets != ["logic_identifiability"]:
                    non_logic = [f for f in nfacets if f != "logic_identifiability"]
                    return non_logic[0] if non_logic else None
                return nfacets[0]
    return None


def _extract_lean_struct_fields(lean_dir: Path) -> set[str]:
    """从 Lean 源码中提取所有公开结构体的字段名集合，供参考手册反引号声明静态自检使用。"""
    fields: set[str] = set()
    for fname in ("CoreSignatures.lean", "GeneratedLexicon.lean", "CaseWitnesses.lean"):
        fpath = lean_dir / fname
        if not fpath.is_file():
            continue
        raw_src = core.read_bounded_bytes(fpath, 4 * 1024 * 1024).decode("utf-8-sig").replace("\r\n", "\n")
        cleaned_lines = _strip_lean_comments_and_strings(raw_src).splitlines()
        in_struct = False
        for line in cleaned_lines:
            if not line.strip():
                continue
            if _LEAN_STRUCT_START_RE.match(line):
                in_struct = not line.lstrip().startswith("private ")
                continue
            if in_struct:
                if line[0] in (" ", "\t"):
                    m_fld = _LEAN_STRUCT_FIELD_RE.match(line)
                    if m_fld:
                        fields.add(m_fld.group(1))
                else:
                    in_struct = False
    return fields
