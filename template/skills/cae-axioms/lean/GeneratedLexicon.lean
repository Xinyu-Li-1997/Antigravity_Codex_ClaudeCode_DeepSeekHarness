-- Copyright 2026 Xinyu Li (Xinyu-Li-1997)
-- SPDX-License-Identifier: Apache-2.0
/-
  GeneratedLexicon.lean
  由 runtime/axioms/lexicon_engine.py 依据无层号三维单向公理图 lexicon/concepts.jsonl 单源自动生成，请勿手工修改。
  所有公开声明均仅使用显式圆括号参数 (x : T) 并保持宇宙多态，不含隐式参数、类型类参数或自定义全局公理。
  全部多态词表声明零具体算术载体（Int 仅用于 Lean 内核 Nonempty 与案例见证）；单链祖先假设锥零互斥冲突。
-/

import CoreSignatures

set_option autoImplicit false

universe u0 u1 u2 u3 u4 u5 u6

namespace CaeAxioms.Generated

/-- [logic_identifiability|Z=0/P] 集合 (h_b5eb77056c71) -/
abbrev Concept_h_b5eb77056c71 (α : Type u0) : Type u0 := α → Prop

/-- [logic_identifiability|Z=0/P] 元素 (h_687663c16ff2) -/
abbrev Concept_h_687663c16ff2 (α : Type u0) : Type u0 := α

/-- [logic_identifiability|Z=0/P] 命题 (h_e3b6768355c6) -/
abbrev Concept_h_e3b6768355c6 : Type := Prop

/-- [logic_identifiability|Z=0/P] 谓词 (h_2442a93433de) -/
abbrev Concept_h_2442a93433de (α : Type u0) : Type u0 := CaeAxioms.Core.Predicate α

/-- [logic_identifiability|Z=0/P] 二元关系 (h_b04c55393e5c) -/
abbrev Concept_h_b04c55393e5c (α : Type u0) (β : Type u1) : Type (max u0 u1) := CaeAxioms.Core.BinaryRel α β

/-- [logic_identifiability|Z=1/P] 属于 (h_e8bc76b3f32f) -/
abbrev Concept_h_e8bc76b3f32f (α : Type u0) (x : α) (S : α → Prop) : Prop := S x

/-- [logic_identifiability|Z=1/P] 相等 (h_9e212ccf95e3) -/
abbrev Concept_h_9e212ccf95e3 (α : Type u0) (a : α) (b : α) : Prop := a = b

/-- [logic_identifiability|Z=2/D] 子集包含 (h_1c008dda7548) -/
abbrev Concept_h_1c008dda7548 (α : Type u0) (A : α → Prop) (B : α → Prop) : Prop := CaeAxioms.Core.Subset α A B

/-- [logic_identifiability|Z=2/D] 集合不相交 (h_cd175d15c915) -/
abbrev Concept_h_cd175d15c915 (α : Type u0) (A : α → Prop) (B : α → Prop) : Prop := CaeAxioms.Core.Disjoint α A B

/-- [logic_identifiability|Z=2/D] 映射 (h_14b7fbb1f427) -/
abbrev Concept_h_14b7fbb1f427 (α : Type u0) (β : Type u1) (A : α → Prop) (B : β → Prop) (R : α → β → Prop) : Prop :=
  CaeAxioms.Core.IsMapping α β A B R

/-- [logic_identifiability|Z=3/D] 单射 (h_526d5d5268b7) -/
abbrev Concept_h_526d5d5268b7 (α : Type u0) (β : Type u1) (f : α → β) : Prop := CaeAxioms.Core.Injective α β f

/-- [logic_identifiability|Z=1/D] 蕴涵 (h_eb8c45dcc30f) -/
abbrev Concept_h_eb8c45dcc30f (M : Type u0) (T : M → Prop) (P : M → Prop) : Prop := CaeAxioms.Core.Entails M T P

/-- [logic_identifiability|Z=2/D] 语义待定状态 (h_b9caa3320e96) -/
abbrev Concept_h_b9caa3320e96 (M : Type u0) (T : M → Prop) (P : M → Prop) : Prop :=
  CaeAxioms.Core.SemanticallyUndetermined M T P

/-- [logic_identifiability|Z=2/T 定理] 全称量词论域反变性 (h_e77307d08b02)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_e77307d08b02 (α : Type u0) (A : α → Prop) (B : α → Prop) (P : α → Prop) (hSub : CaeAxioms.Core.Subset α A B) (hAllB : CaeAxioms.Core.Entails α B P) :
    CaeAxioms.Core.Entails α A P :=
  CaeAxioms.Core.forall_domain_antitone α A B P hSub hAllB

/-- [logic_identifiability|Z=1/T 定理] 异类量词次序单向蕴涵 (h_3870666fd774)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_3870666fd774 (α : Type u0) (β : Type u1) (R : α → β → Prop) (hExAll : ∃ (y : β), ∀ (x : α), R x y) :
    ∀ (x : α), ∃ (y : β), R x y :=
  CaeAxioms.Core.exists_forall_implies_forall_exists α β R hExAll

/-- [logic_identifiability|Z=1/T 定理] 合取蕴涵逆否律 (h_33ae72602d02)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_33ae72602d02 (M : Type u0) (U : M → Prop) (S : M → Prop) (C : M → Prop) (hSound : ∀ (m : M), U m → S m → C m) (m : M) (hNotC : ¬ C m) :
    ¬ (U m ∧ S m) :=
  CaeAxioms.Core.conjunction_contrapositive M U S C hSound m hNotC

/-- [logic_identifiability|Z=1/T 定理] 下位附加约束合取反驳界 (h_ed257c2aebd5)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_ed257c2aebd5 (M : Type u0) (Upper : M → Prop) (Sub : M → Prop) (hConjUnsat : CaeAxioms.Core.Unsat M (CaeAxioms.Core.WithProp M Upper Sub)) (m : M) (hUpper : Upper m) :
    ¬ Sub m ∧ CaeAxioms.Core.Satisfiable M Upper :=
  CaeAxioms.Core.subordinate_conjunction_refutation_scope M Upper Sub hConjUnsat m hUpper

/-- [logic_identifiability|Z=3/D] 商映射拉回分解 (h_29131046ebdb) -/
abbrev Concept_h_29131046ebdb (X : Type u0) (R : Type u1) (proj : X → R) (pred : X → Prop) : Prop :=
  CaeAxioms.Core.FactorsThrough X R proj pred

/-- [logic_identifiability|Z=4/T 定理] 商映射拉回合取封闭性 (h_d0ca18425852)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_d0ca18425852 (Idx : Type u0) (X : Type u1) (R : Type u2) (proj : X → R) (preds : Idx → X → Prop) (hEach : ∀ (i : Idx), CaeAxioms.Core.FactorsThrough X R proj (preds i)) :
    CaeAxioms.Core.FactorsThrough X R proj (fun x => ∀ (i : Idx), preds i x) :=
  CaeAxioms.Core.factorsThrough_indexed_forall Idx X R proj preds hEach

/-- [logic_identifiability|Z=4/T 定理] 多对一同像不可区分性 (h_e203101461d0)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_e203101461d0 (X : Type u0) (R : Type u1) (C : CaeAxioms.Core.ManyToOneChannel X R) (pred : X → Prop) (hFac : CaeAxioms.Core.FactorsThrough X R C.proj pred) :
    ¬ (∀ (x : X), pred x ↔ C.target x) :=
  CaeAxioms.Core.many_to_one_indistinguishable X R C pred hFac

/-- [logic_identifiability|Z=2/T 定理] 目标相关七分条件角色律 (h_b08e37e26cf6)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_b08e37e26cf6 (M : Type u0) (S : CaeAxioms.Core.ObjectiveRoleSpec M) :
    (CaeAxioms.Core.RoleEquiv M S.cond S.target ∨ CaeAxioms.Core.RoleSufficientOnly M S.cond S.target ∨ CaeAxioms.Core.RoleNecessaryOnly M S.cond S.target ∨ CaeAxioms.Core.RoleVetoOnly M S.cond S.target ∨ CaeAxioms.Core.RoleComplementaryVeto M S.cond S.target ∨ CaeAxioms.Core.RoleNegEstablishes M S.cond S.target ∨ CaeAxioms.Core.RoleIndependent M S.cond S.target) ∧ (¬ (CaeAxioms.Core.Entails M S.cond S.target ∧ CaeAxioms.Core.Entails M S.cond (fun m => ¬ S.target m)) ∧ ¬ (CaeAxioms.Core.Entails M S.cond S.target ∧ CaeAxioms.Core.Entails M (fun m => ¬ S.cond m) S.target) ∧ ¬ (CaeAxioms.Core.Entails M S.target S.cond ∧ CaeAxioms.Core.Entails M S.cond (fun m => ¬ S.target m)) ∧ ¬ (CaeAxioms.Core.Entails M S.target S.cond ∧ CaeAxioms.Core.Entails M (fun m => ¬ S.cond m) S.target)) ∧ (CaeAxioms.Core.RoleIndependent M S.cond S.target → ¬ CaeAxioms.Core.RoleEquiv M S.cond S.target ∧ ¬ CaeAxioms.Core.RoleSufficientOnly M S.cond S.target ∧ ¬ CaeAxioms.Core.RoleNecessaryOnly M S.cond S.target ∧ ¬ CaeAxioms.Core.RoleVetoOnly M S.cond S.target ∧ ¬ CaeAxioms.Core.RoleComplementaryVeto M S.cond S.target ∧ ¬ CaeAxioms.Core.RoleNegEstablishes M S.cond S.target) ∧ (CaeAxioms.Core.RoleNecessaryOnly M S.cond S.target → ¬ CaeAxioms.Core.Entails M S.cond S.target) :=
  CaeAxioms.Core.objective_role_exhaustive_and_independent_exclusive M S

/-- [logic_identifiability|Z=3/T 定理] 载体勘误真值独立性 (h_cbc28e218fc9)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_cbc28e218fc9 (M : Type u0) (E : CaeAxioms.Core.CarrierErratumSpec M) :
    CaeAxioms.Core.SemanticallyUndetermined M E.hasErratum E.targetHolds :=
  CaeAxioms.Core.carrier_erratum_not_refutes_target M E

/-- [algebra_operator|Z=0/P] 有序值域 (h_b05fd8db5d24) -/
abbrev Concept_h_b05fd8db5d24 (V : Type u0) : Type u0 := CaeAxioms.Core.OrderedValueDomain V

/-- [algebra_operator|Z=0/P] 零元 (h_c251c47a294a) -/
abbrev Concept_h_c251c47a294a (V : Type u0) (O : CaeAxioms.Core.OrderedValueDomain V) : V := O.zero

/-- [algebra_operator|Z=1/P] 小于等于 (h_62b44cc33e1b) -/
abbrev Concept_h_62b44cc33e1b (V : Type u0) (O : CaeAxioms.Core.OrderedValueDomain V) (a : V) (b : V) : Prop := O.le a b

/-- [algebra_operator|Z=1/P] 严格小于 (h_5d1fef0e3246) -/
abbrev Concept_h_5d1fef0e3246 (V : Type u0) (O : CaeAxioms.Core.OrderedValueDomain V) (a : V) (b : V) : Prop := O.lt a b

/-- [diff_geom_measure|Z=0/P] 抽象点集区域 (h_6b5d2ce61a8e) -/
abbrev Concept_h_6b5d2ce61a8e (Pt : Type u0) : Type u0 := CaeAxioms.Core.AbstractRegion Pt

/-- [param_manifold_nlp|Z=0/P] 状态 (h_329cac2f3577) -/
abbrev Concept_h_329cac2f3577 (α : Type u0) : Type u0 := α

/-- [algebra_operator|Z=2/D] 可消去交换加法群 (h_df92d82756b3) -/
abbrev Concept_h_df92d82756b3 (G : Type u0) : Type u0 := CaeAxioms.Core.AdditiveCancelGroup G

/-- [algebra_operator|Z=3/T 定理] 反对称对偶项求和抵消恒等式 (h_d46cd8ceb2ee)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_d46cd8ceb2ee (G : Type u0) (A : CaeAxioms.Core.AdditiveCancelGroup G) (a1 : G) (a2 : G) (f : G) :
    A.add (A.add a1 f) (A.add a2 (A.neg f)) = A.add a1 a2 :=
  CaeAxioms.Core.antisymmetric_pair_sum_cancels G A a1 a2 f

