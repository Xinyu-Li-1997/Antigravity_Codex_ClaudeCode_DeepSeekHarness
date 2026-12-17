---
article_id: "CAE-COL-03"
title: "专题三　凸组合、节点正性与行和集中"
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
  - h_60c72ed40367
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
  - CaeAxioms.Core.connected_convex_four_point_jensen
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

# 专题三　凸组合、节点正性与行和集中

有限个节点上的正性可以直接验证。若要把这一性质推广到整个单元，必须给出控制节点之间函数值的依据。下面的四次多项式可用于检查一条具体的保正声明。

## 求积节点与单元内点

令 $K=[-2,2]$，采样集为 $S=\{-2,0,2\}$，取

$$
P(t)=48t^4-171t^2+112.
$$

| 位置 $t$ | $-2$ | $-1$ | $0$ | $1$ | $2$ |
| --- | ---: | ---: | ---: | ---: | ---: |
| $P(t)$ | 196 | −11 | 112 | −11 | 196 |
| 所属集合 | 节点 | 非采样内点 | 节点 | 非采样内点 | 节点 |

`CaeAxioms.Witnesses.lobatto_nodes_positive_interior_negative_witness` 在整数上核验了这五个位置的符号。要否定整个实区间上的正性，给出 $t=1$ 的负值已经足够。该反例不涉及求积公式的代数精度，也不否定只要求节点正性的格式。

若另有 $r$ 使得每个 $x\in K$ 都能找到 $s\in S$ 满足 $0\le f(s)\le f(x)+r$，则 $f(x)+r\ge0$。对实值函数，这仅给出 $f(x)\ge-r$。需要严格正性时，还须证明正的下界。相应定理为 `CaeAxioms.Core.sampled_positivity_with_oscillation_bound`。

## 凸组合需要共同的适用域

在通常的实向量空间中，若 $x,y$ 处于同一凸域，$\phi$ 在该域凸，$0\le\lambda\le1$，则

$$
\phi(\lambda x+(1-\lambda)y)\le\lambda\phi(x)+(1-\lambda)\phi(y).
$$

`ConnectedConvexSpec` 把组合运算、域的封闭性和二点不等式显式列为前提。四点版本对两组组合的结果再应用二点不等式。选用实际权重时，还需给出组合运算和上界与这些权重的对应关系。

考虑两个分支 $t\le-1$ 与 $t\ge1$，分别取 $(t+2)^2$ 和 $(t-2)^2$，在中点 $0$ 令函数值为 $5$。两个分支各自的局部二阶差分非负，但 $-2$ 和 $2$ 处函数值均为零，跨分支中点违反上述不等式。

## 正定性与行和集中

对称矩阵

$$
M=\begin{pmatrix}5&-6&0\\-6&19&-6\\0&-6&5\end{pmatrix}
$$

的二次型为 $(2x-3y)^2+(2z-3y)^2+x^2+y^2+z^2$。对任意非零实向量均为正，但行和依次为 $-1,7,-1$。`CaeAxioms.Witnesses.lumped_row_sum_negative_diagonal_witness` 核验整数向量情形及两行的负行和。实数结论由同一平方和恒等式直接得到。

采用行和集中时应检验实际矩阵的行和。非负分项之和可以控制每个分项，含负项的行不能直接套用这一结论。

## 案例核对表

| 案例编号 | 类别 | 判别依据 | 核对要点 |
| --- | --- | --- | --- |
| `CAE-L1-0001` | `positive` | — | 检查组合封闭性和共同成立的二点不等式。 |
| `CAE-L1-0002` | `paradox` | `connected_convex_domain` | 两个分支内的凸性不能约束跨分支中点。 |
| `CAE-L1-0003` | `positive` | — | 注明从采样值推出的下界及振荡余量。 |
| `CAE-L1-0004` | `paradox` | `sampling_vs_continuum` | 区分采样集上的正性和整个单元上的正性。 |
| `CAE-L1-0005` | `counterexample` | `target_claim` | 集中后的第一、三行对角元为 $-1$。 |
| `CAE-L1-0006` | `fallacy` | `premise_gap` | 补充组合表示或振荡估计的适用条件。 |
| `CAE-L1-0007` | `positive` | — | 分项均非负时，总和上界逐项成立。 |

[返回专题索引](00-index-and-methodology.md)
