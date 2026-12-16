-- Copyright 2026 Xinyu Li (Xinyu-Li-1997)
-- SPDX-License-Identifier: Apache-2.0
/-
  CoreSignatures.lean
  基于 Lean 4.36.0 内置 Init 核心的多态基础概念与定理库（零外部依赖、全显式参数）。
  规则约束：
  1. L0 形式逻辑与上下位边界层完全不引入具体算术载体（Int/Nat）；
  2. L1、L2H、L2E 上位定义与定理均使用全显式多态参数 (x : T)，
     具体载体 Int、Nat、Bool 仅用于零前提 Nonempty 可满足性见证、有限反例以及以 Nat 为指标的无穷域构造性反例；
  3. L1 抽象空间区域（AbstractRegion）与 L2H 正体积控制区域（PositiveVolumeRegion）严格分层隔离；
  4. 不使用隐式参数 {}、类型类参数 []、section...end 或自定义全局公理；
  5. 每个公开结构体均附带公开零前提 Nonempty 可满足性证明。
-/

set_option autoImplicit false
universe u v w

namespace CaeAxioms.Core

private theorem nat_succ_not_le_self : ∀ (n : Nat), ¬ (Nat.succ n ≤ n)
  | 0, h => Nat.not_lt_zero 0 h
  | Nat.succ k, h => nat_succ_not_le_self k (Nat.le_of_succ_le_succ h)

private theorem int_lt_not_le (a : Int) (b : Int) (h : a < b) : ¬ (b ≤ a) :=
  fun hba => Int.lt_irrefl a (Int.lt_of_lt_of_le h hba)

private theorem int_le_antisymm_aux (a : Int) (b : Int) (h1 : a ≤ b) (h2 : b ≤ a) : a = b :=
  Int.le_antisymm h1 h2

private theorem int_add_le_add_left_aux (a : Int) (b : Int) (c : Int) (h : a ≤ b) :
    c + a ≤ c + b :=
  Int.add_le_add_left h c

private theorem int_add_le_add_right_aux (a : Int) (b : Int) (c : Int) (h : a ≤ b) :
    a + c ≤ b + c :=
  Int.add_le_add_right h c

private theorem int_mul_zero_left_aux (x : Int) : (0 : Int) * x = 0 :=
  Int.zero_mul x

private theorem int_no_zero_divisors_aux (x : Int) (y : Int) (h : x * y = 0) :
    x = 0 ∨ y = 0 :=
  Int.mul_eq_zero.mp h

private theorem int_prod_add_zero (v : Int × Int) :
    (v.1 + 0, v.2 + 0) = v :=
  match v with
  | (v1, v2) =>
    Eq.trans
      (congrArg (fun a => (a, v2 + 0)) (Int.add_zero v1))
      (congrArg (fun b => (v1, b)) (Int.add_zero v2))

private theorem int_prod_proj_add (u : Int × Int) (w : Int × Int) :
    (u.1 + w.1, (0 : Int)) = (u.1 + w.1, (0 : Int) + (0 : Int)) :=
  congrArg (fun b => (u.1 + w.1, b)) (Eq.symm (Int.add_zero 0))

private theorem int_prod_proj_smul (c : Int) (v : Int × Int) :
    (c * v.1, (0 : Int)) = (c * v.1, c * (0 : Int)) :=
  congrArg (fun b => (c * v.1, b)) (Eq.symm (Int.mul_zero c))

private theorem int_eos_exists_witness (x : Int) (_ : (0 : Int) < x) :
    ∃ (y : Int), y = x :=
  ⟨x, rfl⟩

private theorem int_eos_unique_witness
    (x : Int) (y1 : Int) (y2 : Int) (_ : (0 : Int) < x) (h1 : y1 = x) (h2 : y2 = x) :
    y1 = y2 :=
  Eq.trans h1 (Eq.symm h2)

private theorem int_one_nonneg (x : Int) (_ : (0 : Int) < x) : (0 : Int) ≤ 1 := by
  decide

private theorem int_mul_one_le_mono (a : Int) (b : Int) (h : a ≤ b) : a ≤ b :=
  h

private theorem bool_holistic_sound
    (u : Bool) (a : Bool) (hu : u = true) (ha : a = true) :
    and u a = true :=
  Eq.trans (congrArg (fun x => and x a) hu)
    (Eq.trans (congrArg (fun y => and true y) ha) rfl)

-- =====================================================================
-- L0：形式逻辑、语义三分与上下位合取反驳界（零算术载体）
-- =====================================================================

/-- L0：模型类上的理论与语义蕴涵关系。 -/
abbrev Theory (M : Type u) : Type u := M → Prop

abbrev Entails (M : Type u) (T : M → Prop) (P : M → Prop) : Prop :=
  ∀ (m : M), T m → P m

abbrev Satisfiable (M : Type u) (T : M → Prop) : Prop :=
  ∃ (m : M), T m

abbrev Unsat (M : Type u) (T : M → Prop) : Prop :=
  ¬ Satisfiable M T

abbrev WithProp (M : Type u) (T : M → Prop) (P : M → Prop) : M → Prop :=
  fun m => T m ∧ P m

abbrev SemanticallyDetermined (M : Type u) (T : M → Prop) (P : M → Prop) : Prop :=
  Entails M T P ∨ Entails M T (fun m => ¬ P m)

abbrev SemanticallyUndetermined (M : Type u) (T : M → Prop) (P : M → Prop) : Prop :=
  ¬ Entails M T P ∧ ¬ Entails M T (fun m => ¬ P m)

/-- L0 定理：语义三分穷尽性（任何理论与目标命题必居正蕴涵、负蕴涵或语义待定三者之一）。 -/
theorem semantic_trichotomy_exhaustive
    (M : Type u) (T : M → Prop) (P : M → Prop) :
    Entails M T P ∨ Entails M T (fun m => ¬ P m) ∨ SemanticallyUndetermined M T P :=
  match Classical.em (Entails M T P) with
  | Or.inl hPos => Or.inl hPos
  | Or.inr hNotPos =>
    match Classical.em (Entails M T (fun m => ¬ P m)) with
    | Or.inl hNeg => Or.inr (Or.inl hNeg)
    | Or.inr hNotNeg => Or.inr (Or.inr ⟨hNotPos, hNotNeg⟩)

/-- L0 定理：在理论可满足前提下，正蕴涵、负蕴涵与语义待定三分支两两互斥。 -/
theorem semantic_trichotomy_disjoint
    (M : Type u) (T : M → Prop) (P : M → Prop) (hSat : Satisfiable M T) :
    ¬ (Entails M T P ∧ Entails M T (fun m => ¬ P m)) ∧
    ¬ (Entails M T P ∧ SemanticallyUndetermined M T P) ∧
    ¬ (Entails M T (fun m => ¬ P m) ∧ SemanticallyUndetermined M T P) :=
  ⟨fun hBoth =>
     match hSat with
     | ⟨m, hTm⟩ => hBoth.2 m hTm (hBoth.1 m hTm),
   ⟨fun hPosUndet => hPosUndet.2.1 hPosUndet.1,
    fun hNegUndet => hNegUndet.2.2 hNegUndet.1⟩⟩

