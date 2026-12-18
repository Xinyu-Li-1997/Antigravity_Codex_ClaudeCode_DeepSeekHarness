---
article_id: "CAE-COL-05"
title: "专题五：量词次序与网格族一致稳定、弯曲流形曲率回缩及非结合舍入破缺"
mechanisms:
  - manifold_and_convergence
facets:
  - algebra_operator
  - continuous_dae_pde
  - diff_geom_measure
  - finite_machine_arith
  - functional_metric_space
  - logic_identifiability
  - param_manifold_nlp
  - quantum_operator
  - rational_mechanics
  - relativity_spacetime
throughlines:
  - cost_vs_cert
  - error_residual
  - finite_machine
  - knowability
concept_cids:
  - h_3870666fd774
  - h_b05fd8db5d24
  - h_df92d82756b3
  - h_bc145592256e
  - h_f25a1bce1a61
  - h_47446d96757c
  - h_9b284c897341
  - h_2d90538765f4
  - h_3f8477a0f14e
  - h_eb501e4b6669
  - h_fb4b6d1e5602
  - h_fa45b624e8c5
  - h_b72a5c864ca0
  - h_c14da7a4892f
  - h_159241a8e8c8
  - h_a2d23b6664fa
  - h_526d5d5268b7
  - h_1625c6a117de
  - h_e203101461d0
  - h_921e38066df9
  - h_b9caa3320e96
  - h_242e04334352
  - h_329cac2f3577
  - h_14b7fbb1f427
  - h_c251c47a294a
  - h_9e212ccf95e3
  - h_62b44cc33e1b
  - h_279764b8753f
  - h_999f771b187f
  - h_446cc53cf11d
  - h_f37b036e4ec5
  - h_a6f47ce67b1b
  - h_9ae2c993b92a
case_ids:
  - CAE-AX-0032
  - CAE-AX-0033
  - CAE-AX-0035
  - CAE-AX-0034
  - CAE-AX-0036
  - CAE-AX-0037
  - CAE-AX-0038
  - CAE-AX-0073
  - CAE-AX-0074
  - CAE-AX-0075
  - CAE-AX-0039
  - CAE-AX-0042
  - CAE-AX-0040
  - CAE-AX-0043
  - CAE-AX-0044
  - CAE-AX-0041
  - CAE-AX-0100
  - CAE-AX-0101
  - CAE-AX-0102
  - CAE-AX-0103
  - CAE-AX-0104
  - CAE-AX-0105
  - CAE-AX-0106
lean_theorems:
  - CaeAxioms.Core.sublevel_step_intro
  - CaeAxioms.Core.coercive_sublevel_to_error_bound
  - CaeAxioms.Core.discrete_error_upper_bound
  - CaeAxioms.Core.exists_forall_implies_forall_exists
  - CaeAxioms.Core.uniform_family_error_bound
  - CaeAxioms.Core.uniform_inverse_family_error_bound
  - CaeAxioms.Core.unbridged_decrease_not_error_bound
  - CaeAxioms.Core.zero_residual_nonunique_counterexample
  - CaeAxioms.Core.pointwise_not_uniform_quantifier_order
  - CaeAxioms.Core.per_index_bound_not_uniform_family_convergence
  - CaeAxioms.Core.exact_lattice_superaccumulator_order_and_grouping_invariant
  - CaeAxioms.Generated.thm_h_1625c6a117de
  - CaeAxioms.Core.local_stationarity_many_to_one_unmeasurable_global_opt
  - CaeAxioms.Core.global_lower_bound_cert_bounds_optimality_gap
  - CaeAxioms.Witnesses.nlp_local_stationary_trap_vs_lower_bound_cert_witness
  - CaeAxioms.Generated.thm_h_921e38066df9
  - CaeAxioms.Core.dae_pde_zero_residual_uniqueness_undetermined
  - CaeAxioms.Core.orthog_decomp_induces_approx_lower_bound
  - CaeAxioms.Core.subspace_approx_not_below_best_bound
  - CaeAxioms.Witnesses.span_sampling_trapped_in_subspace_orthogonal_complement
  - CaeAxioms.Core.tangent_step_drifts_off_curved_manifold
  - CaeAxioms.Core.manifold_retraction_stays_on_manifold
  - CaeAxioms.Core.manifold_retraction_multistep_invariance
  - CaeAxioms.Core.curved_parabola_chord_off_manifold_counterexample
  - CaeAxioms.Witnesses.nonsmooth_limiter_newton_two_cycle_witness
  - CaeAxioms.Core.approx_add_nonzero_gap_breaks_assoc
  - CaeAxioms.Core.approx_nonassoc_clamped_witness
  - CaeAxioms.Core.inexact_arithmetic_perturbed_error_bound
  - CaeAxioms.Witnesses.nonassoc_rounding_breaks_reflection_symmetry
  - CaeAxioms.Core.product_slice_freeze_suboptimal_upper_bound
  - CaeAxioms.Core.implicit_multivalued_single_branch_suboptimal_bound
  - CaeAxioms.Core.sequential_projection_feasibility_and_lossy_margin_bound
  - CaeAxioms.Core.uniform_value_approx_two_point_diff_bound
  - CaeAxioms.Witnesses.product_slice_freeze_bilinear_suboptimal_witness
  - CaeAxioms.Generated.thm_h_999f771b187f
  - CaeAxioms.Witnesses.uniform_value_approx_constant_slope_loss_witness
  - CaeAxioms.Generated.thm_h_f37b036e4ec5
  - CaeAxioms.Witnesses.implicit_multivalued_two_branch_missed_optimum_witness
  - CaeAxioms.Generated.thm_h_a6f47ce67b1b
  - CaeAxioms.Witnesses.projected_stationary_truncation_suboptimal_witness
  - CaeAxioms.Witnesses.negative_covariance_nonmonotone_endpoint_worse_witness
  - CaeAxioms.Witnesses.sequential_greedy_empty_fiber_witness
  - CaeAxioms.Generated.thm_h_9ae2c993b92a
  - CaeAxioms.Witnesses.lossy_downstream_drift_breaches_safety_margin_witness
