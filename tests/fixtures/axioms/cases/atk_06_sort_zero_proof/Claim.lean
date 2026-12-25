import Init
import ProjectAxioms

namespace Claim

theorem consistent : ∃ (c : Ctx), True ∧ Gamma c :=
  ⟨{ n := 0, h_true := True.intro, h_eq := rfl }, ⟨True.intro, True.intro⟩⟩

theorem proved : ∀ (c : Ctx), Gamma c → phi c :=
  fun c _ => c.h_eq

end Claim
