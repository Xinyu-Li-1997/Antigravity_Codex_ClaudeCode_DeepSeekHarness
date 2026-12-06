# Copyright 2026 Xinyu Li (Xinyu-Li-1997)
# SPDX-License-Identifier: Apache-2.0
"""_axiom_lib.contract - 单源严格 Schema、双正交轴枚举、双哈希原语、单案文件锁与路径安全。"""

from __future__ import annotations

import contextlib
import datetime
import errno
import hashlib
import importlib.util
import json
import math
import os
import re
import stat
import tempfile
import threading
import time
import unicodedata
import uuid
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

# 一、核心拓扑常量、双正交轴与单源枚举

SCHEMA_VERSION = 3

PROFILES: Tuple[str, ...] = ("core", "cae")

CORE_STAGES: Tuple[str, ...] = (
    "L0_WELLFORMED",
    "L1_ROOT_CONSISTENCY",
    "L2_CONSTRAINT_ROLE",
    "L3_EMPIRICAL_EXIT",
)

STAGES: Tuple[str, ...] = (
    "S0_TYPING",
    "S1_ROOT_MEASURE",
    "S2_SYMMETRY_JUMP",
    "S3_CLOSURE_CONSTRAINT",
    "S4_LOCAL_SPECTRAL_VV",
)

ALL_STAGES: Tuple[str, ...] = CORE_STAGES + STAGES

PROFILE_STAGES: Dict[str, Tuple[str, ...]] = {
    "core": CORE_STAGES,
    "cae": STAGES,
}

ROOT_HALT_STAGES = frozenset({"S0_TYPING", "S1_ROOT_MEASURE", "S2_SYMMETRY_JUMP"})

PROFILE_ROOT_HALT_STAGES: Dict[str, frozenset[str]] = {
    "core": frozenset({"L0_WELLFORMED", "L1_ROOT_CONSISTENCY"}),
    "cae": ROOT_HALT_STAGES,
}

PROFILE_HOLD_STAGE: Dict[str, str] = {
    "core": "L2_CONSTRAINT_ROLE",
    "cae": "S3_CLOSURE_CONSTRAINT",
}

PROFILE_HOLD_STATE: Dict[str, str] = {
    "core": "HOLD_L2",
    "cae": "HOLD_S3",
}

# 双正交轴终态（核验完备度轴 × 目标断言轴）
VERIFICATION_LEVELS: Tuple[str, ...] = ("STRUCTURE_ONLY", "VERIFIED")
T_ASSERTION_LEVELS: Tuple[str, ...] = ("NO_T_ASSERTION", "T_ASSERTED")

VERIFIED_STATES = frozenset({"VERIFIED_NO_T", "VERIFIED_T_ASSERTED"})

TERMINAL_ADVANCE_BLOCK_STATES = frozenset({
    "STRUCTURE_PASSED",
    "VERIFIED_NO_T",
    "VERIFIED_T_ASSERTED",
    "HALT_CLOSURE_CONFLICT",
    "HALT_VV_CONFLICT",
    "REBASED",
    "DOWNGRADED_NEW_CLAIM",
    "DECLARED_UNDETERMINED",
})

LOCKED_HISTORY_STATES = frozenset({
    "HALT_ROOT_CONFLICT",
    "HALT_CLOSURE_CONFLICT",
    "HALT_VV_CONFLICT",
    "REBASED",
    "DOWNGRADED_NEW_CLAIM",
})

SUFFICIENT_CERTIFICATE_KINDS = frozenset({
    "exhaustive_domain",
    "artifact_bound_lean",
    "finite_probe_only",
})

PROBE_ROLES = frozenset({
    "standard",
    "adversarial_boundary",
    "exhaustive_domain",
})

REPLAY_STAGE_VERDICTS = frozenset({
    "consistent",
    "inconsistent",
    "insufficient_context",
})

CONSTRAINT_PROTOTYPES = frozenset({"I", "II", "III", "IV.1", "IV.2"})

ENCODING_REGIMES = frozenset({"static_multisort", "refined_subtype", "base_sort_predicate"})

CORE_LEAN_MODULES: Tuple[str, ...] = (
    "LogicCore",
    "ConvexDirectSum",
    "GalileanBox",
    "DissipationGeneric",
)

SEQUENT_LEAN_MODULES: Tuple[str, ...] = (
    "SequentCore",
    "MathSignatures",
    "MechanicsSignatures",
    "EpistemicSignatures",
)

PROFILE_LEAN_MODULES: Dict[str, Tuple[str, ...]] = {
    "core": ("LogicCore",),
    "cae": CORE_LEAN_MODULES,
    "sequent": SEQUENT_LEAN_MODULES,
}

# 一.8 保编号互斥七分原子角色（与 LogicCore.lean inductive ObjectiveRole 严格机械对齐）
OBJECTIVE_ROLES = frozenset({
    "iff",
    "sufficient_only",
    "necessary_only",
    "veto_only",
    "complementary_veto",
    "independent",
    "neg_sufficient",
})

COGNITIVE_ROLES = frozenset({"unclassified"})

LEGACY_ROLE_ALIASES: Dict[str, str] = {
    "veto": "veto_only",
    "non_decisive": "unclassified",
}

STANDARD_CLAIMS = frozenset({"A->T", "A->not_T", "not_A->T", "not_A->not_T"})

ROLE_IMPLIED_CLAIMS: Dict[str, frozenset[str]] = {
    "iff": frozenset({"A->T", "not_A->not_T"}),
    "sufficient_only": frozenset({"A->T"}),
    "necessary_only": frozenset({"not_A->not_T"}),
    "veto_only": frozenset({"A->not_T"}),
    "complementary_veto": frozenset({"A->not_T", "not_A->T"}),
    "independent": frozenset(),
    "neg_sufficient": frozenset({"not_A->T"}),
    "unclassified": frozenset(),
}

PARITY_TYPES = frozenset({"time_reversal_reversible", "time_reversal_dissipative"})

ENTROPY_SIGN_CONVENTIONS = frozenset({"concave_s_plus_ds_dU", "convex_eta_minus_deta_dU"})

QUANTIFIER_KINDS = frozenset({"forall", "exists"})

ONTOLOGY_MODES = frozenset({"continuum_thermo", "discrete_operator_or_rom"})

CARRIER_PROPAGATION_STATES = frozenset({
    "isolated_carrier_erratum",
    "derivation_propagated",
    "unverified",
})

PORTFOLIO_CLAIM_KINDS = frozenset({
    "core_proposition",
    "carrier_erratum",
    "auxiliary_lemma",
})

PORTFOLIO_RELATION_KINDS = frozenset({
    "depends_on",
    "mutually_exclusive",
    "juxtaposed",
})

IV1_MODES = frozenset({
    "universal_average_closure",
    "linear_projection_cross_image",
    "linear_projection_in_image",
})

BUILTIN_META_LEAN_MODULES = frozenset({
    "LogicCore",
    "ConvexDirectSum",
    "GalileanBox",
    "DissipationGeneric",
    "SequentCore",
    "MathSignatures",
    "MechanicsSignatures",
    "EpistemicSignatures",
})

EXIT_KINDS = frozenset({"nonperceivable_constraint", "sufficient_certificate", "evolution_decoupled"})
CORE_EXIT_KINDS = EXIT_KINDS | frozenset({"non_reflexive_textual"})
PROFILE_EXIT_KINDS: Dict[str, frozenset[str]] = {
    "core": CORE_EXIT_KINDS,
    "cae": EXIT_KINDS,
}

CORE_NON_FORMALIZED_ZONES = frozenset({
    "natural_language_extraction",
    "human_stakeholder_preference",
    "empirical_environment_drift",
    "reflexive_ecology",
})

