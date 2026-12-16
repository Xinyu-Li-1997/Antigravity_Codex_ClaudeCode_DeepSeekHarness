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

# 专题二：反对称代数对消、子空间残差正交与分片边界跳跃恒等式

本专题汇编第 1 层（`L1`）母线 B 的三组纯代数与离散子空间机制。全部结果仅依赖可消去交换加法群与线性检验子空间公理，零引入物理守恒律。上位 `L1` 多态载体签名见 `template/skills/cae-axioms/references/layer1-math-and-computation.md`。

## 一、交换加法群反对称对消与线性幂等投影

### 1. 形式签名与前提域

- 可消去交换加法群 `AdditiveCancelGroup G`：$(G, +, 0, -)$ 满足结合律、交换律、零元律、逆元律与消去律。
- 反对称成对交换函数 $\phi : I \times I \to G$ 满足 $\phi(j, i) = -\phi(i, j)$。
- 线性幂等投影 `IdempotentLinearProj V`：映射 $P : V \to V$ 满足线性可加性 $P(u + v) = P(u) + P(v)$ 与幂等性 $P(P(v)) = P(v)$。

### 2. 定理与纵向推导关系

- **反对称偶对与接触列表对消**（`CaeAxioms.Core.antisymmetric_pair_sum_cancels`、`CaeAxioms.Core.antisym_contact_exchange_cancels`，`CAE-L1-0008`）：对任意 $a_1, a_2, f \in G$，$(a_1 + f) + (a_2 + (-f)) = a_1 + a_2$；任意有限反对称接触列表净交换和恒等于 $0 \in G$。该恒等式向下被 `L2H` 控制体公共界面通量抵消引用（专题六），但前提为全体单元以单位权重求和。
- **幂等投影零空间扰动不变性与诱导直和分解**（`CaeAxioms.Core.idempotent_proj_preserves_component`、`CaeAxioms.Core.idempotent_proj_fixes_image_with_kernel_perturbation`、`CaeAxioms.Core.idempotent_proj_induces_linear_subspace`、`CaeAxioms.Core.idempotent_proj_group_direct_sum`，`CAE-L1-0009`）：若 $P(w) = 0$，则 $P(u + w) = P(u)$ 且 $P(P(u) + w) = P(u)$；任一幂等线性投影诱导其像集构成线性子空间 `LinearSubspaceSpec`，并在可消去交换加法群上导出精确直和分解 $v = P(v) + (v - P(v))$ 且 $P(v - P(v)) = 0$。

### 3. 构造性反模型与佯谬坐标分解表

| 案例编号 | 类别 | 失效位置或消解坐标轴 | 核验见证与核心构造 |
| --- | --- | --- | --- |
| `CAE-L1-0008` | `positive` | 单位权重交换群反对称求和 | `CaeAxioms.Core.antisymmetric_pair_sum_cancels`、`CaeAxioms.Core.antisym_contact_exchange_cancels` |
| `CAE-L1-0009` | `positive` | 平坦线性子空间幂等投影 | `CaeAxioms.Core.idempotent_proj_preserves_component`、`CaeAxioms.Core.idempotent_proj_fixes_image_with_kernel_perturbation` |

### 4. 核验判据

- 禁止将 `antisymmetric_pair_sum_cancels` 在非单位加权组装中直接等同于全局平衡。
- 禁止将 `IdempotentLinearProj` 直接套用于非线性斜率限制器或弯曲流形截断算子（弯曲流形边界见专题五）。

## 二、检验子空间加性残差正交与常数模态守恒（母线 B 核心）

### 1. 形式签名与前提域

- `SubspaceResidualPairing V G`：检验子空间 $V_h \subseteq V$ 对加法封闭，加性残差配对 $R : V \to G$ 满足 $R(u + v) = R(u) + R(v)$ 且 $\forall v \in V_h,\ R(v) = 0$。
- `ConstantModeConservationSpec`：附加两条独立前提——（a）常值指示模态 $\mathbf{1} \in V_h$；（b）$R(\mathbf{1}) = \mathrm{netBalance}$。

### 2. 定理与纵向推导关系

- **检验子空间加性正交闭包**（`CaeAxioms.Core.subspace_orthog_sum_zero`）：$u, v \in V_h \implies R(u + v) = 0$。
- **常数模态入空间导出离散守恒**（`CaeAxioms.Core.constant_mode_yields_conservation`，`CAE-L1-0010`）：当 $\mathbf{1} \in V_h$ 且 $R(\mathbf{1}) = \mathrm{netBalance}$ 同时成立时，导出 $\mathrm{netBalance} = 0$。

