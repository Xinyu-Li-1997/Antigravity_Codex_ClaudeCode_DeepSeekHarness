---
name: cae-harness
description: >
  提供跨四端与 CI 通用的纯标准库科研防伪验证器（算例与图件覆盖门禁、远端全绿发版门禁、分域事实核验），
  并在大版本单端主力架构下按需调度异构无头工兵、双围栏工作树隔离编码与净室盲审。
---

# cae-harness 使用规程

`scripts/` 下的全部工具均仅依赖 Python 3.11+ 标准库（Windows 用 `python -B -X utf8`，WSL2 与 Linux 用 `python3 -B -X utf8`）。本技能由两层清晰解耦的能力组成：

1. **第一层：100% 跨 Agent 与 CI 通用的纯离线确定性验证器**（不调大模型、零宿主耦合，在 Antigravity、Codex、Claude Code、DeepSeek Harness、Cloud Gemini 与 CI 中行为完全一致）：
   - `scripts/coverage_gate.py`：锁定算例轴 × 对照方法轴分母哈希（`lock-spec`、`check --require-lock`），对 `.png`（zlib 解压防单色空图）、`.svg`（去命名空间排除满画布背景矩形）、`.pdf`、`.jpg`、`.csv`、`.tsv`、`.dat`、`.json`（拦截 `NaN` 与 `Inf`）执行实质非空校验、跨格 SHA-256 防复制充数及唯一现役批次 `active_batch_id` 血缘溯源。
   - `scripts/release_gate.py`：打标或发布 Release 前的硬门禁（核验 Git 工作树干净且非半态、四处版本真源一致、本地与远端标签大小写不敏感防重、`HEAD` 与远端目标分支精确一致，以及 GitHub Actions 跨平台必选矩阵作业按最新 `run_attempt` 全部 `completed` + `success`）。
   - `scripts/cae_harness.py check-grounding --mode {auto,software,paper}`：按单文件扩展名自动分派——配置与软件文档走 `software` 词法与受众卫生核验；`.tex` 论文与专著自动走 `paper` 模式（放行标准计算力学缩写与自然中文顿号并列，纳入实验 `.csv`/`.dat` 数值锚点，专项拦截缺失图片、空壳定理证明环境及脚手架过程痕迹泄漏）。
   - `scripts/cae_harness.py read-plan` / `cross-check` / `reconcile` 与 `scripts/cloud_handoff_guard.py`：离线分片规划、多路盲审覆盖对账、Git 机械变更对账及云端 `_gemini_handoff` 字节级交接预检。
2. **第二层：按需跨端无头调度器 `scripts/cae_harness.py`**（真包化 `_harness/` 13 个子模块，零 `exec()`，共享 `uguard_core.py` 安全原语）：
   - 按 [fleet_profile.json](fleet_profile.json)（叠加不进 Git 的 `fleet_profile.local.json`）声明的 `epoch_primary_client` 大版本主力架构运行：当期主力交互端（现为 Antigravity）的原生子代理、`run_workflow`、`/teamwork`、`/swarm`、`/plan`、`/grill-me` 直接在宿主内免票零摩擦运行；
   - 需要**跨厂商异构数理推导、脱离仓库规则历史的 `--clean-room` 净室盲读，或分流长耗时隔离 `git worktree` 编码闭环**时，经 `cae_harness.py` 无头调用外部工兵（如 `codex`、`claude`、`dsh`）。跨 Windows 与 WSL2 互操作调用时，按系统环境变量规则显式传递所需路径与测试参数。

## 入口选型与点名优先级

用户显式指定的客户端、模型、推理挡位或隔离级别按 P0 最高优先级锁定（通过 `--user-prompt` 透传原话），角色槽位（`role:orchestrator`、`role:math`、`role:code`、`role:review`、`role:fast`）不得覆盖用户点名；不可用或不兼容隔离模式时直接报错，严禁静默降级。

