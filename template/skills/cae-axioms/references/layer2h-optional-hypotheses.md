# 第 2H 层形式规格：连续介质与多物理场三级开放端口可选建模假设

> 层级定位：`L2H`（单向继承 `L0` 与 `L1`；与平级分支 `L2E` 严格互不引用）。本层全部物理与本构前提均以 `H` 类可选建模假设登记，且每条 `H` 假设强制声明尚未指定的开放待定项（`unspecified`），严禁表述为无假设数学定理。机制见证与案例坐标表见 `docs/axiom-column/06-continuum-jump-closure-and-scale.md` 与 `cases/cases.jsonl`。

## 零、单向依赖与开放端口三子层演绎生长序

1. **继承与隔离边界**：`L2H` 仅复用 `L0` 逻辑律与 `L1` 多态代数载体（`OrderedValueDomain`、`AdditiveCancelGroup`、`IntegralDomain`、`AbstractRegion`、`ConnectedConvexSpec`、`SublevelStep`），不引入离散格式细节，不引入 `L2E` 实验评估与成本术语。
2. **层内开放端口三子层演绎生长序（`L2H.1 → L2H.2 → L2H.3`）**：
   - **`L2H.1`（无本构开放端口连续介质收支、奇异面跳跃与惯性标架解耦）**：`PositiveVolumeRegion`、`PartitionedAdditiveBalanceHyp`（含开放通量端口装配态射 `plugOpenFluxPort` 与端口插入守恒定理 `open_port_flux_insertion_conserves`）、`MovingSurfaceJumpHyp`（保留开放界面源项端口 $s_\sigma$）与 `GalileanParallelAxisHyp`。本子层仅依赖正体积测度、可加收支与整环对称性，严禁早绑状态本构、熵、耗散系数、多相尺度或特定工况约化。
   - **`L2H.2`（单场本构端口闭合：可测态单值本构、可逆零耗散宇称 vs. 半正定耗散与凸数学熵开放端口插入）**：`MeasurableEosClosureHyp`（跨固体应力—应变本构、流体物态方程与电磁介电本构通用的可测状态单值本构分解，经 `measurable_eos_induces_factors_through` 归约至 `L0.FactorsThrough`）、`SemidefiniteTransportHyp`（显式二分可逆零耗散分支 `reversible_transport_zero_integrated_dissipation` 与不可逆半正定耗散分支 `semidefinite_transport_integrated_nonneg`）、`ConvexEntropyDissipationHyp`，并由开放端口闭合定理 `coupled_balance_transport_entropy_error_bound`（词条 `h_6253787d63eb`，案例 `CAE-L2H-0013`）将演化末态本构通量 `fluxLaw u1` 直接插入 `L2H.1` `plugOpenFluxPort` 开放端口，联合 `L1` `CoerciveBridge` 同步导出并域守恒、非负耗散支配、熵子水平集保持与末态解误差上界。
   - **`L2H.3`（末端多尺度代表体元窗口与受限定工况约化叶节点）**：将 `PositiveMeasureRevHyp`（正测度代表体元三尺度分离）与跨学科通用的 `GuardedRegimeReductionHyp`（受限定连续介质约化子模型假设，词条 `h_cf39d4e6c415`，案例 `CAE-L2H-0007`；涵盖等容无散、平面应变、准静态电磁等特定工况简化）统一收归本构末端叶节点，严禁倒灌污染 `L2H.1` 与 `L2H.2` 上游通用基础。

## 一、无本构开放端口收支与奇异面跳跃假设（`L2H.1`，`CoreSignatures.lean`）

1. **正体积有限控制区域假设（`PositiveVolumeRegion`，`H`）**
   - **前提与签名**：在 `L1` `AbstractRegion Pt` 与 `OrderedValueDomain V` 上附加硬正测度下界 $0 < v_{\min} \le V(K)$；待定项为控制区域几何形状与边界正则性。
   - **条件定理**：`positiveVolumeRegion_vol_ne_zero` 推出 $V(K) \neq 0$。
   - **互斥矛盾边界**：对同一区域族同时合取硬正测度下界 $V(K) \ge v_{\min} > 0$ 与逐点零体积收缩极限 $\mu(K_n) \to 0$ 直接导出矛盾（见 `CaseWitnesses.lean` `rev_positive_measure_blocks_pointwise_zero_volume_limit`）。
