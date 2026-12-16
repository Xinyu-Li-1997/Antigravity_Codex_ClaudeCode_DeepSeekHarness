---
article_id: "CAE-COL-03"
title: "专题三：连通凸域 Jensen 偏差、求积节点采样正性与单元内点振荡下冲"
mechanisms:
  - convexity_and_positivity
layers:
  - L1
concept_cids:
  - h_c444c64c1291
  - h_ca33eae0be39
  - h_032541cd1e90
  - h_967d2a73c18e
  - h_73e37540cc04
  - h_0e69bde901c4
  - h_80d45b438607
  - h_a3fa37753e41
  - h_76b27505b05d
case_ids:
  - CAE-L1-0001
  - CAE-L1-0002
  - CAE-L1-0003
  - CAE-L1-0004
  - CAE-L1-0005
  - CAE-L1-0006
  - CAE-L1-0007
lean_theorems:
  - CaeAxioms.Core.connected_convex_jensen_bound
  - CaeAxioms.Core.sampled_positivity_with_oscillation_bound
  - CaeAxioms.Core.sumList_nonneg
  - CaeAxioms.Core.nonneg_sum_dominates_parts
  - CaeAxioms.Core.nonneg_list_sum_dominates_member
  - CaeAxioms.Core.repeatAdd_nonneg
  - CaeAxioms.Witnesses.disconnected_piecewise_convex_violates_jensen
  - CaeAxioms.Witnesses.lobatto_nodes_positive_interior_negative_witness
  - CaeAxioms.Witnesses.lumped_row_sum_negative_diagonal_witness
verification_status: "KERNEL_VERIFIED"
---

# 专题三：连通凸域 Jensen 偏差、求积节点采样正性与单元内点振荡下冲

高阶数值格式的保正性、保界性与不变域保持，是计算流体力学与偏微分方程离散化中最易滋生隐含跳步的领域之一。从“局部二阶导数非负推出平均状态泛函不增”，到“所有求积节点密度压强严格为正推出单元内部处处为正”，再到“对称正定质量矩阵做行和集中必然保留正定性”，这三类广为流传的直觉判断背后隐藏着同一个几何与序结构盲区：**在离散点集或局部分支上成立的有序不等式，若缺失连通凸域闭合性或连续域振荡余项控制，绝不会自动延拓至连线中点与开内部点**。

## 连通凸域前提与跨分支 Jensen 失效机制

在多态有序值域 `OrderedValueDomain V` 上，凸组合泛函不等式需要定义域 $D$、组合映射 $\mathrm{mix}$、目标泛函 $\phi$ 与加权均值 $\mathrm{avg}$ 同时满足四项约束（`ConnectedConvexSpec`）：定义域对组合封闭（$x, y \in D \implies \mathrm{mix}(x, y) \in D$）、对角归一化（$\mathrm{mix}(x, x) = x$ 且 $\mathrm{avg}(x, x) = \phi(x)$）以及域内组合上界 $\phi(\mathrm{mix}(x, y)) \le \mathrm{avg}(x, y)$。只有四项齐备，`CaeAxioms.Core.connected_convex_jensen_bound` 才保证任意两入域点的凸组合同时留于域内且受均值控制（`CAE-L1-0001`）。

一旦忽略定义域的全局连通凸性，仅检查样本各自所在局部区间满足二阶非负性，Jensen 方向便可能彻底反转。`CaeAxioms.Witnesses.disconnected_piecewise_convex_violates_jensen` 用分段整式函数给出了无除法精确见证（`CAE-L1-0002`）：

$$\phi(x) = \begin{cases} (x + 2)^2, & x \le -1 \\ (x - 2)^2, & x \ge 1 \\ 5, & -1 < x < 1 \end{cases}$$

在左分支 $(-\infty, -1]$ 上，$2\phi(-2) = 0 \le \phi(-3) + \phi(-1) = 2$；在右分支 $[1, +\infty)$ 上，$2\phi(2) = 0 \le \phi(1) + \phi(3) = 2$，两段分支各自严格凸。然而跨分支选取 $x_1 = -2$ 与 $x_2 = 2$，中点 $x_m = 0$ 落入断开间隙，给出 $\phi(-2) + \phi(2) = 0 < 10 = 2\phi(0)$，严格违背凸组合上界。沿消解轴 `connected_convex_domain` 拆解可知，“局部分支皆凸”与“跨分支组合上界失效”并无矛盾，冲突完全源于遗漏了定义域全局连通凸性前提。

