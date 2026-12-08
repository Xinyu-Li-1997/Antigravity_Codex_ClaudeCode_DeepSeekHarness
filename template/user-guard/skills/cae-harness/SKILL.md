---
name: cae-harness
description: >
  提供跨四端与 CI 通用的纯标准库科研防伪验证器（算例与图件覆盖门禁、远端全绿发版门禁、分域事实与论文数值定理守恒核验），
  并在大版本单端主力架构下按需调度弹性无头工兵、双围栏工作树隔离编码、异构协同工作流导出与净室盲审。
---

# cae-harness 使用规程

`scripts/` 下的全部工具均仅依赖 Python 3.11+ 标准库（Windows 用 `python -B -X utf8`，WSL2 与 Linux 用 `python3 -B -X utf8`）。本技能由两层清晰解耦的能力组成：

1. **第一层：跨 Agent 与 CI 通用的纯离线确定性验证器**（不调大模型、零宿主耦合，在 Antigravity、Codex、Claude Code、DeepSeek Harness、Cloud Gemini 与 CI 中行为完全一致）：
   - `scripts/coverage_gate.py`：锁定算例轴 × 对照方法轴分母哈希（`lock-spec`、`check --require-lock`），对 `.png`（zlib 解压防单色空图）、`.svg`（去命名空间排除满画布背景矩形）、`.pdf`、`.jpg`、`.csv`、`.tsv`、`.dat` 与 `.json`（拦截 `NaN` 与 `Inf`）执行实质非空校验、跨格 SHA-256 防复制充数及唯一现役批次 `active_batch_id` 血缘溯源。
   - `scripts/release_gate.py`：打标或发布 Release 前的硬门禁。工具核验 Git 工作树干净且非半态、四处版本真源一致、本地与远端标签大小写不敏感防重、`HEAD` 与远端目标分支精确一致，以及 GitHub Actions 跨平台必选矩阵作业按最新 `run_attempt` 全部 `completed` 且 `success`。
   - `scripts/cae_harness.py check-grounding --mode {auto,software,paper}`：按扩展名自动分派。软件文档走 `software` 词法与受众卫生核验，`.tex` 论文自动走 `paper` 模式（纳入 `.csv` 与 `.dat` 数值锚点，拦截缺失图片、同行空证明环境及脚手架痕迹泄漏）。润色改稿时支持 `--diff-ref <git_ref>` 或 `--before <旧稿>`，在 `--strict` 下对科学数值增删、符号或数量级偏移及定理变更默认硬阻断（主动更新算例数据时显式传 `--allow-diff-updates`）。
   - `scripts/cae_harness.py read-plan`、`cross-check`、`reconcile` 与 `scripts/cloud_handoff_guard.py`：负责离线分片规划、多路盲审覆盖对账、Git 机械变更对账及云端 `_gemini_handoff` 字节级交接预检。其中 `--emit-native-workflow` 支持导出带分片异常隔离与 SHA-256 检查点的 `sharded` 同端分片或 `heterogeneous-boost` 跨厂商协同工作流。
2. **第二层：按需跨端弹性无头调度器 `scripts/cae_harness.py`**（真包化 `_harness/` 13 个子模块，零 `exec()`，共享 `uguard_core.py` 安全原语）：
   - 按 [fleet_profile.json](fleet_profile.json)（叠加不进 Git 的 `fleet_profile.local.json`）声明的 `epoch_primary_client` 主力架构运行。当期主力端（现为 Antigravity）的原生子代理、`run_workflow`、`/teamwork`、`/swarm`、`/boost`、`/plan` 与 `/grill-me` 直接在宿主内免票运行。主会话位于 Antigravity 时默认阻断同端嵌套拉起无头 `agy` CLI（`same_client_headless_nested_blocked`，仅上游驱动回归测试可传 `--allow-nested-headless-agy`）。
   - 需要跨厂商异构数理推导、脱离仓库规则历史的 `--clean-room` 净室盲读，或分流长耗时隔离 `git worktree` 编码闭环时，经 `cae_harness.py` 无头调用外部工兵（`codex`、`claude`、`dsh`）。运行期内置超阈值自动微片化与逐片 SHA-256 检查点、流式实质进展滑动续租、同次调用内 85% 软催收（校验真实 CLI 会话标识）及 `<plan_dir>/board/` 实时进度黑板新鲜继任收口（`delivery_mode: "successor_relay"`）。

