# 面向科学计算与工程研发的多客户端配置与验证工具

[![DOI](https://img.shields.io/badge/DOI-10.5281%2Fzenodo.24293507-blue.svg)](https://doi.org/10.5281/zenodo.24293507)
[![CI](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/actions/workflows/ci.yml/badge.svg)](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness)](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/releases)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B_stdlib-3776AB.svg)](install.py)

本仓库面向 **CAE、计算流体力学**（**CFD**）、**有限元分析**（**FEA**）、**偏微分方程**（**PDE**）**数值求解器、高性能计算**（**HPC**）与高可靠系统软件工程，仅依赖 Python 3.11+ 标准库（可选配合本地 Lean 4 编译器），从单一配置模板源提供两方面能力：

1. **多客户端统一配置与自动化验证（Windows、WSL2 与 Linux）**：为 **Google Antigravity**（`agy`）、**OpenAI Codex**（`codex`）、**Claude Code**（`claude`）与 **DeepSeek Harness**（`dsh`）同步共用工程规范、单入口生命周期钩子、只读审查代理与命令行静态校验脚本。四个客户端地位对等，日常研发可在任一客户端中独立推进，也可按需通过 `peer_agent.py` 复用本机已认证账号调用另一客户端协助推导或交叉复核，不修改各客户端内置技能与状态数据库。
2. **多机云盘状态隔离与会话摘要同步**：云盘客户端忽略四端庞大的私有缓存目录与 `.git/`，防止多机并发访问引发文件锁冲突或凭据外泄；通过 `cae_harness.py sync-mirror` 按设备、运行环境和课题分开导出会话摘要、基准及交接文本，供应商卡片单独选择，配合课题内 `handoff/` 目录支持跨主机连续工作。

> **独立开源提示**：本项目为个人独立开源适配工具，与上述各厂商及第三方工具链无官方关联或背书，全部内容按现状提供；使用前请查阅 [LEGAL.md](LEGAL.md)。

