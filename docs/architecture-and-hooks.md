# 架构设计、共有生命周期钩子与运维参考

本说明面向维护者和审计人员，围绕“**四端对称一等主控 + 五层公理同构单向架构（`L0 ~ L4`）**”阐明各层模块边界、单入口微内核生命周期钩子、对等工兵调度、云盘动静分离提纯镜像以及受管围栏安装与精确卸载契约。安装说明见[仓库入口](../README.md)，日常课题调用示例见[工作流指南](workflow-guide.md)。

![固定机制层、动态配置层与双通道派工架构](assets/architecture-overview.svg)

## 一、五层公理同构单向架构（`L0 ~ L4`）与模块分工

核心实现仅依赖 Python 3.11+ 标准库。全仓模块严格同构于形式化公理体系 `cae-axioms`（`0 -> 1 -> (2M | 2E) -> 3`），建立由 Python `ast` 静态门禁（`tests/test_v60_ast_layering_offline.py`）机械守护的 `L4 -> L3 -> L2 -> L1 -> L0` 单向无环依赖（且 `L2` 与 `L1` 零反向耦合）：

1. **L0 纯标准库安全原语底座（同构 Layer 0 定义域守卫）**：
   - 全仓基础安全原语统一收敛于 [uguard_core.py](../template/user-guard/hooks/_lib/uguard_core.py)，涵盖符号链接与 Windows 重解析点判定，以及拒绝外部硬链接的原子写盘（兼容云盘 `.tmp.driveupload` 与 `.tmp.drivedownload` 暂存硬链接）。跨平台咨询文件锁在 Windows 下展开 `8.3` 短路径后，将配置与云盘锁统一映射至 `%LOCALAPPDATA%/user-guard/locks/`。其余原语涵盖严格 LF（`0x0A`）分帧 JSONL 读取、`fleet_profile.local.json` 覆盖合并、`hook_safety` 夹紧与 UTF-8 POSIX 字节序路径排序。
   - `fs_safety.py`、`hook_io.py`（`PreToolUse` `8 MiB` 载荷上限与 `handoff/policy.json` 校验）及 `process_guard.py`（事件墙钟自保护，正常输出前原子 `disarm()`，超时写出兜底 JSON 后直接 `os._exit()`）均仅依赖标准库与 `uguard_core.py`。
2. **L1 科研领域技能与确定性防伪门禁层（同构 Layer 1 & 2M 与硬终端证书）**：
   - 100% 冻结保护的形式化公理机器 [cae-axioms](../template/user-guard/skills/cae-axioms/SKILL.md)、三工件隔离学术写作规范 [cae-writing](../template/user-guard/skills/cae-writing/SKILL.md)，以及独立纯标准库静态防伪三件套：[coverage_gate.py](../template/user-guard/skills/cae-harness/scripts/coverage_gate.py)、[release_gate.py](../template/user-guard/skills/cae-harness/scripts/release_gate.py) 与 `_harness/`（`grounding.py`、`upstream_audit.py`、`config.py`、`catalog.py`、`_uguard.py`）。零钩子耦合。
3. **L2 宿主生命周期微内核层（同构 Layer 2E 抵抗有损压缩与载体物理隔离）**：
   - 外部唯一单入口 [uguard_hook.py](../template/user-guard/hooks/uguard_hook.py) 命令串字节恒定（保护 Codex `[hooks.state]` 信任哈希），单文件均控制在 45 KB 以内，内聚为三大子域：
     - **守卫子域（`guards`）**：[status_guard.py](../template/user-guard/hooks/status_guard.py)、[reply_repeat_guard.py](../template/user-guard/hooks/reply_repeat_guard.py) 与 [handoff_gate.py](../template/user-guard/hooks/handoff_gate.py)。
     - **记忆子域（`memory`）**：[session_context_loader.py](../template/user-guard/hooks/session_context_loader.py)、[user_words.py](../template/user-guard/hooks/user_words.py) 与 `_lib/transcript_adapter.py`（含 Codex SQLite / `sessions/` rollout 回读与 `UserPromptSubmit` 增量记录，压缩后三源恢复总长不超过 8,000 字符）及 `_lib/adaptive_policy.py`。
     - **镜像子域（`mirror`）**：`_lib/sync_mirror.py`，仅依赖标准库与 L0，负责四端会话去噪 Markdown 导出、顶层工件汇聚、课题资产拷贝与 `CC Switch` 100% 抹除密钥快照。
