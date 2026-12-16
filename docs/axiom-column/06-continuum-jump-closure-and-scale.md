---
article_id: "CAE-COL-06"
title: "专题六：无伽利略依赖控制体平衡、运动奇异面跳跃与多相三类声速极限"
mechanisms:
  - balance_and_jump
  - closure_and_scale
layers:
  - L0
  - L1
  - L2H
concept_cids:
  - h_ca81afc2b2a4
  - h_07980f436d3d
  - h_d69de56b2f30
  - h_96009a1d9ecf
  - h_2bbee9200a75
  - h_0dee03c145ea
  - h_2e387e4fe5ca
  - h_4eea26b1f7d4
  - h_db522ce4d434
  - h_0164f547b236
  - h_6253787d63eb
  - h_54e3924d2129
  - h_cf39d4e6c415
case_ids:
  - CAE-L2H-0001
  - CAE-L2H-0002
  - CAE-L2H-0003
  - CAE-L2H-0004
  - CAE-L2H-0005
  - CAE-L2H-0006
  - CAE-L2H-0007
  - CAE-L2H-0008
  - CAE-L2H-0009
  - CAE-L2H-0010
  - CAE-L2H-0011
  - CAE-L2H-0012
  - CAE-L2H-0013
lean_theorems:
  - CaeAxioms.Core.positiveVolumeRegion_vol_ne_zero
  - CaeAxioms.Core.adjacent_control_volume_flux_cancels
  - CaeAxioms.Core.partitioned_jump_flux_defect_identity
  - CaeAxioms.Core.open_port_flux_insertion_conserves
  - CaeAxioms.Core.galilean_scaled_internal_energy_invariant
  - CaeAxioms.Core.movingSurfaceJumpHyp_nonempty
  - CaeAxioms.Core.sourceless_nonzero_flux_pressure_jump
  - CaeAxioms.Core.measurable_eos_factors_through_obs_state
  - CaeAxioms.Core.measurable_eos_induces_factors_through
  - CaeAxioms.Core.semidefinite_transport_integrated_nonneg
  - CaeAxioms.Core.reversible_transport_zero_integrated_dissipation
  - CaeAxioms.Core.convex_entropy_step_dissipates
  - CaeAxioms.Core.coupled_balance_transport_entropy_error_bound
  - CaeAxioms.Core.positive_rev_excludes_subscale_volume
  - CaeAxioms.Core.guarded_regime_reduction_forward
  - CaeAxioms.Core.reduced_equation_not_proves_regime_guard_witness
  - CaeAxioms.Core.antisymmetric_pair_sum_cancels
  - CaeAxioms.Core.open_variable_undetermined_witness
  - CaeAxioms.Core.subordinate_conjunction_refutation_scope
  - CaeAxioms.Core.subordinate_consequence_not_establishes_hypothesis_witness
  - CaeAxioms.Witnesses.saddle_pressure_residual_zero_not_divergence_free
  - CaeAxioms.Witnesses.relaxation_limit_order_sound_speed_inequality
  - CaeAxioms.Witnesses.rev_positive_measure_blocks_pointwise_zero_volume_limit
verification_status: "KERNEL_VERIFIED"
---

# 专题六：无伽利略依赖控制体平衡、运动奇异面跳跃与多相三类声速极限

本专题汇编第 2H 层（`L2H`）连续介质与多物理场可选建模假设（`H` 类）的形式签名、纵向推导与构造性反模型。全部 `H` 类结构均保留显式待定项，且与 `L2E` 严格正交隔离。上位 `L2H` 假设分层与禁入规则见 `template/skills/cae-axioms/references/layer2h-optional-hypotheses.md`。

## 一、控制体广延量平衡与伽利略不变性解耦

### 1. 形式签名与前提域

- `PositiveVolumeRegion`：有限控制体体积满足正下界 $0 < v_{\min} \le V(K)$，剥离自允许空集与零测度域的 `L1` `AbstractRegion Pt`。
- `PartitionedAdditiveBalanceHyp`：不交剖分控制体上的广延量可加平衡与单值反对称内界面通量假设，**零依赖**伽利略平移假设。
- `GalileanParallelAxisHyp`：独立登记于 `L1` 交换整环之上，正质量 $M > 0$，平移变换 $Q' = Q + Mv$、$2E' = 2E + 2Qv + Mv^2$。

### 2. 定理与纵向推导关系