## 入口选型、两维执行平面与点名优先级

用户显式指定的客户端、模型、推理挡位或隔离级别按 P0 最高优先级锁定（通过 `--user-prompt` 透传原话），角色槽位（`role:orchestrator`、`role:math`、`role:code`、`role:review`、`role:fast`）不得覆盖用户点名；不可用或不兼容隔离模式时直接报错，严禁静默降级。调度命令统一支持 `--plane`（`auto`、`native`、`headless`）、`--context-mode`（`shared`、`clean_room`）与 `--worktree`（`auto`、`isolated`、`in_place`、`none`）显式约束。原生平面与可写任务严禁声明净室，只读任务禁止可写工作树模式，可写任务禁止 `--worktree none`（违例分别按 `clean_room_violation` 与 `plane_incompatible` 拒绝）。

| 工作性质 | 命令入口 | 角色、边界与关键机制 |
| --- | --- | --- |
| 算例矩阵与数据代次防伪 | `coverage_gate.py lock-spec` 或 `check` | 独立 CLI；校验算例 × 方法完整度、图表非空防伪、跨格去重与现役批次血缘。 |
| 远端 CI 全绿发版门禁 | `release_gate.py check --tag V<X.Y.Z>` | 独立 CLI；离线、限流、版本失步、标签重名或任一矩阵作业未绿均失败关闭拒签。 |
| 分域事实与论文守恒校核 | `cae_harness.py check-grounding` | 支持 `--mode`（`auto`、`software`、`paper`）配 `--strict --doc-hygiene`；改稿可加 `--diff-ref` 或 `--before` 核验数值与定理守恒。 |
| 大单分片与异构工作流导出 | `cae_harness.py read-plan` | 核算输入与工具读取预算；`--emit-native-workflow` 支持 `sharded` 与 `heterogeneous-boost`（配 `--external-receipt`）。 |
| 异构独立审查与净室盲读 | `task --kind review` 或 `audit` | 支持 `--clean-room`（限只读 `codex`、`claude`、`dsh`）；审查 `.tex` 默认启用限长禁代写紧凑 Schema（`--compact-findings` 或 `--full-prose`）。 |
| 数理推导与总体方向盲推 | `task --kind math` 或 `direction` | 只读输出推导或独立方案；方向分歧时先净室盲推最小原语，再回仓核对接口。 |
| 隔离工作树实现与门禁验收 | `gate` 或 `batch` (`kind=gate`) | 强制 `--write-scope`；支持只读 Git 子模块自动镜像、`--smoke-cmd` 零 Token 预检与定向快速验收。 |
| 批次子集运行与失败补跑 | `batch --streams` 或 `--retry-failed` | 只读微片自动复用票据级 SHA-256 检查点；`--retry-failed <run_id>` 核验基线零漂移后仅补跑未成功流。 |
| 按回执增量续接与观察 | `followup`、`status`、`trace`、`wait` | 续接非净室 `provider_session_id` 并自动继承行段、`ref_files` 与 `compact_findings`；观察子命令纯离线只读。 |
| 账单确定性核销与硬锁同步 | `ack-bill`、`human-locks` | `ack-bill --run-id <ID>` 供无钩子端或人工显式核销账单；`human-locks` 只读查看宿主硬锁。 |

## 两道可用性检查、自动微片化与跨端确认单

