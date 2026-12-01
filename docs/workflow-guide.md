# 科学计算与工程研发工作流指南

本文面向已完成本机全局安装（见 [仓库总说明](../README.md#二安装与快速上手)）的科研人员与工程师，先说明整体协作结构与子代理通道选择规则，再结合偏微分方程（PDE）求解器与系统软件研发场景，介绍四客户端原生模式配合、跨端派工选路、大型仓库分片阅读、求解器编码验收流程、压缩恢复与按需技能协同。

底层模块与单入口钩子细节见 [架构设计与钩子说明](architecture-and-hooks.md#三全通道确认票据与三端四阶段钩子)，完整命令参数与确认单字段定义见 [cae-harness 技能规程](../template/user-guard/skills/cae-harness/SKILL.md#两道可用性检查与跨端确认单)。

---

## 一、系统总览与子代理通道选择

本节概述四客户端整体协作流程与子代理分流规则，便于在常规课题研发中按需选择执行通道。

![四客户端协作总览：入口、子代理通道与后台校验](assets/user-panorama-overview.svg)

### 1. 基本使用步骤

1. **完成本机全局同步**：在配置仓库根目录运行 `install.py`（先执行 `--dry-run --yes` 预览，确认后再同步；同时使用 Windows 与 WSL2 时须在两侧分别同步；Codex 首次安装单入口钩子后，在交互终端执行一次 `/hooks` 确认信任哈希）。
2. **在课题目录直接工作**：无需向课题仓库复制任何配置文件。日常局部修改、方案规划与同端并发读取直接通过当前客户端原生功能完成；Antigravity、Codex、Claude Code 由后台单入口钩子持续检查工作区写边界与压缩恢复状态，DeepSeek Harness 依托原生文件沙箱与外部快照兜底。
3. **跨端审查与隔离验收经 `cae-harness` 调度**：外部跨端统一以无头子进程运行（架构不提供外部有头模式）。轻任务在阈值内静默放行；重负载由主会话先生成三句话确认摘要与票据明细文件，用户批准后在隔离环境中执行并产出机械对账表。
4. **按需调用专项技能**：两项专项技能均零常驻钩子。撰写论文、专著或科研报告时点名启用 `cae-writing`；核查前提冲突、跨模块边界或连续介质公理时点名启用 `cae-axioms`。

### 2. 子代理通道选择：客户端原生与 `cae-harness`

发起子代理或并行任务时，先判断是否跨客户端协作，再判断是否需要空上下文盲审、白名单验收或大仓库分片编排：

![子代理通道选择流程：客户端原生与 cae-harness](assets/subagent-routing-decision.svg)

| 典型任务与指令示例 | 对应执行通道 | 确认方式 | 后台校验范围 |
| --- | --- | --- | --- |
| Antigravity 中显式调用 `/teamwork`、`/swarm`、`/boost` | 当前客户端**内部原生** | 免外置票据，直接放行 | 全程执行 `R4` 项目目录外写边界拦截 |
| 三端同端启动多路只读子代理并行查阅源码并摘录行号 | 当前客户端**内部只读**（`readonly-*`） | 免外置票据，直接放行 | 按宿主只读约束执行，禁止修改文件与运行测试 |
| AGY 或 Claude 常规对话中模型提议启动可写内部多代理 | 当前客户端**内部原生** | 由宿主弹出原生确认（`ask`） | 全程执行 `R4` 项目目录外写边界拦截 |
| 指定另一客户端编写求解器或独立交叉审查 | **`cae-harness` 外部无头** | 重负载展三句话摘要与票据明细，批准后执行 | 离线核查路由与可读额度，完工生成机械对账表 |
| 以空上下文（`clean_room`）委托独立模型盲审文稿 | **`cae-harness` 外部无头** | 展摘要并登记票据，批准后执行（限 `codex`、`claude` 或 `dsh`） | 剥离草稿与历史以防锚定偏见，前后核验文件快照 |
| 评估大仓库体积后分波次跨端审阅并检查覆盖盲区 | **`cae-harness` 外部无头** | `read-plan` 离线评估，执行批次持票确认 | 控制单波次上下文体积，`cross-check` 输出覆盖与分歧 |
| 限定目录白名单修改源码并强制运行定量单测 | **`cae-harness` 外部无头** | `gate` 持票绑定写入范围与验收命令 | 越界写入拒收，通过验收后输出 `reconcile` 对账表 |

概括而言，同客户端内的常规开发与只读检索直接调用宿主原生能力（Antigravity 可在 `/swarm` 中按需指定同端不同模型，DSH 仅单端或 `cordis_plugin_bundle`）；涉及跨客户端协作、空上下文盲审、写入白名单验收或大仓库分片编排时，交由 `cae-harness` 外部无头通道执行。

---

## 二、四客户端原生模式与本仓库协作指南

基于上述同端与跨端分工，四个客户端的原生模式与本仓库的配合方式如下：

### 1. Antigravity（`agy`）各原生模式用法与配合

| 原生模式或功能 | 适用场景 | 与本仓库的配合方式 |
| --- | --- | --- |
| `/grill-me` 与 `/plan` | 需求模糊时先交互澄清，或复杂改动前对齐执行计划 | 原生交互直接放行；需要跨模型双盲方案对比时，再把定稿需求交给 `cae-harness` 盲出备选方案 |
| `/teamwork` | 大型跨模块工程需要多代理自治推进 | 用户显式发起后直接放行（内部访谈与嵌套子代理均免外置票据），`R4` 写边界全程有效；收口后再用 `reconcile` 与 `check-grounding` 独立核账 |
| `/boost` | 复杂研究或编码需要深思熟虑与多视角校验 | 适合同端深推理直接推进；若需要异构模型交叉挑刺，在关键节点再追加跨端 `audit` |
| `/swarm` | 明确拆分为多个独立编辑分片的同端并行开发 | 并行编辑流各自在隔离工作副本推进，并可为编码与验收分流指定同端不同模型；合并前由主会话做 `reconcile` 依赖核对与全量回归 |
| `run_workflow` | 需用 Python 编排扇出、流水线或规则聚合的多步代理任务 | 只读聚合直接放行，脚本与路径写操作全程按 `R4` 执行静态 AST 边界预审（兼容关键字传参与别名防绕过） |
| `/goal` | 夜间或长时持续推进直至达标 | 默认 `advisory` 模式且 `/goal` 激活期不因启发式压缩次数强杀；支持中英文取消口令，仅宿主真实截断或用户喊停时才强制交接 |
| `/compact` | 主动压缩历史释放上下文窗口 | 正常触发无损原话归档与双窗口助手回复归档，且单独计数，不计入自动压缩抖动熔断 |
| `/browser` | 网页交互、前端可视化排查与表单流程 | 原生放行；进入强制收尾期仍放行 `browser_close` 清理页面 |
| `/schedule` 与 `automation` | 定时巡检、延时提醒或后台周期任务 | 日常直接使用；收尾期放行查询与取消已有定时，仅拦新建周期任务 |
| `/learn` 与 `/plugin` | 总结经验生成局部技能，或查看管理插件 | `/learn` 生成的课题 `.agents/`、`skills/` 与 `SKILL.md` 不触发论文长文免审提醒；`/plugin` 校验可配合 `agy plugin validate --strict` |
| `research` 与 `readonly-*` | 快速代码检索、长文献摘录与逐行核对 | 探索源码用原生 `research`；严格原文摘录与行号核验用 `readonly-reader`、`readonly-auditor`、`readonly-collaborator`，多路只读直接放行 |

### 2. Codex（`codex`）原生模式与配合

| 原生模式或能力 | 适用场景 | 与本仓库的配合方式 |
| --- | --- | --- |
| `codex review` | 本机交互终端快速评审当前工作区改动 | 适合同端快评；重大架构或跨模型盲审再交给 `cae-harness audit` 或 `batch` |
| `codex sandbox` 与 `default_permissions` | 操作系统级目录与命令写边界防护 | 安装器兼容新版 `default_permissions`；因上游 `PreToolUse` 主要覆盖 `Bash` 且不支持 `ask`，越界命令按 fail-closed `deny` 拦截，其余文件写边界由 OS 沙箱兜底 |
| `codex agents` 与 `spawn_agent` | 原生子代理并行读写 | 仓库下发的 `readonly-*.toml` 声明只读提示约束与自身 `sandbox_mode = "read-only"`（不覆写父会话沙箱配置，须配合父会话沙箱边界）；同端只读直接放行 |
| `codex plugin` 与 `codex doctor` | 管理 Codex 扩展包与排查环境健康 | 与 `install.py --audit-upgrade` 互补；交接策略单独落盘 `handoff/policy.json`，在 `advisory` 与 `enforce` 间切换不改动 `hooks.json` 字节，保护 `[hooks.state]` 信任哈希 |

### 3. Claude Code（`claude`）原生模式与配合

| 原生模式或能力 | 适用场景 | 与本仓库的配合方式 |
| --- | --- | --- |
| `Agent`、`Task` 与 `claude --agents` | 委派只读审查或隔离实现子代理 | 仓库下发的 `readonly-*.md` 通过 `disallowedTools`、`permissionMode: dontAsk` 与 `maxTurns` 实现平台级硬只读 |
| `claude --worktree` | 隔离 Git 工作树试错或独立实现 | 与仓库 `R4` 写边界协同；切忌在未获授权的项目外目录手工创建工作树 |
| `claude --autocompact` 与 `--bg` | 长上下文自动压缩与后台会话执行 | 与单入口 `uguard_hook.py` 配合：`SessionStart` 负责无损原话与票据恢复，`PostCompact` 负责压缩计数登记与同偏移去重，手动 `/compact` 独立计数 |
| CC Switch 卡片与 `router.py` | 多供应商切换或主从分流 | 直连官方兼容接口即可开箱使用；多卡切换推荐用配套 `ccswitch_admin.py`，本机私有卡片与模型启停覆盖存入不进 Git 的 `fleet_profile.local.json` |

### 4. DeepSeek Harness（`dsh`）原生模式与配合

| 原生模式或能力 | 适用场景 | 与本仓库的配合方式 |
| --- | --- | --- |
| `dsh plugin` 与 `dsh --patch` | 加载 Cordis 扩展包或配置补丁 | 安装器同步裁剪后的 `~/.dsh/AGENTS.md`（剔除伪硬钩子与只读代理条款）与三项课题技能，不改动 `.credentials.yaml` 或 `cordis.patch.yml` |
| `dsh --dump-config` 与原生文件沙箱 | 查看当前生效配置并依托内置文件只读沙箱执行 | DSH 现阶段为 `no_lifecycle_hooks`（内置 `native_file_sandbox`），高严谨度跨端任务通过 `cae-harness` 的隔离工作区与前后文件快照兜底 |

> 本节与 `fleet_profile.json` 中的 `client_capability_baselines` 联动：客户端发布新能力或主版本跃迁时，`install.py --audit-upgrade` 会在 `summary.evolution_signals` 中自动提示同步更新本使用指南。

---

## 三、任务分流、显式点名与角色选路

主会话保持用户选定的客户端、模型与推理强度。局部修改、强耦合小步联动、零星审查修订与本机环境操作留在主会话直接闭环；大体积通读、长链数理推导、成块求解器实现与跨模型独立审查交由隔离无头子进程执行，仅带回摘要与落盘链接。

需要手动调用 `cae_harness.py` 时，Windows 统一使用 `python -B -X utf8`，WSL2 与 Linux 使用 `python3 -B -X utf8`（下文 PowerShell 续行符 `` ` `` 在 Bash 中请替换为 `\`；`<...>` 按实际课题替换，未传 `--plan-dir` 时状态目录自动按当前调用端隔离落盘）。先将 `HARNESS` 指向本机任意已安装客户端对应的技能脚本：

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

派工前可离线核查本机各端可用状态（仅读取本地配置，不触发联网刷新，也不调用模型）：

```powershell
python -B -X utf8 "$HARNESS" probe --caller auto --redact
python -B -X utf8 "$HARNESS" assess --caller auto --redact
```

### 1. 显式指定与动态角色选路

在指令中指定客户端、模型、推理挡位或隔离级别时，调度脚本通过 `--user-prompt` 锁定用户原话，不被默认角色推荐覆盖；未指定时按五类动态角色与隔离兼容性自动分配：

| 指令表述示例 | 调度解析方式 | 脚本保护机制 |
| --- | --- | --- |
| “此步编码使用 Codex 高强度完成”“交由 `<目标模型>` 核对脱敏” | 按最高优先级（P0）锁定客户端或模型 | 自动补齐上下文窗口声明，并执行只读行号内联、快照记录与脱敏；目标不可用或已停用时直接报错，不静默降级 |
| “采用 `high` 挡运行”“以 `--isolation clean_room` 空上下文审阅文档” | 锁定推理挡位或隔离级别 | 自动选路跳过不兼容后端；显式点名不兼容端时明确拒绝，非 `fast` 专业角色降挡仍保留主力模型 |
| “由 Codex 与 DSH 并行交叉审查此模块” | 识别并列语义，不误锁单端 | 保留多路配置中各分支指定的客户端、模型与隔离级别；跨端共享同族模型时在确认卡给出独立性提醒 |
| “推导弯曲网格 GCL 离散判据”“审查 `src/flux/` 边界相容性” | 按 `role:math`、`role:code`、`role:review` 或 `<client>:@<role>` 选路 | 跳过自动派生多层子代理的 `ultra`；审查命中守恒律、离散算子或权限越界关键词时自动升至 `max` 挡 |
| “提取三篇文献的控制方程与对应源码行号” | 调用三端同端 `readonly-reader`、`readonly-collaborator` 或 `readonly-auditor` | 禁止修改文件与运行测试，多路只读直接放行，不替代跨客户端独立审查 |

### 2. 四级正交隔离（`--isolation`）

外部无头命令均支持独立的 `--isolation` 参数，与后端、模型及读写模式正交解耦（`--clean-room` 为 `--isolation clean_room` 的兼容别名，统一支持于 `task`、`audit`、`batch`、`plan` 与 `read-plan`）：

| 隔离级别 | 保留与剥离范围 | 支持后端与适用场景 |
| --- | --- | --- |
| `full` | 保留全局规则、安全钩子（DSH 当前为 `no_lifecycle_hooks` 与原生文件沙箱）与技能 | `codex`、`claude`、`dsh` 默认值；常规推导、编码验证与遵循全局规范的审查 |
| `no_skills` | Codex 与 DSH 剥离临时目录技能包，AGY 与 Claude 附加 `--disable-slash-commands`；保留规则与钩子或沙箱 | 四端通用（`agy` 默认值）；减少技能文档与斜杠命令对上下文的占用 |
| `hooks_only` | 仅保留底层凭据与安全钩子，剥离全局规则与技能 | 仅 `codex`、`claude`；`agy` 与当前 `dsh` 显式拒绝 |
| `clean_room` | 仅保留凭据，剥离规则、钩子、技能、项目说明与斜杠命令 | 仅 `codex`、`claude`、`dsh`（且限只读）；单装 `agy` 不支持此级别 |

### 3. 六类常见协作模式

具体模型映射与阈值集中维护于 [fleet_profile.json](../template/user-guard/skills/cae-harness/fleet_profile.json)（可由同级 `fleet_profile.local.json` 做本机覆盖）。针对以下六类协作场景，可在指令中直接声明需求以启用对应编排：

| 协作目标 | 指令表述示例 | 实际编排方式 |
| --- | --- | --- |
| **重大架构独立双方案** | “请两家客户端各自独立产出方案，不提供主会话草稿” | 通过 `batch` 或 `clean_room` 仅传入用户需求与背景，独立生成两版方案后逐条对比合并，避免锚定偏见 |
| **方向争议两步净室盲审** | “先盲推最小方案与反例，再对照现役契约与调用方核查” | 仅在路线存在实质分歧时按需启动，不作常驻流程：首步经 `clean_room` 仅传用户原话、原始问题与外生约束盲推原语与反例，次步再回仓库核验契约与调用方，转述保留审查但书 |
| **早期方案论证与风险排查** | “并行比较几种离散与存储方案，核算主要限制条件” | 并行评估候选方案的显存与计算复杂度边界，定稿前由主会话对比汇总并归档结论 |
| **关键命题正反双路推导** | “对此命题开展正向推导并由另一路寻找反例与奇点边界” | 分两路执行：一路由审慎模型完成正向推导，另一路按高推理挡位对照初稿排查反例与退化边界 |
| **限定或排除特定客户端** | “排除 Codex，使用其余可用端并行审查”或“仅在单端双路审查” | 跳过被排除的客户端；仅在 `agy` 单端受限时 `audit` 自动配对同端双系列，其余单端双审需显式指定双模型 |
| **低成本表面格式初筛** | “以低开销快速检查拼写与排版格式” | 切换轻量 `role:fast` 槽位与低消耗挡位，不替代核心代码审查 |

---

## 四、大型仓库分片阅读、审批执行与机械对账

面对大型求解器仓库或超长技术文档，直接全量读入易触发频繁压缩或跳行漏读。建议按 **读前评估分片 → 票据生成与审批执行 → 跨端核对与机械对账** 三个阶段推进：

```powershell
# 1. 纯离线读前评估与分片（保存阅读计划 JSON 并导出审批工作流）
python -B -X utf8 "$HARNESS" read-plan `
  --target "<项目根目录>" --shared-files "AGENTS.md" --cross-client-mode risk-tiered `
  --output "<阅读计划JSON>" --emit-spec "<分片工作流.json>"

# 2. 纯离线生成确认单与待批票据（本地交互省略 --redact 以保留可点击链接）
python -B -X utf8 "$HARNESS" plan `
  --spec-file "<分片工作流.json>" --session-id "<当前会话标识>" --plan-dir "<授权票据目录>" `
  --user-prompt "<用户点名原话>" --output "<计划回执路径>" `
  --workflow-bg "通量与边界模块已修改" `
  --workflow-goal "按保守波次跨端只读核查源码与配套文档" `
  --workflow-impact "纯只读核查并保存回执，零源码改动"

# 3. 用户批准后登记票据并执行外部无头批次
python -B -X utf8 "$HARNESS" plan `
  --approve-ticket "<票据标识>" --session-id "<当前会话标识>" --plan-dir "<授权票据目录>" --user-prompt "<用户点名原话>"
python -B -X utf8 "$HARNESS" batch `
  --ticket "<票据标识>" --session-id "<当前会话标识>" --plan-dir "<授权票据目录>" `
  --user-prompt "<用户点名原话>" --output "<批次回执路径>" --redact

# 4. 纯离线跨端覆盖核对（保存跨端核对 JSON）并并轨至总机械对账表
python -B -X utf8 "$HARNESS" cross-check `
  --target "<项目根目录>" --receipt "<批次回执路径>" --read-plan "<阅读计划JSON>" --output "<跨端核对JSON>"
python -B -X utf8 "$HARNESS" reconcile `
  --target "<项目根目录>" --base-ref HEAD --cross-check "<跨端核对JSON>"
```

手动编写多波次 `--spec-file` 的配置示例：

```json
[
  {"stream_id":"S1","wave":1,"channel":"cae_harness_headless","kind":"review","engine":"codex:@review","target":"<项目根目录>","files":["src/flux/hllc.py","docs/spec.md"],"negative_scope_files":["docs/cancelled.md"],"subtask":"核对离散通量接口与守恒性实现"},
  {"stream_id":"S2","wave":2,"channel":"cae_harness_headless","kind":"review","engine":"dsh:@review","isolation":"clean_room","target":"<第二份文件路径>","subtask":"空上下文核对边界条件与配置参数"}
]
```

四项操作要点：

- **简洁确认单与失效清理**：小范围单路只读在 `dispatch_confirmation` 轻任务阈值内静默执行；外部无头重负载先经 `plan` 将 4 列总览与 14 项明细写入 `<ticket_id>_card.md`，对话界面仅显示三句话确认摘要与文件链接，登记 `plan --approve-ticket` 后放行执行。方向变更导致未决票据确已作废时，经用户授权并核实票据号与当前状态后，可用 `plan --cancel-ticket` 取消（已批准票据须附加 `--force`）。
- **跨端双审显式指定两端**：两个 `role:review` 不保证自动落到不同客户端，双源交叉审阅应显式指定不同厂商两端（如 `codex:@review` 与 `dsh:@review`）或直接调用 `audit --left ... --right ...`；跨端共享同族模型时 `plan` 会给出独立性提醒。
- **波次联动与门禁返修**：多波次 `batch` 中，前序波次同目录可写流失败时，后续波次默认中止（仅显式声明 `"run_on_upstream_failure": true` 的只读流继续执行）；`kind=gate` 流可显式声明 `max_rounds`（或命令行 `--max-rounds`）启用多轮返修循环。
- **完工自动生成对账表**：外部重负载完成后自动写入确定性机械对账表 `<run_id>_reconcile.md`（不向目标业务仓库写入文件），记录实际修改与未同步更新的文件及静态依赖，并由三端回合结束钩子硬核验回执与对账表链接。

---

## 五、求解器编码验收闭环（二维 Euler HLLC 示例）

### 1. 无头任务单五要素

外部无头子进程无法访问主会话历史。在 `--task-file` 中写明以下五项，可显著降低返工概率：

1. **物理方程与符号约定**：守恒变量顺序、无量纲参考量（如 $L_{\text{ref}}, U_{\text{ref}}, \rho_{\text{ref}}$ ）、界面单位外法向 $\mathbf{n}$ 指向、状态方程与边界相容条件；
2. **目标工作区路径**：对应 `--target` 根目录；
3. **必读源码与精确行号**：标明参考实现与测试夹具的起止行号，避免无范围扫描大目录导致超时；
4. **写范围白名单与禁止项**：可写任务配合 `--write-scope` 限定路径，只读任务声明零修改，明文禁止放宽容差或删改断言；
5. **可执行验收命令**：配合 `--verify-cmd` 执行守恒残差、数值导数比对或收敛阶单测。

### 2. 任务单模板与 `gate` 闭环

````markdown
# 任务：实现二维可压缩 Euler 方程 HLLC 界面通量并通过离散守恒测试

## 1. 物理与符号约定
- 控制方程：二维守恒型可压缩 Euler 方程，守恒变量顺序 `U = [rho, rho*u, rho*v, E]^T`（`E` 为单位体积总能），理想气体状态方程 `p = (gamma - 1) * (E - 0.5 * rho * (u^2 + v^2))`，`gamma = 1.4`。
- 法向与通量方向：单元界面单位外法向 `n = (nx, ny)` 由左单元 `L` 指向右单元 `R`；返回值 `F_hat` 为沿 `n` 流出左单元 `L` 的数值通量（右单元对应界面累加 `-F_hat`）。

## 2. 必读源码与参考接口
- `src/flux/rusanov.py` 第 1–68 行：对齐 `compute_flux(u_left, u_right, normal, gamma)` 签名与负密度、负压强保护逻辑。
- `tests/test_flux_conservation.py` 第 1–95 行：复用自由流保持与周期网格离散守恒测试夹具。

## 3. 允许修改范围与禁止事项
- 仅允许新建或修改 `src/flux/hllc.py`、`src/flux/__init__.py` 与 `tests/test_flux_conservation.py`。
- 严禁放宽双精度容差（`rtol=1e-13, atol=1e-14`）或删改已有断言。

## 4. 定量验收判据
- 静止接触间断算例（左右法向速度 `un = 0`、压强相等 `pL = pR = p`、密度存在阶跃）界面数值通量在双精度容差内等于 `[0, p*nx, p*ny, 0]^T`，跨间断零数值耗散抹平；
- 周期网格 `O(1)` 无量纲随机扰动初值单步推进后，全局质量、动量、总能离散守恒残差均小于 `1e-14`。
````

先经 `plan` 登记写入范围与验收命令并取得批准，再持 `--ticket` 启动 `gate` 验收闭环。若验收未通过，脚本在配置项 `default_gate_max_rounds` 限定的轮次上限内回传原始报错信息供子进程修正；超出上限仍未通过时立即中止，交由人工裁定：

```powershell
python -B -X utf8 "$HARNESS" gate `
  --caller auto --worker role:code --target "<项目根目录>" --task-file "task_hllc.md" `
  --write-scope "src/flux/hllc.py,src/flux/__init__.py,tests/test_flux_conservation.py" `
  --verify-cmd "pytest -q tests/test_flux_conservation.py" `
  --ticket "<票据标识>" --session-id "<当前会话标识>" --plan-dir "<授权票据目录>" `
  --output "<验收回执路径>" --redact
```

### 3. 核心模块四步协同流程

对于高阶通量分裂、弯曲网格几何守恒律（GCL）或隐式解析雅可比等高风险模块，建议按以下四步推进：

```mermaid
flowchart TD
    S1["1. 同端只读梳理<br/>三端原生 readonly-* 子代理<br/>摘录文献公式与源码行号"] --> S2["2. 独立数理推导<br/>cae-harness task --kind math<br/>role:math + 只读快照"]
    S2 --> S3["3. 白名单编码与定量门禁<br/>cae-harness gate --worker role:code<br/>--write-scope + --verify-cmd"]
    S3 -->|verify_exit_code != 0 且未达上限<br/>回传真实报错修正| S3
    S3 -->|达上限仍未通过| F["终止并如实汇报失败现场"]
    S3 -->|gate_passed == true| S4["4. 跨端分级审查与终审<br/>audit + check-grounding --strict<br/>主会话亲自核对原文件行号"]
```

审查阶段包含两项质量约束：

- **严重度分级**：仅将具备明确触发条件或复现链路的实质缺陷标为阻断级（`critical` 或 `high`，如破坏守恒律、边界条件失配或越界写入）；代码风格与局部细节建议记为参考级（`medium` 或 `low`），避免基于缺乏复现条件的极端假设反复退回修改。
- **文档可读性与事实双检**：重要论文、报告或规格文档（`.tex`、`.md`、`.rst`）可先经兼容后端运行 `task --kind review --isolation clean_room` 以新读者视角检查表达断层，整篇重写后全仓运行 `check-grounding --target "<项目根目录>" --strict --doc-hygiene` 同步核验事实依据、本地图件引用、定理证明完整度与文档分层卫生。

---

## 六、超时续接、压缩恢复与证据分级（`R3.6`）

1. **持久化续接与超时抢救**：外部无头会话默认持久化保存（传入 `--ephemeral` 可关闭）。任务临近超时时先降低推理挡位并整理阶段结果，达到硬超时后将可见助手回复与脱敏内部推理摘录分栏保留（绝不将推理草稿冒充正式交付）；后续可通过 `followup` 继承原会话上下文、隔离级别与权限边界增量追问：
   ```powershell
   python -B -X utf8 "$HARNESS" followup --receipt "<回执路径>" --stream S1 --task "补充核对第 42 行边界条件符号" --output "<追问回执>" --redact
   ```
2. **压缩恢复与跨会话接力**：Antigravity、Codex、Claude Code 三端有钩子端的交接门禁默认采用温和提醒（DSH 无生命周期钩子，长会话需人工适时收口）。自动压缩或手动 `/compact` 后，钩子在保底已有已核实原话的前提下增量补录新轮次并标注缺口，超预算时优先保留最新用户指令与关键裁定，同时压缩历史开篇背景并标明后续已核实裁定优先。系统仅对明确回指提案的简短肯定提示查阅助手回复归档，短句纠正或撤回不会误判为同意。发生路线变更时，交接提示词按需补录已否决与替代路线，将被推翻旧总纲标为历史版本，未完成取消的票据继续按真实状态交接；切换至新会话后，先离线复核旧票据，再在当前会话中重建确认单或按授权取消作废票据：
   ```powershell
   python -B -X utf8 "$HARNESS" plan --resume-ticket "<票据标识>" --plan-dir "<授权票据目录>" --user-prompt "<用户点名原话>"
   ```
3. **确定性核验与主会话终审**：三端回合结束钩子对纯思考零正文停机、空输出拒收后的元确认误报、外部重负载回执、机械对账链接、局部补测冒充全过与重复空等执行硬拦截，并在调用前自动提醒因并发插话导致的跨轮空白交付（DSH 依托裁剪规则自检与无头引擎校验兜底）。启发式实证默认仅记提醒，且局部探测全称定论检查仅针对数据、算例与实验存量盘点，不阻拦架构重构讨论；经用户确认前提变更时，可显式归档旧基线并为新契约建立带失败判据的新测试。所有后台回执与引用行号仍须由主会话按 `R6` 亲自打开原文件逐行复核，转述外部审查意见须完整保留限定条件与免责但书。

阶段汇报与合入审查须如实标注当前所处的四级定量证据，未执行环节直接标明“未验证”：

| 证据等级 | 判定标准与回执特征 | 典型科学计算与工程判据 |
| --- | --- | --- |
| **`L1` 源码或配置落盘** | 源码、接口或配置已写入磁盘，尚未编译或未运行验收命令（`verification_executed: false`） | 静态结构与语法完整，待目标环境编译与单测 |
| **`L2` 编译或离线单测** | 代码经目标编译器编译无错误，单模块输出与解析公式及离线接口契约一致（`gate_passed: true`） | 解析雅可比与有限差分或复步导数相对误差达标；退化边界条件与离线单元测试全部通过 |
| **`L3` 守恒与不变量实测** | 算子在封闭、周期域或弯曲网格下保持物理守恒律与状态不变量（`gate_passed: true`） | 均匀自由流保持（GCL），全局质量、动量、总能离散守恒残差达双精度机器零量级（ $10^{-14} \sim 10^{-12}$ ）；多进程锁与快照零越界 |
| **`L4` 收敛阶与基准达标** | 在光滑解或制造解（MMS）加密序列（ $h, h/2, h/4, \dots$ ）上达到理论阶数 $p$ ，或吻合标准算例 | 经验收敛阶 $\text{EOC} = \frac{\log(E_1 / E_2)}{\log(h_1 / h_2)}$ 稳定逼近设计阶数 $p$ ；Sod 与 Lax 激波管、顶盖驱动方腔等吻合文献基准 |

高内存三维网格生成、大型 C++ 或 Fortran 并行编译以及长时数值模拟，应按 `R10` 置于 WSL2 等隔离环境运行，避免耗尽宿主机内存。

---

## 七、按需专项技能配合（`cae-axioms` 公理审查与 `cae-writing` 学术写作）

两项专项技能均**零常驻钩子**，日常编码与小步修改不会触发，仅在用户明确点名时按需加载。

### 1. 按需公理审查与净室 `packet_replay`（`cae-axioms`）

当课题涉及复杂前提冲突拆解、多模块架构边界对账、数值格式约束定位，或连续介质守恒与热力学相容性审查时，可点名启用 [cae-axioms](../template/user-guard/skills/cae-axioms/SKILL.md)。各层公开经典文献溯源与外部仓库边界见 [分层文献与归属声明](../template/user-guard/skills/cae-axioms/references/layer-citations.md)。

![按需公理审查与硬状态机架构](assets/axiom-machine-architecture.svg)

实际使用按三步推进：

1. **按任务性质选择档位（`--profile`）**：通用软件架构、配置策略与跨模块边界审查选用 `--profile core`（四关链 `L0`–`L3`，零物理与 CAE 字段）；偏微分方程离散、理性力学与工程仿真建模选用 `--profile cae`（五关链 `S0`–`S4`，叠加层 1.5、层 2M 与第二层 `2A`）。
2. **离线推进结构审查，根冲突即刻截断**：将 `AXIOM_GATE` 指向本机已安装的 `skills/cae-axioms/scripts/axiom_gate.py`，依次执行 `init` 与 `advance`。任一根层关口确立不可满足冲突时锁入 `HALT_ROOT_CONFLICT`，仅允许经 `resolve` 派生新子单；离线走完到达 `STRUCTURE_PASSED` 不等于独立核验通过，严禁脱离 `verify-replay` 整单升格回执在纯文本报告中口头颁发 `VERIFIED_*` 标签。
3. **需要独立终审封板时执行净室复演与可选 Lean 4 校验**：运行 `export-packet` 导出剥离主会话自评的盲包，经 `cae_harness.py plan --save-ticket` 登记绑定当前 `packet_sha256` 的 `clean_room` 票据并获批。再经兼容后端（`codex`、`claude` 或 `dsh`；单装 Antigravity 无法执行 `clean_room`，最高止步 `STRUCTURE_PASSED`）持票对包目录运行 `cae_harness.py task --clean-room --target "<复演包目录>" --kind review --ticket "<票据标识>"`。随后运行 `verify-replay` 交叉验签票据、对账 `run_id` 与实跑探针（`--allow-probe-exec`）或真内核编译 Lean 见证，方可升格 `VERIFIED_NO_T` 或 `VERIFIED_T_ASSERTED`。本机或 WSL2 安装 Lean `4.36.x` 时（默认内置目录版本失配会硬报错），可运行 `check-lean --profile core --run-lean` 或 `--profile cae --run-lean`（Windows 调 WSL2 加 `--wsl-lean`）执行零 Mathlib 真内核重放核验。

### 2. 按需学术写作与改稿（`cae-writing`）

撰写或大幅改写中文期刊论文、英文期刊论文、学术专著、科研报告及审稿回复时，可点名启用 [cae-writing](../template/user-guard/skills/cae-writing/SKILL.md)。协作上坚持项目自有术语与格式优先、由单一主执笔保持全篇叙事连贯；长篇稿件（超 20 KB）先在会话临时笔记区（如 Antigravity 会话 `scratch/` 或项目外草稿目录）提炼已核实的公式与数值锚点表，再按逻辑章节有界分块落盘并将定稿、双语镜像与净室盲读拆分为独立零压缩会话。终稿经兼容后端运行 `cae_harness.py task --isolation clean_room --kind review` 盲读查断层，并以 `check-grounding --target "<项目根目录>" --strict --doc-hygiene` 统一核验；处于同行评议保密期的他人未发表稿件严禁输入在线模型。