- **控制体正体积非零**（`CaeAxioms.Core.positiveVolumeRegion_vol_ne_zero`，`CAE-L2H-0001`）：由 $0 < v_{\min} \le V(K)$ 推出 $V(K) \neq 0$。
- **无伽利略依赖的相邻控制体通量抵消、开放端口插入与非零界面缺陷分解**（`CaeAxioms.Core.adjacent_control_volume_flux_cancels`、`CaeAxioms.Core.open_port_flux_insertion_conserves`、`CaeAxioms.Core.partitioned_jump_flux_defect_identity`，`CAE-L2H-0002`）：由 `PartitionedAdditiveBalanceHyp` 与 `L1` `CaeAxioms.Core.antisymmetric_pair_sum_cancels` 直接导出，适用于热传导、电磁场、辐射输运与非惯性系平衡；下游任意本构通量算子经 `plugOpenFluxPort` 插入开放通量端口后自动继承并域广延量守恒；存在非零界面通量偏差时，`partitioned_jump_flux_defect_identity` 将总体余额显式分解为外边界净平衡与内界面缺陷之和。
- **无分母伽利略缩放内能不变量**（`CaeAxioms.Core.galilean_scaled_internal_energy_invariant`，`CAE-L2H-0004`）：由 `GalileanParallelAxisHyp` 经整环无分母展开推出 $M \neq 0$ 且缩放内能 $I = M(2E) - Q^2$ 在任意常速平移 $v$ 下精确不变。

### 3. 构造性反模型与佯谬坐标分解表

| 案例编号 | 类别 | 失效位置或消解坐标轴 | 核验见证与核心构造 |
| --- | --- | --- | --- |
| `CAE-L2H-0001` | `positive` | 有限控制体体积正下界 | `CaeAxioms.Core.positiveVolumeRegion_vol_ne_zero` |
| `CAE-L2H-0002` | `positive` | 零伽利略依赖控制体通量抵消 | `CaeAxioms.Core.adjacent_control_volume_flux_cancels`、`CaeAxioms.Core.antisymmetric_pair_sum_cancels` |
| `CAE-L2H-0003` | `fallacy` | 前提污染与隐式未定项 | 将控制体通量抵消表述为无假设纯数学定理，或向非力学广延量方程强行绑定伽利略假设；由 `CaeAxioms.Core.open_variable_undetermined_witness` 标记未定通量待定态 |
| `CAE-L2H-0004` | `positive` | 整环无分母缩放内能不变量 | `CaeAxioms.Core.galilean_scaled_internal_energy_invariant`（$I = M(2E) - Q^2$） |

### 4. 核验判据

- 凡推导控制体内部通量抵消的相继式，必须在 `H` 假设中登记 `PartitionedAdditiveBalanceHyp`，且禁止要求 `GalileanParallelAxisHyp`。

## 二、运动奇异面法向动量跳跃

### 1. 形式签名与前提域

- `MovingSurfaceJumpHyp`：建立在 `L1` 交换整环上，显式保留界面毛细与黏性法向应力源项端口 `surfaceSource`（$s_\sigma$），不将 $j \neq 0$ 硬编码进结构体：

$$(\Delta p + s_\sigma)\,\rho_1\,\rho_2 = j^2(\rho_1 - \rho_2)$$

### 2. 定理与纵向推导关系

- **零迁移相变极限兼容非空性**（`CaeAxioms.Core.movingSurfaceJumpHyp_nonempty`，`CAE-L2H-0005`）：$j = 0,\ \Delta p = 0,\ s_\sigma = 0$ 为合法见证，无相变接触界面与该母假设完全兼容。
- **无源非零通量异密度压力跳跃**（`CaeAxioms.Core.sourceless_nonzero_flux_pressure_jump`，`CAE-L2H-0006`）：当且仅当显式附加 $s_\sigma = 0$、$j \neq 0$、$\rho_1 \neq \rho_2$（且 $\rho_1, \rho_2$ 均为正密度）时，由整环无零因子律导出 $\rho_1 \neq 0,\ \rho_2 \neq 0$ 且 $\Delta p \neq 0$。

### 3. 构造性反模型与佯谬坐标分解表

| 案例编号 | 类别 | 失效位置或消解坐标轴 | 核验见证与核心构造 |
| --- | --- | --- | --- |
| `CAE-L2H-0005` | `positive` | 兼容 $j = 0$ 接触间断的母假设非空见证 | `CaeAxioms.Core.movingSurfaceJumpHyp_nonempty` |
| `CAE-L2H-0006` | `positive` | 无源非零通量导出非零法向压跳 | `CaeAxioms.Core.sourceless_nonzero_flux_pressure_jump` |

### 4. 核验判据

- 推出 $\Delta p \neq 0$ 必须逐项核对 $s_\sigma = 0$、$j \neq 0$ 与 $\rho_1 \neq \rho_2$ 三条显式条件；存在毛细张力或界面黏性源项时禁止省略 $s_\sigma$。

