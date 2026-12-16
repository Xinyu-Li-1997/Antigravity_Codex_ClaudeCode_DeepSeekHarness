-- Copyright 2026 Xinyu Li (Xinyu-Li-1997)
-- SPDX-License-Identifier: Apache-2.0
/-
  CaseWitnesses.lean
  基于 Lean 4.36.0 内置 Init 核心、CoreSignatures 与 GeneratedLexicon 的构造性反例与佯谬消解见证库。
  每条公开定理上方均标注精确所属层级 [L0|L1|L2H|L2E]，供词表与案例库引擎单向校验防越级引用。
  全部公开声明仅使用显式圆括号参数 (x : T)，零隐式或类型类参数、零自定义公理、零未使用前提。
-/

import CoreSignatures
import GeneratedLexicon

set_option autoImplicit false

namespace CaeAxioms.Witnesses

-- =====================================================================
-- L0：反例三级作用域、量词与七分条件角色见证（3 条）
-- =====================================================================

/-- [L0] 开放前提反例作用域见证：前提 P 在样本处为假绝不反驳条件蕴涵 P ⊢ Q（类型签名全多态零具体载体）。 -/
theorem open_premise_false_not_refutes_implication :
    ∃ (α : Type) (P Q : α → Prop) (m0 : α),
      ¬ P m0 ∧ CaeAxioms.Core.Entails α P Q :=
  ⟨Bool,
   fun b => b = true,
   fun b => b = true,
   false,
   ⟨by decide, fun _ h => h⟩⟩

/-- [L0] 中间引理反例作用域见证：某条中间引理 L 不被前提 P 蕴涵，并不否定目标蕴涵 P ⊢ Q（类型签名全多态零具体载体）。 -/
theorem intermediate_lemma_failure_not_refutes_target :
    ∃ (α : Type) (P L Q : α → Prop),
      ¬ CaeAxioms.Core.Entails α P L ∧ CaeAxioms.Core.Entails α P Q :=
  ⟨Bool,
   fun b => b = true,
   fun b => b = false,
   fun b => b = true,
   ⟨fun h => (by decide : true ≠ false) (h true rfl), fun _ h => h⟩⟩

/-- [L0] 七分条件角色佯谬消解见证：同一条件对目标一为单向必要、对目标二完全逻辑独立（类型签名全多态零具体载体）。 -/
theorem source_openness_necessary_for_audit_independent_of_truth :
    ∃ (α : Type) (C T1 T2 : α → Prop),
      CaeAxioms.Core.RoleNecessaryOnly α C T1 ∧
      CaeAxioms.Core.RoleIndependent α C T2 :=
  ⟨Bool × Bool,
   fun p => p.1 = true,
   fun p => p.1 = true ∧ p.2 = true,
   fun p => p.2 = true,
   ⟨⟨fun hCT => (by decide : false ≠ true) (hCT (true, false) rfl).2,
     fun _ h => h.1⟩,
    ⟨fun hCT => (by decide : false ≠ true) (hCT (true, false) rfl),
     ⟨fun hTC => (by decide : false ≠ true) (hTC (false, true) rfl),
      ⟨fun hVeto => hVeto (true, true) rfl rfl,
       fun hNegEst => (by decide : false ≠ true) (hNegEst (false, false) (by decide))⟩⟩⟩⟩⟩

-- =====================================================================
-- L1：计算数学、凸性、正性、子空间、分裂、收敛与近似算术见证（11 条）
-- =====================================================================

private def disconnectedBranchPhi (x : Int) : Int :=
  if x ≤ -1 then (x + 2) * (x + 2)
  else if 1 ≤ x then (x + -2) * (x + -2)
  else 5

