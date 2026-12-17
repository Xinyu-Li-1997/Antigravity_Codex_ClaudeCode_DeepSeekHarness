---
article_id: "CAE-COL-05"
title: "专题五　误差界、网格族收敛与约束保持"
mechanisms:
  - manifold_and_convergence
layers:
  - L0
  - L1
concept_cids:
  - h_ae16b9b4284e
  - h_c444c64c1291
  - h_ba5c98464329
  - h_73e37540cc04
  - h_2999452fc5a8
  - h_6f96bc4c9f03
  - h_6ff010e5419c
  - h_0f4549dcc1f2
  - h_bac493295ed3
  - h_d9851288f387
  - h_aa49ac657076
  - h_87e6701b807f
  - h_ad41d51bca74
  - h_aac439b2e87c
  - h_c1b6a50a71a3
  - h_5f6fc7e2512a
  - h_032541cd1e90
  - h_04ea0d47729f
  - h_15d6f73a0e16
  - h_60c72ed40367
  - h_85d8f57c6c97
  - h_ca33eae0be39
  - h_dcc3e5e874b3
case_ids:
  - CAE-L1-0017
  - CAE-L1-0018
  - CAE-L1-0019
  - CAE-L1-0020
  - CAE-L1-0021
  - CAE-L1-0022
  - CAE-L1-0023
  - CAE-L1-0024
  - CAE-L1-0025
  - CAE-L1-0026
  - CAE-L1-0027
lean_theorems:
  - CaeAxioms.Core.exists_forall_implies_forall_exists
  - CaeAxioms.Core.sublevel_step_intro
  - CaeAxioms.Core.coercive_sublevel_to_error_bound
  - CaeAxioms.Core.unbridged_decrease_not_error_bound
  - CaeAxioms.Core.discrete_error_upper_bound
  - CaeAxioms.Core.zero_residual_nonunique_counterexample
  - CaeAxioms.Core.pointwise_not_uniform_quantifier_order
  - CaeAxioms.Core.uniform_mesh_family_error_bound
  - CaeAxioms.Core.uniform_inverse_family_error_bound
  - CaeAxioms.Core.per_mesh_bound_not_uniform_mesh_convergence
  - CaeAxioms.Core.orthog_decomp_induces_approx_lower_bound
  - CaeAxioms.Core.subspace_approx_not_below_best_bound
  - CaeAxioms.Core.tangent_step_drifts_off_curved_manifold
  - CaeAxioms.Core.manifold_retraction_stays_on_manifold
  - CaeAxioms.Core.manifold_retraction_multistep_invariance
  - CaeAxioms.Core.curved_parabola_chord_off_manifold_counterexample
  - CaeAxioms.Core.approx_add_nonzero_gap_breaks_assoc
  - CaeAxioms.Core.inexact_arithmetic_perturbed_error_bound
  - CaeAxioms.Witnesses.span_sampling_trapped_in_subspace_orthogonal_complement
  - CaeAxioms.Witnesses.nonsmooth_limiter_newton_two_cycle_witness
  - CaeAxioms.Witnesses.nonassoc_rounding_breaks_reflection_symmetry
verification_status: "KERNEL_VERIFIED"
---

# 专题五　误差界、网格族收敛与约束保持

迭代日志通常给出泛函值或残差。要据此判断解误差，需标明参考解、误差度量以及把监测量转换为误差界的条件。若还要比较不同网格，必须说明这些条件如何随网格变化。

## 从下降量得到误差上界

设 $u_0,u_1$ 属于同一定义域，且 $\phi(u_1)\le\phi(u_0)$。直接结论是 $u_1$ 属于子水平集 $\{u\mid\phi(u)\le\phi(u_0)\}$。若另有单调不减函数 $g$ 满足 $e(u)\le g(\phi(u))$，才得到

$$
e(u_1)\le g(\phi(u_1))\le g(\phi(u_0)).
$$

要判定给定容差 $\varepsilon$，还需比较上界与 $\varepsilon$。`CaeAxioms.Core.unbridged_decrease_not_error_bound` 给出了下降而误差仍超限的见证。

