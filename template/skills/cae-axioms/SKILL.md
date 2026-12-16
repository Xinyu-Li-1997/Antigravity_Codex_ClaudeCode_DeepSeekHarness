---
name: cae-axioms
description: >
  面向形式逻辑、计算数学、连续介质力学建模与双层课题活档案治理的按需受控术语与公理核验技能。
  提供带类型相继式推导图前提赤字与声明式有限反模型演算核（`check-ir` 与 `export-packet`）、五级语法词类与声明式多态词表、
  单向依赖图检查、五元八分册机制案例库、科研文稿前提假设与反例作用域核对、课题 `.cae/project_anchors.md` 四节单源指针审计（`audit-anchors`），
  以及零外部依赖的 Lean 4.36.0 三模块及外部目标内核重放审计。
  在用户要求形式化核验、核心推导审查或点名重整课题活档案时按需调用。
---

# 受控术语、公理核验与活档案治理技能

本技能用于核查科学计算、连续介质力学与数值离散推导中的概念定义、前提假设、表观佯谬与推演边界，并支撑双层活档案（上游公共公理库与下游课题 `.cae/project_anchors.md`）的点名重整与确定性审计。日常代码编写、环境维护与常规算例调试无需启用本技能，平时不自动改写任何活档案，也不注册常驻钩子。

## 设计原则

1. **上下位严格单向防污染**：
   - `L0` 形式逻辑与集合映射层的概念定义与公开定理类型签名完全不引入具体算术或布尔载体（`Int`、`Nat`、`Bool` 禁入；仅结构体 `Nonempty` 与存在性见证证明体内部可用 `Bool` 实例化，仍严禁 `Int`、`Nat`），独立承载商映射拉回分解、七分条件角色与载体勘误独立性；`L1`、`L2H`、`L2E` 上位概念与定理统一建立在显式多态承载结构（`OrderedValueDomain`、`AdditiveCancelGroup`、`IntegralDomain` 等）之上，`整数`（`L1.Int`）置于 `L1` 末尾且不作为任何上位或同层概念的依赖项，仅用于离散计数、可满足性见证与有限反例构造。
   - 上游公共层（`lexicon/concepts.jsonl`、`cases/packs/` 编译生成的 `cases/cases.jsonl` 及 `docs/axiom-column/`）严禁混入具体课题文件路径、Git 提交哈希与实验批次号；下游课题层（`.cae/project_anchors.md`）不得把局部代码限制或特设坐标选图反向写入上位建模假设。
2. **严格区分纯数学定理与可选建模假设**：除形式逻辑（`L0`）与通用计算数学定理（`L1`，其中 `L1.1–L1.2` 纯代数层零区域与零度量早绑，`L1.3–L1.4` 仅引入无物理抽象区域、流形回缩与一致收敛）外，凡涉及正体积有限控制区域不交剖分可加收支与开放通量端口、伽利略平行轴变换、运动奇异面动量跳跃、可测状态本构单值闭合、可逆零耗散与半正定耗散输运、凸数学熵耗散、正测度代表体元尺度分离以及末端受限定连续介质约化子模型（如等容无散或准静态约化）的条件，一律按 `L2H.1 -> L2H.2 -> L2H.3` 演绎生长序登记为可选建模假设（`H`）；观测与评测分支统一按 `L2E.1 -> L2E.2 -> L2E.3 -> L2E.4` 从只读零回灌观测通道单向推演至多查询摊销覆盖，不得在缺乏全局一致误差证明的情况下写作由上游方程直接推出。
3. **五级语法词类约束、声明式签名与单向无环定义**：受控词表按 `L0 -> L1 -> (L2H 或 L2E) -> L3` 单向偏序组织，同层引用须满足严格序号偏序，禁止循环定义与自指；词条结构摘要 `cid`（`h_<12hex>`）由层级、词类、概念类别、规范化参数、前提条件、待定项、定义词元及声明式 `lean_sig` 共同计算。所有派生定义句均须令全部声明参数与约束变元真实受绑。
4. **带类型相继式推导图演算与单源 Lean 4.36.0 内核重放**：内置 `scripts/sequent_engine.py` 支持对 `typed_sequent_dag_ir_v1` 推导图执行端口 α-全等拼装、22 条标准逻辑与等式规则检查、保守函数 `exists_unique` 存在唯一性检查、词表概念引用与层域越界校验（`concept_cids`）、前提赤字（$\Delta_{\mathrm{deficit}} = \Gamma_{\mathrm{actual}} \setminus \Gamma_{\mathrm{claimed}}$）与降格相继式生成、声明式有限模型求值（严格限定于 `declared_finite_model` 作用域）及净室翻译保真包导出（`export-packet`）。词表声明式 `lean_sig` 单源确定性导出为 `lean/GeneratedLexicon.lean`，与 `lean/CoreSignatures.lean`、`lean/CaseWitnesses.lean`、相继式对象级证明绑定（`builtin_lean_theorem` 内置定理直绑与 `lean_file` 外部定理文件，均执行层级越界静态与内核常量双重审计）及可选外部课题模块（`--target <Mod>=<File.lean>`）一并交由固定版本 Lean 4.36.0 编译器及 `lean/KernelAudit.lean` 执行内核重放，要求导入白名单受控、零自定义全局公理、零隐式或类型类参数、结构体零孤立死字段、公开定理零未使用前提参数、全部归纳结构体配齐公开零前提 `Nonempty` 见证，并按 14 级演绎子层双向核对词表依赖与内核 `decl_used_constants` 一致。
5. **诚实定位与标准公理披露**：本技能定位为前提显式化、上下位防污染、分步推导赤字清算、表观佯谬消解与反例边界核验库，用于拦截概念偷换、条件遗漏与跨层倒灌，不替代具体偏微分方程的分析适定性证明或独立物理实验确认；有限模型求值结果严格标记 `scope = declared_finite_model`，严禁向无限论域无声外推；Lean 4.36.0 内核重放允许内置标准经典公理 `propext`、`Classical.choice` 与 `Quot.sound`，严禁任何自定义公理。