/-- L0 有限见证：未指定自由变元的开放状态严格处于语义待定分支，不可擅自二值闭合。 -/
theorem open_variable_undetermined_witness :
    ∃ (T : Bool → Prop) (P : Bool → Prop),
      Satisfiable Bool T ∧ SemanticallyUndetermined Bool T P :=
  ⟨fun b => b = true ∨ b = false,
   fun b => b = true,
   ⟨⟨true, Or.inl rfl⟩,
    ⟨fun hAll => (by decide : false ≠ true) (hAll false (Or.inr rfl)),
     fun hNotAll => hNotAll true (Or.inl rfl) rfl⟩⟩⟩

/-- L0 定理：全称量词论域反变性（超域上成立的全称命题向子域收缩保持成立）。 -/
theorem forall_domain_antitone
    (α : Type u) (A : α → Prop) (B : α → Prop) (P : α → Prop)
    (hSub : ∀ (x : α), A x → B x)
    (hAllB : ∀ (x : α), B x → P x) :
    ∀ (x : α), A x → P x :=
  fun x hAx => hAllB x (hSub x hAx)

/-- L0 反例：非空子域上的全称成立不能无条件外推至更大超域。 -/
theorem forall_domain_overreach_counterexample :
    ∃ (A : Bool → Prop) (B : Bool → Prop) (P : Bool → Prop),
      (∃ (x : Bool), A x) ∧
      (∀ (x : Bool), A x → B x) ∧
      (∀ (x : Bool), A x → P x) ∧
      ¬ (∀ (x : Bool), B x → P x) :=
  ⟨fun b => b = true,
   fun b => b = true ∨ b = false,
   fun b => b = true,
   ⟨⟨true, rfl⟩,
    ⟨fun _ h => Or.inl h,
     ⟨fun _ h => h,
      fun hAllB => (by decide : false ≠ true) (hAllB false (Or.inr rfl))⟩⟩⟩⟩

/-- L0 反例：空定义域上的全称命题恒真但并不蕴含存在实例。 -/
theorem empty_domain_forall_not_entails_exists :
    ∃ (A : Bool → Prop) (P : Bool → Prop),
      (∀ (x : Bool), A x → P x) ∧ ¬ (∃ (x : Bool), A x ∧ P x) :=
  ⟨fun b => b = true ∧ b = false,
   fun b => b = true,
   ⟨fun _ h => h.1,
    fun ⟨_, hA, _⟩ => (by decide : true ≠ false) (Eq.trans (Eq.symm hA.1) hA.2)⟩⟩

/-- L0 定理：下位附加约束合取反驳界（合取不可满足且上位在模型 m 成立时，在 m 处否定附加约束且上位仍可满足）。 -/
theorem subordinate_conjunction_refutation_scope
    (M : Type u) (Upper : M → Prop) (Sub : M → Prop)
    (hConjUnsat : Unsat M (WithProp M Upper Sub))
    (m : M) (hUpper : Upper m) :
    ¬ Sub m ∧ Satisfiable M Upper :=
  ⟨fun hSub => hConjUnsat ⟨m, ⟨hUpper, hSub⟩⟩, ⟨m, hUpper⟩⟩

/-- L0 定理：下位具体表示实例失效时，若存在同上位状态的替代实现，上位理论与可行实现族均保持可满足。 -/
theorem subordinate_realization_failure_preserves_upper
    (X : Type u) (Y : Type v) (proj : X → Y)
    (Upper : Y → Prop) (Sub : X → Prop)
    (xFail : X) (xAlt : X)
    (hSame : proj xFail = proj xAlt)
    (hUpper : Upper (proj xFail))
    (hFailSub : ¬ Sub xFail)
    (hAltSub : Sub xAlt) :
    ¬ (Upper (proj xFail) ∧ Sub xFail) ∧
    Satisfiable Y Upper ∧
    Satisfiable X (fun x => Upper (proj x) ∧ Sub x) :=
  ⟨fun h => hFailSub h.2,
   ⟨⟨proj xFail, hUpper⟩,
    ⟨xAlt, ⟨Eq.mp (congrArg Upper hSame) hUpper, hAltSub⟩⟩⟩⟩

/-- L0 有限非空见证：上位理论与下位约束各自可满足而合取不可满足时，上位理论并未被反驳。 -/
theorem subordinate_failure_not_refutes_upper_witness :
    ∃ (Upper : Bool → Prop) (Sub : Bool → Prop),
      Satisfiable Bool Upper ∧
      Satisfiable Bool Sub ∧
      Unsat Bool (WithProp Bool Upper Sub) ∧
      ¬ Unsat Bool Upper :=
  ⟨fun b => b = true,
   fun b => b = false,
   ⟨⟨true, rfl⟩,
    ⟨⟨false, rfl⟩,
     ⟨fun ⟨_, hU, hS⟩ => (by decide : true ≠ false) (Eq.trans (Eq.symm hU) hS),
      fun hUnsat => hUnsat ⟨true, rfl⟩⟩⟩⟩⟩

-- =====================================================================
-- L1：多态数学承载结构、度量、误差界、投影与代数抵消（零 L2H 混入）
-- =====================================================================

/-- L1 抽象空间区域载体：仅表示一般点集子域，不预设正体积下界等 L2H 建模假设。 -/
abbrev AbstractRegion (Pt : Type u) : Type u := Pt → Prop

/-- L1 多态载体：带零元、反对称偏序与单调加法的有序值域。 -/
structure OrderedValueDomain (V : Type u) where
  zero : V
  le : V → V → Prop
  lt : V → V → Prop
  le_refl : ∀ (a : V), le a a
  le_trans : ∀ (a : V) (b : V) (c : V), le a b → le b c → le a c
  le_antisymm : ∀ (a : V) (b : V), le a b → le b a → a = b
  le_of_lt : ∀ (a : V) (b : V), lt a b → le a b
  lt_of_lt_of_le : ∀ (a : V) (b : V) (c : V), lt a b → le b c → lt a c
  lt_not_le : ∀ (a : V) (b : V), lt a b → ¬ le b a
  add : V → V → V
  add_zero : ∀ (a : V), add a zero = a
  zero_add : ∀ (a : V), add zero a = a
  add_comm : ∀ (a : V) (b : V), add a b = add b a
  add_assoc : ∀ (a : V) (b : V) (c : V), add (add a b) c = add a (add b c)
  add_le_add_left : ∀ (a : V) (b : V) (c : V), le a b → le (add c a) (add c b)
  add_le_add_right : ∀ (a : V) (b : V) (c : V), le a b → le (add a c) (add b c)

