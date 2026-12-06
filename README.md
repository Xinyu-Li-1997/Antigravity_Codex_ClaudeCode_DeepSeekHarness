# 面向科学计算与工程研发的双环境多客户端配置与验证工具

[![DOI](https://img.shields.io/badge/DOI-10.5281%2Fzenodo.24293507-blue.svg)](https://doi.org/10.5281/zenodo.24293507)
[![CI](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/actions/workflows/ci.yml/badge.svg)](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness)](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/releases)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B_stdlib-3776AB.svg)](install.py)

本仓库面向 **CAE、计算流体力学**（**CFD**）、**有限元分析**（**FEA**）、**偏微分方程**（**PDE**）**数值求解器、高性能计算**（**HPC**）与高可靠系统软件工程，从单一上游模板源因地制宜构建两套协同工作模式：

1. **本机工作站四端模式（Windows、WSL2 与 Linux）**：为 **Google Antigravity**（`agy`）、**OpenAI Codex**（`codex`）、**Claude Code**（`claude`）与 **DeepSeek Harness**（`dsh`）提供统一的工程规则、低开销单入口安全钩子、只读审查代理与跨客户端无头验证工具链。单装任一客户端即可独立运行，多端并存时可按专长跨端盲审与隔离编码，且不改动各端官方内置技能与状态数据库。
2. **云端 Gemini 与 Google Drive 接力模式**：当本机配额冷却、异地办公或需开展长文稿重写与大规模公理审查时，从同一模板源导出适配云端 Linux 沙箱的五项自定义技能，直读云盘同步仓库源码、调用云端原生子代理隔离盲审，并经确定性字节预检将定稿无损写回云盘交接目录供本机 `git diff` 核验合入。

全仓核心仅依赖 Python 3.11+ 标准库（可选在本机调用 Lean 4 编译器执行零 Mathlib 纯核形式化校验）。

> **独立开源提示**：本项目为个人独立开源适配工具，与上述各厂商及第三方工具链无官方关联或背书，全部内容按现状提供；使用前请查阅 [LEGAL.md](LEGAL.md)。

