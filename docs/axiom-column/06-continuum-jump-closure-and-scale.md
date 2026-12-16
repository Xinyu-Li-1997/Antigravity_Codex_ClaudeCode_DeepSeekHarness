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
  - h_cdbec4c9adcd
  - h_4eea26b1f7d4
  - h_db522ce4d434
  - h_0164f547b236
  - h_54e3924d2129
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
lean_theorems:
  - CaeAxioms.Core.positiveVolumeRegion_vol_ne_zero
  - CaeAxioms.Core.adjacent_control_volume_flux_cancels
  - CaeAxioms.Core.galilean_scaled_internal_energy_invariant
  - CaeAxioms.Core.movingSurfaceJumpHyp_nonempty
  - CaeAxioms.Core.sourceless_nonzero_flux_pressure_jump
  - CaeAxioms.Core.incompressible_flow_region_sum_zero
  - CaeAxioms.Core.measurable_eos_factors_through_obs_state
  - CaeAxioms.Core.semidefinite_transport_integrated_nonneg
  - CaeAxioms.Core.convex_entropy_step_dissipates
  - CaeAxioms.Core.positive_rev_excludes_subscale_volume
  - CaeAxioms.Core.antisymmetric_pair_sum_cancels
  - CaeAxioms.Core.open_variable_undetermined_witness
  - CaeAxioms.Core.subordinate_conjunction_refutation_scope
  - CaeAxioms.Witnesses.saddle_pressure_residual_zero_not_divergence_free
  - CaeAxioms.Witnesses.relaxation_limit_order_sound_speed_inequality
  - CaeAxioms.Witnesses.rev_positive_measure_blocks_pointwise_zero_volume_limit
verification_status: "KERNEL_VERIFIED"
---

# 专题六：无伽利略依赖控制体平衡、运动奇异面跳跃与多相三类声速极限

进入第 2H 层（`L2H`），公理机器在纯逻辑与纯代数基座之上，进一步登记连续介质力学与多物理场建模中的**可选建模假设（`H` 类）**。本层最核心的治理原则有两条：其一，任何连续介质假设都必须以 `H` 类载体显式声明并携带未指定待定项（`unspecified`），绝不能伪装成无前提数学定理；其二，各条物理假设之间必须保持正交解耦，防止某一具体力学分支的假设（如伽利略惯性平移或牛顿流体单标量黏性）反向侵蚀更通用的控制体平衡与本构框架。

## 控制体通量平衡与伽利略不变性的彻底解耦

在 `L1` 中，抽象点集区域 `AbstractRegion Pt` 仅刻画一般子集，允许空集与零测度域；要开展有限控制体平衡核算，须在 `L2H` 显式引入正体积有限控制区域假设 `PositiveVolumeRegion`，由正体积下界 $0 < v_{\min} \le V(K)$ 推出控制体体积严格非零（`CaeAxioms.Core.positiveVolumeRegion_vol_ne_zero`，`CAE-L2H-0001`）。

在此之上，相邻控制体公共界面的单值反对称通量抵消（`CaeAxioms.Core.adjacent_control_volume_flux_cancels`，`CAE-L2H-0002`）只需两项前提：一是 `L2H` 不交剖分控制体广延量可加平衡假设 `PartitionedAdditiveBalanceHyp`，二是 `L1` 纯群论反对称对偶抵消恒等式 `CaeAxioms.Core.antisymmetric_pair_sum_cancels`。它**零依赖**伽利略平移假设，因此普遍适用于非惯性系、热传导、电磁场与辐射输运等广泛广延量守恒律。把控制体通量抵消说成无假设纯数学真理，或者强行绑定伽利略变换而向无关方程泄露惯性力学待定项，均构成前提污染谬误（`CAE-L2H-0003`，配合 `CaeAxioms.Core.open_variable_undetermined_witness` 标记未定通量项）。

只有当问题真正涉及惯性系动量与总能变换时，才单独引入基于 `L1` 交换整环的正质量伽利略平行轴变换假设 `GalileanParallelAxisHyp`（$Q' = Q + Mv$，$2E' = 2E + 2Qv + Mv^2$）。借助整环无分母展开，`CaeAxioms.Core.galilean_scaled_internal_energy_invariant` 严格证明质量 $M \neq 0$ 且缩放内能不变量

$$I = M(2E) - Q^2$$

在任意常速度平移 $v$ 下精确保持不变（`CAE-L2H-0004`），既避免隐式除法带来的分母退化，又彻底替代了把伽利略不变性简化为“两速度差不变”的旧式表述。

## 运动奇异面法向动量跳跃：显式源项端口与零迁移极限兼容

对相变界面或运动激波面，旧式做法常将“跨面质量通量 $j \neq 0$”内置进假设结构体本身，导致该模型在逻辑上与无相变接触界面（$j = 0$）自相矛盾。重构后的母假设 `MovingSurfaceJumpHyp` 建立在 `L1` 交换整环之上，显式保留界面毛细与黏性法向应力源项端口 `surfaceSource`，写出无分母整式动量跳跃方程：

$$(\Delta p + s_{\sigma})\,\rho_1\,\rho_2 = j^2(\rho_1 - \rho_2)$$

其中 $j = 0,\ \Delta p = 0,\ s_{\sigma} = 0$ 构成合法的无相变退化特例（`CaeAxioms.Core.movingSurfaceJumpHyp_nonempty`，`CAE-L2H-0005`）。唯有当外部工况同时满足“界面应力源项为零（$s_{\sigma} = 0$）、跨面质量通量非零（$j \neq 0$）且两相密度不等（$\rho_1 \neq \rho_2$）”三项显式条件时，由整环无零因子律才严格推出 $\rho_1 \neq 0,\ \rho_2 \neq 0$ 且法向压力跳跃必非零（$\Delta p \neq 0$，`CaeAxioms.Core.sourceless_nonzero_flux_pressure_jump`，`CAE-L2H-0006`）。

