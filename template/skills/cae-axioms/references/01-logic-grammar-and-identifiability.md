# 逻辑根基、五级语法词类、四态逻辑与可辨识性参考手册

本手册说明十四扇区（`1+5+6+2` 四环架构）三维单向无环公理图的第 0 环纯逻辑根扇区（`logic_identifiability`）及贯穿底线“可知与不可知边界（`knowability`）”。纯逻辑根扇区的所有概念与定理均以纯类型论与集合映射陈述，零建模假设（`H`），**严禁引入 `Int`、`Nat`、`Bool` 等具体算术载体**，亦不预设任何物理时空或离散网格结构。

## 一、逻辑推理四态与爆炸原理

在三维单向无环公理图中，任意节点组合或起点至终点之间的逻辑关系严格区分为四态，并由四环三级全序防倒灌规则（`anti_backflow_rules`）约束跨环依赖方向：

1. **无矛盾单向多路径（可接受并支持交叉汇合）**：从起点到终点可存在多条跨扇区有向推导路径（每条边均满足 `topo_depth(u) < topo_depth(v)`，前提永不循环成为自身推论），且整条推导链上累积的联合假设锥不含互斥冲突对。
2. **认识论不完备断口（`epistemic_gaps`，4 处未闭合科学边界）**：当两理论或命题间缺乏公认无争议的基础科学桥接定律或超越可预测视界时，记入 `epistemic_gaps`，表现为语义待定（`SemanticallyUndetermined`：同时存在满足理论且使目标成立的模型与使目标不成立的模型），覆盖广义相对论与量子力学统一边界、一般非线性连续 DAE/PDE 全局解唯一性（系统类二阶 `HasUniqueSolution` 语义待定 `dae_pde_system_class_uniqueness_undetermined` 与单个多解系统内一阶特定解点态身份待定 `dae_pde_zero_residual_uniqueness_undetermined`）及相对连续精确解误差断口、正李雅普诺夫混沌超视界点态轨线断口，以及微观多体第一性原理与宏观连续闭合跨尺度断口（导向宏观正测度闭合连续框架相对完备价值取舍假设并单列残余模型形式偏差）。
3. **已证数学非蕴涵（`proven_non_entailments`，6 处已构造性证否的逆推关系）**：当数学上早已构造性证否从起点逆推终点——包括非凸泛函局部一阶驻点非全局最优、正权离散求积节点非负非连续内点全域非负、有限维边缘投影测度同像非全路径概率测度律、有限孔径与有限观测窗数据吻合非未适定或混沌系统真值确认、固定步长光滑渐近高阶收敛非奇异摄动小参数双极限一致高阶收敛，以及局部核心算子单步低复杂度非含态制备或细网格遍历与有限孔径读出的全链路端到端加速——则独立归入 `proven_non_entailments` 并显式关联可替代的严谨证书链，严禁与未闭合的基础科学断口混同。断口与非蕴涵登记项均须满足两端继承假设锥联合不含互斥对，否则按互斥冲突处理。当图对查询既无正向有向推导路径、无联合互斥冲突，亦非直接登记的 `epistemic_gaps` 或 `proven_non_entailments`（含增强前提后的后代节点对）时，统一返回待证无路径状态 `UNPROVEN_NO_GRAPH_PATH`：图中无正向有向路径仅表示当前受管公理图内尚未建立推导链，绝不等同于逻辑独立（`RoleIndependent`），严禁将无图路径外推为已证独立或非蕴涵。
4. **逻辑互斥冲突（`mutex_hypotheses`，6 组同作用域触发爆炸原理而严禁共现的前提对）**：由 `CaeAxioms.Core.incompatible_hypotheses_explode` 形式化：若两条前提谓词的合取在论域上不可满足（`Unsat M (WithProp M H1 H2)`），而在同一模型、同一作用域与单条推导链中同时断言二者成立，则可由此导出任意命题 $Q(m)$，整条推演链失去真值辨别力。六组互斥前提对涵盖有源动态弯曲度规与无源刚性平直背景、量子投影测量反作用与经典零反作用只读通道、正李雅普诺夫混沌发散与全域无视界一致收缩（同轨线互斥见 `positive_lyapunov_and_global_contraction_inconsistent`）、光滑零二次变差路径与布朗正二次变差路径、静态平衡统计系综最小正样本测度下界与零测度点态极限本构直接代入，以及直积叶状伽利略刚性零曲率度规与有源动态弯曲时空度规。词表核验、案例库核验、相继式演算核（`check-ir`）与文稿核对（`audit-doc`）均对同一作用域（或任一侧处于默认全局 `domain_scope: "global"` 的重叠子区域）内的互斥前提对执行常驻阻断（`CHAIN_HYPOTHESIS_CONTRADICTION` 与 `CASE_HYPOTHESIS_CONTRADICTION`）；在多尺度分域耦合场景中，显式声明于互不相交非全局子区域（`domain_scope: "<子区域>"`）的分支经分域隔离校验后合法放行。

## 二、量词次序、七分条件角色与商映射可辨识

