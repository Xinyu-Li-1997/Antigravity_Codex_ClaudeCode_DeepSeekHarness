# 架构设计、生命周期钩子与运维参考

本文面向维护者与需要了解底层机制的工程师，说明全仓五层单向代码结构（`L0 ~ L4`）、三客户端共用的单入口生命周期钩子、跨客户端调用协议、云盘状态隔离同步机制以及受管围栏的安装与精确卸载约定。快速安装步骤见[仓库首页](../README.md)，日常课题使用方法见[使用指南](workflow-guide.md)。

![五层单向依赖结构、生命周期钩子与跨客户端调用机制](assets/architecture-overview.svg)

## 一、五层单向代码结构（`L0 ~ L4`）与模块职责

核心实现仅依赖 Python 3.11+ 标准库。全仓模块自顶向下按 `L4 -> L3 -> L2 -> L1 -> L0` 建立严格的单向无环依赖（与 `cae-axioms` 中 `0 -> 1 -> (2M | 2E) -> 3` 的依赖拓扑一致），由离线单元测试 `tests/test_v60_ast_layering_offline.py` 静态解析导入语句，禁止底层模块反向导入上层脚本，保持生命周期钩子启动轻量：

1. **L0 标准库安全基础层（仅依赖 Python 标准库）**：
   - 基础安全函数统一收拢于 [uguard_core.py](../template/user-guard/hooks/_lib/uguard_core.py)，涵盖符号链接与 Windows 重解析点判定、拒绝外部硬链接的原子文件写入（兼容云盘 `.tmp.driveupload` 与 `.tmp.drivedownload` 同步暂存硬链接）以及展开 Windows `8.3` 短路径后映射至本地锁目录 `%LOCALAPPDATA%/user-guard/locks/`。该模块同时提供按 LF（`0x0A`）逐行读取 JSONL、合并 `fleet_profile.local.json` 并收紧 `hook_safety` 上限，以及按 UTF-8 POSIX 字节序排列路径。
   - 同级的 `fs_safety.py`、`hook_io.py`（限制 `PreToolUse` 输入载荷不超过 `8 MiB` 并校验 `handoff/policy.json`）与 `process_guard.py`（提供钩子事件墙钟超时自保护，正常输出前执行 `disarm()`，超时写出安全默认 JSON 后直接调用 `os._exit()`）均仅依赖标准库与 `uguard_core.py`。
2. **L1 静态校验脚本与领域技能层（无钩子依赖，仅调用 L0）**：
   - 包含冻结保护的形式化公理核验技能 [cae-axioms](../template/user-guard/skills/cae-axioms/SKILL.md)、审写分离学术与技术写作规范 [cae-writing](../template/user-guard/skills/cae-writing/SKILL.md)，以及跨四客户端与 CI 通用的三项静态校验工具：[coverage_gate.py](../template/user-guard/skills/cae-harness/scripts/coverage_gate.py)、[release_gate.py](../template/user-guard/skills/cae-harness/scripts/release_gate.py) 与 `_harness/`（`grounding.py`、`upstream_audit.py`、`config.py`、`catalog.py`、`_uguard.py`）。
3. **L2 宿主生命周期钩子层（仅调用 L0，不导入 L1 至 L4）**：
   - 对外通过唯一单入口脚本 [uguard_hook.py](../template/user-guard/hooks/uguard_hook.py) 调度，命令字符串保持恒定（避免改动 `hooks.json` 影响 Codex `[hooks.state]` 信任哈希）。5 份顶层事件处理脚本单个文件体积均控制在 45 KB 以内，共享支撑模块位于 `_lib/`，内部按三项职责划分：
     - **访问与交付检查（`guards`）**：[status_guard.py](../template/user-guard/hooks/status_guard.py)、[reply_repeat_guard.py](../template/user-guard/hooks/reply_repeat_guard.py) 与 [handoff_gate.py](../template/user-guard/hooks/handoff_gate.py)。
     - **上下文恢复（`memory`）**：[session_context_loader.py](../template/user-guard/hooks/session_context_loader.py)、[user_words.py](../template/user-guard/hooks/user_words.py)、`_lib/transcript_adapter.py`（支持读取 JSONL 轨迹、Codex 本地 SQLite 数据库、`sessions/` 会话记录及 `UserPromptSubmit` 增量记录，压缩后恢复总长不超过 8,000 字符）与 `_lib/adaptive_policy.py`。
     - **云盘摘要导出（`mirror`）**：`_lib/sync_mirror.py`，过滤四端原始会话中的工具调用噪声并导出 Markdown 摘要，汇总关键交付文件、课题基准声明与隐去密钥后的 `CC Switch` 卡片结构快照。
