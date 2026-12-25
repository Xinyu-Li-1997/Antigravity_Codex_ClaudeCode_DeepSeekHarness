# 多客户端工程配置仓库维护说明

本仓维护五端配置（Antigravity、Codex、Claude Code、DeepSeek Harness、OpenCode），运行期与形式核验仅依赖 **Python 3.14+ 纯标准库**，配套 **Lean 4.36.0** `Init`。规范见[仓库总纲](CHARTER.md)，钩子与恢复见[架构参考](docs/architecture-and-hooks.md#配置合并备份和恢复)。

## 分层结构与单向依赖

| 层级 | 目录与职责 | 单向依赖 |
| --- | --- | --- |
| **L0** | `runtime/l0_core/core.py`：路径安全、原子写入、文件锁、只读 SQLite 快照、`VERSION` 读取 | 仅标准库 |
| **L1** | `runtime/l1_continuity/`：非阻塞钩子、原话记录、基准加载与压缩恢复（无 `PreToolUse`） | 仅 L0 |
| **历史** | `runtime/history/`（`cae-history`）：本机归档、FTS5、可选云盘、`since --cursor` 与定时采集 | 仅 L0 |
| **L2** | `runtime/l2_interop/`（`cae-interop`）：可用模型核对、选型卡、分片体积上限与引用行号核验 | 仅 L0 |
| **核验与规范** | `runtime/axioms/`、`template/skills/{cae-axioms,cae-numerical,cae-writing}/`：形式前提核验（Lean 4.36.0）、计算验证与写作规范 | 仅 L0，与运行期零互导 |
| **L3** | `runtime/l3_meta/`、`install.py`：20 组合渲染、按哈希清理旧件、五端部署与总纲核验 | L0–L2 与 `history`，子进程或打包对接核验与规范技能 |

## 五客户端分发速查

完整模式分发 5 项技能（`cae-interop`、`cae-history`、`cae-axioms`、`cae-numerical`、`cae-writing`），`--runtime-only` 仅装前 2 项；渲染全局规则 `<= 2,560` B，本文件 `<= 3,584` B，无自定义命令。

| 客户端 | 目标目录 | 分发载体 |
| --- | --- | --- |
| `antigravity` | `~/.gemini/config/plugins/user-guard` | `plugin.json`、`rules/AGENTS.md`、4 张 `agents/*.md`、相对 `hooks.json` 与 5 技能 |
| `codex` | `~/.codex` | 受管 `AGENTS.md`、4 张 `agents/*.toml`、`hooks.json`、`config.toml` 补齐与 5 技能 |
| `claude` | `~/.claude` | 受管 `CLAUDE.md`、4 张 `agents/*.md`、`settings.json` 钩子与 5 技能 |
| `dsh` | `~/.dsh` | 受管 `AGENTS.md` 与 5 技能（原生压缩与子代理，无外部钩子或卡片） |
| `opencode` | `~/.config/opencode` | 受管 `AGENTS.md`、`opencode.json` 与归属清单、4 张 `permission` 卡片与 5 技能 |

## 本地验收命令

```powershell
python3.14 -B -X utf8 install.py --verify-charter
python3.14 -B -X utf8 install.py --export-panorama --check
python3.14 -B -X utf8 runtime/axioms/cae_axioms.py verify
python3.14 -B -X utf8 runtime/axioms/cae_axioms.py audit-lean --run-lean
python3.14 -B -X utf8 runtime/l2_interop/slice_budget.py --self-test
python3.14 -B -X utf8 runtime/l2_interop/r6_verify.py --self-test
python3.14 -B -X utf8 -m unittest discover -s tests -v
.\install.ps1 --full-scan
.\install.ps1 --audit-upgrade
.\install.ps1 --app all --dry-run --yes
```

## 封版前四阶按需审校规程

封版前按[维护者自检清单](docs/author-inquiry-checklist.md)执行“总纲核验 → 单测与内核重放 → 架构审查 → 语体终校与双侧验收”（形式化见[核验说明](docs/axiom-machine-guide.md)）。写宿主机全局目录、改 `fleet_profile.json`、改定时任务、`git push` 或建标签须先获批；版本以顶层 `VERSION` 为唯一基准，与 `plugin.json`、`CHANGELOG.md`、`CITATION.cff` 一致。
