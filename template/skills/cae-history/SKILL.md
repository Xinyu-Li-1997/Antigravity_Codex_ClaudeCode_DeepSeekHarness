---
name: cae-history
description: >-
  将五客户端可见会话脱敏归档至本机与可选私人云盘，提供采集、检索索引与云盘同步三项独立状态查询、SQLite FTS5 全文检索、按最近活动时间倒序查询会话摘要及定时增量采集。仅在跨会话历史检索、课题时间窗回顾或归档同步排查时加载；日常代码实现与无需查阅历史记录的任务勿加载。
---

# 会话历史脱敏归档与检索（cae-history）

跨设备查阅历史会话原文、回顾课题建模决定或排查归档同步状态时，先运行只读状态查询。本机负责可见对话采集、敏感信息自动脱敏与 SQLite 全文检索第 5 版扩展（Full-Text Search 5，简称 FTS5）全文索引，私人云盘同步为可选功能。完整配置与运维说明见[私人历史库指南](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/blob/main/docs/private-history.md)。

本机历史状态根目录在 Windows 默认为 `%LOCALAPPDATA%\cae-harness\history`，在 Linux 与适用于 Linux 的 Windows 子系统（Windows Subsystem for Linux，简称 WSL）默认为 `~/.local/state/cae-harness/history`，可通过 `--state-dir`、`CAE_HISTORY_HOME`（或兼容环境变量 `UGUARD_HISTORY_STATE_DIR`）指定。在 WSL 虚拟盘内运行时，可通过 `UGUARD_HISTORY_HOST_MOUNT` 或 `config.json` 中的 `wsl_host_mount` 指定宿主卷对应的 WSL 宿主盘驱动文件系统（Drive File System，简称 DrvFS）挂载路径。

## 本机归档、检索索引与云盘同步状态

`status`、`sync` 和 `reindex` 分别报告以下三项状态。`on-stop` 实际执行同步时也返回这些指标。未配置、已停用或锁忙时可能跳过采集，不返回三项指标。

- `local_capture_ok` 表示本机采集状态。`status` 检查待交付目录，`sync` 还检查存储中止、空间不足和文档不可读等错误。正常排除不视为采集失败。命中 `--exclude` 时阻断后续采集并清理 `pending/` 暂存（遇 `lock_busy` 锁忙时延后至下一轮锁空闲时清理），不新归档对话正文，亦不回溯删除此前已归档入库的本机历史包；仅在 `state/excluded_seen.json` 保存 7 天有效期内的文件统计信息（到期记录在读取时自动过滤、在写入更新时清理），同时本机 `redactions/stop-cwds.json` 保存会话标识与排除路径映射供后续排除判定（其中 `on-stop` 锁忙分支在工作目录命中排除规则时记录工作目录路径，仅转录路径命中排除规则时记录转录文件绝对路径）。超大或损坏日志的负向缓存仅在记录未满 7 天且路径摘要、大小和修改时间未变时有效，全量回填 `backfill` 忽略该缓存。
- `local_index_ok` 核查本机检索索引批次序号与可读性：`state/watermarks.json` 缺失（且无待入库批次与异常索引旁文件）时按默认零代次（`capture_gen = index_gen = 0`、`dirty_doc_ids` 为空）判为 `true`；已写入磁盘的相同未变更文档在 `capture_gen > index_gen` 且已位于 `dirty_doc_ids` 中时重复提交不会重复递增 `capture_gen`；若 `watermarks.json` 损坏非法、`index_gen < capture_gen`、`dirty_doc_ids` 非空，或 `status` 与实际同步检出索引发布未完成、存在异常旁文件、索引不可读、结构版本不符及 `capture_gen > 0` 时缺少索引，均返回 `false`。`on-stop` 遇到状态锁繁忙时跳过本轮同步并保留既有 `pending/` 暂存待后续同步合并，更新单文档索引遇到 `SQLITE_BUSY` 时也将待更新标识保留在队列中。后续同步或重建后须再次核查。
- `cloud_sync_status` 未配置云盘时为 `unconfigured`，清单或校验出错时为 `error`。无此类错误时，离线、仍有待交付或待回读项，或 `status` 检测到远端批次尚未同步，均记为 `pending`，其余为 `ok`。同步结果中的 `archive.confirmed` 表示归档确认，读回状态另见 `readback`。

