# 更新日志

本文件记录四客户端共用规则、会话钩子、后台验证工具与上游维护流程的版本演进。当前插件版本以 `template/user-guard/plugin.json` 为准；常驻使用文档只说明机制和配置键，不重复维护版本号与性能日期。

## [3.3.0] - 待发布

- 无头任务支持进展快照、按字节游标读取事件和有界观察等待。门禁返修可复用已核验的原会话，回执保留逐轮用量、验收退出码和实际回写结果。
- 保护验收命令引用的测试与容差文件。工作代理可举证必需条件缺失或写入授权不足，由总控复核并将已阻断流计入未成功交付。
- 新增宿主人工硬锁及离线查询。工作进程启动、验收和仓库锁内回写时重新检查权限，控制会话分别记录变更提醒与同步确认。
- WSL 互操作按本次创建的 Windows 作业对象回收进程树。包装进程提前退出且缺少原生完成凭据时，回执标明未核实完成。

## [3.2.0] - 2026-12-03

围绕按需公理审查系统（`cae-axioms`）的全面自审、五模型跨端交叉终检与文字润色脱敏，完成四层公理法典单向无环架构升级（`frozen (1, 1.5) → evolving (2M, 2)`）、纯核 Lean 4 全量 139 条定理与定义及结构黄金哈希锁、Python 硬状态机与净室复演防篡改闭环、`uguard_core.py` 四端统一镜像以及 `cae-harness` 并发工作树快照竞态修复（三端 `hooks.json` 保持字节零改动，继续保护 Codex `[hooks.state]` 信任哈希）：

- **四层公理法典重构、数理边界补齐与文献核对（`template/user-guard/skills/cae-axioms/references/{layer1-logic-epistemology,layer1_5-math-computation,layer2m-rational-mechanics,layer2-domain-audit,layer-citations}.md`、`SKILL.md`）**：
  - 确立 `frozen (1, 1.5) → evolving (2M, 2)` 条款级单向无环图（DAG），理顺 `2A·D1–D2` 对层 `2M` 的前置输入及 `2A` 连续介质按需挂载关系。将 `layer1` 统一为命名假设模式 `P1–P5` 与原结论锁定口径，将 `layer1_5` 统一为零非数学学科专名与 `依五.1 接口` 承接并补全鞍点显式反例。
  - 修正 `layer2m` 单组分相变声速退化边界（显式纳入单组分三相平衡区 $c_e^2 = 0$ 等情形）、补全材料客观性张量变换 $\boldsymbol{\sigma}' = \mathbf{Q}\boldsymbol{\sigma}\mathbf{Q}^\top$ 与通量形式动量平衡方程，区分孤立体系与开放子域并统一凹包络、比化学势与无阻尼声波术语。
  - 对照一手原始文献核准 `layer-citations.md` 出版信息（区分 Landau–Lifshitz 1975 与 1987 年 Pergamon Press 原版与后续重印、拆分 Onsager 1931 上下篇期刊卷页、核正 Goodhart 1975 会议与 1976 澳洲联储文集出版信息），全面润色五份参考分册与 `SKILL.md` 并补齐 `cae_harness.py plan` 与 `task` 完整净室命令示例。
- **纯核 Lean 4 全量黄金哈希锁、零 TOCTOU 驱动暂存与反空真加固（`template/user-guard/skills/cae-axioms/lean/*.lean`、`_axiom_lib/{KernelAudit.lean,contract.py,lean_gate.py}`、`scripts/axiom_gate.py`）**：
  - 将四份零 Mathlib 纯核骨架全部 139 条公开定理（`LogicCore` 44 条、`ConvexDirectSum` 35 条、`GalileanBox` 37 条、`DissipationGeneric` 23 条）及 44 项定义体、17 项结构或归纳类型全部纳入 Lean `4.36.x` 黄金哈希锁，防范保留定理签名却退化底层定义体（`GOLDEN_DEFINITION_MISMATCH`、`GOLDEN_INDUCTIVE_MISMATCH`）。
  - `KernelAudit.lean` 对空 `header-batch` 与空 `audit-batch` fail-closed 返回退出码 `2`，核对源码头与 `.olean` 导入一致（`KERNEL_HEADER_IMPORT_MISMATCH`），拦截带索引归纳类型（`INDEXED_INDUCTIVE_UNVERIFIED`），扩展 `Not True` 与 `id True` 等字面空真检测，并改用精确投影与辅助递归器判定避免跳过公开下划线前缀用户定理。
  - `lean_gate.py` 对通过 SHA-256 验签的驱动源码直接落盘至隔离临时目录（消除 Native 与 WSL2 验签后读取 TOCTOU 竞态），静态预检强制 `set_option autoImplicit false` 置于首个正式声明之前（`LATE_AUTO_IMPLICIT_OPTION`）。`contract.py` 将实际加载的 `uguard_core.py` 纳入 `compute_gate_code_sha256()`；`axiom_gate.py` 前置拦截含 `..` 的脚本路径。
- **硬公理状态机、净室复演防篡改与 `uguard_core.py` 四端统一镜像（`_axiom_lib/{case,replay,evidence,rules}.py`、`install.py`）**：
  - `case.py` 与 `replay.py` 将 `structured_issues` 与 `primary_issue_kind` 纳入 `stage_digest` 摘要链，并在 `declare_undetermined` 与 `report` 强制复验完整前驱链；尾链核验强绑定 `mode`、`packet_fitting_suspected`、`artifacts_union_sha256`、`replayer_session_id` 与票据对账状态。
  - `export-packet --include-path` 拦截审查单本体、锁文件及含自评字段的 JSON（`PACKET_SELF_EVAL_LEAK_FORBIDDEN`）；`_verify_harness_ledger_crosscheck` 升级边界感知路径锚定正则，消除 `/tmp/pkt` 对 `/tmp/pkt_other` 的前缀碰撞并拒收失败对账表、`unknown_session` 占位票据及裸路径占位符；已持有效全单证书时拒绝未经升级的单关复演撤销降级；`_strip_dot_slash` 避免误删点文件前导点号。
  - `evidence.py` 补齐跨平台反斜杠相对路径归一化与 UNC 或盘符越界拦截（`WITNESS_OUT_OF_SCOPE`）；`cmd_feedback` 增补 WSL UNC 用户路径、CGNAT 共享地址段、链路本地地址段与大小写不敏感评估集拦截；`install.py` 缺失单源 `uguard_core.py` 时显式报错，并统一镜像至四端 `_axiom_lib/uguard_core.py`。
- **跨端并发工作树快照竞态修复、文档与架构图同步及回归扩充（`template/user-guard/skills/cae-harness/scripts/_harness/{worktree,engines,dispatch}.py`、`docs/`、`AGENTS.md`、`template/user-guard/{README.md,plugin.json}`、`CITATION.cff`、`tests/{test_axioms_offline,test_v31_arch_hardening_offline}.py`）**：
  - 在 `worktree.py` 抽象仓库级 `worktree_commit_lock` 并在 `dispatch.py` 同步包裹共享目录宿主快照，消除隔离工作树原子回写瞬态 `.tmp` 文件污染并发共享目录流的竞态；将 `iso_pre_snap` 移出提交锁并在 `/mnt/` 挂载路径启用大小写折叠锁键；将写后 `committed_snapshots` 移入 `try` 块确保异常时触发完整逆序回滚；`dispatch.py` 直接从检测变更的同一次快照提取 `peer_masked` 与 `_owned_claims` 哈希以消除双读 TOCTOU。
  - 同步更新 `docs/architecture-and-hooks.md`、`docs/workflow-guide.md`、`AGENTS.md`、`template/user-guard/README.md` 与两张 SVG 架构图，在 `tests/test_axioms_offline.py` 新增 `test_22_five_model_final_audit_hardening` 并在 `tests/test_v31_arch_hardening_offline.py` 补充并发 `.tmp` 竞态与写后快照异常回滚回归，同步更新 `3.2.0` 版本元数据。

---

## [3.1.2] - 2026-12-02

面向多客户端隔离执行稳定性、单入口 `Stop` 超时兜底与能力探针准确性的专项加固（三端 `hooks.json` 保持字节零改动，继续保护 Codex `[hooks.state]` 信任哈希）：

- **单入口 `Stop` 硬裁定超时保护与解析可观测性（`template/user-guard/hooks/uguard_hook.py`、`tests/test_v31_arch_hardening_offline.py`）**：
  - 在 Codex 与 Claude Code 原生 `Stop` 路径中，当 `handoff_gate` 已形成 `continue: false` 硬停机或 `decision: "block"` 硬阻断后，先通过 `_arm_decision_timeout_fallback` 将既有裁定注册为看门狗超时兜底 JSON，再执行次级 `reply_repeat_guard` 核验，杜绝次级检查触发墙钟超时时丢失已形成的硬停机决定。
  - 为 Antigravity 非 `PreToolUse` 事件（`SessionStart`、`PreInvocation`、`Stop`）解析 stdin 载荷异常补充 `stderr` 诊断输出，消除静默吞错。
- **Codex 隔离模式 `[hooks.state]` 路径键重映射与 Windows 沙箱防死锁（`template/user-guard/skills/cae-harness/scripts/_harness/drivers.py`、`tests/test_v31_arch_hardening_offline.py`）**：
  - 新增 `_remap_codex_isolated_hooks_state`，在 `hooks_only` 与 `no_skills` 隔离模式复制 `config.toml` 至临时 `CODEX_HOME` 时，仅精确重映射源 `hooks.json` 对应的 `[hooks.state]` 路径键前缀至临时 `hooks.json`（完整沿用用户已确认的 `trusted_hash`，绝不跳过钩子信任校验，也不改写外源键），修复临时隔离目录下 Codex 钩子因路径键失配而未触发的问题。
  - 在 Windows 隔离模式（`hooks_only`、`no_skills`、`clean_room`）显式传入 `-c windows.sandbox="unelevated"`，解决临时 `CODEX_HOME` 缺少宿主机 `elevated` 沙箱初始化标记导致的无头命令死锁（`full` 模式沿用原配置不变）。
- **Antigravity 能力探针口径修正与文档同步（`install.py`、`template/user-guard/skills/cae-harness/fleet_profile.json`、`docs/architecture-and-hooks.md`、`README.md`、`template/user-guard/plugin.json`、`CITATION.cff`）**：
  - `install.py` 新增 `_read_agy_hooks_doc_text` 读取 Antigravity 内置 `agy-customizations/docs/hooks.md`（校验全路径无链接）判定钩子事件，修复仅扫描 `agy --help` 将已支持的 `PostToolUse` 误判为 `unsupported` 的问题（缺失文档时如实返回 `unknown_not_probed`）；同步将 `plugin validate --strict` 实测结果回填至能力矩阵，并在 `fleet_profile.json` 基线补记 `PostInvocation`（`deferred_phase2`）。
  - 归集 `README.md` 发布徽章修复，同步更新 `docs/architecture-and-hooks.md` 与 `3.1.2` 版本元数据，并补充上述三项修复的离线回归测试。

---

## [3.1.1] - 2026-12-02

面向双平台（Windows / Linux × Python 3.11 / 3.13）沙箱安装联动回归测试的跨平台确定性补强（归集 `3.1.0` 全量四层架构重构、安全原语单源统一、可写流隔离工作树与全仓文档重构，三端 `hooks.json` 仍保持字节零改动）：

- **跨平台沙箱回归与包名绑定加固（`template/user-guard/skills/cae-harness/scripts/cae_harness.py`、`tests/test_v31_arch_hardening_offline.py`）**：
  - `cae_harness.py` 在真包加载完成后向门面命名空间导出 `_HARNESS_PKG_NAME`，使同进程多路径加载（如 `install.py --app all` 注入 `USER_GUARD_INSTALLED_*` 联动运行全量单测）时外部调用方与测试套件可精确绑定同一 `_harness` 隔离包实例，彻底消除跨副本模块分裂。
  - 修正 `tests/test_v31_arch_hardening_offline.py` 中 `test_r4_1` 在 mock `Path.stat` 回调内调用 `Path.resolve()` 导致的 Linux 及 Python 3.11 递归异常（改为预先计算 `os.path.realpath`），并为 `test_w4` 共享目录并发越界回归补齐双阶段线程屏障消除快线程基线竞态。

---

## [3.1.0] - 2026-12-02

围绕四层架构收敛与核心安全、并发、隔离及恢复链路加固，完成底层安全原语单源统一、跨端调度真 Python 包重构、可写流隔离工作树与原子回写、生命周期钩子热路径加速与事务恢复、声明式安装计划以及全仓四级分层文档整篇重写（Codex 与 Claude Code 的 `hooks.json` 保持字节零改动，保护 Codex `[hooks.state]` 信任哈希）：

- **底层安全原语单源收敛与无循环依赖底座（`template/user-guard/hooks/_lib/{uguard_core,transcript_adapter,hook_io,process_guard,fs_safety}.py`、`template/user-guard/skills/fleet-evolve/scripts/fleet_state.py`、`template/claude/router/{router,ccswitch_admin}.py`）**：
  - **唯一底层原语真源（`uguard_core.py`）**：统一承载符号链接与 Windows 重解析点判定、拒绝硬链接与祖先链链接校验的原子写盘（归一化换行防双重回车）、跨平台文件锁（防目录逃逸与锁替换）、严格 LF（`0x0A`）分帧 JSONL 读取、`fleet_profile.local.json` 覆盖层合并与递归 `hook_safety` 只紧不松夹紧（含 `event_wall_timeout_sec`），以及跨平台一致的 UTF-8 POSIX 字节序路径排序。`fs_safety.py` 收缩为向后兼容转发门面。
  - **彻底切断循环依赖与事件感知自保护**：`process_guard.py` 消除对 `user_words.py` 的反向导入，按生命周期事件应用默认墙钟上限（`PostCompact`/`UserPromptSubmit` `8 s`，`PreToolUse`/`Stop` `12 s`，`SessionStart`/`PreInvocation` `25 s`），并在写出正常 JSON 前以原子 `disarm()` 配合超时 `os._exit()` 杜绝双份输出。新增单向下沉的 `hooks/_lib/transcript_adapter.py` 与 `hooks/_lib/hook_io.py`，统一四端文件快照、LF 增量与尾窗读取（含读后 `fstat` 核验与尾窗首行保护）、内容块归一化、全量会话身份串话校验，以及 `PreToolUse` `8 MiB` UTF-8 载荷上限与 `handoff/policy.json` 全祖先链链接检查。
  - **受限锚点边界与双侧 `core_sha256` 逐字节一致**：`fleet_state.py`、`router.py`、`ccswitch_admin.py` 与 `_harness/_uguard.py` 移除无上界向上遍历，仅校验受控安装布局与仓内非链接锚点；`fleet_state.py` 仅从纳入 `core_sha256` 清单的 `hooks/_lib/uguard_core.py` 加载核心原语，并使 Windows 与 WSL2 `core_sha256` 按 UTF-8 POSIX 字节序逐字节一致。
- **三端单入口生命周期钩子加速、防双计与事务恢复加固（`template/user-guard/hooks/{uguard_hook,status_guard,handoff_gate,reply_repeat_guard,session_context_loader,user_words}.py`、`template/user-guard/hooks.json`）**：
  - **工具门禁硬预算与并发租约对账（`status_guard.py`、`uguard_hook.py`）**：单向导入 `_lib/hook_io.py` 解除反向依赖，启动早期即按事件安装自保护；静态 AST 扫描引入 `_AstBudget` 硬预算、按对象标识记忆化、超长字符串前置截断与 `tuple`/`frozenset` 默认参数深拷贝防污染，超限安全收敛为 `<AST_BUDGET_LIMIT>`；外部写续租对账升级为 `512 KiB` 分块流式 LF 扫描（上限 `16 MiB`）与 16 槽有界并发待批队列，规范化工具别名并保证失败状态单调不可翻转；支持明确非交互调用（`tty=False` 或分页禁用且未显式请求分页）放行只读 `git log`/`diff`/`show`（`GIT_PAGER` 优先于 `PAGER`）。
  - **原生快通道、压缩防双计与 Stop 分层隔离（`handoff_gate.py`、`reply_repeat_guard.py`）**：原生 `PreToolUse` 新增锁前零扫盘零刷盘只读快通道（放行前校验祖先链无链接、策略有效与状态结构完整，默认 `policy.json` 不屏蔽本机 `fleet_profile.local.json` 的 `enforce` 覆盖）；重构 Claude 压缩对账 `_reconcile_claude_compactions`，正确处理手动 `/compact`、预刷盘 `PostCompact` 与 `SessionStart(compact)` 的先后与重复投递，杜绝漏计与双计；`reply_repeat_guard.py` 将确定性硬门禁与软语义提醒严格隔离，合并 `stdout`/`stderr`/`tool_result` 全字段识别测试失败谎报，并改为候选深拷贝落盘成功后再提交内存状态。
  - **轨迹归档预写意图恢复与防冻结（`user_words.py`、`session_context_loader.py`）**：引入预写发布意图文件（`.<sid>.pub_intent.json`）与单调代次（`generation`），支持两步写盘中断后的确定性前滚恢复，同时严拒来源不全、旧档不可读或非法覆写；Antigravity 换轨迹文件身份经会话绑定与覆盖核验后自动解冻，长会话旧档回建改为迭代式有界扫描消除深度递归异常与未闭合围栏吞轮次缺陷；Claude 与 Antigravity 同步核查单记录全部会话标识别名阻断跨会话串话。
- **跨端无头调度真包化、隔离工作树与确定性批次归约（`template/user-guard/skills/cae-harness/scripts/cae_harness.py`、`_harness/{__init__,_facade,_uguard,config,catalog,drivers,worktree,engines,upstream_audit,grounding,reconcile,read_plan,dispatch}.py`）**：
  - **真 Python 包导入（零 `exec()`）**：彻底移除 `cae_harness.py` 的 `compile()`/`exec()` 装配逻辑，改为进程锁保护下的物理路径 `spec_from_file_location` 真包加载与祖先链重解析点校验，拆出 `_facade.py`、`_uguard.py`、`drivers.py`、`worktree.py` 与 `upstream_audit.py`，并透传门面上下文至并发工作线程。
  - **可写流工作树隔离与原子回写（`worktree.py`、`dispatch.py`、`reconcile.py`）**：可写 `task`、`gate` 与 `batch` 流在独立隔离工作树（Git 仓库用 `git_worktree`，非 Git 并发流用 `temp_copy`，并隔离工具缓存环境变量）中运行；通过白名单与验收复核后，在按仓库顶层统一的锁内执行冲突校验与支持四阶段逆序回滚的原子回写（过滤验收构建产物），失败、越界或冲突直接丢弃隔离区并将未提交变更转存至 `uncommitted_worktree_changes`（宿主 `changed_files` 置空）。`cmd_gate` 与 `batch kind=gate` 均补齐验收后快照越界复核，`reconcile.py` 严验终态字段不回退历史通过轮次。
  - **跨工作区参考文件、空思考收口、超时抢救与批次归约（`engines.py`、`dispatch.py`、`reconcile.py`、`grounding.py`）**：为 `task`/`audit`/`gate`/`plan`/`batch`/`followup` 新增 `--ref-files` 与流字段 `ref_files`，启动前校核绝对路径无链接，临时镜像至 `.cae_ref_inputs/` 并在结束后仅清理本次新建镜像与空目录，同步接入 `citation_audit` 与跨工作区未声明路径前置诊断；`thinking_only_empty_output` 同会话最多触发一次禁工具紧凑只读收口（`thinking_only_wrapup`）；软硬超时优先抢救通过 Schema 的终态回执（`timeout_completed_output_salvaged`），遇终态失败事件立即返回不再误捞旧回执；`batch` 新增 `delivery_outcome`（`ok`/`partial`/`failed`）、`succeeded_count`、`failed_count`、`total_headless_streams` 与 `all_failed` 确定性归约字段并由 `reconcile.py` 优先消费；`grounding.py` 收紧字节容量语义锚定并跨 `KiB`/`MiB`/`GiB` 精确分数等价比对，`upstream_audit.py` 安全跳过无像素尺寸的响应式 SVG。
- **声明式安装计划、零写盘体检、文档整篇重写与离线回归扩充（`install.py`、`tests/test_v31_arch_hardening_offline.py`、`tests/test_harness_offline.py`、`README.md`、`docs/`、`AGENTS.md`、`template/user-guard/{README.md,rules/AGENTS.md,skills/cae-harness/SKILL.md,plugin.json}`、`CITATION.cff`）**：
  - `install.py` 委托底层原语至 `uguard_core.py`，由单源清单构造器统一向三端 `hooks/_lib/`、四端 `_harness/uguard_core.py` 与可选 `~/.claude/router/uguard_core.py` 分发并纳入漂移体检；引入声明式 `InstallPlan` 与“先写脚本与库 → 再提交策略与注册表 → 成功后清理退役脚本与缓存”的安全提交序；将 `audit_upgrade_status` 拆分为 11 项单一职责子函数并在零写盘作用域内执行，CC-Switch 只读元数据未命中时不创建临时目录或拉起子进程；修复章内受管条目后追加自定义规则及无标准标题文件的保留与幂等迁移。
  - 新增 `tests/test_v31_arch_hardening_offline.py`（83 项架构不变量与专项边界回归用例）并同步补强 `tests/test_harness_offline.py`；核验 CC Switch `v4.0.46` SQLite `schema 30` 核心四表列兼容并将 `ccswitch_admin.py` 的 `TESTED_MAX_SCHEMA` 升级至 `30`；同步刷新 `fleet_profile.json` 实测基线（Antigravity CLI `1.5.21`、Claude Code `2.1.334`），按 T0–T3 受众分层整篇重写并润色全仓公开与契约文档，同步 `3.1.0` 版本元数据。

---

## [3.0.5] - 2026-12-01

面向全仓安全边界加固、零契约退化同构去重与双侧实测终验，围绕跨端调度内核、三端单入口生命周期钩子、安装分发与路由、公理机器与 Lean 4 真内核、架构图及分层文档完成全量修补与回归闭环（三端 `hooks.json` 保持字节零改动）：

- **跨端调度内核、快照对账与分片加固（`template/user-guard/skills/cae-harness/scripts/_harness/{engines,dispatch,reconcile,read_plan,config,catalog}.py`、`cae_harness.py`、`tests/test_harness_offline.py`）**：
  - **写域与快照防绕过**：收紧 `_scope_subset_of` 消除公共子串、零层 `globstar` 省略与字面目录放大绕过。`snapshot_files` 在 `fast_stat=True` 路径对 Git 已脏小文件补算 SHA-256 并在零改动核验中补记 `HEAD` 与索引变化。软超时 `completed_output()` 过滤 `has_tool` 事件防止工具输出冒充回执。
  - **派工、对账与分片修复**：`cmd_followup --ticket` 补核 `engine`、`model` 与 `isolation` 并补齐父目录匹配 `is_file()` 校验。`cmd_batch` 修复 `os_readonly_enforced` 漏检 `staged_readonly_workspace`，对重叠物理目录的可写流在波次内串行化以消除 `peer_scopes` 竞态，并校验 `--max-rounds` 与顶层全失败状态。`reconcile.py` 补齐 `-c core.quotepath=false`、子目录相对路径裁剪、交集覆盖率与 `gate`/`batch` 终态判定修复。`read_plan.py` 补齐 `read-plan --isolation` 注册、合并同片同文件多行段并按行段核销 `cross-check`。
  - **去重与只读副作用清理**：`_decode_output_json` 改为标准 `json.loads` 优先并移除旧式转义预扫，删除不可达软超时与分片死代码，合并 `cmd_plan --override-json` 双算逻辑。只读 `probe_backends` 移除默认删文件副作用，补齐部分输出脱敏、`fleet_profile.local.json` 先校验后解析软链守卫，并在显式 `probe --discover-models` 中顺带读取本机 Codex 限流快照。
- **单入口钩子、生命周期门禁、安装器、状态锁与 Claude 路由加固（`template/user-guard/hooks/*`、`install.py`、`fleet_state.py`、`template/claude/router/*`、`tests/test_{guards,lifecycle,claude_and_router}_offline.py`）**：
  - **工具门禁加固与同构去重**：将 `state_dir` 移出 R4 可写白名单，超限或畸形 `PreToolUse` 载荷及锁异常一律 fail-closed，并将无锁静态检查前移至会话锁外。补齐 `install.py` 沙箱条件检查、多目标补丁逐项校验、`run_workflow` 与 `manage_task` 守卫及 Claude/Codex 路径键覆盖。提取公共 `_lib/shell_lex.py` 并合并三端公共 `PreToolUse` 核验管线。
  - **生命周期与门禁误报修复**：修复默认 `advisory` 模式下显式交接指令失效、显式 `advisory` 零宽限被覆写与 Codex 手动 `/compact` 误计自动熔断。修复并发轨迹追加与索引替换引发的归档冻结，收紧 `reply_repeat_guard.py` 否定前缀与并发核销竞态并前移 `off` 早退，同步修正 `handoff_gate.py` 历史拍板误拦与 `adaptive_policy.py` 小窗口阈值倒挂。
  - **安装分发、状态锁与路由硬化**：`install.py` 自动保留无标准标题的自建规则为自定义尾段，补齐 `fleet-evolve` 残留与脚本执行前软链检查，统一 `@client` 解析并避免重装重复追加 `py.exe` 参数。`fleet_state.py` 强化未认领重载锁防覆写、提案摘要绑定与 `core_sha256` 资产全覆盖。`router.py` 叠加 `fleet_profile.local.json` 并收紧 `Host`、回环地址与畸形请求校验，`ccswitch_admin.py` 加固切卡备份与配置并发比对。
- **公理机器 `cae-axioms` 与 Lean 4 真内核加固及同构瘦身（`template/user-guard/skills/cae-axioms/{SKILL.md,references/*,scripts/_axiom_lib/*}`、`tests/test_axioms_offline.py`）**：
  - **Lean 4 静态与真内核双层防伪**：拦截 `;#eval`、`;#exit`、`;#reduce` 与 `@[init]`/`@[command_elab]` 等元编程逃逸，封堵大小写不敏感文件系统上的保留模块名劫持与冲突，并将空真定理签名检查推广至全部公开定理。统一原生与 WSL2 内核审计驱动并移除重复脚本副本，经本机 Windows 与 WSL2 Lean 4.36.0 真内核完成内置骨架与对抗用例实测。
  - **原子复演、传递依赖与状态机收敛**：`export-packet` 与 `evidence.py` 追踪并打包 `.lean` 源码及传递本地导入依赖，`cmd_verify_replay` 改为副本完整核验后再原子落盘。`S4` 审计改为 `strip`，补齐 `-c core.quotepath=false`、强制 `entry_hash` 链校验、非 Git 目录导出排除输出目录及母子案卷有序双锁。合并 `rules.py` 双档校验与 `case.py` 子单事务重复实现。
  - **软公理分册数学严谨性精化**：在 `layer1_5-math-computation.md`、`layer2m-rational-mechanics.md` 与 `cae-axioms/SKILL.md` 中精化高维间断跳跃代数不相容前提、纯线性层柱面投影沿 $z$ 轴限定、紧闭单元节点插值型基充要条件与多线性基边界、热力学正测度域内部齐次偏导与凸耗散势零点梯度条件，并修正局部笔误与内部术语冲突。
