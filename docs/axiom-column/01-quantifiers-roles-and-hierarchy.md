---
article_id: "CAE-COL-01"
title: "专题一：量词次序、七分条件角色、上下位反驳界与载体勘误隔离"
mechanisms:
  - quantifiers_and_roles
  - quotient_and_errata
facets:
  - logic_identifiability
throughlines:
  - knowability
concept_cids:
  - h_b5eb77056c71
  - h_2442a93433de
  - h_1c008dda7548
  - h_eb8c45dcc30f
  - h_b9caa3320e96
  - h_e77307d08b02
  - h_3870666fd774
  - h_33ae72602d02
  - h_ed257c2aebd5
  - h_b08e37e26cf6
  - h_cbc28e218fc9
  - h_30d6690eb69b
  - h_e8bc76b3f32f
  - h_b04c55393e5c
  - h_14b7fbb1f427
  - h_3fd41ec7aec8
case_ids:
  - CAE-AX-0001
  - CAE-AX-0003
  - CAE-AX-0002
  - CAE-AX-0004
  - CAE-AX-0072
  - CAE-AX-0007
  - CAE-AX-0005
  - CAE-AX-0006
  - CAE-AX-0011
  - CAE-AX-0008
  - CAE-AX-0012
  - CAE-AX-0013
  - CAE-AX-0014
  - CAE-AX-0015
  - CAE-AX-0093
lean_theorems:
  - CaeAxioms.Core.forall_domain_antitone
  - CaeAxioms.Core.empty_domain_forall_not_entails_exists
  - CaeAxioms.Core.exists_forall_implies_forall_exists
  - CaeAxioms.Core.forall_domain_overreach_counterexample
  - CaeAxioms.Core.forall_exists_not_implies_exists_forall_witness
  - CaeAxioms.Core.incompatible_hypotheses_explode
  - CaeAxioms.Generated.thm_h_30d6690eb69b
  - CaeAxioms.Core.semantic_trichotomy_exhaustive
  - CaeAxioms.Core.semantic_trichotomy_disjoint
  - CaeAxioms.Core.open_variable_undetermined_witness
  - CaeAxioms.Core.conjunction_contrapositive
  - CaeAxioms.Core.subordinate_conjunction_refutation_scope
  - CaeAxioms.Core.subordinate_realization_failure_preserves_upper
  - CaeAxioms.Witnesses.open_premise_false_not_refutes_implication
  - CaeAxioms.Witnesses.intermediate_lemma_failure_not_refutes_target
  - CaeAxioms.Core.subordinate_failure_not_refutes_upper_witness
  - CaeAxioms.Core.objective_role_exhaustive_and_independent_exclusive
  - CaeAxioms.Witnesses.source_openness_necessary_for_audit_independent_of_truth
  - CaeAxioms.Core.carrier_erratum_not_refutes_target
  - CaeAxioms.Core.necessary_only_countermodel_and_branch_equiv_completion
  - CaeAxioms.Witnesses.necessary_only_branch_countermodel_witness
  - CaeAxioms.Generated.thm_h_3fd41ec7aec8
verification_status: "KERNEL_VERIFIED"
---

# 专题一：量词次序、七分条件角色、上下位反驳界与载体勘误隔离

本专题汇编纯逻辑根扇区（`logic_identifiability`）五组纯一阶逻辑与集合论机制的形式签名、推导关系与构造性反模型。上位 `logic_identifiability` 语法与相继式规则定义见 `template/skills/cae-axioms/references/01-logic-grammar-and-identifiability.md`。全部 `logic_identifiability` 主声明在任意类型参数 $\alpha, \beta$ 上多态成立，零绑定 `Int`、`Nat`、`Bool`。

## 一、全称论域反变、空论域退化与异类量词不可逆（母线 A 源头）

### 1. 形式签名与前提域

- 任意类型 $\alpha, \beta$，子集谓词 $A, B : \alpha \to \mathrm{Prop}$，一元谓词 $P : \alpha \to \mathrm{Prop}$，二元关系 $R : \alpha \to \beta \to \mathrm{Prop}$。
- 论域包含关系 $A \subseteq B := \forall x,\ A(x) \to B(x)$；非空见证显式写为 $\exists x,\ A(x)$，不得由 $\forall x \in A,\ P(x)$ 隐式推出。

### 2. 定理与纵向推导关系

