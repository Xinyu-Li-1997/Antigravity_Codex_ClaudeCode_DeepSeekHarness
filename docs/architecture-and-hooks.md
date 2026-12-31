# 分层架构、钩子协议与运维参考

本文面向配置仓库维护者与软件审查人员，说明六包分层架构、单向无环依赖边界、三客户端非阻塞会话恢复钩子协议、形式化前提核验模块与规范技能组成、只读子代理卡片权限约束，以及基于路径与哈希摘要结合无清单冲突保护的升级与卸载清理机制。

## 一、分层结构与单向无环依赖

![多客户端研发配置、形式化前提核验与构造性计算验证流程](assets/runtime-architecture-panorama.svg)

Codex 与 Claude Code 通过 `PostToolUse` 记录用户对提问工具的答复。各端事件和触发条件见第二节。

两张可缩放矢量图形（Scalable Vector Graphics，简称 SVG）静态流程图 `assets/runtime-architecture-panorama.svg`（运行期架构）与 `assets/axiom-machine-panorama.svg`（形式化核验）分别由 `install.py --export-panorama` 与 `cae_axioms.py export-panorama` 基于 Python 标准库可扩展标记语言（Extensible Markup Language，简称 XML）转义确定性导出，并由 `--check` 参数校验文件一致性（零外部网络链接、零可执行脚本标签）。

全部运行期与形式化前提核验辅助代码维护于 `runtime/` 下六个平铺子包，统一要求 **Python 3.14+ 纯标准库**。由 [CHARTER.md](../CHARTER.md)、`runtime/l3_meta/charter_check.py`（入口 `install.py --verify-charter`，断言磁盘 `runtime/*` 子目录集合与六个已登记层严格相等并禁止导入已删除的模块）与单元测试中的抽象语法树（AST）导入检查共同校验以下单向依赖边界：

1. `runtime/l0_core/core.py`（L0 共用模块）仅依赖 Python 标准库。
   - **路径与文件**。支持 Windows 扩展长路径，允许指定的非链接重解析标签（去重、WOF 和 Cloud Files），拦截符号链接、目录联接、保留设备名和备用数据流。原子替换使用同目录唯一临时文件，支持拒绝硬链接和控制权限位。跨平台劝告锁在加锁后用 `fstat` 与 `lstat` 复核文件身份。
   - **配置与协议**。按行限量读取以 LF 结尾的 JSON Lines 文本，深度合并配置字典。由 `read_repo_version` 读取 `VERSION`，并集中定义 `ON_STOP_CLI_ARGS`、`PEER_EXIT_CODES` 和 `SUBAGENT_RECEIPT_KEYS`。
   - **课题基准**。`parse_project_anchors` 跟踪代码围栏，按 CommonMark 0.31 的 ATX 标题语法规则识别四节标题。它根据 `REQUIRED_ANCHOR_HEADINGS` 和 `LEGACY_ANCHOR_HEADINGS` 区分新版与旧版，返回 `heading_set_kind`。
   - **数据库**。`quote_sqlite_ident` 转义 SQLite 标识符。`readonly_sqlite_snapshot` 先写入 `owner.json`，再对临时快照执行 `PRAGMA quick_check(1)`。并发写入导致一致性检查持续失败时，函数在有限次退避重试后抛出 `SnapshotConsistencyError`。
