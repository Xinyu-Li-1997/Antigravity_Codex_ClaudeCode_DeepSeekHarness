---
name: cae-axioms
description: >-
  面向数理逻辑、纯数学基础、测度随机、时空相对论、量子非对易、理性力学、平衡统计热力学、混沌跨尺度与有限机器求积载体的受控术语与三维单向无环公理图核验技能（14 扇区 `1+5+6+2` 四环架构 × 4 贯穿底线），提供带类型相继式前提赤字与爆炸阻断演算（`check-ir`、`export-packet`）、五元十分册案例库、离线三维全貌视图、文稿前提审计、课题 `.cae/project_anchors.md` 四节指针核验（`audit-anchors`）及 Lean 4.36.0 内核重放。仅在形式化核验、核心推导审查或点名重整课题活档案时加载；常规软件工程维护与非公理核验任务勿加载。
---

# 受控术语、三维单向公理图与活档案治理技能

本技能用于核查科学计算、理论物理建模、连续介质力学与数值离散推导中的概念定义、前提假设、表观佯谬、认识论不完备断口与逻辑互斥冲突，并支撑双层活档案（上游公共公理库与下游课题 `.cae/project_anchors.md`）的点名重整与确定性审计。公理图体系与配置仓库本身的运行期代码完全解耦，本仓库的 `l0_core` 至 `l3_meta` 仅是有限上下文有损信道与有限状态机约束下的一条具体工程应用逻辑链。平时不自动改写任何活档案，也不注册常驻钩子。

## 设计原则

1. **三维单向无环图（废除仓库手工层号）**：
   - **纵轴 $Z$（`topo_depth`）**：由依赖图自动计算的严格单向拓扑深度，保证每条推导边满足 $\mathrm{topo\_depth}(u) < \mathrm{topo\_depth}(v)$，零循环定义，前提永不循环成为自身推论；网格与离散求积载体（`正权离散求积载体假设`）自然延迟至深层 $Z=5$ 作为众多可选离散实现之一。
   - **水平面 14 个呈 `1+5+6+2` 四环架构、可交叉调用的学科扇区（`facets`）**：第 0 环纯逻辑根（`logic_identifiability`，零假设且零 `Int`、`Nat`、`Bool` 算术载体）；第 1 环纯数学与测度基础五扇区（代数算子与局部预层 `algebra_operator`、微分流形与度规张量 `diff_geom_measure`、测度论与滤子鞅及随机微分方程 `measure_stochastic`、参数流形与广义非线性规划 `param_manifold_nlp`、泛函赋距空间 `functional_metric_space`）；第 2 环时空物理、正交双支线与连续演化六扇区（广义相对论与叶状动态时空度规 `relativity_spacetime`、量子非对易投影 `quantum_operator`、支线 A 理性力学开放端口 `rational_mechanics`、支线 B 平衡统计热力学与强度状态 `statistical_thermodynamics`、混沌跨尺度 `chaos_multiscale`、双支线交汇的连续 DAE/PDE 残差系 `continuous_dae_pde`）；第 3 环晚绑定有限计算机器与可识别偏差确认二扇区（冯·诺依曼有限计算机器 `finite_machine_arith`、晚绑定求积载体与全局 $C^0$ 连续参考空间及五层可识别偏差窗口 `carrier_poly_vv`）。词表仅收纯正 `P`、`D`、`T`、`H` 现役概念，不设 `X` 隔离含混词。
   - **4 条底层贯穿底线（`throughlines`）**：可知与不可知边界（`knowability`）、有限计算机器与多项式收拢（`finite_machine`）、分层可识别偏差、可测残差与全局 $C^0$ 连续参考空间（`error_residual`）、合格证书达标与全生命周期成本（`cost_vs_cert`）。
   - **四环三级全序防倒灌（`anti_backflow_rules`）**：其一，第 1 环五个数学与测度随机基础扇区严禁混挂或反向依赖第 2 环物理统计演化与第 3 环离散载体（其中纯数学核心四扇区零 `H` 类假设）；其二，理性力学支线 A 与平衡统计热力学支线 B（无宏观时间演化算子）在上游对称正交，支线 B 严禁混挂或反向依赖时空演化、量子算子、理性力学、混沌及连续偏微分演化，支线 A 亦严禁混挂或反向依赖平衡统计热力学；其三，全部 12 个上游非离散载体扇区的全部词类（`P`、`D`、`T`、`H`）严禁反向依赖有限机器舍入或离散求积载体；受控词表严禁登记具体整数载体，具体算术载体 `Int` 仅用于 Lean `Nonempty` 与 `CaseWitnesses.lean` 算术见证。
