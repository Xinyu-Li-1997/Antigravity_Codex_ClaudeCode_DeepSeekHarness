# 架构设计、共有生命周期钩子与运维参考

本文面向配置仓库维护者、安全审计人员与排查门禁行为的工程师，集中说明底层原语单源、真包化调度内核、单入口生命周期钩子、声明式安装、上游维护规程与精确卸载步骤。快速入门见 [仓库总说明](../README.md)，日常研发与四端原生模式见 [日常工作流指南](workflow-guide.md)。

![固定机制层、动态配置层与双通道派工架构](assets/architecture-overview.svg)

## 一、总体架构、唯一原语单源与真包化模块表

全仓核心仅依赖 Python 3.11+ 标准库。Antigravity、Codex 与 Claude Code 的会话钩子由单入口 `uguard_hook.py` 按事件拉起短生命周期单进程，读写 JSON 后立即退出，不常驻内存；DeepSeek Harness 当前处于 `no_lifecycle_hooks`，由原生文件沙箱与外部快照保障边界。唯一可选常驻进程是 Claude Code 本地回环路由 `router.py`（仅绑定 `127.0.0.1`、`::1` 或 `localhost`，健康接口仅表明进程存活，不代表账户余额充足）。

### 1. 唯一底层安全原语单源与 `_lib/` 单向分层

全仓基础安全原语统一收敛于 [uguard_core.py](../template/user-guard/hooks/_lib/uguard_core.py)，消除各子系统重复实现导致的漂移风险：

- **原语覆盖范围**：提供符号链接与 Windows 重解析点判定（精确区分链接、目录联接与云占位符等安全标签），以及拒绝外部硬链接与祖先链链接校验的原子写盘（文本写入前先归一化 `\r\n` 防止双重回车，Windows 下精确识别同一同步根目录的 `.tmp.driveupload` 与 `.tmp.drivedownload` 暂存硬链接并通过临时文件原子替换解耦）。同时统一实现跨平台咨询文件锁（防目录逃逸与锁替换；Windows 下在展开 8.3 短路径、保留 `Volume{GUID}` 卷标识并统一大小写后，将云盘同步目录与四端用户配置目录内的 `.lock` 自动隔离映射至 `%LOCALAPPDATA%/user-guard/locks/`）。其余原语涵盖严格 LF（`0x0A`）分帧 JSONL 读取、`fleet_profile.local.json` 覆盖层合并与递归 `hook_safety` 只紧不松夹紧（含 `event_wall_timeout_sec`），以及跨平台一致的 UTF-8 POSIX 字节序路径排序。
- **跨端镜像分发约定**：`install.py` 通过单源清单构造器将 `uguard_core.py` 统一镜像至三端 `hooks/_lib/`、四端（含 DSH）`_harness/` 与 `_axiom_lib/`，以及启用路由时的 `~/.claude/router/`。上述镜像全部纳入 `--audit-upgrade` 漂移核查；各宿主加载器均取消无上界父目录遍历，仅校验受控安装布局与仓内非链接基准路径。
- **`hooks/_lib/` 严格单向零循环依赖**：
  - `fs_safety.py`：精简为向后兼容转发门面，全部底层能力委托给同级 `uguard_core.py`。
  - `transcript_adapter.py`：仅向下依赖 `uguard_core.py`，统一提供物理文件快照（`FileSnapshot`）、严格 LF 增量与尾窗读取（含读后 `fstat` 核验与尾窗首行保护）、内容块防御归一化、全量会话身份绑定校验与单事件进程内有界缓存。
  - `hook_io.py`：仅向下依赖 `uguard_core.py`，提供 `PreToolUse` `8 MiB` UTF-8 字节上限载荷读取、fail-closed 失败响应构造、`handoff/policy.json` 全祖先链链接校验与轻量 CLI 参数预扫，使 `status_guard.py` 无需反向导入 `uguard_hook.py`。
  - `process_guard.py`：直接经 `uguard_core.py` 读取 `hook_safety`，不依赖上层钩子脚本。该模块按生命周期事件应用默认墙钟上限（`PostCompact` 与 `UserPromptSubmit` 为 `8 s`，`PreToolUse` 与 `Stop` 为 `12 s`，`SessionStart` 与 `PreInvocation` 为 `25 s`），在写出正常 JSON 前执行原子 `disarm()`，超时保护响应写出后直接调用 `os._exit()` 杜绝双份输出。
  - `shell_lex.py` 与 `adaptive_policy.py`：分别承载跨平台 Shell 词法拆壳与按窗口规模缩放恢复及交接阈值。

### 2. 真 Python 包化的 `cae_harness.py` 与 `_harness/` 子模块

[cae_harness.py](../template/user-guard/skills/cae-harness/scripts/cae_harness.py) 作为零 `compile()`、零 `exec()` 的真 Python 包门面：在进程级导入锁保护下，先对自身脚本、祖先目录、`_harness/`、引导文件与全部子模块执行符号链接和重解析点校验，再通过物理路径 `spec_from_file_location` 直接装包（杜绝 `sys.path` 首项伪造劫持），并按职责拆分为以下 13 个内部子模块：

