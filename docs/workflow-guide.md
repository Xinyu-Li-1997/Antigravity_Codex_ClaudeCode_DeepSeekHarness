# 日常研发与跨端协作使用指南

本指南面向日常课题研发人员，说明如何在课题目录中使用已安装的五客户端配置、五大独立配额池分工、原生斜杠命令动态协同、`cae-interop` 跨端协作、`cae-writing` 学术写作规范、`cae-axioms` 受控公理核验与 `cae-history` 私人历史库。

## 一、课题初始化与四节活档案基准

在客户端打开课题仓库根目录，无需复制本仓库的配置模板。建议在课题根目录维护受控活档案 `.cae/project_anchors.md`，使用普通 UTF-8 文件（禁用符号链接），规范化正文（去除首尾空白并统一 LF 换行后的正文）字符上限控制在 `2048` 字符以内以便完整注入与压缩恢复（规范化正文超过 `2048` 字符时 `audit-anchors` 会发出截断风险告警，防止第四节被中段折叠）；经旁路审视（如侧边对话 `/btw`）或阶段复核确认否决的退化支线，连同证据指针一并记入第四节。课题初始化时应同步使用 `.gitignore` 或 `.ignore` 隔离算例输出目录与大型只读参考源码目录，使主会话、只读子代理及跨端无头任务优先依据第二节单源指针定向读取，避免无界目录递归枚举。活档案在日常运行中不自动改写，仅在用户明确提出重整时按需整篇修订。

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

- **Codex、Claude Code**：检测到 `.cae/project_anchors.md` 且本会话尚未注入时，在首次 `UserPromptSubmit` 单次静默注入该课题基准（后续常规提问保持零额外注入以保护前缀缓存）；发生 `SessionStart`（`compact` 或 `resume`）压缩或会话恢复时，完整静默恢复本会话历轮原话、课题基准与近期回执；无任务清单的重度回合（`>= 20` 步工具）结束前触发单次收尾核对提醒。
- **Antigravity**：检测到 `.cae/project_anchors.md` 且本会话尚未注入时，在 `PreInvocation`（或新会话 `SessionStart`）执行首次课题基准单次注入；出现新 `CHECKPOINT` 压缩节点时完整静默恢复历轮原话、课题基准与近期回执；在任务清单全部完成、`[plan review]` 规划审查收尾或无清单重度回合（`>= 20` 步工具）时单次触发收尾核对提醒，清单推进中途保持零重复干扰。
- **DeepSeek Harness（DSH）、OpenCode**：采用客户端原生上下文压缩，不注册外部生命周期钩子；开启新课题会话或手动压缩上下文后，请显式提示客户端读取 `.cae/project_anchors.md`（例如：“请先读取 `.cae/project_anchors.md` 再开始本轮任务”）。

## 二、五大独立配额池分工与五客户端原生命令动态协同

未点名其他客户端时，默认静默使用当前客户端原生能力。为充分发挥多订阅与赠送 API 额度的互补优势，五款受管客户端按各自独立的配额池与模型专长分工如下。

### 五大独立配额池完整配置分工

