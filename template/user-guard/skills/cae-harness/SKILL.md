---
name: cae-harness
description: >
  提供跨四端与 CI 通用的纯标准库科研防伪验证器（算例与图件覆盖门禁、远端全绿发版门禁、分域事实与论文数值定理守恒核验），
  并在四端对等轻量架构下按需调度对称无头工兵（peer_agent）、保留真实账号登录态与原子执行回执。
---

# cae-harness 使用规程

`scripts/` 的验证路径仅需 Python 3.11+ 标准库。Windows 用 `python -B -X utf8`，WSL2 与 Linux 用 `python3 -B -X utf8`。生产发版核验需可用的 Git 远端与 GitHub API。

1. **第一层：跨端通用防伪门禁与事实核验验证器。**
   - `scripts/coverage_gate.py` 的 `lock-spec` 与 `check --require-lock` 共同验证并锁定算例、方法与必交模板。覆盖报告分别输出 `expected_artifact_count`、`verified_artifact_count`、`failed_artifact_count`、`pending_artifact_count`。必交图件待核即返回非零。跨格去重、非有限值检查与 `active_batch_id` 血缘严格核验。
   - `scripts/release_gate.py check` 核对工作树、目标分支与提交、四处版本真源、标签对象及可信工作流同一次运行的完整矩阵。
   - `scripts/cae_harness.py check-grounding --mode {auto,software,paper}` 对软件说明检查词法依据与文档卫生，对 `.tex` 检查图件引用、证明环境及数值与定理。`--before` 比单稿，`--diff-ref` 比基准与现稿的并集。带标签、数学赋值与匹配表头的量按归属比对，普通叙述保留多重集核验。
2. **第二层：四端真实账号对称互调工兵（`scripts/peer_agent.py`）**：
   - 采用对等工兵设计，无中心总控单点，任何客户端均可通过 `peer_agent.py`（或 `cae_harness.py peer-agent`）安全派发对等工兵（`agy`、`codex`、`claude`、`dsh`）。
   - **零假 HOME 登录会话保全**：严禁伪造假的配置目录（不造假 `CODEX_HOME`、`DSH_HOME`，Claude 绝不加 `--bare`），直接使用各端真实已登录凭据与官方订阅。
   - **标准输入与 EOF 解耦**：通过管道或 `--prompt` 传参，子进程 `sys.stdin` 明确注入 EOF 关闭写入端，避免无头 CLI 因等待标准输入悬挂。
   - **原子回执落盘**：工兵完工后在当前工作区生成紧凑回执 `subagent_receipts/<timestamp>_<target>_<id>.json`（体积不超过 2 KB，记录命令、退出码、输出摘要、耗时及会话标识），供后续会话与压缩恢复提取。
3. **微内核化支撑底座（`_harness/` 6 个子模块）**：
   - `catalog.py`：模型目录解析、P0 点名锁定与执行画像。
   - `config.py`：全局常量、确定性退出码表与路径适配。
   - `drivers.py`：四端原生 CLI 参数构造与环境变量隔离。
   - `grounding.py`：零黑名单词法事实核验、文档卫生检查与数值定理守恒。
   - `upstream_audit.py`：上游专属审计：SVG 像素几何检查与版本标签同步核验。
   - `_uguard.py`：轻量化安全原语加载器。

## 对等工兵参数与调用接口

用户显式指定的客户端、模型、推理努力度按最高优先级执行，严禁静默降级。`peer_agent.py` 提供精简标准化的命令行接口：

