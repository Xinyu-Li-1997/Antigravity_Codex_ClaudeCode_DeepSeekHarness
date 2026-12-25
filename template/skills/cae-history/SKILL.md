---
name: cae-history
description: >-
  将 Antigravity、Codex、Claude Code、DeepSeek Harness 和 OpenCode 的可见对话归档到私人云盘，支持本机全文检索、按时间窗口增量盘点（`since`）、离线诊断及 Windows、Linux 和 WSL 定时补扫。仅在跨设备历史对话检索、课题时间窗盘点或排查历史归档与定时补扫时加载；日常代码实现与无需查阅历史会话的任务勿加载。
---

# 私人历史归档（cae-history）

跨设备查阅原文、核对课题决定或排查历史同步故障时，先检查本机状态。各设备通过私人云盘交换 Markdown 归档和清单，SQLite FTS5 索引仅保存在本机。命令已绑定本机 Python 3.14 解释器和脚本路径。配置、故障恢复及升级步骤见[私人历史库指南](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/blob/main/docs/private-history.md)。

本机状态目录在 Windows 默认为 `%LOCALAPPDATA%\cae-harness\history`，在 Linux 和 WSL 默认为 `~/.local/state/cae-harness/history`。隔离测试可设置 `UGUARD_HISTORY_STATE_DIR`。在 WSL 虚拟盘内首次回填或启用定时补扫前，核实发行版虚拟磁盘文件所在的 Windows 卷，用 `UGUARD_HISTORY_HOST_MOUNT` 指定该卷实际的 DrvFS 挂载点。定时服务未必继承终端变量，接入后可在本机 `config.json` 中设置 `wsl_host_mount`。

## 只读查询与预演

`status`、`search` 和 `since` 不隐式补扫、恢复或重建索引。预演不确认交付，遇到 `sqlite_preview_requires_snapshot` 时无法在内存中完整核验外部 SQLite 库。

```{{SHELL}}
{{HISTORY_CMD}} status
{{HISTORY_CMD}} schedule status
{{HISTORY_CMD}} sync --dry-run
{{HISTORY_CMD}} init --dest "<云盘上级目录>" --device desktop --project "proj_a=<课题目录>" --dry-run
{{HISTORY_CMD}} schedule install --interval-minutes 300 --dry-run
{{HISTORY_CMD}} search "关键词" --project proj_a --limit 10
{{HISTORY_CMD}} since --after 2026-12-10 --cwd . --with-user-turns --limit 30
{{HISTORY_CMD}} since --after 2026-12-10T00:00:00Z --until 2026-12-15T18:00:00Z --project proj_a --client codex --with-user-turns
```

`since` 按逻辑会话合并跨日分卷。日期按 UTC 计算，截止日期包含整日，带时区时间戳按左闭右开区间筛选。`--cwd` 按已登记目录的最长匹配选择课题。遇 `cwd_unmatched` 先核实目录和项目别名。用户发言摘录仅供定位，须按 `paths` 回查原文和相邻回复，补查被截断的轮次与遗漏的会话。

## 接入、补扫与重建

以下命令会写入数据，按授权范围单独执行。`--dest` 填写“科研工作历史”的上级目录。项目映射用于归类，用 `--exclude` 排除指定目录。仅在获准采集 DSH 无头会话时附加 `--include-dsh-headless`。

```{{SHELL}}
# 主设备接入或新设备核验已有库，按需选择一项
{{HISTORY_CMD}} init --dest "<云盘上级目录>" --device desktop --project "proj_a=<课题目录>"
{{HISTORY_CMD}} init --dest "<云盘上级目录>" --device laptop --expect-library-sha256 "<已有库 library.json 的 SHA-256>"

# 手动增量补扫、全量复查回填与旧镜像只读导入
{{HISTORY_CMD}} sync
{{HISTORY_CMD}} backfill
{{HISTORY_CMD}} import-legacy --source "<旧镜像目录>"

# 仅重建本机索引，或暂停采集
{{HISTORY_CMD}} reindex
{{HISTORY_CMD}} disable
```

只有 Antigravity、Codex 和 Claude Code 配有会话结束钩子。DSH 与 OpenCode 依靠手动或定时补扫。当前会话尚未归档的决定须另行核对。遇 `deferred_to_sync` 时检查常规补扫结果。遇 `invalid_stop_cwds` 或 `stop_cwds_full` 时保留本机目录登记表，按[会话归属、附件与回执](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/blob/main/docs/private-history.md#会话归属附件与回执)核查排除条件与尚未归档的来源。

重整课题前，依次运行获准的 `sync`、`status` 和 `since`。推进时间基准前，逐项确认以下条件。

1. `sync` 和 `status` 顶层状态均为 `ok`，前者的 `index.current` 与后者的 `index_current` 均为 `true`。
2. `since` 返回 `ok`，或有效空时间窗（`status` 和 `reason` 均为 `no_match`），且结果须同时满足 `truncated: false` 和 `omitted_sessions: 0`；若返回 `truncated: true`、`cwd_unmatched` 或其他异常状态则严禁推进 `last_reorganized_at`。

退出码 `0` 也可能表示跳过、离线或部分完成。遇 `unsupported_sqlite` 时核查来源库结构。遇 `sqlite_orphan_session`、`sqlite_orphan_text_part` 或 `sqlite_unresolved_message` 时，核查 OpenCode 会话、消息和正文的关联。遇 `unavailable_manifest` 或清单回退时，先向来源设备核实版本，勿用空清单替代。显式 `reindex` 不发布云盘回执。

索引缺失时，在线 `search` 可能返回 `partial`，`since` 返回 `index_missing`。退出码 `1` 提示检查索引缺失、占用或不可读，退出码 `2` 提示检查参数或执行错误。云盘离线时查看 `offline_reason`。遇 `pending_unreadable` 时，即使 `pending` 为零也须复查待交付目录。来源缓存写入失败时检查 `source_cache.reason` 和 `issues`。空间不足或承载卷未知时核实余量与挂载点，不要自行挂载、清理待交付项或删除索引日志。

## 定时任务

安装、迁移、恢复或移除定时任务前须获批准。即使 `needs_upgrade` 为 `false`，旧任务也可能仍执行普通 `sync`。迁移时显式指定已核实的间隔或每日时刻，安装后用 `schedule status` 复查触发时间，确认 `scheduled_entry` 为 `true`，即已切换到 `sync --scheduled`。普通安装保留 Windows 任务或触发器的停用状态，也保留 Linux 和 WSL 定时器的 `disabled` 或 `inactive` 状态。仅在获准恢复时使用 `--resume`。

```{{SHELL}}
{{HISTORY_CMD}} schedule install --interval-minutes 300
{{HISTORY_CMD}} schedule install --interval-minutes 300 --resume
{{HISTORY_CMD}} schedule remove
```

定时补扫成功后进入冷却期，失败或中断后退避。若 `issues` 包含 `schedule_state_save_failed`，本次调度结果未能保存。核查 `scheduler_state.json` 和 `status` 中的 `last_sync` 及其时间，不能仅凭定时任务状态认定补扫成功。

## 隐私与安全边界

待旧版读写任务正常结束后，统一更新共用状态目录的各端脚本。云盘同步工具须排除客户端私有配置和原始数据、本机历史状态目录、版本库的 `.git/`、`.agents/subagent_receipts/`、`state/receipts/` 与 `.integration-evidence/`。共享前核查文件名、原文、脱敏结果及授权。
