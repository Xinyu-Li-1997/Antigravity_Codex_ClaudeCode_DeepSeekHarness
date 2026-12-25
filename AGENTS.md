# 多客户端工程配置仓库维护说明

本仓维护五客户端工程与科学计算配置（Antigravity、Codex、Claude Code、DeepSeek Harness、OpenCode），运行期仅依赖 **Python 3.14+ 纯标准库**，公理核验配套固定版本 **Lean 4.36.0** `Init`。八项规范见[仓库总纲](CHARTER.md)，钩子与合并恢复见[架构与运维参考](docs/architecture-and-hooks.md#配置合并备份和恢复)。

## 单仓双域与单向依赖

| 层级 | 目录与职责 | 单向依赖 |
| --- | --- | --- |
| **L0** | `runtime/l0_core/core.py`：路径安全、原子写入、文件锁、只读 SQLite 快照 | 仅标准库 |
| **L1** | `runtime/l1_continuity/`：原话记录、压缩恢复、未完续接与历史触发（无 `PreToolUse`） | 仅 L0 |
| **历史** | `runtime/history/`（`cae-history`）：五端归档、FTS5 检索、`since` 盘点与定时补扫 | 仅 L0 |
| **L2** | `runtime/l2_interop/`（`cae-interop`）：五端探测、选型卡（`<200` B）、无头调度与回执 | 仅 L0 |
| **科研域** | `runtime/axioms/`、`template/skills/{cae-axioms,cae-numerical,cae-writing}/`：三维公理图、相继式演算、Lean 4.36.0 重放、数值判据与写作规范 | 仅 L0，与运行域零交叉导入 |
| **L3** | `runtime/l3_meta/`、`install.py`：20 组合渲染、五端部署、全量核查与总纲核验 | L0–L2，子进程或打包对接 `axioms` |

## 五客户端分发速查

完整模式分发 5 项按需技能（`cae-interop`、`cae-history`、`cae-writing`、`cae-numerical`、`cae-axioms`），`--runtime-only` 仅分发前 2 项并自动回收后 3 项；渲染全局规则 `<= 2,560` B，本文件 `<= 3,584` B。

| 客户端 | 目标目录 | 分发载体 |
| --- | --- | --- |
| `antigravity` | `~/.gemini/config/plugins/user-guard` | `plugin.json`、`rules/AGENTS.md`、4 张 `agents/*.md`、相对路径 `hooks.json`、5 技能与手动 `self-check` |
| `codex` | `~/.codex` | 受管 `AGENTS.md`、4 张 `agents/*.toml`、`hooks.json`、`config.toml` 补齐与 5 技能 |
| `claude` | `~/.claude` | 受管 `CLAUDE.md`、4 张 `agents/*.md`、5 份 `commands/*.md`、`settings.json` 钩子与 5 技能 |
| `dsh` | `~/.dsh` | 受管 `AGENTS.md` 与 5 技能（原生压缩与内置子代理，无外部钩子或卡片） |
| `opencode` | `~/.config/opencode` | 受管 `AGENTS.md`、`opencode.json` 补齐与归属清单、4 张全拒 `agents/*.md`、5 份 `commands/*.md` 与 5 技能 |

## 本地验收命令

```powershell
python3.14 -B -X utf8 install.py --verify-charter
python3.14 -B -X utf8 install.py --export-panorama --check
python3.14 -B -X utf8 runtime/axioms/cae_axioms.py verify
python3.14 -B -X utf8 runtime/axioms/cae_axioms.py audit-lean --run-lean
python3.14 -B -X utf8 -m unittest discover -s tests -v
.\install.ps1 --full-scan
.\install.ps1 --audit-upgrade
.\install.ps1 --app all --dry-run --yes
```

## 封版前四阶按需审校规程

重构或封版前对照[维护者元思维自检清单](docs/author-inquiry-checklist.md)执行“总纲静态核验 → 单测与内核重放 → 架构前提与单源审查 → 语体终校与双侧实机验收”（公理维护见[公理机器使用说明](docs/axiom-machine-guide.md)）。写宿主机全局目录、改 `fleet_profile.json`、改定时任务、`git push` 或创建发布标签须先获批；版本以 `template/user-guard/plugin.json` 为唯一基准文件，与 `CHANGELOG.md`、`CITATION.cff` 一致。
