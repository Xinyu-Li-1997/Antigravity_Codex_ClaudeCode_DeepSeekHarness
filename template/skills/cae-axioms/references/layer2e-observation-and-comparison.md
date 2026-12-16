# 第 2E 层速查表：观测辨识、实验确认与对称评估

第 2E 层（`L2E`）承载多组分系统观测可辨识性、复合假设受控消融归因、标定与确认分离以及同度量强基线全周期成本核算模型。本层单向依赖 `L0` 与 `L1`，与平级分支 `L2H` 严格互不引用，严禁混入任何流体力学、连续介质或热力学下位术语。案例细目见 `cases/cases.jsonl`，跨案例推导见 `docs/axiom-column/07-lossy-representations-ablation-and-fair-cost.md`。

## 一、L2E 结构、定理与上游依赖表

| 概念与类别 | 上位依赖 | 核心签名与定理（`CoreSignatures.lean`） | 配套见证（`CaseWitnesses.lean`） |
| --- | --- | --- | --- |
| 同源有损表征多检验器不可分定理（`T`） | `L0` `factorsThrough_indexed_forall`、`many_to_one_indistinguishable` | `same_repr_multi_checker_nonseparable` | `scalar_sum_obs_collapses_component_fiber`（`(0, 1)` 与 `(1, 0)` 在加总观测通道下像值同为 `1`） |
| 复合假设与多辅助通道观测失配模型（`D`） | `L0` `Entails` | `HolisticAblationBundle`、`holistic_mismatch_negates_conjunction` | `confounded_two_factor_change_blocks_unique_attribution` |
| 单因子受控消融归因定理（`T`） | `L0` `conjunction_contrapositive` + `HolisticAblationBundle` | `single_factor_ablation_isolates_fault` | — |
| 标定集与确认集严格分离准则（`D`） | `L0` `Disjoint` | `CalibrationValidationSeparation`、`validation_sample_not_in_calibration` | 配合 `L0` `forall_domain_overreach_counterexample` 阻断域外推广 |
| 同度量标准强基线覆盖准则（`D`） | `L0` `Subset` | `SymmetricBaselineSpec`、`symmetric_baseline_preserves_qualification` | 配合 `L1` `subspace_approx_not_below_best_bound` 消解比较参照基线佯谬 |
| 多查询全周期摊销成本比较定理（`T`） | `L1` `nonneg_list_sum_dominates_member` + `SymmetricBaselineSpec` | `AmortizedLifecycleCostSpec`、`amortized_lifecycle_cost_bounds`、`amortized_n_query_cost_bounds` | `weak_baseline_inflates_apparent_speedup_and_breakeven` |

## 二、本层禁入边界

- 严禁在 `L2E` 概念、定理名、见证构造与案例说明中引入阻力、流场、动量、压力、黏性、状态方程、伽利略变换、代表体元等 `L2H` 领域术语。
- 严禁将仅在单一有损观测通道或弱基线上达标的经验结论放大为全域通用优势。
