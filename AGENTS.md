# 双环境多客户端配置仓库维护说明

本仓库 `Antigravity_Codex_ClaudeCode_DeepSeekHarness` 以 `template/` 为单一真源，采用“**四端通用纯标准库 CLI 验证底座 + 按大版本低频锚定单端主力**”顶层架构。仓库统一维护科学计算、CAE 与高可靠系统软件工程使用的形式化公理与防伪验证器、本机四客户端适配模板，以及云端 Gemini 接力套件。核心实现仅依赖 Python 3.11+ 标准库（Windows 使用 `python -B -X utf8`，WSL2 与 Linux 使用 `python3 -B -X utf8`），业务课题仓库直接使用已安装的用户级配置，不复制上游模板。

## 内容归属、主力锚定与架构边界

[全局规则模板](template/user-guard/rules/AGENTS.md) 以显式 `<!-- user-guard:managed:start/end -->` 双模围栏包裹，经 `@client` 条件块闭合校验后按端裁剪分发以保持高信噪比精简篇幅。云端规则与子代理模板同源存放于 `template/cloud-gemini/`。四项核心技能职责如下：

- [cae-axioms 技能](template/user-guard/skills/cae-axioms/SKILL.md)：核心冻结资产（`0 -> 1 -> (2M | 2E) -> 3` 单向分册、Lean 4 的四份兼容骨架、四份相继式签名模块及一个审计驱动，均无需 Mathlib，并保留签名哈希锁、`axiom_kernel.py` 带类型相继式核验与有限模型独立求值、兼容 `axiom_gate.py` 双档状态机及 `packet_replay` 净室复演）。
- [cae-harness 技能](template/user-guard/skills/cae-harness/SKILL.md)：第一层提供跨四端通用的 `coverage_gate.py`、`release_gate.py`、`check-grounding`（含论文科学数值与定理守恒门禁）、`read-plan`（支持导出 `sharded` 与 `heterogeneous-boost` 容错工作流）、`cross-check`、`reconcile` 与 `cloud_handoff_guard.py`。第二层提供真包化 `_harness/` 弹性无头调度，涵盖失败关闭净室隔离、流式进展滑动续租、实时 `board/` 新鲜继任收口、超阈值自动微片化与检查点、双围栏副产物分级、子模块与冒烟预检、草稿补丁抢救、零漂移补跑及独立 `<run_id>_bill.md` 账单。
- [cae-writing 技能](template/user-guard/skills/cae-writing/SKILL.md)：提供“科学立意漏斗提纲 → 完整前提事实卡 → 干净上下文整篇执笔”三工件审写物理隔离流程、六体裁正向结构参考，以及紧凑禁代写净室盲读与回源事实守恒双轨核验，不注册常驻钩子。
- [fleet-evolve 技能](template/user-guard/skills/fleet-evolve/SKILL.md)：仅留本仓库与云端巡检使用，不向业务课题客户端分发（云端导出时另从 `template/cloud-gemini/` 派生第五项研究档案技能 `cfd-sciml-research-dossier`）。

[fleet_profile.json](template/user-guard/skills/cae-harness/fleet_profile.json) 显式声明当期大版本主力交互端 `epoch_primary_client`（当前锚定 `antigravity`，全面解绑原生子代理与工作流外置票据及账单拦截，并默认阻断同端嵌套拉起无头 `agy` CLI；其余三端专职按需无头工兵、异构 `--clean-room` 盲审与应急备用）。该配置文件同时统一管理五个动态角色槽位（`orchestrator`、`math`、`code`、`review`、`fast`）、`native_agent_profiles`、`runtime_tunables`、`subscription_matrix` 与 `capability_ledger`。本机私有覆盖写入不进 Git 的同级 `fleet_profile.local.json`（安装、升级与 `--uninstall` 全流程自动保留）。只读代理语义收敛于 [agents_spec.json](template/_shared/agents_spec.json)。常驻文档不硬编码时期性模型名、静态日期或插件版本数字；版本以 `template/user-guard/plugin.json` 为唯一真源，演进历史记入 Git 与 `CHANGELOG.md`。

### 仓库三层切分与公开文档四级维护

| 层次 | 归属路径 | 维护与更新边界 |
| --- | --- | --- |
| 项目主体代码层 | `install.py`、`install.ps1`、`install.sh`、`template/user-guard/hooks/`（单入口 `uguard_hook.py`、精简三端薄钩子与单向 `_lib/uguard_core.py`）、`template/_shared/agents_spec.json`、`cae_harness.py`、`coverage_gate.py`、`release_gate.py`、`cloud_handoff_guard.py` 及 `_harness/`、`cae-axioms/` 全部脚本与 `lean/`、`fleet_state.py`、`ccswitch_admin.py`、`router.py`、`template/cloud-gemini/`、`tools/cloud-relay/`、文档与 `tests/` | 受 Git、全量离线回归、跨平台 UTF-8 POSIX 字节序 `core_sha256` 校验锁及 `fleet_state.py` 结案双核子进程硬验约束；仅经明确批准的工程开发修改，且 `cae-axioms` 数学与验证语义冻结零削弱。 |
| 项目自更新层 | `fleet_profile.json`、`fleet_profile.local.json`（不进 Git）、`fleet-evolve`、`install.py --audit-upgrade` | 零写盘只读采集四端能力矩阵与演进信号，大版本主力切换与推荐矩阵调整须用户审定。 |
| 分发给其他 Agent 的配置层 | 本机 `~/.gemini/config/plugins/user-guard/`、`~/.codex/`、`~/.claude/`、`~/.dsh/`，以及 `install.py --export-cloud-skills` 输出目录 | 声明式 `InstallPlan` 原子分发，`--uninstall` 精确剥离受管围栏并保留用户前后自定义规则与 `fleet_profile.local.json`；云端导出自动保护已有私有 `layer3-*.md`。 |

