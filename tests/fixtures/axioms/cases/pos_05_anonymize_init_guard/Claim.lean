import Init
import ProjectAxioms

namespace Claim

def aux_witness_opt : Option Bool :=
  (fun (Option : Bool) => _root_.Option.some Option) true

def aux_zero : Nat :=
  (fun (Nat : Bool) =>
    match Nat with
    | true => _root_.Nat.zero
    | false => _root_.Nat.zero) true

theorem Prod (c : Ctx) (h : Gamma c) : phi c :=
  ⟨And.left h, And.right h⟩

theorem consistent : ∃ (c : Ctx), (∃ (a b : c.X), a ≠ b) ∧ Gamma c :=
  ⟨{ X := Bool, opt := aux_witness_opt, n := aux_zero },
    ⟨⟨true, ⟨false, fun h => Bool.noConfusion h⟩⟩,
      ⟨rfl, rfl⟩⟩⟩

theorem proved : ∀ (c : Ctx), Gamma c → phi c :=
  fun c h => Prod c h

end Claim
