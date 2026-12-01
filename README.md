# 面向科学计算与工程研发的四客户端配置与验证工具

[![DOI](https://img.shields.io/badge/DOI-10.5281%2Fzenodo.24293507-blue.svg)](https://doi.org/10.5281/zenodo.24293507)
[![CI](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/actions/workflows/ci.yml/badge.svg)](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness)](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/releases)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B_stdlib-3776AB.svg)](install.py)

本仓库面向 **CAE、计算流体力学（CFD）、有限元分析（FEA）、偏微分方程（PDE）数值求解器、高性能计算（HPC）与高可靠系统软件工程**，为 **Google Antigravity**（`agy`）、**OpenAI Codex**（`codex`）、**Claude Code**（`claude`）与 **DeepSeek Harness**（`dsh`）提供统一的工程规则、后台安全护航与离线核验工具链。

**只安装其中一个客户端即可独立使用**；同时装有多个客户端时，可按擅长方向跨端协作。全仓核心仅依赖 Python 3.11+ 标准库，支持 Windows、WSL2 与 Linux（可选调用本机 Lean 4 编译器做零 Mathlib 纯核验签）。

> **独立开源提示**：**本项目为个人独立开源适配工具，与上述各厂商及第三方工具链无官方关联或背书，全部内容按现状提供；使用前请查阅 [LEGAL.md](LEGAL.md)。**

