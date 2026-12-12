# user-guard 共用配置模板与插件目录索引

本目录既是 Antigravity 直接加载的原生插件包，也是四个客户端（Antigravity、Codex、Claude Code、DeepSeek Harness）共用工程规则、底层安全基础库、单入口生命周期钩子、子代理卡片模板与纯标准库静态校验脚本的唯一上游源。

仓库根目录的 [install.py](../../install.py) 按各客户端目录结构裁剪并同步上述配置，同时支持通过 `--uninstall` 按受管围栏精确卸载（上游维护专用的 `fleet-evolve` 技能仅留本仓库使用，不下发至普通客户端目录；本机私有配置文件 `fleet_profile.local.json` 在安装、升级与卸载过程中均自动保留）。日常业务课题直接使用已安装至用户主目录的配置，无需向业务仓库复制本模板目录。当前插件版本以 [plugin.json](plugin.json) 为唯一真源，演进记录见 [更新日志](../../CHANGELOG.md)。

## 目录职责划分

| 路径 | 职责说明 |
| --- | --- |
| [plugin.json](plugin.json)、[hooks.json](hooks.json)、[assets/logo.svg](assets/logo.svg) | 插件元数据清单、Antigravity 四类生命周期事件的单入口钩子配置与插件图标 |
| [rules/AGENTS.md](rules/AGENTS.md) | 四客户端共用的全局工程规则模板 `R0–R11`（以 `<!-- user-guard:managed:start/end -->` 界定受管区段并含 `@client` 条件裁剪标记），同步与卸载时保留围栏前后的用户自定义规则 |
| [agents/](agents/) | Antigravity 子代理卡片模板（与 [agents_spec.json](../_shared/agents_spec.json) 同源）：含三张 `readonly-*` 只读审查代理与三张指向其余客户端的 `peer-*` 跨端协助卡片 |
| [hooks/](hooks/) | 三客户端单入口调度脚本 `uguard_hook.py`（服务 Antigravity、Codex 与 Claude Code；DSH 当前为 `no_lifecycle_hooks`）、四份事件处理脚本、`user_words.py` 及底层共享库 `_lib/`（含基础安全模块 `uguard_core.py`、轨迹读取 `transcript_adapter.py`、云盘摘要导出 `sync_mirror.py` 等） |
| [skills/cae-harness/](skills/cae-harness/) | 静态校验、跨客户端调用与云盘导出技能：提供跨四端与 CI 通用的 `coverage_gate.py`、`release_gate.py`、`check-grounding`、`discover-models`、`sync-mirror` 及跨端调用脚本 `peer_agent.py`、独立复演证据采集脚本 `packet_review.py`，配公共参数文件 [fleet_profile.json](skills/cae-harness/fleet_profile.json) |
| [skills/cae-writing/](skills/cae-writing/) | 按需加载的学术与工程技术写作技能：提供“结构提纲 → 前提与数据事实单 → 独立上下文成稿”三阶段流程、双侧语体基准（[prose-baseline.md](skills/cae-writing/references/prose-baseline.md)）与六类学术及软件技术文体参考（不注册常驻钩子） |
| [skills/cae-axioms/](skills/cae-axioms/) | 冻结保护的形式化公理核验技能：按 `0 -> 1 -> (2M | 2E) -> 3` 单向分册提供带类型相继式核验、有限模型独立求值、纯核 Lean 4 签名与证明校验（由 `KernelAudit.lean` 驱动），以及兼容双档状态机与 `packet_replay` 复演检查（不注册常驻钩子） |
| [skills/fleet-evolve/](skills/fleet-evolve/) | 上游仓库手动全量巡检的[操作规程](skills/fleet-evolve/SKILL.md)，涵盖四家客户端载体与发行通道、配置提案、重启复核和发布预检。扫描入口为 `install.py --full-scan`，仅随仓库源码提供 |

共享代理规格位于 [template/_shared](../_shared/)，Codex 与 Claude Code 的宿主适配模板分别位于 [template/codex](../codex/) 与 [template/claude](../claude/)。安装脚本在同步时自动将 `hooks/_lib/uguard_core.py` 分发至三端 `hooks/_lib/` 及四端 `skills/cae-axioms/scripts/_axiom_lib/uguard_core.py`。

## 本地静态校验命令

在仓库根目录执行以下命令（首条命令需本机已安装 `agy` CLI；Python 命令在 Windows 下使用 `python -B -X utf8`，在 WSL2 与 Linux 下改用 `python3 -B -X utf8`）：

```powershell
agy plugin validate --strict template/user-guard
python -B -X utf8 template/user-guard/skills/cae-harness/scripts/cae_harness.py check-grounding --target . --strict --doc-hygiene
python -B -X utf8 install.py --dry-run --yes
```

`--dry-run` 仅输出拟写入的目标路径而不修改磁盘；正式同步至宿主机全局目录前须先经用户确认。

## 延伸阅读

- 安装与基本使用说明：[仓库首页说明](../../README.md)
- 四客户端命令对照与完整课题示例：[科学计算与工程研发使用指南](../../docs/workflow-guide.md)
- 五层单向依赖结构、单入口钩子与精确卸载：[架构设计、生命周期钩子与运维参考](../../docs/architecture-and-hooks.md)
- 静态校验脚本与跨端调用参数约定：[cae-harness 技能说明](skills/cae-harness/SKILL.md)
- 学术及技术写作与形式化公理核验：[cae-writing 写作规范](skills/cae-writing/SKILL.md) · [cae-axioms 公理核验说明](skills/cae-axioms/SKILL.md)
