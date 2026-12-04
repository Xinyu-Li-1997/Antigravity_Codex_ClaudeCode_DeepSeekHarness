# 四客户端配置仓库维护说明

本仓库 `Antigravity_Codex_ClaudeCode_DeepSeekHarness` 维护科学计算、CAE 与高可靠系统软件工程使用的共享安全原语内核、跨端无头验证套件与四客户端原生适配模板。核心实现仅依赖 Python 3.11+ 标准库。Windows 使用 `python -B -X utf8`，WSL2 与 Linux 使用 `python3 -B -X utf8`。课题项目直接使用已同步配置，不复制上游模板。

## 内容归属与架构边界

[全局规则模板](template/user-guard/rules/AGENTS.md) 是工程规则的唯一来源，安装时按 `@client` 条件块校验闭合后为四端裁剪分发。三项下发至宿主的课题技能分工明确：[cae-harness 技能](template/user-guard/skills/cae-harness/SKILL.md) 负责真包化跨端无头调度（`_harness/` 13 个子模块，零 `exec()`）、工作树隔离原子回写、跨工作区 `--ref-files` 暂存、确认票据与四项离线核验。[cae-writing 技能](template/user-guard/skills/cae-writing/SKILL.md) 提供按体裁的学术写作规范（零常驻钩子）。[cae-axioms 技能](template/user-guard/skills/cae-axioms/SKILL.md) 提供点名触发的四层单向公理分册、双档硬公理状态机、纯核 Lean 4 校验驱动与净室 `packet_replay` 协议（零常驻钩子）。上游专属维护技能 [fleet-evolve 技能](template/user-guard/skills/fleet-evolve/SKILL.md) 仅留本仓库使用，不向宿主机目录分发。

[fleet_profile.json](template/user-guard/skills/cae-harness/fleet_profile.json) 统一保存五个动态角色槽位（`orchestrator`、`math`、`code`、`review`、`fast`）、`native_agent_profiles`、`runtime_tunables`、`client_capability_baselines`、`subscription_matrix` 与 `capability_ledger`。本机私有选卡、停用项与个人覆盖写入不进 Git 的同级 `fleet_profile.local.json`（递归 `hook_safety` 上限含 `event_wall_timeout_sec` 只紧不松，镜像同步自动保留）。三端只读代理的共享语义统一收敛于 [agents_spec.json](template/_shared/agents_spec.json)。人工硬锁由管理员在调度宿主管理。同步安装和票据批准都不授予修改硬锁的权限。常驻文档仅引用角色与配置键，不写时期性模型名、静态日期或插件版本数字；版本以 `template/user-guard/plugin.json` 为准，演进记录见 Git 与 `CHANGELOG.md`。

### 仓库分层、公理边界与文档治理

本仓库按三层职责单向切分，严守公理机器（`cae-axioms` 第一层 `四.3–四.4` 与第二层 `2C.3` 反身生态隔离条款）防自改写边界：自更新层仅常驻**纯只读四端协议探针、元配置数据提案与只读工程工单或文档漂移信号**，严禁静默改写主体代码层。

| 层次 | 归属路径 | 维护与更新边界 |
| --- | --- | --- |
| 项目主体代码层 | `install.py`、`install.ps1`、`install.sh`、`template/user-guard/hooks/`（单入口 `uguard_hook.py` 与单向 `_lib/` 含唯一底层原语 `uguard_core.py`）、`template/_shared/agents_spec.json`、`cae_harness.py` 及真包 `_harness/`、`axiom_gate.py` 及 `_axiom_lib/` 与 `lean/`、`fleet_state.py`、`ccswitch_admin.py`、`router.py`、技能文档与 `tests/` | 受 Git、全量回归与跨平台 UTF-8 POSIX 字节序 `core_sha256` 校验锁约束；仅通过明确批准的工程开发修改，严禁由自更新模块静默自改写。 |
| 项目自更新层 | `fleet_profile.json`、`fleet_profile.local.json`（不进 Git）、`fleet-evolve`、`install.py --audit-upgrade` | 在零写盘作用域下只读采集四端四值能力矩阵 `capability_matrix` 与双轨信号（`recommended_actions` 与 `evolution_signals`），数据变更须经用户审定。 |
| 分发给其他 Agent 的配置层 | `~/.gemini/config/plugins/user-guard/`、`~/.codex/`、`~/.claude/`、`~/.dsh/` | 由 `install.py` 按声明式 `InstallPlan` 与先注后清提交序裁剪分发（同步镜像 `uguard_core.py` 至三端 `hooks/_lib/`、四端 `_harness/`、四端 `_axiom_lib/` 与可选 `~/.claude/router/`），保留自定义规则与本机覆盖并清理旧版 `fleet-evolve`。 |

