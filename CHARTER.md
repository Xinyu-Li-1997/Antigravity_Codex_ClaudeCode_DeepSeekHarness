# 仓库总纲与八项基本规范

本文件为 `Antigravity_Codex_ClaudeCode_DeepSeekHarness` 的顶层架构总纲。任何功能新增、代码精简、客户端适配、形式化前提核验修订、计算验证与写作规范调整或文档更新，均须满足以下八项基本规范，并由总控核验器（`python3.14 -B -X utf8 install.py --verify-charter`）在本地与持续集成环境中自动检查。

## 一、运行环境基线与单向依赖边界（规范 1）

1. 全部运行期与形式化核验辅助脚本统一基于 **Python 3.14+ 纯标准库**（零第三方依赖，直接使用标准库 `compression.zstd`、`sqlite3`、`tomllib`，由抽象语法树递归核查所有 `.py` 文件的外部导入）；形式化公理与推导前提核验配套固定版本 **Lean 4.36.0** 标准库 `Init`。
2. `runtime/` 下实际子目录集合与六个已登记平铺子包（`l0_core`、`l1_continuity`、`history`、`l2_interop`、`axioms`、`l3_meta`）保持严格集合相等与单向无环依赖，由目录枚举与抽象语法树（AST）静态校验（禁止新增未登记的子包或导入已删除的模块）：
   - `runtime/l0_core` 仅依赖 Python 标准库（提供 Windows NT 扩展路径与重解析点安全判定、同目录临时文件原子写入、二次身份复核文件锁、有界 LF JSONL 读取、`VERSION` 读取、跨层协议常量、整组支持新默认通用四节标题并向下兼容旧版四节标题的 CommonMark ATX 围栏状态机解析，以及只读 SQLite 临时快照 `readonly_sqlite_snapshot` 与标识符转义 `quote_sqlite_ident`）；
   - 运行期模块 `runtime/l1_continuity`、`runtime/history`、`runtime/l2_interop` 与形式核验模块 `runtime/axioms` 各自保持平铺目录结构，仅允许导入标准库、同包内部模块与 `runtime.l0_core`。上述四个包之间禁止交叉导入。含仓内跨模块导入的平铺部署模块均须保留脱离仓库 `PYTHONPATH` 后从同目录或 `_lib` 导入 `core.py` 及同层配套模块的回退分支。
   - `runtime/l3_meta`（含 `probe.py`、`render.py`、`deploy.py`、`evolve.py`、`evolve_help.py`、`runtime_panorama.py`、`charter_hygiene.py`、`charter_check.py`）与 `install.py` 位于顶层，仅允许导入标准库、同包 `l3_meta`、`l0_core`、`l1_continuity`、`history` 与 `l2_interop`，仅以文件打包或独立子进程方式对接 `axioms` 及规范技能文档，任何下层模块严禁反向导入 `l3_meta` 或 `install.py`。
3. 核验与只读检查命令不得在仓库内写入 `__pycache__`。受管源码（`.py`、`.lean`、`.ps1`、`.sh`、`.tmpl`、`.md`）单文件 `<= 120 KiB`（122,880 B），仅 `CHANGELOG.md` 除外。

## 二、五客户端对称配置、体积上限与沙盒部署规范（规范 2）