## 概念类别与五元案例分类

| 概念类别 | 含义 | 允许层级与核心约束 |
| --- | --- | --- |
| `P` | 原始概念 | 仅限起始层（`L0` 及 `L1` 基本承载概念），无上游定义句；`L1.Int` 位于 `L1` 末尾，不得被任何其他概念依赖 |
| `D` | 等价缩写定义 | 允许位于 `L0`、`L1`、`L2H`、`L2E`；纯定义性简写，不引入新的物理或经验假设 |
| `T` | 已证定理 | 允许位于 `L0`、`L1`、`L2H`、`L2E`；显式绑定已核验公开定理，明确直接前提与不可跳步结论 |
| `H` | 可选建模假设 | 严禁进入 `L0` 与 `L1`，仅允许位于 `L2H`、`L2E` 与 `L3`，必须列出尚未给定的待定项 `unspecified` |
| `X` | 禁用含混词 | 仅位于 `X` 层，记录逻辑断裂或无定量跨尺度推演的禁用词与原因，禁止被有效概念引用 |

Schema v2 机制案例库按**五元互斥形态（`kind`）**组织为八个跨学科机制分册（上游源码位于仓库 `cases/packs/<layer>/*.jsonl`，经 `export-cases` 单源编译为分发文件 `cases/cases.jsonl`）：

| 案例形态（`kind`） | 逻辑定位 | 必备专属结构化字段 |
| --- | --- | --- |
| `positive` | 完整前提下的正向有效定理或可满足构造 | `mechanism_pack`、`verification_status` |
| `counterexample` | 在规定作用域内否定过强命题的有限或无穷构造性见证 | `countermodel_scope`（三级：`target_claim`、`intermediate_lemma`、`open_premise_guard`）与非空 `missing_premises`、`repair` |
| `fallacy` | 违反逻辑层序、量词次序或评价准则的推理错误 | `failure_locus`（六类：`premise_gap`、`inference_leap`、`domain_overreach`、`target_misattribution`、`claim_drift`、`confounded_factors`）与非空 `missing_premises`、`repair` |
| `paradox` | 两个貌似矛盾但各自在其显式前提下成立的表观冲突 | `paradox_anatomy`（含 `thesis_a`、`thesis_b`、九类受控 `resolution_axis` 之一、`thesis_a_valid_under`、`thesis_b_valid_under`、`resolution`）与非空 `repair` |
| `carrier_erratum` | 符号误植、题注误贴、量纲或分母混写、引语抄录偏差等承载介质勘误 | `erratum_kind`（四类：`symbol_typo`、`caption_mismatch`、`unit_or_denominator_slip`、`transcription_slip`）、`target_truth_impact: "independent"` 与非空 `repair` |

