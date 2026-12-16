---
article_id: "CAE-COL-02"
title: "专题二：反对称代数对消、子空间残差正交与分片边界跳跃恒等式"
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
  - CaeAxioms.Core.subspace_orthog_sum_zero
  - CaeAxioms.Core.constant_mode_yields_conservation
  - CaeAxioms.Core.piecewise_telescoping_jump_identity
  - CaeAxioms.Core.piecewise_pairing_equals_outer_when_zero_jump
  - CaeAxioms.Core.piecewise_pairing_equals_outer_iff_zero_jump
  - CaeAxioms.Witnesses.missing_constant_mode_breaks_balance_despite_flux_cancel
  - CaeAxioms.Witnesses.piecewise_discontinuous_omits_interior_jump_error
verification_status: "KERNEL_VERIFIED"
---

# 专题二：反对称代数对消、子空间残差正交与分片边界跳跃恒等式

在有限体积法、有限元法、谱元法与间断伽辽金法的离散格式分析中，“守恒性”是出现频率最高、也最容易混杂跨层前提的术语。工程实践中反复上演两类截然相反却同源的困惑：一方面，某个多单元离散格式在所有内部共享面上严格满足单值反对称通量配对，全局总量汇总却依然出现漂移；另一方面，在分片多项式空间上推导弱形式能量恒等式时，套用连续分部积分公式消去内界面项后，计算结果与真实积分产生系统偏差。

这两类现象都不涉及任何连续介质物理守恒律。它们共同归属于第 1 层（`L1`）的**母线 B**：建立在可消去交换加法群与检验子空间加性残差正交配对（`SubspaceResidualPairing`）之上的纯代数与离散结构律。

## 交换加法群反对称对消的适用边界

设 $(G, +, 0, -)$ 为任意可消去交换加法群（`AdditiveCancelGroup G`）。对任意两个主体项 $a_1, a_2 \in G$ 与内部交换项 $f \in G$，仅凭结合律、交换律与加法逆元公理即得纯代数恒等式：

$$(a_1 + f) + (a_2 + (-f)) = a_1 + a_2$$

推广到任意有限成对接触列表，只要交换函数满足反对称性 $\phi(j, i) = -\phi(i, j)$，逐对叠加的净内部交换贡献恒等于群零元（`CaeAxioms.Core.antisymmetric_pair_sum_cancels` 与 `CaeAxioms.Core.antisym_contact_exchange_cancels`，`CAE-L1-0008`）。

这一纯群论结论的适用边界十分明确：**它仅在所有单元以完全一致的单位权重相加时保证内部反对称项精确抵消**。一旦组装过程并非等权直接求和，反对称通量自身便不再自动蕴涵全局平衡。

## 从 `SubspaceResidualPairing` 到常数检验模态：消解“通量对消却不守恒”佯谬

加权残差离散的真正代数载体是检验子空间上的加性残差配对母结构 `SubspaceResidualPairing`：给定检验子空间 $V_h \subseteq V$、空间加法 $+$ 与加性配对映射 $R : V \to G$（满足 $R(u + v) = R(u) + R(v)$），离散方程要求残差对检验空间全体元素正交，即 $\forall v \in V_h,\ R(v) = 0$。由加性直接导出母定理 `CaeAxioms.Core.subspace_orthog_sum_zero`：检验空间内任意两模态之和仍落在残差配对的零核中。

在此母结构之上，离散全局守恒由两条独立条件共同闭合（`ConstantModeConservationSpec`）：其一，常值指示模态 $\mathbf{1}$ 必须属于检验子空间（$\mathbf{1} \in V_h$）；其二，以 $\mathbf{1}$ 检验所得配对值 $R(\mathbf{1})$ 恰好对应系统的总体净平衡量 `netBalance`。两条件齐备时，`CaeAxioms.Core.constant_mode_yields_conservation` 一步推出 `netBalance = 0`（`CAE-L1-0010`）。

现在即可彻底拆解“界面通量逐对抵消却全局不守恒”的表观佯谬（`CAE-L1-0011`）。当采用强加边界约束的连续子空间或非等权降阶投影基时，常数模态 $\mathbf{1}$ 可能被排斥在检验子空间 $V_h$ 之外。`CaeAxioms.Witnesses.missing_constant_mode_breaks_balance_despite_flux_cancel` 给出了最简二维离散残差见证：
- 两个单元的净残差分别为 $r_1 = 1,\ r_2 = 1$，共享界面通量取反对称值 $f = 3$ 与 $-3$，精确满足 $f + (-f) = 0$；
- 检验子空间被限定为 $V_h = \{(v_1, v_2) \in \mathbb{Z}^2 \mid v_1 + v_2 = 0\}$，故对所有 $v \in V_h$ 均严格满足加权正交 $v_1 r_1 + v_2 r_2 = v_1 + v_2 = 0$；
- 然而常数向量 $(1, 1) \notin V_h$，将其代入净平衡汇总得到 $1 \cdot r_1 + 1 \cdot r_2 = 2 \neq 0$。