verification_status: "KERNEL_VERIFIED"
---

# 专题五：量词次序与网格族一致稳定、弯曲流形曲率回缩及非结合舍入破缺

本专题汇编 `logic_identifiability` 母线 A 向纯数学扇区逼近与稳定理论的纵向投射，以及有限维逼近子空间下界、弯曲约束流形回缩、非光滑牛顿迭代与非结合近似算术载体四组机制。上位多态载体与有限计算机器定义见 `template/skills/cae-axioms/references/02-pure-math-and-generalized-nlp.md` 与 `template/skills/cae-axioms/references/04-finite-machine-c0-reference-and-cost.md`。

## 一、子水平集桥接、固定网格逆稳定与网格族一致收敛（母线 A 向纯数学扇区投射）

### 1. 形式签名与前提域

- `SublevelStep`：$\phi(u_1) \le \phi(u_0)$；`CoerciveBridge`：存在单调转换函数 $g$ 使 $\forall u,\ e(u) \le g(\phi(u))$。
- `InverseStability`：在满足多态度量公理 `IsMetric` 的空间上，$d(u, u_{\mathrm{ref}}) \le g(\|r(u)\|)$（$g$ 单调保零），叠加局部截断残差界 $\|r(u)\| \le b$。
- `UniformFamilyConvergenceSpec`：存在独立于指标 $k \in I$ 的单一单调保零增益函数 $g_{\mathrm{unif}}$，满足 $\forall k,\ e_k \le g_{\mathrm{unif}}(r_k)$ 与 $r_k \le b_k$。

### 2. 定理与纵向推导关系

- **子水平集与强制桥接分离**（`CaeAxioms.Core.sublevel_step_intro`，`CAE-AX-0032`；`CaeAxioms.Core.coercive_sublevel_to_error_bound`，`CAE-AX-0033`）：仅由 $\phi(u_1) \le \phi(u_0)$ 只得子水平集驻留；补齐 `CoerciveBridge` 后推出 $e(u_1) \le g(\phi(u_0))$。
- **固定尺度离散误差上界**（`CaeAxioms.Core.discrete_error_upper_bound`，`CAE-AX-0035`）：由 `InverseStability` 与 $\|r(u)\| \le b$ 导出 $d(u, u_{\mathrm{ref}}) \le g(b)$。
- **母线 A 量词次序投射与指标化逆稳定族桥接**（`CaeAxioms.Core.exists_forall_implies_forall_exists` $\to$ `CaeAxioms.Core.uniform_family_error_bound`、`CaeAxioms.Core.uniform_inverse_family_error_bound`）：索引族一致收敛要求 $\exists g_{\mathrm{unif}}\,\forall k$，严格强于逐项逆有界 $\forall k\,\exists C_k$；当逐项 `InverseStability` 族共享同一与指标无关的增益函数时，直接导出一致索引族误差上界。

