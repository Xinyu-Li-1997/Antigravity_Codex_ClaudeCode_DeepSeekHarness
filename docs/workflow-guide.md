# 科学计算与工程研发使用指南

日常研发从课题根目录开始。由当前客户端完成方案、实现和验证。需要其他客户端时，先明确审查对象、运行权限及交付要求。架构与安装行为见[运维参考](architecture-and-hooks.md)，参数定义见[校验与协作技能](../template/user-guard/skills/cae-harness/SKILL.md#跨端协作参数与调用接口)。

![选择本端或跨端执行](assets/subagent-routing-decision.svg)

## 一、安装后的准备

以 Windows PowerShell 为例。使用其他客户端时，将路径前缀改为对应的技能目录。WSL 与 Linux 使用 `python3 -B -X utf8`。

```powershell
$SCRIPTS = "$HOME\.codex\skills\cae-harness\scripts"
python -B -X utf8 "$SCRIPTS\cae_harness.py" --help
python -B -X utf8 "$SCRIPTS\cae_harness.py" discover-models
```

四端均可使用三项课题技能。Antigravity、Codex 和 Claude Code 通过钩子辅助保存指令、检查工具输入和恢复上下文。DSH 以原生命令和文件沙箱为主，开始任务时应显式读取课题基准。

## 二、四客户端交互命令与技能调用对照

| 研发环节 | Antigravity (`agy`) | Codex (`codex`) | Claude Code (`claude`) | DeepSeek Harness (`dsh`) |
| --- | --- | --- | --- | --- |
| **方案澄清与分步规划** | `/grill-me`（逐项确认设计分支）、`/plan` | `/plan` 交互规划模式 | `/plan`（或 `Plan` 模式） | `plan` 规划模式、`ask_user` 交互组件 |
| **多代理协作与长时任务** | `/teamwork`、`/swarm`、`/boost`、`run_workflow`、`/goal` | `spawn_agent`、`/agent`、`/review`（及 `codex review`） | `Agent`、`/agents`、`/review`、`--worktree`、`--bg` | `/goal`、`subagent`、`subagent_fork`、`workflow` |
| **三项领域技能调用** | 按任务描述自动按需加载 | 输入 `$cae-harness`、`$cae-writing`、`$cae-axioms` 或 `/skills` | 直接输入 `/cae-harness`、`/cae-writing`、`/cae-axioms` 斜杠命令 | 按任务描述由内置 `skills/` 自动加载 |
| **上下文压缩与恢复** | `/compact`（钩子恢复 ≤ 8,000 字符关键上下文） | `/compact`（钩子从本地记录恢复三项关键上下文） | `/compact` 或 `--autocompact`（钩子恢复关键上下文） | `/compact`（内置上下文压缩，建议配合基准声明文件） |
| **只读代理与跨端卡片** | `readonly-*` 与 `peer-{codex,claude,dsh}` | `readonly-*` 与 `peer-{agy,claude,dsh}` | `readonly-*` 与 `peer-{agy,codex,dsh}` | 内置 `subagent` 或命令行调用 `peer_agent.py` |
| **钩子确认、扩展与诊断** | `/plugin`、`/browser`、`/schedule`、`automation`、`/learn` | `/hooks`（首次确认信任）、`sandbox`、`plugin`、`doctor` | `/hooks`、`/doctor`、`ccswitch_admin.py` 切换卡片 | `plugin`、`patch`、`dump-config`、`native_file_sandbox` |

Windows 与 WSL 分别执行模型发现命令。先核对 `cli_selected` 和版本来源，再看模型的 `evidence`。`local_catalog` 表示本端目录有该条目，`client_config` 与 `provider_config` 表示已配置，`profile_candidate` 只表示公共推荐。这些信息不能证明账号已取得模型权限。

具体能力以当前客户端提供的命令和权限为准。新开会话时先核对基准声明与当前工作区。恢复摘要中的代理结论须回查原文件。缺少退出码的历史记录按未知状态处理。

## 三、二维可压缩流动求解器课题应用示例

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
python -B -X utf8 "$SCRIPTS\coverage_gate.py" lock-spec --spec coverage_spec.json --output .cae/coverage.lock.json
```

### 3. 保留原始输入与产物的对应关系

每次后处理以当前批次的原始数据为输入。下例约定每张图来自 `data` 下同批次同名 CSV，汇总表使用本批次全部原始表格。仅在实际依赖关系符合该约定时采用。将下列逻辑接在后处理程序末尾，联同产物保存 `batch_lineage.json`。不得用重新计算摘要的方式掩盖数据更换。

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

```powershell
python -B -X utf8 "$SCRIPTS\coverage_gate.py" check --target . --spec coverage_spec.json --lock-file .cae/coverage.lock.json --require-lock
python -B -X utf8 "$SCRIPTS\cae_harness.py" check-grounding --target paper.tex --before previous.tex --mode paper --strict --doc-hygiene
```

检查预期、已验证、失败和待确认的产物数量。复杂图形无法由静态检查确认可见性时，保留待核查状态。图件和数据完整性检查不能替代守恒残差、误差范数与收敛阶的验算。

使用 `cae-writing` 时，先明确科学问题并列出前提，再核对图表和原始数据，最后在独立上下文成稿。改稿后核查单位、数值符号和定理量词。若需要形式化审查，另按 `cae-axioms` 的证据要求准备推导图和证明文件。

## 四、按需协作

```powershell
python -B -X utf8 "$SCRIPTS\peer_agent.py" --target claude --preset review --prompt "核对边界通量符号，给出文件和行号" --dry-run
```

需要最新模型时，先在上面的预演命令中加入 `--model latest`。明确知道型号时可以直接传完整标识。若本侧目录缺少目标，应先通过该侧客户端核实账号和模型目录。不要从另一台机器或另一系统复制私有缓存。

核对预演中的权限和目标后再执行。`review` 用于只读检查，`clean` 进一步限制技能注入，`work` 仅用于已授权的写任务。`interactive` 用于打开交互界面。完整复演使用技能说明中的专用审批、审读和验签流程。

## 五、课题交接

云盘客户端应忽略四端私有状态目录、`.git` 和运行缓存。选择已获授权的同步目标后，先预览当前课题的导出范围。

```powershell
python -B -X utf8 "$SCRIPTS\cae_harness.py" sync-mirror --root . --dest $dest --machine-tag desktop --dry-run
python -B -X utf8 "$SCRIPTS\cae_harness.py" sync-mirror --root . --dest $dest --machine-tag desktop
```

输出按设备、运行环境和课题目录摘要分开存放。课题目录迁移后，摘要会变化。旧目录不自动合并或删除。历史会话和供应商卡片需要额外选择导出范围。普通批处理仅汇集当前课题的文本资料。图片、PDF 和其他未经文本脱敏的二进制工件须另行审核交付。
