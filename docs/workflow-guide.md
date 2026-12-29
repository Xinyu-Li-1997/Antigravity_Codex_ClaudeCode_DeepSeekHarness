# 日常研发与跨端协作使用指南

本指南面向软件工程、形式化推导与构造性计算研发人员，说明如何维护四节课题基准文件、通过五客户端原生 `/plan` 与五项受管技能（`cae-interop`、`cae-history`、`cae-axioms`、`cae-numerical`、`cae-writing`）推进课题研发、使用五大高频场景通用提示词模板，以及执行跨客户端受控调用与多设备同步。

## 一、课题初始化与四节基准文件

在已配置的客户端中打开课题根目录即可开始工作，无需复制本仓库模板。需要跨会话保留命题假设与有效数据批次时，可将 `.cae/project_anchors.md` 保存为普通 UTF-8 文本文件，不使用符号链接。恢复钩子默认最多保留 2,048 个字符，注入总量还受 2,048 个 UTF-8 字节的上限约束。附加标题和分隔空行也占用字节预算，可用空间还可能因回执告警而减少。钩子优先保留第 2 至第 4 节，空间不足时这些章节也可能截断。请结合 `audit-anchors` 提示核对原文。

日常对话不自动改写该文件，仅在用户明确要求更新时整篇修订。更新课题基准不影响工作区外的五文件公理锁定摘要，无需重新运行 `lock-project`。

课题中的大型二进制数据或场文件（如 `.vtk`、`.cgns`、`.h5`）及外部参考资料目录建议在 `.gitignore` 或 `.ignore` 中排除，并在基准文件第二节给出关键配置与主验证入口的相对文件链接。

### 标准四节课题基准模板（`.cae/project_anchors.md`）

Markdown 相对链接以基准文件所在目录 `.cae/` 为起点，目标须在工作区内（如 `../docs/...`、`../src/...`）。空白模板不预设特定连续或离散学科结构：第一节仅记录原问题定义、允许调用的输入信息边界、开放参数与未缩放原问题终验判据，不混入具体源码路径、行号或内部工作表示；第二节记录有效数据批次标识与真实文件相对链接；第三节记录内部工作表示、推进回退规则与全周期资源度量标准；第四节记录已否决方案与待抽提反例。文件头部固定包含 `active_batch_id` 与带时区 ISO-8601（国际标准化组织日期时间表示法）时间戳 `last_reorganized_at`（`audit-anchors` 默认核验下列新通用四节标题，同时整组向下兼容旧版四节标题，拒绝半新半旧混用）：

```markdown
---
active_batch_id: batch-2026-12-25-r1
last_reorganized_at: 2026-12-25T10:00:00Z
---

# 课题基准文件

## 一、研究命题与前提假设
<!-- 仅记录原问题数学或系统定义、允许调用的输入信息权限、开放未定参数与未缩放原问题终验判据；不混入源码路径、行号或命令行 -->
- 原问题定义与信息权限：在给定输入集合与显式约束条件下求解目标映射，仅允许调用公开观测输入，禁止使用测试留出集统计量，完整定义见 [问题说明](../docs/problem-statement.md)。
- 开放参数与原问题终验：正则化系数与步长上界保持待定；最终验收直接代入未缩放原问题定义检验可行性与残差上界。

## 二、当前数据批次与基准文件索引
<!-- 当前有效批次标识须与头部 active_batch_id 一致；仅保留指向工作区真实文件的相对链接，不抄录易过期的测试数量或耗时数字 -->
- 当前有效数据批次：`batch-2026-12-25-r1`。
- 评测清单与核心源码入口：[评测配置清单](../docs/cases-manifest.md)、[主验证入口](../src/verifier.py)。

## 三、工作表示、实现约定与适用边界
<!-- 说明内部工作坐标或松弛代理、失败步事务回退规则与全周期资源度量标准，严格区分具体实现选择与第一节原命题本身 -->
- 内部表示与状态事务：求解过程采用内部归一化工作表示，迭代拒绝或异常时完整回退已提交状态缓冲区，不在步后施加人为截断。
- 全周期资源度量：在同一洁净节点计量包含预处理、探测与失败回退在内的端到端真实墙钟耗时与峰值内存。

## 四、已否决方案与待抽提反例
<!-- 每条记录注明已否决或待抽提状态及对应证据文件相对链接；仅在按需整理基准文件时将具体失败记录抽提为一般形式反例 -->
- [已否决] 无回退原位覆盖更新方案：在试算步被拒绝时会部分污染上一轮已提交状态，复现记录见 [原位覆盖故障记录](../docs/rejected-inplace.md)。
- [待抽提] 行缩放后残差达标但未缩放原问题残差越界的病态反例：原始记录见 [缩放偏差记录](../docs/scaling-counterexample.md)，留待后续抽提最小代数反例。
```