### 3. 构造性反模型与佯谬坐标分解表

| 案例编号 | 类别 | 失效位置或消解坐标轴 | 核验见证与核心构造 |
| --- | --- | --- | --- |
| `CAE-AX-0032` | `positive` | `—` | 泛函单步不增锁定子水平集：`CaeAxioms.Core.sublevel_step_intro` |
| `CAE-AX-0033` | `positive` | `—` | 补齐强制桥接导出误差上界：`CaeAxioms.Core.coercive_sublevel_to_error_bound` |
| `CAE-AX-0034` | `counterexample` | `target_claim` | 无强制桥接下降不控误差：`CaeAxioms.Core.unbridged_decrease_not_error_bound`——$\phi(x) = x^2$、$e(x) = (x - 2)^2$、步进 $2 \to 0$、容差 $\varepsilon = 1$；泛函由 $4$ 降至 $0$，误差升至 $4 > 1$ |
| `CAE-AX-0035` | `positive` | `—` | 固定尺度逆稳定与残差界：`CaeAxioms.Core.discrete_error_upper_bound` |
| `CAE-AX-0036` | `counterexample` | `target_claim` | 零残差不蕴涵解唯一：`CaeAxioms.Core.zero_residual_nonunique_counterexample`——$R(x) = x(x - 1)$ 在 $x = 0$ 与 $x = 1$ 两处均为零 |
| `CAE-AX-0037` | `paradox` | `quantifier_order` | 逐点逼近与一致收敛量词次序消解：`CaeAxioms.Core.pointwise_not_uniform_quantifier_order`——关系 $\mathrm{Close}(x, n) \equiv (x \le n)$ 在 $\mathbb{N}$ 上满足 $\forall x\,\exists N\,\forall n \ge N,\ x \le n$，但对任意固定 $N$ 在 $x = N + 1$ 处失败 |
| `CAE-AX-0038` | `counterexample` | `target_claim` | 逐项逆有界增益发散不收敛：`CaeAxioms.Core.uniform_family_error_bound` 与 `CaeAxioms.Core.per_index_bound_not_uniform_family_convergence`——逐项残差 $r_k = \frac{1}{k+1} \to 0$，增益因子 $C_k = k + 1$ 随 $k$ 发散，误差恒为 $e_k = 1$ 不趋零 |
| `CAE-AX-0073` | `positive` | `—` | 精确整数格点超累加器：`CaeAxioms.Core.exact_lattice_superaccumulator_order_and_grouping_invariant` 与 `CaeAxioms.Generated.thm_h_1625c6a117de`——经单射嵌入可消去交换加法群后，归约恢复严格交换律与结合律 |
| `CAE-AX-0074` | `fallacy` | `inference_leap` | 广义非线性规划驻点陷阱与全局下界证书：`CaeAxioms.Core.local_stationarity_many_to_one_unmeasurable_global_opt`、`CaeAxioms.Core.global_lower_bound_cert_bounds_optimality_gap`、`CaeAxioms.Witnesses.nlp_local_stationary_trap_vs_lower_bound_cert_witness` 与 `CaeAxioms.Generated.thm_h_921e38066df9`——局部一阶驻点残差归零属多对一折叠，须由全局下界证书控住最优性间隙 |
| `CAE-AX-0075` | `counterexample` | `target_claim` | 连续 DAE/PDE 零残差解唯一性待定：`CaeAxioms.Core.dae_pde_zero_residual_uniqueness_undetermined`——演化残差与代数约束归零同时存在多解与单解模型，解唯一性保持语义待定 |

### 4. 核验判据

- 仅证得目标函数下降或训练损失下降时，缺少 `CoerciveBridge` 不得宣称解误差满足容差。
- 网格加密收敛证明必须给出与网格指标 $k$ 无关的一致稳定增益 $g_{\mathrm{unif}}$；逐网格逆有界不得替代一致稳定性。

## 二、有限维逼近子空间正交补误差下界

### 1. 形式签名与前提域

- 有限维线性逼近子空间 $V_h \subseteq V$，候选解 $u_h \in V_h$，目标状态 $u \in V$ 及其相对 $V_h$ 的固有最佳逼近下界 $d_{\min}(u, V_h)$。

### 2. 定理与纵向推导关系