1. **Antigravity（核心多代理主控）**：使用原生 Google AI Ultra 5 小时与 7 天滚动订阅配额，主力配置 `Carbon High`（严密数学推导、公理反空洞核查与正式学术写作）及 `Neon XHigh`（跨模块工程编码、重构与多代理总控），均提供 `1M` 上下文窗口。
2. **Codex（异构只读审查与算法复核）**：使用 ChatGPT OAuth 主账号订阅配额，主力配置 `gpt-6.3-astra`（`max` 或显式点名 `ultra` 挡位，`872K` 上下文窗口、`650K` 自动压缩阈值），依托原生只读沙箱承担异构代码审查、离散格式稳定性复核与独立求解器实现。
3. **OpenCode（多供应商独立月度额度与免费模型池）**：安装器仅对 `~/.config/opencode/opencode.json` 的缺失默认项执行非破坏性补齐（禁用 `opencode.provider.openai-context-caps` 插件以解除默认 `272K` 上下文限流，补齐 `15%` 自动压缩余量与 `experimental.subagent_depth = 1`，并通过 `.user-guard-opencode.json` 记录实际新增路径以便卸载时保留用户原有同值配置），汇聚三路独立资源：
   - **OpenAI 每月赠送 API 额度**：启用完整上下文规格的 `openai/gpt-6.3-astra`（`1.05M` 总上下文、`922K` 最大输入、`128K` 输出、`#max` 最高推理挡位）；
   - **3 个 Google AI Ultra 独立第三方月度配额池**：提供 `google-ai-plan/gemini-4-neon`（`#xhigh`）与 `google-ai-plan/gemini-4-carbon`（`#high`，均为 `1M` 上下文、`64K` 输出）。**合规边界**：该第三方试点渠道适用 Google 免费服务条款，严禁用于保密未发表手稿、基金申请书或受限同行评议材料；单个账号月度额度耗尽时按需显式切换账号，不做自动隐式轮询；
   - **官方 DeepSeek 与 OpenCode Zen 内置免费模型**：支持官方 `deepseek/deepseek-flash`、`deepseek/deepseek-v4-pro`（`1M` 上下文、`384K` 即 `393,216` 最大输出、`#max` 挡位），并可显式点名调用 OpenCode Zen 内置免费模型 `opencode/deepseek-v4.1-flash-free`（`200K` 上下文、`32K` 输出、`#max` 挡位）承担非保密公开脚本验证与常规轻量辅助（按 OpenCode Zen 免费推广期隐私条款，免费端点可能记录请求数据，严禁输入未发表手稿、基金申请书、受限评议材料或未公开商业秘密源码）。
4. **Claude Code（CC Switch 官方 DeepSeek 通道）**：经 CC Switch 绑定官方 DeepSeek 兼容端点（`deepseek-flash[1m]`，`1M` 上下文、`786,432` 自动压缩窗口、客户端环境变量输出上限 `128,000`、服务端主线程思考输出自动放宽至 `384K`、推理挡位锁定 `max`）。
5. **DeepSeek Harness（原生桌面与 CLI 通道）**：使用原生桌面端或独立 CLI 连接官方 DeepSeek（`deepseek-flash` 与 `deepseek-v4-pro`，`1M` 上下文、`384K` 最大输出、推理挡位 `max`），依托 `native_file_sandbox` 原生文件沙箱执行课题任务。

### 五客户端原生能力与按任务拓扑动态匹配表

日常单文件修改、算例参数排查或轻量查询直接由当前客户端静默完成，无需引入额外编排命令。面对多阶段复杂任务时，主会话在需求澄清与规划定稿阶段按任务拓扑（广度独立分片、百文件统一清单普查、单点高耦合难题或跨端异构净室复核）动态推荐对应编排方式：

- **Antigravity `/teamwork` 停用说明**：原生 `/teamwork` 已在本配置体系中停用（保留于命令参考列表仅供历史兼容核查）。停用原因在于 `/teamwork` 内部采用固定角色路由，无法逐成员显式锁定最高档模型，且强制隔离外部项目目录。多成员并行分片任务统一改用 `/swarm` 逐成员锁定最高档模型并划分严格文件所有权边界。

