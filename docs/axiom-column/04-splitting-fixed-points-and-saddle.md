---
article_id: "CAE-COL-04"
title: "专题四：非交换算子复合、步后分裂不动点漂移与二维鞍点散度分解"
mechanisms:
  - subspace_and_splitting
facets:
  - algebra_operator
  - continuous_dae_pde
  - diff_geom_measure
  - logic_identifiability
  - param_manifold_nlp
  - quantum_operator
throughlines:
  - error_residual
  - knowability
concept_cids:
  - h_14b7fbb1f427
  - h_329cac2f3577
  - h_c251c47a294a
  - h_b170913cc7db
  - h_2a05c0307f7b
  - h_e3ba137ca5e5
  - h_242e04334352
  - h_b2e0ca9298cf
case_ids:
  - CAE-AX-0028
  - CAE-AX-0029
  - CAE-AX-0030
  - CAE-AX-0031
  - CAE-AX-0098
lean_theorems:
  - CaeAxioms.Core.nonzero_commutator_breaks_operator_exchange
  - CaeAxioms.Core.post_step_splitting_ejects_fixed_point
  - CaeAxioms.Witnesses.post_filter_shifts_fixed_point_with_step_size
  - CaeAxioms.Witnesses.dg_zeroth_moment_eq_unmodified_yet_trajectory_coupled
  - CaeAxioms.Witnesses.saddle_pressure_residual_zero_not_divergence_free
  - CaeAxioms.Core.equivariant_unique_solution_preserves_symmetry
  - CaeAxioms.Witnesses.equivariant_symmetry_breaking_double_root_witness
  - CaeAxioms.Generated.thm_h_b2e0ca9298cf
verification_status: "KERNEL_VERIFIED"
---

# 专题四：非交换算子复合、步后分裂不动点漂移与二维鞍点散度分解

本专题汇编纯数学基础扇区母线 C 的四组非交换算子分裂与鞍点投影机制。全部结论仅依赖状态空间算子复合与可消去交换加法群公理。上位纯数学扇区多态结构签名见 `template/skills/cae-axioms/references/02-pure-math-and-generalized-nlp.md`。

## 一、非交换算子复合母结构与步后分裂不动点偏移

### 1. 形式签名与前提域

- `OperatorCommutatorSpec X G`：状态空间 $X$、可消去交换加法群 $(G, +, 0, -)$、两个算子 $A, B : X \to X$ 以及满足同一性的群值状态差 $\mathrm{diff} : X \times X \to G$（$\mathrm{diff}(x, y) = 0 \iff x = y$）。交换子定义为：

$$\mathcal{C}_{B,A}(u) := \mathrm{diff}\bigl(B(A(u)),\, A(B(u))\bigr)$$

- `PostStepSplittingSpec`：主演化算子 $A$ 存在不动点 $u^*$（$A(u^*) = u^*$），步后修正算子 $B$ 满足 $\mathrm{diff}(B(u^*), u^*) \neq 0$。

### 2. 定理与纵向推导关系

- **非零交换子阻断复合换序**（`CaeAxioms.Core.nonzero_commutator_breaks_operator_exchange`）：$\mathcal{C}_{B,A}(u) \neq 0 \Longrightarrow B(A(u)) \neq A(B(u))$。
- **步后非恒等算子逐出原不动点**（`CaeAxioms.Core.post_step_splitting_ejects_fixed_point`，`CAE-AX-0028`）：由 $A(u^*) = u^*$ 与 $\mathrm{diff}(B(u^*), u^*) \neq 0$ 导出 $B(A(u^*)) \neq u^*$。当主步进算子含时间步长参数 $A_{\Delta t}(u) = u + \Delta t \cdot R(u)$ 而步后算子 $B$ 为定常偏移时，新复合不动点方程 $B(u + \Delta t \cdot R(u)) = u$ 显式依赖 $\Delta t$。

### 3. 构造性反模型与佯谬坐标分解表

| 案例编号 | 类别 | 失效位置或消解坐标轴 | 核验见证与核心构造 |
| --- | --- | --- | --- |
| `CAE-AX-0028` | `positive` | `—` | 步后非恒等修正移出原不动点集：`CaeAxioms.Core.nonzero_commutator_breaks_operator_exchange`、`CaeAxioms.Core.post_step_splitting_ejects_fixed_point` |
| `CAE-AX-0029` | `counterexample` | `target_claim` | 定常解随时间步长漂移：`CaeAxioms.Witnesses.post_filter_shifts_fixed_point_with_step_size`——取 $R(u) = 4 - u$（原平衡点 $u^* = 4$）、步后滤波 $F(w) = w - 2$；在 $\Delta t_1 = 1$ 时 $F(4 + 1 \cdot R(4)) = 2 \neq 4$，复合不动点为 $u_1 = 2$；在 $\Delta t_2 = 2$ 时复合不动点为 $u_2 = 3 \neq u_1$，且均偏离 $u^* = 4$ |

### 4. 核验判据

- 含步后显式滤波或限制器的定常推进格式必须显式检验 $B(u^*) = u^*$；若 $B(u^*) \neq u^*$，不得宣称定常收敛解与步长 $\Delta t$ 无关或保持原残差零点。

## 二、零阶单步方程形式与多步耦合轨迹的分离

### 1. 形式签名与前提域

- 二维模态状态 $s = (s_0, s_1) \in \mathbb{Z}^2$，耦合步进算子 $E$ 与高阶模态滤波算子 $F_\alpha$：