| 子模块（`_harness/`） | 核心职责 |
| --- | --- |
| `_facade.py` | 线程安全运行时门面绑定与并发工作线程上下文透传，兼容单测对顶层符号的覆写 |
| `_uguard.py` | 轻量化原语加载器，优先读取同级 `uguard_core.py`，仓内回退至 `hooks/_lib/` 并保留等强度降级实现 |
| `config.py` | 全局常量、回执 Schema、动态配置合并与跨平台路径及 WSL 互操作工具 |
| `catalog.py` | 模型目录解析、P0 点名锁定、任务风险升挡、执行画像与额度冷却门禁 |
| `drivers.py` | 构造四端原生 CLI 参数和隔离环境。Codex 续接复用首轮参考目录，DSH 向原生 CLI 传入暂存目录的 `--add-dir` 及已核实的会话 ID |
| `worktree.py` | 可写流工作树隔离（`git_worktree` / `temp_copy`）、缓存环境隔离、仓库顶层统一加锁冲突检测与四阶段逆序回滚原子回写 |
| `observability.py` | 将四端的进展事件放入有界队列，由单个写线程更新 `live` 快照和逐流 JSONL 轨迹，供 `status`、`trace`、`wait` 查询 |
| `engines.py` | 进程树监督、JSON 流解析、跨工作区 `--ref-files` 镜像暂存（`.cae_ref_inputs/`）、纯思考空输出单次只读收口、软硬超时 Schema 抢救与引用核验 |
| `upstream_audit.py` | 上游专属审计：SVG 像素几何检查（自动安全跳过无像素尺寸的响应式 SVG）与版本标签同步核验 |
| `grounding.py` | 零黑名单词法事实核验（含字节语义精确分数跨单位容量比对）与跨格式文档卫生检查 |
| `reconcile.py` | 统一基线冻结、行段并集与客户端义务结算、消费批次 `delivery_outcome` 与严格 `gate` 终态判定并输出变更核对表 |
| `read_plan.py` | 读前双维度尺寸评估、超大文件连续行段切分、`--emit-spec` 导出与跨端覆盖核对（`cross-check`） |
| `dispatch.py` | `task`、`audit`、`gate`（含验收后快照越界复核、未回写补丁抢救与连续同因失败止损）、`plan`、`batch`（含 `delivery_outcome` 归约与波次联动）、`followup` 与 CLI 主入口 |

轨迹分页以字节为游标，每页上限为 64 KiB。队列达到容量时以 `dropped_events` 记录丢弃数，判断交付仍以最终回执和宿主改动为准。续接前，执行器核对工作目录、执行变体和已保存的会话历史。DSH 还核对历史文件头中的会话 ID 与工作目录，身份不符便停止续接。

WSL 调用 Windows CLI 时，PowerShell 监督进程先加入本次运行独占的 Windows 作业对象，再启动工作进程。监督进程在工作进程退出、输出管道排空后发布完成凭据。需要强制回收时按作业对象终止并核查活动进程数，包装进程提前返回零而缺少完成凭据时，执行器报告失败。

### 3. 全仓顶层模块分工与双工作区隔离

| 模块与路径 | 适用范围 | 核心职责 |
| --- | --- | --- |
| [rules/AGENTS.md](../template/user-guard/rules/AGENTS.md) | 通用 + 上游 | `R0–R11` 全局规则唯一模板；含 `@client` 条件裁剪块并做静态闭合与作用域校验，安装时保留用户自定义尾段 |
| [agents_spec.json](../template/_shared/agents_spec.json) | 上游规范源 | 三端只读代理（`readonly-reader`、`readonly-auditor`、`readonly-collaborator`）的统一语义源，由离线单测核验三端模板一致 |
| [fleet_profile.json](../template/user-guard/skills/cae-harness/fleet_profile.json) | 通用 + 上游 | 公共动态配置源：维护 `roles`、`native_agent_profiles`、`runtime_tunables`、`client_capability_baselines`、`subscription_matrix` 与 `capability_ledger`，叠加不进 Git 的同级 `fleet_profile.local.json` |
| [cae_harness.py](../template/user-guard/skills/cae-harness/scripts/cae_harness.py) 与 `_harness/` | 通用 + 上游 | 真包化跨端无头调度与四项离线核验总控，见上表 13 个子模块分工 |
| [skills/cae-writing/](../template/user-guard/skills/cae-writing/SKILL.md) | 通用 | 按需学术写作与改稿规范：按体裁分册指导论文、专著、报告与审稿回复，严守保密边界，零常驻钩子 |
| [skills/cae-axioms/](../template/user-guard/skills/cae-axioms/SKILL.md) | 通用 | 点名触发的带类型相继式核验、有限解释求值和 Lean 证明绑定，并保留双档状态机、ROM、组合账本及净室 `packet_replay`，零常驻钩子 |
| [uguard_hook.py](../template/user-guard/hooks/uguard_hook.py) | 通用 + 上游 | 三端统一单入口钩子调度器：启动早期按事件安装自保护，懒加载串联四个事件处理脚本，每事件仅启 1 个短进程，合并保留 `systemMessage` 与 `additionalContext` 并保护 Codex `Stop` `continue: false` 硬停机 |
| [user_words.py](../template/user-guard/hooks/user_words.py) 与 `hooks/_lib/` | 通用 + 上游 | 三端轨迹去噪、预写发布意图（`.<sid>.pub_intent.json` + 单调 `generation`）事务归档与双窗口助手回复归档；底层能力下沉至 `_lib/` |
| [session_context_loader.py](../template/user-guard/hooks/session_context_loader.py) | 通用 + 上游 | 恢复与调用前门禁：常态零注入；压缩后单调合并已核实原话、按会话绑定核验解冻轨迹换文件身份、迭代有界回建旧档防递归溢出与未闭合围栏吞轮次，回补实质子代理摘要与未决票据总览 |
| [status_guard.py](../template/user-guard/hooks/status_guard.py) | 通用 + 上游 | 工具执行前门禁：硬守卫 `R4` 写边界、有预算 AST 扫描的 `run_workflow`、流式多槽并发外部续租、`apply_patch`、`manage_task(send_input)`、外部票据与裸调 CLI；支持非交互 `tty=False` 与 `GIT_PAGER` 放行只读 `git` 查询 |
| [reply_repeat_guard.py](../template/user-guard/hooks/reply_repeat_guard.py) | 通用 + 上游 | 回合结束门禁（无头子进程跳过）：严格隔离确定性硬门禁与软语义启发式提醒，合并 `stdout`、`stderr` 与 `tool_result` 全字段拦截测试失败谎报，候选深拷贝写盘成功后再提交内存状态 |
| [handoff_gate.py](../template/user-guard/hooks/handoff_gate.py) | 通用 + 上游 | 长会话分级交接门禁：三端有钩子端默认 `advisory`，原生 `PreToolUse` 锁前零刷盘只读快通道，手动 `/compact` 独立计数，Claude 压缩精确防双计，Antigravity 保护活跃 `/goal` |
| [install.py](../install.py)、`install.ps1`、`install.sh` | 上游专属 | 声明式 `InstallPlan` 多端裁剪同步、先注后清提交序、`--uninstall` 精确卸载、零写盘 `--audit-upgrade` 体检及云端技能导出合入 |
| [fleet_state.py](../template/user-guard/skills/fleet-evolve/scripts/fleet_state.py) | 上游专属 | 核验 `upstream_config_repo` 身份，维护提案审批锁、跨平台 UTF-8 POSIX 字节序 `core_sha256` 校验锁与重启重入锁 |
| [router.py](../template/claude/router/router.py)、[ccswitch_admin.py](../template/claude/router/ccswitch_admin.py) | 通用 + 上游 | 本地回环 `/v1/messages` 分流（非回环上游强制 HTTPS、日志脱敏、401/403 刷新缓存）及带在线备份与覆盖合并的 CC Switch 切卡 |