- **正交能量分解诱导子空间逼近下界**（`CaeAxioms.Core.orthog_decomp_induces_approx_lower_bound`、`CaeAxioms.Core.subspace_approx_not_below_best_bound`，`CAE-AX-0039`）：由非负求和支配律（专题三）与正交能量分解 $E(u - u_h) = E(u_{\parallel} - u_h) + E(u_{\perp})$ 直接构造子空间逼近下界，确立任意 $u_h \in V_h$ 满足 $d(u, u_h) \ge d_{\min}(u, V_h)$。本下界在 `carrier_poly_vv` 中支撑代理方法比较参照基线消解（专题七）。

### 3. 构造性反模型与佯谬坐标分解表

| 案例编号 | 类别 | 失效位置或消解坐标轴 | 核验见证与核心构造 |
| --- | --- | --- | --- |
| `CAE-AX-0039` | `positive` | `—` | 有限维子空间正交补误差下界：`CaeAxioms.Core.subspace_approx_not_below_best_bound` 与 `CaeAxioms.Witnesses.span_sampling_trapped_in_subspace_orthogonal_complement`——快照张成 $xy$ 平面 $\{(c_1, c_2, 0)\}$，目标 $(0, 0, 3)$，对任意 $(c_1, c_2) \in \mathbb{Z}^2$ 满足 $c_1^2 + c_2^2 + (0 - 3)^2 \ge 9$ |

### 4. 核验判据

- 降阶模型或离散空间系数优化的误差下界评估须先核定目标在逼近子空间正交补上的固有投影残余；优化器改进仅作用于子空间内部。

## 三、弯曲约束流形二阶曲率偏离、法向回缩与非光滑牛顿极限环

### 1. 形式签名与前提域

- `ManifoldRetractionSpec X G`：流形 $\mathcal{M} = \{u \in X \mid C(u) = 0\}$，可消去交换加法群 $(G, +, 0, -)$，配备两条底层生成公理（不将回缩保流形预设为输入字段）：

$$C\bigl(\mathrm{tangentStep}(u, d)\bigr) = C(u) + DC(u)[d] + \kappa(u, d)$$

$$C\bigl(\mathrm{retract}(u, d)\bigr) = C\bigl(\mathrm{tangentStep}(u, d)\bigr) - \kappa(u, d)$$

### 2. 定理与纵向推导关系

- **切向步偏离弯曲流形**（`CaeAxioms.Core.tangent_step_drifts_off_curved_manifold`）：当 $C(u) = 0$、$DC(u)[d] = 0$ 且 $\kappa(u, d) \neq 0$ 时，导出 $C(\mathrm{tangentStep}(u, d)) = \kappa(u, d) \neq 0$。
- **法向补偿回缩单步与多步轨迹保持**（`CaeAxioms.Core.manifold_retraction_stays_on_manifold`、`CaeAxioms.Core.manifold_retraction_multistep_invariance`，`CAE-AX-0042`）：在相同前提下，由群逆元律消去 $\kappa(u, d) - \kappa(u, d) = 0$，导出单步 $C(\mathrm{retract}(u, d)) = 0$；对任意有限切向步序列 `dirs` 执行递归回缩轨迹 `runRetractedSteps`，列表归纳严格导出终态仍精确驻留流形 $C(u_n) = 0$。

### 3. 构造性反模型与佯谬坐标分解表

| 案例编号 | 类别 | 失效位置或消解坐标轴 | 核验见证与核心构造 |
| --- | --- | --- | --- |
| `CAE-AX-0040` | `counterexample` | `target_claim` | 弯曲流形弦中点与切向偏离：`CaeAxioms.Core.tangent_step_drifts_off_curved_manifold` 与 `CaeAxioms.Core.curved_parabola_chord_off_manifold_counterexample`——抛物线 $C(x, y) = y - x^2 = 0$ 上两点 $(-1, 1)$、$(1, 1)$ 的弦中点 $(0, 1)$ 满足 $1 \neq 0^2$；沿真实 Fréchet 切向导数 $DC(x,y)[d_x,d_y]=d_y-2xd_x$ 的切向步 $(x + \delta, y + 2x\delta)$ 遗留曲率余项 $-\delta^2$，精确回缩 $(x + \delta, y + 2x\delta + \delta^2)$ 抵消该项 |
| `CAE-AX-0042` | `positive` | `—` | 约束子流形单步与多步回缩轨迹保持：`CaeAxioms.Core.manifold_retraction_stays_on_manifold`、`CaeAxioms.Core.manifold_retraction_multistep_invariance`——从 $C(u_0) = 0$ 出发沿满足切空间条件的步列 `dirs` 递归执行 `runRetractedSteps`，任意步数后保持 $C(u_n) = 0$（词条 `h_a2d23b6664fa`） |
| `CAE-AX-0043` | `counterexample` | `target_claim` | 非光滑限制器引发无阻尼牛顿二周期极限环：`CaeAxioms.Witnesses.nonsmooth_limiter_newton_two_cycle_witness`——分段映射 $N(x) = -1\ (x \ge 0)$、$1\ (x < 0)$ 在零点邻域产生 $1 \mapsto -1 \mapsto 1$ 持续二周期振荡 |

