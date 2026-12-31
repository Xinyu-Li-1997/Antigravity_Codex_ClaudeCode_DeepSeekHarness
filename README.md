# 多客户端研发配置、形式化前提核验与构造性计算验证规范

[![DOI](https://img.shields.io/badge/DOI-10.5281%2Fzenodo.24293507-blue.svg)](https://doi.org/10.5281/zenodo.24293507)
[![CI](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/actions/workflows/ci.yml/badge.svg)](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness)](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/releases)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![Python 3.14](https://img.shields.io/badge/Python-3.14_stdlib-3776AB.svg)](install.py)
[![Lean 4.36.0](https://img.shields.io/badge/Lean-4.36.0_Init_only-6E56CF.svg)](template/skills/cae-axioms/lean/KernelMetaAudit.lean)

本仓库面向 **Antigravity、Codex、Claude Code、DeepSeek Harness（DSH）与 OpenCode** 五款客户端提供跨平台对称研发配置，覆盖 Windows、WSL 2 与 Linux 环境。五端统一依托客户端原生 `/plan`、按需加载的 `cae-*` 受管技能与隔离只读角色 `readonly-*` 协同工作，其中 DSH 采用内置只读子代理。
仓库不分发独立的 `commands/*.md` 命令模板文件与旧 `workflows/` 目录；支持技能斜杠映射的客户端（Antigravity、Claude Code 与 OpenCode）在界面输入框 `/` 菜单中自动映射 `/cae-*` 入口，无头禁技能模式则通过 `--disable-slash-commands` 或屏蔽环境变量停用该映射。

技能前缀 `cae-*` 仅沿用早期项目命名，不设特定学科边界。全仓能力按**功能职责**解耦为彼此独立的三层，且与第一章按**运行时机**划分的三层触发机制正交：
第一层仅依赖 Python 3.14+ 标准库，支持 `--runtime-only` 免 Lean 独立部署，面向一切通用软件工程与多代理协作；
第二层基于固定版本 Lean 4.36.0 标准库 `Init`，不预置任何学科词典，面向任意可表达为显式前提与目标命题的通信协议、算法不变量或抽象公理体系；
第三层以文本方法论规范同时覆盖通用定量评测、附加数学结构专项检验、开源软件技术文档与各学科学术论文。
本文件作为面向使用者与审查者的自包含总手册，完整列出分层架构、可执行操作命令、退出码决策表与两级元更新规程。

<a id="sec-nav"></a>

**快速导览**：[环境与安装](#一环境准备与安装) · [渐进五步流程](#sec-quickstart) · [五端速查表](#五客户端完整用法速查表) · [核心机制总表](#全仓核心机制对照总览表) · [多代理与跨端调度](#sec-collab) · [历史归档与书签更新](#sec-history) · [两级元更新](#sec-evolve) · [形式、计算与写作规范](#三形式化前提溯源构造性计算验证与技术写作规范) · [目录与自检](#仓库目录结构速览) · [演进原理](docs/design-rationale.md) · [English Overview](#2-english-overview)

| 功能职责层 | 技术基础与分发组件 | 通用适用范围 | 运行期加载方式 |
| --- | --- | --- | --- |
| **第一层：运行期治理与脱敏历史归档** | Python 3.14+ 纯标准库；全局规则、三端钩子、`readonly-*` 角色卡、`cae-interop`、`cae-history` | 一切通用软件工程与多代理研发：主会话统筹分片、原话与问答恢复、无先验反例审查、单层跨端调度、行号核验与脱敏归档 | 全局规则与三端钩子常驻生效；两项运行期技能按需触发 |
| **第二层：零领域词典形式化前提核验** | 固定 Lean 4.36.0：`KernelMetaAudit.lean` 调原生 `Lean` 接口，`ProjectAxioms.lean` 仅导入 `Init` | 任意可表达为受限载体 `Ctx`、显式前提 `Gamma` 与目标命题 `phi` 的协议、状态机、算法不变量或公理体系 | 零常驻钩子；完整模式按需加载 `cae-axioms` 隔离重放 |
| **第三层：两级计算验证与据实写作规范** | 方法论文本技能 `cae-numerical` 与 `cae-writing`，不附带脱离业务课题代码的评测脚本 | 通用定量评测、按附加数学结构触发的专项检验、开源软件技术文档及静态 SVG 流程图、各学科学术论文 | 零常驻钩子；完整模式按需查阅，见[第三章](#三形式化前提溯源构造性计算验证与技术写作规范) |

| 部署模式 | 工具链要求 | 分发资产与受管技能范围 | 适用环境与裁剪规则 |
| --- | --- | --- | --- |
| **完整模式** | Python 3.14+ 与 Lean 4.36.0 | 全局规则、适用的 `readonly-*` 只读角色卡、三端生命周期钩子及全部 `5` 项受管技能 | 通用软件研发、形式化前提核验、定量计算验证与技术学术写作；默认启用，不设任意子集开关 |
| **`--runtime-only` 精简模式** | 仅需 Python 3.14+，免装 Lean | 全局规则、适用的 `readonly-*` 只读角色卡、三端生命周期钩子及 `cae-interop`、`cae-history` 两项技能 | 纯软件工程与多客户端协作环境；部署时自动从受管规则中裁剪后三项技能引用 |

![运行期架构与跨端治理全景图](docs/assets/runtime-architecture-panorama.svg)

<a id="一环境准备与安装"></a>

## 一、环境准备与安装

正式部署前须先确认本机工具链就绪；仅使用 `--runtime-only` 精简模式时可跳过 Lean 4.36.0。向宿主机全局配置目录执行写入或卸载前，必须先运行 `--dry-run` 零写入预演并取得用户批准。配置合并、备份清单与异常恢复细则见[架构与钩子参考](docs/architecture-and-hooks.md#配置合并备份和恢复)。

```powershell
# 1. 按需安装 Python 3.14 与固定版本 Lean 4.36.0 工具链
uv python install 3.14
elan toolchain install leanprover/lean4:v4.36.0
```

```powershell
# 2. 探测本侧已装客户端并执行零写入预演；Linux 与 WSL 环境改用 bash ./install.sh
.\install.ps1 --probe-apps
.\install.ps1 --app all --dry-run --yes
.\install.ps1 --app agy,codex,oc --runtime-only --no-zotero --dry-run --yes
```

```powershell
# 3. 获批后按一致范围参数正式部署，并立即执行只读一致性复核
.\install.ps1 --app all --yes
.\install.ps1 --app all --audit-upgrade

# 若采用指定客户端精简模式，部署与复核保持相同参数
.\install.ps1 --app agy,codex,oc --runtime-only --no-zotero --yes
.\install.ps1 --app agy,codex,oc --runtime-only --no-zotero --audit-upgrade
```

```powershell
# 4. 只读卸载预演与获批精确卸载
.\install.ps1 --app all --uninstall --dry-run
.\install.ps1 --app all --uninstall --yes
```

- **客户端选择与附加开关**：`--app` 支持 `all`、`antigravity` 或缩写 `agy`、`codex`、`claude`、`dsh`、`opencode` 或缩写 `oc`、逗号分隔列表及历史兼容值 `both`；`--no-zotero` 跳过 Zotero MCP 自动补齐；`--local-only` 限定仅操作当前宿主单侧环境。
- **单侧探测与双侧自动联动**：`--probe-apps` 仅探测当前宿主单侧客户端。在 Windows 侧运行安装、卸载、`--audit-upgrade` 或 `--full-scan` 时，仅当检测到 `wsl` 可用、未显式传入任何五端目标目录参数且未指定 `--local-only` 时，程序才自动联动 WSL 侧同步执行。
- **只读一致性复核判定**：`--audit-upgrade` 完成只读比对后正常退出码恒为 `0`，预演模式下 `backup_dir` 为 `null`。使用者须读取输出 JSON 中的 `summary.all_aligned` 与各端 `drift_files` 确认配置一致；触发双侧联动时须一并核对 `summary.dual_side_aligned: true`。
- **自动备份、旧文件按哈希清理与同名冲突中止**：安装器替换受管文件前自动创建带清单的备份目录，按路径与 `legacy_v7_hashes.json` 中的 SHA-256 摘要精确清理未改动的历史遗留受管文件，保留用户自行修改的文件；若遇到既不在现役清单中、也不匹配历史摘要的异内容同名文件，安装器立即中止写入。
- **精确卸载与私有配置保护**：Antigravity 安装与升级对宿主机全局 `config.json`、`mcp_config.json` 保持零写入，仅在显式卸载时按归属规则清理旧版遗留的 `user-guard` 专属键。
  卸载流程仅移除受管规则区段与未改动的受管文件，完整保留个人规则与未受管的 `fleet_profile.local.json`。当 `opencode.json` 含有用户保留项、非受管字段、已修改的协议参数或缺少归属清单时，卸载器完整保留其供应商协议元数据，详见[OpenCode 配置归属与恢复](docs/architecture-and-hooks.md#opencode-配置归属与恢复)。

<a id="sec-quickstart"></a>

### 三层运行时机触发机制与五步渐进研发流程

全局部署完成后，直接进入任意新建课题或既有代码仓库即可工作，无需向业务仓库复制本配置仓脚本。下表按**运行时机**划分三层触发机制，与开篇按**功能职责**划分的三层正交独立；第一层运行期技能 `cae-interop` 与 `cae-history` 在运行时机上均归属按需加载层：

| 触发层级 | 生效条件 | 核心保护与运行边界 |
| --- | --- | --- |
| **1. 常驻自动生效层** | 全局安装后默认生效，无需创建 `.cae/` 目录 | `6` 条受管全局规则 `<= 2,560 B` 约束主会话统筹与分片边界；三端 L1 非阻塞钩子记录脱敏原话与问答答复，压缩后恢复原话与去重回执告警，会话结束按条件异步增量采集 |
| **2. 可选跨会话书签层** | 项目按需建立 `.cae/project_anchors.md` | 仅作跨会话保留原命题、有效数据批次 `active_batch_id` 与已否决方案的轻量导航书签，不充当严谨模式的启用开关；读取上限 `256 KiB`，缺失、仅含空白或读取受阻时回退根目录 `project_anchors.md`（首文件可读且含非空内容时不回退），均不可用时静默跳过且绝不自动创建 `.cae/` |
| **3. 专项技能与只读角色层** | 按任务场景或用户点名按需加载，日常零额外开销 | 核心改动后由顶层主会话调度 `readonly-clean` 无先验审查；用户点名他端加载 `cae-interop`，跨会话检索加载 `cae-history`，完整模式按需加载 `cae-axioms`、`cae-numerical`、`cae-writing` |

首次接入新仓库或成熟老代码库时，按以下五步顺序推进日常研发：

1. **新建与既有仓库初始化**：
   - **保留既有权威文档**：已有 `CHARTER.md`、`AGENTS.md`、`CLAUDE.md` 或专门设计目录的老库继续以原有文档为唯一权威正文，严禁将既有规范抄写双份至 `.cae/project_anchors.md`。未创建书签文件时钩子静默跳过；启用书签时可将 `.cae/` 记入本机 `.git/info/exclude`，在未跟踪文件条件下保持仓库 Git 状态零改动。
   - **轻量书签结构与相对链接**：启用 `.cae/project_anchors.md` 时可参照[日常使用指南第一章](docs/workflow-guide.md#一课题初始化与四节基准文件)模板编写。
     头部仅设 `active_batch_id` 与含秒及显式时区的 ISO-8601 时间戳 `last_reorganized_at`；正文按 `一、研究命题与前提假设`、`二、当前数据批次与基准文件索引`、`三、工作表示、实现约定与适用边界`、`四、已否决方案与待抽提反例` 四节非空组织，向下兼容整组旧版四节标题与历史仓内回执目录的只读读取，但禁止新旧标题混用。
   - **批次词元匹配与恢复切片预算**：纯理论或纯规范文稿可将 `active_batch_id` 设为 `N/A` 并豁免正文批次核对；其余课题中 `active_batch_id` 须在第二节可见正文中作为独立词元出现，第二节仅用相对书签所在目录的纯相对路径链接指向老库既有文档，如 `../README.md`。
     L1 按包装后切片 `<= 2,048` UTF-8 字节与 `<= 2,048` 字符上限（受当轮剩余恢复配额约束）裁剪注入，超出可用配额时先保留各节标题，再按第 2、3、4、1 节顺序分配正文余量并截断超限尾部；`2,020 B` 为精简核验器的原始文件体积告警阈值，并非 L1 固定零截断常数。
   - **双模式静态书签校验**：完整模式运行 `cae_axioms.py audit-anchors --file .cae/project_anchors.md`，精简模式运行 `skills/cae-history/scripts/core.py audit-anchors --file .cae/project_anchors.md`，二者均核验**第二节**本地相对文件链接（其余章节若含链接需人工核对）；完整模式另对规范化超 `2,048` 字符或原始超 `8,192 B` 发出告警。
     精简模式对原始超 `2,020 B` 发出体积告警，对第二节中除 `http://`、`https://`、`mailto:` 与 `#` 页内片段外的非相对协议链接报 `ANCHOR_SEC2_NON_RELATIVE_LINK`，对越出工作区根目录的相对路径报 `ANCHOR_SEC2_LINK_ESCAPES_ROOT`，无链接文本不强制要求补链。底层解析边界见[架构与钩子参考](docs/architecture-and-hooks.md#会话恢复回执去重与外部状态清理协议)。
   - **私人历史库与私有模型偏好初始化**：首次启用历史归档运行一次 `cae_history.py init`，省略 `--device` 时默认取 `local`；个人模型偏好与上下文窗口覆盖写入未纳入版本跟踪的 `fleet_profile.local.json`。
2. **单客户端原生 `/plan` 统筹、单层分片开发与无先验审查**：
   - 主会话利用当前客户端原生 `/plan` 与提问工具核定原命题、输入边界与可写白名单，全程专注方案统筹以及磁盘原文件精确行号与退出码复核，严格区分“源码已修改、离线单测已通过、算例或实机已验证”三种状态。
   - 核心研发遵循“最小失败反例先行 → 单层限域修改 → `readonly-clean` 无先验审查”。凡遇大文件修改、跨模块重构、重型编译回归或超过 `2` 轮未收敛的调试循环，一律拆为单层叶子短分片交子代理执行：
     单切片估算 Token `<= 40%` 有效净窗口，原始字节常规 `<= 240 KiB`、审查 `<= 120 KiB`，单轮并发 `1 <= fanout <= 6`，单份回执摘要 `<= 4,096 B`。本端可写分片须采用关闭子代理派生权限的单层可写角色而严禁调用 `self`，无先验反例审查统一由主会话委派 `readonly-clean`。
3. **用户明确点名他端时的跨端受控调度**：
   - 仅当用户明确点名其他客户端或要求查看本机可用模型目录时加载 `cae-interop`。未指定模型与推理挡位时先运行 `peer_agent.py --card` 生成标准输出 `< 200 B` 的离线 HTML 选型卡，再经 `slice_budget.py` 预检行段预算（超限返回退出码 `4`）；
     随后对 `peer_agent.py` 先执行同参数 `--dry-run` 预演再发起正式单层无头调用，采纳回执前运行 `r6_verify.py` 校验磁盘原文件精确行号区间与中立无先验提示词，并由主会话核对真实退出码，详见[跨端受控调度专节](#sec-interop)。
4. **切换主会话与恢复历史记录及五步书签更新**：
   - `cae-history` 自动脱敏归档五端可见对话、提问工具多题答复、规划文档、看板计划与工作区外回执。开启新会话或切换主控客户端时，运行 `cae_history.py since --after <起始时间> --cwd <目录>` 按游标倒序翻页接力。
   - 日常新开会话仅只读加载书签，绝不在后台静默改写研究前提；阶段定稿需更新书签时，严格按“起草 `.cae/project_anchors.draft.md` → 运行 `audit-anchors` 静态校验 → 用户确认原子替换并推进 `last_reorganized_at`”的五步规程执行，详见[历史归档与书签更新专节](#sec-history)。
5. **完整模式按需开展形式前提核验、两级计算终验与唯一批次写作**：
   - 按任务需求加载 `cae-axioms`、`cae-numerical` 与 `cae-writing`，依次完成固定版本 Lean 4.36.0 隔离重放、未缩放原问题两级构造性计算终验，以及绑定唯一有效数据批次 `active_batch_id` 的技术文档或学术论文成稿，详见[第三章](#三形式化前提溯源构造性计算验证与技术写作规范)。

## 二、五客户端对称配置、多代理协作与两级元更新

五款客户端均可独立作为顶层主控会话完成完整研发流程。Codex 与 Claude Code 额外注册 `PostToolUse` 钩子以完整记录提问工具的多题结构化答复；`cae-history` 按递增批次序号分别报告本机采集 `local_capture_ok`、全文检索索引 `local_index_ok` 与可选云盘同步 `cloud_sync_status` 三项独立状态。跨学科高频任务提示词模板见[日常使用指南第四章](docs/workflow-guide.md#四跨领域五大高频场景实战提示词模板)。

### 五客户端完整用法速查表

| 客户端 | 目标配置目录 | 原生规划与提问入口 | 本端单层分工与隔离只读审查 | 会话基准与压缩恢复触发 |
| --- | --- | --- | --- | --- |
| **Antigravity** | `~/.gemini/config/plugins/user-guard` | `/plan`、`/grill-me`、`/btw`、`/boost`、`/goal`；`ask_question` | 按拓扑择一用 `invoke_subagent`、`run_workflow` 或 `/swarm`；可写分片经 `define_subagent` 关派生且禁调 `self`；主会话调移除派生权限的 `4` 张只读卡 | `hooks.json` 注册 `SessionStart`、`PreInvocation`、`Stop` 共 `3` 事件，无 `PreToolUse`；`Stop` 单次续接零工具挂起承诺与代码外悬空冒号；新 `CHECKPOINT` 恢复原话与告警 |
| **Codex** | `~/.codex` | `/plan`、`/goal`、`/review`；`request_user_input` | `spawn_agent` 按净窗口派发单层叶子分片；主会话调继承父模型、设 `sandbox_mode = "read-only"` 与受限特性的 `4` 张 `.toml` 只读卡 | `hooks.json` 配 `config.toml` 缺省补齐 `features.hooks = true` 注册 `4` 事件；`Stop` 核实整轮零工具挂起承诺后单次 `block`；首轮载书签，压缩或 `resume` 重注摘要与告警 |
| **Claude Code** | `~/.claude` | `/plan`、`/goal`、`/compact`、`/code-review`；`AskUserQuestion` | `Agent` 配 `--worktree` 派单层可写分片，`[1m]` 按 `1M`、无后缀默认 `200K` 窗口核算；主会话调禁 `Agent`、写、执行与联网等 `8` 项工具的 `4` 张只读卡 | `settings.json` 注册 `SessionStart`、`UserPromptSubmit`、`PostToolUse`、`Stop` 共 `4` 事件；`Stop` 核实整轮零工具挂起承诺后单次 `block`；压缩或 `resume` 重注原话与告警 |
| **DeepSeek Harness（DSH）** | `~/.dsh` | `/plan`、`/goal`、`compact`；`ask_user_question` | 依托 `native_file_sandbox`，长上下文禁用 `subagent_fork`；择一用单层内置 `subagent`、多文件 `agent_team` 或顺序工序 `workflow` | `0` 个外部钩子且无外部角色卡，采用原生上下文压缩；新会话或压缩后在提示词中要求只读查阅书签，历史由 `cae_history.py sync` 或定时任务采集 |
| **OpenCode** | `~/.config/opencode`，优先读 `OPENCODE_CONFIG_DIR` | `/plan`、`/models`、`/connect`、`/compact`；`question` | `/plan` 确认方案后切 `build` 执行，`opencode.json` 缺省补齐 `experimental.subagent_depth = 1` 阻断再分片；`4` 张只读卡设 `grep: deny` 与 `task: deny`，`readonly-clean` 另设 `skill: deny` | `0` 个外部钩子，`opencode.json` 缺省补齐 `15%` 自动压缩余量并停用内置 `272K` 上限插件；按需只读查阅书签，历史由 `cae_history.py sync` 或定时任务采集 |

### 全仓核心机制对照总览表

四端分发的全部 `4` 张 `readonly-*` 静态角色卡均内置 `.vtk`、`.cgns`、`.h5` 等大型二进制场文件止读规则，其中 `readonly-clean` 保持零学科预设：Antigravity、Claude Code 与 OpenCode 在卡片工具或权限字段中显式移除或拒绝子代理派生工具，Codex 静态 `.toml` 卡片则锁定 `sandbox_mode = "read-only"` 与受限特性表并配合单层指令隔离。
下表按 `(a)` 至 `(e)` 五组防失真机制汇总全仓确定性校验阈值、退出码与对应模块：

| 防失真类别与风险场景 | 确定性检查机制、公开配额阈值与退出码 | 对应模块与详述位置 |
| --- | --- | --- |
| **`(a)` 会话压缩丢失原话与课题前提** | L1 恢复预算默认 Antigravity `7,600` 字符、Codex 与 Claude Code `8,000` 字符；书签读取上限 `256 KiB`，包装后恢复切片上限 `<= 2,048` UTF-8 字节与 `<= 2,048` 字符；双模式 `audit-anchors` 校验头部、批次与第二节相对链接 | `runtime/l1_continuity/` · 见[五步流程步骤 1](#sec-quickstart) |
| **`(a)` 回执告警重刷、陈旧跨会话混入或漏报** | 回执告警结合会话启动时间与 Git `HEAD` 提交水位过滤旧提交陈旧回执，并按最多 `128` 项稳定键去重；单轮预算仅够展示双徽章其中一项时仅登记已展示键，未展示项后续普通轮次补报 | `runtime/l1_continuity/` · 见[恢复与清理协议](docs/architecture-and-hooks.md#会话恢复回执去重与外部状态清理协议) |
| **`(a)` 分片越窗与子代理有损压缩误判通过** | `slice_budget.py` 与 `peer_agent.py` 预检 `<= 40%` 净窗口、常规 `<= 240 KiB`、`--audit` `<= 120 KiB`、`1 <= fanout <= 6`，超限退出 `4`、非法参数退出 `2`；回执摘要 `<= 4,096 B` 与 `answer_file` 分离，只读压缩保留 `REJECT` 且仅将通过或未决结论降为 `needs_evidence`（退出 `5`） | `slice_budget.py`、`peer_stream.py` · 见[跨端受控调度](#sec-interop) |
| **`(b)` 零工具挂起承诺空转与悬空冒号中断** | 三端 `Stop` 钩子对整轮零工具调用且末段口头承诺启动定时器或后台委派等待结果按轮次锁单次防空转（Antigravity 返 `continue`，Codex 与 Claude 核实转录整轮零工具后返 `block`，容器感知代码外悬空冒号单次补发仅限 Antigravity） | `runtime/l1_continuity/uguard_hook.py` · 见[历史归档专节](#sec-history) |
| **`(b)` 多层递归再派生失控与跨端权限越界** | 本端与跨端对称执行单层叶子约束：`define_subagent` 关派生、`UGUARD_PEER_DEPTH=1`、Codex `--no-subagents`、DSH 禁 `8` 项派生插件、`subagent_depth = 1` 及只读卡去派生与只读沙箱；无头调用分层施加只读沙箱与 `clean` 禁技能参数，预检失败退出 `2`、运行失败退出 `1` | `global_rules.tmpl`、`agents_spec.json`、`peer_overlays.py` · 见[本端单层分工](#sec-collab) |
| **`(b)` 审查无界推翻已收敛模块或虚构行号** | `readonly-clean` 与 `--preset clean --audit` 按五类实质问题输出 `REJECT`、无缺陷输出 `APPROVE`、缺材料输出 `NEEDS_EVIDENCE`，适用边界与静态未验证项归入独立小节；`r6_verify.py` 扫描 CommonMark 链接核验磁盘原文件行号与中立提示词 | `agents_spec.json`、`peer_stream.py`、`r6_verify.py` · 见[三态裁决与退出码](#sec-collab) |
| **`(b)` 可写任务越界改文件与共享工作树误删** | 受控 `work` 调用配 `--allow-write` 与 `--verify-cmd`，只读越界退出 `1`、白名单外写入退出 `3`；共享工作树禁多写并发，洁净启动仅定向回滚越界文件、含既有或并发未知改动保留现场，`--isolated-candidate` 通过头指针、索引与文件身份核对时按基线回滚并依 `rollback_status` 复核 | `peer_worktree.py` · 见[八项退出码决策表](#sec-interop) |
| **`(c)` 配置仓环依赖、废止术语残留与隐私泄漏** | `install.py --verify-charter` 按 `1` 至 `8` 固定顺序核验六子包 AST 单向无环导入、20 组合沙盒渲染部署、上游参数适配、Lean 内核重放、废止术语与 `120 KiB` 源码上限、文档链接与两张静态 SVG、`VERSION` 与 `asset-licenses.json` SHA-256、受管文本隐私脱敏 | `charter_check.py`、`charter_hygiene.py` · 见[完整性自检命令](#本配置仓库完整性自检命令维护与克隆校验用) |
| **`(c)` 测试断言删减、容差放宽与测试膨胀** | `tests/check_test_equivalence.py` 在隔离副本中核对双树用例配对、断言参数指纹、子用例状态隔离与行数边界翻转；`tests/run_mutation_gate.py` 校验业务测试 `<= 11,000` 行、测试工具 `<= 2,800` 行上限及 `14` 项核心安全不变量单点变异零幸存 | `check_test_equivalence.py`、`run_mutation_gate.py` · 见[完整性自检命令](#本配置仓库完整性自检命令维护与克隆校验用) |
| **`(d)` 路径逃逸、同名二进制劫持与文件锁竞态** | `core.py` 对读写目标核验扩展长路径、模拟盘符、符号链接、重解析点、硬链接计数与跨平台咨询文件锁身份一致性；`probe.py` 探测可执行文件时剥离当前目录相对 `PATH` 项与异常单点 `PATHEXT` | `runtime/l0_core/core.py`、`runtime/l3_meta/probe.py` · 见[架构与钩子参考](docs/architecture-and-hooks.md#一分层结构与单向无环依赖) |
| **`(d)` 数据库并发撕裂与仓外状态无界堆积** | `readonly_sqlite_snapshot` 在三文件 `512 MiB` 内复制只读快照并拒非空 `-journal`，Codex 库超 `1 GiB` 切受限只读 URI；非阻塞锁下按 `7` 天、`16` 份、`32 MiB` 清流日志，按 `7` 天与 `128` 组淘汰终态回执，按 `24` 小时与 `16` 张清选型卡，按 `120` 秒与 `600` 秒清 Lean 缓存 | `core.py`、`peer_worktree.py`、`select_card.py`、`meta_audit.py` · 见[私人历史库指南](docs/private-history.md) |
| **`(d)` 升级旧文件残留与用户私有配置覆盖冲突** | `deploy.py` 按现役清单与 `legacy_v7_hashes.json` 中的 SHA-256 摘要回收未改动旧文件，遇无清单同名异内容冲突立即中止，保留 `fleet_profile.local.json`，并在 `opencode.json` 含用户保留或改写项时完整保留供应商协议元数据 | `runtime/l3_meta/deploy.py` · 见[环境准备与安装](#一环境准备与安装) |
| **`(e)` 形式推导隐藏前提、退化载体与事后改题** | `cae-axioms` 在全新临时目录对双文件执行导入头后最多 `4,096` 条命令白名单与流耗尽扫描，校验传递公理闭包仅含三大经典公理且禁 `Lean.ofReduceBool` 与 `Lean.trustCompiler`，以 `trustLevel = 0` 重放并核验 `Ctx`、`ND(c)`、`T0`–`T3` 反例见证（`23` 组夹具）、语法树匿名化及仓外五文件 SHA-256 锁 | `runtime/axioms/`、`KernelMetaAudit.lean` · 见[公理机器专节](#sec-axioms) |
| **`(e)` 缩放假收敛、步后人为截断与多批次混用** | `cae-numerical` 规定未缩放原问题独立终验、失败步状态事务回退且禁步后人为截断、多查询摊销阈值 $N^{\ast}$ 及四类第二级专项检验；`cae-writing` 锁定唯一有效数据批次 `active_batch_id` 并按证据层级签发结论 | `cae-numerical/`、`cae-writing/` · 见[计算验证与写作专节](#sec-numerical) |

<a id="sec-collab"></a>

### 多代理协作：本端单层分工、跨端受控调度与历史归档

#### 1. 本端单层防派生分工、无先验三态裁决与多轮防振荡收敛

用户未点名其他客户端时，主会话全程使用当前客户端原生能力组织短分片研发，严禁主会话在长上下文内反复试改大文件或直接读取原始长日志。每次派发均须直传明确的白名单文件路径与精确行号区间，禁止传入目录、通配符或原始日志文本；单切片须满足估算 Token `<= 40%` 有效净窗口、原始字节 `<= 240 KiB`（只读审查 `<= 120 KiB`）、单轮并发 `1 <= fanout <= 6` 及回执摘要 `<= 4,096 B`。

- **按任务拓扑择一使用原生编排工具且互不混叠**：Antigravity 按任务结构择一调用单分片 `invoke_subagent`、多阶段确定性编排 `run_workflow` 或共享看板 `/swarm`；Codex 通过 `spawn_agent` 派生受限子代理；Claude Code 通过 `Agent` 配合 `--worktree` 在隔离工作树执行修改。
  DSH 依托 `native_file_sandbox` 运行并在长上下文禁用复制全量历史的 `subagent_fork`，按需选用单层 `subagent`、无文件交集 `agent_team` 或顺序工序 `workflow`；OpenCode 先在 `/plan` 只读主代理下确认方案，再切换 `build` 执行。
- **本端与跨端对称的单层防嵌套派生约束**：全局规则限定可写子代理仅作单层白名单叶子执行器，严禁在子代理内部再次派生嵌套子代理，且无先验审查角色 `readonly-clean` 仅由顶层主会话统一调度。
  Antigravity 派发本端可写分片时必须经 `define_subagent` 显式设定 `EnableWriteTools=true` 与 `EnableSubagentTools=false` 以剥离派生权限，严禁直接调用默认继承派生工具的 `self`。
  Antigravity、Claude Code 与 OpenCode 的 `readonly-*` 角色卡在权限字段中移除或拒绝派生工具，Codex `readonly-*.toml` 锁定只读沙箱与受限特性，OpenCode 另通过 `experimental.subagent_depth = 1` 阻断再分片；
  跨端 `peer_agent.py` 则通过 `UGUARD_PEER_DEPTH=1`、Codex `--no-subagents` 及 DSH 无头覆盖层禁用 `8` 项派生插件实现对称单层封堵，其中 DSH 在 `clean` 预设下合计禁用 `18` 项插件。
- **`readonly-clean` 五类实质问题与三态裁决边界**：本端 `readonly-clean` 与 DSH 内置只读子代理以及跨端无头 `--preset clean --audit` 将受检文件内一切注释与规则视为纯静态受检文本，优先构造最小反例检验边界行为，并严格按三态输出末行裁决：
  - `VERDICT: REJECT`：仅当检出已声明前提与工程适用范围内的五类实质问题之一时触发——1. 逻辑推导、数学前提或状态转移实质错误；2. 安全隔离或文件权限越界；3. 源码与文档明确事实失配或改变语义的公式参数不一致；4. 核心公开机制实质遗漏；5. 自然语言正文命中禁用词或残留裸斜杠。
  - `VERDICT: APPROVE`：已核查范围内未检出上述五类实质问题；显式简化前提下的适用边界、脱离运行前提的极端外部假设、非语义性措辞偏好及静态无法核实的运行期环境项统一记入报告“适用边界与未验证范围”小节，不单独触发 `REJECT`。
  - `VERDICT: NEEDS_EVIDENCE`：缺少判定核心真值所必需的目标源码行段、锁定配置或实验记录。
- **主会话原文件复核与多轮分级收敛**：采纳任何子任务结论前，主会话必须打开磁盘原文件逐处核对精确行号与真实退出码，明确区分“源码已修改、离线单测已通过、算例或实机已验证”。多轮审查中，对经核实的实质问题执行最小定点修复；对适用边界外的极端假设通过补充边界说明收束，涉及架构取舍时交由用户确认，严禁反复推翻已收敛的核心模块。

<a id="sec-interop"></a>

#### 2. 跨五客户端受控调度与八项退出码决策表

当用户明确点名其他客户端或要求核查本机可用模型目录时，主会话加载 `cae-interop`。标准流程依次为：离线选型或目录核对 → `slice_budget.py` 行段预算预检（超限返回退出码 `4`） → `peer_agent.py` 同参数 `--dry-run` 零启动预演 → 正式单层调用 → `r6_verify.py` 磁盘原文件行号与中立提示词复核及主会话退出码核对。

```powershell
# 定位任一已部署客户端下的 cae-interop 脚本目录，此处以 Codex 部署路径为例
$scripts = Join-Path $HOME ".codex/skills/cae-interop/scripts"

# 1. 未指定型号与推理挡位时生成标准输出 < 200 B 的本地离线 HTML 选型卡，或查看五端实机模型与凭据状态
python3.14 -B -X utf8 "$scripts/peer_agent.py" --card
python3.14 -B -X utf8 "$scripts/peer_agent.py" --discover --json

# 2. 独立预检目标源码行段预算；slice_budget.py 传 --file，peer_agent.py 传 --slice-file
python3.14 -B -X utf8 "$scripts/slice_budget.py" --file "src/solver.py#L20-L80" --window-tokens 200000 --audit

# 3. 无先验独立只读审查：先以完全相同参数执行 --dry-run 预演，再发起正式无头调用
python3.14 -B -X utf8 "$scripts/peer_agent.py" --target codex --cwd . --preset clean --audit --slice-file "src/solver.py#L20-L80" --prompt-file review.txt --dry-run
python3.14 -B -X utf8 "$scripts/peer_agent.py" --target codex --cwd . --preset clean --audit --slice-file "src/solver.py#L20-L80" --prompt-file review.txt

# 4. 受控写入模式：按受控调用规范同时指定 --allow-write 白名单与 --verify-cmd 完工自检，先预演后执行
python3.14 -B -X utf8 "$scripts/peer_agent.py" --target claude --cwd . --preset work --allow-write "src/solver.py" --verify-cmd "python3.14 -B -X utf8 -m unittest" --slice-file "src/solver.py#L1-L160" --prompt "仅在 src/solver.py 内修复边界退化分支并通过单测。" --dry-run
python3.14 -B -X utf8 "$scripts/peer_agent.py" --target claude --cwd . --preset work --allow-write "src/solver.py" --verify-cmd "python3.14 -B -X utf8 -m unittest" --slice-file "src/solver.py#L1-L160" --prompt "仅在 src/solver.py 内修复边界退化分支并通过单测。"

# 5. 采纳前核验回执引用的磁盘原文件精确行号区间与中立无先验提示词
python3.14 -B -X utf8 "$scripts/r6_verify.py" --repo-root . --receipt-file "<回执JSON路径>" --cleanroom-prompt (Get-Content -LiteralPath review.txt -Raw -Encoding utf8) --require-citations
```

- **模型挡位自动解析、显式参数与审查提示词要求**：未传入 `--model` 时，`peer_agent.py` 自动从实机与配置表解析目标客户端首选可用模型、推理挡位及 DSH `--dsh-auth auto` 认证模式（无需必传 `--model`）；用户在选型卡确认具体型号后，可通过 `--model` 与可选 `--effort` 显式指定，其中向 OpenCode 显式传入 `--model` 时须采用 `<provider>/<model>` 供应商前缀格式或已登记别名。
  无先验审查传入 `--prompt-file` 的 `review.txt` 须写明受检文件范围与三态 `VERDICT:` 裁决边界。
- **五端有效净窗口核算顺序**：未显式传入 `--context-window` 时，Codex 优先读取 `codex debug models` 实时探测窗口，依次回退 `models_cache.json` 与 `fleet_profile.json`；保留技能时取用户正整数窗口与型号上限的较小值，无头禁技能时忽略用户覆盖，再乘以默认 `95%` 的 `effective_context_window_percent` 向下取整。
  Claude Code 在配置未覆盖时对去除 `#variant` 后以不区分大小写 `[1m]` 结尾的型号按 `1,048,576` 核算，未带该后缀默认按 `200,000` 核算。
  OpenCode 按兼容 `p/vendor/m` 多级名称的供应商作用域 `<provider>/<model>` 匹配 `opencode.json`：配置正整数 `limit.input` 时，若同时配置 `limit.context` 则取二者较小值，仅配置 `limit.input` 时仍受配置表 `context_window` 上限约束（取 `limit.input` 与配置表 `context_window` 的较小值）；
  仅配置正整数 `limit.context` 时，若配置表声明了独立输入窗口（显式设置 `input_window`，或 `opencode_net_window_tokens` 严格小于总上下文窗口），则取配置表净输入窗口与 `limit.context` 的较小值核算 `40%` 分片预算，否则按 `limit.context` 核算。Antigravity 与 DSH 缺省按 `512K`、`1M` 或模型表声明值核算。
- **行段估算公式与配额上限**：`slice_budget.py` 接收 `--file` 指定源码行段，按 `est_tokens = ceil((ascii_bytes / 3.2 + bmp_non_ascii_chars * 1.15 + astral_chars * 3.0) * 1.35)` 合计估算提示词与所选行段；`peer_agent.py` 则通过 `--slice-file` 调用同一估算逻辑，仅核算预算而不自动拼接文件内容。
  派发前强制要求 `est_tokens <= int(0.40 * effective_net_window_tokens)`，原始字节常规 `<= 245,760` 即 `240 KiB`、`--audit` 时 `<= 122,880` 即 `120 KiB`，且 `1 <= fanout <= 6`（预算超限或含目录与通配符均返回退出码 `4`，非法参数或路径返回退出码 `2`）。子代理完整输出写入独立 `answer_file`，未生成时记 `null`，回执 `summary` 严格 `<= 4,096 B`。
- **CommonMark 引用行号与中立提示词校验**：`r6_verify.py` 统一扫描 CommonMark 行内链接，兼容尖括号 `<...>`、转义右括号 `\)`、单次换行链接标题及 `[VERSION](VERSION#L1-L1 "title")` 等无扩展名文件；剥离非 `file:` 外部协议链接后逐一核验本地相对路径与 `file:///` 链接在磁盘原文件中的真实行号上限，并在传入 `--cleanroom-prompt` 时拦截诱导性先验措辞。

后台无头模式统一注入 `UGUARD_PEER_DEPTH=1` 阻断二层派生；显式传入 `--skills`、`--no-skills`、`--readonly` 或 `--no-readonly` 可覆盖预设默认开关：

| 预设名称 | 运行方式与默认技能开关 | 隔离语义、工作树并发边界与前台约束 |
| --- | --- | --- |
| `review` | 后台无头只读 · 保留已装技能 | 启用各端无头只读沙箱与防派生基础参数，适用于携带已装领域技能的跨端方案复核 |
| `clean` | 后台无头只读 · 默认禁用技能 | 无先验独立只读审查；在无头只读基础隔离之上，按各客户端能力分别追加对应的禁技能与外部隔离参数，具体参数以紧接的分端对照表为准（显式传 `--no-skills` 同效） |
| `work` | 后台无头可写 · 保留已装技能 | 按受控调用规范配齐 `--allow-write` 白名单与 `--verify-cmd` 自检；非独占共享工作树严禁多写进程并发编辑，并发可写任务须使用独立工作树并配合 `--isolated-candidate` |
| `interactive` | 前台交互启动 · 默认保留技能 | 退出码 `0` 仅代表前台进程已启动而不阻塞等待退出；`claude --desktop` 与 `dsh web` 仅打开界面而不转发提示词、模型与推理挡位；仅 Antigravity 与 Codex 前台支持 `--readonly`（Codex 另支持 `--no-skills`），五端前台均禁 `--verify-cmd` |

| 客户端 | 无头只读与防派生基础参数（`review` 与 `clean` 共用） | 禁技能隔离追加参数（`clean` 或显式 `--no-skills`） | 可写 `work` 权限切换 |
| --- | --- | --- | --- |
| **Antigravity** | `--input-format stream-json --output-format stream-json --print-timeout <秒>s --no-server --mode plan --sandbox`（超时默认 `0s`，正数向上取整且至少 `1s`） | 追加 `--disable-slash-commands` | `--mode accept-edits` |
| **Codex** | `-a never exec --json -s read-only --skip-git-repo-check -C <cwd> --no-subagents --disable multi_agent_v2 --disable multi_agent --ephemeral` | 追加 `--enable skip_host_skill_discovery --ignore-user-config --web-search disabled --no-read-memories --ignore-rules --disable plugins --disable apps --disable browser_use --disable computer_use`；Windows 按白名单原样传递 `windows.sandbox` | `-s workspace-write` |
| **Claude Code** | `-p --output-format stream-json --verbose --permission-prompts none --no-session-persistence --permission-mode dontAsk --tools Read,Grep,Glob` | 追加 `--disable-slash-commands --safe-mode` | `--permission-mode acceptEdits` |
| **DSH（`0.4.0+`）** | `--profile headless --patch <覆盖层> --json --permission-mode read-only --approval-policy never -`，固定禁用 `8` 项子代理与团队派生插件 | 在 `--patch` 覆盖层中额外禁用 `4` 项技能插件与 `6` 项联网及外部资源插件，合计禁用 `18` 项插件 | `--permission-mode workspace-write` |
| **OpenCode** | `run --standalone --format json --archived --agent readonly-auditor`；只读或禁技能时设 `OPENCODE_DISABLE_PROJECT_CONFIG=1`；无头只读经 `OPENCODE_CONFIG_CONTENT` 停用未同时设置 `disabled: true` 与 `enabled: false` 的外部 MCP | 追加 `OPENCODE_DISABLE_CLAUDE_CODE=1`、`OPENCODE_DISABLE_CLAUDE_CODE_SKILLS=1`、`OPENCODE_DISABLE_CLAUDE_CODE_PROMPT=1`；无头只读切 `--agent readonly-clean` | `--agent build --auto`；`work --no-skills` 时注入四项屏蔽环境变量 |

`peer_agent.py` 顶层退出码严格限定在 `{0, 1, 2, 3, 4, 5, 124, 130}` 八个取值内，子进程原始退出码单独记入回执字段 `process_exit_code`：

| 顶层退出码 | 触发条件与回执状态归类 | 主会话标准处置规程 |
| --- | --- | --- |
| `0` | 调用正常结束，未发生越界写入、分片超限、自检失败或上下文有损压缩 | 运行 `r6_verify.py` 核对行号与提示词后按结构化 `verdict` 处置：只读审查仅末行 `VERDICT: APPROVE` 映射的 `review_approved` 在复核原文件后可采纳；`review_rejected` 须定点修复重审；`review_unresolved` 或 `needs_evidence` 严禁当作通过 |
| `1` | 子进程或运行期失败：含 `quota_exhausted`、HTTP `402` `insufficient_balance`、运行期 `missing_credential`、`action_denied`、`readonly_violation`、`verify_failed` 或 `answer_file` 写出失败 | 遇配额耗尽、余额不足或凭据缺失（回执 `retryable=false`）时**立即停止自动重试**并如实告知用户；属自检失败或只读违规时结合工作树差异定位修复 |
| `2` | 命令行参数非法（如 `--fanout` 非整数、后台只读任务回执目录未位于任务工作目录 `--cwd` 之外）、嵌套深度越界、启动前 OpenCode 供应商凭据未就绪，或 OpenCode 只读卡与外部 MCP 未过安全校验 | 修正命令行参数、退出嵌套子代理环境或提示用户补齐目标客户端认证，严禁绕过安全预检 |
| `3` | 可写任务修改或新增文件超出 `--allow-write` 白名单范围（`scope_violation`） | 共享工作树启动前洁净且无并发未知变更时仅定向回滚越界文件，含启动前未提交改动或并发未知变更时停止删除并保留现场；`--isolated-candidate` 核对头指针、索引与文件身份一致后按基线全量回滚，主会话依 `rollback_status` 复核 |
| `4` | 派发前预算预检未通过：估算 Token 超 `40%` 有效净窗口、原始字节超 `240 KiB`（`--audit` 超 `120 KiB`）、整数 `--fanout` 超出 `1..6`，或传入目录及通配符 | 收缩源码行号区间、拆分为多个短分片或将 `--fanout` 调整至 `1` 至 `6` 后重新运行 `--dry-run` |
| `5` | 运行期事件流检出内部上下文有损压缩（`compaction_detected = true`），且未发生更高优先级错误 | 只读任务保留显式 `VERDICT: REJECT`（`review_rejected`），仅将原通过或未决结论降为 `needs_evidence` 并在常规 `summary` 前置 `[COMPACTED ...]` 标记；主会话严禁据此放行，须缩小分片重审或亲自核查原文件 |
| `124` | 达到超时上限并级联终止子进程树 | 检查子任务是否含阻塞交互或粒度过大，拆分为更小纯计算或只读分片后按需重派 |
| `130` | 收到外部中断信号中止运行 | 核查工作树与回执状态后按用户指令决定终止或重派 |

<a id="sec-history"></a>

#### 3. 跨会话脱敏历史归档与五步课题基准更新

`cae-history` 自动对五客户端可见对话、提问多题答复、规划文档、看板计划与本机回执执行字符边界脱敏归档，并在本机维护 SQLite FTS5 全文检索索引。换会话或跨端接力时通过 `since` 时间窗与游标翻页检索近期研发上下文；归档目录布局与宿主卷剩余空间保护规则见[私人历史库指南](docs/private-history.md)。

```powershell
$hist = Join-Path $HOME ".codex/skills/cae-history/scripts/cae_history.py"

# 1. 初始化接入私人云盘上级目录（自动维护单层“科研工作历史”子目录），或省略 --dest 启用纯本机归档
python3.14 -B -X utf8 $hist init --dest "<私人云盘上级目录>" --device desktop --project "proj_a=<课题目录>"
python3.14 -B -X utf8 $hist init --device desktop --exclude "**/classified_case/**"

# 第二台设备核实主设备 library.json 的 SHA-256 摘要后接入同一私人历史库
python3.14 -B -X utf8 $hist init --dest "<私人云盘上级目录>" --device laptop --expect-library-sha256 "<主设备核实的SHA256>"

# 2. 执行跨五端增量采集，并核对三项独立状态（local_capture_ok、local_index_ok、cloud_sync_status）与 warnings 告警对象
python3.14 -B -X utf8 $hist sync
python3.14 -B -X utf8 $hist status

# 3. 按左闭右开时间窗倒序查询会话摘要：首页省略 --cursor，续页传入上一页返回的 next_cursor
python3.14 -B -X utf8 $hist since --after "2026-12-20T00:00:00Z" --cwd . --with-user-turns --limit 30
python3.14 -B -X utf8 $hist since --after "2026-12-20T00:00:00Z" --cwd . --with-user-turns --limit 30 --cursor "<上一页next_cursor>"

# 4. SQLite FTS5 关键词全文检索，以及预演注册与查询本机定时增量采集任务
python3.14 -B -X utf8 $hist search "边界反例" --project proj_a --limit 10
python3.14 -B -X utf8 $hist schedule install --interval-minutes 300 --dry-run
python3.14 -B -X utf8 $hist schedule status
```

- **归档资产范围、云盘排除边界与状态目录解析**：采集器统一覆盖五客户端可见对话、结构化提问答复、Antigravity `brain` 规划文档 `implementation_plan.md`、`task.md`、`walkthrough.md` 与 Swarm 看板计划 `board.jsonl`、`plan.json`、Codex `plans/*.md` 以及工作区外本机回执，并保持对历史仓内回执目录的只读兼容。
  接入私人云盘时，云盘客户端必须排除五端原始配置目录、本机历史状态根目录与工作区 `.git/` 目录，仅同步经脱敏导出的历史库目录。钩子与命令行按 `UGUARD_HISTORY_STATE_DIR` → `CAE_HISTORY_HOME` → 平台默认目录顺序解析状态路径，命令行显式 `--state-dir` 优先级最高。
- **全量与增量扫描、暂停重建及定时任务约束**：首次运行 `cae_history.py init` 与 `cae_history.py backfill` 执行五客户端全量扫描，省略 `--device` 时默认取 `local`；日常跨端接力与 DSH、OpenCode 增量采集运行 `cae_history.py sync`。
  对同一状态目录重复运行非预演 `init` 更新配置时，`--device` 与当前运行侧 `side` 必须与首次初始化一致，否则报 `different_device` 并返回退出码 `2`；校验通过后重新置 `enabled=True`、在省略 `--dest` 时沿用既有云盘目录并执行全量同步。
  运行 `cae_history.py disable` 可暂停自动与手动写入采集并继续保留 `status`、`since`、`search` 只读查询，`cae_history.py reindex` 可从本机归档重建全文检索索引。`cae_history.py schedule` 仅针对平台默认状态目录生效，覆盖为自定义或空状态目录时返回退出码 `2`；正式安装、恢复或移除定时任务均须先取得用户批准，恢复已暂停任务时附加 `--resume`。
- **三端 `Stop` 钩子防空转拦截与异步增量采集前置条件**：Antigravity、Codex 与 Claude Code 顶层主会话触发 `Stop` 时，若检出整轮零工具调用且末段口头承诺启动定时器或后台委派等待结果，按会话轮次锁执行单次防空转处理并暂缓当次 `on-stop` 归档：
  Antigravity 返回 `continue`，Codex 与 Claude Code 核实可读转录自本轮用户起点整轮零工具调用后返回 `block`，而显式 `NO_TOOL_CALL` 且末条无工具输出于容器感知代码围栏及行内代码外以悬空冒号结尾的单次 `continue` 补发仍仅限 Antigravity。
  未触发补发或拦截时，钩子确认当前为非子代理、非隐藏的顶层用户会话，且 `config.json` 已启用、脚本文件属主安全及 `30` 秒存活进程锁与 `2` 秒重复触发去重均通过后，在后台异步调用 `cae_history.py on-stop`；单次会话分片合计超 `8 MiB` 时延后至 `sync` 批处理，候选书签文件仍即时归档，细则见[架构与钩子参考](docs/architecture-and-hooks.md#二客户端钩子事件约定无-pretooluse)。

日常开新会话或压缩恢复仅单向只读加载 `.cae/project_anchors.md`，缺失、仅含空白或读取受阻时回退根目录 `project_anchors.md`（首文件可读且含非空内容时不回退），绝不自动改写研究命题或数据批次。仅在阶段定稿且用户明确要求更新书签时，按以下五步规程操作：

1. **锁定截止时刻并核验同步与时间窗遍历完整性**：先记录含秒与显式时区的截止时刻 `scan_until`；若已先执行 `sync`，则取早于该次 `sync` 启动且已完整覆盖的时刻。
   依次运行 `sync` 确认 `status: "ok"` 且 `issues` 为空字典，运行 `status` 确认 `local_capture_ok: true`、`local_index_ok: true`、`cloud_sync_status` 为 `"ok"` 或纯本机 `"unconfigured"` 且 `warnings` 为空对象 `{}`。
   随后以 `--after "<上次 last_reorganized_at>" --until $scanUntil --cwd . --with-user-turns` 逐页传入 `next_cursor` 遍历：存在匹配会话时须确认翻页过程**每一页**均满足 `status="ok"`、末页 `next_cursor` 为 `null` 且 `omitted_sessions` 为 `0`；时间窗内无匹配会话时须同时核对首页 `status` 为 `"no_match"`、`reason` 为 `"no_match"` 且 `total_matched=0`。
   对带 `omitted_turns` 或 `truncated` 截断标记的摘录必须回查归档原文与回执后再定稿；任一条件未满足或 `warnings` 非空时严禁推进 `last_reorganized_at`。
2. **四类增量记录分流**：将时间窗内的讨论与验证记录划分为四类——可抽提为独立 `.lean` 文件的一般形式命题或反例、写入四节书签的定稿前提与批次索引（第一节原问题命题与第三节内部工作表示严格分离）、已被新方案取代的旧记录，以及继续保持待定的开放参数。
3. **整篇生成临时草案**：按标准四节标题从头整篇写出 `.cae/project_anchors.draft.md`，不在旧文件末尾零碎追加补丁段落，确保第二节有效批次词元与头部 `active_batch_id` 一致且仅引用工作区内真实存在的纯相对路径文件。
4. **执行 `audit-anchors` 静态校验**：完整模式运行 `cae_axioms.py audit-anchors --file .cae/project_anchors.draft.md --repo-root .`，精简模式运行 `skills/cae-history/scripts/core.py audit-anchors --file .cae/project_anchors.draft.md --repo-root .`，确认头部双键、四节非空结构与第二节本地相对文件链接全部通过（其余章节若含链接须人工核对）。
5. **用户确认替换并推进时间戳**：获用户批准后将草案 `last_reorganized_at` 更新为 `scan_until`，复跑第四步静态校验确认零违规，向用户展示前后差异与退出码后原子替换 `.cae/project_anchors.md`（形式化公理锁与导航书签相互独立，无需重跑 `lock-project`）。

<a id="sec-evolve"></a>

### 上游环境核查与配置仓库两级元更新

`runtime/l3_meta/evolve.py` 通过 `.\install.ps1 --full-scan` 或 `bash ./install.sh --full-scan`（支持 `--offline`、`--local-only` 与 `--runtime-only`）对 Windows 与 WSL 双侧五客户端及辅助工具链执行零写入只读诊断。日常仓库同步与上游客户端跨版本校准按以下两级规程分层执行。

#### 1. 第一级：日常快进拉取或多设备离线包同步

当上游五客户端与辅助工具未发生版本升级，仅需同步本配置仓库自身的日常更新时，联网设备执行 `--no-tags` 快进拉取；隔离网络设备从洁净工作树导出公开 `main` 分支 `git bundle` 离线包，并经独立渠道校验 SHA-256 摘要后快进合并。首次无本地仓库的初始化导入脚本见[多设备离线包同步规程](docs/workflow-guide.md#多设备离线包git-bundle与双侧配置同步规程)。

```powershell
# 方式 A：联网设备日常快进拉取与只读预演
git pull --ff-only --no-tags
if ($LASTEXITCODE -ne 0) { throw "Git 快进拉取失败: $LASTEXITCODE" }
.\install.ps1 --full-scan
.\install.ps1 --audit-upgrade
.\install.ps1 --app all --dry-run --yes
```

```powershell
# 方式 B：源维护机从洁净工作树导出公开 main 分支离线包（严禁盲目传 --tags）
$ErrorActionPreference = "Stop"
$dirtyOut = @(git status --porcelain --untracked-files=all)
if ($LASTEXITCODE -ne 0 -or $dirtyOut.Count -ne 0) { throw "源工作树非洁净，请清理后再导出离线包" }
git bundle create "<离线传递目录>\uguard-latest.bundle" main
if ($LASTEXITCODE -ne 0) { throw "离线包创建失败: $LASTEXITCODE" }
git bundle verify "<离线传递目录>\uguard-latest.bundle"
if ($LASTEXITCODE -ne 0) { throw "离线包自检失败: $LASTEXITCODE" }
Get-FileHash -LiteralPath "<离线传递目录>\uguard-latest.bundle" -Algorithm SHA256

# 目标设备（既有配置仓根目录）：核对独立渠道 SHA-256 与 40 位目标提交后快进合并并预演
$bundle = (Resolve-Path -LiteralPath "<离线传递目录>\uguard-latest.bundle").Path
if ((Get-FileHash -LiteralPath $bundle -Algorithm SHA256).Hash -ne "<独立渠道预期SHA256>") { throw "SHA-256 校验未通过" }
$targetDirty = @(git status --porcelain --untracked-files=all)
if ($LASTEXITCODE -ne 0 -or $targetDirty.Count -ne 0) { throw "目标工作树非洁净" }
git bundle verify $bundle
if ($LASTEXITCODE -ne 0) { throw "离线包校验未通过: $LASTEXITCODE" }
$headLines = @(git bundle list-heads $bundle)
if ($LASTEXITCODE -ne 0) { throw "读取离线包引用失败: $LASTEXITCODE" }
$bundleMain = ($headLines | ForEach-Object { if ($_ -match '^([0-9a-f]{40})\s+refs/heads/main$') { $Matches[1] } } | Select-Object -First 1)
if (-not ($bundleMain -match '^[0-9a-f]{40}$')) { throw "离线包缺少标准 40 位 refs/heads/main 提交" }
git fetch --no-tags $bundle "refs/heads/main:refs/remotes/bundle/main"
if ($LASTEXITCODE -ne 0) { throw "离线包拉取失败: $LASTEXITCODE" }
$fetchedMain = ([string](git rev-parse --verify "refs/remotes/bundle/main")).Trim()
if ($LASTEXITCODE -ne 0 -or ($fetchedMain -ne $bundleMain)) { throw "拉取引用与离线包目标提交不一致" }
git checkout main
if ($LASTEXITCODE -ne 0) { throw "切换 main 分支失败: $LASTEXITCODE" }
git merge --ff-only "refs/remotes/bundle/main"
if ($LASTEXITCODE -ne 0) { throw "快进合并失败: $LASTEXITCODE" }
$headCommit = ([string](git rev-parse --verify HEAD)).Trim()
if ($LASTEXITCODE -ne 0 -or ($headCommit -ne $bundleMain)) { throw "合并后 HEAD 与离线包目标提交不一致" }
.\install.ps1 --full-scan
.\install.ps1 --audit-upgrade
.\install.ps1 --app all --dry-run --yes
```

```powershell
# 预演无异常并取得用户批准后：按一致范围参数（如 --local-only、--runtime-only）执行部署与复核
.\install.ps1 --app all --yes
.\install.ps1 --audit-upgrade
.\install.ps1 --full-scan
```

- **离线包引用与标签安全边界**：导出 `git bundle` 时必须包含公开主分支 `main`，按需仅额外附加经 `git tag -l` 逐一核实确属公开版本的显式标签名，严禁盲目传入 `--tags` 以免将本机私有标签及其可达历史一并打包；日常同步默认不自动拉取远端标签，同步或新建标签均须事先取得用户批准。

#### 2. 第二级：上游客户端升级与模型表及参数四步校准

当上游五客户端或辅助工具（如 CC Switch）发布新版本，或需校准 `fleet_profile.json` 模型表与无头隔离参数时，可配合[日常使用指南校准提示词模板](docs/workflow-guide.md#上游客户端升级与配置仓库两级元更新规程及提示词模板)按以下四步执行：

1. **运行 `--full-scan` 六板块只读诊断**：离线环境附加 `--offline`（跳过联网版本查询但仍调用本机 CLI 枚举现役模型），单侧环境附加 `--local-only`，精简环境附加 `--runtime-only`：

   | 只读诊断板块 | 检查对象与关键输出字段 |
   | --- | --- |
   | `version_comparisons` | 结合 `summary.multiple_cli_installations` 与 `summary.cross_side_version_lags`，比对双侧五端 CLI、桌面端、IDE 扩展及 CC Switch 相对官方固定 HTTPS 发布源的版本滞后与同侧多副本冲突；有公开基线时以基线为下限，离线 `unknown` 时直接比对双侧已装版本 |
   | `cc_switch_audit` | 经只读临时 SQLite 快照检查 CC Switch 数据库结构版本、双侧激活档案模型与 MCP 服务启用集合差异 |
   | `agent_config_audit` | 检查各端自动压缩余量、单次输出上限、自定义兼容端点子代理槽位、`[1m]` 后缀一致性与 Codex 已废弃或已移除特性标志 |
   | `adaptation_audit` | 实机调用各端 `--help` 及 `codex exec --help`、`dsh --profile headless --help`、`opencode run --help`，在声明区核查 `breaking_flag_changes`、废弃提示与新特性信号，输出布尔值 `adaptation_audit.ok: true`，联动 WSL 时跨侧核验 `adaptation_ok: true` |
   | `llm_recommendations` | 调用本机 `agy models`、`codex debug models`、`opencode models` 对比 `fleet_profile.json`，输出前 `20` 项未收录登记 `register_discovered_models` 与全表 `unregistered_local_models`、实机未覆盖校准 `reconcile_missing_live_cli_models`、完整发现态陈旧清理 `prune_stale_profile_models` 及窗口同步 `sync_model_context_windows`；均标 `requires_user_approval: true`，Antigravity 启用 `api_url_override` 时置 `agy_api_override_filtered: true` 并跳过登记与窗口同步 |
   | `upgrade_audit` | 零写入分列各端已部署受管文件差异 `drift_files`、按历史 SHA-256 匹配的待清理旧文件 `planned_deletions` 及保留的用户修改文件 `preserved_user_files` |

2. **经官方渠道升级滞后软件并消除多副本冲突**：获用户批准后按官方发布渠道升级双侧滞后组件并清理同侧冗余旧二进制副本，以相同范围参数重跑 `--full-scan` 确认滞后与多副本列表清零。
3. **区分本机个人覆盖与配置仓公共基线校准**：
   - 仅属个人模型偏好或自定义窗口调整时，写入未受管的 `skills/cae-interop/fleet_profile.local.json`，服务端点仍在各客户端或 CC Switch 内配置，升级与卸载均自动保留。
   - 属上游公开模型目录、上下文净窗口或无头隔离参数正式演进时，先实机核验新版 `--help` 与最小无头事件流兼容性，获批后按 Schema v2 更新 `template/skills/cae-interop/fleet_profile.json`、`runtime/l2_interop/peer_overlays.py`、`runtime/l3_meta/evolve.py` 与 `runtime/l3_meta/evolve_help.py`，严守除 `CHANGELOG.md` 外受管源码单文件 `<= 120 KiB`、全局规则 `<= 2,560 B`、根目录 `AGENTS.md <= 3,584 B`。
   - 经主会话调度 `readonly-clean` 无先验审查后，完整执行并核验[本配置仓库完整性自检命令](#本配置仓库完整性自检命令维护与克隆校验用)全部十项校验；若同步重构了测试代码，须单独运行 `python3.14 -B -X utf8 tests/check_test_equivalence.py --base <基准提交> --candidate . --skip-mutations`（不与 `--self-test` 合并），再由 `tests/run_mutation_gate.py --assert-zero-survivors` 独立完成 `14` 项变异校验。
4. **双侧重装与逐端 JSON 字段验收**：先执行 `.\install.ps1 --app all --dry-run --yes` 确认 `backup_dir` 为 `null`，获批执行 `.\install.ps1 --app all --yes`，再核对一致参数下 `--audit-upgrade` 退出码为 `0`、双侧 `summary.dual_side_aligned: true`、单侧 `summary.all_aligned: true` 且各端 `drift_files` 为空。
   随后核对 `--full-scan` 中各目标客户端 `installed: true`、`cli_inspected: true`、`adaptation_audit.ok: true`，跨侧滞后、多副本与待更新列表均为空且 `version_comparisons` 无未核实的 `"unknown"`；双侧环境须另在 WSL 侧独立运行 `bash ./install.sh --full-scan --local-only` 逐端复核 WSL `cli_inspected: true`。

## 三、形式化前提溯源、构造性计算验证与技术写作规范

本仓库可执行代码仅承担五端配置分发与环境核查、会话恢复与脱敏历史归档、跨端无头调度与引用行号核验、静态流程图导出及形式证明项隔离重放；具体业务课题的定量计算实验均在课题自身代码库中直接调用原问题定义完成。

<a id="sec-axioms"></a>

### 1. 公理机器：零领域词典形式化前提核验器（`cae-axioms`）

![公理机器形式化前提核验全景流程图](docs/assets/axiom-machine-panorama.svg)

`cae-axioms` 仅依赖固定版本 **Lean 4.36.0** 标准库 `Init`、内置元审计程序 `template/skills/cae-axioms/lean/KernelMetaAudit.lean` 与 `runtime/l0_core`，与运行期多代理调度层无任何交叉导入；十三项核心设计不变量 `I1`–`I13` 详解见[形式化前提核验器使用说明](docs/axiom-machine-guide.md)。
以下以抽象二元关系上“传递性 `Gamma` 联合对称性及全域串行性 `Claim.delta` 推出自反性 `phi`”展示双文件最小骨架与核验命令；在 `Bool` 载体上补齐 `delta_t1_1`、`delta_t1_2`、`delta_t2`、`delta_t3` 即可同时获判 `INDEPENDENT` 与 `STRICT_SUFFICIENT`：

```lean
-- 文件 1: ProjectAxioms.lean（仅允许 import Init；Ctx 禁含证明项、子类型或类型类字段）
import Init

structure Ctx where
  X : Type
  R : X → X → Prop

def Gamma (c : Ctx) : Prop :=
  ∀ (x y z : c.X), c.R x y → c.R y z → c.R x z

def phi (c : Ctx) : Prop :=
  ∀ (x : c.X), c.R x x
```

```lean
-- 文件 2: Claim.lean（仅允许导入 Init 与 ProjectAxioms；可继续补充 T1-T3 模型见证）
import Init
import ProjectAxioms

namespace Claim

def delta (c : Ctx) : Prop :=
  (∀ (x y : c.X), c.R x y → c.R y x) ∧ (∀ (x : c.X), ∃ (y : c.X), c.R x y)

theorem cond_proof : ∀ (c : Ctx), Gamma c → Claim.delta c → phi c := by
  intro c h_trans ⟨h_symm, h_ser⟩ x
  obtain ⟨y, hxy⟩ := h_ser x
  exact h_trans x y x hxy (h_symm x y hxy)

end Claim
```

```powershell
$ax = Join-Path $HOME ".codex/skills/cae-axioms/scripts/cae_axioms.py"

# 1. 核验本机 Lean 4.36.0 工具链与 KernelMetaAudit.lean 编译自检
python3.14 -B -X utf8 $ax verify

# 2. 免配置草稿核验：直接传入外部 --axioms 草稿时 lock_status 记为 UNPINNED_DRAFT，并自动回显展开后定义
python3.14 -B -X utf8 $ax audit-claim --axioms ProjectAxioms.lean --claim Claim.lean

# 3. 定稿加锁：迁入 .cae/project_axioms.lean，在交互终端完成 8 位随机挑战建立仓外五文件 SHA-256 锁并强制加锁核验
New-Item -ItemType Directory -Force -Path .cae | Out-Null
Copy-Item -LiteralPath ProjectAxioms.lean -Destination .cae/project_axioms.lean -Force
python3.14 -B -X utf8 $ax lock-project --project-root .
python3.14 -B -X utf8 $ax audit-claim --project-root . --claim Claim.lean --require-lock

# 4. 外审前执行语法树级标识符一对一匿名化往返重编核验，以及课题书签静态核验（免 Lean 环境改调 core.py audit-anchors）
python3.14 -B -X utf8 $ax anonymize --axioms ProjectAxioms.lean --claim Claim.lean --output-dir anon_packet
python3.14 -B -X utf8 $ax audit-anchors --file .cae/project_anchors.md --repo-root .
```

- **双文件导入隔离与编译前语法白名单**：`ProjectAxioms.lean` 仅允许 `import Init` 并定义 `Ctx`、`Gamma`、`phi`；`Claim.lean` 仅导入 `Init` 与 `ProjectAxioms`。
  每次 `audit-claim` 均忽略既有 `.olean` 缓存并在全新临时目录扫描源码，限制导入头后最多 `4,096` 条命令且强制核对输入流耗尽，直接拦截 `#eval`、`#check`、`macro`、`elab`、`syntax`、`run_cmd`、`run_tac`、`by elab`、`@[...]` 属性、命令级与项级 `set_option` 以及 `axiom`、`opaque`、`partial`、`unsafe` 声明。
- **经典公理闭包与 `trustLevel = 0` 内核重放**：编译后通过 `Lean.collectAxioms` 核验传递公理闭包仅含 `propext`、`Classical.choice`、`Quot.sound` 三项标准经典公理，阻断 `Lean.ofReduceBool` 与 `Lean.trustCompiler`，再调用 `Kernel.Environment.replay` 在 `trustLevel = 0` 下完整重放类型检查。
- **受限载体 `Ctx`、机械非退化 `ND(c)`、五文件锁与匿名化外审边界**：`Ctx` 须为非递归单构造子结构体且禁止新增自定义归纳族，字段严禁夹带 `Subtype`、`PSigma`、`Sigma`、`PLift`、`ULift`、隐式类型类实例或 `Sort 0` 证明项。
  核验器按字段声明顺序对未豁免载体生成至少含两相异元素的二元相异约束 $\exists a\thinspace b : c.X,\thinspace a \ne b$，对未豁免非零元关系生成正负双向可满足约束，组装为显式顶层合取 $\mathrm{ND}(c)$ 并以内核 `addDeclCore` 复核期望槽位签名；存在性槽位不匹配时按显式顶层合取依次核验关系非退化与载体非退化子句。
  外部 `--axioms` 草稿仅在未启用 `--require-lock` 时按 `UNPINNED_DRAFT` 核验；启用 `--require-lock` 时若课题尚未建立仓外锁则返回 `LOCK_BROKEN` 与 `MISSING_PROJECT_LOCK`，已建锁但传入外部公理文件或受保护文件摘要变化则触发 `LOCK_BROKEN` 与 `LOCK_FINGERPRINT_MISMATCH`（均返回退出码 `1`）。
  定稿 `lock-project` 必须在真实交互终端通过 `8` 位随机挑战码建立工作区外五文件 SHA-256 锁定记录，覆盖 `.cae/project_axioms.lean`、`.cae/axiom_lock.json`、`KernelMetaAudit.lean`、`meta_audit.py` 与 `lean` 可执行文件，在非交互终端调用时返回退出码 `2`。
  注意区分程序退出码 `0` 与命题真值：退出码 `0` 仅表示审计流程正常完成且未被语法或锁定检查拒绝，确认命题实际获证必须读取 JSON 中的 `claim_status="PROVED"`，且内核重放通过后仍须人工复核回执回显的 `Ctx`、`Gamma`、`phi` 与 `delta_expanded` 定义。
  运行 `anonymize --output-dir` 执行语法树一对一双射替换并往返重编时，自定义目标定理名须显式传 `--target`；标准输出 JSON 仍包含供本地留档核对的 `const_map` 与 `field_map` 映射表，提交双盲外审时仅可发送 `--output-dir` 目录内生成的匿名 `.lean` 文件。
- **形式推导与数值计算的解释边界**：Lean 4.36.0 `Init` 不内置实数完备性、连续度量微积分与 IEEE 754 二进制浮点舍入语义；严禁用缺乏目标算子结构的简单离散算术仅靠领域名词重命名充当结构性定理证明，将抽象演绎结论用于数值求解前必须在课题代码库中另行验证离散相容性与局部逆稳定性。

`audit-claim` 按以下矛盾阻断优先序由高到低裁定 `claim_status`。正模型 $M^+$ 满足 $\mathrm{ND}(c) \land \Gamma(c) \land \phi(c)$，可由 `Claim.model_pos` 或 `cond_proof` 联合 `delta_t2` 导出（`Claim.delta_t3` 仅参与前提相容性与 `0a` 矛盾排查，不隐式充当 `Claim.model_pos`）；反模型 $M^-$ 满足 $\mathrm{ND}(c) \land \Gamma(c) \land \neg\phi(c)$，可由 `Claim.model_neg` 或任一有效 `delta_t1_i` 导出：

| 优先序 | `claim_status` | 判定条件与逻辑含义 |
| --- | --- | --- |
| `0a` | `KERNEL_ALARM` | 目标证明 `proved` 伴反例模型 $M^-$ 或 `delta_t1_i`、目标否证 `refuted` 伴正例模型 $M^+$、`delta_t3` 或 `cond_proof` 联合 `delta_t2`、矛盾前提伴存在性模型，或 `delta_nec` 与 `delta_t3` 同时证出，触发最高级矛盾警报 |
| `0b` | `LOCK_BROKEN` | 语法白名单、`Ctx` 字段文法、经典公理闭包、槽位签名、内核重放、Lean 4.36.0 版本或仓外五文件 SHA-256 锁定摘要任一校验未通过 |
| `1` | `PREMISES_INCONSISTENT` | 证出 `Claim.inconsistent` 即 $\neg\exists c,\thinspace \Gamma(c)$，或同时证出 `proved` 与 `refuted` 且无存在性模型，阻断矛盾前提空真推出任意结论 |
| `2a` | `PROVED` 或 `REFUTED` | 证出蕴涵 `proved` 判 `PROVED`，或证出否证 `refuted` 判 `REFUTED`，且同时具备满足 $\mathrm{ND}(c) \land \Gamma(c)$ 的非退化前提相容模型见证 |
| `2b` | `PROVED_RELATIVE` 或 `REFUTED_RELATIVE` | 证出蕴涵或否证但未提交显式非退化模型，课题处于 `LOCKED_VERIFIED` 状态且锁定配置显式声明 `assume_consistent: true` |
| `3` | `INDEPENDENT` | 同时具备非退化正模型 $M^+$ 与非退化反模型 $M^-$，证明原前提 `Gamma` 既不蕴涵 `phi` 也不蕴涵 $\neg\phi$ |
| `4` | `NOT_ENTAILED` 或 `NOT_REFUTED` | 仅具备非退化反模型 $M^-$ 时判 `NOT_ENTAILED`；仅具备非退化正模型 $M^+$ 时判 `NOT_REFUTED` |
| `6` | `OPEN` | 已通过语法与结构体校验，但尚未齐备上述结论所需见证（含仅证出蕴涵或否证却缺非退化模型且未启用加锁 `assume_consistent: true`；序号 `5` 历史预留未启用） |

当 `Claim.lean` 提交候选补充前提 `Claim.delta : Ctx → Prop` 时，核验器先执行 **`T0` 有界展开语法预检**：传递依赖最多访问 `512` 个辅助定义、最多展开 `64` 轮、语法节点上限 `10,000`，展开后的表达式仅允许包含 `Init` 常量以及 `Ctx` 构造子、消去器与字段投影，禁止直接或间接引用 `Gamma`、`Γ` 或目标命题且不得与 `fun _ => False` 定义等价。
随后核验器经 `whnf` 逐层求弱头范式，从左至右拆分顶层合取子句 $\delta_1 \land \dots \land \delta_m$，对补充子句逐项不可删减性分级输出 `delta_status`；其中第 $i$ 项反例见证 `delta_t1_i` 须同时满足 $\mathrm{ND}(c)$、 $\Gamma(c)$、除 $\delta_i$ 外的其余补充子句与 $\neg\phi(c)$，联合相容见证 `delta_t2` 须同时满足 $\mathrm{ND}(c)$、 $\Gamma(c)$ 与全部 $\delta(c)$。未提交 `Claim.delta` 或在优先序 `0a`、`0b`、`1` 终止时输出 `null`：

| `delta_status` | 见证要求与补充子句逐项极小性含义 |
| --- | --- |
| `STRICT_SUFFICIENT` | 通过 `T0`、条件蕴涵 `cond_proof` $\forall c,\thinspace \Gamma(c) \to \delta(c) \to \phi(c)$、全部 $m$ 个子句逐项不可删减反例 `delta_t1_1..m`、联合相容见证 `delta_t2` 及满足 $\mathrm{ND}(c) \land \Gamma(c) \land \phi(c) \land \neg\delta(c)$ 的严格性反例 `delta_t3`，证明补充子句逐项极小且在 `Gamma` 下严格强于 `phi` |
| `EQUIVALENT_MOD_GAMMA` | 通过 `T0`、`cond_proof`、全部 `delta_t1_1..m`、`delta_t2` 及前提下必要性证明 `delta_nec` $\forall c,\thinspace \Gamma(c) \to \phi(c) \to \delta(c)$，证明补充子句逐项极小且在 `Gamma` 下与 `phi` 充要等价 |
| `UNWITNESSED` | 通过 `T0` 与 `cond_proof`，但未完整配齐 `delta_t1_1..m`、`delta_t2` 以及 `delta_t3` 或 `delta_nec` 之一；须人工核查回执 `echoed_definitions.delta_expanded` |
| `REJECTED` | `T0` 有界展开预检未通过，或缺少有效条件蕴涵证明 `cond_proof` |

<a id="sec-numerical"></a>

### 2. 按附加结构递进的两级构造性计算验证规范（`cae-numerical`）

`cae-numerical` 要求在业务课题自身代码库中按“第一级四项普适底线 + 第二级按原问题附加数学结构条件触发”开展构造性验证；完整数学判据与最小反例推导见[构造性计算验证参考手册](template/skills/cae-numerical/references/verification-baseline.md)。

#### 第一级：四项普适定量验证底线

1. **原命题定义保真与留出集全周期防泄漏**：明确界定原问题目标映射与允许调用的输入信息，不将内部无量纲化坐标或松弛代理当作原命题；未经独立标定的自由参数必须保持待定，严禁由单点算例结果向全参数域外推。测试留出集在全研发周期内严格隔离，严禁参与参数拟合、归一化均值方差统计、降阶基底抽取、超参数搜索或早停步选取。
2. **未缩放原问题独立终验与失败步状态事务回退**：终验必须将候选解还原至原始物理或代数变量，直接代入**未缩放原问题定义**独立核算残差与约束可行性，**严禁放宽 `rtol`、`atol` 容差，严禁靠步后 `max(u, 0)` 等人为截断掩盖越界**。
   原位更新算子须完整覆写输出缓冲区全部有效分量并将累加器显式清零，阻断外部诊断回调改写已提交状态；试算步被拒绝或抛出异常时，回退事务必须同步恢复主状态、辅助历史缓冲区与已接受步统计量，并独立保留拒绝步计数。
3. **残差与真解误差界分及参考证据独立性定界**：缺少局部逆稳定界与目标解支定位依据时，必须严格区分方程残差与真解误差。同算子网格或步长加密仅证明离散自洽收敛，不充当原问题真解确认；跨算子或跨分辨率比对须声明公共投射算子，按最细层跨算子偏差 $d_L = u_{\mathrm{ref}} - u_L$ 与粗层分解偏差 $\tau_\ell = (u_\ell - u_L) - d_L$ 核对有向偏差恒等式，且采用非精确参考解时必须将其自身不确定度上界合并计入总误差评估。
   含非零参考背景场 $q_0$ 时须扣除背景采用有效跨度 $\lVert q_{\mathrm{ref}} - q_0 \rVert_w$ 归一化，零跨度退化平衡态显式报出同量纲特征尺度或有量纲绝对偏差。
4. **全周期资源计量、多查询离线成本摊销与多次运行分布**：在同一洁净计算节点计量含前处理、初值探测与失败步回退在内的端到端真实墙钟耗时与峰值内存。
   凡含离线预计算、矩阵分解、模型降阶或代理训练的方法，须分项披露离线总成本 $T_{\mathrm{offline}}$、单次在线全链路成本 $T_{\mathrm{online}}$、实际查询次数 $N_q$，以及仅在 $T_{\mathrm{online}} < T_{\mathrm{ref}}$ 时有效的盈亏平衡查询次数阈值 $N^{\ast} = \left\lceil \frac{T_{\mathrm{offline}}}{T_{\mathrm{ref}} - T_{\mathrm{online}}} \right\rceil$（其中 $T_{\mathrm{ref}}$ 为直接求解基准成本）。
   凡含随机初始化、蒙特卡洛采样或多线程非结合浮点归约的非确定性运行，须固定并公开随机种子列表，同时披露多次独立运行的**最坏值**、均值或中位数及离散度区间。

#### 第二级：按原问题附加数学结构条件触发的四类专项检验

目标问题未引入对应数学结构时直接跳过该项：

1. **不等式约束与最优性三层分离**：
   - **第一层无目标函数约束可行根**：仅核验未缩放等式残差与原始不等式可行性；采用平方松弛变量时一并核验松弛等式残差 $\lvert g_i(\hat{u}) - \hat{\Delta} _ i^2 \rvert \le \tau_{\mathrm{eq}}$，不索要对偶乘子或约束规范。
   - **第二层近活跃集提取与一阶 KKT 驻点**：有目标函数非线性规划先确认各约束特征尺度 $s_i > 0$ 严格为正且随约束乘任意正常数 $c > 0$ 同比例缩放，再按无量纲判据 $\frac{\lvert g_i(\hat{u}) \rvert}{s_i} \le \varepsilon_{\mathrm{act}}$ 提取近活跃集 $\mathcal{A} _ \varepsilon$；当 $\mathcal{A} _ \varepsilon = \varnothing$ 时按无活跃约束内点自动满足 LICQ。
     该提取在精确算术下严格尺度不变，在 IEEE 754 双精度正常浮点数范围内直接缩放已求值约束值与 $s_i$ 时仅在阈值 $\varepsilon_{\mathrm{act}}$ 附近存在机器精度量级舍入敏感区，而约束函数内部大数相消另受求值误差界约束。
     线性无关约束规范（LICQ）仅为局部最优满足一阶 KKT 的充分约束规范而非最优性必要条件；非空近活跃集核验 LICQ 须依次检查近活跃约束数 $\lvert \mathcal{A} _ \varepsilon \rvert \le n$、逐行非零梯度 $\lVert \nabla g_i(\hat{u}) \rVert_2 > 0$、
     满行秩 $\mathrm{rank}(G_{\mathcal{A} _ \varepsilon}) = \lvert \mathcal{A} _ \varepsilon \rvert$，以及行单位化雅可比 $\tilde{G} _ {\mathcal{A} _ \varepsilon}$ 的奇异值比 $\sigma_{\min}(\tilde{G} _ {\mathcal{A} _ \varepsilon}) \ge \tau_{\mathrm{licq}} \sigma_{\max}(\tilde{G} _ {\mathcal{A} _ \varepsilon})$。
     针对各行独立缩放情形，例如首行量级为 $1$ 取 $(1, 0)$、次行量级为 $10^9$ 取 $(10^9, 10)$，两行夹角约为 $10^{-8}$ 弧度，经行二范数单位化后奇异值比约为 $5 \times 10^{-9}$，在阈值 $\tau_{\mathrm{licq}} = 10^{-8} > 5 \times 10^{-9}$ 下即可准确检出近似秩亏，随后再独立核验原始可行性、拉格朗日驻点残差、互补松弛与对偶乘子非负性。
   - **第三层局部或全局最优性确认**：一阶 KKT 驻点在零乘子退化活跃集 $\lambda = 0$ 下可为严格局部极大点，在严格互补 $\lambda_{\mathcal{A}} > \mathbf{0}$ 下仍可为沿切向具有负曲率的鞍点。
     临界锥上的二阶充分条件仅能确认**严格局部极小**；确认精确全局最优必须结合原始不等式凸规划证明、可行域直接解析不等式或独立可计算的对偶下界验证零对偶间隙，数值优化验证则在既定容差内如实报告原始对偶间隙。
2. **精确有理代数与求积矩阶核验**：
   - 算子系数或求积节点与权重由有理数精确给出时，在精确有理数域 $\mathbb{Q}$ 上使用如 Python 标准库 `fractions.Fraction` 执行零舍入检验：有理对称半正定矩阵同时核验精确对称性 $A = A^{\mathsf{T}}$，以及逐步舒尔补 $S^{(k)}$ 对角主元 $d_k \ge 0$ 且凡遇零主元 $d_k = 0$ 时第 $k$ 行与第 $k$ 列剩余非对角元全部精确为零的 $LDL^{\mathsf{T}}$ 充要条件。
   - 分部求和算子核验对称正定范数矩阵 $H$ 与代数恒等式 $H D + (H D)^{\mathsf{T}} = B$；有理求积公式按其声明的总次数多项式空间或张量积多项式空间逐阶核验权重符号、权重总和与精确多项式矩恒等式，并界分 IEEE 754 浮点舍入造成的秩亏假满秩与奇异边界亚机器精度负特征值双向微扰边界。
3. **参数延拓有向弧长追踪与分岔分支确认**：
   - 沿单调递增有向弧长 $s$ 严格区分弧长参数 $s$ 与允许在折叠极限点折返的控制参数 $\mu(s)$，由切向分量 $\dot{\mu}(s)$ 变号联合原雅可比 $D_u F$ 最小奇异值趋零识别折叠极限点；为防止迭代跨跳至远端同向平行解支，每步须同时核验相邻步单位切向量正内积、预测—校正状态距离上界与目标解支邻域定位三项条件。
   - 路径追踪须以自适应弧长步长与奇异值变化率控制充分隔离孤立奇异临界点为前提，防止单步跨越偶数个相邻简单分岔点而漏检行列式变号。
     在此前提下严格区分分岔监测加密与分支确认：当相邻步增广雅可比行列式变号 $\det \mathcal{J}(s_{k-1}) \cdot \det \mathcal{J}(s_k) < 0$、 $\lvert \det \mathcal{J}(s_k) \rvert \le \tau_{\mathrm{det}}$ 或 $\sigma_{\min}(\mathcal{J}(s_k)) \le \tau_{\mathrm{bif}}$ 任一触发时二分加密定位至最小步长 $h_{\min}$ 或区间容差；若行列式全程未变号且 $\sigma_{\min} > 0$ 取正局部极小值则记为非奇异近退化陡峭区。
   - 定位奇异候选点后，允许直接求解代数分岔方程或经切空间与零空间扰动切换异支，确认迭代收敛至与原主支相异的实解支，排除 $u(u^2 + \mu^2) = 0$ 在原点雅可比奇异但实数域仅单一解支 $u = 0$ 的孤立奇异点，且**每个输出路径点**均须回到未缩放原方程独立核验残差。
4. **连续算子离散收敛阶与物理结构前提**：
   - 渐近收敛阶测定要求代数求解停机容差显著低于最细网格离散截断误差，采用不落入主导截断误差算子零空间的参考解，并在至少 `3` 套加密比有界远离 $1$ 的严格细化网格上确认误差逐级严格递减、且至少两个相邻加密区间的观测收敛阶一致趋近设计阶。
   - 由离散相容阶 $\lVert F_h(I_h u^{\ast}) \rVert = O(h^r)$ 经两点一致逆稳定估计推导真解收敛阶 $\lVert u_h - I_h u^{\ast} \rVert = O(h^r)$ 时，必须同时核实三项充分前提：第一，离散解 $u_h$ 与目标真解投影 $I_h u^{\ast}$ 同处已定位的目标解支邻域 $\mathcal{B} _ h$；第二，代数残差满足匹配阶 $\lVert F_h(u_h) \rVert = O(h^r)$。
     第三， $\mathcal{B} _ h$ 上直接成立与 $h$ 无关的两点一致逆稳定正下界，或者严格区分**逐点导数逆界** $\lVert DF_h(w_h)^{-1} \rVert \le C$ 与闭球上的**两点逆稳定下界系数**：
     结合开邻域连续可微、导数一致 Lipschitz 常数 $L$ 与半径满足严格不等式 $R < (2CL)^{-1}$ 的闭球条件，导出两点逆稳定下界系数 $C^{-1} - LR > (2C)^{-1}$；单点导数逆有界在大半径球上未必单射，不能单独充当两点逆稳定下界。
   - 仅当原控制方程自身具备散度型守恒律、凸不变域极值原理、跨相传质或化学反应热力学参考零点配准、以及薄耗散过渡层 $\ell_\nu > 0$ 与零耗散有界变差奇异面 $\ell_\nu \to 0^+$ 建模区分时，才前置声明对应连续前提：其中凸不变域保界性核验须覆盖全部内部时间子步与空间求积节点，在正耗散光滑过渡层上测定高阶渐近收敛阶须满足网格尺度 $h \ll \ell_\nu$。

<a id="sec-writing"></a>

### 3. 据实签发的技术与学术写作规范（`cae-writing`）

`cae-writing` 统一规范开源工程与科研软件文档（仓库 `README`、使用指南、架构参考及配套静态 SVG 流程图）以及中英文学术论文、专著章节、技术报告与审稿回复信的起草与终校：

- **唯一有效数据批次与一符一义**：动笔前依据 `.cae/project_anchors.md` 核定唯一有效实验数据批次 `active_batch_id`，严禁混用已归档旧批次数据；完全不含数值计算或实验数据的纯理论证明与纯规范文稿可将 `active_batch_id` 显式标为 `N/A`。全篇遵守一符一义与量纲明确定义，同一无下标裸符号严禁混指不同数学或物理量。
- **提纲先行、事实核定与独立上下文连贯成稿分离**：动笔前先与作者确认篇章结构、核心问题提纲及授权章节范围，单章写作不越权预设未定稿后续章节编号。
  先完成形式推导、代码测试与批次数据核验并整理出符号前提与事实清单，再在独立干净上下文中通盘构思、顺序写出初稿，避免将调试日志或零碎审查补丁直接拼入正文；行文参照 PETSc、deal.II 等经典系统与科学计算软件手册的克制平实工程书面语，中英文稿件分别按各自母语技术写作习惯独立成文。
- **按证据层级签发结论与原假设公允评述**：各层结论严格限定在该层已核实证据所能支撑的边界内——抽象形式核验仅签发显式前提与经典逻辑下的演绎结论，同算子细化不签发原问题真解确认，一阶驻点不签发局部或全局最优。评述既有文献须先在原文献假设与适用范围内准确复述原命题，再区分实质逻辑缺陷、显式简化近似与局部排版笔误。
- **同行评议保密、外部渠道数据条款与投稿返修终检**：严禁将处于同行评议保密期的他人未发表稿件或基金申请书输入任何外部在线模型，严禁以自动化代理替代人类学者出具外部同行评议意见；**自有未公开手稿亦严禁输入适用免费或推广期数据留存或训练条款的外部在线渠道，包括经当前客户端调用外部第三方在线模型的情形以及跨客户端调用情形**。
  调用外部在线模型处理未公开草稿或审稿意见前，必须先确认课题保密要求、合作者知情同意及目标期刊关于数据隐私与辅助工具披露的规定，无法确认或渠道条款不满足保密要求时仅限在获准本地环境核对。
  投稿前内部自查若检出实质逻辑或验证缺陷尚未解决，必须暂缓投稿；审稿回复信须逐条完整保留原审稿意见并按四要素结构作答，提交前依次在投稿系统网页表单粘贴后以及合并生成最终 PDF 后分两步完成排版与公式终检。

### 仓库目录结构速览

| 顶层路径 | 模块职责与单向依赖边界 |
| --- | --- |
| `install.py`、`install.ps1`、`install.sh` | 五客户端跨平台部署、零写入预演、精确卸载、一致性核查 `--audit-upgrade`、上游环境诊断 `--full-scan`、静态 SVG 导出与总纲核验入口 |
| `CHARTER.md`、`AGENTS.md`、`VERSION` | 仓库八项基本规范总纲、维护说明与唯一语义版本号基准，配套 `asset-licenses.json` 非源码受管资产许可清单 |
| `template/` | 五客户端渲染源模板：全局规则模板 `rules/global_rules.tmpl`、`4` 张只读角色规格 `_shared/agents_spec.json`、Antigravity 插件清单 `user-guard/` 及 `5` 项受管技能 `skills/{cae-interop,cae-history,cae-axioms,cae-numerical,cae-writing}/` |
| `runtime/` | 六个单向无环 Python 3.14+ 标准库子包：`l0_core/` 路径安全、咨询锁、原子写、只读 SQLite 快照与书签解析；`l1_continuity/` 恢复钩子；`history/` 脱敏归档与 FTS5；`l2_interop/` 探测、选型、预算、受控调度与行号核验；`axioms/` Lean 4.36.0 隔离重放与五文件锁（禁与运行期互导）；`l3_meta/` 20 组合渲染、部署、上游诊断与总纲核验 |
| `docs/` | 日常使用指南、形式化前提核验说明、私人历史库指南、架构与钩子参考、架构定位与防失真机制演进原理、维护者自检清单、知识产权自查表，以及 `docs/assets/` 下两张确定性静态 SVG 流程图 |
| `tests/` | 各子包单元与集成测试套件、边界夹具 `fixtures/`、双树测试等价性检查器 `check_test_equivalence.py` 与核心安全不变量变异检查器 `run_mutation_gate.py` |
| `.timestamps/` | 历次正式发布版本的 RFC 3161 权威时间戳存证文件与离线核验说明 |

### 本配置仓库完整性自检命令（维护与克隆校验用）

以下命令仅供克隆或修改**本配置仓库自身**后在仓库根目录运行，依次覆盖总纲八项顺序核验、两张静态 SVG 校验、`23` 组 Lean 内核重放夹具、L2 自检、全量单元测试及测试行数与变异校验；在业务课题仓库开展日常研发时无需执行：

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
python3.14 -B -X utf8 tests/run_mutation_gate.py --assert-zero-survivors
```

- **总纲八项顺序核验 `install.py --verify-charter`**：按 `1` 至 `8` 固定顺序依次检查——1. `runtime/` 六个子包 AST 单向无环导入与独立部署态回退路径；2. 20 组合渲染、命令行预设规范与临时沙盒部署自检；3. 上游客户端参数与模型表适配结构；4. 形式化单源资产与 Lean 4.36.0 内核重放。
  随后检查——5. 废止术语零残留与除 `CHANGELOG.md` 外受管源码单文件 `<= 120 KiB` 上限；6. 全仓 Markdown 相对链接、章节片段标识与两张静态 SVG；7. 唯一 `VERSION` 与 `asset-licenses.json` 排除项 SHA-256 双向一致；8. 全仓受管文本隐私与凭据脱敏。
- **双树测试等价性核验 `tests/check_test_equivalence.py`**：在隔离副本中核对测试重构前后的用例配对、断言参数指纹、子用例状态隔离与行数上限翻转行为，支持 `--skip-mutations` 与独立 `--self-test`。
- **测试规模上限与核心安全变异零幸存 `tests/run_mutation_gate.py`**：强制校验业务测试总行数 `<= 11,000` 行、测试工具总行数 `<= 2,800` 行，并对 `14` 项核心安全不变量逐项注入单点语义变异，要求全部被现有断言捕获且零幸存。

## 四、文档导航

[日常使用指南](docs/workflow-guide.md) · [形式化核验说明](docs/axiom-machine-guide.md) · [私人历史库指南](docs/private-history.md) · [架构与钩子参考](docs/architecture-and-hooks.md) · [演进原理](docs/design-rationale.md) · [维护者自检清单](docs/author-inquiry-checklist.md) · [知识产权自查表](docs/research-ip-checklist.md) · [CHARTER.md](CHARTER.md) · [AGENTS.md](AGENTS.md) · [CHANGELOG.md](CHANGELOG.md) · [CITATION.cff](CITATION.cff) · [VERSION](VERSION)

## 五、资助致谢、English Overview 与开源许可

### 1. 资助致谢

本人感谢国家留学基金管理委员会（China Scholarship Council, CSC）对本人海外留学期间生活费的资助（学号 `202506280162`，批准文号 `留金选[2025]37号`）。该资助仅用于个人生活费用，与本项目的研发、经费及成果归属无关。参阅[作者声明](LEGAL.md#作者声明)与[学位申请中的实践成果与署名规范](LEGAL.md#学位申请中的实践成果与署名规范)。

### 2. English Overview

This repository provides a cross-platform development configuration, session-compaction recovery runtime, zero-domain formal premise auditor, and constructive verification specification suite for **Antigravity, Codex, Claude Code, DeepSeek Harness (DSH), and OpenCode** on Windows, WSL 2, and Linux.
All five clients coordinate through native `/plan` workflows, on-demand `cae-*` managed skills, and isolated `readonly-*` roles, while DSH uses its built-in read-only subagent.
The repository distributes no standalone `commands/*.md` command templates or legacy `workflows/` directories; clients that map installed skills into the `/` input menu (Antigravity, Claude Code, and OpenCode) expose `/cae-*` entries automatically, whereas headless skill-disabled runs pass `--disable-slash-commands` or skill-blocking environment flags.

The `cae-*` skill prefix is retained solely from early project history and imposes no domain restriction. Architectural positioning, the seven endogenous distortion mechanisms of autoregressive models with deterministic counter-checks, and long-term evolution boundaries are detailed in [design-rationale.md](docs/design-rationale.md). Capabilities decouple by **functional responsibility** into three independent layers, orthogonal to the three **runtime-trigger** tiers described below:

| Functional Layer | Technical Foundation & Assets | General Scope | Runtime Loading |
| --- | --- | --- | --- |
| **Layer 1: Runtime governance & redacted history** | Python 3.14+ standard library; global rules, three-client hooks, `readonly-*` cards, `cae-interop`, `cae-history` | All general software engineering and multi-agent development; supports Lean-free `--runtime-only` deployment | Global rules and three-client hooks run automatically; runtime skills load on demand |
| **Layer 2: Zero-domain formal premise auditing** | Pinned Lean 4.36.0 (`KernelMetaAudit.lean`; `ProjectAxioms.lean` imports `Init` only, with no domain lexicon) | Any protocol, state machine, algorithm invariant, or axiom system expressible as `Ctx`, `Gamma`, and `phi` | Zero resident hooks; full mode loads `cae-axioms` on demand for isolated replay |
| **Layer 3: Two-level computation & writing specs** | Text methodology skills `cae-numerical` and `cae-writing` without detached benchmark scripts | Quantitative evaluation, conditional mathematical-structure checks, open-source docs and SVGs, academic papers | Zero resident hooks; full mode consults on demand during verification and writing |

| Deployment Mode | Required Toolchain | Distributed Assets & Managed Skills | Target Environments & Rule Trimming |
| --- | --- | --- | --- |
| **Full mode** | Python 3.14+ and Lean 4.36.0 | Global rules, applicable `readonly-*` cards, lifecycle hooks in three clients, and all `5` managed skills | Software engineering, formal premise auditing, quantitative verification, and technical or academic writing; enabled by default |
| **`--runtime-only` compact mode** | Python 3.14+ only, without Lean | Global rules, applicable `readonly-*` cards, lifecycle hooks in three clients, and `cae-interop` plus `cae-history` | Pure software engineering environments; automatically trims Layer-2 and Layer-3 references from managed rules |

#### Deployment, Three Runtime-Trigger Tiers, and Five-Step Workflow

- **Installer flags, dual-side cascade, and safe uninstallation**:
  - Use `.\install.ps1` on Windows or `bash ./install.sh` on Linux and WSL. `--probe-apps` inspects the current host side only; `--app` selects `all`, `antigravity` or `agy`, `codex`, `claude`, `dsh`, `opencode` or `oc`, or comma-separated combinations; `--no-zotero` skips Zotero MCP setup; `--local-only` restricts actions to the active host side. On Windows, install, uninstall, `--audit-upgrade`, and `--full-scan` cascade to WSL automatically only when `wsl` is available, no explicit five-client target-directory option is passed, and `--local-only` is omitted.
  - Always run `--dry-run --yes` (`backup_dir` is `null`) and obtain user approval before writing host global directories. `--audit-upgrade` exits `0` after read-only comparison; check JSON `summary.all_aligned`, `summary.dual_side_aligned` when WSL cascade applies, and empty `drift_files`.
  - Approved deployments back up replaced files, remove unmodified legacy files matching `legacy_v7_hashes.json` SHA-256 digests, and abort immediately on unmanifested same-name content collisions; Antigravity install and upgrade never write host global `config.json` or `mcp_config.json`, cleaning legacy `user-guard` keys only on explicit `--uninstall`, while Codex and OpenCode backfill missing default keys without overwriting user overrides.
    `--uninstall --dry-run` previews removals without disk writes, and `--uninstall --yes` removes only managed rule blocks and unmodified managed files while preserving `fleet_profile.local.json` and user-retained or modified `opencode.json` provider protocol metadata.
- **Three orthogonal runtime-trigger tiers**:
  - **Tier 1 — Resident governance**: Activates immediately after global installation without creating `.cae/` inside project repositories. Six global rules within `<= 2,560 B` enforce single-layer slicing across all five clients (`3` lifecycle events in Antigravity, `4` each in Codex and Claude Code, and `0` external hooks in DSH and OpenCode).
    Non-blocking L1 hooks record redacted user prompts and multi-question answers for post-compaction recovery, filter stale cross-session receipt alerts using session start time and the Git `HEAD` commit watermark, guard `Stop` once per turn against zero-tool turns that verbally promise pending timers or background delegation (`continue` in Antigravity, `block` in Codex and Claude Code after verifying zero tool calls across the turn, while container-aware dangling-colon continuation remains Antigravity-only), and trigger asynchronous incremental history capture when idle.
  - **Tier 2 — Optional project bookmark**: Loads `.cae/project_anchors.md` under a `256 KiB` read cap and trims the wrapped recovery slice to `<= 2,048` UTF-8 bytes and `<= 2,048` characters (`2,020 B` is the compact static validator's file-size warning threshold, not a fixed zero-truncation constant in L1), serving solely as a lightweight cross-session bookmark for problem premises, `active_batch_id`, and rejected designs rather than a rigor-mode switch.
    When `.cae/project_anchors.md` is missing, whitespace-only, or unreadable, L1 falls back to root `project_anchors.md` (non-empty readable `.cae/project_anchors.md` does not fall back), skipping silently without creating `.cae/` if neither is usable.
  - **Tier 3 — On-demand skills and isolated roles**: Loads `cae-*` skills and `readonly-*` roles only when required by the task or explicitly requested by the user, adding zero idle context overhead.
- **Five-step progressive development workflow**:
  1. **Step 1 — Zero-intrusion initialization**: Existing `CHARTER.md`, `AGENTS.md`, `CLAUDE.md`, or design directories remain sole authoritative sources and must never be duplicated into `.cae/project_anchors.md`.
     When enabled and optionally listed in `.git/info/exclude`, the bookmark retains `active_batch_id`—using `N/A` for data-free theoretical or normative manuscripts, or appearing as a standalone token in Section 2 visible prose—and ISO-8601 `last_reorganized_at` with seconds and explicit timezone across four non-empty sections, remaining read-compatible with complete legacy heading sets and legacy in-repo receipt directories.
     Section 2 uses workspace-bounded relative links resolved from the bookmark directory such as `../README.md`, checked via full-mode `cae_axioms.py audit-anchors` or Lean-free `skills/cae-history/scripts/core.py audit-anchors` (links in other sections require manual verification).
     Run `cae_history.py init` once to initialize private history archiving, where `--device` defaults to `local` and repeated non-dry-run `init` on the same state directory requires matching `--device` and host `side` or exits `2` with `different_device`; place personal model preferences in untracked `fleet_profile.local.json`.
  2. **Step 2 — Native `/plan` coordination, single-layer leaf slicing, and zero-prior review**: The primary session coordinates via native `/plan` and question tools, verifies **exact source line numbers and exit codes** on disk before adopting any subagent output, and distinguishes edited source, passed offline unit tests, and verified target runs.
     Large edits, cross-module refactors, heavy build regressions, and debugging loops unsettled after `2` rounds split into single-layer leaf shards bounded by `<= 40%` effective net context window, `<= 240 KiB` raw bytes or `<= 120 KiB` for review, `1 <= fanout <= 6`, and receipt summary `<= 4,096 B`.
     Local writable shards use single-layer writable roles with subagent spawning disabled—in Antigravity, `define_subagent` with `EnableWriteTools=true` and `EnableSubagentTools=false`, never `self`—while zero-prior counterexample reviews dispatch `readonly-clean` from the top-level coordinator under a three-state verdict: `APPROVE`, `REJECT` restricted to five substantive in-scope defect classes, or `NEEDS_EVIDENCE`, keeping applicability boundaries and statically unverified items separate to prevent multi-round oscillation.
  3. **Step 3 — Controlled cross-client delegation via `cae-interop`**: Loaded only **when the user explicitly names another client or asks to inspect available models across local clients**. Generate an offline HTML selection card via `peer_agent.py --card` with stdout `< 200 B` when model or effort is unspecified;
     when `--model` is omitted, `peer_agent.py` resolves the target client's default model, effort, and DSH `--dsh-auth auto` mode automatically, or accepts user-confirmed `--model` and optional `--effort` (explicit OpenCode `--model` values use `<provider>/<model>` or a registered alias).
     Precheck slices via `slice_budget.py --file` (exiting `4` on budget overflow and `2` on invalid arguments), preview with identical-flag `peer_agent.py --slice-file ... --dry-run`, and execute single-depth headless presets—`review`, `clean` appending client-specific skill and external-resource isolation flags, or `work` paired under controlled invocation rules with `--allow-write` and `--verify-cmd` without concurrent multi-writer shared worktrees—or foreground `interactive` launches.
     On `work` scope violations (exit `3`), a clean non-exclusive shared worktree rolls back only out-of-scope paths while pre-dirty or concurrently modified shared worktrees preserve existing edits, whereas `--isolated-candidate` performs baseline rollback cleanup when Git `HEAD`, index, and file-identity safety checks pass (inspect `rollback_status` and worktree diffs if any check blocks rollback).
     Verify CommonMark line citations and neutral zero-prior prompt text via `r6_verify.py`, while the primary session checks receipt exit codes `{0, 1, 2, 3, 4, 5, 124, 130}`, stopping automatic retries immediately on exit `1` quota, HTTP `402` balance, or credential failures; on read-only runs where lossy compaction is detected without higher-priority errors, explicit `REJECT` is preserved while passing or unresolved verdicts downgrade to `needs_evidence` with exit `5`.
  4. **Step 4 — Cross-session redacted handoff and five-step bookmark update via `cae-history`**: `cae-history` redacts and archives visible five-client dialogues, multi-question replies, planning documents, Swarm board plans, and out-of-tree receipts into local storage with SQLite FTS5 `search` and optional private cloud sync.
     Private cloud clients must exclude raw client config directories, the local history state root, and `.git/`; the CLI reports `local_capture_ok`, `local_index_ok`, `cloud_sync_status`, and `warnings` independently while supporting `disable`, `reindex`, and default-state-dir `schedule`.
     Resume across sessions or switch primary clients via `cae_history.py since --after <timestamp> --cwd <dir>` with cursor pagination, while routine sessions read bookmarks strictly read-only.
     Milestone updates record `scan_until`, confirm `cae_history.py sync` (`status="ok"`, empty `issues`) and `status` (`local_capture_ok: true`, `local_index_ok: true`, `cloud_sync_status` `"ok"` or `"unconfigured"`, empty `warnings`),
     and paginate `since` via `next_cursor` until `next_cursor: null`—confirming `status="ok"` on every page and `omitted_sessions: 0` on the final page, while inspecting full archived sources for truncated excerpts, or verifying first-page `status="no_match"`, `reason="no_match"`, and `total_matched=0` when no sessions match.
     They then draft a complete `.cae/project_anchors.draft.md`, pass `audit-anchors`, obtain user approval, update `last_reorganized_at` to `scan_until`, re-run `audit-anchors` to confirm zero violations, and atomically replace `.cae/project_anchors.md`.
  5. **Step 5 — Full-mode formal auditing, two-level computational verification, and evidence-bounded writing**: Load `cae-axioms`, `cae-numerical`, and `cae-writing` on demand as summarized below.

#### Safeguards, Formal Auditing, Constructive Verification, and Two-Tier Meta-Updates

- **State hygiene and repository self-checks**: `core.py` enforces safe path resolution, advisory locks, and `512 MiB` read-only SQLite snapshots, switching Codex history databases above `1 GiB` to restricted read-only URIs.
  Non-blocking pruners cap stream logs at `7` days, `16` files, and `32 MiB`, terminal receipts at `7` days and `128` groups, selection cards at `24` hours and `16` cards older than `60` s, and Lean caches at `120` s and `600` s.
  Repository maintenance checks enforce ordered `--verify-charter` checks `1`–`8`, two-tree test equivalence via `check_test_equivalence.py`, and `run_mutation_gate.py` limits of `<= 11,000` business test lines, `<= 2,800` test-tool lines, and `0` survivors across `14` core security-invariant mutations.
- **Zero-domain formal premise auditing via `cae-axioms`**: Compiles `ProjectAxioms.lean` importing `Init` only and `Claim.lean` from source in a fresh temporary directory under a `4,096`-command post-header parser allowlist with stream exhaustion (blocking both command- and term-level `set_option`), restricts transitive axioms to `propext`, `Classical.choice`, and `Quot.sound` while blocking `Lean.ofReduceBool` and `Lean.trustCompiler`, and replays at `trustLevel = 0`.
  It enforces single-constructor `Ctx` without `Subtype`, `PSigma`, `Sigma`, or proof fields, checks mechanical non-degeneracy `ND(c)` across explicit top-level conjunctions diagnosing relation then carrier non-degeneracy, and grades `claim_status` in contradiction-blocking priority from `0a` `KERNEL_ALARM` through `6` `OPEN`—
  distinguishing normal CLI exit `0` from `claim_status="PROVED"` and requiring manual inspection of echoed `Ctx`, `Gamma`, `phi`, and `delta_expanded`—plus `Claim.delta` conjunct minimality `T0`–`T3` across `STRICT_SUFFICIENT`, `EQUIVALENT_MOD_GAMMA`, `UNWITNESSED`, and `REJECTED`.
  External `--axioms` drafts audit as `UNPINNED_DRAFT` only without `--require-lock`: passing `--require-lock` before locking returns `LOCK_BROKEN` with `MISSING_PROJECT_LOCK`, while external `--axioms` or drifted protected files trigger `LOCK_FINGERPRINT_MISMATCH`.
  Finalized projects lock `.cae/project_axioms.lean`, `.cae/axiom_lock.json`, `KernelMetaAudit.lean`, `meta_audit.py`, and the `lean` executable via an interactive TTY `8`-character challenge SHA-256 lock, and `anonymize --output-dir` produces blind-review `.lean` files while keeping `const_map` and `field_map` on local stdout JSON only.
- **Two-level constructive computational verification via `cae-numerical`**:
  - **Level 1 universal baselines** enforce unscaled original-problem final verification, transactional rollback of rejected or failing steps without relaxing `rtol` or `atol` or applying post-step clipping, and strict separation between equation residual and true-solution error with directed cross-level discrepancy identities $d_L = u_{\mathrm{ref}} - u_L$ and $\tau_\ell = (u_\ell - u_L) - d_L$ plus reference uncertainty and background-subtracted span bounds.
    They also require full-lifecycle wall-clock time, peak memory, multi-query break-even threshold $N^{\ast}$, fixed-seed worst-case distributions, and full-lifecycle holdout isolation.
  - **Level 2 conditional checks** trigger only when the problem introduces the corresponding mathematical structure:
    first, three-layer separation of squared-slack feasible roots, homogeneously scaled $\frac{\lvert g_i(\hat{u}) \rvert}{s_i} \le \varepsilon_{\mathrm{act}}$ near-active LICQ, and first-order KKT stationarity—where Euclidean row equilibration catches near-rank deficiency across independently scaled rows,
    such as a two-by-two Jacobian with row 1 equal to $(1, 0)$ at scale $1$ and row 2 equal to $(10^9, 10)$ at scale $10^9$ forming an angle of $\approx 10^{-8}$ radians and yielding singular-value ratio $\approx 5 \times 10^{-9} < \tau_{\mathrm{licq}} = 10^{-8}$—
    together with strict local minima confirmed via critical-cone second-order sufficient conditions versus exact global optimality confirmed via convex-program proof, direct feasible-set analytical inequality, or an independently computable dual lower bound with zero duality gap, while numerical optimization verification reports the primal-dual gap within declared tolerances;
    second, exact $\mathbb{Q}$ verification of $LDL^{\mathsf{T}}$ with zero-pivot row-and-column vanishing, SBP identities, and rational quadrature polynomial moments over the declared total-degree or tensor-product polynomial space;
    third, directed arclength continuation guarding against parallel-branch jumps via positive unit-tangent inner products, predictor-corrector distance caps, and branch neighborhood localization, separating folds from three-trigger bifurcation bisection, confirming distinct real branches either by solving algebraic bifurcation equations directly or via tangent- and null-space perturbation, and **independently verifying unscaled original-equation residuals at every output path point**;
    fourth, asymptotic discretization convergence across at least `3` grids with refinement ratios bounded away from $1$, strictly decreasing errors, and consistent order across at least two intervals—checking internal substeps and quadrature nodes for bound preservation and $h \ll \ell_\nu$ on dissipative layers—while separating the pointwise derivative inverse bound $C$ from the two-point inverse-stability lower-bound coefficient $C^{-1} - LR > (2C)^{-1}$ on a closed ball of strict radius $R < (2CL)^{-1}$.
- **Evidence-bounded technical and academic writing via `cae-writing`**: Confirms structure outlines before drafting, binds a single `active_batch_id` or `N/A` for data-free theoretical or normative manuscripts, separates fact verification from clean-context sequential drafting in restrained technical prose, and bounds claims strictly by each evidence tier.
  It forbids using automated agents to issue external peer-review reports, feeding confidential peer-review materials into external online models, or submitting unpublished manuscripts to external online channels subject to **free-tier or promotional data-retention or training terms**—including invoking external third-party online models through the active client—while requiring pre-submission deferral on unresolved substantive defects and two-step web-form plus merged-PDF inspection for four-element verbatim referee responses.
- **Two-tier meta-updates via `--full-scan`**: Tier 1 syncs routine repository commits via `git pull --ff-only --no-tags` or a clean-worktree `git bundle` always containing public `main` (with optional explicit `git tag -l`-verified public tags, never passing `--tags` blindly), verified by independent SHA-256 and `40`-hex target commit checks.
  Tier 2 runs `--full-scan` with optional `--offline` or `--local-only` across six read-only diagnostic sections: `version_comparisons`, `cc_switch_audit`, `agent_config_audit`, `adaptation_audit` requiring boolean `adaptation_audit.ok: true`, `llm_recommendations`, and `upgrade_audit`;
  upon separate user approval, it upgrades lagging host tools via official channels, separates personal `fleet_profile.local.json` overrides from approved repository baseline updates, and verifies dual-side alignment including independent WSL-side `bash ./install.sh --full-scan --local-only`.

```powershell
# Cross-client delegation (with --dry-run preview), redacted history cursor query, and Lean 4.36.0 formal audit
$interop = Join-Path $HOME ".codex/skills/cae-interop/scripts"
$history = Join-Path $HOME ".codex/skills/cae-history/scripts/cae_history.py"
$axioms  = Join-Path $HOME ".codex/skills/cae-axioms/scripts/cae_axioms.py"

python3.14 -B -X utf8 "$interop/peer_agent.py" --card
python3.14 -B -X utf8 "$interop/peer_agent.py" --target codex --cwd . --preset clean --audit --slice-file "src/solver.py#L20-L80" --prompt-file review.txt --dry-run
python3.14 -B -X utf8 "$interop/peer_agent.py" --target codex --cwd . --preset clean --audit --slice-file "src/solver.py#L20-L80" --prompt-file review.txt
python3.14 -B -X utf8 "$interop/r6_verify.py" --repo-root . --receipt-file "<receipt.json>" --cleanroom-prompt (Get-Content -LiteralPath review.txt -Raw -Encoding utf8) --require-citations

python3.14 -B -X utf8 $history sync
python3.14 -B -X utf8 $history status
python3.14 -B -X utf8 $history since --after "2026-12-20T00:00:00Z" --cwd . --with-user-turns --limit 30

python3.14 -B -X utf8 $axioms audit-claim --axioms ProjectAxioms.lean --claim Claim.lean
python3.14 -B -X utf8 $axioms audit-anchors --file .cae/project_anchors.md --repo-root .
```

I thank the China Scholarship Council for supporting my living expenses while studying abroad; this support covered personal living expenses only and was unrelated to the development, funding, or ownership of this project ([declaration](LEGAL.md#english-summary)). Licensed under [Apache-2.0](LICENSE).

### 3. 开源许可、商标声明与免责边界

Copyright 2026 Xinyu Li (Xinyu-Li-1997)。引用见 [CITATION.cff](CITATION.cff)；再分发须遵守 [Apache License 2.0](LICENSE) 并按第 4(d) 条保留 [NOTICE](NOTICE) 中的适用归属声明。本项目与各厂商无官方关联，商标归各自权利人所有；安全关键决策须经独立核验。参阅 [LEGAL.md](LEGAL.md)、[SECURITY.md](SECURITY.md)、[CONTRIBUTING.md](CONTRIBUTING.md) 与 [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)。
