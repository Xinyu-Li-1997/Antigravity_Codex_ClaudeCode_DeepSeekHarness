---
name: cae-interop
description: >-
  仅在用户明确点名其他客户端或要求查看本机可用模型组合时加载，用于五客户端可用模型目录核对、输入分片体积与窗口上限校验、跨客户端调度执行及回执引用行号复核；用户未点名其他客户端的本端常规研发、测试与内置只读子代理任务勿加载。
---

# 跨客户端协作调度（cae-interop）

当前客户端具备独立完成研发与审查任务的能力。仅当用户明确要求调用其他客户端或查阅本机可用模型组合时加载本技能。预演与正式调用均采用用户已确认的目标客户端、模型、推理挡位与权限预设；目标组合不可用时如实报告原因，不擅自切换客户端、账号或模型。

## 可用模型目录核对与离线选型预演

当用户尚未指定完整的客户端与模型组合时，可生成离线超文本标记语言（HTML）临时选型卡（标准输出严格小于 200 字节），仅向用户返回本机文件链接，不将模型列表与认证信息发往外部网络或其他客户端：

```{{SHELL}}
{{PEER_CMD}} --card
```

运行 `{{PEER_CMD}} --discover --json` 可核对五客户端可执行程序、可用模型目录、供应商配置与认证就绪状态。公共模型族上下文净窗口与选型规则存放于 `{{SKILLS_DIR}}/cae-interop/fleet_profile.json`（Schema v2），本机选型规则与窗口参数私有覆盖存放于未纳入受管清单的 `{{SKILLS_DIR}}/cae-interop/fleet_profile.local.json`（服务端点仍在各客户端配置或 CC Switch 中设置；安装器在升级与卸载中保留该文件）。

- **实机模型子集核对**：启用命令行探测时，按安装情况调用 `agy models`、`codex debug models` 与 `opencode models`（同时只读检查 `~/.local/share/opencode/auth.json`、`$XDG_DATA_HOME/opencode/auth.json` 与 `opencode.db`），将命令行输出的全部可用型号完整保留在发现目录中（`missing_live_models == []`）。命中 `blocked_auto_tokens` 或供应商凭据未就绪的型号仅标记 `auto_selectable = false` 并在 `filtered_out` 中注明原因，显式传入 `--model` 时仍可识别；本机未安装对应命令行或未执行探测时，`discovery_completeness` 记为 `"unprobed"`。
- **Codex 有效净窗口**：模型默认窗口与上限优先采用 `codex debug models` 实时探测值，缺省依次回退 `models_cache.json` 本机模型缓存与 `fleet_profile.json` 配置表；未显式传入 `--context-window` 时，配置了用户正整数窗口且非无头禁用技能模式（无头禁用技能调用如默认 `clean` 预设或后台 `--no-skills` 忽略用户窗口配置，显式启用技能如 `clean --skills` 或前台模式读取用户配置）时取配置值与型号上限的较小值，未配置或忽略用户窗口配置时取模型默认窗口；再按实时探测、本机模型缓存、配置表的顺序取有效 `effective_context_window_percent`（缺失时取 `95%`）向下取整。

指令来源限选一项。`--prompt` 接受文本，`--prompt -` 从标准输入读取，`--prompt-file` 从相对于 `--cwd` 或安全本机绝对路径的 UTF-8 普通文件限量读取（通过单一文件描述符只打开一次，拒绝符号链接与硬链接）。`--slice-file` 仅用于派发前的原始字节与 Token 预算计量，不会自动将文件正文拼接到发送给目标客户端的提示词中。`--audit`（`120 KiB` 原始字节上限）独立于 `--preset`，开展审查预算校验时须显式传入。默认回执写入工作区外的本机状态目录，按规范化工作目录路径的摘要分组；可用 `--receipt-dir` 指定本次回执目录，后台只读任务的指定目录与本机回退目录均须位于工作目录之外，否则返回退出码 `2`。显式指定的目录只清理符合本工具命名规则的旧文件。

