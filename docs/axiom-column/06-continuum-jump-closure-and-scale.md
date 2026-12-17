---
article_id: "CAE-COL-06"
title: "专题六　控制体平衡、界面跳跃与模型约化"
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
  - h_6e58268fd26b
  - h_d3779f803a7a
  - h_cf39d4e6c415
  - h_0e69bde901c4
  - h_5c2c486ea9aa
  - h_66058673bdb4
  - h_6ff010e5419c
  - h_80d45b438607
  - h_967d2a73c18e
  - h_ba02082f3044
  - h_c444c64c1291
  - h_d190b0c914d0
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

# 专题六　控制体平衡、界面跳跃与模型约化

本专题讨论已选定模型的条件推论。控制区域、守恒量、界面条件和本构关系需要由课题给出。形式证明可以检查这些条件之间的逻辑关系，模型是否适合具体介质还要结合物理依据和观测。

## 两个控制体合并时的通量

令 $K_1,K_2$ 为不交的正体积区域，$Q$ 是对该剖分可加的广延量。若两侧平衡量分别为 $Q(K_1)+f_1$ 和 $Q(K_2)+f_2$，则它们的和为

$$
Q(K_1\cup K_2)+(f_1+f_2).
$$

采用同一个界面通量 $f$ 并分别取 $f_1=f$、$f_2=-f$，公共界面项消去。以末态 $u_1$ 计算 $f=F(u_1)$ 也不改变该代数关系。若两侧独立求值，须检查 $f_1+f_2$。能否用这个等式表示实际控制体收支，取决于离散量的定义和可加性假设。

平行轴变换是另一项独立假设。指定正质量 $M$、标量动量 $Q$ 和能量 $E$ 的变换律后，`CaeAxioms.Core.galilean_scaled_internal_energy_invariant` 给出 $M(2E)-Q^2$ 不变。界面通量相消无需使用该变换。

## 运动界面的法向动量

沿用 `MovingSurfaceJumpHyp` 的符号约定，两相密度均为正，法向质量通量为 $j$，界面应力源项为 $s_\sigma$。所采用的跳跃平衡为

$$
(\Delta p+s_\sigma)\rho_1\rho_2 = j^2(\rho_1-\rho_2).
$$

在该平衡和整环假设下，若 $s_\sigma=0$、$j\ne0$ 且 $\rho_1-\rho_2\ne0$，右端非零，因而 $\Delta p\ne0$。上述假设构成 `CaeAxioms.Core.sourceless_nonzero_flux_pressure_jump` 的充分条件。若允许非零界面源项，取 $\rho_1=2,\rho_2=1,j=0,s_\sigma=-1,\Delta p=1$，等式仍成立。由非零压差不能反推出前述无源工况。此处数值只用于核对代数关系。

## 本构关系、耗散与误差

对区域内可达的观测状态，若本构关系给出存在且唯一的响应，则两个观测状态相同的点具有相同响应。该假设没有给出具体本构系数，也没有规定耗散符号。

若指定点列上的耗散率逐点非负，其有限和非负，且不小于任一分项。若耗散率逐点为零，和也为零。将有限和解释为积分时，须另给权重、求积规则和对应误差。零耗散满足非负条件，两者可以同时成立。

`CaeAxioms.Core.coupled_balance_transport_entropy_error_bound` 同时使用分区可加性、输运条件、凸数学熵的单步不增条件及误差估计。后两者必须共享定义域和泛函，方可得到 $e(u_1)\le g(\eta(u_0))$。实际程序还须验证耗散数据与演化状态的对应关系。

## 尺度、约化与弛豫极限

对采用代表体元假设的模型，给定 $0<v_{\rm micro}<v_{\rm REV}<v_{\rm macro}$，控制体体积还须满足 $v_{\rm REV}\le V(K)\le v_{\rm macro}$。固定正下界时，体积趋于零会离开这个适用范围。对平均量的判断须保留平均区域和尺度。

约化推理的方向是原平衡与约化条件共同推出约化方程。`CaeAxioms.Core.reduced_equation_not_proves_regime_guard_witness` 表明即使已满足约化方程，也可能不满足约化所依据的条件。

比较全平衡声速、Wood 声速或冻结声速时，应先写出模型保留的相间弛豫过程及其与扰动时间尺度的关系。`CaeAxioms.Witnesses.relaxation_limit_order_sound_speed_inequality` 实际核验的是双参数函数 $K(m,n)$，当 $m\le n$ 时取 $9$，其余情形取 $4$。固定 $m$ 增大 $n$ 与固定 $n$ 增大 $m$ 的最终取值不同。这个见证说明极限次序可能影响结果，三种物理声速的排序须由具体模型另证。

## 案例核对表

| 案例编号 | 类别 | 判别依据 | 核对要点 |
| --- | --- | --- | --- |
| `CAE-L2H-0001` | `positive` | — | 先确认区域体积为正。 |
| `CAE-L2H-0002` | `positive` | — | 单值通量配合相反取向消去内界面贡献。 |
| `CAE-L2H-0003` | `fallacy` | `premise_gap` | 分开核查代数抵消与控制区域的可加性。 |
| `CAE-L2H-0004` | `positive` | — | 用给定的质量、动量和能量变换律检验不变量。 |
| `CAE-L2H-0005` | `positive` | — | 零质量迁移与所给运动界面平衡相容。 |
| `CAE-L2H-0006` | `counterexample` | `target_claim` | 无源、非零质量通量和密度差排除零压差。 |
| `CAE-L2H-0007` | `fallacy` | `inference_leap` | 约化方程成立不能确证约化条件。 |
| `CAE-L2H-0008` | `positive` | — | 本构响应唯一性与输运符号分别声明。 |
| `CAE-L2H-0009` | `positive` | — | 说明数学熵的定义域、凸性及步进不等式。 |
| `CAE-L2H-0010` | `positive` | — | 固定正下界限制控制体可取的体积范围。 |
| `CAE-L2H-0011` | `fallacy` | `target_misattribution` | 平均量和点态量对应不同的检验对象。 |
| `CAE-L2H-0012` | `paradox` | `limit_exchange` | 双参数见证只证明给定函数的极限次序差异。 |
| `CAE-L2H-0013` | `positive` | — | 分别核对通量抵消、耗散率求和及误差估计的前提。 |

[返回专题索引](00-index-and-methodology.md)
