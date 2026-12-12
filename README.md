# 面向科学计算与工程研发的多客户端配置与验证工具

[![DOI](https://img.shields.io/badge/DOI-10.5281%2Fzenodo.24293507-blue.svg)](https://doi.org/10.5281/zenodo.24293507)
[![CI](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/actions/workflows/ci.yml/badge.svg)](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness)](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/releases)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B_stdlib-3776AB.svg)](install.py)

本仓库为 **Google Antigravity、OpenAI Codex、Claude Code 和 DeepSeek Harness** 提供一套共用的工程配置与科研核验工具。研究人员可以在任一客户端中独立开展课题，需要交叉复核时再调用另一端。切换客户端或计算环境后，仍可依据同一份课题基准审查推导、程序和计算结果。

本项目面向科学计算、计算机辅助工程（CAE）和高可靠性软件研发，适用于计算流体力学（CFD）、有限元分析（FEA）、偏微分方程（PDE）数值求解及高性能计算（HPC）。以有限体积求解器为例，从界面通量的守恒推导到论文中的收敛曲线，研究人员需要分别核实推导、计算与表述三个环节。

- **推导的适用条件**。公理机器检查推导步骤能否衔接，指出结论依赖的未证前提，并可用有限模型检验反例或调用 Lean 核验指定的项目证明。
- **程序与算例的一致性**。客户端依据共用规则审查离散算子和边界条件。独立脚本核对计划中的算例、对比方法和图表是否齐全，并追溯每项结果的原始输入与计算批次。
- **论文和交接资料的可复核性**。文稿检查器比较改稿前后的数值、单位和定理条件。跨设备协作时，可将选定的课题记录和交接材料导出至云盘，保留原始数据与代码的独立管理方式。

核心脚本仅使用 Python 3.11 及以上版本的标准库，可在 Windows、WSL 2 和 Linux 上运行。离线检查可单独使用。调用模型需要相应客户端和账号，编译形式化证明另需本地 Lean 4 工具链。

