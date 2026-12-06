-- Copyright 2026 Xinyu Li (Xinyu-Li-1997)
-- SPDX-License-Identifier: Apache-2.0
/-
  MathSignatures.lean
  第 1 层（形式数学与有限计算标准签名库）纯核 Lean 4 标准签名库（仅依赖内置 Init 核心并导入 SequentCore）：
  - 预序泛函子水平集窄输出签名 SublevelMember 与带参考点校准的度量强制桥接 CoerciveBridgeSig
  - 正容差下无强制桥接单步严格泛函压缩不蕴含度量逼近的反模型定理 unbridged_contraction_not_entails_accuracy
  - 值域残差向定义域误差转换的逆稳定性签名 InverseStabilitySig 与无单射时零残差多解反模型
  - 无穷论域逐点收敛量词序不蕴含一致收敛量词序定理 pointwise_not_uniform_quantifier_order
  - 由线性性与零核导出的幂等投影保基分量定理 idempotent_proj_preserves_base_component 与弯曲切空间外推反模型
-/

import SequentCore

set_option autoImplicit false
universe u

namespace CaeAxioms.MathSignatures

open CaeAxioms.SequentCore

abbrev SublevelMember {α : Type u} (dom : α → Prop) (phi : α → Int) (u1 u0 : α) : Prop :=
  dom u0 ∧ dom u1 ∧ phi u1 ≤ phi u0

private theorem int_sq_nonneg (a : Int) : (0 : Int) ≤ a * a :=
  match Int.lt_trichotomy 0 a with
  | Or.inl hPos => Int.le_of_lt (Int.mul_pos hPos hPos)
  | Or.inr (Or.inl hZero) =>
    Eq.mpr
      (congrArg (fun t => (0 : Int) ≤ t)
        (Eq.trans (congrArg (fun z => z * z) (Eq.symm hZero)) (Int.mul_zero 0)))
      (Int.le_refl 0)
  | Or.inr (Or.inr hNeg) =>
    let hNegPos : (0 : Int) < -a := Int.neg_pos_of_neg hNeg
    Eq.mp
      (congrArg (fun t => (0 : Int) ≤ t) (Int.neg_mul_neg a a))
      (Int.le_of_lt (Int.mul_pos hNegPos hNegPos))

private theorem int_add_le_add_right (a b c : Int) (hab : a ≤ b) : a + c ≤ b + c :=
  match Int.lt_trichotomy a b with
  | Or.inl hlt =>
    let h1 : c + a < c + b := Int.add_lt_add_left hlt c
    let h2 : a + c < c + b := Eq.mp (congrArg (fun t => t < c + b) (Int.add_comm c a)) h1
    let h3 : a + c < b + c := Eq.mp (congrArg (fun t => a + c < t) (Int.add_comm c b)) h2
    Int.le_of_lt h3
  | Or.inr (Or.inl heq) =>
    Eq.mp (congrArg (fun t => a + c ≤ t + c) heq) (Int.le_refl (a + c))
  | Or.inr (Or.inr hgt) =>
    False.elim (Int.not_le.mpr hgt hab)

structure CoerciveBridgeSig (α : Type u) where
  dom : α → Prop
  uStar : α
  phi : α → Int
  errMeas : α → Int
  epsBound : Int
  eps_pos : (0 : Int) < epsBound
  err_nonneg : ∀ z : α, dom z → (0 : Int) ≤ errMeas z
  err_zero_star : errMeas uStar = 0
  coercive_gap : ∀ z : α, dom z → errMeas z ≤ phi z + -(phi uStar)

theorem coerciveBridgeSig_nonempty : Nonempty (CoerciveBridgeSig Int) :=
  ⟨{
    dom := fun x => (0 : Int) ≤ x
    uStar := 0
    phi := fun x => x * x
    errMeas := fun x => x * x
    epsBound := 1
    eps_pos := by decide
    err_nonneg := fun z _ => int_sq_nonneg z
    err_zero_star := by decide
    coercive_gap := fun z _ =>
      Eq.mpr
        (congrArg (fun t => z * z ≤ z * z + t) (by decide : -((0 : Int) * 0) = 0))
        (Eq.mpr
          (congrArg (fun t => z * z ≤ t) (Int.add_zero (z * z)))
          (Int.le_refl (z * z)))
  }⟩

structure InverseStabilitySig (α : Type u) where
  dom : α → Prop
  resNorm : α → Int
  errNorm : α → Int
  stabConst : Int
  stab_pos : (0 : Int) < stabConst
  err_le_res : ∀ u : α, dom u → errNorm u ≤ stabConst * resNorm u

theorem inverseStabilitySig_nonempty : Nonempty (InverseStabilitySig Int) :=
  ⟨{
    dom := fun x => (0 : Int) ≤ x
    resNorm := fun x => x * x
    errNorm := fun x => 1 * (x * x)
    stabConst := 1
    stab_pos := by decide
    err_le_res := fun u _ => Int.le_refl (1 * (u * u))
  }⟩

structure IdempotentProjSig (V : Type u) where
  zero : V
  proj : V → V
  add : V → V → V
  add_zero : ∀ v : V, add v zero = v
  idem : ∀ v : V, proj (proj v) = proj v
  proj_add : ∀ u w : V, proj (add u w) = add (proj u) (proj w)

abbrev InProjKer {V : Type u} (P : IdempotentProjSig V) (w : V) : Prop :=
  P.proj w = P.zero

