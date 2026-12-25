import Init

structure Ctx where
  P : Prop
  h : PLift P

def Gamma (_ : Ctx) : Prop := True

def phi (c : Ctx) : Prop := c.P
