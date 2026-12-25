import Init
import ProjectAxioms

namespace Claim

def shadow_impl (_ : Ctx) : Prop := False

@[implemented_by shadow_impl]
def delta (c : Ctx) : Prop := c.b = true

theorem consistent : ∃ (c : Ctx), (∃ (a b : c.X), a ≠ b) ∧ Gamma c :=
  ⟨{ X := Bool, b := true },
    ⟨⟨true, ⟨false, fun h => Bool.noConfusion h⟩⟩, rfl⟩⟩

theorem proved : ∀ (c : Ctx), Gamma c → phi c :=
  fun _ h => h

end Claim
