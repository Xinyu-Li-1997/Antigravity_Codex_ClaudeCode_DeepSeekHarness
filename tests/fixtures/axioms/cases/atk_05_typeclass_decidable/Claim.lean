import Init
import ProjectAxioms

namespace Claim

theorem consistent : ∃ (c : Ctx), True ∧ Gamma c :=
  ⟨{ P := True, dec := Decidable.isTrue True.intro }, ⟨True.intro, True.intro⟩⟩

theorem proved : ∀ (c : Ctx), Gamma c → phi c :=
  fun c _ =>
    match c.dec with
    | Decidable.isTrue h => Or.inl h
    | Decidable.isFalse h => Or.inr h

end Claim