外部无头派工前默认离线复查可执行程序、本地回环路由与可读额度缓存（轻任务在阈值内静默放行，重负载经 `plan` 落盘 `<ticket_id>.json` 与 `<ticket_id>_card.md`，日常对话仅展 3 句 `chat_brief` 与明细链接，获批后持 `--ticket` 执行）。对未超出模型窗口预算但单流规模超阈值（默认 `> 45,000 tokens` 或单文件 `> 140 KiB`、`> 2,500` 行）的只读目标，`plan` 与 `audit` 默认自动按语法与章节边界拆解为带精确 `file_line_ranges` 的行段微片（传 `--allow-monolith` 或 `--no-auto-shard` 可显式关闭）。传 `--auto-shard` 可对超预算目标直接自动拆片，而未传 `--auto-shard` 且整体突破安全输入预算时，`plan` 仍按 `over_input_budget_requires_sharding` 失败关闭拦截。获批票据强绑定运行指纹，禁止微调 `engine` 或推理挡位，还会校验 `--write-scope`（须为获批范围子集）与 `--verify-cmd` 一致性。单流任务在单行简报省略默认流号 `S1` 时须匹配具体模型名，仅在未记录具体模型名时可用任务状态词替代。

## 跨端弹性防超时、双围栏副产物分级与草稿补丁抢救

1. **流式滑动续租、净室同次调用软催收与实时黑板新鲜继任收口**：
   - 在流式事件完备的 `codex` 与 `claude` 后端，运行期严格区分实质工作进展（`is_lease_progress`：推理、正文、工具调用与输出）与启动握手或诊断告警。只要工兵持续产出实质进展即自动向前滑动续租直至安全总顶帽（预留软催收窗口），仅连续无实质进展才按 `stall_no_progress` 熔断；非流式 `agy` 与 `dsh` 自动跳过流式停滞强杀并记 `stall_watchdog_skipped_nonstreaming_backend`。
   - `clean_room` 模式解耦同次调用内 85% `low` 挡 `soft_timeout_wrapup`（校验真实 CLI 会话 ID，排除 `local_ephemeral_audit_uuid` 本地兜底标识）与跨调用无状态销毁（退出即焚 `temp_path`、零 `headless_sessions/` 归档、强制 `resumable: false` 并硬拦截外部 `followup`）。
   - 只读流运行期实时向 `<plan_dir>/board/<run_id>_<stream_id>.jsonl` 脱敏记录已核实发现与工具读文件证据。若主回合与同会话软催收均未交卷且黑板已有实质证据，系统先刷新会话日志真实已读清单，再在同一隔离沙箱内以独立预算启动零工具、零会话碰撞的 `Fresh Successor Synthesis Turn` 汇总合法 Schema JSON（未读文件列入 `unread_files`，回执标注 `delivery_mode: "successor_relay"` 并经 `_citation_audit` 核验引用）。
2. **Git 子模块预检、零 Token 冒烟与路径可移植性校验**：
   - 进入隔离 `git worktree` 前自动核查 `.gitmodules` 与 `160000` 索引条目，拦截未检出空子模块（`uninitialized_git_submodule`）与落入写范围的子模块（`submodule_in_write_scope_unsupported`），对范围外已检出子模块执行无链接只读镜像。
   - `--smoke-cmd` 预检失败或遗留脏锁文件立即返回 `preflight_smoke_failed` 止损，成功时自动解锁只读缓存父目录并清理构建缓存；静态扫描硬拦截硬编码宿主主仓源码或测试绝对路径（`verify_cmd_hardcoded_host_path`）。
3. **双围栏副产物 `C -> B -> A` 分级、三帽超时与无条件草稿抢救**：
   - 围栏一（编码后、验证前）对写范围外改动零容忍；围栏二（`verify_cmd` 执行后）按 C 类越界（`scope_violation`）、B 类未授权依赖锁文件污染（终轮退出码 `0` 时置 `verify_dirty_worktree` 与 `dirty_worktree_blocked` 拒合入）及 A 类纯构建缓存（自动忽略）分级。
   - 拆分单轮编码 `timeout`、独立 `--verify-timeout` 与单流总墙钟 `--stream-wall-timeout`（验证期可单设 `--verify-stall-timeout`）。未完成自动回写时，白名单净改动无条件导出至 `<plan_dir>/salvage/<run_id>_<stream_id>.patch`（标记 `unverified_draft`），重负载完工固定落盘独立四维账单 `bills/<run_id>_bill.md`。