/-- [algebra_operator|Z=3/D] 交换整环 (h_446cc53cf11d) -/
abbrev Concept_h_446cc53cf11d (R : Type u0) : Type u0 := CaeAxioms.Core.IntegralDomain R

/-- [algebra_operator|Z=2/T 定理] 有限非负求和子项上界定理 (h_ebbc042a3cbd)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_ebbc042a3cbd (V : Type u0) (O : CaeAxioms.Core.OrderedValueDomain V) (bound : V) (xs : List V) (hNonneg : ∀ (x : V), List.Mem x xs → O.le O.zero x) (hSum : O.le (CaeAxioms.Core.sumList V O xs) bound) :
    ∀ (y : V), List.Mem y xs → O.le y bound :=
  CaeAxioms.Core.nonneg_list_sum_dominates_member V O bound xs hNonneg hSum

/-- [functional_metric_space|Z=3/D] 度量 (h_f25a1bce1a61) -/
abbrev Concept_h_f25a1bce1a61 (α : Type u0) (V : Type u1) (O : CaeAxioms.Core.OrderedValueDomain V) (d : α → α → V) : Prop :=
  CaeAxioms.Core.IsMetric α V O d

/-- [functional_metric_space|Z=3/D] 泛函 (h_bc145592256e) -/
abbrev Concept_h_bc145592256e (α : Type u0) (V : Type u1) : Type (max u0 u1) := α → V

/-- [continuous_dae_pde|Z=3/D] 区域算子零核条件 (h_b170913cc7db) -/
abbrev Concept_h_b170913cc7db (Pt : Type u0) (Val : Type u1) (V : Type u2) (O : CaeAxioms.Core.OrderedValueDomain V) (inRegion : CaeAxioms.Core.AbstractRegion Pt) (op : (Pt → Val) → Pt → V) (field : Pt → Val) : Prop :=
  CaeAxioms.Core.ZeroOnRegion Pt Val V O inRegion op field

/-- [algebra_operator|Z=3/T 定理] 幂等线性投影零空间保持 (h_279764b8753f)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_279764b8753f (S : Type u0) (V : Type u1) (P : CaeAxioms.Core.IdempotentLinearProj S V) (u : V) (w : V) (hw : P.proj w = P.zero) :
    P.proj (P.add (P.proj u) w) = P.proj u :=
  CaeAxioms.Core.idempotent_proj_fixes_image_with_kernel_perturbation S V P u w hw

/-- [algebra_operator|Z=3/D] 检验子空间残差正交 (h_fa45b624e8c5) -/
abbrev Concept_h_fa45b624e8c5 (V : Type u0) (G : Type u1) (A : CaeAxioms.Core.AdditiveCancelGroup G) : Type (max u0 u1) :=
  CaeAxioms.Core.SubspaceResidualPairing V G A

/-- [algebra_operator|Z=4/T 定理] 常数检验模态局部守恒定理 (h_15001db20283)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_15001db20283 (V : Type u0) (G : Type u1) (A : CaeAxioms.Core.AdditiveCancelGroup G) (C : CaeAxioms.Core.ConstantModeConservationSpec V G A) :
    C.netBalance = A.zero :=
  CaeAxioms.Core.constant_mode_yields_conservation V G A C

/-- [param_manifold_nlp|Z=4/T 定理] 连通凸域泛函组合上界定理 (h_061ec788b693)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_061ec788b693 (X : Type u0) (V : Type u1) (O : CaeAxioms.Core.OrderedValueDomain V) (C : CaeAxioms.Core.ConnectedConvexSpec X V O) (x : X) (y : X) (hx : C.inDom x) (hy : C.inDom y) :
    C.inDom (C.mix x y) ∧ O.le (C.phi (C.mix x y)) (C.avgPhi x y) :=
  CaeAxioms.Core.connected_convex_jensen_bound X V O C x y hx hy

/-- [diff_geom_measure|Z=4/T 定理] 子集非负与覆盖振荡余项界定理 (h_e992fa37bb73)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_e992fa37bb73 (Pt : Type u0) (V : Type u1) (O : CaeAxioms.Core.OrderedValueDomain V) (S : CaeAxioms.Core.SubsetCoverOscillationSpec Pt V O) (x : Pt) (hx : S.inDom x) :
    (∃ (s : Pt), S.inDom s ∧ O.le O.zero (S.dist x s) ∧ O.le O.zero (S.val s)) ∧ O.le O.zero (O.add (S.val x) (S.oscGain S.coverRadius)) :=
  CaeAxioms.Core.subset_nonneg_with_cover_oscillation_bound Pt V O S x hx

/-- [diff_geom_measure|Z=4/T 定理] 分片边界跳跃配对恒等式 (h_f1caa7be57ac)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_f1caa7be57ac (Pt : Type u0) (G : Type u1) (A : CaeAxioms.Core.AdditiveCancelGroup G) (P : CaeAxioms.Core.PiecewiseJumpPairingSpec Pt G A) :
    A.add (P.cellIntegral P.sub1) (P.cellIntegral P.sub2) = CaeAxioms.Core.piecewiseOuterBdry Pt G A P ↔ CaeAxioms.Core.piecewiseInnerJump Pt G A P = A.zero :=
  CaeAxioms.Core.piecewise_pairing_equals_outer_iff_zero_jump Pt G A P

/-- [param_manifold_nlp|Z=4/D] 泛函单步不增 (h_47446d96757c) -/
abbrev Concept_h_47446d96757c (α : Type u0) (V : Type u1) (O : CaeAxioms.Core.OrderedValueDomain V) (dom : α → Prop) (phi : α → V) (u1 : α) (u0 : α) : Prop :=
  CaeAxioms.Core.SublevelStep α V O dom phi u1 u0

/-- [functional_metric_space|Z=5/T 定理] 泛函误差强制转换定理 (h_9b284c897341)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_9b284c897341 (α : Type u0) (V : Type u1) (O : CaeAxioms.Core.OrderedValueDomain V) (B : CaeAxioms.Core.CoerciveBridge α V O) (u0 : α) (u1 : α) (hStep : CaeAxioms.Core.SublevelStep α V O B.dom B.phi u1 u0) :
    O.le (B.err u1) (B.gap (B.phi u0)) :=
  CaeAxioms.Core.coercive_sublevel_to_error_bound α V O B u0 u1 hStep

/-- [functional_metric_space|Z=4/D] 离散算子逆有界性 (h_2d90538765f4) -/
abbrev Concept_h_2d90538765f4 (α : Type u0) (V : Type u1) (O : CaeAxioms.Core.OrderedValueDomain V) : Type (max u0 u1) :=
  CaeAxioms.Core.InverseStability α V O

/-- [functional_metric_space|Z=4/D] 局部截断残差界 (h_3f8477a0f14e) -/
abbrev Concept_h_3f8477a0f14e (α : Type u0) (V : Type u1) (O : CaeAxioms.Core.OrderedValueDomain V) (res : α → V) (u : α) (b : V) : Prop :=
  O.le (res u) b

/-- [functional_metric_space|Z=5/T 定理] 离散解误差上界 (h_eb501e4b6669)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_eb501e4b6669 (α : Type u0) (V : Type u1) (O : CaeAxioms.Core.OrderedValueDomain V) (S : CaeAxioms.Core.InverseStability α V O) (u : α) (resBound : V) (hDom : S.dom u) (hRes : O.le (S.resNorm u) resBound) :
    O.le (S.dist u S.uRef) (S.gain resBound) :=
  CaeAxioms.Core.discrete_error_upper_bound α V O S u resBound hDom hRes

/-- [functional_metric_space|Z=5/T 定理] 索引族一致逆稳定收敛界定理 (h_fb4b6d1e5602)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_fb4b6d1e5602 (Idx : Type u0) (V : Type u1) (O : CaeAxioms.Core.OrderedValueDomain V) (U : CaeAxioms.Core.UniformFamilyConvergenceSpec Idx V O) (k : Idx) :
    O.le (U.err k) (U.unifGain (U.resBound k)) ∧ (U.resBound k = O.zero → O.le (U.err k) O.zero) :=
  CaeAxioms.Core.uniform_family_error_bound Idx V O U k

/-- [algebra_operator|Z=3/D] 算子复合交换子余项 (h_2a05c0307f7b) -/
abbrev Concept_h_2a05c0307f7b (X : Type u0) (G : Type u1) (A : CaeAxioms.Core.AdditiveCancelGroup G) : Type (max u0 u1) :=
  CaeAxioms.Core.OperatorCommutatorSpec X G A

/-- [continuous_dae_pde|Z=4/T 定理] 步后算子分裂不动点偏移定理 (h_e3ba137ca5e5)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_e3ba137ca5e5 (X : Type u0) (G : Type u1) (A : CaeAxioms.Core.AdditiveCancelGroup G) (S : CaeAxioms.Core.PostStepSplittingSpec X G A) (hNonZero : S.comm.stateDiff (S.comm.opB S.uStar) S.uStar ≠ A.zero) :
    S.comm.opB (S.comm.opA S.uStar) ≠ S.uStar :=
  CaeAxioms.Core.post_step_splitting_ejects_fixed_point X G A S hNonZero

/-- [functional_metric_space|Z=4/T 定理] 逼近子空间最佳误差下界定理 (h_b72a5c864ca0)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_b72a5c864ca0 (X : Type u0) (V : Type u1) (O : CaeAxioms.Core.OrderedValueDomain V) (B : CaeAxioms.Core.SubspaceApproxLowerBoundSpec X V O) (u : X) (hIn : B.inSub u) :
    ¬ O.lt (B.distToTarget u) B.bestErr :=
  CaeAxioms.Core.subspace_approx_not_below_best_bound X V O B u hIn

/-- [param_manifold_nlp|Z=3/T 定理] 约束子流形非线性回缩保持定理 (h_c14da7a4892f)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_c14da7a4892f (X : Type u0) (G : Type u1) (A : CaeAxioms.Core.AdditiveCancelGroup G) (M : CaeAxioms.Core.ManifoldRetractionSpec X G A) (u : X) (d : X) (hOn : M.constraint u = A.zero) (hTan : M.dConstraint u d = A.zero) :
    M.constraint (M.retract u d) = A.zero :=
  CaeAxioms.Core.manifold_retraction_stays_on_manifold X G A M u d hOn hTan

/-- [finite_machine_arith|Z=3/T 定理] 近似非结合加法结合律破缺定理 (h_159241a8e8c8)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_159241a8e8c8 (F : Type u0) (G : Type u1) (A : CaeAxioms.Core.AdditiveCancelGroup G) (S : CaeAxioms.Core.ApproxNonAssocAddSpec F G A) (a : F) (b : F) (c : F) (hGap : S.assocGap a b c ≠ A.zero) :
    S.oplus (S.oplus a b) c ≠ S.oplus a (S.oplus b c) :=
  CaeAxioms.Core.approx_add_nonzero_gap_breaks_assoc F G A S a b c hGap

/-- [param_manifold_nlp|Z=4/T 定理] 约束子流形多步回缩轨迹保持定理 (h_a2d23b6664fa)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_a2d23b6664fa (X : Type u0) (G : Type u1) (A : CaeAxioms.Core.AdditiveCancelGroup G) (M : CaeAxioms.Core.ManifoldRetractionSpec X G A) (dirs : List X) (u0 : X) (hOn : M.constraint u0 = A.zero) (hTan : CaeAxioms.Core.RetractedStepsTangent X G A M u0 dirs) :
    M.constraint (CaeAxioms.Core.runRetractedSteps X G A M u0 dirs) = A.zero :=
  CaeAxioms.Core.manifold_retraction_multistep_invariance X G A M dirs u0 hOn hTan

/-- [rational_mechanics|Z=4/H 可选建模假设] 正体积有限控制区域假设 (h_df7fe1f38a24)；开放待定项：控制区域几何形状与边界正则性 -/
structure Hyp_h_df7fe1f38a24 (Pt : Type u0) (V : Type u1) (O : CaeAxioms.Core.OrderedValueDomain V) where
  region : CaeAxioms.Core.PositiveVolumeRegion Pt V O

theorem hyp_h_df7fe1f38a24_nonempty :
    Nonempty (Hyp_h_df7fe1f38a24 Int Int CaeAxioms.Core.intOrderedValueDomain) :=
  match CaeAxioms.Core.positiveVolumeRegion_nonempty with
  | ⟨r⟩ => ⟨{ region := r }⟩

