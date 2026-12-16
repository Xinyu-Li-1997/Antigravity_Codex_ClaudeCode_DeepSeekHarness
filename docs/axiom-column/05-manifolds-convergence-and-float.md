---
article_id: "CAE-COL-05"
title: "专题五：量词次序与网格族一致稳定、弯曲流形曲率回缩及非结合舍入破缺"
mechanisms:
  - manifold_and_convergence
layers:
  - L0
  - L1
concept_cids:
  - h_ae16b9b4284e
  - h_c444c64c1291
  - h_ba5c98464329
  - h_73e37540cc04
  - h_2999452fc5a8
  - h_6f96bc4c9f03
  - h_6ff010e5419c
  - h_0f4549dcc1f2
  - h_bac493295ed3
  - h_d9851288f387
  - h_aa49ac657076
  - h_87e6701b807f
  - h_ad41d51bca74
  - h_aac439b2e87c
  - h_c1b6a50a71a3
  - h_5f6fc7e2512a
case_ids:
  - CAE-L1-0017
  - CAE-L1-0018
  - CAE-L1-0019
  - CAE-L1-0020
  - CAE-L1-0021
  - CAE-L1-0022
  - CAE-L1-0023
  - CAE-L1-0024
  - CAE-L1-0025
  - CAE-L1-0026
  - CAE-L1-0027
lean_theorems:
  - CaeAxioms.Core.exists_forall_implies_forall_exists
  - CaeAxioms.Core.sublevel_step_intro
  - CaeAxioms.Core.coercive_sublevel_to_error_bound
  - CaeAxioms.Core.unbridged_decrease_not_error_bound
  - CaeAxioms.Core.discrete_error_upper_bound
  - CaeAxioms.Core.zero_residual_nonunique_counterexample
  - CaeAxioms.Core.pointwise_not_uniform_quantifier_order
  - CaeAxioms.Core.uniform_mesh_family_error_bound
  - CaeAxioms.Core.uniform_inverse_family_error_bound
  - CaeAxioms.Core.per_mesh_bound_not_uniform_mesh_convergence
  - CaeAxioms.Core.orthog_decomp_induces_approx_lower_bound
  - CaeAxioms.Core.subspace_approx_not_below_best_bound
  - CaeAxioms.Core.tangent_step_drifts_off_curved_manifold
  - CaeAxioms.Core.manifold_retraction_stays_on_manifold
  - CaeAxioms.Core.manifold_retraction_multistep_invariance
  - CaeAxioms.Core.curved_parabola_chord_off_manifold_counterexample
  - CaeAxioms.Core.approx_add_nonzero_gap_breaks_assoc
  - CaeAxioms.Core.inexact_arithmetic_perturbed_error_bound
  - CaeAxioms.Witnesses.span_sampling_trapped_in_subspace_orthogonal_complement
  - CaeAxioms.Witnesses.nonsmooth_limiter_newton_two_cycle_witness
  - CaeAxioms.Witnesses.nonassoc_rounding_breaks_reflection_symmetry
verification_status: "KERNEL_VERIFIED"
---

# 专题五：量词次序与网格族一致稳定、弯曲流形曲率回缩及非结合舍入破缺

本专题汇编 `L0` 母线 A 向 `L1` 逼近与稳定理论的纵向投射，以及有限维逼近子空间下界、弯曲约束流形回缩、非光滑牛顿迭代与非结合近似算术载体四组机制。上位多态载体定义见 `template/skills/cae-axioms/references/layer1-math-and-computation.md`。

## 一、子水平集桥接、固定网格逆稳定与网格族一致收敛（母线 A `L1` 投射）

### 1. 形式签名与前提域