公开文档按受众分四级维护，由 `cae_harness.py check-grounding --target . --strict --doc-hygiene` 校验受众边界、字节预算与词法一致性：

| 文档层级 | 唯一归属文件 | 目标读者与维护边界 |
| --- | --- | --- |
| T0 入口页 | `README.md` | 首次接触的科学计算与工程用户；严控字节预算，不堆砌内部私有函数名或底层钩子细节。 |
| T1 实战指南 | `docs/workflow-guide.md`、`docs/cloud-gemini-relay.md` | 日常研发工程师；分别承载本机“一主三专”协作与防伪门禁实战流程、云端 Gemini 与 Google Drive 接力流程。 |
| T2 架构与运维 | `docs/architecture-and-hooks.md`、`template/user-guard/README.md` | 维护者与审计人员；说明两层解耦架构、唯一原语单源、超薄三端钩子、双模围栏安装与精确卸载。 |
| T3 规范与治理 | `AGENTS.md`、`rules/AGENTS.md`、各 `SKILL.md`、`CHANGELOG.md`、`LEGAL.md`、`SECURITY.md`、`CONTRIBUTING.md`、`CODE_OF_CONDUCT.md` | 面向代理执行的精简规则、命令参数约定与开源治理文件；版本历史仅记入 `CHANGELOG.md`。 |

`workspace_mode` 区分通用课题项目（`general_project`，可通过 `.cae/project_anchors.md` 声明核心数学总纲、已否决路线与现役数据批次）与上游配置仓库（`upstream_config_repo`，同时含 `install.py` 与 `template/user-guard/plugin.json`）。

## 双环境分发与三端薄钩子职责

`install.py` 先完成符号链接校验与内存合并，再按“先写脚本与库 → 再提交注册表与策略 → 清理退役脚本与缓存”顺序落盘：

| 模式或选项 | 分发产物与零冲突适配边界 |
| --- | --- |
| `--app antigravity` | 同步 `~/.gemini/config/plugins/user-guard`（裁剪规则、3 项课题技能、只读代理与 4 事件单入口钩子），原生多代理免票直通，支持 `PLUGIN_DATA` 解耦，不动 `~/.gemini/GEMINI.md`。 |
| `--app codex` | 同步 `~/.codex/AGENTS.md`、`agents/*.toml`、单入口 5 事件钩子与 `_lib/`（策略落盘 `handoff/policy.json`，保持 `template/codex/hooks.json` 稳定以保护 `[hooks.state]` 信任哈希）及 3 项课题技能。 |
| `--app claude` | 同步 `~/.claude/CLAUDE.md`、硬化只读代理、单入口 5 事件钩子与 `_lib/` 及 3 项课题技能；可选 `--with-cc-router` 部署本地路由，`ccswitch_admin.py` 默认只读访问 `cc-switch.db`。 |
| `--app dsh` | 同步 `~/.dsh/AGENTS.md`（写明 `native_file_sandbox` 与 `no_lifecycle_hooks`）与 3 项课题技能，不动 `.credentials.yaml`。 |
| `--export-cloud-skills` | 从 `template/user-guard/` 与 `template/cloud-gemini/` 同源导出 5 项云端技能（含 `coverage_gate.py`、`release_gate.py`、`.lean.txt` 与 `restore_lean_files.py`），保护私有 `layer3-*.md`；配合 `--verify-handoff` 与 `--apply-handoff` 合入云端批次。 |

单入口调度器 `uguard_hook.py` 串联精简确定性的三端薄钩子。`session_context_loader.py` 与 `user_words.py` 负责三端首轮（含无 `USER_INPUT` 子代理与 `/teamwork` 绑定目录回溯）幂等静默注入及压缩恢复置顶恢复课题三行锚点与用户原话。`status_guard.py` 负责显式读写禁区（`deny_read_paths` 与 `deny_write_paths`）、跨机 UNC 拦截、受保护状态目录写锁、可信 `/teamwork` 父子单子目录授权、外部目录租约精确隔离、不透明内联脚本确认、外部重负载持票与 `git push` 或 `git tag` 确认。`reply_repeat_guard.py` 与 `handoff_gate.py` 分别负责空输出追回、测试失败防谎报、外部重负载按 `run_id` 单次不死锁核销，以及保护活跃 `/goal`、`/swarm` 与 `/teamwork` 协调态的高水位温和提醒。

## 本机探针、上游回归与发版硬门禁

```powershell
python -B -X utf8 install.py --probe-apps
python -B -X utf8 install.py --audit-upgrade
python -B -X utf8 install.py --dry-run --yes
python -B -X utf8 template/user-guard/skills/cae-harness/scripts/cae_harness.py check-grounding --target . --strict --doc-hygiene
python -B -X utf8 template/user-guard/skills/cae-axioms/scripts/axiom_kernel.py check-lean
python -B -X utf8 template/user-guard/skills/cae-axioms/scripts/axiom_gate.py check-lean --profile cae
python -B -X utf8 -m unittest discover -s tests -p "test_*.py"
```

涉及全局目录写入、推荐矩阵调整、跨版本 ABI 升级及 `git push` 或打标发版均须用户明确批准；推送至远端 `main` 后，必须待 `release_gate.py check --repo . --tag V<X.Y.Z>` 核验跨平台 CI 全绿且四处版本真源（`plugin.json`、`CHANGELOG.md`、`CITATION.cff`、`update-cc-switch-wsl.sh`）一致后方可创建不可变标签。
