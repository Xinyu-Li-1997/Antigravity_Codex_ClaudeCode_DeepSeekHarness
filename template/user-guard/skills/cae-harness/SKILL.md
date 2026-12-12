---
name: cae-harness
description: >
  提供跨四客户端与 CI 通用的纯 Python 标准库静态核验器（算例与图表覆盖校验、发版前远端 CI 校验、文档事实与论文数值定理守恒校验），
  以及跨客户端协作调度器（peer_agent）、本机可用模型探测（discover-models）与多机云盘只读导出（sync-mirror）。
---

# cae-harness 命令参考

从本机已安装的技能目录调用 [cae_harness.py](scripts/cae_harness.py)。运行前核实任务和写入范围。

<a id="找到入口并选择任务"></a>

## 命令入口与任务选择

在 `cae-harness` 目录打开 PowerShell，设置后文共用的路径。

```powershell
$Skill = (Get-Item -LiteralPath .).FullName
$Scripts = Join-Path $Skill 'scripts'
$Harness = Join-Path $Scripts 'cae_harness.py'
$Project = (Resolve-Path -LiteralPath (Read-Host '课题根目录')).Path
python -B -X utf8 $Harness --help
```

Windows 使用 `python -B -X utf8`，Linux 和 WSL 使用 `python3 -B -X utf8`。相对路径一般从启动命令的当前目录解析。给子命令加 `--help` 查看参数。

| 要完成的工作 | 统一入口后的子命令 | 同义写法或独立入口 |
| --- | --- | --- |
| 查找客户端和模型 | `discover-models` | `discover_models` |
| 调用另一客户端 | `peer-agent` | `peer_agent` 或 [peer_agent.py](scripts/peer_agent.py) |
| 锁定算例规格并核对结果 | `coverage-gate` | `coverage_gate` 或 [coverage_gate.py](scripts/coverage_gate.py) |
| 核对文稿与改稿差异 | `check-grounding` | 使用统一入口 |
| 核对并批准独立复演包 | `plan` | 使用统一入口 |
| 启动一次独立复演 | `task` | 使用统一入口 |
| 导出课题交接资料 | `sync-mirror` | `sync_mirror` |
| 核验发版条件 | `release-gate` | `release_gate` 或 [release_gate.py](scripts/release_gate.py) |

独立脚本接收子命令后的参数。核对 `$LASTEXITCODE` 与报告。

<a id="核对本机客户端与模型"></a>

## 本机客户端与模型检查

```powershell
python -B -X utf8 $Harness discover-models --json
```

读取本技能的 [公共配置](fleet_profile.json) 与本机覆盖，`--root` 可改为读取指定上游配置仓库的模板。`--json` 改变标准输出格式，`--output` 另存 JSON 报告。该命令不发起模型任务。

- 在 `clients` 中核对 `cli_candidates`、`cli_selected`、`cli_version` 和 `cli_status`。程序存在、已选中可执行程序、配置存在是不同事实。`partial` 表示只核实了部分候选。`not_found`、`unverified` 或 `prerelease_only` 时，先检查本侧安装和搜索路径。
- `cache_client_version` 记录生成模型缓存的程序版本。出现 `version_conflict` 时，核查各程序来源和缓存新旧。Windows 与 WSL 应在各自环境检查。
- 模型的 `evidence` 区分本机目录 `local_catalog`、客户端配置 `client_config`、供应商配置 `provider_config` 和基线候选 `profile_candidate`。检查 `issues` 中的异常。清单无法证明账户有权限、额度充足或模型实际运行过。

## 跨端协作参数与调用接口

未点名其他客户端时只用本端内置代理。指定目标后先预演。

```powershell
$Review = @('peer-agent', '--target', 'claude', '--cwd', $Project,
            '--preset', 'review', '--prompt', '核对离散边界通量，列出依据和行号')
python -B -X utf8 $Harness @Review --dry-run
```

预演输出 `cmd`、模型、挡位和权限请求，不启动目标客户端，不写普通回执。实际执行时移除 `--dry-run`。客户端复用现有登录环境。跨端子进程带有 `UGUARD_PEER_DEPTH` 标记，只允许一层跨端调用。

