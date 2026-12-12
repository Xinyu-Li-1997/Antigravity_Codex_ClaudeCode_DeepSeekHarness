# 科学计算与工程研发使用指南

[首页](../README.md)介绍首次安装。本指南从打开课题开始。只做一次代码或公式检查，读前两节即可。已有计算数据时接着看[验收示例](#三二维可压缩流动求解器课题应用示例)。需要独立意见时看[按需协作](#四按需协作)，换设备前看[课题交接](#五课题交接)。

## 一、安装后的准备

### 1. 区分三种输入位置

- 在**客户端对话框**里交代任务、指定代理或调用技能。以 `/` 开头的交互命令取决于客户端，不能直接粘贴到 PowerShell。
- 在**课题根目录的终端**里运行已安装的脚本。相对路径从这里解析，算例和论文留在课题中。
- 在**配置仓库根目录的终端**里运行 `install.py`、维护检查和仓库测试。自行开发的课题无须包含这些文件。

### 2. 找到本端的技能目录

选择安装在当前环境中的一端。下表以默认路径为例，自定义安装时按预演列出的实际路径替换。

| 当前端 | 技能根目录 | 客户端命令行程序 |
| --- | --- | --- |
| Antigravity | `$HOME/.gemini/config/plugins/user-guard/skills` | `agy` |
| Codex | `$HOME/.codex/skills` | `codex` |
| Claude Code | `$HOME/.claude/skills` | `claude` |
| DeepSeek Harness | `$HOME/.dsh/skills` | `dsh` |

在课题根目录打开终端，以 Codex 为例设置变量。只改第一行即可换成其他端。Windows PowerShell 使用下面的写法。

```powershell
$SKILLS = "$HOME/.codex/skills"
$SCRIPTS = "$SKILLS/cae-harness/scripts"
python -B -X utf8 "$SCRIPTS/cae_harness.py" --help
python -B -X utf8 "$SCRIPTS/cae_harness.py" discover-models --json
```

WSL 或 Linux 使用下面的写法。后文使用 `python` 的命令在这里改用 `python3`。新开终端要重新设置变量。

```bash
SKILLS="$HOME/.codex/skills"
SCRIPTS="$SKILLS/cae-harness/scripts"
python3 -B -X utf8 "$SCRIPTS/cae_harness.py" --help
python3 -B -X utf8 "$SCRIPTS/cae_harness.py" discover-models --json
```

第一条命令应列出子命令。第二条读取当前环境的安装和模型证据。先看目标端 `cli_selected` 与 `cli_version`，再看 `models` 中的 `evidence`。`local_catalog` 来自本机目录，`client_config` 与 `provider_config` 来自已配置项，`profile_candidate` 仅为推荐候选。它们都不能证明账号有权限或额度。

若没有脚本，回到配置仓库核对安装目标和跳过项。若没有可用 CLI，先在目标操作系统内完成该端的安装与登录。模型缺失时在本端核实可选型号和缓存来源，勿复制另一环境的私有缓存。

### 3. 给出第一条课题指令

> 只读审查当前课题。请先列出你找到的控制方程、初值、边界条件和验收脚本。为每条结论给出文件名和行号。找不到的内容单列，先不运行算例。

检查返回的文件和行号。把确认过的方程、精度要求、已否决路线及唯一现役数据批次写入 `.cae/project_anchors.md`。没有确定的条件保留为待确认项。后续会话先读这份文件，再检查工作区变化。

## 二、四客户端交互命令与技能调用对照

### 1. 先决定是否需要分工

默认在当前端完成。需要本端协作时可以说“让只读代理提取原文，再由另一位核对推导”。`readonly-reader` 整理原文和行号，`readonly-collaborator` 做独立推导或审阅，`readonly-auditor` 按验收条件核对结果。编译、测试和文件改动留给有权限的会话。DSH 可通过原生子代理明确分工。

![选择本端或跨端执行](assets/subagent-routing-decision.svg)

下表是寻找原生入口的索引。斜杠命令在客户端输入，`--` 开头的是启动参数。`spawn_agent`、`ask_user` 等工具由主会话调用。不同客户端版本、插件和账号可能提供不同入口，先用客户端帮助确认。原生功能不会自动变成跨端参数。

| 研发环节 | Antigravity (`agy`) | Codex (`codex`) | Claude Code (`claude`) | DeepSeek Harness (`dsh`) |
| --- | --- | --- | --- | --- |
| **方案澄清与分步规划** | `/grill-me`（逐项确认设计分支）、`/plan` | `/plan` 交互规划模式 | `/plan`（或 `Plan` 模式） | `plan` 规划模式、`ask_user` 交互组件 |
| **多代理协作与长时任务** | `/teamwork`、`/swarm`、`/boost`、`run_workflow`、`/goal` | `spawn_agent`、`/agent`、`/review`（及 `codex review`） | `Agent`、`/agents`、`/review`、`--worktree`、`--bg` | `/goal`、`subagent`、`subagent_fork`、`workflow` |
| **三项领域技能调用** | 按任务描述自动按需加载 | 输入 `$cae-harness`、`$cae-writing`、`$cae-axioms` 或 `/skills` | 直接输入 `/cae-harness`、`/cae-writing`、`/cae-axioms` 斜杠命令 | 按任务描述由内置 `skills/` 自动加载 |
| **上下文压缩与恢复** | `/compact`（按钩子策略恢复） | `/compact`（钩子从本地记录恢复三项关键上下文） | `/compact` 或 `--autocompact`（钩子恢复关键上下文） | `/compact`（内置上下文压缩，建议配合基准声明文件） |
| **只读代理与跨端卡片** | `readonly-*` 与 `peer-{codex,claude,dsh}` | `readonly-*` 与 `peer-{agy,claude,dsh}` | `readonly-*` 与 `peer-{agy,codex,dsh}` | 内置 `subagent` 或命令行调用 `peer_agent.py` |
| **钩子确认、扩展与诊断** | `/plugin`、`/browser`、`/schedule`、`automation`、`/learn` | `/hooks`（首次确认信任）、`sandbox`、`plugin`、`doctor` | `/hooks`、`/doctor`、`ccswitch_admin.py` 切换卡片 | `plugin`、`patch`、`dump-config`、`native_file_sandbox` |

### 2. 按任务选技能

| 目标 | 可以发给主会话的指令 | 交付时核对 |
| --- | --- | --- |
| 软件、数据与图件检查 | “用 cae-harness 检查本批次规格、数据来源和图件，先报告缺项。” | [核验命令](../template/user-guard/skills/cae-harness/SKILL.md)、退出码和未确认项 |
| 论文或技术文档 | “用 cae-writing 整理科学问题，确认前提及图表事实后再独立成稿。” | [写作流程](../template/user-guard/skills/cae-writing/SKILL.md)、旧稿与新稿差异 |
| 形式化审查 | “用 cae-axioms 区分声明前提、条件推导、反例及对象证明。” | [公理证据要求](../template/user-guard/skills/cae-axioms/SKILL.md)、证明与工程对象的绑定 |

`fleet-evolve` 只在配置仓库维护时手动使用。[全量巡检](../template/user-guard/skills/fleet-evolve/SKILL.md)分别检查宿主程序、插件、远程服务及本端配置。日常课题不需要加载它。

## 三、二维可压缩流动求解器课题应用示例

本例演示如何验收已有求解器的结果。仓库提供检查器，计算和后处理需要使用课题自己的程序。若只想先试通流程，可从配置仓库运行文末给出的隔离测试。

### 1. 明确控制方程与待验收指标

在 `.cae/project_anchors.md` 记录二维可压缩 Euler 方程、有限体积离散、已排除的方案和唯一现役数据批次。本例沿用 `batch_202612_ec_fvm`。数值试验前先确定初值、边界与通量的适用条件。

光滑等熵涡采用周期边界，检查网格收敛和离散守恒。周期半离散熵守恒算子的总熵残差验收上限为 `1e-13`。激波管另行核查初始间断、边界影响、正性及熵耗散。带数值耗散的重构、激波捕捉格式和时间推进结果不能直接套用半离散熵守恒等式。

### 2. 先锁定覆盖规格

将下列内容保存为 `coverage_spec.json`。示例要求四份对比图和一份汇总表。上线计算前根据课题已批准的算例、方法和图件格式确定规格。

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

### 3. 保留原始输入与产物的对应关系

保存锁后再运行算例和后处理。应得到四份原始 CSV、四张 SVG 与一份汇总 CSV。例如等熵涡与基准方法的输入和图件主文件名均为 `isentropic_vortex_baseline_roe`，扩展名分别为 `.csv` 和 `.svg`。

下例约定每张图来自 `data` 下同批次同名 CSV，汇总表使用本批次全部原始表格。仅在实际依赖关系符合该约定时采用。将下列逻辑接在后处理程序末尾，联同产物保存 `batch_lineage.json`。不得用重新计算摘要的方式掩盖数据更换。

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

### 4. 核验结果与论文

第一条命令检查覆盖范围与数据血缘。完成论文改稿后，将旧稿与新稿分别保存为 `previous.tex` 和 `paper.tex`，再执行第二条。

```powershell
python -B -X utf8 "$SCRIPTS/coverage_gate.py" check --target . --spec coverage_spec.json --lock-file .cae/coverage.lock.json --require-lock
python -B -X utf8 "$SCRIPTS/cae_harness.py" check-grounding --target paper.tex --before previous.tex --mode paper --strict --doc-hygiene
```

检查预期、已验证、失败和待确认的产物数量。复杂图形无法由静态检查确认可见性时，保留待核查状态。图件和数据完整性检查不能替代守恒残差、误差范数与收敛阶的验算。

使用 `cae-writing` 时，先明确科学问题并列出前提，再核对图表和原始数据，最后在独立上下文成稿。改稿后核查单位、数值符号和定理量词。若需要形式化审查，另按 `cae-axioms` 的证据要求准备推导图和证明文件。

### 5. 复查证据边界

想先练习数据验收，可在**配置仓库**运行下列测试。它从本节提取规格与血缘代码，在临时目录构造样例，退出码为零表示示例流程可用。

```powershell
python -B -X utf8 -m unittest tests.test_delivery_contracts.InstalledBehavior.test_documented_coverage_pipeline
```

回到**课题根目录**后，下面两条命令可检查已安装的 Lean 资源。要编译，另需本机 Lean 工具链并加 `--run-lean`。检查资源、编译签名库和证明某个数值算子是三项不同的工作。

```powershell
python -B -X utf8 "$SKILLS/cae-axioms/scripts/axiom_kernel.py" check-lean
python -B -X utf8 "$SKILLS/cae-axioms/scripts/axiom_gate.py" check-lean --profile cae
```

涉及具体命题时，按[命令与证据记录](../template/user-guard/skills/cae-axioms/SKILL.md#四命令与证据记录)提供推导图、项目根目录和对象证明。完成案卷后，如需第二个独立会话复演，依次[导出案卷、预览、审批、执行和验签](../template/user-guard/skills/cae-harness/SKILL.md#对已完成的案卷作独立复演)。普通审查回执不具备整单验签所需的证据。

## 四、按需协作

### 1. 先点名，再确定权限

> 请用 Claude Code 复核边界通量的符号，只读、无头、允许技能。先给出预演的模型来源、挡位和命令，等我确认再运行。

主会话会选择本端可用的跨端代理卡片或调用 `peer_agent.py`。`peer-agy`、`peer-codex`、`peer-claude`、`peer-dsh` 分别代表四个目标，本端不重复安装自己的卡片。DSH 可直接运行脚本。每次只跨一层，受调端不能继续转调。跨端调用复用目标端在当前环境的登录态，可能把任务材料提交给相应服务。先确认资料外发范围。

### 2. 预演一次真实的参数组合

在课题根目录运行。`--dry-run` 只展示拟用命令，既不发送任务，也不会核实账号是否可用。

```powershell
python -B -X utf8 "$SCRIPTS/peer_agent.py" --target claude --preset review --prompt "核对边界通量符号，给出文件和行号" --dry-run
```

预期看到 `status` 为 `dry_run`，`readonly` 和 `skills` 均为真。核对 `cmd`、`cwd`、`actual_model`、`model_source` 与 `effort_source`。首次尝试时可以省略模型和挡位，让本机策略或目标客户端选择。需要明确指定时，将下面的变量设置为目标端实际支持的值。

```powershell
$Model = Read-Host '目标端的完整型号'
$Effort = Read-Host '该型号支持的推理挡位'
python -B -X utf8 "$SCRIPTS/peer_agent.py" --target codex --model "$Model" --effort "$Effort" --headless --readonly --no-skills --prompt "只读核对通量符号" --dry-run
```

在 WSL 或 Linux 中也可以直接按本端策略选择最新候选。

```bash
python3 -B -X utf8 "$SCRIPTS/peer_agent.py" --target codex --model latest --preset clean --prompt "只读核对通量符号" --dry-run
```

即使只预演，Codex 也要校验本端模型目录。若返回 `2` 并提示目录缺失，先在该环境登录 Codex，确认模型列表已刷新，再运行 `discover-models` 复查。

### 3. 按需要覆盖默认项

| 选择 | 直接说法 | 实际效果 |
| --- | --- | --- |
| `review`，默认 | “请另一端只读审查” | 后台执行，允许技能 |
| `clean` | “请独立阅读，限制加载技能” | 后台只读，请求关闭技能。DSH 不支持该组合 |
| `work` | “允许在指定工作区改代码” | 后台可写，允许技能。先划定文件范围 |
| `interactive` | “打开目标端，由我交互操作” | 请求交互界面。Claude 与 DSH 只打开窗口 |

模型与推理强度由 `--model` 和 `--effort` 指定。`latest` 受本机目录、供应商映射和端内配置约束。预设只决定界面、权限和技能三个维度。分别用 `--headless` 或 `--headed`、`--readonly` 或 `--writable`、`--skills` 或 `--no-skills` 覆盖对应项。比如 `--preset work --readonly` 会把可写改为只读。`--headed` 本身不会授予写权限。

各端对技能的限制不同。禁用斜杠命令不能保证外部工具或历史上下文全部隔离。Antigravity 的技能限制只在打印模式生效。Claude 与 DSH 交互启动不能携带任务、模型或额外限制。不可落实的组合应先解决报错。具体限制、续接 `--resume` 和超时 `--timeout` 见[跨端参数表](../template/user-guard/skills/cae-harness/SKILL.md#跨端协作参数与调用接口)。

### 4. 执行并核对回执

确认后从预演命令中去掉 `--dry-run`。检查终端中的完整输出和退出码。普通任务执行后，在课题的 `.agents/subagent_receipts/` 找到相应 JSON。回执记录本次调用结果，不是费用凭证。先对照 `requested` 与 `submitted`，再看 `confirmed_model` 及 `model_match`。客户端未回报型号时保留未知。`exit_code` 缺失也不能判为成功。

遇到返回码 `2` 先查型号、选项组合与嵌套限制。超时后先核对任务是否已留下改动。遇到 `quota_exhausted` 立即停止。只有界面启动记录时，另行取得任务结果。最终结论仍要回查源文件、日志和数值判据。

## 五、课题交接

先更新课题基准，将已完成事项、原始证据位置、未解决问题和下一条任务写入 `handoff/`。重开会话时先请主会话区分用户原话、代理摘要与可复核的结果。Antigravity、Codex 和 Claude Code 的受管钩子可辅助恢复，DSH 需显式读取课题记录。

跨设备时，将云盘客户端设置为忽略 `.gemini/`、`.codex/`、`.claude/`、`.dsh/`、`.git/`、依赖和运行缓存。选择获准的课题目录外的目标，在 PowerShell 预览。

```powershell
$dest = (Resolve-Path -LiteralPath (Read-Host '已有的同步目录')).Path
python -B -X utf8 "$SCRIPTS/cae_harness.py" sync-mirror --root . --dest "$dest" --machine-tag desktop --dry-run --json
```

核对目标、课题范围和警告后再移除 `--dry-run`。默认只汇集当前课题的文本资料。`--full` 重新处理同一范围的内容。跨课题历史和供应商卡片分别需要额外选择，详见[交接参数](../template/user-guard/skills/cae-harness/SKILL.md#导出课题交接资料)。二进制图件、论文 PDF 和未能确认脱敏的内容单独审查。

目标的 `mirrors` 目录按设备、运行环境和课题路径摘要分开。换目录后摘要会变，旧资料不会自动合并或删除。接收端要核对课题、批次和实际导出的文件。看到 `skipped` 或零退出码时仍须检查是否有需要的产物。