- **全称论域反变**（`CaeAxioms.Core.forall_domain_antitone`，`CAE-AX-0001`）：$(A \subseteq B) \wedge (\forall x,\ B(x) \to P(x)) \Longrightarrow (\forall x,\ A(x) \to P(x))$。
- **空论域全称不蕴涵存在**（`CaeAxioms.Core.empty_domain_forall_not_entails_exists`，`CAE-AX-0003`）：对空论域 $\emptyset$，$\forall x \in \emptyset,\ P(x)$ 恒真，但 $\neg(\exists x \in \emptyset,\ P(x))$；直接决定本库所有带约束 `structure` 必须配套零前提 `Nonempty` 可满足性定理。
- **母线 A 源头**（`CaeAxioms.Core.exists_forall_implies_forall_exists`）：$(\exists y\,\forall x,\ R(x, y)) \Longrightarrow (\forall x\,\exists y,\ R(x, y))$。本定理向下投射至纯数学扇区的一致收敛与网格族稳定（专题五）以及 `rational_mechanics` 多相双极限声速分离（专题六）。

### 3. 构造性反模型与佯谬坐标分解表

| 案例编号 | 类别 | 失效位置或消解坐标轴 | 核验见证与核心构造 |
| --- | --- | --- | --- |
| `CAE-AX-0001` | `positive` | `—` | 论域反变收缩：`CaeAxioms.Core.forall_domain_antitone` |
| `CAE-AX-0002` | `counterexample` | `target_claim` | 超域外推证伪：`CaeAxioms.Core.forall_domain_overreach_counterexample`——论域 `Bool`，取 $A(x) \equiv (x = \mathrm{true})$、$B(x) \equiv \mathrm{True}$、$P(x) \equiv (x = \mathrm{true})$；$P$ 在 $A$ 上全真，在 $B$ 的点 $\mathrm{false}$ 处失败 |
| `CAE-AX-0003` | `counterexample` | `target_claim` | 空论域虚真证伪：`CaeAxioms.Core.empty_domain_forall_not_entails_exists`——空域 $\mathrm{False}$ 上全称恒真但存在见证为空 |
| `CAE-AX-0004` | `counterexample` | `target_claim` | 量词换序反向证伪：`CaeAxioms.Core.exists_forall_implies_forall_exists` 与 `CaeAxioms.Core.forall_exists_not_implies_exists_forall_witness`——二元论域 `Bool` 上取 $R(x, y) \equiv (x = y)$；$\forall x\,\exists y,\, x = y$ 成立，而不存在统一 $y$ 满足 $y = \mathrm{true} \wedge y = \mathrm{false}$ |
| `CAE-AX-0072` | `positive` | `—` | 互斥前提爆炸原理：`CaeAxioms.Core.incompatible_hypotheses_explode` 与 `CaeAxioms.Generated.thm_h_30d6690eb69b`——当两条前提谓词合取不可满足却同链并存时，可导出任意命题，整条推演链失去真值辨别力 |

### 4. 核验判据

- 任意由小论域向大论域推广的相继式必须补齐 $B \subseteq A$ 或扩域前提，否则 `check-ir` 判定为 `PREMISE_DEFICIT_DETERMINED`（`RULE_PORT_MISMATCH`）或 `PORT_ARITY_MISMATCH`。
- 从 $\forall x \in A,\ P(x)$ 推出 $\exists x \in A,\ P(x)$ 时须使用 `forall_to_exists_inhabited` 并显式提供 $\exists x,\ A(x)$；缺少非空见证即记入 `RULE_PORT_MISMATCH` 或阻断为 `PORT_ARITY_MISMATCH`。

## 二、语义三态、上下位合取反驳界与反例三级作用域

### 1. 形式签名与前提域

- 模型空间 $M$，理论前提 $T, U, S, P, Q, L, C : M \to \mathrm{Prop}$。
- 语义蕴涵 $T \models P := \forall m,\ T(m) \to P(m)$；语义待定 $\mathrm{SemanticallyUndetermined}(T, P) := (\exists m_1,\ T(m_1) \wedge P(m_1)) \wedge (\exists m_2,\ T(m_2) \wedge \neg P(m_2))$。

### 2. 定理与纵向推导关系