[安装与基本使用](#一安装与基本使用流程) · [四端协作](#二多客户端配置与跨端协作) · [科研核验体系](#三核心模块与科研核验体系) · [文档与目录](#四文档导航与目录结构) · [致谢与许可](#五资助致谢english-overview-与开源许可)

## 一、安装与基本使用流程

<a id="一先试跑一次"></a>

### 1. 离线检查与环境验证

下载[发行版源码](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/releases)并解压，或克隆本仓库。在包含 `install.py` 与 `template/` 的**配置仓库根目录**打开终端。下列命令检查本页的文档规范，无须安装客户端或修改用户配置。

Windows PowerShell 使用以下命令。

```powershell
python --version
python -B -X utf8 template/user-guard/skills/cae-harness/scripts/cae_harness.py check-grounding --target README.md --strict --doc-hygiene
```

WSL 2 与 Linux 使用以下命令。

```bash
python3 --version
python3 -B -X utf8 template/user-guard/skills/cae-harness/scripts/cae_harness.py check-grounding --target README.md --strict --doc-hygiene
```

原版首页的预期结果为 `checked_file_count` 等于 1、`finding_count` 等于 0，退出码为 0。找不到脚本时先检查当前目录。检查报告列出问题时，按其中的文件名和行号复核。

<a id="二安装到一个客户端"></a>

### 2. 客户端选择与配置安装

先通过厂商提供的渠道安装并登录所需客户端。仓库安装器将规则、技能及相应的辅助程序分发到本侧用户目录，默认保留已有模型偏好。若同时使用 Windows 和 WSL 内的客户端，须在两个环境中分别安装配置。

| 安装范围 | 选项 | 适用情形 |
| --- | --- | --- |
| 单个客户端 | `--app antigravity`、`--app codex`、`--app claude` 或 `--app dsh` | 首次使用，或只更新指定端 |
| 本机已安装的客户端 | `--app auto`，可省略 | 根据本侧探测结果选择目标 |
| Antigravity 和 Codex | `--app both` | 固定的双端组合 |
| 多端统一分发 | `--app all` | 同步前三端，检测到 DSH 程序或配置目录时一并处理 |

以下以 Codex 为例。WSL 和 Linux 将命令开头的 `python` 换为 `python3`。选择其他安装范围时，预演、安装与核验使用相同的 `--app` 选项。

```powershell
python -B -X utf8 install.py --probe-apps
python -B -X utf8 install.py --app codex --dry-run
```

核对预演列出的目标路径与文件变化，备份个人配置。确认范围后执行安装，并检查已分发的配置。

```powershell
python -B -X utf8 install.py --app codex
python -B -X utf8 install.py --app codex --audit-upgrade
```

重开客户端，首次使用 Codex 时通过 `/hooks` 核对钩子命令和来源并确认信任。巡检报告中的 `summary.evaluated_clients` 应包含所选端。若 `drift_files` 中仍有文件，或 `summary.recommended_actions` 列出了待处理项，参见[安装与升级说明](docs/architecture-and-hooks.md#二安装与升级)。

<a id="三回到自己的课题"></a>

### 3. 课题初始化与首次审查

在客户端中打开待研究的**课题根目录**。求解器、论文和数据继续保存在课题中，无须复制本仓库的配置模板。在 `.cae/project_anchors.md` 中记录控制方程与验收指标、已排除的方案以及当前采用的数据批次。

首次审查可以在对话框中提交一项范围明确的任务。

> 请只读检查课题说明与边界通量实现，列出控制方程、初始条件和边界条件所对应的文件与行号。将需要运行算例才能确认的性质单独列出。

依据原文件核对结论，再决定是否修改程序或运行算例。[日常使用指南](docs/workflow-guide.md)以二维可压缩流动为例，说明如何从上述审查继续完成推导、交叉复核、数据验收和论文修订。

<a id="四检查更新和卸载"></a>

### 4. 更新与卸载

在配置仓库执行 `python -B -X utf8 install.py --full-scan`，可按客户端和运行环境分别核对应用程序、命令行工具、编辑器扩展、远程服务与受管配置。该命令会查询公开发行源。仅查看本机记录时加 `--offline`，只检查当前系统时加 `--local-only`。

先看 `summary.inventory_complete` 与 `summary.incomplete_environments`，再核对 `summary.updates`、`summary.conflicts` 和 `summary.needs_review`。已列入清单的项目仍可能需要人工核实。配置更新沿用安装流程，客户端程序按各自的发行渠道升级。

卸载前先预演，明确选择要移除配置的客户端。

```powershell
python -B -X utf8 install.py --app codex --uninstall --dry-run
```

确认预演成功且目标无误后，单独执行卸载命令。

```powershell
python -B -X utf8 install.py --app codex --uninstall
```

安装器按受管清单和规则标记确定移除范围。个人规则、本机覆盖和其他设置的保留方式见[运维参考](docs/architecture-and-hooks.md)。

## 二、多客户端配置与跨端协作

### 1. 客户端原生功能与仓库适配

规划、交互审批、子代理调度与工具权限由各客户端提供。仓库统一工程规则和核验方法，按客户端支持的接口安装辅助功能。下表列出默认位置及常用入口，具体命令以本机客户端提供的功能为准。

| 客户端 | 默认配置位置 | 原生功能示例 | 仓库提供的适配 |
| --- | --- | --- | --- |
| Antigravity（`agy`） | `~/.gemini/config/plugins/user-guard` | `/plan`、`/teamwork`、工作流 | 插件、课题技能、代理卡片和四类钩子事件 |
| Codex（`codex`） | `~/.codex` | `/plan`、`/review`、原生子代理和沙箱 | 用户规则、课题技能、代理卡片和钩子，交接策略单独保存 |
| Claude Code（`claude`） | `~/.claude` | `/plan`、`/agents`、工作树隔离 | 用户规则、课题技能、代理卡片、钩子及可选的 CC Switch 管理工具 |
| DeepSeek Harness（DSH，`dsh`） | `~/.dsh` | 规划、子代理、工作流和文件沙箱 | 用户规则和课题技能，沿用原生代理机制，当前不注册本仓库的生命周期钩子 |

![四客户端的配置范围、本端研发、跨端协作与科研核验](docs/assets/user-panorama-overview.svg)

### 2. 研发分工与权限设置

日常任务默认由当前客户端完成。Antigravity、Codex 和 Claude Code 均可使用三类只读代理，分别承担原文提取、独立推导和验收复核。DSH 通过原生子代理承担相应任务。需要其他客户端参与时，应明确指定目标端和可供审查的材料。

跨端调用使用 `peer_agent.py`，复用目标端在当前环境的登录状态。默认请求后台只读审查并允许技能。可以指定模型和推理强度，也可以分别选择交互方式、工作区权限和技能设置。各端支持的参数组合不同，执行前须核对[调用预演与回执](docs/workflow-guide.md#三跨端调用与权限设置)。

| 研发场景 | 任务分工 | 主要核验依据 |
| --- | --- | --- |
| 离散格式推导 | 主会话列出假设，独立审查者核对符号、适用域和遗漏条件 | 原文、推导图、反例或项目证明 |
| 求解器修改 | 实现人员修改已授权的模块，审查者核对界面通量和边界处理 | 源码差异、单元测试、守恒残差与网格收敛记录 |
| 论文修订 | 先核查图表和数据，再组织论证与文字 | 同批次输入、计算产物和改稿前后的差异 |
| 跨设备交接 | 保存阶段结论、未决问题及原始证据位置，按需导出交接文本 | 课题基准、代码版本、数据批次与实际导出文件 |

课题开发与配置维护分别进行。日常工作调用安装后的工具。需要检查四端软件版本、调整公共配置或准备发布时，才回到配置仓库。

![日常课题研发与上游配置维护的工作流程](docs/assets/user-and-evolution-flow.svg)

<a id="三核心模块与单向分层结构"></a>

## 三、核心模块与科研核验体系

### 1. 公理机器与数学推导核验

公理机器（`cae-axioms`）从目标结论反查给定推导所依赖的前提。若这条推导存在缺口，报告会指出缺少的条件，其他可能的证明仍需单独核验。例如，证明周期边界下的半离散熵守恒性质后，若要把结论推广到带耗散的重构或全离散时间推进，还需给出相应推导。

研究人员将待审命题、前提和推导步骤写成带类型的推导图。核验器逐步检查输入与输出的类型、变量范围和公式是否相符。有限模型可用于寻找满足前提而违反结论的赋值。项目若提供 Lean 证明，还可核对指定定理是否与待证命题一致，并调用 Lean 真内核编译。

公理机器也支持按阶段保存案卷，供独立会话复演。原文与推导图的对应关系、形式推导的有效性、程序的数值表现和物理预测的准确性各有不同的核验依据。

![公理分册、相继式核验、项目证明与独立复演的关系](docs/assets/axiom-machine-architecture.svg)

### 2. 算例、论文与多设备交接

`coverage_gate.py` 根据预先锁定的规格检查算例和方法的各个组合，并核对产物与上游数据的摘要。计算程序仍须给出误差范数、守恒残差或收敛阶等数值证据。需要确认物理预测时，还应提供适用工况下独立的实验或观测数据。

`cae-writing` 将科学问题、前提与图表事实、成稿组织分阶段处理。`check-grounding` 可对照旧稿检查数值、物理单位和定理量词的变化，供作者回到原始资料复核。

多设备协作时，先在云盘软件中排除客户端私有目录和版本库。`sync-mirror` 按设备、运行环境和课题路径分开导出文本资料。跨课题的会话历史和供应商卡片需要单独选择导出范围。

### 3. 软件组成与依赖关系

| 层级 | 主要职责 |
| --- | --- |
| L4 配置分发与巡检 | 组织安装、升级、卸载、模型发现与手动全量扫描 |
| L3 客户端适配 | 将跨端请求转换为目标端命令，记录执行结果和独立复演证据 |
| L2 生命周期钩子 | 在已接入的客户端中恢复上下文、检查工具请求并按需导出记录 |
| L1 科研与发布核验 | 提供公理核验、算例覆盖、文稿一致性和发布条件检查 |
| L0 基础库 | 提供路径检查、原子写入、状态锁和进程保护等共用功能 |

上层可按需调用低层。L1 与 L2 各自使用 L0，彼此独立，因此科研检查器可脱离交互会话运行。公理分册按形式逻辑、数学、力学或经验观测及课题专属前提组织。分册的逻辑依赖与软件的模块依赖分别核对。

## 四、文档导航与目录结构

| 读者与任务 | 参考资料 |
| --- | --- |
| 课题研究人员使用四端、复核算例和交接资料 | [科学计算与工程研发使用指南](docs/workflow-guide.md) |
| 维护者检查安装行为、目录保护和信任记录 | [架构与运维参考](docs/architecture-and-hooks.md) · [模板索引](template/user-guard/README.md) |
| 查询核验命令、写作规范和证明要求 | [cae-harness](template/user-guard/skills/cae-harness/SKILL.md) · [cae-writing](template/user-guard/skills/cae-writing/SKILL.md) · [cae-axioms](template/user-guard/skills/cae-axioms/SKILL.md) |
| 上游维护、版本更新和归档核对 | [fleet-evolve](template/user-guard/skills/fleet-evolve/SKILL.md) · [科研项目知识产权自查](docs/research-ip-checklist.md) · [维护约定](AGENTS.md) · [更新日志](CHANGELOG.md) · [时间戳与版本证据](.timestamps/README.md) |

```text
.
├── install.py、install.ps1、install.sh       安装与巡检入口
├── docs/                                    使用指南、运维参考与技术框图
├── template/
│   ├── _shared/                             共用代理规格
│   ├── user-guard/
│   │   ├── rules/、agents/、hooks/           工程规则、代理与生命周期钩子
│   │   └── skills/                          三项课题技能及上游维护规程
│   └── codex/、claude/                       客户端适配文件
├── tests/                                   离线测试与跳过原因登记
└── .github/workflows/                       持续集成工作流
```

## 五、资助致谢、English Overview 与开源许可

### 1. 资助致谢

本人感谢国家留学基金管理委员会（China Scholarship Council, CSC）对本人海外留学期间生活费的资助（学号 `202506280162`，批准文号 `留金选[2025]37号`）。该资助仅用于个人生活费用，与本项目的研发、经费及成果归属无关。

[作者声明](LEGAL.md#作者声明)载明 Xinyu Li 独立完成本项目的事实及适用期间。将本项目用于论文或实践成果时，请参阅[学位申请中的实践成果与署名规范](LEGAL.md#学位申请中的实践成果与署名规范)。

### 2. English Overview

This repository provides shared engineering conventions and verification tools for scientific computing and computer-aided engineering. Researchers can work in Antigravity, Codex, Claude Code or DeepSeek Harness and request a second review from another client when needed. The tools run on Windows, WSL 2 and Linux using the Python 3.11+ standard library.

For a numerical solver, the workflow connects the assumptions in a derivation to the implementation, test cases, figures and manuscript. The formal checker identifies missing premises, evaluates finite models and can use Lean 4 to check a project theorem against the intended statement. Separate checks trace computational results to their inputs and flag changes in numerical claims during editing. Physical validation requires independent observations.

See the [workflow guide](docs/workflow-guide.md) for an example in compressible flow and the [maintenance guide](docs/architecture-and-hooks.md) for installation and upgrades. I thank the China Scholarship Council for supporting my living expenses while studying abroad. This support covered personal living expenses only and was unrelated to the development, funding or ownership of this project. See the [author’s declaration](LEGAL.md#english-summary). This independent project is unaffiliated with the vendors and is provided "AS IS" under the [Apache License 2.0](LICENSE).

### 3. 开源许可、商标声明与免责边界

Copyright 2026 Xinyu Li (Xinyu-Li-1997)。引用本项目时请参阅 [CITATION.cff](CITATION.cff)。再分发时请遵守 [Apache License 2.0](LICENSE) 并按第 4(d) 条保留 [NOTICE](NOTICE) 中适用的归属声明。

本项目与各厂商无官方关联，相关商标归各自权利人所有。软件按现状提供。使用者负责管理账号、数据备份与操作授权。安全关键决策须经独立核验及法定审定。

[LEGAL.md](LEGAL.md) 说明许可与责任边界，[SECURITY.md](SECURITY.md) 说明如何私下报告漏洞。参与开发前请阅读 [CONTRIBUTING.md](CONTRIBUTING.md) 和 [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)。
