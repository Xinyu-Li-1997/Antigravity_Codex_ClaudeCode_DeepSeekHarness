# 科学计算与工程研发使用指南

本指南以二维可压缩流动求解器为例，说明如何在同一课题中组织数学推导、代码审查、算例计算和论文修订。研究人员先确定界面通量满足离散守恒关系的条件，再检查程序中的实现，最后追溯论文图表所用的计算结果。

四个客户端都可以独立主持课题。初次配置请先阅读[安装与基本使用流程](../README.md#一安装与基本使用流程)。已有求解器的研究人员可从[课题基准](#2-课题基准声明)开始。只需验证检查器时，可以直接运行[隔离示例](#4-隔离示例与异常处理)，无须安装求解器。

| 工作阶段 | 所需材料 | 预期结果 |
| --- | --- | --- |
| [环境与课题准备](#一安装后的准备) | 已安装的技能、课题说明和代码 | 明确工作目录、研究问题与验收标准 |
| [本端研发](#二四客户端交互命令与技能调用对照)及[跨端复核](#三跨端调用与权限设置) | 允许读取的资料与任务范围 | 源码位置、推导依据及待核问题 |
| [求解器示例](#四二维可压缩流动求解器课题应用示例)及[数学核验](#五数学推导核验与独立复演) | 控制方程、离散算子、初始与边界条件 | 区分可证明的性质与待计算的指标 |
| [算例与文稿验收](#六算例数据与文稿核验) | 规格、原始数据、图表与论文版本 | 覆盖报告、数据来源和改稿差异 |
| [课题交接](#七长会话恢复与多设备交接)及[常见问题](#八常见问题与处理方法) | 课题基准、阶段记录和检查报告 | 可供下一次会话或另一台设备复查的材料 |

## 一、安装后的准备

### 1. 工作环境与技能目录

配置仓库和课题目录分别保存工具与研究材料。安装时使用配置仓库的终端，日常研发时在客户端中打开课题根目录。下文示例遵循以下约定。

| 输入位置 | 操作 |
| --- | --- |
| 客户端对话框 | 提交任务、选择技能、使用斜杠命令或指定代理 |
| 课题根目录的终端 | 运行已安装的脚本，读取推导图、计算数据和文稿。相对路径从此处解析 |
| 配置仓库根目录的终端 | 运行 `install.py`、仓库回归测试及上游维护工具 |

技能目录由客户端和安装环境共同决定。即使 Windows 和 WSL 打开同一个课题目录，两侧的命令行程序、模型缓存与用户配置也可能不同。自定义安装请采用安装预演给出的实际目录。

| 客户端 | 默认技能根目录 | 命令行程序 |
| --- | --- | --- |
| Antigravity | `$HOME/.gemini/config/plugins/user-guard/skills` | `agy` |
| Codex | `$HOME/.codex/skills` | `codex` |
| Claude Code | `$HOME/.claude/skills` | `claude` |
| DeepSeek Harness（DSH） | `$HOME/.dsh/skills` | `dsh` |

在课题根目录打开终端。以下以 Codex 为例，使用其他端时只需替换第一行的技能根目录。新开终端后需要重新设置变量。

**Windows PowerShell**

```powershell
$SKILLS = "$HOME/.codex/skills"
$SCRIPTS = "$SKILLS/cae-harness/scripts"
python -B -X utf8 "$SCRIPTS/cae_harness.py" --help
python -B -X utf8 "$SCRIPTS/cae_harness.py" discover-models --json
```

**WSL 2 与 Linux**

```bash
SKILLS="$HOME/.codex/skills"
SCRIPTS="$SKILLS/cae-harness/scripts"
python3 -B -X utf8 "$SCRIPTS/cae_harness.py" --help
python3 -B -X utf8 "$SCRIPTS/cae_harness.py" discover-models --json
```

帮助命令应列出各项检查和协作命令。模型发现命令读取本侧的程序与配置记录，不发起模型任务。后文未区分系统的 Python 命令在 WSL 和 Linux 中将 `python` 换为 `python3`，并保留双引号内的变量。PowerShell 的 `Read-Host` 用于交互输入，使用 Bash 时可通过 `read -r` 为同名变量赋值。

### 2. 课题基准声明

在课题根目录创建 `.cae/project_anchors.md`。文件用于记录已确认的决定，建议将最重要的内容放在开头。当前读取上限为 2,048 字节，较长的推导、计算参数和完整试验记录应保存在课题文档中。

本例采用以下基准。数值阈值仅适用于本例规定的算子和检验条件。

```text
控制方程与指标  二维可压缩 Euler 方程，有限体积离散。周期半离散熵守恒算子的总熵残差上限为 1e-13。
已排除的方案    不将纯中心通量直接用于激波捕捉，不以全离散结果代替半离散恒等式的检验。
当前数据批次    active_batch_id = batch_202612_ec_fvm
```

尚未确定的方案另列为待确认项。更换数据批次时，先明确哪些输入、计算结果和图件需要重新生成，再更新基准及相应的覆盖规格。暂停使用的批次不参与本次统计。

### 3. 日常研发与原文核对

在客户端中提交首次只读审查任务。

> 请依据课题基准和源码，列出守恒变量、界面法向约定、初始条件和边界条件。逐项给出文件与行号。将现有材料能证明的性质和需要另行计算的指标分开，暂不修改代码或运行算例。

先抽取一个内部界面，将返回的源码位置与两侧单元的残差组装逐行核对。若左右状态的排列或法向约定不清楚，先查明数据结构与调用顺序，再讨论通量公式。检查范围确定后，才进入程序修改和算例计算。

## 二、四客户端交互命令与技能调用对照

### 1. 原生交互与任务分工

客户端负责计划、会话和工具调度。仓库提供共用的工程约定、按端分发的代理定义和可单独执行的检查脚本。下表中以 `/` 开头的命令在对话框内使用，以 `--` 开头的参数由命令行程序接收。`spawn_agent` 和 `ask_user` 等名称表示主会话可使用的原生工具。具体可用项以当前安装版本及账号为准。

| 研发环节 | Antigravity | Codex | Claude Code | DeepSeek Harness |
| --- | --- | --- | --- | --- |
| 任务澄清与规划 | `/grill-me`、`/plan` | `/plan` | `/plan` 或 Plan 模式 | `plan`、`ask_user` |
| 协作与审查 | `/teamwork`、`/swarm`、`/boost`、`run_workflow`、`/goal` | `spawn_agent`、`/agent`、`/review`、`codex review` | `Agent`、`/agents`、`/review`、`--worktree`、`--bg` | `/goal`、`subagent`、`subagent_fork`、`workflow` |
| 课题技能 | 按任务说明加载相应技能 | `$cae-harness`、`$cae-writing`、`$cae-axioms` 或 `/skills` | `/cae-harness`、`/cae-writing`、`/cae-axioms` | 通过内置技能机制读取 `skills/` |
| 会话压缩 | `/compact` | `/compact` | `/compact`、`--autocompact` | `/compact` |
| 工具与诊断 | `/plugin`、`/browser`、`/schedule`、`automation`、`/learn` | `/hooks`、`sandbox`、`plugin`、`doctor` | `/hooks`、`/doctor` | `plugin`、`--patch`、`--dump-config`、`native_file_sandbox` |

同一课题在不同客户端中的分工可以不同。使用 Antigravity 时，可先通过交互规划明确通量的适用条件。在 Codex 中，可围绕残差组装的修改执行代码审查。使用 Claude Code 时，可将跨文件的法向约定交给只读代理核对。使用 DSH 时，可通过原生工作流分别收集公式和测试依据。

### 2. 模型选择与本端子代理

在第一节模型发现命令返回的 `clients` 中找到目标端。先核对 `cli_selected`、`cli_version` 和 `cli_candidates`，确认实际选中的程序。再检查各个模型的 `evidence`。

| 记录来源 | 可以据此判断的内容 |
| --- | --- |
| `local_catalog` | 本端模型目录列出了该型号 |
| `client_config` | 客户端配置包含该型号 |
| `provider_config` | 供应商配置中存在相应映射 |
| `profile_candidate` | 仓库将该型号列为配置候选 |

账号权限、可用额度及实际返回的型号需分别确认。已有偏好由本机配置管理，切换模型前应同时核对支持的推理强度。多份程序并存时，先核对版本来源，避免将桌面内置程序与独立安装的命令行程序混为一谈。

日常任务默认使用本端能力。Antigravity、Codex 和 Claude Code 安装的 `readonly-reader` 可提取公式原文，`readonly-collaborator` 可独立推导界面通量，`readonly-auditor` 可依据已确认的指标复查结果。只读代理不负责修改文件、编译或运行算例。DSH 可通过原生 `subagent` 明确相同的职责与权限。

### 3. 课题技能选择

| 技能 | 本例中的用途 | 交付依据 |
| --- | --- | --- |
| [cae-harness](../template/user-guard/skills/cae-harness/SKILL.md) | 调用其他客户端，锁定算例规格并核对计算产物 | 调用回执、覆盖报告、数据来源 |
| [cae-axioms](../template/user-guard/skills/cae-axioms/SKILL.md) | 按需审查离散恒等式中的前提与推导步骤 | 推导图、有限解释、证明文件及复演结果 |
| [cae-writing](../template/user-guard/skills/cae-writing/SKILL.md) | 组织研究问题、图表事实与论文论证 | 原始表格、图件及新旧文稿 |

`fleet-evolve` 只在配置仓库中用于[手动全量巡检与维护](../template/user-guard/skills/fleet-evolve/SKILL.md)。课题目录不需要安装该技能。

<a id="四按需协作"></a>

## 三、跨端调用与权限设置

![本端代理与跨客户端协作的适用范围](assets/subagent-routing-decision.svg)

### 1. 复核对象与执行范围

完成本端初查后，如果需要另一客户端独立检查界面法向和符号约定，可向主会话提交以下要求。

> 请由 Claude Code 只读复核内部界面的法向约定、通量符号和残差组装，采用无头模式并允许加载技能。先预演，列出目标模型、推理强度和读取范围。确认后再执行，返回源码行号和仍需实测的条件。

无头模式通过命令行传入任务并接收结果，适合无需中途交互的审查。有头模式打开目标端的交互界面。受管的 `peer-agy`、`peer-codex`、`peer-claude` 和 `peer-dsh` 分别对应四个目标。支持代理卡片的客户端只安装指向其他端的卡片，DSH 可直接调用脚本。

跨端调用复用当前系统中目标端的登录状态。运行前确认资料可以提交给相应服务，并限定工作目录和允许修改的文件。受调端不能再次发起跨端调用。

### 2. 调用预设与单项覆盖

| 预设 | 界面与权限请求 | 技能请求 | 适用任务 |
| --- | --- | --- | --- |
| `review`，默认 | 无头、只读 | 允许 | 核对通量符号、审查补丁 |
| `clean` | 无头、只读 | 限制加载 | 独立审读原文或推导 |
| `work` | 无头、工作区可写 | 允许 | 在已获授权的模块中实现或修订 |
| `interactive` | 有头、交互操作 | 依客户端能力而定 | 需要用户参与的讨论与操作 |

可以分别指定 `--model` 与 `--effort`。界面由 `--headless` 或 `--headed` 选择，权限由 `--readonly` 或 `--writable` 选择，技能由 `--skills` 或 `--no-skills` 选择。每组显式开关只覆盖预设的对应项。`--preset work --readonly` 仍以无头方式运行，但改为请求只读。单独指定 `--headed` 不会授予写权限。

DSH 当前无法禁用技能，因此不接受默认的 `clean` 组合。Antigravity 只能在打印模式下限制技能展开。Claude Code 和 DSH 的交互启动器只打开界面，不能同时提交任务、模型或额外权限限制。关闭技能发现也不能保证外部工具和历史资料全部隔离。各端的实际传参、`--resume` 续接和 `--timeout` 超时设置见[跨端调用参考](../template/user-guard/skills/cae-harness/SKILL.md#跨端协作参数与调用接口)。

### 3. 预演与执行回执

在课题根目录预演只读审查。`--dry-run` 不启动目标模型，也不验证账号可用性。

```powershell
python -B -X utf8 "$SCRIPTS/peer_agent.py" --target claude --preset review --prompt "核对内部界面两侧的法向约定、通量符号和残差组装，给出文件和行号" --dry-run
```

预期 `status` 为 `dry_run`，`readonly` 和 `skills` 均为真。查看 `cmd`、`cwd`、`actual_model`、`model_source` 与 `effort_source`。未指定型号时由目标端的本机策略或客户端选择。若要明确指定 Codex 型号与推理强度，可在 PowerShell 中输入已确认可用的值。

```powershell
$Model = Read-Host '目标端的完整型号'
$Effort = Read-Host '该型号支持的推理挡位'
python -B -X utf8 "$SCRIPTS/peer_agent.py" --target codex --model "$Model" --effort "$Effort" --headless --readonly --no-skills --prompt "只读核对内部界面两侧的通量符号与残差组装" --dry-run
```

在 WSL 或 Linux 中，可按当前端的模型选择策略预演以下组合。`latest` 受模型目录、启用状态和供应商映射限制。

```bash
python3 -B -X utf8 "$SCRIPTS/peer_agent.py" --target codex --model latest --preset clean --prompt "只读核对内部界面两侧的通量符号与残差组装" --dry-run
```

确认目标和权限后移除 `--dry-run`。执行结束时核对终端完整输出和退出码。普通回执默认保存在任务目录的 `.agents/subagent_receipts/` 中。`requested` 与 `submitted` 分别记录原请求和提交的参数。`actual_model` 为程序解析的候选型号，`confirmed_model` 才是目标端回报的型号。`model_match` 为空时无法判断两者是否一致。

回执摘要可能截断。应回到源文件核实审查意见，缺少 `exit_code` 的记录保留为未知。仅有窗口启动结果时，另行取得实际审查结论。

<a id="三二维可压缩流动求解器课题应用示例"></a>

## 四、二维可压缩流动求解器课题应用示例

### 1. 研究问题与离散算子

本例采用有限体积法求解二维可压缩 Euler 方程。对内部界面的左右单元，先统一界面法向、左右状态排列和面积权重。若两个单元共用同一界面数值通量，向两侧守恒量收支中加入的贡献应大小相等、符号相反。核对时需同时检查通量计算和残差组装，避免在两处重复变号。

内部界面的守恒量交换对消并不足以推出熵守恒。核对离散熵关系时，还要说明熵函数与熵变量的选取、状态的适用域、重构方式和边界贡献。先把这些条件写入推导说明，再将每个条件对应到程序分支和测试。

### 2. 算例与比较条件

| 算例 | 计算前确认 | 计算后核对 |
| --- | --- | --- |
| 光滑等熵涡 `isentropic_vortex` | 周期边界、涡的平移速度、网格序列、终止时刻及参考解 | 守恒量变化、指定误差范数和观测收敛阶 |
| Sod 激波管 `sod_shock_tube` | 初始间断两侧状态、计算域、边界以及取样时刻 | 波系位置、密度和压强正性、间断附近振荡及熵耗散 |

将 `ec_weno5` 和 `baseline_roe` 作为课题中的方法标识。比较时固定算例条件、网格、输出时刻和所用误差度量。方法名称没有给出完整的离散定义，报告中还需记录重构、限制器、时间推进方法和相应参数。

基准中的 `1e-13` 仅约束周期边界下所检验的半离散熵守恒算子。计算该残差时，单独评估满足推导前提的空间算子，明确残差的定义、求和权重和归一化方式。涉及数值耗散、激波捕捉或时间推进时，应按相应离散关系另行验收。不得将这一上限直接用于两种方法的全部算例。

### 3. 设计审查与程序验证

先在最小的相邻单元组合上核对通量方向，再用周期网格检查内部界面对消和周期边界配对。若局部通量满足预期而总残差异常，逐项检查边界项、体积权重和重复累加。保存失败输入以及修改前后的残差，供另一位审查者复算。

光滑算例用于检查精度。比较不同网格的误差时，采用相同的误差范数与物理时刻，控制时间离散误差。间断算例主要考察激波捕捉和正性，不能从光滑算例的收敛阶直接推断其表现。正式批量计算前先完成第六节的规格锁定。

## 五、数学推导核验与独立复演

### 1. 从原文到目标命题

若研究结论依赖半离散熵恒等式，可以将声明前提、各步输入与输出、目标步骤以及对应原文整理为带类型的推导图。需区分“内部界面通量抵消”和“离散总熵不变”两个命题，分别列明条件。公理机器按推导图检查类型、依赖和前提，原文是否被准确转述还需独立审读。

| 所需判断 | 核验方式 | 结论范围 |
| --- | --- | --- |
| 步骤能否衔接 | `axiom_kernel.py check` | 检查静态结构、输入输出及未证前提 |
| 有限解释中是否存在反例 | 指定论域、运算表与赋值 | 目标反模型须同时满足声明前提并使目标为假 |
| 证明是否对应本课题的命题 | 提交指定 Lean 定理并加 `--run-lean` | 核对生成的期望类型、项目证明及真内核审计结果 |
| 原文是否支持所列假设与结论 | `export-faithfulness-packet` | 独立对照原文和推导图，核对遗漏、增补与适用域变化 |
| 已完成案卷能否独立复演 | `export-packet`、审批、复演和 `verify-replay` | 核对案卷、见证、独立会话及逐阶段判断 |

若某一给定状态不满足开放前提，先记录该状态不适用。一个中间步骤有反例时，检查依赖该步骤的推导。只有满足全部声明前提且违反目标结论的赋值，才构成相应的目标反模型。命令行报告中的 `countermodel_scope` 标明各类反例所作用的步骤。

### 2. Lean 环境与项目证明

在课题根目录执行下列命令，检查安装副本中的标准签名库和案卷核验所用的 Lean 资源。

```powershell
python -B -X utf8 "$SKILLS/cae-axioms/scripts/axiom_kernel.py" check-lean
python -B -X utf8 "$SKILLS/cae-axioms/scripts/axiom_gate.py" check-lean --profile cae
```

上述命令默认只作静态检查。已安装 Lean 时，在相应命令末尾添加 `--run-lean` 执行编译。标准签名库通过编译后，还需为具体命题提供对象证明。推导图及项目证明准备好后，在 PowerShell 中运行以下命令。

```powershell
$IR = (Resolve-Path -LiteralPath (Read-Host '课题推导图 JSON 文件')).Path
python -B -X utf8 "$SKILLS/cae-axioms/scripts/axiom_kernel.py" check --ir "$IR" --project-root . --output-md .cae/derivation.md
```

报告应写入单独的文件，不能覆盖输入推导图或使用硬链接。阅读判定状态和前提缺口后，按[公理技能的命令与证据要求](../template/user-guard/skills/cae-axioms/SKILL.md#四命令与证据记录)决定是否编译项目证明或导出保真包。导出前核对目标步骤与原文路径。导出成功只说明材料已经生成。

### 3. 已完成案卷的独立复演

使用阶段审查案卷时，先导出独立复演包，再按[审批、执行与验签步骤](../template/user-guard/skills/cae-harness/SKILL.md#对已完成的案卷作独立复演)交给独立的 Codex 或 Claude Code 会话。审读者逐项给出判决和依据。若资料不足，应明确指出需要补充的原文或计算工件。

复演回执记录原包和隔离副本执行前后的文件树摘要。前后摘要一致不能排除中间写入或范围外读取。普通跨端审查回执也不能代替整单复演所需的票据、执行见证和验签结果。

## 六、算例、数据与文稿核验

### 1. 批量计算前锁定覆盖规格

在课题根目录将下列内容保存为 `coverage_spec.json`。本例采用唯一批次 `batch_202612_ec_fvm`。两个算例分别用两种方法计算，每种组合交付一张图，另交付一份汇总表。实际计算与后处理由课题自己的程序完成。

```json
{
  "active_batch_id": "batch_202612_ec_fvm",
  "lineage_manifest": "batch_lineage.json",
  "require_upstream_lineage": true,
  "allow_nonfinite": false,
  "cases": ["isentropic_vortex", "sod_shock_tube"],
  "methods": ["ec_weno5", "baseline_roe"],
  "cell_artifacts": ["results/batch_202612_ec_fvm/{case}_{method}.svg"],
  "global_artifacts": ["results/batch_202612_ec_fvm/convergence_summary.csv"]
}
```

```powershell
python -B -X utf8 "$SCRIPTS/coverage_gate.py" lock-spec --spec coverage_spec.json --output .cae/coverage.lock.json
```

确认返回的 `ok` 为真，将 `spec_sha256` 和锁文件同规格一起保存。算例、方法和交付要求如有变更，应先审定新规格和适用范围，保留原有批次记录。

### 2. 原始输入与产物的对应关系

按规格运行求解器并完成后处理。每组计算保存原始 CSV 文件和同名 SVG 图件。等熵涡的基准方法对应主文件名 `isentropic_vortex_baseline_roe`。本例将原始表放在 `data` 下的批次子目录，将四张图和汇总表放在 `results` 下的同批次子目录。

下列代码应放在后处理程序末尾。它按每张图对应一份原始表、汇总表使用全部四份表的约定，写出 `batch_lineage.json`。若实际程序使用了其他输入，需要按真实依赖关系记录，不能照抄本例的数据来源。

```python
from hashlib import sha256
from pathlib import Path
import json

spec = json.loads(Path("coverage_spec.json").read_text(encoding="utf-8"))
batch = spec["active_batch_id"]
records = {}
inputs = []

def source(path):
    return {"path": path.as_posix(), "sha256": sha256(path.read_bytes()).hexdigest()}

for case in spec["cases"]:
    for method in spec["methods"]:
        name = f"{case}_{method}"
        raw = source(Path("data") / batch / f"{name}.csv")
        inputs.append(raw)
        plot = Path(spec["cell_artifacts"][0].format(case=case, method=method))
        records[plot.as_posix()] = {"sha256": source(plot)["sha256"], "upstream_inputs": [raw]}

summary = Path(spec["global_artifacts"][0])
records[summary.as_posix()] = {"sha256": source(summary)["sha256"], "upstream_inputs": inputs}
Path(spec["lineage_manifest"]).write_text(
    json.dumps({"batch_id": batch, "artifacts": records}, indent=2), encoding="utf-8")
```

### 3. 覆盖报告与数值验收

在课题根目录使用第一步保存的锁文件核对结果。

```powershell
python -B -X utf8 "$SCRIPTS/coverage_gate.py" check --target . --spec coverage_spec.json --lock-file .cae/coverage.lock.json --require-lock
```

先核对 `active_batch_id` 和 `spec_locked`，再检查下表中的产物统计。对本例给定的完整输入，预期结果如下。

| 字段 | 预期值 | 含义 |
| --- | ---: | --- |
| `expected_artifact_count` | 5 | 规格要求的四张图和一份汇总表 |
| `verified_artifact_count` | 5 | 通过检查的产物 |
| `failed_artifact_count` | 0 | 检查失败的产物 |
| `pending_artifact_count` | 0 | 仍需补充核验的产物 |

如果 `violations` 中有记录，按路径检查原始文件、批次与摘要。发现数据被替换时，先追查变更原因，再决定是否重新计算。不能仅重新生成摘要使检查通过。复杂图形若无法自动确认内容，保留待复核状态。

核对产物后，按第四节确定的离散定义从原始数据复算守恒残差、误差范数和收敛阶。程序与数学规范的一致性由这些计算校核。物理模型是否适用于目标工况，还需独立实验或观测资料确认。

### 4. 隔离示例与异常处理

尚未准备计算数据时，可在**配置仓库根目录**运行以下测试。该测试读取本节的规格与 Python 代码，在临时目录中锁定规格、构造合成算例数据和图件、记录来源并执行覆盖检查。

```powershell
python -B -X utf8 -m unittest tests.test_delivery_contracts.InstalledBehavior.test_documented_coverage_pipeline
```

退出码为 0 表示示例中的五项产物均通过检查。该测试不计算真实流场。若出现文件缺失，核对运行目录与示例文件名。处理真实资料时，恢复缺失输入或重新执行受影响的计算后再验收。

### 5. 论文撰写与数值一致性

回到课题目录。使用 `cae-writing` 先明确研究问题，再整理推导前提、图件和数据事实，最后在独立上下文中撰写正文。本例应分别说明周期半离散算子的熵关系、光滑算例的误差与间断算例的耗散表现。

将改稿前后的文稿分别保存为 `previous.tex` 和 `paper.tex`，检查数值、符号、单位以及定理量词的变化。

```powershell
python -B -X utf8 "$SCRIPTS/cae_harness.py" check-grounding --target paper.tex --before previous.tex --mode paper --strict --doc-hygiene
```

逐项回查报告指出的差异。即使数值记录未变，若将“周期边界下成立”改成“任意边界下成立”，也需要重新核实证明。静态检查不能穷尽自然语言中的条件变化。

<a id="五课题交接"></a>

## 七、长会话恢复与多设备交接

### 1. 会话恢复与原始记录

结束一个研究阶段时，更新课题基准，把已经完成的验算、代码版本、原始证据位置、未决问题及后续任务写入 `handoff/`。恢复后先检查初始约束和最新决定，再核实摘要中的文件与行号。

受管钩子按客户端与模型分配有限的恢复预算。用户原话、助手进展、课题基准和代理回执各有来源。转录中的工具结果和系统元消息不能当作用户要求。较长的记录可能省略中段或部分轮次，重要决定须保留在原始文件中。Codex 与 Claude Code 正常压缩后不在告警栏重复显示正文。Antigravity 通过原生注入机制恢复，DSH 需显式读取课题记录。

### 2. 跨设备导出

在云盘客户端排除 `.gemini/`、`.codex/`、`.claude/`、`.dsh/`、`.git/` 和运行缓存。选择课题目录外已获授权的目标目录，先在 PowerShell 中预演。

```powershell
$dest = (Resolve-Path -LiteralPath (Read-Host '已有的同步目录')).Path
python -B -X utf8 "$SCRIPTS/cae_harness.py" sync-mirror --root . --dest "$dest" --machine-tag desktop --dry-run --json
```

WSL 与 Linux 可用以下方式设置目标并预演。

```bash
read -r -p '已有的同步目录 ' dest
python3 -B -X utf8 "$SCRIPTS/cae_harness.py" sync-mirror --root . --dest "$dest" --machine-tag desktop --dry-run --json
```

核对目录、文件范围和警告后再移除 `--dry-run`。默认批量导出只处理当前课题的文本资料。`--full` 在已选择的范围内重新处理记录。跨课题历史和供应商卡片需分别选择，参数见[交接资料导出](../template/user-guard/skills/cae-harness/SKILL.md#导出课题交接资料)。二进制图件、论文 PDF 和无法确认脱敏的材料须单独审查。

接收端从 `mirrors` 目录查找对应设备、运行环境和课题路径摘要，核对批次及实际导出的文件。移动课题位置后路径摘要会改变，旧目录不会自动合并或删除。交接结束后，重新核对恢复的代码版本和数据批次，再继续下一个算例。

## 八、常见问题与处理方法

| 现象 | 排查依据与处理方法 |
| --- | --- |
| 技能目录不存在，或终端找不到脚本 | 核对第一节的变量和当前系统。回到配置仓库用相同的 `--app` 选项预演，检查自定义目录与跳过项 |
| 能打开桌面程序，但跨端调用找不到目标 | 桌面端和独立命令行程序可能分开安装。核对 `cli_candidates` 与 `cli_selected`，确认本侧已安装并登录目标端 |
| 预演返回 `2` | 先查目标类型、参数组合与嵌套限制。Codex 指定 `latest` 时也会检查本端目录。目录缺失时先在本侧刷新并重新发现模型，不要复制另一系统的私有缓存 |
| 调用超时或额度耗尽 | 超时后先检查已有文件变化与会话记录。遇到 `quota_exhausted` 立即停止调用 |
| 压缩后缺少条件或出现大段历史提示 | 核对已安装钩子的版本和来源，再回查课题基准、原话与回执。检查方式见[生命周期与授权](architecture-and-hooks.md#三生命周期与授权) |
| 保真包无法导出 | 检查步骤标识、目标是否存在、原文路径及输出目录。保真包和案卷复演包有不同的输入要求 |
| 导出报告为 `skipped` 或未找到预期材料 | 核对目标目录、设备标签、课题位置和选定范围。零退出码不能证明全部文件已导出 |
