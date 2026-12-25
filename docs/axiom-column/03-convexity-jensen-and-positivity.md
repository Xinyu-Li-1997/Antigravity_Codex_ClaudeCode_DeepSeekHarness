---
article_id: "CAE-COL-03"
title: "专题三：连通凸域 Jensen 偏差、求积节点采样正性与单元内点振荡下冲"
mechanisms:
  - convexity_and_positivity
facets:
  - algebra_operator
  - carrier_poly_vv
  - diff_geom_measure
  - functional_metric_space
  - logic_identifiability
  - param_manifold_nlp
throughlines:
  - cost_vs_cert
  - error_residual
  - finite_machine
  - knowability
concept_cids:
  - h_b05fd8db5d24
  - h_8ea8ed2415f0
  - h_62b44cc33e1b
  - h_5d1fef0e3246
  - h_0ff6225967ba
  - h_6b5d2ce61a8e
  - h_b4aeac3d367a
  - h_ef62babde8df
  - h_5ded3f8bb1a3
  - h_329cac2f3577
  - h_4cdf3d511a30
  - h_c998591db71c
  - h_c8b09008c714
  - h_2d2545723cd0
case_ids:
  - CAE-AX-0016
  - CAE-AX-0017
  - CAE-AX-0018
  - CAE-AX-0019
  - CAE-AX-0021
  - CAE-AX-0020
  - CAE-AX-0022
  - CAE-AX-0097
  - CAE-AX-0139
  - CAE-AX-0140
  - CAE-AX-0141
lean_theorems:
  - CaeAxioms.Core.connected_convex_diagonal_exact
  - CaeAxioms.Core.connected_convex_jensen_bound
  - CaeAxioms.Core.connected_convex_four_point_jensen
  - CaeAxioms.Witnesses.disconnected_piecewise_convex_violates_jensen
  - CaeAxioms.Core.subset_nonneg_with_cover_oscillation_bound
  - CaeAxioms.Witnesses.lobatto_nodes_positive_interior_negative_witness
  - CaeAxioms.Witnesses.lumped_row_sum_negative_diagonal_witness
  - CaeAxioms.Core.sumList_nonneg
  - CaeAxioms.Core.nonneg_sum_dominates_parts
  - CaeAxioms.Core.nonneg_list_sum_dominates_member
  - CaeAxioms.Core.repeatAdd_nonneg
  - CaeAxioms.Core.product_envelope_lower_bound_asymmetric_margin
  - CaeAxioms.Witnesses.product_envelope_asymmetric_margin_order_reversal_witness
  - CaeAxioms.Generated.thm_h_c998591db71c
  - CaeAxioms.Core.positive_quadrature_carrier_total_measure_nonneg
  - CaeAxioms.Witnesses.three_node_positive_quadratic_interior_negative_witness
  - CaeAxioms.Witnesses.dyadic_convex_hull_mean_preserving_positivity_pullback_witness
  - CaeAxioms.Witnesses.quartic_convex_subgrid_secant_positive_bias_witness
verification_status: "KERNEL_VERIFIED"
---

# 专题三：连通凸域 Jensen 偏差、求积节点采样正性与单元内点振荡下冲

本专题汇编纯数学基础扇区有序值域上的五组凸性、正性与求和支配机制。上位多态结构定义见 `template/skills/cae-axioms/references/02-pure-math-and-generalized-nlp.md`。

## 一、连通凸域闭合性与跨分支 Jensen 失效

### 1. 形式签名与前提域

- 在多态有序值域 `O : OrderedValueDomain V` 上定义 `ConnectedConvexSpec X V O`：
  1. 定义域组合闭合：$x \in D \wedge y \in D \implies \mathrm{mix}(x, y) \in D$；
  2. 对角归一化：$\mathrm{mix}(x, x) = x$ 且 $\mathrm{avgPhi}(x, x) = \phi(x)$；
  3. 域内组合上界：$x, y \in D \implies \phi(\mathrm{mix}(x, y)) \le \mathrm{avgPhi}(x, y)$。

### 2. 定理与纵向推导关系