abbrev intOrderedValueDomain : OrderedValueDomain Int := {
  zero := 0
  le := fun a b => a ≤ b
  lt := fun a b => a < b
  le_refl := Int.le_refl
  le_trans := fun _ _ _ h1 h2 => Int.le_trans h1 h2
  le_antisymm := int_le_antisymm_aux
  le_of_lt := fun _ _ h => Int.le_of_lt h
  lt_of_lt_of_le := fun _ _ _ h1 h2 => Int.lt_of_lt_of_le h1 h2
  lt_not_le := int_lt_not_le
  add := fun a b => a + b
  add_zero := Int.add_zero
  zero_add := Int.zero_add
  add_comm := Int.add_comm
  add_assoc := Int.add_assoc
  add_le_add_left := int_add_le_add_left_aux
  add_le_add_right := int_add_le_add_right_aux
}

theorem orderedValueDomain_nonempty : Nonempty (OrderedValueDomain Int) :=
  ⟨intOrderedValueDomain⟩

/-- L1 多态度量公理：在有序值域上满足非负性、同一性、对称性与三角不等式。 -/
abbrev IsMetric
    (α : Type u) (V : Type v) (O : OrderedValueDomain V) (d : α → α → V) : Prop :=
  (∀ (x : α) (y : α), O.le O.zero (d x y)) ∧
  (∀ (x : α) (y : α), d x y = O.zero ↔ x = y) ∧
  (∀ (x : α) (y : α), d x y = d y x) ∧
  (∀ (x : α) (y : α) (z : α), O.le (d x z) (O.add (d x y) (d y z)))

/-- L1 多态载体：可交换可消去加法群（纯代数结构，不绑定具体物理量或整数载体）。 -/
structure AdditiveCancelGroup (G : Type u) where
  zero : G
  add : G → G → G
  neg : G → G
  add_assoc : ∀ (a : G) (b : G) (c : G), add (add a b) c = add a (add b c)
  add_comm : ∀ (a : G) (b : G), add a b = add b a
  add_zero : ∀ (a : G), add a zero = a
  zero_add : ∀ (a : G), add zero a = a
  add_neg : ∀ (a : G), add a (neg a) = zero

abbrev intAdditiveCancelGroup : AdditiveCancelGroup Int := {
  zero := 0
  add := fun a b => a + b
  neg := fun a => -a
  add_assoc := Int.add_assoc
  add_comm := Int.add_comm
  add_zero := Int.add_zero
  zero_add := Int.zero_add
  add_neg := Int.add_right_neg
}

theorem additiveCancelGroup_nonempty : Nonempty (AdditiveCancelGroup Int) :=
  ⟨intAdditiveCancelGroup⟩

private theorem group_neg_add_self (G : Type u) (A : AdditiveCancelGroup G) (a : G) :
    A.add (A.neg a) a = A.zero :=
  Eq.trans (A.add_comm (A.neg a) a) (A.add_neg a)

private theorem group_neg_unique
    (G : Type u) (A : AdditiveCancelGroup G) (x : G) (y : G) (h : A.add x y = A.zero) :
    y = A.neg x :=
  Eq.trans
    (Eq.symm (A.zero_add y))
    (Eq.trans
      (congrArg (fun t => A.add t y) (Eq.symm (group_neg_add_self G A x)))
      (Eq.trans
        (A.add_assoc (A.neg x) x y)
        (Eq.trans
          (congrArg (fun t => A.add (A.neg x) t) h)
          (A.add_zero (A.neg x)))))

private theorem group_neg_add_distrib
    (G : Type u) (A : AdditiveCancelGroup G) (a : G) (b : G) :
    A.neg (A.add a b) = A.add (A.neg a) (A.neg b) :=
  Eq.symm (group_neg_unique G A (A.add a b) (A.add (A.neg a) (A.neg b))
    (Eq.trans
      (A.add_assoc a b (A.add (A.neg a) (A.neg b)))
      (Eq.trans
        (congrArg (fun t => A.add a t)
          (Eq.trans
            (Eq.symm (A.add_assoc b (A.neg a) (A.neg b)))
            (Eq.trans
              (congrArg (fun z => A.add z (A.neg b)) (A.add_comm b (A.neg a)))
              (Eq.trans
                (A.add_assoc (A.neg a) b (A.neg b))
                (Eq.trans
                  (congrArg (fun z => A.add (A.neg a) z) (A.add_neg b))
                  (A.add_zero (A.neg a)))))))
        (A.add_neg a))))

/-- L1：多态泛函单步不增仅推出新状态仍属于初值子水平集。 -/
abbrev SublevelStep
    (α : Type u) (V : Type v) (O : OrderedValueDomain V)
    (dom : α → Prop) (phi : α → V) (u1 : α) (u0 : α) : Prop :=
  dom u0 ∧ dom u1 ∧ O.le (phi u1) (phi u0)

theorem sublevel_step_intro
    (α : Type u) (V : Type v) (O : OrderedValueDomain V)
    (dom : α → Prop) (phi : α → V) (u0 : α) (u1 : α)
    (h0 : dom u0) (h1 : dom u1) (hLe : O.le (phi u1) (phi u0)) :
    SublevelStep α V O dom phi u1 u0 :=
  ⟨h0, ⟨h1, hLe⟩⟩

/-- L1 多态结构：目标泛函与误差度量之间的单调强制转换界。 -/
structure CoerciveBridge (α : Type u) (V : Type v) (O : OrderedValueDomain V) where
  dom : α → Prop
  phi : α → V
  err : α → V
  gap : V → V
  gap_mono : ∀ (a : V) (b : V), O.le a b → O.le (gap a) (gap b)
  err_le_gap : ∀ (u : α), dom u → O.le (err u) (gap (phi u))

theorem coerciveBridge_nonempty : Nonempty (CoerciveBridge Int Int intOrderedValueDomain) :=
  ⟨{
    dom := fun x => (0 : Int) ≤ x
    phi := fun x => x * x
    err := fun x => x * x
    gap := fun v => v
    gap_mono := int_mul_one_le_mono
    err_le_gap := fun u _ => Int.le_refl (u * u)
  }⟩

/-- L1 定理：泛函子水平集保持配合显式单调强制转换条件推出误差上界 E(u1) ≤ gap(Phi(u0))。 -/
theorem coercive_sublevel_to_error_bound
    (α : Type u) (V : Type v) (O : OrderedValueDomain V)
    (B : CoerciveBridge α V O) (u0 : α) (u1 : α)
    (hStep : SublevelStep α V O B.dom B.phi u1 u0) :
    O.le (B.err u1) (B.gap (B.phi u0)) :=
  O.le_trans (B.err u1) (B.gap (B.phi u1)) (B.gap (B.phi u0))
    (B.err_le_gap u1 hStep.2.1)
    (B.gap_mono (B.phi u1) (B.phi u0) hStep.2.2)