4. **L3 跨端编排与子代理层（同构 Layer 2E 共享根拆解与异构独立通道）**：
   - [agents_spec.json](../template/_shared/agents_spec.json) 同源定义 `readonly-*` 只读代理与按端去重的 `peer-*` 对等工兵卡片（统一 LF 换行）。[peer_agent.py](../template/user-guard/skills/cae-harness/scripts/peer_agent.py) 提供动态四端真实模型解析、`--preset <review|clean|work|interactive>`、`UGUARD_PEER_DEPTH=1` 单层防套娃与 `.agents/subagent_receipts/` 原子回执。[ccswitch_admin.py](../template/claude/ccswitch_admin.py) 直连本地 SQLite 管理卡片。
5. **L4 顶层元更新统领层（同构 Layer 2E 反身隔离与最小构造）**：
   - [install.py](../install.py)、[cae_harness.py](../template/user-guard/skills/cae-harness/scripts/cae_harness.py)（含 `discover-models` 与 `sync-mirror` CLI 调度）、[fleet_profile.json](../template/user-guard/skills/cae-harness/fleet_profile.json) 及上游专属状态机 [fleet_state.py](../template/user-guard/skills/fleet-evolve/scripts/fleet_state.py)。

`workspace_mode` 依据工作区或祖先目录是否同时包含 `install.py` 与 `template/user-guard/plugin.json`，自动区分 `upstream_config_repo`（上游配置仓）与 `general_project`（通用课题仓）。独立运行的 `fleet_state.py` 在通用目录未传 `--repo` 时返回 `not_upstream_config_repo`（退出码 `2`）。

## 二、四端对称配置源与两阶段可用性探测

Antigravity、Codex、Claude Code、DeepSeek Harness 四端任一端作为主会话均为完全对称一等主控（共享根意图 $\Gamma_{\mathrm{共}}$ + 各端原生最佳实施 $\Delta_i$）。可用性探测分为两类零写盘只读入口：

1. **顶层元更新闭环（`fleet-evolve` + `discover-models`）**：依次执行 `cae_harness.py discover-models` 与 `install.py --audit-upgrade` 采集本机四端真实模型缓存、CLI 版本与协议演进信号，结合主控联网核对四家官方最新发行说明，经 1 次原生提问卡交由用户拍板后，单向编译刷新 `fleet_profile(.local).json`、四端主配置与子代理卡片。
2. **运行期动态模型解析**：`peer_agent.py` 在离线零硬编码前提下实时读取 `fleet_profile(.local).json`、`~/.codex/models_cache.json`、`~/.cc-switch/cc-switch.db`、Claude `settings.json`、Antigravity 本地缓存与 DSH 配置。解析过程自动跳过 Codex `ultra` 派生挡位，未知新模型名原样安全透传并在回执记录 `actual_model`。

`fleet_profile.json` 的核心配置分区如下（测试可用 `CAE_FLEET_PROFILE` 与 `CAE_FLEET_PROFILE_LOCAL` 隔离覆盖）：

| 配置分区 | 核心键名 | 工程作用 |
| --- | --- | --- |
| `symmetric_master_clients` 与 `roles` | 四端对称主控声明、`orchestrator`、`math`、`code`、`review`、`fast` | 声明四端一等主控地位，动态管理五个角色槽位、推荐家族词与推理挡位 |
| `native_agent_profiles` | 四端主模型家族、`native_modes`、子代理机制与钩子协议 | 描述各端原生多代理能力，区分 DSH 的 `no_lifecycle_hooks` 与 `native_file_sandbox` |
| `client_catalog_rules` | `alias_map`、`family_priority`、`workhorse_families`、`fast_tags`、`blocked_auto_tokens` | 提供与时期具体模型版本号解耦的家族优先级、别名表与自动选型过滤规则 |
| `client_capability_baselines` | `tested_cli_version`、`adapted_hook_events`、`adapted_native_modes`、`probe_watch_signals` | 维护四端协议与模式基线，驱动 `--audit-upgrade` 只读探针与演进信号检测 |
| `subscription_matrix` | 客户端启停开关、模型上下文窗口、`lightweight` 标记与配额方案 | `enabled: false` 全局跳过；本机私有覆盖写入同级 `fleet_profile.local.json` |
| `runtime_tunables` | `cloud_sync_dir`、`machine_tag`、`compaction_recovery`、`handoff_thresholds`、`loop_guards` | 管理云盘提纯镜像目标、三源压缩恢复预算（$\le 8,000$ 字符）、温和交接阈值、钩子墙钟上限与读写禁区 |

