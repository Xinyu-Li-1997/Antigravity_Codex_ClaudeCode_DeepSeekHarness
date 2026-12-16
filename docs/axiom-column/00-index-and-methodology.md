---
article_id: "CAE-COL-00"
title: "总序：四层单向正交架构、三条纵向演绎母线与表观佯谬消解法"
mechanisms:
  - quantifiers_and_roles
  - quotient_and_errata
  - convexity_and_positivity
  - subspace_and_splitting
  - manifold_and_convergence
  - balance_and_jump
  - closure_and_scale
  - vv_and_lifecycle_cost
layers:
  - L0
  - L1
  - L2H
  - L2E
concept_cids:
  - h_b208e7968166
  - h_ae16b9b4284e
  - h_a7ad94762d48
  - h_6f920ef8e7c7
  - h_c444c64c1291
  - h_ba5c98464329
  - h_87e6701b807f
  - h_b19b40128d1c
  - h_07980f436d3d
  - h_54e3924d2129
  - h_c4e01dfa8e3f
  - h_35adf4d3a941
case_ids:
  - CAE-L0-0001
  - CAE-L0-0008
  - CAE-L0-0013
  - CAE-L1-0002
  - CAE-L1-0011
  - CAE-L1-0026
  - CAE-L2H-0002
  - CAE-L2H-0012
  - CAE-L2E-0006
  - CAE-L2E-0008
lean_theorems:
  - CaeAxioms.Core.forall_domain_antitone
  - CaeAxioms.Core.exists_forall_implies_forall_exists
  - CaeAxioms.Core.subspace_orthog_sum_zero
  - CaeAxioms.Core.nonzero_commutator_breaks_operator_exchange
  - CaeAxioms.Core.objective_role_exhaustive_and_independent_exclusive
  - CaeAxioms.Core.carrier_erratum_not_refutes_target
  - CaeAxioms.Core.adjacent_control_volume_flux_cancels
  - CaeAxioms.Core.amortized_lifecycle_cost_bounds
verification_status: "KERNEL_VERIFIED"
---

# 总序：四层单向正交架构、三条纵向演绎母线与表观佯谬消解法

本汇编记录 `cae-axioms` 形式化核验体系的八项机制规格、构造性反模型见证与佯谬坐标分解表，与上位公理规则手册形成严格单源分工。

## 一、单源职责分工

| 文件位置 | 职责范围 | 机械核验入口 |
| --- | --- | --- |
| `template/skills/cae-axioms/references/layer{0,1,2h,2e}-*.md` | 各层语境、推理规则、前提赤字公式、七分条件角色判定矩阵、多态签名与禁入边界 | `cae_axioms.py verify` |
| `docs/axiom-column/01..07.md` | 八项机制的形式签名、纵向推导关系、构造性反模型坐标分解表与核验判据 | `cae_axioms.py verify-column` |
| `template/skills/cae-axioms/cases/packs/*.jsonl` | 66 个五元原子案例单源数据（编译为 `cases/cases.jsonl`） | `cae_axioms.py verify-cases` |
| `template/skills/cae-axioms/lean/*.lean` | 固定版本 Lean 4.36.0 三内置模块（181 条公开定理、45 个结构体）与单内核重放审计器 `KernelAudit.lean` | `cae_axioms.py audit-lean --run-lean` |
| `runtime/axioms/sequent_engine.py` | 带类型相继式推导图拼装、前提赤字清算、受控词表与层级边界桥接、声明有限反模型求值与翻译保真包导出 | `cae_axioms.py check-ir`、`export-packet` |

## 二、四层单向偏序、防早绑开放端口演绎阶与载体隔离边界

全库覆盖 75 条现役受控概念与 4 条 `X` 隔离禁用词（共 79 条），按“防早绑最小生成元定阶、开放端口本构无损插入与只读观测零回灌”组织为十四级演绎子层（`L0.1→L0.3`、`L1.1→L1.2` 纯代数零几何早绑、`L1.3→L1.4` 无物理区域与一致收敛、`L2H.1→L2H.3` 开放端口收支至末端叶节点、`L2E.1→L2E.4` 只读观测零回灌与全成本评测），由 `KernelAudit.lean` 的 `decl_used_constants` 与 `lexicon_engine.py` 在内核重放时逐声明校验无反向依赖：

$$\mathrm{L0} \longrightarrow \mathrm{L1} \longrightarrow (\mathrm{L2H} \parallel \mathrm{L2E}) \longrightarrow \mathrm{L3}$$

| 层级 | 形式载体与依赖限制 | 代表定理与案例索引 |
| --- | --- | --- |
| `L0` | 仅含一阶逻辑、集合与映射；主声明零出现 `Int`、`Nat`、`Bool` 等具体算术载体 | `CaeAxioms.Core.forall_domain_antitone`（`CAE-L0-0001`）、`CaeAxioms.Core.objective_role_exhaustive_and_independent_exclusive`（`CAE-L0-0008`）、`CaeAxioms.Core.carrier_erratum_not_refutes_target`（`CAE-L0-0013`） |
| `L1` | 多态有序值域、可消去交换加法群与交换整环；具体类型 `整数` 仅保留在 `L1` 末尾作非空性与反例见证，不作为任何上位或同层依赖 | `CaeAxioms.Core.subspace_orthog_sum_zero`（`CAE-L1-0011`）、`CaeAxioms.Core.nonzero_commutator_breaks_operator_exchange` |
| `L2H` | 连续介质与多物理场可选建模假设（`H` 类），每条假设显式声明待定变元，与 `L2E` 互不引用 | `CaeAxioms.Core.adjacent_control_volume_flux_cancels`（`CAE-L2H-0002`） |
| `L2E` | 商映射辨识、受控消融、标定确认分离与多查询全周期成本核算，与 `L2H` 互不引用 | `CaeAxioms.Core.amortized_lifecycle_cost_bounds`（`CAE-L2E-0008`） |
| `X` | 隔离缺乏态函数唯一性或无法闭合方程的含混词（`热力学熵`、`热力学第一性原理`、`无黏熵条件`、`定性跨尺度极限自动导出`），禁止入前提 | 由 `verify` 与 `audit-doc` 硬拦截 |

