import Init
import ProjectAxioms

namespace Claim

theorem consistent : ∃ (c : Ctx), (∃ (a b : c.X), a ≠ b) ∧ (∃ x, c.R x) ∧ Gamma c :=
  ⟨{ X := Bool, R := fun _ => True },
    ⟨⟨true, ⟨false, fun h => Bool.noConfusion h⟩⟩,
      ⟨⟨true, True.intro⟩, fun _ => True.intro⟩⟩⟩

theorem proved : ∀ (c : Ctx), Gamma c → phi c :=
  fun _ h x => h x

end Claim
