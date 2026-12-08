# 架构设计、共有生命周期钩子与运维参考

本文面向配置仓库维护者、安全审计人员与排查门禁行为的工程师，集中说明“**四端通用纯标准库 CLI 验证底座 + 按大版本低频锚定单端主力**”两层解耦架构、唯一底层安全原语、真包化弹性调度内核、三端精简薄钩子、受管围栏声明式安装与精确卸载步骤。快速入门见 [仓库总说明](../README.md)，日常研发与“一主三专”实战流程见 [日常工作流指南](workflow-guide.md)。

![固定机制层、动态配置层与双通道派工架构](assets/architecture-overview.svg)

## 一、两层解耦总体架构、唯一原语单源与模块分工

全仓核心仅依赖 Python 3.11+ 标准库。顶层架构将**跨 Agent 通用的纯标准库 CLI 验证底座**与**宿主薄钩子适配层**严格解耦。第一层验证器在 Antigravity、Codex、Claude Code、DeepSeek Harness、云端 Linux 沙箱与跨平台 CI 中完全一致运行。第二层薄钩子由单入口 `uguard_hook.py` 在有钩子三端按事件拉起短生命周期单进程，读写 JSON 后立即退出且不常驻内存。DeepSeek Harness 处于 `no_lifecycle_hooks`，由原生文件沙箱与 CLI 验证底座保障边界。唯一可选常驻进程为 Claude Code 本地回环路由 `router.py`（仅绑定 `127.0.0.1`、`::1` 或 `localhost`）。

### 1. 唯一底层安全原语单源与 `_lib/` 单向分层

全仓基础安全原语统一收敛于 [uguard_core.py](../template/user-guard/hooks/_lib/uguard_core.py)，消除多处重复实现带来的漂移风险：

- **原语覆盖范围**：提供符号链接与 Windows 重解析点判定（区分链接、目录联接与云同步占位符标签），以及拒绝外部硬链接与祖先链链接的原子写盘（兼容同一云盘同步根目录的 `.tmp.driveupload` 与 `.tmp.drivedownload` 暂存硬链接）。同时统一实现跨平台咨询文件锁：在 Windows 下展开 `8.3` 短路径并保留 `Volume{GUID}` 卷标识后，将云盘同步目录与四端配置目录内的 `.lock` 自动映射至 `%LOCALAPPDATA%/user-guard/locks/`。其余原语涵盖严格 LF（`0x0A`）分帧 JSONL 读取、`fleet_profile.local.json` 覆盖合并、`hook_safety` 只紧不松夹紧与 UTF-8 POSIX 字节序路径排序。
- **跨端镜像分发约定**：`install.py` 通过单源清单构造器将 `uguard_core.py` 镜像至三端 `hooks/_lib/`、四端（含 DSH）`_harness/` 与 `_axiom_lib/`，以及启用路由时的 `~/.claude/router/`，全部纳入 `--audit-upgrade` 漂移核查。
- **`hooks/_lib/` 严格单向零循环依赖**：
  - `fs_safety.py`：向后兼容转发门面，全部底层能力委托同级 `uguard_core.py`。
  - `transcript_adapter.py`：仅依赖 `uguard_core.py`，提供物理文件快照、严格 LF 增量与尾窗读取、内容块归一化、全量会话身份绑定校验与单事件有界缓存。
  - `hook_io.py`：仅依赖 `uguard_core.py`，提供 `PreToolUse` `8 MiB` UTF-8 字节上限载荷读取、fail-closed 失败响应构造与 `handoff/policy.json` 祖先链校验。
  - `process_guard.py`：按事件应用墙钟上限（`PostCompact` 与 `UserPromptSubmit` 为 `8 s`，`PreToolUse` 与 `Stop` 为 `12 s`，`SessionStart` 与 `PreInvocation` 为 `25 s`），正常输出前原子 `disarm()`，超时保护写出后直接 `os._exit()`。
  - `shell_lex.py` 与 `adaptive_policy.py`：分别负责跨平台 Shell 词法拆壳与按活跃窗口规模自适应缩放恢复及交接阈值。

### 2. 第一层 CLI 验证底座与第二层真包化 `_harness/` 子模块

[skills/cae-harness/scripts/](../template/user-guard/skills/cae-harness/scripts/) 同时承载独立纯标准库 CLI 验证器与零 `compile()`、零 `exec()` 的真包化调度器：