`workspace_mode` 依据工作区或祖先目录是否同时包含 `install.py` 与 `template/user-guard/plugin.json`，自动区分 `upstream_config_repo`（上游配置仓）与 `general_project`（通用课题仓）。独立运行的 `fleet_state.py` 在通用目录未传 `--repo` 时返回 `not_upstream_config_repo`（退出码 `2`）。

## 二、动态配置源与两阶段可用性检查

可用性核查分为互不干扰的两阶段：

1. **维护期联网评估（`fleet-evolve`）**：联网核查客户端与模型变化，消费 `--audit-upgrade` 产出的四端 `capability_matrix` 与 `evolution_signals`，经用户审定后更新 `subscription_matrix` 或本机 `fleet_profile.local.json`，并将刷新时间记入 `capability_ledger`。
2. **派工前纯离线复查（`cae_harness.py plan`）**：默认仅核查本机可执行文件、凭据、本地回环路由、Codex 滚动占用、有效期内 Antigravity 额度缓存（`cae_usage_cache.json`，超 `agy_usage_cache_ttl_sec` 回退未知）、CC Switch 卡片计费与冷却记录。需要更新 Antigravity 实时余量时，可在 `probe`、`assess` 或 `plan` 显式传 `--refresh-usage` 或 `--discover-models`，通过零 Token 的 `agy usage --json` 写回缓存。窗口达 `quota_warn_percent` 输出非阻断 `quota_warning` 提醒分流，达 `quota_block_percent` 则熔断避让。

`fleet_profile.json` 的顶层配置结构如下（测试可用 `CAE_FLEET_PROFILE` 与 `CAE_FLEET_PROFILE_LOCAL` 隔离覆盖）：

| 配置分区 | 核心键名 | 工程作用 |
| --- | --- | --- |
| `roles` | `orchestrator`、`math`、`code`、`review`、`fast` 候选、推荐挡位与短板隔离 | 动态配置五个角色槽位，常驻文档仅引用配置键与角色名 |
| `native_agent_profiles` | 四端主模型策略、原生模式清单 `native_modes`、只读代理与钩子协议 | 描述各端原生代理机制，区分 DSH 的 `no_lifecycle_hooks` 与 `native_file_sandbox` |
| `client_capability_baselines` | `tested_cli_version`、`version_alert_policy`、`adapted_native_modes`、`probe_watch_signals`、`deferred_or_excluded_capabilities` | 维护四端协议与模式基线，驱动 `--audit-upgrade` 只读探针与工作流指南漂移信号 |
| `subscription_matrix` 与 `capability_ledger` | 客户端与模型启停开关、单一真相窗口、额度方案与刷新时间戳 | `enabled: false` 全局跳过；本机私有停用或选卡可在 `fleet_profile.local.json` 覆盖 |
| `runtime_tunables.compaction_recovery` | 四端 `per_client` 预算、`recent_subagent_window`、`min_substantive_subagent_chars`、`subagent_head_ratio` | 固定保留最新一条子代理返回，其余择优保留实质结论并按窗口规模缩放 |
| `runtime_tunables.handoff_thresholds` | 四端 `default_mode`（默认 `advisory`）、压缩次数、轨迹体积、读图阈值与收尾预算 | 统一温和提醒策略，支持在有钩子端显式切至 `enforce` 或 `off` |
| `runtime_tunables.loop_guards` | `hook_safety`（含 `event_wall_timeout_sec`，本机只紧不松）、`reply_repeat`、`status_guard`、`lifecycle_log` | 防止钩子超时或内存失控，分级隔离确定性门禁与启发式提醒 |
| `runtime_tunables.headless_dispatch` | `persist_sessions_by_default`、`soft_timeout_ratio`、`wrapup_min_sec`、`followup_default_effort`、`default_gate_max_rounds`、分后端内联与并发上限 | 统一控制持久化会话、超时收口与抢救、续接降挡及快照过滤 |
| `runtime_tunables.dispatch_confirmation` | 流数、文件数、Token、超时分界、`ticket_ttl_sec`、`agy_usage_cache_ttl_sec`、`quota_warn_percent`、`quota_block_percent` | 控制外部无头轻重任务分界、票据有效期、Antigravity 额度缓存时效及滚动窗口预警与熔断阈值 |