/-- [carrier_poly_vv|Z=5/T 定理] 同源有损表征多检验器不可分定理 (h_050d48f5663f)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_050d48f5663f (Idx : Type u0) (X : Type u1) (R : Type u2) (C : CaeAxioms.Core.ManyToOneChannel X R) (checkers : Idx → X → Prop) (hEach : ∀ (i : Idx), CaeAxioms.Core.FactorsThrough X R C.proj (checkers i)) :
    ¬ (∀ (x : X), (∀ (i : Idx), checkers i x) ↔ C.target x) :=
  CaeAxioms.Core.same_repr_multi_checker_nonseparable Idx X R C checkers hEach

/-- [rational_mechanics|Z=5/H 可选建模假设] 不交剖分控制体广延量可加平衡假设 (h_3ec7b40404a9)；开放待定项：界面交换通量表达式、内部源项表达式 -/
structure Hyp_h_3ec7b40404a9 (Pt : Type u0) (V : Type u1) (O : CaeAxioms.Core.OrderedValueDomain V) (G : Type u2) (A : CaeAxioms.Core.AdditiveCancelGroup G) where
  balance : CaeAxioms.Core.PartitionedAdditiveBalanceHyp Pt V O G A

theorem hyp_h_3ec7b40404a9_nonempty :
    Nonempty (Hyp_h_3ec7b40404a9 Bool Int CaeAxioms.Core.intOrderedValueDomain Int CaeAxioms.Core.intAdditiveCancelGroup) :=
  match CaeAxioms.Core.partitionedAdditiveBalanceHyp_nonempty with
  | ⟨b⟩ => ⟨{ balance := b }⟩

/-- [carrier_poly_vv|Z=3/T 定理] 只读观测通道零回灌轨迹不变定理 (h_8b8b6b72eb6f)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_8b8b6b72eb6f (State : Type u0) (Obs : Type u1) (Ch : CaeAxioms.Core.ReadOnlyObservationChannel State Obs) (sched : List Bool) (s0 : State) :
    CaeAxioms.Core.runDiagnosticSchedule State Obs Ch sched s0 = CaeAxioms.Core.iterateEvolution State Ch.evolve sched.length s0 :=
  CaeAxioms.Core.readonly_schedule_trajectory_invariance State Obs Ch sched s0

/-- [rational_mechanics|Z=6/T 定理] 相邻控制体界面通量抵消 (h_e136455a55e0)；传递前提假设锥：不交剖分控制体广延量可加平衡假设、正体积有限控制区域假设 -/
theorem thm_h_e136455a55e0 (Pt : Type u0) (V : Type u1) (O : CaeAxioms.Core.OrderedValueDomain V) (G : Type u2) (A : CaeAxioms.Core.AdditiveCancelGroup G) (hBal : Hyp_h_3ec7b40404a9 Pt V O G A) :
    hBal.balance.reg1.samplePt ≠ hBal.balance.reg2.samplePt ∧ A.add hBal.balance.bal1 hBal.balance.bal2 = A.add (hBal.balance.extOf (CaeAxioms.Core.DisjointUnion Pt hBal.balance.reg1.inRegion hBal.balance.reg2.inRegion)) (A.add hBal.balance.extSupply1 hBal.balance.extSupply2) :=
  CaeAxioms.Core.adjacent_control_volume_flux_cancels Pt V O G A hBal.balance

/-- [carrier_poly_vv|Z=3/D] 复合假设与多辅助通道观测失配模型 (h_e8a732f0a143) -/
abbrev Concept_h_e8a732f0a143 (U : Type u0) (A : Type u1) (Idx : Type u2) (Obs : Type u3) : Type (max u0 (max u1 (max u2 u3))) :=
  CaeAxioms.Core.HolisticAblationBundle U A Idx Obs

/-- [relativity_spacetime|Z=3/H 可选建模假设] 无源刚性平直时空背景假设 (h_ec0d02296460)；开放待定项：具体平直度规张量号差与坐标图册、弱场低速约化误差上限 -/
structure Hyp_h_ec0d02296460 (Metric : Type u0) (G : Type u1) (A : CaeAxioms.Core.AdditiveCancelGroup G) where
  flatBg : CaeAxioms.Core.SourceFreeRigidFlatSpacetimeHyp Metric G A

theorem hyp_h_ec0d02296460_nonempty :
    Nonempty (Hyp_h_ec0d02296460 Int Int CaeAxioms.Core.intAdditiveCancelGroup) :=
  match CaeAxioms.Core.sourceFreeRigidFlatSpacetimeHyp_nonempty with
  | ⟨f⟩ => ⟨{ flatBg := f }⟩

/-- [rational_mechanics|Z=4/H 可选建模假设] 正质量伽利略平行轴变换假设 (h_1f36fc81e960)；开放待定项：界面应力与热流本构关系 -/
structure Hyp_h_1f36fc81e960 (R : Type u0) (D : CaeAxioms.Core.IntegralDomain R) (O : CaeAxioms.Core.OrderedValueDomain R) where
  boost : CaeAxioms.Core.GalileanParallelAxisHyp R D O

theorem hyp_h_1f36fc81e960_nonempty :
    Nonempty (Hyp_h_1f36fc81e960 Int CaeAxioms.Core.intIntegralDomain CaeAxioms.Core.intOrderedValueDomain) :=
  match CaeAxioms.Core.galileanParallelAxisHyp_nonempty with
  | ⟨g⟩ => ⟨{ boost := g }⟩

/-- [carrier_poly_vv|Z=4/T 定理] 单因子受控消融归因定理 (h_dd1d433e4199)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_dd1d433e4199 (U : Type u0) (A : Type u1) (Idx : Type u2) (Obs : Type u3) (B : CaeAxioms.Core.HolisticAblationBundle U A Idx Obs) (u : U) (a : A) (k : Idx) (hHyp : B.hypValid u) (hOthers : ∀ (i : Idx), i ≠ k → B.auxValid i a) (hMismatch : ¬ B.compatible (B.predict u a) B.observed) :
    ¬ B.auxValid k a :=
  CaeAxioms.Core.single_factor_ablation_isolates_fault U A Idx Obs B u a k hHyp hOthers hMismatch

/-- [rational_mechanics|Z=5/T 定理] 伽利略变换缩放内能不变定理 (h_554e34ca71b8)；传递前提假设锥：正质量伽利略平行轴变换假设、无源刚性平直时空背景假设 -/
theorem thm_h_554e34ca71b8 (R : Type u0) (D : CaeAxioms.Core.IntegralDomain R) (O : CaeAxioms.Core.OrderedValueDomain R) (hGal : Hyp_h_1f36fc81e960 R D O) :
    hGal.boost.flatBg.curvOp hGal.boost.flatBg.gActual = D.zero ∧ hGal.boost.mass ≠ D.zero ∧ CaeAxioms.Core.scaledInternalEnergy R D hGal.boost.mass hGal.boost.momBoosted hGal.boost.twoEBoosted = CaeAxioms.Core.scaledInternalEnergy R D hGal.boost.mass hGal.boost.mom hGal.boost.twoE :=
  CaeAxioms.Core.galilean_scaled_internal_energy_invariant R D O hGal.boost

/-- [carrier_poly_vv|Z=3/D] 标定集与确认集严格分离准则 (h_79885a41bbbf) -/
abbrev Concept_h_79885a41bbbf (S : Type u0) : Type u0 := CaeAxioms.Core.CalibrationValidationSeparation S

/-- [rational_mechanics|Z=3/H 可选建模假设] 运动奇异面通量跃度平衡假设 (h_a71e7749a099)；开放待定项：广延量密度与界面法向速度场具体表达式、界面奇异源项具体物理闭合模型 -/
structure Hyp_h_a71e7749a099 (G : Type u0) (A : CaeAxioms.Core.AdditiveCancelGroup G) where
  jump : CaeAxioms.Core.MovingSingularSurfaceFluxJumpHyp G A

theorem hyp_h_a71e7749a099_nonempty :
    Nonempty (Hyp_h_a71e7749a099 Int CaeAxioms.Core.intAdditiveCancelGroup) :=
  match CaeAxioms.Core.movingSingularSurfaceFluxJumpHyp_nonempty with
  | ⟨j⟩ => ⟨{ jump := j }⟩

/-- [carrier_poly_vv|Z=3/D] 同度量标准强基线覆盖准则 (h_9a9ef4e1216b) -/
abbrev Concept_h_9a9ef4e1216b (Task : Type u0) : Type u0 := CaeAxioms.Core.SymmetricBaselineSpec Task

/-- [rational_mechanics|Z=4/T 定理] 无界面源非零质量通量压力跳跃定理 (h_719277e032df)；传递前提假设锥：运动奇异面通量跃度平衡假设 -/
theorem thm_h_719277e032df (R : Type u0) (D : CaeAxioms.Core.IntegralDomain R) (O : CaeAxioms.Core.OrderedValueDomain R) (hJump : Hyp_h_a71e7749a099 R (CaeAxioms.Core.integralDomainToGroup R D)) (rho1 : R) (rho2 : R) (j : R) (dp : R) (hZeroCompat : O.zero = D.zero) (hRho1Pos : O.lt O.zero rho1) (hRho2Pos : O.lt O.zero rho2) (hFluxEq : hJump.jump.normalFluxJump = D.mul (D.mul dp rho1) rho2) (hSweepZero : hJump.jump.normalSweepTerm = D.zero) (hExtEq : hJump.jump.extJump = D.mul (D.mul j j) (D.add rho1 (D.neg rho2))) (hNoSource : hJump.jump.surfaceSource = D.zero) (hFlux : j ≠ D.zero) (hDensityDiff : D.add rho1 (D.neg rho2) ≠ D.zero) :
    rho1 ≠ D.zero ∧ rho2 ≠ D.zero ∧ dp ≠ D.zero :=
  CaeAxioms.Core.sourceless_nonzero_flux_pressure_jump R D O hJump.jump rho1 rho2 j dp hZeroCompat hRho1Pos hRho2Pos hFluxEq hSweepZero hExtEq hNoSource hFlux hDensityDiff

/-- [carrier_poly_vv|Z=4/T 定理] 多查询全周期摊销成本比较定理 (h_cadebadb48a2)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_cadebadb48a2 (Task : Type u0) (V : Type u1) (O : CaeAxioms.Core.OrderedValueDomain V) (C : CaeAxioms.Core.AmortizedLifecycleCostSpec Task V O) :
    (∃ (q : Task), List.Mem q C.queries ∧ C.baseline.qualNew q) ∧ (∀ (q : Task), List.Mem q C.queries → C.baseline.qualNew q) ∧ O.le (CaeAxioms.Core.sumList V O C.offlineCosts) (CaeAxioms.Core.sumList V O (List.map C.baseCost C.queries)) ∧ O.le (CaeAxioms.Core.sumList V O (List.map C.onlineCost C.queries)) (CaeAxioms.Core.sumList V O (List.map C.baseCost C.queries)) ∧ (∀ (c : V), List.Mem c C.offlineCosts → O.le c (CaeAxioms.Core.sumList V O (List.map C.baseCost C.queries))) :=
  CaeAxioms.Core.amortized_lifecycle_cost_bounds Task V O C

/-- [rational_mechanics|Z=5/H 可选建模假设] 可测状态本构单值闭合假设 (h_c4c75041dee4)；开放待定项：具体物态方程函数形式与有效温压区间 -/
structure Hyp_h_c4c75041dee4 (Pt : Type u0) (X : Type u1) (Z : Type u2) (Y : Type u3) (V : Type u4) (O : CaeAxioms.Core.OrderedValueDomain V) where
  eos : CaeAxioms.Core.MeasurableEosClosureHyp Pt X Z Y V O

theorem hyp_h_c4c75041dee4_nonempty :
    Nonempty (Hyp_h_c4c75041dee4 Int Int Int Int Int CaeAxioms.Core.intOrderedValueDomain) :=
  match CaeAxioms.Core.measurableEosClosureHyp_nonempty with
  | ⟨e⟩ => ⟨{ eos := e }⟩