## 三、单场本构端口闭合、可逆零耗散分支与凸数学熵开放端口插入（`L2H.2`）

### 1. 形式签名与前提域

- `MeasurableEosClosureHyp`：可测状态映射 `obs` 下的单值本构闭合（同时覆盖固体应力—应变本构、流体物态方程与电磁介电本构），与输运黏性完全解耦。
- `SemidefiniteTransportHyp`：逐点耗散率非负，独立于状态本构，同时覆盖可逆零耗散分支与不可逆耗散分支。
- `ConvexEntropyDissipationHyp`：基于 `L1` `ConnectedConvexSpec` 的凸数学熵对单步耗散假设，正面替代隔离层 `X` 中禁用的含混“热力学熵”。

### 2. 定理与纵向推导关系

- **本构响应经可测态单值分解与商拉回桥接**（`CaeAxioms.Core.measurable_eos_factors_through_obs_state`、`CaeAxioms.Core.measurable_eos_induces_factors_through`）：若 $\mathrm{obs}(s(p_1)) = \mathrm{obs}(s(p_2))$，则闭合输出存在且两点输出严格相等，且闭合像谓词满足 `L0` `FactorsThrough` 因式分解性质，排除同可测态隐蔽多值滞回。
- **有限节点总耗散非负支配与可逆零耗散分支**（`CaeAxioms.Core.semidefinite_transport_integrated_nonneg`，`CAE-L2H-0008`；`CaeAxioms.Core.reversible_transport_zero_integrated_dissipation`）：不可逆分支联合 `L1` 有限非负求和支配律证得总耗散非负且支配每点局部耗散（总耗散归零蕴涵每点局部耗散归零）；可逆零耗散分支在局部耗散率恒为零元时经 `L1.3` `zero_on_region_list_sum_zero` 直接推出积分耗散恒为零元（覆盖无黏可逆流动与超弹性可逆固体）。
- **凸数学熵对单步耗散与开放端口本构插入误差界**（`CaeAxioms.Core.convex_entropy_step_dissipates`，`CAE-L2H-0009`；`CaeAxioms.Core.coupled_balance_transport_entropy_error_bound`，`CAE-L2H-0013`）：新状态停留在初值熵子水平集内且两点凸组合受加权均值控制；将演化末态本构通量 `fluxLaw u1` 插入 `L2H.1` `plugOpenFluxPort` 开放通量端口并联合 `L1` `CoerciveBridge` 强制转换后，由同一演化态同步导出并域广延量守恒、总耗散非负支配、熵子水平集保持与末态状态误差上界 $e(u_1) \le g(\phi(u_0))$。

### 3. 构造性反模型与佯谬坐标分解表

| 案例编号 | 类别 | 失效位置或消解坐标轴 | 核验见证与核心构造 |
| --- | --- | --- | --- |
| `CAE-L2H-0008` | `positive` | 状态本构与耗散输运正交解耦 | `CaeAxioms.Core.measurable_eos_factors_through_obs_state`、`CaeAxioms.Core.semidefinite_transport_integrated_nonneg` |
| `CAE-L2H-0009` | `positive` | 凸数学熵对替代含混热力学熵 | `CaeAxioms.Core.convex_entropy_step_dissipates`（可逆与不可逆分支由 `CaeAxioms.Core.reversible_transport_zero_integrated_dissipation` 显式区分） |
| `CAE-L2H-0013` | `positive` | 开放端口本构插入与强制桥接误差界 | `CaeAxioms.Core.coupled_balance_transport_entropy_error_bound`：将演化态本构通量插入 `plugOpenFluxPort` 开放端口并联立非负输运耗散、凸数学熵与 `CoerciveBridge` 导出耦合误差上界（词条 `h_6253787d63eb`） |

### 4. 核验判据

- 禁止将 `MeasurableEosClosureHyp` 与 `SemidefiniteTransportHyp` 捆绑为单一前提，且不得以熵单步不增直接推出解误差界（需另附 `L1` `CoerciveBridge`）。

## 四、末端多尺度代表体元、受限定工况约化与多相三类声速极限（`L2H.3` 叶节点）

### 1. 形式签名与前提域

