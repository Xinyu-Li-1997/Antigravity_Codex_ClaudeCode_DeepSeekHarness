# 私人历史库指南（cae-history）

`cae-history` 将 Antigravity、Codex、Claude Code、DeepSeek Harness 和 OpenCode 的可见对话归档为 Markdown。各设备通过私人云盘交换正文、修订、清单和读回回执，各自在本机维护 SQLite FTS5 索引。运行环境为 Python 3.14+ 标准库。

## 一、端云分离布局与兼容性

| 位置 | 内容与用途 |
|---|---|
| 私人云盘上级目录下的 `科研工作历史/` | `library.json` 标识历史库，`同步状态/` 保存各来源的清单与回执。按项目、设备、环境、客户端和月份归档正文。 |
| Windows 的 `%LOCALAPPDATA%\cae-harness\history` | 本机配置 `config.json`、脱敏记录 `redactions/stop-masks.json`、会话目录登记表 `redactions/stop-cwds.json`、待交付队列 `pending/`、来源缓存 `sources.json`、检索库 `index.sqlite3`、索引进度 `index_state.json`、调度进度 `scheduler_state.json` 与最近同步结果 `last.json`。 |
| Linux 和 WSL 的 `~/.local/state/cae-harness/history` | 内容与 Windows 本机目录相同，独立维护。测试可用 `UGUARD_HISTORY_STATE_DIR` 将状态重定向到隔离目录。 |

