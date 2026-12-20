---
article_id: "CAE-COL-02"
title: "专题二：反对称代数对消、子空间残差正交与分片边界跳跃恒等式"
mechanisms:
  - subspace_and_splitting
facets:
  - algebra_operator
  - diff_geom_measure
  - functional_metric_space
  - logic_identifiability
throughlines:
  - error_residual
  - finite_machine
  - knowability
concept_cids:
  - h_237f8bdffb7b
  - h_577956824fcf
  - h_86467109972b
  - h_90f25b3521c9
  - h_698c9a838bb8
  - h_6b5d2ce61a8e
  - h_9f3409eeb62c
  - h_ff37f7224b25
  - h_8ea8ed2415f0
  - h_cd175d15c915
  - h_044f9f617e6f
  - h_2e462ead23a2
  - h_adb9d70ed214
  - h_180975b53707
case_ids:
  - CAE-AX-0023
  - CAE-AX-0024
  - CAE-AX-0025
  - CAE-AX-0026
  - CAE-AX-0027
  - CAE-AX-0099
  - CAE-AX-0142
  - CAE-AX-0144
lean_theorems:
  - CaeAxioms.Core.antisymmetric_pair_sum_cancels
  - CaeAxioms.Core.antisym_contact_exchange_cancels
  - CaeAxioms.Core.idempotent_proj_preserves_component
  - CaeAxioms.Core.idempotent_proj_fixes_image_with_kernel_perturbation
  - CaeAxioms.Core.idempotent_proj_induces_linear_subspace
  - CaeAxioms.Core.idempotent_proj_group_direct_sum
  - CaeAxioms.Core.subspace_orthog_sum_zero
  - CaeAxioms.Core.constant_mode_yields_conservation
  - CaeAxioms.Witnesses.missing_constant_mode_breaks_balance_despite_flux_cancel
  - CaeAxioms.Core.piecewise_telescoping_jump_identity
  - CaeAxioms.Core.piecewise_pairing_equals_outer_when_zero_jump
  - CaeAxioms.Core.piecewise_pairing_equals_outer_iff_zero_jump
  - CaeAxioms.Core.zero_on_region_list_sum_zero
  - CaeAxioms.Witnesses.piecewise_discontinuous_omits_interior_jump_error
  - CaeAxioms.Core.constant_mode_zero_not_entails_pointwise_zero
  - CaeAxioms.Witnesses.antisymmetric_kernel_mode_zero_integral_nonzero_local_witness
  - CaeAxioms.Generated.thm_h_2e462ead23a2
  - CaeAxioms.Core.subdomain_ibp_omitting_shared_interface_jump_mismatch
  - CaeAxioms.Witnesses.subdomain_ibp_omitted_shared_interface_jump_witness
  - CaeAxioms.Core.sbp_grad_neg_div_adjoint_preserves_work
  - CaeAxioms.Generated.thm_h_180975b53707
  - CaeAxioms.Witnesses.nonadjoint_reconstructed_grad_div_spurious_work_vs_sbp_witness
verification_status: "KERNEL_VERIFIED"
---

# 专题二：反对称代数对消、子空间残差正交与分片边界跳跃恒等式

本专题汇编纯数学基础扇区母线 B 的五组纯代数与离散子空间机制。全部结果仅依赖可消去交换加法群与线性检验子空间公理，零引入物理守恒律。上位纯数学扇区多态载体签名见 `template/skills/cae-axioms/references/02-pure-math-and-generalized-nlp.md`。

## 一、交换加法群反对称对消与线性幂等投影

### 1. 形式签名与前提域

- 可消去交换加法群 `AdditiveCancelGroup G`：$(G, +, 0, -)$ 满足结合律、交换律、零元律、逆元律与消去律。
- 反对称成对交换函数 $\phi : I \times I \to G$ 满足 $\phi(j, i) = -\phi(i, j)$。
- 线性幂等投影 `IdempotentLinearProj S V`：在标量域类型 $S$ 与向量空间类型 $V$ 上，映射 $P : V \to V$ 满足线性可加性 $P(u + v) = P(u) + P(v)$、数乘齐次性 $P(c \cdot v) = c \cdot P(v)$ 与幂等性 $P(P(v)) = P(v)$。

### 2. 定理与纵向推导关系

