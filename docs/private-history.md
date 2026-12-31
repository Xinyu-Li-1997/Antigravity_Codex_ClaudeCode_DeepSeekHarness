# 私人历史库指南（cae-history）

`cae-history` 将 Antigravity、Codex、Claude Code、DeepSeek Harness（DSH）与 OpenCode 的可见对话脱敏归档为 Markdown，在本机维护按递增批次序号跟踪的 SQLite FTS5（Full-Text Search 5，SQLite 全文检索第 5 版扩展）全文检索索引，并支持可选的私人云盘跨设备同步。运行环境为 Python 3.14+ 纯标准库。

## 一、本机归档、检索索引与云盘同步状态及目录布局

`status`、`sync` 和 `reindex` 分别报告本机采集、索引和云盘同步状态。`on-stop` 实际执行同步时也报告这三项指标。未配置、已停用或锁忙时，钩子可能跳过采集，不返回三项指标。各字段的判定条件见[同步完成条件](#同步完成条件)。

- `--exclude` 命中的会话清理 `pending/` 暂存（若 `on-stop` 遇 `lock_busy` 文件锁繁忙则延后至下一轮锁空闲时清理），不归档对话正文，仅在本机 `state/excluded_seen.json` 记录有效期为 7 天的排除状态文件统计元数据（`path_sha256`、`size`、`mtime_ns`、`expires_at`）。正常排除不视为采集失败。
- 对超大或损坏的源日志，采集器按路径摘要、大小和修改时间记录负向缓存。记录未满 7 天且文件状态未变时，增量采集跳过重复解析。文件状态变化后可立即重试，无须固定暂停重试 24 小时。全量回填 `backfill` 忽略负向缓存。

| 存储位置 | 目录内容与用途 |
| --- | --- |
| 私人云盘上级目录下的 `科研工作历史/`（可选） | `library.json` 标识历史库身份，`同步状态/` 保存各设备来源清单与读回回执，其余子目录按项目、设备、运行环境、客户端和月份归档脱敏 Markdown 正文。 |
| Windows 的 `%LOCALAPPDATA%\cae-harness\history` | 本机配置 `config.json`、批次序号状态 `state/watermarks.json`、排除统计 `state/excluded_seen.json`、本机映射 `redactions/`、本地归档 `archive/`、待交付暂存 `pending/`、全文检索库 `index/history.db`（兼容读取旧路径）、定时任务状态 `scheduler_state.json` 与最近同步记录 `last.json`。 |
| Linux 与 WSL（Windows Subsystem for Linux，适用于 Linux 的 Windows 子系统）的 `~/.local/state/cae-harness/history` | 目录结构与 Windows 本机目录一致且按运行环境独立维护；可通过 `--state-dir`、`CAE_HISTORY_HOME`（或兼容环境变量 `UGUARD_HISTORY_STATE_DIR`）指定隔离路径。 |

每个运行环境独占本机状态目录与所属设备云盘清单。切勿通过云盘同步本机 SQLite 索引库、锁文件、临时快照或各客户端原始配置目录。升级与迁址规程见[第五节](#五升级迁址与隐私边界)。

## 二、首次接入与多设备校验

下文以 `python3.14 -B -X utf8 cae_history.py` 表示任一已配置客户端 `skills/cae-history/scripts/` 下的脚本入口。`--dest` 指向私人云盘**上级目录**（程序在其下自动维护单层 `科研工作历史/`）；首次初始化同时省略 `--dest` 与 `--expect-library-sha256` 时可单独启用纯本机历史归档与全文检索（若本机 `config.json` 此前已配置云盘目录，后续运行 `init` 仅省略 `--dest` 会沿用既有同步目录）。在 WSL 虚拟盘内首次执行全量回填前，请先核对[空间检查与宿主卷](#空间检查与宿主卷)。

```powershell
python3.14 -B -X utf8 cae_history.py init --dest "<私人云盘上级目录>" --device desktop --project "cfd=<课题目录>" --dry-run
python3.14 -B -X utf8 cae_history.py init --device workstation --exclude "**/classified_case/**" --dry-run
```

确认目标目录、课题别名映射与排除规则无误后，在主设备初始化接入并记录 `library.json` 的 SHA-256（安全散列算法第 2 代 256 位）摘要：

```powershell
python3.14 -B -X utf8 cae_history.py init --dest "<私人云盘上级目录>" --device desktop --project "cfd=<课题目录>"
python3.14 -B -X utf8 cae_history.py status
Get-FileHash "<私人云盘上级目录>\科研工作历史\library.json" -Algorithm SHA256
```

Linux 与 WSL 环境可使用 `sha256sum` 计算摘要。第二台设备先按[多设备离线包与双侧配置同步规程](workflow-guide.md#多设备离线包git-bundle与双侧配置同步规程)同步本仓库脚本并完成客户端部署，再使用不同设备名校验摘要后接入同一历史库：

```powershell
python3.14 -B -X utf8 cae_history.py init --dest "<私人云盘上级目录>" --device laptop --expect-library-sha256 "<主设备核实的摘要>"
```

`--project` 与 `--exclude` 均可重复传入；仅在需要额外采集 DSH 后台无头调用记录时附加 `--include-dsh-headless`。

## 三、日常同步、全量回填、关键词检索与定时补扫

### 日常命令

```powershell
python3.14 -B -X utf8 cae_history.py status
python3.14 -B -X utf8 cae_history.py search "关键词" --project cfd --limit 10
python3.14 -B -X utf8 cae_history.py sync --dry-run
python3.14 -B -X utf8 cae_history.py schedule status
```

以下命令会写入本机状态目录（及已配置的私人云盘目录），请在用户批准范围内执行：

```powershell
python3.14 -B -X utf8 cae_history.py sync
python3.14 -B -X utf8 cae_history.py backfill
python3.14 -B -X utf8 cae_history.py reindex
python3.14 -B -X utf8 cae_history.py import-legacy --source "<旧归档目录>"
python3.14 -B -X utf8 cae_history.py disable
```

| 子命令 | 功能与适用范围 |
| --- | --- |
| `sync` | 增量采集新增会话原件、补建 `dirty_doc_ids` 中的待更新索引、核对云盘清单并补发读回回执。 |
| `backfill` | 忽略负向缓存全量重扫描现存会话原件，核对归档文件并按需补齐本机增量全文检索索引。 |
| `reindex` | 依据已归档正文与设备清单强制重建本机全文索引并推进 `index_gen` 批次序号，不改写云盘回执；已配置云盘同步但云盘离线时返回 `offline`，不执行空库重建。 |
| `import-legacy` | 只读读取早期归档目录并将有效记录导入当前历史库。 |
| `disable` | 暂停自动与手动采集并保留既有归档数据（不自动移除系统定时任务）。 |

### 会话归属、附件与回执

Antigravity、Codex 与 Claude Code 在主会话结束时经钩子异步触发 `on-stop`，即时采集当前会话并在文档实际新增或更新时递增 `capture_gen`（相同文档重复提交不会重复递增 `capture_gen`），随后立即对本机 `index/history.db` 执行单文档写入更新；若遇 `SQLITE_BUSY` 写锁竞争，会将该文档标识记入 `watermarks.json` 的 `dirty_doc_ids` 队列并如实报告 `local_index_ok: false`，待后续 `on-stop`、`sync` 或 `reindex` 补建索引并清空队列后恢复为 `true`；若 `on-stop` 启动时遇到 `history.lock` 文件锁繁忙（返回 `reason: "lock_busy"`），则跳过本轮采集并保留 `pending/` 中既有的待交付暂存项留待下一轮 `on-stop` 或 `sync` 合并交付与清理（命中排除规则的会话仍即时登记排除状态）。DSH 与 OpenCode 通过手动或定时任务运行 `sync` 执行增量采集。Codex 与 DSH 的 `.jsonl.zst` 压缩日志均通过标准库 `compression.zstd` 有界流式解压；Codex 同一会话标识的重新执行分片按时间顺序去重合并，自动剥离 `<skill>` 注入文本并提取结构化问答记录。

- **工作目录映射与排除清理**：本机 `redactions/stop-cwds.json` 记录会话标识与工作目录的对应关系（上限 `8,192` 条，含本机真实路径，严禁对外公开）。命中 `--exclude` 规则的会话在取得状态锁后清理 `pending/` 暂存（若遇 `lock_busy` 则先行登记排除映射并延后至下一轮锁空闲时清理），不归档对话正文，仅在本机 `state/excluded_seen.json` 记录排除状态文件统计元数据。
- **对话正文与规划附件**。同一轮次重复提交的相同用户输入在配对前去重。Antigravity 会话目录 `brain/<会话目录>/` 下的 `implementation_plan.md`、`task.md` 与 `walkthrough.md` 作为交接附件归档。Antigravity（AGY）2.0 Swarm 的 `.system_generated/swarm/board.jsonl` 看板和同目录 `plan.json` 先解码，再过滤隐藏事件和工具结果。若事件的工作目录或工具路径命中排除规则，则舍弃该附件，否则逐字段脱敏。Codex 仅采集配置目录中 `plans/*.md` 直接匹配的文件，清理并脱敏后归档，不递归采集子目录。
- **跨端与子任务回执**。增量同步优先扫描课题对应的工作区外本机状态目录，兼容课题内 `.agents/subagent_receipts/` 与 `state/receipts/`。Windows 默认根目录为 `%LOCALAPPDATA%\cae-harness\receipts`，Linux 与 WSL 默认为 `~/.local/state/cae-harness/receipts`，下级目录按规范化工作路径的摘要区分。可通过 `UGUARD_RECEIPT_STATE_DIR` 指定根目录。单次调用另设的 `--receipt-dir` 不会自动加入历史扫描范围。
- 同步跳过 `.running.json`，同名回执优先读取 `.final.json`，再尝试普通 `.json`。按[退出码约定](../template/skills/cae-interop/SKILL.md#退出码约定事件流统计与越界回滚)分别记录退出码、峰值输入 Token、运行期压缩标记与审查结果。

### 外部客户端数据库只读采集

OpenCode 数据目录依次按 `OPENCODE_DATA_DIR`、可移植操作系统接口（Portable Operating System Interface，简称 POSIX）环境的 `$XDG_DATA_HOME/opencode` 与默认 `~/.local/share/opencode` 解析。采集器通过 `core.readonly_sqlite_snapshot` 只读临时快照读取 `opencode.db`（校验 `session_v2`、`session_message`、`session_part` 三张表），跳过子代理会话与已归档会话，对残缺记录按失败保护跳过而不覆盖既有归档。

Codex 的 `thread_history_1.sqlite` 默认通过只读快照读取。数据库主文件、预写式日志（WAL）与共享内存文件（SHM）的合计大小超过 **1 GiB** 时，常规采集改用只读 URI。WAL 不存在或为空时使用 `?mode=ro&immutable=1`。WAL 非空且 SHM 存在时使用 `?mode=ro` 并设置 `PRAGMA query_only=ON`。若 WAL 非空而 SHM 缺失，则报告 `sqlite_busy`。

<a id="如何判断同步完成"></a>

### 同步完成条件

检查命令返回的 JSON（JavaScript Object Notation，JavaScript 对象表示法）状态时，应分别核对 `local_capture_ok`、`local_index_ok` 与 `cloud_sync_status` 三项独立指标，不得仅凭进程退出码为 `0` 推断全文索引与云盘同步均已完成：

| 状态指标 | 完成判定条件 | 延后或异常时的运行行为 |
| --- | --- | --- |
| `local_capture_ok`（采集归档） | `status` 检查 `pending/` 计数过程有无异常。`sync` 还检查存储是否中止、空间是否不足及文档是否不可读。 | 云盘离线时可暂存待交付项，离线本身不使本机采集失败。暂存目录不可读或同步因存储错误中止时为 `false`。 |
| `local_index_ok`（全文索引） | `state/watermarks.json` 有效，`index_gen >= capture_gen` 且 `dirty_doc_ids` 为空。实际同步与 `status` 还检查索引健康状况。 | 有未完成的索引发布、残留 `-journal`、`-wal` 或 `-shm` 旁文件、索引不可读或结构版本不符时为 `false`。`capture_gen > 0` 而索引缺失时也为 `false`。预演仅检查批次和队列。 |
| `cloud_sync_status`（云盘同步） | 未配置时为 `unconfigured`。已配置且在线，无云盘错误、待交付或待回读项时为 `ok`。`status` 还核对其他设备的批次进度。 | 云盘清单或校验错误优先记为 `error`。否则，离线、仍需交付或回读、检测到远端批次尚未同步时记为 `pending`。 |

同步结果中的 `archive.confirmed` 表示归档确认状态，读回回执另见 `readback`。相同文档重复提交不会重复递增 `capture_gen`；`on-stop` 遇到文件锁繁忙（`lock_busy`）跳过采集时保留 `pending/` 暂存包待下一轮 `on-stop` 或 `sync` 合并清理。遇到索引锁竞争时，检查 `dirty_doc_ids`，在后续 `sync` 或 `reindex` 后复核索引状态。

### 索引事务与中断恢复

写入操作由 `history.lock` 串行保护；只读查询以 `mode=ro&immutable=1` 与 `PRAGMA query_only = ON` 打开连接，不申请写锁也不生成旁文件。正式索引库采用 SQLite `DELETE` 回滚日志与 `synchronous=FULL`，先在单次 SQLite 数据库事务内原子提交文档表、元数据表与 FTS5 倒排索引，再更新 `state/watermarks.json` 中的 `index_gen` 批次序号（若批次状态文件写入异常，则保留 `dirty_doc_ids` 待更新队列供后续幂等重试）。单份来源清单读写上限为 `64 MiB`，本机状态文件替换前均校验字节上限与文件身份；全量重建先在 `.reindex-staging` 临时目录完成校验后再原子替换正式索引库，临时目录均携带 `owner.json` 归属记录。

### 空间检查与宿主卷

WSL 虚拟文件系统的可见剩余空间并不反映承载 `ext4.vhdx` 虚拟磁盘的 Windows 宿主物理卷真实余量。若本机状态目录位于 WSL 虚拟盘内，请先确认虚拟盘所在的 Windows 盘符并设置对应 DrvFS（Drive File System，WSL 宿主卷驱动文件系统）挂载路径（亦可在 `config.json` 中写入 `"wsl_host_mount"`）：

```bash
export UGUARD_HISTORY_HOST_MOUNT=/mnt/e
```

程序根据 `/proc/self/mountinfo` 识别最内层挂载点。扣除预计写入量后，本机状态卷至少须保留 `256 MiB`，WSL 宿主卷至少须保留 `1 GiB`。候选卷中若有已探明的空间不足，程序报告 `host_disk_low`。

未指定且无法确认宿主承载卷时，定时采集或预计写入量超过 `64 MiB` 的任务会暂停并报告 `host_disk_unknown`。手动全量重建若预计写入量不超过 `64 MiB`，且至少有一个候选卷、全部探测成功并满足余量要求，则仅告警。没有候选卷或探测失败时，重建也会暂停。请先核查挂载配置或清理宿主卷，切勿手动删除 `index/history.db` 或 `pending/`。

### 定时任务管理

`schedule` 只管理宿主机默认状态目录。所有显式传入的 `--state-dir` 以及已设置的 `CAE_HISTORY_HOME`、`UGUARD_HISTORY_STATE_DIR` 都须非空且指向该目录，否则返回退出码 `2`。隔离目录中的手动同步可继续使用自定义路径。

Windows 采用 UTF-16（16-bit Unicode Transformation Format，16 位统一码转换格式）编码的标准 Task Scheduler 任务定义文件（可扩展标记语言，Extensible Markup Language，简称 XML）注册计划任务：首次创建调用 `schtasks /Create /XML <xml_path> /TN <name>`（不带 `/F`，防止误覆盖非受管同名任务），仅在核实既有同名任务确属受管历史补扫任务并执行替换更新时附加 `/F`；Linux 与 WSL 采用 `systemd --user` 用户级定时器。安装或修改前先运行 `schedule status` 与 `--dry-run` 预演：

```powershell
python3.14 -B -X utf8 cae_history.py schedule install --interval-minutes 300 --dry-run
python3.14 -B -X utf8 cae_history.py schedule install --daily 23:30 --dry-run
```

获用户批准后执行注册。用 `schedule status` 核对注册状态、运行周期和 `scheduled_entry` 所示的 `--scheduled` 入口。该命令不提供下次触发时间。

```powershell
python3.14 -B -X utf8 cae_history.py schedule install --interval-minutes 300
```

常规重新注册会保留既有暂停状态；仅在获准恢复定时执行时附加 `--resume`，移除系统定时任务使用 `schedule remove`：

```powershell
python3.14 -B -X utf8 cae_history.py schedule install --interval-minutes 300 --resume
python3.14 -B -X utf8 cae_history.py schedule remove
```

## 四、只读时间窗回顾与游标翻页（`since`）

```powershell
python3.14 -B -X utf8 cae_history.py since --after 2026-12-10 --cwd . --with-user-turns --limit 30
python3.14 -B -X utf8 cae_history.py since --after 2026-12-10 --cwd . --cursor "<上一页 next_cursor>" --with-user-turns
python3.14 -B -X utf8 cae_history.py since --after 2026-12-10T00:00:00Z --until 2026-12-15T18:00:00Z --project cfd --client codex --with-user-turns
```

`since`、`search` 与 `status` 均为纯只读命令，不申请写锁，也不隐式触发同步或索引重建：

1. **任意课题目录跨侧路径匹配**：`--cwd` 支持直接传入尚未预先登记别名的任意课题目录，自动按规范化路径分段匹配前缀（Windows 盘符路径与 WSL `/mnt/<drive>` 路径自动跨侧映射匹配，无 `cwd_unmatched` 阻断）。
2. **会话摘要分页**。跨日分卷按逻辑会话合并，按最新活动时间降序排列。`--limit` 每页可取 1 至 200 个会话。首页省略 `--cursor`。保持时间窗和筛选条件不变，按上一页的 `next_cursor` 继续查询。各页均返回 `status: ok`，且末页 `next_cursor` 为 `null`、`omitted_sessions` 为 0 时，已遍历匹配的会话摘要。
3. **发言摘录**。`--with-user-turns` 每轮最多摘录 600 字符，每个会话最多 6 轮，每页合计最多 24,000 字符。超过 6 轮时选首轮和末 5 轮，摘录预算不足还会缩短或省略发言。逐个检查会话的 `omitted_turns` 和 `truncated`。即使已到末页，也须回查归档正文核实省略或截断的内容。

| 退出码 | 状态含义 |
| --- | --- |
| `0` | 查询正常完成（含 `ok`、`no_match`、`skipped`、`disabled`、`offline` 以及在线 `search` 的 `partial`）。 |
| `1` | `since` 缺少本机索引库（`index_missing`），或遇到写锁占用、异常旁文件、索引不可读（`index_busy` 或 `index_unreadable`）。 |
| `2` | 命令行参数校验未通过（如起止时间倒置、`--limit` 超出范围、无效 `--cursor` 或筛选条件冲突）。 |

更新课题基准文件 `.cae/project_anchors.md` 时推进 `last_reorganized_at` 时间戳的前提条件，见[日常使用指南](workflow-guide.md#课题基准文件按需更新流程)。

## 五、升级迁址与隐私边界

1. **升级前准备**：核对当前归档目录与设备名称，保留 `config.json`、定时任务配置及本地备份；待在途读写操作正常结束后，按[资产归属、升级迁移与卸载](architecture-and-hooks.md#配置合并备份和恢复)更新五客户端脚本，未经用户确认不改动系统定时任务启停状态。
2. **升级后核查**：在 Windows 与 WSL 两侧分别运行 `status` 与 `schedule status`，核实三项独立状态指标与 WSL 宿主承载卷配置正常。
3. **字符边界自动脱敏与对外共享复核**：所有采集入库的文本均按字符边界匹配规则自动脱敏紧邻中日韩文字的 API（Application Programming Interface，应用程序编程接口）密钥、邮箱地址、带 Base64（64 基编码格式）`=` 或 `==` 填充尾缀的 `Bearer` 令牌、PEM、PGP 和 OpenSSH 私钥块（不区分标记大小写，残缺块也作遮蔽处理）、`.env` 敏感键值、本机用户主目录路径与内网地址，同时原样保留科学计算专业术语与无量纲特征参数。对外分享任何归档记录前，仍须人工复核正文内容与保密授权范围。
4. **云盘同步排除范围**：私人云盘同步客户端必须排除 `.gemini/`、`.codex/`、`.claude/`、`.dsh/`、`.config/opencode/`、`.opencode/`、OpenCode 本机数据目录、`.git/`、`.agents/subagent_receipts/`、`state/receipts/`、`.integration-evidence/`、本机回执目录与历史状态根目录。
