---
name: cae-interop
description: >-
  仅在用户明确点名其他客户端或要求查看本机可用模型组合时加载，用于五客户端可用模型目录核对、输入分片体积与窗口上限校验、跨客户端调度执行及回执引用行号复核；用户未点名其他客户端的本端常规研发、测试与内置只读子代理任务勿加载。
---

# 跨客户端协作调度（cae-interop）

当前客户端具备独立完成研发与审查任务的能力。仅当用户明确要求调用其他客户端或查阅本机可用模型组合时加载本技能。预演与正式调用均采用用户已确认的目标客户端、模型、推理挡位与权限预设；目标组合不可用时如实报告原因，不擅自切换客户端、账号或模型。

## 可用模型目录核对与离线选型预演

当用户尚未指定完整的客户端与模型组合时，可生成离线超文本标记语言（HTML）临时选型卡（标准输出严格小于 200 字节），仅向用户返回本机 `file:///` 链接，不将模型列表与认证信息发往外部网络或其他客户端：

```{{SHELL}}
{{PEER_CMD}} --card
```

运行 `{{PEER_CMD}} --discover --json` 可核对五客户端可执行程序、可用模型目录、供应商配置与认证就绪状态。公共模型族上下文净窗口与选型规则存放于 `{{SKILLS_DIR}}/cae-interop/fleet_profile.json`（Schema v2），本机私有覆盖存放于 `{{SKILLS_DIR}}/cae-interop/fleet_profile.local.json`。

- **实机模型子集核对**：当本机已安装 `agy` 或 `opencode`（含 `opencode-cli`）且未指定离线跳过探测时，探测模块直接调用 `agy models` 与 `opencode models`（同时只读检查 `~/.local/share/opencode/auth.json`、`$XDG_DATA_HOME/opencode/auth.json` 与 `opencode.db`），将命令行输出的全部可用型号完整保留在发现目录中（`missing_live_models == []`）。命中 `blocked_auto_tokens` 或供应商凭据未就绪的型号仅标记 `auto_selectable = false` 并在 `filtered_out` 中注明原因，显式传入 `--model` 时仍可识别；本机未安装对应命令行或未执行探测时，`discovery_completeness` 记为 `"unprobed"`。

正式派发前先在课题工作目录执行 `--dry-run` 预演，确认命令参数无误后再运行后台无头调用：

```{{SHELL}}
{{PEER_CMD}} --target {{PEER_EXAMPLE_TARGET}} --cwd . --preset clean --dry-run
{{PEER_CMD}} --target {{PEER_EXAMPLE_TARGET}} --cwd . --preset clean --prompt "只读核对指定模块源码及单元测试，列出精确文件路径、行号依据与未验证范围。"
```

| 预设 | 运行方式 | 技能加载 | 适用条件与隔离机制 |
| --- | --- | --- | --- |
| `review` | 后台只读 | 保留 | 启用目标端已装技能的只读审查。OpenCode 调用 `readonly-auditor` 并设置 `OPENCODE_DISABLE_PROJECT_CONFIG=1` 隔离项目配置。 |
| `clean` | 后台只读 | 禁用 | 无先验独立只读审查。DeepSeek Harness（DSH）经临时 `--patch` 禁用四项内置技能加载插件（`skill`、`skill-filesystem`、`tool-skill`、`upstream-skills`）；OpenCode 调用 `readonly-clean` 并隔离项目与外部配置。 |
| `work` | 后台可写 | 保留 | 已确认输入文件、写入白名单 `--allow-write` 与自动验证命令 `--verify-cmd` 的受控修改任务。 |
| `interactive` | 前台交互 | 保留 | 由用户在终端直接接管交互界面，不支持附加只读、禁用技能或 `--verify-cmd` 参数。 |

## 输入分片体积与并发子任务上限

派发后台任务前，须通过分片预算脚本（或 `peer_agent.py --slice-file <path> [--audit]`）核验上下文窗口比例、文件原始字节数及主会话并发与回执上限，禁止直接传入目录或通配符路径：