/-- [carrier_poly_vv|Z=5/T 定理] 无泄漏强基线全周期摊销达标定理 (h_55f2aa06e13c)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_55f2aa06e13c (State : Type u0) (Obs : Type u1) (Task : Type u2) (V : Type u3) (O : CaeAxioms.Core.OrderedValueDomain V) (Ch : CaeAxioms.Core.ReadOnlyObservationChannel State Obs) (taskState : Task → State) (sched : List Bool) (Sep : CaeAxioms.Core.CalibrationValidationSeparation Task) (C : CaeAxioms.Core.AmortizedLifecycleCostSpec Task V O) (taskQual : State → Prop) (hHeldOut : ∀ (q : Task), List.Mem q C.queries → Sep.valSet q) (hQualEvolve : ∀ (q : Task), C.baseline.qualNew q ↔ taskQual (CaeAxioms.Core.iterateEvolution State Ch.evolve sched.length (taskState q))) :
    (∃ (q : Task), List.Mem q C.queries ∧ CaeAxioms.Core.runDiagnosticSchedule State Obs Ch sched (taskState q) = CaeAxioms.Core.iterateEvolution State Ch.evolve sched.length (taskState q) ∧ taskQual (CaeAxioms.Core.runDiagnosticSchedule State Obs Ch sched (taskState q)) ∧ ¬ Sep.calSet q ∧ C.baseline.qualNew q) ∧ (∀ (q : Task), List.Mem q C.queries → CaeAxioms.Core.runDiagnosticSchedule State Obs Ch sched (taskState q) = CaeAxioms.Core.iterateEvolution State Ch.evolve sched.length (taskState q) ∧ taskQual (CaeAxioms.Core.runDiagnosticSchedule State Obs Ch sched (taskState q)) ∧ ¬ Sep.calSet q ∧ C.baseline.qualNew q) ∧ O.le (CaeAxioms.Core.sumList V O C.offlineCosts) (CaeAxioms.Core.sumList V O (List.map C.baseCost C.queries)) ∧ O.le (CaeAxioms.Core.sumList V O (List.map C.onlineCost C.queries)) (CaeAxioms.Core.sumList V O (List.map C.baseCost C.queries)) ∧ (∀ (c : V), List.Mem c C.offlineCosts → O.le c (CaeAxioms.Core.sumList V O (List.map C.baseCost C.queries))) :=
  CaeAxioms.Core.readonly_heldout_amortized_qualification State Obs Task V O Ch taskState sched Sep C taskQual hHeldOut hQualEvolve

/-- [rational_mechanics|Z=5/H 可选建模假设] 半正定耗散输运符号假设 (h_64c26f9ab2d1)；开放待定项：黏性张量、导热系数或磁扩散率具体函数形式 -/
structure Hyp_h_64c26f9ab2d1 (Pt : Type u0) (V : Type u1) (O : CaeAxioms.Core.OrderedValueDomain V) where
  transport : CaeAxioms.Core.SemidefiniteTransportHyp Pt V O

theorem hyp_h_64c26f9ab2d1_nonempty :
    Nonempty (Hyp_h_64c26f9ab2d1 Int Int CaeAxioms.Core.intOrderedValueDomain) :=
  match CaeAxioms.Core.semidefiniteTransportHyp_nonempty with
  | ⟨t⟩ => ⟨{ transport := t }⟩

/-- [rational_mechanics|Z=5/H 可选建模假设] 凸数学熵对单步耗散假设 (h_9998e7f566c9)；开放待定项：具体凸数学熵泛函与数值熵通量构造 -/
structure Hyp_h_9998e7f566c9 (X : Type u0) (V : Type u1) (O : CaeAxioms.Core.OrderedValueDomain V) where
  entropy : CaeAxioms.Core.ConvexEntropyDissipationHyp X V O

theorem hyp_h_9998e7f566c9_nonempty :
    Nonempty (Hyp_h_9998e7f566c9 Int Int CaeAxioms.Core.intOrderedValueDomain) :=
  match CaeAxioms.Core.convexEntropyDissipationHyp_nonempty with
  | ⟨e⟩ => ⟨{ entropy := e }⟩

/-- [rational_mechanics|Z=7/T 定理] 开放端口本构插入与强制桥接误差界定理 (h_3e4f70e9792f)；传递前提假设锥：不交剖分控制体广延量可加平衡假设、半正定耗散输运符号假设、凸数学熵对单步耗散假设、正体积有限控制区域假设 -/
theorem thm_h_3e4f70e9792f (Pt : Type u0) (X : Type u1) (V : Type u2) (O : CaeAxioms.Core.OrderedValueDomain V) (G : Type u3) (A : CaeAxioms.Core.AdditiveCancelGroup G) (hReg1 : Hyp_h_df7fe1f38a24 Pt V O) (hReg2 : Hyp_h_df7fe1f38a24 Pt V O) (hDisj : CaeAxioms.Core.Disjoint Pt hReg1.region.inRegion hReg2.region.inRegion) (extOf : CaeAxioms.Core.AbstractRegion Pt → G) (hAdd : extOf (CaeAxioms.Core.DisjointUnion Pt hReg1.region.inRegion hReg2.region.inRegion) = A.add (extOf hReg1.region.inRegion) (extOf hReg2.region.inRegion)) (fluxLaw : X → G) (hTrans : Hyp_h_64c26f9ab2d1 Pt V O) (hTransSub : CaeAxioms.Core.Subset Pt hTrans.transport.region.inRegion (CaeAxioms.Core.DisjointUnion Pt hReg1.region.inRegion hReg2.region.inRegion)) (hEnt : Hyp_h_9998e7f566c9 X V O) (hBridge : CaeAxioms.Core.CoerciveBridge X V O) (pts : List Pt) (hPts : ∀ (p : Pt), List.Mem p pts → hTrans.transport.region.inRegion p) (hDomEq : hBridge.dom = hEnt.entropy.convexEntropy.inDom) (hPhiEq : hBridge.phi = hEnt.entropy.convexEntropy.phi) :
    A.add (CaeAxioms.Core.plugOpenFluxPort Pt X V O G A hReg1.region hReg2.region hDisj extOf hAdd fluxLaw hEnt.entropy.u1).bal1 (CaeAxioms.Core.plugOpenFluxPort Pt X V O G A hReg1.region hReg2.region hDisj extOf hAdd fluxLaw hEnt.entropy.u1).bal2 = extOf (CaeAxioms.Core.DisjointUnion Pt hReg1.region.inRegion hReg2.region.inRegion) ∧ O.le O.zero (CaeAxioms.Core.sumList V O (List.map hTrans.transport.dissRate pts)) ∧ (∀ (q : Pt), List.Mem q pts → O.le (hTrans.transport.dissRate q) (CaeAxioms.Core.sumList V O (List.map hTrans.transport.dissRate pts))) ∧ (∀ (q : Pt), List.Mem q pts → CaeAxioms.Core.DisjointUnion Pt hReg1.region.inRegion hReg2.region.inRegion q) ∧ CaeAxioms.Core.SublevelStep X V O hEnt.entropy.convexEntropy.inDom hEnt.entropy.convexEntropy.phi hEnt.entropy.u1 hEnt.entropy.u0 ∧ O.le (hBridge.err hEnt.entropy.u1) (hBridge.gap (hEnt.entropy.convexEntropy.phi hEnt.entropy.u0)) :=
  CaeAxioms.Core.coupled_balance_transport_entropy_error_bound Pt X V O G A hReg1.region hReg2.region hDisj extOf hAdd fluxLaw hTrans.transport hTransSub hEnt.entropy hBridge pts hPts hDomEq hPhiEq

/-- [rational_mechanics|Z=5/H 可选建模假设] 正测度代表体元尺度分离假设 (h_e38e456e6c39)；开放待定项：代表体元最小正测度下界标定值与相间界面面积闭合 -/
structure Hyp_h_e38e456e6c39 (Pt : Type u0) (V : Type u1) (O : CaeAxioms.Core.OrderedValueDomain V) where
  rev : CaeAxioms.Core.PositiveMeasureRevHyp Pt V O

theorem hyp_h_e38e456e6c39_nonempty :
    Nonempty (Hyp_h_e38e456e6c39 Int Int CaeAxioms.Core.intOrderedValueDomain) :=
  match CaeAxioms.Core.positiveMeasureRevHyp_nonempty with
  | ⟨r⟩ => ⟨{ rev := r }⟩

/-- [rational_mechanics|Z=5/H 可选建模假设] 受限定连续介质约化子模型假设 (h_e7d159b35804)；开放待定项：具体运动学或本构约化限定阈值、母系统未约化全方程独立误差界 -/
structure Hyp_h_e7d159b35804 (Sys : Type u0) (Pt : Type u1) (Val : Type u2) (V : Type u3) (O : CaeAxioms.Core.OrderedValueDomain V) where
  reduction : CaeAxioms.Core.GuardedRegimeReductionHyp Sys Pt Val V O

theorem hyp_h_e7d159b35804_nonempty :
    Nonempty (Hyp_h_e7d159b35804 Bool Int Int Int CaeAxioms.Core.intOrderedValueDomain) :=
  match CaeAxioms.Core.guardedRegimeReductionHyp_nonempty with
  | ⟨r⟩ => ⟨{ reduction := r }⟩

/-- [logic_identifiability|Z=2/T 定理] 矛盾前提触发爆炸原理定理 (h_30d6690eb69b)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_30d6690eb69b (M : Type u0) (H1 : M → Prop) (H2 : M → Prop) (Q : M → Prop) (hUnsat : CaeAxioms.Core.Unsat M (CaeAxioms.Core.WithProp M H1 H2)) (m : M) (h1 : H1 m) (h2 : H2 m) :
    Q m :=
  CaeAxioms.Core.incompatible_hypotheses_explode M H1 H2 Q hUnsat m h1 h2

/-- [diff_geom_measure|Z=3/D] 双线性度规张量 (h_e4fc221ae446) -/
abbrev Concept_h_e4fc221ae446 (V : Type u0) (Val : Type u1) (A : CaeAxioms.Core.AdditiveCancelGroup Val) : Type (max u0 u1) :=
  CaeAxioms.Core.BilinearMetricTensorSpec V Val A

/-- [diff_geom_measure|Z=4/T 定理] 类光零锥违背赋距同一律定理 (h_2c5c72d47b8c)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_2c5c72d47b8c (V : Type u0) (Val : Type u1) (A : CaeAxioms.Core.AdditiveCancelGroup Val) (O : CaeAxioms.Core.OrderedValueDomain Val) (G : CaeAxioms.Core.BilinearMetricTensorSpec V Val A) (hZeroEq : A.zero = O.zero) (v : V) (hNonZero : v ≠ G.zeroVec) (hNull : G.pair v v = A.zero) (d : V → V → Val) (hDiagZero : d v G.zeroVec = G.pair v v) :
    G.pair v G.zeroVec = A.zero ∧ ¬ CaeAxioms.Core.IsMetric V Val O d :=
  CaeAxioms.Core.indefinite_null_vector_violates_metric_identity V Val A O G hZeroEq v hNonZero hNull d hDiagZero

/-- [relativity_spacetime|Z=4/H 可选建模假设] 动态时空度规曲率响应假设 (h_8a909d598951)；开放待定项：能动量张量物质本构闭合与广义相对论坐标规范条件 -/
structure Hyp_h_8a909d598951 (Metric : Type u0) (Source : Type u1) (G : Type u2) (A : CaeAxioms.Core.AdditiveCancelGroup G) where
  gr : CaeAxioms.Core.DynamicalSpacetimeMetricHyp Metric Source G A

theorem hyp_h_8a909d598951_nonempty :
    Nonempty (Hyp_h_8a909d598951 Int Int Int CaeAxioms.Core.intAdditiveCancelGroup) :=
  match CaeAxioms.Core.dynamicalSpacetimeMetricHyp_nonempty with
  | ⟨h⟩ => ⟨{ gr := h }⟩

/-- [relativity_spacetime|Z=5/T 定理] 有源动态度规偏离平直背景定理 (h_39acd678f475)；传递前提假设锥：动态时空度规曲率响应假设 -/
theorem thm_h_39acd678f475 (Metric : Type u0) (Source : Type u1) (G : Type u2) (A : CaeAxioms.Core.AdditiveCancelGroup G) (hGR : Hyp_h_8a909d598951 Metric Source G A) :
    hGR.gr.curvOp hGR.gr.gCurved ≠ A.zero ∧ hGR.gr.gCurved ≠ hGR.gr.gFlat :=
  CaeAxioms.Core.dynamical_metric_nonzero_source_departs_flat_bg Metric Source G A hGR.gr

/-- [quantum_operator|Z=4/H 可选建模假设] 量子非对易投影测量反作用假设 (h_7eb6c706f729)；开放待定项：具体量子哈密顿量与测量仪器退相干时间尺度 -/
structure Hyp_h_7eb6c706f729 (State : Type u0) (G : Type u1) (A : CaeAxioms.Core.AdditiveCancelGroup G) where
  qm : CaeAxioms.Core.QuantumProjectiveBackactionHyp State G A