## 三、三端单入口微内核钩子与对等执行边界

![会话确认、压缩恢复与完成核验流程](assets/lifecycle-and-verification.svg)

### 1. 四阶段生命周期事件与各端协议契约

| 防护阶段 | 对应入口与核心机制 |
| --- | --- |
| **会话首轮与压缩恢复** | `uguard_hook.py` 驱动 `session_context_loader.py`：主会话及无 `USER_INPUT` 子代理首秒单次幂等注入 `.cae/project_anchors.md`（净室深度下严格零注入）；压缩或恢复后从 JSONL 轨迹、Codex SQLite / `sessions/` rollout 或增量原话记录置顶恢复三源上下文（用户原话 + 主对话进展与课题锚点 + `.agents/subagent_receipts/` 与同端子代理摘要，总长 $\le 8,000$ 字符） |
| **新指令提交时** | `uguard_hook.py` 驱动 `handoff_gate.py` 识别交接与 `/goal` 取消口令，在 Codex 与 Claude 首轮 `UserPromptSubmit`（保持 `hooks.json` 零字节改动）单次注入课题锚点，并增量持久化用户原话供无轨迹场景回溯 |
| **工具执行前** | `uguard_hook.py` 驱动 `status_guard.py` 与 `handoff_gate.py`：执行纯内存跨机 UNC 拦截（豁免代码转义字面量）、fail-closed `deny_read_paths` 与 `deny_write_paths`、清盘命令与无 `--no-pager` 分页 Git 命令拦截、`git push`/`tag` 显式授权核验，以及可信 `/teamwork` 单项目子目录写绑定；同端原生子代理与 `peer_agent.py` 免票直通 |
| **回合结束与会话收尾** | `uguard_hook.py` 先零开销旁路触发 `sync_mirror` 增量提纯（未配置 `cloud_sync_dir` 瞬时跳过），再执行 `handoff_gate.py` 与 `reply_repeat_guard.py`：深度解析嵌套 `message.content` 块与 `CORTEX_STEP_TYPE_*` 工具步，单次追回纯思考空正文、R3.6 测试失败谎报与末尾漏弹提问卡（Antigravity `Stop` 严格输出 `protojson` 双键 `{"decision": "continue", "reason": ...}` 并识别 `continuationActive`，Claude 与 Codex 输出顶层 `{"decision": "block", "reason": ...}`） |

| 客户端 | 全局目录与宿主协议边界 |
| --- | --- |
| **Antigravity** (`agy`) | 同步至 `~/.gemini/config/plugins/user-guard`（不含 `fleet-evolve` 与同端 `peer-agy.md`）；4 类事件走 `uguard_hook.py`，不动 `~/.gemini/GEMINI.md` |
| **Codex** (`codex`) | 同步至 `~/.codex`（不含同端 `peer-codex.toml`）；`hooks.json` 5 类事件每事件 1 个 `uguard_hook.py` 进程，策略仅落 `hooks/state/handoff/policy.json`（切换 `advisory` 与 `enforce` 不改写 `hooks.json` 字节，保护 `[hooks.state]` 信任哈希） |
| **Claude Code** (`claude`) | 同步至 `~/.claude`（不含同端 `peer-claude.md`）；向 `settings.json` 合并 5 类单进程 `uguard_hook.py` 事件并同步 `ccswitch_admin.py`；只读代理通过 `disallowedTools`、`permissionMode: dontAsk` 与 `maxTurns` 平台硬化 |
| **DeepSeek Harness** (`dsh`) | 以受管围栏同步裁剪版 `~/.dsh/AGENTS.md` 与三项课题技能，不动 `.credentials.yaml`；如实标明 `no_lifecycle_hooks` 与 `native_file_sandbox` |