```{{SHELL}}
{{SLICE_BUDGET_CMD}} --file src/solver.py --window-tokens 272000 --audit
```

1. **上下文窗口比例上限**：按 `est_tokens = ceil((ascii_bytes / 3.2 + non_ascii_chars * 1.15) * 1.35)` 保守估算输入规模，须满足 `est_tokens <= int(0.40 * effective_net_window_tokens)`（Claude Code 未带 `[1m]` 后缀按 `200K` 净窗口计，Codex 未确认扩容按默认 `272K` 或 `500K` 净窗口计）。
2. **文件原始 UTF-8 字节上限**：常规任务须满足 `raw_utf8_bytes <= 245760`（`240 KiB`），`--audit` 深度审查模式须满足 `raw_utf8_bytes <= 122880`（`120 KiB`）。
3. **主会话并发与回执体积上限**：主会话单轮并发子任务数 `fanout <= 6`，单份子任务回执 `receipt_bytes <= 4096`。

## 退出码约定、事件流统计与越界回滚

`peer_agent.py` 顶层退出码取自固定枚举集合 `{0, 1, 2, 3, 4, 5, 124, 130}`，目标子进程原始退出码独立记入回执 `process_exit_code`，回执 JSON 包含 `SUBAGENT_RECEIPT_KEYS` 规定的全部字段：

| 退出码 | 含义与处置方式 |
| --- | --- |
| `0` | 调用正常完成，且未发生越界写入、输入超限或上下文有损压缩降级。 |
| `1` | 子进程或运行期失败（含排版引号折算为标准美国信息交换标准代码（ASCII）引号后识别出的 `quota_exhausted`、超文本传输协议（HTTP）`402` `insufficient_balance`、`missing_credential`、Antigravity `denied_actions` 对应的 `action_denied`、`readonly_violation` 与 `verify_failed`）。遇配额耗尽、余额不足或凭据缺失（`retryable=false`）时立即停止重试。 |
| `2` | 命令行参数、子任务嵌套深度或启动前只读环境配置校验未通过。 |
| `3` | 修改范围超出 `--allow-write` 写入白名单（`scope_violation`），调度器自动回滚越界修改并清理越界新建的未跟踪文件（`??`）。 |
| `4` | 派发前分片预检发现估算 Token 或原始 UTF-8 字节数超出上限，或传入了目录与通配符路径而拒绝派发。 |
| `5` | 运行期事件流检出上下文有损压缩（`compaction_detected = true`，含 Claude `role="user"` 携带 `isCompactSummary=true` 的续接帧）。只读审查预设下若末行给出 `APPROVE`，有效 `review_decision_token` 与 `verdict` 自动降级为 `NEEDS_EVIDENCE` 与 `needs_evidence`，不得直接采信压缩后的审查通过结论。 |
| `124` 与 `130` | `124` 表示调度器超时并级联终止子进程树；`130` 表示收到外部中断信号。 |

Codex 多步工具调用流跨越全部 `turn.completed`、`response.completed` 与 `token_count` 事件取最大值记录 `peak_input_tokens`。

## 回执引用行号与无先验提示词核验

采纳子任务结论前，运行引用核验脚本逐处检查回执与审查提示词：

```{{SHELL}}
{{R6_VERIFY_CMD}} --repo-root . --receipt-file receipt.json --require-citations
{{R6_VERIFY_CMD}} --repo-root . --receipt-file receipt.json --cleanroom-prompt "只读核对指定模块源码及单元测试，列出精确文件路径、行号依据与未验证范围。" --require-citations
```

该步骤逐项核对回执中所有 `path#L<start>-L<end>` 与 Markdown 文件行号链接指向的磁盘原文件是否真实存在、起止行号是否顺序合法（拦截 `inverted_line_range`）且未超出原文件总行数（拦截 `line_range_out_of_bounds`）；同时在无先验独立审查场景下检查提示词是否夹带预设结论暗示或本机用户主目录绝对路径（拦截 `cleanroom_prompt_polluted`）。
