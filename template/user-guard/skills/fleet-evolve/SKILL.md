---
name: fleet-evolve
description: >
  在上游配置仓库或明确授权的全局工具链任务中维护四客户端配置。
  全面更新评估外部能力与本机条件，全量优化加固现有实现，
  通过具体提案、用户批准、事实核验和分层验收完成变更。
---

# fleet-evolve 维护规程

本技能为**上游配置仓库专属维护规程**，仅留本仓库使用，不向四端普通项目宿主目录分发。通用课题项目的推导、求解器实现和文档修订使用 `cae-harness`，不能借此修改宿主机配置或长期模型推荐。

先核对任务授权与写入范围，再用 `scripts/fleet_state.py status` 读取工作区身份和覆盖核心脚本、安装脚本、钩子、规则、技能与测试套件的 `core_sha256` 状态锁。工作区或父目录同时包含 `install.py` 与 `template/user-guard/plugin.json` 时识别为 `workspace_mode: upstream_config_repo`；在通用目录未指定 `--repo` 调用时返回 `not_upstream_config_repo`（退出码 `2`）。限定文件的实现包只完成包内工作，不调用本编排器或写入全局状态。

## 公理化元更新边界（反身隔离与禁止自改代码）

依据 `cae-axioms` 第 2E 层经验观测与反身隔离原则（对应状态机 `--profile core`），本自更新模块遵循单向无环分工，严格分离只读探针提案与主体代码修改：

1. **允许常驻于自更新层的职责**：纯只读四端四值协议与模式能力探针（`install.py --audit-upgrade` 输出 `capability_matrix` 与双轨 `evolution_signals`）、元配置数据层提案（`fleet_profile.json` 公共基线与不进 Git 的 `fleet_profile.local.json` 本机覆盖）、只读工程改造工单与 `docs/workflow-guide.md` 模式指南漂移提醒。
2. **禁止自改写主体代码层**：自更新过程严禁未经明确工程立项与用户审定而静默修改 `install.py`、钩子脚本、`cae_harness.py`、代理规格、`fleet_state.py` 或公理校验核；核心代码演进须走独立开发、全量离线回归与用户批准。
3. **证据等级封顶与防虚报验证**：工具链生态属于反身系统（`reflexive_ecology`），任何基于 `--help` 文本匹配的信号仅记为 `detected_heuristic`，绝不冒充已实测验证（`supported_verified`）；自更新审计结论在公理语义下最高封顶 `VERIFIED_NO_T`。

## 维护模式与单一配置来源

| 模式 | 要完成的工作 | 边界 |
| --- | --- | --- |
| `full`（全面更新） | 消费前置探针产出的四端能力矩阵与 `evolution_signals`，收集官方更新和本机记录，核对客户端协议、模型能力、模式指南同步与额度类型，提出角色与基线提案。 | 提交具体方案，由用户决定后才实施数据更新、工程改造或同步。 |
| `hygiene`（全量优化） | 基于已审定配置修正代码及钩子问题，优先将纠错下沉为单测与守卫并删薄已被守住的文字规则，完成事实核对、脱敏与回归。 | 不自动升级外部工具，不自行改变长期推荐或运行阈值。 |
| `audit`（只读巡检） | 核对配置漂移、四端能力矩阵、20 项运维建议码与演进信号、供应商卡片、配额冷却和二进制接口（ABI）风险。 | 不安装、不升级、不刷新缓存、不改变状态，输出报告即结束。 |

[fleet_profile.json](../cae-harness/fleet_profile.json) 是公共角色、基线与运行阈值的唯一配置来源，集中维护五个角色槽位、`native_agent_profiles`、`runtime_tunables`、`client_capability_baselines`、`subscription_matrix` 与 `capability_ledger`。本机私有卡片、个人启停与已测覆盖单独存放于不进 Git 的同级 `fleet_profile.local.json`（`hook_safety` 上限只紧不松，安装器同步时自动保留）。常驻文档不散布时期性模型名、静态日期和运行阈值。测试可用 `CAE_FLEET_PROFILE` 与 `CAE_FLEET_PROFILE_LOCAL` 指向隔离配置。

## 前置探针与第一道门：四端协议评估与启停决策

`full` 先消费 `install.py --audit-upgrade` 输出的 `capability_matrix`、`summary.evaluated_clients`、`summary.skipped_clients` 与双轨信号（运维阻断 `recommended_actions` 与演进提示 `evolution_signals`），再按四个独立维度逐项盘点并提审：