- `SublevelStep`：$\phi(u_1) \le \phi(u_0)$；`CoerciveBridge`：存在单调转换函数 $g$ 使 $\forall u,\ e(u) \le g(\phi(u))$。
- `InverseStability`：在满足多态度量公理 `IsMetric` 的空间上，$d(u, u_{\mathrm{ref}}) \le g(\|r(u)\|)$（$g$ 单调保零），叠加局部截断残差界 $\|r(u)\| \le b$。
- `UniformMeshConvergenceSpec`：存在独立于网格指标 $k \in \mathbb{N}$ 的单一单调保零增益函数 $g_{\mathrm{unif}}$，满足 $\forall k,\ e_k \le g_{\mathrm{unif}}(r_k)$ 与 $r_k \le b_k$。

### 2. 定理与纵向推导关系

- **子水平集与强制桥接分离**（`CaeAxioms.Core.sublevel_step_intro`，`CAE-L1-0017`；`CaeAxioms.Core.coercive_sublevel_to_error_bound`，`CAE-L1-0018`）：仅由 $\phi(u_1) \le \phi(u_0)$ 只得子水平集驻留；补齐 `CoerciveBridge` 后推出 $e(u_1) \le g(\phi(u_0))$。
- **固定尺度离散误差上界**（`CaeAxioms.Core.discrete_error_upper_bound`，`CAE-L1-0020`）：由 `InverseStability` 与 $\|r(u)\| \le b$ 导出 $d(u, u_{\mathrm{ref}}) \le g(b)$。
- **母线 A 量词次序投射与指标化逆稳定族桥接**（`CaeAxioms.Core.exists_forall_implies_forall_exists` $\to$ `CaeAxioms.Core.uniform_mesh_family_error_bound`、`CaeAxioms.Core.uniform_inverse_family_error_bound`）：网格族一致收敛要求 $\exists g_{\mathrm{unif}}\,\forall k$，严格强于逐网格逆有界 $\forall k\,\exists C_k$；当逐网格 `InverseStability` 族共享同一与指标无关的增益函数时，直接导出一致网格族误差上界。

### 3. 构造性反模型与佯谬坐标分解表

| 案例编号 | 类别 | 失效位置或消解坐标轴 | 核验见证与核心构造 |
| --- | --- | --- | --- |
| `CAE-L1-0017` | `positive` | 泛函单步不增锁定子水平集 | `CaeAxioms.Core.sublevel_step_intro` |
| `CAE-L1-0018` | `positive` | 补齐强制桥接导出误差上界 | `CaeAxioms.Core.coercive_sublevel_to_error_bound` |
| `CAE-L1-0019` | `counterexample` | `target_claim`（无强制桥接下降不控误差） | `CaeAxioms.Core.unbridged_decrease_not_error_bound`：$\phi(x) = x^2$、$e(x) = (x - 2)^2$、步进 $2 \to 0$、容差 $\varepsilon = 1$；泛函由 $4$ 降至 $0$，误差升至 $4 > 1$ |
| `CAE-L1-0020` | `positive` | 固定尺度逆稳定与残差界闭合 | `CaeAxioms.Core.discrete_error_upper_bound` |
| `CAE-L1-0021` | `counterexample` | `target_claim`（零残差不蕴涵解唯一） | `CaeAxioms.Core.zero_residual_nonunique_counterexample`：$R(x) = x(x - 1)$ 在 $x = 0$ 与 $x = 1$ 两处均为零 |
| `CAE-L1-0022` | `counterexample` | `target_claim`（逐点逼近不蕴涵一致收敛） | `CaeAxioms.Core.pointwise_not_uniform_quantifier_order`：关系 $\mathrm{Close}(x, n) \equiv (x \le n)$ 在 $\mathbb{N}$ 上满足 $\forall x\,\exists N\,\forall n \ge N,\ x \le n$，但对任意固定 $N$ 在 $x = N + 1$ 处失败 |
| `CAE-L1-0023` | `counterexample` | `target_claim`（逐网逆有界增益发散不收敛） | `CaeAxioms.Core.per_mesh_bound_not_uniform_mesh_convergence`：逐网残差 $r_k = \frac{1}{k+1} \to 0$，增益因子 $C_k = k + 1$ 随 $k$ 发散，误差恒为 $e_k = 1$ 不趋零 |

### 4. 核验判据