/-- L1 反例：缺乏误差强制转换条件时，泛函严格下降不能推出离散误差满足给定上界。 -/
theorem unbridged_decrease_not_error_bound :
    ∃ (dom : Int → Prop) (phi errMeas : Int → Int) (eps u0 u1 : Int),
      intOrderedValueDomain.lt intOrderedValueDomain.zero eps ∧
      SublevelStep Int Int intOrderedValueDomain dom phi u1 u0 ∧
      intOrderedValueDomain.lt (phi u1) (phi u0) ∧
      ¬ intOrderedValueDomain.le (errMeas u1) eps :=
  ⟨fun _ => (0 : Int) ≤ 1,
   fun x => x * x,
   fun x => (x + -2) * (x + -2),
   1,
   2,
   0,
   ⟨by decide,
    ⟨⟨by decide, ⟨by decide, by decide⟩⟩,
     ⟨by decide, by decide⟩⟩⟩⟩

/-- L1 多态结构：离散算子逆有界性（误差度量受关于残差度量的单调增益映射控制）。 -/
structure InverseStability (α : Type u) (V : Type v) (O : OrderedValueDomain V) where
  dom : α → Prop
  resNorm : α → V
  errNorm : α → V
  gain : V → V
  gain_zero : gain O.zero = O.zero
  gain_mono : ∀ (a : V) (b : V), O.le a b → O.le (gain a) (gain b)
  err_le_gain_res : ∀ (u : α), dom u → O.le (errNorm u) (gain (resNorm u))

theorem inverseStability_nonempty : Nonempty (InverseStability Int Int intOrderedValueDomain) :=
  ⟨{
    dom := fun x => (0 : Int) ≤ x
    resNorm := fun x => x * x
    errNorm := fun x => x * x
    gain := fun v => v
    gain_zero := rfl
    gain_mono := int_mul_one_le_mono
    err_le_gain_res := fun u _ => Int.le_refl (u * u)
  }⟩

/-- L1 定理：由离散算子逆有界性与局部截断残差界 R(u) ≤ b 共同推出离散解误差上界 E(u) ≤ gain(b)（不含物理假设）。 -/
theorem discrete_error_upper_bound
    (α : Type u) (V : Type v) (O : OrderedValueDomain V)
    (S : InverseStability α V O) (u : α) (resBound : V)
    (hDom : S.dom u) (hRes : O.le (S.resNorm u) resBound) :
    O.le (S.errNorm u) (S.gain resBound) :=
  O.le_trans (S.errNorm u) (S.gain (S.resNorm u)) (S.gain resBound)
    (S.err_le_gain_res u hDom)
    (S.gain_mono (S.resNorm u) resBound hRes)

/-- L1 反例：无单射条件时，残差为零不能推出解唯一。 -/
theorem zero_residual_nonunique_counterexample :
    ∃ (R : Int → Int) (u uStar : Int),
      R u = 0 ∧ R uStar = 0 ∧ u ≠ uStar :=
  ⟨fun x => x * (x + -1), 0, 1, ⟨by decide, ⟨by decide, by decide⟩⟩⟩

/-- L1 无穷域构造性反例（以 Nat 为指标）：无穷论域上的逐点收敛量词次序不蕴含一致收敛量词次序。 -/
theorem pointwise_not_uniform_quantifier_order :
    ∃ (Close : Nat → Nat → Prop),
      (∀ (x : Nat), ∃ (N : Nat), ∀ (n : Nat), N ≤ n → Close x n) ∧
      ¬ (∃ (N : Nat), ∀ (x : Nat), ∀ (n : Nat), N ≤ n → Close x n) :=
  ⟨fun x n => x ≤ n,
   ⟨fun x => ⟨x, fun _ hNn => hNn⟩,
    fun ⟨N, hUnif⟩ => nat_succ_not_le_self N (hUnif (Nat.succ N) N (Nat.le_refl N))⟩⟩

/-- L1 无穷网格族构造性反例（无除法整式尺度表示）：逐网格成立单调保零逆有界误差控制且残差随加密趋零，若增益因子随网格加密发散，仍不能推出误差随网格加密趋零。 -/
theorem per_mesh_bound_not_uniform_mesh_convergence :
    ∃ (denom resNum err gainFactor : Nat → Nat),
      (∀ (k : Nat), 0 < denom k) ∧
      (∀ (k : Nat), gainFactor k * 0 = 0) ∧
      (∀ (k : Nat) (a : Nat) (b : Nat), a ≤ b → gainFactor k * a ≤ gainFactor k * b) ∧
      (∀ (k : Nat), denom k * err k ≤ gainFactor k * resNum k) ∧
      (∀ (M : Nat), ∃ (K : Nat), ∀ (k : Nat), K ≤ k → M * resNum k < denom k) ∧
      ¬ (∃ (K : Nat), ∀ (k : Nat), K ≤ k → 2 * err k ≤ 1) :=
  ⟨fun k => Nat.succ k,
   fun _ => 1,
   fun _ => 1,
   fun k => Nat.succ k,
   ⟨fun k => Nat.succ_pos k,
    ⟨fun k => Nat.mul_zero (Nat.succ k),
     ⟨fun k _ _ hab => Nat.mul_le_mul_left (Nat.succ k) hab,
      ⟨fun k => Nat.le_refl (Nat.succ k * 1),
       ⟨fun M => ⟨M, fun k hMk => Nat.lt_succ_of_le (Eq.mp (congrArg (fun t => t ≤ k) (Eq.symm (Nat.mul_one M))) hMk)⟩,
        fun ⟨K, hConv⟩ => nat_succ_not_le_self 1 (hConv K (Nat.le_refl K))⟩⟩⟩⟩⟩⟩

/-- L1 多态结构：带标量乘法的幂等线性投影。 -/
structure IdempotentLinearProj (S : Type v) (V : Type u) where
  zero : V
  add : V → V → V
  smul : S → V → V
  proj : V → V
  add_zero : ∀ (v : V), add v zero = v
  idem : ∀ (v : V), proj (proj v) = proj v
  proj_add : ∀ (u : V) (w : V), proj (add u w) = add (proj u) (proj w)
  proj_smul : ∀ (c : S) (v : V), proj (smul c v) = smul c (proj v)

theorem idempotentLinearProj_nonempty : Nonempty (IdempotentLinearProj Int (Int × Int)) :=
  ⟨{
    zero := (0, 0)
    add := fun p q => (p.1 + q.1, p.2 + q.2)
    smul := fun c p => (c * p.1, c * p.2)
    proj := fun p => (p.1, 0)
    add_zero := int_prod_add_zero
    idem := fun _ => rfl
    proj_add := int_prod_proj_add
    proj_smul := int_prod_proj_smul
  }⟩

