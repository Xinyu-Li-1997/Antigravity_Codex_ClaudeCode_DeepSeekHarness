import Init

structure Ctx where
  P : Prop
  [dec : Decidable P]

def Gamma (_ : Ctx) : Prop := True

def phi (c : Ctx) : Prop := c.P ∨ ¬ c.P
