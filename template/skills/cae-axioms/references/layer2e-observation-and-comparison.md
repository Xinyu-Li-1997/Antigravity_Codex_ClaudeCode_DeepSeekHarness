# L2E　观测、受控比较与累计成本

`L2E` 处理观测保真度、失配归因、独立确认和成本比较。相关声明使用 `L0` 的映射与逻辑以及 `L1` 的代数和误差界。具体模型由课题选择，评测条件不得反向充当模型成立的证明。

## 一、观测信息与状态更新（L2E.1）

设观测映射为 $f:X\to R$。如果每个检验谓词都可写为 $Q_i(x)\iff h_i(f(x))$，则合取仍经由 $f$ 分解。若存在 $a,b$ 使 $f(a)=f(b)$ 而 $T(a)$ 与 $T(b)$ 真值不同，`same_repr_multi_checker_nonseparable` 说明这些检验结果的合取不可能等价于 $T$。`injective_channel_restores_factors_through` 给出一个充分条件，即单射观测允许任意目标谓词经其分解。对指定目标，也可直接核对同像点上的真值是否一致。

自然语言转为推导图时，应对照原文检查 `claimed_premises` 和 `target_step_id`。遗漏原有前提可能放大主张，补入未声明条件则可能弱化主张。`export-packet` 保留待审陈述和指定的原始资料，去除判定结果、证明附件引用和反例探针。共享前须核查 `source_files` 中的每个文件及其授权范围。

`ReadOnlyObservationChannel` 给出状态演化 $E$、观测映射和带输出标志的步进。若每一步都有

$$
\operatorname{state}(\operatorname{stepWithDiag}(b,s))=E(s),
$$

则 `readonly_schedule_trajectory_invariance` 证明等长输出时刻表对应相同终态。`feedback_perturbation_breaks_schedule_invariance_witness` 构造出一种改变终态的写回规则。其他写回规则是否改变结果，应逐项检验。没有这项只读条件时，不能直接沿用只读定理，也不能据此断言结果必然不同。

## 二、复合假设与失配归因（L2E.2）

`HolisticAblationBundle` 的前提是主假设和所有辅助条件同时有效时，预测与观测相容，即

$$
U(u)\land(\forall i,\ A_i(a))\ \Longrightarrow\ \operatorname{compatible}(p(u,a),o).
$$

`holistic_mismatch_negates_conjunction` 从失配推出这组合取不成立。`single_factor_ablation_isolates_fault` 还要求 $U(u)$ 已成立，且对每个 $i\ne k$ 都已确认 $A_i(a)$ 成立，才得到 $\neg A_k(a)$。实验中保持其他设置不变与证明这些设置有效是两项不同的工作。

## 三、独立确认与任务覆盖（L2E.3）

1. `CalibrationValidationSeparation` 要求标定集与确认集非空且不相交。`validation_sample_not_in_calibration` 只核对样本归属。归一化统计量、超参数选择、重复采样和同源分组仍需检查。
2. 比较前固定方法、度量及任务范围。`SymmetricBaselineSpec` 要求基准达标集 $B$ 非空，且 $B\subseteq A$，其中 $A$ 为候选方法的达标集。由此能推出候选方法至少有一个达标任务。若要比较精度高低，还需给出相应的不等式。
3. 对固定逼近空间，优于某个对照点与达到空间内的最优值是两种判断。`subspace_approx_not_below_best_bound` 使用已知下界，不负责证明某个数值程序恰好达到该下界。

## 四、全周期成本和联合结论（L2E.3 至 L2E.4）

`AmortizedLifecycleCostSpec` 要求查询列表 $Q$ 非空，每项都属于 $B$，离线各项成本 $a_i$ 和查询的在线成本 $c(q)$ 非负。设基准成本为 $b(q)$。还需明确检验

$$
C_{\rm off}+\sum_{q\in Q}c(q)\le\sum_{q\in Q}b(q),
\qquad C_{\rm off}=\sum_i a_i.
$$

`amortized_lifecycle_cost_bounds` 据此给出查询达标、离线总成本、在线总成本和每项离线成本的上界。`amortized_n_query_cost_bounds` 处理每次成本固定时的重复加法。相等表示成本持平。测量时列出样本生成、训练、调参、失败重试、确认与推理开销，并统一时间单位和统计分母。

若每项查询还属于确认集，`leakage_free_amortized_qualification` 推出它们不属于标定集。`readonly_heldout_amortized_qualification` 再联合只读观测的终态一致性。三部分分别需要状态演化、样本分组和成本比较的证据。报告中应逐项标明核验范围。
