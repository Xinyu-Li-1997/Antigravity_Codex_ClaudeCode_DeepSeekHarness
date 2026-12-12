# 架构设计、生命周期钩子与运维参考

第一次维护时，先确认要操作的环境、客户端和配置目录。Windows 与 WSL 分别安装，目录、解释器、模型缓存和信任记录各自独立。扫描到另一侧的客户端，只能说明发现了相应迹象。

本文以完整上游仓库为起点。`install.py` 与 `template/user-guard/plugin.json` 共同标识 `upstream_config_repo`。业务课题属于 `general_project`，使用已分发的工具，日常操作见[使用指南](workflow-guide.md)。

## 一、模块边界

![配置分发、校验器与生命周期钩子的协作关系](assets/architecture-overview.svg)

| 层级 | 维护对象 | 依赖边界 |
| --- | --- | --- |
| L4 | [安装器](../install.py)、`cae_harness.py`、`fleet_state.py` 和手动巡检入口 | 负责分发、命令解析与维护状态，可调用下层 |
| L3 | `peer_agent.py`、`packet_review.py`、`ccswitch_admin.py` 及[代理规格](../template/_shared/agents_spec.json) | 在客户端之间传递任务和证据，可调用 L0、L1 和 L2 |
| L2 | [单入口钩子](../template/user-guard/hooks/uguard_hook.py)、会话恢复、工具检查与镜像导出 | 仅使用同层及 L0，不导入科研校验器 |
| L1 | 文稿、算例、发布和公理校验器 | 仅使用同层及 L0，无需启动客户端会话 |
| L0 | 文件、进程、路径检查、授权记录与 Git 对象绑定 | 依赖标准库及同层原语 |

