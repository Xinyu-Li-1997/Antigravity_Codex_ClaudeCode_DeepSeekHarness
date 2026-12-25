---
name: cae-history
description: >-
  将五客户端可见会话脱敏归档至本机与可选私人云盘，提供采集、检索索引与云盘同步三项独立状态查询、SQLite FTS5 全文检索、最新优先时间窗游标翻页（since --cwd --cursor）及定时增量采集。仅在跨会话历史检索、课题时间窗回顾或归档同步排查时加载；日常代码实现与无需查阅历史记录的任务勿加载。
---

# 会话历史脱敏归档与检索（cae-history）

跨设备查阅历史会话原文、回顾课题建模决定或排查归档同步状态时，先运行只读状态查询。本机负责可见对话采集、敏感信息自动脱敏与 SQLite 全文检索第 5 版扩展（Full-Text Search 5，简称 FTS5）全文索引，私人云盘同步为可选功能。完整配置与运维说明见[私人历史库指南](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/blob/main/docs/private-history.md)。

本机历史状态根目录在 Windows 默认为 `%LOCALAPPDATA%\cae-harness\history`，在 Linux 与适用于 Linux 的 Windows 子系统（Windows Subsystem for Linux，简称 WSL）默认为 `~/.local/state/cae-harness/history`，可通过 `--state-dir`、`CAE_HISTORY_HOME`（或兼容环境变量 `UGUARD_HISTORY_STATE_DIR`）指定。在 WSL 虚拟盘内运行时，可通过 `UGUARD_HISTORY_HOST_MOUNT` 或 `config.json` 中的 `wsl_host_mount` 指定宿主卷对应的 WSL 宿主盘驱动文件系统（Drive File System，简称 DrvFS）挂载路径。

## 本机归档、检索索引与云盘同步状态

`status`、`sync`、`on-stop` 与 `reindex` 统一返回三项彼此独立的状态指标：

- `local_capture_ok`（布尔值）：反映本机采集与 `archive/` 归档目录是否正常。命中 `--exclude` 排除路径或通配规则的会话会立即清理 `pending/` 暂存且不留存任何对话正文，仅在 `state/excluded_seen.json` 记录 7 天有效期的文件统计元数据（`path_sha256`、`size`、`mtime_ns`、`expires_at`），不会导致状态降级；超大或损坏的源日志按 `(path_sha256, size, mtime_ns)` 记录负向状态缓存，原文件未变化时不重复解析报错，亦不采用长时锁死退避。
- `local_index_ok`（布尔值）：依据 `state/watermarks.json` 中的递增批次序号判定，当且仅当 `index_gen >= capture_gen` 且待更新文档队列 `dirty_doc_ids == []`（为空）时为 `true`。`on-stop` 采集会话后立即对本机 `index/history.db` 执行单文档写入更新；若遇 `SQLITE_BUSY` 锁竞争，会将该文档标识记入 `dirty_doc_ids` 并报告 `local_index_ok: false`，待后续 `on-stop`、`sync` 或 `reindex` 补建待更新索引并清空队列后恢复为 `true`。
- `cloud_sync_status`（字符串）：取值为 `"ok"`（云盘记录已同步一致）、`"unconfigured"`（未配置云盘目录，纯本机模式）、`"pending"`（云盘离线，或仍有待上传及待回读项）或 `"error"`（云盘清单或写入校验异常）。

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
{{HISTORY_CMD}} since --after 2026-12-10 --cwd "<任意已登记或未登记课题目录>" --cursor "<上一页 next_cursor>" --with-user-turns
{{HISTORY_CMD}} since --after 2026-12-10T00:00:00Z --until 2026-12-15T18:00:00Z --project proj_a --client codex --with-user-turns
```

`since` 按逻辑会话合并跨日分卷，支持直接对未预先登记的任意课题目录传入 `--cwd <dir>` 执行规范化路径前缀匹配（Windows 盘符与 WSL `/mnt/<drive>` 自动跨侧映射匹配，无 `cwd_unmatched` 阻断）。返回结果按**最新会话优先（活动时间戳降序）**排列并优先分配摘录配额；当匹配会话超出单页 `--limit` 或单页摘录配额时，返回确定性 `next_cursor`、`truncated: true` 与剩余 `omitted_sessions`，可连续传入 `--cursor <next_cursor>` 翻页直至 `next_cursor` 为 `null` 完成完整时间窗回顾。

更新课题基准文件（`.cae/project_anchors.md`）并推进 `last_reorganized_at` 时间戳前，须依次确认：

1. `local_capture_ok` 与 `local_index_ok` 均为 `true`，且 `cloud_sync_status` 为 `"ok"`（或纯本机模式 `"unconfigured"`；已接入云盘时先运行 `sync` 拉取其他设备记录）。
2. `since` 已翻至末页（`next_cursor` 为 `null` 且 `omitted_sessions: 0`），或返回有效空时间窗（`status` 与 `reason` 均为 `no_match`）。

## 初始化接入、增量同步与索引重建

以下命令会写入本机历史状态目录（及已配置的私人云盘目录），须在用户获批范围内执行。省略 `--dest` 时可单独启用纯本机历史归档与全文检索。

```{{SHELL}}
# 接入私人云盘历史库，或省略 --dest 仅启用纯本机历史归档与检索
{{HISTORY_CMD}} init --dest "<云盘上级目录>" --device desktop --project "proj_a=<课题目录>"
{{HISTORY_CMD}} init --device workstation --exclude "**/classified_case/**"
{{HISTORY_CMD}} init --dest "<云盘上级目录>" --device laptop --expect-library-sha256 "<已有库 library.json 的安全散列算法 SHA-256 摘要>"

# 手动增量同步（含补建待更新索引）、全量历史回填、旧归档导入、重建索引与停用采集
{{HISTORY_CMD}} sync
{{HISTORY_CMD}} backfill
{{HISTORY_CMD}} import-legacy --source "<旧归档目录>"
{{HISTORY_CMD}} reindex
{{HISTORY_CMD}} disable
```

Antigravity、Codex 与 Claude Code 通过会话结束钩子触发 `on-stop` 即时采集与单文档索引；DeepSeek Harness（DSH）与 OpenCode 通过手动或定时任务运行 `sync` 执行增量采集。

## 定时任务注册与隐私脱敏边界

安装、修改、恢复或移除系统定时任务前须先获用户批准。Windows 采用 UTF-16 标准任务计划程序可扩展标记语言（XML）配合 `schtasks /Create /XML <xml_path> /TN <name> /F` 注册，Linux 与 WSL 采用 `systemd --user` 定时器；常规重新安装保留既有停用状态，仅在获准恢复运行时附加 `--resume`。

```{{SHELL}}
{{HISTORY_CMD}} schedule install --interval-minutes 300
{{HISTORY_CMD}} schedule install --interval-minutes 300 --resume
{{HISTORY_CMD}} schedule remove
```

所有入库文本均按美国信息交换标准代码（ASCII）字符边界匹配规则自动脱敏紧邻中日韩文字的应用程序编程接口（API）密钥、邮箱地址、带 Base64 `=` 或 `==` 填充的 `Bearer` 令牌、隐私增强邮件格式（Privacy-Enhanced Mail，简称 PEM）私钥块、`.env` 敏感键值、本机用户主目录路径与内网地址，同时原样保留科学计算术语与无量纲参数。私人云盘同步客户端须排除各客户端原始配置目录、本机历史状态根目录与代码版本库 `.git/`。
