-- Copyright 2026 Xinyu Li (Xinyu-Li-1997)
-- SPDX-License-Identifier: Apache-2.0
/-
  CaseWitnesses.lean
  基于 Lean 4.36.0 内置 Init 核心、CoreSignatures 与 GeneratedLexicon 的构造性反例与佯谬消解见证库。
  每条公开定理均归属三维十四扇区四环三级单向无环公理图中的对应学科扇区，供词表与案例库引擎按单向防倒灌与爆炸原理核验。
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
  ⟨CaeAxioms.Core.LogicTwoPoint.{0},
   fun b => b = CaeAxioms.Core.LogicTwoPoint.left,
   fun b => b = CaeAxioms.Core.LogicTwoPoint.left,
   CaeAxioms.Core.LogicTwoPoint.right,
   ⟨fun h => CaeAxioms.Core.logicTwoPoint_left_ne_right.{0} (Eq.symm h), fun _ h => h⟩⟩

/-- 中间引理反例作用域见证：某条中间引理 L 不被前提 P 蕴涵，并不否定目标蕴涵 P ⊢ Q（类型签名全多态零具体载体）。 -/
theorem intermediate_lemma_failure_not_refutes_target :
    ∃ (α : Type) (P L Q : α → Prop),
      ¬ CaeAxioms.Core.Entails α P L ∧ CaeAxioms.Core.Entails α P Q :=
  ⟨CaeAxioms.Core.LogicTwoPoint.{0},
   fun b => b = CaeAxioms.Core.LogicTwoPoint.left,
   fun b => b = CaeAxioms.Core.LogicTwoPoint.right,
   fun b => b = CaeAxioms.Core.LogicTwoPoint.left,
   ⟨fun h => CaeAxioms.Core.logicTwoPoint_left_ne_right.{0} (h CaeAxioms.Core.LogicTwoPoint.left rfl), fun _ h => h⟩⟩

/-- 七分条件角色佯谬消解见证：同一条件对目标一为单向必要、对目标二完全逻辑独立（类型签名全多态零具体载体）。 -/
theorem source_openness_necessary_for_audit_independent_of_truth :
    ∃ (α : Type) (C T1 T2 : α → Prop),
      CaeAxioms.Core.RoleNecessaryOnly α C T1 ∧
      CaeAxioms.Core.RoleIndependent α C T2 :=
  ⟨CaeAxioms.Core.LogicTwoPoint.{0} × CaeAxioms.Core.LogicTwoPoint.{0},
   fun p => p.1 = CaeAxioms.Core.LogicTwoPoint.left,
   fun p => p.1 = CaeAxioms.Core.LogicTwoPoint.left ∧ p.2 = CaeAxioms.Core.LogicTwoPoint.left,
   fun p => p.2 = CaeAxioms.Core.LogicTwoPoint.left,
   ⟨⟨fun hCT =>
       CaeAxioms.Core.logicTwoPoint_left_ne_right.{0}
         (Eq.symm (hCT (CaeAxioms.Core.LogicTwoPoint.left, CaeAxioms.Core.LogicTwoPoint.right) rfl).2),
     fun _ h => h.1⟩,
    ⟨fun hCT =>
       CaeAxioms.Core.logicTwoPoint_left_ne_right.{0}
         (Eq.symm (hCT (CaeAxioms.Core.LogicTwoPoint.left, CaeAxioms.Core.LogicTwoPoint.right) rfl)),
     ⟨fun hTC =>
        CaeAxioms.Core.logicTwoPoint_left_ne_right.{0}
          (Eq.symm (hTC (CaeAxioms.Core.LogicTwoPoint.right, CaeAxioms.Core.LogicTwoPoint.left) rfl)),
      ⟨fun hVeto =>
         hVeto (CaeAxioms.Core.LogicTwoPoint.left, CaeAxioms.Core.LogicTwoPoint.left) rfl rfl,
       fun hNegEst =>
         CaeAxioms.Core.logicTwoPoint_left_ne_right.{0}
           (Eq.symm
             (hNegEst (CaeAxioms.Core.LogicTwoPoint.right, CaeAxioms.Core.LogicTwoPoint.right)
               (fun h => CaeAxioms.Core.logicTwoPoint_left_ne_right.{0} (Eq.symm h))))⟩⟩⟩⟩⟩

/-- 纯逻辑根见证：将上游定义性受限子流形公设误作一般母理论渐近推论的角色混淆反驳（四态直积载体，零算术载体）。 -/
theorem definitional_submanifold_postulate_not_asymptotic_derivation_witness :
    ∃ (α : Type) (P MSub Q : α → Prop),
      (∃ (x : α), P x ∧ MSub x ∧ Q x) ∧
      (∃ (y : α), P y ∧ ¬ MSub y ∧ ¬ Q y) ∧
      CaeAxioms.Core.Entails α (CaeAxioms.Core.WithProp α P MSub) Q ∧
      ¬ CaeAxioms.Core.Entails α P MSub ∧
      ¬ CaeAxioms.Core.Entails α P Q :=
  ⟨CaeAxioms.Core.LogicTwoPoint.{0} × CaeAxioms.Core.LogicTwoPoint.{0},
   fun p => p.1 = CaeAxioms.Core.LogicTwoPoint.left,
   fun p => p.2 = CaeAxioms.Core.LogicTwoPoint.left,
   fun p => p.1 = CaeAxioms.Core.LogicTwoPoint.left ∧ p.2 = CaeAxioms.Core.LogicTwoPoint.left,
   ⟨⟨(CaeAxioms.Core.LogicTwoPoint.left, CaeAxioms.Core.LogicTwoPoint.left), ⟨rfl, ⟨rfl, ⟨rfl, rfl⟩⟩⟩⟩,
    ⟨⟨(CaeAxioms.Core.LogicTwoPoint.left, CaeAxioms.Core.LogicTwoPoint.right),
      ⟨rfl,
       ⟨fun h => CaeAxioms.Core.logicTwoPoint_left_ne_right.{0} (Eq.symm h),
        fun h => CaeAxioms.Core.logicTwoPoint_left_ne_right.{0} (Eq.symm h.2)⟩⟩⟩,
     ⟨fun _ h => h,
      ⟨fun hEnt =>
         CaeAxioms.Core.logicTwoPoint_left_ne_right.{0}
           (Eq.symm (hEnt (CaeAxioms.Core.LogicTwoPoint.left, CaeAxioms.Core.LogicTwoPoint.right) rfl)),
       fun hEnt =>
         CaeAxioms.Core.logicTwoPoint_left_ne_right.{0}
           (Eq.symm (hEnt (CaeAxioms.Core.LogicTwoPoint.left, CaeAxioms.Core.LogicTwoPoint.right) rfl).2)⟩⟩⟩⟩⟩

/-- 纯逻辑根见证：一手命题经多跳传播逐级剥离前提限定条件后由有效蕴涵沦为语义待定与全域断言失效（耦合 MultiHopPremiseStrippingSpec，零算术载体）。 -/
theorem multi_hop_premise_stripping_distorts_claim_witness :
    ∃ (α : Type) (S : CaeAxioms.Core.MultiHopPremiseStrippingSpec α),
      S.claim S.mValid ∧
      ¬ S.cond2 S.mHop1Fail ∧
      CaeAxioms.Core.SemanticallyUndetermined α S.cond1 S.claim ∧
      ¬ CaeAxioms.Core.Entails α (fun m => ¬ S.cond1 m) S.claim ∧
      ¬ (∀ (m : α), S.claim m) :=
  let S : CaeAxioms.Core.MultiHopPremiseStrippingSpec (CaeAxioms.Core.LogicTwoPoint.{0} × CaeAxioms.Core.LogicTwoPoint.{0}) := {
    cond1 := fun p => p.1 = CaeAxioms.Core.LogicTwoPoint.left
    cond2 := fun p => p.2 = CaeAxioms.Core.LogicTwoPoint.left
    claim := fun p => p.1 = CaeAxioms.Core.LogicTwoPoint.left ∧ p.2 = CaeAxioms.Core.LogicTwoPoint.left
    primary_sound := fun _ h => h
    mValid := (CaeAxioms.Core.LogicTwoPoint.left, CaeAxioms.Core.LogicTwoPoint.left)
    mHop1Fail := (CaeAxioms.Core.LogicTwoPoint.left, CaeAxioms.Core.LogicTwoPoint.right)
    mHop2Fail := (CaeAxioms.Core.LogicTwoPoint.right, CaeAxioms.Core.LogicTwoPoint.right)
    valid_both := ⟨rfl, rfl⟩
    hop1_strips_cond2 := ⟨rfl, fun h => CaeAxioms.Core.logicTwoPoint_left_ne_right.{0} (Eq.symm h.2)⟩
    hop2_strips_cond1 :=
      ⟨fun h => CaeAxioms.Core.logicTwoPoint_left_ne_right.{0} (Eq.symm h),
       fun h => CaeAxioms.Core.logicTwoPoint_left_ne_right.{0} (Eq.symm h.1)⟩
  }
  ⟨CaeAxioms.Core.LogicTwoPoint.{0} × CaeAxioms.Core.LogicTwoPoint.{0}, S,
   CaeAxioms.Core.multi_hop_premise_stripping_breaks_entailment
     (CaeAxioms.Core.LogicTwoPoint.{0} × CaeAxioms.Core.LogicTwoPoint.{0}) S⟩

/-- 纯逻辑根见证：公式分母或题注文本抄录载体勘误经底层语义投影与数学命题真值四象限独立隔离且既不确立亦不反驳目标（耦合 CarrierErratumSpec，零算术载体）。 -/
theorem formula_denominator_caption_erratum_truth_independent_witness :
    ∃ (α : Type) (β : Type) (E : CaeAxioms.Core.CarrierErratumSpec α β),
      CaeAxioms.Core.FactorsThrough α β E.semProj E.targetHolds ∧
      CaeAxioms.Core.SemanticallyUndetermined α E.hasErratum E.targetHolds ∧
      CaeAxioms.Core.RoleIndependent α E.hasErratum E.targetHolds :=
  let L := CaeAxioms.Core.LogicTwoPoint.{0}
  let E : CaeAxioms.Core.CarrierErratumSpec (L × L) L := {
    semProj := fun p => p.2
    hasErratum := fun p => p.1 = CaeAxioms.Core.LogicTwoPoint.left
    semTruth := fun s => s = CaeAxioms.Core.LogicTwoPoint.left
    targetHolds := fun p => p.2 = CaeAxioms.Core.LogicTwoPoint.left
    target_factors_sem := fun _ => ⟨fun h => h, fun h => h⟩
    mErrTrue := (CaeAxioms.Core.LogicTwoPoint.left, CaeAxioms.Core.LogicTwoPoint.left)
    mCleanTrue := (CaeAxioms.Core.LogicTwoPoint.right, CaeAxioms.Core.LogicTwoPoint.left)
    mErrFalse := (CaeAxioms.Core.LogicTwoPoint.left, CaeAxioms.Core.LogicTwoPoint.right)
    mCleanFalse := (CaeAxioms.Core.LogicTwoPoint.right, CaeAxioms.Core.LogicTwoPoint.right)
    same_sem_true := rfl
    same_sem_false := rfl
    sem_pos := rfl
    sem_neg := fun h => CaeAxioms.Core.logicTwoPoint_left_ne_right.{0} (Eq.symm h)
    quad_erratum :=
      ⟨rfl,
       ⟨fun h => CaeAxioms.Core.logicTwoPoint_left_ne_right.{0} (Eq.symm h),
        ⟨rfl, fun h => CaeAxioms.Core.logicTwoPoint_left_ne_right.{0} (Eq.symm h)⟩⟩⟩
  }
  ⟨L × L, L, E, CaeAxioms.Core.carrier_erratum_not_refutes_target (L × L) L E⟩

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
  disjoint_integral_add := fun _ => rfl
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
-- 晚绑定求积载体、全局 C^0 连续参考空间、受控消融与全成本见证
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

/-- 弱基线虚增表观优势而强基线在有限查询规模 N 下未达全周期摊销平衡阈值的见证。 -/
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
-- 混沌正指数跨尺度越界与全局 C^0 连续参考空间检出分片界面跳变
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

private def iterStepInt (step : Int → Int) : Nat → Int → Int
  | 0, x => x
  | Nat.succ k, x => step (iterStepInt step k x)

/-- 混沌跨尺度见证：离散倍增混沌映射 step(x)=2x 将微尺度初扰 1 经真实 10 步迭代放大至 1024 越过宏观阈值 1000，证伪无条件宏微观截断解耦。 -/
theorem chaotic_doubling_micro_perturbation_crosses_macro_witness :
    ∃ (step : Int → Int) (e0 e10 macroThr : Int),
      (∀ (x : Int), step x = 2 * x) ∧
      0 < e0 ∧ e0 < macroThr ∧
      e10 = iterStepInt step 10 e0 ∧
      e10 = 1024 ∧ macroThr < e10 :=
  ⟨fun x => 2 * x, 1, iterStepInt (fun x => 2 * x) 10 1, 1000,
   ⟨fun _ => rfl, ⟨by decide, ⟨by decide, ⟨rfl, ⟨by decide, by decide⟩⟩⟩⟩⟩⟩

private def witnessPairAddGroup : CaeAxioms.Core.AdditiveCancelGroup (Int × Int) := {
  zero := (0, 0)
  add := fun a b => (a.1 + b.1, a.2 + b.2)
  neg := fun a => (-a.1, -a.2)
  add_assoc := fun a b c => by
    cases a with | mk a1 a2 =>
    cases b with | mk b1 b2 =>
    cases c with | mk c1 c2 =>
    dsimp
    rw [Int.add_assoc a1 b1 c1, Int.add_assoc a2 b2 c2]
  add_comm := fun a b => by
    cases a with | mk a1 a2 =>
    cases b with | mk b1 b2 =>
    dsimp
    rw [Int.add_comm a1 b1, Int.add_comm a2 b2]
  add_zero := fun a => by
    cases a with | mk a1 a2 =>
    dsimp
    rw [Int.add_zero a1, Int.add_zero a2]
  zero_add := fun a => by
    cases a with | mk a1 a2 =>
    dsimp
    rw [Int.zero_add a1, Int.zero_add a2]
  add_neg := fun a => by
    cases a with | mk a1 a2 =>
    dsimp
    rw [Int.add_right_neg a1, Int.add_right_neg a2]
}

/-- 全局 C^0 连续参考空间与光滑制造解职责边界见证：间断分片解在界面左右迹为 (3, 1)（跳变 2≠0），耦合非平凡 ContinuousC0ProjectedReferenceSpec（uRef = 2、非零内部残差 [1, 2]、非恒零跳变惩罚 d ↦ d²、容差上界 4 + 1 = 5），跨空间偏差 (+1, -1) 显式检出跳变且单值零跃度消去惩罚后导出 0 ≤ 3 ≤ 5 与最细层偏移分解；而同空间自比差恒为 (0, 0)。 -/
theorem c0_continuous_reference_exposes_broken_interface_jump_witness :
    ∃ (R : CaeAxioms.Core.ContinuousC0ProjectedReferenceSpec Int CaeAxioms.Core.intAdditiveCancelGroup Int CaeAxioms.Core.intOrderedValueDomain)
      (uPlus uMinus uLevel uFinest : Int),
      R.uRef = 2 ∧
      R.refResidual = 3 ∧
      R.deltaFloor = 5 ∧
      uPlus + -uMinus ≠ 0 ∧
      uPlus + -R.uRef = 1 ∧
      uMinus + -R.uRef = -1 ∧
      uPlus + -uPlus = 0 ∧ uMinus + -uMinus = 0 ∧
      R.refLeft + -R.refRight = 0 ∧
      (0 : Int) ≤ R.refResidual ∧
      R.refResidual ≤ R.deltaFloor ∧
      ¬ (uPlus + -R.refLeft = 0 ∧ uMinus + -R.refRight = 0) ∧
      uLevel + -R.uRef = (uLevel + -uFinest) + -(R.uRef + -uFinest) :=
  let R : CaeAxioms.Core.ContinuousC0ProjectedReferenceSpec Int CaeAxioms.Core.intAdditiveCancelGroup Int CaeAxioms.Core.intOrderedValueDomain := {
    refLeft := 2
    refRight := 2
    uRef := 2
    interiorResiduals := [1, 2]
    jumpPenalty := fun d => d * d
    interiorBudget := 4
    slackMargin := 1
    refResidual := 3
    deltaFloor := 5
    c0_single_valued := ⟨rfl, rfl⟩
    jump_penalty_zero := by decide
    interior_nonneg := fun r hr => by
      match r, hr with
      | _, List.Mem.head _ => decide
      | _, List.Mem.tail _ (List.Mem.head _) => decide
      | _, List.Mem.tail _ (List.Mem.tail _ h) => exact False.elim (nomatch h)
    interior_sum_le := by decide
    margin_nonneg := by decide
    floor_decomp := by decide
    res_at_ref := by decide
  }
  let hC0 := CaeAxioms.Core.continuous_c0_reference_exposes_jump_and_decomposes_finest_shift
    Int CaeAxioms.Core.intAdditiveCancelGroup Int CaeAxioms.Core.intOrderedValueDomain R 5 4 3 1 (by decide)
  ⟨R, 3, 1, 5, 4,
   ⟨rfl, ⟨rfl, ⟨rfl, ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide,
    ⟨hC0.1, ⟨hC0.2.1, ⟨hC0.2.2.1, ⟨hC0.2.2.2.1, hC0.2.2.2.2⟩⟩⟩⟩⟩⟩⟩⟩⟩⟩⟩⟩⟩

-- =====================================================================
-- 高维数学基础扩展构造性见证：黎曼正定 vs 洛伦兹类光零锥、布朗非零二次变差伊藤漂移与预层界面上边缘跃度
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

/-- 预层重叠上边缘跳变阻断与三节点局部层—共享界面跃度盒斯托克斯—全局 C^0 参考空间非平凡联合见证：（1）一般预层在界面双侧局部迹 (4, 7) 差值非零时不存在公共单值全局截面；（2）在三节点二维向量场 (Int × Int) × (Int × Int) × (Int × Int) 上实例化满足全称粘合公理的非退化双片层规格 S（对局部片截面 p1=((1,-1),(2,2)), p2=((2,2),(9,-4)) 在共享内界面节点 (2,2) 处唯一粘合为 ((1,-1),(2,2),(9,-4))）、非零外微分斯托克斯上链复形与非零内部残差 ContinuousC0ProjectedReferenceSpec，完整调用 sheaf_stokes_c0_single_valued_synthesis 证得唯一全局粘合、共享内界面跃度盒外微分归零、0 ≤ 3 ≤ 5 及分片跳变检出。 -/
theorem presheaf_coboundary_jump_blocks_global_c0_section_witness :
    ∃ (s1 s2 : Int)
      (S : CaeAxioms.Core.SheafOverlapGluingSpec
        ((Int × Int) × (Int × Int) × (Int × Int))
        ((Int × Int) × (Int × Int))
        (Int × Int))
      (p1 p2 : (Int × Int) × (Int × Int))
      (E : CaeAxioms.Core.ExteriorStokesDualitySpec (Int × Int × Int) (Int × Int × Int) Int (Int × Int × Int) Int (Int × Int) witnessPairAddGroup)
      (R : CaeAxioms.Core.ContinuousC0ProjectedReferenceSpec (Int × Int) witnessPairAddGroup Int CaeAxioms.Core.intOrderedValueDomain),
      s1 + -s2 ≠ 0 ∧
      ¬ (∃ (g : Int), g = s1 ∧ g = s2) ∧
      S.ov1 ((1, -1), (4, 4)) ≠ S.ov2 ((7, 7), (9, -4)) ∧
      ¬ (∃ (g : (Int × Int) × (Int × Int) × (Int × Int)), S.restrict1 g = ((1, -1), (4, 4)) ∧ S.restrict2 g = ((7, 7), (9, -4))) ∧
      p1 ≠ p2 ∧
      (S.glue p1 p2).1 ≠ (S.glue p1 p2).2.2 ∧
      E.d0 (1, 3, 7) ≠ (0, 0, 0) ∧
      S.restrict1 (S.glue p1 p2) = p1 ∧
      S.restrict2 (S.glue p1 p2) = p2 ∧
      S.ov1 (S.restrict1 (S.glue p1 p2)) = R.refLeft ∧
      S.ov2 (S.restrict2 (S.glue p1 p2)) = R.refRight ∧
      E.pair1 (E.d0 (1, 3, 7)) (E.bdry2 1) = (0, 0) ∧
      E.pair2 (E.d1 (1, 2, -3)) 1 = (0, 0) ∧
      (0 : Int) ≤ R.refResidual ∧
      R.refResidual ≤ R.deltaFloor ∧
      ¬ (witnessPairAddGroup.add (3, 3) (witnessPairAddGroup.neg R.refLeft) = (0, 0) ∧
         witnessPairAddGroup.add (1, 1) (witnessPairAddGroup.neg R.refRight) = (0, 0)) :=
  let p1 : (Int × Int) × (Int × Int) := ((1, -1), (2, 2))
  let p2 : (Int × Int) × (Int × Int) := ((2, 2), (9, -4))
  let S : CaeAxioms.Core.SheafOverlapGluingSpec
      ((Int × Int) × (Int × Int) × (Int × Int))
      ((Int × Int) × (Int × Int))
      (Int × Int) := {
    restrict1 := fun g => (g.1, g.2.1)
    restrict2 := fun g => (g.2.1, g.2.2)
    ov1 := fun p => p.2
    ov2 := fun p => p.1
    glue := fun a b => (a.1, (a.2, b.2))
    overlap_compat := fun _ => rfl
    glue_left := fun a _ _ => by cases a; rfl
    glue_right := fun a b h => by
      cases a with | mk a1 a2 =>
      cases b with | mk b1 b2 =>
      dsimp at h ⊢
      rw [h]
    glue_unique := fun _ _ g1 g2 h1L h1R h2L h2R => by
      cases g1 with | mk x1 r1 =>
      cases r1 with | mk y1 z1 =>
      cases g2 with | mk x2 r2 =>
      cases r2 with | mk y2 z2 =>
      dsimp at h1L h1R h2L h2R
      have hx : x1 = x2 := Eq.trans (congrArg Prod.fst h1L) (Eq.symm (congrArg Prod.fst h2L))
      have hy : y1 = y2 := Eq.trans (congrArg Prod.snd h1L) (Eq.symm (congrArg Prod.snd h2L))
      have hz : z1 = z2 := Eq.trans (congrArg Prod.snd h1R) (Eq.symm (congrArg Prod.snd h2R))
      rw [hx, hy, hz]
  }
  let E : CaeAxioms.Core.ExteriorStokesDualitySpec (Int × Int × Int) (Int × Int × Int) Int (Int × Int × Int) Int (Int × Int) witnessPairAddGroup := {
    d0 := fun f => (f.2.1 + -f.1, f.2.2 + -f.2.1, f.1 + -f.2.2)
    d1 := fun w => w.1 + w.2.1 + w.2.2
    zeroForm2 := 0
    bdry2 := fun c => (c, c, c)
    pair1 := fun w e =>
      let v := w.1 * e.1 + w.2.1 * e.2.1 + w.2.2 * e.2.2
      (v, v)
    pair2 := fun F c => (F * c, F * c)
    d_nilpotent := fun _ => by dsimp; omega
    pair2_zero := fun c => by
      dsimp [witnessPairAddGroup]
      rw [Int.zero_mul c]
    stokes_duality := fun w c => by
      dsimp
      have h : (w.1 + w.2.1 + w.2.2) * c = w.1 * c + w.2.1 * c + w.2.2 * c := by
        rw [Int.add_mul, Int.add_mul]
      rw [h]
  }
  let R : CaeAxioms.Core.ContinuousC0ProjectedReferenceSpec (Int × Int) witnessPairAddGroup Int CaeAxioms.Core.intOrderedValueDomain := {
    refLeft := (2, 2)
    refRight := (2, 2)
    uRef := (2, 2)
    interiorResiduals := [1, 2]
    jumpPenalty := fun d => d.1 * d.1 + d.2 * d.2
    interiorBudget := 4
    slackMargin := 1
    refResidual := 3
    deltaFloor := 5
    c0_single_valued := ⟨rfl, rfl⟩
    jump_penalty_zero := by decide
    interior_nonneg := fun r hr => by
      match r, hr with
      | _, List.Mem.head _ => decide
      | _, List.Mem.tail _ (List.Mem.head _) => decide
      | _, List.Mem.tail _ (List.Mem.tail _ h) => exact False.elim (nomatch h)
    interior_sum_le := by decide
    margin_nonneg := by decide
    floor_decomp := by decide
    res_at_ref := by decide
  }
  let hSyn := CaeAxioms.Core.sheaf_stokes_c0_single_valued_synthesis
    (Int × Int × Int) (Int × Int × Int) Int (Int × Int × Int) Int
    ((Int × Int) × (Int × Int) × (Int × Int)) ((Int × Int) × (Int × Int))
    (Int × Int) witnessPairAddGroup Int CaeAxioms.Core.intOrderedValueDomain
    S p1 p2 E (1, 3, 7) (1, 2, -3) 1 R rfl rfl (by decide) (5, 5) (4, 4) (3, 3) (1, 1) (by decide)
  let hOvJump : S.ov1 ((1, -1), (4, 4)) ≠ S.ov2 ((7, 7), (9, -4)) := by decide
  let hNoGlobal :
      ¬ (∃ (g : (Int × Int) × (Int × Int) × (Int × Int)),
          S.restrict1 g = ((1, -1), (4, 4)) ∧ S.restrict2 g = ((7, 7), (9, -4))) :=
    fun hEx =>
      Exists.elim hEx (fun g hg =>
        hOvJump
          (Eq.trans (Eq.symm (congrArg S.ov1 hg.1))
            (Eq.trans (S.overlap_compat g) (congrArg S.ov2 hg.2))))
  ⟨4, 7, S, p1, p2, E, R,
   ⟨by decide,
    ⟨fun ⟨_, h1, h2⟩ => (by decide : (4 : Int) ≠ 7) (Eq.trans (Eq.symm h1) h2),
     ⟨hOvJump, ⟨hNoGlobal,
      ⟨by decide, ⟨by decide, ⟨by decide,
       ⟨hSyn.1, ⟨hSyn.2.1, ⟨hSyn.2.2.1, ⟨hSyn.2.2.2.1,
        ⟨hSyn.2.2.2.2.2.1, ⟨hSyn.2.2.2.2.2.2.2.1, ⟨hSyn.2.2.2.2.2.2.2.2.2.1,
         ⟨hSyn.2.2.2.2.2.2.2.2.2.2.1, hSyn.2.2.2.2.2.2.2.2.2.2.2.1⟩⟩⟩⟩⟩⟩⟩⟩⟩⟩⟩⟩⟩⟩⟩⟩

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

