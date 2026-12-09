# Gemini 网页接入与 Google Drive 云端接力指南

本指南面向需要在 Gemini 网页讨论、本机执行和云端沙箱之间接续工作的工程师。在线任务通过 MCP SuperAssistant、本地 SSE 代理和 Python `stdio` 适配器进入本机 `cae_harness.py`。云端沙箱产生的文件通过 Google Drive 与 `_gemini_handoff` 批次交回本机。两条路径共用上游规则、确定性核验脚本和公理分册。

## 一、选择执行位置并核对版本

| 工作方式 | 执行位置与入口 | 文件交付及验收 |
| --- | --- | --- |
| 本机客户端研发 | Antigravity、Codex、Claude Code 或 DeepSeek Harness 原生客户端 | 按本机工作流直接编辑或隔离回写，运行规定的测试与核验 |
| Gemini 网页在线派工 | Edge 扩展经本地 SSE 代理调用 `tools/cloud-relay/cae_web_bridge.py`，再由 `cae-harness` 调度已配置客户端 | 明确项目、输入文件和会话，复用现有轻重任务判据，返回任务状态及原始回执 |
| Gemini 云端沙箱接力 | Gemini 计算机沙箱、原生 `invoke_subagent` 与 Google Drive 工具 | 使用离线核验子集，输出带外置清单的交接批次，回本机核验合入 |

接续已有项目时，先核对本地 Git 提交、云端批次的 `base_commit` 和清单。云盘文件已同步到 `_gemini_handoff` 后，还须完成合入才能成为本地现役源码。多个批次修改同一路径时，应以共同基准逐项核对增量与冲突。

本机派工继承本机规则、人工锁和验收约束。云端沙箱使用导出的离线脚本与原生子代理。新核推导图在云端离线核验最高记为 `GRAPH_TYPECHECKED_UNCOMPILED`（有限模型独立求值记为 `VERIFIED_IN_FINITE_MODEL`），现役兼容案卷最高到 `STRUCTURE_PASSED`（命题状态为 `STRUCTURE_ONLY_UNVERIFIED`）；更高验证终态依赖本机真内核校验与净室复演回执，具体条件见公理技能。

## 二、部署网页到本机的连接

### 1. 核对环境与旧服务身份

Windows 部署入口为 `tools/cloud-relay/deploy_web_bridge.py`。它使用已安装的 Python、Node.js 和 npm，并把桥接控制文件放在 `--bridge-home`。该目录必须与源码仓库、`--workspace` 项目及客户端配置目录分离。下面的通用路径应按实际部署替换。

若 3006 端口已有服务，先查询监听进程，再记录其名称和带时区的 UTC 启动时间。

```powershell
$listener = Get-NetTCPConnection -State Listen | Where-Object LocalPort -eq 3006 | Select-Object -First 1
$oldPid = $listener.OwningProcess
Get-Process -Id $oldPid |
    Select-Object Id, ProcessName, @{Name='StartedAtUtc'; Expression={$_.StartTime.ToUniversalTime().ToString('o')}}
```

将已核对的 PID 和启动时间赋给 `$oldPid` 与 `$oldStartedAtUtc`，同时传入 `--expected-proxy-pid`、`--expected-proxy-start`。部署助手要求占用端口的唯一进程为 `node`，并在停旧服务前再次核对身份。端口空闲时省略这两个参数。

### 2. 先预演，再执行部署

```powershell
$oldPid = 12345
$oldStartedAtUtc = '2026-12-06T00:00:00.0000000Z'
python -B -X utf8 tools/cloud-relay/deploy_web_bridge.py --bridge-home D:/Tools/cae-web-bridge --workspace D:/Projects/demo --expected-proxy-pid $oldPid --expected-proxy-start $oldStartedAtUtc --dry-run
python -B -X utf8 tools/cloud-relay/deploy_web_bridge.py --bridge-home D:/Tools/cae-web-bridge --workspace D:/Projects/demo --expected-proxy-pid $oldPid --expected-proxy-start $oldStartedAtUtc
```

预演输出拟写路径、客户端同步命令、固定代理依赖和连接地址。正式执行会同步 Windows 四端配置，安装脚本使用 `--skip-test`，功能验收另行完成。需要同时同步 WSL2 时，在两条命令中增加 `--wsl-distribution <发行版名>`，助手会同步该发行版内的 Codex、Claude Code 和 Antigravity。

