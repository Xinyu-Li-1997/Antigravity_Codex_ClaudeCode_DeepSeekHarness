# 有限计算机器、晚绑定求积载体、全局 $C^0$ 连续参考空间与五层可识别偏差参考手册

本手册覆盖十四扇区（`1+5+6+2` 四环架构）三维单向无环公理图中第 3 环的两个深层扇区：`finite_machine_arith`（冯·诺依曼有限计算机器算术、核外局部性与全链路复杂度下界）以及 `carrier_poly_vv`（晚绑定求积载体、全局 $C^0$ 连续参考空间、五层可识别偏差窗口与全生命周期成本），同时说明三条贯穿底线：有限计算机器与多项式收拢（`finite_machine`）、分层可识别偏差、可测残差与全局 $C^0$ 连续参考空间（`error_residual`）以及合格证书达标与全生命周期成本（`cost_vs_cert`）。

## 一、冯·诺依曼有限计算机器算术、核外局部性与全链路复杂度下界（`finite_machine_arith`）

- **有限精度非结合算术破缺**：在有限字长定点或浮点算术载体上，当三元结合余项非零时，加法结合律真实失效（`approx_add_nonzero_gap_breaks_assoc`、`approx_nonassoc_clamped_witness`），导致并行归约次序依赖与对称算例的反射对称破缺。
- **整数格点精确超累加器**：通过 `ExactLatticeSuperaccumulatorSpec` 将有限精度输入单射嵌入可消去交换加法群的精确整数格点超累加器，由 `exact_lattice_superaccumulator_order_and_grouping_invariant` 恢复严格的交换律与结合律，消除归约顺序与分组树引起的位级差异。
- **全链路复杂度三段加性下界与休眠图块核外零脏页局部性**：在非负加性资源代价（或阶段互不重叠时的串行墙钟代价）模型下，`EndToEndPipelineCostLowerBoundSpec` 上由 `end_to_end_prep_evol_readout_lower_bound` 证得任何量子算法或代理管线的端到端总代价不低于态制备、核心演化与有限孔径读出三段非负代价之和，制备加读出超出强基线时端到端加速严格不成立（第六处 `proven_non_entailments`）；在 `OutOfCoreDormantTileFixedPointSpec` 上由 `out_of_core_dormant_tiles_zero_dirty_writeback` 证得休眠图块构成数学不动点时整批核外脏页写回总和严格归零。
- **具体算术载体的隔离原则**：多态公理词表不收录具体整数概念节点，`Int` 仅用于 Lean 4.36.0 内核对归纳结构与建模假设的 `Nonempty` 可满足性见证及具体反例构造，严禁进入纯逻辑根或无载体多态定理主签名。

## 二、晚绑定求积载体：网格延迟绑定至深层的依据

在公理图的三维单向深度轴（$Z = \mathrm{topo\_depth}$）中，具体网格剖分被严格延后至深层（$Z = 5$）作为 `正权离散求积载体假设`（`PositiveQuadratureCarrierHyp`）的众多可选实现载体之一，与宏元点云、切割单元、紧支集时空管及全局谱基并列：

- 若非空求积点集满足全部点位于抽象区域内且权值严格为正，则存在域内正权求积点，且全节点总求积测度严格为正并保持非负（`positive_quadrature_carrier_total_measure_nonneg`）；
- 仅靠有限求积节点上取值非负不能自动推出单元内部处处非负（`lobatto_nodes_positive_interior_negative_witness`），节点正性与连续内点全域非负之间作为已证非蕴涵记入 `proven_non_entailments`，替代证书链指向纯数学的覆盖振荡余项界定理（`subset_nonneg_with_cover_oscillation_bound`，给出相对覆盖半径的负偏差下界 $f(x) \ge -g(r)$，欲保严格非负须叠加超过振荡包络的采样正裕度）或非负单位分解凸包基条件；
- 晚绑定结构保证了纯数学定理与物理公设对特定网格拓扑完全解耦。

## 三、全局 $C^0$ 连续参考函数空间同残差投影对照（`ContinuousC0ProjectedReferenceSpec`）

面对一般非线性连续 `DAE/PDE`（精确连续解 $u_{\mathrm{true}}$ 未知且无法直接观测），本节说明如何在不伪造相对连续精确解之差的前提下，对高阶间断或分片离散方法（如分片多项式间断离散）做出诚实、工程可测且可审计的精度与收敛对照。

1. **选用全局 $C^0$ 连续参考空间的依据**：
   - 全局 $C^0$ 连续空间在每个单元内界面处严格满足零界面跃度（$\llbracket u_{\mathrm{ref}} \rrbracket = u_{\mathrm{ref}}^+ - u_{\mathrm{ref}}^- = 0$），在工程上对应单值可测、可定义且宏观可分辨的物理特征场；
   - 将待检验的分片间断解与同一状态的自身直接作差（$u^+ - u^+ = 0$，即同态自减）会因自身抵消恒等于零而对界面跳变零响应、无法检出界面跳变（`same_space_self_reference_blind_to_jump`）；需与同空间异解比较、迭代步增量、方程残差及跨空间投影偏差严格区分；
   - 将分片间断解投影至固定正测度求积点集上的全局 $C^0$ 连续参考空间后，在 `ContinuousC0ProjectedReferenceSpec` 中零界面跃度消去界面跳变罚项、由非负内部残差和上界与非负裕度导出纯物理通量积分守恒残差受容差上界 $\Delta$ 控制，进而由 `continuous_c0_reference_exposes_jump_and_decomposes_finest_shift` 严格证得：只要原解存在非零界面跳变，两侧相对参考空间的偏差必不同时为零，且各层网格相对参考场的偏差满足精确代数分解 $\tau_\ell = (u_\ell - u_{h,L}) - d_L$（其中 $d_L = u_{\mathrm{ref}} - u_{h,L}$ 为最密层相对参考场的偏移）。
