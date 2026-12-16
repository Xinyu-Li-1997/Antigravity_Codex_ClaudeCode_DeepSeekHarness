---
article_id: "CAE-COL-07"
title: "专题七：商映射同像不可区分、多因子受控消融、强基线覆盖与多查询摊销"
mechanisms:
  - quotient_and_errata
  - vv_and_lifecycle_cost
layers:
  - L0
  - L1
  - L2E
concept_cids:
  - h_04adae330bb1
  - h_329d62578d60
  - h_a00a0af33e3a
  - h_c4e01dfa8e3f
  - h_3f15c948611b
  - h_70e08e69d85d
  - h_d41dfbfda2a6
  - h_7dbd2ac17902
  - h_35adf4d3a941
  - h_6f920ef8e7c7
case_ids:
  - CAE-L0-0009
  - CAE-L0-0010
  - CAE-L2E-0001
  - CAE-L2E-0002
  - CAE-L2E-0003
  - CAE-L2E-0004
  - CAE-L2E-0005
  - CAE-L2E-0006
  - CAE-L2E-0007
  - CAE-L2E-0008
  - CAE-L2E-0009
lean_theorems:
  - CaeAxioms.Core.forall_domain_overreach_counterexample
  - CaeAxioms.Core.factorsThrough_indexed_forall
  - CaeAxioms.Core.many_to_one_indistinguishable
  - CaeAxioms.Core.subspace_approx_not_below_best_bound
  - CaeAxioms.Core.same_repr_multi_checker_nonseparable
  - CaeAxioms.Core.holistic_mismatch_negates_conjunction
  - CaeAxioms.Core.single_factor_ablation_isolates_fault
  - CaeAxioms.Core.validation_sample_not_in_calibration
  - CaeAxioms.Core.symmetric_baseline_preserves_qualification
  - CaeAxioms.Core.amortized_lifecycle_cost_bounds
  - CaeAxioms.Core.amortized_n_query_cost_bounds
  - CaeAxioms.Core.carrier_erratum_not_refutes_target
  - CaeAxioms.Core.unbridged_decrease_not_error_bound
  - CaeAxioms.Witnesses.scalar_sum_obs_collapses_component_fiber
  - CaeAxioms.Witnesses.confounded_two_factor_change_blocks_unique_attribution
  - CaeAxioms.Witnesses.span_sampling_trapped_in_subspace_orthogonal_complement
  - CaeAxioms.Witnesses.weak_baseline_inflates_apparent_speedup_and_breakeven
verification_status: "KERNEL_VERIFIED"
---

# 专题七：商映射同像不可区分、多因子受控消融、强基线覆盖与多查询摊销

第 2E 层（`L2E`）与连续介质物理建模分支 `L2H` 严格正交隔离，直接从第 0 层（`L0`）的商映射拉回分解与合取逆否律、以及第 1 层（`L1`）的有限非负求和支配律与子空间正交补下界出发，建立一套适用于任意科学计算与工程软件验证确认（V&V）的观测辨识、实验归因与公平成本评估体系。

## 从 `L0` 商映射纤维坍缩到多检验器合取不可分

任何把高维多组分状态 $x \in X$ 压缩为低维观测摘要 $r = f(x) \in R$ 的观测或摘要通道，本质上都是一个商映射。如果目标判定规则 $P : X \to \mathrm{Prop}$ 仅依赖于摘要输出，即存在像空间谓词 $h : R \to \mathrm{Prop}$ 满足 $P(x) \iff h(f(x))$（`FactorsThrough`），那么：

1. **纤维不可区分律**（`CaeAxioms.Core.many_to_one_indistinguishable`，`CAE-L0-0010`）：只要存在两个不同状态 $a, b \in X$ 落入同一摘要像点（$f(a) = f(b)$），且目标性质 $T$ 在 $a$ 处为真、在 $b$ 处为假，则**不存在任何经由 $f$ 分解的判定规则**能够与 $T$ 等价。
2. **多检验器合取封闭律**（`CaeAxioms.Core.factorsThrough_indexed_forall`，`CAE-L0-0009`）：即便引入任意指标族 $I$ 上的众多检验器 $\{Q_i\}_{i \in I}$，只要每一个检验器都只读取同一有损摘要 $f(x)$，它们的全体合取 $\forall i \in I,\ Q_i(x)$ 依然严格经由同一个 $f$ 拉回分解。

将两条 `L0` 纯集合定理组合，便在 `L2E` 直接推出**同源有损表征多检验器不可分定理**（`CaeAxioms.Core.same_repr_multi_checker_nonseparable`，`CAE-L2E-0002`）：无论增加多少个互审代理、无论它们在摘要空间上达成多高的一致率，只要全部检验器共享同一个多对一有损摘要通道，它们在纤维冲突点 $(a, b)$ 上就永远无法辨识目标真伪。

在 `CaseWitnesses.lean` 中，`CaeAxioms.Witnesses.scalar_sum_obs_collapses_component_fiber` 以领域中立的二元组加总通道 `additiveObsChannel` 给出了极简见证（`CAE-L2E-0001`）：观测映射为 $f(x_1, x_2) = x_1 + x_2$，目标性质为 $T(x_1, x_2) \equiv (x_1 = 0)$。两个组分截然相反的状态 $x_{\mathrm{pos}} = (0, 1)$ 与 $x_{\mathrm{neg}} = (1, 0)$ 具有完全相同的加总像值 $0 + 1 = 1 + 0 = 1$，因此任何只比对单标量总和的验收标准都必然发生纤维坍缩。恢复可辨识性的唯一路径是超越单一有损加总，直接引入分项联合观测量、原始源码回查或独立内核重放。

