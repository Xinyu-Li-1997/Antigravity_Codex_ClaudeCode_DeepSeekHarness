# 时空相对论、量子非对易、理性力学、混沌与连续 DAE/PDE 参考手册

本手册覆盖三维单向无环公理图中与有限计算机器并列的五个物理与连续系统扇区：`relativity_spacetime`（广义相对论与动态时空度规）、`quantum_operator`（量子力学与投影测量反作用）、`rational_mechanics`（理性力学、外通量与本构闭合）、`chaos_multiscale`（混沌与正李雅普诺夫跨尺度级联）以及 `continuous_dae_pde`（连续 DAE/PDE 演化约束系统）。

核心约束由单向防倒灌规则（`anti_backflow_rules`）强制保障：**全部十一个上游纯逻辑、纯数学、连续物理与连续微分代数偏微分方程扇区的全部词类（`P`、`D`、`T`、`H`）均严禁反向依赖或混挂下游 `finite_machine_arith` 与 `carrier_poly_vv` 扇区**；同时，互斥物理公设严禁在同一无约化推导链上共现，否则触发爆炸原理。

## 一、广义相对论动态时空度规与量子非对易投影测量

1. **广义相对论动态时空度规（`relativity_spacetime`）**：
   - 在微分几何不定号双线性度规张量之上，引入 `动态时空度规曲率响应假设`（`DynamicalSpacetimeMetricHyp`）：无源平直背景满足曲率响应为零，有源情形满足弯曲度规曲率响应等于非零物质能动源。
   - 由 `dynamical_metric_nonzero_source_departs_flat_bg` 证得：只要能动源非零，弯曲时空度规必严格偏离平直背景，与几何层面的 `无源刚性平直时空背景假设`（`SourceFreeRigidFlatSpacetimeHyp`、`source_free_rigid_flat_spacetime_zero_curvature`）构成第一组直接对偶**互斥冲突对**；原 `正质量伽利略平行轴变换假设`（`GalileanParallelAxisHyp`）下沉为后者的下位力学特化并自动继承该互斥边界。工程中采用伽利略惯性背景时，须显式声明弱场低速约化前提。
2. **量子非对易投影测量反作用（`quantum_operator`）**：
   - 在代数算子对易子余项之上，引入 `量子非对易投影测量反作用假设`（`QuantumProjectiveBackactionHyp`）：当观测算子与演化算子对易子余项非零且待测态非本征态时，由 `quantum_projective_backaction_alters_trajectory` 证得测量与演化次序不可交换且测量必然改变状态轨线。
   - 在同一观测通道上，该假设与经典的 `零反作用只读观测通道假设`（`ReadOnlyZeroBackactionHyp`）构成**互斥冲突对**。
3. **GR 与 QM 的认识论未闭合断口（非矛盾）**：
   - 广义相对论与量子力学在各自适用域内演绎自洽，但二者之间尚无公认无争议的跨体系量子引力与非对易测量统一闭合定律。在公理图中，该边界通过 `epistemic_gaps` 与 `cross_regime_unification_open_undetermined` 标示为**认识论不完备断口**，保持开放待定而不触发爆炸原理。

## 二、理性力学、开放通量端口与本构闭合（`rational_mechanics`）

理性力学全部物理条件均以显式可选假设（`H`）与开放端口形式组织，防止将特定状态方程或工况约化隐式混入上游通用收支平衡：

