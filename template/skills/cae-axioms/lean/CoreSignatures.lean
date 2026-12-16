-- Copyright 2026 Xinyu Li (Xinyu-Li-1997)
-- SPDX-License-Identifier: Apache-2.0
/-
  CoreSignatures.lean
  基于 Lean 4.36.0 内置 Init 核心的四层正交多态基础概念与定理库（零外部依赖、全显式参数）。
  结构约定：
  1. L0 形式逻辑、集合映射与推理角色层完全不引入具体算术载体（Int/Nat）或物理评估词汇；
  2. L1 计算数学、代数、子空间、凸性、离散逼近、流形与近似算术载体层不引入连续介质物理或实验评估假设；
  3. L2H 连续介质可选建模假设层与 L2E 观测评估层严格正交互不引用；
  4. 全部公开声明仅使用显式圆括号参数 (x : T)，零隐式或类型类参数、零自定义公理、零孤立死字段、零未使用前提；
  5. 每个公开结构体均附带公开零前提 Nonempty 可满足性证明。
-/

set_option autoImplicit false
universe u v w

namespace CaeAxioms.Core

-- =====================================================================
-- L0：形式逻辑、集合映射、商映射拉回与条件目标角色（L0.1 -> L0.2 -> L0.3，零算术载体）
-- =====================================================================

/-- L0：模型类上的理论。 -/
abbrev Theory (M : Type u) : Type u := M → Prop

/-- L0：集合上的一元谓词。 -/
abbrev Predicate (α : Type u) : Type u := α → Prop

/-- L0：两论域之间的二元关系。 -/
abbrev BinaryRel (α : Type u) (β : Type v) : Type (max u v) := α → β → Prop

/-- L0：集合 A 到集合 B 的单值全关系（映射）。 -/
abbrev IsMapping
    (α : Type u) (β : Type v)
    (A : α → Prop) (B : β → Prop) (R : α → β → Prop) : Prop :=
  ∀ (x : α), A x → ∃ (y : β), B y ∧ R x y ∧ ∀ (z : β), B z → R x z → z = y

/-- L0：集合包含。 -/
abbrev Subset (α : Type u) (A : α → Prop) (B : α → Prop) : Prop :=
  ∀ (x : α), A x → B x

/-- L0：集合不相交。 -/
abbrev Disjoint (α : Type u) (A : α → Prop) (B : α → Prop) : Prop :=
  ∀ (x : α), A x → ¬ B x

/-- L0：二元集合并（配合 Disjoint 构成不交并）。 -/
abbrev DisjointUnion (α : Type u) (A : α → Prop) (B : α → Prop) : α → Prop :=
  fun x => A x ∨ B x

/-- L0：映射单射性。 -/
abbrev Injective (α : Type u) (β : Type v) (f : α → β) : Prop :=
  ∀ (x : α) (y : α), f x = f y → x = y

/-- L0：语义蕴涵。 -/
abbrev Entails (M : Type u) (T : M → Prop) (P : M → Prop) : Prop :=
  ∀ (m : M), T m → P m

/-- L0：理论可满足性。 -/
abbrev Satisfiable (M : Type u) (T : M → Prop) : Prop :=
  ∃ (m : M), T m

/-- L0：理论不可满足性。 -/
abbrev Unsat (M : Type u) (T : M → Prop) : Prop :=
  ¬ Satisfiable M T

/-- L0：向理论附加命题形成合取理论。 -/
abbrev WithProp (M : Type u) (T : M → Prop) (P : M → Prop) : M → Prop :=
  fun m => T m ∧ P m

/-- L0：语义已定状态（正蕴涵或负蕴涵至少其一成立）。 -/
abbrev SemanticallyDetermined (M : Type u) (T : M → Prop) (P : M → Prop) : Prop :=
  Entails M T P ∨ Entails M T (fun m => ¬ P m)

/-- L0：语义待定状态（正蕴涵与负蕴涵均不成立）。 -/
abbrev SemanticallyUndetermined (M : Type u) (T : M → Prop) (P : M → Prop) : Prop :=
  ¬ Entails M T P ∧ ¬ Entails M T (fun m => ¬ P m)

/-- L0 定理：语义三分穷尽性。 -/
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

/-- L0 有限见证：未指定自由变元的开放状态严格处于语义待定分支（类型签名全多态零具体载体）。 -/
theorem open_variable_undetermined_witness :
    ∃ (α : Type) (T : α → Prop) (P : α → Prop),
      Satisfiable α T ∧ SemanticallyUndetermined α T P :=
  ⟨Bool,
   fun b => b = true ∨ b = false,
   fun b => b = true,
   ⟨⟨true, Or.inl rfl⟩,
    ⟨fun hAll => (by decide : false ≠ true) (hAll false (Or.inr rfl)),
     fun hNotAll => hNotAll true (Or.inl rfl) rfl⟩⟩⟩

/-- L0 定理：全称量词论域反变性（超域上成立的全称命题向子域收缩保持成立）。 -/
theorem forall_domain_antitone
    (α : Type u) (A : α → Prop) (B : α → Prop) (P : α → Prop)
    (hSub : Subset α A B)
    (hAllB : Entails α B P) :
    Entails α A P :=
  fun x hAx => hAllB x (hSub x hAx)

/-- L0 有限反例：非空子域上的全称成立不能无条件外推至更大超域（类型签名全多态零具体载体）。 -/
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

/-- L0 有限反例：空定义域上的全称命题恒真但并不蕴涵存在实例（类型签名全多态零具体载体）。 -/
theorem empty_domain_forall_not_entails_exists :
    ∃ (α : Type) (A : α → Prop) (P : α → Prop),
      Entails α A P ∧ ¬ Satisfiable α (WithProp α A P) :=
  ⟨Bool,
   fun b => b = true ∧ b = false,
   fun b => b = true,
   ⟨fun _ h => h.1,
    fun ⟨_, hA, _⟩ => (by decide : true ≠ false) (Eq.trans (Eq.symm hA.1) hA.2)⟩⟩

/-- L0 定理：异类量词次序单向蕴涵（存在全称蕴涵全称存在）。 -/
theorem exists_forall_implies_forall_exists
    (α : Type u) (β : Type v) (R : α → β → Prop)
    (hExAll : ∃ (y : β), ∀ (x : α), R x y) :
    ∀ (x : α), ∃ (y : β), R x y :=
  fun x =>
    match hExAll with
    | ⟨y, hAll⟩ => ⟨y, hAll x⟩

/-- L0 有限反例：全称存在不蕴涵存在全称（类型签名全多态零具体载体）。 -/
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

/-- L0 定理：合取蕴涵逆否律（若 U 与 S 共同推出 C，则 C 失效仅否定 U 与 S 的合取）。 -/
theorem conjunction_contrapositive
    (M : Type u) (U : M → Prop) (S : M → Prop) (C : M → Prop)
    (hSound : ∀ (m : M), U m → S m → C m)
    (m : M) (hNotC : ¬ C m) :
    ¬ (U m ∧ S m) :=
  fun hBoth => hNotC (hSound m hBoth.1 hBoth.2)

/-- L0 定理：下位附加约束合取反驳界。 -/
theorem subordinate_conjunction_refutation_scope
    (M : Type u) (Upper : M → Prop) (Sub : M → Prop)
    (hConjUnsat : Unsat M (WithProp M Upper Sub))
    (m : M) (hUpper : Upper m) :
    ¬ Sub m ∧ Satisfiable M Upper :=
  ⟨fun hSub => hConjUnsat ⟨m, ⟨hUpper, hSub⟩⟩, ⟨m, hUpper⟩⟩

/-- L0 定理：下位具体表示实例失效时，若存在同上位状态的替代实现，上位理论与可行实现族保持可满足。 -/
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

/-- L0 有限非空见证：上位理论与下位约束各自可满足而合取不可满足时，上位理论并未被反驳（类型签名全多态零具体载体）。 -/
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

/-- L0 有限反例：由母理论附加下位假设推出派生结论后，仅凭母理论与派生结论成立不蕴涵该下位假设成立（阻断以约化派生方程残差归零循环反证约化前提；类型签名全多态零具体载体）。 -/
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

/-- L0 定义：谓词经由商映射原像拉回分解。 -/
abbrev FactorsThrough (X : Type u) (R : Type v) (proj : X → R) (pred : X → Prop) : Prop :=
  ∃ (hat : R → Prop), ∀ (x : X), pred x ↔ hat (proj x)

/-- L0 构造性定理：经同一映射分解的任意指标谓词族，其全称合取仍经同一映射分解。 -/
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

/-- L0 结构：带同像异质样本冲突的多对一映射通道。 -/
structure ManyToOneChannel (X : Type u) (R : Type v) where
  proj : X → R
  target : X → Prop
  xPos : X
  xNeg : X
  same_image : proj xPos = proj xNeg
  pos_holds : target xPos
  neg_fails : ¬ target xNeg

/-- L0 非空见证：ManyToOneChannel 结构存在有限可满足实例。 -/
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

/-- L0 定理：多对一映射同像不可区分性（任何经像空间分解的谓词都无法与目标谓词等价）。 -/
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

/-- L0 定义：条件相对目标的充要角色。 -/
abbrev RoleEquiv (M : Type u) (C : M → Prop) (T : M → Prop) : Prop :=
  Entails M C T ∧ Entails M T C

/-- L0 定义：条件相对目标的单向充分角色。 -/
abbrev RoleSufficientOnly (M : Type u) (C : M → Prop) (T : M → Prop) : Prop :=
  Entails M C T ∧ ¬ Entails M T C

/-- L0 定义：条件相对目标的单向必要角色。 -/
abbrev RoleNecessaryOnly (M : Type u) (C : M → Prop) (T : M → Prop) : Prop :=
  ¬ Entails M C T ∧ Entails M T C

/-- L0 定义：条件相对目标的单向否决角色。 -/
abbrev RoleVetoOnly (M : Type u) (C : M → Prop) (T : M → Prop) : Prop :=
  Entails M C (fun m => ¬ T m) ∧ ¬ Entails M (fun m => ¬ C m) T

/-- L0 定义：条件相对目标的互补否决角色。 -/
abbrev RoleComplementaryVeto (M : Type u) (C : M → Prop) (T : M → Prop) : Prop :=
  Entails M C (fun m => ¬ T m) ∧ Entails M (fun m => ¬ C m) T

