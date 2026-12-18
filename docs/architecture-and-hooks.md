# 分层架构、钩子协议与运维参考

本文面向配置仓库维护者与审计人员，说明单仓双域架构、严格单向依赖、连续性钩子协议、受控公理核验模块、动态代理卡片与升级卸载机制。

## 一、严格单向依赖与单源结构

![单仓双域架构与四端分发拓扑](assets/runtime-architecture-panorama.svg)

本地离线交互浏览可打开[运行域与全仓架构交互式全貌](assets/runtime-architecture-panorama.html)与[公理机器交互式全貌](assets/axiom-machine-panorama.html)。两套全貌视图分别由 `install.py --export-panorama` 与 `cae_axioms.py export-panorama` 单源导出，并由 `--check` 校验同步。

全部运行期与公理核验代码集中维护于 `runtime/`，统一要求 **Python 3.14+ 纯标准库**。由 [CHARTER.md](../CHARTER.md)、`runtime/l3_meta/charter_check.py`（入口 `install.py --verify-charter`）与 `tests/test_l3_meta_install.py` 的 AST 导入边界测试静态校验以下边界约束：

1. `runtime/l0_core/core.py`：仅依赖标准库。提供路径与重解析点安全判定（识别并放行 Windows OneDrive、Google Drive 含“我的云端硬盘”、Cloud Files 与 WOF 合法重解析标签，拦截符号链接与目录联接）、原子写入（本机文件支持 `st_nlink == 1` 硬链接拒绝与权限位控制）、跨平台建议性文件锁、有界严格 LF JSONL 迭代与配置深合并。
2. `runtime/l1_continuity/`：仅依赖 L0 与标准库，**严禁导入 `runtime.history`、`runtime.axioms`、L2 或 L3**。
   - `transcript.py`：单遍增量游标解析四端 JSONL 转录（覆盖标准工具调用与 `apply_patch` 文件修改工具）、Antigravity `CHECKPOINT`、`[plan review]` 与 `update_steps` 任务清单状态、Antigravity 最新用户轮次的 `<GRILL_ME>` 与 `<TEAMWORK>` 标记及 `ask_question` 调用记录、子代理 `rootConversationId` 识别、单轮工具步数统计、长转贴折叠与自包含的 Codex 只读 SQLite 临时副本快照；游标在文件替换、截短或内容指纹变化时自动重置并同步清理旧阶段标记。
   - `recovery.py`：增量记录本会话用户原话、构建精炼用户原话清单、加载 `.cae/project_anchors.md` 与近期 `.agents/subagent_receipts/*.json`。Antigravity 仅在压缩恢复、任务清单全部完成或规划审查收尾前单次注入核对清单，清单推进过程中不重复干扰；Codex 与 Claude 常规 `UserPromptSubmit` 仅记录原话与首轮课题基准以保护前缀缓存。
   - `handoff.py`：长会话压缩计数提醒与三类确定性 `Stop` 检测：（a）三端通用的空可见正文回复；（b）Antigravity 上无工具调用且不处于未闭合代码块内时的三类情形，即末尾悬空冒号引出句（自动豁免 `--card` 返回的离线选型卡 `file:///` 链接）、`<GRILL_ME>` 轮次未调用 `ask_question` 工具（在同时带有 `<TEAMWORK>` 且进入规划或协作交付时不误冲突触发），以及句尾悬空选项引出句；（c）无清单重度回合（`>= 20` 步工具、多轮会话且本轮尚未执行收尾注入）的按用户轮次单次核对提醒。上述续接均按会话及用户轮次偏移或文本指纹单次去重，确保同一用户轮次最多触发一次，防止重复循环。
   - `uguard_hook.py`：三端共用单进程入口，经 `_in_peer_subagent()` 识别 `UGUARD_PEER_DEPTH` 跨端无头子进程并立即静默放行，避免跨端审查回合触发宿主连续性注入或历史触发；仅在 `Stop` 正常结束且本地历史配置已启用时，以短时独立子进程方式触发 `cae_history.py on-stop`，异常时静默放行。