### 预设与覆盖顺序

`--target` 必填。`--preset` 默认取 `review`，同组开关互斥，显式开关只覆盖对应列。

| `--preset` | 执行界面 | 权限请求 | 技能请求 |
| --- | --- | --- | --- |
| `review` | 后台 | 只读 | 保留 |
| `clean` | 后台 | 只读 | 请求关闭 |
| `work` | 后台 | 工作区可写 | 保留 |
| `interactive` | 交互 | 可写 | 保留 |
| 显式覆盖 | `--headless` 或 `--headed` | `--readonly` 或 `--writable` | `--skills` 或 `--no-skills` |

例如 `--preset work --readonly` 仍是后台任务。`--preset clean --writable` 已请求写权限，不能作为只读审查证据。`--headed` 单独使用仍继承 `review` 的权限。Claude 与 DSH 的窗口启动器不提供权限和技能控制，回执相应项为 `null`。

### 各端实际支持范围

| `--target` | 后台执行与文件权限 | 关闭技能的边界 | 交互与续接 |
| --- | --- | --- | --- |
| `agy` 或 `antigravity` | 打印模式收发流式 JSON。只读用 `--mode plan --sandbox`，写入用 `--mode accept-edits` | `--disable-slash-commands` 仅作用于打印模式。交互模式请求禁用技能会被拒绝 | `-i` 启动交互界面，两种模式均可传 `--resume` |
| `codex` | `exec --json` 配合 `read-only` 或 `workspace-write`，后台不等待交互审批 | `skip_host_skill_discovery` 跳过宿主技能发现，其他来源仍须检查 | 后台可续接，未续接时使用 `--ephemeral`。交互模式拒绝 `--resume` |
| `claude` | 只读请求 `dontAsk` 并限制内置工具为 `Read,Grep,Glob`，写入使用 `acceptEdits`。外部 MCP 服务权限须独立核查 | 请求 `--disable-slash-commands`，保留登录环境 | 后台可续接，未续接时关闭会话持久化。`--desktop` 仅启动窗口 |
| `dsh` 或 `deepseek` | `headless` 配置使用原生只读或工作区写入权限，关闭交互审批 | 不支持 `--no-skills`，默认 `clean` 组合会被拒绝 | 后台把 `--resume` 映射为 `--session-id`。`web` 仅启动界面 |

Claude 与 DSH 打开界面请使用 `--preset interactive`，不传指令、模型、挡位、续接标识或显式权限与技能开关。窗口启动成功不能证明完成了工作。任何客户端的 `clean` 均只表示请求相应限制，涉及保密材料时还要核对文件边界、外部工具和服务授权。

### 指令、模型与运行时间

- `--cwd` 指定任务目录，默认当前目录。只读约束针对受调客户端，调度器仍需在任务目录写回执。
- `--prompt` 直接传入指令。未给出非空指令且预设不是 `interactive` 时，若标准输入已重定向，入口读到文件末尾。后台执行将指令写入子进程标准输入并关闭管道。AGY 使用单行 JSON，DSH 在命令末尾附加 `-`。
- `--model` 接受完整型号、配置别名和简称。`latest` 优先按版本选择，`best` 优先按配置中的模型系列选择。二者都受目录、启用状态及供应商配置限制。Claude 优先当前激活的配置，DSH 的 `latest` 优先配置中的默认型号。未指定时按本端策略选择，未能确认时可能由客户端自行决定。
- `--effort` 显式指定推理挡位。已声明可选挡位时，超出范围即报错。AGY 型号末尾的挡位不得与显式参数冲突。自动选择排除 `ultra` 和 `persistent`。Claude 兼容服务未声明挡位时，默认由客户端处理。
- 已知型号被停用、缓存缺少要求的型号或供应商卡片未激活时，应核对配置和账号。未收录的完整新型号可原样提交，来源标为 `unverified_request`。DSH 后台只要提交模型或挡位，就通过临时 `--patch` 指定 `deepseek-official`，结束后清理补丁。使用其他供应商前应先确认选择。
- `--resume` 接受目标客户端已有的会话标识。续接沿用历史上下文，不适合作独立盲审。`--timeout` 以秒计，默认 `0` 等待任务结束。正值限制子进程等待时间，超时后尝试回收进程树。AGY 的打印超时按整数秒传递。