/-- L0 定义：条件的否定单向确立目标角色。 -/
abbrev RoleNegEstablishes (M : Type u) (C : M → Prop) (T : M → Prop) : Prop :=
  ¬ Entails M C (fun m => ¬ T m) ∧ Entails M (fun m => ¬ C m) T

/-- L0 定义：条件相对目标的逻辑独立角色。 -/
abbrev RoleIndependent (M : Type u) (C : M → Prop) (T : M → Prop) : Prop :=
  ¬ Entails M C T ∧ ¬ Entails M T C ∧ ¬ Entails M C (fun m => ¬ T m) ∧ ¬ Entails M (fun m => ¬ C m) T

/-- L0 结构：背景域内非平凡条件与非平凡目标谓词配对。 -/
structure ObjectiveRoleSpec (M : Type u) where
  cond : M → Prop
  target : M → Prop
  cond_sat : Satisfiable M cond
  not_cond_sat : Satisfiable M (fun m => ¬ cond m)
  target_sat : Satisfiable M target
  not_target_sat : Satisfiable M (fun m => ¬ target m)

/-- L0 非空见证：ObjectiveRoleSpec 结构存在有限可满足实例。 -/
theorem objectiveRoleSpec_nonempty : Nonempty (ObjectiveRoleSpec Bool) :=
  ⟨{
    cond := fun b => b = true
    target := fun b => b = true
    cond_sat := ⟨true, rfl⟩
    not_cond_sat := ⟨false, by decide⟩
    target_sat := ⟨true, rfl⟩
    not_target_sat := ⟨false, by decide⟩
  }⟩

/-- L0 定理：在非平凡条件与非平凡目标前提下，七类逻辑角色穷尽且两两互斥（正向三类与反向三类经四个可满足前提严格隔离，逻辑独立与其余六类全部互斥）。 -/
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

/-- L0 结构：符号或文本载体勘误与目标命题真值独立隔离模型。 -/
structure CarrierErratumSpec (M : Type u) where
  hasErratum : M → Prop
  targetHolds : M → Prop
  erratum_and_true : ∃ (m : M), hasErratum m ∧ targetHolds m
  erratum_and_false : ∃ (m : M), hasErratum m ∧ ¬ targetHolds m

/-- L0 非空见证：CarrierErratumSpec 结构存在有限可满足实例。 -/
theorem carrierErratumSpec_nonempty : Nonempty (CarrierErratumSpec Bool) :=
  ⟨{
    hasErratum := fun _ => true = true
    targetHolds := fun b => b = true
    erratum_and_true := ⟨true, ⟨rfl, rfl⟩⟩
    erratum_and_false := ⟨false, ⟨rfl, by decide⟩⟩
  }⟩

/-- L0 定理：载体勘误成立本身既不蕴涵目标命题为真，也不蕴涵目标命题为假。 -/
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
-- L1：计算数学与离散算子层（L1.1–L1.2 纯代数与算术零几何早绑 -> L1.3 无物理区域配对与流形回缩 -> L1.4 度量逆稳定与一致收敛）
-- =====================================================================

-- 内部算术辅助定理（严格置于 L0 之后，仅用于 L1 及以下有限可满足性见证与无穷指标反例）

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

/-- L1 具体载体实例：整数有序值域（仅用于非空可满足性见证与 L1 有限反例）。 -/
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

/-- L1 非空见证：OrderedValueDomain 结构存在整数有序值域实例。 -/
theorem orderedValueDomain_nonempty : Nonempty (OrderedValueDomain Int) :=
  ⟨intOrderedValueDomain⟩

/-- L1 多态载体：可交换可消去加法群。 -/
structure AdditiveCancelGroup (G : Type u) where
  zero : G
  add : G → G → G
  neg : G → G
  add_assoc : ∀ (a : G) (b : G) (c : G), add (add a b) c = add a (add b c)
  add_comm : ∀ (a : G) (b : G), add a b = add b a
  add_zero : ∀ (a : G), add a zero = a
  zero_add : ∀ (a : G), add zero a = a
  add_neg : ∀ (a : G), add a (neg a) = zero

/-- L1 具体载体实例：整数可消去加法群（仅用于非空可满足性见证）。 -/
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

/-- L1 非空见证：AdditiveCancelGroup 结构存在整数可消去加法群实例。 -/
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

/-- L1 多态载体：带单位元与无零因子律的交换整环（纯代数结构，承接乘法与无零因子性质）。 -/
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

/-- L1 具体载体实例：整数交换整环（仅用于非空可满足性见证）。 -/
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

/-- L1 非空见证：IntegralDomain 结构存在整数交换整环实例。 -/
theorem integralDomain_nonempty : Nonempty (IntegralDomain Int) :=
  ⟨intIntegralDomain⟩

/-- L1 纯代数定理：交换整环中两非零元之积非零。 -/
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

/-- L1 遗忘态射：交换整环规范投影至其底层可消去交换加法群。 -/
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

/-- L1 多态载体：统一交换整环与有序值域零元及加法的有序整环结构。 -/
structure OrderedIntegralDomain (R : Type u) where
  domain : IntegralDomain R
  ord : OrderedValueDomain R
  zero_eq : ord.zero = domain.zero
  add_eq : ∀ (a : R) (b : R), ord.add a b = domain.add a b

/-- L1 具体载体实例：整数有序整环（仅用于非空可满足性见证）。 -/
abbrev intOrderedIntegralDomain : OrderedIntegralDomain Int := {
  domain := intIntegralDomain
  ord := intOrderedValueDomain
  zero_eq := rfl
  add_eq := fun _ _ => rfl
}

/-- L1 非空见证：OrderedIntegralDomain 结构存在整数有序整环实例。 -/
theorem orderedIntegralDomain_nonempty : Nonempty (OrderedIntegralDomain Int) :=
  ⟨intOrderedIntegralDomain⟩

/-- L1 纯代数定理：有序整环中严格大于零元的元素在整环意义下非零。 -/
theorem ordered_integral_domain_pos_ne_zero
    (R : Type u) (OD : OrderedIntegralDomain R) (x : R)
    (hPos : OD.ord.lt OD.ord.zero x) :
    x ≠ OD.domain.zero :=
  fun hZero =>
    OD.ord.lt_not_le OD.ord.zero OD.ord.zero
      (Eq.mp (congrArg (fun t => OD.ord.lt OD.ord.zero t) (Eq.trans hZero (Eq.symm OD.zero_eq))) hPos)
      (OD.ord.le_refl OD.ord.zero)

/-- L1 纯代数计算：有序值域上的有限列表求和。 -/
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

/-- L1 定理：非负列表各项总和非负。 -/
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

/-- L1 定理：有序值域中两非负项之和受上界控制时，各分项均受该上界控制。 -/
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

/-- L1 定理：有限非负列表总和受上界控制时，列表内任意元素均受该上界控制。 -/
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

/-- L1 纯代数计算：在有序值域上将同一元素重复累加 n 次。 -/
def repeatAdd (V : Type u) (O : OrderedValueDomain V) : Nat → V → V
  | 0, _ => O.zero
  | Nat.succ n, x => O.add x (repeatAdd V O n x)

/-- L1 定理：有序值域中非负元素重复累加 n 次仍非负。 -/
theorem repeatAdd_nonneg
    (V : Type u) (O : OrderedValueDomain V) (x : V) (hx : O.le O.zero x) :
    ∀ (n : Nat), O.le O.zero (repeatAdd V O n x)
  | 0 => O.le_refl O.zero
  | Nat.succ k =>
    let hRest : O.le O.zero (repeatAdd V O k x) := repeatAdd_nonneg V O x hx k
    O.le_trans O.zero (O.add x O.zero) (O.add x (repeatAdd V O k x))
      (Eq.mp (congrArg (fun t => O.le O.zero t) (Eq.symm (O.add_zero x))) hx)
      (O.add_le_add_left O.zero (repeatAdd V O k x) x hRest)

-- L1.2：纯代数线性子空间、幂等投影直和、残差正交、连通凸组合、非交换算子分裂与近似非结合算术代数（零点集区域与零度量早绑）

/-- L1 多态结构：线性空间与线性子空间。 -/
structure LinearSubspaceSpec (S : Type v) (V : Type u) where
  zero : V
  add : V → V → V
  smul : S → V → V
  inSub : V → Prop
  zero_mem : inSub zero
  add_mem : ∀ (u : V) (w : V), inSub u → inSub w → inSub (add u w)
  smul_mem : ∀ (c : S) (u : V), inSub u → inSub (smul c u)

/-- L1 非空见证：LinearSubspaceSpec 结构存在有限可满足实例。 -/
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

/-- L1 非空见证：IdempotentLinearProj 结构存在有限可满足实例。 -/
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

/-- L1 定理：对投影像叠加零空间扰动后再次投影仍精确回到原像。 -/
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

/-- L1 定理：保零的幂等线性投影的不动点像集规范构成线性子空间。 -/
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

/-- L1 定理：交换加法群上任意可加幂等投影将每个状态直和分解为像分量与核分量，且像空间与核空间仅交于零元。 -/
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
    fun z hFix hKer => Eq.trans (Eq.symm hFix) hKer⟩⟩

/-- L1 多态母结构：检验子空间上的加性残差配对与正交核骨架。 -/
structure SubspaceResidualPairing (V : Type u) (G : Type v) (A : AdditiveCancelGroup G) where
  inTest : V → Prop
  vAdd : V → V → V
  pair : V → G
  pair_add : ∀ (u : V) (v : V), pair (vAdd u v) = A.add (pair u) (pair v)
  orthog : ∀ (v : V), inTest v → pair v = A.zero

/-- L1 非空见证：SubspaceResidualPairing 结构存在有限可满足实例。 -/
theorem subspaceResidualPairing_nonempty :
    Nonempty (SubspaceResidualPairing Int Int intAdditiveCancelGroup) :=
  ⟨{
    inTest := fun _ => (0 : Int) = 0
    vAdd := fun u v => u + v
    pair := fun _ => 0
    pair_add := fun _ _ => rfl
    orthog := fun _ _ => rfl
  }⟩

