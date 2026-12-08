# 科学计算与工程研发工作流指南

本文面向已完成本机全局同步（见 [安装与快速上手](../README.md#二安装与快速上手)）的科研人员与工程师。全文围绕“**四端通用纯标准库 CLI 验证底座 + 按大版本低频锚定单端主力**”顶层架构，结合偏微分方程（PDE）求解器与系统软件研发场景，依次说明“一主三专”子代理分流、四端原生模式配合、课题三行锚点首秒注入与禁区保护、超阈值微片化与异构协同工作流、跨端弹性防超时与双围栏隔离编码，以及公理核验与三工件隔离学术写作。

两层解耦底座、底层原语与精简薄钩子细节见 [架构设计与钩子说明](architecture-and-hooks.md#三全通道确认票据与三端单入口钩子机制)，完整脚本参数与确认单字段见 [cae-harness 技能规程](../template/user-guard/skills/cae-harness/SKILL.md#两道可用性检查自动微片化与跨端确认单)。

## 一、总体流程与“一主三专”通道选择

![四客户端协作总览：入口、子代理通道与后台校验](assets/user-panorama-overview.svg)

### 1. 基本使用流程

1. **同步本机全局配置**：在配置仓库根目录先运行 `install.py --dry-run --yes` 预览写入清单，确认后执行正式同步。同时在 Windows 与 WSL2 开发时须在两侧分别同步。Codex 首次安装单入口钩子后，须在交互终端执行一次 `/hooks` 确认钩子信任。
2. **声明课题三行核心锚点（推荐）**：在业务课题根目录创建非链接文件 `.cae/project_anchors.md`（不超 `2048` UTF-8 字节），用三行写明**核心数学总纲、已否决路线与现役数据批次**。三端主会话启动首轮及空白上下文子代理（含 `/swarm` 与 `/teamwork` 绑定目录回溯）会自动单次幂等静默注入该锚点，发生压缩后亦置顶恢复，防止遗忘路线裁决或混引旧批次数据。
3. **主力端日常研发与专职弹性工兵分工**：无需向业务仓库复制任何上游模板文件。[fleet_profile.json](../template/user-guard/skills/cae-harness/fleet_profile.json) 显式声明当期主力交互端 `epoch_primary_client`（当前锚定 `antigravity`）。日常交互规划、局部修改、同端多代理编排与文稿整篇执笔在主力端直接完成；主会话位于 Antigravity 时默认阻断同端嵌套拉起无头 `agy` CLI，引导在宿主内使用原生子代理或 `read-plan --emit-native-workflow` 容错工作流。重度多轮隔离编码、对抗性数理盲审与异构 `--clean-room` 盲读按需经 `cae-harness` 派发给外部无头工兵（`codex`、`claude`、`dsh`）。
4. **用确定性 CLI 验证器收口交付**：算例矩阵与图件完整性运行 `coverage_gate.py check` 核验。重要文档与论文定稿运行 `cae_harness.py check-grounding --strict --doc-hygiene`（论文自动走 `paper` 模式，润色改稿附加 `--diff-ref HEAD` 或 `--before` 核验科学数值与定理环境守恒）。打标发版前先推主干等远端 CI 跑完，再运行 `release_gate.py check` 核验四处版本真源与远端跨平台 CI 全绿。

### 2. 子代理通道选择：主力端原生与 `cae-harness`

启动并行协作前，可通过 `--plane`（`auto`、`native`、`headless`）、`--context-mode`（`shared`、`clean_room`）与 `--worktree`（`auto`、`isolated`、`in_place`、`none`）明确区分工作区内同端协同与跨客户端异构验证：

![子代理通道选择流程：客户端原生与 cae-harness](assets/subagent-routing-decision.svg)

| 典型任务与需求 | 执行通道 | 确认方式 | 后台核验重点 |
| --- | --- | --- | --- |
| 主力端（`antigravity`）工作区内运行 `/plan`、`/grill-me`、`/teamwork`、`/swarm`、`run_workflow`、`/boost` 或同端子代理 | 主力端原生（`native`） | 免外置票据与完工账单，直接放行 | 全程执行 `R4` 工作区写边界、显式读写禁区、可信 `/teamwork` 单目录绑定与跨机 UNC 纯内存拦截 |
| 大型源码同端分片或“同端初筛 + 跨端深究 + 对抗复核”流水线 | `read-plan --emit-native-workflow` + `run_workflow` | 同端免票直通，外部深究分片持票执行 | 单分片异常隔离、实时源文件 SHA-256 检查点零 Token 续跑，导出脚本通过 `status_guard` AST 静态核验 |
| 三端同端并发启动 `readonly-*` 查阅源码并摘录精确行号 | 当前客户端只读 | 免外置票据，直接放行 | 禁止修改文件与运行测试，按宿主只读边界执行 |
| 多轮重度隔离编码、跨工具链修改或需断点续接的可写门禁 | `cae-harness` 外部无头（`headless`） | `gate` 持票绑定写范围与验收命令（优先选 `resumable: true` 工兵如 `codex`） | 自动核查只读 Git 子模块、可选 `--smoke-cmd` 零 Token 预检、流式进展滑动续租、双围栏分级与草稿补丁抢救 |
| 空上下文（`clean_room`）盲审论文、专著或架构方案 | `cae-harness` 外部无头（`headless`） | 轻任务免票直通，重负载持票执行（限只读 `codex`、`claude`、`dsh`） | 保留同次调用内 85% 软催收与实时 `board/` 新鲜继任收口，退出即销毁瞬态目录并禁跨调用续接；`.tex` 默认启用紧凑禁代写 Schema |
| 大仓库体积评估、超阈值自动微片化与部分失败断点补跑 | `cae-harness` 外部无头（`headless`） | 超阈值只读目标自动拆解行段微片，`batch` 持票执行并支持 `--retry-failed` 免重开票补跑 | 已完成只读微片按票据级 SHA-256 检查点零 Token 跳过；可写补跑核验 `git HEAD` 与成功流摘要零漂移，输出 `<run_id>_bill.md` |

## 二、四客户端原生模式配合指南

四个客户端在各自生态内均保持完整原生能力，并与本仓库的边界守卫及 CLI 验证底座无缝配合。

### 1. Antigravity（`agy`）主力交互端配合

| 原生模式或功能 | 适用场景 | 与本仓库的配合方式 |
| --- | --- | --- |
| `/grill-me` 与 `/plan` | 需求待澄清时交互访谈，或复杂改造前确定分步方案 | 原生零摩擦放行；需要跨模型无草稿独立对照时，再把定稿约束交给 `cae-harness` 盲出备选方案 |
| `/teamwork` | 跨模块工程需要同端多代理自治推进 | 优先绑定当前课题目录并将验证命令织入里程碑判据；若采用官方 `~/teamwork_projects/<单项目>`，主会话经人类输入鉴权后在受保护 `state_dir` 登记单目录写授权并供 Phase 2 子代理自动回溯继承原仓 `.cae/project_anchors.md` |
| `/boost` | 复杂推理或架构重构需要多视角深推 | 适合主力端深度推演；需要跨厂商核验时可配合 `read-plan --workflow-mode heterogeneous-boost` 串联外部 Codex 或 DSH 深究 |
| `/swarm` | 文件边界清晰、互不重叠的同端并行开发 | 并行工作流在隔离副本推进，活跃协调期内交接门禁保持 `advisory` 温和提醒而不阻断 `swarm_wait` 与消息投递 |
| `run_workflow` | 用 Python 脚本编排扇出、流水线或结果聚合 | 工作区内免票直通；可由 `read-plan --emit-native-workflow` 直接生成带分片异常捕获与 SHA-256 检查点的容错脚本 |
| `/goal` | 长时持续推进直至达成明确验收条件 | 默认 `advisory` 模式且 `/goal` 激活期不被启发式压缩阈值强行打断；仅宿主截断或用户明确下达停止指令时收口交接 |
| `/compact` 与 `@conversation:` | 主动压缩上下文，或在新会话干净引用前序对话 | `/compact` 自动触发原话事务归档并置顶恢复课题三行锚点；跨阶段推进推荐新开低水位会话通过 `@conversation:` 引用前序定稿记录 |
| `/btw`、`Ctrl + L` 与 `/antigravity-guide` | 旁路快速追问、精准附带源码行段芯片或查阅宿主机制 | `/btw` 适合不打断主线地核查局部日志与参数；`Ctrl + L` 发送精确文件行段便于 `R6` 复核；宿主与 CLI 能力查询激活 `/antigravity-guide` |
| `/browser` | 网页交互、前端可视化排查或发布页核验 | 原生放行；进入收尾交接阶段仍放行 `browser_close` 清理页面 |
| `/schedule` 与 `automation` | 定时巡检、延时唤醒或后台周期任务 | 日常直接使用；收尾期放行查询与取消已有任务，仅拦截新建周期任务 |
| `/learn` 与 `/plugin` | 沉淀局部技能或管理插件包 | 支持配合 `agy plugin validate --strict` 校验插件清单与目录结构 |
| `research` 与 `readonly-*` | 快速检索、长文献摘录与逐行核对 | 广度探索用原生 `research`；精确原文摘录与行号核对用 `readonly-reader`、`readonly-auditor`、`readonly-collaborator` |

### 2. Codex（`codex`）原生模式与弹性无头工兵配合

| 原生模式或能力 | 适用场景 | 与本仓库的配合方式 |
| --- | --- | --- |
| `codex review` | 交互终端快速评审当前工作区改动 | 适合单端快审；跨模型净室盲审与自动微片化交由 `cae-harness audit` 或 `batch` |
| `codex sandbox` 与 `default_permissions` | 操作系统级目录与命令写边界防护 | 安装器兼容现代 `default_permissions`；`PreToolUse` 对越界与不透明动态写命令按 fail-closed `deny` 拦截，与系统沙箱互补 |
| `codex agents` 与 `spawn_agent` | 原生子代理并行读写 | 分发的 `readonly-*.toml` 声明 `sandbox_mode = "read-only"`，不覆写父会话沙箱；首轮 `UserPromptSubmit` 自动单次注入 `.cae/project_anchors.md` |
| `codex plugin` 与 `codex doctor` | 管理扩展包与检查运行环境 | 与 `install.py --audit-upgrade` 互补；交接策略单独落盘 `handoff/policy.json`，零字节改动 `hooks.json` 以保护 `[hooks.state]` 信任哈希 |

### 3. Claude Code（`claude`）原生模式与异构盲审配合

| 原生模式或能力 | 适用场景 | 与本仓库的配合方式 |
| --- | --- | --- |
| `Agent`、`Task` 与 `claude --agents` | 委派只读审查或隔离实现子代理 | 分发的 `readonly-*.md` 通过 `disallowedTools`、`permissionMode: dontAsk` 与 `maxTurns` 实现平台级只读硬化 |
| `claude --worktree` | 隔离 Git 工作树试错或并行实现 | 与 `R4` 写边界协同，严禁未经批准在项目外目录手工新建工作树 |
| `claude --autocompact`、`--bg` 与 `--bare` | 长上下文自动压缩、后台会话与净室无钩子执行 | 首轮 `UserPromptSubmit` 与压缩后 `SessionStart` 均幂等保障课题三行锚点在线，`PostCompact` 防双计；`--bare` 专供 `cae-harness` 净室隔离盲读 |
| CC Switch 卡片与 `router.py` | 多供应商切换或主从分流 | 直连兼容接口可开箱即用；多卡切换使用配套 `ccswitch_admin.py`，本机私有选卡存入不进 Git 的 `fleet_profile.local.json` |

当本机配额进入冷却窗口，或需结合 Google Drive 同步目录在云端沙箱开展长文精修与大规模公理审查时，详见 [云端 Gemini 接力指南](cloud-gemini-relay.md)。

### 4. DeepSeek Harness（`dsh`）原生模式与轻量验证配合

| 原生模式或能力 | 适用场景 | 与本仓库的配合方式 |
| --- | --- | --- |
| `dsh plugin` 与 `dsh --patch` | 加载 Cordis 扩展包或配置补丁 | 安装器以受管围栏同步裁剪版 `~/.dsh/AGENTS.md` 与三项课题技能，不改动既有 `.credentials.yaml` 或 `cordis.patch.yml` |
| `dsh --dump-config` 与原生文件沙箱 | 查看当前配置并在文件沙箱内运行 | 当前为 `no_lifecycle_hooks`（内置 `native_file_sandbox`），可直接运行全部纯标准库 CLI 验证器，并在 `cae-harness` 暂存副本与实时黑板继任机制保护下承担跨端 `clean_room` 盲审 |

> 本节与 `fleet_profile.json` 中的 `client_capability_baselines` 保持同步；当客户端发布新能力或主版本变化时，`install.py --audit-upgrade` 会在 `summary.evolution_signals` 中提示更新对应条目。

## 三、显式禁区、任务分流与防伪净室隔离

### 1. 读写分离禁区、目录精确续租与跨机共享隔离

为防止模型误触参考归档目录、兄弟课题目录或网线直连主机，`status_guard.py` 提供三项前置硬保障：

- **零网络阻塞跨机 UNC 拦截**：无论是否配置禁区列表，所有读写、目录列举、全文检索、Shell 命令与 `run_workflow` 脚本在触碰磁盘前均先做纯内存跨机 UNC 扫描（如 `\\<对端主机>\...`、`//server/share`），不发送任何 Win32 SMB 探测包。交互主会话默认弹窗确认，无头与 Codex 会话直接拒绝，本机 `\\localhost`、`\\wsl.localhost` 与 `\\?\` 长路径前缀正常放行。
- **失败关闭读写分离禁区（`deny_read_paths` 与 `deny_write_paths`）**：可在 `fleet_profile.local.json` 的 `runtime_tunables.loop_guards.status_guard` 或会话级 `<sid>_deny_paths.json` 中分别配置：
  - `deny_read_paths`：连读带写一刀硬阻断，同时自动拦截在禁读目录的父目录或祖先目录上发起 `list_dir`、`grep_search`、`find_by_name`、`rg` 等递归遍历穿透。若禁读条目误覆盖当前工作区或门禁状态目录，系统直接按失败关闭报错提示收窄配置。
  - `deny_write_paths`：允许只读查阅，硬性阻断一切写删、补丁与重命名操作（适合冻结历史基准算例目录）。
- **外部目录租约精确隔离**：对经用户明确批准的外部已存在目录 `Cwd`，租约作用域严格锁定至该目标子目录本身而非父级容器目录（并禁止对 `~/teamwork_projects` 顶层容器签发宽泛租约），彻底阻断兄弟项目串租。

### 2. 跨端显式点名、动态角色选路与四级正交隔离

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
```

派工前可离线检查本机各端可用状态（不联网刷新，也不调用模型）：

```powershell
python -B -X utf8 "$HARNESS" probe --caller auto --redact
python -B -X utf8 "$HARNESS" assess --caller auto --redact
```

- **点名优先与禁用静默降级**：用户指定客户端、模型、推理挡位或隔离级别时，通过 `--user-prompt` 按 P0 锁定原话；目标不可用、已停用或与隔离级别不兼容时直接报错。未点名时按 `orchestrator`、`math`、`code`、`review`、`fast` 五类动态角色选路（跳过自动委派多层子代理的 `ultra` 挡）。
- **四级正交隔离（`--isolation` 与 `--context-mode`）**：
  - `full`（`codex`、`claude`、`dsh` 默认）：保留全局规则、安全钩子（或 DSH 原生文件沙箱）与全局技能。
  - `no_skills`（`agy` 默认，四端通用）：保留规则与安全边界，剥离全局技能与斜杠命令以降噪，无头 `agy` 只读模式显式启用 `--mode plan`。
  - `hooks_only`（限 `codex`、`claude`）：仅保留凭据与安全钩子，剥离规则与技能。
  - `clean_room`（`--clean-room` 或 `--context-mode clean_room`，限只读 `codex`、`claude`、`dsh`）：严格剥离宿主机规则、钩子、技能与项目指令文件（即使叠加其他内部模式亦零泄漏宿主机 `AGENTS.md` 或 `config.toml`）。在同一次调用生命周期内保留真实 CLI 会话的 85% 软催收与实时黑板新鲜继任收口；调用退出时立即清空瞬态 `temp_path`，并硬拦截一切跨调用 `followup` 与 `resume`（`clean_room_violation`）。

## 四、自动微片化、跨端三大弹性防超时与异构协同工作流

为彻底消除大文件高推理挡位盲审被静态定时器腰斩丢成果的问题，`cae-harness` 在纯标准库零常驻进程下内置三大弹性机制：

1. **超阈值自动微片化与逐片 SHA-256 检查点**：向 `plan` 或 `audit` 投喂只读目标时，若单流未超总窗口预算但超过微片阈值（默认 `> 45,000 tokens` 或单文件 `> 140 KiB`、`> 2,500` 行），系统自动按函数类定义或 `.tex` 章节边界切分为 `S1_p1`、`S1_p2` 等行段微片（传 `--allow-monolith` 可显式关闭，传 `--auto-shard` 可直接拆解超预算目标）。`batch` 运行期每完成一片即在 `<plan_dir>/checkpoints/<ticket_id>/<stream_id>.json` 落盘源文件 SHA-256 检查点，重跑时未变更微片零 Token 自动跳过。
2. **流式实质进展滑动续租与真停滞熔断**：在 `codex` 与 `claude` 流式后端，监管循环仅在捕获实质工作进展（推理、阶段正文、工具调用与返回）时自动向前滑动续租，启动握手与诊断 `stderr` 告警不触发虚假续租。主回合触及安全总顶帽时保留完整软催收预算；一旦连续无实质进展超出停滞阈值，立即按 `stall_no_progress` 熔断止损。
3. **实时分层进度黑板与新鲜继任接力收口**：运行期实时将已核实发现与工具读文件证据写入 `<plan_dir>/board/<run_id>_<stream_id>.jsonl`。若主回合与同会话 85% 软催收均超时且黑板已有实质发现，系统在同一沙箱内以独立预算启动零工具、零会话碰撞的 `Fresh Successor Synthesis Turn` 汇总合法 Schema JSON（未读文件列入 `unread_files`，透明标注 `delivery_mode: "successor_relay"`）。

当需要结合主力端高速同端扫描与外部旗舰深究时，可直接使用 `--workflow-mode heterogeneous-boost` 导出三阶段异构协同工作流：

```powershell
# 阶段 1：导出并在主力端 run_workflow 运行同端高速只读代理并发微片初筛，自动提炼高危微片生成 boost_external_spec.json
python -B -X utf8 "$HARNESS" read-plan `
  --target "<项目根目录>" --core-files "src/flux/hllc.py" --clean-room `
  --output "<阅读计划JSON>" --workflow-mode heterogeneous-boost --emit-native-workflow "boost_phase1.py"

# 阶段 2：将筛出的高危微片送交 plan 审批，获批后派外部 Codex 或 DSH 净室深究（支持 --retry-failed 断点补跑）
python -B -X utf8 "$HARNESS" plan `
  --spec-file "<检查点目录>/boost_external_spec.json" --session-id "<当前会话标识>" --plan-dir "<授权票据目录>" `
  --workflow-bg "同端初筛已锁定高危通量微片" --workflow-goal "外部异构净室深究核心微片" --workflow-impact "严格只读"
python -B -X utf8 "$HARNESS" plan --approve-ticket "<票据标识>" --session-id "<当前会话标识>" --plan-dir "<授权票据目录>"
python -B -X utf8 "$HARNESS" batch `
  --ticket "<票据标识>" --session-id "<当前会话标识>" --plan-dir "<授权票据目录>" --output "<外部回执JSON>" --redact

# 阶段 3：绑定外部回执导出收口脚本（零 Token 复用阶段 1 检查点，自动运行确定性 cross-check 与同端只读代理逐行对抗复核）
python -B -X utf8 "$HARNESS" read-plan `
  --target "<项目根目录>" --workflow-mode heterogeneous-boost --external-receipt "<外部回执JSON>" `
  --emit-native-workflow "boost_phase3.py"
python -B -X utf8 "$HARNESS" reconcile --target "<项目根目录>" --base-ref HEAD
```

每次外部重负载固定落盘 `<plan_dir>/bills/<run_id>_bill.md`，并列记录 `agent_status`、`verify_status`、`scope_status` 与 `delivery_outcome` 四项真实状态，主会话据实汇报并附链接即可完成核销。

## 五、双围栏隔离编码、前置冒烟与确定性交付门禁

### 1. 无头 `gate` 隔离工作树、子模块镜像与前置冒烟预检

向外部无头工兵派发可写 `gate` 任务时，隔离工作树在拉起大模型前先执行**只读 Git 子模块预检**（拦截未检出空子模块与落入写范围的子模块，对写范围外已检出子模块执行无链接只读镜像并纳入围栏保护）与**验收路径可移植性扫描**（拦截硬编码宿主主仓源码或测试绝对路径），并支持可选 `--smoke-cmd` 零 Token 底座冒烟（清理阶段自动解锁 POSIX 与 WSL2 只读缓存父目录）：

```powershell
python -B -X utf8 "$HARNESS" gate `
  --caller auto --worker codex:@code --target "<项目根目录>" --task-file "task_hllc.md" `
  --write-scope "src/flux/hllc.py" --write-scope "src/flux/__init__.py" `
  --smoke-cmd "pytest -q tests/test_flux_conservation.py --collect-only" --smoke-timeout 60 `
  --verify-cmd "pytest -q tests/test_flux_conservation.py" --verify-timeout 300 `
  --ticket "<票据标识>" --session-id "<当前会话标识>" --plan-dir "<授权票据目录>" `
  --output "<验收回执路径>" --redact
```

执行期采用**三帽独立计时与看门狗解绑**（代理编码超时、独立 `--verify-timeout` 验收超时与单流总墙钟 `--stream-wall-timeout`，验收阶段默认不套用代理 `--stall-timeout`，长编译测试可按需单设 `--verify-stall-timeout`）。文件回写前执行**双围栏 `C -> B -> A` 副产物分级**，围栏一拦截代理越界改动，围栏二区分 `C` 类越界篡改、`B` 类未授权锁文件污染 `verify_dirty_worktree` 与 `A` 类构建缓存忽略。凡未完成自动回写的门禁流，均无条件将白名单可读净改动抢救为 `salvaged_patch_file`（标记 `unverified_draft`）。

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

| 常见回执状态或标记 | 触发原因 | 处理方式 |
| --- | --- | --- |
| `delivery_mode: "successor_relay"` | 主回合与同会话软催收触顶，但实时 `board/` 已捕获实质证据并经新鲜继任回合完成汇总 | 合法有效回执；核查 `unread_files` 确认是否存在未覆盖尾文件，主会话照常按 `R6` 回源复核行号 |
| `same_client_headless_nested_blocked` | 主会话位于 Antigravity 时点名拉起同端无头 `agy` CLI | 同端并行改用宿主原生 `invoke_subagent` 或 `read-plan --emit-native-workflow`；异构审查改派 `codex`、`claude` 或 `dsh` |
| `over_input_budget_requires_sharding` | 显式只读流整体突破安全输入预算且未传 `--auto-shard` | 传入 `--auto-shard` 自动拆解微片，或先运行 `cae_harness.py read-plan --emit-spec` 规划波次 |
| `preflight_smoke_failed` 或 `uninitialized_git_submodule` | 隔离树前置 `--smoke-cmd` 失败，或宿主 Git 子模块未检出为空目录 | 先在宿主运行 `git submodule update --init` 修复底座编译环境，再发起模型派工（零算力浪费） |
| `verify_cmd_hardcoded_host_path` | `--verify-cmd` 或 `--smoke-cmd` 硬编码了宿主主仓绝对路径 | 将测试与源码路径改为相对于工作树根目录的相对路径（仓外编译器或解释器绝对路径不受影响） |
| `retry_baseline_drifted` | `batch --retry-failed` 时仓库 `git HEAD` 或已成功流落盘文件已被改动 | 确认工作区最新改动后重新运行 `cae_harness.py plan` 生成新票据执行 |
| `verify_dirty_worktree`（`dirty_worktree_blocked`） | `verify_cmd` 退出码为 `0`，但生成了未纳入 `write_scope` 的包管理锁文件 | 将测试临时环境导向 `$TEMP`（如 `JULIA_DEPOT_PATH`），或审阅 `salvaged_patch_file` 合入白名单补丁 |
| `scientific_number_sign_flip` 或 `theorem_conservation_drift` | `check-grounding --diff-ref` 检出改稿前后数值正负号、指数或定理前提发生变更 | 纯润色改稿须立即回退误改数值或前提；若确系更新实验数据表，显式传 `--allow-diff-updates` 放行 |

阶段汇报严守四级证据披露：`L1`（源码或配置已落盘，未编译未测）、`L2`（编译与离线单测通过）、`L3`（封闭或弯曲网格下守恒残差与状态不变量实测达机器零量级 $10^{-14} \sim 10^{-12}$ ）、`L4`（制造解或光滑解网格加密序列收敛阶 $\text{EOC} = \frac{\log(E_1 / E_2)}{\log(h_1 / h_2)}$ 达设计阶数 $p$ 并吻合文献基准）。高内存编译与长时数值模拟按 `R10` 置于 WSL2 等隔离环境执行。

## 六、按需专项技能：公理审查与三工件隔离学术写作

两项专项技能均零常驻钩子，仅在点名时按需加载。

### 1. 冻结保护的形式化公理审查（`cae-axioms`）

课题涉及前提冲突拆解、数值格式相容性定位或连续介质守恒与热力学公理审查时，点名加载 [cae-axioms](../template/user-guard/skills/cae-axioms/SKILL.md)（文献归属见 [分层文献与归属声明](../template/user-guard/skills/cae-axioms/references/layer-citations.md)）：

![按需公理审查与硬状态机架构](assets/axiom-machine-architecture.svg)

1. **分档与新核推导图核验**：通用软件架构选 `--profile core`（`L0`–`L3`），PDE 离散与理性力学选 `--profile cae`（`S0`–`S4`）。调用 `axiom_kernel.py check` 验证 `0 -> 1 -> (2M | 2E) -> 3` 单向分册上的带类型相继式推导图、前提赤字、有限模型独立求值与项目 Lean 4 定理绑定（真内核编译通过后输出 `KERNEL_VERIFIED`）。
2. **兼容状态机与净室 `packet_replay`**：现役 `axiom_gate.py` 案卷到达 `STRUCTURE_PASSED` 后，先经 `export-packet` 导出剥离主会话自评的纯净复演包，再持获批票据在兼容后端（`codex`、`claude` 或 `dsh`）完成净室盲审。最后执行 `verify-replay` 交叉验签票据、变更核对 `run_id` 与探针或 Lean 真内核见证，通过后方可升格 `VERIFIED_NO_T` 或 `VERIFIED_T_ASSERTED`。

### 2. 三工件物理隔离学术写作与改稿守恒门禁（`cae-writing`）

撰写或大幅重写中英文期刊论文、学术专著、正式科研报告与审稿回复时，点名启用 [cae-writing](../template/user-guard/skills/cae-writing/SKILL.md)：

1. **工件一：科学立意与三层信息漏斗提纲**：动笔前用一页纸厘清领域共同体关心的科学或数值机理矛盾、核心突破与方法适用边界，严格区分科学贡献与内部工程兜底实现。提纲按“摘要（零矩阵条目堆砌、零局部兜底细节）→ 引言（领域矛盾 → 既有路线局限 → 本文核心机制）→ 正文（控制方程与定理 → 算法构造 → 物理算例验证）”排定叙事骨架。
2. **工件二：完整前提事实卡（审写防火墙）**：先由无头工兵、公理内核与 `coverage_gate.py` 完成公式推导、代码核对与实验矩阵校验，再脱壳提纯为一页纯数学物理事实卡。事实卡须完整保留控制方程适用域、网格与正则性前提、守恒或收敛阶条件、对比基线同口径配置及图表路径，严禁把审计护栏表、关口编号或单测函数名传给执笔上下文。
3. **工件三：干净上下文整篇执笔、紧凑盲审与守恒终校**：由主力端主会话在干净上下文整篇成稿。外部 `--clean-room` 审查 `.tex` 时默认启用限长禁代写紧凑 Schema，硬卡 `description <= 160` 字、`evidence <= 200` 字与客观缺陷分类，防止异构模型代写散文造成文风传染。润色或改稿收口时运行 `cae_harness.py check-grounding --target paper.tex --diff-ref HEAD --strict --doc-hygiene`，硬核验科学数值（自动对齐 `1.23\times 10^{-4}` 与 `1.23e-4`）、定理环境与无空证明块 100% 守恒。他人处于同行评议保密期的未发表稿件严禁输入在线模型。
