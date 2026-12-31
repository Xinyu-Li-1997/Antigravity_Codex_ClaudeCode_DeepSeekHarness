# 日常研发与跨端协作使用指南

本指南面向软件工程、形式化推导与构造性计算研发人员，说明在完成完整模式或 `--runtime-only` 精简模式部署后（两档模式的技能范围与安装选项见[仓库首页安装章节](../README.md#一环境准备与安装)），如何在不改写既有仓库文档的前提下开展日常研发、维护可选的四节课题基准文件、执行跨客户端受控调用与多设备离线同步，以及在上游客户端版本迭代后完成配置仓库两级元更新。

## 一、课题初始化与四节基准文件

全局部署完成后，在任一已配置客户端中直接打开课题根目录即可开始工作，无需向业务仓库复制本配置仓库模板。全局规则与会话钩子、课题基准书签与专项技能按三层触发方式协同生效：

1. **全局规则与会话钩子默认常驻生效**：完成完整模式或 `--runtime-only` 精简模式全局安装后（部署范围见[仓库首页安装章节](../README.md#一环境准备与安装)），6 条受管全局规则在五端默认生效，L1 用户原话记录与压缩恢复外部钩子在注册外部钩子的三款客户端（Antigravity `3` 事件、Codex `4` 事件、Claude Code `4` 事件）中默认自动生效（若用户已在客户端配置中显式关闭钩子开关，如 Codex `config.toml` 中 `[features]` 表下的 `hooks = false`，即 `features.hooks`，安装器保留用户显式关闭配置），无需在课题内创建 `.cae/` 目录；DeepSeek Harness 与 OpenCode 为 `0` 外部钩子。`Stop` 事件在三端常驻注册并按第五章历史配置条件异步触发增量归档（见[第五章](#五形式化前提溯源构造性计算验证规范与课题基准更新)）。
2. **可选的跨会话导航书签与两类静态检查阈值**：工作区无有效基准文件时静默跳过，绝不自动创建 `.cae/` 目录。运行期读取与静态检查阈值分别规定如下：（a）**运行期读取与恢复注入配额**：L1 钩子按 `.cae/project_anchors.md`、工作区根目录 `project_anchors.md` 顺序采用首个可读且去空白后非空的安全普通文件（单文件读取上限 `256 KiB`；当 `.cae/project_anchors.md` 缺失、仅含空白、不可读或未通过路径与硬链接安全校验时回退根目录 `project_anchors.md`），注入配额上限为 `2,048` 字符与 `2,048` UTF-8 字节（附加标题与分隔空行计入该配额，规范化正文 `<= 2,020` UTF-8 字节且 `<= 2,048` 字符时完整注入，超限时优先保留第 2、3、4 节；完整恢复默认预算、检查点保留与回执稳定键去重协议见[会话恢复、回执去重与外部状态清理协议](architecture-and-hooks.md#会话恢复回执去重与外部状态清理协议)）；（b）**两种静态核验告警阈值**：两类检查器统一要求 `256 KiB` 单文件读取上限、四节正文均非空、头部 `last_reorganized_at` 为含秒与显式时区的 ISO-8601 时间戳，并以书签文件自身所在目录为基准解析相对链接（如 `.cae/project_anchors.md` 中写 `../README.md`）——完整模式的 `cae_axioms.py audit-anchors --file .cae/project_anchors.md` 在规范化去首尾空白后的格式化长度严格大于 `2,048` 字符或原始文件严格大于 `8,192 B` 时发出告警，`--runtime-only` 精简模式的 `skills/cae-history/scripts/core.py audit-anchors --file .cae/project_anchors.md` 在原始文件严格大于 `2,020 B` 时发出恢复截断告警；两类检查器均自动校验第二节本地相对文件链接（其余章节若含链接需人工核对；四节标题兼容规则见下文[标准四节课题基准模板](#标准四节课题基准模板caeproject_anchorsmd)）。
3. **受管技能与隔离只读角色按需加载**：按所选部署模式安装的 `cae-*` 受管技能与 `readonly-*` 隔离只读角色（DeepSeek Harness，简称 DSH，使用内置只读子代理）按任务场景或用户点名按需加载，不注册常驻钩子。

对于已包含 `CHARTER.md`、`AGENTS.md`、`CLAUDE.md` 或专门总控文档目录的既有项目仓库，遵循以下不改写既有仓库文档的五步共存工作流：

1. **保持既有文档唯一权威地位**：既有仓库原有的总纲、架构说明与维护规范继续作为唯一权威正文，严禁将既有文档正文重复抄写至 `.cae/` 目录造成双份维护冲突。
2. **无书签静默运行与回执告警单次去重**：两处候选基准文件均不存在、不可读、未过路径校验或仅含空白字符时，L1 钩子静默跳过基准读取且绝不自动创建 `.cae/` 目录，仍只读兼容检查工作区历史回执目录。近期子任务回执告警由会话状态以最多 `128` 项稳定键跨轮去重（对于同时包含有损压缩 `[COMPACTED]` 与审查否决 `REJECT` 两项告警的回执，当轮字符预算受限时分轮补充展示规则与完整恢复键表重建规则见[会话恢复、回执去重与外部状态清理协议](architecture-and-hooks.md#会话恢复回执去重与外部状态清理协议)）。
3. **纯相对链接书签与本地 Git 排除**：确需启用 `.cae/project_anchors.md` 导航书签时，须保留文件头部 `active_batch_id`、含秒与时区的 `last_reorganized_at` 以及在第二节可见正文中独立出现的有效批次标识（`active_batch_id` 为 `N/A` 时除外），以相对于书签所在目录的工作区相对路径链接指向既有仓库权威文档与核心源码入口（轻量检查对无链接的第二节不强制要求存在链接），并通过完整模式提供的 `cae_axioms.py audit-anchors --file .cae/project_anchors.md`（或 `--runtime-only` 精简模式下已部署的 `skills/cae-history/scripts/core.py audit-anchors --file .cae/project_anchors.md`）校验。可将 `.cae/` 写入本机 `.git/info/exclude` 以保持既有仓库 `.gitignore` 零改动（该排除规则仅对尚未纳入 Git 索引的文件生效，关联工作树可通过 `git rev-parse --git-path info/exclude` 定位实际排除文件）。默认云端状态投射仅在**可写跨端任务**且工作区内已存在安全的 `.cae/cloud_status` 目录时写入脱敏状态摘要（启动投射记录 `--allow-write` 传入的相对路径通配模式；仅存在 `.cae/` 目录不会自动创建 `cloud_status`，投射写入失败时继续执行任务）；工作区外本机回执与 `--receipt-dir` 目录边界见下文[第三章](#三跨客户端选型预演与受控调度)。课题中的大型二进制数据或场文件（如 `.vtk`、`.cgns`、`.h5`）及外部参考资料目录建议在 `.gitignore`、`.ignore` 或 `.git/info/exclude` 中排除。
4. **历史标题与仓内旧回执只读兼容**：新旧四节标题兼容与静态检查规则见下文[标准四节课题基准模板](#标准四节课题基准模板caeproject_anchorsmd)；在优先读取工作区外本机状态回执目录的同时，只读兼容既有仓库内遗留的 `.agents/subagent_receipts`、`state/receipts` 与 `.cae/cloud_status` 回执目录。
5. **只读加载边界与按需整篇修订**：课题基准文件的单向只读加载原则与阶段定稿后的整篇修订步骤见[第五章课题基准文件按需更新流程](#课题基准文件按需更新流程)。

### 标准四节课题基准模板（`.cae/project_anchors.md`）

Markdown 相对链接以基准文件所在目录 `.cae/` 为起点，目标须位于工作区内（如 `../docs/...`、`../src/...`）。文件头部固定包含 `active_batch_id` 与带时区 ISO-8601（国际标准化组织日期时间表示法）时间戳 `last_reorganized_at`；静态检查器 `audit-anchors` 默认核验下列通用四节标题，整组向下兼容旧版四节标题并严格拒绝新旧标题混用，而恢复钩子在运行期对混用标题仍按容错方式读取：

```markdown
---
active_batch_id: batch-2026-12-25-r1
last_reorganized_at: 2026-12-25T10:00:00Z
---

# 课题基准文件

## 一、研究命题与前提假设
- 原问题与信息权限：在给定输入集合与显式约束下求解目标映射，仅调用公开观测输入并隔离测试留出集，定义见 [问题说明](../docs/problem-statement.md)。
- 开放参数与原问题终验：正则化系数与步长上界保持待定；终验直接代入未缩放原问题定义检验可行性与残差上界。

## 二、当前数据批次与基准文件索引
- 当前有效数据批次：`batch-2026-12-25-r1`。
- 评测清单与核心源码入口：[评测配置清单](../docs/cases-manifest.md)、[主验证入口](../src/verifier.py)。

## 三、工作表示、实现约定与适用边界
- 内部表示与状态事务：求解采用归一化工作表示，试算步被拒绝或异常时完整回退已提交状态缓冲区，严禁步后人为截断。
- 全周期资源度量：在同一洁净节点计量含预处理、探测与失败回退在内的端到端真实墙钟耗时与峰值内存。

## 四、已否决方案与待抽提反例
- [已否决] 无回退原位覆盖更新：拒绝步会污染上一轮已提交状态，记录见 [原位覆盖故障](../docs/rejected-inplace.md)。
- [待抽提] 行缩放残差达标但未缩放原问题残差越界反例：记录见 [缩放偏差记录](../docs/scaling-counterexample.md)。
```

填写时保持四节职责分离且全文控制在恢复注入预算内（在默认恢复预算充足时，即 Antigravity `7,600` 字符、Codex 与 Claude Code `8,000` 字符且基准配额为 `2,048` 字符与 `2,048` UTF-8 字节下，规范化正文 `<= 2,020` UTF-8 字节时计入附加包装标题后直接复制上方模板无需删减注释即可完整注入；若通过 `SessionStart` 载荷人为传入极小自定义总预算如 `120` 字符，恢复钩子按配额裁剪正文甚至仅保留节标题，检查点保留边界见[会话恢复、回执去重与外部状态清理协议](architecture-and-hooks.md#会话恢复回执去重与外部状态清理协议)）：第一节仅记录原问题数学或系统定义、允许调用的输入信息边界、开放未定参数与未缩放原问题终验判据，不混入具体源码路径、行号或命令行；第二节批次标识须与头部 `active_batch_id` 一致，仅保留指向工作区真实文件的相对链接，不抄录易过期的测试数量或耗时数字；第三节说明内部工作坐标或松弛代理、失败步事务回退规则与全周期资源度量标准，严格区分具体实现选择与第一节原命题本身；第四节逐条注明 `[已否决]` 或 `[待抽提]` 状态及对应证据文件相对链接，仅在按需整理基准文件时将具体失败记录抽提为一般形式反例。

### 五客户端基准读取方式

- **Codex 与 Claude Code**：各注册 `4` 个外部钩子，具名可持久化会话在普通轮次的 `SessionStart` 按需单次注入课题基准文件（首次 `UserPromptSubmit` 检查加载状态并按需补入）；发生压缩或 `resume` 续接恢复时，在会话转录读取正常的前提下重新注入恢复摘要与本次实际装入的置顶告警并重建已报稳定键集合。`PostToolUse` 分别记录 `request_user_input` 与 `AskUserQuestion` 的多题答复。
- **Antigravity**：注册 `3` 个外部钩子，具名可持久化会话在普通轮次的 `SessionStart` 或首次 `PreInvocation` 按需单次注入课题基准文件，出现新 `CHECKPOINT` 且转录读取正常时提供压缩恢复摘要，并在已验证转录下双向同步检查点步号与读取游标以防同一 `CHECKPOINT` 跨事件重复恢复。三端钩子均包含硬超时非阻塞保护，事件与恢复协议细则见[客户端钩子事件约定](architecture-and-hooks.md#二客户端钩子事件约定无-pretooluse)与[恢复清理协议](architecture-and-hooks.md#会话恢复回执去重与外部状态清理协议)。
- **DeepSeek Harness（DSH）与 OpenCode**：依托客户端原生上下文压缩运行，注册 `0` 个外部钩子；开启新会话或发生长会话压缩后，可在提示词中要求先只读查阅课题基准文件。Antigravity、Codex 与 Claude Code 三客户端基于 `Stop` 事件的增量采集，以及覆盖全部五客户端的定时或手动 `cae_history.py sync` 扫描，详见下文[第五章](#五形式化前提溯源构造性计算验证规范与课题基准更新)。

## 二、五客户端协作分工与原生入口

用户未明确点名其他客户端时，全程使用当前客户端原生工具与本端隔离只读子代理即可独立完成课题规划、编码、验证与写作。本仓库不生成独立的 `commands/*.md` 命令文件；受管技能名统一写为 `cae-*`，支持技能斜杠映射的客户端可经 `/cae-*` 唤起（经调度器 `peer_agent.py` 执行无头禁用技能调用时传入 `--no-skills` 或 `--preset clean`，由底层覆盖层向 Antigravity 与 Claude Code 注入客户端参数 `--disable-slash-commands`），配合各端原生 `/plan` 与隔离只读角色提供统一操作入口。

### 可用模型核对与数据保密边界

[模型配置表](../template/skills/cae-interop/fleet_profile.json)（Schema v2）声明各客户端模型家族的有效净上下文窗口与默认选型规则；本机选型规则与窗口参数的私有覆盖可写入未纳入受管清单的 `fleet_profile.local.json`（服务端点仍在各客户端配置或 CC Switch 中设置；安装器在升级与卸载中保留该文件）。在已安装 `agy` 或 `opencode` 的环境中，`catalog.py` 直接调用 `agy models` 与 `opencode models` 核对现役可用模型目录，并校验 Codex `config.toml` 已配置推理挡位白名单。

| 客户端 | 上下文净窗口与配置检查要点 |
| --- | --- |
| **Antigravity** | 按所选型号的有效净窗口核算分片，缺省为 `512K`；自动调用 `agy models` 核对现役可用型号，注意检查是否存在环境变量应用程序接口（Application Programming Interface，简称 API）密钥覆盖账号订阅配额。 |
| **Codex** | 用 `codex debug models` 在本机核对型号、推理挡位与实时窗口。模型默认窗口与上限优先采用 `codex debug models` 实时探测值，缺省依次回退 `models_cache.json` 与 `fleet_profile.json` 配置表；未显式传入 `--context-window` 时，配置了用户正整数窗口且非无头禁用技能模式时取配置值与型号上限的较小值（无头禁用技能调用如默认 `clean` 预设或 `review --no-skills` 忽略用户窗口配置，显式启用技能如 `clean --skills` 读取用户配置），再按实时探测、本机模型缓存、配置表的顺序取有效 `effective_context_window_percent`（缺失时取 `95%`）向下取整。安装器仅在 `config.toml` 的 `[features]` 表缺失 `hooks`（`features.hooks`）时补齐 `hooks = true`，保留用户显式自设的既有 `hooks` 值，四张 `readonly-*` 卡继承父会话模型。 |
| **OpenCode** | 按本机已就绪供应商凭据选用 `provider/model` 模型并经 `opencode models` 实时核对；未显式传入 `--context-window` 时，按目标供应商作用域匹配 `opencode.json` 中的模型 `limit`（`<provider>/<model>`，兼容模型标识自身含斜杠如 `p/vendor/m`）：配置了正整数 `limit.input` 时，若同时配置正整数 `limit.context` 则取两者的较小值，未配置 `limit.context` 时仍受配置表 `context_window` 上限约束；仅配置正整数 `limit.context` 时，`opencode/` 供应商前缀或 `-free` 免费后缀型号直接采用客户端配置的 `limit.context`，其余型号中配置表含独立输入窗口的模型——即配置表声明了 `input_window`，或声明了小于总上下文上限（`context_window`、`expanded_net_window_tokens` 或 `max_context_window`）的 `opencode_net_window_tokens`——取配置表窗口与 `limit.context` 的较小值，未含独立输入窗口的型号直接采用 `limit.context`。`opencode.json` 通过 `-opencode.provider.openai-context-caps` 默认禁用内置上下文限制插件，仅在缺失 `compaction.buffer` 时填入默认自动压缩余量 `15%`（保留用户既有自定义 `buffer` 值），归属规则见[OpenCode 配置归属与恢复](architecture-and-hooks.md#opencode-配置归属与恢复)。 |
| **Claude Code** | 未显式传入 `--context-window` 且模型配置未另行覆盖时，型号有效净窗口在拆除 `#variant` 后以 `[1m]`（不区分大小写）结尾按 `1M`（`1,048,576`）核算，否则默认按 `200K`（`200,000`）核算；使用自定义兼容端点时同步核对子代理槽位与 `CLAUDE_CODE_MAX_OUTPUT_TOKENS`。 |
| **DeepSeek Harness** | 默认有效净窗口 `1M`；核对 `cordis.patch.yml` 所选模型、推理挡位、双侧认证来源与原生文件沙箱。 |

调用外部模型服务前，必须核实待发送材料的授权范围与目标渠道服务条款。**适用免费或推广期数据留存条款的外部模型渠道**仅可用于非保密公开脚本测试，严禁输入未发表论文手稿、专著草稿、基金申请书、同行评议保密材料、私人会话历史或未公开商业秘密源码。法律与数据流向说明见[作者声明与法律说明](../LEGAL.md)。

### 五客户端原生工具与隔离只读角色对照表

Antigravity、Codex、Claude Code 与 OpenCode 四端均部署 `readonly-reader`、`readonly-collaborator`、`readonly-auditor` 与 `readonly-clean` 四张隔离只读卡片（全部包含 `.vtk`、`.cgns`、`.h5` 等大型二进制文件读取体积限制，`readonly-clean` 保持领域无关）；DSH 直接使用客户端内置只读子代理。本仓库不使用 Antigravity `/teamwork`，独立文件并发分片在 Antigravity 中改用 `/swarm` 或 `invoke_subagent`。

| 客户端 | 客户端原生入口与交互工具 | 受管技能部署位置 | 典型课题研发配合方式 |
| --- | --- | --- | --- |
| **Antigravity** | `/plan`、`/grill-me`、`/swarm`、`/run-workflow`、`/boost`、`/goal`、`/btw`、`/compact`、`define_subagent`、`invoke_subagent`、`run_workflow` | `~/.gemini/config/plugins/user-guard/skills/` | 用 `/grill-me` 与 `/plan` 明确问题前提与修改范围；单层可写分片先经 `define_subagent` 剥离派生工具再委派，互不重叠文件分片用 `/swarm`，批量只读筛查用 `/run-workflow`，复杂单点推导用 `/boost`，长程验证用 `/goal`，在不打断当前任务的情况下确认事项用 `/btw`。 |
| **Codex** | `/plan`、`/review`、`/goal`、`/agents`、`/hooks`、`/skills`、`request_user_input`、`spawn_agent` | `~/.codex/skills/` | 用 `/plan` 配合 `request_user_input` 确认未定前提；调用 `spawn_agent` 派发只读子代理（常规只读核对使用 `readonly-auditor`，无先验独立只读审查使用 `readonly-clean`），代码复核可用 `/review`。 |
| **Claude Code** | `/plan`、`/code-review`、`/goal`、`/agents`、`/compact`、`/hooks`、`AskUserQuestion`、`Agent`、`--worktree` | `~/.claude/skills/` | 用 `AskUserQuestion` 与 `/plan` 确认方案；独立分支改造结合 `--worktree` 与 `Agent`；无先验只读审查委派禁用 8 项写入与联网工具且 `omitClaudeMd: true` 的 `readonly-clean`。 |
| **OpenCode** | `/plan`、`/models`、`/connect`、`/compact`、`/agents`、`/skills`、`question`、`subagent` | `~/.config/opencode/skills/` | 先在 `/plan` 只读主代理下配合 `question` 确认方案，切换模型或凭据用 `/models` 与 `/connect`；四张只读卡均设 `grep: deny`，无先验审查使用另设 `skill: deny` 的 `readonly-clean`，获批后切回 `build` 执行。 |
| **DeepSeek Harness** | `/plan`（`plan`）、`/goal`（`goal`）、`compact`、`ask_user_question`、`subagent`、`agent_team`、`workflow` | `~/.dsh/skills/` | 用 `ask_user_question` 与 `/plan` 定稿方案；无交集多文件分片用 `agent_team`、分阶段顺序工序用 `workflow`、局部只读核查用内置 `subagent`。 |

派发本端或跨端子代理时，统一按目标模型有效净窗口不超过 `40%` 且文件原始 UTF-8 字节不超过 `240 KiB`（`--audit` 独立审查模式不超过 `120 KiB`）划分短生命周期任务，由主会话直传明确的文件路径与行号线索，不直接传入目录、通配符或长篇原始会话日志：代码修改、编译回归与超 `2` 轮调试分片委派单层可写子代理执行；常规只读核对使用 `readonly-auditor`，无先验独立只读审查统一使用 `readonly-clean`（DSH 使用内置只读子代理）。

本端子代理分工与跨端无头调度统一遵循对称的单层防嵌套派生约束：其一，Antigravity、Claude Code 与 OpenCode 部署的四张 `readonly-*` 静态只读角色卡均已在卡片规格中移除子代理派生工具，Codex 只读角色卡受全局单层规则约束并在无头调用时由 `--no-subagents`、`--disable multi_agent_v2` 与 `--disable multi_agent` 强制禁用多代理派生；其二，OpenCode 在宿主未另行自定义该键时通过 `opencode.json` 默认补入 `experimental.subagent_depth = 1` 限制子代理深度；其三，Antigravity 派发本端可写分片时，须先调用 `define_subagent`（设置 `EnableWriteTools=true`、`EnableSubagentTools=false`）创建剥离派生工具的单层可写角色后再委派执行，严禁直接调用默认继承子代理派生权限的内置 `self` 角色；其四，其余客户端的本端可写子代理统一受全局规则第 3 条单层执行边界约束，仅在受托白名单内完成文件读写与本地命令验证，严禁在分片内部再派生嵌套子代理自审，所有无先验独立只读审查均回到顶层主会话统一调度，与跨客户端 `peer_agent.py` 的单层调用深度限制保持一致。各端规划模式产物归档边界见[会话归属、附件与回执](private-history.md#会话归属附件与回执)。

## 三、跨客户端选型预演与受控调度

当用户明确点名调用其他客户端但尚未指定具体模型与挡位时，运行 `cae-interop` 离线选型卡命令（标准输出严格小于 `200` 字节），仅将生成的本机临时页面文件链接交给用户点选；页面按点选结果自动生成可复制的 `peer_agent.py` 命令行参数片段（含 `--target`、`--preset` 以及常规模式下的 `--model` 与支持推理挡位客户端的 `--effort`，其中 `claude` 与 `dsh` 的 `interactive` 桌面或网页启动模式不附带 `--model` 与 `--effort`）。超出最近 `16` 张（计入新卡）的受管旧卡仅在距上次修改严格超过 `60` 秒时按数量清理，选型卡、回执日志与核验缓存三处仓外清理均受非阻塞锁与保护窗口约束，按尽力方式执行：

```powershell
<Python3.14路径> -B -X utf8 "<客户端配置目录>/skills/cae-interop/scripts/peer_agent.py" --card
```

独立预检脚本 `slice_budget.py` 使用 `--file`，调度器 `peer_agent.py` 使用 `--slice-file`；提示词与 `--slice-file` 所选内容合计计算原始 UTF-8 字节与估算 Token 预算，`--slice-file` 仅参与派发前预算计量，不会自动将文件正文拼接到发送给目标客户端的提示词中。`--audit`（`120 KiB` 原始字节上限）独立于 `--preset`，须显式传入。`--prompt-file` 与 `--prompt` 互斥，支持相对于 `--cwd` 或安全本机绝对路径的 UTF-8 普通文件。以下示例假设已选定 Codex，`review.txt` 明确要求只读核对 `src/verifier.py` 第 20 至 80 行（因无头 `clean` 模式如 Codex `--ignore-user-config --ignore-rules` 不读取本机角色卡，`review.txt` 中立提示词应一并声明末行三态裁决边界：仅当检出已声明前提与工程适用范围内的实质逻辑推导或状态错误、安全与权限边界越界、源码与文档明确事实或改变语义的公式参数失配、关键机制实质遗漏、或自然语言禁用词及裸斜杠硬违规时输出 `VERDICT: REJECT`；适用边界、极端外部假设、非语义性表达偏好与静态未验证项记入「适用边界与未验证范围」而不单独触发 `VERDICT: REJECT`，无上述实质缺陷输出 `VERDICT: APPROVE`，缺少必要受检材料输出 `VERDICT: NEEDS_EVIDENCE`）：

```powershell
$scripts = Join-Path $HOME ".codex/skills/cae-interop/scripts"
python3.14 -B -X utf8 "$scripts/peer_agent.py" --target codex --cwd . --preset clean --audit --slice-file "src/verifier.py#L20-L80" --prompt-file review.txt --dry-run
```

预演通过后执行后台无头调用，并在采纳子任务回执前运行 `r6_verify.py` 核验回执引用与审查提示词。`r6_verify.py` 采用统一的 CommonMark 行内链接扫描处理目标前导单次换行空白、尖括号 `<...>` 目标、反斜杠转义括号 `\)` 以及可含单次换行（非空行）的双引号、单引号与圆括号 `(title)` 链接标题：按 RFC 3986 协议头识别的外部协议 Markdown 链接（除 `file:` 与交由路径安全解析拦截的 Windows 单盘符路径 `X:\`、单斜杠 `X:/`）整段剥离，带行号片段的本地 Markdown 链接（含带链接标题的无扩展名文件链接如 `[VERSION](VERSION#L1-L1 "title")`）直接纳入行号存在性与越界核验。随后脚本再剥离裸外部协议 URI（含嵌套圆括号、外包单引号内含词内撇号及单字符协议名，如 `http://`、`https://`、`ftp://`、`mailto:`、`urn:`、`data:` 等），并提取核验裸相对路径引用 `path#L<start>-L<end>`（同时支持单行 `#L20` 及省略末端 `L` 的 `#L20-80`，裸相对路径除匹配文件扩展名 `\.[A-Za-z0-9_][A-Za-z0-9_-]*` 外，还支持 `VERSION`、`LICENSE`、`NOTICE`、`Makefile`、`Dockerfile` 五项无扩展名白名单文件）以及本地 `file:///`（含 `file://localhost/`）URI 行号引用。`--require-citations` 要求回执至少包含一处可解析行号引用；无先验审查提示词污染检查在显式传入 `--cleanroom-prompt` 时启用，按内置规则拦截预设结论暗示与用户主目录路径：

```powershell
python3.14 -B -X utf8 "$scripts/peer_agent.py" --target codex --cwd . --preset clean --audit --slice-file "src/verifier.py#L20-L80" --prompt-file review.txt
python3.14 -B -X utf8 "$scripts/r6_verify.py" --repo-root . --receipt-file "<回执JSON路径>" --cleanroom-prompt (Get-Content -LiteralPath review.txt -Raw -Encoding utf8) --require-citations
```

默认回执保存在工作区外的本机状态目录，按工作目录区分；显式传入 `--receipt-dir`（相对路径按调度进程当前工作目录而非 `--cwd` 解析，推荐使用工作区外绝对路径）会写出原始事件流、完整答复及含本机路径的终态回执，切勿将 `--receipt-dir` 指向需入库或共享的仓内目录充当脱敏状态目录，且只读任务的指定目录及回退目录均须位于工作目录之外。

后台无头调度（`review`、`clean`、`work`）统一将子任务调用深度限制为单层，显式传入 `--skills`、`--no-skills` 或 `--readonly`、`--no-readonly` 可覆盖预设默认值（例如显式 `--skills` 可覆盖 `clean` 预设的禁用技能默认项）。下表为**五端无头模式关键隔离参数与禁用技能追加项对照表**：

| 目标客户端 | 无头模式常驻与读写隔离关键参数 | 禁用技能时（默认 `clean` 预设或显式 `--no-skills`）追加参数 |
| --- | --- | --- |
| **Antigravity** | 常驻启用 `--input-format stream-json --output-format stream-json --print-timeout <秒>s --no-server` 启动独立内嵌服务（`--print-timeout` 默认 `0s`，正数超时秒数向上取整且至少为 `1s`）；只读附加 `--mode plan --sandbox`，可写附加 `--mode accept-edits`。 | 额外附加 `--disable-slash-commands` 禁用斜杠命令与技能扩展。 |
| **Claude Code** | 常驻启用 `-p --output-format stream-json --verbose --permission-prompts none --no-session-persistence`；只读启用 `--permission-mode dontAsk --tools Read,Grep,Glob`，可写启用 `--permission-mode acceptEdits`。 | 额外附加 `--disable-slash-commands` 与 `--safe-mode`，隔离工作区与用户定制配置、技能、插件、钩子与 MCP 服务。 |
| **Codex** | 常驻启用 `-a never exec --json -s <read-only 或 workspace-write> --skip-git-repo-check -C <cwd> --no-subagents --disable multi_agent_v2 --disable multi_agent --ephemeral` 阻断嵌套子代理并隔离工作树权限。 | 额外启用 `--enable skip_host_skill_discovery`、`--ignore-user-config`、`--web-search disabled`（禁用内置网页搜索）、`--no-read-memories`、`--ignore-rules` 以及 `--disable plugins --disable apps --disable browser_use --disable computer_use`；Windows 下按白名单（`elevated` 或 `unelevated`）原样传递宿主 `windows.sandbox` 级别。 |
| **DeepSeek Harness（`0.4.0+`）** | 常驻启用 `--profile headless --patch <覆盖层> --json --permission-mode <read-only 或 workspace-write> --approval-policy never -`（末尾 `-` 从标准输入读取提示词），经 `--patch` 重定向临时会话目录并始终禁用 8 项嵌套子代理与团队派生插件（`subagent`、`agent-team`、`tool-agent-team`、`subagent-spawn-in-process`、`subagent-fork-in-process`、`tool-subagent-control`、`tool-subagent`、`tool-subagent-fork`）。 | 在 `--patch` 覆盖层中额外禁用 4 项内置技能插件（`skill`、`skill-filesystem`、`tool-skill`、`upstream-skills`）以及 6 项联网与外部资源插件（`web`、`web-search-deepseek`、`web-deepseek-api`、`web-fetch-http`、`tool-web`、`mcp-resources`），合计禁用 18 项插件。 |
| **OpenCode** | 常驻启用 `run --standalone --format json --archived`；凡处于 `readonly` 或禁用技能（`not skills`）时均设置 `OPENCODE_DISABLE_PROJECT_CONFIG=1`；无头只读调用 `--agent readonly-auditor`（四张受管只读卡均设 `grep: deny`），并对合并自磁盘 `opencode.json` 与环境变量中未同时满足 `disabled: true` 与 `enabled: false` 的外部 `mcp.servers` 经 `OPENCODE_CONFIG_CONTENT` 注入双字段停用覆盖（`--dry-run` 预演仅报告 `provider_ready` 而不因凭据缺失中止，预演通过后正式调用前仍须核对目标供应商凭据就绪状态；正式调用启动前已有只读卡或外部 MCP 配置无法通过安全校验、或凭据未就绪返回退出码 `2`，运行期事件流识别出的 `missing_credential` 返回退出码 `1`）；默认启用技能的可写 `work` 调用 `--agent build --auto` 且不设上述屏蔽环境变量。 | 均设置 `OPENCODE_DISABLE_PROJECT_CONFIG=1` 并追加 `OPENCODE_DISABLE_CLAUDE_CODE=1`、`OPENCODE_DISABLE_CLAUDE_CODE_SKILLS=1` 与 `OPENCODE_DISABLE_CLAUDE_CODE_PROMPT=1` 屏蔽外部配置与技能来源；仅在无头只读模式下切换至 `--agent readonly-clean`（`skill: deny`，并停用未同时满足 `disabled: true` 与 `enabled: false` 的外部 MCP 服务），可写禁用技能模式 `work --no-skills` 仍设置上述四项屏蔽环境变量但保持 `--agent build --auto`（不调用只读角色卡，不注入只读卡的 `skill: deny` 或停用外部 MCP 服务）。 |

- **分片预算、并发校验与受控写入规范**：按[可用模型目录核对与离线选型预演](../template/skills/cae-interop/SKILL.md#可用模型目录核对与离线选型预演)选定预设，按[输入分片体积与并发子任务上限](../template/skills/cae-interop/SKILL.md#输入分片体积与并发子任务上限)合计校验提示词与 `--slice-file` 预算及并发上限 `1 <= fanout <= 6`（`--fanout` 传入非整数返回退出码 `2`，传入 `<= 0` 或 `> 6` 的整数违反并发预算返回退出码 `4`）。单份回执 `<= 4,096 B` 为主会话与子代理协作回执规范（可用 `slice_budget.py --receipt-bytes` 校验）；`peer_agent.py` 终态 JSON 回执仅在配套 `.md` 完整答复成功写入磁盘后将 `answer_file` 置为该路径（未写出时为 `null`，不按 `4,096 B` 截断），`summary` 生成脱敏摘录并在运行异常或只读有损压缩降级时附加状态前缀；`work` 预设配合 `--allow-write` 白名单与 `--verify-cmd` 自动验证命令属于受控修改调用规范。
- **越界处理与回滚状态复核**：非独占共享工作树下的可写跨端调用禁止多写进程共用同一工作树并发编辑（并发可写任务须分别使用独立工作树配合 `--isolated-candidate` 调用）。`peer_worktree.py` 快照比对配合 `peer_stream.py` 退出码映射将只读违规判为退出码 `1`、超出 `--allow-write` 写入范围判为退出码 `3`。回滚范围按工作树归属严格区分：非独占共享工作树若在启动前洁净且收尾复核时无未知并发变更、Git 头指针与索引身份均一致，仅对超出 `--allow-write` 的越界文件执行定向回滚并保留白名单内修改；若非独占共享工作树启动前已有未提交改动，或收尾复核时检出基线与已记录差异之外的未知并发变更，调度器停止破坏性删除并保留现场；`--isolated-candidate` 独占候选目录在满足 Git 头指针、索引与文件身份安全复核条件时按启动前基线执行全量回滚清理。快照不可用或头指针变动等异常下 `rollback_status` 可能为 `unavailable` 或 `partial_failed`，须结合 `rollback_status` 与工作树差异复核。
- **审查三态裁决边界、多轮分级收敛纪律、输入峰值统计与有损压缩降级**：只读审查结论单独写在最后一个非空行，取值为 `VERDICT: APPROVE`、`VERDICT: REJECT` 或 `VERDICT: NEEDS_EVIDENCE`——仅当检出已声明前提与工程适用范围内的实质逻辑推导或状态错误、安全与权限边界越界、源码与文档明确事实或改变语义的公式参数失配、关键机制实质遗漏、或自然语言禁用词及裸斜杠硬违规时输出 `VERDICT: REJECT`；显式简化前提下的合理适用边界、脱离常规运行前提的极端外部假设、非语义性表达偏好及静态未验证项列明于“适用边界与未验证范围”而不单独触发 `VERDICT: REJECT`（无实质缺陷输出 `VERDICT: APPROVE`，受检材料不足输出 `VERDICT: NEEDS_EVIDENCE`）。退出码 `5` 表示检出运行期有损压缩且没有其他错误；只读任务发生有损压缩时，仅将通过结论 `VERDICT: APPROVE` 降为 `needs_evidence`，已检出的 `VERDICT: REJECT` 否决结论原样保留。主会话在多轮审查中执行**分级收敛纪律**：亲自逐行核对磁盘原文件后，对上述实质缺陷与事实失配执行最小定点修复；对已声明适用边界外的极端外部假设经核实后按文档适用边界说明收束（涉及设计取舍时交用户确认），严禁在多轮复审中对已收敛核心模块无差别反复大改以防引入反向回归。Codex 多步工具流优先采用 `token_count` 与 `response.completed` 单步实测峰值记录 `peak_input_tokens`，缺失单步实测值时回退采用 `turn.completed` 最大单轮累计输入值作为上界（`peak_is_upper_bound = true`）。按[退出码约定](../template/skills/cae-interop/SKILL.md#退出码约定事件流统计与越界回滚)核实执行状态，并在采纳前[复核原文件行号](../template/skills/cae-interop/SKILL.md#回执引用行号与无先验提示词核验)。

<a id="四跨领域五大高频场景实战提示词模板"></a>

## 四、跨领域五大高频场景提示词模板

以下五组提示词模板在 Antigravity、Codex、Claude Code、DeepSeek Harness 与 OpenCode 五客户端通用，先确立普适问题定义、形式前提溯源与构造性验证底线，再按原问题实际附加结构条件触发专项检验。在部署模式要求上，场景 1 与场景 3 的核心规划与反例修复流程依托客户端原生 `/plan`、隔离只读角色及按需 `cae-interop`，在**完整模式**及 **`--runtime-only` 精简模式**下均可直接运行（场景 1 第三步的 `audit-anchors` 静态校验在完整模式下调用 `cae_axioms.py`，在精简模式下调用随 `cae-history` 或 `cae-interop` 部署的 `core.py audit-anchors` 轻量核验，涉及的数值结构细则在完整模式下配合 `cae-numerical`）；场景 2、场景 4 与场景 5 分别加载 `cae-axioms`（需安装 Lean 4.36.0）、`cae-numerical` 与 `cae-writing`，须先采用**完整模式**部署（精简模式下场景 5 仅可单独运行第一步中的 `cae-history` 会话检索与 `core.py audit-anchors` 基准轻量校验）：

### 场景 1：原问题定义、可用信息边界与前提假设确认（原生 `/plan` + 按需 `cae-axioms` 与 `cae-numerical`）

```text
/plan 请先只读浏览当前课题目录与已有技术文档（获批前不修改任何文件），协助确立本课题的问题定义与四节基准：
1. 先明确原问题的目标映射或命题定义、允许调用的输入信息边界（严格隔离训练或校准输入与测试留出集）、未定开放参数，以及直接回到未缩放原问题定义的独立终验判据，不将下游内部工作坐标或正则化松弛代理混作原命题本身。
2. 排查原问题是否实际引入了附加数学结构，仅对真实存在的结构列出前提假设：（a）含不等式约束时，区分无目标函数的约束可行根、一阶 KKT 驻点或最优性问题；（b）含精确有理矩阵或算子恒等式时，明确有理数域检验对象与浮点微扰边界；（c）含参数延拓或连续算子离散化时，分别核对弧长追踪条件，或核对目标分支、两点逆稳定性与物理正则性假设。仅对原问题具有的结构提出要求。
3. 前提确认后，按“一、研究命题与前提假设、二、当前数据批次与基准文件索引、三、工作表示、实现约定与适用边界、四、已否决方案与待抽提反例”四节结构在方案正文中拟定 .cae/project_anchors.md 草案（第二节记录与头部一致的 active_batch_id 及工作区相对文件链接），获批写入临时草稿，经 audit-anchors 静态核验（完整模式调用 cae_axioms.py，--runtime-only 精简模式调用随 cae-history 部署的 core.py）后再替换正式文件。
```

### 场景 2：受限载体下公理相容性与补充子句逐项极小性形式核验（`cae-axioms` + 隔离只读审查角色）

```text
请加载 cae-axioms 技能，对待审形式推导开展基于 Lean 4.36.0 Init 的前提溯源核验，排查隐含假设遗漏或前提自相矛盾：
1. 将抽象公理结构与待证蕴涵关系整理为 ProjectAxioms.lean（定义受限上下文结构体 Ctx、显式前提 Gamma 与目标命题 phi，确保载体与关系谓词真实参与命题耦合；严禁用缺乏目标算子与度量结构的简单离散算术仅以目标领域术语重命名变量充当结构性定理证明）与 Claim.lean，不在 Ctx 中夹带证明项或类型类，不引入三大经典公理之外的自定义公理。
2. 运行 cae_axioms.py audit-claim --axioms ProjectAxioms.lean --claim Claim.lean（必要时显式指定 --project-root .；省略 --axioms 时默认读取 .cae/project_axioms.lean），依次进行语法扫描、隔离重编和内核重放。按优先级报告 claim_status，并说明经典逻辑存在性证明适用的范围，另行核实数值算法的构造性条件。
   claim_status 的优先顺序为 KERNEL_ALARM、LOCK_BROKEN、PREMISES_INCONSISTENT、PROVED 或 REFUTED、PROVED_RELATIVE 或 REFUTED_RELATIVE、INDEPENDENT、NOT_ENTAILED 或 NOT_REFUTED、OPEN。
3. 当前前提不足以推出目标且未否证目标时，可提交 Claim.delta 与条件蕴涵证明 cond_proof。先核对 T0 有界展开语法预检，再核对逐项不可删减反例 delta_t1_1..m、联合相容见证 delta_t2，以及严格充分见证 delta_t3 或必要性证明 delta_nec。
   单独报告 delta_status，取值为 STRICT_SUFFICIENT、EQUIVALENT_MOD_GAMMA、UNWITNESSED 或 REJECTED。未提交 Claim.delta 或触发内核警报、锁定失效、前提矛盾时，该字段为 null。
   请隔离只读审查角色 readonly-auditor（DSH 使用内置只读子代理）对照 echoed_definitions 排查结论前置、语义等价改写或无共享变元拼接。
4. 仅当我确认公理定稿需封版锁定或需外审匿名化时，再提示我将定稿公理保存至 .cae/project_axioms.lean 并在真实交互终端运行 lock-project（lock-project 固定读取课题根目录下的 .cae/project_axioms.lean），或运行 anonymize 执行标识符匿名化。
```

### 场景 3：核心算法或算子实现与最小失败反例先行修复（原生 `/plan` + 按需 `cae-numerical` + 无先验独立只读角色）

```text
/plan 请先只读核对 .cae/project_anchors.md、目标模块源码与现有测试，给出最小修改方案，获批前不修改文件：
1. 失败反例先行：先构造并运行一个可复现的最小失败测试（如代数恒等式或伴随一致性失配、方向导数偏差、原位缓冲区未写满、失败试算步污染已提交状态或退化边界输入），再修改源码；全程禁止删改既有断言、放宽 rtol 与 atol 容差或添加步后人为截断掩盖越界。
2. 明确允许写入的文件白名单与自动验证命令，逐行核对内部工作表示向原问题坐标的还原关系、异常回退状态事务保护与边界条件。
3. 自检通过后，委派无先验独立只读角色（readonly-clean，DSH 使用内置只读子代理；若我点名其他客户端复核则加载 cae-interop 以 --preset clean --audit 调用并用 r6_verify.py 校验引用行号）独立构造最小反例审查；主会话逐处打开原文件核对精确行号与退出码后汇报，严格区分“源码已修改、离线单测已通过、目标环境完整验证已达标”。
```

### 场景 4：原问题独立终验、证据独立性定界与全周期资源评测，按原问题附加结构条件触发专项检验（`cae-numerical`）

```text
请加载 cae-numerical 技能并对照 verification-baseline.md，在课题自身代码库中直接调用原问题定义对当前有效数据批次开展两级构造性计算验证，禁止放宽容差或裁剪不利样本：
1. 第一级普适底线检验：（a）核对输入信息权限与测试留出集零泄漏，直接代入未缩放原问题定义执行独立终验（扣除参考背景基准 q_0 时采用有效跨度归一化，退化平衡态显式给出同量纲特征尺度或直接报告有量纲绝对偏差），核查原位状态事务回退与零步后人为截断；（b）严格界分方程残差与真解误差，核定参考解独立性来源（同算子细化仅证明离散自洽收敛），跨分辨率比较显式声明公共投射算子并核对有向偏差恒等式；（c）在同一洁净节点计量包含探测、失败回退与前处理在内的全周期墙钟耗时与峰值内存，含离线预计算或训练的方法分项报告离线成本、单次在线成本与盈亏平衡查询次数阈值 N*（仅当 T_online < T_ref 时存在有限阈值），含随机或非结合并行归约的算法固定种子报告含最坏值在内的多次独立运行分布。
2. 第二级按原问题实际附加结构条件触发（未引入该结构时跳过）：（a）不等式约束问题严格区分无目标函数约束可行根、约束规范与一阶 KKT 驻点、局部或全局最优性：有目标函数时按随约束乘正常数同比例缩放的正特征尺度无量纲化提取近活跃集（空近活跃集单独按无活跃约束内点退化处理），对约束规范依次核验近活跃约束数量不超过原变量维数、逐条非零梯度、行单位化雅可比满行秩及相对最小奇异值比例（结合满行秩排查如 u >= 0, 2u >= 0 共线重复约束导致非零奇异值比仍为 1 但实际秩亏的情形，且明确 LICQ 仅为局部最优满足一阶 KKT 的充分约束规范而非最优性必要条件），对一阶 KKT 驻点独立检验原始可行性、拉格朗日驻点残差、互补松弛与对偶乘子非负，再由临界锥二阶充分条件或原始不等式凸规划（或由独立对偶下界配合原始可行目标与对偶下界间隙为零以精确证明全局最优，或在既定容差内验证并报告原始对偶间隙以确认数值全局最优）确认最优性；（b）含精确有理代数结构时按对象在精确有理数域（如 Python fractions.Fraction）分别检验：有理对称半正定双线性型矩阵检验精确对称性、各步主元非负及当前舒尔补矩阵 S^(k) 上 LDL^T 零主元所在行列剩余元素全零条件，求积权核验符号、总和与矩恒等式，分部求和算子核验对称正定范数矩阵 H 及 Q = H D 满足 Q + Q^T = B 边界矩阵恒等式，并结合浮点微扰双向边界检验；（c）参数延拓问题按单调有向弧长 s 联合监测控制参数对弧长 s 的导数变号与原问题雅可比最小奇异值趋零识别折叠点，并严格区分简单分岔监测加密与分岔分支确认：联合监测相邻步增广雅可比行列式变号、行列式绝对值不超过阈值或当前步最小奇异值近零，任一条件触发均须加密弧长步二分定位奇异候选点（无变号近零触发时二分收缩至最小步长下限或区间容差即停止，若行列式全程未变号且最小奇异值仅取严格正局部极小值则记为非奇异陡峭区；避免大步长跨过如 diag(s, 1) 在采样端点最小奇异值仍为 1 的行列式变号点），定位后还须通过切空间或零空间扰动切换并在未缩放原方程上核实确实存在相交的不同解分支（避免将如 F(u, mu) = u(u^2 + mu^2) = 0 在原点雅可比奇异但实数域仅单一解支 u = 0 的孤立奇异点误判为分岔）；（d）连续算子离散化问题分离代数求解误差与离散截断误差，在进入渐近区的至少 3 套严格单调细化序列上采用不落入主导截断误差算子零空间的参考解检验收敛阶，仅当控制方程本身含守恒律、凸不变域、多相传质参考零点或薄耗散层与零耗散奇异面区分时报告对应物理量。
```

### 场景 5：跨会话历史检索与按证据层级签发的技术学术写作（`cae-history` + `cae-writing` + 隔离只读审查角色）

```text
请先加载 cae-history 技能只读回溯本课题近期跨客户端会话记录，再加载 cae-writing 技能协助起草或审校技术文档、学术文稿与审稿回复信：
1. 执行 cae_history.py status 核对本机归档、检索索引与可选云盘同步状态。按实际起点运行 since --after 2026-12-01 --cwd . --with-user-turns 遍历时间窗会话摘要：若返回 next_cursor 非空，传入 --cursor <上一页的 next_cursor> 继续翻页，并逐会话检查 omitted_turns 与 truncated，回查归档正文核实被省略或截断的发言。需按关键词定位特定记录时另行运行 search "<关键词>"（可配合 --project、--client、--since、--until、--limit）获取全文检索匹配记录列表（search 返回匹配记录列表，不含 since 的会话翻页游标 next_cursor 与 omitted_turns 字段）。汇总前提变更、当前有效数据批次与已否决方案；若我要求更新 .cae/project_anchors.md，先生成草稿并通过 audit-anchors 校验后再提请替换。
2. 成稿前先核定唯一有效批次 active_batch_id 与前提数据事实单：锁定全文一符一义符号与量纲表，严格按各层已证实证据签发结论（形式核验仅签发显式前提下的经典演绎结论，同算子细化不签发真解确认，一阶驻点不签发局部或全局最优），定量实验按原问题实际结构对照 cae-numerical 披露对应指标与源码行号。
3. 按目标体裁规范（软件技术文档、中英文期刊、专著、结题报告或审稿回复）独立上下文成稿，严格遵守 prose-baseline.md 专业书面语（顶层概览与通用模板先陈述普适逻辑主线，不越级罗列具体学科名录与局部机制清单）；回复审稿意见时忠实复原评审原意，准确区分逻辑推导或核心不变量实质缺陷、显式简化前提下的合理近似、以及公式图表排版笔误。
4. 初稿完成后由隔离只读审查角色（readonly-auditor，DSH 使用内置只读子代理）逐项回查原公式、原始实验记录、有效数字与图表编号，复核隐私脱敏与署名合规边界，列明已核实范围与未决事项。
```

## 五、形式化前提溯源、构造性计算验证规范与课题基准更新

![形式化公理与推导前提核验流程图](assets/axiom-machine-panorama.svg)

- **形式化公理与推导前提溯源（`cae-axioms`）**：在课题 `ProjectAxioms.lean` 与 `Claim.lean` 上运行 `cae_axioms.py audit-claim` 完成隔离沙盒重编、受限 `Ctx` 文法与 `ND(c)` 非退化模型校验、矛盾阻断优先序诊断及已提交补充子句逐项不可删减性分级；定稿公理置于 `.cae/project_axioms.lean` 后在真实交互终端运行 `lock-project`（固定读取 `.cae/project_axioms.lean`）建立工作区外五文件锁定摘要；外审前运行 `anonymize` 执行标识符一对一匿名化并重编校验。详细流程见[形式化前提核验器使用说明](axiom-machine-guide.md)。
- **两级构造性计算验证规范（`cae-numerical`）**：不提供脱离课题代码的独立验证脚本，要求在课题自身代码库中直接调用原问题定义完成第一级普适终验、证据独立性定界与全周期资源计量，并仅按原问题实际附加数学结构条件触发第二级专项检验（由相容阶推导真解逼近阶须同时核实目标分支定位、相应代数求解残差阶与一致两点逆 Lipschitz 下界），详见[构造性计算验证参考手册](../template/skills/cae-numerical/references/verification-baseline.md)。
- **依据证据层级撰写技术与学术文稿（`cae-writing`）**：遵循“核心问题提纲 → 前提与数据事实清单 → 独立上下文连贯成稿”流程，锁定唯一有效批次 `active_batch_id`，根据证据限定结论的适用范围并对照 `cae-numerical` 披露实验指标。
- **会话历史归档与检索（`cae-history`）**：按[私人历史库指南](private-history.md)维护本机脱敏归档、全文索引与可选私人云盘同步。安装器在 Antigravity、Codex 与 Claude Code 中常驻注册 `Stop` 事件；钩子触发后先排除子代理、转录读取失败与注入响应，与命令行统一按 `UGUARD_HISTORY_STATE_DIR`、`CAE_HISTORY_HOME`、平台默认历史状态目录的顺序解析状态路径（命令行另支持最高优先级的显式 `--state-dir`），读取 `config.json` 确认 `enabled: true` 后异步启动 `cae_history.py on-stop`（完整历史库初始化校验在 `on-stop` 进程内执行），采集当前会话（含同一 Codex 会话相邻分片）、当前 Antigravity 会话关联的 `brain` 规划文档与 Swarm 看板计划以及匹配项目候选基准文件（当前会话分片合计严格超过 `8 MiB` 时延后至 `sync`，候选基准文件仍独立归档）。跨客户端会话遍历、Codex `plans/*.md` 计划文件、已登记课题新旧回执目录扫描以及只读数据库快照边界详见[私人历史库指南](private-history.md)与[恢复清理协议](architecture-and-hooks.md#会话恢复回执去重与外部状态清理协议)。查询前先运行 `status` 核对 `local_capture_ok`、`local_index_ok` 与 `cloud_sync_status`；`since` 仅遍历会话记录（规划附件与回执需另行回查），仅 `--after` 为必填参数，`--limit` 取值 `1` 至 `200`（默认 `30`，无匹配返回 `0` 条），采用左闭右开时间窗（纯日期 `--until` 含指定日期全天）并按窗内最新活动时间降序排列。首页省略 `--cursor`，续页传入上一页 `next_cursor`（游标绑定时间窗与筛选条件，续页可调整 `--limit`，修改 `--with-user-turns` 等筛选选项返回 `invalid_cursor`）。

### 课题基准文件按需更新流程

新开会话与压缩恢复钩子仅单向只读加载课题基准文件，日常对话绝不在后台静默改写研究命题、前提假设或数据批次（更新课题基准文件亦不影响工作区外的五文件公理锁定摘要，无需重新运行 `lock-project`）。仅当用户明确要求整篇修订课题基准文件时，按以下五步执行：

1. **固定截止时刻、同步归档状态并遍历会话摘要**。先记录待整理的带时区截止时刻 `scan_until`（若已先执行 `sync`，须取早于本次 `sync` 启动且覆盖已归档范围的带时区时刻作为 `scan_until`，防止 `sync` 执行期间的新增发言落入未索引空窗而被永久跳过）。随后执行 `sync` 同步各端未归档记录，确认本次 `sync` 输出的 `status` 为 `"ok"` 且异常计数字段 `issues` 为空对象 `{}`（`warnings` 属于 `status` 命令输出字段；若本次 `sync` 返回 `"partial"` 或 `issues` 非空，即使进程退出码为 `0` 且 `status` 的本机采集与检索索引两项布尔状态及云盘同步枚举状态均正常，补齐前亦不得推进 `last_reorganized_at`），再用 `status` 核查本机采集与检索索引两项布尔状态（`local_capture_ok`、`local_index_ok` 均为 `true`）及云盘同步枚举状态（`cloud_sync_status` 为 `"ok"` 或纯本机模式的 `"unconfigured"`，且 `warnings` 告警字段为空对象 `{}`，注意区分 `since` 返回的提示列表 `notes`；未解除时保留原时间戳）。用 `since` 固定时间窗和筛选条件，按时间窗内最新活动时间倒序查询；每页成功后，若 `next_cursor` 非空，则保持相同时间窗与筛选选项传入 `--cursor <next_cursor>` 继续查询。逐个检查会话的 `omitted_turns` 和 `truncated`，对省略或截断的发言回查归档正文（另行核对提问工具多题答复、`brain` 规划文档、Antigravity 2.0 Swarm 看板计划与 Codex `plans/*.md` 附件），并结合工作区外本机状态目录的子任务回执核实关键前提与验证决定。

   ```powershell
   $scanUntil = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
   <Python3.14路径> -B -X utf8 "<客户端配置目录>/skills/cae-history/scripts/cae_history.py" sync
   <Python3.14路径> -B -X utf8 "<客户端配置目录>/skills/cae-history/scripts/cae_history.py" status
   <Python3.14路径> -B -X utf8 "<客户端配置目录>/skills/cae-history/scripts/cae_history.py" since --after "<上次 last_reorganized_at>" --until $scanUntil --cwd . --with-user-turns --limit 30
   ```

2. **四类记录归类整理**：将增量讨论与验证回执分为四类：（a）剥离课题私有路径与批次号后的一般形式命题或反例（可单独整理为 `.lean` 形式化文件）；（b）归入 `.cae/project_anchors.md` 对应四节的课题基准（第一节原命题与前提假设同第三节内部工作表示及实现约定严格分离）；（c）已被新批次或新结论取代的旧记录；（d）继续保持开放的未定参数。
3. **整篇起草临时草案**：按新默认通用四节模板整篇写出 `.cae/project_anchors.draft.md`，不在原文件尾部追加临时补丁小节，核对旧条目保留、替换或移入第四节的去向，确认第二节有效批次标识与文件头 `active_batch_id` 一致。
4. **静态结构与文件链接检查**：完整模式调用已部署于客户端配置目录（或本配置仓库 `runtime/axioms/cae_axioms.py`）的静态检查器，运行期历史脚本仅依赖 L0 `core.py` 而不依赖 `cae-axioms`，故 `--runtime-only` 精简模式未部署 `cae-axioms` 时直接调用随 `cae-history`（或 `cae-interop`）一并部署的 `core.py audit-anchors`（附加 `2,020 B` 恢复截断阈值告警）；两类检查器均自动核验草案四节标题结构、头部元数据与第二节本地相对文件链接，其余章节若含链接需人工核对：

   ```powershell
   # 完整模式（已安装 cae-axioms）
   <Python3.14路径> -B -X utf8 "<客户端配置目录>/skills/cae-axioms/scripts/cae_axioms.py" audit-anchors --file .cae/project_anchors.draft.md --repo-root .
   # --runtime-only 精简模式（调用随 cae-history 部署的 L0 core.py，无需 cae-axioms）
   <Python3.14路径> -B -X utf8 "<客户端配置目录>/skills/cae-history/scripts/core.py" audit-anchors --file .cae/project_anchors.draft.md --repo-root .
   ```

5. **用户审定与时间戳更新**。仅在以下完整性条件均满足且获用户明确批准推进时间戳时，先将草案头部的 `last_reorganized_at` 更新至 `scan_until` 并再次通过第四步 `audit-anchors` 静态校验，向用户展示四节改动与检查退出码后，再原子替换正式 `.cae/project_anchors.md`（若任一完整性条件未满足，须保留原 `last_reorganized_at` 时间戳）：
   - 满足第一步的 `sync` 无异常与 `status` 就绪条件（即本次 `sync` 无部分失败或异常计数，本机采集与检索索引两项布尔状态及云盘同步枚举状态均就绪，且 `status` 返回的 `warnings` 告警字段为空对象 `{}`，未解除时保留原时间戳）。
   - `since` 查询满足以下两类并列合法条件之一：（a）存在匹配会话时，每页均返回 `status: ok`，末页 `next_cursor` 为 `null`、`omitted_sessions` 为 `0`，且已回查核实被省略或截断的相关发言；（b）首页无匹配会话时，返回 `status` 与 `reason` 均为 `no_match` 且 `total_matched` 为 `0`。遇到 `index_missing`、`index_unreadable` 等错误时，即使游标为空且剩余会话数为 `0`，仍须保留原时间戳。

### 多设备离线包（`git bundle`）与双侧配置同步规程

在多台研发设备之间同步本配置仓库与五客户端受管配置时，统一采用 Git 离线包传递提交历史（目标设备默认以 `--no-tags` 仅拉取 `refs/heads/main` 分支提交，确需同步发布标签须先经该设备用户批准），并在目标设备独立运行安装器部署。私人云盘仅可用于中转离线包文件与 `cae-history` 历史归档目录，严禁使用云盘直接同步配置仓库 `.git/` 目录以及任何客户端全局或项目级配置目录（`.gemini/`、`.codex/`、`.claude/`、`.dsh/`、`.config/opencode/`、`.opencode/`）。

1. **主维护机导出并校验离线包**：默认仅导出公开主分支 `refs/heads/main`（使用完整分支引用以消除同名本地标签歧义，或仅附加经 `git tag -l` 逐一核实确属公开版本的显式标签引用 `refs/tags/<标签名>`，切勿盲目传入 `--tags`，以免将全部本地私有标签及其可达未公开提交一并打包），导出前须确认工作树洁净、`refs/heads/main` 分支与显式公开标签可达历史不含任何敏感信息，随后导出离线包并计算 SHA-256（安全散列算法第 2 代 256 位）摘要（Linux 与适用于 Linux 的 Windows 子系统，即 Windows Subsystem for Linux，简称 WSL，使用 `sha256sum` 计算），将预期摘要通过独立可信渠道传递给目标设备：

   ```powershell
   $ErrorActionPreference = "Stop"
   $dirtyLines = @(git status --porcelain --untracked-files=all)
   if ($LASTEXITCODE -ne 0) { throw "Git 命令失败: $LASTEXITCODE" }
   if ($dirtyLines.Count -ne 0) { throw "工作树存在未提交修改或未跟踪文件，请先核查清理或提交后再导出离线包" }
   git bundle create "<离线传递目录>\uguard-latest.bundle" refs/heads/main
   if ($LASTEXITCODE -ne 0) { throw "Git 命令失败: $LASTEXITCODE" }
   git bundle verify "<离线传递目录>\uguard-latest.bundle"
   if ($LASTEXITCODE -ne 0) { throw "Git 命令失败: $LASTEXITCODE" }
   Get-FileHash -LiteralPath "<离线传递目录>\uguard-latest.bundle" -Algorithm SHA256
   ```

2. **第二台设备校验、拉取并预演部署**：目标设备先核对离线包 SHA-256 摘要与独立可信渠道传递的预期摘要完全一致。因 Git 2.x 要求在 Git 仓库目录内运行 `git bundle verify`（在非 Git 目录直接运行会返回退出码 `1`），需区分本地是否已有配置仓库副本执行命令，并逐条核对每一步 Git 命令退出码均为 `0` 及目标提交哈希一致（下方脚本按默认标准 40 位十六进制 SHA-1 提交标识匹配 `refs/heads/main`，默认以 `--no-tags` 按显式完整引用拉取分支提交，确需同步发布标签时须先经该设备用户批准）。随后先执行零写入安装预演（Linux 与 WSL 使用 `bash ./install.sh`，单侧独立检查附加 `--local-only`，无需形式核验与计算写作规范技能的环境可附加 `--runtime-only`）：
   - **本地已有配置仓库副本时**（在既有配置仓库根目录执行，切换分支与快进合并前先校验工作树洁净）：

   ```powershell
   $ErrorActionPreference = "Stop"
   $bundle = (Resolve-Path -LiteralPath "<离线传递目录>\uguard-latest.bundle").Path
   $expectedSha256 = "<独立可信渠道传递的预期SHA256>"
   if ((Get-FileHash -LiteralPath $bundle -Algorithm SHA256).Hash -ne $expectedSha256) { throw "离线包 SHA-256 校验失败" }
   $dirtyLines = @(git status --porcelain --untracked-files=all)
   if ($LASTEXITCODE -ne 0) { throw "Git 命令失败: $LASTEXITCODE" }
   if ($dirtyLines.Count -ne 0) { throw "本地配置仓库工作树含未提交改动，请先核查清理后再导入预演" }
   git bundle verify $bundle
   if ($LASTEXITCODE -ne 0) { throw "Git 命令失败: $LASTEXITCODE" }
   $headLines = @(git bundle list-heads $bundle)
   if ($LASTEXITCODE -ne 0) { throw "Git 命令失败: $LASTEXITCODE" }
   $bundleMain = $headLines | ForEach-Object {
       if ($_ -match '^([0-9a-f]{40})\s+refs/heads/main$') { $Matches[1] }
   } | Select-Object -First 1
   if (-not ($bundleMain -match '^[0-9a-f]{40}$')) { throw "读取离线包 refs/heads/main 提交失败" }
   git fetch --no-tags $bundle "refs/heads/main:refs/remotes/bundle/main"
   if ($LASTEXITCODE -ne 0) { throw "Git 命令失败: $LASTEXITCODE" }
   $fetchedMain = ([string](git rev-parse --verify "refs/remotes/bundle/main")).Trim()
   if ($LASTEXITCODE -ne 0 -or ($fetchedMain -ne $bundleMain)) { throw "refs/remotes/bundle/main 与离线包目标提交不一致" }
   git checkout main
   if ($LASTEXITCODE -ne 0) { throw "Git 命令失败: $LASTEXITCODE" }
   git merge --ff-only "refs/remotes/bundle/main"
   if ($LASTEXITCODE -ne 0) { throw "Git 命令失败: $LASTEXITCODE" }
   $headCommit = ([string](git rev-parse --verify HEAD)).Trim()
   if ($LASTEXITCODE -ne 0 -or ($headCommit -ne $bundleMain)) { throw "本地分支领先或未与离线包目标提交一致，请人工复核" }
   .\install.ps1 --full-scan
   .\install.ps1 --audit-upgrade
   .\install.ps1 --app all --dry-run --yes
   ```

   - **首次接入且本地尚无配置仓库副本时**（先解析离线包绝对路径并在新建的随机独占临时校验目录内完成 `bundle verify` 与 `main` 目标提交哈希提取，校验通过或中止时仅清理已新建的校验目录；随后初始化目标目录，同样以 `--no-tags` 仅拉取 `refs/heads/main` 而不导入离线包中的历史标签，检出 `main` 分支并核对 `HEAD` 提交一致）：

   ```powershell
   $ErrorActionPreference = "Stop"
   $bundle = (Resolve-Path -LiteralPath "<离线传递目录>\uguard-latest.bundle").Path
   $expectedSha256 = "<独立可信渠道传递的预期SHA256>"
   if ((Get-FileHash -LiteralPath $bundle -Algorithm SHA256).Hash -ne $expectedSha256) { throw "离线包 SHA-256 校验失败" }
   $tmpVerify = Join-Path ([System.IO.Path]::GetTempPath()) ("uguard-verify-" + [guid]::NewGuid().ToString("N"))
   $created = $false
   $bundleMain = ""
   New-Item -ItemType Directory -Path $tmpVerify -ErrorAction Stop | Out-Null
   $created = $true
   try {
       git -C $tmpVerify init
       if ($LASTEXITCODE -ne 0) { throw "Git 命令失败: $LASTEXITCODE" }
       git -C $tmpVerify bundle verify $bundle
       if ($LASTEXITCODE -ne 0) { throw "Git 命令失败: $LASTEXITCODE" }
       $headLines = @(git -C $tmpVerify bundle list-heads $bundle)
       if ($LASTEXITCODE -ne 0) { throw "Git 命令失败: $LASTEXITCODE" }
       $bundleMain = $headLines | ForEach-Object {
           if ($_ -match '^([0-9a-f]{40})\s+refs/heads/main$') { $Matches[1] }
       } | Select-Object -First 1
       if (-not ($bundleMain -match '^[0-9a-f]{40}$')) { throw "读取离线包 refs/heads/main 提交失败" }
   } finally {
       if ($created -and (Test-Path -LiteralPath $tmpVerify)) {
           Remove-Item -LiteralPath $tmpVerify -Recurse -Force
       }
   }
   New-Item -ItemType Directory -Path "<目标目录>" -ErrorAction Stop | Out-Null
   Set-Location -LiteralPath "<目标目录>"
   git init
   if ($LASTEXITCODE -ne 0) { throw "Git 命令失败: $LASTEXITCODE" }
   git fetch --no-tags $bundle "refs/heads/main:refs/remotes/bundle/main"
   if ($LASTEXITCODE -ne 0) { throw "Git 命令失败: $LASTEXITCODE" }
   git checkout -B main "refs/remotes/bundle/main"
   if ($LASTEXITCODE -ne 0) { throw "Git 命令失败: $LASTEXITCODE" }
   $clonedHead = ([string](git rev-parse --verify HEAD)).Trim()
   if ($LASTEXITCODE -ne 0 -or ($clonedHead -ne $bundleMain)) { throw "新仓库 HEAD 与离线包 main 提交不一致" }
   .\install.ps1 --full-scan
   .\install.ps1 --audit-upgrade
   .\install.ps1 --app all --dry-run --yes
   ```

   预演阶段（`--dry-run`）返回的 `backup_dir` 为 `null`，仅核对待写入文件、按历史哈希匹配的待清理旧文件与保留的用户文件；获本机用户批准执行正式部署后，若发生既有受管文件替换，安装器将生成实际备份目录，须一并核对正式部署返回的 `backup_dir` 以及部署后的 `--audit-upgrade` 与 `--full-scan` 复核结果（若预演附加了 `--runtime-only` 或 `--local-only`，正式部署 `--app all --yes` 与部署后 `--audit-upgrade`、`--full-scan` 须保持相同选项）：

   ```powershell
   .\install.ps1 --app all --yes
   .\install.ps1 --audit-upgrade
   .\install.ps1 --full-scan
   ```

3. **接入同一私人历史库**：部署检查通过后，按[私人历史库指南第二节](private-history.md#二首次接入与多设备校验)的 `init --dest "<私人云盘上级目录>" --device <设备名> --expect-library-sha256 "<主设备核实的摘要>"` 步骤接入同一私人云盘历史库；若目标设备首次初始化纯本机历史检索，须同时省略 `--dest` 与 `--expect-library-sha256`（当本机已有云盘配置时，后续运行 `init` 仅省略 `--dest` 会沿用既有同步目录）。需要定时补扫时，按[第三节](private-history.md#三日常同步全量回填关键词检索与定时补扫)按需注册定时采集任务。
4. **隐私与审批边界**：按上述限定仅导出已核实的公开 `main` 分支（或附加经核实的显式公开版本标签，不传 `--tags`）时，离线包仅包含对应公开引用可达的版本库提交历史，不含本机凭据、`*.local.*` 私有覆盖文件或课题计算数据；在任何设备上写入全局配置目录、修改 `fleet_profile.json`、拉取远端标签或调整系统定时任务均须先获该设备用户明确批准。

### 上游客户端升级与配置仓库两级元更新规程及提示词模板

本配置仓库的更新维护按变更来源分为两级，严格区分日常配置同步与上游客户端版本迭代后的参数及模型表校准：

- **第一级（日常拉取配置仓更新或多设备 `git bundle` 离线包同步）**：当仅同步本配置仓库自身日常提交（上游五客户端与辅助工具未发生版本升级，且无需调整 `fleet_profile.json` 模型配置表或命令行参数适配源码）时，已配置远端上游分支的仓库执行 `git pull --ff-only --no-tags`（默认不自动拉取远端标签，确需同步发布标签须先经本机用户批准），通过离线包首次初始化且未配置远端 `origin` 的隔离设备继续沿用上一小节既有仓库离线包导入脚本同步更新；依次执行只读环境与差异核查（`.\install.ps1 --full-scan` 与 `.\install.ps1 --audit-upgrade`）及零写入安装预演（`.\install.ps1 --app all --dry-run --yes`，此时 `backup_dir` 为 `null`）。获本机用户批准并按一致范围选项执行正式部署 `.\install.ps1 --app all --yes` **之后**，按下方第二级元更新第四步逐项核对部署后 `--audit-upgrade` 与同部署范围 `--full-scan` 结果即可完成。
- **第二级（上游五客户端或辅助工具版本迭代后的“软件升级 + 参数与模型表校准”四步元更新）**：当 Antigravity、Codex、Claude Code、DeepSeek Harness（DSH）、OpenCode 或 CC Switch 发生版本升级，或需校准 `fleet_profile.json` 模型配置表与命令行无头隔离参数时，按以下四步完成校准与双侧同步：

1. **运行全量只读环境核查（`--full-scan` 六板块诊断）**：在配置仓库根目录执行只读核查（Linux 与 WSL 使用 `bash ./install.sh --full-scan`；附加 `--offline` 时跳过公开源联网版本查询，但本机仍调用已安装的客户端 CLI 枚举可用模型；单侧独立检查附加 `--local-only`，精简模式部署核查同步附加 `--runtime-only`），全程对宿主机外部配置文件与 SQLite 数据库保持零写入：

   ```powershell
   .\install.ps1 --full-scan
   .\install.ps1 --full-scan --offline --local-only
   ```

   输出 JSON 涵盖以下六大只读诊断板块：

   | 诊断板块 | 核心核查对象与关键输出字段 |
   | --- | --- |
   | `version_comparisons` | 结合 `summary.multiple_cli_installations` 与 `summary.cross_side_version_lags`（有公开基线版本时以其为下限判定跨侧滞后；离线或无公开基线使版本状态为 `unknown` 时直接比较双侧已安装版本），比对 Windows 与 WSL 双侧五端 CLI、桌面应用、IDE 扩展及 CC Switch 相对官方固定 HTTPS 发布源的版本状态、跨侧滞后与同侧多副本二进制冲突。 |
   | `cc_switch_audit` | 经只读临时 SQLite 快照核查 CC Switch 数据库结构版本、双侧激活卡片模型与 MCP 服务启用集合差异。 |
   | `agent_config_audit` | 检查各端自动压缩余量、单次输出上限、自定义兼容端点子代理槽位、`[1m]` 后缀一致性与 Codex 已废弃或已移除特性标志。 |
   | `adaptation_audit` | 实机调用各端 `--help`（含 `codex exec --help`、`dsh --profile headless --help`、`opencode run --help`），仅在 `Usage`、选项与子命令声明区核查必需标志兼容性（`breaking_flag_changes`）、废弃提示（`deprecated_flag_signals`）与新增特性信号（`new_capability_signals`）；跨侧联动 WSL 时严格要求跨侧返回显式布尔值 `adaptation_ok: true`。 |
   | `llm_recommendations` | 调用本机 `agy models`、`codex debug models`、`opencode models` 枚举现役模型并对比本机配置与 `fleet_profile.json`，生成未收录型号登记建议（`register_discovered_models` 最多列出前 `20` 项，完整列表载于 `unregistered_local_models`）、实机已枚举但本机发现目录未覆盖型号核对（`reconcile_missing_live_cli_models` 列出全部未覆盖型号）、完整枚举（`discovery_completeness` 为 `"complete"`）时判定的静态表陈旧型号清理（`prune_stale_profile_models`）及上下文窗口差异同步（`sync_model_context_windows`）四类建议（均固定标记 `requires_user_approval: true`，须获用户批准；当 Antigravity 启用 `api_url_override` 等自定义接口覆盖即 `api_override_active: true` 时，`agy_api_override_filtered` 置为 `true` 并跳过 Antigravity 的未收录型号登记与上下文窗口差异建议）。 |
   | `upgrade_audit` | 零写入分列各客户端已部署受管文件差异、按历史哈希匹配的计划清理文件（`planned_deletions`）与保留的用户修改文件（`preserved_user_files`）。 |

2. **获批按官方固定渠道升级双侧滞后软件并重新扫描确认消除**：向本机用户汇总滞后软件清单、多副本冲突路径与配置告警，获明确批准后通过各软件官方固定发布渠道同步升级 Windows 与 WSL 双侧滞后软件并清理冗余旧版二进制副本。随后重新运行 `.\install.ps1 --full-scan`，确认跨侧版本滞后、同侧多副本二进制冲突与待更新项均已消除且已覆盖预期环境（具体 JSON 核查字段见第四步）。
3. **区分本机私有覆盖与配置仓库公共基线演进**：个人本机的默认模型选型规则与窗口参数覆盖写入客户端配置目录下的 `skills/cae-interop/fleet_profile.local.json`（归属与保留规则见[第二章可用模型核对与数据保密边界](#可用模型核对与数据保密边界)），无需改动仓库文件。若上游新版引入命令行标志变更、新增无头隔离能力或公共模型目录变化需演进仓库基线，先在实机完成新版 CLI `--help`（含 `codex exec --help`、`dsh --profile headless --help`、`opencode run --help`）与默认用户配置下的真实无头事件流兼容性测试。获用户批准后按 Schema v2 校准 `template/skills/cae-interop/fleet_profile.json`，实测同步更新 `runtime/l2_interop/peer_overlays.py`、`runtime/l3_meta/evolve.py` 与 `runtime/l3_meta/evolve_help.py`，紧凑补齐表驱动单元测试，并保持除 `CHANGELOG.md` 外的受管源码单文件 `<= 120 KiB`、全局规则 `<= 2,560` B、根目录 `AGENTS.md <= 3,584` B。随后委派无先验独立只读角色 `readonly-clean` 开展反例审查并由主会话复核原文件行号，最后完整通过 `install.py --verify-charter`、`install.py --export-panorama --check`、`runtime/axioms/cae_axioms.py verify`、`runtime/axioms/cae_axioms.py audit-lean --run-lean`、`runtime/axioms/cae_axioms.py export-panorama --check`、L2 自检、`tests/check_test_equivalence.py --self-test`（涉及测试重构时，另行作为独立命令单独运行 `tests/check_test_equivalence.py --base <基准提交> --candidate . --skip-mutations`——`check_test_equivalence.py` 统一附加 `--skip-mutations`，并由 `tests/run_mutation_gate.py --assert-zero-survivors` 独立执行一次 14 项变异校验，切勿将双树核验与 `--self-test` 合并为同一条命令）、全套标准库单元测试及 `tests/run_mutation_gate.py --assert-zero-survivors`。
4. **零写入预演、双侧五端重装同步与一致性复核**：先运行零写入安装预演（`--dry-run` 时 `backup_dir` 为 `null`），核对待写入文件、计划清理旧文件与保留文件清单：

   ```powershell
   .\install.ps1 --app all --dry-run --yes
   ```

   获本机用户批准后执行双侧五客户端同步重装，随后运行 `--audit-upgrade` 核查 JSON 字段 `summary.dual_side_aligned: true`（单侧 `--local-only` 或纯 Linux 环境核查 `summary.all_aligned: true`，且各客户端 `drift_files` 为空；若预演附加了 `--runtime-only` 或 `--local-only`，正式重装、`--audit-upgrade` 与末次 `--full-scan` 均须沿用一致的范围选项）。最后按相同范围选项运行 `--full-scan`，同时确认目标客户端 `environments[].clients.<客户端>.installed: true`、`adaptation_audit.clients.<客户端>.cli_inspected: true`、`adaptation_audit.ok: true`、`summary.environments_checked` 覆盖预期环境，`summary.cross_side_version_lags`、`summary.multiple_cli_installations` 与 `summary.updates_available` 均为空列表，且 `version_comparisons` 中目标组件的 `status` 不得为未核实的 `"unknown"`（离线或上游源不可达导致 `"unknown"` 时须显式列为待核实项；双侧验收时须另在 WSL 侧运行 `bash ./install.sh --full-scan --local-only` 取得 WSL 逐客户端 `adaptation_audit.clients.<客户端>.cli_inspected: true` 结果，精简模式部署时同步附加 `--runtime-only`，不可仅凭顶层 `adaptation_audit.ok: true` 跳过逐端确认；下列示例对应默认双侧完整部署范围）：

   ```powershell
   .\install.ps1 --app all --yes
   .\install.ps1 --audit-upgrade
   .\install.ps1 --full-scan
   ```

在任一已配置客户端打开本配置仓库执行第二级元更新校准时，可直接复用以下通用提示词模板：

```text
/plan 请在当前配置仓库根目录协助执行上游五客户端升级后的环境核查与配置仓库元更新校准（获批前不修改宿主机全局配置目录、不改写 fleet_profile.json、不执行 git push 或创建发布标签）：
0. 主会话统筹与分片边界：主会话专注现场核查、方案统筹、短分片调度与磁盘原文件精确行号及退出码复核；凡大文件或跨模块源码修改、重型编译与回归测试或超过 2 轮未收敛的调试，统一按 AGENTS.md 规定的净窗口比例、原始字节、单轮并发与单份回执体积上限拆分为互不重叠短分片委派子代理执行，不在主会话直接循环试改大文件或直读长篇原始日志。
1. 第一阶段（只读全量核查与软件升级）：全程沿用我选定的部署范围选项（单侧环境附加 --local-only，精简模式部署同步附加 --runtime-only），运行 .\install.ps1 --full-scan（Linux 与 WSL 运行 bash ./install.sh --full-scan，附加所选范围选项），按 docs/workflow-guide.md 两级元更新第一步汇总六板块只读诊断结果。列出待升级滞后客户端或辅助工具清单及官方固定升级渠道，待我批准后完成软件升级及多副本清理，并全程沿用我选定的部署范围选项（单侧环境附加 --local-only，精简模式部署同步附加 --runtime-only）重新运行 --full-scan 确认跨侧版本滞后、同侧多副本冲突与待更新项均已消除且已覆盖预期环境。
2. 第二阶段（新版命令行无头流实测、基线校准与无先验审查）：针对升级后的客户端，实机验证新版 CLI --help 与默认用户配置下的最小无头事件流兼容性，区分仅写入本机未受管 fleet_profile.local.json 的私有覆盖和需纳入仓库的公共基线变更。获批调整仓库基线时，按最小失败反例先行原则同步校准 runtime/l2_interop/peer_overlays.py、runtime/l3_meta/evolve.py、runtime/l3_meta/evolve_help.py 与 template/skills/cae-interop/fleet_profile.json（Schema v2），紧凑补齐表驱动单元测试，严守 AGENTS.md 与 install.py --verify-charter 规定的单文件体积与规则字节上限；随后委派无先验独立只读角色 readonly-clean（DSH 使用内置只读子代理）开展反例审查，由主会话打开原文件逐行核对行号与退出码。
3. 第三阶段（三环境验收、预演部署与发布前暂停待批）：在同一候选快照下，依次在 Windows 宿主机、WSL 或 Linux 环境以及洁净临时沙盒完整通过 install.py --verify-charter、install.py --export-panorama --check、runtime/axioms/cae_axioms.py verify、runtime/axioms/cae_axioms.py audit-lean --run-lean、runtime/axioms/cae_axioms.py export-panorama --check、L2 自检、tests/check_test_equivalence.py --self-test（涉及测试重构时另行独立运行 tests/check_test_equivalence.py --base <基准提交> --candidate . --skip-mutations，check_test_equivalence.py 统一附加 --skip-mutations，并由 tests/run_mutation_gate.py --assert-zero-survivors 独立执行一次 14 项变异校验）、全量标准库单元测试及 tests/run_mutation_gate.py --assert-zero-survivors。验收通过后全程沿用我选定的部署范围选项（如单侧环境附加 --local-only、精简模式附加 --runtime-only，避免在单侧或精简环境误执行双侧完整重装）：先运行 .\install.ps1 --app all --dry-run --yes（附加所选范围选项）核对待写入、待清理与保留文件清单，获批后按一致范围选项执行 .\install.ps1 --app all --yes 重装，并按 docs/workflow-guide.md 两级元更新第四步以相同范围选项逐项核对 --audit-upgrade 与 --full-scan。全部核验通过后暂停操作并汇报结果，在执行 git push 或创建发布标签前等待我明确批准。
```
