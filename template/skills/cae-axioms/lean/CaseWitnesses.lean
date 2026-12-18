-- Copyright 2026 Xinyu Li (Xinyu-Li-1997)
-- SPDX-License-Identifier: Apache-2.0
/-
  CaseWitnesses.lean
  基于 Lean 4.36.0 内置 Init 核心、CoreSignatures 与 GeneratedLexicon 的构造性反例与佯谬消解见证库。
  每条公开定理均归属三维单向无环公理图中的对应学科扇区，供词表与案例库引擎按单向依赖与爆炸原理核验。
  全部公开声明仅使用显式圆括号参数 (x : T)，零隐式或类型类参数、零自定义公理、零未使用前提。
-/

import CoreSignatures
import GeneratedLexicon

set_option autoImplicit false

namespace CaeAxioms.Witnesses

-- =====================================================================
-- 纯逻辑根扇区：反例三级作用域、量词与七分条件角色见证
-- =====================================================================

/-- 开放前提反例作用域见证：前提 P 在样本处为假绝不反驳条件蕴涵 P ⊢ Q（类型签名全多态零具体载体）。 -/
theorem open_premise_false_not_refutes_implication :
    ∃ (α : Type) (P Q : α → Prop) (m0 : α),
      ¬ P m0 ∧ CaeAxioms.Core.Entails α P Q :=
  ⟨Bool,
   fun b => b = true,
   fun b => b = true,
   false,
   ⟨by decide, fun _ h => h⟩⟩

/-- 中间引理反例作用域见证：某条中间引理 L 不被前提 P 蕴涵，并不否定目标蕴涵 P ⊢ Q（类型签名全多态零具体载体）。 -/
theorem intermediate_lemma_failure_not_refutes_target :
    ∃ (α : Type) (P L Q : α → Prop),
      ¬ CaeAxioms.Core.Entails α P L ∧ CaeAxioms.Core.Entails α P Q :=
  ⟨Bool,
   fun b => b = true,
   fun b => b = false,
   fun b => b = true,
   ⟨fun h => (by decide : true ≠ false) (h true rfl), fun _ h => h⟩⟩

/-- 七分条件角色佯谬消解见证：同一条件对目标一为单向必要、对目标二完全逻辑独立（类型签名全多态零具体载体）。 -/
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
-- 纯数学、参数流形、微分几何、泛函空间与有限计算机器见证
-- =====================================================================

private def disconnectedBranchPhi (x : Int) : Int :=
  if x ≤ -1 then (x + 2) * (x + 2)
  else if 1 ≤ x then (x + -2) * (x + -2)
  else 5

/-- 不连通局部凸域佯谬消解见证：两段不连通分支各自二阶非负凸，跨分支中点却严格违反 Jensen 不等式。 -/
theorem disconnected_piecewise_convex_violates_jensen :
    ∃ (x1 x2 xm : Int),
      2 * disconnectedBranchPhi (-2) ≤ disconnectedBranchPhi (-3) + disconnectedBranchPhi (-1) ∧
      2 * disconnectedBranchPhi 2 ≤ disconnectedBranchPhi 1 + disconnectedBranchPhi 3 ∧
      xm + xm = x1 + x2 ∧
      disconnectedBranchPhi x1 + disconnectedBranchPhi x2 < 2 * disconnectedBranchPhi xm :=
  ⟨-2, 2, 0, ⟨by decide, ⟨by decide, ⟨by decide, by decide⟩⟩⟩⟩

private def lobattoScaledPoly (t : Int) : Int :=
  48 * t * t * t * t + (-171) * t * t + 112

/-- 给定四次整式在三个求积节点处分别取 196、112 和 196，在两个非采样内点均取 -11。 -/
theorem lobatto_nodes_positive_interior_negative_witness :
    0 < lobattoScaledPoly (-2) ∧
    0 < lobattoScaledPoly 0 ∧
    0 < lobattoScaledPoly 2 ∧
    lobattoScaledPoly (-1) < 0 ∧
    lobattoScaledPoly 1 < 0 :=
  ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, by decide⟩⟩⟩⟩

/-- 界面单值通量抵消与缺少常数检验模态导致守恒破缺的佯谬消解见证。 -/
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

/-- 分片间断阶梯函数（左段值 1、右段值 4）漏计内界面跳变项 -3 导致两单元导数积分和 0 偏离外边界净差 3 的构造性见证。 -/
theorem piecewise_discontinuous_omits_interior_jump_error :
    CaeAxioms.Core.piecewiseOuterBdry Bool Int CaeAxioms.Core.intAdditiveCancelGroup twoCellStepSpec = 3 ∧
    CaeAxioms.Core.piecewiseInnerJump Bool Int CaeAxioms.Core.intAdditiveCancelGroup twoCellStepSpec = -3 ∧
    twoCellStepSpec.cellIntegral twoCellStepSpec.sub1 + twoCellStepSpec.cellIntegral twoCellStepSpec.sub2 =
      CaeAxioms.Core.piecewiseOuterBdry Bool Int CaeAxioms.Core.intAdditiveCancelGroup twoCellStepSpec +
      CaeAxioms.Core.piecewiseInnerJump Bool Int CaeAxioms.Core.intAdditiveCancelGroup twoCellStepSpec ∧
    twoCellStepSpec.cellIntegral twoCellStepSpec.sub1 + twoCellStepSpec.cellIntegral twoCellStepSpec.sub2 ≠
      CaeAxioms.Core.piecewiseOuterBdry Bool Int CaeAxioms.Core.intAdditiveCancelGroup twoCellStepSpec :=
  ⟨by decide, ⟨by decide, ⟨(CaeAxioms.Core.piecewise_telescoping_jump_identity Bool Int CaeAxioms.Core.intAdditiveCancelGroup twoCellStepSpec).2, by decide⟩⟩⟩

/-- 步后算子分裂（滤波）将原零点移出不动点集且令新不动点随步长漂移的构造性见证。 -/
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

/-- 零阶方程无滤波修正而解轨迹经高阶模态耦合改变的表观佯谬消解见证。 -/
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

