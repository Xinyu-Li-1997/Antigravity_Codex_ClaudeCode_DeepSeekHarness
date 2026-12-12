# 多客户端工程配置与静态核验仓库维护说明

本仓库 `Antigravity_Codex_ClaudeCode_DeepSeekHarness` 以 `template/` 为单一配置源文件，统一维护科学计算、CAE 与高可靠系统软件开发使用的工程规则、客户端生命周期钩子、跨客户端协作脚本、形式化公理与文稿静态核验工具以及多机云盘增量导出模块。核心实现仅依赖 Python 3.11+ 标准库（Windows 使用 `python -B -X utf8`，WSL2 与 Linux 使用 `python3 -B -X utf8`）；日常业务课题直接使用安装至用户主目录的配置，不向课题仓库复制上游模板。

## 多客户端配置结构与五层单向依赖（L0 ~ L4）

Antigravity、Codex、Claude Code、DeepSeek Harness 四个客户端共享同一套工程规则与静态校验器，研发人员可在任一客户端内独立推进课题，不绑定特定时期的模型名称或临时接口。L4 负责分发与巡检，L3 负责客户端适配。L1 与 L2 彼此独立，均以 L0 作为基础。数学分册与软件依赖分别维护，由 AST 静态测试拦截下层反向导入上层模块：

| 软件层级 | 受管模块 | 依赖范围与维护职责 |
| --- | --- | --- |
| L4 配置分发与状态巡检 | `install.py`、`cae_harness.py`、`fleet-evolve/` | 可调用 L0 至 L3。维护配置安装、手动巡检、模型发现、课题工具入口和重启复核 |
| L3 跨端协作与适配 | `peer_agent.py`、`packet_review.py`、`ccswitch_admin.py` 及代理规格 | 可调用 L0 至 L2。按端核对权限与技能设置，限制跨端调用深度，保存执行回执 |
| L2 生命周期钩子 | `uguard_hook.py`、会话加载、目录权限、交接提醒、答复检查与镜像模块 | 仅调用同层与 L0。保持外部入口命令稳定，按客户端和模型限制恢复篇幅，不将历史正文写入界面告警 |
| L1 科研与发布核验 | `cae-axioms/`、`cae-writing/`、`coverage_gate.py`、`release_gate.py` 与文稿检查 | 仅调用同层与 L0。各项核验按需独立运行，不挂载为常驻钩子 |
| L0 基础库 | `uguard_core.py`、`fs_safety.py`、`process_guard.py`、`hook_io.py`、`action_grants.py`、`grant_git.py` | 仅依赖同层和标准库。处理路径、链接、原子写入、授权与进程保护 |

软件层级不决定数学命题的适用范围。数学分册、课题对象证明及独立复演的证据要求见 [公理核验规范](template/user-guard/skills/cae-axioms/SKILL.md)。

## 四项技能职责划分

- [cae-axioms 技能](template/user-guard/skills/cae-axioms/SKILL.md)：冻结保护的形式化核验资产（包含 `0 -> 1 -> (2M | 2E) -> 3` 单向分册、零 Mathlib 依赖的四份 Lean 4 兼容骨架、四份相继式签名模块与内核审计驱动 `KernelAudit.lean`、`axiom_kernel.py` 带类型相继式核验与有限模型求值，以及兼容双档状态机 `axiom_gate.py` 与 `packet_replay` 独立复演）。
- [cae-harness 技能](template/user-guard/skills/cae-harness/SKILL.md)：提供跨四客户端与 CI 通用的 `coverage_gate.py`、`release_gate.py`、`check-grounding`（含 `.tex` 论文科学数值与定理量词守恒校验）、跨端调用脚本 `peer_agent.py`、本机模型探测 `discover-models` 与云盘只读导出 `sync-mirror`。
- [cae-writing 技能](template/user-guard/skills/cae-writing/SKILL.md)：提供“核心科学问题提纲 → 完整前提与图表事实清单 → 独立上下文连贯执笔”三阶段隔离流程、学术与软件技术文档双侧语体规范，按需使用受支持的 `--preset clean` 组合审读，并以 `check-grounding` 检查成稿，不注册常驻钩子。
- [fleet-evolve 技能](template/user-guard/skills/fleet-evolve/SKILL.md)：仅在上游仓库手动使用。每次手动要求全量扫描或全面更新时，先按技能规程执行 `install.py --full-scan`，核对四家载体、运行环境与未验证项。实施更新后按同一范围复扫。不得以单侧 `--audit-upgrade` 替代全量检查。

[fleet_profile.json](template/user-guard/skills/cae-harness/fleet_profile.json) 集中定义五类任务角色（`orchestrator`、`math`、`code`、`review`、`fast`）、`native_agent_profiles`、`runtime_tunables`、`subscription_matrix` 与 `capability_ledger`。本机私有配置写入同目录不进 Git 的 `fleet_profile.local.json`（安装、升级与 `--uninstall` 全程自动保留）。子代理卡片描述统一由 [agents_spec.json](template/_shared/agents_spec.json) 维护。常驻文档不硬编码时期性模型名、静态日期或版本号数字；当前版本以 `template/user-guard/plugin.json` 为唯一真源，变更历史记入 `CHANGELOG.md`。