- **独立纯标准库 CLI 验证器**：
  - [coverage_gate.py](../template/user-guard/skills/cae-harness/scripts/coverage_gate.py)：读取 JSON 交付矩阵契约，确定性校验 `cases × methods` 覆盖率、`active_batch_id` 现役数据代次标签一致性（拒绝跨代与已取消支线混引）以及 PNG、PDF、SVG 图件非空与非纯白有效像素。
  - [release_gate.py](../template/user-guard/skills/cae-harness/scripts/release_gate.py)：在打标发版前确定性核验干净工作树、`HEAD` 与远端目标分支提交哈希一致、四处版本真源（`plugin.json`、`CHANGELOG.md`、`CITATION.cff`、`update-cc-switch-wsl.sh`）一致、标签未占用及远端跨平台 CI 必需作业全绿。
  - [cloud_handoff_guard.py](../template/user-guard/skills/cae-harness/scripts/cloud_handoff_guard.py)：负责云盘交接批次出站 UTF-8 无 BOM、LF 换行、NTFS 合法路径、二进制拦截与凭据脱敏预检（`preflight`）及压缩恢复盘点（`resume-check`）。
- **真包化 [cae_harness.py](../template/user-guard/skills/cae-harness/scripts/cae_harness.py) 与 13 个 `_harness/` 子模块**：在进程级导入锁下先完成祖先链与子模块非链接校验，再按物理路径装包：

| 子模块（`_harness/`） | 核心职责 |
| --- | --- |
| `_facade.py` | 线程安全运行时门面绑定与并发工作线程上下文透传 |
| `_uguard.py` | 轻量化原语加载器，优先加载同级 `uguard_core.py`，仓内回退 `hooks/_lib/` 并保留等强度降级实现 |
| `config.py` | 全局常量、两维平面与工作树枚举、确定性退出码表、标准回执与 `.tex` 限长禁代写 `PAPER_COMPACT_*` Schema、构建缓存忽略集与隔离兼容引擎选路 |
| `catalog.py` | 模型目录解析、P0 点名锁定、任务风险升挡、执行画像与额度冷却门禁 |
| `drivers.py` | 四端原生 CLI 参数构造（含 `agy` 只读 `--mode plan` 与 `codex` `resume`/`--ephemeral` 互斥）、`supports_streaming_stall_watchdog` 流式能力声明及零宿主指令泄漏净室隔离 |
| `worktree.py` | 可写流工作树隔离（`git_worktree` 与 `temp_copy`）、只读 Git 子模块探测与无链接镜像、`--smoke-cmd` 零 Token 前置冒烟预检（含只读缓存父目录自动解锁）与四阶段逆序回滚原子回写 |
| `observability.py` | 严格分离流式实质进展（`is_lease_progress`）与握手告警，通过单写线程维护 `live` 快照、逐流 `traces/` 及脱敏分层进度黑板 `board/` |
| `engines.py` | 进程树监督、流式心跳滑动续租与停滞熔断、`_validate_schema` `maxLength` 硬校验、净室同次调用内 85% 软催收（排除本地假 UUID）与退出即焚解耦，以及独立预算零碰撞 `Fresh Successor Synthesis Turn`（`delivery_mode="successor_relay"`） |
| `upstream_audit.py` | 上游专属审计：SVG 像素几何检查与版本标签同步核验 |
| `grounding.py` | 零黑名单词法事实核验、文档卫生检查、`--mode paper` 论文去脚手架与同行空证明偏移检测，以及 `--diff-ref`、`--before` 科学数值与定理环境守恒门禁 |
| `reconcile.py` | 统一基线冻结、消费批次 `delivery_outcome`、核验 `gate` 真终态（含 `verify_dirty_worktree`）并输出对账表 |
| `read_plan.py` | 读前双维度评估、按语法与 `.tex` 章节边界的行段切分（`micro_shard_readonly_files`）、`--emit-native-workflow`（`sharded` 与 `heterogeneous-boost` 模式）静态可核验脚本生成及跨端 `cross-check` |
| `dispatch.py` | 两维平面与失败关闭净室矩阵、同端无头 `agy` 嵌套拦截、超阈值只读目标自动微片化与票据级 SHA-256 检查点续跑、`.tex` 全链路紧凑 Schema 继承、`batch --retry-failed` 防漂移补跑、双围栏副产物分级、草稿补丁抢救与独立 `<run_id>_bill.md` 主入口 |

### 3. 全仓顶层模块分工与双工作区隔离