- **分层文档校准、SVG 单源几何守卫与集成测试升级（`README.md`、`docs/`、`template/_shared/agents_spec.json`、`template/codex/agents/`、`template/user-guard/{rules/AGENTS.md,skills/cae-writing/SKILL.md,plugin.json}`、`grounding.py`、`tests/test_{v30_contracts_offline,e2e_integration}.py`、`CITATION.cff`）**：
  - 修复 `rules/AGENTS.md` Codex 端描述冲突（四端裁剪严控 `< 16,000 B`）、三端只读代理模板细微漂移与 `cae-writing` 非特定宿主目录假设。校准二维 Euler HLLC 静止接触间断判据、预算公式排版、`handoff-mode off` 真实钩子行为及卸载备份说明，并统一全仓书面措辞与脱敏红线。
  - 重绘并校准 `architecture-overview.svg`、`axiom-machine-architecture.svg` 与 `lifecycle-and-verification.svg`（外移上游维护旁路、居中三类冲突吸收态消除连线穿插、修正钩子阶段归属与 12 处前导空格塌陷），将 SVG 几何检查收口为 `grounding.py` 单源实现 `audit_svg_geometry`。升级端到端集成测试改为解析已安装 `hooks.json` 运行现役单入口 `uguard_hook.py`，并同步 `3.0.5` 版本元数据。

---

## [3.0.4] - 2026-12-01

面向长对话跨轮重构与架构升格场景，针对压缩恢复旧档冻结、短句纠偏误判确认、交接缺少已否决路线、实证门禁漏验、`cae-axioms` 冲突派生子单状态覆写与 Lean 多文件依赖校验缺陷，经原生并行实现与两轮双路跨端 `clean_room` 独立审查完成全量修复与文档对齐（三端 `hooks.json` 保持字节零改动）：

- **三端上下文压缩恢复与交接门禁加固（`template/user-guard/hooks/{session_context_loader,handoff_gate}.py`、`tests/test_lifecycle_offline.py`）**：
  - **解耦归档落盘与缺口复核，消除旧档冻结与 30s 无限空转**：修复已有完整归档遇单步未核实选项或同缺口复核时拒绝落盘最新用户原话的问题；改以会话、稳定记录标识与归一化正文指纹（兼容 Windows `\r\n`/裸 `\r` 迁移、拒绝损坏缓存并消歧正文粘贴伪分节）核验覆盖后增量落盘并单列缺口步骤；瞬态读写故障实行退避与有界重试（普通紧凑轨迹追加不再重置计数），并在尾行半截 JSON 或 `OSError` 异常分支继续调用 `_reconcile_agy_controls` 保留迟到控制指令对账。
  - **消除短句纠偏自我回音室与超预算旧立项挤压**：删除 `len(latest) <= 120` 无条件回读捷径，区分否定/撤回/纠正、带说明否定选项（覆盖三端 `ask_question_answer` 格式）与直接肯定，动作绑定步骤提取不再被参考步骤劫持，明确推翻轮自动折叠旧助手大纲；三端共用超预算格式器优先保障最新用户指令、关键已核实裁定与归档路径行可读，仅作历史背景的第 1 轮收紧至 `<= 500` 字并标注后续裁定优先，迭代收紧 `_close_unbalanced_fence` 确保极紧预算下围栏 100% 闭合且不超上限。
  - **交接模板补齐条件性已否决路线**：移除 Stage-1 advisory 压制探索措辞，在 `drain`/`freeze` 及 Codex/Claude 共用交接模板增设条件性“已否决／作废路线”（注明路线或票据标识、用户原话出处与当前替代方向）及历史旧总纲标注，保留 `freeze` 变更命令拦截、四要素与未取消票据真实状态交接契约。
- **实证门禁窄收口、终态防误判与空白提醒清理精细化（`template/user-guard/hooks/reply_repeat_guard.py`、`tests/test_guards_offline.py`）**：
  - **Gate B 窄化与范围证据补齐**：将 Gate B 全称缺口检测收窄至现有数据、算例、实验与证据存量断言（不误伤架构重构讨论，同时补齐“仓库里/仓内/全仓库”范围词与前置限定子句豁免）；补齐 `AbsolutePath` 等路径字段，收紧 `_is_index_path` 避免 `src/mapper.py` 与局部目录列表误记为已查总索引；`advisory` 模式下 A/B 命中后继续记录同回合 C 观测。
  - **堵住 Gate C 终态与提示词截断两处高危漏验**：拦截含否定词与 `status: RUNNING` 的未完工进度通知及 `>` 引用行伪终态；审查任务按工具发起调用时刻绑定 `launch_seq` 杜绝旧版审查覆写新版文档；禁止裸文件名跨目录多匹配及 `checked_file_count: 0` 空检查冒充通过；无围栏 `【新对话提示词】` 剥离改为按真实章节与跨空行外部汇报段（含列表项）终止，不再因正文中提及该标记截断全文；精细化跨轮空白交付提醒取消正则，防误清普通方案否决。
- **`cae-axioms` 冲突派生原判锁、Lean 4 三层等价拓扑编译与软法典对齐（`template/user-guard/skills/cae-axioms/{SKILL.md,references/layer2-domain-audit.md,scripts/_axiom_lib/{case,replay,lean_gate}.py}`、`tests/test_axioms_offline.py`）**：
  - **冲突派生谱系精准锁定与盲包/撤证闭环**：引入显式冲突派生谱系判定并淘汰按链长隐式推断 UNSAT，修复冲突派生子单及孙单在后续 `advance`/`declare_undetermined`/失活/复演中覆写 `original_claim_status` 的缺陷；旧单续办准确从冲突记录恢复本代与祖先失败类型，非冲突推广链不再误锁或把子代失败归罪于根命题；`export-packet` 按真实失败类型区分 `ILL_FORMED`/`VV_FAILED`/`UNSAT`，已 `VERIFIED_*` 案卷重跑复演遇现场探针失败时原子撤销旧证书并降回 `STRUCTURE_PASSED`。
  - **Lean 4 门禁三层等价白名单与确定性拓扑排序**：静态预检、原生与 WSL2 三层统一校验本地模块身份（硬拒含悬空软链接在内的符号链接、保留名 `Init`/禁名文件与含点号扁平文件，静态正则支持 Unicode 标识符，禁止 `allow_static_bypass_for_kernel_test=True` 配 `run_lean=False`），统一导入白名单为 `Init` 及本轮合法同目录源码模块，按导入依赖执行 Kahn 拓扑排序并以 Tarjan SCC 剔除桥节点误报，修复真内核非零退出码 `ok` 判断倒置实现 fail-closed。
  - **软法典低侵入增强与严格体量守卫**：在 `SKILL.md`（正文严控 `< 24,000 B` 通过 `agy plugin validate --strict` 零警告）与 `layer2-domain-audit.md` 增补轻量 Step 0（前提版本/替代关系核验、新支自身推矛盾才准否决、落实第一层 `三.5` 沉没工时归零与简约性候选边界）、相关命题 Q4/Q5 对偶自检及禁止脱离 `verify-replay` 口头颁发 `VERIFIED_*` 红线，封板第一层零改动、保持零常驻钩子。
- **全局规则双向举证与分层文档同步（`template/user-guard/rules/AGENTS.md`、`template/user-guard/skills/cae-harness/SKILL.md`、`docs/{workflow-guide,architecture-and-hooks}.md`、`AGENTS.md`、`template/user-guard/plugin.json`、`CITATION.cff`）**：
  - 在 `R3.1`/`R3.6`/`R6`/`R8`/`R9.4` 融入单源拍板与双向对称举证、外部审查保留但书、经用户确认前提变更后显式归档换测与条件性已否决路线（四端裁剪均严控 `< 16,000 B` 且零禁词）；`cae-harness/SKILL.md` 补齐按需方向争议两步净室盲审及 `plan --cancel-ticket`（含 `--force` 独立取消分支）；同步 T1/T2/T3 受众文档与 `3.0.4` 版本元数据。

---

## [3.0.3] - 2026-11-30

修复 `V3.0.2` 在 POSIX 精简钩子子集下暴露的 `SessionStart` 无条件跨模块导入缺陷，补齐三端按需延迟加载与缺失隔离及跨平台回归验证：

- **三端 `SessionStart` / `PreInvocation` / `UserPromptSubmit` 按需延迟导入与缺失隔离（`template/user-guard/hooks/{uguard_hook,session_context_loader}.py`、`tests/test_guards_offline.py`）**：
  - 将 `uguard_hook.py`（Codex / Claude Code）与 `session_context_loader.py`（Antigravity）中 `SessionStart` 重置分支的 `reply_repeat_guard` 导入改为先核验有效会话标识且 `<session_id>_repeat_guard.json` 存在后再按需加载，消除常规新会话启动时无谓导入复读守卫模块的冷启动开销，并修复 POSIX 最小脚本集测试 `test_21_posix_codex_hook_special_path_round_trip` 因缺少可选模块而返回空对象、丢失 `hookSpecificOutput` 的问题。
  - 为 `SessionStart`、`PreInvocation` 与 `UserPromptSubmit` 的跨模块复读守卫调用统一补齐 `ImportError` 隔离，确保单模块缺失时主上下文恢复与交接门禁不中断；三端 `hooks.json` 继续保持字节恒定。
  - 新增跨平台回归用例 `test_session_start_and_prompt_survive_missing_repeat_guard`，覆盖最小脚本子集下的 Codex/Claude `SessionStart` 与 `UserPromptSubmit` 降级、常规 `startup` 零热加载断言以及含待决状态时的重置清理。

---

## [3.0.2] - 2026-11-29

围绕跨客户端与多类大模型的“纯思考零正文（Thinking-Only Empty Output）”及重试“已交付幻觉”故障，在三端 `hooks.json` 字节零改动的前提下落地跨端空白交付追回、跨轮并发抢占提醒、无头引擎正文/推理拆栏与净室漏件披露，并归集发版标签 CI 修复：

- **三端单入口空白交付追回与跨轮并发抢占提醒（`template/user-guard/hooks/{reply_repeat_guard,session_context_loader,uguard_hook}.py`、`tests/test_guards_offline.py`、`tests/test_lifecycle_offline.py`）**：
  - **四通道统一归一化与 `Stop` 单次硬追回**：在 `reply_repeat_guard.py` 中将 Antigravity、Codex 与 Claude Code 轨迹统一归一化为推理态、可见正文、工具活动与终态类别四通道，明确区分可见拒答、`max_tokens` 截断、网络 EOF 与纯思考空输出。修复 `Stop` 空正文短路放行盲区，对“无重试纯思考空停（支持先调工具后末步纯思考空停）”与“前序纯思考空步 + 空输出拒收报错 + 重试空壳元确认短回复”三段铁证默认执行单次硬阻断追回正文，同时排除带定量工程结论或结构化正文的正常补答、防止无新 `last_assistant_message` 时倒置旧文本、忽略同轮后台 `SYSTEM_MESSAGE` 干扰，并通过 `repeat_guard.json` `version == 2` 可选字段 `deliveryGuardBlockedTurns` 实施单轮单次原子熔断。
  - **跨轮并发抢占追踪与 `UserPromptSubmit` 轻量分支**：新增有界 `pendingEmptyCheckSteps`（上限 4 条）跟踪因思考期间用户追加输入而延迟落盘为空 `DONE` 的前序回合，在 Antigravity `PreInvocation` 与 Codex/Claude `UserPromptSubmit`（在 `uguard_hook.py` 新增独立轻量上下文检查分支并与 `handoff_gate` 的 `additionalContext` 去重合并）注入一次温和提醒并在消费、补充交付、取消或会话重置时清理；缺失 `turn_id` 的迟到 `Stop` 不得覆盖已空终态新轮，三端 `hooks.json` 保持字节恒定以保护 Codex `[hooks.state]` 信任哈希。
  - **Codex `Stop` 硬停机合并加固**：加固 `uguard_hook.py` `Stop` 合并路径，当 `handoff_gate` 已返回 `continue: false` 时隔离复读守卫异常且绝不覆写硬停机指令；同步修复 `_codex_turn_reply` 处理 `content: null` 的健壮性。
- **无头调度器正文/推理拆栏、软超时隔离与净室透明披露（`template/user-guard/skills/cae-harness/scripts/_harness/engines.py`、`template/user-guard/rules/AGENTS.md`、`tests/test_harness_offline.py`、`tests/test_v30_contracts_offline.py`）**：
  - `_session_trace` 将正式可见回复（`last_messages`）与内部推理摘录（经 `_redact_runtime_secret` 脱敏的 `reasoning_excerpt`）拆栏分列，不再以推理文本冒充正式交付；软超时 `completed_output()` 过滤纯推理事件，杜绝内部思考草稿中的 JSON 被误解包为成功回执；进程正常退出但仅产生内部思考时于 `invalid_output` 附加 `delivery_anomaly: "thinking_only_empty_output"` 与不覆盖前置诊断（如 `soft-denying`）的提示。
  - `_inline_readonly_prompt` 在多文件 `clean_room` 过滤代理规则文件时不再静默报零省略，改为显式写入 `excluded_instruction_files` 与 `omitted_files`。
  - 在全局规则模板 `R3.6` 增补 `@client:dsh` 无钩子端空白回复与续接自检兜底条款及 `@client:hooks` 配套约束（通过四端零禁词与 `< 16,000 B` 离线契约测试）。
- **发版 CI 对齐、真内核测试心跳与文档同步（`.github/workflows/ci.yml`、`tests/test_axioms_offline.py`、`README.md`、`AGENTS.md`、`docs/`、`template/user-guard/`、`CITATION.cff`）**：
  - 归集 `28a719a` 与 `675c365` 对沙箱 `all_aligned` 断言及入口总览的修复，确保新补丁标签完整通过全套离线与标签版本一致性 CI 门禁；将 `tests/test_axioms_offline.py` 中真实 Lean 编译器校验（`--run-lean`/`--wsl-lean`）改为周期心跳进度提醒加宽松防死锁兜底（普通离线子命令保持 `30s` 限值），避免本机冷编被短硬限时误杀；同步更新四级受众文档与版本号元数据。

---

## [3.0.1] - 2026-11-29

基于双端（原生 `/swarm` 7 路并行 + 外部跨端独立对抗审查）全仓与 GitHub 线上网页交叉只读审计，完成队列 A/B 元层演进归集、13 项阻断级安全/状态机/调度/测试缺陷修复、4 张 SVG 几何渲染修复与文档口径校准：

- **公理引擎与 Lean 4 安全、数学规则及净室协议加固（`template/user-guard/skills/cae-axioms/{lean/LogicCore.lean,scripts/_axiom_lib/*,SKILL.md}`、`tests/test_axioms_offline.py`）**：
  - **Lean 4 静态预检防绕过**：重写 `_strip_lean_comments_and_strings`，正确解析原始字符串 `r#*"..."#*`（不解析内部反斜杠且未闭合 fail-closed）与插值字符串 `<ident>!"..."`（保留 `{...}` 内嵌代码），并新增拦截 `macro_rules`、`elab_rules` 与 `#reduce`，堵死原始/插值字符串绕过预检并在编译期执行 `#eval` 的高危漏洞。
  - **净室导包与盲审防泄密**：`export-packet` 与 `verify-replay` 在计算受跟踪文件树摘要时统一排除案卷自身（受 Git 跟踪案卷不再因导包回写触发 `REPLAY_FILE_TREE_DRIFT`）并消除同文件二次读盘窗口；`_expected_blind_assertions_template` 改为固定分支无关模板，杜绝向净室复演方泄露作者退出与证书分支；`verify-replay` 兼容还原 `cae_harness --output` 默认脱敏的 `<HOME>`/`<TEMP>` 路径前缀，并补齐 `feedback` 大小写路径与 IPv6/回环段脱敏正则。
  - **数学规则与充分证书对齐法典**：对齐层 1.5 `二.A.2` 与 `2B.1`，`S2` 仅对严格超定（`independent_jump_relations > state_dim + 1`）或显式 `overdetermined_jump_conflict` 判 `UNSAT`（不误锁标量 Burgers 等 $m+1$ 恰定相容例）；`S3` 为原型 `IV.1` 增加可选 `iv1_mode`（缺省保守拦截，仅显式声明 `linear_projection_in_image` 且具实证见证时放行象空间内投影相容例）。`exhaustive_domain` 实跑探针强制输出结构化 `verified_domain` 清单逐元素覆盖 `domain_spec_file`（探针与终态重跑双向校验）；`artifact_bound_lean` 将四份内置骨架全数标为元模块、强制绑定 `artifact_files` 文件哈希、盲包透传 `artifact_binding`，且尊重显式保守声明 `finite_probe_only`。
  - **公理状态机元层演进与纯核 Lean 4 补齐（含 `16285a0` 归集）**：在 `L2_CONSTRAINT_ROLE` / `S3_CLOSURE_CONSTRAINT` 落地 `quantifier_scopes`（第一层 `零.1` 与 `一.5`）、`NON_FORMALIZED_ZONES` 双档隔离、`L1` DAG 单调传染与孤立 `inherited_failure` 校验、`HALT_VV_CONFLICT` 纳入 `LOCKED_HISTORY_STATES` 及出边、`三.4` `positive_inference_audit` 条件收紧、自定义 `--lean-dir` 非 `4.36.x` 诚实跳过提示、`_harness/reconcile.py` 表头补齐完整 32 位 `run_id`，以及 `LogicCore.lean` 4 条零公理 `一.5` 纯核定理（40 → 44 条，经 WSL2 Lean `4.36.0` 真内核重放更新黄金签名）。
- **跨端调度器按行分片、净室隔离与多轮 `batch gate` 修复（`template/user-guard/skills/cae-harness/scripts/_harness/{read_plan,engines,dispatch,config}.py`、`tests/test_harness_offline.py`）**：
  - **按行分片全链保真**：`read-plan --emit-spec` 保留公开字段 `file_line_ranges`；`_inline_readonly_prompt` 按行段流式切片并带真实行号内联超大文件（不再按整文件体积直接丢弃）；`build_cross_check_report` 对跨多片拆分的 `(file, engine)` 优先暴露失败/超时并标记 `partial_delivered`，杜绝首片成功掩盖后片超时。
  - **隔离过滤与边缘健壮性**：`build_read_plan` 将 `clean_room` 传入 `_resolve_read_plan_engines` 严格排除不兼容端且无可用后端直接报错，兜底分支同步保留 `isolation='clean_room'`；`plan --approve-ticket --override-json` 覆写 `role:*` 时保留 `isolation` 过滤；`cross-check` 遇缺失 `engine` 回执安全降级不抛错；`invoke_engine` 透传 `caller` 保持会话归档按调用端隔离。
  - **多轮 `batch kind=gate` 三缺陷修复**：修复多轮 Token 累计死代码（按 `usage_source`/`total_tokens` 跨轮累加）、每轮工人执行前刷新快照防首轮 `verify_cmd` 产物误判 `scope_violation`，并将 CLI `--max-rounds` 修正为优先覆写 `stream.max_rounds`。
- **钩子、安装器、自更新守卫与测试可信度加固（`template/user-guard/hooks/{uguard_hook,status_guard,user_words}.py`、`install.py`、`fleet_state.py`、`ccswitch_admin.py`、`tests/`）**：
  - 修复 `uguard_hook.py` `Stop` 事件双路 `systemMessage` 合并丢消息缺陷；加固 `status_guard.py` 外部写入续租在缺 `call_id` 路径必须校验目标文件名特征；在 `install.py`、`user_words.py`、`_harness/config.py` 与 `ccswitch_admin.py` 四处统一加固 `hook_safety` 合并（忽略非字典覆盖，拒绝 `bool`/`NaN`/`Inf`/`<=0` 并夹紧下限）。
  - 修复 `install.py` DSH 同时命中硬钩子与主版本跃迁时 `elif` 吞信号问题；`fleet_state.py` 门禁兼容开启 `doc_hygiene=True` 并补齐目录级软链/重解析点校验；`ccswitch_admin.py` 补齐 `CAE_FLEET_PROFILE_LOCAL` 支持。
  - 消灭 6 处软链安全测试在无权限 Windows 上的静默 PASS（补齐 `Path.lstat` 重解析点回退）、修复 `07-N5` 与 Gate C 2 处测试假覆盖、收紧宽泛断言，并新增 **6 张 SVG 几何防溢框/防穿字/防断连回归测试**与 **`plugin.json` / `CHANGELOG.md` 版本一致性测试**。
- **去单一宿主默认偏置、发版标签闭环与公理机器深度加固（`dispatch.py`、`catalog.py`、`reconcile.py`、`grounding.py`、`user_words.py`、`uguard_hook.py`、`fleet_state.py`、`cae-axioms`、`.github/workflows/ci.yml`、`CITATION.cff`、`docs/assets/*.svg`）**：
  - **去 AGY 默认化与跨端路由对等**：`dispatch.py` 未知调用端不再静默落盘 `.gemini`（优先按脚本安装根识别，中性回落 `~/.cae-harness/state/dispatch_plans`）并在 `_save_plan`/`_supersede_prior_pending_tickets` 透传 `caller`；`user_words.py` 新增 `detect_hook_client`，四钩子默认 `--client auto` 按环境/路径/载荷识别宿主，`candidate_dispatch_plan_dirs` 不再向 Codex/Claude 会话跨宿主追加 `.gemini` 票据目录；`catalog.py` 补齐“发起/派发/启动”点名动词；`docs/workflow-guide.md` 与 `cae-harness/SKILL.md` 将四端 `$HARNESS` 示例对等注释；`ci.yml` 新增四端 `capability_matrix` 与 `all_aligned` 平等断言。
  - **Git 标签 / Release / Zenodo / 网页机械闭环**：`CITATION.cff` 补齐 `version` 与 `date-released`；`grounding.py` 与 `fleet_state.py` 均新增 `plugin.json`/`CHANGELOG.md`/`CITATION.cff` 三方版本一致校验及本地 `release_sync` 标签滞后提醒；`ci.yml` 增加 `V*`/`v*` 标签触发与版本一致性门禁；全局规则 `R3.1.4`、`AGENTS.md` 与 `fleet-evolve/SKILL.md` 明确推送后须主动提醒新建标签、发布 Release 并核对 DOI 与网页。
  - **`cae-axioms` 五处细缝与不变量补齐**：`S4_LOCAL_SPECTRAL_VV` 补齐与 `L3` 对等的 `positive_inference_audit`；`reconcile.py` 对复演包目录输出 `packet_sha256` 行且 `replay.py` 强校验对账包锚定与票据 `session_id`；`verify-replay --run-lean` 锁存 `manifest_case_head_digest` 与 `case_head_digest` 供 freshness 核验；自定义 `--lean-dir` 拷贝或改名内置骨架仍受源哈希识别阻断 `UNBOUND_META_THEOREM`；`init` 新增中性 `--caller` 与 `head_tags`/`latest_tag` 基线，`report --require-verified` 放行 `VERIFIED_NO_T` 时输出非正向提醒。
  - **全景图重构与 SVG 机械卫生下沉**：彻底重绘 `user-panorama-overview.svg` 并校准 `subagent-routing-decision.svg`（对称总线、四端并列原生模式、修复 `Claude Code (cc)` 胶囊碰撞与 `106px` 等宽、修复箭头双翼遮挡、修正 Layer 3→2 支撑箭头方向与 Layer 4 独立旁路、修正 Codex `/hooks` 与单装 AGY 无 `clean_room` 矛盾、消除生造词 `定量验测`）；将真实 CSS 字号/加粗、右溢框、兄弟胶囊碰撞与箭头双翼遮挡守卫直接下沉至 `grounding.py --doc-hygiene` 与 `test_v30_contracts_offline.py`。
- **线上 SVG 渲染修复、首页横滚优化与文档口径对齐（`docs/assets/*.svg`、`README.md`、`AGENTS.md`、`docs/`、`SECURITY.md`、`SKILL.md`）**：
  - 修复 4 张架构图实测视觉硬伤：`user-panorama-overview.svg` 文字右溢卡片边框与标签偏紧、`architecture-overview.svg` 橙色竖箭穿字、`axiom-machine-architecture.svg` 水平蓝线横穿文字与共享总线悬空断连 `133px`、`user-and-evolution-flow.svg` 绿虚线穿字与灰箭头翼擦字，全部经本机 Chromium 逐图复检零缺陷。
  - 优化 `README.md` 桌面端表格 2 与目录树代码块宽度消除横向滚动；精确对齐 `PostCompact`/`SessionStart` 分工、Codex `hooks.json` `advisory`/`enforce` 切换字节恒定边界、`agents_spec.json` 契约源定位、Codex 只读代理 `sandbox_mode`、`SECURITY.md` 单入口钩子描述及 `CHANGELOG.md` 历史范围表述。

---

## [3.0.0] - 2026-11-29

完成四客户端原生共存、三端单入口钩子与安全加固、规则与代理按端因地制宜分发、派工正交轴补全、公共配置去私有化、全套架构图重绘与公理化元更新架构升级（对应远端标签 `V3.0.0` 基线及同日队列 A 硬化）：

- **同端原生编排解耦与核心安全加固（`template/user-guard/hooks/{uguard_hook,status_guard,session_context_loader,handoff_gate,reply_repeat_guard,user_words}.py`、`template/user-guard/skills/cae-axioms/scripts/_axiom_lib/replay.py`）**：
  - 将 `cae_harness.py plan` 外置票据收口为仅硬守卫外部无头重负载（`cae_harness_headless`）与裸调无头 CLI（补齐 `agy -p`/`--print`/`--prompt`/`--input-format stream-json` 及 `manage_task(send_input)` 拦截）。同端只读多路子代理、用户显式发起的原生斜杠编排与原生子代理会话直接放行，未获指示可写多路在 AGY/Claude 走宿主 `ask`，Codex `PreToolUse` 按 fail-closed `deny` 拦截并停用续租。
  - 外部写入续租强绑定 `call_id`、`tool_name` 与 `ext_target`，杜绝无关工具成功误激活租约。补齐 AGY `apply_patch` 与 `run_workflow`（含 `call_tool` 与别名追踪）的 R4 写边界检查。
  - 三端有钩子端默认交接策略统一为 `advisory`，手动 `/compact` 独立计数不入自动熔断（Claude 补齐同偏移 `PostCompact` 去重），`/goal` 激活期不启发式强杀。Codex/Claude `Stop` 先核交接再核账单并合并 `systemMessage`，`reply_repeat_guard.py` 跨端 `advisory` 写入各端日志目录并按真实压缩计数核验。
  - 加固 `cae-axioms` `verify-replay`：要求票据精确绑定当前 `packet_sha256`（杜绝同目录重导新包复用旧票据），并强制校验机械对账账本包含对应 `run_id`。
