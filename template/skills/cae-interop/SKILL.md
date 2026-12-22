---
name: cae-interop
description: >
  用户点名其他客户端或要求查看模型组合时，用于选择 Antigravity、Codex、Claude Code、DeepSeek Harness 或 OpenCode，
  预演跨端命令，执行已指定任务并核对本机回执。
---

# 跨客户端协作

当前客户端能够独立开展任务。只有用户明确提出跨端协作或查阅可用组合时才使用本技能。预演和实际执行均应使用已确认的目标、模型、推理挡位和权限。未获得所需组合时，不自动更换客户端、账号或模型。

## 选择和预演

用户尚未指定完整组合时，运行以下命令，向用户返回本机选型卡的 `file:///` 链接（标准输出只有一行链接与各端就绪摘要，不足 200 字节）。选型卡留在本地，勿将模型和账号清单发往其他客户端。

```{{SHELL}}
{{PEER_CMD}} --card
```

如需核对客户端路径及版本，可用 `--discover` 查看简表，或用 `--discover --json` 读取各副本、版本、模型目录及认证就绪状态。探测通过只读临时快照打开 CC Switch 与 OpenCode 数据库并自动脱敏标签中的账号信息，有界只读解析 Claude Code 的 `settings.json`、Antigravity 双态认证（区分账号登录与临时接口覆盖）以及 OpenCode 供应商凭据就绪态与 `opencode.json`（仅读取供应商标识、启用状态与认证类型，不读取或输出密钥、令牌、邮箱或账号标签），同时返回兼容字段 `active_model` 与生效模型 `effective_model`，不修改任何客户端配置或数据库。私人模型偏好存放在 `{{SKILLS_DIR}}/cae-interop/fleet_profile.local.json`，不要把原始配置提交到仓库。

以只读审查为例，先在课题根目录预演。使用选型卡时，将其返回的型号和挡位一同传入。

```{{SHELL}}
{{PEER_CMD}} --target {{PEER_EXAMPLE_TARGET}} --cwd . --preset clean --dry-run
```

确认可提供给目标端的文件和任务后，再执行对应命令。

```{{SHELL}}
{{PEER_CMD}} --target {{PEER_EXAMPLE_TARGET}} --cwd . --preset clean --prompt "只读核对指定的离散算子及测试，列出原文依据与未验证范围。"
```

| 预设 | 默认方式 | 技能 | 使用条件 |
| --- | --- | --- | --- |
| `review` | 后台只读 | 保留 | 五端均可用（OpenCode 使用 `--standalone --format json --archived --agent readonly-auditor`，未部署受管代理文件时自动注入默认全拒只读权限覆盖，并在全局 `opencode.json` 已配置启用态 `mcp.servers` 时经 `OPENCODE_CONFIG_CONTENT` 自动为各服务注入 `"disabled": true`，磁盘原配置文件不变） |
| `clean` | 后台只读 | 禁用 | 五端后台模式均可用（DSH 经临时 `--patch` 文件禁用技能插件；OpenCode 使用 `--agent readonly-clean`，设置 `OPENCODE_DISABLE_PROJECT_CONFIG=1` 与 `OPENCODE_DISABLE_CLAUDE_CODE=1` 隔离项目与外部配置，同步经 `OPENCODE_CONFIG_CONTENT` 对全局已配置的 `mcp.servers` 注入 `"disabled": true`，且默认拒绝读取 `--cwd` 工作区外路径 `external_directory`——如需审查仓外计划或材料，先将只读副本暂存至工作区内已忽略的 `.agents/subagent_receipts/` 子目录并在审毕后清理） |
| `work` | 后台可写 | 保留 | 用户已确认材料范围和写入范围（OpenCode 使用 `--agent build --auto` 并原样保留已配置的 `mcp.servers`；建议单次 `--timeout` 控制在 `1200~1800` 秒以内，可附加 `--verify-cmd "<自检命令>"` 执行完工确定性核验） |
| `interactive` | 前台交互 | 保留 | 用户接管操作，不能按后台完成回执验收（OpenCode 原样保留 `mcp.servers`；OpenCode、Claude Code 与 DSH 前台交互模式不支持强制只读或禁用技能，Antigravity 前台交互模式不支持禁用技能） |

后台调用设置 `UGUARD_PEER_DEPTH=1`，不允许嵌套跨端。`--timeout <秒>` 超时后回收整个进程树。目标端支持 `agy`、`codex`、`claude`、`dsh` 与 `opencode`（简称 `oc`）。DSH 的 `--dsh-auth auto` 读取现有认证方式，以临时 `--patch` 文件隔离本次会话、溢出与存储目录。OpenCode 接受 `<provider>/<model>` 与可选 `#<effort>` 选择器及常用别名（`gpt`、`openai`、`astra`、`gemini`、`ultra`、`neon`、`carbon`、`deepseek`、`flash`、`pro`、`free`、`deepseek-free` 等），拒绝未映射的无供应商前缀型号，默认自动选型仅从已配置凭据供应商中选择而不静默降级至公共免费端点（内置免费模型仍可显式点名，但受 OpenCode Zen 免费期数据留存条款约束仅限非保密公开任务），显式指定型号不支持的挡位时直接拒绝而不静默降级；启动前按目标供应商校验凭据就绪态，缺失时按 `missing_credential` 立即停止，不重试；无头调用始终以 `--standalone` 启动私有进程树并在结束后执行 `--standalone session delete <sessionID>` 清理临时会话。遇 `quota_exhausted`、`insufficient_balance` 或 `missing_credential` 时立即停止，不自动重试。