/-- 连续 DAE/PDE 系统类二阶解唯一性语义待定见证：在同一整数残差规格类型下构造线性唯一解系统 sUniq（u = 0）与双根分岔系统 sBif（u(u-1) = 0），调用 dae_pde_system_class_uniqueness_undetermined 严格证得在仅要求系统非空可解而未附加适定性或逆稳定前提的系统类上，全局解唯一性谓词 HasUniqueSolution 处于二阶语义待定开放态。 -/
theorem dae_pde_system_class_uniqueness_undetermined_witness :
    ∃ (sUniq sBif : CaeAxioms.Core.ContinuousDaePdeSystemSpec Int Int Int CaeAxioms.Core.intAdditiveCancelGroup CaeAxioms.Core.intAdditiveCancelGroup),
      (∃ (u : Int), sUniq.isSolution u) ∧
      CaeAxioms.Core.HasUniqueSolution Int Int Int CaeAxioms.Core.intAdditiveCancelGroup CaeAxioms.Core.intAdditiveCancelGroup sUniq ∧
      (∃ (u : Int), sBif.isSolution u) ∧
      ¬ CaeAxioms.Core.HasUniqueSolution Int Int Int CaeAxioms.Core.intAdditiveCancelGroup CaeAxioms.Core.intAdditiveCancelGroup sBif ∧
      CaeAxioms.Core.SemanticallyUndetermined
        (CaeAxioms.Core.ContinuousDaePdeSystemSpec Int Int Int CaeAxioms.Core.intAdditiveCancelGroup CaeAxioms.Core.intAdditiveCancelGroup)
        (fun (S : CaeAxioms.Core.ContinuousDaePdeSystemSpec Int Int Int CaeAxioms.Core.intAdditiveCancelGroup CaeAxioms.Core.intAdditiveCancelGroup) => ∃ (u : Int), S.isSolution u)
        (CaeAxioms.Core.HasUniqueSolution Int Int Int CaeAxioms.Core.intAdditiveCancelGroup CaeAxioms.Core.intAdditiveCancelGroup) :=
  let sUniq : CaeAxioms.Core.ContinuousDaePdeSystemSpec Int Int Int CaeAxioms.Core.intAdditiveCancelGroup CaeAxioms.Core.intAdditiveCancelGroup := {
    evolRes := fun u => u
    algConstraint := fun _ => 0
    isSolution := fun u => u = 0 ∧ (0 : Int) = 0
    sol_iff_zero_res := fun _ => ⟨fun h => h, fun h => h⟩
  }
  let sBif : CaeAxioms.Core.ContinuousDaePdeSystemSpec Int Int Int CaeAxioms.Core.intAdditiveCancelGroup CaeAxioms.Core.intAdditiveCancelGroup := {
    evolRes := fun u => u * (u + -1)
    algConstraint := fun _ => 0
    isSolution := fun u => u * (u + -1) = 0 ∧ (0 : Int) = 0
    sol_iff_zero_res := fun _ => ⟨fun h => h, fun h => h⟩
  }
  let hCore := CaeAxioms.Core.dae_pde_system_class_uniqueness_undetermined
    Int Int Int CaeAxioms.Core.intAdditiveCancelGroup CaeAxioms.Core.intAdditiveCancelGroup
    sUniq 0 ⟨rfl, rfl⟩ (fun _ hv _ => hv)
    sBif 0 1 ⟨by decide, rfl⟩ ⟨by decide, rfl⟩ (by decide)
  ⟨sUniq, sBif, ⟨⟨0, ⟨rfl, rfl⟩⟩, ⟨hCore.1, ⟨⟨0, ⟨by decide, rfl⟩⟩, ⟨hCore.2.1, hCore.2.2⟩⟩⟩⟩⟩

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

/-- 两相异闭合算子在工作截面上共享同一非零未测系统偏差时，截面模型互差恒零而真值偏差击穿统计置信上限的耦合见证。 -/
theorem shared_bias_inter_model_zero_diff_witness :
    ∃ (m1 m2 truth : Int × Int → Int)
      (B : CaeAxioms.Core.UnmeasuredBiasConfidenceEscapeSpec Int CaeAxioms.Core.intOrderedIntegralDomain),
      m1 (0, 1) ≠ m2 (0, 1) ∧
      (∀ (x : Int), m1 (x, 0) + -(m2 (x, 0)) = 0) ∧
      (∀ (x : Int), truth (x, 0) + -(m1 (x, 0)) = 5) ∧
      B.qModel = m1 (2, 0) ∧
      B.qEst = m1 (2, 0) ∧
      B.sysBias = 5 ∧
      B.qTrue = truth (2, 0) ∧
      B.halfWidth = 2 ∧
      ¬ CaeAxioms.Core.intOrderedValueDomain.le B.qTrue
          (CaeAxioms.Core.intIntegralDomain.add B.qEst B.halfWidth) :=
  let m1 : Int × Int → Int := fun p => p.1 + 5
  let m2 : Int × Int → Int := fun p => p.1 + 5 + p.2 * p.2
  let truth : Int × Int → Int := fun p => p.1 + 10
  let B : CaeAxioms.Core.UnmeasuredBiasConfidenceEscapeSpec Int CaeAxioms.Core.intOrderedIntegralDomain := {
    qModel := 7
    qEst := 7
    sysBias := 5
    qTrue := 12
    halfWidth := 2
    ciLower := 5
    ciUpper := 9
    halfwidth_nonneg := by decide
    ci_lower_def := rfl
    ci_upper_def := rfl
    model_in_nominal_ci := ⟨by decide, by decide⟩
    true_bias_decomp := rfl
    bias_exceeds_two_hw := by decide
  }
  ⟨m1, m2, truth, B,
   ⟨by decide,
    ⟨fun x => by dsimp [m1, m2]; omega,
     ⟨fun x => by dsimp [m1, truth]; omega,
      ⟨rfl,
       ⟨rfl,
        ⟨rfl,
         ⟨rfl,
          ⟨rfl,
           (CaeAxioms.Core.unmeasured_bias_exceeding_halfwidth_escapes_confidence_interval
             Int CaeAxioms.Core.intOrderedIntegralDomain B).2.2.2⟩⟩⟩⟩⟩⟩⟩⟩⟩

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

/-- 全指标集中仅汇报真子集偏差达标而掩盖未汇报耦合越界分量及非负总和越界的构造性见证。 -/
theorem proper_subset_residual_hides_violation_witness :
    ∃ (subIdx fullIdx : Nat → Prop) (resOf : Nat → Int) (tol : Int),
      CaeAxioms.Core.Subset Nat subIdx fullIdx ∧
      (∃ (k : Nat), fullIdx k ∧ ¬ subIdx k ∧ tol < resOf k) ∧
      (∀ (i : Nat), subIdx i → 0 ≤ resOf i ∧ resOf i ≤ tol) ∧
      tol < CaeAxioms.Core.sumList Int CaeAxioms.Core.intOrderedValueDomain [resOf 0, resOf 1] ∧
      ¬ CaeAxioms.Core.intOrderedValueDomain.le
          (CaeAxioms.Core.sumList Int CaeAxioms.Core.intOrderedValueDomain [resOf 0, resOf 1]) tol :=
  let subIdx : Nat → Prop := fun i => i = 0
  let fullIdx : Nat → Prop := fun i => i = 0 ∨ i = 1
  let resOf : Nat → Int := fun i => if i = 0 then 1 else 10
  let hNonneg : ∀ (x : Int), List.Mem x [1, 10] → (0 : Int) ≤ x := fun x hx => by
    cases hx with
    | head => decide
    | tail _ h2 =>
      cases h2 with
      | head => decide
      | tail _ h3 => cases h3
  ⟨subIdx, fullIdx, resOf, 2,
   ⟨fun _ h => Or.inl h,
    ⟨⟨1, ⟨Or.inr rfl, ⟨by decide, by decide⟩⟩⟩,
     ⟨fun i hi => by subst hi; exact ⟨by decide, by decide⟩,
      ⟨by decide,
       fun hSumLe =>
         (by decide : ¬ ((10 : Int) ≤ 2))
           (CaeAxioms.Core.nonneg_list_sum_dominates_member
             Int CaeAxioms.Core.intOrderedValueDomain 2 [1, 10] hNonneg hSumLe
             10 (List.Mem.tail 1 (List.Mem.head [])))⟩⟩⟩⟩⟩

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

/-- 近似算子漏接耦合端口经第一坐标商投影分解产生零敏感度同义反复，而真实耦合目标不可经该投影拉回分解的见证。 -/
theorem dangling_param_projection_tautology_zero_sensitivity_witness :
    ∃ (mApprox mTrue : Int × Int → Int) (C : CaeAxioms.Core.ManyToOneChannel (Int × Int) Int),
      C.proj = Prod.fst ∧
      (∀ (x t1 t2 : Int), mApprox (x, t1) = mApprox (x, t2)) ∧
      CaeAxioms.Core.FactorsThrough (Int × Int) Int C.proj (fun p => mApprox p = 0) ∧
      ¬ CaeAxioms.Core.FactorsThrough (Int × Int) Int C.proj (fun p => mTrue p = 0) :=
  let mApprox : Int × Int → Int := fun p => p.1
  let mTrue : Int × Int → Int := fun p => p.1 + p.2
  let C : CaeAxioms.Core.ManyToOneChannel (Int × Int) Int := {
    proj := Prod.fst
    target := fun p => mTrue p = 0
    xPos := (0, 0)
    xNeg := (0, 5)
    same_image := rfl
    pos_holds := by decide
    neg_fails := by decide
  }
  ⟨mApprox, mTrue, C,
   ⟨rfl,
    ⟨fun _ _ _ => rfl,
     ⟨⟨fun r => r = 0, fun _ => ⟨fun h => h, fun h => h⟩⟩,
      fun hFac =>
        CaeAxioms.Core.many_to_one_indistinguishable
          (Int × Int) Int C (fun p => mTrue p = 0) hFac
          (fun _ => ⟨fun h => h, fun h => h⟩)⟩⟩⟩⟩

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

private def pulseCtrlStep (x : Int) : Int :=
  if 3 ≤ x then x + -2 else 2 * x

private theorem pulseCtrlStep_bounded (x0 : Int) (hLow : (1 : Int) ≤ x0) (hHigh : x0 ≤ 4) :
    ∀ (k : Nat), (1 : Int) ≤ iterStepInt pulseCtrlStep k x0 ∧ iterStepInt pulseCtrlStep k x0 ≤ 4
  | 0 => ⟨hLow, hHigh⟩
  | Nat.succ k =>
    let ih := pulseCtrlStep_bounded x0 hLow hHigh k
    by
      dsimp [iterStepInt, pulseCtrlStep]
      by_cases h3 : (3 : Int) ≤ iterStepInt pulseCtrlStep k x0
      · simp [h3]; omega
      · simp [h3]; omega

/-- 外部干预脉冲耦合倍增系统全步有界（[1, 4]）不蕴涵无干预自治倍增系统有界稳定的构造性见证。 -/
theorem intervened_pulse_trajectory_not_autonomous_stability_witness :
    ∃ (stepAuto stepCtrl pulse : Int → Int) (x0 bound : Int),
      (∀ (x : Int), stepCtrl x = stepAuto x + pulse x) ∧
      pulse 4 ≠ 0 ∧
      (∀ (k : Nat), 1 ≤ iterStepInt stepCtrl k x0 ∧ iterStepInt stepCtrl k x0 ≤ bound) ∧
      bound < iterStepInt stepAuto 3 x0 :=
  ⟨fun x => 2 * x,
   pulseCtrlStep,
   fun x => if 3 ≤ x then -2 + -x else 0,
   1,
   4,
   ⟨fun x => by
      dsimp [pulseCtrlStep]
      by_cases h3 : (3 : Int) ≤ x
      · simp [h3]; omega
      · simp [h3],
    ⟨by decide,
     ⟨pulseCtrlStep_bounded 1 (by decide) (by decide),
      by decide⟩⟩⟩⟩

/-- 对称五点域 {-2,-1,0,1,2} 上同时具负线性与负秩协方差（经 f 严格序关系 f(1)<f(0)<f(2)<f(-1)<f(-2) 证得秩序列 (5,4,2,1,3)）而直取端点严格劣于内点最优与初值的见证。 -/
theorem negative_covariance_nonmonotone_endpoint_worse_witness :
    ∃ (f : Int → Int),
      ((-2) * f (-2) + (-1) * f (-1) + 0 * f 0 + 1 * f 1 + 2 * f 2 : Int) < 0 ∧
      ((-2) * 5 + (-1) * 4 + 0 * 2 + 1 * 1 + 2 * 3 : Int) < 0 ∧
      f 1 < f 0 ∧ f 0 < f 2 ∧ f 2 < f (-1) ∧ f (-1) < f (-2) :=
  ⟨fun x => if x = -2 then 10 else if x = -1 then 4 else if x = 0 then 1 else if x = 1 then 0 else 3,
   ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, by decide⟩⟩⟩⟩⟩⟩

/-- 过渡区按常权 1/2 算术平均混合两相异本构分支在双侧切换端点均阻断单值 C^0 全局截面（对照单位分解线性插值零跳变）的构造性见证。 -/
theorem constant_half_weight_blend_boundary_jump_witness :
    ∃ (bLeft bRight blendConst blendPoU : Int → Int),
      (∀ (x : Int), 2 * blendConst x = bLeft x + bRight x) ∧
      blendConst 0 + -(bLeft 0) ≠ 0 ∧
      bRight 1 + -(blendConst 1) ≠ 0 ∧
      ¬ (∃ (g : Int → Int), g 0 = bLeft 0 ∧ g 0 = blendConst 0) ∧
      ¬ (∃ (g : Int → Int), g 1 = bRight 1 ∧ g 1 = blendConst 1) ∧
      blendPoU 0 = bLeft 0 ∧ blendPoU 1 = bRight 1 :=
  ⟨fun _ => 2,
   fun _ => 8,
   fun _ => 5,
   fun x => (1 + -x) * 2 + x * 8,
   ⟨fun _ => rfl,
    ⟨by decide,
     ⟨by decide,
      ⟨fun ⟨_, h1, h2⟩ => (by decide : (2 : Int) ≠ 5) (Eq.trans (Eq.symm h1) h2),
       ⟨fun ⟨_, h1, h2⟩ => (by decide : (8 : Int) ≠ 5) (Eq.trans (Eq.symm h1) h2),
        ⟨by decide, by decide⟩⟩⟩⟩⟩⟩⟩

private noncomputable def witnessThreePtMass
    (w0 : Int) (w1 : Int) (w2 : Int) (E : CaeAxioms.Core.AbstractRegion Int) : Int :=
  @ite Int (E 0) (Classical.propDecidable (E 0)) w0 0 +
  @ite Int (E 1) (Classical.propDecidable (E 1)) w1 0 +
  @ite Int (E 2) (Classical.propDecidable (E 2)) w2 0

private theorem witnessThreePtMass_empty
    (w0 : Int) (w1 : Int) (w2 : Int) :
    witnessThreePtMass w0 w1 w2 (fun _ => False) = 0 := by
  unfold witnessThreePtMass
  simp

private theorem witnessThreePtMass_nonneg
    (w0 : Int) (w1 : Int) (w2 : Int)
    (hw0 : (0 : Int) ≤ w0) (hw1 : (0 : Int) ≤ w1) (hw2 : (0 : Int) ≤ w2)
    (E : CaeAxioms.Core.AbstractRegion Int) :
    (0 : Int) ≤ witnessThreePtMass w0 w1 w2 E := by
  unfold witnessThreePtMass
  have h0 : (0 : Int) ≤ @ite Int (E 0) (Classical.propDecidable (E 0)) w0 0 := by
    by_cases hp : E 0 <;> simp [hp, hw0]
  have h1 : (0 : Int) ≤ @ite Int (E 1) (Classical.propDecidable (E 1)) w1 0 := by
    by_cases hp : E 1 <;> simp [hp, hw1]
  have h2 : (0 : Int) ≤ @ite Int (E 2) (Classical.propDecidable (E 2)) w2 0 := by
    by_cases hp : E 2 <;> simp [hp, hw2]
  omega

private theorem witnessIndicator_disjoint
    (E1 : CaeAxioms.Core.AbstractRegion Int) (E2 : CaeAxioms.Core.AbstractRegion Int)
    (k : Int) (w : Int) (hDisj : CaeAxioms.Core.Disjoint Int E1 E2) :
    @ite Int (CaeAxioms.Core.DisjointUnion Int E1 E2 k)
        (Classical.propDecidable (CaeAxioms.Core.DisjointUnion Int E1 E2 k)) w 0 =
      @ite Int (E1 k) (Classical.propDecidable (E1 k)) w 0 +
      @ite Int (E2 k) (Classical.propDecidable (E2 k)) w 0 := by
  dsimp [CaeAxioms.Core.DisjointUnion]
  by_cases h1 : E1 k
  · have h2 : ¬ E2 k := hDisj k h1
    simp [h1, h2]
  · by_cases h2 : E2 k <;> simp [h1, h2]

private theorem witnessThreePtMass_disjoint_add
    (w0 : Int) (w1 : Int) (w2 : Int)
    (E1 : CaeAxioms.Core.AbstractRegion Int) (E2 : CaeAxioms.Core.AbstractRegion Int)
    (hDisj : CaeAxioms.Core.Disjoint Int E1 E2) :
    witnessThreePtMass w0 w1 w2 (CaeAxioms.Core.DisjointUnion Int E1 E2) =
      witnessThreePtMass w0 w1 w2 E1 + witnessThreePtMass w0 w1 w2 E2 := by
  unfold witnessThreePtMass
  rw [witnessIndicator_disjoint E1 E2 0 w0 hDisj,
      witnessIndicator_disjoint E1 E2 1 w1 hDisj,
      witnessIndicator_disjoint E1 E2 2 w2 hDisj]
  omega

/-- 粗拟合优度未拒绝的两非负离散有限正测度（百分数整标度总质量均为 100、核心区测度均为 80）在极端尾区风险严格分岔（0 对 5）且经边缘投影不可区分的构造性见证。 -/
theorem coarse_gof_nonrejection_hides_positive_tail_risk_witness :
    ∃ (S : CaeAxioms.Core.MarginalProjectionMeasureIndistinguishableSpec
          Int Int CaeAxioms.Core.intOrderedValueDomain (Int × Int)),
      S.lawA.meas (fun _ => True) = 100 ∧
      S.lawB.meas (fun _ => True) = 100 ∧
      S.lawA.meas (fun x => x = 0) = 80 ∧
      S.lawB.meas (fun x => x = 0) = 80 ∧
      S.lawA.meas S.targetEvent = 0 ∧
      0 < S.lawB.meas S.targetEvent ∧
      (∀ (pred : CaeAxioms.Core.AdditiveMeasureSpaceSpec Int Int CaeAxioms.Core.intOrderedValueDomain → Prop),
        CaeAxioms.Core.FactorsThrough
          (CaeAxioms.Core.AdditiveMeasureSpaceSpec Int Int CaeAxioms.Core.intOrderedValueDomain)
          (Int × Int) S.marginalProj pred →
        ¬ (∀ (L : CaeAxioms.Core.AdditiveMeasureSpaceSpec Int Int CaeAxioms.Core.intOrderedValueDomain),
            pred L ↔ L.meas S.targetEvent = S.lawA.meas S.targetEvent)) :=
  let law1 : CaeAxioms.Core.AdditiveMeasureSpaceSpec Int Int CaeAxioms.Core.intOrderedValueDomain := {
    meas := witnessThreePtMass 80 20 0
    empty_zero := witnessThreePtMass_empty 80 20 0
    nonneg := witnessThreePtMass_nonneg 80 20 0 (by decide) (by decide) (by decide)
    disjoint_add := witnessThreePtMass_disjoint_add 80 20 0
  }
  let law2 : CaeAxioms.Core.AdditiveMeasureSpaceSpec Int Int CaeAxioms.Core.intOrderedValueDomain := {
    meas := witnessThreePtMass 80 15 5
    empty_zero := witnessThreePtMass_empty 80 15 5
    nonneg := witnessThreePtMass_nonneg 80 15 5 (by decide) (by decide) (by decide)
    disjoint_add := witnessThreePtMass_disjoint_add 80 15 5
  }
  let S : CaeAxioms.Core.MarginalProjectionMeasureIndistinguishableSpec
      Int Int CaeAxioms.Core.intOrderedValueDomain (Int × Int) := {
    lawA := law1
    lawB := law2
    marginalProj := fun L => (L.meas (fun x => x = 0), L.meas (fun _ => True))
    targetEvent := fun x => x = 2
    same_marginal := by simp [law1, law2, witnessThreePtMass]
    distinct_target_meas := by simp [law1, law2, witnessThreePtMass]
  }
  have hDisj : CaeAxioms.Core.Disjoint Int S.targetEvent (fun x => x ≠ 2) :=
    fun _ h1 h2 => h2 h1
  ⟨S,
   ⟨by simp [S, law1, witnessThreePtMass],
    ⟨by simp [S, law2, witnessThreePtMass],
     ⟨by simp [S, law1, witnessThreePtMass],
      ⟨by simp [S, law2, witnessThreePtMass],
       ⟨by simp [S, law1, witnessThreePtMass],
        ⟨by simp [S, law2, witnessThreePtMass],
         fun pred hFac =>
           (CaeAxioms.Core.marginal_projection_measure_indistinguishable
             Int Int CaeAxioms.Core.intOrderedValueDomain (Int × Int)
             S (fun x => x ≠ 2) hDisj pred hFac).2.2⟩⟩⟩⟩⟩⟩⟩

/-- 同集调参在标定点 xCal=2 处获得零拟合残差（k=3, pred=6），而在外推工况 xVal=4 处确定性结构偏差 4 击穿窄置信半宽 1 的构造性见证。 -/
theorem in_sample_tuned_resistance_and_bias_escape_witness :
    ∃ (model : Int → Int → Int) (truth : Int → Int) (k xCal xVal : Int)
      (B : CaeAxioms.Core.UnmeasuredBiasConfidenceEscapeSpec Int CaeAxioms.Core.intOrderedIntegralDomain),
      xCal ≠ xVal ∧
      model k xCal = 6 ∧
      model k xCal + -(truth xCal) = 0 ∧
      B.qModel = model k xVal ∧
      B.qEst = model k xVal ∧
      B.sysBias = 4 ∧
      B.qTrue = truth xVal ∧
      B.halfWidth = 1 ∧
      ¬ CaeAxioms.Core.intOrderedValueDomain.le B.qTrue
          (CaeAxioms.Core.intIntegralDomain.add B.qEst B.halfWidth) :=
  let model : Int → Int → Int := fun k x => k * x
  let truth : Int → Int := fun x => 3 * x + (x + -2) * (x + -2)
  let B : CaeAxioms.Core.UnmeasuredBiasConfidenceEscapeSpec Int CaeAxioms.Core.intOrderedIntegralDomain := {
    qModel := 12
    qEst := 12
    sysBias := 4
    qTrue := 16
    halfWidth := 1
    ciLower := 11
    ciUpper := 13
    halfwidth_nonneg := by decide
    ci_lower_def := rfl
    ci_upper_def := rfl
    model_in_nominal_ci := ⟨by decide, by decide⟩
    true_bias_decomp := rfl
    bias_exceeds_two_hw := by decide
  }
  ⟨model, truth, 3, 2, 4, B,
   ⟨by decide,
    ⟨by decide,
     ⟨by decide,
      ⟨rfl,
       ⟨rfl,
        ⟨rfl,
         ⟨rfl,
          ⟨rfl,
           (CaeAxioms.Core.unmeasured_bias_exceeding_halfwidth_escapes_confidence_interval
             Int CaeAxioms.Core.intOrderedIntegralDomain B).2.2.2⟩⟩⟩⟩⟩⟩⟩⟩⟩

