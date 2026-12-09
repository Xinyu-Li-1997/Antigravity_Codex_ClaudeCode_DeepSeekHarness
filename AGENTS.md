# 多客户端工程配置与静态核验仓库维护说明

本仓库 `Antigravity_Codex_ClaudeCode_DeepSeekHarness` 以 `template/` 为单一配置源文件，统一维护科学计算、CAE 与高可靠系统软件开发使用的工程规则、客户端生命周期钩子、跨客户端协作脚本、形式化公理与文稿静态核验工具以及多机云盘增量导出模块。核心实现仅依赖 Python 3.11+ 标准库（Windows 使用 `python -B -X utf8`，WSL2 与 Linux 使用 `python3 -B -X utf8`）；日常业务课题直接使用安装至用户主目录的配置，不向课题仓库复制上游模板。

## 多客户端配置结构与五层单向依赖（L0 ~ L4）

Antigravity、Codex、Claude Code、DeepSeek Harness 四个客户端共享同一套工程规则与静态校验器，研发人员可在任一客户端内独立推进课题，不绑定特定时期的模型名称或临时接口。全仓 Python 模块按 `L4 -> L3 -> L2 -> L1 -> L0` 建立单向无环依赖（对应 `cae-axioms` 中 `0 -> 1 -> (2M | 2E) -> 3` 的单向分层结构），由 AST 静态测试拦截下层反向导入上层模块：

| 代码层级 | 对应形式化分层 | 核心模块路径 | 模块职责与运行边界 | 导入约束（单向无环） |
| :--- | :--- | :--- | :--- | :--- |
| **L4: 配置分发与状态巡检层** | **2E 自更新隔离与最小构造** | `install.py`<br>`cae_harness.py`<br>`fleet_profile(.local).json`<br>`fleet-evolve/` | 四客户端配置安装与精确卸载、环境状态核查、本机可用模型探测（`discover-models`）与云盘导出命令行入口。 | 可单向调用 L0 至 L3。<br>禁止被 L0 至 L3 导入。 |
| **L3: 跨端协作与子代理卡片层** | **2E 独立通道交叉复核** | `template/_shared/agents_spec.json`<br>`peer_agent.py`<br>`template/{user-guard,codex,claude}/agents/`<br>`ccswitch_admin.py` | 复用本机登录态调用另一客户端（`--preset <review\|clean\|work\|interactive>`）、动态解析口语模型简称、`UGUARD_PEER_DEPTH=1` 单层调用深度限制、`.agents/subagent_receipts/` 原子回执写入与按端去重卡片生成。 | 可单向调用 L0 至 L2 与标准库。<br>禁止导入 L4，禁止被 L0 至 L2 导入。 |
| **L2: 客户端生命周期钩子层** | **2E 抗有损压缩与目录隔离** | `template/user-guard/hooks/`<br>- `guards`: `status_guard`, `reply_repeat_guard`, `handoff_gate`<br>- `memory`: `session_context_loader`, `user_words`, `transcript_adapter`<br>- `mirror`: `_lib/sync_mirror.py` | 挂载至客户端生命周期事件。外部单入口 `uguard_hook.py` 命令串保持恒定（保护 Codex `trusted_hash`）；承担目录与命令边界检查（`guards`）、$\le$ 8k 字符压缩上下文恢复（`memory`）及云盘增量导出（`mirror`）。 | 仅调用 L0 与标准库。<br>禁止导入 L1、L3 或 L4。 |
| **L1: 科研静态校验与专项技能层** | **1 与 2M 数学物理定义及证书核验** | `template/user-guard/skills/cae-axioms/`<br>`template/user-guard/skills/cae-writing/`<br>`scripts/coverage_gate.py`<br>`scripts/release_gate.py`<br>`scripts/_harness/grounding.py` | 冻结保护的形式化公理核验器、三阶段物理隔离写作规范，以及独立运行的算例覆盖校验、发版校验与文稿数值定理守恒校验。不挂载常驻钩子。 | 仅调用 L0 与标准库。<br>禁止导入 L2 至 L4。 |
| **L0: 标准库安全原语层** | **第 0 层定义域边界检查** | `hooks/_lib/uguard_core.py`<br>`hooks/_lib/fs_safety.py`<br>`hooks/_lib/process_guard.py`<br>`hooks/_lib/hook_io.py` | 纯标准库底层函数：路径规范化、防符号链接与外部硬链接的原子写入、跨平台进程树终止、钩子墙钟超时保护、读写禁区与跨机 UNC 路径判定。不含上层业务逻辑。 | 仅依赖 Python 标准库。<br>禁止导入 L1 至 L4。 |

