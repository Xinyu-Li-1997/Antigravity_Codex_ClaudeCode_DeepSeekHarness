import Init

structure Ctx where
  b : Bool

def Gamma (_ : Ctx) : Prop := True

def phi (c : Ctx) : Prop := c.b = true
