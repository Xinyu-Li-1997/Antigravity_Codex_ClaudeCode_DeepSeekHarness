---
name: cae-harness
description: >
  提供跨四端与 CI 通用的纯标准库科研防伪验证器（算例与图件覆盖门禁、远端全绿发版门禁、分域事实与论文数值定理守恒核验），
  以及四端对称对等工兵（peer_agent）、本机模型自动发现（discover-models）与云盘动静分离提纯镜像（sync-mirror）。
---

# cae-harness 使用规程

`scripts/` 全部能力仅依赖 Python 3.11+ 标准库。Windows 使用 `python -B -X utf8`，WSL2 与 Linux 使用 `python3 -B -X utf8`。生产发版核验需可用的 Git 远端与 GitHub API。

1. **跨端通用防伪门禁与事实核验验证器（L1）**：
   - `scripts/coverage_gate.py` 的 `lock-spec` 与 `check --require-lock` 共同验证并锁定算例、方法与必交模板。覆盖报告分别输出 `expected_artifact_count`、`verified_artifact_count`、`failed_artifact_count`、`pending_artifact_count`。必交图件待核即返回非零，严格核验跨格去重、非有限值检查与 `active_batch_id` 血缘。
   - `scripts/release_gate.py check` 核对工作树、目标分支与提交、版本真源、标签对象及可信工作流同一次运行的完整矩阵。
   - `scripts/cae_harness.py check-grounding --mode {auto,doc,paper,axioms}` 对软件说明检查词法依据与文档卫生，对 `.tex` 检查图件引用、证明环境及数值与定理守恒。`--before` 比单稿，`--diff-ref` 比基准与现稿的并集。
2. **四端真实账号对称互调工兵（`scripts/peer_agent.py`，L3）**：
   - 任何客户端均可作为对称主控，通过 `peer_agent.py`（或 `cae_harness.py peer-agent`）按需唤起目标对等端（`agy`、`codex`、`claude`、`dsh`）；平时未提及异端时仅使用本端原生子代理。
   - **动态口语模型匹配与四档模式**：基于本机四端真实模型缓存与 `fleet_profile(.local).json` 解析口语简写（默认规避 Codex `ultra`，回执记录 `actual_model`）；内置 `--preset <review|clean|work|interactive>` 四档模式并支持单开关覆盖；注入 `UGUARD_PEER_DEPTH=1` 阻断跨端二次套娃。
   - **零假 HOME、标准输入 EOF 解耦与原子回执**：复用各端真实登录凭据（不伪造 `CODEX_HOME`、`CLAUDE_CONFIG_DIR`、`DSH_HOME`，Claude 严禁 `--bare`）；无头输入写毕立即关闭 `stdin` 发送 EOF；完工后在 `.agents/subagent_receipts/<timestamp>_<target>_<id>.json` 原子写入不超过 2 KB 的结构化回执。
3. **本机模型发现与云盘动静分离提纯镜像（L4 / L2）**：
   - `cae_harness.py discover-models` 只读探测本机四端 CLI 版本、真实模型缓存与特性信号，输出标准化清单。
   - `cae_harness.py sync-mirror` 从四端会话日志（含 DSH `.jsonl.zstd`）剥离工具噪声导出精炼 `.md`，汇聚四端正式工件、课题锚点、技能 Markdown 副本及 100% 抹除密钥后的 `CC Switch` 卡片结构快照。

## 对等工兵参数与调用接口

用户显式指定的客户端、模型、推理努力度按最高优先级执行，严禁静默降级。`peer_agent.py` 命令行参数如下：

