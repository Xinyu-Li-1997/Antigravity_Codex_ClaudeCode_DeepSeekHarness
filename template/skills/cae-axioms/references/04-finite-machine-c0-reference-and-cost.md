# 有限计算机器、晚绑定求积载体、C0 连续错开参考空间与全周期成本参考手册

本手册覆盖三维单向无环公理图中与连续物理并列的 `finite_machine_arith`（冯·诺依曼有限计算机器算术）扇区，以及在纯数学、连续系统与有限机器之后深层合流的 `carrier_poly_vv`（晚绑定求积载体、$C^0$ 错开参考与全成本）扇区，同时说明三条贯穿底线：有限计算机器与多项式收拢（`finite_machine`）、分层误差、可测残差与 C0 对照（`error_residual`）以及合格证书达标与全生命周期成本（`cost_vs_cert`）。

## 一、冯·诺依曼有限计算机器算术（`finite_machine_arith`）

- **有限精度非结合算术破缺**：在有限字长定点或浮点算术载体上，当三元结合余项非零时，加法结合律真实失效（`approx_add_nonzero_gap_breaks_assoc`、`approx_nonassoc_clamped_witness`），导致并行归约次序依赖与对称算例的反射对称破缺。
- **整数格点精确超累加器**：通过 `ExactLatticeSuperaccumulatorSpec` 将有限精度输入单射嵌入可消去交换加法群的精确整数格点超累加器，由 `exact_lattice_superaccumulator_order_and_grouping_invariant` 恢复严格的交换律与结合律，彻底消除归约顺序与分组树引起的位级差异。
- **具体算术载体的隔离原则**：多态公理词表不收录具体整数概念节点，`Int` 仅用于 Lean 4.36.0 内核对归纳结构与建模假设的 `Nonempty` 可满足性见证及具体反例构造，严禁进入纯逻辑根或无载体多态定理主签名。

## 二、晚绑定求积载体：网格延迟绑定至深层的依据

在公理图的三维单向深度轴（$Z = \mathrm{topo\_depth}$）中，具体网格剖分被严格延后至深层（$Z = 5$）作为 `正权离散求积载体假设`（`PositiveQuadratureCarrierHyp`）的众多可选实现载体之一，与宏元点云、切割单元、紧支集时空管及全局谱基并列：

- 仅当非空求积点集满足全部点位于抽象区域内且权值严格为正时，总求积测度非负（`positive_quadrature_carrier_total_measure_nonneg`）方才成立；
- 仅靠有限求积节点上取值非负不能自动推出单元内部处处非负（`lobatto_nodes_positive_interior_negative_witness`），节点正性与连续内点全域非负之间作为已证非蕴涵记入 `proven_non_entailments`，替代证书链指向纯数学的覆盖振荡余项界定理（`subset_nonneg_with_cover_oscillation_bound`）或非负单位分解凸包基条件；
- 晚绑定结构保证了纯数学定理与物理公设对特定网格拓扑完全解耦。

## 三、C0 连续错开参考函数空间同残差投影对照（`StaggeredC0ProjectedReferenceSpec`）

面对一般非线性连续 `DAE/PDE`（精确连续解 $u_{\mathrm{true}}$ 未知且无法直接观测），本节说明如何在不伪造相对连续精确解之差的前提下，对高阶间断或分片离散方法（如分片多项式间断离散）做出诚实、工程可测且可审计的精度与收敛对照。

1. **选用错开 $C^0$ 连续参考空间的依据**：
   - $C^0$ 连续空间在每个单元内界面处严格满足零界面跃度（$\llbracket u_{\mathrm{ref}} \rrbracket = u_{\mathrm{ref}}^+ - u_{\mathrm{ref}}^- = 0$），在工程上对应单值可测、可定义且人直观感受可直接分辨的物理特征场；
   - 将待检验的分片间断解与自身所在破缺空间作差，会因自身抵消恒等于零而对界面跳变完全失明（`same_space_self_reference_blind_to_jump`）；
   - 将分片间断解投影至固定正测度求积点集上、纯物理通量积分守恒残差受底标 $\Delta$ 控制的 $C^0$ 连续错开参考空间后，由 `staggered_c0_reference_exposes_jump_and_decomposes_finest_shift` 严格证得：只要原解存在非零界面跳变，两侧相对参考空间的偏差必不同时为零，且各层网格相对参考场的偏差满足精确代数分解 $\tau_\ell = (u_\ell - u_{h,L}) - d_L$（其中 $d_L = u_{\mathrm{ref}} - u_{h,L}$ 为最密层相对参考场的偏移）。
2. **严格区分四类验证对象（严禁混称）**：
   - **同空间自比偏差**：仅能测代数迭代停机，无法暴露破缺空间内界面跳变；
   - **源项注入制造解（MMS）**：通过附加人工源项验证离散算子对已知光滑函数的局部光滑相容阶，不能替代无人工源真实非线性物理通量守恒验证；
   - **$C^0$ 连续错开参考空间同残差投影偏差**：在不注入人工源项、满足纯物理通量积分守恒底标 $\Delta$ 下提供工程可测的单值特征偏差与跨层偏移分解；
   - **相对连续精确解之差**：除解析可解特例外一般不可直接观测；由 `c0_projected_discrepancy_not_equates_unknowable_true_error_witness` 明确阻断将 $C^0$ 投影偏差直接等同于相对连续精确解之差。

## 四、只读观测、受控消融、统计置信边界与全生命周期成本

- **只读零回灌观测与同源有损不可分**：`只读观测通道零回灌轨迹不变定理` 与 `零反作用只读观测通道假设`（导出调度不变 `readonly_zero_backaction_preserves_schedule`）刻画经典无回灌诊断旁路（与量子投影反作用互斥）；同源有损表征的多检验器无法恢复已丢失的原像差异。
- **未测系统偏差击穿统计置信区间**：当确定性模型或离散系统偏差超出随机采样置信半宽时，目标真值严格落在纯统计置信区间之外（`unmeasured_bias_exceeding_halfwidth_escapes_confidence_interval`），必须将随机不确定度与确定性系统偏差分列。
- **单因子消融、留出确认与全生命周期摊销**：复合失配下仅固定其余辅助通道改动单一因子才可唯一归因；必须坚持标定集与确认集严格分离、同度量标准强基线覆盖、确认查询全程挂接只读零回灌观测通道，并将全部离线制备开销、探测开销与多查询在线开销纳入全生命周期摊销核算（`readonly_heldout_amortized_qualification`）。

## 五、附注：本仓库运行期工程架构与公理图的关系

本仓库运行域代码（`runtime/l0_core`、`runtime/l1_continuity`、`runtime/history`、`runtime/l2_interop`、`runtime/l3_meta`）并非公理机器的上位架构，而是公理图在“有限上下文有损信道 + 有限状态机 + 只读零回灌诊断”约束下实例化出的**一条具体工程应用逻辑链**（详见离线视图 `docs/assets/runtime-architecture-panorama.html`）。