3. `runtime/history/`：仅依赖 L0 与标准库，与 L1 彼此独立。使用 Python 3.14 内置 `compression.zstd` 处理 DSH 归档，以本机 SQLite FTS5 提供关键词检索，并提供严格只读的 `cae_history.py since` 时间窗口增量盘点（实现细则见[私人历史库指南](private-history.md#四只读时间窗口增量盘点since)）。云盘写入支持在 Google Drive 虚拟挂载盘（`st_nlink == 0` 且文件节点号非零）下安全覆写已有归档与同步清单，同时继续拒绝符号链接与硬链接；云盘离线时 `status` 与 `sync` 返回纯只读 `offline_reason` 诊断（识别 WSL DrvFS 未挂载为 `wsl_drvfs_unmounted`，后台不越权挂载，`status` 零目录创建）。模块同时管理 Windows 计划任务与 Linux `systemd --user` 定时器，`schedule status` 支持同机解释器软链与跨客户端同源 `cae_history.py` 副本的等价判定。
4. `runtime/l2_interop/`：可依赖 L0，严禁导入 `runtime.axioms` 或 L3。提供四端命令行与模型探测（`fleet_profile.json` 支持 `compatible_agents` 跨端共享模型项及 `writing` 写作角色配置）、纯只读 CC Switch 临时副本查询（同时报告兼容性 `active_model` 与生效模型 `effective_model`，不写库）、零上下文离线 HTML 选型卡与带超时进程树回收及结构化回执分类（`launch_failed`、`stream_failed`、`process_failed`）的 `peer_agent.py`。
5. `runtime/axioms/`：仅依赖 L0 与标准库，与 L1、L2 和 `history` 彼此隔离，并与本仓库运行域分层解耦（本仓库运行域仅作为有限上下文有损信道下的一条工程应用链）。由 `sequent_engine.py`（带类型相继式推导图端口 α-全等拼装、前提赤字清算、`logic_root_only`、`pure_math_only` 与 `allowed_hypotheses` 策略及常驻爆炸原理阻断、`FINITE_DOMAIN_PRECONDITION_VIOLATED` 前置校验、`binder_order` 与 `lean_adapter` 适配、多步组合 Lean 4.36.0 模块编译及净室保真包导出 `export-packet`）、`lexicon_engine.py`（`cae_grammar_core_v2` 三维单向无环公理图：125 条纯正 `P/D/T/H` 现役概念、13 学科扇区 × 4 贯穿底线、纯逻辑根零算术载体纯洁性校验、11 扇区全域防离散倒灌、3 处认识论不完备断口与 3 处已证数学非蕴涵、135 条平铺十分册五元案例库编译与联合核验、`verify-references`、`slice` 分词回填、`audit-doc`、`audit-anchors` 及 10 篇专栏 `verify-column`）、`panorama.py`（零外链离线三维可拖动全貌导出，默认全收起 13 宏簇，含一键回到初始视角、逻辑/参数边分离、单节点逻辑锥展开折叠与 10 组一键预设）与 `cae_axioms.py`（统一入口与 Lean 4.36.0 `KernelAudit.lean` 内核重放调度，覆盖 349 条公开定理与 78 个多态结构体）组成。
6. `runtime/l3_meta/` 与根目录 `install.py`：可依赖 L0 至 L2，仅以文件分发或独立子进程方式对接 `axioms`。负责环境探测、条件规则渲染、动态代理卡片生成、原子部署与失败逆向回滚、旧资产备份清理、只读一致性检查（`--audit-upgrade`）、双侧环境与版本核查（`evolve.py`，入口 `--full-scan`），以及八项单向总控核验（`charter_check.py`，入口 `--verify-charter`，涵盖 `template/skills/` 精确四技能目录核查、`NOTICE` 归属核验、`docs/assets/` 全貌视图、`asset-licenses.json` SHA-256 核验与 `.timestamps/` 断链及脱敏扫描）。

## 二、客户端钩子事件约定（无 `PreToolUse`）

权限与写边界交由各客户端原生沙箱执行，本仓库不注册 `PreToolUse`：

| 客户端 | 注册事件 | 注入与续接方式 |
| --- | --- | --- |
| Antigravity | `SessionStart`、`PreInvocation`、`Stop` | `SessionStart` 与 `PreInvocation` 返回 `{"injectSteps": [{"systemMessage": {"systemMessage": "..."}}]}`（仅新 `CHECKPOINT` 压缩恢复、任务清单全部完成或 `[plan review]` 收尾前单次触发）；`Stop` 返回 `{"decision": "allow"}`，或对空可见回复、末尾悬空冒号、`<GRILL_ME>` 漏调 `ask_question`、句尾悬空选项引出及重度回合收尾返回单次 `{"decision": "continue", "reason": "..."}` |
| Codex 与 Claude Code | `SessionStart`（`compact` 或 `resume`）、`PostCompact`、`UserPromptSubmit`、`Stop` | `SessionStart` 压缩恢复与首轮 `UserPromptSubmit` 使用 `hookSpecificOutput.additionalContext` 静默注入，常规轮次 `UserPromptSubmit` 不额外注入以保护前缀缓存；`Stop` 对空可见回复或无清单重度回合（`>= 20` 步）返回单次 `{"decision": "block", "reason": "..."}` |
| DeepSeek Harness | 无外部生命周期钩子 | 依赖原生沙箱与手动调用已分发技能 |

`install.py` 写入钩子命令时统一将 Python 3.14 可执行路径规范为带引号的正斜杠格式（如 `"C:/.../python.exe"`），兼容 Windows `cmd.exe`、PowerShell、Git Bash、Linux 与 WSL `sh`。

<a id="配置合并备份和恢复"></a>

## 三、资产归属、升级迁移与卸载

1. **动态代理卡片**：唯一基准文件为 `template/_shared/agents_spec.json`。安装器按端渲染 Antigravity 与 Claude 的 Markdown frontmatter 或 Codex TOML，并自动跳过指向自身的 `peer-*` 卡片。
2. **非破坏性合并**：
   - 规则文件使用 `<!-- user-guard:managed:start -->` 与 `<!-- user-guard:managed:end -->` 划定受管区段，合并与卸载均完整保留区段外自定义正文。
   - Claude `settings.json` 更新时仅替换受管钩子条目（同时清除旧版 `PreToolUse`），保留供应商 `env` 与用户自定义钩子。
   - Codex `config.toml` 与 Antigravity `mcp_config.json` 仅在缺失时补齐 `codex_hooks = true` 与 Zotero MCP，不覆盖已有项。
3. **升级迁移与旧资产清理**：
   - 全局规则唯一源模板为 `template/rules/global_rules.tmpl`（非 `.md` 后缀），安装期按 4 客户端 × 2 平台 × 2 模式（`full` 与 `--runtime-only`）分别展开，四端全局规则均不列举硬编码斜杠命令。`template/skills/` 子目录与四项受管技能（`cae-interop`、`cae-history`、`cae-writing`、`cae-axioms`）严格一一对应，不保留未分发技能目录。
   - 升级前自动将 `skills/cae-harness/fleet_profile.local.json` 迁移至 `skills/cae-interop/fleet_profile.local.json`。随后按已知旧清单将旧版 `skills/cae-harness/`、`skills/fleet-evolve/`、已退役钩子脚本及旧版 `skills/cae-axioms/` 遗留文件先备份至本地状态备份目录再移除，同时完整保留 `*.local.json`、`*.local.jsonl` 与 `*.local.md` 本地扩充文件。
   - 指定 `--runtime-only` 时仅安装 `cae-interop` 与 `cae-history`，跳过 `cae-writing` 与 `cae-axioms` 并同步裁剪全局规则中的对应引用。
4. **只读一致性检查**：`install.py` 在导入运行库前即设置 `sys.dont_write_bytecode = True`，保证 `--audit-upgrade` 零文件改动、零 `__pycache__` 写入。

### 安装副本中的许可与归属声明

`install.py`（`runtime/l3_meta/deploy.py`）在部署时自动将仓库根目录的 `LICENSE`（Apache License 2.0）与 `NOTICE` 复制至 Antigravity 的 `user-guard` 插件根目录以及四客户端各自受管的每项技能根目录（`skills/cae-interop/`、`skills/cae-history/`、`skills/cae-writing/`、`skills/cae-axioms/`）。该随附范围仅说明安装器写入的受管文件位置，不影响使用者在课题目录独立创作的求解器代码、推导与论文数据；单独抽离或再分发本仓库组件时仍须核对实际包含的文件与归属声明。