/-- [L1] 不连通局部凸域佯谬消解见证：两段不连通分支各自二阶非负凸，跨分支中点却严格违反 Jensen 不等式。 -/
theorem disconnected_piecewise_convex_violates_jensen :
    ∃ (x1 x2 xm : Int),
      2 * disconnectedBranchPhi (-2) ≤ disconnectedBranchPhi (-3) + disconnectedBranchPhi (-1) ∧
      2 * disconnectedBranchPhi 2 ≤ disconnectedBranchPhi 1 + disconnectedBranchPhi 3 ∧
      xm + xm = x1 + x2 ∧
      disconnectedBranchPhi x1 + disconnectedBranchPhi x2 < 2 * disconnectedBranchPhi xm :=
  ⟨-2, 2, 0, ⟨by decide, ⟨by decide, ⟨by decide, by decide⟩⟩⟩⟩

private def lobattoScaledPoly (t : Int) : Int :=
  48 * t * t * t * t + (-171) * t * t + 112

/-- [L1] 有限求积节点正性与连续内点负值佯谬消解见证（分母 280 整式缩放：节点 196/112/196 全正，内点 -11 为负）。 -/
theorem lobatto_nodes_positive_interior_negative_witness :
    0 < lobattoScaledPoly (-2) ∧
    0 < lobattoScaledPoly 0 ∧
    0 < lobattoScaledPoly 2 ∧
    lobattoScaledPoly (-1) < 0 ∧
    lobattoScaledPoly 1 < 0 :=
  ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, by decide⟩⟩⟩⟩

/-- [L1] 界面单值通量抵消与缺少常数检验模态导致守恒破缺的佯谬消解见证。 -/
theorem missing_constant_mode_breaks_balance_despite_flux_cancel :
    ∃ (r1 r2 f : Int) (inTest : Int × Int → Prop),
      f + (-f) = 0 ∧
      (∀ (v : Int × Int), inTest v → v.1 * r1 + v.2 * r2 = 0) ∧
      ¬ inTest (1, 1) ∧
      1 * r1 + 1 * r2 ≠ 0 :=
  ⟨1, 1, 3, fun v => v.1 + v.2 = 0,
   ⟨by decide,
    ⟨fun v hv => by
       have h1 : v.1 * 1 = v.1 := Int.mul_one v.1
       have h2 : v.2 * 1 = v.2 := Int.mul_one v.2
       rw [h1, h2]
       exact hv,
     ⟨by decide, by decide⟩⟩⟩⟩

private def twoCellStepSpec : CaeAxioms.Core.PiecewiseJumpPairingSpec Bool Int CaeAxioms.Core.intAdditiveCancelGroup := {
  sub1 := fun b => b = true
  sub2 := fun b => b = false
  p1 := true
  p2 := false
  p1_in := rfl
  p2_in := rfl
  disjoint_subs := fun _ h1 h2 => (by decide : true ≠ false) (Eq.trans (Eq.symm h1) h2)
  cellIntegral := fun _ => 0
  leftTrace := fun b => if b then 1 else 4
  rightTrace := fun b => if b then 1 else 4
  cell1_ftc := by decide
  cell2_ftc := by decide
}

/-- [L1] 分片间断阶梯函数（左段值 1、右段值 4）漏计内界面跳变项 -3 导致两单元导数积分和 0 偏离外边界净差 3 的构造性见证。 -/
theorem piecewise_discontinuous_omits_interior_jump_error :
    CaeAxioms.Core.piecewiseOuterBdry Bool Int CaeAxioms.Core.intAdditiveCancelGroup twoCellStepSpec = 3 ∧
    CaeAxioms.Core.piecewiseInnerJump Bool Int CaeAxioms.Core.intAdditiveCancelGroup twoCellStepSpec = -3 ∧
    twoCellStepSpec.cellIntegral twoCellStepSpec.sub1 + twoCellStepSpec.cellIntegral twoCellStepSpec.sub2 =
      CaeAxioms.Core.piecewiseOuterBdry Bool Int CaeAxioms.Core.intAdditiveCancelGroup twoCellStepSpec +
      CaeAxioms.Core.piecewiseInnerJump Bool Int CaeAxioms.Core.intAdditiveCancelGroup twoCellStepSpec ∧
    twoCellStepSpec.cellIntegral twoCellStepSpec.sub1 + twoCellStepSpec.cellIntegral twoCellStepSpec.sub2 ≠
      CaeAxioms.Core.piecewiseOuterBdry Bool Int CaeAxioms.Core.intAdditiveCancelGroup twoCellStepSpec :=
  ⟨by decide, ⟨by decide, ⟨(CaeAxioms.Core.piecewise_telescoping_jump_identity Bool Int CaeAxioms.Core.intAdditiveCancelGroup twoCellStepSpec).2, by decide⟩⟩⟩