| 客户端 | 原生命令、工具与受管斜杠入口 | 分发技能路径 | 按任务拓扑的动态匹配规程 |
| --- | --- | --- | --- |
| **Antigravity** | `/plan`、`/grill-me`、`/swarm`、`/run-workflow`、`/boost`、`/goal`、`/btw`、`/compact`、`/browser`、`/schedule`、`/automation`、`invoke_subagent`、`run_workflow`（`/teamwork` 已停用） | `~/.gemini/config/plugins/user-guard/skills/` | 复杂需求先用 `/grill-me` 配合 `/plan` 定稿；广度独立文件分片用 `/swarm` 逐成员锁定最高档模型；百文件统一清单普查用 `/run-workflow` 并行扇出聚合；单点高耦合数学或死锁难题用 `/boost` 多轮挑战；长程无人值守收敛验证叠加 `/goal`；执行中途无损旁路追问用 `/btw` |
| **OpenCode** | 原生 `/plan`、`/models`、`/connect`、`/compact`、`/agents`、`/skills`；内置 `question`、`subagent` 与本机 `browse` MCP；受管 `/grill-me`、`/self-check`、`/review`、`/clean-review`、`/peer-card` | `~/.config/opencode/skills/` | 先用 `/grill-me`、`/self-check` 或 `question` 提问卡配合 `/plan` 只读主代理确认方案，切换模型或账号用 `/models` 与 `/connect`；只读行号复核用 `/review` 或 `/clean-review`（委派默认全拒声明式只读 `subagent` `readonly-clean`），跨端选型用 `/peer-card`，确认后切回 `build` 主代理执行 |
| **Codex** | `/plan`、`/review`、`/goal`、`/agents`、`/hooks`、`/skills`、`request_user_input`、`spawn_agent` | `~/.codex/skills/` | 规划阶段用 `/plan` 配合 `request_user_input` 结构化提问卡收敛分支；独立模块并行核查或修改调用 `spawn_agent`（可通过 `/agents` 查看），代码与推导只读复核用 `/review`，长程迭代验证叠加 `/goal` |
| **Claude Code** | 原生 `/plan`、`/code-review`、`/goal`、`/agents`、`/compact`、`/hooks`、`AskUserQuestion`、`Agent`、`--worktree`；受管 `/grill-me`、`/self-check`、`/review`、`/clean-review`、`/peer-card` | `~/.claude/skills/` | 需求澄清与规划自检用 `/grill-me`、`/self-check`、`AskUserQuestion` 与 `/plan`；并行隔离改造用 `--worktree` 与 `Agent` 子代理；只读缺陷核查按需选用受管 `/review`、原生 `/code-review` 或提供零技能先验只读审查提示词的会话内 `/clean-review`，跨端派发先运行 `/peer-card` |
| **DeepSeek Harness（DSH）** | `/plan`（`plan`）、`/goal`（`goal`）、`compact`、`ask_user_question`（`ask_user`）、`subagent`、`agent_team`、`workflow` | `~/.dsh/skills/` | 需求未决时调用 `ask_user_question` 逐项确认，经 `/plan` 定稿后，广度分片任务选用 `agent_team`、分阶段流水线任务选用 `workflow`、单点辅助委派 `subagent`，长程目标跟踪启用 `/goal` |

Antigravity、Codex、Claude Code 与 OpenCode 默认分发三类只读子代理卡片（`readonly-reader`、`readonly-collaborator`、`readonly-auditor`，OpenCode 另含隐藏净室代理 `readonly-clean` 且四张只读卡片统一采用默认全拒与 `*.env` 读取保护规则）以及指向其他四款受管客户端的协作卡片（`peer-*`）；OpenCode 与 Claude Code 同步分发 `/grill-me`、`/self-check`、`/review`、`/clean-review`、`/peer-card` 五份带受管注释标记的自定义斜杠命令（安装与卸载均不覆盖、不误删未带受管标记的同名用户自建命令文件；其中 `/self-check` 按需对照 [维护者元思维自检清单](author-inquiry-checklist.md) 审视架构瘦身与公理严格性，日常对话零额外上下文消耗）。

### 五客户端原生规划模式临时计划机制对比

五款客户端在复杂多阶段任务中均具备独立的规划模式与会话级临时计划能力，用于避免在课题仓库内堆叠一次性的计划草稿文件：

