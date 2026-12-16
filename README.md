# 面向科学计算与工程研发的多客户端配置工具

[![DOI](https://img.shields.io/badge/DOI-10.5281%2Fzenodo.24293507-blue.svg)](https://doi.org/10.5281/zenodo.24293507)
[![CI](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/actions/workflows/ci.yml/badge.svg)](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness)](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/releases)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![Python 3.14](https://img.shields.io/badge/Python-3.14_stdlib-3776AB.svg)](install.py)

本仓库面向科学计算、计算机辅助工程（CAE）与高可靠系统软件研发，统一适配 **Google Antigravity、OpenAI Codex、Claude Code 与 DeepSeek Harness（DSH）**。全部运行期脚本基于单一基线 **Python 3.14+ 纯标准库**，提供共用工程规则、会话连续性钩子、零上下文跨端协作、独立私人历史归档，以及基于受控词表与 **Lean 4.36.0** 内核的公理核验模块。

安装任一客户端即可独立推进课题；用户未点名其他客户端时，默认使用当前客户端的原生能力与内置子代理。全部脚本零第三方依赖，支持 Windows、WSL 2 与 Linux。

[安装与升级](#一安装与升级) · [四端协作与选型卡](#二四端协作与零上下文选型卡) · [分层架构与形式化公理核验机器](#三分层架构与形式化公理核验机器) · [文档导航](#四文档导航与目录结构) · [致谢与许可](#五资助致谢english-overview-与开源许可)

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

## 三、分层架构与形式化公理核验机器

核心代码按单仓双域与严格单向依赖组织，由 `tests/test_l3_meta_install.py` 的 AST 导入边界测试与 `install.py --verify-charter` 静态校验。以下两幅架构图均由源码单源确定性导出，并纳入持续集成同步核查：

![单仓双域架构与四端分发拓扑](docs/assets/runtime-architecture-panorama.svg)

> 本地浏览器交互检索（支持模块文档注释、公开函数签名、四端文件清单与命令行参数搜索）：[运行域与全仓架构交互式全貌](docs/assets/runtime-architecture-panorama.html)。

```text
L0 runtime/l0_core/           路径与重解析点安全、原子写入、文件锁、有界 JSONL、配置合并
├── L1 runtime/l1_continuity/ 四端会话连续性钩子（原话记录、压缩静默恢复、未完成回复与漏发提问卡单次续接，无 PreToolUse）
├── 独立 runtime/history/     面向个人云盘的轻量归档（含虚拟盘安全覆写与离线诊断）、本地 FTS5 检索、只读 since 盘点与定时补扫（cae-history）
├── L2 runtime/l2_interop/    四端探测、纯只读 CC Switch、零上下文 --card 与无状态原子跨端调用（cae-interop）
├── 科研 runtime/axioms/      带类型相继式演算核（sequent_engine）、多态词表与五元机制库（lexicon_engine）及 Lean 4.36.0 内核重放（cae-axioms）
└── L3 runtime/l3_meta/       动态代理卡片渲染、四端原子部署、一致性核对与入口脚本 install.py
```

![受控术语公理机器与双层活档案单向结构](docs/assets/axiom-machine-panorama.svg)

> 本地浏览器交互检索（支持全部概念依赖闭包、Lean 4.36.0 公开定理与五元分层机制案例跨页跳转）：[公理机器交互式全貌](docs/assets/axiom-machine-panorama.html)。

### 形式化公理核验机器（`cae-axioms`）三大可执行能力

`runtime/axioms/cae_axioms.py`（分发至各端 `skills/cae-axioms/scripts/cae_axioms.py`）作为独立形式化核验机器运行，无第三方依赖，不注册常驻钩子，围绕三项正交能力提供确定性命令行输入输出约定：

1. **带类型相继式推导图核验、前提赤字清算与声明式有限反模型求值（`check-ir`、`export-packet`）**：
   - 输入 `typed_sequent_dag_ir_v1` 严格 JSON（拒绝 UTF-8 BOM、重复键与非有限数），在多类显式自由变元语境 $\Xi \mid \Gamma \vdash \varphi$ 下校验偏算子定义域限定前提（`domain_conditions`）、保守谓词与带存在唯一性义务（$\exists!$）的选解函数无捕获展开及步骤端口 De Bruijn $\alpha$-全等拼装；
   - 沿目标步骤的传递依赖闭包计算前提赤字 $\Delta_{\mathrm{deficit}} = \Gamma_{\mathrm{actual}} \setminus \Gamma_{\mathrm{claimed}}$，自动识别未声明开放前提与未衔接前提断口，并在无反模型证伪时生成唯一合法的降格相继式 $\Xi \mid \Gamma_{\mathrm{claimed}} \cup \Delta_{\mathrm{deficit}} \vdash T$；
   - 在有界工作量内对声明有限模型独立求值（不执行任何外部脚本），全部有限正证与反例严格限定于 `scope = declared_finite_model`，按三级反模型范围（`target_claim`、`intermediate_lemma`、`open_premise_guard`）隔离目标证伪与前提边界；支持在推导图节点引用受控词表概念（`concept_cids`）并强制拦截 `X` 禁用词与跨层越界，配合 `--run-lean` 将 `object_proof`（`builtin_lean_theorem` 内置定理直绑或 `lean_file` 外部定理文件）绑定为全显式多态 Lean 类型并交由 Lean 4.36.0 与 `KernelAudit.lean` 执行内核重放与层级常量边界审计；通过 `export-packet` 导出剥离内核结论与探针结果的净室翻译保真核对包。
2. **十四级开放端口防早绑多态词表、五元八分册机制库与 Lean 4.36.0 内核重放（`verify`、`verify-cases`、`export-lean`、`export-cases`、`verify-column`、`audit-lean`）**：
   - 遵循单向层级偏序 $\mathrm{L0} \to \mathrm{L1} \to (\mathrm{L2H} \parallel \mathrm{L2E}) \to \mathrm{L3}$ 及十四级防早绑演绎生长序（`L0.1–L0.3`、`L1.1–L1.2` 纯代数零区域与零度量早绑、`L1.3–L1.4` 无物理抽象区域与一致收敛、`L2H.1–L2H.3` 开放端口无本构收支经本构插装至末端代表体元与受限定约化叶节点、`L2E.1–L2E.4` 只读零回灌观测通道至多查询摊销覆盖）维护 79 条受控概念（75 条现役概念与 4 条 `X` 层禁用含混词），`L0` 主声明零具体算术载体，`L1.Int` 孤立置于 `L1` 末尾且零被依赖；每条概念由规范结构与声明式 `lean_sig` 计算内容摘要 `cid = h_<12hex>`，强制封闭切分与参数全受绑；
   - 八大机制分册 `cases/packs/` 按五元互斥形态（`positive`、`counterexample`、`fallacy`、`paradox`、`carrier_erratum`）单源编译为 66 条公共基线案例 `cases/cases.jsonl`（联合核验可选本机 `cases.local.jsonl`），并由 `verify-column` 核查八篇形式化机制与反模型规格汇编（`docs/axiom-column/`）的 YAML 外键、定理绑定与脱敏合规；
   - 单源导出的 `GeneratedLexicon.lean`（41 条公开定理、9 个结构体）连同 `CoreSignatures.lean`（121 条公开定理、36 个结构体）、`CaseWitnesses.lean`（19 条公开定理）——全库共 181 条公开定理与 45 个结构体——及可选外部课题模块（`--target ModName=path/to/File.lean`）统一经固定版本 Lean 4.36.0 与 `KernelAudit.lean` 执行内核重放（零自定义公理、全显式圆括号参数、零孤立死字段、零未使用前提、全结构体公开 `Nonempty` 见证，以及十四级演绎子层 `decl_used_constants` 依赖单向一致）。
3. **科研文稿前提核对与双层课题活档案审计（`slice`、`audit-doc`、`audit-anchors`）**：
   - `slice` 按自然语言查询、五元形态、八大分册或九类佯谬消解轴抽取上游依赖闭包与关联机制案例；
   - `audit-doc` 校验文稿与配套 `.lexlock.json` 中的多义词消歧、必填参数槽位、传递建模假设声明、反例三级作用域与形式化证明等级；
   - `audit-anchors` 审计下游课题 `.cae/project_anchors.md` 的四节单源指针与防倒灌边界，与独立私人历史库 `cae-history`（`since` 只读时间窗增量盘点）保持零交叉导入。

```powershell
# 1. 带类型相继式推导图自测、IR 核验（可选 Lean 4.36.0 绑定重放）与净室翻译保真包导出
python -B -X utf8 runtime/axioms/cae_axioms.py check-ir --self-test
python -B -X utf8 runtime/axioms/cae_axioms.py check-ir --ir derivation.ir.json --project-root . --run-lean --output-md report.md
python -B -X utf8 runtime/axioms/cae_axioms.py export-packet --ir derivation.ir.json --project-root . --output-dir ../faithfulness_packet

# 2. 受控词表、五元案例库、专题规格外键、单源同步与 Lean 4.36.0 三模块（及外部模块）内核重放
python -B -X utf8 runtime/axioms/cae_axioms.py verify
python -B -X utf8 runtime/axioms/cae_axioms.py verify-cases
python -B -X utf8 runtime/axioms/cae_axioms.py verify-column
python -B -X utf8 runtime/axioms/cae_axioms.py audit-lean --run-lean --target ProjectCheck=proofs/ProjectCheck.lean

# 3. 切片检索、文稿前提核对与课题活档案审计
python -B -X utf8 runtime/axioms/cae_axioms.py slice --pack subspace_and_splitting --limit 10
python -B -X utf8 runtime/axioms/cae_axioms.py audit-doc --doc draft.md --lexlock draft.lexlock.json --render-table
python -B -X utf8 runtime/axioms/cae_axioms.py audit-anchors --file .cae/project_anchors.md --repo-root .
```

## 四、文档导航与目录结构

| 查阅内容 | 对应文档 |
| --- | --- |
| 日常课题工作流与跨端示例 | [使用指南](docs/workflow-guide.md) · [私人历史库](docs/private-history.md) · [科研项目知识产权自查](docs/research-ip-checklist.md) |
| 上位公理与推演规则形式规格（`L0–L2E`） | [L0 相继式与语法规格](template/skills/cae-axioms/references/layer0-logic-and-grammar.md) · [L1 多态数学规格](template/skills/cae-axioms/references/layer1-math-and-computation.md) · [L2H 连续介质假设规格](template/skills/cae-axioms/references/layer2h-optional-hypotheses.md) · [L2E 观测与成本规格](template/skills/cae-axioms/references/layer2e-observation-and-comparison.md) |
| 分册机制与反模型规格汇编及全貌 | [机制与反模型规格总索引（8 篇）](docs/axiom-column/00-index-and-methodology.md) · [公理机器交互式全貌](docs/assets/axiom-machine-panorama.html) |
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

A standalone `cae-history` module archives filtered transcripts to user-selected cloud storage (including virtual drives), using native `compression.zstd`, local SQLite FTS5 search, read-only offline diagnostics, and a read-only `since` command for bounded time-window review. On the formal verification side, `cae-axioms` integrates a pure-functional typed sequent DAG engine (`check-ir` and `export-packet` for port $\alpha$-equivalence, concept-layer binding via `concept_cids`, premise deficit $\Delta_{\mathrm{deficit}} = \Gamma_{\mathrm{actual}} \setminus \Gamma_{\mathrm{claimed}}$, downgraded sequents, bounded `declared_finite_model` countermodel evaluation, and kernel-checked `builtin_lean_theorem` / `lean_file` proofs), an open-port zero-premature-binding 14-sublayer polymorphic concept DAG (75 active concepts + 4 `X` banned terms across `L0–L2E`) paired with 66 five-form mechanism cases, manuscript assumption auditing (`audit-doc`), and `.cae/project_anchors.md` checking (`audit-anchors`), all backed by pinned Lean 4.36.0 kernel replay (181 public theorems and 45 structures, `Init` only, explicit binders, zero custom axioms, and sublayer `decl_used_constants` enforcement).

See the [workflow guide](docs/workflow-guide.md) and [architecture reference](docs/architecture-and-hooks.md). I thank the China Scholarship Council for supporting my living expenses while studying abroad; this support covered personal living expenses only and was unrelated to the development, funding, or ownership of this project. See the [author's declaration](LEGAL.md#english-summary). Provided "AS IS" under the [Apache License 2.0](LICENSE).

### 3. 开源许可、商标声明与免责边界

Copyright 2026 Xinyu Li (Xinyu-Li-1997)。引用本项目时请参阅 [CITATION.cff](CITATION.cff)。再分发时请遵守 [Apache License 2.0](LICENSE) 并按第 4(d) 条保留 [NOTICE](NOTICE) 中适用的归属声明。

本项目与各厂商无官方关联，相关商标归各自权利人所有。软件按现状提供；使用者负责账号管理、数据备份与操作授权。安全关键决策须经独立核验及法定审定。参阅 [LEGAL.md](LEGAL.md)、[SECURITY.md](SECURITY.md)、[CONTRIBUTING.md](CONTRIBUTING.md) 与 [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)。