正式派发前先在课题工作目录执行 `--dry-run` 预演，确认命令参数无误后再运行后台无头调用（因无头 `clean` 模式如 Codex `--ignore-user-config --ignore-rules` 不读取本机角色卡，提示词须显式传入中立的三态裁决触发边界）：

```{{SHELL}}
{{PEER_CMD}} --target {{PEER_EXAMPLE_TARGET}} --cwd . --preset clean --audit --slice-file "src/solver.py#L20-L80" --prompt "只读核对 src/solver.py#L20-L80 实现逻辑，附精确文件路径、行号、原文摘录、最小反例与已核查无实质缺陷行段；仅当检出已声明前提与工程适用范围内的实质逻辑推导或状态错误、安全与权限边界越界、源码与文档明确事实或改变语义的公式参数失配、关键机制实质遗漏、或自然语言禁用词及裸斜杠硬违规时末行输出 VERDICT: REJECT；适用边界、极端外部假设、非语义性表达偏好与静态未验证项列入「适用边界与未验证范围」而不单独触发 VERDICT: REJECT，无实质缺陷输出 VERDICT: APPROVE，缺少必要受检材料输出 VERDICT: NEEDS_EVIDENCE。" --dry-run
{{PEER_CMD}} --target {{PEER_EXAMPLE_TARGET}} --cwd . --preset clean --audit --slice-file "src/solver.py#L20-L80" --prompt "只读核对 src/solver.py#L20-L80 实现逻辑，附精确文件路径、行号、原文摘录、最小反例与已核查无实质缺陷行段；仅当检出已声明前提与工程适用范围内的实质逻辑推导或状态错误、安全与权限边界越界、源码与文档明确事实或改变语义的公式参数失配、关键机制实质遗漏、或自然语言禁用词及裸斜杠硬违规时末行输出 VERDICT: REJECT；适用边界、极端外部假设、非语义性表达偏好与静态未验证项列入「适用边界与未验证范围」而不单独触发 VERDICT: REJECT，无实质缺陷输出 VERDICT: APPROVE，缺少必要受检材料输出 VERDICT: NEEDS_EVIDENCE。"
```