/-- L1 定理：幂等线性投影在叠加核空间扰动时保持像不变。 -/
theorem idempotent_proj_preserves_component
    (S : Type v) (V : Type u) (P : IdempotentLinearProj S V) (u : V) (w : V)
    (hw : P.proj w = P.zero) :
    P.proj (P.add u w) = P.proj u :=
  Eq.trans
    (P.proj_add u w)
    (Eq.trans (congrArg (fun z => P.add (P.proj u) z) hw) (P.add_zero (P.proj u)))

/-- L1 定理：对投影像叠加零空间扰动后再次投影，由幂等性与线性性仍回到原像。 -/
theorem idempotent_proj_fixes_image_with_kernel_perturbation
    (S : Type v) (V : Type u) (P : IdempotentLinearProj S V) (u : V) (w : V)
    (hw : P.proj w = P.zero) :
    P.proj (P.add (P.proj u) w) = P.proj u :=
  Eq.trans
    (P.proj_add (P.proj u) w)
    (Eq.trans
      (congrArg (fun z => P.add z (P.proj w)) (P.idem u))
      (Eq.trans
        (congrArg (fun z => P.add (P.proj u) z) hw)
        (P.add_zero (P.proj u))))

/-- L1 有限反例（无除法整式表示）：弯曲抛物线流形 y = x^2 上两点的弦中点脱离流形。 -/
theorem curved_parabola_chord_off_manifold_counterexample :
    ∃ (x1 y1 x2 y2 xm ym : Int),
      y1 = x1 * x1 ∧
      y2 = x2 * x2 ∧
      xm + xm = x1 + x2 ∧
      ym + ym = y1 + y2 ∧
      ym ≠ xm * xm :=
  ⟨-1, 1, 1, 1, 0, 1, ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, by decide⟩⟩⟩⟩⟩

/-- L1 纯代数恒等式：任意可交换可消去加法群中反对称对偶项在相邻求和时精确抵消。 -/
theorem antisymmetric_pair_sum_cancels
    (G : Type u) (A : AdditiveCancelGroup G) (a1 : G) (a2 : G) (f : G) :
    A.add (A.add a1 f) (A.add a2 (A.neg f)) = A.add a1 a2 :=
  Eq.trans
    (A.add_assoc a1 f (A.add a2 (A.neg f)))
    (congrArg (fun t => A.add a1 t)
      (Eq.trans
        (Eq.symm (A.add_assoc f a2 (A.neg f)))
        (Eq.trans
          (congrArg (fun z => A.add z (A.neg f)) (A.add_comm f a2))
          (Eq.trans
            (A.add_assoc a2 f (A.neg f))
            (Eq.trans
              (congrArg (fun z => A.add a2 z) (A.add_neg f))
              (A.add_zero a2))))))

/-- L1 纯代数计算：有限成对接触交换列表的总净贡献。 -/
def sumContactPairs
    (Idx : Type v) (G : Type u) (A : AdditiveCancelGroup G)
    (flux : Idx → Idx → G) : List (Idx × Idx) → G
  | [] => A.zero
  | p :: rest =>
    A.add (A.add (flux p.1 p.2) (flux p.2 p.1)) (sumContactPairs Idx G A flux rest)

/-- L1 纯代数定理：任意有限列表上的成对反对称接触交换总和恒为零元。 -/
theorem antisym_contact_exchange_cancels
    (Idx : Type v) (G : Type u) (A : AdditiveCancelGroup G)
    (flux : Idx → Idx → G)
    (hAntisym : ∀ (i : Idx) (j : Idx), flux j i = A.neg (flux i j)) :
    ∀ (contacts : List (Idx × Idx)), sumContactPairs Idx G A flux contacts = A.zero
  | [] => rfl
  | p :: rest =>
    Eq.trans
      (congrArg
        (fun z => A.add z (sumContactPairs Idx G A flux rest))
        (Eq.trans
          (congrArg (fun t => A.add (flux p.1 p.2) t) (hAntisym p.1 p.2))
          (A.add_neg (flux p.1 p.2))))
      (Eq.trans
        (A.zero_add (sumContactPairs Idx G A flux rest))
        (antisym_contact_exchange_cancels Idx G A flux hAntisym rest))

-- =====================================================================
-- L2H：连续介质可选建模假设与条件结论（全多态承载）
-- =====================================================================

/-- L2H 可选建模假设载体：正体积有限控制区域（多态有序值域，绝不下放至 L1）。 -/
structure PositiveVolumeRegion (V : Type u) (O : OrderedValueDomain V) where
  vol : V
  vmin : V
  vmin_pos : O.lt O.zero vmin
  vol_ge_vmin : O.le vmin vol

theorem positiveVolumeRegion_nonempty :
    Nonempty (PositiveVolumeRegion Int intOrderedValueDomain) :=
  ⟨{
    vol := 2
    vmin := 1
    vmin_pos := by decide
    vol_ge_vmin := by decide
  }⟩

theorem positiveVolumeRegion_vol_ne_zero
    (V : Type u) (O : OrderedValueDomain V) (R : PositiveVolumeRegion V O) :
    R.vol ≠ O.zero :=
  fun hZero =>
    O.lt_not_le O.zero O.zero
      (Eq.mp (congrArg (fun t => O.lt O.zero t) hZero)
        (O.lt_of_lt_of_le O.zero R.vmin R.vol R.vmin_pos R.vol_ge_vmin))
      (O.le_refl O.zero)

/-- L2H 运动学条件：给定区域、散度算子与速度场，在区域内逐点满足散度为零元。 -/
abbrev DivergenceFreeOn
    (X : Type u) (Vel : Type v) (V : Type w) (O : OrderedValueDomain V)
    (inRegion : AbstractRegion X) (divOp : (X → Vel) → X → V) (vel : X → Vel) : Prop :=
  ∀ (x : X), inRegion x → divOp vel x = O.zero

/-- L2H 可选建模假设载体：正质量伽利略速度平移（质量值域与速度加法群解耦）。 -/
structure GalileanBoost
    (V : Type u) (O : OrderedValueDomain V)
    (G : Type v) (A : AdditiveCancelGroup G) where
  mass : V
  mass_pos : O.lt O.zero mass
  shift : G

theorem galileanBoost_nonempty :
    Nonempty (GalileanBoost Int intOrderedValueDomain Int intAdditiveCancelGroup) :=
  ⟨{
    mass := 1
    mass_pos := by decide
    shift := 0
  }⟩

/-- L2H 定理：任意维速度加法群在常速度伽利略平移下相对速度差严格不变。 -/
theorem galilean_boost_rel_velocity_invariant
    (V : Type u) (O : OrderedValueDomain V)
    (G : Type v) (A : AdditiveCancelGroup G)
    (B : GalileanBoost V O G A) (u1 : G) (u2 : G) :
    A.add (A.add u2 B.shift) (A.neg (A.add u1 B.shift)) = A.add u2 (A.neg u1) :=
  Eq.trans
    (congrArg (fun t => A.add (A.add u2 B.shift) t) (group_neg_add_distrib G A u1 B.shift))
    (antisymmetric_pair_sum_cancels G A u2 (A.neg u1) B.shift)