/-- [L1] 步后算子分裂（滤波）将原零点移出不动点集且令新不动点随步长漂移的构造性见证。 -/
theorem post_filter_shifts_fixed_point_with_step_size :
    ∃ (R F : Int → Int) (uStar dt1 u1 dt2 u2 : Int),
      R uStar = 0 ∧
      0 < dt1 ∧ 0 < dt2 ∧ dt1 ≠ dt2 ∧
      F (uStar + dt1 * R uStar) ≠ uStar ∧
      F (u1 + dt1 * R u1) = u1 ∧
      F (u2 + dt2 * R u2) = u2 ∧
      u1 ≠ uStar ∧ u2 ≠ uStar ∧ u1 ≠ u2 :=
  ⟨fun u => 4 + -u,
   fun w => w + -2,
   4, 1, 2, 2, 3,
   ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, by decide⟩⟩⟩⟩⟩⟩⟩⟩⟩⟩

private def dgCoupledStep (s : Int × Int) : Int × Int :=
  (s.1 + s.2, s.2)

private def dgHighModeFilter (alpha : Int) (s : Int × Int) : Int × Int :=
  (s.1, s.2 + -(alpha * s.2))

/-- [L1] 零阶方程无滤波修正而解轨迹经高阶模态耦合改变的表观佯谬消解见证。 -/
theorem dg_zeroth_moment_eq_unmodified_yet_trajectory_coupled :
    (∀ (alpha : Int) (s : Int × Int), (dgHighModeFilter alpha s).1 = s.1) ∧
    (dgHighModeFilter 1 (dgCoupledStep (dgHighModeFilter 1 (dgCoupledStep (0, 2))))).1 ≠
    (dgHighModeFilter 0 (dgCoupledStep (dgHighModeFilter 0 (dgCoupledStep (0, 2))))).1 :=
  ⟨fun _ _ => rfl, by decide⟩

private def saddleDivOp (u : Int × Int) : Int :=
  u.1 + u.2

private def saddleGradOp (p : Int) : Int × Int :=
  (p, p)

private def saddleApproxSchur (p : Int) : Int :=
  3 * p

private def saddleVelCorrect (uStar : Int × Int) (p : Int) : Int × Int :=
  (uStar.1 + -(saddleGradOp p).1, uStar.2 + -(saddleGradOp p).2)

/-- [L1] 二维离散鞍点投影算子分解与反例见证：对任意中间速度与压力均成立 div(u) = (div(u*) - L p) + (L p - div(grad p))，在 u* = (2, 1), p = 1 处近似压力残差为零而修正速度 (1, 0) 散度为 1 ≠ 0。 -/
theorem saddle_pressure_residual_zero_not_divergence_free :
    (∀ (uStar : Int × Int) (p : Int),
      saddleDivOp (saddleVelCorrect uStar p) =
        (saddleDivOp uStar + -(saddleApproxSchur p)) +
        (saddleApproxSchur p + -(saddleDivOp (saddleGradOp p)))) ∧
    saddleApproxSchur 1 + -(saddleDivOp (2, 1)) = 0 ∧
    saddleDivOp (saddleVelCorrect (2, 1) 1) = 1 ∧
    saddleDivOp (saddleVelCorrect (2, 1) 1) ≠ 0 :=
  ⟨fun uStar p => by
     unfold saddleDivOp saddleVelCorrect saddleGradOp saddleApproxSchur
     omega,
   ⟨by decide, ⟨by decide, by decide⟩⟩⟩

private def nonsmoothNewtonMap (x : Int) : Int :=
  if 0 ≤ x then -1 else 1