## 区域无散、本构商分解、耗散积分与凸数学熵对

针对连续介质中常见的四类闭合与简化假设，重构后的 `CoreSignatures.lean` 全面剔除了单点代入式的退化包装，赋予每条假设实质的多步推演结论：

1. **不可压缩区域无散与防循环论证**：在 `IncompressibleFlowHyp` 下，`CaeAxioms.Core.incompressible_flow_region_sum_zero` 通过列表归纳证明：控制区域体积非零，且对区域内**任意有限采样点列表**，离散散度累加和恒等于零元。必须警惕的是，在假定无散的子体系内导出压力泊松方程后，反过来以压力方程残差收敛证明真实流动无散属于典型循环论证（`CAE-L2H-0007`，并叠加专题四二维鞍点算子反例 `CaeAxioms.Witnesses.saddle_pressure_residual_zero_not_divergence_free`）。
2. **解耦的本构闭合与耗散输运符号**：将可测状态方程单值闭合（`MeasurableEosClosureHyp`）与半正定耗散输运符号（`SemidefiniteTransportHyp`）彻底解耦，以兼容无黏流动、各向异性张量黏性与电磁磁扩散（`CAE-L2H-0008`）。
   - `CaeAxioms.Core.measurable_eos_factors_through_obs_state` 证明：区域内任意两点 $p_1, p_2$ 只要可测状态相同（$\mathrm{obs}(s(p_1)) = \mathrm{obs}(s(p_2))$），闭合输出存在，且两点对应的物态输出严格相等（本构响应经由可测状态单值分解，排除同可测态下的隐蔽多值滞回）；
   - `CaeAxioms.Core.semidefinite_transport_integrated_nonneg` 联合 `L1` `sumList_nonneg` 与 `nonneg_list_sum_dominates_member` 证明：区域内任意有限节点列表的总耗散累加和非负且支配每一节点的局部耗散，因此总耗散归零必迫使列表内每点局部耗散同时归零。
3. **正面凸数学熵对替代含混热力学熵**：在隔离层 `X` 禁用缺乏态函数存在唯一性证明的含混“热力学熵”之后，`L2H` 正面引入基于 `L1` `ConnectedConvexSpec` 的凸数学熵对单步耗散假设 `ConvexEntropyDissipationHyp`，由 `CaeAxioms.Core.convex_entropy_step_dissipates` 严格推出新状态停留在初值熵子水平集内且两点凸组合熵受加权均值控制（`CAE-L2H-0009`）。

## 代表体元三尺度分离与多相可压缩流的三类声速极限

多相与多孔介质平均场建模中，最容易引发靶标错位反驳与多声速表观矛盾的根源在于隐含的尺度假设与极限次序。

首先，`PositiveMeasureRevHyp` 显式写明三尺度偏序 $0 < v_{\mathrm{micro}} < v_{\mathrm{REV}} \le V(K) \le v_{\mathrm{macro}}$，由 `CaeAxioms.Core.positive_rev_excludes_subscale_volume` 与 `CaeAxioms.Witnesses.rev_positive_measure_blocks_pointwise_zero_volume_limit` 严格排除将体平均控制体缩至小于 $v_{\mathrm{REV}}$ 的体积趋零点态极限（`CAE-L2H-0010`）。如果审阅者无视多流体模型已显式声明的代表体元体平均前提，仍按逐点纯相前提曲解其本体资格，则落入靶标错归谬误（`CAE-L2H-0011`，结合 `L0` `CaeAxioms.Core.subordinate_conjunction_refutation_scope` 界定反驳范围）。

其次，母线 A（双极限换序不可交换）在多相可压缩流动中直接投影为声速定义的经典表观佯谬（`CAE-L2H-0012`）。面对同一热力学状态下的两相混合物，文献中至少出现三类物理前提截然不同的特征波速，必须严格区分而不得将 Wood 声速笼统混写为一般零弛豫极限：
- **全平衡声速 $c_e$**：力学压力平衡与相间热质迁移弛豫速率同时趋于无穷大（$r_p \to \infty,\ r_T \to \infty$），扰动沿完整相平衡曲面传播，有效刚度最低；
- **Wood 声速 $c_W$**：力学压力平衡已建立（$r_p \to \infty$），而相间相变热质迁移弛豫冻结（$r_T = 0$，各相质量分数不随扰动迁移），有效刚度严格不低于全平衡极限，满足 $c_e \le c_W$；
- **纯相冻结声速 $c_f$**：连同力学压力与体积弛豫一并冻结（$r_p = 0,\ r_T = 0$），各相独立按纯相声速传播，进一步区别于力平衡下的 Wood 声速 $c_W$。

在 `CaseWitnesses.lean` 中，`CaeAxioms.Witnesses.relaxation_limit_order_sound_speed_inequality` 构造双参刚度函数 $K(m, n) = 9$（若 $m \le n$）或 $4$（若 $m > n$），形式化证明了固定弛豫指标 $m$ 令高频指标 $n \to \infty$ 恒稳于高刚度 $9$、而固定频率指标 $n$ 令快弛豫指标 $m \to \infty$ 恒稳于低刚度 $4$ 且 $4 < 9$。沿消解轴 `limit_exchange` 锁定波动频率与各弛豫通道的极限次序后，同一混合物存在多个严格不等声速的表面冲突便彻底消解。