- **有界目标文件范围、写入白名单与超时边界**：无头派工须在提示词中显式指定有界目标文件或子目录范围（优先依据 `.cae/project_anchors.md` 单源指针定向读取，禁止对未忽略的算例输出或参考资料大目录做无界递归枚举）。可写任务可重复传入 `--allow-write "<相对通配路径>"` 限定允许修改的文件范围，终态快照在 `--verify-cmd` 结束后采集，一旦检出超出白名单的文件变更即自动回滚至调用前快照并返回 `scope_violation`（退出码 `3`）。建议将单次 `--timeout` 控制在 `1200~1800` 秒以内；超时（退出码 `124`）后须先结合回执中的 `changed_files`、`rollback_status` 与自检结果核实工作树状态，禁止未核查即继续执行。
- **Windows 沙箱、外层任务模式沙盒与 WSL2 编译解耦**：Windows 下 Codex 默认工作区沙箱阻断调用 `wsl.exe`，须将跨端工作区源码修改与主会话在 WSL2 内的编译、测试及算例运行解耦；当外层宿主已处于具备目录白名单隔离的 Gemini 桌面任务模式沙盒且需调用本地无头 `codex` 时，可显式附加 `--outer-sandbox gemini-task`（可选配合 `--sandbox-sentinel <未授权路径>`），由脚本完成隔离主目录与负向访问探针证明并在一次性只读 `CODEX_HOME` 下执行。在 Windows PowerShell 5.1 中如需执行临时 Python 辅助脚本，应写入临时 `.py` 文件后调用解释器执行并及时清理，禁止用多行管道通过标准输入传递代码至 `python -`。

## 模型配置表与角色顺序

`fleet_profile.json` 通过 `compatible_agents` 让多个客户端共享同一模型条目（例如 Claude Code 与 DeepSeek Harness 共享 DeepSeek 模型定义），并将 `deepseek-flash`、`deepseek-flash[1m]` 与 `opencode/deepseek-v4.1-flash-free` 标记为轻量级（`lightweight: true`）。按任务角色的推荐顺序如下：

- 独立代码审查（`review`）、数学建模（`math`）与工程编码（`code`）：优先推荐 Codex、OpenCode（已就绪的 OpenAI 与 Google 供应商池）与 Antigravity 的主力推理模型，其余已就绪客户端按需补充。
- 学术与技术文档写作（`writing`）：默认使用 Antigravity 的 Gemini 系列模型，以保持长文语体一致。

## 回执与错误处理

`.agents/subagent_receipts/` 中同一编号的 `.stream.jsonl`、`.md` 和 `.json` 分别记录标准输出事件、可见答复和结构化回执。无法创建 `.agents/subagent_receipts/` 目录或该路径不安全时，回执改存 `state/receipts/`；主、备目录均不可用时，调用以结构化错误与退出码 2 结束。子进程启动前即向 `.json` 预写 `"status": "running"`（含 `pid`）占位回执，结束后（含信号中断或异常退出）原子更新为 `"status": "completed"`；在 Git 工作区内执行时，回执自动记录执行前后的工作树变更差集 `changed_files` 与 `changed_files_count`（排除回执自身目录，涵盖新增文件与对既有脏文件的二次改写，只读模式下若检出违规写入即按 `readonly_violation` 判定失败）。这些文件保存在本机。标准错误用于诊断，不能代替可见答复。

- 用 `exit_code` 判断本次调用是否成功，`process_exit_code` 另记子进程状态。即使进程正常退出，缺少正文、收到失败事件或无法确认临时会话清理时，也要按失败处理。超时返回 124，进程未能启动、启动后事件流读写异常或进程执行失败分别记录 `launch_failed`、`stream_failed`、`process_failed`；无法解析的单行事件被跳过，不单独计为失败。可写任务可附加 `--verify-cmd "<自检命令>"`（只读预设 `review`、`clean` 及 `--readonly` 模式禁止附加 `--verify-cmd`，调用时直接拒绝并返回参数错误 `invalid_arguments` 与退出码 `2`；`--dry-run` 与回执同步回显脱敏后的 `verify_cmd`）：可写任务正常结束后（或超时 `124`、配额耗尽 `2` 但已产生 `changed_files` 且非外层中断时）自动在工作目录运行该确定性自检命令并记录 `verify_exit_code`；自检返回非零时将正常退出的调用覆写为失败（退出码 `1`、`error_code` 为 `verify_failed`），若原调用已因超时或配额耗尽非零退出则保留原退出码并在 `error_detail` 与 `summary` 中标注 `[verify_failed rc=...]`。
- 查看 `error_code`、`error_detail`、`cleanup_status` 和完整答复，必要时回查同次标准输出事件。结构化回执中的摘要字段只用于检索。不得把进度提示、内部推理或错误文本作为最终结论。Codex 启动时的配置类 `item.completed` 告警不计为失败，真实错误与中止事件按失败处理；OpenCode 事件流中的非终态 `"type": "retry"` 速率限制退避予以豁免，等待自动退避续跑而不误判失败；终态 `"provider.quota"`（HTTP `402`）按 `quota_exhausted`（退出码 `2`）停止，并在 `error_detail`（无可见正文时同步写入 `summary`）输出已脱敏邮箱与令牌的可读原因。遇到 `quota_exhausted`（HTTP `402`）时，若用户已在多候选池授权下允许备选组合，可按授权改派至其余就绪候选组合并如实告知；若用户唯一指定了单一型号，须立即停机向用户汇报，严禁擅自降级或更换客户端。
- 采纳建议前，由主会话亲自打开原文件，核对行号、前提和验证结果。对无法复核的内容，说明资料缺口。
