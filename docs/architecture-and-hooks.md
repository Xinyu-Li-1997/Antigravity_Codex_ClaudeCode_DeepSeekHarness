# 架构设计、生命周期钩子与运维参考

本仓库同时维护上游配置和分发到课题环境的工具。`install.py` 与 `template/user-guard/plugin.json` 共同标识 `upstream_config_repo`。普通课题属于 `general_project`，无须保存上游模板或安装维护技能。

![配置分发、校验器与生命周期钩子的协作关系](assets/architecture-overview.svg)

## 一、模块边界

| 层级 | 责任 | 依赖边界 |
| --- | --- | --- |
| L4 | 安装器、`cae_harness.py` 和 `fleet_state.py` 管理分发、命令入口和维护状态 | 可调用下层 |
| L3 | `peer_agent.py` 对接客户端，`packet_review.py` 采集独立复演证据，`ccswitch_admin.py` 管理供应商卡片 | 可使用 L0、L1 和 L2 |
| L2 | `uguard_hook.py` 分派事件，处理工具检查、会话恢复和镜像导出 | 与科研校验器独立，仅使用本层和 L0 |
| L1 | 算例覆盖、发布条件、文稿与公理检查 | 与宿主事件独立，仅使用本层和 L0 |
| L0 | 文件、进程、授权记录和 Git 对象绑定等基础操作 | Python 标准库和同层原语 |

模块间以显式依赖和文件协议交换证据。软件分层约束代码导入方向。数学命题的前提、证明和适用域由[公理核验规范](../template/user-guard/skills/cae-axioms/SKILL.md#三现役状态机与复演兼容)单独规定。

## 二、安装与升级

安装器先检查目录、链接和配置语法，再计算各端镜像差异。全局规则通过受管围栏合并，用户规则保留在围栏外。插件及独立技能以 `.user-guard-owned.json` 记录上次分发的相对路径与文件摘要。预演和正式安装使用相同的计划生成函数。

- 首装使用空目标。已有文件但缺少清单和旧版标识时，安装器拒绝接管。旧版迁移依据插件或技能声明和对应入口识别。替换无法核实的旧文件前，保留其原始字节。
- 升级只清理前次清单中已退役且内容未变化的文件。已修改的同名受管文件先备份至 `.user-guard-backup`，用户新增的同名文件会阻止覆盖。卸载保留私有配置、额外文件及已修改的镜像资产。
- 安装器对每个文件执行原子替换。多文件写入中断后需再次巡检并复查备份。不要把个人材料存放在受管脚本名下。

Antigravity 安装插件。Codex 和 Claude Code 分别合并钩子及规则。DSH 分发规则与课题技能，使用原生文件沙箱，未注册生命周期钩子。独立技能附带同源镜像实现，可在单端环境使用。

## 三、生命周期与授权

![生命周期事件、恢复与交付核验](assets/lifecycle-and-verification.svg)

会话开始时读取课题基准。压缩后恢复用户指令、进展和执行摘要。回执缺少有效退出码时标记为未知。恢复摘要与用户原话分开保存。跨端调用不会自动注入本端的课题基准或历史指令。

工具执行前核对显式读写禁区、网络路径与危险命令。Codex 的发布授权取自可与用户轨迹匹配的当前提交事件，绑定会话、仓库、远端、提交和目标引用。目录授权限于可核实的文件工具目标。授权可撤销，每项操作限用一次。创建标签、推送标签和创建 Release 各自需要生产预检，具体操作见[维护规程](../template/user-guard/skills/fleet-evolve/SKILL.md)。其他客户端的交互或沙箱限制依各自能力生效。

长会话提醒采用 `advisory`，兼容配置 `enforce` 也仅提供高水位提醒。`off` 关闭交接提醒。策略单独存放，更新交接配置不需要重写 Codex 钩子命令。会话结束按需导出当前会话及课题基准，完整交接资料通过[使用指南](workflow-guide.md#五课题交接)中的批量命令导出。

## 四、巡检与状态记录

`--probe-apps`、`--audit-upgrade`、`discover-models` 与跨端执行共用本侧命令行程序的查找规则。优先选已核实的最新正式版。DSH 还接受官方渠道的发布候选版。显式配置的 DSH 执行文件单独处理。桌面程序、另一操作系统的执行文件及仅有配置目录的客户端不能作为本侧 CLI 的运行依据。

`latest_cli_version` 记录核对过的上游版本快照，`tested_cli_version` 对应已完成的协议测试，`cli_version` 来自本机可执行程序，`cache_client_version` 来自模型缓存。多来源版本不一致时，模型发现报告将 `version_conflict` 置为真。巡检通过 `client_updates` 列出本机低于参考版本的客户端。日常调用只读本地信息，不在启动时联网刷新版本表。

`--audit-upgrade` 分开列出已评估、跳过和未实测客户端。`all_aligned` 表示已评估范围内没有建议操作，不能用来证明所有客户端均实际执行过。`sync_codex_model_defaults` 和 `sync_claude_model_defaults` 只表示需要核对模型设置。帮助文本和版本信息仅作为能力线索。

信任槽位数量与命令哈希验证分开记录。`slots_recorded` 表示找到相应条目。`hash_verified` 为假时仍需通过 Codex 原生界面核实信任。历史供应商资料只作提示，巡检不自动清除。

Claude 管理工具随钩子安装到 `hooks` 子目录。Windows 使用下列命令，WSL 与 Linux 使用 `python3 -B -X utf8` 及正斜杠，两侧均保留双引号内的 `$HOME`。

```powershell
python -B -X utf8 "$HOME\.claude\hooks\ccswitch_admin.py" status
python -B -X utf8 "$HOME\.claude\hooks\ccswitch_admin.py" switch-card "<卡片名>" --dry-run
```

上游维护状态按规范相对路径排序，覆盖模板、测试、文档、安装器、工作流与时间戳资料。变更前检查活跃 `AWAITING_MASTER_RELOAD` Pass 2 重启锁及损坏状态文件。重启后的核对以原始提交与内容摘要为依据。结案时分别检查文档与两套公理静态入口。

## 五、科研证据与发布

![形式化公理核验与状态机](assets/axiom-machine-architecture.svg)

算例校验以锁定规格、原始输入与实际产物为依据。文稿检查核对显式数学量、单位、表头与量词。自然语言前提和复杂单位仍需回查原件。标准签名库通过 Lean 编译，只能说明对应模块通过内核审计。课题证明、实验确认与整单复演分别留证。

CI 在 Windows 和 Linux 上验证分发及回归测试。安装冒烟检查直接从指定副本加载钩子。`tests/run_regression.py` 报告发现、执行、跳过、失败、错误及跳过原因。`tests/skip_registry.json` 按测试标识和原因区分退役、待迁移和环境依赖，未经登记的跳过使检查失败。
