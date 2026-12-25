# 私人历史库指南（cae-history）

`cae-history` 将 Antigravity、Codex、Claude Code、DeepSeek Harness（DSH）与 OpenCode 的可见对话脱敏归档为 Markdown，在本机维护按递增批次序号跟踪的 SQLite FTS5（Full-Text Search 5，SQLite 全文检索第 5 版扩展）全文检索索引，并支持可选的私人云盘跨设备同步。运行环境为 Python 3.14+ 纯标准库。

## 一、本机归档、检索索引与云盘同步状态及目录布局

`status`、`sync`、`on-stop` 与 `reindex` 统一返回三项彼此独立的状态指标：

- `local_capture_ok`（布尔值）：表示本机采集与 `archive/` 归档目录是否正常。命中 `--exclude` 排除路径或通配规则的会话会立即清理 `pending/` 暂存且不留存任何对话正文，仅在 `state/excluded_seen.json` 记录 7 天有效期的非内容文件统计信息（`path_sha256`、`size`、`mtime_ns`、`expires_at`），不会使该布尔采集指标置为 `false`（仅在线 `search` 查询遇到不可读分卷时才会在查询返回的状态字符串中标记 `partial`）；超大或损坏源日志按 `(path_sha256, size, mtime_ns)` 记录负向文件状态缓存，原文件未变化时不重复解析报错，亦不采用 24 小时锁死退避。
- `local_index_ok`（布尔值）：依据 `state/watermarks.json` 中的递增批次序号判定，当且仅当 `index_gen >= capture_gen` 且待更新文档队列 `dirty_doc_ids` 为空时为 `true`。
- `cloud_sync_status`（字符串）：取值为 `"ok"`（云盘记录已同步一致）、`"unconfigured"`（未配置云盘目录，纯本机模式）、`"pending"`（云盘离线，或仍有待上传及待回读项）或 `"error"`（云盘清单或写入校验异常）。

| 存储位置 | 目录内容与用途 |
| --- | --- |
| 私人云盘上级目录下的 `科研工作历史/`（可选） | `library.json` 标识历史库身份，`同步状态/` 保存各设备来源清单与读回回执，其余子目录按项目、设备、运行环境、客户端和月份归档脱敏 Markdown 正文。 |
| Windows 的 `%LOCALAPPDATA%\cae-harness\history` | 本机配置 `config.json`、批次序号状态 `state/watermarks.json`、排除统计 `state/excluded_seen.json`、本机映射 `redactions/`、本地归档 `archive/`、待交付暂存 `pending/`、全文检索库 `index/history.db`（兼容读取旧路径）、定时任务状态 `scheduler_state.json` 与最近同步记录 `last.json`。 |
| Linux 与 WSL（Windows Subsystem for Linux，适用于 Linux 的 Windows 子系统）的 `~/.local/state/cae-harness/history` | 目录结构与 Windows 本机目录一致且按运行环境独立维护；可通过 `--state-dir`、`CAE_HISTORY_HOME`（或兼容环境变量 `UGUARD_HISTORY_STATE_DIR`）指定隔离路径。 |

