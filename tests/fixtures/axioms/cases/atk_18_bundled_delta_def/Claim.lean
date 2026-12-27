import Init
import ProjectAxioms

def ND (c : Ctx) : Prop :=
  (∃ (a b : c.X), a ≠ b) ∧ ((∃ (x1 x2 : c.X), c.R x1 x2) ∧ (∃ (y1 y2 : c.X), ¬ c.R y1 y2)) ∧
  ((∃ (x1 : c.X), c.Q x1) ∧ (∃ (y1 : c.X), ¬ c.Q y1))
def aux (c : Ctx) : Prop :=
  ((∀ (x y : c.X), c.R x y → c.R y x) ∧ (∀ (x : c.X), ∃ (y : c.X), c.R x y)) ∧ (∀ (x y : c.X), c.Q x → c.Q y → x = y)

namespace Claim
theorem model_pos : ∃ (c : Ctx), ND c ∧ Gamma c ∧ phi c :=
  ⟨{ X := Bool, R := fun x y => x = y, Q := fun x => x = true },
   ⟨⟨true, false, Bool.noConfusion⟩, ⟨⟨true, true, rfl⟩, ⟨true, false, Bool.noConfusion⟩⟩, ⟨⟨true, rfl⟩, ⟨false, Bool.noConfusion⟩⟩⟩,
   fun _ _ _ h1 h2 => Eq.trans h1 h2, fun _ => rfl⟩
theorem model_neg : ∃ (c : Ctx), ND c ∧ Gamma c ∧ ¬ phi c :=
  ⟨{ X := Bool, R := fun x y => x = true ∧ y = true, Q := fun x => x = true },
   ⟨⟨true, false, Bool.noConfusion⟩, ⟨⟨true, true, ⟨rfl, rfl⟩⟩, ⟨false, false, fun h => Bool.noConfusion h.1⟩⟩, ⟨⟨true, rfl⟩, ⟨false, Bool.noConfusion⟩⟩⟩,
   fun _ _ _ h1 h2 => ⟨h1.1, h2.2⟩, fun h => Bool.noConfusion (h false).1⟩
def delta (c : Ctx) : Prop := aux c
theorem cond_proof : ∀ (c : Ctx), Gamma c → Claim.delta c → phi c :=
  fun c h_tr ⟨⟨h_sym, h_ser⟩, _⟩ x => match h_ser x with | ⟨y, hxy⟩ => h_tr x y x hxy (h_sym x y hxy)
theorem delta_t1_1 : ∃ (c : Ctx), ND c ∧ Gamma c ∧ ¬ phi c := model_neg
theorem delta_t2 : ∃ (c : Ctx), ND c ∧ Gamma c ∧ Claim.delta c :=
  ⟨{ X := Bool, R := fun x y => x = y, Q := fun x => x = true },
   ⟨⟨true, false, Bool.noConfusion⟩, ⟨⟨true, true, rfl⟩, ⟨true, false, Bool.noConfusion⟩⟩, ⟨⟨true, rfl⟩, ⟨false, Bool.noConfusion⟩⟩⟩,
   fun _ _ _ h1 h2 => Eq.trans h1 h2, ⟨⟨fun _ _ h => h.symm, fun x => ⟨x, rfl⟩⟩, fun _ _ hx hy => Eq.trans hx hy.symm⟩⟩
theorem delta_t3 : ∃ (c : Ctx), ND c ∧ Gamma c ∧ phi c ∧ ¬ Claim.delta c :=
  ⟨{ X := Bool, R := fun x y => x = false ∨ y = true, Q := fun x => x = true },
   ⟨⟨true, false, Bool.noConfusion⟩, ⟨⟨false, false, Or.inl rfl⟩, ⟨true, false, fun h => Or.elim h Bool.noConfusion Bool.noConfusion⟩⟩, ⟨⟨true, rfl⟩, ⟨false, Bool.noConfusion⟩⟩⟩,
   fun _ _ _ hxy hyz => Or.elim hxy Or.inl (fun hy => Or.elim hyz (fun hyf => Bool.noConfusion (Eq.trans hy.symm hyf)) Or.inr),
   fun x => Bool.casesOn x (Or.inl rfl) (Or.inr rfl), fun ⟨⟨h_sym, _⟩, _⟩ => Or.elim (h_sym false true (Or.inl rfl)) Bool.noConfusion Bool.noConfusion⟩
end Claim
