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
   - **课题基准**。`parse_project_anchors` 跟踪代码围栏，按 CommonMark 0.31 的 ATX 标题规则（`_ATX_HEADING_RE`）识别四节标题。它根据 `REQUIRED_ANCHOR_HEADINGS` 和 `LEGACY_ANCHOR_HEADINGS` 区分新版与旧版，返回 `heading_set_kind`。
   - **数据库**。`quote_sqlite_ident` 转义 SQLite 标识符。`readonly_sqlite_snapshot` 先写入 `owner.json`，再对临时快照执行 `PRAGMA quick_check(1)`。并发写入导致一致性检查持续失败时，函数在有限次退避重试后抛出 `SnapshotConsistencyError`。
2. `runtime/l1_continuity/`（L1 会话连续性层）：仅依赖 L0 与标准库，**严禁导入 `runtime.history`、`runtime.l2_interop`、`runtime.axioms` 或顶层装配部署层（L3，`runtime/l3_meta/`）**。
   - `transcript.py`：单遍增量游标解析 JSONL 与 `.jsonl.zst`（基于标准库 `compression.zstd` 有界流式解压）会话记录、剥离 Codex `<skill>` 注入块并提取结构化问答、识别 Antigravity `CHECKPOINT` 与子代理调用载荷，并复用 `core.readonly_sqlite_snapshot`（超大 `thread_history_1.sqlite` 自动切换为只读统一资源标识符（Uniform Resource Identifier，简称 URI）流式查询）提取 Codex 用户原话。
   - `recovery.py` 记录本会话用户原话，遮蔽私钥块、API 令牌与显式口令。加载 `.cae/project_anchors.md` 时，同时限制字符数和 UTF-8 字节数。先为各节标题预留空间，再按第 2、3、4、1 节的顺序分配剩余预算，各节均可能截断。压缩或会话恢复后，模块按预算提供历轮原话、课题基准和近期子任务回执摘要。
   - `uguard_hook.py`：Antigravity、Codex 与 Claude Code 三端共用单进程入口（DeepSeek Harness（DSH）与 OpenCode 依托客户端原生上下文压缩运行，不注册外部钩子），实施硬超时非阻塞放行、进程级重入防护以及子代理与跨端无头子进程顶层快速放行（不含任何 `Stop` 阻断续接脚本）；仅在正常主会话 `Stop` 结束且历史归档已启用时，以异步独立子进程调用 `cae_history.py on-stop`。
3. `runtime/history/` 仅依赖 L0 与标准库。`cae_history.py` 是命令行入口。归档与检索的核心实现分为 6 个平铺模块。
   - `history_core.py` 组织初始化、同步、会话结束采集与补建索引。`history_collect.py` 发现会话文件和数据库，合并 Codex 分片并采集规划附件。
   - `history_sources.py` 解析不同客户端的可见对话、工作目录和回执。`history_sanitize.py` 过滤隐藏内容并脱敏。
   - `history_store.py` 维护归档、云盘清单、递增批次序号与单文档索引更新。`history_query.py` 负责索引重建与中断恢复、全文检索和会话摘要分页。使用 `since --after <起始时间> --cwd <目录> --cursor <游标>` 查询，首页省略 `--cursor`，续页使用上一页的 `next_cursor`。
   - 另由 `history_schedule.py` 管理系统定时任务，`transcript_events.py` 识别结构化会话事件。本机采集、SQLite FTS5 全文索引和云盘同步分别报告状态，详见[私人历史库指南](private-history.md)。
