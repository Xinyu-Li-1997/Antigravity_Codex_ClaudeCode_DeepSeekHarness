---
article_id: "CAE-COL-07"
title: "专题七　观测信息、独立确认与全周期成本"
mechanisms:
  - quotient_and_errata
  - vv_and_lifecycle_cost
layers:
  - L0
  - L1
  - L2E
concept_cids:
  - h_04adae330bb1
  - h_329d62578d60
  - h_a00a0af33e3a
  - h_c4e01dfa8e3f
  - h_8065ca426096
  - h_3f15c948611b
  - h_70e08e69d85d
  - h_d41dfbfda2a6
  - h_7dbd2ac17902
  - h_3338f39d4e56
  - h_6e239ffaef49
  - h_6f920ef8e7c7
  - h_6c6070a63676
  - h_76b27505b05d
  - h_abc3df976828
  - h_ac82bc8d68b0
  - h_ad41d51bca74
  - h_b208e7968166
  - h_dcc3e5e874b3
  - h_f2c4495344f9
case_ids:
  - CAE-L0-0009
  - CAE-L0-0010
  - CAE-L2E-0001
  - CAE-L2E-0002
  - CAE-L2E-0003
  - CAE-L2E-0004
  - CAE-L2E-0005
  - CAE-L2E-0006
  - CAE-L2E-0007
  - CAE-L2E-0008
  - CAE-L2E-0009
  - CAE-L2E-0010
  - CAE-L2E-0011
lean_theorems:
  - CaeAxioms.Core.forall_domain_overreach_counterexample
  - CaeAxioms.Core.factorsThrough_indexed_forall
  - CaeAxioms.Core.many_to_one_indistinguishable
  - CaeAxioms.Core.subspace_approx_not_below_best_bound
  - CaeAxioms.Core.same_repr_multi_checker_nonseparable
  - CaeAxioms.Core.injective_channel_restores_factors_through
  - CaeAxioms.Core.readonly_schedule_trajectory_invariance
  - CaeAxioms.Core.feedback_perturbation_breaks_schedule_invariance_witness
  - CaeAxioms.Core.holistic_mismatch_negates_conjunction
  - CaeAxioms.Core.single_factor_ablation_isolates_fault
  - CaeAxioms.Core.validation_sample_not_in_calibration
  - CaeAxioms.Core.symmetric_baseline_preserves_qualification
  - CaeAxioms.Core.amortized_lifecycle_cost_bounds
  - CaeAxioms.Core.amortized_n_query_cost_bounds
  - CaeAxioms.Core.leakage_free_amortized_qualification
  - CaeAxioms.Core.readonly_heldout_amortized_qualification
  - CaeAxioms.Core.carrier_erratum_not_refutes_target
  - CaeAxioms.Core.unbridged_decrease_not_error_bound
  - CaeAxioms.Witnesses.scalar_sum_obs_collapses_component_fiber
  - CaeAxioms.Witnesses.confounded_two_factor_change_blocks_unique_attribution
  - CaeAxioms.Witnesses.span_sampling_trapped_in_subspace_orthogonal_complement
  - CaeAxioms.Witnesses.weak_baseline_inflates_apparent_speedup_and_breakeven
verification_status: "KERNEL_VERIFIED"
---

# 专题七　观测信息、独立确认与全周期成本

比较两种方法前，先说明观测保留了哪些信息、观测过程是否改变状态，以及何种任务算作达标。只有在这些条件明确之后，时间与成本数据才有可比性。

## 同一观测值对应不同状态

取 $f(x,y)=x+y$。状态 $(0,1)$、$(1,0)$ 的观测值同为 $1$，但命题“第一分量为零”在两点上的真值相反。任何只读取总和的判定都无法区分两者。

若一族检验器都只使用同一映射的输出，对检验结果做全称合取仍不能恢复丢失的信息。`CaeAxioms.Core.same_repr_multi_checker_nonseparable` 以此为前提。若映射是单射，目标谓词可以经该映射分解。实际核查时，也可以只补充足以区分目标的原始分项，未必需要恢复全部状态。

## 只读观测与反馈