默认项目为只读。若已获准在指定项目执行可写任务，再显式增加 `--writable-workspace`。正式部署涉及宿主配置同步、部署目录写入和旧代理替换，应按预演清单取得相应授权。

代理使用部署脚本固定的依赖和启动入口。部署过程在控制目录加锁，保存原有配置字节，再核对监听身份并替换服务。`service.json` 记录当前阶段和健康结果。失败时还原旧配置，清除本次新建的配置，保留恢复错误及旧服务是否已停止的信息。恢复配置完成后仍应核对实际监听与健康端点。

### 3. 查看生成配置并连接 Edge

生成的 `bridge-config.json` 使用当前用户已安装的 Codex harness 与安全原语，默认执行后端为 `codex:default`。代理配置登记的工具组名为 `cae_bridge`，Python 服务通过 `--config <配置文件> serve` 使用 `stdio` 承载 MCP 消息。

| 配置字段 | 含义与约束 |
| --- | --- |
| `harness_path`、`core_path` | 已安装的调度入口与安全原语文件，装载时检查路径链及文件类型 |
| `state_dir` | 位于 `bridge-home/state`，保存任务、票据和回执，与所有项目根目录互不包含 |
| `caller` | 本机调度宿主，部署助手生成 `codex` |
| `session_id` | 网页工作会话的归属，重连和重复部署沿用有效标识 |
| `engine` | 默认执行后端，任务请求限于配置所指定的客户端 |
| `allowed_roots` | 部署助手按 `workspace` 生成一个根目录，`writable` 控制可写验收任务 |
| `verification_profiles` | 部署助手生成 `grounding` 和 `repo_full`，分别对应全仓文档校核及离线回归 |

`target` 须精确匹配一个已配置根目录。每次请求列出 1–100 个相对文件路径，可写任务另列写范围。直接读取受行数及字节数约束，目录通配、客户端配置、Git 内部文件及私有运行状态按入口规则拒绝。

上述检查覆盖桥接的直接读取入口，以及显式声明的 `files` 和 `write_scope`。`files` 定义派工输入清单，原生客户端的只读沙箱约束写入。子进程实际可读范围还取决于宿主权限和已启用的其他工具，部署验收应另行核对这些边界。

