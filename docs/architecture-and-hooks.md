# 分层架构、钩子协议与运维参考

本文面向配置仓库维护者与软件审查人员，说明六包分层架构、单向无环依赖边界、三客户端非阻塞会话恢复钩子协议、形式化前提核验模块与规范技能组成、只读子代理卡片权限约束，以及基于路径与哈希摘要结合无清单冲突保护的升级与卸载清理机制。

## 一、分层结构与单向无环依赖

![多客户端研发配置、形式化前提核验与构造性计算验证流程](assets/runtime-architecture-panorama.svg)

两张可缩放矢量图形（Scalable Vector Graphics，简称 SVG）静态流程图 `assets/runtime-architecture-panorama.svg`（运行期架构）与 `assets/axiom-machine-panorama.svg`（形式化核验）分别由 `install.py --export-panorama` 与 `cae_axioms.py export-panorama` 基于 Python 标准库可扩展标记语言（Extensible Markup Language，简称 XML）转义确定性导出，并由 `--check` 参数校验文件一致性（零外部网络链接、零可执行脚本标签）。

全部运行期与形式化前提核验辅助代码维护于 `runtime/` 下六个平铺子包，统一要求 **Python 3.14+ 纯标准库**。由 [CHARTER.md](../CHARTER.md)、`runtime/l3_meta/charter_check.py`（入口 `install.py --verify-charter`，断言磁盘 `runtime/*` 子目录集合与六个已登记层严格相等并禁止导入已退役的 `runtime.numerical`）与单元测试中的抽象语法树（AST）导入检查共同校验以下单向依赖边界：

1. `runtime/l0_core/core.py`（L0 共用安全底座）：仅依赖 Python 标准库。提供 Windows NT（Windows New Technology 内核系列）扩展长路径与重解析点安全判定（识别并放行 Windows OneDrive、Google Drive、Cloud Files 与 WOF（Windows Overlay Filter，Windows 叠加文件系统）合法重解析标签，拦截符号链接、目录联接、保留设备名与备用数据流）、同目录唯一临时文件原子替换（支持硬链接拒绝与权限位控制）、加锁后经 `fstat` 与 `lstat` 二次身份复核的跨平台劝告文件锁、以 LF（Line Feed，换行符）结尾的有界 JSON（JavaScript Object Notation，JavaScript 对象表示法）逐行文本（JSON Lines，简称 JSONL）流式读取、配置字典深度合并、`VERSION` 版本号读取（`read_repo_version`）、跨模块协议常量（`ON_STOP_CLI_ARGS`、`PEER_EXIT_CODES`、`SUBAGENT_RECEIPT_KEYS`）、单源导出新默认通用四节标题（`REQUIRED_ANCHOR_HEADINGS`）与旧版兼容四节标题（`LEGACY_ANCHOR_HEADINGS`）并遵循 CommonMark 0.31 ATX 标题规则（`_ATX_HEADING_RE`）的课题基准文件围栏状态机解析器（`parse_project_anchors`，输出 `heading_set_kind`），以及只读 SQLite 临时快照（`readonly_sqlite_snapshot`，先行写入 `owner.json`，经 `PRAGMA quick_check(1)` 执行有界退避重试并在持续并发写入冲突时抛出 `SnapshotConsistencyError`）与标识符转义（`quote_sqlite_ident`）。
2. `runtime/l1_continuity/`（L1 会话连续性层）：仅依赖 L0 与标准库，**严禁导入 `runtime.history`、`runtime.l2_interop`、`runtime.axioms` 或顶层装配部署层（L3，`runtime/l3_meta/`）**。
   - `transcript.py`：单遍增量游标解析 JSONL 与 `.jsonl.zst`（基于标准库 `compression.zstd` 有界流式解压）会话记录、剥离 Codex `<skill>` 注入块并提取结构化问答、识别 Antigravity `CHECKPOINT` 与子代理调用载荷，并复用 `core.readonly_sqlite_snapshot`（超大 `thread_history_1.sqlite` 自动切换为只读统一资源标识符（Uniform Resource Identifier，简称 URI）流式查询）提取 Codex 用户原话。
   - `recovery.py`：记录本会话用户原话（对私钥块、应用程序接口（Application Programming Interface，简称 API）令牌与显式口令执行窄域凭据掩码，不误掩正常数学公式与代码标识符），在首次需要时按需读取 `.cae/project_anchors.md` 课题基准文件（采用两步保底分配：先为每节预留不切碎标题行的最小头部保底额，再按第 2、3、4 节优先、第 1 节最后的次序分配剩余预算），并在上下文压缩或会话恢复后于字符上限内提供历轮原话、课题基准与近期子任务回执摘要。
   - `uguard_hook.py`：Antigravity、Codex 与 Claude Code 三端共用单进程入口（DeepSeek Harness（DSH）与 OpenCode 依托客户端原生上下文压缩运行，不注册外部钩子），实施硬超时非阻塞放行、进程级重入防护以及子代理与跨端无头子进程顶层快速放行（不含任何 `Stop` 阻断续接脚本）；仅在正常主会话 `Stop` 结束且历史归档已启用时，以异步独立子进程调用 `cae_history.py on-stop`。
