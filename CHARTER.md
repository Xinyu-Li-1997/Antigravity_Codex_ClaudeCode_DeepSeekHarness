# 仓库总纲与八项基本规范

本文件为 `Antigravity_Codex_ClaudeCode_DeepSeekHarness` 的唯一顶层架构总纲。任何功能新增、代码精简、客户端适配、公理词表修订或文档更新，均须满足以下八项基本规范，并由单向总控核验器（`python -B -X utf8 install.py --verify-charter`）在本地与持续集成环境中自动检查。

## 一、运行基线与单向依赖边界（规范 1）

1. 全部运行期与维护脚本统一基于 **Python 3.14+ 纯标准库**（零第三方依赖，直接采用内置 `compression.zstd`、`sqlite3`、`tomllib`，由抽象语法树递归核查所有 `.py` 文件的外部导入）；形式化公理核验配套固定版本 **Lean 4.36.0** 内置 `Init` 核心。
2. 仓库遵循单仓双域与严格单向依赖，由抽象语法树静态校验：
   - `runtime/l0_core` 仅依赖 Python 标准库（提供路径与重解析点安全判定、原子写入、文件锁、有界 LF JSONL、版本解析，以及全仓复用的只读 SQLite 临时快照 `readonly_sqlite_snapshot` 与标识符转义 `quote_sqlite_ident`）；
   - `runtime/l1_continuity`、`runtime/history`、`runtime/l2_interop` 与 `runtime/axioms` 仅依赖 `l0_core` 与标准库，彼此之间严禁交叉导入；
   - `runtime/l3_meta`（含 `deploy.py`、`evolve.py`、`charter_check.py`）与 `install.py` 位于顶层，仅以文件打包或独立子进程方式对接 `axioms`，任何下层模块严禁反向导入 `l3_meta`。
3. 核验与只读审计命令不得在仓库内写入 `__pycache__`。

## 二、五客户端对称主控与命令行预设约定（规范 2）