- **三端单入口钩子、规则裁剪校验与安装器同步加固（`install.py`、`template/_shared/agents_spec.json`、`template/{user-guard,codex,claude}/`、`fleet_state.py`）**：
  - 新增三端单入口调度器 `uguard_hook.py`（Antigravity、Codex、Claude Code 每事件 1 个进程；DSH 明确为 `no_lifecycle_hooks` 与 `native_file_sandbox`）。Codex 与 Claude 交接策略落盘至 `hooks/state/handoff/policy.json`，在 `advisory` 与 `enforce` 间切换保持 `hooks.json` 字节恒定以保护 Codex `[hooks.state]` 信任哈希。
  - 新增 `template/_shared/agents_spec.json` 作为三端只读代理统一语义契约源，Claude 只读代理增补 `disallowedTools`、`permissionMode: dontAsk` 与 `maxTurns` 硬化。`install.py` 对 `rules/AGENTS.md` 的 `@client` 条件块执行静态闭合与合法性校验，按端零泄漏裁剪，镜像同步自动保留用户本机 `fleet_profile.local.json`，停止向普通宿主下发 `fleet-evolve` 并按活跃客户端过滤 `read_errors`。
  - 扩充 `fleet_state.py` `core_sha256` 校验锁覆盖全部核心脚本、`install.ps1`/`install.sh`、`fleet_state.py`、钩子、规则、代理模板、技能文档、`template/claude/router/` 与 `tests/`。
- **公共配置解耦、派工正交轴补全与四端元更新探针（`fleet_profile.json`、`ccswitch_admin.py`、`scripts/_harness/{config,engines,dispatch,read_plan,reconcile}.py`）**：
  - 从公共 `fleet_profile.json` 解耦个人私有 CC Switch 卡片与模型覆盖，个人覆写统一移入不进 Git 的同级 `fleet_profile.local.json`（`hook_safety` 只紧不松）；`ccswitch_admin.py` 支持自动深度合并本地覆盖。
  - 自动选路按 `--isolation` 过滤不兼容后端；`audit` 与 `batch` 补齐 `--clean-room`，`batch` 支持 `kind=gate` 多轮返修（`--max-rounds`）；默认票据目录按调用端隔离，原生通道按宿主能力校验，计划卡披露生效隔离与跨端同族独立性提醒。
  - 严格遵循 `cae-axioms` 第一层 `四.3–四.4` 与第二层 `2C.3` 反身隔离红线：`install.py --audit-upgrade` 输出四端四值只读 `capability_matrix`、`evaluated_clients`/`skipped_clients` 及运维阻断（`recommended_actions`）与演进信号（`evolution_signals`）双轨分离。
- **全套架构图重绘、受众分层文档重写与写作润色（`README.md`、`AGENTS.md`、`docs/`、`docs/assets/*.svg`、`CITATION.cff`、`SKILL.md`）**：
  - 新增 [docs/assets/user-panorama-overview.svg](docs/assets/user-panorama-overview.svg) 与 [docs/assets/subagent-routing-decision.svg](docs/assets/subagent-routing-decision.svg) 并重绘其余 4 张架构图；整篇重写并按 `cae-writing` 润色核心公开文档与契约文件（`README.md`、`AGENTS.md`、`docs/`、`template/user-guard/README.md`、`SKILL.md` 与 `CITATION.cff`），消除全部断裂条款引用并全仓零违例通过 `check-grounding --target . --strict --doc-hygiene`。

---

## [2.1.2] - 2026-11-28

基于多代理只读复盘沉淀 5 项宿主机升级发现、体检守卫与安装脚本加固：

- **统一独立 `codex-package` 目录发现与优先级（`install.py`、`template/user-guard/skills/cae-harness/scripts/_harness/config.py`、`tests/test_harness_offline.py`、`tests/test_claude_and_router_offline.py`）**：
  - 将独立包目录 `~/.local/share/codex-package/bin/codex[.exe]` 纳入 Windows、POSIX 与 WSL2 跨侧探测的最高优先级，并加入 `_prefer_codex_package_binaries` 的 `standalone_bins` 豁免，避免独立安装的完整包被 `mtime` 更新的 WindowsApps MSIX 或残留桌面缓存反杀；
  - 修正 `_harness/config.py` 在 `PATH` 命中 WindowsApps 时跳过用户独立安装以及 POSIX `shutil.which` 未排除 `/mnt/[a-z]/` 互操作包装器的缺口；在 `install.py --audit-upgrade` 新增 `codex.package_isolation_warning` 只读检查，告警直接混压进共享 `~/.local/` 的 `codex-package`。
- **升级 CC Switch `schema 29` 基线并显式暴露超基线告警（`template/claude/router/ccswitch_admin.py`、`install.py`、`docs/architecture-and-hooks.md`）**：
  - 经双侧实库核对将 `TESTED_MAX_SCHEMA` 升至 `29`，并扩展 `disable-prompts --app-type` 支持 `dsh`；
  - 在 `install.py --audit-upgrade` 新增 `review_ccswitch_schema` 建议码，当宿主数据库 `schema_version` 超出 `TESTED_MAX_SCHEMA` 时不再静默返回 `all_aligned: true`。
- **强化 `--sync-model-defaults` 缺缓存汇总告警、管道健壮性与升级核验纪律（`install.py`、`template/claude/router/update-cc-switch-wsl.sh`、`template/user-guard/skills/fleet-evolve/SKILL.md`、`docs/architecture-and-hooks.md`）**：
  - 当 `--sync-model-defaults` 因缺少有效 `models_cache.json` 跳过更新时，在 `install.py` 结束横幅旁输出醒目 `[!]` 提示并注明 `--skip-test` 增量补同步路径；同步更正 `docs/architecture-and-hooks.md` 对 `refresh_codex_model_catalog` 的误导表述；
  - 在 `update-cc-switch-wsl.sh` 为 `sudo apt install` 重定向 `</dev/null`，防止外层管道执行时被 `apt` 耗尽标准输入；在 `fleet-evolve/SKILL.md` 增补宿主机客户端升级四条核验纪律（读发行说明与多文件包隔离、禁用非交互管道假冒烟、按序收尾与回退明示）。

---

## [2.1.1] - 2026-11-28

基于真实双平台长会话日志取证完成 5 项会话生命周期与写作机制修复，并刷新四客户端联网评估台账至 `2026-11-28`：

- **修复回合结束门禁子代理登记崩溃（`template/user-guard/hooks/reply_repeat_guard.py`、`tests/test_guards_offline.py`）**：
  - 修复 `_register_pending_review` 直接将 `user_words.parse_agy_created_subagent` 返回的 `dict` 加入 `pending_review_agents` 集合导致的 `TypeError: unhashable type: 'dict'` 异常，避免整回合 Stop 实证门禁、重复等待拦截与完工回执核验在启动审查子代理时退回静默放行；改为提取字符串会话标识（`conversationId` / `conversation_id` / `id`）后精确结算异步审查返回。
- **修复三压缩均值间隔死代码并新增单回合高频压缩熔断（`template/user-guard/hooks/handoff_gate.py`、`tests/test_lifecycle_offline.py`）**：
  - 将 `_merge_telemetry` 中 `recentAvgInterval` 计算条件由 `len(intervals) >= 3` 修正为 `len(intervals) >= 2`（仍取尾 3 段均值），激活 3 次压缩起生效的 `interval_warning`；
  - 在 `_evaluate_triggers` 新增单回合高频压缩熔断 `turn_cp_thrashing`（单用户回合内连续压缩次数达 `DRAIN_TURN_CPS` 且近期均值间隔不高于 `DRAIN_THRASH_AVG_INTERVAL` 时直接升入 `Stage-2 drain`），阻断大文件全量吞读引发的快速连续压缩失忆循环，同时对健康宽间隔长会话保持零误触。
- **消除只读 `git` Python AST 边界误报并加固 `git grep -O` 拦截（`template/user-guard/hooks/status_guard.py`、`template/user-guard/hooks/_lib/shell_lex.py`、`tests/test_guards_offline.py`）**：
  - 在 `_eval_ast_path_candidates` 增补字面量 `str.join(iterable)` 静态求值（与 `os.path.join` 严格分离，防止如 `"|".join(stems)` 在只读 `git grep` 中被误判为动态未解析命令）；
  - 在 `_bind_ast_target` 增补有限定长元组集合按槽位转置解包（兼容 `for name, r in repos:` 循环，含星号解包仍回退动态拦截），并在 `_is_ast_readonly_subprocess_call` 支持前置多候选项目内 `git -C` 路径及链式 `-C` 逐级边界核验（不混淆子命令后 `git grep -C` 上下文行数参数）；
  - 在 `shell_lex.parse_readonly_git_prefix` 与动态尾部参数检查中拦截 `git grep` 的 `-O` / `--open-files-in-pager`（防止拉起编辑器或分页器），并清理 `" diff.external"` 前导空格笔误。
- **新增三端双压缩窗口实质助手回复归档与短确认按需回读指针（`template/user-guard/hooks/user_words.py`、`template/user-guard/hooks/session_context_loader.py`、`tests/test_lifecycle_offline.py`）**：
  - 在 Antigravity、Codex 与 Claude Code 压缩/恢复提取链路统一新增 `select_compaction_window_assistant_replies` 与 `save_assistant_replies_markdown`：仅提取两次压缩边界之间的实质助手回复（过滤短工具旁白，Antigravity 按需回查 `transcript_full.jsonl` 还原截断正文，窗口为空时回退保留前窗口最后 1 条），独立原子落盘至 `<session_id>_assistant_replies.md`，与用户原话档案及校验清单物理隔离；
  - 压缩回溯消息仅注入紧凑文件路径与标题大纲索引；当最新用户指令为简短确认或指代（如“批准 / 按你建议”）时自动提示执行前先 `read_file` 查阅归档核对完整方案与参数细节，避免仅依赖有损摘要漏项。
- **长文防输出截断分块指引、净室复演模板修复与联网配置台账刷新（`template/user-guard/skills/cae-writing/SKILL.md`、`template/user-guard/skills/cae-axioms/scripts/_axiom_lib/replay.py`、`docs/workflow-guide.md`、`docs/architecture-and-hooks.md`、`fleet_profile.json`、`plugin.json`、`tests/test_axioms_offline.py`）**：
  - 在 `cae-writing/SKILL.md` 与 `docs/workflow-guide.md` 区分“单一全景构思”与“单回合工具输出上限”：超 20 KB 长稿先向会话 `scratch/` 提炼已核实公式与数值锚点表，再由同一执笔按逻辑章节顺序有界分块落盘，并将重型起草与盲读拆分为独立零压缩会话；
  - 经 `cae-axioms` 真实净室 `packet_replay` 暴露并修复 `_axiom_lib/replay.py` 中 `_expected_blind_assertions_template` 的两处单源漂移：`exit_kind` 模板误写已废弃名称而非 `EXIT_KINDS` 规范值 `evolution_decoupled`，且 `objective_roles` 模板未直接列出 `OBJECTIVE_ROLES` 七分枚举，现统一由 `contract.py` 单源派生并补回归单测；
  - 刷新 `fleet_profile.json` 的 `evaluated_at` 与 `capability_ledger.last_online_refresh_at` 至 `2026-11-28`，保持五类动态角色与订阅启停矩阵不变，并更新 DSH 上游实验性钩子协议状态说明。

---

## [2.1.0] - 2026-11-28

新增点名触发的通用与科学计算公理审查技能 `cae-axioms`（四层条款级单向无环法典、纯标准库双档硬公理状态机、零 Mathlib 纯核 Lean 4 真内核校验驱动与净室 `packet_replay` 复演协议），并完成全仓公开文档、架构图示、经典文献溯源、法律安全治理与多端双平台配置全面核校：

- **按需公理审查法典与公开经典文献溯源（`template/user-guard/skills/cae-axioms/references/`、`SKILL.md`）**：
  - 建立四层条款级单向无环图（DAG）软公理分册：`layer1-logic-epistemology.md`（封板通用多类经典逻辑与外生反身底座，零学科特例）、`layer1_5-math-computation.md`（封板形式数学与有限计算底座，含测度-微分化归、弱解间断与四类约束原型，零物理前提）、`layer2m-rational-mechanics.md`（演进态正测度理性力学与热力学公理，借 `2A·D1–D2 -> 2M -> 2A 规范` 条款级无环依赖消除跨层回环，零离散前提）与 `layer2-domain-audit.md`（封板 `2A` 经验物理、`2B` 书面评议与 `2C` 反身生态分支）；
  - 新增元层非前提索引 [references/layer-citations.md](template/user-guard/skills/cae-axioms/references/layer-citations.md)，逐层补齐国际公认公开经典教材与奠基文献出处，明确文献仅作术语锚定与溯源而非诉诸权威前提，并界定与 Lean 4 及第三层外部仓库的零源码内嵌边界。
- **双档 Python 3.11+ 硬公理状态机与净室 `packet_replay`（`scripts/axiom_gate.py`、`scripts/_axiom_lib/{contract,lean_gate,evidence,rules,case,replay}.py`）**：
  - 按职责拆分为薄安全入口 `axiom_gate.py`（非符号链接/重解析点校验）与 6 个标准库模块，严格分离通用第一层档 `--profile core`（`L0`–`L3` 四关，零物理字段）与科学计算扩展档 `--profile cae`（`S0`–`S4` 五关，默认档位）；
  - 实施单源严格 Schema（拒未知键、重复键、布尔冒充整数与字符串真值强转）、`L1` 有限模块 DAG 无环与跨文件边界对账、根冲突吸收态 `HALT_ROOT_CONFLICT`（跨平台文件锁与事务幂等子单派生，永久继承不可变冲突历史）、`stage_digest` 前驱链校验与双哈希（`raw_sha256` / `normalized_sha256`）精准级联失活；
  - 正交切分三档终态 `STRUCTURE_PASSED`、`VERIFIED_NO_T` 与 `VERIFIED_T_ASSERTED`，落地 100% 复用 `cae_harness.py --clean-room` 的 `export-packet` / `verify-replay` 净室复演协议（`cae_harness` 净室镜像与内联同步支持自动识别复演包 `manifest.json` 及无扩展名 `blobs/<sha256>`，交叉验签 `APPROVED` 票据、机械对账账本与盲推断言，拒收 `ast_only`、`timeout_salvage` 与无退出码离线探针，绝不自动执行包内命令），并补齐 `feedback` 脱敏防跨层倒灌准入守卫。
- **零 Mathlib 纯核 Lean 4 骨架与真内核驱动（`lean/{LogicCore,ConvexDirectSum,GalileanBox,DissipationGeneric}.lean`、`_axiom_lib/KernelAudit.lean`）**：
  - 编写四份零 Mathlib、零 Lake 纯核 Lean 4 骨架：`LogicCore.lean`（40 条契约定理与完整 `Nonempty` 见证）、`ConvexDirectSum.lean`（非退化有序交换环、幂等直和与双极限/原型 IV.2 反例）、`GalileanBox.lean`（正测度控制体、重合界面平衡、伽利略推动与共动通量纯化）与 `DissipationGeneric.lean`（非退化有序交换环、反对称零二次型、有限差半正定耗散与算子级双退化三维双活跃见证）；
  - 落地静态预检硬短路与受控真内核驱动 `KernelAudit.lean`（锁验自身 SHA-256、洁净临时目录独立编译 `.olean`、禁用初始化器加载并执行 `Kernel.Environment.replay` 与全量 `collectAxioms ⊆ {propext, Classical.choice, Quot.sound}` 闭包核验），支持 Windows 原生 `--run-lean` 与跨侧 `--wsl-lean`。
- **跨模块集成、测试矩阵、公开文档与开源治理全面更新（`grounding.py`、`fleet_state.py`、`install.py`、`tests/`、`docs/`、`README.md`、`SECURITY.md`、`LEGAL.md`、`CITATION.cff`、`CONTRIBUTING.md`、`NOTICE`、`plugin.json`）**：
  - 将 `axiom_gate.py` 与 `_axiom_lib` 纳入 `cae-harness` `grounding.py` 脚本锚点校验，将 `cae-axioms` 核心脚本与 `.lean` 文件纳入 `fleet_state.py` `core_sha256` 完整性锁与 `install.py` 四端双平台同步检测；新增 `tests/test_axioms_offline.py` 全面离线回归并扩展 `tests/test_e2e_integration.py` 的 `test_52` 机械守卫 `.lean` 文件 SPDX 许可头；
  - 新增架构图 [docs/assets/axiom-machine-architecture.svg](docs/assets/axiom-machine-architecture.svg) 并同步刷新存量架构与流程图，整篇重写与润色 `README.md`（控制在入口体积预算内）、`docs/workflow-guide.md`、`docs/architecture-and-hooks.md`、`AGENTS.md` 与 `template/user-guard/README.md`，同步补齐 `SECURITY.md`、`LEGAL.md`、`CITATION.cff`、`CONTRIBUTING.md`、`NOTICE`、`.github/ISSUE_TEMPLATE/bug_report.yml` 与 `plugin.json` 中的 `cae-axioms` 安全边界、Lean 工具链非关联声明及引用元数据。

---

## [2.0.6] - 2026-11-26

补齐开源法律治理体系、全仓脚本许可证与版权头、GitHub 合规交互模板及自动化回归守卫，并对公开文档的许可条款、数据流向与权属表述完成跨端核校：

- **开源法律与社区治理文档（`LEGAL.md`、`SECURITY.md`、`CONTRIBUTING.md`、`CODE_OF_CONDUCT.md`、`README.md`、`NOTICE`、`CITATION.cff`、`.timestamps/README.md`、`AGENTS.md`）**：
  - 新增 `LEGAL.md`，集中说明独立开源定位、第三方商标权属与 Apache License 2.0 第 6 条非授权边界、再分发条件与专利终止条款（第 3 条与第 4 条）、按现状免责与责任限制（第 7 条与第 8 条及《中华人民共和国民法典》第五百零六条法定边界）、安全关键领域设计边界提示、本地与联网数据流向、非生成式人工智能服务声明，以及依 GitHub 官方内容移除流程与脱敏模板分流处理的异议沟通机制（含善意处理不构成自认与防范不实通知条款）；
  - 新增 `SECURITY.md`、`CONTRIBUTING.md` 与 `CODE_OF_CONDUCT.md`，明确支持版本与私密漏洞报告渠道、无漏洞赏金与非商业响应边界、Apache License 2.0 第 5 条贡献许可、`Signed-off-by`（Developer Certificate of Origin 1.1）原创来源声明、双平台本地验证命令及社区违规处置原则；
  - 在 `README.md` 首屏与安装命令前增设显著风险与备份提示，修正“纯本地离线”口径并保持入口页体积预算；恢复 `NOTICE` 为纯净第 4(d) 条归属声明；移除 `CITATION.cff` 摘要中绝对化的中文否认句；精确限定 `.timestamps/README.md` 时间戳证明边界，并同步对齐 `AGENTS.md` 的四级文档清单与全量单测命令。
- **GitHub 合规交互模板、全仓脚本版权头与回归测试（`.github/`、全仓 `.py`/`.sh`/`.ps1`、`tests/`）**：
  - 新增 `.github/PULL_REQUEST_TEMPLATE.md` 与 `.github/ISSUE_TEMPLATE/{config.yml,bug_report.yml,compliance_and_ip_notice.md}`，关闭公开空白 Issue，规范脱敏确认与通知人真实性声明；
  - 为仓库受管的全部 32 份 `.py`、`.sh` 与 `.ps1` 脚本补齐版权声明与 `SPDX-License-Identifier: Apache-2.0` 标识，并在 `template/claude/router/update-cc-switch-wsl.sh` 中注明第三方安装包独立来源；
  - 在 `tests/test_e2e_integration.py` 新增 `test_52_legal_governance_and_spdx_headers` 机械守卫法律治理文件完整度、`README.md` 体积上限与全仓脚本版权许可头；同时将 `tests/test_harness_offline.py` 与 `tests/test_claude_and_router_offline.py` 中的脱敏测试伪密钥字面量改为字符串拼接，避免触发推送扫描误报。

---

## [2.0.5] - 2026-11-26

修复真实跨端科研会话中暴露的三处 `status_guard.py` Python AST 静态边界误报，并为同波次并发 `agy` 无头子进程增加轻量错峰启动：

- **Python AST 目录边界误报修复（`template/user-guard/hooks/status_guard.py`、`tests/test_guards_offline.py`）**：
  - 修复 `_ast_call_arg_candidates` 对 `numpy.savez` 与 `numpy.savez_compressed` 数组字典解包（`**kwds`）的过度保守判定：当第 0 参目标路径已由无前导 `*args` 的位置实参或 `file=` 明确绑定时（如 `np.savez_compressed(DATA_DIR / "out.npz", **payload)`），不再误判为 `<DYNAMIC_UNRESOLVED>`；同时对含 `dir_fd`/`opener` 风险的 `os.*`/`open` 解包与未绑定目标保持严格拦截；
  - 在 `_eval_ast_path_candidates` 中补齐 `Path.parent` 的静态词法求值（含 `_AstTempPath` 越界退化保护，拒绝含 `..`、`.` 与 `~` 的折叠），解决 `dst.parent.mkdir(parents=True, exist_ok=True)` 对项目内静态路径的误报；
  - 在 `_iter_ast_calls_in_order` 中引入单遍符号统计与两层纯只读函数判定：对不含写/子进程/动态执行/可写回调及全局状态修改的纯数值计算函数跳过调用点重复展开，避免高频调用的大型科学计算脚本触碰 `<AST_BUDGET_LIMIT>`，同时对回调传入、类方法写入与前向引用写函数保持零绕过拦截。
- **同波次 `agy` 无头并发轻量错峰（`template/user-guard/skills/cae-harness/scripts/_harness/dispatch.py`、`tests/test_harness_offline.py`）**：
  - 在 `cmd_batch` 的 `agy` 后端线程池中新增 `1.5 s` 启动错峰节拍（`_AGY_BATCH_LAUNCH_STAGGER_SEC`，仅作用于同波次多流非 `--dry-run` 调用），避免多个 `agy` 进程毫秒级同时冷启动竞争共享状态目录导致空会话编号错误。

---

## [2.0.4] - 2026-11-26

围绕真实双端对话中暴露的钩子误判与超时损耗完成系统性机制修复，将单体 `cae_harness.py` 按职责拆分为内部子包 `_harness/`，并新增独立按需学术写作技能 `cae-writing`（零新增常驻硬钩子）：

- **会话钩子共享拆壳与安全边界加固（`hooks/_lib/shell_lex.py`、`adaptive_policy.py`、`handoff_gate.py`、`status_guard.py`、`reply_repeat_guard.py`、`fleet_profile.json`）**：
  - 将四处重复的前导命令拆壳逻辑收敛至 `shell_lex.consume_leading_wrapper` 与 `unquote_split_string_payload`，补齐 `nohup --`、`uv --directory` 与 `handoff_gate` 中 `exec` 拆解；
  - 修正 `adaptive_policy.py` 与 `fleet_profile.json` 中 Antigravity 交接默认模式为 `enforce`（保持 Codex 与 Claude Code 为 `advisory`）；
  - 修正 `status_guard.py` 复合 `<convId>/task-N` 日志定位（显式跨会话标识禁止回退当前会话并校验链接与目录 containment）、OS 沙箱动态未解析路径改在扫描器内部跳过而不短路后续越界与敏感操作检测、`_dispatch_commands` 按 POSIX 大小写敏感与 PowerShell/CMD 大小写不敏感分域并保护单引号词元、精细界定 `--help` 参数作用域；
  - 修正 `reply_repeat_guard.py` 仅对 `antigravity/brain` 与 `.system_generated` 豁免长文交付自审、`fullyIdle=False` 仅推迟 Gate C 而不屏蔽虚假测试通过或零探测否定拦截、分离 `wait:` 短等待签名与终态拦截签名、严格绑定挂起异步审查代理与任务回调，并核验 `check-grounding` 报告覆盖全部本轮写入文档且非 `--hygiene-only`。
- **`cae_harness.py` 模块化拆分与无头派工可靠性修复（`scripts/cae_harness.py`、`scripts/_harness/*.py`、`fleet_state.py`、`install.py`）**：
  - 入口脚本 `cae_harness.py` 先对目录与 `_harness/{config,catalog,engines,grounding,reconcile,read_plan,dispatch}.py` 逐一执行符号链接与重解析点校验再载入命名空间，保持全部 CLI 命令与模块接口兼容，同步纳入 `fleet_state.py` `core_sha256` 校验与 `install.py` 镜像分发；
  - 修复 `engines.py` 对 Codex `custom_tool_call("exec")` 的单遍 JS 路径追踪与混合退出码判错，收紧 `_citation_audit` 别名回退仅用于不存在路径且禁止 `..` 路径穿越，收敛 OS 只读沙箱标记至真正强制沙箱的 `codex` 后端；对 `agy` 取消无效的 `soft_timeout_ratio` 15% 预扣（将完整 `timeout` 交给主回合 `--print-timeout`，同时保留 `agy_background_turn_in_progress` 不可续接防护）；
  - 统一 `grounding.py` 归档与运行时排除目录及通用项目报错文案，新增 `--output`（原子写入且防覆盖目标或链接）与 `--hygiene-only`（禁止与 `--base-ref`/`--allow-from-file` 混用且空适用文档集显式报错）。
- **新增按需学术写作技能 `cae-writing`（`template/user-guard/skills/cae-writing/`、`README.md`、`AGENTS.md`、`template/user-guard/README.md`、`docs/architecture-and-hooks.md`）**：
  - 建立独立按需加载的 `cae-writing` 技能及 6 份分体裁参考手册（`prose-baseline.md`、`journal-zh.md`、`journal-en.md`、`monograph.md`、`formal-report.md`、`presubmission-and-rebuttal.md`），坚持项目自有规范优先、正向结构先于负向禁令、单一全景执笔与净室读者盲读分工，明确保密评审与外部模型传输伦理边界，同步四端安装分发。

---

## [2.0.3] - 2026-11-26

适配 Antigravity `v2.35.2` 与 CLI `v1.5.17` 协议及清单规范，补齐桌面 GUI 进程防卡死守卫、零进程版本探测与模型退役模式修复：

- **Antigravity 新版事件载荷、工具集与本地会话接口适配（`adaptive_policy.py`、`handoff_gate.py`、`status_guard.py`、`plugin.json`、`tests/test_e2e_integration.py`、`tests/test_lifecycle_offline.py`）**：
  - `adaptive_policy.py` 兼容读取 Antigravity 钩子载荷中的 `modelName` 字段，并在缺少独立强度字段时从后缀或括号标识自动派生推理挡位，确保按窗口与挡位动态缩放恢复与交接阈值准确生效；
  - `handoff_gate.py` 在 `drain` 与 `freeze` 收口期放行 `update_focus`、`update_steps`、`list_permissions` 与 `list_plugin_accounts` 辅助查询工具而不扣减预算，同时阻断 `ConversationService` 的会话创建与删除 RPC；
  - `status_guard.py` 将经 HTTP 客户端或内联 Python 调用本地 `ConversationService/DeleteConversation` 纳入边界确认门禁（交互态触发确认，无头子进程直接拒绝）；
  - `template/user-guard/plugin.json` 补齐官方 schema 支持的 `author`、`homepage`、`suggestedPrompts` 与 `keywords` 元数据，同步更新 `test_e2e_integration.py` 清单键白名单。
- **桌面 GUI 后台卡死根治与零进程版本读取（`install.py`、`status_guard.py`、`ccswitch_admin.py`、`tests/test_claude_and_router_offline.py`、`tests/test_guards_offline.py`）**：
  - `install.py` 新增纯文件只读的 Windows PE 版本提取（`_read_pe_file_version`）与 Debian/Ubuntu 包状态解析（`_read_dpkg_package_version`）；`_audit_cli` 探测 `cc-switch` 时优先走零进程元数据快路径，避免在 WSL2 无头环境拉起 GUI 进程等待超时；
  - `status_guard.py` 在 `PreToolUse` 新增 `_find_hanging_gui_command`，拦截非后台守护且未包裹 `timeout` 的桌面 GUI 二进制直接调用（含经 `wsl`、子 Shell、管道与命令替换的嵌套形式），防止后台命令因 GUI 忽略 `--version` 或弹窗而永久挂死；
  - 核验 CC Switch `v4.0.42` SQLite `schema 28` 列兼容性并将 `ccswitch_admin.py` 的 `TESTED_MAX_SCHEMA` 升级至 `28`。
