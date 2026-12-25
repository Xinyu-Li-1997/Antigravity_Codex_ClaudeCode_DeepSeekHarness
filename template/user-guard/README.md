# Antigravity 工程配置插件

本插件由上游仓库的安装器生成。版本见 [plugin.json](plugin.json)。可在上游[环境准备与安装说明](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/blob/main/README.md#一环境准备与安装)查阅环境要求和安装步骤。

## 文件和用途

| 相对路径 | 用途 |
| --- | --- |
| `rules/AGENTS.md` | 共用工程规则，区段外可保留个人补充 |
| `agents/` | 4 张本端只读与净室盲审代理卡片（`readonly-auditor`、`readonly-collaborator`、`readonly-reader`、`readonly-clean`） |
| `hooks.json`、`hooks/` | 会话恢复、未完成回复检查和可选的历史归档触发 |
| `skills/self-check/` | 手动触发的本端配置与维护规程自检技能 |
| `skills/cae-interop/` | 五客户端选型卡、客户端探测、跨端调用和回执 |
| `skills/cae-history/` | 五客户端私人历史归档、本地检索和时间窗口盘点 |
| `skills/cae-writing/` | 完整安装提供的科研写作和技术文档规范 |
| `skills/cae-numerical/` | 完整安装提供的数值算子核查、定量验收判据与计算环境隔离规范 |
| `skills/cae-axioms/` | 完整安装提供的受控词表、案例、推导图及 Lean 证明核验 |

精简模式（`--runtime-only`）跳过 `cae-writing`、`cae-numerical` 与 `cae-axioms` 三项科研域技能。每项技能的入口为所在目录中的 `SKILL.md`。个人设置放在 `skills/cae-interop/fleet_profile.local.json`，个人案例放在 `skills/cae-axioms/cases/cases.local.jsonl`。这些文件不应进入公开仓库。

[课题使用指南](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/blob/main/docs/workflow-guide.md) · [升级、卸载和备份](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/blob/main/docs/architecture-and-hooks.md)