/-- L1 母定理：检验子空间内任意两模态之和在加性残差配对下仍精确为零元。 -/
theorem subspace_orthog_sum_zero
    (V : Type u) (G : Type v) (A : AdditiveCancelGroup G)
    (P : SubspaceResidualPairing V G A) (u : V) (v : V)
    (hu : P.inTest u) (hv : P.inTest v) :
    P.pair (P.vAdd u v) = A.zero :=
  Eq.trans (P.pair_add u v)
    (Eq.trans
      (congrArg (fun t => A.add t (P.pair v)) (P.orthog u hu))
      (Eq.trans (A.zero_add (P.pair v)) (P.orthog v hv)))

/-- L1 多态结构：检验子空间包含常数指示元时的离散正交总量守恒骨架（派生自 SubspaceResidualPairing）。 -/
structure ConstantModeConservationSpec (V : Type u) (G : Type v) (A : AdditiveCancelGroup G) where
  pairing : SubspaceResidualPairing V G A
  constMode : V
  netBalance : G
  const_in_test : pairing.inTest constMode
  const_pair_eq_balance : pairing.pair constMode = netBalance

/-- L1 非空见证：ConstantModeConservationSpec 结构存在有限可满足实例。 -/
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

/-- L1 定理：检验子空间包含常数模态且满足残差正交配对时，净平衡量精确为零元。 -/
theorem constant_mode_yields_conservation
    (V : Type u) (G : Type v) (A : AdditiveCancelGroup G)
    (C : ConstantModeConservationSpec V G A) :
    C.netBalance = A.zero :=
  Eq.trans (Eq.symm C.const_pair_eq_balance) (C.pairing.orthog C.constMode C.const_in_test)

/-- L1 多态结构：连通凸域上的凸泛函正权组合与对角归一化 Jensen 不等式骨架。 -/
structure ConnectedConvexSpec (X : Type u) (V : Type v) (O : OrderedValueDomain V) where
  inDom : X → Prop
  mix : X → X → X
  phi : X → V
  avgPhi : X → X → V
  dom_convex : ∀ (x : X) (y : X), inDom x → inDom y → inDom (mix x y)
  mix_diag : ∀ (x : X), inDom x → mix x x = x
  avg_diag : ∀ (x : X), inDom x → avgPhi x x = phi x
  jensen : ∀ (x : X) (y : X), inDom x → inDom y → O.le (phi (mix x y)) (avgPhi x y)

/-- L1 非空见证：ConnectedConvexSpec 结构存在满足对角归一化与严格分离的整数非负半轴实例。 -/
theorem connectedConvexSpec_nonempty :
    Nonempty (ConnectedConvexSpec Int Int intOrderedValueDomain) :=
  ⟨{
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
  }⟩

/-- L1 定理：在连通凸域内两点的凸组合保持入域且满足泛函不超加权均值。 -/
theorem connected_convex_jensen_bound
    (X : Type u) (V : Type v) (O : OrderedValueDomain V)
    (C : ConnectedConvexSpec X V O) (x : X) (y : X)
    (hx : C.inDom x) (hy : C.inDom y) :
    C.inDom (C.mix x y) ∧ O.le (C.phi (C.mix x y)) (C.avgPhi x y) :=
  ⟨C.dom_convex x y hx hy, C.jensen x y hx hy⟩

/-- L1 定理：连通凸域上的二元凸组合可迭代推广至四点二阶组合，同时保持入域并受二阶加权均值控制。 -/
theorem connected_convex_four_point_jensen
    (X : Type u) (V : Type v) (O : OrderedValueDomain V)
    (C : ConnectedConvexSpec X V O)
    (x1 : X) (x2 : X) (x3 : X) (x4 : X)
    (h1 : C.inDom x1) (h2 : C.inDom x2) (h3 : C.inDom x3) (h4 : C.inDom x4) :
    C.inDom (C.mix (C.mix x1 x2) (C.mix x3 x4)) ∧
    O.le (C.phi (C.mix (C.mix x1 x2) (C.mix x3 x4))) (C.avgPhi (C.mix x1 x2) (C.mix x3 x4)) :=
  connected_convex_jensen_bound X V O C (C.mix x1 x2) (C.mix x3 x4)
    (C.dom_convex x1 x2 h1 h2) (C.dom_convex x3 x4 h3 h4)

/-- L1 多态结构：有限维逼近子空间的最佳逼近误差下界。 -/
structure SubspaceApproxLowerBoundSpec (X : Type u) (V : Type v) (O : OrderedValueDomain V) where
  inSub : X → Prop
  distToTarget : X → V
  bestErr : V
  lower_bound : ∀ (u : X), inSub u → O.le bestErr (distToTarget u)

/-- L1 非空见证：SubspaceApproxLowerBoundSpec 结构存在有限可满足实例。 -/
theorem subspaceApproxLowerBoundSpec_nonempty :
    Nonempty (SubspaceApproxLowerBoundSpec Int Int intOrderedValueDomain) :=
  ⟨{
    inSub := fun _ => (0 : Int) = 0
    distToTarget := fun x => x * x
    bestErr := 0
    lower_bound := fun x _ => int_nonneg_sq x
  }⟩

/-- L1 定理：任何落入逼近子空间内的解，其相对目标之距均不可能严格小于该子空间最佳逼近下界。 -/
theorem subspace_approx_not_below_best_bound
    (X : Type u) (V : Type v) (O : OrderedValueDomain V)
    (B : SubspaceApproxLowerBoundSpec X V O) (u : X) (hIn : B.inSub u) :
    ¬ O.lt (B.distToTarget u) B.bestErr :=
  fun hLt => O.lt_not_le (B.distToTarget u) B.bestErr hLt (B.lower_bound u hIn)

/-- L1 定理：当总误差可分解为非负子空间切向分量与非负正交补下界之和时，构造性导出子空间最佳逼近误差下界结构。 -/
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

/-- L1 多态母结构：两算子复合次序非交换性与群值交换子偏差骨架。 -/
structure OperatorCommutatorSpec (X : Type u) (G : Type v) (A : AdditiveCancelGroup G) where
  opA : X → X
  opB : X → X
  stateDiff : X → X → G
  commutator : X → G
  comm_def : ∀ (u : X), commutator u = stateDiff (opB (opA u)) (opA (opB u))
  diff_zero_iff : ∀ (x : X) (y : X), stateDiff x y = A.zero ↔ x = y

/-- L1 非空见证：OperatorCommutatorSpec 结构存在非交换线性算子实例。 -/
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

/-- L1 母定理：当两算子在状态 u 处的复合交换子非零时，复合次序 B ∘ A 与 A ∘ B 在该点严格不等。 -/
theorem nonzero_commutator_breaks_operator_exchange
    (X : Type u) (G : Type v) (A : AdditiveCancelGroup G)
    (C : OperatorCommutatorSpec X G A) (u : X)
    (hComm : C.commutator u ≠ A.zero) :
    C.opB (C.opA u) ≠ C.opA (C.opB u) :=
  fun hEq =>
    hComm (Eq.trans (C.comm_def u) ((C.diff_zero_iff (C.opB (C.opA u)) (C.opA (C.opB u))).mpr hEq))

/-- L1 多态结构：算子步后分裂引起不动点偏移与步长耦合骨架（派生自算子复合交换子母结构）。 -/
structure PostStepSplittingSpec (X : Type u) (G : Type v) (A : AdditiveCancelGroup G) where
  comm : OperatorCommutatorSpec X G A
  uStar : X
  step_fixed : comm.opA uStar = uStar

/-- L1 非空见证：PostStepSplittingSpec 结构存在有限可满足实例。 -/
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

/-- L1 定理：若步后分裂算子 B 在原步进算子 A 的不动点处具有非零偏移，则原不动点被移出复合分裂算子 B ∘ A 的不动点集。 -/
theorem post_step_splitting_ejects_fixed_point
    (X : Type u) (G : Type v) (A : AdditiveCancelGroup G)
    (S : PostStepSplittingSpec X G A)
    (hNonZero : S.comm.stateDiff (S.comm.opB S.uStar) S.uStar ≠ A.zero) :
    S.comm.opB (S.comm.opA S.uStar) ≠ S.uStar :=
  fun hFix =>
    let hFilt : S.comm.opB S.uStar = S.uStar :=
      Eq.trans (congrArg S.comm.opB (Eq.symm S.step_fixed)) hFix
    hNonZero ((S.comm.diff_zero_iff (S.comm.opB S.uStar) S.uStar).mpr hFilt)

/-- L1 定理：若步进算子 A 与步后算子 B 在原不动点 uStar 处交换子非零，则滤波后状态 B(uStar) 亦不再为 A 的不动点。 -/
theorem post_step_commutator_breaks_step_invariance
    (X : Type u) (G : Type v) (A : AdditiveCancelGroup G)
    (S : PostStepSplittingSpec X G A)
    (hComm : S.comm.commutator S.uStar ≠ A.zero) :
    S.comm.opA (S.comm.opB S.uStar) ≠ S.comm.opB S.uStar :=
  fun hInv =>
    let hExch : S.comm.opB (S.comm.opA S.uStar) = S.comm.opA (S.comm.opB S.uStar) :=
      Eq.trans (congrArg S.comm.opB S.step_fixed) (Eq.symm hInv)
    nonzero_commutator_breaks_operator_exchange X G A S.comm S.uStar hComm hExch

/-- L1 多态结构：近似非结合加法载体及其结合余项。 -/
structure ApproxNonAssocAddSpec (F : Type u) (G : Type v) (A : AdditiveCancelGroup G) where
  oplus : F → F → F
  assocGap : F → F → F → G
  assoc_iff_zero_gap : ∀ (a : F) (b : F) (c : F), oplus (oplus a b) c = oplus a (oplus b c) ↔ assocGap a b c = A.zero

/-- L1 非空见证：ApproxNonAssocAddSpec 结构存在有限可满足实例。 -/
theorem approxNonAssocAddSpec_nonempty :
    Nonempty (ApproxNonAssocAddSpec Int Int intAdditiveCancelGroup) :=
  ⟨{
    oplus := fun a b => a + b
    assocGap := fun _ _ _ => 0
    assoc_iff_zero_gap := fun a b c => ⟨fun _ => rfl, fun _ => Int.add_assoc a b c⟩
  }⟩