## 常用命令行入口

在任意课题目录中可直接运行以下已绑定 Python 3.14 的命令。`--doc`、`--lexlock`、`--file`、`--repo-root` 与 `--target` 路径相对当前课题目录解析；未指定 `--lexicon-dir`、`--cases` 或 `--lean-dir` 时，默认自动定位已安装技能目录或仓库源码目录：

```{{SHELL}}
# 1. 核验受控词表（声明式 lean_sig、参数与变元全受绑、L0 零载体）及五元案例库（自动联检同级 cases.local.jsonl）
{{AXIOMS_CMD}} verify
{{AXIOMS_CMD}} verify-cases

# 2. 按自然语言、五类形态、八大机制分册或九类佯谬消解轴检索子图与案例
{{AXIOMS_CMD}} slice --query "步后算子分裂与网格族一致稳定"
{{AXIOMS_CMD}} slice --kind paradox --limit 10
{{AXIOMS_CMD}} slice --pack closure_and_scale --limit 10

# 3. 核对科研正文与配套 .lexlock.json（含反例三级作用域越权与形式化声明未验证拦截）
{{AXIOMS_CMD}} audit-doc --doc draft.md --lexlock draft.lexlock.json --render-table

# 4. 核验课题活档案 .cae/project_anchors.md 的元数据、四节结构、相对指针与易老化计数
{{AXIOMS_CMD}} audit-anchors --file .cae/project_anchors.md --repo-root .

# 5. 单源校验导出文件、离线全貌视图，并调用 Lean 4.36.0 执行三模块内核重放与依赖一致核对
{{AXIOMS_CMD}} export-lean --check
{{AXIOMS_CMD}} export-panorama --check
{{AXIOMS_CMD}} audit-lean --run-lean

# 6. 审计外部课题自定义 Lean 4.36.0 定理文件（须仅导入 Init 与内置三模块）
{{AXIOMS_CMD}} audit-lean --run-lean --target ProjectCheck=proofs/ProjectCheck.lean

# 7. 上游仓库维护专用：在仓库目录内自动定位上游 cases/packs/ 与 docs/axiom-column/（亦可用 --packs-dir / --column-dir 显式指定；仓库外缺省调用返回结构化 JSON 错误）
{{AXIOMS_CMD}} export-cases --check
{{AXIOMS_CMD}} verify-column

# 8. 按需导出含本机 cases.local.jsonl 的离线交互式全貌 HTML
{{AXIOMS_CMD}} export-panorama --include-local --output .cae/axiom-panorama.html

# 9. 带类型相继式推导图核验、前提赤字清算、声明式有限反模型求值与净室翻译保真包导出
{{AXIOMS_CMD}} check-ir --self-test
{{AXIOMS_CMD}} check-ir --ir derivation.ir.json --project-root . --run-lean --output-md report.md
{{AXIOMS_CMD}} export-packet --ir derivation.ir.json --project-root . --output-dir .cae/faithfulness-packet
```

## 反稻草人与防越权保真核查清单

审查论文、推导稿或数值实验结论时，须在给出任何“不成立”或“被推翻”结论前逐项复核：

1. **原文目标结论锁定**：先逐字摘录作者实际声称的目标命题与适用前提，核对所构造的反例否定的是目标命题本身（`target_claim`），还是仅否定辅助中间引理（`intermediate_lemma`），或是提醒开放自由变元不可擅自闭合（`open_premise_guard`）。禁止以中间引理反例或开放变元见证充当目标命题证伪。
2. **载体勘误与逻辑谬误隔离**：排版笔误、公式复制错行、题注误贴或局部记号混写登记为 `carrier_erratum`（`target_truth_impact: "independent"`），仅要求勘误订正，不据此断言核心定理或实验主结论为假。
3. **平均场与逐点陈述区分**：对体积平均、弱形式或统计平均陈述，须验证其真实论域（如正测度代表体元与分布导数），严禁按逐点强解标准制造稻草人反例。
4. **诚实验证等级标注**：`KERNEL_VERIFIED` 仅可授予经固定版本 Lean 4.36.0 `KernelAudit.lean` 编译并内核重放通过的定理；声明式有限模型求值结果须标注 `VERIFIED_IN_FINITE_MODEL` 且限定作用域 `declared_finite_model`；凡未经编译内核重放的推演或草稿，须按实标注 `GRAPH_TYPECHECKED_UNCOMPILED`、`AST_ONLY` 或 `PROSE_ANALYSIS`，严禁宣称已完成一般论域机器证明。