1. Antigravity、Codex、Claude Code、DeepSeek Harness 与 OpenCode 均可独立主持课题；用户未点名他端时默认静默使用本端原生能力与原生沙箱。
2. `install.py` 提供 `--probe-apps`、`--audit-upgrade`、`--full-scan`（含 `--offline`、`--local-only`）、`--verify-charter`、`--export-panorama`（含 `--check`）、`--runtime-only`、`--dry-run` 与 `--uninstall`，支持通过 `--app` 指定单个或逗号分隔客户端组合（含 `antigravity` 与短别名 `agy`、`codex`、`claude`、`dsh`、`opencode` 与短别名 `oc`、`all` 及历史兼容别名 `both`）及 `--opencode-home`（默认优先 `OPENCODE_CONFIG_DIR`，POSIX 其次 `$XDG_CONFIG_HOME/opencode`，默认 `~/.config/opencode`；Linux 与 WSL 未安装 OpenCode 时与 DSH 同级安全兼容）。
3. `peer_agent.py` 提供 `--card`（五端离线 HTML 临时选型卡，标准输出严格小于 200 字节）、`--discover`、可选完工确定性自检 `--verify-cmd` 与 `review`、`clean`、`work`、`interactive` 四种预设；`--dry-run` 与交互模式严禁阻塞等待标准输入管道，前台交互模式下若请求客户端无法强制执行的只读或无技能约束须显式报错拒绝；后台调用启动前预写 `running` 占位回执，在 Git 工作区内记录执行前后工作树变更差集 `changed_files`（只读预设检出违规写入时按 `readonly_violation` 判定失败），并在配置了 `--verify-cmd` 时按自检退出码核验可写结果；五客户端无头模式均支持 `clean` 预设（DSH 无头模式经临时 `--patch` 文件禁用 `skill`、`skill-filesystem`、`tool-skill`、`upstream-skills` 四项技能插件，前台 `dsh web` 不支持只读或无技能模式并须显式报错拒绝；OpenCode 无头模式统一启用 `--standalone --format json --archived` 独立进程树防止后台残留，通过默认全拒声明式只读权限代理或临时覆盖层拒绝未授权动作、`*.env` 敏感文件读取、写入、子代理、技能与命令执行，在 `clean` 与 `review` 只读预设下经 `OPENCODE_CONFIG_CONTENT` 自动对全局已配置的外部 `mcp.servers` 注入 `"disabled": true`［`work` 与 `interactive` 原样保留，磁盘原配置不变］，豁免非终态 `retry` 退避并将 HTTP `402` 配额错误归类为已脱敏 `quota_exhausted`，执行后清理无头临时会话）；DSH 默认 `--dsh-auth auto` 只读识别 `cordis.patch.yml` 认证方式并通过临时 `--patch` 文件传参。
4. 规则源模板采用非 Markdown 后缀 [global_rules.tmpl](template/rules/global_rules.tmpl)（禁止存放 `template/rules/AGENTS.md`，全仓所有 `.md` 文件禁止包含未渲染的 `<!-- @client`、`@platform` 或 `@mode` 条件块），实行三层按需上下文预算控制：安装渲染期按 5 客户端 × 2 平台 × 2 安装模式（`full` 与 `--runtime-only`）共 20 种组合分别展开的常驻全局规则 UTF-8 字节数均严格不超过 `2,560` 字节，仓库根目录 `AGENTS.md` 严格不超过 `3,584` 字节，专项领域细则下沉至按需加载技能。`template/skills/` 下全部子目录必须与五项核心受管技能（运行域 `cae-interop`、`cae-history`，科研域 `cae-writing`、`cae-numerical`、`cae-axioms`；完整模式分发全部 5 项，`--runtime-only` 模式仅分发运行域 2 项并在模式切换时精确回收科研域 3 项）严格一一对应，每项受管技能 `SKILL.md` 的 `description` 不超过 `480` 字符（其中 `cae-numerical` 不超过 `240` 字符）且须包含显式负向不触发边界；`template/commands/` 维护五份受管自定义斜杠命令模板（`grill-me.md`、`review.md`、`clean-review.md`、`peer-card.md`、`self-check.md`），定向渲染分发至 OpenCode 与 Claude Code 的 `commands/*.md`，并为 Antigravity 同步渲染带 `disable-model-invocation: true` 的手动斜杠技能 `skills/self-check/SKILL.md`（分发态 `author-inquiry-checklist.md` 与 `self-check` 自动重写仓内相对链接确保零仓外断链）；`template/_shared/agents_spec.json` 单源定义四张本端只读与零先验净室子代理卡片（`readonly-auditor`、`readonly-collaborator`、`readonly-reader`、`readonly-clean`，不生成任何 `peer-*` 跨端包装卡片；Antigravity 卡片统一设置 `subagent: true`、`mainAgent: false`、移除非法 `"finish"` 工具名，且 `readonly-clean.md` 显式声明 `inheritCustomizations: false` 与 `inheritMcp: false`；OpenCode `readonly-clean.md` 显式声明 `skill: deny`；Antigravity `hooks.json` 采用相对插件根路径 `./hooks/uguard_hook.py`，`plugin.json` 描述不超过 `160` 字符且 `suggestedPrompts` 不超过 3 条以符合 `agy plugin validate --strict` 规范）。五端全局规则严禁硬编码客户端斜杠命令列举，严禁五向跨端专属标识混用，且 `--runtime-only` 模式下不得残留 `cae-writing`、`cae-numerical` 或 `cae-axioms` 引用。
5. 连续性钩子（`L1`）不注册 `PreToolUse`，采用单遍增量转录游标，专注精炼用户原话记录（对私钥块、标准 API 令牌与显式口令执行窄域高置信凭据掩码，对内网地址、哈希、公式与代码标识符零误伤）、压缩静默恢复（`.cae/project_anchors.md` 注入与恢复上限对齐为 `2048` 字符）与进程隔离的历史归档触发（DSH 与 OpenCode 采用客户端原生上下文压缩，不注册外部生命周期钩子；DSH 不分发代理卡片，OpenCode 分发带声明式只读权限的 `agents/*.md` 卡片及 `opencode.json` 非破坏性上下文扩展配置）。在注入与续接策略上，严格区分三类触发条件：（a）检测到 `.cae/project_anchors.md` 且本会话尚未注入时，在首次请求前（Antigravity `PreInvocation` 及新会话 `SessionStart`、Codex 与 Claude Code `UserPromptSubmit`）执行首次课题基准单次注入，后续常规提问保持零额外注入以保护前缀缓存；（b）压缩或恢复事件（Codex 与 Claude Code `SessionStart`、Antigravity 新 `CHECKPOINT`）触发历轮原话、课题基准与近期回执的完整静默恢复；（c）Antigravity 任务清单全部完成或规划审查收尾前单次注入核对提示（清单推进中途零重复干扰），三端无清单重度回合（`>=20` 步工具、多轮会话且本轮尚未执行收尾注入）触发单次去重 `Stop` 收尾核对提醒；当单步上下文占用、累计工具步数或压缩次数跨越长会话衰减阈值时，仅在压缩恢复、阶段收尾核对或新用户轮次首次越界时按会话单次去重输出客观交接提示（不在普通 `Stop` 强行触发额外模型轮次）。此外，三端均支持空回复提醒，Antigravity `Stop` 额外支持末尾悬空冒号、`<GRILL_ME>` 轮次未调用 `ask_question` 及句尾悬空选项引出的单次去重续接。
6. 升级与卸载须依据覆盖历代版本的受管资产退役白名单（含四端全部已退役的 `agents/peer-*.{md,toml}`）先备份后清理旧版受管文件与空目录，完整保留受管区段外的用户自定义规则、个人钩子、现役或既有的 `hooks/state/handoff/policy.json`、Antigravity `config.json` 用户显式开关归属（通过 `.user-guard-antigravity.json` 仅回退安装器补入且仍为启用态的条目）、`opencode.json` 用户既有配置（仅对缺失默认项执行非破坏性补齐并通过 `.user-guard-opencode.json` 记录实际新增路径，以便卸载时保留用户原有同值配置及自定义 `mcp`、`providers`）、用户自建 `commands/*.md`（五份受管 `commands/*.md` 携带 `<!-- user-guard:managed-command -->` 受管注释标记，安装与卸载均不覆盖、不误删未带受管标记的同名用户自建命令文件）、`*.local.*` 扩展及其他用户自建文件，禁止以易变概念数、定理数或案例数硬编码约束顶层文档。

