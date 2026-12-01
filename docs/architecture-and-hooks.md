# 架构设计、共有生命周期钩子与运维参考

本文面向配置仓库维护者、安全审计人员与排查门禁行为的工程师，集中说明底层机制、配置键名、预算公式、上游维护与卸载步骤。入门说明见 [仓库总说明](../README.md)，日常用法与四客户端原生模式指南见 [日常工作流指南](workflow-guide.md)。

![固定机制层、动态配置层与双通道派工架构](assets/architecture-overview.svg)

---

## 一、模块分工与双工作区隔离

全仓仅依赖 Python 3.11+ 标准库。Antigravity、Codex 与 Claude Code 三端会话钩子均由单入口 `uguard_hook.py` 按事件拉起短生命周期单进程，读写 JSON 后立即退出，不常驻内存。DeepSeek Harness 当前处于 `no_lifecycle_hooks`，依赖原生文件沙箱与外部快照。唯一可选常驻进程是 Claude Code 本地回环路由 `router.py`（仅绑定 `127.0.0.1`、`::1` 或 `localhost`，健康接口只说明进程存活，不代表余额充足）。

| 模块与路径 | 适用范围 | 核心职责 |
| --- | --- | --- |
| [rules/AGENTS.md](../template/user-guard/rules/AGENTS.md) | 通用 + 上游 | `R0–R11` 全局规则唯一模板；含 `@client` 条件裁剪块并作闭合与作用域校验，安装时保留用户自定义尾段 |
| [agents_spec.json](../template/_shared/agents_spec.json) | 上游契约源 | 三端只读代理（`readonly-reader`、`readonly-auditor`、`readonly-collaborator`）的统一语义契约源；离线契约单测校验三端模板与其一致，安装器按端分发对应模板 |
| [fleet_profile.json](../template/user-guard/skills/cae-harness/fleet_profile.json) | 通用 + 上游 | 公共动态配置源：维护 `roles`、`native_agent_profiles`、`runtime_tunables`、`client_capability_baselines`、`subscription_matrix` 与 `capability_ledger`；叠加不进 Git 且同步保留的本机 `fleet_profile.local.json`（`hook_safety` 只紧不松） |
| [cae_harness.py](../template/user-guard/skills/cae-harness/scripts/cae_harness.py) 与 `scripts/_harness/` | 通用 + 上游 | 跨端无头调度与离线诊断总控：P0 点名锁定、隔离兼容选路与风险升挡、`--isolation` 四级隔离、多轮 `batch gate`、跨端同族告警、调用端隔离状态目录，以及 `check-grounding`、`read-plan`、`cross-check`、`reconcile` 四项离线工具 |
| [skills/cae-writing/](../template/user-guard/skills/cae-writing/SKILL.md) | 通用 | 按需学术写作与改稿技能：按体裁分册加载期刊论文、专著、报告与审稿回复指南，严守审稿保密伦理，零常驻钩子 |
| [skills/cae-axioms/](../template/user-guard/skills/cae-axioms/SKILL.md) | 通用 | 点名触发的公理审查与硬状态机技能：承载四层条款级单向公理分册与 [文献溯源](../template/user-guard/skills/cae-axioms/references/layer-citations.md)、双档状态机（`axiom_gate.py` 与 `_axiom_lib/`）、零 Mathlib 纯核 Lean 4 真内核驱动及净室 `packet_replay` 协议，零常驻钩子 |
| [uguard_hook.py](../template/user-guard/hooks/uguard_hook.py) | 通用 + 上游 | 三端统一单入口钩子调度器（Antigravity、Codex、Claude Code）：按 `--client` 与 `--event` 懒加载串联下述四个事件处理脚本，每事件仅启 1 个 Python 进程，合并保留 `systemMessage` 与 `additionalContext`（保护 Codex `Stop` `continue: false` 硬停机），并从 `handoff/policy.json` 读取交接策略 |
| [user_words.py](../template/user-guard/hooks/user_words.py) 与 `hooks/_lib/` | 通用 + 上游 | 跨平台文件锁、原子写、三端轨迹去噪与双窗口回复归档、`fleet_profile.local.json` 覆盖层合并；`_lib/` 含 `fs_safety.py`、`shell_lex.py`、`adaptive_policy.py` 与 `process_guard.py` |
| [session_context_loader.py](../template/user-guard/hooks/session_context_loader.py) | 通用 + 上游 | 恢复与调用前门禁：普通回合零字节注入；自动压缩与手动 `/compact` 后单调合并已核实原话并逐步单列未核实缺口、区分短句纠正与有效回指肯定、超预算优先保障最新指令与近期已核实裁定，并回补实质子代理摘要、未决票据总览与对账指针；Antigravity `PreInvocation` 同步回查延迟落盘的跨轮空白交付 |
| [status_guard.py](../template/user-guard/hooks/status_guard.py) | 通用 + 上游 | 工具执行前门禁：守卫 `R4` 写边界（外部续租强绑定调用标识与目标）、`apply_patch`、`run_workflow` AST、`manage_task(send_input)`、只读代理与外部无头票据及裸调 CLI；放行同端只读多路与显式原生斜杠编排，AGY/Claude 未指示可写多路走宿主 `ask`，Codex 按 fail-closed `deny` |
| [reply_repeat_guard.py](../template/user-guard/hooks/reply_repeat_guard.py) | 通用 + 上游 | 回合结束门禁（`CAE_HARNESS_DEPTH` 无头子进程跳过）：四通道归一化核验纯思考空停与空输出拒收后的元确认误报并执行单次硬追回，维护有界 `pendingEmptyCheckSteps` 跨轮抢占提醒（仅由明确取消补发语句清除）；对外部无头 `run_id`、成败、Token 与 `reconcile_file` 账单、测试失败谎报、重复贴票与连续空等硬拦截；启发式实证默认 `advisory` 落日志（Gate B 窄限于数据与实验存量断言，后台复核验可信终态与文档覆盖，提示词按独立章节剥离，豁免 `.agents/`、`skills/` 与 `skill.md`） |
| [handoff_gate.py](../template/user-guard/hooks/handoff_gate.py) | 通用 + 上游 | 长会话分级交接门禁：三端有钩子端默认 `advisory`（Stage-1 仅报压力指标与读图开销，不阻拦探索）；三端均将手动 `/compact` 独立计数不入自动熔断，Antigravity `/goal` 激活期不启发式强杀（支持中英文取消口令），交接模板按需附“已否决／作废路线”且未取消票据按真态交接，硬触发 `drain` 放行 `browser_close`、定时查询取消与 `swarm/plan.json` |
| [install.py](../install.py)、`install.ps1`、`install.sh` | 上游专属 | 校验非符号链接与非重解析点后按端裁剪分发三项课题技能与原生配置（`fleet-evolve` 仅留上游仓，同步保留用户本机 `fleet_profile.local.json`）；`--audit-upgrade` 输出四端四值 `capability_matrix` 与双轨信号 |
| [fleet_state.py](../template/user-guard/skills/fleet-evolve/scripts/fleet_state.py) | 上游专属 | 核验 `upstream_config_repo` 身份；管理提案审批锁（`propose`/`approve`），以及覆盖核心脚本、安装脚本、钩子、规则、代理模板、技能、路由与测试的 `core_sha256` 校验锁与重启重入锁 |
| [router.py](../template/claude/router/router.py)、[ccswitch_admin.py](../template/claude/router/ccswitch_admin.py) | 通用 + 上游 | 本地回环 `/v1/messages` 前缀分流（注入卡片密钥转发非回环上游时强制 HTTPS、脱敏日志、遇 401/403 刷新缓存）及支持 `fleet_profile.local.json` 覆盖与 SQLite 在线备份的 CC Switch 切卡 |

