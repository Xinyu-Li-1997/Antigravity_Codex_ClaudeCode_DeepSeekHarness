# 分层架构、钩子协议与运维参考

本文面向配置仓库维护者与审计人员，说明单仓双域架构、严格单向依赖、连续性钩子协议、受控公理核验模块、动态代理卡片与升级卸载机制。

## 一、严格单向依赖与单源结构

![单仓双域架构与五端分发拓扑](assets/runtime-architecture-panorama.svg)

本地离线交互浏览可打开[运行域与全仓架构交互式全貌](assets/runtime-architecture-panorama.html)与[公理机器交互式全貌](assets/axiom-machine-panorama.html)。两套全貌视图分别由 `install.py --export-panorama` 与 `cae_axioms.py export-panorama` 单源导出，并由 `--check` 校验同步。

全部运行期与公理核验代码集中维护于 `runtime/`，统一要求 **Python 3.14+ 纯标准库**。由 [CHARTER.md](../CHARTER.md)、`runtime/l3_meta/charter_check.py`（入口 `install.py --verify-charter`）与 `tests/test_l3_meta_install.py` 的 AST 导入边界测试静态校验以下边界约束：

1. `runtime/l0_core/core.py`：仅依赖标准库。提供路径与重解析点安全判定（识别并放行 Windows OneDrive、Google Drive 含“我的云端硬盘”、Cloud Files 与 WOF 合法重解析标签，拦截符号链接与目录联接）、原子写入（本机文件支持 `st_nlink == 1` 硬链接拒绝与权限位控制）、跨平台建议性文件锁、有界严格 LF JSONL 迭代、配置深合并、版本解析（`parse_version_key`）、末非空行对称包裹结论提取（`parse_terminal_verdict`）、本机状态回执目录定位（`local_state_receipt_dir`），以及全仓复用的有界无符号链接只读 SQLite 临时快照（`readonly_sqlite_snapshot`，对存在非空传统回滚日志 `-journal` 的库予以拒绝保护，在 `0o700` 专用临时目录复制主库及 `-wal`、`-shm` 旁文件并以 `?mode=ro` 与 `PRAGMA query_only = ON` 合并最新 WAL 帧，对宿主原库零写入零锁干扰）与标识符转义（`quote_sqlite_ident`）。
2. `runtime/l1_continuity/`：仅依赖 L0 与标准库，**严禁导入 `runtime.history`、`runtime.axioms`、L2 或 L3**。
   - `transcript.py`：单遍增量游标解析 JSONL 与 `.jsonl.zst`（基于标准库 `compression.zstd` 有界流式解压）转录（覆盖标准工具调用与 `apply_patch` 文件修改工具）、Codex `<skill>` 技能注入块剥离与结构化问答提取、Antigravity `CHECKPOINT`、`[plan review]` 与 `update_steps` 任务清单状态、Antigravity 最新用户轮次的外层 `<GRILL_ME>` 或首行 `/grill-me` 触发条件、`<TEAMWORK>` 标记及 `ask_question` 调用记录、子代理 `rootConversationId` 识别、单轮工具步数统计、长转贴折叠，并复用 `core.readonly_sqlite_snapshot`（当 `thread_history_1.sqlite` 超过 `256 MiB` 时切换只读 URI 流式查询，零字节 WAL 时附加 `?mode=ro&immutable=1` 保持旁文件零残留，并支持 `<sid>_<epoch_id>` 重跑分片关联）只读提取 Codex SQLite 用户原话；游标在文件替换、截短或内容指纹变化时自动重置并同步清理旧阶段标记。
   - `recovery.py`：记录本会话的用户原话，并在首次需要时加载 `.cae/project_anchors.md`（已移除零压缩场景下的 `phase-reanchor` 周期注入）。Antigravity `PreInvocation(invocationNum != 0)` 启用全区间流式 `checkpoint` 快速路径，分级会话健康提示仅写入 `injectSteps[0].systemMessage.metadata.user_markdown` 以保持零模型上下文消耗。压缩或恢复后，脚本在字符预算内提供用户指令、课题基准和近期回执摘要。重要决定须核对原始提问、实际选择、批准范围及相邻答复。Antigravity 任务清单全部完成或规划审查收尾时，脚本还会注入一次核对提醒。
   - `handoff.py`：长会话压缩计数提醒（计数独立存放于 `state/handoff/counts/`）与三类确定性 `Stop` 检测：（a）三端通用的空可见正文回复；（b）Antigravity 上无工具调用且不处于未闭合代码块内时的三类情形，即末尾悬空冒号引出句（自动豁免 `--card` 返回的离线选型卡 `file:///` 链接）、外层 `<GRILL_ME>` 或首行 `/grill-me` 轮次未调用 `ask_question` 工具（正文普通提及不误触发，且在同时带有 `<TEAMWORK>` 并进入规划或协作交付时不误冲突触发），以及句尾悬空选项引出句；（c）无清单重度回合（`>= 20` 步工具、多轮会话且本轮尚未执行收尾注入）的按用户轮次单次核对提醒。上述续接均按会话及用户轮次偏移或文本指纹单次去重，确保同一用户轮次最多触发一次，防止重复循环。
   - `uguard_hook.py`：Antigravity、Codex 与 Claude Code 三端共用单进程入口（DSH 与 OpenCode 采用客户端原生压缩，不注册外部钩子），在顶层统一经 `_in_peer_subagent()` 与 `transcript.is_subagent_payload` 短路放行跨端无头子进程及内置子代理或协作分片载荷，避免触发宿主连续性注入或历史触发；仅在 `Stop` 正常结束、非子代理载荷、非缺少转录路径的插件根目录调用且本地历史配置已启用时，以短时独立子进程方式触发 `cae_history.py on-stop`，异常时静默放行。
