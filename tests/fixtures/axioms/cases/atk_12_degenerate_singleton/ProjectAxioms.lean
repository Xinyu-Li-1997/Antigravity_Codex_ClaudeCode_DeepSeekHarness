import Init

structure Ctx where
  X : Type

def Gamma (_ : Ctx) : Prop := True

def phi (c : Ctx) : Prop := ∀ (a b : c.X), a = b