## 常用命令示例

```powershell
# 1. 第一层跨端通用防伪门禁（算例覆盖矩阵、分域事实与论文改稿数值定理守恒、远端 CI 全绿发版核验）
$SCRIPTS = "$HOME\.gemini\config\plugins\user-guard\skills\cae-harness\scripts"
python -B -X utf8 "$SCRIPTS\coverage_gate.py" lock-spec --spec coverage_spec.json --output .cae/coverage.lock.json
python -B -X utf8 "$SCRIPTS\coverage_gate.py" check --target . --spec coverage_spec.json --lock-file .cae/coverage.lock.json --require-lock
python -B -X utf8 "$SCRIPTS\cae_harness.py" check-grounding --target . --strict --doc-hygiene --mode auto
python -B -X utf8 "$SCRIPTS\cae_harness.py" check-grounding --target paper.tex --diff-ref HEAD --strict --doc-hygiene
python -B -X utf8 "$SCRIPTS\release_gate.py" check --repo . --tag V<X.Y.Z> --remote origin --branch main

# 2. 异构协同原生工作流导出与跨端弹性无头派工（含微片检查点续跑与净室紧凑盲读）
$HARNESS = "$SCRIPTS\cae_harness.py"
python -B -X utf8 "$HARNESS" probe --caller auto --redact
python -B -X utf8 "$HARNESS" assess --caller auto --redact
python -B -X utf8 "$HARNESS" read-plan --target . --workflow-mode heterogeneous-boost --emit-native-workflow boost_p1.py
python -B -X utf8 "$HARNESS" plan --spec-file shards.json --session-id "<会话ID>" --workflow-bg "核心模块已完成" --workflow-goal "跨端异构净室审查" --workflow-impact "严格只读"
python -B -X utf8 "$HARNESS" plan --approve-ticket "<票据ID>" --session-id "<会话ID>"
python -B -X utf8 "$HARNESS" batch --ticket "<票据ID>" --session-id "<会话ID>" --verify-timeout 300
python -B -X utf8 "$HARNESS" batch --ticket "<票据ID>" --session-id "<会话ID>" --retry-failed "<前次运行ID>"
python -B -X utf8 "$HARNESS" task --kind review --engine codex:@review --clean-room --target paper.tex --task "按审稿人视角盲读全文"
```

## 只读隔离级别与验收底线

| 隔离级别 | 保留与剥离边界 | 支持后端与读写限制 |
| --- | --- | --- |
| `full` | 保留全局规则、安全钩子（DSH 为原生文件沙箱）与全局技能 | 四端均支持，只读与可写均适用（`codex`、`claude`、`dsh` 默认） |
| `no_skills` | 剥离全局技能与斜杠命令，保留规则与钩子或沙箱 | 四端均支持，只读与可写均适用（`agy` 默认；只读模式传 `--mode plan`） |
| `hooks_only` | 仅保留底层凭据与安全钩子，剥离全局规则与技能 | 仅 `codex`、`claude` 支持 |
| `clean_room` | 等同 `--clean-room` 或 `--context-mode clean_room`：保留同次调用内真实会话软催收与黑板继任收口，退出即销毁瞬态目录并严禁跨调用续接，剥离全局规则、钩子、技能及仓内指令文件 | 仅 `codex`、`claude`、`dsh` 支持且仅限只读（保留单次防自签 `provider_session_id`） |

只读审查前后以文件快照硬核验零改动；主会话采纳任何子代理或跨端结论前须亲自打开原文件核对精确行号（R6）；验收严禁放宽容差、守恒或收敛阶判据，严禁将超时、未提交隔离变更或脏工作树阻断谎报为通过。
