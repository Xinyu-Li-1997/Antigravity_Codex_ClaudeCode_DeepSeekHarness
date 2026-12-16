# 第 1 层：纯数学多态载体与有限计算定理

第 1 层（`L1`）仅包含形式数学与离散数值分析中的基本多态承载结构与已证定理，严禁引入任何物理或经验建模假设（`H`）。本分册全部核心结构与命题均在 `lean/CoreSignatures.lean` 中以 Lean 4.36.0 全显式多态参数给出无公理机器证明，`Int`、`Nat` 与 `Bool` 仅用于零前提 `Nonempty` 可满足性见证、有限反例以及以 `Nat` 为指标的无穷域构造性反例。

## 一、多态基础承载结构（零下位载体与 L2H 混入）

1. **有序值域（`OrderedValueDomain (V : Type u)`）与零元（`L1.Zero`）**：
   - 提供一般值域上的 `zero`、带反对称性（`le_antisymm`）的偏序关系 `le`、严格序 `lt` 以及保序可交换加法 `add`，支撑 `小于等于`、`度量`、`泛函`、`泛函单步不增`、`离散算子逆有界性`、`局部截断残差界` 与全周期成本比较等全部上位数学定义；
   - `整数`（`L1.Int`）保留为独立原始概念，仅用于离散计数与有限见证，不再被其他任何上位概念依赖。
2. **抽象空间区域（`AbstractRegion (Pt : Type u)`）与多态度量（`IsMetric`）**：
   - `L1` 的 `空间区域` 仅绑定一般点集子域 `Pt → Prop`（允许零测度区域），绝不预设 `L2H` 的正体积下界；正体积有限控制区域假设（`PositiveVolumeRegion`）严格保留在 `L2H`；
   - `度量`（`IsMetric α V O d`）显式要求非负性、同一性（$d(x,y)=0 \iff x=y$）、对称性与三角不等式，避免任意常值非负函数充作度量。
3. **可交换可消去加法群（`AdditiveCancelGroup (G : Type u)`）**：
   - 仅依赖最小阿贝尔群公理（结合律、交换律、零元与加法逆元），不绑定具体物理量或 `Int` 载体，支撑任意维向量空间与控制体记账量的纯代数抵消运算。

## 二、区分“泛函单步不增”、“强制转换界”与“离散算子逆有界性”

在数值计算分析中，“稳定”常混指不同层级的数学命题，须严格拆解并成对核验：

1. **泛函单步不增（`SublevelStep`）**：仅表示在共同定义域与有序值域上满足 $\Phi(u^{n+1}) \le \Phi(u^n)$，其直接结论仅表明新状态维持在初值子水平集内（见 `sublevel_step_intro`）。在缺乏泛函与误差度量之间的显式强制关系时，即便单步严格下降 $\Phi(u^{n+1}) < \Phi(u^n)$，也不能推出误差满足给定上界（见有限反例 `unbridged_decrease_not_error_bound`）。
2. **泛函误差强制转换条件（`CoerciveBridge`）**：当目标泛函与误差度量之间具备显式单调强制转换映射 $g$（对任意 $u \in D$ 有 $E(u) \le g(\Phi(u))$ 且 $g$ 保序）时，结合子水平集保持 $\Phi(u^1) \le \Phi(u^0)$ 即可严格推出 $E(u^1) \le g(\Phi(u^0))$（见正向定理 `coercive_sublevel_to_error_bound`）。该定理与 `unbridged_decrease_not_error_bound` 构成完整的正反配对。
3. **离散算子逆有界性（`InverseStability`）与离散解误差上界**：在给定定义域与有序值域下，若误差度量受关于残差度量的单调增益映射控制（$E(u) \le \mathrm{gain}(R(u))$ 且 $\mathrm{gain}(0)=0$），联合局部截断残差界 $R(u) \le b$ 即可推出误差上界 $E(u) \le \mathrm{gain}(b)$（见 `discrete_error_upper_bound`）。该推导完全属于第 1 层纯数学结论，不依赖任何连续介质物理假设。
4. **残差为零不等于解唯一**：若未确认离散算子满足单射性或逆有界性，仍可能存在互异的零残差解，不能仅凭残差归零断定解唯一或误差收敛（见反例 `zero_residual_nonunique_counterexample`）。
5. **逐网格误差界不等于网格族一致收敛**：在每个固定网格上各自满足单调保零逆有界控制且局部截断残差随加密趋零时，若稳定性增益因子随网格加密发散（如 $R_h = h$、$g_h(r) = r/h$、$E_h \equiv 1$），离散解误差仍可保持常数不趋零（见无穷网格族构造性反例 `per_mesh_bound_not_uniform_mesh_convergence` 与案例 `CAE-L1-0010`）。推导网格收敛性须显式补充关于网格加密族一致成立且在零点连续趋零的增益上界。

## 三、量词次序、幂等线性投影、弯曲流形反例与纯代数抵消

- **逐点收敛与一致收敛不可互换（以 `Nat` 为指标的无穷域构造性反例）**：在无穷论域上，逐点成立的量词次序 $\forall x\,\exists N\,\forall n \ge N$ 并不蕴含一致成立的量词次序 $\exists N\,\forall x\,\forall n \ge N$（见定理 `pointwise_not_uniform_quantifier_order`）。
- **幂等线性投影零空间保持与弯曲流形边界**：
  - 在线性空间内，同时满足线性可加性 $P(x+y)=P(x)+P(y)$、标量齐次性与幂等性 $P(P(v)) = P(v)$ 的投影算子（`IdempotentLinearProj S V`）在叠加投影零空间扰动分量后保持原像不变（见 `idempotent_proj_preserves_component` 与 `idempotent_proj_fixes_image_with_kernel_perturbation`；缺失可加性时仅靠幂等映射如 $P(x)=\max(x,0)$ 并不成立）；
  - 该性质严格限定于平坦线性空间；在弯曲非线性约束流形（如抛物线 $y = x^2$）上，两流形点的弦中点脱离流形（见无除法整式有限反例 `curved_parabola_chord_off_manifold_counterexample`），因此局部切空间线性外推不能无条件推广至全局弯曲流形保持。
- **可交换加法群中的反对称对偶抵消恒等式**：
  - 对任意 `AdditiveCancelGroup G` 中的元素满足 $(a_1 + f) + (a_2 + (-f)) = a_1 + a_2$（见 `antisymmetric_pair_sum_cancels`）；
  - 对任意有限成对接触列表上的反对称交换函数 $\mathrm{flux}(j, i) = -\mathrm{flux}(i, j)$，全部内部接触的净贡献总和恒等于零元（见 `sumContactPairs` 与 `antisym_contact_exchange_cancels`）。这两项均为第 1 层纯代数恒等式，本身不绑定任何物理量或连续介质建模假设；将其用于控制体界面通量抵消时，须在 `L2H` 中显式叠加建模假设。