## 三、版本与适配核查、CC Switch 诊断及模型建议（规范 3）

1. `runtime/l3_meta/evolve.py`（入口 `install.py --full-scan`）稳定输出原始探测汇总（`summary`、`environments`、`releases`）及六项核心只读核查板块：
   - `version_comparisons` 按客户端和平台区分五客户端命令行（含 OpenCode GitHub 发行源）、桌面端与编辑器扩展，使用对应的公开版本来源。多个命令行副本分别保留探测结果，未获得扩展市场版本时不得以命令行版本替代。支持 `--offline` 与 `--local-only`。
   - `cc_switch_audit`：纯只读临时 SQLite 副本诊断 `cc-switch.db` 架构版本、多端卡片、已启用提示词覆盖风险、旧技能残留及 Claude 与 Codex 卡片模型不一致告警，绝不改写数据库或输出密钥；
   - `agent_config_audit`：纯只读核查五客户端模型、推理挡位、自动压缩窗口余量、`opencode.json` 272K 上下文限流解除状态、单次输出上限、槽位完整度及双侧配置一致性；
   - `adaptation_audit`：探测已装客户端 `--help` 输出，检查本仓所依赖核心参数的兼容性断层（`breaking_flag_changes`）及上游新特性信号（`new_capability_signals`）；
   - `llm_recommendations`：对照本机目录、CC Switch 卡片与官方模型文档（遵循 `excluded_vendors` 与退役模式过滤），生成待用户审定的模型更新建议（`requires_user_approval: true`，严禁未经批准自动改写 `fleet_profile.json`）；
   - `upgrade_audit` 按指定客户端和安装模式只读核对五客户端受管目录的内容差异、缺失文件及待清理的旧版文件。