| 预设 | 运行方式 | 技能加载 | 适用条件与隔离机制 |
| --- | --- | --- | --- |
| `review` | 后台只读 | 保留 | 启用目标端已装技能的只读审查。全部无头调用常驻基础隔离：Antigravity 传入 `--input-format stream-json --output-format stream-json --print-timeout <秒>s --no-server`（`--print-timeout` 默认 `0s`，正数超时秒数向上取整且至少为 `1s`；只读另加 `--mode plan --sandbox`）；Codex 传入 `-a never exec --json --skip-git-repo-check -C <cwd> --no-subagents --disable multi_agent_v2 --disable multi_agent --ephemeral`（只读另加 `-s read-only`）；Claude Code 启用 `-p --output-format stream-json --verbose --permission-prompts none --no-session-persistence` 与只读 `--permission-mode dontAsk --tools Read,Grep,Glob`；DeepSeek Harness（DSH）启用 `--profile headless --json --permission-mode read-only --approval-policy never -` 并经临时 `--patch` 始终禁用 8 项嵌套子代理与团队派生插件；OpenCode 启用 `run --standalone --format json --archived --agent readonly-auditor`（四张只读卡均设 `grep: deny`），因处于 `readonly` 模式而设置 `OPENCODE_DISABLE_PROJECT_CONFIG=1` 并通过 `OPENCODE_CONFIG_CONTENT` 对配置中未同时满足 `disabled: true` 与 `enabled: false` 的外部 MCP 服务注入双字段停用覆盖。 |
| `clean` | 后台只读 | 禁用 | 无先验独立只读审查，在无头只读基础隔离之上对禁用技能时（默认 `clean` 预设或显式 `--no-skills`）追加参数：Antigravity 追加 `--disable-slash-commands`；Codex 追加 `--enable skip_host_skill_discovery`、`--ignore-user-config`、`--web-search disabled`（禁用内置网页搜索）、`--no-read-memories`、`--ignore-rules` 以及 `--disable plugins --disable apps --disable browser_use --disable computer_use`（Windows 下按白名单原样传递宿主机 `windows.sandbox` 级别）；Claude Code 追加 `--disable-slash-commands` 与 `--safe-mode`；DSH 在 `--patch` 中额外禁用 4 项内置技能插件（`skill`、`skill-filesystem`、`tool-skill`、`upstream-skills`）与 6 项联网及外部资源插件（合计禁用 18 项）；OpenCode 凡处于 `readonly` 或禁用技能（`not skills`）时均设置 `OPENCODE_DISABLE_PROJECT_CONFIG=1`，禁用技能时均追加 `OPENCODE_DISABLE_CLAUDE_CODE=1`、`OPENCODE_DISABLE_CLAUDE_CODE_SKILLS=1` 与 `OPENCODE_DISABLE_CLAUDE_CODE_PROMPT=1` 屏蔽外部配置与技能来源，且仅在无头 `readonly` 模式下切换至只读角色卡（禁用技能时为 `--agent readonly-clean`，另设 `skill: deny`；四张只读卡均设 `grep: deny`）并注入 `OPENCODE_CONFIG_CONTENT` 停用未同时满足 `disabled: true` 与 `enabled: false` 的外部 MCP 服务，而可写禁用技能模式 `work --no-skills` 仍设置 `OPENCODE_DISABLE_PROJECT_CONFIG=1` 与三项 `OPENCODE_DISABLE_CLAUDE_CODE*` 变量，但保持 `--agent build --auto`（不调用只读角色卡，亦不注入只读卡的 `skill: deny` 或停用外部 MCP 服务；默认启用技能的可写 `work` 不设上述屏蔽变量）。 |
| `work` | 后台可写 | 保留 | 受控修改调用规范要求配合写入白名单 `--allow-write` 与自动验证命令 `--verify-cmd` 使用；非独占共享工作树下的可写跨端调用禁止多写进程共用同一工作树并发编辑（并发可写任务须分别建立独立工作树并配合 `--isolated-candidate` 调用）；各端无头常驻防派生参数继续生效，并切换可写模式（Antigravity `--mode accept-edits`、Codex `-s workspace-write`、Claude Code `--permission-mode acceptEdits`、DSH `--permission-mode workspace-write`、OpenCode `--agent build --auto`）。 |
| `interactive` | 前台交互 | 默认保留 | 仅表示前台交互进程已成功启动并立即返回退出码 `0`（不阻塞等待客户端会话结束，亦不采集事件流或执行终态核验；其中 `claude --desktop` 与 `dsh web` 仅启动桌面端或本地网页工作台，不转发命令行传入的提示词、`--model` 与 `--effort` 参数）。Antigravity 与 Codex 均接受 `--readonly`，Codex 还接受 `--no-skills`；Claude Code、DSH 与 OpenCode 的前台模式不接受强制只读或禁用技能参数。所有客户端的前台模式均禁止 `--verify-cmd`。 |

