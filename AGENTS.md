# 双环境多客户端配置仓库维护说明

本仓库 `Antigravity_Codex_ClaudeCode_DeepSeekHarness` 以 `template/` 为单一真源，采用“**四端对称一等主控 + 五层公理同构单向架构**”顶层设计。仓库统一维护科学计算、CAE 与高可靠系统软件工程使用的形式化公理与防伪验证器、本机四客户端适配模板以及多机动静提纯镜像器。核心实现仅依赖 Python 3.11+ 标准库（Windows 使用 `python -B -X utf8`，WSL2 与 Linux 使用 `python3 -B -X utf8`），业务课题仓库直接使用已安装的用户级配置，不复制上游模板。

## 四端对称一等主控与五层公理同构架构 (L0 ~ L4)

全仓架构同构于科学计算形式化公理系统（Lean 4 `cae-axioms`：`0 -> 1 -> (2M | 2E) -> 3`），建立严格的单向无环依赖（`L4 -> L3 -> L2 -> L1 -> L0`）。废除“单端主力、其余仅作备用”旧表述；Antigravity、Codex、Claude Code、DeepSeek Harness 四端任一端作为主会话均为**完全对称一等主控**（总端共用意图 $\Gamma_{\mathrm{共}}$ + 四端原生最佳实施 $\Delta_i$），100% 解耦临时 API 与特定模型。

### 架构分层映射对照表

| 架构层级 | 同构公理层 | 归属路径与核心模块 | 核心职责与设计边界 | 导入与依赖约束 (单向无环) |
| :--- | :--- | :--- | :--- | :--- |
| **L4: 顶层元更新统领层** | **2E 反身隔离 (`--profile core`) 与 D3 最小构造** | `install.py`<br>`cae_harness.py`<br>`fleet_profile(.local).json`<br>`fleet-evolve/` | 统领四端配置、能力画像与元更新自动发现 (`discover-models`)。四端对称一等主控治理。 | 允许单向调用 L3/L2/L1/L0。<br>严禁被下层（L0~L3）导入。 |
| **L3: 跨端编排与子代理层** | **2E 二.2 共享根拆解、P2+P5 异构独立通道与 R3 净室盲审** | `template/_shared/agents_spec.json`<br>`peer_agent.py`<br>`template/{agy,codex,claude}/agents/`<br>`ccswitch_admin.py` | 跨端对等工兵互调协议、口语模糊模型匹配、四档明确唤起模式 (`--preset <review\|clean\|work\|interactive>`)、`UGUARD_PEER_DEPTH=1` 单层防套娃、原子完工回执落盘与同端冗余卡片剔除。 | 允许单向调用 L2/L1/L0 及标准库。<br>严禁导入 L4。<br>严禁被 L0~L2 导入。 |
| **L2: 宿主生命周期微内核层** | **2E P2 抵抗有损压缩与 T1 载体物理隔离** | `template/user-guard/hooks/`<br>- `guards`: `status_guard`, `reply_repeat_guard`, `handoff_gate`<br>- `memory`: `session_context_loader`, `user_words`, `transcript_adapter`<br>- `mirror`: **`_lib/sync_mirror.py`** | 宿主生命周期挂载。外部命令单入口 `uguard_hook.py` 字节恒定（保护 Codex `trusted_hash`）；内聚为守卫门禁 (`guards`)、三源未压缩记忆 (`memory` $\le$ 8k 字符) 与云盘动静提纯镜像 (`mirror`) 三大正交子系统。 | 允许单向调用 L0 及标准库。<br>严禁导入 L3/L4。<br>与 L1 零耦合（不强依赖 L1 技能业务）。 |
| **L1: 科研领域技能与确定性防伪门禁层** | **1 & 2M 物理/数学定义与 2E 三.1.3 硬终端证书** | `template/user-guard/skills/cae-axioms/`<br>`template/user-guard/skills/cae-writing/`<br>`scripts/coverage_gate.py`<br>`scripts/release_gate.py`<br>`scripts/_harness/grounding.py` | 形式化公理机器（100% 冻结零改动）、学术写作三工件流程，以及独立静态防伪三件套（覆盖门禁、发版门禁、论文事实与数值守恒门禁）。零钩子耦合。 | 仅允许调用 L0 原语与标准库。<br>严禁导入 L2/L3/L4。 |
| **L0: 纯标准库安全原语底座** | **Layer 0 定义域守卫** | `hooks/_lib/uguard_core.py`<br>`hooks/_lib/fs_safety.py`<br>`hooks/_lib/process_guard.py`<br>`hooks/_lib/hook_io.py` | 纯 Python 3.11+ 标准库安全原语（路径规范化、安全读写、跨平台进程树级联终止、平台探测、禁区/UNC 校验基础函数）。零业务逻辑。 | 仅依赖 Python 标准库。<br>严禁导入 L1/L2/L3/L4。 |

