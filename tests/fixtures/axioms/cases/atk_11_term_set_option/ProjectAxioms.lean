import Init

structure Ctx where
  X : Type
  b : Bool

def Gamma (c : Ctx) : Prop := c.b = true

def phi (c : Ctx) : Prop := c.b = true