- **连通凸域对角精确性、二点与二阶四点 Jensen 上界**（`CaeAxioms.Core.connected_convex_diagonal_exact`、`CaeAxioms.Core.connected_convex_jensen_bound`、`CaeAxioms.Core.connected_convex_four_point_jensen`，`CAE-AX-0016`）：三项约束齐备时，对角组合满足 $\phi(\mathrm{mix}(x, x)) = \mathrm{avgPhi}(x, x)$，任意两入域点的组合同留于 $D$ 且满足 $\phi(\mathrm{mix}(x, y)) \le \mathrm{avgPhi}(x, y)$（其非空见证在二次函数 $\phi(x) = x^2$ 与整数中点上构造性成立）；四点二阶嵌套凸组合仍落入 $D$ 且满足 $\phi(\mathrm{mix}(\mathrm{mix}(a, b), \mathrm{mix}(c, d))) \le \mathrm{avgPhi}(\mathrm{mix}(a, b), \mathrm{mix}(c, d))$（若需继续向四点均值展开，须另行附加值域单调均值算子公理，不含于当前 Lean 定理）。本定理向下支撑 `rational_mechanics` 凸数学熵对单步耗散（专题六）。

### 3. 构造性反模型与佯谬坐标分解表

| 案例编号 | 类别 | 失效位置或消解坐标轴 | 核验见证与核心构造 |
| --- | --- | --- | --- |
| `CAE-AX-0016` | `positive` | `—` | 全局连通凸域闭合与对角精确性：`CaeAxioms.Core.connected_convex_diagonal_exact`、`CaeAxioms.Core.connected_convex_jensen_bound` |
| `CAE-AX-0017` | `paradox` | `connected_convex_domain` | 定义域全局连通凸性消解：`CaeAxioms.Core.connected_convex_jensen_bound` 与 `CaeAxioms.Witnesses.disconnected_piecewise_convex_violates_jensen`——整式分段函数 $\phi(x) = (x+2)^2\ (x \le -1)$、$(x-2)^2\ (x \ge 1)$、$5\ (-1 < x < 1)$；两分支各自满足中点凸性 $2\phi(-2) = 0 \le \phi(-3)+\phi(-1) = 2$ 与 $2\phi(2) = 0 \le \phi(1)+\phi(3) = 2$，但跨分支中点 $x_m = 0$ 落入断开间隙，给出 $\phi(-2) + \phi(2) = 0 < 10 = 2\phi(0)$ |
| `CAE-AX-0141` | `counterexample` | `target_claim` | 高次严格凸状态势亚网格波前均值直接代入正割线偏差：`CaeAxioms.Core.connected_convex_jensen_bound`、`CaeAxioms.Witnesses.quartic_convex_subgrid_secant_positive_bias_witness`——全称证得任意相异整数 $a \neq b$ 满足 $8(a^4 + b^4) - (a + b)^4 = (a - b)^2(5(a + b)^2 + 2(a^2 + b^2)) > 0$；双状态 $(1, 3)$ 单元均值 $\bar{u} = 2$ 直接代入得 $2^4 = 16$，严格低估真实积分均值 $41$（偏差 $+25$） |

### 4. 核验判据

- 调用 Jensen 不等式前须在定义域前提中显式登记组合闭合条件 $x, y \in D \implies \mathrm{mix}(x, y) \in D$；仅具备局部分支二阶非负性时，跨分支组合一律禁止应用 Jensen 上界。

## 二、有限节点采样非负与单元内点振荡下冲

### 1. 形式签名与前提域

- `SubsetCoverOscillationSpec Pt V O`（其中 `O : OrderedValueDomain V`）：采样节点集 $S \subseteq K$、节点非负条件 $\forall s \in S,\ 0 \le f(s)$、赋距覆盖半径条件 $\forall x \in K,\ \exists s \in S,\ d(x, s) \le R$，以及由单调振荡增益 $r = \mathrm{oscGain}(R)$ 给出的局部振荡控制界 $\forall x \in K,\ \forall s \in S,\ f(s) \le f(x) + \mathrm{oscGain}(d(x, s))$。

### 2. 定理与纵向推导关系

