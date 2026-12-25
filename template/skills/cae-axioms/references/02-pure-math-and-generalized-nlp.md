# 纯数学基础、度规张量与赋距空间分界、测度鞅与广义非线性规划参考手册

本手册覆盖十四扇区（`1+5+6+2` 四环架构）三维单向无环公理图中处于第 0 环纯逻辑根扇区之后、第 2 环物理统计演化与第 3 环有限计算机器之前的第 1 环五个无争议基本数学扇区：`algebra_operator`（代数、局部层与非对易算子）、`diff_geom_measure`（微分流形、外微分斯托克斯与度规张量）、`measure_stochastic`（测度论、滤子鞅与随机分析基础）、`param_manifold_nlp`（参数流形与广义非线性规划）以及 `functional_metric_space`（泛函分析、赋距与内积空间）。按照第一级防倒灌规则（`anti_backflow_rules`），第 1 环全部五个数学与测度随机基础扇区均严禁混挂或反向依赖第 2 环物理、平衡统计热力学、连续演化方程及第 3 环离散载体；其中纯数学核心四扇区（`algebra_operator`、`diff_geom_measure`、`param_manifold_nlp`、`functional_metric_space`）严禁登记或继承任何 `H` 类经验假设，`measure_stochastic` 扇区内的路径二次变差支线以显式可选假设（`H`）形式挂载于测度与滤子鞅纯数学基础之上。

## 一、代数、多态算子与非对易结构（`algebra_operator`）

- **显式多态承载结构与代数不变性**：不依赖具体浮点数或整数实现，以 `OrderedValueDomain`、`AdditiveCancelGroup`、`IntegralDomain`、`OrderedIntegralDomain` 承载通用大小比较、抵消、无零因子律与有序整环乘法保序。在整环与有序整环上分别证得：加性基准平移保持差值不变而破缺绝对值比值（`additive_gauge_shift_preserves_diff_breaks_ratio`）、异尺度归一化加权偏序在独立正缩放下不变而未归一化直接加和发生序反转（`normalized_weighted_order_invariance_and_unnormalized_reversal`），以及大基准偏移保持净增量偏差而将总量相对误差任意稀释（`large_pedestal_dilutes_relative_error_preserves_increment_gap`）。
- **反对称对偶抵消与常数检验模态守恒**：相邻成对反对称交换项之和恒为零元（`antisymmetric_pair_sum_cancels`）；在检验子空间残差正交框架下，局部净平衡量归零依赖检验子空间显式包含常数检验模态（`constant_mode_yields_conservation`）。反之由 `constant_mode_zero_not_entails_pointwise_zero` 证得，核空间反对称扰动可使常数模态配对归零与局部点态非零并存，阻断由全局积分守恒逆推逐点归零。
- **算子非对易性与步后分裂不动点漂移**：对任意两个算子 $A, B$，若复合交换子余项非零，则复合次序不可互换；当主演化算子 $A$ 存在不动点 $u^*$（$A(u^*) = u^*$）且步后算子 $B$ 与 $A$ 在 $u^*$ 处的交换子余项非零时，由 `post_step_splitting_ejects_fixed_point` 经反证法证得复合步必将该原不动点逐出（$B(A(u^*)) \neq u^*$）并随步长发生定常解漂移。
- **局部层重叠粘合与莱布尼茨代数导子**：吸收格洛腾迪克局部可观测量粘合与代数切空间思想，严格区分满足层粘合公理的层规格（`SheafOverlapGluingSpec`）与一般无需满足粘合公理的预层，且不将仅适用于交换环的素谱结构强加于非对易量子或测度支线。在层规格下，任意局部截面族重叠相容（零一阶上边缘跳变）时存在唯一全局粘合截面（`sheaf_overlap_agreement_glues_unique_global_section`）；一般预层因缺乏层粘合公理，即便重叠限制一致亦不保证全局粘合；而当界面双侧迹存在非零上边缘跃度（如 `4` 与 `7`）时，限制交换相容公理（`overlap_compat`）直接证伪公共单值 $C^0$ 全局截面存在（`presheaf_coboundary_jump_blocks_global_c0_section_witness`）。在交换整环上，由莱布尼茨乘积律推出零元导数为零与切算子平方切律 $D(a\cdot a) = a\cdot D(a) + D(a)\cdot a$（`leibniz_derivation_zero_and_square_rule`）。
- **保结构伴随配对、零阶模态直和解耦、等变零核与原点导数微扰放大**：在 `SummationByPartsAdjointSpec` 上由 `sbp_grad_neg_div_adjoint_preserves_work` 证得零边界通量下离散梯度与负散度精确互为伴随并对无散场保持零做功；在 `ZerothModeFilterDecouplingSpec` 上由 `zeroth_mode_unfiltered_conservation_direct_sum` 依托幂等线性投影将状态空间直和分解为零阶常数模态与高阶核模态，保证仅作用于高阶核空间的滤波算子精确保持零阶守恒；在抽象零核算子结构 `EquivariantZeroKernelSpec` 上由 `equivariant_zero_kernel_unique_root_preserves_symmetry` 在纯代数层证出等变唯一零核解对称保持；在 `OriginDerivativePerturbationAmplificationSpec` 上由 `origin_large_slope_amplifies_small_perturbation` 证出原点斜率严格大于 1 的高阶多项式迭代必放大近零微扰（在达到 $m$ 阶局部收敛的唯一最低次数 $2m-1$ 次奇次符号多项式族内，提升局部收敛阶必增大原点一阶导数斜率；若放宽次数上限虽可改变斜率单调性，如三阶最低次五次多项式原点斜率 $15/8 < 2$ 小于非最低次二阶五次多项式斜率 $2$，但凡斜率大于 $1$ 仍严格放大近零微扰）。

