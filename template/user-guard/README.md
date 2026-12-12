# user-guard 共用配置模板与插件目录索引

`template/user-guard/` 保存四个客户端共用的工程规则、技能和钩子实现。Antigravity 按原生插件目录加载安装副本。Codex、Claude Code 和 DeepSeek Harness（DSH）则从各自的用户目录读取安装器分发的文件。课题仓库只保存本课题的代码、数据和基准声明，无须复制本目录。

本页用于从安装内容查找对应的上游文件。插件版本以 [plugin.json](plugin.json) 为准。维护公共配置时，在[上游仓库](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness)修改模板并重新分发。个人设置写入本端 `skills/cae-harness/fleet_profile.local.json`，不提交到公共仓库。

## 目录职责划分

| 维护对象 | 模板文件及用途 |
| --- | --- |
| 插件声明 | [plugin.json](plugin.json) 声明插件身份和版本，[hooks.json](hooks.json) 注册 Antigravity 的生命周期事件，[assets/logo.svg](assets/logo.svg) 为插件图标 |
| 工程规则 | [rules/AGENTS.md](rules/AGENTS.md) 是四端共用规则的来源。安装器按 `@client` 条件生成适用内容，合并用户规则时保留受管区段外的正文 |
| 代理定义 | [agents/](agents/) 保存 Antigravity 的只读代理与跨端协作卡片。Codex 和 Claude Code 的定义位于上游各自的模板目录。DSH 使用原生子代理 |
| 会话和工具检查 | [hooks/uguard_hook.py](hooks/uguard_hook.py) 是三个注册钩子的客户端共用的事件入口。会话加载、交接提醒、工具权限与答复检查由同目录的处理程序分别执行 |
| 共用模块 | [hooks/_lib/](hooks/_lib/) 包含路径与进程保护、会话记录解析、运行参数解析及云盘导出实现。不同模块按实际用途分层 |
| 课题工具 | [cae-harness](skills/cae-harness/SKILL.md) 提供算例与文稿校验、模型发现、跨端调用、独立复演、交接资料导出和发布检查。[fleet_profile.json](skills/cae-harness/fleet_profile.json) 记录公共配置 |
| 学术与技术写作 | [cae-writing](skills/cae-writing/SKILL.md) 按提纲、前提与图表事实、独立成稿组织写作。[语体参考](skills/cae-writing/references/prose-baseline.md) 适用于技术文档和框图 |
| 形式化核验 | [cae-axioms](skills/cae-axioms/SKILL.md) 包含 [数学分册](skills/cae-axioms/references/)、[Lean 签名与审计程序](skills/cae-axioms/lean/)、[相继式核验入口](skills/cae-axioms/scripts/axiom_kernel.py)和[案卷状态机](skills/cae-axioms/scripts/axiom_gate.py) |

## 模板与安装副本

`install.py` 根据所选客户端确定分发内容。上游的 `template/_shared/agents_spec.json` 统一维护代理职责。`template/codex/` 和 `template/claude/` 提供相应的注册模板及代理定义。每个使用卡片的客户端只分发指向其他端的跨端卡片。

独立安装技能时，安装器按需将 [uguard_core.py](hooks/_lib/uguard_core.py) 放入随技能分发的库目录，并为 `cae-harness` 提供同源的 [sync_mirror.py](hooks/_lib/sync_mirror.py)。因此，DSH 单端安装也可以手动导出交接资料，无须在其他客户端目录查找钩子。

安装后的插件根目录和每项课题技能的根目录均随附 `LICENSE` 与 `NOTICE`，原文来自同一版本的配置仓库。若要重新分发，请另行核对[许可范围与第三方归属](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/blob/main/LEGAL.md)，勿直接打包包含个人资料的客户端目录。

上游的 `skills/fleet-evolve/` 保存手动巡检及配置维护工具。普通客户端不安装这项技能。插件副本中只有三项课题技能属于正常情况。运行状态、日志、私有覆盖和备份也不属于公共模板的分发内容。

## 本地静态校验命令

以下命令从含 `install.py` 的上游仓库根目录运行。第一条命令需要已安装的 `agy`。Windows 使用 `python -B -X utf8`，WSL 和 Linux 使用 `python3 -B -X utf8`。

```powershell
agy plugin validate --strict template/user-guard
python -B -X utf8 template/user-guard/skills/cae-harness/scripts/cae_harness.py check-grounding --target . --strict --doc-hygiene
python -B -X utf8 install.py --dry-run --yes
```

依次核对插件声明、文档依据和拟写入的目标。预演不写入客户端配置。正式同步前须确认目录归属和写入授权。同步后用 `install.py --audit-upgrade` 检查本端副本，再通过客户端检查实际注册和权限。

## 延伸阅读

在上游仓库的[使用指南](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/blob/main/docs/workflow-guide.md)查阅课题示例，在[架构与运维参考](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/blob/main/docs/architecture-and-hooks.md)查阅五层依赖、参数、升级及回退方法。全面更新按[维护规程](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/blob/main/template/user-guard/skills/fleet-evolve/SKILL.md)执行。在线文档对应主干，核查历史安装时应选择与安装副本相同的标签。