1. Antigravity、Codex、Claude Code、DeepSeek Harness 与 OpenCode 均可独立主持课题，统一依托各端原生 `/plan` 只读规划模式、五项受管技能与隔离只读子代理开展工作；仓库不保留 `template/commands/`，五端部署零生成自定义斜杠命令（`commands/*.md`）、零生成 Antigravity `skills/self-check/SKILL.md`，且不将维护者自用的 `docs/author-inquiry-checklist.md` 复制进用户技能目录。用户未点名其他客户端时默认使用当前客户端原生工具与原生沙箱。
2. `install.py` 提供 `--probe-apps`、`--audit-upgrade`、`--full-scan`（含 `--offline`、`--local-only`）、`--verify-charter`、`--export-panorama`（含 `--check`）、`--runtime-only`、`--dry-run` 与 `--uninstall`，支持通过 `--app` 指定单个或逗号分隔客户端组合（含 `antigravity` 与 `agy`、`codex`、`claude`、`dsh`、`opencode` 与 `oc`、`all` 及兼容别名 `both`）及 `--opencode-home`。`install.ps1` 须保留 UTF-8 BOM 以兼容 Windows PowerShell 5.1 静态语法解析；可执行程序探测必须剥离当前工作目录（CWD），防止同目录伪造二进制或脚本劫持。
3. `peer_agent.py` 支持 `--card`（五端离线 HTML 临时选型卡，标准输出严格小于 200 字节）、`--discover` 及 `review`、`clean`、`work`、`interactive` 四种预设。顶层退出码取自 `PEER_EXIT_CODES = {0, 1, 2, 3, 4, 5, 124, 130}`，回执包含 `SUBAGENT_RECEIPT_KEYS` 的全部字段。无头 Codex 调用显式附加 `--no-subagents`、`--disable multi_agent_v2`、`--disable multi_agent`，禁止再派生子任务。
   - 指令来源 `--prompt`、`--prompt -`、`--prompt-file` 互斥。默认按工作目录在工作区外的本机状态目录保存回执，可用 `--receipt-dir` 指定目录。
   - `--slice-file` 接受普通文件或 `path#L<起行>-L<止行>` 闭区间，拒绝目录与通配符。`slice_budget.py` 流式计量行段，提示词与分片合计不得超过有效净窗口的 40% 和原始 UTF-8 字节上限（常规 `240 KiB`，`--audit` 审查 `120 KiB`）。单轮并发最多 6 项；回执 `summary` 摘要及主会话与子代理协作回执文本体积上限为 `4,096 B`，完整答复另存独立 `.md` 文件（`answer_file`）。
   - 在子进程及 `--verify-cmd` 执行后核对工作树。只读违规返回退出码 `1`，写入超出 `--allow-write` 白名单返回退出码 `3`。对非独占共享工作树，若存在未提交的改动，或复核发现基线与已记录差异以外的未知并发变更，须停止删除，保留已有改动并记录回滚状态。仅对明确独占的隔离候选（`--isolated-candidate`）执行全量回滚清理。
   - 检出上下文有损压缩时，只读审查末行的 `VERDICT: APPROVE` 降为 `needs_evidence`。写入越界、只读违规、分片超限、中断、超时等错误优先处理，仅在检出压缩且无其他错误时返回退出码 `5`。采纳结论前由 `r6_verify.py` 核对原文件精确行号与无先验审查提示词。
4. 规则源模板采用非 Markdown 后缀 [global_rules.tmpl](template/rules/global_rules.tmpl)（禁止存放 `template/rules/AGENTS.md`，全仓 `.md` 文件禁止残留未渲染条件注释块）：5 客户端 × 2 平台 × 2 模式共 20 种组合渲染出的常驻全局规则每份严格 `<= 2,560` UTF-8 字节，根目录 `AGENTS.md` 严格 `<= 3,584` UTF-8 字节，各端专属工具标识互不混入，不硬编码客户端斜杠命令列表，`--runtime-only` 模式下不残留 `cae-axioms`、`cae-numerical`、`cae-writing` 引用。`template/skills/` 子目录与五项受管技能（`cae-interop`、`cae-history`、`cae-axioms`、`cae-numerical`、`cae-writing`）一一对应，各 `SKILL.md` 的 `description` 不超过 `480` 字符（`cae-axioms`、`cae-numerical` 与 `cae-writing` 不超过 `240` 字符）、命中显式负向触发短语白名单（`勿加载`、`切勿加载`、`严禁加载`、`无需加载`、`无需启用`、`不用于`、`不适用`、`勿在`、`Don't use`、`Do not use`）且不含非标准 `disable-model-invocation` 字段。
5. 四端隔离只读子代理卡片（`readonly-auditor`、`readonly-collaborator`、`readonly-reader`、`readonly-clean`）由 `template/_shared/agents_spec.json` 统一渲染（不生成 `peer-*` 卡片，DSH 采用内置子代理而不分发外部卡片与钩子）：Antigravity 四卡统一设置 `subagent: true`、`mainAgent: false`、`inheritMcp: false` 并移除 `search_web`（`readonly-clean` 附加 `inheritCustomizations: false`）；Codex 四卡设为 `sandbox_mode = "read-only"` 且继承父会话模型；Claude Code 四卡在 `disallowedTools` 中完整禁用 8 项写入、执行、代理与联网工具并设 `maxTurns: 35`；OpenCode 四卡采用 `permission` 权限对象，统一设置 `grep: deny`，拦截 `*.env*`、`*.pem`、`*.key` 读取（放行 `*.env.example`），且 `readonly-clean` 额外设置 `skill: deny`；全部卡片包含 `.vtk`、`.cgns`、`.h5` 等大型二进制数据或场文件止读保护，且 `readonly-clean` 保持领域无关。
6. Antigravity 注册 `SessionStart`、`PreInvocation` 和 `Stop` 三个钩子。Codex 与 Claude Code 各注册 `SessionStart`、`UserPromptSubmit`、`PostToolUse` 和 `Stop` 四个钩子。两端的 `PostToolUse` 分别只匹配 `request_user_input` 与 `AskUserQuestion`，用于记录用户答复。
   - 三端均不注册 `PreToolUse`，亦不设无条件循环续接阻断。三端 `Stop` 钩子对“整轮零工具调用且末段口头承诺启动定时器或后台委派等待结果”的情形按会话轮次锁执行单次防空转处理并暂缓当次 `on-stop` 归档，其中 `antigravity` 返回 `continue`，`codex` 与 `claude` 在核实可读转录自本轮用户起点整轮零工具调用后返回 `block`；显式 `NO_TOOL_CALL` 且末条无工具模型输出于容器感知代码围栏及行内代码外以悬空冒号结尾时的单次 `continue` 补发仍仅限 `antigravity`。钩子超时后放行。恢复模块按需加载 `.cae/project_anchors.md`，先为四节标题预留空间，再优先保留第 2 至第 4 节；跨会话回执告警结合会话启动时间与 Git `HEAD` 提交水位过滤旧提交陈旧回执，`peer_worktree.py` 在保护窗口外对超过 `7` 天的终态回执与流日志执行淘汰清理。上下文压缩后按需恢复会话记录，并遮蔽识别出的凭据。
   - POSIX 钩子命令用单引号防止反引号和 `$` 展开。Windows 上的 Claude Code 通过 Git Bash 执行 `settings.json` 中的钩子命令，禁用 PowerShell 的 `&` 调用前缀。
   - 升级、预演与卸载共用路径与哈希校验器。校验器读取 `.user-guard-manifest.json` 与 `legacy_v7_hashes.json`，核对静态 SHA-256 摘要和按 LF 归一化的跨平台路径模板。独立文件的路径未登记且同名文件内容不同时，安装器拒绝覆盖。升级可在备份后替换现役受管文件。缺少清单时，卸载只删除与当前渲染结果或历史记录匹配的文件，保留已改写的旧文件、自建笔记与 `*.local.*` 扩展。
   - 迁移 `opencode.json` 时，按供应商整体保留用户修改，移除 `_OPENCODE_RETIRED_DEFAULTS` 中未改动的旧默认模型项。安装与升级 Antigravity 时不得改写宿主机的 `~/.gemini/config/config.json` 与 `mcp_config.json`。在临时沙盒中部署后，各可执行技能脚本须能在移除仓库 `PYTHONPATH` 的环境中独立完成自检。