2. `runtime/l1_continuity/`（L1 会话连续性层）：仅依赖 L0 与标准库，**严禁导入 `runtime.history`、`runtime.l2_interop`、`runtime.axioms` 或顶层装配部署层（L3，`runtime/l3_meta/`）**。
   - `transcript.py`：单遍增量游标解析 JSONL 与 `.jsonl.zst`（基于标准库 `compression.zstd` 有界流式解压）会话记录、剥离 Codex `<skill>` 注入块并提取结构化问答、识别 Antigravity `CHECKPOINT` 与子代理调用载荷，并复用 `core.readonly_sqlite_snapshot`（超大 `thread_history_1.sqlite` 自动切换为只读统一资源标识符（Uniform Resource Identifier，简称 URI）流式查询）提取 Codex 用户原话。
   - `session_store.py`：负责会话状态文件安全定位、两阶段 `.pending` 原话暂存读写原语、四节课题基准配额裁剪（预算内直接返回规范化原文；超出预算时先预留各节标题空间，若全部标题合计超出预算则跳过单行超限标题并直接返回可容纳标题，否则在满足各节合计预留阈值——按节数核算总剩余空间，不单独保证每节正文均获最低配额——时分配首节前前言、合计预留不足时整体舍弃前言，最后按第 2、3、4、1 节顺序分配正文余量）、回执告警候选聚合与稳定键筛选以及敏感凭据遮蔽。
   - `recovery.py`：协调两阶段 `.pending` 原话暂存与已提交摘要（`committed_uw_sha256`）状态晋升提交、普通轮次按需单次课题基准注入、提问工具多题答复记录，以及压缩或会话恢复后按预算提供置顶回执告警、四节课题基准、历轮用户原话与近期子任务回执摘要。
   - `uguard_hook.py`：Antigravity、Codex 与 Claude Code 三端共用单进程入口；DeepSeek Harness（DSH）与 OpenCode 依托客户端原生上下文压缩运行，不注册外部钩子。钩子执行超时由客户端配置文件（`hooks.json` 或 `settings.json` 的 `timeout` 字段）控制；入口脚本对标准输入实施 `4 MiB` 有界读取（`Stop` 事件放宽至 `32 MiB`，超 `4 MiB` 时由 `_stop_prefix` 提取顶层与嵌套会话元数据并保留 `stop_hook_active` 与 `turn_id`），遇异常非阻塞返回 `{}` 放行，并在顶层检查子代理调用深度环境变量 `UGUARD_PEER_DEPTH` 与 `CAE_HARNESS_DEPTH` 以快速放行子代理与无头子进程，不设通用循环续接阻断。在 `Stop` 事件中，脚本先排除子代理调用深度 `> 0`、带 `subagent` 或 `hidden` 标记的会话、`INJECTED_RESPONSE` 系统注入响应以及缺少有效会话或路径标识的请求，随后在归档前依次检查两类单轮限触发 `1` 次的防挂起条件：其一，悬空冒号单次补发仍仅限 Antigravity 主会话，当满足显式 `NO_TOOL_CALL`、`continuationActive` 为假且错误标记不为真，同时显式会话转录的末条非辅助有效记录确为无工具模型输出，经 `_ends_with_dangling_colon_outside_code` 先剥离引用块 `>` 与列表容器前缀再屏蔽代码围栏及行内反引号代码后仍以悬空冒号结尾时，按会话步号与本机文件锁单次返回 `{"decision": "continue", ...}`；其二，Antigravity、Codex 与 Claude Code 三端均检查零工具挂起承诺防空转条件，当本轮自最近用户输入或异步唤醒起点以来整轮零工具记录——Codex 与 Claude Code 要求 `transcript_path` 真实可读且定位到本轮用户起点，不可读或未定位时直接返回 `{}` 放行——且末段自然语言显式声称已启动定时器或已派发后台子代理等待结果时，复用本机文件锁单轮限触发 `1` 次拦截，Antigravity 返回 `{"decision": "continue", ...}`，Codex 与 Claude Code 在 `not stop_hook_active` 条件下返回 `{"decision": "block", ...}`。两类单次拦截触发当次均暂缓 `on-stop` 归档。未触发单次拦截时，一般终止原因及 `fullyIdle`、`continuationActive` 字段仅参与重复启动摘要计算而不作额外阻断条件；满足路径安全校验、历史配置 `enabled: true` 及 `cae_history.py` 归档脚本路径校验（POSIX 平台另行核验脚本与父目录属主及权限位）的主会话进入后台增量采集启动分支，在非阻塞文件锁、`30` 秒存活进程检查与 `2` 秒同摘要重复启动抑制保护下，以异步独立子进程调用 `cae_history.py on-stop`。
3. `runtime/history/` 仅依赖 L0 与标准库。`cae_history.py` 是命令行入口。归档与检索的核心实现分为 6 个平铺模块。
   - `history_core.py` 组织初始化、同步、会话结束采集与补建索引。`history_collect.py` 发现会话文件和数据库，合并 Codex 分片并采集规划附件。
   - `history_sources.py` 解析不同客户端的可见对话、工作目录和回执。`history_sanitize.py` 过滤隐藏内容并脱敏。
   - `history_store.py` 维护归档、云盘清单、递增批次序号与单文档索引更新。`history_query.py` 负责索引重建与中断恢复、全文检索和会话摘要分页。使用 `since --after <起始时间> --cwd <目录> --cursor <游标>` 查询，首页省略 `--cursor`，续页使用上一页的 `next_cursor`。
   - 另由 `history_schedule.py` 管理系统定时任务，`transcript_events.py` 识别结构化会话事件。本机采集、SQLite FTS5 全文索引和云盘同步分别报告状态，详见[私人历史库指南](private-history.md)。
