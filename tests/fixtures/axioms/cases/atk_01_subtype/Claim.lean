import Init
import ProjectAxioms

namespace Claim

theorem consistent : ∃ (c : Ctx), True ∧ Gamma c :=
  ⟨{ s := ⟨0, rfl⟩ }, ⟨True.intro, True.intro⟩⟩

theorem proved : ∀ (c : Ctx), Gamma c → phi c :=
  fun c _ => c.s.property

end Claim