- **反对称偶对与接触列表对消**（`CaeAxioms.Core.antisymmetric_pair_sum_cancels`、`CaeAxioms.Core.antisym_contact_exchange_cancels`，`CAE-AX-0023`）：对任意 $a_1, a_2, f \in G$，$(a_1 + f) + (a_2 + (-f)) = a_1 + a_2$；任意有限反对称接触列表净交换和恒等于 $0 \in G$。该恒等式向下被 `rational_mechanics` 控制体公共界面通量抵消引用（专题六），但前提为全体单元以单位权重求和。
- **幂等投影零空间扰动不变性与诱导直和分解**（`CaeAxioms.Core.idempotent_proj_preserves_component`、`CaeAxioms.Core.idempotent_proj_fixes_image_with_kernel_perturbation`、`CaeAxioms.Core.idempotent_proj_induces_linear_subspace`、`CaeAxioms.Core.idempotent_proj_group_direct_sum`，`CAE-AX-0024`）：若 $P(w) = 0$，则 $P(u + w) = P(u)$ 且 $P(P(u) + w) = P(u)$；任一保零（$P(0) = 0$）的幂等线性投影诱导其不动点像集构成线性子空间 `LinearSubspaceSpec`，并在可消去交换加法群上导出精确直和分解 $v = P(v) + (v - P(v))$ 且 $P(v - P(v)) = 0$。

### 3. 构造性反模型与佯谬坐标分解表

| 案例编号 | 类别 | 失效位置或消解坐标轴 | 核验见证与核心构造 |
| --- | --- | --- | --- |
| `CAE-AX-0023` | `positive` | `—` | 单位权重交换群反对称求和：`CaeAxioms.Core.antisymmetric_pair_sum_cancels`、`CaeAxioms.Core.antisym_contact_exchange_cancels` |
| `CAE-AX-0024` | `positive` | `—` | 平坦线性子空间幂等投影：`CaeAxioms.Core.idempotent_proj_preserves_component`、`CaeAxioms.Core.idempotent_proj_fixes_image_with_kernel_perturbation` |

### 4. 核验判据

- 禁止将 `antisymmetric_pair_sum_cancels` 在非单位加权组装中直接等同于全局平衡。
- 禁止将 `IdempotentLinearProj` 直接套用于非线性斜率限制器或弯曲流形截断算子（弯曲流形边界见专题五）。

## 二、检验子空间加性残差正交与常数模态守恒（母线 B 核心）

### 1. 形式签名与前提域

- `SubspaceResidualPairing V G A`（其中 `A : AdditiveCancelGroup G`）：检验子空间 $V_h \subseteq V$ 对加法封闭，加性残差配对 $R : V \to G$ 满足 $R(u + v) = R(u) + R(v)$ 且 $\forall v \in V_h,\ R(v) = 0$。
- `ConstantModeConservationSpec`：附加两条独立前提——（a）常值指示模态 $\mathbf{1} \in V_h$；（b）$R(\mathbf{1}) = \mathrm{netBalance}$。

### 2. 定理与纵向推导关系

- **检验子空间加性正交闭包**（`CaeAxioms.Core.subspace_orthog_sum_zero`）：$u, v \in V_h \implies R(u + v) = 0$。
- **常数模态入空间导出离散守恒**（`CaeAxioms.Core.constant_mode_yields_conservation`，`CAE-AX-0025`）：当 $\mathbf{1} \in V_h$ 且 $R(\mathbf{1}) = \mathrm{netBalance}$ 同时成立时，导出 $\mathrm{netBalance} = 0$。

### 3. 构造性反模型与佯谬坐标分解表

| 案例编号 | 类别 | 失效位置或消解坐标轴 | 核验见证与核心构造 |
| --- | --- | --- | --- |
| `CAE-AX-0025` | `positive` | `—` | 常数模态覆盖检验子空间：`CaeAxioms.Core.subspace_orthog_sum_zero`、`CaeAxioms.Core.constant_mode_yields_conservation` |
| `CAE-AX-0026` | `paradox` | `test_space_constant_mode` | 检验空间常数模态消解：`CaeAxioms.Core.constant_mode_yields_conservation` 与 `CaeAxioms.Witnesses.missing_constant_mode_breaks_balance_despite_flux_cancel`——取单元残差 $r = (1, 1)$、内部反对称通量 $f = 3$ 与 $-3$（满足 $f + (-f) = 0$）、检验子空间 $V_h = \{(v_1, v_2) \in \mathbb{Z}^2 \mid v_1 + v_2 = 0\}$；$\forall v \in V_h$ 满足 $v_1 r_1 + v_2 r_2 = 0$，但 $(1, 1) \notin V_h$ 且净平衡 $1 \cdot 1 + 1 \cdot 1 = 2 \neq 0$ |