### 查验普通回执

回执默认写到任务目录的 `.agents/subagent_receipts/`，主目录创建失败时尝试 `state/receipts/`。回执为最多 2048 字节的 JSON 摘要。核实 `receipt_id`、`timestamp`、`target`、`preset` 和 `duration_sec` 后，再比对以下证据。

| 核对内容 | 字段与判读 |
| --- | --- |
| 请求与提交 | `requested` 为原请求，`submitted` 为实际装配参数。`model_source` 与 `effort_source` 说明选择依据 |
| 型号确认 | `actual_model` 是调度器解析的型号。`confirmed_model` 来自客户端事件。`model_match` 为空表示无法判定，为假表示两者不一致 |
| 执行结果 | `process_exit_code` 记录进程结果，`exit_code` 记录调度结果。`summary` 和 `key_findings` 可能截断，须回查完整输出与原文件 |

参数、嵌套或选型检查失败通常返回 `2`，启动前拒绝可能没有回执。进程成功但确认型号不符时调度返回 `2`，回执写入失败时返回 `1`。超时返回 `124`，其他子进程失败通常保留其非零退出码。中断或超时后先查文件变化与已有会话，遇 `quota_exhausted` 立即停试。

## 锁定算例并检查产物

运行算例前，用 `lock-spec` 锁定已批准的 `coverage_spec.json`。妥善保存原始锁文件。

```powershell
$Spec = Join-Path $Project 'coverage_spec.json'
$Lock = Join-Path $Project '.cae/coverage.lock.json'
python -B -X utf8 $Harness coverage-gate lock-spec --spec $Spec --output $Lock
```

`--spec` 必填。省略 `--output` 时只在终端返回 `spec_sha256`。产物生成后用原始锁验证。不得为消除缺项而重写锁。

```powershell
python -B -X utf8 $Harness coverage-gate check --target $Project --spec $Spec --lock-file $Lock --require-lock
```

- `cases` 与 `methods` 分别定义非空、不重复的算例轴与方法轴。`cell_artifacts` 路径同时含 `{case}` 和 `{method}`，`case_artifacts` 只含 `{case}`，`global_artifacts` 不用占位符。产物路径相对于 `--target`，不得越出根目录。
- `active_batch_id` 确定现役批次，`lineage_manifest` 默认取 `batch_lineage.json`。清单以 `batch_id` 标识批次，`artifacts` 按产物相对路径记录 `sha256`。指定非空批次后，默认核查上游。`upstream_inputs` 为非空数组，每项须有 `path` 和 `sha256`，禁止自引用、循环和混用归档输入。
- `allow_nonfinite` 默认关闭，与 `require_upstream_lineage` 均须使用 JSON 布尔值。`data_contracts` 可为表格指定 `header` 或为 JSON 结果指定 `json_pointer`。锁定前核实这些约定。
- `check` 必须传 `--target` 与 `--spec`。`--require-lock` 要求有外部锁，`--expected-spec-sha256` 可直接提供受保护的预期摘要，优先于 `--lock-file`。省略强制选项且未提供锁时，检查本身不能证实规格未变。
- 比对 `expected_artifact_count`、`verified_artifact_count`、`failed_artifact_count` 和 `pending_artifact_count`。`--render-images` 可用本机可选渲染后端进一步核查待定的 PDF、JPEG 或 PNG。无法判定的图件仍需复核。覆盖检查不验算离散守恒、误差范数或收敛阶。

## 检查技术文档与论文改稿

```powershell
python -B -X utf8 $Harness check-grounding --target $Project --strict --doc-hygiene
python -B -X utf8 $Harness check-grounding --target "$Project/paper.tex" --root $Project --mode paper --before "$Project/previous.tex" --strict
```