`workspace_mode` 依据工作区或父目录是否同时存在 `install.py` 与 `template/user-guard/plugin.json`，自动区分 `upstream_config_repo`（上游配置仓）与 `general_project`（通用课题仓）。独立运行的 `fleet_state.py` 在通用目录未传 `--repo` 时返回 `not_upstream_config_repo`（退出码 `2`）。

---

## 二、两阶段可用性检查与 `fleet_profile.json` 结构

可用性核查分为互不干扰的两个阶段：

1. **维护期联网评估（`fleet-evolve`）**：联网核对客户端与模型变化，消费 `--audit-upgrade` 产出的四端 `capability_matrix` 与 `evolution_signals`，经用户确认后写入 `subscription_matrix` 或本机 `fleet_profile.local.json`，刷新时间记入 `capability_ledger`。
2. **派工前纯离线复查（`cae_harness.py plan`）**：仅核查本机可执行文件、凭据、本地回环路由、本地会话滚动窗口百分比、CC Switch 卡片类型与配额冷却记录；未暴露的服务端余额如实标为未知。

`fleet_profile.json` 的顶层配置结构如下（单测可用 `CAE_FLEET_PROFILE` 与 `CAE_FLEET_PROFILE_LOCAL` 隔离覆盖）：

| 配置分区 | 核心键名 | 工程作用 |
| --- | --- | --- |
| `roles` | `orchestrator`、`math`、`code`、`review`、`fast` 候选、推荐挡位与短板隔离 | 动态配置五个角色，散文不重复硬编码窗口数字，统一引用 schema 键 |
| `native_agent_profiles` | 四端主模型策略、原生模式清单 `native_modes`、只读代理与钩子协议 | 独立描述各端内生代理能力，区分 DSH 的 `no_lifecycle_hooks` 与 `native_file_sandbox` |
| `client_capability_baselines` | `tested_cli_version`、`version_alert_policy`、`adapted_native_modes`、`probe_watch_signals`、`deferred_or_excluded_capabilities` | 常驻四端协议与模式基线，驱动 `--audit-upgrade` 只读探针与 `docs/workflow-guide.md` 漂移信号 |
| `subscription_matrix` 与 `capability_ledger` | 客户端及模型启停开关、单一真相窗口、额度类型与刷新时间戳 | `enabled: false` 全局跳过；本机私有停用或选卡可在 `fleet_profile.local.json` 覆盖 |
| `runtime_tunables.compaction_recovery` | 四端 `per_client` 预算、`recent_subagent_window`、`min_substantive_subagent_chars`、`subagent_head_ratio` | 固定保留最新一条子代理返回，其余择优保留实质结论并按窗口与强度缩放 |
| `runtime_tunables.handoff_thresholds` | 四端 `default_mode`（默认 `advisory`，三端有钩子端实际执行）、压缩次数、轨迹体积、读图阈值与收尾预算 | 统一提醒默认策略，支持在有钩子端显式切至 `enforce` 或 `off` |
| `runtime_tunables.loop_guards` | `hook_safety`（本机覆盖只紧不松）、`reply_repeat`（含 `evidence_gate_mode` 与 `native_bill_gate_mode`）、`status_guard`、`lifecycle_log` | 防止钩子卡死或内存失控，将确定性核验与启发式文本门禁分级解耦 |
| `runtime_tunables.headless_dispatch` | `persist_sessions_by_default`、`soft_timeout_ratio`、`wrapup_min_sec`、`followup_default_effort`、`default_gate_max_rounds`、分后端内联上限与并发上限 | 统一控制持久化会话、软超时降挡收口、硬超时抢救、续接降挡与快照过滤 |
| `runtime_tunables.dispatch_confirmation` | 流数、文件数、Token、超时分界、`ticket_ttl_sec`、`quota_block_percent` | 控制外部无头轻重任务分界与票据有效期 |