/-- 斜向秩一各向异性张量截断非对角交叉项破坏零方向选择性及在同一零锥向量上正系数反比扣减导致负耗散的构造性见证。 -/
theorem oblique_rank_one_tensor_truncation_and_negative_inv_dissipation_witness :
    ∃ (u1 u2 a c : Int),
      0 < a ∧ 0 < c ∧
      (u1 + u2) * (u1 + u2) = 0 ∧
      u1 * u1 + u2 * u2 ≠ 0 ∧
      a * (u1 * u1 + u2 * u2) + -c < 0 :=
  ⟨1, -1, 1, 5, ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, by decide⟩⟩⟩⟩⟩

/-- 连续通量 q=4 乘间断权重（wL=1, wR=2）移入散度后，经 PiecewiseJumpPairingSpec 产生非零内界面伪跳变 -4 并破坏纯外边界守恒的构造性见证。 -/
theorem discontinuous_weight_inside_divergence_spurious_jump_witness :
    ∃ (wL wR q : Int)
      (P : CaeAxioms.Core.PiecewiseJumpPairingSpec Bool Int CaeAxioms.Core.intAdditiveCancelGroup),
      wL ≠ wR ∧ q ≠ 0 ∧ q + -q = 0 ∧
      P.rightTrace P.p1 = wL * q ∧
      P.leftTrace P.p2 = wR * q ∧
      CaeAxioms.Core.piecewiseInnerJump Bool Int CaeAxioms.Core.intAdditiveCancelGroup P = -4 ∧
      CaeAxioms.Core.piecewiseInnerJump Bool Int CaeAxioms.Core.intAdditiveCancelGroup P ≠ 0 ∧
      P.cellIntegral P.sub1 + P.cellIntegral P.sub2 =
        CaeAxioms.Core.piecewiseOuterBdry Bool Int CaeAxioms.Core.intAdditiveCancelGroup P +
        CaeAxioms.Core.piecewiseInnerJump Bool Int CaeAxioms.Core.intAdditiveCancelGroup P ∧
      P.cellIntegral P.sub1 + P.cellIntegral P.sub2 ≠
        CaeAxioms.Core.piecewiseOuterBdry Bool Int CaeAxioms.Core.intAdditiveCancelGroup P :=
  let P : CaeAxioms.Core.PiecewiseJumpPairingSpec Bool Int CaeAxioms.Core.intAdditiveCancelGroup := {
    sub1 := fun b => b = true
    sub2 := fun b => b = false
    p1 := true
    p2 := false
    p1_in := rfl
    p2_in := rfl
    disjoint_subs := fun _ h1 h2 => (by decide : true ≠ false) (Eq.trans (Eq.symm h1) h2)
    cellIntegral := fun _ => 0
    leftTrace := fun b => if b then 1 * 4 else 2 * 4
    rightTrace := fun b => if b then 1 * 4 else 2 * 4
    disjoint_integral_add := fun _ => rfl
    cell1_ftc := by decide
    cell2_ftc := by decide
  }
  ⟨1, 2, 4, P,
   ⟨by decide,
    ⟨by decide,
     ⟨by decide,
      ⟨rfl,
       ⟨rfl,
        ⟨by decide,
         ⟨by decide,
          ⟨(CaeAxioms.Core.piecewise_telescoping_jump_identity
             Bool Int CaeAxioms.Core.intAdditiveCancelGroup P).2,
           fun hEq =>
             (by decide : CaeAxioms.Core.piecewiseInnerJump Bool Int CaeAxioms.Core.intAdditiveCancelGroup P ≠ 0)
               ((CaeAxioms.Core.piecewise_pairing_equals_outer_iff_zero_jump
                 Bool Int CaeAxioms.Core.intAdditiveCancelGroup P).2.2.2.mp hEq)⟩⟩⟩⟩⟩⟩⟩⟩⟩

private def stencilD2 (u : Int → Int) (y : Int) : Int :=
  u (y + 1) + -(2 * u y) + u (y + -1)

private def shearDragOp (nu : Int) (rDrag : Int) (u : Int → Int) (y : Int) : Int :=
  rDrag * u y + -(nu * stencilD2 u y)

/-- 内部正黏性系数严格区分抛物剪切剖面与平顶剖面并兼容双侧壁面无滑移边值，而内部二阶黏性归零后两剖面残差坍缩同一值且与无滑移壁面不相容的构造性见证。 -/
theorem zero_interior_viscosity_loses_second_order_shear_witness :
    ∃ (uShear uPlug : Int → Int) (nuPos rDrag force : Int),
      0 < nuPos ∧ 0 < rDrag ∧ force ≠ 0 ∧
      uShear 0 = 0 ∧ uShear 2 = 0 ∧ uShear 1 = uPlug 1 ∧
      stencilD2 uShear 1 ≠ stencilD2 uPlug 1 ∧
      shearDragOp nuPos rDrag uShear 1 = force ∧
      shearDragOp nuPos rDrag uShear 1 ≠ shearDragOp nuPos rDrag uPlug 1 ∧
      shearDragOp 0 rDrag uShear 1 = shearDragOp 0 rDrag uPlug 1 ∧
      ¬ (∃ (uInv : Int → Int),
          (∀ (y : Int), shearDragOp 0 rDrag uInv y = force) ∧ uInv 0 = 0) :=
  ⟨fun y => y * (2 + -y),
   fun _ => 1,
   1, 2, 4,
   ⟨by decide,
    ⟨by decide,
     ⟨by decide,
      ⟨by decide,
       ⟨by decide,
        ⟨by decide,
         ⟨by decide,
          ⟨by decide,
           ⟨by decide,
            ⟨by decide,
             fun ⟨uInv, hEq, hWall⟩ => by
               have hAt0 := hEq 0
               unfold shearDragOp at hAt0
               rw [hWall] at hAt0
               omega⟩⟩⟩⟩⟩⟩⟩⟩⟩⟩⟩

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

/-- 大基准偏移使总量相对偏差压低至 1% 以下而净增量相对偏差精确达 100% 的见证。 -/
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

private noncomputable def twoHalfLineExtOf (R : CaeAxioms.Core.AbstractRegion Int) : Int :=
  @ite Int (R 0) (Classical.propDecidable (R 0)) 3 0 +
  @ite Int (R 1) (Classical.propDecidable (R 1)) 5 0

private def leftHalfLineReg :
    CaeAxioms.Core.PositiveVolumeRegion Int Int CaeAxioms.Core.intOrderedValueDomain := {
  inRegion := fun x => x ≤ 0
  samplePt := 0
  sample_in := by decide
  volOf := fun _ => 3
  vmin := 1
  vmin_pos := by decide
  vol_ge_vmin := by decide
}

private def rightHalfLineReg :
    CaeAxioms.Core.PositiveVolumeRegion Int Int CaeAxioms.Core.intOrderedValueDomain := {
  inRegion := fun x => 1 ≤ x
  samplePt := 1
  sample_in := by decide
  volOf := fun _ => 5
  vmin := 1
  vmin_pos := by decide
  vol_ge_vmin := by decide
}

private theorem halfLines_disjoint :
    CaeAxioms.Core.Disjoint Int leftHalfLineReg.inRegion rightHalfLineReg.inRegion :=
  fun x hL hR => by dsimp [leftHalfLineReg, rightHalfLineReg] at hL hR; omega

private theorem twoHalfLineExtOf_additive :
    twoHalfLineExtOf (CaeAxioms.Core.DisjointUnion Int leftHalfLineReg.inRegion rightHalfLineReg.inRegion) =
      CaeAxioms.Core.intAdditiveCancelGroup.add
        (twoHalfLineExtOf leftHalfLineReg.inRegion)
        (twoHalfLineExtOf rightHalfLineReg.inRegion) := by
  simp [twoHalfLineExtOf, leftHalfLineReg, rightHalfLineReg, CaeAxioms.Core.DisjointUnion]

/-- 等价守恒表征切换至已吸收压力功项的焓通量后，若重复叠加原压力功源项 dupSrc=3 将破坏 PartitionedAdditiveBalanceHyp 零外源并域广延量守恒的构造性见证。 -/
theorem double_counted_equivalence_source_term_breaks_conservation_witness :
    ∃ (B_exact B_double : CaeAxioms.Core.PartitionedAdditiveBalanceHyp
          Int Int CaeAxioms.Core.intOrderedValueDomain Int CaeAxioms.Core.intAdditiveCancelGroup)
      (eFlux pWork : Int),
      pWork ≠ 0 ∧
      B_exact.ifaceFlux = eFlux + pWork ∧
      B_double.ifaceFlux = eFlux + pWork ∧
      B_exact.extSupply1 = 0 ∧
      B_double.extSupply1 = pWork ∧
      B_exact.bal1 + B_exact.bal2 =
        B_exact.extOf (CaeAxioms.Core.DisjointUnion Int B_exact.reg1.inRegion B_exact.reg2.inRegion) ∧
      B_double.bal1 + B_double.bal2 ≠
        B_double.extOf (CaeAxioms.Core.DisjointUnion Int B_double.reg1.inRegion B_double.reg2.inRegion) :=
  let B_exact : CaeAxioms.Core.PartitionedAdditiveBalanceHyp
      Int Int CaeAxioms.Core.intOrderedValueDomain Int CaeAxioms.Core.intAdditiveCancelGroup := {
    reg1 := leftHalfLineReg
    reg2 := rightHalfLineReg
    disjoint_regs := halfLines_disjoint
    extOf := twoHalfLineExtOf
    extSupply1 := 0
    extSupply2 := 0
    ifaceFlux := 10
    bal1 := (twoHalfLineExtOf leftHalfLineReg.inRegion + 0) + 10
    bal2 := (twoHalfLineExtOf rightHalfLineReg.inRegion + 0) + -10
    additive := twoHalfLineExtOf_additive
    bal1_def := rfl
    bal2_def := rfl
  }
  let B_double : CaeAxioms.Core.PartitionedAdditiveBalanceHyp
      Int Int CaeAxioms.Core.intOrderedValueDomain Int CaeAxioms.Core.intAdditiveCancelGroup := {
    reg1 := leftHalfLineReg
    reg2 := rightHalfLineReg
    disjoint_regs := halfLines_disjoint
    extOf := twoHalfLineExtOf
    extSupply1 := 3
    extSupply2 := 0
    ifaceFlux := 10
    bal1 := (twoHalfLineExtOf leftHalfLineReg.inRegion + 3) + 10
    bal2 := (twoHalfLineExtOf rightHalfLineReg.inRegion + 0) + -10
    additive := twoHalfLineExtOf_additive
    bal1_def := rfl
    bal2_def := rfl
  }
  have hEx := (CaeAxioms.Core.adjacent_control_volume_flux_cancels
    Int Int CaeAxioms.Core.intOrderedValueDomain Int CaeAxioms.Core.intAdditiveCancelGroup B_exact).2.2.2
  have hDb := (CaeAxioms.Core.adjacent_control_volume_flux_cancels
    Int Int CaeAxioms.Core.intOrderedValueDomain Int CaeAxioms.Core.intAdditiveCancelGroup B_double).2.2.2
  ⟨B_exact, B_double, 7, 3,
   ⟨by decide,
    ⟨by decide,
     ⟨by decide,
      ⟨rfl,
       ⟨rfl,
        ⟨by dsimp [CaeAxioms.Core.intAdditiveCancelGroup, B_exact] at hEx ⊢; omega,
         fun hEq => by
           dsimp [CaeAxioms.Core.intAdditiveCancelGroup, B_double] at hDb hEq
           omega⟩⟩⟩⟩⟩⟩⟩

/-- 单向流态标定对称拟合律在正向工作点零误差而在反向分支严格失配的见证。 -/
theorem unidirectional_calibration_blind_to_reverse_branch_witness :
    ∃ (mFit mTrue : Int → Int),
      (∀ (q : Int), 0 ≤ q → mFit q = mTrue q) ∧
      mFit (-3) ≠ mTrue (-3) :=
  ⟨fun q => 2 * q, fun q => if 0 ≤ q then 2 * q else 5 * q,
   ⟨fun q hq => by simp [hq], by decide⟩⟩

/-- 非单点标定域与确认域交叠泄漏（¬ Disjoint calSet valSet）且确认观测写回通道改写多步诊断调度轨迹，同步证否独立盲测分离与零回灌轨迹不变性的见证。 -/
theorem validation_feedback_reconstruction_breaks_blind_separation_witness :
    ∃ (evolve : Int → Int) (stepFeedback : Bool → Int → Int)
      (s0 : Int) (calSet valSet : Int → Prop),
      calSet (-1) ∧ ¬ valSet (-1) ∧
      valSet 1 ∧ ¬ calSet 1 ∧
      ¬ CaeAxioms.Core.Disjoint Int calSet valSet ∧
      stepFeedback true s0 ≠ evolve s0 ∧
      List.foldl (fun st emit => stepFeedback emit st) s0 [true, true] ≠
      List.foldl (fun st emit => stepFeedback emit st) s0 [false, false] :=
  ⟨fun s => 2 * s,
   fun emit s => if emit then 2 * s + 1 else 2 * s,
   1,
   fun q => q ≤ 0,
   fun q => 0 ≤ q,
   ⟨by decide,
    ⟨by decide,
     ⟨by decide,
      ⟨by decide,
       ⟨fun hDisj => hDisj 0 (by decide) (by decide),
        ⟨by decide, by decide⟩⟩⟩⟩⟩⟩⟩

private def pdvStepWork (s0 : Int × Int) (s1 : Int × Int) : Int :=
  s0.1 * (s1.2 + -s0.2)

/-- 二维状态空间非恰当微分功形式 p·dv 沿同一初末态 (0,0) → (1,1) 的两条相异折线路径积分结果相异（0 ≠ 1），证否脱离平衡路径无条件存在单值态函数势的构造性见证。 -/
theorem non_exact_path_integral_breaks_state_function_witness :
    ∃ (sStart sMid1 sMid2 sEnd : Int × Int),
      sMid1 ≠ sMid2 ∧
      pdvStepWork sStart sMid1 + pdvStepWork sMid1 sEnd ≠
        pdvStepWork sStart sMid2 + pdvStepWork sMid2 sEnd ∧
      ¬ (∃ (phi : Int × Int → Int),
          phi sEnd + -(phi sStart) = pdvStepWork sStart sMid1 + pdvStepWork sMid1 sEnd ∧
          phi sEnd + -(phi sStart) = pdvStepWork sStart sMid2 + pdvStepWork sMid2 sEnd) :=
  ⟨(0, 0), (0, 1), (1, 0), (1, 1),
   ⟨by decide,
    ⟨by decide,
     fun ⟨_, h1, h2⟩ =>
       (by decide : pdvStepWork (0, 0) (0, 1) + pdvStepWork (0, 1) (1, 1) ≠
                    pdvStepWork (0, 0) (1, 0) + pdvStepWork (1, 0) (1, 1))
         (Eq.trans (Eq.symm h1) h2)⟩⟩⟩

/-- 无本构开放端口控制体守恒律（非零广延量 3 与 5，并域 8）经 plugOpenFluxPort 插入两条相异本构闭合律后同时满足相邻控制体通量精确对消与并域守恒，证否守恒律自行闭合控制方程的见证。 -/
theorem two_distinct_closures_same_balance_witness :
    ∃ (flux1 flux2 : Int → Int) (u : Int)
      (B1 B2 : CaeAxioms.Core.PartitionedAdditiveBalanceHyp Int Int CaeAxioms.Core.intOrderedValueDomain Int CaeAxioms.Core.intAdditiveCancelGroup),
      B1.extOf B1.reg1.inRegion = 3 ∧
      B1.extOf B1.reg2.inRegion = 5 ∧
      B1.ifaceFlux = flux1 u ∧
      B2.ifaceFlux = flux2 u ∧
      B1.bal1 + B1.bal2 = B1.extOf (CaeAxioms.Core.DisjointUnion Int B1.reg1.inRegion B1.reg2.inRegion) ∧
      B2.bal1 + B2.bal2 = B2.extOf (CaeAxioms.Core.DisjointUnion Int B2.reg1.inRegion B2.reg2.inRegion) ∧
      B1.ifaceFlux ≠ B2.ifaceFlux :=
  let r1 := leftHalfLineReg
  let r2 := rightHalfLineReg
  let f1 : Int → Int := fun x => 2 * x
  let f2 : Int → Int := fun x => 5 * x
  let B1 := CaeAxioms.Core.plugOpenFluxPort Int Int Int CaeAxioms.Core.intOrderedValueDomain Int CaeAxioms.Core.intAdditiveCancelGroup r1 r2 halfLines_disjoint twoHalfLineExtOf twoHalfLineExtOf_additive f1 1
  let B2 := CaeAxioms.Core.plugOpenFluxPort Int Int Int CaeAxioms.Core.intOrderedValueDomain Int CaeAxioms.Core.intAdditiveCancelGroup r1 r2 halfLines_disjoint twoHalfLineExtOf twoHalfLineExtOf_additive f2 1
  ⟨f1, f2, 1, B1, B2,
   ⟨by dsimp [B1, CaeAxioms.Core.plugOpenFluxPort, r1, leftHalfLineReg]; simp [twoHalfLineExtOf],
    ⟨by dsimp [B1, CaeAxioms.Core.plugOpenFluxPort, r2, rightHalfLineReg]; simp [twoHalfLineExtOf],
     ⟨rfl,
      ⟨rfl,
       ⟨(CaeAxioms.Core.open_port_flux_insertion_conserves Int Int Int CaeAxioms.Core.intOrderedValueDomain Int CaeAxioms.Core.intAdditiveCancelGroup r1 r2 halfLines_disjoint twoHalfLineExtOf twoHalfLineExtOf_additive f1 1).2,
        ⟨(CaeAxioms.Core.open_port_flux_insertion_conserves Int Int Int CaeAxioms.Core.intOrderedValueDomain Int CaeAxioms.Core.intAdditiveCancelGroup r1 r2 halfLines_disjoint twoHalfLineExtOf twoHalfLineExtOf_additive f2 1).2,
         (by decide : (2 * 1 : Int) ≠ 5 * 1)⟩⟩⟩⟩⟩⟩⟩

private def burgersQuadFlux (u : Int) : Int :=
  u * u

private def burgersScaledEntropy (u : Int) : Int :=
  3 * u * u

private def burgersScaledEntropyFlux (u : Int) : Int :=
  4 * u * u * u

/-- 运动无黏 Burgers 通量跃度平衡（波速 s = 4，MovingSingularSurfaceFluxJumpHyp 与 singular_surface_flux_jump_identity）同时容纳非零通量跃度的压缩激波支 (3, 1)（跃度 -8）与膨胀弱解支 (1, 3)（跃度 +8），而运动间断凸熵产生率严格选出压缩支（+8 > 0）并排斥膨胀支（-8 < 0）的构造性见证。 -/
theorem inviscid_multivalued_weak_solution_selection_witness :
    ∃ (shockSpeed uL1 uR1 uL2 uR2 : Int)
      (J1 J2 : CaeAxioms.Core.MovingSingularSurfaceFluxJumpHyp Int CaeAxioms.Core.intAdditiveCancelGroup),
      0 < shockSpeed ∧
      (uL1, uR1) ≠ (uL2, uR2) ∧
      J1.normalFluxJump ≠ 0 ∧ J2.normalFluxJump ≠ 0 ∧
      J1.normalFluxJump ≠ J2.normalFluxJump ∧
      J1.normalFluxJump = burgersQuadFlux uR1 + -(burgersQuadFlux uL1) ∧
      J2.normalFluxJump = burgersQuadFlux uR2 + -(burgersQuadFlux uL2) ∧
      J1.normalSweepTerm = shockSpeed * (uR1 + -uL1) ∧
      J2.normalSweepTerm = shockSpeed * (uR2 + -uL2) ∧
      J1.surfaceSource = 0 ∧ J1.extJump = 0 ∧
      J2.surfaceSource = 0 ∧ J2.extJump = 0 ∧
      J1.normalFluxJump = CaeAxioms.Core.intAdditiveCancelGroup.add J1.normalSweepTerm J1.extJump ∧
      J2.normalFluxJump = CaeAxioms.Core.intAdditiveCancelGroup.add J2.normalSweepTerm J2.extJump ∧
      0 < (burgersScaledEntropyFlux uL1 + -(burgersScaledEntropyFlux uR1)) +
          -(shockSpeed * (burgersScaledEntropy uL1 + -(burgersScaledEntropy uR1))) ∧
      (burgersScaledEntropyFlux uL2 + -(burgersScaledEntropyFlux uR2)) +
          -(shockSpeed * (burgersScaledEntropy uL2 + -(burgersScaledEntropy uR2))) < 0 :=
  let J1 : CaeAxioms.Core.MovingSingularSurfaceFluxJumpHyp Int CaeAxioms.Core.intAdditiveCancelGroup := {
    extJump := 0
    normalSweepTerm := -8
    normalFluxJump := -8
    surfaceSource := 0
    singular_surface_balance := by decide
  }
  let J2 : CaeAxioms.Core.MovingSingularSurfaceFluxJumpHyp Int CaeAxioms.Core.intAdditiveCancelGroup := {
    extJump := 0
    normalSweepTerm := 8
    normalFluxJump := 8
    surfaceSource := 0
    singular_surface_balance := by decide
  }
  let hId1 := (CaeAxioms.Core.singular_surface_flux_jump_identity Int CaeAxioms.Core.intAdditiveCancelGroup J1).1 rfl
  let hId2 := (CaeAxioms.Core.singular_surface_flux_jump_identity Int CaeAxioms.Core.intAdditiveCancelGroup J2).1 rfl
  ⟨4, 3, 1, 1, 3, J1, J2,
   ⟨by decide,
    ⟨by decide,
     ⟨by decide, ⟨by decide,
      ⟨by decide,
       ⟨by decide,
        ⟨by decide,
         ⟨by decide,
          ⟨by decide,
           ⟨rfl, ⟨rfl, ⟨rfl, ⟨rfl, ⟨hId1, ⟨hId2, ⟨by decide, by decide⟩⟩⟩⟩⟩⟩⟩⟩⟩⟩⟩⟩⟩⟩⟩⟩⟩

-- =====================================================================
-- 十四扇区四环三级防倒灌扩展见证：凸性与保正、子空间伴随、实松弛流形、双支线统计热力学、全周期成本、时空混沌与度规拉回
-- =====================================================================

private def threeNodeQuadScaled (num : Int) (den : Int) : Int :=
  90 * num * num + (-90) * num * den + 13 * den * den

/-- 晚绑定求积载体见证：二次多项式 x^2 - x + 13/90 在 [-1, 1] 三个辛普森节点（193/90、13/90、13/90）与精确单元均值（43/90）全正，但在内点 x = 1/3 取 -7/90 < 0、中点 x = 1/2 取 -19/180 < 0。 -/
theorem three_node_positive_quadratic_interior_negative_witness :
    0 < threeNodeQuadScaled (-1) 1 ∧
    0 < threeNodeQuadScaled 0 1 ∧
    0 < threeNodeQuadScaled 1 1 ∧
    threeNodeQuadScaled (-1) 1 + 4 * threeNodeQuadScaled 0 1 + threeNodeQuadScaled 1 1 = 6 * 43 ∧
    0 < (43 : Int) ∧
    threeNodeQuadScaled 1 3 = (-7) * 9 ∧
    threeNodeQuadScaled 1 3 < 0 ∧
    threeNodeQuadScaled 1 2 = (-19) * 2 ∧
    threeNodeQuadScaled 1 2 < 0 :=
  ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, by decide⟩⟩⟩⟩⟩⟩⟩⟩

private def pulledBackQuadScaled (num : Int) (den : Int) : Int :=
  86 * (2 * num + -den) * (2 * num + -den)