在固定网格上，若已知 $d(u,u_{\rm ref})\le g(\|r(u)\|)$ 且 $\|r(u)\|\le b$，单调不减性给出 $d(u,u_{\rm ref})\le g(b)$。只知道某个残差等于零时，仍可能存在多个根。证明离散问题唯一性还须说明限制在哪个解集内。

## 逐网格估计与极限

取 $b_k=1/(k+1)$、$g_k(r)=(k+1)r$、$e_k=1$。每个 $k$ 都有 $e_k\le g_k(b_k)$，但 $b_k\to0$ 时误差不变。`CaeAxioms.Core.per_mesh_bound_not_uniform_mesh_convergence` 用自然数交叉相乘核验这一构造。

若各网格的增益都由同一个单调不减函数 $g$ 控制，就能写出 $e_k\le g(b_k)$。要由此证明非负误差趋零，还须有 $g(b_k)\to0$。在实数上，$g(0)=0$ 及零点右连续是一组充分条件。仅有单调不减性和 $g(0)=0$ 仍允许 $g(r)=1$ 对所有 $r>0$ 成立。

量词次序也影响阈值。对关系 $x\le n$，每个自然数 $x$ 都有自己的阈值 $N=x$。给定任何统一阈值 $N$，取 $x=N+1$、$n=N$ 即失败。

## 逼近空间与流形约束

在平面 $z=0$ 内逼近 $(0,0,3)$，平方距离为 $c_1^2+c_2^2+9$。调整两个系数无法消除正交分量。推广到其他空间时，先给出相应分解或独立的下界证明。

设 $C(u)=0$ 且 $DC(u)[d]=0$。在 `ManifoldRetractionSpec` 中，切向步的约束值等于余项 $\kappa(u,d)$。若回缩恰好消除此项，便恢复零约束。`CaeAxioms.Core.manifold_retraction_multistep_invariance` 要求每一步的方向都对当时的回缩状态满足切向条件。它不为任意离散算法构造回缩。

在抛物线 $y=x^2$ 上，$(-1,1)$ 和 $(1,1)$ 的弦中点 $(0,1)$ 离开曲线。另一个独立例子取分段映射 $N(x)=-1$（$x\ge0$）及 $N(x)=1$（$x<0$）。由 $1$ 出发产生二周期。把该现象用于解释某个限制器时，须从实际更新式导出对应映射。

## 近似算术中的误差

把每次加法的结果截断至 $[-4,4]$，记为 $\oplus$。此时 $(3\oplus3)\oplus(-3)=1$，而 $3\oplus(3\oplus(-3))=3$。这是饱和整数加法的见证。针对浮点并行归约，还需给出运算精度和归约顺序。

在已有逆稳定估计下，若真实残差范数不超过观测值与舍入误差界之和，则解误差不超过 $g(r_{\rm obs}+\delta)$。非结合性本身不给出 $\delta$ 的数值。

## 案例核对表

| 案例编号 | 类别 | 判别依据 | 核对要点 |
| --- | --- | --- | --- |
| `CAE-L1-0017` | `positive` | — | 记录步前与步后状态的共同定义域。 |
| `CAE-L1-0018` | `positive` | — | 核查误差上界函数是否单调不减。 |
| `CAE-L1-0019` | `counterexample` | `target_claim` | 下降量不能替代绝对误差。 |
| `CAE-L1-0020` | `positive` | — | 在指定网格和度量下应用逆稳定界。 |
| `CAE-L1-0021` | `counterexample` | `target_claim` | 检验是否存在不同的零残差状态。 |
| `CAE-L1-0022` | `paradox` | `quantifier_order` | 区分逐点阈值与统一阈值。 |
| `CAE-L1-0023` | `counterexample` | `target_claim` | 给出网格加密时增益和残差的共同变化。 |
| `CAE-L1-0024` | `positive` | — | 区分误差与误差平方。 |
| `CAE-L1-0025` | `counterexample` | `target_claim` | 弦中点和二周期分别检验不同前提。 |
| `CAE-L1-0026` | `paradox` | `carrier_exact_vs_float` | 逐次截断与精确求和采用不同运算。 |
| `CAE-L1-0027` | `positive` | — | 分别验证逐步切向条件和残差扰动界。 |

[返回专题索引](00-index-and-methodology.md)
