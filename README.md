# 面向科学计算与工程研发的四客户端配置与验证工具

[![DOI](https://img.shields.io/badge/DOI-10.5281%2Fzenodo.24293507-blue.svg)](https://doi.org/10.5281/zenodo.24293507)
[![CI](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/actions/workflows/ci.yml/badge.svg)](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness)](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/releases)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B_stdlib-3776AB.svg)](install.py)

本仓库面向 **CAE、计算流体力学**（**CFD**）、**有限元分析**（**FEA**）、**偏微分方程**（**PDE**）**数值求解器、高性能计算**（**HPC**）与高可靠系统软件工程，为 **Google Antigravity**（`agy`）、**OpenAI Codex**（`codex`）、**Claude Code**（`claude`）与 **DeepSeek Harness**（`dsh`）提供统一的工程规则、低开销后台安全防护与离线核验工具链。

**只安装其中一个客户端即可独立使用**；本机装有多个客户端时，可按擅长方向跨端协作。全仓核心仅依赖 Python 3.11+ 标准库，支持 Windows、WSL2 与 Linux（可选调用本机 Lean 4 编译器做零 Mathlib 纯核校验）。

> **独立开源提示**：本项目为个人独立开源适配工具，与上述各厂商及第三方工具链无官方关联或背书，全部内容按现状提供；使用前请查阅 [LEGAL.md](LEGAL.md)。