1. **四端客户端协议与模式基线**：对照 `client_capability_baselines` 核查 Antigravity（含 `agy plugin validate --strict` 真校验）、Codex、Claude Code、DeepSeek Harness（区分 `native_file_sandbox`、`no_lifecycle_hooks` 与 `detected_heuristic`）与 CC Switch 的本地版本。同步核对新能力信号、`deferred_or_excluded_capabilities` 豁免项及 `docs/workflow-guide.md` 模式指南覆盖缺口。
2. **Windows 与 WSL2 双端**：依据 `cross_side_status` 与 `wsl_probe`，检测到对侧客户端或配置时分别核查与预览。
3. **各客户端内生代理维度**：在 `native_agent_profiles` 与 `template/_shared/agents_spec.json` 中独立评估主会话默认模型与挡位、原生模式清单、内生子代理机制与平台只读硬化字段。
4. **跨端协同维度（`cae-harness`）**：独立评估五个角色槽位、`subscription_matrix`、`runtime_tunables`、持久化无头会话及 `--isolation` 各端支持边界。

评估结果交用户在审批节点决定启停，写入 `subscription_matrix` 或本机 `fleet_profile.local.json`，并按两类正交场景划分角色归属：① **无确定性验证器时的审慎立论与拒答边界**（用于未定论理论总控、论文定稿与正向推导）；② **有确定性验证器约束时的隔离实现与反例排查吞吐**（用于受 `--write-scope` 与 `--verify-cmd` 约束的实现流、并行编码流与反例审查流）。联网刷新与本机实测日期分别写入 `capability_ledger`。

第二道离线复查门禁、三源压缩恢复与三端单入口钩子（配合 DSH 原生文件沙箱与外部快照）统一守卫，操作细则见 [cae-harness/SKILL.md](../cae-harness/SKILL.md)。

## 四类必须经用户审批的节点

以下事项先提出具体方案，获批前不实施对应动作：

1. 生成或调整客户端、模型与推理强度推荐矩阵，以及 `runtime_tunables`。
2. 写入宿主机全局配置目录或切换主会话客户端（展示完整目标路径、保留方式、安装只读预览清单及数据库备份方案）。
3. ABI 强耦合升级（含编译型科学计算包的系统级 Python 跨次版本、CUDA 跨大版本和 WSL 跨 LTS 发行版升级）。
4. 执行 `git push` 或发布新 Git 标签与 GitHub Release。

### 发版、标签与外部公共标识核验

`fleet_state.py status` 提供本地 `release_sync` 状态，版本以 `template/user-guard/plugin.json` 为准。已经发布的标签和版本节保留原样。只有获准发新版本时才推进版本锚点。公开发布分两阶段：先经批准推送 `main` 并核对远端跨平台 CI、徽章及仓库 `About`，然后按审批创建推送 `V<version>` 标签、发布 GitHub Release 并核对 Zenodo Concept DOI 与版本归档。

在 Codex 钩子外准备短时生产预检时，使用已安装的脚本和隔离 Python。例如，建标前执行以下只做预检的命令：

```powershell
$gate = "$HOME/.codex/skills/cae-harness/scripts/release_gate.py"
python -I -B -X utf8 "$gate" check --repo . --tag V<X.Y.Z> --stage tag_create
```

预检须对同一 `origin/main` 的 `ci.yml` 与当前提交核对必选作业和分页。`--prepare-hook` 成功时在本端受保护状态区生成 120 秒有效的回执。若网络失败后重新授权，在新授权后按当前阶段重新预检；本地已有正确标签时可用 `push_tag`，创建 Release 前可用 `release_create`。钩子核对阶段、对象、工作流运行、时效和当前状态后处理一次性额度。预检成功不授予推送或发布权限。

## 探测、实现与验证

常用只读探测入口：

```powershell
python -B -X utf8 install.py --probe-apps
python -B -X utf8 install.py --audit-upgrade
python -B -X utf8 template/user-guard/skills/cae-harness/scripts/cae_harness.py discover-models
```

### 标准元更新闭环工作流