各层语境规则与禁入细则见上位规格手册 `template/skills/cae-axioms/references/layer{0,1,2h,2e}-*.md`，本文不再重复展开。

## 三、三条纵向演绎母线总览

| 母线 | 上位根签名与定理 | 下位实例化方向 | 关联代表案例 |
| --- | --- | --- | --- |
| **母线 A（量词与双极限次序不可逆）** | `L0`：`CaeAxioms.Core.exists_forall_implies_forall_exists`（$\exists y\,\forall x \Rightarrow \forall x\,\exists y$，反向不可逆） | `L1` 逐点收敛与一致收敛分离、网格族发散增益反例；`L2H` 两相流全平衡声速 $c_e$、Wood 声速 $c_W$ 与纯相冻结声速 $c_f$ 三类极限分离 | `CAE-L2H-0012` |
| **母线 B（检验子空间加性残差正交与边界配对）** | `L1`：`SubspaceResidualPairing`（`CaeAxioms.Core.subspace_orthog_sum_zero`）与交换加法群反对称对消 | `L1` 常数模态入检验空间导出离散守恒、缺失常数模态导致界面对消但全局不守恒、单光滑片边界差导出分片跳跃充要恒等式与正交补误差下界 | `CAE-L1-0011` |
| **母线 C（非交换算子复合与交换子余项）** | `L1`：`OperatorCommutatorSpec`（`CaeAxioms.Core.nonzero_commutator_breaks_operator_exchange`） | `L1` 步后显式滤波引起不动点步长漂移、零阶单步方程未改写但多步耦合轨迹分叉、二维鞍点近似压力算子残差归零但速度散度非零 | 见专题四 |

## 四、五元案例分类与相继式裁定映射

全库 66 个原子案例采用五元互斥分类，与 `sequent_engine.py`（`check-ir`）的自动裁定状态一一对应：

| 案例类别 | 形式定义与边界约束 | 对应 `check-ir` 或内核裁定状态 |
| --- | --- | --- |
| `positive`（正例） | 显式前提与可选假设完备、无前提赤字且经对象级证明核验的定理 | `KERNEL_VERIFIED` 或 `GRAPH_TYPECHECKED_UNCOMPILED` |
| `counterexample`（反例） | 须锁定三级作用域之一：`target_claim`（反驳主目标）、`intermediate_lemma`（仅否定中间引理）、`open_premise_guard`（开放前提不满足的防卫样本） | `REFUTED_BY_COUNTERMODEL`（`target_claim`）或 `countermodel_scope = open_premise_guard` |
| `fallacy`（谬误） | 锁定六类失效位置：前提缺口、推理跳跃、论域越界、靶标错归、主张漂移、多因子混杂 | `PREMISE_DEFICIT_DETERMINED`、`ILL_FORMED_GRAPH` 或 `REFUTED_DEPENDENCY` |
| `paradox`（表观佯谬） | 两个局部成立命题沿显式消解轴定位隐藏坐标切换（例如 `CAE-L1-0002` 不连通凸域、`CAE-L1-0011` 检验空间常数模态、`CAE-L1-0026` 精确与舍入算术载体、`CAE-L2E-0006` 比较参照基线） | 分解为两条带不同显式定义域条件的无矛盾降格相继式 |
| `carrier_erratum`（载体勘误） | 排版笔误、分母混写或题注错配，依据 `CaeAxioms.Core.carrier_erratum_not_refutes_target`（`CAE-L0-0013`）与目标真值隔离 | 独立登记载体修订，禁止升格为 `REFUTED_BY_COUNTERMODEL` |

## 五、分册索引

1. [专题一：量词次序、七分条件角色、上下位反驳界与载体勘误隔离](01-quantifiers-roles-and-hierarchy.md)（`L0`）
2. [专题二：反对称代数对消、子空间残差正交与分片边界跳跃恒等式](02-subspace-conservation-and-galerkin.md)（`L1` 母线 B）
3. [专题三：连通凸域 Jensen 偏差、求积节点采样正性与单元内点振荡下冲](03-convexity-jensen-and-positivity.md)（`L1` 凸性与正性）
4. [专题四：非交换算子复合、步后分裂不动点漂移与二维鞍点散度分解](04-splitting-fixed-points-and-saddle.md)（`L1` 母线 C）
5. [专题五：量词次序与网格族一致稳定、弯曲流形曲率回缩及非结合舍入破缺](05-manifolds-convergence-and-float.md)（`L0` 与 `L1` 母线 A 及非线性载体）
6. [专题六：无伽利略依赖控制体平衡、运动奇异面跳跃与多相三类声速极限](06-continuum-jump-closure-and-scale.md)（`L2H`）
7. [专题七：商映射同像不可区分、多因子受控消融、强基线覆盖与多查询摊销](07-lossy-representations-ablation-and-fair-cost.md)（`L2E`）