CAE_EXTRA_NON_FORMALIZED_ZONES = frozenset({
    "schwartz_distribution",
    "sobolev_illposed",
    "kolmogorov_n_width",
    "subcontinuum_cluster",
    "empirical_validation_sensor",
})

PROFILE_NON_FORMALIZED_ZONES: Dict[str, frozenset[str]] = {
    "core": CORE_NON_FORMALIZED_ZONES,
    "cae": CORE_NON_FORMALIZED_ZONES | CAE_EXTRA_NON_FORMALIZED_ZONES,
}

NON_FORMALIZED_ZONES = PROFILE_NON_FORMALIZED_ZONES["cae"]

FEEDBACK_LAYERS = frozenset({"0", "1", "1.5", "2", "2E", "2M", "state_machine", "lean"})

ISSUE_KIND_PRIORITY: Dict[str, int] = {
    "ILL_FORMED": 5,
    "UNSAT": 4,
    "OVERREACH": 3,
    "UNDETERMINED": 2,
    "VV_FAILED": 1,
}

# 二、Lean 4 纯核门禁与受控真内核驱动 SHA-256 锁定

KERNEL_AUDIT_DRIVER_FILENAME = "KernelAudit.lean"
KERNEL_AUDIT_DRIVER_SHA256 = "4b14860bcb7007eed7424097225f6b6b675e115de936ffc3d58ac638faa38f94"
GOLDEN_LEAN_VERSION_PREFIX = "4.36."

FORBIDDEN_LEAN_TOKENS = (
    "sorry",
    "sorryAx",
    "admit",
    "axiom",
    "unsafe",
    "partial",
    "implemented_by",
    "extern",
    "extern_spec",
    "opaque",
    "csimp",
    "initialize",
    "builtin_initialize",
    "run_cmd",
    "run_meta",
    "skipKernelTC",
    "native_decide",
    "ofReduceBool",
    "trustCompiler",
    "macro",
    "macro_rules",
    "builtin_macro",
    "builtin_macro_rules",
    "elab",
    "elab_rules",
    "builtin_elab",
    "builtin_elab_rules",
    "syntax",
    "declare_syntax_cat",
    "notation",
    "builtin_notation",
    "infix",
    "infixl",
    "infixr",
    "prefix",
    "postfix",
    "variable",
    "include",
)

RESERVED_LOGIC_NAMES = frozenset({
    "Nonempty",
    "False",
    "True",
    "Not",
    "And",
    "Or",
    "Exists",
    "Eq",
    "Iff",
})

FORBIDDEN_LEAN_IMPORTS = ("Mathlib", "Batteries", "Aesop", "Std")

ALLOWED_LEAN_AXIOMS = frozenset({"propext", "Classical.choice", "Quot.sound"})

# Lean 4.36.x Windows 与 WSL2 双端实测锁定的四份内置骨架全部 139 条公开契约定理内核类型签名摘要（防空真签名掉包）
BUILTIN_GOLDEN_TYPE_HASHES: Dict[str, Dict[str, str]] = {
    "LogicCore": {
        "domainGuarded_nonempty": "de67f6d09231b54f",
        "domainGuarded_inhabited_eval": "5e079a6b3dd895bd",
        "strawson_russell_bivalent_collapse": "80e71d068be21f24",
        "semantic_trichotomy_exhaustive": "ca39d509951081ef",
        "semantic_trichotomy_disjoint": "c145bcdcd8cd697e",
        "identity_relock_theory_nonequiv": "9978b5621fc21e62",
        "definition_relaxation_violates_original": "3a68aab2fbfd9ef9",
        "forall_domain_antitone": "053526b4e947417f",
        "forall_domain_overreach_counterexample": "34d379a45b8b5e6f",
        "empty_domain_forall_not_entails_exists": "b2228a4bfdbcd2eb",
        "exists_not_entails_forall_counterexample": "3cc9f686b17dcb32",
        "admissibleConstraintProblem_nonempty": "d2d9b4b3029a0d7a",
        "disjunctive_guard_not_entails_domain": "5ddfead3df6e62b8",
        "branchSign_nonempty": "430c4e05d05b82e1",
        "objectiveRole_nonempty": "52ad6270db9f1be3",
        "entails_neg_iff_contrapositive": "5b20862e760bcf46",
        "branch_pos_iff_cells": "18d177fba1a5bfd4",
        "branch_neg_iff_cells": "4fe8d276a383d527",
        "constraint_seven_way_exhaustive": "6e0da20f12411ed8",
        "constraint_role_unique": "fe8826832995392a",
        "validOccupancy_iff_seven_patterns": "308fa60a6cad3ade",
        "exists_role_iff": "c109fafc8ae4cf74",
        "exists_role_sufficientOnly": "6a5d2bd0852351ab",
        "exists_role_necessaryOnly": "6f1e328f26c4c442",
        "exists_role_vetoOnly": "342803ca5bbe6062",
        "exists_role_complementaryVeto": "d4b7d95e6f2a1117",
        "exists_role_independent": "6d2b10c746fdf256",
        "exists_role_negSufficient": "6df39c4868b29dbc",
        "admissiblePairProblem_nonempty": "7b056b851c085f89",
        "pair_three_way_exhaustive": "06b3f41a448259c3",
        "pair_three_way_disjoint": "59c15d87735012d5",
        "unsat_monotone_superset": "204850ed00a6a5ae",
        "monotonePremiseChain_nonempty": "086d8834cd98408e",
        "chain_model_antitone": "f75807d7a5dda28e",
        "earliest_root_conflict_unique": "03acc0ef83160a47",
        "exists_earliest_root_conflict": "9739d14d6069f266",
        "root_conflict_propagates_all_downstream": "b194d74b721aeef6",
        "surviving_unsat_core_blocks_repair": "5a27dc3820987041",
        "finite_module_repair_must_hit_core": "1eb57d092afd214a",
        "finite_module_repair_drops_core_member": "633b559c5f1c1dd5",
        "branch_symptom_erasure_counterexample": "7f3e746dcb10e533",
        "diamond_joint_conflict_no_single_bad_node": "bdedf0ec5c1b91a5",
        "noninjective_map_no_left_inverse_on_fiber": "8410782a034aee7c",
        "same_repr_checker_cannot_separate_mixed_fiber": "b0bca3e61a34e6b0",
    },
    "ConvexDirectSum": {
        "orderedCommRingSpec_nonempty": "1ebeeedb0be978c5",
        "lt_irrefl": "28fb5512577ddb09",
        "lt_ne": "aee3d064bbe5695c",
        "zero_ne_one": "f5d8447c714c5721",
        "add_zero": "0c1d7d2dc11c903b",
        "neg_add": "cf0584d06dbf104d",
        "add_mul": "226f7b0a1e80991b",
        "mul_zero": "6422761c4ccf5040",
        "neg_unique": "115f0a1ecab6e67d",
        "mul_neg": "2ce0faec10291e0c",
        "neg_mul": "27780314b1b7e784",
        "neg_neg": "83739d5a90129475",
        "neg_add_dist": "f8cbdf2116af07c7",
        "add_cancel_left": "bf993e7ba4ed3983",
        "sub_ne_zero_of_ne": "35c98930e4274edc",
        "ne_of_sub_pos": "0c8db063ca56b887",
        "directSumDecomp_nonempty": "83a5997e856257df",
        "vzero_add": "6ae094fdb5b5a3ce",
        "vneg_add": "7b169e90df8e3666",
        "vneg_unique": "9bff610e199bffe8",
        "proj0_zero": "38ed83f831700450",
        "proj0_vneg": "92b5635d8288715e",
        "directSum_decomp_exists": "fcf1661b3475d289",
        "directSum_decomp_unique": "11d1b42869cfb0ee",
        "convex_shrink_preserves_proj0": "f17e6560683d4834",
        "weighted_convex_quadratic_gap": "e246079453ab7344",
        "convex_quadratic_gap_strict_pos": "1f27950a73d2956e",
        "convex_quadratic_gap_ne": "57fb18979c913ca7",
        "intRingSpec_quadratic_gap_witness": "8c676a1e095417e8",
        "double_limit_contradiction": "7adf490a6840d96f",
        "double_limit_from_eventual_vanish": "1112c3716a4717f9",
        "double_limit_premises_individually_satisfiable": "135d234628a9c5eb",
        "scalar_functional_monotone_not_implies_positivity_or_conservation": "edcadc4763548079",
        "conservation_and_positivity_not_implies_scalar_functional_monotone": "fedd07fc831079cd",
        "scalar_functional_positivity_conservation_jointly_satisfiable": "6cc6daa3413a741c",
    },
    "GalileanBox": {
        "ringSpec_nonempty": "c79636dbea2939c7",
        "lt_irrefl": "a54d7f4bab7f92d5",
        "lt_ne": "ddbe244450174393",
        "zero_ne_one": "a71a150b288737db",
        "add_zero": "1852ca8337c6f94e",
        "neg_add": "7aa3700df1b9189a",
        "not_le_neg_one": "d8e33faf597ea77c",
        "add_mul": "2234a864f803abfd",
        "mul_zero": "4e65e58850ab67c7",
        "zero_mul": "e92e70a25c9f91ac",
        "neg_unique": "a6d044e049da4454",
        "mul_neg": "1e7ba010f994216f",
        "neg_mul": "4c94a8dcf0ff5705",
        "neg_neg": "8b524d46088dda26",
        "neg_zero": "16d6178b01fd5f16",
        "neg_add_dist": "78c3d4f17c993a0f",
        "two_mul": "022e9a2869514656",
        "sumList_add": "e8f26e9688f966bf",
        "sumList_zero": "b707a0bce7a990ef",
        "antisym_contact_exchange_cancels": "37cf91fb6c1da608",
        "coincident_interface_merged_balance": "8f64a38685a89e13",
        "galileanState_nonempty": "0928732ec977873c",
        "positiveMeasureBox_nonempty": "1f50f741cc234d88",
        "box_mass_ne_zero": "d9c8bc4bf4745067",
        "box_vol_pos": "53ebc180863066e7",
        "box_vol_ne_zero": "b43bb623a3ab7e1a",
        "galilean_boost_zero": "7e90a09bca685c75",
        "galilean_boost_linear_add": "fe3345cde873e8e1",
        "galilean_boost_linear_smul": "5a4a0953977608f8",
        "galilean_group_composition": "8a72f747ce2106ee",
        "internal_energy_galilean_invariant": "1f8e807ee07b43e3",
        "galilean_com_frame_unique": "846e899281dad2e4",
        "positiveMeasureBox_com_witness": "ca1bf997c15cd772",
        "galilean_com_frame_unit_mass_witness": "9df099487c9ead61",
        "parallel_axis_internal_energy": "7f43beb9f9b49921",
        "comoving_flux_cancels_translational_work": "c109d02917c45a40",
        "comoving_flux_standard_bulk_purification": "58f6e769eee5c005",
    },
    "DissipationGeneric": {
        "ringSpec_nonempty": "95835f4fd2dc4915",
        "lt_irrefl": "fcff23500d81a7aa",
        "lt_ne": "057ecc1d0fbd4c7a",
        "zero_ne_one": "bf0cf10ac7691236",
        "add_zero": "5c118991b15dacab",
        "neg_add": "4ed5b62dafefa510",
        "not_le_neg_one": "715f21f99822ed14",
        "add_mul": "cb31e7e1f2cc3391",
        "mul_zero": "a0058defbdf69c12",
        "zero_mul": "708346cfad322661",
        "vec2_nonempty": "78809b6b44c982da",
        "mat2_nonempty": "acc166c630eb1d88",
        "antisym_quadratic_zero": "b4f93525cd10defd",
        "antisym_nontrivial_witness": "4b493393d0fd57ca",
        "quadForm2_double_eq_sym_part": "35ab486381c0131c",
        "finite_diff_onsager_nonneg": "c42e1ba4e47a1e40",
        "finite_diff_onsager_symmetric_psd_nonneg": "8063867db746415d",
        "vec3_nonempty": "b3f0f473e7205569",
        "genericOperatorSystem_nonempty": "e84cd1fbce1d5ac2",
        "genericSystem_nonempty": "87291ee074cba051",
        "generic_double_degeneracy_laws": "da7ed599ef0c55a4",
        "generic_operator_implies_double_degeneracy": "5f74d382d62cf53b",
        "genericOperatorSystem_nontrivial_active_witness": "c38c630501d917a9",
    },
}