部署助手将代理绑定到 `127.0.0.1:3006`，并要求唯一监听进程与新启动进程匹配、健康端点返回成功。在 Edge 的 MCP SuperAssistant 中选择 SSE，填入 `http://127.0.0.1:3006/sse`。刷新工具列表，确认 `cae_bridge` 组出现下面六项工具。新开 Gemini 对话时先插入工具说明再提交任务，扩展配置步骤参见 [MCP SuperAssistant 使用说明](https://github.com/srbhptl39/MCP-SuperAssistant#usage)。

| 工具 | 用途与主要参数 |
| --- | --- |
| `list_roots` | 查看项目根目录、读写标志和会话归属 |
| `read_file_slice` | 以 `path`、`start_line`、`end_line` 读取指定 UTF-8 文本片段 |
| `plan_task` | 以 `request_id`、`target`、`task`、`files` 创建计划，可附 `kind`、`engine`、`user_prompt`、单次 `timeout`，以及可写 `gate` 所需的 `write_scope` 与 `verification_profile` |
| `execute_task` | 按 `request_id` 启动符合放行条件的任务 |
| `task_status` | 按 `request_id` 查询任务阶段、`cae-harness` 运行状态和最终回执 |
| `task_trace` | 按 `request_id` 与字节游标 `offset` 读取 `cae-harness` 执行轨迹 |

### 4. 核对服务、停止与再次启动

日常核对时，读取部署记录并检查实际监听和健康响应。日志路径以 `service.json` 中的 `stdout_log`、`stderr_log` 为准。

```powershell
$bridgeHome = 'D:/Tools/cae-web-bridge'
Get-Content -Raw -LiteralPath "$bridgeHome/service.json" | ConvertFrom-Json
Get-NetTCPConnection -State Listen | Where-Object LocalPort -eq 3006 |
    Select-Object LocalAddress, OwningProcess
Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:3006/health'
```

停服务前，先用 `task_status` 核对正在执行的任务，并按任务授权处理后续安排。停止命令会终止代理及其进程树。再按部署记录核对端口归属、进程名称和 UTC 启动时间，下面只在三项身份及 IPv4 回环监听均匹配时执行停止。

```powershell
$bridgeHome = 'D:/Tools/cae-web-bridge'
$service = Get-Content -Raw -LiteralPath "$bridgeHome/service.json" | ConvertFrom-Json
$connections = @(Get-NetTCPConnection -State Listen | Where-Object LocalPort -eq 3006)
if ($connections.Count -ne 1 -or $connections[0].LocalAddress -ne '127.0.0.1' -or $connections[0].OwningProcess -ne $service.pid) {
    throw '监听状态与部署记录不符，请重新核对'
}
$bridgeProcess = Get-Process -Id $service.pid -ErrorAction Stop
$expectedStart = [DateTimeOffset]::Parse($service.started_at).UtcDateTime
if ($bridgeProcess.ProcessName -ne 'node' -or $bridgeProcess.StartTime.ToUniversalTime() -ne $expectedStart) {
    throw '进程身份已改变，请重新核对'
}
& taskkill.exe /PID $bridgeProcess.Id /T /F
if ($LASTEXITCODE -ne 0) { throw '停止代理失败，请检查进程状态' }
Get-NetTCPConnection -State Listen | Where-Object LocalPort -eq 3006
```

再次启动可重跑本节的部署命令，端口空闲时省略旧 PID 和时间参数。仍有旧代理时，重新查询身份后按预演结果替换。重复部署会再次同步客户端、核对固定代理依赖并重建配置，保留有效会话标识。若曾手工调整项目列表或验收命令，应先核对这次生成参数及配置备份。配置内容变化后，既有任务的配置归属检查可能拒绝继续查询，应保留原状态和日志核实。

## 三、创建计划、批准与取回结果

用 `list_roots` 确认项目，再用 `read_file_slice` 核对文件和行号。`kind` 默认为 `review`，也可取 `direction`、`math` 或 `polish` 等只读任务。`user_prompt` 保存用户原话，网页入口固定使用 `full` 隔离。大文件的 `review` 或 `math` 可由计划器派生为多个只读分片，核对请求编号与原任务后再批准。

```json
{
  "request_id": "review-demo",
  "target": "D:/Projects/demo",
  "kind": "review",
  "task": "读取 README.md，概括项目入口与验收命令。",
  "files": ["README.md"],
  "user_prompt": "请调用本机 Codex，只读核对项目入口与验收命令。"
}
```

`plan_task` 返回 `ticket_id`、`plan_hash`、`chat_brief` 和明细路径。若产生分片，适配器核对父流、分片顺序、原任务、引擎、隔离级别、文件集合与连续行段。相邻行段允许重叠，所有请求文件均须覆盖，输入摘要变更后需新建计划。

- 只读任务且计划的 `is_heavy=false` 时，返回 `phase=ready` 和 `requires_approval=false`。随后可调用 `execute_task`，执行时由 `cae-harness` 重检任务阈值。
- 重负载任务与可写 `gate` 返回 `awaiting_approval`。用户核对目标、模型、输入文件、写范围及验收命令后，在本机对相同请求和摘要登记批准。

```powershell
$planHash = '粘贴 plan_task 返回并核对无误的 plan_hash'
python -B -X utf8 tools/cloud-relay/cae_web_bridge.py --config D:/Tools/cae-web-bridge/bridge-config.json approve review-demo --plan-hash $planHash
```

MCP 的六项工具中没有批准入口。扩展的自动执行开关或卡片上的 Run 按钮触发工具调用，需要批准的任务仍受本机批准记录和票据一致性检查约束。

批准过程中要按刷新内容判断后续步骤。若 `cae-harness` 返回 `ticket_changed`，或模型、可用性、输入范围、验收命令等执行条件改变，桥接返回 `awaiting_approval`、新 `plan_hash` 和 `approval_refresh.changed_fields`，须核对新明细并明确确认。额度状态文字变化也属于需要复核的变化。

仅在底层票据已经 `APPROVED`，且完整执行流除模型目录读取时间、目录年龄和额度摘要的数值读数外均等价时，桥接才沿用原确认。此时记录 `user_confirmed_plan_hash` 与 `approval_observation_refresh`，执行仍绑定刷新后的完整票据摘要。

`plan_task` 可选传入正整数秒数 `timeout`，该值进入单次计划并参与批准一致性核对。省略时沿用 `cae-harness` 现行默认值。

在网页对同一 `request_id` 调用 `execute_task`。持票任务使用已批准票据，轻任务按创建阶段核实的规格运行并重检轻任务阈值。分片轻任务保留原分片身份及精确行段。`task_status` 查询进展，`task_trace` 支持按字节游标续读。

可写任务使用 `kind: "gate"`，目标根目录须已获写授权并配置为 `writable: true`。请求还须声明 `write_scope` 和 `verification_profile`。后者引用本机命令表，实际写范围和验收命令纳入计划供用户核对。执行沿用 `cae-harness` 的隔离工作区、验收和回写机制。

### 重复请求与中断恢复

同一会话中，`request_id` 绑定完整请求参数。相同编号和相同参数重复规划会返回已有记录，参数变化时应使用新编号。重复执行已启动或已结束任务会返回其当前状态。

任务、批准摘要和回执保存在 `state_dir`。浏览器或 `stdio` 服务重连后，使用相同配置和 `session_id` 查询原编号。配置或会话归属变化时，旧任务查询会被拒绝。心跳过期时结果标记为 `heartbeat_stale`，须结合 `cae-harness` 状态和本机日志确认进程情况，适配器不会自动重跑该任务。

### 验收与回执核对

部署验收应依次检查指定文件读取、本机只读任务、断线后查询、重复提交，以及获批的限定范围写入。每项均须保留真实返回结果。连接状态和工具列表只能证明连接及接口发现，任务交付还需核对执行回执。

`task_status` 返回完整回执或带本地路径的摘要。多片任务按批准的流标识、引擎、文件及行段逐项核对，只读性和隔离设置也须一致。遗漏分片、重复交卷或行段变化均按失败记录，即使子进程退出码为零。可写任务另查隔离修改是否已回写。详细验收约定见[日常工作流指南](workflow-guide.md)。

## 四、准备云盘同步与云端技能

### 1. Windows 与 WSL2 同步目录

在桌面版 Google Drive 的偏好设置中添加项目文件夹，选择“与 Google 云端硬盘同步”。目录会出现在云端“计算机 > 我的计算机”下。若通过“我的云端硬盘”中的快捷方式访问，应先解析其 `targetFileId`，定位真实同步目录（Windows 下云盘同步目录与客户端配置目录内的 `.lock` 锁文件已自动隔离至 `%LOCALAPPDATA%/user-guard/locks/`）。

多个客户端正在写入的 SQLite WAL 数据库应避免多机并发同步。客户端配置目录的同步用途限于只读审计与备份。

桌面版 Google Drive 不直接挂载 WSL2 网络路径。WSL2 中的大型编译项目可保留在原生 ext4 文件系统，再通过 `tools/cloud-relay/wsl_drive_sync.sh` 与 Windows 云盘镜像目录增量桥接。以下命令以 `~/proj` 和 `/mnt/d/DriveSync/wsl_workspace` 为默认路径。

```bash
source /path/to/repo/tools/cloud-relay/wsl_drive_sync.sh
push-wsl --dry-run
push-wsl
pull-handoff
list-handoff

# 若使用 rclone 直连云盘，可使用内置过滤规则
# rclone sync ~/proj gdrive:WSL_Workspace/proj --filter-from tools/cloud-relay/rclone_filter_rules.txt
```

`push-wsl` 排除构建、虚拟环境和缓存，同时保留云端交接目录。`pull-handoff` 只接收 `_gemini_handoff` 批次。同步脚本和 `rclone_filter_rules.txt` 还过滤本地凭据、私钥、会话配置及临时工作区，并禁止跟随符号链接。使用 rclone 时保留过滤范围，勿附加 `--delete-excluded`。业务仓库可将 `_gemini_handoff/` 加入 `.gitignore`，使待合入批次留在版本库之外。

### 2. 同源导出云端技能

安装器从 `template/user-guard/` 和 `template/cloud-gemini/` 组装 `cae-axioms`、`cae-harness`、`cae-writing`、`fleet-evolve` 与 `cfd-sciml-research-dossier`。导出目标须位于仓库及客户端配置目录之外，先预演再执行。

```powershell
python -B -X utf8 install.py --export-cloud-skills D:/AgentExports/cloud-skills --dry-run
python -B -X utf8 install.py --export-cloud-skills D:/AgentExports/cloud-skills
```

导出器同时同步纯标准库离线验证器（含 `cae_harness.py`、`coverage_gate.py`、`release_gate.py` 与 `cloud_handoff_guard.py`），并将四份带类型相继式标准签名库、四份既有纯核 Lean 骨架及 `KernelAudit.lean`（共九份）原字节封装为 `.lean.txt`，生成 `lean_sha256_manifest.json`、`EXPORT_MANIFEST.json` 与恢复脚本。云端或本机可运行 `restore_lean_files.py`，也可使用 `restore_text_assets.py <目录> --suffix .lean.txt --manifest <清单>`。恢复过程校验哈希和路径，兼容受支持的云同步占位符，并原子还原 `.lean` 文件。

输出目录已有的私有第三层档案按大小写不敏感规则保留。重新导出会刷新公理分册及公开的 `layer3-harness-methodology.md`，保留已有的 `layer3-theory-and-benchmarks.md`、`layer3-career-and-assets.md` 等私有材料。

## 五、云端沙箱执行与批次写回

1. 在云端加载文件处理、云盘读取和相应课题技能，使用 `drive:download_file_content` 获取源码原始字节。记录基准提交及目标范围，避免文本预览转换影响文件内容。
2. 运行 `read-plan`、`check-grounding --strict --doc-hygiene`（论文或技术报告改稿另跑 `check-grounding --mode paper` 与 `coverage_gate.py check`）、`cross-check` 与 `reconcile`。长篇学术写作按 `cae-writing` 三工件物理隔离流程推进：先核清数理推导与交付矩阵并脱壳为完整前提事实卡，再在干净上下文整篇执笔。按需还原 Lean 源码，执行 `axiom_kernel.py check-lean`、`axiom_kernel.py check` 或 `axiom_gate.py check-lean --profile cae` 静态核验及状态机推进。
3. 新核推导图经 `axiom_kernel.py export-faithfulness-packet` 导出无自评保真包，现役状态机案卷经 `axiom_gate.py export-packet` 导出无自评复演包，交由原生 `invoke_subagent` 在独立上下文盲读。压缩恢复后先核对子代理终态，再用 `cloud_handoff_guard.py resume-check --workspace "$PWD"` 盘点任务和案卷。
4. 获准写回云盘后，将交付文件按仓库相对路径放入批次目录。运行出站预检，将清单生成在批次目录外侧。

```bash
python3 -B -X utf8 skills/user/cae-harness/scripts/cloud_handoff_guard.py preflight --batch-dir "<stage_root>/<YYYYMMDD_task_slug>" --manifest-out "<stage_root>/<YYYYMMDD_task_slug>_MANIFEST.json" --base-commit "<上游基准提交哈希>"
```

预检返回 `ok: true` 后，以 `drive:create_file` 的 `base64_content: "file:///..."` 和 `mime_type: "application/octet-stream"` 上传原字节文件。批次内容落入 `_gemini_handoff/<YYYYMMDD_task_slug>/`，外置清单落入同级 `<YYYYMMDD_task_slug>_MANIFEST.json`。保留 UTF-8 无 BOM 和 LF 换行，上传后核对清单与文件完整性。

## 六、本机核验合入

WSL2 用户先运行 `pull-handoff`，核对批次目录及其同级清单已经到达。出站回执的 `host_merge_commands` 使用宿主自己的上游安装器。POSIX 环境在目标课题仓根目录设置 `USER_GUARD_INSTALLER`，值为可信上游 `install.py` 的绝对路径，依次运行回执给出的核验、预演和合入命令。Windows PowerShell 可按下例传入同一出站树摘要。

```powershell
$repoScript = 'D:/Repos/Antigravity_Codex_ClaudeCode_DeepSeekHarness/install.py'
$batchDir = '_gemini_handoff/20261206_demo_task'
$treeSha = '<从出站回执核对的 batch_tree_sha256>'
python -B -X utf8 $repoScript --repo-root . --handoff-tree-sha256 $treeSha --verify-handoff $batchDir
python -B -X utf8 $repoScript --repo-root . --handoff-tree-sha256 $treeSha --apply-handoff $batchDir --dry-run
python -B -X utf8 $repoScript --repo-root . --handoff-tree-sha256 $treeSha --apply-handoff $batchDir
git --no-pager status --short
git --no-pager diff
python -B -X utf8 -m unittest discover -s tests -p "test_*.py"
```

正式合入入口同时核对批次树摘要、清单、源文件字节与 Git 状态。工作区有未提交的重叠文件或自基准以来分叉时，先人工解决冲突，再预演合入。每个目标文件采用原子替换；遇到外部文件系统错误时用 `git status` 和 `git diff` 核查已完成部分。通过适用的文档、代码与算例测试，审阅并提交后再按保留策略清理批次。
