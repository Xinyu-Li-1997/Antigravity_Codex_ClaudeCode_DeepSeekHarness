# user-guard 共用模板与插件索引

本目录既是 Antigravity 原生插件，也是四客户端共用规则、底层安全原语、三端单入口生命周期钩子、只读代理与课题技能的上游模板源。根目录的 [install.py](../../install.py) 按声明式 `InstallPlan` 为各端裁剪分发模板并支持 `--uninstall` 精确卸载（上游专属的 `fleet-evolve` 仅留本仓库维护，不向宿主机目录分发）；课题研发直接使用已同步的用户级配置，无需向业务仓库复制文件。插件版本号在 [plugin.json](plugin.json) 唯一维护，演进历史见 [更新日志](../../CHANGELOG.md)。

## 目录归属

| 路径 | 职责 |
| --- | --- |
| [plugin.json](plugin.json)、[hooks.json](hooks.json)、[assets/logo.svg](assets/logo.svg) | 插件元数据清单、Antigravity 窄匹配单入口事件绑定配置与图标 |
| [rules/AGENTS.md](rules/AGENTS.md) | 四客户端共用的全局工程规则唯一模板 `R0–R11`（含 `@client` 条件裁剪块），安装时保留用户自定义尾段与章内自建条目 |
| [agents/](agents/) | Antigravity 只读代理模板（与 [agents_spec.json](../_shared/agents_spec.json) 同源），禁止修改文件或运行测试 |
| [hooks/](hooks/) | 三端单入口调度器 `uguard_hook.py`（服务 Antigravity、Codex、Claude Code；DSH 为 `no_lifecycle_hooks`）、四个事件脚本、`user_words.py` 及单向零循环依赖的 `_lib/`（唯一底层原语单源 `uguard_core.py`、`transcript_adapter.py`、`hook_io.py`、`process_guard.py`、`fs_safety.py`、`shell_lex.py`、`adaptive_policy.py`） |
| [skills/cae-harness/](skills/cae-harness/) | 真 Python 包化的跨端无头调度、旁路可观测性、离线核验及 `cloud_handoff_guard.py` 交接预检技能（零 `exec()`，`_harness/` 各功能子模块含隔离工作树与跨工作区 `--ref-files` 暂存），内置动态配置 [fleet_profile.json](skills/cae-harness/fleet_profile.json)（叠加不进 Git 且同步保留的同级 `fleet_profile.local.json`） |
| [skills/cae-writing/](skills/cae-writing/) | 按需加载的学术写作与改稿技能，按体裁提供论文、专著、报告与审稿回复指南（零常驻钩子） |
| [skills/cae-axioms/](skills/cae-axioms/) | 仅在点名时加载的公理审查技能：按单向公理分册提供带类型相继式核验、有限模型独立求值与项目 Lean 证明绑定，并保留双档状态机、ROM、组合账本、纯核 Lean 4 校验与净室 `packet_replay`（零常驻钩子） |
| [skills/fleet-evolve/](skills/fleet-evolve/) | 仅留上游配置仓库使用的工具链评估、四端协议探针消费、提案审批与双平台同步规程（不向宿主目录分发） |

共享代理规格位于 [template/_shared](../_shared/)，Codex 与 Claude Code 的宿主适配模板分别位于 [template/codex](../codex/) 与 [template/claude](../claude/)，云端 Gemini 五项技能同源覆盖层位于 [template/cloud-gemini](../cloud-gemini/)。安装器在镜像同步时一并将 `hooks/_lib/uguard_core.py` 分发至三端 `hooks/_lib/`、四端 `skills/cae-harness/scripts/_harness/uguard_core.py`、四端 `skills/cae-axioms/scripts/_axiom_lib/uguard_core.py` 及启用本地路由时的 `~/.claude/router/uguard_core.py`。

## 本地静态校验

在仓库根目录执行以下命令。首条命令需本机已安装 `agy` CLI；Python 命令在 Windows 下使用 `python -B -X utf8`，在 WSL2 与 Linux 下改用 `python3 -B -X utf8`：

```powershell
agy plugin validate --strict template/user-guard
python -B -X utf8 template/user-guard/skills/cae-harness/scripts/cae_harness.py check-grounding --target . --strict --doc-hygiene
python -B -X utf8 install.py --dry-run --yes
```

只读预览仅列出拟写入的目标路径；正式写入宿主机全局配置目录前须先经用户确认。

## 延伸阅读

- 安装与入门总览：[仓库总说明](../../README.md)
- 本机协作流程与云端接力流程：[日常工作流指南](../../docs/workflow-guide.md) · [云端 Gemini 接力指南](../../docs/cloud-gemini-relay.md)
- 底层原语、真包架构、单入口钩子、安装计划与精确卸载：[架构设计与钩子说明](../../docs/architecture-and-hooks.md)
- 完整脚本参数与确认单字段约定：[cae-harness 技能规程](skills/cae-harness/SKILL.md)
- 按需学术写作与公理审查技能：[cae-writing 写作规范](skills/cae-writing/SKILL.md) · [cae-axioms 公理审查与相继式核验](skills/cae-axioms/SKILL.md)