- **模型退役目录校正与实战指南更新（`fleet_profile.json`、`docs/architecture-and-hooks.md`、`docs/workflow-guide.md`）**：
  - 修正 `agy_retiring_patterns` 正则，使 `gemini-pro-orchestrator-argon`、`claude-sonnet-4-6-*` 与 `claude-opus-4-6-*` 全部命中离线退役核查，刷新 `evaluated_at` 与 `capability_ledger.last_online_refresh_at` 至 `2026-11-26`，并补充 `Hydrogen` 四挡强度说明；
  - 更新 [docs/architecture-and-hooks.md](docs/architecture-and-hooks.md) 与 [docs/workflow-guide.md](docs/workflow-guide.md)，补记新版门禁行为及按“上下文污染度”切分长任务防过早压缩的实战准则。

---

## [2.0.2] - 2026-11-25

适配新版 Codex 钩子信任哈希机制与 Antigravity 官方模型退役目录更新，并围绕跨格式正式文档交付卫生、三端统一回合实证守卫与安装器子进程清理竞态完成系统性重构：

- **Codex `hooks.state` 信任槽位只读体检与 CLI 探测清理修复（`install.py`、`docs/architecture-and-hooks.md`、`tests/test_claude_and_router_offline.py`）**：
  - 在 `install.py --audit-upgrade` 新增 `codex.hooks_trust` 只读检查，核对 `~/.codex/config.toml` 的 `[hooks.state.*]` 受管槽位覆盖情况并脱敏报告为 `<codex>/hooks.json:<event>:<group>:<handler>`；受管槽位齐备且 `hooks.json` 无漂移时如实返回 `status: slots_recorded`（`hash_verified: false`，不臆断宿主内部哈希）；
  - 当检测到缺失槽位或 `hooks.json` 发生漂移且处于 `[hooks.state]` 启用态或非沙箱 Codex `>= 0.171.0` 时，返回 `status: untrusted_or_partial` 并在 `summary.recommended_actions` 输出 `review_codex_hook_trust`（同步更新 `hooks.json` 时打印 `/hooks` 复核提醒）；干净沙箱与旧版环境保持 `unrecorded` 不误报；
  - 修复 `_audit_cli` 探测 `cc-switch --version` 超时时未终止 POSIX 进程组导致临时目录 `cc-switch-audit-*` 偶发残留的竞态缺陷，并补充 POSIX 真实孤儿子进程回归测试。
- **Antigravity 2026-11-30 模型退役前瞻更新（`fleet_profile.json`、`tests/test_harness_offline.py`、`tests/test_claude_and_router_offline.py`）**：
  - 依据官方模型文档，将 2026-11-30 待下线的 `gemini-4-argon` 与 `gemini-3.8-flash` 纳入 `excluded_or_retiring.agy_retiring_patterns`，从 `client_catalog_rules.agy.family_priority` 移除 `argon`，并刷新 `evaluated_at` 与 `capability_ledger.last_online_refresh_at` 至 `2026-11-25`（保留原 `local_bench_verified_at` 不变）。
- **跨格式正式文档锚定与通用交付卫生（`cae_harness.py`、`README.md`、`tests/test_harness_offline.py`）**：
  - `audit_doc_grounding` 纳入 `.tex` 文档扫描与 `.lean`/`.bib` 锚点语料，`_iter_visible_doc_lines` 先剥离 `%` 注释再识别导言区与行内数学环境边界，避免注释中的 `\begin{document}` 或同行公式吞掉可见正文；
  - 在 `_audit_docs_hygiene` 新增跨 `.md`、`.tex`、`.rst` 通用的本地图件引用核查（`broken_local_media_ref`，Markdown 与 reST 严格按文档所在目录解析并兼容含括号文件名，LaTeX 跳过注释中的 `\graphicspath` 并支持自动扩展名）及多条定理或命题缺证明空壳核查（`unproved_theorem_shell`，兼容 LaTeX 自定义 `\newtheorem`、Markdown 标题/粗体/引用框与 reST 原生下划线标题）。
- **三端单次扫描回合实证守卫与交接提纲加固（`reply_repeat_guard.py`、`handoff_gate.py`、`template/user-guard/rules/AGENTS.md`、`AGENTS.md`、`docs/workflow-guide.md`、`tests/test_guards_offline.py`）**：
  - 将 `reply_repeat_guard.py` 的回合轨迹核查重构为单次扫描 `_inspect_turn_evidence` 与统一入口 `_check_turn_evidence_locked`（绑定调用用途、终态结果与单调顺序，区分 256 KiB 尾窗截断与零探测，每回合至多阻断 1 次且续跑放行），统一守卫零探测否定（补齐中文“不可用”）、局部排查全称缺口（逐句绑定范围声明、单文件 `rg` 不充当全仓检索）与长文单端整写免审（失败写入不误拦、仅采信覆盖当前写入后的成功复核，并按 `fleet_profile.json` 动态附带 `code_families`/`deep_families` 提示）；
  - 在 `handoff_gate.py` 原位对齐 `drain`/`freeze` 交接文案（补齐 Git/工作区状态、项目顶层规范与资产索引入口及分会话拆分提醒），同步整篇精炼 `R2`、`R3.6`、`R9` 及分层公开文档。

---

## [2.0.1] - 2026-11-25

围绕人类可读性、中立客观工程书面语与首页示例完整度，对全套公开文档与首页流程图完成独立审校润色与逐行校核：

- **补齐首页使用示例矩阵与流程图升级（`README.md`、`docs/assets/user-and-evolution-flow.svg`）**：
  - 在 `README.md` 补齐六类日常课题对话使用示例（局部修改、显式指定客户端或模型、大型代码库分批审阅、架构方案独立设计、核心模块编码与机械对账、本机环境排查与公开文档校核）及三类配置仓库维护模式示例（`full`、`hygiene`、`audit`），同时保持入口页精简体积；
  - 同步更新 `docs/assets/user-and-evolution-flow.svg` 至 V2.0 口径，纳入 `--doc-hygiene` 文档卫生门禁、对称否定核验与四层文档整理，清理入口页流程图中的内部键名。
- **全套公开文档中立书面语润色与术语校正（`README.md`、`template/user-guard/README.md`、`docs/workflow-guide.md`、`docs/architecture-and-hooks.md`）**：
  - 消除全套公开文档中的口语缩略、主观修饰、内部黑话与连续斜杠串（如拆解 12 段令牌脱敏斜杠串、区分“跨客户端”与“Windows 与 WSL2 对齐”、将 `--audit-upgrade` 的 `hook_protocol` 探测准确界定为按需探测）；
  - 纠正科学计算语境下“发散”“未收敛”等容易与数值迭代概念混淆的措辞，统一 `R10` 隔离环境边界与 `L2` 单元测试表述，并经 `check-grounding --target . --strict --doc-hygiene` 全仓 22 份文档零告警与全仓脱敏核验通过。

---

## [2.0.0] - 2026-11-25

面向科学计算与 CAE 工程研发的 **V2.0 架构里程碑版**：在 `V1.18.13` 四客户端通用防遗漏与防爆窗底座（`read-plan`、`cross-check`、`reconcile`）之上，系统性根治两类“单向负向约束失衡”元问题——确立四级受众文档分层架构与通用机械文档卫生门禁（`--doc-hygiene`），并补齐跨三端的对称防偷懒否定结论守卫，同时面向真实科研与工程读者整篇重写全套公开文档：

- **通用文档卫生守卫与四级受众分层（`cae_harness.py`、`.github/workflows/ci.yml`、`AGENTS.md`、`tests/test_harness_offline.py`、`tests/test_e2e_integration.py`）**：
  - 在 `cae_harness.py check-grounding` 新增零硬编码黑名单的通用 `--doc-hygiene` 检查（已接入 CI 与 `test_51`），确定性拦截引导句计数与紧邻表格或列表行数矛盾（`count_structure_mismatch`）、补丁沉积超长句与四段以上中文斜杠串（`runon_patch_sentence`、`slash_chain`）、相同长技术细则跨 ≥ 3 份文档逐字复读（`cross_doc_duplication`），以及根目录 `README.md` 超体积预算、泄漏 `_xxx` 私有符号或单段堆砌过多行内代码（`landing_size_budget`、`landing_private_symbol`、`landing_jargon_density`）；
  - 在 `AGENTS.md` 与 `R0` 确立 T0 入口页（`README.md`）、T1 实战手册（`docs/workflow-guide.md`）、T2 架构与运维参考（`docs/architecture-and-hooks.md`、`template/user-guard/README.md`）、T3 契约与日志（`AGENTS.md`、`rules/AGENTS.md`、`SKILL.md`、`CHANGELOG.md`）四级单点归属边界；重构 `test_51` 与 `test_45`，解除历史测试对 6 份文档粘贴 `S1` 销账细则及向入口 `README.md` 强插内部键名的反分层约束。
- **对称诚实披露规则与三端未实查否定结论守卫（`template/user-guard/rules/AGENTS.md`、`template/user-guard/hooks/reply_repeat_guard.py`、`tests/test_guards_offline.py`）**：
  - 补正 `R3.6`、`R4` 与 `R11` 的对称边界：明确对“未连接、不存在、查不到、不可用”等否定结论与“全部通过”同等要求实证，项目外写边界不禁止对本机已连通资源做只读诊断，公开脱敏仅约束对外或入仓输出而严禁在本机排障命令中提前遮蔽导致自我致盲，且不得以 `R11` 为由跳过用户提示已就绪渠道的本地只读核查；
  - 在 `reply_repeat_guard.py` 新增跨 Antigravity、Codex、Claude Code 三端通用的 `_check_unverified_negative_claim_locked`（复用三端轨迹统计 `_turn_tool_probe_stats`）：本回合零实质探测或探测命令全部报错退出（成功 `0` 条）却宣称“已核实未连接/不存在/不可用”时触发 1 次拦截，续跑态、至少一条实质探测成功以及诚实标明局部排查范围或仅转述规则时均不误拦。
- **全套公开文档与配图整篇重写（`README.md`、`docs/workflow-guide.md`、`docs/architecture-and-hooks.md`、`template/user-guard/README.md`、`SKILL.md`、`docs/assets/*.svg`、`CITATION.cff`）**：
  - 彻底清理入口文档中的内部行话堆砌与跨文档 4 倍复读：`README.md` 由 `30 KB` 精简至约 `13 KB`，`template/user-guard/README.md` 精简至 `2.4 KB`，拆解 `docs/workflow-guide.md`、`docs/architecture-and-hooks.md` 与 `cae-harness/SKILL.md` 的全部超长补丁句，并同步更新流程图文案与学术引用摘要；全仓 22 份文档在 `check-grounding --target . --strict --doc-hygiene` 下零告警通过。

---

## [1.18.13] - 2026-11-25

面向四客户端通用架构补齐三阶段确定性防遗漏与防爆窗机制——确定性机械对账表（`reconcile`）、读前双口径尺寸评估与保守层级分片（`read-plan`）、跨端分片盲读汇总核对（`cross-check`），并根治三项既有生命周期门禁漏洞：

- **阶段 1 · 确定性机械对账表与派单完工硬触发（`cae_harness.py`、`reply_repeat_guard.py`、`tests/test_harness_offline.py`、`tests/test_guards_offline.py`）**：
  - 新增纯离线子命令 `cae_harness.py reconcile`（支持 `--save-baseline`、`--baseline-file`、`--base-ref`、`--receipt`、`--cross-check`、`--obligations-file`、`--output-md`、`--plan-dir`），由确定性静态代码核对已更新/未更新代码与文档、Python AST 直接导入、Markdown 显式相对链接及反引号精确符号引用（高置信项入 `pending_review` 首屏 Top 10，普通词法提及仅计 `weak_mention_docs` 防扇出），并支持 `plan --obligations-file` 显式义务逐项结算；
  - `capture_reconcile_baseline` 冻结任务开工基线（有内容快照时优先起止比对，同时捕获任务窗口内已提交改动并隔离开工前已脏未改文件；缺少基线或快照未核验时如实标 `unknown`）；重负载派单完工在 `record_heavy_completion_for_stop_hook` 自动将对账表落盘至 `<plan_dir>/reconcile/<run_id>_reconcile.md`（绝不污染目标业务仓库），stdout 仅附单行 `reconciliation` 与 `chat_line` 链接；
  - Antigravity、Codex、Claude Code 三端共用的 `reply_repeat_guard.py` 依据 `heavy_completions` 中的 `reconcile_file` 统一强制核验机械对账表查看链接，零私有字段依赖，DSH 通过同一 CLI 获得同等对账能力。
- **阶段 2 · 读前双口径尺寸评估与保守层级分片（`cae_harness.py`、`tests/test_harness_offline.py`）**：
  - 新增纯离线子命令 `cae_harness.py read-plan`（支持 `--files`、`--shared-files`、`--core-files`、`--engines`、`--cross-client-mode`、`--shard-tokens`、`--max-concurrency`、`--context-used-tokens`、`--include-dirs`、`--clean-room`、`--emit-spec`、`--session-id`），同步校验保守单片 Token 预算与真实 UTF-8 带行号内联字节上限（独立核扣共享核心材料，超限自动降级为 `anchor_reference_only`）；
  - 超大单文件由 `_split_oversized_file_ranges` 按 Markdown 标题或 Python 顶层定义自动切分为带 20 行重叠的连续行段，按 AST/Markdown 依赖聚类分片并标记 `cross_shard_edges`，默认以保守总并发上限（`<= 2`）按 `risk-tiered` 或 `all-engines` 分波，输出 3 句话 `chat_brief` 与 `<plan_dir>/read_plans/<plan_id>_read_plan.md` 清单并如实披露被跳过的归档/历史目录。
- **阶段 3 · 跨端分片汇总核对与机械对账并轨（`cae_harness.py`、`tests/test_harness_offline.py`）**：
  - 新增纯离线子命令 `cae_harness.py cross-check`（支持多份 `--receipt` 与可选 `--read-plan`），确定性生成计划分母 × 执行端覆盖矩阵、全端共同盲区（`shared_blind_spots`）、失败/超时格（保留在分母绝不剔除）、多端同位并列/分歧（保留各端原文并检测 `severity_divergent` 与 `polarity_divergence_hint`，绝不把同位置冒充共识）、跨片接口联审缺口及 `r6_source_check_list` 待回源原文件精确行号清单；
  - 增强 `merge_blind_findings` 与 `cmd_audit`（输出 `cross_client_coverage`），支持通过 `reconcile --cross-check` 无缝并轨至总机械对账表。
- **四端钩子加固与既有门禁缺陷修复（`shell_lex.py`、`status_guard.py`、`reply_repeat_guard.py`、`session_context_loader.py`、`handoff_gate.py`、`tests/test_lifecycle_offline.py`）**：
  - 在 `shell_lex.py` 新增 `join_powershell_line_continuations` 并在 `status_guard.py` `_dispatch_commands` 中归一化 PowerShell 尾部反引号续行（修复多行命令误拆 `--ticket`/`--plan-dir`，且严格不吞噬 POSIX 多行反引号命令替换）；
  - 修复 `reply_repeat_guard.py` 三处绕过与碰撞：封堵含失败项却在同句同时写“全部成功”与“失败”的 `contradicted` 绕过、对共用同名裸回执文件的多次运行要求凭 `run_id`/对账表名/上级目录消歧、将 `_check_test_suite_locked` 收紧为 `2 * largest < total` 拦截全量测试失败后零复跑冒充全绿；
  - 升级 `session_context_loader.py` `_workflow_recovery_blocks` 兼容三端目录路径，压缩恢复时完整保留 R9 待批票据并有界折叠完工账单（附 `reconcile_file` 链接）与活跃 `read-plan` 指针；`handoff_gate.py` 统一放行 `reconcile`、`read-plan`、`cross-check` 诊断检查；同步更新并润色脱敏 `README.md`、`AGENTS.md`、`CITATION.cff`、`SKILL.md`、`template/user-guard/README.md`、`docs/architecture-and-hooks.md`、`docs/workflow-guide.md` 与三张 `docs/assets/*.svg` 流程图。

---

## [1.18.12] - 2026-11-24

围绕“防规则膨胀、降派工摩擦、控审查过拟合”完成常驻规则与公开文档整篇减负重写，并补齐审查阻断/建议分级、风险分层选挡与 2 轮门禁收敛：

- **常驻规则与技能文档系统减法（`AGENTS.md`、`template/user-guard/rules/AGENTS.md`、`template/user-guard/skills/cae-harness/SKILL.md`、`template/user-guard/skills/fleet-evolve/SKILL.md`）**：
  - 在 `R0` 与仓库治理边界确立“反复踩坑优先下沉为单测、类型约束或钩子守卫，已被机械检查守住的细则及时从文字规则减薄”的原则；大幅精简四份常驻与技能文档体积，同步清理与钩子源码重复的底层实现复述，降低日常上下文负担；
  - 在日常协作规程中补齐三项务实约定：零碎小修与高频交互对齐直接由主会话闭环（接口清晰的成块模块再跨端派工）、重大架构与建模路线支持无草稿盲出独立双方案防锚定，以及按风险分层的审查节奏控制。
- **审查分级、风险分层选挡与 2 轮门禁收敛（`cae_harness.py`、`fleet_profile.json`、`tests/test_harness_offline.py`）**：
  - 在 `_build_audit_prompt` 与 `_task_prompt(kind='review')` 注入审查严重度分级约束：仅将具有明确触发或复现链路的实质缺陷标为 `critical`/`high`（阻断级），细节与风格建议记为 `medium`/`low`（参考级），避免借极端假想反复打回；
  - 在 `HIGH_COMPLEXITY_CUES` 补充工程高危词（`越权`、`越界`、`安全钩子`、`权限`、`数据丢失`），并在 `select_task_tier` 中为 `role:review` 增加风险分层：常规文档与辅助脚本审查默认走 `fleet_profile.json` 中的 `recommended_tier: high`，命中物理守恒、离散算子、边界条件、并发死锁或安全权限高危词时自动升至 `max` 挡深审；
  - 将 `runtime_tunables.headless_dispatch.default_gate_max_rounds` 由 `3` 收敛至 `2`，两轮门禁仍未收敛即停下交由人工拍板，并补充离线回归单测 `test_review_severity_prompt_and_risk_tiered_effort`。
- **公开网页文档人话润色与脱敏核验（`README.md`、`docs/workflow-guide.md`、`docs/architecture-and-hooks.md`、`template/user-guard/README.md`）**：
  - 拆解四份公开文档中的超长嵌套句与重复实现细目，按工程师阅读习惯以更自然平实的书面语整篇理顺，同步反映新版协作边界、无草稿独立双方案、审查分级与 2 轮门禁机制，并完成全仓 `check-grounding --strict` 词法锚定与脱敏复核。

---

## [1.18.11] - 2026-11-24

基于 Windows 与 WSL2 双端真实重负载轨迹与回执复盘，根治跨端协议边界失配、Windows 文件句柄锁中断抢救、无头子会话钩子二次注入及大仓库全盘快照耗时等五类系统性缺陷：

- **分后端只读内联上限、未内联清单截断与大目录快快照（`fleet_profile.json`、`cae_harness.py`、`tests/test_harness_offline.py`）**：
  - 在 `runtime_tunables.headless_dispatch` 新增 `agy_inline_readonly_max_kib`（默认 `128`，规避 `agy` CLI 单条输入协议硬截断边界），保留其余后端 `inline_readonly_max_kib`（`512`），`plan` 容量评估、明细卡片与 `_inline_readonly_prompt` 统一按后端口径核算；
  - 对 `_inline_readonly_prompt` 的未内联清单增加条目与字节双上限截断及回执清单上限标记，并为 `codex` 增设单条提示字符数安全护栏（`_CODEX_MAX_PROMPT_CHARS`）防止超大型仓库触发协议层超长拒收；
  - `snapshot_files` 升级为两阶段自适应快照：中小目录维持逐字节 SHA-256 校验，超过文件数或字节数阈值的大目录自动切换元数据快快照（`stat:`），`_changes_report` 自动对齐前后快照模式避免跨阈值误报，消除数万文件目录前后全盘哈希耗时。
- **Windows `[WinError 32]` 容错、紧凑收口与超时续接降挡（`fleet_profile.json`、`cae_harness.py`）**：
  - 软超时收口改写独立输出文件 `result_wrapup.json`（不再在收口前 `unlink` 主回合 `result.json`），临时目录退出清理改用带重试退避与容错的 `_rmtree_retry`，彻底消除 Windows 子进程短暂句柄未释放导致整次运行和 `timeout_salvage` 被异常中断的问题；
  - 软超时收口提示词限定紧凑输出预算（约 `1500` tokens 以内）并将 `wrapup_max_sec` 调至 `150` 秒；新增 `followup_default_effort`（默认 `medium`）与 `followup --effort` / `--tier` 参数，续接超时回执未显式指定挡位时自动降挡防二次超时，并补齐回执顶层 `model` 字段；Windows 可写 Codex 沙箱提示补充临时目录清理边界。
- **`agy` 后台活跃回合短路、`step_update` 真实进展识别、Token 归一化与 `dsh` 独立无头会话目录（`cae_harness.py`）**：
  - 当 `agy` 主回合因 `--print-timeout` 返回且 stderr 明确报告 `with turn in progress`（后台回合未取消）时，跳过必死锁的同会话收口并标记 `wrapup_status: skipped_background_turn_active`、`timeout_salvage.resumable: false` 与 `resume_blocked_reason: agy_background_turn_in_progress`；
  - 修复 `_turn_made_model_progress` 对 `agy` 真实 `step_update`（`step_type`）与 `result` 包裹层的解包逻辑，避免累计 `result.usage` 误掩盖零进展卡死；修复 `extract_cli_token_usage` 对 `agy` `cache_read_tokens` 补入 `input_tokens`/`total_tokens` 的口径，并对 `agy` 多回合累计用量改取各字段最大值消除双倍计数；
  - `dsh` 无头会话持久化目录由 `sessions` 隔离至独立 `headless-sessions`（`_session_logs` 优先扫描新目录并兼容旧目录），消除无压缩配置与既有 `.jsonl.zstd` 压缩日志并存时的启动报错；收紧 `_citation_audit` 噪声过滤，排除裸锚点、纯日期数字、通配符花括号与无文件依据的纯扩展名片段。
- **无头子会话钩子彻底隔离与 Markdown 表格账单识别（`user_words.py`、`session_context_loader.py`、`handoff_gate.py`、`reply_repeat_guard.py`、`tests/test_lifecycle_offline.py`）**：
  - 当处于外部无头子进程（`CAE_HARNESS_DEPTH` 非空且非 `0`）时，`codex_hook_session`、`claude_hook_session`、`session_context_loader.py`、`handoff_gate.py` 与 `reply_repeat_guard.py` 入口立即跳过（即使持久化续接存在既有轨迹文件也不再注入原话回溯），同时保留 `status_guard.py` 对无头子任务越界写入的硬阻断；
  - `reply_repeat_guard.py` 新增 `_has_token_report`，精准识别 Markdown 表格账单中的 Token 列数值或无法统计说明，避免仅因表格换行误拦完工汇报且不被其他列数字误导；同步增补离线回归单测并更新常驻文档。

---

## [1.18.10] - 2026-11-23

基于真实超长双语文档批次（单流显式传入多份超大文档触发分页、压缩与无头超时）的逐行根因排查，补齐 `plan` 显式只读超窗与内联预算护栏，并修复 `agy` 无头软超时收口与进程回收链路的三处缺陷：

- **`plan` 显式只读超窗硬拦截、分片建议与内联遥测（`cae_harness.py`、`SKILL.md`、`docs/workflow-guide.md`、`docs/architecture-and-hooks.md`）**：
  - `plan` 对显式传入 `--files` 或单文件目标的只读流自动核算声明窗口占比、安全输入预算（`input_budget_tokens`）与只读内联上限（`inline_readonly_max_kib`）；当外部无头显式只读估算超出所选模型声明窗口时默认硬拦截并返回 `over_context_window` 与确定性贪心切分的 `suggested_shards`（自动选路 `role:*` 优先改切更大窗口引擎，确需仅抽查时可显式传 `--allow-over-budget` 或流字段 `allow_over_budget: true` 放行；目录级未传 `--files` 任务保持非阻断）；
  - 超出安全输入预算或内联上限时在 `<ticket_id>_card.md` 明细写入容量与内联预警及分片建议，并在 3 句话 `chat_brief` 附简洁预警标记；`_inline_readonly_prompt` 同步输出 `inline_readonly_summary`（已内联与超限未内联文件数及字节数）写入回执。
- **`agy` 带后缀模型收口降档与 `--print-timeout` 宽限协同（`cae_harness.py`）**：
  - `invoke_engine` 软超时收口由 `_wrapup_model_and_effort` 识别 `agy` 带挡位后缀模型（如 `*-high` / `*-xhigh`），自动切换至目录内同家族更低挡模型（优先 `*-low`、次选 `*-minimal` / `*-medium`）并记录 `wrapup_model` 与 `wrapup_effort`，消除此前带后缀模型收口零降档的问题；
  - `soft=True` 默认持久化模式下亦为 `agy` 外层 `proc_timeout` 保留高于 `--print-timeout` 的优雅宽限（不侵占收口最小预留时间），且 POSIX 进程树终止（`_terminate_tree`）先发 `SIGTERM` 等待最多 1.5 秒再升级 `SIGKILL`，让 `agy` 得以先完成内部超时收尾与会话刷盘。
- **`agy` 零进展卡死收口判定与 `followup` 防护（`cae_harness.py`、`tests/test_harness_offline.py`）**：
  - 当 `agy` 收口回合再次超时且无任何模型或工具推进事件（0 token，仅有 `init`、`user_input`、`system_message` 等启动提示事件）时，回执标记 `wrapup_stalled: true` 并将 `timeout_salvage.resumable` 置为 `false`（附 `resume_blocked_reason: agy_wrapup_stalled_without_model_turn`）；`cmd_followup` 启动前核验 `timeout_salvage.resumable`，遇不可续接回执直接返回 `session_not_resumable` 避免盲目空转，同时保持 Codex 等可正常续接后端原有行为不变；补齐离线回归单测覆盖上述全部机制。

---

## [1.18.9] - 2026-11-23

依据 Google Antigravity 官方最新模型文档与四端本地实测目录，校准动态配置中的 Antigravity 客户端活跃上下文窗口口径并修补网页端文档遗留引用：

