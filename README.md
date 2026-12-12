# 面向科学计算与工程研发的多客户端配置与验证工具

[![DOI](https://img.shields.io/badge/DOI-10.5281%2Fzenodo.24293507-blue.svg)](https://doi.org/10.5281/zenodo.24293507)
[![CI](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/actions/workflows/ci.yml/badge.svg)](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness)](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/releases)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B_stdlib-3776AB.svg)](install.py)

做流体力学计算、有限元分析或求解器开发时，可以把一套工程规则装进常用的 AI 客户端，在自己的课题目录里核对公式、代码、图表和论文。只用一端就能开始。也可以单独运行核验脚本，无须登录模型服务。

| 你想做什么 | 从哪里开始 |
| --- | --- |
| 先试用，暂时不改本机配置 | [运行一次离线检查](#一先试跑一次) |
| 把规则和技能装到常用客户端 | [选择客户端并安装](#二安装到一个客户端) |
| 已经装好，想知道第一句话怎么说 | [第一次课题审查](#三回到自己的课题) |
| 核对四家软件、编辑器扩展和配置是否有更新 | [手动检查更新](#四检查更新和卸载) |

## 一、先试跑一次

下载[发行版](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/releases)的源码并解压，或克隆本仓库。打开含 `install.py` 和 `template` 的目录，下文称为**配置仓库**。准备 Python 3.11 或更高版本，核心脚本只使用标准库。Lean 编译另需本机工具链。

在 Windows PowerShell 中执行以下两行。

```powershell
python --version
python -B -X utf8 template/user-guard/skills/cae-harness/scripts/cae_harness.py check-grounding --target README.md --strict --doc-hygiene
```

在 WSL 或 Linux 终端中使用下面的命令。

```bash
python3 --version
python3 -B -X utf8 template/user-guard/skills/cae-harness/scripts/cae_harness.py check-grounding --target README.md --strict --doc-hygiene
```

找到输出中的 `checked_file_count` 和 `finding_count`。对未经修改的首页，应检查一份文件且发现数为零。找不到脚本时先检查当前目录。发现数非零时按输出中的文件和行号定位问题。

## 二、安装到一个客户端

先安装并登录要用的客户端。配置安装器只分发本仓库维护的内容。操作 Windows 客户端用 PowerShell，操作 WSL 内的客户端用该发行版的终端。两个环境各有用户主目录。

| 使用的客户端 | `--app` 后填写 | 安装后重点检查 |
| --- | --- | --- |
| Google Antigravity | `antigravity` | 在插件列表中查看 `user-guard` |
| OpenAI Codex | `codex` | 打开 `/hooks` 核对命令来源并确认信任 |
| Claude Code | `claude` | 用 `/hooks` 和 `/agents` 核对钩子与代理 |
| DeepSeek Harness | `dsh` | 核对用户规则与技能，文件权限由内置沙箱管理 |

下面以 Codex 为例。先探测再预演，换端时把后续命令中的 `codex` 一起替换。下文 PowerShell 示例在 WSL 和 Linux 中把 `python` 换成 `python3`。

```powershell
python -B -X utf8 install.py --probe-apps
python -B -X utf8 install.py --app codex --dry-run
```

确认客户端可用、预演指向自己的配置目录，并备份个人配置。以下第一行会写入所选端的用户目录。安装结束后重开客户端，再核对配置。

```powershell
python -B -X utf8 install.py --app codex
python -B -X utf8 install.py --app codex --audit-upgrade
```

先看 `summary.evaluated_clients` 是否包含所选端，再检查 `drift_files` 和 `summary.recommended_actions`。缺少命令行程序时，桌面应用仍可能已安装。跨端调用需要目标端命令行程序。出现路径冲突、信任提示或自定义配置差异时，按[安装与升级说明](docs/architecture-and-hooks.md#二安装与升级)逐项处理。

## 三、回到自己的课题

在客户端中打开自己的求解器或论文目录，下文称为**课题根目录**。不用复制本仓库的 `template`。可直接发送这段话。

> 只用当前客户端，先阅读课题说明和边界条件实现。列出方程、初始条件、边界条件和对应文件行号。区分已核实的内容和需要运行算例才能确认的内容。暂不修改文件。

从返回结果中选一条，对照原文件核实。需要分工时可点名本端只读代理。要请另一端复核，请明确说出目标客户端、允许读取的材料和是否允许写入。使用真实模型会沿用对应账号并可能产生费用。

| 接下来要做的事 | 详细操作 |
| --- | --- |
| 找到安装后的命令，选择模型或本端代理 | [课题准备和四端命令对照](docs/workflow-guide.md) |
| 核查算例矩阵、原始数据和论文改稿 | [二维可压缩流动示例](docs/workflow-guide.md#三二维可压缩流动求解器课题应用示例) · [写作技能](template/user-guard/skills/cae-writing/SKILL.md) |
| 切换模型、后台或交互模式，核对权限与回执 | [按需协作](docs/workflow-guide.md#四按需协作) · [命令参考](template/user-guard/skills/cae-harness/SKILL.md) |
| 核对数学前提、反例、Lean 证明与独立复演 | [公理核验](template/user-guard/skills/cae-axioms/SKILL.md) · [复演步骤](template/user-guard/skills/cae-harness/SKILL.md#对已完成的案卷作独立复演) |
| 换设备或衔接下一次会话 | [课题交接](docs/workflow-guide.md#五课题交接) |

## 四、检查更新和卸载

回到配置仓库。手动全量检查会读取当前系统和可访问的运行中环境，并查询公开发行信息。只看本机记录时加 `--offline`，只查当前环境时加 `--local-only`。扫描不安装软件。

```powershell
python -B -X utf8 install.py --full-scan
```

先看 `summary.inventory_complete` 和 `summary.incomplete_environments`，再核对 `summary.updates`、`summary.conflicts` 与 `summary.needs_review`。未能核实的项目需单独确认。维护者按 [fleet-evolve 规程](template/user-guard/skills/fleet-evolve/SKILL.md)核查并提出变更。要更新本仓库分发的配置，取得新版源码后重复安装步骤，默认保留已有模型偏好。

卸载同样先预演。个人规则和本机私有配置按[运维参考](docs/architecture-and-hooks.md)保留。

```powershell
python -B -X utf8 install.py --app codex --uninstall --dry-run
```

确认预演退出码为零，目标目录和要移除的受管文件都正确后，再单独运行卸载命令。

```powershell
python -B -X utf8 install.py --app codex --uninstall
```

维护者可继续查阅[模板目录](template/user-guard/README.md)、[仓库约定](AGENTS.md)、[更新日志](CHANGELOG.md)、[时间戳与历史证据](.timestamps/README.md)及[引用信息](CITATION.cff)。

## 五、资助致谢、English Overview 与开源许可

### 1. 资助致谢

作者在国家留学基金管理委员会（China Scholarship Council, CSC）资助的留学期间完成本项目（学号 `202506280162`，批准文号 `留金选[2025]37号`）。截至本版本，未获得其他专项经费资助。

### 2. English Overview

This project provides engineering rules and verification tools for scientific computing, CFD, FEA, numerical PDE solvers and HPC. Start with the offline check above or install the shared skills for one client on Windows, WSL or Linux. Antigravity, Codex and Claude Code support managed hooks and agent definitions. DeepSeek Harness uses its native sandbox. You can request a second review from another locally authenticated client.

Run `install.py --full-scan` in the source repository to check software and configuration separately. The report identifies missing evidence and items that require manual review. See the [workflow guide](docs/workflow-guide.md) for project checks and the [maintenance guide](docs/architecture-and-hooks.md) for installation details.

Developed under China Scholarship Council funding (No. `202506280162`, Approval No. `留金选[2025]37号`). This independent project is unaffiliated with the vendors and provided "AS IS" under the [Apache License 2.0](LICENSE).

### 3. 开源许可、商标声明与免责边界

Copyright 2026 Xinyu Li (Xinyu-Li-1997)。再分发须按 [Apache License 2.0](LICENSE) 第 4(d) 条保留 [NOTICE](NOTICE) 归属声明。本项目与各厂商无官方关联，商标归各自权利人所有。软件按现状提供，安全关键决策须经独立核验与法定审定。使用者负责管理账号、备份和授权范围。

[LEGAL.md](LEGAL.md) 说明许可与责任边界，[SECURITY.md](SECURITY.md) 说明如何私下报告漏洞。参与开发前请阅读 [CONTRIBUTING.md](CONTRIBUTING.md) 和 [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)。
