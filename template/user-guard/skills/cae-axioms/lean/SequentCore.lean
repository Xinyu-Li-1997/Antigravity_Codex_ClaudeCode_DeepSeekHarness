-- Copyright 2026 Xinyu Li (Xinyu-Li-1997)
-- SPDX-License-Identifier: Apache-2.0
/-
  SequentCore.lean
  第 0 层（纯形式依赖相继式元内核）纯核 Lean 4 标准类型签名库（仅依赖内置 Init 核心，零外部库导入）：
  - 显式自由变元语境谓词 CtxPred、语境代换拉回 PullbackPred 与相继式有效关系 SequentHolds
  - 精化定义域守卫算子 GuardedOperator 与唯一选解摹状词规格 UniqueSelectionSpec（强制 ∃! 义务）
  - 端口全等复合、反模型击穿 CountermodelWitness、逆向拉回证伪与正向受染传递
  - 非空可满足见证下的前提赤字守恒与同一律回锁定理 premise_deficit_relock
  - 全称论域逆变、存在论域协变、超域外推反模型、异类量词换序反模型与空精化子类型无存在见证反模型
-/

set_option autoImplicit false
universe u v

namespace CaeAxioms.SequentCore

abbrev CtxPred (Ξ : Type u) := Ξ → Prop

abbrev SequentHolds {Ξ : Type u} (Γ φ : CtxPred Ξ) : Prop :=
  ∀ x : Ξ, Γ x → φ x

abbrev ConjPred {Ξ : Type u} (A B : CtxPred Ξ) : CtxPred Ξ :=
  fun x => A x ∧ B x

abbrev PullbackPred {Ξ₁ : Type u} {Ξ₂ : Type v} (σ : Ξ₁ → Ξ₂) (P : CtxPred Ξ₂) : CtxPred Ξ₁ :=
  fun x => P (σ x)

abbrev ExistsUniqueOn {α : Type u} (P : α → Prop) : Prop :=
  ∃ y : α, P y ∧ ∀ z : α, P z → z = y

inductive StepSourceTag where
  | standardSig
  | objectProof
  | openPremise

theorem stepSourceTag_nonempty : Nonempty StepSourceTag :=
  ⟨StepSourceTag.standardSig⟩