- **Antigravity 活跃上下文窗口口径校准（`fleet_profile.json`）**：
  - 将 `subscription_matrix.models` 中 `gemini-4-neon`、`gemini-4-carbon`、`gemini-4-hydrogen` 的 `context_window` 由底层原生 API 口径 `1,000,000` 校准为 Antigravity 各表面（App、IDE、插件及 CLI 有头与无头模式）实际共享且不可通过配置文件手改的活跃窗口上限 `512,000`（较此前约 `256,000` 自动压缩阈值翻倍、每轮压缩频率约降 3.5 倍）；
  - 联动收敛 `cae_harness.py` 无头单分片安全输入预算至 `460,800` tokens（避免跨过 512K 压缩墙），并将 `hooks/_lib/adaptive_policy.py` 对 Antigravity 的恢复预算缩放倍数由 `1.5×` 校准至 `1.25×`（`handoff_thresholds.antigravity` 检查点次数阈值维持 `3 / 5` 不变）；同步更新评估与决策日期至 `2026-11-23`。
- **公开文档引用修复与预算口径澄清（`docs/workflow-guide.md`、`docs/architecture-and-hooks.md`、`tests/test_claude_and_router_offline.py`）**：
  - 修复 `docs/workflow-guide.md` 中仍指向 `README.md` 已移除角色表的陈旧引用，统一指向 `fleet_profile.json`；
  - 在 `docs/architecture-and-hooks.md` 的单分片安全输入预算说明中补充客户端实际活跃窗口与底层原生 API 窗口口径区分原则，并同步更新对应单测注释。

---

## [1.18.8] - 2026-11-22

基于真实多波次批处理超时与只读穿透失败样本的逐行根因排查，修复 `cae_harness.py` 五项核心缺陷并补齐 Julia 缓存快照忽略规则：

- **波次失败门控默认阻断后续只读波次（`cae_harness.py`、`SKILL.md`）**：
  - 将 `cmd_batch` 中同工作区（含父子目录关系）前序波次可写流失败后的阻断范围扩展至后续波次全部流（含只读审查流），避免前序产物未落盘时后续只读波次空转消耗配额；确需独立观察前序部分结果的只读流可通过流字段 `run_on_upstream_failure: true` 显式放行（`_resolve_plan_streams` 同步校验其布尔类型）。
- **软超时紧急收口自动降档与总超时字段校正（`cae_harness.py`、`SKILL.md`）**：
  - `invoke_engine` 在触发 `wrapup=True` 短预算只读收口时，为 `codex` 自动降至模型目录声明的最低可用非委派挡位（支持 `low` 时降至 `low`），为 `claude`/`dsh`/`agy` 降至 `low`，并记录 `wrapup_effort`，消除高推理挡位在大上下文下把 30–90 秒收口预算耗尽的问题；
  - 软超时及二次收口超时异常中将 `timeout_sec` 还原为真实总预算，同时保留 `primary_timeout_sec` 与 `wrapup_timeout_sec` 便于事后排查。
- **抢救轨迹防挤丢与 PowerShell 读文件解析补强（`cae_harness.py`）**：
  - `_session_trace` 将正式助手消息（`agent_message`/`assistant`）与短推理小标题（`reasoning`/`thinking`）分队列收集，优先保留正式回复，仅在无正式回复时回退到推理片段；
  - 补全 Windows PowerShell 读文件提取器 `_extract_shell_read_paths`，覆盖嵌套单引号转义、赋值/子表达式后的 `Get-Content` 与显式 `-LiteralPath`/`-Path` 的 `Select-String`，过滤 PowerShell 变量与管道误匹配。
- **单流显式模型保护、Windows Codex 沙箱边界提示、零改动显式标记与 `.julia` 快照忽略（`cae_harness.py`、`fleet_profile.json`、`tests/test_harness_offline.py`）**：
  - 修正 `choose_engine`：当 `--user-prompt` 仅泛指后端而未唯一锁定具体模型时，保留单流 `spec` 中已指定的同后端具体模型，不静默退回 `default`；
  - Windows AppContainer 与 WSL 互操作 `codex.exe` 在非净室首轮自动附带简短沙箱边界提示；可写 `code` 任务退出码为 0 且磁盘零改动时在回执中显式标注 `no_files_changed: true`；
  - 将 `.julia` 纳入 `snapshot_ignored_dirs`（显式声明 `.julia/...` 写入范围时自动取消忽略），消除 Julia 临时 depot 与预编译缓存触发的 `scope_violation` 误报，并补齐离线回归单测。

---

## [1.18.7] - 2026-11-22

基于 `gpt-6.2-astra` 与 `gpt-6.2-sol` 双路独立交叉复核及全历史 Git 对象扫描，完成路线 A 封板前安全加固、常驻规则瘦身与多文档失实校正：

- **本地路由远端明文 HTTP 阻断与异常日志收敛（`template/claude/router/router.py`、`tests/test_claude_and_router_offline.py`）**：
  - 在 `_validate_upstream_url`、`load_config` 与 `_forward_locked` 实施双层校验：当上游配置真实卡片密钥注入（`default_key_from_card` / `key_from_card`）时，向非回环远端主机使用明文 `http://` 一律拒绝（本地回环中继与离线回环测试继续放行）；
  - 将取卡失败与上游异常出口的日志 `err` 字段收敛为异常类型名（`type(e).__name__`），客户端 502 错误响应改为固定 ASCII 文案，消除原始异常文本泄露；同步更新 `router.py` 文件头日志范围说明并补齐离线回归单测。
- **常驻规则减负与跨文档重复及失实校正（`template/user-guard/rules/AGENTS.md`、`README.md`、`AGENTS.md`、`docs/workflow-guide.md`、`docs/architecture-and-hooks.md`）**：
  - 按职责唯一归属重写精简 `template/user-guard/rules/AGENTS.md`（移交 14 项字段释义与脚本内部实现细节至技能和架构文档，保留安装器 `## 工具与运行环境`/`R10.`/`R11.` 锚点、数值验收红线与无技能必生效纪律，大幅降低日常对话上下文占用）；
  - 校正 `process_guard.py` 跨平台自毁上限表述（Windows 仅墙钟计时器，POSIX 按条件附加 `RLIMIT_AS` 虚拟地址空间上限，均在导入与读配置后生效）；校正 `README.md`“主体代码不写死模型名称”表述并移除时期性五角色模型快照表（改指向 `fleet_profile.json`）；移除 `docs/workflow-guide.md` 本地 `plan` 示例中与技能说明冲突的 `--redact` 参数及重复的 14 项字段长表。

---

## [1.18.6] - 2026-11-22

补齐第三方工具合规边界与纯官方按量接口选型说明，并结合 GitHub 网页端逐页渲染巡检修复 Mermaid 控件遮挡、窄视口表格竖排挤压与预算公式间距：

- **补齐外部工具安全边界、切卡防丢钩子与按量接口选型说明（`README.md`）**：在安装与配置章节明确区分官方 OAuth 登录与模型厂商官方按量 API Key（严禁用外部工具读写或轮换官方 OAuth 登录凭据、轮询非公开配额接口或向反重力同步全局提示词），补充使用 `ccswitch_admin.py switch-card` 切卡保护 `~/.claude/settings.json` 五类钩子的防覆写说明、未启用客户端 `enabled: false` 选路跳过及不污染主窗口的日常协作分工心法，并同步完善英文概览。
- **修复 GitHub 网页端 Mermaid 右下角遮挡、窄视口表格首列单字竖排挤压、预算公式间距及历史字面链接（`docs/workflow-guide.md`、`docs/architecture-and-hooks.md`、`README.md`、`CHANGELOG.md`）**：将高风险模块四步协同 Mermaid 图由横向 `flowchart LR` 改为纵向 `flowchart TD`，彻底消除网页端右下角悬浮平移缩放控件对末步节点的遮挡；将三张四列表格精炼为三列布局，根除带左侧目录树的分栏视口下首列被挤压为单字竖条的问题；将预算展示公式中的 `\min\big(...\big)` 改为 `\min(W_{\text{eff}}, \space W_{\text{compact}})` 消除括号空隙与下标逗号粘连；并为历史更新日志中的字面链接语法补齐反引号包裹。

---

## [1.18.5] - 2026-11-22

补充修复架构说明文档在 GitHub 网页端的两处公式解析细节：

- **修复单分片预算公式在 GitHub 网页端的行内标识符跳过与转义符号残留（`docs/architecture-and-hooks.md`）**：拆分 `_execution_budget` 段落下标文本以避开 GitHub Markdown 公式解析器对属性同名英文词的跳过规则，并将整行展示公式改为多行独立块、移除会被行内提前转义的紧缩间距命令，确保网页端与本地渲染一致。

---

## [1.18.4] - 2026-11-22

基于 GitHub 与 Zenodo 线上页面逐页渲染核验，修复首页徽章裂图、网页端行内数学公式裸露及 SVG 架构流程图文案同步：

- **修复首页 DOI 徽章在 GitHub 图片代理下的超时裂图（`README.md`）**：将 `zenodo.org/badge/DOI/...` 慢响应图片源替换为与同排徽章一致的 `img.shields.io` 静态 DOI 徽章，保留 `10.5281/zenodo.24293507` 总概念 DOI 跳转链接不变。
- **修复 GitHub 网页端 6 处行内 LaTeX 公式未渲染（`docs/architecture-and-hooks.md`、`docs/workflow-guide.md`）**：补齐中文全角标点与行内 `$...$` 定界符之间的标准空格，消除 GitHub Markdown 解析器将紧邻全角括号与全角逗号的公式原样裸露为反斜杠文本的问题。
- **同步三张 SVG 流程图与压缩恢复说明（`docs/assets/*.svg`、`README.md`、`docs/architecture-and-hooks.md`）**：将三张 SVG 流程图中的日常确认说明统一更新为 3 句话极简确认条 `chat_brief` 与防重复刷票门禁，并理顺压缩恢复时“后台注入总览供模型核对”与“日常对话仅补展 1 次 `chat_brief`”的表述边界。

---

## [1.18.3] - 2026-11-21

基于 WSL2 重型科学计算长会话真实轨迹复盘，消除待批票据跨后台唤醒重复刷屏、Windows `codex.exe` 只读关闭内联盲读跳票与完工账单反引号误拦，并将日常对话确认展示精简为 3 句话极简确认条加本地明细文件链接：

- **日常对话 3 句话极简确认条 `chat_brief` 与后台唤醒防重复贴票（`cae_harness.py`、`reply_repeat_guard.py`、`status_guard.py`、`user_words.py`）**：
  - `cae_harness.py plan` 在保留 `<ticket_id>_card.md`（内含 4 列总览表与 14 项完整参数明细）、`compact_summary_card` 与 `compact_handoff_prompt_block` 供明细文件、压缩恢复及跨会话强制交接使用的同时，新增面向日常对话的 3 句话极简确认条 `chat_brief`（一句话目标与读写边界及各路模型挡位、可点击 `<ticket_id>_card.md` 链接、加粗确认动作提示），彻底取消日常聊天框贴表占窗；
  - `reply_repeat_guard.py` 在 `Stop` 阶段新增 `_check_repeated_pending_ticket_locked`：同一用户回合且未发生新 `CHECKPOINT` 压缩期间，若后台任务被动唤醒后再次输出同一 `PENDING` 票据的多行确认块或总览表，单次拦截并提示仅保留单行简短待办说明（跨压缩恢复、新用户提问或强制交接【新对话提示词】不受限）。
- **Windows AppContainer 及 WSL 跨子系统 `codex.exe` 只读内联前置硬校验与完工账单反引号兼容（`cae_harness.py`、`reply_repeat_guard.py`）**：
  - 新增 `_check_readonly_inline_transport`：当后端为 Windows AppContainer 或 WSL 跨子系统 `codex.exe` 且处于 `-s read-only` 只读模式（非 `followup` 续接）时，在 `plan` 出票前与 `invoke_engine` 启动前直接拒绝 `--no-inline-readonly`（状态码 `inline_readonly_required`，自动选路时自动排除该后端回退其他可用端），根治子进程读盘被沙箱 `blocked by policy` 拦截导致白跑作废重开新票的问题，并在回执记录 `inline_readonly` 实际生效布尔值；
  - 修复 `reply_repeat_guard.py` 完工账单核验正则未兼容数字与 `tokens` 之间带反引号或星号（如 `` `201,795` tokens ``）导致的误拦截重打。
- **规则、技能与全仓文档同步及离线回归用例增补（`AGENTS.md`、`rules/AGENTS.md`、`SKILL.md`、`README.md`、`docs/`、`tests/`）**：
  - 同步更新 `R3.1.1`、`R3.1.5` 与 `R9.3` 对 `chat_brief` 展示边界及后台唤醒禁重贴票的规定，新增覆盖上述四项机制的离线回归测试。

---

## [1.18.2] - 2026-11-21

结合 GitHub Windows CI 失败诊断、本机生命周期门禁实证统计与四路 Codex 高强度交叉审查（经主会话逐行原文复核），完成跨平台路径修复、门禁降噪与会话目录续租、并发状态锁加固及常驻文档润色：

- **Windows 8.3 短路径暂存对比、引文反引号跨句吞噬与续接状态修复（`cae_harness.py`、`ci.yml`、`fleet_state.py`、`ccswitch_admin.py`）**：
  - 新增 `_is_resolved_within` 统一将候选路径与基准目录同时 `resolve()` 后比对包含关系（兼容循环链接 `RuntimeError`），根治 GitHub Actions Windows Runner `RUNNER~1` 8.3 短路径导致 `_session_trace` 与 `_citation_audit` 漏记已读文件的 CI 失败；将归档目录校验改为逐级 `_is_link` 检查，避免短路径别名误报；
  - 修复 `_citation_audit` 正则缺少闭合反引号导致同行代码标记与后续中文正文被跨句吞入 `missing_files` 的缺陷；修复 `needs_stage` 持久化暂存漏记 `session_plan_dir` 及 `cmd_followup` 将空 `session_plan_dir` 解析为工作区 `.` 的越界隐患；修正 Antigravity 非软时限分支未扣减前置准备耗时的超时计算；
  - 修复 `.github/workflows/ci.yml` 中 `bash -n` 仅校验首个位置脚本的语法检查遗漏；在 `fleet_state.py` 锁内刷新仓库元数据并在 `clear --verified --readback-done` 事实锚定后复核指纹无并发漂移；在 `ccswitch_admin.py` 事务内校验目标卡片 `ANTHROPIC_BASE_URL` 与锁前探活端点一致。
- **项目外变动门禁降噪、同会话批准续租与 `--files` 轻任务精确计量（`status_guard.py`、`hooks/_lib/shell_lex.py`、`handoff_gate.py`、`user_words.py`、`reply_repeat_guard.py`、`adaptive_policy.py`）**：
  - 在 `shell_lex.py` 抽取共用 `parse_readonly_git_prefix`，消除内联 Python `subprocess` 调用只读 `git` 子命令（含 `f"HEAD:{rel}"` 动态修订）、`os.O_RDONLY`、`http`/`https` URL `.open()`、完备 `if/else` 路径赋值及工作区内 `range`/`glob`/`rglob` 有界循环的 `<DYNAMIC_UNRESOLVED>` 假阳性弹窗；
  - 支持同一命令内 PowerShell（含 `Join-Path`、`[IO.Path]::Combine` 与尾逗号清理）和 Bash 简单局部变量传播，补齐 Windows 下 Claude Code Git Bash（MSYS `/<drive>/...` 与 `/tmp/...`）路径映射及本地标准包缓存白名单；
  - 新增基于会话轨迹结算验证的同会话外部目录批准租约（`_reconcile_and_check_boundary_lease_locked`）：对已存在的非系统外部业务目录常规文件编辑及 `install.py` 全局同步，经用户首次批准并核实工具成功落地后本会话内自动续租，而新建外部永久目录、外部删除移动、外部 `git worktree`、系统或客户端全局配置文件直改及无头子任务继续保持严格拦截；
  - 对齐 `plan`、`PreToolUse` 与 `Stop` 对单路只读 `--files` 的精确文件计量（默认最多 4 个小文件免票静默执行）；修复 `handoff_gate.py` 子标题票据核验截断、`user_words.py` 按 `run_id` 精确销账防并发漏报及 `adaptive_policy.py` 精确模型 ID 优先于去后缀匹配的顺序。
- **常驻规则与公开文档一致性润色及回归测试增补（`AGENTS.md`、`rules/AGENTS.md`、`SKILL.md`、`README.md`、`docs/`、`tests/`）**：
  - 同步更新 `R4` 与 `R3.1.5` 说明，修正超时抢救与前缀缓存的绝对化表述及 `clean_room` 后端示例，新增覆盖上述全部跨平台与门禁降噪场景的离线回归测试。

---

## [1.18.1] - 2026-11-21

针对 WSL2 科学计算长会话取证暴露的伪终端分页器死锁、单回合跨多次压缩未收尾及钩子源码自省空耗，补齐三项确定性硬护栏：

- **伪终端裸分页 Git 命令拦截与 `systemd-run` 包装拆壳（`status_guard.py`）**：将 `systemd-run` 纳入多层命令包装拆壳，并在 `PreToolUse` 拦截未显式加 `--no-pager` 或 `-P`、未设置 `GIT_PAGER` 或 `PAGER` 且标准输出直接连向伪终端的裸 `git log`、`git show`、`git diff`、`git reflog`、`git shortlog`，根除 `/usr/bin/pager` 在 `TERM=dumb` 伪终端无限等待按键挂死后台任务的问题。
- **单回合连压失控与完整轨迹体积收口兜底（`handoff_gate.py`、`fleet_profile.json`）**：新增 `drain_turn_cps`、`drain_turn_steps`（单用户回合内连续跨多次 `CHECKPOINT` 且步数超限触发 `turn_runaway`）与 `drain_full_transcript_mib`（`transcript_full.jsonl` 体积超限触发 `full_transcript_bytes`）两项 `Stage-2 drain` 触发器，并将检查点步数间隔配置键统一为 `*_avg_interval_steps`。
- **通用课题会话钩子源码自省拦截（`status_guard.py`）**：在 `general_project` 模式下拦截主会话无谓读取已安装 `hooks/*.py` 逆向猜测门禁规则，直接返回单行明确收尾提示以节省上下文窗口。

---

## [1.18.0] - 2026-11-21

基于 Windows 与 WSL2 多课题真实会话轨迹的跨端实证审计，完成无头子代理持久化可续接会话与双层零丢失超时抢救、多文件输入与波次调度、钩子进程系统级资源自毁护栏、局部补测冒充全过拦截、交接未决拍板保护、压缩去噪与常驻规则精炼升级：

- **默认持久化可续接无头会话、双层零丢失超时抢救与精确输入输出信封（`cae_harness.py`、`fleet_profile.json`）**：
  - 将 `run_process` 升级为实时逐行守护管道读取并默认注入防分页与无头 MPI 非交互环境变量（`GIT_PAGER=cat`、`PAGER=cat`、`LESS=-FRX`、`GCM_INTERACTIVE=never`、`HWLOC_COMPONENTS=-gl`），在超时、取消与非零退出时保留已输出的 `partial_stdout` 与 `partial_stderr`；
  - 默认开启四端无头会话持久化（`persist_sessions_by_default=true`，新增显式 `--ephemeral` 关闭开关），记录 `provider_session_id` 并在隔离临时目录清理前归档会话轨迹至 `<plan_dir>/headless_sessions/`，新增 `cae_harness.py followup` 子命令支持按回执续接原会话执行精准追问并校验快照边界；
  - 实现双层超时恢复：第一层在长任务触及软时限（`soft_timeout_ratio`）时优先提取已完成结果或利用剩余预算发起只读续接收口（`soft_timeout_wrapup`）；第二层在硬超时下从实时流、会话日志与前后快照差分确定性提取已完成轮次 Token（`cli_partial_on_timeout`）及 `timeout_salvage`（含 `provider_session_id`、`resumable`、`actual_files_read`、`changed_files_on_disk` 与最近回复片段）；
  - 为 `task`、`plan`、`batch` 新增 `--files` 跨子目录多文件精确暂存、`--negative-scope-file` 负向边界与 `env_contract` 环境约定，前置拦截 Windows 互操作后端写入 WSL 纯 Linux 路径；新增只读回执 `citation_audit` 行号与读取轨迹核验；为 `cmd_batch` 增加 `wave` 波次顺序与同根目录不重叠 `write_scope` 安全并发；为 `_build_grounding_anchor` 增加 `grounding_max_anchor_file_mib` 大文件首尾采样与 `grounding_excluded_dirs` 工具链及归档目录排除，根治超大结果 JSON 引发的 `MemoryError`。
- **钩子进程资源自毁护栏、压缩恢复去噪与回合结束诚实性硬门禁（`hooks/_lib/process_guard.py`、`status_guard.py`、`session_context_loader.py`、`user_words.py`、`reply_repeat_guard.py`、`handoff_gate.py`、`install.py`）**：
  - 新增 `hooks/_lib/process_guard.py` 并纳入 `install.py` 分发：四个会话钩子在命令行入口按 `loop_guards.hook_safety` 设置 POSIX `RLIMIT_AS` 内存上限与 `SIGALRM` / Windows 守护计时器墙钟自毁护栏（进程内调用退出自动注销计时器），防止异常钩子进程长期驻留消耗内存；
  - 在 `user_words.py` 过滤后台异步启动提示、权限拒绝短文本与看板通知噪音，同时在压缩归档中保留 `timeout_salvage` 关键摘要；在 `status_guard.py` 将 `followup` 纳入重负载与票据校验；
  - 在 `reply_repeat_guard.py` 新增局部补测冒充全套测试通过门禁（识别 `unittest`、`pytest` 与 Julia 套件统计）及未全胜账单写成“全部成功”的防翻案门禁；在 `handoff_gate.py` 新增落盘交接稿待拍板占位符（如 `[请在此填入]`）防越俎代庖篡改门禁。
- **常驻规则与技能精炼重写及全链路回归单测（`AGENTS.md`、`rules/AGENTS.md`、`SKILL.md`、`README.md`、`docs/`、`tests/`）**：
  - 在不增加字节体积、不稀释模型注意力的前提下整篇精炼更新常驻规则、双技能、主说明与架构及实战指南，补充覆盖双层超时抢救、`followup`、波次并发、资源护栏、局部补测拦截与交接防伪的离线与端到端回归测试。

---

## [1.17.6] - 2026-11-20

完成全仓运行期与诊断日志脱敏一致性收口、批量模式润色事实锚定与验收环境隔离补齐、跨运行侧状态锁防死锁加固、CC Switch 数据库基线升级及常驻文档书面语润色：

- **运行期与诊断日志全链路脱敏对齐（`cae_harness.py`、`install.py`、`user_words.py`、`router.py`）**：
  - 修复 Python 3.13 下 `_redact_public` 对 RFC 6598 共享内网段与 `fe80::/10` 链路本地 IPv6 后半段漏脱敏的问题，并在 `<HOME>` 兜底替换中保护 Markdown 表格竖线与括号分隔边界；
  - 新增 `_split_url_trailing_punct` 保留 Markdown 链接、圆括号与引号包裹带端口 URL 的外侧闭合符，将 `user_words.py` 与 `router.py` 的 URL 凭据擦除扩展至 `ws`、`wss`、`socks4`、`socks5` 及通用协议前缀，统一补齐 PEM 私钥块、JWT、`ya29.`、`ASIA`、`xox*`、`Basic`、`Token`、`ApiKey` 以及 `id_token`、`sessionToken`、`passwd`、`passphrase`、`cookie` 与纯数字密码脱敏。
- **批量编排逻辑、状态机边界与 CC Switch 基线更新（`cae_harness.py`、`fleet_state.py`、`handoff_gate.py`、`session_context_loader.py`、`ccswitch_admin.py`）**：
  - 抽取共用 `_compute_polish_grounding_audit` 接入 `cmd_batch` 的 `polish` 流，并为 `cmd_batch` 可写流 `verify_cmd` 子进程补齐剥离 `_GIT_REPO_ENV_VARS` 与父会话环境变量及注入 `CAE_HARNESS_DEPTH=1`；
  - 在 `fleet_state.py` 的 `propose`、`record-pass1` 与 `clear` 中统一核验 `execution_side` 与仓库配置指纹对齐，避免跨运行侧或已漂移旧记录造成审批死锁；在 `handoff_gate.py` 将 `--cancel-ticket` 与 `--discover-models` 归入写状态子命令，并将 `ccswitch_admin.py` 的 `TESTED_MAX_SCHEMA` 升级至经实库列结构核验的 `27`。
- **常驻文档书面语清理与回归单测增补（`README.md`、`AGENTS.md`、`rules/AGENTS.md`、`SKILL.md`、`docs/`、`tests/`）**：
  - 清理 7 份常驻说明与规则文档正文中的连续斜杠串并同步脱敏与批量润色锚定说明，新增覆盖上述全部修复项的离线回归单测。

---

## [1.17.5] - 2026-11-20

融合 WSL2 Linux 原生 Antigravity 桌面版无进程版本体检，并结合五路跨端全仓交叉审查完成 Shell/Python AST 安全边界加固、回环路由跨域防护、配置体检零字节码写入收口、重复代码去重与常驻指南去模型名润色：

- **WSL2 Linux 原生 Antigravity 桌面版识别与无进程版本审计（`install.py`、`fleet-evolve/SKILL.md`、`ci.yml`）**：
  - 扩展 `detect_installed_apps` 与 `_probe_windows_wsl` 探测 Linux/WSL2 原生桌面端路径（含 `/usr/local/bin/antigravity`、`/usr/share/antigravity/antigravity`、`/opt/antigravity/antigravity` 及 `~/.config/Antigravity`）并严格剔除 `/mnt/` 跨盘软链；新增 `_read_desktop_app_version` 按 `product.json`（`ideVersion`）优先于 `package.json` 及 `app.asar` 二进制索引纯文件提取 `desktop_version`；
  - 统一 `install.py` 与 `ccswitch_admin.py` 对 `adaptive_policy.py` 的无缓存 `exec(compile(...))` 加载，修复未带 `-B` 运行 `--audit-upgrade` 时向仓库写入 `__pycache__` 的漏口，兼容含 UTF-8 BOM 的钩子配置文件比对，并在 CI 增补无 `-B` 零字节码写入断言。
- **钩子词法/AST 边界、长会话收口阈值标定、回环路由与编排票据状态机加固（`hooks/`、`fleet_profile.json`、`cae_harness.py`、`fleet_state.py`、`router.py`）**：
  - 校准 `handoff_thresholds.antigravity` 收口阈值（`advisory_cp_threshold=3`、`drain_cp_threshold=5`、`advisory_transcript_mib=3`、`drain_transcript_mib=5`、`advisory_thrash_min_cp=3`、`drain_thrash_min_cp=4`、`drain_media_min_cp=3`），并在 `adaptive_policy.py` 中取消对 `advisory_cp_threshold` 与 `drain_cp_threshold` 的窗口系数二次放大（保留 `transcript_mib` 按窗口缩放），解决百万窗口长会话多次 `CHECKPOINT` 压缩后仍不触发收口提醒的问题；
  - 修复 `_lib/shell_lex.py` 未识别非引号 `#` 行注释导致注释内单引号跨行吞并子句绕过门禁的问题，消除 `_INSTALLER_INVOKE_RE` 嵌套量词回溯，收窄 `_COMMIT_MSG_RE` 重定向边界，加固 `status_guard.py` 内联 Python AST 对通配导入、动态导入、`exec`/`eval`、类方法与容器下标函数、`_AstDict` 原地变更及归档落盘接口的检查，为 Claude `Grep` 证据扫描补齐花括号展开与目录遍历上限，并修正 `bash -v -c` / `-o pipefail -c` 拆壳与冻结期动态重定向目标拦截；
  - 在 `router.py` 增加回环 `Host` 校验、`Origin` / `Sec-Fetch-Site` 跨站拦截及 `//` 与 `..` 路径穿越拒绝，同步 Windows 重解析标签精确判定以避免云同步占位符误触发；在 `cae_harness.py` 补齐非 `fast` 默认选路对轻量卡片的过滤、正向单端 P0 指令在双盲 `audit` 下的同端锁定、终态票据（`CANCELLED` / `SUPERSEDED`）防静默复活、部分只读内联提示头区分与多处重复逻辑合并。