| 参数 | 用法 |
| --- | --- |
| `--target`、`--root` | 前者为文件或目录，默认当前目录。后者为依据所在根目录，省略时由目标推导 |
| `--mode` | 默认 `auto`。技术文档用 `software`（别名 `doc`），论文用 `paper`。`axioms` 会提示改用公理核验器 |
| `--base-ref`、`--allow-from-file` | 指定文档事实核查的 Git 基线，或多次补充可核实的依据文件。不能代替论文旧稿 |
| `--doc-hygiene`、`--hygiene-only` | 前者加入结构与排版检查。后者侧重文档结构，不可与 `--base-ref` 或 `--allow-from-file` 合用 |
| `--before`、`--diff-ref` | 两者互斥。前者仅用于单文件旧稿，后者把当前文件或目录与指定 Git 提交比较 |
| `--strict`、`--output` | 前者使违规检查返回 `2`，后者另存 JSON。不得覆盖待审原文 |

核对 `ok`、`checked_file_count`、`finding_count` 和 `findings`。改稿应检查 `conservation_diff` 中的科学量归属、单位、符号、数量级和定理量词。`--allow-diff-updates` 也可放行定理变化，仅在变更获批且逐项复核后使用。单位或前提无法可靠解释时回查原文和原始数据。

## 对已完成的案卷作独立复演

`plan` 与 `task` 只处理 `cae-axioms` 导出的复演包。开始前确认该技能与本技能安装在同一技能根目录下，案卷已满足整单导出条件，源代码和输入保持不变。导包与验签会更新案卷。在课题树外选择获批的独立目录，使用空包目录。事先确认审读端和材料范围。

### 导包与预览

填写生成案卷的真实主会话标识，审读端限 `codex` 或 `claude`。复演不接受普通预设、自定义指令或会话续接。

```powershell
$Gate = Join-Path (Split-Path -Parent $Skill) 'cae-axioms/scripts/axiom_gate.py'
$CaseFile = (Resolve-Path -LiteralPath (Read-Host '案卷 JSON 文件')).Path
$ReviewRoot = (Resolve-Path -LiteralPath (Read-Host '已获授权的独立复演目录')).Path
$Packet = Join-Path $ReviewRoot 'packet'
$Ledger = Join-Path $ReviewRoot 'ledger'
$Session = Read-Host '生成案卷的会话标识'
$Engine = Read-Host '获准的审读端 codex 或 claude'

function Invoke-CaeReviewJson {
    param([string]$Entry, [string[]]$Options)
    $lines = & python -B -X utf8 $Entry @Options
    if ($LASTEXITCODE -ne 0) { throw ($lines -join [Environment]::NewLine) }
    ($lines -join [Environment]::NewLine) | ConvertFrom-Json
}

$Export = Invoke-CaeReviewJson $Gate @('export-packet', '--case', $CaseFile, '--output-dir', $Packet)
$Common = @('--target', $Packet, '--harness-plan-dir', $Ledger,
            '--generator-session-id', $Session, '--engine', $Engine)
$Preview = Invoke-CaeReviewJson $Harness (@('plan') + $Common)
if ($Preview.packet_sha256 -ne $Export.packet_sha256) { throw '复演包摘要已变' }
$Preview | ConvertTo-Json -Depth 6
```

`--target` 与 `--harness-plan-dir` 指向互不包含的包目录和账本目录。预览、审批和执行共用 `$Common` 中的四个必填参数。预览状态为 `pending`，核对 `packet_sha256`、`engine` 和 `selection` 中的型号、来源与推理挡位。复演按 `latest` 选择，要求有本端目录或当前供应商配置依据。

### 确认授权并执行

收到对本次摘要和选型的明确批准后再执行下一段。不得用自动复制预览摘要代替用户审批。

```powershell
$Approved = Read-Host '经用户批准的完整包摘要'
if ($Approved -cne $Preview.packet_sha256) { throw '审批摘要不匹配' }
$Ticket = Invoke-CaeReviewJson $Harness (@('plan') + $Common + @('--approve-sha256', $Approved))
if ($Ticket.status -ne 'APPROVED' -or -not $Ticket.ticket_id) { throw '未取得有效票据' }
foreach ($field in 'model', 'effort', 'source') {
    if ($Ticket.selection.$field -cne $Preview.selection.$field) { throw '选型已变，请重新审批' }
}
$TaskOptions = @('task') + $Common + @('--clean-room', '--kind', 'review', '--ticket-id', $Ticket.ticket_id)
$Run = Invoke-CaeReviewJson $Harness $TaskOptions
$Run | ConvertTo-Json
```