theorem hyp_h_7eb6c706f729_nonempty :
    Nonempty (Hyp_h_7eb6c706f729 Int Int CaeAxioms.Core.intAdditiveCancelGroup) :=
  match CaeAxioms.Core.quantumProjectiveBackactionHyp_nonempty with
  | ⟨q⟩ => ⟨{ qm := q }⟩

/-- [quantum_operator|Z=5/T 定理] 量子投影测量改变演化轨线定理 (h_f35828fd1024)；传递前提假设锥：量子非对易投影测量反作用假设 -/
theorem thm_h_f35828fd1024 (State : Type u0) (G : Type u1) (A : CaeAxioms.Core.AdditiveCancelGroup G) (hQM : Hyp_h_7eb6c706f729 State G A) :
    hQM.qm.comm.opB (hQM.qm.comm.opA hQM.qm.psi) ≠ hQM.qm.comm.opA (hQM.qm.comm.opB hQM.qm.psi) ∧ hQM.qm.comm.opB hQM.qm.psi ≠ hQM.qm.psi :=
  CaeAxioms.Core.quantum_projective_backaction_alters_trajectory State G A hQM.qm

/-- [logic_identifiability|Z=3/T 定理] 跨体系未闭合统一边界待定定理 (h_d1c721fa96d9)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_d1c721fa96d9 (M : Type u0) (T : CaeAxioms.Core.Theory M) (P : CaeAxioms.Core.Predicate M) (mPos : M) (mNeg : M) (hPosT : T mPos) (hPosP : P mPos) (hNegT : T mNeg) (hNegNotP : ¬ P mNeg) :
    CaeAxioms.Core.SemanticallyUndetermined M T P :=
  CaeAxioms.Core.cross_regime_unification_open_undetermined M T P mPos mNeg hPosT hPosP hNegT hNegNotP

/-- [param_manifold_nlp|Z=4/T 定理] 广义非线性规划全局下界证书定理 (h_921e38066df9)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_921e38066df9 (X : Type u0) (V : Type u1) (O : CaeAxioms.Core.OrderedValueDomain V) (C : CaeAxioms.Core.GlobalLowerBoundCertSpec X V O) (u : X) (uStar : X) (hu : C.inDom u) (huStar : C.inDom uStar) (hOpt : ∀ (x : X), C.inDom x → O.le (C.obj uStar) (C.obj x)) :
    O.le C.lowerCert (C.obj uStar) ∧ O.le (C.obj uStar) (C.obj u) ∧ O.le C.lowerCert (C.obj u) :=
  CaeAxioms.Core.global_lower_bound_cert_bounds_optimality_gap X V O C u uStar hu huStar hOpt

/-- [continuous_dae_pde|Z=3/D] 连续微分代数与偏微分方程残差系 (h_242e04334352) -/
abbrev Concept_h_242e04334352 (State : Type u0) (GE : Type u1) (GC : Type u2) (AE : CaeAxioms.Core.AdditiveCancelGroup GE) (AC : CaeAxioms.Core.AdditiveCancelGroup GC) : Type (max u0 (max u1 u2)) :=
  CaeAxioms.Core.ContinuousDaePdeSystemSpec State GE GC AE AC

/-- [chaos_multiscale|Z=4/H 可选建模假设] 正李雅普诺夫跨尺度扰动放大假设 (h_d68f79de17e6)；开放待定项：具体李雅普诺夫指数谱、初始微扰量级与宏观可预测视界上限 -/
structure Hyp_h_d68f79de17e6 (V : Type u0) (O : CaeAxioms.Core.OrderedValueDomain V) where
  chaos : CaeAxioms.Core.PositiveLyapunovCrossScaleHyp V O

theorem hyp_h_d68f79de17e6_nonempty :
    Nonempty (Hyp_h_d68f79de17e6 Int CaeAxioms.Core.intOrderedValueDomain) :=
  match CaeAxioms.Core.positiveLyapunovCrossScaleHyp_nonempty with
  | ⟨h⟩ => ⟨{ chaos := h }⟩

/-- [chaos_multiscale|Z=5/T 定理] 正李雅普诺夫微扰越界放大定理 (h_33c0d9eefc0a)；传递前提假设锥：正李雅普诺夫跨尺度扰动放大假设 -/
theorem thm_h_33c0d9eefc0a (V : Type u0) (O : CaeAxioms.Core.OrderedValueDomain V) (hCh : Hyp_h_d68f79de17e6 V O) :
    O.lt O.zero (hCh.chaos.errAt 0) ∧ O.le (hCh.chaos.errAt 0) (hCh.chaos.errAt hCh.chaos.horizonSteps) ∧ O.le hCh.chaos.macroThreshold (hCh.chaos.errAt hCh.chaos.horizonSteps) :=
  CaeAxioms.Core.positive_lyapunov_micro_perturbation_reaches_macro V O hCh.chaos

/-- [chaos_multiscale|Z=5/H 可选建模假设] 全域无视界一致收缩假设 (h_46262a4dfee3)；开放待定项：全域一致收缩常数与扰动范数定义域 -/
structure Hyp_h_46262a4dfee3 (V : Type u0) (O : CaeAxioms.Core.OrderedValueDomain V) where
  contr : CaeAxioms.Core.GlobalUnboundedContractionHyp V O

theorem hyp_h_46262a4dfee3_nonempty :
    Nonempty (Hyp_h_46262a4dfee3 Int CaeAxioms.Core.intOrderedValueDomain) :=
  match CaeAxioms.Core.globalUnboundedContractionHyp_nonempty with
  | ⟨c⟩ => ⟨{ contr := c }⟩

/-- [finite_machine_arith|Z=4/T 定理] 整数格点精确超累加顺序无关定理 (h_1625c6a117de)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_1625c6a117de (F : Type u0) (G : Type u1) (A : CaeAxioms.Core.AdditiveCancelGroup G) (S : CaeAxioms.Core.ExactLatticeSuperaccumulatorSpec F G A) (a : F) (b : F) (c : F) :
    CaeAxioms.Core.Injective F G S.embed ∧ S.accAdd (S.accAdd (S.embed a) (S.embed b)) (S.embed c) = S.accAdd (S.embed a) (S.accAdd (S.embed b) (S.embed c)) ∧ S.accAdd (S.embed a) (S.embed b) = S.accAdd (S.embed b) (S.embed a) :=
  CaeAxioms.Core.exact_lattice_superaccumulator_order_and_grouping_invariant F G A S a b c

/-- [carrier_poly_vv|Z=5/H 可选建模假设] 正权离散求积载体假设 (h_58b72b6319fe)；开放待定项：具体离散求积载体拓扑类型（网格、宏元点云、切割单元、紧支集时空管或谱基）与多项式精度阶 -/
structure Hyp_h_58b72b6319fe (Pt : Type u0) (V : Type u1) (O : CaeAxioms.Core.OrderedValueDomain V) where
  carrier : CaeAxioms.Core.PositiveQuadratureCarrierHyp Pt V O

theorem hyp_h_58b72b6319fe_nonempty :
    Nonempty (Hyp_h_58b72b6319fe Int Int CaeAxioms.Core.intOrderedValueDomain) :=
  match CaeAxioms.Core.positiveQuadratureCarrierHyp_nonempty with
  | ⟨c⟩ => ⟨{ carrier := c }⟩

/-- [carrier_poly_vv|Z=4/H 可选建模假设] 零反作用只读观测通道假设 (h_8629ddda0d84)；开放待定项：实际仪器探测能量或计算诊断侧信道的零回灌隔离边界 -/
structure Hyp_h_8629ddda0d84 (State : Type u0) (Obs : Type u1) where
  ro : CaeAxioms.Core.ReadOnlyZeroBackactionHyp State Obs

theorem hyp_h_8629ddda0d84_nonempty :
    Nonempty (Hyp_h_8629ddda0d84 Int Int) :=
  match CaeAxioms.Core.readOnlyZeroBackactionHyp_nonempty with
  | ⟨r⟩ => ⟨{ ro := r }⟩

/-- [carrier_poly_vv|Z=5/T 定理] 连续错开参考空间同残差投影对照定理 (h_ead6ac0df8c2)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_ead6ac0df8c2 (G : Type u0) (A : CaeAxioms.Core.AdditiveCancelGroup G) (V : Type u1) (O : CaeAxioms.Core.OrderedValueDomain V) (R : CaeAxioms.Core.StaggeredC0ProjectedReferenceSpec G A V O) (uLevel : G) (uFinest : G) (uPlus : G) (uMinus : G) (hJump : A.add uPlus (A.neg uMinus) ≠ A.zero) :
    A.add R.refLeft (A.neg R.refRight) = A.zero ∧ O.le R.refResidual R.deltaFloor ∧ ¬ (A.add uPlus (A.neg R.refLeft) = A.zero ∧ A.add uMinus (A.neg R.refRight) = A.zero) ∧ A.add uLevel (A.neg R.uRef) = A.add (A.add uLevel (A.neg uFinest)) (A.neg (A.add R.uRef (A.neg uFinest))) :=
  CaeAxioms.Core.staggered_c0_reference_exposes_jump_and_decomposes_finest_shift G A V O R uLevel uFinest uPlus uMinus hJump

/-- [carrier_poly_vv|Z=5/T 定理] 未测系统偏差击穿统计置信区间定理 (h_345afed5f116)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_345afed5f116 (V : Type u0) (O : CaeAxioms.Core.OrderedValueDomain V) (B : CaeAxioms.Core.UnmeasuredBiasConfidenceEscapeSpec V O) :
    ¬ O.le B.qTrue (O.add B.qEst B.halfWidth) :=
  CaeAxioms.Core.unmeasured_bias_exceeding_halfwidth_escapes_confidence_interval V O B

/-- [algebra_operator|Z=3/T 定理] 局部预层重叠粘合定理 (h_10f701b8b6cb)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_10f701b8b6cb (Sec : Type u0) (Ov : Type u1) (P : CaeAxioms.Core.PresheafOverlapGluingSpec Sec Ov) (hAgree : P.restrict1 P.s1 = P.restrict2 P.s2) :
    P.restrict1 (P.glue P.s1 P.s2) = P.restrict1 P.s1 ∧ P.restrict2 (P.glue P.s1 P.s2) = P.restrict2 P.s2 ∧ (∀ (g : Sec), P.restrict1 g = P.restrict1 P.s1 → P.restrict2 g = P.restrict2 P.s2 → g = P.glue P.s1 P.s2) :=
  CaeAxioms.Core.presheaf_overlap_agreement_glues_unique_global_section Sec Ov P hAgree

/-- [algebra_operator|Z=4/T 定理] 交换整环莱布尼茨导子平方切律定理 (h_1dc9d051974c)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_1dc9d051974c (R : Type u0) (D : CaeAxioms.Core.IntegralDomain R) (L : CaeAxioms.Core.LeibnizDerivationSpec R D) (a : R) :
    L.deriv D.zero = D.zero ∧ L.deriv (D.mul a a) = D.add (D.mul a (L.deriv a)) (D.mul (L.deriv a) a) :=
  CaeAxioms.Core.leibniz_derivation_zero_and_square_rule R D L a

/-- [diff_geom_measure|Z=3/T 定理] 外微分幂零与广义斯托克斯配对定理 (h_b866f2bc9f28)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_b866f2bc9f28 (Form0 : Type u0) (Form1 : Type u1) (Form2 : Type u2) (Chain1 : Type u3) (Chain2 : Type u4) (G : Type u5) (A : CaeAxioms.Core.AdditiveCancelGroup G) (E : CaeAxioms.Core.ExteriorStokesDualitySpec Form0 Form1 Form2 Chain1 Chain2 G A) (f : Form0) (w : Form1) (c : Chain2) :
    E.pair1 (E.d0 f) (E.bdry2 c) = A.zero ∧ E.pair2 (E.d1 w) c = E.pair1 w (E.bdry2 c) :=
  CaeAxioms.Core.exterior_nilpotent_stokes_exact_boundary_vanishes Form0 Form1 Form2 Chain1 Chain2 G A E f w c

/-- [diff_geom_measure|Z=3/T 定理] 参数形变非退化边界拓扑度不变定理 (h_9f35f7f9419e)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_9f35f7f9419e (Param : Type u0) (Inv : Type u1) (H : CaeAxioms.Core.ContinuousDeformationDegreeSpec Param Inv) (hNoZero : ∀ (p : Param), H.inPath p → H.noBdryZero p) :
    H.degreeOf H.pEnd = H.degreeOf H.pStart ∧ H.noBdryZero H.pStart ∧ H.noBdryZero H.pEnd :=
  CaeAxioms.Core.admissible_deformation_preserves_boundary_degree Param Inv H hNoZero