### 3. 构造性反模型与佯谬坐标分解表

| 案例编号 | 类别 | 失效位置或消解坐标轴 | 核验见证与核心构造 |
| --- | --- | --- | --- |
| `CAE-L1-0010` | `positive` | 常数模态覆盖检验子空间 | `CaeAxioms.Core.constant_mode_yields_conservation` |
| `CAE-L1-0011` | `paradox` | `test_space_constant_mode`（检验空间常数模态） | `CaeAxioms.Witnesses.missing_constant_mode_breaks_balance_despite_flux_cancel`：取单元残差 $r = (1, 1)$、内部反对称通量 $f = 3$ 与 $-3$（满足 $f + (-f) = 0$）、检验子空间 $V_h = \{(v_1, v_2) \in \mathbb{Z}^2 \mid v_1 + v_2 = 0\}$；$\forall v \in V_h$ 满足 $v_1 r_1 + v_2 r_2 = 0$，但 $(1, 1) \notin V_h$ 且净平衡 $1 \cdot 1 + 1 \cdot 1 = 2 \neq 0$ |

### 4. 核验判据

- 审校离散格式守恒性须同时核验两条独立条款：（1）内界面通量单值反对称，使 $R(\mathbf{1})$ 化简为外边界净平衡；（2）常值模态 $\mathbf{1} \in V_h$。缺项（2）时即使内界面通量精确对消仍不得宣称全局离散守恒。

## 三、单光滑片边界差导出分片跳跃充要恒等式

### 1. 形式签名与前提域

- `PiecewiseJumpPairingSpec Pt G`：点集区域剖分为互不相交子域 $K_1, K_2$（含见证点 $p_1 \in K_1,\ p_2 \in K_2$），不预设跨单元跳跃公式，仅假定单光滑子域内部边界差关系：

$$I(K_1) = u_R(p_1) - u_L(p_1), \qquad I(K_2) = u_R(p_2) - u_L(p_2)$$

### 2. 定理与纵向推导关系

- **分片伸缩跳跃恒等式**（`CaeAxioms.Core.piecewise_telescoping_jump_identity`）：由 `AdditiveCancelGroup G` 的四项结合交换重排，直接推出 $p_1 \neq p_2$ 及精确恒等式：

$$I(K_1) + I(K_2) = \underbrace{\bigl(u_R(p_2) - u_L(p_1)\bigr)}_{\mathcal{B}_{\mathrm{outer}}} + \underbrace{\bigl(u_R(p_1) - u_L(p_2)\bigr)}_{\mathcal{J}_{\mathrm{inner}}}$$

- **零跳跃充要判据与区域算子零核求和**（`CaeAxioms.Core.piecewise_pairing_equals_outer_when_zero_jump`、`CaeAxioms.Core.piecewise_pairing_equals_outer_iff_zero_jump`、`CaeAxioms.Core.zero_on_region_list_sum_zero`）：$I(K_1) + I(K_2) = \mathcal{B}_{\mathrm{outer}} \iff \mathcal{J}_{\mathrm{inner}} = 0$（即 $u_R(p_1) = u_L(p_2)$）；进一步在 `L1.3` 抽象点集区域上，若算子逐点落入零核（`ZeroOnRegion`），则区域内任意有限采样点列的算子累加和恒等于零元（纯算子零核引理，无任何学科绑定）。

### 3. 构造性反模型与佯谬坐标分解表

| 案例编号 | 类别 | 失效位置或消解坐标轴 | 核验见证与核心构造 |
| --- | --- | --- | --- |
| `CAE-L1-0012` | `counterexample` | `target_claim`（漏计内界面跳跃项） | `CaeAxioms.Witnesses.piecewise_discontinuous_omits_interior_jump_error`：分片常值函数 $K_1$ 取 $1$、$K_2$ 取 $4$；单子域内部差 $I(K_1) = 0,\ I(K_2) = 0$（总和 $0$），外边界迹差 $\mathcal{B}_{\mathrm{outer}} = 4 - 1 = 3$，内界面跳跃 $\mathcal{J}_{\mathrm{inner}} = 1 - 4 = -3 \neq 0$；漏计 $\mathcal{J}_{\mathrm{inner}}$ 直接导出错误等式 $0 = 3$ |

### 4. 核验判据

- 分片间断弱形式中仅当显式证得跨面迹连续 $u_R(p_1) = u_L(p_2)$ 时允许消去内界面项；否则必须显式保留全部内界面跳跃配对。
- 将上述 `L1` 纯群论恒等式赋予质量、动量或能量物理意义时，须在 `L2H` 层显式挂载控制体广延量可加平衡假设（见专题六）。