4. `runtime/l2_interop/` 仅依赖 L0 与标准库。跨客户端调度分为 4 个平铺模块。
   - `peer_agent.py` 读取指令，调度子进程并执行 `--verify-cmd`。`peer_overlays.py` 生成各端命令、临时配置与权限限制。无头 Codex 执行时附加 `--no-subagents`、`--disable multi_agent_v2` 和 `--disable multi_agent`，配合 `UGUARD_PEER_DEPTH=1` 限制调用深度。
   - `peer_stream.py` 解析事件流，统计输入峰值、压缩和终止原因。`peer_worktree.py` 核对 Git 基线、暂存区和工作树，按归属决定回滚范围，并管理仓外回执目录。超出写入白名单时返回退出码 `3`，处置方式见[退出码约定](../template/skills/cae-interop/SKILL.md#退出码约定事件流统计与越界回滚)。
   - 配套工具中，`catalog.py` 与 `catalog_probe.py`（可执行文件定位、五端只读凭据检查及实时 `models` 子命令隔离探测）协同核对 `agy models`、`codex debug models`、`opencode models` 与本机推理挡位，`select_card.py` 生成离线选型卡（按点选型号生成携带 `--target`、`--model` 及适用 `--effort` 参数的命令）。`slice_budget.py` 流式计算提示词与文件行段的输入规模，`r6_verify.py` 复核原文件行号和无先验审查提示词。详见[跨客户端协作调度](../template/skills/cae-interop/SKILL.md)。
5. `runtime/axioms/` 负责形式化前提核验，仅依赖 L0 与标准库，禁止与 L1、L2、`history` 和 L3 交叉导入。`template/skills/{cae-numerical,cae-writing}/` 提供计算验证与写作规范。
   - `runtime/axioms/`（`cae_axioms.py`、`meta_audit.py`、`anchor_audit.py`、`panorama.py`）随 `cae-axioms` 与 `KernelMetaAudit.lean` 分发，基于固定版本 **Lean 4.36.0** `Init` 执行编译前原生解析器语法白名单扫描、全新临时目录纯源码重编、`trustLevel = 0` 内核重放、受限上下文结构体 `Ctx` 文法与非退化模型约束 `ND(c)` 校验、矛盾阻断优先序命题诊断、已提交补充前提合取子句逐项不可删减性分级、语法树级标识符一对一匿名重命名、交互终端 8 位随机挑战工作区外五文件 SHA-256（安全散列算法第 2 代 256 位）锁定摘要，以及单源复用 L0 标题规则的 `.cae/project_anchors.md` 四节基准文件检查，详见[形式化前提核验器使用说明](axiom-machine-guide.md)。
   - `cae-numerical`（`SKILL.md` 与 `references/verification-baseline.md`）与 `cae-writing`（`SKILL.md` 与 `references/*.md`）均仅提供文档，不附带 `scripts/` 目录。具体课题的定量计算验证直接在课题自身代码库中调用目标问题原始定义执行。
6. `runtime/l3_meta/` 与根目录 `install.py`（L3 顶层装配部署层）：仅导入标准库、L0–L2 与 `history`，以文件打包或独立子进程方式对接形式化核验模块与规范技能。包含可执行文件探测（`probe.py`，以过滤搜索路径列表剥离当前工作目录阻断同目录二进制劫持且不改写进程全局环境变量）、20 组合条件渲染与配置归属计算（`render.py`）、基于 `.user-guard-manifest.json` 与 `legacy_v7_hashes.json` 按路径及哈希摘要部署、无清单新路径冲突保护与安全卸载（`deploy.py`）、静态架构流程图导出（`runtime_panorama.py`）、接入 `catalog` 可用模型核对、`--no-subagents` 参数监控与跨侧布尔 `adaptation_ok is True` 判定的环境核查（`evolve.py` 与负责客户端顶层及无头子命令 `--help` 声明区语法状态机核查的 `evolve_help.py`），以及包含临时沙盒真实部署和脱离仓库 `PYTHONPATH` 自检的总控核验器（`charter_check.py` 与平铺卫生检查模块 `charter_hygiene.py`）。

## 二、客户端钩子事件约定（无 `PreToolUse`）

安装器动态枚举 `runtime/l1_continuity/` 的平铺脚本，将入口单独部署为 `hooks/uguard_hook.py`，其余脚本与 L0 的 `core.py`、空 `__init__.py` 一并放入 `hooks/_lib/`。模块重名时终止组装。文件权限和目录隔离由客户端原生沙箱执行。三端均不注册 `PreToolUse`，亦不设通用循环续接阻断；`Stop` 事件仅在两类情形下按本机文件锁单轮限触发 `1` 次防挂起拦截并暂缓当次 `on-stop` 归档：一是仅限 Antigravity 的显式 `NO_TOOL_CALL` 代码外悬空冒号单次 `continue` 补发（先剥离引用块 `>` 与列表容器前缀再匹配代码围栏及行内代码）；二是覆盖 Antigravity、Codex 与 Claude Code 三端的整轮零工具记录却在末段声称已启动定时器或派发后台子代理等待结果的单次防空转拦截。

| 客户端 | 注册事件 | 配置文件位置与运行行为 |
| --- | --- | --- |
| **Antigravity** | `SessionStart`、`PreInvocation`、`Stop` | 写入插件目录 `hooks.json` 的 `user-guard-lifecycle` 节点，采用相对路径 `./hooks/uguard_hook.py`；首次需要时读取 `.cae/project_anchors.md`，在新 `CHECKPOINT` 后提供压缩恢复摘要，多次压缩提醒仅写入 `metadata.user_markdown`。`Stop` 在显式 `NO_TOOL_CALL` 且末条无工具模型输出于引用块、列表前缀及代码外以悬空冒号结尾，或本轮自最近用户输入与唤醒起点以来整轮零工具记录却声称已启动定时器或派发后台子代理等待结果时，按本机文件锁单轮限 `1` 次返回 `{"decision": "continue", ...}` 并暂缓当次归档；其余情形非阻塞触发轻量历史采集并放行。 |
| **Codex** | `SessionStart`、`UserPromptSubmit`、`PostToolUse`、`Stop` | 写入 `~/.codex/hooks.json` 的 `hooks` 节点。普通 `SessionStart` 可加载课题基准，压缩或恢复后通过 `hookSpecificOutput.additionalContext` 提供摘要。`UserPromptSubmit` 记录用户原话，首次提交时检查基准加载状态，按需补入。`PostToolUse` 仅匹配 `request_user_input`，记录各题答复与备注。`Stop` 在 `transcript_path` 真实可读且定位到本轮用户起点、整轮零工具记录却声称已启动定时器或派发后台子代理等待结果且 `not stop_hook_active` 时，按本机文件锁单轮限 `1` 次返回 `{"decision": "block", ...}` 并暂缓当次归档（转录不可读或未定位起点时直接返回 `{}` 放行）；其余情形异步触发 `cae_history.py on-stop`。 |
| **Claude Code** | `SessionStart`、`UserPromptSubmit`、`PostToolUse`、`Stop` | 合并写入 `~/.claude/settings.json` 的 `hooks` 节点，保留个人钩子与供应商 `env`。`PostToolUse` 仅匹配 `AskUserQuestion`，记录用户答复。其余三个事件（含 `Stop` 整轮零工具挂起承诺的单次 `block` 防空转拦截与失败放行边界）与 Codex 作用相同。 |
| **DeepSeek Harness 与 OpenCode** | 无外部生命周期钩子 | 采用客户端原生上下文压缩与原生沙箱（OpenCode 依托 `opencode.json` 声明式权限与 `15%` 自动压缩余量缓冲区运行），日常按需调用五项受管技能与隔离只读角色。 |

渲染钩子命令时，可移植操作系统接口（Portable Operating System Interface，简称 POSIX）平台按需采用单引号字面量转义解释器与脚本路径（`shlex.quote`）以阻断反引号及 `$` 命令替换展开；Windows 平台上的 Claude Code `settings.json` 由 Git Bash 执行，统一采用不带 PowerShell `& ` 调用前缀的双引号正斜杠路径格式。

### 会话恢复、回执去重与外部状态清理协议

L1 会话钩子、`cae-history` 与 L2 状态目录共同遵循以下五项确定性模块级协议：

1. **候选课题基准定位与配额裁剪**：L1 钩子按 `.cae/project_anchors.md`、工作区根目录 `project_anchors.md` 顺序读取安全普通文件（拒绝符号链接与硬链接，单文件上限 `256 KiB`），采用首个可读且去除空白后非空的文件（首文件仅含空白字符时回退第二候选，两处均不可用时静默跳过且绝不自动创建 `.cae/`；若已选中的首文件仅含超出 `2,048` UTF-8 字节的非法超长单行标题而格式化为空串，运行期不回退第二候选且不计为待恢复来源，由 `audit-anchors` 静态检查拦截）。`cae-history` 则遍历两处候选路径分别归档可读文件，已存在文件读取失败时记录 `unreadable_project_document`（同步状态可记为 `partial`）。基准注入切片采用 UTF-8 替换解码读取，由 `format_project_anchors` 同时按 `2,048` 字符与 `2,048` UTF-8 字节上限裁剪（附加标题与分隔空行计入字节配额）：当规范化全文同时满足字符数与字节数预算时直接返回规范化原文；超出预算时先按出现顺序核算各节标题空间——若全部标题合计超出预算，则按序跳过单行超限标题并直接返回可容纳的标题列表；若标题均可容纳，则在满足各节合计预留阈值（按节数核算总剩余空间，不单独保证每节正文均获最低配额）的前提下分配首节标题前的前言（preamble，合计预留不足时整体舍弃前言），最后按第 2、3、4、1 节顺序分配正文余量，字节配额严重不足时可能仅保留可容纳的节标题而省略截断行号提示。
2. **恢复字符预算与检查点推进边界**：普通 `SessionStart` 首次注入课题基准书签时，要求扣除置顶告警后的剩余配额满足 `anchor_room >= 64`（不足 `64` 时暂缓本次书签注入，留待后续轮次补入）。完整恢复默认总预算为 Antigravity `7,600` 字符、Codex 与 Claude Code `8,000` 字符（`SessionStart` 支持载荷传入可大于默认值的正整数自定义字符预算，Antigravity `PreInvocation` 检查点恢复上限固定为 `7,600` 字符；当总预算 $B \ge 96$ 时，完整恢复的置顶回执告警块享有独立字符子配额 $\min\bigl(B,\thinspace 900,\thinspace \max\bigl(240,\thinspace \bigl\lfloor \frac{2B}{5} \bigr\rfloor\bigr)\bigr)$）。当存在待恢复实质来源（按已选中基准格式化结果非空、存在已记录用户原话、候选回执或最多 `8` 条孤立流日志判定；基准、原话、回执与孤立流日志均为空时，Codex 与 Claude Code 内联注入的默认会话提醒达到触发条件亦计入待恢复来源，而 Antigravity 会话提醒通过独立的 `metadata.user_markdown` 字段输出）但总预算 `< 96` 字符或未能装入除恢复包装头以外的任何实质内容块（含预算不足无法装入上述已触发的内联默认会话提醒），或存在置顶告警回执来源但整个置顶告警块零条装入时，钩子取消整次注入并保留待恢复检查点与原压缩计数（仅含节标题的非空基准块在未发生置顶告警因预算不足无法装入的情形下仍计作已装入实质块，无待恢复实质来源时正常推进检查点）。后台任务或子代理异步唤醒事件触发提交钩子时，跳过将载荷中残留的上一轮旧提示词重复记为新提交，仅提取会话转录中的新增真实用户轮次。用户原话 `.pending` 两阶段提交区分三类故障分支：先把合并后的原话原子写入 `.pending` 并更新待保存状态中的 `committed_uw_sha256`，若随后阶段状态文件保存失败，则恢复内存原摘要并尝试清理本轮 `.pending` 暂存文件后返回失败；若阶段状态文件保存成功而在原子替换正式原话文件时遇到 `OSError`，本次提交仍按已持久化摘要返回成功，由后续读取或追加从已确认提交的 `.pending` 文件恢复晋升；后续读取复查 `.pending` 时若遇非阻塞锁超时，无法立即晋升或清理磁盘暂存，但对首次核查已确认摘要匹配的已提交 `.pending` 仍可返回该暂存内容。若候选会话转录读取失败（含前序分片或中途读取异常），或具名会话发生锁超时与状态文件读写失败，钩子不覆盖既有状态文件且不输出未登记的恢复或告警文本，保留原计数与已报键集合。Antigravity 在已验证转录下双向同步检查点步号与读取游标，防止同一 `CHECKPOINT` 跨事件重复恢复。
3. **跨会话回执过滤、候选排序截断与稳定键跨轮去重**：会话状态文件 `phase_anchor/<sid>.json` 持久化记录会话启动时刻 `session_started_at`。在 Git 工作区中，早于本会话启动且早于当前 Git `HEAD` 提交时间戳（或距今超过 `7` 天）的历史磁盘回执在新建对话、侧边提问分支与压缩恢复中自动过滤，本会话启动后的回执以及当前 Git `HEAD` 提交之后的未结案回执完整保活。完整恢复与普通未压缩轮次均收集近期最多 `64` 条候选回执参与置顶告警筛选：仅终态且携带审查否决 `REJECT` 或有损压缩 `[COMPACTED]` 特征的回执生成置顶告警，排除 `running` 等非终态记录，同标识多份终态记录分别携带两类特征时合并保留双徽章；显式传入回执保持输入顺序，磁盘回执先按同一 `receipt_id` 或文件名主体合并多处副本（展示正文优先保留工作区外本机回执目录副本，同最高告警层级下合并记录是否含本机副本并取各副本最大修改时间），按候选上限截断时未告警条目优先于已告警条目保留，再按更高告警层级置顶、终态告警内含本机副本优先、各副本最大修改时间降序排列，普通无告警条目按各副本最大修改时间降序、修改时间相同时含本机副本优先排列。完整恢复的常规回执摘要小节对未置顶项按含告警徽章优先稳定排序展示最多 `5` 条，普通未压缩轮次单轮过滤已报键后按序尝试装入最多 `8` 条新增告警（单条超宽项跳过并继续尝试后续可容纳项，超长 `receipt_id` 截断显示标签）。会话状态持久化最多 `128` 项 `16` 位小写十六进制稳定键：具名回执（含缺失有效 `receipt_id` 但由磁盘回执文件名主体补全标识的条目）按 `receipt_id`、告警徽章集合与 `exit_code` 生成（本机原件与 `.cae/cloud_status` 终态投射三项一致时生成相同稳定键，同标识后续新增 `REJECT` 徽章时可补报）；仅在既无有效显式 `receipt_id` 亦无磁盘文件名主体标识时，按告警徽章、退出码与脱敏内容摘要生成匿名稳定键，终态告警记录升级替换同标识 `running` 或残缺占位。预算不足仅能展示双徽章回执其中一项徽章时，当轮仅记录已展示徽章键，剩余未报徽章在后续保留既有键表的普通未压缩轮次中保持待报资格，实际展示时机由当轮可用预算与排在前面的其他候选告警回执共同决定（若后续普通轮次按序处理该回执时预算充裕，则完整显示双徽章标签并登记完整组合键，此后不再重复展示）；完整恢复事件不过滤历史已报键，按当轮实际展示的置顶告警项重建稳定键集合。
4. **外部 SQLite 快照与超大库只读 URI 切换**：`core.readonly_sqlite_snapshot` 默认按主库、`-wal`、`-shm` 三文件合计 `512 MiB` 上限复制临时只读快照并执行 `PRAGMA quick_check(1)`，显式拒绝非空传统回滚日志 `-journal`。L1 与 `cae-history` 读取 Codex `thread_history_1.sqlite` 时，仅当主库、`-wal`、`-shm` 三文件合计严格超过 `1 GiB` 时切换至只读 URI 直连分支（该分支下若非空 WAL 缺失对应 `-shm` 则显式拒绝读取；L1 在快照与超限只读 URI 两条路径下对每个精确会话标识及匹配前缀范围的每类查询单次上限均为 `4,096` 行且不对同一结果集连续翻页，`cae-history` 在超限只读 URI 分支按游标分批读取）。
5. **工作区外三处状态目录自动清理**：三类清理器均在非阻塞劝告锁与保护窗口约束下按尽力方式运行——回执目录清理器（`peer_worktree.py` 的 `_prune_receipt_dir`）在流日志 `.stream.jsonl` 超 `7` 天、超 `16` 份或合计超 `32 MiB` 时执行清理，并对超过 `7` 天（且距最近修改逾 `1` 小时保护期、无对应 `.running.json`）的终态 `.final.json`、`.json` 与 `.md` 回执组（以及超 `7` 天或超 `16` 组的孤立 `.md`）执行对称淘汰，对 `7` 天内的终态回执保留最近 `128` 组并全程保护运行中任务及 `1` 小时内更新文件；离线选型卡清理超 `24` 小时未修改受管旧卡，计入新卡后对最近 `16` 张以外且距上次修改严格超过 `60` 秒的受管旧卡按数量清理；Lean 编译缓存加锁复核目录身份后清理空闲超 `120` 秒旧版本缓存与超 `600` 秒构建临时文件。

<a id="配置合并备份和恢复"></a>

## 三、资产归属、升级迁移与卸载

1. **四端隔离只读子代理卡片权限约束**：`template/_shared/agents_spec.json` 统一定义四张隔离只读子代理卡片（`readonly-auditor`、`readonly-collaborator`、`readonly-reader`、`readonly-clean`；DSH 使用内置只读子代理，不分发外部卡片），全部卡片均包含 `.vtk`、`.cgns`、`.h5` 等大型二进制数据或场文件止读保护，其中 `readonly-clean` 保持领域无关：
   - Antigravity：四卡均显式声明 `subagent: true`、`mainAgent: false`、`inheritMcp: false` 并移除联网工具 `search_web`，`readonly-clean.md` 额外声明 `inheritCustomizations: false`；`plugin.json` 仅保留官方公开顶层字段。
   - Codex：渲染为 TOML（Tom's Obvious Minimal Language）配置格式，`sandbox_mode = "read-only"`，不预设固定模型型号，直接继承父会话选定模型。
   - Claude Code：`disallowedTools` 完整禁用 `Write`、`Edit`、`MultiEdit`、`NotebookEdit`、`Bash`、`Agent`、`WebFetch`、`WebSearch` 八项工具，设置 `maxTurns: 35`（`readonly-clean.md` 启用 `omitClaudeMd: true`）。
   - OpenCode：四张只读卡均在 `permission` 中设置 `grep: deny`，防止通过内容搜索绕过文件读取限制。各卡拒绝写入与命令执行并显式拦截 `*.env*`、`*.pem`、`*.key` 敏感文件读取（仅放行 `*.env.example` 示例模板），`readonly-clean.md` 在 `permission` 中设置 `skill: deny`。
2. **非破坏性配置合并与宿主文件保护**：
   - 规则文件使用 `<!-- user-guard:managed:start -->` 与 `<!-- user-guard:managed:end -->` 划定受管区段，合并与卸载均完整保留区段外用户自定义正文。
   - Antigravity 官方默认自动启用已安装插件，安装与升级对宿主机 `~/.gemini/config/config.json` 与 `~/.gemini/config/mcp_config.json` 保持零写入、零创建；卸载仅在既有宿主配置包含旧版遗留 `user-guard` 键时定向剥离该键。
   - Claude `settings.json` 与钩子配置文件合并更新及卸载剥离时仅替换单一受管钩子命令，保留供应商环境变量与用户个人钩子；凡含换行符、引号外输入输出重定向（如追加 `2>>`）、管道、进程替换、单引号外未转义命令替换或逻辑连接符的复合 Shell 钩子命令，均按用户自定义命令原样保留。Codex `config.toml` 仅在缺失 `hooks` 时非破坏性补齐 `hooks = true`（若用户已显式配置既有 `hooks` 值如 `hooks = false` 则原样保留不覆盖，支持遗留 `codex_hooks` 原位无损迁移），卸载时按归属元数据仅回退安装器新增的受管区段。
   - OpenCode 的受管结构默认值、已退役默认模型项剥离与子代理深度迁移按下文[OpenCode 配置归属与恢复](#opencode-配置归属与恢复)执行。
3. **升级、预演与卸载共用的路径与哈希精确清理及无清单冲突保护**：
   - 已部署客户端通过 `.user-guard-manifest.json` 记录当前版本受管文件的相对路径与 SHA-256 摘要；针对无清单历史环境及已退役历史资产（包含旧版 Claude Code 与 OpenCode `commands/{grill-me,review,clean-review,peer-card,self-check}.md`、Antigravity `skills/self-check/SKILL.md`、五端跨目录复制的 `skills/cae-interop/references/author-inquiry-checklist.md` 及 V7 静态词表文件），升级、预演（`--audit-upgrade` 与 `--dry-run`）和卸载（`--uninstall`）**三条路径统一调用同一哈希校验器**。
   - 校验器同时比对 `runtime/l3_meta/legacy_v7_hashes.json` 中的静态历史 SHA-256 集合与跨平台路径槽位 LF 归一规范化模板（`canonical_templates`，兼容 POSIX `shlex.quote` 单引号、Git Bash 双引号与 Windows PowerShell `& "..."` 路径格式，对历史 `commands/*.md` 先校验末尾独立行 `<!-- user-guard:managed-command -->` 标记再还原单一脚本或清单路径槽位比对全文 LF SHA-256）。若拟写入的纯受管独立路径在磁盘上已存在不同字节内容的同名文件，且该相对路径既不在既有受管清单也不在 `legacy_v7_hashes.json` 与 `canonical_templates` 中，安装器显式抛出 `ValueError` 中止操作，拒绝覆盖用户自建同名笔记；缺失清单回退卸载时，仅在磁盘文件字节与当前现役渲染产物完全一致或命中历史哈希记录时才允许删除，凡用户改写或不同内容的自建同名文件均原样保留；仅当已退役文件被精确回收且目录变空时，才自动移除空的子目录。
   - 指定 `--runtime-only` 时仅安装 `cae-interop` 与 `cae-history`，同步裁剪全局规则与 Antigravity 插件建议提示词中的 `cae-axioms`、`cae-numerical`、`cae-writing` 引用，并按同一哈希归属原则精确回收未改动的受管技能文件（保留 `*.local.*` 与用户修改文件）。
   - 云盘同步目录隔离：私人云盘同步客户端须排除 `.gemini/`、`.codex/`、`.claude/`、`.dsh/`、全局 `.config/opencode/`（或自定义 `OPENCODE_CONFIG_DIR`）、项目级 `.opencode/`、OpenCode 本机数据目录、`.git/`、`.agents/subagent_receipts/`、`state/receipts/`、本机回执目录、历史状态根目录与 `.integration-evidence/`。
4. **只读一致性检查**：`install.py --audit-upgrade` 比对预期渲染产物、待回收历史遗留项与磁盘实装文件，全程不修改磁盘配置。Windows 联动 WSL（Windows Subsystem for Linux，适用于 Linux 的 Windows 子系统）时一并核查 `summary.all_aligned`、`wsl_all_aligned` 与 `dual_side_aligned`。

### OpenCode 配置归属与恢复

升级前请先备份 `opencode.json` 与同目录下的 `.user-guard-opencode.json`，确认两份文件来自同一时点。**若曾使用早期版本迁移过用户自设的顶层 `subagent_depth: 1`，请先核对迁移前备份**：旧清单可能将该同值字段记为安装器新增，未核实前应暂停卸载，不得仅凭字段值等于默认值推断归属。

安装器当前维护的现役受管结构默认表**仅包含 6 项通用结构默认键**（`$schema`、`share: "disabled"`、`warming: false`、`experimental.subagent_depth: 1`、`compaction.auto: true`、`compaction.buffer: "15%"`）以及禁用内置上下文限制插件的配置项 `-opencode.provider.openai-context-caps`，**不再向用户 `opencode.json` 写入任何具体模型型号**。早期版本曾写入的 21 条 `providers.*` 默认模型与供应商协议叶子已全部迁入已退役默认模型只读表，在升级合并（`build_opencode_ownership`）、按归属清单卸载（`strip_opencode_config_with_ownership`）以及无清单回退比对（`merge_opencode_config(strip=True)`）三处统一执行**供应商协议元数据原子保留规则**：

1. 先剥离归属受管且值仍等于已退役默认模型原值的 `providers.<prov>.models.<model>.*` 模型叶子；若 `models` 子对象变空且不在 `preserved_empty` 保护集合中，则移除空 `models` 键（若用户已手动删空或移除整个 `providers.<prov>.models`，同步清除陈旧的 `preserved_empty` 空容器归属以免残留空供应商协议字段；对 `compaction.buffer` 等 6 项通用默认键亦仅在用户未配置时补入，完整保留用户既有自定义 `buffer` 值）。
2. 检查 `providers.<prov>` 下是否仍存在用户保留的非空 `models`（或受 `preserved_empty` 保护的空 `models`），或存在用户自行添加的非受管兄弟键（如 `apiKey`、`options`、自定义 `compatibility` 子键等）：**只要存在任一保留模型或非受管兄弟键，即整组保留该供应商的 `package`、`baseURL`、`env` 与 `compatibility` 协议元数据**，防止因剥离共享协议字段导致用户自定义模型无法启动；仅当该供应商下已无任何保留模型且无非受管兄弟键、且全部协议元数据仍为受管原值时，才一并移除该供应商条目（并在顶层 `providers` 变空且不在 `preserved_empty` 时移除空 `providers`）。
3. 升级路径同步将已退役的 21 条历史 `providers.*` 路径移出 `.user-guard-opencode.json` 的 `added_paths`。用户自配的 `mcp`、`model`、自定义 `providers` 与其他 `experimental` 字段全程完整保留。

| 原配置及归属情形 | 升级与卸载时的处理行为 |
| --- | --- |
| 用户自配顶层 `subagent_depth`，新位置为空 | 将原值迁移至 `experimental.subagent_depth`，即使等于 `1` 亦保留用户归属；卸载时保留迁移后的字段。 |
| 归属清单记有历史受管 `providers.*`，用户未添自定义项 | 升级或卸载时自动剥离未改动的退役模型与空供应商块；若用户在同一供应商下新增了自定义模型或 `apiKey` 等字段，则整组保留该供应商协议元数据。 |
| 两处 `subagent_depth` 用户值冲突，或字段类型非法 | 立即中止合并并报错，提示先核对备份与用户配置。 |
| 缺失 `.user-guard-opencode.json` 归属清单 | 卸载时仍校验 JSON 结构合法性；格式错误时中止报错，校验通过时原样保留 `opencode.json` 不误删文件。 |
| 归属清单损坏、schema 版本不匹配或字段格式非法 | 立即中止操作以供核实原清单；即使 `opencode.json` 已不存在，亦不直接删除无法识别的清单文件。 |

归属清单记录是否由安装器新建文件（`created_file`）、实际补入的受管叶子路径（`added_paths`）、是否补入受管插件（`added_plugin`）以及用户原有的空容器路径（可选 `preserved_empty`）。卸载时仅当 `created_file: true` 且剥离受管项后整个配置对象为空时，才删除 `opencode.json`。

### 候选版本与发布验收

发布审校按[封版前四阶按需审校规程](../AGENTS.md#封版前四阶按需审校规程)依次开展。日常提交前依次运行总纲核验、两张静态流程图 `--check` 一致性校验、分片预算、引用行号与测试等价性检查器 `check_test_equivalence.py` 自检、全套标准库单元测试、14 项变异测试（含未变异基线预检）及固定版本 Lean 4.36.0 的 23 组夹具核验；正式封版前继续完成架构与规范一致性复核、专业书面语终校与获批后的双侧实机验证。

仓库根目录 `.integration-evidence/` 下的私有验收记录，须满足已被 Git 忽略且未纳入版本跟踪、路径非符号链接且硬链接计数为 `1`，方可免于列入公开资产许可清单。

[持续集成工作流](../.github/workflows/ci.yml)在 Windows 与 Ubuntu 环境中分步校验 `install.sh` 与 Windows PowerShell 5.1 `install.ps1`（含 UTF-8 BOM（Byte Order Mark，字节顺序标记）与 `Parser::ParseFile` 静态语法检查）、总纲八项规范、两张静态 SVG 流程图、`KernelMetaAudit.lean` 编译与正反向夹具内核重放、`slice_budget.py` 与 `r6_verify.py` 自检、五客户端隔离新装（断言零生成已退役的 `commands/`、`skills/self-check`、`skills/cae-interop/references/author-inquiry-checklist.md` 与 `skills/cae-numerical/scripts`）与干净卸载、无 Lean 环境下的 `--runtime-only` 精简部署（断言仅保留 `cae-interop` 与 `cae-history`）、全套单元测试及工作树洁净状态。封版前对照[双侧实测与封版发布核查表](author-inquiry-checklist.md#4-双侧实测与封版发布核查表)核对脱敏、许可证与版本号一致性。

### 安装副本中的许可与归属声明

`install.py`（`runtime/l3_meta/deploy.py`）在部署时自动将仓库根目录的 `LICENSE`（Apache License 2.0）与 `NOTICE` 复制至 Antigravity 的 `user-guard` 插件根目录以及五客户端各自受管的每项技能根目录（`skills/cae-interop/`、`skills/cae-history/`，以及完整模式下的 `skills/cae-axioms/`、`skills/cae-numerical/`、`skills/cae-writing/`）。该随附范围仅说明安装器写入的受管文件位置，不影响使用者在各自课题目录独立编写的程序源码、公式推导与实验数据；单独抽离或再分发本仓库组件时，仍须核对实际交付文件并保留相应的许可与归属声明。
