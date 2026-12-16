---
article_id: "CAE-COL-04"
title: "专题四：非交换算子复合、步后分裂不动点漂移与二维鞍点散度分解"
mechanisms:
  - subspace_and_splitting
layers:
  - L1
concept_cids:
  - h_dcc3e5e874b3
  - h_60c72ed40367
  - h_ca33eae0be39
  - h_ba02082f3044
  - h_b19b40128d1c
  - h_9d6c5e2f204e
case_ids:
  - CAE-L1-0013
  - CAE-L1-0014
  - CAE-L1-0015
  - CAE-L1-0016
lean_theorems:
  - CaeAxioms.Core.nonzero_commutator_breaks_operator_exchange
  - CaeAxioms.Core.post_step_splitting_ejects_fixed_point
  - CaeAxioms.Witnesses.post_filter_shifts_fixed_point_with_step_size
  - CaeAxioms.Witnesses.dg_zeroth_moment_eq_unmodified_yet_trajectory_coupled
  - CaeAxioms.Witnesses.saddle_pressure_residual_zero_not_divergence_free
verification_status: "KERNEL_VERIFIED"
---

# 专题四：非交换算子复合、步后分裂不动点漂移与二维鞍点散度分解

在瞬态偏微分方程时间推进、高阶模态滤波与不可压缩分离式投影算法中，算子分裂几乎无处不在：先推进主步进算子 $A$，再施加步后滤波、限制器或压力投影算子 $B$。然而，只要两个离散算子在复合次序上互不交换（$B \circ A \neq A \circ B$），就会在毫无物理参数介入的第 1 层（`L1`）中同时触发三类高度隐蔽的数值失真：定常平衡态随时间步长漂移、单步零阶方程未改写但多步零阶解轨迹分叉、以及鞍点派生压力方程残差归零但主速度场离散散度仍显著非零。

本专题沿着全库**母线 C**——非交换算子复合交换子余项（`OperatorCommutatorSpec`）——将这三类看似分散的算法难题纳入同一代数推导链条。

## 非交换算子复合母结构与步后分裂不动点偏移

在任意状态空间 $X$ 与可消去交换加法群 $(G, +, 0, -)$ 上，`OperatorCommutatorSpec` 配备两个算子 $A, B : X \to X$ 以及满足同一性的群值状态差映射 $\mathrm{diff} : X \times X \to G$（$\mathrm{diff}(x, y) = 0 \iff x = y$），将两算子在状态 $u$ 处的复合交换子定义为：

$$\mathcal{C}_{B,A}(u) := \mathrm{diff}\bigl(B(A(u)),\, A(B(u))\bigr)$$

母定理 `CaeAxioms.Core.nonzero_commutator_breaks_operator_exchange` 直接确立：只要在某状态 $u$ 处交换子非零（$\mathcal{C}_{B,A}(u) \neq 0$），两算子在该点处的复合次序必然严格不等，即 $B(A(u)) \neq A(B(u))$。

将这一非交换骨架专用于“先主步进、后施加修正”的分裂格式，便得到 `PostStepSplittingSpec`：设 $u^*$ 为主演化算子 $A$ 的精确不动点（$A(u^*) = u^*$）。如果步后算子 $B$ 在 $u^*$ 处不保持恒等，即偏移差值 $\mathrm{diff}(B(u^*), u^*) \neq 0$，则由 $B(A(u^*)) = B(u^*)$ 与同一性公理立即推出（`CaeAxioms.Core.post_step_splitting_ejects_fixed_point`，`CAE-L1-0013`）：

$$B(A(u^*)) \neq u^*$$

原定常解 $u^*$ 被无条件移出了复合算子 $B \circ A$ 的不动点集。更关键的是，当主步进算子依赖时间步长 $\Delta t$（例如 $A_{\Delta t}(u) = u + \Delta t \cdot R(u)$），而步后滤波算子 $B$ 具有与步长无关的固定衰减量时，新复合不动点方程 $B(u + \Delta t \cdot R(u)) = u$ 将把 $\Delta t$ 永久锁进定常解之中。

`CaeAxioms.Witnesses.post_filter_shifts_fixed_point_with_step_size` 给出了无需任何浮点舍入的精确整数见证（`CAE-L1-0014`）：取主残差 $R(u) = 4 - u$（原平衡点 $u^* = 4$）与步后滤波 $F(w) = w - 2$。虽然在 $u^* = 4$ 处原残差精确为零，但施加滤波后：
- 在步长 $\Delta t_1 = 1$ 时，$F(4 + 1 \cdot R(4)) = 2 \neq 4$，复合格式收敛到偏移后的伪定常解 $u_1 = 2$；
- 在步长 $\Delta t_2 = 2$ 时，复合格式收敛到另一伪定常解 $u_2 = 3$。