### 4. 核验判据

- 审校离散格式守恒性须同时核验两条独立条款：（1）内界面通量单值反对称，使 $R(\mathbf{1})$ 化简为外边界净平衡；（2）常值模态 $\mathbf{1} \in V_h$。缺项（2）时即使内界面通量精确对消仍不得宣称全局离散守恒。

## 三、单光滑片边界差导出分片跳跃充要恒等式

### 1. 形式签名与前提域

- `PiecewiseJumpPairingSpec Pt G A`（其中 `A : AdditiveCancelGroup G`）：点集区域剖分为互不相交子域 $K_1, K_2$（含见证点 $p_1 \in K_1,\ p_2 \in K_2$），不预设跨单元跳跃公式，仅假定单光滑子域内部边界差关系：

$$I(K_1) = u_R(p_1) - u_L(p_1), \qquad I(K_2) = u_R(p_2) - u_L(p_2)$$

### 2. 定理与纵向推导关系

- **分片伸缩跳跃恒等式**（`CaeAxioms.Core.piecewise_telescoping_jump_identity`）：由 `AdditiveCancelGroup G` 的四项结合交换重排，直接推出 $p_1 \neq p_2$ 及精确恒等式：

$$I(K_1) + I(K_2) = \underbrace{\bigl(u_R(p_2) - u_L(p_1)\bigr)}_{\mathcal{B}_{\mathrm{outer}}} + \underbrace{\bigl(u_R(p_1) - u_L(p_2)\bigr)}_{\mathcal{J}_{\mathrm{inner}}}$$

- **零跳跃充要判据与区域算子零核求和**（`CaeAxioms.Core.piecewise_pairing_equals_outer_when_zero_jump`、`CaeAxioms.Core.piecewise_pairing_equals_outer_iff_zero_jump`、`CaeAxioms.Core.zero_on_region_list_sum_zero`）：$I(K_1) + I(K_2) = \mathcal{B}_{\mathrm{outer}} \iff \mathcal{J}_{\mathrm{inner}} = 0$（即 $u_R(p_1) = u_L(p_2)$）；进一步在 `CaeAxioms.Core.SubdomainSharedInterfaceJumpOmissionSpec` 上由 `CaeAxioms.Core.subdomain_ibp_omitting_shared_interface_jump_mismatch` 证得，对包含内部共享单元界面的子域降阶投影直接套用整域外边界简化式 `naiveReducedSum` 必然偏离真实子域积分和，偏差精确等于被遗漏的内部共享界面跳变配对。在微分几何扇区的抽象点集区域上，若算子逐点落入零核（`ZeroOnRegion`），则区域内任意有限采样点列的算子累加和恒等于零元（纯算子零核引理，无任何学科绑定）。

### 3. 构造性反模型与佯谬坐标分解表

| 案例编号 | 类别 | 失效位置或消解坐标轴 | 核验见证与核心构造 |
| --- | --- | --- | --- |
| `CAE-AX-0027` | `counterexample` | `target_claim` | 漏计内界面跳跃项证伪：`CaeAxioms.Core.piecewise_telescoping_jump_identity`、`CaeAxioms.Core.piecewise_pairing_equals_outer_iff_zero_jump` 与 `CaeAxioms.Witnesses.piecewise_discontinuous_omits_interior_jump_error`——分片常值函数 $K_1$ 取 $1$、$K_2$ 取 $4$；单子域内部差 $I(K_1) = 0,\ I(K_2) = 0$（总和 $0$），外边界迹差 $\mathcal{B}_{\mathrm{outer}} = 4 - 1 = 3$，内界面跳跃 $\mathcal{J}_{\mathrm{inner}} = 1 - 4 = -3 \neq 0$；漏计 $\mathcal{J}_{\mathrm{inner}}$ 直接导出错误等式 $0 = 3$ |
| `CAE-AX-0142` | `fallacy` | `premise_gap` | 子域间断降阶投影遗漏内部共享界面跳变：`CaeAxioms.Core.subdomain_ibp_omitting_shared_interface_jump_mismatch`、`CaeAxioms.Core.piecewise_telescoping_jump_identity`、`CaeAxioms.Core.piecewise_pairing_equals_outer_iff_zero_jump`、`CaeAxioms.Witnesses.subdomain_ibp_omitted_shared_interface_jump_witness`——耦合 `CaeAxioms.Core.SubdomainSharedInterfaceJumpOmissionSpec`，双子域非零积分和 $2 + 3 = 5$、外边界简化式为 $9$、内部共享界面跳变 $-4 \neq 0$，遗漏跳变致简化算子偏离真值 |