## 四项技能职责划分

- [cae-axioms 技能](template/user-guard/skills/cae-axioms/SKILL.md)：冻结保护的形式化核验资产（包含 `0 -> 1 -> (2M | 2E) -> 3` 单向分册、零 Mathlib 依赖的四份 Lean 4 兼容骨架、四份相继式签名模块与内核审计驱动 `KernelAudit.lean`、`axiom_kernel.py` 带类型相继式核验与有限模型求值，以及兼容双档状态机 `axiom_gate.py` 与 `packet_replay` 独立复演）。
- [cae-harness 技能](template/user-guard/skills/cae-harness/SKILL.md)：提供跨四客户端与 CI 通用的 `coverage_gate.py`、`release_gate.py`、`check-grounding`（含 `.tex` 论文科学数值与定理量词守恒校验）、跨端调用脚本 `peer_agent.py`、本机模型探测 `discover-models` 与云盘只读导出 `sync-mirror`。
- [cae-writing 技能](template/user-guard/skills/cae-writing/SKILL.md)：提供“核心科学问题提纲 → 完整前提与图表事实清单 → 独立上下文连贯执笔”三阶段隔离流程、学术与软件技术文档双侧语体规范，以及配合 `--preset clean` 净室盲读与 `check-grounding` 的成稿校验，不注册常驻钩子。
- [fleet-evolve 技能](template/user-guard/skills/fleet-evolve/SKILL.md)：仅留本配置仓库开展客户端协议巡检与版本维护，不向业务课题宿主目录分发。

[fleet_profile.json](template/user-guard/skills/cae-harness/fleet_profile.json) 集中定义五类任务角色（`orchestrator`、`math`、`code`、`review`、`fast`）、`native_agent_profiles`、`runtime_tunables`、`subscription_matrix` 与 `capability_ledger`。本机私有配置写入同目录不进 Git 的 `fleet_profile.local.json`（安装、升级与 `--uninstall` 全程自动保留）。子代理卡片描述统一由 [agents_spec.json](template/_shared/agents_spec.json) 维护。常驻文档不硬编码时期性模型名、静态日期或版本号数字；当前版本以 `template/user-guard/plugin.json` 为唯一真源，变更历史记入 `CHANGELOG.md`。

## 多机云盘同步与缓存隔离规范

通过网络云盘在多台设备间同步课题或配置目录时，须隔离动态私有缓存与静态交付产物：
1. **排除客户端私有状态与版本控制目录**：云盘同步忽略列表须排除各客户端内部动态工作目录与 Git 仓库目录，避免多机并发文件锁冲突或本地凭据外泄：
   - 排除项：`.gemini/`、`.codex/`、`.claude/`、`.dsh/`、`.git/`、`node_modules/`、`__pycache__/`、`*.pyc`
2. **通过 `cae_harness.py sync-mirror` 导出只读快照**至云盘目录：
   - `conversations/`：四客户端原始会话日志剥离工具调用冗余信息后的精简 Markdown 记录；
   - `artifacts/`：四客户端产出的设计方案、图表与阶段补丁；
   - `anchors_and_handoff/`：课题基准声明（`.cae/project_anchors.md`）、`handoff/` 静态交接文件与技能规范副本；
   - `cc_switch/`：清除全部令牌与 API 密钥后的 `CC Switch` 供应商卡片结构快照。
3. **会话结束增量更新**：`uguard_hook.py` 在 `Stop` 或 `SessionEnd` 事件时按需触发增量导出（未配置云盘路径时直接跳过）。

## 维护边界与公开文档四级结构

| 组成部分 | 归属路径 | 修改与校验要求 |
| --- | --- | --- |
| 仓库主体代码与文档 | `install.py`、`install.ps1`、`install.sh`、`template/user-guard/hooks/`、`template/_shared/agents_spec.json`、`cae_harness.py`、`coverage_gate.py`、`release_gate.py`、`peer_agent.py`、`cae-axioms/` 全部脚本与 `lean/`、`fleet_state.py`、`ccswitch_admin.py`、说明文档与 `tests/` | 受 Git、全量离线单测、全追踪文件 `core_sha256` 校验锁及 `fleet_state.py` 双子进程复核保护；仅按明确批准的工程需求修改，且 `cae-axioms` 验证语义保持冻结。 |
| 配置巡检与能力基线 | `fleet_profile.json`、`fleet_profile.local.json`（不进 Git）、`fleet-evolve`、`install.py --audit-upgrade` | 只读探测四客户端版本与可用模型，调整推荐配置或运行阈值前须经用户确认。 |
| 客户端分发产物 | `~/.gemini/config/plugins/user-guard/`、`~/.codex/`、`~/.claude/`、`~/.dsh/` | 由 `install.py` 原子同步；`--uninstall` 仅剥离受管围栏与受管脚本，保留用户自定义规则与 `fleet_profile.local.json`。 |

