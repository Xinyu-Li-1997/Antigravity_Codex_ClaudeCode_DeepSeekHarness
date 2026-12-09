# 面向科学计算与工程研发的双环境多客户端配置与验证工具

[![DOI](https://img.shields.io/badge/DOI-10.5281%2Fzenodo.24293507-blue.svg)](https://doi.org/10.5281/zenodo.24293507)
[![CI](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/actions/workflows/ci.yml/badge.svg)](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness)](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/releases)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B_stdlib-3776AB.svg)](install.py)

本仓库面向 **CAE、计算流体力学**（**CFD**）、**有限元分析**（**FEA**）、**偏微分方程**（**PDE**）**数值求解器、高性能计算**（**HPC**）与高可靠系统软件工程，采用“**四端对称一等主控 + 五层公理同构单向架构**”顶层设计，从单一上游模板源提供跨平台配置与确定性防伪验证体系：

1. **本机工作站四端对称一等主控（Windows、WSL2 与 Linux）**：为 **Google Antigravity**（`agy`）、**OpenAI Codex**（`codex`）、**Claude Code**（`claude`）与 **DeepSeek Harness**（`dsh`）分发精简高信噪比工程规则、单入口微内核安全钩子、按端去重的子代理卡片与纯标准库 CLI 验证器。四端任一端作为主会话均为完整对称一等主控，平时默认在本端原生子代理内闭环推进，按需经 `peer_agent.py` 复用真实登录账号跨端对等调度，不改动各端官方内置技能与状态数据库。
2. **双机云盘动静分离提纯镜像与静态接力**：云盘同步排除四端私有动态目录与 `.git/`，通过 `cae_harness.py sync-mirror`（及钩子增量触发）将四端会话日志去噪提纯为 Markdown、汇聚正式交付工件、课题锚点与脱敏卡片快照，并配合 `handoff/` 静态交接目录实现安全的跨机研究接力。

全仓核心仅依赖 Python 3.11+ 标准库，可选在本机或 WSL2 调用 Lean 4 编译器执行零 Mathlib 纯核形式化校验。

> **独立开源提示**：本项目为个人独立开源适配工具，与上述各厂商及第三方工具链无官方关联或背书，全部内容按现状提供；使用前请查阅 [LEGAL.md](LEGAL.md)。

