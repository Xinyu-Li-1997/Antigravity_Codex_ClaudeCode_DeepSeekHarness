# 时空相对论、量子非对易、正交双支线、混沌与连续 DAE/PDE 参考手册

本手册覆盖十四扇区（`1+5+6+2` 四环架构）三维单向无环公理图中第 2 环全部六个物理、正交双支线与连续演化扇区：`relativity_spacetime`（广义相对论与叶状动态时空度规）、`quantum_operator`（量子力学与投影测量反作用）、`rational_mechanics`（支线 A：理性力学、外通量与本构闭合）、`statistical_thermodynamics`（支线 B：平衡统计热力学与强度状态）、`chaos_multiscale`（混沌与正李雅普诺夫跨尺度级联）以及 `continuous_dae_pde`（双支线正测度交汇的连续 DAE/PDE 演化约束系统）。

核心约束由四环三级全序防倒灌规则（`anti_backflow_rules`）在词表图与 Lean 内核常量两层同步强制保障：其一，第 1 环五个数学与测度随机基础扇区严禁混挂或反向依赖第 2 环物理统计演化与第 3 环离散载体（其中纯数学核心四扇区严禁登记或继承任何 `H` 类假设）；其二，理性力学支线 A（`rational_mechanics`）与平衡统计热力学支线 B（`statistical_thermodynamics`，无宏观时间演化算子）在上游对称正交，支线 B 严禁混挂或反向依赖时空度规、量子算子、理性力学、混沌及连续偏微分演化，支线 A 亦严禁混挂或反向依赖平衡统计热力学；其三，**全部十二个上游逻辑、纯数学、平衡统计热力学与连续物理演化扇区的全部词类（`P`、`D`、`T`、`H`）均严禁反向依赖或混挂下游 `finite_machine_arith` 与 `carrier_poly_vv` 扇区**。同时，六组互斥前提对严禁在同一无约化推导链上共现，否则触发爆炸原理。

## 一、广义相对论动态时空度规、叶状伽利略时空与量子非对易投影测量

1. **广义相对论动态时空度规与叶状伽利略时空（`relativity_spacetime`）**：
   - 在微分几何不定号双线性度规张量之上，引入 `动态时空度规曲率响应假设`（`DynamicalSpacetimeMetricHyp`）：无源平直背景满足曲率响应为零，有源情形满足弯曲度规曲率响应等于非零物质能动源。
   - 由 `dynamical_metric_nonzero_source_departs_flat_bg` 证得：只要能动源非零，弯曲时空度规必严格偏离平直背景，与几何层面的 `无源刚性平直时空背景假设`（`SourceFreeRigidFlatSpacetimeHyp`、`source_free_rigid_flat_spacetime_zero_curvature`）构成第一组直接对偶**互斥冲突对**；原 `正质量伽利略平行轴变换假设`（`GalileanParallelAxisHyp`）下沉为后者的下位力学特化并自动继承该互斥边界。
   - 进一步引入 `直积叶状伽利略时空度规假设`（`GalileanFoliatedSpacetimeHyp`、`galilean_foliated_spacetime_zero_curvature_and_self_null`），明确绝对全局时间投影与同时空间叶层正定度规的叶状结构（严禁在伽利略平动下误用四维欧氏距离标架），并与 `DynamicalSpacetimeMetricHyp` 构成第六组**互斥冲突对**。工程中采用伽利略惯性背景时，须显式声明弱场低速约化前提。
2. **量子非对易投影测量反作用（`quantum_operator`）**：
   - 在代数算子对易子余项之上，引入 `量子非对易投影测量反作用假设`（`QuantumProjectiveBackactionHyp`）：仅要求待测态在测量前为演化算子驻定态（$A(\psi) = \psi$）且该态处对易子余项非零，由 `quantum_projective_backaction_alters_trajectory` 导出测量与演化次序不可交换并经反证法证得投影测量必然改变状态（$B(\psi) \neq \psi$）。
   - 在同一观测通道上，该假设与经典的 `零反作用只读观测通道假设`（`ReadOnlyZeroBackactionHyp`）构成**互斥冲突对**。