/-- 二维离散鞍点投影算子分解与反例见证：对任意中间速度与压力均成立 div(u) = (div(u*) - L p) + (L p - div(grad p))，在 u* = (2, 1), p = 1 处近似压力残差为零而修正速度 (1, 0) 散度为 1 ≠ 0。 -/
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

/-- 分段迭代映射在 1 与 -1 之间形成二周期，应用于具体限制器时须另证更新式。 -/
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

/-- 对称正定一致质量矩阵行和集中后出现负对角元的构造性见证（M = [[5,-6,0],[-6,19,-6],[0,-6,5]]）。 -/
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

/-- 快照张成子空间系数采样无法越出列空间且在正交补方向保持严格正下界的见证。 -/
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

/-- 近似非结合加法破缺结合律与分组对称性的有限构造性见证。 -/
theorem nonassoc_rounding_breaks_reflection_symmetry :
    clampedAdd4 (clampedAdd4 3 3) (-3) ≠ clampedAdd4 3 (clampedAdd4 3 (-3)) ∧
    ((3 : Int) + 3) + (-3) = 3 + (3 + (-3)) :=
  ⟨by decide, by decide⟩

-- =====================================================================
-- 物理建模、理性力学、时空度规与混沌跨尺度见证
-- =====================================================================

private def twoParamStiffness (m n : Nat) : Nat :=
  if m ≤ n then 9 else 4

/-- 双参数函数的两种累次极限分别为 9 和 4。物理声速与该构造的对应关系须由模型另证。 -/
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

/-- 正测度代表体元（REV）下界与体积趋零点态极限互斥的构造性见证。 -/
theorem rev_positive_measure_blocks_pointwise_zero_volume_limit
    (vRev : Nat) (vol : Nat → Nat)
    (hAbove : ∀ (k : Nat), vRev ≤ vol k) :
    ¬ (∃ (K : Nat), ∀ (k : Nat), K ≤ k → vol k < vRev) :=
  fun ⟨K, hShrink⟩ =>
    Nat.not_lt_of_ge (hAbove K) (hShrink K (Nat.le_refl K))

-- =====================================================================
-- 晚绑定求积载体、C0 错开参考空间、受控消融与全成本见证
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

/-- 单标量加总观测折叠双组分纤维导致任何像空间判定规则不可区分的最小见证（(0, 1) 与 (1, 0) 总和同为 1）。 -/
theorem scalar_sum_obs_collapses_component_fiber
    (pred : Int × Int → Prop)
    (hFac : CaeAxioms.Core.FactorsThrough (Int × Int) Int additiveObsChannel.proj pred) :
    ¬ (∀ (x : Int × Int), pred x ↔ additiveObsChannel.target x) :=
  CaeAxioms.Core.many_to_one_indistinguishable (Int × Int) Int additiveObsChannel pred hFac

/-- 双辅助因子同时变动引起观测失配时，无法仅凭总失配唯一归因于单个因子的见证。 -/
theorem confounded_two_factor_change_blocks_unique_attribution :
    ∃ (predict : Bool → Bool → Bool) (obs : Bool),
      predict true true = obs ∧
      predict false true ≠ obs ∧
      predict true false ≠ obs ∧
      predict false true = predict true false :=
  ⟨fun f1 f2 => and f1 f2, true, ⟨rfl, ⟨by decide, ⟨by decide, rfl⟩⟩⟩⟩

/-- 固定平面子空间内相对指定对照点 (1,0,0) 的误差改进（9 < 10）与同一子空间全体候选的最佳逼近下界（≥ 9）并存的双向完整见证。 -/
theorem subspace_baseline_improvement_below_fixed_ref_not_below_best_bound :
    ((0 + -0) * (0 + -0) + (0 + -0) * (0 + -0) + (0 + -3) * (0 + -3) : Int) <
      (1 + -0) * (1 + -0) + (0 + -0) * (0 + -0) + (0 + -3) * (0 + -3) ∧
    (∀ (c1 c2 : Int),
      (9 : Int) ≤ (c1 + -0) * (c1 + -0) + (c2 + -0) * (c2 + -0) + (0 + -3) * (0 + -3)) :=
  ⟨by decide, span_sampling_trapped_in_subspace_orthogonal_complement⟩

/-- 弱基线虚增表观优势而强基线在有限查询规模 N 下未达全周期摊销回本阈值的见证。 -/
theorem weak_baseline_inflates_apparent_speedup_and_breakeven :
    ∃ (off cOn cStrong cWeak nSmall nLarge : Int),
      0 < off ∧ 0 < cOn ∧ cOn < cStrong ∧ cStrong < cWeak ∧
      0 < nSmall ∧ nSmall < nLarge ∧
      off + nSmall * cOn ≤ nSmall * cWeak ∧
      nSmall * cStrong < off + nSmall * cOn ∧
      off + nLarge * cOn ≤ nLarge * cStrong :=
  ⟨100, 1, 2, 12, 10, 100,
   ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, by decide⟩⟩⟩⟩⟩⟩⟩⟩⟩

-- =====================================================================
-- 第一性原理跨学科构造性见证：闵可夫斯基零锥非赋距、广义 NLP 驻点陷阱、
-- 混沌正指数跨尺度越界与 C0 错开空间暴露分片界面跳变
-- =====================================================================

/-- 微分几何与相对论见证：二维整数闵可夫斯基度规在非零类光位移 (1,1) 上区间平方为零，证伪将其直接视为赋距空间正定同一律。 -/
theorem minkowski_null_cone_nonzero_displacement_zero_interval_witness :
    ∃ (dt dx : Int),
      (dt ≠ 0 ∨ dx ≠ 0) ∧
      dx * dx + -(dt * dt) = 0 :=
  ⟨1, 1, ⟨Or.inl (by decide), by decide⟩⟩