后台无头模式下，显式传入 `--skills`、`--no-skills` 或 `--readonly`、`--no-readonly` 可覆盖预设的默认技能与只读开关。`peer_agent.py` 先调用 `resolve_model_and_effort` 自动解析目标型号、推理挡位与认证来源：仅在自动解析未能得出可用型号时，传入 `--effort` 或 `--dsh-auth` 才须显式配合 `--model`；DSH 未显式传入 `--model` 与 `--dsh-auth` 且未解析出目标型号、同时 `dsh_auth="auto"` 未检出本机已保存凭据时不注入 `agent-default-model` 覆盖（若 `dsh_auth="auto"` 检出本机已保存凭据但无可用型号，则返回退出码 `2`），而显式指定 `--model` 或自动解析出可用型号写入无头覆盖层时，按显式 `--dsh-auth` 或本机认证探测（`auto`）将 `account` 认证写为 `deepseek-account`、将 `saved` 密钥认证写为 `deepseek-official`。OpenCode 显式传入 `--model` 须带 `<provider>/<model>` 供应商前缀（或配置表已登记别名），仅在自动解析未能得出可用型号时传入 `--effort` 才须显式配合 `--model`。离线选型卡超出最近 `16` 张（计入新卡）的受管旧卡仅在距上次修改严格超过 `60` 秒时按数量清理；回执日志、选型卡与核验缓存三处仓外清理均受非阻塞锁与保护窗口约束，按尽力方式执行。

## 输入分片体积与并发子任务上限

独立预检脚本 `slice_budget.py` 使用 `--file`，调度器 `peer_agent.py` 使用 `--slice-file`（支持整份文件 `path` 或含首尾的行段 `path#L20-L80`，可重复传入普通文件，禁止目录与通配符；`--slice-file` 仅参与预算计量，不向提示词自动拼接文件内容）。预算模块按 LF 计行，流式读取所选范围并复核文件身份，提示词与 `--slice-file`（或 `--file`）所选内容合计计算原始 UTF-8 字节与估算 Token 预算，受以下上限约束：

```{{SHELL}}
{{SLICE_BUDGET_CMD}} --file "src/solver.py#L20-L80" --window-tokens 200000 --audit
```

1. **上下文窗口比例上限**。按 `est_tokens = ceil((ascii_bytes / 3.2 + bmp_non_ascii_chars * 1.15 + astral_chars * 3.0) * 1.35)` 估算输入 Token 数，三项依次计美国信息交换标准代码（ASCII）字节数、基本多文种平面内非 ASCII 字符数和 UTF-8 四字节字符数，须满足 `est_tokens <= int(0.40 * effective_net_window_tokens)`。未显式传入 `--context-window` 且模型配置未另行覆盖时，Claude Code 型号在拆除 `#variant` 后以 `[1m]`（不区分大小写）结尾按 `1M`（`1,048,576`）核算有效净窗口，否则默认按 `200K`（`200,000`）核算；OpenCode 未显式传入 `--context-window` 时，按目标供应商作用域匹配 `opencode.json` 中的模型 `limit`（`<provider>/<model>`，兼容模型标识自身含斜杠如 `p/vendor/m`）：配置了正整数 `limit.input` 时，取 `limit.input` 与上下文上限（若同时配置了正整数 `limit.context` 则取 `limit.context`，未配置 `limit.context` 而配置表存在正整数 `context_window` 上限时仍取配置表 `context_window`）的较小值；仅配置正整数 `limit.context` 时，`opencode/` 供应商前缀或 `-free` 免费后缀型号直接采用客户端配置的 `limit.context`，其余型号中凡配置表含独立输入窗口——即声明了正整数 `input_window`，或声明了小于总上下文上限（`context_window`、`expanded_net_window_tokens` 或 `max_context_window`）的 `opencode_net_window_tokens`——取配置表窗口与 `limit.context` 的较小值，未含独立输入窗口的型号直接采用 `limit.context`。
2. **文件原始 UTF-8 字节上限**：常规任务须满足 `raw_utf8_bytes <= 245760`（`240 KiB`）；显式传入 `--audit` 时须满足 `raw_utf8_bytes <= 122880`（`120 KiB`）。
3. **主会话并发与回执体积规范**：并发子任务数 `1 <= fanout <= 6` 由调度器按 `--fanout` 校验（非整数返回退出码 `2`，`<= 0` 或 `> 6` 的整数返回退出码 `4`）。单份子任务回执 `<= 4,096 B` 为主会话与子代理协作回执规范（可用 `slice_budget.py --receipt-bytes` 独立校验）；`peer_agent.py` 终态 JSON 回执在配套 `.md` 答复文件成功写入磁盘后将 `answer_file` 置为该路径（超时等目标端未返回可见正文的常规运行期终态亦会写出含占位提示的 `.md` 文件；启动前拒绝、写入磁盘失败、或子进程运行及工作树复核期间被中断信号打断返回退出码 `130` 走回退回执而未写出 `.md` 文件时 `answer_file` 为 `null`，且答复文件不按 `4,096 B` 截断），`summary` 记录定长脱敏摘录并按运行异常、自检失败或常规收尾下只读有损压缩降级附加对应状态前缀。