3. **GR 与 QM 的认识论未闭合断口（非矛盾）**：
   - 广义相对论与量子力学在各自适用域内演绎自洽，但二者之间尚无公认无争议的跨体系量子引力与非对易测量统一闭合定律。在公理图中，该边界通过 `epistemic_gaps` 与 `cross_regime_unification_open_undetermined` 标示为**认识论不完备断口**，保持开放待定而不触发爆炸原理。

## 二、理性力学支线 A：开放通量端口与本构闭合（`rational_mechanics`）

理性力学全部物理条件均以显式可选假设（`H`）与开放端口形式组织，防止将特定状态方程或工况约化隐式混入上游通用收支平衡：

- **无本构开放端口控制体收支**：`正体积有限控制区域假设` 与 `不交剖分控制体广延量可加平衡假设` 独立于伽利略变换与具体材料本构；任意下游本构通量插入零外源开放端口后自动继承相邻子域界面通量精确对消（`adjacent_control_volume_flux_cancels`）。
- **伽利略平行轴变换与运动奇异面通量跃度**：`正质量伽利略平行轴变换假设` 在 `无源刚性平直时空背景假设` 下导出曲率归零与缩放内能不变（`galilean_scaled_internal_energy_invariant`）；跨学科通用母假设 `运动奇异面通量跃度平衡假设`（`MovingSingularSurfaceFluxJumpHyp`、`singular_surface_flux_jump_identity`）保留界面源项端口，并在无界面源与非零质量通量下特化导出压力跳跃定理（`sourceless_nonzero_flux_pressure_jump`）。
- **单场本构闭合、耗散恢复、库存视界、代表体元与受限定约化**：`可测状态本构单值闭合假设` 导出 `measurable_eos_subdomain_closure_preservation`（仅在有效子域内保持单值闭合）；`半正定耗散输运符号假设` 与 `凸数学熵对单步耗散假设` 除给出 `开放端口本构插入与强制桥接误差界定理` 外，还分别耦合导出守恒总能耗散与分项逆号恢复并存（`conserved_total_dissipation_allows_subterm_recovery`）与守恒库存全视界安全保持及前段截断非蕴涵（`conserved_inventory_horizon_safety_and_prefix_nonentailment`）；`正测度代表体元尺度分离假设` 耦合对称半正定张量 `SymmetricBilinearFormSpec` 导出 `rev_scale_separated_anisotropic_tensor_dissipation`；`受限定连续介质约化子模型假设` 正向导出 `guarded_regime_reduction_forward`。顶层词表仅收录正向构造四类（`P`、`D`、`T`、`H`），各类缺前提跳步反例统一归入 `cases.jsonl` 并由相继式前提赤字清算。

## 三、平衡统计热力学支线 B：静态系综正样本测度与强度状态（`statistical_thermodynamics`）

本扇区与理性力学支线 A 在上游严格正交，仅依赖于第 1 环测度论、代数与凸分析基础，不引入任何宏观时间演化算子：

- **静态平衡系综正样本测度与零测度点态互斥**：`StaticEquilibriumEnsembleMeasureHyp` 要求无时间演化算子且样本区域测度不低于正下界 $V_{\min} > 0$；与下游 `ZeroMeasurePointwiseConstitutiveHyp` 构成第五组**互斥冲突对**，由 `static_ensemble_and_zero_measure_pointwise_contradict` 在同一测度与区域上直接证出矛盾，阻断无时间系综直接代入偏微分时间偏导及网格加密低于 $V_{\min}$ 后点态直接调用平衡物性库。
- **凹熵对偶零阶齐次强度势与参考零点仿射平移不变**：在 `HomogeneousConcaveEntropyDualSpec`（其三维纯相可微锥非空见证由四斜率分片线性凹齐次熵构造给出）上由 `homogeneous_concave_entropy_intensive_potential_duality` 导出勒让德共轭强度势对正尺度缩放满足零阶齐次不变、对保测剪切不变并满足凹熵对偶不等式；在 `PhaseReferenceAffineGaugeSpec` 上由 `phase_reference_affine_shift_intensive_diff_invariant` 证得分相广延参考零点偏移差非零时绝对广延能量跳量必被污染，而共轭强度势差在共同仿射平移下保持严格不变。
- **共轭强度势梯度半正定耗散与原始梯度失配**：在 `ConjugateGradientDissipationMismatchSpec` 上由 `conjugate_intensive_gradient_psd_vs_raw_mismatch` 证得对称半正定输运张量作用于凹熵共轭强度势梯度恒非负，而在非均匀背景刚度下改用原始状态变量梯度离散可由刚度失配余项导出严格负耗散。