`task` 再次核对票据、摘要、目标、主会话及选型，每张票据只允许一次尝试。独立会话在临时副本中读取 `manifest.json` 和声明的数据块。核对原包与副本的前后变化。快照一致仅能证明未检出净变化，仍需核实外部工具权限。

复演目录保留审批票据、核对记录和完整回执。`$Run.receipt` 指向完整回执，`result.content` 保存独立审读原文。每一关须给出理由和 `consistent`、`inconsistent` 或 `insufficient_context` 之一，缺少材料时还须列出 `requested_paths`。独立会话标识必须与案卷生成者不同。

### 验签与结果解释

```powershell
$Evidence = @()
$Verify = @('verify-replay', '--case', $CaseFile, '--packet', $Packet,
            '--receipt', $Run.receipt, '--ticket-id', $Ticket.ticket_id,
            '--harness-plan-dir', $Ledger, '--generator-session-id', $Session)
$Result = Invoke-CaeReviewJson $Gate ($Verify + $Evidence)
$Result | ConvertTo-Json -Depth 6
if (-not $Result.upgraded_case_terminal) { throw '尚未取得整单终态' }
$Report = @('report', '--case', $CaseFile, '--readonly', '--require-verified')
Invoke-CaeReviewJson $Gate ($Report + $Evidence)
```

新回执中的 `scope_evidence` 记录只读请求和两个文件树的前后摘要。`packet` 对应原包，`stage` 对应隔离副本。校验器要求两处的前后快照一致。复算时，将 `snapshot` 按键排序并序列化为 UTF-8 JSON，保留 Unicode 字符，去掉分隔符旁的空格，不附加末尾换行。计算这些字节的 SHA-256，与四个摘要逐一核对。`intermediate_writes_observed` 和 `out_of_scope_reads_observed` 为 `null` 表示未监测，不能用前后快照判定执行期间的全部访问。旧回执按原格式核验。

按案卷要求与实际授权设置 `$Evidence`。只有准许重跑已锁定的本地探针时，才加入 `--allow-probe-exec`。需要 Lean 编译时加入 `--run-lean`，Windows 经 WSL 调用时同时加入 `--wsl-lean`。普通跨端摘要不能作为复演回执。

整单验签须核对 `upgraded_case_terminal`、`current_state` 和 `t_assertion_level`。`VERIFIED_NO_T` 未获准对目标作肯定断言。需要肯定断言时用 `--require-t-asserted` 检查 `VERIFIED_T_ASSERTED`。单关导出 `--stage` 不能单独使整单升格。

执行失败先保留原始证据。若上下文不足，核对请求后经批准用 `export-packet --include-path` 补充课题内的相对路径并重新导包。型号、文件或授权变化时，重新预览并申请新票据。判决冲突时回查命题和证据，不得改写回执。

## 导出课题交接资料

```powershell
$Dest = (Resolve-Path -LiteralPath (Read-Host '已批准的同步目标目录')).Path
$Mirror = @('sync-mirror', '--root', $Project, '--dest', $Dest, '--machine-tag', 'desktop', '--json')
python -B -X utf8 $Harness @Mirror --dry-run
```

`--root` 默认为当前目录。`--dest` 也可写作 `--target-dir`。目录与设备标签先取显式值，其次取 `UGUARD_CLOUD_SYNC_DIR`、`UGUARD_MACHINE_TAG`，最后按本机配置解析。设备标签默认 `desktop`，仅用字母、数字、下划线和连字符。

核实范围和保密要求后再移除 `--dry-run`。默认只处理本课题，`--full` 在相同范围内重新处理已有会话。`--include-home` 会额外遍历用户目录下跨课题的会话及工件，`--include-cards` 会附加供应商卡片允许字段。两者默认关闭。敏感文本和无法自动判定的二进制工件须另行复查。