| 模块与路径 | 适用范围 | 核心职责 |
| --- | --- | --- |
| [rules/AGENTS.md](../template/user-guard/rules/AGENTS.md) | 通用 + 上游 | `R0–R11` 精简全局规则唯一模板；以 `<!-- user-guard:managed:start/end -->` 受管围栏包裹并含 `@client` 条件裁剪块，同步与卸载无损保留用户前后自定义内容 |
| [agents_spec.json](../template/_shared/agents_spec.json) | 上游规范源 | 三端只读代理（`readonly-reader`、`readonly-auditor`、`readonly-collaborator`）统一语义源 |
| [fleet_profile.json](../template/user-guard/skills/cae-harness/fleet_profile.json) | 通用 + 上游 | 公共动态配置源：声明 `epoch_primary_client`、`roles`、`native_agent_profiles`、`runtime_tunables`、`client_capability_baselines`、`subscription_matrix` 与 `capability_ledger`，叠加不进 Git 的 `fleet_profile.local.json` |
| [cae_harness.py](../template/user-guard/skills/cae-harness/scripts/cae_harness.py)、`coverage_gate.py`、`release_gate.py` | 通用 + 上游 | 第一层四端通用 CLI 验证底座与第二层真包化跨端弹性无头调度总控 |
| [skills/cae-writing/](../template/user-guard/skills/cae-writing/SKILL.md) | 通用 | 三工件物理隔离学术写作与改稿技能（立意漏斗提纲、完整前提事实卡、干净上下文整篇执笔），零常驻钩子 |
| [skills/cae-axioms/](../template/user-guard/skills/cae-axioms/SKILL.md) | 通用 | 冻结保护的带类型相继式核验、有限解释独立求值、Lean 4 签名库、内核审计驱动与双档状态机，零常驻钩子 |
| [uguard_hook.py](../template/user-guard/hooks/uguard_hook.py) | 通用 + 上游 | 三端统一单入口钩子调度器：按事件安装墙钟自保护，串联四个精简事件脚本（含 Codex 与 Claude 首轮 `UserPromptSubmit` 锚点注入）并保护 Codex `Stop` `continue: false` 硬停机 |
| [user_words.py](../template/user-guard/hooks/user_words.py) 与 `hooks/_lib/` | 通用 + 上游 | 三端轨迹去噪、预写发布意图事务归档、沿非链接父链寻根及 `/teamwork` 绑定回溯加载 `.cae/project_anchors.md`、受保护 `active_teamwork_bindings.json` 登记与重负载账本读写 |
| [session_context_loader.py](../template/user-guard/hooks/session_context_loader.py) | 通用 + 上游 | 首轮与恢复门禁：三端主会话及无 `USER_INPUT` 子代理首秒单次幂等注入课题三行锚点（`CAE_HARNESS_DEPTH` 净室严格零注入），常态轮次零注入，压缩后置顶恢复锚点、原话、子代理摘要与未决票据 |
| [status_guard.py](../template/user-guard/hooks/status_guard.py) | 通用 + 上游 | 精简确定性工具前门禁：纯内存跨机 UNC 拦截、fail-closed `deny_read_paths` 与 `deny_write_paths`、双源鉴权 `/teamwork` 单项目子目录放行、目录 `Cwd` 防父级串租、支持 `run_workflow` `Args` 静态校验的线性 AST 扫描、外部重负载持票与发布确认 |
| [reply_repeat_guard.py](../template/user-guard/hooks/reply_repeat_guard.py) | 通用 + 上游 | 精简回合结束门禁：专注空输出追回、单测失败防谎报、外部重负载四状态防谎报与按 `run_id` 至多一次温和提醒（`settled_with_warning` 永不死锁） |
| [handoff_gate.py](../template/user-guard/hooks/handoff_gate.py) | 通用 + 上游 | 长会话分级交接门禁：默认 `advisory`，原生 `PreToolUse` 锁前零刷盘只读快通道，禁写 `.system_generated` 内部路径，保护活跃 `/goal`、`/swarm` 与 `/teamwork` 协调态（`isNativeOrchestratorActive`） |
| [install.py](../install.py)、`install.ps1`、`install.sh` | 上游专属 | 声明式 `InstallPlan` 多端裁剪同步、受管围栏合并与 `--uninstall` 精确剥离（保留 `fleet_profile.local.json`）、零写盘 `--audit-upgrade` 及云端技能导出合入 |
| [fleet_state.py](../template/user-guard/skills/fleet-evolve/scripts/fleet_state.py) | 上游专属 | 核验 `upstream_config_repo` 身份，维护覆盖根级治理文件的跨平台 UTF-8 POSIX 字节序 `core_sha256` 校验锁，并在 `clear --verified --readback-done` 执行 `check-grounding` 与 `cae-axioms` 静态黄金锁双核子进程硬验 |
| [router.py](../template/claude/router/router.py)、[ccswitch_admin.py](../template/claude/router/ccswitch_admin.py) | 通用 + 上游 | 本地回环 `/v1/messages` 分流与带在线备份的 CC Switch 卡片管理 |

