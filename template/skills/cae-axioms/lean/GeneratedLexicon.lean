-- Copyright 2026 Xinyu Li (Xinyu-Li-1997)
-- SPDX-License-Identifier: Apache-2.0
/-
  GeneratedLexicon.lean
  由 runtime/axioms/lexicon_engine.py 依据 lexicon/concepts.jsonl 自动生成，请勿手工修改。
  所有公开声明均仅使用显式圆括号参数 (x : T)，不含隐式参数、类型类参数或自定义全局公理。
  L1 抽象空间区域不引用 L2H 正体积假设；除 L1.Int 与 Nonempty 见证外，全部上位概念均采用多态显式承载类型。
-/

import CoreSignatures

set_option autoImplicit false

namespace CaeAxioms.Generated

/-- [L0/P] 集合 (h_791b66a85564) -/
abbrev Concept_h_791b66a85564 (α : Type) : Type := α → Prop

/-- [L0/P] 元素 (h_8bf6bdf1480d) -/
abbrev Concept_h_8bf6bdf1480d (α : Type) : Type := α

/-- [L0/P] 命题 (h_2f5a7805af21) -/
abbrev Concept_h_2f5a7805af21 : Type := Prop

/-- [L0/P] 属于 (h_58eb1e83aad5) -/
abbrev Concept_h_58eb1e83aad5 (α : Type) (x : α) (S : α → Prop) : Prop := S x

/-- [L0/P] 相等 (h_986b6090b2a3) -/
abbrev Concept_h_986b6090b2a3 (α : Type) (a : α) (b : α) : Prop := a = b

/-- [L0/D] 映射 (h_e7160d0f5851) -/
abbrev Concept_h_e7160d0f5851 (α : Type) (β : Type) : Type := α → β

/-- [L0/D] 蕴涵 (h_63eb6a8876a7) -/
abbrev Concept_h_63eb6a8876a7 (M : Type) (T : M → Prop) (P : M → Prop) : Prop :=
  CaeAxioms.Core.Entails M T P

/-- [L0/D] 语义待定状态 (h_a14bf031dcb3) -/
abbrev Concept_h_a14bf031dcb3 (M : Type) (T : M → Prop) (P : M → Prop) : Prop :=
  CaeAxioms.Core.SemanticallyUndetermined M T P

/-- [L0/T 定理] 全称量词论域反变性 (h_b427c1732520)；传递依赖假设：无（纯逻辑或纯数学定理） -/
theorem thm_h_b427c1732520
    (α : Type) (A : α → Prop) (B : α → Prop) (P : α → Prop)
    (hSub : ∀ (x : α), A x → B x)
    (hAllB : ∀ (x : α), B x → P x) :
    ∀ (x : α), A x → P x :=
  CaeAxioms.Core.forall_domain_antitone α A B P hSub hAllB

/-- [L0/T 定理] 下位附加约束合取反驳界 (h_90bac4c0df18)；传递依赖假设：无（纯逻辑或纯数学定理） -/
theorem thm_h_90bac4c0df18
    (M : Type) (Upper : M → Prop) (Sub : M → Prop)
    (hConjUnsat : CaeAxioms.Core.Unsat M (CaeAxioms.Core.WithProp M Upper Sub))
    (m : M) (hUpper : Upper m) :
    ¬ Sub m ∧ CaeAxioms.Core.Satisfiable M Upper :=
  CaeAxioms.Core.subordinate_conjunction_refutation_scope M Upper Sub hConjUnsat m hUpper

/-- [L1/P] 有序值域 (h_67562b27535e) -/
abbrev Concept_h_67562b27535e (V : Type) : Type := CaeAxioms.Core.OrderedValueDomain V

/-- [L1/P] 零元 (h_d9900eed1ea9) -/
abbrev Concept_h_d9900eed1ea9 (V : Type) (O : CaeAxioms.Core.OrderedValueDomain V) : V := O.zero

/-- [L1/P] 整数 (h_cfd26ff262cb) -/
abbrev Concept_h_cfd26ff262cb : Type := Int

/-- [L1/P] 小于等于 (h_75bde5661c94) -/
abbrev Concept_h_75bde5661c94 (V : Type) (O : CaeAxioms.Core.OrderedValueDomain V) (a : V) (b : V) : Prop :=
  O.le a b