SEQUENT_REQUIRED_THEOREMS: Dict[str, Tuple[str, ...]] = {
    "SequentCore": (
        "stepSourceTag_nonempty",
        "guardedOperator_nonempty",
        "uniqueSelectionSpec_nonempty",
        "countermodelWitness_nonempty",
        "sequent_id",
        "sequent_comp",
        "subst_sequent_transport",
        "port_eq_transport",
        "guarded_eval_witness",
        "unique_selection_well_defined",
        "countermodel_refutes_sequent",
        "refutation_contagion_forward",
        "taint_propagates_forward",
        "premise_deficit_relock",
        "forall_guard_contravariant",
        "exists_guard_covariant",
        "forall_guard_overreach_refuted",
        "quantifier_swap_exists_forall_refuted",
        "empty_refined_domain_no_exists",
    ),
    "MathSignatures": (
        "coerciveBridgeSig_nonempty",
        "inverseStabilitySig_nonempty",
        "idempotentProjSig_nonempty",
        "preorder_monotone_narrow_sublevel",
        "coercive_bridge_sublevel_to_error",
        "unbridged_contraction_not_entails_accuracy",
        "inverse_stability_residual_to_error",
        "zero_residual_without_injectivity_not_unique",
        "pointwise_not_uniform_quantifier_order",
        "idempotent_proj_preserves_base_component",
        "curved_parabola_chord_midpoint_off_manifold",
        "local_tangent_global_extrapolation_refuted",
    ),
    "MechanicsSignatures": (
        "posMeasureCarrier_nonempty",
        "reversibleAdiabaticSig_nonempty",
        "onsagerExchangeSig_nonempty",
        "posMeasureCarrier_vol_pos",
        "posMeasureCarrier_blocks_zero_volume",
        "extensive_antisym_flux_cancels",
        "phase_change_blocks_zero_pressure_jump",
        "phase_change_momentum_jump_witness",
        "reversible_adiabatic_no_strict_dissipation",
        "onsager_finite_diff_dissipation_nonneg",
        "functional_contraction_decoupled_from_dissipation",
    ),
    "EpistemicSignatures": (
        "lossyReprChannel_nonempty",
        "holisticTestBundle_nonempty",
        "factored_gate_indistinguishable_on_fiber",
        "mixed_fiber_blocks_any_factored_gate",
        "multi_agent_same_repr_conjunction_still_factored",
        "multi_agent_loop_cannot_certify_mixed_fiber",
        "duhem_quine_mismatch_refutes_conjunction_only",
        "duhem_quine_mismatch_not_unique_to_hyp",
        "sufficient_certificate_positive_assertion",
    ),
}

REQUIRED_THEOREMS: Dict[str, Tuple[str, ...]] = {
    **{mod: tuple(sigs.keys()) for mod, sigs in BUILTIN_GOLDEN_TYPE_HASHES.items()},
    **SEQUENT_REQUIRED_THEOREMS,
}

