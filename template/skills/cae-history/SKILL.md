---
name: cae-history
description: >
  面向 Google Drive 等个人云盘的轻量级跨客户端私人历史归档与全文检索模块（Python 3.14 标准库）。
  支持 Antigravity、Codex、Claude Code、DeepSeek Harness 与 OpenCode（内置 compression.zstd 解压与只读 SQLite 快照），
  具备端云分离本地 FTS5 索引、敏感字段脱敏以及 Windows 与 Linux 定时补扫管理。
---

# 私人历史归档（cae-history）

`cae-history` 是与会话连续性钩子完全解耦的独立轻量模块（运行期仅使用 Python 3.14 标准库，内置 `compression.zstd` 与 `sqlite3` FTS5），用于将本机五客户端（Antigravity、Codex、Claude Code、DeepSeek Harness 与 OpenCode）的已筛选对话按项目与环境增量归档至用户指定的私人云盘目录（如 Google Drive `AgentHistory/科研工作历史`）。

本地状态目录保持稳定：Windows 为 `%LOCALAPPDATA%\cae-harness\history`，Linux 与 WSL 为 `~/.local/state/cae-harness/history`（可通过 `UGUARD_HISTORY_STATE_DIR` 覆盖，便于隔离测试），存放 `config.json`、`redactions/stop-masks.json` 与全文检索数据库 `index.sqlite3`（仅保留在本机，不写入云盘）。

## 常用命令

可在任意课题目录中直接执行以下已绑定 Python 3.14 的命令：

```{{SHELL}}
# 查看接入状态、云盘可见性与待补扫会话数
{{HISTORY_CMD}} status

# 首次接入或在新设备上校验接入已有私人历史库
# 注意：--dest 必须填写“科研工作历史”的上级目录，勿直接传入含“科研工作历史”的路径
{{HISTORY_CMD}} init --dest "<云盘上级目录>" --device desktop --project "proj_a=<课题目录>"
{{HISTORY_CMD}} init --dest "<云盘上级目录>" --device laptop --expect-library-sha256 "<已有库 library.json 的 SHA-256>"

# 手动增量补扫、全量复查回填与旧镜像只读导入
{{HISTORY_CMD}} sync
{{HISTORY_CMD}} backfill
{{HISTORY_CMD}} import-legacy --source "<旧镜像目录>"

# 按时间窗口纯只读提取多端增量对话与有界用户发言摘要（用于课题活档案按需重整）
{{HISTORY_CMD}} since --after 2026-12-10 --cwd . --with-user-turns --limit 30
{{HISTORY_CMD}} since --after 2026-12-10T00:00:00Z --until 2026-12-15T18:00:00Z --project proj_a --client codex --with-user-turns

# 本机关键词全文检索、重建索引与暂停自动采集
{{HISTORY_CMD}} search "关键词" --project proj_a --limit 10
{{HISTORY_CMD}} reindex
{{HISTORY_CMD}} disable

# 定时补扫任务管理（支持旧任务迁移）
{{HISTORY_CMD}} schedule status
{{HISTORY_CMD}} schedule install --interval-minutes 300
{{HISTORY_CMD}} schedule remove
```

## 增量盘点（`since`）、离线诊断与定时任务边界