/-- [L1/P] 空间区域 (h_37723fc49670) -/
abbrev Concept_h_37723fc49670 (Pt : Type) : Type := CaeAxioms.Core.AbstractRegion Pt

/-- [L1/P] 状态 (h_66c1787f3acf) -/
abbrev Concept_h_66c1787f3acf (α : Type) : Type := α

/-- [L1/D] 度量 (h_1ae4372631f4) -/
abbrev Concept_h_1ae4372631f4 (α : Type) (V : Type) (O : CaeAxioms.Core.OrderedValueDomain V) (d : α → α → V) : Prop :=
  CaeAxioms.Core.IsMetric α V O d

/-- [L1/D] 泛函 (h_861fd4ca6f23) -/
abbrev Concept_h_861fd4ca6f23 (α : Type) (V : Type) : Type := α → V

/-- [L1/D] 泛函单步不增 (h_1d8a3785f913) -/
abbrev Concept_h_1d8a3785f913 (α : Type) (V : Type) (O : CaeAxioms.Core.OrderedValueDomain V) (dom : α → Prop) (phi : α → V) (u1 : α) (u0 : α) : Prop :=
  CaeAxioms.Core.SublevelStep α V O dom phi u1 u0

/-- [L1/D] 离散算子逆有界性 (h_c1daf44910be) -/
abbrev Concept_h_c1daf44910be (α : Type) (V : Type) (O : CaeAxioms.Core.OrderedValueDomain V) : Type :=
  CaeAxioms.Core.InverseStability α V O

/-- [L1/D] 局部截断残差界 (h_aff6e1e89d3f) -/
abbrev Concept_h_aff6e1e89d3f (α : Type) (V : Type) (O : CaeAxioms.Core.OrderedValueDomain V) (res : α → V) (u : α) (b : V) : Prop :=
  O.le (res u) b

/-- [L1/T 定理] 离散解误差上界 (h_e64b8f21fa08)；传递依赖假设：无（纯逻辑或纯数学定理） -/
theorem thm_h_e64b8f21fa08
    (α : Type) (V : Type) (O : CaeAxioms.Core.OrderedValueDomain V)
    (S : CaeAxioms.Core.InverseStability α V O)
    (u : α) (resBound : V)
    (hDom : S.dom u)
    (hRes : O.le (S.resNorm u) resBound) :
    O.le (S.errNorm u) (S.gain resBound) :=
  CaeAxioms.Core.discrete_error_upper_bound α V O S u resBound hDom hRes

/-- [L1/T 定理] 泛函误差强制转换条件 (h_417176ddb439)；传递依赖假设：无（纯逻辑或纯数学定理） -/
theorem thm_h_417176ddb439
    (α : Type) (V : Type) (O : CaeAxioms.Core.OrderedValueDomain V)
    (B : CaeAxioms.Core.CoerciveBridge α V O)
    (u0 : α) (u1 : α)
    (hStep : CaeAxioms.Core.SublevelStep α V O B.dom B.phi u1 u0) :
    O.le (B.err u1) (B.gap (B.phi u0)) :=
  CaeAxioms.Core.coercive_sublevel_to_error_bound α V O B u0 u1 hStep

/-- [L1/T 定理] 幂等线性投影零空间保持 (h_68491667da91)；传递依赖假设：无（纯逻辑或纯数学定理） -/
theorem thm_h_68491667da91
    (S : Type) (V : Type) (P : CaeAxioms.Core.IdempotentLinearProj S V)
    (u : V) (w : V) (hw : P.proj w = P.zero) :
    P.proj (P.add (P.proj u) w) = P.proj u :=
  CaeAxioms.Core.idempotent_proj_fixes_image_with_kernel_perturbation S V P u w hw

/-- [L1/T 定理] 反对称对偶项求和抵消恒等式 (h_90cc97f4a554)；传递依赖假设：无（纯逻辑或纯数学定理） -/
theorem thm_h_90cc97f4a554
    (G : Type) (A : CaeAxioms.Core.AdditiveCancelGroup G)
    (a1 : G) (a2 : G) (f : G) :
    A.add (A.add a1 f) (A.add a2 (A.neg f)) = A.add a1 a2 :=
  CaeAxioms.Core.antisymmetric_pair_sum_cancels G A a1 a2 f

