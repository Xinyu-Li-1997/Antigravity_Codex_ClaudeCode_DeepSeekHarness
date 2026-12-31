# 多客户端工程配置仓库维护说明

五端运行期与核验脚本仅用 Python 3.14+ 标准库，配套 Lean 4.36.0 `Init`。规范见[仓库总纲](CHARTER.md)，钩子与恢复见[架构参考](docs/architecture-and-hooks.md#配置合并备份和恢复)。

## 分层结构与单向依赖

| 层级 | 目录与职责 | 单向依赖 |
| --- | --- | --- |
| **L0** | `runtime/l0_core/core.py`：路径安全、原子写入、文件锁、只读 SQLite 快照、`VERSION` 读取 | 仅标准库 |
| **L1** | `runtime/l1_continuity/`：原话记录、基准与压缩恢复。Antigravity 3 事件，Codex 与 Claude 增设 `PostToolUse`。无 `PreToolUse` | 仅 L0 |
| **历史** | `runtime/history/`：定时采集、脱敏归档、FTS5、可选云盘。`since --after <起始时间> --cwd <目录> --cursor <游标>`，首页省略游标 | 仅 L0 |
| **L2** | `runtime/l2_interop/`：模型与行段预算、调度、仓外回执及行号核对 | 仅 L0 |
| **核验与规范** | `runtime/axioms/`、`template/skills/{cae-axioms,cae-numerical,cae-writing}/`：形式前提核验（23 组夹具）、计算验证与写作规范 | 仅 L0，与运行期禁止互导 |
| **L3** | `runtime/l3_meta/`、`install.py`：20 组合渲染、按哈希清理旧文件、五端部署与总纲核验 | L0–L2 与 `history`，经子进程或打包接入技能 |

## 五客户端分发速查

完整模式安装 `cae-interop`、`cae-history`、`cae-axioms`、`cae-numerical`、`cae-writing`，`--runtime-only` 仅装前 2 项。全局规则 `<= 2,560` B，本文件 `<= 3,584` B，无 `commands/*.md`。除 `CHANGELOG.md` 外，受管源码单文件 `<= 120 KiB`。

| 客户端 | 目标目录 | 分发载体 |
| --- | --- | --- |
| `antigravity` | `~/.gemini/config/plugins/user-guard` | `plugin.json`、`rules/AGENTS.md`、4 张 `agents/*.md`、相对 `hooks.json` 与 5 技能 |
| `codex` | `~/.codex` | 受管 `AGENTS.md`、4 张 `agents/*.toml`、`hooks.json`、`config.toml` 补齐与 5 技能 |
| `claude` | `~/.claude` | 受管 `CLAUDE.md`、4 张 `agents/*.md`、`settings.json` 钩子与 5 技能 |
| `dsh` | `~/.dsh` | 受管 `AGENTS.md` 与 5 技能（原生压缩与子代理，无外部钩子或卡片） |
| `opencode` | `~/.config/opencode` | 受管 `AGENTS.md`、`opencode.json` 与归属清单、4 张只读卡（`grep: deny`）与 5 技能 |

## 本地验收命令

```powershell
python3.14 -B -X utf8 install.py --verify-charter
python3.14 -B -X utf8 install.py --export-panorama --check
python3.14 -B -X utf8 runtime/axioms/cae_axioms.py verify
python3.14 -B -X utf8 runtime/axioms/cae_axioms.py audit-lean --run-lean
python3.14 -B -X utf8 runtime/axioms/cae_axioms.py export-panorama --check
python3.14 -B -X utf8 runtime/l2_interop/slice_budget.py --self-test
python3.14 -B -X utf8 runtime/l2_interop/r6_verify.py --self-test
python3.14 -B -X utf8 tests/check_test_equivalence.py --self-test
python3.14 -B -X utf8 -m unittest discover -s tests -v
.\install.ps1 --full-scan
.\install.ps1 --audit-upgrade
.\install.ps1 --app all --dry-run --yes
```

## 封版前四阶按需审校规程

封版前按[维护者自检清单](docs/author-inquiry-checklist.md)执行“总纲核验 → 单测与内核重放 → 架构审查 → 语体终校与双侧验收”（形式化见[核验说明](docs/axiom-machine-guide.md)）。写宿主机全局目录、改 `fleet_profile.json`、改定时任务、`git push` 或建标签须先获批；版本以顶层 `VERSION` 为唯一基准，与 `plugin.json`、`CHANGELOG.md`、`CITATION.cff` 一致。