/-- [L1] 非光滑限制器斜率跳变导致牛顿更新陷入二周期极限环的构造性见证。 -/
theorem nonsmooth_limiter_newton_two_cycle_witness :
    nonsmoothNewtonMap 1 = -1 ∧
    nonsmoothNewtonMap (-1) = 1 ∧
    nonsmoothNewtonMap (nonsmoothNewtonMap 1) = 1 ∧
    nonsmoothNewtonMap 1 ≠ 1 :=
  ⟨by decide, ⟨by decide, ⟨by decide, by decide⟩⟩⟩

private def quadFormM (x y z : Int) : Int :=
  5 * (x * x) + 19 * (y * y) + 5 * (z * z) + (-12) * (x * y) + (-12) * (y * z)

private theorem int_sq_nonneg_w (a : Int) : (0 : Int) ≤ a * a :=
  match Int.le_total 0 a with
  | Or.inl h => Int.mul_nonneg h h
  | Or.inr h =>
    let hn : (0 : Int) ≤ -a := Int.neg_nonneg_of_nonpos h
    Eq.mp (congrArg (fun t => (0 : Int) ≤ t) (Int.neg_mul_neg a a)) (Int.mul_nonneg hn hn)

private theorem int_sq_pos_of_ne_zero (a : Int) (hne : a ≠ 0) : (0 : Int) < a * a :=
  match Int.le_total 0 a with
  | Or.inl h =>
    have hpos : (0 : Int) < a :=
      match Int.lt_or_eq_of_le h with
      | Or.inl hlt => hlt
      | Or.inr heq => False.elim (hne (Eq.symm heq))
    Int.mul_pos hpos hpos
  | Or.inr h =>
    have hneg : a < 0 :=
      match Int.lt_or_eq_of_le h with
      | Or.inl hlt => hlt
      | Or.inr heq => False.elim (hne heq)
    have hpos : (0 : Int) < -a := Int.neg_pos_of_neg hneg
    Eq.mp (congrArg (fun t => (0 : Int) < t) (Int.neg_mul_neg a a)) (Int.mul_pos hpos hpos)

private theorem expand_lin_sq (a b : Int) :
    (2 * a + -3 * b) * (2 * a + -3 * b) = 4 * (a * a) + (-12) * (a * b) + 9 * (b * b) := by
  have h1 : (2 * a) * (2 * a) = 4 * (a * a) := by
    calc (2 * a) * (2 * a) = 2 * (a * (2 * a)) := Int.mul_assoc 2 a (2 * a)
      _ = 2 * ((2 * a) * a) := congrArg (fun t => 2 * t) (Int.mul_comm a (2 * a))
      _ = 2 * (2 * (a * a)) := congrArg (fun t => 2 * t) (Int.mul_assoc 2 a a)
      _ = (2 * 2) * (a * a) := Eq.symm (Int.mul_assoc 2 2 (a * a))
      _ = 4 * (a * a) := rfl
  have h2 : (2 * a) * (-3 * b) = (-6) * (a * b) := by
    calc (2 * a) * (-3 * b) = 2 * (a * (-3 * b)) := Int.mul_assoc 2 a (-3 * b)
      _ = 2 * ((-3 * b) * a) := congrArg (fun t => 2 * t) (Int.mul_comm a (-3 * b))
      _ = 2 * (-3 * (b * a)) := congrArg (fun t => 2 * t) (Int.mul_assoc (-3) b a)
      _ = 2 * (-3 * (a * b)) := congrArg (fun t => 2 * (-3 * t)) (Int.mul_comm b a)
      _ = (2 * -3) * (a * b) := Eq.symm (Int.mul_assoc 2 (-3) (a * b))
      _ = (-6) * (a * b) := rfl
  have h3 : (-3 * b) * (2 * a) = (-6) * (a * b) := by
    rw [Int.mul_comm (-3 * b) (2 * a), h2]
  have h4 : (-3 * b) * (-3 * b) = 9 * (b * b) := by
    calc (-3 * b) * (-3 * b) = -3 * (b * (-3 * b)) := Int.mul_assoc (-3) b (-3 * b)
      _ = -3 * ((-3 * b) * b) := congrArg (fun t => -3 * t) (Int.mul_comm b (-3 * b))
      _ = -3 * (-3 * (b * b)) := congrArg (fun t => -3 * t) (Int.mul_assoc (-3) b b)
      _ = (-3 * -3) * (b * b) := Eq.symm (Int.mul_assoc (-3) (-3) (b * b))
      _ = 9 * (b * b) := rfl
  rw [Int.add_mul, Int.mul_add, Int.mul_add, h1, h2, h3, h4]
  omega