4. **L3 跨客户端调用与子代理卡片层**：
   - [agents_spec.json](../template/_shared/agents_spec.json) 同源维护三张 `readonly-*` 只读审查代理与按端去重的 `peer-*` 跨端协助卡片（统一采用 LF 换行）。[peer_agent.py](../template/user-guard/skills/cae-harness/scripts/peer_agent.py) 支持 `--preset <review|clean|work|interactive>` 四档调用预设、本机缓存模型动态解析、`UGUARD_PEER_DEPTH=1` 单层调用深度限制与 `.agents/subagent_receipts/` 原子回执写入。[ccswitch_admin.py](../template/claude/ccswitch_admin.py) 直连本地 SQLite 数据库管理 Claude 供应商卡片。
5. **L4 安装体检与配置维护层**：
   - 包含统一安装脚本 [install.py](../install.py)、校验与工具入口 [cae_harness.py](../template/user-guard/skills/cae-harness/scripts/cae_harness.py)（含 `discover-models` 与 `sync-mirror` 子命令）、公共配置文件 [fleet_profile.json](../template/user-guard/skills/cae-harness/fleet_profile.json) 及上游仓库专用状态管理脚本 [fleet_state.py](../template/user-guard/skills/fleet-evolve/scripts/fleet_state.py)。

`workspace_mode` 依据当前目录或祖先目录是否同时包含 `install.py` 与 `template/user-guard/plugin.json`，自动区分 `upstream_config_repo`（上游配置仓库）与 `general_project`（通用业务课题仓库）。在通用课题目录未指定 `--repo` 直接调用 `fleet_state.py` 时，脚本返回 `not_upstream_config_repo`（退出码 `2`）。

## 二、公共配置结构与本机模型自动探测

Antigravity、Codex、Claude Code 与 DeepSeek Harness 四个客户端均可独立作为主工作区使用。模型与客户端能力通过两类零写盘只读方式获取：

1. **配置仓库升级巡检（`fleet-evolve` 与 `discover-models`）**：维护上游配置时依次执行 `cae_harness.py discover-models` 与 `install.py --audit-upgrade`，只读采集本机四端版本号、已缓存模型清单与协议演进信号，结合官方发行说明并经交互选择组件由用户确认后，更新配置文件与代理卡片。
2. **运行时本机模型动态解析**：`peer_agent.py` 不硬编码特定时期的模型标识，运行时只读合并 `fleet_profile(.local).json`、`~/.codex/models_cache.json`、`~/.cc-switch/cc-switch.db`、Claude `settings.json`、Antigravity 本地缓存与 DSH 配置。解析 Codex 模型时默认跳过后台自动派生的 `ultra` 挡位，未收录的新模型名原样透传并在回执 `actual_model` 字段记录。

`fleet_profile.json` 主要配置分区如下（离线测试可通过环境变量 `CAE_FLEET_PROFILE` 与 `CAE_FLEET_PROFILE_LOCAL` 指定隔离文件）：

| 配置分区 | 核心键名 | 工程用途 |
| --- | --- | --- |
| `symmetric_master_clients` 与 `roles` | 四客户端列表、`orchestrator`、`math`、`code`、`review`、`fast` | 声明四端对等地位，集中维护五类任务角色的推荐模型系列与推理挡位 |
| `native_agent_profiles` | 各端主模型系列、`native_modes`、子代理机制与钩子协议 | 记录各客户端原生交互模式，标明 DSH 的 `no_lifecycle_hooks` 与 `native_file_sandbox` |
| `client_catalog_rules` | `alias_map`、`family_priority`、`workhorse_families`、`fast_tags`、`blocked_auto_tokens` | 定义简称映射、模型系列优先级及自动匹配时需跳过的复合或待退役标识 |
| `client_capability_baselines` | `tested_cli_version`、`adapted_hook_events`、`adapted_native_modes`、`probe_watch_signals` | 维护四客户端已验证版本与命令基线，供 `--audit-upgrade` 检查文档覆盖与新特性信号 |
| `subscription_matrix` | 客户端启停开关、模型上下文窗口、`lightweight` 标记与配额类型 | 设为 `enabled: false` 即全局跳过；本机私有覆盖写入同级不进 Git 的 `fleet_profile.local.json` |
| `runtime_tunables` | `cloud_sync_dir`、`machine_tag`、`compaction_recovery`、`handoff_thresholds`、`loop_guards` | 管理云盘导出目录、压缩恢复字符预算（≤ 8,000 字符）、长会话交接阈值、钩子超时上限与目录访问限制 |