/-- L1 定理：在近似算术载体上，当结合余项非零时，三元加法结合律失效。 -/
theorem approx_add_nonzero_gap_breaks_assoc
    (F : Type u) (G : Type v) (A : AdditiveCancelGroup G)
    (S : ApproxNonAssocAddSpec F G A) (a : F) (b : F) (c : F)
    (hGap : S.assocGap a b c ≠ A.zero) :
    S.oplus (S.oplus a b) c ≠ S.oplus a (S.oplus b c) :=
  fun hEq => hGap ((S.assoc_iff_zero_gap a b c).mp hEq)

-- L1.3：无物理时钟与无力学量的抽象点集区域配对、算子零核求和、采样振荡界与弯曲约束流形多步回缩

/-- L1 抽象空间区域载体：仅表示一般点集子域，不预设正体积等物理建模假设。 -/
abbrev AbstractRegion (Pt : Type u) : Type u := Pt → Prop

/-- L1 纯数学条件：给定抽象点集区域与算子，场映射在区域内逐点落入零核。 -/
abbrev ZeroOnRegion
    (Pt : Type u) (Val : Type v) (V : Type w) (O : OrderedValueDomain V)
    (inRegion : AbstractRegion Pt) (op : (Pt → Val) → Pt → V) (field : Pt → Val) : Prop :=
  ∀ (x : Pt), inRegion x → op field x = O.zero

/-- L1 定理：若算子在抽象区域上满足零核条件，则该区域内任意有限采样点列表的算子累加和恒等于零元（纯算子零核引理，零物理与学科绑定）。 -/
theorem zero_on_region_list_sum_zero
    (Pt : Type u) (Val : Type v) (V : Type w) (O : OrderedValueDomain V)
    (inReg : AbstractRegion Pt) (op : (Pt → Val) → Pt → V) (field : Pt → Val)
    (hZero : ZeroOnRegion Pt Val V O inReg op field)
    (pts : List Pt) (hPts : ∀ (p : Pt), List.Mem p pts → inReg p) :
    sumList V O (List.map (op field) pts) = O.zero :=
  sumList_all_zero V O (List.map (op field) pts) (fun y hy =>
    match mem_list_map_inv Pt V (op field) y pts hy with
    | ⟨p, hpMem, hfp⟩ => Eq.trans (Eq.symm hfp) (hZero p (hPts p hpMem)))

/-- L1 多态结构：有限采样点集非负与全域振荡下界分离骨架。 -/
structure SampledPositivitySpec (Pt : Type u) (V : Type v) (O : OrderedValueDomain V) where
  inDom : AbstractRegion Pt
  inSample : AbstractRegion Pt
  val : Pt → V
  oscBound : V
  sample_sub_dom : Subset Pt inSample inDom
  sample_nonneg : ∀ (s : Pt), inSample s → O.le O.zero (val s)
  dom_covered_by_sample : ∀ (x : Pt), inDom x → ∃ (s : Pt), inSample s ∧ O.le (val s) (O.add (val x) oscBound)

/-- L1 非空见证：SampledPositivitySpec 结构存在有限可满足实例。 -/
theorem sampledPositivitySpec_nonempty :
    Nonempty (SampledPositivitySpec Int Int intOrderedValueDomain) :=
  ⟨{
    inDom := fun x => (0 : Int) ≤ x
    inSample := fun x => (0 : Int) ≤ x
    val := fun x => x
    oscBound := 0
    sample_sub_dom := fun _ h => h
    sample_nonneg := fun _ h => h
    dom_covered_by_sample := fun x hx => ⟨x, ⟨hx, Eq.mp (congrArg (fun t => x ≤ t) (Eq.symm (Int.add_zero x))) (Int.le_refl x)⟩⟩
  }⟩

/-- L1 定理：采样点非负配合全域振荡余项界，仅推出任意内点值与振荡余项之和非负。 -/
theorem sampled_positivity_with_oscillation_bound
    (Pt : Type u) (V : Type v) (O : OrderedValueDomain V)
    (S : SampledPositivitySpec Pt V O) (x : Pt) (hx : S.inDom x) :
    O.le O.zero (O.add (S.val x) S.oscBound) :=
  match S.dom_covered_by_sample x hx with
  | ⟨s, hS, hOsc⟩ =>
    O.le_trans O.zero (S.val s) (O.add (S.val x) S.oscBound)
      (S.sample_nonneg s hS) hOsc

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

/-- L1 多态结构：抽象区域二元不交剖分上各子单元单光滑片边界差配对骨架（不预设内界面跳跃恒等式）。 -/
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

/-- L1 定义：二元分片剖分的外边界净迹差 u_R(p2) - u_L(p1)。 -/
abbrev piecewiseOuterBdry
    (Pt : Type u) (G : Type v) (A : AdditiveCancelGroup G)
    (P : PiecewiseJumpPairingSpec Pt G A) : G :=
  A.add (P.rightTrace P.p2) (A.neg (P.leftTrace P.p1))

/-- L1 定义：二元分片剖分的内界面间断跳跃项 u_R(p1) - u_L(p2)。 -/
abbrev piecewiseInnerJump
    (Pt : Type u) (G : Type v) (A : AdditiveCancelGroup G)
    (P : PiecewiseJumpPairingSpec Pt G A) : G :=
  A.add (P.rightTrace P.p1) (A.neg (P.leftTrace P.p2))

/-- L1 非空见证：PiecewiseJumpPairingSpec 结构存在满足两单元不交剖分的有限实例。 -/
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

/-- L1 定理：由二元不交剖分与单光滑片边界差恒等式，纯代数导出两单元代表点相异且分片之和等于外边界净差与内界面跳跃之和。 -/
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

/-- L1 定理：分片剖分上当内界面跳跃项为零元时，分片之和等于外边界净迹差。 -/
theorem piecewise_pairing_equals_outer_when_zero_jump
    (Pt : Type u) (G : Type v) (A : AdditiveCancelGroup G)
    (P : PiecewiseJumpPairingSpec Pt G A)
    (hZeroJump : piecewiseInnerJump Pt G A P = A.zero) :
    A.add (P.cellIntegral P.sub1) (P.cellIntegral P.sub2) = piecewiseOuterBdry Pt G A P :=
  Eq.trans (piecewise_telescoping_jump_identity Pt G A P).2
    (Eq.trans (congrArg (fun t => A.add (piecewiseOuterBdry Pt G A P) t) hZeroJump)
      (A.add_zero (piecewiseOuterBdry Pt G A P)))

/-- L1 定理：分片剖分上分片之和等于外边界净迹差，当且仅当内界面跳跃项为零元。 -/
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

/-- L1 多态结构：弯曲约束子流形上切向线性步的二阶曲率偏离与法向补偿回缩骨架。 -/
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

private theorem int_parabola_taylor (x : Int) (y : Int) (d : Int) :
    (y + 2 * x * d) + -((x + d) * (x + d)) = ((y + -(x * x)) + 0) + -(d * d) := by
  have h1 : d * x = x * d := Int.mul_comm d x
  have h2 : x * d + x * d = 2 * x * d := by
    calc x * d + x * d = (1 + 1) * (x * d) := by rw [Int.add_mul, Int.one_mul]
      _ = 2 * (x * d) := rfl
      _ = 2 * x * d := Eq.symm (Int.mul_assoc 2 x d)
  have hsq : (x + d) * (x + d) = x * x + 2 * x * d + d * d := by
    rw [Int.add_mul, Int.mul_add, Int.mul_add, h1]
    omega
  rw [hsq]
  omega

