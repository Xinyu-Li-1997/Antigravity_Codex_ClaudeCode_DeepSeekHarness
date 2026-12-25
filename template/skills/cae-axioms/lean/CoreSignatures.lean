-- Copyright 2026 Xinyu Li (Xinyu-Li-1997)
-- SPDX-License-Identifier: Apache-2.0
/-
  CoreSignatures.lean
  基于 Lean 4.36.0 内置 Init 核心的十四扇区（1+5+6+2 四环架构）单向无环多态基础概念与定理库（零外部依赖、全显式参数）。
  结构约定：
  1. 第 0 环纯逻辑根扇区（logic_identifiability）完全不引入具体算术载体（Int、Nat、Bool）或物理与评估假设；
  2. 第 1 环纯数学核心四扇区（代数算子、微分流形与度规几何、参数流形与广义非线性规划、泛函赋距空间）与测度随机扇区严禁反向依赖物理建模、平衡统计热力学、连续演化或离散载体；
  3. 第 2 环中支线 B（statistical_thermodynamics 平衡统计热力学与强度状态，无宏观时间演化算子）与支线 A（rational_mechanics 理性力学与世界管广延守恒）上游正交，二者在连续 DAE/PDE 交汇，全部十二个上游扇区严禁反向依赖有限计算机器算术或晚绑定求积载体；互斥前提同链共现由爆炸原理阻断；
  4. 全部公开声明仅使用显式圆括号参数 (x : T)，零隐式或类型类参数、零自定义公理、零孤立死字段、零未使用前提、零结论前置；
  5. 每个公开结构体均附带公开零前提非退化 Nonempty 可满足性证明。
-/

set_option autoImplicit false
universe u v w r s u0 u1 u2 u3 u4 u5 u6 u7 u8

namespace CaeAxioms.Core

-- =====================================================================
-- 纯逻辑根扇区：形式逻辑、集合映射、语义三态、爆炸原理、商映射可辨识与七分条件角色（零算术载体）
-- =====================================================================

/-- 纯逻辑两点离散载体（零算术、零 Bool 依赖，仅用于纯逻辑根可满足性与不可蕴涵见证）。 -/
inductive LogicTwoPoint : Type u
  | left : LogicTwoPoint
  | right : LogicTwoPoint

/-- 非空见证：LogicTwoPoint 纯逻辑两点载体存在构造性实例。 -/
theorem logicTwoPoint_nonempty : Nonempty (LogicTwoPoint.{u}) :=
  ⟨LogicTwoPoint.left⟩

/-- 纯逻辑定理：纯逻辑两点载体的两个构造子严格不等（零 Nat、零 Bool、零 decide 依赖）。 -/
theorem logicTwoPoint_left_ne_right :
    (LogicTwoPoint.left : LogicTwoPoint.{u}) ≠ LogicTwoPoint.right :=
  fun h =>
    Eq.mp
      (congrArg (fun x => match x with | LogicTwoPoint.left => True | LogicTwoPoint.right => False) h)
      trivial

/-- 模型类上的理论。 -/
abbrev Theory (M : Type u) : Type u := M → Prop

/-- 集合上的一元谓词。 -/
abbrev Predicate (α : Type u) : Type u := α → Prop

/-- 两论域之间的二元关系。 -/
abbrev BinaryRel (α : Type u) (β : Type v) : Type (max u v) := α → β → Prop

/-- 集合 A 到集合 B 的单值全关系（映射）。 -/
abbrev IsMapping
    (α : Type u) (β : Type v)
    (A : α → Prop) (B : β → Prop) (R : α → β → Prop) : Prop :=
  ∀ (x : α), A x → ∃ (y : β), B y ∧ R x y ∧ ∀ (z : β), B z → R x z → z = y

/-- 集合包含。 -/
abbrev Subset (α : Type u) (A : α → Prop) (B : α → Prop) : Prop :=
  ∀ (x : α), A x → B x

/-- 集合不相交。 -/
abbrev Disjoint (α : Type u) (A : α → Prop) (B : α → Prop) : Prop :=
  ∀ (x : α), A x → ¬ B x

/-- 二元集合并（配合 Disjoint 构成不交并）。 -/
abbrev DisjointUnion (α : Type u) (A : α → Prop) (B : α → Prop) : α → Prop :=
  fun x => A x ∨ B x

/-- 映射单射性。 -/
abbrev Injective (α : Type u) (β : Type v) (f : α → β) : Prop :=
  ∀ (x : α) (y : α), f x = f y → x = y

/-- 语义蕴涵。 -/
abbrev Entails (M : Type u) (T : M → Prop) (P : M → Prop) : Prop :=
  ∀ (m : M), T m → P m

/-- 理论可满足性。 -/
abbrev Satisfiable (M : Type u) (T : M → Prop) : Prop :=
  ∃ (m : M), T m

/-- 理论不可满足性。 -/
abbrev Unsat (M : Type u) (T : M → Prop) : Prop :=
  ¬ Satisfiable M T

/-- 向理论附加命题形成合取理论。 -/
abbrev WithProp (M : Type u) (T : M → Prop) (P : M → Prop) : M → Prop :=
  fun m => T m ∧ P m

/-- 语义已定状态（正蕴涵或负蕴涵至少其一成立）。 -/
abbrev SemanticallyDetermined (M : Type u) (T : M → Prop) (P : M → Prop) : Prop :=
  Entails M T P ∨ Entails M T (fun m => ¬ P m)

/-- 语义待定状态（正蕴涵与负蕴涵均不成立）。 -/
abbrev SemanticallyUndetermined (M : Type u) (T : M → Prop) (P : M → Prop) : Prop :=
  ¬ Entails M T P ∧ ¬ Entails M T (fun m => ¬ P m)

/-- 定理：语义三分穷尽性。 -/
theorem semantic_trichotomy_exhaustive
    (M : Type u) (T : M → Prop) (P : M → Prop) :
    Entails M T P ∨ Entails M T (fun m => ¬ P m) ∨ SemanticallyUndetermined M T P :=
  match Classical.em (Entails M T P) with
  | Or.inl hPos => Or.inl hPos
  | Or.inr hNotPos =>
    match Classical.em (Entails M T (fun m => ¬ P m)) with
    | Or.inl hNeg => Or.inr (Or.inl hNeg)
    | Or.inr hNotNeg => Or.inr (Or.inr ⟨hNotPos, hNotNeg⟩)

/-- 定理：在理论可满足前提下，正蕴涵、负蕴涵与语义待定三分支两两互斥。 -/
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

/-- 有限见证：未指定自由变元的开放状态严格处于语义待定分支（类型签名全多态零具体载体）。 -/
theorem open_variable_undetermined_witness :
    ∃ (α : Type) (T : α → Prop) (P : α → Prop),
      Satisfiable α T ∧ SemanticallyUndetermined α T P :=
  ⟨LogicTwoPoint.{0},
   fun b => b = LogicTwoPoint.left ∨ b = LogicTwoPoint.right,
   fun b => b = LogicTwoPoint.left,
   ⟨⟨LogicTwoPoint.left, Or.inl rfl⟩,
    ⟨fun hAll => logicTwoPoint_left_ne_right.{0} (Eq.symm (hAll LogicTwoPoint.right (Or.inr rfl))),
     fun hNotAll => hNotAll LogicTwoPoint.left (Or.inl rfl) rfl⟩⟩⟩

/-- 定理：全称量词论域反变性（超域上成立的全称命题向子域收缩保持成立）。 -/
theorem forall_domain_antitone
    (α : Type u) (A : α → Prop) (B : α → Prop) (P : α → Prop)
    (hSub : Subset α A B)
    (hAllB : Entails α B P) :
    Entails α A P :=
  fun x hAx => hAllB x (hSub x hAx)

/-- 有限反例：非空子域上的全称成立不能无条件外推至更大超域（类型签名全多态零具体载体）。 -/
theorem forall_domain_overreach_counterexample :
    ∃ (α : Type) (A : α → Prop) (B : α → Prop) (P : α → Prop),
      Satisfiable α A ∧
      Subset α A B ∧
      Entails α A P ∧
      ¬ Entails α B P :=
  ⟨LogicTwoPoint.{0},
   fun b => b = LogicTwoPoint.left,
   fun b => b = LogicTwoPoint.left ∨ b = LogicTwoPoint.right,
   fun b => b = LogicTwoPoint.left,
   ⟨⟨LogicTwoPoint.left, rfl⟩,
    ⟨fun _ h => Or.inl h,
     ⟨fun _ h => h,
      fun hAllB => logicTwoPoint_left_ne_right.{0} (Eq.symm (hAllB LogicTwoPoint.right (Or.inr rfl)))⟩⟩⟩⟩

/-- 有限反例：空定义域上的全称命题恒真但并不蕴涵存在实例（类型签名全多态零具体载体）。 -/
theorem empty_domain_forall_not_entails_exists :
    ∃ (α : Type) (A : α → Prop) (P : α → Prop),
      Entails α A P ∧ ¬ Satisfiable α (WithProp α A P) :=
  ⟨LogicTwoPoint.{0},
   fun b => b = LogicTwoPoint.left ∧ b = LogicTwoPoint.right,
   fun b => b = LogicTwoPoint.left,
   ⟨fun _ h => h.1,
    fun ⟨_, hA, _⟩ => logicTwoPoint_left_ne_right.{0} (Eq.trans (Eq.symm hA.1) hA.2)⟩⟩

/-- 定理：异类量词次序单向蕴涵定理（存在全称蕴涵全称存在）。 -/
theorem exists_forall_implies_forall_exists
    (α : Type u) (β : Type v) (R : α → β → Prop)
    (hExAll : ∃ (y : β), ∀ (x : α), R x y) :
    ∀ (x : α), ∃ (y : β), R x y :=
  fun x =>
    match hExAll with
    | ⟨y, hAll⟩ => ⟨y, hAll x⟩

/-- 有限反例：全称存在不蕴涵存在全称（类型签名全多态零具体载体）。 -/
theorem forall_exists_not_implies_exists_forall_witness :
    ∃ (α : Type) (β : Type) (R : α → β → Prop),
      (∀ (x : α), ∃ (y : β), R x y) ∧
      ¬ (∃ (y : β), ∀ (x : α), R x y) :=
  ⟨LogicTwoPoint.{0},
   LogicTwoPoint.{0},
   fun x y => x = y,
   ⟨fun x => ⟨x, rfl⟩,
    fun ⟨y, hAll⟩ =>
      match y with
      | LogicTwoPoint.left => logicTwoPoint_left_ne_right.{0} (Eq.symm (hAll LogicTwoPoint.right))
      | LogicTwoPoint.right => logicTwoPoint_left_ne_right.{0} (hAll LogicTwoPoint.left)⟩⟩

/-- 定理：合取蕴涵逆否律（若 U 与 S 共同推出 C，则 C 失效仅否定 U 与 S 的合取）。 -/
theorem conjunction_contrapositive
    (M : Type u) (U : M → Prop) (S : M → Prop) (C : M → Prop)
    (hSound : ∀ (m : M), U m → S m → C m)
    (m : M) (hNotC : ¬ C m) :
    ¬ (U m ∧ S m) :=
  fun hBoth => hNotC (hSound m hBoth.1 hBoth.2)

/-- 定理：下位附加约束合取反驳界定理。 -/
theorem subordinate_conjunction_refutation_scope
    (M : Type u) (Upper : M → Prop) (Sub : M → Prop)
    (hConjUnsat : Unsat M (WithProp M Upper Sub))
    (m : M) (hUpper : Upper m) :
    ¬ Sub m ∧ Satisfiable M Upper :=
  ⟨fun hSub => hConjUnsat ⟨m, ⟨hUpper, hSub⟩⟩, ⟨m, hUpper⟩⟩

/-- 定理：互斥前提合取不可满足时在同一模型上同时断言二者触发爆炸原理（可导出任意命题 Q）。 -/
theorem incompatible_hypotheses_explode
    (M : Type u) (H1 : M → Prop) (H2 : M → Prop) (Q : M → Prop)
    (hUnsat : Unsat M (WithProp M H1 H2))
    (m : M) (h1 : H1 m) (h2 : H2 m) :
    Q m :=
  False.elim (hUnsat ⟨m, ⟨h1, h2⟩⟩)

/-- 定理：下位具体表示实例失效时，若存在同上位状态的替代实现，上位理论与可行实现族保持可满足。 -/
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

/-- 有限非空见证：上位理论与下位约束各自可满足而合取不可满足时，上位理论未受反驳（类型签名全多态零具体载体）。 -/
theorem subordinate_failure_not_refutes_upper_witness :
    ∃ (α : Type) (Upper : α → Prop) (Sub : α → Prop),
      Satisfiable α Upper ∧
      Satisfiable α Sub ∧
      Unsat α (WithProp α Upper Sub) ∧
      ¬ Unsat α Upper :=
  ⟨LogicTwoPoint.{0},
   fun b => b = LogicTwoPoint.left,
   fun b => b = LogicTwoPoint.right,
   ⟨⟨LogicTwoPoint.left, rfl⟩,
    ⟨⟨LogicTwoPoint.right, rfl⟩,
     ⟨fun ⟨_, hU, hS⟩ => logicTwoPoint_left_ne_right.{0} (Eq.trans (Eq.symm hU) hS),
      fun hUnsat => hUnsat ⟨LogicTwoPoint.left, rfl⟩⟩⟩⟩⟩

/-- 有限反例：由母理论附加下位假设推出派生结论后，仅凭母理论与派生结论成立不蕴涵该下位假设成立（阻断以约化派生方程残差归零循环反证约化前提；类型签名全多态零具体载体）。 -/
theorem subordinate_consequence_not_establishes_hypothesis_witness :
    ∃ (M : Type) (U : M → Prop) (H : M → Prop) (E : M → Prop),
      Entails M (WithProp M U H) E ∧
      Satisfiable M (WithProp M U (fun m => E m ∧ ¬ H m)) :=
  ⟨LogicTwoPoint.{0},
   fun b => b = LogicTwoPoint.left ∨ b = LogicTwoPoint.right,
   fun b => b = LogicTwoPoint.left,
   fun b => b = LogicTwoPoint.left ∨ b = LogicTwoPoint.right,
   ⟨fun _ h => h.1,
    ⟨LogicTwoPoint.right, ⟨Or.inr rfl, ⟨Or.inr rfl, fun hEq => logicTwoPoint_left_ne_right.{0} (Eq.symm hEq)⟩⟩⟩⟩⟩

/-- 定义：谓词经由商映射原像拉回分解。 -/
abbrev FactorsThrough (X : Type u) (R : Type v) (proj : X → R) (pred : X → Prop) : Prop :=
  ∃ (hat : R → Prop), ∀ (x : X), pred x ↔ hat (proj x)

/-- 构造性定理：经同一映射分解的任意指标谓词族，其全称合取仍经同一映射分解。 -/
theorem factorsThrough_indexed_forall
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
      fun hPull i => hPull x rfl i⟩⟩

/-- 结构：带同像异质样本冲突的多对一映射通道。 -/
structure ManyToOneChannel (X : Type u) (R : Type v) where
  proj : X → R
  target : X → Prop
  xPos : X
  xNeg : X
  same_image : proj xPos = proj xNeg
  pos_holds : target xPos
  neg_fails : ¬ target xNeg

/-- 非空见证：ManyToOneChannel 结构存在有限可满足实例。 -/
theorem manyToOneChannel_nonempty : Nonempty (ManyToOneChannel LogicTwoPoint.{0} LogicTwoPoint.{0}) :=
  ⟨{
    proj := fun _ => LogicTwoPoint.left
    target := fun b => b = LogicTwoPoint.left
    xPos := LogicTwoPoint.left
    xNeg := LogicTwoPoint.right
    same_image := rfl
    pos_holds := rfl
    neg_fails := fun hEq => logicTwoPoint_left_ne_right.{0} (Eq.symm hEq)
  }⟩

/-- 定理：多对一映射同像不可区分性（任何经像空间分解的谓词都无法与目标谓词等价）。 -/
theorem many_to_one_indistinguishable
    (X : Type u) (R : Type v) (C : ManyToOneChannel X R) (pred : X → Prop)
    (hFac : FactorsThrough X R C.proj pred) :
    ¬ (∀ (x : X), pred x ↔ C.target x) :=
  fun hExact =>
    match hFac with
    | ⟨hat, hHat⟩ =>
      let hPredPos : pred C.xPos := (hExact C.xPos).mpr C.pos_holds
      let hHatPos : hat (C.proj C.xPos) := (hHat C.xPos).mp hPredPos
      let hHatNeg : hat (C.proj C.xNeg) := Eq.mp (congrArg hat C.same_image) hHatPos
      let hPredNeg : pred C.xNeg := (hHat C.xNeg).mpr hHatNeg
      C.neg_fails ((hExact C.xNeg).mp hPredNeg)

/-- 定义：条件相对目标的充要角色。 -/
abbrev RoleEquiv (M : Type u) (C : M → Prop) (T : M → Prop) : Prop :=
  Entails M C T ∧ Entails M T C

/-- 定义：条件相对目标的单向充分角色。 -/
abbrev RoleSufficientOnly (M : Type u) (C : M → Prop) (T : M → Prop) : Prop :=
  Entails M C T ∧ ¬ Entails M T C

/-- 定义：条件相对目标的单向必要角色。 -/
abbrev RoleNecessaryOnly (M : Type u) (C : M → Prop) (T : M → Prop) : Prop :=
  ¬ Entails M C T ∧ Entails M T C

/-- 定义：条件相对目标的单向否决角色。 -/
abbrev RoleVetoOnly (M : Type u) (C : M → Prop) (T : M → Prop) : Prop :=
  Entails M C (fun m => ¬ T m) ∧ ¬ Entails M (fun m => ¬ C m) T

/-- 定义：条件相对目标的互补否决角色。 -/
abbrev RoleComplementaryVeto (M : Type u) (C : M → Prop) (T : M → Prop) : Prop :=
  Entails M C (fun m => ¬ T m) ∧ Entails M (fun m => ¬ C m) T

/-- 定义：条件的否定单向确立目标角色。 -/
abbrev RoleNegEstablishes (M : Type u) (C : M → Prop) (T : M → Prop) : Prop :=
  ¬ Entails M C (fun m => ¬ T m) ∧ Entails M (fun m => ¬ C m) T

/-- 定义：条件相对目标的逻辑独立角色。 -/
abbrev RoleIndependent (M : Type u) (C : M → Prop) (T : M → Prop) : Prop :=
  ¬ Entails M C T ∧ ¬ Entails M T C ∧ ¬ Entails M C (fun m => ¬ T m) ∧ ¬ Entails M (fun m => ¬ C m) T

/-- 结构：背景域内非平凡条件与非平凡目标谓词配对。 -/
structure ObjectiveRoleSpec (M : Type u) where
  cond : M → Prop
  target : M → Prop
  cond_sat : Satisfiable M cond
  not_cond_sat : Satisfiable M (fun m => ¬ cond m)
  target_sat : Satisfiable M target
  not_target_sat : Satisfiable M (fun m => ¬ target m)

/-- 非空见证：ObjectiveRoleSpec 结构存在有限可满足实例。 -/
theorem objectiveRoleSpec_nonempty : Nonempty (ObjectiveRoleSpec LogicTwoPoint.{0}) :=
  ⟨{
    cond := fun b => b = LogicTwoPoint.left
    target := fun b => b = LogicTwoPoint.left
    cond_sat := ⟨LogicTwoPoint.left, rfl⟩
    not_cond_sat := ⟨LogicTwoPoint.right, fun hEq => logicTwoPoint_left_ne_right.{0} (Eq.symm hEq)⟩
    target_sat := ⟨LogicTwoPoint.left, rfl⟩
    not_target_sat := ⟨LogicTwoPoint.right, fun hEq => logicTwoPoint_left_ne_right.{0} (Eq.symm hEq)⟩
  }⟩

/-- 定理：在非平凡条件与非平凡目标前提下，七类逻辑角色穷尽且两两互斥（正向三类与反向三类经四个可满足前提严格隔离，逻辑独立与其余六类全部互斥）。 -/
theorem objective_role_exhaustive_and_independent_exclusive
    (M : Type u) (S : ObjectiveRoleSpec M) :
    (RoleEquiv M S.cond S.target ∨
     RoleSufficientOnly M S.cond S.target ∨
     RoleNecessaryOnly M S.cond S.target ∨
     RoleVetoOnly M S.cond S.target ∨
     RoleComplementaryVeto M S.cond S.target ∨
     RoleNegEstablishes M S.cond S.target ∨
     RoleIndependent M S.cond S.target) ∧
    (¬ (Entails M S.cond S.target ∧ Entails M S.cond (fun m => ¬ S.target m)) ∧
     ¬ (Entails M S.cond S.target ∧ Entails M (fun m => ¬ S.cond m) S.target) ∧
     ¬ (Entails M S.target S.cond ∧ Entails M S.cond (fun m => ¬ S.target m)) ∧
     ¬ (Entails M S.target S.cond ∧ Entails M (fun m => ¬ S.cond m) S.target)) ∧
    (RoleIndependent M S.cond S.target →
      ¬ RoleEquiv M S.cond S.target ∧
      ¬ RoleSufficientOnly M S.cond S.target ∧
      ¬ RoleNecessaryOnly M S.cond S.target ∧
      ¬ RoleVetoOnly M S.cond S.target ∧
      ¬ RoleComplementaryVeto M S.cond S.target ∧
      ¬ RoleNegEstablishes M S.cond S.target) ∧
    (RoleNecessaryOnly M S.cond S.target → ¬ Entails M S.cond S.target) :=
  ⟨match Classical.em (Entails M S.cond S.target) with
   | Or.inl hCT =>
     match Classical.em (Entails M S.target S.cond) with
     | Or.inl hTC => Or.inl ⟨hCT, hTC⟩
     | Or.inr hNotTC => Or.inr (Or.inl ⟨hCT, hNotTC⟩)
   | Or.inr hNotCT =>
     match Classical.em (Entails M S.target S.cond) with
     | Or.inl hTC => Or.inr (Or.inr (Or.inl ⟨hNotCT, hTC⟩))
     | Or.inr hNotTC =>
       match Classical.em (Entails M S.cond (fun m => ¬ S.target m)) with
       | Or.inl hCNotT =>
         match Classical.em (Entails M (fun m => ¬ S.cond m) S.target) with
         | Or.inl hNotCT2 => Or.inr (Or.inr (Or.inr (Or.inr (Or.inl ⟨hCNotT, hNotCT2⟩))))
         | Or.inr hNot2 => Or.inr (Or.inr (Or.inr (Or.inl ⟨hCNotT, hNot2⟩)))
       | Or.inr hNotCNotT =>
         match Classical.em (Entails M (fun m => ¬ S.cond m) S.target) with
         | Or.inl hNotCT2 => Or.inr (Or.inr (Or.inr (Or.inr (Or.inr (Or.inl ⟨hNotCNotT, hNotCT2⟩)))))
         | Or.inr hNot2 => Or.inr (Or.inr (Or.inr (Or.inr (Or.inr (Or.inr ⟨hNotCT, hNotTC, hNotCNotT, hNot2⟩)))))
   ,
   ⟨⟨fun hPair =>
       match S.cond_sat with
       | ⟨m, hCm⟩ => hPair.2 m hCm (hPair.1 m hCm),
     ⟨fun hPair =>
        match S.not_target_sat with
        | ⟨m, hNotTm⟩ =>
          match Classical.em (S.cond m) with
          | Or.inl hCm => hNotTm (hPair.1 m hCm)
          | Or.inr hNotCm => hNotTm (hPair.2 m hNotCm),
      ⟨fun hPair =>
         match S.target_sat with
         | ⟨m, hTm⟩ => hPair.2 m (hPair.1 m hTm) hTm,
       fun hPair =>
         match S.not_cond_sat with
         | ⟨m, hNotCm⟩ => hNotCm (hPair.1 m (hPair.2 m hNotCm))⟩⟩⟩,
    ⟨fun hInd =>
       ⟨fun h => hInd.1 h.1,
        ⟨fun h => hInd.1 h.1,
         ⟨fun h => hInd.2.1 h.2,
          ⟨fun h => hInd.2.2.1 h.1,
           ⟨fun h => hInd.2.2.1 h.1,
            fun h => hInd.2.2.2 h.2⟩⟩⟩⟩⟩,
     fun hNec => hNec.1⟩⟩⟩

/-- 纯逻辑定理：单向必要条件必存在满足条件而违背目标的反例模型；显式联立目标所蕴涵的选支附加前提且合取条件推出目标时，合取条件升格为充要角色。 -/
theorem necessary_only_countermodel_and_branch_equiv_completion
    (M : Type u) (C : M → Prop) (T : M → Prop) (G : M → Prop)
    (hNec : RoleNecessaryOnly M C T) :
    (∃ (m : M), C m ∧ ¬ T m) ∧
    (Entails M T G → Entails M (WithProp M C G) T → RoleEquiv M (WithProp M C G) T) :=
  ⟨Classical.byContradiction (fun hNoCounter =>
     hNec.1 (fun m hCm =>
       Classical.byContradiction (fun hNotTm => hNoCounter ⟨m, ⟨hCm, hNotTm⟩⟩))),
   fun hTG hConjT =>
     ⟨hConjT, fun m hTm => ⟨hNec.2 m hTm, hTG m hTm⟩⟩⟩

/-- 结构：符号或文本载体勘误经语义投影与目标命题真值四象限独立隔离模型（零算术载体）。 -/
structure CarrierErratumSpec (M : Type u) (Sem : Type v) where
  semProj : M → Sem
  hasErratum : M → Prop
  semTruth : Sem → Prop
  targetHolds : M → Prop
  target_factors_sem : ∀ (m : M), targetHolds m ↔ semTruth (semProj m)
  mErrTrue : M
  mCleanTrue : M
  mErrFalse : M
  mCleanFalse : M
  same_sem_true : semProj mErrTrue = semProj mCleanTrue
  same_sem_false : semProj mErrFalse = semProj mCleanFalse
  sem_pos : semTruth (semProj mCleanTrue)
  sem_neg : ¬ semTruth (semProj mCleanFalse)
  quad_erratum :
    hasErratum mErrTrue ∧ ¬ hasErratum mCleanTrue ∧
    hasErratum mErrFalse ∧ ¬ hasErratum mCleanFalse

/-- 非空见证：CarrierErratumSpec 结构在纯二点类型笛卡尔积四象限模型上存在非恒真可满足实例。 -/
theorem carrierErratumSpec_nonempty :
    Nonempty (CarrierErratumSpec (LogicTwoPoint.{0} × LogicTwoPoint.{0}) LogicTwoPoint.{0}) :=
  ⟨{
    semProj := fun p => p.2
    hasErratum := fun p => p.1 = LogicTwoPoint.left
    semTruth := fun s => s = LogicTwoPoint.left
    targetHolds := fun p => p.2 = LogicTwoPoint.left
    target_factors_sem := fun _ => ⟨fun h => h, fun h => h⟩
    mErrTrue := (LogicTwoPoint.left, LogicTwoPoint.left)
    mCleanTrue := (LogicTwoPoint.right, LogicTwoPoint.left)
    mErrFalse := (LogicTwoPoint.left, LogicTwoPoint.right)
    mCleanFalse := (LogicTwoPoint.right, LogicTwoPoint.right)
    same_sem_true := rfl
    same_sem_false := rfl
    sem_pos := rfl
    sem_neg := fun hEq => logicTwoPoint_left_ne_right.{0} (Eq.symm hEq)
    quad_erratum :=
      ⟨rfl,
       ⟨fun h => logicTwoPoint_left_ne_right.{0} (Eq.symm h),
        ⟨rfl, fun h => logicTwoPoint_left_ne_right.{0} (Eq.symm h)⟩⟩⟩
  }⟩

/-- 定理：目标真值严格经底层语义投影分解时，载体勘误对目标真值同时满足商映射分解、语义待定与完整七分角色独立性。 -/
theorem carrier_erratum_not_refutes_target
    (M : Type u) (Sem : Type v) (E : CarrierErratumSpec M Sem) :
    FactorsThrough M Sem E.semProj E.targetHolds ∧
    SemanticallyUndetermined M E.hasErratum E.targetHolds ∧
    RoleIndependent M E.hasErratum E.targetHolds :=
  let hFac : FactorsThrough M Sem E.semProj E.targetHolds :=
    ⟨E.semTruth, E.target_factors_sem⟩
  let hTrueClean : E.targetHolds E.mCleanTrue :=
    (E.target_factors_sem E.mCleanTrue).mpr E.sem_pos
  let hTrueErr : E.targetHolds E.mErrTrue :=
    (E.target_factors_sem E.mErrTrue).mpr
      (Eq.mp (congrArg E.semTruth (Eq.symm E.same_sem_true)) E.sem_pos)
  let hFalseClean : ¬ E.targetHolds E.mCleanFalse :=
    fun hT => E.sem_neg ((E.target_factors_sem E.mCleanFalse).mp hT)
  let hFalseErr : ¬ E.targetHolds E.mErrFalse :=
    fun hT =>
      E.sem_neg
        (Eq.mp (congrArg E.semTruth E.same_sem_false)
          ((E.target_factors_sem E.mErrFalse).mp hT))
  let hNotEnt : ¬ Entails M E.hasErratum E.targetHolds :=
    fun hPos => hFalseErr (hPos E.mErrFalse E.quad_erratum.2.2.1)
  let hNotVeto : ¬ Entails M E.hasErratum (fun m => ¬ E.targetHolds m) :=
    fun hNeg => hNeg E.mErrTrue E.quad_erratum.1 hTrueErr
  let hNotNec : ¬ Entails M E.targetHolds E.hasErratum :=
    fun hTE => E.quad_erratum.2.1 (hTE E.mCleanTrue hTrueClean)
  let hNotNegEst : ¬ Entails M (fun m => ¬ E.hasErratum m) E.targetHolds :=
    fun hNE => hFalseClean (hNE E.mCleanFalse E.quad_erratum.2.2.2)
  ⟨hFac, ⟨⟨hNotEnt, hNotVeto⟩, ⟨hNotEnt, ⟨hNotNec, ⟨hNotVeto, hNotNegEst⟩⟩⟩⟩⟩

/-- 纯逻辑结构：多跳传播逐级剥离两层前提限定条件模型（零算术载体）。 -/
structure MultiHopPremiseStrippingSpec (M : Type u) where
  cond1 : M → Prop
  cond2 : M → Prop
  claim : M → Prop
  primary_sound : Entails M (WithProp M cond1 cond2) claim
  mValid : M
  mHop1Fail : M
  mHop2Fail : M
  valid_both : cond1 mValid ∧ cond2 mValid
  hop1_strips_cond2 : cond1 mHop1Fail ∧ ¬ claim mHop1Fail
  hop2_strips_cond1 : ¬ cond1 mHop2Fail ∧ ¬ claim mHop2Fail

/-- 非空见证：MultiHopPremiseStrippingSpec 在纯逻辑直积两点载体上存在三点相异可满足实例（零算术载体）。 -/
theorem multiHopPremiseStrippingSpec_nonempty :
    Nonempty (MultiHopPremiseStrippingSpec (LogicTwoPoint.{0} × LogicTwoPoint.{0})) :=
  ⟨{
    cond1 := fun p => p.1 = LogicTwoPoint.left
    cond2 := fun p => p.2 = LogicTwoPoint.left
    claim := fun p => p.1 = LogicTwoPoint.left ∧ p.2 = LogicTwoPoint.left
    primary_sound := fun _ h => h
    mValid := (LogicTwoPoint.left, LogicTwoPoint.left)
    mHop1Fail := (LogicTwoPoint.left, LogicTwoPoint.right)
    mHop2Fail := (LogicTwoPoint.right, LogicTwoPoint.right)
    valid_both := ⟨rfl, rfl⟩
    hop1_strips_cond2 := ⟨rfl, fun h => logicTwoPoint_left_ne_right.{0} (Eq.symm h.2)⟩
    hop2_strips_cond1 :=
      ⟨fun h => logicTwoPoint_left_ne_right.{0} (Eq.symm h),
       fun h => logicTwoPoint_left_ne_right.{0} (Eq.symm h.1)⟩
  }⟩

/-- 纯逻辑定理：一手命题在双前提合取下有效，但第一跳剥离第二前提即破坏单向蕴涵且令结论陷入语义待定（失真样本必违背被剥离的第二前提），第二跳继续剥离第一前提后全论域无条件断言与补域断言均被反驳。 -/
theorem multi_hop_premise_stripping_breaks_entailment
    (M : Type u) (S : MultiHopPremiseStrippingSpec M) :
    S.claim S.mValid ∧
    ¬ S.cond2 S.mHop1Fail ∧
    SemanticallyUndetermined M S.cond1 S.claim ∧
    ¬ Entails M (fun m => ¬ S.cond1 m) S.claim ∧
    ¬ (∀ (m : M), S.claim m) :=
  let hValidClaim : S.claim S.mValid := S.primary_sound S.mValid S.valid_both
  let hNotCond2 : ¬ S.cond2 S.mHop1Fail :=
    fun hC2 => S.hop1_strips_cond2.2 (S.primary_sound S.mHop1Fail ⟨S.hop1_strips_cond2.1, hC2⟩)
  let hUndetHop1 : SemanticallyUndetermined M S.cond1 S.claim :=
    ⟨fun hEnt => S.hop1_strips_cond2.2 (hEnt S.mHop1Fail S.hop1_strips_cond2.1),
     fun hNeg => hNeg S.mValid S.valid_both.1 hValidClaim⟩
  let hFailComp : ¬ Entails M (fun m => ¬ S.cond1 m) S.claim :=
    fun hEnt => S.hop2_strips_cond1.2 (hEnt S.mHop2Fail S.hop2_strips_cond1.1)
  let hNotAll : ¬ (∀ (m : M), S.claim m) :=
    fun hAll => S.hop2_strips_cond1.2 (hAll S.mHop2Fail)
  ⟨hValidClaim, ⟨hNotCond2, ⟨hUndetHop1, ⟨hFailComp, hNotAll⟩⟩⟩⟩

-- =====================================================================
-- 纯数学、有限计算与连续演化基础：代数算子、泛函赋距空间、微分几何区域与度规张量、参数流形与广义非线性规划
-- =====================================================================

-- 内部整数算术辅助定理（严格置于纯逻辑根扇区之后，仅用于有限可满足性见证与离散算术反例）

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

private theorem int_add_pos_lt_aux (a : Int) (m : Int) (h : 0 < m) :
    a < a + m := by
  omega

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

private theorem int_nonneg_sq (x : Int) : (0 : Int) ≤ x * x :=
  match Int.le_total 0 x with
  | Or.inl hPos => Int.mul_nonneg hPos hPos
  | Or.inr hNeg =>
    let hNegPos : (0 : Int) ≤ -x := Int.neg_nonneg_of_nonpos hNeg
    Eq.mp (congrArg (fun t => (0 : Int) ≤ t) (Int.neg_mul_neg x x))
      (Int.mul_nonneg hNegPos hNegPos)

/-- 多态载体：带零元、反对称偏序、单调加法与正增量严格保序的有序值域。 -/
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
  add_pos_lt : ∀ (a : V) (m : V), lt zero m → lt a (add a m)

/-- 具体载体实例：整数有序值域（仅用于非空可满足性见证与有限算术反例）。 -/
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
  add_pos_lt := int_add_pos_lt_aux
}

/-- 非空见证：OrderedValueDomain 结构存在整数有序值域实例。 -/
theorem orderedValueDomain_nonempty : Nonempty (OrderedValueDomain Int) :=
  ⟨intOrderedValueDomain⟩

/-- 多态载体：可交换可消去加法群。 -/
structure AdditiveCancelGroup (G : Type u) where
  zero : G
  add : G → G → G
  neg : G → G
  add_assoc : ∀ (a : G) (b : G) (c : G), add (add a b) c = add a (add b c)
  add_comm : ∀ (a : G) (b : G), add a b = add b a
  add_zero : ∀ (a : G), add a zero = a
  zero_add : ∀ (a : G), add zero a = a
  add_neg : ∀ (a : G), add a (neg a) = zero

/-- 具体载体实例：整数可消去加法群（仅用于非空可满足性见证）。 -/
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

/-- 非空见证：AdditiveCancelGroup 结构存在整数可消去加法群实例。 -/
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

private theorem group_neg_neg (G : Type u) (A : AdditiveCancelGroup G) (x : G) :
    A.neg (A.neg x) = x :=
  Eq.symm (group_neg_unique G A (A.neg x) x (group_neg_add_self G A x))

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

/-- 纯代数恒等式：任意可交换可消去加法群中反对称对偶项在相邻求和时精确抵消。 -/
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

/-- 纯代数计算：有限成对接触交换列表的总净贡献。 -/
def sumContactPairs
    (Idx : Type v) (G : Type u) (A : AdditiveCancelGroup G)
    (flux : Idx → Idx → G) : List (Idx × Idx) → G
  | [] => A.zero
  | p :: rest =>
    A.add (A.add (flux p.1 p.2) (flux p.2 p.1)) (sumContactPairs Idx G A flux rest)

/-- 纯代数定理：任意有限列表上的成对反对称接触交换总和恒为零元。 -/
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

/-- 多态载体：带单位元与无零因子律的交换整环（纯代数结构，承接乘法与无零因子性质）。 -/
structure IntegralDomain (R : Type u) where
  zero : R
  one : R
  add : R → R → R
  neg : R → R
  mul : R → R → R
  add_assoc : ∀ (a : R) (b : R) (c : R), add (add a b) c = add a (add b c)
  add_comm : ∀ (a : R) (b : R), add a b = add b a
  add_zero : ∀ (a : R), add a zero = a
  zero_add : ∀ (a : R), add zero a = a
  add_neg : ∀ (a : R), add a (neg a) = zero
  mul_assoc : ∀ (a : R) (b : R) (c : R), mul (mul a b) c = mul a (mul b c)
  mul_comm : ∀ (a : R) (b : R), mul a b = mul b a
  mul_one : ∀ (a : R), mul a one = a
  left_distrib : ∀ (a : R) (b : R) (c : R), mul a (add b c) = add (mul a b) (mul a c)
  mul_zero_left : ∀ (a : R), mul zero a = zero
  no_zero_divisors : ∀ (a : R) (b : R), mul a b = zero → a = zero ∨ b = zero
  one_ne_zero : one ≠ zero

/-- 具体载体实例：整数交换整环（仅用于非空可满足性见证）。 -/
abbrev intIntegralDomain : IntegralDomain Int := {
  zero := 0
  one := 1
  add := fun a b => a + b
  neg := fun a => -a
  mul := fun a b => a * b
  add_assoc := Int.add_assoc
  add_comm := Int.add_comm
  add_zero := Int.add_zero
  zero_add := Int.zero_add
  add_neg := Int.add_right_neg
  mul_assoc := Int.mul_assoc
  mul_comm := Int.mul_comm
  mul_one := Int.mul_one
  left_distrib := Int.mul_add
  mul_zero_left := int_mul_zero_left_aux
  no_zero_divisors := int_no_zero_divisors_aux
  one_ne_zero := by decide
}

/-- 非空见证：IntegralDomain 结构存在整数交换整环实例。 -/
theorem integralDomain_nonempty : Nonempty (IntegralDomain Int) :=
  ⟨intIntegralDomain⟩

/-- 纯代数定理：交换整环中两非零元之积非零，且与乘法单位元右乘保持自身并维持非零。 -/
theorem integral_domain_mul_nonzero
    (R : Type u) (D : IntegralDomain R) (a : R) (b : R)
    (ha : a ≠ D.zero) (hb : b ≠ D.zero) :
    D.mul a b ≠ D.zero ∧
    D.mul (D.mul a b) D.one = D.mul a b ∧
    D.mul (D.mul a b) D.one ≠ D.zero :=
  let hAB : D.mul a b ≠ D.zero :=
    fun hProd =>
      match D.no_zero_divisors a b hProd with
      | Or.inl hA0 => ha hA0
      | Or.inr hB0 => hb hB0
  let hUnitNe : D.mul (D.mul a b) D.one ≠ D.zero :=
    fun hProd1 =>
      match D.no_zero_divisors (D.mul a b) D.one hProd1 with
      | Or.inl hAB0 => hAB hAB0
      | Or.inr hOne0 => D.one_ne_zero hOne0
  ⟨hAB, ⟨D.mul_one (D.mul a b), hUnitNe⟩⟩

private theorem ring_right_distrib
    (R : Type u) (D : IntegralDomain R) (a : R) (b : R) (c : R) :
    D.mul (D.add a b) c = D.add (D.mul a c) (D.mul b c) :=
  Eq.trans (D.mul_comm (D.add a b) c)
    (Eq.trans (D.left_distrib c a b)
      (Eq.trans (congrArg (fun t => D.add t (D.mul c b)) (D.mul_comm c a))
        (congrArg (fun t => D.add (D.mul a c) t) (D.mul_comm c b))))

/-- 遗忘态射：交换整环规范投影至其底层可消去交换加法群。 -/
def integralDomainToGroup (R : Type u) (D : IntegralDomain R) : AdditiveCancelGroup R := {
  zero := D.zero
  add := D.add
  neg := D.neg
  add_assoc := D.add_assoc
  add_comm := D.add_comm
  add_zero := D.add_zero
  zero_add := D.zero_add
  add_neg := D.add_neg
}

/-- 多态载体：统一交换整环与有序值域零元、加法、严格保序加法及非负与正元乘法闭合的有序整环结构。 -/
structure OrderedIntegralDomain (R : Type u) where
  domain : IntegralDomain R
  ord : OrderedValueDomain R
  zero_eq : ord.zero = domain.zero
  add_eq : ∀ (a : R) (b : R), ord.add a b = domain.add a b
  add_lt_add_right : ∀ (a : R) (b : R) (c : R), ord.lt a b → ord.lt (domain.add a c) (domain.add b c)
  mul_nonneg : ∀ (a : R) (b : R), ord.le ord.zero a → ord.le ord.zero b → ord.le ord.zero (domain.mul a b)
  mul_pos : ∀ (a : R) (b : R), ord.lt ord.zero a → ord.lt ord.zero b → ord.lt ord.zero (domain.mul a b)

/-- 具体载体实例：整数有序整环（仅用于非空可满足性见证）。 -/
abbrev intOrderedIntegralDomain : OrderedIntegralDomain Int := {
  domain := intIntegralDomain
  ord := intOrderedValueDomain
  zero_eq := rfl
  add_eq := fun _ _ => rfl
  add_lt_add_right := fun _ _ c h => Int.add_lt_add_right h c
  mul_nonneg := fun _ _ ha hb => Int.mul_nonneg ha hb
  mul_pos := fun _ _ ha hb => Int.mul_pos ha hb
}

/-- 非空见证：OrderedIntegralDomain 结构存在整数有序整环实例。 -/
theorem orderedIntegralDomain_nonempty : Nonempty (OrderedIntegralDomain Int) :=
  ⟨intOrderedIntegralDomain⟩

/-- 纯代数定理：有序整环中严格大于零元的元素在整环意义下非零。 -/
theorem ordered_integral_domain_pos_ne_zero
    (R : Type u) (OD : OrderedIntegralDomain R) (x : R)
    (hPos : OD.ord.lt OD.ord.zero x) :
    x ≠ OD.domain.zero :=
  fun hZero =>
    OD.ord.lt_not_le OD.ord.zero OD.ord.zero
      (Eq.mp (congrArg (fun t => OD.ord.lt OD.ord.zero t) (Eq.trans hZero (Eq.symm OD.zero_eq))) hPos)
      (OD.ord.le_refl OD.ord.zero)

private theorem ring_mul_zero_right
    (R : Type u) (D : IntegralDomain R) (a : R) :
    D.mul a D.zero = D.zero :=
  Eq.trans (D.mul_comm a D.zero) (D.mul_zero_left a)

private theorem ring_mul_neg_right
    (R : Type u) (D : IntegralDomain R) (c : R) (a : R) :
    D.mul c (D.neg a) = D.neg (D.mul c a) :=
  group_neg_unique R (integralDomainToGroup R D) (D.mul c a) (D.mul c (D.neg a))
    (Eq.trans (Eq.symm (D.left_distrib c a (D.neg a)))
      (Eq.trans (congrArg (fun t => D.mul c t) (D.add_neg a)) (ring_mul_zero_right R D c)))

private theorem oid_add_le_add_right
    (R : Type u) (OD : OrderedIntegralDomain R) (a : R) (b : R) (c : R)
    (h : OD.ord.le a b) :
    OD.ord.le (OD.domain.add a c) (OD.domain.add b c) :=
  Eq.mp
    (congrArg (fun t => OD.ord.le t (OD.domain.add b c)) (OD.add_eq a c))
    (Eq.mp
      (congrArg (fun t => OD.ord.le (OD.ord.add a c) t) (OD.add_eq b c))
      (OD.ord.add_le_add_right a b c h))

private theorem oid_add_le_add_left
    (R : Type u) (OD : OrderedIntegralDomain R) (a : R) (b : R) (c : R)
    (h : OD.ord.le a b) :
    OD.ord.le (OD.domain.add c a) (OD.domain.add c b) :=
  Eq.mp
    (congrArg (fun t => OD.ord.le t (OD.domain.add c b)) (OD.add_eq c a))
    (Eq.mp
      (congrArg (fun t => OD.ord.le (OD.ord.add c a) t) (OD.add_eq c b))
      (OD.ord.add_le_add_left a b c h))

private theorem oid_sub_nonneg_of_le
    (R : Type u) (OD : OrderedIntegralDomain R) (a : R) (b : R)
    (h : OD.ord.le a b) :
    OD.ord.le OD.ord.zero (OD.domain.add b (OD.domain.neg a)) :=
  Eq.mp
    (congrArg (fun t => OD.ord.le t (OD.domain.add b (OD.domain.neg a)))
      (Eq.trans (OD.domain.add_neg a) (Eq.symm OD.zero_eq)))
    (oid_add_le_add_right R OD a b (OD.domain.neg a) h)

private theorem oid_le_of_sub_nonneg
    (R : Type u) (OD : OrderedIntegralDomain R) (a : R) (b : R)
    (h : OD.ord.le OD.ord.zero (OD.domain.add b (OD.domain.neg a))) :
    OD.ord.le a b :=
  let h1 := oid_add_le_add_right R OD OD.ord.zero (OD.domain.add b (OD.domain.neg a)) a h
  let hL : OD.domain.add OD.ord.zero a = a :=
    Eq.trans (congrArg (fun t => OD.domain.add t a) OD.zero_eq) (OD.domain.zero_add a)
  let hR : OD.domain.add (OD.domain.add b (OD.domain.neg a)) a = b :=
    Eq.trans (OD.domain.add_assoc b (OD.domain.neg a) a)
      (Eq.trans (congrArg (fun t => OD.domain.add b t) (group_neg_add_self R (integralDomainToGroup R OD.domain) a))
        (OD.domain.add_zero b))
  Eq.mp (congrArg (fun t => OD.ord.le t b) hL)
    (Eq.mp (congrArg (fun t => OD.ord.le (OD.domain.add OD.ord.zero a) t) hR) h1)

private theorem oid_mul_le_mul_of_nonneg_left
    (R : Type u) (OD : OrderedIntegralDomain R) (c : R) (a : R) (b : R)
    (hc : OD.ord.le OD.ord.zero c) (hab : OD.ord.le a b) :
    OD.ord.le (OD.domain.mul c a) (OD.domain.mul c b) :=
  let hDiff : OD.ord.le OD.ord.zero (OD.domain.add b (OD.domain.neg a)) := oid_sub_nonneg_of_le R OD a b hab
  let hMul : OD.ord.le OD.ord.zero (OD.domain.mul c (OD.domain.add b (OD.domain.neg a))) :=
    OD.mul_nonneg c (OD.domain.add b (OD.domain.neg a)) hc hDiff
  let hExpand : OD.domain.mul c (OD.domain.add b (OD.domain.neg a)) =
      OD.domain.add (OD.domain.mul c b) (OD.domain.neg (OD.domain.mul c a)) :=
    Eq.trans (OD.domain.left_distrib c b (OD.domain.neg a))
      (congrArg (fun t => OD.domain.add (OD.domain.mul c b) t) (ring_mul_neg_right R OD.domain c a))
  oid_le_of_sub_nonneg R OD (OD.domain.mul c a) (OD.domain.mul c b)
    (Eq.mp (congrArg (fun t => OD.ord.le OD.ord.zero t) hExpand) hMul)

private theorem oid_neg_le_neg_of_le
    (R : Type u) (OD : OrderedIntegralDomain R) (a : R) (b : R)
    (h : OD.ord.le a b) :
    OD.ord.le (OD.domain.neg b) (OD.domain.neg a) :=
  let h1 := oid_add_le_add_right R OD a b (OD.domain.neg a) h
  let h2 := oid_add_le_add_left R OD (OD.domain.add a (OD.domain.neg a)) (OD.domain.add b (OD.domain.neg a)) (OD.domain.neg b) h1
  let hL : OD.domain.add (OD.domain.neg b) (OD.domain.add a (OD.domain.neg a)) = OD.domain.neg b :=
    Eq.trans (congrArg (fun t => OD.domain.add (OD.domain.neg b) t) (OD.domain.add_neg a))
      (OD.domain.add_zero (OD.domain.neg b))
  let hR : OD.domain.add (OD.domain.neg b) (OD.domain.add b (OD.domain.neg a)) = OD.domain.neg a :=
    Eq.trans (Eq.symm (OD.domain.add_assoc (OD.domain.neg b) b (OD.domain.neg a)))
      (Eq.trans (congrArg (fun t => OD.domain.add t (OD.domain.neg a)) (group_neg_add_self R (integralDomainToGroup R OD.domain) b))
        (OD.domain.zero_add (OD.domain.neg a)))
  Eq.mp (congrArg (fun t => OD.ord.le t (OD.domain.neg a)) hL)
    (Eq.mp (congrArg (fun t => OD.ord.le (OD.domain.add (OD.domain.neg b) (OD.domain.add a (OD.domain.neg a))) t) hR) h2)

/-- 纯代数定理：交换整环上任意加性基准常数平移严格保持两点差值不变；只要两状态不等且平移常数非零，由无零因子律交叉相乘比值严格破缺。 -/
theorem additive_gauge_shift_preserves_diff_breaks_ratio
    (R : Type u) (D : IntegralDomain R) (u1 : R) (u2 : R) (c : R)
    (hDiff : D.add u2 (D.neg u1) ≠ D.zero) (hc : c ≠ D.zero) :
    D.add (D.add u2 c) (D.neg (D.add u1 c)) = D.add u2 (D.neg u1) ∧
    D.mul (D.add u2 c) u1 ≠ D.mul u2 (D.add u1 c) :=
  let A := integralDomainToGroup R D
  let hDiffEq : D.add (D.add u2 c) (D.neg (D.add u1 c)) = D.add u2 (D.neg u1) :=
    Eq.trans
      (congrArg (fun t => D.add (D.add u2 c) t) (group_neg_add_distrib R A u1 c))
      (antisymmetric_pair_sum_cancels R A u2 (D.neg u1) c)
  let hRatioNe : D.mul (D.add u2 c) u1 ≠ D.mul u2 (D.add u1 c) :=
    fun hEq =>
      let hL : D.mul (D.add u2 c) u1 = D.add (D.mul u2 u1) (D.mul c u1) :=
        ring_right_distrib R D u2 c u1
      let hR : D.mul u2 (D.add u1 c) = D.add (D.mul u2 u1) (D.mul c u2) :=
        Eq.trans (D.left_distrib u2 u1 c) (congrArg (fun t => D.add (D.mul u2 u1) t) (D.mul_comm u2 c))
      let hSumEq : D.add (D.mul u2 u1) (D.mul c u1) = D.add (D.mul u2 u1) (D.mul c u2) :=
        Eq.trans (Eq.symm hL) (Eq.trans hEq hR)
      let hTermEq : D.mul c u1 = D.mul c u2 :=
        Eq.trans
          (Eq.symm (D.zero_add (D.mul c u1)))
          (Eq.trans
            (congrArg (fun t => D.add t (D.mul c u1)) (Eq.symm (group_neg_add_self R A (D.mul u2 u1))))
            (Eq.trans
              (D.add_assoc (D.neg (D.mul u2 u1)) (D.mul u2 u1) (D.mul c u1))
              (Eq.trans
                (congrArg (fun t => D.add (D.neg (D.mul u2 u1)) t) hSumEq)
                (Eq.trans
                  (Eq.symm (D.add_assoc (D.neg (D.mul u2 u1)) (D.mul u2 u1) (D.mul c u2)))
                  (Eq.trans
                    (congrArg (fun t => D.add t (D.mul c u2)) (group_neg_add_self R A (D.mul u2 u1)))
                    (D.zero_add (D.mul c u2)))))))
      let hProdZero : D.mul c (D.add u2 (D.neg u1)) = D.zero :=
        Eq.trans (D.left_distrib c u2 (D.neg u1))
          (Eq.trans
            (congrArg (fun t => D.add (D.mul c u2) t) (ring_mul_neg_right R D c u1))
            (Eq.trans (congrArg (fun t => D.add (D.mul c u2) (D.neg t)) hTermEq) (D.add_neg (D.mul c u2))))
      (integral_domain_mul_nonzero R D c (D.add u2 (D.neg u1)) hc hDiff).1 hProdZero
  ⟨hDiffEq, hRatioNe⟩

/-- 纯代数定理：有序整环上异尺度独立正缩放保持无量纲归一化加权偏序严格不变；只要两候选互不支配（第一分量 A 严格优于 B 且第二分量 B 严格优于 A），即构造性存在两组严格正单位缩放因子，在保持归一化加权偏序不变的同时使未归一化直接加和发生严格最优点序反转。 -/
theorem normalized_weighted_order_invariance_and_unnormalized_reversal
    (R : Type u) (OD : OrderedIntegralDomain R)
    (w1 : R) (w2 : R) (r1 : R) (r2 : R)
    (e1A : R) (e2A : R) (e1B : R) (e2B : R)
    (hNormLe : OD.ord.le
      (OD.domain.add (OD.domain.mul (OD.domain.mul w1 e1A) r2) (OD.domain.mul (OD.domain.mul w2 e2A) r1))
      (OD.domain.add (OD.domain.mul (OD.domain.mul w1 e1B) r2) (OD.domain.mul (OD.domain.mul w2 e2B) r1)))
    (hDom1 : OD.ord.lt e1A e1B)
    (hDom2 : OD.ord.lt e2B e2A) :
    ∃ (s1 : R) (s2 : R) (t1 : R) (t2 : R),
      OD.ord.lt OD.ord.zero s1 ∧ OD.ord.lt OD.ord.zero s2 ∧
      OD.ord.lt OD.ord.zero t1 ∧ OD.ord.lt OD.ord.zero t2 ∧
      OD.ord.le
        (OD.domain.add
          (OD.domain.mul (OD.domain.mul w1 (OD.domain.mul s1 e1A)) (OD.domain.mul s2 r2))
          (OD.domain.mul (OD.domain.mul w2 (OD.domain.mul s2 e2A)) (OD.domain.mul s1 r1)))
        (OD.domain.add
          (OD.domain.mul (OD.domain.mul w1 (OD.domain.mul s1 e1B)) (OD.domain.mul s2 r2))
          (OD.domain.mul (OD.domain.mul w2 (OD.domain.mul s2 e2B)) (OD.domain.mul s1 r1))) ∧
      OD.ord.le
        (OD.domain.add
          (OD.domain.mul (OD.domain.mul w1 (OD.domain.mul t1 e1A)) (OD.domain.mul t2 r2))
          (OD.domain.mul (OD.domain.mul w2 (OD.domain.mul t2 e2A)) (OD.domain.mul t1 r1)))
        (OD.domain.add
          (OD.domain.mul (OD.domain.mul w1 (OD.domain.mul t1 e1B)) (OD.domain.mul t2 r2))
          (OD.domain.mul (OD.domain.mul w2 (OD.domain.mul t2 e2B)) (OD.domain.mul t1 r1))) ∧
      OD.ord.lt
        (OD.domain.add (OD.domain.mul s1 e1A) (OD.domain.mul s2 e2A))
        (OD.domain.add (OD.domain.mul s1 e1B) (OD.domain.mul s2 e2B)) ∧
      OD.ord.lt
        (OD.domain.add (OD.domain.mul t1 e1B) (OD.domain.mul t2 e2B))
        (OD.domain.add (OD.domain.mul t1 e1A) (OD.domain.mul t2 e2A)) := by
  let D := OD.domain
  let A := integralDomainToGroup R D
  have hSubPos : ∀ (a : R) (b : R), OD.ord.lt a b → OD.ord.lt OD.ord.zero (D.add b (D.neg a)) := fun a b hab => by
    have hStep := OD.add_lt_add_right a b (D.neg a) hab
    have hL : D.add a (D.neg a) = OD.ord.zero := Eq.trans (D.add_neg a) (Eq.symm OD.zero_eq)
    rw [hL] at hStep
    exact hStep
  have hSelfLtDouble : ∀ (x : R), OD.ord.lt OD.ord.zero x → OD.ord.lt x (D.add x x) := fun x hx => by
    have hStep := OD.add_lt_add_right OD.ord.zero x x hx
    have hL : D.add OD.ord.zero x = x := Eq.trans (congrArg (fun t => D.add t x) OD.zero_eq) (D.zero_add x)
    rw [hL] at hStep
    exact hStep
  have hDoublePos : ∀ (x : R), OD.ord.lt OD.ord.zero x → OD.ord.lt OD.ord.zero (D.add x x) := fun x hx =>
    OD.ord.lt_of_lt_of_le OD.ord.zero x (D.add x x) hx (OD.ord.le_of_lt x (D.add x x) (hSelfLtDouble x hx))
  let d1 : R := D.add e1B (D.neg e1A)
  let d2 : R := D.add e2A (D.neg e2B)
  have hD1Pos : OD.ord.lt OD.ord.zero d1 := hSubPos e1A e1B hDom1
  have hD2Pos : OD.ord.lt OD.ord.zero d2 := hSubPos e2B e2A hDom2
  let s1 : R := D.add d2 d2
  let s2 : R := d1
  let t1 : R := d2
  let t2 : R := D.add d1 d1
  have hs1 : OD.ord.lt OD.ord.zero s1 := hDoublePos d2 hD2Pos
  have hs2 : OD.ord.lt OD.ord.zero s2 := hD1Pos
  have ht1 : OD.ord.lt OD.ord.zero t1 := hD2Pos
  have ht2 : OD.ord.lt OD.ord.zero t2 := hDoublePos d1 hD1Pos
  have hFactor : ∀ (x : R) (y : R) (z : R) (p : R) (q : R),
      D.mul (D.mul p q) (D.mul (D.mul x y) z) = D.mul (D.mul x (D.mul p y)) (D.mul q z) := fun x y z p q => by
    calc
      D.mul (D.mul p q) (D.mul (D.mul x y) z)
          = D.mul p (D.mul q (D.mul (D.mul x y) z)) := D.mul_assoc p q _
      _ = D.mul p (D.mul (D.mul (D.mul x y) z) q) := congrArg (fun u => D.mul p u) (D.mul_comm q _)
      _ = D.mul p (D.mul (D.mul x y) (D.mul z q)) := congrArg (fun u => D.mul p u) (D.mul_assoc (D.mul x y) z q)
      _ = D.mul p (D.mul (D.mul x y) (D.mul q z)) := congrArg (fun u => D.mul p (D.mul (D.mul x y) u)) (D.mul_comm z q)
      _ = D.mul (D.mul p (D.mul x y)) (D.mul q z) := Eq.symm (D.mul_assoc p (D.mul x y) (D.mul q z))
      _ = D.mul (D.mul (D.mul p x) y) (D.mul q z) := congrArg (fun u => D.mul u (D.mul q z)) (Eq.symm (D.mul_assoc p x y))
      _ = D.mul (D.mul (D.mul x p) y) (D.mul q z) := congrArg (fun u => D.mul (D.mul u y) (D.mul q z)) (D.mul_comm p x)
      _ = D.mul (D.mul x (D.mul p y)) (D.mul q z) := congrArg (fun u => D.mul u (D.mul q z)) (D.mul_assoc x p y)
  have hNormScale : ∀ (p1 : R) (p2 : R),
      OD.ord.lt OD.ord.zero p1 → OD.ord.lt OD.ord.zero p2 →
      OD.ord.le
        (D.add (D.mul (D.mul w1 (D.mul p1 e1A)) (D.mul p2 r2)) (D.mul (D.mul w2 (D.mul p2 e2A)) (D.mul p1 r1)))
        (D.add (D.mul (D.mul w1 (D.mul p1 e1B)) (D.mul p2 r2)) (D.mul (D.mul w2 (D.mul p2 e2B)) (D.mul p1 r1))) :=
    fun p1 p2 hp1 hp2 => by
      have hP12Ge0 : OD.ord.le OD.ord.zero (D.mul p1 p2) :=
        OD.ord.le_of_lt OD.ord.zero (D.mul p1 p2) (OD.mul_pos p1 p2 hp1 hp2)
      have hScaled := oid_mul_le_mul_of_nonneg_left R OD (D.mul p1 p2) _ _ hP12Ge0 hNormLe
      have hRewrite : ∀ (u1 : R) (u2 : R),
          D.mul (D.mul p1 p2) (D.add (D.mul (D.mul w1 u1) r2) (D.mul (D.mul w2 u2) r1)) =
          D.add (D.mul (D.mul w1 (D.mul p1 u1)) (D.mul p2 r2)) (D.mul (D.mul w2 (D.mul p2 u2)) (D.mul p1 r1)) := fun u1 u2 => by
        calc
          D.mul (D.mul p1 p2) (D.add (D.mul (D.mul w1 u1) r2) (D.mul (D.mul w2 u2) r1))
              = D.add (D.mul (D.mul p1 p2) (D.mul (D.mul w1 u1) r2)) (D.mul (D.mul p1 p2) (D.mul (D.mul w2 u2) r1)) :=
                D.left_distrib (D.mul p1 p2) _ _
          _ = D.add (D.mul (D.mul w1 (D.mul p1 u1)) (D.mul p2 r2)) (D.mul (D.mul p2 p1) (D.mul (D.mul w2 u2) r1)) := by
                rw [hFactor w1 u1 r2 p1 p2, D.mul_comm p1 p2]
          _ = D.add (D.mul (D.mul w1 (D.mul p1 u1)) (D.mul p2 r2)) (D.mul (D.mul w2 (D.mul p2 u2)) (D.mul p1 r1)) := by
                rw [hFactor w2 u2 r1 p2 p1]
      rw [← hRewrite e1A e2A, ← hRewrite e1B e2B]
      exact hScaled
  have hShiftSum : ∀ (c1 : R) (c2 : R) (a1 : R) (a2 : R) (b1 : R) (b2 : R),
      D.add (D.mul c2 (D.add a2 (D.neg b2))) (D.add (D.mul c1 a1) (D.mul c2 b2)) =
      D.add (D.mul c1 a1) (D.mul c2 a2) := fun c1 c2 a1 a2 b1 b2 => by
    have hDist : D.mul c2 (D.add a2 (D.neg b2)) = D.add (D.mul c2 a2) (D.neg (D.mul c2 b2)) :=
      Eq.trans (D.left_distrib c2 a2 (D.neg b2))
        (congrArg (fun u => D.add (D.mul c2 a2) u) (ring_mul_neg_right R D c2 b2))
    rw [hDist]
    calc
      D.add (D.add (D.mul c2 a2) (D.neg (D.mul c2 b2))) (D.add (D.mul c1 a1) (D.mul c2 b2))
          = D.add (D.add (D.mul c1 a1) (D.mul c2 b2)) (D.add (D.mul c2 a2) (D.neg (D.mul c2 b2))) := D.add_comm _ _
      _ = D.add (D.mul c1 a1) (D.mul c2 a2) := antisymmetric_pair_sum_cancels R A (D.mul c1 a1) (D.mul c2 a2) (D.mul c2 b2)
  have hShiftSum2 : ∀ (c1 : R) (c2 : R) (a1 : R) (a2 : R) (b1 : R) (b2 : R),
      D.add (D.mul c1 (D.add b1 (D.neg a1))) (D.add (D.mul c1 a1) (D.mul c2 b2)) =
      D.add (D.mul c1 b1) (D.mul c2 b2) := fun c1 c2 a1 a2 b1 b2 => by
    have hDist : D.mul c1 (D.add b1 (D.neg a1)) = D.add (D.mul c1 b1) (D.neg (D.mul c1 a1)) :=
      Eq.trans (D.left_distrib c1 b1 (D.neg a1))
        (congrArg (fun u => D.add (D.mul c1 b1) u) (ring_mul_neg_right R D c1 a1))
    rw [hDist]
    calc
      D.add (D.add (D.mul c1 b1) (D.neg (D.mul c1 a1))) (D.add (D.mul c1 a1) (D.mul c2 b2))
          = D.add (D.add (D.mul c2 b2) (D.mul c1 a1)) (D.add (D.mul c1 b1) (D.neg (D.mul c1 a1))) := by
            rw [D.add_comm (D.add (D.mul c1 b1) (D.neg (D.mul c1 a1))) _, D.add_comm (D.mul c1 a1) (D.mul c2 b2)]
      _ = D.add (D.mul c2 b2) (D.mul c1 b1) := antisymmetric_pair_sum_cancels R A (D.mul c2 b2) (D.mul c1 b1) (D.mul c1 a1)
      _ = D.add (D.mul c1 b1) (D.mul c2 b2) := D.add_comm _ _
  have hProdPos : OD.ord.lt OD.ord.zero (D.mul d1 d2) := OD.mul_pos d1 d2 hD1Pos hD2Pos
  have hProdLtDouble : OD.ord.lt (D.mul d1 d2) (D.add (D.mul d1 d2) (D.mul d1 d2)) :=
    hSelfLtDouble (D.mul d1 d2) hProdPos
  have hRev1 : OD.ord.lt (D.mul s2 d2) (D.mul s1 d1) := by
    have hEqR : D.mul s1 d1 = D.add (D.mul d1 d2) (D.mul d1 d2) := by
      calc
        D.mul (D.add d2 d2) d1 = D.add (D.mul d2 d1) (D.mul d2 d1) := ring_right_distrib R D d2 d2 d1
        _ = D.add (D.mul d1 d2) (D.mul d1 d2) := by rw [D.mul_comm d2 d1]
    rw [hEqR]
    exact hProdLtDouble
  have hRev2 : OD.ord.lt (D.mul t1 d1) (D.mul t2 d2) := by
    have hEqL : D.mul t1 d1 = D.mul d1 d2 := D.mul_comm d2 d1
    have hEqR : D.mul t2 d2 = D.add (D.mul d1 d2) (D.mul d1 d2) := ring_right_distrib R D d1 d1 d2
    rw [hEqL, hEqR]
    exact hProdLtDouble
  have hPart2 : OD.ord.lt (D.add (D.mul s1 e1A) (D.mul s2 e2A)) (D.add (D.mul s1 e1B) (D.mul s2 e2B)) := by
    have hStep := OD.add_lt_add_right _ _ (D.add (D.mul s1 e1A) (D.mul s2 e2B)) hRev1
    rw [hShiftSum s1 s2 e1A e2A e1B e2B, hShiftSum2 s1 s2 e1A e2A e1B e2B] at hStep
    exact hStep
  have hPart3 : OD.ord.lt (D.add (D.mul t1 e1B) (D.mul t2 e2B)) (D.add (D.mul t1 e1A) (D.mul t2 e2A)) := by
    have hStep := OD.add_lt_add_right _ _ (D.add (D.mul t1 e1A) (D.mul t2 e2B)) hRev2
    rw [hShiftSum2 t1 t2 e1A e2A e1B e2B, hShiftSum t1 t2 e1A e2A e1B e2B] at hStep
    exact hStep
  exact ⟨s1, s2, t1, t2, hs1, hs2, ht1, ht2, hNormScale s1 s2 hs1 hs2, hNormScale t1 t2 ht1 ht2, hPart2, hPart3⟩

/-- 纯代数定理：有序整环上向两增量叠加非负大基准常数后，绝对增量差恒定不变，而无除法交叉相乘总量相对误差在基数支配阈值条件满足时降至给定正阈值以下。 -/
theorem large_pedestal_dilutes_relative_error_preserves_increment_gap
    (R : Type u) (OD : OrderedIntegralDomain R)
    (pedestal : R) (d1 : R) (d2 : R) (tau : R) (scaleM : R)
    (hD2Nonneg : OD.ord.le OD.ord.zero d2)
    (hTauPos : OD.ord.lt OD.ord.zero tau)
    (hPedestalDom : OD.ord.le
      (OD.domain.mul (OD.domain.add d1 (OD.domain.neg d2)) scaleM)
      (OD.domain.mul pedestal tau)) :
    OD.domain.add (OD.domain.add pedestal d1) (OD.domain.neg (OD.domain.add pedestal d2)) =
      OD.domain.add d1 (OD.domain.neg d2) ∧
    OD.ord.le
      (OD.domain.mul
        (OD.domain.add (OD.domain.add pedestal d1) (OD.domain.neg (OD.domain.add pedestal d2)))
        scaleM)
      (OD.domain.mul (OD.domain.add pedestal d2) tau) :=
  let D := OD.domain
  let A := integralDomainToGroup R D
  let hInv : D.add (D.add pedestal d1) (D.neg (D.add pedestal d2)) = D.add d1 (D.neg d2) :=
    Eq.trans
      (congrArg (fun t => D.add t (D.neg (D.add pedestal d2))) (D.add_comm pedestal d1))
      (Eq.trans
        (congrArg (fun t => D.add (D.add d1 pedestal) t)
          (Eq.trans (congrArg D.neg (D.add_comm pedestal d2)) (group_neg_add_distrib R A d2 pedestal)))
        (antisymmetric_pair_sum_cancels R A d1 (D.neg d2) pedestal))
  let hTauGe0 : OD.ord.le OD.ord.zero tau := OD.ord.le_of_lt OD.ord.zero tau hTauPos
  let hD2TauGe0 : OD.ord.le OD.ord.zero (D.mul d2 tau) := OD.mul_nonneg d2 tau hD2Nonneg hTauGe0
  let hPedLeTot : OD.ord.le (D.mul pedestal tau) (D.mul (D.add pedestal d2) tau) :=
    Eq.mp
      (congrArg (fun t => OD.ord.le t (D.mul (D.add pedestal d2) tau)) (D.add_zero (D.mul pedestal tau)))
      (Eq.mp
        (congrArg (fun t => OD.ord.le (D.add (D.mul pedestal tau) D.zero) t) (Eq.symm (ring_right_distrib R D pedestal d2 tau)))
        (Eq.mp
          (congrArg (fun t => OD.ord.le (D.add (D.mul pedestal tau) t) (D.add (D.mul pedestal tau) (D.mul d2 tau))) OD.zero_eq)
          (oid_add_le_add_left R OD OD.ord.zero (D.mul d2 tau) (D.mul pedestal tau) hD2TauGe0)))
  let hBound : OD.ord.le (D.mul (D.add d1 (D.neg d2)) scaleM) (D.mul (D.add pedestal d2) tau) :=
    OD.ord.le_trans _ (D.mul pedestal tau) _ hPedestalDom hPedLeTot
  ⟨hInv,
   Eq.mp
     (congrArg (fun t => OD.ord.le (D.mul t scaleM) (D.mul (D.add pedestal d2) tau)) (Eq.symm hInv))
     hBound⟩

/-- 纯代数计算：有序值域上的有限列表求和。 -/
def sumList (V : Type u) (O : OrderedValueDomain V) : List V → V
  | [] => O.zero
  | x :: xs => O.add x (sumList V O xs)

private theorem sumList_all_zero
    (V : Type u) (O : OrderedValueDomain V) :
    ∀ (xs : List V), (∀ (x : V), List.Mem x xs → x = O.zero) → sumList V O xs = O.zero
  | [], _ => rfl
  | x :: xs, hAll =>
    let hx : x = O.zero := hAll x (List.Mem.head xs)
    let hRest : sumList V O xs = O.zero :=
      sumList_all_zero V O xs (fun y hy => hAll y (List.Mem.tail x hy))
    Eq.trans (congrArg (fun t => O.add t (sumList V O xs)) hx)
      (Eq.trans (O.zero_add (sumList V O xs)) hRest)

private theorem mem_list_map_inv
    (α : Type u) (β : Type v) (f : α → β) (y : β) :
    ∀ (xs : List α), List.Mem y (List.map f xs) → ∃ (x : α), List.Mem x xs ∧ f x = y
  | [], hMem => False.elim (nomatch hMem)
  | x :: xs, hMem => by
    cases hMem with
    | head => exact ⟨x, ⟨List.Mem.head xs, rfl⟩⟩
    | tail _ hTail =>
      match mem_list_map_inv α β f y xs hTail with
      | ⟨a, ha, hfa⟩ => exact ⟨a, ⟨List.Mem.tail x ha, hfa⟩⟩

private theorem mem_list_map_intro
    (α : Type u) (β : Type v) (f : α → β) (a : α) :
    ∀ (xs : List α), List.Mem a xs → List.Mem (f a) (List.map f xs)
  | [], hMem => False.elim (nomatch hMem)
  | x :: xs, hMem =>
    match hMem with
    | List.Mem.head _ => List.Mem.head (List.map f xs)
    | List.Mem.tail _ hTail => List.Mem.tail (f x) (mem_list_map_intro α β f a xs hTail)

/-- 定理：非负列表各项总和非负。 -/
theorem sumList_nonneg
    (V : Type u) (O : OrderedValueDomain V) :
    ∀ (xs : List V), (∀ (x : V), List.Mem x xs → O.le O.zero x) → O.le O.zero (sumList V O xs)
  | [], _ => O.le_refl O.zero
  | x :: xs, hAll =>
    let hx : O.le O.zero x := hAll x (List.Mem.head xs)
    let hRest : O.le O.zero (sumList V O xs) :=
      sumList_nonneg V O xs (fun y hy => hAll y (List.Mem.tail x hy))
    O.le_trans O.zero (O.add x O.zero) (O.add x (sumList V O xs))
      (Eq.mp (congrArg (fun t => O.le O.zero t) (Eq.symm (O.add_zero x))) hx)
      (O.add_le_add_left O.zero (sumList V O xs) x hRest)

/-- 定理：有序值域中两非负项之和受上界控制时，各分项均受该上界控制。 -/
theorem nonneg_sum_dominates_parts
    (V : Type u) (O : OrderedValueDomain V) (a : V) (b : V) (bound : V)
    (ha : O.le O.zero a) (hb : O.le O.zero b) (hSum : O.le (O.add a b) bound) :
    O.le a bound ∧ O.le b bound :=
  ⟨O.le_trans a (O.add a b) bound
     (Eq.mp (congrArg (fun t => O.le t (O.add a b)) (O.add_zero a)) (O.add_le_add_left O.zero b a hb))
     hSum,
   O.le_trans b (O.add a b) bound
     (Eq.mp (congrArg (fun t => O.le t (O.add a b)) (O.zero_add b)) (O.add_le_add_right O.zero a b ha))
     hSum⟩

/-- 定理：有限非负列表总和受上界控制时，列表内任意元素均受该上界控制。 -/
theorem nonneg_list_sum_dominates_member
    (V : Type u) (O : OrderedValueDomain V) (bound : V) :
    ∀ (xs : List V),
      (∀ (x : V), List.Mem x xs → O.le O.zero x) →
      O.le (sumList V O xs) bound →
      ∀ (y : V), List.Mem y xs → O.le y bound
  | [], _, _, _, hMem => False.elim (nomatch hMem)
  | x :: xs, hNonneg, hSum, _, List.Mem.head _ =>
    let hx : O.le O.zero x := hNonneg x (List.Mem.head xs)
    let hRestNonneg : ∀ (z : V), List.Mem z xs → O.le O.zero z :=
      fun z hz => hNonneg z (List.Mem.tail x hz)
    let hRestGe0 : O.le O.zero (sumList V O xs) := sumList_nonneg V O xs hRestNonneg
    (nonneg_sum_dominates_parts V O x (sumList V O xs) bound hx hRestGe0 hSum).1
  | x :: xs, hNonneg, hSum, y, List.Mem.tail _ hTail =>
    let hx : O.le O.zero x := hNonneg x (List.Mem.head xs)
    let hRestNonneg : ∀ (z : V), List.Mem z xs → O.le O.zero z :=
      fun z hz => hNonneg z (List.Mem.tail x hz)
    let hRestGe0 : O.le O.zero (sumList V O xs) := sumList_nonneg V O xs hRestNonneg
    let hParts := nonneg_sum_dominates_parts V O x (sumList V O xs) bound hx hRestGe0 hSum
    nonneg_list_sum_dominates_member V O bound xs hRestNonneg hParts.2 y hTail

/-- 纯代数计算：在有序值域上将同一元素重复累加 n 次。 -/
def repeatAdd (V : Type u) (O : OrderedValueDomain V) : Nat → V → V
  | 0, _ => O.zero
  | Nat.succ n, x => O.add x (repeatAdd V O n x)

/-- 定理：有序值域中非负元素重复累加 n 次仍非负。 -/
theorem repeatAdd_nonneg
    (V : Type u) (O : OrderedValueDomain V) (x : V) (hx : O.le O.zero x) :
    ∀ (n : Nat), O.le O.zero (repeatAdd V O n x)
  | 0 => O.le_refl O.zero
  | Nat.succ k =>
    let hRest : O.le O.zero (repeatAdd V O k x) := repeatAdd_nonneg V O x hx k
    O.le_trans O.zero (O.add x O.zero) (O.add x (repeatAdd V O k x))
      (Eq.mp (congrArg (fun t => O.le O.zero t) (Eq.symm (O.add_zero x))) hx)
      (O.add_le_add_left O.zero (repeatAdd V O k x) x hRest)

-- 泛函赋距空间、线性投影、凸域上界、算子分裂、离散稳定收敛与有限机器算术

/-- 多态结构：线性空间与线性子空间。 -/
structure LinearSubspaceSpec (S : Type v) (V : Type u) where
  zero : V
  add : V → V → V
  smul : S → V → V
  inSub : V → Prop
  zero_mem : inSub zero
  add_mem : ∀ (u : V) (w : V), inSub u → inSub w → inSub (add u w)
  smul_mem : ∀ (c : S) (u : V), inSub u → inSub (smul c u)

/-- 非空见证：LinearSubspaceSpec 结构存在二维整数空间上第二坐标归零的真线性子空间实例。 -/
theorem linearSubspaceSpec_nonempty : Nonempty (LinearSubspaceSpec Int (Int × Int)) :=
  ⟨{
    zero := (0, 0)
    add := fun p q => (p.1 + q.1, p.2 + q.2)
    smul := fun c p => (c * p.1, c * p.2)
    inSub := fun p => p.2 = 0
    zero_mem := rfl
    add_mem := fun _ _ hu hw => by dsimp at hu hw ⊢; omega
    smul_mem := fun c u hu => by dsimp at hu ⊢; rw [hu, Int.mul_zero]
  }⟩

/-- 多态结构：带标量乘法的幂等线性投影。 -/
structure IdempotentLinearProj (S : Type v) (V : Type u) where
  zero : V
  add : V → V → V
  smul : S → V → V
  proj : V → V
  add_zero : ∀ (v : V), add v zero = v
  idem : ∀ (v : V), proj (proj v) = proj v
  proj_add : ∀ (u : V) (w : V), proj (add u w) = add (proj u) (proj w)
  proj_smul : ∀ (c : S) (v : V), proj (smul c v) = smul c (proj v)

/-- 非空见证：IdempotentLinearProj 结构存在有限可满足实例。 -/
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

/-- 定理：幂等线性投影在叠加核空间扰动时保持像不变。 -/
theorem idempotent_proj_preserves_component
    (S : Type v) (V : Type u) (P : IdempotentLinearProj S V) (u : V) (w : V)
    (hw : P.proj w = P.zero) :
    P.proj (P.add u w) = P.proj u :=
  Eq.trans
    (P.proj_add u w)
    (Eq.trans (congrArg (fun z => P.add (P.proj u) z) hw) (P.add_zero (P.proj u)))

/-- 定理：对投影像叠加零空间扰动后再次投影仍精确回到原像。 -/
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

private theorem linear_subspace_ax_closure
    (S : Type v) (V : Type u) (L : LinearSubspaceSpec S V) :
    L.inSub L.zero ∧
    (∀ (c : S) (u : V) (w : V), L.inSub u → L.inSub w → L.inSub (L.add (L.smul c u) w)) :=
  ⟨L.zero_mem,
   fun c u w hu hw => L.add_mem (L.smul c u) w (L.smul_mem c u hu) hw⟩

/-- 定理：保零的幂等线性投影的不动点像集规范构成对零元与线性组合封闭的线性子空间。 -/
theorem idempotent_proj_induces_linear_subspace
    (S : Type v) (V : Type u) (P : IdempotentLinearProj S V)
    (hZero : P.proj P.zero = P.zero) :
    ∃ (L : LinearSubspaceSpec S V),
      L.inSub L.zero ∧
      (∀ (c : S) (u : V) (w : V), L.inSub u → L.inSub w → L.inSub (L.add (L.smul c u) w)) ∧
      (∀ (v : V), L.inSub v ↔ P.proj v = v) :=
  let L : LinearSubspaceSpec S V := {
    zero := P.zero
    add := P.add
    smul := P.smul
    inSub := fun v => P.proj v = v
    zero_mem := hZero
    add_mem := fun u w hu hw =>
      Eq.trans (P.proj_add u w)
        (Eq.trans (congrArg (fun t => P.add t (P.proj w)) hu)
          (congrArg (fun t => P.add u t) hw))
    smul_mem := fun c u hu =>
      Eq.trans (P.proj_smul c u) (congrArg (fun t => P.smul c t) hu)
  }
  let hCl := linear_subspace_ax_closure S V L
  ⟨L, ⟨hCl.1, ⟨hCl.2, fun _ => ⟨fun h => h, fun h => h⟩⟩⟩⟩

private theorem group_add_proj_zero
    (G : Type u) (A : AdditiveCancelGroup G) (proj : G → G)
    (hAdd : ∀ (u : G) (w : G), proj (A.add u w) = A.add (proj u) (proj w)) :
    proj A.zero = A.zero :=
  let hDup : proj A.zero = A.add (proj A.zero) (proj A.zero) :=
    Eq.trans (congrArg proj (Eq.symm (A.add_zero A.zero))) (hAdd A.zero A.zero)
  Eq.trans
    (Eq.symm (A.add_zero (proj A.zero)))
    (Eq.trans
      (congrArg (fun t => A.add (proj A.zero) t) (Eq.symm (A.add_neg (proj A.zero))))
      (Eq.trans
        (Eq.symm (A.add_assoc (proj A.zero) (proj A.zero) (A.neg (proj A.zero))))
        (Eq.trans
          (congrArg (fun t => A.add t (A.neg (proj A.zero))) (Eq.symm hDup))
          (A.add_neg (proj A.zero)))))

private theorem group_add_proj_neg
    (G : Type u) (A : AdditiveCancelGroup G) (proj : G → G)
    (hAdd : ∀ (u : G) (w : G), proj (A.add u w) = A.add (proj u) (proj w))
    (x : G) :
    proj (A.neg x) = A.neg (proj x) :=
  group_neg_unique G A (proj x) (proj (A.neg x))
    (Eq.trans (Eq.symm (hAdd x (A.neg x)))
      (Eq.trans (congrArg proj (A.add_neg x)) (group_add_proj_zero G A proj hAdd)))

/-- 定理：交换加法群上任意可加幂等投影将每个状态直和分解为像分量与核分量，且像空间与核空间仅交于零元。 -/
theorem idempotent_proj_group_direct_sum
    (G : Type u) (A : AdditiveCancelGroup G) (proj : G → G)
    (hIdem : ∀ (v : G), proj (proj v) = proj v)
    (hAdd : ∀ (u : G) (w : G), proj (A.add u w) = A.add (proj u) (proj w))
    (u : G) :
    A.add (proj u) (A.add u (A.neg (proj u))) = u ∧
    proj (A.add u (A.neg (proj u))) = A.zero ∧
    (∀ (z : G), proj z = z → proj z = A.zero → z = A.zero) :=
  ⟨Eq.trans (A.add_comm (proj u) (A.add u (A.neg (proj u))))
     (Eq.trans (A.add_assoc u (A.neg (proj u)) (proj u))
       (Eq.trans (congrArg (fun t => A.add u t) (group_neg_add_self G A (proj u)))
         (A.add_zero u))),
   ⟨Eq.trans (hAdd u (A.neg (proj u)))
      (Eq.trans (congrArg (fun t => A.add (proj u) t) (group_add_proj_neg G A proj hAdd (proj u)))
        (Eq.trans (congrArg (fun t => A.add (proj u) (A.neg t)) (hIdem u))
          (A.add_neg (proj u)))),
    fun _z hFix hKer => Eq.trans (Eq.symm hFix) hKer⟩⟩

/-- 多态母结构：检验子空间上的加性残差配对与正交核骨架。 -/
structure SubspaceResidualPairing (V : Type u) (G : Type v) (A : AdditiveCancelGroup G) where
  inTest : V → Prop
  vAdd : V → V → V
  pair : V → G
  pair_add : ∀ (u : V) (v : V), pair (vAdd u v) = A.add (pair u) (pair v)
  orthog : ∀ (v : V), inTest v → pair v = A.zero

/-- 非空见证：SubspaceResidualPairing 结构存在二维整数空间上非零线性泛函与零均值正交检验子空间实例。 -/
theorem subspaceResidualPairing_nonempty :
    Nonempty (SubspaceResidualPairing (Int × Int) Int intAdditiveCancelGroup) :=
  ⟨{
    inTest := fun p => p.1 + p.2 = 0
    vAdd := fun u v => (u.1 + v.1, u.2 + v.2)
    pair := fun p => p.1 + p.2
    pair_add := fun _ _ => by dsimp [intAdditiveCancelGroup]; omega
    orthog := fun _ hv => hv
  }⟩

/-- 母定理：检验子空间内任意两模态之和在加性残差配对下仍精确为零元。 -/
theorem subspace_orthog_sum_zero
    (V : Type u) (G : Type v) (A : AdditiveCancelGroup G)
    (P : SubspaceResidualPairing V G A) (u : V) (v : V)
    (hu : P.inTest u) (hv : P.inTest v) :
    P.pair (P.vAdd u v) = A.zero :=
  Eq.trans (P.pair_add u v)
    (Eq.trans
      (congrArg (fun t => A.add t (P.pair v)) (P.orthog u hu))
      (Eq.trans (A.zero_add (P.pair v)) (P.orthog v hv)))

/-- 多态结构：检验子空间包含常数指示元时的离散正交总量守恒骨架（派生自 SubspaceResidualPairing）。 -/
structure ConstantModeConservationSpec (V : Type u) (G : Type v) (A : AdditiveCancelGroup G) where
  pairing : SubspaceResidualPairing V G A
  constMode : V
  netBalance : G
  const_in_test : pairing.inTest constMode
  const_pair_eq_balance : pairing.pair constMode = netBalance

/-- 非空见证：ConstantModeConservationSpec 结构存在二维非零反对称残差 (-1, 1) 与常数检验模态 (1, 1) 正交的可满足实例。 -/
theorem constantModeConservationSpec_nonempty :
    Nonempty (ConstantModeConservationSpec (Int × Int) Int intAdditiveCancelGroup) :=
  ⟨{
    pairing := {
      inTest := fun v => v.1 = v.2
      vAdd := fun u v => (u.1 + v.1, u.2 + v.2)
      pair := fun v => -v.1 + v.2
      pair_add := fun _ _ => by dsimp [intAdditiveCancelGroup]; omega
      orthog := fun _ hv => by dsimp [intAdditiveCancelGroup] at hv ⊢; omega
    }
    constMode := (1, 1)
    netBalance := 0
    const_in_test := rfl
    const_pair_eq_balance := by decide
  }⟩

/-- 定理：检验子空间包含常数模态且满足残差正交配对时，净平衡量精确为零元。 -/
theorem constant_mode_yields_conservation
    (V : Type u) (G : Type v) (A : AdditiveCancelGroup G)
    (C : ConstantModeConservationSpec V G A) :
    C.netBalance = A.zero :=
  Eq.trans (Eq.symm C.const_pair_eq_balance) (C.pairing.orthog C.constMode C.const_in_test)

/-- 定理：常数模态残差配对归零在叠加非零零均值核空间扰动时仍保持配对归零，经由配对通道拉回分解的判据无法等价辨识局部点态归零。 -/
theorem constant_mode_zero_not_entails_pointwise_zero
    (V : Type u) (G : Type v) (A : AdditiveCancelGroup G)
    (C : ConstantModeConservationSpec V G A)
    (w : V) (localEval : V → G)
    (hKerW : C.pairing.pair w = A.zero)
    (hBaseZero : localEval C.constMode = A.zero)
    (hPertNonZero : localEval (C.pairing.vAdd C.constMode w) ≠ A.zero)
    (pred : V → Prop) (hFac : FactorsThrough V G C.pairing.pair pred) :
    C.netBalance = A.zero ∧
    C.pairing.pair (C.pairing.vAdd C.constMode w) = A.zero ∧
    ¬ (∀ (v : V), pred v ↔ localEval v = A.zero) :=
  let hConstZero : C.pairing.pair C.constMode = A.zero := C.pairing.orthog C.constMode C.const_in_test
  let hSumZero : C.pairing.pair (C.pairing.vAdd C.constMode w) = A.zero :=
    Eq.trans (C.pairing.pair_add C.constMode w)
      (Eq.trans (congrArg (fun t => A.add t (C.pairing.pair w)) hConstZero)
        (Eq.trans (A.zero_add (C.pairing.pair w)) hKerW))
  let ch : ManyToOneChannel V G := {
    proj := C.pairing.pair
    target := fun v => localEval v = A.zero
    xPos := C.constMode
    xNeg := C.pairing.vAdd C.constMode w
    same_image := Eq.trans hConstZero (Eq.symm hSumZero)
    pos_holds := hBaseZero
    neg_fails := hPertNonZero
  }
  ⟨constant_mode_yields_conservation V G A C,
   ⟨hSumZero, many_to_one_indistinguishable V G ch pred hFac⟩⟩

/-- 多态结构：连通凸域上的凸泛函正权组合、值域单调平均与对角归一化 Jensen 不等式骨架。 -/
structure ConnectedConvexSpec (X : Type u) (V : Type v) (O : OrderedValueDomain V) where
  inDom : X → Prop
  mix : X → X → X
  phi : X → V
  avgVal : V → V → V
  dom_convex : ∀ (x : X) (y : X), inDom x → inDom y → inDom (mix x y)
  mix_diag : ∀ (x : X), inDom x → mix x x = x
  avg_diag : ∀ (v : V), avgVal v v = v
  avg_mono : ∀ (a1 : V) (a2 : V) (b1 : V) (b2 : V), O.le a1 a2 → O.le b1 b2 → O.le (avgVal a1 b1) (avgVal a2 b2)
  jensen : ∀ (x : X) (y : X), inDom x → inDom y → O.le (phi (mix x y)) (avgVal (phi x) (phi y))

private theorem int_sq_midpoint_jensen (x : Int) (y : Int) (hx : (0 : Int) ≤ x) (hy : (0 : Int) ≤ y) :
    ((x + y) / 2) * ((x + y) / 2) ≤ (x * x + y * y) / 2 := by
  have hm0 : (0 : Int) ≤ 2 * ((x + y) / 2) := by omega
  have h2m : 2 * ((x + y) / 2) ≤ x + y := by omega
  have hxy0 : (0 : Int) ≤ x + y := by omega
  have hle1 : (2 * ((x + y) / 2)) * (2 * ((x + y) / 2)) ≤ (2 * ((x + y) / 2)) * (x + y) :=
    Int.mul_le_mul_of_nonneg_left h2m hm0
  have hle2 : (2 * ((x + y) / 2)) * (x + y) ≤ (x + y) * (x + y) :=
    Int.mul_le_mul_of_nonneg_right h2m hxy0
  have hsq_le : (2 * ((x + y) / 2)) * (2 * ((x + y) / 2)) ≤ (x + y) * (x + y) :=
    Int.le_trans hle1 hle2
  have h4m : (2 * ((x + y) / 2)) * (2 * ((x + y) / 2)) = 4 * (((x + y) / 2) * ((x + y) / 2)) := by
    have h1 : (2 * ((x + y) / 2)) * (2 * ((x + y) / 2)) = 2 * (((x + y) / 2) * (2 * ((x + y) / 2))) :=
      Int.mul_assoc 2 ((x + y) / 2) (2 * ((x + y) / 2))
    have h2 : ((x + y) / 2) * (2 * ((x + y) / 2)) = (2 * ((x + y) / 2)) * ((x + y) / 2) :=
      Int.mul_comm ((x + y) / 2) (2 * ((x + y) / 2))
    have h3 : 2 * ((2 * ((x + y) / 2)) * ((x + y) / 2)) = (2 * 2) * (((x + y) / 2) * ((x + y) / 2)) := by
      rw [Int.mul_assoc 2 ((x + y) / 2) ((x + y) / 2), ← Int.mul_assoc 2 2 (((x + y) / 2) * ((x + y) / 2))]
    rw [h1, h2, h3]
    rfl
  have hxy_diff : (0 : Int) ≤ (x - y) * (x - y) := int_nonneg_sq (x - y)
  have hsum_id : (x + y) * (x + y) + (x - y) * (x - y) = 2 * (x * x + y * y) := by
    have hc : x * y = y * x := Int.mul_comm x y
    have ha : (x + y) * (x + y) = x * x + x * y + y * x + y * y := by
      rw [Int.add_mul, Int.mul_add, Int.mul_add]; omega
    have hb : (x - y) * (x - y) = x * x - x * y - y * x + y * y := by
      rw [Int.sub_mul, Int.mul_sub, Int.mul_sub]; omega
    omega
  omega

/-- 非空见证：ConnectedConvexSpec 结构存在非负整数域上的严格二次凸泛函算术中点 Jensen 实例，二次型取平方映射且对凹函数严格失效。 -/
theorem connectedConvexSpec_nonempty :
    Nonempty (ConnectedConvexSpec Int Int intOrderedValueDomain) :=
  ⟨{
    inDom := fun x => (0 : Int) ≤ x
    mix := fun x y => (x + y) / 2
    phi := fun x => x * x
    avgVal := fun u v => (u + v) / 2
    dom_convex := fun x y hx hy => by omega
    mix_diag := fun x _ => by omega
    avg_diag := fun v => by omega
    avg_mono := fun a1 a2 b1 b2 ha hb => by dsimp [intOrderedValueDomain] at ha hb ⊢; omega
    jensen := fun x y hx hy => int_sq_midpoint_jensen x y hx hy
  }⟩

/-- 定理：在连通凸域上对同一点执行凸组合与值域加权均值，泛函值与均值均精确保持对角一致。 -/
theorem connected_convex_diagonal_exact
    (X : Type u) (V : Type v) (O : OrderedValueDomain V)
    (C : ConnectedConvexSpec X V O) (x : X) (hx : C.inDom x) :
    C.phi (C.mix x x) = C.phi x ∧ C.avgVal (C.phi x) (C.phi x) = C.phi x :=
  ⟨congrArg C.phi (C.mix_diag x hx), C.avg_diag (C.phi x)⟩

/-- 定理：在连通凸域内两点的凸组合保持入域、满足泛函不超两点泛函值加权平均，并在组合点处继承对角自组合精确性。 -/
theorem connected_convex_jensen_bound
    (X : Type u) (V : Type v) (O : OrderedValueDomain V)
    (C : ConnectedConvexSpec X V O) (x : X) (y : X)
    (hx : C.inDom x) (hy : C.inDom y) :
    C.inDom (C.mix x y) ∧
    O.le (C.phi (C.mix x y)) (C.avgVal (C.phi x) (C.phi y)) ∧
    C.phi (C.mix (C.mix x y) (C.mix x y)) = C.phi (C.mix x y) :=
  let hIn : C.inDom (C.mix x y) := C.dom_convex x y hx hy
  ⟨hIn, ⟨C.jensen x y hx hy, (connected_convex_diagonal_exact X V O C (C.mix x y) hIn).1⟩⟩

/-- 定理：连通凸域上的二元凸组合经三次 Jensen 不等式与值域单调平均复合推广至四点二阶组合，保持入域并受四端点泛函值二阶平均控制。 -/
theorem connected_convex_four_point_jensen
    (X : Type u) (V : Type v) (O : OrderedValueDomain V)
    (C : ConnectedConvexSpec X V O)
    (x1 : X) (x2 : X) (x3 : X) (x4 : X)
    (h1 : C.inDom x1) (h2 : C.inDom x2) (h3 : C.inDom x3) (h4 : C.inDom x4) :
    C.inDom (C.mix (C.mix x1 x2) (C.mix x3 x4)) ∧
    O.le (C.phi (C.mix (C.mix x1 x2) (C.mix x3 x4)))
      (C.avgVal (C.avgVal (C.phi x1) (C.phi x2)) (C.avgVal (C.phi x3) (C.phi x4))) :=
  let h12 : C.inDom (C.mix x1 x2) := C.dom_convex x1 x2 h1 h2
  let h34 : C.inDom (C.mix x3 x4) := C.dom_convex x3 x4 h3 h4
  let hOuter := connected_convex_jensen_bound X V O C (C.mix x1 x2) (C.mix x3 x4) h12 h34
  let hMono :
      O.le (C.avgVal (C.phi (C.mix x1 x2)) (C.phi (C.mix x3 x4)))
        (C.avgVal (C.avgVal (C.phi x1) (C.phi x2)) (C.avgVal (C.phi x3) (C.phi x4))) :=
    C.avg_mono
      (C.phi (C.mix x1 x2)) (C.avgVal (C.phi x1) (C.phi x2))
      (C.phi (C.mix x3 x4)) (C.avgVal (C.phi x3) (C.phi x4))
      (C.jensen x1 x2 h1 h2) (C.jensen x3 x4 h3 h4)
  ⟨hOuter.1,
   O.le_trans
     (C.phi (C.mix (C.mix x1 x2) (C.mix x3 x4)))
     (C.avgVal (C.phi (C.mix x1 x2)) (C.phi (C.mix x3 x4)))
     (C.avgVal (C.avgVal (C.phi x1) (C.phi x2)) (C.avgVal (C.phi x3) (C.phi x4)))
     hOuter.2.1 hMono⟩

/-- 多态结构：有限维逼近子空间切向误差与正交补正下界分解骨架。 -/
structure SubspaceApproxLowerBoundSpec (X : Type u) (V : Type v) (O : OrderedValueDomain V) where
  inSub : X → Prop
  distToTarget : X → V
  tangentialErr : X → V
  bestErr : V
  floor_nonneg : O.le O.zero bestErr
  tan_nonneg : ∀ (u : X), inSub u → O.le O.zero (tangentialErr u)
  decomp_lower_bound : ∀ (u : X), inSub u → O.le (O.add (tangentialErr u) bestErr) (distToTarget u)

/-- 非空见证：SubspaceApproxLowerBoundSpec 在二维整数平面真子空间 p.2 = 0 相对外点 (0, 1) 正下界 1 上存在可满足实例。 -/
theorem subspaceApproxLowerBoundSpec_nonempty :
    Nonempty (SubspaceApproxLowerBoundSpec (Int × Int) Int intOrderedValueDomain) :=
  ⟨{
    inSub := fun p => p.2 = 0
    distToTarget := fun p => p.1 * p.1 + (p.2 + -1) * (p.2 + -1)
    tangentialErr := fun p => p.1 * p.1
    bestErr := 1
    floor_nonneg := by decide
    tan_nonneg := fun u _ => int_nonneg_sq u.1
    decomp_lower_bound := fun u hu => by
      dsimp [intOrderedValueDomain] at hu ⊢
      rw [hu]
      omega
  }⟩

/-- 定理：由非负子空间切向分量与非负正交补下界加性分解，导出子空间内任意近似解的误差不低于最佳下界且不可能严格小于该下界。 -/
theorem subspace_approx_not_below_best_bound
    (X : Type u) (V : Type v) (O : OrderedValueDomain V)
    (B : SubspaceApproxLowerBoundSpec X V O) (u : X) (hIn : B.inSub u) :
    O.le B.bestErr (B.distToTarget u) ∧ ¬ O.lt (B.distToTarget u) B.bestErr :=
  let hLower : O.le B.bestErr (B.distToTarget u) :=
    (nonneg_sum_dominates_parts V O (B.tangentialErr u) B.bestErr (B.distToTarget u)
      (B.tan_nonneg u hIn) B.floor_nonneg (B.decomp_lower_bound u hIn)).2
  ⟨hLower, fun hLt => O.lt_not_le (B.distToTarget u) B.bestErr hLt hLower⟩

/-- 定理：当总误差可分解为非负子空间切向分量与非负正交补下界之和时，构造性导出子空间最佳逼近误差下界结构。 -/
theorem orthog_decomp_induces_approx_lower_bound
    (X : Type u) (V : Type v) (O : OrderedValueDomain V)
    (inSub : X → Prop) (distToTarget : X → V)
    (tangentialErr : X → V) (orthogFloor : V)
    (hFloorNonneg : O.le O.zero orthogFloor)
    (hTanNonneg : ∀ (u : X), inSub u → O.le O.zero (tangentialErr u))
    (hDecomp : ∀ (u : X), inSub u → O.le (O.add (tangentialErr u) orthogFloor) (distToTarget u))
    (u : X) (hIn : inSub u) :
    ∃ (B : SubspaceApproxLowerBoundSpec X V O),
      B.bestErr = orthogFloor ∧ ¬ O.lt (distToTarget u) B.bestErr :=
  let B : SubspaceApproxLowerBoundSpec X V O := {
    inSub := inSub
    distToTarget := distToTarget
    tangentialErr := tangentialErr
    bestErr := orthogFloor
    floor_nonneg := hFloorNonneg
    tan_nonneg := hTanNonneg
    decomp_lower_bound := hDecomp
  }
  ⟨B, ⟨rfl, (subspace_approx_not_below_best_bound X V O B u hIn).2⟩⟩

/-- 多态母结构：两算子复合次序非交换性与群值交换子偏差骨架。 -/
structure OperatorCommutatorSpec (X : Type u) (G : Type v) (A : AdditiveCancelGroup G) where
  opA : X → X
  opB : X → X
  stateDiff : X → X → G
  commutator : X → G
  comm_def : ∀ (u : X), commutator u = stateDiff (opB (opA u)) (opA (opB u))
  diff_zero_iff : ∀ (x : X) (y : X), stateDiff x y = A.zero ↔ x = y

/-- 非空见证：OperatorCommutatorSpec 结构存在非交换线性算子实例。 -/
theorem operatorCommutatorSpec_nonempty :
    Nonempty (OperatorCommutatorSpec Int Int intAdditiveCancelGroup) :=
  ⟨{
    opA := fun x => x + 1
    opB := fun x => x + x
    stateDiff := fun x y => x + -y
    commutator := fun u => (u + 1 + (u + 1)) + -((u + u) + 1)
    comm_def := fun _ => rfl
    diff_zero_iff := fun x y =>
      ⟨fun h => by dsimp [intAdditiveCancelGroup] at h; omega,
       fun h => by subst h; exact Int.add_right_neg x⟩
  }⟩

/-- 母定理：当两算子在状态 u 处的复合交换子非零时，复合次序 B ∘ A 与 A ∘ B 在该点严格不等。 -/
theorem nonzero_commutator_breaks_operator_exchange
    (X : Type u) (G : Type v) (A : AdditiveCancelGroup G)
    (C : OperatorCommutatorSpec X G A) (u : X)
    (hComm : C.commutator u ≠ A.zero) :
    C.opB (C.opA u) ≠ C.opA (C.opB u) :=
  fun hEq =>
    hComm (Eq.trans (C.comm_def u) ((C.diff_zero_iff (C.opB (C.opA u)) (C.opA (C.opB u))).mpr hEq))

/-- 多态结构：算子步后分裂引起不动点偏移与步长耦合骨架（派生自算子复合交换子母结构）。 -/
structure PostStepSplittingSpec (X : Type u) (G : Type v) (A : AdditiveCancelGroup G) where
  comm : OperatorCommutatorSpec X G A
  uStar : X
  step_fixed : comm.opA uStar = uStar

/-- 非空见证：PostStepSplittingSpec 结构存在倍增步进算子与平移分裂算子非交换且偏移零不动点的实例。 -/
theorem postStepSplittingSpec_nonempty :
    Nonempty (PostStepSplittingSpec Int Int intAdditiveCancelGroup) :=
  ⟨{
    comm := {
      opA := fun x => 2 * x
      opB := fun x => x + 1
      stateDiff := fun x y => x + -y
      commutator := fun u => (2 * u + 1) + -(2 * (u + 1))
      comm_def := fun _ => rfl
      diff_zero_iff := fun x y =>
        ⟨fun h => by dsimp [intAdditiveCancelGroup] at h; omega,
         fun h => by subst h; exact Int.add_right_neg x⟩
    }
    uStar := 0
    step_fixed := by decide
  }⟩

/-- 定理：若步进算子 A 与步后算子 B 在原不动点 uStar 处交换子非零，则复合次序严格不可交换，且原不动点同时移出复合分裂算子 B ∘ A 与步后状态 A(B(uStar)) 的不动点集。 -/
theorem post_step_splitting_ejects_fixed_point
    (X : Type u) (G : Type v) (A : AdditiveCancelGroup G)
    (S : PostStepSplittingSpec X G A)
    (hComm : S.comm.commutator S.uStar ≠ A.zero) :
    S.comm.opB (S.comm.opA S.uStar) ≠ S.comm.opA (S.comm.opB S.uStar) ∧
    S.comm.opB (S.comm.opA S.uStar) ≠ S.uStar ∧
    S.comm.opA (S.comm.opB S.uStar) ≠ S.comm.opB S.uStar :=
  let hNonExch : S.comm.opB (S.comm.opA S.uStar) ≠ S.comm.opA (S.comm.opB S.uStar) :=
    nonzero_commutator_breaks_operator_exchange X G A S.comm S.uStar hComm
  let hEject : S.comm.opB (S.comm.opA S.uStar) ≠ S.uStar :=
    fun hFix =>
      let hFilt : S.comm.opB S.uStar = S.uStar :=
        Eq.trans (congrArg S.comm.opB (Eq.symm S.step_fixed)) hFix
      let hRHS : S.comm.opA (S.comm.opB S.uStar) = S.uStar :=
        Eq.trans (congrArg S.comm.opA hFilt) S.step_fixed
      hNonExch (Eq.trans hFix (Eq.symm hRHS))
  let hNotInv : S.comm.opA (S.comm.opB S.uStar) ≠ S.comm.opB S.uStar :=
    fun hInv =>
      hNonExch (Eq.trans (congrArg S.comm.opB S.step_fixed) (Eq.symm hInv))
  ⟨hNonExch, ⟨hEject, hNotInv⟩⟩

/-- 定理：若步进算子 A 与步后算子 B 在原不动点 uStar 处交换子非零，则滤波后状态 B(uStar) 亦不再为 A 的不动点。 -/
theorem post_step_commutator_breaks_step_invariance
    (X : Type u) (G : Type v) (A : AdditiveCancelGroup G)
    (S : PostStepSplittingSpec X G A)
    (hComm : S.comm.commutator S.uStar ≠ A.zero) :
    S.comm.opA (S.comm.opB S.uStar) ≠ S.comm.opB S.uStar :=
  (post_step_splitting_ejects_fixed_point X G A S hComm).2.2

-- 微分几何区域配对、双线性度规张量、约束子流形回缩与连续 DAE/PDE 残差系

/-- 抽象空间区域载体：仅表示一般点集子域，不预设正体积等物理建模假设。 -/
abbrev AbstractRegion (Pt : Type u) : Type u := Pt → Prop

/-- 纯数学条件：给定抽象点集区域与算子，场映射在区域内逐点落入零核。 -/
abbrev ZeroOnRegion
    (Pt : Type u) (Val : Type v) (V : Type w) (O : OrderedValueDomain V)
    (inRegion : AbstractRegion Pt) (op : (Pt → Val) → Pt → V) (field : Pt → Val) : Prop :=
  ∀ (x : Pt), inRegion x → op field x = O.zero

/-- 定理：若算子在抽象区域上满足零核条件，则该区域内任意有限采样点列表的算子累加和恒等于零元（纯算子零核引理，零物理与学科绑定）。 -/
theorem zero_on_region_list_sum_zero
    (Pt : Type u) (Val : Type v) (V : Type w) (O : OrderedValueDomain V)
    (inReg : AbstractRegion Pt) (op : (Pt → Val) → Pt → V) (field : Pt → Val)
    (hZero : ZeroOnRegion Pt Val V O inReg op field)
    (pts : List Pt) (hPts : ∀ (p : Pt), List.Mem p pts → inReg p) :
    sumList V O (List.map (op field) pts) = O.zero :=
  sumList_all_zero V O (List.map (op field) pts) (fun y hy =>
    match mem_list_map_inv Pt V (op field) y pts hy with
    | ⟨p, hpMem, hfp⟩ => Eq.trans (Eq.symm hfp) (hZero p (hPts p hpMem)))

-- 注：SubsetCoverOscillationSpec 依赖赋距空间 IsMetric，统一定义于泛函赋距空间区段内。

private theorem group_four_rearrange
    (G : Type u) (A : AdditiveCancelGroup G) (a : G) (b : G) (c : G) (d : G) :
    A.add (A.add a b) (A.add c d) = A.add (A.add c b) (A.add a d) := by
  calc
    A.add (A.add a b) (A.add c d)
        = A.add a (A.add b (A.add c d)) := A.add_assoc a b (A.add c d)
    _ = A.add a (A.add (A.add b c) d) := congrArg (fun t => A.add a t) (Eq.symm (A.add_assoc b c d))
    _ = A.add a (A.add (A.add c b) d) := congrArg (fun t => A.add a (A.add t d)) (A.add_comm b c)
    _ = A.add a (A.add c (A.add b d)) := congrArg (fun t => A.add a t) (A.add_assoc c b d)
    _ = A.add (A.add a c) (A.add b d) := Eq.symm (A.add_assoc a c (A.add b d))
    _ = A.add (A.add c a) (A.add b d) := congrArg (fun t => A.add t (A.add b d)) (A.add_comm a c)
    _ = A.add c (A.add a (A.add b d)) := A.add_assoc c a (A.add b d)
    _ = A.add c (A.add (A.add a b) d) := congrArg (fun t => A.add c t) (Eq.symm (A.add_assoc a b d))
    _ = A.add c (A.add (A.add b a) d) := congrArg (fun t => A.add c (A.add t d)) (A.add_comm a b)
    _ = A.add c (A.add b (A.add a d)) := congrArg (fun t => A.add c t) (A.add_assoc b a d)
    _ = A.add (A.add c b) (A.add a d) := Eq.symm (A.add_assoc c b (A.add a d))

/-- 多态结构：抽象区域二元不交剖分上并域积分可加与各子单元单光滑片边界差配对骨架（不预设内界面跳跃恒等式）。 -/
structure PiecewiseJumpPairingSpec (Pt : Type u) (G : Type v) (A : AdditiveCancelGroup G) where
  sub1 : AbstractRegion Pt
  sub2 : AbstractRegion Pt
  p1 : Pt
  p2 : Pt
  p1_in : sub1 p1
  p2_in : sub2 p2
  disjoint_subs : Disjoint Pt sub1 sub2
  cellIntegral : AbstractRegion Pt → G
  leftTrace : Pt → G
  rightTrace : Pt → G
  disjoint_integral_add :
    Disjoint Pt sub1 sub2 →
    cellIntegral (DisjointUnion Pt sub1 sub2) = A.add (cellIntegral sub1) (cellIntegral sub2)
  cell1_ftc : cellIntegral sub1 = A.add (rightTrace p1) (A.neg (leftTrace p1))
  cell2_ftc : cellIntegral sub2 = A.add (rightTrace p2) (A.neg (leftTrace p2))

/-- 定义：二元分片剖分的外边界净迹差 u_R(p2) - u_L(p1)。 -/
abbrev piecewiseOuterBdry
    (Pt : Type u) (G : Type v) (A : AdditiveCancelGroup G)
    (P : PiecewiseJumpPairingSpec Pt G A) : G :=
  A.add (P.rightTrace P.p2) (A.neg (P.leftTrace P.p1))

/-- 定义：二元分片剖分的内界面间断跳跃项 u_R(p1) - u_L(p2)。 -/
abbrev piecewiseInnerJump
    (Pt : Type u) (G : Type v) (A : AdditiveCancelGroup G)
    (P : PiecewiseJumpPairingSpec Pt G A) : G :=
  A.add (P.rightTrace P.p1) (A.neg (P.leftTrace P.p2))

/-- 非空见证：PiecewiseJumpPairingSpec 结构存在两单元非零导数积分（2 与 4，并域 6）及非零内界面跳跃（-3）的有限实例。 -/
theorem piecewiseJumpPairingSpec_nonempty :
    Nonempty (PiecewiseJumpPairingSpec Bool Int intAdditiveCancelGroup) :=
  ⟨{
    sub1 := fun b => b = true
    sub2 := fun b => b = false
    p1 := true
    p2 := false
    p1_in := rfl
    p2_in := rfl
    disjoint_subs := fun _ h1 h2 => (by decide : true ≠ false) (Eq.trans (Eq.symm h1) h2)
    cellIntegral := fun R =>
      @ite _ (R true) (Classical.propDecidable (R true)) 2 0 +
      @ite _ (R false) (Classical.propDecidable (R false)) 4 0
    leftTrace := fun b => if b then 1 else 6
    rightTrace := fun b => if b then 3 else 10
    disjoint_integral_add := fun _ => by dsimp [DisjointUnion, intAdditiveCancelGroup]; simp
    cell1_ftc := by dsimp [intAdditiveCancelGroup]; simp
    cell2_ftc := by dsimp [intAdditiveCancelGroup]; simp
  }⟩

/-- 定理：由二元不交剖分与单光滑片边界差恒等式，纯代数导出两单元代表点相异且分片之和等于外边界净差与内界面跳跃之和。 -/
theorem piecewise_telescoping_jump_identity
    (Pt : Type u) (G : Type v) (A : AdditiveCancelGroup G)
    (P : PiecewiseJumpPairingSpec Pt G A) :
    P.p1 ≠ P.p2 ∧
    A.add (P.cellIntegral P.sub1) (P.cellIntegral P.sub2) =
      A.add (piecewiseOuterBdry Pt G A P) (piecewiseInnerJump Pt G A P) :=
  ⟨fun hEq => P.disjoint_subs P.p1 P.p1_in (Eq.mp (congrArg P.sub2 (Eq.symm hEq)) P.p2_in),
   Eq.trans
     (congrArg (fun t => A.add t (P.cellIntegral P.sub2)) P.cell1_ftc)
     (Eq.trans
       (congrArg (fun t => A.add (A.add (P.rightTrace P.p1) (A.neg (P.leftTrace P.p1))) t) P.cell2_ftc)
       (group_four_rearrange G A
         (P.rightTrace P.p1) (A.neg (P.leftTrace P.p1))
         (P.rightTrace P.p2) (A.neg (P.leftTrace P.p2))))⟩

/-- 定理：分片剖分上当内界面跳跃项为零元时，分片之和等于外边界净迹差。 -/
theorem piecewise_pairing_equals_outer_when_zero_jump
    (Pt : Type u) (G : Type v) (A : AdditiveCancelGroup G)
    (P : PiecewiseJumpPairingSpec Pt G A)
    (hZeroJump : piecewiseInnerJump Pt G A P = A.zero) :
    A.add (P.cellIntegral P.sub1) (P.cellIntegral P.sub2) = piecewiseOuterBdry Pt G A P :=
  Eq.trans (piecewise_telescoping_jump_identity Pt G A P).2
    (Eq.trans (congrArg (fun t => A.add (piecewiseOuterBdry Pt G A P) t) hZeroJump)
      (A.add_zero (piecewiseOuterBdry Pt G A P)))

/-- 定理：二元不交剖分上两单元代表点严格相异，并域总积分与分片之和均等于外边界净迹差加内界面跳跃项，且二者等于外边界净迹差均当且仅当内界面跳跃项为零元。 -/
theorem piecewise_pairing_equals_outer_iff_zero_jump
    (Pt : Type u) (G : Type v) (A : AdditiveCancelGroup G)
    (P : PiecewiseJumpPairingSpec Pt G A) :
    P.p1 ≠ P.p2 ∧
    P.cellIntegral (DisjointUnion Pt P.sub1 P.sub2) =
      A.add (piecewiseOuterBdry Pt G A P) (piecewiseInnerJump Pt G A P) ∧
    (P.cellIntegral (DisjointUnion Pt P.sub1 P.sub2) = piecewiseOuterBdry Pt G A P ↔
      piecewiseInnerJump Pt G A P = A.zero) ∧
    (A.add (P.cellIntegral P.sub1) (P.cellIntegral P.sub2) = piecewiseOuterBdry Pt G A P ↔
      piecewiseInnerJump Pt G A P = A.zero) :=
  let hTele := piecewise_telescoping_jump_identity Pt G A P
  let hUnionAdd : P.cellIntegral (DisjointUnion Pt P.sub1 P.sub2) =
      A.add (P.cellIntegral P.sub1) (P.cellIntegral P.sub2) :=
    P.disjoint_integral_add P.disjoint_subs
  let hSumIff :
      A.add (P.cellIntegral P.sub1) (P.cellIntegral P.sub2) = piecewiseOuterBdry Pt G A P ↔
        piecewiseInnerJump Pt G A P = A.zero :=
    ⟨fun hEq =>
       let hOuterEq :
           A.add (piecewiseOuterBdry Pt G A P) (piecewiseInnerJump Pt G A P) =
             piecewiseOuterBdry Pt G A P :=
         Eq.trans (Eq.symm hTele.2) hEq
       Eq.trans
         (Eq.symm (A.zero_add (piecewiseInnerJump Pt G A P)))
         (Eq.trans
           (congrArg (fun t => A.add t (piecewiseInnerJump Pt G A P))
             (Eq.symm (group_neg_add_self G A (piecewiseOuterBdry Pt G A P))))
           (Eq.trans
             (A.add_assoc (A.neg (piecewiseOuterBdry Pt G A P))
               (piecewiseOuterBdry Pt G A P) (piecewiseInnerJump Pt G A P))
             (Eq.trans
               (congrArg (fun t => A.add (A.neg (piecewiseOuterBdry Pt G A P)) t) hOuterEq)
               (group_neg_add_self G A (piecewiseOuterBdry Pt G A P))))),
     piecewise_pairing_equals_outer_when_zero_jump Pt G A P⟩
  let hUnionIff :
      P.cellIntegral (DisjointUnion Pt P.sub1 P.sub2) = piecewiseOuterBdry Pt G A P ↔
        piecewiseInnerJump Pt G A P = A.zero :=
    ⟨fun hUEq => hSumIff.mp (Eq.trans (Eq.symm hUnionAdd) hUEq),
     fun hZero => Eq.trans hUnionAdd (hSumIff.mpr hZero)⟩
  ⟨hTele.1, ⟨Eq.trans hUnionAdd hTele.2, ⟨hUnionIff, hSumIff⟩⟩⟩

/-- 多态结构：弯曲约束子流形上切向线性步的二阶曲率偏离与法向补偿回缩骨架。 -/
structure ManifoldRetractionSpec (X : Type u) (G : Type v) (A : AdditiveCancelGroup G) where
  constraint : X → G
  tangentStep : X → X → X
  dConstraint : X → X → G
  curvRemainder : X → X → G
  retract : X → X → X
  taylor_tangent_step :
    ∀ (u : X) (d : X),
      constraint (tangentStep u d) = A.add (A.add (constraint u) (dConstraint u d)) (curvRemainder u d)
  retract_normal_correction :
    ∀ (u : X) (d : X),
      constraint (retract u d) = A.add (constraint (tangentStep u d)) (A.neg (curvRemainder u d))

private theorem int_parabola_taylor (x : Int) (y : Int) (d1 : Int) (d2 : Int) :
    (y + d2) + -((x + d1) * (x + d1)) = ((y + -(x * x)) + (d2 + -(2 * x * d1))) + -(d1 * d1) := by
  have h1 : d1 * x = x * d1 := Int.mul_comm d1 x
  have h2 : x * d1 + x * d1 = 2 * x * d1 := by
    calc x * d1 + x * d1 = (1 + 1) * (x * d1) := by rw [Int.add_mul, Int.one_mul]
      _ = 2 * (x * d1) := rfl
      _ = 2 * x * d1 := Eq.symm (Int.mul_assoc 2 x d1)
  have hsq : (x + d1) * (x + d1) = x * x + 2 * x * d1 + d1 * d1 := by
    rw [Int.add_mul, Int.mul_add, Int.mul_add, h1]
    omega
  rw [hsq]
  omega

/-- 非空见证：ManifoldRetractionSpec 结构存在弯曲抛物线水平集 y - x^2 = 0 上含真实非退化切空间导数 d2 - 2*x*d1 的精确实例。 -/
theorem manifoldRetractionSpec_nonempty :
    Nonempty (ManifoldRetractionSpec (Int × Int) Int intAdditiveCancelGroup) :=
  ⟨{
    constraint := fun u => u.2 + -(u.1 * u.1)
    tangentStep := fun u d => (u.1 + d.1, u.2 + d.2)
    dConstraint := fun u d => d.2 + -(2 * u.1 * d.1)
    curvRemainder := fun _ d => -(d.1 * d.1)
    retract := fun u d => (u.1 + d.1, u.2 + d.2 + d.1 * d.1)
    taylor_tangent_step := fun u d => int_parabola_taylor u.1 u.2 d.1 d.2
    retract_normal_correction := fun u d => by dsimp [intAdditiveCancelGroup]; omega
  }⟩

private theorem manifold_tangent_eval_on_kernel
    (X : Type u) (G : Type v) (A : AdditiveCancelGroup G)
    (M : ManifoldRetractionSpec X G A) (u : X) (d : X)
    (hOn : M.constraint u = A.zero) (hTan : M.dConstraint u d = A.zero) :
    M.constraint (M.tangentStep u d) = M.curvRemainder u d :=
  Eq.trans (M.taylor_tangent_step u d)
    (Eq.trans
      (congrArg (fun t => A.add t (M.curvRemainder u d))
        (Eq.trans (congrArg (fun z => A.add z (M.dConstraint u d)) hOn)
          (Eq.trans (A.zero_add (M.dConstraint u d)) hTan)))
      (A.zero_add (M.curvRemainder u d)))

/-- 定理：在弯曲约束流形上，即使从零集出发且沿切空间零核方向更新，非零二阶曲率余项仍必然迫使线性切向步脱离流形。 -/
theorem tangent_step_drifts_off_curved_manifold
    (X : Type u) (G : Type v) (A : AdditiveCancelGroup G)
    (M : ManifoldRetractionSpec X G A) (u : X) (d : X)
    (hOn : M.constraint u = A.zero)
    (hTan : M.dConstraint u d = A.zero)
    (hCurv : M.curvRemainder u d ≠ A.zero) :
    M.constraint (M.tangentStep u d) ≠ A.zero :=
  fun hStillOn =>
    hCurv (Eq.trans (Eq.symm (manifold_tangent_eval_on_kernel X G A M u d hOn hTan)) hStillOn)

/-- 定理：对切向零核步施加抵消二阶曲率余项的法向回缩后，新状态经代数消去精确留于约束零集。 -/
theorem manifold_retraction_stays_on_manifold
    (X : Type u) (G : Type v) (A : AdditiveCancelGroup G)
    (M : ManifoldRetractionSpec X G A) (u : X) (d : X)
    (hOn : M.constraint u = A.zero)
    (hTan : M.dConstraint u d = A.zero) :
    M.constraint (M.retract u d) = A.zero :=
  Eq.trans (M.retract_normal_correction u d)
    (Eq.trans
      (congrArg (fun t => A.add t (A.neg (M.curvRemainder u d)))
        (manifold_tangent_eval_on_kernel X G A M u d hOn hTan))
      (A.add_neg (M.curvRemainder u d)))

/-- 计算：在约束子流形上沿有限步方向列表连续执行法向补偿回缩轨迹。 -/
def runRetractedSteps
    (X : Type u) (G : Type v) (A : AdditiveCancelGroup G)
    (M : ManifoldRetractionSpec X G A) : X → List X → X
  | u, [] => u
  | u, d :: rest => runRetractedSteps X G A M (M.retract u d) rest

/-- 定义：有限步方向列表在回缩轨迹每一步均落入当前点的切空间零核。 -/
def RetractedStepsTangent
    (X : Type u) (G : Type v) (A : AdditiveCancelGroup G)
    (M : ManifoldRetractionSpec X G A) : X → List X → Prop
  | _, [] => True
  | u, d :: rest =>
    M.dConstraint u d = A.zero ∧ RetractedStepsTangent X G A M (M.retract u d) rest

/-- 定理：从约束零集出发，沿任意有限切空间零核步序列连续执行法向补偿回缩后，终点状态仍精确保持在弯曲约束子流形上。 -/
theorem manifold_retraction_multistep_invariance
    (X : Type u) (G : Type v) (A : AdditiveCancelGroup G)
    (M : ManifoldRetractionSpec X G A) :
    ∀ (dirs : List X) (u0 : X),
      M.constraint u0 = A.zero →
      RetractedStepsTangent X G A M u0 dirs →
      M.constraint (runRetractedSteps X G A M u0 dirs) = A.zero
  | [], _, hOn, _ => hOn
  | d :: rest, u0, hOn, hTan =>
    manifold_retraction_multistep_invariance X G A M rest (M.retract u0 d)
      (manifold_retraction_stays_on_manifold X G A M u0 d hOn hTan.1)
      hTan.2

/-- 有限反例（无除法整式表示）：弯曲抛物线流形 y = x^2 上两点的弦中点脱离流形。 -/
theorem curved_parabola_chord_off_manifold_counterexample :
    ∃ (x1 y1 x2 y2 xm ym : Int),
      y1 = x1 * x1 ∧
      y2 = x2 * x2 ∧
      xm + xm = x1 + x2 ∧
      ym + ym = y1 + y2 ∧
      ym ≠ xm * xm :=
  ⟨-1, 1, 1, 1, 0, 1, ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, by decide⟩⟩⟩⟩⟩

-- 泛函赋距空间：多态度量、强制子水平集桥接、逆稳定、舍入摄动误差上界与指标族一致收敛

/-- 多态度量公理。 -/
abbrev IsMetric
    (α : Type u) (V : Type v) (O : OrderedValueDomain V) (d : α → α → V) : Prop :=
  (∀ (x : α) (y : α), O.le O.zero (d x y)) ∧
  (∀ (x : α) (y : α), d x y = O.zero ↔ x = y) ∧
  (∀ (x : α) (y : α), d x y = d y x) ∧
  (∀ (x : α) (y : α) (z : α), O.le (d x z) (O.add (d x y) (d y z)))

/-- 多态泛函单步不增仅推出新状态仍属于初值子水平集。 -/
abbrev SublevelStep
    (α : Type u) (V : Type v) (O : OrderedValueDomain V)
    (dom : α → Prop) (phi : α → V) (u1 : α) (u0 : α) : Prop :=
  dom u0 ∧ dom u1 ∧ O.le (phi u1) (phi u0)

/-- 定理：由初末状态入域与泛函不增构造单步子水平集保持见证。 -/
theorem sublevel_step_intro
    (α : Type u) (V : Type v) (O : OrderedValueDomain V)
    (dom : α → Prop) (phi : α → V) (u0 : α) (u1 : α)
    (h0 : dom u0) (h1 : dom u1) (hLe : O.le (phi u1) (phi u0)) :
    SublevelStep α V O dom phi u1 u0 :=
  ⟨h0, ⟨h1, hLe⟩⟩

/-- 多态结构：目标泛函与误差度量之间的单调强制转换界。 -/
structure CoerciveBridge (α : Type u) (V : Type v) (O : OrderedValueDomain V) where
  dom : α → Prop
  phi : α → V
  err : α → V
  gap : V → V
  gap_mono : ∀ (a : V) (b : V), O.le a b → O.le (gap a) (gap b)
  err_le_gap : ∀ (u : α), dom u → O.le (err u) (gap (phi u))

/-- 非空见证：CoerciveBridge 结构在非负整数域上存在二次泛函 phi(x)=x²、一阶误差 err(x)=x 与非恒等加倍强制桥接 gap(v)=2v 的可满足实例。 -/
theorem coerciveBridge_nonempty : Nonempty (CoerciveBridge Int Int intOrderedValueDomain) :=
  ⟨{
    dom := fun x => (0 : Int) ≤ x
    phi := fun x => x * x
    err := fun x => x
    gap := fun v => v + v
    gap_mono := fun _ _ h => by dsimp [intOrderedValueDomain] at h ⊢; omega
    err_le_gap := fun u hu => by
      dsimp [intOrderedValueDomain] at hu ⊢
      have hCases : u = 0 ∨ (1 : Int) ≤ u := by omega
      cases hCases with
      | inl h0 => subst h0; decide
      | inr h1 =>
        have hMul : 1 * u ≤ u * u := Int.mul_le_mul_of_nonneg_right h1 hu
        omega
  }⟩

/-- 定理：泛函子水平集保持配合显式单调强制转换条件推出误差上界。 -/
theorem coercive_sublevel_to_error_bound
    (α : Type u) (V : Type v) (O : OrderedValueDomain V)
    (B : CoerciveBridge α V O) (u0 : α) (u1 : α)
    (hStep : SublevelStep α V O B.dom B.phi u1 u0) :
    O.le (B.err u1) (B.gap (B.phi u0)) :=
  O.le_trans (B.err u1) (B.gap (B.phi u1)) (B.gap (B.phi u0))
    (B.err_le_gap u1 hStep.2.1)
    (B.gap_mono (B.phi u1) (B.phi u0) hStep.2.2)

/-- 反例：缺乏误差强制转换条件时，泛函严格下降不能推出误差满足给定上界。 -/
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

/-- 多态结构：算子逆有界性（真实关联状态空间度量 d、参考状态 uRef 与残差度量）。 -/
structure InverseStability (α : Type u) (V : Type v) (O : OrderedValueDomain V) where
  dom : α → Prop
  dist : α → α → V
  dist_metric : IsMetric α V O dist
  uRef : α
  resNorm : α → V
  gain : V → V
  gain_zero : gain O.zero = O.zero
  gain_mono : ∀ (a : V) (b : V), O.le a b → O.le (gain a) (gain b)
  err_le_gain_res : ∀ (u : α), dom u → O.le (dist u uRef) (gain (resNorm u))

private theorem int_dist_metric_witness :
    IsMetric Int Int intOrderedValueDomain (fun a b => if a = b then 0 else 1) :=
  ⟨fun x y => by by_cases h : x = y <;> simp [h],
   fun x y => by by_cases h : x = y <;> simp [h],
   fun x y => by
     by_cases h : x = y
     · subst h; simp
     · have hne : y ≠ x := fun hyx => h (Eq.symm hyx)
       simp [h, hne],
   fun x y z => by
     by_cases hxz : x = z
     · subst hxz
       by_cases hxy : x = y
       · subst hxy; simp
       · have hyx : y ≠ x := fun hyx => hxy (Eq.symm hyx)
         simp [hxy, hyx]
     · by_cases hxy : x = y
       · subst hxy; simp [hxz]
       · by_cases hyz : y = z
         · subst hyz; simp [hxz]
         · simp [hxz, hxy, hyz]⟩

/-- 多态结构：抽象子集非负与度量覆盖振荡余项界骨架（耦合子集包含与泛函赋距空间度量，零下游载体词）。 -/
structure SubsetCoverOscillationSpec (Pt : Type u) (V : Type v) (O : OrderedValueDomain V) where
  inDom : AbstractRegion Pt
  inSub : AbstractRegion Pt
  dist : Pt → Pt → V
  val : Pt → V
  coverRadius : V
  oscGain : V → V
  sub_in_dom : Subset Pt inSub inDom
  dist_metric : IsMetric Pt V O dist
  osc_mono : ∀ (a : V) (b : V), O.le a b → O.le (oscGain a) (oscGain b)
  sub_nonneg : ∀ (s : Pt), inSub s → O.le O.zero (val s)
  dom_covered : ∀ (x : Pt), inDom x → ∃ (s : Pt), inSub s ∧ O.le (dist x s) coverRadius
  local_osc_bound : ∀ (x : Pt) (s : Pt), inDom x → inSub s → O.le (val s) (O.add (val x) (oscGain (dist x s)))

/-- 非空见证：SubsetCoverOscillationSpec 结构存在满足真子集非零覆盖半径与严格负内点振荡补偿的可满足实例。 -/
theorem subsetCoverOscillationSpec_nonempty :
    Nonempty (SubsetCoverOscillationSpec Int Int intOrderedValueDomain) :=
  ⟨{
    inDom := fun x => (0 : Int) ≤ x
    inSub := fun x => (1 : Int) ≤ x
    dist := fun a b => if a = b then 0 else 1
    val := fun x => if x ≤ 0 then -1 else 0
    coverRadius := 1
    oscGain := fun v => v
    sub_in_dom := fun _ h => by omega
    dist_metric := int_dist_metric_witness
    osc_mono := int_mul_one_le_mono
    sub_nonneg := fun s hs => by
      have hnot : ¬ (s ≤ 0) := by omega
      simp [hnot]
    dom_covered := fun x _ =>
      ⟨1, ⟨by decide, by by_cases h : x = 1 <;> simp [h]⟩⟩
    local_osc_bound := fun x s _ hs => by
      have hsNot : ¬ (s ≤ 0) := by omega
      by_cases hx0 : x ≤ 0
      · have hne : x ≠ s := by omega
        simp [hsNot, hx0, hne]
      · by_cases hxs : x = s <;> simp [hsNot, hx0, hxs]
  }⟩

/-- 定理：在赋距空间上，子集非负配合覆盖半径与单调振荡包络，推出任意域内点均存在域内覆盖代表点，其覆盖距离非负且内点值与振荡包络之和非负（耦合全称量词论域反变性与度量）。 -/
theorem subset_nonneg_with_cover_oscillation_bound
    (Pt : Type u) (V : Type v) (O : OrderedValueDomain V)
    (S : SubsetCoverOscillationSpec Pt V O) (x : Pt) (hx : S.inDom x) :
    (∃ (s : Pt), S.inDom s ∧ O.le O.zero (S.dist x s) ∧ O.le O.zero (S.val s)) ∧
    O.le O.zero (O.add (S.val x) (S.oscGain S.coverRadius)) :=
  match S.dom_covered x hx with
  | ⟨s, hS, hDistLe⟩ =>
    let hInDomS : S.inDom s :=
      forall_domain_antitone Pt S.inSub S.inDom S.inDom S.sub_in_dom (fun _ h => h) s hS
    let hDistNonneg : O.le O.zero (S.dist x s) := S.dist_metric.1 x s
    let hValSNonneg : O.le O.zero (S.val s) := S.sub_nonneg s hS
    let hOscLe : O.le (S.oscGain (S.dist x s)) (S.oscGain S.coverRadius) :=
      S.osc_mono (S.dist x s) S.coverRadius hDistLe
    let hAddLe : O.le (O.add (S.val x) (S.oscGain (S.dist x s))) (O.add (S.val x) (S.oscGain S.coverRadius)) :=
      O.add_le_add_left (S.oscGain (S.dist x s)) (S.oscGain S.coverRadius) (S.val x) hOscLe
    let hTotal : O.le O.zero (O.add (S.val x) (S.oscGain S.coverRadius)) :=
      O.le_trans O.zero (S.val s) (O.add (S.val x) (S.oscGain S.coverRadius))
        hValSNonneg
        (O.le_trans (S.val s) (O.add (S.val x) (S.oscGain (S.dist x s)))
          (O.add (S.val x) (S.oscGain S.coverRadius))
          (S.local_osc_bound x s hx hS) hAddLe)
    ⟨⟨s, ⟨hInDomS, ⟨hDistNonneg, hValSNonneg⟩⟩⟩, hTotal⟩

/-- 非空见证：InverseStability 结构存在度量、残差范数与加倍增益三者相异的非平凡可满足实例。 -/
theorem inverseStability_nonempty : Nonempty (InverseStability Int Int intOrderedValueDomain) :=
  ⟨{
    dom := fun x => (0 : Int) ≤ x
    dist := fun a b => if a = b then 0 else 1
    dist_metric := int_dist_metric_witness
    uRef := 0
    resNorm := fun a => if a = 0 then 0 else 2
    gain := fun v => v + v
    gain_zero := rfl
    gain_mono := fun _ _ h => by dsimp [intOrderedValueDomain] at h ⊢; omega
    err_le_gain_res := fun u _ => by
      dsimp [intOrderedValueDomain]
      by_cases h : u = 0 <;> simp [h] <;> decide
  }⟩

/-- 定理：由算子逆有界性、度量正定性与算子残差界联合推出近似解距离非负、受单调增益上界控制，且残差上界归零时由保零增益唯一恢复参考解。 -/
theorem discrete_error_upper_bound
    (α : Type u) (V : Type v) (O : OrderedValueDomain V)
    (S : InverseStability α V O) (u : α) (resBound : V)
    (hDom : S.dom u) (hRes : O.le (S.resNorm u) resBound) :
    O.le O.zero (S.dist u S.uRef) ∧
    O.le (S.dist u S.uRef) (S.gain resBound) ∧
    (resBound = O.zero → u = S.uRef) :=
  let hNonneg : O.le O.zero (S.dist u S.uRef) := S.dist_metric.1 u S.uRef
  let hUpper : O.le (S.dist u S.uRef) (S.gain resBound) :=
    O.le_trans (S.dist u S.uRef) (S.gain (S.resNorm u)) (S.gain resBound)
      (S.err_le_gain_res u hDom)
      (S.gain_mono (S.resNorm u) resBound hRes)
  let hZeroExact : resBound = O.zero → u = S.uRef :=
    fun hZero =>
      let hLeZero : O.le (S.dist u S.uRef) O.zero :=
        Eq.mp
          (congrArg (O.le (S.dist u S.uRef)) (Eq.trans (congrArg S.gain hZero) S.gain_zero))
          hUpper
      (S.dist_metric.2.1 u S.uRef).mp
        (O.le_antisymm (S.dist u S.uRef) O.zero hLeZero hNonneg)
  ⟨hNonneg, ⟨hUpper, hZeroExact⟩⟩

/-- 反例：无单射条件时，残差为零不能推出解唯一。 -/
theorem zero_residual_nonunique_counterexample :
    ∃ (R : Int → Int) (u uStar : Int),
      R u = 0 ∧ R uStar = 0 ∧ u ≠ uStar :=
  ⟨fun x => x * (x + -1), 0, 1, ⟨by decide, ⟨by decide, by decide⟩⟩⟩

/-- 多态结构：参数化索引族上的一致逆稳定增益控制（去网格化纯泛函赋距结构）。 -/
structure UniformFamilyConvergenceSpec (Idx : Type w) (V : Type v) (O : OrderedValueDomain V) where
  err : Idx → V
  res : Idx → V
  resBound : Idx → V
  unifGain : V → V
  gain_zero : unifGain O.zero = O.zero
  gain_mono : ∀ (a : V) (b : V), O.le a b → O.le (unifGain a) (unifGain b)
  res_le_bound : ∀ (k : Idx), O.le (res k) (resBound k)
  unif_stab : ∀ (k : Idx), O.le (err k) (unifGain (res k))

/-- 非空见证：UniformFamilyConvergenceSpec 结构存在从零严格递增残差与加倍单调增益的可满足实例。 -/
theorem uniformFamilyConvergenceSpec_nonempty :
    Nonempty (UniformFamilyConvergenceSpec Nat Int intOrderedValueDomain) :=
  ⟨{
    err := fun k => Int.ofNat k
    res := fun k => Int.ofNat k
    resBound := fun k => Int.ofNat (k + 1)
    unifGain := fun v => v + v
    gain_zero := rfl
    gain_mono := fun _ _ h => by omega
    res_le_bound := fun k => Int.ofNat_le.mpr (Nat.le_succ k)
    unif_stab := fun k => by
      have hk : (0 : Int) ≤ Int.ofNat k := Int.natCast_nonneg k
      omega
  }⟩

/-- 定理：跨索引族一致单调保零逆稳定配合残差界，推出全域一致误差界，且在残差界归零时由保零增益导出误差受零元控制。 -/
theorem uniform_family_error_bound
    (Idx : Type w) (V : Type v) (O : OrderedValueDomain V)
    (U : UniformFamilyConvergenceSpec Idx V O) (k : Idx) :
    O.le (U.err k) (U.unifGain (U.resBound k)) ∧
    (U.resBound k = O.zero → O.le (U.err k) O.zero) :=
  let hBound : O.le (U.err k) (U.unifGain (U.resBound k)) :=
    O.le_trans (U.err k) (U.unifGain (U.res k)) (U.unifGain (U.resBound k))
      (U.unif_stab k) (U.gain_mono (U.res k) (U.resBound k) (U.res_le_bound k))
  ⟨hBound, fun hZero =>
    Eq.mp
      (congrArg (fun t => O.le (U.err k) t) (Eq.trans (congrArg U.unifGain hZero) U.gain_zero))
      hBound⟩

/-- 定理：当指标化逆稳定族的逐项增益受统一单调保零函数支配时，构造性导出索引族一致收敛规格并给出全域一致误差上界。 -/
theorem uniform_inverse_family_error_bound
    (Idx : Type w) (α : Type u) (V : Type v) (O : OrderedValueDomain V)
    (family : Idx → InverseStability α V O)
    (sol : Idx → α) (resBound : Idx → V) (unifGain : V → V)
    (hGainZero : unifGain O.zero = O.zero)
    (hUnifMono : ∀ (a : V) (b : V), O.le a b → O.le (unifGain a) (unifGain b))
    (hDom : ∀ (k : Idx), (family k).dom (sol k))
    (hRes : ∀ (k : Idx), O.le ((family k).resNorm (sol k)) (resBound k))
    (hGainDom : ∀ (k : Idx) (r : V), O.le ((family k).gain r) (unifGain r))
    (k : Idx) :
    ∃ (U : UniformFamilyConvergenceSpec Idx V O),
      U.err k = (family k).dist (sol k) (family k).uRef ∧
      O.le (U.err k) (U.unifGain (resBound k)) :=
  let U : UniformFamilyConvergenceSpec Idx V O := {
    err := fun j => (family j).dist (sol j) (family j).uRef
    res := fun j => (family j).resNorm (sol j)
    resBound := resBound
    unifGain := unifGain
    gain_zero := hGainZero
    gain_mono := hUnifMono
    res_le_bound := hRes
    unif_stab := fun j =>
      O.le_trans ((family j).dist (sol j) (family j).uRef)
        ((family j).gain ((family j).resNorm (sol j)))
        (unifGain ((family j).resNorm (sol j)))
        ((family j).err_le_gain_res (sol j) (hDom j))
        (hGainDom j ((family j).resNorm (sol j)))
  }
  ⟨U, ⟨rfl, (uniform_family_error_bound Idx V O U k).1⟩⟩

/-- 无穷域构造性反例：无穷论域上的逐点收敛量词次序不蕴含一致收敛量词次序。 -/
theorem pointwise_not_uniform_quantifier_order :
    ∃ (Close : Nat → Nat → Prop),
      (∀ (x : Nat), ∃ (N : Nat), ∀ (n : Nat), N ≤ n → Close x n) ∧
      ¬ (∃ (N : Nat), ∀ (x : Nat), ∀ (n : Nat), N ≤ n → Close x n) :=
  ⟨fun x n => x ≤ n,
   ⟨fun x => ⟨x, fun _ hNn => hNn⟩,
    fun ⟨N, hUnif⟩ => nat_succ_not_le_self N (hUnif (Nat.succ N) N (Nat.le_refl N))⟩⟩

/-- 无穷索引族构造性反例：逐项逆稳定但增益随索引发散时，残差趋零不蕴含误差趋零。 -/
theorem per_index_bound_not_uniform_family_convergence :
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

/-- 纯泛函代数定理：一致值逼近近似泛函在两点满足双侧误差界 ε 时，两点增量误差精确分解为两点值误差之差，并严格受双侧 2ε 余项界控制（不蕴涵一阶差分斜率收敛）。 -/
theorem uniform_value_approx_two_point_diff_bound
    (X : Type u) (R : Type v) (OD : OrderedIntegralDomain R)
    (fTrue : X → R) (fApprox : X → R) (eps : R) (x1 : X) (x2 : X)
    (hLow1 : OD.ord.le (OD.domain.neg eps) (OD.domain.add (fApprox x1) (OD.domain.neg (fTrue x1))))
    (hHigh1 : OD.ord.le (OD.domain.add (fApprox x1) (OD.domain.neg (fTrue x1))) eps)
    (hLow2 : OD.ord.le (OD.domain.neg eps) (OD.domain.add (fApprox x2) (OD.domain.neg (fTrue x2))))
    (hHigh2 : OD.ord.le (OD.domain.add (fApprox x2) (OD.domain.neg (fTrue x2))) eps) :
    OD.domain.add
      (OD.domain.add (fApprox x2) (OD.domain.neg (fApprox x1)))
      (OD.domain.neg (OD.domain.add (fTrue x2) (OD.domain.neg (fTrue x1)))) =
    OD.domain.add
      (OD.domain.add (fApprox x2) (OD.domain.neg (fTrue x2)))
      (OD.domain.neg (OD.domain.add (fApprox x1) (OD.domain.neg (fTrue x1)))) ∧
    OD.ord.le
      (OD.domain.neg (OD.domain.add eps eps))
      (OD.domain.add
        (OD.domain.add (fApprox x2) (OD.domain.neg (fApprox x1)))
        (OD.domain.neg (OD.domain.add (fTrue x2) (OD.domain.neg (fTrue x1))))) ∧
    OD.ord.le
      (OD.domain.add
        (OD.domain.add (fApprox x2) (OD.domain.neg (fApprox x1)))
        (OD.domain.neg (OD.domain.add (fTrue x2) (OD.domain.neg (fTrue x1)))))
      (OD.domain.add eps eps) :=
  let D := OD.domain
  let A := integralDomainToGroup R D
  let e1 := D.add (fApprox x1) (D.neg (fTrue x1))
  let e2 := D.add (fApprox x2) (D.neg (fTrue x2))
  let hNegTrue : D.neg (D.add (fTrue x2) (D.neg (fTrue x1))) = D.add (D.neg (fTrue x2)) (D.neg (D.neg (fTrue x1))) :=
    group_neg_add_distrib R A (fTrue x2) (D.neg (fTrue x1))
  let hNegE1 : D.neg e1 = D.add (D.neg (fApprox x1)) (D.neg (D.neg (fTrue x1))) :=
    group_neg_add_distrib R A (fApprox x1) (D.neg (fTrue x1))
  let hId :
      D.add (D.add (fApprox x2) (D.neg (fApprox x1))) (D.neg (D.add (fTrue x2) (D.neg (fTrue x1)))) =
      D.add e2 (D.neg e1) :=
    Eq.trans
      (congrArg (fun t => D.add (D.add (fApprox x2) (D.neg (fApprox x1))) t) hNegTrue)
      (Eq.trans
        (group_four_rearrange R A (fApprox x2) (D.neg (fApprox x1)) (D.neg (fTrue x2)) (D.neg (D.neg (fTrue x1))))
        (Eq.trans
          (congrArg (fun t => D.add t (D.add (fApprox x2) (D.neg (D.neg (fTrue x1))))) (D.add_comm (D.neg (fTrue x2)) (D.neg (fApprox x1))))
          (Eq.trans
            (group_four_rearrange R A (D.neg (fApprox x1)) (D.neg (fTrue x2)) (fApprox x2) (D.neg (D.neg (fTrue x1))))
            (Eq.trans
              (congrArg (fun t => D.add t (D.add (D.neg (fApprox x1)) (D.neg (D.neg (fTrue x1))))) (D.add_comm (fApprox x2) (D.neg (fTrue x2))))
              (Eq.trans
                (congrArg (fun t => D.add t (D.add (D.neg (fApprox x1)) (D.neg (D.neg (fTrue x1))))) (D.add_comm (D.neg (fTrue x2)) (fApprox x2)))
                (congrArg (fun t => D.add e2 t) (Eq.symm hNegE1)))))))
  let hNegLow1 : OD.ord.le (D.neg eps) (D.neg e1) := oid_neg_le_neg_of_le R OD e1 eps hHigh1
  let hNegHigh1 : OD.ord.le (D.neg e1) eps :=
    Eq.mp
      (congrArg (fun t => OD.ord.le (D.neg e1) t) (group_neg_neg R A eps))
      (oid_neg_le_neg_of_le R OD (D.neg eps) e1 hLow1)
  let hLowSum : OD.ord.le (D.neg (D.add eps eps)) (D.add e2 (D.neg e1)) :=
    Eq.mp
      (congrArg (fun t => OD.ord.le t (D.add e2 (D.neg e1))) (Eq.symm (group_neg_add_distrib R A eps eps)))
      (OD.ord.le_trans (D.add (D.neg eps) (D.neg eps)) (D.add e2 (D.neg eps)) (D.add e2 (D.neg e1))
        (oid_add_le_add_right R OD (D.neg eps) e2 (D.neg eps) hLow2)
        (oid_add_le_add_left R OD (D.neg eps) (D.neg e1) e2 hNegLow1))
  let hHighSum : OD.ord.le (D.add e2 (D.neg e1)) (D.add eps eps) :=
    OD.ord.le_trans (D.add e2 (D.neg e1)) (D.add eps (D.neg e1)) (D.add eps eps)
      (oid_add_le_add_right R OD e2 eps (D.neg e1) hHigh2)
      (oid_add_le_add_left R OD (D.neg e1) eps eps hNegHigh1)
  ⟨hId,
   ⟨Eq.mp (congrArg (fun t => OD.ord.le (D.neg (D.add eps eps)) t) (Eq.symm hId)) hLowSum,
    Eq.mp (congrArg (fun t => OD.ord.le t (D.add eps eps)) (Eq.symm hId)) hHighSum⟩⟩

-- =====================================================================
-- 理性力学、外通量收支、奇异面跳跃、开放端口本构闭合与代表体元尺度分离假设
-- =====================================================================

-- 理性力学开放端口：无本构控制体广延量收支、奇异面跳跃与惯性标架解耦（严禁早绑状态本构、熵、耗散、多相或工况约化）

/-- 可选建模假设载体：正体积有限控制区域（真实绑定抽象点集与非空点见证，零孤立死字段）。 -/
structure PositiveVolumeRegion (Pt : Type u) (V : Type v) (O : OrderedValueDomain V) where
  inRegion : AbstractRegion Pt
  samplePt : Pt
  sample_in : inRegion samplePt
  volOf : AbstractRegion Pt → V
  vmin : V
  vmin_pos : O.lt O.zero vmin
  vol_ge_vmin : O.le vmin (volOf inRegion)

/-- 非空见证：PositiveVolumeRegion 结构存在有限可满足实例。 -/
theorem positiveVolumeRegion_nonempty :
    Nonempty (PositiveVolumeRegion Int Int intOrderedValueDomain) :=
  ⟨{
    inRegion := fun x => (0 : Int) < x
    samplePt := 1
    sample_in := by decide
    volOf := fun _ => 2
    vmin := 1
    vmin_pos := by decide
    vol_ge_vmin := by decide
  }⟩

/-- 定理：正体积有限控制区域的体积严格不等于零元。 -/
theorem positiveVolumeRegion_vol_ne_zero
    (Pt : Type u) (V : Type v) (O : OrderedValueDomain V)
    (R : PositiveVolumeRegion Pt V O) :
    R.volOf R.inRegion ≠ O.zero :=
  fun hZero =>
    O.lt_not_le O.zero O.zero
      (Eq.mp (congrArg (fun t => O.lt O.zero t) hZero)
        (O.lt_of_lt_of_le O.zero R.vmin (R.volOf R.inRegion) R.vmin_pos R.vol_ge_vmin))
      (O.le_refl O.zero)

/-- 可选建模假设载体：不交正体积子域剖分广延量可加、外边界与体积源项开放端口及内界面单值反对称通量配对假设（适用连续介质子域积分收支与间断 Galerkin 单元界面弱形式配对，零伽利略依赖）。 -/
structure PartitionedAdditiveBalanceHyp
    (Pt : Type u) (V : Type v) (O : OrderedValueDomain V)
    (G : Type w) (A : AdditiveCancelGroup G) where
  reg1 : PositiveVolumeRegion Pt V O
  reg2 : PositiveVolumeRegion Pt V O
  disjoint_regs : Disjoint Pt reg1.inRegion reg2.inRegion
  extOf : AbstractRegion Pt → G
  extSupply1 : G
  extSupply2 : G
  ifaceFlux : G
  bal1 : G
  bal2 : G
  additive : extOf (DisjointUnion Pt reg1.inRegion reg2.inRegion) = A.add (extOf reg1.inRegion) (extOf reg2.inRegion)
  bal1_def : bal1 = A.add (A.add (extOf reg1.inRegion) extSupply1) ifaceFlux
  bal2_def : bal2 = A.add (A.add (extOf reg2.inRegion) extSupply2) (A.neg ifaceFlux)

/-- 非空见证：PartitionedAdditiveBalanceHyp 结构存在含非零广延量（3 与 5，并域 8）、非零外源端口与内界面通量的有限可满足实例。 -/
theorem partitionedAdditiveBalanceHyp_nonempty :
    Nonempty (PartitionedAdditiveBalanceHyp Bool Int intOrderedValueDomain Int intAdditiveCancelGroup) :=
  ⟨{
    reg1 := {
      inRegion := fun b => b = true
      samplePt := true
      sample_in := rfl
      volOf := fun _ => 2
      vmin := 1
      vmin_pos := by decide
      vol_ge_vmin := by decide
    }
    reg2 := {
      inRegion := fun b => b = false
      samplePt := false
      sample_in := rfl
      volOf := fun _ => 2
      vmin := 1
      vmin_pos := by decide
      vol_ge_vmin := by decide
    }
    disjoint_regs := fun _ h1 h2 => (by decide : true ≠ false) (Eq.trans (Eq.symm h1) h2)
    extOf := fun R =>
      @ite _ (R true) (Classical.propDecidable (R true)) 3 0 +
      @ite _ (R false) (Classical.propDecidable (R false)) 5 0
    extSupply1 := 2
    extSupply2 := -2
    ifaceFlux := 1
    bal1 := 6
    bal2 := 2
    additive := by dsimp [DisjointUnion, intAdditiveCancelGroup]; simp
    bal1_def := by dsimp [intAdditiveCancelGroup]; simp
    bal2_def := by dsimp [intAdditiveCancelGroup]; simp
  }⟩

/-- 定理：合并相邻不交正体积子域时，两正体积子域代表点严格相异、各自体积均非零，且内界面单值反对称通量精确抵消，合并净收支等于并域广延量与两子域外边界及源项端口之和（无需伽利略假设）。 -/
theorem adjacent_control_volume_flux_cancels
    (Pt : Type u) (V : Type v) (O : OrderedValueDomain V)
    (G : Type w) (A : AdditiveCancelGroup G)
    (H : PartitionedAdditiveBalanceHyp Pt V O G A) :
    H.reg1.samplePt ≠ H.reg2.samplePt ∧
    H.reg1.volOf H.reg1.inRegion ≠ O.zero ∧
    H.reg2.volOf H.reg2.inRegion ≠ O.zero ∧
    A.add H.bal1 H.bal2 =
      A.add (H.extOf (DisjointUnion Pt H.reg1.inRegion H.reg2.inRegion))
        (A.add H.extSupply1 H.extSupply2) :=
  let e1 := H.extOf H.reg1.inRegion
  let e2 := H.extOf H.reg2.inRegion
  let s1 := H.extSupply1
  let s2 := H.extSupply2
  let hCancel : A.add H.bal1 H.bal2 = A.add (A.add e1 s1) (A.add e2 s2) :=
    Eq.trans
      (congrArg (fun t => A.add t H.bal2) H.bal1_def)
      (Eq.trans
        (congrArg (fun t => A.add (A.add (A.add e1 s1) H.ifaceFlux) t) H.bal2_def)
        (antisymmetric_pair_sum_cancels G A (A.add e1 s1) (A.add e2 s2) H.ifaceFlux))
  let hRearr : A.add (A.add e1 s1) (A.add e2 s2) = A.add (A.add e1 e2) (A.add s1 s2) :=
    Eq.trans (group_four_rearrange G A e1 s1 e2 s2)
      (Eq.trans
        (congrArg (fun t => A.add t (A.add e1 s2)) (A.add_comm e2 s1))
        (group_four_rearrange G A s1 e2 e1 s2))
  ⟨fun hEq => H.disjoint_regs H.reg1.samplePt H.reg1.sample_in
     (Eq.mp (congrArg H.reg2.inRegion (Eq.symm hEq)) H.reg2.sample_in),
   ⟨positiveVolumeRegion_vol_ne_zero Pt V O H.reg1,
    ⟨positiveVolumeRegion_vol_ne_zero Pt V O H.reg2,
     Eq.trans hCancel
       (Eq.trans hRearr
         (congrArg (fun t => A.add t (A.add s1 s2)) (Eq.symm H.additive)))⟩⟩⟩

/-- 定理：两不交正体积控制体在公共奇异面携带任意双侧通量 f1、f2 时，两控制体代表点相异且体积非零，合并净平衡等于并域广延量当且仅当界面通量跳跃 f1 + f2 为零元。 -/
theorem partitioned_jump_flux_defect_identity
    (Pt : Type u) (V : Type v) (O : OrderedValueDomain V)
    (G : Type w) (A : AdditiveCancelGroup G)
    (reg1 : PositiveVolumeRegion Pt V O)
    (reg2 : PositiveVolumeRegion Pt V O)
    (hDisj : Disjoint Pt reg1.inRegion reg2.inRegion)
    (extOf : AbstractRegion Pt → G) (f1 : G) (f2 : G)
    (hAdd : extOf (DisjointUnion Pt reg1.inRegion reg2.inRegion) = A.add (extOf reg1.inRegion) (extOf reg2.inRegion)) :
    reg1.samplePt ≠ reg2.samplePt ∧
    reg1.volOf reg1.inRegion ≠ O.zero ∧
    reg2.volOf reg2.inRegion ≠ O.zero ∧
    (A.add (A.add (extOf reg1.inRegion) f1) (A.add (extOf reg2.inRegion) f2) =
      extOf (DisjointUnion Pt reg1.inRegion reg2.inRegion) ↔ A.add f1 f2 = A.zero) :=
  let e1 := extOf reg1.inRegion
  let e2 := extOf reg2.inRegion
  let hRearr : A.add (A.add e1 f1) (A.add e2 f2) = A.add (A.add e1 e2) (A.add f1 f2) :=
    Eq.trans (group_four_rearrange G A e1 f1 e2 f2)
      (Eq.trans
        (congrArg (fun t => A.add t (A.add e1 f2)) (A.add_comm e2 f1))
        (group_four_rearrange G A f1 e2 e1 f2))
  ⟨fun hEq => hDisj reg1.samplePt reg1.sample_in (Eq.mp (congrArg reg2.inRegion (Eq.symm hEq)) reg2.sample_in),
   ⟨positiveVolumeRegion_vol_ne_zero Pt V O reg1,
    ⟨positiveVolumeRegion_vol_ne_zero Pt V O reg2,
     ⟨fun hBal =>
        let hEqSum : A.add (A.add e1 e2) (A.add f1 f2) = A.add e1 e2 :=
          Eq.trans (Eq.symm hRearr) (Eq.trans hBal hAdd)
        Eq.trans
          (Eq.symm (A.zero_add (A.add f1 f2)))
          (Eq.trans
            (congrArg (fun t => A.add t (A.add f1 f2)) (Eq.symm (group_neg_add_self G A (A.add e1 e2))))
            (Eq.trans
              (A.add_assoc (A.neg (A.add e1 e2)) (A.add e1 e2) (A.add f1 f2))
              (Eq.trans
                (congrArg (fun t => A.add (A.neg (A.add e1 e2)) t) hEqSum)
                (group_neg_add_self G A (A.add e1 e2))))),
      fun hJump =>
        Eq.trans hRearr
          (Eq.trans (congrArg (fun t => A.add (A.add e1 e2) t) hJump)
            (Eq.trans (A.add_zero (A.add e1 e2)) (Eq.symm hAdd)))⟩⟩⟩⟩

/-- 开放端口装配态射：将任意本构状态下的单值界面通量算子插入零外源不交正体积子域开放通量端口，生成满足广延量收支平衡的实例。 -/
def plugOpenFluxPort
    (Pt : Type u) (State : Type r) (V : Type v) (O : OrderedValueDomain V)
    (G : Type w) (A : AdditiveCancelGroup G)
    (reg1 : PositiveVolumeRegion Pt V O) (reg2 : PositiveVolumeRegion Pt V O)
    (hDisj : Disjoint Pt reg1.inRegion reg2.inRegion)
    (extOf : AbstractRegion Pt → G)
    (hAdd : extOf (DisjointUnion Pt reg1.inRegion reg2.inRegion) =
      A.add (extOf reg1.inRegion) (extOf reg2.inRegion))
    (fluxPort : State → G) (u : State) :
    PartitionedAdditiveBalanceHyp Pt V O G A :=
  {
    reg1 := reg1
    reg2 := reg2
    disjoint_regs := hDisj
    extOf := extOf
    extSupply1 := A.zero
    extSupply2 := A.zero
    ifaceFlux := fluxPort u
    bal1 := A.add (A.add (extOf reg1.inRegion) A.zero) (fluxPort u)
    bal2 := A.add (A.add (extOf reg2.inRegion) A.zero) (A.neg (fluxPort u))
    additive := hAdd
    bal1_def := rfl
    bal2_def := rfl
  }

/-- 定理：任意下游本构通量算子插入零外源开放通量端口后，两不交控制体采样点严格相异，且自动继承相邻子域界面通量精确对消与并域广延量守恒。 -/
theorem open_port_flux_insertion_conserves
    (Pt : Type u) (State : Type r) (V : Type v) (O : OrderedValueDomain V)
    (G : Type w) (A : AdditiveCancelGroup G)
    (reg1 : PositiveVolumeRegion Pt V O) (reg2 : PositiveVolumeRegion Pt V O)
    (hDisj : Disjoint Pt reg1.inRegion reg2.inRegion)
    (extOf : AbstractRegion Pt → G)
    (hAdd : extOf (DisjointUnion Pt reg1.inRegion reg2.inRegion) =
      A.add (extOf reg1.inRegion) (extOf reg2.inRegion))
    (fluxPort : State → G) (u : State) :
    reg1.samplePt ≠ reg2.samplePt ∧
    A.add
      (plugOpenFluxPort Pt State V O G A reg1 reg2 hDisj extOf hAdd fluxPort u).bal1
      (plugOpenFluxPort Pt State V O G A reg1 reg2 hDisj extOf hAdd fluxPort u).bal2 =
      extOf (DisjointUnion Pt reg1.inRegion reg2.inRegion) :=
  let hAdj :=
    adjacent_control_volume_flux_cancels Pt V O G A
      (plugOpenFluxPort Pt State V O G A reg1 reg2 hDisj extOf hAdd fluxPort u)
  ⟨hAdj.1,
   Eq.trans hAdj.2.2.2
     (Eq.trans
       (congrArg (fun t => A.add (extOf (DisjointUnion Pt reg1.inRegion reg2.inRegion)) t) (A.add_zero A.zero))
       (A.add_zero (extOf (DisjointUnion Pt reg1.inRegion reg2.inRegion))))⟩

/-- 可选建模假设载体（时空几何层）：无源刚性平直时空背景假设（时空度规固定为平直背景且曲率算子恒为零元，与有源动态弯曲度规构成几何直接对偶互斥）。 -/
structure SourceFreeRigidFlatSpacetimeHyp
    (Metric : Type u) (G : Type w) (A : AdditiveCancelGroup G) where
  gFlat : Metric
  gActual : Metric
  curvOp : Metric → G
  rigid_flat_metric : gActual = gFlat
  flat_zero_curv : curvOp gFlat = A.zero

/-- 非空见证：SourceFreeRigidFlatSpacetimeHyp 结构存在非零平直度规标架上的零曲率可满足实例。 -/
theorem sourceFreeRigidFlatSpacetimeHyp_nonempty :
    Nonempty (SourceFreeRigidFlatSpacetimeHyp Int Int intAdditiveCancelGroup) :=
  ⟨{
    gFlat := 1
    gActual := 1
    curvOp := fun g => g + -1
    rigid_flat_metric := rfl
    flat_zero_curv := by decide
  }⟩

/-- 条件定理：在无源刚性平直时空背景假设下，实际度规等于平直背景度规且其曲率响应恒为零元。 -/
theorem source_free_rigid_flat_spacetime_zero_curvature
    (Metric : Type u) (G : Type w) (A : AdditiveCancelGroup G)
    (H : SourceFreeRigidFlatSpacetimeHyp Metric G A) :
    H.gActual = H.gFlat ∧ H.curvOp H.gActual = A.zero :=
  ⟨H.rigid_flat_metric, Eq.trans (congrArg H.curvOp H.rigid_flat_metric) H.flat_zero_curv⟩

/-- 辅助函数：多态交换整环上的缩放内能 I(M, Q, twoE) = M * twoE - Q * Q。 -/
abbrev scaledInternalEnergy (R : Type u) (D : IntegralDomain R) (mass : R) (mom : R) (twoE : R) : R :=
  D.add (D.mul mass twoE) (D.neg (D.mul mom mom))

private theorem domain_add_interchange
    (R : Type u) (D : IntegralDomain R) (a : R) (b : R) (c : R) (d : R) :
    D.add (D.add a b) (D.add c d) = D.add (D.add a c) (D.add b d) := by
  calc
    D.add (D.add a b) (D.add c d)
        = D.add a (D.add b (D.add c d)) := D.add_assoc a b (D.add c d)
    _ = D.add a (D.add (D.add b c) d) := congrArg (fun t => D.add a t) (Eq.symm (D.add_assoc b c d))
    _ = D.add a (D.add (D.add c b) d) := congrArg (fun t => D.add a (D.add t d)) (D.add_comm b c)
    _ = D.add a (D.add c (D.add b d)) := congrArg (fun t => D.add a t) (D.add_assoc c b d)
    _ = D.add (D.add a c) (D.add b d) := Eq.symm (D.add_assoc a c (D.add b d))

private theorem domain_particle_ke_shift
    (R : Type u) (D : IntegralDomain R) (m : R) (v : R) (u : R) :
    D.mul m (D.mul (D.add v u) (D.add v u)) =
      D.add (D.add (D.mul m (D.mul v v)) (D.mul (D.add (D.mul m v) (D.mul m v)) u)) (D.mul m (D.mul u u)) := by
  have hSq :
      D.mul (D.add v u) (D.add v u) =
        D.add (D.add (D.mul v v) (D.mul (D.add v v) u)) (D.mul u u) := by
    calc
      D.mul (D.add v u) (D.add v u)
          = D.add (D.mul v (D.add v u)) (D.mul u (D.add v u)) := ring_right_distrib R D v u (D.add v u)
      _ = D.add (D.add (D.mul v v) (D.mul v u)) (D.add (D.mul u v) (D.mul u u)) := by
            rw [D.left_distrib v v u, D.left_distrib u v u]
      _ = D.add (D.add (D.mul v v) (D.mul v u)) (D.add (D.mul v u) (D.mul u u)) := by
            rw [D.mul_comm u v]
      _ = D.add (D.add (D.add (D.mul v v) (D.mul v u)) (D.mul v u)) (D.mul u u) :=
            Eq.symm (D.add_assoc (D.add (D.mul v v) (D.mul v u)) (D.mul v u) (D.mul u u))
      _ = D.add (D.add (D.mul v v) (D.add (D.mul v u) (D.mul v u))) (D.mul u u) :=
            congrArg (fun t => D.add t (D.mul u u)) (D.add_assoc (D.mul v v) (D.mul v u) (D.mul v u))
      _ = D.add (D.add (D.mul v v) (D.mul (D.add v v) u)) (D.mul u u) := by
            rw [← ring_right_distrib R D v v u]
  have hCross :
      D.mul m (D.mul (D.add v v) u) = D.mul (D.add (D.mul m v) (D.mul m v)) u := by
    calc
      D.mul m (D.mul (D.add v v) u)
          = D.mul (D.mul m (D.add v v)) u := Eq.symm (D.mul_assoc m (D.add v v) u)
      _ = D.mul (D.add (D.mul m v) (D.mul m v)) u := congrArg (fun t => D.mul t u) (D.left_distrib m v v)
  calc
    D.mul m (D.mul (D.add v u) (D.add v u))
        = D.mul m (D.add (D.add (D.mul v v) (D.mul (D.add v v) u)) (D.mul u u)) := congrArg (D.mul m) hSq
    _ = D.add (D.mul m (D.add (D.mul v v) (D.mul (D.add v v) u))) (D.mul m (D.mul u u)) :=
          D.left_distrib m _ _
    _ = D.add (D.add (D.mul m (D.mul v v)) (D.mul m (D.mul (D.add v v) u))) (D.mul m (D.mul u u)) := by
          rw [D.left_distrib m (D.mul v v) (D.mul (D.add v v) u)]
    _ = D.add (D.add (D.mul m (D.mul v v)) (D.mul (D.add (D.mul m v) (D.mul m v)) u)) (D.mul m (D.mul u u)) := by
          rw [hCross]

/-- 可选建模假设载体：多态交换整环上的双组分运动学速度平移与正质量伽利略平行轴假设（下沉挂接无源刚性平直时空背景假设，由微观速度平移导出宏观动量与倍能量变换律）。 -/
structure GalileanParallelAxisHyp
    (R : Type u) (D : IntegralDomain R) (O : OrderedValueDomain R) where
  flatBg : SourceFreeRigidFlatSpacetimeHyp R R (integralDomainToGroup R D)
  m1 : R
  m2 : R
  v1 : R
  v2 : R
  twoUint : R
  mass : R
  mom : R
  twoE : R
  shift : R
  momBoosted : R
  twoEBoosted : R
  zero_compat : O.zero = flatBg.curvOp flatBg.gFlat
  mass_pos : O.lt O.zero mass
  mass_decomp : mass = D.add m1 m2
  mom_decomp : mom = D.add (D.mul m1 v1) (D.mul m2 v2)
  energy_decomp : twoE = D.add (D.add (D.mul m1 (D.mul v1 v1)) (D.mul m2 (D.mul v2 v2))) twoUint
  mom_boost_kinematics :
    momBoosted = D.add (D.add (D.mul m1 (D.add v1 shift)) (D.mul m2 (D.add v2 shift))) (flatBg.curvOp flatBg.gActual)
  energy_boost_kinematics :
    twoEBoosted =
      D.add
        (D.add
          (D.mul m1 (D.mul (D.add v1 shift) (D.add v1 shift)))
          (D.mul m2 (D.mul (D.add v2 shift) (D.add v2 shift))))
        twoUint

/-- 非空见证：GalileanParallelAxisHyp 结构存在异速双质点系统（m1=1, v1=1; m2=1, v2=2; M=2, Q=3, 2E=5）的可满足实例。 -/
theorem galileanParallelAxisHyp_nonempty :
    Nonempty (GalileanParallelAxisHyp Int intIntegralDomain intOrderedValueDomain) :=
  ⟨{
    flatBg := {
      gFlat := 1
      gActual := 1
      curvOp := fun g => g + -1
      rigid_flat_metric := rfl
      flat_zero_curv := by decide
    }
    m1 := 1
    m2 := 1
    v1 := 1
    v2 := 2
    twoUint := 0
    mass := 2
    mom := 3
    twoE := 5
    shift := 1
    momBoosted := 5
    twoEBoosted := 13
    zero_compat := by decide
    mass_pos := by decide
    mass_decomp := by decide
    mom_decomp := by decide
    energy_decomp := by decide
    mom_boost_kinematics := by decide
    energy_boost_kinematics := by decide
  }⟩

private theorem domain_galilean_expand
    (R : Type u) (D : IntegralDomain R) (m : R) (q : R) (e2 : R) (v : R) :
    scaledInternalEnergy R D m
      (D.add q (D.mul m v))
      (D.add (D.add e2 (D.mul (D.add q q) v)) (D.mul m (D.mul v v)))
    = scaledInternalEnergy R D m q e2 := by
  let A := integralDomainToGroup R D
  let t1 := D.mul m e2
  let t2 := D.mul m (D.mul (D.add q q) v)
  let t3 := D.mul m (D.mul m (D.mul v v))
  let s1 := D.mul q q
  let s2 := D.mul (D.mul q m) v
  let s3 := D.mul (D.mul m v) (D.mul m v)
  have hLeft :
      D.mul m (D.add (D.add e2 (D.mul (D.add q q) v)) (D.mul m (D.mul v v))) =
      D.add t1 (D.add t2 t3) := by
    calc
      D.mul m (D.add (D.add e2 (D.mul (D.add q q) v)) (D.mul m (D.mul v v)))
          = D.add (D.mul m (D.add e2 (D.mul (D.add q q) v))) t3 := D.left_distrib m _ _
      _ = D.add (D.add t1 t2) t3 := congrArg (fun x => D.add x t3) (D.left_distrib m _ _)
      _ = D.add t1 (D.add t2 t3) := D.add_assoc t1 t2 t3
  have hCross : t2 = D.add s2 s2 := by
    have hqmv : D.mul m (D.mul q v) = s2 := by
      calc
        D.mul m (D.mul q v) = D.mul (D.mul m q) v := Eq.symm (D.mul_assoc m q v)
        _ = s2 := congrArg (fun x => D.mul x v) (D.mul_comm m q)
    calc
      t2 = D.mul m (D.add (D.mul q v) (D.mul q v)) := congrArg (fun x => D.mul m x) (ring_right_distrib R D q q v)
      _ = D.add (D.mul m (D.mul q v)) (D.mul m (D.mul q v)) := D.left_distrib m _ _
      _ = D.add s2 s2 := by rw [hqmv]
  have hQuad : t3 = s3 := by
    calc
      t3 = D.mul (D.mul m m) (D.mul v v) := Eq.symm (D.mul_assoc m m (D.mul v v))
      _ = D.mul (D.mul (D.mul m m) v) v := Eq.symm (D.mul_assoc (D.mul m m) v v)
      _ = D.mul (D.mul m (D.mul m v)) v := congrArg (fun x => D.mul x v) (D.mul_assoc m m v)
      _ = D.mul (D.mul (D.mul m v) m) v := congrArg (fun x => D.mul x v) (D.mul_comm m (D.mul m v))
      _ = s3 := D.mul_assoc (D.mul m v) m v
  have hRight :
      D.mul (D.add q (D.mul m v)) (D.add q (D.mul m v)) =
      D.add s1 (D.add t2 t3) := by
    have h12 : D.mul q (D.mul m v) = s2 := Eq.symm (D.mul_assoc q m v)
    have h21 : D.mul (D.mul m v) q = s2 := by
      calc
        D.mul (D.mul m v) q = D.mul q (D.mul m v) := D.mul_comm _ _
        _ = s2 := h12
    calc
      D.mul (D.add q (D.mul m v)) (D.add q (D.mul m v))
          = D.add (D.mul q (D.add q (D.mul m v))) (D.mul (D.mul m v) (D.add q (D.mul m v))) :=
            ring_right_distrib R D q (D.mul m v) (D.add q (D.mul m v))
      _ = D.add (D.add s1 (D.mul q (D.mul m v))) (D.add (D.mul (D.mul m v) q) s3) := by
            rw [D.left_distrib q q (D.mul m v), D.left_distrib (D.mul m v) q (D.mul m v)]
      _ = D.add (D.add s1 s2) (D.add s2 s3) := by rw [h12, h21]
      _ = D.add s1 (D.add s2 (D.add s2 s3)) := D.add_assoc s1 s2 (D.add s2 s3)
      _ = D.add s1 (D.add (D.add s2 s2) s3) := congrArg (fun x => D.add s1 x) (Eq.symm (D.add_assoc s2 s2 s3))
      _ = D.add s1 (D.add t2 t3) := by rw [hCross, hQuad]
  unfold scaledInternalEnergy
  rw [hLeft, hRight]
  have hNegDist : D.neg (D.add s1 (D.add t2 t3)) = D.add (D.neg s1) (D.neg (D.add t2 t3)) :=
    group_neg_add_distrib R A s1 (D.add t2 t3)
  rw [hNegDist]
  exact antisymmetric_pair_sum_cancels R A t1 (D.neg s1) (D.add t2 t3)

private theorem galilean_derive_macro_shifts
    (R : Type u) (D : IntegralDomain R) (O : OrderedValueDomain R)
    (H : GalileanParallelAxisHyp R D O) :
    H.momBoosted = D.add H.mom (D.mul H.mass H.shift) ∧
    H.twoEBoosted = D.add (D.add H.twoE (D.mul (D.add H.mom H.mom) H.shift)) (D.mul H.mass (D.mul H.shift H.shift)) := by
  have hCurvZero : H.flatBg.curvOp H.flatBg.gActual = D.zero :=
    (source_free_rigid_flat_spacetime_zero_curvature R R (integralDomainToGroup R D) H.flatBg).2
  have hMomShift : H.momBoosted = D.add H.mom (D.mul H.mass H.shift) := by
    calc
      H.momBoosted
          = D.add (D.add (D.mul H.m1 (D.add H.v1 H.shift)) (D.mul H.m2 (D.add H.v2 H.shift)))
              (H.flatBg.curvOp H.flatBg.gActual) := H.mom_boost_kinematics
      _ = D.add (D.mul H.m1 (D.add H.v1 H.shift)) (D.mul H.m2 (D.add H.v2 H.shift)) := by
            rw [hCurvZero, D.add_zero]
      _ = D.add (D.add (D.mul H.m1 H.v1) (D.mul H.m1 H.shift))
                (D.add (D.mul H.m2 H.v2) (D.mul H.m2 H.shift)) := by
            rw [D.left_distrib H.m1 H.v1 H.shift, D.left_distrib H.m2 H.v2 H.shift]
      _ = D.add (D.add (D.mul H.m1 H.v1) (D.mul H.m2 H.v2))
                (D.add (D.mul H.m1 H.shift) (D.mul H.m2 H.shift)) :=
            domain_add_interchange R D _ _ _ _
      _ = D.add H.mom (D.mul H.mass H.shift) := by
            rw [← H.mom_decomp, ← ring_right_distrib R D H.m1 H.m2 H.shift, ← H.mass_decomp]
  have hEnergyShift :
      H.twoEBoosted =
        D.add (D.add H.twoE (D.mul (D.add H.mom H.mom) H.shift)) (D.mul H.mass (D.mul H.shift H.shift)) := by
    let ke1 := D.mul H.m1 (D.mul H.v1 H.v1)
    let ke2 := D.mul H.m2 (D.mul H.v2 H.v2)
    let q1 := D.mul H.m1 H.v1
    let q2 := D.mul H.m2 H.v2
    let cr1 := D.mul (D.add q1 q1) H.shift
    let cr2 := D.mul (D.add q2 q2) H.shift
    let sh1 := D.mul H.m1 (D.mul H.shift H.shift)
    let sh2 := D.mul H.m2 (D.mul H.shift H.shift)
    have hSumKE :
        D.add (D.mul H.m1 (D.mul (D.add H.v1 H.shift) (D.add H.v1 H.shift)))
              (D.mul H.m2 (D.mul (D.add H.v2 H.shift) (D.add H.v2 H.shift))) =
        D.add (D.add (D.add ke1 ke2) (D.add cr1 cr2)) (D.add sh1 sh2) := by
      rw [domain_particle_ke_shift R D H.m1 H.v1 H.shift,
          domain_particle_ke_shift R D H.m2 H.v2 H.shift]
      calc
        D.add (D.add (D.add ke1 cr1) sh1) (D.add (D.add ke2 cr2) sh2)
            = D.add (D.add (D.add ke1 cr1) (D.add ke2 cr2)) (D.add sh1 sh2) :=
              domain_add_interchange R D (D.add ke1 cr1) sh1 (D.add ke2 cr2) sh2
        _ = D.add (D.add (D.add ke1 ke2) (D.add cr1 cr2)) (D.add sh1 sh2) :=
              congrArg (fun t => D.add t (D.add sh1 sh2)) (domain_add_interchange R D ke1 cr1 ke2 cr2)
    have hCrossEq : D.add cr1 cr2 = D.mul (D.add H.mom H.mom) H.shift := by
      calc
        D.add cr1 cr2
            = D.mul (D.add (D.add q1 q1) (D.add q2 q2)) H.shift :=
              Eq.symm (ring_right_distrib R D (D.add q1 q1) (D.add q2 q2) H.shift)
        _ = D.mul (D.add (D.add q1 q2) (D.add q1 q2)) H.shift :=
              congrArg (fun t => D.mul t H.shift) (domain_add_interchange R D q1 q1 q2 q2)
        _ = D.mul (D.add H.mom H.mom) H.shift := by rw [← H.mom_decomp]
    have hShiftSqEq : D.add sh1 sh2 = D.mul H.mass (D.mul H.shift H.shift) := by
      calc
        D.add sh1 sh2
            = D.mul (D.add H.m1 H.m2) (D.mul H.shift H.shift) :=
              Eq.symm (ring_right_distrib R D H.m1 H.m2 (D.mul H.shift H.shift))
        _ = D.mul H.mass (D.mul H.shift H.shift) := by rw [← H.mass_decomp]
    have hPushUint :
        D.add (D.add (D.add (D.add ke1 ke2) (D.add cr1 cr2)) (D.add sh1 sh2)) H.twoUint =
        D.add (D.add (D.add (D.add ke1 ke2) H.twoUint) (D.add cr1 cr2)) (D.add sh1 sh2) := by
      calc
        D.add (D.add (D.add (D.add ke1 ke2) (D.add cr1 cr2)) (D.add sh1 sh2)) H.twoUint
            = D.add (D.add (D.add ke1 ke2) (D.add cr1 cr2)) (D.add (D.add sh1 sh2) H.twoUint) :=
              D.add_assoc _ _ _
        _ = D.add (D.add (D.add ke1 ke2) (D.add cr1 cr2)) (D.add H.twoUint (D.add sh1 sh2)) :=
              congrArg (D.add _) (D.add_comm (D.add sh1 sh2) H.twoUint)
        _ = D.add (D.add (D.add (D.add ke1 ke2) (D.add cr1 cr2)) H.twoUint) (D.add sh1 sh2) :=
              Eq.symm (D.add_assoc _ H.twoUint _)
        _ = D.add (D.add (D.add ke1 ke2) (D.add (D.add cr1 cr2) H.twoUint)) (D.add sh1 sh2) :=
              congrArg (fun t => D.add t (D.add sh1 sh2)) (D.add_assoc _ _ _)
        _ = D.add (D.add (D.add ke1 ke2) (D.add H.twoUint (D.add cr1 cr2))) (D.add sh1 sh2) :=
              congrArg (fun t => D.add (D.add (D.add ke1 ke2) t) (D.add sh1 sh2)) (D.add_comm (D.add cr1 cr2) H.twoUint)
        _ = D.add (D.add (D.add (D.add ke1 ke2) H.twoUint) (D.add cr1 cr2)) (D.add sh1 sh2) :=
              congrArg (fun t => D.add t (D.add sh1 sh2)) (Eq.symm (D.add_assoc _ H.twoUint _))
    calc
      H.twoEBoosted
          = D.add (D.add (D.add (D.add ke1 ke2) (D.add cr1 cr2)) (D.add sh1 sh2)) H.twoUint := by
            rw [H.energy_boost_kinematics, hSumKE]
      _ = D.add (D.add (D.add (D.add ke1 ke2) H.twoUint) (D.add cr1 cr2)) (D.add sh1 sh2) := hPushUint
      _ = D.add (D.add H.twoE (D.mul (D.add H.mom H.mom) H.shift)) (D.mul H.mass (D.mul H.shift H.shift)) := by
            rw [← H.energy_decomp, hCrossEq, hShiftSqEq]
  exact ⟨hMomShift, hEnergyShift⟩

/-- 定理：在挂接无源刚性平直时空背景的伽利略平移假设下，背景曲率为零、质量在整环意义下非零，且缩放内能 I = M*(2E) - Q^2 严格保持不变。 -/
theorem galilean_scaled_internal_energy_invariant
    (R : Type u) (D : IntegralDomain R) (O : OrderedValueDomain R)
    (H : GalileanParallelAxisHyp R D O) :
    H.flatBg.curvOp H.flatBg.gActual = D.zero ∧
    H.mass ≠ D.zero ∧
    scaledInternalEnergy R D H.mass H.momBoosted H.twoEBoosted =
      scaledInternalEnergy R D H.mass H.mom H.twoE :=
  let hMacro := galilean_derive_macro_shifts R D O H
  ⟨(source_free_rigid_flat_spacetime_zero_curvature R R (integralDomainToGroup R D) H.flatBg).2,
   ⟨fun hM0 =>
      O.lt_not_le O.zero O.zero
        (Eq.mp (congrArg (fun t => O.lt O.zero t) (Eq.trans hM0 (Eq.symm (Eq.trans H.zero_compat H.flatBg.flat_zero_curv)))) H.mass_pos)
        (O.le_refl O.zero),
    Eq.trans
      (congrArg (fun x => scaledInternalEnergy R D H.mass x H.twoEBoosted) hMacro.1)
      (Eq.trans
        (congrArg (fun y => scaledInternalEnergy R D H.mass (D.add H.mom (D.mul H.mass H.shift)) y) hMacro.2)
        (domain_galilean_expand R D H.mass H.mom H.twoE H.shift))⟩⟩

/-- 可选建模假设载体（跨学科通用母公设）：运动奇异面通量跃度平衡假设（统摄流体间断跃度、固体应力波界面跃度与电磁界面通量跃度，显式保留界面源项端口）。 -/
structure MovingSingularSurfaceFluxJumpHyp
    (G : Type u) (A : AdditiveCancelGroup G) where
  extJump : G
  normalSweepTerm : G
  normalFluxJump : G
  surfaceSource : G
  singular_surface_balance :
    A.add normalFluxJump surfaceSource = A.add normalSweepTerm extJump

/-- 非空见证：MovingSingularSurfaceFluxJumpHyp 结构存在有限可满足实例。 -/
theorem movingSingularSurfaceFluxJumpHyp_nonempty :
    Nonempty (MovingSingularSurfaceFluxJumpHyp Int intAdditiveCancelGroup) :=
  ⟨{
    extJump := 2
    normalSweepTerm := 1
    normalFluxJump := 3
    surfaceSource := 0
    singular_surface_balance := by decide
  }⟩

/-- 条件定理：在运动奇异面通量跃度平衡假设下，无界面源时法向通量跃度等于扫掠项与广延量跃度之和，且通量跃度相对扫掠跃度之差精确等于界面源项相反数。 -/
theorem singular_surface_flux_jump_identity
    (G : Type u) (A : AdditiveCancelGroup G)
    (H : MovingSingularSurfaceFluxJumpHyp G A) :
    (H.surfaceSource = A.zero → H.normalFluxJump = A.add H.normalSweepTerm H.extJump) ∧
    A.add H.normalFluxJump (A.neg (A.add H.normalSweepTerm H.extJump)) = A.neg H.surfaceSource :=
  ⟨fun hNoSrc =>
     Eq.trans
       (Eq.symm (A.add_zero H.normalFluxJump))
       (Eq.trans (congrArg (fun t => A.add H.normalFluxJump t) (Eq.symm hNoSrc)) H.singular_surface_balance),
   group_neg_unique G A H.surfaceSource (A.add H.normalFluxJump (A.neg (A.add H.normalSweepTerm H.extJump)))
     (Eq.trans
       (A.add_comm H.surfaceSource (A.add H.normalFluxJump (A.neg (A.add H.normalSweepTerm H.extJump))))
       (Eq.trans
         (A.add_assoc H.normalFluxJump (A.neg (A.add H.normalSweepTerm H.extJump)) H.surfaceSource)
         (Eq.trans
           (congrArg (fun t => A.add H.normalFluxJump t)
             (A.add_comm (A.neg (A.add H.normalSweepTerm H.extJump)) H.surfaceSource))
           (Eq.trans
             (Eq.symm (A.add_assoc H.normalFluxJump H.surfaceSource (A.neg (A.add H.normalSweepTerm H.extJump))))
             (Eq.trans
               (congrArg (fun t => A.add t (A.neg (A.add H.normalSweepTerm H.extJump))) H.singular_surface_balance)
               (A.add_neg (A.add H.normalSweepTerm H.extJump)))))))⟩

/-- 流体特化条件定理：由跨学科运动奇异面通量跃度平衡母假设实例化一维无黏法向动量跳跃关系，若界面源为零、跨面质量通量非零且两相密度不等，则两相密度及法向压力跳跃均非零。 -/
theorem sourceless_nonzero_flux_pressure_jump
    (R : Type u) (D : IntegralDomain R) (O : OrderedValueDomain R)
    (H : MovingSingularSurfaceFluxJumpHyp R (integralDomainToGroup R D))
    (rho1 : R) (rho2 : R) (j : R) (dp : R)
    (hZeroCompat : O.zero = D.zero)
    (hRho1Pos : O.lt O.zero rho1)
    (hRho2Pos : O.lt O.zero rho2)
    (hFluxEq : H.normalFluxJump = D.mul (D.mul dp rho1) rho2)
    (hSweepZero : H.normalSweepTerm = D.zero)
    (hExtEq : H.extJump = D.mul (D.mul j j) (D.add rho1 (D.neg rho2)))
    (hNoSource : H.surfaceSource = D.zero)
    (hFlux : j ≠ D.zero)
    (hDensityDiff : D.add rho1 (D.neg rho2) ≠ D.zero) :
    rho1 ≠ D.zero ∧ rho2 ≠ D.zero ∧ dp ≠ D.zero :=
  let hJumpNoSrc : H.normalFluxJump = D.add H.normalSweepTerm H.extJump :=
    (singular_surface_flux_jump_identity R (integralDomainToGroup R D) H).1 hNoSource
  let hBalance : D.mul (D.mul dp rho1) rho2 = D.mul (D.mul j j) (D.add rho1 (D.neg rho2)) :=
    Eq.trans (Eq.symm hFluxEq)
      (Eq.trans hJumpNoSrc
        (Eq.trans (congrArg (fun t => D.add t H.extJump) hSweepZero)
          (Eq.trans (D.zero_add H.extJump) hExtEq)))
  ⟨fun hR1 =>
     O.lt_not_le O.zero O.zero
       (Eq.mp (congrArg (fun t => O.lt O.zero t) (Eq.trans hR1 (Eq.symm hZeroCompat))) hRho1Pos)
       (O.le_refl O.zero),
   ⟨fun hR2 =>
      O.lt_not_le O.zero O.zero
        (Eq.mp (congrArg (fun t => O.lt O.zero t) (Eq.trans hR2 (Eq.symm hZeroCompat))) hRho2Pos)
        (O.le_refl O.zero),
    fun hDpZero =>
      let hLhsZero : D.mul (D.mul dp rho1) rho2 = D.zero :=
        Eq.trans
          (congrArg (fun t => D.mul (D.mul t rho1) rho2) hDpZero)
          (Eq.trans (congrArg (fun t => D.mul t rho2) (D.mul_zero_left rho1)) (D.mul_zero_left rho2))
      let hRhsZero : D.mul (D.mul j j) (D.add rho1 (D.neg rho2)) = D.zero :=
        Eq.trans (Eq.symm hBalance) hLhsZero
      match D.no_zero_divisors (D.mul j j) (D.add rho1 (D.neg rho2)) hRhsZero with
      | Or.inl hJ2Zero =>
        match D.no_zero_divisors j j hJ2Zero with
        | Or.inl hJ0 => hFlux hJ0
        | Or.inr hJ0 => hFlux hJ0
      | Or.inr hDiff0 => hDensityDiff hDiff0⟩⟩

-- 理性力学单场本构端口闭合（可测状态本构单值分解、可逆零耗散宇称、半正定耗散输运与凸数学熵开放端口插入）

/-- 可选建模假设载体：单场可测状态本构单值闭合假设（同时覆盖固体应力—应变本构、流体物态方程与电磁介电本构，与耗散输运解耦并绑定控制区域）。 -/
structure MeasurableEosClosureHyp
    (Pt : Type u) (X : Type w) (Z : Type r) (Y : Type s)
    (V : Type v) (O : OrderedValueDomain V) where
  region : PositiveVolumeRegion Pt V O
  stateField : Pt → X
  obsState : X → Z
  eosRel : Z → Y → Prop
  eos_exists : ∀ (p : Pt), region.inRegion p → ∃ (y : Y), eosRel (obsState (stateField p)) y
  eos_unique : ∀ (p : Pt) (y1 : Y) (y2 : Y),
    region.inRegion p → eosRel (obsState (stateField p)) y1 → eosRel (obsState (stateField p)) y2 → y1 = y2

/-- 非空见证：MeasurableEosClosureHyp 结构存在有限可满足实例。 -/
theorem measurableEosClosureHyp_nonempty :
    Nonempty (MeasurableEosClosureHyp Int Int Int Int Int intOrderedValueDomain) :=
  ⟨{
    region := {
      inRegion := fun x => (0 : Int) < x
      samplePt := 1
      sample_in := by decide
      volOf := fun _ => 2
      vmin := 1
      vmin_pos := by decide
      vol_ge_vmin := by decide
    }
    stateField := fun x => x
    obsState := fun x => x
    eosRel := fun z y => y = z
    eos_exists := int_eos_exists_witness
    eos_unique := int_eos_unique_witness
  }⟩

/-- 定理：在可测状态本构单值闭合假设下，区域内任意两点只要可测状态相同，即存在唯一共享物态输出同时闭合两点（本构映射经由可测状态唯一分解）。 -/
theorem measurable_eos_factors_through_obs_state
    (Pt : Type u) (X : Type w) (Z : Type r) (Y : Type s)
    (V : Type v) (O : OrderedValueDomain V)
    (H : MeasurableEosClosureHyp Pt X Z Y V O)
    (p1 : Pt) (p2 : Pt)
    (hp1 : H.region.inRegion p1) (hp2 : H.region.inRegion p2)
    (hSameObs : H.obsState (H.stateField p1) = H.obsState (H.stateField p2)) :
    ∃ (y : Y),
      H.eosRel (H.obsState (H.stateField p1)) y ∧
      H.eosRel (H.obsState (H.stateField p2)) y ∧
      ∀ (y' : Y), H.eosRel (H.obsState (H.stateField p2)) y' → y' = y :=
  match H.eos_exists p1 hp1 with
  | ⟨y, hy1⟩ =>
    let hy2 : H.eosRel (H.obsState (H.stateField p2)) y :=
      Eq.mp (congrArg (fun z => H.eosRel z y) hSameObs) hy1
    ⟨y, ⟨hy1, ⟨hy2, fun y' hy2' => H.eos_unique p2 y' y hp2 hy2' hy2⟩⟩⟩

/-- 定理：在可测状态本构单值闭合假设下，物态性质谓词经由可测状态映射满足商映射拉回分解，且在控制区域内存在满足等价于全称满足。 -/
theorem measurable_eos_induces_factors_through
    (Pt : Type u) (X : Type w) (Z : Type r) (Y : Type s)
    (V : Type v) (O : OrderedValueDomain V)
    (H : MeasurableEosClosureHyp Pt X Z Y V O)
    (prop : Y → Prop) :
    FactorsThrough Pt Z (fun p => H.obsState (H.stateField p))
      (fun p => ∃ (y : Y), H.eosRel (H.obsState (H.stateField p)) y ∧ prop y) ∧
    (∀ (p : Pt), H.region.inRegion p →
      ((∃ (y : Y), H.eosRel (H.obsState (H.stateField p)) y ∧ prop y) ↔
       (∀ (y : Y), H.eosRel (H.obsState (H.stateField p)) y → prop y))) :=
  ⟨⟨fun z => ∃ (y : Y), H.eosRel z y ∧ prop y, fun _ => ⟨fun h => h, fun h => h⟩⟩,
   fun p hp =>
     ⟨fun ⟨y, hyRel, hyProp⟩ y' hy'Rel =>
        Eq.mp (congrArg prop (H.eos_unique p y y' hp hyRel hy'Rel)) hyProp,
      fun hAll =>
        match H.eos_exists p hp with
        | ⟨y, hyRel⟩ => ⟨y, ⟨hyRel, hAll y hyRel⟩⟩⟩⟩

/-- 条件定理：在可测状态本构单值闭合假设下，凡包含于有效区域内的子域均保持存在唯一单值闭合与非零控制体积，且与外部不相交区域严格隔离。 -/
theorem measurable_eos_subdomain_closure_preservation
    (Pt : Type u) (X : Type w) (Z : Type r) (Y : Type s)
    (V : Type v) (O : OrderedValueDomain V)
    (H : MeasurableEosClosureHyp Pt X Z Y V O)
    (subReg : AbstractRegion Pt) (extReg : AbstractRegion Pt)
    (hSub : Subset Pt subReg H.region.inRegion)
    (hDisjExt : Disjoint Pt H.region.inRegion extReg) :
    H.region.volOf H.region.inRegion ≠ O.zero ∧
    Disjoint Pt subReg extReg ∧
    (∀ (p : Pt), subReg p →
      ∃ (y : Y),
        H.eosRel (H.obsState (H.stateField p)) y ∧
        ∀ (y' : Y), H.eosRel (H.obsState (H.stateField p)) y' → y' = y) :=
  ⟨positiveVolumeRegion_vol_ne_zero Pt V O H.region,
   ⟨forall_domain_antitone Pt subReg H.region.inRegion (fun p => ¬ extReg p) hSub hDisjExt,
    forall_domain_antitone Pt subReg H.region.inRegion
      (fun p => ∃ (y : Y), H.eosRel (H.obsState (H.stateField p)) y ∧
        ∀ (y' : Y), H.eosRel (H.obsState (H.stateField p)) y' → y' = y)
      hSub
      (fun p hp =>
        match H.eos_exists p hp with
        | ⟨y, hy⟩ => ⟨y, ⟨hy, fun y' hy' => H.eos_unique p y' y hp hy' hy⟩⟩)⟩⟩


/-- 可选建模假设载体：半正定耗散输运算子符号假设（兼容各向同性与张量黏性、热传导与电阻率）。 -/
structure SemidefiniteTransportHyp
    (Pt : Type u) (V : Type v) (O : OrderedValueDomain V) where
  region : PositiveVolumeRegion Pt V O
  dissRate : Pt → V
  diss_nonneg : ∀ (p : Pt), region.inRegion p → O.le O.zero (dissRate p)

/-- 非空见证：SemidefiniteTransportHyp 结构存在有限可满足实例。 -/
theorem semidefiniteTransportHyp_nonempty :
    Nonempty (SemidefiniteTransportHyp Int Int intOrderedValueDomain) :=
  ⟨{
    region := {
      inRegion := fun x => (0 : Int) < x
      samplePt := 1
      sample_in := by decide
      volOf := fun _ => 2
      vmin := 1
      vmin_pos := by decide
      vol_ge_vmin := by decide
    }
    dissRate := fun _ => 1
    diss_nonneg := int_one_nonneg
  }⟩

/-- 定理：在半正定耗散输运假设下，区域内任意有限采样点列表的总耗散累加和必非负，且任意节点局部耗散受总耗散支配（总耗散为零元时各节点局部耗散必全为零元）。 -/
theorem semidefinite_transport_integrated_nonneg
    (Pt : Type u) (V : Type v) (O : OrderedValueDomain V)
    (H : SemidefiniteTransportHyp Pt V O)
    (pts : List Pt) (hPts : ∀ (p : Pt), List.Mem p pts → H.region.inRegion p) :
    O.le O.zero (sumList V O (List.map H.dissRate pts)) ∧
    (∀ (q : Pt), List.Mem q pts → O.le (H.dissRate q) (sumList V O (List.map H.dissRate pts))) ∧
    (sumList V O (List.map H.dissRate pts) = O.zero →
      ∀ (q : Pt), List.Mem q pts → H.dissRate q = O.zero) :=
  let hAllNonneg : ∀ (x : V), List.Mem x (List.map H.dissRate pts) → O.le O.zero x :=
    fun x hx =>
      match mem_list_map_inv Pt V H.dissRate x pts hx with
      | ⟨p, hpMem, hfp⟩ =>
        Eq.mp (congrArg (fun t => O.le O.zero t) hfp) (H.diss_nonneg p (hPts p hpMem))
  let hSumNonneg : O.le O.zero (sumList V O (List.map H.dissRate pts)) :=
    sumList_nonneg V O (List.map H.dissRate pts) hAllNonneg
  let hDom : ∀ (q : Pt), List.Mem q pts → O.le (H.dissRate q) (sumList V O (List.map H.dissRate pts)) :=
    fun q hq =>
      nonneg_list_sum_dominates_member V O (sumList V O (List.map H.dissRate pts))
        (List.map H.dissRate pts) hAllNonneg
        (O.le_refl (sumList V O (List.map H.dissRate pts)))
        (H.dissRate q) (mem_list_map_intro Pt V H.dissRate q pts hq)
  ⟨hSumNonneg,
   ⟨hDom,
    fun hSumZero q hq =>
      O.le_antisymm (H.dissRate q) O.zero
        (Eq.mp (congrArg (fun t => O.le (H.dissRate q) t) hSumZero) (hDom q hq))
        (H.diss_nonneg q (hPts q hq))⟩⟩

/-- 定理：在可逆上界约束（区域内局部耗散率不超零元）下，耦合半正定输运非负公理与正体积采样见证，导出控制体体积非零、采样点与节点列表耗散率逐点精确归零且积分总耗散为零元（覆盖无黏可逆流动与超弹性可逆固体）。 -/
theorem reversible_transport_zero_integrated_dissipation
    (Pt : Type u) (V : Type v) (O : OrderedValueDomain V)
    (H : SemidefiniteTransportHyp Pt V O)
    (hRev : ∀ (p : Pt), H.region.inRegion p → O.le (H.dissRate p) O.zero)
    (pts : List Pt) (hPts : ∀ (p : Pt), List.Mem p pts → H.region.inRegion p) :
    H.region.volOf H.region.inRegion ≠ O.zero ∧
    H.dissRate H.region.samplePt = O.zero ∧
    (∀ (q : Pt), List.Mem q pts → O.le O.zero (H.dissRate q) ∧ H.dissRate q = O.zero) ∧
    sumList V O (List.map H.dissRate pts) = O.zero :=
  let hPointZero : ∀ (p : Pt), H.region.inRegion p → H.dissRate p = O.zero :=
    fun p hp => O.le_antisymm (H.dissRate p) O.zero (hRev p hp) (H.diss_nonneg p hp)
  ⟨positiveVolumeRegion_vol_ne_zero Pt V O H.region,
   ⟨hPointZero H.region.samplePt H.region.sample_in,
    ⟨fun q hq => ⟨H.diss_nonneg q (hPts q hq), hPointZero q (hPts q hq)⟩,
     zero_on_region_list_sum_zero Pt Pt V O H.region.inRegion (fun _ p => H.dissRate p) (fun p => p) hPointZero pts hPts⟩⟩⟩

/-- 条件定理：在半正定耗散输运假设下，对两分项可加分解的总能量，净耗散非负导出总能量单调不增；且当第二分项降幅严格大于总耗散时，总能量单调不增与第一分项顺流严格递增并存。 -/
theorem conserved_total_dissipation_allows_subterm_recovery
    (Pt : Type u) (R : Type v) (OD : OrderedIntegralDomain R)
    (H : SemidefiniteTransportHyp Pt R OD.ord)
    (pts : List Pt) (hPts : ∀ (p : Pt), List.Mem p pts → H.region.inRegion p)
    (e1In : R) (e2In : R) (e1Out : R) (e2Out : R)
    (hBalance : OD.domain.add (OD.domain.add e1In e2In) (OD.domain.neg (OD.domain.add e1Out e2Out)) =
      sumList R OD.ord (List.map H.dissRate pts))
    (hSecondDrop : OD.ord.lt (sumList R OD.ord (List.map H.dissRate pts)) (OD.domain.add e2In (OD.domain.neg e2Out))) :
    OD.ord.le OD.ord.zero (sumList R OD.ord (List.map H.dissRate pts)) ∧
    OD.ord.le (OD.domain.add e1Out e2Out) (OD.domain.add e1In e2In) ∧
    OD.ord.lt e1In e1Out := by
  let D := OD.domain
  let A := integralDomainToGroup R D
  have hDissGe0 : OD.ord.le OD.ord.zero (sumList R OD.ord (List.map H.dissRate pts)) :=
    (semidefinite_transport_integrated_nonneg Pt R OD.ord H pts hPts).1
  have hSubGe0 : OD.ord.le OD.ord.zero (D.add (D.add e1In e2In) (D.neg (D.add e1Out e2Out))) :=
    Eq.mp (congrArg (fun t => OD.ord.le OD.ord.zero t) (Eq.symm hBalance)) hDissGe0
  have hTotNoninc : OD.ord.le (D.add e1Out e2Out) (D.add e1In e2In) :=
    oid_le_of_sub_nonneg R OD (D.add e1Out e2Out) (D.add e1In e2In) hSubGe0
  have hSplit :
      D.add (D.add e1In e2In) (D.neg (D.add e1Out e2Out)) =
      D.add (D.add e1In (D.neg e1Out)) (D.add e2In (D.neg e2Out)) := by
    have hNegDist : D.neg (D.add e1Out e2Out) = D.add (D.neg e1Out) (D.neg e2Out) :=
      group_neg_add_distrib R A e1Out e2Out
    rw [hNegDist]
    calc
      D.add (D.add e1In e2In) (D.add (D.neg e1Out) (D.neg e2Out))
          = D.add (D.add (D.neg e1Out) e2In) (D.add e1In (D.neg e2Out)) :=
            group_four_rearrange R A e1In e2In (D.neg e1Out) (D.neg e2Out)
      _ = D.add (D.add e2In (D.neg e1Out)) (D.add e1In (D.neg e2Out)) := by rw [D.add_comm (D.neg e1Out) e2In]
      _ = D.add (D.add e1In (D.neg e1Out)) (D.add e2In (D.neg e2Out)) :=
            group_four_rearrange R A e2In (D.neg e1Out) e1In (D.neg e2Out)
  have hLtSum : OD.ord.lt (D.add (D.add e1In (D.neg e1Out)) (D.add e2In (D.neg e2Out))) (D.add e2In (D.neg e2Out)) := by
    rw [← hSplit, hBalance]
    exact hSecondDrop
  have hAddNeg :
      OD.ord.lt
        (D.add (D.add (D.add e1In (D.neg e1Out)) (D.add e2In (D.neg e2Out))) (D.neg (D.add e2In (D.neg e2Out))))
        (D.add (D.add e2In (D.neg e2Out)) (D.neg (D.add e2In (D.neg e2Out)))) :=
    OD.add_lt_add_right _ _ (D.neg (D.add e2In (D.neg e2Out))) hLtSum
  have hDiffNeg : OD.ord.lt (D.add e1In (D.neg e1Out)) D.zero := by
    have hL : D.add (D.add (D.add e1In (D.neg e1Out)) (D.add e2In (D.neg e2Out))) (D.neg (D.add e2In (D.neg e2Out))) =
        D.add e1In (D.neg e1Out) := by
      rw [D.add_assoc, D.add_neg, D.add_zero]
    rw [hL, D.add_neg] at hAddNeg
    exact hAddNeg
  have hE1Lt : OD.ord.lt e1In e1Out := by
    have hStep := OD.add_lt_add_right (D.add e1In (D.neg e1Out)) D.zero e1Out hDiffNeg
    have hNegSelf : D.add (D.neg e1Out) e1Out = D.zero := group_neg_add_self R A e1Out
    have hL : D.add (D.add e1In (D.neg e1Out)) e1Out = e1In := by
      rw [D.add_assoc, hNegSelf, D.add_zero]
    rw [hL, D.zero_add] at hStep
    exact hStep
  exact ⟨hDissGe0, ⟨hTotNoninc, hE1Lt⟩⟩

/-- 纯数学与守恒定律定理：满足全视界加性库存—累积消耗守恒的系统经论域反变在前段窗口继承守恒；当系统在前段窗口安全而全视界后期时刻累积消耗击穿初始裕度时，该越界时刻必严格落在前段外且击穿安全下界，直接证否前段安全蕴涵全视界安全。 -/
theorem conserved_inventory_horizon_safety_and_prefix_nonentailment
    (Time : Type u) (V : Type v) (O : OrderedValueDomain V)
    (shortH : Time → Prop) (fullH : Time → Prop)
    (hSub : Subset Time shortH fullH)
    (initStock : V) (critStock : V)
    (stock : Time → V) (cumDrain : Time → V)
    (hCons : ∀ (t : Time), fullH t → O.add (stock t) (cumDrain t) = initStock)
    (hShortSafe : Entails Time shortH (fun t => O.le critStock (stock t)))
    (tLate : Time) (hLateIn : fullH tLate)
    (hDrainExceeds : O.lt initStock (O.add critStock (cumDrain tLate))) :
    (∀ (t : Time), shortH t → O.add (stock t) (cumDrain t) = initStock) ∧
    ¬ shortH tLate ∧
    ¬ O.le critStock (stock tLate) ∧
    ¬ Entails Time fullH (fun t => O.le critStock (stock t)) :=
  let hShortCons : ∀ (t : Time), shortH t → O.add (stock t) (cumDrain t) = initStock :=
    forall_domain_antitone Time shortH fullH (fun t => O.add (stock t) (cumDrain t) = initStock) hSub hCons
  let hFailAtLate : ¬ O.le critStock (stock tLate) :=
    fun hLe =>
      let hSumLe : O.le (O.add critStock (cumDrain tLate)) initStock :=
        Eq.mp
          (congrArg (fun t => O.le (O.add critStock (cumDrain tLate)) t) (hCons tLate hLateIn))
          (O.add_le_add_right critStock (stock tLate) (cumDrain tLate) hLe)
      O.lt_not_le initStock (O.add critStock (cumDrain tLate)) hDrainExceeds hSumLe
  let hNotInShort : ¬ shortH tLate :=
    fun hInS => hFailAtLate (hShortSafe tLate hInS)
  ⟨hShortCons,
   ⟨hNotInShort,
    ⟨hFailAtLate, fun hAll => hFailAtLate (hAll tLate hLateIn)⟩⟩⟩

/-- 可选建模假设载体：正面可测凸数学熵对与非负熵产收支耗散假设（由单步非负熵产收支平衡导出熵泛函单步不增）。 -/
structure ConvexEntropyDissipationHyp
    (X : Type u) (V : Type v) (O : OrderedValueDomain V) where
  convexEntropy : ConnectedConvexSpec X V O
  u0 : X
  u1 : X
  stepProd : V
  u0_adm : convexEntropy.inDom u0
  u1_adm : convexEntropy.inDom u1
  prod_nonneg : O.le O.zero stepProd
  entropy_balance : O.add (convexEntropy.phi u1) stepProd = convexEntropy.phi u0

/-- 非空见证：ConvexEntropyDissipationHyp 结构存在严格二次凸熵在中点组合与非负熵产收支（1 + 3 = 4）下的可满足实例。 -/
theorem convexEntropyDissipationHyp_nonempty :
    Nonempty (ConvexEntropyDissipationHyp Int Int intOrderedValueDomain) :=
  ⟨{
    convexEntropy := {
      inDom := fun x => (0 : Int) ≤ x
      mix := fun x y => (x + y) / 2
      phi := fun x => x * x
      avgVal := fun u v => (u + v) / 2
      dom_convex := fun x y hx hy => by omega
      mix_diag := fun x _ => by omega
      avg_diag := fun v => by omega
      avg_mono := fun a1 a2 b1 b2 ha hb => by dsimp [intOrderedValueDomain] at ha hb ⊢; omega
      jensen := fun x y hx hy => int_sq_midpoint_jensen x y hx hy
    }
    u0 := 2
    u1 := 1
    stepProd := 3
    u0_adm := by decide
    u1_adm := by decide
    prod_nonneg := by decide
    entropy_balance := by decide
  }⟩

/-- 定理：凸数学熵耗散假设由非负熵产收支导出新状态处于初值熵泛函子水平集，且两点凸组合熵受泛函值加权均值控制。 -/
theorem convex_entropy_step_dissipates
    (X : Type u) (V : Type v) (O : OrderedValueDomain V)
    (H : ConvexEntropyDissipationHyp X V O) :
    SublevelStep X V O H.convexEntropy.inDom H.convexEntropy.phi H.u1 H.u0 ∧
    O.le (H.convexEntropy.phi (H.convexEntropy.mix H.u0 H.u1))
      (H.convexEntropy.avgVal (H.convexEntropy.phi H.u0) (H.convexEntropy.phi H.u1)) :=
  let hStepDissip : O.le (H.convexEntropy.phi H.u1) (H.convexEntropy.phi H.u0) :=
    Eq.mp
      (congrArg (fun r => O.le (H.convexEntropy.phi H.u1) r) H.entropy_balance)
      (Eq.mp
        (congrArg (fun l => O.le l (O.add (H.convexEntropy.phi H.u1) H.stepProd)) (O.add_zero (H.convexEntropy.phi H.u1)))
        (O.add_le_add_left O.zero H.stepProd (H.convexEntropy.phi H.u1) H.prod_nonneg))
  ⟨⟨H.u0_adm, ⟨H.u1_adm, hStepDissip⟩⟩,
   H.convexEntropy.jensen H.u0 H.u1 H.u0_adm H.u1_adm⟩

/-- 联合估计：当耗散输运区域包含于两不交子域并域且在末态计算界面通量时，联合导出并域广延量守恒、全部采样点落入并域、非负积分耗散与强制桥接末态误差上界。 -/
theorem coupled_balance_transport_entropy_error_bound
    (Pt : Type u) (X : Type r) (V : Type v) (O : OrderedValueDomain V)
    (G : Type w) (A : AdditiveCancelGroup G)
    (reg1 : PositiveVolumeRegion Pt V O) (reg2 : PositiveVolumeRegion Pt V O)
    (hDisj : Disjoint Pt reg1.inRegion reg2.inRegion)
    (extOf : AbstractRegion Pt → G)
    (hAdd : extOf (DisjointUnion Pt reg1.inRegion reg2.inRegion) =
      A.add (extOf reg1.inRegion) (extOf reg2.inRegion))
    (fluxLaw : X → G)
    (hTrans : SemidefiniteTransportHyp Pt V O)
    (hTransSub : Subset Pt hTrans.region.inRegion (DisjointUnion Pt reg1.inRegion reg2.inRegion))
    (hEnt : ConvexEntropyDissipationHyp X V O)
    (hBridge : CoerciveBridge X V O)
    (pts : List Pt) (hPts : ∀ (p : Pt), List.Mem p pts → hTrans.region.inRegion p)
    (hDomEq : hBridge.dom = hEnt.convexEntropy.inDom)
    (hPhiEq : hBridge.phi = hEnt.convexEntropy.phi) :
    A.add
      (plugOpenFluxPort Pt X V O G A reg1 reg2 hDisj extOf hAdd fluxLaw hEnt.u1).bal1
      (plugOpenFluxPort Pt X V O G A reg1 reg2 hDisj extOf hAdd fluxLaw hEnt.u1).bal2 =
      extOf (DisjointUnion Pt reg1.inRegion reg2.inRegion) ∧
    O.le O.zero (sumList V O (List.map hTrans.dissRate pts)) ∧
    (∀ (q : Pt), List.Mem q pts → O.le (hTrans.dissRate q) (sumList V O (List.map hTrans.dissRate pts))) ∧
    (∀ (q : Pt), List.Mem q pts → DisjointUnion Pt reg1.inRegion reg2.inRegion q) ∧
    SublevelStep X V O hEnt.convexEntropy.inDom hEnt.convexEntropy.phi hEnt.u1 hEnt.u0 ∧
    O.le (hBridge.err hEnt.u1) (hBridge.gap (hEnt.convexEntropy.phi hEnt.u0)) :=
  let hTransRes := semidefinite_transport_integrated_nonneg Pt V O hTrans pts hPts
  let hEntRes := convex_entropy_step_dissipates X V O hEnt
  let hStepBridge : SublevelStep X V O hBridge.dom hBridge.phi hEnt.u1 hEnt.u0 :=
    ⟨Eq.mp (congrArg (fun d => d hEnt.u0) (Eq.symm hDomEq)) hEntRes.1.1,
     ⟨Eq.mp (congrArg (fun d => d hEnt.u1) (Eq.symm hDomEq)) hEntRes.1.2.1,
      Eq.mp (congrArg (fun f => O.le (f hEnt.u1) (f hEnt.u0)) (Eq.symm hPhiEq)) hEntRes.1.2.2⟩⟩
  let hErrBridge : O.le (hBridge.err hEnt.u1) (hBridge.gap (hBridge.phi hEnt.u0)) :=
    coercive_sublevel_to_error_bound X V O hBridge hEnt.u0 hEnt.u1 hStepBridge
  ⟨(open_port_flux_insertion_conserves Pt X V O G A reg1 reg2 hDisj extOf hAdd fluxLaw hEnt.u1).2,
   ⟨hTransRes.1,
    ⟨hTransRes.2.1,
     ⟨fun q hq => hTransSub q (hPts q hq),
      ⟨hEntRes.1,
       Eq.mp (congrArg (fun f => O.le (hBridge.err hEnt.u1) (hBridge.gap (f hEnt.u0))) hPhiEq) hErrBridge⟩⟩⟩⟩⟩

-- 理性力学末端多尺度代表体元窗口与受限定工况约化叶节点（严禁倒灌上游通用开放端口基础）

/-- 可选建模假设载体：正测度代表体元（REV）平均场三尺度分离假设（微观尺度 < REV 下界 ≤ 控制体体积 ≤ 宏观尺度）。 -/
structure PositiveMeasureRevHyp
    (Pt : Type u) (V : Type v) (O : OrderedValueDomain V) where
  region : PositiveVolumeRegion Pt V O
  vMicro : V
  vRev : V
  vMacro : V
  micro_pos : O.lt O.zero vMicro
  micro_lt_rev : O.lt vMicro vRev
  rev_lt_macro : O.lt vRev vMacro
  above_rev : O.le vRev (region.volOf region.inRegion)
  below_macro : O.le (region.volOf region.inRegion) vMacro

/-- 非空见证：PositiveMeasureRevHyp 结构存在满足三尺度分离的实例。 -/
theorem positiveMeasureRevHyp_nonempty :
    Nonempty (PositiveMeasureRevHyp Int Int intOrderedValueDomain) :=
  ⟨{
    region := {
      inRegion := fun x => (0 : Int) < x
      samplePt := 1
      sample_in := by decide
      volOf := fun _ => 4
      vmin := 1
      vmin_pos := by decide
      vol_ge_vmin := by decide
    }
    vMicro := 1
    vRev := 2
    vMacro := 8
    micro_pos := by decide
    micro_lt_rev := by decide
    rev_lt_macro := by decide
    above_rev := by decide
    below_macro := by decide
  }⟩

/-- 定理：显式正测度 REV 三尺度分离假设严格排除低于代表体元下界、超宏观上界或趋零的点态退化。 -/
theorem positive_rev_excludes_subscale_volume
    (Pt : Type u) (V : Type v) (O : OrderedValueDomain V)
    (H : PositiveMeasureRevHyp Pt V O) :
    O.lt H.vMicro H.vRev ∧
    O.lt H.vRev H.vMacro ∧
    ¬ O.lt (H.region.volOf H.region.inRegion) H.vRev ∧
    ¬ O.lt H.vMacro (H.region.volOf H.region.inRegion) ∧
    H.region.volOf H.region.inRegion ≠ O.zero :=
  let hRevPos : O.lt O.zero H.vRev :=
    O.lt_of_lt_of_le O.zero H.vMicro H.vRev H.micro_pos (O.le_of_lt H.vMicro H.vRev H.micro_lt_rev)
  ⟨H.micro_lt_rev,
   ⟨H.rev_lt_macro,
    ⟨fun hLt => O.lt_not_le (H.region.volOf H.region.inRegion) H.vRev hLt H.above_rev,
     ⟨fun hGt => O.lt_not_le H.vMacro (H.region.volOf H.region.inRegion) hGt H.below_macro,
      fun hZero =>
        O.lt_not_le O.zero O.zero
          (Eq.mp (congrArg (fun t => O.lt O.zero t) hZero)
            (O.lt_of_lt_of_le O.zero H.vRev (H.region.volOf H.region.inRegion) hRevPos H.above_rev))
          (O.le_refl O.zero)⟩⟩⟩⟩

/-- 可选建模假设载体：末端受限定工况约化叶节点假设（母平衡系统在区域约束残差归零前提下单向导出约化控制方程，统一覆盖等容无散、平面应变、准静态电磁等特定工况简化，严禁倒灌至上游通用收支与本构层）。 -/
structure GuardedRegimeReductionHyp
    (Sys : Type u) (Pt : Type v) (Val : Type r) (V : Type w) (O : OrderedValueDomain V) where
  region : PositiveVolumeRegion Pt V O
  parentBalance : Sys → Prop
  regimeGuard : Sys → Prop
  reducedEq : Sys → Prop
  guardOp : (Pt → Val) → Pt → V
  stateField : Sys → Pt → Val
  guard_zero_on_region :
    ∀ (s : Sys), regimeGuard s → ZeroOnRegion Pt Val V O region.inRegion guardOp (stateField s)
  sound_under_guard :
    ∀ (s : Sys), parentBalance s → regimeGuard s → reducedEq s

/-- 非空见证：GuardedRegimeReductionHyp 在二维整数状态 (u, div) 上存在母平衡 u + div·(div - 1) = 0 与无散限定 div = 0 联合方能导出约化方程 u = 0 的非平凡实例。 -/
theorem guardedRegimeReductionHyp_nonempty :
    Nonempty (GuardedRegimeReductionHyp (Int × Int) Int Int Int intOrderedValueDomain) :=
  ⟨{
    region := {
      inRegion := fun x => (0 : Int) < x
      samplePt := 1
      sample_in := by decide
      volOf := fun _ => 2
      vmin := 1
      vmin_pos := by decide
      vol_ge_vmin := by decide
    }
    parentBalance := fun s => s.1 + s.2 * (s.2 + -1) = 0
    regimeGuard := fun s => s.2 = 0
    reducedEq := fun s => s.1 = 0
    guardOp := fun f p => f p
    stateField := fun s _ => s.2
    guard_zero_on_region := fun s hs _ _ => hs
    sound_under_guard := fun s hP hG => by
      rw [hG] at hP
      omega
  }⟩

/-- 定理：当母平衡与约化限定条件同时成立时，受限定工况约化单向导出约化控制方程成立、控制体体积非零，且区域内任意有限采样点列表的约化约束残差累加和恒为零元。 -/
theorem guarded_regime_reduction_forward
    (Sys : Type u) (Pt : Type v) (Val : Type r) (V : Type w) (O : OrderedValueDomain V)
    (H : GuardedRegimeReductionHyp Sys Pt Val V O)
    (s : Sys) (hParent : H.parentBalance s) (hGuard : H.regimeGuard s)
    (pts : List Pt) (hPts : ∀ (p : Pt), List.Mem p pts → H.region.inRegion p) :
    H.reducedEq s ∧
    H.region.volOf H.region.inRegion ≠ O.zero ∧
    sumList V O (List.map (H.guardOp (H.stateField s)) pts) = O.zero :=
  ⟨H.sound_under_guard s hParent hGuard,
   ⟨positiveVolumeRegion_vol_ne_zero Pt V O H.region,
    zero_on_region_list_sum_zero Pt Val V O H.region.inRegion H.guardOp (H.stateField s)
      (H.guard_zero_on_region s hGuard) pts hPts⟩⟩

/-- 有限反例：受限定约化子模型的派生方程成立不反推真实母系统满足约化限定条件（在状态 (0, 1) 处母平衡与约化方程同时成立但约化限定条件严格违背）。 -/
theorem reduced_equation_not_proves_regime_guard_witness :
    ∃ (H : GuardedRegimeReductionHyp (Int × Int) Int Int Int intOrderedValueDomain) (s : Int × Int),
      H.parentBalance s ∧
      H.reducedEq s ∧
      ¬ H.regimeGuard s ∧
      H.guardOp (H.stateField s) H.region.samplePt ≠ intOrderedValueDomain.zero :=
  ⟨{
    region := {
      inRegion := fun x => (0 : Int) < x
      samplePt := 1
      sample_in := by decide
      volOf := fun _ => 2
      vmin := 1
      vmin_pos := by decide
      vol_ge_vmin := by decide
    }
    parentBalance := fun s => s.1 + s.2 * (s.2 + -1) = 0
    regimeGuard := fun s => s.2 = 0
    reducedEq := fun s => s.1 = 0
    guardOp := fun f p => f p
    stateField := fun s _ => s.2
    guard_zero_on_region := fun s hs _ _ => hs
    sound_under_guard := fun s hP hG => by
      rw [hG] at hP
      omega
  },
   (0, 1),
   ⟨by decide, ⟨by decide, ⟨by decide, by decide⟩⟩⟩⟩

-- =====================================================================
-- 晚绑定求积载体、只读观测通道、全局 C^0 连续参考空间、受控消融与全生命周期成本
-- =====================================================================

/-- 推论：多个检验器共享同一有损观测表征时，其全称合取仍经该映射分解且无法区分同像异质样本。 -/
theorem same_repr_multi_checker_nonseparable
    (Idx : Type w) (X : Type u) (R : Type v)
    (C : ManyToOneChannel X R) (checkers : Idx → X → Prop)
    (hEach : ∀ (i : Idx), FactorsThrough X R C.proj (checkers i)) :
    ¬ (∀ (x : X), (∀ (i : Idx), checkers i x) ↔ C.target x) :=
  many_to_one_indistinguishable X R C (fun x => ∀ (i : Idx), checkers i x)
    (factorsThrough_indexed_forall Idx X R C.proj checkers hEach)

/-- 定理：若观测通道映射满足单射性，则任意目标谓词均可经由该观测通道拉回分解（恢复可辨识性）。 -/
theorem injective_channel_restores_factors_through
    (X : Type u) (R : Type v) (proj : X → R) (target : X → Prop)
    (hInj : Injective X R proj) :
    FactorsThrough X R proj target :=
  ⟨fun r => ∃ (y : X), proj y = r ∧ target y,
   fun x =>
     ⟨fun hx => ⟨x, ⟨rfl, hx⟩⟩,
      fun ⟨y, hyEq, hyT⟩ => Eq.mp (congrArg target (hInj y x hyEq)) hyT⟩⟩

/-- 结构：零状态写回的只读观测旁路（单步演化零写回与诊断读出精确性拆分为两项独立命题约束，观测频次不改写本体演化轨迹）。 -/
structure ReadOnlyObservationChannel (State : Type u) (Obs : Type v) where
  evolve : State → State
  observe : State → Obs
  stepWithDiag : Bool → State → State × Option Obs
  state_zero_feedback :
    ∀ (emit : Bool) (s : State), (stepWithDiag emit s).1 = evolve s
  diag_readout_exact :
    ∀ (emit : Bool) (s : State), emit = true → (stepWithDiag emit s).2 = some (observe (evolve s))

/-- 非空见证：ReadOnlyObservationChannel 结构存在非恒等读出映射的可满足实例。 -/
theorem readOnlyObservationChannel_nonempty :
    Nonempty (ReadOnlyObservationChannel Int Int) :=
  ⟨{
    evolve := fun s => s + 1
    observe := fun s => 2 * s
    stepWithDiag := fun emit s => (s + 1, if emit then some (2 * (s + 1)) else none)
    state_zero_feedback := fun _ _ => rfl
    diag_readout_exact := fun emit _ hEmit => by cases hEmit; rfl
  }⟩

/-- 辅助函数：纯本体演化算子执行 n 步迭代。 -/
def iterateEvolution (State : Type u) (evolve : State → State) : Nat → State → State
  | 0, s => s
  | Nat.succ k, s => iterateEvolution State evolve k (evolve s)

/-- 辅助函数：按给定诊断发射布尔表 sched 执行只读观测旁路步进。 -/
def runDiagnosticSchedule
    (State : Type u) (Obs : Type v) (Ch : ReadOnlyObservationChannel State Obs) :
    List Bool → State → State
  | [], s => s
  | emit :: rest, s => runDiagnosticSchedule State Obs Ch rest (Ch.stepWithDiag emit s).1

/-- 经典零反作用只读观测可选建模假设：将零回灌只读通道与参考初态封装为显式通道前提（与量子投影测量反作用在同一通道上互斥）。 -/
structure ReadOnlyZeroBackactionHyp (State : Type u) (Obs : Type v) where
  channel : ReadOnlyObservationChannel State Obs
  s0 : State

/-- 非空见证：ReadOnlyZeroBackactionHyp 存在非恒等读出映射的可满足实例。 -/
theorem readOnlyZeroBackactionHyp_nonempty :
    Nonempty (ReadOnlyZeroBackactionHyp Int Int) :=
  ⟨{
    channel := {
      evolve := fun s => s + 1
      observe := fun s => 2 * s
      stepWithDiag := fun emit s => (s + 1, if emit then some (2 * (s + 1)) else none)
      state_zero_feedback := fun _ _ => rfl
      diag_readout_exact := fun emit _ hEmit => by cases hEmit; rfl
    }
    s0 := 0
  }⟩

/-- 条件定理：在零反作用只读观测通道假设下，任意诊断输出时刻表的终态严格等于同等步数的无诊断本体演化（轨迹与诊断频次完全无关）。 -/
theorem readonly_schedule_trajectory_invariance
    (State : Type u) (Obs : Type v) (H : ReadOnlyZeroBackactionHyp State Obs) :
    ∀ (sched : List Bool) (s0 : State),
      runDiagnosticSchedule State Obs H.channel sched s0 =
        iterateEvolution State H.channel.evolve sched.length s0
  | [], _ => rfl
  | emit :: rest, s0 =>
    Eq.trans
      (congrArg (fun st => runDiagnosticSchedule State Obs H.channel rest st) (H.channel.state_zero_feedback emit s0))
      (readonly_schedule_trajectory_invariance State Obs H rest (H.channel.evolve s0))

/-- 有限反例：存在一个诊断写回规则和一个初态，使两张等长的输出时刻表给出不同终态。 -/
theorem feedback_perturbation_breaks_schedule_invariance_witness :
    ∃ (stepWithFeedback : Bool → Int → Int) (s0 : Int),
      List.foldl (fun st emit => stepWithFeedback emit st) s0 [true, true] ≠
      List.foldl (fun st emit => stepWithFeedback emit st) s0 [false, false] :=
  ⟨fun emit s => if emit then s + 1 else s, 0, by decide⟩

/-- 结构：复合假设与多辅助通道观测失配及单因子受控消融包。 -/
structure HolisticAblationBundle (U : Type u) (A : Type v) (Idx : Type w) (Obs : Type r) where
  hypValid : U → Prop
  auxValid : Idx → A → Prop
  predict : U → A → Obs
  observed : Obs
  compatible : Obs → Obs → Prop
  sound : ∀ (u : U) (a : A), hypValid u → (∀ (i : Idx), auxValid i a) → compatible (predict u a) observed

private theorem bool_pair_ablation_sound
    (u : Bool) (a : Bool × Bool) (hu : u = true)
    (ha : ∀ (i : Bool), (if i then a.1 = true else a.2 = true)) :
    and u (and a.1 a.2) = true :=
  let ha1 : a.1 = true := ha true
  let ha2 : a.2 = true := ha false
  by rw [hu, ha1, ha2]; rfl

/-- 非空见证：HolisticAblationBundle 结构在双独立辅助通道 Bool × Bool 上存在可实现单因子故障隔离的可满足实例。 -/
theorem holisticAblationBundle_nonempty :
    Nonempty (HolisticAblationBundle Bool (Bool × Bool) Bool Bool) :=
  ⟨{
    hypValid := fun u => u = true
    auxValid := fun i a => if i then a.1 = true else a.2 = true
    predict := fun u a => and u (and a.1 a.2)
    observed := true
    compatible := fun p o => p = o
    sound := bool_pair_ablation_sound
  }⟩

/-- 定理：复合假设与辅助通道观测失配仅否定二者合取，不可无独立消融便单向归因于上位假设。 -/
theorem holistic_mismatch_negates_conjunction
    (U : Type u) (A : Type v) (Idx : Type w) (Obs : Type r)
    (B : HolisticAblationBundle U A Idx Obs) (u : U) (a : A)
    (hMismatch : ¬ B.compatible (B.predict u a) B.observed) :
    ¬ (B.hypValid u ∧ ∀ (i : Idx), B.auxValid i a) :=
  conjunction_contrapositive (U × A)
    (fun p => B.hypValid p.1)
    (fun p => ∀ (i : Idx), B.auxValid i p.2)
    (fun p => B.compatible (B.predict p.1 p.2) B.observed)
    (fun p hU hA => B.sound p.1 p.2 hU hA)
    (u, a)
    hMismatch

/-- 定理：在上位假设成立且其他全部辅助通道固定有效时，观测失配可单因子归因于第 k 通道失效。 -/
theorem single_factor_ablation_isolates_fault
    (U : Type u) (A : Type v) (Idx : Type w) (Obs : Type r)
    (B : HolisticAblationBundle U A Idx Obs) (u : U) (a : A) (k : Idx)
    (hHyp : B.hypValid u)
    (hOthers : ∀ (i : Idx), i ≠ k → B.auxValid i a)
    (hMismatch : ¬ B.compatible (B.predict u a) B.observed) :
    ¬ B.auxValid k a :=
  fun hK =>
    holistic_mismatch_negates_conjunction U A Idx Obs B u a hMismatch
      ⟨hHyp, fun i =>
        match Classical.em (i = k) with
        | Or.inl hEq => Eq.mp (congrArg (fun idx => B.auxValid idx a) (Eq.symm hEq)) hK
        | Or.inr hNe => hOthers i hNe⟩

/-- 结构：非空标定集与非空独立确认集严格分离（直接引用上游 Disjoint）。 -/
structure CalibrationValidationSeparation (S : Type u) where
  calSet : S → Prop
  valSet : S → Prop
  cal_nonempty : Satisfiable S calSet
  val_nonempty : Satisfiable S valSet
  strictly_disjoint : Disjoint S calSet valSet

/-- 非空见证：CalibrationValidationSeparation 结构存在有限可满足实例。 -/
theorem calibrationValidationSeparation_nonempty :
    Nonempty (CalibrationValidationSeparation Bool) :=
  ⟨{
    calSet := fun b => b = true
    valSet := fun b => b = false
    cal_nonempty := ⟨true, rfl⟩
    val_nonempty := ⟨false, rfl⟩
    strictly_disjoint := fun _ h1 h2 => (by decide : true ≠ false) (Eq.trans (Eq.symm h1) h2)
  }⟩

/-- 定理：标定与确认分离准则保证任何确认样本均不属于标定集，且同时存在与该样本严格相异的标定样本及严格在标定集外的确认样本。 -/
theorem validation_sample_not_in_calibration
    (S : Type u) (Sep : CalibrationValidationSeparation S) (x : S) (hVal : Sep.valSet x) :
    ¬ Sep.calSet x ∧
    (∃ (c : S), Sep.calSet c ∧ c ≠ x) ∧
    (∃ (v : S), Sep.valSet v ∧ ¬ Sep.calSet v) :=
  let hNotCal : ¬ Sep.calSet x := fun hCal => Sep.strictly_disjoint x hCal hVal
  let hCalEx : ∃ (c : S), Sep.calSet c ∧ c ≠ x :=
    match Sep.cal_nonempty with
    | ⟨c, hc⟩ => ⟨c, ⟨hc, fun hEq => hNotCal (Eq.mp (congrArg Sep.calSet hEq) hc)⟩⟩
  let hValEx : ∃ (v : S), Sep.valSet v ∧ ¬ Sep.calSet v :=
    match Sep.val_nonempty with
    | ⟨v, hv⟩ => ⟨v, ⟨hv, fun hvCal => Sep.strictly_disjoint v hvCal hv⟩⟩
  ⟨hNotCal, ⟨hCalEx, hValEx⟩⟩

/-- 结构：同度量标准强基线对称比较规范（相同非空任务集、相同误差达标标准）。 -/
structure SymmetricBaselineSpec (Task : Type u) where
  qualNew : Task → Prop
  qualBase : Task → Prop
  base_nonempty : Satisfiable Task qualBase
  covers_base : Subset Task qualBase qualNew

/-- 非空见证：SymmetricBaselineSpec 结构存在新方法达标集严格真超集覆盖基准达标集的可满足实例。 -/
theorem symmetricBaselineSpec_nonempty :
    Nonempty (SymmetricBaselineSpec Int) :=
  ⟨{
    qualNew := fun q => (0 : Int) ≤ q
    qualBase := fun q => (1 : Int) ≤ q ∧ q ≤ 2
    base_nonempty := ⟨1, ⟨by decide, by decide⟩⟩
    covers_base := fun _ h => Int.le_trans (by decide : (0 : Int) ≤ 1) h.1
  }⟩

/-- 定理：满足同度量标准强基线覆盖条件时，新方法在基准非空达标任务集上必然非空达标。 -/
theorem symmetric_baseline_preserves_qualification
    (Task : Type u) (B : SymmetricBaselineSpec Task) :
    Satisfiable Task B.qualNew :=
  match B.base_nonempty with
  | ⟨t0, ht0⟩ => ⟨t0, B.covers_base t0 ht0⟩

/-- 结构：含任意多项非负离线制备列表与非空同度量基准查询集的全周期摊销成本比较规范。 -/
structure AmortizedLifecycleCostSpec (Task : Type u) (V : Type v) (O : OrderedValueDomain V) where
  baseline : SymmetricBaselineSpec Task
  queries : List Task
  queries_nonempty : queries ≠ []
  queries_in_base : ∀ (q : Task), List.Mem q queries → baseline.qualBase q
  offlineCosts : List V
  onlineCost : Task → V
  baseCost : Task → V
  offline_nonneg : ∀ (c : V), List.Mem c offlineCosts → O.le O.zero c
  online_nonneg : ∀ (q : Task), List.Mem q queries → O.le O.zero (onlineCost q)
  total_advantage :
    O.le (O.add (sumList V O offlineCosts) (sumList V O (List.map onlineCost queries)))
      (sumList V O (List.map baseCost queries))

private theorem list_map_mem_nonneg
    (Task : Type u) (V : Type v) (O : OrderedValueDomain V) (f : Task → V) :
    ∀ (qs : List Task),
      (∀ (q : Task), List.Mem q qs → O.le O.zero (f q)) →
      ∀ (x : V), List.Mem x (List.map f qs) → O.le O.zero x
  | [], _, _, hMem => False.elim (nomatch hMem)
  | q :: qs, hNonneg, _, List.Mem.head _ => hNonneg q (List.Mem.head qs)
  | q :: qs, hNonneg, x, List.Mem.tail _ hTail =>
    list_map_mem_nonneg Task V O f qs (fun y hy => hNonneg y (List.Mem.tail q hy)) x hTail

/-- 非空见证：AmortizedLifecycleCostSpec 结构存在真超集达标覆盖与相异查询列表 [1, 2] 的可满足实例。 -/
theorem amortizedLifecycleCostSpec_nonempty :
    Nonempty (AmortizedLifecycleCostSpec Int Int intOrderedValueDomain) :=
  ⟨{
    baseline := {
      qualNew := fun q => (0 : Int) ≤ q
      qualBase := fun q => (1 : Int) ≤ q ∧ q ≤ 2
      base_nonempty := ⟨1, ⟨by decide, by decide⟩⟩
      covers_base := fun _ h => Int.le_trans (by decide : (0 : Int) ≤ 1) h.1
    }
    queries := [1, 2]
    queries_nonempty := fun h => nomatch h
    queries_in_base := fun q hq => by
      cases hq with
      | head => exact ⟨by decide, by decide⟩
      | tail _ h2 =>
        cases h2 with
        | head => exact ⟨by decide, by decide⟩
        | tail _ h3 => cases h3
    offlineCosts := [1, 2]
    onlineCost := fun _ => 1
    baseCost := fun _ => 3
    offline_nonneg := fun c hc => by
      cases hc with
      | head => decide
      | tail _ h2 =>
        cases h2 with
        | head => decide
        | tail _ h3 => cases h3
    online_nonneg := fun _ _ => by decide
    total_advantage := by decide
  }⟩

private theorem list_head_mem_of_ne_nil (α : Type u) :
    ∀ (xs : List α), xs ≠ [] → ∃ (x : α), List.Mem x xs
  | [], hne => False.elim (hne rfl)
  | x :: _, _ => ⟨x, List.Mem.head _⟩

/-- 定理：在非空同度量标准基准任务集上，计入全部非负离线制备列表与批量在线开销后仍不超基准总成本时，存在且全部查询均在新方法下达标，且离线总开销、各项子开销与批量在线开销均受基准总成本控制。 -/
theorem amortized_lifecycle_cost_bounds
    (Task : Type u) (V : Type v) (O : OrderedValueDomain V)
    (C : AmortizedLifecycleCostSpec Task V O) :
    (∃ (q : Task), List.Mem q C.queries ∧ C.baseline.qualNew q) ∧
    (∀ (q : Task), List.Mem q C.queries → C.baseline.qualNew q) ∧
    O.le (sumList V O C.offlineCosts) (sumList V O (List.map C.baseCost C.queries)) ∧
    O.le (sumList V O (List.map C.onlineCost C.queries)) (sumList V O (List.map C.baseCost C.queries)) ∧
    (∀ (c : V), List.Mem c C.offlineCosts → O.le c (sumList V O (List.map C.baseCost C.queries))) :=
  let hOffGe0 : O.le O.zero (sumList V O C.offlineCosts) :=
    sumList_nonneg V O C.offlineCosts C.offline_nonneg
  let hOnGe0 : O.le O.zero (sumList V O (List.map C.onlineCost C.queries)) :=
    sumList_nonneg V O (List.map C.onlineCost C.queries)
      (list_map_mem_nonneg Task V O C.onlineCost C.queries C.online_nonneg)
  let hParts :=
    nonneg_sum_dominates_parts V O
      (sumList V O C.offlineCosts)
      (sumList V O (List.map C.onlineCost C.queries))
      (sumList V O (List.map C.baseCost C.queries))
      hOffGe0 hOnGe0 C.total_advantage
  let hAllQual : ∀ (q : Task), List.Mem q C.queries → C.baseline.qualNew q :=
    fun q hq => C.baseline.covers_base q (C.queries_in_base q hq)
  let hExQual : ∃ (q : Task), List.Mem q C.queries ∧ C.baseline.qualNew q :=
    match list_head_mem_of_ne_nil Task C.queries C.queries_nonempty with
    | ⟨q0, hq0⟩ => ⟨q0, hq0, hAllQual q0 hq0⟩
  ⟨hExQual,
   ⟨hAllQual,
    ⟨hParts.1,
     ⟨hParts.2,
      nonneg_list_sum_dominates_member V O
        (sumList V O (List.map C.baseCost C.queries))
        C.offlineCosts C.offline_nonneg hParts.1⟩⟩⟩⟩

private theorem repeatAdd_pos_single_le_total
    (V : Type v) (O : OrderedValueDomain V) (c : V) (hNonneg : O.le O.zero c) :
    ∀ (n : Nat), 0 < n → O.le c (repeatAdd V O n c)
  | 0, hPos => False.elim (Nat.lt_irrefl 0 hPos)
  | k + 1, _ =>
    let hRest : O.le O.zero (repeatAdd V O k c) := repeatAdd_nonneg V O c hNonneg k
    (nonneg_sum_dominates_parts V O c (repeatAdd V O k c) (O.add c (repeatAdd V O k c))
      hNonneg hRest (O.le_refl _)).1

/-- 定理：正查询次数（0 < n）且常单次成本下的 N 次查询摊销收支平衡控制（单次在线成本、离线总开销、各项离线分项与 N 次在线总开销均不高于 N 次基准总开销）。 -/
theorem amortized_n_query_cost_bounds
    (V : Type v) (O : OrderedValueDomain V)
    (offlineCosts : List V) (n : Nat) (hPos : 0 < n) (cOn : V) (cBase : V)
    (hOff : ∀ (c : V), List.Mem c offlineCosts → O.le O.zero c)
    (hOn : O.le O.zero cOn)
    (hTotal : O.le (O.add (sumList V O offlineCosts) (repeatAdd V O n cOn)) (repeatAdd V O n cBase)) :
    O.le cOn (repeatAdd V O n cBase) ∧
    O.le (sumList V O offlineCosts) (repeatAdd V O n cBase) ∧
    O.le (repeatAdd V O n cOn) (repeatAdd V O n cBase) ∧
    (∀ (c : V), List.Mem c offlineCosts → O.le c (repeatAdd V O n cBase)) :=
  let hOffGe0 : O.le O.zero (sumList V O offlineCosts) := sumList_nonneg V O offlineCosts hOff
  let hOnGe0 : O.le O.zero (repeatAdd V O n cOn) := repeatAdd_nonneg V O cOn hOn n
  let hParts :=
    nonneg_sum_dominates_parts V O
      (sumList V O offlineCosts) (repeatAdd V O n cOn) (repeatAdd V O n cBase)
      hOffGe0 hOnGe0 hTotal
  let hSingleLe : O.le cOn (repeatAdd V O n cBase) :=
    O.le_trans cOn (repeatAdd V O n cOn) (repeatAdd V O n cBase)
      (repeatAdd_pos_single_le_total V O cOn hOn n hPos) hParts.2
  ⟨hSingleLe,
   ⟨hParts.1,
    ⟨hParts.2,
     nonneg_list_sum_dominates_member V O (repeatAdd V O n cBase) offlineCosts hOff hParts.1⟩⟩⟩

/-- 顶层综合定理：当非空查询任务集严格位于独立确认集内且满足强基线覆盖与非负全周期成本上界时，同步保证存在且全部查询零标定泄漏并在新方法下达标，且离线总和、离线各分项与在线批量总开销均不高于强基线总成本。 -/
theorem leakage_free_amortized_qualification
    (Task : Type u) (V : Type v) (O : OrderedValueDomain V)
    (Sep : CalibrationValidationSeparation Task)
    (C : AmortizedLifecycleCostSpec Task V O)
    (hHeldOut : ∀ (q : Task), List.Mem q C.queries → Sep.valSet q) :
    (∃ (q : Task), List.Mem q C.queries ∧ ¬ Sep.calSet q ∧ C.baseline.qualNew q) ∧
    (∀ (q : Task), List.Mem q C.queries → ¬ Sep.calSet q ∧ C.baseline.qualNew q) ∧
    O.le (sumList V O C.offlineCosts) (sumList V O (List.map C.baseCost C.queries)) ∧
    O.le (sumList V O (List.map C.onlineCost C.queries)) (sumList V O (List.map C.baseCost C.queries)) ∧
    (∀ (c : V), List.Mem c C.offlineCosts → O.le c (sumList V O (List.map C.baseCost C.queries))) :=
  let hCost := amortized_lifecycle_cost_bounds Task V O C
  let hAll : ∀ (q : Task), List.Mem q C.queries → ¬ Sep.calSet q ∧ C.baseline.qualNew q :=
    fun q hq => ⟨(validation_sample_not_in_calibration Task Sep q (hHeldOut q hq)).1, hCost.2.1 q hq⟩
  let hEx : ∃ (q : Task), List.Mem q C.queries ∧ ¬ Sep.calSet q ∧ C.baseline.qualNew q :=
    match hCost.1 with
    | ⟨q0, hq0, _⟩ => ⟨q0, hq0, hAll q0 hq0⟩
  ⟨hEx,
   ⟨hAll,
    ⟨hCost.2.2.1, ⟨hCost.2.2.2.1, hCost.2.2.2.2⟩⟩⟩⟩

/-- 终端综合定理：在零反作用只读观测通道假设下，通过任务初态映射与观测通道读出达标等价关系，将只读零回灌状态演化与精确观测读出同时耦合到留出确认查询列表，同步导出存在且全部确认查询在任意诊断时刻表下终态及观测读出保持不变、单步诊断读出精确、观测像满足达标谓词、零标定泄漏、新方法达标及全周期摊销成本上界。 -/
theorem readonly_heldout_amortized_qualification
    (State : Type u) (Obs : Type v) (Task : Type w) (V : Type r) (O : OrderedValueDomain V)
    (H : ReadOnlyZeroBackactionHyp State Obs)
    (taskState : Task → State)
    (sched : List Bool)
    (Sep : CalibrationValidationSeparation Task)
    (C : AmortizedLifecycleCostSpec Task V O)
    (obsQual : Obs → Prop)
    (hHeldOut : ∀ (q : Task), List.Mem q C.queries → Sep.valSet q)
    (hQualObserve : ∀ (q : Task), C.baseline.qualNew q ↔
      obsQual (H.channel.observe (iterateEvolution State H.channel.evolve sched.length (taskState q)))) :
    (∃ (q : Task), List.Mem q C.queries ∧
      runDiagnosticSchedule State Obs H.channel sched (taskState q) =
        iterateEvolution State H.channel.evolve sched.length (taskState q) ∧
      (H.channel.stepWithDiag true (taskState q)).2 =
        some (H.channel.observe (H.channel.evolve (taskState q))) ∧
      obsQual (H.channel.observe (runDiagnosticSchedule State Obs H.channel sched (taskState q))) ∧
      ¬ Sep.calSet q ∧ C.baseline.qualNew q) ∧
    (∀ (q : Task), List.Mem q C.queries →
      runDiagnosticSchedule State Obs H.channel sched (taskState q) =
        iterateEvolution State H.channel.evolve sched.length (taskState q) ∧
      (H.channel.stepWithDiag true (taskState q)).2 =
        some (H.channel.observe (H.channel.evolve (taskState q))) ∧
      obsQual (H.channel.observe (runDiagnosticSchedule State Obs H.channel sched (taskState q))) ∧
      ¬ Sep.calSet q ∧ C.baseline.qualNew q) ∧
    O.le (sumList V O C.offlineCosts) (sumList V O (List.map C.baseCost C.queries)) ∧
    O.le (sumList V O (List.map C.onlineCost C.queries)) (sumList V O (List.map C.baseCost C.queries)) ∧
    (∀ (c : V), List.Mem c C.offlineCosts → O.le c (sumList V O (List.map C.baseCost C.queries))) :=
  let hQual := leakage_free_amortized_qualification Task V O Sep C hHeldOut
  let hAll : ∀ (q : Task), List.Mem q C.queries →
      runDiagnosticSchedule State Obs H.channel sched (taskState q) =
        iterateEvolution State H.channel.evolve sched.length (taskState q) ∧
      (H.channel.stepWithDiag true (taskState q)).2 =
        some (H.channel.observe (H.channel.evolve (taskState q))) ∧
      obsQual (H.channel.observe (runDiagnosticSchedule State Obs H.channel sched (taskState q))) ∧
      ¬ Sep.calSet q ∧ C.baseline.qualNew q :=
    fun q hq =>
      let hqRes := hQual.2.1 q hq
      let hTraj : runDiagnosticSchedule State Obs H.channel sched (taskState q) =
          iterateEvolution State H.channel.evolve sched.length (taskState q) :=
        readonly_schedule_trajectory_invariance State Obs H sched (taskState q)
      let hDiag : (H.channel.stepWithDiag true (taskState q)).2 =
          some (H.channel.observe (H.channel.evolve (taskState q))) :=
        H.channel.diag_readout_exact true (taskState q) rfl
      let hObsQual : obsQual (H.channel.observe (runDiagnosticSchedule State Obs H.channel sched (taskState q))) :=
        Eq.mp (congrArg (fun st => obsQual (H.channel.observe st)) (Eq.symm hTraj))
          ((hQualObserve q).mp hqRes.2)
      ⟨hTraj, ⟨hDiag, ⟨hObsQual, hqRes⟩⟩⟩
  let hEx : ∃ (q : Task), List.Mem q C.queries ∧
      runDiagnosticSchedule State Obs H.channel sched (taskState q) =
        iterateEvolution State H.channel.evolve sched.length (taskState q) ∧
      (H.channel.stepWithDiag true (taskState q)).2 =
        some (H.channel.observe (H.channel.evolve (taskState q))) ∧
      obsQual (H.channel.observe (runDiagnosticSchedule State Obs H.channel sched (taskState q))) ∧
      ¬ Sep.calSet q ∧ C.baseline.qualNew q :=
    match hQual.1 with
    | ⟨q0, hq0, _⟩ => ⟨q0, hq0, hAll q0 hq0⟩
  ⟨hEx,
   ⟨hAll,
    ⟨hQual.2.2.1, ⟨hQual.2.2.2.1, hQual.2.2.2.2⟩⟩⟩⟩

-- =====================================================================
-- 第一性原理跨学科扩展：微分几何度规张量与泛函赋距空间分离、广义相对论与量子力学公设、
-- 跨体系未闭合边界、广义非线性规划下界证书、连续 DAE/PDE 与混沌正李雅普诺夫跨尺度放大、
-- 整数格点精确超累加、晚绑定求积载体、全局 C^0 连续参考函数空间同残差投影对照及未测系统偏差
-- =====================================================================

private theorem group_eq_of_add_neg_zero
    (G : Type u) (A : AdditiveCancelGroup G) (x : G) (y : G)
    (h : A.add x (A.neg y) = A.zero) : x = y :=
  Eq.trans
    (Eq.symm (A.add_zero x))
    (Eq.trans
      (congrArg (fun t => A.add x t) (Eq.symm (group_neg_add_self G A y)))
      (Eq.trans
        (Eq.symm (A.add_assoc x (A.neg y) y))
        (Eq.trans
          (congrArg (fun t => A.add t y) h)
          (A.zero_add y))))

/-- 微分几何多态结构：切空间上的对称双线性度规张量（显式携带向量加法与左变元可加双线性，不预设正定性，与泛函赋距空间 IsMetric 严格分离）。 -/
structure BilinearMetricTensorSpec (V : Type u) (Val : Type v) (A : AdditiveCancelGroup Val) where
  zeroVec : V
  vAdd : V → V → V
  pair : V → V → Val
  pair_symm : ∀ (x : V) (y : V), pair x y = pair y x
  pair_zero_left : ∀ (y : V), pair zeroVec y = A.zero
  pair_add_left : ∀ (x1 : V) (x2 : V) (y : V), pair (vAdd x1 x2) y = A.add (pair x1 y) (pair x2 y)

/-- 非空见证：BilinearMetricTensorSpec 在二维整数闵可夫斯基不定号度规上存在可满足实例。 -/
theorem bilinearMetricTensorSpec_nonempty :
    Nonempty (BilinearMetricTensorSpec (Int × Int) Int intAdditiveCancelGroup) :=
  ⟨{
    zeroVec := (0, 0)
    vAdd := fun u w => (u.1 + w.1, u.2 + w.2)
    pair := fun u w => u.2 * w.2 + -(u.1 * w.1)
    pair_symm := fun u w => by
      have h1 : u.2 * w.2 = w.2 * u.2 := Int.mul_comm u.2 w.2
      have h2 : u.1 * w.1 = w.1 * u.1 := Int.mul_comm u.1 w.1
      rw [h1, h2]
    pair_zero_left := fun w => by
      dsimp [intAdditiveCancelGroup]
      simp
    pair_add_left := fun x1 x2 y => by
      dsimp [intAdditiveCancelGroup]
      rw [Int.add_mul x1.2 x2.2 y.2, Int.add_mul x1.1 x2.1 y.1]
      omega
  }⟩

/-- 定理：对称双线性度规张量对右零元归零；若存在非零类光零向量满足 g(v,v)=0，则由其诱导的标量伪距必违反泛函赋距空间 IsMetric 的正定同一律。 -/
theorem indefinite_null_vector_violates_metric_identity
    (V : Type u) (Val : Type v) (A : AdditiveCancelGroup Val) (O : OrderedValueDomain Val)
    (G : BilinearMetricTensorSpec V Val A)
    (hZeroEq : A.zero = O.zero)
    (v : V) (hNonZero : v ≠ G.zeroVec) (hNull : G.pair v v = A.zero)
    (d : V → V → Val) (hDiagZero : d v G.zeroVec = G.pair v v) :
    G.pair v G.zeroVec = A.zero ∧ ¬ IsMetric V Val O d :=
  ⟨Eq.trans (G.pair_symm v G.zeroVec) (G.pair_zero_left v),
   fun hMet =>
     let hZero : d v G.zeroVec = O.zero := Eq.trans hDiagZero (Eq.trans hNull hZeroEq)
     hNonZero ((hMet.2.1 v G.zeroVec).mp hZero)⟩

/-- 广义相对论可选建模假设：动态时空度规张量经曲率算子与非零能动量源耦合响应，区别于无源平直背景度规。 -/
structure DynamicalSpacetimeMetricHyp (Metric : Type u) (Source : Type v) (G : Type w) (A : AdditiveCancelGroup G) where
  gFlat : Metric
  gCurved : Metric
  stressSource : Source
  curvOp : Metric → G
  sourceCoupling : Source → G
  flat_zero_curv : curvOp gFlat = A.zero
  einstein_coupling : curvOp gCurved = sourceCoupling stressSource
  nonzero_source : sourceCoupling stressSource ≠ A.zero

/-- 非空见证：DynamicalSpacetimeMetricHyp 存在有限可满足实例。 -/
theorem dynamicalSpacetimeMetricHyp_nonempty :
    Nonempty (DynamicalSpacetimeMetricHyp Int Int Int intAdditiveCancelGroup) :=
  ⟨{
    gFlat := 0
    gCurved := 1
    stressSource := 1
    curvOp := fun g => g
    sourceCoupling := fun s => s
    flat_zero_curv := rfl
    einstein_coupling := rfl
    nonzero_source := by decide
  }⟩

/-- 条件定理：在动态时空度规曲率响应假设下，存在非零能动量源时，时空曲率非零且度规严格偏离无源平直背景。 -/
theorem dynamical_metric_nonzero_source_departs_flat_bg
    (Metric : Type u) (Source : Type v) (G : Type w) (A : AdditiveCancelGroup G)
    (H : DynamicalSpacetimeMetricHyp Metric Source G A) :
    H.curvOp H.gCurved ≠ A.zero ∧ H.gCurved ≠ H.gFlat :=
  ⟨fun hZero => H.nonzero_source (Eq.trans (Eq.symm H.einstein_coupling) hZero),
   fun hEq =>
     H.nonzero_source
       (Eq.trans (Eq.symm H.einstein_coupling)
         (Eq.trans (congrArg H.curvOp hEq) H.flat_zero_curv))⟩

/-- 量子力学可选建模假设：演化算子驻定本征态上与非对易投影测量算子交换子非零，由非对易本征不相容性导出状态测量反作用与演化不可交换。 -/
structure QuantumProjectiveBackactionHyp (State : Type u) (G : Type v) (A : AdditiveCancelGroup G) where
  comm : OperatorCommutatorSpec State G A
  psi : State
  stationary_before_meas : comm.opA psi = psi
  noncomm_at_psi : comm.commutator psi ≠ A.zero

/-- 非空见证：QuantumProjectiveBackactionHyp 存在反射演化不动点 psi=1 与幂等截断测量投影算子非对易的可满足实例。 -/
theorem quantumProjectiveBackactionHyp_nonempty :
    Nonempty (QuantumProjectiveBackactionHyp Int Int intAdditiveCancelGroup) :=
  ⟨{
    comm := {
      opA := fun x => 2 + -x
      opB := fun x => if x ≤ 0 then x else 0
      stateDiff := fun x y => x + -y
      diff_zero_iff := fun x y => by dsimp [intAdditiveCancelGroup]; omega
      commutator := fun x =>
        (if (2 + -x) ≤ 0 then 2 + -x else 0) +
        -(2 + -(if x ≤ 0 then x else 0))
      comm_def := fun _ => rfl
    }
    psi := 1
    stationary_before_meas := by decide
    noncomm_at_psi := by decide
  }⟩

/-- 条件定理：量子非对易投影测量反作用使先演化后测量与先测量后演化终态不等，且由非对易本征不相容性导出观测后状态必偏离原驻定态。 -/
theorem quantum_projective_backaction_alters_trajectory
    (State : Type u) (G : Type v) (A : AdditiveCancelGroup G)
    (Q : QuantumProjectiveBackactionHyp State G A) :
    Q.comm.opB (Q.comm.opA Q.psi) ≠ Q.comm.opA (Q.comm.opB Q.psi) ∧ Q.comm.opB Q.psi ≠ Q.psi :=
  let hNonExch : Q.comm.opB (Q.comm.opA Q.psi) ≠ Q.comm.opA (Q.comm.opB Q.psi) :=
    nonzero_commutator_breaks_operator_exchange State G A Q.comm Q.psi Q.noncomm_at_psi
  let hDisturbs : Q.comm.opB Q.psi ≠ Q.psi :=
    fun hFix =>
      let hLHS : Q.comm.opB (Q.comm.opA Q.psi) = Q.psi :=
        Eq.trans (congrArg Q.comm.opB Q.stationary_before_meas) hFix
      let hRHS : Q.comm.opA (Q.comm.opB Q.psi) = Q.psi :=
        Eq.trans (congrArg Q.comm.opA hFix) Q.stationary_before_meas
      hNonExch (Eq.trans hLHS (Eq.symm hRHS))
  ⟨hNonExch, hDisturbs⟩

/-- 条件定理：在零反作用只读观测假设下，插入观测既保持单步演化零写回并输出精确观测像，又保持任意时刻表多步演化轨迹不变。 -/
theorem readonly_zero_backaction_preserves_schedule
    (State : Type u) (Obs : Type v)
    (H : ReadOnlyZeroBackactionHyp State Obs) (sched : List Bool) :
    (H.channel.stepWithDiag true H.s0).1 = H.channel.evolve H.s0 ∧
    (H.channel.stepWithDiag true H.s0).2 = some (H.channel.observe (H.channel.evolve H.s0)) ∧
    runDiagnosticSchedule State Obs H.channel sched H.s0 =
      iterateEvolution State H.channel.evolve sched.length H.s0 :=
  ⟨H.channel.state_zero_feedback true H.s0,
   ⟨H.channel.diag_readout_exact true H.s0 rfl,
    readonly_schedule_trajectory_invariance State Obs H sched H.s0⟩⟩

/-- 逻辑定理：跨体系未闭合统一边界开放性——若上游理论同时容纳令联合谓词为真与为假的两个模型，则该联合谓词处于语义待定开放状态。 -/
theorem cross_regime_unification_open_undetermined
    (M : Type u) (T : Theory M) (P : Predicate M)
    (mPos : M) (mNeg : M)
    (hPosT : T mPos) (hPosP : P mPos)
    (hNegT : T mNeg) (hNegNotP : ¬ P mNeg) :
    SemanticallyUndetermined M T P :=
  ⟨fun hEnt => hNegNotP (hEnt mNeg hNegT),
   fun hRef => hRef mPos hPosT hPosP⟩

/-- 参数流形与广义非线性规划结构：可行子集包含于松弛超集，借松弛超集上经核验的全局下界证书与全称量词论域反变控制可行最优性间隙。 -/
structure GlobalLowerBoundCertSpec (X : Type u) (V : Type v) (O : OrderedValueDomain V) where
  inDom : X → Prop
  inRelax : X → Prop
  obj : X → V
  lowerCert : V
  dom_sub_relax : Subset X inDom inRelax
  relax_cert_valid : ∀ (x : X), inRelax x → O.le lowerCert (obj x)

/-- 非空见证：GlobalLowerBoundCertSpec 存在二次凸函数与超集松弛全局下界证书实例。 -/
theorem globalLowerBoundCertSpec_nonempty :
    Nonempty (GlobalLowerBoundCertSpec Int Int intOrderedValueDomain) :=
  ⟨{
    inDom := fun x => (0 : Int) ≤ x
    inRelax := fun _ => (0 : Int) ≤ 1
    obj := fun x => x * x
    lowerCert := 0
    dom_sub_relax := fun _ _ => (by decide : (0 : Int) ≤ 1)
    relax_cert_valid := fun x _ => int_nonneg_sq x
  }⟩

/-- 定理：广义非线性规划经全称量词论域反变性由松弛超集下界证书自动收缩至可行子集，无需获知未知全局最优值 f*，即可对任意可行候选 u 与全局最优解 uStar 同步确立 l ≤ f(uStar) ≤ f(u) 且 l ≤ f(u)。 -/
theorem global_lower_bound_cert_bounds_optimality_gap
    (X : Type u) (V : Type v) (O : OrderedValueDomain V)
    (C : GlobalLowerBoundCertSpec X V O)
    (u : X) (uStar : X)
    (hu : C.inDom u) (huStar : C.inDom uStar)
    (hOpt : ∀ (x : X), C.inDom x → O.le (C.obj uStar) (C.obj x)) :
    O.le C.lowerCert (C.obj uStar) ∧ O.le (C.obj uStar) (C.obj u) ∧ O.le C.lowerCert (C.obj u) :=
  let hDomCert : Entails X C.inDom (fun x => O.le C.lowerCert (C.obj x)) :=
    forall_domain_antitone X C.inDom C.inRelax (fun x => O.le C.lowerCert (C.obj x))
      C.dom_sub_relax C.relax_cert_valid
  let h1 : O.le C.lowerCert (C.obj uStar) := hDomCert uStar huStar
  let h2 : O.le (C.obj uStar) (C.obj u) := hOpt u hu
  ⟨h1, ⟨h2, O.le_trans C.lowerCert (C.obj uStar) (C.obj u) h1 h2⟩⟩

/-- 定理：乘积可行域单坐标截面冻结仅构成子集包含。截面最优解支配同截面其余候选，并与全局下界证书共同夹逼联合最优值，不反推达到联合最优。 -/
theorem product_slice_freeze_suboptimal_upper_bound
    (X : Type u) (Y : Type v) (V : Type w) (O : OrderedValueDomain V)
    (C : GlobalLowerBoundCertSpec (X × Y) V O)
    (yFixed : Y) (xSlice : X) (xCand : X) (zJointStar : X × Y)
    (hSliceIn : C.inDom (xSlice, yFixed))
    (hCandSlice : C.inDom (xCand, yFixed))
    (hSliceOpt : ∀ (x : X), C.inDom (x, yFixed) → O.le (C.obj (xSlice, yFixed)) (C.obj (x, yFixed)))
    (hJointIn : C.inDom zJointStar)
    (hJointOpt : ∀ (z : X × Y), C.inDom z → O.le (C.obj zJointStar) (C.obj z)) :
    Subset (X × Y) (fun p => C.inDom p ∧ p.2 = yFixed) C.inDom ∧
    O.le C.lowerCert (C.obj zJointStar) ∧
    O.le (C.obj zJointStar) (C.obj (xSlice, yFixed)) ∧
    O.le (C.obj (xSlice, yFixed)) (C.obj (xCand, yFixed)) :=
  let hGap := global_lower_bound_cert_bounds_optimality_gap (X × Y) V O C (xSlice, yFixed) zJointStar hSliceIn hJointIn hJointOpt
  ⟨fun _ h => h.1, ⟨hGap.1, ⟨hGap.2.1, hSliceOpt xCand hCandSlice⟩⟩⟩

/-- 定理：隐式多值关系约束下沿单支选择映射图截面求得的候选目标值仅构成联合关系可行集全局最优值的次优上界，并与全局下界证书共同给出双侧夹逼界。 -/
theorem implicit_multivalued_single_branch_suboptimal_bound
    (X : Type u) (Y : Type v) (V : Type w) (O : OrderedValueDomain V)
    (inX : X → Prop) (rel : BinaryRel X Y) (sel : X → Y)
    (C : GlobalLowerBoundCertSpec (X × Y) V O)
    (hDomRel : ∀ (p : X × Y), C.inDom p ↔ (inX p.1 ∧ rel p.1 p.2))
    (hSel : ∀ (x : X), inX x → rel x (sel x))
    (xCand : X) (hCand : inX xCand)
    (zStar : X × Y) (hStarIn : C.inDom zStar)
    (hStarOpt : ∀ (z : X × Y), C.inDom z → O.le (C.obj zStar) (C.obj z)) :
    Subset (X × Y) (fun p => inX p.1 ∧ p.2 = sel p.1) C.inDom ∧
    O.le C.lowerCert (C.obj zStar) ∧
    O.le (C.obj zStar) (C.obj (xCand, sel xCand)) :=
  let hSub : Subset (X × Y) (fun p => inX p.1 ∧ p.2 = sel p.1) C.inDom :=
    fun p hp =>
      let hRelSel : rel p.1 (sel p.1) := hSel p.1 hp.1
      let hRelP2 : rel p.1 p.2 := Eq.mp (congrArg (fun y => rel p.1 y) (Eq.symm hp.2)) hRelSel
      (hDomRel p).mpr ⟨hp.1, hRelP2⟩
  let hCandIn : C.inDom (xCand, sel xCand) := hSub (xCand, sel xCand) ⟨hCand, rfl⟩
  let hGap := global_lower_bound_cert_bounds_optimality_gap (X × Y) V O C (xCand, sel xCand) zStar hCandIn hStarIn hStarOpt
  ⟨hSub, ⟨hGap.1, hGap.2.1⟩⟩

/-- 定理：乘积包络盒下界约束经论域反变单向保证耦合轨迹子集达标；当盒内角点达到该下界而耦合点存在正附加余量时，该最坏角点为乘积盒内极小点且必落在耦合轨迹外，同时强耦合候选严格高于悲观包络下界。 -/
theorem product_envelope_lower_bound_asymmetric_margin
    (X : Type u) (Y : Type v) (R : Type w) (OD : OrderedIntegralDomain R)
    (inB1 : X → Prop) (inB2 : Y → Prop) (coupled : X × Y → Prop)
    (g : X × Y → R) (delta : R) (margin : R) (zCorner : X × Y)
    (hSub : Subset (X × Y) coupled (fun p => inB1 p.1 ∧ inB2 p.2))
    (hBoxBound : Entails (X × Y) (fun p => inB1 p.1 ∧ inB2 p.2) (fun p => OD.ord.le delta (g p)))
    (hCornerInBox : inB1 zCorner.1 ∧ inB2 zCorner.2)
    (hCornerEq : g zCorner = delta)
    (hMarginPos : OD.ord.lt OD.ord.zero margin)
    (hCoupledSlack : ∀ (z : X × Y), coupled z → OD.ord.le (OD.domain.add (g zCorner) margin) (g z)) :
    Entails (X × Y) coupled (fun p => OD.ord.le delta (g p)) ∧
    ((inB1 zCorner.1 ∧ inB2 zCorner.2) ∧
      (∀ (p : X × Y), inB1 p.1 ∧ inB2 p.2 → OD.ord.le (g zCorner) (g p)) ∧
      ¬ coupled zCorner) ∧
    (∀ (z : X × Y), coupled z → OD.ord.lt delta (g z) ∧ ¬ OD.ord.le (g z) delta) :=
  let hDeltaLtPlus : OD.ord.lt delta (OD.domain.add delta margin) :=
    let hStep := OD.add_lt_add_right OD.ord.zero margin delta hMarginPos
    let hL : OD.domain.add OD.ord.zero delta = delta :=
      Eq.trans (congrArg (fun t => OD.domain.add t delta) OD.zero_eq) (OD.domain.zero_add delta)
    Eq.mp (congrArg (fun t => OD.ord.lt t (OD.domain.add delta margin)) hL)
      (Eq.mp (congrArg (fun t => OD.ord.lt (OD.domain.add OD.ord.zero delta) t) (OD.domain.add_comm margin delta)) hStep)
  let hStrictAll : ∀ (z : X × Y), coupled z → OD.ord.lt delta (g z) ∧ ¬ OD.ord.le (g z) delta :=
    fun z hz =>
      let hSlack : OD.ord.le (OD.domain.add delta margin) (g z) :=
        Eq.mp (congrArg (fun t => OD.ord.le (OD.domain.add t margin) (g z)) hCornerEq) (hCoupledSlack z hz)
      let hStrict : OD.ord.lt delta (g z) :=
        OD.ord.lt_of_lt_of_le delta (OD.domain.add delta margin) (g z) hDeltaLtPlus hSlack
      ⟨hStrict, OD.ord.lt_not_le delta (g z) hStrict⟩
  let hCornerMin : ∀ (p : X × Y), inB1 p.1 ∧ inB2 p.2 → OD.ord.le (g zCorner) (g p) :=
    fun p hp => Eq.mp (congrArg (fun t => OD.ord.le t (g p)) (Eq.symm hCornerEq)) (hBoxBound p hp)
  let hCornerOut : ¬ coupled zCorner :=
    fun hc =>
      let hNotLe : ¬ OD.ord.le (g zCorner) delta := (hStrictAll zCorner hc).2
      hNotLe (Eq.mp (congrArg (fun t => OD.ord.le t delta) (Eq.symm hCornerEq)) (OD.ord.le_refl delta))
  ⟨forall_domain_antitone (X × Y) coupled (fun p => inB1 p.1 ∧ inB2 p.2) (fun p => OD.ord.le delta (g p)) hSub hBoxBound,
   ⟨⟨hCornerInBox, ⟨hCornerMin, hCornerOut⟩⟩, hStrictAll⟩⟩

/-- 定理：串联分层规划中联合可行域必包含于上层投影，上层可行点落入空纤维即无联合可行解；当上层可行集由非负安全裕度刻画且下游匹配漂移 ε ≤ δ 时，实际工作点保留剩余裕度 δ - ε 并与匹配下层决策共同落入联合可行域，从而与全局下界证书共同夹逼联合最优值。 -/
theorem sequential_projection_feasibility_and_lossy_margin_bound
    (X : Type u) (Y : Type v) (R : Type w) (OD : OrderedIntegralDomain R)
    (F1 : X → Prop) (F2 : X → Y → Prop)
    (C : GlobalLowerBoundCertSpec (X × Y) R OD.ord)
    (hJointDom : ∀ (p : X × Y), C.inDom p ↔ (F1 p.1 ∧ F2 p.1 p.2))
    (g : X → R)
    (hF1Safe : ∀ (x : X), F1 x ↔ OD.ord.le OD.ord.zero (g x))
    (xGreedy : X) (hGreedyF1 : F1 xGreedy) (hEmptyFiber : ∀ (y : Y), ¬ F2 xGreedy y)
    (xDes : X) (xAct : X) (yAct : Y) (delta : R) (eps : R)
    (hDesMargin : OD.ord.le delta (g xDes))
    (hDrift : OD.ord.le (OD.domain.add (g xDes) (OD.domain.neg (g xAct))) eps)
    (hEpsLeDelta : OD.ord.le eps delta)
    (hActF2 : F2 xAct yAct)
    (zStar : X × Y) (hStarIn : C.inDom zStar)
    (hStarOpt : ∀ (z : X × Y), C.inDom z → OD.ord.le (C.obj zStar) (C.obj z)) :
    Subset X (fun x => ∃ (y : Y), C.inDom (x, y)) F1 ∧
    (F1 xGreedy ∧ ∀ (y : Y), ¬ C.inDom (xGreedy, y)) ∧
    OD.ord.le (OD.domain.add delta (OD.domain.neg eps)) (g xAct) ∧
    C.inDom (xAct, yAct) ∧
    OD.ord.le C.lowerCert (C.obj zStar) ∧
    OD.ord.le (C.obj zStar) (C.obj (xAct, yAct)) := by
  let D := OD.domain
  let A := integralDomainToGroup R D
  have hProj : Subset X (fun x => ∃ (y : Y), C.inDom (x, y)) F1 :=
    fun x hx => match hx with | ⟨y, hy⟩ => ((hJointDom (x, y)).mp hy).1
  have hEmpty : F1 xGreedy ∧ ∀ (y : Y), ¬ C.inDom (xGreedy, y) :=
    ⟨hGreedyF1, fun y hy => hEmptyFiber y ((hJointDom (xGreedy, y)).mp hy).2⟩
  have hNegDrift : OD.ord.le (D.neg eps) (D.neg (D.add (g xDes) (D.neg (g xAct)))) :=
    oid_neg_le_neg_of_le R OD (D.add (g xDes) (D.neg (g xAct))) eps hDrift
  have hAddBoth :
      OD.ord.le
        (D.add delta (D.neg eps))
        (D.add (g xDes) (D.neg (D.add (g xDes) (D.neg (g xAct))))) :=
    OD.ord.le_trans
      (D.add delta (D.neg eps))
      (D.add (g xDes) (D.neg eps))
      (D.add (g xDes) (D.neg (D.add (g xDes) (D.neg (g xAct)))))
      (oid_add_le_add_right R OD delta (g xDes) (D.neg eps) hDesMargin)
      (oid_add_le_add_left R OD (D.neg eps) (D.neg (D.add (g xDes) (D.neg (g xAct)))) (g xDes) hNegDrift)
  have hCancelAct : D.add (g xDes) (D.neg (D.add (g xDes) (D.neg (g xAct)))) = g xAct := by
    have hNegD : D.neg (D.add (g xDes) (D.neg (g xAct))) = D.add (D.neg (g xDes)) (D.neg (D.neg (g xAct))) :=
      group_neg_add_distrib R A (g xDes) (D.neg (g xAct))
    have hNegNeg : D.neg (D.neg (g xAct)) = g xAct :=
      group_neg_neg R A (g xAct)
    rw [hNegD, hNegNeg, ← D.add_assoc, D.add_neg, D.zero_add]
  have hResidual : OD.ord.le (D.add delta (D.neg eps)) (g xAct) := by
    rw [hCancelAct] at hAddBoth
    exact hAddBoth
  have hDeltaSubNonneg : OD.ord.le OD.ord.zero (D.add delta (D.neg eps)) :=
    oid_sub_nonneg_of_le R OD eps delta hEpsLeDelta
  have hActNonneg : OD.ord.le OD.ord.zero (g xAct) :=
    OD.ord.le_trans OD.ord.zero (D.add delta (D.neg eps)) (g xAct) hDeltaSubNonneg hResidual
  have hActF1 : F1 xAct := (hF1Safe xAct).mpr hActNonneg
  have hActJoint : C.inDom (xAct, yAct) := (hJointDom (xAct, yAct)).mpr ⟨hActF1, hActF2⟩
  have hGap := global_lower_bound_cert_bounds_optimality_gap (X × Y) R OD.ord C (xAct, yAct) zStar hActJoint hStarIn hStarOpt
  exact ⟨hProj, ⟨hEmpty, ⟨hResidual, ⟨hActJoint, ⟨hGap.1, hGap.2.1⟩⟩⟩⟩⟩

/-- 定理：广义非线性规划一阶局部驻点观测构成多对一信道，将全局最优解与次优驻点折叠为同像，单凭局部驻点残差归零无法等价辨识全局最优性。 -/
theorem local_stationarity_many_to_one_unmeasurable_global_opt
    (X : Type u) (Grad : Type v)
    (gradObs : X → Grad) (isGlobalOpt : X → Prop)
    (xGlobal : X) (xLocalTrap : X)
    (hSameGrad : gradObs xGlobal = gradObs xLocalTrap)
    (hGlobal : isGlobalOpt xGlobal) (hTrap : ¬ isGlobalOpt xLocalTrap)
    (pred : X → Prop) (hFac : FactorsThrough X Grad gradObs pred) :
    ¬ (∀ (x : X), pred x ↔ isGlobalOpt x) :=
  let ch : ManyToOneChannel X Grad := {
    proj := gradObs
    target := isGlobalOpt
    xPos := xGlobal
    xNeg := xLocalTrap
    same_image := hSameGrad
    pos_holds := hGlobal
    neg_fails := hTrap
  }
  many_to_one_indistinguishable X Grad ch pred hFac

/-- 连续微分代数与偏微分方程系统结构：耦合演化残差与代数约束流形，显式保留一般非线性解唯一性未决开放边界。 -/
structure ContinuousDaePdeSystemSpec
    (State : Type u) (GE : Type v) (GC : Type w)
    (AE : AdditiveCancelGroup GE) (AC : AdditiveCancelGroup GC) where
  evolRes : State → GE
  algConstraint : State → GC
  isSolution : State → Prop
  sol_iff_zero_res : ∀ (u : State), isSolution u ↔ (evolRes u = AE.zero ∧ algConstraint u = AC.zero)

/-- 非空见证：ContinuousDaePdeSystemSpec 存在含双根的有限可满足实例。 -/
theorem continuousDaePdeSystemSpec_nonempty :
    Nonempty (ContinuousDaePdeSystemSpec Int Int Int intAdditiveCancelGroup intAdditiveCancelGroup) :=
  ⟨{
    evolRes := fun u => u * (u + -1)
    algConstraint := fun _ => 0
    isSolution := fun u => u * (u + -1) = 0 ∧ (0 : Int) = 0
    sol_iff_zero_res := fun _ => ⟨fun h => h, fun h => h⟩
  }⟩

/-- 定理（单系统内一阶特定解身份待定）：给定存在两相异零演化残差且零代数约束解分支的单个连续 DAE/PDE 系统，未附加分支选定条件前特定解点态身份 `u = u1` 在该系统解集上处于一阶语义待定开放态。 -/
theorem dae_pde_zero_residual_uniqueness_undetermined
    (State : Type u) (GE : Type v) (GC : Type w)
    (AE : AdditiveCancelGroup GE) (AC : AdditiveCancelGroup GC)
    (S : ContinuousDaePdeSystemSpec State GE GC AE AC)
    (u1 : State) (u2 : State)
    (h1 : S.evolRes u1 = AE.zero ∧ S.algConstraint u1 = AC.zero)
    (h2 : S.evolRes u2 = AE.zero ∧ S.algConstraint u2 = AC.zero)
    (hNe : u1 ≠ u2) :
    S.isSolution u1 ∧ S.isSolution u2 ∧
    SemanticallyUndetermined State S.isSolution (fun u => u = u1) :=
  let hSol1 : S.isSolution u1 := (S.sol_iff_zero_res u1).mpr h1
  let hSol2 : S.isSolution u2 := (S.sol_iff_zero_res u2).mpr h2
  ⟨hSol1,
   ⟨hSol2,
    cross_regime_unification_open_undetermined State S.isSolution (fun u => u = u1)
      u1 u2 hSol1 rfl hSol2 (fun hEq => hNe (Eq.symm hEq))⟩⟩

/-- 连续 DAE/PDE 系统全局解唯一性谓词：系统存在合法零残差解且任意零残差解均归结为同一状态。 -/
def HasUniqueSolution
    (State : Type u) (GE : Type v) (GC : Type w)
    (AE : AdditiveCancelGroup GE) (AC : AdditiveCancelGroup GC)
    (S : ContinuousDaePdeSystemSpec State GE GC AE AC) : Prop :=
  ∃ (u : State), S.isSolution u ∧ ∀ (v : State), S.isSolution v → v = u

/-- 定理（系统类二阶解唯一性待定）：在同一连续 DAE/PDE 残差规格空间上，若同时存在唯一零残差解系统实例与至少含两相异零残差解的分岔系统实例，则在仅要求系统非空可解而未附加适定性或逆稳定前提的系统类上，全局解唯一性谓词 `HasUniqueSolution` 处于二阶语义待定开放态。 -/
theorem dae_pde_system_class_uniqueness_undetermined
    (State : Type u) (GE : Type v) (GC : Type w)
    (AE : AdditiveCancelGroup GE) (AC : AdditiveCancelGroup GC)
    (sUniq : ContinuousDaePdeSystemSpec State GE GC AE AC)
    (uStar : State)
    (hUniqZero : sUniq.evolRes uStar = AE.zero ∧ sUniq.algConstraint uStar = AC.zero)
    (hOnlyZero : ∀ (v : State), sUniq.evolRes v = AE.zero → sUniq.algConstraint v = AC.zero → v = uStar)
    (sBif : ContinuousDaePdeSystemSpec State GE GC AE AC)
    (u1 : State) (u2 : State)
    (hBif1 : sBif.evolRes u1 = AE.zero ∧ sBif.algConstraint u1 = AC.zero)
    (hBif2 : sBif.evolRes u2 = AE.zero ∧ sBif.algConstraint u2 = AC.zero)
    (hNe : u1 ≠ u2) :
    HasUniqueSolution State GE GC AE AC sUniq ∧
    ¬ HasUniqueSolution State GE GC AE AC sBif ∧
    SemanticallyUndetermined
      (ContinuousDaePdeSystemSpec State GE GC AE AC)
      (fun (S : ContinuousDaePdeSystemSpec State GE GC AE AC) => ∃ (u : State), S.isSolution u)
      (HasUniqueSolution State GE GC AE AC) :=
  let hSolStar : sUniq.isSolution uStar := (sUniq.sol_iff_zero_res uStar).mpr hUniqZero
  let hUniq : HasUniqueSolution State GE GC AE AC sUniq :=
    ⟨uStar,
     ⟨hSolStar,
      fun (v : State) (hv : sUniq.isSolution v) =>
        let hz := (sUniq.sol_iff_zero_res v).mp hv
        hOnlyZero v hz.1 hz.2⟩⟩
  let hSol1 : sBif.isSolution u1 := (sBif.sol_iff_zero_res u1).mpr hBif1
  let hSol2 : sBif.isSolution u2 := (sBif.sol_iff_zero_res u2).mpr hBif2
  let hNotUniq : ¬ HasUniqueSolution State GE GC AE AC sBif :=
    fun (hU : HasUniqueSolution State GE GC AE AC sBif) =>
      Exists.elim hU (fun (u0 : State) (hu0 : sBif.isSolution u0 ∧ ∀ (v : State), sBif.isSolution v → v = u0) =>
        hNe (Eq.trans (hu0.2 u1 hSol1) (Eq.symm (hu0.2 u2 hSol2))))
  ⟨hUniq,
   ⟨hNotUniq,
    cross_regime_unification_open_undetermined
      (ContinuousDaePdeSystemSpec State GE GC AE AC)
      (fun (S : ContinuousDaePdeSystemSpec State GE GC AE AC) => ∃ (u : State), S.isSolution u)
      (HasUniqueSolution State GE GC AE AC)
      sUniq sBif
      ⟨uStar, hSolStar⟩ hUniq
      ⟨u1, hSol1⟩ hNotUniq⟩⟩

/-- 定理：连续 DAE/PDE 系统的演化残差与代数约束在对称自同态下等变且全空间解唯一时，唯一解必满足对称不变性（解不唯一时对称破缺仍可能出现）。 -/
theorem equivariant_unique_solution_preserves_symmetry
    (State : Type u) (GE : Type v) (GC : Type w)
    (AE : AdditiveCancelGroup GE) (AC : AdditiveCancelGroup GC)
    (S : ContinuousDaePdeSystemSpec State GE GC AE AC)
    (sym : State → State)
    (hEquivEvol : ∀ (u : State), S.evolRes u = AE.zero → S.evolRes (sym u) = AE.zero)
    (hEquivAlg : ∀ (u : State), S.algConstraint u = AC.zero → S.algConstraint (sym u) = AC.zero)
    (uStar : State) (hSol : S.isSolution uStar)
    (hUnique : ∀ (v : State), S.isSolution v → v = uStar) :
    S.isSolution (sym uStar) ∧ sym uStar = uStar :=
  let hZero := (S.sol_iff_zero_res uStar).mp hSol
  let hSymSol : S.isSolution (sym uStar) :=
    (S.sol_iff_zero_res (sym uStar)).mpr ⟨hEquivEvol uStar hZero.1, hEquivAlg uStar hZero.2⟩
  ⟨hSymSol, hUnique (sym uStar) hSymSol⟩

/-- 混沌与跨尺度非线性动力学可选建模假设：正李雅普诺夫拉伸下，正初始扰动的逐步增量不低于正下包络步进裕量，且给定视界步数累积的下包络覆盖宏观特征阈值（不前置写入终态达标结论）。 -/
structure PositiveLyapunovCrossScaleHyp (V : Type u) (O : OrderedValueDomain V) where
  errAt : Nat → V
  stepMargin : V
  macroThreshold : V
  horizonSteps : Nat
  margin_pos : O.lt O.zero stepMargin
  init_pos : O.lt O.zero (errAt 0)
  step_growth : ∀ (k : Nat), O.le (O.add (errAt k) stepMargin) (errAt (k + 1))
  horizon_covers : O.le macroThreshold (O.add (errAt 0) (repeatAdd V O horizonSteps stepMargin))

/-- 非空见证：PositiveLyapunovCrossScaleHyp 存在有限可满足实例。 -/
theorem positiveLyapunovCrossScaleHyp_nonempty :
    Nonempty (PositiveLyapunovCrossScaleHyp Int intOrderedValueDomain) :=
  ⟨{
    errAt := fun k => Int.ofNat (k + 1)
    stepMargin := 1
    macroThreshold := 5
    horizonSteps := 4
    margin_pos := by decide
    init_pos := by decide
    step_growth := fun k => by dsimp [intOrderedValueDomain]; omega
    horizon_covers := by decide
  }⟩

/-- 条件定理：正李雅普诺夫跨尺度放大每步均不低于初始正扰动。 -/
theorem positive_lyapunov_step_inc
    (V : Type u) (O : OrderedValueDomain V) (H : PositiveLyapunovCrossScaleHyp V O) :
    ∀ (k : Nat), O.le (H.errAt 0) (H.errAt k)
  | 0 => O.le_refl (H.errAt 0)
  | k + 1 =>
    let hPrev : O.le (H.errAt 0) (H.errAt k) := positive_lyapunov_step_inc V O H k
    let hMarginGe0 : O.le O.zero H.stepMargin := O.le_of_lt O.zero H.stepMargin H.margin_pos
    let hAddGe : O.le (H.errAt k) (O.add (H.errAt k) H.stepMargin) :=
      Eq.mp (congrArg (fun t => O.le t (O.add (H.errAt k) H.stepMargin)) (O.add_zero (H.errAt k)))
        (O.add_le_add_left O.zero H.stepMargin (H.errAt k) hMarginGe0)
    let hStep : O.le (H.errAt k) (H.errAt (k + 1)) :=
      O.le_trans (H.errAt k) (O.add (H.errAt k) H.stepMargin) (H.errAt (k + 1)) hAddGe (H.step_growth k)
    O.le_trans (H.errAt 0) (H.errAt k) (H.errAt (k + 1)) hPrev hStep

/-- 条件定理：正李雅普诺夫跨尺度拉伸经 k 步迭代累积后，第 k 步扰动严格受初始扰动与 k 倍正步进下包络控制。 -/
theorem positive_lyapunov_step_envelope
    (V : Type u) (O : OrderedValueDomain V) (H : PositiveLyapunovCrossScaleHyp V O) :
    ∀ (k : Nat), O.le (O.add (H.errAt 0) (repeatAdd V O k H.stepMargin)) (H.errAt k)
  | 0 =>
    Eq.mp (congrArg (fun t => O.le t (H.errAt 0)) (Eq.symm (O.add_zero (H.errAt 0))))
      (O.le_refl (H.errAt 0))
  | k + 1 =>
    let hIH : O.le (O.add (H.errAt 0) (repeatAdd V O k H.stepMargin)) (H.errAt k) :=
      positive_lyapunov_step_envelope V O H k
    let hRight : O.le (O.add (O.add (H.errAt 0) (repeatAdd V O k H.stepMargin)) H.stepMargin)
        (O.add (H.errAt k) H.stepMargin) :=
      O.add_le_add_right (O.add (H.errAt 0) (repeatAdd V O k H.stepMargin)) (H.errAt k) H.stepMargin hIH
    let hReassoc : O.add (H.errAt 0) (O.add H.stepMargin (repeatAdd V O k H.stepMargin)) =
        O.add (O.add (H.errAt 0) (repeatAdd V O k H.stepMargin)) H.stepMargin :=
      Eq.trans
        (congrArg (fun t => O.add (H.errAt 0) t) (O.add_comm H.stepMargin (repeatAdd V O k H.stepMargin)))
        (Eq.symm (O.add_assoc (H.errAt 0) (repeatAdd V O k H.stepMargin) H.stepMargin))
    let hShifted : O.le (O.add (H.errAt 0) (O.add H.stepMargin (repeatAdd V O k H.stepMargin)))
        (O.add (H.errAt k) H.stepMargin) :=
      Eq.mp (congrArg (fun t => O.le t (O.add (H.errAt k) H.stepMargin)) (Eq.symm hReassoc)) hRight
    O.le_trans (O.add (H.errAt 0) (O.add H.stepMargin (repeatAdd V O k H.stepMargin)))
      (O.add (H.errAt k) H.stepMargin) (H.errAt (k + 1)) hShifted (H.step_growth k)

/-- 条件定理：在正李雅普诺夫跨尺度拉伸假设下，经归纳累积下包络导出视界末误差达到宏观阈值且不低于初始正扰动。 -/
theorem positive_lyapunov_micro_perturbation_reaches_macro
    (V : Type u) (O : OrderedValueDomain V)
    (H : PositiveLyapunovCrossScaleHyp V O) :
    O.lt O.zero (H.errAt 0) ∧
    O.le (H.errAt 0) (H.errAt H.horizonSteps) ∧
    O.le H.macroThreshold (H.errAt H.horizonSteps) :=
  ⟨H.init_pos,
   ⟨positive_lyapunov_step_inc V O H H.horizonSteps,
    O.le_trans H.macroThreshold
      (O.add (H.errAt 0) (repeatAdd V O H.horizonSteps H.stepMargin))
      (H.errAt H.horizonSteps)
      H.horizon_covers
      (positive_lyapunov_step_envelope V O H H.horizonSteps)⟩⟩

/-- 与混沌正指数放大互斥的可选稳定建模假设：全域无限时间步一致收缩不放大。 -/
structure GlobalUnboundedContractionHyp (V : Type u) (O : OrderedValueDomain V) where
  errAt : Nat → V
  step_noninc : ∀ (k : Nat), O.le (errAt (k + 1)) (errAt k)

/-- 非空见证：GlobalUnboundedContractionHyp 存在严格正初值单调衰减序列可满足实例。 -/
theorem globalUnboundedContractionHyp_nonempty :
    Nonempty (GlobalUnboundedContractionHyp Int intOrderedValueDomain) :=
  ⟨{
    errAt := fun k => if k = 0 then 4 else if k = 1 then 2 else 1
    step_noninc := fun k => by
      dsimp [intOrderedValueDomain]
      by_cases h0 : k = 0
      · subst h0; decide
      · by_cases h1 : k = 1
        · subst h1; decide
        · simp [h0, h1]
  }⟩

/-- 条件定理：全域一致收缩假设下，任意有限步误差永不超过初始扰动。 -/
theorem global_contraction_bounds_all_steps
    (V : Type u) (O : OrderedValueDomain V)
    (C : GlobalUnboundedContractionHyp V O) :
    ∀ (k : Nat), O.le (C.errAt k) (C.errAt 0)
  | 0 => O.le_refl (C.errAt 0)
  | k + 1 =>
    O.le_trans (C.errAt (k + 1)) (C.errAt k) (C.errAt 0)
      (C.step_noninc k)
      (global_contraction_bounds_all_steps V O C k)

/-- 互斥爆炸定理：对同一演化误差轨线，正李雅普诺夫跨尺度正步进拉伸假设与全域无限时间步一致收缩假设不可同时成立。 -/
theorem positive_lyapunov_and_global_contraction_inconsistent
    (V : Type u) (O : OrderedValueDomain V)
    (Hpos : PositiveLyapunovCrossScaleHyp V O)
    (Hcon : GlobalUnboundedContractionHyp V O)
    (hSameTraj : Hpos.errAt = Hcon.errAt) :
    False :=
  let hLtAdd : O.lt (Hpos.errAt 0) (O.add (Hpos.errAt 0) Hpos.stepMargin) :=
    O.add_pos_lt (Hpos.errAt 0) Hpos.stepMargin Hpos.margin_pos
  let hLtNext : O.lt (Hpos.errAt 0) (Hpos.errAt 1) :=
    O.lt_of_lt_of_le (Hpos.errAt 0) (O.add (Hpos.errAt 0) Hpos.stepMargin) (Hpos.errAt 1)
      hLtAdd (Hpos.step_growth 0)
  let hCon01 : O.le (Hpos.errAt 1) (Hpos.errAt 0) :=
    Eq.mp (congrArg (fun (f : Nat → V) => O.le (f 1) (f 0)) (Eq.symm hSameTraj)) (Hcon.step_noninc 0)
  O.lt_not_le (Hpos.errAt 0) (Hpos.errAt 1) hLtNext hCon01

/-- 有限精度非结合加法载体结构：将有限字长表示经单射嵌入可消去交换加法群，显式定义三元分组群差为结合余项。 -/
structure ApproxNonAssocAddSpec (F : Type u) (G : Type v) (A : AdditiveCancelGroup G) where
  oplus : F → F → F
  embed : F → G
  assocGap : F → F → F → G
  embed_inj : Injective F G embed
  assoc_gap_def :
    ∀ (a : F) (b : F) (c : F),
      assocGap a b c = A.add (embed (oplus (oplus a b) c)) (A.neg (embed (oplus a (oplus b c))))

private def coreClampedAdd4 (a b : Int) : Int :=
  if 4 < a + b then 4
  else if a + b < -4 then -4
  else a + b

private def coreClampedAssocGap (a b c : Int) : Int :=
  coreClampedAdd4 (coreClampedAdd4 a b) c + -(coreClampedAdd4 a (coreClampedAdd4 b c))

/-- 非空见证：ApproxNonAssocAddSpec 结构存在区间 [-4, 4] 饱和截断加法单射嵌入整数群的真实非结合实例。 -/
theorem approxNonAssocAddSpec_nonempty :
    Nonempty (ApproxNonAssocAddSpec Int Int intAdditiveCancelGroup) :=
  ⟨{
    oplus := coreClampedAdd4
    embed := fun x => x
    assocGap := coreClampedAssocGap
    embed_inj := fun _ _ h => h
    assoc_gap_def := fun _ _ _ => rfl
  }⟩

/-- 定理：在单射嵌入精确交换群的近似算术载体上，三元分组相等当且仅当群值结合余项为零元，故结合余项非零必破坏三元结合律。 -/
theorem approx_add_nonzero_gap_breaks_assoc
    (F : Type u) (G : Type v) (A : AdditiveCancelGroup G)
    (S : ApproxNonAssocAddSpec F G A) (a : F) (b : F) (c : F) :
    (S.oplus (S.oplus a b) c = S.oplus a (S.oplus b c) ↔ S.assocGap a b c = A.zero) ∧
    (S.assocGap a b c ≠ A.zero → S.oplus (S.oplus a b) c ≠ S.oplus a (S.oplus b c)) :=
  let lhs := S.oplus (S.oplus a b) c
  let rhs := S.oplus a (S.oplus b c)
  let hIff : lhs = rhs ↔ S.assocGap a b c = A.zero :=
    ⟨fun hEq =>
       Eq.trans (S.assoc_gap_def a b c)
         (Eq.trans
           (congrArg (fun t => A.add t (A.neg (S.embed rhs))) (congrArg S.embed hEq))
           (A.add_neg (S.embed rhs))),
     fun hZero =>
       S.embed_inj lhs rhs
         (group_eq_of_add_neg_zero G A (S.embed lhs) (S.embed rhs)
           (Eq.trans (Eq.symm (S.assoc_gap_def a b c)) hZero))⟩
  ⟨hIff, fun hGap hEq => hGap (hIff.mp hEq)⟩

/-- 见证：区间 [-4, 4] 饱和截断加法满足 ApproxNonAssocAddSpec，且在三元组 (3, 3, -3) 处结合余项非零、三元结合律真实破缺。 -/
theorem approx_nonassoc_clamped_witness :
    ∃ (S : ApproxNonAssocAddSpec Int Int intAdditiveCancelGroup) (a b c : Int),
      S.assocGap a b c ≠ intAdditiveCancelGroup.zero ∧
      S.oplus (S.oplus a b) c ≠ S.oplus a (S.oplus b c) :=
  let S : ApproxNonAssocAddSpec Int Int intAdditiveCancelGroup := {
    oplus := coreClampedAdd4
    embed := fun x => x
    assocGap := coreClampedAssocGap
    embed_inj := fun _ _ h => h
    assoc_gap_def := fun _ _ _ => rfl
  }
  have hGap : S.assocGap 3 3 (-3) ≠ intAdditiveCancelGroup.zero := by decide
  ⟨S, 3, 3, -3, hGap, (approx_add_nonzero_gap_breaks_assoc Int Int intAdditiveCancelGroup S 3 3 (-3)).2 hGap⟩

/-- 定理：在非结合近似算术载体与离散逆稳定经舍入残差映射 roundErr 耦合作用下，非零结合余项强制舍入松弛严格为正并破坏结合律，带舍入松弛的残差界导出受控误差上界，且残差归零时由度量正定与保零增益唯一恢复参考解。 -/
theorem inexact_arithmetic_perturbed_error_bound
    (F : Type w) (G : Type w) (AG : AdditiveCancelGroup G)
    (α : Type u) (V : Type v) (O : OrderedValueDomain V)
    (S : ApproxNonAssocAddSpec F G AG)
    (Stab : InverseStability α V O)
    (roundErr : G → V)
    (a : F) (b : F) (c : F) (u : α) (obsRes : V) (roundSlack : V)
    (hGap : S.assocGap a b c ≠ AG.zero)
    (hRoundPos : ∀ (g : G), g ≠ AG.zero → O.lt O.zero (roundErr g))
    (hRoundBridge : O.le (roundErr (S.assocGap a b c)) roundSlack)
    (hDom : Stab.dom u)
    (hPerturb : O.le (Stab.resNorm u) (O.add obsRes roundSlack)) :
    O.lt O.zero roundSlack ∧
    S.oplus (S.oplus a b) c ≠ S.oplus a (S.oplus b c) ∧
    O.le (Stab.dist u Stab.uRef) (Stab.gain (O.add obsRes roundSlack)) ∧
    (Stab.resNorm u = O.zero → u = Stab.uRef) :=
  let hSlackPos : O.lt O.zero roundSlack :=
    O.lt_of_lt_of_le O.zero (roundErr (S.assocGap a b c)) roundSlack
      (hRoundPos (S.assocGap a b c) hGap) hRoundBridge
  let hErr := discrete_error_upper_bound α V O Stab u (O.add obsRes roundSlack) hDom hPerturb
  let hExactAtZero : Stab.resNorm u = O.zero → u = Stab.uRef :=
    fun hRes0 =>
      (discrete_error_upper_bound α V O Stab u O.zero hDom
        (Eq.mp (congrArg (fun t => O.le t O.zero) (Eq.symm hRes0)) (O.le_refl O.zero))).2.2 rfl
  ⟨hSlackPos,
   ⟨(approx_add_nonzero_gap_breaks_assoc F G AG S a b c).2 hGap,
    ⟨hErr.2.1, hExactAtZero⟩⟩⟩

/-- 冯·诺依曼精确归约结构：将有限字长表示无损单射嵌入交换可消去整数格点加群，实现归约次序与分组无关的精确超累加。 -/
structure ExactLatticeSuperaccumulatorSpec (F : Type u) (G : Type v) (A : AdditiveCancelGroup G) where
  embed : F → G
  accAdd : G → G → G
  embed_inj : Injective F G embed
  acc_exact : ∀ (x : G) (y : G), accAdd x y = A.add x y

/-- 非空见证：ExactLatticeSuperaccumulatorSpec 在整数格点上存在恒等单射精确实例。 -/
theorem exactLatticeSuperaccumulatorSpec_nonempty :
    Nonempty (ExactLatticeSuperaccumulatorSpec Int Int intAdditiveCancelGroup) :=
  ⟨{
    embed := fun x => x
    accAdd := fun x y => x + y
    embed_inj := fun _ _ h => h
    acc_exact := fun _ _ => rfl
  }⟩

/-- 定理：整数格点精确超累加保持有限表示无损单射，且对任意三元括号分组次序与交换排列精确不变。 -/
theorem exact_lattice_superaccumulator_order_and_grouping_invariant
    (F : Type u) (G : Type v) (A : AdditiveCancelGroup G)
    (S : ExactLatticeSuperaccumulatorSpec F G A) (a : F) (b : F) (c : F) :
    Injective F G S.embed ∧
    S.accAdd (S.accAdd (S.embed a) (S.embed b)) (S.embed c) =
      S.accAdd (S.embed a) (S.accAdd (S.embed b) (S.embed c)) ∧
    S.accAdd (S.embed a) (S.embed b) = S.accAdd (S.embed b) (S.embed a) :=
  ⟨S.embed_inj,
   ⟨Eq.trans (S.acc_exact (S.accAdd (S.embed a) (S.embed b)) (S.embed c))
      (Eq.trans (congrArg (fun t => A.add t (S.embed c)) (S.acc_exact (S.embed a) (S.embed b)))
        (Eq.trans (A.add_assoc (S.embed a) (S.embed b) (S.embed c))
          (Eq.trans (congrArg (fun t => A.add (S.embed a) t) (Eq.symm (S.acc_exact (S.embed b) (S.embed c))))
            (Eq.symm (S.acc_exact (S.embed a) (S.accAdd (S.embed b) (S.embed c))))))),
    Eq.trans (S.acc_exact (S.embed a) (S.embed b))
      (Eq.trans (A.add_comm (S.embed a) (S.embed b))
        (Eq.symm (S.acc_exact (S.embed b) (S.embed a))))⟩⟩

/-- 晚绑定离散求积载体可选假设：在抽象点集区域与有限计算载体之后引入正权求积节点集，网格仅为具体下位可选载体之一。 -/
structure PositiveQuadratureCarrierHyp (Pt : Type u) (V : Type v) (O : OrderedValueDomain V) where
  region : AbstractRegion Pt
  nodes : List Pt
  weight : Pt → V
  nodes_nonempty : nodes ≠ []
  nodes_in_region : ∀ (p : Pt), List.Mem p nodes → region p
  weights_pos : ∀ (p : Pt), List.Mem p nodes → O.lt O.zero (weight p)

/-- 非空见证：PositiveQuadratureCarrierHyp 在区间 [-1, 1] 上存在三节点异权正求积（权值 1、4、1）实例。 -/
theorem positiveQuadratureCarrierHyp_nonempty :
    Nonempty (PositiveQuadratureCarrierHyp Int Int intOrderedValueDomain) :=
  ⟨{
    region := fun x => (-1 : Int) ≤ x ∧ x ≤ 1
    nodes := [-1, 0, 1]
    weight := fun x => if x = 0 then 4 else 1
    nodes_nonempty := fun h => nomatch h
    nodes_in_region := fun p hp => by
      match p, hp with
      | _, List.Mem.head _ => decide
      | _, List.Mem.tail _ (List.Mem.head _) => decide
      | _, List.Mem.tail _ (List.Mem.tail _ (List.Mem.head _)) => decide
      | _, List.Mem.tail _ (List.Mem.tail _ (List.Mem.tail _ h)) => exact False.elim (nomatch h)
    weights_pos := fun p hp => by
      match p, hp with
      | _, List.Mem.head _ => decide
      | _, List.Mem.tail _ (List.Mem.head _) => decide
      | _, List.Mem.tail _ (List.Mem.tail _ (List.Mem.head _)) => decide
      | _, List.Mem.tail _ (List.Mem.tail _ (List.Mem.tail _ h)) => exact False.elim (nomatch h)
  }⟩

/-- 条件定理：正权离散求积载体保证存在域内正权求积点，且全节点求积总测度严格大于零元并保持非负。 -/
theorem positive_quadrature_carrier_total_measure_nonneg
    (Pt : Type u) (V : Type v) (O : OrderedValueDomain V)
    (Q : PositiveQuadratureCarrierHyp Pt V O) :
    (∃ (p : Pt), List.Mem p Q.nodes ∧ Q.region p ∧ O.lt O.zero (Q.weight p)) ∧
    O.lt O.zero (sumList V O (List.map Q.weight Q.nodes)) ∧
    O.le O.zero (sumList V O (List.map Q.weight Q.nodes)) :=
  match Q.nodes, Q.nodes_nonempty, Q.nodes_in_region, Q.weights_pos with
  | [], hNe, _, _ => False.elim (hNe rfl)
  | p0 :: rest, _, hInReg, hWPos =>
    let hp0 : List.Mem p0 (p0 :: rest) := List.Mem.head rest
    let hPos0 : O.lt O.zero (Q.weight p0) := hWPos p0 hp0
    let hEx : ∃ (p : Pt), List.Mem p (p0 :: rest) ∧ Q.region p ∧ O.lt O.zero (Q.weight p) :=
      ⟨p0, ⟨hp0, ⟨hInReg p0 hp0, hPos0⟩⟩⟩
    let hRestNonneg : ∀ (p : Pt), List.Mem p rest → O.le O.zero (Q.weight p) :=
      fun p hp => O.le_of_lt O.zero (Q.weight p) (hWPos p (List.Mem.tail p0 hp))
    let hSumRestNonneg : O.le O.zero (sumList V O (List.map Q.weight rest)) :=
      sumList_nonneg V O (List.map Q.weight rest) (list_map_mem_nonneg Pt V O Q.weight rest hRestNonneg)
    let hLeTotal : O.le (Q.weight p0) (O.add (Q.weight p0) (sumList V O (List.map Q.weight rest))) :=
      Eq.mp
        (congrArg (fun l => O.le l (O.add (Q.weight p0) (sumList V O (List.map Q.weight rest))))
          (O.add_zero (Q.weight p0)))
        (O.add_le_add_left O.zero (sumList V O (List.map Q.weight rest)) (Q.weight p0) hSumRestNonneg)
    let hTotalPos : O.lt O.zero (sumList V O (List.map Q.weight (p0 :: rest))) :=
      O.lt_of_lt_of_le O.zero (Q.weight p0) (O.add (Q.weight p0) (sumList V O (List.map Q.weight rest)))
        hPos0 hLeTotal
    ⟨hEx, ⟨hTotalPos, O.le_of_lt O.zero (sumList V O (List.map Q.weight (p0 :: rest))) hTotalPos⟩⟩

/-- 全局 C^0 连续参考函数空间同残差投影对照结构：参考解满足界面零跃度单值连续（消去界面跳变惩罚项），内部单元非负守恒残差和受内部预算控制，叠加非负安全裕度后导出总投影残差非负且受残差容差上界 Δ 控制。 -/
structure ContinuousC0ProjectedReferenceSpec
    (G : Type u) (A : AdditiveCancelGroup G) (V : Type v) (O : OrderedValueDomain V) where
  refLeft : G
  refRight : G
  uRef : G
  interiorResiduals : List V
  jumpPenalty : G → V
  interiorBudget : V
  slackMargin : V
  refResidual : V
  deltaFloor : V
  c0_single_valued : refLeft = uRef ∧ refRight = uRef
  jump_penalty_zero : jumpPenalty A.zero = O.zero
  interior_nonneg : ∀ (r : V), List.Mem r interiorResiduals → O.le O.zero r
  interior_sum_le : O.le (sumList V O interiorResiduals) interiorBudget
  margin_nonneg : O.le O.zero slackMargin
  floor_decomp : deltaFloor = O.add interiorBudget slackMargin
  res_at_ref : refResidual = O.add (jumpPenalty (A.add refLeft (A.neg refRight))) (sumList V O interiorResiduals)

/-- 非空见证：ContinuousC0ProjectedReferenceSpec 存在非恒零界面跳变惩罚、非零内部残差列表 [1, 2] 与正裕度（3 ≤ 4 + 1 = 5）的整数可满足实例。 -/
theorem continuousC0ProjectedReferenceSpec_nonempty :
    Nonempty (ContinuousC0ProjectedReferenceSpec Int intAdditiveCancelGroup Int intOrderedValueDomain) :=
  ⟨{
    refLeft := 5
    refRight := 5
    uRef := 5
    interiorResiduals := [1, 2]
    jumpPenalty := fun d => d * d
    interiorBudget := 4
    slackMargin := 1
    refResidual := 3
    deltaFloor := 5
    c0_single_valued := ⟨rfl, rfl⟩
    jump_penalty_zero := by decide
    interior_nonneg := fun r hr => by
      match r, hr with
      | _, List.Mem.head _ => decide
      | _, List.Mem.tail _ (List.Mem.head _) => decide
      | _, List.Mem.tail _ (List.Mem.tail _ h) => exact False.elim (nomatch h)
    interior_sum_le := by decide
    margin_nonneg := by decide
    floor_decomp := by decide
    res_at_ref := by decide
  }⟩

/-- 纯代数定理：同离散空间自身对照使界面双侧差恒为零元，即使原间断分片解因非零界面跃度而不存在任何公共单值迹，自身对照也无法检出界面跳变。 -/
theorem same_space_self_reference_blind_to_jump
    (G : Type u) (A : AdditiveCancelGroup G) (uPlus : G) (uMinus : G)
    (hJump : A.add uPlus (A.neg uMinus) ≠ A.zero) :
    A.add uPlus (A.neg uPlus) = A.zero ∧
    A.add uMinus (A.neg uMinus) = A.zero ∧
    ¬ (∃ (v : G), uPlus = v ∧ uMinus = v) :=
  ⟨A.add_neg uPlus,
   ⟨A.add_neg uMinus,
    fun ⟨v, hP, hM⟩ =>
      hJump
        (Eq.trans
          (congrArg (fun t => A.add t (A.neg uMinus)) hP)
          (Eq.trans
            (congrArg (fun t => A.add v (A.neg t)) hM)
            (A.add_neg v)))⟩⟩

/-- 定理：全局 C^0 连续参考空间同残差投影对照——参考解单值零跃度真实消去界面跳变惩罚项，结合内部非负残差和界与非负裕度导出参考残差非负且受残差容差上界 Δ 控制，同时迫使任意非零界面跳变在跨空间可测偏差中得到检出，并给出无需未知连续精确解的精确代数分解 τ_l = (u_l - u_L) - d_L。 -/
theorem continuous_c0_reference_exposes_jump_and_decomposes_finest_shift
    (G : Type u) (A : AdditiveCancelGroup G) (V : Type v) (O : OrderedValueDomain V)
    (R : ContinuousC0ProjectedReferenceSpec G A V O)
    (uLevel : G) (uFinest : G) (uPlus : G) (uMinus : G)
    (hJump : A.add uPlus (A.neg uMinus) ≠ A.zero) :
    A.add R.refLeft (A.neg R.refRight) = A.zero ∧
    O.le O.zero R.refResidual ∧
    O.le R.refResidual R.deltaFloor ∧
    ¬ (A.add uPlus (A.neg R.refLeft) = A.zero ∧ A.add uMinus (A.neg R.refRight) = A.zero) ∧
    A.add uLevel (A.neg R.uRef) =
      A.add (A.add uLevel (A.neg uFinest)) (A.neg (A.add R.uRef (A.neg uFinest))) :=
  let hRefZeroJump : A.add R.refLeft (A.neg R.refRight) = A.zero :=
    Eq.trans
      (congrArg (fun t => A.add t (A.neg R.refRight)) R.c0_single_valued.1)
      (Eq.trans
        (congrArg (fun t => A.add R.uRef (A.neg t)) R.c0_single_valued.2)
        (A.add_neg R.uRef))
  let hPenaltyZero : R.jumpPenalty (A.add R.refLeft (A.neg R.refRight)) = O.zero :=
    Eq.trans (congrArg R.jumpPenalty hRefZeroJump) R.jump_penalty_zero
  let hResEqSum : R.refResidual = sumList V O R.interiorResiduals :=
    Eq.trans R.res_at_ref
      (Eq.trans
        (congrArg (fun p => O.add p (sumList V O R.interiorResiduals)) hPenaltyZero)
        (O.zero_add (sumList V O R.interiorResiduals)))
  let hSumNonneg : O.le O.zero (sumList V O R.interiorResiduals) :=
    sumList_nonneg V O R.interiorResiduals R.interior_nonneg
  let hResNonneg : O.le O.zero R.refResidual :=
    Eq.mp (congrArg (O.le O.zero) (Eq.symm hResEqSum)) hSumNonneg
  let hBudLeFloor : O.le R.interiorBudget R.deltaFloor :=
    let hStep := O.add_le_add_left O.zero R.slackMargin R.interiorBudget R.margin_nonneg
    Eq.mp (congrArg (fun t => O.le t R.deltaFloor) (O.add_zero R.interiorBudget))
      (Eq.mp (congrArg (O.le (O.add R.interiorBudget O.zero)) (Eq.symm R.floor_decomp)) hStep)
  let hSumLeFloor : O.le (sumList V O R.interiorResiduals) R.deltaFloor :=
    O.le_trans (sumList V O R.interiorResiduals) R.interiorBudget R.deltaFloor R.interior_sum_le hBudLeFloor
  let hConserv : O.le R.refResidual R.deltaFloor :=
    Eq.mp (congrArg (fun r => O.le r R.deltaFloor) (Eq.symm hResEqSum)) hSumLeFloor
  let hExposes : ¬ (A.add uPlus (A.neg R.refLeft) = A.zero ∧ A.add uMinus (A.neg R.refRight) = A.zero) :=
    fun hBoth =>
      let hPlusEq : uPlus = R.uRef :=
        Eq.trans (group_eq_of_add_neg_zero G A uPlus R.refLeft hBoth.1) R.c0_single_valued.1
      let hMinusEq : uMinus = R.uRef :=
        Eq.trans (group_eq_of_add_neg_zero G A uMinus R.refRight hBoth.2) R.c0_single_valued.2
      hJump
        (Eq.trans
          (congrArg (fun t => A.add t (A.neg uMinus)) hPlusEq)
          (Eq.trans
            (congrArg (fun t => A.add R.uRef (A.neg t)) hMinusEq)
            (A.add_neg R.uRef)))
  let hNegShift : A.neg (A.add R.uRef (A.neg uFinest)) = A.add (A.neg R.uRef) (A.neg (A.neg uFinest)) :=
    group_neg_add_distrib G A R.uRef (A.neg uFinest)
  let hDecomp : A.add uLevel (A.neg R.uRef) =
      A.add (A.add uLevel (A.neg uFinest)) (A.neg (A.add R.uRef (A.neg uFinest))) :=
    Eq.symm
      (Eq.trans
        (congrArg (fun t => A.add (A.add uLevel (A.neg uFinest)) t) hNegShift)
        (antisymmetric_pair_sum_cancels G A uLevel (A.neg R.uRef) (A.neg uFinest)))
  ⟨hRefZeroJump, ⟨hResNonneg, ⟨hConserv, ⟨hExposes, hDecomp⟩⟩⟩⟩

/-- 有限反例见证：相对全局 C^0 同残差投影参考解偏差为零（τ = u_h - u_ref = 0），在不附加连续解唯一性与一致逆稳定前提时仍不等同于相对连续精确解之差为零。 -/
theorem c0_projected_discrepancy_not_equates_unknowable_true_error_witness :
    ∃ (uSolver uRef uTrue : Int),
      uSolver + -uRef = 0 ∧ uSolver + -uTrue ≠ 0 :=
  ⟨1, 1, 0, ⟨by decide, by decide⟩⟩

private theorem oid_add_lt_add_left
    (R : Type u) (OD : OrderedIntegralDomain R) (a : R) (b : R) (c : R)
    (h : OD.ord.lt a b) :
    OD.ord.lt (OD.domain.add c a) (OD.domain.add c b) :=
  Eq.mp
    (congrArg (fun l => OD.ord.lt l (OD.domain.add c b)) (OD.domain.add_comm a c))
    (Eq.mp
      (congrArg (fun r => OD.ord.lt (OD.domain.add a c) r) (OD.domain.add_comm b c))
      (OD.add_lt_add_right a b c h))

private theorem oid_lt_of_le_of_lt
    (R : Type u) (OD : OrderedIntegralDomain R) (a : R) (b : R) (c : R)
    (hab : OD.ord.le a b) (hbc : OD.ord.lt b c) :
    OD.ord.lt a c :=
  let D := OD.domain
  let A := integralDomainToGroup R D
  let hSubAB : OD.ord.le OD.ord.zero (D.add b (D.neg a)) := oid_sub_nonneg_of_le R OD a b hab
  let hPosCB : OD.ord.lt OD.ord.zero (D.add c (D.neg b)) :=
    Eq.mp
      (congrArg (fun l => OD.ord.lt l (D.add c (D.neg b))) (Eq.trans (D.add_neg b) (Eq.symm OD.zero_eq)))
      (OD.add_lt_add_right b c (D.neg b) hbc)
  let hSumLe : OD.ord.le (D.add c (D.neg b)) (D.add (D.add c (D.neg b)) (D.add b (D.neg a))) :=
    Eq.mp
      (congrArg (fun l => OD.ord.le l (D.add (D.add c (D.neg b)) (D.add b (D.neg a))))
        (Eq.trans (congrArg (D.add (D.add c (D.neg b))) OD.zero_eq) (D.add_zero (D.add c (D.neg b)))))
      (oid_add_le_add_left R OD OD.ord.zero (D.add b (D.neg a)) (D.add c (D.neg b)) hSubAB)
  let hTele : D.add (D.add c (D.neg b)) (D.add b (D.neg a)) = D.add c (D.neg a) :=
    Eq.trans
      (congrArg (fun t => D.add t (D.add b (D.neg a))) (rfl : D.add c (D.neg b) = D.add c (D.neg b)))
      (Eq.trans
        (D.add_assoc c (D.neg b) (D.add b (D.neg a)))
        (congrArg (D.add c)
          (Eq.trans
            (Eq.symm (D.add_assoc (D.neg b) b (D.neg a)))
            (Eq.trans
              (congrArg (fun z => D.add z (D.neg a)) (group_neg_add_self R A b))
              (D.zero_add (D.neg a))))))
  let hPosCA : OD.ord.lt OD.ord.zero (D.add c (D.neg a)) :=
    OD.ord.lt_of_lt_of_le OD.ord.zero (D.add c (D.neg b)) (D.add c (D.neg a))
      hPosCB
      (Eq.mp (congrArg (OD.ord.le (D.add c (D.neg b))) hTele) hSumLe)
  let hAddA := OD.add_lt_add_right OD.ord.zero (D.add c (D.neg a)) a hPosCA
  let hL : D.add OD.ord.zero a = a :=
    Eq.trans (congrArg (fun z => D.add z a) OD.zero_eq) (D.zero_add a)
  let hR : D.add (D.add c (D.neg a)) a = c :=
    Eq.trans (D.add_assoc c (D.neg a) a)
      (Eq.trans (congrArg (D.add c) (group_neg_add_self R A a)) (D.add_zero c))
  Eq.mp (congrArg (fun l => OD.ord.lt l c) hL)
    (Eq.mp (congrArg (OD.ord.lt (D.add OD.ord.zero a)) hR) hAddA)

/-- 统计置信边界结构：模型期望 qModel 落入双侧标称统计置信区间 [qEst - halfWidth, qEst + halfWidth]，而真实量 qTrue = qModel + sysBias 携带超出二倍半宽的未测确定性系统偏差。 -/
structure UnmeasuredBiasConfidenceEscapeSpec (R : Type u) (OD : OrderedIntegralDomain R) where
  qModel : R
  qEst : R
  sysBias : R
  qTrue : R
  halfWidth : R
  ciLower : R
  ciUpper : R
  halfwidth_nonneg : OD.ord.le OD.ord.zero halfWidth
  ci_lower_def : ciLower = OD.domain.add qEst (OD.domain.neg halfWidth)
  ci_upper_def : ciUpper = OD.domain.add qEst halfWidth
  model_in_nominal_ci : OD.ord.le ciLower qModel ∧ OD.ord.le qModel ciUpper
  true_bias_decomp : qTrue = OD.domain.add qModel sysBias
  bias_exceeds_two_hw : OD.ord.lt (OD.domain.add halfWidth halfWidth) sysBias

/-- 非空见证：UnmeasuredBiasConfidenceEscapeSpec 存在模型值落入标称置信区间 [-2, 2]（qEst=0, qModel=1）而系统偏差 9 导出真值 10 严格逸出的实例。 -/
theorem unmeasuredBiasConfidenceEscapeSpec_nonempty :
    Nonempty (UnmeasuredBiasConfidenceEscapeSpec Int intOrderedIntegralDomain) :=
  ⟨{
    qModel := 1
    qEst := 0
    sysBias := 9
    qTrue := 10
    halfWidth := 2
    ciLower := -2
    ciUpper := 2
    halfwidth_nonneg := by decide
    ci_lower_def := rfl
    ci_upper_def := rfl
    model_in_nominal_ci := ⟨by decide, by decide⟩
    true_bias_decomp := rfl
    bias_exceeds_two_hw := by decide
  }⟩

/-- 定理：即使标称统计置信区间有效包含模型期望，只要未测确定性系统偏差超出二倍置信半宽，系统偏差必严格为正且真实目标值由不等式链严格超越并逸出标称置信上界。 -/
theorem unmeasured_bias_exceeding_halfwidth_escapes_confidence_interval
    (R : Type u) (OD : OrderedIntegralDomain R)
    (B : UnmeasuredBiasConfidenceEscapeSpec R OD) :
    OD.ord.le B.ciLower B.ciUpper ∧
    OD.ord.lt OD.ord.zero B.sysBias ∧
    OD.ord.lt B.ciUpper B.qTrue ∧
    ¬ OD.ord.le B.qTrue (OD.domain.add B.qEst B.halfWidth) :=
  let D := OD.domain
  let A := integralDomainToGroup R D
  let hCiValid : OD.ord.le B.ciLower B.ciUpper :=
    OD.ord.le_trans B.ciLower B.qModel B.ciUpper B.model_in_nominal_ci.1 B.model_in_nominal_ci.2
  let hTwoHwNonneg : OD.ord.le OD.ord.zero (D.add B.halfWidth B.halfWidth) :=
    OD.ord.le_trans OD.ord.zero B.halfWidth (D.add B.halfWidth B.halfWidth)
      B.halfwidth_nonneg
      (Eq.mp
        (congrArg (fun l => OD.ord.le l (D.add B.halfWidth B.halfWidth))
          (Eq.trans (congrArg (D.add B.halfWidth) OD.zero_eq) (D.add_zero B.halfWidth)))
        (oid_add_le_add_left R OD OD.ord.zero B.halfWidth B.halfWidth B.halfwidth_nonneg))
  let hBiasPos : OD.ord.lt OD.ord.zero B.sysBias :=
    oid_lt_of_le_of_lt R OD OD.ord.zero (D.add B.halfWidth B.halfWidth) B.sysBias
      hTwoHwNonneg B.bias_exceeds_two_hw
  let hEstMinusLe : OD.ord.le (D.add B.qEst (D.neg B.halfWidth)) B.qModel :=
    Eq.mp (congrArg (fun l => OD.ord.le l B.qModel) B.ci_lower_def) B.model_in_nominal_ci.1
  let hEstLe : OD.ord.le B.qEst (D.add B.qModel B.halfWidth) :=
    let hStep := oid_add_le_add_right R OD (D.add B.qEst (D.neg B.halfWidth)) B.qModel B.halfWidth hEstMinusLe
    let hCancel : D.add (D.add B.qEst (D.neg B.halfWidth)) B.halfWidth = B.qEst :=
      Eq.trans (D.add_assoc B.qEst (D.neg B.halfWidth) B.halfWidth)
        (Eq.trans (congrArg (D.add B.qEst) (group_neg_add_self R A B.halfWidth)) (D.add_zero B.qEst))
    Eq.mp (congrArg (fun l => OD.ord.le l (D.add B.qModel B.halfWidth)) hCancel) hStep
  let hUpperLe : OD.ord.le B.ciUpper (D.add B.qModel (D.add B.halfWidth B.halfWidth)) :=
    let hStep := oid_add_le_add_right R OD B.qEst (D.add B.qModel B.halfWidth) B.halfWidth hEstLe
    Eq.mp (congrArg (fun l => OD.ord.le l (D.add B.qModel (D.add B.halfWidth B.halfWidth))) (Eq.symm B.ci_upper_def))
      (Eq.mp (congrArg (OD.ord.le (D.add B.qEst B.halfWidth)) (D.add_assoc B.qModel B.halfWidth B.halfWidth)) hStep)
  let hLtTrue : OD.ord.lt (D.add B.qModel (D.add B.halfWidth B.halfWidth)) B.qTrue :=
    Eq.mp
      (congrArg (OD.ord.lt (D.add B.qModel (D.add B.halfWidth B.halfWidth))) (Eq.symm B.true_bias_decomp))
      (oid_add_lt_add_left R OD (D.add B.halfWidth B.halfWidth) B.sysBias B.qModel B.bias_exceeds_two_hw)
  let hUpperLtTrue : OD.ord.lt B.ciUpper B.qTrue :=
    oid_lt_of_le_of_lt R OD B.ciUpper (D.add B.qModel (D.add B.halfWidth B.halfWidth)) B.qTrue hUpperLe hLtTrue
  let hEscape : ¬ OD.ord.le B.qTrue (D.add B.qEst B.halfWidth) :=
    fun hIn =>
      OD.ord.lt_not_le B.ciUpper B.qTrue hUpperLtTrue
        (Eq.mp (congrArg (OD.ord.le B.qTrue) (Eq.symm B.ci_upper_def)) hIn)
  ⟨hCiValid, ⟨hBiasPos, ⟨hUpperLtTrue, hEscape⟩⟩⟩

-- =====================================================================
-- 高维数学基础扩展：局部层重叠粘合与莱布尼茨导子、外微分幂零与广义斯托克斯配对、
-- 参数形变非退化边界拓扑度不变性、黎曼正定度规零锥排除、可加测度、滤子鞅塔律期望守恒、
-- 光滑零二次变差与布朗正二次变差路径假设（及伊藤二阶漂移修正）、有限路径扩散反演待定及高维汇合定理
-- =====================================================================

/-- 局部层重叠粘合规格（Sheaf Overlap Gluing Spec）：严格区分满足层粘合公理的层规格（Sheaf）与一般无需满足粘合公理的预层（Presheaf），分离全局截面空间 Sec、局部坐标片截面空间 Patch 与共享重叠迹空间 Ov，对任意局部相容截面族 s1、s2 在重叠迹一致时给出唯一全局粘合截面。 -/
structure SheafOverlapGluingSpec (Sec : Type u) (Patch : Type v) (Ov : Type w) where
  restrict1 : Sec → Patch
  restrict2 : Sec → Patch
  ov1 : Patch → Ov
  ov2 : Patch → Ov
  glue : Patch → Patch → Sec
  overlap_compat : ∀ (g : Sec), ov1 (restrict1 g) = ov2 (restrict2 g)
  glue_left : ∀ (a : Patch) (b : Patch), ov1 a = ov2 b → restrict1 (glue a b) = a
  glue_right : ∀ (a : Patch) (b : Patch), ov1 a = ov2 b → restrict2 (glue a b) = b
  glue_unique :
    ∀ (a : Patch) (b : Patch) (g1 : Sec) (g2 : Sec),
      restrict1 g1 = a → restrict2 g1 = b →
      restrict1 g2 = a → restrict2 g2 = b →
      g1 = g2

/-- 非空见证：SheafOverlapGluingSpec 在三节点区间 {0,1} ∪ {1,2} 上存在满足全称层粘合公理的非退化实例。 -/
theorem sheafOverlapGluingSpec_nonempty :
    Nonempty (SheafOverlapGluingSpec (Int × Int × Int) (Int × Int) Int) :=
  ⟨{
    restrict1 := fun g => (g.1, g.2.1)
    restrict2 := fun g => (g.2.1, g.2.2)
    ov1 := fun p => p.2
    ov2 := fun p => p.1
    glue := fun a b => (a.1, (a.2, b.2))
    overlap_compat := fun _ => rfl
    glue_left := fun a _ _ => by cases a; rfl
    glue_right := fun a b h => by
      cases a with | mk a1 a2 =>
      cases b with | mk b1 b2 =>
      dsimp at h ⊢
      rw [h]
    glue_unique := fun _ _ g1 g2 h1L h1R h2L h2R => by
      cases g1 with | mk x1 r1 =>
      cases r1 with | mk y1 z1 =>
      cases g2 with | mk x2 r2 =>
      cases r2 with | mk y2 z2 =>
      dsimp at h1L h1R h2L h2R
      have hx : x1 = x2 := Eq.trans (congrArg Prod.fst h1L) (Eq.symm (congrArg Prod.fst h2L))
      have hy : y1 = y2 := Eq.trans (congrArg Prod.snd h1L) (Eq.symm (congrArg Prod.snd h2L))
      have hz : z1 = z2 := Eq.trans (congrArg Prod.snd h1R) (Eq.symm (congrArg Prod.snd h2R))
      rw [hx, hy, hz]
  }⟩

/-- 定理：在满足层粘合公理的层规格下，对任意两局部片截面 s1、s2，当其在重叠区迹映射相等时，粘合全局截面在两局部片上精确还原原截面、在重叠区单值一致，且任意满足双片限制的全局截面唯一等于该粘合截面。 -/
theorem sheaf_overlap_agreement_glues_unique_global_section
    (Sec : Type u) (Patch : Type v) (Ov : Type w)
    (S : SheafOverlapGluingSpec Sec Patch Ov)
    (s1 : Patch) (s2 : Patch)
    (hAgree : S.ov1 s1 = S.ov2 s2) :
    S.restrict1 (S.glue s1 s2) = s1 ∧
    S.restrict2 (S.glue s1 s2) = s2 ∧
    S.ov1 (S.restrict1 (S.glue s1 s2)) = S.ov2 (S.restrict2 (S.glue s1 s2)) ∧
    (∀ (g : Sec), S.restrict1 g = s1 → S.restrict2 g = s2 → g = S.glue s1 s2) :=
  let hL : S.restrict1 (S.glue s1 s2) = s1 := S.glue_left s1 s2 hAgree
  let hR : S.restrict2 (S.glue s1 s2) = s2 := S.glue_right s1 s2 hAgree
  let hOv : S.ov1 (S.restrict1 (S.glue s1 s2)) = S.ov2 (S.restrict2 (S.glue s1 s2)) :=
    S.overlap_compat (S.glue s1 s2)
  ⟨hL, ⟨hR, ⟨hOv, fun g hg1 hg2 => S.glue_unique s1 s2 g (S.glue s1 s2) hg1 hg2 hL hR⟩⟩⟩

/-- 交换整环上的纯代数莱布尼茨导子结构：无需极限即可表达一阶无穷小切向量与自动微分乘法求导律。 -/
structure LeibnizDerivationSpec (R : Type u) (D : IntegralDomain R) where
  deriv : R → R
  deriv_add : ∀ (a : R) (b : R), deriv (D.add a b) = D.add (deriv a) (deriv b)
  leibniz_mul : ∀ (a : R) (b : R), deriv (D.mul a b) = D.add (D.mul a (deriv b)) (D.mul (deriv a) b)

/-- 非空见证：LeibnizDerivationSpec 在整数整环上存在零导子实例。 -/
theorem leibnizDerivationSpec_nonempty :
    Nonempty (LeibnizDerivationSpec Int intIntegralDomain) :=
  ⟨{
    deriv := fun _ => 0
    deriv_add := fun _ _ => rfl
    leibniz_mul := fun a b => by
      dsimp [intIntegralDomain]
      simp
  }⟩

/-- 纯代数定理：交换整环上任意莱布尼茨导子必将零元映至零元，且满足平方项一阶切律 D(a·a) = a·D(a) + D(a)·a。 -/
theorem leibniz_derivation_zero_and_square_rule
    (R : Type u) (D : IntegralDomain R)
    (L : LeibnizDerivationSpec R D) (a : R) :
    L.deriv D.zero = D.zero ∧
    L.deriv (D.mul a a) = D.add (D.mul a (L.deriv a)) (D.mul (L.deriv a) a) :=
  let d0 : R := L.deriv D.zero
  let hDup : d0 = D.add d0 d0 :=
    Eq.trans (congrArg L.deriv (Eq.symm (D.add_zero D.zero))) (L.deriv_add D.zero D.zero)
  let hZeroEq : D.zero = d0 :=
    Eq.trans
      (Eq.symm (D.add_neg d0))
      (Eq.trans
        (congrArg (fun t => D.add t (D.neg d0)) hDup)
        (Eq.trans
          (D.add_assoc d0 d0 (D.neg d0))
          (Eq.trans
            (congrArg (fun t => D.add d0 t) (D.add_neg d0))
            (D.add_zero d0))))
  ⟨Eq.symm hZeroEq, L.leibniz_mul a a⟩

/-- 外微分复形与广义斯托克斯边界配对结构：刻画外微分幂零 d1(d0 f) = 0 与体—边对偶 ⟨d1 ω, Ω⟩ = ⟨ω, ∂Ω⟩。 -/
structure ExteriorStokesDualitySpec
    (Form0 : Type u0) (Form1 : Type u1) (Form2 : Type u2)
    (Chain1 : Type u3) (Chain2 : Type u4)
    (G : Type u5) (A : AdditiveCancelGroup G) where
  d0 : Form0 → Form1
  d1 : Form1 → Form2
  zeroForm2 : Form2
  bdry2 : Chain2 → Chain1
  pair1 : Form1 → Chain1 → G
  pair2 : Form2 → Chain2 → G
  d_nilpotent : ∀ (f : Form0), d1 (d0 f) = zeroForm2
  pair2_zero : ∀ (c : Chain2), pair2 zeroForm2 c = A.zero
  stokes_duality : ∀ (w : Form1) (c : Chain2), pair2 (d1 w) c = pair1 w (bdry2 c)

/-- 非空见证：ExteriorStokesDualitySpec 存在二维单纯形离散上链复形上的非零外微分与非零边界配对可满足实例。 -/
theorem exteriorStokesDualitySpec_nonempty :
    Nonempty (ExteriorStokesDualitySpec (Int × Int × Int) (Int × Int × Int) Int (Int × Int × Int) Int Int intAdditiveCancelGroup) :=
  ⟨{
    d0 := fun f => (f.2.1 + -f.1, f.2.2 + -f.2.1, f.1 + -f.2.2)
    d1 := fun w => w.1 + w.2.1 + w.2.2
    zeroForm2 := 0
    bdry2 := fun c => (c, c, c)
    pair1 := fun w e => w.1 * e.1 + w.2.1 * e.2.1 + w.2.2 * e.2.2
    pair2 := fun F c => F * c
    d_nilpotent := fun _ => by dsimp; omega
    pair2_zero := fun c => Int.zero_mul c
    stokes_duality := fun w c => by dsimp; rw [Int.add_mul, Int.add_mul]
  }⟩

/-- 微分流形定理：外微分幂零律与广义斯托克斯配对联合蕴涵任意恰当形式在二维链边界上的积分恒为零元，且保持一般体—边配对恒等。 -/
theorem exterior_nilpotent_stokes_exact_boundary_vanishes
    (Form0 : Type u0) (Form1 : Type u1) (Form2 : Type u2)
    (Chain1 : Type u3) (Chain2 : Type u4)
    (G : Type u5) (A : AdditiveCancelGroup G)
    (E : ExteriorStokesDualitySpec Form0 Form1 Form2 Chain1 Chain2 G A)
    (f : Form0) (w : Form1) (c : Chain2) :
    E.pair1 (E.d0 f) (E.bdry2 c) = A.zero ∧
    E.pair2 (E.d1 w) c = E.pair1 w (E.bdry2 c) :=
  ⟨Eq.trans
    (Eq.symm (E.stokes_duality (E.d0 f) c))
    (Eq.trans
      (congrArg (fun t => E.pair2 t c) (E.d_nilpotent f))
      (E.pair2_zero c)),
   E.stokes_duality w c⟩

/-- 参数形变非退化边界拓扑度结构：通过显式中间参数点与相邻局部不变性传递链刻画连续参数道路在边界无零点退化时拓扑不变量保持恒定。 -/
structure ContinuousDeformationDegreeSpec (Param : Type u) (Inv : Type v) where
  pStart : Param
  pMid : Param
  pEnd : Param
  inPath : Param → Prop
  noBdryZero : Param → Prop
  degreeOf : Param → Inv
  nodes_in_path : inPath pStart ∧ inPath pMid ∧ inPath pEnd
  step1_local_invariance : noBdryZero pStart → noBdryZero pMid → degreeOf pMid = degreeOf pStart
  step2_local_invariance : noBdryZero pMid → noBdryZero pEnd → degreeOf pEnd = degreeOf pMid

/-- 非空见证：ContinuousDeformationDegreeSpec 在离散整数参数集 [0, 2] 上存在越过退化边界后取相异拓扑度值（1 对 0）的三点传递可满足实例。 -/
theorem continuousDeformationDegreeSpec_nonempty :
    Nonempty (ContinuousDeformationDegreeSpec Int Int) :=
  ⟨{
    pStart := 0
    pMid := 1
    pEnd := 2
    inPath := fun p => (0 : Int) ≤ p ∧ p ≤ 2
    noBdryZero := fun p => p ≤ 2
    degreeOf := fun p => if p ≤ 2 then 1 else 0
    nodes_in_path := ⟨⟨by decide, by decide⟩, ⟨⟨by decide, by decide⟩, ⟨by decide, by decide⟩⟩⟩
    step1_local_invariance := fun _ _ => by decide
    step2_local_invariance := fun _ _ => by decide
  }⟩

/-- 微分拓扑定理：容许参数形变道路沿程（含起终点与中间点）满足边界非退化条件时，经相邻局部不变性传递链证得终点与起点的拓扑度不变量精确相等且两端无边界零点退化。 -/
theorem admissible_deformation_preserves_boundary_degree
    (Param : Type u) (Inv : Type v)
    (H : ContinuousDeformationDegreeSpec Param Inv)
    (hNoZero : ∀ (p : Param), H.inPath p → H.noBdryZero p) :
    H.degreeOf H.pEnd = H.degreeOf H.pStart ∧
    H.noBdryZero H.pStart ∧
    H.noBdryZero H.pEnd :=
  let hS : H.noBdryZero H.pStart := hNoZero H.pStart H.nodes_in_path.1
  let hM : H.noBdryZero H.pMid := hNoZero H.pMid H.nodes_in_path.2.1
  let hE : H.noBdryZero H.pEnd := hNoZero H.pEnd H.nodes_in_path.2.2
  let h1 : H.degreeOf H.pMid = H.degreeOf H.pStart := H.step1_local_invariance hS hM
  let h2 : H.degreeOf H.pEnd = H.degreeOf H.pMid := H.step2_local_invariance hM hE
  ⟨Eq.trans h2 h1, ⟨hS, hE⟩⟩

/-- 黎曼正定度规张量结构：在对称双线性度规张量之上附加严格正定性，与伪黎曼洛伦兹不定号度规构成对称分岔。 -/
structure RiemannianPositiveMetricSpec
    (V : Type u) (Val : Type v) (A : AdditiveCancelGroup Val) (O : OrderedValueDomain Val) where
  tensor : BilinearMetricTensorSpec V Val A
  zero_align : A.zero = O.zero
  pos_definite : ∀ (v : V), v ≠ tensor.zeroVec → O.lt O.zero (tensor.pair v v)

/-- 非空见证：RiemannianPositiveMetricSpec 在一维整数欧氏内积上存在严格正定实例。 -/
theorem riemannianPositiveMetricSpec_nonempty :
    Nonempty (RiemannianPositiveMetricSpec Int Int intAdditiveCancelGroup intOrderedValueDomain) :=
  ⟨{
    tensor := {
      zeroVec := 0
      vAdd := fun x y => x + y
      pair := fun x y => x * y
      pair_symm := fun x y => Int.mul_comm x y
      pair_zero_left := fun y => by
        dsimp [intAdditiveCancelGroup]
        simp
      pair_add_left := fun x1 x2 y => Int.add_mul x1 x2 y
    }
    zero_align := rfl
    pos_definite := fun v hNe => by
      dsimp [intOrderedValueDomain]
      have hSq : (0 : Int) ≤ v * v := int_nonneg_sq v
      have hProdNe : v * v ≠ 0 := fun hZ =>
        match int_no_zero_divisors_aux v v hZ with
        | Or.inl h0 => hNe h0
        | Or.inr h0 => hNe h0
      omega
  }⟩

/-- 黎曼几何定理：正定黎曼度规在零向量处归零，对一切非零切向量排除零长度类光零锥，并满足 g(v,v) = 0 蕴涵 v = 0。 -/
theorem riemannian_metric_excludes_nonzero_null_vectors
    (V : Type u) (Val : Type v) (A : AdditiveCancelGroup Val) (O : OrderedValueDomain Val)
    (R : RiemannianPositiveMetricSpec V Val A O) :
    R.tensor.pair R.tensor.zeroVec R.tensor.zeroVec = O.zero ∧
    (∀ (v : V), v ≠ R.tensor.zeroVec → R.tensor.pair v v ≠ A.zero) ∧
    (∀ (v : V), R.tensor.pair v v = A.zero → v = R.tensor.zeroVec) :=
  let hZeroVal : R.tensor.pair R.tensor.zeroVec R.tensor.zeroVec = O.zero :=
    Eq.trans (R.tensor.pair_zero_left R.tensor.zeroVec) R.zero_align
  let hNoNull : ∀ (v : V), v ≠ R.tensor.zeroVec → R.tensor.pair v v ≠ A.zero :=
    fun v hNe hEq =>
      let hLt : O.lt O.zero (R.tensor.pair v v) := R.pos_definite v hNe
      let hPairZero : R.tensor.pair v v = O.zero := Eq.trans hEq R.zero_align
      let hLe : O.le (R.tensor.pair v v) O.zero :=
        Eq.mp (congrArg (fun t => O.le t O.zero) (Eq.symm hPairZero)) (O.le_refl O.zero)
      O.lt_not_le O.zero (R.tensor.pair v v) hLt hLe
  ⟨hZeroVal,
   ⟨hNoNull,
    fun v hEq => Classical.byContradiction (fun hNe => hNoNull v hNe hEq)⟩⟩

/-- 非负有限可加测度空间结构：作为确定性连续介质积分弱形式与概率空间的共同纯数学测度上游。 -/
structure AdditiveMeasureSpaceSpec (Pt : Type u) (V : Type v) (O : OrderedValueDomain V) where
  meas : AbstractRegion Pt → V
  empty_zero : meas (fun _ => False) = O.zero
  nonneg : ∀ (E : AbstractRegion Pt), O.le O.zero (meas E)
  disjoint_add :
    ∀ (E1 : AbstractRegion Pt) (E2 : AbstractRegion Pt),
      Disjoint Pt E1 E2 → meas (DisjointUnion Pt E1 E2) = O.add (meas E1) (meas E2)

private noncomputable def intThreePointMass
    (w0 : Int) (w1 : Int) (w2 : Int) (E : AbstractRegion Int) : Int :=
  @ite Int (E 0) (Classical.propDecidable (E 0)) w0 0 +
  @ite Int (E 1) (Classical.propDecidable (E 1)) w1 0 +
  @ite Int (E 2) (Classical.propDecidable (E 2)) w2 0

private theorem intThreePointMass_empty
    (w0 : Int) (w1 : Int) (w2 : Int) :
    intThreePointMass w0 w1 w2 (fun _ => False) = 0 := by
  unfold intThreePointMass
  simp

private theorem intThreePointMass_nonneg
    (w0 : Int) (w1 : Int) (w2 : Int)
    (hw0 : (0 : Int) ≤ w0) (hw1 : (0 : Int) ≤ w1) (hw2 : (0 : Int) ≤ w2)
    (E : AbstractRegion Int) :
    (0 : Int) ≤ intThreePointMass w0 w1 w2 E := by
  unfold intThreePointMass
  have h0 : (0 : Int) ≤ @ite Int (E 0) (Classical.propDecidable (E 0)) w0 0 := by
    by_cases hp : E 0 <;> simp [hp, hw0]
  have h1 : (0 : Int) ≤ @ite Int (E 1) (Classical.propDecidable (E 1)) w1 0 := by
    by_cases hp : E 1 <;> simp [hp, hw1]
  have h2 : (0 : Int) ≤ @ite Int (E 2) (Classical.propDecidable (E 2)) w2 0 := by
    by_cases hp : E 2 <;> simp [hp, hw2]
  omega

private theorem intPointIndicator_disjoint
    (E1 : AbstractRegion Int) (E2 : AbstractRegion Int) (k : Int) (w : Int)
    (hDisj : Disjoint Int E1 E2) :
    @ite Int (DisjointUnion Int E1 E2 k) (Classical.propDecidable (DisjointUnion Int E1 E2 k)) w 0 =
      @ite Int (E1 k) (Classical.propDecidable (E1 k)) w 0 +
      @ite Int (E2 k) (Classical.propDecidable (E2 k)) w 0 := by
  dsimp [DisjointUnion]
  by_cases h1 : E1 k
  · have h2 : ¬ E2 k := hDisj k h1
    simp [h1, h2]
  · by_cases h2 : E2 k <;> simp [h1, h2]

private theorem intThreePointMass_disjoint_add
    (w0 : Int) (w1 : Int) (w2 : Int)
    (E1 : AbstractRegion Int) (E2 : AbstractRegion Int)
    (hDisj : Disjoint Int E1 E2) :
    intThreePointMass w0 w1 w2 (DisjointUnion Int E1 E2) =
      intThreePointMass w0 w1 w2 E1 + intThreePointMass w0 w1 w2 E2 := by
  unfold intThreePointMass
  rw [intPointIndicator_disjoint E1 E2 0 w0 hDisj,
      intPointIndicator_disjoint E1 E2 1 w1 hDisj,
      intPointIndicator_disjoint E1 E2 2 w2 hDisj]
  omega

/-- 非空见证：AdditiveMeasureSpaceSpec 存在三支撑点正权有限可加测度实例。 -/
theorem additiveMeasureSpaceSpec_nonempty :
    Nonempty (AdditiveMeasureSpaceSpec Int Int intOrderedValueDomain) :=
  ⟨{
    meas := intThreePointMass 2 3 5
    empty_zero := intThreePointMass_empty 2 3 5
    nonneg := intThreePointMass_nonneg 2 3 5 (by decide) (by decide) (by decide)
    disjoint_add := intThreePointMass_disjoint_add 2 3 5
  }⟩

/-- 测度论定理：非负有限可加测度对空集归零，且对任意不交扩张满足集合单调性 μ(E1) ≤ μ(E1 ⊔ Rest) 与非负性。 -/
theorem additive_measure_monotone_on_disjoint_extension
    (Pt : Type u) (V : Type v) (O : OrderedValueDomain V)
    (M : AdditiveMeasureSpaceSpec Pt V O)
    (E1 : AbstractRegion Pt) (Rest : AbstractRegion Pt)
    (hDisj : Disjoint Pt E1 Rest) :
    M.meas (fun _ => False) = O.zero ∧
    O.le (M.meas E1) (M.meas (DisjointUnion Pt E1 Rest)) ∧
    O.le O.zero (M.meas (DisjointUnion Pt E1 Rest)) :=
  let hRestGe0 : O.le O.zero (M.meas Rest) := M.nonneg Rest
  let hAddLe : O.le (M.meas E1) (O.add (M.meas E1) (M.meas Rest)) :=
    Eq.mp
      (congrArg (fun t => O.le t (O.add (M.meas E1) (M.meas Rest))) (O.add_zero (M.meas E1)))
      (O.add_le_add_left O.zero (M.meas Rest) (M.meas E1) hRestGe0)
  let hMono : O.le (M.meas E1) (M.meas (DisjointUnion Pt E1 Rest)) :=
    Eq.mp
      (congrArg (fun t => O.le (M.meas E1) t) (Eq.symm (M.disjoint_add E1 Rest hDisj)))
      hAddLe
  ⟨M.empty_zero, ⟨hMono, M.nonneg (DisjointUnion Pt E1 Rest)⟩⟩

/-- 单调滤子与鞅塔律结构：以单调信息流耦合索引化条件期望算子 condExp 与条件期望塔律，刻画随机过程的因果可知边界与多步无偏期望守恒。 -/
structure FilteredMartingaleSpec (Info : Type u) (G : Type v) (A : AdditiveCancelGroup G) where
  info0 : Info
  info1 : Info
  filtrationLe : Info → Info → Prop
  condExp : Info → G → G
  exp0 : G → G
  condExp1 : G → G
  m0 : G
  m1 : G
  m2 : G
  filtration_monotone : filtrationLe info0 info1
  exp0_def : exp0 = condExp info0
  condExp1_def : condExp1 = condExp info1
  exp0_add : ∀ (x : G) (y : G), exp0 (A.add x y) = A.add (exp0 x) (exp0 y)
  tower_law : ∀ (i0 : Info) (i1 : Info) (x : G), filtrationLe i0 i1 → condExp i0 (condExp i1 x) = condExp i0 x
  adapted0 : exp0 m0 = m0
  martingale_step1 : exp0 m1 = m0
  martingale_step2 : condExp1 m2 = m1

private theorem int3_add_assoc (a : Int × Int × Int) (b : Int × Int × Int) (c : Int × Int × Int) :
    ((a.1 + b.1) + c.1, ((a.2.1 + b.2.1) + c.2.1, (a.2.2 + b.2.2) + c.2.2)) =
      (a.1 + (b.1 + c.1), (a.2.1 + (b.2.1 + c.2.1), a.2.2 + (b.2.2 + c.2.2))) := by
  cases a with | mk a1 ar => cases ar with | mk a2 a3 =>
  cases b with | mk b1 br => cases br with | mk b2 b3 =>
  cases c with | mk c1 cr => cases cr with | mk c2 c3 =>
  dsimp
  rw [Int.add_assoc a1 b1 c1, Int.add_assoc a2 b2 c2, Int.add_assoc a3 b3 c3]

private theorem int3_add_comm (a : Int × Int × Int) (b : Int × Int × Int) :
    (a.1 + b.1, (a.2.1 + b.2.1, a.2.2 + b.2.2)) =
      (b.1 + a.1, (b.2.1 + a.2.1, b.2.2 + a.2.2)) := by
  cases a with | mk a1 ar => cases ar with | mk a2 a3 =>
  cases b with | mk b1 br => cases br with | mk b2 b3 =>
  dsimp
  rw [Int.add_comm a1 b1, Int.add_comm a2 b2, Int.add_comm a3 b3]

private theorem int3_add_zero (a : Int × Int × Int) :
    (a.1 + 0, (a.2.1 + 0, a.2.2 + 0)) = a := by
  cases a with | mk a1 ar => cases ar with | mk a2 a3 =>
  dsimp
  rw [Int.add_zero a1, Int.add_zero a2, Int.add_zero a3]

private theorem int3_zero_add (a : Int × Int × Int) :
    (0 + a.1, (0 + a.2.1, 0 + a.2.2)) = a := by
  cases a with | mk a1 ar => cases ar with | mk a2 a3 =>
  dsimp
  rw [Int.zero_add a1, Int.zero_add a2, Int.zero_add a3]

private theorem int3_add_neg (a : Int × Int × Int) :
    (a.1 + -a.1, (a.2.1 + -a.2.1, a.2.2 + -a.2.2)) = ((0 : Int), ((0 : Int), (0 : Int))) := by
  cases a with | mk a1 ar => cases ar with | mk a2 a3 =>
  dsimp
  rw [Int.add_right_neg a1, Int.add_right_neg a2, Int.add_right_neg a3]

private def int3MartingaleGroup : AdditiveCancelGroup (Int × Int × Int) := {
  zero := (0, 0, 0)
  add := fun a b => (a.1 + b.1, (a.2.1 + b.2.1, a.2.2 + b.2.2))
  neg := fun a => (-a.1, (-a.2.1, -a.2.2))
  add_assoc := int3_add_assoc
  add_comm := int3_add_comm
  add_zero := int3_add_zero
  zero_add := int3_zero_add
  add_neg := int3_add_neg
}

/-- 非空见证：FilteredMartingaleSpec 存在含非零两步随机增量的三维分级投影真鞅实例。 -/
theorem filteredMartingaleSpec_nonempty :
    Nonempty (FilteredMartingaleSpec Nat (Int × Int × Int) int3MartingaleGroup) :=
  let ce : Nat → (Int × Int × Int) → (Int × Int × Int) :=
    fun i x => if i = 0 then (x.1, (0, 0)) else if i = 1 then (x.1, (x.2.1, 0)) else x
  ⟨{
    info0 := 0
    info1 := 1
    filtrationLe := fun a b => a ≤ b
    condExp := ce
    exp0 := ce 0
    condExp1 := ce 1
    m0 := (2, (0, 0))
    m1 := (2, (3, 0))
    m2 := (2, (3, -5))
    filtration_monotone := by decide
    exp0_def := rfl
    condExp1_def := rfl
    exp0_add := fun _ _ => rfl
    tower_law := fun i0 i1 x hle => by
      cases x with | mk x1 xr => cases xr with | mk x2 x3 =>
      dsimp [ce]
      by_cases h0 : i0 = 0
      · subst h0
        by_cases h1 : i1 = 0
        · simp [h1]
        · by_cases h1b : i1 = 1 <;> simp [h1, h1b]
      · by_cases h0b : i0 = 1
        · subst h0b
          have h1not0 : i1 ≠ 0 := by omega
          by_cases h1b : i1 = 1 <;> simp [h1not0, h1b]
        · have h1not0 : i1 ≠ 0 := by omega
          have h1not1 : i1 ≠ 1 := by omega
          simp [h0, h0b, h1not0, h1not1]
    adapted0 := rfl
    martingale_step1 := rfl
    martingale_step2 := rfl
  }⟩

/-- 鞅论定理：在单调滤子与条件期望塔律下，两步鞅满足全期望守恒 E0[M2] = M0，且由条件期望加性与群逆元导出两步净增量条件期望归零。 -/
theorem filtered_martingale_tower_expectation_conservation
    (Info : Type u) (G : Type v) (A : AdditiveCancelGroup G)
    (F : FilteredMartingaleSpec Info G A) :
    F.filtrationLe F.info0 F.info1 ∧
    F.exp0 F.m2 = F.m0 ∧
    F.exp0 (A.add F.m2 (A.neg F.m0)) = A.zero :=
  let hTowerAt01 : F.exp0 (F.condExp1 F.m2) = F.exp0 F.m2 :=
    Eq.trans
      (congrArg (fun f => f (F.condExp1 F.m2)) F.exp0_def)
      (Eq.trans
        (congrArg (fun g => F.condExp F.info0 (g F.m2)) F.condExp1_def)
        (Eq.trans
          (F.tower_law F.info0 F.info1 F.m2 F.filtration_monotone)
          (congrArg (fun f => f F.m2) (Eq.symm F.exp0_def))))
  let hExp2 : F.exp0 F.m2 = F.m0 :=
    Eq.trans
      (Eq.symm hTowerAt01)
      (Eq.trans (congrArg F.exp0 F.martingale_step2) F.martingale_step1)
  let hNegM0 : F.exp0 (A.neg F.m0) = A.neg (F.exp0 F.m0) :=
    group_add_proj_neg G A F.exp0 F.exp0_add F.m0
  let hIncZero : F.exp0 (A.add F.m2 (A.neg F.m0)) = A.zero :=
    Eq.trans
      (F.exp0_add F.m2 (A.neg F.m0))
      (Eq.trans
        (congrArg (fun t => A.add (F.exp0 F.m2) t) hNegM0)
        (Eq.trans
          (congrArg (fun t => A.add t (A.neg (F.exp0 F.m0))) hExp2)
          (Eq.trans
            (congrArg (fun t => A.add F.m0 (A.neg t)) F.adapted0)
            (A.add_neg F.m0))))
  ⟨F.filtration_monotone, ⟨hExp2, hIncZero⟩⟩

private theorem repeatAdd_zero_val
    (V : Type u) (O : OrderedValueDomain V) :
    ∀ (k : Nat), repeatAdd V O k O.zero = O.zero
  | 0 => rfl
  | Nat.succ n =>
    Eq.trans
      (congrArg (O.add O.zero) (repeatAdd_zero_val V O n))
      (O.add_zero O.zero)

/-- 光滑有界变差零二次变差路径可选建模假设：正时间步经光滑路径步长映射 qvOfStep 给出零二次变差，二阶伊藤漂移算子受线性斜率包络支配，从而推导出一阶链式法则生效且二阶伊藤修正归零（与布朗正二次变差在同一路径上互斥）。 -/
structure SmoothZeroQuadVarHyp (V : Type u) (O : OrderedValueDomain V) where
  dt : V
  quadVar : V
  qvOfStep : V → V
  itoSecondDrift : V → V
  driftSlope : Nat
  dt_pos : O.lt O.zero dt
  qv_at_dt : quadVar = qvOfStep dt
  smooth_step_zero_qv : ∀ (t : V), O.lt O.zero t → qvOfStep t = O.zero
  drift_nonneg : ∀ (q : V), O.le O.zero q → O.le O.zero (itoSecondDrift q)
  drift_linear_upper : ∀ (q : V), O.le O.zero q → O.le (itoSecondDrift q) (repeatAdd V O driftSlope q)

/-- 非空见证：SmoothZeroQuadVarHyp 存在非恒零步长映射与斜率 2 二阶漂移算子的可满足实例。 -/
theorem smoothZeroQuadVarHyp_nonempty :
    Nonempty (SmoothZeroQuadVarHyp Int intOrderedValueDomain) :=
  ⟨{
    dt := 1
    quadVar := 0
    qvOfStep := fun t => if 0 < t then 0 else t
    itoSecondDrift := fun q => 2 * q
    driftSlope := 2
    dt_pos := by decide
    qv_at_dt := by decide
    smooth_step_zero_qv := fun t ht => by dsimp [intOrderedValueDomain] at ht; simp [ht]
    drift_nonneg := fun q hq => by dsimp [intOrderedValueDomain] at hq ⊢; omega
    drift_linear_upper := fun q _ => by dsimp [repeatAdd, intOrderedValueDomain]; omega
  }⟩

/-- 条件定理：光滑有界变差零二次变差路径假设下，由正时间步长与光滑零变差律导出二次变差为零，并由漂移算子非负与线性上界夹逼导出二阶伊藤修正项精确归零。 -/
theorem smooth_zero_qv_eliminates_second_order_ito_drift
    (V : Type u) (O : OrderedValueDomain V)
    (H : SmoothZeroQuadVarHyp V O) :
    O.lt O.zero H.dt ∧ H.quadVar = O.zero ∧ H.itoSecondDrift H.quadVar = O.zero :=
  let hQvZero : H.quadVar = O.zero :=
    Eq.trans H.qv_at_dt (H.smooth_step_zero_qv H.dt H.dt_pos)
  let hZeroRefl : O.le O.zero O.zero := O.le_refl O.zero
  let hDriftGe0 : O.le O.zero (H.itoSecondDrift O.zero) := H.drift_nonneg O.zero hZeroRefl
  let hDriftLe0 : O.le (H.itoSecondDrift O.zero) O.zero :=
    Eq.mp
      (congrArg (O.le (H.itoSecondDrift O.zero)) (repeatAdd_zero_val V O H.driftSlope))
      (H.drift_linear_upper O.zero hZeroRefl)
  let hDriftAt0 : H.itoSecondDrift O.zero = O.zero :=
    O.le_antisymm (H.itoSecondDrift O.zero) O.zero hDriftLe0 hDriftGe0
  ⟨H.dt_pos,
   ⟨hQvZero,
    Eq.trans (congrArg H.itoSecondDrift hQvZero) hDriftAt0⟩⟩

/-- 布朗粗糙路径非零二次变差可选建模假设：正时间步内经一般正扩散尺度映射 diffusivityMap 给出正二次变差，分别经非退化曲率映射 curvatureMap 导出非零二阶伊藤修正项 itoSecondOrderDrift，并与独立映射 stratCouplingMap 导出的斯特拉托诺维奇—伊藤转换偏移 stratToItoShift 严格分立。 -/
structure BrownianPositiveQuadVarHyp
    (G : Type u) (A : AdditiveCancelGroup G) (V : Type v) (O : OrderedValueDomain V) where
  dt : V
  quadVar : V
  diffusivityMap : V → V
  curvatureMap : V → G
  stratCouplingMap : V → G
  itoSecondOrderDrift : G
  stratToItoShift : G
  dt_pos : O.lt O.zero dt
  diffusivity_pos : ∀ (t : V), O.lt O.zero t → O.lt O.zero (diffusivityMap t)
  qv_scales_dt : quadVar = diffusivityMap dt
  curvature_pos_nonzero : ∀ (q : V), O.lt O.zero q → curvatureMap q ≠ A.zero
  ito_drift_from_qv : itoSecondOrderDrift = curvatureMap quadVar
  strat_shift_from_qv : stratToItoShift = stratCouplingMap quadVar

/-- 非空见证：BrownianPositiveQuadVarHyp 存在非单位扩散尺度且二阶伊藤漂移与斯特拉托诺维奇转换偏移相异的可满足实例。 -/
theorem brownianPositiveQuadVarHyp_nonempty :
    Nonempty (BrownianPositiveQuadVarHyp Int intAdditiveCancelGroup Int intOrderedValueDomain) :=
  ⟨{
    dt := 1
    quadVar := 3
    diffusivityMap := fun t => 3 * t
    curvatureMap := fun q => 2 * q
    stratCouplingMap := fun q => q
    itoSecondOrderDrift := 6
    stratToItoShift := 3
    dt_pos := by decide
    diffusivity_pos := fun t ht => by
      dsimp [intOrderedValueDomain] at ht ⊢
      omega
    qv_scales_dt := by decide
    curvature_pos_nonzero := fun q hq => by
      dsimp [intOrderedValueDomain, intAdditiveCancelGroup] at hq ⊢
      omega
    ito_drift_from_qv := by decide
    strat_shift_from_qv := by decide
  }⟩

/-- 条件定理：布朗非零二次变差假设下，由步长严格为正与正扩散映射推出二次变差严格为正、二阶伊藤修正项非零，并分别给出含二阶伊藤项增量与含斯特拉托诺维奇转换偏移增量相对一阶光滑增量的精确分离差值。 -/
theorem brownian_positive_qv_forces_nonzero_ito_correction
    (G : Type u) (A : AdditiveCancelGroup G) (V : Type v) (O : OrderedValueDomain V)
    (B : BrownianPositiveQuadVarHyp G A V O) (firstOrderInc : G) :
    O.lt O.zero B.quadVar ∧
    B.quadVar ≠ O.zero ∧
    B.itoSecondOrderDrift ≠ A.zero ∧
    A.add (A.add firstOrderInc B.itoSecondOrderDrift) (A.neg firstOrderInc) = B.curvatureMap B.quadVar ∧
    A.add (A.add firstOrderInc B.stratToItoShift) (A.neg firstOrderInc) = B.stratCouplingMap B.quadVar :=
  let hDiffPos : O.lt O.zero (B.diffusivityMap B.dt) := B.diffusivity_pos B.dt B.dt_pos
  let hQvPos : O.lt O.zero B.quadVar :=
    Eq.mp (congrArg (O.lt O.zero) (Eq.symm B.qv_scales_dt)) hDiffPos
  let hQvNeZero : B.quadVar ≠ O.zero :=
    fun hZ =>
      let hLe0 : O.le B.quadVar O.zero :=
        Eq.mp (congrArg (fun t => O.le t O.zero) (Eq.symm hZ)) (O.le_refl O.zero)
      O.lt_not_le O.zero B.quadVar hQvPos hLe0
  let hCurvNeZero : B.curvatureMap B.quadVar ≠ A.zero :=
    B.curvature_pos_nonzero B.quadVar hQvPos
  let hDriftNeZero : B.itoSecondOrderDrift ≠ A.zero :=
    Eq.mp (congrArg (fun t => t ≠ A.zero) (Eq.symm B.ito_drift_from_qv)) hCurvNeZero
  let hCancel : ∀ (delta : G), A.add (A.add firstOrderInc delta) (A.neg firstOrderInc) = delta :=
    fun delta =>
      Eq.trans
        (congrArg (fun t => A.add t (A.neg firstOrderInc)) (A.add_comm firstOrderInc delta))
        (Eq.trans
          (A.add_assoc delta firstOrderInc (A.neg firstOrderInc))
          (Eq.trans
            (congrArg (fun t => A.add delta t) (A.add_neg firstOrderInc))
            (A.add_zero delta)))
  let hItoDiff : A.add (A.add firstOrderInc B.itoSecondOrderDrift) (A.neg firstOrderInc) = B.curvatureMap B.quadVar :=
    Eq.trans (hCancel B.itoSecondOrderDrift) B.ito_drift_from_qv
  let hStratDiff : A.add (A.add firstOrderInc B.stratToItoShift) (A.neg firstOrderInc) = B.stratCouplingMap B.quadVar :=
    Eq.trans (hCancel B.stratToItoShift) B.strat_shift_from_qv
  ⟨hQvPos, ⟨hQvNeZero, ⟨hDriftNeZero, ⟨hItoDiff, hStratDiff⟩⟩⟩⟩

/-- 测度论结构：有限维边缘投影下两相异非负有限可加测度同像不可分骨架（纯测度论与商映射耦合，零工程采样词）。 -/
structure MarginalProjectionMeasureIndistinguishableSpec
    (Pt : Type u) (V : Type v) (O : OrderedValueDomain V) (Marginal : Type w) where
  lawA : AdditiveMeasureSpaceSpec Pt V O
  lawB : AdditiveMeasureSpaceSpec Pt V O
  marginalProj : AdditiveMeasureSpaceSpec Pt V O → Marginal
  targetEvent : AbstractRegion Pt
  same_marginal : marginalProj lawA = marginalProj lawB
  distinct_target_meas : lawA.meas targetEvent ≠ lawB.meas targetEvent

/-- 非空见证：MarginalProjectionMeasureIndistinguishableSpec 存在总质量均为 100、核心边缘质量均为 80 而极端尾区测度分别为 0 与 5 的两非零离散整数测度可满足实例。 -/
theorem marginalProjectionMeasureIndistinguishableSpec_nonempty :
    Nonempty (MarginalProjectionMeasureIndistinguishableSpec Int Int intOrderedValueDomain (Int × Int)) :=
  let lawTailZero : AdditiveMeasureSpaceSpec Int Int intOrderedValueDomain := {
    meas := intThreePointMass 80 20 0
    empty_zero := intThreePointMass_empty 80 20 0
    nonneg := intThreePointMass_nonneg 80 20 0 (by decide) (by decide) (by decide)
    disjoint_add := intThreePointMass_disjoint_add 80 20 0
  }
  let lawTailPos : AdditiveMeasureSpaceSpec Int Int intOrderedValueDomain := {
    meas := intThreePointMass 80 15 5
    empty_zero := intThreePointMass_empty 80 15 5
    nonneg := intThreePointMass_nonneg 80 15 5 (by decide) (by decide) (by decide)
    disjoint_add := intThreePointMass_disjoint_add 80 15 5
  }
  ⟨{
    lawA := lawTailZero
    lawB := lawTailPos
    marginalProj := fun L => (L.meas (fun x => x = 0), L.meas (fun _ => True))
    targetEvent := fun x => x = 2
    same_marginal := by
      simp [lawTailZero, lawTailPos, intThreePointMass]
    distinct_target_meas := by
      simp [lawTailZero, lawTailPos, intThreePointMass]
  }⟩

/-- 纯测度论定理：两非负有限可加测度在目标事件及其不交扩张上均满足单调性，且当二者具有相同有限维边缘投影而对目标事件测度相异时，任何经边缘投影拉回分解的判据均无法等价区分目标事件测度。 -/
theorem marginal_projection_measure_indistinguishable
    (Pt : Type u) (V : Type v) (O : OrderedValueDomain V) (Marginal : Type w)
    (S : MarginalProjectionMeasureIndistinguishableSpec Pt V O Marginal)
    (Rest : AbstractRegion Pt)
    (hDisj : Disjoint Pt S.targetEvent Rest)
    (pred : AdditiveMeasureSpaceSpec Pt V O → Prop)
    (hFac : FactorsThrough (AdditiveMeasureSpaceSpec Pt V O) Marginal S.marginalProj pred) :
    O.le (S.lawA.meas S.targetEvent) (S.lawA.meas (DisjointUnion Pt S.targetEvent Rest)) ∧
    O.le (S.lawB.meas S.targetEvent) (S.lawB.meas (DisjointUnion Pt S.targetEvent Rest)) ∧
    ¬ (∀ (L : AdditiveMeasureSpaceSpec Pt V O), pred L ↔ L.meas S.targetEvent = S.lawA.meas S.targetEvent) :=
  let hMonoA := (additive_measure_monotone_on_disjoint_extension Pt V O S.lawA S.targetEvent Rest hDisj).2.1
  let hMonoB := (additive_measure_monotone_on_disjoint_extension Pt V O S.lawB S.targetEvent Rest hDisj).2.1
  let ch : ManyToOneChannel (AdditiveMeasureSpaceSpec Pt V O) Marginal := {
    proj := S.marginalProj
    target := fun L => L.meas S.targetEvent = S.lawA.meas S.targetEvent
    xPos := S.lawA
    xNeg := S.lawB
    same_image := S.same_marginal
    pos_holds := rfl
    neg_fails := fun hEq => S.distinct_target_meas (Eq.symm hEq)
  }
  ⟨hMonoA, ⟨hMonoB, many_to_one_indistinguishable (AdditiveMeasureSpaceSpec Pt V O) Marginal ch pred hFac⟩⟩

/-- 微分几何与代数多态结构：切空间上的对称半正定双线性张量型（复用 BilinearMetricTensorSpec 的向量加法与双线性公理，承接各向异性输运与阻力耗散张量）。 -/
structure SymmetricBilinearFormSpec
    (Vec : Type u) (R : Type v) (OD : OrderedIntegralDomain R) where
  tensor : BilinearMetricTensorSpec Vec R (integralDomainToGroup R OD.domain)
  psd : ∀ (u : Vec), OD.ord.le OD.ord.zero (tensor.pair u u)

/-- 非空见证：SymmetricBilinearFormSpec 在一维整数平方型上存在可满足实例。 -/
theorem symmetricBilinearFormSpec_nonempty :
    Nonempty (SymmetricBilinearFormSpec Int Int intOrderedIntegralDomain) :=
  ⟨{
    tensor := {
      zeroVec := 0
      vAdd := fun x y => x + y
      pair := fun x y => x * y
      pair_symm := Int.mul_comm
      pair_zero_left := int_mul_zero_left_aux
      pair_add_left := fun u w z => Int.add_mul u w z
    }
    psd := int_nonneg_sq
  }⟩

private theorem list_map_congr_mem
    (α : Type u) (β : Type v) (f : α → β) (g : α → β) :
    ∀ (xs : List α), (∀ (x : α), List.Mem x xs → f x = g x) → List.map f xs = List.map g xs
  | [], _ => rfl
  | x :: xs, h =>
    Eq.trans
      (congrArg (fun y => y :: List.map f xs) (h x (List.Mem.head xs)))
      (congrArg (fun ys => g x :: ys) (list_map_congr_mem α β f g xs (fun z hz => h z (List.Mem.tail x hz))))

/-- 理性力学跨结构耦合定理：代表体元三尺度分离假设与半正定耗散输运假设同域耦合对称半正定各向异性张量型时，同步排除亚体元退化，对区域内每点合成速度场 vel1 + vel2 将耗散率逐点展开为交叉项恒等式 R(u1,u1) + 2 R(u1,u2) + R(u2,u2) 并保持非负，且代表体元积分耗散精确等于张量二次型和并保持非负。 -/
theorem rev_scale_separated_anisotropic_tensor_dissipation
    (Pt : Type u) (Vec : Type w) (R : Type v) (OD : OrderedIntegralDomain R)
    (hRev : PositiveMeasureRevHyp Pt R OD.ord)
    (hTrans : SemidefiniteTransportHyp Pt R OD.ord)
    (T : SymmetricBilinearFormSpec Vec R OD)
    (vel1 : Pt → Vec) (vel2 : Pt → Vec)
    (hRegEq : hRev.region = hTrans.region)
    (hDissLaw : ∀ (p : Pt), hTrans.region.inRegion p →
      hTrans.dissRate p = T.tensor.pair (T.tensor.vAdd (vel1 p) (vel2 p)) (T.tensor.vAdd (vel1 p) (vel2 p)))
    (pts : List Pt) (hPts : ∀ (p : Pt), List.Mem p pts → hRev.region.inRegion p) :
    OD.ord.lt hRev.vMicro hRev.vRev ∧
    OD.ord.lt hRev.vRev hRev.vMacro ∧
    hRev.region.volOf hRev.region.inRegion ≠ OD.ord.zero ∧
    (∀ (p : Pt), hRev.region.inRegion p →
      hTrans.dissRate p =
        OD.domain.add
          (OD.domain.add (T.tensor.pair (vel1 p) (vel1 p))
            (OD.domain.add (T.tensor.pair (vel1 p) (vel2 p)) (T.tensor.pair (vel1 p) (vel2 p))))
          (T.tensor.pair (vel2 p) (vel2 p)) ∧
      OD.ord.le OD.ord.zero (hTrans.dissRate p)) ∧
    sumList R OD.ord (List.map hTrans.dissRate pts) =
      sumList R OD.ord (List.map (fun p => T.tensor.pair (T.tensor.vAdd (vel1 p) (vel2 p)) (T.tensor.vAdd (vel1 p) (vel2 p))) pts) ∧
    OD.ord.le OD.ord.zero (sumList R OD.ord (List.map hTrans.dissRate pts)) := by
  let D := OD.domain
  have hRevRes := positive_rev_excludes_subscale_volume Pt R OD.ord hRev
  have hPairAddRight : ∀ (z : Vec) (u : Vec) (w : Vec),
      T.tensor.pair z (T.tensor.vAdd u w) = D.add (T.tensor.pair z u) (T.tensor.pair z w) := fun z u w =>
    Eq.trans (T.tensor.pair_symm z (T.tensor.vAdd u w))
      (Eq.trans (T.tensor.pair_add_left u w z)
        (Eq.trans
          (congrArg (fun t => D.add t (T.tensor.pair w z)) (T.tensor.pair_symm u z))
          (congrArg (fun t => D.add (T.tensor.pair z u) t) (T.tensor.pair_symm w z))))
  have hExpandAt : ∀ (p : Pt),
      T.tensor.pair (T.tensor.vAdd (vel1 p) (vel2 p)) (T.tensor.vAdd (vel1 p) (vel2 p)) =
      D.add
        (D.add (T.tensor.pair (vel1 p) (vel1 p))
          (D.add (T.tensor.pair (vel1 p) (vel2 p)) (T.tensor.pair (vel1 p) (vel2 p))))
        (T.tensor.pair (vel2 p) (vel2 p)) := fun p => by
    let u1 := vel1 p
    let u2 := vel2 p
    calc
      T.tensor.pair (T.tensor.vAdd u1 u2) (T.tensor.vAdd u1 u2)
          = D.add (T.tensor.pair u1 (T.tensor.vAdd u1 u2)) (T.tensor.pair u2 (T.tensor.vAdd u1 u2)) :=
            T.tensor.pair_add_left u1 u2 (T.tensor.vAdd u1 u2)
      _ = D.add (D.add (T.tensor.pair u1 u1) (T.tensor.pair u1 u2))
                (D.add (T.tensor.pair u2 u1) (T.tensor.pair u2 u2)) := by
            rw [hPairAddRight u1 u1 u2, hPairAddRight u2 u1 u2]
      _ = D.add (D.add (T.tensor.pair u1 u1) (T.tensor.pair u1 u2))
                (D.add (T.tensor.pair u1 u2) (T.tensor.pair u2 u2)) := by
            rw [T.tensor.pair_symm u2 u1]
      _ = D.add (D.add (D.add (T.tensor.pair u1 u1) (T.tensor.pair u1 u2)) (T.tensor.pair u1 u2))
                (T.tensor.pair u2 u2) :=
            Eq.symm (D.add_assoc (D.add (T.tensor.pair u1 u1) (T.tensor.pair u1 u2)) (T.tensor.pair u1 u2) (T.tensor.pair u2 u2))
      _ = D.add (D.add (T.tensor.pair u1 u1) (D.add (T.tensor.pair u1 u2) (T.tensor.pair u1 u2)))
                (T.tensor.pair u2 u2) :=
            congrArg (fun t => D.add t (T.tensor.pair u2 u2))
              (D.add_assoc (T.tensor.pair u1 u1) (T.tensor.pair u1 u2) (T.tensor.pair u1 u2))
  have hPointwise : ∀ (p : Pt), hRev.region.inRegion p →
      hTrans.dissRate p =
        D.add
          (D.add (T.tensor.pair (vel1 p) (vel1 p))
            (D.add (T.tensor.pair (vel1 p) (vel2 p)) (T.tensor.pair (vel1 p) (vel2 p))))
          (T.tensor.pair (vel2 p) (vel2 p)) ∧
      OD.ord.le OD.ord.zero (hTrans.dissRate p) := fun p hp =>
    let hpT : hTrans.region.inRegion p := Eq.mp (congrArg (fun reg => reg.inRegion p) hRegEq) hp
    let hEqP : hTrans.dissRate p = T.tensor.pair (T.tensor.vAdd (vel1 p) (vel2 p)) (T.tensor.vAdd (vel1 p) (vel2 p)) :=
      hDissLaw p hpT
    ⟨Eq.trans hEqP (hExpandAt p),
     Eq.mp (congrArg (fun t => OD.ord.le OD.ord.zero t) (Eq.symm hEqP)) (T.psd (T.tensor.vAdd (vel1 p) (vel2 p)))⟩
  have hPtsTrans : ∀ (p : Pt), List.Mem p pts → hTrans.region.inRegion p :=
    fun p hp => Eq.mp (congrArg (fun reg => reg.inRegion p) hRegEq) (hPts p hp)
  have hIntNonneg : OD.ord.le OD.ord.zero (sumList R OD.ord (List.map hTrans.dissRate pts)) :=
    (semidefinite_transport_integrated_nonneg Pt R OD.ord hTrans pts hPtsTrans).1
  have hMapEq :
      List.map hTrans.dissRate pts =
      List.map (fun p => T.tensor.pair (T.tensor.vAdd (vel1 p) (vel2 p)) (T.tensor.vAdd (vel1 p) (vel2 p))) pts :=
    list_map_congr_mem Pt R hTrans.dissRate
      (fun p => T.tensor.pair (T.tensor.vAdd (vel1 p) (vel2 p)) (T.tensor.vAdd (vel1 p) (vel2 p))) pts
      (fun p hp => hDissLaw p (hPtsTrans p hp))
  have hSumEq :
      sumList R OD.ord (List.map hTrans.dissRate pts) =
      sumList R OD.ord (List.map (fun p => T.tensor.pair (T.tensor.vAdd (vel1 p) (vel2 p)) (T.tensor.vAdd (vel1 p) (vel2 p))) pts) :=
    congrArg (sumList R OD.ord) hMapEq
  exact ⟨hRevRes.1, ⟨hRevRes.2.1, ⟨hRevRes.2.2.2.2, ⟨hPointwise, ⟨hSumEq, hIntNonneg⟩⟩⟩⟩⟩

/-- 高维汇合耦合综合定理：在全局截面 Sec、局部坐标片 Patch 与共享交换群重叠迹 G 上，对满足层粘合公理的层规格 S 及任意局部截面对 s1、s2，由全局 C^0 连续参考空间的零界面跃度导出两局部片截面重叠迹相容，粘合出还原双片并匹配左右参考迹的唯一全局截面。再将共享内界面跃度盒链 cIface 的回环边界通量耦合至粘合截面双侧重叠迹差，经广义斯托克斯对偶导出共享内界面跃度盒外微分积分归零，同步保持恰当形式边界归零、分片间断检出与最细层偏移分解。 -/
theorem sheaf_stokes_c0_single_valued_synthesis
    (Form0 : Type u0) (Form1 : Type u1) (Form2 : Type u2)
    (Chain1 : Type u3) (Chain2 : Type u4)
    (Sec : Type u5) (Patch : Type u6)
    (G : Type u7) (A : AdditiveCancelGroup G) (V : Type u8) (O : OrderedValueDomain V)
    (S : SheafOverlapGluingSpec Sec Patch G)
    (s1 : Patch) (s2 : Patch)
    (E : ExteriorStokesDualitySpec Form0 Form1 Form2 Chain1 Chain2 G A)
    (f : Form0) (w : Form1) (cIface : Chain2)
    (R : ContinuousC0ProjectedReferenceSpec G A V O)
    (hLeftLink : S.ov1 s1 = R.refLeft)
    (hRightLink : S.ov2 s2 = R.refRight)
    (hStokesFluxLink : E.pair1 w (E.bdry2 cIface) =
      A.add (S.ov1 (S.restrict1 (S.glue s1 s2))) (A.neg (S.ov2 (S.restrict2 (S.glue s1 s2)))))
    (uLevel : G) (uFinest : G) (uPlus : G) (uMinus : G)
    (hJump : A.add uPlus (A.neg uMinus) ≠ A.zero) :
    S.restrict1 (S.glue s1 s2) = s1 ∧
    S.restrict2 (S.glue s1 s2) = s2 ∧
    S.ov1 (S.restrict1 (S.glue s1 s2)) = R.refLeft ∧
    S.ov2 (S.restrict2 (S.glue s1 s2)) = R.refRight ∧
    (∀ (g : Sec), S.restrict1 g = s1 → S.restrict2 g = s2 → g = S.glue s1 s2) ∧
    E.pair1 (E.d0 f) (E.bdry2 cIface) = A.zero ∧
    E.pair2 (E.d1 w) cIface = E.pair1 w (E.bdry2 cIface) ∧
    E.pair2 (E.d1 w) cIface = A.zero ∧
    A.add R.refLeft (A.neg R.refRight) = A.zero ∧
    O.le O.zero R.refResidual ∧
    O.le R.refResidual R.deltaFloor ∧
    ¬ (A.add uPlus (A.neg R.refLeft) = A.zero ∧ A.add uMinus (A.neg R.refRight) = A.zero) ∧
    A.add uLevel (A.neg R.uRef) =
      A.add (A.add uLevel (A.neg uFinest)) (A.neg (A.add R.uRef (A.neg uFinest))) :=
  let hC0 := continuous_c0_reference_exposes_jump_and_decomposes_finest_shift G A V O R uLevel uFinest uPlus uMinus hJump
  let hRefEq : R.refLeft = R.refRight := group_eq_of_add_neg_zero G A R.refLeft R.refRight hC0.1
  let hAgree : S.ov1 s1 = S.ov2 s2 :=
    Eq.trans hLeftLink (Eq.trans hRefEq (Eq.symm hRightLink))
  let hGlue := sheaf_overlap_agreement_glues_unique_global_section Sec Patch G S s1 s2 hAgree
  let hOvL : S.ov1 (S.restrict1 (S.glue s1 s2)) = R.refLeft :=
    Eq.trans (congrArg S.ov1 hGlue.1) hLeftLink
  let hOvR : S.ov2 (S.restrict2 (S.glue s1 s2)) = R.refRight :=
    Eq.trans (congrArg S.ov2 hGlue.2.1) hRightLink
  let hStokes := exterior_nilpotent_stokes_exact_boundary_vanishes Form0 Form1 Form2 Chain1 Chain2 G A E f w cIface
  let hIfaceJumpZero :
      A.add (S.ov1 (S.restrict1 (S.glue s1 s2))) (A.neg (S.ov2 (S.restrict2 (S.glue s1 s2)))) = A.zero :=
    Eq.trans
      (congrArg (fun t => A.add t (A.neg (S.ov2 (S.restrict2 (S.glue s1 s2))))) hOvL)
      (Eq.trans
        (congrArg (fun t => A.add R.refLeft (A.neg t)) hOvR)
        hC0.1)
  let hStokesIfaceZero : E.pair2 (E.d1 w) cIface = A.zero :=
    Eq.trans hStokes.2 (Eq.trans hStokesFluxLink hIfaceJumpZero)
  ⟨hGlue.1, ⟨hGlue.2.1, ⟨hOvL, ⟨hOvR, ⟨hGlue.2.2.2, ⟨hStokes.1, ⟨hStokes.2, ⟨hStokesIfaceZero,
   ⟨hC0.1, ⟨hC0.2.1, ⟨hC0.2.2.1, ⟨hC0.2.2.2.1, hC0.2.2.2.2⟩⟩⟩⟩⟩⟩⟩⟩⟩⟩⟩⟩

-- =====================================================================
-- 十四扇区四环三级防倒灌扩充：第 1 环纯数学核心（代数算子、微分几何度规体积、参数流形实松弛与仿射不变步长）
-- =====================================================================

private theorem int_abs_metric_witness :
    IsMetric Int Int intOrderedValueDomain (fun a b => if a ≤ b then b + -a else a + -b) :=
  ⟨fun x y => by
     dsimp [intOrderedValueDomain]
     by_cases h : x ≤ y <;> simp [h] <;> omega,
   fun x y => by
     dsimp [intOrderedValueDomain]
     by_cases h : x ≤ y <;> simp [h] <;> omega,
   fun x y => by
     by_cases hxy : x ≤ y
     · by_cases hyx : y ≤ x
       · have heq : x = y := by omega
         subst heq; simp
       · simp [hxy, hyx]
     · have hyx : y ≤ x := by omega
       simp [hxy, hyx],
   fun x y z => by
     dsimp [intOrderedValueDomain]
     by_cases hxz : x ≤ z <;> by_cases hxy : x ≤ y <;> by_cases hyz : y ≤ z <;>
       simp [hxz, hxy, hyz] <;> omega⟩

private theorem group_neg_zero (G : Type u) (A : AdditiveCancelGroup G) :
    A.neg A.zero = A.zero :=
  Eq.symm (group_neg_unique G A A.zero A.zero (A.add_zero A.zero))

private theorem oid_pos_mul_cancel_left
    (R : Type u) (OD : OrderedIntegralDomain R) (lam : R) (a : R) (b : R)
    (hPos : OD.ord.lt OD.ord.zero lam)
    (hMulEq : OD.domain.mul lam a = OD.domain.mul lam b) :
    a = b :=
  let D := OD.domain
  let A := integralDomainToGroup R D
  let hLamNe : lam ≠ D.zero := ordered_integral_domain_pos_ne_zero R OD lam hPos
  let hProdZero : D.mul lam (D.add a (D.neg b)) = D.zero :=
    Eq.trans (D.left_distrib lam a (D.neg b))
      (Eq.trans
        (congrArg (fun t => D.add (D.mul lam a) t) (ring_mul_neg_right R D lam b))
        (Eq.trans (congrArg (fun t => D.add t (D.neg (D.mul lam b))) hMulEq) (D.add_neg (D.mul lam b))))
  match D.no_zero_divisors lam (D.add a (D.neg b)) hProdZero with
  | Or.inl hLam0 => False.elim (hLamNe hLam0)
  | Or.inr hDiff0 => group_eq_of_add_neg_zero R A a b hDiff0

private theorem oid_sumList_map_le
    (α : Type u) (R : Type v) (OD : OrderedIntegralDomain R)
    (f : α → R) (g : α → R) :
    ∀ (xs : List α),
      (∀ (x : α), List.Mem x xs → OD.ord.le (f x) (g x)) →
      OD.ord.le (sumList R OD.ord (List.map f xs)) (sumList R OD.ord (List.map g xs))
  | [], _ => OD.ord.le_refl OD.ord.zero
  | x :: xs, hAll =>
    let hx : OD.ord.le (f x) (g x) := hAll x (List.Mem.head xs)
    let hRest : OD.ord.le (sumList R OD.ord (List.map f xs)) (sumList R OD.ord (List.map g xs)) :=
      oid_sumList_map_le α R OD f g xs (fun y hy => hAll y (List.Mem.tail x hy))
    OD.ord.le_trans
      (OD.ord.add (f x) (sumList R OD.ord (List.map f xs)))
      (OD.ord.add (g x) (sumList R OD.ord (List.map f xs)))
      (OD.ord.add (g x) (sumList R OD.ord (List.map g xs)))
      (OD.ord.add_le_add_right (f x) (g x) (sumList R OD.ord (List.map f xs)) hx)
      (OD.ord.add_le_add_left (sumList R OD.ord (List.map f xs)) (sumList R OD.ord (List.map g xs)) (g x) hRest)

/-- 纯代数结构：抽象残差算子的零核解集规格（与具体连续偏微分方程解耦，用于等变唯一解对称保持）。 -/
structure EquivariantZeroKernelSpec
    (State : Type u) (G : Type v) (A : AdditiveCancelGroup G) where
  residual : State → G
  inZeroKernel : State → Prop
  zero_kernel_iff : ∀ (u : State), inZeroKernel u ↔ residual u = A.zero

/-- 非空见证：EquivariantZeroKernelSpec 在整数二次零核算子 u^2 - 1 = 0 上存在含双根 ±1 的可满足实例。 -/
theorem equivariantZeroKernelSpec_nonempty :
    Nonempty (EquivariantZeroKernelSpec Int Int intAdditiveCancelGroup) :=
  ⟨{
    residual := fun u => u * u + -1
    inZeroKernel := fun u => u * u + -1 = 0
    zero_kernel_iff := fun _ => ⟨fun h => h, fun h => h⟩
  }⟩

/-- 纯代数定理：等变抽象算子在零核存在唯一解时，对称自同态将唯一解映入零核且必然保持该唯一解不变。 -/
theorem equivariant_zero_kernel_unique_root_preserves_symmetry
    (State : Type u) (G : Type v) (A : AdditiveCancelGroup G)
    (S : EquivariantZeroKernelSpec State G A)
    (sym : State → State)
    (hEquiv : ∀ (u : State), S.residual u = A.zero → S.residual (sym u) = A.zero)
    (uStar : State) (hSol : S.inZeroKernel uStar)
    (hUnique : ∀ (v : State), S.inZeroKernel v → v = uStar) :
    S.inZeroKernel (sym uStar) ∧ sym uStar = uStar :=
  let hResZero : S.residual uStar = A.zero := (S.zero_kernel_iff uStar).mp hSol
  let hSymSol : S.inZeroKernel (sym uStar) := (S.zero_kernel_iff (sym uStar)).mpr (hEquiv uStar hResZero)
  ⟨hSymSol, hUnique (sym uStar) hSymSol⟩

/-- 纯代数结构：分部求和离散梯度与散度算子配对恒等式骨架。 -/
structure SummationByPartsAdjointSpec
    (Scalar : Type u) (Vec : Type v) (G : Type w) (A : AdditiveCancelGroup G) where
  zeroScalar : Scalar
  gradOp : Scalar → Vec
  divOp : Vec → Scalar
  vecPair : Vec → Vec → G
  scalarPair : Scalar → Scalar → G
  bdryPair : Scalar → Vec → G
  sbp_identity : ∀ (p : Scalar) (u : Vec), A.add (vecPair (gradOp p) u) (scalarPair p (divOp u)) = bdryPair p u
  scalar_pair_zero_right : ∀ (p : Scalar), scalarPair p zeroScalar = A.zero

private theorem two_node_sbp_id (p0 : Int) (p1 : Int) (u0 : Int) (u1 : Int) :
    ((p1 + -p0) * u0 + (p1 + -p0) * u1) + (p0 * (u1 + -u0) + p1 * (u1 + -u0)) =
      2 * (p1 * u1 + -(p0 * u0)) := by
  rw [Int.add_mul, Int.add_mul, Int.mul_add, Int.mul_add]
  have h1 : (-p0) * u0 = -(p0 * u0) := Int.neg_mul p0 u0
  have h2 : (-p0) * u1 = -(p0 * u1) := Int.neg_mul p0 u1
  have h3 : p0 * (-u0) = -(p0 * u0) := Int.mul_neg p0 u0
  have h4 : p1 * (-u0) = -(p1 * u0) := Int.mul_neg p1 u0
  rw [h1, h2, h3, h4]
  omega

/-- 非空见证：SummationByPartsAdjointSpec 在二节点梯形分部求和离散算子上存在非零边界配对的可满足实例。 -/
theorem summationByPartsAdjointSpec_nonempty :
    Nonempty (SummationByPartsAdjointSpec (Int × Int) (Int × Int) Int intAdditiveCancelGroup) :=
  ⟨{
    zeroScalar := (0, 0)
    gradOp := fun p => (p.2 + -p.1, p.2 + -p.1)
    divOp := fun u => (u.2 + -u.1, u.2 + -u.1)
    vecPair := fun v u => v.1 * u.1 + v.2 * u.2
    scalarPair := fun p q => p.1 * q.1 + p.2 * q.2
    bdryPair := fun p u => 2 * (p.2 * u.2 + -(p.1 * u.1))
    sbp_identity := fun p u => two_node_sbp_id p.1 p.2 u.1 u.2
    scalar_pair_zero_right := fun p => by
      dsimp [intAdditiveCancelGroup]
      rw [Int.mul_zero p.1, Int.mul_zero p.2]
      rfl
  }⟩

/-- 纯代数定理：满足分部求和恒等式且边界配对归零时，离散梯度与负散度精确互为伴随，且对零散度场保持梯度做功配对恒为零元。 -/
theorem sbp_grad_neg_div_adjoint_preserves_work
    (Scalar : Type u) (Vec : Type v) (G : Type w) (A : AdditiveCancelGroup G)
    (S : SummationByPartsAdjointSpec Scalar Vec G A)
    (p : Scalar) (u : Vec) (hZeroBdry : S.bdryPair p u = A.zero) :
    S.vecPair (S.gradOp p) u = A.neg (S.scalarPair p (S.divOp u)) ∧
    (S.divOp u = S.zeroScalar → S.vecPair (S.gradOp p) u = A.zero) :=
  let hSumZero : A.add (S.scalarPair p (S.divOp u)) (S.vecPair (S.gradOp p) u) = A.zero :=
    Eq.trans (A.add_comm (S.scalarPair p (S.divOp u)) (S.vecPair (S.gradOp p) u))
      (Eq.trans (S.sbp_identity p u) hZeroBdry)
  let hAdj : S.vecPair (S.gradOp p) u = A.neg (S.scalarPair p (S.divOp u)) :=
    group_neg_unique G A (S.scalarPair p (S.divOp u)) (S.vecPair (S.gradOp p) u) hSumZero
  ⟨hAdj,
   fun hDivZero =>
     Eq.trans hAdj
       (Eq.trans
         (congrArg A.neg
           (Eq.trans (congrArg (S.scalarPair p) hDivZero) (S.scalar_pair_zero_right p)))
         (group_neg_zero G A))⟩

/-- 纯代数结构：幂等零阶投影与高阶核空间耗散滤波直和解耦骨架。 -/
structure ZerothModeFilterDecouplingSpec
    (S : Type u) (V : Type v) (G : Type w) (A : AdditiveCancelGroup G) where
  proj : IdempotentLinearProj S V
  highMode : V → V
  highDamp : V → V
  filterOp : V → V
  modePair : V → G
  decomp_law : ∀ (u : V), u = proj.add (proj.proj u) (highMode u)
  high_kernel : ∀ (u : V), proj.proj (highMode u) = proj.zero
  high_damp_preserves_kernel : ∀ (w : V), proj.proj w = proj.zero → proj.proj (highDamp w) = proj.zero
  filter_direct_sum : ∀ (u : V), filterOp u = proj.add (proj.proj u) (highDamp (highMode u))
  modePair_add : ∀ (u : V) (v : V), modePair (proj.add u v) = A.add (modePair u) (modePair v)
  modePair_kernel_zero : ∀ (w : V), proj.proj w = proj.zero → modePair w = A.zero

/-- 非空见证：ZerothModeFilterDecouplingSpec 在二维整数（零阶均值 + 高阶减半阻尼模态）上存在非恒等高阶耗散实例。 -/
theorem zerothModeFilterDecouplingSpec_nonempty :
    Nonempty (ZerothModeFilterDecouplingSpec Int (Int × Int) Int intAdditiveCancelGroup) :=
  ⟨{
    proj := {
      zero := (0, 0)
      add := fun p q => (p.1 + q.1, p.2 + q.2)
      smul := fun c p => (c * p.1, c * p.2)
      proj := fun p => (p.1, 0)
      add_zero := int_prod_add_zero
      idem := fun _ => rfl
      proj_add := int_prod_proj_add
      proj_smul := int_prod_proj_smul
    }
    highMode := fun p => (0, p.2)
    highDamp := fun w => (w.1, w.2 / 2)
    filterOp := fun p => (p.1, p.2 / 2)
    modePair := fun p => p.1
    decomp_law := fun p => by
      cases p with | mk p1 p2 =>
      dsimp
      have h1 : p1 + 0 = p1 := Int.add_zero p1
      have h2 : 0 + p2 = p2 := Int.zero_add p2
      rw [h1, h2]
    high_kernel := fun _ => rfl
    high_damp_preserves_kernel := fun w hw => by
      have h1 : w.1 = 0 := congrArg Prod.fst hw
      dsimp
      rw [h1]
    filter_direct_sum := fun p => by
      dsimp
      have h1 : p.1 + 0 = p.1 := Int.add_zero p.1
      have h2 : 0 + p.2 / 2 = p.2 / 2 := Int.zero_add (p.2 / 2)
      rw [h1, h2]
    modePair_add := fun _ _ => rfl
    modePair_kernel_zero := fun w hw => congrArg Prod.fst hw
  }⟩

/-- 纯代数定理：仅作用于高阶核空间的直和耗散滤波算子严格保持零阶投影不变、保持守恒模态配对不变，且高阶模态严格落入零阶投影核。 -/
theorem zeroth_mode_unfiltered_conservation_direct_sum
    (S : Type u) (V : Type v) (G : Type w) (A : AdditiveCancelGroup G)
    (D : ZerothModeFilterDecouplingSpec S V G A) (u : V) :
    D.proj.proj (D.filterOp u) = D.proj.proj u ∧
    D.modePair (D.filterOp u) = D.modePair u ∧
    D.proj.proj (D.highMode u) = D.proj.zero :=
  let hHighKer : D.proj.proj (D.highMode u) = D.proj.zero := D.high_kernel u
  let hDampKer : D.proj.proj (D.highDamp (D.highMode u)) = D.proj.zero :=
    D.high_damp_preserves_kernel (D.highMode u) hHighKer
  let hProjInv : D.proj.proj (D.filterOp u) = D.proj.proj u :=
    Eq.trans (congrArg D.proj.proj (D.filter_direct_sum u))
      (idempotent_proj_fixes_image_with_kernel_perturbation S V D.proj u (D.highDamp (D.highMode u)) hDampKer)
  let hPairFilter : D.modePair (D.filterOp u) = D.modePair (D.proj.proj u) :=
    Eq.trans (congrArg D.modePair (D.filter_direct_sum u))
      (Eq.trans (D.modePair_add (D.proj.proj u) (D.highDamp (D.highMode u)))
        (Eq.trans
          (congrArg (fun t => A.add (D.modePair (D.proj.proj u)) t)
            (D.modePair_kernel_zero (D.highDamp (D.highMode u)) hDampKer))
          (A.add_zero (D.modePair (D.proj.proj u)))))
  let hPairOrig : D.modePair u = D.modePair (D.proj.proj u) :=
    Eq.trans (congrArg D.modePair (D.decomp_law u))
      (Eq.trans (D.modePair_add (D.proj.proj u) (D.highMode u))
        (Eq.trans
          (congrArg (fun t => A.add (D.modePair (D.proj.proj u)) t)
            (D.modePair_kernel_zero (D.highMode u) hHighKer))
          (A.add_zero (D.modePair (D.proj.proj u)))))
  ⟨hProjInv, ⟨Eq.trans hPairFilter (Eq.symm hPairOrig), hHighKer⟩⟩

/-- 纯代数结构：高阶多项式矩阵符号迭代算子在原点大导数斜率下对近零正奇异微扰放大骨架（支持正基准尺度与受线性放大余量支配的负高阶余项）。 -/
structure OriginDerivativePerturbationAmplificationSpec
    (R : Type u) (OD : OrderedIntegralDomain R) where
  polyMap : R → R
  scaleDen : R
  originSlope : R
  rem : R → R
  delta : R
  poly_decomp : ∀ (x : R), polyMap x = OD.domain.add (OD.domain.mul originSlope x) (rem x)
  scale_pos : OD.ord.lt OD.ord.zero scaleDen
  delta_pos : OD.ord.lt OD.ord.zero delta
  slope_gt_scale : OD.ord.lt scaleDen originSlope
  rem_dominated_by_linear_excess :
    OD.ord.lt
      (OD.domain.neg (OD.domain.mul (OD.domain.add originSlope (OD.domain.neg scaleDen)) delta))
      (rem delta)

/-- 非空见证：OriginDerivativePerturbationAmplificationSpec 在基准尺度 2、原点斜率 5 与负三次余项 -x^3 上存在可满足实例（-3 < -1，导出 2 < 4）。 -/
theorem originDerivativePerturbationAmplificationSpec_nonempty :
    Nonempty (OriginDerivativePerturbationAmplificationSpec Int intOrderedIntegralDomain) :=
  ⟨{
    polyMap := fun x => 5 * x + (-1) * x * x * x
    scaleDen := 2
    originSlope := 5
    rem := fun x => (-1) * x * x * x
    delta := 1
    poly_decomp := fun _ => rfl
    scale_pos := by decide
    delta_pos := by decide
    slope_gt_scale := by decide
    rem_dominated_by_linear_excess := by decide
  }⟩

/-- 纯代数定理：在正基准尺度 scaleDen 与原点大导数斜率（scaleDen < originSlope）下，只要线性放大余量严格支配负高阶余项，正奇异微扰经多项式算子映射后必严格超过基准放大量 scaleDen·δ。 -/
theorem origin_large_slope_amplifies_small_perturbation
    (R : Type u) (OD : OrderedIntegralDomain R)
    (S : OriginDerivativePerturbationAmplificationSpec R OD) :
    OD.ord.lt (OD.domain.mul S.scaleDen S.delta) (OD.domain.mul S.originSlope S.delta) ∧
    OD.ord.lt (OD.domain.mul S.scaleDen S.delta) (S.polyMap S.delta) ∧
    ¬ OD.ord.le (S.polyMap S.delta) (OD.domain.mul S.scaleDen S.delta) ∧
    OD.ord.lt OD.ord.zero (OD.domain.mul S.scaleDen S.delta) :=
  let D := OD.domain
  let A := integralDomainToGroup R D
  let hScaleDeltaPos : OD.ord.lt OD.ord.zero (D.mul S.scaleDen S.delta) :=
    OD.mul_pos S.scaleDen S.delta S.scale_pos S.delta_pos
  let hSlopeSubPos : OD.ord.lt OD.ord.zero (D.add S.originSlope (D.neg S.scaleDen)) :=
    Eq.mp
      (congrArg (fun t => OD.ord.lt t (D.add S.originSlope (D.neg S.scaleDen)))
        (Eq.trans (D.add_neg S.scaleDen) (Eq.symm OD.zero_eq)))
      (OD.add_lt_add_right S.scaleDen S.originSlope (D.neg S.scaleDen) S.slope_gt_scale)
  let hExcessPos : OD.ord.lt OD.ord.zero (D.mul (D.add S.originSlope (D.neg S.scaleDen)) S.delta) :=
    OD.mul_pos (D.add S.originSlope (D.neg S.scaleDen)) S.delta hSlopeSubPos S.delta_pos
  let hExpand : D.mul (D.add S.originSlope (D.neg S.scaleDen)) S.delta =
      D.add (D.mul S.originSlope S.delta) (D.neg (D.mul S.scaleDen S.delta)) :=
    Eq.trans (ring_right_distrib R D S.originSlope (D.neg S.scaleDen) S.delta)
      (congrArg (fun t => D.add (D.mul S.originSlope S.delta) t)
        (Eq.trans (D.mul_comm (D.neg S.scaleDen) S.delta)
          (Eq.trans (ring_mul_neg_right R D S.delta S.scaleDen)
            (congrArg D.neg (D.mul_comm S.delta S.scaleDen)))))
  let hDiffPos : OD.ord.lt OD.ord.zero (D.add (D.mul S.originSlope S.delta) (D.neg (D.mul S.scaleDen S.delta))) :=
    Eq.mp (congrArg (OD.ord.lt OD.ord.zero) hExpand) hExcessPos
  let hLinearAmp : OD.ord.lt (D.mul S.scaleDen S.delta) (D.mul S.originSlope S.delta) :=
    let hStep := OD.add_lt_add_right OD.ord.zero (D.add (D.mul S.originSlope S.delta) (D.neg (D.mul S.scaleDen S.delta))) (D.mul S.scaleDen S.delta) hDiffPos
    let hL : D.add OD.ord.zero (D.mul S.scaleDen S.delta) = D.mul S.scaleDen S.delta :=
      Eq.trans (congrArg (fun t => D.add t (D.mul S.scaleDen S.delta)) OD.zero_eq) (D.zero_add (D.mul S.scaleDen S.delta))
    let hR : D.add (D.add (D.mul S.originSlope S.delta) (D.neg (D.mul S.scaleDen S.delta))) (D.mul S.scaleDen S.delta) = D.mul S.originSlope S.delta :=
      Eq.trans (D.add_assoc (D.mul S.originSlope S.delta) (D.neg (D.mul S.scaleDen S.delta)) (D.mul S.scaleDen S.delta))
        (Eq.trans
          (congrArg (fun t => D.add (D.mul S.originSlope S.delta) t)
            (group_neg_add_self R A (D.mul S.scaleDen S.delta)))
          (D.add_zero (D.mul S.originSlope S.delta)))
    Eq.mp (congrArg (fun t => OD.ord.lt t (D.mul S.originSlope S.delta)) hL)
      (Eq.mp (congrArg (fun t => OD.ord.lt (D.add OD.ord.zero (D.mul S.scaleDen S.delta)) t) hR) hStep)
  let hNegExcessEq :
      D.neg (D.mul (D.add S.originSlope (D.neg S.scaleDen)) S.delta) =
        D.add (D.neg (D.mul S.originSlope S.delta)) (D.mul S.scaleDen S.delta) :=
    Eq.trans (congrArg D.neg hExpand)
      (Eq.trans
        (group_neg_add_distrib R A (D.mul S.originSlope S.delta) (D.neg (D.mul S.scaleDen S.delta)))
        (congrArg (D.add (D.neg (D.mul S.originSlope S.delta))) (group_neg_neg R A (D.mul S.scaleDen S.delta))))
  let hRemGt : OD.ord.lt (D.add (D.neg (D.mul S.originSlope S.delta)) (D.mul S.scaleDen S.delta)) (S.rem S.delta) :=
    Eq.mp (congrArg (fun t => OD.ord.lt t (S.rem S.delta)) hNegExcessEq) S.rem_dominated_by_linear_excess
  let hAddSlope := OD.add_lt_add_right
    (D.add (D.neg (D.mul S.originSlope S.delta)) (D.mul S.scaleDen S.delta))
    (S.rem S.delta)
    (D.mul S.originSlope S.delta)
    hRemGt
  let hLFull :
      D.add (D.add (D.neg (D.mul S.originSlope S.delta)) (D.mul S.scaleDen S.delta)) (D.mul S.originSlope S.delta) =
        D.mul S.scaleDen S.delta :=
    Eq.trans
      (congrArg (fun t => D.add t (D.mul S.originSlope S.delta))
        (D.add_comm (D.neg (D.mul S.originSlope S.delta)) (D.mul S.scaleDen S.delta)))
      (Eq.trans
        (D.add_assoc (D.mul S.scaleDen S.delta) (D.neg (D.mul S.originSlope S.delta)) (D.mul S.originSlope S.delta))
        (Eq.trans
          (congrArg (D.add (D.mul S.scaleDen S.delta)) (group_neg_add_self R A (D.mul S.originSlope S.delta)))
          (D.add_zero (D.mul S.scaleDen S.delta))))
  let hRFull : D.add (S.rem S.delta) (D.mul S.originSlope S.delta) = S.polyMap S.delta :=
    Eq.trans (D.add_comm (S.rem S.delta) (D.mul S.originSlope S.delta)) (Eq.symm (S.poly_decomp S.delta))
  let hFullAmp : OD.ord.lt (D.mul S.scaleDen S.delta) (S.polyMap S.delta) :=
    Eq.mp (congrArg (fun t => OD.ord.lt t (S.polyMap S.delta)) hLFull)
      (Eq.mp (congrArg (OD.ord.lt (D.add (D.add (D.neg (D.mul S.originSlope S.delta)) (D.mul S.scaleDen S.delta)) (D.mul S.originSlope S.delta))) hRFull) hAddSlope)
  ⟨hLinearAmp, ⟨hFullAmp, ⟨OD.ord.lt_not_le (D.mul S.scaleDen S.delta) (S.polyMap S.delta) hFullAmp, hScaleDeltaPos⟩⟩⟩

/-- 微分几何与测度耦合结构：无度规流形附加正定黎曼度规诱导正体积权重及图卡变换拉回不变体积测度（对比无权重坐标积分失配）。 -/
structure MetricInducedVolumeMeasureSpec
    (Pt : Type u) (Vec : Type v) (R : Type w) (OD : OrderedIntegralDomain R) where
  metric : RiemannianPositiveMetricSpec Vec R (integralDomainToGroup R OD.domain) OD.ord
  volMeas : AdditiveMeasureSpaceSpec Pt R OD.ord
  rawMeas1 : AdditiveMeasureSpaceSpec Pt R OD.ord
  rawMeas2 : AdditiveMeasureSpaceSpec Pt R OD.ord
  basisVec : Vec
  chartMap : Pt → Pt
  chartJacobian : R
  basis_nonzero : basisVec ≠ metric.tensor.zeroVec
  jacobian_pos : OD.ord.lt OD.ord.zero chartJacobian
  vol_chart1_law : ∀ (A : AbstractRegion Pt), volMeas.meas A = OD.domain.mul (metric.tensor.pair basisVec basisVec) (rawMeas1.meas A)
  raw_chart_scaling : ∀ (A : AbstractRegion Pt), rawMeas1.meas A = OD.domain.mul chartJacobian (rawMeas2.meas (fun p => A (chartMap p)))

private noncomputable def intShiftedTwoPtMass
    (p1 : Int) (w1 : Int) (p2 : Int) (w2 : Int) (E : AbstractRegion Int) : Int :=
  @ite Int (E p1) (Classical.propDecidable (E p1)) w1 0 +
  @ite Int (E p2) (Classical.propDecidable (E p2)) w2 0

private theorem intShiftedTwoPtMass_empty (p1 : Int) (w1 : Int) (p2 : Int) (w2 : Int) :
    intShiftedTwoPtMass p1 w1 p2 w2 (fun _ => False) = 0 := by
  unfold intShiftedTwoPtMass; simp

private theorem intShiftedTwoPtMass_nonneg
    (p1 : Int) (w1 : Int) (p2 : Int) (w2 : Int)
    (hw1 : (0 : Int) ≤ w1) (hw2 : (0 : Int) ≤ w2) (E : AbstractRegion Int) :
    (0 : Int) ≤ intShiftedTwoPtMass p1 w1 p2 w2 E := by
  unfold intShiftedTwoPtMass
  have h1 : (0 : Int) ≤ @ite Int (E p1) (Classical.propDecidable (E p1)) w1 0 := by
    by_cases hp : E p1 <;> simp [hp, hw1]
  have h2 : (0 : Int) ≤ @ite Int (E p2) (Classical.propDecidable (E p2)) w2 0 := by
    by_cases hp : E p2 <;> simp [hp, hw2]
  omega

private theorem intShiftedTwoPtMass_disjoint_add
    (p1 : Int) (w1 : Int) (p2 : Int) (w2 : Int)
    (E1 : AbstractRegion Int) (E2 : AbstractRegion Int)
    (hDisj : Disjoint Int E1 E2) :
    intShiftedTwoPtMass p1 w1 p2 w2 (DisjointUnion Int E1 E2) =
      intShiftedTwoPtMass p1 w1 p2 w2 E1 + intShiftedTwoPtMass p1 w1 p2 w2 E2 := by
  unfold intShiftedTwoPtMass
  rw [intPointIndicator_disjoint E1 E2 p1 w1 hDisj,
      intPointIndicator_disjoint E1 E2 p2 w2 hDisj]
  omega

/-- 非空见证：MetricInducedVolumeMeasureSpec 在正定度规权重 4 与仿射缩放图卡 φ(p) = 3*p + 1（恒定雅可比 3，将 {0, 1} 映为 {1, 4}）上存在可满足实例。 -/
theorem metricInducedVolumeMeasureSpec_nonempty :
    Nonempty (MetricInducedVolumeMeasureSpec Int Int Int intOrderedIntegralDomain) :=
  ⟨{
    metric := {
      tensor := {
        zeroVec := 0
        vAdd := fun x y => x + y
        pair := fun x y => x * y
        pair_symm := Int.mul_comm
        pair_zero_left := int_mul_zero_left_aux
        pair_add_left := fun u w z => Int.add_mul u w z
      }
      zero_align := rfl
      pos_definite := fun v hNe => by
        dsimp [intOrderedValueDomain]
        have hSq : (0 : Int) ≤ v * v := int_nonneg_sq v
        have hProdNe : v * v ≠ 0 := fun hZ =>
          match int_no_zero_divisors_aux v v hZ with
          | Or.inl h0 => hNe h0
          | Or.inr h0 => hNe h0
        omega
    }
    volMeas := {
      meas := intShiftedTwoPtMass 1 24 4 60
      empty_zero := intShiftedTwoPtMass_empty 1 24 4 60
      nonneg := intShiftedTwoPtMass_nonneg 1 24 4 60 (by decide) (by decide)
      disjoint_add := intShiftedTwoPtMass_disjoint_add 1 24 4 60
    }
    rawMeas1 := {
      meas := intShiftedTwoPtMass 1 6 4 15
      empty_zero := intShiftedTwoPtMass_empty 1 6 4 15
      nonneg := intShiftedTwoPtMass_nonneg 1 6 4 15 (by decide) (by decide)
      disjoint_add := intShiftedTwoPtMass_disjoint_add 1 6 4 15
    }
    rawMeas2 := {
      meas := intShiftedTwoPtMass 0 2 1 5
      empty_zero := intShiftedTwoPtMass_empty 0 2 1 5
      nonneg := intShiftedTwoPtMass_nonneg 0 2 1 5 (by decide) (by decide)
      disjoint_add := intShiftedTwoPtMass_disjoint_add 0 2 1 5
    }
    basisVec := 2
    chartMap := fun p => 3 * p + 1
    chartJacobian := 3
    basis_nonzero := by decide
    jacobian_pos := by decide
    vol_chart1_law := fun A => by
      dsimp [intOrderedIntegralDomain, intIntegralDomain, intShiftedTwoPtMass]
      by_cases h1 : A 1 <;> by_cases h4 : A 4 <;> simp [h1, h4]
    raw_chart_scaling := fun A => by
      dsimp [intOrderedIntegralDomain, intIntegralDomain, intShiftedTwoPtMass]
      by_cases h1 : A 1 <;> by_cases h4 : A 4 <;> simp [h1, h4]
  }⟩

/-- 微分几何定理：正定度规诱导严格正体积密度权重，耦合图卡雅可比后导出的拉回体积测度单调非负且图卡不变；而省略非单位雅可比权重时无权重坐标积分必然失配。 -/
theorem metric_induced_volume_pullback_invariant_and_positive_weight
    (Pt : Type u) (Vec : Type v) (R : Type w) (OD : OrderedIntegralDomain R)
    (M : MetricInducedVolumeMeasureSpec Pt Vec R OD)
    (A : AbstractRegion Pt) (Rest : AbstractRegion Pt) (hDisj : Disjoint Pt A Rest) :
    OD.ord.lt OD.ord.zero (M.metric.tensor.pair M.basisVec M.basisVec) ∧
    OD.ord.lt OD.ord.zero (OD.domain.mul (M.metric.tensor.pair M.basisVec M.basisVec) M.chartJacobian) ∧
    OD.ord.le OD.ord.zero (M.volMeas.meas A) ∧
    OD.ord.le (M.volMeas.meas A) (M.volMeas.meas (DisjointUnion Pt A Rest)) ∧
    M.volMeas.meas A =
      OD.domain.mul
        (OD.domain.mul (M.metric.tensor.pair M.basisVec M.basisVec) M.chartJacobian)
        (M.rawMeas2.meas (fun p => A (M.chartMap p))) ∧
    (M.chartJacobian ≠ OD.domain.one →
      M.rawMeas2.meas (fun p => A (M.chartMap p)) ≠ OD.domain.zero →
      M.rawMeas1.meas A ≠ M.rawMeas2.meas (fun p => A (M.chartMap p))) :=
  let D := OD.domain
  let wPos : OD.ord.lt OD.ord.zero (M.metric.tensor.pair M.basisVec M.basisVec) :=
    M.metric.pos_definite M.basisVec M.basis_nonzero
  let wJPos : OD.ord.lt OD.ord.zero (D.mul (M.metric.tensor.pair M.basisVec M.basisVec) M.chartJacobian) :=
    OD.mul_pos (M.metric.tensor.pair M.basisVec M.basisVec) M.chartJacobian wPos M.jacobian_pos
  let hMono := additive_measure_monotone_on_disjoint_extension Pt R OD.ord M.volMeas A Rest hDisj
  let hPullback : M.volMeas.meas A =
      D.mul (D.mul (M.metric.tensor.pair M.basisVec M.basisVec) M.chartJacobian)
        (M.rawMeas2.meas (fun p => A (M.chartMap p))) :=
    Eq.trans (M.vol_chart1_law A)
      (Eq.trans
        (congrArg (D.mul (M.metric.tensor.pair M.basisVec M.basisVec)) (M.raw_chart_scaling A))
        (Eq.symm (D.mul_assoc (M.metric.tensor.pair M.basisVec M.basisVec) M.chartJacobian
          (M.rawMeas2.meas (fun p => A (M.chartMap p))))))
  let hMismatch :
      M.chartJacobian ≠ D.one →
      M.rawMeas2.meas (fun p => A (M.chartMap p)) ≠ D.zero →
      M.rawMeas1.meas A ≠ M.rawMeas2.meas (fun p => A (M.chartMap p)) :=
    fun hJNe1 hRaw2Ne0 hEq =>
      let r2 := M.rawMeas2.meas (fun p => A (M.chartMap p))
      let hJr2Eq : D.mul M.chartJacobian r2 = r2 := Eq.trans (Eq.symm (M.raw_chart_scaling A)) hEq
      let hProdZero : D.mul (D.add M.chartJacobian (D.neg D.one)) r2 = D.zero :=
        Eq.trans (ring_right_distrib R D M.chartJacobian (D.neg D.one) r2)
          (Eq.trans
            (congrArg (fun t => D.add (D.mul M.chartJacobian r2) t)
              (Eq.trans (D.mul_comm (D.neg D.one) r2)
                (Eq.trans (ring_mul_neg_right R D r2 D.one) (congrArg D.neg (D.mul_one r2)))))
            (Eq.trans (congrArg (fun t => D.add t (D.neg r2)) hJr2Eq) (D.add_neg r2)))
      match D.no_zero_divisors (D.add M.chartJacobian (D.neg D.one)) r2 hProdZero with
      | Or.inl hDiff0 => hJNe1 (group_eq_of_add_neg_zero R (integralDomainToGroup R D) M.chartJacobian D.one hDiff0)
      | Or.inr hr0 => hRaw2Ne0 hr0
  ⟨wPos, ⟨wJPos, ⟨M.volMeas.nonneg A, ⟨hMono.2.1, ⟨hPullback, hMismatch⟩⟩⟩⟩⟩

/-- 微分几何结构：子域分部积分直接套用整域连续边界公式而遗漏内部共享界面跳变骨架（耦合 PiecewiseJumpPairingSpec）。 -/
structure SubdomainSharedInterfaceJumpOmissionSpec
    (Pt : Type u) (G : Type v) (A : AdditiveCancelGroup G) where
  piecewise : PiecewiseJumpPairingSpec Pt G A
  naiveReducedSum : G
  naive_omits_jump : naiveReducedSum = piecewiseOuterBdry Pt G A piecewise
  shared_interface_jump_nonzero : piecewiseInnerJump Pt G A piecewise ≠ A.zero

/-- 非空见证：SubdomainSharedInterfaceJumpOmissionSpec 在双子域间断跳变 -4 处存在可满足实例。 -/
theorem subdomainSharedInterfaceJumpOmissionSpec_nonempty :
    Nonempty (SubdomainSharedInterfaceJumpOmissionSpec Bool Int intAdditiveCancelGroup) :=
  ⟨{
    piecewise := {
      sub1 := fun b => b = true
      sub2 := fun b => b = false
      p1 := true
      p2 := false
      p1_in := rfl
      p2_in := rfl
      disjoint_subs := fun _ h1 h2 => (by decide : true ≠ false) (Eq.trans (Eq.symm h1) h2)
      cellIntegral := fun R =>
        @ite _ (R true) (Classical.propDecidable (R true)) 2 0 +
        @ite _ (R false) (Classical.propDecidable (R false)) 3 0
      leftTrace := fun b => if b then 0 else 6
      rightTrace := fun b => if b then 2 else 9
      disjoint_integral_add := fun _ => by dsimp [DisjointUnion, intAdditiveCancelGroup]; simp
      cell1_ftc := by dsimp [intAdditiveCancelGroup]; simp
      cell2_ftc := by dsimp [intAdditiveCancelGroup]; simp
    }
    naiveReducedSum := 9
    naive_omits_jump := by decide
    shared_interface_jump_nonzero := by decide
  }⟩

/-- 微分几何定理：子域分部积分遗漏非零内部共享界面跳变时，两子域精确之和严格偏离整域连续外边界公式，且精确偏差恒等于共享内界面跳变项。 -/
theorem subdomain_ibp_omitting_shared_interface_jump_mismatch
    (Pt : Type u) (G : Type v) (A : AdditiveCancelGroup G)
    (S : SubdomainSharedInterfaceJumpOmissionSpec Pt G A) :
    S.piecewise.p1 ≠ S.piecewise.p2 ∧
    A.add (S.piecewise.cellIntegral S.piecewise.sub1) (S.piecewise.cellIntegral S.piecewise.sub2) =
      A.add S.naiveReducedSum (piecewiseInnerJump Pt G A S.piecewise) ∧
    A.add (S.piecewise.cellIntegral S.piecewise.sub1) (S.piecewise.cellIntegral S.piecewise.sub2) ≠
      S.naiveReducedSum ∧
    A.add (A.add (S.piecewise.cellIntegral S.piecewise.sub1) (S.piecewise.cellIntegral S.piecewise.sub2))
      (A.neg S.naiveReducedSum) = piecewiseInnerJump Pt G A S.piecewise :=
  let hTele := piecewise_telescoping_jump_identity Pt G A S.piecewise
  let hSumEq :
      A.add (S.piecewise.cellIntegral S.piecewise.sub1) (S.piecewise.cellIntegral S.piecewise.sub2) =
        A.add S.naiveReducedSum (piecewiseInnerJump Pt G A S.piecewise) :=
    Eq.trans hTele.2 (congrArg (fun t => A.add t (piecewiseInnerJump Pt G A S.piecewise)) (Eq.symm S.naive_omits_jump))
  let hNe :
      A.add (S.piecewise.cellIntegral S.piecewise.sub1) (S.piecewise.cellIntegral S.piecewise.sub2) ≠
        S.naiveReducedSum :=
    fun hEq =>
      S.shared_interface_jump_nonzero
        ((piecewise_pairing_equals_outer_iff_zero_jump Pt G A S.piecewise).2.2.2.mp
          (Eq.trans hEq S.naive_omits_jump))
  let hDiff :
      A.add (A.add (S.piecewise.cellIntegral S.piecewise.sub1) (S.piecewise.cellIntegral S.piecewise.sub2))
        (A.neg S.naiveReducedSum) = piecewiseInnerJump Pt G A S.piecewise :=
    Eq.trans (congrArg (fun t => A.add t (A.neg S.naiveReducedSum)) hSumEq)
      (Eq.trans
        (congrArg (fun t => A.add t (A.neg S.naiveReducedSum))
          (A.add_comm S.naiveReducedSum (piecewiseInnerJump Pt G A S.piecewise)))
        (Eq.trans
          (A.add_assoc (piecewiseInnerJump Pt G A S.piecewise) S.naiveReducedSum (A.neg S.naiveReducedSum))
          (Eq.trans
            (congrArg (A.add (piecewiseInnerJump Pt G A S.piecewise)) (A.add_neg S.naiveReducedSum))
            (A.add_zero (piecewiseInnerJump Pt G A S.piecewise)))))
  ⟨hTele.1, ⟨hSumEq, ⟨hNe, hDiff⟩⟩⟩

private theorem int_halfspace_distSq_decomp (x : Int) (y : Int) :
    (x + -11) * (x + -11) + (y + 8) * (y + 8) =
      82 + (x + -10) * (x + -10) + (y + -1) * (y + -1) + 2 * (9 * y + -x + 1) := by
  have hx1 : (x + -11) * (x + -11) = ((x + -10) + -1) * ((x + -10) + -1) := by
    have h : x + -11 = (x + -10) + -1 := by omega
    rw [h]
  have hx2 : ((x + -10) + -1) * ((x + -10) + -1) = (x + -10) * (x + -10) + (-2) * (x + -10) + 1 := by
    rw [Int.add_mul, Int.mul_add, Int.mul_add]
    omega
  have hy1 : (y + 8) * (y + 8) = ((y + -1) + 9) * ((y + -1) + 9) := by
    have h : y + 8 = (y + -1) + 9 := by omega
    rw [h]
  have hy2 : ((y + -1) + 9) * ((y + -1) + 9) = (y + -1) * (y + -1) + 18 * (y + -1) + 81 := by
    rw [Int.add_mul, Int.mul_add, Int.mul_add]
    omega
  rw [hx1, hx2, hy1, hy2]
  omega

/-- 参数流形与广义非线性规划结构：实松弛平方等式子流形互补条件、欧氏最近点正交投影最小距离停滞与真切空间正交滑移步消解骨架（零投影停滞结论前置字段）。 -/
structure RealSlackManifoldStationaritySpec
    (X : Type u) (R : Type v) (OD : OrderedIntegralDomain R) where
  ineqVal : X → R
  slackEq : X → R → R
  obj : X → R
  distSq : X → X → R
  gradPair : X → X → R → R → R
  trialPt : X
  euclidProjStep : X → X
  tangentStep : X → X
  lockedPt : X
  lockedSlack : R
  tangentSlack : R
  sq_nonneg : ∀ (s : R), OD.ord.le OD.ord.zero (OD.domain.mul s s)
  slack_eq_law : ∀ (x : X) (s : R), ineqVal x = OD.domain.add (OD.domain.mul s s) (slackEq x s)
  locked_on_boundary : slackEq lockedPt lockedSlack = OD.domain.zero
  locked_active_slack : lockedSlack = OD.domain.zero
  euclid_proj_nearest :
    ∀ (z : X), OD.ord.le OD.ord.zero (ineqVal z) → OD.ord.le (distSq lockedPt trialPt) (distSq z trialPt)
  euclid_proj_unique_minimizer :
    ∀ (p : X), OD.ord.le OD.ord.zero (ineqVal p) →
      (∀ (z : X), OD.ord.le OD.ord.zero (ineqVal z) → OD.ord.le (distSq p trialPt) (distSq z trialPt)) →
      euclidProjStep lockedPt = p
  tangent_orthog : gradPair lockedPt (tangentStep lockedPt) lockedSlack tangentSlack = OD.domain.zero
  tangent_preserves_active_eq : ∀ (x : X), slackEq x OD.domain.zero = OD.domain.zero → slackEq (tangentStep x) tangentSlack = OD.domain.zero
  tangent_strict_descent : OD.ord.lt (obj (tangentStep lockedPt)) (obj lockedPt)

/-- 非空见证：RealSlackManifoldStationaritySpec 在二维各向异性不等式边界 9*y - x + 1 ≥ 0 上，以越界试探点 (11, -8) 证得 (10, 1) 为真欧氏最近点投影，且真切向滑移 (10, 1) → (1, 0) 与约束梯度 (-1, 9, 0) 严格正交并令 obj(x,y) = 9*y + 1 由 10 严格降至 1。 -/
theorem realSlackManifoldStationaritySpec_nonempty :
    Nonempty (RealSlackManifoldStationaritySpec (Int × Int) Int intOrderedIntegralDomain) :=
  ⟨{
    ineqVal := fun p => 9 * p.2 + -p.1 + 1
    slackEq := fun p s => (9 * p.2 + -p.1 + 1) + -(s * s)
    obj := fun p => 9 * p.2 + 1
    distSq := fun p q => (p.1 + -q.1) * (p.1 + -q.1) + (p.2 + -q.2) * (p.2 + -q.2)
    gradPair := fun p pNext s sNext =>
      (-1) * (pNext.1 + -p.1) + 9 * (pNext.2 + -p.2) + -(2 * s * (sNext + -s))
    trialPt := (11, -8)
    euclidProjStep := fun _ => (10, 1)
    tangentStep := fun p => (p.1 + -9, p.2 + -1)
    lockedPt := (10, 1)
    lockedSlack := 0
    tangentSlack := 0
    sq_nonneg := int_nonneg_sq
    slack_eq_law := fun p s => by dsimp [intOrderedIntegralDomain, intIntegralDomain]; omega
    locked_on_boundary := by decide
    locked_active_slack := rfl
    euclid_proj_nearest := fun z hz => by
      dsimp [intOrderedIntegralDomain, intOrderedValueDomain] at hz ⊢
      have hDec := int_halfspace_distSq_decomp z.1 z.2
      have hSx : (0 : Int) ≤ (z.1 + -10) * (z.1 + -10) := int_nonneg_sq (z.1 + -10)
      have hSy : (0 : Int) ≤ (z.2 + -1) * (z.2 + -1) := int_nonneg_sq (z.2 + -1)
      rw [hDec]
      omega
    euclid_proj_unique_minimizer := fun p hp hMin => by
      dsimp [intOrderedIntegralDomain, intOrderedValueDomain] at hp hMin ⊢
      have hLe := hMin (10, 1) (by decide)
      dsimp at hLe
      have hDec := int_halfspace_distSq_decomp p.1 p.2
      have hSx : (0 : Int) ≤ (p.1 + -10) * (p.1 + -10) := int_nonneg_sq (p.1 + -10)
      have hSy : (0 : Int) ≤ (p.2 + -1) * (p.2 + -1) := int_nonneg_sq (p.2 + -1)
      rw [hDec] at hLe
      have hXSq0 : (p.1 + -10) * (p.1 + -10) = 0 := by omega
      have hYSq0 : (p.2 + -1) * (p.2 + -1) = 0 := by omega
      have hX0 : p.1 + -10 = 0 :=
        match int_no_zero_divisors_aux (p.1 + -10) (p.1 + -10) hXSq0 with
        | Or.inl h => h
        | Or.inr h => h
      have hY0 : p.2 + -1 = 0 :=
        match int_no_zero_divisors_aux (p.2 + -1) (p.2 + -1) hYSq0 with
        | Or.inl h => h
        | Or.inr h => h
      cases p with | mk px py =>
      dsimp at hX0 hY0
      have hpx : (10 : Int) = px := by omega
      have hpy : (1 : Int) = py := by omega
      rw [hpx, hpy]
    tangent_orthog := by decide
    tangent_preserves_active_eq := fun x hOn => by
      dsimp [intOrderedIntegralDomain, intIntegralDomain] at hOn ⊢
      omega
    tangent_strict_descent := by decide
  }⟩

/-- 参数流形定理：实松弛平方等式流形上由整环无零因子律导出互补乘子二择一与非负可行性自动保持；由可行域最小欧氏距离唯一性导出事后欧氏正交投影在活跃边界点停滞，而满足切空间正交条件且严格下降的流形切向滑移步离开停滞点并保持边界可行。 -/
theorem real_slack_manifold_complementarity_and_unblocked_tangent
    (X : Type u) (R : Type v) (OD : OrderedIntegralDomain R)
    (S : RealSlackManifoldStationaritySpec X R OD)
    (u : X) (slack : R) (mult : R)
    (hOnManifold : S.slackEq u slack = OD.domain.zero)
    (hComp : OD.domain.mul slack mult = OD.domain.zero) :
    (slack = OD.domain.zero ∨ mult = OD.domain.zero) ∧
    (slack = OD.domain.zero → S.ineqVal u = OD.domain.zero) ∧
    OD.ord.le OD.ord.zero (S.ineqVal u) ∧
    S.slackEq (S.tangentStep S.lockedPt) S.tangentSlack = OD.domain.zero ∧
    S.gradPair S.lockedPt (S.tangentStep S.lockedPt) S.lockedSlack S.tangentSlack = OD.domain.zero ∧
    (∀ (z : X), OD.ord.le OD.ord.zero (S.ineqVal z) → OD.ord.le (S.distSq S.lockedPt S.trialPt) (S.distSq z S.trialPt)) ∧
    S.euclidProjStep S.lockedPt = S.lockedPt ∧
    S.tangentStep S.lockedPt ≠ S.lockedPt ∧
    S.tangentStep S.lockedPt ≠ S.euclidProjStep S.lockedPt :=
  let D := OD.domain
  let hIneqSq : S.ineqVal u = D.mul slack slack :=
    Eq.trans (S.slack_eq_law u slack)
      (Eq.trans (congrArg (D.add (D.mul slack slack)) hOnManifold) (D.add_zero (D.mul slack slack)))
  let hZeroActive : slack = D.zero → S.ineqVal u = D.zero :=
    fun hS0 =>
      Eq.trans hIneqSq
        (Eq.trans (congrArg (fun t => D.mul t slack) hS0) (D.mul_zero_left slack))
  let hFeasNonneg : OD.ord.le OD.ord.zero (S.ineqVal u) :=
    Eq.mp (congrArg (OD.ord.le OD.ord.zero) (Eq.symm hIneqSq)) (S.sq_nonneg slack)
  let hLockedIneqSq : S.ineqVal S.lockedPt = D.mul S.lockedSlack S.lockedSlack :=
    Eq.trans (S.slack_eq_law S.lockedPt S.lockedSlack)
      (Eq.trans (congrArg (D.add (D.mul S.lockedSlack S.lockedSlack)) S.locked_on_boundary)
        (D.add_zero (D.mul S.lockedSlack S.lockedSlack)))
  let hLockedFeas : OD.ord.le OD.ord.zero (S.ineqVal S.lockedPt) :=
    Eq.mp (congrArg (OD.ord.le OD.ord.zero) (Eq.symm hLockedIneqSq)) (S.sq_nonneg S.lockedSlack)
  let hLockedEqZero : S.slackEq S.lockedPt D.zero = D.zero :=
    Eq.mp (congrArg (fun t => S.slackEq S.lockedPt t = D.zero) S.locked_active_slack) S.locked_on_boundary
  let hTanOnManifold : S.slackEq (S.tangentStep S.lockedPt) S.tangentSlack = D.zero :=
    S.tangent_preserves_active_eq S.lockedPt hLockedEqZero
  let hEuclidStall : S.euclidProjStep S.lockedPt = S.lockedPt :=
    S.euclid_proj_unique_minimizer S.lockedPt hLockedFeas S.euclid_proj_nearest
  let hTanNeLocked : S.tangentStep S.lockedPt ≠ S.lockedPt :=
    fun hEq =>
      OD.ord.lt_not_le (S.obj S.lockedPt) (S.obj S.lockedPt)
        (Eq.mp (congrArg (fun p => OD.ord.lt (S.obj p) (S.obj S.lockedPt)) hEq) S.tangent_strict_descent)
        (OD.ord.le_refl (S.obj S.lockedPt))
  let hTanNeEuclid : S.tangentStep S.lockedPt ≠ S.euclidProjStep S.lockedPt :=
    fun hEq => hTanNeLocked (Eq.trans hEq hEuclidStall)
  ⟨D.no_zero_divisors slack mult hComp,
   ⟨hZeroActive,
    ⟨hFeasNonneg,
     ⟨hTanOnManifold,
      ⟨S.tangent_orthog,
       ⟨S.euclid_proj_nearest,
        ⟨hEuclidStall, ⟨hTanNeLocked, hTanNeEuclid⟩⟩⟩⟩⟩⟩⟩⟩

/-- 参数流形与非线性求解器结构：左可逆仿射预处理缩放下自然简化牛顿步不变性与单调下降判据骨架。 -/
structure AffineInvariantMonotoneStepSpec
    (X : Type u) (Vec : Type v) (V : Type w) (O : OrderedValueDomain V) where
  res : X → Vec
  jacInv : Vec → Vec
  leftScale : Vec → Vec
  leftScaleInv : Vec → Vec
  natNorm : Vec → V
  uCurr : X
  uNext : X
  scale_cancel : ∀ (v : Vec), leftScaleInv (leftScale v) = v
  nat_step_monotone : O.lt (natNorm (jacInv (res uNext))) (natNorm (jacInv (res uCurr)))

/-- 非空见证：AffineInvariantMonotoneStepSpec 在非恒等左可逆符号缩放与二次自然步范数上存在可满足实例。 -/
theorem affineInvariantMonotoneStepSpec_nonempty :
    Nonempty (AffineInvariantMonotoneStepSpec Int Int Int intOrderedValueDomain) :=
  ⟨{
    res := fun x => 2 * x
    jacInv := fun v => v
    leftScale := fun v => -v
    leftScaleInv := fun v => -v
    natNorm := fun v => v * v
    uCurr := 3
    uNext := 1
    scale_cancel := fun v => Int.neg_neg v
    nat_step_monotone := by decide
  }⟩

/-- 参数流形定理：自然步长判据在任意左可逆仿射变换下严格保持不变，且单调收缩严格排除求解停滞并确保前进一步产生相异状态。 -/
theorem affine_invariant_monotone_step_invariance_and_progress
    (X : Type u) (Vec : Type v) (V : Type w) (O : OrderedValueDomain V)
    (S : AffineInvariantMonotoneStepSpec X Vec V O) :
    (∀ (u : X), S.jacInv (S.leftScaleInv (S.leftScale (S.res u))) = S.jacInv (S.res u)) ∧
    O.lt
      (S.natNorm (S.jacInv (S.leftScaleInv (S.leftScale (S.res S.uNext)))))
      (S.natNorm (S.jacInv (S.leftScaleInv (S.leftScale (S.res S.uCurr))))) ∧
    S.uNext ≠ S.uCurr ∧
    ¬ O.le (S.natNorm (S.jacInv (S.res S.uCurr))) (S.natNorm (S.jacInv (S.res S.uNext))) :=
  let hAff : ∀ (u : X), S.jacInv (S.leftScaleInv (S.leftScale (S.res u))) = S.jacInv (S.res u) :=
    fun u => congrArg S.jacInv (S.scale_cancel (S.res u))
  let hScaledMono :
      O.lt
        (S.natNorm (S.jacInv (S.leftScaleInv (S.leftScale (S.res S.uNext)))))
        (S.natNorm (S.jacInv (S.leftScaleInv (S.leftScale (S.res S.uCurr))))) :=
    Eq.mp (congrArg (fun t => O.lt (S.natNorm t) (S.natNorm (S.jacInv (S.leftScaleInv (S.leftScale (S.res S.uCurr)))))) (Eq.symm (hAff S.uNext)))
      (Eq.mp (congrArg (fun t => O.lt (S.natNorm (S.jacInv (S.res S.uNext))) (S.natNorm t)) (Eq.symm (hAff S.uCurr)))
        S.nat_step_monotone)
  let hProgress : S.uNext ≠ S.uCurr :=
    fun hEq =>
      O.lt_not_le (S.natNorm (S.jacInv (S.res S.uCurr))) (S.natNorm (S.jacInv (S.res S.uCurr)))
        (Eq.mp (congrArg (fun x => O.lt (S.natNorm (S.jacInv (S.res x))) (S.natNorm (S.jacInv (S.res S.uCurr)))) hEq) S.nat_step_monotone)
        (O.le_refl (S.natNorm (S.jacInv (S.res S.uCurr))))
  ⟨hAff, ⟨hScaledMono, ⟨hProgress, O.lt_not_le _ _ S.nat_step_monotone⟩⟩⟩

-- =====================================================================
-- 第 2 环支线 B（statistical_thermodynamics）：平衡统计热力学与强度状态（无宏观时间演化算子，与支线 A 上游正交）
-- =====================================================================

/-- 平衡统计热力学可选建模假设（支线 B 起点）：定义于无宏观时间演化算子的静态系综之上，具有严格正统计样本测度下界。 -/
structure StaticEquilibriumEnsembleMeasureHyp
    (Pt : Type u) (State : Type v) (V : Type w) (O : OrderedValueDomain V) where
  measureSpace : AdditiveMeasureSpaceSpec Pt V O
  sampleRegion : AbstractRegion Pt
  sampleMeas : AbstractRegion Pt → V
  vMin : V
  timeFree : State → Prop
  eqState : State
  sample_meas_law : ∀ (A : AbstractRegion Pt), sampleMeas A = measureSpace.meas A
  vmin_pos : O.lt O.zero vMin
  sample_ge_vmin : O.le vMin (measureSpace.meas sampleRegion)
  eq_is_time_free : timeFree eqState

/-- 非空见证：StaticEquilibriumEnsembleMeasureHyp 在三支撑点正权测度（样本区域测度 8 ≥ 2 > 0）上存在可满足实例。 -/
theorem staticEquilibriumEnsembleMeasureHyp_nonempty :
    Nonempty (StaticEquilibriumEnsembleMeasureHyp Int Int Int intOrderedValueDomain) :=
  ⟨{
    measureSpace := {
      meas := intThreePointMass 0 3 5
      empty_zero := intThreePointMass_empty 0 3 5
      nonneg := intThreePointMass_nonneg 0 3 5 (by decide) (by decide) (by decide)
      disjoint_add := intThreePointMass_disjoint_add 0 3 5
    }
    sampleRegion := fun x => (0 : Int) < x
    sampleMeas := intThreePointMass 0 3 5
    vMin := 2
    timeFree := fun s => (0 : Int) < s
    eqState := 3
    sample_meas_law := fun _ => rfl
    vmin_pos := by decide
    sample_ge_vmin := by dsimp [intOrderedValueDomain]; simp [intThreePointMass]
    eq_is_time_free := by decide
  }⟩

private def intMin (a : Int) (b : Int) : Int :=
  if a ≤ b then a else b

private theorem intMin_le_left (a : Int) (b : Int) : intMin a b ≤ a := by
  unfold intMin
  by_cases h : a ≤ b
  · simp [h]
  · simp [h]; omega

private theorem intMin_le_right (a : Int) (b : Int) : intMin a b ≤ b := by
  unfold intMin
  by_cases h : a ≤ b
  · simp [h]
  · simp [h]

private theorem le_intMin (c : Int) (a : Int) (b : Int) (ha : c ≤ a) (hb : c ≤ b) : c ≤ intMin a b := by
  unfold intMin
  by_cases h : a ≤ b
  · simp [h]; exact ha
  · simp [h]; exact hb

private theorem intMin_mul_pos (lam : Int) (a : Int) (b : Int) (hLam : (0 : Int) < lam) :
    intMin (lam * a) (lam * b) = lam * intMin a b := by
  unfold intMin
  by_cases h : a ≤ b
  · have hMul : lam * a ≤ lam * b := Int.mul_le_mul_of_nonneg_left h (Int.le_of_lt hLam)
    simp [h, hMul]
  · have hLt : b < a := by omega
    have hMulLt : lam * b < lam * a := Int.mul_lt_mul_of_pos_left hLt hLam
    have hNot : ¬ (lam * a ≤ lam * b) := by omega
    simp [h, hNot]

private def int4ConcaveEntropy (s : Int × Int × Int) : Int :=
  intMin (6 * s.2.2) (intMin (s.1 + 5 * s.2.2) (intMin (5 * s.1 + 3 * s.2.2) (14 * s.1)))

private def int4VolPot (s : Int × Int × Int) : Int :=
  if s.2.2 < s.1 then 0 else if s.2.2 < 2 * s.1 then 1 else if s.2.2 < 3 * s.1 then 5 else 14

private def int4IntensivePot (s : Int × Int × Int) : Int :=
  if s.2.2 < s.1 then 6 else if s.2.2 < 2 * s.1 then 5 else if s.2.2 < 3 * s.1 then 3 else 0

private theorem int4_le_1 (s : Int × Int × Int) : int4ConcaveEntropy s ≤ 6 * s.2.2 :=
  intMin_le_left _ _

private theorem int4_le_2 (s : Int × Int × Int) : int4ConcaveEntropy s ≤ s.1 + 5 * s.2.2 :=
  Int.le_trans (intMin_le_right _ _) (intMin_le_left _ _)

private theorem int4_le_3 (s : Int × Int × Int) : int4ConcaveEntropy s ≤ 5 * s.1 + 3 * s.2.2 :=
  Int.le_trans (intMin_le_right _ _) (Int.le_trans (intMin_le_right _ _) (intMin_le_left _ _))

private theorem int4_le_4 (s : Int × Int × Int) : int4ConcaveEntropy s ≤ 14 * s.1 :=
  Int.le_trans (intMin_le_right _ _) (Int.le_trans (intMin_le_right _ _) (intMin_le_right _ _))

private theorem int4_eq_1 (s : Int × Int × Int) (hv : (0 : Int) < s.1) (h : s.2.2 ≤ s.1) :
    int4ConcaveEntropy s = 6 * s.2.2 :=
  Int.le_antisymm (int4_le_1 s)
    (le_intMin _ _ _ (Int.le_refl _)
      (le_intMin _ _ _ (by omega) (le_intMin _ _ _ (by omega) (by omega))))

private theorem int4_eq_2 (s : Int × Int × Int) (h1 : s.1 ≤ s.2.2) (h2 : s.2.2 ≤ 2 * s.1) :
    int4ConcaveEntropy s = s.1 + 5 * s.2.2 :=
  Int.le_antisymm (int4_le_2 s)
    (le_intMin _ _ _ (by omega)
      (le_intMin _ _ _ (Int.le_refl _) (le_intMin _ _ _ (by omega) (by omega))))

private theorem int4_eq_3 (s : Int × Int × Int) (h1 : 2 * s.1 ≤ s.2.2) (h2 : s.2.2 ≤ 3 * s.1) :
    int4ConcaveEntropy s = 5 * s.1 + 3 * s.2.2 :=
  Int.le_antisymm (int4_le_3 s)
    (le_intMin _ _ _ (by omega)
      (le_intMin _ _ _ (by omega) (le_intMin _ _ _ (Int.le_refl _) (by omega))))

private theorem int4_eq_4 (s : Int × Int × Int) (hv : (0 : Int) < s.1) (h1 : 3 * s.1 ≤ s.2.2) :
    int4ConcaveEntropy s = 14 * s.1 :=
  Int.le_antisymm (int4_le_4 s)
    (le_intMin _ _ _ (by omega)
      (le_intMin _ _ _ (by omega) (le_intMin _ _ _ (by omega) (Int.le_refl _))))

private theorem int4_superadd (s1 : Int × Int × Int) (s2 : Int × Int × Int) :
    int4ConcaveEntropy s1 + int4ConcaveEntropy s2 ≤
      int4ConcaveEntropy (s1.1 + s2.1, (s1.2.1 + s2.2.1, s1.2.2 + s2.2.2)) :=
  le_intMin _ _ _
    (Int.le_trans (Int.add_le_add (int4_le_1 s1) (int4_le_1 s2)) (by dsimp; omega))
    (le_intMin _ _ _
      (Int.le_trans (Int.add_le_add (int4_le_2 s1) (int4_le_2 s2)) (by dsimp; omega))
      (le_intMin _ _ _
        (Int.le_trans (Int.add_le_add (int4_le_3 s1) (int4_le_3 s2)) (by dsimp; omega))
        (Int.le_trans (Int.add_le_add (int4_le_4 s1) (int4_le_4 s2)) (by dsimp; omega))))

private theorem int4_euler (s : Int × Int × Int) (hv : (0 : Int) < s.1) :
    int4ConcaveEntropy s = int4VolPot s * s.1 + int4IntensivePot s * s.2.2 := by
  by_cases h1 : s.2.2 < s.1
  · have hE := int4_eq_1 s hv (by omega)
    dsimp [int4VolPot, int4IntensivePot]; simp [h1]; omega
  · by_cases h2 : s.2.2 < 2 * s.1
    · have hE := int4_eq_2 s (by omega) (by omega)
      dsimp [int4VolPot, int4IntensivePot]; simp [h1, h2]; omega
    · by_cases h3 : s.2.2 < 3 * s.1
      · have hE := int4_eq_3 s (by omega) (by omega)
        dsimp [int4VolPot, int4IntensivePot]; simp [h1, h2, h3]; omega
      · have hE := int4_eq_4 s hv (by omega)
        dsimp [int4VolPot, int4IntensivePot]; simp [h1, h2, h3]; omega

private theorem int4_supergrad (s : Int × Int × Int) (s' : Int × Int × Int) :
    int4ConcaveEntropy s' ≤ int4VolPot s * s'.1 + int4IntensivePot s * s'.2.2 := by
  by_cases h1 : s.2.2 < s.1
  · have hB := int4_le_1 s'
    dsimp [int4VolPot, int4IntensivePot]; simp [h1]; omega
  · by_cases h2 : s.2.2 < 2 * s.1
    · have hB := int4_le_2 s'
      dsimp [int4VolPot, int4IntensivePot]; simp [h1, h2]; omega
    · by_cases h3 : s.2.2 < 3 * s.1
      · have hB := int4_le_3 s'
        dsimp [int4VolPot, int4IntensivePot]; simp [h1, h2, h3]; omega
      · have hB := int4_le_4 s'
        dsimp [int4VolPot, int4IntensivePot]; simp [h1, h2, h3]; omega

private theorem int4_bilateral_plus (s : Int × Int × Int) (hv : (0 : Int) < s.1) :
    int4ConcaveEntropy (2 * s.1, (2 * s.2.1, 2 * s.2.2 + 1)) =
      2 * int4ConcaveEntropy s + int4IntensivePot s * 1 := by
  by_cases h1 : s.2.2 < s.1
  · have hA := int4_eq_1 s hv (by omega)
    have hP := int4_eq_1 (2 * s.1, (2 * s.2.1, 2 * s.2.2 + 1)) (by dsimp; omega) (by dsimp; omega)
    dsimp [int4IntensivePot] at hP ⊢; simp [h1]; omega
  · by_cases h2 : s.2.2 < 2 * s.1
    · have hA := int4_eq_2 s (by omega) (by omega)
      have hP := int4_eq_2 (2 * s.1, (2 * s.2.1, 2 * s.2.2 + 1)) (by dsimp; omega) (by dsimp; omega)
      dsimp [int4IntensivePot] at hP ⊢; simp [h1, h2]; omega
    · by_cases h3 : s.2.2 < 3 * s.1
      · have hA := int4_eq_3 s (by omega) (by omega)
        have hP := int4_eq_3 (2 * s.1, (2 * s.2.1, 2 * s.2.2 + 1)) (by dsimp; omega) (by dsimp; omega)
        dsimp [int4IntensivePot] at hP ⊢; simp [h1, h2, h3]; omega
      · have hA := int4_eq_4 s hv (by omega)
        have hP := int4_eq_4 (2 * s.1, (2 * s.2.1, 2 * s.2.2 + 1)) (by dsimp; omega) (by dsimp; omega)
        dsimp [int4IntensivePot] at hP ⊢; simp [h1, h2, h3]; omega

private theorem int4_bilateral_minus (s : Int × Int × Int) (hv : (0 : Int) < s.1)
    (hNe1 : s.2.2 ≠ s.1) (hNe2 : s.2.2 ≠ 2 * s.1) (hNe3 : s.2.2 ≠ 3 * s.1) :
    int4ConcaveEntropy (2 * s.1, (2 * s.2.1, 2 * s.2.2 + -1)) =
      2 * int4ConcaveEntropy s + -(int4IntensivePot s * 1) := by
  by_cases h1 : s.2.2 < s.1
  · have hA := int4_eq_1 s hv (by omega)
    have hM := int4_eq_1 (2 * s.1, (2 * s.2.1, 2 * s.2.2 + -1)) (by dsimp; omega) (by dsimp; omega)
    dsimp [int4IntensivePot] at hM ⊢; simp [h1]; omega
  · by_cases h2 : s.2.2 < 2 * s.1
    · have hA := int4_eq_2 s (by omega) (by omega)
      have hM := int4_eq_2 (2 * s.1, (2 * s.2.1, 2 * s.2.2 + -1)) (by dsimp; omega) (by dsimp; omega)
      dsimp [int4IntensivePot] at hM ⊢; simp [h1, h2]; omega
    · by_cases h3 : s.2.2 < 3 * s.1
      · have hA := int4_eq_3 s (by omega) (by omega)
        have hM := int4_eq_3 (2 * s.1, (2 * s.2.1, 2 * s.2.2 + -1)) (by dsimp; omega) (by dsimp; omega)
        dsimp [int4IntensivePot] at hM ⊢; simp [h1, h2, h3]; omega
      · have hA := int4_eq_4 s hv (by omega)
        have hM := int4_eq_4 (2 * s.1, (2 * s.2.1, 2 * s.2.2 + -1)) (by dsimp; omega) (by dsimp; omega)
        dsimp [int4IntensivePot] at hM ⊢; simp [h1, h2, h3]; omega

private theorem oid_le_of_add_le_add_left
    (R : Type u) (OD : OrderedIntegralDomain R) (c : R) (a : R) (b : R)
    (h : OD.ord.le (OD.domain.add c a) (OD.domain.add c b)) :
    OD.ord.le a b :=
  let D := OD.domain
  let A := integralDomainToGroup R D
  let h1 := oid_add_le_add_left R OD (D.add c a) (D.add c b) (D.neg c) h
  let hL : D.add (D.neg c) (D.add c a) = a :=
    Eq.trans (Eq.symm (D.add_assoc (D.neg c) c a))
      (Eq.trans (congrArg (fun t => D.add t a) (group_neg_add_self R A c)) (D.zero_add a))
  let hR : D.add (D.neg c) (D.add c b) = b :=
    Eq.trans (Eq.symm (D.add_assoc (D.neg c) c b))
      (Eq.trans (congrArg (fun t => D.add t b) (group_neg_add_self R A c)) (D.zero_add b))
  Eq.mp (congrArg (fun t => OD.ord.le t b) hL)
    (Eq.mp (congrArg (OD.ord.le (D.add (D.neg c) (D.add c a))) hR) h1)

/-- 平衡统计热力学结构：一次齐次凹熵超可加性、广延体积与能量坐标、欧拉恒等式、全局凹超梯度不等式及内点双侧能量方向扰动可微条件（纯静态系综，零时间演化算子，零强度势不变性与勒让德对偶结论前置字段）。 -/
structure HomogeneousConcaveEntropyDualSpec
    (State : Type u) (R : Type v) (OD : OrderedIntegralDomain R) where
  inDom : State → Prop
  addState : State → State → State
  scaleState : R → State → State
  shearTransform : State → State
  volExt : State → R
  energyExt : State → R
  entropy : State → R
  volPot : State → R
  intensivePot : State → R
  scale_dom : ∀ (lam : R) (s : State), OD.ord.lt OD.ord.zero lam → inDom s → inDom (scaleState lam s)
  shear_dom : ∀ (s : State), inDom s → inDom (shearTransform s)
  vol_homog_deg1 : ∀ (lam : R) (s : State), OD.ord.lt OD.ord.zero lam → inDom s → volExt (scaleState lam s) = OD.domain.mul lam (volExt s)
  energy_homog_deg1 : ∀ (lam : R) (s : State), OD.ord.lt OD.ord.zero lam → inDom s → energyExt (scaleState lam s) = OD.domain.mul lam (energyExt s)
  entropy_homog_deg1 : ∀ (lam : R) (s : State), OD.ord.lt OD.ord.zero lam → inDom s → entropy (scaleState lam s) = OD.domain.mul lam (entropy s)
  vol_shear_inv : ∀ (s : State), inDom s → volExt (shearTransform s) = volExt s
  energy_shear_inv : ∀ (s : State), inDom s → energyExt (shearTransform s) = energyExt s
  entropy_shear_inv : ∀ (s : State), inDom s → entropy (shearTransform s) = entropy s
  entropy_superadd : ∀ (s1 : State) (s2 : State), inDom s1 → inDom s2 → OD.ord.le (OD.domain.add (entropy s1) (entropy s2)) (entropy (addState s1 s2))
  euler_identity : ∀ (s : State), inDom s → entropy s = OD.domain.add (OD.domain.mul (volPot s) (volExt s)) (OD.domain.mul (intensivePot s) (energyExt s))
  concave_supergrad : ∀ (s : State) (s' : State), inDom s → inDom s' → OD.ord.le (entropy s') (OD.domain.add (OD.domain.mul (volPot s) (volExt s')) (OD.domain.mul (intensivePot s) (energyExt s')))
  interior_energy_bilateral_diff :
    ∀ (s : State), inDom s →
      ∃ (alpha : R) (dE : R) (sPlus : State) (sMinus : State),
        OD.ord.lt OD.ord.zero alpha ∧
        OD.ord.lt OD.ord.zero dE ∧
        inDom sPlus ∧
        inDom sMinus ∧
        volExt sPlus = OD.domain.mul alpha (volExt s) ∧
        energyExt sPlus = OD.domain.add (OD.domain.mul alpha (energyExt s)) dE ∧
        entropy sPlus = OD.domain.add (OD.domain.mul alpha (entropy s)) (OD.domain.mul (intensivePot s) dE) ∧
        volExt sMinus = OD.domain.mul alpha (volExt s) ∧
        energyExt sMinus = OD.domain.add (OD.domain.mul alpha (energyExt s)) (OD.domain.neg dE) ∧
        entropy sMinus = OD.domain.add (OD.domain.mul alpha (entropy s)) (OD.domain.neg (OD.domain.mul (intensivePot s) dE))

private def statThermoTripleDual :
    HomogeneousConcaveEntropyDualSpec (Int × Int × Int) Int intOrderedIntegralDomain := {
  inDom := fun s => (0 : Int) < s.1 ∧ (0 : Int) < s.2.2 ∧ s.2.2 ≠ s.1 ∧ s.2.2 ≠ 2 * s.1 ∧ s.2.2 ≠ 3 * s.1
  addState := fun s1 s2 => (s1.1 + s2.1, (s1.2.1 + s2.2.1, s1.2.2 + s2.2.2))
  scaleState := fun lam s => (lam * s.1, (lam * s.2.1, lam * s.2.2))
  shearTransform := fun s => (s.1, (s.2.1 + s.1, s.2.2))
  volExt := fun s => s.1
  energyExt := fun s => s.2.2
  entropy := int4ConcaveEntropy
  volPot := int4VolPot
  intensivePot := int4IntensivePot
  scale_dom := fun lam s hLam hDom => by
    dsimp [intOrderedIntegralDomain, intOrderedValueDomain] at hLam ⊢
    refine ⟨Int.mul_pos hLam hDom.1, Int.mul_pos hLam hDom.2.1, ?_, ?_, ?_⟩
    · intro hEq
      exact hDom.2.2.1 (oid_pos_mul_cancel_left Int intOrderedIntegralDomain lam s.2.2 s.1 hLam hEq)
    · intro hEq
      have hMul : lam * s.2.2 = lam * (2 * s.1) := by
        rw [hEq, Int.mul_left_comm]
      exact hDom.2.2.2.1 (oid_pos_mul_cancel_left Int intOrderedIntegralDomain lam s.2.2 (2 * s.1) hLam hMul)
    · intro hEq
      have hMul : lam * s.2.2 = lam * (3 * s.1) := by
        rw [hEq, Int.mul_left_comm]
      exact hDom.2.2.2.2 (oid_pos_mul_cancel_left Int intOrderedIntegralDomain lam s.2.2 (3 * s.1) hLam hMul)
  shear_dom := fun _ hDom => hDom
  vol_homog_deg1 := fun _ _ _ _ => rfl
  energy_homog_deg1 := fun _ _ _ _ => rfl
  entropy_homog_deg1 := fun lam s hLam _ => by
    dsimp [intOrderedIntegralDomain, intOrderedValueDomain, intIntegralDomain, int4ConcaveEntropy] at hLam ⊢
    have h1 : 6 * (lam * s.2.2) = lam * (6 * s.2.2) := Int.mul_left_comm 6 lam s.2.2
    have h2 : lam * s.1 + 5 * (lam * s.2.2) = lam * (s.1 + 5 * s.2.2) := by
      rw [Int.mul_left_comm 5 lam s.2.2, ← Int.mul_add]
    have h3 : 5 * (lam * s.1) + 3 * (lam * s.2.2) = lam * (5 * s.1 + 3 * s.2.2) := by
      rw [Int.mul_left_comm 5 lam s.1, Int.mul_left_comm 3 lam s.2.2, ← Int.mul_add]
    have h4 : 14 * (lam * s.1) = lam * (14 * s.1) := Int.mul_left_comm 14 lam s.1
    rw [h1, h2, h3, h4, intMin_mul_pos lam _ _ hLam, intMin_mul_pos lam _ _ hLam, intMin_mul_pos lam _ _ hLam]
  vol_shear_inv := fun _ _ => rfl
  energy_shear_inv := fun _ _ => rfl
  entropy_shear_inv := fun _ _ => rfl
  entropy_superadd := fun s1 s2 _ _ => int4_superadd s1 s2
  euler_identity := fun s hDom => int4_euler s hDom.1
  concave_supergrad := fun s s' _ _ => int4_supergrad s s'
  interior_energy_bilateral_diff := fun s hDom =>
    ⟨2, 1, (2 * s.1, (2 * s.2.1, 2 * s.2.2 + 1)), (2 * s.1, (2 * s.2.1, 2 * s.2.2 + -1)),
      by decide, by decide,
      ⟨by dsimp; omega, by dsimp; omega, by dsimp; omega, by dsimp; omega, by dsimp; omega⟩,
      ⟨by dsimp; omega, by dsimp; omega, by dsimp; omega, by dsimp; omega, by dsimp; omega⟩,
      rfl, rfl,
      int4_bilateral_plus s hDom.1,
      rfl, rfl,
      int4_bilateral_minus s hDom.1 hDom.2.2.1 hDom.2.2.2.1 hDom.2.2.2.2⟩
}

private theorem intensivePot_eq_of_supporting_euler
    (State : Type u) (R : Type v) (OD : OrderedIntegralDomain R)
    (D : HomogeneousConcaveEntropyDualSpec State R OD)
    (s : State) (t : State)
    (hs : D.inDom s) (ht : D.inDom t)
    (hSupp : OD.domain.add (OD.domain.mul (D.volPot t) (D.volExt s)) (OD.domain.mul (D.intensivePot t) (D.energyExt s)) = D.entropy s) :
    D.intensivePot t = D.intensivePot s :=
  let Ring := OD.domain
  let A := integralDomainToGroup R Ring
  match D.interior_energy_bilateral_diff s hs with
  | ⟨alpha, dE, sPlus, sMinus, _, hdEPos, hPlusDom, hMinusDom,
     hVolPlus, hEnPlus, hEntPlus, hVolMinus, hEnMinus, hEntMinus⟩ =>
    let hDistAlpha :
        Ring.add
          (Ring.mul (D.volPot t) (Ring.mul alpha (D.volExt s)))
          (Ring.mul (D.intensivePot t) (Ring.mul alpha (D.energyExt s))) =
        Ring.mul alpha (D.entropy s) :=
      Eq.trans
        (congrArg (fun x => Ring.add x (Ring.mul (D.intensivePot t) (Ring.mul alpha (D.energyExt s))))
          (Eq.trans (Eq.symm (Ring.mul_assoc (D.volPot t) alpha (D.volExt s)))
            (Eq.trans (congrArg (fun x => Ring.mul x (D.volExt s)) (Ring.mul_comm (D.volPot t) alpha))
              (Ring.mul_assoc alpha (D.volPot t) (D.volExt s)))))
        (Eq.trans
          (congrArg (Ring.add (Ring.mul alpha (Ring.mul (D.volPot t) (D.volExt s))))
            (Eq.trans (Eq.symm (Ring.mul_assoc (D.intensivePot t) alpha (D.energyExt s)))
              (Eq.trans (congrArg (fun x => Ring.mul x (D.energyExt s)) (Ring.mul_comm (D.intensivePot t) alpha))
                (Ring.mul_assoc alpha (D.intensivePot t) (D.energyExt s)))))
          (Eq.trans
            (Eq.symm (Ring.left_distrib alpha (Ring.mul (D.volPot t) (D.volExt s)) (Ring.mul (D.intensivePot t) (D.energyExt s))))
            (congrArg (Ring.mul alpha) hSupp)))
    let hSupPlusRaw := D.concave_supergrad t sPlus ht hPlusDom
    let hRhsPlus :
        Ring.add (Ring.mul (D.volPot t) (D.volExt sPlus)) (Ring.mul (D.intensivePot t) (D.energyExt sPlus)) =
        Ring.add (Ring.mul alpha (D.entropy s)) (Ring.mul (D.intensivePot t) dE) :=
      Eq.trans
        (congrArg (fun x => Ring.add (Ring.mul (D.volPot t) x) (Ring.mul (D.intensivePot t) (D.energyExt sPlus))) hVolPlus)
        (Eq.trans
          (congrArg (fun x => Ring.add (Ring.mul (D.volPot t) (Ring.mul alpha (D.volExt s))) (Ring.mul (D.intensivePot t) x)) hEnPlus)
          (Eq.trans
            (congrArg (Ring.add (Ring.mul (D.volPot t) (Ring.mul alpha (D.volExt s))))
              (Ring.left_distrib (D.intensivePot t) (Ring.mul alpha (D.energyExt s)) dE))
            (Eq.trans
              (Eq.symm (Ring.add_assoc
                (Ring.mul (D.volPot t) (Ring.mul alpha (D.volExt s)))
                (Ring.mul (D.intensivePot t) (Ring.mul alpha (D.energyExt s)))
                (Ring.mul (D.intensivePot t) dE)))
              (congrArg (fun x => Ring.add x (Ring.mul (D.intensivePot t) dE)) hDistAlpha))))
    let hPlusLe : OD.ord.le (Ring.mul (D.intensivePot s) dE) (Ring.mul (D.intensivePot t) dE) :=
      oid_le_of_add_le_add_left R OD (Ring.mul alpha (D.entropy s))
        (Ring.mul (D.intensivePot s) dE) (Ring.mul (D.intensivePot t) dE)
        (Eq.mp (congrArg (fun x => OD.ord.le x (Ring.add (Ring.mul alpha (D.entropy s)) (Ring.mul (D.intensivePot t) dE))) hEntPlus)
          (Eq.mp (congrArg (OD.ord.le (D.entropy sPlus)) hRhsPlus) hSupPlusRaw))
    let hSupMinusRaw := D.concave_supergrad t sMinus ht hMinusDom
    let hRhsMinus :
        Ring.add (Ring.mul (D.volPot t) (D.volExt sMinus)) (Ring.mul (D.intensivePot t) (D.energyExt sMinus)) =
        Ring.add (Ring.mul alpha (D.entropy s)) (Ring.neg (Ring.mul (D.intensivePot t) dE)) :=
      Eq.trans
        (congrArg (fun x => Ring.add (Ring.mul (D.volPot t) x) (Ring.mul (D.intensivePot t) (D.energyExt sMinus))) hVolMinus)
        (Eq.trans
          (congrArg (fun x => Ring.add (Ring.mul (D.volPot t) (Ring.mul alpha (D.volExt s))) (Ring.mul (D.intensivePot t) x)) hEnMinus)
          (Eq.trans
            (congrArg (Ring.add (Ring.mul (D.volPot t) (Ring.mul alpha (D.volExt s))))
              (Eq.trans
                (Ring.left_distrib (D.intensivePot t) (Ring.mul alpha (D.energyExt s)) (Ring.neg dE))
                (congrArg (Ring.add (Ring.mul (D.intensivePot t) (Ring.mul alpha (D.energyExt s))))
                  (ring_mul_neg_right R Ring (D.intensivePot t) dE))))
            (Eq.trans
              (Eq.symm (Ring.add_assoc
                (Ring.mul (D.volPot t) (Ring.mul alpha (D.volExt s)))
                (Ring.mul (D.intensivePot t) (Ring.mul alpha (D.energyExt s)))
                (Ring.neg (Ring.mul (D.intensivePot t) dE))))
              (congrArg (fun x => Ring.add x (Ring.neg (Ring.mul (D.intensivePot t) dE))) hDistAlpha))))
    let hNegLe : OD.ord.le (Ring.neg (Ring.mul (D.intensivePot s) dE)) (Ring.neg (Ring.mul (D.intensivePot t) dE)) :=
      oid_le_of_add_le_add_left R OD (Ring.mul alpha (D.entropy s))
        (Ring.neg (Ring.mul (D.intensivePot s) dE)) (Ring.neg (Ring.mul (D.intensivePot t) dE))
        (Eq.mp (congrArg (fun x => OD.ord.le x (Ring.add (Ring.mul alpha (D.entropy s)) (Ring.neg (Ring.mul (D.intensivePot t) dE)))) hEntMinus)
          (Eq.mp (congrArg (OD.ord.le (D.entropy sMinus)) hRhsMinus) hSupMinusRaw))
    let hMinusLe : OD.ord.le (Ring.mul (D.intensivePot t) dE) (Ring.mul (D.intensivePot s) dE) :=
      Eq.mp (congrArg (fun x => OD.ord.le x (Ring.mul (D.intensivePot s) dE)) (group_neg_neg R A (Ring.mul (D.intensivePot t) dE)))
        (Eq.mp (congrArg (OD.ord.le (Ring.neg (Ring.neg (Ring.mul (D.intensivePot t) dE)))) (group_neg_neg R A (Ring.mul (D.intensivePot s) dE)))
          (oid_neg_le_neg_of_le R OD (Ring.neg (Ring.mul (D.intensivePot s) dE)) (Ring.neg (Ring.mul (D.intensivePot t) dE)) hNegLe))
    let hMulEq : Ring.mul (D.intensivePot t) dE = Ring.mul (D.intensivePot s) dE :=
      OD.ord.le_antisymm (Ring.mul (D.intensivePot t) dE) (Ring.mul (D.intensivePot s) dE) hMinusLe hPlusLe
    oid_pos_mul_cancel_left R OD dE (D.intensivePot t) (D.intensivePot s) hdEPos
      (Eq.trans (Ring.mul_comm dE (D.intensivePot t)) (Eq.trans hMulEq (Ring.mul_comm (D.intensivePot s) dE)))

/-- 非空见证：HomogeneousConcaveEntropyDualSpec 在三维纯相可微锥上存在四斜率分片线性凹齐次熵 S(V,M,U) = min(6U, V+5U, 5V+3U, 14V) 实例。 -/
theorem homogeneousConcaveEntropyDualSpec_nonempty :
    Nonempty (HomogeneousConcaveEntropyDualSpec (Int × Int × Int) Int intOrderedIntegralDomain) :=
  ⟨statThermoTripleDual⟩

/-- 平衡统计热力学条件定理：在静态平衡统计系综正样本测度假设下，仅由广延一次齐次性、欧拉恒等式、全局凹超梯度与内点双侧扰动纯代数导出：共轭强度势对任意正尺度 λ > 0（及样本测度）满足零阶齐次不变性、对保测剪切严格不变，且满足全局凹熵 Massieu/勒让德对偶上界（在平衡态取等）与超可加性。 -/
theorem homogeneous_concave_entropy_intensive_potential_duality
    (Pt : Type u) (State : Type v) (R : Type w) (OD : OrderedIntegralDomain R)
    (H : StaticEquilibriumEnsembleMeasureHyp Pt State R OD.ord)
    (D : HomogeneousConcaveEntropyDualSpec State R OD)
    (hTimeFreeDom : ∀ (s : State), H.timeFree s → D.inDom s) :
    OD.ord.lt OD.ord.zero (H.sampleMeas H.sampleRegion) ∧
    (∀ (lam : R), OD.ord.lt OD.ord.zero lam →
      D.intensivePot (D.scaleState lam H.eqState) = D.intensivePot H.eqState) ∧
    D.intensivePot (D.scaleState (H.sampleMeas H.sampleRegion) H.eqState) = D.intensivePot H.eqState ∧
    D.intensivePot (D.shearTransform H.eqState) = D.intensivePot H.eqState ∧
    (∀ (s' : State), D.inDom s' →
      OD.ord.le
        (OD.domain.add (D.entropy s') (OD.domain.neg (OD.domain.mul (D.intensivePot H.eqState) (D.energyExt s'))))
        (OD.domain.mul (D.volPot H.eqState) (D.volExt s'))) ∧
    OD.domain.add (D.entropy H.eqState) (OD.domain.neg (OD.domain.mul (D.intensivePot H.eqState) (D.energyExt H.eqState))) =
      OD.domain.mul (D.volPot H.eqState) (D.volExt H.eqState) ∧
    OD.ord.le
      (OD.domain.add (D.entropy H.eqState) (D.entropy H.eqState))
      (D.entropy (D.addState H.eqState (D.shearTransform H.eqState))) :=
  let Ring := OD.domain
  let hMeasPosRaw : OD.ord.lt OD.ord.zero (H.measureSpace.meas H.sampleRegion) :=
    OD.ord.lt_of_lt_of_le OD.ord.zero H.vMin (H.measureSpace.meas H.sampleRegion) H.vmin_pos H.sample_ge_vmin
  let hMeasPos : OD.ord.lt OD.ord.zero (H.sampleMeas H.sampleRegion) :=
    Eq.mp (congrArg (OD.ord.lt OD.ord.zero) (Eq.symm (H.sample_meas_law H.sampleRegion))) hMeasPosRaw
  let hDom : D.inDom H.eqState := hTimeFreeDom H.eqState H.eq_is_time_free
  let hAllScale : ∀ (lam : R), OD.ord.lt OD.ord.zero lam →
      D.intensivePot (D.scaleState lam H.eqState) = D.intensivePot H.eqState :=
    fun lam hLam =>
      let t := D.scaleState lam H.eqState
      let ht : D.inDom t := D.scale_dom lam H.eqState hLam hDom
      let hMulEuler :
          Ring.mul lam (Ring.add (Ring.mul (D.volPot t) (D.volExt H.eqState)) (Ring.mul (D.intensivePot t) (D.energyExt H.eqState))) =
          Ring.mul lam (D.entropy H.eqState) :=
        Eq.trans
          (Ring.left_distrib lam (Ring.mul (D.volPot t) (D.volExt H.eqState)) (Ring.mul (D.intensivePot t) (D.energyExt H.eqState)))
          (Eq.trans
            (congrArg (fun x => Ring.add x (Ring.mul lam (Ring.mul (D.intensivePot t) (D.energyExt H.eqState))))
              (Eq.trans (Eq.symm (Ring.mul_assoc lam (D.volPot t) (D.volExt H.eqState)))
                (Eq.trans (congrArg (fun x => Ring.mul x (D.volExt H.eqState)) (Ring.mul_comm lam (D.volPot t)))
                  (Eq.trans (Ring.mul_assoc (D.volPot t) lam (D.volExt H.eqState))
                    (congrArg (Ring.mul (D.volPot t)) (Eq.symm (D.vol_homog_deg1 lam H.eqState hLam hDom)))))))
            (Eq.trans
              (congrArg (Ring.add (Ring.mul (D.volPot t) (D.volExt t)))
                (Eq.trans (Eq.symm (Ring.mul_assoc lam (D.intensivePot t) (D.energyExt H.eqState)))
                  (Eq.trans (congrArg (fun x => Ring.mul x (D.energyExt H.eqState)) (Ring.mul_comm lam (D.intensivePot t)))
                    (Eq.trans (Ring.mul_assoc (D.intensivePot t) lam (D.energyExt H.eqState))
                      (congrArg (Ring.mul (D.intensivePot t)) (Eq.symm (D.energy_homog_deg1 lam H.eqState hLam hDom)))))))
              (Eq.trans (Eq.symm (D.euler_identity t ht)) (D.entropy_homog_deg1 lam H.eqState hLam hDom))))
      let hSupp := oid_pos_mul_cancel_left R OD lam
        (Ring.add (Ring.mul (D.volPot t) (D.volExt H.eqState)) (Ring.mul (D.intensivePot t) (D.energyExt H.eqState)))
        (D.entropy H.eqState) hLam hMulEuler
      intensivePot_eq_of_supporting_euler State R OD D H.eqState t hDom ht hSupp
  let hZeroHomog : D.intensivePot (D.scaleState (H.sampleMeas H.sampleRegion) H.eqState) = D.intensivePot H.eqState :=
    hAllScale (H.sampleMeas H.sampleRegion) hMeasPos
  let hShearDom : D.inDom (D.shearTransform H.eqState) := D.shear_dom H.eqState hDom
  let hShearSupp :
      Ring.add (Ring.mul (D.volPot (D.shearTransform H.eqState)) (D.volExt H.eqState))
        (Ring.mul (D.intensivePot (D.shearTransform H.eqState)) (D.energyExt H.eqState)) =
      D.entropy H.eqState :=
    Eq.trans
      (congrArg (fun x => Ring.add (Ring.mul (D.volPot (D.shearTransform H.eqState)) x)
        (Ring.mul (D.intensivePot (D.shearTransform H.eqState)) (D.energyExt H.eqState)))
        (Eq.symm (D.vol_shear_inv H.eqState hDom)))
      (Eq.trans
        (congrArg (fun x => Ring.add (Ring.mul (D.volPot (D.shearTransform H.eqState)) (D.volExt (D.shearTransform H.eqState)))
          (Ring.mul (D.intensivePot (D.shearTransform H.eqState)) x))
          (Eq.symm (D.energy_shear_inv H.eqState hDom)))
        (Eq.trans (Eq.symm (D.euler_identity (D.shearTransform H.eqState) hShearDom))
          (D.entropy_shear_inv H.eqState hDom)))
  let hShearInv : D.intensivePot (D.shearTransform H.eqState) = D.intensivePot H.eqState :=
    intensivePot_eq_of_supporting_euler State R OD D H.eqState (D.shearTransform H.eqState) hDom hShearDom hShearSupp
  let hDualBound : ∀ (s' : State), D.inDom s' →
      OD.ord.le
        (Ring.add (D.entropy s') (Ring.neg (Ring.mul (D.intensivePot H.eqState) (D.energyExt s'))))
        (Ring.mul (D.volPot H.eqState) (D.volExt s')) :=
    fun s' hs' =>
      let hRaw := D.concave_supergrad H.eqState s' hDom hs'
      let hSub := oid_add_le_add_right R OD (D.entropy s')
        (Ring.add (Ring.mul (D.volPot H.eqState) (D.volExt s')) (Ring.mul (D.intensivePot H.eqState) (D.energyExt s')))
        (Ring.neg (Ring.mul (D.intensivePot H.eqState) (D.energyExt s')))
        hRaw
      let hCancel :
          Ring.add
            (Ring.add (Ring.mul (D.volPot H.eqState) (D.volExt s')) (Ring.mul (D.intensivePot H.eqState) (D.energyExt s')))
            (Ring.neg (Ring.mul (D.intensivePot H.eqState) (D.energyExt s'))) =
          Ring.mul (D.volPot H.eqState) (D.volExt s') :=
        Eq.trans
          (Ring.add_assoc (Ring.mul (D.volPot H.eqState) (D.volExt s'))
            (Ring.mul (D.intensivePot H.eqState) (D.energyExt s'))
            (Ring.neg (Ring.mul (D.intensivePot H.eqState) (D.energyExt s'))))
          (Eq.trans
            (congrArg (Ring.add (Ring.mul (D.volPot H.eqState) (D.volExt s')))
              (Ring.add_neg (Ring.mul (D.intensivePot H.eqState) (D.energyExt s'))))
            (Ring.add_zero (Ring.mul (D.volPot H.eqState) (D.volExt s'))))
      Eq.mp (congrArg (OD.ord.le (Ring.add (D.entropy s') (Ring.neg (Ring.mul (D.intensivePot H.eqState) (D.energyExt s'))))) hCancel) hSub
  let hDualEq :
      Ring.add (D.entropy H.eqState) (Ring.neg (Ring.mul (D.intensivePot H.eqState) (D.energyExt H.eqState))) =
      Ring.mul (D.volPot H.eqState) (D.volExt H.eqState) :=
    Eq.trans
      (congrArg (fun x => Ring.add x (Ring.neg (Ring.mul (D.intensivePot H.eqState) (D.energyExt H.eqState))))
        (D.euler_identity H.eqState hDom))
      (Eq.trans
        (Ring.add_assoc (Ring.mul (D.volPot H.eqState) (D.volExt H.eqState))
          (Ring.mul (D.intensivePot H.eqState) (D.energyExt H.eqState))
          (Ring.neg (Ring.mul (D.intensivePot H.eqState) (D.energyExt H.eqState))))
        (Eq.trans
          (congrArg (Ring.add (Ring.mul (D.volPot H.eqState) (D.volExt H.eqState)))
            (Ring.add_neg (Ring.mul (D.intensivePot H.eqState) (D.energyExt H.eqState))))
          (Ring.add_zero (Ring.mul (D.volPot H.eqState) (D.volExt H.eqState)))))
  let hSuper :
      OD.ord.le
        (Ring.add (D.entropy H.eqState) (D.entropy H.eqState))
        (D.entropy (D.addState H.eqState (D.shearTransform H.eqState))) :=
    Eq.mp
      (congrArg (fun x => OD.ord.le (Ring.add (D.entropy H.eqState) x) (D.entropy (D.addState H.eqState (D.shearTransform H.eqState))))
        (D.entropy_shear_inv H.eqState hDom))
      (D.entropy_superadd H.eqState (D.shearTransform H.eqState) hDom hShearDom)
  ⟨hMeasPos, ⟨hAllScale, ⟨hZeroHomog, ⟨hShearInv, ⟨hDualBound, ⟨hDualEq, hSuper⟩⟩⟩⟩⟩⟩

/-- 平衡统计热力学结构：分相广延能量独立参考零点偏移与凹熵能量线性规范平移耦合骨架（直接绑定 dual.energyExt、凹熵欧拉支承与全局超梯度，零结论前置）。 -/
structure PhaseReferenceAffineGaugeSpec
    (State : Type u) (R : Type v) (OD : OrderedIntegralDomain R) where
  dual : HomogeneousConcaveEntropyDualSpec State R OD
  shiftedEntropy : State → R
  shiftedIntensive : State → R
  state1 : State
  state2 : State
  offset1 : R
  offset2 : R
  shiftedEnergy1 : R
  shiftedEnergy2 : R
  commonShift : R
  in_dom1 : dual.inDom state1
  in_dom2 : dual.inDom state2
  shifted_energy1_def : shiftedEnergy1 = OD.domain.add (dual.energyExt state1) offset1
  shifted_energy2_def : shiftedEnergy2 = OD.domain.add (dual.energyExt state2) offset2
  shifted_entropy_def :
    ∀ (s : State), dual.inDom s →
      shiftedEntropy s = OD.domain.add (dual.entropy s) (OD.domain.mul commonShift (dual.energyExt s))
  shifted_euler :
    ∀ (s : State), dual.inDom s →
      shiftedEntropy s =
        OD.domain.add
          (OD.domain.mul (dual.volPot s) (dual.volExt s))
          (OD.domain.mul (shiftedIntensive s) (dual.energyExt s))
  shifted_supergrad :
    ∀ (s : State) (s' : State), dual.inDom s → dual.inDom s' →
      OD.ord.le (shiftedEntropy s')
        (OD.domain.add
          (OD.domain.mul (dual.volPot s) (dual.volExt s'))
          (OD.domain.mul (shiftedIntensive s) (dual.energyExt s')))

private theorem derive_shifted_intensive_from_bilateral_diff
    (State : Type u) (R : Type v) (OD : OrderedIntegralDomain R)
    (G : PhaseReferenceAffineGaugeSpec State R OD)
    (s : State) (hs : G.dual.inDom s) :
    G.shiftedIntensive s = OD.domain.add (G.dual.intensivePot s) G.commonShift :=
  let D := G.dual
  let Ring := OD.domain
  let A := integralDomainToGroup R Ring
  match D.interior_energy_bilateral_diff s hs with
  | ⟨alpha, dE, sPlus, sMinus, _, hdEPos, hPlusDom, hMinusDom,
     hVolPlus, hEnPlus, hEntPlus, hVolMinus, hEnMinus, hEntMinus⟩ =>
    let targetPot := Ring.add (D.intensivePot s) G.commonShift
    let baseShiftEnt := Ring.mul alpha (G.shiftedEntropy s)
    let hShiftS : G.shiftedEntropy s = Ring.add (D.entropy s) (Ring.mul G.commonShift (D.energyExt s)) :=
      G.shifted_entropy_def s hs
    let hDistAlpha :
        Ring.add
          (Ring.mul (D.volPot s) (Ring.mul alpha (D.volExt s)))
          (Ring.mul (G.shiftedIntensive s) (Ring.mul alpha (D.energyExt s))) =
        baseShiftEnt :=
      Eq.trans
        (congrArg (fun x => Ring.add x (Ring.mul (G.shiftedIntensive s) (Ring.mul alpha (D.energyExt s))))
          (Eq.trans (Eq.symm (Ring.mul_assoc (D.volPot s) alpha (D.volExt s)))
            (Eq.trans (congrArg (fun x => Ring.mul x (D.volExt s)) (Ring.mul_comm (D.volPot s) alpha))
              (Ring.mul_assoc alpha (D.volPot s) (D.volExt s)))))
        (Eq.trans
          (congrArg (Ring.add (Ring.mul alpha (Ring.mul (D.volPot s) (D.volExt s))))
            (Eq.trans (Eq.symm (Ring.mul_assoc (G.shiftedIntensive s) alpha (D.energyExt s)))
              (Eq.trans (congrArg (fun x => Ring.mul x (D.energyExt s)) (Ring.mul_comm (G.shiftedIntensive s) alpha))
                (Ring.mul_assoc alpha (G.shiftedIntensive s) (D.energyExt s)))))
          (Eq.trans
            (Eq.symm (Ring.left_distrib alpha (Ring.mul (D.volPot s) (D.volExt s)) (Ring.mul (G.shiftedIntensive s) (D.energyExt s))))
            (congrArg (Ring.mul alpha) (Eq.symm (G.shifted_euler s hs)))))
    let hAlphaBaseExpand :
        baseShiftEnt =
          Ring.add (Ring.mul alpha (D.entropy s)) (Ring.mul G.commonShift (Ring.mul alpha (D.energyExt s))) :=
      Eq.trans
        (congrArg (Ring.mul alpha) hShiftS)
        (Eq.trans
          (Ring.left_distrib alpha (D.entropy s) (Ring.mul G.commonShift (D.energyExt s)))
          (congrArg (Ring.add (Ring.mul alpha (D.entropy s)))
            (Eq.trans (Eq.symm (Ring.mul_assoc alpha G.commonShift (D.energyExt s)))
              (Eq.trans (congrArg (fun x => Ring.mul x (D.energyExt s)) (Ring.mul_comm alpha G.commonShift))
                (Ring.mul_assoc G.commonShift alpha (D.energyExt s))))))
    let hLhsPlus : G.shiftedEntropy sPlus = Ring.add baseShiftEnt (Ring.mul targetPot dE) :=
      Eq.trans (G.shifted_entropy_def sPlus hPlusDom)
        (Eq.trans (congrArg (fun x => Ring.add x (Ring.mul G.commonShift (D.energyExt sPlus))) hEntPlus)
          (Eq.trans
            (congrArg (Ring.add (Ring.add (Ring.mul alpha (D.entropy s)) (Ring.mul (D.intensivePot s) dE)))
              (Eq.trans (congrArg (Ring.mul G.commonShift) hEnPlus)
                (Ring.left_distrib G.commonShift (Ring.mul alpha (D.energyExt s)) dE)))
            (Eq.trans
              (group_four_rearrange R A
                (Ring.mul alpha (D.entropy s))
                (Ring.mul (D.intensivePot s) dE)
                (Ring.mul G.commonShift (Ring.mul alpha (D.energyExt s)))
                (Ring.mul G.commonShift dE))
              (Eq.trans
                (congrArg (fun t => Ring.add t (Ring.add (Ring.mul alpha (D.entropy s)) (Ring.mul G.commonShift dE)))
                  (Ring.add_comm (Ring.mul G.commonShift (Ring.mul alpha (D.energyExt s))) (Ring.mul (D.intensivePot s) dE)))
                (Eq.trans
                  (group_four_rearrange R A
                    (Ring.mul (D.intensivePot s) dE)
                    (Ring.mul G.commonShift (Ring.mul alpha (D.energyExt s)))
                    (Ring.mul alpha (D.entropy s))
                    (Ring.mul G.commonShift dE))
                  (Eq.trans
                    (congrArg (fun l => Ring.add l (Ring.add (Ring.mul (D.intensivePot s) dE) (Ring.mul G.commonShift dE)))
                      (Eq.symm hAlphaBaseExpand))
                    (congrArg (Ring.add baseShiftEnt)
                      (Eq.symm (ring_right_distrib R Ring (D.intensivePot s) G.commonShift dE)))))))))
    let hRhsPlus :
        Ring.add (Ring.mul (D.volPot s) (D.volExt sPlus)) (Ring.mul (G.shiftedIntensive s) (D.energyExt sPlus)) =
        Ring.add baseShiftEnt (Ring.mul (G.shiftedIntensive s) dE) :=
      Eq.trans
        (congrArg (fun x => Ring.add (Ring.mul (D.volPot s) x) (Ring.mul (G.shiftedIntensive s) (D.energyExt sPlus))) hVolPlus)
        (Eq.trans
          (congrArg (fun x => Ring.add (Ring.mul (D.volPot s) (Ring.mul alpha (D.volExt s))) (Ring.mul (G.shiftedIntensive s) x)) hEnPlus)
          (Eq.trans
            (congrArg (Ring.add (Ring.mul (D.volPot s) (Ring.mul alpha (D.volExt s))))
              (Ring.left_distrib (G.shiftedIntensive s) (Ring.mul alpha (D.energyExt s)) dE))
            (Eq.trans
              (Eq.symm (Ring.add_assoc
                (Ring.mul (D.volPot s) (Ring.mul alpha (D.volExt s)))
                (Ring.mul (G.shiftedIntensive s) (Ring.mul alpha (D.energyExt s)))
                (Ring.mul (G.shiftedIntensive s) dE)))
              (congrArg (fun x => Ring.add x (Ring.mul (G.shiftedIntensive s) dE)) hDistAlpha))))
    let hPlusLe : OD.ord.le (Ring.mul targetPot dE) (Ring.mul (G.shiftedIntensive s) dE) :=
      oid_le_of_add_le_add_left R OD baseShiftEnt (Ring.mul targetPot dE) (Ring.mul (G.shiftedIntensive s) dE)
        (Eq.mp (congrArg (fun l => OD.ord.le l (Ring.add baseShiftEnt (Ring.mul (G.shiftedIntensive s) dE))) hLhsPlus)
          (Eq.mp (congrArg (OD.ord.le (G.shiftedEntropy sPlus)) hRhsPlus)
            (G.shifted_supergrad s sPlus hs hPlusDom)))
    let hLhsMinus : G.shiftedEntropy sMinus = Ring.add baseShiftEnt (Ring.neg (Ring.mul targetPot dE)) :=
      Eq.trans (G.shifted_entropy_def sMinus hMinusDom)
        (Eq.trans (congrArg (fun x => Ring.add x (Ring.mul G.commonShift (D.energyExt sMinus))) hEntMinus)
          (Eq.trans
            (congrArg (Ring.add (Ring.add (Ring.mul alpha (D.entropy s)) (Ring.neg (Ring.mul (D.intensivePot s) dE))))
              (Eq.trans (congrArg (Ring.mul G.commonShift) hEnMinus)
                (Eq.trans (Ring.left_distrib G.commonShift (Ring.mul alpha (D.energyExt s)) (Ring.neg dE))
                  (congrArg (Ring.add (Ring.mul G.commonShift (Ring.mul alpha (D.energyExt s))))
                    (ring_mul_neg_right R Ring G.commonShift dE)))))
            (Eq.trans
              (group_four_rearrange R A
                (Ring.mul alpha (D.entropy s))
                (Ring.neg (Ring.mul (D.intensivePot s) dE))
                (Ring.mul G.commonShift (Ring.mul alpha (D.energyExt s)))
                (Ring.neg (Ring.mul G.commonShift dE)))
              (Eq.trans
                (congrArg (fun t => Ring.add t (Ring.add (Ring.mul alpha (D.entropy s)) (Ring.neg (Ring.mul G.commonShift dE))))
                  (Ring.add_comm (Ring.mul G.commonShift (Ring.mul alpha (D.energyExt s))) (Ring.neg (Ring.mul (D.intensivePot s) dE))))
                (Eq.trans
                  (group_four_rearrange R A
                    (Ring.neg (Ring.mul (D.intensivePot s) dE))
                    (Ring.mul G.commonShift (Ring.mul alpha (D.energyExt s)))
                    (Ring.mul alpha (D.entropy s))
                    (Ring.neg (Ring.mul G.commonShift dE)))
                  (Eq.trans
                    (congrArg (fun l => Ring.add l (Ring.add (Ring.neg (Ring.mul (D.intensivePot s) dE)) (Ring.neg (Ring.mul G.commonShift dE))))
                      (Eq.symm hAlphaBaseExpand))
                    (congrArg (Ring.add baseShiftEnt)
                      (Eq.trans
                        (Eq.symm (group_neg_add_distrib R A (Ring.mul (D.intensivePot s) dE) (Ring.mul G.commonShift dE)))
                        (congrArg Ring.neg (Eq.symm (ring_right_distrib R Ring (D.intensivePot s) G.commonShift dE)))))))))))
    let hRhsMinus :
        Ring.add (Ring.mul (D.volPot s) (D.volExt sMinus)) (Ring.mul (G.shiftedIntensive s) (D.energyExt sMinus)) =
        Ring.add baseShiftEnt (Ring.neg (Ring.mul (G.shiftedIntensive s) dE)) :=
      Eq.trans
        (congrArg (fun x => Ring.add (Ring.mul (D.volPot s) x) (Ring.mul (G.shiftedIntensive s) (D.energyExt sMinus))) hVolMinus)
        (Eq.trans
          (congrArg (fun x => Ring.add (Ring.mul (D.volPot s) (Ring.mul alpha (D.volExt s))) (Ring.mul (G.shiftedIntensive s) x)) hEnMinus)
          (Eq.trans
            (congrArg (Ring.add (Ring.mul (D.volPot s) (Ring.mul alpha (D.volExt s))))
              (Eq.trans
                (Ring.left_distrib (G.shiftedIntensive s) (Ring.mul alpha (D.energyExt s)) (Ring.neg dE))
                (congrArg (Ring.add (Ring.mul (G.shiftedIntensive s) (Ring.mul alpha (D.energyExt s))))
                  (ring_mul_neg_right R Ring (G.shiftedIntensive s) dE))))
            (Eq.trans
              (Eq.symm (Ring.add_assoc
                (Ring.mul (D.volPot s) (Ring.mul alpha (D.volExt s)))
                (Ring.mul (G.shiftedIntensive s) (Ring.mul alpha (D.energyExt s)))
                (Ring.neg (Ring.mul (G.shiftedIntensive s) dE))))
              (congrArg (fun x => Ring.add x (Ring.neg (Ring.mul (G.shiftedIntensive s) dE))) hDistAlpha))))
    let hNegLe : OD.ord.le (Ring.neg (Ring.mul targetPot dE)) (Ring.neg (Ring.mul (G.shiftedIntensive s) dE)) :=
      oid_le_of_add_le_add_left R OD baseShiftEnt
        (Ring.neg (Ring.mul targetPot dE)) (Ring.neg (Ring.mul (G.shiftedIntensive s) dE))
        (Eq.mp (congrArg (fun l => OD.ord.le l (Ring.add baseShiftEnt (Ring.neg (Ring.mul (G.shiftedIntensive s) dE)))) hLhsMinus)
          (Eq.mp (congrArg (OD.ord.le (G.shiftedEntropy sMinus)) hRhsMinus)
            (G.shifted_supergrad s sMinus hs hMinusDom)))
    let hMinusLe : OD.ord.le (Ring.mul (G.shiftedIntensive s) dE) (Ring.mul targetPot dE) :=
      Eq.mp (congrArg (fun x => OD.ord.le x (Ring.mul targetPot dE)) (group_neg_neg R A (Ring.mul (G.shiftedIntensive s) dE)))
        (Eq.mp (congrArg (OD.ord.le (Ring.neg (Ring.neg (Ring.mul (G.shiftedIntensive s) dE)))) (group_neg_neg R A (Ring.mul targetPot dE)))
          (oid_neg_le_neg_of_le R OD (Ring.neg (Ring.mul targetPot dE)) (Ring.neg (Ring.mul (G.shiftedIntensive s) dE)) hNegLe))
    let hMulEq : Ring.mul (G.shiftedIntensive s) dE = Ring.mul targetPot dE :=
      OD.ord.le_antisymm (Ring.mul (G.shiftedIntensive s) dE) (Ring.mul targetPot dE) hMinusLe hPlusLe
    oid_pos_mul_cancel_left R OD dE (G.shiftedIntensive s) targetPot hdEPos
      (Eq.trans (Ring.mul_comm dE (G.shiftedIntensive s)) (Eq.trans hMulEq (Ring.mul_comm targetPot dE)))

/-- 非空见证：PhaseReferenceAffineGaugeSpec 在异相独立参考偏移（10 与 17）及共同凹熵能量规范平移 4 上存在可满足实例。 -/
theorem phaseReferenceAffineGaugeSpec_nonempty :
    Nonempty (PhaseReferenceAffineGaugeSpec (Int × Int × Int) Int intOrderedIntegralDomain) :=
  ⟨{
    dual := statThermoTripleDual
    shiftedEntropy := fun s => statThermoTripleDual.entropy s + 4 * statThermoTripleDual.energyExt s
    shiftedIntensive := fun s => statThermoTripleDual.intensivePot s + 4
    state1 := (2, (0, 5))
    state2 := (5, (1, 9))
    offset1 := 10
    offset2 := 17
    shiftedEnergy1 := 15
    shiftedEnergy2 := 26
    commonShift := 4
    in_dom1 := by dsimp [statThermoTripleDual]; decide
    in_dom2 := by dsimp [statThermoTripleDual]; decide
    shifted_energy1_def := rfl
    shifted_energy2_def := rfl
    shifted_entropy_def := fun _ _ => rfl
    shifted_euler := fun s hs => by
      have hEu := statThermoTripleDual.euler_identity s hs
      dsimp [intOrderedIntegralDomain, intIntegralDomain] at hEu ⊢
      rw [Int.add_mul, ← Int.add_assoc, hEu]
    shifted_supergrad := fun s s' hs hs' => by
      have hSg := statThermoTripleDual.concave_supergrad s s' hs hs'
      dsimp [intOrderedIntegralDomain, intOrderedValueDomain, intIntegralDomain] at hSg ⊢
      rw [Int.add_mul, ← Int.add_assoc]
      exact Int.add_le_add_right hSg (4 * statThermoTripleDual.energyExt s')
  }⟩

/-- 平衡统计热力学定理：由凹熵能量线性规范平移及内点双侧扰动唯一导出两入域状态的平移共轭强度势并证得强度势差严格不变，而分相独立广延能量参考零点平移差非零时绝对广延能量差必然失真。 -/
theorem phase_reference_affine_shift_intensive_diff_invariant
    (State : Type u) (R : Type v) (OD : OrderedIntegralDomain R)
    (G : PhaseReferenceAffineGaugeSpec State R OD)
    (hOffsetDiff : OD.domain.add G.offset2 (OD.domain.neg G.offset1) ≠ OD.domain.zero) :
    G.shiftedIntensive G.state1 = OD.domain.add (G.dual.intensivePot G.state1) G.commonShift ∧
    G.shiftedIntensive G.state2 = OD.domain.add (G.dual.intensivePot G.state2) G.commonShift ∧
    OD.domain.add (G.shiftedIntensive G.state2) (OD.domain.neg (G.shiftedIntensive G.state1)) =
      OD.domain.add (G.dual.intensivePot G.state2) (OD.domain.neg (G.dual.intensivePot G.state1)) ∧
    OD.domain.add G.shiftedEnergy2 (OD.domain.neg G.shiftedEnergy1) ≠
      OD.domain.add (G.dual.energyExt G.state2) (OD.domain.neg (G.dual.energyExt G.state1)) ∧
    OD.domain.add (OD.domain.add (G.dual.energyExt G.state2) G.offset2)
        (OD.domain.neg (OD.domain.add (G.dual.energyExt G.state1) G.offset1)) ≠
      OD.domain.add (G.dual.energyExt G.state2) (OD.domain.neg (G.dual.energyExt G.state1)) :=
  let D := OD.domain
  let A := integralDomainToGroup R D
  let hPsi1 : G.shiftedIntensive G.state1 = D.add (G.dual.intensivePot G.state1) G.commonShift :=
    derive_shifted_intensive_from_bilateral_diff State R OD G G.state1 G.in_dom1
  let hPsi2 : G.shiftedIntensive G.state2 = D.add (G.dual.intensivePot G.state2) G.commonShift :=
    derive_shifted_intensive_from_bilateral_diff State R OD G G.state2 G.in_dom2
  let hIntDiff :
      D.add (G.shiftedIntensive G.state2) (D.neg (G.shiftedIntensive G.state1)) =
        D.add (G.dual.intensivePot G.state2) (D.neg (G.dual.intensivePot G.state1)) :=
    Eq.trans
      (congrArg (fun t => D.add t (D.neg (G.shiftedIntensive G.state1))) hPsi2)
      (Eq.trans
        (congrArg (fun t => D.add (D.add (G.dual.intensivePot G.state2) G.commonShift) (D.neg t)) hPsi1)
        (Eq.trans
          (congrArg (fun t => D.add (D.add (G.dual.intensivePot G.state2) G.commonShift) t)
            (group_neg_add_distrib R A (G.dual.intensivePot G.state1) G.commonShift))
          (antisymmetric_pair_sum_cancels R A (G.dual.intensivePot G.state2) (D.neg (G.dual.intensivePot G.state1)) G.commonShift)))
  let hExtShiftExpand :
      D.add (D.add (G.dual.energyExt G.state2) G.offset2) (D.neg (D.add (G.dual.energyExt G.state1) G.offset1)) =
        D.add (D.add (G.dual.energyExt G.state2) (D.neg (G.dual.energyExt G.state1)))
              (D.add G.offset2 (D.neg G.offset1)) :=
    Eq.trans
      (congrArg (fun t => D.add (D.add (G.dual.energyExt G.state2) G.offset2) t)
        (group_neg_add_distrib R A (G.dual.energyExt G.state1) G.offset1))
      (Eq.trans
        (group_four_rearrange R A (G.dual.energyExt G.state2) G.offset2 (D.neg (G.dual.energyExt G.state1)) (D.neg G.offset1))
        (Eq.trans
          (congrArg (fun t => D.add t (D.add (G.dual.energyExt G.state2) (D.neg G.offset1)))
            (D.add_comm (D.neg (G.dual.energyExt G.state1)) G.offset2))
          (group_four_rearrange R A G.offset2 (D.neg (G.dual.energyExt G.state1)) (G.dual.energyExt G.state2) (D.neg G.offset1))))
  let hExtNe :
      D.add (D.add (G.dual.energyExt G.state2) G.offset2) (D.neg (D.add (G.dual.energyExt G.state1) G.offset1)) ≠
        D.add (G.dual.energyExt G.state2) (D.neg (G.dual.energyExt G.state1)) :=
    fun hEq =>
      let eDiff := D.add (G.dual.energyExt G.state2) (D.neg (G.dual.energyExt G.state1))
      let oDiff := D.add G.offset2 (D.neg G.offset1)
      let hSumEq : D.add eDiff oDiff = eDiff := Eq.trans (Eq.symm hExtShiftExpand) hEq
      let hOffZero : oDiff = D.zero :=
        Eq.trans (Eq.symm (D.zero_add oDiff))
          (Eq.trans
            (congrArg (fun t => D.add t oDiff) (Eq.symm (group_neg_add_self R A eDiff)))
            (Eq.trans
              (D.add_assoc (D.neg eDiff) eDiff oDiff)
              (Eq.trans
                (congrArg (D.add (D.neg eDiff)) hSumEq)
                (group_neg_add_self R A eDiff))))
      hOffsetDiff hOffZero
  let hShiftedEnergyDiffEq :
      D.add G.shiftedEnergy2 (D.neg G.shiftedEnergy1) =
        D.add (D.add (G.dual.energyExt G.state2) G.offset2) (D.neg (D.add (G.dual.energyExt G.state1) G.offset1)) :=
    Eq.trans
      (congrArg (fun x => D.add x (D.neg G.shiftedEnergy1)) G.shifted_energy2_def)
      (congrArg (fun x => D.add (D.add (G.dual.energyExt G.state2) G.offset2) (D.neg x)) G.shifted_energy1_def)
  let hShiftedEnergyNe :
      D.add G.shiftedEnergy2 (D.neg G.shiftedEnergy1) ≠
        D.add (G.dual.energyExt G.state2) (D.neg (G.dual.energyExt G.state1)) :=
    fun hEq => hExtNe (Eq.trans (Eq.symm hShiftedEnergyDiffEq) hEq)
  ⟨hPsi1, ⟨hPsi2, ⟨hIntDiff, ⟨hShiftedEnergyNe, hExtNe⟩⟩⟩⟩

/-- 平衡统计热力学结构：对称半正定输运张量作用于同一双邻点空间差分算子 gradOp 真实生成的凹熵共轭强度势梯度与原始广延能量梯度失配耦合骨架（消除伪前件并真实耦合凹超梯度与双线性交叉项比较）。 -/
structure ConjugateGradientDissipationMismatchSpec
    (State : Type u) (Vec : Type v) (R : Type w) (OD : OrderedIntegralDomain R) where
  dual : HomogeneousConcaveEntropyDualSpec State R OD
  onsager : SymmetricBilinearFormSpec Vec R OD
  refState : State
  nbrX : State
  nbrY : State
  gradOp : (State → R) → Vec
  compX : Vec → R
  compY : Vec → R
  stiffMismatch : Vec
  ref_in_dom : dual.inDom refState
  nbrX_in_dom : dual.inDom nbrX
  nbrY_in_dom : dual.inDom nbrY
  comp_vadd :
    ∀ (u : Vec) (w : Vec),
      compX (onsager.tensor.vAdd u w) = OD.domain.add (compX u) (compX w) ∧
      compY (onsager.tensor.vAdd u w) = OD.domain.add (compY u) (compY w)
  grad_compX_def : ∀ (f : State → R), compX (gradOp f) = OD.domain.add (f nbrX) (OD.domain.neg (f refState))
  grad_compY_def : ∀ (f : State → R), compY (gradOp f) = OD.domain.add (f nbrY) (OD.domain.neg (f refState))
  grad_split_at_ref :
    gradOp dual.intensivePot = onsager.tensor.vAdd (gradOp dual.energyExt) stiffMismatch
  cross_mismatch_dominates :
    OD.ord.lt
      (onsager.tensor.pair (gradOp dual.energyExt) (gradOp dual.energyExt))
      (OD.domain.neg (onsager.tensor.pair stiffMismatch (gradOp dual.energyExt)))

/-- 非空见证：ConjugateGradientDissipationMismatchSpec 在 refState=(2,0,5)、nbrX=(1,0,10)、nbrY=(5,0,9) 上经同一空间差分算子真实生成共轭强度势梯度 (-3, 2) 与原始能量梯度 (5, 4)，导出共轭耗散二次型 (+13) 对混合配对 (-7) 实例。 -/
theorem conjugateGradientDissipationMismatchSpec_nonempty :
    Nonempty (ConjugateGradientDissipationMismatchSpec (Int × Int × Int) (Int × Int) Int intOrderedIntegralDomain) :=
  ⟨{
    dual := statThermoTripleDual
    onsager := {
      tensor := {
        zeroVec := (0, 0)
        vAdd := fun u w => (u.1 + w.1, u.2 + w.2)
        pair := fun u w => u.1 * w.1 + u.2 * w.2
        pair_symm := fun u w => by
          rw [Int.mul_comm u.1 w.1, Int.mul_comm u.2 w.2]
        pair_zero_left := fun w => by
          dsimp [intOrderedIntegralDomain, intIntegralDomain, integralDomainToGroup]
          rw [Int.zero_mul w.1, Int.zero_mul w.2]
          rfl
        pair_add_left := fun x1 x2 y => by
          dsimp [intOrderedIntegralDomain, intIntegralDomain, integralDomainToGroup]
          rw [Int.add_mul x1.1 x2.1 y.1, Int.add_mul x1.2 x2.2 y.2]
          omega
      }
      psd := fun u => by
        dsimp [intOrderedIntegralDomain, intOrderedValueDomain]
        have h1 : (0 : Int) ≤ u.1 * u.1 := int_nonneg_sq u.1
        have h2 : (0 : Int) ≤ u.2 * u.2 := int_nonneg_sq u.2
        omega
    }
    refState := (2, (0, 5))
    nbrX := (1, (0, 10))
    nbrY := (5, (0, 9))
    gradOp := fun f => (f (1, (0, 10)) + -(f (2, (0, 5))), f (5, (0, 9)) + -(f (2, (0, 5))))
    compX := fun v => v.1
    compY := fun v => v.2
    stiffMismatch := (-8, -2)
    ref_in_dom := by dsimp [statThermoTripleDual]; decide
    nbrX_in_dom := by dsimp [statThermoTripleDual]; decide
    nbrY_in_dom := by dsimp [statThermoTripleDual]; decide
    comp_vadd := fun _ _ => ⟨rfl, rfl⟩
    grad_compX_def := fun _ => rfl
    grad_compY_def := fun _ => rfl
    grad_split_at_ref := by decide
    cross_mismatch_dominates := by decide
  }⟩

/-- 平衡统计热力学定理：参考态与双邻点在凹熵超梯度约束下由同一空间差分算子生成共轭强度势梯度与原始能量梯度；对称半正定输运张量作用于共轭梯度二次型恒非负，而当刚度失配负交叉配对幅值超越原始梯度自配对时，双线性加性分解纯代数导出混合配对严格小于零并破坏非负耗散。 -/
theorem conjugate_intensive_gradient_psd_vs_raw_mismatch
    (State : Type u) (Vec : Type v) (R : Type w) (OD : OrderedIntegralDomain R)
    (Q : ConjugateGradientDissipationMismatchSpec State Vec R OD) :
    OD.ord.le (Q.dual.entropy Q.nbrX)
      (OD.domain.add (OD.domain.mul (Q.dual.volPot Q.refState) (Q.dual.volExt Q.nbrX))
        (OD.domain.mul (Q.dual.intensivePot Q.refState) (Q.dual.energyExt Q.nbrX))) ∧
    OD.ord.le (Q.dual.entropy Q.nbrY)
      (OD.domain.add (OD.domain.mul (Q.dual.volPot Q.refState) (Q.dual.volExt Q.nbrY))
        (OD.domain.mul (Q.dual.intensivePot Q.refState) (Q.dual.energyExt Q.nbrY))) ∧
    OD.ord.le OD.ord.zero (Q.onsager.tensor.pair (Q.gradOp Q.dual.intensivePot) (Q.gradOp Q.dual.intensivePot)) ∧
    Q.onsager.tensor.pair (Q.gradOp Q.dual.intensivePot) (Q.gradOp Q.dual.energyExt) =
      OD.domain.add
        (Q.onsager.tensor.pair (Q.gradOp Q.dual.energyExt) (Q.gradOp Q.dual.energyExt))
        (Q.onsager.tensor.pair Q.stiffMismatch (Q.gradOp Q.dual.energyExt)) ∧
    OD.ord.lt (Q.onsager.tensor.pair (Q.gradOp Q.dual.intensivePot) (Q.gradOp Q.dual.energyExt)) OD.ord.zero ∧
    ¬ OD.ord.le OD.ord.zero (Q.onsager.tensor.pair (Q.gradOp Q.dual.intensivePot) (Q.gradOp Q.dual.energyExt)) ∧
    Q.compX (Q.gradOp Q.dual.intensivePot) =
      OD.domain.add (Q.compX (Q.gradOp Q.dual.energyExt)) (Q.compX Q.stiffMismatch) ∧
    Q.compY (Q.gradOp Q.dual.intensivePot) =
      OD.domain.add (Q.compY (Q.gradOp Q.dual.energyExt)) (Q.compY Q.stiffMismatch) ∧
    Q.compX (Q.gradOp Q.dual.intensivePot) =
      OD.domain.add (Q.dual.intensivePot Q.nbrX) (OD.domain.neg (Q.dual.intensivePot Q.refState)) ∧
    Q.compY (Q.gradOp Q.dual.intensivePot) =
      OD.domain.add (Q.dual.intensivePot Q.nbrY) (OD.domain.neg (Q.dual.intensivePot Q.refState)) ∧
    Q.compX (Q.gradOp Q.dual.energyExt) =
      OD.domain.add (Q.dual.energyExt Q.nbrX) (OD.domain.neg (Q.dual.energyExt Q.refState)) ∧
    Q.compY (Q.gradOp Q.dual.energyExt) =
      OD.domain.add (Q.dual.energyExt Q.nbrY) (OD.domain.neg (Q.dual.energyExt Q.refState)) :=
  let D := OD.domain
  let A := integralDomainToGroup R D
  let gp := Q.gradOp Q.dual.intensivePot
  let gr := Q.gradOp Q.dual.energyExt
  let hSgX := Q.dual.concave_supergrad Q.refState Q.nbrX Q.ref_in_dom Q.nbrX_in_dom
  let hSgY := Q.dual.concave_supergrad Q.refState Q.nbrY Q.ref_in_dom Q.nbrY_in_dom
  let hPsd : OD.ord.le OD.ord.zero (Q.onsager.tensor.pair gp gp) :=
    Q.onsager.psd gp
  let hDecomp :
      Q.onsager.tensor.pair gp gr =
        D.add (Q.onsager.tensor.pair gr gr) (Q.onsager.tensor.pair Q.stiffMismatch gr) :=
    Eq.trans
      (congrArg (fun g => Q.onsager.tensor.pair g gr) Q.grad_split_at_ref)
      (Q.onsager.tensor.pair_add_left gr Q.stiffMismatch gr)
  let crossTerm := Q.onsager.tensor.pair Q.stiffMismatch gr
  let hSumLtZero : OD.ord.lt (D.add (Q.onsager.tensor.pair gr gr) crossTerm) OD.ord.zero :=
    let hStep := OD.add_lt_add_right (Q.onsager.tensor.pair gr gr) (D.neg crossTerm) crossTerm Q.cross_mismatch_dominates
    let hRhsZero : D.add (D.neg crossTerm) crossTerm = OD.ord.zero :=
      Eq.trans (group_neg_add_self R A crossTerm) (Eq.symm OD.zero_eq)
    Eq.mp (congrArg (OD.ord.lt (D.add (Q.onsager.tensor.pair gr gr) crossTerm)) hRhsZero) hStep
  let hNegLt : OD.ord.lt (Q.onsager.tensor.pair gp gr) OD.ord.zero :=
    Eq.mp (congrArg (fun t => OD.ord.lt t OD.ord.zero) (Eq.symm hDecomp)) hSumLtZero
  let hCompSplit := Q.comp_vadd gr Q.stiffMismatch
  let hCompXSplit : Q.compX gp = D.add (Q.compX gr) (Q.compX Q.stiffMismatch) :=
    Eq.trans (congrArg Q.compX Q.grad_split_at_ref) hCompSplit.1
  let hCompYSplit : Q.compY gp = D.add (Q.compY gr) (Q.compY Q.stiffMismatch) :=
    Eq.trans (congrArg Q.compY Q.grad_split_at_ref) hCompSplit.2
  ⟨hSgX,
   ⟨hSgY,
    ⟨hPsd,
     ⟨hDecomp,
      ⟨hNegLt,
       ⟨OD.ord.lt_not_le _ _ hNegLt,
        ⟨hCompXSplit,
         ⟨hCompYSplit,
          ⟨Q.grad_compX_def Q.dual.intensivePot,
           ⟨Q.grad_compY_def Q.dual.intensivePot,
            ⟨Q.grad_compX_def Q.dual.energyExt,
             Q.grad_compY_def Q.dual.energyExt⟩⟩⟩⟩⟩⟩⟩⟩⟩⟩⟩

-- =====================================================================
-- 第 2 环时空、混沌与连续 DAE/PDE 双支线交汇扩充
-- =====================================================================

/-- 时空几何可选建模假设：直积叶状伽利略绝对同时时空度规假设（与动态弯曲时空度规在无约化推导链上互斥）。 -/
structure GalileanFoliatedSpacetimeHyp
    (Evt : Type u) (Time : Type v) (Vec : Type w) (V : Type r)
    (A : AdditiveCancelGroup V) (O : OrderedValueDomain V) where
  timeProj : Evt → Time
  leafDiff : Evt → Evt → Vec
  spatialMetric : RiemannianPositiveMetricSpec Vec V A O
  curvOp : (Vec → Vec → V) → V
  evt1 : Evt
  evt2 : Evt
  same_leaf : timeProj evt1 = timeProj evt2
  self_zero_disp : ∀ (e : Evt), leafDiff e e = spatialMetric.tensor.zeroVec
  simultaneous_sep_nonzero :
    ∀ (a : Evt) (b : Evt), timeProj a = timeProj b → a ≠ b → leafDiff a b ≠ spatialMetric.tensor.zeroVec
  foliated_zero_curv : curvOp spatialMetric.tensor.pair = A.zero

/-- 非空见证：GalileanFoliatedSpacetimeHyp 在非恒定叶层时间投影与正定一维空间度规上存在可满足实例。 -/
theorem galileanFoliatedSpacetimeHyp_nonempty :
    Nonempty (GalileanFoliatedSpacetimeHyp Int Int Int Int intAdditiveCancelGroup intOrderedValueDomain) :=
  ⟨{
    timeProj := fun e => e / 10
    leafDiff := fun a b => b + -a
    spatialMetric := {
      tensor := {
        zeroVec := 0
        vAdd := fun x y => x + y
        pair := fun x y => x * y
        pair_symm := Int.mul_comm
        pair_zero_left := int_mul_zero_left_aux
        pair_add_left := fun u w z => Int.add_mul u w z
      }
      zero_align := rfl
      pos_definite := fun v hNe => by
        dsimp [intOrderedValueDomain]
        have hSq : (0 : Int) ≤ v * v := int_nonneg_sq v
        have hProdNe : v * v ≠ 0 := fun hZ =>
          match int_no_zero_divisors_aux v v hZ with
          | Or.inl h0 => hNe h0
          | Or.inr h0 => hNe h0
        omega
    }
    curvOp := fun p => p 1 1 + -1
    evt1 := 1
    evt2 := 2
    same_leaf := by decide
    self_zero_disp := fun e => by dsimp; omega
    simultaneous_sep_nonzero := fun a b _ hNe hEq => hNe (by dsimp at hEq; omega)
    foliated_zero_curv := by decide
  }⟩

/-- 时空几何条件定理：在直积叶状伽利略时空度规假设下，时空曲率恒为零、同事件自身空间间隔归零，而同一同时叶层上相异两事件空间配对严格为正且非零。 -/
theorem galilean_foliated_spacetime_zero_curvature_and_self_null
    (Evt : Type u) (Time : Type v) (Vec : Type w) (V : Type r)
    (A : AdditiveCancelGroup V) (O : OrderedValueDomain V)
    (H : GalileanFoliatedSpacetimeHyp Evt Time Vec V A O)
    (hDistinct : H.evt1 ≠ H.evt2) :
    H.curvOp H.spatialMetric.tensor.pair = A.zero ∧
    H.spatialMetric.tensor.pair (H.leafDiff H.evt1 H.evt1) (H.leafDiff H.evt1 H.evt1) = O.zero ∧
    O.lt O.zero (H.spatialMetric.tensor.pair (H.leafDiff H.evt1 H.evt2) (H.leafDiff H.evt1 H.evt2)) ∧
    H.spatialMetric.tensor.pair (H.leafDiff H.evt1 H.evt2) (H.leafDiff H.evt1 H.evt2) ≠ A.zero :=
  let hRiem := riemannian_metric_excludes_nonzero_null_vectors Vec V A O H.spatialMetric
  let hSelfZero : H.spatialMetric.tensor.pair (H.leafDiff H.evt1 H.evt1) (H.leafDiff H.evt1 H.evt1) = O.zero :=
    Eq.trans
      (congrArg (fun v => H.spatialMetric.tensor.pair v (H.leafDiff H.evt1 H.evt1)) (H.self_zero_disp H.evt1))
      (Eq.trans
        (congrArg (fun v => H.spatialMetric.tensor.pair H.spatialMetric.tensor.zeroVec v) (H.self_zero_disp H.evt1))
        hRiem.1)
  let hSepNeZero : H.leafDiff H.evt1 H.evt2 ≠ H.spatialMetric.tensor.zeroVec :=
    H.simultaneous_sep_nonzero H.evt1 H.evt2 H.same_leaf hDistinct
  ⟨H.foliated_zero_curv,
   ⟨hSelfZero,
    ⟨H.spatialMetric.pos_definite (H.leafDiff H.evt1 H.evt2) hSepNeZero,
     hRiem.2.1 (H.leafDiff H.evt1 H.evt2) hSepNeZero⟩⟩⟩

/-- 连续演化可选建模假设：零测度点态极限本构直接代入假设（与静态平衡统计系综正样本测度下界在同测度同区域上互斥触发爆炸）。 -/
structure ZeroMeasurePointwiseConstitutiveHyp
    (Pt : Type u) (State : Type v) (V : Type w) (O : OrderedValueDomain V) where
  measureSpace : AdditiveMeasureSpaceSpec Pt V O
  pointRegion : AbstractRegion Pt
  pointState : State
  pointConstitutive : State → Prop
  point_constitutive_holds : pointConstitutive pointState
  constitutive_forces_zero_meas : pointConstitutive pointState → measureSpace.meas pointRegion = O.zero

/-- 非空见证：ZeroMeasurePointwiseConstitutiveHyp 在正支撑非零测度空间上的零测度单点区域存在可满足实例。 -/
theorem zeroMeasurePointwiseConstitutiveHyp_nonempty :
    Nonempty (ZeroMeasurePointwiseConstitutiveHyp Int Int Int intOrderedValueDomain) :=
  ⟨{
    measureSpace := {
      meas := intThreePointMass 0 3 5
      empty_zero := intThreePointMass_empty 0 3 5
      nonneg := intThreePointMass_nonneg 0 3 5 (by decide) (by decide) (by decide)
      disjoint_add := intThreePointMass_disjoint_add 0 3 5
    }
    pointRegion := fun x => x = 0
    pointState := 1
    pointConstitutive := fun s => (0 : Int) < s
    point_constitutive_holds := by decide
    constitutive_forces_zero_meas := fun _ => by simp [intThreePointMass]
  }⟩

/-- 连续演化互斥爆炸定理：静态平衡统计系综最小正样本测度下界与零测度点态极限本构直接代入在同一测度空间与同一区域上共现时纯代数导出矛盾。 -/
theorem static_ensemble_and_zero_measure_pointwise_contradict
    (Pt : Type u) (State : Type v) (V : Type w) (O : OrderedValueDomain V)
    (Hens : StaticEquilibriumEnsembleMeasureHyp Pt State V O)
    (Hpt : ZeroMeasurePointwiseConstitutiveHyp Pt State V O)
    (hMeasEq : Hens.measureSpace = Hpt.measureSpace)
    (hRegEq : Hens.sampleRegion = Hpt.pointRegion) :
    False :=
  let hPos : O.lt O.zero (Hens.measureSpace.meas Hens.sampleRegion) :=
    O.lt_of_lt_of_le O.zero Hens.vMin (Hens.measureSpace.meas Hens.sampleRegion) Hens.vmin_pos Hens.sample_ge_vmin
  let hPtZero : Hpt.measureSpace.meas Hpt.pointRegion = O.zero :=
    Hpt.constitutive_forces_zero_meas Hpt.point_constitutive_holds
  let hEnsZero : Hens.measureSpace.meas Hens.sampleRegion = O.zero :=
    Eq.trans
      (congrArg (fun m => m.meas Hens.sampleRegion) hMeasEq)
      (Eq.trans (congrArg Hpt.measureSpace.meas hRegEq) hPtZero)
  O.lt_not_le O.zero O.zero
    (Eq.mp (congrArg (O.lt O.zero) hEnsZero) hPos)
    (O.le_refl O.zero)

/-- 连续演化双支线交汇可选建模假设：宏观正测度闭合连续框架相对完备价值取舍假设（汇合支线 A 正体积控制区与支线 B 平衡统计正样本测度，显式保留非负残余模型形式偏差）。 -/
structure MacroRelativeCompleteClosureHyp
    (Pt : Type u) (State : Type v) (V : Type w) (O : OrderedValueDomain V) where
  branchARegion : PositiveVolumeRegion Pt V O
  branchBEnsemble : StaticEquilibriumEnsembleMeasureHyp Pt State V O
  modelFormBias : State → V
  tolBudget : V
  shared_region : branchBEnsemble.sampleRegion = branchARegion.inRegion
  bias_nonneg : ∀ (s : State), branchBEnsemble.timeFree s → O.le O.zero (modelFormBias s)
  bias_within_budget : ∀ (s : State), branchBEnsemble.timeFree s → O.le (modelFormBias s) tolBudget

/-- 非空见证：MacroRelativeCompleteClosureHyp 在双支线共享非恒定三点测度正体积区域与状态依赖残余模型偏差（≤ 3）上存在可满足实例。 -/
theorem macroRelativeCompleteClosureHyp_nonempty :
    Nonempty (MacroRelativeCompleteClosureHyp Int Int Int intOrderedValueDomain) :=
  ⟨{
    branchARegion := {
      inRegion := fun x => (0 : Int) < x
      samplePt := 1
      sample_in := by decide
      volOf := intThreePointMass 0 3 5
      vmin := 2
      vmin_pos := by decide
      vol_ge_vmin := by dsimp [intOrderedValueDomain]; simp [intThreePointMass]
    }
    branchBEnsemble := {
      measureSpace := {
        meas := intThreePointMass 0 3 5
        empty_zero := intThreePointMass_empty 0 3 5
        nonneg := intThreePointMass_nonneg 0 3 5 (by decide) (by decide) (by decide)
        disjoint_add := intThreePointMass_disjoint_add 0 3 5
      }
      sampleRegion := fun x => (0 : Int) < x
      sampleMeas := intThreePointMass 0 3 5
      vMin := 2
      timeFree := fun s => (0 : Int) < s
      eqState := 3
      sample_meas_law := fun _ => rfl
      vmin_pos := by decide
      sample_ge_vmin := by dsimp [intOrderedValueDomain]; simp [intThreePointMass]
      eq_is_time_free := by decide
    }
    modelFormBias := fun s => if s ≤ 2 then 1 else if s ≤ 4 then 2 else 3
    tolBudget := 3
    shared_region := rfl
    bias_nonneg := fun s _ => by
      dsimp [intOrderedValueDomain]
      by_cases h1 : s ≤ 2
      · simp [h1]
      · by_cases h2 : s ≤ 4 <;> simp [h1, h2]
    bias_within_budget := fun s _ => by
      dsimp [intOrderedValueDomain]
      by_cases h1 : s ≤ 2
      · simp [h1]
      · by_cases h2 : s ≤ 4 <;> simp [h1, h2]
  }⟩

/-- 连续演化条件定理：宏观正测度闭合连续框架下平衡态残余模型偏差非负且受工程预算控制、预算非负，且共享样本控制区域体积严格非零。 -/
theorem macro_relative_complete_closure_budget_nonneg
    (Pt : Type u) (State : Type v) (V : Type w) (O : OrderedValueDomain V)
    (H : MacroRelativeCompleteClosureHyp Pt State V O) :
    O.le O.zero (H.modelFormBias H.branchBEnsemble.eqState) ∧
    O.le (H.modelFormBias H.branchBEnsemble.eqState) H.tolBudget ∧
    O.le O.zero H.tolBudget ∧
    H.branchARegion.volOf H.branchBEnsemble.sampleRegion ≠ O.zero :=
  let hBias0 : O.le O.zero (H.modelFormBias H.branchBEnsemble.eqState) :=
    H.bias_nonneg H.branchBEnsemble.eqState H.branchBEnsemble.eq_is_time_free
  let hBiasBud : O.le (H.modelFormBias H.branchBEnsemble.eqState) H.tolBudget :=
    H.bias_within_budget H.branchBEnsemble.eqState H.branchBEnsemble.eq_is_time_free
  let hVolNe : H.branchARegion.volOf H.branchBEnsemble.sampleRegion ≠ O.zero :=
    Eq.mp (congrArg (fun reg => H.branchARegion.volOf reg ≠ O.zero) (Eq.symm H.shared_region))
      (positiveVolumeRegion_vol_ne_zero Pt V O H.branchARegion)
  ⟨hBias0, ⟨hBiasBud, ⟨O.le_trans O.zero _ H.tolBudget hBias0 hBiasBud, hVolNe⟩⟩⟩

/-- 连续演化可选建模假设：有限预测视界内利普希茨受控闭合算子假设（不预设超视界全域收缩）。 -/
structure FiniteHorizonLipschitzClosureHyp
    (State : Type u) (V : Type v) (O : OrderedValueDomain V) where
  dist : State → State → V
  evolve : V → State → State
  gain : V → V
  horizon : V
  dist_metric : IsMetric State V O dist
  horizon_nonneg : O.le O.zero horizon
  gain_zero : gain O.zero = O.zero
  gain_mono : ∀ (a : V) (b : V), O.le a b → O.le (gain a) (gain b)
  lipschitz_on_horizon :
    ∀ (t : V) (u1 : State) (u2 : State),
      O.le O.zero t → O.le t horizon → O.le (dist (evolve t u1) (evolve t u2)) (gain (dist u1 u2))

/-- 非空见证：FiniteHorizonLipschitzClosureHyp 在平移演化与加倍增益的有限视界 [0, 5] 上存在可满足实例。 -/
theorem finiteHorizonLipschitzClosureHyp_nonempty :
    Nonempty (FiniteHorizonLipschitzClosureHyp Int Int intOrderedValueDomain) :=
  ⟨{
    dist := fun a b => if a = b then 0 else 1
    evolve := fun t u => u + t
    gain := fun v => v + v
    horizon := 5
    dist_metric := int_dist_metric_witness
    horizon_nonneg := by decide
    gain_zero := rfl
    gain_mono := fun _ _ h => by dsimp [intOrderedValueDomain] at h ⊢; omega
    lipschitz_on_horizon := fun t u1 u2 _ _ => by
      dsimp [intOrderedValueDomain]
      by_cases h : u1 = u2
      · subst h; simp
      · have hne : u1 + t ≠ u2 + t := fun heq => h (by omega)
        simp [h, hne]
  }⟩

/-- 连续演化条件定理：有限视界利普希茨受控假设下，视界端点状态偏差受初始误差界单调增益控制，且初始误差界归零时端点状态唯一重合。 -/
theorem finite_horizon_lipschitz_bounds_endpoint
    (State : Type u) (V : Type v) (O : OrderedValueDomain V)
    (H : FiniteHorizonLipschitzClosureHyp State V O)
    (u1 : State) (u2 : State) (initBound : V)
    (hInit : O.le (H.dist u1 u2) initBound) :
    O.le (H.dist (H.evolve H.horizon u1) (H.evolve H.horizon u2)) (H.gain initBound) ∧
    (initBound = O.zero → H.evolve H.horizon u1 = H.evolve H.horizon u2) :=
  let hLipEnd : O.le (H.dist (H.evolve H.horizon u1) (H.evolve H.horizon u2)) (H.gain (H.dist u1 u2)) :=
    H.lipschitz_on_horizon H.horizon u1 u2 H.horizon_nonneg (O.le_refl H.horizon)
  let hBound : O.le (H.dist (H.evolve H.horizon u1) (H.evolve H.horizon u2)) (H.gain initBound) :=
    O.le_trans _ (H.gain (H.dist u1 u2)) (H.gain initBound) hLipEnd (H.gain_mono (H.dist u1 u2) initBound hInit)
  let hZeroEq : initBound = O.zero → H.evolve H.horizon u1 = H.evolve H.horizon u2 :=
    fun h0 =>
      let hLe0 : O.le (H.dist (H.evolve H.horizon u1) (H.evolve H.horizon u2)) O.zero :=
        Eq.mp
          (congrArg (O.le (H.dist (H.evolve H.horizon u1) (H.evolve H.horizon u2)))
            (Eq.trans (congrArg H.gain h0) H.gain_zero))
          hBound
      let hDist0 : H.dist (H.evolve H.horizon u1) (H.evolve H.horizon u2) = O.zero :=
        O.le_antisymm _ O.zero hLe0 (H.dist_metric.1 (H.evolve H.horizon u1) (H.evolve H.horizon u2))
      (H.dist_metric.2.1 (H.evolve H.horizon u1) (H.evolve H.horizon u2)).mp hDist0
  ⟨hBound, hZeroEq⟩

/-- 连续演化结构：奇异摄动小参数与离散步长在有向渐近序与尾部稳定条件下的双极限不对易交换余项骨架。 -/
structure DoubleLimitNonCommutingSpec
    (Param : Type u) (Step : Type v) (G : Type w) (A : AdditiveCancelGroup G) where
  pLe : Param → Param → Prop
  sLe : Step → Step → Prop
  schemeVal : Param → Step → G
  epsLimitOf : Step → G
  stepLimitOf : Param → G
  iterLimitEpsThenH : G
  iterLimitHThenEps : G
  commDefect : G
  epsTail : Step → Param
  iterEpsThenHTail : Step
  stepTail : Param → Step
  iterHThenEpsTail : Param
  p_directed : ∀ (a : Param) (b : Param), ∃ (c : Param), pLe a c ∧ pLe b c
  s_directed : ∀ (a : Step) (b : Step), ∃ (c : Step), sLe a c ∧ sLe b c
  eps_inner_stabilizes : ∀ (h : Step) (e : Param), pLe (epsTail h) e → schemeVal e h = epsLimitOf h
  eps_outer_stabilizes : ∀ (h : Step), sLe iterEpsThenHTail h → epsLimitOf h = iterLimitEpsThenH
  step_inner_stabilizes : ∀ (e : Param) (h : Step), sLe (stepTail e) h → schemeVal e h = stepLimitOf e
  step_outer_stabilizes : ∀ (e : Param), pLe iterHThenEpsTail e → stepLimitOf e = iterLimitHThenEps
  comm_shift : iterLimitEpsThenH = A.add iterLimitHThenEps commDefect
  defect_nonzero : commDefect ≠ A.zero

/-- 非空见证：DoubleLimitNonCommutingSpec 在自然数有向渐近序的阶跃矩阵（n ≥ m 取 1、m ≥ n + 1 取 4，真累次极限差 -3）上存在可满足实例。 -/
theorem doubleLimitNonCommutingSpec_nonempty :
    Nonempty (DoubleLimitNonCommutingSpec Nat Nat Int intAdditiveCancelGroup) :=
  ⟨{
    pLe := fun a b => a ≤ b
    sLe := fun a b => a ≤ b
    schemeVal := fun n m => if m ≤ n then 1 else 4
    epsLimitOf := fun _ => 1
    stepLimitOf := fun _ => 4
    iterLimitEpsThenH := 1
    iterLimitHThenEps := 4
    commDefect := -3
    epsTail := fun m => m
    iterEpsThenHTail := 0
    stepTail := fun n => n + 1
    iterHThenEpsTail := 0
    p_directed := fun a b => ⟨max a b, Nat.le_max_left a b, Nat.le_max_right a b⟩
    s_directed := fun a b => ⟨max a b, Nat.le_max_left a b, Nat.le_max_right a b⟩
    eps_inner_stabilizes := fun h e he => by simp [he]
    eps_outer_stabilizes := fun _ _ => rfl
    step_inner_stabilizes := fun e h hh => by
      have hNot : ¬ (h ≤ e) := by omega
      simp [hNot]
    step_outer_stabilizes := fun _ _ => rfl
    comm_shift := by decide
    defect_nonzero := by decide
  }⟩

/-- 连续演化定理：在有向渐近序与双次累次尾部稳定条件下，当两累次极限存在非零交换余项时，二极限之差精确等于交换余项、互不相等，且严格证否存在任何统一双极限（不存在使联合尾部恒等于单一极限值的阈值对 (e0, h0)）。 -/
theorem singular_perturbation_double_limit_noncommuting
    (Param : Type u) (Step : Type v) (G : Type w) (A : AdditiveCancelGroup G)
    (S : DoubleLimitNonCommutingSpec Param Step G A) :
    A.add S.iterLimitEpsThenH (A.neg S.iterLimitHThenEps) = S.commDefect ∧
    S.iterLimitEpsThenH ≠ S.iterLimitHThenEps ∧
    ¬ (∃ (uniLim : G) (e0 : Param) (h0 : Step),
        ∀ (e : Param) (h : Step), S.pLe e0 e → S.sLe h0 h → S.schemeVal e h = uniLim) :=
  let hDiff : A.add S.iterLimitEpsThenH (A.neg S.iterLimitHThenEps) = S.commDefect :=
    Eq.trans (congrArg (fun t => A.add t (A.neg S.iterLimitHThenEps)) S.comm_shift)
      (Eq.trans
        (congrArg (fun t => A.add t (A.neg S.iterLimitHThenEps)) (A.add_comm S.iterLimitHThenEps S.commDefect))
        (Eq.trans
          (A.add_assoc S.commDefect S.iterLimitHThenEps (A.neg S.iterLimitHThenEps))
          (Eq.trans
            (congrArg (A.add S.commDefect) (A.add_neg S.iterLimitHThenEps))
            (A.add_zero S.commDefect))))
  let hNe : S.iterLimitEpsThenH ≠ S.iterLimitHThenEps :=
    fun hEq =>
      S.defect_nonzero
        (Eq.trans (Eq.symm hDiff)
          (Eq.trans (congrArg (fun t => A.add t (A.neg S.iterLimitHThenEps)) hEq)
            (A.add_neg S.iterLimitHThenEps)))
  let hNoUni :
      ¬ (∃ (uniLim : G) (e0 : Param) (h0 : Step),
          ∀ (e : Param) (h : Step), S.pLe e0 e → S.sLe h0 h → S.schemeVal e h = uniLim) :=
    fun ⟨uniLim, e0, h0, hUni⟩ =>
      match S.s_directed h0 S.iterEpsThenHTail with
      | ⟨h1, hh01, hTail1⟩ =>
        match S.p_directed e0 (S.epsTail h1) with
        | ⟨e1, he01, heTail1⟩ =>
          let hEq1 : uniLim = S.iterLimitEpsThenH :=
            Eq.trans
              (Eq.symm (hUni e1 h1 he01 hh01))
              (Eq.trans (S.eps_inner_stabilizes h1 e1 heTail1) (S.eps_outer_stabilizes h1 hTail1))
          match S.p_directed e0 S.iterHThenEpsTail with
          | ⟨e2, he02, heTail2⟩ =>
            match S.s_directed h0 (S.stepTail e2) with
            | ⟨h2, hh02, hhTail2⟩ =>
              let hEq2 : uniLim = S.iterLimitHThenEps :=
                Eq.trans
                  (Eq.symm (hUni e2 h2 he02 hh02))
                  (Eq.trans (S.step_inner_stabilizes e2 h2 hhTail2) (S.step_outer_stabilizes e2 heTail2))
              hNe (Eq.trans (Eq.symm hEq1) hEq2)
  ⟨hDiff, ⟨hNe, hNoUni⟩⟩

/-- 连续演化结构：非线性演化方程有限阶截断线性化高阶耦合余项非闭合骨架（按截断阶数 k 显式索引，耦合 ContinuousDaePdeSystemSpec）。 -/
structure FiniteOrderTruncationNonclosureSpec
    (State : Type u) (G : Type v) (A : AdditiveCancelGroup G) where
  fullSys : ContinuousDaePdeSystemSpec State G G A A
  truncOp : Nat → State → G
  higherCoupling : Nat → State → G
  truncOrder : Nat
  truncRoot : State
  order_positive : 0 < truncOrder
  exact_hierarchy : ∀ (k : Nat) (u : State), 0 < k → fullSys.evolRes u = A.add (truncOp k u) (higherCoupling k u)
  trunc_root_zero : truncOp truncOrder truncRoot = A.zero
  higher_coupling_nonzero : higherCoupling truncOrder truncRoot ≠ A.zero

/-- 非空见证：FiniteOrderTruncationNonclosureSpec 在按阶数索引的一阶线性截断与二次高阶耦合 u^2 上存在可满足实例。 -/
theorem finiteOrderTruncationNonclosureSpec_nonempty :
    Nonempty (FiniteOrderTruncationNonclosureSpec Int Int intAdditiveCancelGroup) :=
  ⟨{
    fullSys := {
      evolRes := fun u => (u + -2) + u * u
      algConstraint := fun _ => 0
      isSolution := fun u => (u + -2) + u * u = 0 ∧ (0 : Int) = 0
      sol_iff_zero_res := fun _ => ⟨fun h => h, fun h => h⟩
    }
    truncOp := fun k u => Int.ofNat k * (u + -2)
    higherCoupling := fun k u => (1 + -(Int.ofNat k)) * (u + -2) + u * u
    truncOrder := 1
    truncRoot := 2
    order_positive := by decide
    exact_hierarchy := fun k u _ => by
      dsimp only [intAdditiveCancelGroup]
      have hDist :
          Int.ofNat k * (u + -2) + (1 + -(Int.ofNat k)) * (u + -2) =
            (Int.ofNat k + (1 + -(Int.ofNat k))) * (u + -2) :=
        Eq.symm (Int.add_mul (Int.ofNat k) (1 + -(Int.ofNat k)) (u + -2))
      have hCoef : Int.ofNat k + (1 + -(Int.ofNat k)) = 1 := by omega
      have hComb : Int.ofNat k * (u + -2) + (1 + -(Int.ofNat k)) * (u + -2) = u + -2 := by
        rw [hDist, hCoef, Int.one_mul]
      rw [← Int.add_assoc, hComb]
    trunc_root_zero := by decide
    higher_coupling_nonzero := by decide
  }⟩

/-- 连续演化定理：非线性系统经正整数阶有限截断线性化后，由正阶精确层级分解导出截断根残差等于该阶非零高阶耦合余项并违背母系统方程，且母系统真解必满足该阶截断算子与高阶耦合精确抵消。 -/
theorem finite_order_truncation_nonclosure_violates_full_system
    (State : Type u) (G : Type v) (A : AdditiveCancelGroup G)
    (S : FiniteOrderTruncationNonclosureSpec State G A) :
    S.fullSys.evolRes S.truncRoot = S.higherCoupling S.truncOrder S.truncRoot ∧
    S.fullSys.evolRes S.truncRoot ≠ A.zero ∧
    ¬ S.fullSys.isSolution S.truncRoot ∧
    (∀ (u : State), S.fullSys.isSolution u → S.truncOp S.truncOrder u = A.neg (S.higherCoupling S.truncOrder u)) :=
  let hResAtRoot : S.fullSys.evolRes S.truncRoot = S.higherCoupling S.truncOrder S.truncRoot :=
    Eq.trans (S.exact_hierarchy S.truncOrder S.truncRoot S.order_positive)
      (Eq.trans
        (congrArg (fun t => A.add t (S.higherCoupling S.truncOrder S.truncRoot)) S.trunc_root_zero)
        (A.zero_add (S.higherCoupling S.truncOrder S.truncRoot)))
  let hResNe : S.fullSys.evolRes S.truncRoot ≠ A.zero :=
    fun h0 => S.higher_coupling_nonzero (Eq.trans (Eq.symm hResAtRoot) h0)
  let hNotSol : ¬ S.fullSys.isSolution S.truncRoot :=
    fun hSol => hResNe ((S.fullSys.sol_iff_zero_res S.truncRoot).mp hSol).1
  let hTrueBal : ∀ (u : State), S.fullSys.isSolution u → S.truncOp S.truncOrder u = A.neg (S.higherCoupling S.truncOrder u) :=
    fun u hSol =>
      let hSum0 : A.add (S.higherCoupling S.truncOrder u) (S.truncOp S.truncOrder u) = A.zero :=
        Eq.trans (A.add_comm (S.higherCoupling S.truncOrder u) (S.truncOp S.truncOrder u))
          (Eq.trans (Eq.symm (S.exact_hierarchy S.truncOrder u S.order_positive))
            ((S.fullSys.sol_iff_zero_res u).mp hSol).1)
      group_neg_unique G A (S.higherCoupling S.truncOrder u) (S.truncOp S.truncOrder u) hSum0
  ⟨hResAtRoot, ⟨hResNe, ⟨hNotSol, hTrueBal⟩⟩⟩

/-- 混沌与多尺度结构：有限孔径商映射与有限观测窗重排同分布不可确认骨架（耦合 ContinuousDaePdeSystemSpec）。 -/
structure FiniteWindowApertureSpec
    (Traj : Type u) (Obs : Type v) (GE : Type w) (GC : Type r)
    (AE : AdditiveCancelGroup GE) (AC : AdditiveCancelGroup GC) where
  sys : ContinuousDaePdeSystemSpec Traj GE GC AE AC
  apertureObs : Traj → Obs
  rearrange : Traj → Traj
  trajTrue : Traj
  true_zero_res : sys.evolRes trajTrue = AE.zero ∧ sys.algConstraint trajTrue = AC.zero
  rearrange_preserves_res :
    ∀ (u : Traj),
      sys.evolRes u = AE.zero → sys.algConstraint u = AC.zero →
      sys.evolRes (rearrange u) = AE.zero ∧ sys.algConstraint (rearrange u) = AC.zero
  rearrange_distinct : rearrange trajTrue ≠ trajTrue
  rearrange_same_aperture : apertureObs (rearrange trajTrue) = apertureObs trajTrue

/-- 非空见证：FiniteWindowApertureSpec 在同和同积双解轨迹 (2, 3) 与重排轨迹 (3, 2) 上存在可满足实例。 -/
theorem finiteWindowApertureSpec_nonempty :
    Nonempty (FiniteWindowApertureSpec (Int × Int) Int Int Int intAdditiveCancelGroup intAdditiveCancelGroup) :=
  ⟨{
    sys := {
      evolRes := fun p => p.1 + p.2 + -5
      algConstraint := fun p => p.1 * p.2 + -6
      isSolution := fun p => p.1 + p.2 + -5 = 0 ∧ p.1 * p.2 + -6 = 0
      sol_iff_zero_res := fun _ => ⟨fun h => h, fun h => h⟩
    }
    apertureObs := fun p => p.1 + p.2
    rearrange := fun p => (p.2, p.1)
    trajTrue := (2, 3)
    true_zero_res := ⟨by decide, by decide⟩
    rearrange_preserves_res := fun u h1 h2 => by
      dsimp [intAdditiveCancelGroup] at h1 h2 ⊢
      constructor
      · omega
      · rw [Int.mul_comm u.2 u.1]; exact h2
    rearrange_distinct := by decide
    rearrange_same_aperture := by decide
  }⟩

/-- 混沌与多尺度定理：有限孔径与有限观测窗下存在满足同一连续残差系且观测同像的相异重排轨迹，任何经该孔径分解的判据均无法等价确认真解轨迹。 -/
theorem finite_aperture_window_nonconfirmable
    (Traj : Type u) (Obs : Type v) (GE : Type w) (GC : Type r)
    (AE : AdditiveCancelGroup GE) (AC : AdditiveCancelGroup GC)
    (S : FiniteWindowApertureSpec Traj Obs GE GC AE AC)
    (pred : Traj → Prop) (hFac : FactorsThrough Traj Obs S.apertureObs pred) :
    S.sys.isSolution S.trajTrue ∧
    S.sys.isSolution (S.rearrange S.trajTrue) ∧
    ¬ (∀ (u : Traj), pred u ↔ u = S.trajTrue) :=
  let hTrueSol : S.sys.isSolution S.trajTrue := (S.sys.sol_iff_zero_res S.trajTrue).mpr S.true_zero_res
  let hRearrRes := S.rearrange_preserves_res S.trajTrue S.true_zero_res.1 S.true_zero_res.2
  let hRearrSol : S.sys.isSolution (S.rearrange S.trajTrue) :=
    (S.sys.sol_iff_zero_res (S.rearrange S.trajTrue)).mpr hRearrRes
  let ch : ManyToOneChannel Traj Obs := {
    proj := S.apertureObs
    target := fun u => u = S.trajTrue
    xPos := S.trajTrue
    xNeg := S.rearrange S.trajTrue
    same_image := Eq.symm S.rearrange_same_aperture
    pos_holds := rfl
    neg_fails := S.rearrange_distinct
  }
  ⟨hTrueSol, ⟨hRearrSol, many_to_one_indistinguishable Traj Obs ch pred hFac⟩⟩

-- =====================================================================
-- 第 3 环有限计算机器与晚绑定可识别偏差确认扩充
-- =====================================================================

/-- 有限计算机器结构：态制备、核心演化与有限孔径读出三段非负端到端代价下界骨架。 -/
structure EndToEndPipelineCostLowerBoundSpec (V : Type u) (O : OrderedValueDomain V) where
  cPrep : V
  cEvol : V
  cRead : V
  prep_nonneg : O.le O.zero cPrep
  evol_nonneg : O.le O.zero cEvol
  read_nonneg : O.le O.zero cRead

/-- 非空见证：EndToEndPipelineCostLowerBoundSpec 在态制备 64、核心演化 4、读出 100 上存在可满足实例。 -/
theorem endToEndPipelineCostLowerBoundSpec_nonempty :
    Nonempty (EndToEndPipelineCostLowerBoundSpec Int intOrderedValueDomain) :=
  ⟨{
    cPrep := 64
    cEvol := 4
    cRead := 100
    prep_nonneg := by decide
    evol_nonneg := by decide
    read_nonneg := by decide
  }⟩

/-- 有限计算机器定理：端到端总代价支配态制备、演化与读出各段代价；当仅制备与读出开销之和已严格高于基线时，全链路总代价严格超过基线。 -/
theorem end_to_end_prep_evol_readout_lower_bound
    (V : Type u) (O : OrderedValueDomain V)
    (C : EndToEndPipelineCostLowerBoundSpec V O)
    (cBase : V) (hOverhead : O.lt cBase (O.add C.cPrep C.cRead)) :
    O.le C.cPrep (sumList V O [C.cPrep, C.cEvol, C.cRead]) ∧
    O.le C.cEvol (sumList V O [C.cPrep, C.cEvol, C.cRead]) ∧
    O.le C.cRead (sumList V O [C.cPrep, C.cEvol, C.cRead]) ∧
    O.lt cBase (sumList V O [C.cPrep, C.cEvol, C.cRead]) ∧
    ¬ O.le (sumList V O [C.cPrep, C.cEvol, C.cRead]) cBase :=
  let hAllNonneg : ∀ (x : V), List.Mem x [C.cPrep, C.cEvol, C.cRead] → O.le O.zero x := fun x hx =>
    match x, hx with
    | _, List.Mem.head _ => C.prep_nonneg
    | x1, List.Mem.tail _ h2 =>
      match x1, h2 with
      | _, List.Mem.head _ => C.evol_nonneg
      | x2, List.Mem.tail _ h3 =>
        match x2, h3 with
        | _, List.Mem.head _ => C.read_nonneg
        | _, List.Mem.tail _ h4 => False.elim (nomatch h4)
  let hDom := nonneg_list_sum_dominates_member V O (sumList V O [C.cPrep, C.cEvol, C.cRead]) [C.cPrep, C.cEvol, C.cRead] hAllNonneg (O.le_refl (sumList V O [C.cPrep, C.cEvol, C.cRead]))
  let hPrepLe : O.le C.cPrep (sumList V O [C.cPrep, C.cEvol, C.cRead]) := hDom C.cPrep (List.Mem.head _)
  let hEvolLe : O.le C.cEvol (sumList V O [C.cPrep, C.cEvol, C.cRead]) := hDom C.cEvol (List.Mem.tail _ (List.Mem.head _))
  let hReadLe : O.le C.cRead (sumList V O [C.cPrep, C.cEvol, C.cRead]) := hDom C.cRead (List.Mem.tail _ (List.Mem.tail _ (List.Mem.head _)))
  let hSumSimp : sumList V O [C.cPrep, C.cEvol, C.cRead] = O.add C.cPrep (O.add C.cEvol C.cRead) :=
    congrArg (fun t => O.add C.cPrep (O.add C.cEvol t)) (O.add_zero C.cRead)
  let hReadLeEvolRead : O.le C.cRead (O.add C.cEvol C.cRead) :=
    Eq.mp (congrArg (fun t => O.le t (O.add C.cEvol C.cRead)) (O.zero_add C.cRead))
      (O.add_le_add_right O.zero C.cEvol C.cRead C.evol_nonneg)
  let hOverLeTotal : O.le (O.add C.cPrep C.cRead) (sumList V O [C.cPrep, C.cEvol, C.cRead]) :=
    Eq.mp (congrArg (O.le (O.add C.cPrep C.cRead)) (Eq.symm hSumSimp))
      (O.add_le_add_left C.cRead (O.add C.cEvol C.cRead) C.cPrep hReadLeEvolRead)
  let hBaseLtTotal : O.lt cBase (sumList V O [C.cPrep, C.cEvol, C.cRead]) :=
    O.lt_of_lt_of_le cBase (O.add C.cPrep C.cRead) (sumList V O [C.cPrep, C.cEvol, C.cRead]) hOverhead hOverLeTotal
  ⟨hPrepLe, ⟨hEvolLe, ⟨hReadLe, ⟨hBaseLtTotal, O.lt_not_le cBase (sumList V O [C.cPrep, C.cEvol, C.cRead]) hBaseLtTotal⟩⟩⟩⟩

/-- 有限计算机器结构：核外存储休眠图块数学不动点与零脏页写回局部性骨架。 -/
structure OutOfCoreDormantTileFixedPointSpec
    (TileId : Type u) (State : Type v) (V : Type w) (O : OrderedValueDomain V) where
  isDormant : TileId → Prop
  stepTile : TileId → State → State
  dirtyPageCost : State → State → V
  writeCost : TileId → State → V
  dormant_fixed_point : ∀ (t : TileId) (s : State), isDormant t → stepTile t s = s
  zero_dirty_on_unchanged : ∀ (s : State), dirtyPageCost s s = O.zero
  write_cost_law : ∀ (t : TileId) (s : State), writeCost t s = dirtyPageCost s (stepTile t s)

/-- 非空见证：OutOfCoreDormantTileFixedPointSpec 在活跃图块（写回代价 4）与休眠图块（不动点写回代价 0）分区上存在可满足实例。 -/
theorem outOfCoreDormantTileFixedPointSpec_nonempty :
    Nonempty (OutOfCoreDormantTileFixedPointSpec Int Int Int intOrderedValueDomain) :=
  ⟨{
    isDormant := fun t => (0 : Int) ≤ t
    stepTile := fun t s => if (0 : Int) ≤ t then s else s + 1
    dirtyPageCost := fun s0 s1 => if s0 = s1 then 0 else 4
    writeCost := fun t s => if s = (if (0 : Int) ≤ t then s else s + 1) then 0 else 4
    dormant_fixed_point := fun t s ht => by simp [ht]
    zero_dirty_on_unchanged := fun _ => by simp
    write_cost_law := fun _ _ => rfl
  }⟩

/-- 有限计算机器定理：全体休眠图块在步进下保持状态不动点，每个图块脏页写回代价归零且整批核外写回总开销恒为零元。 -/
theorem out_of_core_dormant_tiles_zero_dirty_writeback
    (TileId : Type u) (State : Type v) (V : Type w) (O : OrderedValueDomain V)
    (S : OutOfCoreDormantTileFixedPointSpec TileId State V O)
    (tiles : List TileId) (stateOf : TileId → State)
    (hAllDormant : ∀ (t : TileId), List.Mem t tiles → S.isDormant t) :
    (∀ (t : TileId), List.Mem t tiles → S.stepTile t (stateOf t) = stateOf t) ∧
    (∀ (t : TileId), List.Mem t tiles → S.writeCost t (stateOf t) = O.zero) ∧
    sumList V O (List.map (fun t => S.writeCost t (stateOf t)) tiles) = O.zero :=
  let hFix : ∀ (t : TileId), List.Mem t tiles → S.stepTile t (stateOf t) = stateOf t :=
    fun t ht => S.dormant_fixed_point t (stateOf t) (hAllDormant t ht)
  let hZeroTile : ∀ (t : TileId), List.Mem t tiles → S.writeCost t (stateOf t) = O.zero :=
    fun t ht =>
      Eq.trans (S.write_cost_law t (stateOf t))
        (Eq.trans
          (congrArg (S.dirtyPageCost (stateOf t)) (hFix t ht))
          (S.zero_dirty_on_unchanged (stateOf t)))
  let hSumZero : sumList V O (List.map (fun t => S.writeCost t (stateOf t)) tiles) = O.zero :=
    sumList_all_zero V O (List.map (fun t => S.writeCost t (stateOf t)) tiles)
      (fun y hy =>
        match mem_list_map_inv TileId V (fun t => S.writeCost t (stateOf t)) y tiles hy with
        | ⟨t, htMem, hft⟩ => Eq.trans (Eq.symm hft) (hZeroTile t htMem))
  ⟨hFix, ⟨hZeroTile, hSumZero⟩⟩

/-- 晚绑定可识别偏差确认结构：赋距观测空间上的五层可识别偏差窗口链（观测、模型形式、参数标定、离散求积、求解迭代）与总偏差预算。 -/
structure FiveLayerDiscrepancyWindowSpec (Obs : Type u) (V : Type v) (O : OrderedValueDomain V) where
  dist : Obs → Obs → V
  y0 : Obs
  y1 : Obs
  y2 : Obs
  y3 : Obs
  y4 : Obs
  y5 : Obs
  budget : V
  dist_metric : IsMetric Obs V O dist
  layer_sum_within_budget :
    O.le (O.add (dist y0 y1) (O.add (dist y1 y2) (O.add (dist y2 y3) (O.add (dist y3 y4) (dist y4 y5))))) budget

/-- 非空见证：FiveLayerDiscrepancyWindowSpec 在整数绝对值度量链 (0,1,6,7,8,9) 与预算 10 上存在可满足实例。 -/
theorem fiveLayerDiscrepancyWindowSpec_nonempty :
    Nonempty (FiveLayerDiscrepancyWindowSpec Int Int intOrderedValueDomain) :=
  ⟨{
    dist := fun a b => if a ≤ b then b + -a else a + -b
    y0 := 0
    y1 := 1
    y2 := 6
    y3 := 7
    y4 := 8
    y5 := 9
    budget := 10
    dist_metric := int_abs_metric_witness
    layer_sum_within_budget := by decide
  }⟩

/-- 晚绑定确认定理：五层可识别偏差经度量三角不等式合成为总偏差上包络，且当其余四层偏差之和严格小于总偏差时由反向三角不等式检出非零模型形式偏差。 -/
theorem five_layer_discrepancy_window_envelope_and_model_detect
    (Obs : Type u) (V : Type v) (O : OrderedValueDomain V)
    (W : FiveLayerDiscrepancyWindowSpec Obs V O) :
    O.le (W.dist W.y0 W.y5)
      (O.add (W.dist W.y0 W.y1)
        (O.add (W.dist W.y1 W.y2)
          (O.add (W.dist W.y2 W.y3)
            (O.add (W.dist W.y3 W.y4) (W.dist W.y4 W.y5))))) ∧
    (O.lt
      (O.add (W.dist W.y0 W.y1)
        (O.add (W.dist W.y2 W.y3)
          (O.add (W.dist W.y3 W.y4) (W.dist W.y4 W.y5))))
      (W.dist W.y0 W.y5) →
      ¬ O.le (W.dist W.y1 W.y2) O.zero ∧ W.dist W.y1 W.y2 ≠ O.zero) :=
  let tri := W.dist_metric.2.2.2
  let h35 : O.le (W.dist W.y3 W.y5) (O.add (W.dist W.y3 W.y4) (W.dist W.y4 W.y5)) := tri W.y3 W.y4 W.y5
  let h25 : O.le (W.dist W.y2 W.y5)
      (O.add (W.dist W.y2 W.y3) (O.add (W.dist W.y3 W.y4) (W.dist W.y4 W.y5))) :=
    O.le_trans _ (O.add (W.dist W.y2 W.y3) (W.dist W.y3 W.y5)) _
      (tri W.y2 W.y3 W.y5) (O.add_le_add_left _ _ (W.dist W.y2 W.y3) h35)
  let h15 : O.le (W.dist W.y1 W.y5)
      (O.add (W.dist W.y1 W.y2) (O.add (W.dist W.y2 W.y3) (O.add (W.dist W.y3 W.y4) (W.dist W.y4 W.y5)))) :=
    O.le_trans _ (O.add (W.dist W.y1 W.y2) (W.dist W.y2 W.y5)) _
      (tri W.y1 W.y2 W.y5) (O.add_le_add_left _ _ (W.dist W.y1 W.y2) h25)
  let h05 : O.le (W.dist W.y0 W.y5)
      (O.add (W.dist W.y0 W.y1)
        (O.add (W.dist W.y1 W.y2)
          (O.add (W.dist W.y2 W.y3)
            (O.add (W.dist W.y3 W.y4) (W.dist W.y4 W.y5))))) :=
    O.le_trans _ (O.add (W.dist W.y0 W.y1) (W.dist W.y1 W.y5)) _
      (tri W.y0 W.y1 W.y5) (O.add_le_add_left _ _ (W.dist W.y0 W.y1) h15)
  let hDetect :
      O.lt
        (O.add (W.dist W.y0 W.y1)
          (O.add (W.dist W.y2 W.y3)
            (O.add (W.dist W.y3 W.y4) (W.dist W.y4 W.y5))))
        (W.dist W.y0 W.y5) →
      ¬ O.le (W.dist W.y1 W.y2) O.zero ∧ W.dist W.y1 W.y2 ≠ O.zero :=
    fun hExcess =>
      let hNotLe0 : ¬ O.le (W.dist W.y1 W.y2) O.zero :=
        fun hLe0 =>
          let hD12Zero : W.dist W.y1 W.y2 = O.zero :=
            O.le_antisymm (W.dist W.y1 W.y2) O.zero hLe0 (W.dist_metric.1 W.y1 W.y2)
          let hTail := O.add (W.dist W.y2 W.y3) (O.add (W.dist W.y3 W.y4) (W.dist W.y4 W.y5))
          let hCollapse :
              O.add (W.dist W.y0 W.y1) (O.add (W.dist W.y1 W.y2) hTail) =
                O.add (W.dist W.y0 W.y1) hTail :=
            congrArg (O.add (W.dist W.y0 W.y1))
              (Eq.trans (congrArg (fun t => O.add t hTail) hD12Zero) (O.zero_add hTail))
          let h05Le4 : O.le (W.dist W.y0 W.y5) (O.add (W.dist W.y0 W.y1) hTail) :=
            Eq.mp (congrArg (O.le (W.dist W.y0 W.y5)) hCollapse) h05
          O.lt_not_le _ _ hExcess h05Le4
      ⟨hNotLe0, fun hEq0 => hNotLe0 (Eq.mp (congrArg (fun t => O.le t O.zero) (Eq.symm hEq0)) (O.le_refl O.zero))⟩
  ⟨h05, hDetect⟩

/-- 晚绑定确认定理：五层可识别偏差总和受总预算控制时，总观测偏差与模型形式分项偏差均受该总预算支配。 -/
theorem five_layer_discrepancy_window_within_budget
    (Obs : Type u) (V : Type v) (O : OrderedValueDomain V)
    (W : FiveLayerDiscrepancyWindowSpec Obs V O) :
    O.le (W.dist W.y0 W.y5) W.budget ∧ O.le (W.dist W.y1 W.y2) W.budget :=
  let hEnv := (five_layer_discrepancy_window_envelope_and_model_detect Obs V O W).1
  let hTotLe : O.le (W.dist W.y0 W.y5) W.budget :=
    O.le_trans _ _ W.budget hEnv W.layer_sum_within_budget
  let h01Ge0 := W.dist_metric.1 W.y0 W.y1
  let h12Ge0 := W.dist_metric.1 W.y1 W.y2
  let h23Ge0 := W.dist_metric.1 W.y2 W.y3
  let h34Ge0 := W.dist_metric.1 W.y3 W.y4
  let h45Ge0 := W.dist_metric.1 W.y4 W.y5
  let hAddGe0 : ∀ (a : V) (b : V), O.le O.zero a → O.le O.zero b → O.le O.zero (O.add a b) :=
    fun a b ha hb =>
      O.le_trans O.zero (O.add a O.zero) (O.add a b)
        (Eq.mp (congrArg (O.le O.zero) (Eq.symm (O.add_zero a))) ha)
        (O.add_le_add_left O.zero b a hb)
  let h35Ge0 := hAddGe0 _ _ h34Ge0 h45Ge0
  let h25Ge0 := hAddGe0 _ _ h23Ge0 h35Ge0
  let h15Ge0 := hAddGe0 _ _ h12Ge0 h25Ge0
  let h15Le : O.le (O.add (W.dist W.y1 W.y2) (O.add (W.dist W.y2 W.y3) (O.add (W.dist W.y3 W.y4) (W.dist W.y4 W.y5)))) W.budget :=
    (nonneg_sum_dominates_parts V O (W.dist W.y0 W.y1) _ W.budget h01Ge0 h15Ge0 W.layer_sum_within_budget).2
  let h12Le : O.le (W.dist W.y1 W.y2) W.budget :=
    (nonneg_sum_dominates_parts V O (W.dist W.y1 W.y2) _ W.budget h12Ge0 h25Ge0 h15Le).1
  ⟨hTotLe, h12Le⟩

/-- 晚绑定全周期成本结构：状态维数降阶但缺失超降阶导致在线仍遍历全细网格的未超降阶模型摊销倒挂骨架。 -/
structure NoHyperReductionFineScanCostSpec
    (Task : Type u) (R : Type v) (OD : OrderedIntegralDomain R) where
  queries : List Task
  offlineCosts : List R
  fineScanOverhead : Task → R
  onlineCost : Task → R
  baseCost : Task → R
  queries_nonempty : queries ≠ []
  offline_pos : OD.ord.lt OD.ord.zero (sumList R OD.ord offlineCosts)
  fine_scan_nonneg : ∀ (q : Task), List.Mem q queries → OD.ord.le OD.ord.zero (fineScanOverhead q)
  online_includes_fine_scan :
    ∀ (q : Task), List.Mem q queries → OD.ord.le (OD.domain.add (baseCost q) (fineScanOverhead q)) (onlineCost q)

/-- 非空见证：NoHyperReductionFineScanCostSpec 在正离线成本 6000 与含细网格遍历的在线成本 1020 ≥ 1000 上存在可满足实例。 -/
theorem noHyperReductionFineScanCostSpec_nonempty :
    Nonempty (NoHyperReductionFineScanCostSpec Int Int intOrderedIntegralDomain) :=
  ⟨{
    queries := [1, 2, 3]
    offlineCosts := [5000, 1000]
    fineScanOverhead := fun _ => 20
    onlineCost := fun _ => 1020
    baseCost := fun _ => 1000
    queries_nonempty := fun h => nomatch h
    offline_pos := by decide
    fine_scan_nonneg := fun _ _ => by decide
    online_includes_fine_scan := fun _ _ => by decide
  }⟩

/-- 晚绑定全周期成本定理：无超降阶细网格遍历使每项查询在线成本不低于强基线，叠加严格正离线成本后全周期总成本必然严格超过强基线，任何有限查询规模均无法实现全周期摊销收益。 -/
theorem no_hyper_reduction_fine_scan_inverts_amortized_cost
    (Task : Type u) (R : Type v) (OD : OrderedIntegralDomain R)
    (S : NoHyperReductionFineScanCostSpec Task R OD) :
    (∃ (q : Task), List.Mem q S.queries ∧ OD.ord.le (S.baseCost q) (S.onlineCost q)) ∧
    OD.ord.le (sumList R OD.ord (List.map S.baseCost S.queries)) (sumList R OD.ord (List.map S.onlineCost S.queries)) ∧
    OD.ord.lt
      (sumList R OD.ord (List.map S.baseCost S.queries))
      (OD.ord.add (sumList R OD.ord S.offlineCosts) (sumList R OD.ord (List.map S.onlineCost S.queries))) ∧
    ¬ OD.ord.le
        (OD.ord.add (sumList R OD.ord S.offlineCosts) (sumList R OD.ord (List.map S.onlineCost S.queries)))
        (sumList R OD.ord (List.map S.baseCost S.queries)) :=
  let hEachLe : ∀ (q : Task), List.Mem q S.queries → OD.ord.le (S.baseCost q) (S.onlineCost q) :=
    fun q hq =>
      let hBaseLeAdd : OD.ord.le (S.baseCost q) (OD.domain.add (S.baseCost q) (S.fineScanOverhead q)) :=
        let h0 := oid_add_le_add_left R OD OD.ord.zero (S.fineScanOverhead q) (S.baseCost q) (S.fine_scan_nonneg q hq)
        let hL : OD.domain.add (S.baseCost q) OD.ord.zero = S.baseCost q :=
          Eq.trans (congrArg (OD.domain.add (S.baseCost q)) OD.zero_eq) (OD.domain.add_zero (S.baseCost q))
        Eq.mp (congrArg (fun t => OD.ord.le t (OD.domain.add (S.baseCost q) (S.fineScanOverhead q))) hL) h0
      OD.ord.le_trans _ _ _ hBaseLeAdd (S.online_includes_fine_scan q hq)
  let hEx : ∃ (q : Task), List.Mem q S.queries ∧ OD.ord.le (S.baseCost q) (S.onlineCost q) :=
    match list_head_mem_of_ne_nil Task S.queries S.queries_nonempty with
    | ⟨q0, hq0⟩ => ⟨q0, ⟨hq0, hEachLe q0 hq0⟩⟩
  let hSumBaseLeOn :
      OD.ord.le (sumList R OD.ord (List.map S.baseCost S.queries)) (sumList R OD.ord (List.map S.onlineCost S.queries)) :=
    oid_sumList_map_le Task R OD S.baseCost S.onlineCost S.queries hEachLe
  let sumOff := sumList R OD.ord S.offlineCosts
  let sumOn := sumList R OD.ord (List.map S.onlineCost S.queries)
  let sumBase := sumList R OD.ord (List.map S.baseCost S.queries)
  let hBaseLtBasePlusOff : OD.ord.lt sumBase (OD.ord.add sumOff sumBase) :=
    let hStep := OD.add_lt_add_right OD.ord.zero sumOff sumBase S.offline_pos
    let hL : OD.domain.add OD.ord.zero sumBase = sumBase :=
      Eq.trans (congrArg (fun t => OD.domain.add t sumBase) OD.zero_eq) (OD.domain.zero_add sumBase)
    Eq.mp (congrArg (fun t => OD.ord.lt t (OD.ord.add sumOff sumBase)) hL)
      (Eq.mp (congrArg (fun t => OD.ord.lt (OD.domain.add OD.ord.zero sumBase) t)
        (Eq.symm (OD.add_eq sumOff sumBase))) hStep)
  let hBasePlusOffLeTotal : OD.ord.le (OD.ord.add sumOff sumBase) (OD.ord.add sumOff sumOn) :=
    OD.ord.add_le_add_left sumBase sumOn sumOff hSumBaseLeOn
  let hStrictInvert : OD.ord.lt sumBase (OD.ord.add sumOff sumOn) :=
    OD.ord.lt_of_lt_of_le sumBase (OD.ord.add sumOff sumBase) (OD.ord.add sumOff sumOn)
      hBaseLtBasePlusOff hBasePlusOffLeTotal
  ⟨hEx, ⟨hSumBaseLeOn, ⟨hStrictInvert, OD.ord.lt_not_le _ _ hStrictInvert⟩⟩⟩

/-- 晚绑定确认结构：跨集目标归一化统计量泄漏骨架（耦合 CalibrationValidationSeparation 与可加统计泛函）。 -/
structure CrossSplitTargetNormLeakageSpec
    (S : Type u) (G : Type v) (A : AdditiveCancelGroup G) where
  sep : CalibrationValidationSeparation S
  splitStat : (S → Prop) → G
  stat_disjoint_add :
    ∀ (E1 : S → Prop) (E2 : S → Prop),
      Disjoint S E1 E2 → splitStat (DisjointUnion S E1 E2) = A.add (splitStat E1) (splitStat E2)
  val_stat_nonzero : splitStat sep.valSet ≠ A.zero

/-- 非空见证：CrossSplitTargetNormLeakageSpec 在不相交标定集 {1}（统计量 3）与确认集 {2}（统计量 24）上存在可满足实例。 -/
theorem crossSplitTargetNormLeakageSpec_nonempty :
    Nonempty (CrossSplitTargetNormLeakageSpec Int Int intAdditiveCancelGroup) :=
  ⟨{
    sep := {
      calSet := fun x => x = 1
      valSet := fun x => x = 2
      cal_nonempty := ⟨1, rfl⟩
      val_nonempty := ⟨2, rfl⟩
      strictly_disjoint := fun _ h1 h2 => (by decide : (1 : Int) ≠ 2) (Eq.trans (Eq.symm h1) h2)
    }
    splitStat := intShiftedTwoPtMass 1 3 2 24
    stat_disjoint_add := intShiftedTwoPtMass_disjoint_add 1 3 2 24
    val_stat_nonzero := by simp [intShiftedTwoPtMass]
  }⟩

/-- 晚绑定确认定理：采用包含独立确认集真解的跨集联合归一化统计量必然严格偏离纯标定集统计量，引入跨集标签信息泄漏。 -/
theorem cross_split_target_normalization_leaks_validation_stat
    (S : Type u) (G : Type v) (A : AdditiveCancelGroup G)
    (L : CrossSplitTargetNormLeakageSpec S G A) :
    L.splitStat (DisjointUnion S L.sep.calSet L.sep.valSet) =
      A.add (L.splitStat L.sep.calSet) (L.splitStat L.sep.valSet) ∧
    L.splitStat (DisjointUnion S L.sep.calSet L.sep.valSet) ≠ L.splitStat L.sep.calSet ∧
    (∃ (c : S) (v : S), L.sep.calSet c ∧ L.sep.valSet v ∧ c ≠ v) :=
  let hSplitEq :
      L.splitStat (DisjointUnion S L.sep.calSet L.sep.valSet) =
        A.add (L.splitStat L.sep.calSet) (L.splitStat L.sep.valSet) :=
    L.stat_disjoint_add L.sep.calSet L.sep.valSet L.sep.strictly_disjoint
  let hLeakNe : L.splitStat (DisjointUnion S L.sep.calSet L.sep.valSet) ≠ L.splitStat L.sep.calSet :=
    fun hEq =>
      let hSumEq : A.add (L.splitStat L.sep.calSet) (L.splitStat L.sep.valSet) = L.splitStat L.sep.calSet :=
        Eq.trans (Eq.symm hSplitEq) hEq
      let hVal0 : L.splitStat L.sep.valSet = A.zero :=
        Eq.trans (Eq.symm (A.zero_add (L.splitStat L.sep.valSet)))
          (Eq.trans
            (congrArg (fun t => A.add t (L.splitStat L.sep.valSet))
              (Eq.symm (group_neg_add_self G A (L.splitStat L.sep.calSet))))
            (Eq.trans
              (A.add_assoc (A.neg (L.splitStat L.sep.calSet)) (L.splitStat L.sep.calSet) (L.splitStat L.sep.valSet))
              (Eq.trans
                (congrArg (A.add (A.neg (L.splitStat L.sep.calSet))) hSumEq)
                (group_neg_add_self G A (L.splitStat L.sep.calSet)))))
      L.val_stat_nonzero hVal0
  let hDistinctPair : ∃ (c : S) (v : S), L.sep.calSet c ∧ L.sep.valSet v ∧ c ≠ v :=
    match L.sep.val_nonempty with
    | ⟨v, hv⟩ =>
      match (validation_sample_not_in_calibration S L.sep v hv).2.1 with
      | ⟨c, hc, hNe⟩ => ⟨c, ⟨v, ⟨hc, ⟨hv, hNe⟩⟩⟩⟩
  ⟨hSplitEq, ⟨hLeakNe, hDistinctPair⟩⟩

end CaeAxioms.Core