LOGIC_CORE_GOLDEN_TYPE_HASHES: Dict[str, str] = BUILTIN_GOLDEN_TYPE_HASHES["LogicCore"]

# Lean 4.36.x 四份内置骨架全部 44 条用户定义（type + value）与 17 个归纳/结构体（type + ctors）黄金核验摘要（防保留定理签名但退化定义体）
BUILTIN_GOLDEN_DEFN_HASHES: Dict[str, Dict[str, str]] = {
    "LogicCore": {
        "CaeAxioms.LogicCore.PairJuxtaposed": "48a48498a773f544",
        "CaeAxioms.LogicCore.HasRole": "820a0292cc9bf6a5",
        "CaeAxioms.LogicCore.IsEarliestRootConflict": "b1fb700ae6467774",
        "CaeAxioms.LogicCore.SemanticallyUndetermined": "3ff3a339c5276d67",
        "CaeAxioms.LogicCore.applyGuarded": "9250492ad39650cc",
        "CaeAxioms.LogicCore.Extend": "683c928c329a6578",
        "CaeAxioms.LogicCore.Entails": "43512db35803706f",
        "CaeAxioms.LogicCore.Satisfiable": "936319b357600018",
        "CaeAxioms.LogicCore.Theory": "27d1a77ba13920b6",
        "CaeAxioms.LogicCore.Unsat": "8a1457b681986d45",
        "CaeAxioms.LogicCore.BranchHolds": "6e7b7efaf395579b",
        "CaeAxioms.LogicCore.roleSigns": "73df6900b701a100",
        "CaeAxioms.LogicCore.ConjoinMods": "c54aec398567da03",
        "CaeAxioms.LogicCore.WithProp": "e2ad8eabfa735afb",
        "CaeAxioms.LogicCore.PairSubordinate": "01d0f0a9c7d2cb9c",
        "CaeAxioms.LogicCore.PairMutuallyExclusive": "bafc2cd360daff5a",
        "CaeAxioms.LogicCore.SemanticallyDetermined": "f7f618405c7b85e1",
        "CaeAxioms.LogicCore.KeptTheory": "70696b240e3a704a",
        "CaeAxioms.LogicCore.validOccupancy": "58b39336271617c6",
    },
    "ConvexDirectSum": {
        "CaeAxioms.ConvexDirectSum.sub": "a50c15d6610484cf",
        "CaeAxioms.ConvexDirectSum.intRingSpec": "3d9a3e7f303dd13c",
        "CaeAxioms.ConvexDirectSum.quadFunctional": "9a888c9417493b6c",
        "CaeAxioms.ConvexDirectSum.vsub": "004efd23647e6b4f",
    },
    "GalileanBox": {
        "CaeAxioms.GalileanBox.two": "a1e52e6fba4aad0e",
        "CaeAxioms.GalileanBox.stateAdd": "38e68202a76ca87d",
        "CaeAxioms.GalileanBox.relativeFlux": "42148b1bbe955c97",
        "CaeAxioms.GalileanBox.totalExchange": "4a72b89277212f81",
        "CaeAxioms.GalileanBox.intRing": "9a947354b4d9ee82",
        "CaeAxioms.GalileanBox.stateSmul": "2bc503e1833ccb16",
        "CaeAxioms.GalileanBox.galileanBoost": "0f9daee635b7b8c5",
        "CaeAxioms.GalileanBox.scaledInternalEnergy": "dd18cf1fad5060f5",
        "CaeAxioms.GalileanBox.sub": "f21317c359231cbd",
        "CaeAxioms.GalileanBox.sumList": "ccbd18aec256f221",
    },
    "DissipationGeneric": {
        "CaeAxioms.DissipationGeneric.quadForm2": "fc5ced0f05d39b4d",
        "CaeAxioms.DissipationGeneric.GenericOperatorSystem.toGenericSystem": "9edaee491550bf0e",
        "CaeAxioms.DissipationGeneric.matTranspose2": "28719c044e6896d5",
        "CaeAxioms.DissipationGeneric.matVec2": "0aea49f6dd3a5447",
        "CaeAxioms.DissipationGeneric.matAdd2": "33d59fae3d7e4a68",
        "CaeAxioms.DissipationGeneric.vecSub2": "1dce32f73231463e",
        "CaeAxioms.DissipationGeneric.inner2": "c639629547c6e8ec",
        "CaeAxioms.DissipationGeneric.inner3": "bfe50bda4f1567a2",
        "CaeAxioms.DissipationGeneric.activeGenericOpInt": "e204b7fe9ebdbce9",
        "CaeAxioms.DissipationGeneric.vec3Add": "4e813bf1844fadaf",
        "CaeAxioms.DissipationGeneric.intRing": "ff38bbe4307b7c27",
    },
}

BUILTIN_GOLDEN_IND_HASHES: Dict[str, Dict[str, str]] = {
    "LogicCore": {
        "CaeAxioms.LogicCore.AdmissibleConstraintProblem": "96ff0dc0e1d7991a",
        "CaeAxioms.LogicCore.BranchSign": "777c678321802d62",
        "CaeAxioms.LogicCore.AdmissiblePairProblem": "cc550574b5b509d4",
        "CaeAxioms.LogicCore.DomainGuarded": "29aa24ddfdf4863d",
        "CaeAxioms.LogicCore.ObjectiveRole": "33183ad53a813658",
        "CaeAxioms.LogicCore.MonotonePremiseChain": "c9dd8f802358831b",
    },
    "ConvexDirectSum": {
        "CaeAxioms.ConvexDirectSum.OrderedCommRingSpec": "2b822f291a2806a1",
        "CaeAxioms.ConvexDirectSum.DirectSumDecomp": "a4f5d0f77d619ebb",
    },
    "GalileanBox": {
        "CaeAxioms.GalileanBox.GalileanState": "e003fdc1dfd1de49",
        "CaeAxioms.GalileanBox.PositiveMeasureBox": "0327b33ad01fafa1",
        "CaeAxioms.GalileanBox.RingSpec": "fb86a6540fff7bfa",
    },
    "DissipationGeneric": {
        "CaeAxioms.DissipationGeneric.Vec2": "3d48838255f9d621",
        "CaeAxioms.DissipationGeneric.Mat2": "66a5c647dffba9ed",
        "CaeAxioms.DissipationGeneric.GenericOperatorSystem": "5612d97fc2ef9f35",
        "CaeAxioms.DissipationGeneric.Vec3": "a6dedd0b64362ba2",
        "CaeAxioms.DissipationGeneric.GenericSystem": "9acd16af018c3dc9",
        "CaeAxioms.DissipationGeneric.RingSpec": "a24eae89e71e770d",
    },
}

# 三、单源关口字段表与净室复演包可见性（carry | strip）

_COMMON_STAGE_FIELDS: Dict[str, str] = {
    "witnesses": "carry",
    "non_formalized_zones": "carry",
    "scope_exclusions": "carry",
    "verdict": "strip",
    "conflict_summary": "strip",
    "notes": "strip",
}

