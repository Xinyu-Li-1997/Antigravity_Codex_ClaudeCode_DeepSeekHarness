---
name: cae-harness
description: >
  按动态配置组织本机对等客户端的有界推导、隔离编码验收、只读审查与文档润色，
  提供真包化无头调度、工作树隔离、跨工作区参考文件暂存、持久化续接及离线核验。
---

# cae-harness 使用规程

执行入口 `scripts/cae_harness.py` 为仅依赖 Python 3.11+ 标准库的真 Python 包门面（经物理路径加载 `_harness/` 13 个子模块，零 `exec()`，底层安全原语共享 `uguard_core.py`），统一调度本机已就绪的 Codex、Antigravity（`agy`）、Claude Code（`claude` 或 `cc`）与 DeepSeek Harness（`dsh`）。外部跨端派工统一以隔离无头子进程运行（不提供外部有头模式），主会话保留用户自选模型与推理强度。`check-grounding`、`read-plan`、`cross-check` 与 `reconcile` 均为纯离线确定性工具，不调用模型。

## 先定边界，再选入口

零碎小修、审查微调与高频交互对齐直接由主会话完成。同端规划、检索与宿主原生编排（如 Antigravity 的 `/teamwork`、`/boost`、`/swarm`、`/plan`、`/grill-me`、`run_workflow`，Codex 的 `/review` 与 `spawn_agent`，Claude Code 的 `Agent` 与 `--worktree`）直接使用宿主原生能力，免外置票据。需要**跨模型独立盲审、长链数理推导、受 `--write-scope` 与 `--verify-cmd` 约束的隔离工作树编码验收，或大仓库分片跨端核对**时，经本技能核实可用端后派发。三端同端 `readonly-*` 代理用于原文摘录、多文件读取、行号初筛与同端辅助论证，不替代跨端独立审查；DSH 无标准子代理与生命周期钩子，复杂盲审经本技能跨端发起。涉及新增算例、加密网格或扩大参数域时，先列出与现行测试矩阵及已取消方向的差集，新增项单列获批后再执行。

用户点名与角色槽位并列。用户指定客户端、模型、推理挡位、隔离级别或省额度意图时，按 P0 最高优先级锁定并通过 `--user-prompt` 传入原话，角色推荐不得覆盖点名。选路支持 `role:orchestrator`、`role:math`、`role:code`、`role:review`、`role:fast` 及 `<client>:@<role>`、`<client>:default`、`<client>:<model>`。自动选路阶段按 `--isolation` 过滤不兼容后端；显式点名不可用、不兼容隔离模式、轻量卡片冒充非 `fast` 角色、WSL 纯 Linux 可写路径走 Windows 互操作、Windows `codex.exe` 只读关闭内联或所需本地路由失活时明确报错，不静默降级。

| 工作性质 | 命令入口 | 角色与限制 |
| --- | --- | --- |
| 技术方向与总体推演 | `task --kind direction` | 用 `--engine role:orchestrator`，只读输出路线与依据。 |
| 数理推导 | `task --kind math` | 用 `--engine role:math`，核对定义、公式、离散格式与成立条件。 |
| 隔离代码实现 | `task --kind code` | 用 `--engine role:code`，须声明 `--write-scope`，在隔离工作树中修改并原子回写。 |
| 隔离实现与强制验收 | `gate` | 用 `--worker role:code`，提供 `--write-scope` 与非空 `--verify-cmd`，验收后补做快照越界复核再原子回写。 |
| 独立审查 | `task --kind review` 或 `audit` | 前者用 `--engine role:review`；后者用 `--left`、`--right` 指定双源，`--single` 为单源，均支持 `--clean-room`。 |
| 批处理编排 | `batch` | 按 `wave` 升序执行 `cae_harness_headless` 多流，支持 `--clean-room`、`kind=gate` 多轮返修与 `delivery_outcome` 归约。 |
| 文字润色 | `task --kind polish` | 可用 `--engine role:review`；只读返回改写稿与 `grounding_audit`，不改源码。 |
| 按回执增量追问 | `followup --receipt <文件>` | 续接原无头会话 `provider_session_id`，自动继承原 `kind`、`file_line_ranges`、`planned_files`、`ref_files` 与隔离边界。 |
| 读前尺寸评估与分片 | `read-plan --target <目录>` | 离线按安全预算与内联字节双维度评估体积，切分超大文件连续行段并输出保守波次与可选 `--emit-spec`。 |
| 跨端分片汇总核对 | `cross-check --receipt <回执>` | 离线核对计划分母覆盖矩阵、共同盲区、多端分歧、跨片边与 R6 待回源行号清单。 |
| 确定性变更核对 | `reconcile --target <目录>` | 离线核对已改与未改文件、强显式依赖、行段并集与客户端义务结算，消费批次 `delivery_outcome` 并输出变更核对表。 |
| 省额度快检 | 按实际工作选择 `--kind` | 用 `--engine role:fast`；不存在 `--kind fast`。 |
| 观察已启动的任务 | `status`、`trace`、`wait` | 各命令接受 `--run-id`。轨迹用 `--stream` 选流，`--offset` 接收前页字节游标。等待支持 `--mode any` 和 `--mode all`。 |
| 核对当前宿主的人工硬锁 | `human-locks` | 默认仅查看。总控核对新策略后可传 `--sync-generation` 更新本会话观察记录。 |