1. **单快照严格只读与离线可用**：`since` 在打开本机 `index.sqlite3` 前后均核验其为无 `-wal`、`-shm`、`-journal` 旁文件且非 WAL 文件头的同一静态快照，并在单一 SQLite 不可变只读连接（`mode=ro&immutable=1`）内完成查询。命令不创建 `history.lock`，不隐式触发 `sync` 或 `reindex`，遇 WAL、快照变动或损坏索引返回 `index_unreadable`（退出码 `1`）。
2. **时间窗口与跨日聚合**：`--after`（必填）与 `--until`（可选）均解析为 UTC 时刻，支持 `YYYY-MM-DD` 与带时区的 ISO-8601 时间戳；`--until` 为纯日期时包含该整日，为时间戳时按半开区间 `[after, until)` 比较。查询先将跨日分卷按逻辑会话聚合（保留全部 `paths` 与总轮次），再统一筛选与限流。
3. **课题目录与项目解析**：`--cwd` 采用纯词法归一化，自动跨匹配 Windows 盘符路径（`D:\...`）与 WSL 挂载路径（`/mnt/d/...`），按最长匹配对照 `config.json` 的 `projects` 映射。未命中任何项目时返回 `status: "no_match"` 与 `reason: "cwd_unmatched"`；若 `--cwd` 与 `--project` 冲突，或传入空筛选参数，以退出码 `2` 报错。
4. **元扫描与有界用户发言摘录**：第一遍扫描优先读取 `doc_meta` 元数据表（遇旧版无 `doc_meta` 索引时自动以只读方式回退解析正文，零写入）；启用 `--with-user-turns` 后，第二遍按需回读选中会话的相关分卷，返回受单轮上限、每会话最多 6 轮与总字符预算约束的摘要，并附 `truncated` 与 `omitted_turns` 标记。
5. **退出码约定与前置补扫**：
   - 退出码 `0` 对应 `ok`、`no_match`、`skipped`、`disabled`、`offline` 与 `partial`。推进课题重整时间基准前，须同时确认 `sync` 与 `status` 均为 `status: "ok"`，`since` 返回 `ok` 或 `reason: "no_match"`（排除 `cwd_unmatched`、`skipped` 及索引错误），且 `truncated: false`。
   - 退出码 `1` 对应 `index_missing`、`index_busy` 与 `index_unreadable`。退出码 `2` 对应非法或倒置日期、`--limit` 超出 `1..200`、显式空筛选参数，以及 `--cwd` 与 `--project` 冲突。
   - DeepSeek Harness 与 OpenCode 均不注册外部生命周期钩子，且正在进行中的当前会话尚未写入归档；执行 `since` 前应按 `sync → status → since` 顺序补扫（OpenCode 默认跳过内部子代理子会话及带 `time_archived` 标记的临时归档探针会话；如需纳入 DSH 无头会话，可在 `init` 时附加 `--include-dsh-headless`）。
6. **离线只读诊断与定时任务等价判定**：云盘离线时，`status` 与 `sync` 附加只读字段 `offline_reason`（例如 WSL 下 `/mnt/<盘符>` 未挂载返回 `wsl_drvfs_unmounted`，后台不执行自动挂载）。`schedule status` 自动识别同机解释器软链与跨客户端同源 `cae_history.py` 及其同目录运行期模块副本，字节内容全部一致时不重复提示升级；仅当模块内容不一致或仍指向旧入口时报告 `needs_upgrade: true`。

## 隐私与安全边界

1. 归档前自动剥离客户端系统提示与脱敏常见凭据令牌，支持通过 `--exclude` 排除指定项目目录，并在本机 `redactions/stop-masks.json` 中按单向摘要遮蔽自定义会话标识。
2. 支持外部生命周期钩子的客户端（Antigravity、Codex、Claude Code）仅在本地 `config.json` 明确 `enabled: true` 时，于会话结束通过独立短时子进程触发 `cae_history.py on-stop`（故障静默放行，不影响正常对话）；无外部钩子的客户端（DeepSeek Harness、OpenCode）通过手动运行 `sync` 或定时补扫任务完成增量归档（OpenCode 数据目录按 `OPENCODE_DATA_DIR`、POSIX `$XDG_DATA_HOME/opencode` 与 `~/.local/share/opencode` 依次解析，经私有临时目录只读快照读取 `opencode.db`）。
3. 云盘同步工具仍须排除 `.gemini/`、`.codex/`、`.claude/`、`.dsh/`、全局 `.config/opencode/`（或自定义 `OPENCODE_CONFIG_DIR`）、项目级 `.opencode/`、本地数据目录 `.local/share/opencode/`（或 `OPENCODE_DATA_DIR`）、`.git/`、`.agents/subagent_receipts/`、`state/receipts/` 与 `.integration-evidence/`。
