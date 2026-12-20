---
article_id: "CAE-COL-01"
title: "专题一：量词次序、七分条件角色、上下位反驳界与载体勘误隔离"
mechanisms:
  - quantifiers_and_roles
  - quotient_and_errata
facets:
  - algebra_operator
  - carrier_poly_vv
  - continuous_dae_pde
  - diff_geom_measure
  - functional_metric_space
  - logic_identifiability
  - rational_mechanics
throughlines:
  - cost_vs_cert
  - error_residual
  - knowability
concept_cids:
  - h_b5eb77056c71
  - h_2442a93433de
  - h_1c008dda7548
  - h_5cc4ecb5943f
  - h_8c42223214ce
  - h_4cdf3d511a30
  - h_3870666fd774
  - h_33ae72602d02
  - h_ed257c2aebd5
  - h_ba02d7a07c7a
  - h_24bde078eaa0
  - h_30d6690eb69b
  - h_e8bc76b3f32f
  - h_b04c55393e5c
  - h_ff37f7224b25
  - h_fa2d3717dd50
  - h_044f9f617e6f
  - h_c8b09008c714
  - h_03cc434b9b5c
  - h_34e83f50df1b
  - h_e7e831d9bee6
  - h_9a9ef4e1216b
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
  - CAE-AX-0136
  - CAE-AX-0137
  - CAE-AX-0138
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
  - CaeAxioms.Generated.thm_h_fa2d3717dd50
  - CaeAxioms.Core.many_to_one_indistinguishable
  - CaeAxioms.Core.multi_hop_premise_stripping_breaks_entailment
  - CaeAxioms.Core.guarded_regime_reduction_forward
  - CaeAxioms.Core.singular_perturbation_double_limit_noncommuting
  - CaeAxioms.Witnesses.definitional_submanifold_postulate_not_asymptotic_derivation_witness
  - CaeAxioms.Witnesses.multi_hop_premise_stripping_distorts_claim_witness
  - CaeAxioms.Witnesses.formula_denominator_caption_erratum_truth_independent_witness
verification_status: "KERNEL_VERIFIED"
---

# 专题一：量词次序、七分条件角色、上下位反驳界与载体勘误隔离

本专题汇编纯逻辑根扇区（`logic_identifiability`）五组纯一阶逻辑与集合论机制的形式签名、推导关系与构造性反模型，并在第六节给出条件角色与多跳前提剥离向下游约化模型及基准传播的审校投射。上位 `logic_identifiability` 语法与相继式规则定义见 `template/skills/cae-axioms/references/01-logic-grammar-and-identifiability.md`。全部 `logic_identifiability` 主声明在任意类型参数 $\alpha, \beta$ 上多态成立，零绑定 `Int`、`Nat`、`Bool`。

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
| `CAE-AX-0002` | `counterexample` | `target_claim` | 超域外推证伪：`CaeAxioms.Core.forall_domain_overreach_counterexample`——纯二点论域 `LogicTwoPoint`，取 $A(x) \equiv (x = \mathrm{left})$、$B(x) \equiv \mathrm{True}$、$P(x) \equiv (x = \mathrm{left})$；$P$ 在 $A$ 上全真，在 $B$ 的点 $\mathrm{right}$ 处失败 |
| `CAE-AX-0003` | `counterexample` | `target_claim` | 空论域虚真证伪：`CaeAxioms.Core.empty_domain_forall_not_entails_exists`——空域 $\mathrm{False}$ 上全称恒真但存在见证为空 |
| `CAE-AX-0004` | `counterexample` | `target_claim` | 量词换序反向证伪：`CaeAxioms.Core.exists_forall_implies_forall_exists` 与 `CaeAxioms.Core.forall_exists_not_implies_exists_forall_witness`——纯二点论域 `LogicTwoPoint` 上取 $R(x, y) \equiv (x = y)$；$\forall x\,\exists y,\, x = y$ 成立，而不存在统一 $y$ 满足 $y = \mathrm{left} \wedge y = \mathrm{right}$ |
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

- `ObjectiveRoleSpec M`（含谓词字段 `cond` 与 `target`）：在模型空间 $M$ 上给定两个非退化谓词（条件 $C = \mathrm{cond}$ 与目标 $T = \mathrm{target}$ 各自存在真假样本），将 $C$ 相对目标 $T$ 划分为 `RoleEquiv`、`RoleSufficientOnly`、`RoleNecessaryOnly`、`RoleVetoOnly`、`RoleComplementaryVeto`、`RoleNegEstablishes`、`RoleIndependent` 七类（详见 `references/01-logic-grammar-and-identifiability.md` 第二节）。

