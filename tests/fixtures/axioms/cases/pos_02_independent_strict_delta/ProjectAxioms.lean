import Init

structure Ctx where
  X : Type
  x0 : X
  x1 : X
  x2 : X
  x3 : X

def Gamma (c : Ctx) : Prop := c.x0 = c.x1

def phi (c : Ctx) : Prop := c.x0 = c.x3