/-- L1 非空见证：ManifoldRetractionSpec 结构存在弯曲抛物线水平集 y - x^2 = 0 上的精确实例。 -/
theorem manifoldRetractionSpec_nonempty :
    Nonempty (ManifoldRetractionSpec (Int × Int) Int intAdditiveCancelGroup) :=
  ⟨{
    constraint := fun u => u.2 + -(u.1 * u.1)
    tangentStep := fun u d => (u.1 + d.1, u.2 + 2 * u.1 * d.1)
    dConstraint := fun _ _ => 0
    curvRemainder := fun _ d => -(d.1 * d.1)
    retract := fun u d => (u.1 + d.1, u.2 + 2 * u.1 * d.1 + d.1 * d.1)
    taylor_tangent_step := fun u d => int_parabola_taylor u.1 u.2 d.1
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

/-- L1 定理：在弯曲约束流形上，即使从零集出发且沿切空间零核方向更新，非零二阶曲率余项仍必然迫使线性切向步脱离流形。 -/
theorem tangent_step_drifts_off_curved_manifold
    (X : Type u) (G : Type v) (A : AdditiveCancelGroup G)
    (M : ManifoldRetractionSpec X G A) (u : X) (d : X)
    (hOn : M.constraint u = A.zero)
    (hTan : M.dConstraint u d = A.zero)
    (hCurv : M.curvRemainder u d ≠ A.zero) :
    M.constraint (M.tangentStep u d) ≠ A.zero :=
  fun hStillOn =>
    hCurv (Eq.trans (Eq.symm (manifold_tangent_eval_on_kernel X G A M u d hOn hTan)) hStillOn)

/-- L1 定理：对切向零核步施加抵消二阶曲率余项的法向回缩后，新状态经代数消去精确留于约束零集。 -/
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

/-- L1 计算：在约束子流形上沿有限步方向列表连续执行法向补偿回缩轨迹。 -/
def runRetractedSteps
    (X : Type u) (G : Type v) (A : AdditiveCancelGroup G)
    (M : ManifoldRetractionSpec X G A) : X → List X → X
  | u, [] => u
  | u, d :: rest => runRetractedSteps X G A M (M.retract u d) rest

/-- L1 定义：有限步方向列表在回缩轨迹每一步均落入当前点的切空间零核。 -/
def RetractedStepsTangent
    (X : Type u) (G : Type v) (A : AdditiveCancelGroup G)
    (M : ManifoldRetractionSpec X G A) : X → List X → Prop
  | _, [] => True
  | u, d :: rest =>
    M.dConstraint u d = A.zero ∧ RetractedStepsTangent X G A M (M.retract u d) rest

/-- L1 定理：从约束零集出发，沿任意有限切空间零核步序列连续执行法向补偿回缩后，终点状态仍精确保持在弯曲约束子流形上。 -/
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

/-- L1 有限反例（无除法整式表示）：弯曲抛物线流形 y = x^2 上两点的弦中点脱离流形。 -/
theorem curved_parabola_chord_off_manifold_counterexample :
    ∃ (x1 y1 x2 y2 xm ym : Int),
      y1 = x1 * x1 ∧
      y2 = x2 * x2 ∧
      xm + xm = x1 + x2 ∧
      ym + ym = y1 + y2 ∧
      ym ≠ xm * xm :=
  ⟨-1, 1, 1, 1, 0, 1, ⟨by decide, ⟨by decide, ⟨by decide, ⟨by decide, by decide⟩⟩⟩⟩⟩

-- L1.4：多态度量、强制子水平集桥接、逆稳定、舍入摄动误差上界与指标族一致收敛

/-- L1 多态度量公理。 -/
abbrev IsMetric
    (α : Type u) (V : Type v) (O : OrderedValueDomain V) (d : α → α → V) : Prop :=
  (∀ (x : α) (y : α), O.le O.zero (d x y)) ∧
  (∀ (x : α) (y : α), d x y = O.zero ↔ x = y) ∧
  (∀ (x : α) (y : α), d x y = d y x) ∧
  (∀ (x : α) (y : α) (z : α), O.le (d x z) (O.add (d x y) (d y z)))

/-- L1：多态泛函单步不增仅推出新状态仍属于初值子水平集。 -/
abbrev SublevelStep
    (α : Type u) (V : Type v) (O : OrderedValueDomain V)
    (dom : α → Prop) (phi : α → V) (u1 : α) (u0 : α) : Prop :=
  dom u0 ∧ dom u1 ∧ O.le (phi u1) (phi u0)

/-- L1 定理：由初末状态入域与泛函不增构造单步子水平集保持见证。 -/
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

/-- L1 非空见证：CoerciveBridge 结构存在有限可满足实例。 -/
theorem coerciveBridge_nonempty : Nonempty (CoerciveBridge Int Int intOrderedValueDomain) :=
  ⟨{
    dom := fun x => (0 : Int) ≤ x
    phi := fun x => x * x
    err := fun x => x * x
    gap := fun v => v
    gap_mono := int_mul_one_le_mono
    err_le_gap := fun u _ => Int.le_refl (u * u)
  }⟩

/-- L1 定理：泛函子水平集保持配合显式单调强制转换条件推出误差上界。 -/
theorem coercive_sublevel_to_error_bound
    (α : Type u) (V : Type v) (O : OrderedValueDomain V)
    (B : CoerciveBridge α V O) (u0 : α) (u1 : α)
    (hStep : SublevelStep α V O B.dom B.phi u1 u0) :
    O.le (B.err u1) (B.gap (B.phi u0)) :=
  O.le_trans (B.err u1) (B.gap (B.phi u1)) (B.gap (B.phi u0))
    (B.err_le_gap u1 hStep.2.1)
    (B.gap_mono (B.phi u1) (B.phi u0) hStep.2.2)

/-- L1 反例：缺乏误差强制转换条件时，泛函严格下降不能推出误差满足给定上界。 -/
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

/-- L1 多态结构：离散算子逆有界性（真实关联状态空间度量 d、参考状态 uRef 与残差度量）。 -/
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

/-- L1 非空见证：InverseStability 结构存在满足度量公理的有限可满足实例。 -/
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

/-- L1 定理：由离散算子逆有界性与局部截断残差界共同推出离散解误差上界。 -/
theorem discrete_error_upper_bound
    (α : Type u) (V : Type v) (O : OrderedValueDomain V)
    (S : InverseStability α V O) (u : α) (resBound : V)
    (hDom : S.dom u) (hRes : O.le (S.resNorm u) resBound) :
    O.le (S.dist u S.uRef) (S.gain resBound) :=
  O.le_trans (S.dist u S.uRef) (S.gain (S.resNorm u)) (S.gain resBound)
    (S.err_le_gain_res u hDom)
    (S.gain_mono (S.resNorm u) resBound hRes)

/-- L1 反例：无单射条件时，残差为零不能推出解唯一。 -/
theorem zero_residual_nonunique_counterexample :
    ∃ (R : Int → Int) (u uStar : Int),
      R u = 0 ∧ R uStar = 0 ∧ u ≠ uStar :=
  ⟨fun x => x * (x + -1), 0, 1, ⟨by decide, ⟨by decide, by decide⟩⟩⟩

/-- L1 多态结构：参数化离散族上的一致逆稳定增益控制。 -/
structure UniformMeshConvergenceSpec (Idx : Type w) (V : Type v) (O : OrderedValueDomain V) where
  err : Idx → V
  res : Idx → V
  resBound : Idx → V
  unifGain : V → V
  gain_zero : unifGain O.zero = O.zero
  gain_mono : ∀ (a : V) (b : V), O.le a b → O.le (unifGain a) (unifGain b)
  res_le_bound : ∀ (k : Idx), O.le (res k) (resBound k)
  unif_stab : ∀ (k : Idx), O.le (err k) (unifGain (res k))

/-- L1 非空见证：UniformMeshConvergenceSpec 结构存在有限可满足实例。 -/
theorem uniformMeshConvergenceSpec_nonempty :
    Nonempty (UniformMeshConvergenceSpec Nat Int intOrderedValueDomain) :=
  ⟨{
    err := fun _ => 0
    res := fun _ => 0
    resBound := fun _ => 0
    unifGain := fun v => v
    gain_zero := rfl
    gain_mono := int_mul_one_le_mono
    res_le_bound := fun _ => Int.le_refl 0
    unif_stab := fun _ => Int.le_refl 0
  }⟩

/-- L1 定理：跨指标族一致单调保零逆稳定配合残差界，推出全域一致误差界。 -/
theorem uniform_mesh_family_error_bound
    (Idx : Type w) (V : Type v) (O : OrderedValueDomain V)
    (U : UniformMeshConvergenceSpec Idx V O) (k : Idx) :
    O.le (U.err k) (U.unifGain (U.resBound k)) :=
  O.le_trans (U.err k) (U.unifGain (U.res k)) (U.unifGain (U.resBound k))
    (U.unif_stab k) (U.gain_mono (U.res k) (U.resBound k) (U.res_le_bound k))

/-- L1 定理：当指标化离散逆稳定族的逐网增益受统一单调保零函数支配时，构造性导出一致收敛规格并给出全域一致误差上界。 -/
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
    ∃ (U : UniformMeshConvergenceSpec Idx V O),
      U.err k = (family k).dist (sol k) (family k).uRef ∧
      O.le (U.err k) (U.unifGain (resBound k)) :=
  let U : UniformMeshConvergenceSpec Idx V O := {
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
  ⟨U, ⟨rfl, uniform_mesh_family_error_bound Idx V O U k⟩⟩

/-- L1 无穷域构造性反例：无穷论域上的逐点收敛量词次序不蕴含一致收敛量词次序。 -/
theorem pointwise_not_uniform_quantifier_order :
    ∃ (Close : Nat → Nat → Prop),
      (∀ (x : Nat), ∃ (N : Nat), ∀ (n : Nat), N ≤ n → Close x n) ∧
      ¬ (∃ (N : Nat), ∀ (x : Nat), ∀ (n : Nat), N ≤ n → Close x n) :=
  ⟨fun x n => x ≤ n,
   ⟨fun x => ⟨x, fun _ hNn => hNn⟩,
    fun ⟨N, hUnif⟩ => nat_succ_not_le_self N (hUnif (Nat.succ N) N (Nat.le_refl N))⟩⟩

/-- L1 无穷网格族构造性反例：逐网逆稳定但增益随加密发散时，残差趋零不蕴含误差趋零。 -/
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

/-- L1 定理：在非结合近似算术载体与离散逆稳定共同作用下，非零结合余项破坏结合律，且带舍入松弛的残差界仍导出受控误差上界。 -/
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
-- L2H：理性连续介质建模假设分支（L2H.1 无本构开放端口收支与标架对称 -> L2H.2 单场本构可逆/耗散端口插入闭合 -> L2H.3 末端多尺度与受限定条件约化叶节点；与 L2E 互不引用）
-- =====================================================================

-- L2H.1：无本构开放端口控制体广延量收支、奇异面跳跃与惯性标架解耦（严禁早绑状态本构、熵、耗散、多相或工况约化）

/-- L2H 可选建模假设载体：正体积有限控制区域（真实绑定抽象点集与非空点见证，零孤立死字段）。 -/
structure PositiveVolumeRegion (Pt : Type u) (V : Type v) (O : OrderedValueDomain V) where
  inRegion : AbstractRegion Pt
  samplePt : Pt
  sample_in : inRegion samplePt
  volOf : AbstractRegion Pt → V
  vmin : V
  vmin_pos : O.lt O.zero vmin
  vol_ge_vmin : O.le vmin (volOf inRegion)

/-- L2H 非空见证：PositiveVolumeRegion 结构存在有限可满足实例。 -/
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

/-- L2H 定理：正体积有限控制区域的体积严格不等于零元。 -/
theorem positiveVolumeRegion_vol_ne_zero
    (Pt : Type u) (V : Type v) (O : OrderedValueDomain V)
    (R : PositiveVolumeRegion Pt V O) :
    R.volOf R.inRegion ≠ O.zero :=
  fun hZero =>
    O.lt_not_le O.zero O.zero
      (Eq.mp (congrArg (fun t => O.lt O.zero t) hZero)
        (O.lt_of_lt_of_le O.zero R.vmin (R.volOf R.inRegion) R.vmin_pos R.vol_ge_vmin))
      (O.le_refl O.zero)

/-- L2H 可选建模假设载体：不交剖分有限控制体广延量可加与单值反对称界面通量平衡假设（零伽利略依赖）。 -/
structure PartitionedAdditiveBalanceHyp
    (Pt : Type u) (V : Type v) (O : OrderedValueDomain V)
    (G : Type w) (A : AdditiveCancelGroup G) where
  reg1 : PositiveVolumeRegion Pt V O
  reg2 : PositiveVolumeRegion Pt V O
  disjoint_regs : Disjoint Pt reg1.inRegion reg2.inRegion
  extOf : AbstractRegion Pt → G
  ifaceFlux : G
  bal1 : G
  bal2 : G
  additive : extOf (DisjointUnion Pt reg1.inRegion reg2.inRegion) = A.add (extOf reg1.inRegion) (extOf reg2.inRegion)
  bal1_def : bal1 = A.add (extOf reg1.inRegion) ifaceFlux
  bal2_def : bal2 = A.add (extOf reg2.inRegion) (A.neg ifaceFlux)

/-- L2H 非空见证：PartitionedAdditiveBalanceHyp 结构存在有限可满足实例。 -/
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
    ifaceFlux := 1
    bal1 := 1
    bal2 := -1
    additive := rfl
    bal1_def := rfl
    bal2_def := rfl
  }⟩

/-- L2H 定理：合并相邻不交控制体时，公共界面单值反对称通量精确抵消，总收支等于合并域广延量（无需伽利略假设）。 -/
theorem adjacent_control_volume_flux_cancels
    (Pt : Type u) (V : Type v) (O : OrderedValueDomain V)
    (G : Type w) (A : AdditiveCancelGroup G)
    (H : PartitionedAdditiveBalanceHyp Pt V O G A) :
    A.add H.bal1 H.bal2 = H.extOf (DisjointUnion Pt H.reg1.inRegion H.reg2.inRegion) :=
  Eq.trans
    (congrArg (fun t => A.add t H.bal2) H.bal1_def)
    (Eq.trans
      (congrArg (fun t => A.add (A.add (H.extOf H.reg1.inRegion) H.ifaceFlux) t) H.bal2_def)
      (Eq.trans
        (antisymmetric_pair_sum_cancels G A (H.extOf H.reg1.inRegion) (H.extOf H.reg2.inRegion) H.ifaceFlux)
        (Eq.symm H.additive)))

/-- L2H 定理：两不交正体积控制体在公共奇异面携带任意双侧通量 f1、f2 时，两控制体代表点相异且体积非零，合并净平衡等于并域广延量当且仅当界面通量跳跃 f1 + f2 为零元。 -/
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

/-- L2H 开放端口装配态射：将任意本构状态下的单值界面通量算子插入不交正体积控制体开放通量端口，生成满足广延量收支平衡的实例。 -/
def plugOpenFluxPort
    (Pt : Type u) (State : Type u) (V : Type v) (O : OrderedValueDomain V)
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
    ifaceFlux := fluxPort u
    bal1 := A.add (extOf reg1.inRegion) (fluxPort u)
    bal2 := A.add (extOf reg2.inRegion) (A.neg (fluxPort u))
    additive := hAdd
    bal1_def := rfl
    bal2_def := rfl
  }

