import Init
import ProjectAxioms

namespace Claim

theorem model_pos : ∃ (c : Ctx), (∃ (a b : c.X), a ≠ b) ∧ Gamma c ∧ phi c :=
  ⟨{ X := Bool, x0 := true, x1 := true, x2 := true },
    ⟨⟨true, ⟨false, fun h => Bool.noConfusion h⟩⟩, ⟨rfl, rfl⟩⟩⟩

theorem model_neg : ∃ (c : Ctx), (∃ (a b : c.X), a ≠ b) ∧ Gamma c ∧ ¬ phi c :=
  ⟨{ X := Bool, x0 := true, x1 := true, x2 := false },
    ⟨⟨true, ⟨false, fun h => Bool.noConfusion h⟩⟩,
      ⟨rfl, fun h => Bool.noConfusion h⟩⟩⟩

def delta (c : Ctx) : Prop := c.x1 = c.x2

theorem cond_proof : ∀ (c : Ctx), Gamma c → Claim.delta c → phi c :=
  fun _ h_gamma h_delta => Eq.trans h_gamma h_delta

theorem delta_nec : ∀ (c : Ctx), Gamma c → phi c → Claim.delta c :=
  fun _ h_gamma h_phi => Eq.trans (Eq.symm h_gamma) h_phi

theorem delta_t1_1 : ∃ (c : Ctx), (∃ (a b : c.X), a ≠ b) ∧ Gamma c ∧ ¬ phi c :=
  ⟨{ X := Bool, x0 := true, x1 := true, x2 := false },
    ⟨⟨true, ⟨false, fun h => Bool.noConfusion h⟩⟩,
      ⟨rfl, fun h => Bool.noConfusion h⟩⟩⟩

theorem delta_t2 :
    ∃ (c : Ctx), (∃ (a b : c.X), a ≠ b) ∧ Gamma c ∧ Claim.delta c :=
  ⟨{ X := Bool, x0 := true, x1 := true, x2 := true },
    ⟨⟨true, ⟨false, fun h => Bool.noConfusion h⟩⟩, ⟨rfl, rfl⟩⟩⟩

end Claim
