import Init

structure Ctx where
  n : Nat
  h_true : True
  h_eq : n = 0

def Gamma (_ : Ctx) : Prop := True

def phi (c : Ctx) : Prop := c.n = 0
