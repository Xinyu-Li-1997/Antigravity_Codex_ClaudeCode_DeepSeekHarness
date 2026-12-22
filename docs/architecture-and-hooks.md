# 分层架构、钩子协议与运维参考

本文面向配置仓库维护者与审计人员，说明单仓双域架构、严格单向依赖、连续性钩子协议、受控公理核验模块、动态代理卡片与升级卸载机制。

## 一、严格单向依赖与单源结构

![单仓双域架构与五端分发拓扑](assets/runtime-architecture-panorama.svg)

本地离线交互浏览可打开[运行域与全仓架构交互式全貌](assets/runtime-architecture-panorama.html)与[公理机器交互式全貌](assets/axiom-machine-panorama.html)。两套全貌视图分别由 `install.py --export-panorama` 与 `cae_axioms.py export-panorama` 单源导出，并由 `--check` 校验同步。

全部运行期与公理核验代码集中维护于 `runtime/`，统一要求 **Python 3.14+ 纯标准库**。由 [CHARTER.md](../CHARTER.md)、`runtime/l3_meta/charter_check.py`（入口 `install.py --verify-charter`）与 `tests/test_l3_meta_install.py` 的 AST 导入边界测试静态校验以下边界约束：

1. `runtime/l0_core/core.py`：仅依赖标准库。提供路径与重解析点安全判定（识别并放行 Windows OneDrive、Google Drive 含“我的云端硬盘”、Cloud Files 与 WOF 合法重解析标签，拦截符号链接与目录联接）、原子写入（本机文件支持 `st_nlink == 1` 硬链接拒绝与权限位控制）、跨平台建议性文件锁、有界严格 LF JSONL 迭代、配置深合并、版本解析（`parse_version_key`），以及全仓复用的有界无符号链接只读 SQLite 临时快照（`readonly_sqlite_snapshot`，在 `0o700` 专用临时目录复制主库及 `-wal`、`-shm` 旁文件并以 `?mode=ro` 与 `PRAGMA query_only = ON` 合并最新 WAL 帧，对宿主原库零写入零锁干扰）与标识符转义（`quote_sqlite_ident`）。
2. `runtime/l1_continuity/`：仅依赖 L0 与标准库，**严禁导入 `runtime.history`、`runtime.axioms`、L2 或 L3**。
   - `transcript.py`：单遍增量游标解析 JSONL 转录（覆盖标准工具调用与 `apply_patch` 文件修改工具）、Antigravity `CHECKPOINT`、`[plan review]` 与 `update_steps` 任务清单状态、Antigravity 最新用户轮次的 `<GRILL_ME>` 与 `<TEAMWORK>` 标记及 `ask_question` 调用记录、子代理 `rootConversationId` 识别、单轮工具步数统计、长转贴折叠，并复用 `core.readonly_sqlite_snapshot` 只读提取 Codex SQLite 用户原话；游标在文件替换、截短或内容指纹变化时自动重置并同步清理旧阶段标记。
   - `recovery.py`：增量记录本会话用户原话、构建精炼用户原话清单、加载 `.cae/project_anchors.md` 与近期 `.agents/subagent_receipts/*.json`，区分三类触发条件：（a）检测到 `.cae/project_anchors.md` 且本会话尚未注入时的首次课题基准单次注入（Antigravity `PreInvocation` 及新会话 `SessionStart`、Codex 与 Claude Code `UserPromptSubmit`），后续常规提问保持零额外注入以保护前缀缓存；（b）压缩或恢复事件（Codex 与 Claude Code `SessionStart`、Antigravity 新 `CHECKPOINT`）时的历轮原话、课题基准与近期回执完整静默恢复；（c）Antigravity 任务清单全部完成或 `[plan review]` 规划审查收尾前的单次核对清单注入（清单推进中途零重复干扰，无清单 `>= 20` 步工具重度回合则由 `handoff.py` 在 `Stop` 阶段单次提醒）。
   - `handoff.py`：长会话压缩计数提醒与三类确定性 `Stop` 检测：（a）三端通用的空可见正文回复；（b）Antigravity 上无工具调用且不处于未闭合代码块内时的三类情形，即末尾悬空冒号引出句（自动豁免 `--card` 返回的离线选型卡 `file:///` 链接）、`<GRILL_ME>` 轮次未调用 `ask_question` 工具（在同时带有 `<TEAMWORK>` 且进入规划或协作交付时不误冲突触发），以及句尾悬空选项引出句；（c）无清单重度回合（`>= 20` 步工具、多轮会话且本轮尚未执行收尾注入）的按用户轮次单次核对提醒。上述续接均按会话及用户轮次偏移或文本指纹单次去重，确保同一用户轮次最多触发一次，防止重复循环。
   - `uguard_hook.py`：Antigravity、Codex 与 Claude Code 三端共用单进程入口（DSH 与 OpenCode 采用客户端原生压缩，不注册外部钩子），经 `_in_peer_subagent()` 识别 `UGUARD_PEER_DEPTH` 跨端无头子进程并立即静默放行，避免跨端审查回合触发宿主连续性注入或历史触发；仅在 `Stop` 正常结束、非内置子代理或协作分片载荷（经 `transcript.is_subagent_payload` 过滤）且本地历史配置已启用时，以短时独立子进程方式触发 `cae_history.py on-stop`，异常时静默放行。
