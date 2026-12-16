# 第 1 层速查表：通用计算数学、多态代数与三条纵向母线

第 1 层（`L1`）仅承载不依赖物理假设（`L2H`）与实验评估模型（`L2E`）的多态代数载体、数值分析结构与机器证明定理。具体算术载体 `整数`（`L1.Int`）孤立置于 `L1` 末尾且不作为任何上位或同层概念的依赖项，仅用于结构非空见证与构造性反例。案例细目见 `cases/cases.jsonl`，跨案例推导见 `docs/axiom-column/02` 至 `05`。

## 一、多态基础载体（P 类与基础 D、T 类）

| 结构与概念 | 核心签名（`CoreSignatures.lean`） | 核心性质与依赖角色 |
| --- | --- | --- |
| 有序值域与零元 | `OrderedValueDomain (V : Type u)`、`sumList` | 反对称偏序 `le`、严格序 `lt`、保序加法；导出 `sumList_nonneg`、`nonneg_sum_dominates_parts`、`nonneg_list_sum_dominates_member` |
| 可消去交换加法群 | `AdditiveCancelGroup (G : Type u)` | 导出 `antisymmetric_pair_sum_cancels`、`antisym_contact_exchange_cancels` 与四项重排群代数 |
| 交换整环 | `IntegralDomain (R : Type u)` | 无零因子律 `no_zero_divisors`、无分母整式展开；导出 `integral_domain_mul_nonzero` |
| 抽象点集区域与度量 | `AbstractRegion Pt`、`IsMetric`、`ZeroOnRegion` | 允许空集与零测度子域，不预设正体积假设；`IsMetric` 强制非负、同一、对称与三角不等式 |
| 线性投影 | `LinearSubspaceSpec`、`IdempotentLinearProj` | 导出 `idempotent_proj_preserves_component`、`idempotent_proj_fixes_image_with_kernel_perturbation` |

## 二、三条共享纵向演绎母线与下游结构

| 纵向母线 | 上位母结构 | 派生结构与核心定理（`CoreSignatures.lean`） | 配套见证（`CaseWitnesses.lean`） |
| --- | --- | --- | --- |
| **母线 A：量词次序与一致稳定** | `L0` `exists_forall_implies_forall_exists` + `L1` `InverseStability` | `UniformMeshConvergenceSpec`（`uniform_mesh_family_error_bound`）、`SublevelStep`、`CoerciveBridge`（`coercive_sublevel_to_error_bound`）、`discrete_error_upper_bound` | `pointwise_not_uniform_quantifier_order`、`per_mesh_bound_not_uniform_mesh_convergence`、`unbridged_decrease_not_error_bound`、`zero_residual_nonunique_counterexample` |
| **母线 B：子空间残差正交与边界配对** | `L1` `SubspaceResidualPairing`（`subspace_orthog_sum_zero`）+ `AdditiveCancelGroup` | `ConstantModeConservationSpec`（`constant_mode_yields_conservation`）、`PiecewiseJumpPairingSpec`（由单光滑片边界差推导 `piecewise_telescoping_jump_identity`、`piecewise_pairing_equals_outer_iff_zero_jump`）、`SubspaceApproxLowerBoundSpec`（`subspace_approx_not_below_best_bound`） | `missing_constant_mode_breaks_balance_despite_flux_cancel`、`piecewise_discontinuous_omits_interior_jump_error`、`span_sampling_trapped_in_subspace_orthogonal_complement` |
| **母线 C：非交换算子复合与交换子** | `L1` `OperatorCommutatorSpec`（`nonzero_commutator_breaks_operator_exchange`） | `PostStepSplittingSpec`（`post_step_splitting_ejects_fixed_point`） | `post_filter_shifts_fixed_point_with_step_size`、`dg_zeroth_moment_eq_unmodified_yet_trajectory_coupled`、`saddle_pressure_residual_zero_not_divergence_free` |

## 三、凸性、采样正性、弯曲流形与近似算术

| 主题结构 | 核心签名与定理（`CoreSignatures.lean`） | 配套见证 |
| --- | --- | --- |
| 连通凸域与有限采样 | `ConnectedConvexSpec`（`connected_convex_jensen_bound`）、`SampledPositivitySpec`（`sampled_positivity_with_oscillation_bound`） | `disconnected_piecewise_convex_violates_jensen`、`lobatto_nodes_positive_interior_negative_witness`、`lumped_row_sum_negative_diagonal_witness` |
| 弯曲约束流形回缩 | `ManifoldRetractionSpec`（二阶曲率余项展开与法向补偿）：`tangent_step_drifts_off_curved_manifold`、`manifold_retraction_stays_on_manifold` | `curved_parabola_chord_off_manifold_counterexample`、`nonsmooth_limiter_newton_two_cycle_witness` |
| 近似非结合加法载体 | `ApproxNonAssocAddSpec`（`approx_add_nonzero_gap_breaks_assoc`） | `nonassoc_rounding_breaks_reflection_symmetry` |

## 四、本层禁入边界

- 严禁引入质量、动量、压力、黏性、导热、伽利略变换、相变、热力学、代表体元等 `L2H` 物理词汇，或标定集、确认集、消融、基线、代理成本等 `L2E` 评估词汇；严禁在 `L1` 登记 `H` 类假设。
