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
  - h_8065ca426096
  - h_3f15c948611b
  - h_70e08e69d85d
  - h_d41dfbfda2a6
  - h_7dbd2ac17902
  - h_35adf4d3a941
  - h_3307b2d82628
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
  - CAE-L2E-0010
  - CAE-L2E-0011
lean_theorems:
  - CaeAxioms.Core.forall_domain_overreach_counterexample
  - CaeAxioms.Core.factorsThrough_indexed_forall
  - CaeAxioms.Core.many_to_one_indistinguishable
  - CaeAxioms.Core.subspace_approx_not_below_best_bound
  - CaeAxioms.Core.same_repr_multi_checker_nonseparable
  - CaeAxioms.Core.injective_channel_restores_factors_through
  - CaeAxioms.Core.readonly_schedule_trajectory_invariance
  - CaeAxioms.Core.feedback_perturbation_breaks_schedule_invariance_witness
  - CaeAxioms.Core.holistic_mismatch_negates_conjunction
  - CaeAxioms.Core.single_factor_ablation_isolates_fault
  - CaeAxioms.Core.validation_sample_not_in_calibration
  - CaeAxioms.Core.symmetric_baseline_preserves_qualification
  - CaeAxioms.Core.amortized_lifecycle_cost_bounds
  - CaeAxioms.Core.amortized_n_query_cost_bounds
  - CaeAxioms.Core.leakage_free_amortized_qualification
  - CaeAxioms.Core.readonly_heldout_amortized_qualification
  - CaeAxioms.Core.carrier_erratum_not_refutes_target
  - CaeAxioms.Core.unbridged_decrease_not_error_bound
  - CaeAxioms.Witnesses.scalar_sum_obs_collapses_component_fiber
  - CaeAxioms.Witnesses.confounded_two_factor_change_blocks_unique_attribution
  - CaeAxioms.Witnesses.span_sampling_trapped_in_subspace_orthogonal_complement
  - CaeAxioms.Witnesses.weak_baseline_inflates_apparent_speedup_and_breakeven
verification_status: "KERNEL_VERIFIED"
---

# 专题七：商映射同像不可区分、多因子受控消融、强基线覆盖与多查询摊销

本专题汇编第 2E 层（`L2E`）四组领域中立的观测辨识、实验归因与计算成本评估机制。本分支与 `L2H` 物理假设严格正交隔离，直接依赖 `L0` 商映射拉回与合取逆否律、以及 `L1` 非负求和支配律与子空间正交补下界。上位 `L2E` 规则定义见 `template/skills/cae-axioms/references/layer2e-observation-and-comparison.md`。

## 一、商映射拉回分解与同源有损表征多检验器不可分

### 1. 形式签名与前提域

- 高维状态空间 $X$、低维摘要空间 $R$、有损商映射 $f : X \to R$。
- 谓词拉回分解 `FactorsThrough f P`：$\exists h : R \to \mathrm{Prop},\ \forall x \in X,\ P(x) \iff h(f(x))$。
- 指标族多检验器 $\{Q_i\}_{i \in I}$，其中每个 $Q_i$ 均满足 `FactorsThrough f Q_i`。

### 2. 定理与纵向推导关系

- **多检验器合取拉回封闭**（`CaeAxioms.Core.factorsThrough_indexed_forall`，`CAE-L0-0009`）：若 $\forall i \in I,\ \mathrm{FactorsThrough}(f, Q_i)$，则全称合取 $\forall i \in I,\ Q_i(x)$ 仍严格满足 `FactorsThrough f`。
- **纤维冲突不可区分**（`CaeAxioms.Core.many_to_one_indistinguishable`，`CAE-L0-0010`）：若存在 $a, b \in X$ 使 $f(a) = f(b)$ 且 $T(a) \wedge \neg T(b)$，则不存在任何满足 `FactorsThrough f P` 的规则 $P$ 与 $T$ 等价。
- **同源表征多检验器不可分、单射通道恢复与只读观测零回灌**（`CaeAxioms.Core.same_repr_multi_checker_nonseparable`，`CAE-L2E-0002`；`CaeAxioms.Core.injective_channel_restores_factors_through`；`CaeAxioms.Core.readonly_schedule_trajectory_invariance`、`CaeAxioms.Core.feedback_perturbation_breaks_schedule_invariance_witness`，`CAE-L2E-0011`）：组合前两条 `L0` 定理立得，共享同一有损摘要 $f$ 的任意数量检验器在冲突点 $(a, b)$ 上无法辨识 $T$；反之，当通道映射 $f$ 为单射时，`injective_channel_restores_factors_through` 零选择公理地构造给出任意目标谓词 $T$ 经由 $f$ 的因式分解。进一步对只读观测旁路 `ReadOnlyObservationChannel`，零状态写回保证任意诊断输出时刻表下的终态严格等于同等步数纯演化；反之若将诊断或重映输出写回演化状态，同等步数下不同诊断频次表必然产生轨迹分叉（$2 \neq 0$）。

