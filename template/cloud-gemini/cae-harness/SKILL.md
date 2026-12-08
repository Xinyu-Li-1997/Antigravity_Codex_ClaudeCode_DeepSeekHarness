---
name: cae-harness
description: 面向 Gemini 云端环境的科学计算工程规则（R0-R11）、纯标准库科研防伪验证器（coverage_gate、release_gate、check-grounding 含论文数值与定理守恒门禁）、原生子代理隔离编排与 Google Drive 交接预检规程。
---
# cae-harness

面向 Gemini 云端环境的科学计算与高可靠软件工程验证及编排规程。本技能由上游仓库通过 `install.py --export-cloud-skills` 同源导出，针对云端沙箱无本地外部 CLI 的运行边界，完整提供跨平台一致的第一层纯 Python 3.11+ 标准库验证器、全局工程规则 `R0-R11`、原生 `invoke_subagent` 隔离编排以及 `_gemini_handoff` 出站字节级预检工具。

## 触发场景

- 校验科研论文或课题仓库的算例轴 × 对照方法轴完整度、图表实质非空、跨格防复制与唯一现役批次血缘（`coverage_gate.py`）。
- 对代码仓库、技术说明或 `.tex` 学术手稿执行分域事实锚定、文档卫生与改稿前后科学数值及定理守恒核验（`cae_harness.py check-grounding --mode auto --strict --doc-hygiene`，改稿比对可配 `--before` 或 `--diff-ref`，主动换算例数据时显式传 `--allow-diff-updates`）。
- 离线评估大型仓库上下文体积与分页读取预算、按函数或 `.tex` 章节边界切分大文件连续行段并规划并发读取波次（`read-plan`），或汇总核对多子代理盲区（`cross-check`、`reconcile`）。
- 长会话自动压缩续接后盘点沙箱工作区与公理审查状态（`cloud_handoff_guard.py resume-check`）。
- 将云端定稿源码或文稿经字节级预检（`cloud_handoff_guard.py preflight`）安全上传至 Google Drive 同步目录 `_gemini_handoff/<YYYYMMDD_任务简称>/`。

## 云端资源组成

- `references/global-rules-gemini.md`：适配云端沙箱与云盘接力模式的精简高信噪比工程规则 `R0-R11`。
- `references/readonly-subagents.md`：同源派生自 `agents_spec.json` 的只读摘录、逐行审计、独立推导与净室盲审 `invoke_subagent` 模板。
- `scripts/coverage_gate.py`：算例覆盖矩阵、PNG、SVG、PDF、CSV 与 JSON 实质非空及现役数据代次血缘验证器。
- `scripts/release_gate.py`：版本四锚点一致性与远端跨平台 CI 全绿发版验证器（本机联网发版前必跑，云端可用于离线版本与标签预检）。
- `scripts/cae_harness.py`、`scripts/_harness/` 与 `fleet_profile.json`：提供 `check-grounding`、`read-plan`、`cross-check` 与 `reconcile` 四项纯离线子命令。
- `scripts/cloud_handoff_guard.py`：提供恢复盘点（`resume-check`）与出站字节级预检（`preflight`）。

## 执行步骤

1. **加载规则与下载原始字节**：调用 `get_skill_resources` 读取 `references/global-rules-gemini.md` 与 `references/readonly-subagents.md`；读取云盘项目源码统一用 `drive:download_file_content` 获取原始字节。
2. **在沙箱运行第一层纯标准库防伪验证器**：将 `fleet_profile.json`、`scripts/*.py` 与 `scripts/_harness/` 加载至沙箱后，在 `execute_bash` 中运行：

```bash
SCRIPTS="skills/user/cae-harness/scripts"

# 1. 算例矩阵完整度、图件防伪与现役批次血缘核验
python3 -B -X utf8 "$SCRIPTS/coverage_gate.py" check --target "<沙箱项目根目录>" --spec "<规格JSON>" --require-lock --lock-file "<锁文件JSON>"

# 2. 文档与论文分域事实核验及改稿数值定理守恒比对（.tex 自动启用 paper 模式）
python3 -B -X utf8 "$SCRIPTS/cae_harness.py" check-grounding --target "<沙箱项目根目录>" --strict --doc-hygiene --mode auto
python3 -B -X utf8 "$SCRIPTS/cae_harness.py" check-grounding --target "<改后手稿.tex>" --before "<改前旧稿.tex>" --strict --doc-hygiene

# 3. 读前分片评估、跨路覆盖对账与压缩恢复盘点
python3 -B -X utf8 "$SCRIPTS/cae_harness.py" read-plan --target "<沙箱项目根目录>" --cross-client-mode risk-tiered
python3 -B -X utf8 "$SCRIPTS/cae_harness.py" reconcile --target "<沙箱项目根目录>" --base-ref HEAD
python3 -B -X utf8 "$SCRIPTS/cloud_handoff_guard.py" resume-check --workspace "$PWD"
```

3. **原生 `invoke_subagent` 隔离协作与原文复核**：并发调用 `invoke_subagent` 完成分片审查或净室盲读；唤醒后先经 `conversations:list(only_return_subagents=true)` 核查终态，再由主会话亲自打开原文件核对精确行号（`R6`）。
4. **出站预检与 `_gemini_handoff` 原字节写回**：获用户确认后，将批次清单生成至批次目录外侧并执行 `preflight`：

```bash
python3 -B -X utf8 "$SCRIPTS/cloud_handoff_guard.py" preflight --batch-dir "<暂存根>/<YYYYMMDD_任务简称>" --manifest-out "<暂存根>/<YYYYMMDD_任务简称>_MANIFEST.json" --base-commit "<基准Git提交SHA>"
```

预检返回 `ok: true` 后，统一以 `base64_content: "file:///..."` 与 `mime_type: "application/octet-stream"` 上传至 `_gemini_handoff/<YYYYMMDD_任务简称>/` 及同级 `_MANIFEST.json`。上传完成后，向用户给出本机 `python -B -X utf8 install.py --verify-handoff _gemini_handoff/<YYYYMMDD_任务简称>`（WSL2 与 Linux 用 `python3`）验收命令。

## 注意事项

- **云端不调用本地无头 CLI**：勿在云端沙箱执行 `probe`、`plan`、`task`、`audit`、`gate` 或 `batch`。
- **严禁直接覆写原项目文件或传 `text_content`**：始终通过 `_gemini_handoff` 独立批次目录传输原始字节，避免双写冲突与格式损坏。