- 仅证得目标函数下降或训练损失下降时，缺少 `CoerciveBridge` 不得宣称解误差满足容差。
- 网格加密收敛证明必须给出与网格指标 $k$ 无关的一致稳定增益 $g_{\mathrm{unif}}$；逐网格逆有界不得替代一致稳定性。

## 二、有限维逼近子空间正交补误差下界

### 1. 形式签名与前提域

- 有限维线性逼近子空间 $V_h \subseteq V$，候选解 $u_h \in V_h$，目标状态 $u \in V$ 及其相对 $V_h$ 的固有最佳逼近下界 $d_{\min}(u, V_h)$。

### 2. 定理与纵向推导关系

- **正交能量分解诱导子空间逼近下界**（`CaeAxioms.Core.orthog_decomp_induces_approx_lower_bound`、`CaeAxioms.Core.subspace_approx_not_below_best_bound`，`CAE-L1-0024`）：由 `L1.1` 非负求和支配律与正交能量分解 $E(u - u_h) = E(u_{\parallel} - u_h) + E(u_{\perp})$ 直接构造子空间逼近下界，确立任意 $u_h \in V_h$ 满足 $d(u, u_h) \ge d_{\min}(u, V_h)$。本下界在 `L2E` 中支撑代理方法比较参照基线消解（专题七）。

### 3. 构造性反模型与佯谬坐标分解表

| 案例编号 | 类别 | 失效位置或消解坐标轴 | 核验见证与核心构造 |
| --- | --- | --- | --- |
| `CAE-L1-0024` | `positive` | 有限维子空间正交补误差下界 | `CaeAxioms.Core.subspace_approx_not_below_best_bound` 与 `CaeAxioms.Witnesses.span_sampling_trapped_in_subspace_orthogonal_complement`：快照张成 $xy$ 平面 $\{(c_1, c_2, 0)\}$，目标 $(0, 0, 3)$，对任意 $(c_1, c_2) \in \mathbb{Z}^2$ 满足 $c_1^2 + c_2^2 + (0 - 3)^2 \ge 9$ |

### 4. 核验判据

- 降阶模型或离散空间系数优化的误差下界评估须先核定目标在逼近子空间正交补上的固有投影残余；优化器改进仅作用于子空间内部。

## 三、弯曲约束流形二阶曲率偏离、法向回缩与非光滑牛顿极限环

### 1. 形式签名与前提域

- `ManifoldRetractionSpec X G`：流形 $\mathcal{M} = \{u \in X \mid C(u) = 0\}$，可消去交换加法群 $(G, +, 0, -)$，配备两条底层生成公理（不将回缩保流形预设为输入字段）：

$$C\bigl(\mathrm{tangentStep}(u, d)\bigr) = C(u) + DC(u)[d] + \kappa(u, d)$$

$$C\bigl(\mathrm{retract}(u, d)\bigr) = C\bigl(\mathrm{tangentStep}(u, d)\bigr) - \kappa(u, d)$$

### 2. 定理与纵向推导关系

- **切向步偏离弯曲流形**（`CaeAxioms.Core.tangent_step_drifts_off_curved_manifold`）：当 $C(u) = 0$、$DC(u)[d] = 0$ 且 $\kappa(u, d) \neq 0$ 时，导出 $C(\mathrm{tangentStep}(u, d)) = \kappa(u, d) \neq 0$。
- **法向补偿回缩单步与多步轨迹保持**（`CaeAxioms.Core.manifold_retraction_stays_on_manifold`、`CaeAxioms.Core.manifold_retraction_multistep_invariance`，`CAE-L1-0027`）：在相同前提下，由群逆元律消去 $\kappa(u, d) - \kappa(u, d) = 0$，导出单步 $C(\mathrm{retract}(u, d)) = 0$；对任意有限切向步序列 `dirs` 执行递归回缩轨迹 `runRetractedSteps`，列表归纳严格导出终态仍精确驻留流形 $C(u_n) = 0$。

### 3. 构造性反模型与佯谬坐标分解表