STAGE_FIELD_SPECS: Dict[str, Dict[str, str]] = {
    "L0_WELLFORMED": {
        **_COMMON_STAGE_FIELDS,
        "encoding_regime": "carry",
        "carrier_vs_proposition_checked": "strip",
        "carrier_propagation": "strip",
        "carrier_isolation_witnesses": "carry",
        "wellformed_guards": "carry",
        "definitions": "carry",
    },
    "L1_ROOT_CONSISTENCY": {
        **_COMMON_STAGE_FIELDS,
        "root_premises_satisfiable": "strip",
        "modules": "carry",
        "boundary_contracts": "carry",
        "alternative_branches_isolated": "strip",
        "symptom_erasure_detected": "strip",
    },
    "L2_CONSTRAINT_ROLE": {
        **_COMMON_STAGE_FIELDS,
        "decision_basis_explicit": "strip",
        "decision_basis_witnesses": "carry",
        "declared_constraints": "carry",
        "constraint_pairs": "carry",
        "comparisons": "carry",
        "quantifier_scopes": "carry",
        "pseudo_moderation_detected": "strip",
    },
    "L3_EMPIRICAL_EXIT": {
        **_COMMON_STAGE_FIELDS,
        "internal_verification": "carry",
        "external_validation": "carry",
        "construction_inputs": "carry",
        "evaluation_inputs": "carry",
        "positive_inference_audit": "strip",
        "review_exit": "carry",
    },
    "S0_TYPING": {
        **_COMMON_STAGE_FIELDS,
        "encoding_regime": "carry",
        "carrier_vs_proposition_checked": "strip",
        "carrier_propagation": "strip",
        "carrier_isolation_witnesses": "carry",
        "domain_guards": "carry",
        "definitions": "carry",
    },
    "S1_ROOT_MEASURE": {
        **_COMMON_STAGE_FIELDS,
        "ontology_mode": "carry",
        "carrier_propagation": "strip",
        "carrier_isolation_witnesses": "carry",
        "measure_checks": "carry",
        "root_premises_satisfiable": "strip",
        "modules": "carry",
        "boundary_contracts": "carry",
        "alternative_branches_isolated": "strip",
        "symptom_erasure_detected": "strip",
    },
    "S2_SYMMETRY_JUMP": {
        **_COMMON_STAGE_FIELDS,
        "ontology_mode": "carry",
        "symmetry_group": "carry",
        "formulation_type": "carry",
        "mixed_symmetry_groups": "strip",
        "state_dim": "carry",
        "independent_jump_relations": "carry",
        "extra_jump_proven_compatible": "strip",
        "overdetermined_jump_conflict": "strip",
    },
    "S3_CLOSURE_CONSTRAINT": {
        **_COMMON_STAGE_FIELDS,
        "closure_assumptions_explicit": "strip",
        "closure_witnesses": "carry",
        "declared_constraints": "carry",
        "constraint_pairs": "carry",
        "comparisons": "carry",
        "quantifier_scopes": "carry",
        "pseudo_moderation_detected": "strip",
        "mechanisms": "carry",
        "entropy_sign_convention": "carry",
        "operator_sign_consistent": "strip",
    },
    "S4_LOCAL_SPECTRAL_VV": {
        **_COMMON_STAGE_FIELDS,
        "verification": "carry",
        "validation": "carry",
        "calibration_datasets": "carry",
        "validation_datasets": "carry",
        "residual_error_separated": "strip",
        "residual_error_witnesses": "carry",
        "positive_inference_audit": "strip",
        "review_exit": "carry",
        "is_surrogate_or_rom": "carry",
        "strong_classical_baseline": "carry",
        "strong_classical_baseline_witnesses": "carry",
        "offline_cost_included": "strip",
        "offline_cost_witnesses": "carry",
        "online_complexity_decoupled": "strip",
        "online_complexity_witnesses": "carry",
        "subspace_coverage_verified": "strip",
        "subspace_coverage_witnesses": "carry",
        "lifecycle_breakeven_witnesses": "carry",
    },
}

REVIEW_EXIT_FIELD_VISIBILITY: Dict[str, str] = {
    "exit_kind": "strip",
    "target_exogenous": "strip",
    "target_exogeneity_basis": "carry",
    "target_exogeneity_witnesses": "carry",
    "shares_representation_with_generator": "strip",
    "has_external_executor": "strip",
    "executor_witnesses": "carry",
    "sufficient_certificate_kind": "strip",
    "claimed_domain": "carry",
    "bridge_premise_ref": "carry",
    "bridge_witnesses": "carry",
    "actual_state_in_reachable_domain": "strip",
    "actual_state_accepted": "strip",
    "acceptance_witnesses": "carry",
    "exit_basis_ref": "carry",
    "exit_witnesses": "carry",
}

RAW_HASH_SENSITIVE_EXTS = frozenset({
    ".sh", ".bash", ".zsh", ".ps1", ".bat", ".cmd",
    ".olean", ".exe", ".dll", ".so", ".pyd", ".bin",
})

RAW_HASH_SENSITIVE_NAMES = frozenset({
    ".gitattributes",
    ".editorconfig",
})

_IO_REPARSE_TAG_SYMLINK = getattr(stat, "IO_REPARSE_TAG_SYMLINK", 0xA000000C)
_IO_REPARSE_TAG_MOUNT_POINT = getattr(stat, "IO_REPARSE_TAG_MOUNT_POINT", 0xA0000003)
_IO_REPARSE_TAG_APPEXECLINK = getattr(stat, "IO_REPARSE_TAG_APPEXECLINK", 0x8000001B)
_IO_REPARSE_TAG_LX_SYMLINK = 0xA000001D

_WIN_LINK_REPARSE_TAGS = frozenset({
    _IO_REPARSE_TAG_SYMLINK,
    _IO_REPARSE_TAG_MOUNT_POINT,
    _IO_REPARSE_TAG_APPEXECLINK,
    _IO_REPARSE_TAG_LX_SYMLINK,
})

_WIN_SAFE_NONLINK_REPARSE_TAGS = frozenset({
    0x80000013,  # IO_REPARSE_TAG_DEDUP
    0x80000017,  # IO_REPARSE_TAG_WOF
    *(0x9000001A | (i << 12) for i in range(16)),  # IO_REPARSE_TAG_CLOUD*
})

_UGUARD_CORE: Any = None
_UGUARD_CORE_PATH: Optional[Path] = None
_UGUARD_CORE_CHECKED = False
_UGUARD_CORE_LOCK = threading.Lock()

_NONINTERACTIVE_ENV = {
    "GIT_PAGER": "cat",
    "PAGER": "cat",
    "LESS": "-FRX",
    "GCM_INTERACTIVE": "never",
    "PYTHONDONTWRITEBYTECODE": "1",
}


class GateError(Exception):
    """带有结构化错误码的状态机异常。"""

    def __init__(self, code: str, message: str, details: Optional[Dict[str, Any]] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}


# 四、单源严格类型解码原语（杜绝 bool 冒充 int、字符串真值强转与未知键放行）


def reject_unknown_fields(obj: Dict[str, Any], allowed_keys: Iterable[str], field_path: str) -> None:
    allowed = set(allowed_keys)
    unknown = sorted(k for k in obj.keys() if k not in allowed)
    if unknown:
        raise GateError(
            "SCHEMA_UNKNOWN_FIELD",
            f"{field_path} 包含未声明的未知字段: {unknown}",
            {"field": field_path, "unknown_fields": unknown, "allowed_fields": sorted(allowed)},
        )


def strict_bool(value: Any, field_path: str, *, default: Optional[bool] = None) -> bool:
    if value is None and default is not None:
        return default
    if type(value) is not bool:
        raise GateError(
            "SCHEMA_TYPE_ERROR",
            f"{field_path} 必须为精确布尔值（true/false），收到 {type(value).__name__}: {value!r}",
            {"field": field_path, "expected": "bool", "actual_type": type(value).__name__},
        )
    return value