## 三、环境版本核查、可用模型目录核对与跨侧适配判定（规范 3）

1. `runtime/l3_meta/evolve.py`（入口 `install.py --full-scan`）输出 `summary`、`environments`、`releases` 及六项只读核查板块：`version_comparisons`、`cc_switch_audit`、`agent_config_audit`、`adaptation_audit`、`llm_recommendations` 与 `upgrade_audit`，全程对宿主机外部配置与 SQLite 数据库零写入。
2. 模型建议与配置核查对接 `runtime.l2_interop.catalog` 的实机命令行模型目录与客户端推理挡位核对（`fleet_profile.json` Schema v2，校验 Codex `config.toml` 已配置推理挡位白名单并支持模型能力表安全回退，由模型族前缀规则动态派生 OpenCode 离线回退目录而不在 Python 源码硬编码具体型号），核查实机未收录型号、缺失现役型号、静态配置陈旧条目与上下文窗口差异（`requires_user_approval: true`，不采用网页正则抓取，不对单一供应商作排他预设）。
   Codex 通过 `codex debug models` 在本机离线发现模型。显式配置的窗口不超过型号上限，缺省时采用型号默认窗口。将该窗口乘以模型缓存或配置表中的有效比例（均无有效值时取 95%）并向下取整，所得有效净窗口用于分片预检。
3. Windows 联动 WSL 跨侧扫描时，要求跨侧返回结果显式具备布尔值 `adaptation_ok is True`；凡子进程异常退出、缺失 `adaptation_ok`、取值为 `null`、字符串 `"false"`、`False` 或空对象，一律判定跨侧适配未通过（`ok = False`）。错误摘要按字符边界规则脱敏密钥令牌。

## 四、形式化前提核验、构造性计算验证规范与会话历史归档（规范 4）

1. `runtime/axioms/` 与 `template/skills/cae-axioms/` 维护基于固定版本 **Lean 4.36.0** `Init` 的零领域词典形式化公理与推导前提核验器 `lean/KernelMetaAudit.lean`（协议与 `I1`–`I13` 不变量载于 `references/formal-audit-spec.md`）。`cae_axioms.py` 暴露 `verify`、`audit-lean`（含 `--run-lean`）、`lock-project`、`audit-claim`、`anonymize`、`audit-anchors`（单源复用 L0 CommonMark ATX 标题扫描，默认核验新通用四节标题并整组兼容旧版四节标题，拒绝半新半旧混搭）与 `export-panorama`（含 `--check`）。宿主缺少 Lean 4.36.0，或正反向测试夹具、语法树级标识符一对一匿名化往返核验及伪造 `.olean` 隔离重编拦截任一未通过时，规范 4 必须判定不通过。
   每份 Lean 源码导入头之后最多允许 4,096 条命令，解析须消耗全部输入。新增声明和传递公理闭包均禁用编译器信任公理 `Lean.ofReduceBool` 和 `Lean.trustCompiler`。核验器用 `whnf` 逐层识别 `Claim.delta` 的合取结构，再分别核对逐项见证。23 组夹具须按登记标识和预期结果逐组核对，包括命令超限和辅助定义内的合取。
