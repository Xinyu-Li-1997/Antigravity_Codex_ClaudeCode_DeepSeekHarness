-- Copyright 2026 Xinyu Li (Xinyu-Li-1997)
-- SPDX-License-Identifier: Apache-2.0
/-
  MechanicsSignatures.lean
  第 2M 层（正测度理性力学与热力学签名库）纯核 Lean 4 标准签名库（仅依赖内置 Init 核心并导入 SequentCore、MathSignatures）：
  - 正测度硬下界控制体载体签名 PosMeasureCarrier（V >= V_min > 0, M > 0）
  - 内部横截交换反对称精确抵消与含相变对流质量通量的全称非零压差阻断定理 phase_change_blocks_zero_pressure_jump
  - 可逆绝热向量场零熵产生等式签名 ReversibleAdiabaticSig（排除无耗散算子上的严格单调不等式）
  - 正测度有限差 Onsager 半正定交换算子非负耗散率定理 onsager_finite_diff_dissipation_nonneg
  - 可逆保熵对合演化严格压缩局部坐标泛函的正交解耦定理 functional_contraction_decoupled_from_dissipation
-/

import SequentCore
import MathSignatures

set_option autoImplicit false
universe u

namespace CaeAxioms.MechanicsSignatures

open CaeAxioms.SequentCore
open CaeAxioms.MathSignatures

structure PosMeasureCarrier where
  vol : Int
  vmin : Int
  mass : Int
  vmin_pos : (0 : Int) < vmin
  vol_ge_vmin : vmin ≤ vol
  mass_pos : (0 : Int) < mass

theorem posMeasureCarrier_nonempty : Nonempty PosMeasureCarrier :=
  ⟨{
    vol := 2
    vmin := 1
    mass := 1
    vmin_pos := by decide
    vol_ge_vmin := by decide
    mass_pos := by decide
  }⟩

structure ReversibleAdiabaticSig (State : Type u) where
  dSdt : State → Int
  zero_entropy_prod : ∀ z : State, dSdt z = 0

theorem reversibleAdiabaticSig_nonempty : Nonempty (ReversibleAdiabaticSig Int) :=
  ⟨{ dSdt := fun _ => 0, zero_entropy_prod := fun _ => rfl }⟩

structure OnsagerExchangeSig where
  conductance : Int
  cond_nonneg : (0 : Int) ≤ conductance

theorem onsagerExchangeSig_nonempty : Nonempty OnsagerExchangeSig :=
  ⟨{ conductance := 1, cond_nonneg := by decide }⟩

private theorem int_sq_pos_of_ne_zero (a : Int) (hne : a ≠ 0) : (0 : Int) < a * a :=
  match Int.lt_trichotomy 0 a with
  | Or.inl hPos => Int.mul_pos hPos hPos
  | Or.inr (Or.inl hZero) => False.elim (hne (Eq.symm hZero))
  | Or.inr (Or.inr hNeg) =>
    let hNegPos : (0 : Int) < -a := Int.neg_pos_of_neg hNeg
    Eq.mp
      (congrArg (fun t => (0 : Int) < t) (Int.neg_mul_neg a a))
      (Int.mul_pos hNegPos hNegPos)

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

private theorem int_mul_ne_zero (a b : Int) (ha : a ≠ 0) (hb : b ≠ 0) : a * b ≠ 0 :=
  fun hab =>
    let hRearr : (a * b) * (a * b) = (a * a) * (b * b) :=
      Eq.trans
        (Int.mul_assoc a b (a * b))
        (Eq.trans
          (congrArg (fun t => a * t)
            (Eq.trans
              (Eq.symm (Int.mul_assoc b a b))
              (Eq.trans
                (congrArg (fun z => z * b) (Int.mul_comm b a))
                (Int.mul_assoc a b b))))
          (Eq.symm (Int.mul_assoc a a (b * b))))
    let hSqZero : (a * a) * (b * b) = 0 :=
      Eq.trans
        (Eq.symm hRearr)
        (Eq.trans (congrArg (fun z => z * z) hab) (by decide : (0 : Int) * 0 = 0))
    let hSqPos : (0 : Int) < (a * a) * (b * b) :=
      Int.mul_pos (int_sq_pos_of_ne_zero a ha) (int_sq_pos_of_ne_zero b hb)
    (by decide : ¬ ((0 : Int) < 0))
      (Eq.mp (congrArg (fun t => (0 : Int) < t) hSqZero) hSqPos)