## 三、全通道确认票据与三端单入口钩子机制

人工硬锁由管理员在调度宿主配置。Windows 通过系统公共应用数据目录定位 `cae-harness/human_locks.json`，Linux 和 WSL2 使用 `/etc/cae-harness/human_locks.json`。四端启动、续接、额度回退和宿主回写都受这侧的策略限制。DSH 的原生工具依靠文件沙箱与操作系统权限。Windows 与 WSL2 分别维护各自的策略。

共享原语校验策略文件和目录的权限、链接与文件身份。策略存在却无法核验时，受限操作被拒绝。有效内容的摘要标识策略代次，同一控制会话分别记录已提醒和已同步的代次。观察记录不授予执行权限。隔离工作树在仓库锁内写入宿主之前再次读取策略，因此验收通过和允许回写可以有不同结果。

![会话确认、压缩恢复与完成核验流程](assets/lifecycle-and-verification.svg)

### 1. 跨端票据门禁与同端原生编排解耦

`cae_harness.py plan` 落盘 `<ticket_id>.json` 与 `<ticket_id>_card.md`（未传 `--plan-dir` 时按调用端隔离目录落盘），生成 3 句话 `chat_brief` 与精简交接片段；多路跨端流共享同族模型时附带独立性提醒。执行期三端 `status_guard.py` 分层执行四项检查：

1. **硬拦截裸调无头 CLI**：经 `_lib/shell_lex.py` 拆壳识别环境变量前缀、`cmd /c`、`powershell -EncodedCommand`、`bash -lc`、`wsl`、`sudo`、`timeout` 与 `manage_task(send_input)`。命中 `codex exec`、`claude -p`、`dsh --profile headless`，以及 `agy task`、`agy -p`、`--print`、`--prompt` 与 `--input-format stream-json` 时一律拦截。
2. **硬核验外部重负载票据**：轻任务在阈值内静默放行；重负载校验当前会话有效 `APPROVED` 票据的 `--plan-dir`、`--isolation`、`--write-scope` 子集及 `--verify-cmd` 一致性（`followup` 继承原回执属性）。
3. **同端原生编排无摩擦共存**：同端只读多路子代理、Antigravity 用户显式原生斜杠编排与原生子代理会话直接放行；Antigravity 与 Claude 未获指示启动可写多代理返回宿主 `ask` 确认；明确非交互 `tty=False` 或分页禁用（`GIT_PAGER` 优先于 `PAGER` 且无显式分页参数）时放行只读 `git log`、`diff` 与 `show`。
4. **全程守卫工作区写边界**：覆盖文件写删、`apply_patch`、`manage_task(send_input)` 及内联 Python 与 `run_workflow` 静态 AST 扫描（引入硬预算、按对象标识记忆化、超长字符串前置截断与容器默认参数深拷贝防污染，超限安全收敛为 `<AST_BUDGET_LIMIT>`）。外部写入续租核对采用 `512 KiB` 分块流式 LF 扫描（上限 `16 MiB`）与 16 槽有界待批队列，强绑定调用标识、规范化工具名与外部目标，失败状态单调不可翻转。

### 2. 三端单入口钩子热路径、防双计与协议映射

| 防护阶段 | 对应入口与核心机制 |
| --- | --- |
| **会话恢复与调用前** | `uguard_hook.py` 驱动 `session_context_loader.py`、`handoff_gate.py` 与按需延迟加载的 `reply_repeat_guard.py`：常态零注入；压缩后单调合并原话并回补实质子代理摘要与未决票据；`PostCompact` 与 `SessionStart(compact)` 经 `_reconcile_claude_compactions` 统一锁定边界，覆盖手动 `/compact`、预刷盘先到与重复投递，杜绝 Claude 自动压缩漏计或双计 |
| **新指令提交时** | `uguard_hook.py` 驱动 `handoff_gate.py`（Antigravity 在 `PreInvocation` 核对）识别交接、暂缓与中英文 `/goal` 取消口令；Codex 与 Claude 同步执行轻量跨轮空白交付检查并与交接上下文去重合并（无异常零注入，不改动 `hooks.json` 字节） |
| **工具执行前** | `uguard_hook.py` 驱动 `status_guard.py` 与 `handoff_gate.py`：`handoff_gate.py` 为原生 `PreToolUse` 提供**加锁前零扫盘零刷盘只读快通道**，校验祖先链无链接、策略有效（默认 `policy.json` 不遮蔽本机 `fleet_profile.local.json` 的 `enforce` 覆盖）与状态结构完整且无待核对槽时直接返回 `{}`；慢路径仅在语义状态实质变化时写盘 |
| **回合结束时** | `uguard_hook.py` 串联 `handoff_gate.py` 与 `reply_repeat_guard.py`（已形成 Codex `continue: false` 硬停机或 `block` 后先注册墙钟超时保护 JSON 再跑次级核验，并合并双方 `systemMessage`）；**确定性硬门禁与软语义提醒严格隔离**，软启发式解析异常仅记日志不中断硬不变量；合并 `stdout`、`stderr` 与 `tool_result` 全字段拦截测试失败谎报，候选深拷贝落盘成功后再提交内存状态 |

