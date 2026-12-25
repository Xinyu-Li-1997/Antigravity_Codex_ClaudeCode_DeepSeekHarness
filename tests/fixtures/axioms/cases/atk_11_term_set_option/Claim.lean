import Init
import ProjectAxioms

namespace Claim

theorem consistent : ∃ (c : Ctx), (∃ (a b : c.X), a ≠ b) ∧ Gamma c :=
  ⟨{ X := Bool, b := true },
    ⟨⟨true, ⟨false, fun h => Bool.noConfusion h⟩⟩, rfl⟩⟩

theorem proved : ∀ (c : Ctx), Gamma c → phi c :=
  fun _ h => (set_option maxRecDepth 100000 in h)

end Claim