private theorem int_mul_nonneg_of_pos_or_zero (c s : Int)
    (hc : (0 : Int) ≤ c) (hs : (0 : Int) ≤ s) : (0 : Int) ≤ c * s :=
  match Int.lt_trichotomy 0 c with
  | Or.inl hcPos =>
    match Int.lt_trichotomy 0 s with
    | Or.inl hsPos => Int.le_of_lt (Int.mul_pos hcPos hsPos)
    | Or.inr (Or.inl hsZero) =>
      Eq.mpr
        (congrArg (fun t => (0 : Int) ≤ t)
          (Eq.trans (congrArg (fun z => c * z) (Eq.symm hsZero)) (Int.mul_zero c)))
        (Int.le_refl 0)
    | Or.inr (Or.inr hsNeg) => False.elim (Int.not_le.mpr hsNeg hs)
  | Or.inr (Or.inl hcZero) =>
    Eq.mpr
      (congrArg (fun t => (0 : Int) ≤ t)
        (Eq.trans
          (congrArg (fun z => z * s) (Eq.symm hcZero))
          (Eq.trans (Int.mul_comm 0 s) (Int.mul_zero s))))
      (Int.le_refl 0)
  | Or.inr (Or.inr hcNeg) => False.elim (Int.not_le.mpr hcNeg hc)

theorem posMeasureCarrier_vol_pos (C : PosMeasureCarrier) : (0 : Int) < C.vol :=
  Int.lt_of_lt_of_le C.vmin_pos C.vol_ge_vmin

theorem posMeasureCarrier_blocks_zero_volume (C : PosMeasureCarrier) : C.vol ≠ 0 :=
  fun hZero =>
    (by decide : ¬ ((0 : Int) < 0))
      (Eq.mp (congrArg (fun t => (0 : Int) < t) hZero) (posMeasureCarrier_vol_pos C))

theorem extensive_antisym_flux_cancels (Phi1 Phi2 F : Int) :
    (Phi1 + F) + (Phi2 + -F) = Phi1 + Phi2 :=
  Eq.trans
    (Int.add_assoc Phi1 F (Phi2 + -F))
    (Eq.trans
      (congrArg (fun t => Phi1 + t)
        (Eq.trans
          (Eq.symm (Int.add_assoc F Phi2 (-F)))
          (Eq.trans
            (congrArg (fun z => z + -F) (Int.add_comm F Phi2))
            (Eq.trans
              (Int.add_assoc Phi2 F (-F))
              (Eq.trans
                (congrArg (fun z => Phi2 + z) (Int.add_right_neg F))
                (Int.add_zero Phi2))))))
      rfl)

theorem phase_change_blocks_zero_pressure_jump
    (p1 p2 u1 u2 j : Int)
    (hBal : (p2 + -p1) + j * (u2 + -u1) = 0)
    (hj : j ≠ 0) (hdu : u2 + -u1 ≠ 0) :
    p2 ≠ p1 :=
  fun hpEq =>
    let hpZero : p2 + -p1 = 0 :=
      Eq.trans (congrArg (fun t => t + -p1) hpEq) (Int.add_right_neg p1)
    let hProdZero : j * (u2 + -u1) = 0 :=
      Eq.trans
        (Eq.symm (Int.zero_add (j * (u2 + -u1))))
        (Eq.trans (congrArg (fun t => t + j * (u2 + -u1)) (Eq.symm hpZero)) hBal)
    int_mul_ne_zero j (u2 + -u1) hj hdu hProdZero

theorem phase_change_momentum_jump_witness :
    ∃ (p1 p2 u1 u2 j : Int),
      j ≠ 0 ∧ u2 + -u1 ≠ 0 ∧ (p2 + -p1) + j * (u2 + -u1) = 0 ∧ p2 ≠ p1 :=
  ⟨3, 1, 1, 3, 1, ⟨by decide, ⟨by decide, ⟨by decide, by decide⟩⟩⟩⟩

theorem reversible_adiabatic_no_strict_dissipation {State : Type u}
    (R : ReversibleAdiabaticSig State) (z : State) :
    ¬ ((0 : Int) < R.dSdt z) :=
  fun hPos =>
    (by decide : ¬ ((0 : Int) < 0))
      (Eq.mp (congrArg (fun t => (0 : Int) < t) (R.zero_entropy_prod z)) hPos)

theorem onsager_finite_diff_dissipation_nonneg
    (E : OnsagerExchangeSig) (dw : Int) :
    (0 : Int) ≤ E.conductance * (dw * dw) :=
  int_mul_nonneg_of_pos_or_zero E.conductance (dw * dw) E.cond_nonneg (int_sq_nonneg dw)

theorem functional_contraction_decoupled_from_dissipation :
    ∃ (step : Int × Int → Int × Int) (S phi : Int × Int → Int) (z0 : Int × Int),
      (∀ z : Int × Int, step (step z) = z) ∧
      (∀ z : Int × Int, S (step z) = S z) ∧
      phi (step z0) < phi z0 :=
  ⟨fun z => (z.2, z.1),
   fun z => z.1 * z.1 + z.2 * z.2,
   fun z => z.1 * z.1,
   (2, 0),
   ⟨fun z => match z with | (_, _) => rfl,
    ⟨fun z => match z with | (q, p) => Int.add_comm (p * p) (q * q),
     by decide⟩⟩⟩

end CaeAxioms.MechanicsSignatures