---

## 三、全通道确认票据与三端四阶段钩子

![会话确认、压缩恢复与完成核验流程](assets/lifecycle-and-verification.svg)

### 1. 跨端票据门禁与同端原生编排解耦

`cae_harness.py plan` 落盘 `<ticket_id>.json` 与 `<ticket_id>_card.md`（未传 `--plan-dir` 时按调用端隔离目录落盘），同时生成 3 句话 `chat_brief` 与精简交接片段；多路跨端流共享同族模型时附带独立性提醒。执行时三端 `status_guard.py` 分层执行四项检查：

1. **硬拦截裸调无头 CLI**：拆壳识别环境变量前缀、`cmd /c`、`powershell -EncodedCommand`、`bash -lc`、`wsl`、`sudo`、`timeout` 与 `manage_task(send_input)`。拦截覆盖 `codex exec`、`claude -p`、`dsh --profile headless`，以及 `agy task`、`agy -p`、`--print`、`--prompt` 与 `--input-format stream-json`；
2. **硬核验外部重负载票据**：轻任务在阈值内静默放行；重负载校验当前会话有效 `APPROVED` 票据的 `--plan-dir`、`--isolation`、`--write-scope` 子集及 `--verify-cmd` 一致性（`followup` 继承原回执读写与隔离属性）；
3. **同端原生编排无摩擦共存**：同端只读原生子代理（含多路并行与批量 `Subagents`）、Antigravity 用户显式原生斜杠编排（如 `/teamwork`、`/boost`、`/swarm`、`/plan`、`/grill-me`、`/browser`、`run_workflow`）及原生子代理会话（无人类 `USER_INPUT`）直接放行；AGY 与 Claude 未获指示启动可写原生多代理时返回宿主 `ask` 确认；
4. **全程守卫工作区写边界**：覆盖常规文件写删、`apply_patch`、`run_workflow` 静态 AST 与 `manage_task(send_input)`；外部写续租强绑定待批调用标识（`call_id`）、工具名与外部目标范围，禁止无关成功结果误激活租约，无头越界一律硬阻断。

### 2. 三端单入口四阶段门禁与四客户端协议映射