## 只读查询、最新优先时间窗回顾与游标翻页

`status`、`search` 与 `since` 均为纯只读命令，不申请写锁，也不隐式触发同步或索引重建。

```{{SHELL}}
{{HISTORY_CMD}} status
{{HISTORY_CMD}} schedule status
{{HISTORY_CMD}} sync --dry-run
{{HISTORY_CMD}} init --dest "<云盘上级目录>" --device desktop --project "proj_a=<课题目录>" --dry-run
{{HISTORY_CMD}} schedule install --interval-minutes 300 --dry-run
{{HISTORY_CMD}} search "关键词" --project proj_a --limit 10
{{HISTORY_CMD}} since --after 2026-12-10 --cwd . --with-user-turns --limit 30
{{HISTORY_CMD}} since --after 2026-12-10 --cwd . --cursor "<上一页 next_cursor>" --with-user-turns
{{HISTORY_CMD}} since --after 2026-12-10T00:00:00Z --until 2026-12-15T18:00:00Z --project proj_a --client codex --with-user-turns
```

`since` 按逻辑会话合并跨日分卷，按最新活动时间降序返回会话摘要。`--cwd` 可指定未登记的课题目录，按规范化路径前缀匹配，支持 Windows 盘符与 WSL `/mnt/<drive>` 之间的路径映射。首页省略 `--cursor`，续页保持时间窗和筛选条件不变，传入上一页的 `next_cursor`。游标只用于遍历会话摘要。`--with-user-turns` 每个会话最多选取首轮和末 5 轮用户发言，摘录还受字符上限约束。

更新课题基准文件（`.cae/project_anchors.md`）并推进 `last_reorganized_at` 时间戳前，须依次确认：

1. 先固定带时区截止时刻 `scan_until`（若已先运行 `sync`，取早于本次 `sync` 启动且覆盖已归档范围的时刻），执行 `sync` 确认本次返回 `status` 为 `"ok"` 且异常计数字段 `issues` 为空对象 `{}`（返回 `"partial"` 或 `issues` 非空时不得推进时间戳），再运行 `status` 确认 `local_capture_ok` 与 `local_index_ok` 均为 `true`、`cloud_sync_status` 为 `"ok"`（或纯本机模式 `"unconfigured"`），并核查返回 JSON 中的 `warnings` 告警对象为空对象 `{}`（`warnings` 非空时须先行排查原因，未解除前不得推进时间戳）。
2. 以 `--after "<上次 last_reorganized_at>" --until "<scan_until>"` 固定时间窗运行 `since`，确认各页 `status` 均为 `"ok"`、返回提示列表 `notes`（若非空）已逐项核清，且末页 `next_cursor` 为空（JSON 为 `null`）与 `omitted_sessions` 为 `0`；若时间窗内无匹配会话，首页的 `status` 和 `reason` 须均为 `"no_match"`，且 `total_matched` 为 `0`（索引缺失或不可读时不得推进时间戳）。
3. 使用 `--with-user-turns` 时须在推进时间戳前逐个检查会话的 `omitted_turns` 和 `truncated`；凡有省略或截断，均须先回查归档正文核实完整发言。上述同步状态、`warnings` 告警对象与 `notes` 提示、游标完整性及归档正文全部核清并获用户批准后，方可将 `last_reorganized_at` 更新至该固定 `scan_until`。

## 初始化接入、增量同步与索引重建

以下命令会写入本机历史状态目录（及已配置的私人云盘目录），须在用户获批范围内执行。省略 `--device` 时默认采用 `local`；首次初始化且无既有云盘配置时，省略 `--dest` 进入纯本机历史归档与全文检索模式，已有云盘配置时再次运行 `init` 省略 `--dest` 会沿用既有云盘目录。对同一本机历史状态目录再次运行非预演 `init` 更新课题映射或排除规则时，传入的 `--device` 设备别名（含省略时的默认值 `local`）及当前宿主运行环境（`side`，如 Windows 宿主侧或 WSL 侧）须与首次初始化记录保持一致，否则报 `different_device` 并返回退出码 `2` 拒绝覆盖；校验通过后会重新将 `enabled` 置为 `true` 并执行全量同步。

