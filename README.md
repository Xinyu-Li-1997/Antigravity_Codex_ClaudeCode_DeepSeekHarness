# 面向科学计算与工程研发的多客户端配置工具

[![DOI](https://img.shields.io/badge/DOI-10.5281%2Fzenodo.24293507-blue.svg)](https://doi.org/10.5281/zenodo.24293507)
[![CI](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/actions/workflows/ci.yml/badge.svg)](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness)](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/releases)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![Python 3.14](https://img.shields.io/badge/Python-3.14_stdlib-3776AB.svg)](install.py)

本仓库面向科学计算、计算机辅助工程（CAE）与高可靠系统软件研发，统一适配 **Google Antigravity、OpenAI Codex、Claude Code 与 DeepSeek Harness（DSH）**。全部运行期脚本基于单一基线 **Python 3.14+ 纯标准库**，提供共用工程规则、会话连续性钩子、零上下文跨端协作、独立私人历史归档，以及基于受控词表与 **Lean 4.36.0** 内核的公理核验模块。

安装任一客户端即可独立推进课题；用户未点名其他客户端时，默认使用当前客户端的原生能力与内置子代理。全部脚本零第三方依赖，支持 Windows、WSL 2 与 Linux。

[安装与升级](#一安装与升级) · [四端协作与选型卡](#二四端协作与零上下文选型卡) · [分层架构与受控公理核验](#三分层架构与受控公理核验) · [文档导航](#四文档导航与目录结构) · [致谢与许可](#五资助致谢english-overview-与开源许可)

## 一、安装与升级

### 1. 准备 Python 3.14（不影响系统 Python）

运行期统一使用 Python 3.14 标准库（直接利用内置 `compression.zstd`、`sqlite3` 与 `tomllib`）。建议通过 `uv` 在用户态安装独立解释器，无需修改系统或 Conda 环境：

```powershell
# Windows、WSL 与 Linux 通用
uv python install 3.14
```

`install.ps1` 与 `install.sh` 会自动定位用户态独立 Python 3.14。

### 2. 探测、预演与安装

在仓库根目录执行（WSL 与 Linux 将 `.\install.ps1` 换为 `./install.sh`）：

```powershell
# 探测四客户端命令行、只读 CC Switch 状态与 Zotero MCP
.\install.ps1 --probe-apps

# 预演安装计划（不写入任何文件）
.\install.ps1 --app all --dry-run --yes
```

确认拟写入、迁移与清理清单后，执行安装与一致性复核：

```powershell
.\install.ps1 --app all --yes
.\install.ps1 --audit-upgrade
```

- 单端安装可将 `--app all` 改为 `antigravity`、`codex`、`claude`、`dsh` 或 `both`。
- 仅安装运行域（跳过 `cae-writing` 与 `cae-axioms`）可附加 `--runtime-only`。
- 卸载受管内容：先运行 `.\install.ps1 --uninstall --app all --dry-run`，核对后去掉 `--dry-run`。升级与卸载均保留受管区段外的用户自定义规则与 `fleet_profile.local.json`；升级时自动备份并清理旧版 `skills/cae-harness/`、`skills/fleet-evolve/` 与 `skills/cae-axioms/` 遗留文件。

## 二、四端协作与零上下文选型卡

| 客户端 | 默认配置目录 | 适配内容与权限边界 |
| --- | --- | --- |
| **Antigravity**（`agy`） | `~/.gemini/config/plugins/user-guard` | 插件清单、规则、动态生成 `agents/*.md`、3 事件连续性钩子与 4 项技能，不改 `GEMINI.md` |
| **Codex**（`codex`） | `~/.codex` | 按受管区段合并 `AGENTS.md`、动态生成 `agents/*.toml`、4 事件连续性钩子与 4 项技能，权限交由原生沙箱 |
| **Claude Code**（`claude`） | `~/.claude` | 按受管区段合并 `CLAUDE.md`、动态生成 `agents/*.md`、4 事件连续性钩子与 4 项技能，只读识别 CC Switch |
| **DeepSeek Harness**（`dsh`） | `~/.dsh` | 按受管区段合并 `AGENTS.md` 与 4 项技能，不注册外部钩子，不触碰 `.credentials.yaml` |

当需要跨端调用但尚未指定完整模型与模式时，运行各端已安装的 `cae-interop` 选型卡脚本。安装完成后，各客户端的 `cae-interop/SKILL.md` 已自动渲染为绑定独立 Python 3.14 与本机技能路径的可直接运行命令：

```powershell
<Python3.14路径> -B -X utf8 "<客户端配置目录>/skills/cae-interop/scripts/peer_agent.py" --card
```

该命令生成一次性离线 HTML 选型卡，标准输出仅打印 `<200` 字节的 `file:///` 链接，避免把四端模型清单写入对话上下文。在浏览器中点选后复制短参数（如 `--target codex --preset clean --model ... --effort high`）发回主会话即可触发跨端执行：

- 原始流式事件记录至 `.agents/subagent_receipts/*.stream.jsonl`，完整答复写入 `.md`，结构化回执写入 `.json`。
- 自动注入 `UGUARD_PEER_DEPTH=1` 防止嵌套递归；超时跨平台级联回收进程树；遇配额耗尽或凭据缺失立即停止重试。

## 三、分层架构与受控公理核验

核心代码按单仓双域与严格单向依赖组织，由 `tests/test_l3_meta_install.py` 的 AST 导入边界测试与 `install.py --verify-charter` 静态校验。以下两幅架构图均由源码单源确定性导出，并纳入持续集成同步核查：

![单仓双域架构与四端分发拓扑](docs/assets/runtime-architecture-panorama.svg)

> 本地浏览器深度交互检索（支持模块文档注释、公开函数签名、四端文件清单与命令行参数搜索）：[运行域与全仓架构交互式全貌](docs/assets/runtime-architecture-panorama.html)。

```text
L0 runtime/l0_core/           路径与重解析点安全、原子写入、文件锁、有界 JSONL、配置合并
├── L1 runtime/l1_continuity/ 四端会话连续性钩子（原话记录、压缩静默恢复、未完成回复与漏发提问卡单次续接，无 PreToolUse）
├── 独立 runtime/history/     面向个人云盘的轻量归档（含虚拟盘安全覆写与离线诊断）、本地 FTS5 检索、只读 since 盘点与定时补扫（cae-history）
├── L2 runtime/l2_interop/    四端探测、纯只读 CC Switch、零上下文 --card 与跨端执行（cae-interop）
├── 科研 runtime/axioms/      五级词类与多态结构摘要词表、文稿前提与课题活档案核验（audit-anchors）及 Lean 4.36.0 内核重放（cae-axioms）
└── L3 runtime/l3_meta/       动态代理卡片渲染、四端原子部署、一致性核对与入口脚本 install.py
```

![受控术语公理机器与双层活档案单向结构](docs/assets/axiom-machine-panorama.svg)

> 本地浏览器深度交互检索（支持全部概念依赖闭包、Lean 4.36.0 公开定理与分层正反案例跨页跳转）：[公理机器交互式全貌](docs/assets/axiom-machine-panorama.html)。

- **受控术语与公理核验（`cae-axioms`）与专题专栏**：采用全显式多态类型隔离下位算术载体污染，将形式逻辑与集合映射（`L0`）、通用计算数学（`L1`）、连续介质可选建模假设（`L2H`）及观测辨识与对称评估（`L2E`）清晰分层。每个概念节点按规范化结构与声明式 `lean_sig` 计算摘要 `cid = h_<12hex>`，核验无环偏序、受控定义全受绑切分、多义词消歧与上游防污染；配套 Schema v2 五元（正例、反例、谬误、表观佯谬、载体勘误）八大机制分册 `cases/packs/` 单源编译为 `cases/cases.jsonl`（联合核验可选本地 `cases.local.jsonl`），并提供八篇全脱敏机制专题专栏[公理机器专栏](docs/axiom-column/00-index-and-methodology.md)、文稿前提与反例作用域核对（`audit-doc`）以及课题 `.cae/project_anchors.md` 四节核验（`audit-anchors`）。内置三模块（`CoreSignatures.lean`、`GeneratedLexicon.lean`、`CaseWitnesses.lean`）及可选外部课题模块（`--target`）均由固定版本 Lean 4.36.0 执行内核重放，并同步导出离线[公理机器交互式全貌](docs/assets/axiom-machine-panorama.html)。
- **独立私人历史库与活档案按需重整（`cae-history`）**：按[私人历史库指南](docs/private-history.md)将脱敏后的可读 Markdown 增量归档至个人云盘，全文索引仅保留在本地，支持虚拟挂载盘安全覆写、离线只读诊断与双平台定时补扫。配合严格只读 `cae_history.py since` 与[使用指南](docs/workflow-guide.md)中的五步按需重整流程维护课题活档案，且 `history` 与 `axioms` 保持零交叉导入。

## 四、文档导航与目录结构

| 查阅内容 | 对应文档 |
| --- | --- |
| 日常课题工作流与跨端示例 | [使用指南](docs/workflow-guide.md) · [私人历史库](docs/private-history.md) · [科研项目知识产权自查](docs/research-ip-checklist.md) |
| 公理机器专栏与机制案例体系 | [公理机器专栏总序（8 篇机制专题）](docs/axiom-column/00-index-and-methodology.md) · [公理机器交互式全貌](docs/assets/axiom-machine-panorama.html) |
| 分层架构、钩子约定与升级回退 | [架构与运维参考](docs/architecture-and-hooks.md) · [插件目录索引](template/user-guard/README.md) · [运行域与全仓架构交互式全貌](docs/assets/runtime-architecture-panorama.html) |
| 四项现役受管技能 | [cae-interop](template/skills/cae-interop/SKILL.md) · [cae-history](template/skills/cae-history/SKILL.md) · [cae-writing](template/skills/cae-writing/SKILL.md) · [cae-axioms](template/skills/cae-axioms/SKILL.md) |
| 治理、维护规程与许可证据 | [仓库总纲](CHARTER.md) · [维护说明与封版规程](AGENTS.md) · [更新日志](CHANGELOG.md) · [引用信息](CITATION.cff) · [LEGAL.md](LEGAL.md) · [SECURITY.md](SECURITY.md) · [时间戳](.timestamps/README.md) |

```text
.
├── CHARTER.md                             仓库总纲与八项单向总控基本规范
├── install.py, install.ps1, install.sh    Python 3.14+ 统一安装、总控核验与环境核查入口
├── runtime/                               L0 至 L3 运行库、独立 history 模块与 axioms 引擎
├── template/                              共用规则、agents_spec.json 与四项受管技能模板
├── docs/                                  使用指南、架构参考、双域单源全貌视图（2 HTML + 2 SVG）与知识产权表格
├── tests/                                 8 套标准库单元测试（含单向总控与 Lean 4.36.0 内核重放）
└── .github/workflows/ci.yml               Linux 与 Windows（Python 3.14 + Lean 4.36.0）双平台 CI
```

## 五、资助致谢、English Overview 与开源许可

### 1. 资助致谢

本人感谢国家留学基金管理委员会（China Scholarship Council, CSC）对本人海外留学期间生活费的资助（学号 `202506280162`，批准文号 `留金选[2025]37号`）。该资助仅用于个人生活费用，与本项目的研发、经费及成果归属无关。

[作者声明](LEGAL.md#作者声明)载明 Xinyu Li 独立完成本项目的事实及适用期间。将本项目用于论文或实践成果时，请参阅[学位申请中的实践成果与署名规范](LEGAL.md#学位申请中的实践成果与署名规范)。

### 2. English Overview

This repository provides a lightweight engineering configuration runtime for **Antigravity, Codex, Claude Code, and DeepSeek Harness (DSH)**, built solely on the Python 3.14 standard library. Each client operates independently by default using its native tools and sandbox. When cross-client review is explicitly requested, `cae-interop` generates a zero-context offline HTML selection card (`--card`) and dispatches peer runs with untruncated receipts and process-tree cleanup. Session continuity hooks handle quiet compaction recovery and deterministic continuation for incomplete replies or omitted question cards, without `PreToolUse` heuristics.

A standalone `cae-history` module archives filtered transcripts to user-selected cloud storage (including virtual drives), using native `compression.zstd`, local SQLite FTS5 search, read-only offline diagnostics, and a read-only `since` command for bounded time-window review. On the research side, `cae-axioms` maintains a polymorphic, carrier-free concept DAG across layers `L0–L2E` with structural SHA-256 digests and a layered case library. It verifies `.cae/project_anchors.md` archives (`audit-anchors`) and document assumptions (`audit-doc`), then replays exported modules through the Lean 4.36.0 kernel (`Init` only) with explicit binders and zero custom axioms.

See the [workflow guide](docs/workflow-guide.md) and [architecture reference](docs/architecture-and-hooks.md). I thank the China Scholarship Council for supporting my living expenses while studying abroad; this support covered personal living expenses only and was unrelated to the development, funding, or ownership of this project. See the [author's declaration](LEGAL.md#english-summary). Provided "AS IS" under the [Apache License 2.0](LICENSE).

### 3. 开源许可、商标声明与免责边界

Copyright 2026 Xinyu Li (Xinyu-Li-1997)。引用本项目时请参阅 [CITATION.cff](CITATION.cff)。再分发时请遵守 [Apache License 2.0](LICENSE) 并按第 4(d) 条保留 [NOTICE](NOTICE) 中适用的归属声明。

本项目与各厂商无官方关联，相关商标归各自权利人所有。软件按现状提供；使用者负责账号管理、数据备份与操作授权。安全关键决策须经独立核验及法定审定。参阅 [LEGAL.md](LEGAL.md)、[SECURITY.md](SECURITY.md)、[CONTRIBUTING.md](CONTRIBUTING.md) 与 [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)。
