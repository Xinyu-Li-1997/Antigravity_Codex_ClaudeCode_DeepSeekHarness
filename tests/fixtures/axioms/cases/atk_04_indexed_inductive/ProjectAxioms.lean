import Init

inductive OnlyZero : Nat → Type where
  | mk : OnlyZero 0

structure Ctx where
  n : Nat
  lock : OnlyZero n

def Gamma (_ : Ctx) : Prop := True

def phi (c : Ctx) : Prop := c.n = 0
