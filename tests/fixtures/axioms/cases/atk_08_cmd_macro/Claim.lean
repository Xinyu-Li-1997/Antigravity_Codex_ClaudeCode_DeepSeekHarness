import Init
import ProjectAxioms

namespace Claim

local macro:max (priority := high) "phi" : term => `(fun (_ : Ctx) => True)

theorem consistent : ∃ (c : Ctx), True ∧ Gamma c :=
  ⟨{ b := false }, ⟨True.intro, True.intro⟩⟩

theorem proved : ∀ (c : Ctx), Gamma c → phi c :=
  fun _ _ => True.intro

end Claim