2. **不交剖分控制体广延量可加平衡假设（`PartitionedAdditiveBalanceHyp`，`H`）**
   - **前提与解耦边界**：依赖 `PositiveVolumeRegion` 与 `L1` `AdditiveCancelGroup`，**零依赖伽利略变换假设**（普遍适用于非惯性系、传热、电磁与辐射广延量平衡）；待定项为界面交换通量表达式与内部源项表达式。
   - **条件定理**：`adjacent_control_volume_flux_cancels` 与开放端口插入定理 `open_port_flux_insertion_conserves`（经 `plugOpenFluxPort` 接受任意下游本构通量映射 `fluxPort u`）导出相邻不交控制体共享无储量界面的单值反对称通量精确对消；当界面存在非零通量偏差时，`partitioned_jump_flux_defect_identity` 给出与 `L1` 分片跳跃恒等式同构的净缺陷分解。
3. **正质量伽利略平行轴变换假设（`GalileanParallelAxisHyp`，`H`）**
   - **前提与签名**：建立于 `L1` `IntegralDomain` 与 `OrderedValueDomain` 上（零隐式除法），固定正质量 $M > 0$ 及常速平移变换 $Q' = Q + Mv,\ 2E' = 2E + 2Qv + Mv^2$；待定项为界面应力与热流本构关系。
   - **条件定理**：`galilean_scaled_internal_energy_invariant` 严格证明 $M \neq 0$ 且缩放内能不变量
     $$I := M(2E) - Q^2$$
     在任意常速平移 $v$ 下精确不变。
4. **运动奇异面法向动量跳跃母假设（`MovingSurfaceJumpHyp`，`H`）**
   - **前提与签名**：建立于 `L1` `IntegralDomain` 与 `OrderedValueDomain` 上，显式保留界面毛细与黏性法向应力源项端口 $s_\sigma$（`surfaceSource`），写出整式无分母动量跳跃方程：
     $$(\Delta p + s_\sigma)\,\rho_1\,\rho_2 = j^2(\rho_1 - \rho_2).$$
     该母假设兼容无相变接触界面退化特例 $j = 0,\ \Delta p = 0,\ s_\sigma = 0$（`movingSurfaceJumpHyp_nonempty`）；待定项为界面毛细与黏性法向应力源项闭合及界面质量迁移速率表达式。
   - **条件定理**：`sourceless_nonzero_flux_pressure_jump` 在外部工况同时满足 $s_\sigma = 0$、$j \neq 0$ 与 $\rho_1 \neq \rho_2$ 时，由整环无零因子律推出 $\rho_1 \neq 0,\ \rho_2 \neq 0$ 且法向压力跳跃必非零（$\Delta p \neq 0$），直接否决遗漏对流项的静态等压断言 $\Delta p = 0$。
## 二、单场本构端口闭合与末端多尺度及受限定约化叶节点（`L2H.2 → L2H.3`）

1. **可测状态本构单值闭合假设（`MeasurableEosClosureHyp`，`H`，`L2H.2`）**
   - **前提与解耦**：同时覆盖固体应力—应变本构、流体物态方程与电磁介电本构，与耗散输运假设彻底解耦（兼容无黏流动、超弹性可逆变形与各向异性张量输运）；待定项为具体本构或物态方程函数形式与有效适用区间。
   - **条件定理**：`measurable_eos_factors_through_obs_state` 证明区域内任意两点 $p_1, p_2$ 满足可测态相等 $\mathrm{obs}(s(p_1)) = \mathrm{obs}(s(p_2))$ 时，闭合输出存在且两点输出严格相等；`measurable_eos_induces_factors_through` 进一步构造性地确立闭合像谓词经由可测态映射满足 `L0` `FactorsThrough` 因式分解性质（排除同可测态隐蔽多值滞回）。
2. **半正定耗散输运符号假设与可逆零耗散二分（`SemidefiniteTransportHyp`，`H`，`L2H.2`）**
   - **前提与签名**：依赖 `PositiveVolumeRegion` 与 `L1` `sumList` 非负支配律；待定项为黏性张量、导热系数、塑性耗散或磁扩散率具体函数形式。
   - **条件定理**：不可逆分支由 `semidefinite_transport_integrated_nonneg` 导出区域内任意有限节点列表的总耗散非负且支配每一节点的局部耗散（总耗散归零迫使列表内每点局部耗散同时归零）；可逆零耗散分支由 `reversible_transport_zero_integrated_dissipation`（调用 `L1.3` `zero_on_region_list_sum_zero`）确立局部耗散恒为零元时积分耗散精确为零（覆盖无黏流动与超弹性可逆固体）。反对称耦合部分对耗散二次型贡献恒为零，不构成耗散项。