`workspace_mode` 依据工作区或祖先目录是否同时包含 `install.py` 与 `template/user-guard/plugin.json`，自动区分 `upstream_config_repo`（上游配置仓）与 `general_project`（通用课题仓）。独立运行的 `fleet_state.py` 在通用目录未传 `--repo` 时返回 `not_upstream_config_repo`（退出码 `2`）。

## 二、动态配置源、主力锚定与两阶段可用性检查

可用性核查分为互不干扰的两阶段：

1. **维护期联网评估（`fleet-evolve`）**：联网核查四端 CLI 与模型演进，消费 `--audit-upgrade` 产出的 `capability_matrix` 与 `evolution_signals`，大版本主力交互端（`epoch_primary_client`）切换与推荐矩阵调整均须经用户审定。
2. **派工前纯离线复查（`cae_harness.py plan`）**：默认仅核查本机可执行文件、凭据、本地回环路由、Codex 滚动占用、有效期内 Antigravity 额度缓存（`cae_usage_cache.json`）、CC Switch 卡片计费与冷却记录。需要更新实时余量时显式传 `--refresh-usage` 或 `--discover-models`。

`fleet_profile.json` 的顶层配置结构如下（测试可用 `CAE_FLEET_PROFILE` 与 `CAE_FLEET_PROFILE_LOCAL` 隔离覆盖）：

| 配置分区 | 核心键名 | 工程作用 |
| --- | --- | --- |
| `epoch_primary_client` 与 `roles` | `epoch_primary_client`、`orchestrator`、`math`、`code`、`review`、`fast` | 锚定当期大版本主力交互与执笔端（当前为 `antigravity`），动态管理五个角色槽位与推荐挡位 |
| `native_agent_profiles` | 四端主模型策略、`native_modes`、只读代理与钩子协议 | 描述各端原生多代理机制，区分 DSH 的 `no_lifecycle_hooks` 与 `native_file_sandbox` |
| `client_capability_baselines` | `tested_cli_version`、`version_alert_policy`、`adapted_native_modes`、`probe_watch_signals` | 维护四端协议与模式基线，驱动 `--audit-upgrade` 只读探针与工作流指南漂移检测 |
| `subscription_matrix` 与 `capability_ledger` | 客户端与模型启停开关、单一真相窗口、额度方案与刷新时间戳 | `enabled: false` 全局跳过；本机私有停用或选卡在 `fleet_profile.local.json` 覆盖 |
| `runtime_tunables.compaction_recovery` | 四端 `per_client` 预算、`recent_subagent_window`、`min_substantive_subagent_chars` | 保障课题三行核心锚点与最新用户原话，按窗口规模缩放子代理返回摘要 |
| `runtime_tunables.handoff_thresholds` | 四端 `default_mode`（默认 `advisory`）、压缩次数、轨迹体积与收尾预算 | 统一温和提醒策略，支持在有钩子端显式切至 `enforce` 或 `off` |
| `runtime_tunables.loop_guards` | `hook_safety`（含 `event_wall_timeout_sec`）、`reply_repeat`、`status_guard`（含 `deny_read_paths`、`deny_write_paths`） | 守护钩子墙钟上限、读写分离禁区与防空转轮询 |
| `runtime_tunables.headless_dispatch` | `persist_sessions_by_default`、`default_verify_timeout_sec`、`default_gate_max_rounds`、滑动续租与自动微片阈值 | 控制非净室持久化会话、流式进展滑动续租、超阈值自动微片化、三帽独立验收超时与草稿补丁抢救 |
| `runtime_tunables.dispatch_confirmation` | 流数、文件数、Token、超时分界、`ticket_ttl_sec`、`quota_warn_percent`、`quota_block_percent` | 控制外部无头轻重任务分界、票据时效及滚动窗口预警与熔断阈值 |