- **带振荡余项的采样正性界**（`CaeAxioms.Core.subset_nonneg_with_cover_oscillation_bound`，`CAE-AX-0018`）：仅由节点非负与振荡控制推出 $\forall x \in K,\ 0 \le f(x) + r$；缺失 $r = 0$ 或凸包性质时，不蕴涵逐点 $0 \le f(x)$。

### 3. 构造性反模型与佯谬坐标分解表

| 案例编号 | 类别 | 失效位置或消解坐标轴 | 核验见证与核心构造 |
| --- | --- | --- | --- |
| `CAE-AX-0018` | `positive` | `—` | 显式保留振荡余项 $r$：`CaeAxioms.Core.subset_nonneg_with_cover_oscillation_bound` |
| `CAE-AX-0019` | `paradox` | `sampling_vs_continuum` | 离散求积节点集与连续开内部消解：`CaeAxioms.Core.subset_nonneg_with_cover_oscillation_bound` 与 `CaeAxioms.Witnesses.lobatto_nodes_positive_interior_negative_witness`——四次整式 $P(t) = 48t^4 - 171t^2 + 112$，在节点 $t \in \{-2, 0, 2\}$ 处取 $P(-2) = 196 > 0$、$P(0) = 112 > 0$、$P(2) = 196 > 0$，但在开内点 $t = \pm 1$ 处取 $P(\pm 1) = -11 < 0$ |
| `CAE-AX-0021` | `fallacy` | `premise_gap` | 缺失连通凸性与凸包前提越权推广：`CaeAxioms.Witnesses.disconnected_piecewise_convex_violates_jensen` 与 `CaeAxioms.Witnesses.lobatto_nodes_positive_interior_negative_witness`——将离散节点全正或局部分支凸性直接外推为连续开域逐点保正 |
| `CAE-AX-0139` | `counterexample` | `target_claim` | 二次多项式三点正权求积节点与单元均值全正而内点取负：`CaeAxioms.Core.subset_nonneg_with_cover_oscillation_bound`、`CaeAxioms.Core.positive_quadrature_carrier_total_measure_nonneg`、`CaeAxioms.Witnesses.three_node_positive_quadratic_interior_negative_witness`——二次式 $p(x) = x^2 - x + \frac{13}{90}$ 在 $[-1, 1]$ 三节点取 $\frac{193}{90}, \frac{13}{90}, \frac{13}{90} > 0$ 且精确单元均值为 $\frac{43}{90} > 0$，而在内点 $x = \frac{1}{3}$ 取 $-\frac{7}{90} < 0$、在 $x = \frac{1}{2}$ 取 $-\frac{19}{180} < 0$ |
| `CAE-AX-0140` | `positive` | `—` | 二进子单元非负凸包细分与正权保均值拉回：`CaeAxioms.Core.connected_convex_jensen_bound`、`CaeAxioms.Core.sumList_nonneg`、`CaeAxioms.Witnesses.dyadic_convex_hull_mean_preserving_positivity_pullback_witness`——施加凸包拉回因子 $\frac{86}{105} \in (0, 1)$ 得 $q(x) = \frac{86}{105}(x - \frac{1}{2})^2$，对全体有理点恒非负、精确保持单元均值 $\frac{43}{90}$ 且 $q(\frac{1}{3}) > 0$ |

### 4. 核验判据

- 仅在 Gauss-Lobatto 或有限求积节点上验证正性时，声明结论必须限定为采样集非负或附带振荡下冲界 $0 \le f(x) + r$，严禁外推为连续单元处处保正。

## 三、对称正定质量矩阵行和集中负对角元

### 1. 形式签名与前提域

- 实或整数对称矩阵 $M \in \mathbb{Z}^{3 \times 3}$ 满足严格正定性 $\forall x \neq 0,\ x^T M x > 0$；行和集中对角元定义为 $d_i := \sum_j M_{ij}$。

### 2. 定理与纵向推导关系

- 对称正定性仅保证二次型在非零向量上取正值，不蕴涵 $M$-矩阵性质或非负行和；存在负非对角项时行和集中可破坏对角正定性。

### 3. 构造性反模型与佯谬坐标分解表