| 客户端 | 规划入口 | 临时计划载体与可见位置 | 生命周期与入库方式 |
| --- | --- | --- | --- |
| **Antigravity** | `/plan` | 会话专属产出目录中的 `implementation_plan.md` 与 `walkthrough.md`，自动展示于对话侧边栏 Artifacts 列表 | 随当前会话独立留存，不污染课题工作区；仅在用户明确要求入库时另存为仓库文档 |
| **OpenCode** | `/plan`（`plan` 主代理） | 当前会话本地记录与上下文内的只读结构化计划（配合 `question` 或 `/grill-me` 收敛分支） | 随会话独立留存，不向课题目录写入草稿文件；确认后切换至 `build` 主代理执行 |
| **Codex** | `/plan` | 规划模式只读回合内输出结构化计划并由 `update_plan` 维护实时进度列表 | 仅存于当前会话状态，不写入课题仓库；确认后转入执行阶段 |
| **Claude Code** | `/plan` | 客户端内置规划目录中的会话级临时计划文档，切入执行前呈交用户审阅 | 随会话独立管理，不污染课题仓库目录；按需由用户决定是否整理为正式文档 |
| **DeepSeek Harness（DSH）** | `/plan`（`plan`） | 会话上下文内只读生成分步计划与核验清单 | 随当前会话维护，不自动落入仓库源码树；确认后执行 |

本仓库连续性钩子（`L1`）已针对 Antigravity 只读规划回合完成兼容适配，规划期间不插入干扰性收尾提示，并保留对规划引出句悬空中断的确定性单次续接。

## 三、零上下文跨端选型与调用

需要由另一客户端独立审查或分担任务时，先确定拟交付的材料范围，再按需选用：

1. **未定具体模型或挡位时**：运行已安装的选型卡脚本（或在 OpenCode 与 Claude Code 中直接执行 `/peer-card`）生成一次性五端离线 HTML 选型卡，标准输出仅返回 `<200` 字节的 `file:///` 链接，不占用对话上下文。安装完成后，各端 `cae-interop/SKILL.md` 已按当前客户端与操作系统自动渲染完整可直接执行的 Python 3.14 命令：

   ```powershell
   <Python3.14路径> -B -X utf8 "<客户端配置目录>/skills/cae-interop/scripts/peer_agent.py" --card
   ```

2. **已知目标组合时**：先运行 `--dry-run` 预演并核对完整命令、模型来源与凭据状态（不阻塞等待标准输入），再正式执行。调用 OpenCode 时支持 `<provider>/<model>`、常用简称（如 `gpt`、`openai`、`astra`、`gemini`、`ultra`、`neon`、`carbon`、`flash`、`pro`、`free`）及 `#<effort>` 选择器（如 `openai/gpt-6.3-astra` 配合 `--effort max`），拒绝未映射的无供应商前缀型号，默认自动选型仅从已配置凭据供应商中选择而不静默降级至公共免费端点（内置免费模型仍可显式点名），无头模式自动附加 `--standalone --format json --archived` 启动独立进程树并在结束后清理临时无头会话，防止污染或挂起桌面服务；调用 DSH 时默认启用 `--dsh-auth auto` 自动识别本机认证方式，并通过临时 `--patch` 文件传参：

   ```powershell
   <Python3.14路径> -B -X utf8 "<客户端配置目录>/skills/cae-interop/scripts/peer_agent.py" --target codex --cwd . --preset clean --dry-run
   <Python3.14路径> -B -X utf8 "<客户端配置目录>/skills/cae-interop/scripts/peer_agent.py" --target opencode --model openai/gpt-6.3-astra --effort max --cwd . --preset clean --prompt "只读审查指定模块"
   ```

