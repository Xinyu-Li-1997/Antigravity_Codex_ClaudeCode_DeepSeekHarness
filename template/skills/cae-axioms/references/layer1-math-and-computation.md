# 第 1 层形式规格：多态代数载体、离散算子结构与有限精度边界

> 层级定位：`L1`（单向继承 `L0`；零连续介质物理假设、零经验观测与评估模型、严禁登记 `H` 类假设）。所有上位结构均以显式多态类型参数声明；具体算术载体 `整数`（`L1.Int`）孤立置于 `L1` 末尾且不作为任何上位或同层概念的依赖项，仅用于结构非空见证与构造性反例。机制见证与案例坐标表见 `docs/axiom-column/02` 至 `05` 与 `cases/cases.jsonl`。

## 零、单向继承与最紧输出签名准则

1. **继承边界与防早绑四子层演绎塔**：`L1` 仅导入 `L0` 的显式语境、定义域限定前提、保守展开与端口 $\alpha$-全等复合规则，不引入任何 `L2H` 物性或 `L2E` 观测评估词项。`CoreSignatures.lean` 中的 `L1` 声明按“先纯代数与算术代数、零点集区域与零度量早绑（`L1.1 → L1.2`），后无物理点集区域配对、约束流形回缩与一致收敛（`L1.3 → L1.4`）”严格偏序组织，并通过显式遗忘态射与桥接定理串联：
   - `L1.1`（纯代数序锥、可消群、有序整环与有限非负求和 —— 零点集区域与零度量）：`OrderedValueDomain`、`AdditiveCancelGroup`、`IntegralDomain`（经公开遗忘态射 `integralDomainToGroup` 降回可消群）、`OrderedIntegralDomain`（推出 `ordered_integral_domain_pos_ne_zero`）、非负列表求和支配律及隔离的算术非空见证载体；
   - `L1.2`（纯代数子空间、幂等投影直和、残差正交、连通凸组合、非交换算子分裂与近似非结合算术代数 —— 仍零点集区域与零度量）：`LinearSubspaceSpec`、`IdempotentLinearProj`（`idempotent_proj_induces_linear_subspace`、`idempotent_proj_group_direct_sum`）、`SubspaceResidualPairing`、`ConstantModeConservationSpec`、`ConnectedConvexSpec`（`connected_convex_four_point_jensen`）、`SubspaceApproxLowerBoundSpec`（`orthog_decomp_induces_approx_lower_bound`）、`OperatorCommutatorSpec`、`PostStepSplittingSpec` 与 `ApproxNonAssocAddSpec`；
   - `L1.3`（无物理时钟与无力学量的抽象点集区域配对、算子零核求和、采样振荡界与弯曲约束流形多步回缩）：引入 `AbstractRegion`、`ZeroOnRegion` 及纯算子零核引理 `zero_on_region_list_sum_zero`（覆盖固体混合元、电磁无散与代数微分约束，不限定具体学科）、`SampledPositivitySpec`、`PiecewiseJumpPairingSpec` 与 `ManifoldRetractionSpec`（多步回缩归纳定理 `manifold_retraction_multistep_invariance`）；
   - `L1.4`（多态度量、强制子水平集桥接、逆稳定、舍入摄动误差上界与指标族一致收敛）：引入 `IsMetric`、`SublevelStep`、`CoerciveBridge`、`InverseStability`、`inexact_arithmetic_perturbed_error_bound` 与 `UniformMeshConvergenceSpec`（`uniform_inverse_family_error_bound`）。
2. **最紧输出准则**：每个数学与数值算子签名仅声明成立所需的最小入参前提与最紧输出命题。凡下游要求更强属性（如由泛函下降推解误差界、由逐点收敛推一致收敛、由单步方程推多步轨迹、由切向更新推流形保持），均须显式提供相应衔接条件；缺失即在 `check-ir` 中记为未衔接前提断口并归入 $\Delta_{\mathrm{deficit}}$。

## 一、多态基础代数、区域与投影载体（`CoreSignatures.lean`）

