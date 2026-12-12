# 架构设计、生命周期钩子与运维参考

本仓库为 Antigravity、Codex、Claude Code 和 DeepSeek Harness（DSH）维护共用的工程规则与科研核验工具。各客户端仍由自身的运行环境管理账号、工具权限和会话。维护者需要分别核对模板内容、安装副本和客户端实际行为。例如，钩子脚本与源码一致，只能说明文件已正确分发。还要检查客户端是否注册、信任并触发了相应事件。

本文说明模块间的依赖、配置分发、运行约束和验收依据。首次安装见[仓库首页](../README.md)，日常研发与算例核验见[使用指南](workflow-guide.md)。

## 一、模块边界

### 上游仓库与课题环境

上游仓库维护[配置模板](../template/user-guard/README.md)、适配脚本和回归测试。工具在当前目录或其祖先目录同时找到 `install.py` 和 `template/user-guard/plugin.json` 时，可识别上游工作区 `upstream_config_repo`。通用课题工作区标记为 `general_project`，保存推导、源代码、输入数据、算例结果和课题基准声明。

[安装器](../install.py)从同一份模板生成各端所需的规则和配置，将 `cae-harness`、`cae-writing` 和 `cae-axioms` 分发到相应的用户目录。课题直接使用本端已安装的工具。维护技能 `fleet-evolve` 留在上游仓库，只有维护者手动发起巡检时，才需要检查各端的发行渠道和适配情况。

Windows 与 WSL 分别使用各自的用户目录、解释器、模型缓存与信任记录。即使两侧都能访问同一份源码，也须分别确认安装位置和运行结果。通过 WSL 启动的 Windows 编辑器及其 Linux 远程服务包也应分开核对。

### 五层软件依赖

![配置分发、校验器与生命周期钩子的协作关系](assets/architecture-overview.svg)

软件层级规定模块的导入方向。每次会话事件只加载所需的处理程序，科研校验器可在终端和持续集成（CI）环境中独立运行。二者共用文件与进程保护机制。

| 层级 | 模块与职责 | 依赖范围 |
| --- | --- | --- |
| L4 配置分发与巡检 | `install.py` 生成安装计划，`cae_harness.py` 提供课题命令，`fleet_scan.py` 汇总巡检结果，`fleet_state.py` 记录审批与重启状态 | 可直接调用 L0 至 L3 |
| L3 客户端适配 | `peer_agent.py` 调用另一客户端，`packet_review.py` 采集独立复演证据，`ccswitch_admin.py` 管理供应商卡片 | 可调用 L0 至 L2 |
| L2 生命周期钩子 | [统一入口](../template/user-guard/hooks/uguard_hook.py)分派事件，处理目录访问、会话恢复、答复检查与按需导出 | 仅依赖同层和 L0 |
| L1 科研与发布校验 | 算例覆盖、文稿一致性、公理核验及发布条件检查各有独立入口 | 仅依赖同层和 L0 |
| L0 基础操作 | 路径检查、原子写入、进程保护、授权记录及 Git 对象绑定 | 仅依赖同层与 Python 标准库 |