/-- [L2H/H 可选建模假设] 有限区域广延量可加假设 (h_55e1e5034c0b)；待定项：界面交换通量表达式、内部源项表达式 -/
structure Hyp_h_55e1e5034c0b
    (V : Type) (O : CaeAxioms.Core.OrderedValueDomain V)
    (G : Type) (A : CaeAxioms.Core.AdditiveCancelGroup G) where
  region : CaeAxioms.Core.PositiveVolumeRegion V O
  qLeft : G
  qRight : G
  qTotal : G
  additive : qTotal = A.add qLeft qRight

theorem hyp_h_55e1e5034c0b_nonempty :
    Nonempty (Hyp_h_55e1e5034c0b Int CaeAxioms.Core.intOrderedValueDomain Int CaeAxioms.Core.intAdditiveCancelGroup) :=
  ⟨{
    region := { vol := 2, vmin := 1, vmin_pos := by decide, vol_ge_vmin := by decide }
    qLeft := 1
    qRight := 2
    qTotal := 3
    additive := rfl
  }⟩

/-- [L2H/H 可选建模假设] 正质量伽利略变换不变性假设 (h_db9ddb911819)；待定项：界面应力与热流本构关系 -/
structure Hyp_h_db9ddb911819
    (V : Type) (O : CaeAxioms.Core.OrderedValueDomain V)
    (G : Type) (A : CaeAxioms.Core.AdditiveCancelGroup G) where
  region : CaeAxioms.Core.PositiveVolumeRegion V O
  boost : CaeAxioms.Core.GalileanBoost V O G A

theorem hyp_h_db9ddb911819_nonempty :
    Nonempty (Hyp_h_db9ddb911819 Int CaeAxioms.Core.intOrderedValueDomain Int CaeAxioms.Core.intAdditiveCancelGroup) :=
  ⟨{
    region := { vol := 2, vmin := 1, vmin_pos := by decide, vol_ge_vmin := by decide }
    boost := { mass := 1, mass_pos := by decide, shift := 0 }
  }⟩

/-- [L2H/T 定理] 相邻控制体界面通量抵消 (h_e9dd8b9f8d95)；传递依赖假设：有限区域广延量可加假设、正质量伽利略变换不变性假设 -/
theorem thm_h_e9dd8b9f8d95
    (V : Type) (O : CaeAxioms.Core.OrderedValueDomain V)
    (G : Type) (A : CaeAxioms.Core.AdditiveCancelGroup G)
    (hAdd : Hyp_h_55e1e5034c0b V O G A)
    (hGal : Hyp_h_db9ddb911819 V O G A)
    (flux : G) :
    hAdd.region.vol ≠ O.zero ∧
    hGal.region.vol ≠ O.zero ∧
    O.lt O.zero hGal.boost.mass ∧
    A.add (A.add hAdd.qLeft flux) (A.add hAdd.qRight (A.neg flux)) = A.add hAdd.qLeft hAdd.qRight :=
  CaeAxioms.Core.adjacent_control_volume_flux_cancels
    V O G A hAdd.region hGal.region hGal.boost hAdd.qLeft hAdd.qRight flux

/-- [L2H/D] 速度场无散条件 (h_13e7ce841109) -/
abbrev Concept_h_13e7ce841109 (X : Type) (Vel : Type) (V : Type) (O : CaeAxioms.Core.OrderedValueDomain V) (inRegion : CaeAxioms.Core.AbstractRegion X) (divOp : (X → Vel) → X → V) (vel : X → Vel) : Prop :=
  CaeAxioms.Core.DivergenceFreeOn X Vel V O inRegion divOp vel

/-- [L2H/H 可选建模假设] 不可压缩流动简化假设 (h_06087b34510a)；待定项：压力边界闭合条件 -/
structure Hyp_h_06087b34510a
    (X : Type) (Vel : Type)
    (V : Type) (O : CaeAxioms.Core.OrderedValueDomain V) where
  region : CaeAxioms.Core.PositiveVolumeRegion V O
  inRegion : CaeAxioms.Core.AbstractRegion X
  region_nonempty : ∃ (x : X), inRegion x
  divOp : (X → Vel) → X → V
  vel : X → Vel
  div_free : CaeAxioms.Core.DivergenceFreeOn X Vel V O inRegion divOp vel