## 四、双支线交汇连续 DAE/PDE 演化约束系统与混沌跨尺度级联

- **连续 DAE/PDE 残差系与相对完备价值取舍（`continuous_dae_pde`）**：将微分演化残差 $R(u)=0$ 与代数约束 $C(u)=0$ 统一表征为 `ContinuousDaePdeSystemSpec`（显式涵盖带代数约束的微分代数方程与偏微分方程）。在未附加适定性与逆稳定前提时，既在非空可解系统类层面由 `dae_pde_system_class_uniqueness_undetermined`（及构造见证 `dae_pde_system_class_uniqueness_undetermined_witness`）证明全局解唯一性谓词 `HasUniqueSolution` 处于二阶语义待定，又在单个多解系统内部由 `dae_pde_zero_residual_uniqueness_undetermined` 证明特定解点态身份处于一阶语义待定；一般非线性 DAE/PDE 从残差归零到相对连续精确解误差之间存在第二处**认识论不完备断口**。跨越微观多体第一性原理与宏观连续闭合的第四处认识论断口时，显式采用交汇双支线的 `MacroRelativeCompleteClosureHyp`（`macro_relative_complete_closure_budget_nonneg`），诚实登记非负残余模型形式偏差并交由下游五层可识别偏差窗口核算。
- **有限视界利普希茨受控、双极限不对易与有限阶截断非闭合**：在有限预测视界内由 `FiniteHorizonLipschitzClosureHyp`（`finite_horizon_lipschitz_bounds_endpoint`）约束初值扰动传播；在双参数奇异摄动问题中由 `DoubleLimitNonCommutingSpec` 与 `singular_perturbation_double_limit_noncommuting` 证得固定参数光滑高阶收敛与双极限一致高阶收敛之间的第五处**已证数学非蕴涵**；在去人名化结构 `FiniteOrderTruncationNonclosureSpec` 上由 `finite_order_truncation_nonclosure_violates_full_system` 证得非线性耗散方程有限阶截断线性化携带非零高阶耦合时必违背母系统。
- **正李雅普诺夫混沌跨尺度级联与有限孔径观测窗不可确认（`chaos_multiscale`）**：在 `正李雅普诺夫跨尺度扰动放大假设` 下（含逐步增量不低于正裕量，以及给定视界步数内初始微扰与累积正裕量之和覆盖宏观阈值），经步进包络归纳证得正初始扰动在该视界内达到宏观可观阈值，且视界末误差不低于初始扰动（`positive_lyapunov_micro_perturbation_reaches_macro`）。该假设与同一轨线簇上的 `全域无视界一致收缩假设`（导出全步有界 `global_contraction_bounds_all_steps`）构成第三组**互斥冲突对**，对同一演化误差轨线由 `positive_lyapunov_and_global_contraction_inconsistent` 直接证出不可同时成立。进一步由 `FiniteWindowApertureSpec` 与 `finite_aperture_window_nonconfirmable` 证得有限孔径与有限观测窗数据吻合与未适定或混沌系统真值确认构成第四处**已证数学非蕴涵**，须限定有限视界利普希茨条件或转向五层可识别偏差窗口与全局 $C^0$ 连续参考空间对照。
- **六组互斥前提对与随机分析路径分岔汇总（`measure_stochastic`）**：全图共登记六组互斥前提对（广义相对论动态度规与无源刚性平直时空背景、量子投影反作用与只读零反作用、正李雅普诺夫发散与全域一致收缩、光滑零二次变差路径与布朗正二次变差路径、静态平衡系综正样本测度与零测度点态极限本构直接代入、直积叶状伽利略时空度规与动态弯曲时空度规）；其中随机分析路径二次变差互斥对（双见证见 `ito_vs_stratonovich_quadratic_variation_drift_witness`）与有限维边缘投影非蕴涵详述见[纯数学、测度与随机分析参考手册](02-pure-math-and-generalized-nlp.md)。