L1 与 L2 互不导入。例如，发布校验器可在线查询远端 CI，再通过 L0 写入限时预检记录。工具执行前，L2 钩子通过 L0 核对这份记录及当前 Git 对象，无须在工具调用期间重新运行整套发布检查。[分层测试](../tests/test_v60_ast_layering_offline.py)解析 Python 抽象语法树（AST），检查导入方向和循环依赖。数学分册另行规定推导所需的前提，见[科研证据与发布](#五科研证据与发布)。

### 客户端与代理适配

主会话默认使用本端的规划、子代理和审查功能。Antigravity、Codex 和 Claude Code 的代理定义依据[共享规格](../template/_shared/agents_spec.json)维护。每端提供只读代理及指向其他端的协作卡片。DSH 使用原生子代理和文件沙箱，不分发上述卡片。

用户点名调用其他端时，[跨端驱动](../template/user-guard/skills/cae-harness/scripts/peer_agent.py)查找当前操作系统中的目标程序，复用该端的登录状态。受调进程中的 `UGUARD_PEER_DEPTH=1` 阻止再次转调。主会话要把预设请求、实际提交的参数和客户端确认结果分开核对。普通任务回执位于课题的 `.agents/subagent_receipts/`，完整参数、失败处理和回执备用路径见[跨端调用参考](../template/user-guard/skills/cae-harness/SKILL.md#跨端协作参数与调用接口)。

## 二、安装与升级

<a id="先核实当前状态"></a>

### 安装前检查

以下命令从上游仓库根目录运行。Windows 示例使用 PowerShell，WSL 与 Linux 使用 `python3 -B -X utf8`。`-h` 或 `--help` 列出当前安装器接受的选项，参数名须写全。维护者按检查目的选择命令。全面更新从 `--full-scan` 开始。

```powershell
python -B -X utf8 install.py --help
python -B -X utf8 install.py --probe-apps
python -B -X utf8 install.py --audit-upgrade
python -B -X utf8 install.py --full-scan
```

| 入口 | 适用情形 | 使用限制 |
| --- | --- | --- |
| `--probe-apps` | 查找本机客户端、可由另一操作系统提供的程序、CC Switch 和 Zotero MCP | 输出含本机路径，分享前脱敏 |
| `--audit-upgrade` | 比较安装副本与模板，核对模型目录、钩子和供应商设置 | 可用 `--app` 和完整目标目录限定范围。须检查读取错误和跳过项 |
| `--full-scan` | 从上游仓库检查当前系统与可访问的运行中环境，按产品及渠道查询公开发行信息 | 只能附加 `--offline` 或 `--local-only`，二者可并用。不能与安装、卸载、预演或其他巡检参数混用 |

`--offline` 跳过公开发行源查询。`--local-only` 只查当前环境。清单不完整时，扫描器返回 `2`。即使返回 `0`，仍可能存在待更新或无法自动核实的项目。详细判据见[全量巡检规程](../template/user-guard/skills/fleet-evolve/SKILL.md#二每次手动全量扫描)。以上入口均不会自动升级客户端程序。

<a id="选择安装目标"></a>

### 安装目标与目录

`--app` 默认为 `auto`。未指定目录时，安装器按当前环境中检测到的客户端选择目标。显式指定目录后，按相应的目标处理。维护单端时宜直接指定其名称。

| `--app` 取值 | 默认目标及目录参数 | 分发范围 |
| --- | --- | --- |
| `antigravity` | `~/.gemini/config/plugins/user-guard`，用 `--target-dir` 指定插件目录 | 插件、规则、代理、技能和钩子。保留原有 `GEMINI.md` |
| `codex` | `CODEX_HOME` 或 `~/.codex`，用 `--codex-home` 指定完整主目录 | `AGENTS.md`、`config.toml`、代理、技能和钩子 |
| `claude` | `CLAUDE_CONFIG_DIR` 或 `~/.claude`，用 `--claude-home` 指定 | `CLAUDE.md`、`settings.json`、代理、技能、钩子及卡片管理脚本 |
| `dsh` | `DSH_HOME` 或 `~/.dsh`，用 `--dsh-home` 指定 | `AGENTS.md` 和技能。保留凭据和个人配置补丁 |
| `both` | Antigravity 与 Codex | 自定义安装时须同时指定两端目录 |
| `all` | Antigravity、Codex 和 Claude Code，按条件加入 DSH | 默认在检测到 DSH 程序或其主目录时加入该端。自定义安装须提供前三端目录，另给 `--dsh-home` 才加入 DSH |

`--codex-skills-dir` 仅指定技能根目录，可在组合安装时替代 Codex 主目录参数。此时不安装 Codex 全局规则、代理和钩子。它不能与 `--codex-home`、`--no-codex-skill` 或 `--audit-upgrade` 合用。核对独立技能目录的差异时，用相同目标参数预演。单端安装不得同时指定其他客户端的目标目录。

### 预演、授权与写入

安装器先检查源目录和目标路径，在内存中生成各端的规则、配置及文件变更计划。预演和正式同步使用相同的计划生成逻辑。以下命令预演 Codex 配置分发，并保留模型、沙箱和 Zotero 设置。

```powershell
$Options = @('--app', 'codex', '--no-model-config', '--no-sandbox-config', '--no-zotero')
python -B -X utf8 install.py @Options --dry-run
```

确认预演退出码为零后，核对目标目录、脚本变更和拟清理的文件。写入全局目录须获明确授权。正式执行时沿用已核对的参数，去掉 `--dry-run`。若期间更换了目录、解释器或配置，应先重新预演。

`-y` 与 `--yes` 用于自动确认安装器的交互选择，不能代替用户授权。正式安装后默认执行离线回归。重复同步已独立验收的内容时，可用 `--skip-test` 跳过该步骤。预演和卸载都不运行安装后回归。

| 调整对象 | 参数 | 效果 |
| --- | --- | --- |
| Codex | `--no-codex-rules`、`--no-codex-agents`、`--no-codex-skill`、`--no-codex-hooks` | 分别跳过规则、代理、技能和钩子 |
| Claude Code | `--no-claude-rules`、`--no-claude-agents`、`--no-claude-skill`、`--no-claude-hooks` | 分项跳过。跳过钩子也不分发卡片管理脚本，模型设置需单独控制 |
| DSH | `--no-dsh-rules`、`--no-dsh-skill` | 分别跳过规则和技能 |
| 默认模型 | `--no-model-config` 或 `--sync-model-defaults` | 前者跳过模型配置，后者请求覆盖已有默认值。两者互斥，均不指定时主要补齐缺项 |
| Codex 沙箱 | `--no-sandbox-config` | 跳过工作区权限设置，其他工程设置仍可补齐 |
| Zotero MCP | `--no-zotero`、`--zotero-cmd` | 前者跳过，后者指定已安装的服务程序。自定义安装目录时仅在显式提供命令后配置。Antigravity 要求目标以 `plugins/user-guard` 结尾 |

各客户端读取默认模型的方式不同。覆盖已有偏好前先征得用户同意。

- **Antigravity** 仅在默认插件位置处理模型设置。预演可读取缓存，正式安装还可能刷新模型目录。
- **Codex** 依据当前环境的 `models_cache.json` 选择可见模型和普通推理挡位，按目录声明补充上下文窗口。缓存缺失或未确认目标型号时，须核对提示、退出码和实际配置。
- **Claude Code** 默认补齐 `effortLevel`。显式同步还会移除锁定挡位的 `CLAUDE_CODE_EFFORT_LEVEL`，不会自动切换供应商。
- **DSH** 的技能分发独立于登录与模型补丁。

Codex 已有 `default_permissions` 时沿用该权限体系。否则，未指定沙箱模式或原值为 `danger-full-access` 时，安装器会采用 `workspace-write`。安装器按缺项补充 `approval_policy` 为 `on-request`，并为可写工作区补充网络访问设置。跳过沙箱配置时仍需复查推理摘要、记忆和桌面导入选项。

### 安装副本中的许可与归属声明

安装器从配置仓库根目录读取 `LICENSE` 与 `NOTICE`，将两份文件原样放入 Antigravity 插件根目录和每项实际安装的课题技能根目录。四端完整安装时，每端均有三项课题技能，连同插件根目录共十三处。各副本独立保存，巡检时可与原文逐一比对。

安装前缺少任一原文时，先检查源码包是否完整。目标中有未经接管的同名文件时，内容相同也保留原有归属。文件内容冲突或上次分发后被修改时，先核对来源和差异，安装器不会用仓库文本覆盖用户修改。卸载只移除可确认由安装器分发且内容未变的副本。

只同步规则、代理或钩子时，安装器不为此在客户端主目录另外放置许可文件。单独打包这些组件时，请从相应版本的配置仓库取出许可和适用的归属声明，核对运行所需的配套文件，并排除用户设置、缓存和会话。分发要求见[许可与使用者成果](../LEGAL.md#二许可范围使用者成果与后续改进)。

### 资产归属、卸载与恢复

安装器按文件用途判断归属。Codex、Claude Code 和 DSH 的规则文件通过受管围栏合并，个人说明保留在围栏外。Antigravity 插件与独立安装的技能分别使用 `.user-guard-owned.json` 记录上次分发文件的相对路径和内容摘要。不要把个人脚本存放在受管脚本的同名路径下。

| 情形 | 安装器行为与维护要求 |
| --- | --- |
| 首次安装 | 插件和独立技能宜使用空目录。安装器拒绝接管归属不明的非空目录。目标不得和源码树或其他客户端目录相互包含 |
| 旧版迁移 | 按原入口和声明识别旧版。没有可靠归属依据时先核实原件，不手工补造清单 |
| 版本升级 | 覆盖已修改的受管镜像文件或无法核实的旧版文件前，先保存原件至 `.user-guard-backup`。同名未受管文件可能阻止更新。清理退役文件前，须确认内容仍与上次分发一致 |
| 变更中断 | 单个文件采用原子替换，跨文件和跨客户端的变更可能只完成一部分。停止并发写入后，比较当前文件、备份及新预演结果，再按目标目录重试 |

个人覆盖文件 `fleet_profile.local.json`、备份和运行日志不随公共模板分发。更新前另存配置与数据库备份，保留原有权限。Codex 和 Claude Code 同步钩子时先更新脚本和共享库，再写入事件注册及策略，最后清理可确定已退役且不再引用的脚本。

卸载用 `--uninstall`。先运行 `python -B -X utf8 install.py --app codex --uninstall --dry-run`，确认范围后才可去掉预演参数。未指定目录的 `auto` 卸载会检查各端默认位置，即使相应的客户端程序已卸载。仅需卸载某一端时，务必显式指定该端。

卸载时，安装器预检所选目标后移除受管规则、注册项和可确认归属的文件，保留个人覆盖、用户新增文件和已修改的镜像文件。模型、沙箱、Zotero 及卡片设置未必恢复到安装前的值。需要回退时按备份逐项恢复，再次核对本端巡检结果。

## 三、生命周期与授权

![生命周期事件、恢复与交付核验](assets/lifecycle-and-verification.svg)

### 事件注册

Antigravity 从插件根目录的 `hooks.json` 加载事件。Codex 使用用户配置目录的 `hooks.json`，Claude Code 使用 `settings.json` 中的 `hooks`。三个客户端的受管事件都由 `uguard_hook.py` 分派。安装器按路径和命令识别本仓管理的处理程序，保留第三方处理程序。DSH 未注册这些钩子，需通过原生沙箱控制文件访问，并显式调用课题核验工具。

| 事件 | 注册端与条件 | 处理内容 |
| --- | --- | --- |
| `SessionStart` | Antigravity、Codex、Claude Code。后两端的模板匹配 `compact` 和 `resume` | 核实会话来源，按条件读取课题基准或恢复压缩前的资料 |
| `PreInvocation` | Antigravity | 根据会话检查点判断是否注入基准或压缩摘要 |
| `PostCompact` | Codex、Claude Code | 更新交接状态，正常完成时返回空对象。Codex 找不到可恢复的原话时给出短提示 |
| `UserPromptSubmit` | Codex、Claude Code | 首轮加载课题基准，增量记录用户指令，检查未完成的答复。Codex 还处理操作授权 |
| `PreToolUse` | 三个注册钩子的客户端 | 对匹配工具的参数核查路径、命令与授权。宿主沙箱和工具接口决定实际可执行范围 |
| `Stop` | 三个注册钩子的客户端 | 检查空正文、未解决的失败项与交互提示，按配置导出当前会话和课题基准。Codex 主会话还可登记发布提案 |

注册事件时应同时核对事件名、匹配条件、解释器和脚本路径。`PreToolUse` 对输入载荷设有大小上限。若无法完成必要的工具检查，处理程序要求停止本次调用。钩子自身的运行时限与内存保护由 [process_guard.py](../template/user-guard/hooks/_lib/process_guard.py) 管理，具体能力取决于操作系统。改变交接策略时通常无需改动入口命令。

### 会话资料的来源与恢复

[会话加载器](../template/user-guard/hooks/session_context_loader.py)分别组织用户原话、课题基准与主会话进展、子代理执行摘要。读取会话转录时，若记录声明了会话标识，加载器按当前标识筛选这三类资料。会话头与当前标识冲突时，舍弃该份转录。课题基准取自当前项目，跨端回执取自课题回执目录，采用前还须核实对应任务和批次。

- **用户原话**。按消息来源提取正文，排除工具返回、子代理分支消息、系统元消息和本地命令回显。同一条消息包含不同来源时，只保留可识别的用户文本。Codex 在转录缺失时，可按会话标识查找本端数据库和历史会话文件。仍未取得原话时，再查本端增量记录与存档。
- **主会话进展与代理摘要**。摘要可帮助定位原文和文件。缺少有效退出码的回执按未知状态处理，不能据此认定执行成功。受调的跨端子进程跳过主会话的历史注入。
- **长度限制**。恢复预算取决于本端配置、模型上下文窗口和推理挡位。在可用字符数内优先保留起始约束和最新用户指令，超长正文保留首尾并标记省略处。合并例行提示后的总量不超过配置上限及 8,000 字符。宿主仍可能按自身预算截断内容。约束缺失时应回查原始记录，不能推断用户已经撤销限制。

[Codex](https://learn.chatgpt.com/docs/hooks#sessionstart) 与 [Claude Code](https://code.claude.com/docs/en/hooks#sessionstart) 通过 `SessionStart` 的 `hookSpecificOutput.additionalContext` 传递恢复正文，顶层 `systemMessage` 用于简短告警。正常压缩不再重复显示历史全文。客户端仍可能显示钩子执行状态。Antigravity 使用原生 `injectSteps` 中的嵌套消息。

若界面出现大段恢复提示，先核对正在运行的客户端和安装目录，再用 `--audit-upgrade` 检查钩子文件差异。更新后在新会话中检查压缩、滚动和续接。既有对话中的历史消息不会随脚本更新而改写。交接记录保存失败时，检查本机状态目录权限，并对照用户原话、课题基准和实际工作文件确认当前进展。

### 交接策略

`--codex-handoff-mode` 和 `--claude-handoff-mode` 分别接受 `advisory`、`enforce`、`off`。首次安装按本端策略确定，升级尽量保留已有值。策略文件位于相应客户端主目录的 `hooks/state/handoff/policy.json`。

- `advisory` 在长会话接近交接条件时提醒用户。`enforce` 是兼容取值，现行处理程序同样只提供提醒。
- `off` 在分发时移除受管的 `PostCompact` 和 `UserPromptSubmit`，保留 `SessionStart`、`PreToolUse` 和 `Stop`。此时 Codex 无法经 `UserPromptSubmit` 登记新的操作授权。
- `--codex-handoff-compactions` 和 `--claude-handoff-compactions` 接受非负整数。参数名沿用压缩次数的旧称。当前处理程序按宿主提供的 `turn_count` 或 `turnCount` 判断是否提醒。零值采用内部默认值，提醒次数不能用作实际压缩次数。

### Codex 信任状态

首次注册或受管命令位置变化后，通过 Codex 的 `/hooks` 核对实际命令和来源。巡检按配置文件路径、事件名、处理组和组内位置匹配 `hooks.state` 中的 `trusted_hash` 条目。`hooks_aligned` 记录受管注册布局是否一致。`hooks_trust.status` 用下列值表示信任记录的检查结果。

| 状态 | 判读与处理 |
| --- | --- |
| `not_applicable` | 未识别到受管项或缺少注册文件。若预期启用，检查安装目录与跳过选项 |
| `slots_recorded` | 受管位置均有非空信任记录，注册布局一致。该状态不验证哈希内容 |
| `untrusted_or_partial` | 当前适用信任检查，但记录缺失或布局不一致。先查命令与路径，再由用户通过客户端确认 |
| `unrecorded` | 尚无足够依据判为上一状态。仍应查看客户端的信任设置 |

定位差异时，对照 `managed_count`、`trusted_count`、`missing_entries` 和 `orphan_entries`。孤立条目可能来自旧安装位置或已移除的处理程序。`hash_verified` 为假表示巡检没有独立验证哈希值，不能据此判定哈希不匹配。不要手工填写、复制或批量清空信任值。

### 授权范围

Codex 对可识别的发布操作及目录外文件写入核对会话、授权原文、目标和有效期。发布授权还绑定仓库、远端、提交和引用。每项操作只可使用一次，用户可以撤回。操作对象已变、授权过期或无法核实真人答复时，应停止该操作，重新核实范围。

[发布提案与短答](../template/user-guard/skills/cae-harness/SKILL.md#核验软件发布条件)仅适用于具备必要事件及原生会话记录的 Codex 主会话。`Stop` 登记已展示的完整提案，`UserPromptSubmit` 处理紧邻的明确答复，`PreToolUse` 在执行前复核两轮原文和目标。工具摘要、恢复文本和子代理回执均不能代替用户授权。缺少提案证据时使用完整授权语句。

提案限定的发布权限只适用于所列的 Git 和 GitHub CLI 操作，不延伸到本机安装、目录写入或直接调用外部接口。其他客户端按各自的权限和交互机制执行。上游维护审批记录、具体操作授权和发布条件预检分别核对，不能相互替代。

## 四、巡检与状态记录

### 公共配置与本机覆盖

上游维护者在[公共配置](../template/user-guard/skills/cae-harness/fleet_profile.json)中记录任务分工、已核对的客户端能力及运行参数。安装后，各端从本端技能目录读取公共配置，并按需合并同目录的 `fleet_profile.local.json`。安装器在上游运行时使用上游配置。若上游与本端有不同的私有覆盖，须先核对实际读取的文件，再解释巡检和运行结果的差异。

| 配置分区 | 维护内容 |
| --- | --- |
| `symmetric_master_clients`、`roles` | 记录可主持课题的客户端，以及统筹、数学推导、代码实现、审查和快速处理等任务的候选配置 |
| `native_agent_profiles`、`client_catalog_rules` | 记录各端交互方式、模型别名、系列偏好和自动选择限制 |
| `subscription_matrix` | 声明客户端和候选模型的启用状态、上下文窗口及使用限制。实际权限由账号和供应商决定 |
| `client_capability_baselines`、`capability_ledger` | 区分已测命令、上游版本快照、来源与本机验证范围 |
| `runtime_tunables` | 约束会话恢复、文件访问、运行资源和专项校验 |

本机覆盖用于保留个人设置，不提交到 Git。修改模型推荐、推理强度和运行参数前须获用户批准。隔离测试可用 `CAE_FLEET_PROFILE` 和 `CAE_FLEET_PROFILE_LOCAL` 分别指定公共文件与本机覆盖。两者宜同时指定，以免不同入口对相邻文件采用不同的查找规则。

<a id="运行参数如何生效"></a>

### 运行参数与生效范围

公共运行设置已移除旧分片、自动续租、账单、配额派工和图片归档参数。私有覆盖中残留的旧值不会重新启用退役功能。

| 设置 | 生效位置 | 核验依据 |
| --- | --- | --- |
| `compaction_recovery` | 三个注册钩子的客户端合并通用默认值和各端覆盖值。按最近项、角色与内容筛选代理回执 | `adaptive_meta` 给出当前配置下的预算估计。用长指令、短预算和混合来源转录验证恢复结果。DSH 显示 `native_only` |
| `handoff_thresholds` | Codex 和 Claude Code 首次安装的交接模式及提醒阈值 | 对照策略文件和事件清单 |
| `loop_guards.hook_safety` | 控制受管钩子的运行时限和内存上限。个人覆盖只能收紧限制 | 检查事件超时和进程保护测试 |
| `loop_guards.status_guard` | 分别合并本机和会话指定的读取禁区 `deny_read_paths` 与写入禁区 `deny_write_paths`。读取禁区也禁止修改，写入禁区允许纯读取 | 用隔离目录核对文件工具的显式路径。命令行与进程权限仍需宿主沙箱限制 |
| `headless_dispatch` | 控制文稿依据文件上限、目录排除项、维护状态有效期及 CC Switch 兼容参数 | 核对文稿检查、维护状态和卡片管理结果 |
| `cloud_sync_dir`、`machine_tag` | 指定镜像导出目标和设备标签 | 先用 `sync-mirror --dry-run` 核对导出范围 |

<a id="阅读升级报告"></a>

### 升级报告与模型来源

`--audit-upgrade` 退出成功只表示检查程序已运行。先看 `read_errors`、`summary.evaluated_clients` 和 `summary.skipped_clients`，再核对各端的 `drift_files`。自定义目录中的检查主要用于验证文件分发。还须在实际运行环境确认解释器、客户端程序和权限。

| 报告内容 | 判断依据 |
| --- | --- |
| `summary.all_aligned` | 已评估范围内没有 `recommended_actions`。还须查看 `evolution_signals` 和 `capabilities_unverified` |
| `capability_matrix` | `latest_cli_version` 来自上游版本快照，`tested_cli_version` 对应已测协议基线，`cli_version` 来自本机命令行。桌面程序单列 |
| `summary.client_updates` | 已评估客户端中本机命令行版本低于参考版本的项目。版本未知或候选探测不完整时，空列表不能证明软件均为最新版 |
| `sync_codex_model_defaults`、`sync_claude_model_defaults` | 需要复核模型或推理挡位。若建议 `refresh_codex_model_catalog`，先登录并更新本机目录 |
| `review_codex_hook_trust` | 核对受管命令、信任条目和实际事件触发情况 |
| `summary.cc_switch_legacy_detected` | 历史提示词或技能资料仍存在，核实用途后再决定是否停用或清理 |

安装器、`discover-models` 和跨端驱动使用同一套[命令行程序选择规则](../template/user-guard/skills/cae-harness/scripts/_harness/client_binary.py)。程序按版本数值选择已核实的最新正式版。DSH 还接受发布候选版，显式指定执行文件时单独处理。桌面程序、另一系统中的可执行文件和配置目录都不能证明当前环境的命令行可用。

检查 `cli_candidates` 中各个程序的来源和版本。`partial` 表示部分候选未能核实。模型目录、客户端设置和公共推荐分别提供不同依据。版本与帮助文本只能提示可用接口，实际执行还需核对任务回执中的提交参数、客户端确认型号及退出码。

### 云盘导出与数据隔离

[镜像模块](../template/user-guard/hooks/_lib/sync_mirror.py)将导出的文本按设备、运行环境和课题路径摘要分开存放。未配置目标时跳过导出。配置目标后，`Stop` 按事件提供的转录路径处理当前会话，并按需复制课题基准。跨端子进程跳过该自动导出。日常批量导出以指定课题为范围，重新处理现有记录不会自动扩大范围。

云盘客户端应排除各端私有状态目录、版本库和运行缓存。用户主目录中的历史资料与供应商卡片需分别明确选择。卡片导出限定允许字段，交付前仍要复核文本内容、警告和实际文件。具体操作见[课题交接资料导出](../template/user-guard/skills/cae-harness/SKILL.md#导出课题交接资料)。

<a id="维护-cc-switch"></a>

### CC Switch 供应商卡片

[卡片管理工具](../template/claude/ccswitch_admin.py)随 Claude Code 钩子安装到 `hooks` 子目录。以下示例使用默认主目录。设置了 `CLAUDE_CONFIG_DIR` 时，先将管理脚本路径替换为该目录下的对应文件。WSL 和 Linux 使用 `python3 -B -X utf8` 及正斜杠，两侧均保留双引号内的 `$HOME`。

```powershell
$Admin = "$HOME\.claude\hooks\ccswitch_admin.py"
python -B -X utf8 $Admin status
python -B -X utf8 $Admin verify
$Card = Read-Host '要核对的卡片名'
python -B -X utf8 $Admin switch-card $Card --dry-run
```

数据库默认为 `~/.cc-switch/cc-switch.db`。独立脚本用 `--db` 指定数据库，`--settings` 指定 Claude Code 设置文件。写入前用 `--dry-run` 核对影响范围与备份方案，获批后再执行。涉及本机服务的选项仅用于核对已有服务或配置兼容卡片，安装器不部署旧版路由服务。

| 子命令 | 作用及可选参数 |
| --- | --- |
| `status`、`verify` | 前者查看状态，后者核对数据库、设置文件、唯一激活卡片、提示词和技能开关、挡位锁定及配置一致性。`--check-router-port` 与 `--router-host` 可附加本机服务检查 |
| `prepare-cards` | 按已有供应商资料创建或更新卡片。模型参数为 `--kimi-model`、`--deepseek-model`，窗口参数为 `--max-context`、`--compact-window`。本机服务可指定 `--port`、`--router-host`、`--router-config` |
| `switch-card` | 按卡片名切换并更新 Claude Code 设置。`--require-router-alive` 要求相应本机服务可用 |
| `disable-prompts` | 仅停用已启用的提示词。`--app-type` 可重复，省略时包括全部应用类型 |
| `retire-legacy` | 默认停用旧提示词与技能开关。加 `--purge` 会清空相应表的记录并归档技能目录 |

安装器用 `--ccswitch-db` 指定数据库。`--disable-ccswitch-prompts` 同时处理旧提示词和技能开关。`--purge-ccswitch-legacy` 还会清除相应表的全部记录，包括已停用内容。使用自定义客户端目录时，须同时显式指定数据库才执行这些维护操作。日常同步不应附带清理选项。

切换卡片前，确认目标名称唯一，Claude Code 处于直连模式，CC Switch 没有待完成的切换操作。数据库忙时先关闭可能写入的 CC Switch 窗口。变更后保留数据库备份、设置备份与归档位置，再执行 `verify`。需要恢复时先停止相关写入，核对同批次备份，按原路径和权限恢复数据库、设置与归档技能，随后重新检查。备份可能包含敏感配置，禁止提交或直接分享。

## 五、科研证据与发布

### 计算结果与文稿

[算例校验器](../template/user-guard/skills/cae-harness/scripts/coverage_gate.py)从规格中展开预期的算例、方法与产物组合，按指定批次追溯原始输入和产物摘要。验收时查看预期、已验证、失败和待确认的数量。若检查器无法确定图件内容是否可见，应打开原图复核。文件齐全不能代替守恒残差、误差范数和网格收敛阶的计算。

[文稿检查器](../template/user-guard/skills/cae-harness/scripts/_harness/grounding.py)从源码和配置中提取可供比对的标识符、命令选项和数值依据。比对旧稿与新稿时，还检查可识别的科学数值、符号、单位和定理量词。未识别的单位、自然语言限定条件与物理解释仍需核对原文和原始数据。

### 公理机器与独立复演

![形式化公理核验与状态机](assets/axiom-machine-architecture.svg)

公理机器将推导关系、证明材料和独立审读记录分开核验。数学分册从第 0 层的形式依赖规则进入第 1 层的数学与有限计算条件。理性力学问题按需采用第 2M 层，经验观测和独立确认问题按需采用第 2E 层。具体物理模型、算例和反例归第 3 层课题档案。

| 核验对象 | 输入与可得结论 |
| --- | --- |
| 推导结构 | [相继式核验器](../template/user-guard/skills/cae-axioms/scripts/axiom_kernel.py)从目标步骤反查依赖，核对类型、声明前提和缺失条件。结构通过只适用于已检查的推导图 |
| 有限模型 | 在声明的论域和解释内求值。开放前提不适用、中间步骤失效与目标被反模型证伪分别记录。目标反模型必须在同一赋值下满足声明前提且使目标结论为假 |
| Lean 证明 | 静态检查核对源文件和签名。启用 `--run-lean` 后，由 Lean 真内核编译并审计相应模块。课题对象证明还须绑定具体文件、定理及由目标相继式生成的期望类型 |
| 原文与推导的保真性 | 导出前核对步骤标识、目标和原文来源。导包成功只说明材料已生成。独立审读还须核对有无遗漏条件、放大结论或擅自补入前提 |
| 案卷及复演 | [案卷状态机](../template/user-guard/skills/cae-axioms/scripts/axiom_gate.py)按 `core` 或 `cae` 的适用要求检查各阶段。整单复演另核对审批票据、独立会话、逐关判决、代码与证据摘要 |

相继式的保真包与状态机的复演包用途不同。核验报告应使用独立的输出路径，不能覆盖输入推导图或写入硬链接目标。复演回执分别记录只读请求和原包、隔离副本的前后快照。快照一致只对这些时点和目录成立，未监测的中间写入及范围外读取仍为未知。具体判据见[公理核验规范](../template/user-guard/skills/cae-axioms/SKILL.md)和[独立复演流程](../template/user-guard/skills/cae-harness/SKILL.md#对已完成的案卷作独立复演)。

工程报告还应区分数学规范一致性校核与物理确认。制造解、网格收敛和独立程序互算可以检验离散实现，物理确认须另有满足适用域和独立性要求的观测证据。

### 本地验收与重启核查

维护前先检查活跃 `AWAITING_MASTER_RELOAD` Pass 2 重启锁及损坏状态文件。[维护状态脚本](../template/user-guard/skills/fleet-evolve/scripts/fleet_state.py)按规范相对路径汇集模板、安装器、文档、测试、工作流与时间戳资料，计算 `core_sha256`。状态还绑定执行环境、工作区、提交与版本。已有待审提案或重启核查时，先核实归属，不以强制清除替代正常验收。

```powershell
python -B -X utf8 template/user-guard/skills/cae-harness/scripts/cae_harness.py check-grounding --target . --strict --doc-hygiene
python -B -X utf8 tests/run_regression.py
```

回归报告分别列出发现、执行、跳过、失败和错误数。跳过项按退役功能、待迁移测试和环境条件不足分类。未登记的跳过会使检查失败。安装副本另需核实实际加载的脚本路径、权限和事件输出。静态检查、Lean 项目证明、独立复演和真实客户端交互应分别保留验收依据。

需要重启验证时，在变更和提交稳定后执行 `record-pass1`。重启目标主会话，用新会话的真实标识执行 `verify-pass2`。复查部署文件后，由同一会话执行 `clear --verified --readback-done`。脚本先检查文档，再分别启动子进程检查两套公理静态入口。核对 `status` 返回的 `phase`、`saved.readback_verified` 和 `saved.completed_checks`。Windows 与 WSL 分别保留核验结果。完整调用见[维护规程](../template/user-guard/skills/fleet-evolve/SKILL.md)。

### 发布预检与异常恢复

提交前按[贡献指南](../CONTRIBUTING.md)核对署名、权属、公开脱敏和测试结果。确认 `plugin.json` 的版本与 `CHANGELOG.md` 首个版本标题、`CITATION.cff` 一致。推送主干、创建标签、推送标签和正式发布均须取得对应授权。

1. 推送获准的主干提交后，检查 `origin/main` 对应精确提交的 `ci.yml` 推送工作流。确认 Windows 与 Linux 的必选 Python 作业全部成功，不得拼接不同运行的成功项。
2. 用[发布校验器](../template/user-guard/skills/cae-harness/scripts/release_gate.py)在对应步骤前分别核验 `tag_create`、`push_tag` 和 `release_create`。创建前确认本地和远端均无同名标签，推送前核对本地对象，发布前核对远端对象。使用 Codex 时，按[命令参考](../template/user-guard/skills/cae-harness/SKILL.md#核验软件发布条件)用已安装脚本生成各阶段的单次生产预检回执。
3. 命令中断或预检过期时，先读取当前提交、远端引用和 Release 状态。按已有对象选择下一步，重新核实相应授权并预检。禁止移动或重建已经发布的标签。
4. 上游正式发布前，`release_create` 同时核验主干和标签的独立工作流。发布后按[维护规程](../template/user-guard/skills/fleet-evolve/SKILL.md)核验不可变发布、公开页面、Zenodo 归档和时间戳。历史记录见[时间戳与版本证据](../.timestamps/README.md)。