## 退出码约定、事件流统计与越界回滚

`peer_agent.py` 顶层退出码取自固定枚举集合 `{0, 1, 2, 3, 4, 5, 124, 130}`，目标子进程原始退出码独立记入回执 `process_exit_code`，回执 JSON 包含 `SUBAGENT_RECEIPT_KEYS` 规定的全部字段：

| 退出码 | 含义与处置方式 |
| --- | --- |
| `0` | 调用正常完成，且未发生越界写入、输入超限或上下文有损压缩降级。 |
| `1` | 子进程或运行期失败：含排版引号折算为标准 ASCII 引号后识别出的 `quota_exhausted`、超文本传输协议（HTTP）`402` `insufficient_balance`、运行期事件流识别出的 `missing_credential`、Antigravity `denied_actions` 对应的 `action_denied`、`readonly_violation` 与 `verify_failed`。遇配额耗尽、余额不足或凭据缺失（`retryable=false`）时立即停止重试。 |
| `2` | 命令行参数、子任务嵌套深度、正式调用启动前 OpenCode 供应商凭据预检或启动前只读环境配置校验未通过（OpenCode 只读卡缺失时可生成临时只读覆盖，但已有只读卡或外部 MCP 配置无法通过安全校验、或 OpenCode 供应商凭据预检未就绪时返回退出码 `2`；其余客户端在运行期识别 `missing_credential` 返回退出码 `1`）。 |
| `3` | 写入超出 `--allow-write` 范围（`scope_violation`，由 `peer_worktree.py` 快照比对配合 `peer_stream.py` 退出码映射判定；只读违规映射为退出码 `1`）。非独占共享工作树禁止多写进程共用同一工作树并发编辑（并发可写任务须使用独立工作树配合 `--isolated-candidate`）；若共享工作树启动前已有未提交改动，或收尾复核时发现基线与已记录差异之外的未知并发变更，则停止破坏性删除并保留现场。`--isolated-candidate` 独占候选目录仅在满足 Git 头指针、索引与文件身份安全复核条件时按基线回滚清理；快照不可用或头指针变动等异常下 `rollback_status` 可能为 `unavailable` 或 `partial_failed`，须结合 `rollback_status` 与工作树差异复核。 |
| `4` | 派发前分片预检发现估算 Token、原始 UTF-8 字节数或调用方传入的整数 `--fanout`（`<= 0` 或 `> 6`）超出预算，或传入了目录与通配符路径而拒绝派发。 |
| `5` | 运行期检出上下文有损压缩且无其他错误（`compaction_detected = true`，包括 Claude 的 `isCompactSummary=true` 续接帧）。写入越界、只读违规、分片超限、中断和超时等错误优先处理。只读审查以最后一个非空行的 `VERDICT:` 前缀标明结论，取值为 `VERDICT: APPROVE`、`VERDICT: REJECT` 或 `VERDICT: NEEDS_EVIDENCE`（仅当检出已声明前提与工程适用范围内的实质逻辑推导或状态错误、安全与权限边界越界、源码与文档明确事实或改变语义的公式参数失配、关键机制实质遗漏、或自然语言禁用词及裸斜杠硬违规时输出 `VERDICT: REJECT`；显式简化前提下的合理适用边界、脱离常规运行前提的极端外部假设、非语义性表达偏好与需实机确认的静态未验证项记入“适用边界与未验证范围”小节，不单独触发 `VERDICT: REJECT`；无上述实质缺陷输出 `VERDICT: APPROVE`，缺少必要受检材料不足以判定时输出 `VERDICT: NEEDS_EVIDENCE`）。常规终态收尾（非信号中断异常回退）仅在只读任务检出有损压缩降级时，将通过结论的 `review_decision_token` 降为 `NEEDS_EVIDENCE`、`verdict` 记为 `needs_evidence`，并向 `summary` 附加 `[COMPACTED ...]` 状态前缀。主会话须复核原文件或缩小分片重新审查。 |
| `124` 与 `130` | `124` 涵盖调度器超时级联终止子进程树，以及 Antigravity 终止帧 `finished_reason` 报告 `print_timeout`（或 Antigravity 进程退出码为 `3`）的超时映射；`130` 涵盖调度器收到外部中断信号，以及 Antigravity 终止帧 `finished_reason` 报告 `interrupted` 的中断映射。 |

