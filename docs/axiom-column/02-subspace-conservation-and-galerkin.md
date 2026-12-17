---
article_id: "CAE-COL-02"
title: "专题二　界面通量、检验空间与离散守恒"
mechanisms:
  - subspace_and_splitting
layers:
  - L1
concept_cids:
  - h_ba5c98464329
  - h_5c2c486ea9aa
  - h_15d6f73a0e16
  - h_87e6701b807f
  - h_88a928c0a77e
  - h_0e69bde901c4
  - h_f618c81211f9
  - h_ca33eae0be39
  - h_dcc3e5e874b3
  - h_f2c4495344f9
case_ids:
  - CAE-L1-0008
  - CAE-L1-0009
  - CAE-L1-0010
  - CAE-L1-0011
  - CAE-L1-0012
lean_theorems:
  - CaeAxioms.Core.antisymmetric_pair_sum_cancels
  - CaeAxioms.Core.antisym_contact_exchange_cancels
  - CaeAxioms.Core.idempotent_proj_preserves_component
  - CaeAxioms.Core.idempotent_proj_fixes_image_with_kernel_perturbation
  - CaeAxioms.Core.idempotent_proj_induces_linear_subspace
  - CaeAxioms.Core.idempotent_proj_group_direct_sum
  - CaeAxioms.Core.subspace_orthog_sum_zero
  - CaeAxioms.Core.constant_mode_yields_conservation
  - CaeAxioms.Core.piecewise_telescoping_jump_identity
  - CaeAxioms.Core.piecewise_pairing_equals_outer_when_zero_jump
  - CaeAxioms.Core.piecewise_pairing_equals_outer_iff_zero_jump
  - CaeAxioms.Core.zero_on_region_list_sum_zero
  - CaeAxioms.Witnesses.missing_constant_mode_breaks_balance_despite_flux_cancel
  - CaeAxioms.Witnesses.piecewise_discontinuous_omits_interior_jump_error
verification_status: "KERNEL_VERIFIED"
---

# 专题二　界面通量、检验空间与离散守恒

离散守恒需要明确积分区域、检验函数和边界通量。以下三个等式分别约束成对交换量、离散残差和分片迹。核查有限体积或有限元程序时，要找出每个等式在离散方程中的对应项。

## 内界面项的代数抵消

在交换加法群中，设两个单元对同一界面的贡献分别为 $f$ 和 $-f$，其余贡献为 $a_1,a_2$。由结合律、交换律和逆元律，

$$
(a_1+f)+(a_2-f)=a_1+a_2.
$$

`CaeAxioms.Core.antisymmetric_pair_sum_cancels` 只消去了这一对项。`CaeAxioms.Core.antisym_contact_exchange_cancels` 将该结果推广到有限个接触对。若实际程序在两侧分别求值，应逐项核对法向、面积、求积权和时间层。未配对的边界通量及源项仍须计入收支。

## 常数检验函数与区域平衡

设残差配对为 $R(v)$，对检验空间中的每个 $v$ 有 $R(v)=0$。若区域常数检验函数 $v_K$ 属于该空间，且 $R(v_K)$ 正是区域净平衡量，则净平衡量为零。这两个条件分别对应 `ConstantModeConservationSpec` 的 `const_in_test` 和 `const_pair_eq_balance`。`CaeAxioms.Core.constant_mode_yields_conservation` 在这些前提下成立。

取残差向量 $(1,1)$，检验向量满足 $v_1+v_2=0$。所允许的配对全部为零，而常数向量 $(1,1)$ 的配对为 $2$。再取界面通量 $3$ 和 $-3$，它们仍然抵消。这个例子说明了缺少常数模态时的一种失效情形。其他机制仍可能保证守恒。

## 投影与分片迹

线性投影 $P$ 满足 $P^2=P$ 时，若 $Pw=0$，则 $P(u+w)=P(Pu+w)=Pu$。分解 $u=Pu+(u-Pu)$ 的第二项属于核空间。若要据此说明某个数值滤波器保持单元平均值，还须验证该平均值对应的分量在滤波下不变。

记两个分片的左、右迹为 $L_i,R_i$。若片内积分分别等于 $R_i-L_i$，则

$$
(R_1-L_1)+(R_2-L_2)=(R_2-L_1)+(R_1-L_2).
$$

右端第二项是按此处方向定义的内界面跳跃。`CaeAxioms.Core.piecewise_pairing_equals_outer_iff_zero_jump` 给出仅保留外边界差的充要条件。两个常值分片分别取 $1$ 和 $4$ 时，外边界差为 $3$，内跳跃为 $-3$，总和为零。这里使用的是给定片内恒等式，具体离散求积是否满足它还要另行检查。

## 案例核对表

| 案例编号 | 类别 | 判别依据 | 核对要点 |
| --- | --- | --- | --- |
| `CAE-L1-0008` | `positive` | — | 配对项需同量反号，外边界和源项另计。 |
| `CAE-L1-0009` | `positive` | — | 核空间扰动不改变投影像。 |
| `CAE-L1-0010` | `positive` | — | 核对常数模态是否可取及配对是否等于净平衡量。 |
| `CAE-L1-0011` | `paradox` | `test_space_constant_mode` | 局部交换抵消与全局残差正交有不同前提。 |
| `CAE-L1-0012` | `counterexample` | `target_claim` | 在给定的取向下保留内界面迹差。 |

[返回专题索引](00-index-and-methodology.md)