structure GuardedOperator (α : Type u) (β : Type v) where
  dom : α → Prop
  eval : { x : α // dom x } → β

theorem guardedOperator_nonempty : Nonempty (GuardedOperator Nat Nat) :=
  ⟨{ dom := fun n => 0 < n, eval := fun z => z.val }⟩

def evalGuarded {α : Type u} {β : Type v}
    (op : GuardedOperator α β) (x : α) (hx : op.dom x) : β :=
  op.eval ⟨x, hx⟩

structure UniqueSelectionSpec (Ξ : Type u) (σ : Type v) where
  prem : CtxPred Ξ
  rel : Ξ → σ → Prop
  unique_witness : ∀ x : Ξ, prem x → ExistsUniqueOn (fun y : σ => rel x y)

theorem uniqueSelectionSpec_nonempty : Nonempty (UniqueSelectionSpec Nat Nat) :=
  ⟨{
    prem := fun n => 0 < n
    rel := fun x y => y = x
    unique_witness := fun x _ => ⟨x, ⟨rfl, fun _ hz => hz⟩⟩
  }⟩

structure CountermodelWitness (Ξ : Type u) where
  prem : CtxPred Ξ
  concl : CtxPred Ξ
  point : Ξ
  holds_prem : prem point
  violates_concl : ¬ concl point

theorem countermodelWitness_nonempty : Nonempty (CountermodelWitness Nat) :=
  ⟨{
    prem := fun n => n = 0
    concl := fun n => 0 < n
    point := 0
    holds_prem := rfl
    violates_concl := Nat.not_lt_zero 0
  }⟩

theorem sequent_id {Ξ : Type u} (φ : CtxPred Ξ) : SequentHolds φ φ :=
  fun _ h => h

theorem sequent_comp {Ξ : Type u} {A B C : CtxPred Ξ}
    (hAB : SequentHolds A B) (hBC : SequentHolds B C) : SequentHolds A C :=
  fun x hA => hBC x (hAB x hA)

theorem subst_sequent_transport {Ξ₁ : Type u} {Ξ₂ : Type v}
    (σ : Ξ₁ → Ξ₂) {Γ φ : CtxPred Ξ₂}
    (hSeq : SequentHolds Γ φ) :
    SequentHolds (PullbackPred σ Γ) (PullbackPred σ φ) :=
  fun x hΓ => hSeq (σ x) hΓ

theorem port_eq_transport {Ξ : Type u} {Γ A A' B : CtxPred Ξ}
    (hOut : SequentHolds Γ A)
    (hPortEq : ∀ x : Ξ, A x ↔ A' x)
    (hIn : SequentHolds A' B) : SequentHolds Γ B :=
  fun x hΓ => hIn x ((hPortEq x).mp (hOut x hΓ))

theorem guarded_eval_witness :
    ∃ (op : GuardedOperator Nat Nat) (x : Nat) (hx : op.dom x),
      evalGuarded op x hx = 1 :=
  ⟨{ dom := fun n => 0 < n, eval := fun z => z.val }, 1, by decide, rfl⟩

theorem unique_selection_well_defined {Ξ : Type u} {σ : Type v}
    (S : UniqueSelectionSpec Ξ σ) (f g : Ξ → σ) (x : Ξ)
    (hPrem : S.prem x) (hf : S.rel x (f x)) (hg : S.rel x (g x)) :
    f x = g x :=
  match S.unique_witness x hPrem with
  | ⟨_, ⟨_, hU⟩⟩ => Eq.trans (hU (f x) hf) (Eq.symm (hU (g x) hg))

theorem countermodel_refutes_sequent {Ξ : Type u} (W : CountermodelWitness Ξ) :
    ¬ SequentHolds W.prem W.concl :=
  fun hSeq => W.violates_concl (hSeq W.point W.holds_prem)

theorem refutation_contagion_forward {Ξ : Type u} {A B C : CtxPred Ξ}
    (W : CountermodelWitness Ξ)
    (hIntoA : ∀ x : Ξ, W.prem x → A x)
    (hBC : SequentHolds B C)
    (hFromC : ∀ x : Ξ, C x → W.concl x) :
    ¬ SequentHolds A B :=
  fun hAB => W.violates_concl (hFromC W.point (hBC W.point (hAB W.point (hIntoA W.point W.holds_prem))))

theorem taint_propagates_forward {Node : Type u}
    (tainted : Node → Prop) (dep : Node → Node → Prop)
    (hStep : ∀ u v : Node, tainted u → dep u v → tainted v)
    {n0 n1 n2 : Node} (h0 : tainted n0) (h01 : dep n0 n1) (h12 : dep n1 n2) :
    tainted n2 :=
  hStep n1 n2 (hStep n0 n1 h0 h01) h12

theorem premise_deficit_relock {Ξ : Type u} {Γ_claimed Δ_deficit Γ_actual T : CtxPred Ξ}
    (hSat : ∃ x : Ξ, Γ_claimed x ∧ Δ_deficit x)
    (hCover : SequentHolds (ConjPred Γ_claimed Δ_deficit) Γ_actual)
    (hActual : SequentHolds Γ_actual T)
    (W : CountermodelWitness Ξ)
    (hWPrem : ∀ x : Ξ, W.prem x → Γ_claimed x)
    (hWConcl : ∀ x : Ξ, T x → W.concl x) :
    (∃ x : Ξ, Γ_claimed x ∧ Δ_deficit x) ∧
    SequentHolds (ConjPred Γ_claimed Δ_deficit) T ∧
    ¬ SequentHolds Γ_claimed T :=
  ⟨hSat,
   ⟨fun x hCD => hActual x (hCover x hCD),
    fun hClaim => W.violates_concl (hWConcl W.point (hClaim W.point (hWPrem W.point W.holds_prem)))⟩⟩

theorem forall_guard_contravariant {α : Type u} {D_sub D_sup P : α → Prop}
    (hSub : ∀ x : α, D_sub x → D_sup x)
    (hSupAll : ∀ x : α, D_sup x → P x) :
    ∀ x : α, D_sub x → P x :=
  fun x hD => hSupAll x (hSub x hD)

theorem exists_guard_covariant {α : Type u} {D_sub D_sup P : α → Prop}
    (hSub : ∀ x : α, D_sub x → D_sup x)
    (hEx : ∃ x : α, D_sub x ∧ P x) :
    ∃ x : α, D_sup x ∧ P x :=
  match hEx with
  | ⟨x, ⟨hD, hP⟩⟩ => ⟨x, ⟨hSub x hD, hP⟩⟩

theorem forall_guard_overreach_refuted :
    ∃ (D_sub D_sup P : Bool → Prop),
      (∀ x : Bool, D_sub x → D_sup x) ∧
      (∀ x : Bool, D_sub x → P x) ∧
      ¬ (∀ x : Bool, D_sup x → P x) :=
  ⟨fun b => b = true,
   fun b => b = true ∨ b = false,
   fun b => b = true,
   ⟨fun _ hb => Or.inl hb,
    ⟨fun _ hb => hb,
     fun hAll => Bool.noConfusion (hAll false (Or.inr rfl))⟩⟩⟩

theorem quantifier_swap_exists_forall_refuted :
    ∃ (R : Bool → Bool → Prop),
      (∀ x : Bool, ∃ y : Bool, R x y) ∧
      ¬ (∃ y : Bool, ∀ x : Bool, R x y) :=
  ⟨fun x y => x = y,
   ⟨fun x => ⟨x, rfl⟩,
    fun ⟨_, hy⟩ => Bool.noConfusion (Eq.trans (hy true) (Eq.symm (hy false)))⟩⟩

theorem empty_refined_domain_no_exists :
    ∃ (D P : Nat → Prop),
      (∀ x : Nat, D x → P x) ∧
      ¬ (∃ x : Nat, D x ∧ P x) :=
  ⟨fun n => n < 0,
   fun n => n = 1,
   ⟨fun n hn => False.elim (Nat.not_lt_zero n hn),
    fun ⟨n, ⟨hn, _⟩⟩ => Nat.not_lt_zero n hn⟩⟩

end CaeAxioms.SequentCore