```{{SHELL}}
# 接入私人云盘历史库，或首次初始化且无既有云盘配置时省略 --dest 启用纯本机归档（同一状态目录重复运行 init 须保持 --device 与运行环境一致；因 init 会立即执行全量同步且后续新增 --exclude 不回溯删除既有归档，需预先排除私密目录时宜在首次 init 即一并传入 --exclude）
{{HISTORY_CMD}} init --dest "<云盘上级目录>" --device desktop --project "proj_a=<课题目录>" --exclude "**/classified_case/**"
{{HISTORY_CMD}} init --device desktop --exclude "**/classified_case/**"
# 在第二台设备（或独立状态目录）执行
{{HISTORY_CMD}} init --dest "<云盘上级目录>" --device laptop --expect-library-sha256 "<已有库 library.json 的安全散列算法 SHA-256 摘要>"

# 手动增量同步（含补建待更新索引）、全量历史回填、旧归档导入、重建索引与停用采集
{{HISTORY_CMD}} sync
{{HISTORY_CMD}} backfill
{{HISTORY_CMD}} import-legacy --source "<旧归档目录>"
{{HISTORY_CMD}} reindex
{{HISTORY_CMD}} disable
```

Antigravity、Codex 与 Claude Code 通过会话结束钩子触发 `on-stop` 即时采集与单文档索引；DeepSeek Harness（DSH）与 OpenCode 通过手动或定时任务运行 `sync` 执行增量采集。运行 `disable` 将配置标记为停用采集：停用期间，手动运行 `sync`、`backfill`、`import-legacy` 与 `reindex` 在通过命令行参数校验、状态目录安全检查并正常取得状态写锁后，均不执行归档写入或索引重建，返回 `"skipped"`（`reason` 为 `"disabled"`，退出码为 `0`；若参数非法、状态目录无效或手动命令取锁超时，仍按实际错误返回非零退出码，而 `on-stop` 遇到锁占用时优先返回 `"skipped"`、`"lock_busy"` 与退出码 `0`）；既有本机归档与索引保留不变，纯只读查询命令（`status`、`search`、`since`）仍可正常使用。

增量同步将 Antigravity（AGY）2.0 Swarm 看板 `.system_generated/swarm/board.jsonl` 和计划 `.system_generated/swarm/plan.json` 作为交接附件归档。解析 JSON 后逐字段脱敏。Codex 配置目录下的 `plans/*.md` 仅采集该目录直属的 Markdown 文件，清理并脱敏后归档。同步还会查找各课题对应的工作区外本机状态回执，跳过未结束任务的 `.running.json`。

## 定时任务注册与隐私脱敏边界

`schedule` 仅管理宿主机默认状态目录。若 `--state-dir`、`CAE_HISTORY_HOME` 或 `UGUARD_HISTORY_STATE_DIR` 指向其他目录或显式传入空值，命令返回 `2`。

安装、修改、恢复或移除系统定时任务前须先获用户批准。Windows 采用 UTF-16 标准任务计划程序可扩展标记语言（XML）配合 `schtasks /Create /XML <xml_path> /TN <name>` 注册（首次创建不带 `/F` 保护同名任务，仅在更新已核实受管任务时附加 `/F`），Linux 与 WSL 采用 `systemd --user` 定时器；常规重新安装保留既有停用状态，仅在获准恢复运行时附加 `--resume`。

```{{SHELL}}
{{HISTORY_CMD}} schedule install --interval-minutes 300
{{HISTORY_CMD}} schedule install --interval-minutes 300 --resume
{{HISTORY_CMD}} schedule remove
```

归档前先脱敏，再截取摘要。密钥、邮箱、带填充的 `Bearer` 令牌、`.env` 敏感值、用户主目录和内网地址均在处理范围内。PEM、PGP 与 OpenSSH 私钥标记按大小写不敏感方式识别，遇到不完整的私钥块也须遮蔽可疑内容。私人云盘同步客户端须排除各客户端原始配置目录、本机历史状态根目录与代码版本库 `.git/`。