## 三、单入口生命周期钩子与客户端接入边界

![会话初始化、上下文压缩恢复、云盘导出与交付核验流程](assets/lifecycle-and-verification.svg)

### 1. 四类生命周期阶段与执行逻辑

| 生命周期阶段 | 调度入口与处理机制 |
| --- | --- |
| **会话初始化与压缩恢复** | `uguard_hook.py` 调用 `session_context_loader.py`：新会话首轮自动加载一次 `.cae/project_anchors.md`（净室调用深度下不注入）；会话发生压缩或恢复后，从 JSONL 轨迹、Codex SQLite 数据库、`sessions/` 会话记录或增量指令记录中提取历轮用户指令、主会话进展与课题基准声明、以及 `.agents/subagent_receipts/` 与同端子代理摘要（总长不超过 8,000 字符）恢复至上下文开头 |
| **用户提交新指令时** | `uguard_hook.py` 调用 `handoff_gate.py` 识别交接与取消 `/goal` 指令；在 Codex 与 Claude 首轮 `UserPromptSubmit` 时加载一次课题基准声明（无需改动 `hooks.json`），并增量保存用户指令副本供压缩后检索 |
| **工具调用执行前** | `uguard_hook.py` 调用 `status_guard.py` 与 `handoff_gate.py`：在内存中拦截未授权跨机 UNC 路径（豁免代码字符串转义字面量）、严格阻断 `deny_read_paths` 与 `deny_write_paths`、拦截破坏性清盘命令与无 `--no-pager` 的分页 Git 命令、核验 `git push` 或 `git tag` 的显式授权，并将 `/teamwork` 写操作绑定在目标课题子目录内 |
| **回合结束与会话关闭** | `uguard_hook.py` 先以非阻塞方式触发 `sync_mirror` 增量导出（未配置 `cloud_sync_dir` 时直接跳过），随后执行 `handoff_gate.py` 与 `reply_repeat_guard.py`：解析嵌套消息块与工具步骤，对纯思考无可见正文、测试失败却声称全部通过、以及末尾提出决策问题却遗漏交互选择组件的情形提醒补正一次（Antigravity 输出 `protojson` 双键 `{"decision": "continue", "reason": ...}`，Claude 与 Codex 输出 `{"decision": "block", "reason": ...}`） |

| 客户端 | 全局配置目录与宿主协议边界 |
| --- | --- |
| **Antigravity** (`agy`) | 同步至 `~/.gemini/config/plugins/user-guard`（不含 `fleet-evolve` 与同端 `peer-agy.md`）；4 类事件统一经 `uguard_hook.py` 调度，不改动 `~/.gemini/GEMINI.md` |
| **Codex** (`codex`) | 同步至 `~/.codex`（不含同端 `peer-codex.toml`）；`hooks.json` 5 类事件各启动 1 个 `uguard_hook.py` 进程，交接模式独立存放在 `hooks/state/handoff/policy.json`（切换 `advisory` 与 `enforce` 时不改动 `hooks.json` 字节，保护 `[hooks.state]` 信任哈希） |
| **Claude Code** (`claude`) | 同步至 `~/.claude`（不含同端 `peer-claude.md`）；向 `settings.json` 合并 5 类 `uguard_hook.py` 事件并同步 `ccswitch_admin.py`；只读代理通过 `disallowedTools`、`permissionMode: dontAsk` 与 `maxTurns` 限制写权限 |
| **DeepSeek Harness** (`dsh`) | 按受管围栏同步 `~/.dsh/AGENTS.md` 与三项课题技能，不改动 `.credentials.yaml`；对齐内置 `plan`、`/goal`、`/compact`、`subagent`、`workflow` 与 `ask_user`，如实标明 `no_lifecycle_hooks` 与 `native_file_sandbox` |