/-- L2H 定理：在正体积控制区域与正质量伽利略平移假设下，相邻控制体公共界面的反对称通量精确抵消。 -/
theorem adjacent_control_volume_flux_cancels
    (V : Type u) (O : OrderedValueDomain V)
    (G : Type v) (A : AdditiveCancelGroup G)
    (R1 : PositiveVolumeRegion V O)
    (R2 : PositiveVolumeRegion V O)
    (B : GalileanBoost V O G A)
    (q1 : G) (q2 : G) (flux : G) :
    R1.vol ≠ O.zero ∧
    R2.vol ≠ O.zero ∧
    O.lt O.zero B.mass ∧
    A.add (A.add q1 flux) (A.add q2 (A.neg flux)) = A.add q1 q2 :=
  ⟨positiveVolumeRegion_vol_ne_zero V O R1,
   ⟨positiveVolumeRegion_vol_ne_zero V O R2,
    ⟨B.mass_pos, antisymmetric_pair_sum_cancels G A q1 q2 flux⟩⟩⟩

/-- L2H 可选建模假设载体：面向可测状态变量的状态方程存在唯一性与输运系数非负符号假设。 -/
structure MeasurableEosTransportHyp
    (X : Type u) (Z : Type u) (Y : Type u)
    (V : Type v) (O : OrderedValueDomain V) where
  admissible : X → Prop
  admissible_nonempty : ∃ (x : X), admissible x
  obsState : X → Z
  eosRel : Z → Y → Prop
  eos_exists : ∀ (x : X), admissible x → ∃ (y : Y), eosRel (obsState x) y
  eos_unique : ∀ (x : X) (y1 : Y) (y2 : Y),
    admissible x → eosRel (obsState x) y1 → eosRel (obsState x) y2 → y1 = y2
  viscosity : X → V
  conductivity : X → V
  viscosity_nonneg : ∀ (x : X), admissible x → O.le O.zero (viscosity x)
  conductivity_nonneg : ∀ (x : X), admissible x → O.le O.zero (conductivity x)

theorem measurableEosTransportHyp_nonempty :
    Nonempty (MeasurableEosTransportHyp Int Int Int Int intOrderedValueDomain) :=
  ⟨{
    admissible := fun x => (0 : Int) < x
    admissible_nonempty := ⟨1, by decide⟩
    obsState := fun x => x
    eosRel := fun z y => y = z
    eos_exists := int_eos_exists_witness
    eos_unique := int_eos_unique_witness
    viscosity := fun _ => 1
    conductivity := fun _ => 1
    viscosity_nonneg := int_one_nonneg
    conductivity_nonneg := int_one_nonneg
  }⟩

/-- L2H 定理：在可测状态方程与输运符号假设下，可容许状态的物态闭合唯一且黏性、导热系数非负。 -/
theorem measurable_eos_determines_closure
    (X : Type u) (Z : Type u) (Y : Type u)
    (V : Type v) (O : OrderedValueDomain V)
    (H : MeasurableEosTransportHyp X Z Y V O)
    (x : X) (hAdm : H.admissible x) (y1 : Y) (y2 : Y)
    (h1 : H.eosRel (H.obsState x) y1) (h2 : H.eosRel (H.obsState x) y2) :
    y1 = y2 ∧ O.le O.zero (H.viscosity x) ∧ O.le O.zero (H.conductivity x) :=
  ⟨H.eos_unique x y1 y2 hAdm h1 h2,
   ⟨H.viscosity_nonneg x hAdm, H.conductivity_nonneg x hAdm⟩⟩

/-- L2H 可选建模假设载体：相变界面无分母法向动量平衡及无零因子乘法前提。 -/
structure PhaseChangeJumpAssumptions (G : Type u) (A : AdditiveCancelGroup G) where
  mul : G → G → G
  mul_zero_left : ∀ (x : G), mul A.zero x = A.zero
  no_zero_divisors : ∀ (x : G) (y : G), mul x y = A.zero → x = A.zero ∨ y = A.zero
  rho1 : G
  rho2 : G
  j : G
  dp : G
  jump_balance : mul (mul dp rho1) rho2 = mul (mul j j) (A.add rho1 (A.neg rho2))
  flux_nonzero : j ≠ A.zero
  density_diff : A.add rho1 (A.neg rho2) ≠ A.zero

theorem phaseChangeJumpAssumptions_nonempty :
    Nonempty (PhaseChangeJumpAssumptions Int intAdditiveCancelGroup) :=
  ⟨{
    mul := fun x y => x * y
    mul_zero_left := int_mul_zero_left_aux
    no_zero_divisors := int_no_zero_divisors_aux
    rho1 := 2
    rho2 := 1
    j := 2
    dp := 2
    jump_balance := by decide
    flux_nonzero := by decide
    density_diff := by decide
  }⟩

/-- L2H 定理（无分母形式）：在无界面应力抵消且乘法无零因子条件下，非零跨相质量通量与相密度不等排除零压力跳跃。 -/
theorem phase_change_blocks_zero_pressure_jump
    (G : Type u) (A : AdditiveCancelGroup G)
    (mul : G → G → G)
    (hMulZeroLeft : ∀ (x : G), mul A.zero x = A.zero)
    (hNoZeroDiv : ∀ (x : G) (y : G), mul x y = A.zero → x = A.zero ∨ y = A.zero)
    (rho1 : G) (rho2 : G) (j : G) (dp : G)
    (hJump : mul (mul dp rho1) rho2 = mul (mul j j) (A.add rho1 (A.neg rho2)))
    (hFlux : j ≠ A.zero)
    (hDensityDiff : A.add rho1 (A.neg rho2) ≠ A.zero) :
    dp ≠ A.zero :=
  fun hDpZero =>
    let hLhsZero : mul (mul dp rho1) rho2 = A.zero :=
      Eq.trans
        (congrArg (fun t => mul (mul t rho1) rho2) hDpZero)
        (Eq.trans
          (congrArg (fun t => mul t rho2) (hMulZeroLeft rho1))
          (hMulZeroLeft rho2))
    let hRhsZero : mul (mul j j) (A.add rho1 (A.neg rho2)) = A.zero :=
      Eq.trans (Eq.symm hJump) hLhsZero
    match hNoZeroDiv (mul j j) (A.add rho1 (A.neg rho2)) hRhsZero with
    | Or.inl hJ2Zero =>
      match hNoZeroDiv j j hJ2Zero with
      | Or.inl hJZero => hFlux hJZero
      | Or.inr hJZero => hFlux hJZero
    | Or.inr hDiffZero => hDensityDiff hDiffZero