| 防护阶段 | 对应入口与模块 | 核心确定性行为 |
| --- | --- | --- |
| **会话恢复与调用前** | `uguard_hook.py` -> `session_context_loader.py` + `handoff_gate.py` + `reply_repeat_guard.py` | 无新压缩且无未消费空白交付时零字节注入；`SessionStart` 与 Antigravity `PreInvocation` 补回原话、实质子代理摘要、未决票据总览与对账指针，`PreInvocation` 同步回查延迟落盘的跨轮空白交付（`pendingEmptyCheckSteps`）并注入一次温和提醒，`PostCompact` 登记压缩计数与去重 |
| **新指令提交时** | `uguard_hook.py` -> `handoff_gate.py` + `reply_repeat_guard.py`（Antigravity 在 `PreInvocation` 对账） | 识别简短明确的交接、暂缓或中英文 `/goal` 取消指令（长文引用不误触）；Codex 与 Claude Code 同步执行独立轻量跨轮空白交付检查并在命中时与交接上下文去重合并（无异常零注入，不改动 `hooks.json` 字节） |
| **工具执行前** | `uguard_hook.py` -> `status_guard.py` + `handoff_gate.py` | 守卫 `R4` 写边界与调用绑定续租、只读子代理、防空转轮询与外部票据，交互工作流放行工作区内动态路径 |
| **回合结束时** | `uguard_hook.py` -> `handoff_gate.py` + `reply_repeat_guard.py` | 统一先核交接再核账单并合并 `systemMessage`（保护 Codex `continue: false` 硬停机不被覆盖）；四通道核验纯思考空停与空输出拒收后的元确认误报并执行单次硬追回（排除定量结论补答、可见拒答、`max_tokens` 截断与网络 EOF），对外部无头账单、测试失败谎报、重复贴票与连续空等硬拦截，启发式实证默认 `advisory` 记入各端日志 |

| 客户端 | 全局目录与宿主协议真实边界 |
| --- | --- |
| **Antigravity** (`agy`) | 同步至 `~/.gemini/config/plugins/user-guard`（不含 `fleet-evolve`）；窄匹配 `PreToolUse` 跳过纯只读检索与 UI 工具，`hooks.json` 4 类事件统一调用 `uguard_hook.py`；默认 `advisory` 交接 |
| **Codex** (`codex`) | 同步至 `~/.codex`；`hooks.json` 5 类事件每事件 1 个 `uguard_hook.py` 进程，交接策略仅落 `hooks/state/handoff/policy.json`（在 `advisory` 与 `enforce` 间切换不改写 `hooks.json`，保护 `[hooks.state]` 信任哈希）；上游 `PreToolUse` 覆盖 `Bash` 且不支持 `ask`（越界按 fail-closed `deny`），只读角色模板仅声明自身 `sandbox_mode = "read-only"` 而不覆写父会话沙箱，其余文件写边界由 OS 沙箱与 `default_permissions` 兜底 |
| **Claude Code** (`claude`) | 同步至 `~/.claude`；向 `settings.json` 合并 5 类单进程 `uguard_hook.py` 事件并同步 `ccswitch_admin.py`；只读代理通过 `disallowedTools`、`permissionMode: dontAsk` 与 `maxTurns` 实现平台级硬化 |
| **DeepSeek Harness** (`dsh`) | 同步裁剪版 `~/.dsh/AGENTS.md`（零伪钩子与零只读代理条款）与三项课题技能，不改动 `.credentials.yaml`；如实标明 `no_lifecycle_hooks` 与原生 `native_file_sandbox`，由 `--audit-upgrade` 只读探针持续追踪上游钩子演进 |

### 3. 压缩双块恢复与跨会话接力不变量