| 客户端 | 全局目录与宿主协议边界 |
| --- | --- |
| **Antigravity** (`agy`) | 同步至 `~/.gemini/config/plugins/user-guard`（不含 `fleet-evolve`）；窄匹配 `PreToolUse` 跳过纯只读检索与界面工具，4 类事件统一走 `uguard_hook.py`；默认 `advisory` 交接 |
| **Codex** (`codex`) | 同步至 `~/.codex`；`hooks.json` 5 类事件每事件 1 个 `uguard_hook.py` 进程，策略仅落 `hooks/state/handoff/policy.json`（在 `advisory` 与 `enforce` 间切换不改写 `hooks.json` 字节，保护 `[hooks.state]` 信任哈希）；`PreToolUse` 覆盖 `Bash` 并按 fail-closed `deny` 拦截，其余写边界由系统沙箱与 `default_permissions` 保障 |
| **Claude Code** (`claude`) | 同步至 `~/.claude`；向 `settings.json` 合并 5 类单进程 `uguard_hook.py` 事件并同步 `ccswitch_admin.py`；只读代理通过 `disallowedTools`、`permissionMode: dontAsk` 与 `maxTurns` 实现平台级硬化 |
| **DeepSeek Harness** (`dsh`) | 同步裁剪版 `~/.dsh/AGENTS.md`（剔除伪钩子与只读代理条款）与三项课题技能，不改动 `.credentials.yaml`；如实标明 `no_lifecycle_hooks` 与 `native_file_sandbox` |

### 3. 事务归档发布、跨会话串话拦截与防冻结不变量

- **预写发布意图与原子前滚（`user_words.py`）**：Codex 与 Claude 原话归档经统一事务发布器写入隐藏预写意图文件（`.<sid>.pub_intent.json`）与单调代次（`generation`）；若正文落盘后清单未提交即发生中断，后续追加轮次先核验全来源覆盖再原子前滚提交并清除意图，同时严格拒绝来源缺失、旧档不可读或手工篡改覆写。
- **全量会话串话阻断（`transcript_adapter.py`、`user_words.py`、`session_context_loader.py`）**：Claude 与 Antigravity 逐行扫描单条记录的全部会话标识别名，拒绝符号链接并无条件校验 `projects/` 轨迹文件名；检出跨会话串话立即清零候选输出并阻断归档覆写与上下文注入，保留既有已验证归档。
- **轨迹换身份解冻与迭代有界回建（`session_context_loader.py`）**：Antigravity 轨迹文件更换物理身份时，先核验会话绑定与覆盖关系，验证通过即自动刷新身份解冻归档；旧档回建采用迭代式有界扫描，在防止长会话递归溢出与指数分支爆炸的同时，安全兼容正文未闭合代码围栏而不放松防伪造校验。
- **短句纠正区分与超预算裁定优先**：三端共用格式器 `build_compaction_system_message` 先识别短句纠正与撤回，再匹配完整且已核实的回指肯定；超预算时优先保障最新用户指令、近期已核实裁定与归档路径行可读，双窗口助手回复与用户原话物理隔离落盘。

## 四、离线核验引擎与单分片预算公式

`cae_harness.py` 提供四项纯离线、零模型调用、四端通用的确定性工具：

### 1. 零黑名单事实核验与文档卫生守卫（`check-grounding`）

- **词法事实核验（`--strict`）**：扫描源码、配置、`.lean`、`.bib` 与 `NOTICE` 构建标识符、CLI 选项、字节容量阈值与双字词干集合，覆盖 `.md`、`.tex`、`.rst` 与 `.svg`。容量基准仅采集具备字节或内存语义的声明并排除非字节计数，统一按精确分数跨 `KiB`、`MiB`、`GiB` 等价核验，逐行拦截无依据参数、文件名、陌生缩写与伪阈值。
- **通用文档卫生守卫（`--doc-hygiene`）**：跨格式检查本地图件引用（`broken_local_media_ref`）与空壳定理（`unproved_theorem_shell`）。同时拦截 Markdown 计数失步（`count_structure_mismatch`）、补丁超长句与连续斜杠串（`runon_patch_sentence`、`slash_chain`）、跨 3 份及以上文档复读（`cross_doc_duplication`）、入口页体积与符号约束，以及由 `upstream_audit.py` 提供的 SVG 排版几何守卫。

### 2. 读前分片、跨端核对与变更核对

- **`read-plan`**：同时按安全输入 Token 预算、带行号内联字节上限与非内联工具分页读取预算（`exceeds_tool_read_budget`）评估体积，超大文件按结构切分为带重叠的连续行段并保留 `file_line_ranges`，标记跨片边（`cross_shard_edges`）并输出保守波次清单与可选 `--emit-spec`。
- **`cross-check`**：基于计划分母输出覆盖矩阵、全端共同盲区（`shared_blind_spots`）、保留原文的严重度分歧（`severity_divergent`）及 `r6_source_check_list` 原文件行号清单。
- **`reconcile`**：支持手工运行与重负载完工自动触发，落盘至 `<plan_dir>/reconcile/<run_id>_reconcile.md`（不污染业务仓）；优先消费批次 `delivery_outcome` 确定性归约字段，按行段区间并集与要求客户端结算审阅义务，并严格核验 `gate` 终态与宿主回写状态（未提交隔离改动不混入宿主 `changed_files`）。

### 3. 单分片安全输入预算公式（`_execution_budget`）

`subscription_matrix.models` 按各客户端实际生效活跃窗口记录。设 `input_budget_safety_ratio` 为安全系数 $\alpha$ ， $W_{\text{selected}}$ 为声明窗口， $p_{\text{eff}}$ 为本地目录有效窗口百分比（缺省 `100`）， $W_{\text{compact}}$ 为适用的自动压缩上限（未设上限时取 $C_{\text{plan}} = W_{\text{eff}}$），单分片安全输入预算按下式计算：