沿消解轴 `test_space_constant_mode` 拆解可见：界面单值反对称只负责把 $R(\mathbf{1})$ 化简为外边界净平衡，而检验空间包含常数模态才负责把 $R(\mathbf{1})$ 压为零元。在降阶建模或伽辽金投影中，若要恢复守恒，必须把局部常数模态显式并入检验子空间，而不能只检查界面通量是否反号。

同样建立在平坦线性空间上的还有幂等线性投影零空间保持律（`IdempotentLinearProj`）：只有同时满足线性可加性与幂等性 $P(P(v)) = P(v)$，叠加任意零空间分量 $w$（$P(w) = 0$）时才有 $P(u + w) = P(u)$ 与 $P(P(u) + w) = P(u)$（`CaeAxioms.Core.idempotent_proj_preserves_component`、`CaeAxioms.Core.idempotent_proj_fixes_image_with_kernel_perturbation`，`CAE-L1-0009`）。对非线性限制器或弯曲流形截断算子不得沿用这一线性子空间结论。

## 由单光滑片边界差导出分片跳跃充要恒等式

在间断有限元与非协调网格分析中，分片边界跳跃项源自**每个光滑子单元自身满足的边界差公式**经交换加法群代数重排后的自然结果，无需作为孤立假设另行预设。

考虑 `PiecewiseJumpPairingSpec`：抽象点集区域被剖分为互不相交的两块子区域 $K_1, K_2$（`disjoint_subs`，各含见证点 $p_1 \in K_1,\ p_2 \in K_2$）。结构体**不预设任何跨单元跳跃公式**，只假定在各自光滑的单个子单元内部成立牛顿—莱布尼茨型边界差关系：

$$I(K_1) = u_R(p_1) - u_L(p_1), \qquad I(K_2) = u_R(p_2) - u_L(p_2)$$

将两式相加并在任意可消去交换加法群 $(G, +, 0, -)$ 中执行结合律与交换律四项重排（`group_four_rearrange`），`CaeAxioms.Core.piecewise_telescoping_jump_identity` 无需任何额外假设即严格导出 $p_1 \neq p_2$ 以及分片伸缩恒等式：

$$I(K_1) + I(K_2) = \underbrace{\bigl(u_R(p_2) - u_L(p_1)\bigr)}_{\text{外边界净迹差 } \mathcal{B}_{\mathrm{outer}}} + \underbrace{\bigl(u_R(p_1) - u_L(p_2)\bigr)}_{\text{内界面间断跳跃 } \mathcal{J}_{\mathrm{inner}}}$$

紧接着通过群消去律立得充要判据（`CaeAxioms.Core.piecewise_pairing_equals_outer_when_zero_jump` 与 `CaeAxioms.Core.piecewise_pairing_equals_outer_iff_zero_jump`）：分片积分之和精确化简为外边界净迹差，**当且仅当**内界面跳跃项为零元（即左右迹跨面连续 $u_R(p_1) = u_L(p_2)$）。

在 `CaseWitnesses.lean` 中，`CaeAxioms.Witnesses.piecewise_discontinuous_omits_interior_jump_error` 直接用两单元分片常值阶梯函数实例化 `PiecewiseJumpPairingSpec`（`CAE-L1-0012`）：左单元 $K_1$ 取常值 $1$、右单元 $K_2$ 取常值 $4$，两光滑单元内部导数积分各为 $1 - 1 = 0$ 与 $4 - 4 = 0$（总和 $0$）；而外边界净迹差为 $4 - 1 = 3$，内界面跳跃为 $1 - 4 = -3 \neq 0$。满足 $0 = 3 + (-3)$，一旦套用连续分部积分公式漏计内界面跳跃项 $-3$，便立刻产生 $0 \neq 3$ 的系统性截断误差。

## 离散格式审校中的分层界限

本专题导出的三条核心定理（反对称对消、常数模态守恒、分片跳跃充要恒等式）均纯属 `L1` 代数与离散结构性质。审校数值格式时应当把两件事彻底拆开：在 `L1` 层核查检验空间是否覆盖常数模态、分片弱形式是否保留全部内界面跳跃项、投影算子是否满足线性可加性；而在将此类恒等式赋以质量、动量或能量物理意义时，则转入第 2H 层显式登记不交剖分控制体广延量可加平衡假设（见专题六），严禁把纯群论恒等式表述为无假设的物理守恒证明。
