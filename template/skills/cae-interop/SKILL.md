---
name: cae-interop
description: >-
  仅在用户明确点名其他客户端或要求查看可用模型组合时加载，用于选择 Antigravity、Codex、Claude Code、DeepSeek Harness 或 OpenCode，生成选型卡（`--card`）、预演跨端命令、执行指定任务并核对本机回执；用户未点名其他客户端的本端常规研发与本端内置子代理任务勿加载。
---

# 跨客户端协作

当前客户端能够独立开展任务。只有用户明确提出跨端协作或查阅可用组合时才使用本技能。预演和实际执行均应使用已确认的目标、模型、推理挡位和权限。未获得所需组合时，不自动更换客户端、账号或模型。

## 选择和预演

用户尚未指定完整组合时，运行以下命令，仅向用户返回本机选型卡的 `file:///` 链接。选型卡脚本的标准输出不足 200 字节。请将卡片留在本地，勿将模型和账号清单发往其他客户端。

```{{SHELL}}
{{PEER_CMD}} --card
```

用 `--discover` 查看客户端路径及版本，用 `--discover --json` 核对各副本、模型目录、供应商和认证就绪状态。脚本只读检查客户端配置，通过临时快照查询 CC Switch 和 OpenCode 数据库。即使 `effective_model` 有值，也须核实本次实际执行情况。私人模型偏好保存在 `{{SKILLS_DIR}}/cae-interop/fleet_profile.local.json`，不要把原始配置提交到仓库。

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
| `review` | 后台只读 | 保留 | 需要客户端技能的审查。OpenCode 使用 `readonly-auditor`。 |
| `clean` | 后台只读 | 禁用 | 独立复核。DSH 使用临时 `--patch` 禁用技能插件，OpenCode 使用 `readonly-clean` 并隔离项目和 Claude Code 配置。 |
| `work` | 后台可写 | 保留 | 已确认材料、写入范围和验收条件。OpenCode 使用 `--agent build --auto`，保留原有 MCP 服务。 |
| `interactive` | 前台交互 | 保留 | 由用户接管。OpenCode、Claude Code 和 DSH 不支持强制只读或禁用技能，Antigravity 不支持禁用技能。启动成功只表示已启动交互界面。 |

后台调用设置 `UGUARD_PEER_DEPTH=1`，禁止嵌套跨端派发。DSH 默认通过 `--dsh-auth auto` 识别现有认证方式，使用临时配置隔离会话。OpenCode 后台调用使用 `--standalone --format json --archived`，结束时尝试删除临时会话。只读预设通过 `OPENCODE_CONFIG_CONTENT` 停用全局配置中已启用的 `mcp.servers`，不改写原配置。只读代理默认拒绝访问工作区外的 `external_directory`，确需审查外部材料时应先确认材料范围及暂存权限。

## 写入范围与隔离条件

派发前列明允许读取和修改的文件、可运行的自检命令和应保持不变的内容。后台可写任务可重复指定 `--allow-write "<相对路径模式>"`。路径相对 Git 仓库根目录，`*` 可跨目录分隔符匹配。范围核对采用执行前后 Git 可见的差异，包含自检后的再次比对。被 Git 忽略的文件、回执目录和两次快照之间已撤销的写入不在这项核对的保证范围内。实际访问权限仍由客户端沙箱控制。

- **共享工作树。** 默认保留发现的变更。只读任务出现变更时报告 `readonly_violation`，可写任务超出白名单时报告 `scope_violation`。先核实改动归属，勿撤销其他写入方的工作。
- **独占候选目录。** 只有调用方已准备隔离的 Git 候选并能保证整个任务期间独占写入，才可指定 `--isolated-candidate`。该参数不创建隔离目录，也不授予独占锁。脚本在启动前核对快照、版本、索引和已有修改的备份。发生越界或可写任务超时、中断且检测到改动时，尝试恢复本次检测到的整组工作树变更，范围可包含白名单内文件。保留 Git 索引。忽略规则变化也可能让已有文件首次显示为未跟踪。若无法证明该文件在启动前不存在，脚本保留现场，不自动删除。

## 跨端子代理窗口匹配与回执压缩遥测

派发后台任务前，应先对照 `fleet_profile.json` 中目标模型的上下文窗口容量，将单次任务的预期运行期峰值输入控制在模型窗口的 `40%` 以内。当待审文件或跨模块修改预计超出该比例时，先拆分为职责独立的轻量分片再逐片派发，避免长上下文注意力衰减或触发目标端内部自动有损压缩。

- **Claude Code 未带 `[1m]` 共享条目回落 `200K`**：`fleet_profile.json` 中 `compatible_agents` 含 `claude` 但模型标识未带 `[1m]` 后缀的共享条目（如 `deepseek-reasoner`、`deepseek-chat`、`deepseek-v4-pro`、`deepseek-flash`），经跨端调度调用 Claude Code 时客户端实际按 `200K` 窗口计算并在约 `150K–160K` 触发自动压缩；跨端主控须按客户端实际生效窗口的 `40%`（即不超过 `80K`）切分任务，严禁误按标称 `1048576` 的 `40%` 派单。
- **Codex 默认窗口与扩容窗口区分**：跨端调用 Codex 时，若未确认目标端 `~/.codex/config.toml` 已显式配置 `model_context_window` 扩容（或处于隔离净室默认环境），须按较小的 `catalog_default_context_window`（`272K` 或 `500K`）的 `40%` 切分，不得直接按 `context_window`（`872K`）的 `40%` 派单。