$$
W_{\text{eff}} = \left\lfloor W_{\text{selected}} \times \frac{p_{\text{eff}}}{100} \right\rfloor, \quad C_{\text{plan}} = \min(W_{\text{eff}},\, W_{\text{compact}}), \quad B_{\text{input}} = \left\lfloor \alpha C_{\text{plan}} \right\rfloor
$$

未声明整数窗口的模型回退使用 `unlisted_window_fallback_tokens`。

## 五、声明式安装、上游维护、本地路由与精确卸载

### 1. 声明式 `InstallPlan`、安全提交序与零写盘体检

- **声明式规划与先注后清提交序**：`install.py` 先在内存完成全部路径边界校验、符号链接检查、规则解析合并与 CC-Switch Schema 预检，构建不可变声明式 `InstallPlan` 后再执行写入。Codex 与 Claude 钩子同步严格按 **写入脚本与 `_lib/` → 提交 `handoff/policy.json` 与注册表（`hooks.json` 与 `settings.json`） → 注册表成功后再清理退役脚本、`__pycache__` 与废弃锁文件** 的顺序推进，避免中途失败导致注册表悬空。
- **自定义规则无损保留与严格幂等**：Antigravity 安装于独立插件目录，不改动 `~/.gemini/GEMINI.md`。其余三端规则同步统一解析标准章节 `## 工具与运行环境` 及受管 `R10.` 与 `R11.`，不仅保留后续二级标题尾段，也无损保留章内追加的自定义条目及首次接管的无标准标题文件，并将冲突编号迁为 `L1.`、`L2.`（跳过 CommonMark 代码围栏），同步后严格零漂移。镜像同步全程保留用户本机 `fleet_profile.local.json`。
- **零写盘 `--audit-upgrade` 与双轨信号**：`audit_upgrade_status` 拆分为 11 项单一职责只读子函数并在严格零写盘作用域内运行（CC-Switch 纯只读元数据未命中时不建临时目录也不拉起子进程），显式输出 `summary.evaluated_clients`、`summary.skipped_clients` 与互不混扰的双轨建议：
  - **运维阻断轨（`summary.recommended_actions`，共 20 项，决定 `summary.all_aligned`）**：
    - 模板同步（4 项）：`sync_antigravity_plugin`、`sync_codex`、`sync_claude`、`sync_dsh`；
    - 模型与清单检查（5 项）：`review_antigravity_models`、`fix_antigravity_manifest`、`refresh_codex_model_catalog`、`sync_codex_model_defaults`（体检兼容交互端 `ultra` 等全量合法挡位，同步默认模型时保持非委派最高挡 `max`）、`sync_claude_model_defaults`；
    - Codex 安全与隔离（2 项）：`review_codex_hook_trust`（含历史残留 `orphan_entries` 孤儿槽位识别）、`fix_codex_package_isolation`；
    - Claude 路由与别名（4 项）：`fix_claude_fallback_alias`、`review_claude_router_primary`、`sync_cc_router`、`start_cc_router`；
    - CC Switch 卡片与数据库（4 项）：`disable_ccswitch_prompts`、`align_ccswitch_card`、`inspect_ccswitch_schema`、`review_ccswitch_schema`；
    - 活跃范围配置可读性（1 项）：`repair_unreadable_configs`；
    - 当 `cross_side_status.dual_side_sync_required` 为 `true` 时，须在 Windows 与 WSL2 两侧分别同步。
  - **演进信号轨（`summary.evolution_signals`，不影响日常 `all_aligned`）**：含 `evolve_dsh_hard_hooks`、`evolve_<client>_capabilities` 与 `update_mode_workflow_guide`；Antigravity 钩子事件按内置 `hooks.md` 核验并同步 `plugin validate` 实测结果。

### 2. 上游维护（`fleet-evolve`）与跨平台 `core_sha256` 校验锁

上游 `fleet-evolve` 严守 `cae-axioms` 第 2E 层的经验观测与反身约束：仅常驻只读四端探针与元配置提案或只读工单，硬禁静默改写主体代码层，审计结论封顶 `VERIFIED_NO_T`。

`fleet_state.py` 仅从纳入清单的 `template/user-guard/hooks/_lib/uguard_core.py` 加载共享原语，并对核心清单路径统一按 **UTF-8 编码的 POSIX 相对路径字节序** 排序计算 `core_sha256`（覆盖全部核心脚本、安装脚本、钩子、规则、代理模板、技能资产、路由与测试），确保 Windows 与 WSL2 双侧摘要逐字节一致。涉及重启更新时，依次通过 `record-pass1`、`verify-pass2` 与 `clear --verified --readback-done` 归位；终审拒绝清除未过期活跃提案、活跃 `AWAITING_MASTER_RELOAD` Pass 2 重启锁及损坏状态文件。

### 3. 全链路自动脱敏与本地回环路由

`install.py --audit-upgrade` 与 `cae_harness.py` 自动擦除用户主目录名、私网 IPv4/IPv6、API Key、带凭据或查询参数的 URL、常见令牌前缀、PEM 私钥与精确费用字段；`router.py` 与 `user_words.py` 写日志前同样脱敏且不记录正文。

Claude Code 默认同步 `~/.claude/hooks/ccswitch_admin.py`，传 `--with-cc-router` 时另同步 `~/.claude/router/`（含 `uguard_core.py`）。常用命令如下（Windows 使用 `python -B -X utf8` 与反斜杠，WSL2 与 Linux 使用 `python3 -B -X utf8` 与 `/`；两侧均保留双引号内的 `$HOME`）：