五个槽位的候选、声明窗口与推荐挡位读取 [fleet_profile.json](fleet_profile.json)（叠加不进 Git 且同步保留的同级 `fleet_profile.local.json`），默认跳过自动委派 `ultra`。常规协作按五条原则编排：

1. **常规编码与异构验收**：成块编码与 `gate` 门禁走 `role:code`（Antigravity 内部 `native_swarm` 用 `swarm_worker_model_family`），审查与正向推导走跨端或审慎槽位；主会话用高吞吐编码系列统筹时，后台验收流自动切至低幻觉审慎系列。
2. **重大方案无倾向独立双出**：面对重大架构、物理建模或软件结构抉择，优先用 `batch` 或 `--isolation clean_room` 仅传入用户原话与必要背景（不附主控草稿与倾向）独立盲出双方案，再由主会话逐条核验整合交用户决定。
3. **无单测推导正反双流**：缺乏现成单元测试时，编排“审慎模型正向推导 + 高算力模型对照初稿排查反例与奇点边界”双流。单端自动异构双路 `audit` 当前适用于具备 `deep_families` 与 `code_families` 双系列的 `agy` 后端，其余单端双审需显式指定双模型或跨端组合。
4. **审查分级、风险分层挡位与轮次收敛**：审查发现区分阻断级（`critical` 或 `high` 且写清触发或复现链路的实质缺陷）与建议级（`medium` 或 `low` 仅作参考，不借极端假想反复退回）；`role:review` 常规任务按配置挡位运行，命中物理守恒、离散算子、边界条件、并发死锁或权限越界等关键词时自动升至 `max` 挡；门禁按 `default_gate_max_rounds` 封顶，超限交用户裁定。
5. **方向争议按需净室两步盲审**：仅在架构或路线存在实质分歧时按需启用，不挂入日常常驻流程。首步经兼容后端以 `--isolation clean_room` 仅传入用户原话、原始问题与外生约束盲推最小原语与反例；次步再回仓库核验现行接口约定、守恒基线与调用方，汇总转述保留审查但书与限定条件。

## 持久化会话、参考文件、隔离工作树与超时抢救

外部无头调用由脚本机械执行声明窗口补全、防分页环境注入、分后端只读内联、工作树隔离、自适应快照与脱敏：