| 参数 | 默认值 | 作用说明 |
| --- | --- | --- |
| `--target` | 必填 | 目标对等端代号（`agy`、`codex`、`claude`、`dsh`） |
| `--prompt` | 读 stdin | 任务提示词；未提供时从标准输入读取 |
| `--model` | 缺省 | 指定调用的模型标识 |
| `--effort` | 缺省 | 推理努力度挡位（`low`、`medium`、`high`、`xhigh`） |
| `--headless` / `--headed` | `--headless` | 默认无头后台静默执行；可切换有头终端或桌面端 |
| `--skills` / `--no-skills` | `--skills` | 默认携带领域技能上下文；`--no-skills` 关闭技能注入 |
| `--readonly` / `--writable` | `--readonly` | 默认只读沙箱权限；`--writable` 允许工作区写权限 |
| `--resume` | 缺省 | 恢复既有会话上下文 ID |
| `--cwd` | 当前目录 | 指定执行的工作区路径 |
| `--timeout` | `0` | 硬超时秒数（默认 `0`：无死超时，等待自然结束） |
| `--dry-run` | 关闭 | 仅装配打印命令行参数，不拉起子进程 |

各端原生 CLI 参数映射契约：
- **Antigravity (`agy`)**：基础命令为 `-p --input-format stream-json --output-format stream-json --print-timeout 0s`。`--no-skills` 映射为 `--disable-slash-commands`。`--readonly` 映射为 `--mode plan --sandbox`，`--writable` 映射为 `--mode accept-edits`。
- **Codex (`codex`)**：基础命令为 `codex exec --json -s <read-only|workspace-write> -c approval_policy="never" --skip-git-repo-check -C <cwd>`。`--no-skills` 覆盖内存配置。支持 `--resume <id>` 与 `--ephemeral`。
- **Claude Code (`claude`)**：基础命令为 `claude -p --output-format stream-json --verbose`，保留官方凭据且严禁 `--bare`。`--no-skills` 映射为 `--disable-slash-commands`。`--readonly` 映射为 `--permission-mode dontAsk --tools Read,Grep,Glob`，`--writable` 映射为 `--permission-mode acceptEdits`。
- **DeepSeek Harness (`dsh`)**：基础命令为 `dsh --profile headless --json --permission-mode <read-only|workspace-write> --approval-policy never`，保留真实认证与原生文件沙箱。

## 常用命令示例

```powershell
# 1. 跨端通用防伪门禁（算例覆盖矩阵、分域事实与论文改稿数值定理守恒、远端 CI 全绿发版核验）
$SCRIPTS = "$HOME\.gemini\config\plugins\user-guard\skills\cae-harness\scripts"
python -B -X utf8 "$SCRIPTS\coverage_gate.py" lock-spec --spec coverage_spec.json --output .cae/coverage.lock.json
python -B -X utf8 "$SCRIPTS\coverage_gate.py" check --target . --spec coverage_spec.json --lock-file .cae/coverage.lock.json --require-lock
python -B -X utf8 "$SCRIPTS\cae_harness.py" check-grounding --target . --strict --doc-hygiene --mode auto
python -B -X utf8 "$SCRIPTS\cae_harness.py" check-grounding --target paper.tex --diff-ref HEAD --strict --doc-hygiene
python -B -X utf8 "$SCRIPTS\release_gate.py" check --repo . --tag V<X.Y.Z> --remote origin --branch main

# 2. 对称无头工兵互调（只读审查与跨端协作）
python -B -X utf8 "$SCRIPTS\peer_agent.py" --target codex --readonly --prompt "审查数值离散格式守恒性"
python -B -X utf8 "$SCRIPTS\peer_agent.py" --target claude --readonly --model claude-3-7-sonnet --effort high --prompt "核验边界条件相容性"
python -B -X utf8 "$SCRIPTS\peer_agent.py" --target dsh --readonly --prompt "推导局部熵产不等式"

# 3. 门禁汇总命令与工兵转发
python -B -X utf8 "$SCRIPTS\cae_harness.py" coverage-gate check --target .
python -B -X utf8 "$SCRIPTS\cae_harness.py" release-gate check --tag V<X.Y.Z>
python -B -X utf8 "$SCRIPTS\cae_harness.py" peer-agent --target codex --readonly --prompt "检查代码规范"
```

## 验收底线与防伪要求

只读审查前后以文件快照硬核验零改动；主会话采纳任何子代理或跨端结论前须亲自打开原文件核对精确行号（R6）；验收严禁放宽容差、守恒或收敛阶判据，严禁将超时或未提交变更谎报为通过。