3. `runtime/history/`：仅依赖 L0 与标准库，与 L1 彼此独立。支持五客户端增量归档：使用 Python 3.14 内置 `compression.zstd` 处理 DSH 归档，通过 `core.readonly_sqlite_snapshot` 对 OpenCode 数据目录（优先 `OPENCODE_DATA_DIR`，POSIX 其次 `$XDG_DATA_HOME/opencode`，默认 `~/.local/share/opencode`）下的 `opencode.db` 执行只读快照采集与基于文档摘要的增量归档（自动跳过 `parent_id` 非空的内部子代理子会话与 `time_archived` 非空的脚本临时探针会话，并将 `.opencode/` 纳入路径保护集合），以本机 SQLite FTS5 提供关键词检索，并提供严格只读的 `cae_history.py since` 时间窗口增量盘点（实现细则见[私人历史库指南](private-history.md#四只读时间窗口增量盘点since)）。云盘写入支持在 Google Drive 虚拟挂载盘（`st_nlink == 0` 且文件节点号非零）下安全覆写已有归档与同步清单，同时继续拒绝符号链接与硬链接；云盘离线时 `status` 与 `sync` 返回纯只读 `offline_reason` 诊断（识别 WSL DrvFS 未挂载为 `wsl_drvfs_unmounted`，后台不越权挂载，`status` 零目录创建）。模块同时管理 Windows 计划任务与 Linux `systemd --user` 定时器，`schedule status` 支持同机解释器软链与跨五客户端同源 `cae_history.py` 副本的等价判定。
4. `runtime/l2_interop/`：可依赖 L0，严禁导入 `runtime.axioms` 或 L3。提供五端命令行、凭据就绪态与模型目录探测（`fleet_profile.json` 支持 `compatible_agents` 跨端共享模型项及 `writing` 写作角色配置；对 `cc-switch.db` 与 `opencode.db` 统一经 `core.readonly_sqlite_snapshot` 纯只读查询就绪态与生效模型，绝不改写数据库或读取密钥标签原文）、五端零上下文离线 HTML 选型卡（标准输出 `<200` 字节），以及支持 `--target opencode`（无头模式统一采用 `--standalone --format json --archived` 独立进程防残留、裸机临时只读覆盖层保护及执行后临时会话自动删除）、带超时进程树回收及结构化回执分类（`launch_failed`、`stream_failed`、`process_failed`）的 `peer_agent.py`。
5. `runtime/axioms/`：仅依赖 L0 与标准库，与 L1、L2 和 `history` 彼此隔离，并与本仓库运行域分层解耦（本仓库运行域仅作为有限上下文有损信道下的一条工程应用链）。目录下全部非 `__init__.py` 的平铺 `.py` 模块随 `cae-axioms` 技能确定性打包分发：统一命令行与 Lean 4.36.0 `KernelAudit.lean` 内核重放调度入口为 `cae_axioms.py`，核心引擎由带类型相继式推导图与净室保真包演算核（`sequent_ast.py`、`sequent_finite.py`、`sequent_lean.py` 与 `sequent_engine.py`，含端口 α-全等拼装、前提赤字清算、`logic_root_only`、`pure_math_only` 与 `allowed_hypotheses` 策略、常驻爆炸原理阻断、`FINITE_DOMAIN_PRECONDITION_VIOLATED` 前置校验与多步组合 Lean 模块编译）、三维单向无环受控词表与五元十分册案例核验引擎（`lean_registry.py`、`lexicon_core.py`、`anchor_audit.py`、`case_audit.py` 与 `lexicon_engine.py`，含 14 学科扇区（`1+5+6+2` 四环架构）× 4 贯穿底线［第 3 底线为分层可识别偏差、可测残差与全局连续参考空间］、纯逻辑根零算术载体纯洁性校验、四环三级单向防倒灌［含 12 个上游扇区禁离散倒灌］、四态逻辑裁定、`verify-references`、`slice`、`audit-doc`、`audit-anchors` 与 10 篇专栏 `verify-column`）以及零外链离线三维可拖动全貌导出模块（`panorama.py`）组成；现役概念、公开定理、多态结构体与机制案例的实时精确规模单源载于[三维公理图规格汇编总序](axiom-column/00-index-and-methodology.md)与[公理机器交互式全貌](assets/axiom-machine-panorama.html)。
6. `runtime/l3_meta/` 与根目录 `install.py`：可依赖 L0 至 L2，仅以文件分发或独立子进程方式对接 `axioms`。负责五端环境探测（`probe.py`）、条件规则与动态代理卡片及自定义斜杠命令生成（`render.py`）、五端原子部署与失败逆向回滚、旧资产备份清理及只读一致性检查（`deploy.py`，支持 `--opencode-home` 与 Linux 及 WSL 未安装 OpenCode 安全兼容，入口 `--audit-upgrade`）、运行域与全仓架构全貌单源导出（`runtime_panorama.py`，入口 `--export-panorama`）、双侧五端环境与版本核查（`evolve.py`，含 OpenCode 发行源比对与 `opencode.json` 272K 限流解除核查，入口 `--full-scan`），以及八项单向总控核验（`charter_check.py`，入口 `--verify-charter`，涵盖 5 客户端 × 2 平台 × 2 模式 = 20 组合内存渲染矩阵、`template/skills/` 精确四技能目录、`template/commands/` 五份命令模板、`NOTICE` 归属、`docs/assets/` 全貌视图、`asset-licenses.json` SHA-256 与 `.timestamps/` 断链及脱敏扫描）。

## 二、客户端钩子事件约定（无 `PreToolUse`）

权限与写边界交由各客户端原生沙箱执行，本仓库不注册 `PreToolUse`：

| 客户端 | 注册事件 | 注入与续接方式 |
| --- | --- | --- |
| Antigravity | `SessionStart`、`PreInvocation`、`Stop` | `SessionStart` 与 `PreInvocation` 返回 `{"injectSteps": [{"systemMessage": {"systemMessage": "..."}}]}`（区分检测到 `.cae/project_anchors.md` 且本会话尚未注入时的首次课题基准单次注入、新 `CHECKPOINT` 压缩恢复时的原话与基准及回执完整静默恢复、以及任务清单全部完成或 `[plan review]` 收尾前的单次核对注入，清单推进中途零重复干扰）；`Stop` 返回 `{"decision": "allow"}`，或对空可见回复、末尾悬空冒号、`<GRILL_ME>` 漏调 `ask_question`、句尾悬空选项引出及无清单重度回合（`>= 20` 步工具）收尾返回单次 `{"decision": "continue", "reason": "..."}` |
| Codex 与 Claude Code | `SessionStart`（`compact` 或 `resume`）、`PostCompact`、`UserPromptSubmit`、`Stop` | `SessionStart`（`compact` 或 `resume`）使用 `hookSpecificOutput.additionalContext` 完整静默恢复历轮原话、课题基准与近期回执；`UserPromptSubmit` 仅在检测到 `.cae/project_anchors.md` 且本会话尚未注入时单次静默注入课题基准，后续常规轮次保持零额外注入以保护前缀缓存；`Stop` 对空可见回复或无清单重度回合（`>= 20` 步工具）返回单次 `{"decision": "block", "reason": "..."}` |
| DeepSeek Harness 与 OpenCode | 无外部生命周期钩子 | 采用客户端原生上下文压缩与原生沙箱（OpenCode 额外依托 `opencode.json` 声明式权限与 15% 自动压缩余量运行），按需调用已分发技能与受管斜杠命令 |

`install.py` 写入钩子命令时统一将 Python 3.14 可执行路径规范为带引号的正斜杠格式（如 `"C:/.../python.exe"`），兼容 Windows `cmd.exe`、PowerShell、Git Bash、Linux 与 WSL `sh`。

<a id="配置合并备份和恢复"></a>

## 三、资产归属、升级迁移与卸载

1. **动态代理卡片与受管斜杠命令**：代理卡片唯一基准文件为 `template/_shared/agents_spec.json`。安装器按端渲染 Antigravity、Claude Code 与 OpenCode（含 V2 默认全拒声明式只读 `permissions`、`*.env` 读取保护及隐藏净室代理 `readonly-clean.md`，其中 `readonly-auditor` 与 `readonly-clean` 均声明 `mode: all`）的 Markdown frontmatter 或 Codex TOML，并自动跳过指向自身的 `peer-*` 卡片；`template/commands/` 下的 `grill-me.md`、`review.md`、`clean-review.md`、`peer-card.md`、`self-check.md` 定向渲染分发至 OpenCode `~/.config/opencode/commands/*.md` 与 Claude Code `~/.claude/commands/*.md`。五份受管 `commands/*.md` 均携带 `<!-- user-guard:managed-command -->` 受管注释标记，安装与卸载均不覆盖、不误删未带受管标记的同名用户自建命令文件。
2. **非破坏性合并**：
   - 规则文件使用 `<!-- user-guard:managed:start -->` 与 `<!-- user-guard:managed:end -->` 划定受管区段，合并与卸载均完整保留区段外自定义正文。
   - Claude `settings.json` 更新时仅替换受管钩子条目（同时清除旧版 `PreToolUse`），保留供应商 `env` 与用户自定义钩子。
   - Codex `config.toml` 与 Antigravity `mcp_config.json` 仅在缺失时补齐 `hooks = true`（若存在旧版安装器写入的 `codex_hooks = true` 则在 `[features]` 作用域内原地无损迁移为 `hooks = true`，同时保留用户显式关闭项）与 Zotero MCP（大小写不敏感判重；当默认宿主机根目录已由 CC Switch 托管 `zotero` MCP 时跳过自动注入），不覆盖已有项。
   - OpenCode `opencode.json` 仅对缺失默认项执行非破坏性补齐（幂等并入 `"-opencode.provider.openai-context-caps"` 解除 OpenAI 272K 上下文限制，补齐 `"compaction": {"auto": true, "buffer": "15%"}`、`"experimental": {"subagent_depth": 1}` 及多供应商窗口上限），完整保留用户既有 `mcp`、`experimental`、`model`、自定义 `providers` 及已有显式键值，零密钥写入；安装器通过同目录 `.user-guard-opencode.json` 记录实际新增路径（含 `created_file`、`added_paths` 与 `added_plugin`），以便卸载时仅剥离所记且仍等于受管默认值的字段与插件，保留安装前已有的用户原有同值配置（仅当 `created_file` 为真且剥离后为空对象时删除 `opencode.json`，并同步清理 `.user-guard-opencode.json`）。
3. **升级迁移与旧资产清理**：
   - 全局规则唯一源模板为 `template/rules/global_rules.tmpl`（非 `.md` 后缀），安装期按 5 客户端 × 2 平台 × 2 模式（`full` 与 `--runtime-only`）共 20 种组合分别展开，五端全局规则均不列举硬编码斜杠命令。`template/skills/` 子目录与四项受管技能（`cae-interop`、`cae-history`、`cae-writing`、`cae-axioms`）严格一一对应，不保留未分发技能目录。
   - 升级前自动将 `skills/cae-harness/fleet_profile.local.json` 迁移至 `skills/cae-interop/fleet_profile.local.json`。随后按已知旧清单将旧版 `skills/cae-harness/`、`skills/fleet-evolve/`、已退役钩子脚本及旧版 `skills/cae-axioms/` 遗留文件先备份至本地状态备份目录再移除，同时完整保留 `*.local.json`、`*.local.jsonl` 与 `*.local.md` 本地扩充文件。
   - 指定 `--runtime-only` 时仅安装 `cae-interop` 与 `cae-history`，同步裁剪全局规则中的科研技能引用，并将同机先前已安装的受管 `cae-writing`、`cae-axioms` 文件先备份再移除（保留 `*.local.*` 与用户自建文件）。
   - 云盘同步目录隔离：云盘同步工具应忽略 `.gemini/`、`.codex/`、`.claude/`、`.dsh/`、全局 `.config/opencode/`（或自定义 `OPENCODE_CONFIG_DIR`）、项目级 `.opencode/`、`.git/`、`.agents/subagent_receipts/`、`state/receipts/` 与 `.integration-evidence/`。
4. **只读一致性检查**：`install.py` 在导入运行库前即设置 `sys.dont_write_bytecode = True`，保证 `--audit-upgrade` 零文件改动、零 `__pycache__` 写入。

### 安装副本中的许可与归属声明

`install.py`（`runtime/l3_meta/deploy.py`）在部署时自动将仓库根目录的 `LICENSE`（Apache License 2.0）与 `NOTICE` 复制至 Antigravity 的 `user-guard` 插件根目录以及五客户端各自受管的每项技能根目录（`skills/cae-interop/`、`skills/cae-history/`、`skills/cae-writing/`、`skills/cae-axioms/`）。该随附范围仅说明安装器写入的受管文件位置，不影响使用者在课题目录独立创作的求解器代码、推导与论文数据；单独抽离或再分发本仓库组件时仍须核对实际包含的文件与归属声明。