## 多机云盘同步与缓存隔离规范

通过网络云盘在多台设备间同步课题或配置目录时，须隔离动态私有缓存与静态交付产物：
1. **排除客户端私有状态与版本控制目录**：云盘同步忽略列表须排除各客户端内部动态工作目录与 Git 仓库目录，避免多机并发文件锁冲突或本地凭据外泄：
   - 排除项：`.gemini/`、`.codex/`、`.claude/`、`.dsh/`、`.git/`、`node_modules/`、`__pycache__/`、`*.pyc`
2. **按课题导出**。使用 `cae_harness.py sync-mirror` 将文本资料按设备、环境与课题目录摘要隔离。默认只处理课题范围。扩大到用户目录历史或供应商卡片前须明确选择范围。保密性由授权与内容复核共同保证。
3. **会话结束增量更新**。已配置同步目标时，钩子按需处理当前会话与课题基准。完整交接流程与输出范围以使用指南为准。

## 维护边界与公开文档四级结构

| 组成部分 | 归属路径 | 修改与校验要求 |
| --- | --- | --- |
| 仓库主体代码与文档 | `install.py`、`install.ps1`、`install.sh`、`template/user-guard/hooks/`、`template/_shared/agents_spec.json`、`cae_harness.py`、`coverage_gate.py`、`release_gate.py`、`peer_agent.py`、`cae-axioms/` 全部脚本与 `lean/`、`fleet_state.py`、`ccswitch_admin.py`、说明文档与 `tests/` | 受 Git、全量离线单测、全部跟踪文件 `core_sha256` 校验锁及 `fleet_state.py` 双子进程复核保护；仅按明确批准的工程需求修改，且 `cae-axioms` 验证语义保持冻结。 |
| 配置巡检与能力基线 | `fleet_profile.json`、`fleet_profile.local.json`（不进 Git）、`fleet-evolve`、`install.py --full-scan`、`install.py --audit-upgrade` | 只读探测四客户端版本与可用模型，调整推荐配置或运行阈值前须经用户确认。 |
| 客户端分发产物 | `~/.gemini/config/plugins/user-guard/`、`~/.codex/`、`~/.claude/`、`~/.dsh/` | 由 `install.py` 逐文件原子更新。`--uninstall` 仅剥离受管围栏与受管脚本，保留用户自定义规则与 `fleet_profile.local.json`。 |

公开文档按目标读者分为四级单源维护，不跨文档重复抄录细则，由 `cae_harness.py check-grounding --target . --strict --doc-hygiene` 校验受众边界、字节预算与词法一致性：

| 文档层级 | 唯一归属文件 | 目标读者与内容范围 |
| --- | --- | --- |
| T0 仓库首页 | `README.md` | 首次查阅的科学计算与工程研发人员；说明适用问题、安装步骤与基本工作流，控制篇幅不堆砌内部私有函数名。 |
| T1 使用指南 | `docs/workflow-guide.md` | 日常课题研发人员；提供四客户端斜杠命令与技能对照表、完整流体力学求解器课题示例、跨端调用与云盘交接流程。 |
| T2 架构与运维 | `docs/architecture-and-hooks.md`、`template/user-guard/README.md` | 维护者与代码审计人员；说明五层模块边界、单入口钩子协议、受管围栏合并卸载与供应商卡片管理。 |
| T3 规则与治理 | `AGENTS.md`、`rules/AGENTS.md`、各 `SKILL.md`、`CHANGELOG.md`、`LEGAL.md`、`SECURITY.md`、`CONTRIBUTING.md`、`CODE_OF_CONDUCT.md` | 面向代理执行的精简规则、命令行参数说明与开源治理声明；版本演进历史仅记入 `CHANGELOG.md`。 |

`workspace_mode` 自动区分通用课题目录（`general_project`，可通过 `.cae/project_anchors.md` 声明控制方程指标、已否决路线与现役数据批次）与上游配置仓库（`upstream_config_repo`，同时包含 `install.py` 与 `template/user-guard/plugin.json`）。

## 四客户端分发内容与隔离边界

`install.py` 先检查目标路径并生成各端安装计划，再更新受管文件、合并规则与配置，并按归属清单处理退役文件。操作中断后须逐端核查已有变更。

| 安装目标 | 同步内容与隔离边界 |
| --- | --- |
| `--app antigravity` | 同步 `~/.gemini/config/plugins/user-guard`（按端裁剪规则、3 项课题技能、子代理卡片与 4 事件单入口钩子），支持 `PLUGIN_DATA` 状态目录解耦，不修改 `~/.gemini/GEMINI.md`。 |
| `--app codex` | 同步 `~/.codex/AGENTS.md`、`agents/*.toml`、默认 5 事件单入口钩子与 `_lib/`（交接策略存放于 `handoff/policy.json`，保持 `template/codex/hooks.json` 字节稳定，信任记录与实际哈希验证分别核对）及 3 项课题技能。 |
| `--app claude` | 同步 `~/.claude/CLAUDE.md`、禁用写工具的只读子代理、默认 5 事件单入口钩子与 `_lib/` 及 3 项课题技能，由 `ccswitch_admin.py` 管理 `~/.cc-switch/cc-switch.db` 供应商卡片。 |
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