2. **严格区分四态逻辑判定与爆炸原理**：
   - **无矛盾单向多路径**：起点到终点允许存在多条跨扇区有向路径并支持交叉汇合，前提是联合假设锥无自相矛盾。
   - **认识论不完备断口（`epistemic_gaps`，可接受且非矛盾）**：当跨体系缺乏公认桥接定律（共 4 处：广义相对论与量子力学统一边界、一般非线性 DAE/PDE 解唯一性与相对连续精确解误差边界、混沌超可预测视界长时点态轨线、微观多体第一性原理与宏观连续闭合跨尺度断口），以语义待定与断口显式标示，既不伪造闭合结论，也不误判为矛盾。
   - **已证数学非蕴涵（`proven_non_entailments`，存在严格构造反例）**：对已证单向不可推的对偶边界（共 6 处：广义非线性规划局部一阶驻点 $\nvdash$ 全局最优、有限正权求积节点正性 $\nvdash$ 连续内点非负、有限维边缘投影测度同像 $\nvdash$ 非平稳扩散全路径概率律、有限孔径与有限观测窗数据吻合 $\nvdash$ 未适定或混沌系统真值确认、固定步长光滑渐近高阶收敛 $\nvdash$ 奇异摄动小参数双极限一致高阶收敛、局部核心算子单步低复杂度 $\nvdash$ 含态制备或细网格遍历与有限孔径读出的全链路端到端加速），单独标示为已证非蕴涵并指引补齐独立前提证书。
   - **逻辑互斥冲突触发爆炸原理（`mutex_hypotheses`，严禁共现）**：依据 `CaeAxioms.Core.incompatible_hypotheses_explode`（$H_1 \land H_2 \vdash \bot \vdash \forall Q$），有源动态弯曲度规与无源刚性平直时空背景、量子投影反作用与经典零反作用只读通道、正李雅普诺夫跨尺度发散与全域无视界一致收缩、光滑有界变差零二次变差路径与布朗粗糙路径非零二次变差、静态平衡统计系综最小正样本测度下界与零测度点态极限本构直接代入、直积叶状伽利略刚性零曲率度规与有源动态弯曲时空度规共 6 组登记为互斥前提对；任一推导链、案例或自定义组合同时包含互斥前提时立即触发阻断。
3. **带类型相继式演算核与单源 Lean 4.36.0 内核重放**：
   - 内置 `scripts/sequent_engine.py` 对 `typed_sequent_dag_ir_v1` 执行端口 $\alpha$-全等拼装、23 项标准逻辑与等式规则检查、保守函数 `exists_unique` 检查、前提赤字清算与降格相继式生成、声明式有限模型求值（严格限定 `scope = declared_finite_model`）及净室保真包导出（`export-packet`）。
   - 废除旧版刚性 `layer_scope`，改用图原生策略：`logic_root_only`（纯逻辑根隔离）、`pure_math_only`（零 `H` 假设隔离）、`allowed_hypotheses`（显式假设锥白名单）与常驻爆炸原理阻断（`CHAIN_HYPOTHESIS_CONTRADICTION`）。
   - 词表声明式 `lean_sig` 单源确定性导出为宇宙多态的 `lean/GeneratedLexicon.lean`，与 `lean/CoreSignatures.lean`、`lean/CaseWitnesses.lean` 及可选外部课题模块（`--target <Mod>=<File.lean>`）一并交由固定版本 Lean 4.36.0 与 `lean/KernelAudit.lean` 执行内核重放，要求零自定义全局公理、零隐式参数、零孤立死字段、零未使用前提、纯逻辑根零算术载体污染、全部归纳结构配齐公开零前提 `Nonempty` 见证，并核对词表依赖与内核 `decl_used_constants` 一致。