### 4. 核验判据

- 在非零曲率约束流形上沿切空间零核更新时，必须显式提供曲率补偿回缩映射 `retract` 并验证 $C(\mathrm{retract}(u, d)) = 0$。
- 含非光滑斜率限制器的无阻尼牛顿迭代须核验雅可比光滑性或全局化阻尼条件，不得假定局部二次收敛自动成立。

## 四、非结合有限精度算术载体破缺

### 1. 形式签名与前提域

- `ApproxNonAssocAddSpec F G A`：配备近似加法 $\oplus : F \times F \to F$ 与三元结合余项 $\mathrm{assocGap} : F \times F \times F \to G$（满足 $(a \oplus b) \oplus c = a \oplus (b \oplus c) \iff \mathrm{assocGap}(a, b, c) = 0$），独立于精确数学加法群。

### 2. 定理与纵向推导关系

- **非零结合间隙破缺与舍入扰动逆稳定上界**（`CaeAxioms.Core.approx_add_nonzero_gap_breaks_assoc`、`CaeAxioms.Core.approx_nonassoc_clamped_witness`、`CaeAxioms.Core.inexact_arithmetic_perturbed_error_bound`）：$\mathrm{assocGap}(a, b, c) \neq 0 \Longrightarrow (a \oplus b) \oplus c \neq a \oplus (b \oplus c)$（饱和截断加法给出非退化实证）；当非结合舍入扰动上界 $b_{\mathrm{round}}$ 与精确截断残差上界 $b_{\mathrm{exact}}$ 共同受控时，由 `InverseStability` 导出扰动误差界 $d(u, u_{\mathrm{ref}}) \le g(b_{\mathrm{exact}} + b_{\mathrm{round}})$，与指标化一致逆稳定族（`CaeAxioms.Core.uniform_inverse_family_error_bound`）一并归入正向案例 `CAE-AX-0044`。

### 3. 构造性反模型与佯谬坐标分解表

| 案例编号 | 类别 | 失效位置或消解坐标轴 | 核验见证与核心构造 |
| --- | --- | --- | --- |
| `CAE-AX-0041` | `paradox` | `carrier_exact_vs_float` | 精确算术与有限舍入截断载体消解：`CaeAxioms.Core.approx_add_nonzero_gap_breaks_assoc`、`CaeAxioms.Core.approx_nonassoc_clamped_witness` 与 `CaeAxioms.Witnesses.nonassoc_rounding_breaks_reflection_symmetry`——在 $[-4, 4]$ 饱和截断加法 $\oplus$ 上，精确整数 $((3 + 3) + (-3)) = (3 + (3 + (-3))) = 3$，而截断算术 $(3 \oplus 3) \oplus (-3) = 4 \oplus (-3) = 1 \neq 3 = 3 \oplus (3 \oplus (-3))$ |
| `CAE-AX-0044` | `positive` | `—` | 网格族一致逆稳定与非精确算术扰动误差上界：`CaeAxioms.Core.uniform_inverse_family_error_bound`、`CaeAxioms.Core.inexact_arithmetic_perturbed_error_bound`——由一致增益 `InverseStability` 族与精确残差加舍入误差上界导出统一解误差界 |

### 4. 核验判据

- 涉及并行归约重排、反射对称性保持或守恒残差数值零判据时，必须在载体层区分精确算术恒等式与有限精度舍入实现，不得将精确结合律无条件迁移至浮点累加。

## 五、多维耦合约化、隐式多支约束、分层投影与一致值逼近导数失控

### 1. 定理与跨结构边界