theorem idempotentProjSig_nonempty : Nonempty (IdempotentProjSig (Int × Int)) :=
  ⟨{
    zero := (0, 0)
    proj := fun p => (p.1, 0)
    add := fun p q => (p.1 + q.1, p.2 + q.2)
    add_zero := fun v =>
      match v with
      | (v1, v2) =>
        Eq.trans
          (congrArg (fun a => (a, v2 + 0)) (Int.add_zero v1))
          (congrArg (fun b => (v1, b)) (Int.add_zero v2))
    idem := fun _ => rfl
    proj_add := fun u w =>
      match u, w with
      | (u1, _), (w1, _) =>
        congrArg (fun b => (u1 + w1, b)) (by decide : (0 : Int) = 0 + 0)
  }⟩

private theorem nat_succ_not_le_self : ∀ n : Nat, ¬ (Nat.succ n ≤ n)
  | 0, h => Nat.not_lt_zero 0 h
  | Nat.succ k, h => nat_succ_not_le_self k (Nat.le_of_succ_le_succ h)

theorem preorder_monotone_narrow_sublevel {α : Type u}
    (dom : α → Prop) (phi : α → Int) (u0 u1 : α)
    (h0 : dom u0) (h1 : dom u1) (hLe : phi u1 ≤ phi u0) :
    SublevelMember dom phi u1 u0 :=
  ⟨h0, ⟨h1, hLe⟩⟩

theorem coercive_bridge_sublevel_to_error {α : Type u}
    (B : CoerciveBridgeSig α) (u0 u1 : α)
    (hSub : SublevelMember B.dom B.phi u1 u0)
    (hInit : B.phi u0 + -(B.phi B.uStar) ≤ B.epsBound) :
    B.errMeas u1 ≤ B.epsBound :=
  let hGap : B.phi u1 + -(B.phi B.uStar) ≤ B.phi u0 + -(B.phi B.uStar) :=
    int_add_le_add_right (B.phi u1) (B.phi u0) (-(B.phi B.uStar)) hSub.2.2
  Int.le_trans (B.coercive_gap u1 hSub.2.1) (Int.le_trans hGap hInit)

theorem unbridged_contraction_not_entails_accuracy :
    ∃ (dom : Int → Prop) (phi errMeas : Int → Int) (eps u0 u1 : Int),
      (0 : Int) < eps ∧
      SublevelMember dom phi u1 u0 ∧
      phi u1 < phi u0 ∧
      ¬ (errMeas u1 ≤ eps) :=
  ⟨fun _ => (0 : Int) ≤ 1,
   fun x => x * x,
   fun x => (x + -2) * (x + -2),
   1,
   2,
   0,
   ⟨by decide,
    ⟨⟨by decide, ⟨by decide, by decide⟩⟩,
     ⟨by decide, by decide⟩⟩⟩⟩

theorem inverse_stability_residual_to_error {α : Type u}
    (S : InverseStabilitySig α) (u : α) (tol : Int)
    (hDom : S.dom u) (hRes : S.stabConst * S.resNorm u ≤ tol) :
    S.errNorm u ≤ tol :=
  Int.le_trans (S.err_le_res u hDom) hRes

theorem zero_residual_without_injectivity_not_unique :
    ∃ (R : Int → Int) (u uStar : Int),
      R u = 0 ∧ R uStar = 0 ∧ u ≠ uStar :=
  ⟨fun x => x * (x + -1), 0, 1, ⟨by decide, ⟨by decide, by decide⟩⟩⟩

theorem pointwise_not_uniform_quantifier_order :
    ∃ (Close : Nat → Nat → Prop),
      (∀ x : Nat, ∃ N : Nat, ∀ n : Nat, N ≤ n → Close x n) ∧
      ¬ (∃ N : Nat, ∀ x : Nat, ∀ n : Nat, N ≤ n → Close x n) :=
  ⟨fun x n => x ≤ n,
   ⟨fun x => ⟨x, fun _ hNn => hNn⟩,
    fun ⟨N, hUnif⟩ => nat_succ_not_le_self N (hUnif (Nat.succ N) N (Nat.le_refl N))⟩⟩

theorem idempotent_proj_preserves_base_component {V : Type u}
    (P : IdempotentProjSig V) (u w : V) (hw : InProjKer P w) :
    P.proj (P.add u w) = P.proj u :=
  Eq.trans
    (P.proj_add u w)
    (Eq.trans (congrArg (fun z => P.add (P.proj u) z) hw) (P.add_zero (P.proj u)))

theorem curved_parabola_chord_midpoint_off_manifold :
    ∃ (x1 x2 : Int),
      x1 ≠ x2 ∧ (x1 + x2) * (x1 + x2) ≠ 2 * (x1 * x1 + x2 * x2) :=
  ⟨0, 2, ⟨by decide, by decide⟩⟩

theorem local_tangent_global_extrapolation_refuted :
    ∃ (onManifold inLocalPatch : Int × Int → Prop) (tangentApprox : Int → Int),
      (∀ p : Int × Int, onManifold p ∧ inLocalPatch p → p.2 = tangentApprox p.1) ∧
      (∃ q : Int × Int, onManifold q ∧ q.2 ≠ tangentApprox q.1) :=
  ⟨fun p => p.2 = p.1 * p.1,
   fun p => p.1 = 0,
   fun _ => 0,
   ⟨fun p ⟨hMan, hLoc⟩ =>
      Eq.trans hMan (Eq.trans (congrArg (fun z => z * z) hLoc) (by decide : (0 : Int) * 0 = 0)),
    ⟨(2, 4), ⟨by decide, by decide⟩⟩⟩⟩

end CaeAxioms.MathSignatures