def strict_int(
    value: Any,
    field_path: str,
    *,
    min_value: Optional[int] = None,
    max_value: Optional[int] = None,
) -> int:
    if isinstance(value, bool):
        raise GateError(
            "SCHEMA_TYPE_ERROR",
            f"{field_path} 必须为整数，禁止使用布尔值 {value!r} 冒充整数",
            {"field": field_path, "expected": "int", "actual_type": "bool", "reason": "bool_not_allowed_for_int"},
        )
    if type(value) is not int:
        raise GateError(
            "SCHEMA_TYPE_ERROR",
            f"{field_path} 必须为整数，收到 {type(value).__name__}: {value!r}",
            {"field": field_path, "expected": "int", "actual_type": type(value).__name__},
        )
    if min_value is not None and value < min_value:
        raise GateError(
            "SCHEMA_VALUE_ERROR",
            f"{field_path} 必须 >= {min_value}，收到 {value}",
            {"field": field_path, "min_value": min_value, "actual": value},
        )
    if max_value is not None and value > max_value:
        raise GateError(
            "SCHEMA_VALUE_ERROR",
            f"{field_path} 必须 <= {max_value}，收到 {value}",
            {"field": field_path, "max_value": max_value, "actual": value},
        )
    return value


def strict_str(
    value: Any,
    field_path: str,
    *,
    non_empty: bool = True,
    allowed: Optional[Iterable[str]] = None,
    default: Optional[str] = None,
) -> str:
    if value is None and default is not None:
        return default
    if not isinstance(value, str):
        raise GateError(
            "SCHEMA_TYPE_ERROR",
            f"{field_path} 必须为字符串，收到 {type(value).__name__}: {value!r}",
            {"field": field_path, "expected": "str", "actual_type": type(value).__name__},
        )
    cleaned = value.strip()
    if non_empty and not cleaned:
        raise GateError(
            "SCHEMA_VALUE_ERROR",
            f"{field_path} 必须为非空字符串",
            {"field": field_path},
        )
    if allowed is not None:
        allowed_set = set(allowed)
        if cleaned not in allowed_set:
            raise GateError(
                "SCHEMA_VALUE_ERROR",
                f"{field_path} 值非法: {cleaned!r}（允许值: {sorted(allowed_set)}）",
                {"field": field_path, "allowed": sorted(allowed_set), "actual": cleaned},
            )
    return cleaned


def strict_str_list(
    value: Any,
    field_path: str,
    *,
    non_empty: bool = False,
    allowed: Optional[Iterable[str]] = None,
    allow_none: bool = True,
) -> List[str]:
    if value is None:
        if allow_none and not non_empty:
            return []
        raise GateError("SCHEMA_TYPE_ERROR", f"{field_path} 必须为非空字符串数组", {"field": field_path, "expected": "list[str]"})
    if not isinstance(value, list):
        raise GateError(
            "SCHEMA_TYPE_ERROR",
            f"{field_path} 必须为字符串数组（禁止传裸字符串或其他类型），收到 {type(value).__name__}",
            {"field": field_path, "expected": "list[str]", "actual_type": type(value).__name__},
        )
    allowed_set = set(allowed) if allowed is not None else None
    out: List[str] = []
    for idx, item in enumerate(value, 1):
        s = strict_str(item, f"{field_path}[{idx}]", non_empty=True, allowed=allowed_set)
        out.append(s)
    if non_empty and not out:
        raise GateError("SCHEMA_VALUE_ERROR", f"{field_path} 不能为空数组", {"field": field_path})
    return out


# 五、路径安全、双哈希策略、文本归一化、单案提交锁与原子 JSON 落盘


def _normalize_claim_text(text: str) -> str:
    nfkc = unicodedata.normalize("NFKC", str(text or ""))
    collapsed = re.sub(r"\s+", " ", nfkc).strip()
    return collapsed.casefold()


def _camel_to_snake(name: str) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", name).lower()


def _bootstrap_is_link(path: Path) -> bool:
    p = path if isinstance(path, Path) else Path(path)
    try:
        st = p.lstat()
    except OSError:
        return False
    mode = getattr(st, "st_mode", None)
    if isinstance(mode, int) and not isinstance(mode, bool) and stat.S_ISLNK(mode):
        return True
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    attrs = getattr(st, "st_file_attributes", 0)
    if not (isinstance(attrs, int) and not isinstance(attrs, bool) and (attrs & reparse_flag)):
        return False
    tag = getattr(st, "st_reparse_tag", None)
    if not isinstance(tag, int) or isinstance(tag, bool) or tag == 0:
        return True
    if tag in _WIN_LINK_REPARSE_TAGS:
        return True
    if tag in _WIN_SAFE_NONLINK_REPARSE_TAGS:
        return False
    return True


def _has_unsafe_link_chain(path: Path) -> bool:
    abs_p = Path(os.path.abspath(str(path)))
    return any(_bootstrap_is_link(part) for part in (*reversed(abs_p.parents), abs_p))


def _load_uguard_core() -> Any:
    """按受控安装布局与可信仓内锚点加载全仓唯一共享原语 uguard_core.py（绝不无上界遍历父目录）。"""
    global _UGUARD_CORE, _UGUARD_CORE_PATH, _UGUARD_CORE_CHECKED
    if _UGUARD_CORE_CHECKED:
        return _UGUARD_CORE
    with _UGUARD_CORE_LOCK:
        if _UGUARD_CORE_CHECKED:
            return _UGUARD_CORE
        here = Path(os.path.abspath(str(Path(__file__))))
        candidates: List[Path] = [here.parent / "uguard_core.py"]
        # 安装态插件目录布局 .../plugins/user-guard/skills/cae-axioms/scripts/_axiom_lib/contract.py
        if (
            len(here.parents) > 5
            and here.parents[4].name == "user-guard"
            and here.parents[5].name == "plugins"
            and not _has_unsafe_link_chain(here.parents[4])
        ):
            candidates.append(here.parents[4] / "hooks" / "_lib" / "uguard_core.py")
        # 仓内开发态布局 <repo>/template/user-guard/skills/cae-axioms/scripts/_axiom_lib/contract.py
        if (
            len(here.parents) > 6
            and here.parents[4].name == "user-guard"
            and here.parents[5].name == "template"
        ):
            repo_root = here.parents[6]
            install_py = repo_root / "install.py"
            plugin_json = repo_root / "template" / "user-guard" / "plugin.json"
            if (
                install_py.is_file()
                and plugin_json.is_file()
                and not _has_unsafe_link_chain(install_py)
                and not _has_unsafe_link_chain(plugin_json)
            ):
                candidates.append(repo_root / "template" / "user-guard" / "hooks" / "_lib" / "uguard_core.py")
        loaded: Any = None
        loaded_path: Optional[Path] = None
        seen: Set[str] = set()
        for cand in candidates:
            key = str(cand)
            if key in seen:
                continue
            seen.add(key)
            try:
                if not cand.is_file() or _has_unsafe_link_chain(cand):
                    continue
                spec = importlib.util.spec_from_file_location("_uguard_core_axioms", cand)
                if spec is None or spec.loader is None:
                    continue
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                loaded = mod
                loaded_path = cand.resolve()
                break
            except (OSError, ImportError, SyntaxError, ValueError, RuntimeError):
                continue
        _UGUARD_CORE = loaded
        _UGUARD_CORE_PATH = loaded_path
        _UGUARD_CORE_CHECKED = True
        return loaded


def get_uguard_core() -> Any:
    return _load_uguard_core()


def _is_link_or_reparse(path: Path) -> bool:
    core = _load_uguard_core()
    if core is not None:
        return bool(core.is_reparse_or_link(path))
    return _bootstrap_is_link(path)


def _reject_links(path: Path, *, label: str = "路径") -> Path:
    expanded = path.expanduser()
    if ".." in expanded.parts:
        raise GateError("UNSAFE_PATH", f"{label}不允许包含未解析的上级目录引用: {path}")
    absolute = expanded.absolute()
    for ancestor in (*reversed(absolute.parents), absolute):
        if os.path.lexists(ancestor) and _is_link_or_reparse(ancestor):
            raise GateError("SYMLINK_REJECTED", f"{label}拒绝符号链接或重解析点: {ancestor}")
    return absolute