### 3. 构造性反模型与佯谬坐标分解表

| 案例编号 | 类别 | 失效位置或消解坐标轴 | 核验见证与核心构造 |
| --- | --- | --- | --- |
| `CAE-L0-0009` | `positive` | 索引族检验器合取拉回封闭 | `CaeAxioms.Core.factorsThrough_indexed_forall` |
| `CAE-L0-0010` | `positive` | 商映射同像纤维不可区分 | `CaeAxioms.Core.many_to_one_indistinguishable` |
| `CAE-L2E-0001` | `counterexample` | `target_claim`（标量加总观测纤维坍缩） | `CaeAxioms.Witnesses.scalar_sum_obs_collapses_component_fiber`：取加总通道 $f(x_1, x_2) = x_1 + x_2$、目标 $T(x_1, x_2) \equiv (x_1 = 0)$；$x_{\mathrm{pos}} = (0, 1)$ 与 $x_{\mathrm{neg}} = (1, 0)$ 同像 $f = 1$ 而目标真值相反 |
| `CAE-L2E-0002` | `positive` | 共享有损表征多代理不可分 | `CaeAxioms.Core.same_repr_multi_checker_nonseparable` |

### 4. 核验判据

- 独立复核通道必须脱离原摘要映射 $f$（例如调用 `export-packet` 交付原文与正式 IR 供净室重译，或回查原始源码与多分量联合观测）；禁止以同源摘要下的多代理一致率替代独立核验。

## 二、多辅助通道观测失配与单因子受控消融

### 1. 形式签名与前提域

- `HolisticAblationBundle`：核心上位假设 $U(u)$ 与辅助通道族 $\{A_i(a)\}_{i \in I}$ 共同蕴涵观测相容性：

$$U(u) \wedge \bigl(\forall i \in I,\ A_i(a)\bigr) \Longrightarrow \mathrm{compatible}\bigl(p(u, a),\, o\bigr)$$

### 2. 定理与纵向推导关系

- **整体失配仅否定合取前提**（`CaeAxioms.Core.holistic_mismatch_negates_conjunction`）：由 $\neg\,\mathrm{compatible}(p(u, a), o)$ 仅推出 $\neg(U(u) \wedge \forall i,\, A_i(a))$。
- **单因子受控消融隔离故障**（`CaeAxioms.Core.single_factor_ablation_isolates_fault`，`CAE-L2E-0003`）：仅当显式锁定 $U(u)$ 且经独立确认 $\forall i \neq k,\ A_i(a)$ 时，观测失配严格导出 $\neg A_k(a)$。

### 3. 构造性反模型与佯谬坐标分解表

| 案例编号 | 类别 | 失效位置或消解坐标轴 | 核验见证与核心构造 |
| --- | --- | --- | --- |
| `CAE-L2E-0003` | `positive` | 锁定其余辅助通道实现唯一归因 | `CaeAxioms.Core.single_factor_ablation_isolates_fault`、`CaeAxioms.Core.holistic_mismatch_negates_conjunction` |
| `CAE-L2E-0004` | `counterexample` | `target_claim`（双因子混杂无法唯一归因） | `CaeAxioms.Witnesses.confounded_two_factor_change_blocks_unique_attribution`：合取预测 $\mathrm{predict}(f_1, f_2) = f_1 \wedge f_2$、目标 `true`；状态 $(\mathrm{false}, \mathrm{true})$ 与 $(\mathrm{true}, \mathrm{false})$ 输出相同失配 `false`，无法区分故障因子 |

### 4. 核验判据

- 同时改动两个及以上配置、网格或算法参数时，观测偏差仅可记为合取失配，禁止直接归因于其中单一因子。

## 三、标定确认分离、比较参照基线与表格载体勘误

### 1. 形式签名与前提域

- `CalibrationValidationSeparation`：非空标定集 $D_{\mathrm{cal}}$ 与非空确认集 $D_{\mathrm{val}}$ 满足 `Disjoint`。
- `SymmetricBaselineSpec`：候选方法达标集合覆盖强基线达标集合。

### 2. 定理与纵向推导关系

- **独立确认样本严格不入标定集**（`CaeAxioms.Core.validation_sample_not_in_calibration`，`CAE-L2E-0005`）：$x \in D_{\mathrm{val}} \Longrightarrow x \notin D_{\mathrm{cal}}$；叠加 `L0` `CaeAxioms.Core.forall_domain_overreach_counterexample` 阻断域外无证据推广。
- **对称强基线达标覆盖保持**（`CaeAxioms.Core.symmetric_baseline_preserves_qualification`）：强基线达标工况全部归入候选方法达标集。

### 3. 构造性反模型与佯谬坐标分解表

