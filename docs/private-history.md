# 私人历史库指南（cae-history）

`cae-history` 是面向 Google Drive 等个人云盘的独立轻量级历史归档模块（Python 3.14+ 纯标准库），将本机 Antigravity、Codex、Claude Code、DeepSeek Harness 与 OpenCode 的历史对话按项目与环境增量导出为可读 Markdown，并在本机维护 SQLite FTS5 全文检索索引。

## 一、端云分离布局与兼容性

- **云盘私人目录**（如 Google Drive 中的 `AgentHistory/科研工作历史`）：存放 `library.json`（库标识元数据）、各环境摘要清单以及按项目分目录的 `.md` 对话归档。
- **本机私有状态目录**（不进入云盘，兼容既有部署不改路径，存放 `config.json`、`redactions/stop-masks.json` 与 `index.sqlite3`）：
  - Windows：`%LOCALAPPDATA%\cae-harness\history`
  - Linux 与 WSL：`~/.local/state/cae-harness/history`
  - 自动化测试可通过环境变量 `UGUARD_HISTORY_STATE_DIR` 重定向至临时目录。

所有原始客户端配置与数据目录（`.gemini/`、`.codex/`、`.claude/`、`.dsh/`、全局 `.config/opencode/` 或自定义 `OPENCODE_CONFIG_DIR`、项目级 `.opencode/`，以及 OpenCode 数据目录 `.local/share/opencode/` 或 `OPENCODE_DATA_DIR`）、版本与回执目录（`.git/`、`.agents/subagent_receipts/`、`state/receipts/`、`.integration-evidence/`）以及本机 FTS5 数据库 `index.sqlite3` 均保留在本地，不参与云盘同步。

## 二、首次接入与多设备校验

以下命令在 Windows、WSL 与 Linux 均使用独立 Python 3.14，脚本路径指向任一已安装客户端的 `skills/cae-history/scripts/cae_history.py`。安装完成后，各客户端的 `cae-history/SKILL.md` 已自动渲染为绑定本机真实路径的可直接执行命令：

```powershell
# 主设备首次接入（--dest 必须为“科研工作历史”的上级目录，避免生成嵌套目录；可用 --project 登记课题别名映射）
<Python3.14路径> -B -X utf8 "<客户端配置目录>/skills/cae-history/scripts/cae_history.py" init --dest "<私人云盘上级目录>" --device desktop --project "cfd=<课题目录>"

# 查看当前接入状态、云盘可见性与待同步计数
<Python3.14路径> -B -X utf8 "<客户端配置目录>/skills/cae-history/scripts/cae_history.py" status

# 在主设备核算已有库 library.json 的 SHA-256（Linux 与 WSL 可用 sha256sum）
Get-FileHash "<私人云盘上级目录>\科研工作历史\library.json" -Algorithm SHA256

# 第二台设备接入同一个私人历史库（传入主设备核实的 library.json SHA-256）
<Python3.14路径> -B -X utf8 "<客户端配置目录>/skills/cae-history/scripts/cae_history.py" init --dest "<私人云盘上级目录>" --device laptop --expect-library-sha256 "<摘要>"
```