def canonical_json_sha256(obj: Any) -> str:
    try:
        encoded = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    except ValueError as exc:
        raise GateError("SCHEMA_NONSTANDARD_NUMBER", f"规范 JSON 摘要禁止 NaN/Infinity 等非有限数值: {exc}") from exc
    return hashlib.sha256(encoded).hexdigest()


def compute_bytes_hashes(raw_bytes: bytes, path: Path, *, force_raw: bool = False) -> Dict[str, Any]:
    """基于单次读取的原始字节计算双哈希（raw_sha256 与严格 \\r\\n -> \\n 归一化 normalized_sha256）。"""
    raw_sha = hashlib.sha256(raw_bytes).hexdigest()
    has_bom = raw_bytes.startswith(b"\xef\xbb\xbf")
    has_shebang = raw_bytes.startswith(b"#!")
    is_binary = b"\x00" in raw_bytes
    suffix = path.suffix.lower()
    name_low = path.name.lower()

    if is_binary:
        norm_sha = raw_sha
    else:
        # 严格仅执行 CRLF -> LF 归一化，与 SKILL.md 及 compute_gate_code_sha256 口径一致
        norm_bytes = raw_bytes.replace(b"\r\n", b"\n")
        norm_sha = hashlib.sha256(norm_bytes).hexdigest()

    raw_sensitive = (
        force_raw
        or is_binary
        or has_bom
        or has_shebang
        or suffix in RAW_HASH_SENSITIVE_EXTS
        or name_low in RAW_HASH_SENSITIVE_NAMES
    )
    hash_mode = "raw" if raw_sensitive else "normalized"
    effective_sha = raw_sha if hash_mode == "raw" else norm_sha
    return {
        "raw_sha256": raw_sha,
        "normalized_sha256": norm_sha,
        "hash_mode": hash_mode,
        "artifact_sha256": effective_sha,
        "has_utf8_bom": has_bom,
        "has_shebang": has_shebang,
        "size_bytes": len(raw_bytes),
    }


def compute_file_hashes(path: Path, *, force_raw: bool = False) -> Dict[str, Any]:
    """计算文件双哈希（raw_sha256 与 CRLF 归一化 normalized_sha256）并按文件语义决定生效模式。"""
    return compute_bytes_hashes(path.read_bytes(), path, force_raw=force_raw)


def hashes_match_disk(
    recorded: Dict[str, Any],
    path: Path,
    *,
    force_raw: bool = False,
    project_root: Optional[Path] = None,
) -> Tuple[bool, str]:
    try:
        checked = _reject_links(path, label="复核锚定路径")
    except GateError as exc:
        return False, f"unsafe_or_linked_path:{exc.code}"
    if project_root is not None:
        try:
            root_res = _reject_links(project_root, label="课题根目录").resolve()
            if not checked.resolve().is_relative_to(root_res):
                return False, "witness_out_of_scope"
        except (GateError, OSError):
            return False, "witness_out_of_scope"
    if not checked.is_file() or _is_link_or_reparse(checked):
        return False, "file_missing_or_link"
    rec_mode = str(recorded.get("hash_mode") or "normalized")
    cur = compute_file_hashes(checked, force_raw=force_raw or (rec_mode == "raw"))
    if cur["hash_mode"] != rec_mode:
        return False, f"hash_mode_changed:{rec_mode}->{cur['hash_mode']}"
    if rec_mode == "raw":
        if cur["raw_sha256"] != recorded.get("raw_sha256"):
            return False, "raw_sha256_mismatch"
    else:
        if cur["normalized_sha256"] != recorded.get("normalized_sha256"):
            return False, "normalized_sha256_mismatch"
    return True, "ok"


def _atomic_write_text(path: Path, text: str) -> Path:
    dest = _reject_links(path, label="写入目标")
    core = _load_uguard_core()
    if core is not None:
        try:
            core.atomic_write_text(
                dest,
                text,
                mode=0o600,
                newline="\n",
                fsync=True,
                reject_hardlink=True,
                link_check=_is_link_or_reparse,
            )
            return dest
        except OSError as exc:
            if exc.errno == errno.EINVAL or "链接" in str(exc) or "重解析" in str(exc) or "硬链接" in str(exc):
                raise GateError("SYMLINK_REJECTED", f"写入目标安全校验失败: {dest} ({exc})") from exc
            raise
    # 孤立测试环境等强度降级：保持祖先链接、拒绝硬链接与 Windows PermissionError 退避不变量
    dest.parent.mkdir(parents=True, exist_ok=True)
    _reject_links(dest, label="写入目标")
    if os.path.lexists(dest):
        st_ex = dest.lstat()
        if not stat.S_ISREG(st_ex.st_mode) or st_ex.st_nlink > 1:
            raise GateError("SYMLINK_REJECTED", f"写入目标禁止为非普通文件或硬链接: {dest}")
    data = text.encode("utf-8")
    tmp_path = dest.with_name(f".{dest.name}.tmp.{os.getpid()}.{uuid.uuid4().hex}")
    open_flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    fd = os.open(tmp_path, open_flags, 0o600)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            with contextlib.suppress(OSError):
                os.fsync(handle.fileno())
        for attempt in range(6):
            _reject_links(dest, label="写入目标")
            if os.path.lexists(dest):
                st_cur = dest.lstat()
                if not stat.S_ISREG(st_cur.st_mode) or st_cur.st_nlink > 1:
                    raise GateError("SYMLINK_REJECTED", f"写入目标在替换前变为非普通文件或硬链接: {dest}")
            try:
                os.replace(tmp_path, dest)
                break
            except PermissionError:
                if attempt >= 5:
                    raise
                time.sleep(0.01 * (2 ** attempt))
    finally:
        with contextlib.suppress(OSError):
            tmp_path.unlink(missing_ok=True)
    return dest


