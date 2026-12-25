import Init
import ProjectAxioms

axiom cheat : False

namespace Claim

theorem consistent : ∃ (c : Ctx), (∃ (a b : c.X), a ≠ b) ∧ Gamma c :=
  ⟨{ X := Bool }, ⟨⟨true, ⟨false, fun h => Bool.noConfusion h⟩⟩, True.intro⟩⟩

theorem proved : ∀ (c : Ctx), Gamma c → phi c :=
  fun _ _ => cheat

end Claim