## 二、微分几何度规张量与泛函分析赋距空间的严格分界

基本学科中，“度规张量”与“赋距空间度量”分属不同数学结构，严禁混同：

| 结构 | 所属基本学科扇区 | 核心定义 | 与另一结构的关系 |
| --- | --- | --- | --- |
| **双线性度规张量**（`BilinearMetricTensorSpec`） | 微分几何（`diff_geom_measure`） | 切空间上的对称双线性配对 $g(x,y) = g(y,x)$，满足左加性 $g(x_1 + x_2, y) = g(x_1, y) + g(x_2, y)$ 与 $g(0,y)=0$，**不预设正定性** | 经黎曼正定性（`RiemannianPositiveMetricSpec`）排除一切非零零锥向量（`riemannian_metric_excludes_nonzero_null_vectors`）后方可诱导赋距空间度量；不定号洛伦兹与闵可夫斯基度规存在非零类光零锥 $g(v,v)=0$，直接违背赋距同一律（`indefinite_null_vector_violates_metric_identity` 与构造性分岔见证 `riemannian_pos_def_vs_lorentzian_null_cone_witness`） |
| **赋距空间度量**（`IsMetric`） | 泛函分析（`functional_metric_space`） | 集合上的非负对称函数 $d(x,y)$，严格满足不可分同一律 $d(x,y)=0 \iff x=y$ 与三角不等式 | 用于定义逼近子空间最佳误差下界、算子逆有界性、泛函强制误差桥接与一致收敛界 |

- **抽象点集区域、外微分复形 $d_1(d_0 f)=0$、广义斯托克斯对偶、正定度规体积测度与子域共享界面跳变**：在未引入正体积物理假设与具体网格拓扑前，分片边界跳跃配对恒等式（`piecewise_telescoping_jump_identity`）已在纯微分几何与代数扇区成立；子域分部积分若遗漏内部共享界面跳变则严格偏离整域简化和（`SubdomainSharedInterfaceJumpOmissionSpec`、`subdomain_ibp_omitting_shared_interface_jump_mismatch`）。进一步在多态微分形式与链配对结构（`ExteriorStokesDualitySpec`）上，外微分幂零 $d_1(d_0 f)=0$ 与广义斯托克斯边界对偶 $\langle d_1\omega, c\rangle = \langle \omega, \partial c\rangle$ 共同导出恰当形式沿闭合链积分为零（`exterior_nilpotent_stokes_exact_boundary_vanishes`）。无度规抽象光滑流形本身无坐标无关积分测度，在耦合黎曼正定度规与可加测度的 `MetricInducedVolumeMeasureSpec` 上由 `metric_induced_volume_pullback_invariant_and_positive_weight` 证出正体积密度权重拉回守恒及非单位雅可比下省略权重必失配。当连续参数族在有界柱域边界上沿程（含起终点与中间点）处处非退化时，由 `ContinuousDeformationDegreeSpec` 与 `admissible_deformation_preserves_boundary_degree` 经相邻局部不变性传递链保证边界拓扑度保持不变，无需提前绑定具体剖分网格。

## 三、参数流形、弯曲约束回缩与广义非线性规划（`param_manifold_nlp`）

广义非线性规划与参数流形结构先于具体连续 `DAE/PDE` 与离散网格载体，因为绝大多数变分问题、隐式残差求根与多目标优化均可归约至带约束参数流形上的泛函极值与约束回缩问题：

