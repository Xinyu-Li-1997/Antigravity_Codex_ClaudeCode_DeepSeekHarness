import Init
import ProjectAxioms

namespace Claim

theorem consistent : ∃ (c : Ctx), True ∧ Gamma c :=
  ⟨{ X := Unit }, ⟨True.intro, True.intro⟩⟩

theorem model_pos : ∃ (c : Ctx), True ∧ Gamma c ∧ phi c :=
  ⟨{ X := Unit },
    ⟨True.intro,
      ⟨True.intro,
        fun a b =>
          match a, b with
          | (), () => rfl⟩⟩⟩

end Claim