| 参数 | 默认值 | 作用说明 |
| --- | --- | --- |
| `--target` | 必填 | 目标对等端代号（`agy`、`codex`、`claude`、`dsh`） |
| `--preset` | `review` | 四档预设：`review`（无头+只读+带技能）、`clean`（无头+只读+禁技能）、`work`（无头+可写+带技能）、`interactive`（有头交互） |
| `--prompt` | 读 stdin | 任务提示词；未提供时从标准输入完整读取 |
| `--model` | 缺省 | 指定模型标识或自然口语简写（动态匹配本机缓存与配置，未知新模型原样透传） |
| `--effort` | 缺省 | 推理努力度挡位（`low`、`medium`、`high`、`xhigh`、`max`） |
| `--headless` / `--headed` | 随预设 | 显式覆盖无头静默执行或唤起有头终端与桌面端 |
| `--skills` / `--no-skills` | 随预设 | 显式覆盖携带或关闭领域技能注入 |
| `--readonly` / `--writable` | 随预设 | 显式覆盖只读沙箱或允许工作区写入权限 |
| `--resume` | 缺省 | 恢复既有会话上下文 ID |
| `--cwd` | 当前目录 | 指定执行的工作区路径 |
| `--timeout` | `0` | 硬超时秒数（默认 `0`：无死超时，等待回合自然结束） |
| `--dry-run` | 关闭 | 仅装配打印命令行参数与解析后的 `actual_model`，不拉起子进程 |

各端原生 CLI 参数映射契约：
- **Antigravity**（`agy`）：无头装配 `-p --input-format stream-json --output-format stream-json --print-timeout 0s`（单行 NDJSON 输入）。`--no-skills` 映射为 `--disable-slash-commands`。`--readonly` 映射为 `--mode plan --sandbox`，`--writable` 映射为 `--mode accept-edits`，有头模式装配 `-i`。
- **Codex**（`codex`）：无头装配 `codex exec --json -s <read-only|workspace-write> -c approval_policy="never" --skip-git-repo-check -C <cwd>`。`--no-skills` 采用 `-c` 内存覆盖，支持 `--resume <id>`。
- **Claude Code**（`claude`）：无头装配 `claude -p --output-format stream-json --verbose`，保留真实登录态且严禁 `--bare`。`--no-skills` 映射为 `--disable-slash-commands`。`--readonly` 映射为 `--permission-mode dontAsk --tools Read,Grep,Glob`，`--writable` 映射为 `--permission-mode acceptEdits`。
- **DeepSeek Harness**（`dsh`）：无头装配 `dsh --profile headless --json --permission-mode <read-only|workspace-write> --approval-policy never`（带模型挡位时自动生成临时 `--patch` 覆盖文件并附加 `-` 读取标准输入）。

## 常用命令示例

```powershell
# 1. 跨端通用防伪门禁（算例覆盖矩阵、事实与论文改稿数值定理守恒、远端 CI 全绿发版核验）
$SCRIPTS = "$HOME\.gemini\config\plugins\user-guard\skills\cae-harness\scripts"
python -B -X utf8 "$SCRIPTS\coverage_gate.py" lock-spec --spec coverage_spec.json --output .cae/coverage.lock.json
python -B -X utf8 "$SCRIPTS\coverage_gate.py" check --target . --spec coverage_spec.json --lock-file .cae/coverage.lock.json --require-lock
python -B -X utf8 "$SCRIPTS\cae_harness.py" check-grounding --target . --strict --doc-hygiene --mode auto
python -B -X utf8 "$SCRIPTS\cae_harness.py" check-grounding --target paper.tex --diff-ref HEAD --strict --doc-hygiene
python -B -X utf8 "$SCRIPTS\release_gate.py" check --repo . --tag V<X.Y.Z> --remote origin --branch main

# 2. 对称对等工兵互调（四档预设与口语模型点名）
python -B -X utf8 "$SCRIPTS\peer_agent.py" --target codex --preset review --model "最高" --prompt "审查数值离散格式守恒性"
python -B -X utf8 "$SCRIPTS\peer_agent.py" --target claude --preset clean --prompt "净室盲读核验边界条件相容性"
python -B -X utf8 "$SCRIPTS\peer_agent.py" --target dsh --preset review --prompt "推导局部熵产不等式"

# 3. 本机四端模型发现与云盘动静分离提纯镜像
python -B -X utf8 "$SCRIPTS\cae_harness.py" discover-models
python -B -X utf8 "$SCRIPTS\cae_harness.py" sync-mirror --dry-run
```

## 验收底线与防伪要求

只读审查前后核验工作区零非预期改动；主会话采纳任何子代理或跨端结论前须亲自打开原文件核对精确行号（R6）；验收严禁放宽容差、守恒或收敛阶判据，严禁将超时或失败项谎报为通过。