快速跳转：[设计结构与核心能力](#一设计结构与核心能力) · [安装与快速上手](#二安装与快速上手) · [日常使用与四端配合](#三日常使用与四端配合) · [文档导航与目录结构](#四文档导航与目录结构) · [资助致谢与开源许可](#五资助致谢english-overview-与开源许可)

---

## 一、设计结构与核心能力

### 1. 四层模块化设计与双通道协作

本仓库不替代任何官方客户端，也不要求改变日常主会话操作习惯。系统按职责划分为四个清晰的层次：

1. **共享原语与工程规则层**：全仓共用唯一底层安全原语，统一负责原子写盘、跨平台文件锁与路径链接校验；工程规则 `R0–R11` 经按端条件裁剪后分发，自动保留用户自定义尾段。
2. **低开销单入口防护层**：Antigravity、Codex 与 Claude Code 在每个生命周期事件仅启动单个受限短进程，常态下以零锁只读快通道放行，减少对交互响应的干扰；DeepSeek Harness 依托原生文件沙箱与外部快照保护目录边界。
3. **跨端调度与隔离工作树层**：真包化的 `cae-harness` 负责跨客户端无头派工、跨工作区只读参考文件暂存、可写任务隔离工作树与原子回写，并提供分片阅读、跨端查盲区、机械对账与文档事实校核四项离线工具。
4. **按需课题技能与本机配置层**：面向学术写作的 `cae-writing` 与面向公理审查的 `cae-axioms` 均在点名时加载，不挂载常驻钩子；公共角色映射与运行参数存于 [fleet_profile.json](template/user-guard/skills/cae-harness/fleet_profile.json)，本机私有选卡与停用覆盖写入不进 Git 的同级 `fleet_profile.local.json`。

协作方式遵循单一原则：同客户端内的规划、检索与多代理任务直接走宿主原生能力（免额外票据）；需要跨端盲审、隔离编码验收或大仓库分片审阅时，交由 `cae-harness` 外部无头通道受控执行。

![四客户端协作总览：入口、子代理通道与后台校验](docs/assets/user-panorama-overview.svg)

### 2. 核心能力清单

同步至用户级配置目录后，提供以下六类能力（前两类自动生效，其余按需调用）：

| 能力模块 | 生效方式 | 主要用途与边界 | 深入阅读 |
| --- | --- | --- | --- |
| **共用工程规则（`R0–R11`）** | 同步后自动加载 | 规范中文工程表达、原文行号复核、写边界与验收判据，按端裁剪并保留个人尾段 | [全局规则模板](template/user-guard/rules/AGENTS.md) |
| **后台安全防护** | 同步后自动运行 | 守卫项目外写删与裸调无头 CLI，自动压缩后恢复原话与未决票据，默认温和交接提醒，回合结束核验空白交付、测试成败与外部账单 | [钩子与协议映射](docs/architecture-and-hooks.md#三全通道确认票据与三端单入口钩子机制) |
| **只读审查代理（`readonly-*`）** | 同端直接呼出 | 三端同源的原文摘录、逐行核对与独立推导角色，禁止修改文件或运行测试 | [代理语义源](template/_shared/agents_spec.json) |
| **跨端调度与离线核验（`cae-harness`）** | 跨端或手动按需调用 | 支持点名锁端、四级隔离、参考文件暂存、隔离工作树回写，以及分片评估、跨端核对、机械对账与文档卫生校验 | [工作流指南](docs/workflow-guide.md#三任务分流显式点名与隔离级别) · [技能规程](template/user-guard/skills/cae-harness/SKILL.md) |
| **按需专项技能** | 仅点名加载（零常驻钩子） | `cae-writing` 规范论文、专著、报告与审稿回复写作；`cae-axioms` 提供双档公理状态机、净室复演与可选 Lean 4 校验 | [写作规范](template/user-guard/skills/cae-writing/SKILL.md) · [公理状态机](template/user-guard/skills/cae-axioms/SKILL.md) |
| **安装体检与运维配套** | 安装或维护时手动执行 | `install.py` 提供声明式安装、零写盘漂移体检与双环境检查；Claude 可选切卡与本地回环路由；`fleet-evolve` 仅留本仓维护 | [运维与卸载](docs/architecture-and-hooks.md#五声明式安装上游维护本地路由与精确卸载) · [维护规程](template/user-guard/skills/fleet-evolve/SKILL.md) |

---

## 二、安装与快速上手

> **执行前提示**：安装与切卡脚本会写入用户配置目录或本机数据库，按现状提供且无担保；执行前请先预览并备份，详见 [LEGAL.md](LEGAL.md)。

1. **准备官方客户端**：安装至少一个上述官方客户端并完成官方登录或配置 API Key。本仓库不内置第三方反向代理，也不修改账号凭据；如需启用纯核 Lean 4 校验，可另行安装 Lean 4 工具链。
2. **预览并同步至用户目录**：克隆仓库后在根目录执行同步脚本（Windows 使用 `python -B -X utf8`，WSL2 与 Linux 使用 `python3 -B -X utf8`）：

   ```powershell
   python -B -X utf8 install.py --dry-run --yes   # 1. 只读预览拟写入路径（零磁盘改动）
   python -B -X utf8 install.py                   # 2. 确认后同步至本机已安装客户端目录
   python -B -X utf8 install.py --audit-upgrade   # 3. 零写盘检查配置漂移、四端能力与双端对齐
   ```

   安装脚本仅写入用户主目录下的客户端配置路径，不向课题仓库写入文件，也不向外分发上游维护技能。可附加 `--app` 限定目标客户端；同时在 Windows 与 WSL2 开发时，须在两侧分别同步；Codex 首次安装后须在交互终端执行一次 `/hooks` 确认钩子信任。
3. **进入课题目录直接研发**：打开任意课题仓库启动客户端即可工作，无需复制任何配置文件。个人选卡或局部覆盖可写入同级 `fleet_profile.local.json`，后续升级同步时自动保留。

---

## 三、日常使用与四端配合

### 1. 四客户端同步边界与日常配合

各端均遵循同端用原生、跨端交调度的分工；原生模式详细用法见 [四客户端原生模式配合指南](docs/workflow-guide.md#二四客户端原生模式配合指南)：

| 客户端 | 同步目录与防护方式 | 日常使用方式 |
| --- | --- | --- |
| **Antigravity** (`agy`) | `~/.gemini/config/plugins/`<br>`user-guard`（单入口 4 钩子，不动 `GEMINI.md`） | 同端直接使用 `/plan`、`/grill-me`、`/teamwork`、`/swarm`、`/boost`、`/goal`、`/compact`、`/browser` 与只读代理；单装不含 `clean_room`，跨端盲审可配合其余三端 |
| **Codex** (`codex`) | `~/.codex`<br>单入口 5 钩子（策略落盘保护信任哈希） | 首次同步后执行 `/hooks` 确认信任；工具门禁对 `Bash` 越界按 fail-closed 拦截并与系统沙箱互补；同端用 `spawn_agent` 与 `review`，跨端交 `cae-harness` |
| **Claude Code** (`claude`) | `~/.claude`<br>`settings.json` 单入口 5 钩子 | 同端使用 `Plan`、`Agent`（平台级只读硬化）、`--worktree` 与 `--bg`；支持官方直连或按需配套切卡与本地路由，跨端核验交 `cae-harness` |
| **DeepSeek Harness** (`dsh`) | `~/.dsh`<br>裁剪规则、三技能与原生文件沙箱 | 同步后即用，适合单端快查或承担跨端 `fast`、`code`、`review` 与 `clean_room` 盲审；当前无生命周期钩子，由原生沙箱与外部快照保障边界 |

### 2. 六类典型研发场景

日常研发可直接按目标表述需求，无需记忆冗长参数；完整示例见 [日常工作流指南](docs/workflow-guide.md#一总体流程与子代理通道选择)：

| 典型场景 | 对话表述示例 | 后台执行与核验方式 |
| --- | --- | --- |
| **局部改动与同端协作** | “修正边界法向符号并补充单测”或直接启动宿主原生多代理 | 由当前客户端直接执行并免额外票据，全程守卫项目外写边界 |
| **点名跨端客户端或模型** | “用 Codex 高强度审查通量模块的守恒实现” | 按最高优先级锁定指定客户端与挡位；不可用时明确报错，不静默降级 |
| **大仓库分片审阅与查盲区** | “先评估求解器体积，分片让两端独立审阅并核对盲区” | 先离线评估并切分保守波次，获批执行后输出覆盖矩阵与分歧清单 |
| **跨工作区参考与双盲设计** | “引用外部标准文档对照本仓库，由两端独立给出重构方案” | 跨工作区参考文件安全暂存并自动清理；双端在空上下文独立生成方案 |
| **隔离工作树编码与定量验收** | “实现二维 Euler HLLC 通量并跑通守恒单测，附对账表” | 可写流在隔离工作树中修改并运行验收命令，通过后原子回写并产出对账表 |
| **文档重写、盲读与事实校核** | “按 `cae-writing` 重写报告，净室盲读并跑全仓校核” | 按体裁加载写作规范与净室盲审，全仓运行 `check-grounding` 核验事实与卫生 |

![日常课题协作与配置仓库维护流程](docs/assets/user-and-evolution-flow.svg)

### 3. 按需公理审查与配置仓维护

- **按需公理审查（`cae-axioms`）**：处理前提冲突拆解、多模块边界核对或连续介质建模公理审查时，点名加载 [cae-axioms](template/user-guard/skills/cae-axioms/SKILL.md)。它提供通用工程与科学计算双档硬状态机，严格区分离线结构通过与独立净室复演终态，并支持本机 Lean 4 纯核校验；文献溯源见 [分层文献与边界声明](template/user-guard/skills/cae-axioms/references/layer-citations.md)。
- **配置仓上游维护（`fleet-evolve`）**：仅在本配置仓库内部使用，不向课题宿主目录分发。详见 [维护规程](template/user-guard/skills/fleet-evolve/SKILL.md) 与 [仓库维护说明](AGENTS.md)。

![按需公理审查与硬状态机架构](docs/assets/axiom-machine-architecture.svg)

---

## 四、文档导航与目录结构

公开文档按读者角色分四级单点维护，按需直达对应章节：

| 阅读目标 | 对应文档 |
| --- | --- |
| **日常研发实战：子代理分流、四端原生用法、参考文件暂存、隔离工作树与 `L1–L4`** | [日常工作流指南](docs/workflow-guide.md) |
| **架构与运维参考：唯一原语、真包模块、单入口钩子、安装计划、双轨体检与卸载** | [架构设计与钩子说明](docs/architecture-and-hooks.md) |
| **跨端调度命令参数与确认票据契约** | [cae-harness 技能规程](template/user-guard/skills/cae-harness/SKILL.md) |
| **按需学术写作与改稿规范（论文、专著、报告与审稿回复）** | [cae-writing 写作规范](template/user-guard/skills/cae-writing/SKILL.md) |
| **按需公理审查、硬状态机、纯核 Lean 4 与文献溯源** | [cae-axioms 公理与状态机](template/user-guard/skills/cae-axioms/SKILL.md) · [分层文献溯源](template/user-guard/skills/cae-axioms/references/layer-citations.md) |
| **上游维护边界与审批门禁** | [fleet-evolve 维护规程](template/user-guard/skills/fleet-evolve/SKILL.md) · [仓库维护说明](AGENTS.md) |
| **插件目录索引、更新日志、时间戳与开源合规** | [插件索引](template/user-guard/README.md) · [更新日志](CHANGELOG.md) · [时间戳说明](.timestamps/README.md) · [LEGAL.md](LEGAL.md) · [SECURITY.md](SECURITY.md) · [CONTRIBUTING.md](CONTRIBUTING.md) · [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) |

```text
Antigravity_Codex_ClaudeCode_DeepSeekHarness/
├── README.md                           # T0 入口总览：四层设计、核心能力与快速上手
├── AGENTS.md, CHANGELOG.md             # 上游维护说明与版本演进记录
├── LICENSE, NOTICE, CITATION.cff       # Apache License 2.0、归属与学术引用元数据
├── LEGAL.md, SECURITY.md               # 商标免责边界、合规说明与漏洞披露政策
├── CONTRIBUTING.md, CODE_OF_CONDUCT.md # DCO 贡献流程与社区行为准则
├── .github/                            # 跨平台离线 CI、Issue 与 PR 模板
├── .timestamps/                        # RFC 3161 时间戳凭证与发版说明
├── install.py, install.ps1, install.sh # 声明式多端安装、零写盘体检与双端核查
├── docs/                               # 实战工作流指南、架构运维参考与 6 张 SVG
├── template/
│   ├── _shared/                        # 三端只读代理统一语义源
│   ├── user-guard/                     # 共用规则、共享原语、单入口钩子、配置与四项技能
│   ├── codex/                          # Codex 单入口钩子与只读子代理模板
│   └── claude/                         # Claude Code 单入口钩子、硬化代理与本地路由
└── tests/                              # 多平台安装、钩子、调度、公理与文档离线回归
```

---

## 五、资助致谢、English Overview 与开源许可

### 1. 资助致谢

作者在**国家留学基金管理委员会**（简称**国家留学基金委**，**China Scholarship Council, CSC**）资助的留学期间完成本项目（学号 `202506280162`，批准文号 `留金选[2025]37号`）；截至本版本，未获得其他专项经费资助。

### 2. English Overview

`Antigravity_Codex_ClaudeCode_DeepSeekHarness` provides shared engineering rules, low-overhead single-entry safety hooks, hardened read-only review agents, and a true-package cross-client verification harness for **Google Antigravity**, **OpenAI Codex**, **Claude Code**, and **DeepSeek Harness** on Windows, WSL2, and Linux. Any single client works standalone; multiple installed clients collaborate by role using only the Python 3.11+ standard library (with optional pure-core Lean 4 checks and zero Mathlib).

Same-host native workflows run directly without extra ticket friction, while workspace write boundaries, compaction recovery, cross-workspace read-only reference staging, isolated worktree commits, cross-client blind reviews, offline reconciliation, on-demand writing guides (`cae-writing`), and on-demand axiom verification (`cae-axioms`) remain deterministically checked. Run `install.py` to sync tailored configs into user-level directories (sync both Windows and WSL2 when using both). Developed under China Scholarship Council (CSC) funding (No. `202506280162`, Approval No. `留金选[2025]37号`). Independent open-source project unaffiliated with any vendor, provided **"AS IS"** under [Apache License 2.0](LICENSE) (`Copyright 2026 Xinyu Li (Xinyu-Li-1997)`); see [NOTICE](NOTICE), [LEGAL.md](LEGAL.md), and [SECURITY.md](SECURITY.md).

### 3. 开源许可、商标声明与免责边界

本项目采用 [Apache License 2.0](LICENSE)（`Copyright 2026 Xinyu Li (Xinyu-Li-1997)`）；再分发须依第 4(d) 条保留 [NOTICE](NOTICE) 归属声明。

- **独立项目与商标**：本项目为个人独立开源工具，与文中提及的厂商及第三方工具链无官方关联或背书，未内嵌任何第三方源码；相关商标归各自权利人所有，详见 [LEGAL.md](LEGAL.md)。
- **免责与安全边界**：本仓库按现状提供且不附带任何明示或默示担保，维护者不承担使用引起的损失（法律强制规定不得免除的除外）；未经独立人工验证与法定审定，不得直接用于安全关键生产决策。
- **本地运行与合规**：核心校验与钩子在本地运行且无遥测，联网与编译操作均按用户指令触发，合规与数据备份责任由用户自行承担。完整治理细则见 [LEGAL.md](LEGAL.md)、[SECURITY.md](SECURITY.md)、[CONTRIBUTING.md](CONTRIBUTING.md) 与 [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)。