`template` 是分发源。应在上游修订实现、规则与代理规格，针对目标客户端运行安装器。`cae-harness`、`cae-writing`、`cae-axioms` 面向课题分发，`fleet-evolve` 留在上游。软件依赖由静态导入检查约束，数学证明另按[公理核验规范](../template/user-guard/skills/cae-axioms/SKILL.md#三现役状态机与复演兼容)执行。

## 二、安装与升级

### 先核实当前状态

从仓库根目录运行。Windows 示例使用 PowerShell，WSL 与 Linux 用 `python3 -B -X utf8`。`-h` 或 `--help` 列出本地安装器接受的完整选项。参数名须写全。

```powershell
python -B -X utf8 install.py --help
python -B -X utf8 install.py --probe-apps
python -B -X utf8 install.py --audit-upgrade
python -B -X utf8 install.py --full-scan
```

| 入口 | 适用情形 | 使用限制 |
| --- | --- | --- |
| `--probe-apps` | 确认本侧客户端、另一侧发现结果、CC Switch 和 Zotero | 输出含本机路径，分享前脱敏 |
| `--audit-upgrade` | 核对安装副本、模型目录、钩子及供应商配置 | 允许按 `--app` 和完整目标目录限定检查范围。需查看报告中的读取错误和建议 |
| `--full-scan` | 在完整上游仓库手动发起双侧只读扫描，检查可达的运行环境并查询公开发行源 | 只能附加 `--offline` 或 `--local-only`，二者可并用。不得混入安装、卸载、预演或其他巡检参数 |

`--offline` 跳过公开发行源查询。`--local-only` 仅检查当前运行侧。全量扫描报告不完整时返回 `2`，应先查明缺项。各载体与字段的判读规则见[维护规程](../template/user-guard/skills/fleet-evolve/SKILL.md)。这些命令均不负责升级客户端程序。

### 选择安装目标

`--app` 默认采用 `auto`。不指定目标目录时按本侧已安装客户端选择，显式指定目录时按相应目标处理。为避免遗漏或扩大写入范围，维护单端时宜直接指定其名称。

| `--app` | 默认目标及目录参数 | 分发范围 |
| --- | --- | --- |
| `antigravity` | `~/.gemini/config/plugins/user-guard`，用 `--target-dir` 指定插件目录 | 插件、规则、代理、技能和钩子。保留原有 `GEMINI.md` |
| `codex` | `CODEX_HOME` 或 `~/.codex`，用 `--codex-home` 指定完整主目录 | `AGENTS.md`、`config.toml`、代理、技能和钩子 |
| `claude` | `CLAUDE_CONFIG_DIR` 或 `~/.claude`，用 `--claude-home` 指定 | `CLAUDE.md`、`settings.json`、代理、技能、钩子及卡片管理脚本 |
| `dsh` | `DSH_HOME` 或 `~/.dsh`，用 `--dsh-home` 指定 | `AGENTS.md` 和技能。不修改凭据和个人配置补丁 |
| `both` | Antigravity 与 Codex | 自定义安装时必须同时指定两端目录 |
| `all` | Antigravity、Codex 与 Claude，按条件加入 DSH | 默认在检测到本侧 DSH 或其主目录时加入。自定义安装必须提供前三端目录，DSH 仅在另给 `--dsh-home` 时加入 |

`--codex-skills-dir` 指向技能根目录，仅安装托管技能，可代替组合安装中的 Codex 主目录参数。它不能与 `--codex-home`、`--no-codex-skill` 或 `--audit-upgrade` 合用。核对这种独立技能目录时使用相同路径预演。单端模式不得引入其他客户端的目标路径。

### 预演、授权与写入

以下示例只预演 Codex 配置分发，保留模型、沙箱和 Zotero 设置。先核查打印的真实目标路径和变更文件。写入全局目录前须有明确授权，实际执行时沿用已核对的参数并去掉 `--dry-run`。

```powershell
$Options = @('--app', 'codex', '--no-model-config', '--no-sandbox-config', '--no-zotero')
python -B -X utf8 install.py @Options --dry-run
```

`-y` 与 `--yes` 用于自动确认安装器的交互选择，尤其适用于只检测到一个客户端的情况。它们不授予全局写入权限。正式安装后默认运行离线回归。`--skip-test` 跳过该步骤，适用于已独立验收的重复同步。预演和卸载不运行安装后回归。

| 调整对象 | 参数 | 效果 |
| --- | --- | --- |
| Codex | `--no-codex-rules`、`--no-codex-agents`、`--no-codex-skill`、`--no-codex-hooks` | 分别跳过规则、代理、技能、钩子 |
| Claude Code | `--no-claude-rules`、`--no-claude-agents`、`--no-claude-skill`、`--no-claude-hooks` | 分项跳过。跳过钩子也不分发管理脚本，模型设置需另行控制 |
| DSH | `--no-dsh-rules`、`--no-dsh-skill` | 分别跳过规则、技能。DSH 不注册本仓钩子 |
| 默认模型 | `--no-model-config` 或 `--sync-model-defaults` | 前者跳过，后者请求覆盖已有默认值。两者互斥，均不传时以补齐缺项为主 |
| Codex 沙箱 | `--no-sandbox-config` | 跳过工作区权限设置，其他工程配置仍可补齐 |
| Zotero MCP | `--no-zotero`、`--zotero-cmd` | 前者跳过，后者指定已安装的可执行文件。自定义目录时仅在显式提供命令后配置，Antigravity 要求目标以 `plugins/user-guard` 结尾 |

未经确认不覆盖现有模型。Antigravity 仅在默认插件位置处理模型设置。预演可读取缓存，正式安装还可能刷新模型目录。Codex 依据本侧 `models_cache.json` 选择可见模型及普通推理挡位，按目录声明补充窗口。缓存缺失或未确认目标型号时，须检查提示、退出码与现有配置，不能假定覆盖已经完成。Claude Code 默认补齐 `effortLevel`，显式同步时还会移除锁定挡位的 `CLAUDE_CODE_EFFORT_LEVEL`，不会自动切换供应商。DSH 的技能配置独立于其登录与模型补丁。

Codex 已有 `default_permissions` 时沿用该权限体系。否则，未设置沙箱或原值为 `danger-full-access` 时安装器会采用 `workspace-write`，按缺项补充 `approval_policy` 为 `on-request` 和工作区网络访问设置。即使跳过沙箱，也应复查推理摘要、记忆和桌面导入选项。

### 资产归属、卸载与恢复

规则使用受管围栏合并，个人说明留在围栏外。插件与独立技能用 `.user-guard-owned.json` 记录上次分发文件的相对路径和摘要。安装器先核对配置、链接及各端镜像计划。每个文件独立原子替换，跨文件和跨端更新可能在中途停止。

- 新装选用独立空目录，避免与源码树、其他客户端和共享配置根目录重叠。无法确认旧版归属时保留原件，不手工伪造清单。遇到目录链接、无效配置或清单损坏时，先恢复可核实的原始文件。
- 旧版按入口与声明识别。替换无法核实的旧版文件或用户修改过的受管文件前，安装器将原件留在 `.user-guard-backup`。同名未受管文件可能阻止更新。按清单清理退役文件时，已修改内容保留。
- 私有覆盖 `fleet_profile.local.json` 与备份不随模板分发。建议在同步前另存配置和数据库备份，保持原权限。遇到中断先停止并发写入，比较原件、备份和预演结果，再以原目标参数重新运行。
- `--uninstall` 先检查所选目标，再剥离受管规则、注册项和可确定归属的文件。先运行 `python -B -X utf8 install.py --app codex --uninstall --dry-run`。未指定路径的 `auto` 卸载会检查各端默认位置，即使程序本身已卸载。只卸载某一端务必显式选端。
- 卸载保留私有配置、额外文件和修改过的镜像资产。模型、沙箱、Zotero 以及卡片变更无法仅靠卸载恢复到安装前的值。需回退时按备份逐项恢复，并再次核对所选端的巡检结果。

## 三、生命周期与授权

![生命周期事件、恢复与交付核验](assets/lifecycle-and-verification.svg)

### 事件注册

Antigravity 使用插件根目录的 `hooks.json`。Codex 使用主目录的 `hooks.json`。Claude Code 将事件合并到 `settings.json` 的 `hooks` 中。每个受管事件都由 `uguard_hook.py` 分派，原有的第三方处理程序单独保留。DSH 依赖客户端原生文件沙箱，缺少上述事件时不会自动执行这些检查。

| 事件 | 注册端与条件 | 核对内容 |
| --- | --- | --- |
| `SessionStart` | Antigravity、Codex、Claude。后两端模板匹配压缩或恢复 | 核实来源，恢复用户原话、课题基准、阶段进展与代理回执 |
| `PreInvocation` | Antigravity | 根据会话检查点判断是否注入基准或压缩摘要 |
| `PostCompact` | Codex、Claude | 只更新交接状态，正常完成时返回空对象。Codex 未找到可恢复的原话时给出短提示 |
| `UserPromptSubmit` | Codex、Claude | 首轮基准、增量指令和未完成答复提示。Codex 同时登记符合条件的操作授权 |
| `PreToolUse` | 三个注册钩子的客户端 | 对匹配的工具参数执行路径、命令与授权检查。实际范围仍受宿主沙箱和工具接口约束 |
| `Stop` | 三个注册钩子的客户端 | 检查空正文、失败项与交互提示，按配置处理当前会话摘要和课题基准 |

[Codex](https://learn.chatgpt.com/docs/hooks#sessionstart) 与 [Claude Code](https://code.claude.com/docs/en/hooks#sessionstart) 的恢复正文只放在 `SessionStart` 的 `hookSpecificOutput.additionalContext` 中。顶层 `systemMessage` 用于简短告警。压缩成功不显示历史全文，界面仍可能短暂显示宿主的钩子执行状态。客户端还可按自己的上下文预算截断内容。Antigravity 保留原生 `injectSteps` 中的嵌套消息。DSH 没有注册这些钩子。

如果看到大段记忆恢复提示，先核对当前运行侧和安装目录，再用 `--audit-upgrade` 查看钩子文件差异。同步后从新会话验证。旧会话已经显示的历史消息不会被改写。若提示恢复失败，先人工核对用户原话、课题基准和当前文件。交接记录写入失败不代表对话已删除，检查本机状态目录权限后再复核。

会话恢复时，用户原话、阶段摘要和子代理回执分开处理。缺少退出码的回执按未知状态报告，采用结论前须复核原文。跨端子进程不自动继承主会话的历史指令。`Stop` 执行的增量导出不包含完整交接资料。手动导出范围见[镜像命令](../template/user-guard/skills/cae-harness/SKILL.md#导出课题交接资料)。

### 交接策略

`--codex-handoff-mode` 和 `--claude-handoff-mode` 分别接受 `advisory`、`enforce`、`off`。首次按本端策略确定，升级尽量保留已有值。策略文件位于客户端主目录下的 `hooks/state/handoff/policy.json`。原命令和解释器有效时，切换提醒策略无需把阈值写入命令串。

- `advisory` 提供长会话提醒。`enforce` 是兼容取值，现行交接处理器同样只提供提醒。
- `off` 会在分发时移除受管的 `PostCompact` 与 `UserPromptSubmit`。基础的会话恢复、工具检查和回合检查仍保留。使用这一模式时，应注意 Codex 无法经已移除的事件登记新发布授权。
- `--codex-handoff-compactions` 和 `--claude-handoff-compactions` 接受非负整数。参数名沿用压缩次数的旧称。当前处理器对宿主提供的 `turn_count` 或 `turnCount` 判断提醒条件，零值采用内部默认值，不能据此推断已发生的真实压缩次数。

### Codex 信任状态

首次注册或受管命令位置变化后，用 Codex 的 `/hooks` 核对实际命令和来源。巡检通过配置文件路径、事件、处理组和组内位置匹配 `hooks.state` 中的 `trusted_hash` 条目。`hooks_aligned` 表示受管注册布局核对结果，`hooks_trust.status` 的含义如下。

| 状态 | 判读与处理 |
| --- | --- |
| `not_applicable` | 未识别到受管项或缺少注册文件。若预期启用，检查安装目录和跳过选项 |
| `slots_recorded` | 受管位置都已有非空信任记录，注册布局一致。该状态不验证哈希内容 |
| `untrusted_or_partial` | 当前适用信任检查，但记录缺失或布局不一致。先查命令和路径，再由用户通过客户端确认 |
| `unrecorded` | 未获得完整记录，当前检查条件不足以判为前一状态。仍应查看原生界面 |

对照 `managed_count`、`trusted_count`、`missing_entries` 和 `orphan_entries`。孤立条目可能来自旧安装位置或已移除的处理程序。不要手填、复制或批量清空信任值。`hash_verified` 为假时，报告仅能说明对应位置是否留有记录。

### 授权范围

Codex 对可识别的发布操作及目录外文件写入核对用户会话、授权原文、目标和有效期。发布授权还绑定仓库、远端、提交与引用。每个动作限用一次，可以撤回。提交变化、授权失效或找不到可验证的原始用户记录时，应暂停操作并核实授权。其他客户端依其实际能力决定交互方式。

## 四、巡检与状态记录

### 阅读升级报告

`--audit-upgrade` 只读检查当前范围，退出成功表示检查程序已运行。先看 `read_errors`、`summary.evaluated_clients` 和 `summary.skipped_clients`，再逐端核对 `drift_files`。自定义目录检查主要验证文件分发，不能替代在真实宿主上的能力验证。

| 报告内容 | 判断依据 |
| --- | --- |
| `summary.all_aligned` | 已评估范围内没有 `recommended_actions`。仍需单独查看 `evolution_signals` 和未验证能力 |
| `capability_matrix` | `latest_cli_version` 是上游参考值，`tested_cli_version` 是协议检查基线，`cli_version` 是本侧实测程序版本。桌面端单独记录 |
| `client_updates` | 本机版本低于参考值的已评估客户端。版本未知或候选探测不完整时，不能凭列表为空判为最新 |
| `sync_codex_model_defaults`、`sync_claude_model_defaults` | 复核默认模型或挡位。若建议 `refresh_codex_model_catalog`，先登录并更新本机目录 |
| `review_codex_hook_trust`、`fix_codex_package_isolation` | 分别检查钩子信任或程序包是否混装，避免跨目录覆盖 |
| `cc_switch_legacy_detected` | 历史提示词或技能资料仍存在。核实用途后再决定是否停用或清理 |

安装巡检、模型发现和跨端调用按本侧 CLI 的候选版本选择执行程序。正式版按数值比较，DSH 同时识别发布候选版，显式指定的 DSH 路径单独处理。仅有桌面程序、另一侧可执行文件或配置目录，无法证明本侧 CLI 可运行。`cli_candidates` 显示多来源结果，`partial` 表示有候选未核实。帮助文本可以提示协议变化，不能证明真实任务成功。

### 维护 CC Switch

[卡片管理工具](../template/claude/ccswitch_admin.py) 随 Claude 钩子安装到 `hooks` 子目录。示例使用默认主目录。若设置 `CLAUDE_CONFIG_DIR`，将管理脚本路径换为该目录下的对应文件。WSL 或 Linux 使用 `python3 -B -X utf8` 和正斜杠，两侧均保留双引号内的 `$HOME`。

```powershell
$Admin = "$HOME\.claude\hooks\ccswitch_admin.py"
python -B -X utf8 $Admin status
python -B -X utf8 $Admin verify
$Card = Read-Host '要核对的卡片名'
python -B -X utf8 $Admin switch-card $Card --dry-run
```

数据库默认位于 `~/.cc-switch/cc-switch.db`。独立脚本使用 `--db` 指定数据库，`--settings` 指定 Claude 设置文件。各写入命令先用 `--dry-run` 核对目标、影响范围与备份方案，再按用户授权执行。保留原有数据库和设置文件，防止外部程序并发覆盖。

| 子命令 | 作用及可选参数 |
| --- | --- |
| `status`、`verify` | 前者查看状态，后者核对数据库、设置文件、唯一激活卡片、提示词和技能开关、挡位锁定及配置一致性。`--check-router-port` 与 `--router-host` 可附加本机服务检查 |
| `prepare-cards` | 按已有供应商资料创建或更新管理卡片。模型参数为 `--kimi-model`、`--deepseek-model`，窗口参数为 `--max-context`、`--compact-window`。本机服务可指定 `--port`、`--router-host`、`--router-config` |
| `switch-card` | 按卡片名切换并更新 Claude 设置。`--require-router-alive` 要求相应本机服务可用 |
| `disable-prompts` | 仅停用已启用的提示词。`--app-type` 可重复，不传则包括全部应用类型 |
| `retire-legacy` | 默认停用旧提示词与技能开关。加 `--purge` 会清空相应表的记录并归档技能目录 |

安装器使用 `--ccswitch-db` 指定数据库。`--disable-ccswitch-prompts` 同时处理旧提示词和技能开关。`--purge-ccswitch-legacy` 还会清除相应表的全部记录，范围包含已停用内容。指定自定义客户端目录时，须同时显式指定数据库才执行这些维护操作。日常同步不应夹带清理选项。

数据库忙时先关闭可能写入的 CC Switch 窗口。实际变更后保留返回的备份、设置备份及归档位置，再执行 `verify`。若需恢复，先停止相关写入，核对同批次备份，按原路径和权限恢复数据库、设置与归档技能，随后重新检查。备份可能含敏感配置，禁止提交或直接分享。

## 五、科研证据与发布

![形式化公理核验与状态机](assets/axiom-machine-architecture.svg)

### 本地验收与重启核查

先检查活跃 `AWAITING_MASTER_RELOAD` Pass 2 重启锁及损坏状态文件。上游维护状态绑定执行侧、工作区、提交、版本和核心文件摘要。若有待审方案或未结束的重启核查，先核实归属。不要用强制清除替代正常验收。

```powershell
python -B -X utf8 template/user-guard/skills/cae-harness/scripts/cae_harness.py check-grounding --target . --strict --doc-hygiene
python -B -X utf8 tests/run_regression.py
```

回归报告将退役、待迁移及环境条件不足的测试分开统计。未登记跳过会阻断检查。安装副本还需核对实际加载路径和权限。算例覆盖、论文改稿、静态公理检查、Lean 对象证明和独立复演分别保留验收结果。

需要重启验证时，在变更和提交稳定后执行 `record-pass1`。重新启动目标主会话，用该会话的真实标识执行 `verify-pass2`，复查配置后由同一认领者执行 `clear --verified --readback-done`。核对 `readback_verified` 和 `completed_checks`，保留实际重启与双侧验证证据。完整调用见[维护规程](../template/user-guard/skills/fleet-evolve/SKILL.md)。

### 发布预检与异常恢复

提交前按[贡献指南](../CONTRIBUTING.md)检查署名、权属、脱敏和测试结果。确认 `plugin.json` 的版本与 `CHANGELOG.md` 首个版本标题、`CITATION.cff` 一致。主干推送、创建标签、推送标签和正式发布均须有对应授权。

1. 推送获准的主干提交后，检查 `origin/main` 对应精确提交的 `ci.yml` 推送工作流。确认 Windows 与 Linux 上的全部必选 Python 作业成功，不能拼接不同运行的成功项。
2. 使用[发布校验器](../template/user-guard/skills/cae-harness/scripts/release_gate.py)分别执行 `tag_create`、`push_tag` 和 `release_create`。创建前确认本地和远端均无同名标签，推送前核对本地对象，发布前核对远端对象。通过 Codex 执行时，按[命令参考](../template/user-guard/skills/cae-harness/SKILL.md#核验软件发布条件)使用已安装脚本生成各阶段的单次生产预检回执。
3. 若命令中断或回执失效，读取当前提交、远端引用和 Release 状态。按已有对象选择下一步，重新核实该操作的授权并预检。禁止移动或重建已发布标签。
4. 另行核对标签工作流、GitHub Release、仓库说明和 Zenodo 版本归档。主干预检未覆盖这些后续结果。历史记录见[时间戳与版本证据](../.timestamps/README.md)。