- **精确输入信封与跨工作区参考文件（`--ref-files` / `ref_files`）**：用 `--files <相对路径>`（流字段 `files`）声明工作区内必读文件，用 `--negative-scope-file`（`negative_scope_files`）声明禁止越界范围。需要读取 `--target` 之外的只读规范、论文或附录时，在 `task`、`audit`、`gate`、`plan`、`batch` 或 `followup` 中传入 `--ref-files <绝对路径>`（流字段 `ref_files`）。脚本启动前校验目标为常规文件且路径链无符号链接或重解析点，安全镜像至 `.cae_ref_inputs/` 供只读引用并接入 `citation_audit`，结束时仅删除本次新建镜像与空目录而不触发 `scope_violation`。提示词提及未声明外域路径时在 `undeclared_ref_paths` 与 `preflight_diagnostics` 告警；单条流显式写 `"ref_files": []` 不继承全局 `--ref-files`。超声明窗口默认报 `over_context_window` 并给出 `suggested_shards`（确需抽查时显式传 `--allow-over-budget`）；非内联只读输入超出工具分页读取块数或字节预算时，标记 `exceeds_tool_read_budget` 并附分片建议。
- **隔离工作树与交付回写**：先核对实际执行目录和 `isolated_worktree`。隔离流按写范围和验收结果决定是否在仓库锁内回写，冲突、超时和权限收紧均可能使 `isolated_worktree_committed` 为假。`gate` 验收未通过但写范围干净且含修改时，可读差异保存至 `<plan_dir>/salvage/<run_id>_<stream_id>.patch` 并记入 `salvaged_patch_file`（单文件无读权限时跳过并记入 `salvage_skipped_unreadable`）。返修轮若验收报错源于写范围外的既有基线文件，工作流可按实证返回 `blocked`（`insufficient_write_scope`）；连续两轮无新改动且同因失败时自动止损并标记 `verify_stalled_identical_failure`。有回滚错误时保留宿主残留路径或未核实标记，通过验收的轮次与实际交付分别记账。
- **默认持久化与 `followup` 续接**：按 `persist_sessions_by_default` 默认持久化（`--ephemeral` 关闭）。未传 `--plan-dir` 时按调用端隔离落盘：Codex 落 `~/.codex/hooks/state/dispatch_plans`，Claude 落 `~/.claude/hooks/state/dispatch_plans`，DSH 落 `~/.dsh/state/dispatch_plans`，Antigravity 落插件数据目录。执行 `followup --receipt <回执.json> [--stream <流号>] [--effort <挡位>] --task "<追问>"` 时自动恢复原 `kind`（`audit` 恢复 `AUDIT_JSON_SCHEMA` 与审计角色）、`file_line_ranges`、`planned_files` 与 `ref_files`。续接超时回执未指定挡位时按 `followup_default_effort` 降挡；原回执标 `resumable: false` 时阻断并提示分片重开。
- **超时收口与增量用量**：可恢复的持久化只读会话遇到纯思考空交付时，可在剩余预算内追加一次紧凑收口。回执区分 `thinking_only_wrapup`、`soft_timeout_wrapup` 和 `timeout_completed_output_salvaged`。若 Antigravity 报告后台回合仍在进行，保留超时状态并阻断同会话重入。可写门禁按首轮、返修轮分别记账，缺少可核实的增量用量时保留未知。

## 两道可用性检查与跨端确认单

在任务正文独立一行声明 `必需输入: 相对路径`、`必须修改: 相对路径` 或 `必需环境变量: 名称`，带空格的路径用引号括起。执行器复核 `missing_premise` 或 `insufficient_write_scope` 的举证，不能证实的声明返回 `invalid_output`。已核实的 `blocked` 计入未成功流，明细见回执的 `blockage`。原有四字段成功回执继续有效。

第一道门由上游 `fleet-evolve` 联网评估并经用户审定 `subscription_matrix`（`enabled: false` 全局跳过）。第二道门由 `plan` 纯离线复查本机程序、凭据、路由健康与可读额度，读取 `capability_ledger`、Codex 滚动记录及有效期内 `cae_usage_cache.json` 且不主动联网。需要刷新 Antigravity 实时余量时，在 `probe`、`assess` 或 `plan` 显式加 `--refresh-usage`。高占用窗口在 `quota_warning` 中提前提示分流，遇 `quota_exhausted` 立即停试并记录冷却，仅显式加 `--fallback-on-quota` 且工作区零改动时按配置回退。

轻任务按 `runtime_tunables.dispatch_confirmation` 静默执行（单路只读带 `--files` 时按声明文件数计量）。外部无头重负载（`cae_harness_headless`）须先经 `plan` 落盘 `<ticket_id>.json` 与 `<ticket_id>_card.md`（原生通道按宿主能力校验：`native_swarm` 与 `native_workflow` 仅限 Antigravity，`native_subagent` 支持 AGY、Codex、Claude，DSH 不支持标准原生子代理通道）。明细文件含 4 列总览表与 14 项字段，披露生效隔离级别、架构边界及多路跨端同族模型独立性提醒。日常对话仅展示 3 句话 `chat_brief` 与明细链接（本地交互勿传 `--redact` 以保留可点击链接）。