3. `runtime/history/`（会话历史归档模块）：仅依赖 L0 与标准库，独立于 L1。维护本机采集归档（`local_capture_ok`）、按 `state/watermarks.json` 递增批次序号判定的本机 SQLite FTS5（Full-Text Search 5，SQLite 全文检索第 5 版扩展）全文检索索引（`local_index_ok`）与可选私人云盘同步（`cloud_sync_status`）三项独立状态，支持 `on-stop` 单文档即时更新、排除目录零正文留存、字符边界自动脱敏与 `since --cwd --cursor` 最新活动优先分页查询，详见[私人历史库指南](private-history.md)。
4. `runtime/l2_interop/`（L2 跨端协作层）：仅依赖 L0 与标准库。`catalog.py` 探测五端可执行文件与认证就绪状态，读取 Codex `config.toml` 的 `model_reasoning_effort` 并经 `ALL_EFFORTS` 白名单校验与模型能力表安全回退，按模型族前缀规则由 `fleet_profile.json`（Schema v2）动态派生离线回退表，并调用实机 `agy models` 与 `opencode models` 核对现役可用模型；`select_card.py` 生成标准输出严格小于 `200` B 的离线超文本标记语言（HyperText Markup Language，简称 HTML）临时选型卡；`slice_budget.py` 校验 `<= 40%` 有效净窗口比例上限、文件原始 UTF-8（8-bit Unicode Transformation Format，8 位统一码转换格式）字节上限（常规 `240 KiB`、`--audit` 审查 `120 KiB`）与主会话单轮并发子任务上限（`<= 6`）；`peer_agent.py` 执行跨端调度（无头 `codex exec` 分支显式附加 `--no-subagents`、`--disable multi_agent_v2`、`--disable multi_agent` 配合 `UGUARD_PEER_DEPTH=1` 实施单层防派生）、输出 `{0, 1, 2, 3, 4, 5, 124, 130}` 枚举退出码与运行期压缩检测并在越界写入时自动回滚清理；`r6_verify.py` 逐处核对回执引用的原文件精确行号区间与无先验审查提示词。调用约定见[可用模型目录核对与离线选型预演](../template/skills/cae-interop/SKILL.md#可用模型目录核对与离线选型预演)、[输入分片体积与并发子任务上限](../template/skills/cae-interop/SKILL.md#输入分片体积与并发子任务上限)、[退出码约定、事件流统计与越界回滚](../template/skills/cae-interop/SKILL.md#退出码约定事件流统计与越界回滚)与[回执引用行号与无先验提示词核验](../template/skills/cae-interop/SKILL.md#回执引用行号与无先验提示词核验)。
5. `runtime/axioms/`（零领域词典形式化前提核验模块）与 `template/skills/{cae-numerical,cae-writing}/`（零脚本规范技能）：`runtime/axioms/` 仅依赖 L0 与标准库，同运行期模块 L1、L2、`history`、L3 保持零交叉导入。
   - `runtime/axioms/`（`cae_axioms.py`、`meta_audit.py`、`anchor_audit.py`、`panorama.py`）随 `cae-axioms` 与 `KernelMetaAudit.lean` 分发，基于固定版本 **Lean 4.36.0** `Init` 执行编译前原生解析器语法白名单扫描、全新临时目录纯源码重编、`trustLevel = 0` 内核重放、受限上下文结构体 `Ctx` 文法与非退化模型约束 `ND(c)` 校验、矛盾阻断优先序命题诊断、已提交补充前提合取子句逐项不可删减性分级、语法树级标识符一对一匿名重命名、交互终端 8 位随机挑战工作区外五文件 SHA-256（安全散列算法第 2 代 256 位）锁定摘要，以及单源复用 L0 标题规则的 `.cae/project_anchors.md` 四节基准文件检查，详见[形式化前提核验器使用说明](axiom-machine-guide.md)。
   - `cae-numerical`（`SKILL.md` 与 `references/verification-baseline.md`）与 `cae-writing`（`SKILL.md` 与 `references/*.md`）均为零脚本按需方法论规范技能，不携带可执行 `scripts/` 目录；具体课题的定量计算验证直接在课题自身代码库中调用目标问题原始定义执行。
6. `runtime/l3_meta/` 与根目录 `install.py`（L3 顶层装配部署层）：仅导入标准库、L0–L2 与 `history`，以文件打包或独立子进程方式对接形式化核验模块与规范技能。包含可执行文件探测（`probe.py`，剥离当前工作目录阻断同目录二进制劫持）、20 组合条件渲染与配置归属计算（`render.py`）、基于 `.user-guard-manifest.json` 与 `legacy_v7_hashes.json` 按路径及哈希摘要部署、无清单新路径冲突保护与安全卸载（`deploy.py`）、静态架构流程图导出（`runtime_panorama.py`）、接入 `catalog` 可用模型核对、`--no-subagents` 参数监控与跨侧布尔 `adaptation_ok is True` 判定的环境核查（`evolve.py`），以及包含临时沙盒真实部署和脱离仓库 `PYTHONPATH` 自检的总控核验器（`charter_check.py`）。

## 二、客户端钩子事件约定（无 `PreToolUse`）

文件读写权限与目录隔离交由各客户端原生沙箱执行；本仓库不注册 `PreToolUse`，不在 `Stop` 阶段阻断或循环续接会话，也不分发自定义斜杠命令：

| 客户端 | 实际注册的 3 个钩子事件 | 配置文件位置与运行行为 |
| --- | --- | --- |
| **Antigravity** | `SessionStart`、`PreInvocation`、`Stop` | 写入插件目录 `hooks.json` 的 `user-guard-lifecycle` 节点，采用相对路径 `./hooks/uguard_hook.py`；首次需要时读取 `.cae/project_anchors.md`，在新 `CHECKPOINT` 后提供压缩恢复摘要，多次压缩提醒仅写入 `metadata.user_markdown`。`Stop` 非阻塞触发轻量历史采集并返回放行。 |
| **Codex** | `SessionStart`、`UserPromptSubmit`、`Stop` | 写入 `~/.codex/hooks.json` 的 `hooks` 节点（不注册 `PostCompact`）；首次 `UserPromptSubmit` 记录用户原话并单次注入课题基准，上下文压缩或恢复后的 `SessionStart` 通过 `hookSpecificOutput.additionalContext` 提供恢复摘要，`Stop` 检查未完成回复并异步触发 `cae_history.py on-stop`。 |
| **Claude Code** | `SessionStart`、`UserPromptSubmit`、`Stop` | 合并写入 `~/.claude/settings.json` 的 `hooks` 节点（不注册 `PostCompact`，完整保留用户个人钩子与供应商 `env`）；三个事件的恢复与异步归档行为与 Codex 一致。 |
| **DeepSeek Harness 与 OpenCode** | 无外部生命周期钩子 | 采用客户端原生上下文压缩与原生沙箱（OpenCode 依托 `opencode.json` 声明式权限与 `15%` 自动压缩余量缓冲区运行），日常按需调用五项受管技能与隔离只读角色。 |

渲染钩子命令时，可移植操作系统接口（Portable Operating System Interface，简称 POSIX）平台统一采用单引号字面量包裹解释器与脚本路径以阻断反引号及 `$` 命令替换展开；Windows 平台上的 Claude Code `settings.json` 由 Git Bash 执行，统一采用不带 PowerShell `& ` 调用前缀的双引号正斜杠路径格式。

<a id="配置合并备份和恢复"></a>

## 三、资产归属、升级迁移与卸载

1. **四端隔离只读子代理卡片权限约束**：`template/_shared/agents_spec.json` 统一定义四张隔离只读子代理卡片（`readonly-auditor`、`readonly-collaborator`、`readonly-reader`、`readonly-clean`；DSH 使用内置只读子代理，不分发外部卡片），全部卡片均包含 `.vtk`、`.cgns`、`.h5` 等大型二进制数据或场文件止读保护，其中 `readonly-clean` 保持领域无关：
   - Antigravity：四卡均显式声明 `subagent: true`、`mainAgent: false`、`inheritMcp: false` 并移除联网工具 `search_web`，`readonly-clean.md` 额外声明 `inheritCustomizations: false`；`plugin.json` 仅保留官方公开顶层字段。
   - Codex：渲染为 TOML（Tom's Obvious Minimal Language）配置格式，`sandbox_mode = "read-only"`，不预设固定模型型号，直接继承父会话选定模型。
   - Claude Code：`disallowedTools` 完整禁用 `Write`、`Edit`、`MultiEdit`、`NotebookEdit`、`Bash`、`Agent`、`WebFetch`、`WebSearch` 八项工具，设置 `maxTurns: 35`（`readonly-clean.md` 启用 `omitClaudeMd: true`）。
   - OpenCode：采用 `permission` 权限对象（弃用旧版 `permissions` 数组），拒绝写入与命令执行并显式拦截 `*.env*`、`*.pem`、`*.key` 敏感文件读取（仅放行 `*.env.example` 示例模板），`readonly-clean.md` 在 `permission` 中设置 `skill: deny`。
2. **非破坏性配置合并与宿主文件保护**：
   - 规则文件使用 `<!-- user-guard:managed:start -->` 与 `<!-- user-guard:managed:end -->` 划定受管区段，合并与卸载均完整保留区段外用户自定义正文。
   - Antigravity 官方默认自动启用已安装插件，安装与升级对宿主机 `~/.gemini/config/config.json` 与 `~/.gemini/config/mcp_config.json` 保持零写入、零创建。
   - Claude `settings.json` 更新时仅替换受管钩子命令，保留供应商环境变量与用户个人钩子；Codex `config.toml` 仅在缺失时非破坏性补齐 `hooks = true`（支持遗留 `codex_hooks = true` 原位无损迁移），卸载时按归属元数据仅回退安装器新增的受管区段。
   - OpenCode 的受管结构默认值、已退役默认模型项剥离与子代理深度迁移按下文[OpenCode 配置归属与恢复](#opencode-配置归属与恢复)执行。
3. **升级、预演与卸载共用的路径与哈希精确清理及无清单冲突保护**：
   - 已部署客户端通过 `.user-guard-manifest.json` 记录当前版本受管文件的相对路径与 SHA-256 摘要；针对无清单历史环境及已退役历史资产（包含旧版 Claude Code 与 OpenCode `commands/{grill-me,review,clean-review,peer-card,self-check}.md`、Antigravity `skills/self-check/SKILL.md`、五端跨目录复制的 `skills/cae-interop/references/author-inquiry-checklist.md` 及 V7 静态词表文件），升级、预演（`--audit-upgrade` 与 `--dry-run`）和卸载（`--uninstall`）**三条路径统一调用同一哈希校验器**。
   - 校验器同时比对 `runtime/l3_meta/legacy_v7_hashes.json` 中的静态历史 SHA-256 集合与跨平台路径槽位 LF 归一规范化模板（`canonical_templates`，兼容 POSIX `shlex.quote` 单引号、Git Bash 双引号与 Windows PowerShell `& "..."` 路径格式，对历史 `commands/*.md` 先校验末尾独立行 `<!-- user-guard:managed-command -->` 标记再还原单一脚本或清单路径槽位比对全文 LF SHA-256）。若拟写入的纯受管独立路径在磁盘上已存在不同字节内容的同名文件，且该相对路径既不在既有受管清单也不在 `legacy_v7_hashes.json` 与 `canonical_templates` 中，安装器显式抛出 `ValueError` 中止操作，拒绝覆盖用户自建同名笔记；缺失清单回退卸载时，仅在磁盘文件字节与当前现役渲染产物完全一致或命中历史哈希账本时才允许删除，凡用户改写或不同内容的自建同名文件均原样保留；仅当已退役文件被精确回收且目录变空时，才自动移除空的子目录。
   - 指定 `--runtime-only` 时仅安装 `cae-interop` 与 `cae-history`，同步裁剪全局规则与 Antigravity 插件建议提示词中的 `cae-axioms`、`cae-numerical`、`cae-writing` 引用，并按同一哈希归属原则精确回收未改动的受管技能文件（保留 `*.local.*` 与用户修改文件）。
   - 云盘同步目录隔离：私人云盘同步客户端须排除 `.gemini/`、`.codex/`、`.claude/`、`.dsh/`、全局 `.config/opencode/`（或自定义 `OPENCODE_CONFIG_DIR`）、项目级 `.opencode/`、OpenCode 本机数据目录、`.git/`、`.agents/subagent_receipts/`、`state/receipts/`、本机历史状态根目录与 `.integration-evidence/`。
4. **只读一致性检查**：`install.py --audit-upgrade` 比对预期渲染产物、待回收历史遗留项与磁盘实装文件，全程不修改磁盘配置。Windows 联动 WSL（Windows Subsystem for Linux，适用于 Linux 的 Windows 子系统）时一并核查 `summary.all_aligned`、`wsl_all_aligned` 与 `dual_side_aligned`。

### OpenCode 配置归属与恢复

升级前请先备份 `opencode.json` 与同目录下的 `.user-guard-opencode.json`，确认两份文件来自同一时点。**若曾使用早期版本迁移过用户自设的顶层 `subagent_depth: 1`，请先核对迁移前备份**：旧清单可能将该同值字段记为安装器新增，未核实前应暂停卸载，不得仅凭字段值等于默认值推断归属。

安装器当前维护的 `_OPENCODE_MANAGED_DEFAULTS` **仅包含 6 项通用结构默认键**（`$schema`、`share: "disabled"`、`warming: false`、`experimental.subagent_depth: 1`、`compaction.auto: true`、`compaction.buffer: "15%"`）以及插件项 `-opencode.provider.openai-context-caps`，**不再向用户 `opencode.json` 写入任何具体模型型号**。早期版本曾写入的 21 条 `providers.*` 默认模型与供应商协议叶子已全部迁入只读表 `_OPENCODE_RETIRED_DEFAULTS`，在升级合并（`build_opencode_ownership`）、按归属清单卸载（`strip_opencode_config_with_ownership`）以及无清单回退比对（`merge_opencode_config(strip=True)`）三处统一执行**供应商协议元数据原子保留规则**：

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

发布审校按[封版前四阶按需审校规程](../AGENTS.md#封版前四阶按需审校规程)依次开展。日常提交前依次运行总纲核验、两张静态流程图 `--check` 一致性校验、分片体积与引用行号核验脚本自检、全套标准库单元测试、14 项变异测试（含未变异基线预检）及固定版本 Lean 4.36.0 内核重放；正式封版前继续完成架构与规范一致性复核、专业书面语终校与获批后的双侧实机验证。

仓库根目录 `.integration-evidence/` 下的私有验收记录，须满足已被 Git 忽略且未纳入版本跟踪、路径非符号链接且硬链接计数为 `1`，方可免于列入公开资产许可清单。

[持续集成工作流](../.github/workflows/ci.yml)在 Windows 与 Ubuntu 环境中分步校验 `install.sh` 与 Windows PowerShell 5.1 `install.ps1`（含 UTF-8 BOM（Byte Order Mark，字节顺序标记）与 `Parser::ParseFile` 静态语法检查）、总纲八项规范、两张静态 SVG 流程图、`KernelMetaAudit.lean` 编译与正反向夹具内核重放、`slice_budget.py` 与 `r6_verify.py` 自检、五客户端隔离新装（断言零生成已退役的 `commands/`、`skills/self-check`、`skills/cae-interop/references/author-inquiry-checklist.md` 与 `skills/cae-numerical/scripts`）与干净卸载、无 Lean 环境下的 `--runtime-only` 精简部署（断言仅保留 `cae-interop` 与 `cae-history`）、全套单元测试及工作树洁净状态。封版前对照[双侧实测与封版发布核查表](author-inquiry-checklist.md#4-双侧实测与封版发布核查表)核对脱敏、许可证与版本号一致性。

### 安装副本中的许可与归属声明

`install.py`（`runtime/l3_meta/deploy.py`）在部署时自动将仓库根目录的 `LICENSE`（Apache License 2.0）与 `NOTICE` 复制至 Antigravity 的 `user-guard` 插件根目录以及五客户端各自受管的每项技能根目录（`skills/cae-interop/`、`skills/cae-history/`，以及完整模式下的 `skills/cae-axioms/`、`skills/cae-numerical/`、`skills/cae-writing/`）。该随附范围仅说明安装器写入的受管文件位置，不影响使用者在各自课题目录独立编写的程序源码、公式推导与实验数据；单独抽离或再分发本仓库组件时，仍须核对实际交付文件并保留相应的许可与归属声明。
