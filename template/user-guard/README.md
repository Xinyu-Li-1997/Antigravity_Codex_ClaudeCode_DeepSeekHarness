# user-guard 共用配置插件目录

本目录由上游仓库 `Antigravity_Codex_ClaudeCode_DeepSeekHarness` 的 `install.py`（Python 3.14+ 纯标准库）生成并原子分发。插件版本以 [plugin.json](plugin.json) 为唯一基准；本机私有模型配置文件存放在各端 `skills/cae-interop/fleet_profile.local.json`，不提交到 Git。

## 安装内容概览

| 目录或文件 | 职责说明 |
| --- | --- |
| `plugin.json` 与 `assets/logo.svg` | Antigravity 原生插件清单与图标 |
| `rules/AGENTS.md` | 四端共用工程规则，由安装器按客户端条件渲染，保留受管区段外的自定义正文 |
| `agents/` | 由 `template/_shared/agents_spec.json` 动态生成的只读子代理与跨端协作卡片 |
| `hooks/uguard_hook.py` 与 `hooks/_lib/` | 会话连续性钩子（用户原话记录、压缩静默恢复、阶段边界收尾核对、未完成回复与漏发提问卡单次续接，以及可选历史归档触发），不注册 `PreToolUse` |
| `skills/cae-interop/` | 四端探测、纯只读 CC Switch 识别、零上下文离线 HTML 选型卡（`--card`）与跨端执行 |
| `skills/cae-history/` | 独立轻量私人历史归档、虚拟挂载盘安全覆写、离线只读诊断、本机 FTS5 检索、只读 `since` 增量盘点与定时补扫（使用 Python 3.14 内置 `compression.zstd`） |
| `skills/cae-writing/` | 科学计算与工程软件三阶段写作规范及体裁参考手册 |
| `skills/cae-axioms/` | 带类型相继式推导图与声明式有限反模型核验（`check-ir`、`export-packet`）、受控术语词表、五元八分册案例库（`cases/cases.jsonl`）、四层形式规格手册、文稿前提与课题活档案审计及 Lean 4.36.0 内核重放技能 |

## 说明

- 升级与卸载均保留受管区段外的用户自定义规则、`fleet_profile.local.json` 及 `*.local.*` 本地扩充案例文件；升级时按已知旧清单备份并清理旧版 `skills/cae-harness/`、`skills/fleet-evolve/` 与 `skills/cae-axioms/` 遗留文件。
- 详细安装、跨端协作与私人历史库接入方式见上游仓库 [README.md](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/blob/main/README.md) 与 `docs/` 目录。