快速跳转：[安装与基本使用流程](#一安装与基本使用流程) · [多客户端配置与跨端协作](#二多客户端配置与跨端协作) · [核心模块与单向分层结构](#三核心模块与单向分层结构) · [文档导航与目录结构](#四文档导航与目录结构) · [资助致谢与开源许可](#五资助致谢english-overview-与开源许可)

## 一、安装与基本使用流程

> **执行前提示**：安装、卸载或切换 Claude 供应商配置会更新用户主目录下的客户端配置文件，正式执行前请先使用预览选项核对目标路径并做好备份，详见 [LEGAL.md](LEGAL.md)。

1. **同步本机客户端配置**（Windows 使用 `python -B -X utf8`，WSL2 与 Linux 使用 `python3 -B -X utf8`）：

   ```powershell
   python -B -X utf8 install.py --dry-run --yes   # 1. 只读预览拟更新的配置文件路径（不写入磁盘）
   python -B -X utf8 install.py                   # 2. 同步配置至本机已安装的客户端目录
   python -B -X utf8 install.py --audit-upgrade   # 3. 只读检查各客户端配置同步状态
   ```

   安装脚本分发配置与技能，客户端程序由各自的发行渠道更新。**无需向业务课题仓库复制模板文件**。同时在 Windows 与 WSL2 环境开发时，请在两侧分别执行一次；Codex 首次安装钩子后，需在交互终端执行一次 `/hooks` 确认信任。

2. **课题目录日常使用三步流程**（完整流体求解器课题示例见 [使用指南](docs/workflow-guide.md#三二维可压缩流动求解器课题应用示例)）：
   - **声明课题基准**：在业务课题根目录创建 `.cae/project_anchors.md`，用三行写明控制方程与精度指标、已排除的技术路线及当前有效数据批次号。新开会话首轮与长对话压缩恢复时会自动加载该声明。
   - **启动客户端开展研发**：在任一客户端中使用原生交互命令推进工作（如 Antigravity 的 `/grill-me` 与 `/plan`、Codex 的 `/plan` 与 `$cae-*`、Claude 的 `/plan` 与 `/cae-*`、DSH 的 `plan` 与 `/goal`）；需引入异源模型做独立复核时，通过 `peer_agent.py --preset <review|clean|work|interactive>` 发起跨端调用。
   - **运行静态校验脚本**：交付算例前运行 `coverage_gate.py` 校验实验矩阵与图件完整性；修订技术文档或 `.tex` 论文后运行 `cae_harness.py check-grounding` 核对术语依据、科学数值与定理条件一致性。

3. **云盘摘要导出与受管配置卸载**：
   - 在云盘客户端忽略列表中排除四端私有隐藏目录与版本库目录后，执行 `cae_harness.py sync-mirror` 即可向云盘目录导出精简会话记录与交付文件副本。
   - 卸载时先运行 `python -B -X utf8 install.py --uninstall --dry-run` 预览，确认后去掉 `--dry-run` 即可精确移除受管插件、钩子与规则受管区段，完整保留用户自定义规则、`fleet_profile.local.json`、MCP 服务与客户端原有设置。

## 二、多客户端配置与跨端协作

选择模型前可运行 `cae_harness.py discover-models`，核对当前操作系统实际发现的命令行程序、模型目录与供应商配置。需要最新型号时先行预演，按[使用指南](docs/workflow-guide.md#四按需协作)核实目标。安装器默认保留已有模型偏好。

![四客户端配置、跨端协助调用与底层校验概览](docs/assets/user-panorama-overview.svg)

### 1. 四客户端适配形态与交互能力

| 客户端 | 全局配置路径与接入边界 | 原生交互能力与跨端受调定位 |
| --- | --- | --- |
| **Antigravity** (`agy`) | `~/.gemini/config/plugins/user-guard`（4 事件单入口钩子，不改动 `GEMINI.md`） | 原生提供 `/grill-me`、`/plan`、`/teamwork`、`/swarm`、`/boost`、`run_workflow` 与 `/goal`；亦可通过 `peer_agent.py --target agy` 响应跨端调用 |
| **Codex** (`codex`) | `~/.codex`（5 事件钩子，交接策略独立存储以保持 `hooks.json` 信任哈希不变） | 原生支持 `/plan`、`/review`、`spawn_agent`、`$cae-*` 技能调用与系统级 `sandbox`；按需指定模型与推理强度，适用于离散推导与代码审查 |
| **Claude Code** (`claude`) | `~/.claude`（5 事件钩子、只读权限约束代理与 `ccswitch_admin.py`） | 原生支持 `/plan`、`/cae-*` 技能斜杠命令、`Agent` 与 `--worktree`；跨端受调时复用本机认证状态，适用于跨多文件的长上下文审查与重构 |
| **DeepSeek Harness** (`dsh`) | `~/.dsh`（受管规则区段、三项课题技能与原生文件沙箱，当前无外部钩子） | 原生提供 `plan` 模式、`/goal`、`/compact`、`subagent`、`workflow` 与 `ask_user` 交互组件；跨端受调时适用于代数验算与独立复核 |
| **云盘同步与交接区** | `sync-mirror` 云盘导出目录与课题内 `handoff/` 目录 | 存放会话摘要、课题基准声明和已核查的交接文本，支持跨主机连续工作 |

### 2. 典型研发与验证场景

| 应用场景 | 执行方式 | 验证与安全机制 |
| --- | --- | --- |
| **单客户端内常规开发与调试** | 直接使用当前客户端原生命令与自带子代理推进 | 免外部审批手续；大规模多模块改造前调用交互选择组件确认执行范围，生命周期钩子保护工作区目录边界 |
| **跨客户端独立审查或专项协助** | 按需运行 `peer_agent.py --preset <review\|clean\|work\|interactive>` | 按本机能力检查参数组合，限制单层跨端调用深度，执行结束后向 `.agents/subagent_receipts/` 原子写入 JSON 回执 |
| **算例整理与学术论文撰写修订** | 先由 `coverage_gate.py` 校验数据与图件，再按 `cae-writing` 分三阶段独立成稿 | `check-grounding --mode paper` 校验改稿前后的科学数值、单位换算与定理量词一致性，防止润色引入数值偏差 |
| **开源版本发布预检** | 推送代码至远端主干并待跨平台 CI 完成后运行 `release_gate.py` | 自动核对三处版本号一致、标签唯一且远端 Windows 与 Linux 测试矩阵全部通过后，方可创建正式版本标签 |

![课题日常研发与配置仓库维护的工作区隔离流程](docs/assets/user-and-evolution-flow.svg)

## 三、核心模块与单向分层结构

全仓代码以 `template/` 为唯一源文件，自顶向下遵循 `L4 -> L3 -> L2 -> L1 -> L0` 五层单向依赖（由离线 AST 单元测试静态校验，确保底层生命周期钩子不反向导入上层复杂模块）：

| 模块与代码层级 | 作用范围 | 主要职责 | 参考文档 |
| --- | --- | --- | --- |
| **共用工程规则（`R0-R11`）** | 四客户端通用 | 规定数值容差与收敛阶约束、子代理结论原文行号复核、目录读写访问限制与公开内容脱敏 | [全局规则模板](template/user-guard/rules/AGENTS.md) |
| **L0 安全基础库与 L1 校验脚本** | 四客户端 + CI | `coverage_gate.py` 校验实验矩阵与图件；`check-grounding` 校验文档事实与论文数值一致性；`release_gate.py` 校验发布条件 | [校验与跨端规程](template/user-guard/skills/cae-harness/SKILL.md) |
| **L2 单入口生命周期钩子** | 有钩子三端自动运行 | 单事件仅启动一个 `uguard_hook.py` 进程：执行目录访问控制、压缩后恢复关键上下文、会话结束时增量触发 `sync-mirror` | [架构与钩子说明](docs/architecture-and-hooks.md) |
| **L3 跨客户端调用与子代理卡片** | 四客户端互调 | `peer_agent.py` 复用本机认证状态提供四档调用预设；同源生成 `readonly-*` 只读代理与按端去重的 `peer-*` 跨端卡片 | [使用指南](docs/workflow-guide.md) · [代理规格源](template/_shared/agents_spec.json) |
| **L4 安装与巡检入口** | 按需调用 | `install.py` 负责配置同步、体检与卸载；`cae-writing` 提供审写分离规范；`cae-axioms` 提供带类型相继式核验与纯核 Lean 4 校验 | [写作规范](template/user-guard/skills/cae-writing/SKILL.md) · [公理核验](template/user-guard/skills/cae-axioms/SKILL.md) |

公共角色与运行参数集中维护于 [fleet_profile.json](template/user-guard/skills/cae-harness/fleet_profile.json)，本机私有配置可写入同目录不纳入版本控制的 `fleet_profile.local.json`（升级与卸载全程保留）。

![形式化公理核验内核与状态机结构](docs/assets/axiom-machine-architecture.svg)

## 四、文档导航与目录结构

| 查阅内容 | 对应文档 |
| --- | --- |
| **日常研发指南：四客户端命令与技能调用对照表、二维流动求解器课题完整示例、跨端调用与云盘同步** | [科学计算与工程研发使用指南](docs/workflow-guide.md) |
| **架构与运维参考：五层单向依赖边界、单入口生命周期钩子、受管围栏安装与卸载、CC Switch 卡片管理** | [架构设计、生命周期钩子与运维参考](docs/architecture-and-hooks.md) |
| **专项技能说明：静态校验与跨端调用、审写分离学术与技术写作、形式化公理核验、配置仓库维护** | [cae-harness](template/user-guard/skills/cae-harness/SKILL.md) · [cae-writing](template/user-guard/skills/cae-writing/SKILL.md) · [cae-axioms](template/user-guard/skills/cae-axioms/SKILL.md) · [fleet-evolve](template/user-guard/skills/fleet-evolve/SKILL.md) |
| **模板目录索引、维护约定、版本更新日志、时间戳记录与开源合规文件** | [模板索引](template/user-guard/README.md) · [维护说明](AGENTS.md) · [更新日志](CHANGELOG.md) · [时间戳说明](.timestamps/README.md) · [LEGAL.md](LEGAL.md) · [SECURITY.md](SECURITY.md) · [CONTRIBUTING.md](CONTRIBUTING.md) · [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) |

```text
Antigravity_Codex_ClaudeCode_DeepSeekHarness/
├── README.md, AGENTS.md, CHANGELOG.md  # 项目概览、仓库维护说明与版本演进记录
├── LICENSE, NOTICE, CITATION.cff       # Apache License 2.0 许可证、归属声明与学术引用元数据
├── LEGAL.md, SECURITY.md               # 商标免责边界、合规使用说明与安全漏洞私密报告政策
├── CONTRIBUTING.md, CODE_OF_CONDUCT.md # 贡献者原创声明（DCO）流程与社区行为准则
├── install.py, install.ps1, install.sh # 四客户端配置同步、零写盘体检与按围栏精确卸载脚本
├── docs/                               # 日常使用指南、五层架构与钩子参考文档及 6 张架构流程图
├── template/
│   ├── _shared/                        # 只读审查代理与跨端协助卡片的统一规格定义源
│   ├── user-guard/                     # 共用规则、底层安全函数、单入口钩子、校验脚本与四项技能
│   └── codex/, claude/                 # Codex 与 Claude Code 钩子配置、代理卡片与 CC Switch 工具
└── tests/                              # 单向分层校验、安装卸载、钩子、跨端调用、云盘导出与公理离线测试
```

## 五、资助致谢、English Overview 与开源许可

### 1. 资助致谢

作者在**国家留学基金管理委员会**（简称**国家留学基金委**，**China Scholarship Council, CSC**）资助的留学期间完成本项目（学号 `202506280162`，批准文号 `留金选[2025]37号`）；截至本版本，未获得其他专项经费资助。

### 2. English Overview

`Antigravity_Codex_ClaudeCode_DeepSeekHarness` is a single-source configuration and deterministic verification toolkit for scientific computing (CAE, CFD, FEA, numerical PDE solvers, HPC) and high-reliability software engineering, built strictly on the Python 3.11+ standard library (with optional zero-Mathlib Lean 4 kernel checks):

1. **Unified Configuration & Verification Across Four Local Clients (Windows, WSL2, Linux)**: Deploys shared engineering rules, single-entry lifecycle hooks, read-only review agents, and standard-library verification scripts (`coverage_gate.py`, `release_gate.py`, `check-grounding`) across **Google Antigravity**, **OpenAI Codex**, **Claude Code**, and **DeepSeek Harness**. Any client operates independently for daily development, while `peer_agent.py` invokes another locally authenticated client on demand with four invocation presets (review, clean, work, interactive) and structured JSON receipts.
2. **State-Isolated Cloud-Drive Sync & Clean Uninstallation**: Excludes private client cache directories and `.git/` from cloud-drive sync, while `sync-mirror` exports concise Markdown conversation logs, deliverables, project anchors, and redacted provider-card snapshots for multi-machine continuity. Supports `--dry-run` previews and surgical `--uninstall` preserving user customizations.

Developed under China Scholarship Council (CSC) funding (No. `202506280162`, Approval No. `留金选[2025]37号`). Independent open-source project unaffiliated with any vendor, provided **"AS IS"** under [Apache License 2.0](LICENSE) (`Copyright 2026 Xinyu Li (Xinyu-Li-1997)`); see [NOTICE](NOTICE), [LEGAL.md](LEGAL.md), and [SECURITY.md](SECURITY.md).

### 3. 开源许可、商标声明与免责边界

本项目采用 [Apache License 2.0](LICENSE)（`Copyright 2026 Xinyu Li (Xinyu-Li-1997)`）；再分发须依第 4(d) 条保留 [NOTICE](NOTICE) 归属声明。

- **独立项目与商标**：本项目为个人独立开源工具，与文中提及的厂商及第三方工具链无官方关联或背书，未内嵌任何第三方源码；相关商标归各自权利人所有，详见 [LEGAL.md](LEGAL.md)。
- **免责与安全边界**：本仓库按现状提供且不附带任何明示或默示担保，维护者不承担使用引起的损失（法律强制规定不得免除的除外）；未经独立人工验证与法定审定，不得直接用于安全关键生产决策。
- **本地运行与合规**：核心校验与钩子在本地或用户受控沙箱运行且无遥测，联网、云盘同步与编译操作均按用户指令触发，合规与数据备份责任由用户自行承担。完整治理细则见 [LEGAL.md](LEGAL.md)、[SECURITY.md](SECURITY.md)、[CONTRIBUTING.md](CONTRIBUTING.md) 与 [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)。
