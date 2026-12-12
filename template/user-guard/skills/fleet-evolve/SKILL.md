---
name: fleet-evolve
description: >
  在上游配置仓库或明确授权的全局工具链任务中维护四客户端配置。
  全面更新评估外部能力与本机条件，全量优化加固现有实现，
  通过具体提案、用户批准、事实核验和分层验收完成变更。
---

# fleet-evolve 维护规程

本技能为**上游配置仓库专属维护规程**，仅留本仓库使用，不向四客户端普通业务课题目录分发。通用课题项目的推导、求解器实现与文稿修订使用 `cae-harness`，不得借此修改宿主机全局配置或长期模型推荐表。

执行前先核对任务授权与写入范围，再用 `scripts/fleet_state.py status` 读取工作区身份及覆盖核心脚本、安装脚本、钩子、规则、技能与测试套件的 `core_sha256` 状态锁。工作区或祖先目录同时包含 `install.py` 与 `template/user-guard/plugin.json` 时识别为 `workspace_mode: upstream_config_repo`；在普通课题目录未指定 `--repo` 调用时返回 `not_upstream_config_repo`（退出码 `2`）。限定文件的局部实现任务仅完成指定文件修改，不调用本维护状态机或写入全局目录。

## 自更新隔离边界（反身隔离与禁止自改核心代码）

依据 `cae-axioms` 第 2E 层经验观测与反身隔离原则（对应状态机 `--profile core`），本配置巡检模块遵循单向无环分工，严格分离只读探测提案与主体代码修改：

1. **允许常驻于巡检层的职责**：纯只读四客户端协议与模式能力探测（`install.py --audit-upgrade` 输出 `capability_matrix` 与双轨 `evolution_signals`）、配置数据层变更提案（`fleet_profile.json` 公共基线与不进 Git 的 `fleet_profile.local.json` 本机覆盖）、只读工程改进清单与 `docs/workflow-guide.md` 模式指南缺口提示。
2. **禁止静默修改主体代码层**：巡检过程严禁未经明确工程立项与用户审定而自动改写 `install.py`、钩子脚本、`cae_harness.py`、子代理规格、`fleet_state.py` 或公理核验器；核心代码变更须经独立开发、全量离线回归测试与用户批准。
3. **证据等级上限与防虚报验证**：客户端工具链属于反身演进环境（`reflexive_ecology`），任何基于 `--help` 文本匹配的启发式信号仅记为 `detected_heuristic`，绝不冒充已实测验证（`supported_verified`）；巡检审计结论在公理语义下最高为 `VERIFIED_NO_T`。

## 维护模式与单一配置来源

| 模式 | 工作内容 | 操作边界 |
| --- | --- | --- |
| `full`（全面更新） | 读取前置探针输出的四端能力矩阵与 `evolution_signals`，收集官方发行说明与本机记录，核对客户端协议、可用模型、使用指南覆盖与配额类型，提交配置更新提案。 | 先提交具体方案，经用户确认后才执行配置更新、代码修改或全局同步。 |
| `hygiene`（整理加固） | 基于已审定配置修正代码与钩子缺陷，优先将高频问题转化为单元测试与静态校验并精简重复文字规则，完成源码核对、公开脱敏与回归测试。 | 不自动升级外部二进制工具，不擅自更改长期模型推荐或运行阈值。 |
| `audit`（只读巡检） | 核对配置漂移、四客户端能力矩阵、运维建议码与演进信号、供应商卡片、配额冷却及二进制接口（ABI）兼容性。 | 不安装、不升级、不刷新缓存、不改动状态，输出巡检报告即结束。 |

[fleet_profile.json](../cae-harness/fleet_profile.json) 是公共角色、能力基线与运行参数的唯一配置源，集中维护五类角色槽位、`native_agent_profiles`、`runtime_tunables`、`client_capability_baselines`、`subscription_matrix` 与 `capability_ledger`。本机私有卡片、个人开关与实测覆盖单独存放于不进 Git 的同级 `fleet_profile.local.json`（`hook_safety` 上限只紧不松，安装器同步时自动保留）。常驻文档不硬编码时期性模型名、静态日期与运行阈值。离线测试可通过 `CAE_FLEET_PROFILE` 与 `CAE_FLEET_PROFILE_LOCAL` 指向隔离配置。

## 前置探针与四维评估

