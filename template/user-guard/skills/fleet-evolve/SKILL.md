---
name: fleet-evolve
description: >
  在上游配置仓库手动发起四客户端全量扫描、全面更新、版本核查和配置维护。
  每次全面检查都要覆盖桌面应用、独立 IDE、命令行程序、编辑器扩展、远程组件、模型与受管配置。
  先检查当前系统和可访问的对侧环境，报告缺口，按用户批准的范围更新并复核。
---

# fleet-evolve 维护规程

只在含 `install.py` 和 `template/user-guard/plugin.json` 的上游配置仓库使用。技能和扫描器随上游源码维护，不向课题目录或客户端技能目录分发。手动触发，不在登录、对话、压缩、结束会话或定时任务中自动运行。

## 一、确认工作区和任务

在配置仓库根目录运行。Windows 使用 PowerShell，WSL 与 Linux 将 `python` 换成 `python3`。

```powershell
python -B -X utf8 template/user-guard/skills/fleet-evolve/scripts/fleet_state.py --repo . status
```

确认 `workspace_mode` 为 `upstream_config_repo`，核对 `phase`、版本、提交、`core_sha256` 与 `release_sync`。在普通课题中缺少上游路径会返回 `not_upstream_config_repo` 和退出码 `2`。已有待审提案、重启复核或损坏状态时先辨明归属。读取状态不授予写入权限。

| 用户的任务 | 执行范围 |
| --- | --- |
| 全量扫描、全面更新、检查全部客户端或四家相关载体（`full`） | 每次从第二节完整扫描开始。更新后以相同范围重扫。只请求扫描时交付报告即止 |
| 明确限定本机或某项的只读巡检（`audit`） | 按指定范围使用本地扫描、`--probe-apps`、`--audit-upgrade` 或 `discover-models`，在报告中注明范围 |
| 现有实现的整理和加固（`hygiene`） | 依据已批准的规格修复、测试和核对文档，不主动升级外部程序 |

单独指定文件的局部开发任务按授权处理，无须启动维护状态机。

## 二、每次手动全量扫描

```powershell
python -B -X utf8 install.py --full-scan
```

只读扫描当前系统，并在 Windows 和 WSL 间调用同一份仓库中的本地扫描。每个对侧只执行 `--offline --local-only`，由发起侧集中查询公开版本。程序不调用模型，不读取会话正文，不发送本地路径、供应商卡片或模型清单。公开请求仅使用固定来源和公共产品标识。禁止将扫描参数与安装、卸载、预演或单端选择混用。

- `--offline` 跳过公开版本查询，保留本机安装证据与仓库已测基线。离线报告不能用来证明当前最新版。
- `--local-only` 只检查发起侧，适用于明确限定范围或排查互操作故障。普通 Linux 只检查当前环境。
- Windows 逐个列出 WSL 发行版。停止的发行版不自动启动，容器管理的专用系统也单独列出。Windows 与 WSL 需要能读同一个本地磁盘上的仓库，并能找到对应系统的 Python。无法互访时，在两侧各自运行本地扫描，保留各自报告并人工核对。不能用同一侧的两份结果代替。
- 输出为 JSON。退出码 `0` 表示请求范围内的清单已返回，可能仍有更新、配置差异或待确认项。退出码 `2` 时检查参数、`summary.incomplete_environments`、各环境的 `errors` 和 `coverage.missing`。有宿主未覆盖时不得声称全量完成。

### 如何看报告

PowerShell 中可以将同一次扫描保留在变量里，避免查看不同字段时重复联网。

```powershell
$report = python -B -X utf8 install.py --full-scan | ConvertFrom-Json
$code = $LASTEXITCODE
$report.summary
foreach ($side in $report.environments) {
    $side.id
    $side.coverage
    $side.rows | Where-Object { $_.status -ne 'not_found' } |
        Select-Object client,surface,host,status,version,comparison,release_key
}
```