- **常驻指南去模型名重写与静态脱敏门禁加固（`docs/`、`tests/`）**：
  - 重写 `docs/workflow-guide.md` 日常无感分流与 4 类特殊口语速查表，消除时期性模型代号硬编码并纳入 `SEASONAL_MODEL_PATTERN` 静态检查，合并精简 `docs/architecture-and-hooks.md` 重复的 14 项参数长表；将 `test_e2e_integration.py` 良性主机词元改为静态受控集合以杜绝源码自豁免盲区，补齐运营商级共享内网段与 IPv6 私有地址静态脱敏扫描及全链路回归单测。

---

## [1.17.4] - 2026-11-20

沉淀认识论校准与硬验证器闭环双轴评估方法论、日常无感与模糊口语编排规范，并补齐 `native_swarm` 异构验收保护及单端受限时的同端异构双盲审查：

- **双轴正交评估准则与日常无感 / 模糊口语编排落位（`fleet-evolve/SKILL.md`、`cae-harness/SKILL.md`、`docs/workflow-guide.md`、`README.md`、`fleet_profile.json`）**：
  - 在 `fleet-evolve/SKILL.md` 与 `fleet_profile.json`（`evaluation_policy.defect_veto_priority`）确立两条正交评估轴：无确定性验证器场景下的审慎拒答校准（无工具幻觉率与拒答率拆解，决定未闭环理论总控、论文定稿与正向立论）与有硬验证器约束下的代理执行及反例挑刺吞吐（决定受控编码、并行实现与对抗挑刺）；
  - 在 `cae-harness/SKILL.md` 增补无感分流、早期探索与定纲收口分离、未闭环数理正反双流协同三条无模型名编排定式；在 `docs/workflow-guide.md` 与 `README.md` 同步公开脱敏的课题阶段选型与日常模糊口语速查矩阵。
- **`native_swarm` 异构验收保护与单端受限 `audit` 异构双盲回退（`cae_harness.py`、`fleet_profile.json`、`tests/`）**：
  - 在 `native_agent_profiles.antigravity` 新增 `swarm_verifier_model_family`（`carbon`）、`swarm_verifier_tier`（`high`）与 `swarm_verifier_kinds`（`review`、`math`）；当宿主前端模型处于非 `carbon` 系列（如成熟工程仓选用 `neon` 主控）时，`plan --channel native_swarm` 对验收与数理流自动推荐异构低幻觉 `carbon` 系列（宿主已为 `carbon` 或合成测试夹具时保持 `inherit`）；
  - 新增 `_same_backend_heterogeneous_right` 接入 `_audit_engines`（同步增强 `_extract_negated_backends` 对顿号/连词并列排除与“只用/仅用”排他口语的识别）：当其余跨端后端均未就绪、处于配额冷却或被提示词排除且未显式指定 `--right` 时，`audit` 自动配对同客户端内的 `deep_families` 与 `code_families` 组建异构双模型审查，并补充离线回归单测。

---

## [1.17.3] - 2026-11-20

结合长周期科研总控与高频编码代理的评测及实战边界，完成 Antigravity 主控与内外子代理编排专长分流优化：

- **元配置驱动的 `agy` 无头专长选模与内部 `native_swarm` 编码分流（`cae_harness.py`、`cae-harness/SKILL.md`）**：
  - 新增无模型名硬编码辅助函数 `_pick_agy_tagged_family`，在 `resolve_execution_profile` 中对 `code`/`gate` 优先匹配 `client_catalog_rules.agy.code_families`，对 `math`/`direction` 及高复杂度 `review` 优先匹配 `deep_families`（未配置或未命中时回退既有 `family_priority` 与非委派最高强度选择），修正此前深度推导与高复杂度审查仅按最高强度后缀而误选高速编码系列的问题；
  - 新增 `_native_swarm_worker_model` 并在 `_resolve_plan_streams` 及 `--approve-ticket --override-json` 中接入：当 `native_swarm` 在 `native_agent_profiles` 中配置了 `swarm_worker_model_family` 与 `swarm_worker_kinds`（`code`、`gate`）且未显式指定 `--model` 或用户模型点名时，确认单自动推荐对应高速编码模型（默认 `swarm_worker_tier`，支持挡位微调且审批无漂移），而 `review` 验收代理、`invoke_subagent` 与 `run_workflow` 保持 `inherit` 继承主控模型。
- **动态角色矩阵与内生代理档案更新（`fleet_profile.json`、`README.md`、`tests/`）**：
  - 将 `roles.orchestrator`、`native_agent_profiles.antigravity.main_model_family` 与 `client_catalog_rules.agy.family_priority` 首位更新为低幻觉 `carbon` 系列（`high`），配置 `deep_families: ["carbon"]`、`code_families: ["neon"]`，并将 `agy:@code`（自动路由 `neon` `xhigh`）提升至 `roles.code.candidates` 跨端编码第一备选；
  - 在 `native_agent_profiles.antigravity` 登记 `coding_agent_model_family`（`xhigh`）与 `swarm_worker_model_family`（`high`）及 `swarm_worker_kinds`，同步 `README.md` 五角色示例表，将 `neon` 纳入常驻文档禁硬编码检查，并新增完整外部无头与内部 `native_swarm` 审批/微调回归测试。

---

## [1.17.2] - 2026-11-20

修复运行态子代理并发计数、AST 静态审查指数膨胀、大目录全盘扫盘与多路选项卡重复注入等缺陷，并合入远端跨环境兼容修复（Windows `CC Switch` 桌面识别、WSL2 代理编码容错与 Python 3.14 深层 JSON 嵌套预检）：

- **钩子并发计数、AST 防挂死与完工账单修复（`status_guard.py`、`reply_repeat_guard.py`）**：
  - 修复 Antigravity 无 `call_id` 并发 `invoke_subagent` 计流与拒绝项排除逻辑：排除已被 `deny` 的历史调用，按当前待决批次投影计数，避免获批多路并行子代理被误拦截或单路轻任务误判超限；
  - 归并 `_merge_ast_value_sets` 中跨分支 `_AstDict` 候选消除指数膨胀，新增 `_AST_MAX_VISITED_NODES` 与 `_AST_MAX_SCAN_SEC` 硬预算护栏（`_AstScanBudgetExceeded`），杜绝内联脚本审查卡死和内存膨胀；
  - 注册 `gzip.open`、`bz2.open`、`lzma.open`、`codecs.open`、`tarfile.open` 读写判定并豁免 `Image.open`、`webbrowser.open`，消除只读压缩流误拦截；改为流式遍历 AST 使 `chdir` 追踪即时生效；
  - 修复 `reply_repeat_guard.py` 在 Antigravity 无 `call_id` 场景下的拒绝槽位对齐与 `run_workflow` 后台任务回执匹配。
- **无头编排器解析、脱敏、混合批处理与大目录扫盘优化（`cae_harness.py`、`cae-harness/SKILL.md`）**：
  - `_dsh_supports_cli_permission_flags` 增加线程锁与合理探测超时；`extract_cli_token_usage` 补齐 DSH `cacheReadTokens`、`cacheWriteTokens`、`uncachedInputTokens` 统计并校验总 Token 防重复计数；
  - 新增保守尾部闭合修补 `_repair_unclosed_json_tail`，在 `OutputParseError` 时附带脱敏 `stderr`、`raw_output_excerpt` 及 `agy` 软拒绝诊断提示；`agy` 只读模式在 Git 仓库子目录自动追加 `--add-dir`；DSH 提示追加单模型直接完成约束；
  - `_redact_public` 按额度键与局部上下文脱敏用量百分比，保护 `result` 与科学正文中的数值百分比；`cmd_batch` 支持混合通道票据（执行无头流并回报 `skipped_native_streams`），补传 `effort`、`retry_quota` 与安全防递归提示包装；
  - 优化 `collect_target_files` 与 `_target_metrics`：大目录体量估算仅读 `lstat` 元数据、遵循 `.agentignore`、支持 `max_files` 上限与同批缓存，可写流优先按具体 `write_scope` 估算，消除大算例目录反复打开文件造成的磁盘 I/O 尖峰。
- **选项卡上下文去重与跨平台恢复闭环（`cae_harness.py`、`session_context_loader.py`、`handoff_gate.py`、`user_words.py`）**：
  - 已落盘票据的 `plan` 默认输出精简 stdout（置顶 `compact_summary_card`，省略已落盘 14 项长表与 `execution_profile`，需要完整结构时加 `--full-json`）；新增 `plan --cancel-ticket`，`--approve-ticket` 自动将同会话更早且通道重叠的待决票据标为 `SUPERSEDED`；
  - 消除 `session_context_loader.py` 与 `handoff_gate.py` 在同一步骤的双重卡片注入，连续同阶段 `PreInvocation` 改为单行提醒；修复 `collapse_historical_cards` 空行双占位符并支持折叠文本与 Markdown 围栏内的 14 项表（保留代码围栏与科学表格）；补齐 `render_pending_workflow_block` 的 Windows 与 WSL 跨平台明细卡路径解析，并在 `handoff_gate.py` 兼容 `*_steps` 阈值别名。
- **跨环境安装探测与 Python 3.14 深度预检（`install.py`、`fleet_state.py`、`tests/`）**：
  - `install.py` 将 Windows `cc-switch.exe` 归入 `desktop` 列表并兼容含空格的 `Programs/CC Switch` 与 WSL `/mnt/c/Program Files` 路径，避免 `_audit_cli` 拉起桌面程序写入默认提示词；为 `_probe_windows_wsl` 补充 `errors="replace"`；
  - `fleet_state.py` 新增 `_check_json_nesting_depth` 并在 `_load_state`、`_default_ttl_seconds`、`_repo_meta` 三处 `json.loads` 前统一预检，兼容 Python 3.14 Linux 栈行为；四套离线测试文件补齐全部回归用例。

---

## [1.17.1] - 2026-11-20

完成精简 4 列总览卡与可点击 `<ticket_id>_card.md` 明细链接闭环，开展多模型全仓深度只读审计与主会话逐行复核，修复调度器、四阶段生命周期钩子、安装器、状态锁、本地分流代理与 WSL2 脚本中的全部已核实 P0/P1/P2 隐患，并全面重写同步主说明、指南、架构文档与三张 SVG 流程图：

- **精简 4 列总览卡与 `<ticket_id>_card.md` 明细链接统一机制（`cae_harness.py`、`user_words.py`、`session_context_loader.py`、`handoff_gate.py`、`status_guard.py`、`AGENTS.md`、`SKILL.md`）**：
  - 统一四端共用机制：`_save_plan` 生成带可点击 `` `[<ticket_id>_card.md](file:///...)` `` 链接的 `compact_summary_card` 与 `compact_handoff_prompt_block`，对话展示、压缩恢复与强制交接提示词默认仅呈现 4 列总览表与明细链接（校验 `_card.md` 真实落盘且非链接，仅未落盘时回退 14 项长表），彻底消除多路 14 项长表刷屏污染主上下文；
  - 新增 `find_session_pending_tickets` 覆盖多张未决票据恢复，`handoff_session_pending_tickets` 幂等同步 `HANDED_OFF` 卡片文本，`handoff_gate.py` 按单票据消耗匹配行消除多票据 `S1` 混叠，`status_guard.py` 阻断文案附带可点击明细链接。
- **调度器 `cae_harness.py` 票据安全与跨端隔离加固**：
  - 修复 `_check_ticket_execution` 可写流 `verify_cmd` 双向严格校验，拦截空字符串或 `None` 绕过；修复 `plan --resume-ticket` 在未传 `--force` 时对已批准票据的 `user_prompt` 保留、核心规格漂移拦截及内存只读刷新；将锁名空间收口为 `ticket_<id>` 消除 `plan_dir` 自锁；
  - 补齐 `_resolve_effective_tier` 长篇 `polish` 文件/Token 传递、单文件可写流 `write_scope` 自动填充、`--override-json` 换端后可用性字段同步；补齐 Claude `hooks_only` 凭据复制与 `clean_room` 跨端环境变量隔离、DSH 互操作环境透传与 `.cmd` 探测、`cmd_audit --isolation clean_room` 指令文件预过滤及 `staged_scope` 合并、`cmd_batch --isolation` 票据核验、Claude 失活本地路由拒绝、`agy` 桌面优先 `inherit` 解析及连字符敏感请求头/代理 URL 脱敏。
- **四阶段钩子与 `_lib/` 跨平台安全及 PowerShell 词法加固（`fs_safety.py`、`shell_lex.py`、`status_guard.py`、`reply_repeat_guard.py`、`handoff_gate.py`、`session_context_loader.py`、`adaptive_policy.py`）**：
  - `fs_safety.py` 对齐 Windows `st_reparse_tag` 区分符号链接/挂载点与云盘占位目录，并在 Windows `EACCES` 锁竞争时重试；`shell_lex.py` 增加 `backslash_escape=False` 适配 PowerShell 引号规则；
  - `status_guard.py` 与 `handoff_gate.py` 补齐 PowerShell `-e`..`-encodedcommand` / `-c`..`-command` 最短唯一前缀缩写与双轨反斜杠扫描，在提交信息掩码前提取命令替换，拦截 `>&/outside`、PowerShell 冒号路径参数、GNU `-t<path>`、安装器路径前缀包装、`builtins.open` 别名、内联危险模块及只读子代理构建/网络命令，并在 `reply_repeat_guard.py` 补齐 `continuationActive` 静默销账对账、负偏移 EOF 游标与大小写不敏感词边界匹配。
- **状态锁、安装器、本地分流代理、WSL 脚本与 CI 加固（`fleet_state.py`、`install.py`、`router.py`、`ccswitch_admin.py`、`launch-cc-switch-wsl.sh`、`update-cc-switch-wsl.sh`、`ci.yml`）**：
  - `fleet_state.py` 为 `clear` 新增可选 `--session-id` 解决 Pass 2 已认领锁的正常归位死锁，对齐 `st_reparse_tag` 与硬链接校验并统一 `AWAITING_USER_APPROVAL` 漂移语义；
  - `install.py` 修复 Codex 已有模型与挡位时无法补齐缺失 `model_context_window` 的早返回缺陷，修复 `audit_upgrade_status` 异常捕获与路径层级、`_probe_dsh_hook_capability` 退出码校验与 `upgrade_dsh_hook_protocol` 推荐动作、`cross_side_status` 未启动 WSL2 提示与 `readlink -f` 解析、`_select_agy_frontier_max_label` 最高代数选择、`_audit_redact` 私网 IPv6/共享内网段/代理 URL 脱敏、规则尾段扫描跳过代码围栏及无 `__pycache__` 加载 `adaptive_policy.py`；
  - `router.py` 在 `load_config` 强制回环地址监听并支持 IPv6 `::1`，收紧 `_request_target_path` 防止非 `/` 路径拼接跨主机请求伪造、拒绝上游 URL 凭据/查询/片段、拆分 `do_DELETE`、精确匹配 `/__router/health` 并规范 `Content-Length`；`ccswitch_admin.py` 单次读取 `settings.json`、将路由健康探测移出 SQLite 写锁、以 `0o600` 原子写备份、在回滚失败时保留备份，并在损坏 `settings.json` 时仍探测 `router_health`；`update-cc-switch-wsl.sh` 与 `launch-cc-switch-wsl.sh` 补齐符号链接拦截、`.deb` `0644` 权限、`dpkg-query` 失败保护、`umask 077` 日志与 `/proc/<pid>/exe` 校验；`.github/workflows/ci.yml` 补充 `errors="replace"` 与 Linux `install.sh --probe-apps` 冒烟校验。
- **全仓用户文档、三张 SVG 流程图与技能全面对齐（`README.md`、`docs/`、`template/user-guard/README.md`、`AGENTS.md`、`SKILL.md`）**：
  - 更新 `README.md` 五角色示例表（`orchestrator` 同步为 `neon` 系列）、更正 `check-grounding --strict` 跳过 `tests/` 与 Markdown 代理契约的说明，依据净室盲读意见补齐全部行话解释并修正逻辑跳步；同步重写 `docs/workflow-guide.md`、`docs/architecture-and-hooks.md`、`template/user-guard/README.md` 与三张 SVG，补全精简 4 列总览卡与明细链接、`--isolation` 四级正交隔离、`native_agent_profiles`、`swarm add` 计流、`cross_side_status` 与 DSH `hook_protocol`，移除架构文档中固化本机派生窗口数值，并同步全仓 `AGENTS.md` 与双技能细则。

---

## [1.17.0] - 2026-11-19

补齐多维正交隔离参数 `--isolation`、独立内生代理档案 `native_agent_profiles`、`swarm` 并发流数精确计费与 Windows/WSL2 双端体检，并完成四客户端 `fleet-evolve` 全面更新与本机无头实测：

- **正交隔离级别与内生代理独立建档（`cae_harness.py`、`user_words.py`、`cae-harness/SKILL.md`）**：
  - 在 `task`、`gate`、`audit`、`plan`、`batch` 及 `--spec-file` 新增 `--isolation`（`full`、`no_skills`、`hooks_only`、`clean_room`），与后端、模型、挡位、读写模式解耦并保持 `--clean-room` 兼容；为 Claude `clean_room` 补齐 `--disable-slash-commands`，对 `agy` 的 `hooks_only`/`clean_room` 及 `dsh` 当前 `soft_rules_only` 状态的 `hooks_only` 显式报错拒绝；确认单第 9 项对显式指定的非净室隔离模式追加标注并在持票执行时校验一致性；
  - 新增 `_native_agent_profile` 读取 `fleet_profile.json` 中独立的 `native_agent_profiles`，并在 `_native_plan_model` 解析 `inherit` 时优先识别 Codex `agents/*.toml` 与 Claude/Antigravity 代理前置元数据中的显式 `model`；在 `PHYSICAL_SUBSTANCE_TAGS` 补充 `neon` 以防气体组分提示误触发模型点名。
- **并发流数计费与双端安装体检加固（`status_guard.py`、`install.py`、`fleet-evolve/SKILL.md`）**：
  - 在 `status_guard.py` 新增 `_native_call_stream_weight`，对 `swarm` 的 `add` 调用按 `tasks` 列表长度或正整数 `n` 精确计入通道票据容量；
  - 在 `install.py --audit-upgrade` 保留 `dsh` 的 `hook_protocol`、`hard_hooks_supported`、`meta_update_trigger`，新增 `cross_side_status` 与 `fleet_profile.native_agent_profiles_configured`；对 `antigravity-cli/settings.json` 与 `cae_models_cache.json` 的只读探查放行同步盘临时硬链接（写入目标与符号链接仍严格拦截）；在 `fleet-evolve/SKILL.md` 补齐四端工具、双端同步、内生代理与跨端协同四维盘点规程。
- **动态能力矩阵全面更新与本机实测（`fleet_profile.json`、`tests/`）**：
  - 按 `fleet-evolve` 审定结果在 `fleet_profile.json` 新增 `native_agent_profiles`，更新 `client_catalog_rules.agy.family_priority`、`roles` 五槽位与 `subscription_matrix`（新增并启用 `gemini-4-neon`、`gpt-6.2-sol`、`gpt-6.2-astra`，保留 `gemini-4-carbon`、`gpt-6.1-sol`、`gpt-6-astra` 兼容点名，维持 `k3.1-pro[1m]` 停用），并完成四客户端轻量只读无头实测与双端 `unittest` 回归。

---

## [1.16.0] - 2026-11-17

重构共享钩子基础库 `hooks/_lib/`、实现按客户端与模型/推理强度动态自适应的压缩与交接策略、新增确认单 `<ticket_id>_card.md` 写入与历史确认单折叠（`collapse_historical_cards`），并加固 `cae_harness.py` 票据并发锁与 `fleet_state.py` 锁/序列化边界：

- **共享钩子基础库与模型/强度自适应策略（`hooks/_lib/`、`session_context_loader.py`、`handoff_gate.py`、`ccswitch_admin.py`、`install.py`）**：
  - 将跨端钩子共用的原子写、符号链接/重解析点校验与跨平台文件锁抽离至 `hooks/_lib/fs_safety.py`，将 Shell 命令词法拆解与 ANSI-C 引号解码抽离至 `hooks/_lib/shell_lex.py`，并由 `hooks/_lib/adaptive_policy.py` 基于 `fleet_profile.json` 按 `(client, model, effort)` 动态派生压缩恢复字符预算与交接阈值（`resolve_adaptive_compaction_policy`、`resolve_adaptive_handoff_policy`），同步至 `ccswitch_admin.py` 自适应路由卡片默认参数与 `install.py --audit-upgrade` 的 `adaptive_meta` 体检；
  - 拓展 `install._probe_dsh_hook_capability`，当上游 DSH 二进制开放 `--hooks` 协议时自动标记 `ready_for_fleet_evolve_dsh_hooks` 元更新触发信号。
- **确认单精简卡片与历史表格折叠（`cae_harness.py`、`user_words.py`、`fleet_profile.json`）**：
  - `_save_plan` 先原子写入 `<ticket_id>.json` 再写入完整 14 项明细文件 `<ticket_id>_card.md`（未保存票据的计划不输出 `--approve-ticket`/`--resume-ticket` 命令），`_render_plan` 同步生成精简摘要 `compact_summary_card`（缺失字段标为 `未声明`）；`user_words.collapse_historical_cards` 在压缩恢复时自动折叠历史 14 项明细表为 `[已折叠历史确认单/账单明细]`；
  - 为 `cmd_plan` 的票据读取-修改-写盘周期增加 `plan_dir` 文件锁（`_plan_dir_lock`），在 `_load_ticket` 强制校验票据与流必填键，并拒绝未经 `--force` 对 `APPROVED` 票据执行 `--mark-handed-off` 或状态降级；移除 `fleet_profile.json` 中 `peer_fallback_order.dsh` 的自指项 `"dsh"`。
- **状态锁与原子写安全加固、CI 与文档同步（`fleet_state.py`、`AGENTS.md`、`README.md`、`docs/`、`ci.yml`、`tests/`）**：
  - 修复 `fleet_state.py` 中 `_atomic_write_json` 先序列化 JSON 再创建临时文件以防异常泄漏句柄，`_state_lock` 改用 `os.open(..., O_NOFOLLOW)` 与 `(st_dev, st_ino)` 复核且仅对新建叶目录执行 `chmod(0o700)`，将 `now = int(time.time())` 移入 `_state_lock` 临界区内采样，并收窄 `_run_repo_grounding_gate` 异常捕获范围；
  - 在 `AGENTS.md` 明确三层仓库治理边界（`hooks/_lib/adaptive_policy.py` 归入 `项目主体代码层`，`项目自更新层` 仅含 `fleet_profile.json`、`fleet-evolve` 与 `install.py --audit-upgrade`），同步更新 `README.md`、`docs/`、`template/user-guard/README.md`、`cae-harness/SKILL.md`、`.github/workflows/ci.yml`（新增 `bash -n` 语法校验与干净仓库 `unittest` 回归）及 `tests/test_claude_and_router_offline.py`。

---

## [1.15.2] - 2026-11-17

修复无头回执未转义 LaTeX 公式控制符损坏、`.agentignore` 前置锚定与同工作区并发快照竞态、命令包装与 Codex 补丁写边界绕过、路由器截断请求体拦截与 WSL2 NAT 代理回退、POSIX `flock` 锁复核与 `propose` 重启锁保护，以及三端只读子代理、CI 工作流与文档对齐：

- **无头 JSON 公式转义、`.agentignore` 前置锚定、快照互斥及本地路由加固（`cae_harness.py`、`ccswitch_admin.py`、`router.py`）**：
  - 修复 `_repair_json_string_escapes` 在修复非法反斜杠时将 `\beta`、`\frac`、`\rho`、`\tau`、`\theta`、`\times`、`\nabla`、`\text{...}` 等常见 LaTeX 宏误判为合法单字符控制转义的问题，完整保留真实路径双反斜杠与换行制表转义；
  - 在可写任务快照与写范围核验前完成 `.agentignore` 规则前置锚定；在 `cmd_batch` 中按解析后的工作区根目录增加可写流与重叠目录流的快照临界区协调，覆盖 `build` 及显式授权子目录，扩展 `_scope_patterns` 与 `_scope_matches` 支持目录级 `--write-scope`（如 `src`、`src/`）及零层子目录递归通配 `/**/`，并补齐 `verify_exit_code` 与 `verify_output_tail` 验收诊断字段；
  - 修复 `cmd_plan --resume-ticket` 在刷新动态额度摘要或继承模型显示名时将已交接（`HANDED_OFF`）票据重置回 `PENDING` 的状态回退问题，补齐 `cmd_plan --approve-ticket --override-json` 非法流标识与参数自救校验（限制内部原生通道仅允许微调 `tier` 与 `timeout`）及 `_check_ticket_execution` 对 `write_scope`、`verify_cmd` 的票据一致性核验，并在 `resolve_dispatch_plan_dir` 中对齐 `USER_GUARD_STATE_DIR` 与 `PLUGIN_DATA` 优先级；
  - 为 `ccswitch_admin.py:inspect_status` 与 `cae_harness.py:_probe_router_health` 补齐本地回环地址的系统代理隔离（`ProxyHandler({})`）及 WSL2 NAT 模式下宿主机代理回退，补齐局部 `router.json` 默认路由合并与 `alias_map` 简称展开；为 `router.py` 增加截断请求体拦截、`_merge_request_headers` 多行同名非单值请求头合并（保留多条 `anthropic-beta`）、不区分大小写的 JSON `Content-Type` 识别及 `_scrub_log_value` 敏感字典键脱敏。
- **生命周期钩子包装拆壳、Codex 写边界、POSIX `flock` 复核与状态锁保护（`status_guard.py`、`handoff_gate.py`、`reply_repeat_guard.py`、`user_words.py`、`fleet_state.py`）**：
  - 补齐 `status_guard.py` 与 `handoff_gate.py` 对 `env`（含 `-i`、`-u`、`-C`、`-S`、`--split-string` 及键值前缀）、`command`、`sudo`、`nohup`、`nice` 与 `uv run` 包装器的递归剥离，收紧 Codex `apply_patch`、进程替换与动态重定向的项目外写删拦截边界，对齐软链 `TMPDIR` 下的词法路径与真实路径核验，并为 `status_guard.py` 增加按文件修改时间戳失效的 `cae_harness` 模块缓存；
  - 扩展 `handoff_gate.py:_classify_run_command` 剔除 PowerShell `2>$null` 与 CMD `2>NUL` 空设备重定向，将携带 `--output`、`--approve-ticket`、`--save-ticket`、`--mark-handed-off` 写盘参数的 `cae_harness.py` 调用归入 `mutating_other`，并补齐 `_workflow_handoff_present` 闭合代码围栏的无后缀判据；
  - 修复 `reply_repeat_guard.py:_codex_turn_reply` 跨用户回合未重置 `step` 偏移、Codex `Stop` 未调用 `codex_hook_session` 跳过子代理会话及单流省略 `S1` 时状态词子串误销账问题；
  - 为 `user_words.py` 跨进程文件锁在 POSIX `flock` 加锁后增加目标路径与打开文件描述符 inode 复核，对齐 `candidate_dispatch_plan_dirs` 防软链检查、`_scrub_lifecycle_entry` 敏感键脱敏及 `sweep_stale_lock_files` 过期锁回收；修复 `fleet_state.py` 中 `propose` 与裸 `clear` 未携带 `--force` 时覆盖未过期 `AWAITING_USER_APPROVAL` 提案、已认领 `AWAITING_MASTER_RELOAD` Pass 2 重启锁或损坏状态文件的问题。
