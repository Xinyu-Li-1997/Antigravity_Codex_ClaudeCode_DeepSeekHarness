# 多客户端工程配置仓库维护说明

本仓库 `Antigravity_Codex_ClaudeCode_DeepSeekHarness` 统一维护面向科学计算、CAE 与工程研发的四客户端配置（Antigravity、Codex、Claude Code、DeepSeek Harness）。全部运行期脚本基于**单一基线 Python 3.14+ 纯标准库**（零第三方 pip 依赖，直接复用内置 `compression.zstd`、`sqlite3`、`tomllib`），形式化公理核验配套固定版本 **Lean 4.36.0** 内置 `Init` 核心。日常课题使用分发至用户主目录的配置，不向课题仓库复制上游模板。

## 单仓双域与严格单向依赖

仓库划分为**运行域（`runtime/l0_core`、`l1_continuity`、`history`、`l2_interop`、`l3_meta` 与 `install.py`）**与**科研域（`runtime/axioms`、`template/skills/cae-axioms` 与 `template/skills/cae-writing`）**，由 `tests/test_l3_meta_install.py` 的 AST 导入边界测试强制校验单向依赖：

| 模块层级 | 目录与职责 | 依赖边界 |
| --- | --- | --- |
| **L0 基础核心** | `runtime/l0_core/core.py`：路径与重解析点安全（保留 OneDrive、Cloud 与 WOF 合法标签）、原子写入、文件锁、有界 LF JSONL 与配置深合并 | 仅依赖 Python 3.14 标准库 |
| **L1 连续性钩子** | `runtime/l1_continuity/`：`uguard_hook.py`、`transcript.py`、`recovery.py`、`handoff.py`。无 `PreToolUse` 与自然语言启发式拦截正则，仅做原话记录、压缩静默恢复、确定性未完成回复续接（含 Antigravity 末尾悬空冒号、`<GRILL_ME>` 轮次未调用 `ask_question` 及句尾悬空选项引出的单次去重续接）与进程隔离的历史归档触发 | 仅依赖 L0 与标准库，严禁导入 `history`、`axioms`、L2 或 L3 |
| **独立云盘历史** | `runtime/history/`（分发为 `cae-history`）：面向个人云盘的轻量历史归档、本地 FTS5 全文检索、严格只读时间窗口增量盘点（`since`）、Python 3.14 `compression.zstd` 解压、虚拟盘安全原子覆写、只读离线原因诊断（`offline_reason`）与定时补扫 | 仅依赖 L0 与标准库，与 L1 彼此独立 |
| **L2 跨端协作** | `runtime/l2_interop/`（分发为 `cae-interop`）：`catalog.py`（纯只读 CC Switch 识别）、`select_card.py`（零上下文离线 HTML 选型卡，标准输出 `<200` 字节）、`peer_agent.py`（跨端调用、回执写入与进程树超时回收） | 可调用 L0 与标准库，严禁导入 `axioms` 或 L3 |
| **受控术语公理核验** | `runtime/axioms/`、`template/skills/cae-axioms/`（分发为 `cae-axioms`）与 `docs/axiom-column/`：与仓库运行域解耦的三维单向无环公理图（13 学科扇区 × 4 贯穿底线、纯正 `P/D/T/H` 四类、11 扇区全域防倒灌、纵轴单向 `topo_depth`、四态逻辑与爆炸原理阻断、晚绑定求积载体与 $C^0$ 错开参考空间）、带类型相继式推导图与前提赤字演算核（`sequent_engine.py`，`check-ir` 含 `concept_cids`、`logic_root_only`、`pure_math_only` 与 `allowed_hypotheses` 及常驻爆炸拦截，`export-packet` 为独立导出子命令）、平铺 Schema v2 五元十分册机制案例库（`cases/packs/01..10_*.jsonl` 单源编译为 `cases/cases.jsonl`，联检可选 `cases.local.jsonl`）、参考手册符号核验（`verify-references`）、文稿前提与反例作用域核对（`audit-doc`）、课题四节活档案核验（`audit-anchors`）、10 篇专栏外键与脱敏核验（`verify-column`）、离线交互三维可拖动全貌图导出（`export-panorama`，默认全收起 13 宏簇、支持一键回到初始视角、逻辑/参数边分离与单节点逻辑锥展开折叠），以及三内置模块（`CoreSignatures`、`GeneratedLexicon`、`CaseWitnesses`）与外部 `--target` 的 Lean 4.36.0 `KernelAudit` 内核重放 | 仅依赖 L0 与标准库，与 L1、L2、history 彼此隔离 |
| **L3 装配分发、版本核查与单向总控** | `runtime/l3_meta/`（`probe.py`、`render.py`、`deploy.py`、`evolve.py`、`charter_check.py`）、根目录 `CHARTER.md` 与统一入口脚本 `install.py`、`install.ps1`、`install.sh`：动态生成代理卡片、四端原子部署、双侧环境与版本核查及八项单向总控核验 | 可调用 L0 至 L2，仅以文件分发或独立子进程方式对接 `axioms` |