| 工作性质 | 命令入口 | 角色、边界与 V5 关键机制 |
| --- | --- | --- |
| 算例矩阵与数据代次防伪 | `coverage_gate.py lock-spec` / `check` | 独立 CLI；校验算例 × 方法完整度、图表非空防伪、跨格去重与现役批次血缘。 |
| 远端 CI 全绿发版门禁 | `release_gate.py check --tag V<X.Y.Z>` | 独立 CLI；离线、限流、版本失步、标签重名或任一矩阵作业未绿均 fail-closed 拒签。 |
| 分域文档与论文事实校核 | `cae_harness.py check-grounding` | 支持 `--mode auto\|software\|paper --strict --doc-hygiene`；必须对完整仓库根目录运行。 |
| 异构独立审查与净室盲读 | `task --kind review` 或 `audit` | 支持 `--clean-room`（仅限只读 `codex`、`claude`、`dsh`，自动剥离 `AGENTS.md`/`CLAUDE.md`/`GEMINI.md`）。 |
| 数理推导与总体方向盲推 | `task --kind math\|direction` | 只读输出推导或独立方案；方向分歧时先净室盲推最小原语，再回仓核对接口。 |
| 隔离工作树实现与门禁验收 | `gate` 或 `batch` (`kind=gate`) | 强制 `--write-scope`；`--verify-cmd` 应使用**定向快速单测**（合入主仓后再跑全套回归，避免门禁内跑 `Pkg.instantiate()` 或无过滤全量 `Pkg.test()`）。重型多轮可写流优先派给可续接后端（`codex`）。 |
| 按回执增量续接与观察 | `followup` / `status` / `trace` / `wait` | 续接原 `provider_session_id` 并继承行段与 `ref_files`；`status`/`trace`/`wait` 纯离线只读观察。 |
| 账单确定性核销与硬锁同步 | `ack-bill` / `human-locks` | `ack-bill --run-id <ID>` 供无钩子端或人工显式核销账单；`human-locks` 只读查看宿主硬锁。 |

## 两道可用性检查与跨端确认单

外部无头派工前默认离线复查可执行程序、本地回环路由与可读额度缓存（轻任务在阈值内静默放行，重负载经 `plan` 落盘 `<ticket_id>.json` 与 `<ticket_id>_card.md`，日常对话仅展 3 句 `chat_brief` 与明细链接，获批后持 `--ticket` 执行）。获批票据强绑定运行指纹，禁止微调 `engine` 或推理挡位，还会校验 `--write-scope`（须为获批范围子集）与 `--verify-cmd` 一致性。单流任务在单行简报省略默认流号 `S1` 时须匹配具体模型名，仅在未记录具体模型名时可用任务状态词替代。

## 双围栏副产物三级分类、三帽超时与无条件草稿补丁抢救

可写 `gate` 与 `batch` 门禁流在隔离工作树（`git worktree` 或安全副本）内执行双围栏检查与确定性收口：

1. **双围栏与验证副产物 `C -> B -> A` 严格优先级**：
   - **围栏一（编码后、验证前）**：工作代理自身对 `write_scope` 外或 `negative_scope_files` 内的任何改动零容忍，立即判 `scope_violation`。
   - **围栏二（`verify_cmd` 执行后）**：仅对 `write_scope` 之外的验证阶段新增差异按 `C -> B -> A` 分级：
     * **C 类（越界违例）**：命中 `negative_scope_files`、篡改开工前已存在的跟踪文件（如已跟踪的 `build/` 脚本或测试夹具）或未知源码越界 → 硬拦截为 `scope_violation`；
     * **B 类（未跟踪依赖锁文件漂移）**：新建未跟踪 `Manifest.toml`、`Cargo.lock`、`lake-manifest.json`、`poetry.lock`、`uv.lock` 等锁文件时，若 `verify_cmd` 超时或退出码非 `0`，**绝不掩盖真实 `timeout` 或 `verification_failed`**，并在下一轮返修前自动清理该未跟踪锁文件。若 `verify_cmd` 退出码为 `0`，则**阻断脏工作树自动合并**，置 `status = "verify_dirty_worktree"`（`delivery_outcome = "dirty_worktree_blocked"`）并保存草稿补丁交主会话审定。
     * **A 类（任意子目录深度纯构建缓存）**：新建未跟踪的 `**/.lake/**`、`**/build/**`、`**/target/**`、`**/__pycache__/**` 等构建缓存与验证日志（或票据显式锁定的非宽通配 `verify_ephemeral_globs`） → 自动忽略，干净合入授权源码。
2. **三帽独立超时预算与规划器静态预警**：
   - 拆分单轮编码 `timeout`、独立验证 `--verify-timeout`（未显式传参时默认 `min(300, timeout)`，防止单次挂死吞光长预算）与单流总墙钟 `--stream-wall-timeout`；
   - `plan` 阶段显式统计磁盘尚不存在的待新建文件数 `writable_new_files`，对跨多语言工具链、含包安装或无过滤 `Pkg.test()` 的验证命令，以及向不可续接无头 `agy` 派发多目标可写流给出静态拆分预警（`writable_granularity_warning`、`non_resumable_timeout_risk`）。