`full` 模式先读取 `install.py --audit-upgrade` 输出的 `capability_matrix`、`summary.evaluated_clients`、`summary.skipped_clients` 与双轨信号（需同步项 `recommended_actions` 与新特性提示 `evolution_signals`），再按四个维度逐项核查并提请确认：

1. **四客户端协议与模式基线**：对照 `client_capability_baselines` 核查 Antigravity（含 `agy plugin validate --strict` 严格清单校验）、Codex、Claude Code、DeepSeek Harness（区分 `native_file_sandbox`、`no_lifecycle_hooks` 与 `detected_heuristic`）与 CC Switch 的本机版本。同步检查 `deferred_or_excluded_capabilities` 豁免项及 `docs/workflow-guide.md` 模式指南覆盖情况。
2. **Windows 与 WSL2 双环境**：依据 `cross_side_status` 与 `wsl_probe`，检测到对侧已装客户端或配置时分别核查与预览。
3. **各客户端内置子代理维度**：在 `native_agent_profiles` 与 `template/_shared/agents_spec.json` 中核查主会话默认模型与推理强度、内置模式清单、原生子代理机制及只读权限约束字段。
4. **跨客户端协作维度（`cae-harness`）**：核查五类角色槽位、`subscription_matrix`、`runtime_tunables`、`peer_agent.py` 四档预设（`--preset <review|clean|work|interactive>`）与 `UGUARD_PEER_DEPTH=1` 单层调用深度约束。

评估结论交用户在审批节点确认启停，写入 `subscription_matrix` 或本机 `fleet_profile.local.json`。角色分工按两类场景划分：无确定性校验器时的理论推导、方案论证与文稿定稿；有确定性校验器或单测约束时的受控代码实现（`--preset work`）与独立审查（`--preset review`）。联网核查与本机实测日期分别记入 `capability_ledger`。

离线静态校验脚本、压缩上下文恢复与三客户端单入口钩子（配合 DSH 内置文件沙箱）的运行细则见 [cae-harness/SKILL.md](../cae-harness/SKILL.md)。

## 四类须经用户批准的操作节点

以下操作须先给出具体方案，获批前不得执行：

1. 生成或调整客户端、模型与推理强度推荐表，以及修改 `runtime_tunables`。
2. 写入宿主机全局配置目录或切换主会话客户端（须展示目标路径、自定义内容保留方式、`--dry-run` 只读预览清单及数据库备份方案）。
3. ABI 强耦合环境升级（含编译型科学计算依赖的系统级 Python 跨次版本、CUDA 跨主版本与 WSL 跨 LTS 发行版升级）。
4. 执行 `git push` 或创建新 Git 标签与 GitHub Release。

### 发版、标签与外部公共标识核验

`fleet_state.py status` 提供本地 `release_sync` 状态，版本号以 `template/user-guard/plugin.json` 为唯一真源。已发布的标签与历史版本记录保持不变，仅在获准发布新版本时推进版本声明。公开发布分两步执行：先经批准推送 `main` 并核对远端跨平台 CI、徽章及仓库 `About` 简介，再创建并推送 `V<version>` 标签、发布 GitHub Release 并核对 Zenodo Concept DOI 与版本归档。

在 Codex 钩子外执行短时发版预检时，使用已安装脚本与隔离 Python 解释器。例如建标前执行：

```powershell
$gate = "$HOME/.codex/skills/cae-harness/scripts/release_gate.py"
python -I -B -X utf8 "$gate" check --repo . --tag V<X.Y.Z> --stage tag_create --prepare-hook
```

每个阶段均从已安装脚本用隔离解释器执行生产预检。发布前核对 [历史记录](../../../../.timestamps/README.md)，存档表中的缺项不代表执行失败。预检须对同一 `origin/main` 的 `ci.yml` 与当前提交核对全部必选矩阵作业。`--prepare-hook` 成功时在本端受保护状态目录生成 120 秒有效的单次预检回执；本地已有标签推送前使用 `push_tag`，创建 Release 前使用 `release_create`。预检通过本身不替代用户的推送或发版授权。

## 探测、实现与回归校验

常用只读探测命令：

```powershell
python -B -X utf8 install.py --probe-apps
python -B -X utf8 install.py --audit-upgrade
python -B -X utf8 template/user-guard/skills/cae-harness/scripts/cae_harness.py discover-models
```

### 四步配置更新流程