- 支持四种预设：`review`（后台只读并保留技能；OpenCode 使用 `--agent readonly-auditor`）、`clean`（后台只读并禁用技能；Antigravity 与 Claude Code 传入 `--disable-slash-commands`，Codex 通过 `--enable skip_host_skill_discovery` 跳过宿主技能快照，DSH 无头模式经临时 `--patch` 文件禁用四项技能插件，OpenCode 无头模式使用 `--agent readonly-clean` 并注入 `OPENCODE_DISABLE_PROJECT_CONFIG=1` 与 `OPENCODE_DISABLE_CLAUDE_CODE=1`［宿主机未安装受管卡片时自动生成临时只读覆盖层，且 `review` 与 `clean` 均经 `OPENCODE_CONFIG_CONTENT` 自动对全局 `opencode.json` 已配置的 `mcp.servers` 注入 `"disabled": true`］）、`work`（后台可写；OpenCode 使用 `--agent build --auto` 并原样保留 `mcp.servers`，支持附加 `--verify-cmd "<自检命令>"` 执行完工确定性自检［只读预设与 `--readonly` 模式禁止附加］）与 `interactive`（启动前台交互窗口，其中 OpenCode、Claude Code 与 DSH 前台交互模式不支持强制只读或禁用技能，Antigravity 前台交互模式不支持禁用技能）。与会话内执行的 `/clean-review`（OpenCode 绑定声明式只读权限子代理 `readonly-clean`，Claude Code 提供零技能先验只读审查提示词）相比，跨端无头 `peer_agent.py --preset clean` 额外施加启动参数级与环境级技能隔离。
- 完整流式事件记录在课题根目录 `.agents/subagent_receipts/*.stream.jsonl`，完整答复写入 `.md`，结构化回执写入 `.json`。关于预写 `"status": "running"` 占位回执、`changed_files` 工作树变更差集与 `--verify-cmd` 完工自检、OpenCode 非终态 `"retry"` 退避豁免与 HTTP `402`（`quota_exhausted`）在多候选池下的按授权改派（唯一指定单型号时立即停机汇报），以及无头派工有界文件范围与 Windows Codex 默认工作区沙箱阻断 `wsl.exe` 时的修改源码和 WSL2 编译解耦规程，单源参阅 [cae-interop 技能规范](../template/skills/cae-interop/SKILL.md#回执与错误处理)。OpenCode 只读代理默认拒绝读取 `--cwd` 工作区外路径（`external_directory`）；若需跨端净室审查位于会话侧边栏或仓外的计划底稿、许可证摘录，可先将只读副本临时暂存至课题工作区内已被 `.gitignore` 忽略的 `.agents/subagent_receipts/` 子目录，审查结束后立即清理临时副本。三类回执文件按同一次运行编号成组保存在本机，不参与云盘同步；若需纳入阶段重整盘点，保留至确认写回后再清理。主会话采纳任何跨端结论前，均须亲自回查原文件与行号。
- 文档中的 `<Python3.14路径>` 与 `<客户端配置目录>` 为通用占位说明；安装完成后，各端 `skills/*/SKILL.md` 已自动渲染为绑定本机真实路径的可直接执行命令。
- 私有模型偏好写入各端 `skills/cae-interop/fleet_profile.local.json`，不提交 Git，升级和卸载时自动保留。

## 四、科学计算写作、公理核验、活档案重整与多设备交接

![受控术语公理机器与双层活档案单向结构](assets/axiom-machine-panorama.svg)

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
   - 从任意旧版升级或卸载时，安装器按跨历史版本受管资产白名单先备份后清理旧版受管文件与空目录，依据 `.user-guard-opencode.json` 仅回退实际新增的 `opencode.json` 默认项以保留用户原有同值及自定义配置，对未带受管注释标记的用户自建 `commands/*.md`（含同名文件）不覆盖、不误删，并完整保留 `fleet_profile.local.json`、`cases.local.jsonl`、个人钩子与受管区段外的自定义规则；合并与恢复细则见[架构与运维参考](architecture-and-hooks.md#配置合并备份和恢复)。

3. **接入同一私人历史库（单源回指）**：配置部署核对通过后，第二台设备按[私人历史库指南第二节](private-history.md#二首次接入与多设备校验)的 `init --expect-library-sha256` 校验规程接入同一云盘私人历史库，并按[第三节](private-history.md#三日常同步全量回填关键词检索与定时补扫)按需安装本机定时补扫任务。各设备仅共享云盘归档目录，各自独立维护本机私有状态与 SQLite FTS5 索引。
4. **隐私与审批边界**：离线包仅含配置仓库公开提交历史，不含本机凭据、`*.local.*` 覆盖文件或课题数据；跨机写入宿主机全局目录、调整模型配置表与安装定时任务均须遵循本机用户确认边界。