| 案例编号 | 类别 | 失效位置或消解坐标轴 | 核验见证与核心构造 |
| --- | --- | --- | --- |
| `CAE-L1-0025` | `counterexample` | `target_claim`（弯曲流形弦中点与切向偏离、非光滑牛顿二周期） | `CaeAxioms.Core.curved_parabola_chord_off_manifold_counterexample`：抛物线 $C(x, y) = y - x^2 = 0$ 上两点 $(-1, 1)$、$(1, 1)$ 的弦中点 $(0, 1)$ 满足 $1 \neq 0^2$；切向步 $(x + \delta, y + 2x\delta)$ 遗留曲率余项 $-\delta^2$，精确回缩 $(x + \delta, y + 2x\delta + \delta^2)$ 抵消该项；另由 `CaeAxioms.Witnesses.nonsmooth_limiter_newton_two_cycle_witness` 构造分段映射 $N(x) = -1\ (x \ge 0)$、$1\ (x < 0)$ 产生 $1 \mapsto -1 \mapsto 1$ 二周期极限环 |
| `CAE-L1-0027` | `positive` | 约束子流形多步回缩轨迹保持 | `CaeAxioms.Core.manifold_retraction_multistep_invariance`：从 $C(u_0) = 0$ 出发沿满足切空间条件的步列 `dirs` 递归执行 `runRetractedSteps`，任意步数后保持 $C(u_n) = 0$（词条 `h_5f6fc7e2512a`） |

### 4. 核验判据

- 在非零曲率约束流形上沿切空间零核更新时，必须显式提供曲率补偿回缩映射 `retract` 并验证 $C(\mathrm{retract}(u, d)) = 0$。
- 含非光滑斜率限制器的无阻尼牛顿迭代须核验雅可比光滑性或全局化阻尼条件，不得假定局部二次收敛自动成立。

## 四、非结合有限精度算术载体破缺

### 1. 形式签名与前提域

- `ApproxArithmeticCarrier A`：配备近似加法 $\oplus : A \times A \to A$ 与三元结合间隙 $\mathrm{assocGap}(a, b, c) := \mathrm{diff}((a \oplus b) \oplus c,\, a \oplus (b \oplus c))$，独立于精确数学加法群。

### 2. 定理与纵向推导关系

- **非零结合间隙破缺与舍入扰动逆稳定上界**（`CaeAxioms.Core.approx_add_nonzero_gap_breaks_assoc`、`CaeAxioms.Core.inexact_arithmetic_perturbed_error_bound`）：$\mathrm{assocGap}(a, b, c) \neq 0 \Longrightarrow (a \oplus b) \oplus c \neq a \oplus (b \oplus c)$；当非结合舍入扰动上界 $b_{\mathrm{round}}$ 与精确截断残差上界 $b_{\mathrm{exact}}$ 共同受控时，由 `InverseStability` 导出扰动误差界 $d(u, u_{\mathrm{ref}}) \le g(b_{\mathrm{exact}} + b_{\mathrm{round}})$。

### 3. 构造性反模型与佯谬坐标分解表

| 案例编号 | 类别 | 失效位置或消解坐标轴 | 核验见证与核心构造 |
| --- | --- | --- | --- |
| `CAE-L1-0026` | `paradox` | `carrier_exact_vs_float`（精确算术与有限舍入截断载体） | `CaeAxioms.Witnesses.nonassoc_rounding_breaks_reflection_symmetry`：在 $[-4, 4]$ 饱和截断加法 $\oplus$ 上，精确整数 $((3 + 3) + (-3)) = (3 + (3 + (-3))) = 3$，而截断算术 $(3 \oplus 3) \oplus (-3) = 4 \oplus (-3) = 1 \neq 3 = 3 \oplus (3 \oplus (-3))$ |

### 4. 核验判据

- 涉及并行归约重排、反射对称性保持或守恒残差数值零判据时，必须在载体层区分精确算术恒等式与有限精度舍入实现，不得将精确结合律无条件迁移至浮点累加。