每个运行环境独占本机状态目录与所属设备云盘清单。切勿通过云盘同步本机 SQLite 索引库、锁文件、临时快照或各客户端原始配置目录。升级与迁址规程见[第五节](#五升级迁址与隐私边界)。

## 二、首次接入与多设备校验

下文以 `python3.14 -B -X utf8 cae_history.py` 表示任一已配置客户端 `skills/cae-history/scripts/` 下的脚本入口。`--dest` 指向私人云盘**上级目录**（程序在其下自动维护单层 `科研工作历史/`）；省略 `--dest` 时可单独启用纯本机历史归档与全文检索。在 WSL 虚拟盘内首次执行全量回填前，请先核对[空间检查与宿主卷](#空间检查与宿主卷)。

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
| `backfill` | 全量重扫描现存会话原件，核对归档文件并重建本机全文检索索引。 |
| `reindex` | 依据已归档正文与设备清单重建本机全文索引并推进 `index_gen` 批次序号，不改写云盘回执。 |
| `import-legacy` | 只读读取早期归档目录并将有效记录导入当前历史库。 |
| `disable` | 暂停自动与手动采集并保留既有归档数据（不自动移除系统定时任务）。 |

### 会话归属、附件与回执

Antigravity、Codex 与 Claude Code 在主会话结束时经钩子异步触发 `on-stop`，即时采集当前会话并递增 `capture_gen`，随后立即对本机 `index/history.db` 执行单文档写入更新；若遇 `SQLITE_BUSY` 写锁竞争，会将该文档标识记入 `watermarks.json` 的 `dirty_doc_ids` 队列并如实报告 `local_index_ok: false`，待后续 `on-stop`、`sync` 或 `reindex` 补建索引并清空队列后恢复为 `true`。DSH 与 OpenCode 通过手动或定时任务运行 `sync` 执行增量采集。Codex 与 DSH 的 `.jsonl.zst` 压缩日志均通过标准库 `compression.zstd` 有界流式解压；Codex 同一会话标识的重新执行分片按时间顺序去重合并，自动剥离 `<skill>` 注入文本并提取结构化问答记录。

- **工作目录映射与排除清理**：本机 `redactions/stop-cwds.json` 记录会话标识与工作目录的对应关系（上限 `8,192` 条，含本机真实路径，严禁对外公开）。命中 `--exclude` 规则的会话立即清除 `pending/` 暂存且不留存对话正文，仅更新 `excluded_seen.json` 文件统计元数据。
- **对话正文与规划附件**：同一轮次重复提交的相同用户输入在配对前自动去重；符合采集范围的 Antigravity `brain/<会话目录>/` 下 `implementation_plan.md`、`task.md` 与 `walkthrough.md` 一并作为规划交接附件归档。
- **跨端与子任务回执**：增量同步自动扫描课题目录下的 `.agents/subagent_receipts/` 与 `state/receipts/`（跳过未结束的 `.running.json`，读取定稿 `.final.json`），分列记录退出码、峰值输入 Token、运行期压缩标记与审查判定状态，字段含义见[退出码约定、事件流统计与越界回滚](../template/skills/cae-interop/SKILL.md#退出码约定事件流统计与越界回滚)。

### 外部客户端数据库只读采集

OpenCode 数据目录依次按 `OPENCODE_DATA_DIR`、可移植操作系统接口（Portable Operating System Interface，简称 POSIX）环境的 `$XDG_DATA_HOME/opencode` 与默认 `~/.local/share/opencode` 解析。采集器通过 `core.readonly_sqlite_snapshot` 只读临时快照读取 `opencode.db`（校验 `session_v2`、`session_message`、`session_part` 三张表），跳过子代理会话与已归档会话，对残缺记录按失败保护跳过而不覆盖既有归档。Codex `thread_history_1.sqlite` 默认经私有只读快照读取，文件体积超过 `512 MiB` 时自动切换为只读统一资源标识符（Uniform Resource Identifier，简称 URI）流式查询；若预写式日志（Write-Ahead Logging，简称 WAL）文件为零字节，则附加 `?mode=ro&immutable=1` 以保持原数据库目录零旁文件残留。

<a id="如何判断同步完成"></a>

### 同步完成条件

检查命令返回的 JSON（JavaScript Object Notation，JavaScript 对象表示法）状态时，应分别核对 `local_capture_ok`、`local_index_ok` 与 `cloud_sync_status` 三项独立指标，不得仅凭进程退出码为 `0` 推断全文索引与云盘同步均已完成：

| 状态指标 | 完成判定条件 | 延后或异常时的运行行为 |
| --- | --- | --- |
| `local_capture_ok`（采集归档） | 本机可见会话采集写入未因空间不足或损坏文档中止，且本机 `archive/` 与 `pending/` 目录可读无采集异常 | 云盘离线或暂不可达时待交付项暂存于 `pending/`，`local_capture_ok` 仍保持 `true`，本机归档与检索不受影响；遇到宿主卷未确认、空间不足或暂存目录不可读时置为 `false`。 |
| `local_index_ok`（全文索引） | `watermarks.json` 满足 `index_gen >= capture_gen` 且 `dirty_doc_ids` 为空列表 | 遇到锁竞争或磁盘余量不足时，待更新文档保留于 `dirty_doc_ids`，下次 `sync` 或 `reindex` 自动补建并推进 `index_gen`。 |
| `cloud_sync_status`（云盘同步） | 未配置云盘时为 `"unconfigured"`；已配置云盘时待交付队列已清空，且跨设备来源清单与本设备读回回执（`confirmed: true`）均同步一致为 `"ok"` | 云盘离线或仍有待上传、待回读项时记为 `"pending"`；清单格式或摘要校验异常时记为 `"error"` 并保护已提交的本机索引不被破坏。 |

### 索引事务与中断恢复

写入操作由 `history.lock` 串行保护；只读查询以 `mode=ro&immutable=1` 与 `PRAGMA query_only = ON` 打开连接，不申请写锁也不生成旁文件。正式索引库采用 SQLite `DELETE` 回滚日志与 `synchronous=FULL`，在单次数据库事务内同步更新文档表、元数据表、FTS5 倒排索引及批次序号。单份来源清单读写上限为 `64 MiB`，本机状态文件替换前均校验字节上限与文件身份；全量重建先在 `.reindex-staging` 临时目录完成校验后再原子替换正式索引库，临时目录均携带 `owner.json` 归属记录。

### 空间检查与宿主卷

WSL 虚拟文件系统的可见剩余空间并不反映承载 `ext4.vhdx` 虚拟磁盘的 Windows 宿主物理卷真实余量。若本机状态目录位于 WSL 虚拟盘内，请先确认虚拟盘所在的 Windows 盘符并设置对应 DrvFS（Drive File System，WSL 宿主卷驱动文件系统）挂载路径（亦可在 `config.json` 中写入 `"wsl_host_mount"`）：

```bash
export UGUARD_HISTORY_HOST_MOUNT=/mnt/e
```

程序读取 `/proc/self/mountinfo` 核验最内层挂载点：本机状态卷至少保留 `256 MiB` 可用空间，WSL 宿主物理卷至少保留 `1 GiB` 可用空间。未确认 WSL 宿主承载卷时，定时采集、全量索引重建及累计超过 `64 MiB` 的待交付写入均会暂停并报告 `host_disk_unknown`。遇到空间余量告警时，请先清理宿主物理卷或核查挂载配置，切勿直接手动删除 `index/history.db` 或 `pending/` 暂存目录。

### 定时任务管理

Windows 采用 UTF-16（16-bit Unicode Transformation Format，16 位统一码转换格式）编码的标准 Task Scheduler 任务定义文件注册计划任务，该文件为可扩展标记语言（Extensible Markup Language，简称 XML）格式，注册命令为 `schtasks /Create /XML <xml_path> /TN <name> /F`；Linux 与 WSL 采用 `systemd --user` 用户级定时器。安装或修改前先运行 `schedule status` 与 `--dry-run` 预演：

```powershell
python3.14 -B -X utf8 cae_history.py schedule install --interval-minutes 300 --dry-run
python3.14 -B -X utf8 cae_history.py schedule install --daily 23:30 --dry-run
```

获用户批准后执行注册，并用 `schedule status` 核对下次触发时间与 `--scheduled` 参数入口：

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
python3.14 -B -X utf8 cae_history.py since --after 2026-12-10 --cwd "<任意已登记或未登记课题目录>" --cursor "<上一页 next_cursor>" --with-user-turns
python3.14 -B -X utf8 cae_history.py since --after 2026-12-10T00:00:00Z --until 2026-12-15T18:00:00Z --project cfd --client codex --with-user-turns
```

`since`、`search` 与 `status` 均为纯只读命令，不申请写锁，也不隐式触发同步或索引重建：

1. **任意课题目录跨侧路径匹配**：`--cwd` 支持直接传入尚未预先登记别名的任意课题目录，自动按规范化路径分段匹配前缀（Windows 盘符路径与 WSL `/mnt/<drive>` 路径自动跨侧映射匹配，无 `cwd_unmatched` 阻断）。
2. **最新会话优先排序与确定性游标翻页**：跨日分卷按逻辑会话合并后，按**最新活动时间戳降序**排列并优先分配摘录配额。当匹配会话数超出单页 `--limit`（`1..200`）或单页字符上限（单轮最多 `600` 字符、单会话最多 `6` 轮、单页合计最多 `24,000` 字符）时，返回确定性 `next_cursor`、`truncated: true` 与剩余 `omitted_sessions`；连续传入 `--cursor <next_cursor>` 翻页直至 `next_cursor` 为 `null`，即可完整读取该时间窗内的全部会话记录。

| 退出码 | 状态含义 |
| --- | --- |
| `0` | 查询正常完成（含 `ok`、`no_match`、`skipped`、`disabled`、`offline` 以及在线 `search` 的 `partial`）。 |
| `1` | `since` 缺少本机索引库（`index_missing`），或遇到写锁占用、异常旁文件、索引不可读（`index_busy` 或 `index_unreadable`）。 |
| `2` | 命令行参数校验未通过（如起止时间倒置、`--limit` 超出范围、无效 `--cursor` 或筛选条件冲突）。 |

更新课题基准文件 `.cae/project_anchors.md` 时推进 `last_reorganized_at` 时间戳的前提条件，见[日常使用指南](workflow-guide.md#课题基准文件按需更新流程)。

## 五、升级迁址与隐私边界

1. **升级前准备**：核对当前归档目录与设备名称，保留 `config.json`、定时任务配置及本地备份；待在途读写操作正常结束后，按[资产归属、升级迁移与卸载](architecture-and-hooks.md#配置合并备份和恢复)更新五客户端脚本，未经用户确认不改动系统定时任务启停状态。
2. **升级后核查**：在 Windows 与 WSL 两侧分别运行 `status` 与 `schedule status`，核实三项独立状态指标与 WSL 宿主承载卷配置正常。
3. **字符边界自动脱敏与对外共享复核**：所有采集入库的文本均按字符边界匹配规则自动脱敏紧邻中日韩文字的 API（Application Programming Interface，应用程序编程接口）密钥、邮箱地址、带 Base64（64 基编码格式）`=` 或 `==` 填充尾缀的 `Bearer` 令牌、隐私增强邮件格式（Privacy-Enhanced Mail，简称 PEM）私钥块、`.env` 敏感键值、本机用户主目录路径与内网地址，同时原样保留科学计算专业术语与无量纲特征参数。对外分享任何归档记录前，仍须人工复核正文内容与保密授权范围。
4. **云盘同步排除范围**：私人云盘同步客户端必须排除 `.gemini/`、`.codex/`、`.claude/`、`.dsh/`、`.config/opencode/`、`.opencode/`、OpenCode 本机数据目录、`.git/`、`.agents/subagent_receipts/`、`state/receipts/`、`.integration-evidence/` 与本机历史状态根目录。
