---
article_id: "CAE-COL-04"
title: "专题四　算子分裂、不动点与鞍点约束"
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

# 专题四　算子分裂、不动点与鞍点约束

对一个离散时间步，分别检查两个算子的作用次序、它们在平衡态上的取值以及多步迭代中各分量的耦合。三个问题可以由不同的等式决定。

## 交换性与不动点

设 $A$ 为推进算子，$B$ 为步后修正，差值映射 $d$ 满足 $d(x,y)=0\iff x=y$。若 $d(B(Au),A(Bu))\ne0$，则交换计算次序会改变这个状态的结果。若 $Au_*=u_*$，则 $B(Au_*)=Bu_*$。只要 $Bu_*\ne u_*$，原平衡态就不再是复合算子的不动点。后一个判据不要求先证明算子不交换。

`CaeAxioms.Witnesses.post_filter_shifts_fixed_point_with_step_size` 给出了一个标量例子。取 $R(u)=4-u$，$F(w)=w-2$，复合更新为

$$
u^{n+1}=F\bigl(u^n+\Delta t\,R(u^n)\bigr).
$$

原残差在 $u=4$ 处为零。复合更新在步长 $1$、$2$ 下的不动点分别为 $2$、$3$。这是关于平衡位置的计算，未断言迭代从任意初值收敛。

## 平均值的即时保持与多步变化

对两个模态 $(a,b)$，取 $A(a,b)=(a+b,b)$ 和 $B_\alpha(a,b)=(a,(1-\alpha)b)$。滤波保持输入的第一分量。由初值 $(0,2)$ 出发，每步先推进再滤波，有

| 系数 | 第一步后 | 第二步后 |
| --- | --- | --- |
| $\alpha=0$ | $(2,2)$ | $(4,2)$ |
| $\alpha=1$ | $(2,0)$ | $(2,0)$ |

零阶模态的更新式没有显式滤波项，但第二步使用了不同的高阶模态。`CaeAxioms.Witnesses.dg_zeroth_moment_eq_unmodified_yet_trajectory_coupled` 证明这一离散构造可以出现，具体求解器还须回查其模态耦合项。

## 辅助方程残差与原约束

令 $D(u)=u_1+u_2$、$Gp=(p,p)$、$Lp=3p$，修正速度为 $u=u^*-Gp$。加减 $Lp$ 得

$$
Du=(Du^*-Lp)+(Lp-DGp).
$$

取 $u^*=(2,1)$、$p=1$。第一项为零，第二项为 $1$，修正速度 $(1,0)$ 未满足零散度条件。`CaeAxioms.Witnesses.saddle_pressure_residual_zero_not_divergence_free` 给出了这个见证。工程计算应同时报告辅助方程残差、原约束残差和两算子差异，明确边界处理及相应范数。

## 案例核对表

| 案例编号 | 类别 | 判别依据 | 核对要点 |
| --- | --- | --- | --- |
| `CAE-L1-0013` | `positive` | — | 直接检验步后修正在原平衡态上的取值。 |
| `CAE-L1-0014` | `counterexample` | `target_claim` | 比较两个正步长下的复合不动点。 |
| `CAE-L1-0015` | `paradox` | `equation_vs_trajectory` | 区分单步滤波与后续模态耦合。 |
| `CAE-L1-0016` | `counterexample` | `target_claim` | 辅助方程解出后仍须检查原约束。 |

[返回专题索引](00-index-and-methodology.md)