## 四项核心技能职责

- [cae-axioms 技能](template/user-guard/skills/cae-axioms/SKILL.md)：核心冻结资产（`0 -> 1 -> (2M | 2E) -> 3` 单向分册、Lean 4 的四份兼容骨架、四份相继式签名模块及一个审计驱动，均无需 Mathlib，并保留签名哈希锁、`axiom_kernel.py` 带类型相继式核验与有限模型独立求值、兼容 `axiom_gate.py` 双档状态机及 `packet_replay` 净室复演）。
- [cae-harness 技能](template/user-guard/skills/cae-harness/SKILL.md)：第一层提供跨四端通用的 `coverage_gate.py`、`release_gate.py`、`check-grounding`（含论文科学数值与定理守恒门禁）及对称对等工兵 `peer_agent.py`。第二层提供轻量进程安全守护与微内核生命周期钩子，支持原子回执写入。
- [cae-writing 技能](template/user-guard/skills/cae-writing/SKILL.md)：提供“科学立意漏斗提纲 → 完整前提事实卡 → 干净上下文整篇执笔”三工件审写物理隔离流程、六体裁正向结构参考，以及紧凑禁代写净室盲读与回源事实守恒双轨核验，不注册常驻钩子。
- [fleet-evolve 技能](template/user-guard/skills/fleet-evolve/SKILL.md)：仅留本仓库巡检使用，不向业务课题客户端分发。

[fleet_profile.json](template/user-guard/skills/cae-harness/fleet_profile.json) 统一管理五个动态角色槽位（`orchestrator`、`math`、`code`、`review`、`fast`）、`native_agent_profiles`、`runtime_tunables`、`subscription_matrix` 与 `capability_ledger`。本机私有覆盖写入不进 Git 的同级 `fleet_profile.local.json`（安装、升级与 `--uninstall` 全流程自动保留）。只读代理语义收敛于 [agents_spec.json](template/_shared/agents_spec.json)。常驻文档不硬编码时期性模型名、静态日期或插件版本数字；版本以 `template/user-guard/plugin.json` 为唯一真源，演进历史记入 Git 与 `CHANGELOG.md`。

## 双机云盘动静分离与镜像提纯指导

双机或多端使用网络云盘同步课题与配置仓库时，必须严格遵守**动静分离**原则：
1. **私有状态与大缓存强制排除**：云盘同步忽略列表必须排除各客户端宿主内部私有动态工作目录及版本控制目录，避免双机并发写冲突、锁文件死锁与凭据泄露：
   - 排除：`.gemini/`、`.codex/`、`.claude/`、`.dsh/`、`.git/`、`node_modules/`、`__pycache__/`、`*.pyc`
2. **动静提纯镜像器 (`sync-mirror`)**：通过 `cae_harness.py sync-mirror` 提取只读快照汇聚至云盘同步目录：
   - `conversations/<machine_tag>/`：四端原始会话去噪提纯后的 Markdown 紧凑日志；
   - `artifacts/<machine_tag>/`：四端关键正式交付工件汇聚（图表、方案计划、导出脚本）；
   - `anchors_and_handoff/`：课题锚点（`.cae/project_anchors.md`）、`handoff/` 静态交接与学术写作规范；
   - `cc_switch/`：CC Switch 卡片架构脱敏只读快照（100% 抹除 Token/API Key 敏感字段）。
3. **实时增量导出**：生命周期单入口 `uguard_hook.py` 在 `SessionEnd` 或 `Stop` 事件时安全触发增量提纯（未配置云盘路径时 0 开销静默跳过）。

### 仓库三层切分与公开文档四级维护

| 层次 | 归属路径 | 维护与更新边界 |
| --- | --- | --- |
| 项目主体代码层 | `install.py`、`install.ps1`、`install.sh`、`template/user-guard/hooks/`（单入口 `uguard_hook.py`、精简微内核钩子与单向 `_lib/uguard_core.py`）、`template/_shared/agents_spec.json`、`cae_harness.py`、`coverage_gate.py`、`release_gate.py`、`peer_agent.py` 及 `cae-axioms/` 全部脚本与 `lean/`、`fleet_state.py`、`ccswitch_admin.py`、文档与 `tests/` | 受 Git、全量离线回归、跨平台 UTF-8 POSIX 字节序 `core_sha256` 校验锁及 `fleet_state.py` 结案双核子进程硬验约束；仅经明确批准的工程开发修改，且 `cae-axioms` 数学与验证语义冻结零削弱。 |
| 项目自更新层 | `fleet_profile.json`、`fleet_profile.local.json`（不进 Git）、`fleet-evolve`、`install.py --audit-upgrade` | 零写盘只读采集四端能力矩阵与演进信号，模型探测与推荐矩阵调整须用户审定。 |
| 分发给其他 Agent 的配置层 | 本机 `~/.gemini/config/plugins/user-guard/`、`~/.codex/`、`~/.claude/`、`~/.dsh/` | 声明式 `InstallPlan` 原子分发，`--uninstall` 精确剥离受管围栏并保留用户前后自定义规则与 `fleet_profile.local.json`。 |