- **语义三态穷尽与互斥**（`CaeAxioms.Core.semantic_trichotomy_exhaustive`、`CaeAxioms.Core.semantic_trichotomy_disjoint`，`CAE-AX-0007`）：对任意 $(T, P)$，至少落入 $T \models P$、$T \models \neg P$ 或 $\mathrm{SemanticallyUndetermined}(T, P)$ 三者之一；当理论 $T$ 自身可满足（$\exists m,\ T(m)$）时三者两两互斥。
- **开放自由变元待定律**（`CaeAxioms.Core.open_variable_undetermined_witness`）：若存在自由变元在理论模型集合内可分别取真假值，则依赖该变元的命题严格处于语义待定状态。
- **合取逆否与上下位反驳界**（`CaeAxioms.Core.conjunction_contrapositive`、`CaeAxioms.Core.subordinate_conjunction_refutation_scope`、`CaeAxioms.Core.subordinate_realization_failure_preserves_upper`）：若 $\forall m,\ U(m) \wedge S(m) \to C(m)$ 且 $\neg C(m_0)$，仅推出 $\neg(U(m_0) \wedge S(m_0))$；若 $\mathrm{Unsat}(U \wedge S)$ 且 $\exists m_0,\ U(m_0)$，则严格推出 $\forall m,\ U(m) \to \neg S(m)$ 且上位理论 $U$ 保持可满足。

### 3. 构造性反模型与佯谬坐标分解表

| 案例编号 | 类别 | 失效位置或消解坐标轴 | 核验见证与核心构造 |
| --- | --- | --- | --- |
| `CAE-AX-0005` | `counterexample` | `open_premise_guard` | `CaeAxioms.Witnesses.open_premise_false_not_refutes_implication`：样本 $m_0$ 满足 $\neg P(m_0)$ 时不削弱 $P \models Q$ |
| `CAE-AX-0006` | `counterexample` | `intermediate_lemma` | `CaeAxioms.Witnesses.intermediate_lemma_failure_not_refutes_target`：存在模型否定中间引理 $L$（$\neg(P \models L)$），而主蕴涵 $P \models Q$ 经其他路径成立 |
| `CAE-AX-0007` | `fallacy` | `premise_gap` | 语义三态越权二值闭合：`CaeAxioms.Core.semantic_trichotomy_exhaustive`、`CaeAxioms.Core.semantic_trichotomy_disjoint`、`CaeAxioms.Core.open_variable_undetermined_witness`——未指定自由变元处于语义待定态，不得强行赋真或赋假 |
| `CAE-AX-0011` | `fallacy` | `target_misattribution` | 越界反驳上位理论：`CaeAxioms.Core.conjunction_contrapositive`、`CaeAxioms.Core.subordinate_conjunction_refutation_scope`、`CaeAxioms.Core.subordinate_realization_failure_preserves_upper`、`CaeAxioms.Core.subordinate_failure_not_refutes_upper_witness`——下位实现 $S$ 与上位理论 $U$ 合取不可满足时，仍存在满足 $U$ 的模型，禁止反驳 $U$ |

### 4. 核验判据

- `check-ir` 对每个声明反模型强制校验 `countermodel_scope`：未满足全部开放前提时仅输出 `open_premise_guard`，禁止输出 `REFUTED_BY_COUNTERMODEL`。
- 含未指定参数的命题必须保持待定状态，禁止以“尚未证明”直接推出否定结论。

## 三、目标相关七分条件角色律

### 1. 形式签名与前提域

- `ObjectiveRoleSpec M C T`：模型空间 $M$ 上两个非退化谓词（$C$ 与 $T$ 各自存在真假样本），将 $C$ 相对目标 $T$ 划分为 `RoleEquiv`、`RoleSufficientOnly`、`RoleNecessaryOnly`、`RoleVetoOnly`、`RoleComplementaryVeto`、`RoleNegEstablishes`、`RoleIndependent` 七类（详见 `references/01-logic-grammar-and-identifiability.md` 第二节）。

### 2. 定理与纵向推导关系

- **七分角色穷尽且独立互斥**（`CaeAxioms.Core.objective_role_exhaustive_and_independent_exclusive`，`CAE-AX-0008`）：对任意非退化 $(C, T)$，七类角色至少命中其一，且前六类关联角色与 `RoleIndependent` 两两互斥。

### 3. 构造性反模型与佯谬坐标分解表

