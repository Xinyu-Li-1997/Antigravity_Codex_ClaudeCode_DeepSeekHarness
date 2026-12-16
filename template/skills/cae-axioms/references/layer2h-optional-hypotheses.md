# 第 2H 层速查表：连续介质与多物理场可选建模假设

第 2H 层（`L2H`）仅存放面向连续介质力学与多物理场建模的**显式可选假设（`H` 类）**及其在相应假设前提下严格成立的**条件定理（`T` 类）**。本层单向依赖 `L0` 与 `L1`，与平级分支 `L2E` 严格互不引用。所有 `H` 类条目均附带显式待定项（`unspecified`），严禁将可选物理假设表述为纯数学定理。案例细目见 `cases/cases.jsonl`，跨案例推导见 `docs/axiom-column/06-continuum-jump-closure-and-scale.md`。

## 一、L2H 假设载体、条件定理与传递依赖表

| 概念与类别 | 上位依赖 | 核心签名与定理（`CoreSignatures.lean`） | 显式待定项（`unspecified`） |
| --- | --- | --- | --- |
| 正体积有限控制区域假设（`H`） | `L1` `AbstractRegion`、`OrderedValueDomain` | `PositiveVolumeRegion`、`positiveVolumeRegion_vol_ne_zero` | 控制区域几何形状与边界正则性 |
| 不交剖分控制体广延量可加平衡假设（`H`） | 正体积有限控制区域假设、`L1` `AdditiveCancelGroup` | `PartitionedAdditiveBalanceHyp`（零伽利略依赖） | 界面交换通量表达式、内部源项表达式 |
| 相邻控制体界面通量抵消（`T`） | 不交剖分广延量可加平衡假设、`L1` 反对称抵消恒等式 | `adjacent_control_volume_flux_cancels` | 继承平衡假设全部待定项（零伽利略待定项） |
| 正质量伽利略平行轴变换假设（`H`） | `L1` `IntegralDomain`、`OrderedValueDomain` | `GalileanParallelAxisHyp` | 界面应力与热流本构关系 |
| 伽利略变换缩放内能不变定理（`T`） | 正质量伽利略平行轴变换假设 | `scaledInternalEnergy`、`galilean_scaled_internal_energy_invariant` | 继承伽利略假设待定项 |
| 运动奇异面法向动量跳跃母假设（`H`） | `L1` `IntegralDomain`、`OrderedValueDomain` | `MovingSurfaceJumpHyp`（保留 `surfaceSource` 端口且兼容 `j = 0`） | 界面毛细与黏性法向应力源项闭合、界面质量迁移速率表达式 |
| 无界面源非零质量通量压力跳跃定理（`T`） | 运动奇异面法向动量跳跃母假设 | `sourceless_nonzero_flux_pressure_jump` | 继承跳跃母假设待定项 |
| 不可压缩流动区域无散假设（`H`） | 正体积有限控制区域假设、`L1` `ZeroOnRegion` | `IncompressibleFlowHyp`、`incompressible_flow_region_sum_zero`（任意有限内点列表散度累加和为零且区域体积非零） | 压力边界闭合条件 |
| 可测状态方程单值闭合假设（`H`） | 正体积有限控制区域假设 | `MeasurableEosClosureHyp`、`measurable_eos_factors_through_obs_state`（同可测状态跨点物态输出唯一相等） | 具体物态方程函数形式与有效温压区间 |
| 半正定耗散输运符号假设（`H`） | 正体积有限控制区域假设、`L1` `sumList` | `SemidefiniteTransportHyp`、`semidefinite_transport_integrated_nonneg`（有限节点总耗散非负且支配各节点局部耗散） | 黏性张量、导热系数或磁扩散率具体函数形式 |
| 凸数学熵对单步耗散假设（`H`） | `L1` `ConnectedConvexSpec`、`SublevelStep` | `ConvexEntropyDissipationHyp`、`convex_entropy_step_dissipates` | 具体凸数学熵泛函与数值熵通量构造 |
| 正测度代表体元尺度分离假设（`H`） | 正体积有限控制区域假设 | `PositiveMeasureRevHyp`、`positive_rev_excludes_subscale_volume` | 代表体元最小正测度下界标定值与相间界面面积闭合 |

## 二、构造性尺度与极限见证及禁用含混词（`X`）

- 尺度与双参极限见证（`CaseWitnesses.lean`）：`rev_positive_measure_blocks_pointwise_zero_volume_limit`（排除体平均向零体积点态退化）与 `relaxation_limit_order_sound_speed_inequality`（刻画全平衡声速 $c_e$、力学压力平衡下热质弛豫冻结的 Wood 声速 $c_W$ 与无压力弛豫纯相冻结声速 $c_f$ 之间的极限次序不可交换性）。
- `X` 类禁用含混词（禁止被任何 `L2H` 条目引用）：`热力学熵`、`热力学第一性原理`、`无黏熵条件`、`定性跨尺度极限自动导出`。
- 本层严禁引入任何 `L2E` 观测评估、标定确认或成本对比术语。