/-- L2H 定理：由显式相变界面法向动量平衡假设结构体直接推出法向压力跳跃非零元。 -/
theorem phase_change_jump_assumptions_nonzero
    (G : Type u) (A : AdditiveCancelGroup G)
    (J : PhaseChangeJumpAssumptions G A) :
    J.dp ≠ A.zero :=
  phase_change_blocks_zero_pressure_jump G A
    J.mul J.mul_zero_left J.no_zero_divisors
    J.rho1 J.rho2 J.j J.dp J.jump_balance J.flux_nonzero J.density_diff

/-- L2H 有限见证（无分母形式）：存在正相密度、非零跨界面质量通量与法向动量跳跃满足 Δp·ρ1·ρ2 = j^2·(ρ1 - ρ2) 且 Δp ≠ 0。 -/
theorem phase_change_pressure_jump_nonzero_witness :
    ∃ (rho1 rho2 j p1 p2 dp : Int),
      (0 : Int) < rho1 ∧ (0 : Int) < rho2 ∧
      rho1 ≠ rho2 ∧ j ≠ 0 ∧
      dp = p1 + -p2 ∧
      dp * rho1 * rho2 = (j * j) * (rho1 + -rho2) ∧
      dp ≠ 0 :=
  ⟨2, 1, 2, 3, 1, 2,
   ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, by decide⟩⟩⟩⟩⟩⟩⟩

/-- L2H 区分见证（j=4, ρ1=2, ρ2=1, Δp=8）：严格区分二次通量跳跃 Δp·ρ1·ρ2 = j^2·(ρ1 - ρ2) 与误漏平方项的线性乘积 j·ρ1·ρ2。 -/
theorem phase_change_pressure_jump_squared_flux_witness :
    ∃ (rho1 rho2 j p1 p2 dp : Int),
      (0 : Int) < rho1 ∧ (0 : Int) < rho2 ∧
      rho1 ≠ rho2 ∧ j ≠ 0 ∧
      dp = p1 + -p2 ∧
      dp * rho1 * rho2 = (j * j) * (rho1 + -rho2) ∧
      dp * rho1 * rho2 ≠ j * rho1 * rho2 ∧
      dp ≠ 0 :=
  ⟨2, 1, 4, 9, 1, 8,
   ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, by decide⟩⟩⟩⟩⟩⟩⟩⟩

-- =====================================================================
-- L2E：观测推断、同源多代理合取、复合假设归因与全周期成本比较
-- =====================================================================

/-- L2E 观测推断结构：多对一表征映射及其目标性质。 -/
structure ManyToOneMap (X : Type u) (R : Type v) where
  proj : X → R
  target : X → Prop

theorem manyToOneMap_nonempty : Nonempty (ManyToOneMap Bool Nat) :=
  ⟨{ proj := fun _ => 0, target := fun b => b = true }⟩

/-- L2E 定义：谓词经由给定表征映射分解。 -/
abbrev FactorsThrough (X : Type u) (R : Type v) (proj : X → R) (pred : X → Prop) : Prop :=
  ∃ (hat : R → Prop), ∀ (x : X), pred x ↔ hat (proj x)

/-- L2E 定理：若两个样本在多对一映射下同像而目标性质相反，则任何仅经像空间判定的谓词无法与目标性质等价。 -/
theorem many_to_one_indistinguishable
    (X : Type u) (R : Type v) (M : ManyToOneMap X R) (pred : X → Prop)
    (hFac : FactorsThrough X R M.proj pred)
    (xPos : X) (xNeg : X)
    (hEq : M.proj xPos = M.proj xNeg)
    (hPos : M.target xPos)
    (hNeg : ¬ M.target xNeg) :
    ¬ (∀ (x : X), pred x ↔ M.target x) :=
  fun hExact =>
    match hFac with
    | ⟨hat, hHat⟩ =>
      let hPredPos : pred xPos := (hExact xPos).mpr hPos
      let hHatPos : hat (M.proj xPos) := (hHat xPos).mp hPredPos
      let hHatNeg : hat (M.proj xNeg) := Eq.mp (congrArg hat hEq) hHatPos
      let hPredNeg : pred xNeg := (hHat xNeg).mpr hHatNeg
      hNeg ((hExact xNeg).mp hPredNeg)

/-- L2E 构造性定理（零公理）：多个代理若仅观测同一有损表征映射的像，其合取判定仍经由同一映射分解。 -/
theorem multi_agent_same_repr_conjunction_still_factored
    (Idx : Type w) (X : Type u) (R : Type v)
    (proj : X → R) (preds : Idx → X → Prop)
    (hEach : ∀ (i : Idx), FactorsThrough X R proj (preds i)) :
    FactorsThrough X R proj (fun x => ∀ (i : Idx), preds i x) :=
  ⟨fun r => ∀ (y : X), proj y = r → ∀ (i : Idx), preds i y,
   fun x =>
     ⟨fun hAll y hEq i =>
       match hEach i with
       | ⟨hat, hHat⟩ =>
         (hHat y).mpr (Eq.mp (congrArg hat (Eq.symm hEq)) ((hHat x).mp (hAll i))),
      fun hR i => hR x rfl i⟩⟩

/-- L2E 推论：两个以上代理共享同一有损表征时，其合取一致仍无法分辨同像异质样本。 -/
theorem multi_agent_same_repr_still_indistinguishable
    (X : Type u) (R : Type v)
    (M : ManyToOneMap X R) (pred1 : X → Prop) (pred2 : X → Prop)
    (hFac1 : FactorsThrough X R M.proj pred1)
    (hFac2 : FactorsThrough X R M.proj pred2)
    (xPos : X) (xNeg : X)
    (hEq : M.proj xPos = M.proj xNeg)
    (hPos : M.target xPos)
    (hNeg : ¬ M.target xNeg) :
    ¬ (∀ (x : X), (pred1 x ∧ pred2 x) ↔ M.target x) :=
  many_to_one_indistinguishable X R M
    (fun x => pred1 x ∧ pred2 x)
    (match hFac1, hFac2 with
     | ⟨hat1, h1⟩, ⟨hat2, h2⟩ =>
       ⟨fun r => hat1 r ∧ hat2 r,
        fun x =>
          ⟨fun hp => ⟨(h1 x).mp hp.1, (h2 x).mp hp.2⟩,
           fun hh => ⟨(h1 x).mpr hh.1, (h2 x).mpr hh.2⟩⟩⟩)
    xPos xNeg hEq hPos hNeg

/-- L2E 结构：上位模型与辅助通道联合参与观测检验的复合包。 -/
structure HolisticTestBundle (U : Type u) (A : Type v) (Obs : Type w) where
  hypValid : U → Prop
  auxValid : A → Prop
  predict : U → A → Obs
  observed : Obs
  compatible : Obs → Obs → Prop
  sound : ∀ (u : U) (a : A), hypValid u → auxValid a → compatible (predict u a) observed

