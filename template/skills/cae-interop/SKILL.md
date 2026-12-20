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
| `review` | 后台只读 | 保留 | 五端均可用（OpenCode 使用 `--standalone --format json --archived --agent readonly-auditor`，未部署受管代理文件时自动注入默认全拒只读权限覆盖） |
| `clean` | 后台只读 | 禁用 | 五端后台模式均可用（DSH 经临时 `--patch` 文件禁用技能插件；OpenCode 使用 `--agent readonly-clean` 并设置 `OPENCODE_DISABLE_PROJECT_CONFIG=1` 与 `OPENCODE_DISABLE_CLAUDE_CODE=1` 隔离项目与外部配置，且默认拒绝读取 `--cwd` 工作区外路径 `external_directory`——如需审查仓外计划或材料，先将只读副本暂存至工作区内已忽略的 `.agents/subagent_receipts/` 子目录并在审毕后清理） |
| `work` | 后台可写 | 保留 | 用户已确认材料范围和写入范围（OpenCode 使用 `--agent build --auto`） |
| `interactive` | 前台交互 | 保留 | 用户接管操作，不能按后台完成回执验收（OpenCode、Claude Code 与 DSH 前台交互模式不支持强制只读或禁用技能，Antigravity 前台交互模式不支持禁用技能） |

后台调用设置 `UGUARD_PEER_DEPTH=1`，不允许嵌套跨端。`--timeout <秒>` 超时后回收整个进程树。目标端支持 `agy`、`codex`、`claude`、`dsh` 与 `opencode`（简称 `oc`）。DSH 的 `--dsh-auth auto` 读取现有认证方式，以临时 `--patch` 文件隔离本次会话、溢出与存储目录。OpenCode 接受 `<provider>/<model>` 与可选 `#<effort>` 选择器及常用别名（`gpt`、`openai`、`astra`、`gemini`、`ultra`、`neon`、`carbon`、`deepseek`、`flash`、`pro`、`free`、`deepseek-free` 等），拒绝未映射的无供应商前缀型号，默认自动选型仅从已配置凭据供应商中选择而不静默降级至公共免费端点（内置免费模型仍可显式点名，但受 OpenCode Zen 免费期数据留存条款约束仅限非保密公开任务），显式指定型号不支持的挡位时直接拒绝而不静默降级；启动前按目标供应商校验凭据就绪态，缺失时按 `missing_credential` 立即停止，不重试；无头调用始终以 `--standalone` 启动私有进程树并在结束后执行 `--standalone session delete <sessionID>` 清理临时会话。遇 `quota_exhausted`、`insufficient_balance` 或 `missing_credential` 时立即停止，不重试。

## 模型配置表与角色顺序

`fleet_profile.json` 通过 `compatible_agents` 让多个客户端共享同一模型条目（例如 Claude Code 与 DeepSeek Harness 共享 DeepSeek 模型定义），并将 `deepseek-flash`、`deepseek-flash[1m]` 与 `opencode/deepseek-v4.1-flash-free` 标记为轻量级（`lightweight: true`）。按任务角色的推荐顺序如下：

- 独立代码审查（`review`）、数学建模（`math`）与工程编码（`code`）：优先推荐 Codex、OpenCode（已就绪的 OpenAI 与 Google 供应商池）与 Antigravity 的主力推理模型，其余已就绪客户端按需补充。
- 学术与技术文档写作（`writing`）：默认使用 Antigravity 的 Gemini 系列模型，以保持长文语体一致。

## 回执与错误处理

`.agents/subagent_receipts/` 中同一编号的 `.stream.jsonl`、`.md` 和 `.json` 分别记录标准输出事件、可见答复和结构化回执。无法创建 `.agents/subagent_receipts/` 目录或该路径不安全时，回执改存 `state/receipts/`；主、备目录均不可用时，调用以结构化错误与退出码 2 结束。这些文件保存在本机。标准错误用于诊断，不能代替可见答复。

- 用 `exit_code` 判断本次调用是否成功，`process_exit_code` 另记子进程状态。即使进程正常退出，缺少正文、收到失败事件或无法确认临时会话清理时，也要按失败处理。超时返回 124，进程未能启动、启动后事件流读写异常或进程执行失败分别记录 `launch_failed`、`stream_failed`、`process_failed`；无法解析的单行事件被跳过，不单独计为失败。
- 查看 `error_code`、`cleanup_status` 和完整答复，必要时回查同次标准输出事件。结构化回执中的摘要字段只用于检索。不得把进度提示、内部推理或错误文本作为最终结论。Codex 启动时的配置类 `item.completed` 告警不计为失败，真实错误与中止事件按失败处理。
- 采纳建议前，由主会话亲自打开原文件，核对行号、前提和验证结果。对无法复核的内容，说明资料缺口。