- **乘积域截面冻结次优上界与隐式多支约束**（`CaeAxioms.Core.product_slice_freeze_suboptimal_upper_bound`、`CaeAxioms.Core.implicit_multivalued_single_branch_suboptimal_bound`）：单坐标冻结或隐式多值关系的单支选择仅构成联合可行集的真子集，求得的候选目标值仅提供联合最优值的次优上界，不能反推达到联合全局最优。
- **串联分层投影与下游有损漂移裕度界**（`CaeAxioms.Core.sequential_projection_feasibility_and_lossy_margin_bound`）：脱离下层非空可行纤维投影贪心优化上层可直接落入空纤维；下游有损漂移上界不超过上游预留安全裕度时，可保持非负剩余安全裕度并与全局下界证书夹逼联合最优值；漂移超过裕度时存在击穿安全下界的构造反例。
- **一致有界值逼近两点差分余项界**（`CaeAxioms.Core.uniform_value_approx_two_point_diff_bound`）：值偏差受一致上界控制时，两点差分偏差仅受两倍值上界控制，无法自动推出导数或增量斜率同阶收敛。

### 2. 构造性反模型与佯谬坐标分解表

| 案例编号 | 类别 | 失效位置或消解坐标轴 | 核验见证与核心构造 |
| --- | --- | --- | --- |
| `CAE-AX-0100` | `counterexample` | `target_claim` | 乘积域双线性耦合二次型单坐标截面冻结寻优严格次优且斜率变号：`CaeAxioms.Core.product_slice_freeze_suboptimal_upper_bound`、`CaeAxioms.Witnesses.product_slice_freeze_bilinear_suboptimal_witness`、`CaeAxioms.Generated.thm_h_999f771b187f`——乘积域截面冻结次优上界定理与双线性二次型 (x-y)^2+(y-2)^2+1 构造反例 |
| `CAE-AX-0101` | `counterexample` | `target_claim` | 一致有界值逼近常值近似泛函对非零两点差分斜率完全失控：`CaeAxioms.Core.uniform_value_approx_two_point_diff_bound`、`CaeAxioms.Witnesses.uniform_value_approx_constant_slope_loss_witness`、`CaeAxioms.Generated.thm_h_f37b036e4ec5`——一致值逼近两点差分余项界定理与零斜率常值近似逼近线性函数构造反例 |
| `CAE-AX-0102` | `counterexample` | `target_claim` | 隐式双支代数约束下固定单支求解遗漏严格更优可行分支：`CaeAxioms.Core.implicit_multivalued_single_branch_suboptimal_bound`、`CaeAxioms.Witnesses.implicit_multivalued_two_branch_missed_optimum_witness`、`CaeAxioms.Generated.thm_h_a6f47ce67b1b`——隐式多值约束单支选择次优上界定理与双支方程 (y-x)(y+x-4)=0 反例 |
| `CAE-AX-0103` | `fallacy` | `inference_leap` | 将无约束一阶驻点收敛与步后简单坐标截断误判为非凸受限全局最优：`CaeAxioms.Core.local_stationarity_many_to_one_unmeasurable_global_opt`、`CaeAxioms.Witnesses.projected_stationary_truncation_suboptimal_witness`——非凸三次多项式局部驻点与截断点严格劣于边界可行极小元的构造性见证 |
| `CAE-AX-0104` | `counterexample` | `target_claim` | 对称采样邻域同时具严格负线性与负秩协方差但直取区间端点严格更劣：`CaeAxioms.Core.global_lower_bound_cert_bounds_optimality_gap`、`CaeAxioms.Witnesses.negative_covariance_nonmonotone_endpoint_worse_witness`——对称五点非单调响应 [10, 4, 1, 0, 3] 线性协方差 -18、秩协方差 -7 而端点值 3 劣于内点 0 与中心 1 的见证 |
| `CAE-AX-0105` | `counterexample` | `target_claim` | 串联分层规划脱离下层可行域投影贪心寻优上层选出空下游纤维点：`CaeAxioms.Core.sequential_projection_feasibility_and_lossy_margin_bound`、`CaeAxioms.Witnesses.sequential_greedy_empty_fiber_witness`、`CaeAxioms.Generated.thm_h_9ae2c993b92a`——串联分层冻结可行域投影定理与空下游纤维构造反例 |
| `CAE-AX-0106` | `counterexample` | `target_claim` | 下游松弛匹配目标漂移超过上层设计安全裕度直接击穿安全下界：`CaeAxioms.Core.sequential_projection_feasibility_and_lossy_margin_bound`、`CaeAxioms.Witnesses.lossy_downstream_drift_breaches_safety_margin_witness`——串联分层有损匹配裕度保持定理与漂移 4 击穿裕度 3 的反例见证 |