## 四客户端分发内容与保护约定

| 客户端 | 目标目录 | 分发与保护边界 |
| --- | --- | --- |
| `antigravity` | `~/.gemini/config/plugins/user-guard` | 插件清单、规则、`agents/*.md`、3 事件连续性钩子与 4 项技能；不修改 `~/.gemini/GEMINI.md` |
| `codex` | `~/.codex` | 按受管区段合并 `AGENTS.md`、`agents/*.toml`、4 事件连续性钩子、`config.toml` 非破坏性补齐与 4 项技能 |
| `claude` | `~/.claude` | 按受管区段合并 `CLAUDE.md`、`agents/*.md`、4 事件连续性钩子（清除旧 `PreToolUse` 并保留供应商配置）与 4 项技能 |
| `dsh` | `~/.dsh` | 按受管区段合并 `AGENTS.md` 与 4 项技能，不注册外部钩子，不触碰 `.credentials.yaml` |

- 升级与卸载须保留受管标记外的原文、个人钩子、`fleet_profile.local.json`、其他自建文件及 `*.local.*` 扩展。迁移和删除只依据已知清单。合并规则与恢复步骤见[架构与运维参考](docs/architecture-and-hooks.md#配置合并备份和恢复)。
- 云盘同步工具应忽略 `.gemini/`、`.codex/`、`.claude/`、`.dsh/`、`.git/`、`.agents/subagent_receipts/`、`state/receipts/` 与 `.integration-evidence/`。

## 本地验收命令

Windows 运行 `.\install.ps1`，WSL 与 Linux 可运行 `bash ./install.sh`。以下 Python 示例使用独立的 `python3.14` 命令，末三行 Windows 命令使用 `.\install.ps1`。总纲核验和默认安装自测均需 Lean 4.36.0，精简安装也执行完整自测。Windows 默认联动 WSL，分侧验收使用 `--local-only`。保持预演、安装、扫描和审计的客户端与安装模式一致。

```powershell
python3.14 -B -X utf8 install.py --verify-charter
python3.14 -B -X utf8 install.py --export-panorama --check
python3.14 -B -X utf8 runtime/axioms/cae_axioms.py verify
python3.14 -B -X utf8 runtime/axioms/cae_axioms.py verify-cases
python3.14 -B -X utf8 runtime/axioms/cae_axioms.py verify-references
python3.14 -B -X utf8 runtime/axioms/cae_axioms.py export-lean --check
python3.14 -B -X utf8 runtime/axioms/cae_axioms.py export-cases --check
python3.14 -B -X utf8 runtime/axioms/cae_axioms.py verify-column
python3.14 -B -X utf8 runtime/axioms/cae_axioms.py check-ir --self-test
python3.14 -B -X utf8 runtime/axioms/cae_axioms.py export-panorama --check
python3.14 -B -X utf8 runtime/axioms/cae_axioms.py audit-lean --run-lean
python3.14 -B -X utf8 -m unittest discover -s tests -v
.\install.ps1 --full-scan
.\install.ps1 --audit-upgrade
.\install.ps1 --app all --dry-run --yes
```

## 上游环境与版本全量核查

运行 `python3.14 -B -X utf8 install.py --full-scan`（离线或仅查本侧时可附加 `--offline --local-only`），除附带 `summary`、`environments` 与 `releases` 原始探测数据外，只读输出以下六项核心核查板块：

1. `version_comparisons` 按可取得的官方来源比较命令行、桌面应用、编辑器扩展及 CC Switch 版本。扩展按平台查对应市场，未核实的版本标为 `unknown`。核对 `summary.multiple_cli_installations` 中的多副本提示。
2. `cc_switch_audit`：经临时 SQLite 只读副本核查 `cc-switch.db` 架构版本、各端卡片数量、已启用提示词覆盖风险、旧版 `cae-harness` 残留及 Claude 与 Codex 卡片参数差异告警，绝不改写数据库或输出密钥。
3. `agent_config_audit`：只读核查四客户端模型、推理挡位（含 DeepSeek 将 `xhigh` 向下映射为 `high` 的告警）、自动压缩窗口余量、自定义模型输出上限、模型槽位完整度与双侧 Claude、Codex 配置一致性。
4. `adaptation_audit`：探测各已装客户端命令行 `--help` 输出，检查核心参数兼容性断层（`breaking_flag_changes`）与上游新特性信号（`new_capability_signals`）。
5. `llm_recommendations`：对照本机模型目录、CC Switch 卡片与官方模型文档（遵循 `excluded_vendors` 与退役模式过滤），生成待用户审定的模型更新建议（声明 `requires_user_approval: true`，严禁未经批准改写 `fleet_profile.json`）。
6. `upgrade_audit`：零写入核对四客户端受管目录的文件差异、缺失项与待清理遗留项。

## 公理机器自顶向下维护规程

扩展或修订 `cae-axioms` 形式化体系时，严格按“大逻辑层 → 次逻辑层 → 表达与双域全景单源重导出”三步自顶向下推进，避免下游返工：

1. **大逻辑层（定扇区、单向序、互斥与断口，先过 `verify` 稳定上游 `cid`）**：先划定无争议基本学科扇区（`facets`）、纵轴严格单向拓扑序（$\mathrm{topo\_depth}(u) < \mathrm{topo\_depth}(v)$，前提永不回环为推论，物理与随机分析公设严禁反向依赖有限机器算术或离散求积载体）、互斥爆炸前提对（`mutex_hypotheses`）与认识论不完备断口（`epistemic_gaps`），先行通过 `cae_axioms.py verify` 确认词表切分、受绑变元与上游内容寻址摘要 `cid` 稳定，严禁在下游定理或文档编写中途反复搅动上游标识。
2. **次逻辑层（跨结构真实耦合定理、非退化见证与本端只读反空洞审查）**：在 `CoreSignatures.lean` 与 `CaseWitnesses.lean` 中构建跨承载结构真实耦合的定理（严禁无共享项的笛卡尔积并置，严禁将目标结论直接前置写入结构体字段或跳过中间点前提）及非退化构造性见证；完成 `export-lean`、`export-cases` 与固定版本 Lean 4.36.0 `audit-lean --run-lean` 内核重放后，派发本端只读子代理（`readonly-auditor`、`readonly-collaborator`）专项审查“结论前置、未消费中间前提、跨类型脱钩与退化伪见证”，由主会话回源核对精确行号（R6）修正。
3. **表达与双域全景单源重导出**：回源核对参考手册（`references/01..04-*.md`）、专题专栏（`docs/axiom-column/00..09-*.md`）与顶层文档中的 Lean 定理名、规模计数及书面语体（`verify-column`、`verify-cases`），最后按单源次序重导出三维公理交互全貌（`cae_axioms.py export-panorama`）与运行域架构全貌（`install.py --export-panorama`）并通过 `--check` 同步校验。

## 封版前四阶按需审校规程

日常研发仅依赖“总纲静态核验”与“单测与内核重放”两阶全自动校验，不设运行期自然语言拦截钩子。仅在重要版本封版提交前，按“总纲静态核验 → 单测与内核重放 → 架构前提与单源审查 → 语体终校与双侧实机验收”单向次序按文件隔离分工执行全仓独立审校，确认前阶通过后再进入下一阶：

| 审校阶段 | 核查重点 | 触发时机 |
| --- | --- | --- |
| **总纲静态核验** | 运行 `install.py --verify-charter`，核查 AST 单向依赖边界、`template/skills/` 目录与四项受管技能一一对应、无未渲染条件块、语体规范以及覆盖 `.timestamps/` 的断链与隐私脱敏检查 | 日常研发与封版必选 |
| **单测与内核重放** | 运行 8 套标准库单元测试、双域 `--export-panorama --check`、`cae_axioms.py verify`、`verify-cases`、`export-lean --check`、`export-cases --check`、`verify-column`、`check-ir --self-test` 与固定版本 Lean 4.36.0 内核重放 | 日常研发与封版必选 |
| **架构前提与单源审查** | 按文件隔离分工审查架构轻量性、外部环境前提显式化（虚拟盘属性、WSL 挂载与外部配置只读边界）、R0 单源去重（同一机制仅在基准文档详述一次，他处链接回指），以及公理层结论前置与退化伪见证反空洞审查 | 重要版本封版前按需触发 |
| **语体终校与双侧实机验收** | 依据 `cae-writing` 书面语基准完成文档终校，重导出双域全貌视图并通过 `--check` 校验，获批后在 Windows 与 WSL 双侧完成部署与 `--audit-upgrade` 实机验收 | 重要版本封版前按需触发 |

写入宿主机全局目录、调整模型配置表、迁移定时任务以及 `git push` 或创建发布标签均须先经用户明确批准。当前版本以 `template/user-guard/plugin.json` 为唯一基准文件，与 `CHANGELOG.md`、`CITATION.cff` 保持一致。