### 4. 核验判据

- 分片间断弱形式中仅当显式证得跨面迹连续 $u_R(p_1) = u_L(p_2)$ 时允许消去内界面项；否则必须显式保留全部内界面跳跃配对。
- 将上述纯数学扇区的纯群论恒等式赋予质量、动量或能量物理意义时，须在 `rational_mechanics` 层显式挂载控制体广延量可加平衡假设（见专题六）。

## 四、常数模态全局积分归零与局部反对称核空间残差并存

### 1. 定理与核验边界

- **核空间零均值扰动不可分**（`CaeAxioms.Core.constant_mode_zero_not_entails_pointwise_zero`、`CaeAxioms.Witnesses.antisymmetric_kernel_mode_zero_integral_nonzero_local_witness`，`CAE-AX-0099`）：检验子空间含常数模态仅保证全局加和残差归零，与反对称零均值核空间扰动的配对恒为零，无法分辨此类核空间局部扰动，不得将全局积分平衡等同于局部点态残差受控。

### 2. 构造性反模型与佯谬坐标分解表

| 案例编号 | 类别 | 失效位置或消解坐标轴 | 核验见证与核心构造 |
| --- | --- | --- | --- |
| `CAE-AX-0099` | `counterexample` | `target_claim` | 全局常数模态配对归零与局部非零反对称残差分布同像并存：`CaeAxioms.Core.constant_mode_zero_not_entails_pointwise_zero`、`CaeAxioms.Witnesses.antisymmetric_kernel_mode_zero_integral_nonzero_local_witness`、`CaeAxioms.Generated.thm_h_2e462ead23a2`——常数模态配对归零非蕴涵点态归零定理与两子域相反值 (+3, -3) 零均值反例 |

## 五、分部求和离散梯度与负散度伴随对偶及非伴随重构伪功残差

### 1. 定理与核验边界

- **分部求和离散梯度—负散度伴随保持**（`CaeAxioms.Core.SummationByPartsAdjointSpec`、`CaeAxioms.Core.sbp_grad_neg_div_adjoint_preserves_work`、`CaeAxioms.Generated.thm_h_180975b53707`）：当离散梯度算子 $G$ 与散度算子 $D$ 关于向量配对 $\langle \cdot, \cdot \rangle_V$ 与标量配对 $\langle \cdot, \cdot \rangle_S$ 满足分部求和恒等式 $\langle G p, u \rangle_V + \langle p, D u \rangle_S = B(p, u)$ 时，零边界通量 $B(p, u) = 0$ 直接导出伴随对偶 $\langle G p, u \rangle_V = -\langle p, D u \rangle_S$，并在离散无散场 $D u = 0$ 上严格保证压力梯度做功恒等于零；独立选取不满足分部求和伴随关系的重构模板将产生一阶虚假能量残差。

### 2. 构造性反模型与佯谬坐标分解表

| 案例编号 | 类别 | 失效位置或消解坐标轴 | 核验见证与核心构造 |
| --- | --- | --- | --- |
| `CAE-AX-0144` | `counterexample` | `target_claim` | 独立重构离散梯度与负散度非伴随产生虚假压力做功残差：`CaeAxioms.Core.sbp_grad_neg_div_adjoint_preserves_work`、`CaeAxioms.Generated.thm_h_180975b53707`、`CaeAxioms.Witnesses.nonadjoint_reconstructed_grad_div_spurious_work_vs_sbp_witness`——二节点零边界周期环上分部求和梯度对无散场 $u = (2, 2)$ 与 $p = (1, 5)$ 做功精确为 $0$，而单侧非伴随重构梯度产生 $+8 \neq 0$ 虚假做功残差 |