/-- 参数流形与广义非线性规划见证：非凸四次多项式存在两处一阶导数为零的驻点（局部次优驻点 0 与全局极小点 ±2），局部驻点残差归零不可辨识全局最优值，而下界证书 -16 给出可行最优性间隙上界。 -/
theorem nlp_local_stationary_trap_vs_lower_bound_cert_witness :
    ∃ (f : Int → Int) (df : Int → Int) (xTrap xGlobal lCert : Int),
      df xTrap = 0 ∧ df xGlobal = 0 ∧
      f xGlobal < f xTrap ∧
      (∀ (x : Int), lCert ≤ f x) ∧
      lCert ≤ f xGlobal ∧ f xGlobal ≤ f xTrap :=
  ⟨fun x => (x * x + -4) * (x * x + -4) + -16,
   fun x => 4 * x * (x * x + -4),
   0,
   2,
   -16,
   ⟨by decide, ⟨by decide, ⟨by decide, ⟨fun x => by
      have hsq : (0 : Int) ≤ (x * x + -4) * (x * x + -4) := int_sq_nonneg_w (x * x + -4)
      dsimp
      omega,
    ⟨by decide, by decide⟩⟩⟩⟩⟩⟩

/-- 混沌跨尺度见证：离散倍增混沌映射（μ = 2）将微尺度初扰 1 经 10 步放大至 1024 越过宏观阈值 1000，证伪无条件宏微观生硬解耦。 -/
theorem chaotic_doubling_micro_perturbation_crosses_macro_witness :
    ∃ (e0 e10 macroThr : Int),
      0 < e0 ∧ e0 < macroThr ∧
      e10 = e0 * 1024 ∧ macroThr < e10 :=
  ⟨1, 1024, 1000, ⟨by decide, ⟨by decide, ⟨by decide, by decide⟩⟩⟩⟩

/-- C0 连续错开参考空间与光滑制造解职责边界见证：间断分片解在界面左右迹为 (3, 1)（跳变 2≠0），单值 C0 参考解取 2 时跨空间偏差 (-1, +1) 显式暴露跳变；而同空间自比差恒为 (0, 0)。 -/
theorem c0_staggered_reference_exposes_broken_interface_jump_witness :
    ∃ (uPlus uMinus uRef : Int),
      uPlus + -uMinus ≠ 0 ∧
      uPlus + -uPlus = 0 ∧ uMinus + -uMinus = 0 ∧
      (uPlus + -uRef ≠ 0 ∨ uMinus + -uRef ≠ 0) :=
  ⟨3, 1, 2, ⟨by decide, ⟨by decide, ⟨by decide, Or.inl (by decide)⟩⟩⟩⟩

-- =====================================================================
-- 十三扇区新增构造性见证：黎曼正定 vs 洛伦兹类光零锥、布朗非零二次变差伊藤漂移与预层界面上边缘跃度
-- =====================================================================

/-- 黎曼正定度规与洛伦兹不定号度规对称分岔见证：同一非零二维向量 (1, 1) 在欧氏黎曼度规下平方长度 2 > 0，在闵可夫斯基洛伦兹度规下区间平方为 0。 -/
theorem riemannian_pos_def_vs_lorentzian_null_cone_witness :
    ∃ (v0 v1 : Int),
      (v0 ≠ 0 ∨ v1 ≠ 0) ∧
      (0 : Int) < v0 * v0 + v1 * v1 ∧
      v1 * v1 + -(v0 * v0) = 0 :=
  ⟨1, 1, ⟨Or.inl (by decide), ⟨by decide, by decide⟩⟩⟩

/-- 伊藤二阶二次变差修正与乘性噪声 Itô–Stratonovich 漂移分歧双见证：取 x0 = 3 与对称布朗步长 ΔW ∈ {+1, -1}，同时证得（1）非线性函数 f(x)=x² 的伊藤二阶二次变差增量和 ((3+1)²+(3-1)²) - 2·3² = 2 ≠ 0；（2）乘性噪声 σ(x)=x（σ'(x)=1 ≠ 0）下，左端点伊藤积分和（2 倍整标度）2·x0·(1 + (-1)) = 0 严格保鞅零漂移，而中点 Stratonovich 积分和 (2·x0 + x0·1)·1 + (2·x0 + x0·(-1))·(-1) = 6 = x0·(1²+(-1)²) ≠ 0，显式产生非零转换漂移差。 -/
theorem ito_vs_stratonovich_quadratic_variation_drift_witness :
    ∃ (x0 dwPos dwNeg : Int),
      dwPos + dwNeg = 0 ∧
      (0 : Int) < dwPos * dwPos + dwNeg * dwNeg ∧
      ((x0 + dwPos) * (x0 + dwPos) + (x0 + dwNeg) * (x0 + dwNeg)) + -(2 * (x0 * x0)) =
        dwPos * dwPos + dwNeg * dwNeg ∧
      ((x0 + dwPos) * (x0 + dwPos) + (x0 + dwNeg) * (x0 + dwNeg)) + -(2 * (x0 * x0)) ≠ 0 ∧
      2 * x0 * dwPos + 2 * x0 * dwNeg = 0 ∧
      (2 * x0 + x0 * dwPos) * dwPos + (2 * x0 + x0 * dwNeg) * dwNeg =
        x0 * (dwPos * dwPos + dwNeg * dwNeg) ∧
      (2 * x0 + x0 * dwPos) * dwPos + (2 * x0 + x0 * dwNeg) * dwNeg ≠
        2 * x0 * dwPos + 2 * x0 * dwNeg :=
  ⟨3, 1, -1, ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, by decide⟩⟩⟩⟩⟩⟩⟩

/-- 预层重叠上边缘跳变阻断全局单值 C0 截面见证：界面双侧局部截面值 (4, 7) 差值非零时，不存在同时等于两侧局部值的单值全局截面 g。 -/
theorem presheaf_coboundary_jump_blocks_global_c0_section_witness :
    ∃ (s1 s2 : Int),
      s1 + -s2 ≠ 0 ∧
      ¬ (∃ (g : Int), g = s1 ∧ g = s2) :=
  ⟨4, 7,
   ⟨by decide,
    fun ⟨_, h1, h2⟩ => (by decide : (4 : Int) ≠ 7) (Eq.trans (Eq.symm h1) h2)⟩⟩

-- =====================================================================
-- 跨学科普适机制新增构造性见证（M2-01 至 M2-25 与缺前提跳步反例）
-- =====================================================================

