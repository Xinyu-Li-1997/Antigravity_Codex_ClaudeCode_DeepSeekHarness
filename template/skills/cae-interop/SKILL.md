---
name: cae-interop
description: >
  用户点名其他客户端或要求查看模型组合时，用于选择 Antigravity、Codex、Claude Code 或 DeepSeek Harness，
  预演跨端命令，执行已指定任务并核对本机回执。
---

# 跨客户端协作

当前客户端能够独立开展任务。只有用户明确提出跨端协作或查阅可用组合时才使用本技能。预演和实际执行均应使用已确认的目标、模型、推理挡位和权限。未获得所需组合时，不自动更换客户端、账号或模型。

## 选择和预演

用户尚未指定完整组合时，运行以下命令，向用户返回本机选型卡的 `file:///` 链接。选型卡留在本地，勿将模型和账号清单发往其他客户端。

```{{SHELL}}
{{PEER_CMD}} --card
```

如需核对客户端路径及版本，可用 `--discover` 查看简表，或用 `--discover --json` 读取各副本、版本、模型目录及认证就绪状态。探测通过只读方式读取 CC Switch 与本机配置。私人模型偏好存放在 `{{SKILLS_DIR}}/cae-interop/fleet_profile.local.json`，不要把原始配置提交到仓库。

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
| `review` | 后台只读 | 保留 | 四端均可用 |
| `clean` | 后台只读 | 禁用 | 仅用于支持禁用技能的客户端。DSH 明确拒绝此组合 |
| `work` | 后台可写 | 保留 | 用户已确认材料范围和写入范围 |
| `interactive` | 前台交互 | 保留 | 用户接管操作，不能按后台完成回执验收 |

后台调用设置 `UGUARD_PEER_DEPTH=1`，不允许嵌套跨端。DSH 的 `--dsh-auth auto` 读取现有认证方式，以临时配置指定本次会话与输出目录。遇 `quota_exhausted`、`insufficient_balance` 或 `missing_credential` 时立即停止，不重试。

## 回执与错误处理

`.agents/subagent_receipts/` 中同一编号的 `.stream.jsonl`、`.md` 和 `.json` 分别记录标准输出事件、可见答复和结构化回执。无法创建或写入 `.agents/subagent_receipts/` 时，回执改存 `state/receipts/`。这些文件保存在本机。标准错误用于诊断，不能代替可见答复。

- 用 `exit_code` 判断本次调用是否成功，`process_exit_code` 另记子进程状态。即使进程正常退出，缺少正文、收到失败事件或无法确认临时会话清理时，也要按失败处理。超时返回 124，进程未能启动、事件流解析异常或进程执行失败分别记录 `launch_failed`、`stream_failed`、`process_failed`。
- 查看 `error_code`、`cleanup_status` 和完整答复，必要时回查同次标准输出事件。结构化回执中的摘要字段只用于检索。不得把进度提示、内部推理或错误文本作为最终结论。Codex 启动时的配置类 `item.completed` 告警不计为失败，真实错误与中止事件按失败处理。
- 采纳建议前，由主会话亲自打开原文件，核对行号、前提和验证结果。对无法复核的内容，说明资料缺口。