private theorem pullback_convex_identity (num : Int) (den : Int) :
    45 * pulledBackQuadScaled num den =
      15 * (602 * den * den) + 172 * (threeNodeQuadScaled num den + -(43 * den * den)) := by
  unfold pulledBackQuadScaled threeNodeQuadScaled
  have hL :
      45 * (86 * (2 * num + -den) * (2 * num + -den)) =
        15480 * (num * num) + (-15480) * (num * den) + 3870 * (den * den) := by
    have hSq : (2 * num + -den) * (2 * num + -den) =
        4 * (num * num) + (-4) * (num * den) + den * den := by
      rw [Int.add_mul, Int.mul_add, Int.mul_add]
      have h1 : (2 * num) * (2 * num) = 4 * (num * num) := by
        rw [Int.mul_assoc, Int.mul_left_comm num 2 num, ← Int.mul_assoc]; rfl
      have h2 : (2 * num) * (-den) = -(2 * (num * den)) := by
        rw [Int.mul_neg, Int.mul_assoc]
      have h3 : (-den) * (2 * num) = -(2 * (num * den)) := by
        rw [Int.neg_mul, Int.mul_comm den (2 * num), Int.mul_assoc]
      have h4 : (-den) * (-den) = den * den := Int.neg_mul_neg den den
      have h5 : (-4) * (num * den) = -(4 * (num * den)) := Int.neg_mul 4 (num * den)
      rw [h1, h2, h3, h4, h5]
      omega
    have hAssoc : 45 * (86 * (2 * num + -den) * (2 * num + -den)) =
        3870 * ((2 * num + -den) * (2 * num + -den)) := by
      rw [Int.mul_assoc 86 (2 * num + -den) (2 * num + -den), ← Int.mul_assoc 45 86]; rfl
    rw [hAssoc, hSq, Int.mul_add, Int.mul_add]
    have ha : 3870 * (4 * (num * num)) = 15480 * (num * num) := by rw [← Int.mul_assoc]; rfl
    have hb : 3870 * ((-4) * (num * den)) = (-15480) * (num * den) := by rw [← Int.mul_assoc]; rfl
    rw [ha, hb]
  have hR :
      15 * (602 * den * den) + 172 * (90 * num * num + (-90) * num * den + 13 * den * den + -(43 * den * den)) =
        15480 * (num * num) + (-15480) * (num * den) + 3870 * (den * den) := by
    have hA1 : 15 * (602 * den * den) = 9030 * (den * den) := by
      rw [Int.mul_assoc 602 den den, ← Int.mul_assoc 15 602]; rfl
    have hA2 : 90 * num * num = 90 * (num * num) := Int.mul_assoc 90 num num
    have hA3 : (-90) * num * den = (-90) * (num * den) := Int.mul_assoc (-90) num den
    have hA4 : 13 * den * den = 13 * (den * den) := Int.mul_assoc 13 den den
    have hA5 : 43 * den * den = 43 * (den * den) := Int.mul_assoc 43 den den
    rw [hA1, hA2, hA3, hA4, hA5]
    rw [Int.mul_add, Int.mul_add, Int.mul_add, Int.mul_neg]
    have hb1 : 172 * (90 * (num * num)) = 15480 * (num * num) := by rw [← Int.mul_assoc]; rfl
    have hb2 : 172 * ((-90) * (num * den)) = (-15480) * (num * den) := by rw [← Int.mul_assoc]; rfl
    have hb3 : 172 * (13 * (den * den)) = 2236 * (den * den) := by rw [← Int.mul_assoc]; rfl
    have hb4 : 172 * (43 * (den * den)) = 7396 * (den * den) := by rw [← Int.mul_assoc]; rfl
    rw [hb1, hb2, hb3, hb4]
    omega
  rw [hL, hR]

/-- 晚绑定求积载体正面见证：对上述内点取负二次多项式施加凸包拉回因子 86/105 ∈ (0, 1)，得到任意有理点全域非负多项式 q(x) = (86/105)(x - 1/2)^2，精确保持单元均值 43/90 且在 x = 1/3 处严格为正。 -/
theorem dyadic_convex_hull_mean_preserving_positivity_pullback_witness :
    0 < (86 : Int) ∧ (86 : Int) < 105 ∧
    (∀ (num : Int) (den : Int),
      45 * pulledBackQuadScaled num den =
        15 * (602 * den * den) + 172 * (threeNodeQuadScaled num den + -(43 * den * den))) ∧
    (∀ (num : Int) (den : Int), (0 : Int) ≤ pulledBackQuadScaled num den) ∧
    90 * (pulledBackQuadScaled (-1) 1 + 4 * pulledBackQuadScaled 0 1 + pulledBackQuadScaled 1 1) =
      (6 * 420) * 43 ∧
    0 < pulledBackQuadScaled 1 3 :=
  ⟨by decide,
   ⟨by decide,
    ⟨pullback_convex_identity,
     ⟨fun num den => by
        unfold pulledBackQuadScaled
        rw [Int.mul_assoc 86 (2 * num + -den) (2 * num + -den)]
        exact Int.mul_nonneg (by decide) (int_sq_nonneg_w (2 * num + -den)),
      ⟨by decide, by decide⟩⟩⟩⟩⟩

private def pow4Int (x : Int) : Int :=
  x * x * x * x

private theorem quartic_jensen_gap_identity (a : Int) (b : Int) :
    8 * (pow4Int a + pow4Int b) + -(pow4Int (a + b)) =
      ((a + -b) * (a + -b)) * (5 * ((a + b) * (a + b)) + 2 * (a * a + b * b)) := by
  unfold pow4Int
  have h1 : (a + b) * (a + b) = a * a + 2 * (a * b) + b * b := by
    rw [Int.add_mul, Int.mul_add, Int.mul_add, Int.mul_comm b a]; omega
  have h2 : (a + -b) * (a + -b) = a * a + (-2) * (a * b) + b * b := by
    rw [Int.add_mul, Int.mul_add, Int.mul_add, Int.mul_neg, Int.neg_mul, Int.neg_mul_neg,
        Int.mul_comm b a, Int.neg_mul 2 (a * b)]
    omega
  have h3 : (a + b) * (a + b) * (a + b) * (a + b) =
      ((a + b) * (a + b)) * ((a + b) * (a + b)) := by
    rw [Int.mul_assoc ((a + b) * (a + b)) (a + b) (a + b)]
  have hA4 : a * a * a * a = (a * a) * (a * a) := Int.mul_assoc (a * a) a a
  have hB4 : b * b * b * b = (b * b) * (b * b) := Int.mul_assoc (b * b) b b
  have hAB2 : (a * b) * (a * b) = (a * a) * (b * b) := by
    rw [Int.mul_assoc a b (a * b), Int.mul_left_comm b a b, ← Int.mul_assoc a a (b * b)]
  have hA2AB : (a * a) * (a * b) = a * a * a * b := by
    rw [← Int.mul_assoc (a * a) a b]
  have hB2AB : (b * b) * (a * b) = a * b * b * b := by
    rw [Int.mul_comm (b * b) (a * b), ← Int.mul_assoc (a * b) b b]
  have hLHS :
      ((a + b) * (a + b)) * ((a + b) * (a + b)) =
        (a * a) * (a * a) + 4 * (a * a * a * b) + 6 * ((a * a) * (b * b)) +
        4 * (a * b * b * b) + (b * b) * (b * b) := by
    rw [h1]
    rw [Int.add_mul, Int.add_mul, Int.mul_add, Int.mul_add, Int.mul_add, Int.mul_add, Int.mul_add, Int.mul_add]
    have e1 : (a * a) * (2 * (a * b)) = 2 * (a * a * a * b) := by
      rw [Int.mul_left_comm (a * a) 2 (a * b), hA2AB]
    have e2 : (2 * (a * b)) * (a * a) = 2 * (a * a * a * b) := by
      rw [Int.mul_comm (2 * (a * b)) (a * a), e1]
    have e3 : (2 * (a * b)) * (2 * (a * b)) = 4 * ((a * a) * (b * b)) := by
      rw [Int.mul_assoc 2 (a * b) (2 * (a * b)), Int.mul_left_comm (a * b) 2 (a * b),
          ← Int.mul_assoc 2 2 ((a * b) * (a * b)), hAB2]
      rfl
    have e4 : (2 * (a * b)) * (b * b) = 2 * (a * b * b * b) := by
      rw [Int.mul_assoc 2 (a * b) (b * b), Int.mul_comm (a * b) (b * b), hB2AB]
    have e5 : (b * b) * (2 * (a * b)) = 2 * (a * b * b * b) := by
      rw [Int.mul_comm (b * b) (2 * (a * b)), e4]
    have e6 : (b * b) * (a * a) = (a * a) * (b * b) := Int.mul_comm (b * b) (a * a)
    rw [e1, e2, e3, e4, e5, e6]
    omega
  have hMid : 5 * ((a + b) * (a + b)) + 2 * (a * a + b * b) =
      7 * (a * a) + 10 * (a * b) + 7 * (b * b) := by
    rw [h1, Int.mul_add, Int.mul_add, Int.mul_add]
    have m1 : 5 * (2 * (a * b)) = 10 * (a * b) := by rw [← Int.mul_assoc]; rfl
    rw [m1]
    omega
  have hRHS :
      ((a + -b) * (a + -b)) * (5 * ((a + b) * (a + b)) + 2 * (a * a + b * b)) =
        7 * ((a * a) * (a * a)) + (-4) * (a * a * a * b) + (-6) * ((a * a) * (b * b)) +
        (-4) * (a * b * b * b) + 7 * ((b * b) * (b * b)) := by
    rw [h2, hMid]
    rw [Int.add_mul, Int.add_mul, Int.mul_add, Int.mul_add, Int.mul_add, Int.mul_add, Int.mul_add, Int.mul_add]
    have r1 : (a * a) * (7 * (a * a)) = 7 * ((a * a) * (a * a)) := Int.mul_left_comm (a * a) 7 (a * a)
    have r2 : (a * a) * (10 * (a * b)) = 10 * (a * a * a * b) := by
      rw [Int.mul_left_comm (a * a) 10 (a * b), hA2AB]
    have r3 : (a * a) * (7 * (b * b)) = 7 * ((a * a) * (b * b)) := Int.mul_left_comm (a * a) 7 (b * b)
    have r4 : ((-2) * (a * b)) * (7 * (a * a)) = (-14) * (a * a * a * b) := by
      rw [Int.mul_assoc (-2) (a * b) (7 * (a * a)), Int.mul_left_comm (a * b) 7 (a * a),
          ← Int.mul_assoc (-2) 7, Int.mul_comm (a * b) (a * a), hA2AB]; rfl
    have r5 : ((-2) * (a * b)) * (10 * (a * b)) = (-20) * ((a * a) * (b * b)) := by
      rw [Int.mul_assoc (-2) (a * b) (10 * (a * b)), Int.mul_left_comm (a * b) 10 (a * b),
          ← Int.mul_assoc (-2) 10, hAB2]; rfl
    have r6 : ((-2) * (a * b)) * (7 * (b * b)) = (-14) * (a * b * b * b) := by
      rw [Int.mul_assoc (-2) (a * b) (7 * (b * b)), Int.mul_left_comm (a * b) 7 (b * b),
          ← Int.mul_assoc (-2) 7, Int.mul_comm (a * b) (b * b), hB2AB]; rfl
    have r7 : (b * b) * (7 * (a * a)) = 7 * ((a * a) * (b * b)) := by
      rw [Int.mul_left_comm (b * b) 7 (a * a), Int.mul_comm (b * b) (a * a)]
    have r8 : (b * b) * (10 * (a * b)) = 10 * (a * b * b * b) := by
      rw [Int.mul_left_comm (b * b) 10 (a * b), hB2AB]
    have r9 : (b * b) * (7 * (b * b)) = 7 * ((b * b) * (b * b)) := Int.mul_left_comm (b * b) 7 (b * b)
    have n1 : (-4) * (a * a * a * b) = -(4 * (a * a * a * b)) := Int.neg_mul 4 _
    have n2 : (-6) * ((a * a) * (b * b)) = -(6 * ((a * a) * (b * b))) := Int.neg_mul 6 _
    have n3 : (-4) * (a * b * b * b) = -(4 * (a * b * b * b)) := Int.neg_mul 4 _
    have n4 : (-14) * (a * a * a * b) = -(14 * (a * a * a * b)) := Int.neg_mul 14 _
    have n5 : (-20) * ((a * a) * (b * b)) = -(20 * ((a * a) * (b * b))) := Int.neg_mul 20 _
    have n6 : (-14) * (a * b * b * b) = -(14 * (a * b * b * b)) := Int.neg_mul 14 _
    rw [r1, r2, r3, r4, r5, r6, r7, r8, r9, n1, n2, n3, n4, n5, n6]
    omega
  rw [h3, hA4, hB4, hLHS, hRHS]
  have m1 : (-4) * (a * a * a * b) = -(4 * (a * a * a * b)) := Int.neg_mul 4 _
  have m2 : (-6) * ((a * a) * (b * b)) = -(6 * ((a * a) * (b * b))) := Int.neg_mul 6 _
  have m3 : (-4) * (a * b * b * b) = -(4 * (a * b * b * b)) := Int.neg_mul 4 _
  rw [m1, m2, m3]
  omega

/-- 参数流形与凸分析见证：四次严格凸状态势对任意相异双亚网格值恒满足精确正割线恒等式与严格 Jensen 间隙，且双状态 (1, 3) 均值直接代入低估真实均值达 +25（16 < 41）。 -/
theorem quartic_convex_subgrid_secant_positive_bias_witness :
    (∀ (a : Int) (b : Int), a ≠ b →
      8 * (pow4Int a + pow4Int b) + -(pow4Int (a + b)) =
        ((a + -b) * (a + -b)) * (5 * ((a + b) * (a + b)) + 2 * (a * a + b * b)) ∧
      pow4Int (a + b) < 8 * (pow4Int a + pow4Int b)) ∧
    pow4Int 2 = 16 ∧
    (pow4Int 1 + pow4Int 3) / 2 = 41 ∧
    (pow4Int 1 + pow4Int 3) / 2 + -(pow4Int 2) = 25 ∧
    0 < (25 : Int) :=
  ⟨fun a b hNe =>
     let hId := quartic_jensen_gap_identity a b
     let hDiffNe : a + -b ≠ 0 := fun h0 => hNe (by omega)
     let hDiffSqPos : (0 : Int) < (a + -b) * (a + -b) := int_sq_pos_of_ne_zero (a + -b) hDiffNe
     let hSumSqPos : (0 : Int) < 5 * ((a + b) * (a + b)) + 2 * (a * a + b * b) := by
       have hs1 : (0 : Int) ≤ (a + b) * (a + b) := int_sq_nonneg_w (a + b)
       have hs2 : (0 : Int) ≤ a * a := int_sq_nonneg_w a
       have hs3 : (0 : Int) ≤ b * b := int_sq_nonneg_w b
       by_cases ha0 : a = 0
       · have hbNe : b ≠ 0 := fun hb0 => hNe (Eq.trans ha0 (Eq.symm hb0))
         have hbPos : (0 : Int) < b * b := int_sq_pos_of_ne_zero b hbNe
         omega
       · have haPos : (0 : Int) < a * a := int_sq_pos_of_ne_zero a ha0
         omega
     let hProdPos : (0 : Int) < ((a + -b) * (a + -b)) * (5 * ((a + b) * (a + b)) + 2 * (a * a + b * b)) :=
       Int.mul_pos hDiffSqPos hSumSqPos
     ⟨hId, by omega⟩,
   ⟨by decide, ⟨by decide, ⟨by decide, by decide⟩⟩⟩⟩

/-- 微分几何见证：非零子域积分和 2 + 3 = 5 遗漏内部共享界面跳变 -4 时严格偏离整域外边界公式 9（耦合 SubdomainSharedInterfaceJumpOmissionSpec）。 -/
theorem subdomain_ibp_omitted_shared_interface_jump_witness :
    ∃ (S : CaeAxioms.Core.SubdomainSharedInterfaceJumpOmissionSpec Bool Int CaeAxioms.Core.intAdditiveCancelGroup),
      S.piecewise.cellIntegral S.piecewise.sub1 = 2 ∧
      S.piecewise.cellIntegral S.piecewise.sub2 = 3 ∧
      S.naiveReducedSum = 9 ∧
      CaeAxioms.Core.piecewiseInnerJump Bool Int CaeAxioms.Core.intAdditiveCancelGroup S.piecewise = -4 ∧
      S.piecewise.cellIntegral S.piecewise.sub1 + S.piecewise.cellIntegral S.piecewise.sub2 =
        S.naiveReducedSum + CaeAxioms.Core.piecewiseInnerJump Bool Int CaeAxioms.Core.intAdditiveCancelGroup S.piecewise ∧
      S.piecewise.cellIntegral S.piecewise.sub1 + S.piecewise.cellIntegral S.piecewise.sub2 ≠ S.naiveReducedSum :=
  let S : CaeAxioms.Core.SubdomainSharedInterfaceJumpOmissionSpec Bool Int CaeAxioms.Core.intAdditiveCancelGroup := {
    piecewise := {
      sub1 := fun b => b = true
      sub2 := fun b => b = false
      p1 := true
      p2 := false
      p1_in := rfl
      p2_in := rfl
      disjoint_subs := fun _ h1 h2 => (by decide : true ≠ false) (Eq.trans (Eq.symm h1) h2)
      cellIntegral := fun R =>
        @ite _ (R true) (Classical.propDecidable (R true)) 2 0 +
        @ite _ (R false) (Classical.propDecidable (R false)) 3 0
      leftTrace := fun b => if b then 0 else 6
      rightTrace := fun b => if b then 2 else 9
      disjoint_integral_add := by dsimp [CaeAxioms.Core.DisjointUnion, CaeAxioms.Core.intAdditiveCancelGroup]; simp
      cell1_ftc := by dsimp [CaeAxioms.Core.intAdditiveCancelGroup]; simp
      cell2_ftc := by dsimp [CaeAxioms.Core.intAdditiveCancelGroup]; simp
    }
    naiveReducedSum := 9
    naive_omits_jump := by decide
    shared_interface_jump_nonzero := by decide
  }
  let hThm := CaeAxioms.Core.subdomain_ibp_omitting_shared_interface_jump_mismatch Bool Int CaeAxioms.Core.intAdditiveCancelGroup S
  ⟨S, ⟨by dsimp [S]; simp, ⟨by dsimp [S]; simp, ⟨rfl, ⟨by decide, ⟨hThm.2.1, hThm.2.2.1⟩⟩⟩⟩⟩⟩

private def coupledAllModeFilter (s : Int × Int) : Int × Int :=
  (s.1 + -(s.2 / 2), s.2 / 2)

/-- 纯代数见证：耦合全模态步后滤波虽衰减高阶模态能量（3^2 < 6^2），却将高阶扰动泄漏入零阶守恒模态并产生 -3 守恒漂移。 -/
theorem coupled_all_mode_post_filter_breaks_zeroth_conservation_witness :
    ∃ (u : Int × Int),
      (coupledAllModeFilter u).2 * (coupledAllModeFilter u).2 < u.2 * u.2 ∧
      (coupledAllModeFilter u).1 = 1 ∧
      u.1 = 4 ∧
      (coupledAllModeFilter u).1 + -u.1 = -3 ∧
      (coupledAllModeFilter u).1 ≠ u.1 :=
  ⟨(4, 6), ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, by decide⟩⟩⟩⟩⟩

/-- 纯代数正面见证：零阶常数模态无滤波守恒与高阶核空间阻尼直和滤波（耦合 ZerothModeFilterDecouplingSpec）在全部离散状态上精确保持零阶均值守恒，同时严格耗散 (4, 6) 的高阶模态能量（9 < 36）。 -/
theorem dg_zeroth_mode_unfiltered_direct_sum_conservation_witness :
    ∃ (D : CaeAxioms.Core.ZerothModeFilterDecouplingSpec Int (Int × Int) Int CaeAxioms.Core.intAdditiveCancelGroup),
      (∀ (u : Int × Int),
        D.proj.proj (D.filterOp u) = D.proj.proj u ∧
        D.modePair (D.filterOp u) = D.modePair u ∧
        D.proj.proj (D.highMode u) = D.proj.zero) ∧
      D.modePair (D.filterOp (4, 6)) = 4 ∧
      (D.filterOp (4, 6)).2 * (D.filterOp (4, 6)).2 < (4, 6).2 * (4, 6).2 :=
  let D : CaeAxioms.Core.ZerothModeFilterDecouplingSpec Int (Int × Int) Int CaeAxioms.Core.intAdditiveCancelGroup := {
    proj := {
      zero := (0, 0)
      add := fun p q => (p.1 + q.1, p.2 + q.2)
      smul := fun c p => (c * p.1, c * p.2)
      proj := fun p => (p.1, 0)
      add_zero := fun p => by
        cases p with | mk a b =>
        dsimp
        rw [Int.add_zero a, Int.add_zero b]
      idem := fun _ => rfl
      proj_add := fun _ _ => rfl
      proj_smul := fun c v => by dsimp; rw [Int.mul_zero c]
    }
    highMode := fun p => (0, p.2)
    highDamp := fun w => (w.1, w.2 / 2)
    filterOp := fun p => (p.1, p.2 / 2)
    modePair := fun p => p.1
    decomp_law := fun p => by
      cases p with | mk a b =>
      dsimp
      rw [Int.add_zero a, Int.zero_add b]
    high_kernel := fun _ => rfl
    high_damp_preserves_kernel := fun w hw => by
      have h1 : w.1 = 0 := congrArg Prod.fst hw
      dsimp; rw [h1]
    filter_direct_sum := fun p => by
      dsimp
      rw [Int.add_zero p.1, Int.zero_add (p.2 / 2)]
    modePair_add := fun _ _ => rfl
    modePair_kernel_zero := fun w hw => congrArg Prod.fst hw
  }
  ⟨D,
   ⟨fun u => CaeAxioms.Core.zeroth_mode_unfiltered_conservation_direct_sum
               Int (Int × Int) Int CaeAxioms.Core.intAdditiveCancelGroup D u,
    ⟨by decide, by decide⟩⟩⟩

private def recNonAdjointGrad (p : Int × Int) : Int × Int :=
  (p.2 + -p.1, 0)

/-- 纯代数见证：二节点周期环上分部求和梯度与负散度对无散速度场 (2, 2) 保持精确零做功（耦合 SummationByPartsAdjointSpec），而单侧非伴随重构梯度在同一无散速度场上产生非零虚假压力做功 +8。 -/
theorem nonadjoint_reconstructed_grad_div_spurious_work_vs_sbp_witness :
    ∃ (S : CaeAxioms.Core.SummationByPartsAdjointSpec (Int × Int) (Int × Int) Int CaeAxioms.Core.intAdditiveCancelGroup)
      (p : Int × Int) (u : Int × Int),
      S.bdryPair p u = 0 ∧
      S.divOp u = S.zeroScalar ∧
      S.vecPair (S.gradOp p) u = 0 ∧
      S.vecPair (recNonAdjointGrad p) u = 8 ∧
      S.vecPair (recNonAdjointGrad p) u ≠ 0 :=
  let S : CaeAxioms.Core.SummationByPartsAdjointSpec (Int × Int) (Int × Int) Int CaeAxioms.Core.intAdditiveCancelGroup := {
    zeroScalar := (0, 0)
    gradOp := fun p => (p.2 + -p.1, p.1 + -p.2)
    divOp := fun u => (u.1 + -u.2, u.2 + -u.1)
    vecPair := fun v u => v.1 * u.1 + v.2 * u.2
    scalarPair := fun p q => p.1 * q.1 + p.2 * q.2
    bdryPair := fun _ _ => 0
    sbp_identity := fun p u => by
      dsimp [CaeAxioms.Core.intAdditiveCancelGroup]
      rw [Int.add_mul, Int.add_mul, Int.mul_add, Int.mul_add,
          Int.neg_mul, Int.neg_mul, Int.mul_neg, Int.mul_neg]
      have c1 : p.2 * u.1 = u.1 * p.2 := Int.mul_comm p.2 u.1
      have c2 : p.1 * u.2 = u.2 * p.1 := Int.mul_comm p.1 u.2
      omega
    scalar_pair_zero_right := fun p => by
      dsimp [CaeAxioms.Core.intAdditiveCancelGroup]
      rw [Int.mul_zero p.1, Int.mul_zero p.2]
      rfl
  }
  let p0 : Int × Int := (1, 5)
  let u0 : Int × Int := (2, 2)
  let hSbp := CaeAxioms.Core.sbp_grad_neg_div_adjoint_preserves_work
    (Int × Int) (Int × Int) Int CaeAxioms.Core.intAdditiveCancelGroup S p0 u0 rfl
  ⟨S, p0, u0, ⟨rfl, ⟨by decide, ⟨hSbp.2 (by decide), ⟨by decide, by decide⟩⟩⟩⟩⟩

private def parabolaObj (p : Int × Int) : Int :=
  p.1 + 10 * p.2

private def euclidSqDistFrom30 (x : Int) : Int :=
  (x + -3) * (x + -3) + (x * x) * (x * x)