- 如需在课题初始化时按需纳入 DSH 无头会话，可在 `init` 中显式指定 `--include-dsh-headless`（默认不采集）。
- 已通过 `--project alias=path` 登记的课题目录，可在后续 `search --project <alias>`、`since --project <alias>` 与 `since --cwd <目录>` 中直接引用。
- 若第二台设备尚未同步本配置仓库与五客户端受管文件，先按[使用指南的多设备离线包与双侧配置同步规程](workflow-guide.md#多设备离线包git-bundle与双侧配置同步规程)经 `git bundle` 完成仓库更新与安装部署，再执行上述 `init --expect-library-sha256` 接入同一私人历史库。

## 三、日常同步、全量回填、关键词检索与定时补扫

```powershell
# 手动执行增量补扫（自动使用 Python 3.14 内置 compression.zstd 解析 DSH 归档，并经 opencode.db 只读快照采集与文档摘要比对增量归档）
<Python3.14路径> -B -X utf8 "<客户端配置目录>/skills/cae-history/scripts/cae_history.py" sync

# 全量复查回填与旧版镜像只读导入
<Python3.14路径> -B -X utf8 "<客户端配置目录>/skills/cae-history/scripts/cae_history.py" backfill
<Python3.14路径> -B -X utf8 "<客户端配置目录>/skills/cae-history/scripts/cae_history.py" import-legacy --source "<旧镜像目录>"

# 本机关键词全文检索、重建索引与暂停采集
<Python3.14路径> -B -X utf8 "<客户端配置目录>/skills/cae-history/scripts/cae_history.py" search "关键词" --project cfd --limit 10
<Python3.14路径> -B -X utf8 "<客户端配置目录>/skills/cae-history/scripts/cae_history.py" reindex
<Python3.14路径> -B -X utf8 "<客户端配置目录>/skills/cae-history/scripts/cae_history.py" disable

# 查看、安装或升级及移除定时补扫任务（Windows 计划任务与 Linux systemd-user）
<Python3.14路径> -B -X utf8 "<客户端配置目录>/skills/cae-history/scripts/cae_history.py" schedule status
<Python3.14路径> -B -X utf8 "<客户端配置目录>/skills/cae-history/scripts/cae_history.py" schedule install --interval-minutes 300
<Python3.14路径> -B -X utf8 "<客户端配置目录>/skills/cae-history/scripts/cae_history.py" schedule install --daily 23:30
<Python3.14路径> -B -X utf8 "<客户端配置目录>/skills/cae-history/scripts/cae_history.py" schedule remove
```

- **OpenCode（`opencode.db`）只读快照采集与基于文档摘要的增量归档**：`sync` 按优先 `OPENCODE_DATA_DIR`、POSIX 其次 `$XDG_DATA_HOME/opencode`、默认 `~/.local/share/opencode` 定位 `opencode.db`，通过 L0 `readonly_sqlite_snapshot` 在 `0o700` 专用临时目录流式复制主库及 `-wal`、`-shm` 旁文件并以只读模式合并最新 WAL 帧（对宿主机原库零写入、零锁干扰）。采集阶段从快照读取非子代理（跳过 `parent_id` 非空项）且未归档（跳过 `time_archived` 非空的脚本临时探针会话）的完整可见会话，不在 SQL 查询层做增量行过滤，而是按 `session_v2.directory`（回退 `project.worktree`）匹配已登记课题并生成脱敏 Markdown 后，基于文档内容 SHA-256 摘要比对执行云盘增量归档、跨项目重归属核对、FTS5 索引更新与 `since` 时间窗统计。
- **虚拟挂载云盘安全覆写**：向云盘写入已有 Markdown 归档、同步清单与库元数据（`library.json`、`README.md`）前，先以云盘模式核验目标文件类型与链接计数。该校验放行常规文件（`st_nlink == 1`）以及 Google Drive 虚拟挂载盘文件（`st_nlink == 0` 且文件节点号非零），同时继续拒绝符号链接、非普通文件与硬链接（`st_nlink >= 2`）。本机私有状态目录的原子写入继续执行 `st_nlink == 1` 严格检查。
- **离线只读诊断（`offline_reason`）**：当云盘目录不可达时，`status` 与 `sync` 在返回 `status: "offline"` 与 `cloud_visible: false` 的同时附加纯只读 `offline_reason` 字段，用于区分具体离线成因：`wsl_drvfs_unmounted`（WSL 下 `/mnt/<盘符>` 未挂载或访问异常）、`destination_missing`（目标目录缺失或非目录）、`destination_unreachable`（目录或库标识读取失败）、`library_marker_missing`（库标识文件缺失）与 `library_verification_failed`（库校验未通过）。出现 `wsl_drvfs_unmounted` 时，可重启 WSL 或由用户自行手动挂载驱动器；后台程序不自动挂载，也不会调用 `sudo`。
- **定时任务跨端等价识别**：`schedule status` 核对已登记的 Windows 计划任务或 Linux `systemd --user` 定时器时，会同时检验三项条件：
  1. 任务所用 Python 3.14 解释器经软链解析后与当前解释器等价（Windows 下同目录 `python.exe` 与 `pythonw.exe` 互认）；
  2. 命令行参数精确为 `-B -X utf8 <脚本路径> sync`（Windows 任务无多余工作目录，Linux 服务单元其余内容与模板一致）；
  3. 脚本为位于当前路径或本机五客户端受管目录内的安全普通文件 `cae_history.py`，且入口脚本及同目录运行期模块字节内容均与当前版本完全一致。

  三项同时满足时返回 `needs_upgrade: false`；若脚本内容存在差异或仍指向旧版 `cae_harness.py`，仍标记 `needs_upgrade: true`。

## 四、只读时间窗口增量盘点（`since`）

面向课题活档案按需重整与跨端回顾，`cae_history.py since` 无需猜测检索关键词即可按时间窗口从本机 `index.sqlite3` 提取五客户端（Antigravity、Codex、Claude Code、DSH、OpenCode）的增量对话清单与有界用户发言摘要：

```powershell
# 提取自上次重整以来的本课题五端增量对话与有界用户发言摘要
<Python3.14路径> -B -X utf8 "<客户端配置目录>/skills/cae-history/scripts/cae_history.py" since --after 2026-12-10 --cwd . --with-user-turns --limit 30

# 指定精确 UTC 时间窗口、项目别名与单个客户端
<Python3.14路径> -B -X utf8 "<客户端配置目录>/skills/cae-history/scripts/cae_history.py" since --after 2026-12-10T00:00:00Z --until 2026-12-15T18:00:00Z --project cfd --client codex --with-user-turns
```

- **单快照严格只读与零副作用**：`since` 跳过可写文件锁 `history.lock`，不会隐式触发 `sync` 或 `reindex`，也不向本机状态目录写入任何文件。打开本机 `index.sqlite3` 前后，程序均核验该文件保持同一普通文件节点与字节长度、不附带活动的 `-wal`、`-shm` 或 `-journal` 旁文件且文件头不属于 WAL 模式，并在单一不可变只读快照连接（`mode=ro&immutable=1`、`busy_timeout=2000`、`query_only=ON`）内完成全流程查询，云盘离线时同样可用。若遇到 WAL 模式、并发替换或未完成恢复的索引，返回 `index_unreadable` 与退出码 `1`。
- **UTC 时刻与跨日长会话聚合**：`--after`（必填）与 `--until`（可选）均支持 `YYYY-MM-DD` 日期与带 `Z` 或 `±HH:MM` 时区偏移的 ISO-8601 时间戳。纯日期 `--until` 包含该完整 UTC 日，时间戳则按半开区间 `[after, until)` 筛选；非法、空值、溢界、倒置日期或超微秒非零精度以退出码 `2` 拒绝。比对时同时读取会话起始 `stamp` 与正文受控轮次标题（归档写入阶段会对正文内的同形标题与首行分支标记执行可逆转义以防伪造）。程序先将同一逻辑会话的全部跨日分卷聚合并保留全部 `paths`、总轮次与窗口内轮次计数，再执行筛选与条目限流。
- **Windows 与 WSL 跨侧 `--cwd` 词法解析**：`--cwd` 采用纯词法路径归一化，不探测文件系统符号链接。它在路径组件边界上跨匹配 Windows 盘符路径（`D:\...`）与 WSL 路径（`/mnt/d/...`），按最长规范化路径深度对照 `config.json` 中的 `projects` 映射，并在等价根目录绑定多个不同别名时拒绝歧义。若 `--cwd` 未命中任何已登记项目，返回 `status: "no_match"` 与 `reason: "cwd_unmatched"`，不会退化为全库输出。若 `--cwd` 与 `--project` 相互冲突，或传入 `--cwd ""`、`--project ""` 等空筛选参数，均以退出码 `2` 立即拒绝。
- **零正文元扫描与有界用户发言摘录**：第一遍扫描优先读取索引持久化的 `doc_meta` 元数据表，不读取完整正文；若遇到尚未升级的旧版无 `doc_meta` 索引，则自动以只读方式回退解析。仅当启用 `--with-user-turns` 时，第二遍按路径为最终选中的逻辑会话（不超过 `limit` 条）中含窗口内用户轮次的分卷按需回读正文。摘录过程跳过空轮次并折叠超长编码块，折叠前记录原始长度 `chars_original` 与折叠块数 `blobs_folded`，同时执行单轮 `600` 字符上限、每逻辑会话最多 `6` 轮与全响应 `24,000` 字符预算，并显式输出 `truncated` 与 `omitted_turns` 字段。所有输出路径均独立校验为合法库内相对路径，拒绝绝对路径、冒号盘符、保留设备名、非法月份、UNC 前缀与 `..`。
- **结构化退出码与前置补扫要求**：`ok`、`no_match` 与 `skipped`（未启用）返回退出码 `0`；`index_missing`、`index_busy` 与 `index_unreadable` 返回 `1`；参数非法、为空或冲突返回 `2`。由于 DSH 与 OpenCode 无外部结束钩子且当前进行中会话尚未写入归档，重整活档案前须依次执行 `sync`、`status` 与 `since`。仅当 `sync` 与 `status` 均返回 `status: "ok"`（排除 `offline` 与 `partial`），`since` 返回 `status: "ok"` 或 `status: "no_match"` 且 `reason: "no_match"`（排除 `cwd_unmatched`、`skipped` 与任何索引错误），且满足 `truncated: false` 时，方可推进重整时间基准；完整五步规程见[使用指南](workflow-guide.md#双层活档案按需点名重整流程)。

## 五、升级迁址与隐私边界

- **旧版定时任务平滑升级**：若原机曾通过旧版 `cae_harness.py history sync` 登记 5 小时定时任务，`schedule status` 会自动识别并标出 `needs_upgrade: true`。经用户批准后运行 `schedule install --interval-minutes 300`，即可原地切换为 Python 3.14 与独立 `cae_history.py sync`（Windows 上优先选用同目录 `pythonw.exe` 静默运行）。若跨客户端调用已升级的同源副本，详见第三节的等价识别规则。
- **隐私脱敏与目录排除**：写入云盘前自动剥离系统提示并脱敏常见凭据字段，本机 `redactions/stop-masks.json` 按单向摘要遮蔽自定义会话标识；如需排除特定项目目录，在 `init` 时传入 `--exclude <路径>`。归档文本仍可能包含研究正文，须存放于受控私人云盘，对外分享前逐项复核内容与权限。
