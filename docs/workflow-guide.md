# 日常研发与跨端协作使用指南

本指南面向日常课题研发人员，说明如何核对课题基准、分配协作任务、查阅会话记录，以及使用已安装的五客户端配置和五项受管技能（`cae-interop`、`cae-history`、`cae-writing`、`cae-numerical`、`cae-axioms`）。

## 一、课题初始化与四节活档案基准

在客户端打开课题根目录，无需复制配置仓库模板。建议将 `.cae/project_anchors.md` 保存为普通 UTF-8 文件，避免符号链接。去除首尾空白并统一为 LF 换行后，正文宜控制在 2048 字符内。超出预算时 `audit-anchors` 会提示截断风险。已否决的支线及证据位置记入第四节。仅在用户明确要求重整时整篇修订。

按项目需要通过 `.gitignore` 或 `.ignore` 排除大型算例输出和只读资料目录，并在第二节列明资料位置。忽略规则不限制程序访问权限。正式验收前另行核对未跟踪或被忽略的必需输入。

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

### 五客户端读取约定

- **Codex 与 Claude Code** 在首次需要时通过 `UserPromptSubmit` 加载课题基准。压缩或恢复时通过 `SessionStart` 提供恢复摘要。
- **Antigravity** 在 `PreInvocation` 或新会话 `SessionStart` 加载基准，在新 `CHECKPOINT` 后恢复摘要。三端均应回查影响方案的用户选择、批准范围和未完成事项。详见[钩子事件约定](architecture-and-hooks.md#二客户端钩子事件约定无-pretooluse)。
- **DeepSeek Harness（DSH）与 OpenCode** 使用原生压缩，不注册外部生命周期钩子。开启新会话或压缩后，请显式要求读取 `.cae/project_anchors.md`。

<a id="二五大独立配额池分工与五客户端原生命令动态协同"></a>

## 二、五客户端分工与原生命令

未点名其他客户端时，使用当前客户端和本端原生子代理。五端均可主持任务。同一阶段确定一名主控，负责目标、前提、分工、争议裁定和验收。按文件及强耦合调用链划分写入责任，由其他人员或独立会话依据原始要求设计反例。主控委派工作不等于已经撤销其写权限。

### 模型、配额与材料范围

下表列出[模型配置表](../template/skills/cae-interop/fleet_profile.json)的配置意图。实际可选组合受客户端版本、本机配置、供应商和账号权限影响。多个客户端可能共用供应商，不能从客户端数量推定独立配额数量、余额或本次执行的挡位。

| 客户端 | 配置与核查重点 |
| --- | --- |
| Antigravity | 主控配置为 Carbon High，编码和部分并行任务配置为 Neon XHigh。自动选型还受活动模型及目录排序影响。 |
| Codex | 主控配置为 `gpt-6.3-astra`、`max`。分别核对主会话和受管代理卡片的实际执行记录。 |
| OpenCode | 可按供应商选择 OpenAI、Google 或 DeepSeek 型号。升级前查看 [OpenCode 配置归属与恢复](architecture-and-hooks.md#opencode-配置归属与恢复)。 |
| Claude Code | 配置表列出 DeepSeek 兼容模型。核对所用供应商配置、代理卡片和客户端实际报告。 |
| DeepSeek Harness | 核对所选 DeepSeek 型号、运行配置和原生沙箱。桌面端与命令行分别确认权限。 |

仅在用户确认材料范围和对应服务条款允许时使用外部渠道。Google 第三方试点通道及 OpenCode Zen 免费模型限用于获准的非保密公开材料。严禁提交未发表手稿、基金申请书、受限评议、私人会话及未公开商业源码。参阅[许可、数据与归属说明](../LEGAL.md)。

### 五客户端原生能力与按任务拓扑动态匹配表

日常单文件修改、参数排查或轻量查询可由本端完成。多阶段任务按依赖关系选择分工。独立文件可并行处理，共用状态或强耦合修改应按顺序交接。

本仓库停用 Antigravity `/teamwork`，以免固定角色路由与已指定的模型、材料范围发生冲突。改用 `/swarm` 时仍须逐成员核对请求条件和实际执行证据。

| 客户端 | 原生命令、工具与受管斜杠入口 | 分发技能路径 | 按任务拓扑的动态匹配规程 |
| --- | --- | --- | --- |
| **Antigravity** | `/plan`、`/grill-me`、`/swarm`、`/run-workflow`、`/boost`、`/goal`、`/btw`、`/compact`、`/browser`、`/schedule`、`/automation`、`invoke_subagent`、`run_workflow`；插件手动斜杠入口 `/self-check`（`/teamwork` 已停用） | `~/.gemini/config/plugins/user-guard/skills/` | 先用 `/grill-me` 或 `/self-check` 澄清需求与自检，再用 `/plan` 定稿。独立文件分工用 `/swarm`，统一清单普查用 `/run-workflow`，单项复杂问题用 `/boost`，长程验证用 `/goal`，中途追问用 `/btw`。 |
| **OpenCode** | 原生 `/plan`、`/models`、`/connect`、`/compact`、`/agents`、`/skills`；内置 `question`、`subagent` 与本机 `browse` MCP；受管 `/grill-me`、`/self-check`、`/review`、`/clean-review`、`/peer-card` | `~/.config/opencode/skills/` | 先用 `/grill-me`、`/self-check` 或 `question` 提问卡配合 `/plan` 只读主代理确认方案，切换模型或账号用 `/models` 与 `/connect`；只读行号复核用 `/review` 或 `/clean-review`（委派默认全拒声明式只读 `subagent` `readonly-clean`），跨端选型用 `/peer-card`，确认后切回 `build` 主代理执行 |
| **Codex** | `/plan`、`/review`、`/goal`、`/agents`、`/hooks`、`/skills`、`request_user_input`、`spawn_agent` | `~/.codex/skills/` | 规划阶段用 `/plan` 配合 `request_user_input` 结构化提问卡收敛分支；独立模块并行核查或修改调用 `spawn_agent`（可通过 `/agents` 查看），代码与推导只读复核用 `/review`，长程迭代验证叠加 `/goal` |
| **Claude Code** | 原生 `/plan`、`/code-review`、`/goal`、`/agents`、`/compact`、`/hooks`、`AskUserQuestion`、`Agent`、`--worktree`；受管 `/grill-me`、`/self-check`、`/review`、`/clean-review`、`/peer-card` | `~/.claude/skills/` | 需求澄清与规划自检用 `/grill-me`、`/self-check`、`AskUserQuestion` 与 `/plan`；并行隔离改造用 `--worktree` 与 `Agent` 子代理；只读缺陷核查按需选用受管 `/review`、原生 `/code-review` 或委派启用 `omitClaudeMd: true` 原生 `readonly-clean` 子代理的 `/clean-review`，跨端派发先运行 `/peer-card` |
| **DeepSeek Harness（DSH）** | `/plan`（`plan`）、`/goal`（`goal`）、`compact`、`ask_user_question`（`ask_user`）、`subagent`、`agent_team`、`workflow` | `~/.dsh/skills/` | 需求未决时调用 `ask_user_question` 逐项确认，经 `/plan` 定稿后，广度分片任务选用 `agent_team`、分阶段流水线任务选用 `workflow`、单点辅助委派 `subagent`，长程目标跟踪启用 `/goal` |

Antigravity、Codex、Claude Code 和 OpenCode 均提供四张原生只读与净室子代理卡片 `readonly-reader`、`readonly-collaborator`、`readonly-auditor` 和 `readonly-clean`（旧版 `peer-*` 跨端包装卡片已退役，跨端调用统一经 `cae-interop` 的 `peer_agent.py` 执行）；派发本端或跨端子代理时，统一按目标模型自身上下文窗口不超过 `40%` 划分零压缩短生命周期分片，由主控直接传递文件白名单与精确行号线索，不传入长篇原始会话日志。受管命令与用户同名文件的处理见[资产归属、升级迁移与卸载](architecture-and-hooks.md#配置合并备份和恢复)。`/self-check` 按需查阅[维护者自检清单](author-inquiry-checklist.md)。

### 五客户端原生规划模式临时计划机制对比

规划阶段先确定交付物、写入权限和验收条件。区分会话材料、私人归档与经批准纳入课题仓库的正式文档。

| 客户端 | 规划入口 | 临时计划载体与可见位置 | 生命周期与入库方式 |
| --- | --- | --- | --- |
| **Antigravity** | `/plan` | 会话产出目录中的 `implementation_plan.md` 与 `walkthrough.md` | 计划与仓库正文分开保存。启用私人历史库时，还须检查[规划附件的归档范围](private-history.md#会话归属附件与回执)。 |
| **OpenCode** | `/plan` | 使用 `plan` 主代理和 `question` 或 `/grill-me` 核对方案 | 需要修改时，获批后再切换到 `build`。 |
| **Codex** | `/plan` | 只读规划回合中呈交方案和验收条件 | 确认后按批准范围转入实施。保存到仓库或外部页面前核实写入授权。 |
| **Claude Code** | `/plan` | 客户端规划目录中的临时计划 | 执行前呈交用户审阅，按需另行整理为正式文档。 |
| **DeepSeek Harness（DSH）** | `/plan`（`plan`） | 会话中的分步计划与核验清单 | 随当前会话维护，确认后执行。 |

连续性钩子对 Antigravity 只读规划回合和规划中断的处理见[钩子事件约定](architecture-and-hooks.md#二客户端钩子事件约定无-pretooluse)。

## 三、零上下文跨端选型与调用

先确定目标端有权读取的材料、任务模式和验收条件。需要查阅组合时，运行已安装的 `cae-interop` 选型命令。OpenCode 和 Claude Code 也可使用 `/peer-card`。只将卡片返回的本机链接交给用户选择。

```powershell
<Python3.14路径> -B -X utf8 "<客户端配置目录>/skills/cae-interop/scripts/peer_agent.py" --card
```

已确认组合后，先预演并核对启动参数和凭据就绪状态。示例中的占位路径可替换为已安装技能所列的本机命令。仅在获准从其他客户端调用 OpenCode 并选定所示组合后执行。

```powershell
<Python3.14路径> -B -X utf8 "<客户端配置目录>/skills/cae-interop/scripts/peer_agent.py" --target opencode --model openai/gpt-6.3-astra --effort max --cwd . --preset clean --dry-run
```

核实目标端和材料范围后，再执行同一组合的审查。正文中要求审查者给出可查证的依据和独立裁定。

```powershell
<Python3.14路径> -B -X utf8 "<客户端配置目录>/skills/cae-interop/scripts/peer_agent.py" --target opencode --model openai/gpt-6.3-astra --effort max --cwd . --preset clean --prompt "只读核对指定模块的实现和测试。列出行号与未验证项，末行明确给出审查意见。"
```

- **权限。** 先按[预设说明](../template/skills/cae-interop/SKILL.md#选择和预演)选择交互方式。后台只读复核与可写实施分别派发。共享工作树中应保留无法归责的变更。写入范围、自检及独占候选的前提见[写入范围与隔离条件](../template/skills/cae-interop/SKILL.md#写入范围与隔离条件)，任务切分与各端有效窗口折算见[跨端子代理窗口匹配与回执压缩遥测](../template/skills/cae-interop/SKILL.md#跨端子代理窗口匹配与回执压缩遥测)。
- **接收。** 先核对[回执与错误处理](../template/skills/cae-interop/SKILL.md#回执与错误处理)（含跨端回执中的 `peak_input_tokens` 与 `compaction_detected`，只读审查检出内部压缩时自动降级为 `needs_evidence`），再回查同一候选的实际差异、原文和验收记录。查询版本号只能核实查询结果。遇到超时、否决或待补证据时，保留现场并处理未完成项，禁止将该候选直接作为下一阶段起点。
- **交接。** 交接时记录原始要求、用户最新决定、唯一现役批次、尚未接收的变更和下一个验收条件。切换主控前确认原执行任务已结束或写入范围互不重叠。

## 四、科学计算写作、公理核验、活档案重整与多设备交接

![受控术语公理机器与双层活档案单向结构](assets/axiom-machine-panorama.svg)

- **科学计算算子与求解器核验**：启用 `cae-numerical` 技能，逐行核查核心数值算子、量纲与初边值相容性，区分真值误差、可测离散残差与全局 $C^0$ 连续参考空间上的可识别偏差窗口，并落实单调收敛阶、全程极值、未归一化绝对守恒残差、端到端真实墙钟与峰值内存及机制真实触发五项定量判据。
- **论文与技术文档写作**：启用 `cae-writing` 技能，遵循“科学问题提纲 → 完整前提与图表事实清单 → 独立上下文连贯成稿”三阶段流程，按体裁加载 `references/` 中的专业参考手册，成稿后回查源码与实验数据。
- **核心推导前提核验与专题汇编**：在需要严格区分纯数学定理与可选建模假设的学术论文或核心推导章节中，按需调用 `cae-axioms` 执行 `check-ir`（带类型相继式推导图端口 α-全等拼装、前提赤字清算、降格相继式生成、互斥前提爆炸原理拦截、声明式有限反模型求值、`binder_order` 与 `lean_adapter` 结构体适配及组合 Lean 4.36.0 内核重放编译 `--run-lean`）、`export-packet`（净室翻译保真包导出）、`verify`、`verify-cases`、`verify-references`、`export-lean --check`、`export-cases --check`、`slice`（支持 `--kind`、`--pack`、`--axis`、`--limit` 多维筛选及 `CAE-AX-*` 完整案例编号直查）、`audit-doc`、`audit-anchors`、`verify-column`、`export-panorama`（三维可拖动离线交互全貌图）与 `audit-lean --run-lean`（支持通过 `--target <Mod>=<File.lean>` 审计外部课题 Lean 模块）。其中 `verify-cases` 联合核验由十大平铺机制分册单源编译的公共案例库 `cases/cases.jsonl` 与可选本地 `cases/cases.local.jsonl`。系统性的形式化机制与构造性反模型坐标分解请参阅[三维公理图规格汇编总序](axiom-column/00-index-and-methodology.md)；已安装技能的完整命令见各端 `cae-axioms/SKILL.md`；与智能体配合使用、在全貌网页中核对结论的方法见[公理机器使用说明](axiom-machine-guide.md)。
- **跨设备历史归档**：按[私人历史库指南](private-history.md)独立接入 `cae-history`，在各设备分别同步与本机检索；离线只读诊断细则见[私人历史库指南第三节](private-history.md#三日常同步全量回填关键词检索与定时补扫)，只读时间窗口增量盘点细则见[第四节](private-history.md#四只读时间窗口增量盘点since)。

### 双层活档案按需点名重整流程

上游公共层（`cae-axioms` 受控词表与通用案例库，不含具体课题参数）与下游课题层（各课题 `.cae/project_anchors.md`）实行严格单向隔离，日常运行中不自动改写。当用户显式发起阶段性重整时，按以下五步执行：

1. **前置补扫与增量盘点**：重整前先完成各活跃设备的云盘与本地历史同步，并记录本轮半开时间窗口 `[last_reorganized_at, scan_until)` 的截止时刻 `scan_until`（带时区 ISO-8601 格式，如 `2026-12-16T02:00:00Z`）。随后依次运行 `sync`、`status` 与 `since` 核查同步状态并提取本课题增量记录，同时结合 `.agents/subagent_receipts/` 核对近期跨端回执。由于 DSH 与 OpenCode 无外部结束钩子，此步同步不可省略；当前尚未写入归档的本会话决定也须一并纳入核对。`since` 的只读快照、跨日会话聚合与跨侧 `--cwd` 词法路径匹配细则见[私人历史库指南](private-history.md#四只读时间窗口增量盘点since)。提取结果中的 `--with-user-turns` 仅作检索目录；凡遇“按第二种执行”“同意”“撤回”“沿用上次”“切换批次”等依赖上下文的用户发言，须按返回项 `paths` 回读对应归档中的相邻助手轮次原文以核实真实决定：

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
   <Python3.14路径> -B -X utf8 "<客户端配置目录>/skills/cae-axioms/scripts/cae_axioms.py" verify-references
   <Python3.14路径> -B -X utf8 "<客户端配置目录>/skills/cae-axioms/scripts/cae_axioms.py" export-lean --check
   <Python3.14路径> -B -X utf8 "<客户端配置目录>/skills/cae-axioms/scripts/cae_axioms.py" audit-lean --run-lean
   ```

   若在上游配置仓库内修订了公共词表、Lean 声明或基线案例库，还须运行 `export-panorama` 重新生成[公理机器交互式全貌](assets/axiom-machine-panorama.html)，并以 `export-panorama --check` 确认视图与上游资产一致。

5. **人工审定与安全推进时间基准**：
   - 向用户汇总四节差异、旧版条目去向对照（保留、替代或撤销）、`active_batch_id` 变更与清单一致性、是否改动上游文件，以及步骤 4 各项核验的退出码；获用户明确批准后再原子替换 `.cae/project_anchors.md`。
   - 仅当下列条件同时成立时，方可将文件头 `last_reorganized_at` 推进至 `scan_until`：
     1. 步骤 1 的 `sync` 与 `status` 均返回 `status: "ok"`，且前者满足 `index.current: true`、后者满足 `index_current: true`。遇到部分交付、回执待补或索引待恢复时，按[私人历史库指南](private-history.md#如何判断同步完成)处理；
     2. `since` 返回有效完成态，即 `status: "ok"`，或 `status: "no_match"` 且 `reason: "no_match"`（排除 `cwd_unmatched`、`skipped`、`index_missing`、`index_busy`、`index_unreadable` 与 `error`）；
     3. 返回结果满足 `truncated: false` 且 `omitted_sessions == 0`，无遗漏会话。
   - 严禁在 `truncated: true`、目录未匹配或同步不完整的情况下推进时间基准。若 `--with-user-turns` 触发了摘要截断（截断预算见[私人历史库指南](private-history.md#四只读时间窗口增量盘点since)），先按返回项 `paths` 直接查阅对应完整 Markdown 归档，再以相同的 `--after`、`--until`、项目筛选参数及 `--limit 200`（不带 `--with-user-turns`）重新运行一次 `since`；确认全量会话清单满足 `truncated: false` 且 `omitted_sessions == 0` 后，再推进 `last_reorganized_at`。

### 多设备离线包（`git bundle`）与双侧配置同步规程

在多台研发设备（例如固定工作站与便携设备）之间同步本配置仓库与五客户端受管文件时，统一采用 Git 离线包传递仓库提交历史与发布标签，并在目标设备独立执行安装部署。云盘仅可用于中转离线包与私人历史库，严禁直接同步配置仓库 `.git/` 目录以及客户端全局与项目级目录（`.gemini/`、`.codex/`、`.claude/`、`.dsh/`、全局 `.config/opencode/` 或自定义 `OPENCODE_CONFIG_DIR`、项目级 `.opencode/`）。

1. **主维护机导出并核验离线包**：先确认主维护机配置仓库工作区干净且待同步标签已就位，再导出完整离线包并核算 SHA-256 摘要（Linux 与 WSL 可用 `sha256sum`）：

   ```powershell
   git bundle create "<离线传递目录>\uguard-latest.bundle" main --tags
   git bundle verify "<离线传递目录>\uguard-latest.bundle"
   Get-FileHash "<离线传递目录>\uguard-latest.bundle" -Algorithm SHA256
   ```

2. **第二台设备校验、拉取并同步双侧受管配置**：将离线包传递至目标设备后，先比对 SHA-256 摘要与主维护机一致，再快进拉取至本地配置仓库（首次搭建可用 `git clone "<离线包路径>" "<本地仓库目录>"`），并先行执行安装预演（Linux 与 WSL 使用 `bash ./install.sh`，单侧设备或分侧验收加 `--local-only`，纯软件工程环境可附 `--runtime-only`）：

   ```powershell
   Get-FileHash "<离线传递目录>\uguard-latest.bundle" -Algorithm SHA256
   git bundle verify "<离线传递目录>\uguard-latest.bundle"
   git fetch "<离线传递目录>\uguard-latest.bundle" "refs/heads/main:refs/remotes/bundle/main" --tags
   git checkout main
   git merge --ff-only bundle/main
   .\install.ps1 --app all --dry-run --yes
   ```

   核对预演输出中的待写入文件清单、跨代退役旧文件清单及本机备份目录说明，确认无误并获本机用户批准后，再执行正式部署与只读一致性核对：

   ```powershell
   .\install.ps1 --app all --yes
   .\install.ps1 --audit-upgrade
   ```

   - 若第二台设备仅安装部分客户端，按实际环境传入 `--app` 组合（如 `--app agy,codex,opencode`），部署后可运行 `.\install.ps1 --full-scan --offline` 只读核查双侧版本与配置差异。
   - 从旧版升级或卸载前，核对用户配置、归属清单、同名自建命令和 `*.local.*` 扩展的备份。特别注意旧版 OpenCode 同值字段可能存在的归属误记。按[合并与恢复规程](architecture-and-hooks.md#配置合并备份和恢复)先在隔离目录验证，再按授权分侧部署。

3. **接入同一私人历史库（单源回指）**：配置部署核对通过后，第二台设备按[私人历史库指南第二节](private-history.md#二首次接入与多设备校验)的 `init --expect-library-sha256` 校验规程接入同一云盘私人历史库，并按[第三节](private-history.md#三日常同步全量回填关键词检索与定时补扫)按需安装本机定时补扫任务。各设备仅共享云盘归档目录，各自独立维护本机私有状态与 SQLite FTS5 索引。
4. **隐私与审批边界**：离线包仅含配置仓库公开提交历史，不含本机凭据、`*.local.*` 覆盖文件或课题数据；跨机写入宿主机全局目录、调整模型配置表与安装定时任务均须遵循本机用户确认边界。
