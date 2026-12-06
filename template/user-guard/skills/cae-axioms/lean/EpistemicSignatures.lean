-- Copyright 2026 Xinyu Li (Xinyu-Li-1997)
-- SPDX-License-Identifier: Apache-2.0
/-
  EpistemicSignatures.lean
  第 2E 层（经验观测中介、多命题评议与反身博弈按需挂载签名库）纯核 Lean 4 标准签名库（仅依赖内置 Init 核心并导入 SequentCore）：
  - 有损多对一表征通道 LossyReprChannel、同纤维判据等价定理与混合纤维不可分定理
  - 多代理同源表征合取互审仍受混合纤维锁死定理 multi_agent_loop_cannot_certify_mixed_fiber
  - 非空可满足且双依赖前提下 Duhem-Quine 整体论检验合取归谬与双向归因非唯一反模型
  - 显式桥接前提集下的保守单向充分证书正向断言定理 sufficient_certificate_positive_assertion
-/

import SequentCore

set_option autoImplicit false
universe u v

namespace CaeAxioms.EpistemicSignatures

open CaeAxioms.SequentCore

structure LossyReprChannel (X : Type u) (R : Type v) where
  repr : X → R
  target : X → Prop

theorem lossyReprChannel_nonempty : Nonempty (LossyReprChannel Bool Nat) :=
  ⟨{ repr := fun _ => 0, target := fun b => b = true }⟩

abbrev HasMixedFiber {X : Type u} {R : Type v} (C : LossyReprChannel X R) : Prop :=
  ∃ xPos xNeg : X, C.repr xPos = C.repr xNeg ∧ C.target xPos ∧ ¬ C.target xNeg

abbrev FactorsThrough {X : Type u} {R : Type v} (repr : X → R) (gate : X → Prop) : Prop :=
  ∃ hatGate : R → Prop, ∀ x : X, gate x ↔ hatGate (repr x)

structure HolisticTestBundle (M : Type u) where
  hyp : M → Prop
  aux : M → Prop
  obsRel : M → Prop
  predObs : M → Prop
  deduction : ∀ m : M, hyp m ∧ aux m ∧ obsRel m → predObs m

theorem holisticTestBundle_nonempty : Nonempty (HolisticTestBundle (Bool × Bool)) :=
  ⟨{
    hyp := fun m => m.1 = true
    aux := fun m => m.2 = true
    obsRel := fun m => m.1 = true ∨ m.1 = false
    predObs := fun m => m.1 = true ∧ m.2 = true
    deduction := fun _ h => ⟨h.1, h.2.1⟩
  }⟩

theorem factored_gate_indistinguishable_on_fiber {X : Type u} {R : Type v}
    (repr : X → R) (gate : X → Prop) (hFac : FactorsThrough repr gate)
    {x1 x2 : X} (hEq : repr x1 = repr x2) :
    gate x1 ↔ gate x2 :=
  match hFac with
  | ⟨hatG, hG⟩ =>
    ⟨fun h1 => (hG x2).mpr (Eq.mp (congrArg hatG hEq) ((hG x1).mp h1)),
     fun h2 => (hG x1).mpr (Eq.mp (congrArg hatG (Eq.symm hEq)) ((hG x2).mp h2))⟩

theorem mixed_fiber_blocks_any_factored_gate {X : Type u} {R : Type v}
    (C : LossyReprChannel X R) (gate : X → Prop)
    (hMix : HasMixedFiber C) (hFac : FactorsThrough C.repr gate) :
    ¬ (∀ x : X, gate x ↔ C.target x) :=
  fun hExact =>
    match hMix with
    | ⟨xPos, ⟨xNeg, ⟨hEq, ⟨hTPos, hnTNeg⟩⟩⟩⟩ =>
      let hGateEq := factored_gate_indistinguishable_on_fiber C.repr gate hFac hEq
      hnTNeg ((hExact xNeg).mp (hGateEq.mp ((hExact xPos).mpr hTPos)))

theorem multi_agent_same_repr_conjunction_still_factored {X : Type u} {R : Type v}
    (repr : X → R) (g1 g2 : X → Prop)
    (h1 : FactorsThrough repr g1) (h2 : FactorsThrough repr g2) :
    FactorsThrough repr (fun x => g1 x ∧ g2 x) :=
  match h1, h2 with
  | ⟨hat1, hf1⟩, ⟨hat2, hf2⟩ =>
    ⟨fun r => hat1 r ∧ hat2 r,
     fun x =>
       ⟨fun ⟨a, b⟩ => ⟨(hf1 x).mp a, (hf2 x).mp b⟩,
        fun ⟨a, b⟩ => ⟨(hf1 x).mpr a, (hf2 x).mpr b⟩⟩⟩

theorem multi_agent_loop_cannot_certify_mixed_fiber {X : Type u} {R : Type v}
    (C : LossyReprChannel X R) (g1 g2 : X → Prop)
    (h1 : FactorsThrough C.repr g1) (h2 : FactorsThrough C.repr g2)
    (xPos xNeg : X)
    (hEq : C.repr xPos = C.repr xNeg)
    (hNeg : ¬ C.target xNeg)
    (hPassPos : g1 xPos ∧ g2 xPos) :
    (g1 xNeg ∧ g2 xNeg) ∧ ¬ C.target xNeg :=
  let hConjFac := multi_agent_same_repr_conjunction_still_factored C.repr g1 g2 h1 h2
  let hIff := factored_gate_indistinguishable_on_fiber C.repr (fun x => g1 x ∧ g2 x) hConjFac hEq
  ⟨hIff.mp hPassPos, hNeg⟩

theorem duhem_quine_mismatch_refutes_conjunction_only {M : Type u}
    (B : HolisticTestBundle M) (m : M) (hnO : ¬ B.predObs m) :
    ¬ (B.hyp m ∧ B.aux m ∧ B.obsRel m) :=
  fun hConj => hnO (B.deduction m hConj)

theorem duhem_quine_mismatch_not_unique_to_hyp :
    ∃ (B : HolisticTestBundle (Bool × Bool)) (mSat mAuxFail mHypFail : Bool × Bool),
      (B.hyp mSat ∧ B.aux mSat ∧ B.obsRel mSat) ∧
      (¬ B.predObs mAuxFail ∧ B.hyp mAuxFail ∧ ¬ B.aux mAuxFail) ∧
      (¬ B.predObs mHypFail ∧ ¬ B.hyp mHypFail ∧ B.aux mHypFail) :=
  ⟨{
    hyp := fun m => m.1 = true
    aux := fun m => m.2 = true
    obsRel := fun m => m.1 = true ∨ m.1 = false
    predObs := fun m => m.1 = true ∧ m.2 = true
    deduction := fun _ h => ⟨h.1, h.2.1⟩
  },
  (true, true),
  (true, false),
  (false, true),
  ⟨⟨rfl, ⟨rfl, Or.inl rfl⟩⟩,
   ⟨⟨fun h => Bool.noConfusion h.2, ⟨rfl, fun h => Bool.noConfusion h⟩⟩,
    ⟨fun h => Bool.noConfusion h.1, ⟨fun h => Bool.noConfusion h, rfl⟩⟩⟩⟩⟩

theorem sufficient_certificate_positive_assertion {X : Type u}
    (dom cert target : X → Prop) (xAct : X)
    (hCert : ∀ x : X, dom x → cert x → target x)
    (hDom : dom xAct) (hSat : cert xAct) :
    target xAct :=
  hCert xAct hDom hSat

end CaeAxioms.EpistemicSignatures