3. **凸数学熵对单步耗散与开放端口本构闭合（`ConvexEntropyDissipationHyp`，`H`，`L2H.2`）**
   - **前提与签名**：建立于 `L1` `ConnectedConvexSpec` 与 `SublevelStep` 之上，正面替代隔离层 `X` 中的含混语词；待定项为具体凸数学熵泛函与数值熵通量构造。
   - **条件定理与端口插入**：`convex_entropy_step_dissipates` 仅输出新状态留于初值熵子水平集及域内两点凸组合受加权均值控制。将本构通量算子 `fluxLaw` 在演化末态 `u1` 处插入 `L2H.1` `plugOpenFluxPort` 开放通量端口并联立 `L1` `CoerciveBridge` 后，由 `coupled_balance_transport_entropy_error_bound`（`h_6253787d63eb`）同步导出并域守恒、总耗散非负支配、熵子水平集保持与末态解误差上界；严禁省略强制桥接由单一耗散符号跳步宣称度量稳定或唯一收敛。
4. **正测度代表体元尺度分离假设（`PositiveMeasureRevHyp`，`H`，`L2H.3` 末端叶节点）**
   - **前提与签名**：显式声明三尺度严格偏序 $0 < v_{\mathrm{micro}} < v_{\mathrm{REV}} \le V(K) \le v_{\mathrm{macro}}$；待定项为代表体元最小正测度标定下界与相间界面面积闭合。
   - **条件定理与反越界**：`positive_rev_excludes_subscale_volume` 与 `rev_positive_measure_blocks_pointwise_zero_volume_limit` 严格排除将体平均控制体缩至低于 $v_{\mathrm{REV}}$ 的逐点零体积极限；以逐点纯相前提反驳已声明代表体元前提的平均场模型构成靶标错归谬误。
5. **受限定连续介质约化子模型假设（`GuardedRegimeReductionHyp`，`H`，`L2H.3` 末端叶节点）**
   - **前提与定位**：统一收束等容无散、平面应变、准静态电磁等特定工况简化至末端约化叶节点（严禁作为 `L2H.1` 通用基础假设早绑）；母平衡系统 $U$ 在显式区域约束零核限定条件 `regimeGuard` 下单向导出约化方程 `reducedEq`（待定项为具体约化限定阈值与母系统未约化全方程独立误差界）。
   - **正向定理与反循环论证见证**：`guarded_regime_reduction_forward` 经 `L1.3` `zero_on_region_list_sum_zero` 推出约化方程成立、体积非零且区域有限点列约化残差和为零元；反之，`reduced_equation_not_proves_regime_guard_witness` 与 `L0.2` `subordinate_consequence_not_establishes_hypothesis_witness` 严格证明约化方程残差归零绝不反推真实母系统满足约化限定条件（例如以压力泊松方程残差归零循环证明真实流动无散，须联立 `L1` `saddle_pressure_residual_zero_not_divergence_free` 独立检验主约束算子，见 `CAE-L2H-0007`）。
6. **两相可压缩流三类声速与双参极限不可交换（`relaxation_limit_order_sound_speed_inequality`，`L2H.3`）**
   - 承接 `L0` 母线 A（异类量词与双极限不可逆），同一热力学态下的两相混合物必须按力学压力弛豫速率 $r_p$ 与相间热质迁移弛豫速率 $r_T$ 相对扰动频率的极限次序严格区分三类特征波速：
     - 全平衡声速 $c_e$：$r_p \to \infty,\ r_T \to \infty$；
     - Wood 声速 $c_W$：$r_p \to \infty,\ r_T = 0$（力学压力平衡、热质迁移冻结，$c_e \le c_W$）；
     - 纯相冻结声速 $c_f$：$r_p = 0,\ r_T = 0$（压力与热质弛豫一并冻结）。
   - 构造性双参刚度函数见证证明固定弛豫指标令频率趋无穷与固定频率令弛豫趋无穷所得极限严格不等（$4 < 9$），不得将 Wood 声速混写为一般零弛豫极限。

## 三、隔离层 `X` 禁用含混词与本层禁入边界

- **`X` 层禁用含混词（严禁被任何有效前提或定理引用）**：`热力学熵`、`热力学第一性原理`、`无黏熵条件`、`定性跨尺度极限自动导出`。
- **层间禁入边界**：`L2H` 严禁引用任何 `L2E` 观测评估、标定确认或成本对比概念；具体多相流、磁流体或反应流求解器实现参数一律归入下游 `L3` 课题活档案，严禁反向写入本层。
