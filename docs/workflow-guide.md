# 日常研发与跨端协作使用指南

本指南面向日常课题研发人员，说明如何在课题目录中使用已安装的四客户端配置、`cae-interop` 跨端协作、`cae-writing` 学术写作规范、`cae-axioms` 受控公理核验与 `cae-history` 私人历史库。

## 一、课题初始化与四节活档案基准

在客户端打开课题仓库根目录，无需复制本仓库的配置模板。建议在课题根目录维护受控活档案 `.cae/project_anchors.md`，使用普通 UTF-8 文件（禁用符号链接），体量控制在 `2048` 字节以内以便静默注入。日常运行中不自动改写，仅在用户明确提出重整时按需整篇修订。

### 标准四节单源模板（`.cae/project_anchors.md`）

链接路径统一以 `.cae/` 所在目录为基准，采用标准相对 Markdown 链接（例如 `../docs/...`、`../src/...`），以便在编辑器与核验器中直接解析。文件头部采用两键元数据声明 `active_batch_id` 与带时区 ISO-8601 时间戳 `last_reorganized_at`：

```markdown
---
active_batch_id: batch-2026-12-15-r1
last_reorganized_at: 2026-12-15T18:00:00Z
---

# 课题活档案基准

## 一、上位问题与核心建模假设
<!-- 仅写上位数学条件、可选建模假设与定量收敛目标；禁止混入代码行号、命令行或局部实现补丁 -->
- 控制方程在有界域上满足非线性偏微分方程 Galerkin 弱形式常数检验模态守恒条件与显式边值条件，目标误差在选定范数下满足一致稳定上界。
- 完整前提与待定项见 [模型前提说明](../docs/model-assumptions.md)。

## 二、现役数据批次与单源指针
<!-- 现役批次须与文件头 active_batch_id 一致；仅写相对单源指针，禁抄易老化的测试条数或性能快照 -->
- 现役数据批次：`batch-2026-12-15-r1`。
- 算例清单与求解入口：[算例配置](../docs/cases-manifest.md)、[求解器入口](../src/solver.py)。

## 三、下位实现约定与表示边界
<!-- 明示本层局部坐标系、离散格式、网格加密验收方式与代码约定，防止局部实现失败被误读为上位理论不可能 -->
- 本层实现约定：网格单元采用局部参考坐标、显式时间推进与连续两级加密误差比验收，非上位理论约束。

## 四、已否决支线与待提纯反例
<!-- 每条须注明已否决或待提纯状态及证据指针；仅在按需重整时抽象升格通用反例至上游 -->
- [已否决] 显式一阶时间推进方案：在刚性源项下稳定步长受限，证据见 [对比记录](../docs/rejected-explicit.md)。
- [待提纯] 弯曲约束流形上的切向线性外推失真反例：证据见 [失真记录](../docs/curved-manifold-note.md)，保留待下次重整评估抽象升格。
```

### 四客户端读取约定

- **Codex、Claude Code**：首轮 `UserPromptSubmit` 与 `SessionStart`（压缩或恢复）自动静默注入 `.cae/project_anchors.md` 与本会话历轮原话。
- **Antigravity**：仅在新 `CHECKPOINT` 压缩恢复、任务清单全部完成或 `[plan review]` 收尾前单次静默注入 `.cae/project_anchors.md` 与核对清单，清单推进过程中不重复干扰。
- **DeepSeek Harness（DSH）**：不注册外部生命周期钩子；开启新课题会话或手动压缩上下文后，请显式提示 DSH 手动读取 `.cae/project_anchors.md`（例如：“请先读取 `.cae/project_anchors.md` 再开始本轮任务”）。

## 二、四客户端原生交互对照

未点名其他客户端时，默认使用当前客户端原生能力：

| 客户端 | 常用原生命令与协作入口 | 本仓库分发技能路径 |
| --- | --- | --- |
| Antigravity | `/plan`、`/grill-me`、`/goal`、`/boost`、`/teamwork`、`/swarm`、`/browser`、`/schedule`、`/run-workflow`、`invoke_subagent`、`run_workflow` | `~/.gemini/config/plugins/user-guard/skills/` |
| Codex | `/plan`、`/goal`、`/review`、`/agents`、`/hooks`、`/skills`、`spawn_agent` | `~/.codex/skills/` |
| Claude Code | `/plan`、`/goal`、`/code-review`、`/review`、`/agents`、`/compact`、`/hooks`、`Agent`、`--worktree` | `~/.claude/skills/` |
| DeepSeek Harness（DSH） | `plan`、`goal`、`compact`、`subagent`、`workflow`、`ask_user` | `~/.dsh/skills/` |

