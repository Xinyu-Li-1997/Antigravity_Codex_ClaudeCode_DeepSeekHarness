# 科学计算与工程研发使用指南

本指南面向在 Windows、WSL2 或 Linux 环境使用 Antigravity、Codex、Claude Code 与 DeepSeek Harness 开展数值求解器开发、算例验证与学术论文撰写的科研人员与工程师。同步全局配置后，日常工作可直接在任一客户端中独立开展，**无需向业务课题仓库复制本配置仓库的任何文件**。全局安装步骤见[仓库首页说明](../README.md#一安装与基本使用流程)。

底层单向代码分层与生命周期钩子实现细节见 [架构设计、生命周期钩子与运维参考](architecture-and-hooks.md)，校验脚本与跨客户端调用完整参数见 [cae-harness 技能说明](../template/user-guard/skills/cae-harness/SKILL.md#跨端协作参数与调用接口)。

## 一、日常课题工作流程

1. **同步本机全局配置**：在配置仓库根目录运行 `install.py --dry-run --yes` 预览拟更新路径，确认无误后执行 `install.py` 完成同步；同时使用 Windows 与 WSL2 时需在两侧分别运行。Codex 首次配置钩子后，需在交互终端执行一次 `/hooks` 确认信任。
2. **编写课题三行基准声明（推荐）**：在业务课题根目录创建普通文本文件 `.cae/project_anchors.md`（不超过 2048 字节），用三行写明**核心控制方程与精度要求、已排除的技术路线以及当前有效实验数据批次号**。有钩子三端在会话启动首轮自动加载一次该声明；长会话触发上下文压缩后，也会将其与历轮用户指令一并恢复至上下文开头，防止丢失数学物理前提或混引历史批次数据。
3. **本端独立推进与按需跨端协助（`peer_agent.py`）**：未点名其他客户端时，全程使用当前客户端原生命令与自带子代理；进入大规模多模块改造或多代理并行前的确认阶段，主会话调用原生交互选择组件向用户确认“仅使用当前客户端完成（默认推荐）”或“在指定环节调用其他客户端协助”。跨端调用统一由 `peer_agent.py` 复用本机已认证账号执行，不伪造临时配置主目录，调用 Claude 时不附加 `--bare`。
4. **多机云盘状态隔离与摘要同步（`sync-mirror` 与 `handoff/`）**：
   - **排除私有动态目录**：云盘客户端忽略列表须排除 `.gemini/`、`.codex/`、`.claude/`、`.dsh/`、`.git/`、`node_modules/` 与 `__pycache__/`，避免多机并发读写造成文件锁冲突或凭据同步外泄。
   - **导出会话与成果摘要**：在配置中设定 `cloud_sync_dir` 与 `machine_tag`（如 `desktop` 或 `laptop`）后，会话结束钩子会自动增量导出；也可手动运行 `cae_harness.py sync-mirror`，将过滤工具日志后的四端会话 Markdown、正式交付文件、课题基准声明及隐去密钥后的 `CC Switch` 卡片结构同步至云盘目录。
   - **维护课题交接目录**：跨主机待审补丁与阶段记录存放于课题内 `handoff/` 目录（含 `state.json`、`summary.md`、`patches/` 与 `artifacts/`），在另一台主机审阅后合入工作区。
5. **交付前静态校验**：算例矩阵与结果图件通过 `coverage_gate.py check --require-lock` 核验完整性。技术文档与 `.tex` 论文修订通过 `cae_harness.py check-grounding --strict --doc-hygiene` 校验（论文改稿附加 `--before` 或 `--diff-ref` 核对数值与定理条件一致性）；软件版本发布前通过 `release_gate.py check` 核对远端主干与 CI 状态。

![客户端内部推进与跨客户端调用选择流程](assets/subagent-routing-decision.svg)

## 二、四客户端交互命令与技能调用对照

四个客户端同步后均配备 `cae-harness`、`cae-writing`、`cae-axioms` 三项标准技能，以及三张 `readonly-*` 只读审查代理和指向其余三端的 `peer-*` 跨端协助卡片（不生成指向自身的重复卡片）。

### 1. 四客户端常用操作、斜杠命令与技能激活对照表

| 研发环节 | Antigravity (`agy`) | Codex (`codex`) | Claude Code (`claude`) | DeepSeek Harness (`dsh`) |
| --- | --- | --- | --- | --- |
| **方案澄清与分步规划** | `/grill-me`（逐项确认设计分支）、`/plan` | `/plan` 交互规划模式 | `/plan`（或 `Plan` 模式） | `plan` 规划模式、`ask_user` 交互组件 |
| **多代理协作与长时任务** | `/teamwork`、`/swarm`、`/boost`、`run_workflow`、`/goal` | `spawn_agent`、`/agent`、`/review`（及 `codex review`） | `Agent`、`/agents`、`/review`、`--worktree`、`--bg` | `/goal`、`subagent`、`subagent_fork`、`workflow` |
| **三项领域技能调用** | 按任务描述自动按需加载 | 输入 `$cae-harness`、`$cae-writing`、`$cae-axioms` 或 `/skills` | 直接输入 `/cae-harness`、`/cae-writing`、`/cae-axioms` 斜杠命令 | 按任务描述由内置 `skills/` 自动加载 |
| **上下文压缩与恢复** | `/compact`（钩子恢复 $\le 8,000$ 字符关键上下文） | `/compact`（钩子从本地记录恢复三项关键上下文） | `/compact` 或 `--autocompact`（钩子恢复关键上下文） | `/compact`（内置上下文压缩，建议配合基准声明文件） |
| **只读代理与跨端卡片** | `readonly-*` 与 `peer-{codex,claude,dsh}` | `readonly-*` 与 `peer-{agy,claude,dsh}` | `readonly-*` 与 `peer-{agy,codex,dsh}` | 内置 `subagent` 或命令行调用 `peer_agent.py` |
| **钩子确认、扩展与诊断** | `/plugin`、`/browser`、`/schedule`、`automation`、`/learn` | `/hooks`（首次确认信任）、`sandbox`、`plugin`、`doctor` | `/hooks`、`/doctor`、`ccswitch_admin.py` 切换卡片 | `plugin`、`patch`、`dump-config`、`native_file_sandbox` |

### 2. 各客户端运行边界与跨端受调约定

- **Antigravity（`agy`）**：单入口 4 事件钩子保护工作区写边界与目录访问限制，并在模型末尾提出决策问题却遗漏交互组件时自动提醒补发一次。作为跨端代理受调时，无头模式通过单行 JSON 输入流配合 `--mode plan --sandbox`（只读）或 `--mode accept-edits`（可写）执行。
- **Codex（`codex`）**：单入口 5 事件钩子的交接策略独立保存在 `handoff/policy.json`，保持 `hooks.json` 字节不变以维护信任哈希。作为跨端代理受调时，`peer_agent.py` 装配 `codex exec --json` 并自动从本地 `models_cache.json` 解析非 `ultra` 最高推理挡位，`--preset clean` 自动附加 `--enable skip_host_skill_discovery`。
- **Claude Code（`claude`）**：单入口 5 事件钩子合并至 `settings.json`，只读代理通过 `disallowedTools` 与 `permissionMode: dontAsk` 限制写操作，供应商配置由 `ccswitch_admin.py` 直连本地数据库管理。作为跨端代理受调时装配 `claude -p --output-format stream-json --verbose`，保留本机登录状态，严禁附加 `--bare`。
- **DeepSeek Harness（`dsh`）**：原生提供 `plan`、`goal`、`compact`、`subagent`、`workflow`、`ask_user` 与内置文件沙箱（`native_file_sandbox`），当前未开放外部生命周期钩子（`no_lifecycle_hooks`）。作为跨端代理受调时装配 `dsh --profile headless --json`，指定模型与推理强度时自动生成临时 `--patch` 覆盖文件并在退出后清理；有头交互模式启动 `dsh web`。

## 三、二维可压缩流动求解器课题应用示例

以下以一个独立的二维可压缩流动有限体积求解器业务课题（例如 `D:\Projects\compressible-fvm` 或 `~/projects/compressible-fvm`）为例，说明从课题初始化、算法实现、跨端复核到论文定稿与跨主机同步的完整流程。

### 步骤 1：建立课题三行基准声明

在业务课题根目录创建 `.cae/project_anchors.md`，明确整个研究阶段固定遵守的三项约束：

```markdown
1. 控制方程与数值指标：二维可压缩 Euler 方程熵守恒有限体积离散，周期边界下半离散总熵残差须达到机器精度（<= 1e-13）。
2. 已排除路线：不采用无熵修正的纯中心数值通量，不对非守恒原始变量直接作高阶重构。
3. 当前有效数据批次：active_batch_id = batch_202612_ec_fvm（撰写报告与绘制图表禁止混引早期 batch_202611_roe 批次数据）。
```

### 步骤 2：在选定客户端中开展算法设计与实现

在课题目录启动任一客户端，基准声明会在首轮自动加载。按所选客户端的原生命令推进研发：

- **Antigravity 环境**：输入 `/grill-me 确认熵守恒界面通量与滑移壁面虚单元的边界相容条件` 逐项确定边界处理细节，随后通过 `/plan`（多模块协同实现可用 `/teamwork`）编写算子与单元测试；长会话期间可随时执行 `/compact` 压缩窗口并保留关键上下文。
- **Codex 环境**：输入 `/plan 设计 Ismail-Roe 对数平均熵守恒界面通量函数与对称性单元测试`，编码完成后输入 `/review` 检查补丁，或输入 `$cae-axioms 核验离散熵产不等式推导的正密度与正压强前提条件`。
- **Claude Code 环境**：输入 `/plan` 审定模块改造步骤，直接输入 `/cae-harness 检查课题文档参数与算例脚本是否一致`，或通过 `/agents` 委派 `readonly-auditor` 逐行核对通量项符号。
- **DeepSeek Harness 环境**：开启 `plan` 模式或输入 `/goal 推导半离散熵守恒恒等式并构造小规模网格有限模型验证用例`，需要整理多篇参考资料时调用内置 `subagent` 提取公式与行号。

### 步骤 3：按需调用另一客户端执行独立审查

核心通量算子通过本地单元测试后，若需引入异源模型独立复核数值奇异性与守恒性质，可在会话中直接点名调用，或在终端运行：

```powershell
$SCRIPTS = "$HOME\.gemini\config\plugins\user-guard\skills\cae-harness\scripts"
# 在 Codex、Claude 或 DSH 环境下调用时，将路径前缀相应替换为 $HOME\.codex、$HOME\.claude 或 $HOME\.dsh

python -B -X utf8 "$SCRIPTS\peer_agent.py" --target codex --preset review --model "最高" --prompt "逐行审查通量算子第 1-180 行在左右状态趋近时的对数平均渐近展开与半离散熵守恒性，返回精确行号依据"
```

执行完成后，课题目录 `.agents/subagent_receipts/` 下会生成不超过 2 KB 的结构化 JSON 回执（记录实际解析的模型标识 `actual_model`、退出码与摘要）。主会话须依规则 `R6` 亲自打开课题源码核对相应行号无误后，再决定是否采纳修改建议。

### 步骤 4：校验算例覆盖率与三阶段论文撰写

现役批次算例计算完毕后，在课题根目录编写 `coverage_spec.json` 并锁定规格哈希，校验各算例与对比方法的必交图表均有效存在且无跨格重复文件：

```json
{
  "active_batch_id": "batch_202612_ec_fvm",
  "cases": ["isentropic_vortex", "sod_shock_tube"],
  "methods": ["ec_weno5", "baseline_roe"],
  "cell_artifacts": [
    "results/batch_202612_ec_fvm/{case}_{method}.svg"
  ],
  "global_artifacts": [
    "results/batch_202612_ec_fvm/convergence_summary.csv"
  ]
}
```

```powershell
python -B -X utf8 "$SCRIPTS\coverage_gate.py" lock-spec --spec coverage_spec.json --output .cae/coverage.lock.json
python -B -X utf8 "$SCRIPTS\coverage_gate.py" check --target . --spec coverage_spec.json --lock-file .cae/coverage.lock.json --require-lock
```

算例核验通过后，启用 `cae-writing` 技能（如在 Claude 输入 `/cae-writing`、在 Codex 输入 `$cae-writing`），按“**一页科学问题提纲 → 写全定理前提与图表路径的事实清单 → 独立干净上下文撰写 `paper.tex`**”三阶段成稿。后续每次文字润色或段落调整后，执行以下两项核验：

```powershell
# 1. 不加载技能提示词的异构净室审读（仅返回公式假设与逻辑问题及行号，不代写正文句子）
python -B -X utf8 "$SCRIPTS\peer_agent.py" --target claude --preset clean --prompt "审读 paper.tex 的定理成立条件完整性与数学记号一致性，仅列出问题与行号依据，不改写正文表述"

# 2. 校验改稿前后科学数值、物理单位换算、正负号与定理量词一致性
python -B -X utf8 "$SCRIPTS\cae_harness.py" check-grounding --target paper.tex --diff-ref HEAD --strict --doc-hygiene
```

### 步骤 5：跨主机云盘摘要同步与工作交接

在工作站结束阶段任务时，会话结束钩子会自动向已配置的 `cloud_sync_dir` 增量导出会话摘要（也可手动执行 `cae_harness.py sync-mirror`），未合入的阶段补丁存入课题 `handoff/` 目录。切换至便携机后，无需同步庞大的客户端隐藏缓存目录，直接查阅云盘 `AgentMirror` 目录下的会话摘要、课题基准声明与 `handoff/summary.md` 即可继续推进。

## 四、跨客户端调用（`peer_agent.py`）的四档预设

`peer_agent.py` 提供 `review`（默认无头只读、带技能）、`clean`（无头只读、不加载技能）、`work`（无头可写、带技能）与 `interactive`（启动有头交互终端或窗口）四档预设，支持通过单参数开关显式覆盖：

```powershell
$SCRIPTS = "$HOME\.gemini\config\plugins\user-guard\skills\cae-harness\scripts"

# 1. review 预设（默认）：调用 Codex 非 ultra 最高推理挡开展只读离散格式审查
python -B -X utf8 "$SCRIPTS\peer_agent.py" --target codex --preset review --model "最高" --prompt "审查数值离散格式的对称性与守恒性质"

# 2. clean 预设：调用 Claude Code 执行不加载技能的净室只读审查
python -B -X utf8 "$SCRIPTS\peer_agent.py" --target claude --preset clean --prompt "独立核查初边值条件相容性，仅列问题与行号"

# 3. work 预设：授权工作区写权限在指定模块内执行修改并运行测试
python -B -X utf8 "$SCRIPTS\peer_agent.py" --target codex --preset work --prompt "修正通量模块分母容差分支并运行单元测试"

# 4. interactive 预设：启动目标客户端交互界面协同推导
python -B -X utf8 "$SCRIPTS\peer_agent.py" --target dsh --preset interactive --prompt "协同推导局部熵产双线性形式"
```

父进程启动跨端调用时自动设置环境变量 `UGUARD_PEER_DEPTH=1`，防止受调子进程内部再次发起跨端递归调用（二次嵌套以退出码 `2` 终止）；无头模式在写入提示词后立即关闭标准输入管道以避免阻塞。

## 五、静态校验、模型扫描与云盘同步命令参考

```powershell
$SCRIPTS = "$HOME\.gemini\config\plugins\user-guard\skills\cae-harness\scripts"

# 1. 校验软件技术文档的参数依据、引用完整性与排版规范
python -B -X utf8 "$SCRIPTS\cae_harness.py" check-grounding --target . --strict --doc-hygiene --mode auto

# 2. 只读扫描本机四客户端版本与已缓存可用模型清单
python -B -X utf8 "$SCRIPTS\cae_harness.py" discover-models

# 3. 预览或执行四客户端会话摘要、交付文件与 CC Switch 脱敏配置导出
python -B -X utf8 "$SCRIPTS\cae_harness.py" sync-mirror --dest "<云盘同步目录>" --machine-tag desktop --dry-run
python -B -X utf8 "$SCRIPTS\cae_harness.py" sync-mirror --dest "<云盘同步目录>" --machine-tag desktop

# 4. 软件正式打标发版前，核对本地与远端提交、三处版本号与跨平台 CI 状态
python -B -X utf8 "$SCRIPTS\release_gate.py" check --repo . --tag V<X.Y.Z> --remote origin --branch main
```

汇报研究或开发进展时，须依规则 `R3.6` 准确区分当前验证深度：源码已编写完成、离线单元测试已通过、实机算例守恒残差已达机器精度，或网格加密序列收敛阶已验证（发布检查细则见[维护与发布规程](../template/user-guard/skills/fleet-evolve/SKILL.md#发版标签与外部公共标识核验)）。

## 六、生命周期钩子的目录访问控制与交互保障

有钩子三端通过 `status_guard.py` 与 `reply_repeat_guard.py` 提供以下运行时保护：

1. **工作区边界与跨机网络共享限制**：阻止未经授权修改当前工作区以外的文件；在内存中筛查并拦截未授权的跨机 UNC 网络共享路径访问（自动豁免代码字符串内的转义字符字面量）。
2. **禁读目录与只读冻结目录（`deny_read_paths` 与 `deny_write_paths`）**：`deny_read_paths` 阻止读取、修改及从父目录发起的递归检索；`deny_write_paths` 允许读取查阅但禁止任何写入或删除，适用于保护历史基准算例数据。
3. **高危命令拦截与回复完整性检查**：拦截破坏性删除命令、伪终端中未加 `--no-pager` 的分页 Git 命令及未经用户授权的 `git push` 或 `git tag`；回合结束时若检测到仅有内部思考而无可见正文、存在失败测试却声称全部通过，或末尾提出决策问题却遗漏交互选择组件，钩子将提醒模型补正一次（同一回合至多触发一次）。

## 七、按需加载的专项领域技能

以下两项专项技能不注册常驻钩子，仅在显式调用时加载：

1. **形式化公理与前提核验（`cae-axioms`）**：通过 `axiom_kernel.py check` 校验带类型相继式推导链、执行有限模型独立求值与 Lean 4 定理证明绑定；通过 `axiom_gate.py check-lean --profile cae` 核验公理签名完整性。
2. **审写分离学术与技术写作（`cae-writing`）**：将结构提纲、完整前提事实单与独立上下文执笔分阶段推进，成稿后配合 `check-grounding --mode paper` 与 `peer_agent.py --preset clean` 完成终审核查。