- **已核实原话单调合并与有界缺口复核**：`_handle_context_locked` 将落盘资格与提示去重解耦，在轨迹签名一致时按会话、稳定记录标识与正文指纹合并保留旧归档已核实记录，按步骤单列未核实缺口，成功写盘后再提交覆盖基线与文件摘要。静止缺口停止周期性全量空转，仅在新检查点或可补齐缺口的轨迹变更时重触发，瞬态读写失败做有界重试。
- **短句纠正区分与超预算裁定优先**：三端共用格式器 `build_compaction_system_message` 不依赖字符长度启发式，先识别短句纠正与撤回，再匹配完整且已核实的回指肯定，明确推翻时折叠旧助手大纲并留归档指针。超预算路径先为最新用户指令与少量已核实裁定留白，将纯历史开篇轮次压缩并加注后续已核实裁定优先，按实计入标题、围栏与跨区间省略开销，保持 `subagent_head_ratio` 不变。
- **防二次截断与双窗口助手归档**：在最近 `recent_subagent_window` 条子代理返回中固定保留最新一条，归档与内联基于完整 `raw_body` 独立截取并由 `_close_unbalanced_fence` 闭合代码块围栏。`select_compaction_window_assistant_replies` 与 `save_assistant_replies_markdown` 仅提取两压缩边界间的实质助手回复独立落盘，与用户原话物理隔离。
- **未决工作流独立分区与条件性作废路线**：`collapse_historical_cards` 折叠历史长表，`render_pending_workflow_block` 独立读取磁盘 `<ticket_id>.json`。交接模板在发生路线变更时按需补充“已否决／作废路线”（含来源与替代方向）并将已推翻旧总纲标为历史来源；`plan --resume-ticket` 保留原 `session_id` 不自动改绑，失效票据可按用户授权用 `plan --cancel-ticket` 取消（已批准须加 `--force`，`freeze` 拒绝该变更命令，未取消者仍按真实状态交接）。

### 4. 实证门禁边界与按需两步盲审

- **实证门禁窄匹配与终态验真（`reply_repeat_guard.py`）**：Gate B 限定于局部探测下的现有数据、算例、实验与证据存量全称断言（排除无资产主语的重做或重写表述及否定句误报，提取路径参数并严格匹配索引文件名）；`advisory` 模式下前序启发式门禁命中不截断同回合后续实证门禁的观测日志。后台 `check-grounding` 审查仅在可信终态且证明覆盖本轮正式交付文档时确认复核通过；交接提示词豁免按独立标题章节边界剥离，正文提及标记词不再隐藏后续内容。
- **按需净室两步盲审**：重大路线分歧时按需启用两步盲审，不挂载生命周期钩子，也不作每轮常驻流程。首步经兼容后端以 `--isolation clean_room` 仅传入用户原话、原始问题与外生约束盲推最小原语与反例；次步再对照仓库核验现役契约、守恒基线与真实调用方，汇总转述保留限定条件与免责但书。

---

## 四、离线确定性核验工具与单分片预算公式

`cae_harness.py` 提供四项纯离线、零模型调用、四端通用的确定性工具：

### 1. 零黑名单事实锚定与文档卫生守卫（`check-grounding`）

- **词法事实锚定（`--strict`）**：扫描源码、配置、`.lean`、`.bib` 与 `NOTICE` 构建标识符、CLI 选项、定量数字与双字词干集合，覆盖 `.md`、`.tex`、`.rst` 与 `.svg` 文档，逐行拦截无代码依据的参数、文件名、陌生缩写与失步数字。
- **通用文档卫生守卫（`--doc-hygiene`）**：统一检查跨格式本地图件引用（`broken_local_media_ref`）与空壳定理（`unproved_theorem_shell`）。同时拦截 Markdown 计数失步（`count_structure_mismatch`）、补丁超长句与连续斜杠串（`runon_patch_sentence`、`slash_chain`）、跨 ≥ 3 份文档逐字复读（`cross_doc_duplication`）及入口页超体积、私有符号与高密度行话。

### 2. 读前分片、跨端核对与机械对账（`read-plan` / `cross-check` / `reconcile`）

- **`read-plan`**：同时按安全输入 Token 预算与真实带行号内联字节上限评估体积，超大文件按结构切分为带重叠连续行段，标记跨片边（`cross_shard_edges`）并输出保守波次清单与可选 `--emit-spec`。
- **`cross-check`**：基于计划分母输出分母 × 客户端覆盖矩阵、全端共同盲区（`shared_blind_spots`）、保留原文的严重度分歧（`severity_divergent`）及 `r6_source_check_list` 原文件行号清单。
- **`reconcile`**：支持手工运行与重负载完工自动触发，落盘至 `<plan_dir>/reconcile/<run_id>_reconcile.md`（不污染业务仓），按基线定界改动范围并列出强显式依赖 `pending_review` 与义务结算结果。

### 3. 单分片安全输入预算公式（`_execution_budget`）

`subscription_matrix.models` 按客户端实际生效的活跃窗口记录。设 `input_budget_safety_ratio` 为安全系数 $\alpha$ ， $W_{\text{selected}}$ 为声明窗口， $p_{\text{eff}}$ 为本地目录有效窗口百分比（缺省 `100`）， $W_{\text{compact}}$ 为适用的自动压缩上限（未设上限时取 $C_{\text{plan}} = W_{\text{eff}}$），单分片安全输入预算按下式计算：

