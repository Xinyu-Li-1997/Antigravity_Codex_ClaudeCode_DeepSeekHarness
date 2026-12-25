import Init

structure Ctx where
  X : Type
  R : X → Prop

def Gamma (c : Ctx) : Prop := ∃ (x : c.X), c.R x

def phi (c : Ctx) : Prop := ¬ (∀ (x : c.X), ¬ c.R x)
