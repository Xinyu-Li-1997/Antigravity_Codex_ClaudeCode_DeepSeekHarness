---
name: cae-harness
description: >
  提供跨四客户端与 CI 通用的纯 Python 标准库静态核验器（算例与图表覆盖校验、发版前远端 CI 校验、文档事实与论文数值定理守恒校验），
  以及跨客户端协作调度器（peer_agent）、本机可用模型探测（discover-models）与多机云盘只读导出（sync-mirror）。
---

# cae-harness 使用说明

Windows 执行 `python -B -X utf8`，WSL 与 Linux 执行 `python3 -B -X utf8`。统一入口为 [cae_harness.py](scripts/cae_harness.py)。以下命令在该脚本所在目录执行。课题路径用绝对路径表示。

## 科研与发布校验

| 命令 | 输入与验收范围 |
| --- | --- |
| `coverage_gate.py lock-spec` | 通过 `--spec` 读取算例与方法矩阵，`--output` 保存规格摘要。先锁定，再生产结果 |
| `coverage_gate.py check` | `--target` 指向课题，`--spec` 指向规格，`--lock-file` 与 `--require-lock` 强制核对摘要。启用血缘检查时，每项上游输入必须给出路径及文件 SHA-256，禁止循环依赖 |
| `cae_harness.py check-grounding` | `--target` 指定对象，`--strict --doc-hygiene` 检查依据和排版。论文模式 `--mode paper` 配合 `--before` 或 `--diff-ref` 比对改稿 |
| `release_gate.py check` | 通过 `--repo` 与 `--tag` 检查工作树、版本、远端主干、标签对象和同一轮 CI 作业，不执行发布 |

布尔选项使用 JSON 布尔值。不能确定图像可见性或单位等价时，回查工件和原文。`--allow-diff-updates` 也能放行定理漂移，须逐项核查差异报告。不得使用该开关替代科研审批。

## 跨端协作参数与调用接口

未指定其他客户端时使用本端内置代理。明确指定后可用 `peer_agent.py` 或 `cae_harness.py peer-agent` 调用本机客户端。

| 参数 | 约定 |
| --- | --- |
| `--target` | 选择 `agy`、`codex`、`claude` 或 `dsh` |
| `--preset` | `review` 使用只读模式，`clean` 另禁用技能，`work` 允许写入，`interactive` 启动交互界面 |
| `--prompt`、`--cwd` | 指令和任务目录。无头模式可从标准输入接收指令 |
| `--model`、`--effort`、`--resume` | 指定模型、推理强度与需续接的会话 |
| `--headless`、`--headed` | 选择后台或交互模式 |
| `--skills`、`--no-skills` | 指定是否加载技能 |
| `--readonly`、`--writable` | 选择只读或允许工作区写入 |
| `--timeout`、`--dry-run` | 设置超时秒数，或仅查看调用参数 |

`--model latest` 按本侧目录和推荐配置选择当前型号。明确指定的模型与推理强度优先，后台任务不会自动选择委派或持续工作模式。无目录时保留客户端原生选择并标明未核实，已知目录缺少请求的新版时报告错误。兼容供应商以当前设置为准，禁止自动换卡。

DSH 无法通过当前适配器禁用技能。Claude 和 DSH 的交互入口仅打开客户端，不接受任务、模型、会话或权限约束。不能落实的组合返回错误。子进程使用现有登录态，`UGUARD_PEER_DEPTH` 限制嵌套调用。

执行后核对 `.agents/subagent_receipts/` 中的退出码、请求与提交参数。`actual_model` 兼容原有解析结果，实际客户端报告的模型另记入 `confirmed_model`。缺失时不能推定实际选用的模型。`model_source` 和 `effort_source` 表明选取依据。客户端确认的型号与已提交的明确型号不符时，`model_match` 为假，保留 `process_exit_code`，调度结果判为失败。普通摘要回执不能用于整单公理复演。

## 独立复演

`plan` 和 `task` 仅用于导出的复演包。账本必须位于案卷项目和复演包之外，使用独立的受管目录。先核实用户批准的审读端与摘要。只选择能提供独立会话标识和完整结果的 Codex 或 Claude Code，禁止复用主会话。

```powershell
$common = @("--target", $packet, "--harness-plan-dir", $ledger, "--generator-session-id", $session, "--engine", "codex")
python -B -X utf8 cae_harness.py plan @common
python -B -X utf8 cae_harness.py plan @common --approve-sha256 $approved
python -B -X utf8 cae_harness.py task @common --clean-room --kind review --ticket-id $ticket
```

首条命令返回待核实的包摘要、候选型号、来源和推理强度。批准与执行时重新核对选择结果，票据签发后型号或挡位有变化须重新审批。`$approved` 来自实际批准，`$ticket` 使用上一条批准命令返回的编号。执行时只向临时目录复制清单及声明的数据块，复核原包和副本前后文件树。每张票据仅可尝试一次。将输出的 `--receipt` 路径、原 `--harness-plan-dir` 与 `--generator-session-id` 交给 `axiom_gate.py verify-replay`。独立评议可报告不一致或上下文不足，进程成功不代表命题获证。

## 本机巡检与镜像

`cae_harness.py discover-models` 报告本机探测结果。`cae_harness.py sync-mirror` 接受 `--root`、`--dest` 和 `--machine-tag`。`--dry-run` 预览，`--full` 重新处理选定范围。`--include-home` 会扩大至用户目录的跨课题历史，`--include-cards` 会附加供应商允许字段，两者均需明确指定。导出前复查保密范围，未配置目标时跳过。