前三端默认提供三类只读子代理卡片（`readonly-reader`、`readonly-collaborator`、`readonly-auditor`）与指向其他三端的跨端卡片（`peer-*`）。

### 四客户端原生规划模式临时计划机制对比

四款客户端在复杂多阶段任务中均具备独立的规划模式与会话级临时计划能力，用于避免在课题仓库内堆叠一次性的计划草稿文件：

| 客户端 | 规划入口 | 临时计划载体与可见位置 | 生命周期与转正方式 |
| --- | --- | --- | --- |
| **Antigravity** | `/plan` | 会话专属产出目录中的 `implementation_plan.md` 与 `walkthrough.md`，自动展示于对话侧边栏 Artifacts 列表 | 随当前会话独立留存，不污染课题工作区；仅在用户明确要求入库时另存为仓库文档 |
| **Codex** | `/plan` | 规划模式只读回合内输出结构化计划并由 `update_plan` 维护实时进度列表 | 仅存于当前会话状态，不写入课题仓库；确认后转入执行阶段 |
| **Claude Code** | `/plan` | 客户端内置规划目录中的会话级临时计划文档，切入执行前呈交用户审阅 | 随会话独立管理，不污染课题仓库目录；按需由用户决定是否整理为正式文档 |
| **DeepSeek Harness（DSH）** | `plan` | 会话上下文内只读生成分步计划与核验清单 | 随当前会话维护，不自动落入仓库源码树；确认后执行 |

本仓库连续性钩子（`L1`）已针对 Antigravity 只读规划回合完成兼容适配，规划期间不插入干扰性收尾提示，并保留对规划引出句悬空中断的确定性单次续接。

## 三、零上下文跨端选型与调用

需要由另一客户端独立审查或分担任务时，先确定拟交付的材料范围，再按需选用：

1. **未定具体模型或挡位时**：运行已安装的选型卡脚本生成一次性离线 HTML 选型卡，标准输出仅返回 `<200` 字节的 `file:///` 链接，不占用对话上下文。安装完成后，各端 `cae-interop/SKILL.md` 已按当前客户端与操作系统自动渲染完整可直接执行的 Python 3.14 命令：

   ```powershell
   <Python3.14路径> -B -X utf8 "<客户端配置目录>/skills/cae-interop/scripts/peer_agent.py" --card
   ```

2. **已知目标组合时**：先运行 `--dry-run` 预演并核对完整命令、模型来源与凭据状态（不阻塞等待标准输入），再正式执行。调用 DSH 时默认启用 `--dsh-auth auto` 自动识别本机认证方式、通过临时 `--patch` 文件传参，并使用 `--preset review`：

   ```powershell
   <Python3.14路径> -B -X utf8 "<客户端配置目录>/skills/cae-interop/scripts/peer_agent.py" --target codex --cwd . --preset clean --dry-run
   <Python3.14路径> -B -X utf8 "<客户端配置目录>/skills/cae-interop/scripts/peer_agent.py" --target codex --cwd . --preset clean --prompt "只读审查指定模块"
   ```

- 支持四种预设：`review`（后台只读并保留技能）、`clean`（后台只读并禁用技能）、`work`（后台可写）与 `interactive`（启动前台交互窗口）。DSH 当前命令行不支持禁用技能，因此不提供 `clean` 预设。
- 完整流式事件记录在课题根目录 `.agents/subagent_receipts/*.stream.jsonl`，完整答复写入 `.md`，结构化回执写入 `.json`。三类文件按同一次运行编号成组保存在本机，不参与云盘同步；若需纳入阶段重整盘点，保留至确认写回后再清理。主会话采纳任何跨端结论前，均须亲自回查原文件与行号。
- 文档中的 `<Python3.14路径>` 与 `<客户端配置目录>` 为通用占位说明；安装完成后，各端 `skills/*/SKILL.md` 已自动渲染为绑定本机真实路径的可直接执行命令。
- 私有模型偏好写入各端 `skills/cae-interop/fleet_profile.local.json`，不提交 Git，升级和卸载时自动保留。