Codex 多步工具调用流优先采用 `token_count` 与 `response.completed` 报告的单步实测输入峰值记录 `peak_input_tokens`；仅当缺少单步实测值时，回退采用 `turn.completed` 最大单轮累计输入值作为上界（`peak_is_upper_bound = true`）。

## 回执引用行号与无先验提示词核验

采纳子任务结论前，运行引用核验脚本逐处检查回执与审查提示词：

```{{SHELL}}
{{R6_VERIFY_CMD}} --repo-root . --receipt-file receipt.json --require-citations
{{R6_VERIFY_CMD}} --repo-root . --receipt-file receipt.json --cleanroom-prompt "只读核对 src/solver.py#L20-L80 实现逻辑，附精确文件路径、行号、原文摘录、最小反例与已核查无实质缺陷行段；仅当检出已声明前提与工程适用范围内的实质逻辑推导或状态错误、安全与权限边界越界、源码与文档明确事实或改变语义的公式参数失配、关键机制实质遗漏、或自然语言禁用词及裸斜杠硬违规时末行输出 VERDICT: REJECT；适用边界、极端外部假设、非语义性表达偏好与静态未验证项列入「适用边界与未验证范围」而不单独触发 VERDICT: REJECT，无实质缺陷输出 VERDICT: APPROVE，缺少必要受检材料输出 VERDICT: NEEDS_EVIDENCE。" --require-citations
```

`r6_verify.py` 按统一的 CommonMark 行内链接语法解析链接目标与可选标题（支持尖括号 `<...>` 目标、反斜杠转义 `\)` 及含单次非空换行的引号或圆括号标题）：除 `file:` 与交由路径安全解析拦截的 Windows 单盘符路径（`X:\` 或单斜杠 `X:/`）外，外部协议 Markdown 链接与裸外部协议统一资源标识符（URI）均先行剥离。脚本提取核验带行号片段的本地 Markdown 链接（含无扩展名文件如 `[VERSION](VERSION#L1-L1 "title")`）、裸相对路径引用 `path#L<start>-L<end>`（支持单行 `#L20` 与 `#L20-80`，除匹配后缀 `\.[A-Za-z0-9_][A-Za-z0-9_-]*` 外还支持 `VERSION`、`LICENSE`、`NOTICE`、`Makefile`、`Dockerfile` 五项无扩展名白名单文件）以及本地 `file:///`（含 `file://localhost/`）URI 行号引用，逐项校验目标文件存在性、起止行号顺序（拦截 `inverted_line_range`）与总行数边界（拦截 `line_range_out_of_bounds`）。传入 `--require-citations` 时要求回执至少包含一处可解析行号引用；显式传入 `--cleanroom-prompt` 时检查审查提示词是否夹带预设结论暗示或用户主目录路径（拦截 `cleanroom_prompt_polluted`）。