公开文档按目标读者分为四级单源维护，不跨文档重复抄录细则，由 `cae_harness.py check-grounding --target . --strict --doc-hygiene` 校验受众边界、字节预算与词法一致性：

| 文档层级 | 唯一归属文件 | 目标读者与内容范围 |
| --- | --- | --- |
| T0 仓库首页 | `README.md` | 首次查阅的科学计算与工程研发人员；说明适用问题、安装步骤与基本工作流，控制篇幅不堆砌内部私有函数名。 |
| T1 使用指南 | `docs/workflow-guide.md` | 日常课题研发人员；提供四客户端斜杠命令与技能对照表、完整流体力学求解器课题示例、跨端调用与云盘交接流程。 |
| T2 架构与运维 | `docs/architecture-and-hooks.md`、`template/user-guard/README.md` | 维护者与代码审计人员；说明五层模块边界、单入口钩子协议、受管围栏合并卸载与供应商卡片管理。 |
| T3 规则与治理 | `AGENTS.md`、`rules/AGENTS.md`、各 `SKILL.md`、`CHANGELOG.md`、`LEGAL.md`、`SECURITY.md`、`CONTRIBUTING.md`、`CODE_OF_CONDUCT.md` | 面向代理执行的精简规则、命令行参数说明与开源治理声明；版本演进历史仅记入 `CHANGELOG.md`。 |

`workspace_mode` 自动区分通用课题目录（`general_project`，可通过 `.cae/project_anchors.md` 声明控制方程指标、已否决路线与现役数据批次）与上游配置仓库（`upstream_config_repo`，同时包含 `install.py` 与 `template/user-guard/plugin.json`）。

## 四客户端分发内容与隔离边界

`install.py` 先完成目标路径符号链接检查与内存规则合并，再按“先写脚本与基础库 → 再写配置与策略 → 最后清理退役脚本与同端冗余卡片”顺序写入磁盘：

| 安装目标 | 同步内容与隔离边界 |
| --- | --- |
| `--app antigravity` | 同步 `~/.gemini/config/plugins/user-guard`（按端裁剪规则、3 项课题技能、子代理卡片与 4 事件单入口钩子），支持 `PLUGIN_DATA` 状态目录解耦，不修改 `~/.gemini/GEMINI.md`。 |
| `--app codex` | 同步 `~/.codex/AGENTS.md`、`agents/*.toml`、5 事件单入口钩子与 `_lib/`（交接策略存放于 `handoff/policy.json`，保持 `template/codex/hooks.json` 字节不变以维持信任哈希）及 3 项课题技能。 |
| `--app claude` | 同步 `~/.claude/CLAUDE.md`、禁用写工具的只读子代理、5 事件单入口钩子与 `_lib/` 及 3 项课题技能，由 `ccswitch_admin.py` 管理 `~/.cc-switch/cc-switch.db` 供应商卡片。 |
| `--app dsh` | 同步 `~/.dsh/AGENTS.md`（适配内置 `plan`、`subagent`、`workflow`、`ask_user` 并注明 `native_file_sandbox` 与 `no_lifecycle_hooks`）及 3 项课题技能，不触碰 `.credentials.yaml`。 |

## 本地静态核验与发版前检查

```powershell
python -B -X utf8 install.py --probe-apps
python -B -X utf8 install.py --audit-upgrade
python -B -X utf8 install.py --dry-run --yes
python -B -X utf8 template/user-guard/skills/cae-harness/scripts/cae_harness.py check-grounding --target . --strict --doc-hygiene
python -B -X utf8 template/user-guard/skills/cae-axioms/scripts/axiom_kernel.py check-lean
python -B -X utf8 template/user-guard/skills/cae-axioms/scripts/axiom_gate.py check-lean --profile cae
python -B -X utf8 -m unittest discover -s tests -p "test_*.py"
```

写入宿主机全局目录、调整模型推荐表、跨次版本升级编译环境以及执行 `git push` 或打标签发版均须先经用户明确批准；代码推送至远端 `main` 后，须待 `release_gate.py check --repo . --tag V<X.Y.Z>` 核验远端跨平台 CI 全部通过且三处版本号（`plugin.json`、`CHANGELOG.md`、`CITATION.cff`）一致后，方可创建不可变发布标签。