- `PositiveMeasureRevHyp`：显式声明三尺度严格偏序 $0 < v_{\mathrm{micro}} < v_{\mathrm{REV}} \le V(K) \le v_{\mathrm{macro}}$。
- `GuardedRegimeReductionHyp`（词条 `h_cf39d4e6c415`）：末端受限定工况约化叶节点假设（母平衡系统在显式区域约束零核限定条件 `regimeGuard` 下单向导出约化控制方程 `reducedEq`，统一覆盖等容无散、平面应变与准静态简化，严禁倒灌至 `L2H.1` 或 `L2H.2`）。
- 两相可压缩混合物双弛豫通道参数：力学压力弛豫速率 $r_p$、相间热质迁移弛豫速率 $r_T$ 与波动频率 $\omega$。三类特征波速按极限次序严格分立：
  1. **全平衡声速 $c_e$**：$r_p \to \infty,\ r_T \to \infty$（相平衡曲面传播）；
  2. **Wood 声速 $c_W$**：$r_p \to \infty,\ r_T = 0$（力平衡且相间热质迁移冻结，满足 $c_e \le c_W$）；
  3. **纯相冻结声速 $c_f$**：$r_p = 0,\ r_T = 0$（压力与热质迁移一并冻结）。

### 2. 定理与纵向推导关系

- **代表体元正测度排除次尺度零体积极限**（`CaeAxioms.Core.positive_rev_excludes_subscale_volume`，`CAE-L2H-0010`）：对满足 $V(K) < v_{\mathrm{REV}}$ 的任意次尺度体积，与 `PositiveMeasureRevHyp` 不可同时满足。
- **受限定工况约化单向导出与反循环论证阻断**（`CaeAxioms.Core.guarded_regime_reduction_forward`、`CaeAxioms.Core.reduced_equation_not_proves_regime_guard_witness`、`CaeAxioms.Core.subordinate_consequence_not_establishes_hypothesis_witness`，`CAE-L2H-0007`）：当母平衡与约化限定条件同时成立时，单向推出约化方程成立、体积非零且区域有限点列约化残差累加和为零元；但仅凭约化派生方程残差归零绝不反推真实母系统满足约化限定条件。
- **母线 A 双参极限换序不等**（`CAE-L2H-0012`）：$\lim_{n \to \infty}\lim_{m \to \infty} K(m, n) \neq \lim_{m \to \infty}\lim_{n \to \infty} K(m, n)$，源自 `L0` 异类量词不可逆律在双弛豫通道中的投射。

### 3. 构造性反模型与佯谬坐标分解表

| 案例编号 | 类别 | 失效位置或消解坐标轴 | 核验见证与核心构造 |
| --- | --- | --- | --- |
| `CAE-L2H-0007` | `fallacy` | `inference_leap`（约化派生方程循环论证） | 由受限定约化子模型派生方程（如等容无散假设派生的压力泊松方程）残差收敛反向循环论证母系统满足约化前提；由 `CaeAxioms.Core.subordinate_consequence_not_establishes_hypothesis_witness`、`CaeAxioms.Core.guarded_regime_reduction_forward`、`CaeAxioms.Core.reduced_equation_not_proves_regime_guard_witness` 与 `CaeAxioms.Witnesses.saddle_pressure_residual_zero_not_divergence_free` 联合阻断 |
| `CAE-L2H-0010` | `counterexample` | `target_claim`（体平均控制体取零体积极限） | `CaeAxioms.Core.positive_rev_excludes_subscale_volume`、`CaeAxioms.Witnesses.rev_positive_measure_blocks_pointwise_zero_volume_limit`：正下界 $v_{\mathrm{REV}} > 0$ 严格阻断 $V(K) \to 0$ 点态极限 |
| `CAE-L2H-0011` | `fallacy` | `misattributed_target`（靶标错归） | 忽略多流体模型显式声明的 `PositiveMeasureRevHyp` 体平均前提，按逐点纯相前提反驳其本体资格；由 `CaeAxioms.Core.subordinate_conjunction_refutation_scope` 界定反驳范围 |
| `CAE-L2H-0012` | `paradox` | `limit_exchange`（双参极限换序） | `CaeAxioms.Witnesses.relaxation_limit_order_sound_speed_inequality`：定义 $K(m, n) = 9$（$m \le n$）或 $4$（$m > n$）；固定 $m$ 令 $n \to \infty$ 恒稳于 $9$，固定 $n$ 令 $m \to \infty$ 恒稳于 $4$，且 $4 < 9$，严格区分 $c_e$、$c_W$ 与 $c_f$ |

### 4. 核验判据

- 任何引用多相混合声速的推导必须显式注明 $(r_p, r_T, \omega)$ 极限次序，严禁将 Wood 声速 $c_W$ 混写为一般零弛豫或全平衡极限。
- 涉及体平均多相方程的误差与收敛评判须核对 $V(K) \ge v_{\mathrm{REV}}$ 作用域边界。
