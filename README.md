# 面向科学计算与工程研发的双环境多客户端配置与验证工具

[![DOI](https://img.shields.io/badge/DOI-10.5281%2Fzenodo.24293507-blue.svg)](https://doi.org/10.5281/zenodo.24293507)
[![CI](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/actions/workflows/ci.yml/badge.svg)](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness)](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/releases)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B_stdlib-3776AB.svg)](install.py)

本仓库面向 **CAE、计算流体力学**（**CFD**）、**有限元分析**（**FEA**）、**偏微分方程**（**PDE**）**数值求解器、高性能计算**（**HPC**）与高可靠系统软件工程，采用“**四端通用纯标准库 CLI 验证底座 + 按大版本低频锚定单端主力**”顶层设计，从单一上游模板源构建两套协同工作模式：

1. **本机工作站四端模式（Windows、WSL2 与 Linux）**：为 **Google Antigravity**（`agy`）、**OpenAI Codex**（`codex`）、**Claude Code**（`claude`）与 **DeepSeek Harness**（`dsh`）分发精简高信噪比的工程规则、确定性安全钩子、只读审查代理与跨端无头验证套件。配置显式声明当期主力交互端（当前锚定 `antigravity`，工作区内同端原生多代理与工作流免外置票据直通），其余三端既可独立作为日常交互宿主，也可专职承担无头隔离编码与异构净室盲审，不改动各端官方内置技能与状态数据库。
2. **云端 Gemini 与 Google Drive 接力模式**：当本机配额冷却、异地办公或需开展大规模公理核查与长篇文稿精修时，从同一模板源导出适配云端 Linux 沙箱的五项自定义技能，直读云盘同步源码、调用云端隔离子代理盲审，并经确定性字节预检将定稿无损写回云盘交接目录，回本机经 `git diff` 核验后原子合入。

全仓核心仅依赖 Python 3.11+ 标准库，可选在本机或 WSL2 调用 Lean 4 编译器执行零 Mathlib 纯核形式化校验。

> **独立开源提示**：本项目为个人独立开源适配工具，与上述各厂商及第三方工具链无官方关联或背书，全部内容按现状提供；使用前请查阅 [LEGAL.md](LEGAL.md)。

