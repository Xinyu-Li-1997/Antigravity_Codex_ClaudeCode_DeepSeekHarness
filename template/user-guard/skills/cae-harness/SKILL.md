---
name: cae-harness
description: >
  提供跨四客户端与 CI 通用的纯 Python 标准库静态核验器（算例与图表覆盖校验、发版前远端 CI 校验、文档事实与论文数值定理守恒校验），
  以及跨客户端协作调度器（peer_agent）、本机可用模型探测（discover-models）与多机云盘只读导出（sync-mirror）。
---

# cae-harness 使用说明

`scripts/` 下全部工具仅依赖 Python 3.11+ 标准库，无需安装第三方包。Windows 环境使用 `python -B -X utf8` 执行，WSL2 与 Linux 环境使用 `python3 -B -X utf8` 执行。发版前远端校验需访问 Git 远端仓库与 GitHub API。

1. **三项通用静态校验脚本（L1）**：
   - `scripts/coverage_gate.py`：先通过 `lock-spec` 锁定算例契约哈希（防止后续漏跑算例时删减分母），再运行 `check --require-lock` 核验各算例与对照方法的必交图表。输出报告分别统计 `expected_artifact_count`、`verified_artifact_count`、`failed_artifact_count` 与 `pending_artifact_count`，同时校验图像非纯白、不同算例未重复复用同一图像字节、汇总表不含 `NaN`/`Inf` 且全部产物均归属现役批次 `active_batch_id`。
   - `scripts/release_gate.py check`：创建正式发布标签前，核对工作区无未提交改动、本地与远端主干提交一致、三处版本声明一致、标签唯一且远端 GitHub Actions 同一轮跨平台测试矩阵全部通过。
   - `scripts/cae_harness.py check-grounding --mode {auto,doc,paper,axioms}`：针对软件技术文档核对命令行参数、文件路径、排版卫生与计数一致性；针对 `.tex` 论文检查图表引用、空壳证明环境，并配合 `--before` 或 `--diff-ref` 比对改稿前后科学数值、量纲换算、正负号、指数阶或定理量词是否发生非预期漂移。
2. **跨客户端协作调度器（`scripts/peer_agent.py`，L3）**：
   - 未点名其他客户端时仅使用当前客户端内置子代理；需调用异源模型开展独立审查或协作实现时，任一客户端均可通过 `peer_agent.py`（或 `cae_harness.py peer-agent`）调用本机另一已安装客户端（`agy`、`codex`、`claude`、`dsh`）。
   - **口语模型简称解析与四档预设模式**：自动读取本机各客户端模型缓存与 `fleet_profile(.local).json` 解析口语模型描述（调用 Codex 默认规避后台无限派生的 `ultra` 挡位，并在回执中记录实际解析出的 `actual_model`）；提供 `--preset <review|clean|work|interactive>` 四档预设模式，并自动向子进程注入 `UGUARD_PEER_DEPTH=1` 限制为单层跨端调用。
   - **复用本机登录态与原子回执写入**：直接复用本机真实登录态（不伪造临时 `CODEX_HOME`、`CLAUDE_CONFIG_DIR`、`DSH_HOME`，调用 Claude 严禁传入 `--bare`）；无头模式将提示词写入 `stdin` 后立即关闭输入管道以防子进程阻塞；执行完毕后向课题目录 `.agents/subagent_receipts/<timestamp>_<target>_<id>.json` 原子写入不超过 2 KB 的 JSON 回执。
3. **本机模型探测与多机云盘导出（L4 与 L2）**：
   - `cae_harness.py discover-models`：只读输出本机四个客户端当前的 CLI 版本、可用模型清单与推理参数支持情况。
   - `cae_harness.py sync-mirror`：将四客户端原始会话日志（含 DSH 的 `.jsonl.zstd` 压缩日志）剥离工具调用冗余信息后导出为紧凑 Markdown 文件，同时将正式设计方案与图表、课题基准声明、技能规范副本以及 100% 清除密钥后的 `CC Switch` 供应商卡片结构汇总至云盘同步目录。

## 跨端协作参数与调用接口

用户明确指定的客户端、模型与推理强度按最高优先级执行，目标不可用时直接报错退出，不静默降级。`peer_agent.py` 主要参数如下：

