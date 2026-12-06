# 双环境多客户端配置仓库维护说明

本仓库 `Antigravity_Codex_ClaudeCode_DeepSeekHarness` 以 `template/` 为单一真源，维护科学计算、CAE 与高可靠系统软件工程使用的共享安全原语、本机四客户端（Antigravity、Codex、Claude Code、DeepSeek Harness）原生适配模板、跨端无头验证套件，以及云端 Gemini 与 Google Drive 接力套件。核心实现仅依赖 Python 3.11+ 标准库。Windows 使用 `python -B -X utf8`，WSL2 与 Linux 使用 `python3 -B -X utf8`。业务课题仓库直接使用已同步的用户级配置，不复制上游模板。

## 内容归属与双环境架构边界

[全局规则模板](template/user-guard/rules/AGENTS.md) 是本机工程规则的唯一来源，安装时经 `@client` 条件块闭合校验后为四端裁剪分发。云端规则与子代理模板同源存放于 `template/cloud-gemini/`。四项核心技能职责如下：

- [cae-harness 技能](template/user-guard/skills/cae-harness/SKILL.md)：负责包化跨端无头调度（`_harness/` 子模块，零 `exec()`）、隔离工作树回写、`--ref-files` 暂存、四项离线核验与 `cloud_handoff_guard.py` 交接预检。
- [cae-writing 技能](template/user-guard/skills/cae-writing/SKILL.md)：提供六体裁学术写作与改稿规范，不注册常驻钩子。
- [cae-axioms 技能](template/user-guard/skills/cae-axioms/SKILL.md)：提供点名触发的带类型相继式核验、有限模型独立求值与项目 Lean 证明绑定，并保留现役双档状态机、ROM、组合账本及净室 `packet_replay` 验收。
- [fleet-evolve 技能](template/user-guard/skills/fleet-evolve/SKILL.md)：仅留本仓库与云端巡检使用，不向本机业务客户端目录分发（云端导出时另从 `template/cloud-gemini/` 派生顶层研究档案技能 `cfd-sciml-research-dossier`，共五项）。

[fleet_profile.json](template/user-guard/skills/cae-harness/fleet_profile.json) 统一保存五个动态角色槽位（`orchestrator`、`math`、`code`、`review`、`fast`）、`native_agent_profiles`、`runtime_tunables`、`client_capability_baselines`、`subscription_matrix` 与 `capability_ledger`。本机私有选卡与停用覆盖写入不进 Git 的同级 `fleet_profile.local.json`（`hook_safety` 墙钟上限只紧不松，镜像同步自动保留）。只读代理共享语义收敛于 [agents_spec.json](template/_shared/agents_spec.json)。宿主人工硬锁由管理员在调度宿主维护，安装同步与票据批准均不授予修改硬锁的权限。常驻文档不硬编码时期性模型名、静态日期或插件版本数字；版本以 `template/user-guard/plugin.json` 为唯一真源，演进记录见 Git 与 `CHANGELOG.md`。

### 仓库分层、公理边界与文档分级

本仓库按三层职责单向切分，遵循 `cae-axioms` 的反身隔离约束。新核分册按 `0 -> 1 -> (2M | 2E) -> 3` 组织，现役状态机继续使用既有案卷和复演约定。自更新层仅执行只读能力探针、配置数据提案与漂移检查，主体代码和私有档案变更须有明确授权。

| 层次 | 归属路径 | 维护与更新边界 |
| --- | --- | --- |
| 项目主体代码层 | `install.py`、`install.ps1`、`install.sh`、`template/user-guard/hooks/`（单入口 `uguard_hook.py` 与 `_lib/` 含 `uguard_core.py`）、`template/_shared/agents_spec.json`、`cae_harness.py`、`cloud_handoff_guard.py` 及 `_harness/`、`axiom_kernel.py`、`axiom_gate.py` 及 `_axiom_lib/` 与 `lean/`、`fleet_state.py`、`ccswitch_admin.py`、`router.py`、`template/cloud-gemini/`、`tools/cloud-relay/`、文档与 `tests/` | 受 Git、全量离线回归与跨平台 UTF-8 POSIX 字节序 `core_sha256` 校验锁约束；仅经明确批准的工程开发修改。 |
| 项目自更新层 | `fleet_profile.json`、`fleet_profile.local.json`（不进 Git）、`fleet-evolve`、`install.py --audit-upgrade` | 在零写盘作用域下只读采集四端 `capability_matrix` 与双轨信号（`recommended_actions` 与 `evolution_signals`），变更须用户审定。 |
| 分发给其他 Agent 的配置层 | 本机 `~/.gemini/config/plugins/user-guard/`、`~/.codex/`、`~/.claude/`、`~/.dsh/`，以及 `install.py --export-cloud-skills` 输出目录 | 本机按声明式 `InstallPlan` 分发并支持 `--uninstall` 精确卸载；云端同源导出五项技能（封装 `.lean.txt` 并保护已有私有 `layer3-*.md`）。 |

公开文档按受众分四级维护，由 `cae_harness.py check-grounding --target . --strict --doc-hygiene` 校验受众边界、容量预算与词法一致性：