快速跳转：[顶层架构与核心能力](#一顶层架构与核心能力) · [安装与快速上手](#二安装与快速上手) · [日常使用与四端协同](#三日常使用与四端协同) · [文档导航与目录结构](#四文档导航与目录结构) · [资助致谢与开源许可](#五资助致谢english-overview-与开源许可)

## 一、顶层架构与核心能力

### 1. 五层公理同构单向底座（`L0 ~ L4`）

系统以 `template/` 为单一真源，建立同构于 `cae-axioms`（`0 -> 1 -> (2M | 2E) -> 3`）的 `L4 -> L3 -> L2 -> L1 -> L0` 单向无环架构：

1. **L0 安全原语与 L1 确定性防伪门禁**：`cae-axioms` 提供带类型相继式核验、有限模型独立求值与纯核 Lean 4 校验。`check-grounding` 负责词法事实核验、文档卫生与 `--mode paper` 论文数值定理守恒检查。`coverage_gate.py` 与 `release_gate.py` 分别守卫算例图表交付矩阵与远端全绿发版门禁，在四端与 CI 中行为完全一致。
2. **L2 单入口生命周期微内核（守卫、记忆与镜像）**：有钩子三端每事件仅启动单一 `uguard_hook.py` 进程，守护读写分离禁区、跨机网络共享纯内存拦截、清盘与未授权推送阻断、空正文追回及末尾漏弹提问卡自动补弹；长会话压缩后在 8,000 字符预算内置顶恢复历轮原话、`.cae/project_anchors.md` 课题三行锚点与子代理回执；会话结束时支持增量触发云盘动静提纯镜像。DeepSeek Harness 依托原生文件沙箱与离线验证脚本保护边界。
3. **L3 跨端对称对等工兵与去重卡片**：`peer_agent.py` 支持动态读取本机四端真实模型缓存解析口语点名，提供 `--preset <review|clean|work|interactive>` 四档唤起模式、单层防套娃保护与 `.agents/subagent_receipts/` 原子回执。
4. **L4 顶层元更新与三工件学术写作**：`install.py` 与 `discover-models` 统领四端状态探测与原子分发；`cae-writing` 采用“科学立意漏斗提纲 → 完整前提事实卡 → 干净上下文整篇执笔”物理隔离流程；五类动态角色槽位存于 [fleet_profile.json](template/user-guard/skills/cae-harness/fleet_profile.json)，私有覆盖写入不进 Git 的同级 `fleet_profile.local.json`。

![四客户端协作总览：入口、子代理通道与后台校验](docs/assets/user-panorama-overview.svg)

### 2. 核心能力清单

| 能力模块 | 适用环境 | 主要用途与边界 | 深入阅读 |
| --- | --- | --- | --- |
| **精简工程规则（`R0-R11`）** | 本机四端对称生效 | 聚焦容差守恒阶锁定、原文行号复核、单源拍板与目录禁区，支持受管围栏无损合并与剥离 | [全局规则模板](template/user-guard/rules/AGENTS.md) |
| **确定性交付与发版门禁** | 本机四端 + CI | `coverage_gate.py` 校验实验矩阵、现役代次与有效图表像素；`release_gate.py` 校验版本真源与远端 CI 全绿 | [技能规程](template/user-guard/skills/cae-harness/SKILL.md) |
| **对称对等工兵（`peer_agent.py`）** | 本机四端通用 | 复用真实账号跨端互调，支持口语模型匹配、`review`/`clean`/`work`/`interactive` 四档模式与原子回执 | [日常工作流指南](docs/workflow-guide.md) |
| **三工件学术写作与公理核验** | 本机四端 | `cae-writing` 物理隔离数理审计与论文执笔；`cae-axioms` 提供带类型相继式核验、有限模型求值与纯核 Lean 4 校验 | [写作规范](template/user-guard/skills/cae-writing/SKILL.md) · [公理技能](template/user-guard/skills/cae-axioms/SKILL.md) |
| **微内核薄钩子与子代理卡片** | 本机三端自动运行 | 守护目录禁区、压缩后恢复三源记忆、拦截漏弹提问卡；同源分发 `readonly-*` 与按端去重的 `peer-*` 卡片 | [架构与钩子说明](docs/architecture-and-hooks.md) · [代理语义源](template/_shared/agents_spec.json) |
| **云盘提纯镜像与运维发现** | 本机与双机协同 | `sync-mirror` 导出四端去噪会话、正式工件与脱敏卡片快照；`discover-models` 探测四端模型表 | [日常工作流指南](docs/workflow-guide.md) · [维护规程](template/user-guard/skills/fleet-evolve/SKILL.md) |

## 二、安装与快速上手

> **执行前提示**：安装、卸载或切换 Claude 供应商配置会更新用户配置目录或本地配置库，按现状提供且无担保；正式执行前请先预览并备份，详见 [LEGAL.md](LEGAL.md)。

1. **本机工作站四端同步与体检**（Windows 使用 `python -B -X utf8`，WSL2 与 Linux 使用 `python3 -B -X utf8`）：

   ```powershell
   python -B -X utf8 install.py --dry-run --yes   # 1. 只读预览拟写入路径（零磁盘改动）
   python -B -X utf8 install.py                   # 2. 同步至本机已安装的客户端配置目录
   python -B -X utf8 install.py --audit-upgrade   # 3. 零写盘检查四端配置漂移与双侧状态
   ```

   脚本仅写入用户主目录下的客户端配置路径，不向业务课题仓库拷贝模板；同时在 Windows 与 WSL2 工作时请在两侧分别运行；Codex 首次安装钩子后，请在交互终端执行一次 `/hooks` 确认信任。

2. **双机云盘动静分离镜像与静态接力**（详见 [日常工作流指南](docs/workflow-guide.md)）：

   云盘客户端忽略列表需排除四端私有隐藏工作目录与 Git 版本库目录，配置云盘同步目录与机器标签后执行 `cae_harness.py sync-mirror`，即可提取去噪会话日志、正式工件与 `handoff/` 静态交接快照。

3. **按受管围栏精确卸载**：执行 `python -B -X utf8 install.py --uninstall --dry-run` 预览后去掉 `--dry-run`，即可精确移除受管插件、钩子与受管规则围栏区，完整保留用户前后自定义规则、`fleet_profile.local.json`、自定义钩子、MCP 服务与内置技能。

## 三、日常使用与四端协同

### 1. 四端对称一等主控与各自原生优势

| 运行端 | 配置形态与边界保护 | 对称主控原生能力与跨端协同角色 |
| --- | --- | --- |
| **Antigravity** (`agy`) | `~/.gemini/config/plugins/user-guard`（单入口 4 事件钩子，不动 `GEMINI.md`） | 原生支持 `/plan`、`/grill-me`、`/teamwork`、`/swarm`、`run_workflow`、`/boost`、`/goal` 与子代理直通；亦可通过 `peer_agent.py --target agy` 接受其他端对等调用 |
| **Codex** (`codex`) | `~/.codex` 单入口 5 事件钩子（策略存盘保护 `[hooks.state]` 哈希）与去重 `agents/*.toml` | 原生支持 `spawn_agent`、`review` 与 OS 级 `sandbox` 交互研发；跨端受调时默认锁定最高非 `ultra` 挡位承担深度数理推导、重构与净室审查 |
| **Claude Code** (`claude`) | `~/.claude` 单入口 5 事件钩子、平台硬化只读代理与去重 `peer-*` 卡片 | 原生支持 `Plan`、`Agent` 与 `--worktree` 交互研发，配套 `ccswitch_admin.py` 直连本地卡片数据库；跨端受调时保留真实登录态执行长上下文审查与实现 |
| **DeepSeek Harness** (`dsh`) | `~/.dsh` 受管围栏规则、三项课题技能与原生文件沙箱（`no_lifecycle_hooks`） | 原生支持 `plugin`、`patch` 与文件沙箱交互研发；跨端受调时承担快速代数推导、离线验证与独立复核 |
| **云盘提纯与静态接力** | `sync-mirror` 云盘目录与 `handoff/` 交接区 | 自动去噪汇聚四端对话 Markdown、顶层工件、课题锚点与脱敏卡片结构，跨机安全接力 |

### 2. 典型研发场景

| 典型场景 | 操作方式 | 执行与验证保障 |
| --- | --- | --- |
| **任一端主控原生多代理闭环** | 在当前打开的主客户端直接推进规划、编码与本端原生子代理 | 免票据直通，大规模规划前由原生提问卡确认纯本端闭环或指定环节混编异端，微内核钩子全程守护禁区与弹卡完整性 |
| **跨端对等盲审或专项协作** | 经 `peer_agent.py --preset <review\|clean\|work\|interactive>` 按需点名异端 | 动态解析本机真实模型表，单层防套娃隔离，完工自动写入 `.agents/subagent_receipts/` 原子回执 |
| **论文三工件隔离成稿与覆盖核验** | 先跑公理与 `coverage_gate.py` 脱壳为事实卡，再在干净上下文整篇执笔 | `check-grounding --mode paper` 核验科学数值与定理环境守恒，支持 `--preset clean` 异构净室盲读查断层 |
| **发版前两阶段确定性门禁** | 先推送至远端主干待跨平台 CI 跑完，再运行 `release_gate.py` | 机械核验版本真源一致、标签唯一且远端 CI 全绿后，方可创建不可变发布标签 |

![日常课题协作与配置仓库维护流程](docs/assets/user-and-evolution-flow.svg)

![按需公理审查与硬状态机架构](docs/assets/axiom-machine-architecture.svg)

## 四、文档导航与目录结构

| 阅读目标 | 对应文档 |
| --- | --- |
| **本机实战流程：四端对称协同、三行课题锚点、对等工兵四档预设、云盘提纯镜像、覆盖门禁与三工件写作** | [日常工作流指南](docs/workflow-guide.md) |
| **架构与运维参考：五层公理同构底座、唯一安全原语、三端微内核钩子、受管围栏同步与精确卸载** | [架构设计与钩子说明](docs/architecture-and-hooks.md) |
| **按需技能规程：防伪门禁与对等工兵、三工件学术写作、形式化公理内核与上游维护** | [cae-harness](template/user-guard/skills/cae-harness/SKILL.md) · [cae-writing](template/user-guard/skills/cae-writing/SKILL.md) · [cae-axioms](template/user-guard/skills/cae-axioms/SKILL.md) · [fleet-evolve](template/user-guard/skills/fleet-evolve/SKILL.md) |
| **插件索引、维护说明、更新日志、时间戳与开源合规** | [插件索引](template/user-guard/README.md) · [维护说明](AGENTS.md) · [更新日志](CHANGELOG.md) · [时间戳说明](.timestamps/README.md) · [LEGAL.md](LEGAL.md) · [SECURITY.md](SECURITY.md) · [CONTRIBUTING.md](CONTRIBUTING.md) · [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) |

```text
Antigravity_Codex_ClaudeCode_DeepSeekHarness/
├── README.md, AGENTS.md, CHANGELOG.md  # 入口总览、五层同构维护说明与版本演进记录
├── LICENSE, NOTICE, CITATION.cff       # Apache License 2.0、归属与学术引用元数据
├── LEGAL.md, SECURITY.md               # 商标免责边界、合规说明与漏洞披露政策
├── CONTRIBUTING.md, CODE_OF_CONDUCT.md # DCO 贡献流程与社区行为准则
├── install.py, install.ps1, install.sh # 四端原子分发、零写盘升级体检与受管围栏精确卸载
├── docs/                               # 日常工作流指南、五层架构与钩子参考及 6 张架构 SVG
├── template/
│   ├── _shared/                        # 三端只读代理与按端去重对等工兵统一语义源
│   ├── user-guard/                     # 共用规则、L0 原语、L2 微内核钩子、L1/L3/L4 脚本与四项技能真源
│   └── codex/, claude/                 # Codex 与 Claude Code 宿主钩子、去重代理卡片与 CC Switch 管理工具
└── tests/                              # AST 单向分层门禁、安装器、微内核钩子、对等工兵、镜像器与公理离线回归
```

## 五、资助致谢、English Overview 与开源许可

### 1. 资助致谢

作者在**国家留学基金管理委员会**（简称**国家留学基金委**，**China Scholarship Council, CSC**）资助的留学期间完成本项目（学号 `202506280162`，批准文号 `留金选[2025]37号`）；截至本版本，未获得其他专项经费资助。

### 2. English Overview

`Antigravity_Codex_ClaudeCode_DeepSeekHarness` is a single-source, dual-environment configuration and deterministic verification toolkit for scientific computing (CAE, CFD, FEA, numerical PDE solvers, HPC) and high-reliability software engineering, built strictly on the Python 3.11+ standard library (with optional zero-Mathlib Lean 4 kernel checks):

1. **Four-Client Symmetric First-Class Control + Five-Layer Axiom-Isomorphic Architecture (Windows, WSL2, Linux)**: Structured along a strict `L4 -> L3 -> L2 -> L1 -> L0` unidirectional DAG isomorphic to `cae-axioms`. Across **Google Antigravity**, **OpenAI Codex**, **Claude Code**, and **DeepSeek Harness**, any client operates as a symmetric first-class master session with dual-mode fenced rules, deterministic coverage and release gates, microkernel single-entry lifecycle hooks, deduplicated subagent cards, and surgical `--uninstall` preserving local overrides.
2. **Symmetric Peer Agent & Dynamic-Static Cloud-Drive Mirror**: Provides a pure-stdlib cross-client driver (`peer_agent.py`) with dynamic local model resolution, four invocation presets, single-hop recursion blocking, and atomic workspace receipts, paired with `sync-mirror` for denoised multi-client conversation, artifact, and redacted provider-card mirroring.

Developed under China Scholarship Council (CSC) funding (No. `202506280162`, Approval No. `留金选[2025]37号`). Independent open-source project unaffiliated with any vendor, provided **"AS IS"** under [Apache License 2.0](LICENSE) (`Copyright 2026 Xinyu Li (Xinyu-Li-1997)`); see [NOTICE](NOTICE), [LEGAL.md](LEGAL.md), and [SECURITY.md](SECURITY.md).

### 3. 开源许可、商标声明与免责边界

本项目采用 [Apache License 2.0](LICENSE)（`Copyright 2026 Xinyu Li (Xinyu-Li-1997)`）；再分发须依第 4(d) 条保留 [NOTICE](NOTICE) 归属声明。

- **独立项目与商标**：本项目为个人独立开源工具，与文中提及的厂商及第三方工具链无官方关联或背书，未内嵌任何第三方源码；相关商标归各自权利人所有，详见 [LEGAL.md](LEGAL.md)。
- **免责与安全边界**：本仓库按现状提供且不附带任何明示或默示担保，维护者不承担使用引起的损失（法律强制规定不得免除的除外）；未经独立人工验证与法定审定，不得直接用于安全关键生产决策。
- **本地运行与合规**：核心校验与钩子在本地或用户受控沙箱运行且无遥测，联网、云盘同步与编译操作均按用户指令触发，合规与数据备份责任由用户自行承担。完整治理细则见 [LEGAL.md](LEGAL.md)、[SECURITY.md](SECURITY.md)、[CONTRIBUTING.md](CONTRIBUTING.md) 与 [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)。