| 案例编号 | 类别 | 失效位置或消解坐标轴 | 核验见证与核心构造 |
| --- | --- | --- | --- |
| `CAE-AX-0020` | `counterexample` | `target_claim` | 正定矩阵行和集中失正：`CaeAxioms.Witnesses.lumped_row_sum_negative_diagonal_witness`——取 $M = \begin{pmatrix} 5 & -6 & 0 \\ -6 & 19 & -6 \\ 0 & -6 & 5 \end{pmatrix}$，由平方和分解 $x^T M x = (2x - 3y)^2 + (2z - 3y)^2 + (x^2 + y^2 + z^2) > 0\ (x \neq 0)$ 证得严格正定，但第 1 行与第 3 行行和均为 $5 - 6 = -1 < 0$ |

### 4. 核验判据

- 显式时间推进采用行和质量集中时，必须独立核验基函数积分非负性或对角行和严格为正，不得仅以一致质量矩阵对称正定作为充分前提。

## 四、有限非负列表求和支配律

### 1. 形式签名与前提域

- `OrderedValueDomain V` 上有限列表 `xs : List V`，满足逐项非负 $\forall a \in \mathrm{xs},\ 0 \le a$；重复累加算子 `repeatAdd n a`。

### 2. 定理与纵向推导关系

- **非负求和与单项支配**（`CaeAxioms.Core.sumList_nonneg`、`CaeAxioms.Core.nonneg_sum_dominates_parts`、`CaeAxioms.Core.nonneg_list_sum_dominates_member`、`CaeAxioms.Core.repeatAdd_nonneg`，`CAE-AX-0022`）：逐项非负列表的总和非负，且总和支配列表内任意单项（$a \in \mathrm{xs} \implies a \le \mathrm{sumList}(\mathrm{xs})$）；结合偏序反对称性，总和为零当且仅当列表内每一分项均为零。
- 向下双支复用：在 `rational_mechanics` 中支撑有限节点总耗散非负支配（专题六），在 `carrier_poly_vv` 中支撑多查询离线与在线成本全周期界定（专题七）。

### 3. 构造性反模型与佯谬坐标分解表

| 案例编号 | 类别 | 失效位置或消解坐标轴 | 核验见证与核心构造 |
| --- | --- | --- | --- |
| `CAE-AX-0022` | `positive` | `—` | 有限非负求和支配律：`CaeAxioms.Core.sumList_nonneg`、`CaeAxioms.Core.nonneg_sum_dominates_parts`、`CaeAxioms.Core.nonneg_list_sum_dominates_member`、`CaeAxioms.Core.repeatAdd_nonneg` |

### 4. 核验判据

- 仅当列表内每一分项显式具备非负前提 $0 \le a_i$ 时，允许从总和上界 $\sum a_i \le B$ 推出各分项上界 $a_i \le B$ 或从 $\sum a_i = 0$ 推出逐项归零。

## 五、乘积包络盒悲观下界松弛与非对称过保守裕度

### 1. 定理与核验边界

- **乘积包络下界松弛非对称裕度**（`CaeAxioms.Core.product_envelope_lower_bound_asymmetric_margin`、`CaeAxioms.Witnesses.product_envelope_asymmetric_margin_order_reversal_witness`，`CAE-AX-0097`）：乘积包络盒最坏角点满足安全下界经论域反变单向保证耦合轨迹达标；但当该最坏角点落在强耦合可达流形之外时，将悲观包络下界收紧为等式基准会向强耦合候选注入不对称过保守裕度并反转候选排序。

### 2. 构造性反模型与佯谬坐标分解表

| 案例编号 | 类别 | 失效位置或消解坐标轴 | 核验见证与核心构造 |
| --- | --- | --- | --- |
| `CAE-AX-0097` | `fallacy` | `domain_overreach` | 以笛卡尔乘积包络悲观下界等式充当多候选无偏统一比较基准：`CaeAxioms.Core.product_envelope_lower_bound_asymmetric_margin`、`CaeAxioms.Witnesses.product_envelope_asymmetric_margin_order_reversal_witness`、`CaeAxioms.Generated.thm_h_c998591db71c`——乘积包络下界松弛非对称裕度定理与双候选角点序反转构造见证 |