## 三、全通道确认票据与三端单入口钩子机制

人工硬锁由管理员在调度宿主配置（Windows 为公共应用数据目录下的 `cae-harness/human_locks.json`，Linux 与 WSL2 为 `/etc/cae-harness/human_locks.json`）。四端无头启动、续接、额度回退与隔离工作树回写均在仓库锁内二次校验该策略；策略存在但无法核验时按 fail-closed 拒绝受限操作。

![会话确认、压缩恢复与完成核验流程](assets/lifecycle-and-verification.svg)

### 1. 主力端原生编排解耦与确定性 `status_guard.py`

`cae_harness.py plan` 仅针对外部跨端重负载落盘 `<ticket_id>.json` 与 `<ticket_id>_card.md`，生成 3 句话 `chat_brief`。执行期三端 `status_guard.py` 按严格顺序执行五项确定性检查：

1. **纯内存跨机 UNC 拦截与 fail-closed 读写分离禁区**：在空禁区快通道及一切磁盘 `stat` 与 `resolve` 之前，先纯内存识别跨机网络共享路径，杜绝 Win32 SMB 探测发包与挂死。随后依次校验 `deny_read_paths`（含父目录递归检索防穿透与工作区自锁拒绝）及 `deny_write_paths`。
2. **主力端同端原生编排免票直通与可信 `/teamwork` 单目录绑定**：工作区内主力交互端（`antigravity`）及同端原生多代理工具全面免除外置流计数与票据确认。当主会话真实磁盘轨迹存在人类 `USER_INPUT` `/teamwork` 指令时，在受保护 `state_dir` 登记带 `72` 小时 TTL 与非链接校验的单一 `~/teamwork_projects/<具体项目子目录>` 写白名单，供主会话与 Phase 2 派生子代理共享并回溯原仓锚点（严拒提示词伪造与兄弟项目目录访问）。
3. **硬拦截裸调无头 CLI 与模型自签 `ack-bill`**：拆壳拦截 `codex exec`、`claude -p`、`dsh --profile headless`、`agy task`、`agy -p` 等裸调命令，并在带钩子会话中硬拒绝模型通过命令行自调 `cae_harness.py ack-bill` 绕过完工核对。
4. **硬核验外部重负载票据与高危发布操作**：外部重负载核验当前会话有效 `APPROVED` 票据的 `--plan-dir`、`--isolation`、`--write-scope` 子集与 `--verify-cmd` 一致性。分支推送、标签变更与创建 Release 需要明确批准。Antigravity 和 Claude Code 由宿主确认，Codex 在交互主会话内核对操作授权。
5. **线性确定性 AST、工作流 `Args` 校验与目录精确续租**：覆盖文件写删、`apply_patch`、`manage_task(send_input)`（只读 `list` 与 `status` 无 `Input` 直接放行）、`run_workflow` 脚本与 `Args` 静态路径绑定、`protected_state` 状态写锁及外部已存在目录精确到子目录自身的续租作用域。

Codex 仅登记用户在本轮 `UserPromptSubmit` 提交的独立授权指令。工具执行前，钩子核对宿主会话轨迹中的用户来源、回合标识与原文摘要，再将 Git 操作与授权时的仓库、唯一 `origin` 端点、引用和提交哈希匹配。打标须通过生产 `release_gate.py check`。推送标签和创建 Release 分别复核远端主分支及标签状态。门禁全部通过后，钩子才在会话锁内扣减该动作的可用次数。无头任务、显式禁区及受保护目录继续按各自规则拒绝。

会话轨迹与授权记录的完整性依赖操作系统隔离。若工具进程与宿主以同一用户运行且可任意改写两者，钩子本身无法证明这些记录未被篡改。

### 2. 三端单入口钩子热路径、账单不死锁核销与协议映射