获批后以 `plan --approve-ticket` 登记，其中 `--override-json` 对外部无头仅可微调 `engine`、`tier` 或 `timeout`，对原生通道仅可微调 `tier` 或 `timeout`（禁止微调 `engine`）；规划阶段可选 `--obligations-file` 附带显式义务清单随票据落盘。路线变更导致票据确已失效时，经用户授权并核实票据号与当前终态后，可用 `plan --cancel-ticket <票据标识>` 取消为 `CANCELLED`（已批准须加 `--force`，强制冻结阶段拒绝此类变更）。执行绑定 `--ticket` 时还会校验 `--write-scope`（须为获批范围子集）与 `--verify-cmd` 一致性。`batch` 按整数 `wave` 升序运行 `cae_harness_headless` 多流，支持显式 `depends_on` 声明更早波次依赖，且 `kind=gate` 支持 `max_rounds` 多轮返修。未声明 `depends_on` 时取代旧版整仓根目录连坐规则，仅阻断 `write_scope` 或显式 `files` 与前序失败可写流存在交集的后续流为 `upstream_wave_failed`（设 `strict_upstream_root: true` 恢复整仓阻断，只读流设 `run_on_upstream_failure: true` 强制放行）。`--output` 落入目标目录时自动豁免自身回执及原子临时文件快照，只读流对目录内新增并发兄弟回执单列记入 `external_harness_receipts`。批次回执区分运行状态与交付结果，输出确定性归约字段 `delivery_outcome`（取值为 `ok`、`partial` 或 `failed`）、`succeeded_count`、`failed_count`、`total_headless_streams`、`blocked_count` 与 `all_failed`。

重负载完工硬触发生成变更核对表落盘至 `<plan_dir>/reconcile/<run_id>_reconcile.md`（不污染业务仓库），优先消费批次 `delivery_outcome` 并严验 `gate` 终态与宿主回写状态，回执仅附精简 `reconciliation` 摘要与 `chat_line` 链接。压缩恢复、交接门禁与完工回执核验由 `uguard_hook.py` 统一在三端守卫，对外部无头账单按 `run_id` 硬核验回执与 `reconcile_file` 链接；单流回复省略默认流号 `S1` 时须匹配具体模型名，仅在未记录具体模型名时可用任务状态词替代。DSH 侧依托原生文件沙箱与外部快照，主会话仍须逐路复核状态、Token 明细与汇总算术。

## 命令示例

将 `HARNESS` 指向本机已安装技能脚本（上游维护可用 `template/user-guard/skills/cae-harness/scripts/cae_harness.py`）；Windows 用 `python -B -X utf8`，WSL2 与 Linux 用 `python3 -B -X utf8`：

```powershell
# Windows PowerShell（按当前使用的客户端取消对应行注释）：
# $HARNESS = "$HOME\.gemini\config\plugins\user-guard\skills\cae-harness\scripts\cae_harness.py" # Antigravity
# $HARNESS = "$HOME\.codex\skills\cae-harness\scripts\cae_harness.py"                            # Codex
# $HARNESS = "$HOME\.claude\skills\cae-harness\scripts\cae_harness.py"                           # Claude Code
# $HARNESS = "$HOME\.dsh\skills\cae-harness\scripts\cae_harness.py"                              # DSH
```

```powershell
python -B -X utf8 "$HARNESS" probe --caller auto --redact
python -B -X utf8 "$HARNESS" assess --caller auto --redact
python -B -X utf8 "$HARNESS" check-grounding --target "<项目根目录>" --strict --doc-hygiene
python -B -X utf8 "$HARNESS" read-plan --target "<项目根目录>" --cross-client-mode risk-tiered --emit-spec "<分片工作流.json>"
python -B -X utf8 "$HARNESS" cross-check --target "<项目根目录>" --receipt "<回执路径>" --read-plan "<阅读计划JSON>"
python -B -X utf8 "$HARNESS" reconcile --target "<项目根目录>" --base-ref HEAD --cross-check "<跨端核对JSON>"
```

多波次与跨工作区参考文件 `--spec-file` 示例（双源审查应显式分端或直接用 `audit`）：

