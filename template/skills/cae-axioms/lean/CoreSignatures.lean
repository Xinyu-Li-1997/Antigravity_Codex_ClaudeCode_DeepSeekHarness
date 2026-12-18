-- Copyright 2026 Xinyu Li (Xinyu-Li-1997)
-- SPDX-License-Identifier: Apache-2.0
/-
  CoreSignatures.lean
  基于 Lean 4.36.0 内置 Init 核心的十三扇区单向无环多态基础概念与定理库（零外部依赖、全显式参数）。
  结构约定：
  1. 纯逻辑根扇区（logic_identifiability）完全不引入具体算术载体（Int/Nat/Bool）或物理/评估假设；
  2. 纯数学扇区（代数与预层导子、微分流形与黎曼/伪黎曼几何、测度论与滤子鞅随机分析、参数流形与广义非线性规划、泛函赋距空间）与有限计算机器、物理公设并列单向演进，晚绑定求积载体与 C0 错开参考空间在深层合流；
  3. 广义相对论、量子力学、理性力学、混沌跨尺度与随机扩散建模公设严禁反向依赖离散求积载体或浮点近似算术，互斥前提同链共现由爆炸原理阻断；
  4. 全部公开声明仅使用显式圆括号参数 (x : T)，零隐式或类型类参数、零自定义公理、零孤立死字段、零未使用前提；
  5. 每个公开结构体均附带公开零前提 Nonempty 可满足性证明。
-/

set_option autoImplicit false
universe u v w r s u0 u1 u2 u3 u4 u5 u6 u7 u8

namespace CaeAxioms.Core

-- =====================================================================
-- 纯逻辑根扇区：形式逻辑、集合映射、语义三态、爆炸原理、商映射可辨识与七分条件角色（零算术载体）
-- =====================================================================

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
  ⟨Bool,
   fun b => b = true ∨ b = false,
   fun b => b = true,
   ⟨⟨true, Or.inl rfl⟩,
    ⟨fun hAll => (by decide : false ≠ true) (hAll false (Or.inr rfl)),
     fun hNotAll => hNotAll true (Or.inl rfl) rfl⟩⟩⟩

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
  ⟨Bool,
   fun b => b = true,
   fun b => b = true ∨ b = false,
   fun b => b = true,
   ⟨⟨true, rfl⟩,
    ⟨fun _ h => Or.inl h,
     ⟨fun _ h => h,
      fun hAllB => (by decide : false ≠ true) (hAllB false (Or.inr rfl))⟩⟩⟩⟩

/-- 有限反例：空定义域上的全称命题恒真但并不蕴涵存在实例（类型签名全多态零具体载体）。 -/
theorem empty_domain_forall_not_entails_exists :
    ∃ (α : Type) (A : α → Prop) (P : α → Prop),
      Entails α A P ∧ ¬ Satisfiable α (WithProp α A P) :=
  ⟨Bool,
   fun b => b = true ∧ b = false,
   fun b => b = true,
   ⟨fun _ h => h.1,
    fun ⟨_, hA, _⟩ => (by decide : true ≠ false) (Eq.trans (Eq.symm hA.1) hA.2)⟩⟩

/-- 定理：异类量词次序单向蕴涵（存在全称蕴涵全称存在）。 -/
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
  ⟨Bool,
   Bool,
   fun x y => x = y,
   ⟨fun x => ⟨x, rfl⟩,
    fun ⟨y, hAll⟩ =>
      match y with
      | true => (by decide : false ≠ true) (hAll false)
      | false => (by decide : true ≠ false) (hAll true)⟩⟩

/-- 定理：合取蕴涵逆否律（若 U 与 S 共同推出 C，则 C 失效仅否定 U 与 S 的合取）。 -/
theorem conjunction_contrapositive
    (M : Type u) (U : M → Prop) (S : M → Prop) (C : M → Prop)
    (hSound : ∀ (m : M), U m → S m → C m)
    (m : M) (hNotC : ¬ C m) :
    ¬ (U m ∧ S m) :=
  fun hBoth => hNotC (hSound m hBoth.1 hBoth.2)

/-- 定理：下位附加约束合取反驳界。 -/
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

/-- 有限非空见证：上位理论与下位约束各自可满足而合取不可满足时，上位理论并未被反驳（类型签名全多态零具体载体）。 -/
theorem subordinate_failure_not_refutes_upper_witness :
    ∃ (α : Type) (Upper : α → Prop) (Sub : α → Prop),
      Satisfiable α Upper ∧
      Satisfiable α Sub ∧
      Unsat α (WithProp α Upper Sub) ∧
      ¬ Unsat α Upper :=
  ⟨Bool,
   fun b => b = true,
   fun b => b = false,
   ⟨⟨true, rfl⟩,
    ⟨⟨false, rfl⟩,
     ⟨fun ⟨_, hU, hS⟩ => (by decide : true ≠ false) (Eq.trans (Eq.symm hU) hS),
      fun hUnsat => hUnsat ⟨true, rfl⟩⟩⟩⟩⟩

