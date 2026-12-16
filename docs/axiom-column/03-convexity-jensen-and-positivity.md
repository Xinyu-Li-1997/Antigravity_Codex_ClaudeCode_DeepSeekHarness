---
article_id: "CAE-COL-03"
title: "专题三：连通凸域 Jensen 偏差、求积节点采样正性与单元内点振荡下冲"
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

# 专题三：连通凸域 Jensen 偏差、求积节点采样正性与单元内点振荡下冲

本专题汇编第 1 层（`L1`）有序值域上的四组凸性、正性与求和支配机制。上位多态结构定义见 `template/skills/cae-axioms/references/layer1-math-and-computation.md`。

## 一、连通凸域闭合性与跨分支 Jensen 失效

### 1. 形式签名与前提域

- 多态有序值域 `OrderedValueDomain V` 上定义 `ConnectedConvexSpec X V`：
  1. 定义域组合闭合：$x \in D \wedge y \in D \implies \mathrm{mix}(x, y) \in D$；
  2. 对角归一化：$\mathrm{mix}(x, x) = x$ 且 $\mathrm{avg}(x, x) = \phi(x)$；
  3. 域内组合上界：$x, y \in D \implies \phi(\mathrm{mix}(x, y)) \le \mathrm{avg}(x, y)$。

### 2. 定理与纵向推导关系

- **连通凸域二点与二阶四点 Jensen 上界**（`CaeAxioms.Core.connected_convex_jensen_bound`、`CaeAxioms.Core.connected_convex_four_point_jensen`，`CAE-L1-0001`）：三项约束齐备时，任意两入域点的组合同留于 $D$ 且满足 $\phi(\mathrm{mix}(x, y)) \le \mathrm{avg}(x, y)$；进一步在保序加权均值单调条件下，四点二阶嵌套凸组合仍落入 $D$ 且满足 $\phi(\mathrm{mix}(\mathrm{mix}(a, b), \mathrm{mix}(c, d))) \le \mathrm{avg}(\mathrm{avg}(a, b), \mathrm{avg}(c, d))$。本定理向下支撑 `L2H` 凸数学熵对单步耗散（专题六）。

### 3. 构造性反模型与佯谬坐标分解表

| 案例编号 | 类别 | 失效位置或消解坐标轴 | 核验见证与核心构造 |
| --- | --- | --- | --- |
| `CAE-L1-0001` | `positive` | 全局连通凸域闭合 | `CaeAxioms.Core.connected_convex_jensen_bound` |
| `CAE-L1-0002` | `paradox` | `connected_convex_domain`（定义域全局连通凸性） | `CaeAxioms.Witnesses.disconnected_piecewise_convex_violates_jensen`：整式分段函数 $\phi(x) = (x+2)^2\ (x \le -1)$、$(x-2)^2\ (x \ge 1)$、$5\ (-1 < x < 1)$；两分支各自满足中点凸性 $2\phi(-2) = 0 \le \phi(-3)+\phi(-1) = 2$ 与 $2\phi(2) = 0 \le \phi(1)+\phi(3) = 2$，但跨分支中点 $x_m = 0$ 落入断开间隙，给出 $\phi(-2) + \phi(2) = 0 < 10 = 2\phi(0)$ |

### 4. 核验判据

- 调用 Jensen 不等式前须在定义域前提中显式登记组合闭合条件 $x, y \in D \implies \mathrm{mix}(x, y) \in D$；仅具备局部分支二阶非负性时，跨分支组合一律禁止应用 Jensen 上界。

## 二、有限节点采样非负与单元内点振荡下冲

### 1. 形式签名与前提域

- `SampledPositivitySpec Pt V`：采样节点集 $S \subseteq K$、节点非负条件 $\forall s \in S,\ 0 \le f(s)$，以及连续域相对采样集的振荡余项界 $\forall x \in K,\ \exists s \in S,\ f(s) \le f(x) + r$。

### 2. 定理与纵向推导关系