公开文档按受众分四级单点维护，由 `cae_harness.py check-grounding --target . --strict --doc-hygiene` 机械守卫受众边界、字节语义容量锚定、计数一致、句长与跨文档去重：

| 文档层级 | 唯一归属文件 | 目标读者与维护边界 |
| --- | --- | --- |
| T0 入口页 | `README.md` | 首次接触的科学计算与 CAE 用户；严控体积在预算内，不堆砌内部私有符号、钩子实现细节或上游维护步骤。 |
| T1 实战手册 | `docs/workflow-guide.md` | 已安装工具的日常工程师；涵盖四端原生模式配合、`--ref-files` 暂存、隔离工作树回写、`delivery_outcome` 归约、排查表与 `L1–L4` 验收。 |
| T2 架构与运维 | `docs/architecture-and-hooks.md`、`template/user-guard/README.md` | 维护者与安全审计人员；独占唯一原语单源、真包模块表、单入口钩子热路径与事务恢复、声明式安装、20 项体检码与精确卸载。 |
| T3 契约与日志 | `AGENTS.md`、`rules/AGENTS.md`、`SKILL.md`、`CHANGELOG.md`、`LEGAL.md`、`SECURITY.md`、`CONTRIBUTING.md`、`CODE_OF_CONDUCT.md` | 面向 Agent 执行的精简规则、参数契约与开源治理文件；版本增量历史只写入 `CHANGELOG.md`。 |

`workspace_mode` 区分通用课题项目（`general_project`）与上游配置仓库（`upstream_config_repo`，同时包含 `install.py` 与 `template/user-guard/plugin.json`）。独立运行的 `fleet_state.py` 在非上游目录未传 `--repo` 时返回 `not_upstream_config_repo`（退出码 `2`）。修改前核对本轮授权与 Git 状态；全局写入、推荐矩阵与 `runtime_tunables` 调整、ABI 强耦合升级及 `git push` 均须取得相应批准。

## 安装分发与四端单入口钩子职责

`install.py` 经声明式 `InstallPlan` 先完成全量只读预检、路径链接校验与内存规划，再按“先写脚本与库 → 再提交注册表与策略 → 成功后清理退役脚本与缓存”的安全顺序提交。Antigravity 同步独立插件目录 `plugins/user-guard`（不动 `~/.gemini/GEMINI.md`）；其余三端更新顶层规则文件至标准章节标题 `## 工具与运行环境`（不可改名），无损保留后续自定义章节、章内受管条目后追加的自定义内容及无标准标题自建文件，并将冲突编号迁为 `L1.`、`L2.`。

下表路径均位于用户主目录，正式写入前先执行只读预览并获批：

| 客户端选项 | 同步产物与宿主协议适配 |
| --- | --- |
| `--app antigravity` | `~/.gemini/config/plugins/user-guard` 中的裁剪规则、3 项课题技能（含 `_harness/uguard_core.py` 与 `_axiom_lib/uguard_core.py`）、动态配置、只读代理与窄匹配单入口 4 类事件钩子；按选项配置 `zotero-mcp`。 |
| `--app codex` | `~/.codex/AGENTS.md`、`agents/*.toml`、单入口 5 类事件钩子与 `_lib/`（策略落 `handoff/policy.json`，在 `advisory` 与 `enforce` 间切换保持 `hooks.json` 字节不变以保护 `[hooks.state]` 信任哈希；`PreToolUse` 覆盖 `Bash` 并按 fail-closed `deny` 配合系统沙箱）及 3 项课题技能；兼容 `default_permissions` 并按选项配置 `zotero-mcp`。 |
| `--app claude` | `~/.claude/CLAUDE.md`、平台硬化只读代理（`disallowedTools` + `permissionMode: dontAsk` + `maxTurns`）、单入口 5 类事件钩子与 `_lib/` 及 3 项课题技能；按动态配置补缺 `effortLevel`。 |
| `--app dsh` | `~/.dsh/AGENTS.md`（按 `@client` 裁剪剔除伪硬钩子与只读代理条款，写明 `native_file_sandbox` 与 `no_lifecycle_hooks`）与 3 项课题技能（含 `_harness/uguard_core.py` 与 `_axiom_lib/uguard_core.py`），不改动既有 `.credentials.yaml`。 |

三端单入口调度器 `uguard_hook.py` 服务 Antigravity、Codex 与 Claude Code（DSH 当前为 `no_lifecycle_hooks`），启动早期即按事件经无循环依赖的 `_lib/process_guard.py` 安装自保护（写出正常 JSON 前执行原子 `disarm()`），每事件仅启 1 个短进程。入口串联四个事件脚本（`session_context_loader.py`、`status_guard.py`、`reply_repeat_guard.py`、`handoff_gate.py`）与 `user_words.py`。底层能力由单向 `_lib/` 支撑（含 `uguard_core.py`、`transcript_adapter.py`、`hook_io.py`、`process_guard.py`、`fs_safety.py`、`shell_lex.py` 与 `adaptive_policy.py`）：

