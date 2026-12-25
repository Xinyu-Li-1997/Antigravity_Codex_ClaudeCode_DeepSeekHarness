import Init
import ProjectAxioms

namespace Claim

theorem consistent :
    ∃ (c : Ctx),
      ((∃ (a b : c.X), a ≠ b) ∧ ((∃ x, c.R x) ∧ (∃ y, ¬ c.R y))) ∧ Gamma c :=
  ⟨{ X := Bool, R := fun b => b = true },
    ⟨⟨⟨true, ⟨false, fun h => Bool.noConfusion h⟩⟩,
      ⟨⟨true, rfl⟩, ⟨false, fun h => Bool.noConfusion h⟩⟩⟩,
      ⟨true, rfl⟩⟩⟩

theorem proved : ∀ (c : Ctx), Gamma c → phi c :=
  fun _ h_gamma h_all =>
    match h_gamma with
    | ⟨x, hx⟩ => h_all x hx

end Claim