private theorem quadFormM_eq_sos (x y z : Int) :
    quadFormM x y z = (2 * x + -3 * y) * (2 * x + -3 * y) + (2 * z + -3 * y) * (2 * z + -3 * y) + (x * x + y * y + z * z) := by
  unfold quadFormM
  rw [expand_lin_sq x y, expand_lin_sq z y, Int.mul_comm z y]
  omega

/-- [L1] 对称正定一致质量矩阵行和集中后出现负对角元的构造性见证（M = [[5,-6,0],[-6,19,-6],[0,-6,5]]）。 -/
theorem lumped_row_sum_negative_diagonal_witness :
    (∀ (x y z : Int), (x ≠ 0 ∨ y ≠ 0 ∨ z ≠ 0) → 0 < quadFormM x y z) ∧
    (5 + (-6) + 0 : Int) < 0 ∧
    (0 + (-6) + 5 : Int) < 0 :=
  ⟨fun x y z hne => by
     have h1 : (0 : Int) ≤ (2 * x + -3 * y) * (2 * x + -3 * y) := int_sq_nonneg_w (2 * x + -3 * y)
     have h2 : (0 : Int) ≤ (2 * z + -3 * y) * (2 * z + -3 * y) := int_sq_nonneg_w (2 * z + -3 * y)
     have hx : (0 : Int) ≤ x * x := int_sq_nonneg_w x
     have hy : (0 : Int) ≤ y * y := int_sq_nonneg_w y
     have hz : (0 : Int) ≤ z * z := int_sq_nonneg_w z
     have hsumPos : (0 : Int) < x * x + y * y + z * z :=
       match hne with
       | Or.inl hxn =>
         let hxp := int_sq_pos_of_ne_zero x hxn
         by omega
       | Or.inr (Or.inl hyn) =>
         let hyp := int_sq_pos_of_ne_zero y hyn
         by omega
       | Or.inr (Or.inr hzn) =>
         let hzp := int_sq_pos_of_ne_zero z hzn
         by omega
     rw [quadFormM_eq_sos x y z]
     omega,
   ⟨by decide, by decide⟩⟩

/-- [L1] 快照张成子空间系数采样无法越出列空间且在正交补方向保持严格正下界的见证。 -/
theorem span_sampling_trapped_in_subspace_orthogonal_complement :
    ∀ (c1 c2 : Int),
      (9 : Int) ≤ (c1 + -0) * (c1 + -0) + (c2 + -0) * (c2 + -0) + (0 + -3) * (0 + -3) :=
  fun c1 c2 =>
    let h1 : (0 : Int) ≤ (c1 + -0) * (c1 + -0) := int_sq_nonneg_w (c1 + -0)
    let h2 : (0 : Int) ≤ (c2 + -0) * (c2 + -0) := int_sq_nonneg_w (c2 + -0)
    by omega

private def clampedAdd4 (a b : Int) : Int :=
  if 4 < a + b then 4
  else if a + b < -4 then -4
  else a + b

/-- [L1] 近似非结合加法破缺结合律与分组对称性的有限构造性见证。 -/
theorem nonassoc_rounding_breaks_reflection_symmetry :
    clampedAdd4 (clampedAdd4 3 3) (-3) ≠ clampedAdd4 3 (clampedAdd4 3 (-3)) ∧
    ((3 : Int) + 3) + (-3) = 3 + (3 + (-3)) :=
  ⟨by decide, by decide⟩

-- =====================================================================
-- L2H：多相声速弛豫极限次序与正测度代表体元尺度分离见证（2 条）
-- =====================================================================

private def twoParamStiffness (m n : Nat) : Nat :=
  if m ≤ n then 9 else 4