## 双层活档案定期点名重整规程

活档案分为两层：**上游公共层**（本技能 `lexicon/concepts.jsonl`、`cases/cases.jsonl` 与 `lean/CoreSignatures.lean`、`lean/CaseWitnesses.lean`，零课题专属参数）与**下游课题层**（各课题仓库的 `.cae/project_anchors.md` 四节正本）。平时保持静默，仅在用户明确点名重整时按以下五步流程执行：

1. **固定时间窗增量盘点**：
   - 重整前先同步各活跃设备的历史归档，并记录本次起始时间点 `scan_until`（带时区的 ISO-8601 时间戳），以免重整期间的新对话在下次被遗漏。
   - 按 `sync -> status -> since` 顺序完成补扫与只读盘点（DSH 无外部钩子须先手动执行 `sync`，并将尚未归档的当前会话决定一并纳入核对），按半开时间窗 `[last_reorganized_at, scan_until)` 提取本课题多端用户发言，同时盘点 `.agents/subagent_receipts/` 近期跨端回执。`--with-user-turns` 仅作索引目录；遇“同意”“撤回”“沿用上次”“切换批次”等指代发言时，须按 `paths` 回读对应归档的相邻轮次原文核实真实决定：
     ```{{SHELL}}
     {{HISTORY_CMD}} sync
     {{HISTORY_CMD}} status
     {{HISTORY_CMD}} since --after 2026-12-01T00:00:00Z --until 2026-12-16T00:00:00Z --cwd . --with-user-turns --limit 30
     ```
   - 若 `sync` 或 `status` 未返回 `status=ok`，或 `since` 返回 `truncated: true`，**严禁**将 `last_reorganized_at` 推进至 `scan_until`。须先补齐同步，经 `paths` 回读长轮次或分段复跑不带 `--with-user-turns` 的 `since --limit 200`，待全量会话列表满足 `truncated: false` 后再推进时间基准。
2. **单向分层分流**：
   - **上游通用候选**：已剥离课题路径、算例参数与批次号的高频正例、反例、谬误、表观佯谬与载体勘误案例，先记录至本机 `cases/cases.local.jsonl`；仅在具备普适结构且获用户批准时升格至上游仓库 `cases/packs/<layer>/*.jsonl`。
   - **下游课题正本**：按四节规范归入 `.cae/project_anchors.md`。第一节 `## 一、上位问题与核心建模假设` 严禁混入代码行号、命令行与无定量跨尺度推演词；第二节 `## 二、现役数据批次与单源指针` 中的相对链接统一相对 `.cae/` 解析（如 `` `../docs/spec.md` ``），严禁手写易老化的单测与断言计数；第三节 `## 三、下位实现约定与表示边界` 明示局部坐标与离散限制，避免误读为上位理论不可能；第四节 `## 四、已否决支线与待提纯反例` 保留失效原因与证据指针。
   - **淘汰项**：已被新批次取代的临时备注直接清理，不留在正本中累积噪音。
3. **整篇草案重写（严禁尾部堆叠零散条目）**：
   - 先生成完整重写草案（如 `.cae/project_anchors.draft.md`）。文件头仅声明 `active_batch_id` 与带时区 ISO-8601 时间戳 `last_reorganized_at`（须含 `Z` 或合法 `±HH:MM` 偏移）；第二节至少包含一个真实存在的相对文件指针；禁止出现 `补充更新`、`临时补丁`、`追加说明` 等碎片标题与未替换占位符。
   - 重写须附旧版有效条目去向对照（保留、替代或撤销；近期未提及但仍有效的旧前提默认保留，第四节保留一行失效结论与证据指针），并核对第二节清单文件的批次标识与 `active_batch_id` 一致。
   - 在完成核验并获用户明确确认前，不覆盖现役 `.cae/project_anchors.md`。