| 案例编号 | 类别 | 失效位置或消解坐标轴 | 核验见证与核心构造 |
| --- | --- | --- | --- |
| `CAE-L2E-0005` | `positive` | 标定集与确认集严格不相交 | `CaeAxioms.Core.validation_sample_not_in_calibration`、`CaeAxioms.Core.forall_domain_overreach_counterexample` |
| `CAE-L2E-0006` | `paradox` | `baseline_reference`（比较参照基线切换） | 联合 `L1` `CaeAxioms.Core.subspace_approx_not_below_best_bound`、`CaeAxioms.Witnesses.span_sampling_trapped_in_subspace_orthogonal_complement` 与 `CaeAxioms.Core.symmetric_baseline_preserves_qualification`：优于弱代理对照与不可低于同网格精确变分极小元对应不同基线参照，无逻辑冲突 |
| `CAE-L2E-0009` | `carrier_erratum` | 表格分母与量纲记号混写 | 依据 `CaeAxioms.Core.carrier_erratum_not_refutes_target` 先执行量纲与统计分母勘误，再独立评判算法优劣 |

### 4. 核验判据

- 归一化统计量、超参数与网格调优必须完全限定在 $D_{\mathrm{cal}}$ 内；任何精度排名必须显式列出对照基线的离散空间与求解精度。

## 四、强基线覆盖与多查询全周期摊销成本核算

### 1. 形式签名与前提域

- `AmortizedLifecycleCostSpec`：查询任务列表全部落入强基线达标集合（`queries_in_base`），离线制备开销列表各项非负（$0 \le c_{\mathrm{off},i}$），单次在线开销非负（$0 \le c_{\mathrm{on}}$），批量总成本满足：

$$\sum_{i} c_{\mathrm{off},i} + N \cdot c_{\mathrm{on}} \le C_{\mathrm{base}}(N)$$

### 2. 定理与纵向推导关系

- **全周期、$N$ 次查询摊销界与终端只读无泄漏综合达标**（`CaeAxioms.Core.amortized_lifecycle_cost_bounds`、`CaeAxioms.Core.amortized_n_query_cost_bounds`，`CAE-L2E-0008`；`CaeAxioms.Core.leakage_free_amortized_qualification`，`CAE-L2E-0010`；`CaeAxioms.Core.readonly_heldout_amortized_qualification`，`CAE-L2E-0011`）：借助 `L1` 有限非负列表求和支配律，当总成本受强基线批量总开销控制时，离线总开销、离线列表每一分项以及批量在线总开销均分别不超过 $C_{\mathrm{base}}(N)$，且全部查询在候选方法下达标；在 `L2E.4` 联立标定确认严格分离并要求查询全部落入留出确认集 $D_{\mathrm{val}}$ 且观测旁路保持只读零回灌后，同步确立轨迹无污染、零标定泄漏与全周期摊销达标综合判据。

### 3. 构造性反模型与佯谬坐标分解表

| 案例编号 | 类别 | 失效位置或消解坐标轴 | 核验见证与核心构造 |
| --- | --- | --- | --- |
| `CAE-L2E-0007` | `counterexample` | `target_claim`（弱基线虚增加速比与未达平衡规模） | `CaeAxioms.Witnesses.weak_baseline_inflates_apparent_speedup_and_breakeven`：设离线成本 $100$、单次在线成本 $1$、弱基线单次成本 $12$、强基线单次成本 $2$；在 $N_{\mathrm{small}} = 10$ 时 $100 + 10 = 110 \le 120$（相对弱基线似已加速），但强基线仅需 $20 < 110$，直至 $N_{\mathrm{large}} = 100$ 才实现 $200 \le 200$ 摊销平衡；另叠加 `CaeAxioms.Core.unbridged_decrease_not_error_bound` 阻断以损失下降宣称误差达标 |
| `CAE-L2E-0008` | `positive` | 强基线覆盖与非负全周期分项控制 | `CaeAxioms.Core.amortized_lifecycle_cost_bounds`、`CaeAxioms.Core.amortized_n_query_cost_bounds` |
| `CAE-L2E-0010` | `positive` | 无泄漏留出确认与强基线全周期摊销综合达标 | `CaeAxioms.Core.leakage_free_amortized_qualification`：联立 `CalibrationValidationSeparation` 与 `AmortizedLifecycleCostSpec` 一次证得零标定泄漏、强基线覆盖及离线与在线总成本受控（词条 `h_3307b2d82628`） |
| `CAE-L2E-0011` | `positive` | 只读零回灌轨迹不变与反馈写回分叉对比 | `CaeAxioms.Core.readonly_schedule_trajectory_invariance`、`CaeAxioms.Core.feedback_perturbation_breaks_schedule_invariance_witness` 与 `CaeAxioms.Core.readonly_heldout_amortized_qualification`（词条 `h_8065ca426096`） |

### 4. 核验判据

- 效率对比须同时满足三项硬条件：（1）对照基线为同精度等级的强基线；（2）样本生成、训练、试探与验证等非负离线分项全额计入列表；（3）显式报告实际查询次数 $N$ 与摊销平衡阈值 $N^*$。