## 多辅助通道失配与单因子受控消融归因

在复杂仿真与数据驱动验证流程中，预测输出 $p(u, a)$ 同时依赖核心上位假设 $u$ 与整组辅助通道 $\{A_i\}_{i \in I}$（网格、边界实现、预处理参数、初值配置等）。`HolisticAblationBundle` 刻画了复合有效蕴涵观测相容的整体关系：

$$U(u) \wedge \bigl(\forall i \in I,\ A_i(a)\bigr) \Longrightarrow \mathrm{compatible}\bigl(p(u, a),\, o\bigr)$$

当实测结果出现观测失配（$\neg\,\mathrm{compatible}(p(u, a), o)$）时，由 `L0` 合取逆否律仅能推出合取前提整体不成立（`CaeAxioms.Core.holistic_mismatch_negates_conjunction`），绝不能在多个辅助因子同时变动的情形下把偏差唯一归因于其中某一项。`CaeAxioms.Witnesses.confounded_two_factor_change_blocks_unique_attribution` 以双布尔因子合取预测 $\mathrm{predict}(f_1, f_2) = f_1 \wedge f_2$ 与观测目标 $\mathrm{obs} = \mathrm{true}$ 给出清晰反例（`CAE-L2E-0004`）：仅关闭因子一（`false, true`）与仅关闭因子二（`true, false`）产生完全相同的失配输出 `false`，单凭总失配完全无法区分故障来源。

相反，只要通过严格实验设计锁定核心假设成立 $U(u)$，并经独立检验确认除第 $k$ 通道外其余全部辅助通道保持有效（$\forall i \neq k,\ A_i(a)$），观测失配才由 `CaeAxioms.Core.single_factor_ablation_isolates_fault` 严格单因子归因于第 $k$ 通道失效（$\neg A_k(a)$，`CAE-L2E-0003`）。

## 标定确认分离、比较参照基线佯谬与载体勘误

公平的实验确认还必须守住三条边界：

1. **标定集与确认集严格不相交**：`CalibrationValidationSeparation` 要求非空标定集与非空确认集满足 `Disjoint`，使任何落入独立确认集的样本必然不在标定集内（`CaeAxioms.Core.validation_sample_not_in_calibration`），并与 `L0` 超域外推反例 `CaeAxioms.Core.forall_domain_overreach_counterexample` 联动，阻断归一化统计泄漏与受限标定工况的域外过度推广（`CAE-L2E-0005`）。
2. **显式锁定比较参照基线以消解代理方法表观佯谬**：同一代理求解方法在论文评审中常同时遭遇两条看似矛盾的评价——“精度优于强形式残差代理”与“误差永远无法低于同网格精确变分求解器”（`CAE-L2E-0006`）。联合 `L1` 正交补误差下界（`CaeAxioms.Core.subspace_approx_not_below_best_bound`、`CaeAxioms.Witnesses.span_sampling_trapped_in_subspace_orthogonal_complement`）与 `L2E` 强基线达标覆盖准则（`CaeAxioms.Core.symmetric_baseline_preserves_qualification`），沿消解轴 `baseline_reference` 拆开即可看清：前者相对弱对照成立，后者相对离散空间精确极小元成立，两者锁定不同基线参照系，毫无逻辑冲突。
3. **表格分母与量纲混写归入载体勘误**：评测汇总表中出现样本分母不一致或有量纲与无量纲记号混写时，须依据 `CaeAxioms.Core.carrier_erratum_not_refutes_target` 先作为 `carrier_erratum` 完成换算勘误，再在统一量纲与统计基准下重新评估算法优劣（`CAE-L2E-0009`）。

## 强基线覆盖与多查询全周期摊销核算

计算效率声明中最常见的偏差，是将新方法与未经预条件或稠密求逆的弱基线对比，或在统计总耗时时遗漏样本生成、离线训练、失败试探与独立验证等非负前期开销（`CAE-L2E-0007`，并叠加 `CaeAxioms.Core.unbridged_decrease_not_error_bound` 阻断仅凭损失下降宣称误差达标）。

`CaeAxioms.Witnesses.weak_baseline_inflates_apparent_speedup_and_breakeven` 用整式参数清晰展示了弱基线虚增与有限查询规模未达摊销平衡的耦合效应：设离线制备开销为 $100$、新方法单次在线查询开销为 $1$、弱基线单次开销为 $12$、高效强基线单次开销为 $2$。在小批量查询规模 $N_{\mathrm{small}} = 10$ 下：
- 相对弱基线，总开销 $100 + 10 \times 1 = 110 \le 120 = 10 \times 12$，看似已经实现加速；
- 相对高效强基线，强基线总开销仅为 $10 \times 2 = 20 < 110$，新方法远未收回离线成本；直至查询规模达到 $N_{\mathrm{large}} = 100$，才有 $100 + 100 \times 1 = 200 \le 200 = 100 \times 2$ 实现摊销平衡。

正面充分判据由 `AmortizedLifecycleCostSpec` 给出（`CAE-L2E-0008`）：在全部查询任务列表均落入强基线达标集合（`queries_in_base`）且离线制备成本列表每一分项与单次在线开销均非负的前提下，只要全周期总开销（离线列表总和加上批量在线查询总和）不超过强基线批量总开销，`CaeAxioms.Core.amortized_lifecycle_cost_bounds` 与 $N$ 次查询摊销定理 `CaeAxioms.Core.amortized_n_query_cost_bounds` 借助 `L1` 有限非负求和支配律严格导出：全部查询均在新方法下达标，且离线总开销、离线列表中的每一项子开销以及批量在线总开销均分别受强基线总开销控制。
