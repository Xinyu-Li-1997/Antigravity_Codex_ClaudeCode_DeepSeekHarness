---
name: cae-harness
description: 面向 Gemini 云端环境的科学计算工程规则（R0-R11）、纯标准库科研防伪验证器（coverage_gate、release_gate、check-grounding 含论文数值与定理守恒门禁）、原生子代理隔离编排与 Google Drive 交接预检规程。
---
# cae-harness

通过 `install.py --export-cloud-skills` 将本技能从上游仓导出到 Gemini 沙箱。沙箱承担分片阅读、验证及出站预检，通过原生 `invoke_subagent` 协作，执行 `R0-R11`。交付字节上传独立 `_gemini_handoff` 批次，本机按出站树摘要验收。

## 触发场景

- 依据项目规格验证算例、方法、必交产物、现役批次和有效数值记录。图件须有可见内容证据才计入已验收，待核的必交项阻止通过。
- 对代码仓库、技术说明或 `.tex` 学术手稿执行分域事实锚定、文档卫生与改稿前后科学数值及定理守恒核验（`cae_harness.py check-grounding --mode auto --strict --doc-hygiene`，改稿比对可配 `--before` 或 `--diff-ref`，主动换算例数据时显式传 `--allow-diff-updates`）。
- 离线评估大型仓库上下文体积与分页读取预算、按函数或 `.tex` 章节边界切分大文件连续行段并规划并发读取波次（`read-plan`），或汇总核对多子代理盲区（`cross-check`、`reconcile`）。
- 长会话自动压缩续接后盘点沙箱工作区与公理审查状态（`cloud_handoff_guard.py resume-check`）。
- 将云端定稿源码或文稿经字节级预检（`cloud_handoff_guard.py preflight`）安全上传至 Google Drive 同步目录 `_gemini_handoff/<YYYYMMDD_任务简称>/`。

## 云端资源组成

- `references/global-rules-gemini.md`：适配云端沙箱与云盘接力模式的精简高信噪比工程规则 `R0-R11`。
- `references/readonly-subagents.md`：同源派生自 `agents_spec.json` 的只读摘录、逐行审计、独立推导与净室盲审 `invoke_subagent` 模板。
- `scripts/coverage_gate.py` 在纯标准库路径处理明确的数据和部分绘图格式。复杂矢量图和仅有结构证据的 PDF、JPEG 可能待核，详见其 `check --help`。
- `scripts/release_gate.py` 核验版本、Git 对象及远端 CI。生产证明在具备对应远端和可信工作流的主机获取。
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

3. **原生只读协作。** 用 `invoke_subagent` 分片，通过 `conversations:list(only_return_subagents=true)` 核对终态。汇总时按完整阅读计划核对覆盖范围，`read-plan` 的摘要中可查 `plan_json_file`。文稿换用单位宏、表格或标签时，核对指定量的归属与单位，未配对的叙述交回主会话按 `R6` 查原文。
4. **出站预检与 `_gemini_handoff` 原字节写回**：获用户确认后，将批次清单生成至批次目录外侧并执行 `preflight`：

```bash
python3 -B -X utf8 "$SCRIPTS/cloud_handoff_guard.py" preflight --batch-dir "<暂存根>/<YYYYMMDD_任务简称>" --manifest-out "<暂存根>/<YYYYMMDD_任务简称>_MANIFEST.json" --base-commit "<基准Git提交SHA>"
```

预检成功后，通过 `base64_content: "file:///..."` 和 `mime_type: "application/octet-stream"` 传输批次及同级 `_MANIFEST.json`。交付时给出 `batch_tree_sha256` 和回执内的 `host_merge_commands`。接收人以本机可信 `install.py` 为入口，按同一摘要核验、预演和合入。

## 注意事项

- **云端不调用本地无头 CLI**：勿在云端沙箱执行 `probe`、`plan`、`task`、`audit`、`gate` 或 `batch`。
- **严禁直接覆写原项目文件或传 `text_content`**：始终通过 `_gemini_handoff` 独立批次目录传输原始字节，避免双写冲突与格式损坏。