| 防护阶段 | 对应入口与核心职责 |
| --- | --- |
| 恢复与调用前 | `uguard_hook.py --event SessionStart/PreInvocation` 驱动 `session_context_loader.py` 与 `handoff_gate.py`：依托预写发布意图与单调代次保障原话归档原子恢复，拦截跨会话串话，支持轨迹换身份解冻与迭代有界旧档回建，超预算优先保留最新指令与已核实裁定并回补实质子代理摘要与未决票据；`PostCompact` 与 `SessionStart(compact)` 精确锚定防 Claude 自动压缩漏计或双计。 |
| 新指令提交时 | `uguard_hook.py --event UserPromptSubmit`（Antigravity 在 `PreInvocation` 对账）评估交接阶段或宽限期（默认 `advisory`，手动 `/compact` 独立计数，Antigravity 活跃 `/goal` 不启发式强杀），在 Codex 与 Claude 同步执行轻量跨轮空白交付检查并与交接上下文去重合并。 |
| 工具执行前 | `uguard_hook.py --event PreToolUse` 驱动 `status_guard.py` 与 `handoff_gate.py`：原生交接先走锁前零扫盘零刷盘快通道（校验祖先链无链接、策略与状态合法）；硬守卫 R4 边界、有预算记忆化 AST 扫描、`512 KiB` 分块流式 16 槽并发续租、只读子代理、外部票据与裸调 CLI；放行同端只读多路、显式原生斜杠编排与明确非交互 `git` 只读查询。 |
| 回合结束时 | `uguard_hook.py --event Stop` 驱动 `handoff_gate.py` 与 `reply_repeat_guard.py`：保护 Codex `continue: false` 硬停机并合并双方 `systemMessage`；严格隔离确定性硬门禁与软语义提醒，合并 `stdout`、`stderr` 与 `tool_result` 全字段阻断测试失败谎报，硬核验空白交付追回、外部无头账单与 `reconcile_file` 链接，候选深拷贝落盘后再提交内存状态。 |

Claude 默认随钩子同步 `~/.claude/hooks/ccswitch_admin.py`（`--no-claude-hooks` 跳过，`--with-cc-router` 另行分发 `~/.claude/router/` 含 `uguard_core.py`）；仅在获授权并传 `--disable-ccswitch-prompts` 或 `--purge-ccswitch-legacy` 时，先在线备份 `cc-switch.db` 再处理旧记录。

## 本机配置入口与上游验收

配置本机或体检安装状态前先只读探测，核对 Windows 与 WSL2 `cross_side_status`、四端四值 `capability_matrix`、双轨 `recommended_actions` 与 `evolution_signals`、卡片与凭据、配置漂移及 ABI 风险：

```powershell
python -B -X utf8 install.py --probe-apps
python -B -X utf8 install.py --audit-upgrade
python -B -X utf8 template/user-guard/skills/cae-harness/scripts/cae_harness.py probe --caller auto --redact
```

正式写入前执行只读预览，向用户展示拟写入路径与保留方式（`--yes` 仅跳过脚本交互确认，不代替全局写入授权）：

```powershell
python -B -X utf8 install.py --dry-run --yes
```

上游维护遵循 [fleet-evolve/SKILL.md](template/user-guard/skills/fleet-evolve/SKILL.md)，先以 `fleet_state.py status` 核对身份与跨平台 UTF-8 POSIX 字节序 `core_sha256` 状态锁。验收严禁放宽容差、守恒或收敛阶判据，严禁删改断言：

```powershell
python -B -X utf8 template/user-guard/skills/cae-harness/scripts/cae_harness.py check-grounding --target . --strict --doc-hygiene
python -B -X utf8 -m unittest discover -s tests -p "test_*.py"
```

涉及审批节点用 `fleet_state.py propose` 登记具体方案；全局同步附 `install.py --dry-run --yes` 清单，获批后执行 `approve`、双侧同步及各端 `install.py --audit-upgrade` 零漂移核验，最后经 `clear --verified --readback-done` 通过事实锚定门禁归位。未经明确批准不执行 `git push`、打标签或发布 Release；推送前须核对 `plugin.json`、`CHANGELOG.md` 与 `CITATION.cff` 版本一致且不复用已发标签，推送后须依据 `release_sync` 主动提醒用户确认新建标签、发布 GitHub Release 并核对 Zenodo DOI 与仓库网页显示。