/-- 纯逻辑根单向必要条件反例必存与选支充要补齐见证（零算术载体纯 Prop × Prop 非退化模型）。 -/
theorem necessary_only_branch_countermodel_witness :
    ∃ (M : Type) (C T G : M → Prop),
      CaeAxioms.Core.RoleNecessaryOnly M C T ∧
      (∃ (m : M), ¬ C m) ∧
      ¬ CaeAxioms.Core.Entails M G T ∧
      (∃ (m : M), C m ∧ ¬ T m) ∧
      CaeAxioms.Core.RoleEquiv M (CaeAxioms.Core.WithProp M C G) T :=
  let M := Prop × Prop
  let C : M → Prop := fun p => p.1
  let G : M → Prop := fun p => p.2
  let T : M → Prop := fun p => p.1 ∧ p.2
  have hNec : CaeAxioms.Core.RoleNecessaryOnly M C T :=
    ⟨fun hCT => (hCT (True, False) True.intro).2, fun _ ht => ht.1⟩
  have hMain := CaeAxioms.Core.necessary_only_countermodel_and_branch_equiv_completion M C T G hNec
  ⟨M, C, T, G, hNec,
   ⟨(False, True), fun hc => hc⟩,
   fun hGT => (hGT (False, True) True.intro).1,
   hMain.1,
   hMain.2 (fun _ ht => ht.2) (fun _ hcg => hcg)⟩

private def bilinearQuadObj (x y : Int) : Int :=
  (x + -y) * (x + -y) + (y + -2) * (y + -2) + 1

/-- 乘积域双线性耦合二次型单轮截面冻结严格次优与斜率变号见证。 -/
theorem product_slice_freeze_bilinear_suboptimal_witness :
    (∀ (x : Int), bilinearQuadObj 0 0 ≤ bilinearQuadObj x 0) ∧
    bilinearQuadObj 2 2 < bilinearQuadObj 0 0 ∧
    (0 : Int) < bilinearQuadObj 1 0 + -(bilinearQuadObj 0 0) ∧
    bilinearQuadObj 1 2 + -(bilinearQuadObj 0 2) < 0 :=
  ⟨fun x => by
     unfold bilinearQuadObj
     have hx : (0 : Int) ≤ x * x := int_sq_nonneg_w x
     have hsub : x + -0 = x := by omega
     rw [hsub]
     omega,
   ⟨by decide, ⟨by decide, by decide⟩⟩⟩

/-- 常值近似泛函在有限值偏差内对非零两点增量斜率完全失控见证。 -/
theorem uniform_value_approx_constant_slope_loss_witness :
    ∃ (fTrue fApprox : Int → Int) (eps x1 x2 : Int),
      (-eps ≤ fApprox x1 + -(fTrue x1) ∧ fApprox x1 + -(fTrue x1) ≤ eps) ∧
      (-eps ≤ fApprox x2 + -(fTrue x2) ∧ fApprox x2 + -(fTrue x2) ≤ eps) ∧
      fTrue x2 + -(fTrue x1) ≠ 0 ∧
      fApprox x2 + -(fApprox x1) = 0 ∧
      fApprox x2 + -(fApprox x1) ≠ fTrue x2 + -(fTrue x1) :=
  ⟨fun x => x, fun _ => 0, 1, -1, 1,
   ⟨⟨by decide, by decide⟩, ⟨⟨by decide, by decide⟩, ⟨by decide, ⟨by decide, by decide⟩⟩⟩⟩⟩

/-- 等变算子双根方程对称破缺反例见证：u²-1=0 关于 g(u)=-u 等变且有解 ±1，但对称不动点子空间 {u | -u = u} 无解。 -/
theorem equivariant_symmetry_breaking_double_root_witness :
    (∀ (u : Int), u * u + -1 = 0 → (-u) * (-u) + -1 = 0) ∧
    (1 : Int) * 1 + -1 = 0 ∧
    (-1 : Int) * (-1) + -1 = 0 ∧
    (-1 : Int) ≠ 1 ∧
    (∀ (u : Int), -u = u → u * u + -1 ≠ 0) :=
  ⟨fun u hu => by rw [Int.neg_mul_neg]; exact hu,
   ⟨by decide, ⟨by decide, ⟨by decide, fun u hsym => by
      have hu0 : u = 0 := by omega
      rw [hu0]
      decide⟩⟩⟩⟩

/-- 守恒总能量正耗散与分项逆号恢复并存，及误将单分项差充当不可逆损失的构造性见证。 -/
theorem conserved_energy_subterm_recovery_vs_loss_witness :
    ∃ (e1In e2In e1Out e2Out diss : Int),
      0 < diss ∧
      (e1In + e2In) + -(e1Out + e2Out) = diss ∧
      e1Out + e2Out ≤ e1In + e2In ∧
      e1In < e1Out ∧
      e1In + -e1Out ≠ diss :=
  ⟨2, 10, 5, 4, 3,
   ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, by decide⟩⟩⟩⟩⟩

/-- 同族两闭合算子共享非零未测系统偏差时模型互差恒零而真值误差恒非零见证。 -/
theorem shared_bias_inter_model_zero_diff_witness :
    ∃ (m1 m2 truth : Int → Int) (bias : Int),
      bias ≠ 0 ∧
      (∀ (x : Int), m1 x + -(m2 x) = 0) ∧
      (∀ (x : Int), m1 x + -(truth x) = bias) ∧
      (∀ (x : Int), m1 x ≠ truth x) :=
  ⟨fun x => x + 5, fun x => x + 5, fun x => x, 5,
   ⟨by decide, ⟨fun x => by dsimp; omega, ⟨fun x => by dsimp; omega, fun x h => by dsimp at h; omega⟩⟩⟩⟩

/-- 乘积参数域沿单一固定截面完全一致而正交维响应严格分岔的不可辨识见证。 -/
theorem product_slice_extrapolation_orthogonal_unidentifiable_witness :
    ∃ (f1 f2 : Int × Int → Int),
      (∀ (x : Int), f1 (x, 0) = f2 (x, 0)) ∧
      f1 (0, 5) ≠ f2 (0, 5) :=
  ⟨fun p => p.1, fun p => p.1 + p.2, ⟨fun x => by dsimp; omega, by decide⟩⟩