两个步长得到互异的稳态解 $u_1 = 2 \neq 3 = u_2$，且均偏离真平衡点 $u^* = 4$。这一机制解释了为何许多依赖步后显式滤波的定常算例在改变 CFL 数或时间步长时会出现难以消除的定常解漂移。

## 零阶单步方程形式与多步耦合轨迹的分离

高阶模态方法（如间断伽辽金法与谱方法）中流传着一个经典争论：研究者甲检查单步推进公式，确认滤波器 $F_\alpha$ 仅衰减一阶及更高阶模态，完全不修改零阶均值模态的代数行，遂宣称“滤波绝不影响零阶均值演化”；研究者乙在多步计算后却测得滤波前后的零阶均值轨迹明显分叉（`CAE-L1-0015`）。

若从**单步方程形式**与**多步算子复合轨迹**两个对象加以区分，这组冲突同样在母线 C 下得到直接解释。`CaeAxioms.Witnesses.dg_zeroth_moment_eq_unmodified_yet_trajectory_coupled` 构造了二维模态状态 $s = (s_0, s_1) \in \mathbb{Z}^2$ 上的耦合步进算子与高阶滤波算子：

$$E(s_0, s_1) = (s_0 + s_1,\, s_1), \qquad F_\alpha(s_0, s_1) = (s_0,\, s_1 - \alpha s_1)$$

对任意滤波强度 $\alpha$ 与任意状态 $s$，均有 $(F_\alpha(s))_0 = s_0$——滤波算子对零阶分量的单步作用严格恒等，零阶单步方程确实未含滤波系数 $\alpha$。然而 $F_\alpha$ 与耦合步进 $E$ 互不交换：从初值 $(0, 2)$ 出发执行两步迭代 $(F_\alpha \circ E)^2(0, 2)$：
- 无滤波（$\alpha = 0$）：第 1 步至 $(2, 2)$，第 2 步零阶分量增至 $4$；
- 全滤高阶模态（$\alpha = 1$）：第 1 步步进至 $(2, 2)$ 后被 $F_1$ 截断为 $(2, 0)$，第 2 步零阶分量停留在 $2 \neq 4$。

沿消解轴 `equation_vs_trajectory` 剖开可见：单步方程中零阶行未显式出现 $\alpha$，与多步复合轨迹经高阶模态耦合回传而改变零阶分量，两者同时为真且互不抵触。

## 二维离散鞍点投影的算子分裂偏差分解

分离式压力—速度耦合求解器（如投影法、SIMPLE 与 Rhie-Chow 稳定化格式）中存在另一个高频误区：当派生压力泊松方程的代数残差收敛至零后，便默认修正后的速度场已严格满足离散无散条件（`CAE-L1-0016`）。

在 `CaseWitnesses.lean` 中，`CaeAxioms.Witnesses.saddle_pressure_residual_zero_not_divergence_free` 直接构造二维离散散度算子 $B$、梯度算子 $G$ 与近似压力拉普拉斯算子 $\tilde{S}$，替代缺少算子结构的纯数值示例：

$$B(u_1, u_2) = u_1 + u_2, \qquad G(p) = (p, p), \qquad \tilde{S}(p) = 3p$$

记精确舒尔补算子为 $B G(p) = 2p$，速度修正步为 $u = u^* - G(p)$。对**任意**中间速度 $u^* \in \mathbb{Z}^2$ 与压力 $p \in \mathbb{Z}$，Lean 4.36.0 内核严格证明了恒等算子分解式：

$$B(u) = \underbrace{\bigl(B(u^*) - \tilde{S}(p)\bigr)}_{\text{压力方程残差}} + \underbrace{\bigl(\tilde{S}(p) - B(G(p))\bigr)}_{\text{算子分裂与稳定化偏差}}$$

随后代入具体状态 $u^* = (2, 1)$ 与压力解 $p = 1$：
- 压力方程残差为 $\tilde{S}(1) - B(2, 1) = 3 - 3 = 0$（压力泊松系统精确求解为零残差）；
- 修正后的速度场为 $u = (2 - 1, 1 - 1) = (1, 0)$，其真实离散散度为 $B(1, 0) = 1 \neq 0$。

误差全部来自精确舒尔补 $BG$ 与实际求解的近似拉普拉斯算子 $\tilde{S}$ 之间的算子差 $(\tilde{S} - BG)(1) = 3 - 2 = 1$。因此，在任何分离式鞍点格式中，检验无散性必须直接把修正后的速度场回代原离散散度算子 $B(u)$，并显式核对近似压力算子、边界提升项与分裂偏差是否共同归零，而不能用派生压力方程的线性残差替代主约束检验。