### 2. 定理与纵向推导关系

- **七分角色穷尽且独立互斥**（`CaeAxioms.Core.objective_role_exhaustive_and_independent_exclusive`，`CAE-AX-0008`）：对任意非退化 $(C, T)$，七类角色至少命中其一，且前六类关联角色与 `RoleIndependent` 两两互斥。

### 3. 构造性反模型与佯谬坐标分解表

| 案例编号 | 类别 | 失效位置或消解坐标轴 | 核验见证与核心构造 |
| --- | --- | --- | --- |
| `CAE-AX-0008` | `paradox` | `target_predicate` | 目标谓词切换消解：`CaeAxioms.Core.objective_role_exhaustive_and_independent_exclusive` 与 `CaeAxioms.Witnesses.source_openness_necessary_for_audit_independent_of_truth`——在 `LogicTwoPoint × LogicTwoPoint` 上取 $C(p) \equiv (p_1 = \mathrm{left})$；相对 $T_1(p) \equiv (p_1 = \mathrm{left} \wedge p_2 = \mathrm{left})$ 为 `RoleNecessaryOnly`，相对 $T_2(p) \equiv (p_2 = \mathrm{left})$ 为 `RoleIndependent` |

### 4. 核验判据

- 判定某条件 $C$ 的必要性或独立性前，必须先显式写出目标谓词 $T$；未固定 $T$ 的评价一律记为目标未绑定谬误。

## 四、载体勘误隔离与原主张防漂移

### 1. 形式签名与前提域

- `CarrierErratumSpec M Sem`（含语义投影 `semProj`、承载差错谓词 `hasErratum` 与经语义投影确定的目标真值 `targetHolds`）：将载体形式介质与目标命题语义层显式分离，并要求在两类语义真值纤维内均存在有勘误与无勘误四象限样本。

### 2. 定理与纵向推导关系

- **载体勘误真值独立性**（`CaeAxioms.Core.carrier_erratum_not_refutes_target`）：给定 `CarrierErratumSpec`，`targetHolds` 满足沿 `semProj` 的商映射拉回分解（`FactorsThrough`），且 `hasErratum` 相对 `targetHolds` 严格满足双向语义独立（`SemanticallyUndetermined` 与 `RoleIndependent`），不蕴涵 $\neg \mathrm{targetHolds}$。

### 3. 构造性反模型与佯谬坐标分解表

| 案例编号 | 类别 | 失效位置或消解坐标轴 | 核验见证与核心构造 |
| --- | --- | --- | --- |
| `CAE-AX-0012` | `fallacy` | `claim_drift` | 主张漂移：`CaeAxioms.Core.forall_domain_antitone`、`CaeAxioms.Core.forall_domain_overreach_counterexample`——遭遇前提缺口时未登记降格相继式，隐蔽缩小目标论域却宣称原强命题通过 |
| `CAE-AX-0013` | `carrier_erratum` | `symbol_typo` | 符号与公式笔误隔离：`CaeAxioms.Core.carrier_erratum_not_refutes_target`——证明公式符号笔误不反驳目标命题真值 |
| `CAE-AX-0014` | `carrier_erratum` | `caption_mismatch` | 图表与题注错配隔离：`CaeAxioms.Core.carrier_erratum_not_refutes_target`——题注误贴归入载体修订，禁止升格为理论证伪 |
| `CAE-AX-0015` | `carrier_erratum` | `transcription_slip` | 转述与抄录偏差隔离：`CaeAxioms.Core.carrier_erratum_not_refutes_target`——抄录或索引偏差先忠实勘误再对原主张执行独立核验 |
| `CAE-AX-0138` | `carrier_erratum` | `unit_or_denominator_slip` | 分母比例因子与图注抄录差错真值独立：`CaeAxioms.Core.carrier_erratum_not_refutes_target`、`CaeAxioms.Witnesses.formula_denominator_caption_erratum_truth_independent_witness`——在四态纯逻辑直积论域上同时证得载体抄录疏漏相对底层目标真值处于 `SemanticallyUndetermined` 与七分 `RoleIndependent` |

### 4. 核验判据

- 文本笔误、下标错漏与题注错配须单独标记为 `carrier_erratum`。
- 原强主张因前提赤字无法证明时，必须通过 `check-ir` 自动输出显式 `downgraded_sequent`（$\Gamma_{\mathrm{actual}} \vdash C$），严禁覆盖原始目标声明。

## 五、必要条件单向性与选支充要补齐