1. **本地只读探测**：运行 `cae_harness.py discover-models` 与 `install.py --probe-apps`，扫描四客户端本机可用模型表、CLI 版本与新增特性信号；
2. **官方文档核对**：通过 `search_web` 查阅四客户端官方发行说明、模型参数与配置文件结构，严禁凭猜测编造未证实参数；
3. **提问卡集中确认**：调用一次客户端提问卡呈报探测结果与更新建议，等待用户确认；
4. **原子同步写入**：获批后更新 `fleet_profile(.local).json`、四客户端主配置文件、子代理卡片及钩子策略文件，不静默改写未授权路径。

重要说明文档按需通过 `peer_agent.py --preset clean` 开展净室盲读，由主会话整篇理顺重写并完成源码核对与公开脱敏。文本文件统一采用 UTF-8 无 BOM 编码与 LF 换行；两份 `AGENTS.md` 各自严格小于 `16,000 B`。公开文档禁含本机用户名、内网 IP、具体硬件型号、凭据、账单指纹或会话唯一标识。回归测试严禁放宽数值容差、守恒残差与收敛阶判据，严禁删改断言或以局部测试冒充全量通过：

```powershell
python -B -X utf8 template/user-guard/skills/cae-harness/scripts/cae_harness.py check-grounding --target . --strict --doc-hygiene
python -B -X utf8 -m unittest tests.test_e2e_integration
python -B -X utf8 -m unittest discover -s tests -p "test_*.py" -v
```

本机装有 `agy` 时同步执行 `agy plugin validate --strict template/user-guard` 校验插件清单。

### 宿主机客户端二进制升级核验要求

获用户授权升级宿主机客户端或工具链二进制包时，执行四项检查：

1. **核阅发行说明与独立目录部署**：下载前查阅上游发行说明与资产列表；含配套守护进程或资源目录的多文件分发包（如 `codex-package`）须部署至独立目录（如 `~/.local/share/<pkg>/`），不混入共享 `~/.local/`。
2. **真实伪终端启动实测**：交互界面或守护进程类 CLI 工具不得仅凭 `--version`、`login status` 或非交互管道退出判定可用，须在真实伪终端（POSIX 伪终端或 Windows ConPTY）下验证正常启动且无包校验或路径报错。
3. **最小化人工干预**：仅将浏览器 OAuth 登录与交互式钩子首次信任留给用户操作；增量同步默认模型前先确认模型缓存已就绪，并附加 `--skip-test` 减少终端等待耗时。
4. **双环境核对与如实披露**：分别核验 Windows 与 WSL2 目录结构、诊断提示与数据库表结构；任何权限回退或未实测边界均须如实说明。

## 提案登记、同步与重启复核

涉及审批事项时，先用 `fleet_state.py propose` 登记方案。全局安装前先运行 `install.py --dry-run --yes` 预览变更，获批后执行同步并通过 `--audit-upgrade` 检查 `summary.all_aligned` 与 `summary.evolution_signals`。主会话重启复核依次执行 `record-pass1`、`verify-pass2` 与 `clear --verified --readback-done`（内部启动两个独立子进程复核文档事实校验与公理静态校验）。

```powershell
python -B -X utf8 template/user-guard/skills/fleet-evolve/scripts/fleet_state.py --repo "<上游根目录>" status
python -B -X utf8 template/user-guard/skills/fleet-evolve/scripts/fleet_state.py --repo "<上游根目录>" propose --session-id "<当前会话标识>" --summary "<待审具体方案>"
python -B -X utf8 template/user-guard/skills/fleet-evolve/scripts/fleet_state.py --repo "<上游根目录>" approve --session-id "<当前会话标识>"
python -B -X utf8 template/user-guard/skills/fleet-evolve/scripts/fleet_state.py --repo "<上游根目录>" record-pass1 --session-id "<当前会话标识>" --target-master "<目标客户端>"
python -B -X utf8 template/user-guard/skills/fleet-evolve/scripts/fleet_state.py --repo "<上游根目录>" verify-pass2 --session-id "<重启后会话标识>"
python -B -X utf8 template/user-guard/skills/fleet-evolve/scripts/fleet_state.py --repo "<上游根目录>" clear --verified --readback-done --session-id "<重启后会话标识>"
```

完工汇报须列出 Git 状态与实际修改文件，明确区分代码或文档已改好、离线测试已通过与本机双环境实测已通过，并列出未验证边界。
