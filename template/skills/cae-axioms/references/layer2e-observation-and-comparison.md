# 第 2E 层形式规格：有损观测辨识、受控消融与全周期摊销成本

> 层级定位：`L2E`（单向继承 `L0` 与 `L1`；与平级分支 `L2H` 严格互不引用，零连续介质物理、流体力学或热力学专属词）。本层为按需挂载的验证确认（V&V）与多通道评估规格，纯数学定理推导无需引入本层。机制见证与案例坐标表见 `docs/axiom-column/07-lossy-representations-ablation-and-fair-cost.md` 与 `cases/cases.jsonl`。

## 零、单向依赖与独立挂载边界

1. **上游依赖范围**：`L2E` 仅继承 `L0` 的商映射拉回分解（`FactorsThrough`, `ManyToOneChannel`）、合取逆否律（`conjunction_contrapositive`）、不交集（`Disjoint`）、包含关系（`Subset`）及 `L1` 的有限非负求和支配律（`nonneg_list_sum_dominates_member`）与静态子空间最佳逼近下界（`subspace_approx_not_below_best_bound`）。
2. **领域中立性、只读零回灌与层内四子层演绎塔（`L2E.1 → L2E.2 → L2E.3 → L2E.4`）**：所有状态空间、观测通道、辅助因子集合与成本分项均保持抽象多态参数化，严禁在 `L2E` 声明、定理名与案例中混入 `L2H` 术语。`L2E` 作为无物理只读观测与评测旁路，仅在末端课题层 `L3` 与 `L2H` 单向汇合且严禁向本体演化状态写回。`CoreSignatures.lean` 中的 `L2E` 声明按严格单向四子层推进：
   - `L2E.1`（只读零回灌观测旁路与商映射辨识）：有损多对一通道不可分定理 `same_repr_multi_checker_nonseparable`、无损单射通道恢复定理 `injective_channel_restores_factors_through`（零选择公理构造性给出逆推因式分解），以及只读观测通道 `ReadOnlyObservationChannel` 轨迹不变定理 `readonly_schedule_trajectory_invariance`（词条 `h_8065ca426096`，案例 `CAE-L2E-0011`）与反馈写回轨迹分叉反例 `feedback_perturbation_breaks_schedule_invariance_witness`；
   - `L2E.2`（复合假设观测失配与单因子受控消融）：`HolisticAblationBundle`、`holistic_mismatch_negates_conjunction` 与 `single_factor_ablation_isolates_fault`；
   - `L2E.3`（标定确认分离、同度量强基线与全周期摊销成本）：`CalibrationValidationSeparation`、`SymmetricBaselineSpec` 与 `AmortizedLifecycleCostSpec`；
   - `L2E.4`（终端只读无回灌 + 无泄漏留出确认 + 强基线全周期摊销综合判据）：封顶定理 `leakage_free_amortized_qualification`（词条 `h_3307b2d82628`，案例 `CAE-L2E-0010`）与 `readonly_heldout_amortized_qualification`（案例 `CAE-L2E-0011`）确立 `L2E -> L3` 单向终端无污染评测判据。

## 一、有损商映射多检验器不可分与单点翻译保真边界

