---
article_id: "CAE-COL-01"
title: "专题一　量词次序、条件作用与反例范围"
mechanisms:
  - quantifiers_and_roles
  - quotient_and_errata
layers:
  - L0
concept_cids:
  - h_6c6070a63676
  - h_abc3df976828
  - h_421cc507142d
  - h_328cb03d278d
  - h_34f276c7612b
  - h_b208e7968166
  - h_ae16b9b4284e
  - h_ac82bc8d68b0
  - h_66058673bdb4
  - h_a7ad94762d48
  - h_6f920ef8e7c7
  - h_246f2d5846dd
  - h_dcc3e5e874b3
  - h_f37fe869ca3a
case_ids:
  - CAE-L0-0001
  - CAE-L0-0002
  - CAE-L0-0003
  - CAE-L0-0004
  - CAE-L0-0005
  - CAE-L0-0006
  - CAE-L0-0007
  - CAE-L0-0008
  - CAE-L0-0011
  - CAE-L0-0012
  - CAE-L0-0013
  - CAE-L0-0014
  - CAE-L0-0015
lean_theorems:
  - CaeAxioms.Core.forall_domain_antitone
  - CaeAxioms.Core.forall_domain_overreach_counterexample
  - CaeAxioms.Core.empty_domain_forall_not_entails_exists
  - CaeAxioms.Core.exists_forall_implies_forall_exists
  - CaeAxioms.Core.forall_exists_not_implies_exists_forall_witness
  - CaeAxioms.Core.semantic_trichotomy_exhaustive
  - CaeAxioms.Core.semantic_trichotomy_disjoint
  - CaeAxioms.Core.open_variable_undetermined_witness
  - CaeAxioms.Core.conjunction_contrapositive
  - CaeAxioms.Core.subordinate_conjunction_refutation_scope
  - CaeAxioms.Core.subordinate_realization_failure_preserves_upper
  - CaeAxioms.Core.subordinate_failure_not_refutes_upper_witness
  - CaeAxioms.Core.objective_role_exhaustive_and_independent_exclusive
  - CaeAxioms.Core.carrier_erratum_not_refutes_target
  - CaeAxioms.Witnesses.open_premise_false_not_refutes_implication
  - CaeAxioms.Witnesses.intermediate_lemma_failure_not_refutes_target
  - CaeAxioms.Witnesses.source_openness_necessary_for_audit_independent_of_truth
verification_status: "KERNEL_VERIFIED"
---

# 专题一　量词次序、条件作用与反例范围

审查推导时，先写明论域、条件和目标，再决定一个反例能够否定什么。对同一计算结果，扩大适用范围或更换目标谓词都可能改变命题的真假。

## 全称命题与存在见证

设 $A\subseteq B$。若 $P$ 在 $B$ 上处处成立，它在 $A$ 上也处处成立。取 $A=\{1\}$、$B=\{0,1\}$ 和 $P(x)\equiv x=1$ 即可否定逆向外推。若 $A$ 为空，受限全称命题为真，但不存在满足 $A(x)\land P(x)$ 的点。`forall_to_exists_inhabited` 因而要求另给非空见证。

对关系 $R$，统一的见证可以为每个点提供见证，即

$$
(\exists y\,\forall x,\ R(x,y))\ \Longrightarrow\ (\forall x\,\exists y,\ R(x,y)).
$$

在二元集合上令 $R(x,y)$ 表示 $x=y$，右式成立，左式不成立。逐点收敛和一致收敛的差别也涉及量词次序，见[专题五](05-manifolds-convergence-and-float.md)。

## 语义蕴涵与待定性

用 $M$ 表示模型空间，$T$ 与 $P$ 表示其上的谓词。定义 $T\models P$ 为对每个 $m\in M$ 都有 $T(m)\Rightarrow P(m)$。既无 $T\models P$ 又无 $T\models\neg P$ 时，称 $P$ 在 $T$ 下语义待定。

`CaeAxioms.Core.semantic_trichotomy_exhaustive` 给出这三种情形的穷尽性。`CaeAxioms.Core.semantic_trichotomy_disjoint` 还要求存在 $m$ 使 $T(m)$ 成立，才能保证三者两两互斥。若 $T$ 无模型，正、负两个蕴涵同时空真。

`CaeAxioms.Core.open_variable_undetermined_witness` 给出一个待定实例。要断言具体命题待定，应找出两个满足同一前提的模型，使目标分别为真和假。自由变元尚未赋值本身不足以说明目标待定，例如 $x=x$ 对任意赋值都成立。

## 失败的推理与失效的结论

若 $U\land S\models C$，在某一点观察到 $\neg C$ 只能排除该点同时满足 $U$ 和 $S$。若另已知 $U\land S$ 不可满足，则 $U\models\neg S$；若还存在满足 $U$ 的 $m$，可得 $\neg S(m)$ 且上位理论保持可满足。这仍允许 $S$ 在不满足 $U$ 的模型中成立。某个具体实现失败时，还应检查同一投影下能否找到其他实现。

检查推导图时，逐项核对 `countermodel_scope` 中的目标标志、开放前提节点和中间节点。只有同时满足全部声明前提并否定目标的赋值才是目标反例。补入缺失条件后得到的相继式须与原主张分别登记。

## 条件的作用取决于目标

在两个布尔量 $(a,b)$ 上，令 $C$ 表示 $a$ 为真。对于目标 $a\land b$，$C$ 是必要而不充分的条件。对于目标 $b$，四种真假组合都可出现，二者逻辑独立。七类条件的适用前提和分类表见[逻辑手册](../../template/skills/cae-axioms/references/layer0-logic-and-grammar.md)。

同理，若存在两份都含誊录错误的材料，而原命题在两份材料中分别为真和假，仅凭誊录错误便不能判定命题真值。`CaeAxioms.Core.carrier_erratum_not_refutes_target` 明确要求这两类见证。

## 案例核对表

| 案例编号 | 类别 | 判别依据 | 核对要点 |
| --- | --- | --- | --- |
| `CAE-L0-0001` | `positive` | — | 从大论域推到子域需核对包含方向。 |
| `CAE-L0-0002` | `counterexample` | `target_claim` | 在新增的点上检验原谓词。 |
| `CAE-L0-0003` | `counterexample` | `target_claim` | 存在性须另给论域非空的依据。 |
| `CAE-L0-0004` | `counterexample` | `target_claim` | 逐点选择的见证不必相同。 |
| `CAE-L0-0005` | `counterexample` | `open_premise_guard` | 前件为假的样本不能否定蕴涵。 |
| `CAE-L0-0006` | `counterexample` | `intermediate_lemma` | 中间引理失效后仍须检验目标。 |
| `CAE-L0-0007` | `fallacy` | `premise_gap` | 未给定的条件不得按习惯补入。 |
| `CAE-L0-0008` | `paradox` | `target_predicate` | 分别判断材料可核查性和命题真值。 |
| `CAE-L0-0011` | `fallacy` | `target_misattribution` | 附加条件不相容时，保留对原理论的独立判断。 |
| `CAE-L0-0012` | `fallacy` | `claim_drift` | 限制论域后明确记录新命题。 |
| `CAE-L0-0013` | `carrier_erratum` | `symbol_typo` | 回查误写符号在原式中的位置。 |
| `CAE-L0-0014` | `carrier_erratum` | `caption_mismatch` | 核对图号、题注和图中数据。 |
| `CAE-L0-0015` | `carrier_erratum` | `transcription_slip` | 对照原文补齐转述遗漏的限定语。 |

[返回专题索引](00-index-and-methodology.md)
