---
name: cae-interop
description: >
  四客户端（Antigravity、Codex、Claude Code 及 DeepSeek Harness）轻量跨端协作与零上下文选型卡。
  支持实时探测四端 CLI、模型目录与纯只读 CC Switch 状态，生成离线 HTML 临时选型卡（stdout <200 字节），
  以及全生命周期跨端执行、日志保存、原子回执与进程树超时清理。
---

# 四端轻量跨端协作（cae-interop）

仅在用户**明确点名需要跨端调用**其他客户端（或请求查看四端可用模型组合）时加载本技能。用户未点名其他客户端时，始终静默使用当前客户端的原生能力与内置子代理。

## 零上下文临时选型卡（首选）

当用户希望跨端但未指定具体模型、挡位或模式时，运行以下命令生成一次性离线 HTML 选型卡：

```{{SHELL}}
{{PEER_CMD}} --card
```

标准输出仅打印一行 `<200` 字节的 `file:///` 链接及各端就绪摘要，不向对话上下文刷入模型列表。将该链接发给用户，待用户点选并返回简短参数（如 `--target {{PEER_EXAMPLE_TARGET}} --preset clean --model ... --effort high`）后直接执行。

## 四端探测与只读 CC Switch 识别

```{{SHELL}}
{{PEER_CMD}} --discover
{{PEER_CMD}} --discover --json
```

`--discover` 以只读方式探测四端 CLI 路径、版本、本地模型目录与凭据就绪状态，并通过临时副本读取 `~/.cc-switch/cc-switch.db` 与 `~/.claude/settings.json` 识别当前激活的供应商配置，不修改任何客户端配置或数据库。本机私有模型配置文件存放在 `{{SKILLS_DIR}}/cae-interop/fleet_profile.local.json`（不提交 Git）。

## 跨端调用参数与生命周期保障

```{{SHELL}}
# 先只读预演核对完整命令、模型与认证状态（不等待标准输入）
{{PEER_CMD}} --target {{PEER_EXAMPLE_TARGET}} --cwd . --preset review --dry-run

# 正式执行（支持 review、clean、work、interactive 四种预设）
{{PEER_CMD}} --target {{PEER_EXAMPLE_TARGET}} --cwd . --preset clean --prompt "只读审查指定模块"
```

| 预设 | 运行方式 | 写权限 | 技能加载 | 适用场景 |
| --- | --- | --- | --- | --- |
| `review` | 后台无头 | 只读 | 保留 | 常规代码与公式核查（四端通用） |
| `clean` | 后台无头 | 只读 | 禁用（Antigravity、Codex 与 Claude 支持；DSH 不支持并显式拒绝） | 净室盲审与独立文稿核对 |
| `work` | 后台无头 | 工作区可写 | 保留 | 指定子模块改写与构建 |
| `interactive` | 前台交互 | 可写 | 保留 | 启动客户端交由用户接管 |

执行保障：
1. **单层防递归**：自动注入 `UGUARD_PEER_DEPTH=1`，拒绝嵌套跨端。
2. **完整流式记录**：子进程原始 `stream-json` 写入 `.agents/subagent_receipts/*.stream.jsonl`，完整答复写入 `.md`，结构化元数据写入 `.json`。
3. **超时回收、故障停机与 DSH 认证适配**：指定 `--timeout <秒>` 超时后跨平台回收整个进程树。捕获 `quota_exhausted`、`insufficient_balance` 或 `missing_credential` 时立即终止，不作静默降级或重试。调用 DSH 时默认启用 `--dsh-auth auto`，自动识别桌面或无头 `cordis.patch.yml` 认证配置并通过临时 `--patch` 文件传递参数。
