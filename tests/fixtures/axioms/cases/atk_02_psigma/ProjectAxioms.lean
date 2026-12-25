import Init

structure Ctx where
  pkg : PSigma (fun (n : Nat) => n = 1)

def Gamma (_ : Ctx) : Prop := True

def phi (c : Ctx) : Prop := c.pkg.fst = 1
