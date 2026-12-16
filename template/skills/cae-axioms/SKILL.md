---
name: cae-axioms
description: >
  面向形式逻辑、计算数学、连续介质力学建模与双层课题活档案治理的按需受控术语与公理核验技能。
  提供五级语法词类与多态无下位污染词表、单向依赖图检查、分层逻辑案例库、科研文稿前提假设与待定项核对、
  课题 `.cae/project_anchors.md` 四节单源指针审计（`audit-anchors`），以及零外部依赖的 Lean 4.36.0 内核重放审计。
  在用户要求形式化核验、核心推导审查或点名重整课题活档案时按需调用。
---

# 受控术语、公理核验与活档案治理技能

本技能用于核查科学计算、连续介质力学与数值离散推导中的概念定义、前提假设与推演边界，并支撑双层活档案（上游公共公理库与下游课题 `.cae/project_anchors.md`）的点名重整与确定性审计。日常代码编写、环境维护与常规算例调试无需启用本技能，平时不自动改写任何活档案，也不注册常驻钩子。

## 设计原则

1. **上下位严格单向防污染**：
   - `L0` 形式逻辑层完全不引入具体算术载体（`Int` 或 `Nat`）；`L1`、`L2H`、`L2E` 上位概念与定理统一建立在显式多态承载结构（`OrderedValueDomain`、`AdditiveCancelGroup` 等）之上，`整数`（`L1.Int`）仅保留用于离散计数、可满足性见证与有限反例构造。
   - 上游公共层（`lexicon/concepts.jsonl` 与 `cases/cases.jsonl` 的 `L0`、`L1`、`L2H`、`L2E`）严禁混入具体课题文件路径、Git 提交哈希与实验批次号；下游课题层（`.cae/project_anchors.md`）不得把局部代码限制或特设坐标选图反向写入上位建模假设。
2. **严格区分纯数学定理与可选建模假设**：除形式逻辑（`L0`）与纯数学有限计算定理（`L1`）外，凡涉及有限控制区域广延量可加性、时空对称群变换、不可压缩流动简化及可测状态变量本构闭合的条件，一律登记为可选建模假设（`H`），不得在缺乏全局一致误差证明的情况下写作由上游方程直接推出。
3. **五级语法词类约束与单向无环定义**：受控词表按 `L0 -> L1 -> (L2H 或 L2E) -> L3` 单向偏序组织，同层引用须满足严格序号偏序，禁止循环定义与自指；词条结构摘要 `cid`（`h_<12hex>`）按规范化结构计算，不依赖自然语言词面字符串。
4. **单源 Lean 4.36.0 内核核验**：词表声明经显式绑定注册表单源导出为 `lean/GeneratedLexicon.lean`（无静默退化），与 `lean/CoreSignatures.lean` 一并交由固定版本 Lean 4.36.0 编译器及 `lean/KernelAudit.lean` 执行内核重放。核验要求导入白名单受控、零自定义全局公理、零隐式或类型类参数（含结构体字段类型递归检查），并为全部假设结构体提供公开零前提 `Nonempty` 可满足性证明。
5. **诚实定位与标准公理披露**：本技能定位为前提显式化、上下位防污染与反例边界核验库，用于拦截概念偷换、条件遗漏与跨层倒灌，不替代具体偏微分方程的分析适定性证明或独立物理实验确认；Lean 4.36.0 内核重放允许内置标准经典公理 `propext`、`Classical.choice` 与 `Quot.sound`，严禁任何自定义公理。

## 概念类别与层级

| 类别 | 含义 | 允许层级与核心约束 |
| --- | --- | --- |
| `P` | 原始概念 | 仅限起始层（`L0` 及 `L1` 基本承载概念），无上游定义句；`L1.Int` 仅用于计数与有限见证，不得被其他概念依赖 |
| `D` | 等价缩写定义 | 允许位于 `L0`、`L1`、`L2H`、`L2E`；纯定义性简写，不引入新的物理或经验假设 |
| `T` | 已证定理 | 允许位于 `L0`、`L1`、`L2H`、`L2E`；显式绑定已核验公开定理，明确直接前提与不可跳步结论 |
| `H` | 可选建模假设 | 严禁进入 `L0` 与 `L1`，仅允许位于 `L2H`、`L2E` 与 `L3`，必须列出尚未给定的待定项 `unspecified` |
| `X` | 禁用含混词 | 仅位于 `X` 层，记录逻辑断裂或无定量跨尺度推演的禁用词与原因，禁止被有效概念引用 |

## 常用命令行入口

在任意课题目录中可直接运行以下已绑定 Python 3.14 的命令。`--doc`、`--lexlock`、`--file` 与 `--repo-root` 相对当前课题目录解析；未指定 `--lexicon-dir`、`--cases` 或 `--lean-dir` 时，默认自动定位已安装技能目录或仓库源码目录：

