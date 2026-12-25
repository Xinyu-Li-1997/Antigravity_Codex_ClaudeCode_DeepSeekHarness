# Antigravity 研发配置、形式化前提核验与计算验证规范插件

本插件由上游配置仓库的安装器生成，当前版本号见 [plugin.json](plugin.json)。环境依赖与安装步骤见上游[环境准备与安装说明](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/blob/main/README.md#一环境准备与安装)。

## 目录结构与功能

| 相对路径 | 用途 |
| --- | --- |
| `rules/AGENTS.md` | 受管研发公共规则，受管区段外可保留个人补充 |
| `agents/` | 4 张本端只读审查与协作子代理卡片（`readonly-auditor`、`readonly-collaborator`、`readonly-reader`、`readonly-clean`） |
| `hooks.json`、`hooks/` | 非阻塞会话恢复、未完成回复检查与可选的会话历史即时采集 |
| `skills/cae-interop/` | 五客户端可用模型目录核对、离线选型卡、输入分片体积预检、跨端调用与回执引用行号校验 |
| `skills/cae-history/` | 五客户端会话脱敏归档、SQLite FTS5 本机全文检索与时间窗分页查询 |
| `skills/cae-axioms/` | 完整模式提供的基于 Lean 4.36.0 `Init` 的零领域词典形式化公理与推导前提核验及课题基准文件检查 |
| `skills/cae-numerical/` | 完整模式提供的零脚本两级构造性计算验证规范（先原问题独立终验、证据定界与全周期资源计量，再按附加结构条件触发专项检验） |
| `skills/cae-writing/` | 完整模式提供的唯一数据批次核定、按证据层级签发结论及技术与学术写作规范 |

精简模式（`--runtime-only`）仅分发 `cae-interop` 与 `cae-history` 两项运行期技能，跳过 `cae-axioms`、`cae-numerical` 与 `cae-writing`。每项技能的入口均为所在目录中的 `SKILL.md`。本机私有模型与运行参数覆盖可写入 `skills/cae-interop/fleet_profile.local.json`，不应提交至公开版本库。

[课题使用指南](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/blob/main/docs/workflow-guide.md) · [架构、钩子与配置恢复说明](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/blob/main/docs/architecture-and-hooks.md)