## 四、三维单向无环公理图、双层活档案边界与 Lean 4.36.0 单源同步（规范 4）

1. `template/skills/cae-axioms/lexicon/` 维护无仓库层号绑定的三维单向无环公理图规格 `grammar_core.json`（`cae_grammar_core_v2`，含 14 个可交叉调用基本学科扇区 `facets_catalog`，按 1 个纯逻辑根、5 个纯数学与测度基础、6 个时空物理与正交双支线连续演化、2 个晚绑定有限计算机器与求积确认呈 `1+5+6+2` 四环架构；4 条贯穿底线 `throughlines_catalog`，其中第 3 条为“分层可识别偏差、可测残差与全局连续参考空间”；三级单向防倒灌规则 `anti_backflow_rules`；互斥爆炸前提对 `mutex_hypotheses`、认识论不完备断口 `epistemic_gaps` 与已证数学非蕴涵 `proven_non_entailments`）及核心受控概念 `concepts.jsonl`（仅保留纯正 `P`、`D`、`T`、`H` 四类，每条概念附带声明式 `lean_sig`，严禁残留旧仓库 `layer` 或 `rank` 字段，严禁登记具体整数载体，结构内容摘要 `cid = h_<12hex>` 不纳入自然语言词面字符串）。公理核验模块仅依赖 `l0_core` 公共基础模块与 Python 3.14 标准库，与 `l1_continuity`、`history`、`l2_interop` 及 `l3_meta` 保持零交叉导入，由 AST 导入边界测试校验。
2. 纯逻辑根扇区（`logic_identifiability`）单扇区独立且零建模假设、零具体算术与布尔载体污染（禁止 `int`、`nat` 或 `bool` 绑定及缺失绑定，且 `GeneratedLexicon.lean` 与 `CoreSignatures.lean` 纯逻辑根声明零 `Int`、`Nat`、`Bool` 或缺失导出）；全图强制无环并自动计算纵轴单向深度 `topo_depth`（前提永不循环为推论，网格与离散求积载体晚绑定于深层 `carrier_poly_vv` 扇区），强制执行四环三级单向防倒灌：（a）纯数学核心 4 扇区（`algebra_operator`、`diff_geom_measure`、`param_manifold_nlp`、`functional_metric_space`）禁止登记 `H` 类经验假设，且严禁混挂或反向依赖物理建模、平衡统计热力学、连续演化或下游离散载体；（b）平衡统计热力学与强度状态支线（`statistical_thermodynamics`，支线 B）定义于无宏观时间演化算子的静态系综之上，与理性力学世界管广延守恒支线（`rational_mechanics`，支线 A）上游正交，严禁混挂或反向依赖时空演化、量子算子、理性力学、混沌、连续偏微分演化或下游离散载体；（c）全部 12 个上游非离散扇区的全部 `P`、`D`、`T`、`H` 词条严禁反向依赖有限计算机器算术或晚绑定求积载体。具体整数仅用于 Lean `Nonempty` 与 `CaseWitnesses.lean` 见证，不得登记于 `concepts.jsonl` 或污染上位多态概念；互斥前提对在单条推导链、单条案例或自定义组合中共现时按爆炸原理（`incompatible_hypotheses_explode`）强制阻断，认识论不完备断口保持开放待定，已证数学非蕴涵独立标注反例桥接；上游公共词表、案例库与专栏严禁混入具体课题路径、提交哈希与批次号；所有非原始有效概念的中文定义句须 100% 通过无剩余封闭切分且全部声明参数与约束变元真实受绑；多义词须具备非空消歧说明；四册参考手册反引号 Lean 符号须经 `verify-references` 静态核对。
3. `lean/GeneratedLexicon.lean` 必须由 `concepts.jsonl` 声明式 `lean_sig` 单源确定性导出，与 `CoreSignatures.lean`、`CaseWitnesses.lean`（及按需指定的外部 `--target` 课题模块）一并经固定版本 **Lean 4.36.0**（精确版本匹配，宿主缺少 Lean 或任一内置模块未通过重放时规范 4 必须判定不通过）与 `KernelAudit.lean` 执行真实内核重放，确保零自定义全局公理、零隐式或类型类参数、结构体零孤立死字段、公开定理零冗余未使用前提、全部假设结构体具备公开零前提 `Nonempty` 实例，并核验词表声明依赖、`CoreSignatures.lean` 内部依赖与四环三级防倒灌约束同内核 `decl_used_constants` 单向一致；三维交互式离线全貌页 `docs/assets/axiom-machine-panorama.html`（默认全收起 14 扇区宏簇，支持按需展开与收起、一键回到初始视角、单节点逻辑锥展开与折叠、逻辑与参数边分离、多选自定义合并、自由拖动及四态路径演示）与配套极简结构图 `docs/assets/axiom-machine-panorama.svg` 必须由 `cae_axioms.py export-panorama` 同源确定性导出（零外部网络资源引用），并由 `export-panorama --check` 纳入规范 4 同步核查。
4. `template/skills/cae-axioms/cases/packs/` 以平铺文件 `01..10_*.jsonl` 维护十大跨学科机制分册（Schema v2 五元分类：`positive`、`counterexample`、`fallacy`、`paradox`、`carrier_erratum`，严禁残留旧层号子目录与 `"layer"` 字段，统一编号 `CAE-AX-0001..`），由 `cae_axioms.py export-cases` 单源编译为紧凑分发文件 `cases/cases.jsonl`（公共基线不少于 24 条，联合核验同目录可选本地扩展 `cases.local.jsonl`），单向绑定词表 `cid` 与内置三模块经内核重放确认的公开定理名，满足单链零互斥爆炸冲突与依赖无环性；配套匿名化专题专栏 `docs/axiom-column/00..09-*.md` 须通过 `cae_axioms.py verify-column` 的外键、分类、书面语与脱敏检查。每个公共案例在专题表中各出现一次，类别、专属字段、分册与所引定理须与案例库相符。升级与卸载按清单保护个人扩展。
5. 带类型相继式推导图与声明式有限反模型核验：`runtime/axioms/sequent_engine.py` 以纯函数方式提供端口 α-全等拼装、定义域限定前提校验、保守定义无环性与存在唯一性检查、词表概念引用与图原生范围策略校验（`concept_cids`、`logic_root_only`、`pure_math_only`、`allowed_hypotheses` 与常驻互斥前提爆炸拦截 `CHAIN_HYPOTHESIS_CONTRADICTION`）、前提赤字清算（ $\Delta_{\mathrm{deficit}} = \Gamma_{\mathrm{actual}} \setminus \Gamma_{\mathrm{claimed}}$ ）、降格相继式生成、声明式有限模型求值（严格限定于 `declared_finite_model` 作用域）及对象级 Lean 4.36.0 `KernelAudit.lean` 绑定与内核常量策略审计（支持 `builtin_lean_theorem` 内置定理直绑与 `lean_file` 外部定理文件），并由 `cae_axioms.py` 暴露 `check-ir`（含 `--self-test`）与 `export-packet` 子命令；不引入任何 S0–S4 票据审批状态机，且由 `install.py --verify-charter` 强制运行 `check-ir --self-test` 校验。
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