$$
W_{\text{eff}} = \left\lfloor W_{\text{selected}} \times \frac{p_{\text{eff}}}{100} \right\rfloor, \quad C_{\text{plan}} = \min(W_{\text{eff}},\, W_{\text{compact}}), \quad B_{\text{input}} = \left\lfloor \alpha C_{\text{plan}} \right\rfloor
$$

未声明整数窗口的模型回退使用 `unlisted_window_fallback_tokens`。

---

## 五、上游维护、双轨体检码、脱敏、本地路由与精确卸载

### 1. 上游维护（`fleet-evolve`）与 `--audit-upgrade` 双轨建议码

上游 `fleet-evolve` 严守 `cae-axioms` 第一层 `四.3–四.4` 与第二层 `2C.3` 反身生态隔离条款：仅常驻只读四端四值探针与元配置提案或只读工程工单，硬禁自改主体代码层，审计结论封顶 `VERIFIED_NO_T`。`fleet_state.py` 的 `core_sha256` 校验锁覆盖全部核心脚本、`fleet_state.py`、`install.ps1`、`install.sh`、钩子、规则、代理模板、技能文档、`template/claude/router/` 与 `tests/`。涉及重启更新时，以 `record-pass1`、`verify-pass2` 及 `clear --verified --readback-done` 归位，终审拒绝清除未过期活跃提案、活跃 `AWAITING_MASTER_RELOAD` Pass 2 重启锁及损坏状态文件。

`install.py --audit-upgrade` 显式输出 `summary.evaluated_clients` 与 `summary.skipped_clients` 防空真，按活跃范围过滤 `read_errors`，并将建议分为互不混扰的双轨：

- **运维阻断轨（`summary.recommended_actions`，共 20 项，决定 `summary.all_aligned`）**：
  - **模板同步（4 项）**：`sync_antigravity_plugin`、`sync_codex`、`sync_claude`、`sync_dsh`（规则或技能漂移、或残留旧版 `skills/fleet-evolve`）；
  - **模型与清单检查（5 项）**：`review_antigravity_models`、`fix_antigravity_manifest`、`refresh_codex_model_catalog`、`sync_codex_model_defaults`、`sync_claude_model_defaults`；
  - **Codex 安全与隔离（2 项）**：`review_codex_hook_trust`（钩子信任槽位缺口）、`fix_codex_package_isolation`（完整包混压于共享 `~/.local/` 或含逃逸符号链接）；
  - **Claude 路由与别名（4 项）**：`fix_claude_fallback_alias`（回退别名指向被排除厂商）、`review_claude_router_primary`（路由主模型已停用）、`sync_cc_router`（路由脚本漂移或缺失配置）、`start_cc_router`（本地回环路由未启动）；
  - **CC Switch 卡片与数据库（4 项）**：`disable_ccswitch_prompts`（存在启用中的旧提示词或技能）、`align_ccswitch_card`（当前卡片与 `settings.json` 失步）、`inspect_ccswitch_schema`（读取数据库失败）、`review_ccswitch_schema`（数据库 schema 超出实测上限）；
  - **活跃范围配置可读性（1 项）**：`repair_unreadable_configs`（当前评估范围内的配置文件损坏或不可读）；
  - 若 `cross_side_status.dual_side_sync_required` 为 `true`，须在 Windows 与 WSL2 两侧分别同步。
- **演进信号轨（`summary.evolution_signals`，不影响日常 `all_aligned`）**：
  - `evolve_dsh_hard_hooks`：DSH CLI `--help` 检出生命周期钩子关键词（`detected_heuristic`），提示进入 `fleet-evolve` 立项评估；
  - `evolve_<client>_capabilities`：检测到未豁免新能力信号或主版本跃迁；
  - `update_mode_workflow_guide`：`docs/workflow-guide.md` 尚未覆盖 `client_capability_baselines` 登记的原生模式。

### 2. 自定义尾段保留与全链路自动脱敏

- **自定义规则与本地覆盖保留**：Antigravity 安装于独立插件目录 `plugins/user-guard`，不修改 `~/.gemini/GEMINI.md`；其余三端更新至 `## 工具与运行环境`（含 `R10.`、`R11.`），自动保留其后任意二级自定义章节并将冲突编号迁移为 `L1.`、`L2.`。镜像同步全程保留用户已安装的 `fleet_profile.local.json`。
- **全链路自动脱敏**：`install.py --audit-upgrade` 与 `cae_harness.py` 自动擦除用户主目录名、私网 IPv4/IPv6、API Key、带凭据或查询参数的 URL、常见令牌前缀与 PEM 私钥及精确费用字段；`router.py` 与 `user_words.py` 写日志前同样脱敏且不记录正文。