- **无本构开放端口控制体收支**：`正体积有限控制区域假设` 与 `不交剖分控制体广延量可加平衡假设` 独立于伽利略变换与具体材料本构；任意下游本构通量插入零外源开放端口后自动继承相邻子域界面通量精确对消（`adjacent_control_volume_flux_cancels`）。
- **伽利略平行轴变换与运动奇异面通量跃度**：`正质量伽利略平行轴变换假设` 在 `无源刚性平直时空背景假设` 下导出曲率归零与缩放内能不变（`galilean_scaled_internal_energy_invariant`）；跨学科通用母假设 `运动奇异面通量跃度平衡假设`（`MovingSingularSurfaceFluxJumpHyp`、`singular_surface_flux_jump_identity`）保留界面源项端口，并在无界面源与非零质量通量下特化导出压力跳跃定理（`sourceless_nonzero_flux_pressure_jump`）。
- **单场本构闭合、耗散恢复、库存视界、代表体元与受限定约化**：`可测状态本构单值闭合假设` 导出 `measurable_eos_subdomain_closure_preservation`（仅在有效子域内保持单值闭合）；`半正定耗散输运符号假设` 与 `凸数学熵对单步耗散假设` 除给出 `开放端口本构插入与强制桥接误差界定理` 外，还分别耦合导出守恒总能耗散与分项逆号恢复并存（`conserved_total_dissipation_allows_subterm_recovery`）与守恒库存全视界安全保持及前段截断非蕴涵（`conserved_inventory_horizon_safety_and_prefix_nonentailment`）；`正测度代表体元尺度分离假设` 耦合对称半正定张量 `SymmetricBilinearFormSpec` 导出 `rev_scale_separated_anisotropic_tensor_dissipation`；`受限定连续介质约化子模型假设` 正向导出 `guarded_regime_reduction_forward`。顶层词表仅收录正向构造四类（`P/D/T/H`），各类缺前提跳步反例统一归入 `cases.jsonl` 并由相继式前提赤字清算。

## 三、连续 DAE/PDE 演化约束系统与混沌跨尺度级联

- **连续 DAE/PDE 残差系（`continuous_dae_pde`）**：将微分演化残差 $R(u)=0$ 与代数约束 $C(u)=0$ 统一表征为 `ContinuousDaePdeSystemSpec`（显式涵盖带代数约束的微分代数方程与偏微分方程）。由 `dae_pde_zero_residual_uniqueness_undetermined` 证明，仅凭零演化残差与零代数约束不能自动推出全局解唯一；补充全局解唯一性前提后，算子等变性可经 `equivariant_unique_solution_preserves_symmetry` 保持解的对称性。一般非线性 DAE/PDE 从残差归零到相对连续精确解误差之间存在**认识论不完备断口**，须转向可测的 $C^0$ 错开参考空间对照或补齐专门的适定性与逆稳定证明。
- **正李雅普诺夫混沌跨尺度级联（`chaos_multiscale`）**：在 `正李雅普诺夫跨尺度扰动放大假设` 下（含逐步增量不低于正裕量，以及给定视界步数内误差达到宏观阈值），正初始扰动在该视界内达到宏观可观阈值，且视界末误差不低于初始扰动（`positive_lyapunov_micro_perturbation_reaches_macro`）。该假设与同一轨线簇上的 `全域无视界一致收缩假设`（导出全步有界 `global_contraction_bounds_all_steps`）构成**互斥冲突对**，从而打破无条件的宏微观尺度分离假设，要求在混沌算例中严格限定可预测视界或采用系综与可测参考空间指标。
- **与随机分析路径二次变差互斥对及已证非蕴涵的对照（`measure_stochastic`）**：除上述三组物理动力学互斥对（广义相对论动态度规与无源刚性平直时空背景、量子投影反作用与只读零反作用、正李雅普诺夫发散与全域一致收缩）外，公理图在 `measure_stochastic` 扇区登记第四组互斥前提对——`光滑有界变差零二次变差路径假设` 与 `布朗粗糙路径非零二次变差假设`（分别对应光滑路径的经典链式法则与布朗路径的伊藤二阶修正；伊藤与 Stratonovich 的差异属积分求值点约定，见 `CAE-AX-0092`；双见证见 `ito_vs_stratonovich_quadratic_variation_drift_witness`）；有限维边缘投影测度同像与非平稳布朗扩散全路径概率律之间的不可逆推关系作为已证非蕴涵记入 `proven_non_entailments`（详述见[纯数学、测度与随机分析参考手册](02-pure-math-and-generalized-nlp.md)）。