2. **严格区分四类验证对象（严禁混称）**：
   - **同态自减与同空间迭代停机指标**：同态自减恒为零且无法检出分片间断空间内界面跳变；同空间异解比较、迭代增量与代数残差亦各自对应不同度量目标；
   - **源项注入制造解（MMS）**：通过附加人工源项验证离散算子对已知光滑函数的局部光滑相容阶，不能替代无人工源真实非线性物理通量守恒验证；
   - **全局 $C^0$ 连续参考空间同残差投影偏差**：在不注入人工源项、满足纯物理通量积分守恒残差容差上界 $\Delta$ 下提供工程可测的单值特征偏差与跨层偏移分解；
   - **相对连续精确解之差**：除解析可解特例外一般不可直接观测；由 `c0_projected_discrepancy_not_equates_unknowable_true_error_witness` 明确阻断将全局 $C^0$ 投影偏差直接等同于相对连续精确解之差。

## 四、五层可识别偏差窗口、只读观测、防跨集泄漏与全生命周期成本

- **五层可识别偏差窗口合成与反向三角模型偏差检出**：在 `FiveLayerDiscrepancyWindowSpec` 上，由 `five_layer_discrepancy_window_envelope_and_model_detect` 与 `five_layer_discrepancy_window_within_budget` 在赋距观测空间将观测误差、模型形式偏差、参数标定偏差、离散求积偏差与求解迭代残差五层偏差经三角不等式合成为总偏差窗口并受总预算控制；当其余四层之和严格小于总偏差时，反向三角不等式严格检出非零模型形式偏差。
- **只读零回灌观测与同源有损不可分**：`只读观测通道零回灌轨迹不变定理` 与 `零反作用只读观测通道假设`（导出调度不变 `readonly_zero_backaction_preserves_schedule`）刻画经典无回灌诊断旁路（与量子投影反作用互斥）；同源有损表征的多检验器无法恢复已丢失的原像差异。
- **未测系统偏差击穿统计置信上界与跨集目标归一化防泄漏**：在有序整环上给定覆盖模型基值 $q_{\mathrm{model}}$ 的名义双侧统计置信区间 $[q_{\mathrm{est}} - \mathrm{halfWidth},\, q_{\mathrm{est}} + \mathrm{halfWidth}]$，当确定性未测系统偏差 $\mathrm{sysBias}$ 严格超出两倍置信半宽（$2\,\mathrm{halfWidth} < \mathrm{sysBias}$）时，目标真值 $q_{\mathrm{true}} = q_{\mathrm{model}} + \mathrm{sysBias}$ 必严格越出名义置信上界（`unmeasured_bias_exceeding_halfwidth_escapes_confidence_interval`，刻画确定性系统偏差对双侧名义区间的代数击穿，不声称已形式化随机估计量概率分布），必须将随机不确定度与确定性系统偏差分列；在 `CrossSplitTargetNormLeakageSpec` 上由 `cross_split_target_normalization_leaks_validation_stat` 阻断将测试集真解统计量混入全局归一化器的跨集泄漏。
- **单因子消融、留出确认、未采用超降阶时的成本倒挂条件与全生命周期摊销**：复合失配下仅固定其余辅助通道改动单一因子才可唯一归因；必须坚持标定集与确认集严格分离、同度量标准强基线覆盖、确认查询全程挂接只读零回灌观测通道，并将全部离线制备开销、探测开销与多查询在线开销纳入非负加性全生命周期摊销核算（`readonly_heldout_amortized_qualification`）；对于缺失超降阶而在在线阶段仍遍历全细网格的降阶模型，当逐查询在线开销不低于强基线开销与细网格扫描开销之和且存在正离线制备开销时，由 `NoHyperReductionFineScanCostSpec` 与 `no_hyper_reduction_fine_scan_inverts_amortized_cost` 证得其在任意查询规模下总成本恒严格高于强基线。

## 五、附注：本仓库运行期工程架构与公理图的关系

公理机器仅依赖 `runtime/l0_core` 公共基础模块与 Python 3.14 标准库，与 `runtime/l1_continuity`、`runtime/history`、`runtime/l2_interop` 及 `runtime/l3_meta` 保持严格导入隔离；运行域代码仅构成公理图在“有限上下文有损信道、有限状态机与只读零回灌诊断”约束下实例化出的**一条具体工程应用逻辑链**（详见离线视图 `docs/assets/runtime-architecture-panorama.html`）。