4. `runtime/l2_interop/` 仅依赖 L0 与标准库。跨客户端调度分为 4 个平铺模块。
   - `peer_agent.py` 读取指令，调度子进程并执行 `--verify-cmd`。`peer_overlays.py` 生成各端命令、临时配置与权限限制。无头 Codex 执行时附加 `--no-subagents`、`--disable multi_agent_v2` 和 `--disable multi_agent`，配合 `UGUARD_PEER_DEPTH=1` 限制调用深度。
   - `peer_stream.py` 解析事件流，统计输入峰值、压缩和终止原因。`peer_worktree.py` 核对 Git 基线、暂存区和工作树，按归属决定回滚范围，并管理仓外回执目录。超出写入白名单时返回退出码 `3`，处置方式见[退出码约定](../template/skills/cae-interop/SKILL.md#退出码约定事件流统计与越界回滚)。
   - 配套工具中，`catalog.py` 核对 `agy models`、`codex debug models`、`opencode models` 与本机推理挡位，`select_card.py` 生成离线选型卡。`slice_budget.py` 流式计算提示词与文件行段的输入规模，`r6_verify.py` 复核原文件行号和无先验审查提示词。详见[跨客户端协作调度](../template/skills/cae-interop/SKILL.md)。
5. `runtime/axioms/` 负责形式化前提核验，仅依赖 L0 与标准库，禁止与 L1、L2、`history` 和 L3 交叉导入。`template/skills/{cae-numerical,cae-writing}/` 提供计算验证与写作规范。
   - `runtime/axioms/`（`cae_axioms.py`、`meta_audit.py`、`anchor_audit.py`、`panorama.py`）随 `cae-axioms` 与 `KernelMetaAudit.lean` 分发，基于固定版本 **Lean 4.36.0** `Init` 执行编译前原生解析器语法白名单扫描、全新临时目录纯源码重编、`trustLevel = 0` 内核重放、受限上下文结构体 `Ctx` 文法与非退化模型约束 `ND(c)` 校验、矛盾阻断优先序命题诊断、已提交补充前提合取子句逐项不可删减性分级、语法树级标识符一对一匿名重命名、交互终端 8 位随机挑战工作区外五文件 SHA-256（安全散列算法第 2 代 256 位）锁定摘要，以及单源复用 L0 标题规则的 `.cae/project_anchors.md` 四节基准文件检查，详见[形式化前提核验器使用说明](axiom-machine-guide.md)。
   - `cae-numerical`（`SKILL.md` 与 `references/verification-baseline.md`）与 `cae-writing`（`SKILL.md` 与 `references/*.md`）均仅提供文档，不附带 `scripts/` 目录。具体课题的定量计算验证直接在课题自身代码库中调用目标问题原始定义执行。
6. `runtime/l3_meta/` 与根目录 `install.py`（L3 顶层装配部署层）：仅导入标准库、L0–L2 与 `history`，以文件打包或独立子进程方式对接形式化核验模块与规范技能。包含可执行文件探测（`probe.py`，剥离当前工作目录阻断同目录二进制劫持）、20 组合条件渲染与配置归属计算（`render.py`）、基于 `.user-guard-manifest.json` 与 `legacy_v7_hashes.json` 按路径及哈希摘要部署、无清单新路径冲突保护与安全卸载（`deploy.py`）、静态架构流程图导出（`runtime_panorama.py`）、接入 `catalog` 可用模型核对、`--no-subagents` 参数监控与跨侧布尔 `adaptation_ok is True` 判定的环境核查（`evolve.py`），以及包含临时沙盒真实部署和脱离仓库 `PYTHONPATH` 自检的总控核验器（`charter_check.py`）。

## 二、客户端钩子事件约定（无 `PreToolUse`）

安装器动态枚举 `runtime/l1_continuity/` 的平铺脚本，将入口单独部署为 `hooks/uguard_hook.py`，其余脚本与 L0 的 `core.py`、空 `__init__.py` 一并放入 `hooks/_lib/`。模块重名时终止组装。文件权限和目录隔离由客户端原生沙箱执行。三端均不注册 `PreToolUse`，也不在 `Stop` 阻断或循环续接会话。

| 客户端 | 注册事件 | 配置文件位置与运行行为 |
| --- | --- | --- |
| **Antigravity** | `SessionStart`、`PreInvocation`、`Stop` | 写入插件目录 `hooks.json` 的 `user-guard-lifecycle` 节点，采用相对路径 `./hooks/uguard_hook.py`；首次需要时读取 `.cae/project_anchors.md`，在新 `CHECKPOINT` 后提供压缩恢复摘要，多次压缩提醒仅写入 `metadata.user_markdown`。`Stop` 非阻塞触发轻量历史采集并返回放行。 |
| **Codex** | `SessionStart`、`UserPromptSubmit`、`PostToolUse`、`Stop` | 写入 `~/.codex/hooks.json` 的 `hooks` 节点。普通 `SessionStart` 可加载课题基准，压缩或恢复后通过 `hookSpecificOutput.additionalContext` 提供摘要。`UserPromptSubmit` 记录用户原话，首次提交时检查基准加载状态，按需补入。`PostToolUse` 仅匹配 `request_user_input`，记录各题答复与备注。`Stop` 异步触发 `cae_history.py on-stop`。 |
| **Claude Code** | `SessionStart`、`UserPromptSubmit`、`PostToolUse`、`Stop` | 合并写入 `~/.claude/settings.json` 的 `hooks` 节点，保留个人钩子与供应商 `env`。`PostToolUse` 仅匹配 `AskUserQuestion`，记录用户答复。其余三个事件与 Codex 作用相同。 |
| **DeepSeek Harness 与 OpenCode** | 无外部生命周期钩子 | 采用客户端原生上下文压缩与原生沙箱（OpenCode 依托 `opencode.json` 声明式权限与 `15%` 自动压缩余量缓冲区运行），日常按需调用五项受管技能与隔离只读角色。 |

渲染钩子命令时，可移植操作系统接口（Portable Operating System Interface，简称 POSIX）平台统一采用单引号字面量包裹解释器与脚本路径以阻断反引号及 `$` 命令替换展开；Windows 平台上的 Claude Code `settings.json` 由 Git Bash 执行，统一采用不带 PowerShell `& ` 调用前缀的双引号正斜杠路径格式。

<a id="配置合并备份和恢复"></a>

## 三、资产归属、升级迁移与卸载

1. **四端隔离只读子代理卡片权限约束**：`template/_shared/agents_spec.json` 统一定义四张隔离只读子代理卡片（`readonly-auditor`、`readonly-collaborator`、`readonly-reader`、`readonly-clean`；DSH 使用内置只读子代理，不分发外部卡片），全部卡片均包含 `.vtk`、`.cgns`、`.h5` 等大型二进制数据或场文件止读保护，其中 `readonly-clean` 保持领域无关：
   - Antigravity：四卡均显式声明 `subagent: true`、`mainAgent: false`、`inheritMcp: false` 并移除联网工具 `search_web`，`readonly-clean.md` 额外声明 `inheritCustomizations: false`；`plugin.json` 仅保留官方公开顶层字段。
   - Codex：渲染为 TOML（Tom's Obvious Minimal Language）配置格式，`sandbox_mode = "read-only"`，不预设固定模型型号，直接继承父会话选定模型。
   - Claude Code：`disallowedTools` 完整禁用 `Write`、`Edit`、`MultiEdit`、`NotebookEdit`、`Bash`、`Agent`、`WebFetch`、`WebSearch` 八项工具，设置 `maxTurns: 35`（`readonly-clean.md` 启用 `omitClaudeMd: true`）。
   - OpenCode：四张只读卡均在 `permission` 中设置 `grep: deny`，防止通过内容搜索绕过文件读取限制。各卡拒绝写入与命令执行并显式拦截 `*.env*`、`*.pem`、`*.key` 敏感文件读取（仅放行 `*.env.example` 示例模板），`readonly-clean.md` 在 `permission` 中设置 `skill: deny`。
2. **非破坏性配置合并与宿主文件保护**：
   - 规则文件使用 `<!-- user-guard:managed:start -->` 与 `<!-- user-guard:managed:end -->` 划定受管区段，合并与卸载均完整保留区段外用户自定义正文。
   - Antigravity 官方默认自动启用已安装插件，安装与升级对宿主机 `~/.gemini/config/config.json` 与 `~/.gemini/config/mcp_config.json` 保持零写入、零创建。
   - Claude `settings.json` 更新时仅替换受管钩子命令，保留供应商环境变量与用户个人钩子；Codex `config.toml` 仅在缺失时非破坏性补齐 `hooks = true`（支持遗留 `codex_hooks = true` 原位无损迁移），卸载时按归属元数据仅回退安装器新增的受管区段。
   - OpenCode 的受管结构默认值、已退役默认模型项剥离与子代理深度迁移按下文[OpenCode 配置归属与恢复](#opencode-配置归属与恢复)执行。
3. **升级、预演与卸载共用的路径与哈希精确清理及无清单冲突保护**：
   - 已部署客户端通过 `.user-guard-manifest.json` 记录当前版本受管文件的相对路径与 SHA-256 摘要；针对无清单历史环境及已退役历史资产（包含旧版 Claude Code 与 OpenCode `commands/{grill-me,review,clean-review,peer-card,self-check}.md`、Antigravity `skills/self-check/SKILL.md`、五端跨目录复制的 `skills/cae-interop/references/author-inquiry-checklist.md` 及 V7 静态词表文件），升级、预演（`--audit-upgrade` 与 `--dry-run`）和卸载（`--uninstall`）**三条路径统一调用同一哈希校验器**。
   - 校验器同时比对 `runtime/l3_meta/legacy_v7_hashes.json` 中的静态历史 SHA-256 集合与跨平台路径槽位 LF 归一规范化模板（`canonical_templates`，兼容 POSIX `shlex.quote` 单引号、Git Bash 双引号与 Windows PowerShell `& "..."` 路径格式，对历史 `commands/*.md` 先校验末尾独立行 `<!-- user-guard:managed-command -->` 标记再还原单一脚本或清单路径槽位比对全文 LF SHA-256）。若拟写入的纯受管独立路径在磁盘上已存在不同字节内容的同名文件，且该相对路径既不在既有受管清单也不在 `legacy_v7_hashes.json` 与 `canonical_templates` 中，安装器显式抛出 `ValueError` 中止操作，拒绝覆盖用户自建同名笔记；缺失清单回退卸载时，仅在磁盘文件字节与当前现役渲染产物完全一致或命中历史哈希账本时才允许删除，凡用户改写或不同内容的自建同名文件均原样保留；仅当已退役文件被精确回收且目录变空时，才自动移除空的子目录。
   - 指定 `--runtime-only` 时仅安装 `cae-interop` 与 `cae-history`，同步裁剪全局规则与 Antigravity 插件建议提示词中的 `cae-axioms`、`cae-numerical`、`cae-writing` 引用，并按同一哈希归属原则精确回收未改动的受管技能文件（保留 `*.local.*` 与用户修改文件）。
   - 云盘同步目录隔离：私人云盘同步客户端须排除 `.gemini/`、`.codex/`、`.claude/`、`.dsh/`、全局 `.config/opencode/`（或自定义 `OPENCODE_CONFIG_DIR`）、项目级 `.opencode/`、OpenCode 本机数据目录、`.git/`、`.agents/subagent_receipts/`、`state/receipts/`、本机回执目录、历史状态根目录与 `.integration-evidence/`。
4. **只读一致性检查**：`install.py --audit-upgrade` 比对预期渲染产物、待回收历史遗留项与磁盘实装文件，全程不修改磁盘配置。Windows 联动 WSL（Windows Subsystem for Linux，适用于 Linux 的 Windows 子系统）时一并核查 `summary.all_aligned`、`wsl_all_aligned` 与 `dual_side_aligned`。

### OpenCode 配置归属与恢复

升级前请先备份 `opencode.json` 与同目录下的 `.user-guard-opencode.json`，确认两份文件来自同一时点。**若曾使用早期版本迁移过用户自设的顶层 `subagent_depth: 1`，请先核对迁移前备份**：旧清单可能将该同值字段记为安装器新增，未核实前应暂停卸载，不得仅凭字段值等于默认值推断归属。

安装器当前维护的 `_OPENCODE_MANAGED_DEFAULTS` **仅包含 6 项通用结构默认键**（`$schema`、`share: "disabled"`、`warming: false`、`experimental.subagent_depth: 1`、`compaction.auto: true`、`compaction.buffer: "15%"`）以及禁用内置上下文限制插件的配置项 `-opencode.provider.openai-context-caps`，**不再向用户 `opencode.json` 写入任何具体模型型号**。早期版本曾写入的 21 条 `providers.*` 默认模型与供应商协议叶子已全部迁入只读表 `_OPENCODE_RETIRED_DEFAULTS`，在升级合并（`build_opencode_ownership`）、按归属清单卸载（`strip_opencode_config_with_ownership`）以及无清单回退比对（`merge_opencode_config(strip=True)`）三处统一执行**供应商协议元数据原子保留规则**：

1. 先剥离归属受管且值仍等于 `_OPENCODE_RETIRED_DEFAULTS` 的 `providers.<prov>.models.<model>.*` 模型叶子；若 `models` 子对象变空且不在 `preserved_empty` 保护集合中，则移除空 `models` 键。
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