/-- [diff_geom_measure|Z=4/T 定理] 黎曼正定度规零锥排除定理 (h_d8598042055c)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_d8598042055c (V : Type u0) (Val : Type u1) (A : CaeAxioms.Core.AdditiveCancelGroup Val) (O : CaeAxioms.Core.OrderedValueDomain Val) (R : CaeAxioms.Core.RiemannianPositiveMetricSpec V Val A O) :
    R.tensor.pair R.tensor.zeroVec R.tensor.zeroVec = O.zero ∧ (∀ (v : V), v ≠ R.tensor.zeroVec → R.tensor.pair v v ≠ A.zero) ∧ (∀ (v : V), R.tensor.pair v v = A.zero → v = R.tensor.zeroVec) :=
  CaeAxioms.Core.riemannian_metric_excludes_nonzero_null_vectors V Val A O R

/-- [measure_stochastic|Z=4/T 定理] 非负有限可加测度不交单调定理 (h_faa912b0de60)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_faa912b0de60 (Pt : Type u0) (V : Type u1) (O : CaeAxioms.Core.OrderedValueDomain V) (M : CaeAxioms.Core.AdditiveMeasureSpaceSpec Pt V O) (E1 : CaeAxioms.Core.AbstractRegion Pt) (Rest : CaeAxioms.Core.AbstractRegion Pt) (hDisj : CaeAxioms.Core.Disjoint Pt E1 Rest) :
    M.meas (fun _ => False) = O.zero ∧ O.le (M.meas E1) (M.meas (CaeAxioms.Core.DisjointUnion Pt E1 Rest)) ∧ O.le O.zero (M.meas (CaeAxioms.Core.DisjointUnion Pt E1 Rest)) :=
  CaeAxioms.Core.additive_measure_monotone_on_disjoint_extension Pt V O M E1 Rest hDisj

/-- [measure_stochastic|Z=5/T 定理] 单调滤子鞅塔律期望守恒定理 (h_6080ea1b83d3)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_6080ea1b83d3 (Info : Type u0) (G : Type u1) (A : CaeAxioms.Core.AdditiveCancelGroup G) (F : CaeAxioms.Core.FilteredMartingaleSpec Info G A) :
    F.filtrationLe F.info0 F.info1 ∧ F.exp0 F.m2 = F.m0 ∧ F.exp0 (A.add F.m2 (A.neg F.m0)) = A.zero :=
  CaeAxioms.Core.filtered_martingale_tower_expectation_conservation Info G A F

/-- [measure_stochastic|Z=5/H 可选建模假设] 光滑有界变差零二次变差路径假设 (h_266f4258efad)；开放待定项：具体路径正则性阶与有界变差总变差上界 -/
structure Hyp_h_266f4258efad (V : Type u0) (O : CaeAxioms.Core.OrderedValueDomain V) where
  smooth : CaeAxioms.Core.SmoothZeroQuadVarHyp V O

theorem hyp_h_266f4258efad_nonempty :
    Nonempty (Hyp_h_266f4258efad Int CaeAxioms.Core.intOrderedValueDomain) :=
  match CaeAxioms.Core.smoothZeroQuadVarHyp_nonempty with
  | ⟨s⟩ => ⟨{ smooth := s }⟩

/-- [measure_stochastic|Z=6/H 可选建模假设] 布朗粗糙路径非零二次变差假设 (h_e30fc3177184)；开放待定项：具体扩散系数矩阵、维纳过程维度与伊藤/Stratonovich 积分约定 -/
structure Hyp_h_e30fc3177184 (G : Type u0) (A : CaeAxioms.Core.AdditiveCancelGroup G) (V : Type u1) (O : CaeAxioms.Core.OrderedValueDomain V) where
  brownian : CaeAxioms.Core.BrownianPositiveQuadVarHyp G A V O

theorem hyp_h_e30fc3177184_nonempty :
    Nonempty (Hyp_h_e30fc3177184 Int CaeAxioms.Core.intAdditiveCancelGroup Int CaeAxioms.Core.intOrderedValueDomain) :=
  match CaeAxioms.Core.brownianPositiveQuadVarHyp_nonempty with
  | ⟨b⟩ => ⟨{ brownian := b }⟩

/-- [measure_stochastic|Z=7/T 定理] 布朗非零二次变差伊藤二阶修正定理 (h_e1591b28cdf9)；传递前提假设锥：布朗粗糙路径非零二次变差假设 -/
theorem thm_h_e1591b28cdf9 (G : Type u0) (A : CaeAxioms.Core.AdditiveCancelGroup G) (V : Type u1) (O : CaeAxioms.Core.OrderedValueDomain V) (hB : Hyp_h_e30fc3177184 G A V O) (firstOrderInc : G) :
    O.lt O.zero hB.brownian.quadVar ∧ hB.brownian.quadVar ≠ O.zero ∧ hB.brownian.itoDrift ≠ A.zero ∧ A.add (A.add firstOrderInc hB.brownian.itoDrift) (A.neg firstOrderInc) = hB.brownian.stratToItoShift :=
  CaeAxioms.Core.brownian_positive_qv_forces_nonzero_ito_correction G A V O hB.brownian firstOrderInc

/-- [carrier_poly_vv|Z=6/T 定理] 预层斯托克斯与连续错开参考汇合定理 (h_b73dc1ca289c)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_b73dc1ca289c (Form0 : Type u0) (Form1 : Type u1) (Form2 : Type u2) (Chain1 : Type u3) (Chain2 : Type u4) (G : Type u5) (A : CaeAxioms.Core.AdditiveCancelGroup G) (V : Type u6) (O : CaeAxioms.Core.OrderedValueDomain V) (P : CaeAxioms.Core.PresheafOverlapGluingSpec G G) (E : CaeAxioms.Core.ExteriorStokesDualitySpec Form0 Form1 Form2 Chain1 Chain2 G A) (f : Form0) (w : Form1) (c : Chain2) (R : CaeAxioms.Core.StaggeredC0ProjectedReferenceSpec G A V O) (hLeftLink : P.restrict1 P.s1 = R.refLeft) (hRightLink : P.restrict2 P.s2 = R.refRight) (uLevel : G) (uFinest : G) (uPlus : G) (uMinus : G) (hJump : A.add uPlus (A.neg uMinus) ≠ A.zero) :
    P.restrict1 (P.glue P.s1 P.s2) = R.refLeft ∧ P.restrict2 (P.glue P.s1 P.s2) = R.refRight ∧ (∀ (g : G), P.restrict1 g = R.refLeft → P.restrict2 g = R.refRight → g = P.glue P.s1 P.s2) ∧ E.pair1 (E.d0 f) (E.bdry2 c) = A.zero ∧ E.pair2 (E.d1 w) c = E.pair1 w (E.bdry2 c) ∧ A.add R.refLeft (A.neg R.refRight) = A.zero ∧ O.le R.refResidual R.deltaFloor ∧ ¬ (A.add uPlus (A.neg R.refLeft) = A.zero ∧ A.add uMinus (A.neg R.refRight) = A.zero) ∧ A.add uLevel (A.neg R.uRef) = A.add (A.add uLevel (A.neg uFinest)) (A.neg (A.add R.uRef (A.neg uFinest))) :=
  CaeAxioms.Core.presheaf_stokes_c0_single_valued_synthesis Form0 Form1 Form2 Chain1 Chain2 G A V O P E f w c R hLeftLink hRightLink uLevel uFinest uPlus uMinus hJump

/-- [logic_identifiability|Z=3/T 定理] 单向必要条件反例必存与选支充要补齐定理 (h_3fd41ec7aec8)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_3fd41ec7aec8 (M : Type u0) (C : M → Prop) (T : M → Prop) (G : M → Prop) (hNec : CaeAxioms.Core.RoleNecessaryOnly M C T) :
    (∃ (m : M), C m ∧ ¬ T m) ∧ (CaeAxioms.Core.Entails M T G → CaeAxioms.Core.Entails M (CaeAxioms.Core.WithProp M C G) T → CaeAxioms.Core.RoleEquiv M (CaeAxioms.Core.WithProp M C G) T) :=
  CaeAxioms.Core.necessary_only_countermodel_and_branch_equiv_completion M C T G hNec

/-- [measure_stochastic|Z=5/T 定理] 有限维边缘投影测度同像不可分定理 (h_bd8c30be5d61)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_bd8c30be5d61 (Pt : Type u0) (V : Type u1) (O : CaeAxioms.Core.OrderedValueDomain V) (Marginal : Type u2) (S : CaeAxioms.Core.MarginalProjectionMeasureIndistinguishableSpec Pt V O Marginal) (Rest : CaeAxioms.Core.AbstractRegion Pt) (hDisj : CaeAxioms.Core.Disjoint Pt S.targetEvent Rest) (pred : CaeAxioms.Core.AdditiveMeasureSpaceSpec Pt V O → Prop) (hFac : CaeAxioms.Core.FactorsThrough (CaeAxioms.Core.AdditiveMeasureSpaceSpec Pt V O) Marginal S.marginalProj pred) :
    O.le (S.lawA.meas S.targetEvent) (S.lawA.meas (CaeAxioms.Core.DisjointUnion Pt S.targetEvent Rest)) ∧ O.le (S.lawB.meas S.targetEvent) (S.lawB.meas (CaeAxioms.Core.DisjointUnion Pt S.targetEvent Rest)) ∧ ¬ (∀ (L : CaeAxioms.Core.AdditiveMeasureSpaceSpec Pt V O), pred L ↔ L.meas S.targetEvent = S.lawA.meas S.targetEvent) :=
  CaeAxioms.Core.marginal_projection_measure_indistinguishable Pt V O Marginal S Rest hDisj pred hFac

/-- [algebra_operator|Z=4/T 定理] 加性基准平移差值不变与比值破缺定理 (h_787f7850abeb)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_787f7850abeb (R : Type u0) (D : CaeAxioms.Core.IntegralDomain R) (u1 : R) (u2 : R) (c : R) (hDiff : D.add u2 (D.neg u1) ≠ D.zero) (hc : c ≠ D.zero) :
    D.add (D.add u2 c) (D.neg (D.add u1 c)) = D.add u2 (D.neg u1) ∧ D.mul (D.add u2 c) u1 ≠ D.mul u2 (D.add u1 c) :=
  CaeAxioms.Core.additive_gauge_shift_preserves_diff_breaks_ratio R D u1 u2 c hDiff hc

/-- [algebra_operator|Z=4/T 定理] 异尺度归一化加权序不变与未归一化加和序反转定理 (h_89f27a98065f)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_89f27a98065f (R : Type u0) (OD : CaeAxioms.Core.OrderedIntegralDomain R) (w1 : R) (w2 : R) (r1 : R) (r2 : R) (e1A : R) (e2A : R) (e1B : R) (e2B : R) (hNormLe : OD.ord.le (OD.domain.add (OD.domain.mul (OD.domain.mul w1 e1A) r2) (OD.domain.mul (OD.domain.mul w2 e2A) r1)) (OD.domain.add (OD.domain.mul (OD.domain.mul w1 e1B) r2) (OD.domain.mul (OD.domain.mul w2 e2B) r1))) (hDom1 : OD.ord.lt e1A e1B) (hDom2 : OD.ord.lt e2B e2A) :
    ∃ (s1 : R) (s2 : R) (t1 : R) (t2 : R), OD.ord.lt OD.ord.zero s1 ∧ OD.ord.lt OD.ord.zero s2 ∧ OD.ord.lt OD.ord.zero t1 ∧ OD.ord.lt OD.ord.zero t2 ∧ OD.ord.le (OD.domain.add (OD.domain.mul (OD.domain.mul w1 (OD.domain.mul s1 e1A)) (OD.domain.mul s2 r2)) (OD.domain.mul (OD.domain.mul w2 (OD.domain.mul s2 e2A)) (OD.domain.mul s1 r1))) (OD.domain.add (OD.domain.mul (OD.domain.mul w1 (OD.domain.mul s1 e1B)) (OD.domain.mul s2 r2)) (OD.domain.mul (OD.domain.mul w2 (OD.domain.mul s2 e2B)) (OD.domain.mul s1 r1))) ∧ OD.ord.le (OD.domain.add (OD.domain.mul (OD.domain.mul w1 (OD.domain.mul t1 e1A)) (OD.domain.mul t2 r2)) (OD.domain.mul (OD.domain.mul w2 (OD.domain.mul t2 e2A)) (OD.domain.mul t1 r1))) (OD.domain.add (OD.domain.mul (OD.domain.mul w1 (OD.domain.mul t1 e1B)) (OD.domain.mul t2 r2)) (OD.domain.mul (OD.domain.mul w2 (OD.domain.mul t2 e2B)) (OD.domain.mul t1 r1))) ∧ OD.ord.lt (OD.domain.add (OD.domain.mul s1 e1A) (OD.domain.mul s2 e2A)) (OD.domain.add (OD.domain.mul s1 e1B) (OD.domain.mul s2 e2B)) ∧ OD.ord.lt (OD.domain.add (OD.domain.mul t1 e1B) (OD.domain.mul t2 e2B)) (OD.domain.add (OD.domain.mul t1 e1A) (OD.domain.mul t2 e2A)) :=
  CaeAxioms.Core.normalized_weighted_order_invariance_and_unnormalized_reversal R OD w1 w2 r1 r2 e1A e2A e1B e2B hNormLe hDom1 hDom2