theorem hyp_h_06087b34510a_nonempty :
    Nonempty (Hyp_h_06087b34510a Int Int Int CaeAxioms.Core.intOrderedValueDomain) :=
  ⟨{
    region := { vol := 2, vmin := 1, vmin_pos := by decide, vol_ge_vmin := by decide }
    inRegion := fun x => (0 : Int) < x
    region_nonempty := ⟨1, by decide⟩
    divOp := fun _ _ => 0
    vel := fun x => x
    div_free := fun _ _ => rfl
  }⟩

/-- [L2H/H 可选建模假设] 可测状态方程与输运符号假设 (h_20040cd35d57)；待定项：具体物态方程函数形式、黏性与导热系数表达式 -/
structure Hyp_h_20040cd35d57
    (X : Type) (Z : Type) (Y : Type)
    (V : Type) (O : CaeAxioms.Core.OrderedValueDomain V) where
  region : CaeAxioms.Core.PositiveVolumeRegion V O
  eosTransport : CaeAxioms.Core.MeasurableEosTransportHyp X Z Y V O

theorem hyp_h_20040cd35d57_nonempty :
    Nonempty (Hyp_h_20040cd35d57 Int Int Int Int CaeAxioms.Core.intOrderedValueDomain) :=
  match CaeAxioms.Core.measurableEosTransportHyp_nonempty with
  | ⟨hEos⟩ =>
    ⟨{
      region := { vol := 2, vmin := 1, vmin_pos := by decide, vol_ge_vmin := by decide }
      eosTransport := hEos
    }⟩

/-- [L2H/H 可选建模假设] 相变界面法向动量平衡假设 (h_28652b0b011a)；待定项：界面毛细应力与黏性应力本构闭合 -/
structure Hyp_h_28652b0b011a
    (V : Type) (O : CaeAxioms.Core.OrderedValueDomain V)
    (G : Type) (A : CaeAxioms.Core.AdditiveCancelGroup G) where
  region : CaeAxioms.Core.PositiveVolumeRegion V O
  jump : CaeAxioms.Core.PhaseChangeJumpAssumptions G A

theorem hyp_h_28652b0b011a_nonempty :
    Nonempty (Hyp_h_28652b0b011a Int CaeAxioms.Core.intOrderedValueDomain Int CaeAxioms.Core.intAdditiveCancelGroup) :=
  match CaeAxioms.Core.phaseChangeJumpAssumptions_nonempty with
  | ⟨hJump⟩ =>
    ⟨{
      region := { vol := 2, vmin := 1, vmin_pos := by decide, vol_ge_vmin := by decide }
      jump := hJump
    }⟩

/-- [L2H/T 定理] 相变界面法向动量跳跃条件 (h_a1a8a844d547)；传递依赖假设：相变界面法向动量平衡假设、有限区域广延量可加假设、正质量伽利略变换不变性假设 -/
theorem thm_h_a1a8a844d547
    (V : Type) (O : CaeAxioms.Core.OrderedValueDomain V)
    (G : Type) (A : CaeAxioms.Core.AdditiveCancelGroup G)
    (hAdd : Hyp_h_55e1e5034c0b V O G A)
    (hGal : Hyp_h_db9ddb911819 V O G A)
    (hJump : Hyp_h_28652b0b011a V O G A) :
    hAdd.region.vol ≠ O.zero ∧ O.lt O.zero hGal.boost.mass ∧ hJump.jump.dp ≠ A.zero :=
  ⟨CaeAxioms.Core.positiveVolumeRegion_vol_ne_zero V O hAdd.region,
   ⟨hGal.boost.mass_pos,
    CaeAxioms.Core.phase_change_jump_assumptions_nonzero G A hJump.jump⟩⟩