| 防护阶段 | 对应入口与核心机制 |
| --- | --- |
| **会话首轮与压缩恢复** | `uguard_hook.py` 驱动 `session_context_loader.py`：Antigravity 主会话及无 `USER_INPUT` 子代理首秒单次注入 `.cae/project_anchors.md`（`CAE_HARNESS_DEPTH` 净室零注入）；日常轮次零注入；压缩后置顶恢复三行锚点、已核实原话、子代理摘要与未决票据 |
| **新指令提交时** | `uguard_hook.py` 驱动 `handoff_gate.py` 识别交接、暂缓与 `/goal` 取消口令；Codex 与 Claude 在首轮 `UserPromptSubmit`（无需 `transcript_path` 且独立于 `handoff_mode`，保持 `hooks.json` 零字节改动）幂等单次注入 `.cae/project_anchors.md` |
| **工具执行前** | `uguard_hook.py` 驱动 `status_guard.py` 与 `handoff_gate.py`：原生 `PreToolUse` 提供锁前零刷盘只读快通道；活跃 `/goal`、`/swarm` 与 `/teamwork` 协调态不触发启发式 `drain` 阻断消息等待，且严禁模型直接写 `.system_generated` 内部路径 |
| **回合结束时** | `uguard_hook.py` 串联 `handoff_gate.py` 与 `reply_repeat_guard.py`：硬拦截纯思考空白交付、单测失败谎报与外部重负载四状态失败谎报；外部重负载单纯漏报按 `run_id` 至多提醒 1 次（指向独立 `<run_id>_bill.md`，跨轮标记 `settled_with_warning` 永不死锁） |

| 客户端 | 全局目录与宿主协议边界 |
| --- | --- |
| **Antigravity** (`agy`) | 同步至 `~/.gemini/config/plugins/user-guard`（不含 `fleet-evolve`）；4 类事件走 `uguard_hook.py`，主力端原生多代理免票直通，不动 `~/.gemini/GEMINI.md` |
| **Codex** (`codex`) | 同步至 `~/.codex`；`hooks.json` 5 类事件每事件 1 个 `uguard_hook.py` 进程，策略仅落 `hooks/state/handoff/policy.json`（切换 `advisory` 与 `enforce` 不改写 `hooks.json` 字节，保护 `[hooks.state]` 信任哈希）；`PreToolUse` 覆盖 `Bash`，来源或授权范围无法核实时按 fail-closed 返回 `deny` |
| **Claude Code** (`claude`) | 同步至 `~/.claude`；向 `settings.json` 合并 5 类单进程 `uguard_hook.py` 事件并同步 `ccswitch_admin.py`；只读代理通过 `disallowedTools`、`permissionMode: dontAsk` 与 `maxTurns` 平台硬化 |
| **DeepSeek Harness** (`dsh`) | 以受管围栏同步裁剪版 `~/.dsh/AGENTS.md` 与三项课题技能，不动 `.credentials.yaml`；如实标明 `no_lifecycle_hooks` 与 `native_file_sandbox` |

## 四、离线核验引擎、论文守恒门禁与单分片预算公式

### 1. 零黑名单事实核验、文档卫生与论文数值定理守恒门禁（`check-grounding`）

- **词法事实核验（`--strict`）**：扫描源码、配置、`.lean`、`.bib` 与 `NOTICE` 构建标识符、CLI 选项、精确字节容量与双字词干集合，覆盖 `.md`、`.tex`、`.rst` 与 `.svg`，拦截无依据参数、伪文件名与伪阈值。
- **通用文档卫生（`--doc-hygiene`）与论文模式（`--mode paper`）**：常规检查断连图件（`broken_local_media_ref`）、无证明空壳定理（`unproved_theorem_shell`）与同行空形式化环境（`empty_formal_environment`，按行起始偏移表二分查找精确定位）。同时校验计数失步、超长句、连续斜杠串、跨 3 份及以上文档复读、T0 入口页字节预算与 SVG 排版几何。`--mode paper` 额外拦截正文残留的测试脚本名、票据账单路径、用户主目录与内部审计标签。
- **改稿前后科学数值与定理的比对**。用 `--diff-ref <git_ref>` 或 `--before <旧稿>` 指定基线。正文数值比较跳过 TeX 注释、导言区及排版参数。带符号小数和科学记数按精确十进制值比较，可识别的米、厘米、毫米和英寸统一换算为毫米。以这些单位起始的常见复合单位保留单位标记，不作一般量纲换算。
- 定理核对比较环境、公式、数值和显式中英文量词。其余自然语言前提及自定义宏的含义须回查原文。检出差异时，`--strict` 返回非零退出码。主动更新实验数据可显式传 `--allow-diff-updates`。

### 2. 单分片安全输入预算公式（`_execution_budget`）

设 `input_budget_safety_ratio` 为安全系数 $\alpha$ ， $W_{\text{selected}}$ 为声明窗口， $p_{\text{eff}}$ 为本地目录有效窗口百分比（缺省 `100`）， $W_{\text{compact}}$ 为适用的自动压缩上限（未设上限时取 $C_{\text{plan}} = W_{\text{eff}}$），单分片安全输入预算按下式计算：

