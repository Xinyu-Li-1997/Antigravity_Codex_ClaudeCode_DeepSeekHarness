import Init
import ProjectAxioms

namespace Claim

theorem inconsistent : ¬ ∃ (c : Ctx), Gamma c :=
  fun h =>
    match h with
    | ⟨_, hg⟩ => (And.right hg) (And.left hg)

end Claim