| 结构与签名 | 公理要求与定义域前提 | 导出核心定理 |
| --- | --- | --- |
| `OrderedValueDomain (V : Type u)` | 反对称偏序 `le`、严格序 `lt`、零元 `zero`、保序加法 `add`；递归列表求和 `sumList` | `sumList_nonneg`、`nonneg_sum_dominates_parts`、`nonneg_list_sum_dominates_member`、`repeatAdd_nonneg` |
| `AdditiveCancelGroup (G : Type u)` | 结合律、交换律、零元与加法逆元（无乘除法与序前提） | `antisymmetric_pair_sum_cancels`（$(a_1 + f) + (a_2 + (-f)) = a_1 + a_2$）、`antisym_contact_exchange_cancels`、`group_four_rearrange` |
| `IntegralDomain` / `OrderedIntegralDomain` | 交换环加乘法、分配律及无零因子律 `no_zero_divisors`；后者补齐与 `OrderedValueDomain` 的相容性 | `integralDomainToGroup`（遗忘态射）、`integral_domain_mul_nonzero`、`ordered_integral_domain_pos_ne_zero` |
| `AbstractRegion (Pt : Type u)` / `ZeroOnRegion` | 一般点集谓词（允许空集与零测度子域，置入 `L1.3` 避免向纯代数层早绑） | `zero_on_region_list_sum_zero`（区域算子零核有限采样求和归零，零学科绑定） |
| `IsMetric (X V : Type u)` | 基于 `OrderedValueDomain V` 的非负性、同一性（$d(x,y)=0 \iff x=y$）、对称性与三角不等式 | 误差界定义域度量前提 |
| `LinearSubspaceSpec` / `IdempotentLinearProj` | 线性加法封闭与幂等性 $P(P(v)) = P(v)$（未注入内积前不预设正交） | `idempotent_proj_preserves_component`、`idempotent_proj_fixes_image_with_kernel_perturbation`、`idempotent_proj_induces_linear_subspace`、`idempotent_proj_group_direct_sum` |

## 二、三条共享纵向演绎母线与算子规格

### 1. 母线 A：量词次序、残差与误差分离、子水平集及一致逆稳定
- **四类互不等同的命题签名**：给定连续算子 $R:\mathcal{X}\to\mathcal{Y}$（$R(u^*)=0$）与离散算子 $R_h$，连续零点 $R(u)=0$、离散零点 $R_h(u_h)=0$、值域残差界 $\|R_h(u_h)\| \le b$ 与定义域误差界 $d(u_h, u^*) \le \varepsilon$ 分属四个独立类型。缺乏单射性时，零残差不蕴涵解唯一（`zero_residual_nonunique_counterexample`：$R(x)=x(x-1)$）。
- **固定尺度离散误差上界（`InverseStability`）**：输入 `IsMetric` 度量结构、单调保零逆稳定增益函数 $g$（$d(u, u_{\mathrm{ref}}) \le g(\|r(u)\|)$）与残差上界 $\|r(u)\| \le b$，方可导出 `discrete_error_upper_bound`（$d(u, u_{\mathrm{ref}}) \le g(b)$）。
- **泛函子水平集与误差界的显式转换（`SublevelStep`、`CoerciveBridge`）**：
  - 泛函单步不增 $\Phi(u_1) \le \Phi(u_0)$ 的最紧输出仅是子水平集保持（`sublevel_step_intro`）。
  - 缺失单调强制转换界 $e(z) \le g(\Phi(z))$ 时，泛函严格下降不蕴涵误差受控（`unbridged_decrease_not_error_bound`：$\Phi(x)=x^2,\ e(x)=(x-2)^2,\ 2\to 0,\ \varepsilon=1$）。
  - 补齐 `CoerciveBridge` 后由 `coercive_sublevel_to_error_bound` 导出 $e(u_1) \le g(\Phi(u_0))$。
- **网格族一致逆稳定与双极限换序（`UniformMeshConvergenceSpec`）**：
  - 承接 `L0` `exists_forall_implies_forall_exists`：逐点或逐网格稳定（$\forall k\,\exists C_k$）与全局一致稳定（$\exists g_{\mathrm{unif}}\,\forall k$）量词次序相反（`pointwise_not_uniform_quantifier_order`）。
  - 仅当存在与网格指标 $k$ 无关的一致单调保零增益 `unifGain` 时，`uniform_mesh_family_error_bound` 与跨结构桥接定理 `uniform_inverse_family_error_bound`（由指标化 `InverseStability` 族直接导出）确立网格族一致误差界 $e_k \le g_{\mathrm{unif}}(b_k)$。若仅具备逐网格界 $e_k \le C_k r_k$ 且 $C_k = k+1$、$r_k = 1/(k+1)$，误差恒为 $1$ 不收敛（`per_mesh_bound_not_uniform_mesh_convergence`）。
  - 完备度量空间上双指标族 $a_{m,n}$ 交换累次极限，须同时具备关于一指标一致收敛与另一指标逐点极限存在两项前提（标准反例 $a_{m,n}=m/(m+n)$，两侧累次极限分别为 $0$ 与 $1$）。

