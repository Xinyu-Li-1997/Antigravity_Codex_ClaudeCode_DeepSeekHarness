# 仓库总纲与八项基本规范

本文件为 `Antigravity_Codex_ClaudeCode_DeepSeekHarness` 的唯一顶层架构总纲。任何功能新增、代码精简、客户端适配、公理词表修订或文档更新，均须满足以下八项基本规范，并由单向总控核验器（`python -B -X utf8 install.py --verify-charter`）在本地与持续集成环境中自动检查。

## 一、运行基线与单向依赖边界（规范 1）

1. 全部运行期与维护脚本统一基于 **Python 3.14+ 纯标准库**（零第三方依赖，直接采用内置 `compression.zstd`、`sqlite3`、`tomllib`，由抽象语法树递归核查所有 `.py` 文件的外部导入）；形式化公理核验配套固定版本 **Lean 4.36.0** 内置 `Init` 核心。
2. 仓库遵循单仓双域与严格单向依赖，由抽象语法树静态校验：
   - `runtime/l0_core` 仅依赖 Python 标准库；
   - `runtime/l1_continuity`、`runtime/history`、`runtime/l2_interop` 与 `runtime/axioms` 仅依赖 `l0_core` 与标准库，彼此之间严禁交叉导入；
   - `runtime/l3_meta`（含 `deploy.py`、`evolve.py`、`charter_check.py`）与 `install.py` 位于顶层，仅以文件打包或独立子进程方式对接 `axioms`，任何下层模块严禁反向导入 `l3_meta`。
3. 核验与只读审计命令不得在仓库内写入 `__pycache__`。

## 二、四客户端对称主控与命令行预设约定（规范 2）

1. Antigravity、Codex、Claude Code 与 DeepSeek Harness 均可独立主持课题；用户未点名他端时默认静默使用本端原生能力与原生沙箱。
2. `install.py` 提供 `--probe-apps`、`--audit-upgrade`、`--full-scan`（含 `--offline`、`--local-only`）、`--verify-charter`、`--export-panorama`（含 `--check`）、`--runtime-only`、`--dry-run` 与 `--uninstall`。
3. `peer_agent.py` 提供 `--card`（离线 HTML 临时选型卡，标准输出严格小于 200 字节）、`--discover` 与 `review`、`clean`、`work`、`interactive` 四种预设；`--dry-run` 与交互模式严禁阻塞等待标准输入管道；鉴于 DSH 当前命令行不支持禁用技能，对 `dsh` 调用无技能 `clean` 预设（含无头与前台模式）必须显式报错拒绝，并在离线选型卡中置灰禁用；DSH 默认 `--dsh-auth auto` 只读识别 `cordis.patch.yml` 认证方式并通过临时 `--patch` 文件传参。
4. 规则源模板采用非 Markdown 后缀 [global_rules.tmpl](template/rules/global_rules.tmpl)（禁止存放 `template/rules/AGENTS.md`，全仓所有 `.md` 文件禁止包含未渲染的 `<!-- @client`、`@platform` 或 `@mode` 条件块）；`template/skills/` 下全部子目录必须与四项受管技能（`cae-interop`、`cae-history`、`cae-writing`、`cae-axioms`）严格一一对应，禁止保留未分发的冗余技能目录。安装渲染期按 4 客户端 × 2 平台 × 2 安装模式（`full` 与 `--runtime-only`）分别展开，四端全局规则严禁硬编码客户端斜杠命令列举，严禁跨端专属标识混用，且 `--runtime-only` 模式下不得残留 `cae-writing` 或 `cae-axioms` 引用。
5. 连续性钩子（`L1`）不注册 `PreToolUse`，采用单遍增量转录游标，专注精炼用户原话记录、压缩静默恢复与进程隔离的历史归档触发（DSH 不分发外部钩子与代理卡片）。在注入与续接策略上，Antigravity 仅在新 `CHECKPOINT` 压缩恢复、任务清单全部完成或规划审查收尾前单次注入核对提示（执行中途不重复干扰），Codex 与 Claude 常规提问零额外注入以保护缓存，无清单重度回合（`>=20` 步工具、多轮会话且本轮尚未执行收尾注入）触发单次去重 `Stop` 核对，三端均支持空回复提醒，Antigravity `Stop` 额外支持末尾悬空冒号、`<GRILL_ME>` 轮次未调用 `ask_question` 及句尾悬空选项引出的单次去重续接。

## 三、版本与适配核查、CC Switch 诊断及模型建议（规范 3）

