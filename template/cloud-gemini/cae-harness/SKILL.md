---
name: cae-harness
description: 面向 Gemini 云端环境的科学计算工程规则（R0-R11）、原生子代理隔离编排、离线确定性核验与云盘交接预检规程。在云端开展求解器代码审查、大仓库分片阅读评估（read-plan）、跨子代理盲区核对（cross-check）、变更核对（reconcile）、文档词法事实校核（check-grounding）或将定稿代码经出站预检写回 Google Drive 同步目录（_gemini_handoff）时使用。
---
# cae-harness

面向 Gemini 云端环境的科学计算与高可靠软件工程验证及编排规程。本技能由上游仓库通过 `install.py --export-cloud-skills` 同源生成，针对云端沙箱不安装本机外部 CLI 的运行边界，整合全局工程规则 `R0-R11`、原生 `invoke_subagent` 隔离编排、Python 3.11+ 离线确定性核验脚本与 `_gemini_handoff` 出站安全预检工具（`scripts/cloud_handoff_guard.py`）。

## 触发场景

- 需要对云端沙箱或 Google Drive 同步项目执行文档词法基准与文风卫生校验（`check-grounding --strict --doc-hygiene`）。
- 面对大型求解器仓库或多篇长文稿，需要先离线评估上下文体积、切分大文件连续行段并规划并发读取波次（`read-plan`）。
- 需要在云端通过 `invoke_subagent` 并发组织只读摘录（`readonly-reader`）、逐行容差与符号核验（`readonly-auditor`）、独立推导（`readonly-collaborator`）或无倾向净室盲审。
- 在长会话自动压缩恢复后，需要只读盘点沙箱任务清单与公理审查单状态（`cloud_handoff_guard.py resume-check`）。
- 需要将云端定稿源码或文档写回 Google Drive 实时同步目录（`_gemini_handoff/<YYYYMMDD_任务简称>/`），并在上传前执行 UTF-8 无 BOM、LF 换行、NTFS 路径合法性与凭据脱敏预检（`cloud_handoff_guard.py preflight`）。

## 云端资源组成与运行边界

云端环境仅使用 Gemini 原生工具与本技能内置的纯 Python 3.11+ 标准库离线脚本，不调用本机 `codex`、`claude`、`dsh`、`agy` 等外部 CLI（`cae_harness.py` 的无头外部派工子命令仅用于本机工作站，在云端停用）：

- `references/global-rules-gemini.md`：适配云端沙箱与 Google Drive 交接模式的全局工程规则 `R0-R11`。
- `references/readonly-subagents.md`：同源适配自 `agents_spec.json` 的三类只读子代理与净室盲审 `invoke_subagent` 提示模板。
- `scripts/cae_harness.py`、`scripts/_harness/` 与 `fleet_profile.json`：提供 `check-grounding`、`read-plan`、`cross-check`、`reconcile` 四项纯离线核验子命令。
- `scripts/cloud_handoff_guard.py`：提供长会话恢复只读盘点（`resume-check`）与 `_gemini_handoff` 出站字节级预检及外置清单生成（`preflight`）。

## 执行步骤

1. **加载规则与拉取原始字节**：开始复杂审查或重构时，调用 `get_skill_resources` 读取 `references/global-rules-gemini.md` 与 `references/readonly-subagents.md`。读取 Google Drive 同步项目源码时，统一通过 `drive:download_file_content` 下载原始字节，避免预览转义改变文件内容。
2. **运行离线评估、校核与恢复盘点**时，先调用 `get_skill_resources` 将 `fleet_profile.json`、`scripts/cae_harness.py`、`scripts/cloud_handoff_guard.py` 与 `scripts/_harness/` 加载至沙箱，再在 `execute_bash` 中运行以下命令。

```bash
HARNESS="skills/user/cae-harness/scripts/cae_harness.py"
GUARD="skills/user/cae-harness/scripts/cloud_handoff_guard.py"

# 1. 文档词法基准、容量上限与文风卫生校验（须针对完整项目根目录运行）
python3 -B -X utf8 "$HARNESS" check-grounding --target "<沙箱项目根目录>" --strict --doc-hygiene

# 2. 大目录读前尺寸评估与超大文件连续行段切分
python3 -B -X utf8 "$HARNESS" read-plan --target "<沙箱项目根目录>" --cross-client-mode risk-tiered

# 3. 多路阅读覆盖矩阵核对与 Git 变更核对
python3 -B -X utf8 "$HARNESS" cross-check --target "<沙箱项目根目录>" --receipt "<汇总回执.json>" --read-plan "<阅读计划.json>"
python3 -B -X utf8 "$HARNESS" reconcile --target "<沙箱项目根目录>" --base-ref HEAD

# 4. 长会话压缩续接后的沙箱工作区只读盘点
python3 -B -X utf8 "$GUARD" resume-check --workspace "$PWD"
```

3. **发起原生 `invoke_subagent` 隔离协作与主会话复核**：按 `references/readonly-subagents.md` 构造自包含指令并发调用 `invoke_subagent`。唤醒后先调 `conversations:list(only_return_subagents=true)` 确认全部子代理终态，再用 `conversations:read` 读取结论，并由主会话亲自核对原文件精确行号（`R6`）。
4. **出站预检与 `_gemini_handoff` 原字节写回**：获用户明确指令写回云盘时，先在沙箱暂存待交付相对目录树 `<暂存根>/<YYYYMMDD_任务简称>/`，运行出站预检并把清单写至批次目录外侧（确保批次目录自身零改动）：

```bash
python3 -B -X utf8 "$GUARD" preflight   --batch-dir "<暂存根>/<YYYYMMDD_任务简称>"   --manifest-out "<暂存根>/<YYYYMMDD_任务简称>_MANIFEST.json"   --base-commit "<上游基准Git提交哈希>"
```

预检返回 `ok: true` 后，定位「计算机 > 我的计算机」下的同步目录，遇快捷方式先解析 `targetFileId`。批次文件按原相对路径上传至 `_gemini_handoff/<YYYYMMDD_任务简称>/`，清单单独上传至同级 `_gemini_handoff/<YYYYMMDD_任务简称>_MANIFEST.json`。两者均使用 `base64_content: "file:///..."` 与 `mime_type: "application/octet-stream"` 传输原始字节。上传完成后给出本机 `python -B -X utf8 install.py --verify-handoff _gemini_handoff/<YYYYMMDD_任务简称>` 及 `git diff` 命令，WSL2 与 Linux 使用 `python3`。

## 注意事项

- **严禁在云端调用外部本地 CLI**：云端沙箱无本地四端可执行文件，勿运行 `probe`、`plan`、`task`、`audit`、`gate`、`batch`。
- **严禁传 `text_content` 或直接覆写原项目文件**：云盘写回须统一落入 `_gemini_handoff/<YYYYMMDD_任务简称>/` 并使用 `file:///...` + `application/octet-stream`，防止触发在线文档格式转换或与桌面端同步产生双写冲突。