private theorem parabola_proj_gap_identity (x : Int) :
    euclidSqDistFrom30 x + -5 = ((x + -1) * (x + -1)) * ((x + 1) * (x + 1) + 3) := by
  unfold euclidSqDistFrom30
  have h1 : (x + -3) * (x + -3) = x * x + (-6) * x + 9 := by
    rw [Int.add_mul, Int.mul_add, Int.mul_add, Int.mul_neg, Int.neg_mul, Int.neg_mul_neg,
        Int.mul_comm 3 x, Int.neg_mul 6 x]
    omega
  have h2 : (x + -1) * (x + -1) = x * x + (-2) * x + 1 := by
    rw [Int.add_mul, Int.mul_add, Int.mul_add, Int.mul_neg, Int.neg_mul, Int.neg_mul_neg,
        Int.mul_comm 1 x, Int.neg_mul 2 x]
    omega
  have h3 : (x + 1) * (x + 1) + 3 = x * x + 2 * x + 4 := by
    rw [Int.add_mul, Int.mul_add, Int.mul_add, Int.mul_comm 1 x]; omega
  rw [h1, h2, h3]
  rw [Int.add_mul, Int.add_mul, Int.mul_add, Int.mul_add, Int.mul_add, Int.mul_add, Int.mul_add, Int.mul_add]
  have t1 : (x * x) * (2 * x) = 2 * (x * x * x) := by rw [Int.mul_left_comm (x * x) 2 x]
  have t2 : (x * x) * 4 = 4 * (x * x) := Int.mul_comm (x * x) 4
  have t3 : ((-2) * x) * (x * x) = (-2) * (x * x * x) := by
    rw [Int.mul_assoc (-2) x (x * x), ← Int.mul_assoc x x x]
  have t4 : ((-2) * x) * (2 * x) = (-4) * (x * x) := by
    rw [Int.mul_assoc (-2) x (2 * x), Int.mul_left_comm x 2 x, ← Int.mul_assoc (-2) 2]; rfl
  have t5 : ((-2) * x) * 4 = (-8) * x := by
    rw [Int.mul_comm ((-2) * x) 4, ← Int.mul_assoc 4 (-2) x]; rfl
  have t6 : 1 * (x * x) = x * x := Int.one_mul _
  have t7 : 1 * (2 * x) = 2 * x := Int.one_mul _
  have n1 : (-6) * x = -(6 * x) := Int.neg_mul 6 x
  have n2 : (-2) * (x * x * x) = -(2 * (x * x * x)) := Int.neg_mul 2 _
  have n3 : (-4) * (x * x) = -(4 * (x * x)) := Int.neg_mul 4 _
  have n4 : (-8) * x = -(8 * x) := Int.neg_mul 8 x
  rw [t1, t2, t3, t4, t5, t6, t7, n1, n2, n3, n4]
  omega

/-- 参数流形见证：抛物线弯曲边界 y = x^2 上严格下降试探点 (3, 0)（目标 3 < 11）在全体实整数边界点上的唯一全局欧氏最近点投影仍退回非驻点 (1, 1)，而沿流形移至 (0, 0) 目标严格下降至 0 < 11。 -/
theorem anisotropic_curvature_euclid_proj_stall_witness :
    parabolaObj (3, 0) < parabolaObj (1, 1) ∧
    parabolaObj (0, 0) < parabolaObj (1, 1) ∧
    euclidSqDistFrom30 1 = 5 ∧
    (∀ (x : Int), x ≠ 1 → euclidSqDistFrom30 1 < euclidSqDistFrom30 x) :=
  ⟨by decide,
   ⟨by decide,
    ⟨by decide,
     fun x hNe => by
       have hId := parabola_proj_gap_identity x
       have hDiffNe : x + -1 ≠ 0 := fun h0 => hNe (by omega)
       have hSq1 : (0 : Int) < (x + -1) * (x + -1) := int_sq_pos_of_ne_zero (x + -1) hDiffNe
       have hSq2 : (0 : Int) ≤ (x + 1) * (x + 1) := int_sq_nonneg_w (x + 1)
       have hPos2 : (0 : Int) < (x + 1) * (x + 1) + 3 := by omega
       have hProd : (0 : Int) < ((x + -1) * (x + -1)) * ((x + 1) * (x + 1) + 3) :=
         Int.mul_pos hSq1 hPos2
       have hEq5 : euclidSqDistFrom30 1 = 5 := by decide
       omega⟩⟩⟩

private theorem witness_halfspace_distSq_decomp (x : Int) (y : Int) :
    (x + -11) * (x + -11) + (y + 8) * (y + 8) =
      82 + (x + -10) * (x + -10) + (y + -1) * (y + -1) + 2 * (9 * y + -x + 1) := by
  have hx1 : (x + -11) * (x + -11) = ((x + -10) + -1) * ((x + -10) + -1) := by
    have h : x + -11 = (x + -10) + -1 := by omega
    rw [h]
  have hx2 : ((x + -10) + -1) * ((x + -10) + -1) = (x + -10) * (x + -10) + (-2) * (x + -10) + 1 := by
    rw [Int.add_mul, Int.mul_add, Int.mul_add]
    omega
  have hy1 : (y + 8) * (y + 8) = ((y + -1) + 9) * ((y + -1) + 9) := by
    have h : y + 8 = (y + -1) + 9 := by omega
    rw [h]
  have hy2 : ((y + -1) + 9) * ((y + -1) + 9) = (y + -1) * (y + -1) + 18 * (y + -1) + 81 := by
    rw [Int.add_mul, Int.mul_add, Int.mul_add]
    omega
  rw [hx1, hx2, hy1, hy2]
  omega

/-- 参数流形正面见证：在不等式边界 9*y - x + 1 ≥ 0 上引入实松弛平方变量耦合 RealSlackManifoldStationaritySpec，对越界试探点 (11, -8) 证得 (10, 1) 为全体可行点上的真欧氏最近点投影（距离平方恒 ≥ 82）导致投影停滞，而满足切空间正交条件（与梯度 (-1, 9, 0) 内积为 0）的真切向滑移 (10, 1) → (1, 0) 保持边界可行并令目标 obj(x, y) = 9*y + 1 由 10 严格降至 1。 -/
theorem real_slack_manifold_tangent_glide_unlocks_descent_witness :
    ∃ (S : CaeAxioms.Core.RealSlackManifoldStationaritySpec (Int × Int) Int CaeAxioms.Core.intOrderedIntegralDomain),
      (∀ (z : Int × Int), (0 : Int) ≤ S.ineqVal z → S.distSq S.lockedPt S.trialPt ≤ S.distSq z S.trialPt) ∧
      S.gradPair S.lockedPt (S.tangentStep S.lockedPt) S.lockedSlack S.tangentSlack = 0 ∧
      S.euclidProjStep S.lockedPt = S.lockedPt ∧
      S.tangentStep S.lockedPt = (1, 0) ∧
      S.tangentStep S.lockedPt ≠ S.euclidProjStep S.lockedPt ∧
      S.obj (S.tangentStep S.lockedPt) < S.obj S.lockedPt ∧
      (0 : Int) ≤ S.ineqVal (S.tangentStep S.lockedPt) :=
  let S : CaeAxioms.Core.RealSlackManifoldStationaritySpec (Int × Int) Int CaeAxioms.Core.intOrderedIntegralDomain := {
    ineqVal := fun p => 9 * p.2 + -p.1 + 1
    slackEq := fun p s => (9 * p.2 + -p.1 + 1) + -(s * s)
    obj := fun p => 9 * p.2 + 1
    distSq := fun p q => (p.1 + -q.1) * (p.1 + -q.1) + (p.2 + -q.2) * (p.2 + -q.2)
    gradPair := fun p pNext s sNext =>
      (-1) * (pNext.1 + -p.1) + 9 * (pNext.2 + -p.2) + -(2 * s * (sNext + -s))
    trialPt := (11, -8)
    euclidProjStep := fun _ => (10, 1)
    tangentStep := fun p => (p.1 + -9, p.2 + -1)
    lockedPt := (10, 1)
    lockedSlack := 0
    tangentSlack := 0
    sq_nonneg := int_sq_nonneg_w
    slack_eq_law := fun p s => by dsimp [CaeAxioms.Core.intOrderedIntegralDomain, CaeAxioms.Core.intIntegralDomain]; omega
    locked_on_boundary := by decide
    locked_active_slack := rfl
    euclid_proj_nearest := fun z hz => by
      dsimp [CaeAxioms.Core.intOrderedIntegralDomain, CaeAxioms.Core.intOrderedValueDomain] at hz ⊢
      have hDec := witness_halfspace_distSq_decomp z.1 z.2
      have hSx : (0 : Int) ≤ (z.1 + -10) * (z.1 + -10) := int_sq_nonneg_w (z.1 + -10)
      have hSy : (0 : Int) ≤ (z.2 + -1) * (z.2 + -1) := int_sq_nonneg_w (z.2 + -1)
      rw [hDec]
      omega
    euclid_proj_unique_minimizer := fun p hp hMin => by
      dsimp [CaeAxioms.Core.intOrderedIntegralDomain, CaeAxioms.Core.intOrderedValueDomain] at hp hMin ⊢
      have hLe := hMin (10, 1) (by decide)
      dsimp at hLe
      have hDec := witness_halfspace_distSq_decomp p.1 p.2
      have hSx : (0 : Int) ≤ (p.1 + -10) * (p.1 + -10) := int_sq_nonneg_w (p.1 + -10)
      have hSy : (0 : Int) ≤ (p.2 + -1) * (p.2 + -1) := int_sq_nonneg_w (p.2 + -1)
      rw [hDec] at hLe
      have hXSq0 : (p.1 + -10) * (p.1 + -10) = 0 := by omega
      have hYSq0 : (p.2 + -1) * (p.2 + -1) = 0 := by omega
      have hX0 : p.1 + -10 = 0 :=
        match Int.mul_eq_zero.mp hXSq0 with
        | Or.inl h => h
        | Or.inr h => h
      have hY0 : p.2 + -1 = 0 :=
        match Int.mul_eq_zero.mp hYSq0 with
        | Or.inl h => h
        | Or.inr h => h
      cases p with | mk px py =>
      dsimp at hX0 hY0
      have hpx : (10 : Int) = px := by omega
      have hpy : (1 : Int) = py := by omega
      rw [hpx, hpy]
    tangent_orthog := by decide
    tangent_preserves_active_eq := fun x hOn => by
      dsimp [CaeAxioms.Core.intOrderedIntegralDomain, CaeAxioms.Core.intIntegralDomain] at hOn ⊢
      omega
    tangent_strict_descent := by decide
  }
  let hThm := CaeAxioms.Core.real_slack_manifold_complementarity_and_unblocked_tangent
    (Int × Int) Int CaeAxioms.Core.intOrderedIntegralDomain S (1, 0) 0 0 (by decide) (by decide)
  ⟨S, ⟨hThm.2.2.2.2.2.1, ⟨hThm.2.2.2.2.1, ⟨hThm.2.2.2.2.2.2.1, ⟨by decide, ⟨hThm.2.2.2.2.2.2.2.2, ⟨by decide, hThm.2.2.1⟩⟩⟩⟩⟩⟩⟩

/-- 参数流形正面与对比见证：各向异性左行缩放 diag(1, 10) 使原残差欧氏范数平方由 125 伪增至 401 而误拒有效步，而自然简化牛顿步（耦合 AffineInvariantMonotoneStepSpec）在任意左缩放下严格不变且欧氏范数平方由 26 单调收缩至 5。 -/
theorem affine_invariant_natural_step_monotonicity_witness :
    ∃ (S : CaeAxioms.Core.AffineInvariantMonotoneStepSpec (Int × Int) (Int × Int) Int CaeAxioms.Core.intOrderedValueDomain),
      (∀ (u : Int × Int), S.jacInv (S.leftScaleInv (S.leftScale (S.res u))) = S.jacInv (S.res u)) ∧
      S.natNorm (S.jacInv (S.res S.uNext)) < S.natNorm (S.jacInv (S.res S.uCurr)) ∧
      S.uNext ≠ S.uCurr ∧
      S.natNorm (S.leftScale (S.res S.uCurr)) < S.natNorm (S.leftScale (S.res S.uNext)) :=
  let S : CaeAxioms.Core.AffineInvariantMonotoneStepSpec (Int × Int) (Int × Int) Int CaeAxioms.Core.intOrderedValueDomain := {
    res := fun u => u
    jacInv := fun v => v
    leftScale := fun v => (v.1, 10 * v.2)
    leftScaleInv := fun w => (w.1, w.2 / 10)
    natNorm := fun v => v.1 * v.1 + v.2 * v.2
    uCurr := (5, 1)
    uNext := (1, 2)
    scale_cancel := fun v => by
      cases v with | mk a b =>
      dsimp
      have hDiv : 10 * b / 10 = b := by omega
      rw [hDiv]
    nat_step_monotone := by decide
  }
  let hThm := CaeAxioms.Core.affine_invariant_monotone_step_invariance_and_progress
    (Int × Int) (Int × Int) Int CaeAxioms.Core.intOrderedValueDomain S
  ⟨S, ⟨hThm.1, ⟨by decide, ⟨hThm.2.2.1, by decide⟩⟩⟩⟩

private def polySign5Num (num : Int) (den : Int) : Int :=
  15 * num * den * den * den * den +
  (-10) * num * num * num * den * den +
  3 * num * num * num * num * num

/-- 纯代数见证：五阶奇次多项式矩阵符号迭代算子 p5(x) = (15x - 10x^3 + 3x^5)/8 在缩放整数坐标 X = 4x（分母 8192）下于 0 与 ±4（即 x = ±1）处精确不动；直接在真正关注点 delta = 1（即 x = 1/4、scaleDen = 2048、originSlope = 3840、负高阶余项 rem 1 = -157 < 0）实例化 OriginDerivativePerturbationAmplificationSpec，由一般放大定理直接导出 2048 < 3683（即 p5(1/4) = 3683/8192 > 1/4）。 -/
theorem high_order_poly_sign_origin_slope_amplification_witness :
    ∃ (S : CaeAxioms.Core.OriginDerivativePerturbationAmplificationSpec Int CaeAxioms.Core.intOrderedIntegralDomain),
      (∀ (X : Int), S.polyMap X = polySign5Num X 4) ∧
      S.delta = 1 ∧
      S.scaleDen = 2048 ∧
      S.rem S.delta = -157 ∧
      S.polyMap 0 = 0 ∧
      S.polyMap 4 = 8192 ∧
      S.polyMap (-4) = -8192 ∧
      S.polyMap S.delta = 3683 ∧
      S.scaleDen * S.delta < S.polyMap S.delta ∧
      ¬ (S.polyMap S.delta ≤ S.scaleDen * S.delta) :=
  let S : CaeAxioms.Core.OriginDerivativePerturbationAmplificationSpec Int CaeAxioms.Core.intOrderedIntegralDomain := {
    polyMap := fun X => polySign5Num X 4
    scaleDen := 2048
    originSlope := 3840
    rem := fun X => 3 * X * X * X * X * X + (-160) * X * X * X
    delta := 1
    poly_decomp := fun X => by
      dsimp [polySign5Num, CaeAxioms.Core.intOrderedIntegralDomain, CaeAxioms.Core.intIntegralDomain]
      have h1 : 15 * X * 4 * 4 * 4 * 4 = 3840 * X := by
        rw [Int.mul_assoc, Int.mul_assoc, Int.mul_assoc, Int.mul_assoc, Int.mul_comm X]
        omega
      have h2 : (-10) * X * X * X * 4 * 4 = (-160) * X * X * X := by
        have hA : (-10) * X * X * X * 4 * 4 = (X * X * X) * ((-10) * 4 * 4) := by
          rw [Int.mul_assoc (-10) X X, Int.mul_assoc (-10) (X * X) X,
              Int.mul_comm (-10) (X * X * X), Int.mul_assoc (X * X * X) (-10) 4,
              Int.mul_assoc (X * X * X) ((-10) * 4) 4]
        have hB : (-160) * X * X * X = (X * X * X) * (-160) := by
          rw [Int.mul_assoc (-160) X X, Int.mul_assoc (-160) (X * X) X, Int.mul_comm (-160) (X * X * X)]
        rw [hA, hB]
        rfl
      rw [h1, h2]
      omega
    scale_pos := by decide
    delta_pos := by decide
    slope_gt_scale := by decide
    rem_dominated_by_linear_excess := by decide
  }
  let hAmp := CaeAxioms.Core.origin_large_slope_amplifies_small_perturbation Int CaeAxioms.Core.intOrderedIntegralDomain S
  ⟨S, ⟨fun _ => rfl, ⟨rfl, ⟨rfl, ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, ⟨hAmp.2.1, hAmp.2.2.1⟩⟩⟩⟩⟩⟩⟩⟩⟩⟩

private def spErrDen (eps : Nat) (m : Nat) : Nat :=
  m * (eps * m + 1)

private def spRefineRatioRound (n : Nat) (m : Nat) : Int :=
  Int.ofNat ((9 * (m + 1) + 5 * (n + 1)) / (2 * (m + 1) + 2 * (n + 1)))

private theorem spRefineRatioRound_eps_tail (m : Nat) (n : Nat) (hGe : 3 * m + 3 ≤ n) :
    spRefineRatioRound n m = 2 := by
  unfold spRefineRatioRound
  let d : Nat := 2 * (m + 1) + 2 * (n + 1)
  let r : Nat := 5 * (m + 1) + (n + 1)
  have hd : 0 < d := by omega
  have hr : r < d := by omega
  have hNum : 9 * (m + 1) + 5 * (n + 1) = r + d * 2 := by omega
  have hDiv : (9 * (m + 1) + 5 * (n + 1)) / d = 2 := by
    rw [hNum, Nat.add_mul_div_left r 2 hd, Nat.div_eq_of_lt hr]
  exact congrArg Int.ofNat hDiv

private theorem spRefineRatioRound_step_tail (n : Nat) (m : Nat) (hGe : 3 * n + 2 ≤ m) :
    spRefineRatioRound n m = 4 := by
  unfold spRefineRatioRound
  let d : Nat := 2 * (m + 1) + 2 * (n + 1)
  let r : Nat := (m + 1) - 3 * (n + 1)
  have hd : 0 < d := by omega
  have hr : r < d := by omega
  have hNum : 9 * (m + 1) + 5 * (n + 1) = r + d * 4 := by omega
  have hDiv : (9 * (m + 1) + 5 * (n + 1)) / d = 4 := by
    rw [hNum, Nat.add_mul_div_left r 4 hd, Nat.div_eq_of_lt hr]
  exact congrArg Int.ofNat hDiv

/-- 连续演化见证：对奇异摄动误差项 E(1/(n+1), 1/(m+1)) 的步长减半收缩比 4 - 2/((m+1)/(n+1) + 1) 取最近整数 spRefineRatioRound n m，在 DoubleLimitNonCommutingSpec 的有向渐近序上证得：固定 m 当 n ≥ 3m+3 尾部恒稳定于一阶比率 2，固定 n 当 m ≥ 3n+2 尾部恒稳定于二阶比率 4，真累次极限差 commDefect = -2 ≠ 0，严格证否存在任何统一双极限。 -/
theorem singular_perturbation_double_limit_order_collapse_witness :
    ∃ (S : CaeAxioms.Core.DoubleLimitNonCommutingSpec Nat Nat Int CaeAxioms.Core.intAdditiveCancelGroup),
      spErrDen 1 2 = 6 ∧
      spErrDen 1 4 = 20 ∧
      3 * spErrDen 1 2 < spErrDen 1 4 ∧
      spErrDen 0 4 * spErrDen 1 2 < spErrDen 0 2 * spErrDen 1 4 ∧
      (∀ (m : Nat) (n : Nat), 3 * m + 3 ≤ n → S.schemeVal n m = 2) ∧
      (∀ (n : Nat) (m : Nat), 3 * n + 2 ≤ m → S.schemeVal n m = 4) ∧
      S.iterLimitEpsThenH = 2 ∧
      S.iterLimitHThenEps = 4 ∧
      S.commDefect = -2 ∧
      S.iterLimitEpsThenH + -S.iterLimitHThenEps = S.commDefect ∧
      S.iterLimitEpsThenH ≠ S.iterLimitHThenEps ∧
      ¬ (∃ (uniLim : Int) (e0 : Nat) (h0 : Nat),
          ∀ (e : Nat) (h : Nat), S.pLe e0 e → S.sLe h0 h → S.schemeVal e h = uniLim) :=
  let S : CaeAxioms.Core.DoubleLimitNonCommutingSpec Nat Nat Int CaeAxioms.Core.intAdditiveCancelGroup := {
    pLe := fun a b => a ≤ b
    sLe := fun a b => a ≤ b
    schemeVal := spRefineRatioRound
    epsLimitOf := fun _ => 2
    stepLimitOf := fun _ => 4
    iterLimitEpsThenH := 2
    iterLimitHThenEps := 4
    commDefect := -2
    epsTail := fun m => 3 * m + 3
    iterEpsThenHTail := 0
    stepTail := fun n => 3 * n + 2
    iterHThenEpsTail := 0
    p_directed := fun a b => ⟨max a b, Nat.le_max_left a b, Nat.le_max_right a b⟩
    s_directed := fun a b => ⟨max a b, Nat.le_max_left a b, Nat.le_max_right a b⟩
    eps_inner_stabilizes := spRefineRatioRound_eps_tail
    eps_outer_stabilizes := fun _ _ => rfl
    step_inner_stabilizes := spRefineRatioRound_step_tail
    step_outer_stabilizes := fun _ _ => rfl
    comm_shift := by decide
    defect_nonzero := by decide
  }
  let hThm := CaeAxioms.Core.singular_perturbation_double_limit_noncommuting Nat Nat Int CaeAxioms.Core.intAdditiveCancelGroup S
  ⟨S,
   ⟨by decide,
    ⟨by decide,
     ⟨by decide,
      ⟨by decide,
       ⟨spRefineRatioRound_eps_tail,
        ⟨spRefineRatioRound_step_tail,
         ⟨rfl, ⟨rfl, ⟨rfl, ⟨hThm.1, ⟨hThm.2.1, hThm.2.2⟩⟩⟩⟩⟩⟩⟩⟩⟩⟩⟩⟩

private def parabolaScaledNum (k : Int) (n : Int) : Int :=
  k * (n + -k)

private def parabolaTrapSumAux (n : Int) : Nat → Int
  | 0 => 0
  | Nat.succ k =>
    let ki : Int := Int.ofNat k
    (parabolaScaledNum ki n + parabolaScaledNum (ki + 1) n) + parabolaTrapSumAux n k

private def parabolaChordArea384 (n : Nat) : Int :=
  (384 / (2 * Int.ofNat (n * n * n))) * parabolaTrapSumAux (Int.ofNat n) n

private def parabolaExactArea384 : Int :=
  384 / 2 + -(384 / 3)

private def parabolaSimpsonArea384 : Int :=
  16 * (parabolaScaledNum 0 2 + 4 * parabolaScaledNum 1 2 + parabolaScaledNum 2 2)

/-- 晚绑定求积载体见证：对真实抛物线 y(x) = x - x^2 的原函数精确面积 parabolaExactArea384（384*(1/2 - 1/3) = 64）与节点求值构造的 N = 1, 2, 4 等分直弦梯形求积和、曲边三点辛普森求积和（公分母 384）对照，推出直弦面积亏损依次为 64/384、16/384、4/384（精确保持二阶缩放比 4 = 2^2），而曲边三点辛普森求积零亏损。 -/
theorem straight_chord_polygon_area_deficit_vs_curved_quadrature_witness :
    parabolaExactArea384 = 64 ∧
    parabolaSimpsonArea384 = parabolaExactArea384 ∧
    parabolaChordArea384 1 = 0 ∧
    parabolaChordArea384 2 = 48 ∧
    parabolaChordArea384 4 = 60 ∧
    parabolaExactArea384 + -(parabolaChordArea384 1) = 64 ∧
    parabolaExactArea384 + -(parabolaChordArea384 2) = 16 ∧
    parabolaExactArea384 + -(parabolaChordArea384 4) = 4 ∧
    parabolaExactArea384 + -(parabolaChordArea384 1) =
      4 * (parabolaExactArea384 + -(parabolaChordArea384 2)) ∧
    parabolaExactArea384 + -(parabolaChordArea384 2) =
      4 * (parabolaExactArea384 + -(parabolaChordArea384 4)) ∧
    parabolaExactArea384 + -parabolaSimpsonArea384 = 0 :=
  ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, by decide⟩⟩⟩⟩⟩⟩⟩⟩⟩⟩

/-- 连续演化与统计热力学边界见证：静态平衡统计系综（StaticEquilibriumEnsembleMeasureHyp）状态与时间无关、离散时间变率恒为 0，与非平衡时间演化轨线 u(t) = 2 + 3*t 的非零时间变率 3 ≠ 0 存在严格定义域错置。 -/
theorem static_ensemble_time_derivative_domain_mismatch_witness :
    ∃ (H : CaeAxioms.Core.StaticEquilibriumEnsembleMeasureHyp Int (Int → Int) Int CaeAxioms.Core.intOrderedValueDomain)
      (uDyn : Int → Int),
      H.timeFree H.eqState ∧
      (∀ (t : Int), H.eqState (t + 1) + -(H.eqState t) = 0) ∧
      (∀ (t : Int), uDyn (t + 1) + -(uDyn t) = 3) ∧
      ¬ H.timeFree uDyn :=
  let H : CaeAxioms.Core.StaticEquilibriumEnsembleMeasureHyp Int (Int → Int) Int CaeAxioms.Core.intOrderedValueDomain := {
    measureSpace := {
      meas := witnessThreePtMass 0 3 5
      empty_zero := witnessThreePtMass_empty 0 3 5
      nonneg := witnessThreePtMass_nonneg 0 3 5 (by decide) (by decide) (by decide)
      disjoint_add := witnessThreePtMass_disjoint_add 0 3 5
    }
    sampleRegion := fun x => (0 : Int) < x
    sampleMeas := witnessThreePtMass 0 3 5
    vMin := 2
    timeFree := fun u => ∀ (t1 : Int) (t2 : Int), u t1 = u t2
    eqState := fun _ => 2
    sample_meas_law := fun _ => rfl
    vmin_pos := by decide
    sample_ge_vmin := by dsimp [CaeAxioms.Core.intOrderedValueDomain]; simp [witnessThreePtMass]
    eq_is_time_free := fun _ _ => rfl
  }
  ⟨H, fun t => 2 + 3 * t,
   ⟨H.eq_is_time_free,
    ⟨fun _ => rfl,
     ⟨fun t => by dsimp; omega,
      fun hTF => by have h01 := hTF 0 1; dsimp at h01; omega⟩⟩⟩⟩

