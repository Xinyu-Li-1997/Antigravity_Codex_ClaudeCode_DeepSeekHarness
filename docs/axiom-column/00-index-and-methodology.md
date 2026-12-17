---
article_id: "CAE-COL-00"
title: "科学计算中的前提、反例与验证范围"
mechanisms:
  - quantifiers_and_roles
  - quotient_and_errata
  - convexity_and_positivity
  - subspace_and_splitting
  - manifold_and_convergence
  - balance_and_jump
  - closure_and_scale
  - vv_and_lifecycle_cost
layers:
  - L0
  - L1
  - L2H
  - L2E
concept_cids:
  - h_b208e7968166
  - h_ae16b9b4284e
  - h_a7ad94762d48
  - h_6f920ef8e7c7
  - h_c444c64c1291
  - h_ba5c98464329
  - h_87e6701b807f
  - h_b19b40128d1c
  - h_07980f436d3d
  - h_d3779f803a7a
  - h_c4e01dfa8e3f
  - h_3338f39d4e56
case_ids:
  - CAE-L1-0004
  - CAE-L1-0015
  - CAE-L0-0001
  - CAE-L0-0008
  - CAE-L0-0013
  - CAE-L1-0002
  - CAE-L1-0011
  - CAE-L1-0019
  - CAE-L1-0023
  - CAE-L2H-0002
  - CAE-L2H-0012
  - CAE-L2E-0002
  - CAE-L2E-0008
lean_theorems:
  - CaeAxioms.Core.forall_domain_antitone
  - CaeAxioms.Core.exists_forall_implies_forall_exists
  - CaeAxioms.Core.subspace_orthog_sum_zero
  - CaeAxioms.Core.nonzero_commutator_breaks_operator_exchange
  - CaeAxioms.Core.objective_role_exhaustive_and_independent_exclusive
  - CaeAxioms.Core.carrier_erratum_not_refutes_target
  - CaeAxioms.Core.adjacent_control_volume_flux_cancels
  - CaeAxioms.Core.amortized_lifecycle_cost_bounds
verification_status: "KERNEL_VERIFIED"
---

# 科学计算中的前提、反例与验证范围

本专栏用七篇专题解释科学计算中常见的推理偏差。每篇先给出可核对的命题，再列出成立条件、反例及可查阅的案例编号。读者可以从具体问题进入，也可以沿形式逻辑、计算数学、建模与评测的顺序阅读。

## 按研究问题查阅

| 研究问题 | 专题与代表案例 |
| --- | --- |
| 抽样结果能否外推，反例究竟否定了哪个命题 | [一　量词、条件和反例](01-quantifiers-roles-and-hierarchy.md) · `CAE-L0-0001`、`CAE-L0-0008`、`CAE-L0-0013` |
| 内界面通量抵消后还须检查哪些守恒条件 | [二　离散守恒与检验空间](02-subspace-conservation-and-galerkin.md) · `CAE-L1-0011` |
| 求积节点取值为正能否保证单元内处处为正 | [三　凸性与采样正性](03-convexity-jensen-and-positivity.md) · `CAE-L1-0002`、`CAE-L1-0004` |
| 步后滤波为何会改变不动点或后续平均值 | [四　算子分裂和鞍点系统](04-splitting-fixed-points-and-saddle.md) · `CAE-L1-0015` |
| 残差下降何时能给出网格族统一的误差界 | [五　误差估计、约束和舍入](05-manifolds-convergence-and-float.md) · `CAE-L1-0019`、`CAE-L1-0023` |
| 守恒、本构、界面跳跃和尺度分离各需哪些假设 | [六　连续介质的建模条件](06-continuum-jump-closure-and-scale.md) · `CAE-L2H-0002`、`CAE-L2H-0012` |
| 多次检验能否补回缺失信息，怎样比较累计成本 | [七　观测、确认与成本比较](07-lossy-representations-ablation-and-fair-cost.md) · `CAE-L2E-0002`、`CAE-L2E-0008` |

## 阅读案例的方法

以 `CAE-L1-0004` 为例。把“指定的三个节点上取值为正”和“整个单元内取值为正”分别写成带论域的命题。给出一个内点负值就能否定第二个命题，却不会改变节点处的计算结果。若要从前者推出后者，需要补充能控制节点之间变化的条件。

案例表中的 `positive` 表示给定前提下的正向推导或可满足实例。`counterexample` 注明反例针对目标、某条中间引理还是开放前提。`fallacy` 指明推理错误的位置。`paradox` 区分两个局部陈述各自的适用条件。`carrier_erratum` 记录誊录、记号、题注或单位错误，原命题须另行核查。判别依据栏中的横线表示该类案例没有专属分类字段。

案例类别描述讨论对象。`check-ir` 的返回值描述给定推导图的核验结果。两者没有一一对应关系。例如，指出错误推论的反例可以有完整的 Lean 证明，同一专题中的一项工程判断仍可能需要单独的试验数据。

## 从原文回查证明

1. 在[八个案例分册](../../template/skills/cae-axioms/cases/packs)中按编号查找原主张、缺少的前提、修正办法和所引定理。`cases.jsonl` 由分册生成，个人补充案例另存。
2. 在[受控词表](../../template/skills/cae-axioms/lexicon/concepts.jsonl)中核对概念的参数、直接前提和待定量。`L0` 处理逻辑与映射，`L1` 处理数学结构和数值计算，`L2H` 与 `L2E` 各自引入建模和评测条件。具体课题在 `L3` 选择这些条件并提供证据。
3. 在[核心声明](../../template/skills/cae-axioms/lean/CoreSignatures.lean)、[词表导出](../../template/skills/cae-axioms/lean/GeneratedLexicon.lean)和[构造性见证](../../template/skills/cae-axioms/lean/CaseWitnesses.lean)中读取定理的参数及结论。尤其要分清全称量词和存在量词、充分条件和必要条件。

`verify-column` 检查专题元数据、案例表与公共案例库的对应关系。`audit-lean --run-lean` 用 Lean 4.36.0 重放形式证明。文首的 `KERNEL_VERIFIED` 指所引形式化结果的验证等级。正文转述、数学符号对应关系、实际程序是否满足假设及物理模型是否适用，仍需逐项核实。

[命令与输入说明](../../template/skills/cae-axioms/SKILL.md) · [工程使用指南](../workflow-guide.md)