/-- L2H 定理：任意下游本构通量算子插入 L2H.1 开放通量端口后，自动继承相邻控制体界面通量精确对消与并域广延量守恒。 -/
theorem open_port_flux_insertion_conserves
    (Pt : Type u) (State : Type u) (V : Type v) (O : OrderedValueDomain V)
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
  adjacent_control_volume_flux_cancels Pt V O G A
    (plugOpenFluxPort Pt State V O G A reg1 reg2 hDisj extOf hAdd fluxPort u)

/-- L2H 辅助函数：多态交换整环上的缩放内能 I(M, Q, twoE) = M * twoE - Q * Q。 -/
abbrev scaledInternalEnergy (R : Type u) (D : IntegralDomain R) (mass : R) (mom : R) (twoE : R) : R :=
  D.add (D.mul mass twoE) (D.neg (D.mul mom mom))

/-- L2H 可选建模假设载体：多态交换整环上的正质量伽利略平移与质量—动量—倍能量状态假设。 -/
structure GalileanParallelAxisHyp
    (R : Type u) (D : IntegralDomain R) (O : OrderedValueDomain R) where
  mass : R
  mom : R
  twoE : R
  shift : R
  momBoosted : R
  twoEBoosted : R
  zero_compat : O.zero = D.zero
  mass_pos : O.lt O.zero mass
  mom_shift_law : momBoosted = D.add mom (D.mul mass shift)
  energy_shift_law : twoEBoosted = D.add (D.add twoE (D.mul (D.add mom mom) shift)) (D.mul mass (D.mul shift shift))

