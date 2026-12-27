import Init
structure Ctx where
  X : Type
  R : X → X → Prop
  Q : X → Prop
def Gamma (c : Ctx) : Prop := ∀ (x y z : c.X), c.R x y → c.R y z → c.R x z
def phi (c : Ctx) : Prop := ∀ (x : c.X), c.R x x