/-- 加性参考零点平移保持差值不变而严格破缺绝对值比值交叉积的见证。 -/
theorem additive_gauge_shift_breaks_ratio_witness :
    (4 + 10 : Int) + -(2 + 10) = 4 + -2 ∧
    (4 + 10 : Int) * 2 ≠ 4 * (2 + 10) :=
  CaeAxioms.Core.additive_gauge_shift_preserves_diff_breaks_ratio
    Int CaeAxioms.Core.intIntegralDomain 2 4 10 (by decide) (by decide)

/-- 反对称零均值核空间扰动使常数检验模态全局积分归零与局部点态非零并存的见证。 -/
theorem antisymmetric_kernel_mode_zero_integral_nonzero_local_witness :
    ∃ (r1 r2 : Int),
      1 * r1 + 1 * r2 = 0 ∧ r1 ≠ 0 ∧ r2 ≠ 0 :=
  ⟨3, -3, ⟨by decide, ⟨by decide, by decide⟩⟩⟩

/-- 低维单状态自由度受超定无量纲相似群约束无法同时归零的见证。 -/
theorem overdetermined_similarity_groups_low_dof_witness :
    ∀ (s : Int), ¬ (s + -1 = 0 ∧ s + -4 = 0) :=
  fun s h => by omega

/-- 退化稳态切片极小元一致不蕴涵瞬态演化最优解或轨迹等价的构造性见证。 -/
theorem degenerate_steady_slice_argmin_false_dynamic_equiv_witness :
    ∃ (j1 j2 : Int → Int → Int),
      (∀ (x : Int), j1 1 0 ≤ j1 x 0 ∧ j2 1 0 ≤ j2 x 0) ∧
      j1 (-1) 4 < j1 1 4 ∧
      j2 3 4 < j2 1 4 ∧
      j1 3 4 ≠ j2 3 4 :=
  ⟨fun x t => (x + -1) * (x + -1) + t * x,
   fun x t => (x + -1) * (x + -1) + -(t * x),
   ⟨fun x => by
      have hsq : (0 : Int) ≤ (x + -1) * (x + -1) := int_sq_nonneg_w (x + -1)
      have hz : (0 : Int) * x = 0 := Int.zero_mul x
      constructor <;> (dsimp; rw [hz]; omega),
    ⟨by decide, ⟨by decide, by decide⟩⟩⟩⟩

/-- 不相交非空状态子域跨区套用受限单值本构律必然失配的构造性见证。 -/
theorem disjoint_eos_subdomain_cross_regime_mismatch_witness :
    ∃ (inA inB : Int → Prop) (fA fB : Int → Int),
      (∃ (x : Int), inA x) ∧
      (∃ (x : Int), inB x) ∧
      (∀ (x : Int), ¬ (inA x ∧ inB x)) ∧
      (∀ (x : Int), inB x → fA x ≠ fB x) :=
  ⟨fun x => x ≤ 0, fun x => 1 ≤ x, fun x => x + 1, fun x => 3 * x + 5,
   ⟨⟨0, by decide⟩, ⟨⟨1, by decide⟩, ⟨fun x h => by dsimp at h; omega, fun x hx hEq => by dsimp at hx hEq; omega⟩⟩⟩⟩

/-- 全指标集中仅汇报真子集偏差达标而掩盖耦合越界分量的构造性见证。 -/
theorem proper_subset_residual_hides_violation_witness :
    ∃ (r1 r2 tol : Int),
      0 ≤ r1 ∧ 0 ≤ r2 ∧ r1 ≤ tol ∧ tol < r2 ∧ tol < r1 + r2 :=
  ⟨1, 10, 2, ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, by decide⟩⟩⟩⟩⟩

/-- 双域共轭单侧边界端点值一致无法闭合内部传输与蓄热参数的见证。 -/
theorem conjugate_one_sided_boundary_nonclosure_witness :
    ∃ (k1 c1 k2 c2 : Int),
      k1 * 2 + -c1 = 0 ∧ k2 * 2 + -c2 = 0 ∧ k1 ≠ k2 ∧ c1 ≠ c2 :=
  ⟨1, 2, 4, 8, ⟨by decide, ⟨by decide, ⟨by decide, by decide⟩⟩⟩⟩

/-- 双支隐式代数约束 (y-x)(y+x-4)=0 固定上支 y=4-x 求解遗漏可行域内下支更优解 (0,0) 的构造性见证。 -/
theorem implicit_multivalued_two_branch_missed_optimum_witness :
    (∀ (x : Int), 0 ≤ x → x ≤ 2 →
      ((4 + -x) + -x) * ((4 + -x) + x + -4) = 0 ∧ 2 ≤ 4 + -x) ∧
    ((0 : Int) ≤ 0 ∧ (0 : Int) ≤ 2) ∧
    (0 + -0 : Int) * (0 + 0 + -4) = 0 ∧
    (0 : Int) < 2 :=
  ⟨fun x _ hx2 =>
     ⟨by have hzero : (4 + -x) + x + -4 = 0 := by omega
         rw [hzero, Int.mul_zero],
      by omega⟩,
   ⟨⟨by decide, by decide⟩, ⟨by decide, by decide⟩⟩⟩

private def cubicTrapObj (x : Int) : Int :=
  x * x * x + -(3 * x)

