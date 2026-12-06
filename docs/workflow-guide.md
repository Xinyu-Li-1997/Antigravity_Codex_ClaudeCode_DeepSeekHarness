# 科学计算与工程研发工作流指南

本文面向已完成本机全局同步（见 [安装与快速上手](../README.md#二安装与快速上手)）的科研人员与工程师。全文先说明四客户端协作结构与子代理分流规则，再结合偏微分方程（PDE）求解器与系统软件研发场景，依次介绍四端原生模式配合、跨端派工与隔离、大仓库分片阅读、跨工作区参考文件暂存、隔离工作树编码验收、超时与空思考恢复、日常排查及按需专项技能。

底层原语、真包架构与单入口钩子细节见 [架构设计与钩子说明](architecture-and-hooks.md#三全通道确认票据与三端单入口钩子机制)，完整脚本参数与确认单字段见 [cae-harness 技能规程](../template/user-guard/skills/cae-harness/SKILL.md#两道可用性检查与跨端确认单)。

## 一、总体流程与子代理通道选择

![四客户端协作总览：入口、子代理通道与后台校验](assets/user-panorama-overview.svg)

### 1. 基本使用流程

1. **同步本机全局配置**：在配置仓库根目录先运行 `install.py --dry-run --yes` 预览写入清单，确认后执行正式同步。同时在 Windows 与 WSL2 开发时须在两侧分别同步；Codex 首次安装单入口钩子后，须在交互终端执行一次 `/hooks` 确认钩子信任。
2. **在课题仓库直接研发**：无需向业务仓库复制任何模板文件。局部修改、交互规划与同端并发读取直接通过当前宿主原生能力完成。Antigravity、Codex 与 Claude Code 由后台单入口钩子守卫写边界并负责压缩恢复，DeepSeek Harness 依托原生文件沙箱与外部快照保护边界。
3. **跨端审查与隔离验收经 `cae-harness` 发起**：外部跨端任务统一以无头子进程运行（不提供外部有头模式）。轻任务在阈值内静默放行；重负载由主会话生成三句话摘要与票据明细卡，获批后在隔离环境中执行并自动生成变更核对表。
4. **按需启用专项技能**：撰写学术论文、专著或科研报告时点名启用 `cae-writing`；开展前提冲突拆解、跨模块边界核查或连续介质公理审查时点名启用 `cae-axioms`。两项技能均无常驻钩子。

### 2. 子代理通道选择：宿主原生与 `cae-harness`

启动并行协作前，先判断是否需要跨客户端协作，再判断是否涉及空上下文盲审、隔离工作树验收或大仓库分片编排：

![子代理通道选择流程：客户端原生与 cae-harness](assets/subagent-routing-decision.svg)

| 典型任务与需求 | 执行通道 | 确认方式 | 后台核验重点 |
| --- | --- | --- | --- |
| Antigravity 中显式运行 `/teamwork`、`/swarm`、`/boost` | 当前客户端原生 | 免外置票据，直接放行 | 全程执行 `R4` 项目外写边界检查 |
| 三端同端并发启动 `readonly-*` 查阅源码并摘录行号 | 当前客户端只读 | 免外置票据，直接放行 | 禁止修改文件与运行测试，按宿主只读边界执行 |
| AGY 或 Claude 常规对话中模型提议启动可写多代理 | 当前客户端原生 | 由宿主弹出原生 `ask` 确认 | 全程执行 `R4` 项目外写边界检查 |
| 指定另一客户端实现求解器或开展异构交叉审查 | `cae-harness` 外部无头 | 重负载展三句话摘要与票据卡，获批执行 | 离线核查路由与可读额度，完工输出变更核对表 |
| 空上下文（`clean_room`）盲审文稿或技术方案 | `cae-harness` 外部无头 | 展摘要并登记票据（限 `codex`、`claude`、`dsh`） | 剥离规则与草稿以防先入偏见，前后比对文件快照 |
| 评估大仓库体积并分波次跨端审阅与查盲区 | `cae-harness` 外部无头 | `read-plan` 离线评估，批处理持票执行 | 控制单波次上下文体积，`cross-check` 输出覆盖矩阵 |
| 限定白名单修改源码并在隔离工作树中运行单测 | `cae-harness` 外部无头 | `gate` 持票绑定写范围与验收命令 | 隔离工作树通过验收后检查宿主回写结果，回滚异常按回执核实 |

## 二、四客户端原生模式配合指南

四个客户端在各自生态内按原生方式工作，并与本仓库的安全边界协同配合。

### 1. Antigravity（`agy`）原生模式配合

| 原生模式或功能 | 适用场景 | 与本仓库的配合方式 |
| --- | --- | --- |
| `/grill-me` 与 `/plan` | 需求待澄清时交互访谈，或复杂改造前确定方案 | 原生放行；需要跨模型无草稿独立对比时，将定稿需求交给 `cae-harness` 盲出备选方案 |
| `/teamwork` | 跨模块大型工程需要多代理自治推进 | 显式发起后直接放行（含访谈与嵌套子代理），`R4` 写边界全程有效；结束后用 `reconcile` 与 `check-grounding` 独立核对 |
| `/boost` | 复杂推理或重构需要深入分析与多视角校验 | 适合同端深推；需要异构模型交叉复核时，在关键节点追加跨端 `audit` |
| `/swarm` | 拆分清晰、文件互不重叠的同端并行开发 | 并行编辑流在独立工作副本推进，可按编码与验收分工指定同端不同模型；合并前经主会话做依赖核对与回归测试 |
| `run_workflow` | 用 Python 编排扇出、流水线或聚合脚本 | 只读聚合放行，脚本写操作全程按 `R4` 执行有硬预算约束的静态 AST 预审 |
| `/goal` | 夜间或长时持续执行直至达标 | 默认 `advisory` 模式且 `/goal` 激活期间不被启发式压缩阈值强制中止；支持中英文取消口令，仅宿主截断或用户发出停止指令时才强制交接 |
| `/compact` | 主动压缩上下文释放窗口 | 正常触发无损原话归档与双窗口助手回复归档，且单独计数，不计入自动压缩熔断 |
| `/browser` | 网页交互与前端可视化排查 | 原生放行；进入收尾交接阶段仍放行 `browser_close` 清理页面 |
| `/schedule` 与 `automation` | 定时巡检、延时提醒或后台周期任务 | 日常直接使用；收尾期放行查询与取消已有任务，仅拦截新建周期任务 |
| `/learn` 与 `/plugin` | 总结经验生成局部技能或管理插件 | `/learn` 生成的 `.agents/`、`skills/` 与 `SKILL.md` 不触发长文交付误报；`/plugin` 可配合 `agy plugin validate --strict` 校验 |
| `research` 与 `readonly-*` | 快速检索、文献摘录与逐行核对 | 探索源码用原生 `research`；原文摘录与行号核验用 `readonly-reader`、`readonly-auditor`、`readonly-collaborator`，多路只读直接放行 |

### 2. Codex（`codex`）原生模式配合

| 原生模式或能力 | 适用场景 | 与本仓库的配合方式 |
| --- | --- | --- |
| `codex review` | 交互终端快速评审当前工作区改动 | 适合同端快审；跨模型独立盲审交由 `cae-harness audit` 或 `batch` |
| `codex sandbox` 与 `default_permissions` | 操作系统级目录与命令写边界防护 | 安装器兼容现代 `default_permissions`；`PreToolUse` 覆盖 `Bash` 命令越界并按 fail-closed `deny` 拦截，其余文件写边界由系统沙箱保障 |
| `codex agents` 与 `spawn_agent` | 原生子代理并行读写 | 仓库分发的 `readonly-*.toml` 声明只读规范与自身 `sandbox_mode = "read-only"`，不覆写父会话沙箱；同端只读直接放行 |
| `codex plugin` 与 `codex doctor` | 管理扩展包与检查运行环境 | 与 `install.py --audit-upgrade` 互补；交接策略单独落盘 `handoff/policy.json`，切换 `advisory` 与 `enforce` 不改写 `hooks.json` 字节，保护 `[hooks.state]` 信任哈希 |

### 3. Claude Code（`claude`）原生模式配合

| 原生模式或能力 | 适用场景 | 与本仓库的配合方式 |
| --- | --- | --- |
| `Agent`、`Task` 与 `claude --agents` | 委派只读审查或隔离实现子代理 | 分发的 `readonly-*.md` 通过 `disallowedTools`、`permissionMode: dontAsk` 与 `maxTurns` 实现平台级只读硬化 |
| `claude --worktree` | 隔离 Git 工作树试错或并行实现 | 与 `R4` 写边界协同，严禁未经批准在项目外目录手工新建工作树 |
| `claude --autocompact`、`--bg` 与 `--bare` | 长上下文自动压缩、后台会话与净室无钩子执行 | 由单入口 `uguard_hook.py` 协同：`SessionStart` 恢复原话与未决票据，`PostCompact` 登记压缩计数并对预刷盘事件准确去重，手动 `/compact` 独立计数；`--bare` 用于 `cae-harness` 净室隔离调用 |
| CC Switch 卡片与 `router.py` | 多供应商切换或主从分流 | 直连官方兼容接口可开箱即用；多卡切换使用配套 `ccswitch_admin.py`，本机私有选卡与停用项存入不进 Git 的 `fleet_profile.local.json` |

当本机客户端配额进入冷却窗口，或希望结合 Google Drive 同步目录在云端 Linux 沙箱开展长文重写、公理状态机推进与多路隔离盲审时，详见 [云端 Gemini 接力指南](cloud-gemini-relay.md)。

### 4. DeepSeek Harness（`dsh`）原生模式配合

| 原生模式或能力 | 适用场景 | 与本仓库的配合方式 |
| --- | --- | --- |
| `dsh plugin` 与 `dsh --patch` | 加载 Cordis 扩展包或配置补丁 | 安装器同步按端裁剪后的 `~/.dsh/AGENTS.md` 与三项课题技能，不改动既有 `.credentials.yaml` 或 `cordis.patch.yml` |
| `dsh --dump-config` 与原生文件沙箱 | 查看当前配置并在文件沙箱内运行 | 当前为 `no_lifecycle_hooks`（内置 `native_file_sandbox`），高严谨度跨端任务由 `cae-harness` 的隔离工作区与前后文件快照保障 |

> 本节与 `fleet_profile.json` 中的 `client_capability_baselines` 保持同步；当客户端发布新能力或主版本变化时，`install.py --audit-upgrade` 会在 `summary.evolution_signals` 中提示更新对应条目。

## 三、任务分流、显式点名与隔离级别

主会话保留用户自选的客户端、模型与推理强度。局部修改、紧耦合联动与本机环境排查留在主会话直接完成；大体积通读、长链数理推导、隔离编码验收与跨模型盲审交由 `cae-harness` 无头子进程执行。

手动调用 `cae_harness.py` 时，Windows 使用 `python -B -X utf8`，WSL2 与 Linux 使用 `python3 -B -X utf8`（PowerShell 续行符 `` ` `` 在 Bash 中替换为 `\`；未传 `--plan-dir` 时状态目录按当前调用端自动隔离）。先将 `HARNESS` 指向本机任意已安装客户端的技能脚本：

```powershell
# Windows PowerShell（按当前使用的客户端取消对应行注释）：
# $HARNESS = "$HOME\.gemini\config\plugins\user-guard\skills\cae-harness\scripts\cae_harness.py" # Antigravity
# $HARNESS = "$HOME\.codex\skills\cae-harness\scripts\cae_harness.py"                            # Codex
# $HARNESS = "$HOME\.claude\skills\cae-harness\scripts\cae_harness.py"                           # Claude Code
# $HARNESS = "$HOME\.dsh\skills\cae-harness\scripts\cae_harness.py"                              # DeepSeek Harness (DSH)
```

```bash
# WSL2 与 Linux Bash（按当前使用的客户端取消对应行注释）：
# HARNESS="$HOME/.gemini/config/plugins/user-guard/skills/cae-harness/scripts/cae_harness.py"    # Antigravity
# HARNESS="$HOME/.codex/skills/cae-harness/scripts/cae_harness.py"                               # Codex
# HARNESS="$HOME/.claude/skills/cae-harness/scripts/cae_harness.py"                              # Claude Code
# HARNESS="$HOME/.dsh/skills/cae-harness/scripts/cae_harness.py"                                 # DeepSeek Harness (DSH)
```

派工前可离线检查本机各端可用状态（不联网刷新，也不调用模型）：

```powershell
python -B -X utf8 "$HARNESS" probe --caller auto --redact
python -B -X utf8 "$HARNESS" assess --caller auto --redact
```

### 1. 显式点名与动态角色选路

用户指定客户端、模型、推理挡位或隔离级别时，通过 `--user-prompt` 按最高优先级（P0）锁定原话，不被角色推荐覆盖；未指定时按五类动态角色与隔离兼容性自动选路：

| 指令示例 | 调度解析方式 | 保护机制 |
| --- | --- | --- |
| “此步编码用 Codex 高强度完成”“交由 `<目标模型>` 复核脱敏” | 按 P0 锁定指定客户端或模型 | 自动补全上下文窗口声明并执行快照与脱敏；目标不可用或已停用时直接报错，不静默降级 |
| “以 `high` 挡运行”“用 `--isolation clean_room` 盲审文稿” | 锁定推理挡位或隔离级别 | 自动选路过滤不兼容后端；显式点名不兼容端直接拒绝，非 `fast` 专业角色降挡仍保留主力模型 |
| “由 Codex 与 DSH 并行交叉审查此模块” | 识别并列语义，不误锁单端 | 保留各分支独立的客户端、模型与隔离配置；多端共享同族模型时在确认卡给出独立性提示 |
| “推导弯曲网格 GCL 离散判据”“审查 `src/flux/` 边界相容性” | 按 `role:math`、`role:code`、`role:review` 或 `<client>:@<role>` 选路 | 跳过自动委派多层子代理的 `ultra`；审查命中守恒律、离散算子或权限越界关键词时自动升至 `max` 挡 |
| “提取三篇文献的控制方程与对应源码行号” | 调用同端 `readonly-reader`、`readonly-collaborator` 或 `readonly-auditor` | 严禁修改文件与运行测试，多路只读直接放行，不替代跨端独立审查 |

### 2. 四级正交隔离（`--isolation`）

`--isolation` 与后端、模型、持久化及读写模式正交组合（`--clean-room` 为 `--isolation clean_room` 的兼容别名，适用于 `task`、`audit`、`batch`、`plan` 与 `read-plan`）：

| 隔离级别 | 保留与剥离边界 | 支持后端与适用场景 |
| --- | --- | --- |
| `full` | 保留全局规则、安全钩子（DSH 为原生文件沙箱）与全局技能 | `codex`、`claude`、`dsh` 默认值；常规推导、编码验收与遵循全局规范的审查 |
| `no_skills` | Codex 与 DSH 通过临时目录剥离技能包，AGY 与 Claude 附加 `--disable-slash-commands`；保留规则与钩子或沙箱 | 四端通用（`agy` 默认值）；减少技能文档对上下文的占用 |
| `hooks_only` | 保留凭据与安全钩子，剥离全局规则与技能 | 仅 `codex`、`claude`；`agy` 与当前 `dsh` 明确报错 |
| `clean_room` | 仅保留凭据，剥离规则、钩子、技能、项目自动说明与斜杠命令 | 仅 `codex`、`claude`、`dsh` 且限只读；单装 `agy` 不支持此级别 |

### 3. 常见协作模式

具体角色映射与运行参数由 [fleet_profile.json](../template/user-guard/skills/cae-harness/fleet_profile.json)（叠加同级 `fleet_profile.local.json`）统一管理。日常常用以下六类编排方式：

| 协作目标 | 对话表述示例 | 编排方式 |
| --- | --- | --- |
| **重大架构无草稿双方案** | “请两家客户端各自独立提出重构方案，不看当前草稿” | 经 `batch` 或 `clean_room` 仅传原始需求与约束，独立产出方案后再逐条对比整合 |
| **方向争议两步净室盲审** | “先净室盲推最小方案与反例，再回仓库核验现行接口约定” | 仅在路线存在实质分歧时按需启用：首步空上下文推演原语与反例，次步回仓核对调用方，汇总保留审查但书 |
| **方案权衡与开销估算** | “并行评估几种离散与存储结构，核算计算与内存开销” | 并行分析各候选方案的复杂度、内存上限与边界条件，由主会话归档结论 |
| **关键命题正反双路推导** | “正向推导该命题，并由另一路构造反例与退化边界” | 一路审慎模型正向推导，另一路高强度模型针对初稿排查反例与奇点边界 |
| **限定或排除特定客户端** | “排除 Codex，用其余可用端并行审查” | 自动跳过被排除客户端；单端自动异构双审仅适用于具备双系列的 `agy`，其余单端双审需显式指定双模型 |
| **低成本表面格式初筛** | “低开销快速核查拼写、排版与链接格式” | 走 `role:fast` 轻量槽位与低消耗挡位，不替代核心数理与代码审查 |

## 四、大仓库分片阅读、参考文件暂存与批次归约

面对大型求解器仓库或超长技术文档，直接全量读入容易频繁压缩或跳行漏读。建议按 **读前评估分片 → 审批执行批次 → 跨端核对与变更核对** 三步推进：

```powershell
# 1. 离线读前评估与分片（保存阅读计划 JSON 并导出工作流规范）
python -B -X utf8 "$HARNESS" read-plan `
  --target "<项目根目录>" --shared-files "AGENTS.md" --cross-client-mode risk-tiered `
  --output "<阅读计划JSON>" --emit-spec "<分片工作流.json>"

# 2. 离线生成确认单与待批票据（本地交互省略 --redact 以保留可点击链接）
python -B -X utf8 "$HARNESS" plan `
  --spec-file "<分片工作流.json>" --session-id "<当前会话标识>" --plan-dir "<授权票据目录>" `
  --user-prompt "<用户点名原话>" --output "<计划回执路径>" `
  --workflow-bg "通量与边界模块已更新" `
  --workflow-goal "按保守波次跨端只读核查源码与配套文档" `
  --workflow-impact "纯只读核查并保存回执，零源码改动"

# 3. 获批后登记票据并运行外部无头批次
python -B -X utf8 "$HARNESS" plan `
  --approve-ticket "<票据标识>" --session-id "<当前会话标识>" --plan-dir "<授权票据目录>" --user-prompt "<用户点名原话>"
python -B -X utf8 "$HARNESS" batch `
  --ticket "<票据标识>" --session-id "<当前会话标识>" --plan-dir "<授权票据目录>" `
  --user-prompt "<用户点名原话>" --output "<批次回执路径>" --redact

# 4. 离线跨端覆盖核对并并轨至总变更核对表
python -B -X utf8 "$HARNESS" cross-check `
  --target "<项目根目录>" --receipt "<批次回执路径>" --read-plan "<阅读计划JSON>" --output "<跨端核对JSON>"
python -B -X utf8 "$HARNESS" reconcile `
  --target "<项目根目录>" --base-ref HEAD --cross-check "<跨端核对JSON>"
```

### 1. 跨工作区只读参考文件暂存（`--ref-files` / `ref_files`）

当审查、推导或编码任务需要参考 `--target` 之外的标准文档、公式附录或接口规范时，不再手工把外部文件拷贝进项目仓库，直接通过 `--ref-files`（可重复传入）或在 `batch` 规范流对象中声明 `ref_files`：

```powershell
python -B -X utf8 "$HARNESS" task `
  --kind review --engine codex:@review --target "<项目根目录>" `
  --files "src/flux/hllc.py" --ref-files "<外部规范文件绝对路径>" `
  --task "对照外部接口规范核查通量函数签名与边界保护" --output "<回执路径>" --redact
```

脚本对跨工作区参考文件执行以下保护流程：

- **启动前强校验**：要求传入绝对路径、目标为常规文件且路径链无符号链接或重解析点；支持 `task`、`audit`、`gate`、`plan`、`batch` 与 `followup` 六个子命令。
- **自动暂存与零污染清理**：执行前按执行方式将参考文件镜像至暂存工作区的 `.cae_ref_inputs/` 或独占临时目录，供无头子进程读取，同时将其逻辑路径、镜像路径与相对路径纳入 `citation_audit`（引用已声明参考文件不再误报 `missing_files`）；任务结束时仅清理本次新建的镜像文件与空目录，不误删已有目录内容，也不触发 `scope_violation`。
- **未声明外域路径诊断与显式置空**：若任务文本中提及工作区外路径却未通过 `--ref-files` 声明，前置诊断会在回执 `undeclared_ref_paths` 与 `preflight_diagnostics` 中如实告警。多流 `batch` 中，单条流显式写 `"ref_files": []` 会保留空列表，不会继承命令行全局 `--ref-files`。

### 2. 多波次规范与确定性 `delivery_outcome` 归约

手动编写多波次 `--spec-file` 的示例（含 `ref_files` 与净室隔离）：

```json
[
  {"stream_id":"S1","wave":1,"channel":"cae_harness_headless","kind":"review","engine":"codex:@review","target":"<项目根目录>","files":["src/flux/hllc.py","docs/spec.md"],"ref_files":["<外部标准文档绝对路径>"],"negative_scope_files":["docs/cancelled.md"],"subtask":"核对离散通量接口、守恒性实现与外部规范一致性"},
  {"stream_id":"S2","wave":2,"channel":"cae_harness_headless","kind":"review","engine":"dsh:@review","isolation":"clean_room","target":"<第二份文件路径>","ref_files":[],"subtask":"空上下文核对边界条件与配置参数"}
]
```

多流批次执行与结算遵循四条明确规则：

- **简洁确认与作废取消**：轻任务在阈值内静默执行；重负载将 4 列总览与 14 项明细写入 `<ticket_id>_card.md`，对话界面仅展示三句话摘要与明细链接。方向变更导致未决票据作废时，经用户授权并核实票据号与状态后，可执行 `plan --cancel-ticket` 取消（已批准票据须加 `--force`）。
- **跨端双审显式分端**：两个 `role:review` 不保证落到不同厂商客户端，交叉盲审应显式指定不同客户端（或直接调用 `audit --left ... --right ...`）；跨端共享同族模型时 `plan` 会提示独立性风险。
- **批次结算与失败阻断**：从 `delivery_outcome` 读取全部成功、部分成功或全部未成功的结果；已阻断的流计入 `failed_count`，其中的阻断数另记在 `blocked_count`。所有流均已阻断时，批次 `status=blocked`，交付结果为 `failed`。同一目录前波次可写流失败时，后续波次默认中止，显式允许上游失败后运行的只读流除外。
- **变更核对与真终态校验**：重负载完成后自动写入 `<run_id>_reconcile.md`（不污染业务仓库）。`reconcile` 优先消费批次 `delivery_outcome` 与计数，并对 `gate` 流严格核验顶层 `status`、`gate_passed`、`isolated_worktree_committed` 与 `scope_verified`，不会因历史轮次曾通过而掩盖终态失败或回写冲突。

## 五、求解器隔离编码与定量验收流程

### 1. 无头任务单五要素

外部无头子进程无法读取主会话历史。在 `--task-file` 中写明以下五项，可大幅降低返工概率：

1. **物理方程与符号约定**：守恒变量顺序、无量纲参考量（如 $L_{\text{ref}}, U_{\text{ref}}, \rho_{\text{ref}}$ ）、界面单位外法向 $\mathbf{n}$ 指向、状态方程与边界相容条件；
2. **目标工作区路径**：对应 `--target` 根目录；
3. **必读源码与精确行号**：标明参考实现与测试夹具的起止行号，避免无范围扫描大目录导致超时；
4. **写范围白名单与禁止项**：可写任务配合 `--write-scope` 限定路径，只读任务声明零修改，明文禁止放宽容差或删改断言；
5. **可执行验收命令**：配合 `--verify-cmd` 执行守恒残差、数值导数比对或收敛阶单测。

### 2. 二维 Euler HLLC 示例与隔离工作树回写

````markdown
# 任务：实现二维可压缩 Euler 方程 HLLC 界面通量并通过离散守恒测试

## 1. 物理与符号约定
- 控制方程：二维守恒型可压缩 Euler 方程，守恒变量顺序 `U = [rho, rho*u, rho*v, E]^T`（`E` 为单位体积总能），理想气体状态方程 `p = (gamma - 1) * (E - 0.5 * rho * (u^2 + v^2))`，`gamma = 1.4`。
- 法向与通量方向：单元界面单位外法向 `n = (nx, ny)` 由左单元 `L` 指向右单元 `R`；返回值 `F_hat` 为沿 `n` 流出左单元 `L` 的数值通量（右单元对应界面累加 `-F_hat`）。

## 2. 必读源码与参考接口
- `src/flux/rusanov.py` 第 1–68 行：对齐 `compute_flux(u_left, u_right, normal, gamma)` 签名与负密度、负压强保护逻辑。
- `tests/test_flux_conservation.py` 第 1–95 行：复用自由流保持与周期网格离散守恒测试夹具。

## 3. 允许修改范围与禁止事项
- 仅允许新建或修改 `src/flux/hllc.py` 和 `src/flux/__init__.py`。现有守恒测试作为只读验收依据。
- 严禁放宽双精度容差（`rtol=1e-13, atol=1e-14`）或删改已有断言。

## 4. 定量验收判据
- 静止接触间断算例（左右法向速度 `un = 0`、压强相等 `pL = pR = p`、密度存在阶跃）界面数值通量在双精度容差内等于 `[0, p*nx, p*ny, 0]^T`，跨间断零数值耗散抹平；
- 周期网格 `O(1)` 无量纲随机扰动初值单步推进后，全局质量、动量、总能离散守恒残差均小于 `1e-14`。
````

先经 `plan` 登记写范围与验收命令并取得批准，再持 `--ticket` 启动 `gate` 验收流程：

```powershell
python -B -X utf8 "$HARNESS" gate `
  --caller auto --worker role:code --target "<项目根目录>" --task-file "task_hllc.md" `
  --write-scope "src/flux/hllc.py" --write-scope "src/flux/__init__.py" `
  --verify-cmd "pytest -q tests/test_flux_conservation.py" `
  --ticket "<票据标识>" --session-id "<当前会话标识>" --plan-dir "<授权票据目录>" `
  --output "<验收回执路径>" --redact
```

先核对回执中的 `isolated_worktree`。Git 仓默认可使用独立工作树，同波次并发写入同一非 Git 目录时可使用临时副本。关闭隔离、部分互操作路径或直接在非 Git 目录运行时，需要按实际工作目录核对改动。

1. 验收命令点名的现有测试、配置与容差文件须放在本流写范围之外。缺少必要网格时，可在任务正文独立一行写 `必需输入: data/grid.dat`。代理报告阻断后，总控复核原始要求、磁盘状态和改动范围。证据成立时跳过验收和升挡。
2. 验收确实返回失败且范围复核通过后，门禁才依据报错返修。在同一隔离工作树、同一执行变体且原会话可恢复的条件下，最多自动续接两次。升挡或启动前确认历史失效时新开会话。逐轮核对 `session_start`、验收退出码和本轮 Token，留意未报告用量的轮次。
3. 验收通过后还要核对宿主交付。隔离流只有成功回写才会标为 `isolated_worktree_committed: true`。失败时先看 `uncommitted_worktree_changes`。若回滚也出错，应核查 `host_residual_changes` 或 `host_changes_unverified`，再判断宿主文件是否需要恢复。

### 3. 高风险求解器四步协同流程

对于高阶通量分裂、弯曲网格几何守恒律（GCL）或隐式解析雅可比等核心模块，建议按四步推进：

```mermaid
flowchart TD
    S1["1. 同端只读梳理<br/>三端原生 readonly-* 子代理<br/>摘录文献公式与源码行号"] --> S2["2. 独立数理推导<br/>cae-harness task --kind math<br/>role:math + 只读快照"]
    S2 --> S3["3. 隔离工作树编码与定量门禁<br/>cae-harness gate --worker role:code<br/>--write-scope + --verify-cmd"]
    S3 -->|verify_exit_code != 0 且未达上限<br/>回传真实报错修正| S3
    S3 -->|达上限仍未通过| F["丢弃隔离工作树并如实汇报失败现场"]
    S3 -->|gate_passed == true 且原子回写完成| S4["4. 跨端分级审查与终审<br/>audit + check-grounding --strict<br/>主会话亲自核对原文件行号"]
```

审查阶段遵守两项质量约束：

- **严重度分级**：仅将具备明确触发条件或复现链路的实质缺陷标为阻断级（`critical` 或 `high`，如破坏守恒律、边界条件失配或越界写入）；风格与局部改进建议记为参考级（`medium` 或 `low`），不借无复现条件的假想反复退回。
- **文档盲读与事实双检**：长篇论文、报告或规格文档（`.tex`、`.md`、`.rst`）可经兼容后端运行 `task --kind review --isolation clean_room` 排查表达断层，整篇重写后全仓运行 `check-grounding --target "<项目根目录>" --strict --doc-hygiene` 同步核验事实依据、本地图件引用、定理证明完整度与文档分层卫生。

## 六、超时续接、压缩恢复与日常排查

### 1. 持久化续接、纯思考空交付收口与超时抢救

后台运行期间可从票据状态目录查看进展。下例中的 `--run-id` 来自本次运行，`--stream` 使用票据中的流标识（`stream_id`）。

```powershell
python -B -X utf8 "$HARNESS" status --run-id "<运行标识>" --plan-dir "<授权票据目录>"
python -B -X utf8 "$HARNESS" trace --run-id "<运行标识>" --stream S1 --offset 0 --limit 20 --plan-dir "<授权票据目录>"
python -B -X utf8 "$HARNESS" wait --run-id "<运行标识>" --mode all --timeout 30 --plan-dir "<授权票据目录>"
```

下一页从上一页的 `next_offset` 读取。心跳表示观察器仍在更新，`last_progress_at` 表示最近一次实质进展。若等待返回 `observation_timeout`，任务可以继续运行。若返回 `stale`，先复核子进程和最终回执。

遇到人工锁拒绝时，在发起调度的那一侧运行 `python -B -X utf8 "$HARNESS" human-locks`。核对生效限制后，用同一会话和状态目录执行 `human-locks --sync-generation <代次>` 登记已读。限制变更在下一次权限检查时生效。

1. **从持久化回执续接**：外部无头会话默认持久化保存（传入 `--ephemeral` 可关闭）。复核疑点或从超时断点续查时运行 `followup`，脚本自动继承原回执的 `kind`、`file_line_ranges`、`planned_files`、`ref_files`、隔离级别与权限边界（`audit` 原回执同步恢复结构化 Schema 与审计角色）：
   ```powershell
   python -B -X utf8 "$HARNESS" followup --receipt "<回执路径>" --stream S1 --task "补充核对第 42 行边界条件符号" --output "<追问回执>" --redact
   ```
2. **纯思考空交付同会话只读收口**：当无头进程正常退出但仅产生内部推理而无可见正文（`thinking_only_empty_output`）时，引擎会在同一持久化会话内自动追加**至多一次禁用工具的紧凑只读收口**（回执标记 `thinking_only_wrapup: true`），催收结构化正文结论且绝不循环。
3. **软硬超时抢救与终态失败短路**：临近硬超时先尝试降挡收口，并对软硬超时优先抢救已通过 Schema 校验的终态回执（标记 `timeout_completed_output_salvaged: true`）；若事件流尾部明确包含终态失败记录，则立即短路返回失败，绝不误捞历史回执。硬超时统一将可见回复（`last_messages`）与脱敏内部推理摘录（`reasoning_excerpt`）分栏保存，不将草稿冒充正式交付。

### 2. 压缩恢复与跨会话交接

Antigravity、Codex 与 Claude Code 的交接门禁默认采用温和提醒（`advisory`），DSH 无生命周期钩子需按上下文体量人工适时收口。自动压缩或手动 `/compact` 后，三端钩子通过预写发布意图机制保障已核实原话归档不丢失，超预算时优先保障最新用户指令与近期已核实裁定，并准确区分短句纠正与有效回指肯定。发生路线变更时，交接提示词按需补充已否决与替代路线；切换新会话后先离线复核旧票据，再在当前会话重新确认或按授权取消作废票据：

```powershell
python -B -X utf8 "$HARNESS" plan --resume-ticket "<票据标识>" --plan-dir "<授权票据目录>" --user-prompt "<用户点名原话>"
```

### 3. 日常排查速查表

| 常见现象或回执状态 | 常见原因 | 处理方式 |
| --- | --- | --- |
| `worktree_commit_conflict` | 隔离工作树运行期间，宿主仓库同一文件被并发改动或目录类型变化 | 宿主原树未被污染；先用 `git status` 检查宿主改动，提交或暂存后再重跑任务 |
| `undeclared_ref_paths` 告警或外部文件不可读 | 任务要求读取工作区外文件，但未通过 `--ref-files` / `ref_files` 声明 | 补传 `--ref-files "<外部文件绝对路径>"`（要求常规非链接文件）重新执行 |
| `thinking_only_empty_output`（单次收口后仍为空） | 任务范围过宽导致模型在思考阶段耗尽输出预算 | 缩小 `--files` 或切分行段，或用 `followup --effort medium` 聚焦单个问题追问 |
| `scope_violation`（发生在 `verify_cmd` 之后） | 验收命令在白名单外生成了非构建类文件，或改动了受保护目录 | 检查验收脚本的输出路径，将临时产物导向系统临时目录或合规构建目录 |
| `batch` 回执 `delivery_outcome` 为 `partial` 或 `failed` | 部分或全部无头流失败、超时、越界或前波次可写流阻断 | 查看 `<run_id>_reconcile.md` 与各流 `status`/`error`，修复单流后重开或续接 |
| Antigravity 周额度消耗偏快或票据报 `quota_warning` | 超长会话缓存失效、高频 `/teamwork` 多代理通信、复杂串联命令触发后台工具安全预检 | 适时按 R9 切新会话、拆分短命令并把重度写改分流至 Codex；需要更新余量时运行 `cae_harness.py probe --refresh-usage` 或 `plan --refresh-usage` |
| Codex 钩子未触发或 `--audit-upgrade` 报漂移 | 首次同步未确认 `/hooks` 信任，或 Windows 与 WSL2 仅同步了一侧 | 在 Codex 交互终端执行 `/hooks`，并在 Windows 与 WSL2 两侧分别核验 `install.py --audit-upgrade` |

### 4. 定量证据分级（`R3.6`）

阶段汇报与合入审查须如实标注所处验证等级，未执行环节直接标明“未验证”：

| 证据等级 | 判定标准与回执特征 | 典型科学计算与工程判据 |
| --- | --- | --- |
| **`L1` 源码或配置落盘** | 源码、接口或配置已写入磁盘，尚未编译或未运行验收命令（`verification_executed: false`） | 静态结构与语法完整，待目标环境编译与测试 |
| **`L2` 编译或离线单测** | 目标编译器编译无误，单模块输出与解析公式及离线规范一致（`gate_passed: true`） | 解析雅可比与有限差分或复步导数相对误差达标；退化边界与离线单测全部通过 |
| **`L3` 守恒与不变量实测** | 算子在封闭、周期域或弯曲网格下保持守恒律与状态不变量（`gate_passed: true`） | 自由流保持（GCL），全局质量、动量、总能离散守恒残差达双精度机器零量级（ $10^{-14} \sim 10^{-12}$ ）；并发锁与隔离回写零越界 |
| **`L4` 收敛阶与基准达标** | 在光滑解或制造解（MMS）加密序列（ $h, h/2, h/4, \dots$ ）上达到设计阶数 $p$ ，或吻合标准算例 | 经验收敛阶 $\text{EOC} = \frac{\log(E_1 / E_2)}{\log(h_1 / h_2)}$ 稳定逼近设计阶数 $p$ ；Sod 与 Lax 激波管、顶盖驱动方腔等吻合文献基准 |

高内存三维网格生成、大型 C++ 或 Fortran 并行编译与长时数值模拟，按 `R10` 置于 WSL2 等隔离环境运行。

## 七、按需专项技能配合

两项专项技能均零常驻钩子，仅在用户明确点名时按需加载。

### 1. 按需公理审查与净室 `packet_replay`（`cae-axioms`）

课题涉及前提冲突拆解、多模块边界核查、数值格式约束定位或连续介质守恒与热力学相容性审查时，可点名加载 [cae-axioms](../template/user-guard/skills/cae-axioms/SKILL.md)。经典文献溯源与外部仓库边界见 [分层文献与归属声明](../template/user-guard/skills/cae-axioms/references/layer-citations.md)。

![按需公理审查与硬状态机架构](assets/axiom-machine-architecture.svg)

实际使用按三步推进：

1. **按任务性质选择档位（`--profile`）**：通用软件架构、配置策略与跨模块边界审查选用 `--profile core`（四关链 `L0`–`L3`，不含物理与 CAE 字段，纯书面评议可显式启用非反身文本支）；偏微分方程离散、理性力学与仿真建模选用 `--profile cae`（五关链 `S0`–`S4`，保留现役 CAE 门禁的形式数学、理性力学与离散验收义务）。
2. **离线推进结构审查，根冲突即刻截断**：将 `AXIOM_GATE` 指向本机已安装的 `skills/cae-axioms/scripts/axiom_gate.py`，依次执行 `init` 与 `advance`；需要验证带类型相继式推导图、前提赤字、有限模型解释或项目 Lean 证明绑定时，调用同目录的 `axiom_kernel.py check` 与 `export-faithfulness-packet`。根层关口确立不可满足冲突时锁入 `HALT_ROOT_CONFLICT`，仅允许经 `resolve` 派生新子单；离线到达 `STRUCTURE_PASSED` 不等同独立核验通过，严禁脱离 `verify-replay` 整单升格回执在纯文本报告中直接标注 `VERIFIED_*` 标签。
3. **净室复演终审与可选 Lean 4 纯核校验**：现役 `axiom_gate.py` 案卷先执行 `export-packet` 导出剥离主会话自评的纯净复演包。再经 `cae_harness.py plan --clean-room --target "<复演包目录>" --workflow-goal "净室复演 packet_sha256=<64位包哈希>" --save-ticket --session-id "<主会话ID>"` 建票，并经 `plan --approve-ticket` 获批。随后经兼容后端（`codex`、`claude` 或 `dsh`；单装 Antigravity 最高止步 `STRUCTURE_PASSED`）持票运行 `cae_harness.py task --clean-room --target "<复演包目录>" --kind review --ticket "<票据标识>" --task "<盲审指令>" --output "<净室回执.json>"`。最后执行 `verify-replay` 交叉验签票据、变更核对 `run_id` 与当轮实跑探针（须传 `--allow-probe-exec` 重跑）或真内核编译 Lean 见证，方可升格 `VERIFIED_NO_T` 或 `VERIFIED_T_ASSERTED`。本机或 WSL2 安装 Lean `4.36.x` 时，可运行 `check-lean --profile core --run-lean` 或 `--profile cae --run-lean`（Windows 下经 WSL2 校验须同时传 `--run-lean --wsl-lean`）执行零 Mathlib 真内核重放核验。新核推导图不执行项目 Python 探针，本机直接运行 `axiom_kernel.py check --run-lean` 核验项目定理绑定以取得 `KERNEL_VERIFIED`。

### 2. 按需学术写作与改稿（`cae-writing`）

撰写或大幅改写中文期刊论文、英文期刊论文、学术专著、科研报告及审稿回复时，可点名启用 [cae-writing](../template/user-guard/skills/cae-writing/SKILL.md)。写作遵循项目自有规范优先与单一主执笔连贯成稿原则；长篇文稿（超 20 KB）先在会话临时笔记区提炼已核实的公式与数值基准表，再按逻辑章节有界分块落盘，并将定稿、双语版本与净室盲读拆分为独立零压缩会话。终稿经兼容后端运行 `cae_harness.py task --isolation clean_room --kind review` 盲读查断层，并以 `check-grounding --target "<项目根目录>" --strict --doc-hygiene` 全仓校核；处于同行评议保密期的他人未发表稿件严禁输入在线模型。