### 五客户端基准读取方式

- **Codex 与 Claude Code** 在普通 `SessionStart` 也可加载课题基准。首次 `UserPromptSubmit` 先检查加载状态，按需补入基准。压缩或恢复后，`SessionStart` 提供摘要。`PostToolUse` 分别记录 `request_user_input` 和 `AskUserQuestion` 的答复，`Stop` 在启用归档后异步触发采集。
- **Antigravity**：在 `SessionStart` 或首次 `PreInvocation` 单次读取课题基准文件，出现新 `CHECKPOINT` 后提供压缩恢复摘要。三端钩子均包含硬超时非阻塞保护，事件细则见[客户端钩子事件约定](architecture-and-hooks.md#二客户端钩子事件约定无-pretooluse)。
- **DeepSeek Harness（DSH）与 OpenCode**：依托客户端原生上下文压缩运行，不注册外部钩子；开启新会话或发生长会话压缩后，可在提示词中要求先只读查阅 `.cae/project_anchors.md`。

## 二、五客户端协作分工与原生入口

用户未明确点名其他客户端时，全程使用当前客户端原生工具与本端隔离只读子代理即可独立完成课题规划、编码、验证与写作。本仓库不向任何客户端注入自定义斜杠命令，五端共享一致的“原生 `/plan` + 五项 `cae-*` 按需技能 + 隔离只读角色”操作入口。

### 可用模型核对与数据保密边界

[模型配置表](../template/skills/cae-interop/fleet_profile.json)（Schema v2）声明各客户端模型家族的有效净上下文窗口与默认选型规则；本机私有覆盖可写入未纳入版本控制的 `fleet_profile.local.json`。在已安装 `agy` 或 `opencode` 的环境中，`catalog.py` 直接调用 `agy models` 与 `opencode models` 核对现役可用模型目录，并校验 Codex `config.toml` 已配置推理挡位白名单。

| 客户端 | 上下文净窗口与配置检查要点 |
| --- | --- |
| **Antigravity** | 按所选型号的有效净窗口核算分片，缺省为 `512K`；自动调用 `agy models` 核对现役可用型号，注意检查是否存在环境变量应用程序接口（Application Programming Interface，简称 API）密钥覆盖账号订阅配额。 |
| **Codex** | 用 `codex debug models` 在本机离线核对型号与推理挡位。配置窗口以型号上限为限，缺省时用型号默认窗口。再按模型有效比例折算净窗口（缺省 95%，向下取整）。无头 `clean` 忽略用户窗口配置。四张 `readonly-*` 卡继承父会话模型。 |
| **OpenCode** | 按本机已就绪供应商凭据选用 `provider/model` 模型并经 `opencode models` 实时核对。`opencode.json` 通过 `-opencode.provider.openai-context-caps` 默认禁用内置上下文限制插件，自动压缩余量为 `15%`，归属规则见[OpenCode 配置归属与恢复](architecture-and-hooks.md#opencode-配置归属与恢复)。 |
| **Claude Code** | 未携带 `[1m]` 后缀的型号按 `200K` 有效净窗口核算，携带 `[1m]` 后缀按 `1M` 有效净窗口核算；使用自定义兼容端点时同步核对子代理槽位与 `CLAUDE_CODE_MAX_OUTPUT_TOKENS`。 |
| **DeepSeek Harness** | 默认有效净窗口 `1M`；核对 `cordis.patch.yml` 所选模型、推理挡位、双侧认证来源与原生文件沙箱。 |

调用外部模型服务前，必须核实待发送材料的授权范围与目标渠道服务条款。**适用免费或推广期数据留存条款的外部模型渠道**仅可用于非保密公开脚本测试，严禁输入未发表论文手稿、专著草稿、基金申请书、同行评议保密材料、私人会话历史或未公开商业秘密源码。法律与数据流向说明见[作者声明与法律说明](../LEGAL.md)。

### 五客户端原生工具与隔离只读角色对照表

Antigravity、Codex、Claude Code 与 OpenCode 四端均部署 `readonly-reader`、`readonly-collaborator`、`readonly-auditor` 与 `readonly-clean` 四张隔离只读卡片（全部包含 `.vtk`、`.cgns`、`.h5` 等大型二进制数据或场文件止读保护，`readonly-clean` 保持领域无关）；DSH 直接使用客户端内置只读子代理。本仓库不使用 Antigravity `/teamwork`，独立文件并发分片在 Antigravity 中改用 `/swarm` 或 `invoke_subagent`。

| 客户端 | 客户端原生入口与交互工具 | 受管技能部署位置 | 典型课题研发配合方式 |
| --- | --- | --- | --- |
| **Antigravity** | `/plan`、`/grill-me`、`/swarm`、`/run-workflow`、`/boost`、`/goal`、`/btw`、`/compact`、`invoke_subagent`、`run_workflow` | `~/.gemini/config/plugins/user-guard/skills/` | 用 `/grill-me` 与 `/plan` 明确问题前提与修改范围；互不重叠文件分片用 `/swarm`，批量只读筛查用 `/run-workflow`，复杂单点推导用 `/boost`，长程验证用 `/goal`，旁路确认用 `/btw`。 |
| **Codex** | `/plan`、`/review`、`/goal`、`/agents`、`/hooks`、`/skills`、`request_user_input`、`spawn_agent` | `~/.codex/skills/` | 用 `/plan` 配合 `request_user_input` 确认未定前提；并行模块读取或无先验审查调用 `spawn_agent`（委派 `readonly-clean` 或 `readonly-auditor`），代码复核可用 `/review`。 |
| **Claude Code** | `/plan`、`/code-review`、`/goal`、`/agents`、`/compact`、`/hooks`、`AskUserQuestion`、`Agent`、`--worktree` | `~/.claude/skills/` | 用 `AskUserQuestion` 与 `/plan` 确认方案；独立分支改造结合 `--worktree` 与 `Agent`；无先验只读审查委派禁用 8 项写入与联网工具且 `omitClaudeMd: true` 的 `readonly-clean`。 |
| **OpenCode** | `/plan`、`/models`、`/connect`、`/compact`、`/agents`、`/skills`、`question`、`subagent` | `~/.config/opencode/skills/` | 先在 `/plan` 只读主代理下配合 `question` 确认方案，切换模型或凭据用 `/models` 与 `/connect`；四张只读卡均设 `grep: deny`，无先验审查使用另设 `skill: deny` 的 `readonly-clean`，获批后切回 `build` 执行。 |
| **DeepSeek Harness** | `/plan`（`plan`）、`/goal`（`goal`）、`compact`、`ask_user_question`、`subagent`、`agent_team`、`workflow` | `~/.dsh/skills/` | 用 `ask_user_question` 与 `/plan` 定稿方案；无交集多文件分片用 `agent_team`、分阶段顺序工序用 `workflow`、局部只读核查用内置 `subagent`。 |

派发本端或跨端子代理时，统一按目标模型有效净窗口不超过 `40%` 且文件原始 UTF-8 字节不超过 `240 KiB`（`--audit` 独立审查模式不超过 `120 KiB`）划分短生命周期任务，由主会话直传明确的文件路径与行号线索，不直接传入目录、通配符或长篇原始会话日志。各端规划模式产物归档边界见[会话归属、附件与回执](private-history.md#会话归属附件与回执)。

## 三、跨客户端选型预演与受控调度

当用户明确点名调用其他客户端但尚未指定具体模型与挡位时，运行 `cae-interop` 离线选型卡命令（标准输出严格小于 `200` 字节），仅将生成的本机临时页面的文件链接交给用户点选：

```powershell
<Python3.14路径> -B -X utf8 "<客户端配置目录>/skills/cae-interop/scripts/peer_agent.py" --card
```

以下示例假设已选定 Codex，脚本安装在默认配置目录，`review.txt` 是已备好的 UTF-8 指令文件。指令应明确要求只读核对 `src/verifier.py` 第 20 至 80 行，报告问题位置和未验证范围。`--prompt-file` 与 `--prompt` 互斥。用 `--slice-file` 指定含首尾的行段，预演时按目标型号的有效净窗口流式核算指令和行段的合计用量。

```powershell
$scripts = Join-Path $HOME ".codex/skills/cae-interop/scripts"
python3.14 -B -X utf8 "$scripts/peer_agent.py" --target codex --cwd . --preset clean --audit --slice-file "src/verifier.py#L20-L80" --prompt-file review.txt --dry-run
```

预演通过后执行后台无头调用（无头 Codex 自动附加 `--no-subagents`、`--disable multi_agent_v2`、`--disable multi_agent` 阻断嵌套子代理），并在采纳子任务回执前运行 `r6_verify.py` 逐处核验回执中的 `path#L<start>-L<end>` 原文件行号区间与审查提示词无先验要求：

```powershell
python3.14 -B -X utf8 "$scripts/peer_agent.py" --target codex --cwd . --preset clean --audit --slice-file "src/verifier.py#L20-L80" --prompt-file review.txt
python3.14 -B -X utf8 "$scripts/r6_verify.py" --repo-root . --receipt-file "<回执JSON路径>" --cleanroom-prompt (Get-Content -LiteralPath review.txt -Raw -Encoding utf8) --require-citations
```

默认回执保存在工作区外的本机状态目录，按工作目录区分。如需另存，用 `--receipt-dir` 指定目录。只读任务的指定目录及回退目录都必须在工作目录之外。

- **分片体积与写入白名单**：按[可用模型目录核对与离线选型预演](../template/skills/cae-interop/SKILL.md#可用模型目录核对与离线选型预演)选定预设，按[输入分片体积与并发子任务上限](../template/skills/cae-interop/SKILL.md#输入分片体积与并发子任务上限)控制主会话单轮并发子任务数（`--fanout <= 6`）与单份回执体积（`<= 4096 B`）；`work` 可写任务须显式传入 `--allow-write` 白名单与 `--verify-cmd` 自动验证命令。
- **越界处理**。退出码 `3` 表示超出写入范围。检查回执的 `rollback_status` 和工作树差异。共享工作树已有未提交改动或出现未能归属的并发变更时，调度器停止破坏性删除并保留现场。仅对已确认独占的隔离候选目录使用 `--isolated-candidate`，允许违规时按基线全量回滚清理。
- **审查结论**。结论单独写在最后一个非空行，以 `VERDICT:` 开头。退出码 `5` 表示检出运行期有损压缩且没有其他错误。发生压缩时，`VERDICT: APPROVE` 降为 `needs_evidence`。按[退出码约定](../template/skills/cae-interop/SKILL.md#退出码约定事件流统计与越界回滚)核实执行状态，并在采纳前[复核原文件行号](../template/skills/cae-interop/SKILL.md#回执引用行号与无先验提示词核验)。

## 四、跨领域五大高频场景实战提示词模板

以下五组提示词模板在 Antigravity、Codex、Claude Code、DeepSeek Harness 与 OpenCode 五客户端通用，先确立普适问题定义、形式前提溯源与构造性验证底线，再按原问题实际附加结构条件触发专项检验：

### 场景 1：原问题定义、可用信息边界与前提假设确认（原生 `/plan` + 按需 `cae-axioms` 与 `cae-numerical`）

```text
/plan 请先只读浏览当前课题目录与已有技术文档（获批前不修改任何文件），协助确立本课题的问题定义与四节基准：
1. 先明确原问题的目标映射或命题定义、允许调用的输入信息边界（严格隔离训练或校准输入与测试留出集）、未定开放参数，以及直接回到未缩放原问题定义的独立终验判据，不将下游内部工作坐标或正则化松弛代理混作原命题本身。
2. 排查原问题是否实际引入了附加数学结构，仅对真实存在的结构列出前提假设：（a）含不等式约束时，区分无目标函数的约束可行根、一阶 KKT 驻点或最优性问题；（b）含精确有理矩阵或算子恒等式时，明确有理数域检验对象与浮点微扰边界；（c）含参数延拓或连续算子离散化时，分别核对弧长追踪条件，或核对目标分支、两点逆稳定性与物理正则性假设。仅对原问题具有的结构提出要求。
3. 前提确认后，按“一、研究命题与前提假设、二、当前数据批次与基准文件索引、三、工作表示、实现约定与适用边界、四、已否决方案与待抽提反例”四节结构在方案正文中拟定 .cae/project_anchors.md 草案（第二节记录与头部一致的 active_batch_id 及工作区相对文件链接），获批写入临时草稿并通过 cae-axioms 的 audit-anchors 核验后再替换正式文件。
```

### 场景 2：受限载体下公理相容性与补充子句逐项极小性形式核验（`cae-axioms` + 隔离只读审查角色）

```text
请加载 cae-axioms 技能，对待审形式推导开展基于 Lean 4.36.0 Init 的前提溯源核验，排查隐含假设遗漏或前提自相矛盾：
1. 将抽象公理结构与待证蕴涵关系整理为 ProjectAxioms.lean（定义受限上下文结构体 Ctx、显式前提 Gamma 与目标命题 phi，确保载体与关系谓词真实参与命题耦合；严禁用缺乏目标算子与度量结构的简单离散算术贴上目标领域变量名充当结构性定理证明）与 Claim.lean，不在 Ctx 中夹带证明项或类型类，不引入三大经典公理之外的自定义公理。
2. 运行 cae_axioms.py audit-claim，依次进行语法扫描、隔离重编和内核重放。按优先级报告 claim_status，并说明经典逻辑存在性证明适用的范围，另行核实数值算法的构造性条件。
   claim_status 的优先顺序为 KERNEL_ALARM、LOCK_BROKEN、PREMISES_INCONSISTENT、PROVED 或 REFUTED、PROVED_RELATIVE 或 REFUTED_RELATIVE、INDEPENDENT、NOT_ENTAILED 或 NOT_REFUTED、OPEN。
3. 当前前提不足以推出目标且未否证目标时，可提交 Claim.delta 与条件蕴涵证明 cond_proof。先核对 T0 有界展开语法预检，再核对逐项不可删减反例 delta_t1_1..m、联合相容见证 delta_t2，以及严格充分见证 delta_t3 或必要性证明 delta_nec。
   单独报告 delta_status，取值为 STRICT_SUFFICIENT、EQUIVALENT_MOD_GAMMA、UNWITNESSED 或 REJECTED。未提交 Claim.delta 或触发内核警报、锁定失效、前提矛盾时，该字段为 null。
   请隔离只读审查角色 readonly-auditor（DSH 使用内置只读子代理）对照 echoed_definitions 排查结论前置、语义等价改写或无共享变元拼接。
4. 仅当我确认公理定稿需封版锁定或需外审匿名化时，再提示我在交互终端运行 lock-project 或执行 anonymize。
```

### 场景 3：核心算法或算子实现与最小失败反例先行修复（原生 `/plan` + `cae-numerical` + 无先验独立只读角色）

```text
/plan 请先只读核对 .cae/project_anchors.md、目标模块源码与现有测试，给出最小修改方案，获批前不修改文件：
1. 失败反例先行：先构造并运行一个可复现的最小失败测试（如代数恒等式或伴随一致性失配、方向导数偏差、原位缓冲区未写满、失败试算步污染已提交状态或退化边界输入），再修改源码；全程禁止删改既有断言、放宽 rtol 与 atol 容差或添加步后人为截断掩盖越界。
2. 明确允许写入的文件白名单与自动验证命令，逐行核对内部工作表示向原问题坐标的还原关系、异常回退状态事务保护与边界条件。
3. 自检通过后，委派无先验独立只读角色（readonly-clean，DSH 使用内置只读子代理；若我点名其他客户端复核则加载 cae-interop 以 --preset clean 调用并用 r6_verify.py 校验引用行号）独立构造最小反例审查；主会话逐处打开原文件核对精确行号与退出码后汇报，严格区分“源码已修改、离线单测已通过、目标环境完整验证已达标”。
```

### 场景 4：原问题独立终验、证据独立性定界与全周期资源评测，按原问题附加结构条件触发专项检验（`cae-numerical`）

```text
请加载 cae-numerical 技能并对照 verification-baseline.md，在课题自身代码库中直接调用原问题定义对当前有效数据批次开展两级构造性计算验证，禁止放宽容差或裁剪不利样本：
1. 第一级普适底线检验：（a）核对输入信息权限与测试留出集零泄漏，直接代入未缩放原问题定义执行独立终验（扣除参考背景基准 q_0 时采用有效跨度归一化，退化平衡态显式给出同量纲特征尺度或直接报告有量纲绝对偏差），核查原位状态事务回退与零步后人为截断；（b）严格界分方程残差与真解误差，核定参考解独立性来源（同算子细化仅证明离散自洽收敛），跨分辨率比较显式声明公共投射算子并核对有向偏差恒等式；（c）在同一洁净节点计量包含探测、失败回退与前处理在内的全周期墙钟耗时与峰值内存，含离线预计算或训练的方法分项报告离线成本、单次在线成本与盈亏平衡查询次数阈值 N*（仅当 T_online < T_ref 时存在有限阈值），含随机或非结合并行归约的算法固定种子报告含最坏值在内的多次独立运行分布。
2. 第二级按原问题实际附加结构条件触发（未引入该结构时跳过）：（a）不等式约束问题严格区分无目标函数约束可行根、一阶 KKT 驻点（按特征尺度归一化提取近活跃集，检验行归一化相对最小奇异值比例与乘子非负）及二阶充分或凸性最优性确认；（b）系数属于有理数域 Q 的双线性型矩阵、求积权与分部求和算子在精确有理数域检验对称性、当前舒尔补矩阵 S^(k) 上 LDL^T 零主元行列剩余元素全零条件及浮点微扰双向边界；（c）参数延拓问题按单调有向弧长 s 监测 d lambda / ds 变号识别折叠点，并联合增广雅可比行列式变号与最小奇异值近零监测识别切向不变简单分岔；（d）连续算子离散化问题分离代数求解误差与离散截断误差，在进入渐近区的至少 3 套严格单调细化序列上采用非主导截断误差零空间参考解检验收敛阶，仅当控制方程本身含守恒律、凸不变域、多相传质参考零点或薄耗散层与零耗散奇异面区分时报告对应物理量。
```

### 场景 5：跨会话历史检索与按证据层级签发的技术学术写作（`cae-history` + `cae-writing` + 隔离只读审查角色）

```text
请先加载 cae-history 技能只读回溯本课题近期跨客户端会话记录，再加载 cae-writing 技能协助起草或审校技术文档、学术文稿与审稿回复信：
1. 执行 cae_history.py status 核对本机归档与检索索引。再按实际起点运行 since --after 2026-12-01 --cwd . --with-user-turns 或用 search 检索关键词。若 next_cursor 非空，传入 --cursor <上一页的 next_cursor> 继续遍历会话摘要。逐个检查 omitted_turns 和 truncated，回查归档正文核实被省略或截断的发言。汇总前提变更、当前有效数据批次与已否决方案。若我要求更新 .cae/project_anchors.md，先生成草稿，通过 audit-anchors 校验后再提请替换。
2. 成稿前先核定唯一有效批次 active_batch_id 与前提数据事实单：锁定全文一符一义符号与量纲表，严格按各层已证实证据签发结论（形式核验仅签发显式前提下的经典演绎结论，同算子细化不签发真解确认，一阶驻点不签发局部或全局最优），定量实验按原问题实际结构对照 cae-numerical 披露对应指标与源码行号。
3. 按目标体裁规范（软件技术文档、中英文期刊、专著、结题报告或审稿回复）独立上下文成稿，严格遵守 prose-baseline.md 专业书面语（顶层概览与通用模板先陈述普适逻辑主线，不越级罗列具体学科名录与局部机制清单）；回复审稿意见时忠实复原评审原意，准确区分逻辑推导或核心不变量实质缺陷、显式简化前提下的合理近似、以及公式图表排版笔误。
4. 初稿完成后由隔离只读审查角色（readonly-auditor，DSH 使用内置只读子代理）逐项回查原公式、原始实验记录、有效数字与图表编号，复核隐私脱敏与署名合规边界，列明已核实范围与未决事项。
```

## 五、形式化前提溯源、构造性计算验证规范与课题基准更新

![形式化公理与推导前提核验流程图](assets/axiom-machine-panorama.svg)

- **形式化公理与推导前提溯源（`cae-axioms`）**：在课题 `ProjectAxioms.lean` 与 `Claim.lean` 上运行 `cae_axioms.py audit-claim` 完成隔离沙盒重编、受限 `Ctx` 文法与 `ND(c)` 非退化模型校验、矛盾阻断优先序诊断及已提交补充子句逐项不可删减性分级；定稿公理在交互终端运行 `lock-project` 建立工作区外五文件锁定摘要；外审前运行 `anonymize` 执行标识符一对一匿名化并重编校验。详细流程见[形式化前提核验器使用说明](axiom-machine-guide.md)。
- **两级构造性计算验证规范（`cae-numerical`）**：不提供脱离课题代码的独立验证脚本，要求在课题自身代码库中直接调用原问题定义完成第一级普适终验、证据独立性定界与全周期资源计量，并仅按原问题实际附加数学结构条件触发第二级专项检验，详见[构造性计算验证参考手册](../template/skills/cae-numerical/references/verification-baseline.md)。
- **按证据层级签发的技术与学术写作（`cae-writing`）**：遵循“核心问题提纲 → 前提与数据事实清单 → 独立上下文连贯成稿”流程，锁定唯一有效批次 `active_batch_id`，按各层实证边界据实签发结论并对照 `cae-numerical` 披露实验指标。
- **会话历史归档与检索（`cae-history`）**：按[私人历史库指南](private-history.md)维护本机归档、全文索引与可选私人云盘同步，通过 `status` 检查 `local_capture_ok`、`local_index_ok` 与 `cloud_sync_status`，通过 `since --after <起始时间> --cwd . --cursor <游标>` 按最近活动时间倒序查询会话摘要，首页省略 `--cursor`。

### 课题基准文件按需更新流程

日常对话不自动改写 `.cae/project_anchors.md`。仅当用户明确要求整理更新课题基准文件时，按以下五步执行：

1. **核查归档状态并遍历会话摘要**。若已接入私人云盘，先执行 `sync` 获取其他设备的归档。再用 `status` 核查三项状态并记录带时区的截止时刻 `scan_until`。用 `since` 固定时间窗和筛选条件，按最近活动时间倒序查询。每页成功后，若 `next_cursor` 非空，则传入 `--cursor <next_cursor>` 继续查询。逐个检查会话的 `omitted_turns` 和 `truncated`。对省略或截断的发言回查归档正文，并结合工作区外的子任务回执核实关键前提与验证决定。

   ```powershell
   <Python3.14路径> -B -X utf8 "<客户端配置目录>/skills/cae-history/scripts/cae_history.py" sync
   <Python3.14路径> -B -X utf8 "<客户端配置目录>/skills/cae-history/scripts/cae_history.py" status
   <Python3.14路径> -B -X utf8 "<客户端配置目录>/skills/cae-history/scripts/cae_history.py" since --after "<上次 last_reorganized_at>" --until "<scan_until>" --cwd . --with-user-turns --limit 30
   ```

2. **四类记录归类整理**：将增量讨论与验证回执分为四类：（a）剥离课题私有路径与批次号后的一般形式命题或反例（可单独整理为 `.lean` 形式化文件）；（b）归入 `.cae/project_anchors.md` 对应四节的课题基准（第一节原命题与前提假设同第三节内部工作表示及实现约定严格分离）；（c）已被新批次或新结论取代的旧记录；（d）继续保持开放的未定参数。
3. **整篇起草临时草案**：按新默认通用四节模板整篇写出 `.cae/project_anchors.draft.md`，不在原文件尾部追加临时补丁小节，核对旧条目保留、替换或移入第四节的去向，确认第二节有效批次标识与文件头 `active_batch_id` 一致。
4. **静态结构与文件链接检查**：对草案运行四节标题结构、元数据与相对文件链接核验：

   ```powershell
   <Python3.14路径> -B -X utf8 "<客户端配置目录>/skills/cae-axioms/scripts/cae_axioms.py" audit-anchors --file .cae/project_anchors.draft.md --repo-root .
   ```

5. **用户审定与时间戳更新**。向用户展示四节改动与检查退出码，获明确批准后原子替换 `.cae/project_anchors.md`。仅在以下条件均满足时，才将 `last_reorganized_at` 更新至 `scan_until`。
   - `local_capture_ok` 与 `local_index_ok` 均为 `true`，且 `cloud_sync_status` 为 `ok` 或纯本机模式的 `unconfigured`。
   - `since` 每页均返回 `status: ok`，末页 `next_cursor` 为 `null`、`omitted_sessions` 为 0，且已核实省略或截断的相关发言。若首页无匹配会话，须确认 `status` 和 `reason` 均为 `no_match` 且 `total_matched` 为 0。遇到 `index_missing`、`index_unreadable` 等错误时，即使游标为空、剩余会话数为 0，也须保留原时间戳。

### 多设备离线包（`git bundle`）与双侧配置同步规程

在多台研发设备之间同步本配置仓库与五客户端受管配置时，统一采用 Git 离线包传递提交历史与发布标签，并在目标设备独立运行安装器部署。私人云盘仅可用于中转离线包文件与 `cae-history` 历史归档目录，严禁使用云盘直接同步配置仓库 `.git/` 目录以及任何客户端全局或项目级配置目录（`.gemini/`、`.codex/`、`.claude/`、`.dsh/`、`.config/opencode/`、`.opencode/`）。

1. **主维护机导出并校验离线包**：确认主维护机工作树洁净且待同步提交或标签就绪后，导出完整离线包并计算 SHA-256（安全散列算法第 2 代 256 位）摘要；Linux 与适用于 Linux 的 Windows 子系统（Windows Subsystem for Linux，简称 WSL）环境使用 `sha256sum` 计算：

   ```powershell
   git bundle create "<离线传递目录>\uguard-latest.bundle" main --tags
   git bundle verify "<离线传递目录>\uguard-latest.bundle"
   Get-FileHash "<离线传递目录>\uguard-latest.bundle" -Algorithm SHA256
   ```

2. **第二台设备校验、拉取并预演部署**：核对 SHA-256 摘要一致后快进拉取至本地配置仓库，先执行零写入安装预演（Linux 与 WSL 使用 `bash ./install.sh`，单侧独立检查附加 `--local-only`，无需形式核验与计算写作规范技能的环境可附加 `--runtime-only`）：

   ```powershell
   Get-FileHash "<离线传递目录>\uguard-latest.bundle" -Algorithm SHA256
   git bundle verify "<离线传递目录>\uguard-latest.bundle"
   git fetch "<离线传递目录>\uguard-latest.bundle" "refs/heads/main:refs/remotes/bundle/main" --tags
   git checkout main
   git merge --ff-only bundle/main
   .\install.ps1 --app all --dry-run --yes
   ```

   核对预演输出中的待更新文件、按历史哈希匹配的待清理旧文件及备份路径，获本机用户批准后执行正式部署与一致性检查：

   ```powershell
   .\install.ps1 --app all --yes
   .\install.ps1 --audit-upgrade
   ```

3. **接入同一私人历史库**：部署检查通过后，按[私人历史库指南第二节](private-history.md#二首次接入与多设备校验)的 `init --expect-library-sha256` 步骤接入同一私人云盘历史库（或省略 `--dest` 仅启用纯本机历史检索），并按[第三节](private-history.md#三日常同步全量回填关键词检索与定时补扫)按需注册定时采集任务。
4. **隐私与审批边界**：离线包仅包含公开版本库提交历史，不含本机凭据、`*.local.*` 私有覆盖文件或课题计算数据；在任何设备上写入全局配置目录、修改 `fleet_profile.json` 或调整系统定时任务均须先获该设备用户明确批准。