结果位于目标的 `mirrors` 目录，依设备、运行环境和课题路径摘要分开。目录迁移会改变摘要。`--json` 输出结构化报告，非交互输出也使用 JSON。未配置目标时返回 `skipped` 和退出码 `0`。核对各类数量、警告和实际文件，不能仅凭零退出码认定交接已完成。

## 核验软件发布条件

### 确认授权范围

生成提案和检查发布条件是两个独立操作。使用受管 Codex 钩子的主会话可在提交固定后，在配置仓库或已安装的 Codex 技能中执行以下只读命令。`$Scripts` 与 `$Project` 按本页第一节设置。

```powershell
$Tag = Read-Host '待发布的三段数字版本标签，使用大写 V 前缀'
python -I -B -X utf8 "$Scripts/release_gate.py" propose --repo $Project --tag $Tag
```

1. 维护者先核对唯一的 GitHub `origin`、完整提交和标签。将生成的纯文本作为主会话完整最终答复原样展示，不加引文、代码围栏或其他说明。命令本身不签发授权。
2. 仅当上述提案已被当前会话登记，用户下一轮单独答复“同步并发布”或“同意提案”加空格和对应编号时，才进入权限复核。这里的同步仅指把该提交推送至 `origin/main`。其他三项为创建标签、推送标签和发布同名 GitHub Release。每项一次，提案发出四小时后失效。单独回复“撤回授权”可撤销。
3. 仅有“可以”、夹带其他指令、来源不明、提案被修改、仓库或提交已变时，均不据此放行。短答不覆盖安装、全局写入、其他分支或直接 API 调用。缺少提案原文或必要事件时，可使用完整的“授权推送 main 分支”或“授权发布”加空格和精确标签。审批与预检都不能替代另一项。

### 逐阶段预检

`release-gate check` 只做发布前检查。`--tag` 必填，`--repo` 默认当前目录，`--remote`、`--branch` 和 `--workflow` 默认分别为 `origin`、`main` 和 `ci.yml`。下例假定 `$Project` 是待发布仓库根目录。

```powershell
$Tag = Read-Host '已确认的新标签'
python -B -X utf8 $Harness release-gate check --repo $Project --tag $Tag --stage tag_create
```

上游仓库使用大写 `V` 前缀。正式检查核对工作树、分支、提交中的版本与发布日期、公开资料和 SSH 签名。上游维护者先按[维护规程](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/blob/main/template/user-guard/skills/fleet-evolve/SKILL.md)配置仓库外的发布签名者信任文件。未配置信任、签名无效、签名者未获信任或敏感信息未处理时，不生成生产回执。

核验远端主干与精确提交的最新推送工作流。所有必选矩阵作业须成功，重复使用 `--required-job` 只能增加要求。`--api-json-file` 仅用于离线测试，夹具不能产生生产放行凭据。

| `--stage` | 标签条件 |
| --- | --- |
| `tag_create`，默认 | 本地与远端均无同名或大小写冲突的标签 |
| `push_tag` | 本地唯一的受信任签名附注标签，其内部名称与直接目标均符合提案，远端尚无对应标签 |
| `release_create` | 本地和远端的精确标签对象相同，另查标签推送的独立工作流，核对全部必选作业 |

各项操作须获明确授权。Codex 发布钩子要求每阶段从已安装的 Codex 技能目录用隔离解释器单独准备回执。

```powershell
$Stage = Read-Host '本次获批阶段'
python -I -B -X utf8 "$Scripts/release_gate.py" check --repo $Project --tag $Tag --stage $Stage --prepare-hook
```

生产检查应同时满足 `ok=true`、`production_release_ready=true`、`fixture_mode=false`。预检回执限时、单次有效，不能代替发布授权。按 `violations` 核对提交、标签和工作流。待远端成功后重新预检。已发布标签不可移动。

## 退出码速查

`coverage-gate` 与 `release-gate` 返回 `1` 表示检查未通过，`2` 通常表示参数或环境错误。`plan`、`task` 返回 `2` 时先查票据和尝试记录。普通文稿检查有问题也可返回 `0`，验收时启用 `--strict`。
