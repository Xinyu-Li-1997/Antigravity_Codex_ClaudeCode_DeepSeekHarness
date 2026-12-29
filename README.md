# 多客户端研发配置、形式化前提核验与构造性计算验证规范

[![DOI](https://img.shields.io/badge/DOI-10.5281%2Fzenodo.24293507-blue.svg)](https://doi.org/10.5281/zenodo.24293507)
[![CI](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/actions/workflows/ci.yml/badge.svg)](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness)](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/releases)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![Python 3.14](https://img.shields.io/badge/Python-3.14_stdlib-3776AB.svg)](install.py)
[![Lean 4.36.0](https://img.shields.io/badge/Lean-4.36.0_Init_only-6E56CF.svg)](template/skills/cae-axioms/lean/KernelMetaAudit.lean)

本仓库提供 **Antigravity、Codex、Claude Code、DeepSeek Harness（DSH）与 OpenCode** 五客户端对称配置（支持 Windows、WSL 2 与 Linux），按三层递进结构组织研发治理与验证规范：第一层为有损信道与多客户端执行治理（基于 **Python 3.14+ 纯标准库**，负责主会话统筹职责约束、用户原话与四节课题基准恢复、只读角色隔离、输入分片体积上限与原文件精确行号核验）；第二层为零领域词典的形式公理与推导前提溯源（基于固定版本 **Lean 4.36.0** 标准库 `Init`，核验显式前提相容性、载体非退化性、蕴涵有效性与已提交补充子句的逐项不可删减性）；第三层为按问题附加结构递进的构造性计算验证与据实技术写作规范（按需查阅，不附带脚本）。五客户端统一依托各端原生 `/plan` 只读规划模式配合五项受管技能（`/cae-interop`、`/cae-history`、`/cae-axioms`、`/cae-numerical`、`/cae-writing`）与隔离只读角色（`readonly-*`，DSH 使用内置只读子代理）开展工作，不注册自定义斜杠命令。

<a id="一环境准备与安装"></a>

## 一、环境准备与安装

完整自测、`--verify-charter` 与形式化内核重放需要 **Python 3.14+** 与 **Lean 4.36.0**；`--runtime-only` 精简模式仅部署运行期规则、钩子以及 `cae-interop`、`cae-history` 两项技能，无需安装 Lean。若本机尚未准备对应工具链，请先确认安装权限：

```powershell
uv python install 3.14
elan toolchain install leanprover/lean4:v4.36.0
```

正式部署前请查阅[配置归属、备份与恢复规则](docs/architecture-and-hooks.md#配置合并备份和恢复)。升级时，安装器先备份将被替换的现役受管文件，再写入新版本。用户对这些文件的修改也可能被替换。清理旧文件时，安装器按路径和 SHA-256 摘要核对归属，保留已改写的旧文件。若独立文件的目标路径未登记为受管路径，且已有同名文件的内容不同，安装器会中止操作。

在 Windows 上先探测本机已安装客户端并执行零写入预演（Linux 与 WSL 使用 `bash ./install.sh`；在 Windows 上默认联动 WSL 双侧同步，仅检查或操作当前宿主侧时附加 `--local-only`）：

```powershell
.\install.ps1 --probe-apps
.\install.ps1 --app all --dry-run --yes
.\install.ps1 --app codex,claude --runtime-only --no-zotero --dry-run --yes
```

获准写入宿主机全局配置目录后，按需执行完整安装、指定客户端精简安装或升级后一致性核查：

```powershell
.\install.ps1 --app all --yes
.\install.ps1 --audit-upgrade
```

仅针对部分客户端部署精简运行期配置并跳过 Zotero MCP 自动补齐时，可组合传入 `--app`、`--runtime-only` 与 `--no-zotero`：

```powershell
.\install.ps1 --app agy,codex,oc --runtime-only --no-zotero --yes
```

需要移除受管配置时，先运行只读卸载预演确认待删除文件与保留清单，再执行精确卸载（仅剥离受管规则区段与未改动的受管文件，保留区段外个人规则与 `fleet_profile.local.json`）：

```powershell
.\install.ps1 --app all --uninstall --dry-run
```

```powershell
.\install.ps1 --app all --uninstall --yes
```

- **常用安装参数**：`--app` 支持 `all`（默认）、`antigravity`（别名 `agy`）、`codex`、`claude`、`dsh`、`opencode`（别名 `oc`）以及逗号分隔的多客户端组合（兼容历史别名 `both`）；`--runtime-only` 跳过 `cae-axioms`、`cae-numerical` 与 `cae-writing` 三项方法论与形式核验技能；`--no-zotero` 跳过 Zotero MCP 探测与配置补齐；`--local-only` 限制在当前系统单侧执行而不跨侧联动 WSL。

### 安装后进入业务课题的三项初始化要点

部署完成后无需向业务课题仓库复制本配置仓库文件，直接在任一已配置客户端打开课题目录即可开始工作，日常配合以下三项初始化约定：

1. **按需通过 `/plan` 建立四节课题基准文件**：需要跨长会话保持命题前提与有效数据批次时，在课题内使用原生 `/plan` 明确原问题定义与未缩放独立终验判据，拟定 `.cae/project_anchors.md` 四节基准文件（头部固定记录 `active_batch_id` 与带时区 `last_reorganized_at`，模板见[日常使用指南](docs/workflow-guide.md#一课题初始化与四节基准文件)）；完整模式下可调用 `cae_axioms.py audit-anchors` 核验四节标题结构与相对文件链接。
2. **首次启用历史归档与可选定时采集**：会话结束钩子仅在历史库已初始化且 `enabled: true` 时触发归档。首次启用时运行对应客户端配置目录下的 `skills/cae-history/scripts/cae_history.py init --device <设备标识>`（可附加 `--dest <私人云盘目录>` 与 `--project <课题名=路径>`）；需要为无外部钩子客户端或跨会话增量记录配置后台定期采集时，在获批后运行 `cae_history.py schedule install`，详见[私人历史库指南](docs/private-history.md)。
3. **本机私有模型偏好写入 `fleet_profile.local.json`**：受管文件 `skills/cae-interop/fleet_profile.json` 维护各端模型家族净窗口与通用选型基线；本机私有的默认模型、推理挡位或自定义端点覆盖项请写入同目录下未纳入版本控制的 `skills/cae-interop/fleet_profile.local.json`，后续升级与卸载均原样保留该私有文件。

## 二、五客户端对称配置、会话恢复与历史归档

- **五客户端对称分发、主会话职责边界与只读隔离**：安装器按 5 客户端 × 2 平台 × 2 模式渲染受管全局规则（每份 `<= 2,560` B）与 4 张权限收紧的 `readonly-*` 隔离只读子代理卡片（DSH 使用内置只读子代理；全部卡片均含 `.vtk`、`.cgns`、`.h5` 等大型二进制数据或场文件止读保护，其中 `readonly-clean` 保持领域无关）。全局规则明确界定主会话职责边界：主会话专注现场核查、方案统筹、分片调度与原文件行号及退出码复核；凡大文件或跨模块修改、重型编译回归及超 `2` 轮未收敛的调试循环，统一拆为 `<= 40%` 净窗口短分片交子代理执行，禁止主会话亲自反复试改代码或直读长日志挤占主窗口。Antigravity 部署保持宿主机 `config.json` 与 `mcp_config.json` 零改动，发布验收范围见[候选版本与发布验收](docs/architecture-and-hooks.md#候选版本与发布验收)。
- **非阻塞会话恢复与历史归档**。Antigravity 注册 3 个钩子，Codex 与 Claude Code 各注册 4 个。三端按需加载 `.cae/project_anchors.md`，在字符和字节预算内优先保留第 2 至第 4 节。压缩或高水位恢复时，钩子补入本会话用户原话、回执告警和主会话职责提醒。`cae-history` 分别报告本机采集、检索索引和可选云盘同步状态。按最近活动时间倒序查询会话摘要时，使用 `since --after <起始时间> --cwd <目录> --cursor <游标>`。首页省略 `--cursor`，续页传入上一页的 `next_cursor`。详见[私人历史库指南](docs/private-history.md)。
- **可用模型目录核对、输入体积预检与回执引用行号校验**：`cae-interop` 实时核对本机 `agy models`、`codex debug models`、`opencode models` 与客户端已配置推理挡位，通过 `slice_budget.py` 对提示词与文件行段流式计量，校验 `<= 40%` 有效净窗口与文件原始字节上限（常规 `240 KiB`、`--audit` 审查 `120 KiB`、单轮并发子任务 `<= 6`），由 `peer_agent.py` 实施单层防派生调度、检测运行期压缩并默认将回执写入工作区外的本机状态目录，并经 `r6_verify.py` 逐处核对回执引用的原文件精确行号区间与无先验审查提示词，详见[跨客户端选型预演与受控调度](docs/workflow-guide.md#三跨客户端选型预演与受控调度)。

### 五客户端完整用法速查表

用户未明确点名其他客户端时，全程使用当前客户端原生工具与本端隔离只读角色即可独立配合五项 `cae-*` 技能完成课题研发；下表列出五客户端各自的配置位置、交互入口、并行分片方式与会话恢复机制：

| 客户端 | 目标配置目录 | 原生规划与交互提问 | 本端并行开发与隔离只读审查 | 会话基准与压缩恢复触发方式 |
| --- | --- | --- | --- | --- |
| **Antigravity** | `~/.gemini/config/plugins/user-guard` | `/plan`、`/grill-me`、`/btw`；结构化提问直接调用 `ask_question` | 按任务结构选用 `invoke_subagent`、`run_workflow`（`/run-workflow`）或 `/swarm` 且不混叠（复杂推导用 `/boost`，长程任务用 `/goal`）；无先验审查委派禁用自定义配置与 MCP 的 `readonly-clean`（另配 `readonly-auditor`、`readonly-collaborator`、`readonly-reader`） | `hooks.json` 注册 `SessionStart`、`PreInvocation`、`Stop`；首轮单次读取 `.cae/project_anchors.md`，出现新 `CHECKPOINT` 时恢复原话、回执告警与统筹职责提醒（长会话人类侧提醒经 `metadata.user_markdown` 零上下文消耗渲染），停止时异步触发 `cae-history` 归档 |
| **Codex** | `~/.codex` | `/plan`、`/goal`；交互提问调用 `request_user_input` | 调用 `spawn_agent` 结合只读沙箱按模型默认或扩容净窗口限域分片，代码检查可用 `/review`；无先验审查委派继承父会话模型的 TOML 卡片 `readonly-clean`（另配其余 3 张 `readonly-*` 卡片） | `hooks.json`（配合 `config.toml` 中 `features.hooks = true`）注册 `SessionStart`、`UserPromptSubmit`、`PostToolUse`、`Stop`；首次提交加载课题基准，压缩或续接恢复时在 `SessionStart` 注入恢复摘要与统筹职责提醒，停止时异步触发归档 |
| **Claude Code** | `~/.claude` | `/plan`、`/goal`、`/compact`；交互提问调用 `AskUserQuestion` | 结合 `Agent` 与 `--worktree` 开展隔离分支修改，代码检查可用 `/code-review`；无先验审查委派禁用 8 项写入、执行与联网工具的 `readonly-clean`（另配其余 3 张 `readonly-*` 卡片）；无 `[1m]` 后缀型号按 `200K` 净窗口限域 | `settings.json` 注册 `SessionStart`、`UserPromptSubmit`、`PostToolUse`、`Stop`；首次提交加载课题基准，压缩或续接后在 `SessionStart` 恢复原话、回执告警与统筹职责提醒，停止时异步触发归档 |
| **DeepSeek Harness（DSH）** | `~/.dsh` | `/plan`（`plan`）、`/goal`（`goal`）、`compact`；交互提问调用 `ask_user_question` | 依托 `native_file_sandbox` 运行；长上下文禁用 `subagent_fork`，按结构改用内置 `subagent`（局部核查与无先验只读审查）、`agent_team`（无交集多文件分片）或 `workflow`（分阶段工序） | 不注册外部钩子或卡片，采用客户端原生上下文压缩；新开会话或压缩后在提示词中要求先只读查阅 `.cae/project_anchors.md`，会话历史由 `cae_history.py sync` 或系统定时任务采集 |
| **OpenCode** | `~/.config/opencode`（优先遵循 `OPENCODE_CONFIG_DIR`） | `/plan`、`/models`、`/connect`、`/compact`；交互提问调用 `question` | 先在 `/plan` 只读主代理下确认方案再切回 `build` 执行，`opencode.json` 设 `experimental.subagent_depth = 1` 阻断再分片；四张只读卡均设 `grep: deny`，无先验审查使用另设 `skill: deny` 的 `readonly-clean` | 不注册外部钩子，`opencode.json` 默认启用 `15%` 自动压缩余量并停用内置 `272K` 上限插件；新开会话或压缩后按需只读查阅 `.cae/project_anchors.md`，会话历史由 `cae_history.py sync` 或定时任务采集 |

在以上任一客户端中，均可按需加载五项受管技能：跨会话全文检索与时间窗回顾调用 `/cae-history`；用户明确点名其他客户端协同时加载 `/cae-interop`（未指定型号时先运行 `peer_agent.py --card` 生成本地选型页）；完整模式下开展形式前提核验、两级构造性计算验证与技术学术文稿撰写时分别加载 `/cae-axioms`、`/cae-numerical` 与 `/cae-writing`。五大高频场景通用提示词模板见[日常使用指南](docs/workflow-guide.md#四跨领域五大高频场景实战提示词模板)。

### 上游环境核查与配置无损自更新（`evolve.py` 与 `--full-scan`）

`runtime/l3_meta/evolve.py`（通过 `.\install.ps1 --full-scan` 或 `bash ./install.sh --full-scan` 调用）提供面向双侧五客户端与辅助工具链的全面环境核查能力，全程对宿主机外部配置文件与 SQLite 数据库保持严格只读（零写入）：

- **双侧版本盘点与多副本冲突识别**：自动盘点当前系统与 WSL 双侧五客户端命令行、桌面端、集成开发环境扩展及 CC Switch 已安装版本，联网比对官方固定 HTTPS 发布源最新版本（`version_comparisons`）与跨侧版本滞后项，并识别同一环境下的多副本客户端二进制冲突（`multiple_cli_installations`）。无外网环境可附加 `--offline` 仅核对本机与仓库基线；单侧独立核查可附加 `--local-only`。
- **升级后命令行兼容性与 CC Switch 一致性检查**：通过 `adaptation_audit` 核查各客户端升级后的实机 `--help` 参数兼容性（`breaking_flag_changes`）、废弃参数提示与新增特性信号（Windows 跨侧联动 WSL 时严格要求跨侧返回显式布尔值 `adaptation_ok: true`）；通过只读临时快照检查 CC Switch 数据库结构版本、双侧激活卡片模型及 MCP 服务启用集合差异（`cc_switch_audit`、`agent_config_audit`）。
- **实机可用模型核对与需人工审批的更新建议**：直接调用本机 `agy models`、`codex debug models`、`opencode models` 并读取 Codex 已配置推理挡位，核对现役可用模型与 `fleet_profile.json` 基线的未收录新型号、缺失型号或上下文窗口差异，在 `llm_recommendations` 中输出候选更新建议（固定标记 `requires_user_approval: true`，未经用户批准绝不自动改写模型配置表）。

拉取本仓库上游更新（`git pull --ff-only`）或通过离线包同步多台研发设备（离线包导出与 SHA-256 校验流程见[多设备离线包与双侧配置同步规程](docs/workflow-guide.md#多设备离线包git-bundle与双侧配置同步规程)）后，按“只读环境与差异核查 → 零写入安装预演 → 获批双侧同步升级”三步完成无损更新：

```powershell
.\install.ps1 --full-scan
.\install.ps1 --audit-upgrade
.\install.ps1 --app all --dry-run --yes
```

确认 `adaptation_audit.ok` 为 `true` 且 `planned_deletions` 仅包含预期回收的未改动历史受管文件后，执行双侧无损升级并复核 `summary.dual_side_aligned` 状态：

```powershell
.\install.ps1 --app all --yes
.\install.ps1 --audit-upgrade
```

## 三、形式化前提溯源、构造性计算验证与技术写作规范

本仓库的可执行代码严格限定在跨课题普适的多客户端配置分发与信道恢复、源码行号事实核验及确定性静态架构图导出（`L0–L3`、`r6_verify.py`），以及受限载体文法下的形式证明项重放（`runtime/axioms`、`KernelMetaAudit.lean`）；具体课题的定量计算验证均在课题自身代码库中直接调用目标问题原始定义完成：

- **零领域词典的形式公理与推导前提溯源（`cae-axioms` 与 Lean 4.36.0 `KernelMetaAudit.lean`）**：不预置特定领域静态词表，禁止与运行期调度模块交叉导入。研究者在 `ProjectAxioms.lean` 与 `Claim.lean` 中声明受限上下文结构体 `Ctx`、显式前提 `Gamma` 与目标命题 `phi`（严禁用缺乏目标算子与度量结构的简单离散算术贴上目标领域变量名充当结构性定理证明）。`audit-claim` 执行原生解析器语法白名单扫描、全新临时目录纯源码重编、`trustLevel = 0` 内核重放与非退化模型约束 `ND(c)` 校验，在经典逻辑（含 `Classical.choice`）下按矛盾阻断优先序输出命题诊断状态 `claim_status` 与已提交补充前提合取子句逐项不可删减性分级 `delta_status`，配套标识符一对一匿名化（`anonymize`）、工作区外五文件 SHA-256 锁定摘要（`lock-project`）与四节课题基准检查（`audit-anchors`）。`Lean 4.36.0 Init` 不内置实数完备性与微分度量空间，亦不保证 IEEE 754 二进制浮点算术满足精确代数恒等式；将抽象形式结论用于具体数值算法前，须在课题代码库中核实目标算子与数值表示满足显式前提，且经典存在性证明不替代构造性求解与逆稳定性常数检验。详见[形式化前提核验器使用说明](docs/axiom-machine-guide.md)。
- **按附加结构递进的构造性计算验证规范（`cae-numerical`，仅提供验证规范）**：分为两级递进要求——第一级规定一般构造性计算与定量评测的普适底线，涵盖原命题定义与可用信息边界、未缩放原问题独立终验与原位状态事务保护、残差与真解误差界分及参考证据独立性定界、以及端到端全周期资源计量、多查询离线成本摊销与留出集防泄漏；第二级仅在原问题实际引入对应数学结构时条件触发，分别规范不等式约束可行根、一阶 KKT 驻点与最优性的三层分离，精确有理数域对称舒尔补 $LDL^T$ 与算子代数检验及浮点微扰双向边界，参数延拓有向弧长追踪与简单分岔识别，以及连续算子离散渐近收敛阶与特定连续介质物理结构检验。由相容阶推导真解逼近阶时，须核实两点逆稳定性。详见[构造性计算验证参考手册](template/skills/cae-numerical/references/verification-baseline.md)。
- **据实签发的技术与学术写作规范（`cae-writing`，仅提供写作规范）**：遵循核心问题提纲先行、前提与数据事实清单核定后独立上下文成稿的流程，锁定唯一有效数据批次 `active_batch_id`，各层仅签发该层已证实证据支撑的结论，定量实验按原问题实际结构引用 `cae-numerical` 披露对应指标，配套专业学术与软件工程书面语准则。

### 本配置仓库完整性自检命令（维护与克隆校验用）

以下命令用于克隆或修改**本配置仓库自身**后，在仓库根目录一次性核验八项总纲规范、两张确定性静态 SVG 流程图、23 组 Lean 4.36.0 隔离内核重放夹具、L2 分片与行号自检以及全量单元测试（用户在自身业务课题仓库开展日常研发时无需复制或运行下列仓库自检命令，直接使用已部署至客户端的原生 `/plan` 与 `cae-*` 技能即可）：

```powershell
python3.14 -B -X utf8 install.py --verify-charter
python3.14 -B -X utf8 install.py --export-panorama --check
python3.14 -B -X utf8 runtime/axioms/cae_axioms.py verify
python3.14 -B -X utf8 runtime/axioms/cae_axioms.py audit-lean --run-lean
python3.14 -B -X utf8 runtime/axioms/cae_axioms.py export-panorama --check
python3.14 -B -X utf8 runtime/l2_interop/slice_budget.py --self-test
python3.14 -B -X utf8 runtime/l2_interop/r6_verify.py --self-test
python3.14 -B -X utf8 tests/check_test_equivalence.py --self-test
python3.14 -B -X utf8 -m unittest discover -s tests -v
```

## 四、架构与形式化核验流程图

![多客户端研发配置、形式化前提核验与构造性计算验证流程](docs/assets/runtime-architecture-panorama.svg)

Codex 与 Claude Code 通过 `PostToolUse` 记录用户对提问工具的答复。各端事件及其触发条件见[钩子事件表](docs/architecture-and-hooks.md#二客户端钩子事件约定无-pretooluse)。

![形式化公理与推导前提核验流程图](docs/assets/axiom-machine-panorama.svg)

### 仓库目录结构速览

| 顶层路径 | 模块职责与依赖边界 |
| --- | --- |
| `install.py`、`install.ps1`、`install.sh` | 跨平台五客户端安装、预演、精确卸载、双侧一致性审计（`--audit-upgrade`）、上游环境核查（`--full-scan`）、静态流程图导出与总纲核验入口 |
| `CHARTER.md`、`AGENTS.md`、`VERSION` | 仓库八项基本规范总纲、本仓维护说明与语义版本号唯一基准（配套 `asset-licenses.json` 非源码受管资产许可清单） |
| `template/` | 五客户端渲染源模板：含非 Markdown 后缀全局规则模板 `rules/global_rules.tmpl`、四张只读角色规格 `_shared/agents_spec.json`、Antigravity 插件清单 `user-guard/` 及五项受管技能 `skills/{cae-interop,cae-history,cae-axioms,cae-numerical,cae-writing}/` |
| `runtime/` | 六个单向无环依赖的 Python 3.14+ 纯标准库平铺子包：`l0_core/`（路径安全、原子写入、文件锁、只读 SQLite 快照与四节标题解析）、`l1_continuity/`（按客户端注册 3 或 4 个非阻塞钩子）、`history/`（脱敏会话归档、SQLite FTS5 全文检索与定时采集）、`l2_interop/`（可用模型核对、选型卡、分片体积校验、单层跨端调度与原文件行号核验）、`axioms/`（零领域词典 Lean 4.36.0 前提核验与五文件锁定摘要，禁止与运行期模块交叉导入）、`l3_meta/`（20 组合渲染、历史哈希清理、双侧部署、上游适配核查 `evolve.py`、静态 SVG 导出与总纲核验） |
| `docs/` | 日常使用指南、形式化前提核验说明、私人历史库指南、架构与钩子参考、维护者自检清单、科研知识产权自查表，以及 `docs/assets/` 下两张确定性静态矢量流程图 |
| `tests/` | 各包单元与集成测试套件、边界攻击夹具 `fixtures/`、表驱动测试等价性检查器 `check_test_equivalence.py` 与单点语义变异测试器 `run_mutation_gate.py` |
| `.timestamps/` | 历次正式发布版本的 RFC 3161 权威时间戳存证文件与离线核验说明 |

## 五、文档导航

[日常使用指南](docs/workflow-guide.md) · [形式化核验说明](docs/axiom-machine-guide.md) · [私人历史库指南](docs/private-history.md) · [架构与钩子参考](docs/architecture-and-hooks.md) · [维护者自检清单](docs/author-inquiry-checklist.md) · [知识产权自查表](docs/research-ip-checklist.md) · [CHARTER.md](CHARTER.md) · [AGENTS.md](AGENTS.md) · [CHANGELOG.md](CHANGELOG.md) · [CITATION.cff](CITATION.cff) · [VERSION](VERSION)

## 六、资助致谢、English Overview 与开源许可

### 1. 资助致谢

本人感谢国家留学基金管理委员会（China Scholarship Council, CSC）对本人海外留学期间生活费的资助（学号 `202506280162`，批准文号 `留金选[2025]37号`）。该资助仅用于个人生活费用，与本项目的研发、经费及成果归属无关。参阅[作者声明](LEGAL.md#作者声明)与[学位申请中的实践成果与署名规范](LEGAL.md#学位申请中的实践成果与署名规范)。

### 2. English Overview

Unified multi-client configuration, lossy-channel recovery, formal premise auditing, and constructive verification standards for **Antigravity, Codex, Claude Code, DeepSeek Harness (DSH), and OpenCode** across Windows, WSL 2, and Linux, built on the **Python 3.14 standard library** and **Lean 4.36.0** (`Init` only):

- **Installation, Client Workflows & Lossless Self-Update (`install.py`, `runtime/l3_meta/evolve.py`)**: Supports full 5-skill deployment or Lean-free `--runtime-only` deployment across selectable clients (`--app`), `--no-zotero`, `--local-only`, pre-flight `--dry-run`, and manifest-backed `--uninstall` with conflict protection for unrecorded user files and exact SHA-256 retirement of unmodified legacy files. In research projects, users work directly via each client's native `/plan` mode, optional `.cae/project_anchors.md` baselines, opt-in `cae_history.py init` archiving, and untracked `fleet_profile.local.json` model overrides. `--full-scan` (with `--offline` and `--local-only`) performs strictly read-only dual-side version comparisons against official HTTPS releases, multi-binary conflict checks, CC Switch SQLite snapshot audits, post-upgrade CLI flag compatibility checks (`adaptation_audit`), and human-approval-gated live model catalog reconciliation (`llm_recommendations`), pairing with `git pull` or offline `git bundle` transfers via `--audit-upgrade` and `--dry-run` before `--yes` upgrades.
- **Layer 1 — Channel & Multi-Client Governance (`l0_core`, `l1_continuity`, `history`, `l2_interop`, `l3_meta`)**: Renders 20 client, platform, and mode combinations (`<= 2,560` B global rules) with four isolated `readonly-*` subagent roles (DSH uses built-in read-only subagents) and zero custom slash command conflicts. Enforces main-session coordinator discipline—keeping the main session focused on inspection, planning, slice dispatch, and line-number verification while delegating large edits, heavy test runs, and multi-round debugging loops exceeding two iterations to short `<= 40%` net-window subagent slices. Non-blocking hooks load `.cae/project_anchors.md` once (prioritizing sections 2–4) and restore user prompts, polluted or rejected receipt alerts, and coordinator-duty reminders upon compaction without daily uncompacted token overhead. `cae-interop` validates context-window (`<= 40%`) and byte (`240 KiB` or `120 KiB`) slice caps, runs single-depth cross-client tasks, and verifies cited source line ranges (`r6_verify.py`). `cae-history` indexes redacted sessions with SQLite FTS5. To page through session summaries, use `since --after <start> --cwd <directory> --cursor <cursor>`. Omit `--cursor` on the first page and use the previous page’s `next_cursor` thereafter. See [deployment and verification](docs/architecture-and-hooks.md#候选版本与发布验收).
- **Layer 2 — Zero-Domain Formal Premise Auditing (`runtime/axioms`, `cae-axioms`, `KernelMetaAudit.lean`)**: Decoupled package depending only on `l0_core`, the Python standard library, and Lean 4.36.0 (`Init` only). Recompiles `ProjectAxioms.lean` and `Claim.lean` from source in an isolated temporary directory with `trustLevel = 0` kernel replay, enforces restricted `Ctx` grammar and non-degenerate model constraints `ND(c)`, and reports contradiction-priority `claim_status` alongside clause-by-clause irreducibility diagnostics `delta_status` for submitted supplemental premises, AST-level identifier anonymization, out-of-workspace SHA-256 lock digests, and four-section project baseline audits. Classical deductions in Lean `Init` do not embed real completeness or IEEE 754 floating-point arithmetic guarantees and must be paired with constructive project-level verification.
- **Layer 3 — Constructive Verification & Technical Writing Specifications (`cae-numerical`, `cae-writing`)**: Zero-script on-demand methodological specifications. `cae-numerical` separates universal baselines (unscaled original-problem verification, state-transaction rollback safety, residual-versus-error distinction and reference-evidence independence, end-to-end lifecycle resource accounting, multi-query offline amortization, and holdout isolation) from structure-conditioned checks triggered only when the target problem introduces inequality constraints, exact rational matrix or operator identities, parameter continuation paths, or continuous-operator discretization. `cae-writing` enforces single active data batch (`active_batch_id`) discipline, evidence-bounded claims, and clear technical prose.

I thank the China Scholarship Council for supporting my living expenses while studying abroad; this support covered personal living expenses only and was unrelated to the development, funding, or ownership of this project ([declaration](LEGAL.md#english-summary)). Licensed under [Apache-2.0](LICENSE).

### 3. 开源许可、商标声明与免责边界

Copyright 2026 Xinyu Li (Xinyu-Li-1997)。引用见 [CITATION.cff](CITATION.cff)；再分发须遵守 [Apache License 2.0](LICENSE) 并按第 4(d) 条保留 [NOTICE](NOTICE) 中的适用归属声明。本项目与各厂商无官方关联，商标归各自权利人所有；安全关键决策须经独立核验。参阅 [LEGAL.md](LEGAL.md)、[SECURITY.md](SECURITY.md)、[CONTRIBUTING.md](CONTRIBUTING.md) 与 [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)。