$$
W_{\text{eff}} = \left\lfloor W_{\text{selected}} \times \frac{p_{\text{eff}}}{100} \right\rfloor, \quad C_{\text{plan}} = \min(W_{\text{eff}},\, W_{\text{compact}}), \quad B_{\text{input}} = \left\lfloor \alpha C_{\text{plan}} \right\rfloor
$$

`read-plan` 同时结合非内联工具分页读取块数预算（`exceeds_tool_read_budget`）输出有界分片建议，并供 `plan` 与 `audit` 对单流超阈值只读目标自动执行行段微片化或超预算失败关闭拦截。

## 五、受管围栏声明式安装、上游维护、本地路由与精确卸载

### 1. 双模围栏规则同步、`InstallPlan` 提交序与零写盘体检

- **先注后清原子提交序**：`install.py` 先在内存完成路径边界校验、符号链接检查、规则围栏解析与 CC-Switch Schema 预检，构建不可变 `InstallPlan` 后再按 **写入脚本与 `_lib/` → 提交 `handoff/policy.json` 与宿主注册表 → 清理退役脚本与缓存** 的顺序落盘。
- **CommonMark 感知双模围栏合并与幂等保留**：Antigravity 安装于独立插件目录，不改动 `~/.gemini/GEMINI.md`。Codex、Claude Code 与 DSH 顶层规则统一采用 `<!-- user-guard:managed:start -->` 与 `<!-- user-guard:managed:end -->` 显式围栏包裹受管正文（跳过代码围栏内的示例标记，保留 UTF-8 BOM 与行尾风格），无损保留围栏前后的用户自定义规则并将后置冲突编号迁为 `L1.`、`L2.`。安装、升级与 `--uninstall` 全流程自动保留用户私有 `fleet_profile.local.json`。
- **零写盘 `--audit-upgrade` 与双轨信号**：在严格零写盘作用域内输出双轨结果。运维阻断轨（`summary.recommended_actions`，共 20 项，决定 `summary.all_aligned`）涵盖 `sync_antigravity_plugin`、`sync_codex`、`sync_claude`、`sync_dsh`、`sync_codex_model_defaults`、`sync_claude_model_defaults` 与 `review_codex_hook_trust` 等检查项。演进信号轨（`summary.evolution_signals`）独立提示协议更新与能力演进，不影响日常 `all_aligned`。

### 2. 上游维护（`fleet-evolve`）与结案双核子进程硬验

上游 `fleet-evolve` 严守 `cae-axioms` 第 2E 层经验观测与反身约束，硬禁静默改写主体代码层，审计结论封顶 `VERIFIED_NO_T`。`fleet_state.py` 对核心清单路径（含根级开源治理文件 `LEGAL.md`、`SECURITY.md`、`CONTRIBUTING.md`、`CODE_OF_CONDUCT.md` 以及 `coverage_gate.py`、`release_gate.py`）统一按 **UTF-8 编码的 POSIX 相对路径字节序** 排序计算 `core_sha256`，确保 Windows 与 WSL2 双侧摘要逐字节一致。涉及重启更新时依次通过 `record-pass1`、`verify-pass2` 与 `clear --verified --readback-done` 归位，终审拒绝清除未过期活跃提案、活跃 `AWAITING_MASTER_RELOAD` Pass 2 重启锁及损坏状态文件。结案时在文件锁内以独立子进程强制串联执行 `check-grounding --target . --strict --doc-hygiene` 与只读 `axiom_kernel.py check-lean`、`axiom_gate.py check-lean --profile cae` 双核静态自检，任一未通过均以退出码 `2` 拒绝结案。

### 3. 全链路自动脱敏与本地回环路由

`install.py --audit-upgrade` 与 `cae_harness.py` 自动擦除用户主目录名、私网 IPv4 与 IPv6 地址、API Key、带凭据 URL、令牌前缀与私钥。`router.py` 与 `user_words.py` 写日志前同样脱敏且不记录正文。

Claude Code 默认同步 `~/.claude/hooks/ccswitch_admin.py`，传 `--with-cc-router` 时另同步 `~/.claude/router/`（含 `uguard_core.py`）。常用命令如下（Windows 使用 `python -B -X utf8` 与反斜杠，WSL2 与 Linux 使用 `python3 -B -X utf8` 与 `/`；两侧均保留双引号内的 `$HOME`）：

