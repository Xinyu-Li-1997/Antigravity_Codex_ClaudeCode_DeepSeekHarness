# 面向科学计算与工程研发的多客户端配置与验证工具

[![DOI](https://img.shields.io/badge/DOI-10.5281%2Fzenodo.24293507-blue.svg)](https://doi.org/10.5281/zenodo.24293507)
[![CI](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/actions/workflows/ci.yml/badge.svg)](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/actions/workflows/ci.yml)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![Python 3.14](https://img.shields.io/badge/Python-3.14_stdlib-3776AB.svg)](install.py)

工程人员核对代码、网格与算例结果，研究人员判断结论是否超出推导或实验边界。本仓库为 **Antigravity、Codex、Claude Code 和 DeepSeek Harness（DSH）** 提供共用规则、会话恢复、跨端协作与科研核验工具。

四个客户端可独立使用；跨端调用须明确指定目标端。脚本仅用 Python 3.14+ 标准库，支持 Windows、WSL 2 和 Linux；形式证明使用 Lean 4.36.0。

| 使用目标 | 从这里开始 | 可核对的结果 |
| --- | --- | --- |
| 工程研发 | [有限体积求解器的守恒检查](#二有限体积求解器的守恒检查) | 现役算例、离散收支、代码位置和独立复核记录 |
| 科研核验 | [从节点正性到单元正性](#三从节点正性到单元正性) | 命题的论域、反例取值、形式证明及其适用边界 |

[安装与升级](#一安装与升级) · [课题指南](docs/workflow-guide.md) · [科研专题](docs/axiom-column/00-index-and-methodology.md) · [更新记录](CHANGELOG.md)

## 一、安装与升级

### 1. 环境准备

从[发布页](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/releases)下载源码压缩包或克隆仓库，在根目录执行命令；先安装并登录实际客户端，备份已有配置。

- **Python 3.14+** 用于全部脚本。可用 `uv python install 3.14` 准备解释器，入口脚本会自动查找。
- **Lean 4.36.0** 用于内核重放。默认安装前运行完整离线测试，`--runtime-only` 也保留该检查；可用 `elan toolchain install leanprover/lean4:v4.36.0` 安装。预演或审计无需 Lean。
- Windows 默认联动 WSL 默认发行版，两侧各自使用本侧解释器与配置目录。只更新本侧时保留 `--local-only`。

### 2. 预演和安装

以单独配置 Codex 为例，先预演并核对列出的文件、拟迁移配置与旧文件：

```powershell
.\install.ps1 --app codex --local-only --dry-run
```

核对后安装并检查结果：

```powershell
.\install.ps1 --app codex --local-only --yes
.\install.ps1 --app codex --local-only --audit-upgrade
```

在 WSL 或 Linux 中用 `bash ./install.sh` 代替 `.\install.ps1`；预演全部客户端：`bash ./install.sh --app all --dry-run`。确认后沿用该入口与客户端、模式及 Zotero 选项，安装改用 `--yes`，审计改用 `--audit-upgrade`。

`--app` 取 `antigravity`、`codex`、`claude` 或 `dsh`；`both` 指前两端，`all` 指四端。预演、安装与审计均加 `--runtime-only` 跳过写作与公理核验技能，且范围一致。

本侧检查以 `summary.all_aligned` 为准，双侧还须 `summary.dual_side_aligned` 为真；差异见 `missing_files`、`drift_files` 与 `legacy_files`。重载客户端后使用。

### 3. 卸载与恢复

单端卸载先执行 `.\install.ps1 --app codex --local-only --uninstall --dry-run`，确认清单后执行：

```powershell
.\install.ps1 --app codex --local-only --uninstall --yes
```

卸载按清单移除受管文件与规则区段，保留自定义正文、个人钩子与私有扩展；改写或删除原文件前建立本机备份。详见[配置合并、备份和恢复](docs/architecture-and-hooks.md#配置合并备份和恢复)。

## 二、有限体积求解器的守恒检查

以下以修改单元中心有限体积求解器的内界面通量为例，用守恒量离散收支说明从课题初始化到验收的流程。

**第一步，确定比较对象。** 在求解器仓库打开会话，按[课题基准示例](docs/workflow-guide.md#课题基准示例)记录现役批次、模型、算例清单与求解入口，固定网格、初边值、时间推进和源项。批次改变时分别保留结果。

**第二步，回查离散算子。** 设 $U_K^n$ 为控制体 $K$ 内的单元平均量，$V_K$ 为体积，$\widehat F_{K,f}$ 为计入面积的向外法向面通量，$S_K$ 为单位体积源项。单步显式更新须满足

$$
V_K(U_K^{n+1}-U_K^n)+\Delta t\sum_{f\subset\partial K}\widehat F_{K,f}
-\Delta t\,V_K S_K=0.
$$

> 只读核对现役算例：列出面法向、面积、通量、源项和时间步的源码位置，检查相邻单元公共面的符号与权重，给出单元残差、内部面配对误差与全域收支，注明未验证部分。

多级时间推进须用各级实际通量与源项权重；移动网格须核对几何更新。

**第三步，独立复核。** 如需第二客户端，明确目标、模式和材料范围，例如只读检查通量函数、边界处理与同一批收支表。`cae-interop` 技能给出命令；回执保存在课题本地，采纳前须查阅完整答复、退出码与对应源码。

**第四步，复算并验收。** 比较同一算例修改前后的局部与全局残差。全域求和保留外边界和源项，沿用原有容差、误差范数与收敛阶要求。界面通量抵消不足以证明收支正确，反例见[离散守恒与检验空间](docs/axiom-column/02-subspace-conservation-and-galerkin.md)。

## 三、从节点正性到单元正性

考虑命题“一个多项式在全部求积节点上为正，因此在整个单元内为正”。固定 $K=[-2,2]$ 与节点集 $\{-2,0,2\}$，在仓库根目录执行（`python3.14` 为独立解释器）：

```bash
python3.14 -B -X utf8 runtime/axioms/cae_axioms.py slice --pack convexity_and_positivity --axis sampling_vs_continuum
```

在 `matched_cases` 中查找 `CAE-L1-0004`。案例给出的多项式为 $P(t)=48t^4-171t^2+112$，取值为

| $t$ | $-2$ | $-1$ | $0$ | $1$ | $2$ |
| --- | ---: | ---: | ---: | ---: | ---: |
| $P(t)$ | 196 | −11 | 112 | −11 | 196 |

三个节点均为正，两个非采样内点却为负，否定了由节点正性推出全域正性的推理；只承诺节点正性的格式未被否定。

再检查推导图演算和 Lean 证明：

```bash
python3.14 -B -X utf8 runtime/axioms/cae_axioms.py check-ir --self-test
python3.14 -B -X utf8 runtime/axioms/cae_axioms.py audit-lean --run-lean
```

第一条运行推导图自测，第二条重放三个 Lean 模块。确认 `ok` 与 `lean_executed` 为真，并核对[反例源文件](template/skills/cae-axioms/lean/CaseWitnesses.lean)中的 `lobatto_nodes_positive_interior_negative_witness`；该定理核验五点符号。真实求解器的节点、重构多项式与限制器仍须回查。详见[凸性与正性专题](docs/axiom-column/03-convexity-jensen-and-positivity.md)。

## 四、模块与文档

| 模块 | 用途 |
| --- | --- |
| [跨端协作](template/skills/cae-interop/SKILL.md) | 选择目标客户端并核对回执 |
| [私人历史库](docs/private-history.md) | 按需归档和检索个人对话 |
| [科研写作](template/skills/cae-writing/SKILL.md) | 核对数据来源、前提与署名 |
| [公理核验](template/skills/cae-axioms/SKILL.md) | 查阅案例、检查推导图并重放证明 |

Antigravity、Codex 和 Claude Code 提供会话恢复钩子；DSH 由用户显式读取课题基准。历史库需单独启用。公开项目不得包含个人配置、原始会话、私有案例及未授权资料。

下载后可用本地浏览器打开[运行架构](docs/assets/runtime-architecture-panorama.html)与[科研核验](docs/assets/axiom-machine-panorama.html)视图。

[仓库总纲](CHARTER.md) · [维护与验收](AGENTS.md) · [科研成果自查](docs/research-ip-checklist.md) · [历史归档凭证](.timestamps/README.md)

## 五、致谢、引用与许可

### 1. 资助致谢

感谢国家留学基金管理委员会（China Scholarship Council, CSC）对本人海外留学期间生活费的资助（学号 `202506280162`，批准文号 `留金选[2025]37号`）。该资助仅用于生活费，与本项目研发、经费及成果归属无关。

[作者声明](LEGAL.md#作者声明)载明 Xinyu Li 独立完成本项目的事实及适用期间。用于论文或实践成果时请参阅[实践成果与署名规范](LEGAL.md#学位申请中的实践成果与署名规范)。

### 2. English overview

This toolkit supports engineering and research in Antigravity, Codex, Claude Code and DeepSeek Harness on Windows, WSL 2 and Linux. Each client works independently; scripts use the Python 3.14 standard library and tests need Lean 4.36.0. Engineers review discrete balances against fixed cases; researchers check assumptions, counterexamples and formal proofs.

I thank the China Scholarship Council for supporting my living expenses abroad, unrelated to this project; see the [author’s declaration](LEGAL.md#english-summary).

### 3. 开源许可、商标声明与免责边界

Copyright 2026 Xinyu Li (Xinyu-Li-1997)。引用见 [CITATION.cff](CITATION.cff)；再分发须遵守 [Apache License 2.0](LICENSE)，并按第 4(d) 条保留 [NOTICE](NOTICE) 中的归属声明。

本项目与各厂商无官方关联，相关商标归各自权利人所有。软件按现状提供，使用者负责账号管理、数据备份与授权；安全关键决策须经独立核验及法定审定。参阅 [LEGAL.md](LEGAL.md)、[SECURITY.md](SECURITY.md)、[CONTRIBUTING.md](CONTRIBUTING.md) 与 [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)。