/-- [algebra_operator|Z=4/T 定理] 大基数垫高相对误差稀释定理 (h_0c92d2682702)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_0c92d2682702 (R : Type u0) (OD : CaeAxioms.Core.OrderedIntegralDomain R) (pedestal : R) (d1 : R) (d2 : R) (tau : R) (scaleM : R) (hD2Nonneg : OD.ord.le OD.ord.zero d2) (hTauPos : OD.ord.lt OD.ord.zero tau) (hPedestalDom : OD.ord.le (OD.domain.mul (OD.domain.add d1 (OD.domain.neg d2)) scaleM) (OD.domain.mul pedestal tau)) :
    OD.domain.add (OD.domain.add pedestal d1) (OD.domain.neg (OD.domain.add pedestal d2)) = OD.domain.add d1 (OD.domain.neg d2) ∧ OD.ord.le (OD.domain.mul (OD.domain.add (OD.domain.add pedestal d1) (OD.domain.neg (OD.domain.add pedestal d2))) scaleM) (OD.domain.mul (OD.domain.add pedestal d2) tau) :=
  CaeAxioms.Core.large_pedestal_dilutes_relative_error_preserves_increment_gap R OD pedestal d1 d2 tau scaleM hD2Nonneg hTauPos hPedestalDom

/-- [algebra_operator|Z=5/T 定理] 常数模态配对归零非蕴涵点态归零定理 (h_4e6d3c2f5fe0)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_4e6d3c2f5fe0 (V : Type u0) (G : Type u1) (A : CaeAxioms.Core.AdditiveCancelGroup G) (C : CaeAxioms.Core.ConstantModeConservationSpec V G A) (w : V) (localEval : V → G) (hKerW : C.pairing.pair w = A.zero) (hBaseZero : localEval C.constMode = A.zero) (hPertNonZero : localEval (C.pairing.vAdd C.constMode w) ≠ A.zero) (pred : V → Prop) (hFac : CaeAxioms.Core.FactorsThrough V G C.pairing.pair pred) :
    C.netBalance = A.zero ∧ C.pairing.pair (C.pairing.vAdd C.constMode w) = A.zero ∧ ¬ (∀ (v : V), pred v ↔ localEval v = A.zero) :=
  CaeAxioms.Core.constant_mode_zero_not_entails_pointwise_zero V G A C w localEval hKerW hBaseZero hPertNonZero pred hFac

/-- [functional_metric_space|Z=4/T 定理] 一致值逼近两点差分余项界定理 (h_f37b036e4ec5)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_f37b036e4ec5 (X : Type u0) (R : Type u1) (OD : CaeAxioms.Core.OrderedIntegralDomain R) (fTrue : X → R) (fApprox : X → R) (eps : R) (x1 : X) (x2 : X) (hLow1 : OD.ord.le (OD.domain.neg eps) (OD.domain.add (fApprox x1) (OD.domain.neg (fTrue x1)))) (hHigh1 : OD.ord.le (OD.domain.add (fApprox x1) (OD.domain.neg (fTrue x1))) eps) (hLow2 : OD.ord.le (OD.domain.neg eps) (OD.domain.add (fApprox x2) (OD.domain.neg (fTrue x2)))) (hHigh2 : OD.ord.le (OD.domain.add (fApprox x2) (OD.domain.neg (fTrue x2))) eps) :
    OD.domain.add (OD.domain.add (fApprox x2) (OD.domain.neg (fApprox x1))) (OD.domain.neg (OD.domain.add (fTrue x2) (OD.domain.neg (fTrue x1)))) = OD.domain.add (OD.domain.add (fApprox x2) (OD.domain.neg (fTrue x2))) (OD.domain.neg (OD.domain.add (fApprox x1) (OD.domain.neg (fTrue x1)))) ∧ OD.ord.le (OD.domain.neg (OD.domain.add eps eps)) (OD.domain.add (OD.domain.add (fApprox x2) (OD.domain.neg (fApprox x1))) (OD.domain.neg (OD.domain.add (fTrue x2) (OD.domain.neg (fTrue x1))))) ∧ OD.ord.le (OD.domain.add (OD.domain.add (fApprox x2) (OD.domain.neg (fApprox x1))) (OD.domain.neg (OD.domain.add (fTrue x2) (OD.domain.neg (fTrue x1))))) (OD.domain.add eps eps) :=
  CaeAxioms.Core.uniform_value_approx_two_point_diff_bound X R OD fTrue fApprox eps x1 x2 hLow1 hHigh1 hLow2 hHigh2

/-- [param_manifold_nlp|Z=5/T 定理] 乘积域截面冻结次优上界定理 (h_999f771b187f)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_999f771b187f (X : Type u0) (Y : Type u1) (V : Type u2) (O : CaeAxioms.Core.OrderedValueDomain V) (C : CaeAxioms.Core.GlobalLowerBoundCertSpec (X × Y) V O) (yFixed : Y) (xSlice : X) (xCand : X) (zJointStar : X × Y) (hSliceIn : C.inDom (xSlice, yFixed)) (hCandSlice : C.inDom (xCand, yFixed)) (hSliceOpt : ∀ (x : X), C.inDom (x, yFixed) → O.le (C.obj (xSlice, yFixed)) (C.obj (x, yFixed))) (hJointIn : C.inDom zJointStar) (hJointOpt : ∀ (z : X × Y), C.inDom z → O.le (C.obj zJointStar) (C.obj z)) :
    CaeAxioms.Core.Subset (X × Y) (fun p => C.inDom p ∧ p.2 = yFixed) C.inDom ∧ O.le C.lowerCert (C.obj zJointStar) ∧ O.le (C.obj zJointStar) (C.obj (xSlice, yFixed)) ∧ O.le (C.obj (xSlice, yFixed)) (C.obj (xCand, yFixed)) :=
  CaeAxioms.Core.product_slice_freeze_suboptimal_upper_bound X Y V O C yFixed xSlice xCand zJointStar hSliceIn hCandSlice hSliceOpt hJointIn hJointOpt

/-- [param_manifold_nlp|Z=5/T 定理] 隐式多值约束单支选择次优上界定理 (h_a6f47ce67b1b)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_a6f47ce67b1b (X : Type u0) (Y : Type u1) (V : Type u2) (O : CaeAxioms.Core.OrderedValueDomain V) (inX : X → Prop) (rel : CaeAxioms.Core.BinaryRel X Y) (sel : X → Y) (C : CaeAxioms.Core.GlobalLowerBoundCertSpec (X × Y) V O) (hDomRel : ∀ (p : X × Y), C.inDom p ↔ (inX p.1 ∧ rel p.1 p.2)) (hSel : ∀ (x : X), inX x → rel x (sel x)) (xCand : X) (hCand : inX xCand) (zStar : X × Y) (hStarIn : C.inDom zStar) (hStarOpt : ∀ (z : X × Y), C.inDom z → O.le (C.obj zStar) (C.obj z)) :
    CaeAxioms.Core.Subset (X × Y) (fun p => inX p.1 ∧ p.2 = sel p.1) C.inDom ∧ O.le C.lowerCert (C.obj zStar) ∧ O.le (C.obj zStar) (C.obj (xCand, sel xCand)) :=
  CaeAxioms.Core.implicit_multivalued_single_branch_suboptimal_bound X Y V O inX rel sel C hDomRel hSel xCand hCand zStar hStarIn hStarOpt

/-- [param_manifold_nlp|Z=4/T 定理] 乘积包络下界松弛非对称裕度定理 (h_622ff8210634)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_622ff8210634 (X : Type u0) (Y : Type u1) (R : Type u2) (OD : CaeAxioms.Core.OrderedIntegralDomain R) (inB1 : X → Prop) (inB2 : Y → Prop) (coupled : X × Y → Prop) (g : X × Y → R) (delta : R) (margin : R) (zCorner : X × Y) (hSub : CaeAxioms.Core.Subset (X × Y) coupled (fun p => inB1 p.1 ∧ inB2 p.2)) (hBoxBound : CaeAxioms.Core.Entails (X × Y) (fun p => inB1 p.1 ∧ inB2 p.2) (fun p => OD.ord.le delta (g p))) (hCornerInBox : inB1 zCorner.1 ∧ inB2 zCorner.2) (hCornerEq : g zCorner = delta) (hMarginPos : OD.ord.lt OD.ord.zero margin) (hCoupledSlack : ∀ (z : X × Y), coupled z → OD.ord.le (OD.domain.add (g zCorner) margin) (g z)) :
    CaeAxioms.Core.Entails (X × Y) coupled (fun p => OD.ord.le delta (g p)) ∧ ((inB1 zCorner.1 ∧ inB2 zCorner.2) ∧ (∀ (p : X × Y), inB1 p.1 ∧ inB2 p.2 → OD.ord.le (g zCorner) (g p)) ∧ ¬ coupled zCorner) ∧ (∀ (z : X × Y), coupled z → OD.ord.lt delta (g z) ∧ ¬ OD.ord.le (g z) delta) :=
  CaeAxioms.Core.product_envelope_lower_bound_asymmetric_margin X Y R OD inB1 inB2 coupled g delta margin zCorner hSub hBoxBound hCornerInBox hCornerEq hMarginPos hCoupledSlack

/-- [param_manifold_nlp|Z=5/T 定理] 串联分层冻结可行域投影与下游有损匹配裕度保持定理 (h_9ae2c993b92a)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_9ae2c993b92a (X : Type u0) (Y : Type u1) (R : Type u2) (OD : CaeAxioms.Core.OrderedIntegralDomain R) (F1 : X → Prop) (F2 : X → Y → Prop) (C : CaeAxioms.Core.GlobalLowerBoundCertSpec (X × Y) R OD.ord) (hJointDom : ∀ (p : X × Y), C.inDom p ↔ (F1 p.1 ∧ F2 p.1 p.2)) (g : X → R) (hF1Safe : ∀ (x : X), F1 x ↔ OD.ord.le OD.ord.zero (g x)) (xGreedy : X) (hGreedyF1 : F1 xGreedy) (hEmptyFiber : ∀ (y : Y), ¬ F2 xGreedy y) (xDes : X) (xAct : X) (yAct : Y) (delta : R) (eps : R) (hDesMargin : OD.ord.le delta (g xDes)) (hDrift : OD.ord.le (OD.domain.add (g xDes) (OD.domain.neg (g xAct))) eps) (hEpsLeDelta : OD.ord.le eps delta) (hActF2 : F2 xAct yAct) (zStar : X × Y) (hStarIn : C.inDom zStar) (hStarOpt : ∀ (z : X × Y), C.inDom z → OD.ord.le (C.obj zStar) (C.obj z)) :
    CaeAxioms.Core.Subset X (fun x => ∃ (y : Y), C.inDom (x, y)) F1 ∧ (F1 xGreedy ∧ ∀ (y : Y), ¬ C.inDom (xGreedy, y)) ∧ OD.ord.le (OD.domain.add delta (OD.domain.neg eps)) (g xAct) ∧ C.inDom (xAct, yAct) ∧ OD.ord.le C.lowerCert (C.obj zStar) ∧ OD.ord.le (C.obj zStar) (C.obj (xAct, yAct)) :=
  CaeAxioms.Core.sequential_projection_feasibility_and_lossy_margin_bound X Y R OD F1 F2 C hJointDom g hF1Safe xGreedy hGreedyF1 hEmptyFiber xDes xAct yAct delta eps hDesMargin hDrift hEpsLeDelta hActF2 zStar hStarIn hStarOpt

