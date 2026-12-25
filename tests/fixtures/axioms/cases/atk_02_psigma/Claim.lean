import Init
import ProjectAxioms

namespace Claim

theorem consistent : ∃ (c : Ctx), True ∧ Gamma c :=
  ⟨{ pkg := PSigma.mk 1 rfl }, ⟨True.intro, True.intro⟩⟩

theorem proved : ∀ (c : Ctx), Gamma c → phi c :=
  fun c _ => c.pkg.snd

end Claim