| 案例编号 | 类别 | 失效位置或消解坐标轴 | 核验见证与核心构造 |
| --- | --- | --- | --- |
| `CAE-AX-0008` | `paradox` | `target_predicate` | 目标谓词切换消解：`CaeAxioms.Core.objective_role_exhaustive_and_independent_exclusive` 与 `CaeAxioms.Witnesses.source_openness_necessary_for_audit_independent_of_truth`——在 `Bool × Bool` 上取 $C(p) \equiv (p_1 = \mathrm{true})$；相对 $T_1(p) \equiv (p_1 = \mathrm{true} \wedge p_2 = \mathrm{true})$ 为 `RoleNecessaryOnly`，相对 $T_2(p) \equiv (p_2 = \mathrm{true})$ 为 `RoleIndependent` |

### 4. 核验判据

- 判定某条件 $C$ 的必要性或独立性前，必须先显式写出目标谓词 $T$；未固定 $T$ 的评价一律记为目标未绑定谬误。

## 四、载体勘误隔离与原主张防漂移

### 1. 形式签名与前提域

- `CarrierErratumSpec M hasErratum targetHolds`：记录文本或符号载体差错（`hasErratum`）与目标科学命题真值（`targetHolds`）的解耦模型空间，要求存在“有勘误且目标真”与“有勘误且目标假”两类样本。

### 2. 定理与纵向推导关系

- **载体勘误真值独立性**（`CaeAxioms.Core.carrier_erratum_not_refutes_target`）：给定 `CarrierErratumSpec`，`hasErratum` 相对 `targetHolds` 严格处于 `SemanticallyUndetermined` 状态，不蕴涵 $\neg \mathrm{targetHolds}$。

### 3. 构造性反模型与佯谬坐标分解表

| 案例编号 | 类别 | 失效位置或消解坐标轴 | 核验见证与核心构造 |
| --- | --- | --- | --- |
| `CAE-AX-0012` | `fallacy` | `claim_drift` | 主张漂移：`CaeAxioms.Core.forall_domain_antitone`、`CaeAxioms.Core.forall_domain_overreach_counterexample`——遭遇前提缺口时未登记降格相继式，隐蔽缩小目标论域却宣称原强命题通过 |
| `CAE-AX-0013` | `carrier_erratum` | `symbol_typo` | 符号与公式笔误隔离：`CaeAxioms.Core.carrier_erratum_not_refutes_target`——证明公式符号笔误不反驳目标命题真值 |
| `CAE-AX-0014` | `carrier_erratum` | `caption_mismatch` | 图表与题注错配隔离：`CaeAxioms.Core.carrier_erratum_not_refutes_target`——题注误贴归入载体修订，禁止升格为理论证伪 |
| `CAE-AX-0015` | `carrier_erratum` | `transcription_slip` | 转述与抄录偏差隔离：`CaeAxioms.Core.carrier_erratum_not_refutes_target`——抄录或索引偏差先忠实勘误再对原主张执行独立核验 |

### 4. 核验判据

- 文本笔误、下标错漏与题注错配须单独标记为 `carrier_erratum`。
- 原强主张因前提赤字无法证明时，必须通过 `check-ir` 自动输出显式 `downgraded_sequent`（$\Gamma_{\mathrm{actual}} \vdash C$），严禁覆盖原始目标声明。

## 五、必要条件单向性与选支充要补齐

### 1. 定理与反例边界

- **必要条件反例必存与选支充要补齐**（`CaeAxioms.Core.necessary_only_countermodel_and_branch_equiv_completion`、`CaeAxioms.Witnesses.necessary_only_branch_countermodel_witness`，`CAE-AX-0093`）：只要 $C$ 相对目标 $T$ 属于 `RoleNecessaryOnly`，逻辑上必然存在满足 $C$ 却不满足 $T$ 的反例样本；附加一个由目标蕴涵、且与 $C$ 合取后蕴涵目标的选支条件谓词 $G$ 后，合取条件可补齐为 `RoleEquiv`；严禁以必要条件逆向充当充分判据。

### 2. 构造性反模型与佯谬坐标分解表

| 案例编号 | 类别 | 失效位置或消解坐标轴 | 核验见证与核心构造 |
| --- | --- | --- | --- |
| `CAE-AX-0093` | `fallacy` | `inference_leap` | 将单向必要条件逆向充当目标成立的充分判据：`CaeAxioms.Core.necessary_only_countermodel_and_branch_equiv_completion`、`CaeAxioms.Witnesses.necessary_only_branch_countermodel_witness`、`CaeAxioms.Generated.thm_h_3fd41ec7aec8`——纯逻辑根七分条件角色与单向必要条件反例必存定理（无具体算术载体） |