/-- 非凸受限问题在统一可行域 [-3, 0] 上仅取域外无约束局部极小驻点 x=1 截断至边界 x=0 时，遗漏可行域内严格更优极小点 x=-3 的构造性见证。 -/
theorem projected_stationary_truncation_suboptimal_witness :
    (0 : Int) < 1 ∧
    (∀ (x : Int), (0 : Int) ≤ x → cubicTrapObj 1 ≤ cubicTrapObj x) ∧
    ((-3 : Int) ≤ 0 ∧ (0 : Int) ≤ 0) ∧
    ((-3 : Int) ≤ -3 ∧ (-3 : Int) ≤ 0) ∧
    cubicTrapObj (-3) < cubicTrapObj 1 ∧
    cubicTrapObj 1 < cubicTrapObj 0 :=
  ⟨by decide,
   ⟨fun x hx => by
      have hsq1 : (x + -1) * (x + -1) = x * x + -(x + x) + 1 := by
        rw [Int.add_mul, Int.mul_add, Int.mul_add]
        have h1 : x * (-1 : Int) = -x := by omega
        have h2 : (-1 : Int) * x = -x := by omega
        have h3 : (-1 : Int) * (-1 : Int) = 1 := by decide
        rw [h1, h2, h3]
        omega
      have hcub : (x * x + -(x + x) + 1) * (x + 2) = x * x * x + -(3 * x) + 2 := by
        rw [Int.add_mul, Int.add_mul, Int.mul_add, Int.mul_add, Int.mul_add]
        have h1 : (-(x + x)) * x = -(x * x + x * x) := by
          rw [Int.neg_mul, Int.add_mul]
        have h2 : (-(x + x)) * 2 = -(4 * x) := by
          rw [Int.neg_mul, Int.add_mul]
          omega
        have h3 : x * x * 2 = x * x + x * x := by omega
        have h4 : (1 : Int) * x = x := Int.one_mul x
        have h5 : (1 : Int) * 2 = 2 := by decide
        rw [h1, h2, h3, h4, h5]
        omega
      have hNonneg : (0 : Int) ≤ (x + -1) * (x + -1) * (x + 2) :=
        Int.mul_nonneg (int_sq_nonneg_w (x + -1)) (by omega)
      rw [hsq1, hcub] at hNonneg
      unfold cubicTrapObj
      omega,
    ⟨⟨by decide, by decide⟩, ⟨⟨by decide, by decide⟩, ⟨by decide, by decide⟩⟩⟩⟩⟩

/-- 乘积包络盒悲观下界等式不对称裁切强耦合候选并反转真实最优排序的见证。 -/
theorem product_envelope_asymmetric_margin_order_reversal_witness :
    ∃ (gA gB : Int × Int → Int),
      (gA (0, 0) < gB (0, 0) ∧ gA (1, 0) < gB (1, 0) ∧ gA (0, 1) < gB (0, 1)) ∧
      gB (1, 1) < gA (1, 1) :=
  ⟨fun _ => 2, fun p => 5 + -(2 * p.1) + -(2 * p.2),
   ⟨⟨by decide, ⟨by decide, by decide⟩⟩, by decide⟩⟩

/-- 近似算子漏接耦合端口经第一坐标投影分解导致零敏感度同义反复的见证。 -/
theorem dangling_param_projection_tautology_zero_sensitivity_witness :
    ∃ (mApprox mTrue : Int × Int → Int),
      (∀ (x t1 t2 : Int), mApprox (x, t1) = mApprox (x, t2)) ∧
      mTrue (0, 0) ≠ mTrue (0, 5) :=
  ⟨fun p => p.1, fun p => p.1 + p.2, ⟨fun _ _ _ => rfl, by decide⟩⟩

/-- 标称状态距安全子域边界裕度小于局部摄动幅值时即刻越界失稳的见证。 -/
theorem small_margin_perturbation_exits_safe_subdomain_witness :
    ∃ (xNom bound delta : Int),
      xNom < bound ∧ 0 < delta ∧ bound + -xNom < delta ∧ bound < xNom + delta :=
  ⟨9, 10, 2, ⟨by decide, ⟨by decide, ⟨by decide, by decide⟩⟩⟩⟩

/-- 守恒开放消耗库存 I(t)=10-3t 在短前段 {0,1} 达标而于全视界 t=3 击穿下界 2 的见证。 -/
theorem conserved_inventory_prefix_safe_horizon_breach_witness :
    ∃ (stock : Int → Int) (crit : Int),
      crit ≤ stock 0 ∧ crit ≤ stock 1 ∧ stock 3 < crit :=
  ⟨fun t => 10 + -(3 * t), 2, ⟨by decide, ⟨by decide, by decide⟩⟩⟩

/-- 外部干预脉冲控制有界轨迹不蕴涵无干预自治系统有界稳定的见证。 -/
theorem intervened_pulse_trajectory_not_autonomous_stability_witness :
    ∃ (stepAuto stepCtrl : Int → Int) (x0 bound : Int),
      stepCtrl (stepCtrl (stepCtrl x0)) ≤ bound ∧
      bound < stepAuto (stepAuto (stepAuto x0)) :=
  ⟨fun x => 2 * x, fun x => x, 1, 3, ⟨by decide, by decide⟩⟩

/-- 对称五点域 {-2,-1,0,1,2} 上同时具负线性与负秩协方差（经 f 严格序关系 f(1)<f(0)<f(2)<f(-1)<f(-2) 证得秩序列 (5,4,2,1,3)）而直取端点严格劣于内点最优与初值的见证。 -/
theorem negative_covariance_nonmonotone_endpoint_worse_witness :
    ∃ (f : Int → Int),
      ((-2) * f (-2) + (-1) * f (-1) + 0 * f 0 + 1 * f 1 + 2 * f 2 : Int) < 0 ∧
      ((-2) * 5 + (-1) * 4 + 0 * 2 + 1 * 1 + 2 * 3 : Int) < 0 ∧
      f 1 < f 0 ∧ f 0 < f 2 ∧ f 2 < f (-1) ∧ f (-1) < f (-2) :=
  ⟨fun x => if x = -2 then 10 else if x = -1 then 4 else if x = 0 then 1 else if x = 1 then 0 else 3,
   ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, by decide⟩⟩⟩⟩⟩⟩

/-- 过渡区按常权 1/2 算术平均混合两相异本构分支在双侧切换端点均产生非零跳变的见证。 -/
theorem constant_half_weight_blend_boundary_jump_witness :
    ∃ (vLeft vRight vMid : Int),
      vMid + vMid = vLeft + vRight ∧
      vMid + -vLeft ≠ 0 ∧ vRight + -vMid ≠ 0 :=
  ⟨2, 8, 5, ⟨by decide, ⟨by decide, by decide⟩⟩⟩