任务结束后，一并核查回执中的 `peak_input_tokens`（单步实际峰值输入水位，已按各端流协议统一缓存计数口径并隔离多轮累计值）与 `compaction_detected`（运行期是否观测到内部上下文压缩帧）：

- 只读审查中若 `compaction_detected` 为 `true`，即使目标端末行输出 `VERDICT: APPROVE`，脚本在保留 `review_decision_token="APPROVE"` 的同时会将 `verdict` 安全降级为 `needs_evidence`，并在 `summary` 首部前置 `[COMPACTED peak_in=...]` 风险提示（不改写 `exit_code` 与 `error_code`）。
- 凡回执检出有损压缩，主会话均须按 R6 亲自打开原文件核对精确行号与上下文，或进一步缩小分片范围重新派发审查，不得直接采信经有损压缩后的批准结论。

## 模型配置表与角色顺序

模型配置表 `fleet_profile.json` 通过 `compatible_agents` 共享模型条目，按审查、数学建模、编码及写作等角色提供选型依据。调整该表须先获用户批准。OpenCode 可使用 `<provider>/<model>`、已登记别名及 `#<effort>`，自动选型排除仅来自内置免费通道的候选。免费端点只能用于获准的非保密公开材料。

核对后台回执时，将以下三类信息分开记录。

| 阶段 | 模型与推理挡位 | 证据范围 |
| --- | --- | --- |
| 调用请求 | `requested_model`、`requested_effort` | 调用方传入的选择，可能留空。 |
| 参数解析 | `actual_model`、`effort` | 脚本解析的启动参数，来源见 `model_source`。 |
| 客户端报告 | `confirmed_model`、`confirmed_effort` | 客户端事件实际提供的信息。缺失项记为未确认，不能用配置表、请求值或解析值补证。 |

需要指定型号和挡位时，同时核对两项。若某一项缺少确认，须在交付时注明，不能据此宣称所有工作代理均使用了指定组合。

## 回执与错误处理

在 `.agents/subagent_receipts/` 按同一运行编号核对事件流 `.stream.jsonl`、可见答复 `.md` 和结构化回执。主目录不可用时改用 `state/receipts/`。`.running.json` 表示启动记录，终态另存为 `.json`，必要时改存 `.final.json` 或本机状态目录。以有效终态为准。`status=completed` 只表示调用已结束。若已备好 `.cae/cloud_status/`，脚本还会尝试写入不含原始正文、命令或主机路径的状态摘要。

| 核对事项 | 判读规则 |
| --- | --- |
| 调用与进程 | `exit_code` 记录调用结果，`process_exit_code` 单列目标进程结果。结合 `error_code`、`error_detail`、`cleanup_status` 和完整答复核查。启动、流读取和进程错误分别可见 `launch_failed`、`stream_failed` 和 `process_failed`。缺少有效正文或清理失败时不得仅凭进程退出码认定成功。 |
| 技术审查 | 只读审查请在正文最后单列 `VERDICT: APPROVE`、`VERDICT: REJECT` 或 `VERDICT: NEEDS_EVIDENCE`。核对 `review_decision_token`、`review_decision_explicit` 与 `verdict`。否决和待补证据优先于批准。调用成功但只返回版本号等普通答复时为 `review_unresolved`。调用失败时仍保留否决意见，不能采纳批准意见。 |
| 可写任务自检 | `--verify-cmd` 仅用于获准的后台可写自检，前台交互模式与只读模式均拒绝该参数。`verify_exit_code` 为零且调用成功时为 `verified_pending_review`，未自检的正常交付为 `pending_review`。自检失败可使原本成功的调用以 `verify_failed` 结束。自检不能替代独立审查或正式采用。 |
| 差异与回滚 | 核对 `changed_files`、`out_of_scope_files` 和 `rollback_status`。只有 `rolled_back` 表示回滚核验通过。`not_attempted_shared` 表示共享目录未回滚，`partial_failed` 表示回滚未完成。`unavailable`、`not_required` 和字段缺失均不能证明已经回滚。 |

`--timeout` 以秒计。回执用布尔字段 `timed_out` 记录调度器是否判定主任务超时。超时通常返回 124。若目标进程自行以 124 退出且 `timed_out=false`，不能仅凭退出码判定超时。可写任务超时且越出写入白名单时，回执保留 `timed_out=true`，同时报告 `scope_violation`，退出码为 3。

未设置白名单且已产生变更时，部分非零退出情形仍可能运行自检，须保留原调用失败记录。自检中断也可能留下修改。保留中断记录，核对自检后的实际差异和回滚结果。快照不可用时不能认定工作树未发生变化。

只读任务不得把自检命令交给目标端执行。OpenCode 的非终态 `retry` 事件表示等待重试，终态配额耗尽按 `quota_exhausted` 处理。遇 `quota_exhausted`、`insufficient_balance` 或 `missing_credential` 立即停止，不自动重试或改派。

旧回执可能把普通答复填为 `APPROVE`。缺少明确裁定标记时，回查原答复末行和失败记录。无法核实的结论保留为未裁定。主会话应亲自回查原文件、行号、候选版本和验收结果，另行决定是否采用变更。