先查 `summary.incomplete_environments`，再看 `updates`、`conflicts`、`needs_review` 和 `unavailable_sources`。`inventory_complete` 只核对登记范围的覆盖与探测异常。每个环境的 `coverage.expected` 和 `reported` 按客户端、载体与宿主去重。多份旧缓存不能补齐漏掉的载体。`audit.all_aligned` 只对应配置检查。实际是否就绪还要看账号、权限、运行验证和重启复核。

| 证据 | 如何判读 |
| --- | --- |
| `rows` 中的 `client`、`surface`、`host`、`source` | 分别给出所属产品、载体、宿主和证据来源。`shared` 代表编辑器等共享宿主 |
| `installed`、`running`、`cached`、`interop` | 分别为安装记录、运行证据、缓存和跨侧入口。扩展登记不能证明已启用。只有服务器目录不能证明正在服务 |
| `not_found`、`manual`、`unknown`、`incompatible` | 分别为已检查位置未发现、需人工核查、证据不足、平台或身份不相容。均不能推断为已更新 |
| `release_key` 与 `releases` | 先核对相同产品、渠道、平台和架构，再读版本、来源与状态。`staging_percentage` 表示分批发布比例，账号不一定已获推送 |
| `comparison` 与 `vs_baseline` | 前者对照公开版本，后者对照仓库已测版本。`current`、`update_available`、`newer_than_snapshot`、`unknown` 分别为相同、可更新、高于参考值、无法比较 |

### 按载体核对

| 对象 | 每次必查的内容 | 易误判处 |
| --- | --- | --- |
| Antigravity | App、独立 IDE、`agy`、编辑器扩展、IDE 远程服务、旧语言服务与 SSH 组件、Python SDK | 独立 IDE 用 `ideVersion` 和构建摘要，区分编辑器内核、App 和 Windows 提供的启动入口。用 `windows_ide` 核对 WSL 包 |
| Codex | 桌面包、独立及内置 CLI 候选、守护进程部署目录和运行版本、插件、编辑器扩展、SDK | Windows 商店包用 `package_version` 对照 MSIX。`appServerVersion` 才能证明运行版。信任记录与 `hash_verified` 分开报告 |
| Claude Code | 桌面端、CLI、编辑器扩展、插件缓存、CC Switch、供应商配置和 SDK | 核对 `registered`、`pinned`、`prerelease`、目标平台和公开正式版。扩展版本与 CLI 分别判定 |
| DeepSeek Harness | 桌面端、内置与独立 CLI、Web 入口、配置目录、原生沙箱、插件机制 | 桌面包跟随已识别的发行通道，独立程序参考 npm 渠道。Web 入口不能证明服务正在运行。无官方标识时保留未知 |
| 共享环境 | VS Code 正式与预览版、本地与远程包、Cursor、Antigravity IDE、JetBrains、Zotero MCP、四端受管规则与技能 | 同一扩展在不同宿主分别检查。WSL 的 `windows_editor` 用于比对构建。插件目录数不能代替插件启用清单 |

检查常见安装位置、当前解释器和常见全局 npm 目录。非标准路径、其他虚拟环境、浏览器、云端账号、远程主机、手动集成与未登记的第三方产品需另核。对每个 `manual` 或 `unknown` 项，列出可复核的依据或无法核实的原因。不要为消除空项安装用户未选择的客户端。

每次更新都对照四家官方发行说明和下载目录，检查有没有新增产品、改名、拆分、弃用或新增的编辑器宿主。将新增项和当前清单逐一比对，缺少探针时先列入报告。新增自动检查须同步维护[本地注册表](scripts/surface_inventory.py)、[固定发行源](scripts/surface_releases.py)、[完整性检查](scripts/fleet_scan.py)和离线反例。探测阶段不得自动改写代码。

## 三、核对模型与原生能力

在每个实际使用的环境分别运行以下命令。详细输出只保留在本机。

```powershell
python -B -X utf8 install.py --audit-upgrade
python -B -X utf8 template/user-guard/skills/cae-harness/scripts/cae_harness.py discover-models --json
python -B -X utf8 install.py --dry-run --yes
```