公开文档按受众分四级维护，由 `cae_harness.py check-grounding --target . --strict --doc-hygiene` 校验受众边界、字节预算与词法一致性：

| 文档层级 | 唯一归属文件 | 目标读者与维护边界 |
| --- | --- | --- |
| T0 入口页 | `README.md` | 首次接触的科学计算与工程用户；严控字节预算，不堆砌内部私有函数名或底层钩子细节。 |
| T1 实战指南 | `docs/workflow-guide.md` | 日常研发工程师；承载本机对等工兵互调与防伪门禁实战流程、`handoff/` 静态云盘接力流程。 |
| T2 架构与运维 | `docs/architecture-and-hooks.md`、`template/user-guard/README.md` | 维护者与审计人员；说明两层解耦架构、唯一原语单源、超薄三端钩子、双模围栏安装与精确卸载。 |
| T3 规范与治理 | `AGENTS.md`、`rules/AGENTS.md`、各 `SKILL.md`、`CHANGELOG.md`、`LEGAL.md`、`SECURITY.md`、`CONTRIBUTING.md`、`CODE_OF_CONDUCT.md` | 面向代理执行的精简规则、命令参数约定与开源治理文件；版本历史仅记入 `CHANGELOG.md`。 |

`workspace_mode` 区分通用课题项目（`general_project`，可通过 `.cae/project_anchors.md` 声明核心数学总纲、已否决路线与现役数据批次）与上游配置仓库（`upstream_config_repo`，同时含 `install.py` 与 `template/user-guard/plugin.json`）。

## 双环境分发与四端适配职责

`install.py` 先完成符号链接校验与内存合并，再按“先写脚本与库 → 再提交注册表与策略 → 清理退役脚本与缓存”顺序落盘：

| 模式或选项 | 分发产物与零冲突适配边界 |
| --- | --- |
| `--app antigravity` | 同步 `~/.gemini/config/plugins/user-guard`（裁剪规则、3 项课题技能、只读代理与 4 事件单入口钩子），原生多代理免票直通，支持 `PLUGIN_DATA` 解耦，不动 `~/.gemini/GEMINI.md`。 |
| `--app codex` | 同步 `~/.codex/AGENTS.md`、`agents/*.toml`、单入口 5 事件钩子与 `_lib/`（策略落盘 `handoff/policy.json`，保持 `template/codex/hooks.json` 稳定以保护 `[hooks.state]` 信任哈希）及 3 项课题技能。 |
| `--app claude` | 同步 `~/.claude/CLAUDE.md`、硬化只读代理、单入口 5 事件钩子与 `_lib/` 及 3 项课题技能，`ccswitch_admin.py` 直连 `~/.cc-switch/cc-switch.db` 管理卡片。 |
| `--app dsh` | 同步 `~/.dsh/AGENTS.md`（写明 `native_file_sandbox` 与 `no_lifecycle_hooks`）与 3 项课题技能，不动 `.credentials.yaml`。 |

单入口调度器 `uguard_hook.py` 串联精简微内核的生命周期钩子。`session_context_loader.py` 与 `user_words.py` 负责会话三源记忆恢复（历轮用户原话、课题锚点与最近工兵原子回执）。`status_guard.py` 负责显式读写禁区（`deny_read_paths` 与 `deny_write_paths`）、跨机 UNC 拦截、受保护状态目录写锁、破坏性清盘拦截与 `git push` 或 `git tag` 确认。`reply_repeat_guard.py` 与 `handoff_gate.py` 分别负责空输出追回、漏弹卡提醒、长会话温和提醒与停机收口门禁。

## 本机探针、上游回归与发版硬门禁

```powershell
python -B -X utf8 install.py --probe-apps
python -B -X utf8 install.py --audit-upgrade
python -B -X utf8 install.py --dry-run --yes
python -B -X utf8 template/user-guard/skills/cae-harness/scripts/cae_harness.py check-grounding --target . --strict --doc-hygiene
python -B -X utf8 template/user-guard/skills/cae-axioms/scripts/axiom_kernel.py check-lean
python -B -X utf8 template/user-guard/skills/cae-axioms/scripts/axiom_gate.py check-lean --profile cae
python -B -X utf8 -m unittest discover -s tests -p "test_*.py"
```

涉及全局目录写入、推荐矩阵调整、跨版本 ABI 升级及 `git push` 或打标发版均须用户明确批准；推送至远端 `main` 后，必须待 `release_gate.py check --repo . --tag V<X.Y.Z>` 核验跨平台 CI 全绿且三处版本真源（`plugin.json`、`CHANGELOG.md`、`CITATION.cff`）一致后方可创建不可变标签。
