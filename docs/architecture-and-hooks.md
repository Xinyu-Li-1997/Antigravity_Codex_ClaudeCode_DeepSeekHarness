# 架构与运维参考

本文供维护安装环境、排查升级差异和核对会话恢复行为时查阅。首次安装见[首页](../README.md#一安装与升级)，课题操作见[使用指南](workflow-guide.md)。[仓库总纲](../CHARTER.md)规定依赖边界和验收项目。

## 程序组成

![运行库与四客户端分发关系](assets/runtime-architecture-panorama.svg)

| 目录 | 职责 |
| --- | --- |
| `runtime/l0_core` | 普通文件检查、原子替换、文件锁、按 LF 分隔的有界读取和配置合并 |
| `runtime/l1_continuity` | 解析转录，记录用户原话，恢复会话和检查未完成回复 |
| `runtime/history` | 在选定目录归档个人会话，维护本地检索索引 |
| `runtime/l2_interop` | 探测客户端和模型，生成离线选型卡，调用目标端并保存回执 |
| `runtime/axioms` | 核验术语、案例、形式推导与课题基准，调度 Lean 内核重放 |
| `runtime/l3_meta` | 渲染四端配置，制定安装和卸载清单，核查版本与仓库总纲 |

安装器将各端需要的源码和模板复制到相应的用户配置目录。会话钩子通过独立进程触发已启用的历史归档。科研核验也经独立入口调用。下层模块无需导入安装器。仓库内的[交互视图](assets/runtime-architecture-panorama.html)从源码和分发清单生成，下载后用本地浏览器打开。

## 安装范围与参数

`install.ps1` 和 `install.sh` 查找 Python 3.14 及以上版本并调用 `install.py`。独立执行时可使用 `python3.14 -B -X utf8 install.py`。Windows 的默认联动调用 WSL 默认发行版中的 `bash ./install.sh`，不会把 Windows 解释器路径写入 Linux 配置。

| 参数 | 作用与核对方法 |
| --- | --- |
| `--app` | 可取 `antigravity`、`codex`、`claude`、`dsh`、`both` 或 `all`。默认全部，`both` 指前两端 |
| `--local-only` | 只处理本侧。Windows 未指定时，如系统提供 WSL 命令，会调用默认发行版。对侧不可用时先排查环境或显式限定本侧 |
| `--runtime-only` | 仅选择运行技能和相应规则。已有科研技能原样留存。精简安装和卸载均不会删除或升级它们 |
| `--no-zotero` | 不自动补齐 Zotero MCP，保留已有配置 |
| `--dry-run` | 只预演安装或卸载，不修改目标目录。输出清单和统计结果 |
| `--yes` | 执行已核对的计划。非交互执行须明确提供此参数 |
| `--skip-test` | 省略本次安装前的完整测试。仅适用于已经独立验收的同一份源码。正常安装含精简模式均运行完整测试 |
| `--uninstall` | 清除指定范围的受管文件、规则区段和钩子条目。保留共享配置与个人文件 |
| `--probe-apps` | 只读探测本侧命令行、CC Switch 与 Zotero MCP，结果含本机信息 |
| `--audit-upgrade` | 按当前选择的客户端、安装模式和 Zotero 选项重建期望内容，报告差异 |
| `--full-scan` | 盘点四端环境，按 `--app` 和安装模式核对受管文件。`--offline` 跳过公网版本与模型文档查询 |

沙箱测试分别使用 `--target-dir`、`--codex-home`、`--claude-home`、`--dsh-home` 指定目标目录。选中的各端应使用独立、互不包含的目录。自定义目录时不跨系统执行。Antigravity 插件置于 `plugins/user-guard` 时，其配置文件位于 `plugins` 的上一级，沙箱应一并隔离该目录。

在 Windows 执行双侧更新时，先检查 WSL 预演。发起侧默认运行完整自测，联动侧调用附加 `--skip-test`，因此封版时须在两个系统分别运行完整测试。对侧有变更时，可在 WSL 内单独预演查看文件明细。

## 配置合并、备份和恢复

| 客户端 | 默认目标 | 共享文件的处理 |
| --- | --- | --- |
| Antigravity | `~/.gemini/config/plugins/user-guard` | 管理插件内的规则、钩子、代理卡片和技能。缺少插件开关时补齐，保留已有显式选择，不修改 `GEMINI.md` |
| Codex | `~/.codex` | 合并 `AGENTS.md` 和 `hooks.json`，解析 `config.toml` 后补齐缺少的特性或 Zotero 配置 |
| Claude Code | `~/.claude` | 合并 `CLAUDE.md`，逐条更新 `settings.json` 中的受管命令，同一匹配组中的个人钩子和供应商设置保留 |
| DSH | `~/.dsh` | 合并 `AGENTS.md` 并分发技能，不注册外部钩子，不改动凭据文件 |

规则区段以 `<!-- user-guard:managed:start -->` 和 `<!-- user-guard:managed:end -->` 标识。缺少单侧标记、重复或顺序错误时，先修正目标文件。已有自定义规则的缩进、行尾、末尾空格和 UTF-8 编码标记应在升级与卸载后保持一致。

安装时先解析所选客户端的共享配置，再核对全部文件路径。旧版 `cae-harness` 的 `fleet_profile.local.json` 在新位置为空时迁移至 `cae-interop`。若两份内容不同，保留两份供人工核对。旧版 `fleet-evolve`、旧公理库及旧钩子按已知文件名清理。含自建文件的目录予以保留。

当计划需要替换或移除原有文件时，安装器先建立独立的备份目录，通过 `backup_dir` 返回位置。Windows 默认使用 `%LOCALAPPDATA%\cae-runtime\backups`，Linux 与 WSL 使用 `XDG_STATE_HOME` 下的 `cae-runtime/backups`，未指定时基于 `~/.local/state`。自定义安装目录的备份位于系统临时目录。备份可能含个人设置，仅限本机存放。

遇到写入异常时，安装器按相反顺序恢复已经改动的文件。若联动操作报告失败，发起侧也尝试恢复。进程突然中止、断电或对侧超时后，须分别检查两个系统的实际状态。恢复步骤如下。

1. 停止对有关配置的并发修改，在相同范围运行 `--audit-upgrade`。
2. 打开备份中的 `manifest.json`。`path` 是原位置，`original` 是备份文件名。值为 `null` 表示该位置原先没有文件。
3. 比对现有文件和备份，仅恢复确认需要撤销的变更。遇到用户后来编辑过的内容，先逐项合并。
4. 重新加载客户端，用所恢复版本的源码执行相同范围的预演和审计。检查各端的缺失文件、内容差异和遗留文件清单。

## 会话事件与恢复

| 客户端 | 注册事件 | 行为 |
| --- | --- | --- |
| Antigravity | `SessionStart`、`PreInvocation`、`Stop` | 加载课题基准，在新压缩记录、清单完成或规划审查时核对上下文。必要时返回一次继续提示 |
| Codex、Claude Code | `SessionStart`、`PostCompact`、`UserPromptSubmit`、`Stop` | 记录输入，首次提交附加课题基准，压缩或恢复后重建上下文。未完成时按事件协议返回提醒 |
| DSH | 无 | 用户在课题会话中主动要求读取基准 |

钩子不注册 `PreToolUse`。转录游标记录会话和文件标识、修改时间、系统记录的变更或创建时间、已读字节位置及摘要。文件未变化时直接复用。追加时核对已读区间的首尾样本，遇到文件更换、截短或样本变化时重新读取。样本检查不能识别所有保留相同首尾的中间改写。末行未写完时留待下次读取。用户原话另行记录，游标只保留上轮内容摘要，长输入不会占满游标文件。

`Stop` 检查只有内部推理、缺少可见答复的情形。Antigravity 还处理悬空引出句和应提问而尚未调用提问工具的回合。多轮任务中达到工具步数条件时，可触发一次收尾核对。子代理和明确中断的回合按各自的事件状态处理。历史库启用后才触发归档，离线诊断及时间窗口检查见[私人历史库指南](private-history.md)。

## 版本扫描与跨端结果

命令行按可用副本的版本选择，`cli_installations` 列出候选路径和版本。`summary.multiple_cli_installations` 标出同端多份安装及版本是否一致。桌面端和编辑器扩展单独比较。VS Code 查询 Visual Studio Marketplace，Antigravity 编辑器查询 Open VSX。扩展按目标平台选择稳定版。市场不可用、未取得平台版本或离线时，比较状态为 `unknown`。

扫描器没有升级客户端或改写模型配置的权限。模型候选需结合用户账号、实际目录和许可范围核实。查看 `--full-scan` 的完整字段说明和本机验收顺序，请参阅[维护说明](../AGENTS.md#上游环境与版本全量核查)。

后台协作使用目标客户端支持的临时会话选项。Codex 和 Claude 由原生参数控制，DSH 使用进程专用临时目录，Antigravity 使用本次运行返回的会话标识请求清理。回执中的 `process_exit_code` 表示子进程退出码，`exit_code` 表示此次调用的最终结果。`no_output` 表示没有有效正文，`peer_error` 表示目标报告失败，`cleanup_incomplete` 表示正文已返回但会话清理未能确认，`launch_failed`、`stream_failed` 和 `process_failed` 分别表示进程未能启动、事件流读取或记录异常，以及目标进程以非零状态退出。Codex 的 `item.completed` 错误项若消息开头匹配 `Codex is ignoring`（后跟空格）、以反引号包裹的 `[features].codex_hooks` 弃用提示或 `Under-development features enabled:`，不计为失败；其余错误项以及 `event_msg` 的 `error`、`turn_aborted`、`stream_error` 和 `failed` 按失败处理。超时返回 124。标准错误不作为正文。核对实际答复时查阅完整 Markdown 文件和同次运行的 JSON，不能只看摘要。

## 安装副本中的许可与归属声明

安装器将仓库的 [LICENSE](../LICENSE) 和 [NOTICE](../NOTICE) 随 Antigravity 插件及各项受管技能一并分发。安装位置不改变用户自行编写的求解器、论文和数据的归属。单独分发组件前，请核对[资产许可记录](../asset-licenses.json)和[许可说明](../LEGAL.md)。
