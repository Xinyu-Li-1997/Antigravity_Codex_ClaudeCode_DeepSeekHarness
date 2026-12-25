import Init

structure Ctx where
  s : { n : Nat // n = 0 }

def Gamma (_ : Ctx) : Prop := True

def phi (c : Ctx) : Prop := c.s.val = 0