## 四、科学计算写作、公理核验、活档案重整与多设备交接

![受控术语公理机器与双层活档案单向结构](assets/axiom-machine-panorama.svg)

- **论文与技术文档写作**：启用 `cae-writing` 技能，遵循“科学问题提纲 → 完整前提与图表事实清单 → 独立上下文连贯成稿”三阶段流程，按体裁加载 `references/` 中的专业参考手册，成稿后回查源码与实验数据。
- **核心推导前提核验与专题汇编**：在需要严格区分纯数学定理与可选建模假设的学术论文或核心推导章节中，按需调用 `cae-axioms` 执行 `check-ir`（带类型相继式推导图端口 α-全等拼装、前提赤字清算、降格相继式生成、互斥前提爆炸原理拦截、声明式有限反模型求值、`binder_order` / `lean_adapter` 结构体适配及组合 Lean 4.36.0 内核重放编译 `--run-lean`）、`export-packet`（净室翻译保真包导出）、`verify`、`verify-cases`、`export-lean --check`、`export-cases --check`、`slice`（支持 `--kind`、`--pack`、`--axis`、`--limit` 多维筛选及 `CAE-AX-*` 完整案例编号直查）、`audit-doc`、`audit-anchors`、`verify-column`、`export-panorama`（三维可拖动离线交互全貌图）与 `audit-lean --run-lean`（支持通过 `--target <Mod>=<File.lean>` 审计外部课题 Lean 模块）。其中 `verify-cases` 联合核验由十大平铺机制分册单源编译的公共案例库 `cases/cases.jsonl` 与可选本地 `cases/cases.local.jsonl`。系统性的形式化机制与构造性反模型坐标分解请参阅[三维公理图规格汇编总序](axiom-column/00-index-and-methodology.md)；已安装技能的完整命令见各端 `cae-axioms/SKILL.md`；与智能体配合使用、在全貌网页中核对结论的方法见[公理机器使用说明](axiom-machine-guide.md)。
- **跨设备历史归档**：按[私人历史库指南](private-history.md)独立接入 `cae-history`，在各设备分别同步与本机检索；离线只读诊断细则见[私人历史库指南第三节](private-history.md#三日常同步全量回填关键词检索与定时补扫)，只读时间窗口增量盘点细则见[第四节](private-history.md#四只读时间窗口增量盘点since)。

### 双层活档案按需点名重整流程

上游公共层（`cae-axioms` 受控词表与通用案例库，不含具体课题参数）与下游课题层（各课题 `.cae/project_anchors.md`）实行严格单向隔离，日常运行中不自动改写。当用户显式发起阶段性重整时，按以下五步执行：

1. **前置补扫与增量盘点**：重整前先完成各活跃设备的云盘与本地历史同步，并记录本轮半开时间窗口 `[last_reorganized_at, scan_until)` 的截止时刻 `scan_until`（带时区 ISO-8601 格式，如 `2026-12-16T02:00:00Z`）。随后依次运行 `sync`、`status` 与 `since` 核查同步状态并提取本课题增量记录，同时结合 `.agents/subagent_receipts/` 核对近期跨端回执。由于 DSH 无外部结束钩子，此步同步不可省略；当前尚未写入归档的本会话决定也须一并纳入核对。`since` 的只读快照、跨日会话聚合与跨侧 `--cwd` 词法路径匹配细则见[私人历史库指南](private-history.md#四只读时间窗口增量盘点since)。提取结果中的 `--with-user-turns` 仅作检索目录；凡遇“按第二种执行”“同意”“撤回”“沿用上次”“切换批次”等依赖上下文的用户发言，须按返回项 `paths` 回读对应归档中的相邻助手轮次原文以核实真实决定：

   ```powershell
   <Python3.14路径> -B -X utf8 "<客户端配置目录>/skills/cae-history/scripts/cae_history.py" sync
   <Python3.14路径> -B -X utf8 "<客户端配置目录>/skills/cae-history/scripts/cae_history.py" status
   <Python3.14路径> -B -X utf8 "<客户端配置目录>/skills/cae-history/scripts/cae_history.py" since --after "<上次 last_reorganized_at>" --until "<scan_until>" --cwd . --with-user-turns --limit 30
   ```

2. **四路单向归类**：将新增讨论与回执严格分流为四类：
   - **上游公共升格候选**：剥离一切课题路径、批次号与私有符号后的通用逻辑定理、有限反例或谬误，拟写入 `cases/cases.local.jsonl` 或经审定并入上游 `cae-axioms`；
   - **下游课题活档案**：归入 `.cae/project_anchors.md` 对应的四节，上位建模假设与下位实现约定严格分节，严禁下位实现细节混入第一节；
   - **过时淘汰项**：已被新批次或新结论取代的临时记录，直接移出活档案；
   - **待定未决项**：尚未定论的自由变元或假设保持待定，不擅自二值闭合。
3. **整篇重写草案**：基于四节模板将修订草案整篇写入 `.cae/project_anchors.draft.md`（或输出完整对照文本），不在原文件末尾追加零散补丁节，且在校验与审批完成前不覆盖现役 `.cae/project_anchors.md`。重写时逐条核对旧版有效条目的去向（继续保留、明确替代或有据撤销），近期对话未再提及但仍然有效的旧前提默认保留，第四节已否决支线保留一行结论与证据指针。同时核对第二节所指清单文件内的批次标识与文件头 `active_batch_id` 保持一致。
4. **分层确定性核验**：按实际改动范围运行校验脚本：

   ```powershell
   # 仅修订课题活档案时，须运行四节结构、单源指针与防污染核验
   <Python3.14路径> -B -X utf8 "<客户端配置目录>/skills/cae-axioms/scripts/cae_axioms.py" audit-anchors --file .cae/project_anchors.draft.md --repo-root .

   # 若同步扩充本地 cases.local.jsonl 或修订上游词表与 Lean 定理，追加执行：
   <Python3.14路径> -B -X utf8 "<客户端配置目录>/skills/cae-axioms/scripts/cae_axioms.py" verify
   <Python3.14路径> -B -X utf8 "<客户端配置目录>/skills/cae-axioms/scripts/cae_axioms.py" verify-cases
   <Python3.14路径> -B -X utf8 "<客户端配置目录>/skills/cae-axioms/scripts/cae_axioms.py" export-lean --check
   <Python3.14路径> -B -X utf8 "<客户端配置目录>/skills/cae-axioms/scripts/cae_axioms.py" audit-lean --run-lean
   ```

   若在上游配置仓库内修订了公共词表、Lean 声明或基线案例库，还须运行 `export-panorama` 重新生成[公理机器交互式全貌](assets/axiom-machine-panorama.html)，并以 `export-panorama --check` 确认视图与上游资产一致。

5. **人工审定与安全推进时间基准**：
   - 向用户汇总四节差异、旧版条目去向对照（保留、替代或撤销）、`active_batch_id` 变更与清单一致性、是否改动上游文件，以及步骤 4 各项核验的退出码；获用户明确批准后再原子替换 `.cae/project_anchors.md`。
   - 仅当下列条件同时成立时，方可将文件头 `last_reorganized_at` 推进至 `scan_until`：
     1. 步骤 1 的 `sync` 与 `status` 均返回 `status: "ok"`，既非 `offline` 也非 `partial`；
     2. `since` 返回有效完成态，即 `status: "ok"`，或 `status: "no_match"` 且 `reason: "no_match"`（排除 `cwd_unmatched`、`skipped`、`index_missing`、`index_busy`、`index_unreadable` 与 `error`）；
     3. 返回结果满足 `truncated: false` 且 `omitted_sessions == 0`，无遗漏会话。
   - 严禁在 `truncated: true`、目录未匹配或同步不完整的情况下推进时间基准。若 `--with-user-turns` 触发了摘要截断（截断预算见[私人历史库指南](private-history.md#四只读时间窗口增量盘点since)），先按返回项 `paths` 直接查阅对应完整 Markdown 归档，再以相同的 `--after`、`--until`、项目筛选参数及 `--limit 200`（不带 `--with-user-turns`）复跑一次 `since`；确认全量会话清单满足 `truncated: false` 且 `omitted_sessions == 0` 后，再推进 `last_reorganized_at`。