4. **按改动范围分级核验**：

   | 本次重整改动范围 | 必须执行的确定性校验命令 |
   | --- | --- |
   | 仅更新课题 `.cae/project_anchors.md` 草案 | `{{AXIOMS_CMD}} audit-anchors --file .cae/project_anchors.draft.md --repo-root .` |
   | 更新课题活档案并增改本地 `cases/cases.local.jsonl` | `{{AXIOMS_CMD}} verify-cases` 与 `{{AXIOMS_CMD}} audit-anchors --file .cae/project_anchors.draft.md --repo-root .` |
   | 同步修订上游公共词表、机制分册或 Lean 核心库 | 先按需运行 `export-lean`、`export-cases` 与 `export-panorama`，再依次执行 `verify`、`verify-cases`、`export-lean --check`、`export-cases --check`、`verify-column`、`export-panorama --check`、`audit-lean --run-lean` 及 `audit-anchors` |

5. **精简审批与原子替换**：
   - 向用户汇报四节主要变更、旧版条目去向对照、`active_batch_id` 与清单一致性、拟写入 `last_reorganized_at` 的 `scan_until` 值、上游公共层是否触动、第 4 步各命令退出码及临时草案清理方案。仅当第 1 步 `sync` 与 `status` 均返回 `status=ok` 且 `since` 满足 `truncated: false` 时方可推进 `last_reorganized_at`。
   - 经用户确认后原子替换 `.cae/project_anchors.md`，完成重整。

## 本机候选案例池与上游可持续增广五步规程

- **本地候选池（`cases/cases.local.jsonl`）**：允许存放 `schema: 1` 或 `schema: 2` 记录及当前课题专属的 `L3` 记录；同目录下存在时，`verify`、`verify-cases` 与 `slice` 自动联合核验，升级分发时予以保留。拟晋升 `L0` 至 `L2E` 的条目须满足上游防污染检查，公共基线严禁包含 `L3` 记录或反向依赖 `cases.local.jsonl`。
- **上游公共库可持续增广五步规程**：
  1. **层级与形态定位**：按目标层级查阅对应分册参考，确认所属机制分册（八选一）、逻辑形态（五选一）及本层词汇纯净性；
  2. **多态形式化与见证补齐**：若需新增抽象结构或通用定理，修订 `lean/CoreSignatures.lean`（全显式圆括号参数、零孤立死字段、公开零前提 `Nonempty` 见证）；若需新增有限或无除法构造性反例与佯谬消解见证，写入 `lean/CaseWitnesses.lean` 并标注 `[L0|L1|L2H|L2E]`；
  3. **词表与机制分册同步**：若新增概念，在 `lexicon/concepts.jsonl` 登记自然数学汉语 `def_zh` 与声明式 `lean_sig`，运行 `export-lean` 同步 `lean/GeneratedLexicon.lean`；在 `cases/packs/<layer>/*.jsonl` 追加 Schema v2 案例，运行 `export-cases` 编译 `cases/cases.jsonl`；
  4. **专栏与脱敏核验**：若同步更新 `docs/axiom-column/` 专题文稿，在 YAML 头绑定真实 `concept_cids`、`case_ids`、`lean_theorems` 与 `verification_status: KERNEL_VERIFIED`，运行 `verify-column` 并通过仓外脱敏检查；
  5. **全链路确定性验收**：依次执行 `verify`、`verify-cases`、`export-lean --check`、`export-cases --check`、`verify-column`、`export-panorama` 与 `audit-lean --run-lean`，经 Lean 4.36.0 内核重放与人工复核语义后正式入库。

## 分册参考手册

| 分册文件 | 适用范围 |
| --- | --- |
| [layer0-logic-and-grammar.md](references/layer0-logic-and-grammar.md) | 形式逻辑与相继式规则、定义域限定前提、前提赤字与共享根不可满足核、七分条件角色判定矩阵、商映射拉回、载体勘误与五级词类 |
| [layer1-math-and-computation.md](references/layer1-math-and-computation.md) | 多态有序值域与代数载体、三条母线签名、凸域与采样正性、常数模态守恒、算子分裂、一致逆稳定、弯曲流形回缩与非结合舍入载体 |
| [layer2h-optional-hypotheses.md](references/layer2h-optional-hypotheses.md) | 开放端口三级可选建模假设（`L2H.1` 无本构收支与奇异面跳跃、`L2H.2` 可测态本构与可逆/耗散输运及开放端口误差界、`L2H.3` 代表体元与末端受限定约化子模型） |
| [layer2e-observation-and-comparison.md](references/layer2e-observation-and-comparison.md) | 只读零回灌观测通道、同源有损表征不可分、独立通道与翻译忠实边界、多辅助通道单因子消融、标定确认分离、强基线覆盖与多查询摊销成本 |