/-- [L2E/T 定理] 多对一映射不可区分性 (h_699f612e1542)；传递依赖假设：无（纯逻辑或纯数学定理） -/
theorem thm_h_699f612e1542
    (X : Type) (R : Type)
    (M : CaeAxioms.Core.ManyToOneMap X R)
    (pred : X → Prop)
    (hFac : CaeAxioms.Core.FactorsThrough X R M.proj pred)
    (xPos : X) (xNeg : X)
    (hEq : M.proj xPos = M.proj xNeg)
    (hPos : M.target xPos)
    (hNeg : ¬ M.target xNeg) :
    ¬ (∀ (x : X), pred x ↔ M.target x) :=
  CaeAxioms.Core.many_to_one_indistinguishable X R M pred hFac xPos xNeg hEq hPos hNeg

/-- [L2E/D] 标定数据与确认数据分离条件 (h_0162a4b5d440) -/
abbrev Concept_h_0162a4b5d440 (α : Type) (A : α → Prop) (B : α → Prop) : Prop := ∀ (x : α), A x → ¬ B x

/-- [L2E/T 定理] 同源有损表征多代理合取不可分性 (h_a5d8c1eaefb0)；传递依赖假设：无（纯逻辑或纯数学定理） -/
theorem thm_h_a5d8c1eaefb0
    (Idx : Type) (X : Type) (R : Type)
    (proj : X → R) (preds : Idx → X → Prop)
    (hEach : ∀ (i : Idx), CaeAxioms.Core.FactorsThrough X R proj (preds i)) :
    CaeAxioms.Core.FactorsThrough X R proj (fun x => ∀ (i : Idx), preds i x) :=
  CaeAxioms.Core.multi_agent_same_repr_conjunction_still_factored Idx X R proj preds hEach

/-- [L2E/T 定理] 复合假设观测失配归因非唯一性 (h_d8b96f79dbbd)；传递依赖假设：无（纯逻辑或纯数学定理） -/
theorem thm_h_d8b96f79dbbd
    (U : Type) (A : Type) (Obs : Type)
    (B : CaeAxioms.Core.HolisticTestBundle U A Obs)
    (u : U) (a : A)
    (hMismatch : ¬ B.compatible (B.predict u a) B.observed) :
    ¬ (B.hypValid u ∧ B.auxValid a) :=
  CaeAxioms.Core.duhem_quine_conjunction_refutation_only U A Obs B u a hMismatch

/-- [L2E/T 定理] 全周期总计算成本比较条件 (h_f7aeace8c355)；传递依赖假设：无（纯逻辑或纯数学定理） -/
theorem thm_h_f7aeace8c355
    (V : Type) (O : CaeAxioms.Core.OrderedValueDomain V) (Task : Type)
    (qualNew : Task → Prop) (qualBase : Task → Prop)
    (offline : V) (discovery : V) (online : V) (baseTotal : V)
    (hAdv : CaeAxioms.Core.FullLifecycleAdvantage V O Task qualNew qualBase offline discovery online baseTotal) :
    (∃ (t0 : Task), qualNew t0) ∧
    (∀ (t : Task), qualBase t → qualNew t) ∧
    O.le online baseTotal ∧
    O.le (O.add offline discovery) baseTotal ∧
    O.le offline baseTotal ∧
    O.le discovery baseTotal :=
  CaeAxioms.Core.full_lifecycle_discovery_cost_comparison
    V O Task qualNew qualBase offline discovery online baseTotal hAdv

-- [X 禁用含混词] 热力学熵 (h_4118fc2e5099): 脱离准静态平衡路径时缺乏态函数存在唯一性证明；连续介质建模应直接声明可测状态变量的状态方程适定性与输运系数符号假设
-- [X 禁用含混词] 热力学第一性原理 (h_b0fe11013b6a): 无法自行闭合连续介质控制方程，不能替代显式本构与边界假设
-- [X 禁用含混词] 无黏熵条件 (h_ebacf45b7b5e): 属于零厚度无黏简化假设出现多解后的附加选解规定，不应表述为无条件物理定律
-- [X 禁用含混词] 定性跨尺度极限自动导出 (h_4b986e45007d): 在缺乏全局一致误差界证明的情况下，不得将跨尺度或低速极限表述为自动推导闭合；应登记为显式可选建模假设并声明待定项
end CaeAxioms.Generated
