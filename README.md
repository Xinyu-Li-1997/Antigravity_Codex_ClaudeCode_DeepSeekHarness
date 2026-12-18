# 面向科学计算与工程研发的多客户端配置与形式化公理核验工具

[![DOI](https://img.shields.io/badge/DOI-10.5281%2Fzenodo.24293507-blue.svg)](https://doi.org/10.5281/zenodo.24293507)
[![CI](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/actions/workflows/ci.yml/badge.svg)](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness)](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/releases)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![Python 3.14](https://img.shields.io/badge/Python-3.14_stdlib-3776AB.svg)](install.py)
[![Lean 4.36.0](https://img.shields.io/badge/Lean-4.36.0_Init_only-6E56CF.svg)](template/skills/cae-axioms/lean/CoreSignatures.lean)

本仓库面向科学计算、计算机辅助工程（CAE）、偏微分方程数值离散与高可靠系统软件研发，统一适配 **Google Antigravity、OpenAI Codex、Claude Code 与 DeepSeek Harness（DSH）** 四款研发客户端。仓库采用单仓双域架构，将两条平行工作流收敛于同一验证基线：一条是面向日常多客户端研发的**工程运行域**（共用工程规则、会话连续性钩子、零上下文跨端协作与独立私人历史库），全部运行期脚本基于单一基线 **Python 3.14+ 纯标准库**（零第三方 pip 依赖）；另一条是面向推导审查与论文写作的**科研形式化公理核验域**（`cae-axioms` 与 `cae-writing`），配套固定版本 **Lean 4.36.0** 内置 `Init` 核心执行内核重放与多步相继式推导图编译。

安装任一客户端即可独立主持课题；用户未点名其他客户端时，始终默认使用当前客户端的原生能力与内置子代理，不强制启用跨端调用。全部工具支持 Windows、WSL 2 与 Linux，升级与卸载均保留用户的自定义规则与私有本地扩展。

[一、环境准备与安装](#一环境准备与安装) · [二、工程运行域工作流](#二工程运行域工作流四客户端协作连续性钩子与私人历史库) · [三、科研形式化公理核验工作流](#三科研形式化公理核验工作流cae-axioms-与-lean-4360) · [四、单仓双域架构与全貌视图](#四单仓双域架构与单源全貌视图) · [五、文档导航与目录结构](#五文档导航与目录结构) · [六、致谢、English Overview 与开源许可](#六资助致谢english-overview-与开源许可)

---

## 一、环境准备与安装

### 1. 准备独立 Python 3.14 与固定版本 Lean 4.36.0

全部运行期、安装器与公理核验脚本统一使用 **Python 3.14 标准库**（直接复用内置 `compression.zstd`、`sqlite3` 与 `tomllib`，零第三方包）。默认安装自测、精简安装自测、`--verify-charter` 总控核验以及 `cae-axioms` 的内核重放（`audit-lean --run-lean`、`check-ir --run-lean`）均需固定版本 **Lean 4.36.0**。建议均在用户态安装独立工具链，不改动系统或 Conda 环境：

```powershell
# 1. 安装独立用户态 Python 3.14（Windows、WSL 与 Linux 通用）
uv python install 3.14

# 2. 安装固定版本 Lean 4.36.0（用于总控核验、安装前自测与公理机器内核重放）
elan toolchain install leanprover/lean4:v4.36.0
elan default leanprover/lean4:v4.36.0
lean --version
```

`install.ps1` 与 `install.sh` 会自动定位用户态 `uv` 托管的 Python 3.14 解释器，`runtime/axioms/cae_axioms.py` 会自动定位本机 `elan` 工具链中的 Lean 4.36.0 并显式校验主次修订号。

### 2. 探测、预演、安装与一致性复核

在仓库根目录执行下列命令（WSL 与 Linux 将 `.\install.ps1` 换为 `bash ./install.sh` 或 `./install.sh`）。Windows 环境下默认先核对可达的 WSL 对侧预演并双侧联动；如需分侧操作，请附加 `--local-only`：

```powershell
# 1. 只读探测四客户端命令行、本地模型目录、CC Switch 状态与 Zotero MCP
.\install.ps1 --probe-apps

# 2. 预演完整安装计划（零文件写入，展示拟写入、迁移与待清理清单）
.\install.ps1 --app all --dry-run --yes
```

核对预演清单无误后，执行正式安装、只读一致性审计与双侧环境版本扫描：

```powershell
# 3. 正式部署四客户端受管资产（执行完整安装前自测，发生异常按序逆向回滚）
.\install.ps1 --app all --yes

# 4. 只读一致性核对（零文件写入、零 __pycache__ 写入）
.\install.ps1 --audit-upgrade

# 5. 双侧版本、CC Switch、四端配置与模型适配全量只读核查
.\install.ps1 --full-scan
```

常用安装选项与边界约定：
- **按端选择**：将 `--app all` 改为 `antigravity`、`codex`、`claude`、`dsh` 或 `both`，并确保预演、安装、卸载、审计与扫描使用一致的客户端范围与模式。
- **精简运行模式**：附加 `--runtime-only` 仅部署 `cae-interop` 与 `cae-history` 并同步裁剪全局规则中的科研技能引用；精简模式仍保留完整安装前自测。
- **非破坏性卸载与备份**：先运行 `.\install.ps1 --uninstall --app all --dry-run`，核对后去掉 `--dry-run`。升级与卸载均完整保留受管区段（`<!-- user-guard:managed:start -->` 至 `end`）外的用户规则、个人钩子、`fleet_profile.local.json`、`cases.local.jsonl` 等全部 `*.local.*` 本地扩展，并将历史旧版目录按已知清单先备份至本地状态目录再移除。

---

## 二、工程运行域工作流：四客户端协作、连续性钩子与私人历史库

工程运行域由 `runtime/l0_core`、`runtime/l1_continuity`、`runtime/history`、`runtime/l2_interop` 与 `runtime/l3_meta` 构成，为日常多客户端科学计算软件开发提供四项低干扰基础设施。

### 1. 四客户端分发边界与原生优先原则

| 客户端 | 目标配置目录 | 分发资产与保护边界 |
| --- | --- | --- |
| **Antigravity**（`agy`） | `~/.gemini/config/plugins/user-guard` | 插件清单、规则、动态生成 `agents/*.md`、3 事件连续性钩子与 4 项技能；不触碰 `~/.gemini/GEMINI.md` |
| **Codex**（`codex`） | `~/.codex` | 受管区段合并 `AGENTS.md`、动态生成 `agents/*.toml`、4 事件连续性钩子、`config.toml` 非破坏补齐与 4 项技能 |
| **Claude Code**（`claude`） | `~/.claude` | 受管区段合并 `CLAUDE.md`、动态生成 `agents/*.md`、4 事件连续性钩子（清除旧版 `PreToolUse` 并保留供应商 `env`）与 4 项技能 |
| **DeepSeek Harness**（`dsh`） | `~/.dsh` | 受管区段合并 `AGENTS.md` 与 4 项技能；不注册外部生命周期钩子，不触碰 `.credentials.yaml` |

- **本端原生优先**：未显式点名其他客户端时，各端完全依靠原生工具、内置子代理与原生沙箱工作，不打断流程询问是否切换客户端。
- **无 `PreToolUse` 轻量化连续性钩子（`L1`）**：权限与写边界交由各客户端原生沙箱执行，钩子不设自然语言正则拦截。`transcript.py` 通过增量游标跟踪四端会话转录与工具步数（涵盖标准工具与 `apply_patch`），在文件替换或截短时自动重置游标并清理旧阶段标记；`recovery.py` 仅在压缩恢复、任务清单全部完成或规划审查收尾前单次静默注入历轮用户原话、课题活档案 `.cae/project_anchors.md` 与近期跨端回执，常规轮次保护前缀缓存；`handoff.py` 提供确定性单次续接（覆盖空可见正文、Antigravity 末尾悬空冒号与句尾悬空选项、`<GRILL_ME>` 轮次漏调 `ask_question` 且豁免 `--card` 链接与 `<TEAMWORK>` 协作冲突，以及重度无清单回合收尾复核）；`uguard_hook.py` 经 `_in_peer_subagent()` 自动放行跨端无头子进程，避免嵌套干扰。

### 2. 零上下文跨端选型卡与无状态原子调用（`cae-interop`）

当用户明确要求由另一客户端独立审查或分担特定子模块时，可通过已安装技能 `cae-interop` 调用。安装器已按当前客户端与操作系统自动在 `skills/cae-interop/SKILL.md` 中渲染绑定本机 Python 3.14 路径的完整可执行命令：

```powershell
# 1. 未确定模型或挡位时：生成一次性离线 HTML 选型卡（标准输出 <200 字节，仅返回 file:/// 链接）
<Python3.14路径> -B -X utf8 "<客户端配置目录>/skills/cae-interop/scripts/peer_agent.py" --card

# 2. 只读探测四端 CLI、只读 CC Switch 临时副本（同时报告 active_model 与 effective_model）与凭据状态
<Python3.14路径> -B -X utf8 "<客户端配置目录>/skills/cae-interop/scripts/peer_agent.py" --discover

# 3. 已知组合时：先 --dry-run 核对完整命令行与认证状态，再发起无状态后台调用
<Python3.14路径> -B -X utf8 "<客户端配置目录>/skills/cae-interop/scripts/peer_agent.py" --target codex --cwd . --preset clean --dry-run
<Python3.14路径> -B -X utf8 "<客户端配置目录>/skills/cae-interop/scripts/peer_agent.py" --target codex --cwd . --preset clean --prompt "只读审查指定模块"
```

- **模型配置表与角色基线**：`fleet_profile.json` 通过 `compatible_agents` 支持跨端共享模型定义（如 Claude Code 与 DeepSeek Harness 共享 DeepSeek 模型条目），并将 `deepseek-flash`、`deepseek-flash[1m]` 标记为轻量级（`lightweight: true`）；`review`、`math`、`code` 角色优先推荐 Codex 与 Antigravity 主力模型，`writing` 角色默认锁定 Antigravity / Gemini 通道。本机私有覆盖写入 `fleet_profile.local.json`，不提交 Git。
- **无状态回执与异常隔离**：支持 `review`（后台只读保留技能）、`clean`（后台只读禁用技能，DSH 不支持并显式拒绝）、`work`（工作区可写）与 `interactive`（前台交互）四档预设；自动注入 `UGUARD_PEER_DEPTH=1` 阻止递归调用；完整流式日志写入 `.agents/subagent_receipts/*.stream.jsonl`，答复正文写入 `.md`，结构化元数据写入 `.json`（区分实际退出码、可见正文与 `launch_failed`、`stream_failed`、`process_failed` 异常）；超时跨平台回收整个进程树，遇 `quota_exhausted`、`insufficient_balance` 或 `missing_credential` 立即停机不降级。

### 3. 端云分离私人历史库与严格只读时间窗盘点（`cae-history`）

`runtime/history/`（分发为 `cae-history`）与 L1 钩子彼此独立，直接复用 Python 3.14 内置 `compression.zstd` 解压 DSH 归档，以本机 SQLite FTS5 提供全文检索，支持 Google Drive 虚拟挂载盘安全覆写（`st_nlink == 0` 且继续拒绝符号链接与硬链接），并在云盘离线时由纯只读 `status` 返回 `offline_reason` 诊断（零目录创建，识别 `wsl_drvfs_unmounted`）：

```powershell
# 同步四端对话并查看云盘与索引只读状态
<Python3.14路径> -B -X utf8 "<客户端配置目录>/skills/cae-history/scripts/cae_history.py" sync
<Python3.14路径> -B -X utf8 "<客户端配置目录>/skills/cae-history/scripts/cae_history.py" status

# 严格只读提取半开时间窗 [after, until) 内本课题增量讨论（跳过写锁、校验 cwd 匹配与截断状态）
<Python3.14路径> -B -X utf8 "<客户端配置目录>/skills/cae-history/scripts/cae_history.py" since --after 2026-12-01T00:00:00Z --until 2026-12-17T00:00:00Z --cwd . --with-user-turns --limit 30
```

详细配置、脱敏规则与 Windows / Linux 定时补扫命令见[私人历史库指南](docs/private-history.md)。

---

## 三、科研形式化公理核验工作流（`cae-axioms` 与 Lean 4.36.0）

科研域由 `runtime/axioms/`、`template/skills/cae-axioms/`、`template/skills/cae-writing/` 与 `docs/axiom-column/` 组成，与运行域 L1、L2 和 `history` 保持零交叉导入。在需要严格区分纯数学定理与可选建模假设、审查复杂数值推导前提赤字、消解表观佯谬或撰写学术论文时按需调用，平时不常驻任何钩子。

### 1. 三维单向无环公理图规模与第一性原理边界

公理机器（`cae-axioms`）与本仓库运行域代码（`l0_core` 至 `l3_meta`）之间无导入依赖，由 AST 边界测试校验。公理图取消手工仓库层号，改由依赖关系自动导出严格单向纵轴深度 $Z = \mathrm{topo\_depth} \in [0, 7]$（前提永不循环为推论，网格与离散求积载体晚绑定于深层 `carrier_poly_vv` 扇区），水平展开 **13 个可交叉调用的基本学科扇区**（纯逻辑根、代数算子与局部预层、微分流形与外微分及双线性度规张量、测度论与滤子鞅及随机微分、参数流形与广义非线性规划、泛函赋距空间、广义相对论动态度规、量子非对易投影、理性力学开放端口、混沌与正李雅普诺夫跨尺度、连续 DAE/PDE 残差系、冯·诺依曼有限计算机器、晚绑定求积载体与 $C^0$ 错开参考及全成本），贯通 **4 条底层脉络**（可知与不可知边界、有限计算机器与多项式收拢、分层误差、可测残差与 $C^0$ 对照、合格证书达标与全生命周期成本），并在推理与可视化中严格区分四态：无矛盾单向多路径、可接受的认识论不完备断口（3 处 `epistemic_gaps`）、存在构造反例的已证数学非蕴涵（3 处 `proven_non_entailments`），以及触发爆炸原理（$H_1 \land H_2 \vdash \bot \vdash \forall Q$）的互斥冲突阻断（4 组 `mutex_hypotheses`）。

| 维度 | 现役规模与结构边界（V6.4.0 经 Lean 4.36.0 内核重放核实） |
| --- | --- |
| **三维受控词表（`lexicon/`）** | **125** 条纯正现役受控概念（仅保留 `P/D/T/H` 四类，零 `X` 隔离词与零词表内具体算术载体），`cae_grammar_core_v2` 13 学科扇区 × 4 贯穿底线，纵轴单向深度 $Z=0..7$；纯逻辑根扇区零 `Int/Nat/Bool` 污染，全部 11 个非离散载体上游扇区防离散倒灌，网格求积载体晚绑定至深层 |
| **Lean 4.36.0 内核资产（`lean/`）** | **349** 条公开定理（`CoreSignatures.lean` **193** 条 + 单源宇宙多态导出 `GeneratedLexicon.lean` **90** 条 + 构造性见证 `CaseWitnesses.lean` **66** 条）与 **78** 个多态结构体（`60 + 18`，100% 配齐公开零前提 `Nonempty` 见证）；涵盖爆炸原理 `incompatible_hypotheses_explode`、局部预层重叠粘合与莱布尼茨代数导子、外微分 $d^2=0$ 与广义斯托克斯对偶、参数形变非退化边界拓扑度不变、黎曼正定度规与洛伦兹类光零锥分岔、可加测度与滤子鞅塔律、有限维边缘投影测度不可分、光滑零二次变差与布朗伊藤二阶修正、GR 动态度规与无源刚性平直时空背景直接互斥、QM 投影反作用、广义 NLP 全局下界证书与串联分层投影裕度界、连续 DAE/PDE 残差系、正李雅普诺夫跨尺度拉伸、代表体元各向异性张量耗散、精确整数格点超累加器、晚绑定正权求积载体、$C^0$ 连续错开参考空间投影对照与未测系统偏差击穿统计置信区间 |
| **Schema v2 机制案例库（`cases/`）** | **135** 条五元互斥原子案例（统一编号 `CAE-AX-0001..0135`；涵盖 `positive: 41`、`counterexample: 38`、`fallacy: 38`、`paradox: 14` 覆盖全部 13 条消解轴、`carrier_erratum: 4`），按平铺十大机制分册由 `cases/packs/01..10_*.jsonl` 单源编译为 `cases/cases.jsonl` 并自动联检可选本机 `cases.local.jsonl` |
| **形式规格汇编（`docs/axiom-column/`）** | **10** 篇全脱敏专题汇编（总序 + 9 篇分册专题），全部 135 条案例均与 YAML 元数据、四列表格分类及 Lean 定理签名经 `verify-column` 机械核对一致；四册参考手册反引号 Lean 符号经 `verify-references` 静态核对 |

日常通常由智能体调用上述能力，再由用户在离线全貌网页中人工核对。提问示例、读图方法、定位链接与操作速查见[公理机器使用说明](docs/axiom-machine-guide.md)。

### 2. 贯穿科研算例：Galerkin 常数模态守恒、弯曲流形回缩与 C0 连续错开参考空间

以偏微分方程与连续系统数值求解中的三类典型推导审校为例，展示 `cae-axioms` 在课题中的端到端核验流程：

1. **场景 A — Galerkin 检验空间守恒性佯谬排查（`CAE-AX-0025` 与 `CAE-AX-0026`）**：
   在检验子空间 $V_h \subseteq V$ 上建立加性残差配对 $R : V \to G$（`SubspaceResidualPairing`），当**同时**满足内界面反对称通量对消使 $R(\mathbf{1}) = \mathrm{netBalance}$ 且常值模态 $\mathbf{1} \in V_h$ 时，定理 `CaeAxioms.Core.constant_mode_yields_conservation`（`CAE-AX-0025`）导出总体守恒 $\mathrm{netBalance} = 0$。若某非标准检验空间遗漏了常值模态（$\mathbf{1} \notin V_h$），即便全部单元间通量满足反对称对消，总体净平衡仍可非零（`CAE-AX-0026` 构造性见证 `missing_constant_mode_breaks_balance_despite_flux_cancel`）。
2. **场景 B — 弯曲约束流形非线性偏微分方程的多步法向回缩保流形核验（`CAE-AX-0040` 与 `CAE-AX-0042`）**：
   对于带非线性代数约束 $\mathcal{M} = \{u \in X \mid C(u) = 0\}$ 的演化方程，在起点驻留流形且步方向落入切空间零核的前提下，二阶曲率余项非零时纯切向步必脱离流形（`CAE-AX-0040`；非光滑限制器导致的牛顿二周期极限环独立归入 `CAE-AX-0043`）。补齐曲率法向补偿回缩后，`manifold_retraction_stays_on_manifold` 与归纳定理 `manifold_retraction_multistep_invariance`（`CAE-AX-0042`）确保任意有限步递归回缩轨迹精确保持于约束流形之上。
3. **场景 C — 一般非线性 DAE/PDE 误差断口与 $C^0$ 连续错开参考函数空间对照（`CAE-AX-0075`、`CAE-AX-0077`、`CAE-AX-0078`）**：
   一般非线性连续 `DAE/PDE` 残差归零并不能自动推出解唯一性与相对连续精确解之差归零（`CAE-AX-0075`）；而在固定正测度求积点集上引入零界面跃度（$\llbracket u_{\mathrm{ref}}\rrbracket = 0$）的 $C^0$ 连续错开参考函数空间承载工程可测、人直观可分辨的单值特征，并控制纯物理通量积分守恒残差至底标 $\Delta$，由 `staggered_c0_reference_exposes_jump_and_decomposes_finest_shift`（`CAE-AX-0077`）必然暴露分片间断界面跳变并分解最密偏移 $\tau_\ell = (u_\ell - u_{h,L}) - d_L$，同时由 `CAE-AX-0078` 将其与同空间自比盲区、源项注入光滑相容 MMS 及不可知的相对连续精确解之差严格区分。

上述推导可在上游仓库根目录依次通过下列确定性命令核验（在课题目录中使用时，改用已安装技能的 `<客户端配置目录>/skills/cae-axioms/scripts/cae_axioms.py` 与 Python 3.14 解释器）：

```powershell
# 1. 核验课题四节活档案 .cae/project_anchors.md（拦截下位实现混入上位假设、失效相对指针与退役批次混引）
python -B -X utf8 runtime/axioms/cae_axioms.py audit-anchors --file .cae/project_anchors.md --repo-root .

# 2. 按机制分册或完整案例号抽取上位依赖闭包与构造性见证（含预层、黎曼分岔、随机分析与时空量子）
python -B -X utf8 runtime/axioms/cae_axioms.py slice --pack sheaf_manifold_riemann_and_sde --limit 10
python -B -X utf8 runtime/axioms/cae_axioms.py slice --query "CAE-AX-0077"

# 3. 带类型相继式推导图核验（9 项自测含爆炸原理阻断、纯逻辑根/纯数学隔离与假设锥白名单）
python -B -X utf8 runtime/axioms/cae_axioms.py check-ir --self-test
python -B -X utf8 runtime/axioms/cae_axioms.py check-ir --ir derivation.ir.json --project-root . --run-lean --output-md report.md

# 4. 导出剥离内核结论与探针结果的净室翻译保真核对包（供独立审读核查防稻草人与防私自补前提）
python -B -X utf8 runtime/axioms/cae_axioms.py export-packet --ir derivation.ir.json --project-root . --output-dir ../faithfulness_packet

# 5. 核对论文或报告正文与配套 .lexlock.json（含互斥前提爆炸、多义词消歧、传递 H 假设与三级反例作用域）
python -B -X utf8 runtime/axioms/cae_axioms.py audit-doc --doc draft.md --lexlock draft.lexlock.json --render-table

# 6. 审计上游内置三模块与外部课题自定义 Lean 4.36.0 证明模块（仅允许导入 Init 与内置三模块）
python -B -X utf8 runtime/axioms/cae_axioms.py verify
python -B -X utf8 runtime/axioms/cae_axioms.py verify-cases
python -B -X utf8 runtime/axioms/cae_axioms.py verify-column
python -B -X utf8 runtime/axioms/cae_axioms.py audit-lean --run-lean --target ProjectCheck=proofs/ProjectCheck.lean
```

### 3. 学术与工程写作规范（`cae-writing`）

撰写学术论文、专著、结题报告、审稿回复信或计算软件说明文档时，按需加载 `cae-writing` 技能，遵循“科学问题提纲 → 完整前提与图表事实清单 → 独立上下文连贯成稿”三阶段分离流程，并对照[双侧语体基准](template/skills/cae-writing/references/prose-baseline.md)清除概念包装黑话与口语俚俗词，确保全部公式、误差表、收敛阶与源码和实测数据一一回源核实。

---

## 四、单仓双域架构与单源全貌视图

全仓严格划分为运行域与科研域，由 [CHARTER.md](CHARTER.md)、`runtime/l3_meta/charter_check.py`（入口 `install.py --verify-charter`）与 `tests/test_l3_meta_install.py` 的 AST 导入边界测试强制校验单向依赖。以下两幅结构图及其离线交互 HTML 视图均由仓库源码单源确定性导出，并纳入 `--check` 与持续集成同步核查：

![单仓双域架构与四端分发拓扑](docs/assets/runtime-architecture-panorama.svg)

> 本地浏览器离线交互检索（支持模块文档注释、公开函数签名、四端分发文件清单与命令行参数筛选）：[运行域与全仓架构交互式全貌](docs/assets/runtime-architecture-panorama.html)。

```text
L0 runtime/l0_core/           路径与重解析点安全、原子写入、跨平台文件锁、有界 LF JSONL、配置深合并
├── L1 runtime/l1_continuity/ 四端会话连续性钩子（增量游标、静默压缩恢复、确定性单次续接与子代理隔离，无 PreToolUse）
├── 独立 runtime/history/     个人云盘归档（内置 zstd、虚拟盘覆写、零写入只读 status、只读 since 盘点与定时补扫）
├── L2 runtime/l2_interop/    四端探测、只读 CC Switch、零上下文 --card、compatible_agents 与无状态原子调用
├── 科研 runtime/axioms/      多步相继式 DAG 编译引擎（sequent_engine）、多态词表与五元机制库（lexicon_engine）及 Lean 4.36.0 内核重放
└── L3 runtime/l3_meta/       动态代理卡片、四端原子部署与逆向回滚、双侧 --full-scan 与八项单向总控核验
```

![三维单向无环公理图与四态逻辑结构](docs/assets/axiom-machine-panorama.svg)

> 本地浏览器零外链离线三维交互探索（默认全收起 13 学科扇区宏簇，支持按需展开/缩小、一键回到初始视角、逻辑前提实线与参数类型虚线分离、单节点逻辑锥展开/折叠、多选自定义逻辑组合并与四态校验、3D 自由拖动节点、起点到终点多路径无矛盾求解、认识论不完备断口、已证数学非蕴涵与爆炸原理冲突 10 组一键演示，覆盖 125 条现役概念、349 条 Lean 4.36.0 公开定理、78 个多态结构体与 135 条五元机制案例）：[三维公理图交互式全貌](docs/assets/axiom-machine-panorama.html)。首次打开时自动显示使用说明卡片，智能体可给出 `#q=` 与 `#pair=` 定位链接，详见[公理机器使用说明](docs/axiom-machine-guide.md)。

---

## 五、文档导航与目录结构

| 查阅主题 | 对应文档与基准文件 |
| --- | --- |
| 日常课题工作流、活档案重整与跨端示例 | [使用指南](docs/workflow-guide.md) · [公理机器使用说明](docs/axiom-machine-guide.md) · [私人历史库指南](docs/private-history.md) · [科研项目知识产权自查](docs/research-ip-checklist.md) |
| 上位公理与三维无环图形式规格（4 册） | [逻辑根基与四态逻辑](template/skills/cae-axioms/references/01-logic-grammar-and-identifiability.md) · [纯数学、测度、随机分析与广义非线性规划](template/skills/cae-axioms/references/02-pure-math-and-generalized-nlp.md) · [时空相对论、量子、理性力学与混沌](template/skills/cae-axioms/references/03-spacetime-quantum-continuum-and-chaos.md) · [有限机器、晚绑定求积与 C0 错开参考](template/skills/cae-axioms/references/04-finite-machine-c0-reference-and-cost.md) |
| 分册机制与反模型规格汇编（10 篇） | [总序与索引](docs/axiom-column/00-index-and-methodology.md) · [专题一 逻辑与爆炸原理](docs/axiom-column/01-quantifiers-roles-and-hierarchy.md) · [专题二 子空间与跳跃](docs/axiom-column/02-subspace-conservation-and-galerkin.md) · [专题三 凸性与正性](docs/axiom-column/03-convexity-jensen-and-positivity.md) · [专题四 算子分裂](docs/axiom-column/04-splitting-fixed-points-and-saddle.md) · [专题五 流形、NLP、DAE/PDE 与超累加](docs/axiom-column/05-manifolds-convergence-and-float.md) · [专题六 理性力学与多相极限](docs/axiom-column/06-continuum-jump-closure-and-scale.md) · [专题七 求积载体、C0 错开参考与摊销](docs/axiom-column/07-lossy-representations-ablation-and-fair-cost.md) · [专题八 时空度规、GR、QM 与混沌](docs/axiom-column/08-spacetime-quantum-and-chaos.md) · [专题九 预层、斯托克斯、黎曼与随机微分](docs/axiom-column/09-sheaf-manifold-riemann-and-sde.md) |
| 分层架构、钩子协议与升级恢复 | [架构与运维参考](docs/architecture-and-hooks.md) · [配置合并备份与恢复](docs/architecture-and-hooks.md#配置合并备份和恢复) · [插件目录索引](template/user-guard/README.md) |
| 四项现役受管技能模板 | [cae-interop](template/skills/cae-interop/SKILL.md) · [cae-history](template/skills/cae-history/SKILL.md) · [cae-writing](template/skills/cae-writing/SKILL.md) · [cae-axioms](template/skills/cae-axioms/SKILL.md) |
| 治理、维护规程与归档证据 | [仓库总纲](CHARTER.md) · [维护说明与封版规程](AGENTS.md) · [更新日志](CHANGELOG.md) · [引用信息](CITATION.cff) · [LEGAL.md](LEGAL.md) · [SECURITY.md](SECURITY.md) · [时间戳核验](.timestamps/README.md) |

```text
.
├── CHARTER.md                             仓库总纲与八项单向总控基本规范
├── AGENTS.md                              多客户端仓库维护说明、公理自顶向下规程与四阶封版审校规程
├── install.py, install.ps1, install.sh    Python 3.14+ 统一安装、预演、总控核验与环境扫描入口
├── runtime/                               L0 至 L3 运行库、独立 history 模块与 axioms 形式化引擎
├── template/                              共用规则源模板、agents_spec.json 与四项受管技能模板
├── docs/                                  使用指南、架构参考、10 篇公理机制汇编、双域单源全貌视图与知识产权表
├── tests/                                 8 套标准库单元测试（含 AST 依赖边界、单向总控与 Lean 4.36.0 内核重放）
└── .github/workflows/ci.yml               Linux 与 Windows（Python 3.14 + Lean 4.36.0）双平台持续集成
```

---

## 六、资助致谢、English Overview 与开源许可

### 1. 资助致谢

本人感谢国家留学基金管理委员会（China Scholarship Council, CSC）对本人海外留学期间生活费的资助（学号 `202506280162`，批准文号 `留金选[2025]37号`）。该资助仅用于个人生活费用，与本项目的研发、经费及成果归属无关。

[作者声明](LEGAL.md#作者声明)载明 Xinyu Li 独立完成本项目的事实及适用期间。将本项目用于论文或实践成果时，请参阅[学位申请中的实践成果与署名规范](LEGAL.md#学位申请中的实践成果与署名规范)。

### 2. English Overview

This repository provides a dual-domain engineering configuration runtime and formal scientific axiom verifier for **Antigravity, Codex, Claude Code, and DeepSeek Harness (DSH)**, built exclusively on the **Python 3.14 standard library** with zero third-party pip dependencies and paired with pinned **Lean 4.36.0** (`Init` only).

- **Engineering Runtime Track (`L0–L3` + `cae-history`)**: Each client works independently by default using its native tools, subagents, and sandbox. Session continuity hooks (`L1`) provide incremental transcript tracking, quiet compaction recovery, peer-subagent isolation (`_in_peer_subagent`), and deterministic single-shot continuation without `PreToolUse` heuristics. When cross-client review is explicitly requested, `cae-interop` (`L2`) generates a zero-context offline HTML selection card (`--card`, `<200` B stdout), inspects CC Switch read-only (`active_model` and `effective_model`), supports shared `compatible_agents` model definitions, and dispatches stateless peer runs with structured receipts and process-tree cleanup. A standalone `cae-history` module archives filtered transcripts to personal cloud storage (including virtual drives) with native `compression.zstd`, local SQLite FTS5 search, zero-write read-only `status` diagnostics, and a strictly read-only `since` command for bounded time-window auditing.
- **Scientific Formal Axioms Track (`cae-axioms` + Lean 4.36.0 + `cae-writing`)**: Decoupled from the repository's runtime layering, `cae-axioms` organizes formal scientific reasoning as a 3D directed acyclic graph (**125** active `P/D/T/H` concepts with no `X`-class entries and no concrete arithmetic carriers in `concepts.jsonl`, across **13** cross-callable fundamental discipline facets—including presheaf gluing, exterior Stokes duality, Riemannian positive-definite vs Lorentzian bifurcation, and `measure_stochastic` additive measure, martingale tower conservation, marginal projection indistinguishability & Itô/Stratonovich SDE—and **4** pervasive throughlines, ordered by automatic acyclic `topo_depth` with all 11 non-carrier upstream facets guarded against discrete backflow). It enforces four logical states—consistent unidirectional multi-paths, **3** explicit acceptable epistemic incompleteness gaps (GR$\cap$QM unification, general nonlinear `DAE/PDE` error bounds, and chaos predictability horizon), **3** explicit proven mathematical non-entailments (NLP local stationarity $\nvdash$ global optimality, discrete quadrature positivity $\nvdash$ interior non-negativity, and finite-dimensional marginal projection $\nvdash$ full-path diffusion law), and **4** explosion-triggering mutually exclusive hypothesis pairs (`incompatible_hypotheses_explode`: $H_1 \land H_2 \vdash \bot \vdash \forall Q$, including GR dynamical metric vs source-free rigid flat spacetime background, quantum projective backaction vs read-only channel, chaos vs global contraction, and smooth zero quadratic variation vs Brownian positive quadratic variation)—alongside a pure-functional typed sequent DAG engine (`check-ir` with 9 self-tests and `export-packet`), **135** five-form Schema v2 mechanism cases across **10** flat packs (`CAE-AX-0001..0135`: 41 positive, 38 counterexample, 38 fallacy, 14 paradox across 13 axes, 4 carrier_erratum), **10** cross-checked monographs (`verify-column`), reference manual symbol verification (`verify-references`), an offline interactive 3D draggable panorama (`export-panorama` v3 defaulting to all 13 sectors collapsed with reset-camera, logic-vs-param edge separation, single-node logic-cone folding, custom group merge checking, and 10 presets), manuscript auditing (`audit-doc`), and `.cae/project_anchors.md` governance (`audit-anchors`), all backed by pinned Lean 4.36.0 kernel replay (**349** public theorems across `CoreSignatures` = 193, `GeneratedLexicon` = 90, `CaseWitnesses` = 66, and **78** polymorphic structures = 60 + 18, zero custom axioms, explicit binders, zero arithmetic carriers in `logic_identifiability`, and full `decl_used_constants` alignment across all 125 active concepts).

See the [workflow guide](docs/workflow-guide.md) and [architecture reference](docs/architecture-and-hooks.md). I thank the China Scholarship Council for supporting my living expenses while studying abroad; this support covered personal living expenses only and was unrelated to the development, funding, or ownership of this project. See the [author's declaration](LEGAL.md#english-summary). Provided "AS IS" under the [Apache License 2.0](LICENSE).

### 3. 开源许可、商标声明与免责边界

Copyright 2026 Xinyu Li (Xinyu-Li-1997)。引用本项目时请参阅 [CITATION.cff](CITATION.cff)。再分发时请遵守 [Apache License 2.0](LICENSE) 并按第 4(d) 条保留 [NOTICE](NOTICE) 中适用的归属声明。

本项目与各厂商无官方关联，相关商标归各自权利人所有。软件按现状提供；使用者负责账号管理、数据备份与操作授权。安全关键决策须经独立核验及法定审定。参阅 [LEGAL.md](LEGAL.md)、[SECURITY.md](SECURITY.md)、[CONTRIBUTING.md](CONTRIBUTING.md) 与 [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)。