2. `template/skills/cae-numerical/`（仅含 `SKILL.md`、`references/verification-baseline.md` 与许可声明，不附带 `scripts/` 目录）提供两级构造性计算验证规范。第一级规定原命题定义与信息边界、未缩放原问题独立终验与原位状态事务保护、残差与真解误差界分及参考证据独立性定界、全周期资源计量与多查询摊销及留出集防泄漏；第二级按原问题实际引入的附加数学结构条件触发专项检验，在 5 客户端 × 2 平台 × 2 部署模式共 20 种组合下，渲染结果不得残留占位符、内部断链或已删除的脚本。由相容阶推导真解逼近阶时，须核实分支定位与一致的两点逆 Lipschitz 下界，具体充分条件见[数值验证基准](template/skills/cae-numerical/references/verification-baseline.md)。
3. `runtime/history/cae_history.py` 独立维护本机采集归档（`local_capture_ok`）、结合 `watermarks.json` 批次序号、待更新队列与索引健康检查判定的本机检索索引（`local_index_ok`）与可选云盘同步（`cloud_sync_status`）三项状态，`since --help` 暴露 `--after`、`--until`、`--cwd`、`--cursor` 与 `--with-user-turns`（严格只读、最新活动优先排序与确定性游标翻页），与 `cae_axioms.py audit-anchors` 禁止交叉导入。
   归档范围包括经脱敏的 Antigravity 2.0 Swarm 看板、计划与 Codex `plans/*.md`。采集时查找课题对应的仓外状态回执，并兼容原课题目录中的回执。

## 五、已退役模块与废止术语零残留（规范 5）

全仓活跃源码、模板与文档须遵循[通用语体与技术文档准则](template/skills/cae-writing/references/prose-baseline.md)，不得保留对已删除模块、旧数值核验脚本及夹具、交互网页、静态词表或已废止参考空间简称的现役引用。

## 六、文档相对链接与两张静态流程图一致性（规范 6）

1. 全仓所有 Markdown 文档（含 `.timestamps/` 历史存证说明）的相对文件链接、内联图片引用与章节标题片段标识必须 100% 指向真实存在的目标，且不得指向受忽略的临时或运行态目录。
2. `docs/assets/` 严格仅维护两份由纯标准库 XML 转义确定性导出的静态矢量流程图：`runtime-architecture-panorama.svg`（由 `install.py --export-panorama` 导出）与 `axiom-machine-panorama.svg`（由 `cae_axioms.py export-panorama` 导出），禁止存放交互式 HTML 页面或手工改动导出文件。仓库内全部 `.svg` 文件须为合法 XML、具备有效有限正数 `viewBox`、零 `<script>` 或事件属性、零外部网络链接、不含 `<text>` 前导空格缩进且零退役词残留。

## 七、顶层 `VERSION` 基准与资产许可双向一致（规范 7）

1. 版本号以仓库顶层 `VERSION` 文件为唯一基准（UTF-8 无 BOM 单行语义版本号），与 `template/user-guard/plugin.json`、`CHANGELOG.md` 最新版本章节、`CITATION.cff` 严格一致；`plugin.json` 顶层仅允许包含官方公开清单字段。
2. `asset-licenses.json` 必须与仓库内全部非源码受管文件（含 `VERSION` 与 `tests/fixtures/**/*.json`）双向完全一致（零漏登、零废项、排除项 SHA-256 精确匹配）；受忽略临时或私有证据目录文件严禁纳入 Git 跟踪，`template/` 目录内严禁遗留私有 `fleet_profile.local.json`。

## 八、全仓隐私脱敏与操作审批边界（规范 8）

1. 仓库受管文本文件（含 `.timestamps/` 历史存证说明）严禁包含宿主机真实用户名路径、PEM 私钥块或真实 API 密钥令牌（按字符边界规则扫描）。
2. 写入宿主机全局目录、调整 `fleet_profile.json` 模型配置表、升级宿主外部工具链、调整系统定时任务以及 `git push` 或创建发布标签，均须先获用户明确批准。

## 总控核验命令

```powershell
python3.14 -B -X utf8 install.py --verify-charter
```