1. `runtime/l3_meta/evolve.py`（入口 `install.py --full-scan`）稳定输出原始探测汇总（`summary`、`environments`、`releases`）及六项核心只读核查板块：
   - `version_comparisons` 按客户端和平台区分命令行、桌面端与编辑器扩展，使用对应的公开版本来源。多个命令行副本分别保留探测结果，未获得扩展市场版本时不得以命令行版本替代。支持 `--offline` 与 `--local-only`。
   - `cc_switch_audit`：纯只读临时 SQLite 副本诊断 `cc-switch.db` 架构版本、多端卡片、已启用提示词覆盖风险、旧技能残留及 Claude 与 Codex 卡片模型不一致告警，绝不改写数据库或输出密钥；
   - `agent_config_audit`：纯只读核查四客户端模型、推理挡位、自动压缩窗口余量、单次输出上限、槽位完整度及双侧 Claude、Codex 配置一致性；
   - `adaptation_audit`：探测已装客户端 `--help` 输出，检查本仓所依赖核心参数的兼容性断层（`breaking_flag_changes`）及上游新特性信号（`new_capability_signals`）；
   - `llm_recommendations`：对照本机目录、CC Switch 卡片与官方模型文档（遵循 `excluded_vendors` 与退役模式过滤），生成待用户审定的模型更新建议（`requires_user_approval: true`，严禁未经批准自动改写 `fleet_profile.json`）；
   - `upgrade_audit` 按指定客户端和安装模式只读核对内容差异、缺失文件及待清理的旧版文件。

## 四、受控术语公理核验、双层活档案边界与 Lean 4.36.0 单源同步（规范 4）

1. `template/skills/cae-axioms/lexicon/` 维护五级语法词类表 `grammar_core.json` 与核心种子概念 `concepts.jsonl`（每条现役概念附带声明式 `lean_sig`，结构内容摘要 `cid = h_<12hex>` 不纳入自然语言词面字符串）。
2. `L0` 形式逻辑层零具体算术载体污染（禁止 `int`、`nat` 或 `bool` 绑定及缺失绑定，且 `GeneratedLexicon.lean` 中零 `L0` 概念含 `Int`、`Nat` 或缺失导出）；`L0` 与 `L1` 严禁混入物理或经验建模假设 `H`，`L1` 通用概念建立在多态有序值域而非硬编码 `Int` 之上，`L1.Int` 置于 `L1` 末尾且不作为任何上位或同层概念的依赖项；`L2H` 与 `L2E` 互不引用；上游公共词表、案例库与专栏严禁混入具体课题路径、提交哈希与批次号；所有非原始有效概念的中文定义句须 100% 通过无剩余封闭切分且全部声明参数与约束变元真实受绑；多义词须具备非空消歧说明。
3. `lean/GeneratedLexicon.lean` 必须由 `concepts.jsonl` 声明式 `lean_sig` 单源确定性导出，与 `CoreSignatures.lean`、`CaseWitnesses.lean`（及按需指定的外部 `--target` 课题模块）一并经固定版本 **Lean 4.36.0**（精确版本匹配，宿主缺少 Lean 或任一内置模块未通过重放时规范 4 必须判定不通过）与 `KernelAudit.lean` 执行真实内核重放，确保零自定义全局公理、零隐式或类型类参数、结构体零孤立死字段、公开定理零冗余未使用前提、全部假设结构体具备公开零前提 `Nonempty` 实例，并按十四级防早绑开放端口演绎子层（`L0.1–L0.3`、`L1.1–L1.4`、`L2H.1–L2H.3`、`L2E.1–L2E.4`）核验词表声明依赖及 `CoreSignatures.lean` 内部依赖与内核 `decl_used_constants` 单向一致；交互式离线全貌页 `docs/assets/axiom-machine-panorama.html` 与配套极简结构图 `docs/assets/axiom-machine-panorama.svg` 必须由 `cae_axioms.py export-panorama` 同源确定性导出（零外部网络资源引用），并由 `export-panorama --check` 纳入规范 4 同步核查。
4. `template/skills/cae-axioms/cases/packs/` 按 `L0`、`L1`、`L2H`、`L2E` 维护八大机制分册（Schema v2 五元分类：`positive`、`counterexample`、`fallacy`、`paradox`、`carrier_erratum`），由 `cae_axioms.py export-cases` 单源编译为紧凑分发文件 `cases/cases.jsonl`（公共基线不少于 24 条，联合核验同目录可选本地扩展 `cases.local.jsonl`），单向绑定词表 `cid` 与内置三模块经内核重放确认的公开定理名，满足层级单向偏序与依赖无环性；配套匿名化专题专栏 `docs/axiom-column/` 须通过 `cae_axioms.py verify-column` 的外键、分类、书面语与脱敏检查。每个公共案例在专题表中各出现一次，类别、专属字段、分册与所引定理须与案例库相符。升级与卸载按清单保护个人扩展。
5. 带类型相继式推导图与声明式有限反模型核验：`runtime/axioms/sequent_engine.py` 以纯函数方式提供端口 α-全等拼装、定义域限定前提校验、保守定义无环性与存在唯一性检查、词表概念引用与跨层越界校验（`concept_cids`）、前提赤字清算（$\Delta_{\mathrm{deficit}} = \Gamma_{\mathrm{actual}} \setminus \Gamma_{\mathrm{claimed}}$）、降格相继式生成、声明式有限模型求值（严格限定于 `declared_finite_model` 作用域）及对象级 Lean 4.36.0 `KernelAudit.lean` 绑定与层级常量越界审计（支持 `builtin_lean_theorem` 内置定理直绑与 `lean_file` 外部定理文件），并由 `cae_axioms.py` 暴露 `check-ir`（含 `--self-test`）与 `export-packet` 子命令；不引入任何 S0–S4 票据审批状态机，且由 `install.py --verify-charter` 强制运行 `check-ir --self-test` 校验。
6. 双层活档案按需重整命令隔离：`runtime/axioms/cae_axioms.py audit-anchors --help` 必须暴露 `--file` 与 `--repo-root` 核验参数，`runtime/history/cae_history.py since --help` 必须暴露 `--after`、`--until`、`--cwd` 与 `--with-user-turns`（严格只读、拒绝 WAL 未恢复索引、以 `mode=ro&immutable=1` 打开独立快照、不建写锁、不触发同步或索引重建），二者维持零交叉导入。