快速跳转：[双环境设计与核心能力](#一双环境设计与核心能力) · [安装与快速上手](#二安装与快速上手) · [日常使用与双模配合](#三日常使用与双模配合) · [文档导航与目录结构](#四文档导航与目录结构) · [资助致谢与开源许可](#五资助致谢english-overview-与开源许可)

## 一、双环境设计与核心能力

### 1. 四层模块化设计与两类运行环境

系统以 `template/` 为单一真源，按运行环境的真实执行条件划分四层结构，不替代官方客户端，也不干扰各端原生交互体验：

1. **共享原语与工程规则层**：全仓共用唯一底层安全原语，统一负责原子写盘、跨平台文件锁、孤立代理项清洗与链接校验；工程规则 `R0-R11` 按目标客户端条件裁剪分发，自动保留用户自定义尾段。
2. **低开销单入口防护层**：本机 Antigravity、Codex 与 Claude Code 在每个生命周期事件仅启动单个受限短进程，常态走零锁只读快通道；DeepSeek Harness 依托原生文件沙箱与离线校验脚本保护目录边界；云端 Gemini 依托受控 Linux 容器与出站预检脚本隔离写操作。
3. **跨端调度与离线核验层**：包化的 `cae-harness` 在本机负责跨客户端无头派工、跨工作区只读参考暂存与隔离工作树原子回写，同时向本机与云端沙箱共同提供读前分片评估（`read-plan`）、覆盖矩阵核对（`cross-check`）、变更核对（`reconcile`）、文档事实与卫生校验（`check-grounding`）及云盘交接预检（`cloud_handoff_guard.py`）。
4. **按需专项技能与本机配置层**：学术写作规范 `cae-writing` 与公理审查技能 `cae-axioms`（带类型相继式核验与兼容双档状态机）仅在点名时加载，零常驻钩子；角色映射与运行阈值存于 [fleet_profile.json](template/user-guard/skills/cae-harness/fleet_profile.json)，个人私有覆盖写入不进 Git 的同级 `fleet_profile.local.json`。

![四客户端协作总览：入口、子代理通道与后台校验](docs/assets/user-panorama-overview.svg)

### 2. 核心能力清单

| 能力模块 | 适用环境 | 主要用途与边界 | 深入阅读 |
| --- | --- | --- | --- |
| **共用工程规则（`R0-R11`）** | 本机四端 + 云端技能 | 规范中文工程表达、原文行号复核、目录写边界与容差锁定，按端裁剪并保留个人尾段 | [全局规则模板](template/user-guard/rules/AGENTS.md) |
| **单入口安全钩子** | 本机三端自动运行 | 拦截项目外写删与裸调无头 CLI，压缩后恢复原话与未决票据，回合结束核验测试成败与跨端任务回执 | [架构与钩子说明](docs/architecture-and-hooks.md) |
| **只读审查代理（`readonly-*`）** | 本机三端 + 云端原生子代理 | 同源定义的原文摘录、逐行审计与独立推导角色，严禁修改文件或执行构建测试 | [代理语义源](template/_shared/agents_spec.json) |
| **跨端调度与离线核验（`cae-harness`）** | 本机全功能 / 云端离线核验 | 本机支持点名锁端、四级隔离与隔离工作树回写；本机与云端共享分片评估、变更核对与文档校验 | [日常工作流指南](docs/workflow-guide.md) · [技能规程](template/user-guard/skills/cae-harness/SKILL.md) |
| **学术写作与公理核验** | 本机四端 + 云端沙箱 | `cae-writing` 提供六体裁写作与盲读规范；`cae-axioms` 提供带类型相继式核验、有限模型求值与双档状态机（本机支持 Lean 4 真内核校验与证明绑定） | [写作规范](template/user-guard/skills/cae-writing/SKILL.md) · [公理技能](template/user-guard/skills/cae-axioms/SKILL.md) |
| **云盘双向接力与运维工具** | 本机与云端接力阶段 | 支持云端五技能单源导出（含 `cfd-sciml-research-dossier` 并保护私有 `layer3` 档案）、WSL2 增量同步、交接预检合入与精确卸载 | [云端接力指南](docs/cloud-gemini-relay.md) · [维护规程](template/user-guard/skills/fleet-evolve/SKILL.md) |

## 二、安装与快速上手

> **执行前提示**：安装、卸载或切换 Claude 供应商配置会更新用户配置目录或本地配置库，按现状提供且无担保；正式执行前请先预览并备份，详见 [LEGAL.md](LEGAL.md)。

1. **本机工作站四端同步与体检**（Windows 使用 `python -B -X utf8`，WSL2 与 Linux 使用 `python3 -B -X utf8`）：

   ```powershell
   python -B -X utf8 install.py --dry-run --yes   # 1. 只读预览拟写入路径（零磁盘改动）
   python -B -X utf8 install.py                   # 2. 同步至本机已安装的客户端配置目录
   python -B -X utf8 install.py --audit-upgrade   # 3. 零写盘检查四端配置漂移与双侧状态
   ```

   脚本仅写入用户主目录下的客户端配置路径，不污染业务课题仓库；同时在 Windows 与 WSL2 工作时请在两侧分别运行；Codex 首次安装或更新钩子脚本后，请在交互终端执行一次 `/hooks` 确认信任。

2. **云端 Gemini 技能导出与云盘交接批次合入**（交接目录约定详见 [云端 Gemini 接力指南](docs/cloud-gemini-relay.md)）：

   ```powershell
   python -B -X utf8 install.py --export-cloud-skills ../dist_cloud_skills         # 同源导出 5 项云端技能（目标须位于仓库外）
   python -B -X utf8 install.py --verify-handoff ./<云盘交接批次目录>              # 只读校验云端写回批次与分叉状态
   python -B -X utf8 install.py --apply-handoff ./<云盘交接批次目录>               # 校验通过且无冲突时逐文件原子写入工作区
   ```

3. **按受管清单精确卸载**：执行 `python -B -X utf8 install.py --uninstall --dry-run` 预览后去掉 `--dry-run`，即可精确移除受管插件、钩子与标准规则头段，完整还原用户自定义规则尾段并保留自定义钩子、MCP 服务与内置技能。

## 三、日常使用与双模配合

### 1. 本机四端与云端环境的职责配合

| 运行端 | 配置形态与边界保护 | 适用场景与配合方式 |
| --- | --- | --- |
| **Antigravity** (`agy`) | `~/.gemini/config/plugins/user-guard`（单入口 4 钩子，不动 `GEMINI.md`） | 同端直接使用 `/plan`、`/grill-me`、`/teamwork`、`/swarm`、`/boost`、`/goal` 与只读代理；跨端盲审配合其余客户端 |
| **Codex** (`codex`) | `~/.codex` 单入口 5 钩子（策略存盘保护 `[hooks.state]` 哈希） | 首次或更新脚本后执行 `/hooks`；`PreToolUse` 对越界命令按 fail-closed 拦截并与系统沙箱互补；同端用 `spawn_agent` 与 `review` |
| **Claude Code** (`claude`) | `~/.claude` 中 `settings.json` 单入口 5 钩子与硬化代理 | 同端使用 `Plan`、`Agent`、`--worktree`；支持官方直连或按需配套 CC Switch 只读巡检与本地回环路由 |
| **DeepSeek Harness** (`dsh`) | `~/.dsh` 裁剪规则、三项技能与原生文件沙箱 | 适合单端快查、离线 `check-grounding` 校验或承担跨端 `fast`、`code`、`review` 与 `clean_room` 盲审 |
| **Cloud Gemini**（云端接力） | 5 项导出技能 + Google Drive 同步目录 + Linux 沙箱 | 直读云盘源码运行离线 `cae_harness.py`、`axiom_kernel.py` 与 `axiom_gate.py`（对象证明编译与复演升格留回本机），经云盘交接目录原字节回传本机终验 |

### 2. 典型研发场景

| 典型场景 | 操作方式 | 执行与验证保障 |
| --- | --- | --- |
| **同端开发与原生多代理** | 在任一本机客户端直接编码或调用宿主原生子代理 | 免外置票据，后台钩子全程保护项目外写边界与回合交付完整性 |
| **跨客户端点名审查与分片** | 指定客户端或挡位审阅求解器模块，或先运行 `read-plan` 分片 | 点名条件按最高优先级锁定，不可用时直接报错，完成后生成覆盖与分歧报告 |
| **隔离工作树编码验收** | 通过 `cae-harness` `gate` 绑定写范围与明确测试命令 | 在隔离工作树内修改并运行验收命令，退出码为 `0` 且核验写范围与宿主回写权限后原子回写宿主仓库 |
| **本机与云端配额接力** | 本机推进编码编译，云端沙箱承担长文改写、公理状态机与盲审 | 云端经 `cloud_handoff_guard.py preflight` 预检写回云盘交接目录，本机 `--verify-handoff` 后合入 |

![日常课题协作与配置仓库维护流程](docs/assets/user-and-evolution-flow.svg)

![按需公理审查与硬状态机架构](docs/assets/axiom-machine-architecture.svg)

## 四、文档导航与目录结构

| 阅读目标 | 对应文档 |
| --- | --- |
| **本机四端实战：通道选择、四端原生配合、参考暂存、隔离工作树与分级验收** | [日常工作流指南](docs/workflow-guide.md) |
| **网页接入与云端接力实战：Gemini 网页本机受控派工、Windows 与 WSL2 云盘同步、五技能导出与交接合入** | [Gemini 网页接入与云端接力指南](docs/cloud-gemini-relay.md) |
| **架构与运维参考：唯一原语、包化模块、单入口钩子、安装体检与精确卸载** | [架构设计与钩子说明](docs/architecture-and-hooks.md) |
| **按需技能规程：跨端调度、学术写作、公理状态机与上游维护** | [cae-harness](template/user-guard/skills/cae-harness/SKILL.md) · [cae-writing](template/user-guard/skills/cae-writing/SKILL.md) · [cae-axioms](template/user-guard/skills/cae-axioms/SKILL.md) · [fleet-evolve](template/user-guard/skills/fleet-evolve/SKILL.md) |
| **插件索引、维护说明、更新日志、时间戳与开源合规** | [插件索引](template/user-guard/README.md) · [维护说明](AGENTS.md) · [更新日志](CHANGELOG.md) · [时间戳说明](.timestamps/README.md) · [LEGAL.md](LEGAL.md) · [SECURITY.md](SECURITY.md) · [CONTRIBUTING.md](CONTRIBUTING.md) · [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) |

```text
Antigravity_Codex_ClaudeCode_DeepSeekHarness/
├── README.md, AGENTS.md, CHANGELOG.md  # 入口总览、上游维护说明与版本演进记录
├── LICENSE, NOTICE, CITATION.cff       # Apache License 2.0、归属与学术引用元数据
├── LEGAL.md, SECURITY.md               # 商标免责边界、合规说明与漏洞披露政策
├── CONTRIBUTING.md, CODE_OF_CONDUCT.md # DCO 贡献流程与社区行为准则
├── install.py, install.ps1, install.sh # 四端同步、零写盘体检、精确卸载、云端导出与交接合入
├── docs/                               # 本机工作流指南、云端接力指南、架构参考与 6 张 SVG
├── tools/cloud-relay/                  # 网页到本机 MCP 派工桥接、WSL2 云盘增量同步与文本后缀还原工具
├── template/
│   ├── _shared/                        # 只读审查代理统一语义源
│   ├── user-guard/                     # 共用规则、安全原语、单入口钩子、动态配置与四项技能真源
│   ├── codex/, claude/                 # Codex 与 Claude Code 宿主钩子、只读代理与本地路由模板
│   └── cloud-gemini/                   # 云端 Gemini 五项技能同源脱敏覆盖层与 Lean 还原脚本
└── tests/                              # 多平台安装、钩子、调度、公理、云端交接与双模非冲突离线回归
```

## 五、资助致谢、English Overview 与开源许可

### 1. 资助致谢

作者在**国家留学基金管理委员会**（简称**国家留学基金委**，**China Scholarship Council, CSC**）资助的留学期间完成本项目（学号 `202506280162`，批准文号 `留金选[2025]37号`）；截至本版本，未获得其他专项经费资助。

### 2. English Overview

`Antigravity_Codex_ClaudeCode_DeepSeekHarness` is a single-source, dual-environment configuration and deterministic verification toolkit for scientific computing (CAE, CFD, FEA, numerical PDE solvers, HPC) and high-reliability software engineering, built strictly on the Python 3.11+ standard library (with optional zero-Mathlib Lean 4 kernel checks):

1. **Local Workstation Four-Client Mode (Windows, WSL2, Linux)**: Deploys conditionally tailored engineering rules (`R0-R11`), low-overhead single-entry lifecycle hooks, hardened read-only review agents, and a package-structured cross-client verification harness across **Google Antigravity**, **OpenAI Codex**, **Claude Code**, and **DeepSeek Harness** without conflicting with built-in client skills or SQLite state databases, and supports surgical `--uninstall`.
2. **Cloud Gemini & Google Drive Relay Mode**: Exports five cloud-adapted skills (`--export-cloud-skills`) while preserving private `layer3` research files, supports WSL2-to-Drive incremental syncing (`tools/cloud-relay/`), enforces deterministic preflight checks (`cloud_handoff_guard.py`) on raw-byte Google Drive handoff deliveries, and verifies/applies handoff batches locally (`--verify-handoff` / `--apply-handoff`).

Developed under China Scholarship Council (CSC) funding (No. `202506280162`, Approval No. `留金选[2025]37号`). Independent open-source project unaffiliated with any vendor, provided **"AS IS"** under [Apache License 2.0](LICENSE) (`Copyright 2026 Xinyu Li (Xinyu-Li-1997)`); see [NOTICE](NOTICE), [LEGAL.md](LEGAL.md), and [SECURITY.md](SECURITY.md).

### 3. 开源许可、商标声明与免责边界

本项目采用 [Apache License 2.0](LICENSE)（`Copyright 2026 Xinyu Li (Xinyu-Li-1997)`）；再分发须依第 4(d) 条保留 [NOTICE](NOTICE) 归属声明。

- **独立项目与商标**：本项目为个人独立开源工具，与文中提及的厂商及第三方工具链无官方关联或背书，未内嵌任何第三方源码；相关商标归各自权利人所有，详见 [LEGAL.md](LEGAL.md)。
- **免责与安全边界**：本仓库按现状提供且不附带任何明示或默示担保，维护者不承担使用引起的损失（法律强制规定不得免除的除外）；未经独立人工验证与法定审定，不得直接用于安全关键生产决策。
- **本地运行与合规**：核心校验与钩子在本地或用户受控沙箱运行且无遥测，联网、云盘同步与编译操作均按用户指令触发，合规与数据备份责任由用户自行承担。完整治理细则见 [LEGAL.md](LEGAL.md)、[SECURITY.md](SECURITY.md)、[CONTRIBUTING.md](CONTRIBUTING.md) 与 [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)。