1. **同源有损表征多检验器不可分定理（`CoreSignatures.lean` `same_repr_multi_checker_nonseparable`）**
   - **前提**：给定状态空间 $X$、摘要表征空间 $R$、多对一有损通道 $f:X\to R$（`ManyToOneChannel`，存在 $x^+ \neq x^-$ 使 $f(x^+)=f(x^-)$ 且目标谓词满足 $T(x^+) \land \neg T(x^-)$），以及指标族 $I$ 上的任意检验器族 $\{Q_i\}_{i \in I}$，其中每个 $Q_i$ 均经由 $f$ 因式分解（`FactorsThrough`：$\exists h_i:R\to\mathrm{Prop},\,\forall x,\,Q_i(x) \leftrightarrow h_i(f(x))$）。
   - **定理结论**：由 `L0` `factorsThrough_indexed_forall` 与 `many_to_one_indistinguishable` 导出全体检验器合取 $\forall i \in I,\,Q_i(x)$ 仍经由同一 $f$ 因式分解，且与目标谓词 $T$ 严格不等价——在同像异真值样本对 $(x^+, x^-)$ 上必恒有 $(\forall i,\,Q_i(x^+)) \leftrightarrow (\forall i,\,Q_i(x^-))$，无法保留 $x^+$ 的同时排除 $x^-$。
   - **构造性见证**：`CaseWitnesses.lean` `scalar_sum_obs_collapses_component_fiber` 取二元组加总通道 $f(x_1, x_2)=x_1+x_2$ 与目标 $T(x_1,x_2)\equiv(x_1=0)$，状态 $(0,1)$ 与 $(1,0)$ 在 $f$ 下同像为 $1$，任何单标量加总检验器均无法分离。
2. **破除同源不可分性的逻辑必要条件、单射恢复与单点保真隔离**：
   - 在保留 $x^+$ 的同时剔除 $x^-$ 的逻辑必要条件是引入**不经 $f$ 因式分解的独立未压缩观测或确定性执行通道**（如 Lean 4.36.0 内核重放 `audit-lean --run-lean`、`check-ir` 声明式有限反模型独立求值或源码与原始数据回查）；反之，一旦观测映射 $f:X\to R$ 满足单射性，构造性定理 `injective_channel_restores_factors_through`（不依赖选择公理）即保证任意目标谓词 $T$ 皆可经由 $f$ 精确因式分解。
   - 当全部符号拼装、前提赤字计算与反模型求值交由确定性演算核 `sequent_engine.py` 执行后，自然语言文稿向形式 IR 的翻译成为唯一非形式化入口；须通过 `cae_axioms.py export-packet` 导出剥离内核结论与反例探针的净室核对包，独立审计两项翻译保真条件：
     - **防稻草人放大（`R5_anti_strawman`）**：`claimed_premises` 不得遗漏原文已声明的适用域或前置条件，`target_step_id` 不得将受限局部命题放大为无条件全称断言；
     - **防私自补前提美化（`anti_beautification`）**：`claimed_premises` 不得替原文私自增补未声明衔接假设，或暗中削弱原强宣称以掩盖真实前提赤字 $\Delta_{\mathrm{deficit}}$。
3. **只读零回灌观测旁路与诊断频次无关性（`ReadOnlyObservationChannel`）**：
   - 当诊断或评测通道严格遵循零状态写回（`(stepWithDiag emit s).1 = evolve s`）时，`readonly_schedule_trajectory_invariance`（词条 `h_8065ca426096`）证明任意诊断发射时刻表 `sched` 下的演化终态与无诊断纯演化严格恒等；反之，`feedback_perturbation_breaks_schedule_invariance_witness` 构造性表明一旦将诊断或重映输出写回演化状态，同等步数的不同诊断频次表必然造成终态轨迹分叉（案例 `CAE-L2E-0011`）。

## 二、复合假设观测失配与单因子受控消融（`HolisticAblationBundle`）

1. **复合预测—观测蕴涵签名**：设核心上位假设为 $U(u)$，辅助通道族为 $\{A_i(a)\}_{i \in I}$（网格、边界、预处理、初值等），整体有效性蕴涵预测 $p(u,a)$ 与观测 $o$ 相容：
   $$U(u) \land \bigl(\forall i \in I,\,A_i(a)\bigr) \Longrightarrow \mathrm{compatible}\bigl(p(u, a),\, o\bigr).$$