```json
[
  {"stream_id":"S1","wave":1,"channel":"cae_harness_headless","kind":"review","engine":"role:review","target":"<项目根目录>","files":["docs/spec.md","data/index.json"],"ref_files":["<外部参考文件绝对路径>"],"negative_scope_files":["docs/cancelled.md"],"subtask":"核对双文件数据与外部规范一致性"},
  {"stream_id":"S2","wave":2,"channel":"cae_harness_headless","kind":"review","engine":"dsh:@review","isolation":"clean_room","target":"<说明文档路径>","ref_files":[],"subtask":"净室盲读检查可读性"}
]
```

确认、批准、批处理、参考文件审查、续接追问、`gate` 隔离验收及独立取消失效票据示例：

```powershell
# 1) 常规派工：规划 -> 批准 -> 批处理 -> 续接追问 -> 恢复查看与 gate 隔离验收
python -B -X utf8 "$HARNESS" plan --spec-file "<工作流文件>" --tier high --session-id "<会话标识>" --workflow-bg "核心文档已重写" --workflow-goal "分波次核对实现" --workflow-impact "只读核查并生成回执"
python -B -X utf8 "$HARNESS" plan --approve-ticket "<票据标识>" --session-id "<会话标识>"
python -B -X utf8 "$HARNESS" batch --ticket "<票据标识>" --session-id "<会话标识>" --output "<回执路径>" --redact
python -B -X utf8 "$HARNESS" task --kind review --engine codex:@review --target "<项目根目录>" --files "src/flux/hllc.py" --ref-files "<外部规范绝对路径>" --task "核查接口与边界条件" --output "<单流回执>" --redact
python -B -X utf8 "$HARNESS" followup --receipt "<回执路径>" --stream S1 --task "补充核对第 42 行边界条件符号" --output "<追问回执>" --redact
python -B -X utf8 "$HARNESS" plan --resume-ticket "<票据标识>"
python -B -X utf8 "$HARNESS" gate --worker role:code --target "<项目根目录>" --write-scope "<相对路径>" --verify-cmd "<验收命令>" --task-file "<任务文件>" --ticket "<门禁票据标识>" --session-id "<会话标识>"

# 2) 独立取消分支（仅用于确已作废的独立票据；取消后不可再用该票据执行 batch 或 gate）
python -B -X utf8 "$HARNESS" plan --cancel-ticket "<待决作废票据标识>" --session-id "<会话标识>"
python -B -X utf8 "$HARNESS" plan --cancel-ticket "<已批准作废票据标识>" --session-id "<会话标识>" --force
```

## 只读隔离与结果验收

无头执行支持独立的 `--isolation` 参数，与后端、模型、挡位、持久化及读写模式正交组合（`--clean-room` 为 `--isolation clean_room` 的兼容别名，统一注册于 `task`、`audit`、`batch`、`plan` 与 `read-plan`）：

| 隔离级别 | 保留与剥离边界 | 支持后端与读写限制 |
| --- | --- | --- |
| `full` | 保留全局规则、安全钩子（DSH 当前为 `no_lifecycle_hooks` 与原生文件沙箱）与全局技能 | 四端均支持，只读与可写均适用（`codex`、`claude`、`dsh` 默认值） |
| `no_skills` | Codex 与 DSH 构造临时配置目录剥离技能包，AGY 与 Claude 附加 `--disable-slash-commands`；保留规则与钩子或沙箱 | 四端均支持，只读与可写均适用（`agy` 默认值） |
| `hooks_only` | 保留底层凭据与安全钩子，剥离全局规则与技能 | 仅 `codex`、`claude` 支持；`agy` 与 `dsh` 显式报错 |
| `clean_room` | 等同 `--clean-room`：仅保留凭据，剥离全局规则、钩子、技能及项目自动说明 | 仅 `codex`、`claude`、`dsh` 支持且仅限只读；单装 `agy` 不支持此级别 |

审查任务禁止改文件或跑构建测试，前后以文件快照核验零改动（声明只读暂存区时缺失 `staged_scope` 按 `scope_verified=false` 严格拒收）。`check-grounding --strict` 从源码和配置构建词法与字节容量基准，自动采样大文件并跳过工具链与归档目录。主会话采纳后台建议前须亲自打开原文件核对精确行号；验收严禁放宽容差、守恒或收敛阶判据，严禁删改断言或将局部补测冒充全套通过。