1. 对照 `summary.evaluated_clients`、`skipped_clients`、`recommended_actions`、`evolution_signals` 和 `capability_matrix`。检查模式指南缺项、钩子、插件、工具协议及仍需人工验证的功能。`--help` 匹配只记录为 `detected_heuristic`。不得据此宣称 `supported_verified`。
2. 对照[公共配置](../cae-harness/fleet_profile.json)中的 `client_capability_baselines`、`native_agent_profiles`、`capability_ledger`、`subscription_matrix`、`runtime_tunables` 和五类任务角色。区分主会话、原生子代理、跨端目标、模型目录、供应商映射及账号实际可用性。只检查获准范围内的私有覆盖 `fleet_profile.local.json`，不得提交。
3. 对照[代理规格](../../../_shared/agents_spec.json)与[跨端参数](../cae-harness/SKILL.md#跨端协作参数与调用接口)，核对四种预设、单项覆盖、权限、技能限制、`UGUARD_PEER_DEPTH`、回执与当前客户端支持范围。点名的型号或约束不可用时停止，遇 `quota_exhausted` 不再重试。
4. 整理当前版本、候选版本、证据、差异、建议动作、风险、备份与回退方法。明确别名、旧缓存和不可验证项。未经授权不刷新缓存、不切换供应商、不清理用户文件、不改冻结公理。维护观测的证据上限为 `VERIFIED_NO_T`。

## 四、获批后实施与复核

推荐模型、推理强度和运行参数，写入全局目录或切换主会话，强耦合编译工具链的 ABI 升级，以及推送、打标和正式发布分别需要明确授权。已有授权仅适用于相应操作、对象与有效期。用真实会话标识登记具体提案。获批后才执行 `approve`。

```powershell
$State = 'template/user-guard/skills/fleet-evolve/scripts/fleet_state.py'
$Session = Read-Host '本端当前会话的真实标识'
$Proposal = Read-Host '要交给用户审阅的具体方案'
$Pending = python -B -X utf8 $State --repo . propose --session-id "$Session" --summary "$Proposal" | ConvertFrom-Json
$ProposalId = $Pending.state.proposal_id
if ($LASTEXITCODE -ne 0 -or -not $ProposalId) { throw '提案未登记' }
$Pending.state
```

停在这里，将提案和差异交给用户。收到对该提案的明确批准后，在原终端执行下一段。

```powershell
if (-not $Session -or -not $ProposalId) { throw '缺少会话或提案标识' }
python -B -X utf8 $State --repo . approve --session-id "$Session" --proposal-id "$ProposalId"
if ($LASTEXITCODE -ne 0) { throw '审批登记失败，停止实施' }
```

工作区或方案变化时重审。配置更新由安装器执行，源码变更单独开发与验收。多文件软件包独立部署，先核实官方来源、摘要和签名。保留原渠道、用户锁定策略与可恢复备份。尊重个人配置及未受管文件。

- 更新后按原范围再运行 `--full-scan` 与 `--audit-upgrade`。核对选中的程序、扩展登记、服务实际版本和模型来源。交互程序使用真实终端验证，服务核对实际进程。未测试的登录、配额与模型执行明确列出。
- 修改源码或文档后执行[本地验收](../../../../docs/architecture-and-hooks.md#五科研证据与发布)。检查安装副本、文档脱敏、离线测试和平台矩阵。安装了 `agy` 时运行 `agy plugin validate --strict template/user-guard`。数学与数值判据保持原强度。
- 重启验证前固定提交和工作区，在第一轮会话所在的原终端记录目标客户端。

```powershell
$Master = Read-Host '重启复核的目标客户端'
python -B -X utf8 $State --repo . record-pass1 --session-id "$Session" --target-master "$Master"
if ($LASTEXITCODE -ne 0) { throw '未能记录第一轮结果' }
```

重启后在新会话中重新读取用户要求、状态与部署文件，核对配置和本机巡检报告。确认读回完成后，在配置仓库根目录用新会话自己的真实标识完成后续步骤。两侧分别验收。

```powershell
$State = 'template/user-guard/skills/fleet-evolve/scripts/fleet_state.py'
$NewSession = Read-Host '重启后本端会话的真实标识'
python -B -X utf8 $State --repo . verify-pass2 --session-id "$NewSession"
if ($LASTEXITCODE -ne 0) { throw '第二轮核对失败，保留状态锁' }
python -B -X utf8 $State --repo . clear --verified --readback-done --session-id "$NewSession"
if ($LASTEXITCODE -ne 0) { throw '未完成复核，检查状态锁' }
$Status = python -B -X utf8 $State --repo . status | ConvertFrom-Json
$Status.phase
$Status.saved.readback_verified
$Status.saved.completed_checks
```

核实 `IDLE`、读回标记和实际完成的检查项。不得伪造会话或以强制清锁代替复核。发布时按[发布预检](../cae-harness/SKILL.md#核验软件发布条件)分别核实远端主干、精确提交、全部必选作业、标签及 Release。不得移动已发标签。另核对[历史版本证据](../../../../.timestamps/README.md)和 Zenodo 归档。最后分列仓库修改、测试、实际部署、已验证项与待确认项。

## 五、公开前检查与发布后取证

### 公开资料和提交来源

在配置仓库根目录执行。仅有源码压缩包时，无法检查 Git 提交或标签签名。Git 操作前先核实当前分支、暂存文件和审批范围。

```powershell
$Tool = 'template/user-guard/skills/fleet-evolve/scripts/release_evidence.py'
python -I -B -X utf8 $Tool audit --repo .
python -I -B -X utf8 $Tool audit --repo . --ref HEAD
```

默认检查暂存区和当前提交身份。`--ref HEAD` 检查已经提交的文件及提交说明。提交、打标或发布前，可重复使用 `--message-file` 指定待用的 UTF-8 说明文件，`-` 表示标准输入。维护者应复核将要提交和对外展示的完整文字，另查图片、附件及敏感内容的上下文。检查失败时先处理问题，再重新暂存并核对。

持续集成以 `--base` 和 `--ref` 接收起止提交的完整哈希。拉取请求另加 `--require-dco`，逐笔核对新增提交作者与来源声明，排除平台临时生成的合并提交。来源声明与密码学签名分别核验。归属范围见[资产许可清单](../../../../asset-licenses.json)，贡献要求见[贡献指南](../../../../CONTRIBUTING.md)。

### 历史邮箱与源码快照

公开新的完整仓库镜像、迁移平台或申请收录开发历史前，先使用完整本地仓库检查。以下命令沿用上节的 `$Tool`，仅在本机读取 Git 对象，不提交存档请求。

```powershell
python -I -B -X utf8 $Tool history --repo .
$HistoryStatus = $LASTEXITCODE
$Tag = Read-Host '待核对的精确版本标签'
python -I -B -X utf8 $Tool history --repo . --snapshot $Tag
$SnapshotStatus = $LASTEXITCODE
```

| 场景 | 检查范围与处置 |
| --- | --- |
| 完整历史 | 默认 `--scope all` 核对本地全部引用可达的作者、提交者、标签、消息、引用名、目录项及文件对象，包含备份引用。仅当 `complete` 与 `full_history_ok` 均为真时，才通过所查范围内的历史邮箱检查。否则停止新增完整历史传播 |
| 当前开发线 | `--scope main` 检查当前 HEAD 及其可达标签，使用前先核实当前分支。该结果不能用于批准整仓传播 |
| 单版交付 | `--snapshot` 接受完整提交标识或精确版本标签。退出码按指定文件树判定，另行保留 `history_ok` 与 `full_history_ok`。核对 `snapshot_ok` 后，还要检查实际分发的压缩包、元数据与说明 |

退出码 `0` 表示所选范围未发现需处理的邮箱，`1` 表示检出风险，`2` 表示检查未完成。脚本只报告计数和类别。文件对象按内容去重，数量可能少于版本文件数。该检查覆盖本地可达对象，不能反映其他人的克隆、远端隐藏引用或已经发布的全部副本。

全历史命中而单版文件树通过时，可以单独审查经核验的源码压缩包。避免公开包含祖先对象的 Git 仓库和备份包。推送已有分支前，另用 `audit --base` 与 `--ref` 检查实际新增提交，包括在最终版本中已删除的内容。对于历史隐私异议，先私下核对受影响的范围和原有签名，避免在公开报告中提供可反查地址的线索。

### 独立的签名信任依据

正式发布使用已授权的 SSH 签名密钥。通过独立可信渠道核对维护者公钥指纹，将允许的签名者记录保存在仓库外的本机文件中。采用 OpenSSH 的 allowed signers 格式，每行填写维护者标识、密钥类型和公钥。不得写入私钥，也不能直接使用待签版本提供的公钥作为信任依据。

为当前进程设置 `UGUARD_RELEASE_SIGNERS`，值为该文件的绝对路径。未设置时读取 Git 全局配置 `gpg.ssh.allowedSignersFile`。不接受仓内路径、符号链接或多重硬链接。正式预检按[发布命令参考](../cae-harness/SKILL.md#核验软件发布条件)执行，核实提交、签名附注标签及两次工作流。GitHub 显示的验签状态另行检查。

### 核实正式发布和存档

以下命令只用于本配置仓库。按需使用具有只读权限的 `GH_TOKEN` 查询 GitHub。请使用固定版本 DOI 对应的数字记录号，切勿用项目 DOI 代替。

```powershell
$Tag = Read-Host '已发布标签'
$Record = Read-Host 'Zenodo 固定版本记录号'
$Out = Read-Host '仓库外的本地证据目录'
python -I -B -X utf8 $Tool verify --repo . --tag $Tag --record $Record
python -I -B -X utf8 $Tool collect --repo . --tag $Tag --record $Record --output $Out
```

`verify` 只读核对签名、不可变发布、主干和标签工作流、两个 DOI 及归档的文件清单与内容。`collect` 通过同样检查后保存以标签和记录号命名的 JSON 及原始 ZIP。同一目标可重复核对，遇到内容冲突则保留原件并停止。退出码 `0` 表示所请求的检查通过，`1` 表示未通过，`2` 表示参数或检查条件有误，`3` 表示尚未取得所需记录。归档可在正式发布后稍晚出现。未核验的时间戳单列为 `not_checked`。

### Software Heritage 源码核验

`verify` 和 `collect` 从 Zenodo 固定版本记录读取 `swh.swhid`。有标识时，先从已核实的 ZIP 计算目录和文件对象，再只读核对 Software Heritage 快照、发布对象、目录结构、路径、文件大小和摘要。查询不发送 GitHub 令牌，不提交存档请求，也不上传仓库历史。

| `software_heritage.status` | 含义与处理 |
| --- | --- |
| `verified` | 该版本的存档目录与 ZIP 内容一致。`collect` 在原目录另存 `.swh.json`，保留原报告与压缩包 |
| `pending` | 尚无标识或所指对象未返回。等待收录后再次核验 |
| `unavailable` | 服务暂时无法访问，不能据此判断收录情况。服务方给出等待秒数时，按 `retry_after_seconds` 提示稍后核对 |
| `mismatch` | 标识、来源或内容不匹配，返回 `swh_mismatch`，停止写入 |

默认允许在尚未收录或服务暂不可用时先保存已核实的 GitHub 与 Zenodo 证据。这时退出码 `0` 仅表示基础核验通过。要求同时取得 Software Heritage 证据时，请执行以下命令。

```powershell
python -I -B -X utf8 $Tool collect --repo . --tag $Tag --record $Record --output $Out --require-swh
```

严格模式遇到 `pending` 或 `unavailable` 时退出码为 `3`，本次不写入文件。校验不符时两种模式均返回 `1`。重试使用原记录号及输出目录。只有已经核实的凭证才可记入版本清单。工作流在发布后重跑时，较晚的结果不能代替发布当时的记录，请保留首份取证包。

### 私人备份与恢复演练

按[私人离线备份与恢复](../../../../docs/research-ip-checklist.md#五私人离线备份与恢复)限定材料范围。需要保留本地独有提交及引用时，可在受控环境使用 `git bundle create` 的 `--all` 选项，并核对包内引用清单。另存验签所需公钥、已经核实的版本制品和存档凭证。不要收集签名私钥、客户端配置或会话。还未提交的工作区文件不属于 Git 归档。

在隔离目录验证解密结果、Git 引用与可达对象、提交和标签签名及制品摘要。另用错误口令和损坏副本检查拒绝行为。仅做演练时使用临时介质和一次性随机口令，结束后只保留脱敏结果。需要应对整机遗失时，将密文和可独立恢复的凭据分开保存在获准的离机位置，再用另一环境试恢复。仅存在本机的演练结果不能证明具备异地恢复能力。

### RFC 3161 时间戳

在装有 OpenSSL 3 的环境中执行。`request` 仅在获准后使用，向明确选定的服务发送本机生成的 SHA-256 摘要请求和随机数。压缩包、目录及 Git 凭据不随请求发送。`verify` 只读本地文件。

| `--tsa` | 请求地址与校验依据 |
| --- | --- |
| `freetsa`（默认） | `https://freetsa.org/tsr`，使用[固定摘要的 FreeTSA 根证书](../../../../.timestamps/README.md) |
| `sectigo` | `https://timestamp.sectigo.com/rfc3161`，分别核对 USERTrust RSA Certification Authority 根证书与实际签名者 Sectigo Public Time Stamping Signer R37 的 DER 指纹 |

下例在 WSL 或 Linux 的 Bash 中执行。选择已完成 `collect` 的 ZIP，保留同名 JSON。申请新时间戳时，输出目录应位于仓库外，父目录已存在，目标尚不存在。已有凭证时直接执行最后一条验签命令，输入已有凭证目录和实际签发机构。

```bash
TSA=template/user-guard/skills/fleet-evolve/scripts/archive_tsa.py
read -r -p '已核验的压缩包路径 ' archive
read -r -p '时间戳目录 ' stamp
read -r -p '签发机构 freetsa 或 sectigo ' provider
python3 -I -B -X utf8 "$TSA" request --archive "$archive" --timestamp-dir "$stamp" --tsa "$provider"
python3 -I -B -X utf8 "$TSA" verify --archive "$archive" --timestamp-dir "$stamp" --tsa "$provider"
```

请求失败时停止，不自动向另一机构发送摘要。验签分别核对完整请求与响应、摘要算法、随机数、归档原始字节和证书链。选择 Sectigo 时，脚本还从已验签的 CMS 中提取唯一签名证书并核对指纹。凭证目录中的 `USERTrust_RSA_Certification_Authority.pem` 须为符合固定指纹的单张根证书。只有此文件缺失时，才从本机信任库中查找同一证书。若系统也缺少该证书，可将两份凭证复制到独立目录，再从可信渠道取得并核对根证书。不得因验证失败而直接信任响应附带的证书。

同一机构的首次取证和重复取证使用相同的参数。以下 PowerShell 命令沿用上一节的变量，同时核对发布、归档和现有时间戳。

```powershell
$Stamp = Read-Host '已有时间戳凭证目录'
$Provider = Read-Host '实际签发机构 freetsa 或 sectigo'
python -I -B -X utf8 $Tool verify --repo . --tag $Tag --record $Record --timestamp-dir $Stamp --tsa $Provider
python -I -B -X utf8 $Tool collect --repo . --tag $Tag --record $Record --timestamp-dir $Stamp --tsa $Provider --output $Out
```

保留原始 ZIP、取证报告、时间戳请求与响应和验签所需证书。FreeTSA 沿用 `.timestamp.json`，Sectigo 使用 `.sectigo.timestamp.json`。时间戳验证报告与原始凭证分别保存。证书轮换须独立核实新旧证书的适用范围，不覆盖旧凭证。按[科研项目自查表](../../../../docs/research-ip-checklist.md)进行私人备份和恢复验证。