/-- 粗拟合优度未拒绝的两非负离散概率分布（总质量均为 100）在极端尾区风险测度严格分岔的见证。 -/
theorem coarse_gof_nonrejection_hides_positive_tail_risk_witness :
    ∃ (c1 m1 t1 c2 m2 t2 : Int),
      0 ≤ c1 ∧ 0 ≤ m1 ∧ 0 ≤ t1 ∧ 0 ≤ c2 ∧ 0 ≤ m2 ∧
      c1 + m1 + t1 = 100 ∧ c2 + m2 + t2 = 100 ∧
      c1 = c2 ∧ t1 = 0 ∧ 0 < t2 :=
  ⟨80, 20, 0, 80, 15, 5,
   ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, by decide⟩⟩⟩⟩⟩⟩⟩⟩⟩⟩

/-- 调参同集确认违背分离原则且确定性结构偏差击穿窄参数摄动置信半宽的见证。 -/
theorem in_sample_tuned_resistance_and_bias_escape_witness :
    ∃ (k pred truth halfWidth : Int),
      pred = k * 2 ∧
      pred + -6 = 0 ∧
      0 < halfWidth ∧
      pred + halfWidth < truth :=
  ⟨3, 6, 10, 1, ⟨by decide, ⟨by decide, ⟨by decide, by decide⟩⟩⟩⟩

/-- 斜向秩一各向异性张量截断非对角交叉项破坏零方向选择性及正系数反比扣减导致负耗散的构造性见证。 -/
theorem oblique_rank_one_tensor_truncation_and_negative_inv_dissipation_witness :
    ∃ (u1 u2 a c : Int),
      0 < a ∧ 0 < c ∧
      (u1 + u2) * (u1 + u2) = 0 ∧
      u1 * u1 + u2 * u2 ≠ 0 ∧
      a * (u1 * u1) + -c < 0 :=
  ⟨1, -1, 1, 5, ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, by decide⟩⟩⟩⟩⟩

/-- 间断权重移入散度产生非零伪界面跳变残差的构造性见证。 -/
theorem discontinuous_weight_inside_divergence_spurious_jump_witness :
    ∃ (wL wR q : Int),
      wL ≠ wR ∧ q ≠ 0 ∧
      wR * q + -(wL * q) ≠ 0 :=
  ⟨1, 2, 4, ⟨by decide, ⟨by decide, by decide⟩⟩⟩

/-- 内部二阶黏性系数归零时二阶剪切耗散项退化消失的构造性见证。 -/
theorem zero_interior_viscosity_loses_second_order_shear_witness :
    ∃ (nu d2u : Int),
      nu = 0 ∧ d2u ≠ 0 ∧ nu * d2u = 0 :=
  ⟨0, 5, ⟨by decide, ⟨by decide, by decide⟩⟩⟩

/-- 串联分层脱离下层可行投影选出空下游纤维点导致无联合可行解的构造性见证。 -/
theorem sequential_greedy_empty_fiber_witness :
    ∃ (F1 : Int → Prop) (F2 : Int → Int → Prop) (xGreedy xFeas yFeas : Int),
      F1 xGreedy ∧ (∀ (y : Int), ¬ F2 xGreedy y) ∧
      F1 xFeas ∧ F2 xFeas yFeas :=
  ⟨fun x => 0 ≤ x, fun x y => x ≤ 0 ∧ y = x, 2, 0, 0,
   ⟨by decide, ⟨fun _ h => by dsimp at h; omega, ⟨by decide, ⟨by decide, rfl⟩⟩⟩⟩⟩

/-- 上层预留安全裕度小于下游有损匹配漂移时实际工作点击穿零安全下界的构造性见证。 -/
theorem lossy_downstream_drift_breaches_safety_margin_witness :
    ∃ (safeFloor delta eps gDes gAct : Int),
      safeFloor = 0 ∧
      0 < delta ∧ delta < eps ∧
      safeFloor + delta ≤ gDes ∧
      gDes + -gAct = eps ∧
      gAct < safeFloor :=
  ⟨0, 3, 4, 3, -1,
   ⟨rfl, ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, by decide⟩⟩⟩⟩⟩⟩

/-- 异尺度误差分量未归一化直接相加在单位缩放下发生严格最优点序反转的见证。 -/
theorem unnormalized_multiscale_unit_reversal_witness :
    (1 * 3 + 1 * 1 : Int) < 1 * 1 + 1 * 4 ∧
    (10 * 1 + 1 * 4 : Int) < 10 * 3 + 1 * 1 :=
  ⟨by decide, by decide⟩

/-- 大基数垫高使总量相对偏差压低至 1% 以下而净增量相对偏差精确达 100% 的见证。 -/
theorem large_pedestal_dilutes_relative_error_witness :
    (1000 + 20 : Int) + -(1000 + 10) = 20 + -10 ∧
    ((1000 + 20) + -(1000 + 10) : Int) * 100 ≤ (1000 + 10) * 1 ∧
    ((20 + -10) : Int) * 100 = 10 * 100 ∧
    (10 : Int) * 1 < (20 + -10) * 100 :=
  ⟨by decide, ⟨by decide, ⟨by decide, by decide⟩⟩⟩

/-- 截面极值二元组完全吻合而截面总积分通量与内点分布严格失配的见证。 -/
theorem section_extrema_match_hides_flux_profile_mismatch_witness :
    ∃ (a1 a2 a3 b1 b2 b3 : Int),
      a1 = b1 ∧ a3 = b3 ∧
      a1 ≤ a2 ∧ a2 ≤ a3 ∧ b1 ≤ b2 ∧ b2 ≤ b3 ∧
      a1 + a2 + a3 ≠ b1 + b2 + b3 :=
  ⟨1, 1, 9, 1, 9, 9, ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, by decide⟩⟩⟩⟩⟩⟩⟩

/-- 守恒表征切换后重复叠加变量代换源项破坏广延量零残差守恒的见证。 -/
theorem double_counted_equivalence_source_term_breaks_conservation_witness :
    ∃ (fIn fOut dupSrc : Int),
      fOut + -fIn = 0 ∧ dupSrc ≠ 0 ∧ (fOut + -fIn) + dupSrc ≠ 0 :=
  ⟨10, 10, 3, ⟨by decide, ⟨by decide, by decide⟩⟩⟩