每个环境独占自己的状态目录和云盘清单。不要通过云盘同步本机索引、锁、临时目录或客户端原始数据。旧版读连接可能不加锁，或锁定的对象与新版不同。混用新旧脚本无法保证读取期间索引保持一致。升级与回退步骤见[第五节](#五升级迁址与隐私边界)。

## 二、首次接入与多设备校验

下文以 `python3.14 -B -X utf8 cae_history.py` 表示任一已安装客户端 `skills/cae-history/scripts/` 下的入口。安装后的 `cae-history/SKILL.md` 含绑定本机解释器和脚本路径的命令。`--dest` 指向**上级目录**，例如 `AgentHistory`，其下应当只有一层 `科研工作历史/`。在 WSL 首次回填前，先核对[空间检查与宿主卷](#空间检查与宿主卷)。

```powershell
python3.14 -B -X utf8 cae_history.py init --dest "<私人云盘上级目录>" --device desktop --project "cfd=<课题目录>" --dry-run
```

确认目的目录、课题范围和排除项后，在主设备接入历史库并核对标识文件的摘要。

```powershell
python3.14 -B -X utf8 cae_history.py init --dest "<私人云盘上级目录>" --device desktop --project "cfd=<课题目录>"
python3.14 -B -X utf8 cae_history.py status
Get-FileHash "<私人云盘上级目录>\科研工作历史\library.json" -Algorithm SHA256
```

Linux 和 WSL 可用 `sha256sum` 计算同一文件的摘要。第二台设备先按[多设备离线包与双侧配置同步规程](workflow-guide.md#多设备离线包git-bundle与双侧配置同步规程)核对脚本，再用不同设备名接入。

```powershell
python3.14 -B -X utf8 cae_history.py init --dest "<私人云盘上级目录>" --device laptop --expect-library-sha256 "<主设备核实的摘要>"
```

`--project` 可重复指定。登记后的别名可供 `search --project` 和 `since --project` 使用。项目映射用于归类，无法限定采集范围。用 `--exclude` 排除指定目录，仅在需要采集 DSH 无头会话时附加 `--include-dsh-headless`。`init` 会回填历史，同一设备重复登记须保留设备名和环境。

## 三、日常同步、全量回填、关键词检索与定时补扫

### 日常命令

```powershell
python3.14 -B -X utf8 cae_history.py status
python3.14 -B -X utf8 cae_history.py search "关键词" --project cfd --limit 10
python3.14 -B -X utf8 cae_history.py sync --dry-run
python3.14 -B -X utf8 cae_history.py schedule status
```

以下命令会写入本机状态或云盘，请按需单独执行。

```powershell
python3.14 -B -X utf8 cae_history.py sync
python3.14 -B -X utf8 cae_history.py backfill
python3.14 -B -X utf8 cae_history.py reindex
python3.14 -B -X utf8 cae_history.py import-legacy --source "<旧镜像目录>"
python3.14 -B -X utf8 cae_history.py disable
```

| 命令 | 适用范围 |
|---|---|
| `sync` | 增量采集原件，核对清单，更新本机索引并补发读回回执。 |
| `backfill` | 全量重读现存原件，核对归档并重建本机索引。 |
| `reindex` | 仅按已归档清单和正文重建本机索引，不采集客户端原件，不发布云盘回执。 |
| `import-legacy` | 只读旧镜像，向当前历史库交付。 |
| `disable` | 暂停采集并保留数据。此后仍可查看 `status`，同步和查询会跳过。此命令不移除定时任务。 |

### 会话归属、附件与回执

Antigravity、Codex 和 Claude Code 的 `on-stop` 处理当前会话及相关轻量材料，写锁忙时跳过，不执行常规索引更新。DSH 与 OpenCode 依靠手动或定时补扫。Codex 与 DSH 的 `.jsonl.zst` 压缩转录均通过标准库 `compression.zstd` 有界流式解压；Codex 同 `sid` 重跑分片（`<sid>_<epoch_id>`）按时间顺序与多重集前缀去重合并入主归档（`revision=False`），自动剥离 `<skill>` 技能注入块并提取结构化提问答复。Gemini 桌面任务的公开发布结果或文件备份不能代替对话原文，本工具没有单独的 Gemini 桌面会话来源。

Antigravity 优先采集有效且未被排除的 `transcript_full.jsonl`。文件超过快速采集上限时，记录目录依据，报告 `deferred_to_sync`，留待常规补扫。精简转录与完整转录共同核查同一会话的登记目录。缺少明确目录时，可根据工具参数里已登记项目的绝对路径辅助判断。多项目线索并列且没有其他依据时，可能仍未归类。回查时同时核对会话、项目和相邻答复。

- **目录及排除。** 本机 `redactions/stop-cwds.json` 保存会话来源与工作目录的对应关系（容量上限 `8,192` 条，满额时优先保留命中 `exclude` 排除规则的记录与近期活跃会话），供后续归属及排除检查使用。表中含本机路径，不得公开。已排除的来源不得以未归类会话或规划附件的形式补投。新增排除条件不会撤回此前已经交付的正文。
- **目录表异常。** `invalid_stop_cwds` 表示目录依据无法核实，`stop_cwds_full` 表示表已满；若排除项发生淘汰，程序会持久化 `excluded_evicted` 粘滞告警标记。保留现有记录，核对来源与一致备份，查明延后的会话。勿通过删除目录表、待交付文件或索引日志恢复补扫。
- **正文与附件。** 同一步重发的相同用户输入在提问卡配对前去重，后续独立轮次的同文指令仍有意义。归档提取工作流 `finish` 的可见交付内容，过滤标为内部或隐藏的记录。符合采集条件的 `brain/<会话目录>/` 下的 `implementation_plan.md`、`task.md` 和 `walkthrough.md` 作为交接材料归档。规划内容须回查批准记录。
- **跨端回执。** 常规补扫读取已登记项目的 `.agents/subagent_receipts/` 和 `state/receipts/`。跳过 `.running.json`，同一基名优先读取有效的 `.final.json`。归档分列调用、进程、自检、回滚、模型及技术裁定的已有证据。旧回执缺少批准依据时按未裁定核查。详见[跨端回执与错误处理](../template/skills/cae-interop/SKILL.md#回执与错误处理)。

### 外部数据库采集

OpenCode 数据目录依次按 `OPENCODE_DATA_DIR`、POSIX 的 `$XDG_DATA_HOME/opencode`、默认的 `~/.local/share/opencode` 定位。采集器跳过有父会话或已归档的会话，按 `session_v2.directory` 或 `project.worktree` 匹配项目，核对可见正文后按文档摘要增量交付。

读取 `opencode.db` 需要 `session_v2`、`session_message` 和 `session_part` 三张表。缺表且其余会话表中已有记录，或三表齐全但缺少必需列时，补扫报告 `unsupported_sqlite`，`archive.confirmed` 为 `false`。若缺表且现有会话表均无记录，程序按未初始化的库处理。

若消息或分段缺少对应的会话记录，程序只核对标识，报告 `sqlite_orphan_session`，不读取无归属记录的正文。已读取的会话中，可见正文分段缺少对应消息时报告 `sqlite_orphan_text_part`。若消息数据损坏或角色缺失，导致可见正文无法归属，则报告 `sqlite_unresolved_message`。可见文本分段缺少 `text` 字段或该字段的值不是字符串时，也按正文无法核实处理。空字符串仍是有效的字段值，隐藏分段仍按可见性规则排除。正文无法核实时，程序不确认本次归档，也不用残缺正文覆盖旧版。没有可见正文的损坏消息仍可能报错，但不妨碍采集同一会话的其他有效消息。

Codex 与 OpenCode 的外部 SQLite 库默认通过私有快照读取；当 Codex `thread_history_1.sqlite` 超过 `512 MiB` 时，切换为只读 URI 流式查询（零字节 WAL 时附加 `?mode=ro&immutable=1` 保持宿主机旁文件零残留）。可写补扫在快照模式下复制主库及必要的 WAL、SHM 旁文件，复核源文件身份，在副本上读取已提交的数据。复制快照时若磁盘写满，补扫报告 `insufficient_disk_space`，延后归档和索引更新。预演只使用内存副本。遇 WAL 模式、尚未合并的 WAL 或缺少内存反序列化能力时，预演报告 `sqlite_preview_requires_snapshot`，不尝试用旧主库替代完整来源。预演不确认交付、不创建磁盘快照。

Codex 本地转录缺失时，仅在没有目录排除规则、可见性策略兼容且缓存所列文档摘要均可核实时，才可复用先前的发言计数去重。新增数据库消息须重新判定项目归属。旧暂存记录也须按本次补扫的来源证据核实，不能仅凭会话标识相同就交付。

<a id="如何判断同步完成"></a>

### 同步完成条件

常规在线补扫依次处理四个阶段。先核对 JSON 顶层的 `status`，再核对分项结果。退出码为零也可能只完成了部分工作。

| 阶段 | 成功条件 | 中断或失败后的处理 |
|---|---|---|
| `archive` | 正文及必要的历史修订已核实，所属设备的清单已回读，`confirmed: true` | 未确认的待交付项留在本机。已有内容发生变化时先核对旧摘要，不用未核实的正文覆盖原件。 |
| `source_cache` | 仅保存所属文档摘要均与回读清单一致的来源 | `source_cache_save_failed` 表示缓存未推进，已确认的云盘内容保留。若因空间检查或磁盘写满而失败，`source_cache.reason` 和 `issues` 同时列出具体原因。 |
| `index` | 索引已核验或更新完成，各来源的清单代次、记录数和正文字节下界已保存，`current: true` | 缺件时标记不完整，空间不足时延后更新。下次 `sync` 仍核对索引，无需重新上传已确认正文。 |
| `readback` | 索引及其代次均已提交，已在本机所属的云盘清单中确认其他来源的代次 | 发布失败时保留已提交的索引，报告 `readback_publish_failed`。下次补扫可单独补发。 |

例如，`archive.status` 为 `ok` 而 `index.status` 为 `deferred` 时，正文已交付，检索结果可能滞后。清单代次取决于清单中的文档记录，单独补发回执不改变代次。`status` 独立核对本机进度、可见清单、待交付数、回执和索引旁文件。`readback_pending` 表示本机对其他来源的回执尚未齐备。`index_current` 无法证明所有设备已上传全部对话，也不能代替正文校验。

同一路径有多个离线版本时，若正文已写入而清单发布中断，保留待交付项和历史修订。后续补扫可据同路径、同摘要的待交付项核实已写出的正文，再继续按顺序交付。一次补扫可能只完成核实，须复查 `pending` 和 `archive.confirmed`。

若离线期间暂存的来源后来被排除，或现有证据无法确认交付范围，补扫可报告 `pending_excluded`，将相关待交付项保留在本机。先核对排除条件、来源与脱敏要求，保留原件供复查，勿为清空队列而撤销排除或删除暂存文件。

若 `issues` 含 `pending_unreadable`，程序未能完整核实待交付队列。即使 `pending` 为零，也不能判定队列已排空。在线补扫使用来源缓存前，若首次读取某个待交付包失败，本轮即停止采集和交付，延后索引更新。先核查本机 `pending/` 目录和包文件，恢复可读后再补扫并核对状态。

云盘不可达时检查 `cloud_visible` 和 `offline_reason`。可能原因包括 `wsl_drvfs_unmounted`、`destination_missing`、`destination_unreachable`、`library_marker_missing` 与 `library_verification_failed`。程序不自行启动 WSL、挂载云盘或调用 `sudo`。本机已有索引仍可供只读查询。

### 索引事务与中断恢复

写任务由 `history.lock` 串行化。读取正式索引时另取共享锁，原地更新和日志恢复时取排他锁。Windows 锁定索引文件的高偏移字节区间，POSIX 在已有状态目录上使用 `flock`，避免 DrvFS 上的整文件锁与 SQLite 内部锁冲突。

正式库采用 SQLite `DELETE` 回滚日志与 `synchronous=FULL`。普通补扫先比较清单和文件签名，无变化时不改索引。发生变化后，通过 `BEGIN IMMEDIATE` 在同一事务中更新 `docs`、`doc_meta` 和可用的 FTS5 表 `words`。已有正文保留 `rowid`，仅签名变化时不重写全文倒排表。旧库缺少元数据时按主键分页，逐条提取正文。

程序通过旧索引、本机清单检查点、已发回执和 `index_state.json` 核对已知来源。索引进度按来源保存最近一次完整核验的清单代次 `generations`、文档记录数 `document_counts` 和正文字节下界 `document_bytes`，标为待更新时仍保留这三项。即使某个来源尚无正文且未发回执，也可根据已确认的代次识别该来源。

每份来源清单的读写上限均为 64 MiB，本机 `index_state.json` 的读写上限均为 64 KiB。写入前按最终 JSON 的 UTF-8 字节数检查，超限时拒绝此次替换，保留原文件。仅补发回执也要核对整份清单的大小，超限时不写入发布意向。

整份已知清单缺失时，索引核验报告 `unavailable_manifest`。若某来源的记录数少于上次确认值，即使清单仍非空且本机索引已丢失，也能识别清单回退。本机来源报告 `owner_manifest_regressed`，其他来源报告 `remote_manifest_regressed`。旧版进度可能缺少记录数或字节下界，单凭代次无法判断非空清单是否缩减。

旧索引可读时，程序核对旧路径是否仍在清单中，缺少旧路径时可报告 `partial_manifest`。其他来源的同路径正文发生变化时，还核对新正文或已验证的历史修订是否保留此前全文。

旧索引丢失或不可读，导致其他来源的明细少于上次确认的记录数时，程序还会比较该来源的 `document_bytes`。计算时按原文路径分组，每组取现行正文及其历史修订中字节数的最大值，再将各组最大值相加。即使清单记录数未变，合计值低于上次确认值也会报告 `remote_manifest_regressed`。仅凭这些统计量无法识别等长改写，也无法识别被其他文档增长抵消的缩减。遇到版本疑问应向来源设备核实原文。

清单或正文不全时，增量更新保留缺件对应的旧记录，全量重建不提交新库，保留原有正式库。两种情况下都不确认新代次，不补发回执。

先核对云盘挂载及各设备的同步进度，待清单和正文到齐后再运行 `sync`。若本机清单丢失，只有全量复查重新读到的原件能逐项匹配已有非空检查点时，才可据此补建清单。缺少历史修订或旧分卷时应先恢复原件，切勿以空清单替代。

首次建库、全量回填、显式重建或必要的格式转换使用 `.reindex-staging`。完成核验后原子替换正式库。遇到需要隔离的旧库，程序使用 `.index-quarantine` 和 `.index-publish.json` 记录发布过程。替换与回退同时失败时保留恢复凭据。锁忙和一般 I/O 故障不作为库损坏的依据。

中断后，下次可写补扫或在线重建先检查恢复状态。正式库与回滚日志同时存在时，程序核对空间及日志身份，在排他锁下由 SQLite 自动回滚热日志，再执行 `quick_check(1)`。若事务在脏页写回前中断，仍可能留下冷日志。此时程序启动排他事务，再次核实日志身份，按原值写入 `user_version` 后回滚，由 SQLite 处理遗留日志。程序不依据日志头手动删除文件。若日志仍在、只剩孤立日志，或正式库处于 WAL 模式或存在 WAL、SHM 旁文件，程序拒绝直接覆盖。只读查询和预演不执行恢复。

每个状态目录至多保留一个受管重建副本、一个旧库隔离副本和一组 `.ext-sqlite-snap` 外部快照。本机 JSON 原子写入在受管 `.json-staging` 目录复用一个暂存文件。上述数量限制不包括正式库、事务日志、尚未交付的有效正文及旧版遗留文件。

回收暂存文件前，程序核验目录归属、成员名称、文件类型和链接，删除前再次核对目录及文件身份。发现同名文件已被替换、成员未登记或链接异常时停止清理。缺少 `owner.json` 的目录即使为空也保留待查。`status` 通过 `warnings` 和 `storage` 汇总旧版 `tmp*` 及 `index-unreadable-*`，不自动删除。

### 空间检查与宿主卷

WSL 的来宾剩余空间不能代表存放 `ext4.vhdx` 的 Windows 卷余量。如果本机状态目录位于发行版虚拟盘内，请先在 Windows 核实虚拟磁盘文件的位置，再绑定**实际承载卷的 DrvFS 挂载点**。例如，只有确认虚拟盘文件位于 `E:` 且该卷挂载到 `/mnt/e` 时，才可使用下例。云盘目录所在卷与虚拟盘承载卷可能不同。

```bash
export UGUARD_HISTORY_HOST_MOUNT=/mnt/e
```

首次 `init` 会回填历史，先在同一终端设置上述变量。环境变量优先，但交互式终端中的设置未必传入用户级定时服务。接入后可在本机 `config.json` 中设置 `"wsl_host_mount": "/mnt/e"`，保留其他字段。移动发行版后应重新核实映射。程序只能确认挂载点和可用空间，不能据此确定虚拟盘文件实际位于该卷。

程序根据 `/proc/self/mountinfo` 校验挂载点。存在嵌套挂载时，按包含状态目录的最内层挂载点判断。只有该挂载点可确认为本地 DrvFS 卷时，才直接用所在卷余量。若外层为 DrvFS、内层为 ext4，仍须核对虚拟盘承载卷。显式指定的挂载点不存在、已经卸载或无法核验时返回 `host_disk_unknown`，不使用其父目录余量。

未绑定时，任一可见候选卷余量过低即可阻止写入。即使候选卷均有足够空间，定时补扫和单次预算超过 64 MiB 的写入也会被阻止。无可见挂载或部分探测失败时还会阻止重建。获准的小额手动补扫可能在 `observations` 中提示承载卷未经确认。

承载卷未经确认时，待交付包的写入还受累计限制。程序将 `pending/` 中已有 JSON 文件的字节数与本轮写入的待交付包编码后的字节数相加。原子替换期间新旧文件并存，为记录追加前正文长度而重写的包也按完整大小计入预算。合计超过 64 MiB 时，程序拒绝本次写入并在 `issues` 中报告 `host_disk_unknown`，保留已有记录。重新补扫仍计入存量。

本机保留 256 MiB 基础余量，WSL 宿主卷保留 1 GiB。程序按外部快照总长度、待交付记录和来源缓存的实际编码长度及索引工作量分别检查预算。增量事务为回滚页预留旧库大小的 1.25 倍，另按本次变动涉及的正文总量的 8 倍加 16 MiB 估计增长。重建取旧库大小的 2.5 倍与待建正文的 8 倍加 16 MiB 两者中的较大值。程序限制连接可用页数，并在批处理、提交及发布前复检。

这些数值是容量保护策略。FTS5 合并、文件系统分配粒度、虚拟盘扩展和其他程序写入均可能影响实际峰值。`insufficient_disk_space`、`host_disk_low`、`host_disk_unknown` 或 `destination_disk_low` 出现后，先检查对应卷、映射及未完成阶段。不要删除正式库、日志或待交付项来换取一次成功。

### 定时任务

Windows 使用计划任务，Linux 和 WSL 使用 `systemd --user`。迁移前用 `schedule status` 核对任务状态、触发时间、`needs_upgrade` 和 `scheduled_entry`。旧版 `cae_harness.py history sync`、脚本不匹配或旧定时器模板可能需要升级。同源脚本执行普通 `sync` 时，`needs_upgrade` 可能为 `false`。只有 `scheduled_entry` 为 `true` 才表示动作已使用与触发时间相符的 `sync --scheduled`。

迁移旧入口时，按已有设置显式指定间隔分钟数或每日时刻。省略时间参数可能保留普通 `sync`。先预演并核对时间，间隔补扫与每日补扫二选一。

```powershell
python3.14 -B -X utf8 cae_history.py schedule install --interval-minutes 300 --dry-run
python3.14 -B -X utf8 cae_history.py schedule install --daily 23:30 --dry-run
```

经批准后执行选定的安装命令，再用 `schedule status` 复核触发时间与入口。

```powershell
python3.14 -B -X utf8 cae_history.py schedule install --interval-minutes 300
python3.14 -B -X utf8 cae_history.py schedule install --daily 23:30
```

普通安装保留 Windows 任务或触发器的停用状态，也保留 Linux 和 WSL 定时器的 `disabled` 与 `inactive` 状态。后者包括已启用但手动停止的定时器。此时即使指定了新时间，普通安装也不会更新或启动任务。恢复或移除均须另行确认，只有获准恢复时才附加 `--resume`。

```powershell
python3.14 -B -X utf8 cae_history.py schedule install --interval-minutes 300 --resume
python3.14 -B -X utf8 cae_history.py schedule remove
```

Linux 和 WSL 的间隔定时器使用 `OnActiveSec` 与 `OnUnitInactiveSec`。定时入口在采集前记录运行状态，成功后进入冷却期，失败或上次运行中断后按指数退避，最长 1,440 分钟。`schedule_cooldown` 和 `schedule_backoff` 均表示本次跳过。手动 `sync` 仍执行空间检查。

核对定时补扫结果时，查看 `status` 返回的 `last_sync` 及其时间。若结束时无法保存调度结果，`issues` 含 `schedule_state_save_failed`。原本成功的补扫改报 `partial`，已确认的归档和索引仍然有效。若 `scheduler_state.json` 仍记录 `running: true`，下次定时触发将按中断处理并退避。遇 `schedule_state_corrupt` 或 `schedule_state_conflict` 时，先核查调度记录及本次尝试标识。定时任务已注册或上一次记录成功均不能证明本次补扫已完成。

## 四、只读时间窗口增量盘点（since）

```powershell
python3.14 -B -X utf8 cae_history.py since --after 2026-12-10 --cwd . --with-user-turns --limit 30
python3.14 -B -X utf8 cae_history.py since --after 2026-12-10T00:00:00Z --until 2026-12-15T18:00:00Z --project cfd --client codex --with-user-turns
```

`since`、`search` 与 `status` 不创建写锁文件，不隐式同步或重建。读取索引时，[共享锁](#索引事务与中断恢复)保持到连接关闭。程序在打开连接前后核验文件身份和旁文件，查询使用 `mode=ro&immutable=1`、`query_only=ON` 和内存临时存储。

`--after` 必填，`--until` 可选。纯日期按 UTC 解释，截止日期包含整日。带时区的 ISO 8601 时间戳采用左闭右开区间。查询先将跨日分卷按逻辑会话聚合，再按时间窗口筛选并限制返回数量。正文中与轮次标题或分支标记同形的内容通过可逆转义保留。

`--cwd` 按路径组件匹配登记目录，兼容 Windows 盘符和 WSL 挂载路径，优先采用最长匹配。未登记目录返回 `no_match` 和 `cwd_unmatched`，不会扩大到全库。`--client` 支持 `opencode` 和 `oc`。

项目归属变更经核验后，默认查询排除旧项目副本和历史修订。需要回查时使用 `--include-revisions`。若上次补扫有正文暂时不可读，待索引重新核验完整后再确认归属。

第一遍优先读取 `doc_meta`，缺表时只读解析原正文。指定 `--with-user-turns` 后，第二遍回读所选分卷。每轮最多摘录 600 字符，每个会话最多 6 轮，全部摘录合计最多 24,000 字符。超长编码块折叠后记录 `chars_original` 和 `blobs_folded`。遇摘要截断或 `omitted_turns` 非零时，按 `paths` 中的库内相对路径核对原文。若 `omitted_sessions` 非零，须提高 `--limit` 或缩小时间窗口，补查未返回的会话。

| 退出码 | 含义 |
|---|---|
| `0` | 包括 `ok`、`no_match`、`skipped`、`disabled`、`offline` 和 `partial`。例如索引完全缺失时，在线 `search` 返回 `partial`。 |
| `1` | `since` 缺少索引时为 `index_missing`。`since` 或 `search` 遇写锁竞争、异常旁文件或不可读索引时为 `index_busy` 或 `index_unreadable`。 |
| `2` | 参数或受控执行错误，例如时间倒置、`since --limit` 超出 1 至 200、显式空筛选或项目筛选冲突。 |

重整课题活档案须依次核对 `sync`、`status` 和 `since`。时间基准推进条件与跨会话复核流程见[使用指南](workflow-guide.md#双层活档案按需点名重整流程)。

## 五、升级迁址与隐私边界

1. **升级前**确认归档目录和设备归属，保留配置、定时任务定义及最近一次可用备份。待同一侧的读写任务正常结束后，按[安装与恢复规程](architecture-and-hooks.md#配置合并备份和恢复)统一更新共用该状态目录的各端脚本。未经确认不改变定时任务状态。
2. **升级后**分别核对 Windows 与 WSL 中共用各自状态目录的安装副本、旧版残留、实际任务命令及 WSL 宿主承载卷。获准后先手动同步并复查[同步完成条件](#同步完成条件)，再按[定时任务](#定时任务)核对迁移和恢复授权。模拟云盘、模拟管理器和隔离安装的结果仅适用于对应测试环境。真实调度还须核对本次触发、补扫结果、退避状态及卷空间。
3. **回退前**先隔离写入，保留现状并确认没有待恢复的日志或未完成发布，再恢复同侧一致的脚本备份。旧版本仍可能复制完整索引，恢复运行前须重新评估空间。不要用旧版清单覆盖已经确认的云端内容。
4. **共享前**核查文件名、正文及授权。归档会剥离系统提示、遮蔽常见凭据，并按单向摘要记录自定义会话标识。虚拟云盘可接受节点号非零的零链接普通文件，继续拒绝符号链接、硬链接和非普通文件。本机私有文件始终要求单一硬链接。
5. **云盘同步时**排除 `.gemini/`、`.codex/`、`.claude/`、`.dsh/`、全局 `.config/opencode/` 或自定义 `OPENCODE_CONFIG_DIR`、项目级 `.opencode/`、OpenCode 本机数据目录、`.git/`、`.agents/subagent_receipts/`、`state/receipts/`、`.integration-evidence/` 和历史库本机状态目录。