```powershell
python -B -X utf8 "$HOME\.claude\hooks\ccswitch_admin.py" status
python -B -X utf8 "$HOME\.claude\router\router.py" --config "$HOME\.claude\router\router.json"
python -B -X utf8 "$HOME\.claude\hooks\ccswitch_admin.py" switch-card "<目标卡片名称>" --dry-run
python -B -X utf8 "$HOME\.claude\hooks\ccswitch_admin.py" switch-card "<目标卡片名称>" --require-router-alive
```

### 4. 交接模式切换与受管围栏精确卸载

- **切换或关闭 Codex 与 Claude Code 长会话交接门禁**：在 `advisory` 与 `enforce` 间切换仅更新 `hooks/state/handoff/policy.json`，保持 `hooks.json` 与 `settings.json` 字节不变。切至 `off` 时一并移除 `PostCompact` 与 `UserPromptSubmit` 托管事件，Codex 须重新执行 `/hooks` 确认信任：
  ```powershell
  python -B -X utf8 install.py --app codex --codex-handoff-mode off
  python -B -X utf8 install.py --app claude --claude-handoff-mode off
  ```
- **一键精确卸载（`install.py --uninstall`）**：自动剥离受管插件、受管钩子条目、只读代理与 `<!-- user-guard:managed:start/end -->` 受管规则块，完整保留用户前置与后置自定义规则、同级 `fleet_profile.local.json`、自定义钩子、MCP 服务、`.codex/skills/.system` 内置技能与 SQLite 状态库：
  ```powershell
  python -B -X utf8 install.py --uninstall --dry-run   # 预演待移除的受管路径
  python -B -X utf8 install.py --uninstall             # 执行受管资产精确卸载（可配 --app 指定单端）
  ```

## 六、冻结保护的形式化公理内核与纯核 Lean 4 校验架构

[cae-axioms](../template/user-guard/skills/cae-axioms/SKILL.md) 作为跨所有 Agent 通用的形式化核心资产完整冻结保护，零常驻钩子，全部模块纳入 `install.py` 四端分发、云端同源导出与 `fleet_state.py` `core_sha256` 校验。

![按需公理审查与硬状态机架构](assets/axiom-machine-architecture.svg)

1. **正交单向无环公理分册**：严守 `frozen (0, 1) -> evolving (2M | 2E) -> project (3)` 拓扑（[layer0-sequent-kernel.md](../template/user-guard/skills/cae-axioms/references/layer0-sequent-kernel.md)、[layer1-math-computation.md](../template/user-guard/skills/cae-axioms/references/layer1-math-computation.md)、[layer2m-rational-mechanics.md](../template/user-guard/skills/cae-axioms/references/layer2m-rational-mechanics.md)、[layer2e-epistemology-reflexive.md](../template/user-guard/skills/cae-axioms/references/layer2e-epistemology-reflexive.md) 与 [layer-citations.md](../template/user-guard/skills/cae-axioms/references/layer-citations.md)）。
2. **带类型相继式新核与兼容双档状态机**：[axiom_kernel.py](../template/user-guard/skills/cae-axioms/scripts/axiom_kernel.py) 执行静态类型检查、端口复合、受信有限模型独立求值（不执行项目 Python 脚本，输出 `VERIFIED_IN_FINITE_MODEL`、`REFUTED_BY_COUNTERMODEL` 或 `REFUTED_DEPENDENCY`）与项目 Lean 4 证明定理绑定（编译审计通过输出 `KERNEL_VERIFIED`）。[axiom_gate.py](../template/user-guard/skills/cae-axioms/scripts/axiom_gate.py) 完整保留 `core` 与 `cae` 双档案卷、双哈希精准失效、ROM 判据、`portfolio` 与净室 `packet_replay` 强绑定验签。
3. **Lean 4 标准模块与内核重放**。`lean/` 下有四份兼容骨架和四份相继式签名模块，均仅依赖 Lean 核心库。第九个文件 `KernelAudit.lean` 是审计驱动。静态预检检查 `sorry`、`sorryAx`、`admit`、`axiom`、`unsafe`、`native_decide` 及自定义记号。启用 `--run-lean` 时使用匹配 `4.36.x` 的 Lean 工具链，驱动在隔离目录中执行 `Kernel.Environment.replay` 并审计 `collectAxioms` 闭包。四份兼容骨架的黄金哈希锁分别覆盖 139 条公开定理的类型、44 项定义体和 17 项归纳类型。