4. **诚实定位与标准公理披露**：本技能用于前提显式化、防倒灌、分步推导赤字清算、表观佯谬消解、认识论断口标识与爆炸冲突拦截，不替代具体偏微分方程的分析适定性证明或独立物理实验确认。Lean 4.36.0 内核重放仅允许标准经典公理 `propext`、`Classical.choice` 与 `Quot.sound`，严禁任何自定义公理。

## 概念类别与五元十分册案例分类

| 概念类别 | 含义 | 核心约束 |
| --- | --- | --- |
| `P` | 原始概念 | 位于拓扑深度最浅处，无上游定义句；词表禁止登记具体整数或布尔算术载体 |
| `D` | 等价缩写定义 | 纯定义性简写，不引入新的物理或经验假设 |
| `T` | 已证定理 | 显式绑定已核验公开定理，明确直接前提与不可跳步结论 |
| `H` | 可选建模假设 | 严禁进入纯逻辑根或纯数学无假设推演，必须列出待定项 `unspecified`，且受互斥爆炸与四环三级防倒灌检查 |

Schema v2 机制案例库按**五元互斥形态（`kind`）**组织为十个平铺跨学科机制分册（上游源码位于仓库 `cases/packs/01..10_*.jsonl`，经 `export-cases` 单源编译为 `cases/cases.jsonl`，编号统一为 `CAE-AX-0001..`）：

| 案例形态（`kind`） | 逻辑定位 | 必备专属结构化字段 |
| --- | --- | --- |
| `positive` | 完整前提下的正向有效定理或可满足构造 | `mechanism_pack`、`verification_status` |
| `counterexample` | 在规定作用域内否定过强命题的有限或无穷构造性见证 | `countermodel_scope`（三级：`target_claim`、`intermediate_lemma`、`open_premise_guard`）与非空 `missing_premises`、`repair` |
| `fallacy` | 违反单向逻辑、量词次序或评价准则的推理错误 | `failure_locus`（六类：`premise_gap`、`inference_leap`、`domain_overreach`、`target_misattribution`、`claim_drift`、`confounded_factors`）与非空 `missing_premises`、`repair` |
| `paradox` | 两个貌似矛盾但各自在其显式前提下成立的表观冲突 | `paradox_anatomy`（含 `thesis_a`、`thesis_b`、十三类受控 `resolution_axis` 之一、`thesis_a_valid_under`、`thesis_b_valid_under`、`resolution`）与非空 `repair` |
| `carrier_erratum` | 符号误植、题注误贴、量纲或分母混写、引语抄录偏差等承载介质勘误 | `erratum_kind`（四类）、`target_truth_impact: "independent"` 与非空 `repair` |

## 常用命令行入口

在任意课题目录中可直接运行以下已绑定 Python 3.14 的命令：