快速跳转：[总体架构与能力清单](#一总体架构与提供的能力) · [安装与快速上手](#二安装与快速上手) · [日常怎么用与四端配合](#三日常怎么用四端配合与典型场景) · [文档导航与目录](#四文档分层导航与目录结构) · [致谢与许可](#五致谢english-overview-与开源许可)

---

## 一、总体架构与提供的能力

### 1. 总体三层架构与分工原则

本仓库不替代任何官方客户端，也不要求改变你熟悉的主会话交互方式。整体结构分为三层：

1. **固定安全与工具底座**：包含共用工程规则、三端单入口生命周期钩子与 DSH 原生文件沙箱、只读审查代理，以及纯离线核验与公理审查引擎。
2. **动态配置与本机私有覆盖层**：公共角色映射与运行阈值集中存放在 [fleet_profile.json](template/user-guard/skills/cae-harness/fleet_profile.json)；个人选卡、停用项或更紧的安全上限放入不进 Git 的同级 `fleet_profile.local.json`，升级同步时自动保留。
3. **双通道协作原则**：**同端开发直接走宿主原生能力**（规划、只读并行、手动压缩免额外票据）；**跨端核验走 `cae-harness` 外部无头通道**（空上下文盲审、白名单编码验收、大仓库分片阅读与自动对账）。

![四客户端协作总览：入口、子代理通道与后台校验](docs/assets/user-panorama-overview.svg)

### 2. 仓库提供了哪六大模块（以及各自何时生效）

安装同步到用户主目录后，你获得下面六类能力；其中前两类自动生效，其余按需呼出：

| 模块 | 生效方式 | 提供什么能力与平时怎么用 | 深入文档 |
| --- | --- | --- | --- |
| **1. 共用工程规则（`R0–R11`）** | 同步后自动加载 | 统一中文工程表述、原文行号复核、写边界与验收红线；按客户端协议自动裁剪，保留个人规则尾段 | [全局规则模板](template/user-guard/rules/AGENTS.md) |
| **2. 后台安全护航** | 同步后自动运行 | AGY、Codex、Claude 三端单入口钩子与 DSH 原生沙箱联合防护：拦截越界写删与裸调 CLI，压缩后还原原话与未决票据，默认温和交接提醒，自动追回空白交付并硬核验测试与外部账单 | [钩子与协议映射](docs/architecture-and-hooks.md#三全通道确认票据与三端四阶段钩子) |
| **3. 只读审查代理（`readonly-*`）** | 同端直接呼出（免票据） | 三端同源的原文摘录、逐行核对与独立推导只读角色，禁止修改文件或运行测试，适合源码初筛与文献核查 | [代理语义契约源](template/_shared/agents_spec.json) |
| **4. 跨端调度与离线工具（`cae-harness`）** | 跨端或手动按需调用 | 支持显式点名锁端、四级隔离、白名单编码门禁（`gate`）与四项纯离线工具：分片评估（`read-plan`）、跨端查盲区（`cross-check`）、机械对账（`reconcile`）与文档卫生校验（`check-grounding`） | [工作流指南](docs/workflow-guide.md#三任务分流显式点名与角色选路) · [参数契约](template/user-guard/skills/cae-harness/SKILL.md) |
| **5. 按需专项技能** | **仅点名时加载**（零常驻钩子） | `cae-writing` 规范论文、专著、报告与审稿回复写作；`cae-axioms` 提供双档硬公理状态机、净室复演与可选 Lean 4 纯核验签 | [写作规范](template/user-guard/skills/cae-writing/SKILL.md) · [公理状态机](template/user-guard/skills/cae-axioms/SKILL.md) |
| **6. 安装体检与配套运维** | 安装或维护时手动执行 | `install.py` 负责多端同步、漂移体检与双环境对齐；Claude 可选安全切卡与本地回环路由；仅留本仓的 `fleet-evolve` 负责只读巡检与版本演进 | [运维与精确卸载](docs/architecture-and-hooks.md#五上游维护双轨体检码脱敏本地路由与精确卸载) · [维护规程](template/user-guard/skills/fleet-evolve/SKILL.md) |

---

## 二、安装与快速上手

> **执行前提示**：**安装与切卡脚本会写入用户配置目录或本机数据库，按现状提供且无担保；执行前请先预览并备份，详见 [LEGAL.md](LEGAL.md)。**

1. **准备官方客户端**：安装至少一个上述官方客户端并完成官方登录或配置 API Key。本仓库不内置第三方反向代理，也不修改账号凭据；如需启用纯核 Lean 4 内核验签，可另行安装 Lean 4 工具链。
2. **同步至用户级配置目录**：克隆仓库后在根目录运行同步脚本（Windows 用 `python -B -X utf8`，WSL2 与 Linux 用 `python3 -B -X utf8`）：

   ```powershell
   python -B -X utf8 install.py --dry-run --yes   # 1. 只读预览拟写入路径（零磁盘改动）
   python -B -X utf8 install.py                   # 2. 确认后同步至本机已安装客户端目录
   python -B -X utf8 install.py --audit-upgrade   # 3. 核查配置漂移、四端能力矩阵与双环境对齐
   ```

   安装脚本仅写入用户主目录下的客户端配置路径，不污染业务仓库，也不向课题宿主下发上游维护技能。可附加 `--app` 限定目标客户端；同时在 Windows 与 WSL2 开发时，须在两侧分别同步；Codex 首次安装后请在交互终端执行一次 `/hooks` 确认钩子信任。
3. **进入课题目录直接使用**：打开任意课题仓库启动客户端即可工作，无需复制任何配置文件。个人私有选卡或局部停用覆盖可放入不进 Git 的 `fleet_profile.local.json`。

---

## 三、日常怎么用：四端配合与典型场景

### 1. 四个客户端各自怎么用

无论你主用哪一端，都按“同端用原生、跨端交调度”配合；各原生模式的详细说明见 [四客户端原生模式与本仓库协作指南](docs/workflow-guide.md#二四客户端原生模式与本仓库协作指南)：

| 客户端 | 同步目录与防护边界 | 平时怎么用（原生模式与本仓库配合） |
| --- | --- | --- |
| **Antigravity** (`agy`) | `~/.gemini/config/plugins/`<br>`user-guard`（单入口 4 钩子，不动 `GEMINI.md`） | 同端直接用 `/plan`、`/grill-me`、`/teamwork`、`/swarm`、`/boost`、`/goal`、`/compact`、`/browser` 与只读代理；单装不含 `clean_room`，跨端盲审配合其余三端 |
| **Codex** (`codex`) | `~/.codex`<br>单入口 5 钩子（策略落盘护信任哈希） | 首次同步后执行 `/hooks` 确认信任；`PreToolUse` 按 fail-closed `deny` 拦 `Bash` 越界并与 OS 沙箱互补；同端用 `spawn_agent` 与 `/review`，跨端走 `cae-harness` |
| **Claude Code** (`claude`) | `~/.claude`<br>`settings.json` 单入口 5 钩子 | 同端用 `Plan`、`Agent`（平台硬化只读代理）、`--worktree`、`--bg`；支持官方直连或配套 `ccswitch_admin.py` 与本地回环路由，跨端核验交 `cae-harness` |
| **DeepSeek Harness** (`dsh`) | `~/.dsh`<br>裁剪规则 + 三技能 + 原生文件沙箱 | 安装后即用，适合单端快查，或作为外部无头通道的 `fast`、`code`、`review` 角色与 `clean_room` 净室节点；当前无生命周期钩子，由原生沙箱与外部快照兜底 |

### 2. 六类常见课题任务怎么开口

日常研发中无需背诵命令，直接按目标对话即可；核心流程见 [日常工作流指南](docs/workflow-guide.md#一系统总览与子代理通道选择)：

| 常见场景 | 直接怎么说（指令示例） | 后台如何执行与把关 |
| --- | --- | --- |
| **局部修改与同端编排** | “修正边界法向符号并补个单测”或直接发起宿主原生多代理 | 主会话或宿主原生编排免票据放行，全程守卫工作区写边界 |
| **点名跨端客户端或模型** | “用 Codex 高强度审查 `src/flux/` 守恒实现” | 按最高优先级锁定目标客户端与挡位；不可用时直接报错，不静默降级 |
| **大仓库分片审阅与查盲区** | “先评估求解器体积，分片让两端独立审阅并核对盲区” | `read-plan` 按安全窗口切分波次，获批执行后由 `cross-check` 输出覆盖矩阵与分歧 |
| **双端无草稿独立设计** | “请两家客户端各自独立给并行重构方案，不看当前草稿” | 通过空上下文隔离或并行批次独立生成方案，再逐项对比取舍，避免锚定偏见 |
| **白名单编码与自动对账** | “实现二维 Euler HLLC 通量并跑通守恒单测，附对账表” | `gate` 锁写入范围并跑通验收命令，完工自动输出 `reconcile` 对账表与 `L1–L4` 证据 |
| **文档润色、脱敏与事实校核** | “按 `cae-writing` 润色章节，净室盲读并跑全仓文档校核” | 点名加载写作规范与净室盲审，全仓运行 `check-grounding --strict --doc-hygiene` 查错漏 |

![日常课题协作与配置仓库维护流程](docs/assets/user-and-evolution-flow.svg)

### 3. 按需公理审查（`cae-axioms`）与配置仓维护（`fleet-evolve`）

- **按需公理审查（零常驻钩子）**：遇到前提冲突拆解、多模块边界对账或连续介质建模公理审查时，点名调用 [cae-axioms](template/user-guard/skills/cae-axioms/SKILL.md)。它支持通用工程与科学计算双档状态机，严分离线结构通过与独立净室复演终态，并支持本机 Lean 4 零 Mathlib 真内核重放；经典文献溯源见 [分层文献与边界声明](template/user-guard/skills/cae-axioms/references/layer-citations.md)。
- **配置仓库上游维护（仅留本仓）**：普通课题目录不开放此模式；在本配置仓库内可用 [fleet-evolve](template/user-guard/skills/fleet-evolve/SKILL.md) 执行只读巡检、机制整理或全面演进，严守防自改写红线。调整推荐矩阵与阈值、写宿主机全局目录、跨版本升级科学包 ABI 及执行 `git push` 均须先获用户批准。

![按需公理审查与硬状态机架构](docs/assets/axiom-machine-architecture.svg)

---

## 四、文档分层导航与目录结构

公开文档按读者角色分四级单点维护，需要深入了解哪一块可直接跳转：

| 阅读目标 | 对应文档 |
| --- | --- |
| **日常研发全流程：子代理二选一、四端原生用法、分片阅读、Euler 示例与 `L1–L4`** | [日常工作流指南](docs/workflow-guide.md) |
| **原理与运维排查：模块表、单入口钩子、预算公式、20 项体检码、切卡路由与精确卸载** | [架构设计与钩子说明](docs/architecture-and-hooks.md) |
| **跨端调度脚本与确认票据参数契约** | [cae-harness 技能规程](template/user-guard/skills/cae-harness/SKILL.md) |
| **按需学术写作规范（论文、专著、报告与审稿回复）** | [cae-writing 写作规范](template/user-guard/skills/cae-writing/SKILL.md) |
| **按需公理审查、硬状态机、纯核 Lean 4 与经典文献溯源** | [cae-axioms 公理与状态机](template/user-guard/skills/cae-axioms/SKILL.md) · [分层文献溯源](template/user-guard/skills/cae-axioms/references/layer-citations.md) |
| **上游维护流程、公理元更新边界与审批门禁** | [fleet-evolve 维护规程](template/user-guard/skills/fleet-evolve/SKILL.md) · [仓库维护说明](AGENTS.md) |
| **插件模板索引、更新日志、时间戳与合规治理** | [插件索引](template/user-guard/README.md) · [更新日志](CHANGELOG.md) · [时间戳说明](.timestamps/README.md) · [LEGAL.md](LEGAL.md) · [SECURITY.md](SECURITY.md) · [CONTRIBUTING.md](CONTRIBUTING.md) · [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) |

```text
Antigravity_Codex_ClaudeCode_DeepSeekHarness/
├── README.md                           # T0 入口总览：总体架构、六大能力、安装与日常用法
├── AGENTS.md, CHANGELOG.md             # 上游配置仓库维护说明与版本更新日志
├── LICENSE, NOTICE, CITATION.cff       # Apache License 2.0、归属与学术引用元数据
├── LEGAL.md, SECURITY.md               # 商标免责边界、合规说明与漏洞披露政策
├── CONTRIBUTING.md, CODE_OF_CONDUCT.md # DCO 贡献流程与社区行为准则
├── .github/                            # 跨平台离线 CI 流水线、Issue 与 PR 合规模板
├── .timestamps/                        # RFC 3161 时间戳凭证与 DOI 发版说明
├── install.py, install.ps1, install.sh # 按端裁剪同步、四端探针、双端对齐与 ABI 检查
├── docs/                               # 日常工作流、四端原生模式、架构参考与 6 张 SVG
├── template/
│   ├── _shared/                        # 三端只读代理统一语义契约源
│   ├── user-guard/                     # 共用规则 (R0–R11)、单入口钩子、配置与四项技能
│   ├── codex/                          # Codex 单入口事件钩子与只读子代理模板
│   └── claude/                         # Claude Code 单入口钩子、硬化代理与本地路由
└── tests/                              # 多平台安装、钩子、调度、公理与文档离线回归
```

---

## 五、致谢、English Overview 与开源许可

### 1. 资助致谢

作者在**国家留学基金管理委员会**（简称**国家留学基金委**，**China Scholarship Council, CSC**）资助的留学期间完成本项目（学号 `202506280162`，批准文号 `留金选[2025]37号`）；截至本版本，未获得其他专项经费资助。

### 2. English Overview

`Antigravity_Codex_ClaudeCode_DeepSeekHarness` provides shared engineering rules, background safety hooks, read-only review agents, and offline verification tools for **Google Antigravity**, **OpenAI Codex**, **Claude Code**, and **DeepSeek Harness** on Windows, WSL2, and Linux. Any single client works standalone; multiple installed clients collaborate by role using only the Python 3.11+ standard library (with optional pure-core Lean 4 verification and zero Mathlib).

Same-host native workflows run directly without extra ticket friction, while workspace write boundaries, compaction recovery, cross-client blind reviews, offline reconciliation, on-demand writing guides (`cae-writing`), and on-demand axiom verification (`cae-axioms`) remain deterministically checked. Run `install.py` to sync tailored configs into user-level directories (sync both Windows and WSL2 when using both). Developed under China Scholarship Council (CSC) funding (No. `202506280162`, Approval No. `留金选[2025]37号`). Independent open-source project unaffiliated with any vendor, provided **"AS IS"** under [Apache License 2.0](LICENSE) (`Copyright 2026 Xinyu Li (Xinyu-Li-1997)`); see [NOTICE](NOTICE), [LEGAL.md](LEGAL.md), and [SECURITY.md](SECURITY.md).

### 3. 开源许可、商标声明与重要免责提示

本项目采用 [Apache License 2.0](LICENSE)（`Copyright 2026 Xinyu Li (Xinyu-Li-1997)`）；再分发须依第 4(d) 条保留 [NOTICE](NOTICE) 归属声明。

- **独立项目与商标**：**个人独立开源工具，与文中厂商及第三方工具链无官方关联或背书，未内嵌任何第三方源码；相关商标归各自权利人所有，见 [LEGAL.md](LEGAL.md)。**
- **免责与安全边界**：**按现状提供且无任何担保，维护者不承担使用损失（法定不得免除的除外）；未经独立人工验证与法定审定，不得直接用于安全关键生产决策。**
- **运行与合规**：**核心校验与钩子本地运行无遥测，联网与编译行为均按用户指令触发，合规与备份责任由用户自担。** 详见 [LEGAL.md](LEGAL.md)、[SECURITY.md](SECURITY.md)、[CONTRIBUTING.md](CONTRIBUTING.md) 与 [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)。