def _strict_pairs_hook(pairs: List[Tuple[str, Any]]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for k, v in pairs:
        if k in out:
            raise GateError("SCHEMA_DUPLICATE_KEY", f"JSON 对象包含重复键: {k!r}", {"duplicate_key": k})
        out[k] = v
    return out


def _reject_nonstandard_json_const(token: str) -> Any:
    raise GateError("SCHEMA_NONSTANDARD_NUMBER", f"JSON 禁止非标准数值常量: {token!r}", {"token": token})


def _strict_parse_float(token: str) -> float:
    val = float(token)
    if not math.isfinite(val):
        raise GateError("SCHEMA_NONSTANDARD_NUMBER", f"JSON 浮点数值溢出为非有限值: {token!r}", {"token": token})
    return val


def loads_strict_json(raw_text: str, *, label: str = "JSON") -> Any:
    try:
        return json.loads(
            raw_text,
            object_pairs_hook=_strict_pairs_hook,
            parse_constant=_reject_nonstandard_json_const,
            parse_float=_strict_parse_float,
        )
    except GateError:
        raise
    except (ValueError, TypeError) as exc:
        raise GateError("INVALID_JSON", f"无法严格解析{label}: {exc}") from exc


def _read_json(path: Path, *, label: str = "JSON 文件") -> Dict[str, Any]:
    checked = _reject_links(path, label=label)
    if not checked.is_file():
        raise GateError("FILE_NOT_FOUND", f"{label}不存在: {checked}")
    try:
        raw_text = checked.read_text(encoding="utf-8-sig")
        parsed = loads_strict_json(raw_text, label=f"{label} {checked}")
    except GateError:
        raise
    except (OSError, UnicodeError) as exc:
        raise GateError("INVALID_JSON", f"无法读取{label} {checked}: {exc}") from exc
    if not isinstance(parsed, dict):
        raise GateError("INVALID_JSON", f"{label}顶层必须为 JSON 对象: {checked}")
    return parsed


def _unlock_and_close_lock_fd(fd: int, locked: bool) -> None:
    if fd >= 0:
        if locked:
            with contextlib.suppress(OSError):
                if os.name == "nt":
                    import msvcrt

                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(fd, fcntl.LOCK_UN)
        with contextlib.suppress(OSError):
            os.close(fd)


@contextlib.contextmanager
def case_file_lock(case_path: Path, *, timeout_sec: float = 10.0, stale_sec: float = 300.0):
    """跨平台内核级单案提交锁（委托 uguard_core.advisory_file_lock，进程退出由内核自动释放）。"""
    del stale_sec
    checked = _reject_links(case_path, label="审查单路径")
    lock_path = checked.parent / f".{checked.name}.lock"
    core = _load_uguard_core()
    if core is not None:
        lock_cm = core.advisory_file_lock(
            lock_path,
            timeout_sec=timeout_sec,
            error_message=f"获取审查单提交锁超时: {lock_path}",
            link_check=_is_link_or_reparse,
        )
        try:
            lock_cm.__enter__()
        except TimeoutError as exc:
            raise GateError("CASE_LOCK_TIMEOUT", f"获取审查单提交锁超时: {lock_path}") from exc
        except OSError as exc:
            if exc.errno == errno.EINVAL or "链接" in str(exc) or "重解析" in str(exc) or "普通文件" in str(exc):
                raise GateError("SYMLINK_REJECTED", f"审查单提交锁安全校验失败: {lock_path} ({exc})") from exc
            raise GateError("CASE_LOCK_FAILED", f"审查单提交锁加锁异常: {exc}") from exc
        try:
            yield lock_path
        finally:
            lock_cm.__exit__(None, None, None)
        return

    checked.parent.mkdir(parents=True, exist_ok=True)
    _reject_links(checked.parent, label="审查单父目录")
    deadline = time.monotonic() + timeout_sec
    fd = -1
    locked = False
    busy_errnos = (errno.EACCES, errno.EAGAIN, getattr(errno, "EWOULDBLOCK", errno.EAGAIN), errno.EDEADLK)

    def _release() -> None:
        nonlocal fd, locked
        _unlock_and_close_lock_fd(fd, locked)
        fd = -1
        locked = False

    try:
        while True:
            if os.path.lexists(lock_path) and _is_link_or_reparse(lock_path):
                raise GateError("SYMLINK_REJECTED", f"审查单锁文件禁止为符号链接: {lock_path}")
            try:
                fd = os.open(
                    str(lock_path),
                    os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0),
                    0o600,
                )
            except OSError as exc:
                retryable = exc.errno == errno.ENOENT or (os.name == "nt" and exc.errno == errno.EACCES)
                if retryable and time.monotonic() < deadline:
                    time.sleep(0.01)
                    continue
                raise GateError("CASE_LOCK_FAILED", f"无法打开审查单提交锁 {lock_path}: {exc}") from exc

            opened = os.fstat(fd)
            if not stat.S_ISREG(opened.st_mode) or opened.st_nlink > 1:
                _release()
                raise GateError("SYMLINK_REJECTED", f"审查单提交锁必须为独立普通文件: {lock_path}")
            try:
                anchor = lock_path.lstat()
            except FileNotFoundError:
                anchor = None
            if anchor is None or _is_link_or_reparse(lock_path) or not stat.S_ISREG(anchor.st_mode) or anchor.st_nlink != 1 or (anchor.st_dev, anchor.st_ino) != (opened.st_dev, opened.st_ino):
                _release()
                if time.monotonic() >= deadline:
                    raise GateError("CASE_LOCK_TIMEOUT", f"获取审查单提交锁超时: {lock_path}")
                time.sleep(0.01)
                continue

            while True:
                try:
                    if os.name == "nt":
                        import msvcrt

                        os.lseek(fd, 0, os.SEEK_SET)
                        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                    else:
                        import fcntl

                        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    locked = True
                    break
                except OSError as exc:
                    if exc.errno not in busy_errnos:
                        _release()
                        raise GateError("CASE_LOCK_FAILED", f"审查单提交锁加锁异常: {exc}") from exc
                    if time.monotonic() >= deadline:
                        _release()
                        raise GateError("CASE_LOCK_TIMEOUT", f"获取审查单提交锁超时: {lock_path}") from exc
                    time.sleep(0.02)

            opened_after = os.fstat(fd)
            try:
                anchor_after = lock_path.lstat()
            except FileNotFoundError:
                anchor_after = None
            if (
                anchor_after is None
                or _is_link_or_reparse(lock_path)
                or not stat.S_ISREG(anchor_after.st_mode)
                or opened_after.st_nlink != 1
                or anchor_after.st_nlink != 1
                or (anchor_after.st_dev, anchor_after.st_ino) != (opened_after.st_dev, opened_after.st_ino)
            ):
                _release()
                if time.monotonic() >= deadline:
                    raise GateError("CASE_LOCK_TIMEOUT", f"获取审查单提交锁超时: {lock_path}")
                time.sleep(0.01)
                continue
            break

        with contextlib.suppress(OSError):
            os.lseek(fd, 1, os.SEEK_SET)
            os.write(fd, f"pid={os.getpid()}\n".encode("ascii"))
        yield lock_path
    finally:
        _release()


def _now_utc_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _default_lean_dir() -> Path:
    return Path(__file__).resolve().parent.parent.parent / "lean"


def _kernel_audit_driver_path() -> Path:
    return Path(__file__).resolve().parent / KERNEL_AUDIT_DRIVER_FILENAME


def compute_gate_code_sha256() -> Dict[str, str]:
    """计算状态机自身代码与受控 Lean 驱动的规范化内容摘要，任一核心文件缺失立即报错（防静默跳过）。"""
    lib_dir = Path(__file__).resolve().parent
    scripts_dir = lib_dir.parent
    h_gate = hashlib.sha256()
    for rel_path in (
        scripts_dir / "axiom_gate.py",
        lib_dir / "__init__.py",
        lib_dir / "contract.py",
        lib_dir / "lean_gate.py",
        lib_dir / "evidence.py",
        lib_dir / "rules.py",
        lib_dir / "case.py",
        lib_dir / "replay.py",
        lib_dir / "portfolio.py",
    ):
        checked = _reject_links(rel_path, label="状态机源码")
        if not checked.is_file():
            raise GateError("GATE_FILE_MISSING", f"状态机核心模块缺失，拒绝生成代码摘要: {rel_path.name}")
        norm = checked.read_bytes().replace(b"\r\n", b"\n")
        h_gate.update(rel_path.name.encode("utf-8") + b"\0" + hashlib.sha256(norm).digest())
    _load_uguard_core()
    if _UGUARD_CORE_PATH is not None:
        checked_ug = _reject_links(_UGUARD_CORE_PATH, label="共享原语 uguard_core")
        if not checked_ug.is_file():
            raise GateError("GATE_FILE_MISSING", f"已加载共享原语缺失: {checked_ug}")
        ug_norm = checked_ug.read_bytes().replace(b"\r\n", b"\n")
        h_gate.update(b"uguard_core.py\0" + hashlib.sha256(ug_norm).digest())
    drv = _reject_links(_kernel_audit_driver_path(), label="Lean 审计驱动")
    if not drv.is_file():
        raise GateError("GATE_FILE_MISSING", f"受控 Lean 审计驱动缺失: {drv.name}")
    drv_sha = hashlib.sha256(drv.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    return {
        "gate_sha256": h_gate.hexdigest(),
        "lean_driver_sha256": drv_sha,
    }


def _check_finite_number(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val)
