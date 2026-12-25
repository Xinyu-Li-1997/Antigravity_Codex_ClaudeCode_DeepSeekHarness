# 面向科学计算与工程研发的多客户端配置与形式化公理核验工具

[![DOI](https://img.shields.io/badge/DOI-10.5281%2Fzenodo.24293507-blue.svg)](https://doi.org/10.5281/zenodo.24293507)
[![CI](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/actions/workflows/ci.yml/badge.svg)](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness)](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/releases)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![Python 3.14](https://img.shields.io/badge/Python-3.14_stdlib-3776AB.svg)](install.py)
[![Lean 4.36.0](https://img.shields.io/badge/Lean-4.36.0_Init_only-6E56CF.svg)](template/skills/cae-axioms/lean/CoreSignatures.lean)

本仓库为科学计算、CAE、PDE 数值离散与工程研发提供 **Antigravity、Codex、Claude Code、DeepSeek Harness（DSH）和 OpenCode** 配置，支持 Windows、WSL 2 和 Linux。运行域使用 **Python 3.14+ 纯标准库**。科研域提供 `cae-axioms`、`cae-numerical` 与 `cae-writing`，使用 **Lean 4.36.0** 的 `Init` 核心重放证明。

## 一、环境准备与安装

完整自测、`--verify-charter` 与内核重放需 **Lean 4.36.0**。`--runtime-only` 精简安装自测仅执行 Python 3.14 运行域单测。若工具链尚未安装，先确认安装授权。

```powershell
uv python install 3.14
elan toolchain install leanprover/lean4:v4.36.0
```

在 Windows 上探测并预演。Linux 和 WSL 使用 `bash ./install.sh`，分侧核对时加 `--local-only`。

```powershell
.\install.ps1 --probe-apps
.\install.ps1 --app all --dry-run --yes
```

先核对[配置归属与备份](docs/architecture-and-hooks.md#配置合并备份和恢复)。从 6.5.2 升级且曾迁移 OpenCode 子代理深度时，先查迁移前的备份。取得全局部署授权后执行安装、审计和环境核查。

```powershell
.\install.ps1 --app all --yes
.\install.ps1 --audit-upgrade
.\install.ps1 --full-scan
```

- `--app` 支持 `all`、`antigravity`（`agy`）、`codex`、`claude`、`dsh`、`opencode`（`oc`）及组合（兼容 `both`）；完整模式分发五项按需技能，`--runtime-only` 仅装运行域两项（`cae-interop`、`cae-history`）；卸载先加 `--uninstall --dry-run`，见[合并与恢复](docs/architecture-and-hooks.md#配置合并备份和恢复)。

## 二、工程运行域：五端协作、连续性钩子与私人历史库

- **五端分发。** Antigravity、Codex、Claude Code、DeepSeek Harness 和 OpenCode 采用各自的配置目录。安装器按客户端、平台和安装模式渲染受管文件。日常核验、重要发布及实机验证的范围见[候选版本与发布验收](docs/architecture-and-hooks.md#候选版本与发布验收)。
- **连续性与历史。** 三端钩子按需提供基准及近期记录摘要，DSH 和 OpenCode 使用原生压缩。跨会话交接还须核实[私人历史库](docs/private-history.md)的覆盖范围、待交付项和索引状态。
- **跨端协作。** 通过 `cae-interop` 选择客户端、预演权限并核对回执。调用成功、自检通过、技术审查和正式采用各有独立依据，详见[协作指南](docs/workflow-guide.md#三零上下文跨端选型与调用)。

## 三、科研形式化公理核验工作流（`cae-axioms` 与 Lean 4.36.0）

`cae-axioms` 仅依赖 `l0_core` 与标准库（同 `l1_continuity`、`history`、`l2_interop`、`l3_meta` 零交叉导入），计算 `topo_depth`，展开 **14 扇区（1+5+6+2 四环）× 4 底线**（三级防倒灌、**12 上游扇区**禁离散倒灌，求积晚绑定于 `carrier_poly_vv`，第 3 底线为分层可识别偏差、可测残差与全局 $C^0$ 连续参考空间）及多路径、`epistemic_gaps`、`proven_non_entailments`、`mutex_hypotheses` 四态。`P`、`D`、`T`、`H` 词表（逻辑根零 `Int`、`Nat`、`Bool`）、Lean 4.36.0 三模块与十分册见[公理全貌](docs/assets/axiom-machine-panorama.html)与[汇编总序](docs/axiom-column/00-index-and-methodology.md)：

```powershell
python -B -X utf8 runtime/axioms/cae_axioms.py verify
python -B -X utf8 runtime/axioms/cae_axioms.py verify-cases
python -B -X utf8 runtime/axioms/cae_axioms.py verify-references
python -B -X utf8 runtime/axioms/cae_axioms.py verify-column
python -B -X utf8 runtime/axioms/cae_axioms.py check-ir --self-test
python -B -X utf8 runtime/axioms/cae_axioms.py audit-lean --run-lean
```

另含 `slice`、`export-packet`、`audit-doc`、`audit-anchors`，以及 `cae-numerical`（科学计算算子核查与五项定量判据）与 `cae-writing`。

## 四、单仓双域单源全貌视图

![运行域架构全貌](docs/assets/runtime-architecture-panorama.svg)

> [运行域交互全貌](docs/assets/runtime-architecture-panorama.html) · [三维公理图交互全貌](docs/assets/axiom-machine-panorama.html)

![三维公理图全貌](docs/assets/axiom-machine-panorama.svg)

## 五、文档导航

[使用指南](docs/workflow-guide.md) · [元思维自检](docs/author-inquiry-checklist.md) · [公理机器说明](docs/axiom-machine-guide.md) · [私人历史库](docs/private-history.md) · [架构与运维](docs/architecture-and-hooks.md) · [知识产权自查](docs/research-ip-checklist.md) · [公理汇编总序](docs/axiom-column/00-index-and-methodology.md) · [CHARTER.md](CHARTER.md) · [AGENTS.md](AGENTS.md) · [CHANGELOG.md](CHANGELOG.md) · [CITATION.cff](CITATION.cff)

## 六、资助致谢、English Overview 与开源许可

### 1. 资助致谢

本人感谢国家留学基金管理委员会（China Scholarship Council, CSC）对本人海外留学期间生活费的资助（学号 `202506280162`，批准文号 `留金选[2025]37号`）。该资助仅用于个人生活费用，与本项目的研发、经费及成果归属无关。参阅[作者声明](LEGAL.md#作者声明)与[学位申请中的实践成果与署名规范](LEGAL.md#学位申请中的实践成果与署名规范)。

### 2. English Overview

Dual-domain runtime and formal axiom verifier for **Antigravity, Codex, Claude Code, DeepSeek Harness (DSH), and OpenCode** on **Python 3.14 stdlib** and **Lean 4.36.0** (`Init` only):

- **Runtime (`L0–L3`, `cae-history`).** The installer renders configurations for five clients, two platforms and two installation modes. Peer receipts distinguish execution, review and verification. Local history search uses SQLite FTS5 and supports time windows through `since`. See the [deployment and verification guide](docs/architecture-and-hooks.md#候选版本与发布验收).
- **Scientific Domain (`cae-axioms`, Lean 4.36.0, `cae-numerical`, `cae-writing`)**: `l0_core`-only 3D DAG of **14** facets (`1+5+6+2`), **4** throughlines (identifiable deviation, measurable residual, global $C^0$ continuous reference space), 3-level anti-backflow (**12** upstream), **4** states, `check-ir`, packs `01..10`, panorama, `KernelAudit`, numerical operator and solver verification criteria, and scientific writing specifications.

I thank the China Scholarship Council for supporting my living expenses while studying abroad; this support covered personal living expenses only and was unrelated to the development, funding, or ownership of this project ([declaration](LEGAL.md#english-summary)). Licensed under [Apache-2.0](LICENSE).

### 3. 开源许可、商标声明与免责边界

Copyright 2026 Xinyu Li (Xinyu-Li-1997)。引用见 [CITATION.cff](CITATION.cff)；再分发须遵守 [Apache License 2.0](LICENSE) 并保留 [NOTICE](NOTICE)。本项目与各厂商无官方关联，商标归各自权利人所有；安全关键决策须经独立核验。参阅 [LEGAL.md](LEGAL.md)、[SECURITY.md](SECURITY.md)、[CONTRIBUTING.md](CONTRIBUTING.md) 与 [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)。