设无诊断时的单步演化为 $E$。若对任意输出标志 $b$ 和状态 $s$，带诊断步骤的状态分量均为 $E(s)$，则由归纳法，长度为 $n$ 的任何输出时刻表都给出相同终态 $E^n(s_0)$。相应定理为 `CaeAxioms.Core.readonly_schedule_trajectory_invariance`。该只读条件与留出确认及全周期摊销条件联合时，可得 `CaeAxioms.Core.readonly_heldout_amortized_qualification`。

`CaeAxioms.Core.feedback_perturbation_breaks_schedule_invariance_witness` 则是存在性见证。初值取 $0$，输出时加 $1$，否则保持不变。两步都输出与两步都不输出时，终态分别为 $2$ 和 $0$。反馈也可能抵消，例如把每次输出改为 $s\mapsto1-s$，同样两张时刻表都得到终态 $0$。因此，允许反馈后须检查实际更新式。

## 失配归因与独立确认

假设主模型和全部辅助条件成立时，预测必与观测相容。发现失配只能否定这组假设的合取。若已独立核实主模型以及除第 $k$ 项以外的每个辅助条件，才可把失配归于第 $k$ 项。只固定参数而未核实其有效性，不能满足这个前提。

标定集与确认集不相交，且每项查询均来自确认集，才能推出所查询样本不属于标定集。是否共用了归一化统计量、是否曾用确认集选择参数，需要另查数据处理过程。也应区分两个目标，即相对某个对照方法有改进，和突破同一逼近空间在指定度量下的误差下界。

## 相同达标条件下的累计成本

设 $Q$ 是非空查询列表，每项均在基准方法的达标范围内。还需核验新方法覆盖基准的达标任务。将全部非负制备成本记为 $a_i$，非负的单次在线成本和基准成本分别记为 $c(q),b(q)$，对给定批量检验

$$
\sum_i a_i+\sum_{q\in Q}c(q)\le \sum_{q\in Q}b(q).
$$

该不等式是 `CaeAxioms.Core.amortized_lifecycle_cost_bounds` 的输入条件之一。由分项非负，可推出离线总成本、单个离线分项和在线总成本各自都不超过基准总成本。实际优势需用相同硬件、精度要求和统计范围下的测量数据确定。

例如，制备成本为 $100$，单次在线成本为 $1$，强、弱两个基准的单次成本分别为 $2$ 和 $12$。查询 $10$ 次时，新方法成本 $110$，低于弱基准的 $120$，高于强基准的 $20$。查询 $100$ 次时，新方法与强基准均为 $200$。这些数值用于说明比较方法，不代表实测加速比。

## 案例核对表

| 案例编号 | 类别 | 判别依据 | 核对要点 |
| --- | --- | --- | --- |
| `CAE-L0-0009` | `positive` | — | 各谓词经同一映射分解时，合取仍经该映射分解。 |
| `CAE-L0-0010` | `counterexample` | `target_claim` | 同像点的目标真值不同，单靠映射结果无法区分。 |
| `CAE-L2E-0001` | `counterexample` | `target_claim` | 总和相同不保证各分量相同。 |
| `CAE-L2E-0002` | `fallacy` | `premise_gap` | 重复读取同一份摘要仍可能缺少所需信息。 |
| `CAE-L2E-0003` | `positive` | — | 归因前独立核实其余条件。 |
| `CAE-L2E-0004` | `fallacy` | `confounded_factors` | 同时改变多个因素时，失配可能有多种解释。 |
| `CAE-L2E-0005` | `fallacy` | `domain_overreach` | 标定样本拟合不能替代独立确认。 |
| `CAE-L2E-0006` | `paradox` | `baseline_reference` | 比较对照改进和逼近下界时固定各自的基准。 |
| `CAE-L2E-0007` | `fallacy` | `target_misattribution` | 必须纳入制备、失败尝试与核验成本。 |
| `CAE-L2E-0008` | `positive` | — | 显式检查任务覆盖和批量总成本条件。 |
| `CAE-L2E-0009` | `carrier_erratum` | `unit_or_denominator_slip` | 分母或单位发生变化时回查原始记录。 |
| `CAE-L2E-0010` | `positive` | — | 核对每个查询是否属于独立确认集。 |
| `CAE-L2E-0011` | `positive` | — | 只读条件保证同一步数下终态不变；与留出确认和摊销条件联合可构成无污染评测判据；反馈可改变终态，但不表示任意写回都必然改变。 |

[返回专题索引](00-index-and-methodology.md)