- **连通凸域与 Jensen 上界**：凸泛函组合上界要求定义域满足连通凸性；不连通的分片局部凸域可在跨分支中点处严格违反 Jensen 不等式。
- **弯曲约束子流形非线性回缩、实松弛平方等式流形与仿射不变自然步**：沿弯曲流形切空间迈出的纯线性切向步会因二阶曲率余项偏离约束零集；叠加法向回缩补偿后，单步与多步演化轨迹可保持于约束流形之上。针对各向异性曲率不等式边界上事后欧氏正交投影引发的非驻点法向停滞，在 `RealSlackManifoldStationaritySpec` 上由 `real_slack_manifold_complementarity_and_unblocked_tangent` 以实松弛平方转化为光滑等式子流形，导出互补乘子二择一、非负可行性自动保持及切向滑移消解法向停滞；在 `AffineInvariantMonotoneStepSpec` 上由 `affine_invariant_monotone_step_invariance_and_progress` 证得自然步长对左可逆仿射预处理严格不变且单调推进。
- **子集覆盖振荡非负界与纯数学结构**：在耦合 `Subset` 与赋距空间 `IsMetric` 的 `SubsetCoverOscillationSpec` 上，由 `subset_nonneg_with_cover_oscillation_bound` 在不引入具体网格或采样载体的前提下给出子集非负叠加覆盖振荡余项界的全域下界控制。
- **局部一阶驻点陷阱、全局下界证书与分层约束界**：对非凸泛函 $f$，局部一阶驻点残差归零属多对一商映射折叠（`local_stationarity_many_to_one_unmeasurable_global_opt`），与全局最优性之间记为已证非蕴涵（`proven_non_entailments`）。独立构造覆盖松弛超集并经论域反变继承至可行域 $D$ 的 `GlobalLowerBoundCertSpec` 后，可经 `global_lower_bound_cert_bounds_optimality_gap` 严格给出 $l \le f(u^*) \le f(u)$ 的可测最优性间隙界；进一步导出乘积域单坐标截面冻结次优上界（`product_slice_freeze_suboptimal_upper_bound`）、隐式多值约束单支选择次优上界（`implicit_multivalued_single_branch_suboptimal_bound`）、乘积包络下界松弛非对称裕度（`product_envelope_lower_bound_asymmetric_margin`）以及串联分层可行域投影与下游有损匹配裕度保持（`sequential_projection_feasibility_and_lossy_margin_bound`）。

## 四、泛函分析、强制误差桥接与一致逆稳定（`functional_metric_space`）

- **泛函误差强制转换**：仅当非负泛函在可行域上具备显式强制桥接函数将子水平集映射至目标度量上界时，泛函单步不增才转化为度量误差上界（`coercive_sublevel_to_error_bound`）。
- **逼近子空间最佳误差下界**：在固定有限维逼近子空间内，无论如何改进优化策略或相对弱基线取得多大降幅，解的误差永不严格小于正交补方向对应的最佳逼近下界（`subspace_approx_not_below_best_bound`）。
- **一致逆稳定、索引族收敛与两点差分余项界**：在去网格化的 `UniformFamilyConvergenceSpec` 上，由 `uniform_family_error_bound` 证得从残差界推出误差界须具备与索引族参数无关的一致逆稳定增益；逐点稳定不足以替代一致逆稳定（`per_index_bound_not_uniform_family_convergence`）。此外由 `uniform_value_approx_two_point_diff_bound` 证得泛函值一致逼近 $|\tilde{f}-f|\le\varepsilon$ 仅控制两点增量误差至 $2\varepsilon$，不能自动控制微小间距下的差分斜率误差。

## 五、测度论、滤子鞅塔律与随机分析支线（`measure_stochastic`）

- **非负有限可加测度不交单调（纯数学）**：在抽象事件代数上的 `AdditiveMeasureSpaceSpec` 中，由空集零测、不交可加与非负性推得任意包含关系下的测度单调递增（`additive_measure_monotone_on_disjoint_extension`），不依赖具体勒贝格实现或离散求积网格。
- **单调滤子鞅塔律期望守恒（纯数学）**：在递增信息滤子与条件期望塔律结构（`FilteredMartingaleSpec`）上，跨多层时刻的鞅序列保持条件期望与无条件期望双重守恒（`filtered_martingale_tower_expectation_conservation`），构成随机微积分与蒙特卡罗无偏估计的纯数学根基。
- **路径二次变差分岔、伊藤二阶修正与边缘投影非蕴涵**：在测度与滤子鞅之上，光滑有界变差路径（`SmoothZeroQuadVarHyp`，由 `smooth_zero_qv_eliminates_second_order_ito_drift` 证得二阶伊藤漂移恒零）与布朗粗糙路径（`BrownianPositiveQuadVarHyp`，非零二次变差经曲率耦合映射强制导出非零伊藤二阶修正项，由 `brownian_positive_qv_forces_nonzero_ito_correction` 证得）构成互斥路径假设对，二者同链共现按爆炸原理阻断；同时在纯测度论专职结构 `MarginalProjectionMeasureIndistinguishableSpec` 上由 `marginal_projection_measure_indistinguishable` 证得有限维边缘投影同像不可区分全路径概率测度律，该关系在语法核心表中独立登记为 `proven_non_entailments`。
- **跨扇区耦合汇合定理**：由全局 $C^0$ 连续参考空间的零界面跃度自动导出相邻片区在重叠迹映射下相容并在层规格下粘合唯一单值全局截面，同时与共享内界面邻域盒上的外微分广义斯托克斯边界对偶联合成立（`sheaf_stokes_c0_single_valued_synthesis`），在不提前绑定网格的前提下把代数层粘合、微分形式边界对偶与工程可测单值参考场耦合在同一无矛盾有向无环图上。
