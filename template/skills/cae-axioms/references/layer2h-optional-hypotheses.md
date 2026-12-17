# L2H　连续介质建模假设及其条件推论

`L2H` 在 `L0` 的集合与映射以及 `L1` 的代数结构上引入可选建模假设。每条 `H` 类词条列明尚未指定的量。应用时应写清实际选择的模型、参数和适用范围。评测假设由 `L2E` 单独管理，只有具体课题才把两个分支用于同一研究。

## 一、区域收支与界面条件（L2H.1）

| 结构 | 已指定的条件 | 仍需课题说明的内容 |
| --- | --- | --- |
| `PositiveVolumeRegion` | 给出域内一点和 $0<v_{\min}\le V(K)$ | 几何区域、测度、边界正则性 |
| `PartitionedAdditiveBalanceHyp` | 区域不交，广延量对该剖分可加，界面项同量反号 | 通量表达式、内部源项和边界条件 |
| `GalileanParallelAxisHyp` | 正质量、动量和倍能量的平移变换律，序与整环的零元一致 | 参考系、速度分量和所用能量定义 |
| `MovingSurfaceJumpHyp` | 两侧密度为正，序与整环的零元一致，给出法向跳跃平衡 | 界面取向、应力源项和质量迁移规律 |

`positiveVolumeRegion_vol_ne_zero` 只证明给定体积非零。若要对区域族使用相同的严格正下界，必须额外说明该下界与区域指标无关。

在通量为 $f$ 与 $-f$ 时，`adjacent_control_volume_flux_cancels` 证明两侧收支之和等于并域的广延量。`plugOpenFluxPort` 允许将 $f$ 取为状态映射的值。若给定的是两个独立通量，则 `partitioned_jump_flux_defect_identity` 保留两者之和作为偏差项。这里无须平移变换假设。

给定 $Q'=Q+Mv$、$2E'=2E+2Qv+Mv^2$，可推出 $M(2E')-(Q')^2=M(2E)-Q^2$。该形式使用标量的整环运算。解释为向量动量时，需要给出相应内积和变换律。

在约定的符号下，运动界面满足

$$
(\Delta p+s_\sigma)\rho_1\rho_2=j^2(\rho_1-\rho_2).
$$

`sourceless_nonzero_flux_pressure_jump` 以 $s_\sigma=0$、$j\ne0$、$\rho_1-\rho_2\ne0$ 为附加前提，推出 $\Delta p\ne0$。这组条件充分。若保留源项，压差可由其贡献产生。`movingSurfaceJumpHyp_nonempty` 还给出 $j=\Delta p=s_\sigma=0$ 的可满足实例。

## 二、本构、耗散与误差估计（L2H.2）

`MeasurableEosClosureHyp` 要求对区域内各点的可观测状态，响应在指定关系下存在且唯一。`measurable_eos_factors_through_obs_state` 给出同一观测状态下的共同响应。该结论仅涉及给定范围内的状态。若有历史依赖，应说明选定的状态变量是否包含所需历史信息。

`SemidefiniteTransportHyp` 假定区域内耗散率非负。`semidefinite_transport_integrated_nonneg` 证明有限点列上各项非负、总和控制每项且总和为零时所列各项均为零。`reversible_transport_zero_integrated_dissipation` 另取逐点零耗散条件。两种条件相容。实际应用须给出输运系数、采样点、权重和有限和的物理含义。

`ConvexEntropyDissipationHyp` 要求步前和步后状态均在容许域内，且给定数学熵泛函满足单步不增。形式推论包含子水平集保持和两点组合上界。具体熵通量及离散耗散不等式须由所用格式验证。

`coupled_balance_transport_entropy_error_bound` 同时使用上述收支、输运和熵条件，并要求 `CoerciveBridge` 的定义域与泛函分别等于熵条件所用的定义域与泛函。由此得到末态误差上界 $e(u_1)\le g(\eta(u_0))$。单独的耗散符号不能推出误差收敛。

## 三、代表体元与约化（L2H.3）

`PositiveMeasureRevHyp` 同时要求

$$
0<v_{\rm micro}<v_{\rm REV}<v_{\rm macro},\qquad
v_{\rm REV}\le V(K)\le v_{\rm macro}.
$$

微观、代表体元与宏观三个量应使用相同的体积单位。固定 $v_{\rm REV}>0$ 时，向零体积外推会离开假设范围。以平均量建立的模型应按平均区域核对。

`GuardedRegimeReductionHyp` 用 `parentBalance` 表示原平衡，`regimeGuard` 表示选定简化的适用条件，`reducedEq` 表示约化方程。前两者联合推出第三者，且在给定区域内约束算子为零。`reduced_equation_not_proves_regime_guard_witness` 给出约化方程成立而适用条件不成立的实例。独立核查无散、平面应变或准静态等假设时，应给出该条件本身的证据。

对多相弛豫问题，须区分扰动周期、压力平衡时间和热质交换时间。`relaxation_limit_order_sound_speed_inequality` 核验双参数函数 $K(m,n)$：当 $m\le n$ 时取 $9$，否则取 $4$；固定 $m$ 增大 $n$ 的最终值为 $9$，固定 $n$ 增大 $m$ 的最终值为 $4$，且 $4<9$。该结果不确定真实介质的声速大小，也不提供声速排序的普遍证明。