- **三端只读子代理契约、安装体检对齐、CI 门禁与用户文档升级（`install.py`、`AGENTS.md`、`rules/AGENTS.md`、`template/*/agents/`、`README.md`、`docs/`、`ci.yml`、`tests/`）**：
  - 在 `template/codex/agents/readonly-*.toml` 中保持顶层标量键位于所有表段之前并追加 `[features]` 权限收窄（禁用 `request_permissions_tool`、`apps`、`plugins`、`memories`），对齐 `readonly-auditor.toml` 只读命令与编译算例交回主会话边界，补齐 `readonly-collaborator.toml` 计算与内存开销及文献出处条款并统一三端 `readonly-*` 行号标注示例；修正 `AGENTS.md`、`R6` 与 `docs/workflow-guide.md`，区分外部无头 `codex exec -s read-only` 独立沙箱快照硬隔离与交互式原生 `readonly-*` 继承父会话沙箱并受开发者指令及 `PreToolUse` 钩子约束的边界；
  - 统一 `install.py` 升级体检与默认模型选择对 Antigravity 目录的词边界拆分、禁用词剔除及主力优先逻辑；在 `.github/workflows/ci.yml` 中补齐 `::error::` 输出前 `%` 转义为 `%25`、`check-grounding --strict` CLI 子进程门禁、`--audit-upgrade` 零错误与推荐动作集合断言及末尾 `git status --porcelain` 判空断言；
  - 在 `tests/` 中补齐 `ACTIVE_PLUGIN_DIR` 对空值或缺失 `USER_GUARD_INSTALLED_DIR` 的安全回退，扩充宿主机客户端会话、代理、XDG 目录、模块搜索路径与 Git 仓库环境变量剥离（含 `git` 子进程环境隔离），移除 `tests/` 仓内临时目录耦合，将源码与 `.yml` 配置中的固有连字符词项及拆分词干对称纳入 `test_02` 用户名与主机名碰撞豁免，并在 `test_01`、`test_41` 与 `test_50` 中补齐 TOML 顶层键与无自相矛盾条款、单流 `S1` 销账全仓同步、双引号 `$HOME` 规范、Claude 模板、`docs/assets/*.svg` 静态版本日期与页内 `#anchor` 标题锚点校验；
  - 在 `docs/workflow-guide.md` 与 `cae-harness/SKILL.md` 中统一通过四端已安装脚本路径变量 `HARNESS` 在课题工作区根目录调用示例，同步全仓 6 处单流省略 `S1` 销账契约，在 `README.md` 补齐 `summary.recommended_actions`（含 `sync_codex_model_defaults` 与 `sync_claude_model_defaults`）排障提示，在 `docs/architecture-and-hooks.md` 补充 `router.py` 与 `ccswitch_admin.py` 双引号 `$HOME` 跨 Shell 命令示例、`fleet_state.py clear` 保护边界及按托管文件名精确清理（含三端顶层规则与 `plugin_data/user-guard` 运行态目录）的卸载说明。
---

## [1.15.1] - 2026-11-16

修复 14 列超宽横向表格窄视口挤压变形、GitHub Actions `ubuntu-latest` 与 WSL2 跨平台测试断言偏差、DSH 新版命令行无头权限补丁冲突及派工门禁目录边界问题，并由 Antigravity 完成全仓文档整篇润色、由 Codex `gpt-6-astra` 完成全仓脱敏核查：

- **确认单与文档窄视口纵向排版重构（`cae_harness.py`、`user_words.py`、`handoff_gate.py`、`reply_repeat_guard.py`、`README.md`、`docs/`、`docs/assets/*.svg`）**：
  - 将 `_render_plan`、`render_pending_workflow_block`、`README.md` 与 `docs/workflow-guide.md` 中在窄屏视口和侧栏被挤压成单字竖条的 14 列横向大表重构为 **4 列各路总览表 + 每路 3 列纵向 14 项完整参数明细表**，零省略保留全部 14 个标准字段；同时在 `test_e2e_integration.py` 新增全仓 Markdown 表格列数上限（不超过 5 列）静态回归门禁；
  - 修复 `user_words.py:render_pending_workflow_block` 在票据已存完整 `human_popup_markdown` 或 `handoff_prompt_block` 时重复拼接第二份背景与参数表的问题；更新 `handoff_gate.py:_workflow_handoff_present` 同时校验纵向 14 项参数明细表与历史 14 列横向行；将 `reply_repeat_guard.py:_render_heavy_bill` 规范为 4 列标准 Markdown 表格。
- **跨客户端无头调用与门禁边界修复（`cae_harness.py`、`status_guard.py`、`install.py`、`fleet_profile.json`）**：
  - 修复 DSH 支持 `--permission-mode` 新版 CLI（`@deepseek-ai/dsh-permission-presets`）时，临时补丁仍写入旧版 `sandbox-policy`、`approval`、`permission` 导致预设服务启动报错退出码 `1` 的真机缺陷；
  - 修复 `_extract_prompt_backend_hint` 在用户发出“用 Codex 等多工作流”等多端并列指令时误锁单端覆盖分路配置的问题，并在 `--fallback-on-quota` 配额回退中严守用户单端 P0 点名与重负载获批票据绑定边界；为 `probe` 与 `assess` 子命令补齐 `--redact`、`--output`、`--no-redact-output` 参数，补齐 `cae_harness.py` 异常出口、WSL `/mnt/<盘符>/Users/` 路径、私网 IPv6、敏感字段键值的 `--redact` 脱敏及 `router.py`、`user_words.py` 诊断日志密钥擦除；将 `inline_readonly_max_kib` 提升至 `512` 以覆盖大型源码文件的带行号内联读取；
  - 修复 `status_guard.py` 在显式传入 `--plan-dir` 时未将该目录纳入获批票据检索、以及静态分析未带 `--target` 的 `cae_harness.py task` 命令时按当前工作目录估算规模阈值的判定；统一 `install.py:_sync_global_rules` 与 `_rules_equal` 对标准 `## 工具与运行环境` 之后任意二级标题自定义尾段的识别与防漂移判等；修复 `gate` 完工账单子项状态标记与无 `.git` 归档目录测试文件枚举回退；
  - 合并前序闭环加固：完工门禁按完整词项绑定流标识与实际回执文件名并覆盖跨回合原生任务，派工门禁剥离常见命令包装器，状态锁保护有效待批提案，首次路由配置读取动态端口，卡片更新保留合法元数据。
- **Linux（`ubuntu-latest`）与 WSL2 跨平台回归及文档润色脱敏（`tests/`、`README.md`、`docs/`、`CHANGELOG.md`）**：
  - 修复 `test_claude_and_router_offline.py` 健康检查硬编码 Windows 端口 `8240`（POSIX 默认 `8241`）、Windows 应用探测缺少 `_windows_app_binaries` 隔离、WSL2 DrvFS 挂载盘 `chmod` 权限位差异及回环请求未隔离系统代理的问题；修复 `test_e2e_integration.py` POSIX 专属用例在 Codex 五钩子对齐后 `--codex-handoff-mode off` 剩余 `3` 个非交接钩子的断言；将仓库内测试临时沙箱统一迁入已忽略的 `.pytest_cache/` 目录；
  - 按**用户层**（一键安装、明确点名 P0 矩阵、日常课题角色矩阵、本仓库元自动更新独立章节）与**原理层**（常驻与动态配置分层、双阶段额度复查、共有门禁与四客户端协议适配）重构 `README.md`、`AGENTS.md`、`template/user-guard/README.md`、`docs/` 并新增 `docs/assets/user-and-evolution-flow.svg`，消除单一客户端事件视角偏差与密集术语堆砌，统一自定义尾段识别条件、`--disable-ccswitch-prompts` / `--purge-ccswitch-legacy` 说明、国家留学基金管理委员会唯一资助声明及 Apache-2.0 第 4 条 `NOTICE` 原创归属说明。

---

## [1.15.0] - 2026-11-16

本版将可用性检查、全通道派工确认、中断接力与完成回执串成统一流程，并对齐安装器、客户端能力适配和用户文档。下列记录说明实现变化，不把配置记录当成本轮服务端额度或模型性能实测。

- **双门可用性与动态额度检查**：独立 `fleet-evolve` 流程联网评估能力，并由用户批准 `subscription_matrix` 中 agent 与 LLM 的启停；`enabled: false` 项全局跳过。`cae_harness.py plan` 在弹卡前离线复查当前配置、凭据、所需路由及本机可读额度，按来源读取滚动窗口百分比和重置时间、卡片套餐或余额类型、日月限额及运行侧冷却。未知状态保持未知；`capability_ledger.last_online_refresh_at` 与 `local_bench_verified_at` 作为离线性能记录显示，在线刷新与日常派工解耦。
- **用户点名 P0 与参数补全**：通过 `--user-prompt` 保留精确标识符、模型简称、口语挡位和省额度意图，锁定用户已指定维度；`role:*` 是并列职责入口，不覆盖点名。未指定的声明窗口、非委派挡位、无头参数、只读小文件行号内联、快照和脱敏由脚本补齐。点名不可用、轻量卡片承担非 `fast` 角色或所需路由未存活时明确报错，避免静默降级。
- **全通道确认与工具前票据门禁**：内部原生子代理、工作流及外部无头子代理的多路或可写重负载统一进入确认流程。`plan` 保存背景、目标、预计后果、14 列完整矩阵、性能更新时间与选项卡，显示实际模型及 `inherit` 解析、权限范围、额度状态和回执位置。用户批准后以 `--approve-ticket` 登记，执行绑定有效 `--ticket`；`PreToolUse` 的 `status_guard.py` 检查票据，拦截裸客户端 CLI 旁路和未经确认的重负载。
- **压缩与交接中断接力**：恢复入口独立加载磁盘未决工作流，与常规原话及子代理摘要分块显示，不依赖摘要猜补计划。强制交接时，`handoff_gate.py` 的 `Stop` 检查【新对话提示词】内嵌完整工作流、矩阵、性能更新时间、选项卡和票据。`plan --resume-ticket` 读取复核旧票据但不改绑原会话，跨会话重新形成当前会话确认计划；压缩、恢复和等待超时均不构成批准。
- **重负载完工报账硬钩子**：`reply_repeat_guard.py` 在 `Stop` 检查回复是否含有成败词、Token 用量或无法统计说明及回执或日志词项，外部任务按完整词项匹配各流标识（单路 `task` 或 `gate` 默认 `S1` 可用模型名或任务状态替代）及非空回执的实际文件名，原生任务覆盖完成数量、全部流标识或互不重复的角色名之一及轨迹或日志说明；漏报且同回合尚无其他门禁阻断时单次阻断并附上磁盘账单，主会话负责逐路核对具体状态、Token 明细与汇总，未暴露整数的通道明确标为无法统计。
- **全后端行号内联与多流执行**：`--inline-readonly` 默认启用，按 `inline_readonly_max_kib` 为只读小文件附带精确行号，覆盖各外部后端。`--output` 保存结构化回执并默认脱敏；`batch` 按 `batch_max_workers_per_backend` 控制并发，只执行 `cae_harness_headless` 通道，同后端额度中止后停止其排队流。原生通道继续由对应客户端按批准计划调用。
- **DSH 双版本能力自适应**：通过 `--profile headless --help` 探测权限参数支持；新命令能力使用 `--permission-mode` 与 `--approval-policy`，不支持这些参数时使用补丁与 `DSH_PERMISSION_MODE`。保留单 JSON 输出约束、平衡对象解码、围栏剥离与 DSML 尾部清洗，不按未经核实的版本字符串硬分支。
- **Codex 五钩子对称挂载**：事件模板与安装器对齐 `SessionStart`、`PostCompact`、`UserPromptSubmit`、`PreToolUse`、`Stop`。恢复、交接、反裸调、票据与完成报账接入对应事件链；五类事件和五个共用脚本模块分别说明，避免一一对应的误解。
- **规则安装与本地分流加固**：`install.py` 使用完整标准模板更新规则，保留标准章节和 `R10.`、`R11.`；用户自定义环境尾段中的冲突编号迁移为 `L1.`、`L2.`。Claude 默认随钩子同步卡片管理脚本，可选分发本地路由。`router.py` 不再让 `force_effort` 覆盖显式 `low`、`medium` 及其他非高挡值；缺省或已有高挡继续按路由配置处理。
- **上游状态锁加固**：`fleet_state.py` 在目标仓库识别后读取默认有效期，非法参数返回结构化错误。事实锚定模块缺失、导入失败或结果结构无效时拒绝归位，并在状态锁内执行检查；带验收标记的归位默认拒绝清除有效待批提案，显式覆盖使用 `--force`。保留运行侧、仓库哈希、并发锁和重启认领校验，避免漂移状态被误判为有效批准。
- **用户文档与矢量图整篇对齐**：重写根说明、模板说明、架构说明、工作流指南及两张 SVG，补齐双入口权衡、双门可用性、完整矩阵、票据批准与恢复命令、全通道完工报账。保留国家留学基金委唯一资助声明、英文概览、Apache License 2.0 与 NOTICE 原创归属；常驻文档不嵌入插件版本或静态性能日期，统一 UTF-8 无 BOM 与 LF。

---

## [1.14.2] - 2026-11-15

在双环境真机无头连通性实测中定位并修复 WSL2 跨子系统进程树清理异常、只读镜像无后缀工程文本漏拷及 WSL2 互操作 MSIX Codex 择新缺失问题：

- **WSL2 跨子系统互操作退出码保护与 MSIX 包择新对齐（`cae_harness.py`、`install.py`、`tests/`）**：
  - 修复 `_interop_command` 在 Windows PowerShell 5.1（`$ErrorActionPreference='Stop'`）下执行 `finally` 进程树清理时，因已正常退出的子进程触发 `taskkill.exe` `2>$null` 流重定向 `NativeCommandError` 而误返退出码 `1` 的真机缺陷，改为通过 `System.Diagnostics.ProcessStartInfo` 启动清理、异步排空重定向流并在等待超时后强制终止及输出诊断；
  - 新增 WSL2 下基于原生 `reg.exe` 的零缓存写入 MSIX 应用包只读解析（支持 UTF-8 与 `ACP` 本地代码页回退严格解码），在 Windows 与 WSL2 的 Codex 探测及最终回退分支中统一排除 `%LOCALAPPDATA%\Microsoft\WindowsApps` 执行别名占位文件，同步对齐 MSIX `app/resources/codex.exe` 与桌面缓存二进制的时间戳择新；
  - 扩展 `collect_target_files` 收录 `NOTICE`、`LICENSE`、`COPYING`、`Dockerfile`、`GNUmakefile` 及 `.svg` 矢量图文件，消除 `--clean-room` 空上下文盲读与跨子系统只读镜像漏拷顶层无后缀文本文件的盲区，并补齐离线与双端真机无头回归验证。

---

## [1.14.1] - 2026-11-15

修复跨客户端无头协作选路与隔离快照校验缺陷、Windows MSIX 应用包新版 Codex CLI 探测覆盖、GitHub CommonMark 强调定界符渲染异常及脱敏单测占位符越界问题：

- **跨客户端无头编排与客户端探测修复（`cae_harness.py`、`install.py`、`rules/AGENTS.md`、`fleet-evolve/SKILL.md`）**：
  - 修复显式指定专长角色槽位（如 `codex:code`、`codex:math`、`codex:review`、`dsh:code`、`agy:@math`）并传入 `--tier low` 时被静默降级替换为 `fast` 轻量模型（如 `gpt-6-luna` 在 `--output-schema` 下跳过工具读取）的缺陷，仅在 `role:fast`／`<client>:@fast` 或未指定专长槽位时允许 `low` 挡切入轻量模型；
  - 修复 `cmd_task` 在 `--clean-room` 或跨子系统副本目录（`staged_readonly_workspace`）模式下比对原工作区 `root` 而非隔离副本目录 `stage_dir`，导致主会话并发准备文件时误报 `scope_violation` 的缺陷，改为自 `stage_dir` 快照建立起全阶段保护并在临时目录清理前执行哈希核验；同时在 `user_words.py` 中对 `CAE_HARNESS_DEPTH=1` 无头瞬态调用（`--ephemeral`／`--no-session-persistence` 无落盘轨迹）静默跳过长会话门禁告警；
  - 统一 `install.py` 与 `cae_harness.py` 在 Windows 下对 Microsoft Store／MSIX 应用包（`WindowsApps\OpenAI.Codex_*`）与 `%LOCALAPPDATA%\OpenAI\Codex\bin` 缓存目录的按时间戳择新逻辑（保留用户显式安装的 `~/.local/bin` 与 `~/.cargo/bin` 优先级），避免旧版桌面缓存二进制遮蔽新版 MSIX CLI；
  - 明确 `R3.1` 与 `fleet-evolve` 中跨客户端 `cae-harness`（`role:math`、`role:code`、`role:review`、`audit`）与同端 `readonly-*` 子代理的分工边界，防止在多端就绪环境下仅用同模型子代理替代跨模型独立审查。
- **GitHub CommonMark 粗体定界符与公开脱敏单测修复（`README.md`、`AGENTS.md`、`CHANGELOG.md`、`docs/workflow-guide.md`、`cae-harness/SKILL.md`、`tests/`）**：
  - 修复全仓 5 份 Markdown 文档中紧邻全角括号与引号的 `**...**` 违背 CommonMark 0.31.2 侧翼定界符规则（在 GitHub 裸露原样星号）的排版问题，并在 `test_e2e_integration.py` 中新增全仓 Markdown 强调定界符静态回归检查；
  - 将 `test_harness_offline.py` 中触发 `test_02` 路径扫描拦截的非白名单模拟主目录占位词统一改为受控占位符 `<user>`，在 `test_claude_and_router_offline.py` 的 `OfflineSandbox` 中补齐外部 `DSH_HOME` 与 `CAE_FLEET_PROFILE` 环境变量隔离，并新增专长槽位保模、隔离副本快照校验与 Windows MSIX 择新的离线单元测试。

---

## [1.14.0] - 2026-11-15

完成全仓运行期定量参数（`runtime_tunables`）深度收口、会话生命周期钩子静态拆壳与截断全文恢复加固、无头编排器 JSON 解析与子进程树清理增强、本地分流代理与升级审计边界修复，以及全仓文档、子代理契约与矢量图的整篇重写润色：

- **无头编排器、动态配置收口与状态锁加固（`fleet_profile.json`、`cae_harness.py`、`fleet_state.py`）**：
  - 在 `fleet_profile.json` 的 `runtime_tunables` 中统一收口 Shell 包装深度上限（`max_wrapper_depth = 4`）、过期锁清理周期（`stale_lock_cleanup_days = 7`、`stale_lock_sweep_interval_sec = 86400`）、跨子系统副本上限（`interop_stage_max_mib = 64`）、审查并发数（`audit_max_workers = 4`）、双盲共识行号容差（`consensus_line_tolerance = 8`）、`agy` 强杀宽限与目录探测超时（`15s`／`30s`）、状态锁有效期（`fleet_state_ttl_sec = 86400`）及 WSL2 路由默认端口（`wsl_port = 8241`）；
  - 重写 `_decode_output_json` 为外层代码围栏剥离、字符串内非法单反斜杠转义修复（兼容 Windows 路径与 LaTeX 公式）及 `JSONDecoder.raw_decode` 平衡对象扫描，修复正文中内嵌三重反引号代码片段或未转义反斜杠导致的 `dsh` 无头输出解析失败；
  - 补充宿主环境变量自动识别调用方客户端、Windows Job Object 子进程树绑定强杀、`--clean-room` 配额回退自动排除 `agy`、双盲 `audit` 配额回退跳过对侧已占用客户端以保持双源独立、消费 `agy_retiring_patterns` 过滤退役模型，并修复 `audit_doc_grounding` 对单行闭合围栏、行内代码 `$VAR`、尖括号占位符、中英文相邻大写缩写及互补百分比的边界判定；
  - 加固 `fleet_state.py` 对 UTF-8 BOM 的读取兼容、Windows 文件替换 `PermissionError` 短退避重试、`AWAITING_USER_APPROVAL` 阶段版本漂移校验及顶层异常结构化 JSON 输出。
- **会话生命周期钩子安全与压缩恢复加固（`user_words.py`、`session_context_loader.py`、`status_guard.py`、`handoff_gate.py`、`reply_repeat_guard.py`）**：
  - 引入稳定文件缓存键 `get_fleet_profile_cache_token`（含缺失负缓存与宿主全局插件目录路径兜底）及 `was_unpatched` 单元测试属性打桩基线保护，新增非阻塞低频清理空闲过期 `.lock` 锁文件机制；
  - 修复 Antigravity `SYSTEM_MESSAGE` 长篇子代理返回触发 `truncated_fields` 时先回查 `transcript_full.jsonl` 还原完整正文再做实质筛选的顺序，保留 `raw_body` 消除归档与内联注入的双重摘要省略，保持 Codex 跨分段全局步骤号单调递增，收紧 Claude Code 包裹性系统块剥离规则，并在内联截断切中代码块时自动补齐闭合围栏且不超字符上限；
  - 扩展 `status_guard.py` 支持 PowerShell `-EncodedCommand`／`-ec` UTF-16LE Base64 拆壳（非法编码保守拦截）、PowerShell 写删移复内置别名（`rd`、`ri`、`ni`、`ac`、`clc`、`mi`、`rni`、`cpi`，排除 `sc` 防误伤 Windows 服务查询）、GNU `cp/mv -t`／`--target-directory`（区分大小写 `-t` 与 `-T`）、`sys.executable`／`os.getcwd()`／`Path.cwd()` AST 静态求值，以及多子句命令链按滚动工作目录逐句检查重定向与内联 Python 脚本。
- **安装器、本地分流代理与卡片管理边界修复（`install.py`、`router.py`、`ccswitch_admin.py`、`launch-cc-switch-wsl.sh`、`update-cc-switch-wsl.sh`）**：
  - 修复 Windows 多版本 Codex CLI 按文件时间戳择新与 `DeepSeek Harness.exe` 探测、WSL2 互操作探测完整性标记、清理废弃 `session-*.json.lock`、私网 IPv4 `<private-ip>` 与自定义卡片 ID `<custom-card-id>` 脱敏，以及激活直连供应商卡片时不误探本地路由健康或误报 `start_cc_router`；
  - 加固 `router.py` 支持 `Transfer-Encoding: chunked` 请求体解析与体积限制、空白 `ANTHROPIC_AUTH_TOKEN` 自动回退 `ANTHROPIC_API_KEY`、上游返回 `401`／`403` 时自动失效密钥缓存、中文卡片名 ASCII 错误短语编码保护，以及 `ccswitch_admin.py` 异常回滚时自动清理孤儿备份文件；完善 WSLg 启动脚本已有实例复用与 `.deb` 更新脚本架构自适应。
- **全仓图文文档、规则与子代理模板整篇重写及回归单测扩展（`README.md`、`AGENTS.md`、`docs/`、`template/`、`tests/`）**：
  - 结合 `--clean-room` 空上下文新读者盲读反馈，按自然平实工程书面语整篇重写全仓文档、全局规则、技能说明、三端 9 个 `readonly-*` 子代理配置与两张 SVG 矢量图，通过 `check-grounding --strict` 零黑名单核验并补齐全部新增边界的离线回归单测。

---

## [1.13.0] - 2026-11-15

完成五类角色槽位与运行期定量参数（`runtime_tunables`）全动态收口、压缩后高价值子代理实质筛选、零黑名单文档事实锚定硬门禁（`check-grounding`）、通用课题项目与上游配置仓库双场景分类隔离，以及全仓图文文档校准与国家留学基金委资助致谢补充：

- **五类角色槽位对称动态选路与 `runtime_tunables` 死数字收口（`fleet_profile.json`、`user_words.py`、`session_context_loader.py`、`handoff_gate.py`、`reply_repeat_guard.py`、`status_guard.py`、`router.py`、`cae_harness.py`、`install.py`）**：
  - 统一 `orchestrator`、`math`、`code`、`review`、`fast` 五个角色槽位为全动态对称结构（均支持 `role:<slot>` 与 `<client>:@<slot>` 选路及 `recommended_tier` 读取，不将任何角色与单一客户端或模型永久绑定）；
  - 在 `fleet_profile.json` 中新增 `runtime_tunables`（支持 `CAE_FLEET_PROFILE` 离线覆盖并按文件 `mtime_ns` 缓存，同时保留单元测试属性打桩优先级），统一收口各客户端压缩恢复字符预算（`per_client`：Antigravity `7,600` 字符、Codex／Claude Code `8,000` 字符）、长会话交接阈值（`handoff_thresholds`）、空等与日志轮询阈值（`loop_guards`）、无头分片安全系数／超时／验证轮数／润色长短篇阈值及本地分流代理默认并发与缓存参数；
  - 新增压缩前子代理返回实质筛选函数 `select_recent_subagent_returns`，在候选窗口（`recent_subagent_window`）内无条件保留最新一条返回，并按实质字数阈值（`min_substantive_subagent_chars = 64`）、审查／推导角色关键词与时间先后择优保留高价值结论，防止简短状态回执挤占关键行号证据。
- **零黑名单确定性文档事实锚定门禁（`cae_harness.py`、`fleet_state.py`、`rules/AGENTS.md`）**：
  - 彻底清除前序重写阶段混入仓库规则与文档的无源码依据制造术语（`CAM`、刀轨、曲面求交等）；
  - 在 `cae_harness.py` 中新增通用零黑名单事实锚定子命令 `check-grounding`（支持 `--target`、`--root`、`--base-ref`、`--allow-from-file`、`--strict`），自动扫描目标工作区源码与配置文件构建标识符、`--flag`、数值与派生单位及中文双字词干集合，逐行拦截无依据命令行标志／文件名、陌生全大写缩写、失步容量数字与虚构领域举例；
  - 在 `cae_harness.py task --kind polish` 中以改写前原稿为基线自动输出 `grounding_audit` 核验结果，并在 `fleet_state.py clear --verified --readback-done` 终审归位前强制调用 `audit_doc_grounding` 硬门禁。
- **通用课题项目与上游配置仓库双场景分类及工作区身份硬隔离（`cae_harness.py`、`fleet_state.py`、`fleet-evolve/SKILL.md`、`README.md`）**：
  - 在 `cae_harness.py`（`probe`、`assess`、`check-grounding`）中新增 `detect_workspace_mode`（区分 `general_project` 与 `upstream_config_repo`），在 `fleet_state.py` 中对非上游仓库无 `--repo` 调用返回结构化退出码 `2`（`reason: "not_upstream_config_repo"`），并收窄 `fleet-evolve` 触发条件，确保日常课题研发说出“全量优化代码和文档”时仅在项目内闭环，绝不误触全局元更新；
  - 将 `README.md` 第四章表二重构为“通用课题与工程项目日常研发（部分功能）”与“维护本上游配置仓库（全功能：全面更新 `full` 与全量优化 `hygiene` 双闭环）”两张分类对照表。