2. **失配反驳界（`holistic_mismatch_negates_conjunction`）**：出现观测失配 $\neg\,\mathrm{compatible}(p(u,a), o)$ 时，由 `L0` 合取逆否律仅推出 $\neg\bigl(U(u) \land \forall i \in I,\,A_i(a)\bigr)$，严禁在多因子同时变动时将失配唯一归因于单一因子（双布尔因子混淆反例见 `CaseWitnesses.lean` `confounded_two_factor_change_blocks_unique_attribution`）。
3. **单因子受控消融归因定理（`single_factor_ablation_isolates_fault`）**：仅当独立确证核心假设 $U(u)$ 成立且除第 $k$ 通道外其余全部辅助通道保持有效（$\forall i \neq k,\,A_i(a)$）时，观测失配严格定位至第 $k$ 辅助通道失效（$\neg A_k(a)$）。

## 三、标定确认分离、比较三要素与强基线全周期摊销成本

1. **标定集与确认集严格分离（`CalibrationValidationSeparation`）**：
   - 要求非空标定集 $S_{\mathrm{cal}}$ 与非空确认集 $S_{\mathrm{val}}$ 满足 `Disjoint`；`validation_sample_not_in_calibration` 确立任意 $x \in S_{\mathrm{val}} \implies x \notin S_{\mathrm{cal}}$。
   - 标定域内的精度表现外推至域外工况时，受 `L0` `forall_domain_overreach_counterexample` 约束，缺失域外前提覆盖即判为超域外推。
2. **比较三要素与对称强基线覆盖（`SymmetricBaselineSpec`）**：
   - 任意精度、收敛或效率比较命题必须显式固定三要素：比较对象、预序或误差度量、受控任务域；缺失任一要素均属未定义比较。
   - 设强基线合格任务集为 $Q_{\mathrm{base}}$，待评方法合格任务集为 $Q_{\mathrm{cand}}$。`symmetric_baseline_preserves_qualification` 要求同度量标准下 $Q_{\mathrm{base}} \subseteq Q_{\mathrm{cand}}$，消除仅对弱基线对比或静默切换比较参照系造成的表观矛盾（结合 `L1` `subspace_approx_not_below_best_bound`）。
3. **多查询全周期摊销成本比较定理（`AmortizedLifecycleCostSpec`）**：
   - 给定全部分项均非负的离线制备开销列表 $L_{\mathrm{off}}$（采样、数据生成、训练、调参、验证与失败试探）、单次在线查询开销 $c_{\mathrm{on}} \ge 0$、查询任务列表 $Q$（长度 $N$，且全部任务落入 $Q_{\mathrm{base}}$）以及强基线总开销 $C_{\mathrm{base}}$：
     $$\mathrm{sumList}(L_{\mathrm{off}}) + N \cdot c_{\mathrm{on}} \le C_{\mathrm{base}}.$$
   - `amortized_lifecycle_cost_bounds` 与 `amortized_n_query_cost_bounds` 联合 `L1` `nonneg_list_sum_dominates_member` 严格导出：全部查询在待评方法下均达标，且离线总开销、离线列表中每一单项开销及批量在线总开销均分别不超过 $C_{\mathrm{base}}$。若进一步满足全体查询落入与标定集不相交的确认集 $S_{\mathrm{val}}$，则 `L2E.4` 封顶定理 `leakage_free_amortized_qualification`（`CAE-L2E-0010`）同步确保零标定泄漏与强基线全周期摊销达标。
   - 弱基线虚增加速比与小批量未达摊销平衡点见证见 `CaseWitnesses.lean` `weak_baseline_inflates_apparent_speedup_and_breakeven`（离线 $100$、在线 $1$、弱基线 $12$、强基线 $2$：$N=10$ 时相对弱基线 $110 \le 120$ 而相对强基线 $110 > 20$，须至 $N=100$ 才达强基线平衡点 $200 \le 200$）。

## 四、载体勘误隔离与本层禁入边界

- 评测表格中样本分母不一致、有量纲与无量纲记号混写或转述偏差，依 `L0` `CarrierErratumSpec`（`carrier_erratum_not_refutes_target`）先作载体勘误，不得绕过量纲统一直接裁定算法优劣。
- 严禁将仅在单一有损观测通道、标定集内部、弱对照基线或忽略离线制备成本条件下成立的经验结论放大为全域通用优势。