```{{SHELL}}
# 1. 核验三维单向无环受控词表、爆炸原理规则、认识论断口、已证非蕴涵、参考手册引用与五元十分册案例库（自动联检同级 cases.local.jsonl）
{{AXIOMS_CMD}} verify
{{AXIOMS_CMD}} verify-cases
{{AXIOMS_CMD}} verify-references

# 2. 按自然语言（支持分词去后缀容错与案例命中概念闭包回填）、五类形态、十大机制分册或十三类佯谬消解轴检索子图与案例
{{AXIOMS_CMD}} slice --query "全局连续参考空间与界面跳变"
{{AXIOMS_CMD}} slice --kind paradox --limit 15
{{AXIOMS_CMD}} slice --pack sheaf_manifold_riemann_and_sde --limit 12

# 3. 核对科研正文与配套 .lexlock.json（含互斥前提爆炸、反例三级作用域越权与形式化声明未验证拦截）
{{AXIOMS_CMD}} audit-doc --doc draft.md --lexlock draft.lexlock.json --render-table

# 4. 核验课题活档案 .cae/project_anchors.md 的元数据、四节结构、相对指针与易老化计数
{{AXIOMS_CMD}} audit-anchors --file .cae/project_anchors.md --repo-root .

# 5. 单源校验导出文件、离线三维交互全貌视图，并调用 Lean 4.36.0 执行三模块内核重放与依赖一致核对
{{AXIOMS_CMD}} export-lean --check
{{AXIOMS_CMD}} export-panorama --check
{{AXIOMS_CMD}} audit-lean --run-lean

# 6. 审计外部课题自定义 Lean 4.36.0 定理文件（须仅导入 Init 与内置三模块）
{{AXIOMS_CMD}} audit-lean --run-lean --target ProjectCheck=proofs/ProjectCheck.lean

# 7. 上游仓库维护专用：平铺十分册单源编译核验与专栏十篇核验
{{AXIOMS_CMD}} export-cases --check
{{AXIOMS_CMD}} verify-column

# 8. 按需导出含本机 cases.local.jsonl 的离线三维可拖动全貌 HTML（默认全收起 14 宏簇、支持一键回到初始视角与逻辑边和参数边分离）
{{AXIOMS_CMD}} export-panorama --include-local --output .cae/axiom-panorama.html

# 9. 带类型相继式推导图核验（9 组内置自测含爆炸原理与假设锥检查）、前提赤字清算与保真包导出
{{AXIOMS_CMD}} check-ir --self-test
{{AXIOMS_CMD}} check-ir --ir derivation.ir.json --project-root . --run-lean --output-md report.md
{{AXIOMS_CMD}} export-packet --ir derivation.ir.json --project-root . --output-dir ../faithfulness-packet
```

## 向用户呈现全貌视图定位链接

出现下列任一情形时，在汇报末尾附上全貌视图定位链接，供用户在浏览器中人工核对：

1. `slice`、`check-ir` 或 `audit-doc` 的结论涉及具体概念 CID 或案例编号；
2. 发现互斥前提冲突、认识论不完备断口或已证数学非蕴涵；
3. 用户要求查看公理图。

先在课题目录导出视图（需纳入本机 `cases.local.jsonl` 时追加 `--include-local`）：

```{{SHELL}}
{{AXIOMS_CMD}} export-panorama --output .cae/axiom-panorama.html
```

再给出以下两种链接之一，检索词含中文或空格时须先做 URL 编码：

- `file:///<课题绝对路径>/.cae/axiom-panorama.html#q=<检索词>`：检索词可为概念名、CID、Lean 定理名或案例编号，唯一命中时自动展开并选中该节点；
- `file:///<课题绝对路径>/.cae/axiom-panorama.html#pair=<起点 CID>,<终点 CID>`：自动设定起止节点并给出四态裁定。

网页内“使用说明”按钮提供读图与操作要点；完整说明见上游配置仓库 `docs/axiom-machine-guide.md`。

## 反稻草人与防越权保真核查清单

1. **原文目标结论锁定**：先逐字摘录作者实际声称的目标命题与适用前提，核对反例属于 `target_claim`、`intermediate_lemma` 还是 `open_premise_guard`，严禁以中间引理反例充当目标证伪。
2. **载体勘误与逻辑谬误隔离**：排版笔误、公式错行或题注误贴一律登记为 `carrier_erratum`（`target_truth_impact: "independent"`），不得据此宣称核心定理为假。
3. **区分认识论断口与逻辑矛盾**：缺乏跨体系桥接定律仅标示为认识论不完备断口；唯有合取不可满足的互斥前提同链共现方才触发爆炸原理阻断。
4. **诚实验证等级标注**：`KERNEL_VERIFIED` 仅授予经 Lean 4.36.0 `KernelAudit.lean` 编译重放通过的定理；声明式有限模型求值结果严格限定 `scope = declared_finite_model`。