- **带振荡余项的采样正性界**（`CaeAxioms.Core.sampled_positivity_with_oscillation_bound`，`CAE-L1-0003`）：仅由节点非负与振荡控制推出 $\forall x \in K,\ 0 \le f(x) + r$；缺失 $r = 0$ 或凸包性质时，不蕴涵逐点 $0 \le f(x)$。

### 3. 构造性反模型与佯谬坐标分解表

| 案例编号 | 类别 | 失效位置或消解坐标轴 | 核验见证与核心构造 |
| --- | --- | --- | --- |
| `CAE-L1-0003` | `positive` | 显式保留振荡余项 $r$ | `CaeAxioms.Core.sampled_positivity_with_oscillation_bound` |
| `CAE-L1-0004` | `counterexample` | `target_claim`（高阶多项式节点正但内点负） | `CaeAxioms.Witnesses.lobatto_nodes_positive_interior_negative_witness`：四次整式 $P(t) = 48t^4 - 171t^2 + 112$，在节点 $t \in \{-2, 0, 2\}$ 处取 $P(-2) = 196 > 0$、$P(0) = 112 > 0$、$P(2) = 196 > 0$，但在开内点 $t = \pm 1$ 处取 $P(\pm 1) = -11 < 0$ |
| `CAE-L1-0006` | `paradox` | `sampling_vs_continuum`（离散求积节点集与连续开内部） | 沿消解轴区分“节点采样集 $S$ 全正”与“连续多项式在 $K$ 处处非负”，无逻辑矛盾 |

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
| `CAE-L1-0005` | `counterexample` | `target_claim`（正定矩阵行和集中失正） | `CaeAxioms.Witnesses.lumped_row_sum_negative_diagonal_witness`：取 $M = \begin{pmatrix} 5 & -6 & 0 \\ -6 & 19 & -6 \\ 0 & -6 & 5 \end{pmatrix}$，由平方和分解 $x^T M x = (2x - 3y)^2 + (2z - 3y)^2 + (x^2 + y^2 + z^2) > 0\ (x \neq 0)$ 证得严格正定，但第 1 行与第 3 行行和均为 $5 - 6 = -1 < 0$ |

### 4. 核验判据

- 显式时间推进采用行和质量集中时，必须独立核验基函数积分非负性或对角行和严格为正，不得仅以一致质量矩阵对称正定作为充分前提。

## 四、有限非负列表求和支配律

### 1. 形式签名与前提域

- `OrderedValueDomain V` 上有限列表 `xs : List V`，满足逐项非负 $\forall a \in \mathrm{xs},\ 0 \le a$；重复累加算子 `repeatAdd n a`。

### 2. 定理与纵向推导关系

- **非负求和与单项支配**（`CaeAxioms.Core.sumList_nonneg`、`CaeAxioms.Core.nonneg_sum_dominates_parts`、`CaeAxioms.Core.nonneg_list_sum_dominates_member`、`CaeAxioms.Core.repeatAdd_nonneg`，`CAE-L1-0007`）：逐项非负列表的总和非负，且总和支配列表内任意单项（$a \in \mathrm{xs} \implies a \le \mathrm{sumList}(\mathrm{xs})$）；结合偏序反对称性，总和为零当且仅当列表内每一分项均为零。
- 向下双支复用：在 `L2H` 中支撑有限节点总耗散非负支配（专题六），在 `L2E` 中支撑多查询离线与在线成本全周期界定（专题七）。

### 3. 构造性反模型与佯谬坐标分解表

| 案例编号 | 类别 | 失效位置或消解坐标轴 | 核验见证与核心构造 |
| --- | --- | --- | --- |
| `CAE-L1-0007` | `positive` | 有限非负求和支配律 | `CaeAxioms.Core.sumList_nonneg`、`CaeAxioms.Core.nonneg_sum_dominates_parts`、`CaeAxioms.Core.nonneg_list_sum_dominates_member`、`CaeAxioms.Core.repeatAdd_nonneg` |

### 4. 核验判据

- 仅当列表内每一分项显式具备非负前提 $0 \le a_i$ 时，允许从总和上界 $\sum a_i \le B$ 推出各分项上界 $a_i \le B$ 或从 $\sum a_i = 0$ 推出逐项归零。