/-- 有限反例：由母理论附加下位假设推出派生结论后，仅凭母理论与派生结论成立不蕴涵该下位假设成立（阻断以约化派生方程残差归零循环反证约化前提；类型签名全多态零具体载体）。 -/
theorem subordinate_consequence_not_establishes_hypothesis_witness :
    ∃ (M : Type) (U : M → Prop) (H : M → Prop) (E : M → Prop),
      Entails M (WithProp M U H) E ∧
      Satisfiable M (WithProp M U (fun m => E m ∧ ¬ H m)) :=
  ⟨Bool,
   fun b => b = true ∨ b = false,
   fun b => b = true,
   fun b => b = true ∨ b = false,
   ⟨fun _ h => h.1,
    ⟨false, ⟨Or.inr rfl, ⟨Or.inr rfl, by decide⟩⟩⟩⟩⟩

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
theorem manyToOneChannel_nonempty : Nonempty (ManyToOneChannel Bool Bool) :=
  ⟨{
    proj := fun _ => true
    target := fun b => b = true
    xPos := true
    xNeg := false
    same_image := rfl
    pos_holds := rfl
    neg_fails := by decide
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
theorem objectiveRoleSpec_nonempty : Nonempty (ObjectiveRoleSpec Bool) :=
  ⟨{
    cond := fun b => b = true
    target := fun b => b = true
    cond_sat := ⟨true, rfl⟩
    not_cond_sat := ⟨false, by decide⟩
    target_sat := ⟨true, rfl⟩
    not_target_sat := ⟨false, by decide⟩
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

/-- 结构：符号或文本载体勘误与目标命题真值独立隔离模型。 -/
structure CarrierErratumSpec (M : Type u) where
  hasErratum : M → Prop
  targetHolds : M → Prop
  erratum_and_true : ∃ (m : M), hasErratum m ∧ targetHolds m
  erratum_and_false : ∃ (m : M), hasErratum m ∧ ¬ targetHolds m

/-- 非空见证：CarrierErratumSpec 结构存在有限可满足实例。 -/
theorem carrierErratumSpec_nonempty : Nonempty (CarrierErratumSpec Bool) :=
  ⟨{
    hasErratum := fun _ => true = true
    targetHolds := fun b => b = true
    erratum_and_true := ⟨true, ⟨rfl, rfl⟩⟩
    erratum_and_false := ⟨false, ⟨rfl, by decide⟩⟩
  }⟩

/-- 定理：载体勘误成立本身既不蕴涵目标命题为真，也不蕴涵目标命题为假。 -/
theorem carrier_erratum_not_refutes_target
    (M : Type u) (E : CarrierErratumSpec M) :
    SemanticallyUndetermined M E.hasErratum E.targetHolds :=
  ⟨fun hPos =>
     match E.erratum_and_false with
     | ⟨m, hErr, hNotT⟩ => hNotT (hPos m hErr),
   fun hNeg =>
     match E.erratum_and_true with
     | ⟨m, hErr, hT⟩ => hNeg m hErr hT⟩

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

private theorem int_sub_self (x : Int) : x + -x = 0 :=
  Int.add_right_neg x

private theorem int_abs_le_refl (x : Int) : (0 : Int) ≤ (x + -x) * (x + -x) := by
  rw [Int.add_right_neg]
  decide

/-- 多态载体：带零元、反对称偏序与单调加法的有序值域。 -/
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

/-- 纯代数定理：交换整环中两非零元之积非零。 -/
theorem integral_domain_mul_nonzero
    (R : Type u) (D : IntegralDomain R) (a : R) (b : R)
    (ha : a ≠ D.zero) (hb : b ≠ D.zero) :
    D.mul a b ≠ D.zero :=
  fun hProd =>
    match D.no_zero_divisors a b hProd with
    | Or.inl hA0 => ha hA0
    | Or.inr hB0 => hb hB0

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

/-- 多态载体：统一交换整环与有序值域零元、加法、严格保序加法及非负/正元乘法闭合的有序整环结构。 -/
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
      integral_domain_mul_nonzero R D c (D.add u2 (D.neg u1)) hc hDiff hProdZero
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

/-- 纯代数定理：有序整环上向两增量叠加非负大基准常数后，绝对增量差恒定不变，而无除法交叉相乘总量相对误差在基数支配阈值条件满足时被压缩至给定正阈值以下。 -/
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

/-- 非空见证：LinearSubspaceSpec 结构存在有限可满足实例。 -/
theorem linearSubspaceSpec_nonempty : Nonempty (LinearSubspaceSpec Int Int) :=
  ⟨{
    zero := 0
    add := fun a b => a + b
    smul := fun c a => c * a
    inSub := fun _ => (0 : Int) = 0
    zero_mem := rfl
    add_mem := fun _ _ _ _ => rfl
    smul_mem := fun _ _ _ => rfl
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

/-- 定理：保零的幂等线性投影的不动点像集规范构成线性子空间。 -/
theorem idempotent_proj_induces_linear_subspace
    (S : Type v) (V : Type u) (P : IdempotentLinearProj S V)
    (hZero : P.proj P.zero = P.zero) :
    ∃ (L : LinearSubspaceSpec S V), ∀ (v : V), L.inSub v ↔ P.proj v = v :=
  ⟨{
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
  }, fun _ => ⟨fun h => h, fun h => h⟩⟩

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

/-- 非空见证：SubspaceResidualPairing 结构存在有限可满足实例。 -/
theorem subspaceResidualPairing_nonempty :
    Nonempty (SubspaceResidualPairing Int Int intAdditiveCancelGroup) :=
  ⟨{
    inTest := fun _ => (0 : Int) = 0
    vAdd := fun u v => u + v
    pair := fun _ => 0
    pair_add := fun _ _ => rfl
    orthog := fun _ _ => rfl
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

/-- 非空见证：ConstantModeConservationSpec 结构存在有限可满足实例。 -/
theorem constantModeConservationSpec_nonempty :
    Nonempty (ConstantModeConservationSpec Int Int intAdditiveCancelGroup) :=
  ⟨{
    pairing := {
      inTest := fun _ => (0 : Int) = 0
      vAdd := fun u v => u + v
      pair := fun _ => 0
      pair_add := fun _ _ => rfl
      orthog := fun _ _ => rfl
    }
    constMode := 1
    netBalance := 0
    const_in_test := rfl
    const_pair_eq_balance := rfl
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

/-- 多态结构：连通凸域上的凸泛函正权组合与对角归一化 Jensen 不等式骨架。 -/
structure ConnectedConvexSpec (X : Type u) (V : Type v) (O : OrderedValueDomain V) where
  inDom : X → Prop
  mix : X → X → X
  phi : X → V
  avgPhi : X → X → V
  dom_convex : ∀ (x : X) (y : X), inDom x → inDom y → inDom (mix x y)
  mix_diag : ∀ (x : X), inDom x → mix x x = x
  avg_diag : ∀ (x : X), inDom x → avgPhi x x = phi x
  jensen : ∀ (x : X) (y : X), inDom x → inDom y → O.le (phi (mix x y)) (avgPhi x y)

private theorem int_sq_nonneg_conv (z : Int) : (0 : Int) ≤ z * z := by
  by_cases h : (0 : Int) ≤ z
  · exact Int.mul_nonneg h h
  · have hneg : (0 : Int) ≤ -z := by omega
    have heq : z * z = (-z) * (-z) := by rw [Int.neg_mul_neg]
    rw [heq]
    exact Int.mul_nonneg hneg hneg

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
  have hxy_diff : (0 : Int) ≤ (x - y) * (x - y) := int_sq_nonneg_conv (x - y)
  have hsum_id : (x + y) * (x + y) + (x - y) * (x - y) = 2 * (x * x + y * y) := by
    have hc : x * y = y * x := Int.mul_comm x y
    have ha : (x + y) * (x + y) = x * x + x * y + y * x + y * y := by
      rw [Int.add_mul, Int.mul_add, Int.mul_add]; omega
    have hb : (x - y) * (x - y) = x * x - x * y - y * x + y * y := by
      rw [Int.sub_mul, Int.mul_sub, Int.mul_sub]; omega
    omega
  omega

/-- 非空见证：ConnectedConvexSpec 结构存在非负整数域上的严格二次凸泛函算术中点 Jensen 实例（φ(x) = x²，对凹函数严格失效）。 -/
theorem connectedConvexSpec_nonempty :
    Nonempty (ConnectedConvexSpec Int Int intOrderedValueDomain) :=
  ⟨{
    inDom := fun x => (0 : Int) ≤ x
    mix := fun x y => (x + y) / 2
    phi := fun x => x * x
    avgPhi := fun x y => (x * x + y * y) / 2
    dom_convex := fun x y hx hy => by omega
    mix_diag := fun x _ => by omega
    avg_diag := fun x _ => by omega
    jensen := fun x y hx hy => int_sq_midpoint_jensen x y hx hy
  }⟩

/-- 定理：在连通凸域上对同一点执行凸组合与加权均值，泛函值与加权均值均精确保持对角一致。 -/
theorem connected_convex_diagonal_exact
    (X : Type u) (V : Type v) (O : OrderedValueDomain V)
    (C : ConnectedConvexSpec X V O) (x : X) (hx : C.inDom x) :
    C.phi (C.mix x x) = C.phi x ∧ C.avgPhi x x = C.phi x :=
  ⟨congrArg C.phi (C.mix_diag x hx), C.avg_diag x hx⟩

/-- 定理：在连通凸域内两点的凸组合保持入域且满足泛函不超加权均值。 -/
theorem connected_convex_jensen_bound
    (X : Type u) (V : Type v) (O : OrderedValueDomain V)
    (C : ConnectedConvexSpec X V O) (x : X) (y : X)
    (hx : C.inDom x) (hy : C.inDom y) :
    C.inDom (C.mix x y) ∧ O.le (C.phi (C.mix x y)) (C.avgPhi x y) :=
  ⟨C.dom_convex x y hx hy, C.jensen x y hx hy⟩

/-- 定理：连通凸域上的二元凸组合可迭代推广至四点二阶组合，同时保持入域并受二阶加权均值控制。 -/
theorem connected_convex_four_point_jensen
    (X : Type u) (V : Type v) (O : OrderedValueDomain V)
    (C : ConnectedConvexSpec X V O)
    (x1 : X) (x2 : X) (x3 : X) (x4 : X)
    (h1 : C.inDom x1) (h2 : C.inDom x2) (h3 : C.inDom x3) (h4 : C.inDom x4) :
    C.inDom (C.mix (C.mix x1 x2) (C.mix x3 x4)) ∧
    O.le (C.phi (C.mix (C.mix x1 x2) (C.mix x3 x4))) (C.avgPhi (C.mix x1 x2) (C.mix x3 x4)) :=
  connected_convex_jensen_bound X V O C (C.mix x1 x2) (C.mix x3 x4)
    (C.dom_convex x1 x2 h1 h2) (C.dom_convex x3 x4 h3 h4)

/-- 多态结构：有限维逼近子空间的最佳逼近误差下界。 -/
structure SubspaceApproxLowerBoundSpec (X : Type u) (V : Type v) (O : OrderedValueDomain V) where
  inSub : X → Prop
  distToTarget : X → V
  bestErr : V
  lower_bound : ∀ (u : X), inSub u → O.le bestErr (distToTarget u)

/-- 非空见证：SubspaceApproxLowerBoundSpec 结构存在有限可满足实例。 -/
theorem subspaceApproxLowerBoundSpec_nonempty :
    Nonempty (SubspaceApproxLowerBoundSpec Int Int intOrderedValueDomain) :=
  ⟨{
    inSub := fun _ => (0 : Int) = 0
    distToTarget := fun x => x * x
    bestErr := 0
    lower_bound := fun x _ => int_nonneg_sq x
  }⟩

/-- 定理：任何落入逼近子空间内的解，其相对目标之距均不可能严格小于该子空间最佳逼近下界。 -/
theorem subspace_approx_not_below_best_bound
    (X : Type u) (V : Type v) (O : OrderedValueDomain V)
    (B : SubspaceApproxLowerBoundSpec X V O) (u : X) (hIn : B.inSub u) :
    ¬ O.lt (B.distToTarget u) B.bestErr :=
  fun hLt => O.lt_not_le (B.distToTarget u) B.bestErr hLt (B.lower_bound u hIn)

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
    bestErr := orthogFloor
    lower_bound := fun x hx =>
      (nonneg_sum_dominates_parts V O (tangentialErr x) orthogFloor (distToTarget x)
        (hTanNonneg x hx) hFloorNonneg (hDecomp x hx)).2
  }
  ⟨B, ⟨rfl, subspace_approx_not_below_best_bound X V O B u hIn⟩⟩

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

/-- 非空见证：PostStepSplittingSpec 结构存在有限可满足实例。 -/
theorem postStepSplittingSpec_nonempty :
    Nonempty (PostStepSplittingSpec Int Int intAdditiveCancelGroup) :=
  ⟨{
    comm := {
      opA := fun x => x
      opB := fun x => x
      stateDiff := fun x y => x + -y
      commutator := fun u => u + -u
      comm_def := fun _ => rfl
      diff_zero_iff := fun x y =>
      ⟨fun h => by dsimp [intAdditiveCancelGroup] at h; omega,
       fun h => by subst h; exact Int.add_right_neg x⟩
    }
    uStar := 0
    step_fixed := rfl
  }⟩

/-- 定理：若步后分裂算子 B 在原步进算子 A 的不动点处具有非零偏移，则原不动点被移出复合分裂算子 B ∘ A 的不动点集。 -/
theorem post_step_splitting_ejects_fixed_point
    (X : Type u) (G : Type v) (A : AdditiveCancelGroup G)
    (S : PostStepSplittingSpec X G A)
    (hNonZero : S.comm.stateDiff (S.comm.opB S.uStar) S.uStar ≠ A.zero) :
    S.comm.opB (S.comm.opA S.uStar) ≠ S.uStar :=
  fun hFix =>
    let hFilt : S.comm.opB S.uStar = S.uStar :=
      Eq.trans (congrArg S.comm.opB (Eq.symm S.step_fixed)) hFix
    hNonZero ((S.comm.diff_zero_iff (S.comm.opB S.uStar) S.uStar).mpr hFilt)

/-- 定理：若步进算子 A 与步后算子 B 在原不动点 uStar 处交换子非零，则滤波后状态 B(uStar) 亦不再为 A 的不动点。 -/
theorem post_step_commutator_breaks_step_invariance
    (X : Type u) (G : Type v) (A : AdditiveCancelGroup G)
    (S : PostStepSplittingSpec X G A)
    (hComm : S.comm.commutator S.uStar ≠ A.zero) :
    S.comm.opA (S.comm.opB S.uStar) ≠ S.comm.opB S.uStar :=
  fun hInv =>
    let hExch : S.comm.opB (S.comm.opA S.uStar) = S.comm.opA (S.comm.opB S.uStar) :=
      Eq.trans (congrArg S.comm.opB S.step_fixed) (Eq.symm hInv)
    nonzero_commutator_breaks_operator_exchange X G A S.comm S.uStar hComm hExch

/-- 多态结构：近似非结合加法载体及其结合余项。 -/
structure ApproxNonAssocAddSpec (F : Type u) (G : Type v) (A : AdditiveCancelGroup G) where
  oplus : F → F → F
  assocGap : F → F → F → G
  assoc_iff_zero_gap : ∀ (a : F) (b : F) (c : F), oplus (oplus a b) c = oplus a (oplus b c) ↔ assocGap a b c = A.zero

private def coreClampedAdd4 (a b : Int) : Int :=
  if 4 < a + b then 4
  else if a + b < -4 then -4
  else a + b

private def coreClampedAssocGap (a b c : Int) : Int :=
  coreClampedAdd4 (coreClampedAdd4 a b) c + -(coreClampedAdd4 a (coreClampedAdd4 b c))

/-- 非空见证：ApproxNonAssocAddSpec 结构存在区间 [-4, 4] 饱和截断加法的真实非结合实例。 -/
theorem approxNonAssocAddSpec_nonempty :
    Nonempty (ApproxNonAssocAddSpec Int Int intAdditiveCancelGroup) :=
  ⟨{
    oplus := coreClampedAdd4
    assocGap := coreClampedAssocGap
    assoc_iff_zero_gap := fun a b c =>
      ⟨fun h => by dsimp [coreClampedAssocGap, intAdditiveCancelGroup]; omega,
       fun h => by dsimp [coreClampedAssocGap, intAdditiveCancelGroup] at h; omega⟩
  }⟩

/-- 定理：在近似算术载体上，当结合余项非零时，三元加法结合律失效。 -/
theorem approx_add_nonzero_gap_breaks_assoc
    (F : Type u) (G : Type v) (A : AdditiveCancelGroup G)
    (S : ApproxNonAssocAddSpec F G A) (a : F) (b : F) (c : F)
    (hGap : S.assocGap a b c ≠ A.zero) :
    S.oplus (S.oplus a b) c ≠ S.oplus a (S.oplus b c) :=
  fun hEq => hGap ((S.assoc_iff_zero_gap a b c).mp hEq)

/-- 见证：区间 [-4, 4] 饱和截断加法满足 ApproxNonAssocAddSpec，且在三元组 (3, 3, -3) 处结合余项非零、三元结合律真实破缺。 -/
theorem approx_nonassoc_clamped_witness :
    ∃ (S : ApproxNonAssocAddSpec Int Int intAdditiveCancelGroup) (a b c : Int),
      S.assocGap a b c ≠ intAdditiveCancelGroup.zero ∧
      S.oplus (S.oplus a b) c ≠ S.oplus a (S.oplus b c) :=
  let S : ApproxNonAssocAddSpec Int Int intAdditiveCancelGroup := {
    oplus := coreClampedAdd4
    assocGap := coreClampedAssocGap
    assoc_iff_zero_gap := fun a b c =>
      ⟨fun h => by dsimp [coreClampedAssocGap, intAdditiveCancelGroup]; omega,
       fun h => by dsimp [coreClampedAssocGap, intAdditiveCancelGroup] at h; omega⟩
  }
  have hGap : S.assocGap 3 3 (-3) ≠ intAdditiveCancelGroup.zero := by decide
  ⟨S, 3, 3, -3, hGap, approx_add_nonzero_gap_breaks_assoc Int Int intAdditiveCancelGroup S 3 3 (-3) hGap⟩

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

/-- 多态结构：抽象区域二元不交剖分上各子单元单光滑片边界差配对骨架（不预设内界面跳跃恒等式）。 -/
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

/-- 非空见证：PiecewiseJumpPairingSpec 结构存在满足两单元不交剖分的有限实例。 -/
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
    cellIntegral := fun _ => 0
    leftTrace := fun b => if b then 1 else 4
    rightTrace := fun b => if b then 1 else 4
    cell1_ftc := by decide
    cell2_ftc := by decide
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

/-- 定理：分片剖分上分片之和等于外边界净迹差，当且仅当内界面跳跃项为零元。 -/
theorem piecewise_pairing_equals_outer_iff_zero_jump
    (Pt : Type u) (G : Type v) (A : AdditiveCancelGroup G)
    (P : PiecewiseJumpPairingSpec Pt G A) :
    A.add (P.cellIntegral P.sub1) (P.cellIntegral P.sub2) = piecewiseOuterBdry Pt G A P ↔
      piecewiseInnerJump Pt G A P = A.zero :=
  ⟨fun hEq =>
     let hOuterEq :
         A.add (piecewiseOuterBdry Pt G A P) (piecewiseInnerJump Pt G A P) =
           piecewiseOuterBdry Pt G A P :=
       Eq.trans (Eq.symm (piecewise_telescoping_jump_identity Pt G A P).2) hEq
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

/-- 非空见证：CoerciveBridge 结构存在有限可满足实例。 -/
theorem coerciveBridge_nonempty : Nonempty (CoerciveBridge Int Int intOrderedValueDomain) :=
  ⟨{
    dom := fun x => (0 : Int) ≤ x
    phi := fun x => x * x
    err := fun x => x * x
    gap := fun v => v
    gap_mono := int_mul_one_le_mono
    err_le_gap := fun u _ => Int.le_refl (u * u)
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

/-- 多态结构：离散算子逆有界性（真实关联状态空间度量 d、参考状态 uRef 与残差度量）。 -/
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

/-- 非空见证：InverseStability 结构存在满足度量公理的有限可满足实例。 -/
theorem inverseStability_nonempty : Nonempty (InverseStability Int Int intOrderedValueDomain) :=
  ⟨{
    dom := fun x => (0 : Int) ≤ x
    dist := fun a b => if a = b then 0 else 1
    dist_metric := int_dist_metric_witness
    uRef := 0
    resNorm := fun a => if a = 0 then 0 else 1
    gain := fun v => v
    gain_zero := rfl
    gain_mono := int_mul_one_le_mono
    err_le_gain_res := fun u _ => Int.le_refl (if u = 0 then (0 : Int) else 1)
  }⟩

/-- 定理：由离散算子逆有界性与局部截断残差界共同推出离散解误差上界。 -/
theorem discrete_error_upper_bound
    (α : Type u) (V : Type v) (O : OrderedValueDomain V)
    (S : InverseStability α V O) (u : α) (resBound : V)
    (hDom : S.dom u) (hRes : O.le (S.resNorm u) resBound) :
    O.le (S.dist u S.uRef) (S.gain resBound) :=
  O.le_trans (S.dist u S.uRef) (S.gain (S.resNorm u)) (S.gain resBound)
    (S.err_le_gain_res u hDom)
    (S.gain_mono (S.resNorm u) resBound hRes)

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

/-- 非空见证：UniformFamilyConvergenceSpec 结构存在严格非零递增残差与加倍单调增益的可满足实例。 -/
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
      have hk : (0 : Int) ≤ Int.ofNat k := Int.ofNat_nonneg k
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
      (congrArg (fun t => OD.ord.le (D.neg e1) t) (Eq.symm (group_neg_unique R A (D.neg eps) eps (group_neg_add_self R A eps))))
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

/-- 定理：在非结合近似算术载体与离散逆稳定共同作用下，非零结合余项破坏结合律，且带舍入松弛的残差界仍导出受控误差上界。 -/
theorem inexact_arithmetic_perturbed_error_bound
    (F : Type w) (G : Type w) (AG : AdditiveCancelGroup G)
    (α : Type u) (V : Type v) (O : OrderedValueDomain V)
    (S : ApproxNonAssocAddSpec F G AG)
    (Stab : InverseStability α V O)
    (a : F) (b : F) (c : F) (u : α) (obsRes : V) (roundSlack : V)
    (hGap : S.assocGap a b c ≠ AG.zero)
    (hDom : Stab.dom u)
    (hPerturb : O.le (Stab.resNorm u) (O.add obsRes roundSlack)) :
    S.oplus (S.oplus a b) c ≠ S.oplus a (S.oplus b c) ∧
    O.le (Stab.dist u Stab.uRef) (Stab.gain (O.add obsRes roundSlack)) :=
  ⟨approx_add_nonzero_gap_breaks_assoc F G AG S a b c hGap,
   discrete_error_upper_bound α V O Stab u (O.add obsRes roundSlack) hDom hPerturb⟩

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

/-- 非空见证：PartitionedAdditiveBalanceHyp 结构存在含非零外源端口与内界面通量的有限可满足实例。 -/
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
    extOf := fun _ => 0
    extSupply1 := 2
    extSupply2 := -2
    ifaceFlux := 1
    bal1 := 3
    bal2 := -3
    additive := rfl
    bal1_def := rfl
    bal2_def := rfl
  }⟩

/-- 定理：合并相邻不交正体积子域时，内界面单值反对称通量精确抵消，合并净收支等于并域广延量与两子域外边界及源项端口之和（且两子域代表点严格相异，无需伽利略假设）。 -/
theorem adjacent_control_volume_flux_cancels
    (Pt : Type u) (V : Type v) (O : OrderedValueDomain V)
    (G : Type w) (A : AdditiveCancelGroup G)
    (H : PartitionedAdditiveBalanceHyp Pt V O G A) :
    H.reg1.samplePt ≠ H.reg2.samplePt ∧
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
   Eq.trans hCancel
     (Eq.trans hRearr
       (congrArg (fun t => A.add t (A.add s1 s2)) (Eq.symm H.additive)))⟩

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

/-- 定理：任意下游本构通量算子插入零外源开放通量端口后，自动继承相邻子域界面通量精确对消与并域广延量守恒。 -/
theorem open_port_flux_insertion_conserves
    (Pt : Type u) (State : Type r) (V : Type v) (O : OrderedValueDomain V)
    (G : Type w) (A : AdditiveCancelGroup G)
    (reg1 : PositiveVolumeRegion Pt V O) (reg2 : PositiveVolumeRegion Pt V O)
    (hDisj : Disjoint Pt reg1.inRegion reg2.inRegion)
    (extOf : AbstractRegion Pt → G)
    (hAdd : extOf (DisjointUnion Pt reg1.inRegion reg2.inRegion) =
      A.add (extOf reg1.inRegion) (extOf reg2.inRegion))
    (fluxPort : State → G) (u : State) :
    A.add
      (plugOpenFluxPort Pt State V O G A reg1 reg2 hDisj extOf hAdd fluxPort u).bal1
      (plugOpenFluxPort Pt State V O G A reg1 reg2 hDisj extOf hAdd fluxPort u).bal2 =
      extOf (DisjointUnion Pt reg1.inRegion reg2.inRegion) :=
  let hRes :=
    (adjacent_control_volume_flux_cancels Pt V O G A
      (plugOpenFluxPort Pt State V O G A reg1 reg2 hDisj extOf hAdd fluxPort u)).2
  Eq.trans hRes
    (Eq.trans
      (congrArg (fun t => A.add (extOf (DisjointUnion Pt reg1.inRegion reg2.inRegion)) t) (A.add_zero A.zero))
      (A.add_zero (extOf (DisjointUnion Pt reg1.inRegion reg2.inRegion))))

/-- 可选建模假设载体（时空几何层）：无源刚性平直时空背景假设（时空度规固定为平直背景且曲率算子恒为零元，与有源动态弯曲度规构成几何直接对偶互斥）。 -/
structure SourceFreeRigidFlatSpacetimeHyp
    (Metric : Type u) (G : Type w) (A : AdditiveCancelGroup G) where
  gFlat : Metric
  gActual : Metric
  curvOp : Metric → G
  rigid_flat_metric : gActual = gFlat
  flat_zero_curv : curvOp gFlat = A.zero

/-- 非空见证：SourceFreeRigidFlatSpacetimeHyp 结构存在有限可满足实例。 -/
theorem sourceFreeRigidFlatSpacetimeHyp_nonempty :
    Nonempty (SourceFreeRigidFlatSpacetimeHyp Int Int intAdditiveCancelGroup) :=
  ⟨{
    gFlat := 0
    gActual := 0
    curvOp := fun g => g
    rigid_flat_metric := rfl
    flat_zero_curv := rfl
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

/-- 可选建模假设载体：多态交换整环上的正质量伽利略平移与质量—动量—倍能量状态假设（下沉挂接无源刚性平直时空背景假设）。 -/
structure GalileanParallelAxisHyp
    (R : Type u) (D : IntegralDomain R) (O : OrderedValueDomain R) where
  flatBg : SourceFreeRigidFlatSpacetimeHyp R R (integralDomainToGroup R D)
  mass : R
  mom : R
  twoE : R
  shift : R
  momBoosted : R
  twoEBoosted : R
  zero_compat : O.zero = flatBg.curvOp flatBg.gFlat
  mass_pos : O.lt O.zero mass
  mom_shift_law : momBoosted = D.add mom (D.mul mass shift)
  energy_shift_law : twoEBoosted = D.add (D.add twoE (D.mul (D.add mom mom) shift)) (D.mul mass (D.mul shift shift))

/-- 非空见证：GalileanParallelAxisHyp 结构存在有限可满足实例。 -/
theorem galileanParallelAxisHyp_nonempty :
    Nonempty (GalileanParallelAxisHyp Int intIntegralDomain intOrderedValueDomain) :=
  ⟨{
    flatBg := {
      gFlat := 0
      gActual := 0
      curvOp := fun g => g
      rigid_flat_metric := rfl
      flat_zero_curv := rfl
    }
    mass := 2
    mom := 3
    twoE := 5
    shift := 1
    momBoosted := 5
    twoEBoosted := 13
    zero_compat := rfl
    mass_pos := by decide
    mom_shift_law := by decide
    energy_shift_law := by decide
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

/-- 定理：在挂接无源刚性平直时空背景的伽利略平移假设下，背景曲率为零、质量在整环意义下非零，且缩放内能 I = M*(2E) - Q^2 严格保持不变。 -/
theorem galilean_scaled_internal_energy_invariant
    (R : Type u) (D : IntegralDomain R) (O : OrderedValueDomain R)
    (H : GalileanParallelAxisHyp R D O) :
    H.flatBg.curvOp H.flatBg.gActual = D.zero ∧
    H.mass ≠ D.zero ∧
    scaledInternalEnergy R D H.mass H.momBoosted H.twoEBoosted =
      scaledInternalEnergy R D H.mass H.mom H.twoE :=
  ⟨(source_free_rigid_flat_spacetime_zero_curvature R R (integralDomainToGroup R D) H.flatBg).2,
   ⟨fun hM0 =>
      O.lt_not_le O.zero O.zero
        (Eq.mp (congrArg (fun t => O.lt O.zero t) (Eq.trans hM0 (Eq.symm (Eq.trans H.zero_compat H.flatBg.flat_zero_curv)))) H.mass_pos)
        (O.le_refl O.zero),
    Eq.trans
      (congrArg (fun x => scaledInternalEnergy R D H.mass x H.twoEBoosted) H.mom_shift_law)
      (Eq.trans
        (congrArg (fun y => scaledInternalEnergy R D H.mass (D.add H.mom (D.mul H.mass H.shift)) y) H.energy_shift_law)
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


/-- 可选建模假设载体：半正定耗散输运算子符号假设（兼容各向同性/张量黏性、热传导与电阻率）。 -/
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

/-- 定理：在可逆零耗散分支（区域内局部耗散率恒为零元）下，半正定输运假设退化为任意有限节点列表积分耗散精确等于零元（覆盖无黏可逆流动与超弹性可逆固体）。 -/
theorem reversible_transport_zero_integrated_dissipation
    (Pt : Type u) (V : Type v) (O : OrderedValueDomain V)
    (H : SemidefiniteTransportHyp Pt V O)
    (hRev : ∀ (p : Pt), H.region.inRegion p → H.dissRate p = O.zero)
    (pts : List Pt) (hPts : ∀ (p : Pt), List.Mem p pts → H.region.inRegion p) :
    sumList V O (List.map H.dissRate pts) = O.zero :=
  zero_on_region_list_sum_zero Pt Pt V O H.region.inRegion (fun _ p => H.dissRate p) (fun p => p) hRev pts hPts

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

/-- 可选建模假设载体：正面可测凸数学熵对与耗散不等式假设。 -/
structure ConvexEntropyDissipationHyp
    (X : Type u) (V : Type v) (O : OrderedValueDomain V) where
  convexEntropy : ConnectedConvexSpec X V O
  u0 : X
  u1 : X
  u0_adm : convexEntropy.inDom u0
  u1_adm : convexEntropy.inDom u1
  step_dissip : O.le (convexEntropy.phi u1) (convexEntropy.phi u0)

/-- 非空见证：ConvexEntropyDissipationHyp 结构存在满足对角归一化凸熵的实例。 -/
theorem convexEntropyDissipationHyp_nonempty :
    Nonempty (ConvexEntropyDissipationHyp Int Int intOrderedValueDomain) :=
  ⟨{
    convexEntropy := {
      inDom := fun x => (0 : Int) ≤ x
      mix := fun x y => if x ≤ y then x else y
      phi := fun x => x
      avgPhi := fun x y => if x ≤ y then y else x
      dom_convex := fun x y hx hy => by by_cases h : x ≤ y <;> simp [h, hx, hy]
      mix_diag := fun x _ => by simp
      avg_diag := fun x _ => by simp
      jensen := fun x y _ _ => by
        by_cases h : x ≤ y
        · simp [h]
        · have hyx : y ≤ x := Int.le_of_lt (Int.lt_of_not_ge h)
          simp [h, hyx]
    }
    u0 := 2
    u1 := 1
    u0_adm := by decide
    u1_adm := by decide
    step_dissip := by decide
  }⟩

/-- 定理：凸数学熵耗散假设推出新状态处于初值熵泛函子水平集且两点凸组合熵受均值控制。 -/
theorem convex_entropy_step_dissipates
    (X : Type u) (V : Type v) (O : OrderedValueDomain V)
    (H : ConvexEntropyDissipationHyp X V O) :
    SublevelStep X V O H.convexEntropy.inDom H.convexEntropy.phi H.u1 H.u0 ∧
    O.le (H.convexEntropy.phi (H.convexEntropy.mix H.u0 H.u1)) (H.convexEntropy.avgPhi H.u0 H.u1) :=
  ⟨⟨H.u0_adm, ⟨H.u1_adm, H.step_dissip⟩⟩,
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
  ⟨open_port_flux_insertion_conserves Pt X V O G A reg1 reg2 hDisj extOf hAdd fluxLaw hEnt.u1,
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

/-- 非空见证：GuardedRegimeReductionHyp 结构存在有限可满足实例。 -/
theorem guardedRegimeReductionHyp_nonempty :
    Nonempty (GuardedRegimeReductionHyp Bool Int Int Int intOrderedValueDomain) :=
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
    parentBalance := fun b => b = true ∨ b = false
    regimeGuard := fun b => b = true
    reducedEq := fun b => b = true ∨ b = false
    guardOp := fun f p => f p
    stateField := fun b _ => if b then 0 else 1
    guard_zero_on_region := fun s hs _ _ => by cases hs; rfl
    sound_under_guard := fun _ hP _ => hP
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

/-- 有限反例：受限定约化子模型的派生方程成立不反推真实母系统满足约化限定条件（阻断以约化方程残差归零循环反证约化假设成立）。 -/
theorem reduced_equation_not_proves_regime_guard_witness :
    ∃ (H : GuardedRegimeReductionHyp Bool Int Int Int intOrderedValueDomain) (s : Bool),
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
    parentBalance := fun b => b = true ∨ b = false
    regimeGuard := fun b => b = true
    reducedEq := fun b => b = true ∨ b = false
    guardOp := fun f p => f p
    stateField := fun b _ => if b then 0 else 1
    guard_zero_on_region := fun s hs _ _ => by cases hs; rfl
    sound_under_guard := fun _ hP _ => hP
  },
   false,
   ⟨Or.inr rfl, ⟨Or.inr rfl, ⟨by decide, by decide⟩⟩⟩⟩

-- =====================================================================
-- 晚绑定求积载体、只读观测通道、C0 连续错开参考空间、受控消融与全生命周期成本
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

/-- 结构：零状态写回的只读观测旁路（单步演化与诊断读出严格解耦，观测频次不改写本体演化轨迹）。 -/
structure ReadOnlyObservationChannel (State : Type u) (Obs : Type v) where
  evolve : State → State
  observe : State → Obs
  stepWithDiag : Bool → State → State × Option Obs
  zero_feedback :
    ∀ (emit : Bool) (s : State),
      (stepWithDiag emit s).1 = evolve s ∧
      (emit = true → (stepWithDiag emit s).2 = some (observe (evolve s)))

/-- 非空见证：ReadOnlyObservationChannel 结构存在有限可满足实例。 -/
theorem readOnlyObservationChannel_nonempty :
    Nonempty (ReadOnlyObservationChannel Int Int) :=
  ⟨{
    evolve := fun s => s + 1
    observe := fun s => s
    stepWithDiag := fun emit s => (s + 1, if emit then some (s + 1) else none)
    zero_feedback := fun emit s =>
      ⟨rfl, fun hEmit => by cases hEmit; rfl⟩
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

/-- 定理：只读零回灌观测旁路在任意诊断输出时刻表下，终态严格等于同等步数的无诊断本体演化（轨迹与诊断频次完全无关）。 -/
theorem readonly_schedule_trajectory_invariance
    (State : Type u) (Obs : Type v) (Ch : ReadOnlyObservationChannel State Obs) :
    ∀ (sched : List Bool) (s0 : State),
      runDiagnosticSchedule State Obs Ch sched s0 =
        iterateEvolution State Ch.evolve sched.length s0
  | [], _ => rfl
  | emit :: rest, s0 =>
    Eq.trans
      (congrArg (fun st => runDiagnosticSchedule State Obs Ch rest st) (Ch.zero_feedback emit s0).1)
      (readonly_schedule_trajectory_invariance State Obs Ch rest (Ch.evolve s0))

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

private theorem bool_ablation_sound
    (u : Bool) (a : Bool) (hu : u = true) (ha : ∀ (_ : Bool), a = true) :
    and u a = true :=
  Eq.trans (congrArg (fun x => and x a) hu)
    (Eq.trans (congrArg (fun y => and true y) (ha true)) rfl)

/-- 非空见证：HolisticAblationBundle 结构存在有限可满足实例。 -/
theorem holisticAblationBundle_nonempty :
    Nonempty (HolisticAblationBundle Bool Bool Bool Bool) :=
  ⟨{
    hypValid := fun u => u = true
    auxValid := fun _ a => a = true
    predict := fun u a => and u a
    observed := true
    compatible := fun p o => p = o
    sound := bool_ablation_sound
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

/-- 结构：非空标定集与非空独立确认集严格分离（直接引用 上游 Disjoint）。 -/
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

/-- 定理：标定与确认分离准则保证任何确认样本均不属于标定集。 -/
theorem validation_sample_not_in_calibration
    (S : Type u) (Sep : CalibrationValidationSeparation S) (x : S) (hVal : Sep.valSet x) :
    ¬ Sep.calSet x :=
  fun hCal => Sep.strictly_disjoint x hCal hVal

/-- 结构：同度量标准强基线对称比较规范（相同非空任务集、相同误差达标标准）。 -/
structure SymmetricBaselineSpec (Task : Type u) where
  qualNew : Task → Prop
  qualBase : Task → Prop
  base_nonempty : Satisfiable Task qualBase
  covers_base : Subset Task qualBase qualNew

/-- 非空见证：SymmetricBaselineSpec 结构存在有限可满足实例。 -/
theorem symmetricBaselineSpec_nonempty :
    Nonempty (SymmetricBaselineSpec Bool) :=
  ⟨{
    qualNew := fun b => b = true
    qualBase := fun b => b = true
    base_nonempty := ⟨true, rfl⟩
    covers_base := fun _ h => h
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

/-- 非空见证：AmortizedLifecycleCostSpec 结构存在有限可满足实例。 -/
theorem amortizedLifecycleCostSpec_nonempty :
    Nonempty (AmortizedLifecycleCostSpec Bool Int intOrderedValueDomain) :=
  ⟨{
    baseline := {
      qualNew := fun b => b = true
      qualBase := fun b => b = true
      base_nonempty := ⟨true, rfl⟩
      covers_base := fun _ h => h
    }
    queries := [true, true]
    queries_nonempty := fun h => nomatch h
    queries_in_base := fun q hq => by
      cases hq with
      | head => rfl
      | tail _ h2 =>
        cases h2 with
        | head => rfl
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
    fun q hq => ⟨validation_sample_not_in_calibration Task Sep q (hHeldOut q hq), hCost.2.1 q hq⟩
  let hEx : ∃ (q : Task), List.Mem q C.queries ∧ ¬ Sep.calSet q ∧ C.baseline.qualNew q :=
    match hCost.1 with
    | ⟨q0, hq0, _⟩ => ⟨q0, hq0, hAll q0 hq0⟩
  ⟨hEx,
   ⟨hAll,
    ⟨hCost.2.2.1, ⟨hCost.2.2.2.1, hCost.2.2.2.2⟩⟩⟩⟩

/-- 终端综合定理：通过任务状态映射与演化终态达标等价关系，将只读零回灌观测通道直接耦合到留出确认查询列表，同步导出存在且全部确认查询在任意诊断时刻表下终态不变、观测终态满足状态层达标谓词、零标定泄漏、新方法达标及全周期摊销成本上界。 -/
theorem readonly_heldout_amortized_qualification
    (State : Type u) (Obs : Type v) (Task : Type w) (V : Type r) (O : OrderedValueDomain V)
    (Ch : ReadOnlyObservationChannel State Obs)
    (taskState : Task → State)
    (sched : List Bool)
    (Sep : CalibrationValidationSeparation Task)
    (C : AmortizedLifecycleCostSpec Task V O)
    (taskQual : State → Prop)
    (hHeldOut : ∀ (q : Task), List.Mem q C.queries → Sep.valSet q)
    (hQualEvolve : ∀ (q : Task), C.baseline.qualNew q ↔ taskQual (iterateEvolution State Ch.evolve sched.length (taskState q))) :
    (∃ (q : Task), List.Mem q C.queries ∧
      runDiagnosticSchedule State Obs Ch sched (taskState q) =
        iterateEvolution State Ch.evolve sched.length (taskState q) ∧
      taskQual (runDiagnosticSchedule State Obs Ch sched (taskState q)) ∧
      ¬ Sep.calSet q ∧ C.baseline.qualNew q) ∧
    (∀ (q : Task), List.Mem q C.queries →
      runDiagnosticSchedule State Obs Ch sched (taskState q) =
        iterateEvolution State Ch.evolve sched.length (taskState q) ∧
      taskQual (runDiagnosticSchedule State Obs Ch sched (taskState q)) ∧
      ¬ Sep.calSet q ∧ C.baseline.qualNew q) ∧
    O.le (sumList V O C.offlineCosts) (sumList V O (List.map C.baseCost C.queries)) ∧
    O.le (sumList V O (List.map C.onlineCost C.queries)) (sumList V O (List.map C.baseCost C.queries)) ∧
    (∀ (c : V), List.Mem c C.offlineCosts → O.le c (sumList V O (List.map C.baseCost C.queries))) :=
  let hQual := leakage_free_amortized_qualification Task V O Sep C hHeldOut
  let hAll : ∀ (q : Task), List.Mem q C.queries →
      runDiagnosticSchedule State Obs Ch sched (taskState q) =
        iterateEvolution State Ch.evolve sched.length (taskState q) ∧
      taskQual (runDiagnosticSchedule State Obs Ch sched (taskState q)) ∧
      ¬ Sep.calSet q ∧ C.baseline.qualNew q :=
    fun q hq =>
      let hqRes := hQual.2.1 q hq
      let hTraj : runDiagnosticSchedule State Obs Ch sched (taskState q) =
          iterateEvolution State Ch.evolve sched.length (taskState q) :=
        readonly_schedule_trajectory_invariance State Obs Ch sched (taskState q)
      let hObsQual : taskQual (runDiagnosticSchedule State Obs Ch sched (taskState q)) :=
        Eq.mp (congrArg taskQual (Eq.symm hTraj)) ((hQualEvolve q).mp hqRes.2)
      ⟨hTraj, ⟨hObsQual, hqRes⟩⟩
  let hEx : ∃ (q : Task), List.Mem q C.queries ∧
      runDiagnosticSchedule State Obs Ch sched (taskState q) =
        iterateEvolution State Ch.evolve sched.length (taskState q) ∧
      taskQual (runDiagnosticSchedule State Obs Ch sched (taskState q)) ∧
      ¬ Sep.calSet q ∧ C.baseline.qualNew q :=
    match hQual.1 with
    | ⟨q0, hq0, _⟩ => ⟨q0, hq0, hAll q0 hq0⟩
  ⟨hEx,
   ⟨hAll,
    ⟨hQual.2.2.1, ⟨hQual.2.2.2.1, hQual.2.2.2.2⟩⟩⟩⟩

-- =====================================================================
-- 第一性原理跨学科扩展：微分几何度规张量与泛函赋距空间分离、广义相对论与量子力学公设、
-- 跨体系未闭合边界、广义非线性规划下界证书、连续 DAE/PDE 与混沌正李雅普诺夫跨尺度放大、
-- 整数格点精确超累加、晚绑定求积载体、C0 连续错开参考函数空间同残差投影对照及未测系统偏差
-- =====================================================================

private theorem group_neg_neg (G : Type u) (A : AdditiveCancelGroup G) (x : G) :
    A.neg (A.neg x) = x :=
  Eq.symm (group_neg_unique G A (A.neg x) x (group_neg_add_self G A x))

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

/-- 微分几何多态结构：切空间上的对称双线性度规张量（不预设正定性，与泛函赋距空间 IsMetric 严格分离）。 -/
structure BilinearMetricTensorSpec (V : Type u) (Val : Type v) (A : AdditiveCancelGroup Val) where
  zeroVec : V
  pair : V → V → Val
  pair_symm : ∀ (x : V) (y : V), pair x y = pair y x
  pair_zero_left : ∀ (y : V), pair zeroVec y = A.zero

/-- 非空见证：BilinearMetricTensorSpec 在二维整数闵可夫斯基不定号度规上存在可满足实例。 -/
theorem bilinearMetricTensorSpec_nonempty :
    Nonempty (BilinearMetricTensorSpec (Int × Int) Int intAdditiveCancelGroup) :=
  ⟨{
    zeroVec := (0, 0)
    pair := fun u w => u.2 * w.2 + -(u.1 * w.1)
    pair_symm := fun u w => by
      have h1 : u.2 * w.2 = w.2 * u.2 := Int.mul_comm u.2 w.2
      have h2 : u.1 * w.1 = w.1 * u.1 := Int.mul_comm u.1 w.1
      rw [h1, h2]
    pair_zero_left := fun w => by
      dsimp [intAdditiveCancelGroup]
      simp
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

/-- 量子力学可选建模假设：非对易算子对上，对非本征态执行投影测量产生非零状态反作用并破坏与演化算子的可交换性。 -/
structure QuantumProjectiveBackactionHyp (State : Type u) (G : Type v) (A : AdditiveCancelGroup G) where
  comm : OperatorCommutatorSpec State G A
  psi : State
  noncomm_at_psi : comm.commutator psi ≠ A.zero
  backaction_disturbs : comm.opB psi ≠ psi

/-- 非空见证：QuantumProjectiveBackactionHyp 存在有限可满足实例。 -/
theorem quantumProjectiveBackactionHyp_nonempty :
    Nonempty (QuantumProjectiveBackactionHyp Int Int intAdditiveCancelGroup) :=
  ⟨{
    comm := {
      opA := fun x => x + 1
      opB := fun x => 2 * x
      stateDiff := fun x y => x + -y
      diff_zero_iff := fun x y => by dsimp [intAdditiveCancelGroup]; omega
      commutator := fun x => (2 * (x + 1)) + -(2 * x + 1)
      comm_def := fun _ => rfl
    }
    psi := 1
    noncomm_at_psi := by decide
    backaction_disturbs := by decide
  }⟩

/-- 条件定理：量子非对易投影测量反作用使先演化后测量与先测量后演化终态不等，且观测态偏离原态。 -/
theorem quantum_projective_backaction_alters_trajectory
    (State : Type u) (G : Type v) (A : AdditiveCancelGroup G)
    (Q : QuantumProjectiveBackactionHyp State G A) :
    Q.comm.opB (Q.comm.opA Q.psi) ≠ Q.comm.opA (Q.comm.opB Q.psi) ∧ Q.comm.opB Q.psi ≠ Q.psi :=
  ⟨nonzero_commutator_breaks_operator_exchange State G A Q.comm Q.psi Q.noncomm_at_psi,
   Q.backaction_disturbs⟩

/-- 经典零反作用只读观测可选建模假设：将零回灌只读通道封装为显式通道前提（与量子投影测量反作用在同一通道上互斥）。 -/
structure ReadOnlyZeroBackactionHyp (State : Type u) (Obs : Type v) where
  channel : ReadOnlyObservationChannel State Obs
  s0 : State
  init_state_preserved : (channel.stepWithDiag true s0).1 = channel.evolve s0

/-- 非空见证：ReadOnlyZeroBackactionHyp 存在有限可满足实例。 -/
theorem readOnlyZeroBackactionHyp_nonempty :
    Nonempty (ReadOnlyZeroBackactionHyp Int Int) :=
  ⟨{
    channel := {
      evolve := fun s => s + 1
      observe := fun s => s
      stepWithDiag := fun emit s => (s + 1, if emit then some (s + 1) else none)
      zero_feedback := fun emit s =>
        ⟨rfl, fun hEmit => by cases hEmit; rfl⟩
    }
    s0 := 0
    init_state_preserved := rfl
  }⟩

/-- 条件定理：在零反作用只读观测假设下，插入观测不改变单步及任意时刻表演化轨迹。 -/
theorem readonly_zero_backaction_preserves_schedule
    (State : Type u) (Obs : Type v)
    (H : ReadOnlyZeroBackactionHyp State Obs) (sched : List Bool) :
    (H.channel.stepWithDiag true H.s0).1 = H.channel.evolve H.s0 ∧
    runDiagnosticSchedule State Obs H.channel sched H.s0 =
      iterateEvolution State H.channel.evolve sched.length H.s0 :=
  ⟨H.init_state_preserved,
   readonly_schedule_trajectory_invariance State Obs H.channel sched H.s0⟩

/-- 逻辑定理：跨体系未闭合统一边界开放性——若上游理论同时容纳令联合谓词为真与为假的两个模型，则该联合谓词处于语义待定开放状态。 -/
theorem cross_regime_unification_open_undetermined
    (M : Type u) (T : Theory M) (P : Predicate M)
    (mPos : M) (mNeg : M)
    (hPosT : T mPos) (hPosP : P mPos)
    (hNegT : T mNeg) (hNegNotP : ¬ P mNeg) :
    SemanticallyUndetermined M T P :=
  ⟨fun hEnt => hNegNotP (hEnt mNeg hNegT),
   fun hRef => hRef mPos hPosT hPosP⟩

/-- 参数流形与广义非线性规划结构：耦合可行子集包含于松弛超集（Subset inDom inRelax），以松弛超集上经核验的全局下界证书 l ≤ f(x) 经论域反变控制可行最优性间隙。 -/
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

/-- 定理：乘积可行域单坐标截面冻结仅构成真子集包含，截面最优解既支配同截面其他候选，又与全局下界证书共同夹逼联合最优值 l ≤ f(zJointStar) ≤ f(xSlice, yFixed) ≤ f(xCand, yFixed)（不反推达到联合最优）。 -/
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
      Eq.symm (group_neg_unique R A (D.neg (g xAct)) (g xAct) (group_neg_add_self R A (g xAct)))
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

/-- 定理：连续 DAE/PDE 系统在存在相异零演化残差且零代数约束的解分支时，未附加适定性或逆稳定前提前的单解唯一性处于语义待定开放态。 -/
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

/-- 混沌与跨尺度非线性动力学可选建模假设：正李雅普诺夫拉伸下，正初始扰动的逐步增量不低于正裕量，并在给定视界步数内达到宏观特征阈值。 -/
structure PositiveLyapunovCrossScaleHyp (V : Type u) (O : OrderedValueDomain V) where
  errAt : Nat → V
  stepMargin : V
  macroThreshold : V
  horizonSteps : Nat
  margin_pos : O.lt O.zero stepMargin
  init_pos : O.lt O.zero (errAt 0)
  step_growth : ∀ (k : Nat), O.le (O.add (errAt k) stepMargin) (errAt (k + 1))
  reaches_macro : O.le macroThreshold (errAt horizonSteps)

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
    reaches_macro := by decide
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

/-- 条件定理：在正李雅普诺夫跨尺度拉伸假设下，正初始扰动在给定视界内达到宏观阈值，且视界末误差不低于初始扰动。 -/
theorem positive_lyapunov_micro_perturbation_reaches_macro
    (V : Type u) (O : OrderedValueDomain V)
    (H : PositiveLyapunovCrossScaleHyp V O) :
    O.lt O.zero (H.errAt 0) ∧
    O.le (H.errAt 0) (H.errAt H.horizonSteps) ∧
    O.le H.macroThreshold (H.errAt H.horizonSteps) :=
  ⟨H.init_pos,
   ⟨positive_lyapunov_step_inc V O H H.horizonSteps,
    H.reaches_macro⟩⟩

/-- 与混沌正指数放大互斥的可选稳定建模假设：全域无限时间步一致收缩不放大。 -/
structure GlobalUnboundedContractionHyp (V : Type u) (O : OrderedValueDomain V) where
  errAt : Nat → V
  step_noninc : ∀ (k : Nat), O.le (errAt (k + 1)) (errAt k)

/-- 非空见证：GlobalUnboundedContractionHyp 存在有限可满足实例。 -/
theorem globalUnboundedContractionHyp_nonempty :
    Nonempty (GlobalUnboundedContractionHyp Int intOrderedValueDomain) :=
  ⟨{
    errAt := fun _ => 0
    step_noninc := fun _ => Int.le_refl 0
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

/-- 非空见证：PositiveQuadratureCarrierHyp 存在有限单节点正权求积实例。 -/
theorem positiveQuadratureCarrierHyp_nonempty :
    Nonempty (PositiveQuadratureCarrierHyp Int Int intOrderedValueDomain) :=
  ⟨{
    region := fun x => x = 0
    nodes := [0]
    weight := fun _ => 1
    nodes_nonempty := fun h => nomatch h
    nodes_in_region := fun p hp => by
      cases hp with
      | head => rfl
      | tail _ h2 => cases h2
    weights_pos := fun p hp => by
      cases hp with
      | head => decide
      | tail _ h2 => cases h2
  }⟩

/-- 条件定理：正权离散求积载体保证至少存在域内正权求积点且全节点求积总测度非负。 -/
theorem positive_quadrature_carrier_total_measure_nonneg
    (Pt : Type u) (V : Type v) (O : OrderedValueDomain V)
    (Q : PositiveQuadratureCarrierHyp Pt V O) :
    (∃ (p : Pt), List.Mem p Q.nodes ∧ Q.region p ∧ O.lt O.zero (Q.weight p)) ∧
    O.le O.zero (sumList V O (List.map Q.weight Q.nodes)) :=
  let hEx : ∃ (p : Pt), List.Mem p Q.nodes ∧ Q.region p ∧ O.lt O.zero (Q.weight p) :=
    match list_head_mem_of_ne_nil Pt Q.nodes Q.nodes_nonempty with
    | ⟨p0, hp0⟩ => ⟨p0, ⟨hp0, ⟨Q.nodes_in_region p0 hp0, Q.weights_pos p0 hp0⟩⟩⟩
  let hNonneg : ∀ (p : Pt), List.Mem p Q.nodes → O.le O.zero (Q.weight p) :=
    fun p hp => O.le_of_lt O.zero (Q.weight p) (Q.weights_pos p hp)
  ⟨hEx, sumList_nonneg V O (List.map Q.weight Q.nodes) (list_map_mem_nonneg Pt V O Q.weight Q.nodes hNonneg)⟩

/-- C0 连续错开参考函数空间同残差投影对照结构：参考解满足界面零跃度单值连续（工程单值可测与宏观可分辨特征）且逐单元纯通量积分守恒残差受底标 Δ 控制。 -/
structure StaggeredC0ProjectedReferenceSpec
    (G : Type u) (A : AdditiveCancelGroup G) (V : Type v) (O : OrderedValueDomain V) where
  refLeft : G
  refRight : G
  uRef : G
  refResidual : V
  deltaFloor : V
  c0_single_valued : refLeft = uRef ∧ refRight = uRef
  ref_conserv_bound : O.le refResidual deltaFloor

/-- 非空见证：StaggeredC0ProjectedReferenceSpec 存在整数可满足实例。 -/
theorem staggeredC0ProjectedReferenceSpec_nonempty :
    Nonempty (StaggeredC0ProjectedReferenceSpec Int intAdditiveCancelGroup Int intOrderedValueDomain) :=
  ⟨{
    refLeft := 5
    refRight := 5
    uRef := 5
    refResidual := 0
    deltaFloor := 1
    c0_single_valued := ⟨rfl, rfl⟩
    ref_conserv_bound := by decide
  }⟩

/-- 纯代数定理：同离散空间自身对照使界面双侧差恒为零元，即使原间断分片解存在非零界面跃度也完全无法由自比暴露。 -/
theorem same_space_self_reference_blind_to_jump
    (G : Type u) (A : AdditiveCancelGroup G) (uPlus : G) (uMinus : G)
    (hJump : A.add uPlus (A.neg uMinus) ≠ A.zero) :
    A.add uPlus (A.neg uPlus) = A.zero ∧
    A.add uMinus (A.neg uMinus) = A.zero ∧
    A.add uPlus (A.neg uMinus) ≠ A.zero :=
  ⟨A.add_neg uPlus, ⟨A.add_neg uMinus, hJump⟩⟩

/-- 定理：C0 连续错开参考空间同残差投影对照——参考解单值零跃度且受残差底标 Δ 控制，迫使任意非零界面跳变在跨空间可测偏差中显形，并给出无需未知连续精确解的精确代数分解 τ_l = (u_l - u_L) - d_L。 -/
theorem staggered_c0_reference_exposes_jump_and_decomposes_finest_shift
    (G : Type u) (A : AdditiveCancelGroup G) (V : Type v) (O : OrderedValueDomain V)
    (R : StaggeredC0ProjectedReferenceSpec G A V O)
    (uLevel : G) (uFinest : G) (uPlus : G) (uMinus : G)
    (hJump : A.add uPlus (A.neg uMinus) ≠ A.zero) :
    A.add R.refLeft (A.neg R.refRight) = A.zero ∧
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
  ⟨hRefZeroJump, ⟨R.ref_conserv_bound, ⟨hExposes, hDecomp⟩⟩⟩

/-- 有限反例见证：相对 C0 同残差投影参考解偏差为零（τ = u_h - u_ref = 0），在不附加连续解唯一性与一致逆稳定前提时仍不等同于相对连续精确解之差为零。 -/
theorem c0_projected_discrepancy_not_equates_unknowable_true_error_witness :
    ∃ (uSolver uRef uTrue : Int),
      uSolver + -uRef = 0 ∧ uSolver + -uTrue ≠ 0 :=
  ⟨1, 1, 0, ⟨by decide, by decide⟩⟩

/-- 统计置信边界结构：存在未测确定性系统偏差且其幅值严格超过标称统计置信半宽的评测模型。 -/
structure UnmeasuredBiasConfidenceEscapeSpec (V : Type u) (O : OrderedValueDomain V) where
  qTrue : V
  qEst : V
  halfWidth : V
  ciUpper : V
  ci_upper_def : ciUpper = O.add qEst halfWidth
  bias_exceeds_ci : O.lt ciUpper qTrue

/-- 非空见证：UnmeasuredBiasConfidenceEscapeSpec 存在有限可满足实例。 -/
theorem unmeasuredBiasConfidenceEscapeSpec_nonempty :
    Nonempty (UnmeasuredBiasConfidenceEscapeSpec Int intOrderedValueDomain) :=
  ⟨{
    qTrue := 10
    qEst := 0
    halfWidth := 2
    ciUpper := 2
    ci_upper_def := rfl
    bias_exceeds_ci := by decide
  }⟩

/-- 定理：未测确定性系统偏差超出标称统计置信半宽时，真实目标值严格逸出标称统计置信上界。 -/
theorem unmeasured_bias_exceeding_halfwidth_escapes_confidence_interval
    (V : Type u) (O : OrderedValueDomain V)
    (B : UnmeasuredBiasConfidenceEscapeSpec V O) :
    ¬ O.le B.qTrue (O.add B.qEst B.halfWidth) :=
  fun hIn =>
    let hLeUpper : O.le B.qTrue B.ciUpper :=
      Eq.mp (congrArg (fun t => O.le B.qTrue t) (Eq.symm B.ci_upper_def)) hIn
    O.lt_not_le B.ciUpper B.qTrue B.bias_exceeds_ci hLeUpper

-- =====================================================================
-- 十三扇区高维数学基础扩展：局部预层重叠粘合与莱布尼茨导子、外微分幂零与广义斯托克斯配对、
-- 参数形变非退化边界拓扑度不变性、黎曼正定度规零锥排除、可加测度、滤子鞅塔律期望守恒、
-- 光滑零二次变差与布朗正二次变差路径假设（及伊藤二阶漂移修正）、有限路径扩散反演待定及高维汇合定理
-- =====================================================================

/-- 局部预层重叠粘合结构：刻画两个局部截面在重叠区限制一致时的唯一全局粘合（统摄坐标卡粘合与 C0 单值连续）。 -/
structure PresheafOverlapGluingSpec (Sec : Type u) (Ov : Type v) where
  s1 : Sec
  s2 : Sec
  restrict1 : Sec → Ov
  restrict2 : Sec → Ov
  glue : Sec → Sec → Sec
  glue_left : ∀ (a : Sec) (b : Sec), restrict1 a = restrict2 b → restrict1 (glue a b) = restrict1 a
  glue_right : ∀ (a : Sec) (b : Sec), restrict1 a = restrict2 b → restrict2 (glue a b) = restrict2 b
  glue_unique :
    ∀ (g1 : Sec) (g2 : Sec),
      restrict1 g1 = restrict1 s1 → restrict2 g1 = restrict2 s2 →
      restrict1 g2 = restrict1 s1 → restrict2 g2 = restrict2 s2 →
      g1 = g2

/-- 非空见证：PresheafOverlapGluingSpec 存在整数恒等限制可满足实例。 -/
theorem presheafOverlapGluingSpec_nonempty :
    Nonempty (PresheafOverlapGluingSpec Int Int) :=
  ⟨{
    s1 := 3
    s2 := 3
    restrict1 := fun x => x
    restrict2 := fun x => x
    glue := fun a _ => a
    glue_left := fun _ _ _ => rfl
    glue_right := fun _ _ h => h
    glue_unique := fun _ _ h1 _ h2 _ => Eq.trans h1 (Eq.symm h2)
  }⟩

/-- 定理：局部预层两截面在重叠区限制相等时，粘合截面在两侧精确还原局部限制，且任意满足双侧限制的全局截面唯一等于该粘合截面。 -/
theorem presheaf_overlap_agreement_glues_unique_global_section
    (Sec : Type u) (Ov : Type v)
    (P : PresheafOverlapGluingSpec Sec Ov)
    (hAgree : P.restrict1 P.s1 = P.restrict2 P.s2) :
    P.restrict1 (P.glue P.s1 P.s2) = P.restrict1 P.s1 ∧
    P.restrict2 (P.glue P.s1 P.s2) = P.restrict2 P.s2 ∧
    (∀ (g : Sec), P.restrict1 g = P.restrict1 P.s1 → P.restrict2 g = P.restrict2 P.s2 → g = P.glue P.s1 P.s2) :=
  let hL : P.restrict1 (P.glue P.s1 P.s2) = P.restrict1 P.s1 := P.glue_left P.s1 P.s2 hAgree
  let hR : P.restrict2 (P.glue P.s1 P.s2) = P.restrict2 P.s2 := P.glue_right P.s1 P.s2 hAgree
  ⟨hL, ⟨hR, fun g hg1 hg2 => P.glue_unique g (P.glue P.s1 P.s2) hg1 hg2 hL hR⟩⟩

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

/-- 非空见证：ExteriorStokesDualitySpec 存在零外微分与零配对有限实例。 -/
theorem exteriorStokesDualitySpec_nonempty :
    Nonempty (ExteriorStokesDualitySpec Int Int Int Int Int Int intAdditiveCancelGroup) :=
  ⟨{
    d0 := fun _ => 0
    d1 := fun _ => 0
    zeroForm2 := 0
    bdry2 := fun _ => 0
    pair1 := fun _ _ => 0
    pair2 := fun _ _ => 0
    d_nilpotent := fun _ => rfl
    pair2_zero := fun _ => rfl
    stokes_duality := fun _ _ => rfl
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

/-- 非空见证：ContinuousDeformationDegreeSpec 在连通整数区间 [0, 2] 上存在三点传递可满足实例。 -/
theorem continuousDeformationDegreeSpec_nonempty :
    Nonempty (ContinuousDeformationDegreeSpec Int Int) :=
  ⟨{
    pStart := 0
    pMid := 1
    pEnd := 2
    inPath := fun p => (0 : Int) ≤ p ∧ p ≤ 2
    noBdryZero := fun p => p ≠ -1
    degreeOf := fun _ => 1
    nodes_in_path := ⟨⟨by decide, by decide⟩, ⟨⟨by decide, by decide⟩, ⟨by decide, by decide⟩⟩⟩
    step1_local_invariance := fun _ _ => rfl
    step2_local_invariance := fun _ _ => rfl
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
      pair := fun x y => x * y
      pair_symm := fun x y => Int.mul_comm x y
      pair_zero_left := fun y => by
        dsimp [intAdditiveCancelGroup]
        simp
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

/-- 非空见证：AdditiveMeasureSpaceSpec 存在零测度有限可满足实例。 -/
theorem additiveMeasureSpaceSpec_nonempty :
    Nonempty (AdditiveMeasureSpaceSpec Int Int intOrderedValueDomain) :=
  ⟨{
    meas := fun _ => 0
    empty_zero := rfl
    nonneg := fun _ => Int.le_refl 0
    disjoint_add := fun _ _ _ => rfl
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

/-- 单调滤子与鞅塔律结构：以单调信息流与条件期望塔律刻画随机过程的因果可知边界与多步无偏期望守恒。 -/
structure FilteredMartingaleSpec (Info : Type u) (G : Type v) (A : AdditiveCancelGroup G) where
  info0 : Info
  info1 : Info
  filtrationLe : Info → Info → Prop
  exp0 : G → G
  condExp1 : G → G
  m0 : G
  m1 : G
  m2 : G
  filtration_monotone : filtrationLe info0 info1
  exp0_hom_sub : ∀ (x : G) (y : G), exp0 (A.add x (A.neg y)) = A.add (exp0 x) (A.neg (exp0 y))
  tower_law : ∀ (x : G), exp0 (condExp1 x) = exp0 x
  adapted0 : exp0 m0 = m0
  martingale_step1 : exp0 m1 = m0
  martingale_step2 : condExp1 m2 = m1

/-- 非空见证：FilteredMartingaleSpec 存在常鞅有限可满足实例。 -/
theorem filteredMartingaleSpec_nonempty :
    Nonempty (FilteredMartingaleSpec Int Int intAdditiveCancelGroup) :=
  ⟨{
    info0 := 0
    info1 := 1
    filtrationLe := fun a b => a ≤ b
    exp0 := fun x => x
    condExp1 := fun x => x
    m0 := 2
    m1 := 2
    m2 := 2
    filtration_monotone := by decide
    exp0_hom_sub := fun _ _ => rfl
    tower_law := fun _ => rfl
    adapted0 := rfl
    martingale_step1 := rfl
    martingale_step2 := rfl
  }⟩

/-- 鞅论定理：在单调滤子与条件期望塔律下，两步鞅满足全期望守恒 E0[M2] = M0 且两步净增量条件期望归零。 -/
theorem filtered_martingale_tower_expectation_conservation
    (Info : Type u) (G : Type v) (A : AdditiveCancelGroup G)
    (F : FilteredMartingaleSpec Info G A) :
    F.filtrationLe F.info0 F.info1 ∧
    F.exp0 F.m2 = F.m0 ∧
    F.exp0 (A.add F.m2 (A.neg F.m0)) = A.zero :=
  let hExp2 : F.exp0 F.m2 = F.m0 :=
    Eq.trans
      (Eq.symm (F.tower_law F.m2))
      (Eq.trans (congrArg F.exp0 F.martingale_step2) F.martingale_step1)
  let hIncZero : F.exp0 (A.add F.m2 (A.neg F.m0)) = A.zero :=
    Eq.trans
      (F.exp0_hom_sub F.m2 F.m0)
      (Eq.trans
        (congrArg (fun t => A.add t (A.neg (F.exp0 F.m0))) hExp2)
        (Eq.trans
          (congrArg (fun t => A.add F.m0 (A.neg t)) F.adapted0)
          (A.add_neg F.m0)))
  ⟨F.filtration_monotone, ⟨hExp2, hIncZero⟩⟩

/-- 光滑有界变差零二次变差路径可选建模假设：经典一阶链式法则生效且二阶伊藤二次变差修正恒为零（与布朗正二次变差在同一路径上互斥）。 -/
structure SmoothZeroQuadVarHyp (V : Type u) (O : OrderedValueDomain V) where
  dt : V
  quadVar : V
  itoSecondDrift : V → V
  dt_pos : O.lt O.zero dt
  zero_qv : quadVar = O.zero
  drift_zero_at_zero : itoSecondDrift O.zero = O.zero

/-- 非空见证：SmoothZeroQuadVarHyp 存在有限可满足实例。 -/
theorem smoothZeroQuadVarHyp_nonempty :
    Nonempty (SmoothZeroQuadVarHyp Int intOrderedValueDomain) :=
  ⟨{
    dt := 1
    quadVar := 0
    itoSecondDrift := fun q => q
    dt_pos := by decide
    zero_qv := rfl
    drift_zero_at_zero := rfl
  }⟩

/-- 条件定理：光滑有界变差零二次变差路径假设下，正时间步长内二次变差为零且二阶伊藤修正项精确归零。 -/
theorem smooth_zero_qv_eliminates_second_order_ito_drift
    (V : Type u) (O : OrderedValueDomain V)
    (H : SmoothZeroQuadVarHyp V O) :
    O.lt O.zero H.dt ∧ H.quadVar = O.zero ∧ H.itoSecondDrift H.quadVar = O.zero :=
  ⟨H.dt_pos,
   ⟨H.zero_qv,
    Eq.trans (congrArg H.itoSecondDrift H.zero_qv) H.drift_zero_at_zero⟩⟩

/-- 布朗粗糙路径非零二次变差可选建模假设：正时间步内二次变差按步长线性增长，并经非退化曲率映射 curvatureMap 将正二次变差耦合为非零二阶伊藤修正项（stratToItoShift 表征匹配标度下含二阶项增量与纯一阶增量之间的转换偏移）。 -/
structure BrownianPositiveQuadVarHyp
    (G : Type u) (A : AdditiveCancelGroup G) (V : Type v) (O : OrderedValueDomain V) where
  dt : V
  quadVar : V
  curvatureMap : V → G
  itoDrift : G
  stratToItoShift : G
  dt_pos : O.lt O.zero dt
  qv_scales_dt : quadVar = dt
  curvature_pos_nonzero : ∀ (q : V), O.lt O.zero q → curvatureMap q ≠ A.zero
  ito_drift_from_qv : itoDrift = curvatureMap quadVar
  strat_bridge : stratToItoShift = itoDrift

/-- 非空见证：BrownianPositiveQuadVarHyp 存在由正二次变差经曲率映射 2·q 导出非零修正项的有限可满足实例。 -/
theorem brownianPositiveQuadVarHyp_nonempty :
    Nonempty (BrownianPositiveQuadVarHyp Int intAdditiveCancelGroup Int intOrderedValueDomain) :=
  ⟨{
    dt := 1
    quadVar := 1
    curvatureMap := fun q => 2 * q
    itoDrift := 2
    stratToItoShift := 2
    dt_pos := by decide
    qv_scales_dt := rfl
    curvature_pos_nonzero := fun q hq => by
      dsimp [intOrderedValueDomain, intAdditiveCancelGroup] at hq ⊢
      omega
    ito_drift_from_qv := rfl
    strat_bridge := rfl
  }⟩

/-- 条件定理：布朗非零二次变差假设下，由步长严格为正依次推出二次变差严格为正、经曲率耦合映射导出二阶伊藤修正项非零，且含二阶项的伊藤增量与纯一阶光滑增量的差精确等于匹配标度的二阶转换偏移。 -/
theorem brownian_positive_qv_forces_nonzero_ito_correction
    (G : Type u) (A : AdditiveCancelGroup G) (V : Type v) (O : OrderedValueDomain V)
    (B : BrownianPositiveQuadVarHyp G A V O) (firstOrderInc : G) :
    O.lt O.zero B.quadVar ∧
    B.quadVar ≠ O.zero ∧
    B.itoDrift ≠ A.zero ∧
    A.add (A.add firstOrderInc B.itoDrift) (A.neg firstOrderInc) = B.stratToItoShift :=
  let hQvPos : O.lt O.zero B.quadVar :=
    Eq.mp (congrArg (O.lt O.zero) (Eq.symm B.qv_scales_dt)) B.dt_pos
  let hQvNeZero : B.quadVar ≠ O.zero :=
    fun hZ =>
      let hLe0 : O.le B.quadVar O.zero :=
        Eq.mp (congrArg (fun t => O.le t O.zero) (Eq.symm hZ)) (O.le_refl O.zero)
      O.lt_not_le O.zero B.quadVar hQvPos hLe0
  let hCurvNeZero : B.curvatureMap B.quadVar ≠ A.zero :=
    B.curvature_pos_nonzero B.quadVar hQvPos
  let hDriftNeZero : B.itoDrift ≠ A.zero :=
    Eq.mp (congrArg (fun t => t ≠ A.zero) (Eq.symm B.ito_drift_from_qv)) hCurvNeZero
  let hDiffEq : A.add (A.add firstOrderInc B.itoDrift) (A.neg firstOrderInc) = B.stratToItoShift :=
    Eq.trans
      (congrArg (fun t => A.add t (A.neg firstOrderInc)) (A.add_comm firstOrderInc B.itoDrift))
      (Eq.trans
        (A.add_assoc B.itoDrift firstOrderInc (A.neg firstOrderInc))
        (Eq.trans
          (congrArg (fun t => A.add B.itoDrift t) (A.add_neg firstOrderInc))
          (Eq.trans (A.add_zero B.itoDrift) (Eq.symm B.strat_bridge))))
  ⟨hQvPos, ⟨hQvNeZero, ⟨hDriftNeZero, hDiffEq⟩⟩⟩

/-- 测度论结构：有限维边缘投影下两相异非负有限可加测度同像不可分骨架（纯测度论与商映射耦合，零工程采样词）。 -/
structure MarginalProjectionMeasureIndistinguishableSpec
    (Pt : Type u) (V : Type v) (O : OrderedValueDomain V) (Marginal : Type w) where
  lawA : AdditiveMeasureSpaceSpec Pt V O
  lawB : AdditiveMeasureSpaceSpec Pt V O
  marginalProj : AdditiveMeasureSpaceSpec Pt V O → Marginal
  targetEvent : AbstractRegion Pt
  same_marginal : marginalProj lawA = marginalProj lawB
  distinct_target_meas : lawA.meas targetEvent ≠ lawB.meas targetEvent

private abbrev propOrderedValueDomain : OrderedValueDomain Prop := {
  zero := False
  le := fun a b => a → b
  lt := fun a b => ¬ a ∧ b
  le_refl := fun _ h => h
  le_trans := fun _ _ _ h1 h2 ha => h2 (h1 ha)
  le_antisymm := fun _ _ h1 h2 => propext ⟨h1, h2⟩
  le_of_lt := fun _ _ h ha => False.elim (h.1 ha)
  lt_of_lt_of_le := fun _ _ _ h1 h2 => ⟨h1.1, h2 h1.2⟩
  lt_not_le := fun _ _ h hba => h.1 (hba h.2)
  add := fun a b => a ∨ b
  add_zero := fun _ => propext ⟨fun h => match h with | Or.inl ha => ha | Or.inr hf => False.elim hf, fun ha => Or.inl ha⟩
  zero_add := fun _ => propext ⟨fun h => match h with | Or.inl hf => False.elim hf | Or.inr ha => ha, fun ha => Or.inr ha⟩
  add_comm := fun _ _ => propext ⟨fun h => match h with | Or.inl x => Or.inr x | Or.inr y => Or.inl y, fun h => match h with | Or.inl y => Or.inr y | Or.inr x => Or.inl x⟩
  add_assoc := fun _ _ _ => propext ⟨fun h => match h with | Or.inl (Or.inl a) => Or.inl a | Or.inl (Or.inr b) => Or.inr (Or.inl b) | Or.inr c => Or.inr (Or.inr c), fun h => match h with | Or.inl a => Or.inl (Or.inl a) | Or.inr (Or.inl b) => Or.inl (Or.inr b) | Or.inr (Or.inr c) => Or.inr c⟩
  add_le_add_left := fun _ _ _ hab h => match h with | Or.inl hc => Or.inl hc | Or.inr ha => Or.inr (hab ha)
  add_le_add_right := fun _ _ _ hab h => match h with | Or.inl ha => Or.inl (hab ha) | Or.inr hc => Or.inr hc
}

/-- 非空见证：MarginalProjectionMeasureIndistinguishableSpec 存在以互补边缘事件测度 L ↦ L({false}) 为非恒定投影的零测度与单点狄拉克测度可满足实例。 -/
theorem marginalProjectionMeasureIndistinguishableSpec_nonempty :
    Nonempty (MarginalProjectionMeasureIndistinguishableSpec Bool Prop propOrderedValueDomain Prop) :=
  let lawZero : AdditiveMeasureSpaceSpec Bool Prop propOrderedValueDomain := {
    meas := fun _ => False
    empty_zero := rfl
    nonneg := fun _ h => False.elim h
    disjoint_add := fun _ _ _ => propext ⟨fun h => Or.inl h, fun h => match h with | Or.inl f => f | Or.inr f => f⟩
  }
  let lawDirac : AdditiveMeasureSpaceSpec Bool Prop propOrderedValueDomain := {
    meas := fun E => E true
    empty_zero := rfl
    nonneg := fun _ h => False.elim h
    disjoint_add := fun _ _ _ => rfl
  }
  ⟨{
    lawA := lawZero
    lawB := lawDirac
    marginalProj := fun L => L.meas (fun b => b = false)
    targetEvent := fun b => b = true
    same_marginal := propext ⟨fun h => False.elim h, fun h => Bool.noConfusion h⟩
    distinct_target_meas := fun hEq => Eq.mp (Eq.symm hEq) rfl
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

/-- 微分几何与代数多态结构：切空间上的对称半正定双线性张量型（扩展 BilinearMetricTensorSpec，承接各向异性输运与阻力耗散张量）。 -/
structure SymmetricBilinearFormSpec
    (Vec : Type u) (R : Type v) (OD : OrderedIntegralDomain R) where
  tensor : BilinearMetricTensorSpec Vec R (integralDomainToGroup R OD.domain)
  vAdd : Vec → Vec → Vec
  pair_add_left : ∀ (u : Vec) (w : Vec) (z : Vec),
    tensor.pair (vAdd u w) z = OD.domain.add (tensor.pair u z) (tensor.pair w z)
  psd : ∀ (u : Vec), OD.ord.le OD.ord.zero (tensor.pair u u)

/-- 非空见证：SymmetricBilinearFormSpec 在一维整数平方型上存在可满足实例。 -/
theorem symmetricBilinearFormSpec_nonempty :
    Nonempty (SymmetricBilinearFormSpec Int Int intOrderedIntegralDomain) :=
  ⟨{
    tensor := {
      zeroVec := 0
      pair := fun x y => x * y
      pair_symm := Int.mul_comm
      pair_zero_left := int_mul_zero_left_aux
    }
    vAdd := fun x y => x + y
    pair_add_left := fun u w z => Int.add_mul u w z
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
      hTrans.dissRate p = T.tensor.pair (T.vAdd (vel1 p) (vel2 p)) (T.vAdd (vel1 p) (vel2 p)))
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
      sumList R OD.ord (List.map (fun p => T.tensor.pair (T.vAdd (vel1 p) (vel2 p)) (T.vAdd (vel1 p) (vel2 p))) pts) ∧
    OD.ord.le OD.ord.zero (sumList R OD.ord (List.map hTrans.dissRate pts)) := by
  let D := OD.domain
  have hRevRes := positive_rev_excludes_subscale_volume Pt R OD.ord hRev
  have hPairAddRight : ∀ (z : Vec) (u : Vec) (w : Vec),
      T.tensor.pair z (T.vAdd u w) = D.add (T.tensor.pair z u) (T.tensor.pair z w) := fun z u w =>
    Eq.trans (T.tensor.pair_symm z (T.vAdd u w))
      (Eq.trans (T.pair_add_left u w z)
        (Eq.trans
          (congrArg (fun t => D.add t (T.tensor.pair w z)) (T.tensor.pair_symm u z))
          (congrArg (fun t => D.add (T.tensor.pair z u) t) (T.tensor.pair_symm w z))))
  have hExpandAt : ∀ (p : Pt),
      T.tensor.pair (T.vAdd (vel1 p) (vel2 p)) (T.vAdd (vel1 p) (vel2 p)) =
      D.add
        (D.add (T.tensor.pair (vel1 p) (vel1 p))
          (D.add (T.tensor.pair (vel1 p) (vel2 p)) (T.tensor.pair (vel1 p) (vel2 p))))
        (T.tensor.pair (vel2 p) (vel2 p)) := fun p => by
    let u1 := vel1 p
    let u2 := vel2 p
    calc
      T.tensor.pair (T.vAdd u1 u2) (T.vAdd u1 u2)
          = D.add (T.tensor.pair u1 (T.vAdd u1 u2)) (T.tensor.pair u2 (T.vAdd u1 u2)) :=
            T.pair_add_left u1 u2 (T.vAdd u1 u2)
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
    let hEqP : hTrans.dissRate p = T.tensor.pair (T.vAdd (vel1 p) (vel2 p)) (T.vAdd (vel1 p) (vel2 p)) :=
      hDissLaw p hpT
    ⟨Eq.trans hEqP (hExpandAt p),
     Eq.mp (congrArg (fun t => OD.ord.le OD.ord.zero t) (Eq.symm hEqP)) (T.psd (T.vAdd (vel1 p) (vel2 p)))⟩
  have hPtsTrans : ∀ (p : Pt), List.Mem p pts → hTrans.region.inRegion p :=
    fun p hp => Eq.mp (congrArg (fun reg => reg.inRegion p) hRegEq) (hPts p hp)
  have hIntNonneg : OD.ord.le OD.ord.zero (sumList R OD.ord (List.map hTrans.dissRate pts)) :=
    (semidefinite_transport_integrated_nonneg Pt R OD.ord hTrans pts hPtsTrans).1
  have hMapEq :
      List.map hTrans.dissRate pts =
      List.map (fun p => T.tensor.pair (T.vAdd (vel1 p) (vel2 p)) (T.vAdd (vel1 p) (vel2 p))) pts :=
    list_map_congr_mem Pt R hTrans.dissRate
      (fun p => T.tensor.pair (T.vAdd (vel1 p) (vel2 p)) (T.vAdd (vel1 p) (vel2 p))) pts
      (fun p hp => hDissLaw p (hPtsTrans p hp))
  have hSumEq :
      sumList R OD.ord (List.map hTrans.dissRate pts) =
      sumList R OD.ord (List.map (fun p => T.tensor.pair (T.vAdd (vel1 p) (vel2 p)) (T.vAdd (vel1 p) (vel2 p))) pts) :=
    congrArg (sumList R OD.ord) hMapEq
  exact ⟨hRevRes.1, ⟨hRevRes.2.1, ⟨hRevRes.2.2.2.2, ⟨hPointwise, ⟨hSumEq, hIntNonneg⟩⟩⟩⟩⟩

/-- 高维汇合耦合综合定理：在共享值域群 (G, A) 上，由 C0 连续错开参考空间的零界面跃度自动导出局部预层重叠相容并粘合唯一单值全局截面（精确匹配左右参考边值），同时与外微分广义斯托克斯边界配对及分片间断显形联合成立。 -/
theorem presheaf_stokes_c0_single_valued_synthesis
    (Form0 : Type u0) (Form1 : Type u1) (Form2 : Type u2)
    (Chain1 : Type u3) (Chain2 : Type u4)
    (G : Type u5) (A : AdditiveCancelGroup G) (V : Type u6) (O : OrderedValueDomain V)
    (P : PresheafOverlapGluingSpec G G)
    (E : ExteriorStokesDualitySpec Form0 Form1 Form2 Chain1 Chain2 G A)
    (f : Form0) (w : Form1) (c : Chain2)
    (R : StaggeredC0ProjectedReferenceSpec G A V O)
    (hLeftLink : P.restrict1 P.s1 = R.refLeft)
    (hRightLink : P.restrict2 P.s2 = R.refRight)
    (uLevel : G) (uFinest : G) (uPlus : G) (uMinus : G)
    (hJump : A.add uPlus (A.neg uMinus) ≠ A.zero) :
    P.restrict1 (P.glue P.s1 P.s2) = R.refLeft ∧
    P.restrict2 (P.glue P.s1 P.s2) = R.refRight ∧
    (∀ (g : G), P.restrict1 g = R.refLeft → P.restrict2 g = R.refRight → g = P.glue P.s1 P.s2) ∧
    E.pair1 (E.d0 f) (E.bdry2 c) = A.zero ∧
    E.pair2 (E.d1 w) c = E.pair1 w (E.bdry2 c) ∧
    A.add R.refLeft (A.neg R.refRight) = A.zero ∧
    O.le R.refResidual R.deltaFloor ∧
    ¬ (A.add uPlus (A.neg R.refLeft) = A.zero ∧ A.add uMinus (A.neg R.refRight) = A.zero) ∧
    A.add uLevel (A.neg R.uRef) =
      A.add (A.add uLevel (A.neg uFinest)) (A.neg (A.add R.uRef (A.neg uFinest))) :=
  let hC0 := staggered_c0_reference_exposes_jump_and_decomposes_finest_shift G A V O R uLevel uFinest uPlus uMinus hJump
  let hRefEq : R.refLeft = R.refRight := group_eq_of_add_neg_zero G A R.refLeft R.refRight hC0.1
  let hAgree : P.restrict1 P.s1 = P.restrict2 P.s2 :=
    Eq.trans hLeftLink (Eq.trans hRefEq (Eq.symm hRightLink))
  let hGlue := presheaf_overlap_agreement_glues_unique_global_section G G P hAgree
  let hGlueL : P.restrict1 (P.glue P.s1 P.s2) = R.refLeft := Eq.trans hGlue.1 hLeftLink
  let hGlueR : P.restrict2 (P.glue P.s1 P.s2) = R.refRight := Eq.trans hGlue.2.1 hRightLink
  let hGlueUniq : ∀ (g : G), P.restrict1 g = R.refLeft → P.restrict2 g = R.refRight → g = P.glue P.s1 P.s2 :=
    fun g hg1 hg2 =>
      hGlue.2.2 g (Eq.trans hg1 (Eq.symm hLeftLink)) (Eq.trans hg2 (Eq.symm hRightLink))
  let hStokes := exterior_nilpotent_stokes_exact_boundary_vanishes Form0 Form1 Form2 Chain1 Chain2 G A E f w c
  ⟨hGlueL, ⟨hGlueR, ⟨hGlueUniq, ⟨hStokes.1, ⟨hStokes.2, ⟨hC0.1, ⟨hC0.2.1, ⟨hC0.2.2.1, hC0.2.2.2⟩⟩⟩⟩⟩⟩⟩⟩

end CaeAxioms.Core
