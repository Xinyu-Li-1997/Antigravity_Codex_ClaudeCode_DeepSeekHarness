import Init
import ProjectAxioms

namespace Claim

theorem consistent : ∃ (c : Ctx), True ∧ Gamma c :=
  ⟨{ n := 0, lock := OnlyZero.mk }, ⟨True.intro, True.intro⟩⟩

theorem proved : ∀ (c : Ctx), Gamma c → phi c :=
  fun c _ =>
    match c with
    | Ctx.mk _ OnlyZero.mk => rfl

end Claim
