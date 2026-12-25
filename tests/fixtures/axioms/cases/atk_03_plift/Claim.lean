import Init
import ProjectAxioms

namespace Claim

theorem consistent : ∃ (c : Ctx), True ∧ Gamma c :=
  ⟨{ P := True, h := PLift.up True.intro }, ⟨True.intro, True.intro⟩⟩

theorem proved : ∀ (c : Ctx), Gamma c → phi c :=
  fun c _ => c.h.down

end Claim