### 3. 本地回环路由与 CC Switch 安全切卡

Claude Code 默认同步 `~/.claude/hooks/ccswitch_admin.py`，传 `--with-cc-router` 时另同步 `~/.claude/router/`。常用命令如下（Windows 用 `python -B -X utf8` 与反斜杠，WSL2 与 Linux 改用 `python3 -B -X utf8` 与 `/`；两侧均保留双引号内的 `$HOME`）：

```powershell
python -B -X utf8 "$HOME\.claude\hooks\ccswitch_admin.py" status
python -B -X utf8 "$HOME\.claude\router\router.py" --config "$HOME\.claude\router\router.json"
python -B -X utf8 "$HOME\.claude\hooks\ccswitch_admin.py" switch-card "<目标卡片名称>" --dry-run
python -B -X utf8 "$HOME\.claude\hooks\ccswitch_admin.py" switch-card "<目标卡片名称>" --require-router-alive
```

切换直连卡片可省略 `--require-router-alive`；真实切卡或清理 CC Switch 旧记录前，由 `ccswitch_admin.py` 自动生成 `.bak-before-*` 本地备份。

### 4. 交接模式切换与按文件名精确卸载

- **切换或关闭 Codex / Claude Code 长会话交接门禁**：在 `advisory` 与 `enforce` 间切换仅更新 `hooks/state/handoff/policy.json`，保持 `hooks.json` 与 `settings.json` 整体字节不变以保护 Codex 信任哈希。切至 `off` 时，除写入 `policy.json` 外还会移除 `PostCompact` 与 `UserPromptSubmit` 托管事件，Codex 需重新在 `/hooks` 确认信任：
  ```powershell
  python -B -X utf8 install.py --app codex --codex-handoff-mode off
  python -B -X utf8 install.py --app claude --claude-handoff-mode off
  ```
- **按托管文件名精确卸载**（请勿删除整个 `hooks/` 或使用 `readonly-*` 通配符以免误删自建脚本与自建代理；若保留个人选卡与覆盖配置，删除目录前先备份各端 `skills/cae-harness/fleet_profile.local.json`）：
  1. **Antigravity**：备份 `~/.gemini/config/plugins/user-guard/skills/cae-harness/fleet_profile.local.json`（如有）后，删除 `~/.gemini/config/plugins/user-guard` 与 `~/.gemini/antigravity/plugin_data/user-guard`。
  2. **Codex 与 Claude Code 托管钩子**：仅删除 `hooks/` 下托管脚本 `uguard_hook.py`、`user_words.py`、`session_context_loader.py`、`status_guard.py`、`reply_repeat_guard.py`、`handoff_gate.py`（Claude 含 `ccswitch_admin.py`）。同时按需清理 `hooks/_lib/` 及停用的 `hooks/state/` 与 `hooks/logs/`。
  3. **托管代理、技能与可选路由**：仅按文件名删除 `~/.codex/agents/` 下的 `readonly-auditor.toml`、`readonly-collaborator.toml`、`readonly-reader.toml`，以及 `~/.claude/agents/` 下的三份同名 `.md` 代理文件。备份私有 `fleet_profile.local.json`（如有）后再删除各端 `skills/` 下的 `cae-harness`、`cae-writing`、`cae-axioms`（及旧版残留 `fleet-evolve`）与可选 `~/.claude/router/`。
  4. **宿主配置与规则文件**：从 `~/.codex/hooks.json` 与 `~/.claude/settings.json` 移除托管钩子项；Codex、Claude Code 与 DSH 的顶层规则文件（`~/.codex/AGENTS.md`、`~/.claude/CLAUDE.md`、`~/.dsh/AGENTS.md`）若无个人内容可直接删除，若有自定义尾段则仅删去标准 `R0–R11` 至 `## 工具与运行环境` 章节。

---

## 六、按需公理审查引擎与纯核 Lean 4 校验架构（`cae-axioms`）

[cae-axioms](../template/user-guard/skills/cae-axioms/SKILL.md) 复用本仓库零外部运行时依赖的工程基线，不挂载常驻会话钩子，也不重复实现模型客户端或调度器；所有模块纳入 `install.py` 四端镜像分发与 `fleet_state.py` `core_sha256` 完整性校验。

![按需公理审查与硬状态机架构](assets/axiom-machine-architecture.svg)

### 1. 模块边界与条款级单向无环法典