/-- [L2H] 双参函数于同一无穷端点换序取极限严格不等（固定弛豫率 m 令高频指标 n → ∞ 趋于冻结刚度 9；固定高频指标 n 令快弛豫指标 m → ∞ 趋于平衡刚度 4）。 -/
theorem relaxation_limit_order_sound_speed_inequality :
    (∀ (m : Nat), ∃ (N : Nat), ∀ (n : Nat), N ≤ n → twoParamStiffness m n = 9) ∧
    (∀ (n : Nat), ∃ (M : Nat), ∀ (m : Nat), M ≤ m → twoParamStiffness m n = 4) ∧
    (4 : Nat) < 9 :=
  ⟨fun m => ⟨m, fun n h => by dsimp [twoParamStiffness]; simp [h]⟩,
   ⟨fun n => ⟨n + 1, fun m h => by
      have hnot : ¬ (m ≤ n) := Nat.not_le_of_gt h
      dsimp [twoParamStiffness]
      simp [hnot]⟩,
    by decide⟩⟩

/-- [L2H] 正测度代表体元（REV）下界与体积趋零点态极限互斥的构造性见证。 -/
theorem rev_positive_measure_blocks_pointwise_zero_volume_limit
    (vRev : Nat) (vol : Nat → Nat)
    (hAbove : ∀ (k : Nat), vRev ≤ vol k) :
    ¬ (∃ (K : Nat), ∀ (k : Nat), K ≤ k → vol k < vRev) :=
  fun ⟨K, hShrink⟩ =>
    Nat.not_lt_of_ge (hAbove K) (hShrink K (Nat.le_refl K))

-- =====================================================================
-- L2E：单标量纤维坍缩、多因子混杂归因与弱基线虚增见证（3 条）
-- =====================================================================

private def additiveObsChannel : CaeAxioms.Core.ManyToOneChannel (Int × Int) Int := {
  proj := fun p => p.1 + p.2
  target := fun p => p.1 = 0
  xPos := (0, 1)
  xNeg := (1, 0)
  same_image := by decide
  pos_holds := by decide
  neg_fails := by decide
}

/-- [L2E] 单标量加总观测折叠双组分纤维导致任何像空间判定规则不可区分的最小见证（(0, 1) 与 (1, 0) 总和同为 1）。 -/
theorem scalar_sum_obs_collapses_component_fiber
    (pred : Int × Int → Prop)
    (hFac : CaeAxioms.Core.FactorsThrough (Int × Int) Int additiveObsChannel.proj pred) :
    ¬ (∀ (x : Int × Int), pred x ↔ additiveObsChannel.target x) :=
  CaeAxioms.Core.many_to_one_indistinguishable (Int × Int) Int additiveObsChannel pred hFac

/-- [L2E] 双辅助因子同时变动引起观测失配时，无法仅凭总失配唯一归因于单个因子的见证。 -/
theorem confounded_two_factor_change_blocks_unique_attribution :
    ∃ (predict : Bool → Bool → Bool) (obs : Bool),
      predict true true = obs ∧
      predict false true ≠ obs ∧
      predict true false ≠ obs ∧
      predict false true = predict true false :=
  ⟨fun f1 f2 => and f1 f2, true, ⟨rfl, ⟨by decide, ⟨by decide, rfl⟩⟩⟩⟩

/-- [L2E] 弱基线虚增表观优势而强基线在有限查询规模 N 下未达全周期摊销回本阈值的见证。 -/
theorem weak_baseline_inflates_apparent_speedup_and_breakeven :
    ∃ (off cOn cStrong cWeak nSmall nLarge : Int),
      0 < off ∧ 0 < cOn ∧ cOn < cStrong ∧ cStrong < cWeak ∧
      0 < nSmall ∧ nSmall < nLarge ∧
      off + nSmall * cOn ≤ nSmall * cWeak ∧
      nSmall * cStrong < off + nSmall * cOn ∧
      off + nLarge * cOn ≤ nLarge * cStrong :=
  ⟨100, 1, 2, 12, 10, 100,
   ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, by decide⟩⟩⟩⟩⟩⟩⟩⟩⟩

end CaeAxioms.Witnesses