/-- 单向流态标定对称拟合律在正向工作点零误差而在反向分支严格失配的见证。 -/
theorem unidirectional_calibration_blind_to_reverse_branch_witness :
    ∃ (mFit mTrue : Int → Int),
      (∀ (q : Int), 0 ≤ q → mFit q = mTrue q) ∧
      mFit (-3) ≠ mTrue (-3) :=
  ⟨fun q => 2 * q, fun q => if 0 ≤ q then 2 * q else 5 * q,
   ⟨fun q hq => by simp [hq], by decide⟩⟩

/-- 确认集实测数据经 valObs q0 回灌演化且 q0 同时落入标定域与确认域，同步破坏独立盲测与零回灌不变性的见证。 -/
theorem validation_feedback_reconstruction_breaks_blind_separation_witness :
    ∃ (evolve : Int → Int) (valObs : Int → Int) (feedback : Int → Int → Int)
      (s0 q0 : Int) (calSet valSet : Int → Prop),
      calSet q0 ∧ valSet q0 ∧
      feedback (valObs q0) s0 ≠ evolve s0 :=
  ⟨fun s => s, fun q => q + 1, fun obs s => s + obs, 1, 0, fun q => q = 0, fun q => q = 0,
   ⟨rfl, ⟨rfl, by decide⟩⟩⟩

/-- 路径相关过程沿两相异路径积分结果相异，证否脱离平衡路径无条件存在单值态函数的见证。 -/
theorem non_exact_path_integral_breaks_state_function_witness :
    ∃ (wPath1 wPath2 : Int),
      wPath1 ≠ wPath2 ∧
      ¬ (∃ (phiStart phiEnd : Int), phiEnd + -phiStart = wPath1 ∧ phiEnd + -phiStart = wPath2) :=
  ⟨1, 3, ⟨by decide, fun ⟨_, _, h1, h2⟩ => (by decide : (1 : Int) ≠ 3) (Eq.trans (Eq.symm h1) h2)⟩⟩

private def unitRegAt (k : Int) :
    CaeAxioms.Core.PositiveVolumeRegion Int Int CaeAxioms.Core.intOrderedValueDomain := {
  inRegion := fun x => x = k
  samplePt := k
  sample_in := rfl
  volOf := fun _ => 1
  vmin := 1
  vmin_pos := by decide
  vol_ge_vmin := by decide
}

/-- 无本构开放端口控制体守恒律经 plugOpenFluxPort 插入两条相异本构闭合律后同时满足相邻控制体通量精确对消与并域守恒，证否守恒律自行闭合控制方程的见证。 -/
theorem two_distinct_closures_same_balance_witness :
    ∃ (flux1 flux2 : Int → Int) (u : Int)
      (B1 B2 : CaeAxioms.Core.PartitionedAdditiveBalanceHyp Int Int CaeAxioms.Core.intOrderedValueDomain Int CaeAxioms.Core.intAdditiveCancelGroup),
      B1.ifaceFlux = flux1 u ∧
      B2.ifaceFlux = flux2 u ∧
      B1.bal1 + B1.bal2 = B1.extOf (CaeAxioms.Core.DisjointUnion Int B1.reg1.inRegion B1.reg2.inRegion) ∧
      B2.bal1 + B2.bal2 = B2.extOf (CaeAxioms.Core.DisjointUnion Int B2.reg1.inRegion B2.reg2.inRegion) ∧
      B1.ifaceFlux ≠ B2.ifaceFlux :=
  let r1 := unitRegAt 0
  let r2 := unitRegAt 1
  have hDisj : CaeAxioms.Core.Disjoint Int r1.inRegion r2.inRegion :=
    fun _ h0 h1 => (by decide : (0 : Int) ≠ 1) (Eq.trans (Eq.symm h0) h1)
  let extOf : CaeAxioms.Core.AbstractRegion Int → Int := fun _ => 0
  have hAdd : extOf (CaeAxioms.Core.DisjointUnion Int r1.inRegion r2.inRegion) =
      CaeAxioms.Core.intAdditiveCancelGroup.add (extOf r1.inRegion) (extOf r2.inRegion) := rfl
  let f1 : Int → Int := fun x => 2 * x
  let f2 : Int → Int := fun x => 5 * x
  let B1 := CaeAxioms.Core.plugOpenFluxPort Int Int Int CaeAxioms.Core.intOrderedValueDomain Int CaeAxioms.Core.intAdditiveCancelGroup r1 r2 hDisj extOf hAdd f1 1
  let B2 := CaeAxioms.Core.plugOpenFluxPort Int Int Int CaeAxioms.Core.intOrderedValueDomain Int CaeAxioms.Core.intAdditiveCancelGroup r1 r2 hDisj extOf hAdd f2 1
  ⟨f1, f2, 1, B1, B2,
   ⟨rfl,
    ⟨rfl,
     ⟨CaeAxioms.Core.open_port_flux_insertion_conserves Int Int Int CaeAxioms.Core.intOrderedValueDomain Int CaeAxioms.Core.intAdditiveCancelGroup r1 r2 hDisj extOf hAdd f1 1,
      ⟨CaeAxioms.Core.open_port_flux_insertion_conserves Int Int Int CaeAxioms.Core.intOrderedValueDomain Int CaeAxioms.Core.intAdditiveCancelGroup r1 r2 hDisj extOf hAdd f2 1,
       (by decide : (2 * 1 : Int) ≠ 5 * 1)⟩⟩⟩⟩⟩

/-- 无黏通量跃度守恒同时允许两条相异弱解支，证否选解附加规则属无条件物理定律的见证。 -/
theorem inviscid_multivalued_weak_solution_selection_witness :
    ∃ (uBranch1 uBranch2 : Int),
      uBranch1 ≠ uBranch2 ∧
      uBranch1 * uBranch1 = 4 ∧
      uBranch2 * uBranch2 = 4 :=
  ⟨2, -2, ⟨by decide, ⟨by decide, by decide⟩⟩⟩

end CaeAxioms.Witnesses