3. **无条件授权子集草稿补丁抢救**：
   - 无论因验证失败、超时、脏锁文件阻断还是范围外副产物导致 `isolated_worktree_committed` 未完成，只要 `write_scope` 内存在非符号链接常规文件的净修改，一律单独抢救至 `<plan_dir>/salvage/<run_id>_<stream_id>.patch`（标记 `salvage_trust: "unverified_draft"`，自动剔除越界文件、单文件跳过符号链接），绝不销毁已写出的合规源码草稿。
4. **独立持久账本与四维状态账单卡**：
   - 每次外部重负载运行固定落盘 `receipts/<run_id>_receipt.json`、`reconcile/<run_id>_reconcile.md` 与紧凑可读的 `bills/<run_id>_bill.md`（并列展示 `agent_status`、`verify_status`、`scope_status`、`delivery_outcome` 四维状态、验证退出码与草稿补丁链接）。

## 常用命令示例

```powershell
# 1. 第一层跨端通用防伪门禁（算例覆盖矩阵、分域事实核验、远端 CI 全绿发版核验）
$SCRIPTS = "$HOME\.gemini\config\plugins\user-guard\skills\cae-harness\scripts"
python -B -X utf8 "$SCRIPTS\coverage_gate.py" lock-spec --spec coverage_spec.json --output .cae/coverage.lock.json
python -B -X utf8 "$SCRIPTS\coverage_gate.py" check --target . --spec coverage_spec.json --lock-file .cae/coverage.lock.json --require-lock
python -B -X utf8 "$SCRIPTS\cae_harness.py" check-grounding --target . --strict --doc-hygiene --mode auto
python -B -X utf8 "$SCRIPTS\release_gate.py" check --repo . --tag V<X.Y.Z> --remote origin --branch main

# 2. 第二层跨端无头派工：离线探针 -> 读前分片 -> 重负载持票审批 -> 批处理/隔离门禁 -> 账单核对
$HARNESS = "$SCRIPTS\cae_harness.py"
python -B -X utf8 "$HARNESS" probe --caller auto --redact
python -B -X utf8 "$HARNESS" assess --caller auto --redact
python -B -X utf8 "$HARNESS" read-plan --target . --cross-client-mode risk-tiered --emit-spec shards.json
python -B -X utf8 "$HARNESS" plan --spec-file shards.json --session-id "<会话ID>" --workflow-bg "核心模块已完成" --workflow-goal "跨端异构净室审查" --workflow-impact "严格只读"
python -B -X utf8 "$HARNESS" plan --approve-ticket "<票据ID>" --session-id "<会话ID>"
python -B -X utf8 "$HARNESS" batch --ticket "<票据ID>" --session-id "<会话ID>" --verify-timeout 300
python -B -X utf8 "$HARNESS" task --kind review --engine codex:@review --clean-room --target paper.tex --task "按审稿人视角盲读全文"
python -B -X utf8 "$HARNESS" ack-bill --run-id "<运行ID前8位>" --notes "无钩子端人工核对完毕"
```

## 只读隔离级别与验收底线

| 隔离级别 | 保留与剥离边界 | 支持后端与读写限制 |
| --- | --- | --- |
| `full` | 保留全局规则、安全钩子（DSH 为原生文件沙箱）与全局技能 | 四端均支持，只读与可写均适用（`codex`、`claude`、`dsh` 默认） |
| `no_skills` | 剥离全局技能与斜杠命令，保留规则与钩子或沙箱 | 四端均支持，只读与可写均适用（`agy` 默认） |
| `hooks_only` | 仅保留底层凭据与安全钩子，剥离全局规则与技能 | 仅 `codex`、`claude` 支持 |
| `clean_room` | 等同 `--clean-room`：仅保留凭据，剥离全局规则、钩子、技能及仓内 `AGENTS.md`/`CLAUDE.md`/`GEMINI.md` | 仅 `codex`、`claude`、`dsh` 支持且仅限只读 |

只读审查前后以文件快照硬核验零改动；主会话采纳任何子代理或跨端结论前须亲自打开原文件核对精确行号（R6）；验收严禁放宽容差、守恒或收敛阶判据，严禁将超时、未提交隔离变更或脏工作树阻断谎报为通过。