theorem holisticTestBundle_nonempty : Nonempty (HolisticTestBundle Bool Bool Bool) :=
  ⟨{
    hypValid := fun u => u = true
    auxValid := fun a => a = true
    predict := fun u a => and u a
    observed := true
    compatible := fun o1 o2 => o1 = o2
    sound := bool_holistic_sound
  }⟩

/-- L2E 定理：复合假设观测失配仅否定“上位模型 ∧ 辅助通道”合取，不自动单向归咎于上位模型。 -/
theorem duhem_quine_conjunction_refutation_only
    (U : Type u) (A : Type v) (Obs : Type w)
    (B : HolisticTestBundle U A Obs) (u : U) (a : A)
    (hMismatch : ¬ B.compatible (B.predict u a) B.observed) :
    ¬ (B.hypValid u ∧ B.auxValid a) :=
  fun hBoth => hMismatch (B.sound u a hBoth.1 hBoth.2)

/-- L2E 有限双侧见证：同一观测检验包下，失配既可源于辅助通道失效（上位有效），也可源于上位失效（辅助有效）。 -/
theorem duhem_quine_mismatch_not_unique_to_hyp :
    ∃ (B : HolisticTestBundle Bool Bool Bool)
      (uGood : Bool) (aBad : Bool) (aGood : Bool) (uBad : Bool),
      ¬ B.compatible (B.predict uGood aBad) B.observed ∧
      B.hypValid uGood ∧ ¬ B.auxValid aBad ∧
      B.compatible (B.predict uGood aGood) B.observed ∧
      ¬ B.compatible (B.predict uBad aGood) B.observed ∧
      ¬ B.hypValid uBad ∧ B.auxValid aGood :=
  ⟨{
     hypValid := fun u => u = true
     auxValid := fun a => a = true
     predict := fun u a => and u a
     observed := true
     compatible := fun o1 o2 => o1 = o2
     sound := bool_holistic_sound
   },
   true, false, true, false,
   ⟨by decide, ⟨rfl, ⟨by decide, ⟨rfl, ⟨by decide, ⟨by decide, rfl⟩⟩⟩⟩⟩⟩⟩

/-- L2E 定义：非空达标任务集前提下，含离线制备、结构发现与失败试探的全周期成本优势充分条件。 -/
abbrev FullLifecycleAdvantage
    (V : Type u) (O : OrderedValueDomain V) (Task : Type v)
    (qualNew : Task → Prop) (qualBase : Task → Prop)
    (offline : V) (discovery : V) (online : V) (baseTotal : V) : Prop :=
  (∃ (t0 : Task), qualBase t0) ∧
  (∀ (t : Task), qualBase t → qualNew t) ∧
  O.le O.zero offline ∧
  O.le O.zero discovery ∧
  O.le O.zero online ∧
  O.le (O.add (O.add offline discovery) online) baseTotal

/-- L2E 定理：全周期非负成本优势充分条件蕴含非空达标以及在线、离线加发现与各单项均不高于基准全周期开销。 -/
theorem full_lifecycle_discovery_cost_comparison
    (V : Type u) (O : OrderedValueDomain V) (Task : Type v)
    (qualNew : Task → Prop) (qualBase : Task → Prop)
    (offline : V) (discovery : V) (online : V) (baseTotal : V)
    (hAdv : FullLifecycleAdvantage V O Task qualNew qualBase offline discovery online baseTotal) :
    (∃ (t0 : Task), qualNew t0) ∧
    (∀ (t : Task), qualBase t → qualNew t) ∧
    O.le online baseTotal ∧
    O.le (O.add offline discovery) baseTotal ∧
    O.le offline baseTotal ∧
    O.le discovery baseTotal :=
  let hNonemptyBase := hAdv.1
  let hQual := hAdv.2.1
  let hOff0 := hAdv.2.2.1
  let hDisc0 := hAdv.2.2.2.1
  let hOn0 := hAdv.2.2.2.2.1
  let hTot := hAdv.2.2.2.2.2
  let hNonemptyNew : ∃ (t0 : Task), qualNew t0 :=
    match hNonemptyBase with
    | ⟨t0, ht0⟩ => ⟨t0, hQual t0 ht0⟩
  let hOffLeOffDisc : O.le offline (O.add offline discovery) :=
    Eq.mp (congrArg (fun t => O.le t (O.add offline discovery)) (O.add_zero offline))
      (O.add_le_add_left O.zero discovery offline hDisc0)
  let hDiscLeOffDisc : O.le discovery (O.add offline discovery) :=
    Eq.mp (congrArg (fun t => O.le t (O.add offline discovery)) (O.zero_add discovery))
      (O.add_le_add_right O.zero offline discovery hOff0)
  let hOffDiscNonneg : O.le O.zero (O.add offline discovery) :=
    O.le_trans O.zero offline (O.add offline discovery) hOff0 hOffLeOffDisc
  let hOnLeTot : O.le online (O.add (O.add offline discovery) online) :=
    Eq.mp (congrArg (fun t => O.le t (O.add (O.add offline discovery) online)) (O.zero_add online))
      (O.add_le_add_right O.zero (O.add offline discovery) online hOffDiscNonneg)
  let hOffDiscLeTot : O.le (O.add offline discovery) (O.add (O.add offline discovery) online) :=
    Eq.mp
      (congrArg (fun t => O.le t (O.add (O.add offline discovery) online))
        (O.add_zero (O.add offline discovery)))
      (O.add_le_add_left O.zero online (O.add offline discovery) hOn0)
  let hOffDiscLeBase : O.le (O.add offline discovery) baseTotal :=
    O.le_trans (O.add offline discovery) (O.add (O.add offline discovery) online) baseTotal
      hOffDiscLeTot hTot
  ⟨hNonemptyNew,
   ⟨hQual,
    ⟨O.le_trans online (O.add (O.add offline discovery) online) baseTotal hOnLeTot hTot,
     ⟨hOffDiscLeBase,
      ⟨O.le_trans offline (O.add offline discovery) baseTotal hOffLeOffDisc hOffDiscLeBase,
       O.le_trans discovery (O.add offline discovery) baseTotal hDiscLeOffDisc hOffDiscLeBase⟩⟩⟩⟩⟩

/-- L2E 有限反例：仅在线单步开销低于基准不能推出含离线制备与结构发现/失败试探的全周期成本更优。 -/
theorem online_only_speedup_not_full_lifecycle_advantage :
    ∃ (offline discovery online baseTotal : Int),
      intOrderedValueDomain.le intOrderedValueDomain.zero offline ∧
      intOrderedValueDomain.le intOrderedValueDomain.zero discovery ∧
      intOrderedValueDomain.le intOrderedValueDomain.zero online ∧
      intOrderedValueDomain.lt online baseTotal ∧
      ¬ intOrderedValueDomain.le ((offline + discovery) + online) baseTotal :=
  ⟨80, 20, 1, 10, ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, by decide⟩⟩⟩⟩⟩

end CaeAxioms.Core