- **图文文档全量校准、致谢补充与回归单测扩展（`README.md`、`docs/`、`docs/assets/*.svg`、`tests/`）**：
  - 整篇重写校准 `README.md`、`AGENTS.md`、`template/user-guard/rules/AGENTS.md`、两份 `SKILL.md`、`docs/*.md` 及两张 SVG 架构管线图，在 `README.md` 第六章中英文部分补充**中国国家留学基金委**（**China Scholarship Council, CSC**）目前唯一资助致谢（学号：`202506280162`，批准文号：`留金选[2025]37号`），并新增动态参数覆盖、实质子代理筛选、对称角色路由、双工作区硬拦截与 `check-grounding` 防幻觉回归单测。

---

## [1.12.0] - 2026-11-15

完成常驻规则脚本与模型评估配置两层解耦、压缩后“历轮用户原话 + 最近子代理返回摘要”三端双路有界恢复、推荐搭配表用户审批状态锁、无头调用限流与分类器故障修复，以及图文分层文档重构、窗口／配额／缓存实证校准与静态／运行期脱敏加固：

- **压缩后“历轮用户原话 + 最近 4 次已完成子代理摘要”双路有界恢复（`user_words.py`、`session_context_loader.py`、`rules/AGENTS.md`、`AGENTS.md`、`tests/`）**：
  - 扩展 Antigravity（识别 `invoke_subagent` 与子代理完成消息，单遍 $O(M)$ 回查 `transcript_full.jsonl` 补齐截断正文并记录 `logAbsoluteUri`，过滤 `sender=system`、`/task-` 命令噪声与 `BROWSER_HOST_FACTS`）、Codex（合并 `sessions/` 与 `archived_sessions/` 分段，匹配 `spawn_agent`／`wait_agent` 完成状态映射表并按 `(call_id, agent_id, content_sha256)` 去重，自动定位子代理 `rollout-*.jsonl` 路径）与 Claude Code（提取非支线 `Agent`／`Task` 工具完成回执，跳过 `async_launched` 句柄与 `is_error` 异常块并关联 `subagents/agent-<id>.jsonl`）；
  - 将子代理返回摘要严格独立于人类权威指令列表 `words`（遵守 `R8` 与 `R6`，附带首尾双端摘要与原始日志指针），未发生新压缩的普通回合保持零额外字节注入（保护服务端前缀缓存字节一致性），压缩恢复内联总预算严格限制在 `MAX_INLINE_TOTAL_CHARS = 8000`（子代理摘要区上限 `1,400` 字符、单条上限 `280` 字符），且在未调用子代理时保持归档字节完全向后兼容。
- **常驻代码与模型评估配置解耦及审批状态锁（`fleet_profile.json`、`cae_harness.py`、`fleet_state.py`、`install.py`、`ccswitch_admin.py`、`rules/AGENTS.md`、`AGENTS.md`、`SKILL.md`）**：
  - 新增机器可读配置文件 `template/user-guard/skills/cae-harness/fleet_profile.json`（支持 `CAE_FLEET_PROFILE` 环境变量覆盖测试），集中定义五类抽象角色槽位（`orchestrator`、`math`、`code`、`review`、`fast`）候选顺序、实证优缺点与隔离措施、暂缓接入平台、客户端模型目录匹配规则及供应商卡片默认参数；
  - 从常驻脚本、规则与技能说明中移除特定时期的模型名称硬编码，支持 `role:*` 与 `<client>:@<role>` 动态选路；在 `fleet_state.py` 中新增 `propose` 与 `approve` 子命令（`AWAITING_USER_APPROVAL` 状态）并将 `fleet_profile.json` 纳入 `core_sha256` 校验，固化四个必停用户拍板节点。
- **无头调用故障修复与边界代码加固（`cae_harness.py`、`handoff_gate.py`、`status_guard.py`、`reply_repeat_guard.py`、`router.py`、`ccswitch_admin.py`、`install.py`）**：
  - 扩展 `QUOTA_ERROR_RE` 与 `_parse_quota_reset` 识别 `hit your session/weekly limit`、`5-hour ... limit` 及无介词 `resets 5pm` 限流报文，修复 Claude Code JSON 错误信封（`is_error: true` 且错误信息位于 `result` 字符串字段）提取遗漏，并为 Claude Code 无头只读任务固定附加 `--permission-mode dontAsk` 以规避 `auto` 分类器限流报错；
  - 补齐 `dsh` 在 `--clean-room` 模式下对 `.env` 文件中 `DEEPSEEK_API_KEY` 的提取，修复 `audit --single --left role:fast` 未透传引擎提示导致推理挡位误选 `max` 的问题，并加强 `dsh` 单 JSON 对象输出提示约束；
  - 对齐 `handoff_gate.py` 在 `drain` 与 `freeze` 阶段对 `env -u/-C/-S`、`sudo` 带参选项及 `command -v/-V` 的 Shell 解包逻辑，统一 `status_guard.py` 在多层无头子进程（`CAE_HARNESS_DEPTH >= 1`）下的项目外写拦截行为，清理 `reply_repeat_guard.py` 未使用的冗余函数，支持 `router.py` 模型前缀不区分大小写匹配，并加固 `ccswitch_admin.py` 对损坏配置文件的容错保护。
- **图文分层文档重构、实证指标校准与静态／运行期脱敏加固（`README.md`、`docs/`、`docs/assets/*.svg`、`install.py`、`ccswitch_admin.py`、`cae_harness.py`、`tests/`）**：
  - 新增纯 ASCII 路径矢量架构图 `docs/assets/architecture-overview.svg` 与生命周期／定量验证管线图 `docs/assets/lifecycle-and-verification.svg`，配合 Mermaid 时序／流程图与 L1–L4 定量证据等级矩阵重组 `README.md`、`docs/architecture-and-hooks.md` 与 `docs/workflow-guide.md`；
  - 逐项核对 `cae_harness.py` 预算公式与本机模型目录缓存，校准单分片安全输入预算（`120,000`／`745,560`／`900,000`／`943,718` token）、出厂默认窗口／挡位与显式上限参数、客户端订阅 5 小时／周度滚动配额池与按量 API 前缀缓存计费机制，剔除未经实测的经验百分比与生造套话；
  - 彻底清除文档中的个人双机请求计数、账单用量统计与敏感措辞；同步加固 `install.py --audit-upgrade`（覆盖驼峰密钥字段、布尔开关防误替换、WSL 跨盘符主目录、`ghp_`、`AIza`、`AKIA`、`hf_`、`glpat-` 令牌、`<ccswitch>` 路径及自定义提示词／技能目录名脱敏）、`ccswitch_admin.py`（上游接口 URL 密钥参数脱敏）与 `cae_harness.py`（配额冷却详情与无头异常日志密钥脱敏），并补齐离线回归单测。

---

## [1.11.1] - 2026-11-15

新增 `cae-harness` 空上下文盲读模式（`--clean-room`），建立“空上下文新读者盲读 -> 主会话重写自然工程中文 -> 独立核对技术准确度与脱敏”三步文档校核流程，并清理 CC Switch 旧版残留项：

- **无头空上下文盲读模式（`cae_harness.py`、`tests/test_harness_offline.py`）**：在 `cae_harness.py task` 中新增只读专用的 `--clean-room` 选项（支持 `codex`、`claude`、`dsh`；对不支持剥离全局插件的 `agy` 或修改文件任务明确报错拦截）。开启后自动在系统临时目录构造仅保留必要登录凭据或 API 环境变量的隔离配置目录（`claude` 自动启用 `--bare` 与最小环境变量 `--settings`，`codex` 与 `dsh` 剥离全局 `AGENTS.md`、钩子与技能，并在只读工作区副本中排除 `AGENTS.md` 与 `CLAUDE.md`；当 `codex` 只读副本不超过 `256 KiB` 时自动附带行号文件快照以兼容 Windows 只读沙箱），提供不带历史上下文、全局规则、钩子与技能的独立审阅环境。
- **三步文档校核流程与文档结构重排（`README.md`、`docs/`、`AGENTS.md`、`rules/AGENTS.md`、`SKILL.md`、`fleet_state.py`、`tests/test_e2e_integration.py`）**：
  - 在 `R0`、`R2`、`fleet-evolve/SKILL.md` 与根目录 `AGENTS.md` 中确立三步文档编写与重构流程，并在 `fleet_state.py clear --verified --readback-done` 中记录校核状态；
  - 重排 `README.md` 章节顺序（前置单客户端快速安装步骤、统一 `--caller auto` 命令示例、补充运行概念与卸载说明），在 `docs/workflow-guide.md` 中新增二维可压缩 Euler 方程 HLLC 界面通量任务单模板与 JSON 回执字段说明，并将 `docs/architecture-and-hooks.md` 拆分为清晰的模块职责表与钩子触发条件表；
  - 在 `test_41` 中增加非 `CHANGELOG.md` 文档禁止残留静态日期戳与补丁式附注抬头的回归检查。

---

## [1.11.0] - 2026-11-15

建立非主控外部工具三级二进制接口（ABI）耦合升级检查机制，完成全仓安全与并发边界修复，并统一文档维护范围：

- **非主控工具三级升级评估与 `host.toolchain` 耦合提示（`install.py`、`fleet-evolve/SKILL.md`、`AGENTS.md`）**：按依赖耦合程度将外部工具升级划分为三级——第一级（无外部编译依赖的非当前客户端 CLI、`py.exe` 启动器、CI 工作流）、第二级（同次版本 Python 小补丁与 `wsl --update`，先检查运行中进程与算例再执行）与第三级（装有 `jax`、`jaxlib`、`scipy`、`mpi4py` 等编译扩展的系统级 Python 跨次版本升级、CUDA 跨大版本升级及 WSL 跨 LTS 发行版升级，发出明确依赖耦合警告并交由用户决定）；`install.py --audit-upgrade` 新增 `host.toolchain` 只读扫描并输出 `coupling_warnings`。
- **钩子静态分析、并发锁与本地路由边界修复（`status_guard.py`、`cae_harness.py`、`fleet_state.py`、`router.py`、`ccswitch_admin.py`、`install.py`）**：
  - `status_guard.py`：增加 Shell 嵌套解包深度上限（超过 `4` 层按需确认或拦截），剥离 `if/elif/while/until` 条件前缀，解析 `env`（含 `-C`）、`sudo`、`command`（放行 `-v/-V` 查询）与 `timeout` 包装，跨子句追踪 `cd/pushd` 工作目录变化，识别无空格紧邻重定向（`echo x>/out`、`>|`、`<>`、`&>`），支持 `py` 与 `python -Bc` 内联脚本中整数步号格式化字符串（如 `f"step_{i:04d}.vtk"`）、`pathlib.Path()` 与 `.resolve()` 静态路径求值，并在读写状态文件前检查重解析点；
  - `cae_harness.py`：补充 Windows PowerShell `finally` 子进程树清理、确保 `probe` 与 `--dry-run` 零磁盘写入、转义 WSL 跨子系统 `.cmd/.bat` 参数中的百分号、将 `.github` 纳入快照比对，并优先识别 `AGY_ERROR` 超时诊断行；
  - `fleet_state.py`：引入跨平台文件锁（`msvcrt` 与 `fcntl`）、`repo_root` 与 `core_sha256` 变更检测、`verify-pass2` 会话认领防并发冲突及损坏状态文件诊断；
  - `router.py`、`ccswitch_admin.py` 与 `install.py`：为本地分流脚本增加 `64 MiB` 请求体上限（`413`）与 `64` 路并发限制（`503`）；加固 `ccswitch_admin.py` 符号链接拦截与切卡异常时优先恢复 `settings.json`；在 `install.py` 中增加 `_rules_equal` 精确检测规则尾段差异并规范化比对 Codex `hooks.json`。
- **文档职责梳理与 `fleet-evolve hygiene` 模式补充（`README.md`、`docs/`、`AGENTS.md`、`SKILL.md`）**：统一将钩子协议与分流细节归入 `docs/architecture-and-hooks.md`，在 `README.md` 第四章参考表中补充 `fleet-evolve hygiene` 调用说明，并修正 `ccswitch_admin.py switch-card` 命令行位置参数示例。

---

## [1.10.0] - 2026-11-15

新增 `fleet-evolve` 升级整理技能与二阶段状态锁，补充第四章两张核心参考表，并修复目录 `Grep` 通配符、`DSML` 停止标记清理与升级检查脱敏问题：

- **`fleet-evolve` 技能与宿主机状态锁脚本（`template/user-guard/skills/fleet-evolve/`、`install.py`、`AGENTS.md`）**：新增支持 `full`、`audit`、`hygiene` 三种模式的技能说明 `SKILL.md` 与纯标准库状态锁脚本 `scripts/fleet_state.py`（保存在宿主机本地状态目录，记录运行侧、提交哈希、插件版本、脚本哈希、`session_id` 与 `24h` 有效期，防止主会话客户端重启后重复执行）；扩展 `install.py` 同步 `skills/` 下全部托管技能并纳入 `--audit-upgrade` 一致性检查。
- **用户自理前提划分与参考对照表整理（`README.md`、`docs/`、`rules/AGENTS.md`）**：区分用户自行准备的基础前提（网络环境、客户端安装、官方账号登录与 API Key）与本仓库自动同步的规则、钩子、子代理及技能；在 `README.md` 第四章整理客户端配置参考表与日常需求调用对照表。
- **钩子通配符、停止标记与审计脱敏修复（`status_guard.py`、`cae_harness.py`、`install.py`、`ccswitch_admin.py`）**：修复 `status_guard.py` 在 Claude Code 目录 `Grep` 传入复杂 glob（如 `**.py`、`{a,b}`、`!exclude`）时触发 `Path.rglob` `ValueError` 及遍历 `.git` 目录的问题；修复 `cae_harness.py` 在 `dsh` 无头模式下模型输出尾随 `</｜｜DSML｜｜...>` 标记导致的 JSON 解析失败；在 `install.py` 中排除 Antigravity 默认选模里的退役第三方模型、隔离沙箱审计对宿主机 `cc-switch.db` 的读取、脱敏自定义供应商卡片名称，并补齐 `ccswitch_admin.py` 卡片上下文窗口检查。

---

## [1.9.1] - 2026-11-15

完善 CC Switch 旧版提示词与技能停用归档、升级检查误报修复及 WSL2 跨子系统无头调用预检：

- **CC Switch 旧版提示词与技能停用清理（`ccswitch_admin.py`、`install.py`、`R11`）**：明确 CC Switch 仅用于管理供应商配置卡片，停用其内置提示词（`prompts`）与技能（`skills`）同步功能；`inspect_status`、`verify_alignment` 与 `install.py --audit-upgrade` 增加 `skills` 表启用状态及 `~/.cc-switch/skills` 目录残留检查，`--disable-ccswitch-prompts` 同步停用旧提示词与旧技能开关，并新增 `ccswitch_admin.py retire-legacy --purge` 与 `install.py --purge-ccswitch-legacy` 在线备份归档清理命令。
- **升级检查误报修正与 WSL2 Fake-IP 直连预检（`install.py`、`cae_harness.py`）**：修正 `audit_upgrade_status` 在 Antigravity 已选用最新主力模型时因目录仍含待下线旧模型产生的误报，以及 WSL2 复用 Windows Codex CLI 时的模型目录刷新误报；`cae_harness.py` 新增 WSL2 直连卡片解析命中宿主机透明代理 Fake-IP 地址段（`198.18.0.0/15`）且未配置代理时的预检报错提示。

---

## [1.9.0] - 2026-11-15

统一仓库名称与 Apache 2.0 `NOTICE` 署名声明，并将 Antigravity（`agy`）、Codex（`codex`）、Claude Code（`claude`／`cc`）与 DeepSeek Harness（`dsh`）整合为四客户端对等部署与后台调用体系：

- **支持 DeepSeek Harness 安装与配置检查（`install.py`、`status_guard.py`）**：新增 `--app dsh`、`--dsh-home` 部署模式及 `--audit-upgrade` 一致性检查，自动识别 `~/.dsh` 并同步 `R0–R11` 全局规则（保留末尾自定义 `## 工具与...` 段落）与托管技能目录，同时补齐 `~/.claude/skills/` 同步。
- **`cae-harness` 四客户端对等调用与运行前预检（`cae_harness.py`）**：在 `agy` 与 `codex` 基础上接入 `claude`（别名 `cc`）与 `dsh`（通过临时 `--patch` 激活官方登录态或 `DEEPSEEK_API_KEY`）；支持按中英文提示词识别目标客户端并排除编译环境变量（如 `CC=gcc`）与否定句误匹配；调用前校验模型凭据、本地路由 `/__router/health` 状态及供应商卡片密钥，支持在 `--fallback-on-quota` 且工作区未改动时自动切换至其他就绪客户端。
- **仓库标识更新与六模式沙箱测试（`NOTICE`、`LICENSE`、`plugin.json`、`.github/workflows/ci.yml`、`tests/`）**：统一仓库标识为 `Antigravity_Codex_ClaudeCode_DeepSeekHarness`，新增根目录 `NOTICE` 文件，并在跨平台 CI 与离线测试中覆盖六种 `--app` 安装模式（`codex`、`antigravity`、`claude`、`dsh`、`both`、`all`）。

---

## [1.8.0] - 2026-11-14

新增 Claude Code 与 CC Switch 配置同步、本地模型分流脚本 `router.py` 以及零写入 `--audit-upgrade` 检查功能：

- **扩展 Claude Code 全局规则、只读子代理与生命周期钩子（`template/user-guard/`、`template/claude/`、`install.py`）**：新增 `--app claude` 与 `--app all` 安装模式，同步 `~/.claude/CLAUDE.md`（保留末尾自定义段落）与三个只读子代理，并将原话恢复、项目外写操作拦截、防重复等待回复及长会话交接四个钩子适配 `--client claude` 事件协议。
- **新增本地模型分流服务与供应商卡片管理脚本（`template/claude/router/`）**：提供纯标准库 HTTP 分流脚本 `router.py`（支持按模型前缀转发主对话与子代理请求、WSL2 宿主机代理探测及 60 秒卡片密钥只读缓存）、卡片管理命令行 `ccswitch_admin.py`（支持 SQLite 在线备份、卡片初始化、保留钩子配置安全切卡及停用旧提示词）以及 WSLg 启动与 `.deb` 升级辅助脚本。
- **新增 `--audit-upgrade` 只读检查器（`install.py`、`.github/workflows/ci.yml`、`tests/`）**：Windows 应用包探测改用标准库 `winreg` 只读查询，支持零磁盘写入检查各客户端版本、SQLite 表结构、钩子配置与模型窗口参数一致性。

---

## [1.7.5] - 2026-11-14

规范纯 ASCII 文档路径、补充英文概览与跨平台 GitHub Actions 自动回归测试：

- **文档文件名纯 ASCII 规范化（`docs/workflow-guide.md`、`docs/architecture-and-hooks.md`、`README.md`、`template/user-guard/README.md`）**：将 `docs/` 下文档重命名为小写 ASCII 短横线文件名，消除跨平台 Git 路径八进制转义与 URL 编码问题，并更新全仓相对链接。
- **补充英文说明与许可证边界（`README.md`）**：在根 `README.md` 补充 `English Overview`，说明支持的客户端范围、Python 3.11+ 标准库运行环境以及内置简体中文规则模板的适用范围。
- **统一单一版本号与行尾换行符规范（`template/user-guard/plugin.json`、`template/user-guard/README.md`、`install.ps1`、`.gitattributes`）**：移除子目录文档中的重复版本号，以 `plugin.json` 作为唯一版本来源；保持 `install.ps1` 为 PowerShell 5.1 所需的 UTF-8 BOM + `CRLF` 编码，其余文本与脚本统一使用 UTF-8 无 BOM + `LF`。
- **新增跨平台 CI 工作流与 Windows `8.3` 短路径兼容修复（`.github/workflows/ci.yml`、`install.py`、`status_guard.py`、`tests/`）**：新增覆盖 `ubuntu-latest` 与 `windows-latest`（Python `3.11` 与 `3.13`）的回归测试工作流；修复 Windows 临时目录以 NTFS `8.3` 短路径（如 `RUNNER~1`）传入时的路径边界判断与托管钩子去重问题。

---

## [1.7.4] - 2026-11-14

精简常驻全局规则篇幅，统一 `Python 3.11+` 标准库基线并移除未使用的旧版本兼容代码：

- **精简常驻全局规则并补充反过度工程要求（`template/user-guard/rules/AGENTS.md`、`AGENTS.md`、`readonly-*` 子代理）**：删去常驻规则中与技能说明重复的命令行参数罗列；在 `R3.3` 明确不为未要求的老旧版本、外围平台或假想场景编写冗余兼容分支；在 `R3.6` 明确仅针对目标环境如实标注“未验证”项；并将原生 Shell、UTF-8 编码与公开仓库脱敏要求并入 `R4`。
- **统一 `Python 3.11+` 标准库实现（`install.py`、`install.ps1`、`install.sh`、`cae_harness.py`、`status_guard.py`）**：直接使用标准库 `tomllib`、`ast.Match` 与原生 ISO 时间戳解析，删除针对 `Python 3.9/3.10` 的手写 TOML 回退解析器与 AST 兼容垫片，聚焦 Windows 与 WSL2／Linux 环境。
- **Codex 钩子启动参数升级对齐（`install.py`）**：升级已有 `session_context_loader.py` 托管钩子时自动将旧版 `-I -B` 参数补齐为 `-X utf8 -I -B`，保持重复执行幂等。

---

## [1.7.3] - 2026-11-14

补充 AST 静态路径检查覆盖范围、长会话交接子壳分组解析与编排器验证标记：

- **阶段收尾代码测试与文档脱敏分工（`R3.1.4`、`AGENTS.md`）**：明确版本收尾前同步完成全仓回归测试、死代码清理、文档润色与脱敏核查。
- **完善内联脚本关键字与解包参数路径检查（`status_guard.py`）**：补齐 `Path.rename/replace`、`os.remove/unlink/mkdir/makedirs/rmdir/removedirs/rename/replace`、`shutil.copy*/move/rmtree`、`np.save*`、`open(file=..., mode=...)` 及 `run_workflow` 中 `agent(**kwargs)` 的路径静态检查。
- **加固长会话子壳分组拦截与压缩恢复游标（`handoff_gate.py`、`session_context_loader.py`、`user_words.py`、`reply_repeat_guard.py`）**：支持拆分引号外的 `( ... )` 子壳命令以拦截交接期 `(git push ...)` 绕过；修复 Codex 压缩事件游标重置、空状态文件自愈、Windows 文件锁显式释放及大体积交接文件尾行逆向读取。
- **强制校验非空验证命令与特殊文件跳过保护（`cae_harness.py`）**：拦截空字符串 `--verify-cmd`，在回执中显式输出 `verification_executed` 布尔字段；合并文件快照 `lstat` 调用并跳过 FIFO、socket 等特殊文件防止阻塞。
- **安装脚本流透传与目录联接区分（`install.py`、`install.ps1`）**：`install.ps1` 改用标准流直接继承与原生参数转义；`install.py` 区分云同步目录重解析点与目录联接，并在升级时自动清理废弃空目录。

---

## [1.7.2] - 2026-11-14

适配 Antigravity 桌面端 `v2.32.0` 与 CLI `v1.5.8`，新增 `run_workflow` 静态路径检查与 `agy` 超时诊断识别：

- **明确前后端协作分工**：主会话负责需求梳理、文献检索与逐行复核，复杂公式推导、核心求解器编码与带验证命令的闭环测试交由后台无头工作流执行。
- **只读子代理配置兼容桌面端与 CLI**：移除子代理配置中会导致桌面端隐藏代理的 `hidden: true` 字段，保留 `subagent: true`、`mainAgent: true` 与 `[read_file, search_web, send_message, finish]` 工具列表。
- **将 `run_workflow` 与文件修改工具纳入 `R4` 边界检查（`status_guard.py`）**：补齐多类文件修改工具名与路径参数识别，将 `view_file` 纳入未变化日志重复读取拦截，并在 `run_workflow` 启动前静态检查外层 `Cwd`、`ScriptPath` 脚本与内联 `Script` 中的写路径。
- **增强内联 Python 路径静态追踪与冻结期 Git 分支写保护（`status_guard.py`、`handoff_gate.py`、`reply_repeat_guard.py`）**：按执行顺序追踪变量赋值、海象表达式、序列解包、分支合并与 `os.chdir`；在 `freeze` 阶段对 `git branch` 仅放行纯查询参数，并在 `reply_repeat_guard.py` 中同时兼容 `continuationActive` 与 `continuation_active` 续跑字段。
- **完善 `agy` CLI 超时判定与插件清单严格校验（`cae_harness.py`、`plugin.json`、`tests/`）**：识别 `agy --print-timeout` 退出码 `3` 与 `AGY_ERROR` 超时行，过滤正常业务正文后再做限流分类以防误判；补齐 `plugin.json` 的 `$schema`、`license` 与 `assets/logo.svg`，通过 `agy plugin validate --strict` 校验并新增全文件编码与脱敏扫描测试。

---

## [1.7.1] - 2026-11-14

- **默认启用单模型最高推理挡位与按需节省额度**：`cae-harness` 在推导、编码、审查与验证闭环任务中默认选用单模型非委派最高推理挡位（跳过会自动派生多层子代理的 `ultra` 挡），仅在用户明确要求节省额度时调低挡位。
- **安装器与钩子路径校验加固**：完善跨平台符号链接与目录联接检查、Codex `hooks.json` 升级合并逻辑及状态文件锁超时保护。

---

## [1.7.0] - 2026-11-14

- **配额冷却记录与 `--fallback-on-quota` 自动切换**：被调用客户端返回配额耗尽时按运行侧（`windows` 或 `posix`）记录冷却截止时间；开启 `--fallback-on-quota` 且工作区文件尚未改动时，自动切换至已就绪的备用客户端继续执行。
- **原生 `inherit` 子代理与后台选模解耦**：移除 Antigravity 只读子代理中的固定模型字段，使其默认跟随主会话模型，与 `cae-harness` 后台独立选模互不干扰。

---

## [1.6.1] - 2026-11-14

- **长会话分段交接钩子（`handoff_gate.py`）**：新增 `normal -> advisory -> drain -> freeze` 状态机，配合 `PreInvocation`、`PreToolUse` 与 `Stop` 事件引导整理交接摘要并检查 `<!-- GOAL_CANCELLED -->` 结束标记。
- **跨平台安装入口与 Zotero MCP 合并支持**：完善 `install.py`、`install.ps1`、`install.sh` 三个入口及 `mcp_config.json` 非破坏性合并。

---

## [1.5.0] - 2026-11-13

- **初始化 `user-guard` 插件与 `cae-harness` 编排脚本**：建立 `R0–R11` 常驻工程规则、会话原话增量归档与压缩恢复注入（`session_context_loader.py`）、`R4` 项目目录写边界与重复读日志拦截（`status_guard.py`）、防重复等待回复拦截（`reply_repeat_guard.py`）、三个只读子代理配置及离线回归测试集。