快速跳转：[顶层架构与核心能力](#一顶层架构与核心能力) · [安装与快速上手](#二安装与快速上手) · [日常使用与主力配合](#三日常使用与主力配合) · [文档导航与目录结构](#四文档导航与目录结构) · [资助致谢与开源许可](#五资助致谢english-overview-与开源许可)

## 一、顶层架构与核心能力

### 1. 两层解耦底座与两类运行环境

系统以 `template/` 为单一真源，将跨 Agent 通用的确定性验证器与宿主薄钩子解耦，不干扰各客户端原生交互体验：

1. **四端通用纯标准库 CLI 验证底座**：`cae-axioms` 提供带类型相继式核验、有限模型独立求值与纯核 Lean 4 校验。`check-grounding` 负责词法事实核验、文档卫生与 `--mode paper` 论文去脚手架检查。`coverage_gate.py`、`release_gate.py` 与 `cloud_handoff_guard.py` 分别守卫交付矩阵、发版门禁与云盘预检，在四端、云端沙箱与 CI 中行为完全一致。
2. **精简高信噪比规则与课题锚点置顶**：工程规则 `R0-R11` 以双模受管围栏包裹并按目标客户端条件裁剪分发，完整保留用户前置与后置自定义规则。课题仓库可通过 `.cae/project_anchors.md` 声明核心数学总纲、已否决路线与现役数据批次，在长会话压缩恢复时自动置顶注入。
3. **低开销确定性安全薄钩子**：本机有钩子三端每事件仅启动单个受限短进程，常态走零锁快通道，专注跨机网络共享纯内存拦截、显式读写禁区保护、受保护状态写锁、不透明内联脚本确认、外部重负载持票与单测失败防谎报；DeepSeek Harness 依托原生文件沙箱与离线验证脚本保护边界。
4. **三工件审写隔离与动态角色配置**：学术写作技能 `cae-writing` 采用“科学立意漏斗提纲 → 完整前提事实卡 → 干净上下文整篇执笔”物理隔离流程，消除论文中的工程台账腔；五类动态角色槽位与运行阈值存于 [fleet_profile.json](template/user-guard/skills/cae-harness/fleet_profile.json)，本机私有覆盖写入不进 Git 的同级 `fleet_profile.local.json`。

![四客户端协作总览：入口、子代理通道与后台校验](docs/assets/user-panorama-overview.svg)

### 2. 核心能力清单

| 能力模块 | 适用环境 | 主要用途与边界 | 深入阅读 |
| --- | --- | --- | --- |
| **精简工程规则（`R0-R11`）** | 本机四端 + 云端技能 | 聚焦容差守恒阶锁定、原文行号复核、单源拍板与目录禁区，支持受管围栏无损合并与剥离 | [全局规则模板](template/user-guard/rules/AGENTS.md) |
| **确定性交付与发版门禁** | 本机四端 + 云端 + CI | `coverage_gate.py` 校验实验矩阵、现役代次与有效图表像素；`release_gate.py` 校验版本真源与远端 CI 全绿 | [技能规程](template/user-guard/skills/cae-harness/SKILL.md) |
| **跨端调度与离线核验（`cae-harness`）** | 本机全功能 / 云端离线核验 | 本机支持点名锁端、双围栏隔离工作树编码验收、未回写草稿补丁抢救与独立完工账单卡 | [日常工作流指南](docs/workflow-guide.md) |
| **三工件学术写作与公理核验** | 本机四端 + 云端沙箱 | `cae-writing` 物理隔离数理审计与论文执笔；`cae-axioms` 提供带类型相继式核验、有限模型求值与纯核 Lean 4 校验 | [写作规范](template/user-guard/skills/cae-writing/SKILL.md) · [公理技能](template/user-guard/skills/cae-axioms/SKILL.md) |
| **单入口薄钩子与只读代理** | 本机三端自动运行 | 守护目录禁区与跨机共享隔离，压缩后置顶恢复课题三行锚点与原话；同源分发 `readonly-*` 只读代理 | [架构与钩子说明](docs/architecture-and-hooks.md) · [代理语义源](template/_shared/agents_spec.json) |
| **云盘双向接力与运维工具** | 本机与云端接力阶段 | 同源导出五项云端技能并保护私有 `layer3` 档案，支持网页到本机受控派工、WSL2 增量同步与交接合入 | [云端接力指南](docs/cloud-gemini-relay.md) · [维护规程](template/user-guard/skills/fleet-evolve/SKILL.md) |

## 二、安装与快速上手

> **执行前提示**：安装、卸载或切换 Claude 供应商配置会更新用户配置目录或本地配置库，按现状提供且无担保；正式执行前请先预览并备份，详见 [LEGAL.md](LEGAL.md)。

1. **本机工作站四端同步与体检**（Windows 使用 `python -B -X utf8`，WSL2 与 Linux 使用 `python3 -B -X utf8`）：

   ```powershell
   python -B -X utf8 install.py --dry-run --yes   # 1. 只读预览拟写入路径（零磁盘改动）
   python -B -X utf8 install.py                   # 2. 同步至本机已安装的客户端配置目录
   python -B -X utf8 install.py --audit-upgrade   # 3. 零写盘检查四端配置漂移与双侧状态
   ```

   脚本仅写入用户主目录下的客户端配置路径，不向业务课题仓库拷贝模板；同时在 Windows 与 WSL2 工作时请在两侧分别运行；Codex 首次安装或更新钩子脚本后，请在交互终端执行一次 `/hooks` 确认信任。

2. **云端 Gemini 技能导出与云盘交接批次合入**（详见 [云端 Gemini 接力指南](docs/cloud-gemini-relay.md)）：

   ```powershell
   python -B -X utf8 install.py --export-cloud-skills ../dist_cloud_skills   # 同源导出 5 项云端技能（目标须位于仓库外）
   python -B -X utf8 install.py --verify-handoff ./<云盘交接批次目录>        # 只读校验云端写回批次与分叉状态
   python -B -X utf8 install.py --apply-handoff ./<云盘交接批次目录>         # 校验通过且无冲突时逐文件原子写入工作区
   ```

3. **按受管围栏精确卸载**：执行 `python -B -X utf8 install.py --uninstall --dry-run` 预览后去掉 `--dry-run`，即可精确移除受管插件、钩子与受管规则围栏区，完整保留用户前后自定义规则、`fleet_profile.local.json`、自定义钩子、MCP 服务与内置技能。

## 三、日常使用与主力配合

### 1. “一主三专”四端与云端职责分工

| 运行端 | 配置形态与边界保护 | 当期大版本职责定位与配合方式 |
| --- | --- | --- |
| **Antigravity** (`agy`) | `~/.gemini/config/plugins/user-guard`（单入口 4 事件钩子，不动 `GEMINI.md`） | 当期主力交互总控与唯一整篇文稿执笔端；工作区内原生 `/plan`、`/grill-me`、`/teamwork`、`/swarm`、`run_workflow`、`/boost`、`/goal` 与子代理免外置票据直通，保留工作区与禁区写保护 |
| **Codex** (`codex`) | `~/.codex` 单入口 5 事件钩子（策略存盘保护 `[hooks.state]` 哈希） | 可恢复重度无头编码工兵、数理对抗审查与 `--clean-room` 净室核验主力；单装亦可独立交互研发，未授权越界按 fail-closed `deny` 处理，并由系统沙箱守卫写入范围 |
| **Claude Code** (`claude`) | `~/.claude` 单入口 5 事件钩子与平台硬化只读代理 | 异构净室盲读与架构对照辅助端；单装可使用 `Plan`、`Agent`、`--worktree`，支持直连或配套 CC Switch 只读巡检与本地回环路由 |
| **DeepSeek Harness** (`dsh`) | `~/.dsh` 裁剪规则、三项课题技能与原生文件沙箱 | 轻量快速核查、离线验证脚本执行与跨端 `--clean-room` 盲审辅助端 |
| **Cloud Gemini**（云端接力） | 5 项同源导出技能 + Google Drive 同步目录 + Linux 沙箱 | 直读云盘源码运行离线 `cae_harness.py`、`coverage_gate.py`、`axiom_kernel.py` 与 `axiom_gate.py`，经云盘交接目录原字节回传本机终验 |

### 2. 典型研发场景

| 典型场景 | 操作方式 | 执行与验证保障 |
| --- | --- | --- |
| **主力端同端交互与多代理编排** | 在 Antigravity 直接推进规划、局部修改与原生多代理 | 免外置票据与账单打断，后台薄钩子全程守护显式禁区、跨机共享隔离与测试真实性 |
| **跨端可恢复隔离编码验收** | 经 `cae-harness` `gate` 派发可恢复外部工兵并绑定写范围与验收命令 | 双围栏区分越界篡改、锁文件污染与构建缓存，三帽独立计时并自动抢救未回写白名单草稿补丁 |
| **论文三工件隔离成稿与覆盖核验** | 先跑公理与 `coverage_gate.py` 脱壳为事实卡，再由主力端干净上下文整篇执笔 | `check-grounding --mode paper` 拦截残留测试名与脚手架黑话，兼容后端 `--clean-room` 盲读查断层 |
| **发版前两阶段确定性门禁** | 先推送至远端主干待跨平台 CI 跑完，再运行 `release_gate.py` | 机械核验四处版本真源一致、标签唯一且远端 CI 全绿后，方可创建不可变发布标签 |

![日常课题协作与配置仓库维护流程](docs/assets/user-and-evolution-flow.svg)

![按需公理审查与硬状态机架构](docs/assets/axiom-machine-architecture.svg)

## 四、文档导航与目录结构

| 阅读目标 | 对应文档 |
| --- | --- |
| **本机实战流程：主力端与无头工兵分工、三行课题锚点、双围栏隔离编码、覆盖门禁与三工件写作** | [日常工作流指南](docs/workflow-guide.md) |
| **网页接入与云端接力实战：Gemini 网页本机受控派工、Windows 与 WSL2 云盘同步、五技能导出与交接合入** | [Gemini 网页接入与云端接力指南](docs/cloud-gemini-relay.md) |
| **架构与运维参考：两层解耦底座、唯一安全原语、三端精简薄钩子、受管围栏同步与精确卸载** | [架构设计与钩子说明](docs/architecture-and-hooks.md) |
| **按需技能规程：跨端调度与门禁、三工件学术写作、形式化公理内核与上游维护** | [cae-harness](template/user-guard/skills/cae-harness/SKILL.md) · [cae-writing](template/user-guard/skills/cae-writing/SKILL.md) · [cae-axioms](template/user-guard/skills/cae-axioms/SKILL.md) · [fleet-evolve](template/user-guard/skills/fleet-evolve/SKILL.md) |
| **插件索引、维护说明、更新日志、时间戳与开源合规** | [插件索引](template/user-guard/README.md) · [维护说明](AGENTS.md) · [更新日志](CHANGELOG.md) · [时间戳说明](.timestamps/README.md) · [LEGAL.md](LEGAL.md) · [SECURITY.md](SECURITY.md) · [CONTRIBUTING.md](CONTRIBUTING.md) · [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) |

```text
Antigravity_Codex_ClaudeCode_DeepSeekHarness/
├── README.md, AGENTS.md, CHANGELOG.md  # 入口总览、上游维护说明与版本演进记录
├── LICENSE, NOTICE, CITATION.cff       # Apache License 2.0、归属与学术引用元数据
├── LEGAL.md, SECURITY.md               # 商标免责边界、合规说明与漏洞披露政策
├── CONTRIBUTING.md, CODE_OF_CONDUCT.md # DCO 贡献流程与社区行为准则
├── install.py, install.ps1, install.sh # 四端同步、零写盘体检、受管围栏卸载、云端导出与交接合入
├── docs/                               # 本机工作流指南、云端接力指南、架构参考与 6 张 SVG
├── tools/cloud-relay/                  # 网页到本机 MCP 派工桥接、WSL2 云盘增量同步与文本后缀还原工具
├── template/
│   ├── _shared/                        # 只读审查代理统一语义源
│   ├── user-guard/                     # 共用规则、安全原语、精简薄钩子、确定性门禁与四项技能真源
│   ├── codex/, claude/                 # Codex 与 Claude Code 宿主钩子、只读代理与本地路由模板
│   └── cloud-gemini/                   # 云端 Gemini 五项技能同源脱敏覆盖层与 Lean 还原脚本
└── tests/                              # 多平台安装、钩子、门禁、调度、公理与云端交接离线回归
```

## 五、资助致谢、English Overview 与开源许可

### 1. 资助致谢

作者在**国家留学基金管理委员会**（简称**国家留学基金委**，**China Scholarship Council, CSC**）资助的留学期间完成本项目（学号 `202506280162`，批准文号 `留金选[2025]37号`）；截至本版本，未获得其他专项经费资助。

### 2. English Overview

`Antigravity_Codex_ClaudeCode_DeepSeekHarness` is a single-source, dual-environment configuration and deterministic verification toolkit for scientific computing (CAE, CFD, FEA, numerical PDE solvers, HPC) and high-reliability software engineering, built strictly on the Python 3.11+ standard library (with optional zero-Mathlib Lean 4 kernel checks):

1. **Four-Client Stdlib CLI Verification Base + Epoch-Primary Alignment (Windows, WSL2, Linux)**: Anchors daily orchestration and academic prose authoring to an epoch-primary client (currently **Google Antigravity**, with ticket-free workspace-local native multi-agent workflows). Across **Antigravity**, **OpenAI Codex**, **Claude Code**, and **DeepSeek Harness**, it deploys dual-mode fenced rules (`R0-R11`), deterministic coverage and release gates (`coverage_gate.py`, `release_gate.py`), slimmed single-entry hooks, hardened read-only review agents, and surgical `--uninstall` preserving `fleet_profile.local.json`.
2. **Cloud Gemini & Google Drive Relay Mode**: Exports five cloud-adapted skills (`--export-cloud-skills`) while preserving private `layer3` research files, supports controlled web-to-local MCP dispatch and WSL2-to-Drive incremental syncing (`tools/cloud-relay/`), enforces deterministic preflight checks (`cloud_handoff_guard.py`) on raw-byte Google Drive handoff deliveries, and verifies or applies handoff batches locally (`--verify-handoff` / `--apply-handoff`).

Developed under China Scholarship Council (CSC) funding (No. `202506280162`, Approval No. `留金选[2025]37号`). Independent open-source project unaffiliated with any vendor, provided **"AS IS"** under [Apache License 2.0](LICENSE) (`Copyright 2026 Xinyu Li (Xinyu-Li-1997)`); see [NOTICE](NOTICE), [LEGAL.md](LEGAL.md), and [SECURITY.md](SECURITY.md).

### 3. 开源许可、商标声明与免责边界

本项目采用 [Apache License 2.0](LICENSE)（`Copyright 2026 Xinyu Li (Xinyu-Li-1997)`）；再分发须依第 4(d) 条保留 [NOTICE](NOTICE) 归属声明。

- **独立项目与商标**：本项目为个人独立开源工具，与文中提及的厂商及第三方工具链无官方关联或背书，未内嵌任何第三方源码；相关商标归各自权利人所有，详见 [LEGAL.md](LEGAL.md)。
- **免责与安全边界**：本仓库按现状提供且不附带任何明示或默示担保，维护者不承担使用引起的损失（法律强制规定不得免除的除外）；未经独立人工验证与法定审定，不得直接用于安全关键生产决策。
- **本地运行与合规**：核心校验与钩子在本地或用户受控沙箱运行且无遥测，联网、云盘同步与编译操作均按用户指令触发，合规与数据备份责任由用户自行承担。完整治理细则见 [LEGAL.md](LEGAL.md)、[SECURITY.md](SECURITY.md)、[CONTRIBUTING.md](CONTRIBUTING.md) 与 [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)。
