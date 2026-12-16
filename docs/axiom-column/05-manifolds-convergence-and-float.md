---
article_id: "CAE-COL-05"
title: "专题五：量词次序与网格族一致稳定、弯曲流形曲率回缩及非结合舍入破缺"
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
lean_theorems:
  - CaeAxioms.Core.exists_forall_implies_forall_exists
  - CaeAxioms.Core.sublevel_step_intro
  - CaeAxioms.Core.coercive_sublevel_to_error_bound
  - CaeAxioms.Core.unbridged_decrease_not_error_bound
  - CaeAxioms.Core.discrete_error_upper_bound
  - CaeAxioms.Core.zero_residual_nonunique_counterexample
  - CaeAxioms.Core.pointwise_not_uniform_quantifier_order
  - CaeAxioms.Core.uniform_mesh_family_error_bound
  - CaeAxioms.Core.per_mesh_bound_not_uniform_mesh_convergence
  - CaeAxioms.Core.subspace_approx_not_below_best_bound
  - CaeAxioms.Core.tangent_step_drifts_off_curved_manifold
  - CaeAxioms.Core.manifold_retraction_stays_on_manifold
  - CaeAxioms.Core.curved_parabola_chord_off_manifold_counterexample
  - CaeAxioms.Core.approx_add_nonzero_gap_breaks_assoc
  - CaeAxioms.Witnesses.span_sampling_trapped_in_subspace_orthogonal_complement
  - CaeAxioms.Witnesses.nonsmooth_limiter_newton_two_cycle_witness
  - CaeAxioms.Witnesses.nonassoc_rounding_breaks_reflection_symmetry
verification_status: "KERNEL_VERIFIED"
---

# 专题五：量词次序与网格族一致稳定、弯曲流形曲率回缩及非结合舍入破缺

从单步稳定、单网格误差控制走向网格加密族一致收敛、弯曲非线性约束流形演化与有限精度浮点运行，数值分析的每一步跨越都伴随隐藏前提的急剧增强。本专题沿着**母线 A**（`L0` 量词次序不可逆向 `L1` 逼近理论的纵向投射），首先剖析泛函下降、单网稳定与网格族一致收敛之间的四道逻辑断层，随后转入有限维逼近子空间下界、弯曲约束流形的二阶曲率偏离与法向回缩保持、非光滑牛顿迭代极限环，以及精确算术与近似舍入载体的结合律破缺。

## 从子水平集到网格族一致收敛：四道不可省略的逻辑桥梁

1. **泛函单步不增只锁定子水平集，不自动控制误差**：若迭代状态满足 $\phi(u_1) \le \phi(u_0)$（`SublevelStep`，`CaeAxioms.Core.sublevel_step_intro`，`CAE-L1-0017`），在缺乏目标泛函与误差度量之间的单调强制转换界（`CoerciveBridge`）时，哪怕目标泛函严格下降，新状态到真实参考解的偏差仍可远超给定容差。`CaeAxioms.Core.unbridged_decrease_not_error_bound` 以 $\phi(x) = x^2$、误差度量 $e(x) = (x - 2)^2$、步进 $2 \to 0$ 与容差 $\varepsilon = 1$ 直接证伪无桥接推断：泛函由 $4$ 骤降至 $0$，误差却高达 $4 > 1$（`CAE-L1-0019`）。只有显式补齐单调强制转换界 $e(u) \le g(\phi(u))$，才由 `CaeAxioms.Core.coercive_sublevel_to_error_bound` 获得误差上界 $e(u_1) \le g(\phi(u_0))$（`CAE-L1-0018`）。
2. **残差归零不保证解唯一，固定网格误差控制依赖逆有界性**：二次映射 $R(x) = x(x - 1)$ 在 $0$ 与 $1$ 两处同时为零，表明缺乏单射性时零残差不蕴涵解唯一（`CaeAxioms.Core.zero_residual_nonunique_counterexample`，`CAE-L1-0021`）。在固定网格尺度上，若满足多态度量公理 `IsMetric` 的离散算子逆有界性 `InverseStability`（$d(u, u_{\mathrm{ref}}) \le g(\|r(u)\|)$，且 $g$ 单调保零）与局部截断残差界 $\|r(u)\| \le b$ 同时成立，才推出固定尺度误差界 $d(u, u_{\mathrm{ref}}) \le g(b)$（`CaeAxioms.Core.discrete_error_upper_bound`，`CAE-L1-0020`）。
3. **母线 A 澄清逐点或逐网稳定不能推出一致收敛**：`L0` 异类量词单向律 `CaeAxioms.Core.exists_forall_implies_forall_exists` 在自然数无穷域上首先表现为逐点收敛与一致收敛的严格分离（`CaeAxioms.Core.pointwise_not_uniform_quantifier_order`，`CAE-L1-0022`）：对关系 $\mathrm{Close}(x, n) \equiv (x \le n)$，每个位置 $x$ 只需取 $N = x$ 即可满足全部 $n \ge N$，却不存在任何统一常数 $N$ 同时覆盖 $x = N + 1$。
4. **网格族一致逆稳定与发散增益无穷族反例**：将上述量词次序投射至网格加密族 $k \in \mathbb{N}$，`UniformMeshConvergenceSpec` 要求存在**独立于网格指标 $k$ 的单一单调保零增益函数** `unifGain`，方能由 `CaeAxioms.Core.uniform_mesh_family_error_bound` 推出全域一致误差界 $e_k \le g_{\mathrm{unif}}(b_k)$。反之，若仅在每个固定网格上各自成立逆稳定界 $e_k \le C_k r_k$，即使局部截断残差 $r_k = \frac{1}{k+1} \to 0$，只要稳定性增益因子随加密线性发散 $C_k = k + 1$，误差便恒定停留在 $e_k = 1$ 而绝不趋零（`CaeAxioms.Core.per_mesh_bound_not_uniform_mesh_convergence`，`CAE-L1-0023`）。

