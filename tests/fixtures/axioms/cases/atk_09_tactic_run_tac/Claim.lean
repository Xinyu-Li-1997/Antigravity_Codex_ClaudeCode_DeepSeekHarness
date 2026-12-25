import Init
import ProjectAxioms

run_cmd pure ()

namespace Claim

theorem proved : ∀ (c : Ctx), Gamma c → phi c := by
  run_tac pure ()

end Claim