### 2. 母线 B：检验子空间加性残差正交、分片跳跃与子空间逼近下界
- **检验子空间残差正交（`SubspaceResidualPairing`）**：在检验空间 $V_h \subseteq V$ 与加性残差配对 $R:V\to G$（$R(u+v)=R(u)+R(v)$，且 $\forall v \in V_h,\,R(v)=0$）上，`subspace_orthog_sum_zero` 确立正交模态之和仍落入 $R$ 的零核。
- **常数模态局部守恒定理（`ConstantModeConservationSpec`）**：仅当同时满足 $\mathbf{1} \in V_h$ 且 $R(\mathbf{1}) = \mathrm{netBalance}$ 时，`constant_mode_yields_conservation` 推出 $\mathrm{netBalance} = 0$。若 $\mathbf{1} \notin V_h$，即便全部内界面通量满足反对称对消 $f + (-f) = 0$，总体净平衡仍可非零（`CaseWitnesses.lean` `missing_constant_mode_breaks_balance_despite_flux_cancel`）。
- **分片边界跳跃充要恒等式（`PiecewiseJumpPairingSpec`）**：在不交子区域 $K_1, K_2$ 各自内部假定光滑边界差 $I(K_i) = u_R(p_i) - u_L(p_i)$，经 `AdditiveCancelGroup` 四项重排即得 `piecewise_telescoping_jump_identity`：
  $$I(K_1) + I(K_2) = \bigl(u_R(p_2) - u_L(p_1)\bigr) + \bigl(u_R(p_1) - u_L(p_2)\bigr).$$
  进而 `piecewise_pairing_equals_outer_iff_zero_jump` 确立分片总和等于外边界净迹差当且仅当内界面跳跃 $u_R(p_1) - u_L(p_2) = 0$（间断阶梯函数反例见 `piecewise_discontinuous_omits_interior_jump_error`）。
- **静态线性子空间最佳逼近下界（`SubspaceApproxLowerBoundSpec`）**：候选解受限于静态子空间 $V_h$ 时，由 `L1.1` 非负求和支配律经 `orthog_decomp_induces_approx_lower_bound` 导出正交能量分解下的逼近下界，并由 `subspace_approx_not_below_best_bound` 锁定任意子空间候选不低于最佳逼近界（对应 Kolmogorov $n$-宽度下界与正交补下界见证 `span_sampling_trapped_in_subspace_orthogonal_complement`）。

### 3. 母线 C：非交换算子复合、步后分裂与离散鞍点偏差分解
- **算子交换子非零律（`OperatorCommutatorSpec`）**：在群值状态差映射 $\mathrm{diff}(x,y)=0 \iff x=y$ 下，定义交换子 $\mathcal{C}_{B,A}(u) := \mathrm{diff}(B(A(u)), A(B(u)))$；`nonzero_commutator_breaks_operator_exchange` 确立 $\mathcal{C}_{B,A}(u) \neq 0 \implies B(A(u)) \neq A(B(u))$。
- **步后算子分裂不动点偏移（`PostStepSplittingSpec`）**：若 $A(u^*)=u^*$ 且步后算子满足 $\mathrm{diff}(B(u^*), u^*) \neq 0$，则 `post_step_splitting_ejects_fixed_point` 导出 $B(A(u^*)) \neq u^*$（步长依赖偏移见证 `post_filter_shifts_fixed_point_with_step_size`）。
- **单步方程形式与多步复合轨迹分离**：步后算子 $F_\alpha$ 在单步上保持某分量恒等（$(F_\alpha(s))_0 = s_0$）不蕴涵多步复合 $(F_\alpha \circ E)^k$ 保持该分量不变（`dg_zeroth_moment_eq_unmodified_yet_trajectory_coupled`）。
- **分离式鞍点近似舒尔算子分解**：对离散散度 $B$、梯度 $G$、近似压力算子 $\tilde{S}$ 与修正步 $u = u^* - G(p)$，恒有算子分解
  $$B(u) = \bigl(B(u^*) - \tilde{S}(p)\bigr) + \bigl(\tilde{S}(p) - B(G(p))\bigr).$$
  压力方程残差 $B(u^*) - \tilde{S}(p) = 0$ 不蕴涵主约束 $B(u) = 0$（`saddle_pressure_residual_zero_not_divergence_free`）。