### 1. 定理与反例边界

- **必要条件反例必存与选支充要补齐**（`CaeAxioms.Core.necessary_only_countermodel_and_branch_equiv_completion`、`CaeAxioms.Witnesses.necessary_only_branch_countermodel_witness`，`CAE-AX-0093`）：只要 $C$ 相对目标 $T$ 属于 `RoleNecessaryOnly`，逻辑上必然存在满足 $C$ 却不满足 $T$ 的反例样本；附加一个由目标蕴涵、且与 $C$ 合取后蕴涵目标的选支条件谓词 $G$ 后，合取条件可补齐为 `RoleEquiv`；严禁以必要条件逆向充当充分判据。

### 2. 构造性反模型与佯谬坐标分解表

| 案例编号 | 类别 | 失效位置或消解坐标轴 | 核验见证与核心构造 |
| --- | --- | --- | --- |
| `CAE-AX-0093` | `fallacy` | `inference_leap` | 将单向必要条件逆向充当目标成立的充分判据：`CaeAxioms.Core.necessary_only_countermodel_and_branch_equiv_completion`、`CaeAxioms.Witnesses.necessary_only_branch_countermodel_witness`、`CaeAxioms.Generated.thm_h_fa2d3717dd50`——纯逻辑根七分条件角色与单向必要条件反例必存定理（无具体算术载体） |

## 六、定义性零核公设角色辨析与多跳传播前提剥离

### 1. 定理与跨扇区角色边界

- **定义性零核子流形公设与小参数微扰推论分离**（`CaeAxioms.Witnesses.definitional_submanifold_postulate_not_asymptotic_derivation_witness`、`CaeAxioms.Core.guarded_regime_reduction_forward`、`CaeAxioms.Core.singular_perturbation_double_limit_noncommuting`，`CAE-AX-0136`）：在四态纯逻辑直积论域 `LogicTwoPoint × LogicTwoPoint` 上，合取 $(P \wedge M_{\mathrm{Sub}}) \models Q$ 成立并不蕴涵 $P \models M_{\mathrm{Sub}}$ 或 $P \models Q$；未经未约化母系统在小参数奇异极限下含初边值层的一致适定性与双极限对易收敛证明，禁止将上游定义性无散零核子流形建模公设包装为微扰渐近推论。
- **多跳有损传播前提剥离失真**（`CaeAxioms.Core.MultiHopPremiseStrippingSpec`、`CaeAxioms.Core.multi_hop_premise_stripping_breaks_entailment`、`CaeAxioms.Witnesses.multi_hop_premise_stripping_distorts_claim_witness`，`CAE-AX-0137`）：一手报告在双限定条件 $(C_1 \wedge C_2)$（受限工况子集与显式参照基线）下蕴涵目标结论；经第一跳二次传播剥离基线条件 $C_2$ 后，单条件 $C_1$ 相对目标退化为 `SemanticallyUndetermined`；经第二跳继续剥离工况条件 $C_1$ 后，补域蕴涵与全域无条件断言均被构造样本严格证否。

### 2. 构造性反模型与佯谬坐标分解表

| 案例编号 | 类别 | 失效位置或消解坐标轴 | 核验见证与核心构造 |
| --- | --- | --- | --- |
| `CAE-AX-0136` | `fallacy` | `premise_gap` | 上游定义性无散零核子流形公设误作微扰推论：`CaeAxioms.Core.guarded_regime_reduction_forward`、`CaeAxioms.Core.singular_perturbation_double_limit_noncommuting`、`CaeAxioms.Witnesses.definitional_submanifold_postulate_not_asymptotic_derivation_witness`——四态纯逻辑直积论域上样本 $(\mathrm{left}, \mathrm{left})$ 满足 $(P \wedge M_{\mathrm{Sub}} \wedge Q)$ 而 $(\mathrm{left}, \mathrm{right})$ 满足 $P$ 却否定 $M_{\mathrm{Sub}}$ 与 $Q$ |
| `CAE-AX-0137` | `fallacy` | `claim_drift` | 多跳二次传播逐级剥离适用前提与评测基线：`CaeAxioms.Core.multi_hop_premise_stripping_breaks_entailment`、`CaeAxioms.Core.forall_domain_antitone`、`CaeAxioms.Core.many_to_one_indistinguishable`、`CaeAxioms.Witnesses.multi_hop_premise_stripping_distorts_claim_witness`——耦合 `CaeAxioms.Core.MultiHopPremiseStrippingSpec` 证得一跳剥离基线陷入语义待定、二跳剥离适用域后全域断言失效 |