## 从有限采样非负到连续内点：振荡余项界与高阶多项式下冲

在节点型高阶间断伽辽金法或谱元法中，代码往往只在 Gauss-Lobatto 求积节点集合 $S \subset K$ 上执行保正限制器或检查物理量符号，并顺理成章地认为整个单元内部均已保正。

形式化结构 `SampledPositivitySpec` 精确刻画了有限采样点集非负能够推导出的最强无越界结论（`CaeAxioms.Core.sampled_positivity_with_oscillation_bound`，`CAE-L1-0003`）：若 $S \subseteq K$、对一切 $s \in S$ 有 $0 \le f(s)$，且对任意内点 $x \in K$ 存在采样点 $s \in S$ 满足振荡控制 $f(s) \le f(x) + r$，则仅能推出 $0 \le f(x) + r$——也就是说，**有限节点非负至多把开内部点的负下冲幅度限制在振荡余项 $r$ 以内，除非能另行证明连续多项式满足凸包性质或显式控制 $r$，否则不能推出逐点 $0 \le f(x)$**。

若跳过振荡余项控制，高阶多项式在节点与内点之间完全可以呈现截然相反的符号（`CAE-L1-0004`、`CAE-L1-0006`）。`CaeAxioms.Witnesses.lobatto_nodes_positive_interior_negative_witness` 构造了分母 $280$ 整式缩放后的四次多项式：

$$P(t) = 48 t^4 - 171 t^2 + 112$$

在三个对称求积节点 $t \in \{-2, 0, 2\}$ 上，取值分别为 $P(-2) = 196 > 0$、$P(0) = 112 > 0$ 与 $P(2) = 196 > 0$，节点全正；但在两个开内部点 $t = \pm 1$ 上，$P(-1) = P(1) = -11 < 0$，出现严格负值下冲。将“求积节点采样集非负”与“连续多项式在开区间上逐点非负”沿消解轴 `sampling_vs_continuum` 区分开后，即可明确解释高阶格式为何在节点保正后仍会在内点出现非物理负压或开方失败。

## 一致正定矩阵行和集中的负对角元反例

类似的离散陷阱也出现在高阶有限元的质量集中化处理中。对对称正定一致质量矩阵 $M$，工程师常将每行非对角元素累加到主对角线上以换取显式时间推进的对角求逆，却默认集中后的对角矩阵依然正定。

`CaeAxioms.Witnesses.lumped_row_sum_negative_diagonal_witness` 构造了 $3 \times 3$ 对称矩阵

$$M = \begin{pmatrix} 5 & -6 & 0 \\ -6 & 19 & -6 \\ 0 & -6 & 5 \end{pmatrix}$$

通过显式平方和分解

$$x^T M x = (2x - 3y)^2 + (2z - 3y)^2 + (x^2 + y^2 + z^2)$$

在 Lean 4.36.0 内核中对所有非零整数向量 $(x, y, z) \neq (0, 0, 0)$ 严格证明了 $x^T M x > 0$（严格满足对称正定性）。然而计算该矩阵的第一行和与第三行和，立刻得到 $5 + (-6) + 0 = -1 < 0$ 与 $0 + (-6) + 5 = -1 < 0$（`CAE-L1-0005`）。行和集中等价于用全 $1$ 向量对每行做配对，只要矩阵存在绝对值超过主对角元的负非对角项（常见于高阶拉格朗日基或非单纯形单元），对称正定性本身并不足以阻止集中后出现负质量元。

## 有限非负求和的支配律与下游复用

本专题的最后一块多态基座是 `OrderedValueDomain V` 上的有限非负列表求和支配律：`CaeAxioms.Core.sumList_nonneg`、`CaeAxioms.Core.nonneg_sum_dominates_parts`、`CaeAxioms.Core.nonneg_list_sum_dominates_member` 以及重复累加非负引理 `CaeAxioms.Core.repeatAdd_nonneg`（`CAE-L1-0007`）。它们表明：只要列表中每一分项均非负，总和便同时支配其中任意单项；再结合有序值域偏序反对称性（`le_antisymm`），即得总和归零当且仅当列表内每一分项皆为零元。

这条极简有序代数引理在下游两翼均发挥核心作用：在 `L2H` 分支（专题六），它把逐点半正定耗散输运假设提升为有限节点积分总耗散的非负支配定理；在 `L2E` 分支（专题七），它支撑起“全部离线制备列表项与在线查询开销总和受强基线总成本控制时，各项隐藏开销均不得超限”的严格全周期成本核算。