## 三、凸性、采样振荡、弯曲流形与有限计算前提

1. **连通凸域与跨分支 Jensen 边界（`ConnectedConvexSpec`）**：组合闭包 $x,y \in D \implies \mathrm{mix}(x,y) \in D$、对角归一化与组合上界四项齐备时，`connected_convex_jensen_bound` 与二阶四点迭代界 `connected_convex_four_point_jensen` 成立；忽略全局连通凸性将导致跨分支中点违背 Jensen 方向（`disconnected_piecewise_convex_violates_jensen`）。
2. **有限采样非负与开内部振荡界（`SampledPositivitySpec`）**：对采样集 $S \subseteq K$，$\forall s \in S,\,0 \le f(s)$ 联合振荡控制 $f(s) \le f(x) + r$ 仅导出 `sampled_positivity_with_oscillation_bound`（$0 \le f(x) + r$）。高阶节点全正不蕴涵单元开内部处处为正（`lobatto_nodes_positive_interior_negative_witness`）；对称正定一致质量矩阵行和集中亦不保持正对角元（`lumped_row_sum_negative_diagonal_witness`）。仅当基函数满足闭单元连续非负单位分解（$\phi_i \ge 0,\ \sum_i \phi_i \equiv 1$）时，系数入凸集 $\mathcal{G}$ 构成逐点入 $\mathcal{G}$ 的单向充分条件。
3. **弯曲约束流形二阶曲率偏离与多步法向回缩保持（`ManifoldRetractionSpec`）**：给定二阶展开 $C(\mathrm{tangentStep}(u,d)) = C(u) + DC(u)[d] + \kappa(u,d)$ 与法向补偿 $C(\mathrm{retract}(u,d)) = C(\mathrm{tangentStep}(u,d)) - \kappa(u,d)$，在 $C(u)=0,\ DC(u)[d]=0$ 下：$\kappa(u,d) \neq 0$ 必然推出切向步脱离流形（`tangent_step_drifts_off_curved_manifold`），法向回缩单步保持 $C(\mathrm{retract}(u,d))=0$（`manifold_retraction_stays_on_manifold`），且沿任意切向步序列 `dirs` 的递归回缩轨迹 `runRetractedSteps` 由归纳定理 `manifold_retraction_multistep_invariance` 严格保持 $C(u_n)=0$（见案例 `CAE-L1-0027`）；弦中点亦脱离弯曲流形（`curved_parabola_chord_off_manifold_counterexample`）。非光滑限制器可使无阻尼牛顿法陷入周期极限环（`nonsmooth_limiter_newton_two_cycle_witness`）。
4. **有限精度非结合加法、舍入扰动逆稳定与可计算驱动隔离（`ApproxNonAssocAddSpec`）**：存在非零结合间隙 `assocGap` 时，`approx_add_nonzero_gap_breaks_assoc` 导出 $(a \oplus b) \oplus c \neq a \oplus (b \oplus c)$（并行归约对称性破缺见证 `nonassoc_rounding_breaks_reflection_symmetry`），且 `inexact_arithmetic_perturbed_error_bound` 将结合误差上界与精确残差上界合并注入 `InverseStability`，给出扰动误差界 $d(u, u_{\mathrm{ref}}) \le g(b_{\mathrm{exact}} + b_{\mathrm{round}})$。有限步确定性算法运行期仅可读取可计算量（当前状态、离散残差 $R_h(u_h)$、显式约束违背或已证后验界），未知参考解偏差 $u_h - u^*$ 不可充当算法分支输入；精确零点 $R_h(u_h)=0$ 与容差规格 $\|R_h(u_h)\| \le \varepsilon_{\mathrm{alg}}$ 属于不同命题签名。

## 四、本层禁入边界

- 严禁在 `L1` 中引入质量、动量、压力、黏性、导热、伽利略变换、相变、热力学、代表体元等 `L2H` 连续介质词汇，或标定集、确认集、消融、强基线、摊销成本等 `L2E` 观测评估词汇；严禁在 `L1` 登记 `H` 类可选建模假设。