```powershell
python -B -X utf8 "$HOME\.claude\hooks\ccswitch_admin.py" status
python -B -X utf8 "$HOME\.claude\router\router.py" --config "$HOME\.claude\router\router.json"
python -B -X utf8 "$HOME\.claude\hooks\ccswitch_admin.py" switch-card "<目标卡片名称>" --dry-run
python -B -X utf8 "$HOME\.claude\hooks\ccswitch_admin.py" switch-card "<目标卡片名称>" --require-router-alive
```

切换直连卡片可省略 `--require-router-alive`；真实切卡或清理 CC Switch 旧记录前，由 `ccswitch_admin.py` 自动创建 `.bak-before-*` 在线备份。

### 4. 交接模式切换与按文件名精确卸载

- **切换或关闭 Codex 与 Claude Code 长会话交接门禁**：在 `advisory` 与 `enforce` 间切换仅更新 `hooks/state/handoff/policy.json`，保持 `hooks.json` 与 `settings.json` 字节不变以保护 Codex 信任哈希。切至 `off` 时，除更新 `policy.json` 外还会移除 `PostCompact` 与 `UserPromptSubmit` 托管事件，Codex 须重新执行 `/hooks` 确认信任：
  ```powershell
  python -B -X utf8 install.py --app codex --codex-handoff-mode off
  python -B -X utf8 install.py --app claude --claude-handoff-mode off
  ```
- **一键精确卸载命令（`install.py --uninstall`）与手动清理对照**：推荐直接运行声明式精确卸载命令，自动剥离受管插件、受管钩子条目、只读代理与 `AGENTS.md` 及 `CLAUDE.md` 标准头段，同时完整保留用户自定义规则尾段、自定义钩子、MCP 服务、`.codex/skills/.system` 内置技能与 SQLite 状态库（如需保留私有覆盖文件，卸载前先备份 `fleet_profile.local.json`）：
  ```powershell
  python -B -X utf8 install.py --uninstall --dry-run   # 预演待移除的受管路径
  python -B -X utf8 install.py --uninstall             # 执行受管资产精确卸载（可配 --app 指定单端）
  ```
- **手动按托管文件名核对清单**（切勿直接删除整个 `hooks/` 或使用 `readonly-*` 通配符以免误删自建脚本与代理）：
  1. **Antigravity**：备份 `~/.gemini/config/plugins/user-guard/skills/cae-harness/fleet_profile.local.json`（如有）后，删除 `~/.gemini/config/plugins/user-guard` 与 `~/.gemini/antigravity/plugin_data/user-guard`。
  2. **Codex 与 Claude Code 托管钩子及 `_lib/`**：仅按文件名删除 `hooks/` 下的 `uguard_hook.py`、`user_words.py`、`session_context_loader.py`、`status_guard.py`、`reply_repeat_guard.py`、`handoff_gate.py`（Claude 另含 `ccswitch_admin.py`）。同时删除 `hooks/_lib/` 下的 `__init__.py`、`uguard_core.py`、`fs_safety.py`、`shell_lex.py`、`adaptive_policy.py`、`process_guard.py`、`transcript_adapter.py` 与 `hook_io.py`。随后按需清理停用的 `hooks/state/`、`hooks/logs/`，以及 Windows 本机锁目录 `%LOCALAPPDATA%\user-guard\locks\`（确认无活跃会话后）。
  3. **托管代理、技能与可选路由**：仅按文件名删除 `~/.codex/agents/` 下的 `readonly-auditor.toml`、`readonly-collaborator.toml`、`readonly-reader.toml`，以及 `~/.claude/agents/` 下的三份同名 `.md` 文件。如需保留私有覆盖，请先备份 `fleet_profile.local.json`，再删除各端 `skills/` 下的 `cae-harness`（含 `_harness/uguard_core.py`）、`cae-writing`、`cae-axioms`（含 `_axiom_lib/uguard_core.py`）与旧版残留 `fleet-evolve`。若曾启用本地路由，再另删 `~/.claude/router/`（含 `router.py`、`router.json` 与 `uguard_core.py`）。
  4. **宿主注册表与顶层规则文件**：从 `~/.codex/hooks.json` 与 `~/.claude/settings.json` 移除托管钩子项；`~/.codex/AGENTS.md`、`~/.claude/CLAUDE.md` 与 `~/.dsh/AGENTS.md` 若无自定义内容可直接删除，若有个人尾段则仅删去标准 `R0–R11` 至 `## 工具与运行环境` 章节。

## 六、按需公理审查与纯核 Lean 4 校验架构

[cae-axioms](../template/user-guard/skills/cae-axioms/SKILL.md) 复用本仓库纯 Python 3.11+ 标准库工程基线，不挂载常驻会话钩子，也不重复实现模型客户端；全部模块纳入 `install.py` 四端分发与 `fleet_state.py` `core_sha256` 校验。

![按需公理审查与硬状态机架构](assets/axiom-machine-architecture.svg)

### 1. 模块边界与条款级单向无环法典