/-- 连续演化互斥爆炸见证：同一测度空间下加密子网格单元测度 1 严格低于平衡系综最小正样本测度下界 4（0 < 1 < 4），且同一区域上共现静态平衡正样本测度假设与零测度点态极限本构直接代入假设时由内核定理直接导出矛盾 False。 -/
theorem sub_vmin_mesh_refinement_pointwise_eos_violation_witness :
    ∃ (Hens : CaeAxioms.Core.StaticEquilibriumEnsembleMeasureHyp Int Int Int CaeAxioms.Core.intOrderedValueDomain)
      (Hpt : CaeAxioms.Core.ZeroMeasurePointwiseConstitutiveHyp Int Int Int CaeAxioms.Core.intOrderedValueDomain)
      (subCellReg : CaeAxioms.Core.AbstractRegion Int),
      Hens.measureSpace = Hpt.measureSpace ∧
      Hens.vMin = 4 ∧
      Hens.measureSpace.meas subCellReg = 1 ∧
      0 < Hens.measureSpace.meas subCellReg ∧
      Hens.measureSpace.meas subCellReg < Hens.vMin ∧
      Hens.measureSpace.meas Hpt.pointRegion < Hens.vMin ∧
      (Hens.sampleRegion = Hpt.pointRegion → False) :=
  let mSpace : CaeAxioms.Core.AdditiveMeasureSpaceSpec Int Int CaeAxioms.Core.intOrderedValueDomain := {
    meas := witnessThreePtMass 0 1 7
    empty_zero := witnessThreePtMass_empty 0 1 7
    nonneg := witnessThreePtMass_nonneg 0 1 7 (by decide) (by decide) (by decide)
    disjoint_add := witnessThreePtMass_disjoint_add 0 1 7
  }
  let Hens : CaeAxioms.Core.StaticEquilibriumEnsembleMeasureHyp Int Int Int CaeAxioms.Core.intOrderedValueDomain := {
    measureSpace := mSpace
    sampleRegion := fun x => (0 : Int) < x
    sampleMeas := mSpace.meas
    vMin := 4
    timeFree := fun s => (0 : Int) < s
    eqState := 3
    sample_meas_law := fun _ => rfl
    vmin_pos := by decide
    sample_ge_vmin := by dsimp [mSpace, CaeAxioms.Core.intOrderedValueDomain]; simp [witnessThreePtMass]
    eq_is_time_free := by decide
  }
  let Hpt : CaeAxioms.Core.ZeroMeasurePointwiseConstitutiveHyp Int Int Int CaeAxioms.Core.intOrderedValueDomain := {
    measureSpace := mSpace
    pointRegion := fun x => x = 0
    pointState := 1
    pointConstitutive := fun s => (0 : Int) < s
    point_constitutive_holds := by decide
    constitutive_forces_zero_meas := fun _ => by dsimp [mSpace]; simp [witnessThreePtMass]
  }
  let subCellReg : CaeAxioms.Core.AbstractRegion Int := fun x => x = 1
  ⟨Hens, Hpt, subCellReg,
   ⟨rfl,
    ⟨rfl,
     ⟨by dsimp [Hens, mSpace, subCellReg]; simp [witnessThreePtMass],
      ⟨by dsimp [Hens, mSpace, subCellReg]; simp [witnessThreePtMass],
       ⟨by dsimp [Hens, mSpace, subCellReg]; simp [witnessThreePtMass],
        ⟨by dsimp [Hens, Hpt, mSpace]; simp [witnessThreePtMass],
         fun hRegEq =>
           CaeAxioms.Core.static_ensemble_and_zero_measure_pointwise_contradict
             Int Int Int CaeAxioms.Core.intOrderedValueDomain Hens Hpt rfl hRegEq⟩⟩⟩⟩⟩⟩⟩

private def witnessIntMin (a : Int) (b : Int) : Int :=
  if a ≤ b then a else b

private theorem witnessIntMin_le_left (a : Int) (b : Int) : witnessIntMin a b ≤ a := by
  unfold witnessIntMin
  by_cases h : a ≤ b
  · simp [h]
  · simp [h]; omega

private theorem witnessIntMin_le_right (a : Int) (b : Int) : witnessIntMin a b ≤ b := by
  unfold witnessIntMin
  by_cases h : a ≤ b
  · simp [h]
  · simp [h]

private theorem le_witnessIntMin (c : Int) (a : Int) (b : Int) (ha : c ≤ a) (hb : c ≤ b) :
    c ≤ witnessIntMin a b := by
  unfold witnessIntMin
  by_cases h : a ≤ b
  · simp [h]; exact ha
  · simp [h]; exact hb

private theorem witnessIntMin_mul_pos (lam : Int) (a : Int) (b : Int) (hLam : (0 : Int) < lam) :
    witnessIntMin (lam * a) (lam * b) = lam * witnessIntMin a b := by
  unfold witnessIntMin
  by_cases h : a ≤ b
  · have hMul : lam * a ≤ lam * b := Int.mul_le_mul_of_nonneg_left h (Int.le_of_lt hLam)
    simp [h, hMul]
  · have hLt : b < a := by omega
    have hMulLt : lam * b < lam * a := Int.mul_lt_mul_of_pos_left hLt hLam
    have hNot : ¬ (lam * a ≤ lam * b) := by omega
    simp [h, hNot]

private theorem witness_int_pos_mul_cancel_left (lam : Int) (a : Int) (b : Int)
    (hLam : (0 : Int) < lam) (hEq : lam * a = lam * b) : a = b := by
  have hDiff : lam * (a + -b) = 0 := by
    rw [Int.mul_add, Int.mul_neg, hEq, Int.add_right_neg]
  match Int.mul_eq_zero.mp hDiff with
  | Or.inl h0 => omega
  | Or.inr hAb => omega

private def witnessInt4ConcaveEntropy (s : Int × Int × Int) : Int :=
  witnessIntMin (6 * s.2.2) (witnessIntMin (s.1 + 5 * s.2.2) (witnessIntMin (5 * s.1 + 3 * s.2.2) (14 * s.1)))

private def witnessInt4VolPot (s : Int × Int × Int) : Int :=
  if s.2.2 < s.1 then 0 else if s.2.2 < 2 * s.1 then 1 else if s.2.2 < 3 * s.1 then 5 else 14

private def witnessInt4IntensivePot (s : Int × Int × Int) : Int :=
  if s.2.2 < s.1 then 6 else if s.2.2 < 2 * s.1 then 5 else if s.2.2 < 3 * s.1 then 3 else 0

private theorem wInt4_le_1 (s : Int × Int × Int) : witnessInt4ConcaveEntropy s ≤ 6 * s.2.2 :=
  witnessIntMin_le_left _ _

private theorem wInt4_le_2 (s : Int × Int × Int) : witnessInt4ConcaveEntropy s ≤ s.1 + 5 * s.2.2 :=
  Int.le_trans (witnessIntMin_le_right _ _) (witnessIntMin_le_left _ _)

private theorem wInt4_le_3 (s : Int × Int × Int) : witnessInt4ConcaveEntropy s ≤ 5 * s.1 + 3 * s.2.2 :=
  Int.le_trans (witnessIntMin_le_right _ _) (Int.le_trans (witnessIntMin_le_right _ _) (witnessIntMin_le_left _ _))

private theorem wInt4_le_4 (s : Int × Int × Int) : witnessInt4ConcaveEntropy s ≤ 14 * s.1 :=
  Int.le_trans (witnessIntMin_le_right _ _) (Int.le_trans (witnessIntMin_le_right _ _) (witnessIntMin_le_right _ _))

private theorem wInt4_eq_1 (s : Int × Int × Int) (hv : (0 : Int) < s.1) (h : s.2.2 ≤ s.1) :
    witnessInt4ConcaveEntropy s = 6 * s.2.2 :=
  Int.le_antisymm (wInt4_le_1 s)
    (le_witnessIntMin _ _ _ (Int.le_refl _)
      (le_witnessIntMin _ _ _ (by omega) (le_witnessIntMin _ _ _ (by omega) (by omega))))

private theorem wInt4_eq_2 (s : Int × Int × Int) (h1 : s.1 ≤ s.2.2) (h2 : s.2.2 ≤ 2 * s.1) :
    witnessInt4ConcaveEntropy s = s.1 + 5 * s.2.2 :=
  Int.le_antisymm (wInt4_le_2 s)
    (le_witnessIntMin _ _ _ (by omega)
      (le_witnessIntMin _ _ _ (Int.le_refl _) (le_witnessIntMin _ _ _ (by omega) (by omega))))

private theorem wInt4_eq_3 (s : Int × Int × Int) (h1 : 2 * s.1 ≤ s.2.2) (h2 : s.2.2 ≤ 3 * s.1) :
    witnessInt4ConcaveEntropy s = 5 * s.1 + 3 * s.2.2 :=
  Int.le_antisymm (wInt4_le_3 s)
    (le_witnessIntMin _ _ _ (by omega)
      (le_witnessIntMin _ _ _ (by omega) (le_witnessIntMin _ _ _ (Int.le_refl _) (by omega))))

private theorem wInt4_eq_4 (s : Int × Int × Int) (hv : (0 : Int) < s.1) (h1 : 3 * s.1 ≤ s.2.2) :
    witnessInt4ConcaveEntropy s = 14 * s.1 :=
  Int.le_antisymm (wInt4_le_4 s)
    (le_witnessIntMin _ _ _ (by omega)
      (le_witnessIntMin _ _ _ (by omega) (le_witnessIntMin _ _ _ (by omega) (Int.le_refl _))))

private theorem wInt4_superadd (s1 : Int × Int × Int) (s2 : Int × Int × Int) :
    witnessInt4ConcaveEntropy s1 + witnessInt4ConcaveEntropy s2 ≤
      witnessInt4ConcaveEntropy (s1.1 + s2.1, (s1.2.1 + s2.2.1, s1.2.2 + s2.2.2)) :=
  le_witnessIntMin _ _ _
    (Int.le_trans (Int.add_le_add (wInt4_le_1 s1) (wInt4_le_1 s2)) (by dsimp; omega))
    (le_witnessIntMin _ _ _
      (Int.le_trans (Int.add_le_add (wInt4_le_2 s1) (wInt4_le_2 s2)) (by dsimp; omega))
      (le_witnessIntMin _ _ _
        (Int.le_trans (Int.add_le_add (wInt4_le_3 s1) (wInt4_le_3 s2)) (by dsimp; omega))
        (Int.le_trans (Int.add_le_add (wInt4_le_4 s1) (wInt4_le_4 s2)) (by dsimp; omega))))

private theorem wInt4_euler (s : Int × Int × Int) (hv : (0 : Int) < s.1) :
    witnessInt4ConcaveEntropy s = witnessInt4VolPot s * s.1 + witnessInt4IntensivePot s * s.2.2 := by
  by_cases h1 : s.2.2 < s.1
  · have hE := wInt4_eq_1 s hv (by omega)
    dsimp [witnessInt4VolPot, witnessInt4IntensivePot]; simp [h1]; omega
  · by_cases h2 : s.2.2 < 2 * s.1
    · have hE := wInt4_eq_2 s (by omega) (by omega)
      dsimp [witnessInt4VolPot, witnessInt4IntensivePot]; simp [h1, h2]; omega
    · by_cases h3 : s.2.2 < 3 * s.1
      · have hE := wInt4_eq_3 s (by omega) (by omega)
        dsimp [witnessInt4VolPot, witnessInt4IntensivePot]; simp [h1, h2, h3]; omega
      · have hE := wInt4_eq_4 s hv (by omega)
        dsimp [witnessInt4VolPot, witnessInt4IntensivePot]; simp [h1, h2, h3]; omega