- **条款级单向无环图（DAG）**：四份公理分册严守 `第一层（零.1、零.3、一节、五.1）-> 层 1.5`、`第一层 + 层 1.5（一至二节）+ 2A·D1–D2 -> 层 2M -> 2A 审查规范`，`2B` 与 `2C` 跨档通用；经典文献溯源与外部仓库边界独立汇总于 [references/layer-citations.md](../template/user-guard/skills/cae-axioms/references/layer-citations.md)。
- **薄入口与标准库内部包 `_axiom_lib/`**：[axiom_gate.py](../template/user-guard/skills/cae-axioms/scripts/axiom_gate.py) 经重解析点校验后装载 `_axiom_lib/{contract,lean_gate,evidence,rules,case,replay}.py` 与真内核驱动 `KernelAudit.lean`，保证各子命令共用单一 Schema 与判定核。

### 2. 状态机安全不变量、双哈希失活与净室 `packet_replay`

- **单源严格 Schema、分档禁区与前驱哈希链**：拒绝未知键、重复 JSON 键、布尔冒充整数与字符串真值强转；`non_formalized_zones` 按 `--profile core` 与 `cae` 隔离以防连续分析与物理标签倒灌第一层；每次推进重算 `stage_digest` 与 `immutable_conflict_history` 哈希链并持跨平台文件锁写盘。
- **双哈希精准失活与冲突吸收态**：每个锚定文件同时记录 `raw_sha256` 与 `\r\n -> \n` 归一化的 `normalized_sha256`。第 $k$ 关源码漂移仅将第 $k$ 关及下游置为 `STALE_INVALIDATED`。`HALT_ROOT_CONFLICT`、`HALT_CLOSURE_CONFLICT` 与 `HALT_VV_CONFLICT` 绝不因文件漂移解锁，仅开放 `rebase_ontology` 与 `downgrade_claim` 出边，冲突派生子单永久锁定 `ORIGINAL_UNSAT_DOWNGRADED_OR_REBASED` 而不被后续 `advance` 覆写。
- **净室复演与票据强绑定**：`export-packet` 剥离主会话自评结论，输出分支无关的固定盲审模板与 `blobs`，并自动排除案卷自身以防受跟踪案卷触发文件树漂移。升格 `VERIFIED_*` 需经支持 `--clean-room` 的后端（`codex`、`claude` 或 `dsh`；单装 Antigravity 最高止步 `STRUCTURE_PASSED`），严禁脱离 `verify-replay` 整单升格回执在纯文本报告中口头颁发状态标签。`verify-replay` 交叉验签精确绑定当前 `packet_sha256` 的 `APPROVED` 票据、机械对账账本（默认核验完整 32 位 `run_id`，向后兼容旧式短标题加目录路径）、零改动净室回执（兼容 `<HOME>` 与 `<TEMP>` 脱敏路径还原）及逐关盲推断言，绝不自动执行包内命令。含实跑探针时升格须传 `--allow-probe-exec`，且 `exhaustive_domain` 探针须输出结构化 `verified_domain` 清单逐元素对账。

### 3. 纯核 Lean 4 反空真门禁与真内核重放

- **静态预检硬短路**：剥离注释、原始字符串与字符字面量并保留插值字符串内嵌代码，逐词法拦截不安全原语与元编程指令（`sorry`、`sorryAx`、`admit`、`axiom`、`unsafe`、`partial`、`opaque`、`implemented_by`、`extern`、`csimp`、`initialize`、`run_cmd`、`native_decide`、`macro_rules`、`elab_rules`、`#eval`、`#reduce` 等）。静态预检、原生与 WSL 真内核三层统一校验受审源码模块身份（拒绝保留名 `Init`、禁名与含点号非法模块文件）并共用 `Init` 及本轮合法源码模块白名单，仅独占行放行 `set_option autoImplicit false` 并核验零前提 `Nonempty` 见证。
- **受控真内核编译与重放（`--run-lean` / `--wsl-lean`）**：内置目录真内核校验锁定黄金版本前缀 Lean `4.36.x`（版本失配报 `GOLDEN_BASELINE_VERSION_MISMATCH` 拒绝静默跳过，自定义目录含 `LogicCore.lean` 时诚实输出版本跳过提示），并锁验 `KernelAudit.lean` SHA-256。原生与 WSL 编译 `.olean` 前先对受审模块按 `import` 依赖执行确定性拓扑排序（循环导入显式拦截），在洁净临时目录与隔离 `LEAN_PATH` 中完成编译，随后禁初始化器执行 `Kernel.Environment.replay`，逐常量核查 `collectAxioms` 闭包属于 `{propext, Classical.choice, Quot.sound}` 与 `LogicCore.lean` 44 条黄金签名。四份纯核骨架均零 Mathlib、零 Lake，Windows 与 WSL2 可独立校验。