- **全称量词论域反变性与异类量词次序**：子集上的全称命题不能反向推出超集上的全称命题（`forall_domain_antitone`）；存在全称可单向推出全称存在（`exists_forall_implies_forall_exists`），反之不成立（逐点稳定不能自动升格为一致稳定）。
- **目标相关七分条件角色律**：给定明确目标命题 $T$ 与候选条件 $C$，在通过 `ObjectiveRoleSpec`（`cond_sat`、`not_cond_sat`、`target_sat`、`not_target_sat`）排除恒真与恒假退化情形后，由 `objective_role_exhaustive_and_independent_exclusive` 证得三项结论：其一，任何非退化候选条件相对目标至少落入以下七类角色之一：充分必要（`RoleEquiv`）、仅单向充分（`RoleSufficientOnly`）、仅单向必要（`RoleNecessaryOnly`）、单向否决（`RoleVetoOnly`）、互补否决（`RoleComplementaryVeto`）、否定单向确立目标（`RoleNegEstablishes`）或逻辑独立（`RoleIndependent`），即七类穷尽；其二，充分（$C \models T$）或必要（$T \models C$）与否决（$C \models \neg T$）或否定确立（$\neg C \models T$）两两组合所得的四组蕴涵均不能同时成立；其三，逻辑独立与其余六类角色互斥。定理未单列七类角色两两互斥，但由第二、三项结合各角色定义中的否定合取可直接推出。进一步由 `necessary_only_countermodel_and_branch_equiv_completion` 证得：凡处于 `RoleNecessaryOnly` 的条件必存在反例模型；显式联立一个由目标蕴涵、且与该条件合取后蕴涵目标的选支前提 $G$ 后，合取条件 $C \wedge G$ 可升格为 `RoleEquiv`。同一条件针对不同目标命题可具有完全不同的逻辑角色，必须先锁定目标命题再判角色。
- **商映射拉回、多跳前提剥离与多对一不可区分性**：任何有损观测量（标量聚合、降维投影、一阶驻点残差归零）均可视为多对一商映射 $q$；仅经 $q$ 观测到的性质只能辨别拉回等价类，无法在同像纤维内区分彼此相异的原像状态。进一步由 `MultiHopPremiseStrippingSpec` 与 `multi_hop_premise_stripping_breaks_entailment` 证得，一手双前提结论经多跳转述逐级剥离限定条件后即退化为语义待定乃至全域断言被反驳。
- **载体勘误独立性（`carrier_erratum`）**：符号排版误植、题注错位、单位或分母抄写笔误与原文目标命题的逻辑真值彼此独立（`target_truth_impact: "independent"`），须登记为勘误修正而非伪造逻辑证伪。

## 三、带类型相继式演算核与反例三级作用域

- **推导图与前提赤字**：`check-ir` 对 `typed_sequent_dag_ir_v1` 执行端口 $\alpha$-全等校验、23 项标准逻辑与等式规则检查及保守函数唯一性校验，计算前提赤字 $\Delta_{\mathrm{deficit}} = \Gamma_{\mathrm{actual}} \setminus \Gamma_{\mathrm{claimed}}$ 并输出降格相继式。
- **图原生范围策略与分域互斥隔离（废除旧层号硬编）**：IR 可按需声明 `logic_root_only: true`（强制全部词条与内置定理限于 `logic_identifiability`）、`pure_math_only: true`（禁止引入任何 `H` 类经验或建模假设）、`allowed_hypotheses: [...]`（声明显式假设锥白名单，支持带 `domain_scope: "<子区域>"` 的子域限定项）以及顶层或步骤级 `domain_scope: "<子区域>"`（允许互不相交的非全局子区域分域挂载互斥前提，同时对同子区域或与 `domain_scope: "global"` 重叠的共现常驻执行爆炸阻断）。
- **反例三级作用域**：严格区分否定目标命题本身（`target_claim`）、仅否定辅助中间引理（`intermediate_lemma`）与开放前提未闭合见证（`open_premise_guard`）；声明式有限反模型仅在 `scope = declared_finite_model` 下有效，严禁向无限论域无声外推。

## 四、五级语法词类与单源内容寻址

| 词类 | 语法职责 | 受控约束 |
| --- | --- | --- |
| `G1` | 逻辑联结词与量词 | 限于受控词表，禁用含混过渡词 |
| `G2` | 集合、结构与映射承载名词 | 须绑定显式多态结构签名 |
| `G3` | 性质与关系谓词 | 明确参数类型与绑定关系 |
| `G4` | 介词与作用域标记 | 禁用含混范围修饰语 |
| `G5` | 完整定理与建模假设陈述 | 所有参数与约束变元必须全部受绑 |

每条概念的唯一内容寻址标识 `cid`（`h_<12hex>`）由词类（`gclass`）、正向构造概念类别（`P`、`D`、`T`、`H`）、原始种键（`seed_key`，仅 `P` 类）、规范化参数（`params`）、直接前提（`conditions`）、待定槽（`unspecified`）、受控定义词元（`def_tokens`）及声明式 `lean_sig` 确定性哈希生成，不含展示分类标签，亦不依赖任何仓库手工层号。
