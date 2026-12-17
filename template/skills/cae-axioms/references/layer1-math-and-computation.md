# L1　代数结构、离散算子与误差估计

本层只使用逻辑、映射和显式给出的数学结构。选择定理时，先核对算子定义域、值域及所需代数性质，再判断结论能否用于具体的离散方程。代码中的整数构造用于展示可满足性或给出反例。词表末项 `L1.Int` 不作为其他概念的依赖。

## 一、声明所需的最小结构

| 子层 | 可用结构 | 适用条件 |
| --- | --- | --- |
| `L1.1` | `OrderedValueDomain`、`AdditiveCancelGroup`、`IntegralDomain`、`OrderedIntegralDomain` | 逐项比较需保序加法，反对称项相消只需交换加法群，由乘积非零推理时核对零元与乘法性质 |
| `L1.2` | 线性子空间、投影、残差配对、组合上界、算子复合、近似加法 | 在抽象状态和代数运算上定义，不引入区域及度量 |
| `L1.3` | `AbstractRegion`、`ZeroOnRegion`、`SampledPositivitySpec`、`PiecewiseJumpPairingSpec`、`ManifoldRetractionSpec` | 明确点集、采样范围、分片关系或约束映射 |
| `L1.4` | `IsMetric`、`SublevelStep`、`CoerciveBridge`、`InverseStability`、`UniformMeshConvergenceSpec` | 说明参考状态、度量和误差控制函数，区分一个网格与网格族 |

`integralDomainToGroup` 从整环取得加法群结构，不需要除法。`sumList_nonneg` 和 `nonneg_list_sum_dominates_member` 分别给出非负分项之和的符号与各分项的上界。`zero_on_region_list_sum_zero` 要求列表中每一点属于给定区域，且算子在该区域逐点取零。有限点列的求和不能直接解释为连续积分。

## 二、检验空间、投影与边界

设 $R$ 为加性残差配对。`SubspaceResidualPairing` 给出检验空间内 $R(v)=0$ 及 $R(u+v)=R(u)+R(v)$。若常数模态 $c$ 可作为检验函数，且 $R(c)$ 等于待核对的净平衡量，则 `constant_mode_yields_conservation` 推出该量为零。单独的内部反对称项相消无法提供这两个条件。

对幂等线性投影 $P$，$Pw=0$ 蕴涵 $P(u+w)=P(Pu+w)=Pu$。`idempotent_proj_group_direct_sum` 给出像与核的分解。正交性另需内积和正交条件。若对每个空间内候选解 $v$，都有 $e(v)\ge e_{\parallel}(v)+b$ 且 $e_{\parallel}(v)\ge0$，则 $b$ 是该空间的误差下界。这个结论不涉及对所有同维空间取最优值。

设片内各有 $I_i=R_i-L_i$，其中 $R_i,L_i$ 为右、左迹。则 $I_1+I_2=(R_2-L_1)+(R_1-L_2)$。`piecewise_pairing_equals_outer_iff_zero_jump` 给出总和等于外边界差的充要条件为 $R_1-L_2=0$。

## 三、凸组合与有限采样

`ConnectedConvexSpec` 要求两点的组合仍在域内、相同输入时组合与上界满足归一化条件，以及给定的二点 Jensen 不等式。`connected_convex_four_point_jensen` 对嵌套的两次组合给出上界。若取实向量空间中的加权平均，应说明权重非负、总和为一及定义域对组合封闭。

采样集 $S\subseteq K$ 上的非负性配合

$$
\forall x\in K,\ \exists s\in S,\quad f(s)\le f(x)+r
$$

给出 $0\le f(x)+r$。仅在节点检查正性仍允许节点间出现负值。另一条充分条件是基函数在整个单元非负且构成单位分解，系数属于同一凸集，此时逐点重构是系数的凸组合。对质量矩阵采用行和集中时单独检查对角元的符号。

## 四、算子复合与约束

- `OperatorCommutatorSpec` 要求差值映射为零当且仅当两状态相同。交换子在某点非零，说明两种复合次序在该点的结果不同。若 $A(u_*)=u_*$，验证复合步保持该点只需核对 $B(u_*)=u_*$。
- 步后算子保持某分量时，下一步仍可能通过其他分量改变它。对鞍点系统，若 $B$ 为线性约束算子，$u=u^*-Gp$，则 $Bu=(Bu^*-\widetilde S p)+(\widetilde S p-BGp)$。应分别检查辅助方程残差和算子差。
- `ManifoldRetractionSpec` 假定切向步后约束值为 $C(u)+DC(u)[d]+\kappa(u,d)$，回缩再减去 $\kappa(u,d)$。若前两项为零，则回缩保持约束。多步结论要求每次都在更新后的状态上验证切向条件。余项的阶、回缩方法及其代价由具体算法说明。

## 五、误差控制和有限精度

$R_h(u_h)=0$、$\|R_h(u_h)\|\le b$、$d(u_h,u_{\rm ref})\le\varepsilon$ 属于不同判断。若参考状态来自另一空间，先给出比较映射。`discrete_error_upper_bound` 从已有的逆稳定估计和残差上界得到 $d\le g(b)$。泛函下降时，`coercive_sublevel_to_error_bound` 还要求在同一域上已知 $e(u)\le g(\phi(u))$ 且 $g$ 单调。

对网格族，用统一增益函数支配各网格增益可得 $e_k\le g(b_k)$。收敛还需上界本身趋于零。若 $b_k=1/(k+1)$ 而 $g_k(r)=(k+1)r$，则上界始终为一。若 $g$ 在零点不连续，即使 $g(0)=0$ 也要检查 $g(b_k)$ 的极限。

`ApproxNonAssocAddSpec` 用结合差检验两种分组。`inexact_arithmetic_perturbed_error_bound` 另要求残差范数不超过观测残差和误差余量之和。近似运算的非结合性不能代替余量估计。迭代停止条件应使用当时可计算的量，独立记录参考解误差和验收容差。