## 双层活档案定期点名重整规程

活档案分为两层：**上游公共层**（本技能 `lexicon/`、`cases/`、`lean/`，零课题专属参数）与**下游课题层**（课题仓库 `.cae/project_anchors.md` 四节正本）。仅在用户明确点名重整时按三步流程执行：

1. **固定时间窗增量盘点**：记录本次 `scan_until`（带时区 ISO-8601 时间戳），按 `sync -> status -> since` 顺序盘点本课题发言与 `.agents/subagent_receipts/` 回执：
   ```{{SHELL}}
   {{HISTORY_CMD}} sync
   {{HISTORY_CMD}} status
   {{HISTORY_CMD}} since --after 2026-12-01T00:00:00Z --until 2026-12-17T00:00:00Z --cwd . --with-user-turns --limit 30
   ```
   仅当 `sync` 与 `status` 顶层状态均为 `ok`（前者的 `index.current` 与后者的 `index_current` 均为 `true`），且 `since` 返回 `ok` 或有效空时间窗（`status` 与 `reason` 均为 `no_match`），同时结果满足 `truncated: false` 与 `omitted_sessions: 0` 时，方允许推进 `last_reorganized_at`；若 `sync` 或 `status` 非 `ok`、索引非最新，或 `since` 返回 `truncated: true`、`omitted_sessions > 0`、`cwd_unmatched` 或其他异常状态，严禁推进 `last_reorganized_at`。
2. **单向分流**：剥离课题路径与批次号的普适案例先入本机 `cases/cases.local.jsonl`，经审批后方升格至上游 `cases/packs/01..10_*.jsonl`；课题具体假设、现役数据批次与单源相对指针（相对 `.cae/` 解析）整篇重写至 `.cae/project_anchors.draft.md`。
3. **分级核验与原子替换**：按改动范围运行 `audit-anchors`、`verify-cases` 或完整上游核验，经用户确认后原子替换 `.cae/project_anchors.md`。

## 分册参考手册

| 分册文件 | 适用范围 |
| --- | --- |
| [01-logic-grammar-and-identifiability.md](references/01-logic-grammar-and-identifiability.md) | 纯逻辑根扇区、四态逻辑与爆炸原理、量词次序、七分条件角色、商映射拉回、载体勘误、四类现役概念与相继式演算核 |
| [02-pure-math-and-generalized-nlp.md](references/02-pure-math-and-generalized-nlp.md) | 代数多态算子、分部求和伴随与零阶模态解耦、外微分斯托克斯与正定度规诱导体积测度、黎曼正定分岔、泛函赋距空间严格分界、测度论与滤子鞅塔律、实松弛平方等式流形与广义非线性规划全局下界证书 |
| [03-spacetime-quantum-continuum-and-chaos.md](references/03-spacetime-quantum-continuum-and-chaos.md) | 广义相对论动态度规与叶状伽利略时空互斥、量子投影测量反作用及 GR 与 QM 断口、理性力学支线 A 与平衡统计热力学支线 B 正交边界、宏观相对完备闭合假设、双极限不对易、有限阶截断非闭合与有限孔径观测窗不可确认 |
| [04-finite-machine-c0-reference-and-cost.md](references/04-finite-machine-c0-reference-and-cost.md) | 冯·诺依曼有限计算机器算术、全链路复杂度三段加性下界与核外休眠图块零脏页局部性、晚绑定正权求积载体、全局 $C^0$ 连续参考空间与五层可识别偏差窗口合成、跨集防泄漏与防未超降阶模型全周期成本倒挂 |