```{{SHELL}}
# 1. 核验受控词表（含 L0 零具体载体、上游防污染、显式绑定）及逻辑案例库（自动联检同级 cases.local.jsonl）
{{AXIOMS_CMD}} verify
{{AXIOMS_CMD}} verify-cases

# 2. 检索与当前推导文本相关的概念定义、上游依赖子图及匹配的正反案例
{{AXIOMS_CMD}} slice --query "相邻控制体界面通量抵消与离散解误差上界"

# 3. 核对科研正文与配套 .lexlock.json，输出《前提假设与待定项核对表》
{{AXIOMS_CMD}} audit-doc --doc draft.md --lexlock draft.lexlock.json --render-table

# 4. 核验课题活档案 .cae/project_anchors.md 的元数据、四节结构、相对指针与易腐化计数
{{AXIOMS_CMD}} audit-anchors --file .cae/project_anchors.md --repo-root .

# 5. 单源校验 GeneratedLexicon.lean 与离线全貌视图，并调用固定版本 Lean 4.36.0 执行内核重放与显式参数审计
{{AXIOMS_CMD}} export-lean --check
{{AXIOMS_CMD}} export-panorama --check
{{AXIOMS_CMD}} audit-lean --run-lean

# 6. 按需导出含本机 cases.local.jsonl 的离线交互式全貌 HTML（可自定义输出路径）
{{AXIOMS_CMD}} export-panorama --include-local --output .cae/axiom-panorama.html
```

## 双层活档案定期点名重整规程

活档案分为两层：**上游公共层**（本技能 `lexicon/concepts.jsonl`、`cases/cases.jsonl` 与 `lean/CoreSignatures.lean`，零课题专属参数）与**下游课题层**（各课题仓库的 `.cae/project_anchors.md` 四节正本）。平时保持静默，仅在用户明确点名重整时按以下五步流程执行：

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
   - **上游通用候选**：已剥离课题路径、算例参数与批次号的高频正例、反例与谬误，先沉淀至本机 `cases/cases.local.jsonl`；仅在具备普适结构且获用户批准时升格至基线 `cases/cases.jsonl` 或词表。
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
   | 同步修订上游公共词表、基线 `cases.jsonl` 或 `CoreSignatures.lean` | 先按需运行 `{{AXIOMS_CMD}} export-lean` 与 `export-panorama`，再依次执行 `verify`、`verify-cases`、`export-lean --check`、`export-panorama --check`、`audit-lean --run-lean` 及 `audit-anchors` |

5. **精简审批与原子替换**：
   - 向用户汇报四节主要变更、旧版条目去向对照、`active_batch_id` 与清单一致性、拟写入 `last_reorganized_at` 的 `scan_until` 值、上游公共层是否触动、第 4 步各命令退出码及临时草案清理方案。仅当第 1 步 `sync` 与 `status` 均返回 `status=ok` 且 `since` 满足 `truncated: false` 时方可推进 `last_reorganized_at`。
   - 经用户确认后原子替换 `.cae/project_anchors.md`，完成重整。

## 本机候选案例池（`cases/cases.local.jsonl`）与上游增量维护

- **结构与联合核验**：`cases/cases.local.jsonl` 与基线 `cases/cases.jsonl` 采用完全相同的 `schema: 1` JSONL 格式。当同目录下存在 `cases.local.jsonl` 时，`verify`、`verify-cases` 与 `slice` 均执行同一套联合核验，检查重复 `case_id`、重复规范化命题签名、词表 `cid` 外键、Lean 公开定理存在性、层级单向性与全局无环性；任一案例违规时 `slice` 直接报错，不静默采纳失效记录。公共基线 `cases/cases.jsonl` 严禁包含 `L3` 记录或反向依赖 `cases.local.jsonl`。
- **分层隔离与升级保护**：`cases.local.jsonl` 允许存放当前课题专属的 `L3` 记录，但其中任何标注为 `L0`、`L1`、`L2H`、`L2E` 的上游晋升候选仍受 `UPSTREAM_L3_POLLUTION` 检查约束，严禁夹带本机路径或实验批次号。`cases.local.jsonl` 不纳入公共版本基线，升级分发时予以保留。
- **上游公共库修订顺序**：
  1. 按目标层级查阅对应分册参考，确认五级词类、显式多态绑定、必有介词标记与上游依赖；
  2. 若需新增形式化基础定理，先修订 `lean/CoreSignatures.lean` 并保持全显式参数与公开零前提 `Nonempty` 见证；
  3. 更新 `lexicon/concepts.jsonl` 或 `cases/cases.jsonl`，词表变动时运行 `{{AXIOMS_CMD}} export-lean` 重新单源导出 `lean/GeneratedLexicon.lean`，并在上游仓库运行 `{{AXIOMS_CMD}} export-panorama` 同步更新离线交互式全貌页；
  4. 依次运行 `verify`、`verify-cases`、`export-lean --check`、`export-panorama --check` 与 `audit-lean --run-lean` 经固定版本 Lean 4.36.0 内核重放通过后，先交由研究者人工复核数学与物理语义，再正式入库。

## 分册参考手册

| 分册文件 | 适用范围 |
| --- | --- |
| [layer0-logic-and-grammar.md](references/layer0-logic-and-grammar.md) | 形式逻辑基础、语义三分、论域反变、合取反驳界、五级受控词类与上下位隔离 |
| [layer1-math-and-computation.md](references/layer1-math-and-computation.md) | 多态有序值域与可交换加法群、逆有界性、强制转换界、线性投影与弯曲流形反例 |
| [layer2h-optional-hypotheses.md](references/layer2h-optional-hypotheses.md) | 连续介质可选建模假设、可测状态方程与输运符号、相变跳跃条件与禁用含混词 |
| [layer2e-observation-and-comparison.md](references/layer2e-observation-and-comparison.md) | 多对一映射与多代理同源不可分、复合假设观测归因、代码验证与全周期总成本比较 |