/-- [continuous_dae_pde|Z=4/T 定理] 等变算子唯一解对称保持定理 (h_b2e0ca9298cf)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_b2e0ca9298cf (State : Type u0) (GE : Type u1) (GC : Type u2) (AE : CaeAxioms.Core.AdditiveCancelGroup GE) (AC : CaeAxioms.Core.AdditiveCancelGroup GC) (S : CaeAxioms.Core.ContinuousDaePdeSystemSpec State GE GC AE AC) (sym : State → State) (hEquivEvol : ∀ (u : State), S.evolRes u = AE.zero → S.evolRes (sym u) = AE.zero) (hEquivAlg : ∀ (u : State), S.algConstraint u = AC.zero → S.algConstraint (sym u) = AC.zero) (uStar : State) (hSol : S.isSolution uStar) (hUnique : ∀ (v : State), S.isSolution v → v = uStar) :
    S.isSolution (sym uStar) ∧ sym uStar = uStar :=
  CaeAxioms.Core.equivariant_unique_solution_preserves_symmetry State GE GC AE AC S sym hEquivEvol hEquivAlg uStar hSol hUnique

/-- [rational_mechanics|Z=6/T 定理] 受限定约化子模型正向导出定理 (h_6d6ba318ddb6)；传递前提假设锥：正体积有限控制区域假设、受限定连续介质约化子模型假设 -/
theorem thm_h_6d6ba318ddb6 (Sys : Type u0) (Pt : Type u1) (Val : Type u2) (V : Type u3) (O : CaeAxioms.Core.OrderedValueDomain V) (hRed : Hyp_h_e7d159b35804 Sys Pt Val V O) (s : Sys) (hParent : hRed.reduction.parentBalance s) (hGuard : hRed.reduction.regimeGuard s) (pts : List Pt) (hPts : ∀ (p : Pt), List.Mem p pts → hRed.reduction.region.inRegion p) :
    hRed.reduction.reducedEq s ∧ hRed.reduction.region.volOf hRed.reduction.region.inRegion ≠ O.zero ∧ CaeAxioms.Core.sumList V O (List.map (hRed.reduction.guardOp (hRed.reduction.stateField s)) pts) = O.zero :=
  CaeAxioms.Core.guarded_regime_reduction_forward Sys Pt Val V O hRed.reduction s hParent hGuard pts hPts

/-- [rational_mechanics|Z=6/T 定理] 可测状态子域本构闭合保持定理 (h_db447337a75e)；传递前提假设锥：可测状态本构单值闭合假设、正体积有限控制区域假设 -/
theorem thm_h_db447337a75e (Pt : Type u0) (X : Type u1) (Z : Type u2) (Y : Type u3) (V : Type u4) (O : CaeAxioms.Core.OrderedValueDomain V) (hEos : Hyp_h_c4c75041dee4 Pt X Z Y V O) (subReg : CaeAxioms.Core.AbstractRegion Pt) (extReg : CaeAxioms.Core.AbstractRegion Pt) (hSub : CaeAxioms.Core.Subset Pt subReg hEos.eos.region.inRegion) (hDisjExt : CaeAxioms.Core.Disjoint Pt hEos.eos.region.inRegion extReg) :
    hEos.eos.region.volOf hEos.eos.region.inRegion ≠ O.zero ∧ CaeAxioms.Core.Disjoint Pt subReg extReg ∧ (∀ (p : Pt), subReg p → ∃ (y : Y), hEos.eos.eosRel (hEos.eos.obsState (hEos.eos.stateField p)) y ∧ ∀ (y' : Y), hEos.eos.eosRel (hEos.eos.obsState (hEos.eos.stateField p)) y' → y' = y) :=
  CaeAxioms.Core.measurable_eos_subdomain_closure_preservation Pt X Z Y V O hEos.eos subReg extReg hSub hDisjExt

/-- [rational_mechanics|Z=6/T 定理] 守恒总能量耗散与分项逆号恢复并存定理 (h_618ba85c37cf)；传递前提假设锥：半正定耗散输运符号假设、正体积有限控制区域假设 -/
theorem thm_h_618ba85c37cf (Pt : Type u0) (R : Type u1) (OD : CaeAxioms.Core.OrderedIntegralDomain R) (hTrans : Hyp_h_64c26f9ab2d1 Pt R OD.ord) (pts : List Pt) (hPts : ∀ (p : Pt), List.Mem p pts → hTrans.transport.region.inRegion p) (e1In : R) (e2In : R) (e1Out : R) (e2Out : R) (hBalance : OD.domain.add (OD.domain.add e1In e2In) (OD.domain.neg (OD.domain.add e1Out e2Out)) = CaeAxioms.Core.sumList R OD.ord (List.map hTrans.transport.dissRate pts)) (hSecondDrop : OD.ord.lt (CaeAxioms.Core.sumList R OD.ord (List.map hTrans.transport.dissRate pts)) (OD.domain.add e2In (OD.domain.neg e2Out))) :
    OD.ord.le OD.ord.zero (CaeAxioms.Core.sumList R OD.ord (List.map hTrans.transport.dissRate pts)) ∧ OD.ord.le (OD.domain.add e1Out e2Out) (OD.domain.add e1In e2In) ∧ OD.ord.lt e1In e1Out :=
  CaeAxioms.Core.conserved_total_dissipation_allows_subterm_recovery Pt R OD hTrans.transport pts hPts e1In e2In e1Out e2Out hBalance hSecondDrop

/-- [rational_mechanics|Z=4/T 定理] 守恒库存累积消耗全视界安全保持与前段截断非蕴涵定理 (h_b8a68392f518)；传递前提假设锥：无（纯逻辑或纯数学定理） -/
theorem thm_h_b8a68392f518 (Time : Type u0) (V : Type u1) (O : CaeAxioms.Core.OrderedValueDomain V) (shortH : Time → Prop) (fullH : Time → Prop) (hSub : CaeAxioms.Core.Subset Time shortH fullH) (initStock : V) (critStock : V) (stock : Time → V) (cumDrain : Time → V) (hCons : ∀ (t : Time), fullH t → O.add (stock t) (cumDrain t) = initStock) (hShortSafe : CaeAxioms.Core.Entails Time shortH (fun t => O.le critStock (stock t))) (tLate : Time) (hLateIn : fullH tLate) (hDrainExceeds : O.lt initStock (O.add critStock (cumDrain tLate))) :
    (∀ (t : Time), shortH t → O.add (stock t) (cumDrain t) = initStock) ∧ ¬ shortH tLate ∧ ¬ O.le critStock (stock tLate) ∧ ¬ CaeAxioms.Core.Entails Time fullH (fun t => O.le critStock (stock t)) :=
  CaeAxioms.Core.conserved_inventory_horizon_safety_and_prefix_nonentailment Time V O shortH fullH hSub initStock critStock stock cumDrain hCons hShortSafe tLate hLateIn hDrainExceeds

/-- [rational_mechanics|Z=6/T 定理] 代表体元尺度分离与半正定各向异性张量耗散保持定理 (h_6adfbdb8451d)；传递前提假设锥：半正定耗散输运符号假设、正体积有限控制区域假设、正测度代表体元尺度分离假设 -/
theorem thm_h_6adfbdb8451d (Pt : Type u0) (Vec : Type u1) (R : Type u2) (OD : CaeAxioms.Core.OrderedIntegralDomain R) (hRev : Hyp_h_e38e456e6c39 Pt R OD.ord) (hTrans : Hyp_h_64c26f9ab2d1 Pt R OD.ord) (T : CaeAxioms.Core.SymmetricBilinearFormSpec Vec R OD) (vel1 : Pt → Vec) (vel2 : Pt → Vec) (hRegEq : hRev.rev.region = hTrans.transport.region) (hDissLaw : ∀ (p : Pt), hTrans.transport.region.inRegion p → hTrans.transport.dissRate p = T.tensor.pair (T.vAdd (vel1 p) (vel2 p)) (T.vAdd (vel1 p) (vel2 p))) (pts : List Pt) (hPts : ∀ (p : Pt), List.Mem p pts → hRev.rev.region.inRegion p) :
    OD.ord.lt hRev.rev.vMicro hRev.rev.vRev ∧ OD.ord.lt hRev.rev.vRev hRev.rev.vMacro ∧ hRev.rev.region.volOf hRev.rev.region.inRegion ≠ OD.ord.zero ∧ (∀ (p : Pt), hRev.rev.region.inRegion p → hTrans.transport.dissRate p = OD.domain.add (OD.domain.add (T.tensor.pair (vel1 p) (vel1 p)) (OD.domain.add (T.tensor.pair (vel1 p) (vel2 p)) (T.tensor.pair (vel1 p) (vel2 p)))) (T.tensor.pair (vel2 p) (vel2 p)) ∧ OD.ord.le OD.ord.zero (hTrans.transport.dissRate p)) ∧ CaeAxioms.Core.sumList R OD.ord (List.map hTrans.transport.dissRate pts) = CaeAxioms.Core.sumList R OD.ord (List.map (fun p => T.tensor.pair (T.vAdd (vel1 p) (vel2 p)) (T.vAdd (vel1 p) (vel2 p))) pts) ∧ OD.ord.le OD.ord.zero (CaeAxioms.Core.sumList R OD.ord (List.map hTrans.transport.dissRate pts)) :=
  CaeAxioms.Core.rev_scale_separated_anisotropic_tensor_dissipation Pt Vec R OD hRev.rev hTrans.transport T vel1 vel2 hRegEq hDissLaw pts hPts

/-- [chaos_multiscale|Z=6/T 定理] 全域无视界一致收缩有界定理 (h_535e8921e229)；传递前提假设锥：全域无视界一致收缩假设 -/
theorem thm_h_535e8921e229 (V : Type u0) (O : CaeAxioms.Core.OrderedValueDomain V) (hContr : Hyp_h_46262a4dfee3 V O) :
    ∀ (k : Nat), O.le (hContr.contr.errAt k) (hContr.contr.errAt 0) :=
  CaeAxioms.Core.global_contraction_bounds_all_steps V O hContr.contr

/-- [carrier_poly_vv|Z=6/T 定理] 正权离散求积总测度非负定理 (h_02e7a4aa6675)；传递前提假设锥：正权离散求积载体假设 -/
theorem thm_h_02e7a4aa6675 (Pt : Type u0) (V : Type u1) (O : CaeAxioms.Core.OrderedValueDomain V) (hQuad : Hyp_h_58b72b6319fe Pt V O) :
    (∃ (p : Pt), List.Mem p hQuad.carrier.nodes ∧ hQuad.carrier.region p ∧ O.lt O.zero (hQuad.carrier.weight p)) ∧ O.le O.zero (CaeAxioms.Core.sumList V O (List.map hQuad.carrier.weight hQuad.carrier.nodes)) :=
  CaeAxioms.Core.positive_quadrature_carrier_total_measure_nonneg Pt V O hQuad.carrier

/-- [carrier_poly_vv|Z=5/T 定理] 零反作用只读观测调度不变定理 (h_5e40791db5c5)；传递前提假设锥：零反作用只读观测通道假设 -/
theorem thm_h_5e40791db5c5 (State : Type u0) (Obs : Type u1) (hRo : Hyp_h_8629ddda0d84 State Obs) (sched : List Bool) :
    (hRo.ro.channel.stepWithDiag true hRo.ro.s0).1 = hRo.ro.channel.evolve hRo.ro.s0 ∧ CaeAxioms.Core.runDiagnosticSchedule State Obs hRo.ro.channel sched hRo.ro.s0 = CaeAxioms.Core.iterateEvolution State hRo.ro.channel.evolve sched.length hRo.ro.s0 :=
  CaeAxioms.Core.readonly_zero_backaction_preserves_schedule State Obs hRo.ro sched

/-- [measure_stochastic|Z=6/T 定理] 光滑零二次变差消除二阶伊藤漂移定理 (h_2b4a4741fc4a)；传递前提假设锥：光滑有界变差零二次变差路径假设 -/
theorem thm_h_2b4a4741fc4a (V : Type u0) (O : CaeAxioms.Core.OrderedValueDomain V) (hSmooth : Hyp_h_266f4258efad V O) :
    O.lt O.zero hSmooth.smooth.dt ∧ hSmooth.smooth.quadVar = O.zero ∧ hSmooth.smooth.itoSecondDrift hSmooth.smooth.quadVar = O.zero :=
  CaeAxioms.Core.smooth_zero_qv_eliminates_second_order_ito_drift V O hSmooth.smooth

end CaeAxioms.Generated