- **正交单向无环图（DAG）**：公理分册严守 `frozen (0, 1) -> evolving (2M | 2E) -> project (3)` 拓扑。[layer0-sequent-kernel.md](../template/user-guard/skills/cae-axioms/references/layer0-sequent-kernel.md) 与 [layer1-math-computation.md](../template/user-guard/skills/cae-axioms/references/layer1-math-computation.md) 构成冻结形式基线。[layer2m-rational-mechanics.md](../template/user-guard/skills/cae-axioms/references/layer2m-rational-mechanics.md) 承载正测度连续介质与抛物耗散算子签名。[layer2e-epistemology-reflexive.md](../template/user-guard/skills/cae-axioms/references/layer2e-epistemology-reflexive.md) 按需承载经验确认与混合纤维不可分边界，文献索引见 [references/layer-citations.md](../template/user-guard/skills/cae-axioms/references/layer-citations.md)。
- **新核与兼容入口**：[axiom_kernel.py](../template/user-guard/skills/cae-axioms/scripts/axiom_kernel.py) 组织静态类型检查、端口复合、有限解释求值及前提赤字报告；[axiom_gate.py](../template/user-guard/skills/cae-axioms/scripts/axiom_gate.py) 继续承担既有 `core`、`cae` 案卷、ROM 判据、`portfolio` 与 `packet_replay`，其原有验收条件持续生效。

### 2. 新核的模型求值与对象证明

新核使用声明数据描述有限解释，由本机受信求值器检查论域、运算表和公式。项目提供的 Python 脚本不进入执行流程。顶层 `finite_model` 为正向有限证据提供统一绑定，`proof.kind=finite_model` 的结论以 `VERIFIED_IN_FINITE_MODEL` 记录，并附解释摘要。该结果的适用范围为绑定的有限解释。

目标反模型必须使原声明前提全部成立且目标结论不成立。某个中间步骤被击穿时，报告 `REFUTED_DEPENDENCY` 表示当前依赖链失据，最终命题仍可能有独立证明。单个有限解释无法确立未受限论域上的全称有效性，解释内验证与通用相继式证明分别记账。

项目 Lean 工件须指明文件及定理。系统从待证相继式构造期望类型，再生成接受该定理的绑定见证，随后调用现有 Lean 编译与真内核审计。只有目标证明实际成立时才可输出 `KERNEL_VERIFIED`。标准签名库的编译成功、项目定理名称存在或结构检查通过，均不能替代此项证据。

### 3. 现役状态机不变量与净室 `packet_replay`

- **单源严格 Schema、分档禁区与前驱哈希链**：拒绝未知键、重复 JSON 键、布尔值充当整数与字符串隐式转布尔；`non_formalized_zones` 按 `--profile core` 与 `cae` 严格隔离，每次推进重算 `stage_digest`（含 `structured_issues`）与 `immutable_conflict_history` 哈希链并持跨平台文件锁落盘。
- **双哈希精准失效与冲突吸收态**：每个受控见证文件同时记录 `raw_sha256` 与 `\r\n -> \n` 归一化的 `normalized_sha256`。第 $k$ 关源码漂移仅使第 $k$ 关及下游转入 `STALE_INVALIDATED`；`HALT_ROOT_CONFLICT`、`HALT_CLOSURE_CONFLICT` 与 `HALT_VV_CONFLICT` 绝不因文件漂移解锁，仅开放 `rebase_ontology` 与 `downgrade_claim` 出边，冲突派生子单永久锁定 `ORIGINAL_UNSAT_DOWNGRADED_OR_REBASED`。
- **净室复演与票据强绑定**：`export-packet` 剥离主会话自评结论，输出分支无关的固定盲审模板与 `blobs`，并排除案卷自身以防触发文件树漂移。升格 `VERIFIED_*` 需经支持 `--clean-room` 的后端（`codex`、`claude` 或 `dsh`；单装 Antigravity 最高止步 `STRUCTURE_PASSED`）。`verify-replay` 在副本上完整验签绑定当前 `packet_sha256` 的 `APPROVED` 票据、成功态变更核对记录（默认核验完整 32 位 `run_id`）、零改动净室回执与逐关盲推断言后再原子落盘，绝不自动执行包内命令；含实跑探针时须显式传 `--allow-probe-exec`，且 `exhaustive_domain` 探针须输出 `verified_domain` 清单逐元素核验。

### 4. 现役 Lean 4 门禁与真内核重放

- **静态预检硬短路**：剥离注释、原始字符串与字符字面量并保留插值字符串内嵌代码，逐词法拦截不安全原语与元编程指令（`sorry`、`sorryAx`、`admit`、`axiom`、`unsafe`、`partial`、`opaque`、`implemented_by`、`extern`、`csimp`、`initialize`、`run_cmd`、`native_decide`、`macro_rules`、`elab_rules`、`#eval`、`#reduce` 等）。静态预检、原生与 WSL2 真内核三层统一校验本地模块身份（拒绝保留名 `Init`、禁名与含点号非法模块文件）并共用 `Init` 及本轮合法同目录源码模块白名单，仅在首个声明前独占行放行 `set_option autoImplicit false` 并核验零前提 `Nonempty` 见证。
- **受控真内核编译与重放（`--run-lean` / `--wsl-lean`）**：内置目录真内核校验锁定黄金版本前缀 Lean `4.36.x`（失配报 `GOLDEN_BASELINE_VERSION_MISMATCH` 拒绝静默跳过），锁验 `KernelAudit.lean` SHA-256 并将已验签源码直接写入本次隔离临时目录以消除验签与读取竞态。编译 `.olean` 前先对受审模块按 `import` 依赖执行确定性拓扑排序（循环导入显式拦截），在洁净临时目录与隔离 `LEAN_PATH` 中完成编译，随后在禁用初始化器的环境中执行 `Kernel.Environment.replay`，核对源码头与 `.olean` 导入一致并拦截带索引归纳类型。逐常量核查 `collectAxioms` 闭包属于 `{propext, Classical.choice, Quot.sound}`，以及四份现役内置骨架全部 139 条公开定理、44 项定义体与 17 项结构或归纳类型的黄金哈希锁。现役内置骨架与标准签名库均零 Mathlib、零 Lake，Windows 与 WSL2 可独立校验。