## 五、规范书面语体与已退役资产零残留（规范 5）

全仓活跃源码、词表、技能说明、规则与架构图须遵循规范学术与工程书面语，严禁混入自造包装词、互联网管理套话、俚俗口语与生硬直译词（如“硬契约”“唯一真源”“对等工兵”“指定异端”“薄入口”），且不得残留已删除旧模块与旧分册（如 `isolated/`、`ccswitch_admin.py`、`status_guard.py`、`handoff_gate.py`、`coverage_gate.py`、`release_gate.py`、`axiom_gate.py`、`axiom_kernel.py`、`DissipationGeneric`、`layer2m`）的现役引用。

## 六、文档链接与双域单源全貌资产一致性（规范 6）

1. 全仓所有 Markdown 文档（含 `.timestamps/` 历史凭证说明）的相对文件链接、内联图片引用与章节标题锚点必须 100% 指向真实存在的目标。
2. `docs/assets/` 严格仅维护双域单源确定性导出的 4 份全貌资产，即 `runtime-architecture-panorama.{html,svg}` 与 `axiom-machine-panorama.{html,svg}`，禁止存放未经单源锁定的手绘架构图。两份 HTML 须零外部网络资源引用且互相链接，两份 SVG 与 `install.py --export-panorama --check` 及 `cae_axioms.py export-panorama --check` 保持一致。仓库内全部 `.svg` 文件（含双域自动生成框图与插件图标 `template/user-guard/assets/logo.svg`）必须为合法 XML、具备有效有限正数 `viewBox`、不含 `<text>` 前导空格缩进且零退役词残留。

## 七、版本唯一基准与资产许可双向一致（规范 7）

1. 版本号以 `template/user-guard/plugin.json` 为唯一基准文件，与 `CHANGELOG.md`、`CITATION.cff` 保持一致。
2. `asset-licenses.json` 必须与仓库内全部非源码受管文件双向完全一致（零漏登、零过时项）；`template/` 目录内严禁遗留私有 `fleet_profile.local.json`。

## 八、隐私脱敏与审批边界（规范 8）

1. 仓库受管文本文件（含 `.timestamps/` 历史凭证说明与清单）严禁包含本机真实用户名路径、私钥块或真实密钥凭据。
2. 写入宿主机全局目录、调整 `fleet_profile.json` 模型配置表、升级宿主外部工具链、调整定时任务以及 `git push` 或创建发布标签，均须先获用户明确批准。

## 唯一总控核验命令

```powershell
python -B -X utf8 install.py --verify-charter
```