| 文档层级 | 唯一归属文件 | 目标读者与维护边界 |
| --- | --- | --- |
| T0 入口页 | `README.md` | 首次接触的科学计算与工程用户；控制字节预算，不堆砌内部私有函数名或底层钩子细节。 |
| T1 实战指南 | `docs/workflow-guide.md`、`docs/cloud-gemini-relay.md` | 日常研发工程师；分别承载本机四端协作流程与云端 Gemini 及 Google Drive 接力流程。 |
| T2 架构与运维 | `docs/architecture-and-hooks.md`、`template/user-guard/README.md` | 维护者与审计人员；说明唯一原语单源、包化模块、单入口钩子、声明式安装与精确卸载。 |
| T3 规范与治理 | `AGENTS.md`、`rules/AGENTS.md`、各 `SKILL.md`、`CHANGELOG.md`、`LEGAL.md`、`SECURITY.md`、`CONTRIBUTING.md`、`CODE_OF_CONDUCT.md` | 面向代理执行的精简规则、命令参数约定与开源合规治理文件；版本历史只记入 `CHANGELOG.md`。 |

`workspace_mode` 区分通用课题项目（`general_project`）与上游配置仓库（`upstream_config_repo`，同时含 `install.py` 与 `template/user-guard/plugin.json`）。独立运行的 `fleet_state.py` 在非上游目录未传 `--repo` 时返回 `not_upstream_config_repo`（退出码 `2`）。

## 双环境分发与三端单入口钩子职责

`install.py` 经声明式 `InstallPlan` 先完成路径链接校验与内存合并，再按“先写脚本与库 -> 再提交注册表与策略 -> 清理退役脚本与缓存”的顺序落盘，并支持 `--uninstall` 按受管清单精确移除托管文件：

| 模式或选项 | 分发产物与零冲突适配边界 |
| --- | --- |
| `--app antigravity` | 同步 `~/.gemini/config/plugins/user-guard`（裁剪规则、3 项课题技能、只读代理与窄匹配单入口 4 事件钩子），支持 `PLUGIN_DATA` 状态解耦，不动 `~/.gemini/GEMINI.md`。 |
| `--app codex` | 同步 `~/.codex/AGENTS.md`、`agents/*.toml`、单入口 5 事件钩子与 `_lib/`（策略落盘 `handoff/policy.json` 保护 `[hooks.state]` 哈希）及 3 项课题技能，保留 `.system` 内置技能与用户自定义配置。 |
| `--app claude` | 同步 `~/.claude/CLAUDE.md`、硬化只读代理、单入口 5 事件钩子与 `_lib/` 及 3 项课题技能；可选 `--with-cc-router` 部署本地路由，`ccswitch_admin.py` 对 `cc-switch.db` 默认采用只读模式（`mode=ro` + `query_only`）。 |
| `--app dsh` | 同步 `~/.dsh/AGENTS.md`（写明 `native_file_sandbox` 与 `no_lifecycle_hooks`）与 3 项课题技能，不动 `.credentials.yaml`。 |
| `--export-cloud-skills` | 从 `template/user-guard/` 与 `template/cloud-gemini/` 导出 5 项云端技能（含 `.lean.txt` 与 `restore_lean_files.py`），自动保留目标目录已有的私有 `layer3-*.md`；配合 `--verify-handoff` 与 `--apply-handoff` 校验合入 `_gemini_handoff` 批次。 |

单入口调度器 `uguard_hook.py` 服务本机 Antigravity、Codex 与 Claude Code，启动早期经 `_lib/process_guard.py` 安装墙钟自保护。该入口按事件串联 `session_context_loader.py`、`status_guard.py`、`reply_repeat_guard.py`、`handoff_gate.py` 与 `user_words.py`。底层共享原语统一收敛于单向 `_lib/`（`uguard_core.py`、`transcript_adapter.py`、`hook_io.py`、`process_guard.py`、`fs_safety.py`、`shell_lex.py`、`adaptive_policy.py`）。

## 本机探针、云端预检与上游验收

配置或审计前先运行只读探针与零写盘体检：

```powershell
python -B -X utf8 install.py --probe-apps
python -B -X utf8 install.py --audit-upgrade
python -B -X utf8 install.py --dry-run --yes
```

上游维护与交接合入遵循 [fleet-evolve/SKILL.md](template/user-guard/skills/fleet-evolve/SKILL.md) 与 [docs/cloud-gemini-relay.md](docs/cloud-gemini-relay.md)，严禁放宽容差或删改断言：

```powershell
python -B -X utf8 template/user-guard/skills/cae-harness/scripts/cae_harness.py check-grounding --target . --strict --doc-hygiene
python -B -X utf8 template/user-guard/skills/cae-axioms/scripts/axiom_kernel.py check-lean
python -B -X utf8 template/user-guard/skills/cae-axioms/scripts/axiom_gate.py check-lean --profile cae
python -B -X utf8 -m unittest discover -s tests -p "test_*.py"
```

涉及全局写入、推荐矩阵调整、跨版本 ABI 升级及 `git push` 均须用户批准。发版推送前须核对 `plugin.json`、`CHANGELOG.md` 与 `CITATION.cff` 版本一致且不复用已发标签。