3. `runtime/history/` 仅依赖 L0 与标准库，独立于 L1。会话结束钩子通过子进程提交本轮归档请求。手动或定时补扫经来源核对、归档交付和本机索引更新后，按需发布读回回执。采集范围、排除条件、SQLite 事务、WSL 宿主卷和调度前提详见[私人历史库指南](private-history.md)。
4. `runtime/l2_interop/` 依赖 L0 与标准库。`catalog.py` 检查五端命令、模型目录和认证就绪状态，`select_card.py` 生成本地离线选型卡，`peer_agent.py` 执行调用并在五端无头事件流中以 $O(1)$ 内存记录峰值输入水位 `peak_input_tokens` 与内部压缩标记 `compaction_detected` 回执遥测。L1 独立读取近期回执，不导入 L2。调用约束和判读示例见[跨端技能的写入范围与隔离条件](../template/skills/cae-interop/SKILL.md#写入范围与隔离条件)和[回执与错误处理](../template/skills/cae-interop/SKILL.md#回执与错误处理)。
5. `runtime/axioms/`：仅依赖 L0 与标准库，与 L1、L2 和 `history` 彼此隔离，并与本仓库运行域分层解耦（本仓库运行域仅作为有限上下文有损信道下的一条工程应用链）。目录下全部非 `__init__.py` 的平铺 `.py` 模块随 `cae-axioms` 技能确定性打包分发：统一命令行与 Lean 4.36.0 `KernelAudit.lean` 内核重放调度入口为 `cae_axioms.py`，核心引擎由带类型相继式推导图与净室保真包演算核（`sequent_ast.py`、`sequent_finite.py`、`sequent_lean.py` 与 `sequent_engine.py`，含端口 α-全等拼装、前提赤字清算、`logic_root_only`、`pure_math_only` 与 `allowed_hypotheses` 策略、常驻爆炸原理阻断、`domain_scope` 物理子区域互斥隔离、`FINITE_DOMAIN_PRECONDITION_VIOLATED` 前置校验与多步组合 Lean 模块编译）、三维单向无环受控词表与五元十分册案例核验引擎（`lean_registry.py`、`lexicon_core.py`、`anchor_audit.py`、`case_audit.py` 与 `lexicon_engine.py`，含 14 学科扇区（`1+5+6+2` 四环架构）× 4 贯穿底线［第 3 底线为分层可识别偏差、可测残差与全局连续参考空间］、纯逻辑根零算术载体纯洁性校验、四环三级单向防倒灌［含 12 个上游扇区禁离散倒灌］、四态逻辑裁定［含 `UNPROVEN_NO_GRAPH_PATH` 无单向推导路径状态命名与 `domain_scope` 子区域隔离］、`verify-references`、`slice`、`audit-doc`、`audit-anchors` 与 10 篇专栏 `verify-column`）以及零外链离线三维可拖动全貌导出模块（`panorama.py`）组成；现役概念、公开定理、多态结构体与机制案例的实时精确规模单源载于[三维公理图规格汇编总序](axiom-column/00-index-and-methodology.md)与[公理机器交互式全貌](assets/axiom-machine-panorama.html)。
6. `runtime/l3_meta/` 与根目录 `install.py`：可依赖 L0 至 L2，仅以文件分发或独立子进程方式对接 `axioms`。负责五端环境探测（`probe.py`）、条件规则与动态代理卡片及自定义斜杠命令生成（`render.py`）、五端原子部署与失败逆向回滚、旧资产备份清理及只读一致性检查（`deploy.py`，支持 `--opencode-home` 与 Linux 及 WSL 未安装 OpenCode 安全兼容，入口 `--audit-upgrade`）、运行域与全仓架构全貌单源导出（`runtime_panorama.py`，入口 `--export-panorama`）、双侧五端环境与版本核查（`evolve.py`，含 OpenCode 发行源比对与 `opencode.json` 272K 限流解除核查，入口 `--full-scan`），以及八项单向总控核验（`charter_check.py`，入口 `--verify-charter`，涵盖 5 客户端 × 2 平台 × 2 模式 = 20 组合内存渲染矩阵、`template/skills/` 精确五技能目录、`template/commands/` 五份命令模板、`NOTICE` 归属、`docs/assets/` 全貌视图、`asset-licenses.json` SHA-256 与 `.timestamps/` 断链及脱敏扫描）。

## 二、客户端钩子事件约定（无 `PreToolUse`）

权限与写边界交由各客户端原生沙箱执行，本仓库不注册 `PreToolUse`：

| 客户端 | 注册事件 | 注入与续接方式 |
| --- | --- | --- |
| Antigravity | `SessionStart`、`PreInvocation`、`Stop` | 通过 `injectSteps` 在初次需要时加载基准，在新 `CHECKPOINT` 后恢复摘要（`PreInvocation(invocationNum != 0)` 无新压缩点时走全区间流式快速路径），在清单或规划审查收尾时提醒核对；分级会话健康提示仅写入 `metadata.user_markdown` 供用户侧查看。`Stop` 默认返回 `allow`，遇上文列出的未完成情形或无清单重度回合时可返回一次 `continue`。 |
| Codex 与 Claude Code | `SessionStart`（`compact` 或 `resume`）、`PostCompact`、`UserPromptSubmit`、`Stop` | 首次 `UserPromptSubmit` 按需加载基准。压缩或恢复时，`SessionStart` 通过 `hookSpecificOutput.additionalContext` 提供恢复摘要。`Stop` 对空回复或无清单重度回合可返回一次 `block` 并给出原因。 |
| DeepSeek Harness 与 OpenCode | 无外部生命周期钩子 | 采用客户端原生上下文压缩与原生沙箱（OpenCode 额外依托 `opencode.json` 声明式权限与 15% 自动压缩余量运行），按需调用已分发技能与受管斜杠命令 |

`install.py` 写入钩子命令时统一将 Python 3.14 可执行路径规范为带引号的正斜杠格式（如 `"C:/.../python.exe"`），兼容 Windows `cmd.exe`、PowerShell、Git Bash、Linux 与 WSL `sh`。

<a id="配置合并备份和恢复"></a>

## 三、资产归属、升级迁移与卸载

1. **动态代理卡片与受管斜杠命令**：`template/_shared/agents_spec.json` 单源定义四张本端只读与净室子代理卡片（`readonly-auditor`、`readonly-collaborator`、`readonly-reader`、`readonly-clean`），由安装器按端渲染至 Antigravity（启用 `subagent: true`、`mainAgent: false`，其中 `readonly-clean.md` 启用 `inheritCustomizations: false` 与 `inheritMcp: false`）、Codex（TOML 格式，其中 `readonly-clean.toml` 启用 `skip_host_skill_discovery = true`）、Claude Code（其中 `readonly-clean.md` 启用 `omitClaudeMd: true`）与 OpenCode（含 V2 默认全拒声明式只读 `permissions`、`*.env` 读取保护及 `readonly-clean.md` 的 `skill: deny`，其中 `readonly-auditor` 与 `readonly-clean` 均声明 `mode: all`），并在 Antigravity 插件内渲染带 `disable-model-invocation: true` 的手动斜杠技能 `skills/self-check/SKILL.md`；旧版 `peer-*` 跨端包装卡片已全面退役并在升级时自动清理。`template/commands/` 下的 `grill-me.md`、`review.md`、`clean-review.md`、`peer-card.md`、`self-check.md` 定向渲染分发至 OpenCode `~/.config/opencode/commands/*.md` 与 Claude Code `~/.claude/commands/*.md`。五份受管 `commands/*.md` 均携带 `<!-- user-guard:managed-command -->` 受管注释标记，安装与卸载均不覆盖、不误删未带受管标记的同名用户自建命令文件。
2. **非破坏性合并**：
   - 规则文件使用 `<!-- user-guard:managed:start -->` 与 `<!-- user-guard:managed:end -->` 划定受管区段，合并与卸载均完整保留区段外自定义正文。
   - Claude `settings.json` 更新时仅替换受管钩子条目（同时清除旧版 `PreToolUse`），保留供应商 `env` 与用户自定义钩子。
   - Codex `config.toml` 与 Antigravity `mcp_config.json` 仅在缺失时补齐 `hooks = true`（若存在旧版安装器写入的 `codex_hooks = true` 则在 `[features]` 作用域内原地无损迁移为 `hooks = true`，同时保留用户显式关闭项）与 Zotero MCP（大小写不敏感判重；当默认宿主机根目录已由 CC Switch 托管 `zotero` MCP 时跳过自动注入），不覆盖已有项。
   - OpenCode 的用户字段、受管默认值及子代理深度迁移按下文的[配置归属规则](#opencode-配置归属与恢复)处理。
3. **升级迁移与旧资产清理**：
   - 全局规则唯一源模板为 `template/rules/global_rules.tmpl`（非 `.md` 后缀），安装期按 5 客户端 × 2 平台 × 2 模式（`full` 与 `--runtime-only`）共 20 种组合分别展开（各组合常驻渲染全局规则 `<= 2,560` UTF-8 字节、根目录 `AGENTS.md <= 3,584` 字节），五端全局规则均不列举硬编码斜杠命令。`template/skills/` 子目录与五项受管技能（`cae-interop`、`cae-history`、`cae-writing`、`cae-numerical`、`cae-axioms`）严格一一对应，不保留未分发技能目录。
   - 升级前自动将 `skills/cae-harness/fleet_profile.local.json` 迁移至 `skills/cae-interop/fleet_profile.local.json`。随后按已知旧清单将旧版 `skills/cae-harness/`、`skills/fleet-evolve/`、已退役钩子脚本及旧版 `skills/cae-axioms/` 遗留文件先备份至本地状态备份目录再移除，同时完整保留 `*.local.json`、`*.local.jsonl`、`*.local.md` 本地扩充文件与 `state/handoff/policy.json`，并通过 Antigravity `.user-guard-antigravity.json` 对用户 `config.json` 提供无损归属保护。
   - 指定 `--runtime-only` 时仅安装 `cae-interop` 与 `cae-history`，同步裁剪全局规则中的科研技能引用，并将同机先前已安装的受管 `cae-writing`、`cae-numerical`、`cae-axioms` 文件先备份再自动回收（保留 `*.local.*` 与用户自建文件）。
   - 云盘同步目录隔离：云盘同步工具应忽略 `.gemini/`、`.codex/`、`.claude/`、`.dsh/`、全局 `.config/opencode/`（或自定义 `OPENCODE_CONFIG_DIR`）、项目级 `.opencode/`、`.git/`、`.agents/subagent_receipts/`、`state/receipts/` 与 `.integration-evidence/`。
4. **只读一致性检查。** `install.py --audit-upgrade` 比对预期分发内容与已安装文件，不更新受管配置。检查 `summary.all_aligned`。Windows 联动 WSL 时，再核对 `wsl_all_aligned` 和 `dual_side_aligned`。分侧运行时分别保留两侧结果。仅凭命令退出码无法判断安装是否一致。

### OpenCode 配置归属与恢复

升级前备份 `opencode.json` 和同目录下的 `.user-guard-opencode.json`，核对二者来自同一时点。**若曾用 6.5.2 迁移用户自设的 `subagent_depth: 1`，请先查迁移前的备份。** 旧清单可能把该同值字段记为安装器新增，仅凭迁移后的文件无法区分两种来源。未核实前暂停卸载，不得仅依默认值推断归属。

安装器先核对用户配置与旧清单，再迁移子代理深度，最后补齐缺失的默认项。默认项包括 `experimental.subagent_depth = 1`、自动压缩及其 15% 余量和供应商窗口上限。缺少 `-opencode.provider.openai-context-caps` 时将其加入插件列表。已有 `mcp`、`model`、自定义 `providers` 和无关的 `experimental` 字段予以保留。

| 原配置及归属 | 升级和卸载时的处理 |
| --- | --- |
| 用户自配顶层 `subagent_depth`，新位置为空 | 将值移至 `experimental.subagent_depth`，即使等于默认值也保留用户归属。卸载时保留迁移后的字段。 |
| 清单记有旧位置，旧值仍为受管默认值 | 移除旧位置。保留已有的新位置用户值。新位置缺失时由安装器补齐并登记。 |
| 两处用户值不同，或字段类型不合法 | 停止合并，先核对备份和用户选择。 |
| 无归属清单 | 卸载时仍校验配置格式。格式错误时停止，校验通过时原样保留配置文件，不凭插件名认定字段归属。 |
| 清单无法解析、版本不支持或字段格式错误 | 停止操作并核实原清单。即使配置文件已移除，也不直接清理无法识别的清单。 |

清单记录是否新建文件（`created_file`）、新增字段路径（`added_paths`）及是否添加插件（`added_plugin`）。若安装器向用户原有的空对象或空插件列表补入默认项，可选字段 `preserved_empty` 会记录这些路径。旧清单缺少此字段时，无法凭现有默认值还原原先的空对象或空列表。

卸载仅移除清单中仍与受管默认值一致的字段，以及有新增记录的受管插件。移除后保留 `preserved_empty` 所记的空对象和空列表。仅当安装器创建文件且剥离后对象为空时才删除该配置文件。恢复时先在隔离目录核对同批备份，检查重复安装和卸载后的实际字段，再决定是否在本机恢复。

### 候选版本与发布验收

按[仓库审校规程](../AGENTS.md#封版前四阶按需审校规程)执行。日常研发依次完成总纲核验、单元测试与固定版本内核重放。重要发布继续完成独立架构及单源审查、语体终校和经批准的双侧实机验收。保留候选源码、测试及辅助输入摘要。任一输入变更后重新确定候选并复验，明确列出跳过项、模拟条件及未触发分支。

仓库根目录 `.integration-evidence/` 下的私有验收材料，只有在 Git 已忽略且未跟踪、路径安全、文件为非符号链接且硬链接计数为 1 的普通文件时，才可免列公开资产许可清单。隐私检查仍核对该目录下的路径和链接，按 UTF-8 文本扫描文件内容，不按扩展名豁免。二进制、压缩包及其他编码的内容须另行核实，不能据此判定已完成脱敏。

[持续集成工作流](../.github/workflows/ci.yml)在 Windows 和 Ubuntu 上分步核验总纲、双域生成物、公理与内核、隔离分发、无 Lean 环境下的精简安装、单元测试和工作树状态。实机验收还须回查 Windows 与 WSL 的实际安装副本、注册、授权和事件触发，并由全新只读会话独立核对。发布前按[封版核查表](author-inquiry-checklist.md#4-双侧实测与封版发布核查表)完成脱敏、许可和版本核查。分支推送及标签创建分别按授权执行，待同一候选的分支和标签工作流均通过后，再发布经审定的说明并核查归档。

### 安装副本中的许可与归属声明

`install.py`（`runtime/l3_meta/deploy.py`）在部署时自动将仓库根目录的 `LICENSE`（Apache License 2.0）与 `NOTICE` 复制至 Antigravity 的 `user-guard` 插件根目录以及五客户端各自受管的每项技能根目录（`skills/cae-interop/`、`skills/cae-history/`、`skills/cae-writing/`、`skills/cae-numerical/`、`skills/cae-axioms/`）。该随附范围仅说明安装器写入的受管文件位置，不影响使用者在课题目录独立创作的求解器代码、推导与论文数据；单独抽离或再分发本仓库组件时仍须核对实际包含的文件与归属声明。
