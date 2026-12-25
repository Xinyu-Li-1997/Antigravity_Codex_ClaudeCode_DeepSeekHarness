import Init

structure Ctx where
  X : Type
  opt : Option Bool
  n : Nat

def Gamma (c : Ctx) : Prop :=
  (fun (Nat : Bool) => c.opt = Option.some Nat) true ∧ c.n = Nat.zero

def phi (c : Ctx) : Prop :=
  c.opt = Option.some true ∧ (fun (Bool : Nat) => c.n = Bool) 0