/-- L2H 非空见证：GalileanParallelAxisHyp 结构存在有限可满足实例。 -/
theorem galileanParallelAxisHyp_nonempty :
    Nonempty (GalileanParallelAxisHyp Int intIntegralDomain intOrderedValueDomain) :=
  ⟨{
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

/-- L2H 定理：在多态整环伽利略平移假设下，质量在整环意义下非零，且缩放内能 I = M*(2E) - Q^2 严格保持不变。 -/
theorem galilean_scaled_internal_energy_invariant
    (R : Type u) (D : IntegralDomain R) (O : OrderedValueDomain R)
    (H : GalileanParallelAxisHyp R D O) :
    H.mass ≠ D.zero ∧
    scaledInternalEnergy R D H.mass H.momBoosted H.twoEBoosted =
      scaledInternalEnergy R D H.mass H.mom H.twoE :=
  ⟨fun hM0 =>
     O.lt_not_le O.zero O.zero
       (Eq.mp (congrArg (fun t => O.lt O.zero t) (Eq.trans hM0 (Eq.symm H.zero_compat))) H.mass_pos)
       (O.le_refl O.zero),
   Eq.trans
     (congrArg (fun x => scaledInternalEnergy R D H.mass x H.twoEBoosted) H.mom_shift_law)
     (Eq.trans
       (congrArg (fun y => scaledInternalEnergy R D H.mass (D.add H.mom (D.mul H.mass H.shift)) y) H.energy_shift_law)
       (domain_galilean_expand R D H.mass H.mom H.twoE H.shift))⟩

/-- L2H 可选建模假设载体：运动奇异面法向动量平衡母假设（基于 L1 整环，显式保留界面应力源项端口，不内嵌 j ≠ 0 工况）。 -/
structure MovingSurfaceJumpHyp
    (R : Type u) (D : IntegralDomain R) (O : OrderedValueDomain R) where
  rho1 : R
  rho2 : R
  j : R
  dp : R
  surfaceSource : R
  zero_compat : O.zero = D.zero
  rho1_pos : O.lt O.zero rho1
  rho2_pos : O.lt O.zero rho2
  jump_balance :
    D.mul (D.mul (D.add dp surfaceSource) rho1) rho2 =
    D.mul (D.mul j j) (D.add rho1 (D.neg rho2))

/-- L2H 非空见证：MovingSurfaceJumpHyp 结构存在有限可满足实例。 -/
theorem movingSurfaceJumpHyp_nonempty :
    Nonempty (MovingSurfaceJumpHyp Int intIntegralDomain intOrderedValueDomain) :=
  ⟨{
    rho1 := 2
    rho2 := 1
    j := 0
    dp := 0
    surfaceSource := 0
    zero_compat := rfl
    rho1_pos := by decide
    rho2_pos := by decide
    jump_balance := by decide
  }⟩

/-- L2H 定理：在运动奇异面法向动量平衡母假设下，两相密度在整环意义下非零；若界面应力源项为零、跨面质量通量非零且两相密度不等，则法向压力跳跃必非零。 -/
theorem sourceless_nonzero_flux_pressure_jump
    (R : Type u) (D : IntegralDomain R) (O : OrderedValueDomain R)
    (H : MovingSurfaceJumpHyp R D O)
    (hNoSource : H.surfaceSource = D.zero)
    (hFlux : H.j ≠ D.zero)
    (hDensityDiff : D.add H.rho1 (D.neg H.rho2) ≠ D.zero) :
    H.rho1 ≠ D.zero ∧ H.rho2 ≠ D.zero ∧ H.dp ≠ D.zero :=
  ⟨fun hR1 =>
     O.lt_not_le O.zero O.zero
       (Eq.mp (congrArg (fun t => O.lt O.zero t) (Eq.trans hR1 (Eq.symm H.zero_compat))) H.rho1_pos)
       (O.le_refl O.zero),
   ⟨fun hR2 =>
      O.lt_not_le O.zero O.zero
        (Eq.mp (congrArg (fun t => O.lt O.zero t) (Eq.trans hR2 (Eq.symm H.zero_compat))) H.rho2_pos)
        (O.le_refl O.zero),
    fun hDpZero =>
      let hSumZero : D.add H.dp H.surfaceSource = D.zero :=
        Eq.trans (congrArg (fun t => D.add t H.surfaceSource) hDpZero)
          (Eq.trans (congrArg (fun t => D.add D.zero t) hNoSource) (D.add_zero D.zero))
      let hLhsZero : D.mul (D.mul (D.add H.dp H.surfaceSource) H.rho1) H.rho2 = D.zero :=
        Eq.trans
          (congrArg (fun t => D.mul (D.mul t H.rho1) H.rho2) hSumZero)
          (Eq.trans (congrArg (fun t => D.mul t H.rho2) (D.mul_zero_left H.rho1)) (D.mul_zero_left H.rho2))
      let hRhsZero : D.mul (D.mul H.j H.j) (D.add H.rho1 (D.neg H.rho2)) = D.zero :=
        Eq.trans (Eq.symm H.jump_balance) hLhsZero
      match D.no_zero_divisors (D.mul H.j H.j) (D.add H.rho1 (D.neg H.rho2)) hRhsZero with
      | Or.inl hJ2Zero =>
        match D.no_zero_divisors H.j H.j hJ2Zero with
        | Or.inl hJ0 => hFlux hJ0
        | Or.inr hJ0 => hFlux hJ0
      | Or.inr hDiff0 => hDensityDiff hDiff0⟩⟩

-- L2H.2：单场本构端口闭合（可测状态本构单值分解、可逆零耗散宇称、半正定耗散输运与凸数学熵开放端口插入）

/-- L2H 可选建模假设载体：单场可测状态本构单值闭合假设（同时覆盖固体应力—应变本构、流体物态方程与电磁介电本构，与耗散输运解耦并绑定控制区域）。 -/
structure MeasurableEosClosureHyp
    (Pt : Type u) (X : Type u) (Z : Type u) (Y : Type u)
    (V : Type v) (O : OrderedValueDomain V) where
  region : PositiveVolumeRegion Pt V O
  stateField : Pt → X
  obsState : X → Z
  eosRel : Z → Y → Prop
  eos_exists : ∀ (p : Pt), region.inRegion p → ∃ (y : Y), eosRel (obsState (stateField p)) y
  eos_unique : ∀ (p : Pt) (y1 : Y) (y2 : Y),
    region.inRegion p → eosRel (obsState (stateField p)) y1 → eosRel (obsState (stateField p)) y2 → y1 = y2

/-- L2H 非空见证：MeasurableEosClosureHyp 结构存在有限可满足实例。 -/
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

/-- L2H 定理：在可测状态本构单值闭合假设下，区域内任意两点只要可测状态相同，即存在唯一共享物态输出同时闭合两点（本构映射经由可测状态唯一分解）。 -/
theorem measurable_eos_factors_through_obs_state
    (Pt : Type u) (X : Type u) (Z : Type u) (Y : Type u)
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

/-- L2H 定理：在可测状态本构单值闭合假设下，物态性质谓词经由可测状态映射满足 L0 商映射拉回分解，且在控制区域内存在满足等价于全称满足。 -/
theorem measurable_eos_induces_factors_through
    (Pt : Type u) (X : Type u) (Z : Type u) (Y : Type u)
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


/-- L2H 可选建模假设载体：半正定耗散输运算子符号假设（兼容各向同性/张量黏性、热传导与电阻率）。 -/
structure SemidefiniteTransportHyp
    (Pt : Type u) (V : Type v) (O : OrderedValueDomain V) where
  region : PositiveVolumeRegion Pt V O
  dissRate : Pt → V
  diss_nonneg : ∀ (p : Pt), region.inRegion p → O.le O.zero (dissRate p)

/-- L2H 非空见证：SemidefiniteTransportHyp 结构存在有限可满足实例。 -/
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

/-- L2H 定理：在半正定耗散输运假设下，区域内任意有限采样点列表的总耗散累加和必非负，且任意节点局部耗散受总耗散支配（总耗散为零元时各节点局部耗散必全为零元）。 -/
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

/-- L2H 定理：在可逆零耗散分支（区域内局部耗散率恒为零元）下，半正定输运假设退化为任意有限节点列表积分耗散精确等于零元（覆盖无黏可逆流动与超弹性可逆固体）。 -/
theorem reversible_transport_zero_integrated_dissipation
    (Pt : Type u) (V : Type v) (O : OrderedValueDomain V)
    (H : SemidefiniteTransportHyp Pt V O)
    (hRev : ∀ (p : Pt), H.region.inRegion p → H.dissRate p = O.zero)
    (pts : List Pt) (hPts : ∀ (p : Pt), List.Mem p pts → H.region.inRegion p) :
    sumList V O (List.map H.dissRate pts) = O.zero :=
  zero_on_region_list_sum_zero Pt Pt V O H.region.inRegion (fun _ p => H.dissRate p) (fun p => p) hRev pts hPts

/-- L2H 可选建模假设载体：正面可测凸数学熵对与耗散不等式假设。 -/
structure ConvexEntropyDissipationHyp
    (X : Type u) (V : Type v) (O : OrderedValueDomain V) where
  convexEntropy : ConnectedConvexSpec X V O
  u0 : X
  u1 : X
  u0_adm : convexEntropy.inDom u0
  u1_adm : convexEntropy.inDom u1
  step_dissip : O.le (convexEntropy.phi u1) (convexEntropy.phi u0)

/-- L2H 非空见证：ConvexEntropyDissipationHyp 结构存在满足对角归一化凸熵的实例。 -/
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

/-- L2H 定理：凸数学熵耗散假设推出新状态处于初值熵泛函子水平集且两点凸组合熵受均值控制。 -/
theorem convex_entropy_step_dissipates
    (X : Type u) (V : Type v) (O : OrderedValueDomain V)
    (H : ConvexEntropyDissipationHyp X V O) :
    SublevelStep X V O H.convexEntropy.inDom H.convexEntropy.phi H.u1 H.u0 ∧
    O.le (H.convexEntropy.phi (H.convexEntropy.mix H.u0 H.u1)) (H.convexEntropy.avgPhi H.u0 H.u1) :=
  ⟨⟨H.u0_adm, ⟨H.u1_adm, H.step_dissip⟩⟩,
   H.convexEntropy.jensen H.u0 H.u1 H.u0_adm H.u1_adm⟩

/-- L2H 开放端口本构闭合定理：将单场本构通量算子 fluxLaw 在演化态 hEnt.u1 处无损插入 L2H.1 开放控制体通量端口，并联立半正定耗散输运、凸数学熵单步耗散与共享定义域及熵泛函的 L1 强制转换桥接，由同一演化态同步导出并域广延量精确守恒、有限节点总耗散非负支配、初值熵子水平集保持及末态解误差强制上界。 -/
theorem coupled_balance_transport_entropy_error_bound
    (Pt : Type u) (X : Type u) (V : Type v) (O : OrderedValueDomain V)
    (G : Type w) (A : AdditiveCancelGroup G)
    (reg1 : PositiveVolumeRegion Pt V O) (reg2 : PositiveVolumeRegion Pt V O)
    (hDisj : Disjoint Pt reg1.inRegion reg2.inRegion)
    (extOf : AbstractRegion Pt → G)
    (hAdd : extOf (DisjointUnion Pt reg1.inRegion reg2.inRegion) =
      A.add (extOf reg1.inRegion) (extOf reg2.inRegion))
    (fluxLaw : X → G)
    (hTrans : SemidefiniteTransportHyp Pt V O)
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
     ⟨hEntRes.1,
      Eq.mp (congrArg (fun f => O.le (hBridge.err hEnt.u1) (hBridge.gap (f hEnt.u0))) hPhiEq) hErrBridge⟩⟩⟩⟩

-- L2H.3：末端多尺度代表体元窗口与受限定工况约化叶节点（严禁倒灌 L2H.1 与 L2H.2 上游通用基础）

/-- L2H 可选建模假设载体：正测度代表体元（REV）平均场三尺度分离假设（微观尺度 < REV 下界 ≤ 控制体体积 ≤ 宏观尺度）。 -/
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

/-- L2H 非空见证：PositiveMeasureRevHyp 结构存在满足三尺度分离的实例。 -/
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

/-- L2H 定理：显式正测度 REV 三尺度分离假设严格排除低于代表体元下界、超宏观上界或趋零的点态退化。 -/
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

/-- L2H 可选建模假设载体：末端受限定工况约化叶节点假设（母平衡系统在区域约束残差归零前提下单向导出约化控制方程，统一覆盖等容无散、平面应变、准静态电磁等特定工况简化，严禁倒灌至上游通用收支与本构层）。 -/
structure GuardedRegimeReductionHyp
    (Sys : Type u) (Pt : Type v) (Val : Type v) (V : Type w) (O : OrderedValueDomain V) where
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

/-- L2H 非空见证：GuardedRegimeReductionHyp 结构存在有限可满足实例。 -/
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

/-- L2H 定理：当母平衡与约化限定条件同时成立时，受限定工况约化单向导出约化控制方程成立、控制体体积非零，且区域内任意有限采样点列表的约化约束残差累加和恒为零元。 -/
theorem guarded_regime_reduction_forward
    (Sys : Type u) (Pt : Type v) (Val : Type v) (V : Type w) (O : OrderedValueDomain V)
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

/-- L2H 有限反例：受限定约化子模型的派生方程成立不反推真实母系统满足约化限定条件（阻断以约化方程残差归零循环反证约化假设成立）。 -/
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
-- L2E：无物理只读观测辨识、受控消融归因、验证分离与全周期摊销评测旁路（L2E.1 -> L2E.2 -> L2E.3 -> L2E.4；与 L2H 互不引用）
-- =====================================================================

/-- L2E 推论：多个检验器共享同一有损观测表征时，其全称合取仍经该映射分解且无法区分同像异质样本。 -/
theorem same_repr_multi_checker_nonseparable
    (Idx : Type w) (X : Type u) (R : Type v)
    (C : ManyToOneChannel X R) (checkers : Idx → X → Prop)
    (hEach : ∀ (i : Idx), FactorsThrough X R C.proj (checkers i)) :
    ¬ (∀ (x : X), (∀ (i : Idx), checkers i x) ↔ C.target x) :=
  many_to_one_indistinguishable X R C (fun x => ∀ (i : Idx), checkers i x)
    (factorsThrough_indexed_forall Idx X R C.proj checkers hEach)

/-- L2E 定理：若观测通道映射满足单射性，则任意目标谓词均可经由该观测通道拉回分解（恢复可辨识性）。 -/
theorem injective_channel_restores_factors_through
    (X : Type u) (R : Type v) (proj : X → R) (target : X → Prop)
    (hInj : Injective X R proj) :
    FactorsThrough X R proj target :=
  ⟨fun r => ∃ (y : X), proj y = r ∧ target y,
   fun x =>
     ⟨fun hx => ⟨x, ⟨rfl, hx⟩⟩,
      fun ⟨y, hyEq, hyT⟩ => Eq.mp (congrArg target (hInj y x hyEq)) hyT⟩⟩

/-- L2E 结构：零状态写回的只读观测旁路（单步演化与诊断读出严格解耦，观测频次不改写本体演化轨迹）。 -/
structure ReadOnlyObservationChannel (State : Type u) (Obs : Type v) where
  evolve : State → State
  observe : State → Obs
  stepWithDiag : Bool → State → State × Option Obs
  zero_feedback :
    ∀ (emit : Bool) (s : State),
      (stepWithDiag emit s).1 = evolve s ∧
      (emit = true → (stepWithDiag emit s).2 = some (observe (evolve s)))

/-- L2E 非空见证：ReadOnlyObservationChannel 结构存在有限可满足实例。 -/
theorem readOnlyObservationChannel_nonempty :
    Nonempty (ReadOnlyObservationChannel Int Int) :=
  ⟨{
    evolve := fun s => s + 1
    observe := fun s => s
    stepWithDiag := fun emit s => (s + 1, if emit then some (s + 1) else none)
    zero_feedback := fun emit s =>
      ⟨rfl, fun hEmit => by cases hEmit; rfl⟩
  }⟩

/-- L2E 辅助函数：纯本体演化算子执行 n 步迭代。 -/
def iterateEvolution (State : Type u) (evolve : State → State) : Nat → State → State
  | 0, s => s
  | Nat.succ k, s => iterateEvolution State evolve k (evolve s)

/-- L2E 辅助函数：按给定诊断发射布尔表 sched 执行只读观测旁路步进。 -/
def runDiagnosticSchedule
    (State : Type u) (Obs : Type v) (Ch : ReadOnlyObservationChannel State Obs) :
    List Bool → State → State
  | [], s => s
  | emit :: rest, s => runDiagnosticSchedule State Obs Ch rest (Ch.stepWithDiag emit s).1

/-- L2E 定理：只读零回灌观测旁路在任意诊断输出时刻表下，终态严格等于同等步数的无诊断本体演化（轨迹与诊断频次完全无关）。 -/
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

/-- L2E 有限反例：当诊断或重映反馈向状态演化写回非零扰动时，同等步数的不同诊断频次表产生严格分叉的终态轨迹。 -/
theorem feedback_perturbation_breaks_schedule_invariance_witness :
    ∃ (stepWithFeedback : Bool → Int → Int) (s0 : Int),
      List.foldl (fun st emit => stepWithFeedback emit st) s0 [true, true] ≠
      List.foldl (fun st emit => stepWithFeedback emit st) s0 [false, false] :=
  ⟨fun emit s => if emit then s + 1 else s, 0, by decide⟩

/-- L2E 结构：复合假设与多辅助通道观测失配及单因子受控消融包。 -/
structure HolisticAblationBundle (U : Type u) (A : Type v) (Idx : Type w) (Obs : Type u) where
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

/-- L2E 非空见证：HolisticAblationBundle 结构存在有限可满足实例。 -/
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

/-- L2E 定理：复合假设与辅助通道观测失配仅否定二者合取，不可无独立消融便单向归因于上位假设。 -/
theorem holistic_mismatch_negates_conjunction
    (U : Type u) (A : Type v) (Idx : Type w) (Obs : Type u)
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

/-- L2E 定理：在上位假设成立且其他全部辅助通道固定有效时，观测失配可单因子归因于第 k 通道失效。 -/
theorem single_factor_ablation_isolates_fault
    (U : Type u) (A : Type v) (Idx : Type w) (Obs : Type u)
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

/-- L2E 结构：非空标定集与非空独立确认集严格分离（直接引用 L0 Disjoint）。 -/
structure CalibrationValidationSeparation (S : Type u) where
  calSet : S → Prop
  valSet : S → Prop
  cal_nonempty : Satisfiable S calSet
  val_nonempty : Satisfiable S valSet
  strictly_disjoint : Disjoint S calSet valSet

/-- L2E 非空见证：CalibrationValidationSeparation 结构存在有限可满足实例。 -/
theorem calibrationValidationSeparation_nonempty :
    Nonempty (CalibrationValidationSeparation Bool) :=
  ⟨{
    calSet := fun b => b = true
    valSet := fun b => b = false
    cal_nonempty := ⟨true, rfl⟩
    val_nonempty := ⟨false, rfl⟩
    strictly_disjoint := fun _ h1 h2 => (by decide : true ≠ false) (Eq.trans (Eq.symm h1) h2)
  }⟩

/-- L2E 定理：标定与确认分离准则保证任何确认样本均不属于标定集。 -/
theorem validation_sample_not_in_calibration
    (S : Type u) (Sep : CalibrationValidationSeparation S) (x : S) (hVal : Sep.valSet x) :
    ¬ Sep.calSet x :=
  fun hCal => Sep.strictly_disjoint x hCal hVal

/-- L2E 结构：同度量标准强基线对称比较规范（相同非空任务集、相同误差达标标准）。 -/
structure SymmetricBaselineSpec (Task : Type u) where
  qualNew : Task → Prop
  qualBase : Task → Prop
  base_nonempty : Satisfiable Task qualBase
  covers_base : Subset Task qualBase qualNew

/-- L2E 非空见证：SymmetricBaselineSpec 结构存在有限可满足实例。 -/
theorem symmetricBaselineSpec_nonempty :
    Nonempty (SymmetricBaselineSpec Bool) :=
  ⟨{
    qualNew := fun b => b = true
    qualBase := fun b => b = true
    base_nonempty := ⟨true, rfl⟩
    covers_base := fun _ h => h
  }⟩

/-- L2E 定理：满足同度量标准强基线覆盖条件时，新方法在基准非空达标任务集上必然非空达标。 -/
theorem symmetric_baseline_preserves_qualification
    (Task : Type u) (B : SymmetricBaselineSpec Task) :
    Satisfiable Task B.qualNew :=
  match B.base_nonempty with
  | ⟨t0, ht0⟩ => ⟨t0, B.covers_base t0 ht0⟩

/-- L2E 结构：含任意多项非负离线制备列表与非空同度量基准查询集的全周期摊销成本比较规范。 -/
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

/-- L2E 非空见证：AmortizedLifecycleCostSpec 结构存在有限可满足实例。 -/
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

/-- L2E 定理：在同度量标准基准任务集上，计入全部非负离线制备列表与批量在线开销后仍不超基准总成本时，全部查询均在新方法下达标，且离线总开销、各项子开销与批量在线开销均受基准总成本控制。 -/
theorem amortized_lifecycle_cost_bounds
    (Task : Type u) (V : Type v) (O : OrderedValueDomain V)
    (C : AmortizedLifecycleCostSpec Task V O) :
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
  ⟨fun q hq => C.baseline.covers_base q (C.queries_in_base q hq),
   ⟨hParts.1,
    ⟨hParts.2,
     nonneg_list_sum_dominates_member V O
       (sumList V O (List.map C.baseCost C.queries))
       C.offlineCosts C.offline_nonneg hParts.1⟩⟩⟩

/-- L2E 定理：常单次成本下的 N 次查询摊销收支平衡控制（离线总开销与 N 次在线总开销均不高于 N 次基准总开销）。 -/
theorem amortized_n_query_cost_bounds
    (V : Type v) (O : OrderedValueDomain V)
    (offlineCosts : List V) (n : Nat) (cOn : V) (cBase : V)
    (hOff : ∀ (c : V), List.Mem c offlineCosts → O.le O.zero c)
    (hOn : O.le O.zero cOn)
    (hTotal : O.le (O.add (sumList V O offlineCosts) (repeatAdd V O n cOn)) (repeatAdd V O n cBase)) :
    O.le (sumList V O offlineCosts) (repeatAdd V O n cBase) ∧
    O.le (repeatAdd V O n cOn) (repeatAdd V O n cBase) ∧
    (∀ (c : V), List.Mem c offlineCosts → O.le c (repeatAdd V O n cBase)) :=
  let hOffGe0 : O.le O.zero (sumList V O offlineCosts) := sumList_nonneg V O offlineCosts hOff
  let hOnGe0 : O.le O.zero (repeatAdd V O n cOn) := repeatAdd_nonneg V O cOn hOn n
  let hParts :=
    nonneg_sum_dominates_parts V O
      (sumList V O offlineCosts) (repeatAdd V O n cOn) (repeatAdd V O n cBase)
      hOffGe0 hOnGe0 hTotal
  ⟨hParts.1,
   ⟨hParts.2,
    nonneg_list_sum_dominates_member V O (repeatAdd V O n cBase) offlineCosts hOff hParts.1⟩⟩

/-- L2E 顶层综合定理：当全部查询任务严格位于独立确认集内且满足强基线覆盖与非负全周期成本上界时，同步保证零标定泄漏、全部查询在新方法下达标，且离线总和、离线各分项与在线批量总开销均不高于强基线总成本。 -/
theorem leakage_free_amortized_qualification
    (Task : Type u) (V : Type v) (O : OrderedValueDomain V)
    (Sep : CalibrationValidationSeparation Task)
    (C : AmortizedLifecycleCostSpec Task V O)
    (hHeldOut : ∀ (q : Task), List.Mem q C.queries → Sep.valSet q) :
    (∀ (q : Task), List.Mem q C.queries → ¬ Sep.calSet q ∧ C.baseline.qualNew q) ∧
    O.le (sumList V O C.offlineCosts) (sumList V O (List.map C.baseCost C.queries)) ∧
    O.le (sumList V O (List.map C.onlineCost C.queries)) (sumList V O (List.map C.baseCost C.queries)) ∧
    (∀ (c : V), List.Mem c C.offlineCosts → O.le c (sumList V O (List.map C.baseCost C.queries))) :=
  let hCost := amortized_lifecycle_cost_bounds Task V O C
  ⟨fun q hq => ⟨validation_sample_not_in_calibration Task Sep q (hHeldOut q hq), hCost.1 q hq⟩,
   ⟨hCost.2.1, ⟨hCost.2.2.1, hCost.2.2.2⟩⟩⟩

/-- L2E 终端综合定理：联立只读零回灌观测轨迹不变性、留出确认零标定泄漏与强基线全周期摊销成本上界，确立 L2E 向 L3 终端单向汇合的无污染评测判据。 -/
theorem readonly_heldout_amortized_qualification
    (State : Type u) (Obs : Type v) (Task : Type u) (V : Type v) (O : OrderedValueDomain V)
    (Ch : ReadOnlyObservationChannel State Obs)
    (sched : List Bool) (s0 : State)
    (Sep : CalibrationValidationSeparation Task)
    (C : AmortizedLifecycleCostSpec Task V O)
    (hHeldOut : ∀ (q : Task), List.Mem q C.queries → Sep.valSet q) :
    runDiagnosticSchedule State Obs Ch sched s0 =
      iterateEvolution State Ch.evolve sched.length s0 ∧
    (∀ (q : Task), List.Mem q C.queries → ¬ Sep.calSet q ∧ C.baseline.qualNew q) ∧
    O.le (sumList V O C.offlineCosts) (sumList V O (List.map C.baseCost C.queries)) ∧
    O.le (sumList V O (List.map C.onlineCost C.queries)) (sumList V O (List.map C.baseCost C.queries)) ∧
    (∀ (c : V), List.Mem c C.offlineCosts → O.le c (sumList V O (List.map C.baseCost C.queries))) :=
  let hQual := leakage_free_amortized_qualification Task V O Sep C hHeldOut
  ⟨readonly_schedule_trajectory_invariance State Obs Ch sched s0,
   ⟨hQual.1, ⟨hQual.2.1, ⟨hQual.2.2.1, hQual.2.2.2⟩⟩⟩⟩

end CaeAxioms.Core