Codex 主会话在 `UserPromptSubmit` 登记的发布授权会核对用户来源、回合、目标仓库、远端、引用与提交哈希，单次授权仅放行一次发布动作，建标预检命令见 [fleet-evolve 发版规程](../template/user-guard/skills/fleet-evolve/SKILL.md#发版标签与外部公共标识核验)。

## 四、文档与论文一致性校验及输入长度预算

### 1. 词法依据核验、文档规范与论文数值定理一致性校验（`check-grounding`）

- **词法事实核验（`--strict`）**：扫描仓库源码、配置、`.lean`、`.bib` 与 `NOTICE` 构建标识符、命令行选项、容量数值与词干索引，检查 `.md`、`.tex`、`.rst` 与 `.svg`，拦截无源码依据的参数名、路径名与定量阈值。
- **文档排版规范（`--doc-hygiene`）与论文模式（`--mode paper`）**：常规检查涵盖断连本地图件（`broken_local_media_ref`）、缺少证明过程的空定理环境（`unproved_theorem_shell`）、同行空形式化环境（`empty_formal_environment`）、引导句声明数量与紧邻列表或表格行数不符、过长补丁句、连续斜杠并列串、跨 3 份及以上文档重复段落、入口页字节上限与 SVG 几何越界碰撞。`--mode paper` 进一步拦截论文文稿中残留的测试脚本名、本机个人目录与内部检查标签。
- **论文改稿数值与定理量词比对（`--before` 或 `--diff-ref`）**：对米、厘米、毫米、英寸等常用长度单位按精确十进制换算，绑定数学赋值、标签与表头归属，自动拦截改稿前后的科学数值增删、正负号翻转、指数阶偏移（如 $10^k$ ）与定理全称及存在量词变更；确因更新实验数据修改数值时，可显式传入 `--allow-diff-updates`。

### 2. 单次任务安全输入长度预算

设 `input_budget_safety_ratio` 为安全系数 $\alpha$ ， $W_{\text{selected}}$ 为模型声明上下文窗口， $p_{\text{eff}}$ 为有效窗口百分比（缺省 `100`）， $W_{\text{compact}}$ 为客户端自动压缩上限（无独立上限时取 $C_{\text{plan}} = W_{\text{eff}}$ ），单次任务安全输入上限按下式计算：

$$
W_{\text{eff}} = \left\lfloor W_{\text{selected}} \times \frac{p_{\text{eff}}}{100} \right\rfloor, \quad C_{\text{plan}} = \min(W_{\text{eff}},\, W_{\text{compact}}), \quad B_{\text{input}} = \left\lfloor \alpha C_{\text{plan}} \right\rfloor
$$

## 五、受管围栏声明式安装、上游维护与精确卸载

### 1. 受管围栏合并、写入顺序与零写盘体检

- **预检与分步写入**：`install.py` 先对目标路径执行符号链接检查与内存规则合并预演，随后按“先写入脚本与共享库 → 再提交注册表配置与策略文件 → 最后清理退役脚本与同端重复卡片”的顺序执行磁盘更新。
- **受管区段与自定义保留**：Codex、Claude 与 DSH 规则文件均以 `<!-- user-guard:managed:start -->` 与 `<!-- user-guard:managed:end -->` 界定受管区段，保留围栏前后用户自定义正文、原有 UTF-8 BOM 与换行格式，并全程保留同级 `fleet_profile.local.json`。
- **零写盘 `--audit-upgrade` 双轨输出**：配置同步建议列入 `summary.recommended_actions`，直接决定 `summary.all_aligned` 状态。该列表涵盖 `sync_antigravity_plugin`、`sync_codex`、`sync_claude`、`sync_dsh`、默认模型同步 `sync_codex_model_defaults`、`sync_claude_model_defaults` 及 `review_codex_hook_trust`。客户端新版协议提示单独列入 `summary.evolution_signals`，不干扰日常同步判定。

### 2. 上游维护状态机（`fleet-evolve`）与结案双进程自检

`fleet_state.py` 将仓库追踪文件按 UTF-8 POSIX 相对路径字节序排列并计算统一的 `core_sha256`。涉及主客户端重启的维护依次经过 `record-pass1`、`verify-pass2` 与 `clear --verified --readback-done`，并在写入前检查是否存在活跃 `AWAITING_MASTER_RELOAD` Pass 2 重启锁及损坏状态文件。结案时在文件锁内先运行文档事实与排版检查，通过后再分别启动独立子进程运行 `axiom_kernel.py check-lean` 与 `axiom_gate.py check-lean --profile cae`，全部通过并核对仓库摘要后方可将 `readback_verified` 置为真。

### 3. 自动隐私脱敏与 CC Switch 供应商卡片管理

`install.py --audit-upgrade`、`cae_harness.py` 与 `sync_mirror.py` 自动隐去本机用户名路径、内网 IPv4 与 IPv6 地址、API Key、带凭据 URL、访问令牌与私钥文本。Claude Code 默认同步 `~/.claude/ccswitch_admin.py`（直连 SQLite 数据库 `~/.cc-switch/cc-switch.db`），常用命令如下（Windows 使用 `python -B -X utf8` 与反斜杠，WSL2 与 Linux 使用 `python3 -B -X utf8` 与 `/`；两侧均保留双引号内的 `$HOME`）：

```powershell
python -B -X utf8 "$HOME\.claude\ccswitch_admin.py" status
python -B -X utf8 "$HOME\.claude\ccswitch_admin.py" switch-card "<目标卡片名称>" --dry-run
```

### 4. 交接模式切换与受管配置精确卸载

- **切换或关闭长会话交接提醒**：在 `advisory` 与 `enforce` 间切换仅更新 `hooks/state/handoff/policy.json`，保持 `hooks.json` 与 `settings.json` 字节不变；切换为 `off` 时一并移除受管交接事件：
  ```powershell
  python -B -X utf8 install.py --app codex --codex-handoff-mode off
  python -B -X utf8 install.py --app claude --claude-handoff-mode off
  ```
- **精确卸载**：`install.py --uninstall` 先完成完整预检，再移除确属本工具管理的脚本、卡片与围栏内规则，保留围栏外用户正文、自建钩子脚本与 `fleet_profile.local.json`：
  ```powershell
  python -B -X utf8 install.py --uninstall --dry-run
  python -B -X utf8 install.py --uninstall
  ```

## 六、形式化公理核验内核与纯核 Lean 4 校验

[cae-axioms](../template/user-guard/skills/cae-axioms/SKILL.md) 作为跨客户端通用的形式化公理核验模块保持冻结保护，不注册常驻钩子，随 `install.py` 分发至四客户端并纳入 `fleet_state.py` 的 `core_sha256` 校验。

![形式化公理核验内核与状态机结构](assets/axiom-machine-architecture.svg)

1. **单向无环公理分册**：遵循 `frozen (0, 1) -> evolving (2M | 2E) -> project (3)` 单向依赖（[layer0-sequent-kernel.md](../template/user-guard/skills/cae-axioms/references/layer0-sequent-kernel.md)、[layer1-math-computation.md](../template/user-guard/skills/cae-axioms/references/layer1-math-computation.md)、[layer2m-rational-mechanics.md](../template/user-guard/skills/cae-axioms/references/layer2m-rational-mechanics.md)、[layer2e-epistemology-reflexive.md](../template/user-guard/skills/cae-axioms/references/layer2e-epistemology-reflexive.md) 与 [layer-citations.md](../template/user-guard/skills/cae-axioms/references/layer-citations.md)）。
2. **带类型相继式核验与双档状态机**：[axiom_kernel.py](../template/user-guard/skills/cae-axioms/scripts/axiom_kernel.py) 执行静态类型检查、接口复合与有限模型独立求值（输出 `VERIFIED_IN_FINITE_MODEL`、`REFUTED_BY_COUNTERMODEL` 或 `REFUTED_DEPENDENCY`），并支持绑定项目 Lean 4 证明文件（编译审计通过输出 `KERNEL_VERIFIED`）。[axiom_gate.py](../template/user-guard/skills/cae-axioms/scripts/axiom_gate.py) 保留 `core` 与 `cae` 双档状态机、双哈希局部失效、降阶模型判据、`portfolio` 与净室 `packet_replay` 验签。
3. **纯核 Lean 4 签名模块与内核重放**：`lean/` 目录下包含四份兼容骨架、四份相继式签名模块及审计驱动 `KernelAudit.lean`，均仅依赖 Lean 标准核心库。静态预检拦截 `sorry`、`sorryAx`、`admit`、`axiom`、`unsafe`、`native_decide` 与自定义记号；启用 `--run-lean` 时在隔离临时目录执行 `Kernel.Environment.replay` 并检查 `collectAxioms` 公理闭包，四份兼容骨架通过黄金哈希锁固定 139 条公开定理类型、44 项定义体与 17 项归纳类型。
