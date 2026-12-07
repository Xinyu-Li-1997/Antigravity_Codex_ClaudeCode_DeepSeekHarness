# 科学计算与工程研发工作流指南

本文面向已完成本机全局同步（见 [安装与快速上手](../README.md#二安装与快速上手)）的科研人员与工程师。全文围绕“**四端通用纯标准库 CLI 验证底座 + 按大版本低频锚定单端主力**”顶层架构，结合偏微分方程（PDE）求解器与系统软件研发场景，依次说明“一主三专”子代理分流、四端原生模式配合、课题三行锚点与禁区保护、大仓库分片阅读、双围栏隔离编码验收、确定性覆盖与发版门禁，以及公理核验与三工件隔离学术写作。

两层解耦底座、底层原语与精简薄钩子细节见 [架构设计与钩子说明](architecture-and-hooks.md#三全通道确认票据与三端单入口钩子机制)，完整脚本参数与确认单字段见 [cae-harness 技能规程](../template/user-guard/skills/cae-harness/SKILL.md#两道可用性检查与跨端确认单)。

## 一、总体流程与“一主三专”通道选择

![四客户端协作总览：入口、子代理通道与后台校验](assets/user-panorama-overview.svg)

### 1. 基本使用流程

1. **同步本机全局配置**：在配置仓库根目录先运行 `install.py --dry-run --yes` 预览写入清单，确认后执行正式同步。同时在 Windows 与 WSL2 开发时须在两侧分别同步；Codex 首次安装单入口钩子后，须在交互终端执行一次 `/hooks` 确认钩子信任。
2. **声明课题三行核心锚点（推荐）**：在业务课题根目录创建非链接文件 `.cae/project_anchors.md`（不超 `2048` UTF-8 字节），用三行写明**核心数学总纲、已否决路线与现役数据批次**。长会话发生自动或手动压缩后，三端钩子会自动将该锚点置顶恢复至上下文首段，防止遗忘历史路线裁决或混引旧批次数据。
3. **主力端日常研发与专职工兵分工**：无需向业务仓库复制任何上游模板文件。[fleet_profile.json](../template/user-guard/skills/cae-harness/fleet_profile.json) 显式声明当期主力交互端 `epoch_primary_client`（当前锚定 `antigravity`）。日常交互规划、局部修改、同端多代理编排与文稿整篇执笔在主力端直接完成；重度多轮隔离编码、对抗性数理盲审与异构 `--clean-room` 盲读按需经 `cae-harness` 派发给外部无头工兵（`codex`、`claude`、`dsh`）。
4. **用确定性 CLI 验证器收口交付**：算例矩阵与图件完整性运行 `coverage_gate.py check` 核验；重要文档与论文定稿运行 `cae_harness.py check-grounding --strict --doc-hygiene`（论文附加 `--mode paper`）核验；上游或课题打标发版前先推主干等远端 CI 跑完，再运行 `release_gate.py check` 核验四处版本真源与远端跨平台 CI 全绿。

### 2. 子代理通道选择：主力端原生与 `cae-harness`

启动并行协作前，先区分工作区内同端协同与跨客户端异构验证：

![子代理通道选择流程：客户端原生与 cae-harness](assets/subagent-routing-decision.svg)

| 典型任务与需求 | 执行通道 | 确认方式 | 后台核验重点 |
| --- | --- | --- | --- |
| 主力端（`antigravity`）工作区内运行 `/plan`、`/grill-me`、`/teamwork`、`/swarm`、`run_workflow`、`/boost` 或同端子代理 | 主力端原生 | 免外置票据与完工账单，直接放行 | 全程执行 `R4` 工作区写边界、显式读写禁区与跨机 UNC 纯内存拦截 |
| 三端同端并发启动 `readonly-*` 查阅源码并摘录精确行号 | 当前客户端只读 | 免外置票据，直接放行 | 禁止修改文件与运行测试，按宿主只读边界执行 |
| 非主力端（如 Claude）常规对话中未获指示启动可写多代理 | 当前客户端原生 | 按宿主策略确认 | 全程执行 `R4` 项目外写边界检查 |
| 多轮重度隔离编码、跨工具链修改或需断点续接的可写门禁 | `cae-harness` 外部无头 | `gate` 持票绑定写范围与验收命令（优先选 `resumable: true` 工兵如 `codex`） | 双围栏区分越界篡改、锁文件污染与构建缓存，未回写时自动抢救白名单草稿补丁 |
| 空上下文（`clean_room`）盲审论文、专著或架构方案 | `cae-harness` 外部无头 | 轻任务免票直通，重负载持票执行（限 `codex`、`claude`、`dsh`） | 剥离规则与前序草稿以防先入偏见，前后比对文件快照核验零改动 |
| 大仓库体积评估与分波次跨端审阅查盲区 | `cae-harness` 外部无头 | `read-plan` 离线评估分片，`batch` 持票执行 | 控制单分片读取预算，`cross-check` 输出覆盖矩阵，完工输出独立 `<run_id>_bill.md` |

## 二、四客户端原生模式配合指南

四个客户端在各自生态内均保持完整原生能力，并与本仓库的边界守卫及 CLI 验证底座无缝配合。

### 1. Antigravity（`agy`）主力交互端配合

| 原生模式或功能 | 适用场景 | 与本仓库的配合方式 |
| --- | --- | --- |
| `/grill-me` 与 `/plan` | 需求待澄清时交互访谈，或复杂改造前确定分步方案 | 原生零摩擦放行；需要跨模型无草稿独立对照时，再把定稿约束交给 `cae-harness` 盲出备选方案 |
| `/teamwork` | 跨模块工程需要同端多代理自治推进 | 工作区内全面免除外置流计数与票据拦截，`R4` 目录与禁区守卫全程生效；完工后运行 `reconcile` 与 `check-grounding` 核对 |
| `/boost` | 复杂推理或架构重构需要多视角深推 | 适合主力端深度推演；关键数理节点可按需追加跨端 `audit` 交叉验证 |
| `/swarm` | 文件边界清晰、互不重叠的同端并行开发 | 并行工作流在隔离副本推进，合并前由主会话核对接口契约并运行全量单测 |
| `run_workflow` | 用 Python 脚本编排扇出、流水线或结果聚合 | 工作区内免票直通；内联 `Script` 与非链接 `ScriptPath` 统一走线性确定性静态扫描，守卫项目外写边界与跨机 UNC 隔离 |
| `/goal` | 长时持续推进直至达成明确验收条件 | 默认 `advisory` 模式且 `/goal` 激活期不被启发式压缩阈值强行打断；仅宿主截断或用户明确下达停止指令时收口交接 |
| `/compact` | 主动压缩上下文释放活跃窗口 | 自动触发原话事务归档并置顶恢复 `.cae/project_anchors.md` 三行锚点，单独计数不触发自动压缩预警 |
| `/browser` | 网页交互、前端可视化排查或发布页核验 | 原生放行；进入收尾交接阶段仍放行 `browser_close` 清理页面 |
| `/schedule` 与 `automation` | 定时巡检、延时唤醒或后台周期任务 | 日常直接使用；收尾期放行查询与取消已有任务，仅拦截新建周期任务 |
| `/learn` 与 `/plugin` | 沉淀局部技能或管理插件包 | 支持配合 `agy plugin validate --strict` 校验插件清单与目录结构 |
| `research` 与 `readonly-*` | 快速检索、长文献摘录与逐行核对 | 广度探索用原生 `research`；精确原文摘录与行号核对用 `readonly-reader`、`readonly-auditor`、`readonly-collaborator` |

### 2. Codex（`codex`）原生模式与无头工兵配合

| 原生模式或能力 | 适用场景 | 与本仓库的配合方式 |
| --- | --- | --- |
| `codex review` | 交互终端快速评审当前工作区改动 | 适合单端快审；跨模型净室盲审与多流分片交由 `cae-harness audit` 或 `batch` |
| `codex sandbox` 与 `default_permissions` | 操作系统级目录与命令写边界防护 | 安装器兼容现代 `default_permissions`；`PreToolUse` 对越界与不透明动态写命令按 fail-closed `deny` 拦截，与系统沙箱互补 |
| `codex agents` 与 `spawn_agent` | 原生子代理并行读写 | 分发的 `readonly-*.toml` 声明 `sandbox_mode = "read-only"`，不覆写父会话沙箱；单端交互时同端只读直接放行 |
| `codex plugin` 与 `codex doctor` | 管理扩展包与检查运行环境 | 与 `install.py --audit-upgrade` 互补；交接策略单独落盘 `handoff/policy.json`，切换 `advisory` 与 `enforce` 不改写 `hooks.json` 字节以保护 `[hooks.state]` 信任哈希 |

### 3. Claude Code（`claude`）原生模式与异构盲审配合

| 原生模式或能力 | 适用场景 | 与本仓库的配合方式 |
| --- | --- | --- |
| `Agent`、`Task` 与 `claude --agents` | 委派只读审查或隔离实现子代理 | 分发的 `readonly-*.md` 通过 `disallowedTools`、`permissionMode: dontAsk` 与 `maxTurns` 实现平台级只读硬化 |
| `claude --worktree` | 隔离 Git 工作树试错或并行实现 | 与 `R4` 写边界协同，严禁未经批准在项目外目录手工新建工作树 |
| `claude --autocompact`、`--bg` 与 `--bare` | 长上下文自动压缩、后台会话与净室无钩子执行 | 单入口钩子在 `SessionStart` 置顶恢复课题三行锚点、原话与未决票据，`PostCompact` 精确防双计；`--bare` 专供 `cae-harness` 净室隔离盲读 |
| CC Switch 卡片与 `router.py` | 多供应商切换或主从分流 | 直连兼容接口可开箱即用；多卡切换使用配套 `ccswitch_admin.py`，本机私有选卡存入不进 Git 的 `fleet_profile.local.json` |

当本机配额进入冷却窗口，或需结合 Google Drive 同步目录在云端沙箱开展长文精修与大规模公理审查时，详见 [云端 Gemini 接力指南](cloud-gemini-relay.md)。

### 4. DeepSeek Harness（`dsh`）原生模式与轻量验证配合

| 原生模式或能力 | 适用场景 | 与本仓库的配合方式 |
| --- | --- | --- |
| `dsh plugin` 与 `dsh --patch` | 加载 Cordis 扩展包或配置补丁 | 安装器以受管围栏同步裁剪版 `~/.dsh/AGENTS.md` 与三项课题技能，不改动既有 `.credentials.yaml` 或 `cordis.patch.yml` |
| `dsh --dump-config` 与原生文件沙箱 | 查看当前配置并在文件沙箱内运行 | 当前为 `no_lifecycle_hooks`（内置 `native_file_sandbox`），可直接运行全部纯标准库 CLI 验证器并承担跨端 `clean_room` 盲审 |

> 本节与 `fleet_profile.json` 中的 `client_capability_baselines` 保持同步；当客户端发布新能力或主版本变化时，`install.py --audit-upgrade` 会在 `summary.evolution_signals` 中提示更新对应条目。

## 三、显式禁区、任务分流与四级正交隔离

### 1. 读写分离禁区与跨机共享隔离

为防止模型误触参考归档目录、跨机云盘目录或网线直连主机，`status_guard.py` 提供两道前置硬闸门：

- **零网络阻塞跨机 UNC 拦截**：无论是否配置禁区列表，所有读写、目录列举、全文检索、Shell 命令与 `run_workflow` 脚本在触碰磁盘前均先做纯内存跨机 UNC 扫描（如 `\\<对端主机>\...`、`//server/share`），不发送任何 Win32 SMB 探测包；交互主会话默认弹窗确认，无头与 Codex 会话直接拒绝，本机 `\\localhost`、`\\wsl.localhost` 与 `\\?\` 长路径前缀正常放行。
- **fail-closed 读写分离禁区（`deny_read_paths` 与 `deny_write_paths`）**：可在 `fleet_profile.local.json` 的 `runtime_tunables.loop_guards.status_guard` 或会话级 `<sid>_deny_paths.json` 中分别配置：
  - `deny_read_paths`：连读带写一刀硬阻断，同时自动拦截在禁读目录的**父目录或祖先目录**上发起 `list_dir`、`grep_search`、`find_by_name`、`rg` 等递归遍历穿透；若禁读条目误覆盖当前工作区或门禁状态目录，系统拒绝静默剔除，直接按 fail-closed 报错提示收窄配置。
  - `deny_write_paths`：允许只读查阅，硬性阻断一切写删、补丁与重命名操作（适合冻结历史基准算例目录）。

### 2. 跨端显式点名、动态角色选路与四级隔离

手动调用 `cae_harness.py` 时，Windows 使用 `python -B -X utf8`，WSL2 与 Linux 使用 `python3 -B -X utf8`。先将 `HARNESS` 指向任一已安装客户端下的技能脚本：

```powershell
# Windows PowerShell（按当前使用的客户端取消对应行注释）：
# $HARNESS = "$HOME\.gemini\config\plugins\user-guard\skills\cae-harness\scripts\cae_harness.py"
# $HARNESS = "$HOME\.codex\skills\cae-harness\scripts\cae_harness.py"
# $HARNESS = "$HOME\.claude\skills\cae-harness\scripts\cae_harness.py"
# $HARNESS = "$HOME\.dsh\skills\cae-harness\scripts\cae_harness.py"
```

```bash
# WSL2 与 Linux Bash：
# HARNESS="$HOME/.gemini/config/plugins/user-guard/skills/cae-harness/scripts/cae_harness.py"
# HARNESS="$HOME/.codex/skills/cae-harness/scripts/cae_harness.py"
# HARNESS="$HOME/.claude/skills/cae-harness/scripts/cae_harness.py"
# HARNESS="$HOME/.dsh/skills/cae-harness/scripts/cae_harness.py"
```

派工前可离线检查本机各端可用状态（不联网刷新，也不调用模型）：

```powershell
python -B -X utf8 "$HARNESS" probe --caller auto --redact
python -B -X utf8 "$HARNESS" assess --caller auto --redact
```

- **点名优先与禁用静默降级**：用户指定客户端、模型、推理挡位或隔离级别时，通过 `--user-prompt` 按 P0 锁定原话；目标不可用、已停用或与隔离级别不兼容时直接报错。未点名时按 `orchestrator`、`math`、`code`、`review`、`fast` 五类动态角色选路（跳过自动委派多层子代理的 `ultra` 挡）。
- **四级正交隔离（`--isolation`）**：
  - `full`（`codex`、`claude`、`dsh` 默认）：保留全局规则、安全钩子（或 DSH 原生文件沙箱）与全局技能；
  - `no_skills`（`agy` 默认，四端通用）：保留规则与安全边界，剥离全局技能与斜杠命令以降噪；
  - `hooks_only`（限 `codex`、`claude`）：仅保留凭据与安全钩子，剥离规则与技能；
  - `clean_room`（`--clean-room` 别名，限 `codex`、`claude`、`dsh` 且限只读）：仅保留凭据，彻底剥离规则、钩子、技能与项目自动说明，专用于论文净室盲读、公理复演与无先入偏见的方案挑刺。

## 四、大仓库分片阅读、参考文件暂存与独立账单收口

面对大型求解器仓库或超长技术材料，严禁把未分片的大目录塞进单一无头流导致超时。建议严格按 **离线 `read-plan` 分片 → 审批持票执行批次 → `cross-check` 与独立 `<run_id>_bill.md` 收口** 推进：

```powershell
# 1. 离线读前评估与有界分片（自动核算安全输入 Token 与分页读取块数）
python -B -X utf8 "$HARNESS" read-plan `
  --target "<项目根目录>" --shared-files "AGENTS.md" --cross-client-mode risk-tiered `
  --output "<阅读计划JSON>" --emit-spec "<分片工作流.json>"

# 2. 生成待批票据（对话仅展 3 句话 chat_brief 与明细卡链接）
python -B -X utf8 "$HARNESS" plan `
  --spec-file "<分片工作流.json>" --session-id "<当前会话标识>" --plan-dir "<授权票据目录>" `
  --user-prompt "<用户点名原话>" --output "<计划回执路径>" `
  --workflow-bg "通量与边界模块已更新" `
  --workflow-goal "按有界波次跨端只读核查源码与配套文档" `
  --workflow-impact "纯只读核查并保存回执，零源码改动"

# 3. 用户批准后登记票据并运行外部无头批次
python -B -X utf8 "$HARNESS" plan `
  --approve-ticket "<票据标识>" --session-id "<当前会话标识>" --plan-dir "<授权票据目录>" --user-prompt "<用户点名原话>"
python -B -X utf8 "$HARNESS" batch `
  --ticket "<票据标识>" --session-id "<当前会话标识>" --plan-dir "<授权票据目录>" `
  --user-prompt "<用户点名原话>" --output "<批次回执路径>" --redact

# 4. 离线跨端覆盖核对并生成机械对账表
python -B -X utf8 "$HARNESS" cross-check `
  --target "<项目根目录>" --receipt "<批次回执路径>" --read-plan "<阅读计划JSON>" --output "<跨端核对JSON>"
python -B -X utf8 "$HARNESS" reconcile `
  --target "<项目根目录>" --base-ref HEAD --cross-check "<跨端核对JSON>"
```

- **跨工作区只读参考暂存（`--ref-files` / `ref_files`）**：需要参考工作区外规范或公式附录时，传入常规非链接文件的绝对路径，系统自动镜像至 `.cae_ref_inputs/` 并在结束后无痕清理，不污染业务仓库，也不误触发 `scope_violation`。
- **只读终审防连带跳过**：当多波次批次中后置流为独立只读审查时，可在流对象显式设置 `"run_on_upstream_failure": true`，避免前序波次未自动合并时连带跳过只读核查。
- **独立完工账单卡（`<run_id>_bill.md`）**：外部重负载一结束即同步落盘 `<plan_dir>/bills/<run_id>_bill.md`，逐流列出 `agent_status`、`verify_status`、`scope_status` 与 `delivery_outcome` 四项真实状态及回执、对账链接。主会话汇报时只需简短陈述真实成败并附上该账单卡链接即可自动核销（无钩子端或人工终端可通过 `cae_harness.py ack-bill --run-id <前缀> --session-id <会话ID>` 手动核销）。

## 五、双围栏隔离编码、三帽超时与确定性交付门禁

### 1. 无头 `gate` 隔离编码与双围栏副产物分级

向外部无头工兵派发可写 `gate` 任务时，`plan` 阶段会自动统计已存在可写文件与**待新建文件数**（`writable_new_files`），对跨多语言工具链、含 `Pkg.instantiate()` 或 `Pkg.test()` 的重型环境初始化，以及选用 `resumable: false` 后端（如无头 `agy`）的长任务给出显式拆分预警。建议重度多轮 `gate` 优先选用支持同工作树断点续接的 `codex` 工兵：

```powershell
python -B -X utf8 "$HARNESS" gate `
  --caller auto --worker codex:@code --target "<项目根目录>" --task-file "task_hllc.md" `
  --write-scope "src/flux/hllc.py" --write-scope "src/flux/__init__.py" `
  --verify-cmd "pytest -q tests/test_flux_conservation.py" --verify-timeout 300 `
  --ticket "<票据标识>" --session-id "<当前会话标识>" --plan-dir "<授权票据目录>" `
  --output "<验收回执路径>" --redact
```

执行期采用**三帽独立计时**（代理编码超时、独立 `--verify-timeout` 验收命令超时与单流总墙钟上限）与**双围栏副产物分级**：

1. **第一道围栏（代理编码后、跑 `verify_cmd` 前）**：严格核验代理仅修改 `--write-scope` 白名单且未触碰负向禁改范围。
2. **第二道围栏（`verify_cmd` 运行后）**：严格按 `C -> B -> A` 优先级分类验收期间产生的文件变化：
   - **`C` 类（最高优阻断）**：触碰负向禁改文件、篡改执行前已跟踪的非白名单文件（包括已入库构建脚本）或生成未知越界源码，立即判为 `scope_violation`；
   - **`B` 类（包管理锁文件污染）**：工作树内新建未授权的未追踪锁文件（如 `Manifest.toml`、`Cargo.lock`）。若 `verify_cmd` 本身失败或超时，系统保留真实 `verification_failed` 或 `timeout`（附 `verify_timed_out: true`），并在下一轮返修前自动清理临时锁文件。若最终轮 `verify_cmd` 退出码为 `0` 仍遗留未授权锁文件，则拒绝带脏工作树合并，记为 `status = "verify_dirty_worktree"` 与 `delivery_outcome = "dirty_worktree_blocked"`。
   - **`A` 类（纯构建缓存忽略）**：执行前未入库的任意深度构建与字节码缓存目录（如 `proofs/.lake/`、`build/`、`__pycache__/`、`.pytest_cache/`）自动忽略，绝不误杀已通过编译与证明的合法补丁。
3. **白名单草稿补丁无条件抢救**：无论因超时、`verify_dirty_worktree` 还是越界未自动回写，系统均会将白名单内已通过可读核验的净改动单独导出为 `salvaged_patch_file`（显式标记 `salvage_trust: "unverified_draft"`），供主会话按 R6 逐行审阅复用，零算力浪费。

### 2. 确定性交付覆盖门禁（`coverage_gate.py`）与发版门禁（`release_gate.py`）

1. **实验矩阵、现役代次与有效图表核验（`coverage_gate.py`）**：撰写论文或结题报告前，用纯标准库 CLI 机械核对算例轴 × 对照方法无漏项、全部结果绑定唯一现役数据代次（零旧代次或已取消支线混引），且所有 PNG、PDF、SVG 图件真实非空并含非纯白有效像素：
   ```powershell
   python -B -X utf8 template/user-guard/skills/cae-harness/scripts/coverage_gate.py check `
     --target "<课题根目录>" --spec "<交付矩阵契约.json>"
   ```
2. **两阶段远端 CI 全绿发版硬门禁（`release_gate.py`）**：打不可变发布标签前，必须先将代码推送至远端主干等待跨平台 CI 完成，再运行：
   ```powershell
   python -B -X utf8 template/user-guard/skills/cae-harness/scripts/release_gate.py check `
     --repo . --tag V<主.次.补>
   ```
   仅当工作树干净、`HEAD` 与远端分支提交哈希完全一致、四处版本真源一致、标签未占用且远端跨平台 CI 必需作业全绿时返回退出码 `0`。

### 3. 日常排查速查表与定量证据分级（`R3.6`）

| 常见回执状态 | 触发原因 | 处理方式 |
| --- | --- | --- |
| `verify_dirty_worktree`（`dirty_worktree_blocked`） | `verify_cmd` 退出码为 `0`，但生成了未纳入 `write_scope` 的包管理锁文件（如 `Manifest.toml`） | 将测试临时环境导向 `$TEMP`（如 `JULIA_DEPOT_PATH` 或 `--project=@temp`），或直接审阅 `salvaged_patch_file` 合入白名单补丁 |
| `timeout` 且 `verify_timed_out: true` | 代理已完成编码，但 `verify_cmd`（如首次编译或包实例化）超出 `verify_timeout` | 预热编译缓存或调大 `--verify-timeout`，可从 `salvaged_patch_file` 直接核验已生成的源码 |
| `worktree_commit_conflict` | 隔离工作树运行期间，宿主仓库同一文件被并发改动 | 宿主原树完好；先检查 `git status` 处理宿主改动后再合入补丁或重跑 |
| `undeclared_ref_paths` 告警 | 任务提及工作区外路径但未通过 `--ref-files` 声明 | 补传 `--ref-files "<外部常规文件绝对路径>"` 重新执行 |
| Codex 钩子未触发或 `--audit-upgrade` 报漂移 | 首次同步未确认 `/hooks` 信任，或 Windows 与 WSL2 仅同步了一侧 | 在 Codex 交互终端执行 `/hooks`，并在 Windows 与 WSL2 两侧分别核验 `install.py --audit-upgrade` |

阶段汇报严守四级证据披露：`L1`（源码或配置已落盘，未编译未测）、`L2`（编译与离线单测通过）、`L3`（封闭或弯曲网格下守恒残差与状态不变量实测达机器零量级 $10^{-14} \sim 10^{-12}$ ）、`L4`（制造解或光滑解网格加密序列收敛阶 $\text{EOC} = \frac{\log(E_1 / E_2)}{\log(h_1 / h_2)}$ 达设计阶数 $p$ 并吻合文献基准）。高内存编译与长时数值模拟按 `R10` 置于 WSL2 等隔离环境执行。

## 六、按需专项技能：公理审查与三工件隔离学术写作

两项专项技能均零常驻钩子，仅在点名时按需加载。

### 1. 冻结保护的形式化公理审查（`cae-axioms`）

课题涉及前提冲突拆解、数值格式相容性定位或连续介质守恒与热力学公理审查时，点名加载 [cae-axioms](../template/user-guard/skills/cae-axioms/SKILL.md)（文献归属见 [分层文献与归属声明](../template/user-guard/skills/cae-axioms/references/layer-citations.md)）：

![按需公理审查与硬状态机架构](assets/axiom-machine-architecture.svg)

1. **分档与新核推导图核验**：通用软件架构选 `--profile core`（`L0`–`L3`），PDE 离散与理性力学选 `--profile cae`（`S0`–`S4`）。调用 `axiom_kernel.py check` 验证 `0 -> 1 -> (2M | 2E) -> 3` 单向分册上的带类型相继式推导图、前提赤字、有限模型独立求值与项目 Lean 4 定理绑定（真内核编译通过后输出 `KERNEL_VERIFIED`）。
2. **兼容状态机与净室 `packet_replay`**：现役 `axiom_gate.py` 案卷到达 `STRUCTURE_PASSED` 后，先经 `export-packet` 导出剥离主会话自评的纯净复演包，再持获批票据在兼容后端（`codex`、`claude` 或 `dsh`）完成净室盲审。最后执行 `verify-replay` 交叉验签票据、变更核对 `run_id` 与探针或 Lean 真内核见证，通过后方可升格 `VERIFIED_NO_T` 或 `VERIFIED_T_ASSERTED`。

### 2. 三工件物理隔离学术写作（`cae-writing`）

撰写或大幅重写中英文期刊论文、学术专著、正式科研报告与审稿回复时，点名启用 [cae-writing](../template/user-guard/skills/cae-writing/SKILL.md)。为彻底消除“把单测矩阵和工程修补写成论文卖点、审计黑话混入正文”的顽疾，写作严格按三工件物理隔离推进：

1. **工件一：科学立意与三层信息漏斗提纲**：动笔前用一页纸厘清领域共同体关心的科学或数值机理矛盾、核心突破与方法适用边界，严格区分科学贡献与内部工程兜底实现；按“摘要（零矩阵条目堆砌、零局部兜底细节）→ 引言（领域矛盾 → 既有路线局限 → 本文核心机制）→ 正文（控制方程与定理 → 算法构造 → 物理算例验证）”排定叙事骨架。
2. **工件二：完整前提事实卡（审写防火墙）**：先由无头工兵、公理内核与 `coverage_gate.py` 完成公式推导、代码核对与实验矩阵校验，再脱壳提纯为一页纯数学物理事实卡。事实卡须完整保留控制方程适用域、网格与正则性前提、守恒或收敛阶条件、对比基线同口径配置及图表路径，严禁把审计护栏表、关口编号、单测函数名或公式字数硬配额上限传给执笔上下文。
3. **工件三：干净上下文整篇执笔与双轨终校**：由主力端（`antigravity`）主会话总控模型在干净上下文仅凭立意提纲、完整前提事实卡与目标期刊体裁参考整篇成稿。成稿后先运行 `cae_harness.py check-grounding --target "<文稿或项目目录>" --strict --doc-hygiene --mode paper` 清零残留测试脚本名、票据账单路径与脚手架审计标签，再经兼容后端 `--clean-room` 盲读检查论证断层；终校仅定点修补技术错漏，不改回生硬台账腔。他人处于同行评议保密期的未发表稿件严禁输入在线模型。
