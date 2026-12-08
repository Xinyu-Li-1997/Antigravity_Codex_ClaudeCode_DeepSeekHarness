# user-guard 共用模板与插件索引

本目录既是 Antigravity 原生插件，也是四客户端共用规则、底层安全原语、三端单入口薄钩子、只读审查代理、纯标准库 CLI 验证器与课题技能的上游唯一模板源。根目录的 [install.py](../../install.py) 按声明式 `InstallPlan` 为各端裁剪分发模板，并以受管围栏支持 `--uninstall` 精确卸载（上游专属的 `fleet-evolve` 仅留本仓库维护，不向宿主机目录分发，`fleet_profile.local.json` 在安装、升级与卸载全流程自动保留）。业务课题直接使用已同步的用户级配置，无需向业务仓库复制上游模板。插件版本号在 [plugin.json](plugin.json) 唯一维护，演进历史见 [更新日志](../../CHANGELOG.md)。

## 目录归属

| 路径 | 职责 |
| --- | --- |
| [plugin.json](plugin.json)、[hooks.json](hooks.json)、[assets/logo.svg](assets/logo.svg) | 插件元数据清单、Antigravity 覆盖读写检索工具的单入口事件绑定配置与图标 |
| [rules/AGENTS.md](rules/AGENTS.md) | 四客户端共用的精简全局工程规则唯一模板 `R0–R11`（以 `<!-- user-guard:managed:start/end -->` 受管围栏包裹并含 `@client` 条件裁剪块），同步与卸载时无损保留用户前置与后置自定义规则 |
| [agents/](agents/) | Antigravity 只读代理模板（与 [agents_spec.json](../_shared/agents_spec.json) 同源），禁止修改文件或运行测试 |
| [hooks/](hooks/) | 三端单入口调度器 `uguard_hook.py`（服务 Antigravity、Codex、Claude Code；DSH 为 `no_lifecycle_hooks`）、四个精简事件脚本、`user_words.py` 及单向零循环依赖的 `_lib/`（唯一底层原语单源 `uguard_core.py`、`transcript_adapter.py`、`hook_io.py`、`process_guard.py`、`fs_safety.py`、`shell_lex.py`、`adaptive_policy.py`） |
| [skills/cae-harness/](skills/cae-harness/) | 两层验证与调度技能：第一层提供跨四端通用的 `coverage_gate.py`、`release_gate.py`、`check-grounding`、`read-plan`、`cross-check`、`reconcile` 与 `cloud_handoff_guard.py`；第二层提供真包化 `_harness/` 跨端无头调度（双围栏副产物分级、三帽超时、草稿补丁抢救与独立 `<run_id>_bill.md` 账单），内置动态配置 [fleet_profile.json](skills/cae-harness/fleet_profile.json)（含 `epoch_primary_client`，叠加不进 Git 的同级 `fleet_profile.local.json`） |
| [skills/cae-writing/](skills/cae-writing/) | 按需加载的三工件隔离学术写作与改稿技能：围绕“科学立意漏斗提纲 → 完整前提事实卡 → 干净上下文整篇执笔”提供六体裁正向结构参考与净室盲读流程（零常驻钩子） |
| [skills/cae-axioms/](skills/cae-axioms/) | 冻结保护的核心公理审查技能：按 `0 -> 1 -> (2M | 2E) -> 3` 单向分册提供带类型相继式核验、有限模型独立求值、Lean 4 骨架及相继式签名校验，并由 `KernelAudit.lean` 执行内核审计，以及兼容双档状态机与净室 `packet_replay`（零常驻钩子） |
| [skills/fleet-evolve/](skills/fleet-evolve/) | 仅留上游配置仓库使用的工具链评估、四端协议探针消费、提案审批、两阶段发版门禁与双平台同步规程（不向宿主目录分发） |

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
- 两层解耦底座、底层原语、精简薄钩子、受管围栏安装与精确卸载：[架构设计与钩子说明](../../docs/architecture-and-hooks.md)
- 完整脚本参数、门禁契约与确认单字段约定：[cae-harness 技能规程](skills/cae-harness/SKILL.md)
- 按需学术写作与公理审查技能：[cae-writing 写作规范](skills/cae-writing/SKILL.md) · [cae-axioms 公理审查与相继式核验](skills/cae-axioms/SKILL.md)