$$E(s_0, s_1) = (s_0 + s_1,\, s_1), \qquad F_\alpha(s_0, s_1) = (s_0,\, s_1 - \alpha s_1)$$

- 判定对象分立为两项：（a）单步滤波对零阶分量的投影 $(F_\alpha(s))_0$；（b）多步算子复合轨迹 $((F_\alpha \circ E)^n(s))_0$（$n \ge 2$）。

### 2. 定理与纵向推导关系

- $\forall \alpha, s,\ (F_\alpha(s))_0 = s_0$ 仅刻画单步方程行结构；由于 $F_\alpha \circ E \neq E \circ F_\alpha$，高阶分量衰减在第 2 步起经耦合项 $s_0 + s_1$ 回传至零阶分量，单步不变性不蕴涵多步轨迹不变性。

### 3. 构造性反模型与佯谬坐标分解表

| 案例编号 | 类别 | 失效位置或消解坐标轴 | 核验见证与核心构造 |
| --- | --- | --- | --- |
| `CAE-AX-0030` | `paradox` | `equation_vs_trajectory` | 单步方程形式与多步复合轨迹消解：`CaeAxioms.Witnesses.dg_zeroth_moment_eq_unmodified_yet_trajectory_coupled`——初值 $(0, 2)$ 执行两步 $(F_\alpha \circ E)^2(0, 2)$；$\alpha = 0$ 时轨迹 $(0, 2) \mapsto (2, 2) \mapsto (4, 2)$（零阶分量 $4$）；$\alpha = 1$ 时轨迹 $(0, 2) \mapsto (2, 0) \mapsto (2, 0)$（零阶分量 $2 \neq 4$），而单步恒有 $(F_\alpha(s))_0 = s_0$ |

### 4. 核验判据

- 仅凭单步滤波算子在零阶分量上为恒等映射，禁止推出多步耦合演化下零阶均值轨迹与滤波系数 $\alpha$ 无关。

## 三、二维离散鞍点投影的算子分裂偏差分解

### 1. 形式签名与前提域

- 二维离散速度场 $u^*, u \in \mathbb{Z}^2$、标量压力 $p \in \mathbb{Z}$，离散散度算子 $B$、梯度算子 $G$ 与近似压力拉普拉斯算子 $\tilde{S}$：

$$B(u_1, u_2) = u_1 + u_2, \qquad G(p) = (p, p), \qquad \tilde{S}(p) = 3p$$

- 精确舒尔补算子 $B(G(p)) = 2p$；速度修正步 $u = u^* - G(p)$。

### 2. 定理与纵向推导关系

- 对任意 $u^* \in \mathbb{Z}^2$ 与 $p \in \mathbb{Z}$，修正后速度的离散散度满足精确恒等算子分解：

$$B(u) = \underbrace{\bigl(B(u^*) - \tilde{S}(p)\bigr)}_{\text{压力方程残差}} + \underbrace{\bigl(\tilde{S}(p) - B(G(p))\bigr)}_{\text{算子分裂与稳定化偏差}}$$

- 压力方程残差归零仅消去第一项，不蕴涵 $B(u) = 0$，除非另行证得算子差 $(\tilde{S} - BG)(p) = 0$。本机制在末端代表体元与约化分析中联合用于阻断受限定连续介质约化子模型（如无散约化）的循环论证（专题六）。

### 3. 构造性反模型与佯谬坐标分解表

| 案例编号 | 类别 | 失效位置或消解坐标轴 | 核验见证与核心构造 |
| --- | --- | --- | --- |
| `CAE-AX-0031` | `counterexample` | `target_claim` | 压力残差归零但速度散度非零：`CaeAxioms.Witnesses.saddle_pressure_residual_zero_not_divergence_free`——取 $u^* = (2, 1)$ 与 $p = 1$；压力方程残差 $\tilde{S}(1) - B(2, 1) = 3 - 3 = 0$，修正速度 $u = (1, 0)$，离散散度 $B(1, 0) = 1 \neq 0$，全额源于算子差 $(\tilde{S} - BG)(1) = 3 - 2 = 1$ |

### 4. 核验判据

- 分离式压力速度耦合格式的离散无散验收必须直接回代主离散散度算子 $B(u)$，并核验近似压力算子与精确舒尔补之差 $(\tilde{S} - BG)(p)$ 及边界提升项归零；禁止以派生压力方程残差替代 $B(u) = 0$。

## 四、非线性等变方程多解对称破缺

### 1. 定理与核验边界

- **等变唯一解保对称与多解对称破缺**（`CaeAxioms.Core.equivariant_unique_solution_preserves_symmetry`、`CaeAxioms.Witnesses.equivariant_symmetry_breaking_double_root_witness`，`CAE-AX-0098`）：算子与方程满足群等变性仅在解唯一的前提下导出解落在对称不动点子空间内；一旦缺失全局唯一性前提，对称问题仍可产生非对称解支且对称子空间本身无解。

### 2. 构造性反模型与佯谬坐标分解表

| 案例编号 | 类别 | 失效位置或消解坐标轴 | 核验见证与核心构造 |
| --- | --- | --- | --- |
| `CAE-AX-0098` | `counterexample` | `target_claim` | 非线性等变方程在缺乏全局唯一性时发生对称破缺且对称子空间无解：`CaeAxioms.Core.equivariant_unique_solution_preserves_symmetry`、`CaeAxioms.Witnesses.equivariant_symmetry_breaking_double_root_witness`、`CaeAxioms.Generated.thm_h_b2e0ca9298cf`——等变算子唯一解对称保持定理与整数双根方程 u^2-1=0 对称不动点无解反例 |