会话轨迹与授权记录的完整性依赖操作系统隔离；Codex 在 `UserPromptSubmit` 登记的显式发布授权复核用户来源、回合、仓库、远端、引用与提交，每项发布动作仅消费一次，详细建标预检方法见 [fleet-evolve 发版规程](../template/user-guard/skills/fleet-evolve/SKILL.md#发版标签与外部公共标识核验)。

## 四、离线事实核验、论文守恒门禁与安全输入预算

### 1. 零黑名单事实核验、文档卫生与论文数值定理守恒门禁（`check-grounding`）

- **词法事实核验（`--strict`）**：扫描源码、配置、`.lean`、`.bib` 与 `NOTICE` 构建标识符、CLI 选项、精确字节容量与双字词干集合，覆盖 `.md`、`.tex`、`.rst` 与 `.svg`，拦截无依据参数、伪文件名与伪阈值。
- **通用文档卫生（`--doc-hygiene`）与论文模式（`--mode paper`）**：常规检查涵盖断连图件（`broken_local_media_ref`）、无证明空壳定理（`unproved_theorem_shell`）与同行空形式化环境（`empty_formal_environment`）。工具同时校验计数失步、超长句、连续斜杠串、跨 3 份及以上文档复读、T0 入口页字节预算与 SVG 排版几何。`--mode paper` 额外拦截文稿残留的测试脚本名、用户主目录与内部审计标签。
- **科学数值与定理量词守恒（`--before` / `--diff-ref`）**：对常用长度单位按精确十进制值换算，绑定数学赋值、标签与表头归属，硬阻断科学数值增删、正负号翻转、$10^k$ 指数偏移及定理全称/存在量词漂移；合规更新算例数据可显式传 `--allow-diff-updates`。

### 2. 单分片安全输入预算公式

设 `input_budget_safety_ratio` 为安全系数 $\alpha$，$W_{\text{selected}}$ 为模型声明窗口，$p_{\text{eff}}$ 为有效窗口百分比（缺省 `100`），$W_{\text{compact}}$ 为自动压缩上限（未设上限时取 $C_{\text{plan}} = W_{\text{eff}}$），单次任务安全输入预算按下式核算：

$$
W_{\text{eff}} = \left\lfloor W_{\text{selected}} \times \frac{p_{\text{eff}}}{100} \right\rfloor, \quad C_{\text{plan}} = \min(W_{\text{eff}},\, W_{\text{compact}}), \quad B_{\text{input}} = \left\lfloor \alpha C_{\text{plan}} \right\rfloor
$$

## 五、受管围栏声明式安装、上游维护与精确卸载

### 1. 双模围栏规则同步、`InstallPlan` 提交序与零写盘体检

- **分发前预检与原子落盘**：对选中客户端先完成符号链接检查、规则合并预演与目标校验，再按“先写脚本与库 → 再提交注册表与策略 → 最后清理退役脚本、同端冗余卡片与缓存”顺序落盘。
- **受管范围与自定义保留**：Codex、Claude 和 DSH 依据 `<!-- user-guard:managed:start -->` 与 `<!-- user-guard:managed:end -->` 定位受管段，无损保留前置与后置自定义正文、UTF-8 BOM 及换行；各端全程保留不进 Git 的 `fleet_profile.local.json`。
- **零写盘 `--audit-upgrade` 双轨报告**：运维阻断轨（`summary.recommended_actions`）决定 `summary.all_aligned` 状态。该轨道涵盖四端配置同步（`sync_antigravity_plugin`、`sync_codex`、`sync_claude`、`sync_dsh`）、模型默认项同步（`sync_codex_model_defaults`、`sync_claude_model_defaults`）与 `review_codex_hook_trust` 检查。演进信号轨（`summary.evolution_signals`）独立提示协议与能力更新，不影响日常对齐状态。

### 2. 上游维护（`fleet-evolve`）与结案双核子进程硬验

`fleet_state.py` 将核心路径按 UTF-8 的 POSIX 相对路径字节序排列，计算含根级治理文件的 `core_sha256`。重启更新依次经过 `record-pass1`、`verify-pass2` 及 `clear --verified --readback-done`，并先核对活跃 `AWAITING_MASTER_RELOAD` Pass 2 重启锁及损坏状态文件。结案时在文件锁内先运行文档事实与卫生检查，成功后再为 `axiom_kernel.py check-lean` 和 `axiom_gate.py check-lean --profile cae` 各启动独立子进程。`readback_verified` 仅在整组检查通过并核对仓库摘要后置真。

### 3. 全链路自动脱敏与 CC Switch 卡片管理

`install.py --audit-upgrade`、`cae_harness.py` 与 `sync_mirror.py` 自动擦除用户主目录名、私网 IPv4 与 IPv6 地址、API Key、带凭据 URL、令牌前缀与私钥。Claude Code 默认同步 `~/.claude/ccswitch_admin.py`（直连 SQLite 数据库 `~/.cc-switch/cc-switch.db`），常用命令如下（Windows 使用 `python -B -X utf8` 与反斜杠，WSL2 与 Linux 使用 `python3 -B -X utf8` 与 `/`；两侧均保留双引号内的 `$HOME`）：

```powershell
python -B -X utf8 "$HOME\.claude\ccswitch_admin.py" status
python -B -X utf8 "$HOME\.claude\ccswitch_admin.py" switch-card "<目标卡片名称>" --dry-run
```

### 4. 交接模式切换与受管围栏精确卸载

- **切换或关闭长会话交接门禁**：在 `advisory` 与 `enforce` 间切换仅更新 `hooks/state/handoff/policy.json`，保持 `hooks.json` 与 `settings.json` 字节不变；切至 `off` 时一并移除托管交接事件：
  ```powershell
  python -B -X utf8 install.py --app codex --codex-handoff-mode off
  python -B -X utf8 install.py --app claude --claude-handoff-mode off
  ```
- **精确卸载**：`install.py --uninstall` 先完整预检，再移除可证明受管的资产，完整保留围栏外正文、未知钩子辅助模块与 `fleet_profile.local.json`：
  ```powershell
  python -B -X utf8 install.py --uninstall --dry-run
  python -B -X utf8 install.py --uninstall
  ```

## 六、冻结保护的形式化公理内核与纯核 Lean 4 校验架构

[cae-axioms](../template/user-guard/skills/cae-axioms/SKILL.md) 作为跨所有 Agent 通用的形式化核心资产完整冻结保护，零常驻钩子，全部模块纳入 `install.py` 四端分发与 `fleet_state.py` `core_sha256` 校验。

![按需公理审查与硬状态机架构](assets/axiom-machine-architecture.svg)

1. **正交单向无环公理分册**：严守 `frozen (0, 1) -> evolving (2M | 2E) -> project (3)` 拓扑（[layer0-sequent-kernel.md](../template/user-guard/skills/cae-axioms/references/layer0-sequent-kernel.md)、[layer1-math-computation.md](../template/user-guard/skills/cae-axioms/references/layer1-math-computation.md)、[layer2m-rational-mechanics.md](../template/user-guard/skills/cae-axioms/references/layer2m-rational-mechanics.md)、[layer2e-epistemology-reflexive.md](../template/user-guard/skills/cae-axioms/references/layer2e-epistemology-reflexive.md) 与 [layer-citations.md](../template/user-guard/skills/cae-axioms/references/layer-citations.md)）。
2. **带类型相继式新核与兼容双档状态机**：[axiom_kernel.py](../template/user-guard/skills/cae-axioms/scripts/axiom_kernel.py) 执行静态类型检查、端口复合与受信有限模型独立求值（输出 `VERIFIED_IN_FINITE_MODEL`、`REFUTED_BY_COUNTERMODEL` 或 `REFUTED_DEPENDENCY`），并支持项目 Lean 4 证明定理绑定（编译审计通过输出 `KERNEL_VERIFIED`）。[axiom_gate.py](../template/user-guard/skills/cae-axioms/scripts/axiom_gate.py) 完整保留 `core` 与 `cae` 双档案卷、双哈希精准失效、ROM 判据、`portfolio` 与净室 `packet_replay` 强绑定验签。
3. **Lean 4 标准模块与内核重放**：`lean/` 下有四份兼容骨架和四份相继式签名模块，均仅依赖 Lean 核心库，第九个文件 `KernelAudit.lean` 为审计驱动。静态预检封堵 `sorry`、`sorryAx`、`admit`、`axiom`、`unsafe`、`native_decide` 及自定义记号。启用 `--run-lean` 时在隔离目录执行 `Kernel.Environment.replay` 并审计 `collectAxioms` 闭包，四份兼容骨架的黄金哈希锁分别覆盖 139 条公开定理的类型、44 项定义体和 17 项归纳类型。