| 参数 | 默认值 | 说明 |
| --- | --- | --- |
| `--target` | 必填 | 目标客户端代号（`agy`、`codex`、`claude`、`dsh`） |
| `--preset` | `review` | 四档预设：`review`（无头只读+加载技能）、`clean`（无头只读+禁用技能净室盲读）、`work`（无头可写+加载技能）、`interactive`（启动有头交互终端或窗口） |
| `--prompt` | 读 stdin | 任务指令文本；省略该参数时从标准输入读取全文 |
| `--model` | 缺省 | 模型全名或口语简称（自动匹配本机可用模型，未知新模型名原样透传） |
| `--effort` | 缺省 | 推理强度挡位（`low`、`medium`、`high`、`xhigh`、`max`） |
| `--headless` / `--headed` | 随预设 | 显式覆盖无头后台运行或有头交互模式 |
| `--skills` / `--no-skills` | 随预设 | 显式覆盖是否加载本地技能与斜杠命令 |
| `--readonly` / `--writable` | 随预设 | 显式覆盖只读沙箱或允许修改当前工作区文件 |
| `--resume` | 缺省 | 指定既有会话 ID 续接上下文 |
| `--cwd` | 当前目录 | 指定任务执行的课题工作目录 |
| `--timeout` | `0` | 硬超时秒数（默认 `0` 不设固定截断上限，等待单轮自然结束） |
| `--dry-run` | 关闭 | 仅输出底层拼接命令行与解析出的 `actual_model`，不启动子进程 |

各客户端底层 CLI 映射规则：
- **Antigravity**（`agy`）：无头模式执行 `-p --input-format stream-json --output-format stream-json --print-timeout 0s`（单行 JSON 输入）；`--no-skills` 映射为 `--disable-slash-commands`；只读模式传 `--mode plan --sandbox`，可写模式传 `--mode accept-edits`，有头交互加 `-i`。
- **Codex**（`codex`）：无头模式执行 `codex exec --json -s <read-only|workspace-write> -c approval_policy="never" --skip-git-repo-check -C <cwd>`；`--no-skills` 通过 `--enable skip_host_skill_discovery` 屏蔽宿主技能发现，支持 `--resume <id>`。
- **Claude Code**（`claude`）：无头模式执行 `claude -p --output-format stream-json --verbose`，保留真实登录态且绝不添加 `--bare`。`--no-skills` 映射为 `--disable-slash-commands`；只读模式传 `--permission-mode dontAsk --tools Read,Grep,Glob`，可写模式传 `--permission-mode acceptEdits`。
- **DeepSeek Harness**（`dsh`）：无头模式执行 `dsh --profile headless --json --permission-mode <read-only|workspace-write> --approval-policy never`（指定模型或推理强度时自动生成临时 `--patch` 文件并在末尾追加 `-` 读取标准输入；有头交互模式启动 `dsh web`）。

## 常用命令示例

```powershell
# 1. 算例覆盖校验、文档与论文改稿数值守恒校验、发版前远端 CI 校验
$SCRIPTS = "$HOME\.gemini\config\plugins\user-guard\skills\cae-harness\scripts"
python -B -X utf8 "$SCRIPTS\coverage_gate.py" lock-spec --spec coverage_spec.json --output .cae/coverage.lock.json
python -B -X utf8 "$SCRIPTS\coverage_gate.py" check --target . --spec coverage_spec.json --lock-file .cae/coverage.lock.json --require-lock
python -B -X utf8 "$SCRIPTS\cae_harness.py" check-grounding --target . --strict --doc-hygiene --mode auto
python -B -X utf8 "$SCRIPTS\cae_harness.py" check-grounding --target paper.tex --diff-ref HEAD --strict --doc-hygiene
python -B -X utf8 "$SCRIPTS\release_gate.py" check --repo . --tag V<X.Y.Z> --remote origin --branch main

# 2. 跨客户端协作调用（四档预设与口语模型解析）
python -B -X utf8 "$SCRIPTS\peer_agent.py" --target codex --preset review --model "最高" --prompt "核查有限体积数值通量的离散守恒性"
python -B -X utf8 "$SCRIPTS\peer_agent.py" --target claude --preset clean --prompt "净室核查初边值条件与特征边界相容性"
python -B -X utf8 "$SCRIPTS\peer_agent.py" --target dsh --preset review --prompt "验算局部熵不等式余项符号"

# 3. 探测本机四客户端可用模型与导出云盘只读快照
python -B -X utf8 "$SCRIPTS\cae_harness.py" discover-models
python -B -X utf8 "$SCRIPTS\cae_harness.py" sync-mirror --dry-run
```

## 结果复核与汇报准则

只读审查任务执行完毕后，工作区不得产生任何文件改动；采纳任何子代理或跨端回执结论前，主会话必须亲自打开原文件核对精确行号（规则 `R6`）；严禁放宽数值误差容差或删改断言通过测试，出现失败或超时须如实披露。