private theorem wInt4_supergrad (s : Int × Int × Int) (s' : Int × Int × Int) :
    witnessInt4ConcaveEntropy s' ≤ witnessInt4VolPot s * s'.1 + witnessInt4IntensivePot s * s'.2.2 := by
  by_cases h1 : s.2.2 < s.1
  · have hB := wInt4_le_1 s'
    dsimp [witnessInt4VolPot, witnessInt4IntensivePot]; simp [h1]; omega
  · by_cases h2 : s.2.2 < 2 * s.1
    · have hB := wInt4_le_2 s'
      dsimp [witnessInt4VolPot, witnessInt4IntensivePot]; simp [h1, h2]; omega
    · by_cases h3 : s.2.2 < 3 * s.1
      · have hB := wInt4_le_3 s'
        dsimp [witnessInt4VolPot, witnessInt4IntensivePot]; simp [h1, h2, h3]; omega
      · have hB := wInt4_le_4 s'
        dsimp [witnessInt4VolPot, witnessInt4IntensivePot]; simp [h1, h2, h3]; omega

private theorem wInt4_bilateral_plus (s : Int × Int × Int) (hv : (0 : Int) < s.1) :
    witnessInt4ConcaveEntropy (2 * s.1, (2 * s.2.1, 2 * s.2.2 + 1)) =
      2 * witnessInt4ConcaveEntropy s + witnessInt4IntensivePot s * 1 := by
  by_cases h1 : s.2.2 < s.1
  · have hA := wInt4_eq_1 s hv (by omega)
    have hP := wInt4_eq_1 (2 * s.1, (2 * s.2.1, 2 * s.2.2 + 1)) (by dsimp; omega) (by dsimp; omega)
    dsimp [witnessInt4IntensivePot] at hP ⊢; simp [h1]; omega
  · by_cases h2 : s.2.2 < 2 * s.1
    · have hA := wInt4_eq_2 s (by omega) (by omega)
      have hP := wInt4_eq_2 (2 * s.1, (2 * s.2.1, 2 * s.2.2 + 1)) (by dsimp; omega) (by dsimp; omega)
      dsimp [witnessInt4IntensivePot] at hP ⊢; simp [h1, h2]; omega
    · by_cases h3 : s.2.2 < 3 * s.1
      · have hA := wInt4_eq_3 s (by omega) (by omega)
        have hP := wInt4_eq_3 (2 * s.1, (2 * s.2.1, 2 * s.2.2 + 1)) (by dsimp; omega) (by dsimp; omega)
        dsimp [witnessInt4IntensivePot] at hP ⊢; simp [h1, h2, h3]; omega
      · have hA := wInt4_eq_4 s hv (by omega)
        have hP := wInt4_eq_4 (2 * s.1, (2 * s.2.1, 2 * s.2.2 + 1)) (by dsimp; omega) (by dsimp; omega)
        dsimp [witnessInt4IntensivePot] at hP ⊢; simp [h1, h2, h3]; omega

private theorem wInt4_bilateral_minus (s : Int × Int × Int) (hv : (0 : Int) < s.1)
    (hNe1 : s.2.2 ≠ s.1) (hNe2 : s.2.2 ≠ 2 * s.1) (hNe3 : s.2.2 ≠ 3 * s.1) :
    witnessInt4ConcaveEntropy (2 * s.1, (2 * s.2.1, 2 * s.2.2 + -1)) =
      2 * witnessInt4ConcaveEntropy s + -(witnessInt4IntensivePot s * 1) := by
  by_cases h1 : s.2.2 < s.1
  · have hA := wInt4_eq_1 s hv (by omega)
    have hM := wInt4_eq_1 (2 * s.1, (2 * s.2.1, 2 * s.2.2 + -1)) (by dsimp; omega) (by dsimp; omega)
    dsimp [witnessInt4IntensivePot] at hM ⊢; simp [h1]; omega
  · by_cases h2 : s.2.2 < 2 * s.1
    · have hA := wInt4_eq_2 s (by omega) (by omega)
      have hM := wInt4_eq_2 (2 * s.1, (2 * s.2.1, 2 * s.2.2 + -1)) (by dsimp; omega) (by dsimp; omega)
      dsimp [witnessInt4IntensivePot] at hM ⊢; simp [h1, h2]; omega
    · by_cases h3 : s.2.2 < 3 * s.1
      · have hA := wInt4_eq_3 s (by omega) (by omega)
        have hM := wInt4_eq_3 (2 * s.1, (2 * s.2.1, 2 * s.2.2 + -1)) (by dsimp; omega) (by dsimp; omega)
        dsimp [witnessInt4IntensivePot] at hM ⊢; simp [h1, h2, h3]; omega
      · have hA := wInt4_eq_4 s hv (by omega)
        have hM := wInt4_eq_4 (2 * s.1, (2 * s.2.1, 2 * s.2.2 + -1)) (by dsimp; omega) (by dsimp; omega)
        dsimp [witnessInt4IntensivePot] at hM ⊢; simp [h1, h2, h3]; omega

private def witnessThermoTripleDual :
    CaeAxioms.Core.HomogeneousConcaveEntropyDualSpec (Int × Int × Int) Int CaeAxioms.Core.intOrderedIntegralDomain := {
  inDom := fun s => (0 : Int) < s.1 ∧ (0 : Int) < s.2.2 ∧ s.2.2 ≠ s.1 ∧ s.2.2 ≠ 2 * s.1 ∧ s.2.2 ≠ 3 * s.1
  addState := fun s1 s2 => (s1.1 + s2.1, (s1.2.1 + s2.2.1, s1.2.2 + s2.2.2))
  scaleState := fun lam s => (lam * s.1, (lam * s.2.1, lam * s.2.2))
  shearTransform := fun s => (s.1, (s.2.1 + s.1, s.2.2))
  volExt := fun s => s.1
  energyExt := fun s => s.2.2
  entropy := witnessInt4ConcaveEntropy
  volPot := witnessInt4VolPot
  intensivePot := witnessInt4IntensivePot
  scale_dom := fun lam s hLam hDom => by
    dsimp [CaeAxioms.Core.intOrderedIntegralDomain, CaeAxioms.Core.intOrderedValueDomain] at hLam ⊢
    refine ⟨Int.mul_pos hLam hDom.1, Int.mul_pos hLam hDom.2.1, ?_, ?_, ?_⟩
    · intro hEq
      exact hDom.2.2.1 (witness_int_pos_mul_cancel_left lam s.2.2 s.1 hLam hEq)
    · intro hEq
      have hMul : lam * s.2.2 = lam * (2 * s.1) := by
        rw [hEq, Int.mul_left_comm]
      exact hDom.2.2.2.1 (witness_int_pos_mul_cancel_left lam s.2.2 (2 * s.1) hLam hMul)
    · intro hEq
      have hMul : lam * s.2.2 = lam * (3 * s.1) := by
        rw [hEq, Int.mul_left_comm]
      exact hDom.2.2.2.2 (witness_int_pos_mul_cancel_left lam s.2.2 (3 * s.1) hLam hMul)
  shear_dom := fun _ hDom => hDom
  vol_homog_deg1 := fun _ _ _ _ => rfl
  energy_homog_deg1 := fun _ _ _ _ => rfl
  entropy_homog_deg1 := fun lam s hLam _ => by
    dsimp [CaeAxioms.Core.intOrderedIntegralDomain, CaeAxioms.Core.intOrderedValueDomain,
           CaeAxioms.Core.intIntegralDomain, witnessInt4ConcaveEntropy] at hLam ⊢
    have h1 : 6 * (lam * s.2.2) = lam * (6 * s.2.2) := Int.mul_left_comm 6 lam s.2.2
    have h2 : lam * s.1 + 5 * (lam * s.2.2) = lam * (s.1 + 5 * s.2.2) := by
      rw [Int.mul_left_comm 5 lam s.2.2, ← Int.mul_add]
    have h3 : 5 * (lam * s.1) + 3 * (lam * s.2.2) = lam * (5 * s.1 + 3 * s.2.2) := by
      rw [Int.mul_left_comm 5 lam s.1, Int.mul_left_comm 3 lam s.2.2, ← Int.mul_add]
    have h4 : 14 * (lam * s.1) = lam * (14 * s.1) := Int.mul_left_comm 14 lam s.1
    rw [h1, h2, h3, h4,
        witnessIntMin_mul_pos lam _ _ hLam,
        witnessIntMin_mul_pos lam _ _ hLam,
        witnessIntMin_mul_pos lam _ _ hLam]
  vol_shear_inv := fun _ _ => rfl
  energy_shear_inv := fun _ _ => rfl
  entropy_shear_inv := fun _ _ => rfl
  entropy_superadd := fun s1 s2 _ _ => wInt4_superadd s1 s2
  euler_identity := fun s hDom => wInt4_euler s hDom.1
  concave_supergrad := fun s s' _ _ => wInt4_supergrad s s'
  interior_energy_bilateral_diff := fun s hDom =>
    ⟨2, 1, (2 * s.1, (2 * s.2.1, 2 * s.2.2 + 1)), (2 * s.1, (2 * s.2.1, 2 * s.2.2 + -1)),
      by decide, by decide,
      ⟨by dsimp; omega, by dsimp; omega, by dsimp; omega, by dsimp; omega, by dsimp; omega⟩,
      ⟨by dsimp; omega, by dsimp; omega, by dsimp; omega, by dsimp; omega, by dsimp; omega⟩,
      rfl, rfl,
      wInt4_bilateral_plus s hDom.1,
      rfl, rfl,
      wInt4_bilateral_minus s hDom.1 hDom.2.2.1 hDom.2.2.2.1 hDom.2.2.2.2⟩
}

/-- 平衡统计热力学见证：分相独立广延参考偏移（10 与 80）将跨相广延能量绝对跳量由 4 污染为 74，而凹熵能量线性规范平移 4 下由内点双侧扰动导出的共轭强度势差严格保持为 2（耦合 PhaseReferenceAffineGaugeSpec）。 -/
theorem phase_reference_shift_corrupts_energy_jump_preserves_intensive_diff_witness :
    ∃ (G : CaeAxioms.Core.PhaseReferenceAffineGaugeSpec (Int × Int × Int) Int CaeAxioms.Core.intOrderedIntegralDomain),
      G.shiftedIntensive G.state2 + -(G.shiftedIntensive G.state1) =
        G.dual.intensivePot G.state2 + -(G.dual.intensivePot G.state1) ∧
      G.shiftedIntensive G.state2 + -(G.shiftedIntensive G.state1) = 2 ∧
      (G.dual.energyExt G.state2 + G.offset2) + -(G.dual.energyExt G.state1 + G.offset1) = 74 ∧
      G.dual.energyExt G.state2 + -(G.dual.energyExt G.state1) = 4 ∧
      (G.dual.energyExt G.state2 + G.offset2) + -(G.dual.energyExt G.state1 + G.offset1) ≠
        G.dual.energyExt G.state2 + -(G.dual.energyExt G.state1) :=
  let G : CaeAxioms.Core.PhaseReferenceAffineGaugeSpec (Int × Int × Int) Int CaeAxioms.Core.intOrderedIntegralDomain := {
    dual := witnessThermoTripleDual
    shiftedEntropy := fun s => witnessThermoTripleDual.entropy s + 4 * witnessThermoTripleDual.energyExt s
    shiftedIntensive := fun s => witnessThermoTripleDual.intensivePot s + 4
    state1 := (2, (0, 5))
    state2 := (5, (1, 9))
    offset1 := 10
    offset2 := 80
    shiftedEnergy1 := 15
    shiftedEnergy2 := 89
    commonShift := 4
    in_dom1 := by dsimp [witnessThermoTripleDual]; decide
    in_dom2 := by dsimp [witnessThermoTripleDual]; decide
    shifted_energy1_def := rfl
    shifted_energy2_def := rfl
    shifted_entropy_def := fun _ _ => rfl
    shifted_euler := fun s hs => by
      have hEu := witnessThermoTripleDual.euler_identity s hs
      dsimp [CaeAxioms.Core.intOrderedIntegralDomain, CaeAxioms.Core.intIntegralDomain] at hEu ⊢
      rw [Int.add_mul, ← Int.add_assoc, hEu]
    shifted_supergrad := fun s s' hs hs' => by
      have hSg := witnessThermoTripleDual.concave_supergrad s s' hs hs'
      dsimp [CaeAxioms.Core.intOrderedIntegralDomain, CaeAxioms.Core.intOrderedValueDomain, CaeAxioms.Core.intIntegralDomain] at hSg ⊢
      rw [Int.add_mul, ← Int.add_assoc]
      exact Int.add_le_add_right hSg (4 * witnessThermoTripleDual.energyExt s')
  }
  let hThm := CaeAxioms.Core.phase_reference_affine_shift_intensive_diff_invariant
    (Int × Int × Int) Int CaeAxioms.Core.intOrderedIntegralDomain G (by decide)
  ⟨G, ⟨hThm.2.2.1, ⟨by decide, ⟨by decide, ⟨by decide, hThm.2.2.2.2⟩⟩⟩⟩⟩

/-- 平衡统计热力学见证：在 refState=(2,0,5)、nbrX=(1,0,10)、nbrY=(5,0,9) 上由同一双邻点空间差分算子 gradOp 真实生成共轭强度势梯度 (-3, 2) 与原始广延能量梯度 (5, 4)；非均匀背景刚度下整标度混合配对产生严格伪负耗散 -7 < 0（(-3)·5 + 2·4 = -7），而同一对称半正定输运张量作用于共轭强度势梯度二次型保持严格正耗散 +13 > 0（(-3)² + 2² = 13，耦合 ConjugateGradientDissipationMismatchSpec）。 -/
theorem nonuniform_stiffness_raw_gradient_spurious_negative_dissipation_witness :
    ∃ (Q : CaeAxioms.Core.ConjugateGradientDissipationMismatchSpec (Int × Int × Int) (Int × Int) Int CaeAxioms.Core.intOrderedIntegralDomain),
      Q.gradOp Q.dual.intensivePot = (-3, 2) ∧
      Q.gradOp Q.dual.energyExt = (5, 4) ∧
      Q.onsager.tensor.pair (Q.gradOp Q.dual.intensivePot) (Q.gradOp Q.dual.intensivePot) = 13 ∧
      0 < Q.onsager.tensor.pair (Q.gradOp Q.dual.intensivePot) (Q.gradOp Q.dual.intensivePot) ∧
      Q.onsager.tensor.pair (Q.gradOp Q.dual.intensivePot) (Q.gradOp Q.dual.energyExt) = -7 ∧
      Q.onsager.tensor.pair (Q.gradOp Q.dual.intensivePot) (Q.gradOp Q.dual.energyExt) < 0 ∧
      ¬ ((0 : Int) ≤ Q.onsager.tensor.pair (Q.gradOp Q.dual.intensivePot) (Q.gradOp Q.dual.energyExt)) :=
  let Q : CaeAxioms.Core.ConjugateGradientDissipationMismatchSpec (Int × Int × Int) (Int × Int) Int CaeAxioms.Core.intOrderedIntegralDomain := {
    dual := witnessThermoTripleDual
    onsager := {
      tensor := {
        zeroVec := (0, 0)
        vAdd := fun u w => (u.1 + w.1, u.2 + w.2)
        pair := fun u w => u.1 * w.1 + u.2 * w.2
        pair_symm := fun u w => by rw [Int.mul_comm u.1 w.1, Int.mul_comm u.2 w.2]
        pair_zero_left := fun w => by
          dsimp [CaeAxioms.Core.intOrderedIntegralDomain, CaeAxioms.Core.intIntegralDomain, CaeAxioms.Core.integralDomainToGroup]
          rw [Int.zero_mul w.1, Int.zero_mul w.2]
          rfl
        pair_add_left := fun x1 x2 y => by
          dsimp [CaeAxioms.Core.intOrderedIntegralDomain, CaeAxioms.Core.intIntegralDomain, CaeAxioms.Core.integralDomainToGroup]
          rw [Int.add_mul x1.1 x2.1 y.1, Int.add_mul x1.2 x2.2 y.2]
          omega
      }
      psd := fun u => by
        dsimp [CaeAxioms.Core.intOrderedIntegralDomain, CaeAxioms.Core.intOrderedValueDomain]
        have h1 : (0 : Int) ≤ u.1 * u.1 := int_sq_nonneg_w u.1
        have h2 : (0 : Int) ≤ u.2 * u.2 := int_sq_nonneg_w u.2
        omega
    }
    refState := (2, (0, 5))
    nbrX := (1, (0, 10))
    nbrY := (5, (0, 9))
    gradOp := fun f => (f (1, (0, 10)) + -(f (2, (0, 5))), f (5, (0, 9)) + -(f (2, (0, 5))))
    compX := fun v => v.1
    compY := fun v => v.2
    stiffMismatch := (-8, -2)
    ref_in_dom := by dsimp [witnessThermoTripleDual]; decide
    nbrX_in_dom := by dsimp [witnessThermoTripleDual]; decide
    nbrY_in_dom := by dsimp [witnessThermoTripleDual]; decide
    comp_vadd := fun _ _ => ⟨rfl, rfl⟩
    grad_compX_def := fun _ => rfl
    grad_compY_def := fun _ => rfl
    grad_split_at_ref := by decide
    cross_mismatch_dominates := by decide
  }
  let hThm := CaeAxioms.Core.conjugate_intensive_gradient_psd_vs_raw_mismatch
    (Int × Int × Int) (Int × Int) Int CaeAxioms.Core.intOrderedIntegralDomain Q
  ⟨Q, ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, ⟨hThm.2.2.2.2.1, hThm.2.2.2.2.2.1⟩⟩⟩⟩⟩⟩⟩

private def onsagerQuad2D (g : Int × Int) : Int :=
  4 * g.1 * g.1 + (-4) * g.1 * g.2 + 2 * g.2 * g.2

/-- 平衡统计热力学正面见证：静态平衡系综正样本测度下四斜率分片线性凹齐次熵的共轭强度势对任意正尺度缩放与保测剪切严格不变，满足全局 Massieu/勒让德对偶上界（平衡态取等）与超可加性；且由同一双邻点空间差分在 H.eqState=(2,0,5) 处真实生成的共轭梯度 (-3, 2) 耦合二维非对角对称半正定输运二次型（全空间恒非负，平衡态严格取 68 > 0）。 -/
theorem conjugate_intensive_potential_psd_dissipation_and_duality_witness :
    ∃ (H : CaeAxioms.Core.StaticEquilibriumEnsembleMeasureHyp Int (Int × Int × Int) Int CaeAxioms.Core.intOrderedValueDomain)
      (D : CaeAxioms.Core.HomogeneousConcaveEntropyDualSpec (Int × Int × Int) Int CaeAxioms.Core.intOrderedIntegralDomain)
      (nbrX nbrY : Int × Int × Int),
      0 < H.sampleMeas H.sampleRegion ∧
      (∀ (lam : Int), 0 < lam → D.intensivePot (D.scaleState lam H.eqState) = D.intensivePot H.eqState) ∧
      D.intensivePot (D.scaleState (H.sampleMeas H.sampleRegion) H.eqState) = D.intensivePot H.eqState ∧
      D.intensivePot (D.shearTransform H.eqState) = D.intensivePot H.eqState ∧
      (∀ (s' : Int × Int × Int), D.inDom s' →
        D.entropy s' + -(D.intensivePot H.eqState * D.energyExt s') ≤ D.volPot H.eqState * D.volExt s') ∧
      D.entropy H.eqState + -(D.intensivePot H.eqState * D.energyExt H.eqState) = D.volPot H.eqState * D.volExt H.eqState ∧
      D.entropy H.eqState + D.entropy H.eqState ≤ D.entropy (D.addState H.eqState (D.shearTransform H.eqState)) ∧
      (∀ (g : Int × Int), (0 : Int) ≤ onsagerQuad2D g) ∧
      (D.intensivePot nbrX + -(D.intensivePot H.eqState), D.intensivePot nbrY + -(D.intensivePot H.eqState)) = (-3, 2) ∧
      onsagerQuad2D (D.intensivePot nbrX + -(D.intensivePot H.eqState), D.intensivePot nbrY + -(D.intensivePot H.eqState)) = 68 ∧
      0 < onsagerQuad2D (D.intensivePot nbrX + -(D.intensivePot H.eqState), D.intensivePot nbrY + -(D.intensivePot H.eqState)) :=
  let H : CaeAxioms.Core.StaticEquilibriumEnsembleMeasureHyp Int (Int × Int × Int) Int CaeAxioms.Core.intOrderedValueDomain := {
    measureSpace := {
      meas := witnessThreePtMass 0 3 5
      empty_zero := witnessThreePtMass_empty 0 3 5
      nonneg := witnessThreePtMass_nonneg 0 3 5 (by decide) (by decide) (by decide)
      disjoint_add := witnessThreePtMass_disjoint_add 0 3 5
    }
    sampleRegion := fun x => (0 : Int) < x
    sampleMeas := witnessThreePtMass 0 3 5
    vMin := 2
    timeFree := witnessThermoTripleDual.inDom
    eqState := (2, (0, 5))
    sample_meas_law := fun _ => rfl
    vmin_pos := by decide
    sample_ge_vmin := by dsimp [CaeAxioms.Core.intOrderedValueDomain]; simp [witnessThreePtMass]
    eq_is_time_free := by dsimp [witnessThermoTripleDual]; decide
  }
  let hDual := CaeAxioms.Core.homogeneous_concave_entropy_intensive_potential_duality
    Int (Int × Int × Int) Int CaeAxioms.Core.intOrderedIntegralDomain H witnessThermoTripleDual (fun _ hs => hs)
  ⟨H, witnessThermoTripleDual, (1, (0, 10)), (5, (0, 9)),
   ⟨hDual.1,
    ⟨hDual.2.1,
     ⟨hDual.2.2.1,
      ⟨hDual.2.2.2.1,
       ⟨hDual.2.2.2.2.1,
        ⟨hDual.2.2.2.2.2.1,
         ⟨hDual.2.2.2.2.2.2,
          ⟨fun g => by
             unfold onsagerQuad2D
             have hSos :
                 4 * g.1 * g.1 + (-4) * g.1 * g.2 + 2 * g.2 * g.2 =
                   (2 * g.1 + -g.2) * (2 * g.1 + -g.2) + g.2 * g.2 := by
               rw [Int.add_mul, Int.mul_add, Int.mul_add]
               have hA0 : 4 * g.1 * g.1 = 4 * (g.1 * g.1) := Int.mul_assoc 4 g.1 g.1
               have hA : (2 * g.1) * (2 * g.1) = 4 * (g.1 * g.1) := by
                 rw [Int.mul_assoc 2 g.1 (2 * g.1), Int.mul_left_comm g.1 2 g.1, ← Int.mul_assoc 2 2]; rfl
               have hB : (2 * g.1) * (-g.2) = -(2 * (g.1 * g.2)) := by
                 rw [Int.mul_neg, Int.mul_assoc]
               have hC : (-g.2) * (2 * g.1) = -(2 * (g.1 * g.2)) := by
                 rw [Int.neg_mul, Int.mul_comm g.2 (2 * g.1), Int.mul_assoc]
               have hN : (-g.2) * (-g.2) = g.2 * g.2 := Int.neg_mul_neg g.2 g.2
               have hD : (-4) * g.1 * g.2 = -(4 * (g.1 * g.2)) := by
                 rw [Int.mul_assoc (-4) g.1 g.2, Int.neg_mul 4 (g.1 * g.2)]
               have hE : 2 * g.2 * g.2 = 2 * (g.2 * g.2) := Int.mul_assoc 2 g.2 g.2
               rw [hA0, hA, hB, hC, hN, hD, hE]
               omega
             rw [hSos]
             have hs1 : (0 : Int) ≤ (2 * g.1 + -g.2) * (2 * g.1 + -g.2) := int_sq_nonneg_w (2 * g.1 + -g.2)
             have hs2 : (0 : Int) ≤ g.2 * g.2 := int_sq_nonneg_w g.2
             omega,
           ⟨by decide, ⟨by decide, by decide⟩⟩⟩⟩⟩⟩⟩⟩⟩⟩⟩

private noncomputable def witnessTwoPtMass
    (p1 : Int) (w1 : Int) (p2 : Int) (w2 : Int) (E : CaeAxioms.Core.AbstractRegion Int) : Int :=
  @ite Int (E p1) (Classical.propDecidable (E p1)) w1 0 +
  @ite Int (E p2) (Classical.propDecidable (E p2)) w2 0

private theorem witnessTwoPtMass_empty (p1 : Int) (w1 : Int) (p2 : Int) (w2 : Int) :
    witnessTwoPtMass p1 w1 p2 w2 (fun _ => False) = 0 := by
  unfold witnessTwoPtMass; simp

private theorem witnessTwoPtMass_nonneg
    (p1 : Int) (w1 : Int) (p2 : Int) (w2 : Int)
    (hw1 : (0 : Int) ≤ w1) (hw2 : (0 : Int) ≤ w2) (E : CaeAxioms.Core.AbstractRegion Int) :
    (0 : Int) ≤ witnessTwoPtMass p1 w1 p2 w2 E := by
  unfold witnessTwoPtMass
  have h1 : (0 : Int) ≤ @ite Int (E p1) (Classical.propDecidable (E p1)) w1 0 := by
    by_cases hp : E p1 <;> simp [hp, hw1]
  have h2 : (0 : Int) ≤ @ite Int (E p2) (Classical.propDecidable (E p2)) w2 0 := by
    by_cases hp : E p2 <;> simp [hp, hw2]
  omega

private theorem witnessTwoPtMass_disjoint_add
    (p1 : Int) (w1 : Int) (p2 : Int) (w2 : Int)
    (E1 : CaeAxioms.Core.AbstractRegion Int) (E2 : CaeAxioms.Core.AbstractRegion Int)
    (hDisj : CaeAxioms.Core.Disjoint Int E1 E2) :
    witnessTwoPtMass p1 w1 p2 w2 (CaeAxioms.Core.DisjointUnion Int E1 E2) =
      witnessTwoPtMass p1 w1 p2 w2 E1 + witnessTwoPtMass p1 w1 p2 w2 E2 := by
  unfold witnessTwoPtMass
  rw [witnessIndicator_disjoint E1 E2 p1 w1 hDisj,
      witnessIndicator_disjoint E1 E2 p2 w2 hDisj]
  omega

/-- 晚绑定确认见证：跨集全局归一化统计量把确认集真解统计量 24 混入标定集统计量 3（合为 27 ≠ 3），且改变独立确认集即改写联合归一化值（27 ≠ 9），证否无泄漏盲测确认（耦合 CrossSplitTargetNormLeakageSpec）。 -/
theorem cross_split_global_norm_target_leakage_witness :
    ∃ (L1 L2 : CaeAxioms.Core.CrossSplitTargetNormLeakageSpec Int Int CaeAxioms.Core.intAdditiveCancelGroup),
      L1.splitStat L1.sep.calSet = 3 ∧
      L2.splitStat L2.sep.calSet = 3 ∧
      L1.splitStat (CaeAxioms.Core.DisjointUnion Int L1.sep.calSet L1.sep.valSet) = 27 ∧
      L2.splitStat (CaeAxioms.Core.DisjointUnion Int L2.sep.calSet L2.sep.valSet) = 9 ∧
      L1.splitStat (CaeAxioms.Core.DisjointUnion Int L1.sep.calSet L1.sep.valSet) ≠ L1.splitStat L1.sep.calSet ∧
      L1.splitStat (CaeAxioms.Core.DisjointUnion Int L1.sep.calSet L1.sep.valSet) ≠
        L2.splitStat (CaeAxioms.Core.DisjointUnion Int L2.sep.calSet L2.sep.valSet) :=
  let sep0 : CaeAxioms.Core.CalibrationValidationSeparation Int := {
    calSet := fun x => x = 1
    valSet := fun x => x = 2
    cal_nonempty := ⟨1, rfl⟩
    val_nonempty := ⟨2, rfl⟩
    strictly_disjoint := fun _ h1 h2 => (by decide : (1 : Int) ≠ 2) (Eq.trans (Eq.symm h1) h2)
  }
  let L1 : CaeAxioms.Core.CrossSplitTargetNormLeakageSpec Int Int CaeAxioms.Core.intAdditiveCancelGroup := {
    sep := sep0
    splitStat := witnessTwoPtMass 1 3 2 24
    stat_disjoint_add := witnessTwoPtMass_disjoint_add 1 3 2 24
    val_stat_nonzero := by simp [witnessTwoPtMass, sep0]
  }
  let L2 : CaeAxioms.Core.CrossSplitTargetNormLeakageSpec Int Int CaeAxioms.Core.intAdditiveCancelGroup := {
    sep := sep0
    splitStat := witnessTwoPtMass 1 3 2 6
    stat_disjoint_add := witnessTwoPtMass_disjoint_add 1 3 2 6
    val_stat_nonzero := by simp [witnessTwoPtMass, sep0]
  }
  let hLeak1 := CaeAxioms.Core.cross_split_target_normalization_leaks_validation_stat
    Int Int CaeAxioms.Core.intAdditiveCancelGroup L1
  ⟨L1, L2,
   ⟨by simp [L1, sep0, witnessTwoPtMass],
    ⟨by simp [L2, sep0, witnessTwoPtMass],
     ⟨by simp [L1, sep0, CaeAxioms.Core.DisjointUnion, witnessTwoPtMass],
      ⟨by simp [L2, sep0, CaeAxioms.Core.DisjointUnion, witnessTwoPtMass],
       ⟨hLeak1.2.1,
        by simp [L1, L2, sep0, CaeAxioms.Core.DisjointUnion, witnessTwoPtMass]⟩⟩⟩⟩⟩⟩

private theorem sumList_replicate_int (n : Nat) (c : Int) :
    CaeAxioms.Core.sumList Int CaeAxioms.Core.intOrderedValueDomain (List.replicate n c) = Int.ofNat n * c := by
  induction n with
  | zero =>
    dsimp [List.replicate, CaeAxioms.Core.sumList, CaeAxioms.Core.intOrderedValueDomain]
    exact Eq.symm (Int.zero_mul c)
  | succ k ih =>
    simp only [List.replicate, CaeAxioms.Core.sumList, CaeAxioms.Core.intOrderedValueDomain] at ih ⊢
    rw [ih]
    have hNat : Int.ofNat (k + 1) = Int.ofNat k + 1 := Int.natCast_add k 1
    rw [hNat, Int.add_mul, Int.one_mul, Int.add_comm]

/-- 晚绑定全周期成本见证：对任意正查询规模 n + 1 均构造共享查询列表长度为 n + 1 的 NoHyperReductionFineScanCostSpec 实例族 S(n)，经一般倒挂定理证得总基线成本 1000*(n+1) 严格小于总全周期成本 6000 + 1020*(n+1)，永不达摊销平衡。 -/
theorem no_hyper_reduction_fine_scan_lifecycle_inversion_witness :
    ∀ (n : Nat),
      ∃ (S : CaeAxioms.Core.NoHyperReductionFineScanCostSpec Int Int CaeAxioms.Core.intOrderedIntegralDomain),
        S.queries.length = n + 1 ∧
        CaeAxioms.Core.sumList Int CaeAxioms.Core.intOrderedValueDomain (List.map S.baseCost S.queries) =
          Int.ofNat (n + 1) * 1000 ∧
        CaeAxioms.Core.sumList Int CaeAxioms.Core.intOrderedValueDomain S.offlineCosts +
          CaeAxioms.Core.sumList Int CaeAxioms.Core.intOrderedValueDomain (List.map S.onlineCost S.queries) =
          6000 + Int.ofNat (n + 1) * 1020 ∧
        CaeAxioms.Core.sumList Int CaeAxioms.Core.intOrderedValueDomain (List.map S.baseCost S.queries) <
          CaeAxioms.Core.sumList Int CaeAxioms.Core.intOrderedValueDomain S.offlineCosts +
          CaeAxioms.Core.sumList Int CaeAxioms.Core.intOrderedValueDomain (List.map S.onlineCost S.queries) :=
  fun n =>
    let S : CaeAxioms.Core.NoHyperReductionFineScanCostSpec Int Int CaeAxioms.Core.intOrderedIntegralDomain := {
      queries := List.replicate (n + 1) (1 : Int)
      offlineCosts := [5000, 1000]
      fineScanOverhead := fun _ => 20
      onlineCost := fun _ => 1020
      baseCost := fun _ => 1000
      queries_nonempty := fun h => by simp [List.replicate] at h
      offline_pos := by decide
      fine_scan_nonneg := fun _ _ => by decide
      online_includes_fine_scan := fun _ _ => by decide
    }
    let hInv := CaeAxioms.Core.no_hyper_reduction_fine_scan_inverts_amortized_cost
      Int Int CaeAxioms.Core.intOrderedIntegralDomain S
    ⟨S,
     ⟨List.length_replicate,
      ⟨by
         change CaeAxioms.Core.sumList Int CaeAxioms.Core.intOrderedValueDomain (List.map (fun _ => (1000 : Int)) (List.replicate (n + 1) (1 : Int))) = Int.ofNat (n + 1) * 1000
         rw [List.map_replicate, sumList_replicate_int (n + 1) 1000],
       ⟨by
          change CaeAxioms.Core.sumList Int CaeAxioms.Core.intOrderedValueDomain [5000, 1000] +
            CaeAxioms.Core.sumList Int CaeAxioms.Core.intOrderedValueDomain (List.map (fun _ => (1020 : Int)) (List.replicate (n + 1) (1 : Int))) = 6000 + Int.ofNat (n + 1) * 1020
          rw [List.map_replicate, sumList_replicate_int (n + 1) 1020]
          have hOff : CaeAxioms.Core.sumList Int CaeAxioms.Core.intOrderedValueDomain [5000, 1000] = 6000 := by decide
          rw [hOff],
        hInv.2.2.1⟩⟩⟩⟩

/-- 有限计算机器正面见证：休眠图块 [0, 1, 2, 3] 在不动点步进下脏页写回总开销精确归零，而活跃图块 -1 发生状态更新并支付严格正写回代价 4（耦合 OutOfCoreDormantTileFixedPointSpec）。 -/
theorem out_of_core_dormant_tile_zero_dirty_pages_witness :
    ∃ (S : CaeAxioms.Core.OutOfCoreDormantTileFixedPointSpec Int Int Int CaeAxioms.Core.intOrderedValueDomain),
      CaeAxioms.Core.sumList Int CaeAxioms.Core.intOrderedValueDomain
        (List.map (fun t => S.writeCost t (t + 10)) [0, 1, 2, 3]) = 0 ∧
      S.stepTile (-1) 10 ≠ 10 ∧
      S.writeCost (-1) 10 = 4 ∧
      0 < S.writeCost (-1) 10 :=
  let S : CaeAxioms.Core.OutOfCoreDormantTileFixedPointSpec Int Int Int CaeAxioms.Core.intOrderedValueDomain := {
    isDormant := fun t => (0 : Int) ≤ t
    stepTile := fun t s => if (0 : Int) ≤ t then s else s + 1
    dirtyPageCost := fun s0 s1 => if s0 = s1 then 0 else 4
    writeCost := fun t s => if s = (if (0 : Int) ≤ t then s else s + 1) then 0 else 4
    dormant_fixed_point := fun t s ht => by simp [ht]
    zero_dirty_on_unchanged := fun _ => by simp
    write_cost_law := fun _ _ => rfl
  }
  let hDorm := CaeAxioms.Core.out_of_core_dormant_tiles_zero_dirty_writeback
    Int Int Int CaeAxioms.Core.intOrderedValueDomain S [0, 1, 2, 3] (fun t => t + 10)
    (fun t ht => by
      match t, ht with
      | _, List.Mem.head _ => decide
      | _, List.Mem.tail _ (List.Mem.head _) => decide
      | _, List.Mem.tail _ (List.Mem.tail _ (List.Mem.head _)) => decide
      | _, List.Mem.tail _ (List.Mem.tail _ (List.Mem.tail _ (List.Mem.head _))) => decide
      | _, List.Mem.tail _ (List.Mem.tail _ (List.Mem.tail _ (List.Mem.tail _ h))) => exact False.elim (nomatch h))
  ⟨S, ⟨hDorm.2.2, ⟨by decide, ⟨by decide, by decide⟩⟩⟩⟩

private theorem witness_int_abs_metric :
    CaeAxioms.Core.IsMetric Int Int CaeAxioms.Core.intOrderedValueDomain
      (fun a b => if a ≤ b then b + -a else a + -b) :=
  ⟨fun x y => by
     dsimp [CaeAxioms.Core.intOrderedValueDomain]
     by_cases h : x ≤ y <;> simp [h] <;> omega,
   fun x y => by
     dsimp [CaeAxioms.Core.intOrderedValueDomain]
     by_cases h : x ≤ y <;> simp [h] <;> omega,
   fun x y => by
     by_cases hxy : x ≤ y
     · by_cases hyx : y ≤ x
       · have heq : x = y := by omega
         subst heq; simp
       · simp [hxy, hyx]
     · have hyx : y ≤ x := by omega
       simp [hxy, hyx],
   fun x y z => by
     dsimp [CaeAxioms.Core.intOrderedValueDomain]
     by_cases hxz : x ≤ z <;> by_cases hxy : x ≤ y <;> by_cases hyz : y ≤ z <;>
       simp [hxz, hxy, hyz] <;> omega⟩

/-- 晚绑定确认正面见证：联立宏观正测度闭合连续框架假设（非恒定三点测度体积与状态依赖模型偏差，在 eqState=3 处取 5 ≤ 10）与赋距五层可识别偏差窗口链 (0, 1, 6, 7, 8, 9)（总偏差 9 ≤ 10、其余四层和 4 < 9），由反向三角不等式检出非零模型偏差并经共享等式直接传递至宏观闭合结构 H.modelFormBias。 -/
theorem macro_closure_five_layer_discrepancy_window_witness :
    ∃ (H : CaeAxioms.Core.MacroRelativeCompleteClosureHyp Int Int Int CaeAxioms.Core.intOrderedValueDomain)
      (W : CaeAxioms.Core.FiveLayerDiscrepancyWindowSpec Int Int CaeAxioms.Core.intOrderedValueDomain),
      H.modelFormBias H.branchBEnsemble.eqState = W.dist W.y1 W.y2 ∧
      H.tolBudget = W.budget ∧
      H.branchARegion.volOf H.branchBEnsemble.sampleRegion ≠ 0 ∧
      W.dist W.y0 W.y5 ≤ W.budget ∧
      W.dist W.y1 W.y2 ≤ W.budget ∧
      ¬ (H.modelFormBias H.branchBEnsemble.eqState ≤ 0) ∧
      H.modelFormBias H.branchBEnsemble.eqState ≠ 0 :=
  let H : CaeAxioms.Core.MacroRelativeCompleteClosureHyp Int Int Int CaeAxioms.Core.intOrderedValueDomain := {
    branchARegion := {
      inRegion := fun x => (0 : Int) < x
      samplePt := 1
      sample_in := by decide
      volOf := witnessThreePtMass 0 3 5
      vmin := 2
      vmin_pos := by decide
      vol_ge_vmin := by dsimp [CaeAxioms.Core.intOrderedValueDomain]; simp [witnessThreePtMass]
    }
    branchBEnsemble := {
      measureSpace := {
        meas := witnessThreePtMass 0 3 5
        empty_zero := witnessThreePtMass_empty 0 3 5
        nonneg := witnessThreePtMass_nonneg 0 3 5 (by decide) (by decide) (by decide)
        disjoint_add := witnessThreePtMass_disjoint_add 0 3 5
      }
      sampleRegion := fun x => (0 : Int) < x
      sampleMeas := witnessThreePtMass 0 3 5
      vMin := 2
      timeFree := fun s => (0 : Int) < s
      eqState := 3
      sample_meas_law := fun _ => rfl
      vmin_pos := by decide
      sample_ge_vmin := by dsimp [CaeAxioms.Core.intOrderedValueDomain]; simp [witnessThreePtMass]
      eq_is_time_free := by decide
    }
    modelFormBias := fun s => if s ≤ 2 then 4 else if s ≤ 4 then 5 else 6
    tolBudget := 10
    shared_region := rfl
    bias_nonneg := fun s _ => by
      dsimp [CaeAxioms.Core.intOrderedValueDomain]
      by_cases h1 : s ≤ 2
      · simp [h1]
      · by_cases h2 : s ≤ 4 <;> simp [h1, h2]
    bias_within_budget := fun s _ => by
      dsimp [CaeAxioms.Core.intOrderedValueDomain]
      by_cases h1 : s ≤ 2
      · simp [h1]
      · by_cases h2 : s ≤ 4 <;> simp [h1, h2]
  }
  let W : CaeAxioms.Core.FiveLayerDiscrepancyWindowSpec Int Int CaeAxioms.Core.intOrderedValueDomain := {
    dist := fun a b => if a ≤ b then b + -a else a + -b
    y0 := 0
    y1 := 1
    y2 := 6
    y3 := 7
    y4 := 8
    y5 := 9
    budget := 10
    dist_metric := witness_int_abs_metric
    layer_sum_within_budget := by decide
  }
  let hMac := CaeAxioms.Core.macro_relative_complete_closure_budget_nonneg Int Int Int CaeAxioms.Core.intOrderedValueDomain H
  let hEnv := CaeAxioms.Core.five_layer_discrepancy_window_envelope_and_model_detect Int Int CaeAxioms.Core.intOrderedValueDomain W
  let hBud := CaeAxioms.Core.five_layer_discrepancy_window_within_budget Int Int CaeAxioms.Core.intOrderedValueDomain W
  let hDet := hEnv.2 (by decide)
  let hShared : H.modelFormBias H.branchBEnsemble.eqState = W.dist W.y1 W.y2 := by decide
  let hBiasNotLe0 : ¬ (H.modelFormBias H.branchBEnsemble.eqState ≤ 0) :=
    Eq.mp (congrArg (fun v => ¬ (v ≤ (0 : Int))) (Eq.symm hShared)) hDet.1
  let hBiasNe0 : H.modelFormBias H.branchBEnsemble.eqState ≠ 0 :=
    Eq.mp (congrArg (fun v => v ≠ (0 : Int)) (Eq.symm hShared)) hDet.2
  ⟨H, W, ⟨hShared, ⟨rfl, ⟨hMac.2.2.2, ⟨hBud.1, ⟨hBud.2, ⟨hBiasNotLe0, hBiasNe0⟩⟩⟩⟩⟩⟩⟩

/-- 混沌与多尺度见证：有限观测窗两条相异重排轨迹 (2, 3) 与 (3, 2) 具备完全相同的一阶未归一化幂和 5 与二阶未归一化幂和 13，经有限孔径商映射不可分辨，任何经该孔径分解的判据均无法确认真解轨线（耦合 FiniteWindowApertureSpec）。 -/
theorem finite_aperture_window_rearrangement_nonconfirmable_witness :
    ∃ (S : CaeAxioms.Core.FiniteWindowApertureSpec (Int × Int) (Int × Int) Int Int CaeAxioms.Core.intAdditiveCancelGroup CaeAxioms.Core.intAdditiveCancelGroup),
      S.trajTrue = (2, 3) ∧
      S.rearrange S.trajTrue = (3, 2) ∧
      S.apertureObs S.trajTrue = (5, 13) ∧
      S.apertureObs (S.rearrange S.trajTrue) = (5, 13) ∧
      (∀ (pred : Int × Int → Prop),
        CaeAxioms.Core.FactorsThrough (Int × Int) (Int × Int) S.apertureObs pred →
        ¬ (∀ (u : Int × Int), pred u ↔ u = S.trajTrue)) :=
  let S : CaeAxioms.Core.FiniteWindowApertureSpec (Int × Int) (Int × Int) Int Int CaeAxioms.Core.intAdditiveCancelGroup CaeAxioms.Core.intAdditiveCancelGroup := {
    sys := {
      evolRes := fun p => p.1 + p.2 + -5
      algConstraint := fun p => p.1 * p.1 + p.2 * p.2 + -13
      isSolution := fun p => p.1 + p.2 + -5 = 0 ∧ p.1 * p.1 + p.2 * p.2 + -13 = 0
      sol_iff_zero_res := fun _ => ⟨fun h => h, fun h => h⟩
    }
    apertureObs := fun p => (p.1 + p.2, p.1 * p.1 + p.2 * p.2)
    rearrange := fun p => (p.2, p.1)
    trajTrue := (2, 3)
    true_zero_res := ⟨by decide, by decide⟩
    rearrange_preserves_res := fun u h1 h2 => by
      dsimp [CaeAxioms.Core.intAdditiveCancelGroup] at h1 h2 ⊢
      constructor <;> omega
    rearrange_distinct := by decide
    rearrange_same_aperture := by decide
  }
  ⟨S,
   ⟨rfl,
    ⟨by decide,
     ⟨by decide,
      ⟨by decide,
       fun pred hFac =>
         (CaeAxioms.Core.finite_aperture_window_nonconfirmable
            (Int × Int) (Int × Int) Int Int CaeAxioms.Core.intAdditiveCancelGroup CaeAxioms.Core.intAdditiveCancelGroup
            S pred hFac).2.2⟩⟩⟩⟩⟩

private def quadStep (u : Int) : Int :=
  2 * u + u * u

private def linTruncStep (u : Int) : Int :=
  2 * u

/-- 连续演化见证：非线性二次推进 quadStep u = 2*u + u^2 与线性截断 linTruncStep u = 2*u 在同一 FiniteOrderTruncationNonclosureSpec 的截断根 S.truncRoot = 1 上耦合，三步演化分别达 255 与 8（偏差 247），且截断根因非零高阶耦合余项违背母系统方程。 -/
theorem finite_order_truncation_higher_coupling_divergence_witness :
    ∃ (S : CaeAxioms.Core.FiniteOrderTruncationNonclosureSpec Int Int CaeAxioms.Core.intAdditiveCancelGroup),
      S.truncRoot = 1 ∧
      quadStep (quadStep (quadStep S.truncRoot)) = 255 ∧
      linTruncStep (linTruncStep (linTruncStep S.truncRoot)) = 8 ∧
      quadStep (quadStep (quadStep S.truncRoot)) + -(linTruncStep (linTruncStep (linTruncStep S.truncRoot))) = 247 ∧
      S.fullSys.evolRes S.truncRoot = S.higherCoupling S.truncOrder S.truncRoot ∧
      S.fullSys.evolRes S.truncRoot ≠ 0 ∧
      ¬ S.fullSys.isSolution S.truncRoot :=
  let S : CaeAxioms.Core.FiniteOrderTruncationNonclosureSpec Int Int CaeAxioms.Core.intAdditiveCancelGroup := {
    fullSys := {
      evolRes := fun u => quadStep u + -2
      algConstraint := fun _ => 0
      isSolution := fun u => quadStep u + -2 = 0 ∧ (0 : Int) = 0
      sol_iff_zero_res := fun _ => ⟨fun h => h, fun h => h⟩
    }
    truncOp := fun k u => Int.ofNat k * (linTruncStep u + -2)
    higherCoupling := fun k u =>
      (1 + -(Int.ofNat k)) * (linTruncStep u + -2) + (quadStep u + -(linTruncStep u))
    truncOrder := 1
    truncRoot := 1
    order_positive := by decide
    exact_hierarchy := fun k u _ => by
      dsimp only [CaeAxioms.Core.intAdditiveCancelGroup]
      have hDist :
          Int.ofNat k * (linTruncStep u + -2) + (1 + -(Int.ofNat k)) * (linTruncStep u + -2) =
            (Int.ofNat k + (1 + -(Int.ofNat k))) * (linTruncStep u + -2) :=
        Eq.symm (Int.add_mul (Int.ofNat k) (1 + -(Int.ofNat k)) (linTruncStep u + -2))
      have hCoef : Int.ofNat k + (1 + -(Int.ofNat k)) = 1 := by omega
      have hComb :
          Int.ofNat k * (linTruncStep u + -2) + (1 + -(Int.ofNat k)) * (linTruncStep u + -2) =
            linTruncStep u + -2 := by
        rw [hDist, hCoef, Int.one_mul]
      rw [← Int.add_assoc, hComb]
      omega
    trunc_root_zero := by decide
    higher_coupling_nonzero := by decide
  }
  let hThm := CaeAxioms.Core.finite_order_truncation_nonclosure_violates_full_system
    Int Int CaeAxioms.Core.intAdditiveCancelGroup S
  ⟨S, ⟨rfl, ⟨by decide, ⟨by decide, ⟨by decide, ⟨hThm.1, ⟨hThm.2.1, hThm.2.2.1⟩⟩⟩⟩⟩⟩⟩

/-- 有限计算机器见证：核心演化门代价仅 4 远低于基线 120，但叠加稠密态制备代价 64 与有限孔径读出采样下界 100 后全链路总代价达 168 > 120（耦合 EndToEndPipelineCostLowerBoundSpec）。 -/
theorem quantum_prep_postselect_readout_lower_bound_witness :
    ∃ (C : CaeAxioms.Core.EndToEndPipelineCostLowerBoundSpec Int CaeAxioms.Core.intOrderedValueDomain)
      (cBase : Int),
      C.cEvol < cBase ∧
      cBase < C.cPrep + C.cRead ∧
      CaeAxioms.Core.sumList Int CaeAxioms.Core.intOrderedValueDomain [C.cPrep, C.cEvol, C.cRead] = 168 ∧
      cBase < CaeAxioms.Core.sumList Int CaeAxioms.Core.intOrderedValueDomain [C.cPrep, C.cEvol, C.cRead] ∧
      ¬ (CaeAxioms.Core.sumList Int CaeAxioms.Core.intOrderedValueDomain [C.cPrep, C.cEvol, C.cRead] ≤ cBase) :=
  let C : CaeAxioms.Core.EndToEndPipelineCostLowerBoundSpec Int CaeAxioms.Core.intOrderedValueDomain := {
    cPrep := 64
    cEvol := 4
    cRead := 100
    prep_nonneg := by decide
    evol_nonneg := by decide
    read_nonneg := by decide
  }
  let hThm := CaeAxioms.Core.end_to_end_prep_evol_readout_lower_bound
    Int CaeAxioms.Core.intOrderedValueDomain C 120 (by decide)
  ⟨C, 120, ⟨by decide, ⟨by decide, ⟨by decide, ⟨hThm.2.2.2.1, hThm.2.2.2.2⟩⟩⟩⟩⟩

private def galileanBoost (v : Int) (e : Int × Int) : Int × Int :=
  (e.1, e.2 + v * e.1)

private def euclid4DSq (e : Int × Int) : Int :=
  e.1 * e.1 + e.2 * e.2

/-- 时空几何见证：在共享事件载体 Int × Int 上构造 GalileanFoliatedSpacetimeHyp，于非零同时刻 t = 2 取事件 evt1=(2, 0) 与 evt2=(2, 3)，伽利略常速平动 v = 3 将两事件真实平移为 (2, 6) 与 (2, 9)（均改变位置）同时共同平移在空间间隔中精确抵消保持空间配对 9 不变，却将非同时事件 (2, 1) 的四维欧氏平方距离由 5 畸变为 53（53 ≠ 5）。 -/
theorem galilean_boost_breaks_4d_euclidean_distance_witness :
    ∃ (H : CaeAxioms.Core.GalileanFoliatedSpacetimeHyp (Int × Int) Int Int Int CaeAxioms.Core.intAdditiveCancelGroup CaeAxioms.Core.intOrderedValueDomain)
      (eNonSim : Int × Int),
      H.timeProj (galileanBoost 3 eNonSim) = H.timeProj eNonSim ∧
      euclid4DSq eNonSim = 5 ∧
      euclid4DSq (galileanBoost 3 eNonSim) = 53 ∧
      euclid4DSq (galileanBoost 3 eNonSim) ≠ euclid4DSq eNonSim ∧
      galileanBoost 3 H.evt1 ≠ H.evt1 ∧
      galileanBoost 3 H.evt2 ≠ H.evt2 ∧
      H.leafDiff (galileanBoost 3 H.evt1) (galileanBoost 3 H.evt2) = H.leafDiff H.evt1 H.evt2 ∧
      H.curvOp H.spatialMetric.tensor.pair = 0 ∧
      H.spatialMetric.tensor.pair (H.leafDiff H.evt1 H.evt1) (H.leafDiff H.evt1 H.evt1) = 0 ∧
      H.spatialMetric.tensor.pair (H.leafDiff (galileanBoost 3 H.evt1) (galileanBoost 3 H.evt2))
        (H.leafDiff (galileanBoost 3 H.evt1) (galileanBoost 3 H.evt2)) = 9 ∧
      0 < H.spatialMetric.tensor.pair (H.leafDiff H.evt1 H.evt2) (H.leafDiff H.evt1 H.evt2) :=
  let H : CaeAxioms.Core.GalileanFoliatedSpacetimeHyp (Int × Int) Int Int Int CaeAxioms.Core.intAdditiveCancelGroup CaeAxioms.Core.intOrderedValueDomain := {
    timeProj := fun e => e.1
    leafDiff := fun a b => b.2 + -a.2
    spatialMetric := {
      tensor := {
        zeroVec := 0
        vAdd := fun x y => x + y
        pair := fun x y => x * y
        pair_symm := Int.mul_comm
        pair_zero_left := fun y => Int.zero_mul y
        pair_add_left := fun u w z => Int.add_mul u w z
      }
      zero_align := rfl
      pos_definite := fun v hNe => by
        dsimp [CaeAxioms.Core.intOrderedValueDomain]
        exact int_sq_pos_of_ne_zero v hNe
    }
    curvOp := fun p => p 1 1 + -1
    evt1 := (2, 0)
    evt2 := (2, 3)
    same_leaf := rfl
    self_zero_disp := fun e => by dsimp; omega
    simultaneous_sep_nonzero := fun a b hTime hNe hEq => by
      cases a with | mk t1 x1 =>
      cases b with | mk t2 x2 =>
      dsimp at hTime hEq
      have hx : x1 = x2 := by omega
      subst hTime
      subst hx
      exact hNe rfl
    foliated_zero_curv := by decide
  }
  let hThm := CaeAxioms.Core.galilean_foliated_spacetime_zero_curvature_and_self_null
    (Int × Int) Int Int Int CaeAxioms.Core.intAdditiveCancelGroup CaeAxioms.Core.intOrderedValueDomain H (by decide)
  ⟨H, (2, 1),
   ⟨by decide,
    ⟨by decide,
     ⟨by decide,
      ⟨by decide,
       ⟨by decide,
        ⟨by decide,
         ⟨by decide,
          ⟨hThm.1, ⟨hThm.2.1, ⟨by decide, hThm.2.2.1⟩⟩⟩⟩⟩⟩⟩⟩⟩⟩⟩

private noncomputable def witnessMetricVolSpec :
    CaeAxioms.Core.MetricInducedVolumeMeasureSpec Int Int Int CaeAxioms.Core.intOrderedIntegralDomain := {
  metric := {
    tensor := {
      zeroVec := 0
      vAdd := fun x y => x + y
      pair := fun x y => x * y
      pair_symm := Int.mul_comm
      pair_zero_left := fun y => Int.zero_mul y
      pair_add_left := fun u w z => Int.add_mul u w z
    }
    zero_align := rfl
    pos_definite := fun v hNe => by
      dsimp [CaeAxioms.Core.intOrderedValueDomain]
      exact int_sq_pos_of_ne_zero v hNe
  }
  volMeas := {
    meas := witnessTwoPtMass 1 24 4 60
    empty_zero := witnessTwoPtMass_empty 1 24 4 60
    nonneg := witnessTwoPtMass_nonneg 1 24 4 60 (by decide) (by decide)
    disjoint_add := witnessTwoPtMass_disjoint_add 1 24 4 60
  }
  rawMeas1 := {
    meas := witnessTwoPtMass 1 6 4 15
    empty_zero := witnessTwoPtMass_empty 1 6 4 15
    nonneg := witnessTwoPtMass_nonneg 1 6 4 15 (by decide) (by decide)
    disjoint_add := witnessTwoPtMass_disjoint_add 1 6 4 15
  }
  rawMeas2 := {
    meas := witnessTwoPtMass 0 2 1 5
    empty_zero := witnessTwoPtMass_empty 0 2 1 5
    nonneg := witnessTwoPtMass_nonneg 0 2 1 5 (by decide) (by decide)
    disjoint_add := witnessTwoPtMass_disjoint_add 0 2 1 5
  }
  basisVec := 2
  chartMap := fun p => 3 * p + 1
  chartJacobian := 3
  basis_nonzero := by decide
  jacobian_pos := by decide
  vol_chart1_law := fun A => by
    dsimp [CaeAxioms.Core.intOrderedIntegralDomain, CaeAxioms.Core.intIntegralDomain, witnessTwoPtMass]
    by_cases h1 : A 1 <;> by_cases h4 : A 4 <;> simp [h1, h4]
  raw_chart_scaling := fun A => by
    dsimp [CaeAxioms.Core.intOrderedIntegralDomain, CaeAxioms.Core.intIntegralDomain, witnessTwoPtMass]
    by_cases h1 : A 1 <;> by_cases h4 : A 4 <;> simp [h1, h4]
}

private def affinePullbackUnweighted (a : Int) (b : Int) : Int :=
  (3 * b * b + 2 * b) + -(3 * a * a + 2 * a)

private noncomputable def affinePullbackWeighted (a : Int) (b : Int) : Int :=
  witnessMetricVolSpec.chartJacobian * affinePullbackUnweighted a b

/-- 微分几何见证：仿射缩放图卡变换 x = φ(y) = 3y + 1（y ∈ [0, 1] 映至 x ∈ [1, 4]，恒定雅可比 chartJacobian = 3）下，对被积函数 f(x) = 2x 精确积分 ∫_1^4 2x dx = 15；带雅可比拉回积分 affinePullbackWeighted 0 1 = 3 * 5 = 15 与省略雅可比无权拉回积分 affinePullbackUnweighted 0 1 = 5 严格失配，且非单位雅可比导致无权重坐标测度 rawMeas1 ≠ rawMeas2。 -/
theorem unweighted_chart_pullback_integral_mismatch_witness :
    affinePullbackUnweighted 0 1 = 5 ∧
    affinePullbackWeighted 0 1 = 15 ∧
    affinePullbackWeighted 0 1 =
      (witnessMetricVolSpec.chartMap 1) * (witnessMetricVolSpec.chartMap 1) +
        -((witnessMetricVolSpec.chartMap 0) * (witnessMetricVolSpec.chartMap 0)) ∧
    affinePullbackUnweighted 0 1 ≠ affinePullbackWeighted 0 1 ∧
    witnessMetricVolSpec.rawMeas1.meas (fun x => x = 1) ≠
      witnessMetricVolSpec.rawMeas2.meas (fun p => witnessMetricVolSpec.chartMap p = 1) :=
  let A : CaeAxioms.Core.AbstractRegion Int := fun x => x = 1
  let Rest : CaeAxioms.Core.AbstractRegion Int := fun x => x = 4
  let hDisj : CaeAxioms.Core.Disjoint Int A Rest :=
    fun _ h1 h2 => (by decide : (1 : Int) ≠ 4) (Eq.trans (Eq.symm h1) h2)
  let hThm := CaeAxioms.Core.metric_induced_volume_pullback_invariant_and_positive_weight
    Int Int Int CaeAxioms.Core.intOrderedIntegralDomain witnessMetricVolSpec A Rest hDisj
  ⟨by decide,
   ⟨rfl,
    ⟨rfl,
     ⟨by dsimp [affinePullbackUnweighted, affinePullbackWeighted, witnessMetricVolSpec]; decide,
      hThm.2.2.2.2.2 (by decide) (by dsimp [witnessMetricVolSpec, A]; simp [witnessTwoPtMass])⟩⟩⟩⟩

/-- 微分几何正面见证：赋予正定黎曼度规与仿射图卡 φ(p) = 3p + 1 的恒定雅可比体积密度权重 3 后（耦合 MetricInducedVolumeMeasureSpec，将 {0, 1} 映为 {1, 4}），度规权重 4 > 0、联合密度权重 12 > 0，体积测度跨不交扩张单调（24 ≤ 84）且图卡拉回精确守恒（24 = 12 * 2）。 -/
theorem metric_induced_volume_measure_pullback_invariance_witness :
    let A : CaeAxioms.Core.AbstractRegion Int := fun x => x = 1
    let Rest : CaeAxioms.Core.AbstractRegion Int := fun x => x = 4
    0 < witnessMetricVolSpec.metric.tensor.pair witnessMetricVolSpec.basisVec witnessMetricVolSpec.basisVec ∧
    0 < witnessMetricVolSpec.metric.tensor.pair witnessMetricVolSpec.basisVec witnessMetricVolSpec.basisVec *
          witnessMetricVolSpec.chartJacobian ∧
    witnessMetricVolSpec.volMeas.meas A = 24 ∧
    witnessMetricVolSpec.volMeas.meas (CaeAxioms.Core.DisjointUnion Int A Rest) = 84 ∧
    witnessMetricVolSpec.volMeas.meas A ≤ witnessMetricVolSpec.volMeas.meas (CaeAxioms.Core.DisjointUnion Int A Rest) ∧
    witnessMetricVolSpec.volMeas.meas A =
      (witnessMetricVolSpec.metric.tensor.pair witnessMetricVolSpec.basisVec witnessMetricVolSpec.basisVec *
        witnessMetricVolSpec.chartJacobian) *
      witnessMetricVolSpec.rawMeas2.meas (fun p => A (witnessMetricVolSpec.chartMap p)) :=
  let A : CaeAxioms.Core.AbstractRegion Int := fun x => x = 1
  let Rest : CaeAxioms.Core.AbstractRegion Int := fun x => x = 4
  let hDisj : CaeAxioms.Core.Disjoint Int A Rest :=
    fun _ h1 h2 => (by decide : (1 : Int) ≠ 4) (Eq.trans (Eq.symm h1) h2)
  let hThm := CaeAxioms.Core.metric_induced_volume_pullback_invariant_and_positive_weight
    Int Int Int CaeAxioms.Core.intOrderedIntegralDomain witnessMetricVolSpec A Rest hDisj
  ⟨hThm.1,
   ⟨hThm.2.1,
    ⟨by dsimp [witnessMetricVolSpec, A]; simp [witnessTwoPtMass],
     ⟨by dsimp [witnessMetricVolSpec, A, Rest]; simp [witnessTwoPtMass, CaeAxioms.Core.DisjointUnion],
      ⟨hThm.2.2.2.1, hThm.2.2.2.2.1⟩⟩⟩⟩⟩

end CaeAxioms.Witnesses