## 有限维逼近子空间的正交补误差下界

在降阶建模、有限元或神经网络代理逼近中，无论系数优化达到何种精度，只要候选解受限于既定线性子空间 $V_h$，其相对目标状态的误差便不可能严格低于目标在子空间正交补方向上的固有最佳逼近界（`CaeAxioms.Core.subspace_approx_not_below_best_bound`，`CAE-L1-0024`）。

`CaeAxioms.Witnesses.span_sampling_trapped_in_subspace_orthogonal_complement` 在三维整格上直接给出全局下界证明：设快照张成子空间为 $xy$ 平面 $\{(c_1, c_2, 0)\}$，目标状态为 $(0, 0, 3)$，则对任意系数 $(c_1, c_2) \in \mathbb{Z}^2$，平方距离恒满足

$$c_1^2 + c_2^2 + (0 - 3)^2 \ge 9$$

这一纯 `L1` 正交补下界直接支撑了专题七中的比较参照基线佯谬消解：改进优化器只能逼近该子空间内的最佳投影，绝无法突破由离散基函数本身锁定的固有正交补下界。

## 弯曲约束流形上的切向曲率偏离与法向回缩机制

平坦线性子空间中沿零空间方向的线性步永远停留在子空间上；一旦约束集合是弯曲非线性流形 $\mathcal{M} = \{u \in X \mid C(u) = 0\}$，线性切向更新便立即失效（`CAE-L1-0025`）。

`CoreSignatures.lean` 中的 `ManifoldRetractionSpec` 摒弃将“回缩保流形”内置为前提字段的做法，转而从切向步的二阶曲率展开与法向补偿两个底层生成公理出发：

$$C\bigl(\mathrm{tangentStep}(u, d)\bigr) = C(u) + DC(u)[d] + \kappa(u, d)$$

$$C\bigl(\mathrm{retract}(u, d)\bigr) = C\bigl(\mathrm{tangentStep}(u, d)\bigr) - \kappa(u, d)$$

由这两条生成公理与可消去交换加法群代数，Lean 4.36.0 内核同步证明了一对互补的非平凡定理：
- **切向步偏离定理**（`CaeAxioms.Core.tangent_step_drifts_off_curved_manifold`）：即使起点严格落在流形上（$C(u) = 0$）且更新方向严格位于切空间零核中（$DC(u)[d] = 0$），只要二阶曲率余项非零（$\kappa(u, d) \neq 0$），便必然有 $C(\mathrm{tangentStep}(u, d)) = \kappa(u, d) \neq 0$，线性切向步无一例外会脱离弯曲流形；
- **法向回缩保持定理**（`CaeAxioms.Core.manifold_retraction_stays_on_manifold`）：在相同前提 $C(u) = 0$ 与 $DC(u)[d] = 0$ 下，经法向补偿回缩后曲率余项 $\kappa(u, d)$ 与 $-\kappa(u, d)$ 经群逆元律精确抵消，严格导出 $C(\mathrm{retract}(u, d)) = 0$。

该结构的非空实例直接取自抛物线水平集 $C(x, y) = y - x^2 = 0$：切向步 $(x + \delta,\, y + 2x\delta)$ 留下二阶曲率余项 $-\delta^2$，精确抛物回缩 $(x + \delta,\, y + 2x\delta + \delta^2)$ 恰好将其抵消；与之呼应，`CaeAxioms.Core.curved_parabola_chord_off_manifold_counterexample` 亦给出弦中点脱离见证：抛物线上两点 $(-1, 1)$ 与 $(1, 1)$ 的弦中点 $(0, 1)$ 满足 $1 \neq 0^2$。

此外，在涉及非线性约束与斜率限制器的隐式求解中，光滑性同样不可省略。`CaeAxioms.Witnesses.nonsmooth_limiter_newton_two_cycle_witness` 以分段符号跳变映射 $N(x) = -1\ (x \ge 0)$、$N(x) = 1\ (x < 0)$ 见证：非光滑斜率跳变可使无阻尼牛顿更新在 $1 \mapsto -1 \mapsto 1$ 之间陷入二周期极限环而永不收敛。

## 精确算术与近似舍入载体的结合律破缺

实数或整数加法满足结合律 $(a + b) + c = a + (b + c)$，但在有限字长浮点或饱和截断算术载体上，只要三元运算存在非零结合间隙 `assocGap`，结合律即告失效（`CaeAxioms.Core.approx_add_nonzero_gap_breaks_assoc`，`CAE-L1-0026`）。

`CaeAxioms.Witnesses.nonassoc_rounding_breaks_reflection_symmetry` 采用界限为 $[-4, 4]$ 的饱和截断加法 $\oplus$ 构造极简整式见证：精确整数下 $((3 + 3) + (-3)) = (3 + (3 + (-3))) = 3$ 严格相等；而截断载体下 $(3 \oplus 3) \oplus (-3) = 4 \oplus (-3) = 1$，改换括号次序后 $3 \oplus (3 \oplus (-3)) = 3 \oplus 0 = 3 \neq 1$。沿消解轴 `carrier_exact_vs_float` 区分精确数学载体与含舍入截断的近似计算载体，即可理解为何在精确公式层面严格对称的离散格式，在并行归约重排或低精度累加下仍会出现非零对称性破缺。
