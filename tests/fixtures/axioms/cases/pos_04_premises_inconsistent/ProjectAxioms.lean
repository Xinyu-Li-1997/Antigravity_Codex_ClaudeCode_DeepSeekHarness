import Init

structure Ctx where
  X : Type
  R : X → Prop
  x0 : X

def Gamma (c : Ctx) : Prop := c.R c.x0 ∧ ¬ c.R c.x0

def phi (c : Ctx) : Prop := ∀ (x : c.X), c.R x