固化四步顶层元更新流程：
1. **本地深度探测**：运行 `template/user-guard/skills/cae-harness/scripts/cae_harness.py discover-models` 与 `install.py --probe-apps`（只读扫描四端本机真实模型表、CLI 版本与新特性信号）；
2. **联网事实核验**：由主控通过 `search_web` 核对四家官方 Release Notes、最新旗舰模型、新协议与新配置 schema（严禁依赖模型幻觉臆造参数）；
3. **原生提问卡确认**：调用 1 次原生提问卡（`AskUserQuestion` / 交互审批节点）呈报检测结果与配置建议，等待用户决策确认；
4. **单向编译落盘**：经确认后，单向编译并原子刷新 `fleet_profile(.local).json`、四端主配置文件、子代理卡片及钩子策略文件，杜绝静默改写或多余重跑。

重要文档按需经兼容后端做 `clean_room` 盲读、主会话整篇精炼重写、源码事实与公开脱敏校核。文件采用 UTF-8 无 BOM 和 LF；两份 `AGENTS.md` 各自严格小于 `16,000 B`。公开文档禁含真实用户名、内网 IP、具体硬件型号、凭据、账号精确账单指纹或会话唯一标识。验收严禁放宽容差、守恒残差与收敛阶判据，严禁删改断言或将局部补测冒充全量回归通过：

```powershell
python -B -X utf8 template/user-guard/skills/cae-harness/scripts/cae_harness.py check-grounding --target . --strict --doc-hygiene
python -B -X utf8 -m unittest tests.test_e2e_integration
python -B -X utf8 -m unittest discover -s tests -p "test_*.py" -v
```

本机已装 `agy` 时配合 `agy plugin validate --strict template/user-guard` 校验清单。

### 宿主机客户端升级核验纪律

获用户授权升级宿主机客户端或工具链二进制时，执行四条硬核验：

1. **读完发行说明再选包与隔离部署**：下载前必读上游 release notes 与完整资产列表；含配套守护进程或资源目录的多文件分发包（如 `codex-package`）须部署至独立根目录（如 `~/.local/share/<pkg>/`），严禁混压进共享 `~/.local/`。
2. **禁止假阳性冒烟代替启动验收**：交互界面或守护进程类命令行工具禁止仅以 `--version`、`login status` 或非交互管道退出作为验收依据，须在真实伪终端（POSIX 伪终端或 Windows ConPTY）下实测启动且无包校验或路径逃逸报错。
3. **按序收尾且最小化用户干预**：仅将浏览器 OAuth 授权与交互式钩子信任留给用户本人；增量补同步默认模型时先确认模型目录缓存已就绪，并由代理直接附 `--skip-test` 执行，避免拖慢用户终端。
4. **双侧一致性与如实披露**：分别核验 Windows 与 WSL2 目录布局、体检告警及超基线数据库 schema；任何权限回退或未实测边界须明示，严禁隐瞒或以帮助命令冒充启动通过。

## 提案、同步与重启复核

触及审批节点时，用 `fleet_state.py propose` 登记方案。全局安装先执行 `install.py --dry-run --yes` 后再按获批范围同步，并用 `--audit-upgrade` 读取 `summary.all_aligned` 与 `summary.evolution_signals`。主会话重启后依次执行 `record-pass1`、`verify-pass2` 和 `clear --verified --readback-done`。最后一步先在进程内核对文档，再用两个独立子进程核验公理静态门禁；缺少资源或核验失败时回执给出已完成检查和失败原因，不确认冷读完成。

```powershell
python -B -X utf8 template/user-guard/skills/fleet-evolve/scripts/fleet_state.py --repo "<上游根目录>" status
python -B -X utf8 template/user-guard/skills/fleet-evolve/scripts/fleet_state.py --repo "<上游根目录>" propose --session-id "<当前会话标识>" --summary "<待审具体方案>"
python -B -X utf8 template/user-guard/skills/fleet-evolve/scripts/fleet_state.py --repo "<上游根目录>" approve --session-id "<当前会话标识>"
python -B -X utf8 template/user-guard/skills/fleet-evolve/scripts/fleet_state.py --repo "<上游根目录>" record-pass1 --session-id "<当前会话标识>" --target-master "<目标客户端>"
python -B -X utf8 template/user-guard/skills/fleet-evolve/scripts/fleet_state.py --repo "<上游根目录>" verify-pass2 --session-id "<重启后会话标识>"
python -B -X utf8 template/user-guard/skills/fleet-evolve/scripts/fleet_state.py --repo "<上游根目录>" clear --verified --readback-done --session-id "<重启后会话标识>"
```

最终汇报 Git 状态与实际修改范围，分别说明配置或文档已完成、离线检查已通过、本机实际环境实测已通过；仅列当前目标环境和核心验证链路的未验证项。
