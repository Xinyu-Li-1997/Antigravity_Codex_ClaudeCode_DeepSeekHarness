# 更新日志

版本号以仓库顶层 `VERSION` 文件为唯一基准（与 `template/user-guard/plugin.json`、`CITATION.cff` 保持一致）。下列各节保留对应版本的行为、修订原因和迁移说明。当前操作步骤见[首页](README.md)。

## [8.1.2] - 2026-12-31

### Windows 8.3 短路径临时目录单测路径规范化

- Windows 8.3 短路径运行器下的回执提交水位单测路径对齐（`tests/test_l1_extra.py`）：在 `test_zzz_receipt_head_and_session` 中统一使用解析后的长路径字符串 `str(root)` 作为会话工作目录 `cwd` 与 `UGUARD_RECEIPT_STATE_DIR` 覆盖目录，消除 Windows 持续集成运行器 `RUNNER~1` 等 8.3 短路径临时目录与 `Path.resolve()` 长路径计算出的本机回执状态子目录摘要偏差。

## [8.1.1] - 2026-12-31

### 公式渲染兼容、防空转钩子与跨会话回执卫生

- 全仓 GitHub Flavored Markdown（GFM）数学公式渲染兼容性清零与离线静态校验：清理全仓 Markdown 文档行内与块级公式中的反斜杠加 ASCII 标点、右闭合标点紧接下划线、公式内裸星号、中文全角标点紧贴开 `$`、表格行公式裸竖线及列表缩进或单行 `$$` 块，并在 `runtime/l3_meta/charter_hygiene.py` 新增离线静态公式规范检查。
- 三端 `Stop` 钩子零工具挂起动作防空转拦截与容器感知代码围栏冒号识别：Antigravity、Codex 与 Claude Code 的 `Stop` 钩子对整轮零工具调用且末段口头承诺启动定时器或后台委派等待结果的情形按会话轮次锁执行单次防空转处理并暂缓当次 `on-stop` 归档（Antigravity 返回 `continue`，Codex 与 Claude Code 在核实可读转录自本轮用户起点整轮零工具调用后返回 `block`，显式 `NO_TOOL_CALL` 末条回复于代码外以悬空冒号结尾的单次补发仍仅限 Antigravity），同时在悬空冒号检测中支持引用块与列表容器感知的 CommonMark 代码围栏识别。
- L1 跨会话 Git `HEAD` 提交水位陈旧回执告警过滤与终态回执 7 天淘汰：L1 连续性恢复结合会话启动时间与 Git `HEAD` 提交水位过滤已归档旧提交之前的跨会话陈旧回执置顶告警；`runtime/l2_interop/peer_worktree.py` 在保护窗口外对超过 `7` 天的陈旧终态回执与流日志执行自动淘汰清理。
- 独立 `commands/*.md` 裁撤与受管技能斜杠映射表述统一及常驻规则精炼：统一全仓说明表述，明确仓库裁撤独立的 `commands/*.md` 命令模板文件与旧 `workflows/` 目录，客观说明支持技能斜杠映射的客户端输入框 `/` 菜单自动映射 `/cae-*` 入口及无头 `--disable-slash-commands` 隔离行为；同时精炼常驻全局规则中的探索证伪、保持命题与前提准确及按证据层级签发结论表述。
- `V8.1.0` 时间戳存证收编与发布临时目录零仓外滞留规程：将 `V8.1.0` 正式发布制品的 RFC 3161 权威时间戳请求、响应与核验说明收编入 `.timestamps/`，并在维护者核验规程中明确发布校验临时目录统一置于受控临时空间且完工即清理，保持工作区外零残留。

## [8.1.0] - 2026-12-31

### 安全加固与形式化前提核验

- Lean 4.36.0 原生解析器增加导入头后命令条数上限、输入耗尽与禁用编译器信任公理传递闭包校验，加锁核验复用同次读取源码在独立目录重编；`T0` 增加传递依赖检查并经 `whnf` 拆分合取子句核对不可删减性，全部 23 组夹具校验详见[首页核心机制对照表](README.md#全仓核心机制对照总览表)第 `(e)` 项。
- 历史归档按大小写不敏感方式处理 PEM、PGP、OpenSSH 私钥标记，遮蔽残缺私钥块。终态载荷先脱敏再截取，过滤隐藏内容。剥离宿主注入文本时保留有效代码块与行内代码。定时任务拒绝空白或偏离宿主默认值的状态目录。
- `install.py` 与 `probe.safe_which` 可执行文件探测采用无全局环境变量改写的过滤路径列表剔除相对路径、当前工作目录及其子目录等不安全搜索项，并在 Windows 探测实现中过滤 `PATHEXT` 的单点扩展名及沿用 `probe.safe_which` 剥离当前工作目录定位 `wsl`；`install.sh` 先通过 `try_python` 直接校验预设用户目录与 `uv` 安装目录下的独立 Python 候选，再对 `PATH` 搜索候选调用 `is_safe_path_candidate` 剔除相对路径及当前工作目录与其子目录；模板条件渲染改为单遍正则替换并拦截未定义连字符占位符与空条件标签，钩子识别兼容自由线程 `python3.14t` 并保留含引号外重定向与进程替换的用户复合命令，Windows 批处理与 PowerShell 参数转义同步处理百分号 `%` 及全角弯引号。
- OpenCode 四张只读卡统一设置 `grep: deny`，核对渲染后的权限层级与取值；禁用外部 MCP 服务时同时设置 `disabled: true` 和 `enabled: false`。`opencode.json` 在清理受管退役默认模型后，对含用户保留项、自定义字段、已改写协议值或缺失归属清单的既有配置保留供应商协议元数据，并在用户手动清空 `providers.<id>.models` 时同步清除陈旧空容器归属（具体保留条件见[首页核心机制对照表](README.md#全仓核心机制对照总览表)第 `(d)` 项）。

### 模块划分、调度与本机状态

- 历史归档与检索拆分为 6 个平铺模块，跨客户端调度拆分为 `peer_agent.py`、`peer_overlays.py`、`peer_stream.py` 和 `peer_worktree.py` 4 个平铺模块，总纲核验拆分为 `charter_check.py` 与 `charter_hygiene.py`，并将 L1 会话存储、L2 目录探测与 L3 帮助解析拆分为独立平铺辅助模块（`session_store.py`、`catalog_probe.py`、`evolve_help.py`），同时在 `core.py` 提供部署态可用的轻量 `audit-anchors` 命令行检查入口。部署时动态枚举会话钩子配套脚本写入 `hooks/_lib/`，并随 `cae-interop` 打包 `fixtures/stream_and_r6_attacks.json` 保障部署态 L2 自检独立运行；`deploy.py` 支持仅残留本机私有配置目录的原地重装、现役清单下历史 V7 哈希回收与非受管用户技能子目录跳过，`charter_check.py` 与 `charter_hygiene.py` 按八项总纲顺序逐项校验（各模块职责见[架构参考](docs/architecture-and-hooks.md#一分层结构与单向无环依赖)，八项顺序见[首页核心机制对照表](README.md#全仓核心机制对照总览表)第 `(c)` 项）。
- 调度输入新增 `--prompt-file` 单文件描述符限量读取（与 `--prompt` 互斥），并与 `--slice-file` 合计流式核验原始字节、四字节字符加权 Token 预算及 `--fanout` 并发上限（独立审查上限 `--audit` 须显式传入）。回执默认按工作目录分组写入工作区外本机状态目录，只读任务拒绝位于任务工作目录内的回执路径，退避写入的 `.final.json` 纳入终态识别；终态回执分离 `answer_file` 完整答复路径与多分支脱敏 `summary` 摘录。`r6_verify.py` 按 CommonMark 行内链接语法剥离外部协议并校验本地文件行号引用，支持 `--require-citations` 与显式 `--cleanroom-prompt` 检查（引用语法与退出码见[首页核心机制对照表](README.md#全仓核心机制对照总览表)第 `(b)` 项与[日常使用指南](docs/workflow-guide.md#三跨客户端选型预演与受控调度)）。
- 离线选型卡、回执流日志与终态记录以及 Lean 核验缓存三处工作区外状态目录均在非阻塞文件锁与保护窗口下按尽力方式清理（清理阈值见[恢复与清理协议](docs/architecture-and-hooks.md#会话恢复回执去重与外部状态清理协议)）。
- `peer_worktree.py` 扩展任务与 `--verify-cmd` 前后的 Git 引用、索引身份与忽略项比对，区分只读违规、白名单越界以及共享工作树与独占候选目录回滚边界（退出码与保护条件见[首页核心机制对照表](README.md#全仓核心机制对照总览表)第 `(b)` 项）。

### 客户端协议、模型与会话恢复

- 升级五端模型发现与窗口核算：Antigravity 兼容 `1.6.4` 与 `2.0` 终态事件及 Swarm 看板附件脱敏归档并经 `agy models` 枚举型号；Codex `0.180.0` 结合 `codex debug models` 实时探测、本机缓存与配置表核算有效净窗口（禁用技能的无头调用忽略用户窗口配置）并记录单步实测输入峰值；`catalog.py` 按客户端支持范围过滤模型表，支持 Claude Code `[1m]` 后缀及 OpenCode 按供应商作用域匹配 `opencode.json` 模型 `limit` 窗口约束，并隔离保留字简称；`evolve.py` 与 `evolve_help.py` 分离核查顶层 `--help` 与无头子命令帮助声明区（识别 `Removed options:` 节与实机下线陈旧型号、保留 OpenCode `<provider>/<model>` 前缀并完整合并跨侧五端配置告警），同步更新 `template/skills/cae-interop/fleet_profile.json`（Schema v2）。
- 强化 L1 会话恢复与历史采集分界：Codex 与 Claude Code 新增 `PostToolUse` 记录多题提问答复；Antigravity 规则增补 `ask_question` 零前置正文约束，配合 `Stop` 钩子在显式 `NO_TOOL_CALL` 且末条无工具模型输出于代码外以悬空冒号结尾时按会话步号与轮次锁执行单次 `continue` 补发并暂缓当次 `on-stop` 归档；`SessionStart` 支持载荷传入正整数自定义字符预算，具名会话按后三节优先配额单次注入课题基准文件，并在存在待恢复实质来源而无法装入实质内容块，或存在置顶告警回执来源但置顶告警块零条装入时取消注入并保留待恢复检查点。L1 以稳定键集合对近期候选回执去重，支持预算不足时尚未展示的回执告警项在后续普通未压缩轮次保持待报资格与完整恢复键表重建，并在状态不可持久化或转录读取失败时抑制未登记输出（恢复协议见[架构参考](docs/architecture-and-hooks.md#会话恢复回执去重与外部状态清理协议)，增量归档与 `since` 分页见[私人历史库指南](docs/private-history.md)）。
- `peer_overlays.py` 严格区分五端无头常驻隔离参数与禁用技能追加参数（覆盖 Antigravity `--no-server`、Codex 防派生与宿主 `windows.sandbox` 白名单传递、Claude Code `--safe-mode`、DSH `0.4.0+` 插件禁用覆盖及 OpenCode 外部配置屏蔽与只读切换），并在只读角色规格与跨端审查提示词中明确 `VERDICT: APPROVE`、`VERDICT: REJECT`、`VERDICT: NEEDS_EVIDENCE` 三态裁决触发边界及主会话多轮分级收敛规程；只读调用在流中检出有损压缩且无优先错误时将通过结论降为 `needs_evidence` 并返回退出码 `5`（参数表见[日常使用指南](docs/workflow-guide.md#三跨客户端选型预演与受控调度)）；常驻全局规则（20 组合均 `<= 2,160` UTF-8 字节）与使用指南同步明确五端本端可写分片单层防嵌套派生规范（Antigravity 可写分片经 `define_subagent` 设置 `EnableWriteTools=true`、`EnableSubagentTools=false` 禁直调 `self`，配合 OpenCode `experimental.subagent_depth = 1` 及全局规则子代理禁再派生约束维持单层隔离）。

### 测试与数值验证规范

- 受管源码单文件上限为 `120 KiB`（`CHANGELOG.md` 除外），资产许可清单逐项核对排除文件的 SHA-256 摘要。由 `tests/run_mutation_gate.py` 统一校验业务测试（`<= 11,000` 行）与测试工具（`<= 2,800` 行）总行数维护余量（静态夹具单列）及核心安全不变量单点语义变异零幸存（具体限额见[首页](README.md#全仓核心机制对照总览表)）。
- `tests/check_test_equivalence.py` 新增独立双树比较下的断言指纹、子用例状态隔离与单模块行数断言边界翻转校验（命令行参数与自检分工见[首页核心机制对照表](README.md#全仓核心机制对照总览表)第 `(c)` 项）。L2 和 L3 测试按子用例隔离临时目录和环境变量。
- 修正离散误差估计与专项验证判据：结合分支定位、匹配残差阶与两点一致逆 Lipschitz 下界（或受限半径球内导数一致 Lipschitz 推导）连接相容阶与真解逼近阶，补充逐点导数逆有界而非单射的二维反例，并细化失败步独立拒绝计数、满足 LICQ 时的松弛负乘子下降方向、有理节点与代数无理节点求积区分及广义特征对零分母绝对残差回退（见[数值验证基准](template/skills/cae-numerical/references/verification-baseline.md)）；写作规范支持纯理论无实验文稿将 `active_batch_id` 记为 `N/A` 及审稿纯澄清未改项据实说明。
- 整理 `README.md`（含 `English Overview`）、`docs/workflow-guide.md` 与 `docs/architecture-and-hooks.md` 文档职责分工，新增[架构定位与防失真机制演进原理](docs/design-rationale.md)阐述三层按需解耦、七类概率模型失真机理与确定性阻断矩阵、两级元更新及演进定界，并补充两档部署选择、核心机制对照表、不改写既有仓库文档的五步共存流程以及[两级元更新规程与校准提示词模板](docs/workflow-guide.md#上游客户端升级与配置仓库两级元更新规程及提示词模板)。

## [8.0.1] - 2026-12-26

### 跨平台模拟盘符路径安全隔离、探测状态同步与短路径锁核验修复

- **跨平台模拟盘符路径隔离、首行读取硬链接校验与跨侧写入拒绝（`runtime/l0_core/core.py`、`runtime/l3_meta/deploy.py`）**：在非 Windows 系统下，当输入路径通过顶层词法安全与无上级跳转校验且匹配 Windows 盘符绝对路径模式时，`is_safe_local_path` 与 `is_reparse_or_link` 在校验当前工作目录祖先链无符号链接的基础上，逐级检查当前工作目录下对应的首个相对路径段直至目标路径自身，凡检测到任何真实存在的实体目录、普通文件或符号链接即一律拒绝；`read_bounded_bytes` 与 `read_bounded_first_line` 对此类模拟盘符路径先完成上述安全校验，随后直接抛出 `FileNotFoundError` 或返回 `None`，不在非 Windows 文件系统上调用 `os.open`；`read_bounded_first_line` 在 `lstat` 与打开文件后的 `os.fstat` 两阶段补齐 `_valid_regular_nlink` 硬链接计数核验；`deploy.apply_plan` 在非 Windows 系统执行写入、迁移与删除前统一拒绝 Windows 盘符路径及 `\\?\`、`\??\` 扩展设备前缀。
- **客户端探测安装状态同步与跨平台反斜杠父目录解析（`runtime/l3_meta/probe.py`）**：`_scrub_client_probe_cwd_hits` 新增关键字参数 `is_windows`，在剔除落入 Windows 当前工作目录的候选可执行文件或回退至次选安全安装项时，同步更新与 `catalog.discover_fleet` 一致的 `installed` 布尔字段（并兼容保留既有 `cli_installed` 字段更新）；在非 Windows 系统以 `is_windows=True` 执行校验时，对带盘符路径、UNC 路径以及相对 Windows 工作目录的候选路径改用 `PureWindowsPath` 与 `ntpath.normpath` 提取父目录并生成词法规范化键，避免在非 Windows 系统上误将反斜杠路径视为单段文件名或拼接宿主当前工作目录，同时在 Windows 宿主上保留物理重解析点路径解析。
- **Windows 8.3 短路径公理锁归属校验与历史库定时采集单测运行侧隔离（`tests/test_axioms.py`、`tests/test_history.py`、`tests/test_l0_core.py`、`tests/test_l3_meta_install.py`）**：`tests/test_axioms.py` 将工作区外公理锁文件与状态目录统一经 `Path.resolve()` 及扩展前缀剥离后再调用 `is_relative_to` 核验归属关系，并在 Windows 下补充 `GetShortPathNameW` 8.3 短路径状态目录与长路径的双路径等价断言；`tests/test_history.py` 在不改动 `history_store.py` 生产环境 WSL 虚拟磁盘空间预算保护的前提下，于负向状态缓存与无 24 小时退避死锁单测中固定 `cae_history._detect_side` 为独立非虚拟磁盘侧，显式断言首轮定时补扫精确记录 `malformed_record` 损坏日志问题且次轮返回 `ok`。

## [8.0.0] - 2026-12-25

### 六包运行期架构、双套四节基准恢复配额与无清单新路径冲突保护

- **六包平铺架构、五端通用入口简化与未登记新路径同名冲突保护（`runtime/l3_meta/`、`template/`）**：`runtime/` 严格锁定为六个平铺子包（`l0_core`、`l1_continuity`、`history`、`l2_interop`、`axioms`、`l3_meta`，由目录枚举与抽象语法树校验六个子包集合严格相等及单向导入）；裁撤仅面向部分客户端分发的 `template/commands/*.md` 五份自定义斜杠命令、Antigravity 单端生成的 `skills/self-check/SKILL.md` 及跨目录复制至用户技能目录的 `author-inquiry-checklist.md`，统一依托五客户端原生 `/plan`、五项受管技能与四张 `readonly-*` 隔离只读角色（DSH 使用内置只读子代理）开展研发；从 `render.py` `_OPENCODE_MANAGED_DEFAULTS` 剥离全部 21 条 `providers.*` 具体模型默认项，转入只读 `_OPENCODE_RETIRED_DEFAULTS` 并在升级、归属卸载与无清单回退剥离三处统一实施供应商协议元数据原子保留；升级、预演与卸载统一复用 `legacy_v7_hashes.json` 静态 SHA-256 与跨平台路径槽位 LF 归一规范化模板，拒绝覆盖受管清单与历史账本均未登记路径上的已有不同内容同名文件，缺失清单回退卸载仅删除字节与现役渲染产物或历史账本完全一致的文件，保留用户改写文件与不同内容的自建同名文件。
- **双套四节基准标题统一解析、后三节优先保活配额与独立状态历史库（`VERSION`、`runtime/l0_core/`、`runtime/l1_continuity/`、`runtime/history/`）**：新增仓库顶层单行版本基准文件 `VERSION`（`8.0.0`），固定 `ON_STOP_CLI_ARGS`、`PEER_EXIT_CODES` 与 `SUBAGENT_RECEIPT_KEYS`；`core.py` 单源导出新默认通用四节标题（`REQUIRED_ANCHOR_HEADINGS`）与旧版兼容四节标题（`LEGACY_ANCHOR_HEADINGS`），按严格遵循 CommonMark 0.31 的 `_ATX_HEADING_RE` 统一扫描标题并输出 `heading_set_kind`；`recovery.py` 将四节基准预算改为两步保底分配——先预留不切碎标题行的最小头部保底额，再将剩余预算按第 2、3、4 节优先、第 1 节最后的次序分配；`readonly_sqlite_snapshot` 先行写入 `owner.json` 并通过 `PRAGMA quick_check(1)` 执行有界退避重试，`advisory_file_lock` 补充加锁后 `fstat` 与 `lstat` 二次身份复核；移除 `handoff.py` 的 `Stop` 阻断续接逻辑，在钩子入口统一实施硬超时非阻塞放行、进程级重入防护与窄域凭据掩码；`cae-history` 独立报告 `local_capture_ok`、`local_index_ok`（按 `state/watermarks.json` 的 `index_gen >= capture_gen` 且空 `dirty_doc_ids` 判定）与 `cloud_sync_status` 三项状态，`on-stop` 采集后即时执行单文档索引更新，排除规则零正文留存，`since` 支持任意 `--cwd` 规范化跨侧前缀匹配、最新活动优先排序与 `--cursor` 确定性翻页，Windows 定时任务切换为 UTF-16 Task Scheduler XML 注册。

### 可用模型与配置挡位核对、分片体积预算与三参数防派生回源核验

- **五端实机命令行可用模型核对与 Codex 配置推理挡位白名单识别（`runtime/l2_interop/catalog.py`、`fleet_profile.json`）**：将 `fleet_profile.json` 升级至 Schema v2，统一声明各模型家族的有效净上下文窗口与客户端支持范围；`catalog.py` 读取 Codex `config.toml` 的 `model_reasoning_effort` 后校验其属于 `ALL_EFFORTS`（含 `max`、`ultra`、`persistent`）并绑定为 `configured_effort`，对模型能力表显式不支持的挡位按 `AUTO_EFFORTS` 安全回退；按模型族前缀规则动态派生 OpenCode 离线回退目录，并在已安装 `agy` 或 `opencode` 时分别调用 `agy models` 或 `opencode models` 完整保留对应客户端实机现役型号（`missing_live_models == []`），以 `auto_selectable` 与 `filtered_out` 标注过滤原因，未探测时如实记为 `discovery_completeness: "unprobed"`。
- **输入分片体积上限、无头 Codex 三参数防派生与回执引用行号校验（`slice_budget.py`、`peer_agent.py`、`r6_verify.py`）**：新增 `slice_budget.py`，在派发前同步校验上下文窗口比例上限（不超过有效净窗口的 `40%`）与文件原始 UTF-8 字节上限（常规任务 `240 KiB`、`--audit` 独立审查模式 `120 KiB`），拒绝目录或通配符输入，并限制主会话单轮并发子任务数（`<= 6`）与单份回执字节数（`<= 4096 B`）；`peer_agent.py` 顶层退出码限定于 `{0, 1, 2, 3, 4, 5, 124, 130}`，无头 `codex exec` 分支显式追加 `--no-subagents`、`--disable multi_agent_v2`、`--disable multi_agent` 配合 `UGUARD_PEER_DEPTH=1` 实施单层防派生，支持排版引号折算配额错误识别、Antigravity `denied_actions` 分类、Codex 跨回合峰值输入统计、运行期有损压缩检测与审查结论自动降级（退出码 `5`）以及 `--allow-write` 越界修改自动回滚与未跟踪文件清理（退出码 `3`）；新增 `r6_verify.py`，逐处校验回执中的 `path#L<start>-L<end>` 原文件行号区间有效且无倒置越界，并拦截夹带预设结论暗示或本机用户主目录绝对路径的审查提示词。

### 零领域词典形式化前提核验与按附加结构递进的计算验证及写作规范

- **基于 Lean 4.36.0 `Init` 的零领域词典形式化前提核验器（`runtime/axioms/`、`KernelMetaAudit.lean`）**：退役绑定特定学科的静态概念词表、案例分册、JSON 推导脚本与公理专栏，重构为仅依赖固定版本 **Lean 4.36.0** `Init` 的 `lean/KernelMetaAudit.lean`（协议与 `I1`–`I13` 不变量载于 `formal-audit-spec.md`）；`audit-claim` 在编译前调用 Lean 原生解析器扫描语法树拦截 `#eval`、宏、`run_cmd`、`run_tac`、编译器属性修饰、项级 `set_option`、自定义归纳族与额外公理，将源码复制至全新临时目录重编 `.olean` 并以 `trustLevel = 0` 重放内核，校验受限 `Ctx` 字段文法与非退化模型约束 `ND(c)`，按矛盾阻断优先序输出命题诊断状态 `claim_status` 与已提交补充前提合取子句逐项不可删减性分级 `delta_status`；新增 `anonymize` 对非 `Init` 用户标识符执行一对一匿名重命名并隔离重编校验逻辑等价；定稿封版在真实交互终端经 8 位随机挑战执行 `lock-project` 生成工作区外五文件 SHA-256 锁定摘要（与 `.cae/project_anchors.md` 解耦），`audit-anchors` 单源复用 L0 CommonMark ATX 标题扫描并扩充数学极值术语防误判保护。
- **按附加结构递进的零脚本构造性计算验证与据实写作规范（`cae-numerical`、`cae-writing`）**：`cae-numerical` 作为零脚本按需方法论规范分发（配套 `references/verification-baseline.md`），第一级规定原命题定义与信息权限边界、未缩放原问题独立终验与原位状态事务保护、残差与真解误差界分及参考证据独立性定界、端到端全周期资源计量与多查询离线成本摊销及留出集防泄漏，第二级仅在原问题实际引入不等式约束（可行根、一阶 KKT 驻点及相对奇异值行归一化约束规范、最优性三层分离）、精确有理数域对称舒尔补 $LDL^T$ 与算子代数恒等式、参数延拓有向弧长追踪与简单分岔识别、或连续算子离散渐近收敛阶与特定连续介质物理结构时触发对应检验；`cae-writing` 统一核定唯一有效批次 `active_batch_id`，按各层已证实证据签发结论并引用 `cae-numerical` 披露实验指标。

### 只读角色泛化收紧、两张静态流程图与升级迁移说明

- **只读卡片泛化与权限收紧、钩子转义及静态矢量流程图（`runtime/l3_meta/`、`docs/assets/*.svg`、`.github/workflows/ci.yml`）**：移除旧版交互式 HTML 页面，由纯标准库 XML 转义确定性导出 `docs/assets/runtime-architecture-panorama.svg` 与 `docs/assets/axiom-machine-panorama.svg`；Antigravity 部署与升级保持宿主机 `~/.gemini/config/config.json` 与 `mcp_config.json` 零写入，POSIX 钩子采用单引号隔离命令替换，Windows Claude Code `settings.json` 钩子移除 PowerShell `& ` 前缀以适配 Git Bash，可执行程序探测剥离当前工作目录；四端 `readonly-*` 卡片全面收紧权限并将大文件止读保护泛化为大型二进制数据或场文件（如 `.vtk`、`.cgns`、`.h5`），`readonly-clean` 保持领域无关；`evolve.py` 纳入 `--no-subagents` 参数监控并严格校验跨侧布尔值 `adaptation_ok is True`；`charter_check.py`、`tests/run_mutation_gate.py`（14 项单点变异零幸存与基线预检）与持续集成全面切换至顶层 `VERSION` 与六包单向依赖架构。
- **从 `V7.0.0` 升级至 `V8.0.0` 的迁移说明**：（1）形式化前提核验：旧版 `slice`、`check-ir`、`export-packet`、`audit-doc`、`verify-cases`、`verify-references`、`verify-column` 与 `.lexlock.json` 已退役，形式化推导统一编写 `ProjectAxioms.lean` 与 `Claim.lean` 后调用 `cae_axioms.py audit-claim`（锁定用 `lock-project`，匿名化用 `anonymize`）；（2）课题基准文件与新增脚本：`.cae/project_anchors.md` 升级为新默认通用四节标题并整组兼容旧版四节标题，客户端随附 `cae-interop/scripts/slice_budget.py`、`r6_verify.py` 及完整模式下的 `cae-numerical/references/verification-baseline.md`；（3）无损升级清理：运行安装器升级时自动按哈希精确回收未改动的历史斜杠命令、`self-check`、跨目录清单副本及旧版受管文件，平滑剥离 `opencode.json` 已退役默认模型项，对受管清单与历史账本均未登记路径上的已有不同内容同名文件执行冲突保护，手改文件与 `*.local.*` 扩展均原样保留；（4）流程图路径：架构与形式化核验流程图固定于 `docs/assets/runtime-architecture-panorama.svg` 与 `docs/assets/axiom-machine-panorama.svg`。

## [7.0.0] - 2026-12-24

### 三层按需规则预算、五端子代理零压缩轻分片、五项受管技能与四端原生净室卡片

- **常驻规则体积预算与五端子代理零压缩轻分片（`global_rules.tmpl`、`AGENTS.md`、`charter_check.py`）**：将五客户端常驻全局规则精简为核心不变量（20 种客户端、平台与安装模式组合渲染后的 `global_rules` 均不超过 `2,560` UTF-8 字节），将仓库根目录 `AGENTS.md` 收敛至 `3,584` 字节以内，其余架构与规程通过相对链接回指 `CHARTER.md` 与 `docs/architecture-and-hooks.md`；补入本端与跨端子代理统一按目标模型自身上下文窗口不超过 `40%` 划分零压缩短生命周期分片（主控会话直传文件白名单与精确行号线索，不输入长篇原始会话日志），以及五端条件编译原生子代理说明（DSH 采用内置子代理，不注入外部卡片名称）。
- **新增第五项受管按需技能 `cae-numerical` 与全技能负向触发边界（`template/skills/*`、`deploy.py`、`charter_check.py`）**：将科学计算算子逐行核查、五项定量验收判据（单调收敛阶、保界全程极值、未归一化绝对守恒残差、端到端真实墙钟与峰值内存、机制触发与物理可行性）、纯数学定理与可选建模假设区分、三类偏差边界及重负载计算环境隔离抽离为第五项受管按需技能 `cae-numerical`；完整模式分发五项核心技能（`cae-interop`、`cae-history`、`cae-writing`、`cae-numerical`、`cae-axioms`），`--runtime-only` 模式仅分发 `cae-interop` 与 `cae-history` 并在模式切换时自动回收其余三项；全部受管技能 `description` 均控制在 `480` 字符以内（`cae-numerical` 不超过 `240` 字符）且声明显式负向不触发边界。
- **退役 `peer-*` 跨端包装卡片、四端原生 `readonly-*` 净室渲染与 Antigravity 插件严格规范（`agents_spec.json`、`render.py`、`deploy.py`、`plugin.json`、`clean-review.md`）**：退役全部 `peer-*` 跨端包装卡片并在升级时自动清理四端旧版卡片文件；四端统一由 `agents_spec.json` 单源渲染 `readonly-auditor`、`readonly-collaborator`、`readonly-reader` 与 `readonly-clean`（Antigravity 移除未映射的 `"finish"` 工具名，统一启用 `subagent: true`、`mainAgent: false` 及 `readonly-clean.md` 的 `inheritCustomizations: false`、`inheritMcp: false`；Codex `readonly-clean.toml` 启用 `skip_host_skill_discovery = true`；Claude Code `readonly-clean.md` 启用 `omitClaudeMd: true` 并由 `/clean-review` 委派；OpenCode `readonly-clean.md` 启用 `skill: deny`）；Antigravity 插件 `hooks.json` 采用相对路径 `./hooks/uguard_hook.py`，新增 `disable-model-invocation: true` 的手动斜杠技能 `skills/self-check/SKILL.md`，重写分发态 `author-inquiry-checklist.md` 相对链接，收敛 `plugin.json`（描述不超过 `160` 字符、`suggestedPrompts` 保留 3 项）通过 `agy plugin validate --strict`，保留 `state/handoff/policy.json`，并通过 `.user-guard-antigravity.json` 保护用户 `config.json`。

### L0 单源原语、L1 连续性零干扰快速路径与 Codex 0.180.0 历史归档六项修复

- **L0 末行结论解析、本机回执状态目录与只读 SQLite 快照防护（`runtime/l0_core/core.py`）**：新增 `parse_terminal_verdict`（仅匹配末非空行并校验首尾对称包裹标记）与 `local_state_receipt_dir`；`readonly_sqlite_snapshot` 补充对非空传统回滚日志 `-journal` 的拒绝保护，并在 `BaseException` 异常分支确保关闭数据库连接。
- **L1 连续性零干扰快速路径、分级健康提示与提取边界修复（`runtime/l1_continuity/`）**：移除零压缩场景下的 `phase-reanchor` 周期性重注入；Antigravity `PreInvocation`（`invocationNum != 0`）启用全区间流式 `checkpoint` 预筛快速路径，分级会话健康提示仅写入 `injectSteps[0].systemMessage.metadata.user_markdown`（模型侧 `systemMessage` 为空串，保持零模型上下文消耗）；将 `handoff` 计数迁至独立子目录 `state/handoff/counts/`；修复 `Stop` 阶段助手回复污染用户原话、正文普通提及 `/grill-me` 误触发续接以及课题活档案开头 YAML 分隔线引起的 Setext 二级标题粘连；`uguard_hook.py` 顶层统一执行 `transcript.is_subagent_payload` 短路放行与插件根目录 `Stop` 过滤。
- **Codex `0.180.0` `.jsonl.zst` 归档、重跑分片合并、超大库只读流式查询与 `stop-cwds.json` 扩容（`transcript.py`、`runtime/history/`）**：基于 Python 3.14 标准库 `compression.zstd` 支持 `.jsonl.zst` 有界流式读取；同 `sid` 重跑分片（`<sid>_<epoch_id>`，涵盖中间分片内部 `sid` 偏移与 `on-stop` 同源分片自动发现）按时间顺序与跨分片多重集去重合并入主归档（`revision=False`）；剥离 Codex `<skill>` 技能注入块并结构化格式化 `<send_user_message_question_reply>` 问答；超大 `thread_history_1.sqlite`（L1 超过 `256 MiB`、私人历史库超过 `512 MiB`）自动切换为只读 URI 流式查询（零字节 WAL 时附加 `?mode=ro&immutable=1` 以保持宿主机旁文件零残留）；`stop-cwds.json` 上限扩充至 `8,192` 条，优先保留命中 `exclude` 规则的条目与活跃尾部会话并持久化 `excluded_evicted` 粘滞标记。

### L2 跨端协议精简、五端无头流式水位遥测与双侧客户端基线同步

- **L2 跨端协议精简、前端参数校验与五端无头流式水位遥测（`runtime/l2_interop/peer_agent.py`）**：移除 `--outer-sandbox`、`--sandbox-sentinel` 与旧版启发式否决正则，统一委托 `core.parse_terminal_verdict` 与 `core.local_state_receipt_dir`，拒绝在前台交互或只读模式下附加 `--verify-cmd`；适配 Codex `0.180.0` 无头 `exec --effort` 与前台交互 `-c model_reasoning_effort=...` 参数差异，加固 `_parse_opencode_frontmatter` 的 Unicode 行分隔符校验；在五端无头事件流中以 $O(1)$ 内存提取峰值输入水位 `peak_input_tokens` 与内部压缩标记 `compaction_detected` 记入回执（完整统计含 `tool_use` 的 Claude `assistant` 帧，修正 OpenCode `step_finish` 缓存差值扣减以及未恢复 `part.error` 与 `retry` 事件中 `429`、`402` 状态码的配额耗尽归类，只读预设下若检出内部压缩且末行给出 `APPROVE` 则自动降级为 `needs_evidence`）。
- **Windows Codex 新默认安装路径探测、官方窗口差异只读建议与双侧客户端基线同步（`catalog.py`、`fleet_profile.json`、`evolve.py`、`cae-interop/SKILL.md`）**：补齐 Windows Codex 新默认安装路径 `%LOCALAPPDATA%/Programs/OpenAI/Codex/bin/codex.exe` 探测，提取 Codex `models_cache.json` 官方窗口元数据并在 `--full-scan` 只读输出 `context_window_drifts` 窗口差异建议，将 Claude `--autocompact` 纳入标志监控，校准 Antigravity `512000` 本端窗口审计基线与 Claude `deepseek-flash[1m]` 子代理基线并补充跨端有效窗口折算说明，同时将双侧已测客户端基线同步至 `agy 1.6.4`（桌面端 `2.43.1`）、`codex 0.180.0`、`claude 2.1.358`、`dsh 0.3.0-rc.5`（WSL 侧 `0.3.0-rc.4`）与 `opencode 2.6.7`（`subscription_matrix` 保持零改动）。

### 公理机器数学逻辑修订、子区域分域隔离与 Lean 4.36.0 内核重放加固

- **受控词表精确量化、关系引擎单调性修复与物理子区域互斥隔离（`concepts.jsonl`、`grammar_core.json`、`lexicon_core.py`、`lexicon_engine.py`、`sequent_engine.py`）**：补齐界面反对称对偶通量守恒的双子域外部源汇参数绑定，移除正权凸组合极值界的冗余超级累加器前提，将局部层粘合与汇合概念统一正名为“局部层重叠粘合定理”（`h_62bb7117a0ce`）与“局部层斯托克斯与全局连续参考空间汇合定理”（`h_c7d4b3cda35e`）并全称量化任意局部片截面对（级联更新 8 条关联概念 `cid`）；修复 `query_relation` 增强前提下的单调性反转与自反路径判定，将无推导路径且无冲突状态重命名为 `UNPROVEN_NO_GRAPH_PATH`；支持 `domain_scope` 物理子区域互斥隔离与纯字符串全局父假设保护，消除 `audit-doc` 对未覆盖文本的纯数学背书。
- **Lean 4.36.0 内核元审计、耦合定理、案例专栏修订与空时间窗重整修复（`KernelAudit.lean`、`CoreSignatures.lean`、`GeneratedLexicon.lean`、`CaseWitnesses.lean`、`cases/packs/*`、`docs/axiom-column/*`、`cae-axioms/SKILL.md`、`cae-history/SKILL.md`）**：修复 `KernelAudit.lean` 对 `Exists` 与 `Subtype` 的对称恒真及恒假判定；为 `OrderedValueDomain` 补齐正增量严格保序公理 `add_pos_lt`（排除幂等退化模型）并证明同轨线混沌放大与全域收缩互斥定理 `positive_lyapunov_and_global_contraction_inconsistent`；新增系统类二阶唯一性谓词 `HasUniqueSolution`、待定定理 `dae_pde_system_class_uniqueness_undetermined` 及构造性见证；为 `SheafOverlapGluingSpec` 补齐预层限制交换相容公理 `overlap_compat` 并直连界面跳变阻断见证；更正“四斜率分片线性凹齐次熵”定性，同步修订 `CAE-AX-0075`、`CAE-AX-0083`、`CAE-AX-0084` 与 `CAE-AX-0146`、参考手册及十篇公理汇编专栏（内置三模块合计 **451** 条公开定理：`CoreSignatures` 248 条、`GeneratedLexicon` 105 条、`CaseWitnesses` 98 条），并解除 `cae-axioms` 与 `cae-history` 在双端有效空时间窗（`no_match`）下的活档案重整死锁。

### 工作区扫描边界与迁移说明

- **工作区忽略目录对偶校验（`.gitignore`、`charter_check.py`、`tests/test_repo_hygiene.py`）**：建立 `.gitignore` 与 `charter_check.py` 忽略目录集合的对偶一致性校验，自动拦截已纳入 Git 跟踪的文件混入受忽略目录，以及正式 Markdown 文档指向受忽略目录的断链。
- **从 `V6.5.2` 升级至 `V7.0.0` 的迁移要点**：（1）公理标识与结构体符号更新：8 条重算的受控概念 `cid` 为 `h_1196b428112c`、`h_af47721e20d8`、`h_18cdd9c2892c`、`h_a5bc13fbd35a`、`h_62bb7117a0ce`、`h_c7d4b3cda35e`、`h_2d2545723cd0` 与 `h_e9c5d1edf05c`，相关层粘合结构体符号已更新为 `SheafOverlapGluingSpec`，引用旧标识的课题 `.lexlock.json`、`cases.local.jsonl`、`check-ir` 推导图或外部 Lean 模块须同步更新并重跑校验；（2）跨端卡片与参数退役：升级时自动清理四端 `peer-*` 卡片并部署四张 `readonly-*` 原生只读与净室卡片，`peer_agent.py` 已移除 `--outer-sandbox` 与 `--sandbox-sentinel` 参数且禁止在只读或前台交互模式下附加 `--verify-cmd`；（3）五技能完整分发与精简回收：默认完整安装分发五项按需技能，切换 `--runtime-only` 时仅保留 `cae-interop` 与 `cae-history` 并自动回收其余三项科研域技能。

## [6.5.2] - 2026-12-22

### 任务模式外层沙盒协同、全链路最高档模型锁定与 Windows 作业对象进程树回收

- **外层沙盒三因子负向探针证明与临时只读 `CODEX_HOME`（`peer_agent.py`）**：新增 `--outer-sandbox {none,gemini-task}`、`--sandbox-sentinel` 与可重复 `--allow-write <glob>` 参数，并在派生子进程前剥离外部环境变量 `UGUARD_OUTER_SANDBOX`。启用 `--outer-sandbox gemini-task` 时，先校验当前隔离用户目录与真实宿主机用户目录分离，并对未连接宿主机敏感目录（默认探测 `Desktop`、`Documents`、`Downloads` 或显式 `--sandbox-sentinel`）执行负向枚举与读取探测，确认外层沙盒访问拦截生效后，方为后台无头 `codex` 切换 `-s danger-full-access` 以消除双层 Windows AppContainer 嵌套冲突；同时在专用临时目录构造一次性 `CODEX_HOME`（仅有界只读复制 `auth.json` 与 `models_cache.json`，写出 `hooks = false` 的独立 `config.toml`，改用 `stdin=DEVNULL` 与 `-- <prompt>` 位置参数调用，对宿主机真实 `.codex` 目录保持零写入）。
- **`--verify-cmd` 后置终态快照、白名单越界回滚与 Windows 作业对象级联终止（`peer_agent.py`）**：在配置 `--allow-write` 白名单的可写任务中，于任务启动前备份工作区既有脏文件，并在 `--verify-cmd` 执行完毕后重新采集 Git 工作树终态快照，对超出白名单的变更（含自检脚本产生的副作用变更）自动回滚至调用前状态（返回 `scope_violation` 与退出码 `3`），同时完整保留无 `--allow-write` 时对超时或配额早停脏工作树继续运行 `--verify-cmd` 的既有行为；在 Windows 平台通过标准库 `ctypes` 挂载内核作业对象（`CreateJobObjectW` 配合 `JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE` 与 `TerminateJobObject`），确保受限沙盒内 `.cmd` 包装脚本派生的子孙进程树可同步级联终止而不残留目录句柄。
- **运行态与终态回执物理分离及全链路最高档锁定（`peer_agent.py`、`fleet_profile.json`、`agents_spec.json`、`render.py`）**：将启动占位文件拆分为独立的 `.running.json`（`O_CREAT | O_EXCL` 独占写入），终态回执写入 `.json` 并在云盘同步瞬态硬链接场景自动回退至 `.final.json` 或本机状态目录，同时在存在 `.cae/` 的课题工作区写出单次只读状态投射 `.cae/cloud_status/`，回执结构升级至 `schema_version: 3` 并记录结构化 `verdict`；将 `fleet_profile.json` 的主控 `orchestrator` 与 `antigravity.main_model_family` 锁定为 `carbon`（`high`），`swarm_worker_tier` 锁定为 `xhigh`，并在 `agents_spec.json` 全部 8 张 Codex 子代理规格卡、`render.py` 生成的 `.codex/agents/*.toml` 及临时 `CODEX_HOME` 中统一锁定 `gpt-6.3-astra` 与 `model_reasoning_effort = "max"`。

### L1 连续性步号去重、提问卡结构化提取、私人历史归属修复与 OpenCode `v2.6.6` 迁移

- **Antigravity `v2.42.0` 同步号重复输入过滤、提问卡答复提取与回执否决识别（`transcript.py`、`recovery.py`）**：在提问卡状态跟踪前先行按 `step_index` 过滤重复 `USER_INPUT` 记录，既保留 `CORTEX_STEP_TYPE_GENERIC` 中的 `A1:` 结构化提问卡答复与跨轮相同用户指令，又防止重复步号行重置待答提问卡或清零回合工具步数；在 `load_project_anchors` 标题与开头 YAML 分隔线之间补齐空行以避免 Setext 二级标题粘连；扩展 `collect_recent_receipts` 优先读取终态 `.final.json`、对超 `64 KiB` 或损坏回执回退流日志指针，并将 `exit_code == 0` 但含否决结论的审查回执归类为“审查否决”；在 `recovery.py` 与 `history_store.py` 同步增加 `sshpass -p`、命令行口令选项及 `expect` `send "...\r"` 脱敏规则。
- **Antigravity 会话课题归属、工作流 `finish` 交付提取与 `brain` 规划文档归档（`history_core.py`、`history_store.py`、`cae_history.py`、`history_schedule.py`）**：通过 `redactions/stop-cwds.json`（带 SHA-256 校验）持久化 `on-stop --cwd` 会话目录记忆，结合工具调用绝对路径提取（`_agy_tool_paths`）解决无顶层 `cwd` 会话落入未归类目录的问题；支持提取工作流子代理 `finish` 工具的结构化 JSON 结论作为可见助手文本，自动索引 `brain/<sid>/{implementation_plan,task,walkthrough}.md` 规划文档，并在回执归档中补充目标端、预设、结论、模型、挡位、自检退出码与内联 `final_text` 摘录；补齐 `cae_history.py` 的 `--scheduled` 与 `schedule --resume` 命令行入口及双侧路径边界校验。
- **OpenCode `v2.6.6` 配置键原地迁移与受管自检命令资源随附（`render.py`、`catalog.py`、`charter_check.py`、`deploy.py`、`self-check.md`）**：适配 OpenCode `v2.6.6` 配置规范，将受管默认项及升级合并中的顶层 `"subagent_depth": 1` 原地迁移至 `"experimental": {"subagent_depth": 1}` 并同步更新 `.user-guard-opencode.json` 路径记录，在缺失归属清单卸载时保护用户自配的 `"share"` 与 `"warming"` 字段；将 `docs/author-inquiry-checklist.md` 随附分发至各端 `skills/cae-interop/references/` 并更新 `self-check.md` 引用路径，重新生成 `docs/assets/runtime-architecture-panorama.{html,svg}`。

## [6.5.1] - 2026-12-21

### L2 跨端协作加固、OpenCode 只读 MCP 隔离与 `--verify-cmd` 完工自检

- **OpenCode 非终态退避豁免与 HTTP `402` 脱敏配额诊断（`peer_agent.py`）**：无头事件流仅对非错误态 `"type": "retry"` 速率限制退避予以豁免，等待客户端自动退避续跑而不误判失败（若退避后未再产生正常终态输出亦不将前序残片误判为完工）；多层级结构化 `"provider.quota"` 与整数或字符串状态码 `402` 精确归类为 `quota_exhausted`（退出码 `2`）停止，并在结构化回执 `error_detail`（无可见正文时同步写入 `summary`）中保留已脱敏邮箱与 `ya29.` 等令牌的可读错误原因。
- **OpenCode 无头只读预设外部 `mcp.servers` 自动隔离（`peer_agent.py`）**：`clean` 与 `review` 无头只读预设合并解析全局 `opencode.json` 与调用方环境变量 `OPENCODE_CONFIG_CONTENT` 中的 `mcp.servers`，经环境变量覆盖层自动为各未停用服务注入 `"disabled": true`（并在 `--dry-run` 回显时脱敏服务内部字段），磁盘原 `opencode.json` 保持零改动，`work` 与 `interactive` 预设原样保留已配置服务。
- **预写 `running` 占位回执、工作树变更差集与可选 `--verify-cmd` 完工自检（`peer_agent.py`）**：子进程启动前开启流日志行缓冲并向 `.json` 回执预写 `"status": "running"`（含 `pid`），通过外层 `try/finally` 与 `SIGTERM`（及 Windows `SIGBREAK`）温和信号转发保证正常结束、信号中断或异常退出时均原子写出 `"status": "completed"` 终态回执并清理临时会话与自检子进程树；在 Git 工作区内对比执行前后的 `git --no-optional-locks status --porcelain=v1 -z --untracked-files=all` 快照，将新增、重命名或复制文件及既有脏文件二次改写记入 `changed_files` 与 `changed_files_count`（排除回执自身目录，只读预设下检出违规写入即按 `readonly_violation` 判定失败并保持配额错误退出码优先）；新增可选 `--verify-cmd` 参数（只读预设与 `--readonly` 模式禁止附加并直接返回 `invalid_arguments` 与退出码 `2`；`--dry-run` 与回执同步回显脱敏后的 `verify_cmd`），在可写任务结束后（或超时 `124`、配额耗尽 `2` 但已产生 `changed_files` 且非外层中断时）运行宿主仓库确定性自检命令并记录 `verify_exit_code`，自检非零时将正常退出的调用判为 `verify_failed`（退出码 `1`）或在保留超时与配额退出码的同时前置标注 `[verify_failed rc=...]`。

### L1 长会话衰减交接提示、原话窄域凭据掩码与活档案预算对齐

- **跨入口单会话单次衰减交接提示与旧游标平滑迁移（`transcript.py`、`handoff.py`、`recovery.py`）**：无自定义策略文件时 `handoff.load_handoff_policy` 默认返回 `("advisory", 2)`（显式 `policy.json` 保留原缺省语义，设为 `"mode": "off"` 时全局静默），Antigravity 新 `CHECKPOINT` 压缩恢复同步计入压缩次数；`transcript.inspect_turn_activity` 单遍增量游标累计会话总工具步数 `total_tool_steps`、`checkpoint_count` 与单步上下文占用 `latest_context_tokens`（严格区分各端单步输入及缓存读取令牌与累计计费字段，并对缺少新增累计键的旧版游标自动从头补扫一次历史基数且不重置既有阶段标记）。当跨越长会话衰减阈值（单步上下文 `>= 360,000` 令牌、累计工具 `>= 400` 步或压缩 `>= 2` 次）时，在压缩恢复、20 步阶段收尾核对、清单收尾核对与新用户轮次首次越界之间共享状态锁内标志实现跨入口单会话单次去重交接提示，不在普通 `Stop` 强行触发额外模型轮次，后续常规轮次保持零注入以保护前缀缓存。
- **队列插话增量记录与窄域高置信凭据掩码（`recovery.py`）**：修复 Antigravity `invocationNum > 0` 轮次的用户队列新插话记录，按 `last_recorded_prompt_digest` 摘要变化及时写入 `user-words`；新增 `mask_sensitive_user_text` 窄域凭据掩码，在原话记录与恢复窗口中遮蔽 PEM 私钥块、`sk-`/`gh[pousr]_`/`github_pat_`/`AIza`/`AKIA`/`ya29.` 标准令牌、URL 内嵌口令段与显式口令键值（含带引号配置键值，跳过函数调用与常规类型注解），避免误掩码常见测试地址、端口、UUID、Git 哈希、数学公式与常规代码标识符。
- **四节活档案规范化正文 `2048` 字符配额对齐与运行态回执识别（`recovery.py`、`anchor_audit.py`）**：将 `DEFAULT_ANCHOR_BUDGET = 2048` 统一定义为规范化正文字符容量（标题前缀另计入外层总预算，压缩恢复配额设为 `min(2048, max(512, max_total_chars // 3))`），避免 `<= 2048` 字符的合规四节活档案第四节已否决支线被中段折叠；`anchor_audit.py` 对规范化正文超过 `2048` 字符的活档案发出 `ANCHOR_RECOVERY_TRUNCATION_WARNING` 告警。`recovery.collect_recent_receipts` 同步识别 `"status": "running"` 回执（安全区分进程存活与中断未完成）、无配套 `.json` 的孤儿 `*.stream.jsonl` 及非零 `verify_exit_code`。

### 文档单源同步与 V6.5.0 发布存证归档

- **跨端技能、只读子代理卡片与课题指南单源同步**：在 `template/skills/cae-interop/SKILL.md`、`template/_shared/agents_spec.json`、`docs/workflow-guide.md` 与 `CHARTER.md` 中同步只读子代理优先依据 `.cae/project_anchors.md` 单源指针定向读取与 `.gitignore`/`.ignore` 大目录隔离规范、HTTP `402` 多候选池按授权改派与唯一指定型号停机边界、Windows Codex 默认工作区沙箱阻断 `wsl.exe` 时的跨端源码修改与主会话 WSL2 编译解耦约定（以及 PowerShell 5.1 临时 `.py` 文件执行方式），并在 `peer-*` 卡片补充可写任务 `--verify-cmd` 说明；五端 `global_rules.tmpl` 保持 32 行零改动。
- **V6.5.0 公开存证归档**：归档 V6.5.0 的 Zenodo 固定版本记录（`10.5281/zenodo.25454266`）、Sectigo RFC 3161 时间戳凭证（`.timestamps/V6.5.0/{request.tsq,response.tsr}`）与 Software Heritage 目录核验记录（146 份文件逐一比对一致）至 `.timestamps/release-evidence.json`、`.timestamps/README.md` 与 `asset-licenses.json`。

## [6.5.0] - 2026-12-20

### 第五客户端 OpenCode 对称纳管、L0 只读 SQLite 快照消重与五端动态编排

- **第五客户端 OpenCode（`v2.6.5`）全链路对称纳管与 20 组合渲染矩阵**：将受管客户端由四端扩展为五客户端（`Antigravity`、`Codex`、`Claude Code`、`DeepSeek Harness`、`OpenCode`），`install.py`、`install.ps1`、`install.sh`、`render.py`、`deploy.py`、`probe.py`、`evolve.py` 与 `runtime_panorama.py` 同步支持 `--opencode-home`（单源复用 `catalog.resolve_opencode_config_dir`，优先 `OPENCODE_CONFIG_DIR`，POSIX 其次 `$XDG_CONFIG_HOME/opencode`，默认 `~/.config/opencode`）与 `--app opencode`（短别名 `oc`；Linux 与 WSL 未安装 OpenCode 时与 DSH 同级安全兼容）。安装期按受管区段合并 `~/.config/opencode/AGENTS.md`，非破坏性合并 `opencode.json`（幂等并入 `"-opencode.provider.openai-context-caps"` 解除 OpenAI 默认 272K 上下文限流，补齐 `openai/gpt-6.3-astra` 1.05M/922K 输入、`google-ai-plan` 1M、`deepseek` 1M/384K 与内置免费 `opencode/deepseek-v4.1-flash-free` 200K 窗口规格，设置 15% 自动压缩余量与 `subagent_depth = 1`，完整保留用户既有 `mcp` 与自定义 `providers`，并通过同目录 `.user-guard-opencode.json` 记录实际新增路径，使卸载时仅剥离所记且仍等于受管默认值的字段与插件，完整保留用户安装前已有的同值配置），同时渲染带 V2 `Permission.Ruleset` 默认全拒（首条 `*/* -> deny`）与 `*.env` 敏感文件读取拒绝规则的声明式只读权限 `agents/*.md`（其中 `readonly-auditor` 与隐藏净室代理 `readonly-clean.md` 均声明 `mode: all`）；`charter_check.py` 升级为 **5 客户端 × 2 平台 × 2 模式 = 20 种组合**内存渲染矩阵与五向专属词隔离核验。
- **五端跨端调用、选型卡与 `opencode.db` 只读增量历史归档**：`catalog.py` 支持 Windows 与 POSIX 多路径探测 OpenCode CLI（过滤桌面端 GUI 二进制与跨侧 `/mnt/<盘符>/` 包装器），只读检查 `opencode.db` `credential` 表与环境变量导出就绪供应商模型目录（零密钥、令牌与账号标签读取），补齐三配额池常用简称（`gpt`、`openai`、`gemini`、`ultra`、`flash`、`pro`、`free` 等），拒绝未映射的无供应商前缀型号，默认自动选型排除未显式点名的公共免费通道并尊重 `subscription_matrix.models` 的 `enabled: false` 停用配置；`select_card.py` 升级为五端离线 HTML 选型卡（标准输出严格 `<200` 字节）；`peer_agent.py` 支持 `--target opencode` 四类预设（无头模式统一启用 `--standalone --format json --archived` 独立进程树防止污染或挂起桌面服务，`clean` 预设启用 `--agent readonly-clean` 并注入 `OPENCODE_DISABLE_PROJECT_CONFIG=1` 与 `OPENCODE_DISABLE_CLAUDE_CODE=1`，裸机未部署受管卡片时自动生成临时只读覆盖层，执行结束后经独立会话进程树超时保护删除临时无头会话；前台交互模式下对客户端无法强制执行的只读或禁用技能约束显式报错拒绝）；`cae-history` 支持 `opencode.db`（`project`、`session_v2`、`session_message`、`session_part` 四表）只读 WAL 快照增量归档、内部子会话与临时归档探针跳过、`since --client opencode` 时间窗盘点、五端定时任务路径等价识别以及全局 `.config/opencode/`、项目级 `.opencode/` 与本地 `.local/share/opencode/` 云盘路径保护。
- **L0 单源只读 SQLite 快照原语消重与 `evolve` 模块化拆解**：在 `runtime/l0_core/core.py` 建立全仓复用的 `readonly_sqlite_snapshot`（在 `0o700` 专用临时目录内以 `O_NOFOLLOW` 与 `fstat samestat` 分块流式有界复制主库及 `-wal`、`-shm` 旁文件，以 `?mode=ro` 与 `PRAGMA query_only = ON` 无损合并最新 WAL 帧且对宿主机原库零写入、零锁干扰）与 `quote_sqlite_ident`，统一消重替换 `l1_continuity/transcript.py`、`history/history_store.py`、`l2_interop/catalog.py` 与 `l3_meta/probe.py` 中的重复快照复制与引号转义逻辑；将 `evolve.py` 中的 `audit_agent_configs` 按客户端拆解为独立子函数，补充 OpenCode GitHub `anomalyco/opencode` 发行源比对、`opencode.json` 272K 限流解除核查及双侧 WSL 新特性信号与兼容状态汇总，并将 `cc_switch` 参照基线同步至 `4.0.59`。
- **五大独立配额池分工、五份受管斜杠命令与维护者元思维自检模块**：新增 `template/commands/{grill-me,review,clean-review,peer-card,self-check}.md` 与 [维护者元思维自检清单](docs/author-inquiry-checklist.md)（同步纳入 `asset-licenses.json` 与 `AGENTS.md` 维护规程，日常常规对话保持零额外上下文消耗），五份命令模板携带 `<!-- user-guard:managed-command -->` 受管注释标记定向渲染分发至 OpenCode 与 Claude Code 的 `commands/*.md`（安装与卸载均记录并发快照且不覆盖、不误删未带受管标记的同名用户自建命令文件）；在 `global_rules.tmpl`、`fleet_profile.json`、`LEGAL.md`、`docs/research-ip-checklist.md`、`docs/ip-templates/collaboration.md` 与 `docs/workflow-guide.md` 中停用无法逐成员锁定最高档模型且强制隔离外部课题目录的 `/teamwork`，明确 `google-ai-plan` 与 OpenCode Zen 内置 `opencode/*-free` 免费模型通道的数据留存边界及 OpenCode 只读 `external_directory` 沙箱暂存规程，补充非职务个人独立成果署名一致性、核心源码与运行时动态加载及外部评测二进制 EULA 三层许可证穿透核查、Git 引用与对象库洁净导出以及多中心不可变公开存证前置防收编核查项，整理五大独立配额池分工及复杂大任务按拓扑（`/swarm`、`/run-workflow`、`/boost`、`/goal`、`/btw` 及五端原生规划与子代理机制）的动态匹配规程。

### 单仓双域深度解耦、平铺模块化、写作评测准则与多设备同步规程

- **顶层文档易变规模去重与单源集中**：清除 `README.md`、`AGENTS.md`、`CHARTER.md`、`docs/architecture-and-hooks.md`、`docs/workflow-guide.md`、`docs/axiom-machine-guide.md`、`CITATION.cff` 与 `template/user-guard/plugin.json` 中的公理词条、公开定理、结构体、案例及拓扑深度硬编码计数，统一回指 `docs/axiom-column/00-index-and-methodology.md` 与 `docs/assets/axiom-machine-panorama.html` 统计基准；`README.md` 保持在 6,000 字符以内。
- **科研公理域 11 模块平铺拆分与动态打包**：将 `runtime/axioms/` 拆分为 11 个职责单一的平铺标准库模块（`lean_registry.py`、`lexicon_core.py`、`anchor_audit.py`、`case_audit.py`、`lexicon_engine.py`、`sequent_ast.py`、`sequent_finite.py`、`sequent_lean.py`、`sequent_engine.py`、`panorama.py`、`cae_axioms.py`），维持单向无环内部导入与收窄至 `runtime.` 前缀的部署态回退导入；`deploy.py` 通过 `iter_flat_layer_scripts("runtime/axioms")` 动态枚举分发脚本，并在模式切换或升级时按受管词干精确清理退役脚本与字节码缓存，完整保留 `*.local.*` 与用户自建脚本。
- **完整模式与 `--runtime-only` 安装自测对称分流**：默认完整安装自测与 `install.py --verify-charter` 强制校验固定版本 Lean 4.36.0 内核重放；`install.py --runtime-only` 离线安装自测仅运行纯 Python 3.14 运行域单元测试套件，无需宿主机安装 Lean 工具链即可完成精简部署与 `--audit-upgrade` 一致性核对。
- **规则条件分层、五项写作与数值评测准则嵌入及多设备同步规程**：在 `template/rules/global_rules.tmpl` 与 `template/_shared/agents_spec.json` 中区分通用系统工程准则与科学计算、CAE、数值离散专项条款，并在 `global_rules.tmpl` 与 `template/skills/cae-writing/` 中嵌入五项实战写作与数值评测准则（全文一符一义符号唯一绑定、单章体裁边界与零越权预设、可识别偏差与积分逐点边界及相对完备声明、反稻草人三元缺陷区分，以及收敛阶单调性、保界全程极值、未归一化守恒残差、端到端墙钟与峰值内存、退出码不替代机制核验五项评测判据）；在 `prose-baseline.md` 增补十项科学计算不当比喻词与生造简称替换表，并将无歧义禁用词与退役简称同步纳入 `charter_check.py` 与 `tests/test_repo_hygiene.py`；在 `docs/workflow-guide.md` 补充基于 `git bundle`、分步安装预演与 `cae_history.py init --expect-library-sha256` 的多设备离线包同步规程。

### 公理图十四扇区四环防倒灌架构、全仓术语正名、Lean 4.36.0 定理与十分册案例升级

- **十四学科扇区四环对称架构与三级全序防倒灌**：将水平学科扇区由 13 个扩展为 `1+5+6+2` 四环架构共 14 个基本学科扇区，新增第 14 扇区 `statistical_thermodynamics`（平衡统计热力学与强度状态，无宏观时间演化算子），与 `rational_mechanics`（理性力学、世界管广延守恒与开放端口）形成上游正交双支线并交汇于 `continuous_dae_pde`；微调 `relativity_spacetime` 标题以涵盖伽利略叶状时空与动态弯曲度规分岔；将第 3 条贯穿底线（`error_residual`）规范命名为“分层可识别偏差、可测残差与全局连续参考空间”。防倒灌规则升级为四环三级全序强制校验：纯逻辑根零建模假设且零具体算术与布尔载体；纯数学核心四扇区（`algebra_operator`、`diff_geom_measure`、`param_manifold_nlp`、`functional_metric_space`）禁止直接或继承挂接 `H` 类经验假设，且严禁依赖物理、平衡统计热力学、连续演化及下游离散载体；平衡统计热力学支线严禁反向依赖时空度规、量子算子、理性力学、混沌、连续偏微分演化及离散载体；全部 12 个上游非离散扇区严禁依赖有限计算机器与晚绑定求积载体。同步在 `lexicon_core.py`、`lexicon_engine.py` 与 `sequent_lean.py` 接入内核常量级、全扇区传递闭包与纯逻辑根见证依赖隔离校验（`LOGIC_ROOT_WITNESS_DEPENDENCY_VIOLATION` 与 `PURE_MATH_HYPOTHESIS_LEAK`）。
- **全仓计算数学术语规范化与 Lean 4.36.0 符号正名**：为消除与计算流体力学及有限元中“交错网格（staggered grid）”的概念混淆，将参考空间结构体、非空见证、核心定理、案例见证定理与佯谬消解键统一正名为 `ContinuousC0ProjectedReferenceSpec`、`continuousC0ProjectedReferenceSpec_nonempty`、`continuous_c0_reference_exposes_jump_and_decomposes_finest_shift`、`c0_continuous_reference_exposes_broken_interface_jump_witness` 与 `same_space_vs_continuous_c0_reference`；全仓 Markdown 文档统一采用“全局 $C^0$ 连续参考空间”（纯文本、JSON 与 SVG 标签采用“全局连续参考空间”），并将“全局连续参考空间同残差投影对照定理”（`h_22da888bd65e`）、“预层斯托克斯与全局连续参考空间汇合定理”（`h_4c34134e0a78`）、“零测度点态极限本构直接代入假设”（`h_575cdbf8a7e4`）、“赋距观测空间五层可识别偏差窗口合成定理”（`h_e44baae46eea`）、“大基准偏移相对误差稀释定理”（`h_ae27ba16f45b`）、“实松弛平方等式流形切向驻点等价与各向异性投影停滞消解定理”（`h_bd28e41287db`）、残差容差上界及未超降阶的模型降阶等词表定义、案例、参考手册与专栏表述全面统一为规范计算数学书面语。
- **受控词表净化、四态规则扩充与 16 条核心概念锁定**：修订上游基础概念（`映射`、`零元` 等）及 5 条抽象算子名称并去离散化（`算子逆有界性`、`算子残差界`、`近似解误差上界定理` 等），剥离 7 条纯数学与抽象算子概念误挂的下位物理或连续演化副标签（其中“等变算子唯一解对称保持定理”归位纯数学 `h_167914706aa2`），为既有 3 条本构与凸熵词条补充平衡统计热力学副标签；单批新增 16 条核心受控概念（覆盖正定度规诱导体积测度、直积叶状伽利略时空度规、静态平衡统计系综正样本测度、零阶齐次强度势保测剪切不变与凹熵对偶、分相参考零点仿射平移强度差不变、零测度点态极限本构直接代入、宏观正测度闭合连续框架相对完备价值取舍、有限视界利普希茨受控闭合算子、有限孔径与有限观测窗不可确认、赋距观测空间五层可识别偏差窗口合成、奇异摄动与离散步长双极限不对易阶数退化、分部求和离散梯度与负散度伴随保持、零阶常数模态无滤波守恒与高阶耗散矩直和解耦、共轭强度势梯度二次型半正定耗散与原始梯度失配、实松弛平方等式流形切向驻点等价与各向异性投影停滞消解，以及态制备演化与有限孔径读出全链路复杂度下界），全库共 **141** 条现役受控概念（`P` 13、`D` 23、`T` 82、`H` 23，纵轴深度 $Z \in [0, 7]$，287 项受控逻辑词元 100% 消费、零未消费废词元）。四态逻辑扩充至 **6** 组互斥假设对、**4** 处认识论不完备断口与 **6** 处已证数学非蕴涵。
- **Lean 4.36.0 耦合定理、非退化见证与内核审计加固**：`CoreSignatures.lean` 扩充至 **246** 条公开定理与 **86** 个归纳结构类型（85 个多态结构体与 1 个纯逻辑两点归纳类型 `LogicTwoPoint`，`CORE_DECL_FACETS` 374 项与源码声明一一对应），消除既有结构体结论前置与未引用命题字段，新增多跳前提剥离、子域内部共享界面跳变、符号多项式原点斜率放大、仿射不变单调自然步、有限阶截断非闭合、休眠图块核外零脏页写回、无超降阶细网格遍历成本倒挂与跨集归一化标签泄漏等跨结构真实耦合定理；`GeneratedLexicon.lean` 单源导出 **105** 条公开定理与 **23** 个假设结构体（覆盖全部 141 条概念）；`CaseWitnesses.lean` 升级既有见证并扩充至 **97** 条非退化构造性见证（含 7 条纯逻辑根零算术载体见证）。三内置模块合计 **448** 条公开定理与 **109** 个归纳结构类型全部通过加固后的 `KernelAudit.lean` 内核重放：拦截 `allowOpaque` 绕过、跨定义辅助传递泄漏、`let` 及 β、η 归约死前提、退化合取与存在性空洞、手写投影伪装、`Empty`、`PEmpty`、`Unit`、`PUnit` 退化载体 `Nonempty` 伪见证以及 `unreferenced_prop_fields`，采用逐声明独立心跳预算（`Core.withCurrHeartbeats`）与零绑定早退保证批量元审计稳定收敛，并将 `unreferenced_prop_fields` 同步纳入 `cae_axioms.py` 与 `charter_check.py` 强制核验。
- **相继式演算核、十分册案例库、参考手册、专栏与双域全貌升级**：`sequent_engine.py`、`sequent_lean.py` 与 `sequent_finite.py` 接入内置定理传递假设锥（`decl_hyp_cones`）、`decl_used_arith_carriers`、全扇区传递闭包核查、有界单次内存读取与 `evaluate_with_vacuity`（修复空论域、前提顺序敏感与析取项污染），加固 `lean_adapter` 白名单与 `_compile_dag_to_lean` 变元捕获防护；`lexicon_engine.py`、`case_audit.py` 与 `anchor_audit.py` 改进 CommonMark 掩蔽、四段结构体字段校验、参考手册动态读取防倒灌规则标识、零回显脱敏审计与 Windows 盘符相对路径拦截。十分册机制案例源文件 `cases/packs/01..10_*.jsonl` 新增 27 条去背景脱敏普适案例（`CAE-AX-0136..0162`，单源编译至 `cases/cases.jsonl` 共 **162** 条，正例 46、反例 50、谬误 46、表观佯谬 15、载体勘误 5），补齐第 09 分册至 8 条并修正既有案例命名与关联；4 册参考手册核验 164 处 Lean 符号，10 篇专栏与 162 条案例逐项核对一致。`panorama.py` 修复方向切换交互故障，按 `analyzePair` 结果动态映射预设按钮样式，升级为 `1+5+6+2` 四环 14 宏簇、12 组一键演示预设、动态扇区计数与完整底线短标题（141 × 141 共 19,881 组概念对前后端四态与路径顺序零差异）；`runtime_panorama.py` 动态排布 11 个公理平铺模块、补回 `transcript_events` 并升级为五端分发拓扑；重导出双域离线全貌资产 `docs/assets/axiom-machine-panorama.html`、`docs/assets/axiom-machine-panorama.svg`、`docs/assets/runtime-architecture-panorama.html` 与 `docs/assets/runtime-architecture-panorama.svg`。

### 跨代历史退役白名单、Windows 扩展长路径、五端全载体核查与运行域稳定性提升

- **全历史 Git 标签受管退役白名单与归属防护（`deploy.py`、`render.py`、`test_l3_meta_install.py`）**：依据 `V1.0.0` 以来全部历史标签的受管模板差集，补齐旧版钩子子模块（`_lib/shell_lex.py` 等）、`V3.x` 至 `V6.3.x` 旧参考手册与旧分层案例目录（`cases/packs/L0..L2H`）以及 `V5.x` 至 `V6.0.5` `cae-harness` 内部脚本退役清单；保留 `hooks/_lib/__init__.py` 空包标记防止 PEP 420 命名空间劫持；限制空目录回收仅作用于显式退役旧目录树及其父链，保护用户自建空目录；Claude 旧 `router/README.md` 退役前核验专属路由资产指纹，自定义钩子引用扫描兼顾 `settings.json` 与 `hooks.json` 并按词元精确匹配；`_managed_command` 限定用户主目录层级前缀防止误删项目工作区级 `.claude/hooks/`；强化 Antigravity 安装与卸载双向归属核验，采用有界读取与按 POSIX UID 隔离的 `0o700` 沙箱备份目录；新增模拟 `V6.0.5` 完整旧目录升级归零、全历史标签零遗漏差集及越界防护回归测试。
- **Windows `>= 260` 字符扩展长路径全链路支持（`core.py`、`l1_continuity`、`history`、`l2_interop`、`l3_meta`）**：在 `core.py` 建立严格的本地扩展路径前缀归一化与转换原语，仅接受合法的 `\\?\<盘符>:\` 本地绝对路径，拒绝驱动器相对路径、`\\?\UNC\`、网络共享与 `..` 越界，并将原子写入临时文件名缩短为 `.t<10hex>`；全链路贯穿 L1 原话记录、去重锁与课题基准读取、`cae-history` 建库、遍历、解压、云盘虚拟盘识别与 SQLite 只读快照、`peer_agent.py` 回执与流日志写入、`select_card.py` 回退路径、`catalog.py` 与 `probe.py` 只读快照查询以及 `deploy.py` 仓内模板读取与备份目录，确保在未开启系统长路径开关的 Windows 深层中文目录下稳定运行且不向外输出 `\\?\` 前缀。
- **五客户端全载体探测、双侧 CC Switch 只读审计与跨端调用加固（`catalog.py`、`peer_agent.py`、`select_card.py`、`probe.py`、`evolve.py`、`install.ps1`）**：Antigravity 锁定日常账号登录模型树（`gemini-4-neon`、`gemini-4-carbon`、`gemini-4-hydrogen`，默认 `high` 挡位；`gemini-helium` 默认停用并保留显式点名原样传递，支持 `off` 向 `none` 的挡位映射与临时接口覆盖只读双态检测）；Claude Code 锁定 CC Switch DeepSeek 官方兼容配置（`k3.1-pro[1m]` 默认停用，禁用切断配置与钩子的 `--bare`、`--restricted`、`--safe-mode`，拦截跨供应商卡片混用）；Codex `0.178.0` 统一顶层 `-a never` 参数位置、桌面端与 WSL `/mnt/<盘符>` 包装器过滤及 `[features]` 解析；DeepSeek Harness `0.3.0-rc.3` 后台无头模式经临时 `--patch` 文件禁用四项技能插件以支持 `--preset clean`（前台交互 `dsh web` 仍显式拒绝无技能组合），OpenCode `2.6.5` 无头模式经 `--standalone --format json --archived` 与声明式只读代理实现零残留净室审查。跨端调用对模型名（兼容 `provider/model` 与 `[1m]` 后缀）及推理挡位实施严格校验（拒绝不支持挡位、严禁静默降级），在前台 `codex` 调用提示词前插入 `--` 分隔符；Windows 侧将标准 npm `.cmd` 包装脚本解析为 `node` 与入口脚本直接调用，对其余批处理拒绝含命令解释器元字符的参数；对 `cc-switch.db` 与 `opencode.db` 统一经 L0 `readonly_sqlite_snapshot` 有界 `O_NOFOLLOW` 临时快照读取主库及 WAL、SHM 旁文件，并对动态 `enabled_*` 列名实施正则白名单与 `quote_sqlite_ident` 引号转义；脱敏 `ANTHROPIC_BASE_URL` 凭据与查询串、选型卡提示及回执摘要令牌，确保选型卡输出严格低于 200 UTF-8 字节；补齐 POSIX 进程组强制终止、Windows `taskkill.exe` 限时调用、`UGUARD_PEER_DEPTH` 畸形值拒绝与 `XDG_CONFIG_HOME` 沙箱隔离。`install.py --full-scan` 扩展覆盖五端命令行、桌面端、编辑器扩展、WSL 侧 CC Switch 数据库、双侧版本滞后告警（`cross_side_version_lags`）及代理接管状态只读审计，对 240 字符 WSL 错误尾段仅脱敏密钥令牌；`install.ps1` 按版本号降序选择 `cpython-3.14*`；`charter_check.py` 将部署态双导入检查收紧至全部 `runtime` 导入语句；`tests/test_repo_hygiene.py` 覆盖 `.timestamps/` 非二进制文件、UTF-8 无 BOM 与纯 LF、`.jsonl` 逐行解析、`CITATION.cff` 发布日期校验及退役术语永久拦截；持续集成补充 Lean 4.36.0 下载超时重试、官方 SHA-256 校验与 `--runtime-only` 无 Lean 隔离作业。
- **L0 文件锁、L1 连续性钩子与 `cae-history` 转录提取加固**：`core.advisory_file_lock` 移除 Windows 加锁前零字节预写竞态并增加打开后 `fstat` 同节点校验，`core.read_bounded_bytes` 新增 `allow_zero_nlink` 支持云盘虚拟挂载；`recovery.phase_anchor_lock` 锁失败绝不无锁放行，外层调用方捕获异常保持主流程稳定，配置整数解析改为严格 `type(x) is int` 并拒绝布尔值与负计数；`transcript.py` 修复中间重试错误导致后续已完成回复粘滞标记中断、外层 `<USER_REQUEST>` 剥离误截正文引用、辅助行与 `subagent` 布尔判定，以及 `valid_session_id` 拒绝点开头和 Windows 保留设备名；`uguard_hook.py` 补齐 Antigravity 子代理放行与异常场景显式合法 JSON 输出；`cae-history` 升级可见性提取至 `visibility-v12`（自动迁移 `v6..v11`），去重 Antigravity 同目录 `transcript.jsonl` 与 `transcript_full.jsonl`，补齐 `CORTEX_STEP_TYPE_USER_INPUT` 中 `userInput.items` 与 `plannerResponse.content` 提取、DSH `0.3.0-rc.3` `role="tool"` 工具结果过滤、Codex `0.178.0` 外层 `session_id` 重置卡片追踪器、OpenCode `2.6.5` `question` 提问卡及工具事件提取，以及 `on-stop` 锁忙结构化跳过（`reason="lock_busy"`）；`history_schedule.py` 对 6 份脚本做整体哈希比对，纳入五客户端受管目录等价识别，并修正含空格用户名脱敏与本地 NTFS 盘符误判。

### 迁移说明

- **公理受控概念 `cid` 与 Lean 符号更新**：本版本完成全仓计算数学术语规范化（`ContinuousC0ProjectedReferenceSpec`、“全局 $C^0$ 连续参考空间”、本构直接代入、大基准偏移与各向异性投影停滞等），修订了上游基础概念（`映射`、`零元` 等）的规范定义，对泛函赋距扇区 3 条概念执行去离散化更名（`算子逆有界性`、`算子残差界`、`近似解误差上界定理`），并将“等变算子唯一解对称保持定理”归位纯数学扇区（`h_167914706aa2`）。因 `cid` 按上游依赖图内容寻址计算，相对 `V6.4.0` 共有 107 条既有概念重算了 `cid`（连同新增 16 条核心概念合计 141 条）。本机 `cases.local.jsonl`、课题 `.lexlock.json`、外部 Lean 模块或 `check-ir` 推导图如引用 `V6.4.0` 旧标识与旧定理名，请对照新版 `concepts.jsonl` 与 `CoreSignatures.lean` 更新后重新运行 `cae_axioms.py verify-cases`、`audit-doc`、`audit-lean --run-lean` 或 `check-ir`。
- **五客户端升级与跨历史版本清理**：升级或首次接入 OpenCode 时，请先运行 `.\install.ps1 --app all --dry-run --yes`（Linux 与 WSL 运行 `bash ./install.sh --app all --dry-run --yes`）核对预演清单，再执行正式安装与 `--audit-upgrade`；安装器将先备份再移除历代退役受管文件与空目录，依据 `.user-guard-opencode.json` 仅回退实际新增的 `opencode.json` 默认项以保留用户原有同值及自定义 `mcp`、`providers` 配置，对未携带 `<!-- user-guard:managed-command -->` 受管注释标记的用户自建 `commands/*.md`（含同名文件）不覆盖、不误删，并完整保留 `fleet_profile.local.json`、`cases.local.jsonl`、自定义钩子及受管区段外的个人规则。

## [6.4.0] - 2026-12-18

### 公理机器第一性原理重构：无仓库层号三维单向无环公理图与四态逻辑

- **公理机器与配置仓库分层脱钩**：废除受控词表、案例包、专栏元数据与相继式演算核中耦合仓库运行架构的 `layer`（`L0/L1/L2H/L2E/L3`）与 `rank` 字段，将 `grammar_core.json` 升级为 `cae_grammar_core_v2`。公理图与本仓库运行域代码之间无导入依赖，由 AST 边界测试校验。
- **纵轴单向深度 × 13 基本学科扇区 × 4 贯穿底线**：全图自动计算严格无环纵轴拓扑深度 $Z = \mathrm{topo\_depth} \in [0, 7]$（任意依赖边严格满足 $Z_{\mathrm{up}} < Z_{\mathrm{down}}$，前提永不回环为推论），水平展开 13 个可交叉调用的基本学科扇区（纯逻辑根 `logic_identifiability` 强制零 `Int/Nat/Bool`、代数算子与局部预层、微分流形与外微分及双线性度规张量、测度论与滤子鞅及随机微分 `measure_stochastic`、参数流形与广义非线性规划、泛函赋距空间、广义相对论动态时空度规、量子非对易投影测量、理性力学开放端口、混沌与正李雅普诺夫跨尺度、连续 DAE/PDE 演化约束残差系、冯·诺依曼有限计算机器算术、晚绑定求积载体与 $C^0$ 错开参考及全成本），并贯通 4 条底层脉络（`knowability`、`finite_machine`、`error_residual`、`cost_vs_cert`）。
- **词类收纯与全词类防倒灌**：顶层词类收纯为正向构造四元组 `P`、`D`、`T`、`H`，移除第 5 类 `X` 禁用词与伪扇区 `isolated_dogma`，缺前提跳步的具体误用统一归位至案例库，由相继式前提赤字判定，不再依赖有限黑名单；清退语法核中的学科工况短语黑名单，`non_sequitur` 字段仅以本层及上游受控术语表述；移除不可连线的 $Z=0$ 孤点 `Core.Int`。`anti_backflow_rules` 扩展为全部 11 个上游纯逻辑、纯数学、连续物理与连续 DAE/PDE 扇区的全部词类均严禁依赖或混挂下游有限计算机器算术与晚绑定求积载体扇区；同时剥离若干上游概念误挂的下游扇区标签，并将泛函赋距扇区的网格族收敛结构去网格化为索引族一致逆稳定收敛界（`UniformFamilyConvergenceSpec`）。Lean 内核依赖对齐同时检查 `GeneratedLexicon` 声明实际使用的 Core 声明：纯逻辑根词条只能使用逻辑根扇区声明，上游 11 个扇区的词条不得使用离散载体扇区声明（`KERNEL_CORE_REF_FACET_VIOLATION`）。
- **四态逻辑与爆炸原理**：任意节点组合严格区分四态：无矛盾单向多路径、认识论不完备断口（`epistemic_gaps`，3 处：广义相对论与量子力学统一边界、一般非线性 DAE/PDE 全局解唯一性与相对连续精确解误差、正李雅普诺夫混沌超视界点态轨线）、已证数学非蕴涵（`proven_non_entailments`，3 处：局部一阶驻点与全局最优、正权求积节点非负与连续内点全域非负、有限维边缘投影测度同像与非平稳扩散全路径概率律，均显式关联替代证书链）以及互斥爆炸（`mutex_hypotheses`，4 组：动态时空度规曲率响应与无源刚性平直时空背景、量子非对易投影反作用与零反作用只读观测、正李雅普诺夫无视界发散与全域一致收缩、零二次变差光滑路径与非退化布朗扩散）。词表核验、案例库核验、相继式演算核（`check-ir`，9 项自测）与文稿核对（`audit-doc`）均对互斥前提共现执行常驻阻断；断口与非蕴涵登记项按两端继承假设锥做传递互斥检查，杜绝把间接互斥对误登记为断口。
- **跨扇区显式前提边与母公设去特例化**：补齐只读观测通道零回灌轨迹不变定理向无泄漏强基线全周期摊销达标定理、全称量词论域反变性向广义非线性规划全局下界证书定理与子集非负覆盖振荡余项界定理的单向前提边；新增几何层面的无源刚性平直时空背景假设（伽利略平行轴变换下沉为其下位力学推论）与跨学科运动奇异面通量跃度平衡假设；在测度论扇区新增有限维边缘投影测度同像不可分定理，承载有限边缘投影与全路径测度之间的已证非蕴涵边界。

### Lean 4.36.0 内核扩展、普适机制提纯与反空洞审查

- **三模块规模**：`CoreSignatures.lean` 193 条公开定理、60 个多态结构体；`GeneratedLexicon.lean` 90 条公开定理、18 个假设结构体；`CaseWitnesses.lean` 66 条构造性见证。总计 **349** 条公开定理与 **78** 个结构体全量通过 `KernelAudit.lean` 重放，125 条词表声明依赖全部对齐。
- **普适机制提纯**：对照若干科研文稿中的推导，提纯 25 项与具体工程对象无关的普适机制并完成内核证明，包括乘积域截面冻结次优上界、等变算子唯一解对称保持、守恒总能量耗散与分项逆号恢复并存、加性基准平移差值不变与比值破缺、常数模态配对归零非蕴涵点态归零、单向必要条件反例必存与选支充要补齐、可测状态子域本构闭合保持、隐式多值约束单支选择次优上界、乘积包络下界松弛非对称裕度、守恒库存全视界安全保持与前段截断非蕴涵、代表体元尺度分离与半正定各向异性张量耗散保持、串联分层冻结可行域投影与下游有损匹配裕度保持、异尺度归一化加权序不变与未归一化加和序反转、大基数垫高相对误差稀释等定理，并为若干原无下游定理的 `H` 假设补齐下游 `T` 节点。
- **反空洞审查修订**：经两轮独立只读审查，修正 7 项严重与 14 项一般问题，消除结论前置于结构体字段、未消费中间前提、跨类型脱钩与退化伪见证（例如改为构造性存在量词见证、在闭区间上证明局部极小点的截断次优见证、将耦合预测量与参数显式绑定）；相关 9 条概念的内容寻址摘要 `cid` 随之重算。

### 带类型相继式演算核与核验工具加固

- **多步推导图编译（`sequent_engine.py`）**：`check-ir` 对未满足的有限模型定义域前置条件显式返回 `FINITE_DOMAIN_PRECONDITION_VIOLATED`；新增 `binder_order` 与经白名单校验的 `lean_adapter` 结构体构造适配器（支持 `builtin_lean_theorem` 与 `lean_file`）；`_compile_dag_to_lean` 将覆盖 `open_premise`、`object_proof` 及全部 23 项标准逻辑与等式规则的多步有向无环推导图编译为组合 Lean 4.36.0 模块，经内核重放后可获得 `KERNEL_VERIFIED`。
- **Lean 宇宙多态与内核审计**：`CoreSignatures.lean` 使用独立宇宙变量 `universe u v w r s`，`GeneratedLexicon.lean` 按多宇宙参数（`universe u0..u5`）导出；`KernelAudit.lean` 新增公开声明算术载体统计（`decl_used_arith_carriers`）与未引用命题字段检测（`unreferenced_prop_fields`），`lexicon_engine.py` 据此校验纯逻辑根声明零算术载体（`LOGIC_ROOT_KERNEL_ARITH_POLLUTION`），覆盖 `CaseWitnesses` 与外部 `--target` 模块。
- **文稿与档案核验**：`audit-doc` 增加零宽字符索引映射、代码块与公式掩蔽、数学极值专名与否定推演句式豁免，以及 `ORPHAN_LEXLOCK_BINDING`；`audit-anchors` 增加路径安全校验与 `ANCHOR_SEC2_MIXES_RETIRED_BATCH`；`verify-column` 支持转义竖线与行内公式的表格拆列，新增 `COLUMN_MALFORMED_CASE_ID` 与 `COLUMN_ORPHAN_FRONTMATTER_CASE_ID`；`export-panorama --include-local` 拒绝写入上游仓库内的任何路径。

### 案例库、参考手册、专栏与离线三维展示系统

- **平铺十分册机制案例库**：`cases/packs/01..10_*.jsonl` 单源编译为 `cases/cases.jsonl`，共 **135** 条 `KERNEL_VERIFIED` 基线案例（统一编号 `CAE-AX-0001..0135`；正例 41、反例 38、谬误 38、佯谬 14、载体勘误 4，佯谬覆盖全部 13 条消解轴），全部为与具体工程对象无关的普适机制表述。
- **参考手册与专栏**：4 份去层号参考手册 `references/01..04-*.md`（旧 4 份 `layer*.md` 列入 `deploy.py` 退役清理清单），新增 `verify-references` 对手册中 112 个反引号 Lean 声明执行确定性静态核验；10 篇全脱敏专栏 `docs/axiom-column/00..09-*.md`（新增专题八与专题九）经 `verify-column` 逐项核对 135 条案例。
- **检索增强**：`slice` 支持中英文受控分词与尾缀（定理、假设、条件、准则、律）剥离容错评分，命中案例时将其 `concept_cids` 及上游闭包回填至子图；精确案例编号查询仅返回对应案例。
- **离线三维展示系统（`cae_axiom_panorama_3d_v3`）**：`runtime/axioms/panorama.py` 导出零外链原生 HTML5 `<canvas>` 交互视图 `docs/assets/axiom-machine-panorama.html` 与矢量图 `docs/assets/axiom-machine-panorama.svg`。首屏默认全收起为 13 个扇区宏簇，“回到初始视角”与“重置布局”分设；纵轴如实标注原始根概念与推导步深；逻辑前提边为主干实线并主导锥体折叠，参数类型承载边默认隐藏；展开态对选中、路径、悬停与近景节点显示标签（超长截断）；搜索覆盖真实 Lean 定理名与案例标题；组合分析命中断口或已证非蕴涵时置顶显示裁定；提供 10 组一键演示预设（含全部 4 组互斥预设）。
- **使用说明与定位链接**：全貌网页首次打开时自动显示使用说明卡片（说明视图内容、读图要点与操作示例，可勾选“不再自动显示”；经定位链接打开时不弹出，直接定位），顶栏常驻“使用说明”按钮；支持 `#q=<检索词>` 与 `#pair=<起点 CID>,<终点 CID>` 定位链接：`#q=` 唯一命中时自动展开并选中节点，多处命中时列出候选；`#pair=` 设定起止节点并给出四态裁定。演示预设、替代终点与定位链接共用同一聚焦实现。新增 `docs/axiom-machine-guide.md`，按“智能体发起核查、网页人工核对”的方式说明提问示例、读图、典型核对任务、操作速查与命令对照；`cae-axioms/SKILL.md` 规定智能体在结论涉及具体概念、案例或四态裁定时导出课题内视图并附定位链接。

### 运行域稳定化与工具链基线更新

- **L1 连续性钩子**：`uguard_hook.py` 检测到 `UGUARD_PEER_DEPTH` 时直接放行跨端后台子进程；`transcript.py` 剥离用户文本尾部注入的 `<SYSTEM_MESSAGE>` 块，将 `apply_patch` 计入工具调用步数，且仅在 `<ADDITIONAL_METADATA>` 块内识别 `<GRILL_ME>` 与 `<TEAMWORK>` 宿主标记；`handoff.py` 的悬空选项引出判据限定于句末，豁免选型卡链接（`peer-card-*.html` 或 `--card`），并在两类宿主标记并存的规划交付轮次避免重复续接。
- **私人历史库（`cae-history`）**：只读 `status` 在云盘目录缺失或离线时不创建目录；`since` 显式区分 `cwd_unmatched` 并阻止推进 `last_reorganized_at`；路径排除与项目标识比较在 Windows 与 WSL `/mnt/<盘符>` 路径上大小写不敏感；链接脱敏对含查询串、凭据或敏感片段的链接整段遮蔽（含括号截断后的残余查询串），并覆盖正反斜杠两种 WSL UNC 家目录写法。
- **L2 跨端协作**：`catalog.py` 在保留 `active_model` 的同时输出生效模型 `effective_model`，默认路径同样校验推理挡位；`peer_agent.py` 主、备回执目录均不可用时输出结构化错误并以退出码 2 结束；`cae-interop/SKILL.md` 保留完整回执判读规则。`fleet_profile.json` 启用 `compatible_agents`，使 Claude Code 与 DeepSeek Harness 共享 DeepSeek 模型定义，将 `deepseek-flash` 与 `deepseek-flash[1m]` 标记为轻量级，调整 `review`、`math`、`code` 角色的推荐顺序并新增 `writing` 角色（经用户批准）。
- **L3 装配与核验**：`charter_check.py` 将 `NOTICE` 与 `LICENSE` 纳入隐私扫描，核对 `asset-licenses.json` 的 SHA-256，并识别 WSL 家目录路径；`render.py` 补全 `\b` 与 `\f` 的 TOML 字符串转义；`deploy.py` 将保留提示改写至标准错误；`evolve.py` 版本号比较补零，指南缺失时显式报出；`install.ps1` 保护 `PSNativeCommandUseErrorActionPreference` 与参数原样传递，仅对输出 JSON 的子命令截获标准输出，安装与预演直接显示进度。
- 将 `template/skills/cae-interop/fleet_profile.json` 中 Claude Code 实测命令行基线同步至 `2.1.351`；在根目录 `AGENTS.md` 中沉淀公理机器“大逻辑层 → 次逻辑层 → 表达与双域全景单源重导出”自顶向下维护规程，并将封版前四阶审校规程更新为去层号命名。
- 全部非 `.ps1` 受管文本文件统一为 LF 换行；持续集成单任务限时由 15 分钟放宽至 30 分钟，以容纳 349 条定理的 Lean 内核重放与 8 套单元测试。

### 迁移说明

- 本机 `cases.local.jsonl` 须移除 `layer` 与 `rank` 字段，并改用新的平铺编号与现行概念 `cid`；升级后运行 `cae_axioms.py verify-cases` 定位失效的概念引用。
- 课题文稿或推导图如引用旧 `X` 类禁用词条、旧网格族收敛结构名或已改名的奇异面跳跃母假设，须按新词表改写后重新运行 `audit-doc` 与 `check-ir`。
- 私人历史库在 Windows 侧“待确认项目”的归档标识改用新的路径键算法，升级后同一来源会生成新的 `case-` 标识，云盘中可能留下按旧标识归档的重复目录；核对内容一致后可手动删除旧目录，或保留待下一版迁移工具处理。

## [6.3.1] - 2026-12-17

### 安装、迁移与环境核对

- 安装、预演、卸载、`--audit-upgrade` 和 `--full-scan` 使用一致的客户端范围和安装模式。精简安装的检查不再把跳过的科研技能列为缺失。Windows 联动 WSL 时先核对对侧预演，分侧操作使用 `--local-only`。
- 规则更新和卸载保留受管区段外的编码标记、空格和换行。安装器按 TOML 表的实际含义识别 Codex 特性开关与 Zotero 设置，受管钩子和个人钩子共用事件时逐条处理。内联 `mcp_servers` 表下也能补齐或拒绝 Zotero 配置；空白 JSON 配置按空对象处理，畸形 JSON 与重复字段仍拒绝。
- 各端配置在修改前统一检查。按清单备份并移除旧文件，保留自建文件和私有扩展。发生异常时按改动顺序逆向恢复；对侧联动失败时本地自动回滚，回滚未能全部恢复时仍输出备份位置与失败清单。非交互写入必须显式使用 `--yes`。指定自定义路径时，每个选中客户端都须使用独立目标目录，预演同样适用。历史升级清单补入 V6.0.x 的 `cae-harness/scripts/_harness/catalog.py`，审计与预演同时报告空遗留目录。
- 扩展版本按编辑器市场和目标平台分别查询。扫描报告显示同一命令行的多个副本和版本差异。Linux 入口保留可执行权限，压缩包解压后也可使用 `bash ./install.sh`。

### 会话与跨端协作

- 转录游标核对会话、文件标识、修改时间、系统记录的变更或创建时间及已读边界。替换、截短或样本变化时重新读取，用户长输入只在游标内保留内容摘要。收尾路径在游标重置时同步清理旧阶段标记。
- 后台回执区分实际退出码、可见答复、失败事件和会话清理状态，并记录 `launch_failed`、`stream_failed`、`process_failed` 等启动、事件流与进程执行失败。标准错误与中间进度不能替代答复。无有效正文时即使子进程返回零，调用仍返回非零状态。Codex 的配置类 `item.completed` 告警不计为失败，真实错误与中止事件按失败处理。
- 默认安装和精简安装均保留完整的安装前自测。执行自测需 Python 3.14 及以上版本和 Lean 4.36.0。

### 数学推导与科研文档

- `check-ir` 只在具有实际重放依据时报告签名已核验。重复前提按类型语境和约束变元的等价关系合并，保留来源节点。新增全部标准规则及兼容名称的正反例检查。
- `verify-column` 逐项检查公共案例表，核对类别、反例作用域、错误位置、佯谬消解依据、勘误类型、分册和定理登记，并要求每行恰为四列。`slice --query` 可直接使用完整案例编号。
- 订正专题表中的 12 处类别差异。明确语义三态互斥所需的可满足条件、无源压力跳跃的充分条件、网格族误差界与收敛的区别，以及写回规则和双参数极限见证的适用范围。恢复 CAE-L2E-0011 的留出确认与摊销联合表述，补齐 CAE-L2E-0008 的达标覆盖与在线成本非负条件，移除 CAE-L2E-0006 的无关强基线登记；专题补明在线成本非负前提并修正 `U∧S` 不可满足时的归因表述。
- 首页分别介绍有限体积收支检查和多项式正性反例，压缩至 6,000 字符以内；维护参数、实际恢复方法和科研规格移至相应指南。补录 V6.3.0 的签名、工作流、固定归档与 RFC 3161 时间戳核对结果，以及 Save Code Now 仓库快照取得情况（未与 Zenodo 归档逐文件比对），并将时间戳凭证登记入资产清单。

### 受控概念引用的迁移

校正下列四个词条的中文定义、参数或依赖引用后，按现有摘要算法重新生成了标识。原 Lean 定理的前提和结论保持不变，案例编号保持不变。

| 受控概念 | V6.3.0 标识 | V6.3.1 标识 | 复核重点 |
| --- | --- | --- | --- |
| 多查询全周期摊销成本比较定理 | `h_35adf4d3a941` | `h_3338f39d4e56` | 增补基准达标集 B，核对查询非空、任务覆盖和分项成本 |
| 无泄漏强基线全周期摊销达标定理 | `h_3307b2d82628` | `h_6e239ffaef49` | 补齐候选集 A、离线成本列表 L 和基准集 B，核对留出查询与累计成本 |
| 开放端口本构插入与强制桥接误差界定理 | `h_6253787d63eb` | `h_6e58268fd26b` | 核对区域 K、耗散率 d 和共同定义域 D |
| 正测度代表体元尺度分离假设 | `h_54e3924d2129` | `h_d3779f803a7a` | 代表体元下界须严格小于宏观上界 |

只在课题实际引用旧编号时迁移。先回查原假设和参数绑定，再更新 `concept_cids`、`.lexlock.json`、本地案例或外部 Lean 模块中的相应引用。按材料类型重新执行 `check-ir`、`audit-doc`、`verify-cases` 或 `audit-lean --run-lean --target`。缺少条件时保留待核状态，不得仅替换编号沿用旧结论。安装器不自动改写课题文件。

## [6.3.0] - 2026-12-17

### 公理机器、分步相继式演算核与形式规格汇编升级

- 新增纯函数式带类型相继式推导图演算核 `runtime/axioms/sequent_engine.py`（由 `deploy.py` 同步打包至四端 `skills/cae-axioms/scripts/`），并在统一入口 `cae_axioms.py` 上暴露 `check-ir`（含 `--self-test` 7 项自测、`--run-lean`、`--output-md`）与 `export-packet`（净室翻译保真包导出）。演算核实现严格 JSON 解析、定义域限定前提（`domain_conditions`，兼容旧键 `guards` 并拦截同对象重复声明）、保守谓词与带 `exists_unique` 存在唯一性义务的保守函数无环展开、22 条标准逻辑与等式规则、端口 α-全等拼装、受控词表概念绑定与跨层越界拦截（`concept_cids`）、传递依赖闭包与前提赤字清算（$\Delta_{\mathrm{deficit}} = \Gamma_{\mathrm{actual}} \setminus \Gamma_{\mathrm{claimed}}$）、降格相继式生成、严格限定于 `declared_finite_model` 作用域的声明式有限模型求值（拒绝脚本执行），以及直接对接固定版本 Lean 4.36.0 `KernelAudit.lean`（100% 显式圆括号参数）的对象级证明绑定与层级常量越界审计（同时支持 `builtin_lean_theorem` 内置定理直绑与 `lean_file` 外部定理文件）；不恢复任何 S0–S4 票据审批状态机，并将 `check-ir --self-test` 纳入 `charter_check.py` 与持续集成。
- 按“防早绑最小生成元定阶、开放端口本构无损插入与只读观测零回灌”重构公理机器为十四级严格单向演绎生长序，并在 `lexicon_engine.py` 中接入内核 `decl_used_constants` 子层越界校验：`L0.1–L0.3` 增补下位推论不可反推上位假设见证；`L1.1–L1.2` 纯代数与非结合算术层彻底剥离空间区域与度量早绑，将 `AbstractRegion`/`ZeroOnRegion` 收归 `L1.3` 无物理区域与流形层、`IsMetric` 收归 `L1.4` 度量与一致收敛层；`L2H.1` 在控制体可加平衡上显式暴露无本构开放通量端口 `plugOpenFluxPort` 与 `open_port_flux_insertion_conserves`；`L2H.2` 泛化 `MeasurableEosClosureHyp` 为跨固体、流体与电磁通用的可测状态本构单值闭合，显式二分可逆零耗散分支（`reversible_transport_zero_integrated_dissipation`）与半正定耗散分支，并以开放端口本构插入定理 `coupled_balance_transport_entropy_error_bound`（词条 `h_6253787d63eb`，V6.3.1 迁移为 `h_6e58268fd26b`）将演化末态本构通量直接插入 `L2H.1` 开放端口导出并域守恒与强制桥接误差界；`L2H.3` 将代表体元 `PositiveMeasureRevHyp` 与跨学科通用的受限定连续介质约化子模型假设 `GuardedRegimeReductionHyp`（词条 `h_cf39d4e6c415`，替代原先局限于流体且早绑于中游的特定无散约化假设）统一收归末端叶节点；`L2E.1` 新增只读观测通道 `ReadOnlyObservationChannel` 与零回灌轨迹不变性定理 `readonly_schedule_trajectory_invariance`（词条 `h_8065ca426096`）并单向连通至 `L2E.4` `readonly_heldout_amortized_qualification`。
- 将 `cae-axioms` 机制案例库升级为 Schema v2 五元互斥形态（`positive`、`counterexample`、`fallacy`、`paradox`、`carrier_erratum`）与八大跨学科机制分册（`cases/packs/L0..L2E/`，共 66 条公共基线案例），由 `cae_axioms.py export-cases` 单源确定性编译为 `cases/cases.jsonl` 并联合核验可选本地 `cases.local.jsonl`。
- 完善受控词表（79 条概念，含 75 条现役概念与 4 条禁用含混词 `X`）的声明式 `lean_sig`、参数与约束变元全受绑核验，并将 `L1.Int` 置于 `L1` 末尾且不作为任何上位或同层概念的依赖项。同步补全 `CoreSignatures.lean`（121 条公开定理、36 个结构体）、单源导出的 `GeneratedLexicon.lean`（41 条公开定理、9 个结构体）与构造性见证模块 `CaseWitnesses.lean`（19 条公开定理），全库共 181 条公开定理与 45 个结构体通过固定版本 Lean 4.36.0 与 `KernelAudit.lean` 内核重放（零自定义公理、全显式参数、零孤立死字段、零未使用前提、公开 `Nonempty` 实例及十四级子层常量单向一致校验），并支持 `--target <Mod>=<File.lean>` 审计外部课题模块。
- 重写 `README.md` 公理机器入口说明，将四份 `template/skills/cae-axioms/references/layer{0,1,2h,2e}-*.md` 扩写为高密度形式规格说明书（涵盖相继式规则、前提赤字、共享根最小不可满足核、七分条件角色判定矩阵与多态载体边界），并将 8 篇全脱敏汇编 `docs/axiom-column/00..07.md` 统一重构为“形式签名与前提域 → 定理与纵向推导关系 → 构造性反模型与佯谬坐标分解表 → 核验判据”四段式规格条目，经 `cae_axioms.py verify-column` 核查 YAML 外键、书面语体与可选仓外 `--denylist` 脱敏清单；升级 `cae_axioms.py export-panorama` 离线交互视图以完整展示相继式演算核、五元案例与佯谬双命题结构。
- 强化 `runtime/axioms/cae_axioms.py` 容错边界：新增 `detect_upstream_repo_root()`（支持从仓库根目录及各级子目录向上定位）使已安装技能在仓库目录内自动定位 `cases/packs/` 与 `docs/axiom-column/`、在仓库外返回结构化 JSON 错误并退出码 `1`，且在上游仓库启用 `export-panorama --include-local` 时禁止覆盖公开受管视图 `docs/assets/axiom-machine-panorama.{html,svg}`；为全部 Lean 子进程调用补齐 `_run_lean_subprocess` 超时与异常封装；在 `lexicon_engine.py` 中对 Schema v2 五元专属字段实施严格互斥校验。

### 运行域缺陷修复、规划模式适配与正交测试补强

- **L0 基础核心与 L1 连续性钩子**：修复 `core.iter_jsonl_lf_lines` 超长行偏移单调性与换行标记，加固 `read_bounded_first_line` 的符号链接与普通文件校验，并为 `atomic_write_bytes` 新增 `allow_zero_nlink` 参数使虚拟挂载盘写入保留硬链接拒绝检查。在 `transcript.py` 中以 `_row_tool_calls` 统一任务清单与提问工具提取，修复精确尾窗行边界定位，拦截临时计划路径中的 `..` 越界遍历，为访谈结束短语增加否定词前置保护，尊重自定义 `quote_threshold` 并补全 `response_item`、`event_msg` 与 SQLite 列回退解析；强化 Antigravity 只读规划回合识别与规划退出悬空续接；在 `uguard_hook.py` 为 `_trigger_history_stop` 与 `PostCompact` 补齐子代理隔离及 `sessionId` 回退，加固 `recovery.py` 游标写入路径校验，并令 `handoff._claim_single_stop_nudge` 在 `OSError` 时安全返回 `False` 以防循环续接。
- **独立私人历史库（`cae-history`）**：修复 `cae_history.decompress_zstd_lines` 超长行跳过循环未累加总字节数导致的解压放大绕过缺陷；收紧 `history_store._SECRET` 凭据脱敏规则（覆盖 `+/=~`、`xox[baprs]-` 及区分大小写的 `AKIA`/`AIza`）；在 `_cloud_atomic_write_bytes` 中启用 `reject_hardlink=True` 与 `allow_zero_nlink`；以 `fstat`/`samestat` 与打开后一致性复核加固 `_verify_clean_readonly_sqlite` 与 `_open_readonly`。
- **L2 跨端协作与 L3 装配核查**：移除 `peer_agent.py` 未公开的 `--resume` 参数及四端会话续接分支，统一实行单次无状态原子后台调用，防止跨端后台任务污染客户端对话列表与 `cae-history`（`codex` 无头固定启用 `--ephemeral`，`claude` 无头固定启用 `--no-session-persistence`，`dsh` 无头经临时 `--patch` 将 `session-persistence-jsonl` 与 `spill-local` 重定向至随 `finally` 自动销毁的进程独占临时目录，`agy` 无头校准 `stream-json` 标准输入 `"event": "user"` 协议并在 `finally` 按流式 `conversation_id` 调用 `conversations clean --yes` 精确回收单次临时会话）；修复 `peer_agent.py` 在读取源码或规则文本时误触发 `_STOP_ERROR_PATTERNS` 停机的线上缺陷，改为通过 `_detect_stop_error` 严格区分结构化协议错误事件、实时标准错误诊断与正常工具返回或助手正文，并将标准输入写入移至独立线程以避免大输入阻塞超时判定，同时以显式 `stopped_early` 标记修复 Linux 下快速退出子进程在轮询读取完毕后误将 `0` 退出码覆盖为 `1` 的竞态缺陷；修正 `catalog.py` 与 `evolve.py` 语义版本预发布标签排序（`alpha < beta < rc < 正式版`）；在 `select_card.py` 补充 `persistent` 挡位选项；将 `fleet_profile.json` 四端实测命令行版本基线更新至 `agy 1.5.32`、`codex 0.178.0`、`claude 2.1.348` 与 `dsh 0.3.0-rc.3`；保护 `probe.detect_zotero_mcp` 免受空 `APPDATA` 影响；在 `render.py` 补全 TOML `\r` 与 `\t` 转义及 CRLF 归一；改进 `deploy.py` 卸载规则文件时的路径安全校验并仅剥离受管区段以保留用户自定义规则；统一 `charter_check.py` 行内 `lean_theorems` 模块路由核验；在 `install.ps1` 补齐 `--export-panorama` JSON 输出捕获，并将 `verify-cases`、`export-cases --check` 与 `verify-column` 纳入 `.github/workflows/ci.yml`。
- **全仓书面语终校、行尾统一、单测扩充与历史证据追加**：按 `cae-writing` 书面语基准校核文档、专栏与技能说明，统一 `CHARTER.md`、`AGENTS.md`、`docs/` 与技能文档中的 `--full-scan`、钩子触发条件与 `since` 回退表述；在 `.gitattributes` 增补 `*.jsonl`、`*.tmpl`、`*.html` LF 规则并将仓库全部非 `.ps1` 受管文本文件统一为 UTF-8 LF 行尾；扩充全部 8 套标准库单元测试的正交正反例与边界覆盖并同步重导出双域交互全貌视图；按 `.timestamps/README.md` 规程在 `.timestamps/` 中追加 `V6.2.0` 的 Zenodo 归档摘要、Sectigo 时间戳凭证与软件遗产目录核验记录。

## [6.2.0] - 2026-12-16

### 架构精简与单一 Python 3.14 基线

- 统一以 **Python 3.14+ 纯标准库**为唯一运行基线，移除旧版本兼容分支与外部 `zstd` 命令行回退，直接复用内置 `compression.zstd`、`sqlite3` 与 `tomllib`。持续集成收敛为 `ubuntu-latest` 与 `windows-latest` 两项作业，均配置 Python 3.14 与固定版本 Lean 4.36.0。
- 重构为单仓双域与严格单向依赖结构：运行域自 `runtime/l0_core` 依次向上组织 `runtime/l1_continuity`、独立 `runtime/history`、`runtime/l2_interop` 与 `runtime/l3_meta`，科研域独立设于 `runtime/axioms`，统一由 `install.py` 调度。AST 导入边界测试与总控核验递归静态拦截非标准库导入与跨层反向依赖。
- 建立根目录总纲 `CHARTER.md` 与单向总控核验器（`install.py --verify-charter`，涵盖八项基本规范），并将 `.timestamps/` 纳入断链与隐私脱敏扫描。Windows 下运行 `install.py` 安装、卸载与 `--audit-upgrade` 默认联动可达的 WSL 对侧（支持 `--local-only` 分侧执行），安装 Antigravity 时非破坏性在 `~/.gemini/config/config.json` 中启用 `user-guard`。新增双侧版本与配置核查入口 `install.py --full-scan`，涵盖版本比对（含 WSL `/opt/antigravity` ASAR 包头解析、Antigravity `ideVersion` 与双侧编辑器扩展版本）、CC Switch 只读诊断、四端配置与双侧 Claude、Codex 一致性检查（`agent_config_audit`）、命令行适配核查与模型更新建议；补齐 `~/.gemini/bin/agy`、`codex-package` 与多候选语义版本择优探测，为公开源查询增加瞬态重试，将 WSL 对侧版本纳入 `updates_available` 汇总，并按 `excluded_vendors`、`served_version` 与退役模式过滤旧代及未启用模型。
- 退役未分发的 `template/skills/fleet-evolve/SKILL.md`，将 `template/skills/` 严格收敛为四项受管技能，由总控核验强制检查目录一一对应。上游版本核查要点与封版前 `L0–L2E` 四阶按需审校规程统一收归根目录 `AGENTS.md`，升级时自动备份并清理旧版 `skills/cae-harness/`、`skills/fleet-evolve/` 与 `skills/cae-axioms/` 遗留文件。

### 受控术语公理核验模块重建与 Lean 4.36.0 内核重放

- 以规范数学、现代汉语语法学与连续介质力学书面语重建 `cae-axioms` 技能（`runtime/axioms/` 与 `template/skills/cae-axioms/`），移除临时冻存目录 `isolated/`、旧版状态机及不规范热力学假设模块。
- 清除 `L0`、`L1` 与 `L2H` 上位概念中的具体算术载体（`Int` 等整数类型）污染，建立全显式多态承载结构（`OrderedValueDomain`、`AdditiveCancelGroup` 与显式类型参数）。同步补齐下位附加约束合取反驳界、语义三分与开放变元待定性、全称量词论域反变性、泛函误差强制转换条件、弯曲流形弦中点偏离线性投影反例、可测状态方程与输运符号假设、相变界面法向动量跳跃非零见证、多代理同源有损表征合取不可分性、复合假设观测失配归因非唯一性，以及含发现与试探开销的全周期总计算成本比较条件。
- 建立五级语法词类（`G1` 至 `G5`）与规范化结构摘要词表（`grammar_core.json`、`concepts.jsonl`），并配套 `L0–L2E` 分层可扩充逻辑案例库 `cases/cases.jsonl`（基线不少于 24 条，联合核验可选本地 `cases/cases.local.jsonl`，单向绑定词表 `cid` 与 `CoreSignatures.lean` 公开定理名并强制检验无环性）。新增 `L0` 载体污染与上游课题路径污染静态核验、科研文稿 `.lexlock.json` 核对（`audit-doc`），以及课题四节活档案 `.cae/project_anchors.md` 校验入口（`audit-anchors`）。
- 实现从 `concepts.jsonl` 单源导出全显式多态参数的 `GeneratedLexicon.lean`，移除 `Int` 隐式回退生成器。按“单仓双域”建立运行域（`install.py --export-panorama`）与科研域（`cae_axioms.py export-panorama`）两对同源离线交互 HTML 与结构 SVG（`docs/assets/runtime-architecture-panorama.{html,svg}` 与 `docs/assets/axiom-machine-panorama.{html,svg}`），退役 `docs/assets/` 下 6 张手绘架构图（保留 `template/user-guard/assets/logo.svg`）并纳入总控核验与持续集成强制同步。
- 在 `KernelAudit.lean` 中加强内核 `Expr` 层显式参数检查，拦截 `{}`、`⦃⦄` 与 `[]` 隐式或类型类参数；在 `cae_axioms.py` 中强制校验 Lean `4.36.0` 版本，结合 `Kernel.Environment.replay`、`collectAxioms` 与结构体零前提 `Nonempty` 见证，在 Windows、WSL 与 GitHub Actions 平台通过真实 Lean 4.36.0 内核重放。

### 连续性钩子减负、零上下文跨端与独立私人历史库

- 移除 `PreToolUse` 工具拦截、发布令牌状态机与自然语言猜题正则，权限边界回归各客户端原生沙箱。钩子改为单遍增量游标扫描并支持子代理 `rootConversationId` 识别，聚焦高信噪比用户原话记录、压缩静默恢复、Antigravity 任务清单全部完成或规划审查收尾前单次核对注入、Codex 与 Claude 常规轮次不额外注入以保护前缀缓存、无清单重度回合（`>= 20` 步工具）单次 `Stop` 核对，以及进程隔离的历史归档触发。
- 强化确定性未完成回复续接（`handoff.py`）：除三端通用的空可见正文回复外，在 Antigravity 侧覆盖末尾悬空冒号引出句、`<GRILL_ME>` 轮次未调用 `ask_question` 工具，以及句尾悬空选项引出句三类情形，并按用户轮次偏移或文本指纹单次去重以杜绝循环。配套收紧 Antigravity 全局规则，要求需要用户作选择题决策时直接调用 `ask_question` 工具，不预先输出正文引出段落。
- 新增 `cae-interop` 技能与 `peer_agent.py --card` 零上下文离线 HTML 选型卡（标准输出小于 `200` 字节），未点名其他客户端时默认使用当前客户端。将 `fleet_profile.json` 中 Claude Code 基线更新为 DeepSeek（`deepseek-flash[1m]`、`max` 挡位、`786432` 自动压缩窗口，补齐四端 `supported_efforts` 并登记 `DeepSeek-V4.1-Flash-1214` 的 `393216` 最大输出上限与 `served_version` 映射），`select_card.py` 按所选模型 `supported_efforts` 动态联动推理挡位下拉框，并以纯只读 SQLite 临时副本识别 CC Switch 卡片及非敏感参数。修复未关闭标准输入管道时 `--dry-run` 阻塞问题，补齐 DSH `--dsh-auth auto` 自动识别 `cordis.patch.yml` 与临时 `--patch` 文件传参，完善流式记录、完整答复输出、配额或凭据失败即停与超时进程树回收。
- 拆分并独立维护轻量级 `cae-history` 私人历史归档模块，兼容既有本地状态目录与个人云盘历史库结构。修复 Google Drive 虚拟挂载盘（`st_nlink == 0`）下覆盖更新已有归档与同步清单的阻断缺陷，同时维持对符号链接、硬链接及本机 `st_nlink == 1` 的严格保护。离线状态下 `status` 与 `sync` 返回纯只读 `offline_reason` 诊断字段（自动识别 WSL DrvFS 未挂载为 `wsl_drvfs_unmounted`，后台不越权挂载）。`schedule status` 支持同机 Python 解释器软链与跨客户端同源 `cae_history.py` 副本的等价判定，避免重复提示升级，同时保留旧版 `cae_harness.py` 定时任务向 Python 3.14 新入口的平滑升级。
- 新增严格只读 `cae_history.py since` 时间窗口增量提取子命令，跳过写锁 `history.lock` 且不隐式触发同步或重建索引，校验非 WAL 独立快照后以 `mode=ro&immutable=1` 打开本机 `index.sqlite3`。支持 UTC 半开区间 `[after, until)`、跨日同会话分卷聚合、正文受控标题可逆转义、Windows 与 WSL 跨侧 `--cwd` 词法路径匹配及有界 `--with-user-turns` 摘要，并在 `docs/workflow-guide.md` 中确立双层活档案四节模板、DSH 手动读取提示与五步按需重整流程。
- 建立 4 客户端 × 2 平台 × 2 安装模式（`full` 与 `--runtime-only`）条件渲染机制，全局规则源模板独立为非 Markdown 文件 `template/rules/global_rules.tmpl`，清除四端全局规则中的斜杠命令硬编码与跨端串用。总控核验覆盖 `L0` 载体纯洁性、公共案例规模（`>= 24`）、`audit-anchors` 与 `since` 子命令可用性、宿主缺少 Lean 4.36.0 时强制失败，以及 `CoreSignatures` 与 `GeneratedLexicon` 双模块 `KernelAudit` 定理常量交叉核对；全仓由 8 套标准库单元测试覆盖核心路径。

### 首次作者声明

Xinyu Li 随本版本正式发布[作者声明](LEGAL.md#作者声明)（首次确认记录于 2026 年 12 月 13 日 [V6.1.3](https://doi.org/10.5281/zenodo.25132555) 发布后，并于 2026 年 12 月 16 日随 V6.2.0 定稿）：该声明自本项目立项之日起持续有效，直至声明人发布新的补充、修订或替代声明为止，期间不留适用空白期；日后如发生第三方贡献合入、合作开发或研发条件变化，另发新声明载明变更节点。

### 署名、许可与科研实践

- 明确个人生活费资助与项目研发经费的区别，说明使用者独立成果、软件许可、学位申请中实践成果的个人贡献与署名依据。
- 保留科研项目知识产权自查工作底稿（`docs/ip-templates/`）与 `V1.0.0`、`V6.1.3` 静态时间戳证据（`.timestamps/`）。
- 安装器从仓库根目录分发 `LICENSE` 与 `NOTICE` 至插件与技能根目录。

## [6.1.3] - 2026-12-13

本次更新加强科研成果的来源记录和公开前检查。新增科研项目自查表，供作者在立项、合作、投稿和软件发布前核对权利与授权范围。

### 科研项目与贡献管理

- 提供既有知识产权、研发资源与资助、第三方来源和版本证据四份空表，说明如何分开保管公开资料与私人凭证。
- 采用 Apache License 2.0 官方标准文本，保留原有许可与署名。补充可选工具、跨端审读、云盘导出及人工智能辅助开发的使用边界。
- 逐项检查公开资产的许可标识和敏感信息。对拉取请求新增的每笔提交核对作者的来源声明。维护者保留签名直推方式。

### 发布与长期核验

- 正式发布前核验受信任的 SSH 签名、版本、日期、标签指向及独立的主干与标签工作流。检查失败时停止相应发布步骤。
- 补充历史版本的 Git 对象、发布记录和可取得的 Zenodo 制品摘要。历史检查失败与未查到的记录分别保留。
- 上游维护工具可核对不可变发布、版本 DOI 和归档文件，并为核验后的压缩包申请、验证 RFC 3161 时间戳。归档和时间戳分别记录核验状态。

### 升级说明

在实际使用的 Windows 和 WSL 环境中分别预演、安装和核对配置。补充的取证工具仅供上游维护使用。日常课题无须配置发布签名者或时间戳服务。本次未修改公理判定、数值容差或客户端模型推荐。

## [6.1.2] - 2026-12-12

本次更新改进了长会话恢复、发布授权与公理核验报告。已安装的用户可在各自的运行环境中预演并同步配置。更新后请重新打开客户端，核对钩子与技能。

### 会话恢复与工程授权

- 压缩后按端读取预算，优先保留起始约束和最新用户指令。区分用户正文、工具返回、元消息和子代理消息。数据库、转录和本端增量记录按会话筛选。恢复正文继续通过模型上下文字段传递。
- Codex 主会话可展示含仓库、提交、分支和标签的单次发布提案。只接受与提案紧邻的明确短答，执行前复核两轮原文、来源、有效期和实际目标，保留各阶段生产预检。短答不授予本机安装或目录写入权限。
- 清退已停用的分片、账单、旧配额调度和归档参数，保留私有配置文件及现役默认值。合并配置与会话的显式读写禁区。补齐交接策略损坏、钩子信任记录缺项和命令漂移反例。

### 公理核验与复演

- 保真包导出前检查步骤标识、唯一目标及原文路径，最后写入清单。Markdown 报告采用受保护的原子写入，拒绝硬链接和覆盖输入推导图。
- 报告分别标记开放前提、一般中间步骤与目标的反例。保持原有状态判定、证明义务、数值门槛与 Lean 资产不变。
- 独立复演记录原包及隔离副本前后文件树的可复算摘要，明确中间写入和范围外读取未监测。补回探针目标绑定、伪见证、回执格式和换行归一等现役反例。

### 使用指南与技术框图

- 首页概述四个客户端的分工与科研核验体系。使用指南以二维可压缩流动为例，串联课题初始化、推导审查、算例验收与论文修订。
- 更新六张技术框图，说明各端的权限与技能限制、软件分层、公理分册的依赖关系及独立复演的证据范围。

## [6.1.1] - 2026-12-12

本次修复长会话压缩后大段恢复记录占据对话界面的问题，增加四客户端全量巡检入口，并按首次使用、日常课题和维护工作重写指南。

### 会话恢复

- Codex 与 Claude Code 在会话启动或恢复时通过模型上下文字段传递资料。正常压缩后不再把用户原话、课题基准或代理回执作为界面告警重复显示。Antigravity 保留原生注入格式，DSH 继续采用内置机制。
- 交接记录改为原子写入。无效会话标识、写入失败或无法恢复时仅报告简短诊断。隔离跨端会话，保留必要的工具检查与交接提醒。
- 在安装副本上验证三端的恢复事件、后台上下文与告警分离，核对 DSH 独立安装边界。

### 全量巡检与使用指南

- 在上游配置仓库手动运行 `install.py --full-scan`，按环境核对桌面应用、独立 IDE、命令行、组件、扩展、远程服务、SDK、模型与受管配置。支持 `--offline` 与 `--local-only`。未核实的项目单独列出。
- 按发布渠道区分 DeepSeek Harness 桌面内置命令行与独立 npm 包，区分 Codex 桌面包、命令行候选和守护进程。检查 Windows 与 WSL 的编辑器构建、扩展登记和旧缓存。
- 修复仅安装 Windows 商店版时遗漏 Codex 命令行的问题。跨系统读取报告时检查字段和类型，遇到异常保留其余环境的结果。
- 说明首次试跑、四端安装、按需协作、参数覆盖、科研验收、独立复演与课题交接。修复文档核验命令的模式选择，拒绝 Antigravity 无法落实的交互禁用技能组合。

### 升级注意事项

在各运行环境先预演再同步，重开客户端检查新会话。更新不修改已有对话。手动巡检模块仅保留在上游配置仓库。

## [6.1.0] - 2026-12-12

本次更新统一客户端版本发现与模型选择，恢复独立复演和发布授权流程，并加强多端安装与科研交付校验。既有公理核验语义、Codex 钩子命令模板和本机私有覆盖保持独立。

### 客户端与模型

- 统一安装巡检、模型发现及跨端调用所使用的本侧可执行程序选择逻辑。按数值比较版本，记录来源冲突和未核实项。区分上游目标、协议检查和本机实际版本。
- 本轮核对 Antigravity CLI 1.5.30、Codex CLI 0.177.3、Claude Code 2.1.346 和 DSH 的官方 latest 渠道 0.2.2-rc.5。前三端在 Windows 和 WSL 的隔离目录检查版本与所需帮助参数。DSH 在 Windows 上检查。CC Switch 的参考版本为 4.0.52，数据库结构基线为 31。
- 更新四端公共推荐。Antigravity 优先 Gemini 4 Neon，Codex 优先 GPT-6.3 Astra，Claude Code 按当前供应商映射选择，保留 Kimi K3.1 Pro 配置。DSH 使用 DeepSeek V4.1 Flash 别名。后台调用不会自动选用 ultra 或 persistent。保留旧型号的显式选择。
- 模型目录缺项时报告限制。配置中的候选、缓存记录和供应商实际执行分别留证。安装新配置不代表已经更新宿主程序或获得模型使用权限。

### 安装、调用与验收

- 插件和独立技能记录受管文件摘要。升级按清单清理，保留用户新增文件和私有配置。首次接管无标识的非空目录会被拒绝。
- Codex 发布授权绑定真实用户事件、仓库、提交、远端和目标引用。预检记录限时且单次使用。跨端调用隔离 POSIX 进程组，限制输出缓存，按实际能力处理权限与交互模式。
- 云盘文本导出按设备、环境和课题分开。默认不扫描宿主历史和供应商资料，新增显式范围选项。DSH 独立安装也可使用镜像命令。
- 补充独立复演包审批与执行入口，复用既有验签器。覆盖规格锁包含血缘清单位置，校验上游摘要和循环依赖。论文校验加强一元符号、压力、黏度和能量单位的识别。
- 清理旧调度模块。安装冒烟测试直接加载指定副本，回归报告按测试标识和原因登记跳过项。维护摘要纳入时间戳资料，既往版本的发布和 CI 记录单独留存。

### 升级注意事项

先预演安装，再核对主目录中的受管文件、模型偏好和卡片归属。保留旧版云盘目录，不自动搬移或合并历史资料。旧覆盖规格若显式指定血缘清单，须核实该字段后重新生成规格锁。原有复演案卷继续使用原核验器。

## [6.0.4] - 2026-12-10

- **`cae-axioms` 经 WSL 调用 Lean 的传输层重构（不改变核验语义）**：
  - 原实现每次 `--wsl-lean` 校验需三次串行跨越 WSL（定位 `lean`、读取版本与标准库路径、编译审计），前两次仅读取元数据却各自承担一次 WSL 与 `python3` 启动开销；实测 WSL 冷启动时元数据探测约 10 秒，全量回归高负载下会超过原 20 秒上限，导致 `test_18_s2_post_fix_blockers_regression` 偶发失败。现将定位与元数据读取合并为一次 WSL 调用，探测超时放宽至 60 秒（单次 `lean` 调用 25 秒）。
  - 新增 WSL 发行版三级选择规则：环境变量 `CAE_AXIOMS_WSL_DISTRO` 严格指定（未安装即报错）、非容器默认发行版、首个非容器发行版（跳过 `docker-desktop`、`rancher-desktop`、`podman` 等容器工具内置发行版）；全部 WSL 调用显式传入 `-d <发行版>` 并改用 `--exec` 直接启动，实际使用的发行版写入报告。
  - 探测失败按超时、WSL 不可用、指定发行版未安装、无可用发行版、缺少 `python3`、结构化结果缺失与 `lean` 执行失败分类，报告新增 `LEAN_PROBE_TIMEOUT`、`WSL_UNAVAILABLE`、`WSL_DISTRO_NOT_FOUND`、`WSL_NO_USABLE_DISTRO`、`WSL_PYTHON3_MISSING`、`WSL_TRANSPORT_FAILED` 违规码，并记录探测耗时与 stderr 尾部；此前超时会被误报为 `LEAN_LIBDIR_UNAVAILABLE` 或 `not_installed`。所有失败仍判定不通过。
  - 新增 `tests/test_v604_wsl_lean_transport_offline.py`（13 项离线用例，以模拟子进程覆盖列表解析、发行版选择、单次调用契约与失败分类）；`test_18` 的 WSL 实测预检改用同一选择规则与合并探测，避免冷启动下以 10 秒超时静默跳过 WSL 实测。

## [6.0.3] - 2026-12-10

- **GitHub 行内公式 `select` 子串渲染兼容修复**：
  - 将 `docs/architecture-and-hooks.md` 中行内 `$W_{\text{selected}}$` 与显示方程中的 `W_{\text{selected}}` 统一改为 `$W_{\text{declared}}$`（模型声明上下文窗口），规避 GitHub `cmark-gfm` 跳过含 `select` 子串的行内公式而显示原始 `$`。
  - 扩展 `tests/test_v60_challenge_probes_offline.py` 的离线回归单测，新增对含 `select` 子串行内公式的拦截，并保留对全角标点与单星号斜体边界的扫描。

## [6.0.2] - 2026-12-10

- **GitHub 网页行内数学公式渲染兼容加固与回归单测**：
  - 修复 `docs/architecture-and-hooks.md`、`AGENTS.md`、`docs/workflow-guide.md`、`CHANGELOG.md` 与 `cae-writing/references/` 下 `journal-en.md`、`journal-zh.md`、`prose-baseline.md` 中紧贴中文全角标点或斜体星号的行内数学公式边界，消除 GitHub `cmark-gfm` 网页渲染器下未解析的原始 `$` 字符，并在 `tests/test_v60_challenge_probes_offline.py` 新增离线回归单测拦截同类排版边界问题。
- **学术引用与插件英文元数据统一（`CITATION.cff` 与 `plugin.json`）**：
  - 按标准科学计算工程英文表述修订 `CITATION.cff` 与 `template/user-guard/plugin.json` 的描述摘要，并将 `CITATION.cff` 旧关键词 `deterministic-reconciliation` 更新为 `static-verification`，保持 GitHub 仓库主题词、`Cite this repository` 与 Zenodo 归档记录一致。

## [6.0.1] - 2026-12-10

- **四客户端命令与技能适配、DSH `0.2.2` 内置模式同步及跨端卡片更新**：
  - 实测同步 DeepSeek Harness `0.2.2+` 内置的 `/goal`、`/compact`、`plan` 模式、`subagent`、`subagent_fork`、`workflow`、`ask_user` 提问卡与 `skills/` 目录发现能力，更新 `fleet_profile.json`、`rules/AGENTS.md` 与客户端能力基线。
  - 为 `template/_shared/agents_spec.json` 及三客户端 9 张按端去重的 `peer-*` 子代理卡片补充 `--preset <review|clean|work|interactive>` 四档预设参数与 `.agents/subagent_receipts/` 回执核对说明。
- **技术文档双侧语体规范升级、6 幅架构 SVG 重绘与完整流体力学课题示例**：
  - 更新 `cae-writing` 技能及语体基准指南，将适用范围扩展至科研工程软件文档与架构框图，明确双侧语体边界（同时禁用自造概念包装黑话与俚俗口语），并按科学计算软件技术手册语体统一修订全仓四级说明文档。
  - 重绘 `docs/assets/*.svg` 全部 6 幅架构与流程矢量图，清理旧版退役术语，将 `subagent-routing-decision.svg` 重绘为跨客户端任务分流与四档预设示意图并接入 `docs/workflow-guide.md`。
  - 在 `docs/workflow-guide.md` 新增四客户端斜杠命令与技能对照表，以及涵盖二维可压缩 Euler 有限体积求解器课题基准声明、四客户端交互命令、跨端审查、最小 `coverage_spec.json` 覆盖校验、论文三阶段成稿校验与云盘交接的连贯实战示例。
- **测试隔离修复、`core_sha256` 清单补齐与零引用遗留代码清理**：
  - 修复 `tests/test_v60_peer_agent_offline.py` 与 `tests/test_v60_challenge_probes_offline.py` 中 14 处未指定隔离临时工作目录的调用，新增仓库根目录零回执残留回归断言；将 `LICENSE`、`NOTICE` 与 `.github/` 模板文件全部纳入 `fleet_state.py` 的 `core_sha256` 校验清单；移除 `hooks/` 下 15 个零引用遗留函数与 `fleet_profile.json` 中 18 个未引用配置键。

## [6.0.0] - 2026-12-09

- **四端对称一等主控与 L0~L4 五层公理同构架构定型**：
  - 废除旧单端中心制与云端双轨重型套件（物理清退退役的云端桥接套件、重型票据账单调度引擎及未引用的孤儿模块），确立与 Lean 4 `cae-axioms`（`0 -> 1 -> (2M | 2E) -> 3`）同构的 `L4 -> L3 -> L2 -> L1 -> L0` 单向无环分层，并新增 Python `ast` 静态门禁单测（`test_v60_ast_layering_offline.py`）机械拦截跨层反向导入；`cae-axioms` 全部 32 份公理内核与纯核 Lean 4 资产保持 100% 冻结零改动。
  - Antigravity、Codex、Claude Code、DeepSeek Harness 四端任一端作为主会话均为对称一等主控（ $\Gamma_{\mathrm{共}} + \Delta_i$ ）；按客户端剔除同端自调冗余卡片，统一 LF 换行。
- **L3 对称对等工兵 `peer_agent.py` 与四档明确唤起模式**：
  - 实现纯标准库四端真实账号对称互调驱动 `peer_agent.py`，保持零伪造 HOME 登录态（Claude 严禁 `--bare`）、标准输入写毕即时关闭 EOF、跨平台进程树级联终止及 `.agents/subagent_receipts/*.json`（≤ 2 KB）原子完工回执。
  - 内建零硬编码时期模型名的动态口语模糊解析器 `resolve_fuzzy_model`（实时聚合 `fleet_profile(.local).json`、`~/.codex/models_cache.json`、`CC Switch` SQLite / Claude `settings.json`、Antigravity 缓存与 DSH 配置，默认规避 Codex `ultra`，回执落盘 `actual_model`）；新增 `--preset <review|clean|work|interactive>` 四档模式与 `UGUARD_PEER_DEPTH=1` 单层防套娃。
- **L2 生命周期微内核钩子（`guards` / `memory` / `mirror`）与 L4 模型发现**：
  - 保持外部单入口 `uguard_hook.py` 命令串字节恒定（保护 Codex `[hooks.state]` 信任哈希），核心钩子单文件均控制在 $\le 45\text{ KB}$ 以内，保留 R4 读写禁区、跨机 UNC 拦截（豁免转义字面量）、清盘与裸分页器阻断及 `git push`/`tag` 确认。
  - `reply_repeat_guard.py` 深度解析三端真机嵌套 `transcript` 内容块与工具步骤，精准追回纯思考空正文、R3.6 失败谎报及末尾漏弹提问卡（Antigravity `Stop` 严格输出官方 `protojson` 双键 `{"decision": "continue", "reason": ...}` 并识别 `continuationActive`，Claude/Codex 输出标准顶层 `decision: block`）。
  - `transcript_adapter.py` 与 `session_context_loader.py` 打通 Codex SQLite / `sessions/` rollout 与 `UserPromptSubmit` 增量记录，确保无直接 JSONL `transcript_path` 时仍能在 $\le 8,000$ 字符预算内完整恢复三源记忆。
  - 新增纯标准库云盘动静分离提纯镜像器 `hooks/_lib/sync_mirror.py`（支持 `SessionEnd`/`Stop` 零开销旁路增量触发与 `cae_harness.py sync-mirror` 存量提纯：四端日志含 DSH `.jsonl.zstd` 去噪导出 `.md`、四端正式工件汇聚、课题资产副本与 100% 抹除密钥的 `CC Switch` 卡片快照），并新增 `cae_harness.py discover-models` 四端模型发现探针。

## [5.1.1] - 2026-12-08

- 修复 Codex 主会话明确授权后仍无法推送或发布的问题。钩子核对用户原文、目标仓库、远端和提交，每项发布动作只放行一次。创建标签前核验生产 CI，创建 Release 前核对远端标签。指定仓外目录的写入授权可撤回，并在四小时后到期。
- 安装器将授权模块随 Codex 钩子一起分发。只读标签排序可以正常执行，工作区根目录的云盘同步暂存文件不再触发越界误报。离线测试的边界日志写入隔离目录。
- 论文改稿核验现在区分 TeX 排版长度与科学量。跨行版距调整可以通过。米、厘米、毫米和英寸按精确十进制值换算，将孔径从 12 mm 改为 12 cm 会被检出。常见复合单位保留单位表达。
- 定理核验现在比较显式中英文量词的类别、顺序及直接绑定变量。等价措辞和等值长度换算可以通过，将全称条件改为存在条件会记为定理漂移。其他自然语言前提仍需回查原文。
- 只读继任回执在交付前核对已读、未读和引用文件。显式恢复会重新读取有变化的轨迹，避免漏掉后来的人类裁定，并对同一份稳定快照去重。
- 启用批次血缘检查时，非对象 JSON 清单会被拒绝。文档明确区分四份 Lean 兼容骨架、四份相继式签名模块及一个内核审计驱动。
- 计划生成工作流导出选项现在把 `--clean-room` 的隔离级别写入计划顶层字段；`heterogeneous-boost` 导出的外部深究流会携带 `clean_room: true`，此前导出脚本的 `CLEAN_ROOM` 常量恒为 `False`。

## [5.1.0] - 2026-12-07

围绕跨端弹性防超时与接力编排、防伪净室契约硬化、隔离工作树子模块与冒烟预检、三端首秒锚点静默注入、原生多代理钩子协同、论文紧凑盲审与改稿科学数值及定理守恒门禁开展的终局稳态合流版本；全程保持 `cae-axioms` 全部 32 份公理内核与纯核 Lean 4 资产物理冻结零改动，保持 `template/codex/hooks.json` 零字节改动。

- **跨端三大弹性防超时与异构协同机制（`observability.py`、`engines.py`、`read_plan.py`、`dispatch.py`、`status_guard.py`）**：
  - 在 `observability.py` 与 `engines.py` 建立实质工作进展驱动的流式滑动续租（`is_lease_progress` 严格排除 `session_init`、心跳与诊断告警，持续产出推理、正文或工具进展时自动向前滑动续租直至安全总顶帽并预留软催收窗口，连续无实质进展按 `stall_no_progress` 熔断）。
  - 在 `RunObserver` 新增脱敏分层进度黑板 `<plan_dir>/board/<run_id>_<stream_id>.jsonl`；当只读流主回合与同会话软催收均未产出终态 JSON 且黑板已有实质证据时，先刷新会话真实已读清单，再在同一隔离沙箱内以独立预算启动零工具、零会话碰撞（`claude_id=None`、`persist=False`，兼容 `dsh` 无会话标识）的 `Fresh Successor Synthesis Turn` 汇总合法 Schema JSON（未读文件列入 `unread_files`，经 `_citation_audit` 校验并透明标注 `delivery_mode: "successor_relay"`）。
  - 在 `plan` 与 `audit` 为超阈值只读目标默认启用按语法及 `.tex` 章节边界的自动行段微片化（配 `--auto-shard`、`--allow-monolith` 与 `--no-auto-shard`），并在 `batch` 落盘票据级逐片 SHA-256 检查点实现重跑零 Token 跳过；升级 `read-plan --emit-native-workflow` 支持 `--workflow-mode {sharded,heterogeneous-boost}` 与 `--external-receipt`，串联同端 `Neon` 初筛、外部工兵深究、确定性 `cross-check` 与 `Neon` 对抗复核，同步在 `status_guard.py` 支持 `run_workflow` `Args` 静态路径绑定与只读 `manage_task` 无 `Input` 放行。
- **两维执行平面收敛、净室同次调用软催收解耦与同端无头嵌套拦截（`config.py`、`drivers.py`、`engines.py`、`dispatch.py`）**：
  - 新增 `--plane`（`auto`、`native`、`headless`）、`--context-mode`（`shared`、`clean_room`）与 `--worktree`（`auto`、`isolated`、`in_place`、`none`）显式维度，对原生平面净室、无头 `agy` 净室、可写任务净室、冲突隔离参数及一切跨调用净室续接统一按 `clean_room_violation` 失败关闭拦截；加固三端驱动 `prepare_isolation` 在 `clean_room=True` 叠加任意 `iso_mode` 时零宿主机指令文件泄漏。
  - 在 `engines.py` 显式解耦跨调用留存（`external_persist`）与同次调用内软催收（`in_call_wrapup_persist`）：`clean_room` 严禁写入 `headless_sessions/`、强制 `resumable: false` 且退出即销毁 `temp_path`，但在同一次调用内恢复真实 CLI 会话（排除 `local_ephemeral_audit_uuid` 本地假 ID，并在 `CodexDriver` 令 `resume` 与 `--ephemeral` 互斥）的 85% `low` 挡 `soft_timeout_wrapup`。
  - 主会话位于 Antigravity 时默认阻断同端嵌套拉起无头 `agy` CLI（`same_client_headless_nested_blocked`），并在 `AgyDriver` 只读回合显式传递 `--mode plan`；按 `supports_streaming_stall_watchdog` 分级屏蔽非流式后端停滞误杀，解绑验收阶段独立 `--verify-stall-timeout` 并新增 `_check_verify_cmd_portability` 拦截硬编码宿主路径（`verify_cmd_hardcoded_host_path`）。
- **隔离工作树 Git 子模块预检、零 Token 冒烟与批次防漂移断点补跑（`worktree.py`、`dispatch.py`）**：
  - 在 `create_isolated_worktree` 检查子模块状态（拦截 `uninitialized_git_submodule` 与 `submodule_in_write_scope_unsupported`，范围外已检出子模块自动无链接只读镜像）；新增 `--smoke-cmd` 与 `--smoke-timeout` 零 Token 前置冒烟（失败抛 `preflight_smoke_failed`，成功清理时自动解锁 POSIX 与 WSL2 `0o555` 只读缓存父目录）。
  - 收敛 `_check_batch_upstream` 为显式 `depends_on` 与重叠失败写域精确并集；新增 `batch --streams` 与 `batch --retry-failed <run_id>`，核验同会话已批票据、`plan_hash`、`git HEAD` 与成功流落盘摘要零漂移后仅补跑未成功流。
- **课题锚点三端首秒幂等注入与 `/teamwork`、`/swarm` 钩子安全协同（`user_words.py`、`session_context_loader.py`、`uguard_hook.py`、`status_guard.py`、`handoff_gate.py`、`template/user-guard/rules/AGENTS.md`）**：
  - 扩展 `load_project_anchors_block` 沿非链接父链寻根并支持 `/teamwork` 绑定回溯；实现 Antigravity 主会话与无 `USER_INPUT` 子代理首秒单次注入，以及 Codex 与 Claude 首轮 `UserPromptSubmit`（无需 `transcript_path`、独立于 `handoff_mode` 且零改动 `hooks.json`）单次注入，严守 `CAE_HARNESS_DEPTH` 净室零注入。
  - 在 `status_guard.py` 修复外部目录 `Cwd` 取父目录引发的兄弟目录串租（并禁止对 `~/teamwork_projects` 顶层容器签发租约），新增基于主会话真实人类 `/teamwork` 轨迹的双源鉴权受保护 `active_teamwork_bindings.json` 单项目子目录绑定；在 `handoff_gate.py` 移除 `.system_generated/swarm/plan.json` 子串写放行，并新增 `isNativeOrchestratorActive` 保护活跃 `/swarm` 与 `/teamwork` 协调态不被启发式 `drain` 中断。
- **论文 `.tex` 全链路紧凑禁代写 Schema、改稿科学数值与定理守恒门禁及结案双核硬验（`config.py`、`engines.py`、`dispatch.py`、`grounding.py`、`fleet_state.py`、`tests/test_v51_resilient_orchestration_offline.py`）**：
  - 在 `_validate_schema` 补齐 `maxLength` 硬校验，新增保留 `findings` 根键的 `PAPER_COMPACT_*` Schema（审查 `.tex` 或传 `--compact-findings` 时默认启用并跨 `followup` 自动继承，兼容 `cross-check` 与无原生 `--json-schema` 的 `dsh`）。
  - 在 `grounding.py` 基于行起始偏移表修复同行空证明环境漏检，新增 `check-grounding --diff-ref` 与 `--before`（配 `--allow-diff-updates`），通过 `Decimal` 精确归一化与平衡环境栈在 `--strict` 下硬阻断科学数值增删、正负号翻转、 $10^k$ 指数偏移及定理环境变更；在 `fleet_state.py` 补齐根级开源治理文件 `core_sha256` 清单并在 `clear --verified --readback-done` 绑定 `check-grounding` 与 `cae-axioms` 静态门禁双核子进程自检。

## [5.0.0] - 2026-12-07

围绕“四端通用纯标准库 CLI 验证底座 + 按大版本低频锚定单端主力”顶层架构开展的减法瘦身、核心写作技能提质与跨端门禁确定性升级大版本；全程保持 `cae-axioms` 公理内核、纯核 Lean 4 签名骨架与 139 条黄金哈希锁完整冻结零削弱。

- **顶层主力锚定、双模围栏规则瘦身与课题三行锚点置顶恢复（`fleet_profile.json`、`install.py`、`template/user-guard/rules/AGENTS.md`、`session_context_loader.py`、`user_words.py`）**：
  - 在 `fleet_profile.json` 新增 `epoch_primary_client`（当前锚定 `antigravity`），全面解绑主力交互端同端原生子代理与工作流的外置流计数、外置票据确认与原生完工账单拦截，其余三端专职承担按需无头工兵、异构 `--clean-room` 盲审与备用交互宿主。
  - 将四端渲染后的常驻全局规则精简至高信噪比红线篇幅，并在 `install.py` 引入跳过代码围栏的 `<!-- user-guard:managed:start/end -->` 双模精确合并与 `--uninstall` 剥离（保留前置与后置自定义规则、UTF-8 BOM 及同级 `fleet_profile.local.json`，半边损坏围栏按 fail-closed 拒删）。
  - 在 `user_words.py` 与 `session_context_loader.py` 支持从课题目录 `.cae/project_anchors.md`（上限 `2048` UTF-8 字节，拒绝符号链接）或会话状态加载核心数学总纲、已否决路线与现役数据批次三行锚点，在三端压缩恢复时置顶注入。
- **确定性交付覆盖门禁、发版硬门禁与学术写作三工件隔离重构（`coverage_gate.py`、`release_gate.py`、`grounding.py`、`template/user-guard/skills/cae-writing/`、`template/cloud-gemini/`）**：
  - 新增纯标准库 CLI `coverage_gate.py`，按 JSON 交付契约确定性校验算例轴 × 对照方法覆盖率、现役数据代次标签一致性（拦截跨代与已取消分支混引）以及图表文件非空与非纯白有效像素（支持 PNG 原生解压采样、PDF 流对象与 SVG 矢量图元校验）。
  - 新增纯标准库 CLI `release_gate.py`，强校验干净工作树、本地与远端提交完全一致、四处版本真源（`plugin.json`、`CHANGELOG.md`、`CITATION.cff`、`update-cc-switch-wsl.sh`）一致、标签唯一性及远端跨平台 CI 全绿后方可放行发版打标；两款验证器同步纳入 `fleet_state.py` `core_sha256` 清单与 `--export-cloud-skills` 云端导出。
  - 在 `check-grounding` 新增 `--mode paper` 论文体裁机械卫生扫描，自动拦截文稿正文残留的测试脚本名、票据账单路径、本机用户路径与脚手架审计标签；整篇重写 `cae-writing` 技能与六份体裁参考指南，建立“科学立意漏斗提纲 → 完整前提事实卡 → 干净上下文整篇执笔”三工件审写物理隔离流程。
- **跨端门禁双围栏副产物分级、三帽超时与钩子确定性瘦身（`dispatch.py`、`status_guard.py`、`reply_repeat_guard.py`、`handoff_gate.py`、`template/user-guard/hooks.json`）**：
  - 在 `dispatch.py` 拆分 Gate 2 编码后与验收后两道快照围栏，按 `C -> B -> A` 严格优先级区分越界篡改（`scope_violation`）、未追踪包管理锁文件污染（首轮告警清理，终轮若验收退出码为 `0` 则记 `verify_dirty_worktree` 与 `dirty_worktree_blocked` 阻断自动回写）及任意深度构建缓存目录（`.lake`、`build` 等自动忽略）；新增 `verify_timeout` 三帽独立计时、新建文件与包初始化规划预警，以及未回写门禁流的授权子集草稿补丁无条件抢救（标记 `unverified_draft`）。
  - 解耦外部重负载账单持久化并输出独立 `<run_id>_bill.md`（显式记录 `agent_status`、`verify_status`、`scope_status`、`delivery_outcome` 四状态）与 `cae_harness.py ack-bill` 人工核销入口；在 `reply_repeat_guard.py` 退役脆弱自然语言主谓宾审判与自由文本 Token 算术正则，保留单测失败谎报（支持小型基准套件）与重负载失败谎报硬拦截，并对单纯漏报按 `run_id` 执行至多一次温和提醒（跨轮标记 `settled_with_warning` 永不死锁）。
  - 在 `status_guard.py` 退役重型抽象语法求值器，收敛为线性确定性 AST 静态扫描（不透明动态内联写脚本在交互主会话请求确认、在无沙箱无头调用硬拒绝），并新增零 Win32 SMB 阻塞的纯内存跨机 UNC 拦截与 fail-closed 读写分离禁区（`deny_read_paths` 与 `deny_write_paths`，含祖先目录递归检索防穿透与工作区自锁校验）。

## [4.0.3] - 2026-12-07

针对跨平台持续集成环境中轨迹首次打开瞬态异常重试、Windows 8.3 短路径测试夹具与临时目录权限继承性核验，以及不可变 Release 两阶段发版门禁顺序的补丁完善版本。

- **轨迹首次打开失败逐条隔离重试（`observability.py`）**：在 `_append_trace_events` 未建立持久文件描述符阶段，对 `_open_append_no_link` 瞬态 `OSError` 改为按单条事件计入丢弃并继续为同批后续事件重试打开，消除多线程合并出队时连带丢弃整批后续事件的竞态。
- **跨平台 CI 测试夹具与发版门禁顺序校准（`tests/test_v402_hardening_offline.py`、`template/user-guard/skills/fleet-evolve/SKILL.md`）**：统一调用 `.resolve()` 规范化 `TemporaryDirectory` 在 Windows `8.3` 短路径环境下的临时根目录，并将临时目录权限测试改为基于 `icacls /save` 语言无关安全描述符校验显式组访问控制项继承与 `D:P` 保护标志；在 `fleet-evolve` 发版规程中明确先推 `main` 验证远端跨平台 CI 全绿及首页 `About` 元信息一致、再打标签发布不可变 Release 的两阶段硬顺序。

## [4.0.2] - 2026-12-06

针对云端静态公理边界、Windows Python 3.13 隔离沙箱临时目录权限、波次细粒度依赖与门禁补丁抢救、非内联只读分页预算、并发回执防误杀以及重负载部分成功账单核验的加固版本。

- **带类型相继式静态边界、Lean 记号封堵与云盘交接预检加固（`sequent_lean_proof.py`、`contract.py`、`lean_gate.py`、`faithfulness_packet.py`、`sequent_kernel.py`、`cloud_handoff_guard.py`、`journal-en.md`）**：
  - 在 `sequent_lean_proof.py` 生成的期望类型与唯一存在辅助定义中统一使用 `_root_.Eq` 完全限定名；在 `contract.py` 与 `lean_gate.py` 中封堵 `notation`、`builtin_notation`、`builtin_macro`、`builtin_macro_rules`、`builtin_elab`、`builtin_elab_rules`、`declare_syntax_cat`、`infix`、`infixl`、`infixr`、`prefix`、`postfix` 及独立 `attribute [init]` 属性绑定，防止云端静态模式下重定义等号或注入初始化钩子。
  - 在 `faithfulness_packet.py` 与 `sequent_kernel.py` 离线模式（`run_lean=False`）下区分静态合规 `lean_file` 保守函数唯一性证明链与真实未消开放前提，保留 `UNVERIFIED_OBJECT_PROOF` 缺口而不误报下游实参端口代换冲突。
  - 在 `cloud_handoff_guard.py` 中收紧键值凭据占位符判定（拦截含正斜杠的 Base64 明文令牌与 Windows `set` 引号赋值），并拦截连字符 `-` 开头的文件名或目录名；在 `journal-en.md` 中补齐本机 `--isolation clean_room` 与云端隔离子代理双路径盲读说明。
- **波次细粒度依赖、门禁补丁抢救、只读分页预算与快照容错加固（`config.py`、`dispatch.py`、`read_plan.py`、`engines.py`、`worktree.py`、`observability.py`）**：
  - 在 `config.py` 的 `_managed_temp_dir` 中针对 Windows 用户目录内非链接临时父目录使用继承型目录创建，解决 Python 3.13 默认 `0o700` `OWNER RIGHTS` 保护型访问控制列表阻断 Codex 提权沙箱新建文件回读的问题，同时对用户目录外共享路径保持 `0o700` 隔离。
  - 在 `dispatch.py` 中重构多波次依赖判定：新增 `depends_on` 显式前序流依赖与 `strict_upstream_root` 选项，取代旧版整仓根目录一刀切阻断，默认仅阻断 `write_scope` 或显式 `files` 与前序失败可写流存在交集的后续流，并为跳过流保留已声明的 `model` 字段。
  - 在 `dispatch.py`、`engines.py` 与 `worktree.py` 中新增 `_salvage_uncommitted_gate` 与按需 `allow_unreadable` 抢救快照：保持执行期与回写期不可读文件严格拒收不变，同时在门禁未提交退出时跳过写范围内不可读项（记入 `salvage_skipped_unreadable`）并将可读净改动保存为 `salvaged_patch_file`；支持返修轮依据验收输出引用的写范围外既有文件返回经核实的 `insufficient_write_scope` 阻断，在排除构建临时产物干扰后对连续两轮零新改动同因失败触发 `verify_stalled_identical_failure` 早停，并在 `plan` 阶段前置运行 `_protect_verification_inputs`。
  - 在 `dispatch.py` 与 `read_plan.py` 中新增非内联只读分页读取预算核算（`estimated_tool_read_chunks`、`non_inline_bytes`、`exceeds_tool_read_budget`）与不超过 `256 KiB` 的分片建议；自动豁免落入目标目录内的 `--output` 及其原子临时文件，在只读范围复核中将新增且验明结构的并发 `cae-harness` 回执单列为 `external_harness_receipts`。
  - 在 `engines.py` 中合并 `parsed_cmd` 与 Shell 只读命令路径提取并校验常规文件存在性，支持连接号行段与破折号词干防截断，过滤临时工作树与 `mktemp` 路径误报并移除同名外部参考文件基名宽放；在 `observability.py` 中将 `TRACE_QUEUE_MAXSIZE` 提升至 `2048`，按流复用已打开轨迹文件描述符批量写入并串行化终态 `live` 快照落盘，消除云盘同步硬链接触发的二次打开丢帧。
- **部分成功重负载账单主语判定与通用科学计算仓校核降噪（`reply_repeat_guard.py`、`grounding.py`、`tests/test_v402_hardening_offline.py`）**：
  - 在 `reply_repeat_guard.py` 中新增 `_claims_all_heavy_work_succeeded` 分句主语核验，在如实披露批次失败或部分完成的前提下放行组件单测与断言局部通过陈述，同时严格拦截并列主语、括号流数及无失败披露的整批成功误报。
  - 在 `grounding.py` 中精确豁免通用课题仓标准许可证与发行说明文件，排除 `.lake`、`.elan`、`.mkl`、`.tools` 等工具链缓存目录，为通用仓代理指令文件补充四端工具链标准缩写锚点，纳入 `.inc`、`.control`、`.mk`、`.def`、`Makefile` 与 `configure` 源码锚点，并在通用仓默认仅对 `--base-ref` 变更集或显式目标执行 SVG 断连检查（上游配置仓保持全量严检不变）。

## [4.0.1] - 2026-12-06

针对 Windows 8.3 短路径运行环境、带类型相继式与 Lean 证明绑定健全性、网页派工桥接并发隔离、云盘交接预检以及公开文档与架构图的补丁完善版本。

- **Windows 8.3 短路径与跨卷文件锁全链路兼容（`uguard_core.py`、`status_guard.py`、`handoff_gate.py`、`_harness/{config,dispatch}.py`、`tools/cloud-relay/{cae_web_bridge,deploy_web_bridge}.py`、`cloud_handoff_guard.py`）**：
  - 在 `uguard_core._expand_windows_short_path` 中统一使用 `\\?\` 与 `\\?\UNC\` 长路径前缀调用 `GetLongPathNameW`，兼容短路径未超限而展开后超过 `MAX_PATH` 的目录，并完整保留 `\\?\Volume{GUID}` 卷路径标识；在 `resolve_local_lock_root` 中兼容未设置 `LOCALAPPDATA` 且父目录尚未创建的环境，并在 `try_unlink_unheld_lock` 中解析隔离锁路径与祖先链接；新增 `has_unsafe_hardlink` 通过 `FindFirstFileNameW` 区分外部硬链接与 Google Drive 桌面端 `.tmp.driveupload`、`.tmp.drivedownload` 同源暂存硬链接，使安装同步、桥接引导与状态原子替换在实时云盘同步目录下零冲突运行。
  - 修复 GitHub Actions 等 Windows 环境 `%TEMP%` 含 `RUNNER~1` 短路径别名时，`dispatch.py` 观测路径归属校验、`config.py` 宿主人工硬锁目录保护、`handoff_gate.py` 补丁基线比对、`status_guard.py` 边界续租键、`deploy_web_bridge.py` 主目录重叠检测及 `cae_web_bridge.py` 根目录白名单比较出现的长短路径不一致问题，同步全仓 `uguard_core.py` 镜像。
- **带类型相继式核验、有限模型与 Lean 证明绑定健全性加固（`template/user-guard/skills/cae-axioms/scripts/_axiom_lib/{sequent_kernel,sequent_result,sequent_lean_proof,faithfulness_packet}.py`、`axiom_kernel.py`）**：
  - 在生成的项目 Lean 证明绑定见证中对 `Not`、`And`、`Or`、`Iff`、`Exists` 使用 `_root_.` 完全限定名以防项目命名空间遮蔽，并在 `faithfulness_packet.py` 中拦截项目 `.lean` 源码伪造 `ObjectSequentBinding_` 保留绑定标识。
  - 补齐 `forall_intro` 特征变元 α 重命名；追踪保守函数传递依赖的 `base_ops` 并在保真包独立反例探针中补齐 `u_f` 依赖的底层算子及缺失定义域守卫检测；拦截仅由有限模型验证存在唯一性（`∃!`）的保守函数混入多态 Lean `def_i` 全称前提；将中间步骤 `finite_evidence` 反例计入下游污染锥（`REFUTED_DEPENDENCY`），对顶层 `finite_model` 强制执行目标反例与空真优先复核，并在 Markdown 报告中输出 `scope=declared_finite_model`。
- **网页派工桥接并发隔离与云盘交接安全加固（`tools/cloud-relay/{cae_web_bridge,deploy_web_bridge,wsl_drive_sync.sh,rclone_filter_rules.txt,restore_text_assets.py}`、`cloud_handoff_guard.py`、`restore_lean_files.py`、`install.py`）**：
  - 在 `cae_web_bridge.py` 中为每个请求派生独立 `harness_session_id` 以消除并发轻任务与重任务票据 `SUPERSEDED` 互踩，禁止将可写根目录指向安全原语路径，修复 `running` 阶段工作进程异常退出的状态回收、心跳异常时的子进程清理与轨迹未生成时的平滑返回；在 `deploy_web_bridge.py` 中补充双配置写盘失败时的 `.bak` 自动回滚。
  - 在 `cloud_handoff_guard.py` 中拦截以 `-` 开头的入口文件名、遍历同一行多处键值凭据、在生成合入命令前递归校验子目录符号链接并统一添加 `./` 前缀，并修正 `resume-check` 对相对路径与越界下载路径的防护；在 `wsl_drive_sync.sh` 与 `rclone_filter_rules.txt` 中对齐多目录过滤并校验目的盘只读挂载。
- **架构 SVG、云端覆盖层与公开治理文档同步（`docs/assets/*.svg`、`template/cloud-gemini/`、`README.md`、`docs/`、`SECURITY.md`、`LEGAL.md`、`CONTRIBUTING.md`、`CITATION.cff`）**：
  - 更新 `axiom-machine-architecture.svg`、`user-panorama-overview.svg` 与 `user-and-evolution-flow.svg` 至 `0 -> 1 -> (2M | 2E) -> 3` 分册架构与现行术语；同步云端 `fleet-evolve` 与 `cae-axioms` 的九份 `.lean.txt` 说明及 PowerShell 无占位符可直接复制命令示例。

## [4.0.0] - 2026-12-06

面向本机工作站四端模式与云端 Gemini 接力模式的双环境单源大版本升级，统一以 `template/` 为上游真源。新增云端五项技能单源导出、云盘原字节交接预检合入和网页到本机的受控派工适配，并补齐四端按受管清单精确卸载及实机兼容修复。

- **开放世界带类型相继式与前提赤字清算内核升级（`template/user-guard/skills/cae-axioms/`、`template/cloud-gemini/`、`tests/test_v50_sequent_kernel_blind_suites.py`）**：
  - 将公理分册重划为 `frozen (0, 1) -> evolving (2M | 2E) -> project (3)` 正交单向无环图：第 0 层定义显式自由变元语境、精化类型守卫、保守定义存在唯一性义务与前提赤字守恒律；第 1 层统一采用入参守卫与窄输出类型签名（分离预序泛函子水平集与度量误差强制桥接，移除标量凸熵选解词条与预设约束分类表）；第 `2M` 层剥离无黏弱解间断熵不等式并解耦数学泛函单调性与物理时间反演宇称；第 `2E` 层按需承载经验观测中介、强基线全生命周期成本对比与同源混合纤维不可分定理。
  - 新增 `SequentCore.lean`、`MathSignatures.lean`、`MechanicsSignatures.lean` 与 `EpistemicSignatures.lean` 标准签名库，以及 `axiom_kernel.py` 带类型推导图核验入口。新核处理端口拼装、有限模型数据、前提赤字和净室翻译保真包，拒绝运行项目提供的 Python 探针。
  - 有限解释由受信内核独立求值，`VERIFIED_IN_FINITE_MODEL` 绑定完整解释和摘要；析取分支统一全求值以消除空真顺序敏感，反例判定优先于空真标记且目标穷举反例优先判定 `REFUTED_BY_COUNTERMODEL`。目标反例须满足原声明前提并使目标为假，零入参中间步骤反例仅合并上游开放前提实有自由变元以防误反证合法推导或同名异类变元冲突，中间步骤反例记录为 `REFUTED_DEPENDENCY`。单一有限模型的成立结果不扩展为未限制论域的全称证明。
  - 项目 Lean 证明强制校验 `.lean` 后缀，由相继式生成的期望类型保留显式语境自由变元、先展平嵌套合取与析取再右结合以与端口规范形对齐，并拒绝将依赖未闭合开放前提的保守函数按全域规格绑定至 Lean 证明，经指名定理实际编译和审计后才计入证明。步骤 `free_vars` 准确按公式实有自由变元计算（端口代换仅在失配时计入桥接公式自由变元）并校验函数唯一性步骤存在性；标准签名库编译与目标证明分别记录，目标证明确认后方可输出 `KERNEL_VERIFIED`。现役 `axiom_gate.py`、ROM、`portfolio`、`packet_replay` 及既有黄金哈希验收继续保留。
- **云端五技能单源导出与云盘原字节交接（`install.py`、`template/cloud-gemini/`、`tools/cloud-relay/`、`template/user-guard/skills/cae-harness/scripts/cloud_handoff_guard.py`、`docs/cloud-gemini-relay.md`）**：
  - 新增 `template/cloud-gemini/` 覆盖层与 `install.py --export-cloud-skills <目录>`，自动从 `template/user-guard/` 派生 `cae-axioms`、`cae-harness`、`cae-writing`、`fleet-evolve` 与 `cfd-sciml-research-dossier` 五项云端技能，封装九份 `.lean.txt` 源码（四份标准签名库、四份既有纯核骨架与 `KernelAudit.lean`）并生成 `lean_sha256_manifest.json` 与 `EXPORT_MANIFEST.json`；导出时拦截仓库内路径及客户端配置目录覆盖，并以大小写不敏感匹配保留目标目录已有的私有 `layer3-*.md` 档案（公开的 `layer3-harness-methodology.md` 随模板同步刷新）。
  - 新增并加固 `cloud_handoff_guard.py`（`preflight` 出站 UTF-8 无 BOM、LF 换行、NTFS 路径合法性、二进制拦截与凭据脱敏预检，以及 `resume-check` 压缩恢复只读盘点），并在 `install.py` 新增 `--verify-handoff` 与 `--apply-handoff`，校验外置清单字节哈希、拒绝 `.git` 与 `_gemini_handoff` 内部路径、拦截 `git ls-files` 受忽略本地私有文件冲突，并在写前执行二次哈希核验。
  - 新增 `tools/cloud-relay/`（`wsl_drive_sync.sh`、`rclone_filter_rules.txt`、`restore_text_assets.py`），补充多层级临时目录、本地环境密钥与常见凭据文件过滤规则，显式传递 `rsync` 退出码、收紧 `pull-handoff` 包含范围并禁用符号链接跟随；在 `restore_text_assets.py` 与 `restore_lean_files.py` 中拦截目录遍历异常与写前目标类型冲突，并精确豁免 Windows 云同步占位符、数据去重与 WOF 压缩重解析标签。
- **网页到本机的受控派工桥接（`tools/cloud-relay/{cae_web_bridge,deploy_web_bridge}.py`、`docs/cloud-gemini-relay.md`）**：新增 Python MCP `stdio` 桥接服务、Windows 本地代理部署脚本与离线回归，接入本地 SSE 代理并提供根目录查询、限行读取、任务规划、执行、状态与轨迹六项工具；配置约束项目路径、客户端、会话及验收命令，复用 `cae-harness` 的计划、隔离执行与回执。
  - 只读轻任务沿用 `cae-harness` 的 `is_heavy` 判据放行，执行时重检阈值；重负载与可写任务通过本机 CLI 按 `plan_hash` 登记批准后再持票执行。
  - 请求编号绑定参数，已启动任务的重复提交返回原状态；任务记录与回执持久保存，重连后可查询，心跳失联时保留状态供核实，并在工作进程异常启动失败或部署写盘失败时正确落盘与回收进程。
- **代理与降阶模型验收判据补齐（`template/user-guard/skills/cae-axioms/scripts/_axiom_lib/rules.py`）**：修复省略或置空 `online_complexity_decoupled`、`subspace_coverage_verified` 时跳过 `S4` 判据的问题，保留显式否定的原错误码与肯定声明的客观见证要求，并补充缺省字段回归测试。
- **交接目录排除与文档校核同步（`template/user-guard/skills/cae-harness/scripts/_harness/grounding.py`、`template/cloud-gemini/`）**：将 `_gemini_handoff` 纳入全仓文档扫描的归档排除集合，避免待合入交接副本与现役文档重复计数；云端技能统一采用批次同级外置清单，并精炼本体模态、组合审查与复演说明表述。
- **四客户端实机兼容加固与按受管清单精确卸载（`install.py`、`install.ps1`、`template/claude/router/{router,ccswitch_admin}.py`、`template/user-guard/skills/cae-harness/scripts/_harness/{config,dispatch}.py`、`fleet_profile.json`）**：
  - 新增 `install.py --uninstall`（支持 `--app`、`--dry-run` 与自定义目录），校验 Antigravity `plugin.json` 受管身份与三端主目录安全边界后，精确移除受管插件、钩子条目、只读代理及 `AGENTS.md`、`CLAUDE.md` 中的标准 `R0-R11` 头段，完整还原用户自定义规则尾段并保留内置 `.system` 技能与状态数据库。
  - 区分交互终端支持的全量挡位（如 `ultra`）与无头单模型默认挡位（`max`），消除实机交互配置在 `--audit-upgrade` 中的误报；将客户端桌面版本基线纳入能力矩阵，以 `hooks.json` 实际槽位比对统一产出脱敏 Codex `[hooks.state]` 孤儿槽位，并隔离 Windows MSIX 包逐项读取异常。
  - 在 `followup --effort` 对齐 `EFFORT_LADDER` 全量挡位（含 `minimal` 与 `ultra`），为非 Git 目录补充 `.git` 祖先快筛以规避冗余子进程调用，并在 `install.ps1` 中修正 `-B -X utf8` 参数顺序且保持 UTF-8 BOM 与 CRLF 编码。
  - 升级 `router.py` 与 `ccswitch_admin.py`：兼容 CC Switch `schema 31`（动态列发现），在全部 `?mode=ro` 只读连接显式执行 `PRAGMA query_only = ON`，支持 IPv6 回环监听地址与规范化上游 URL 持久化，并支持 `PATCH`、`DELETE` 请求体转发、`/count_tokens` 剥离 `output_config`、剥离 `[1m]`/`[1M]` 后缀与 SSE 异常断开复位。
- **底层原语、Shell 词法、钩子与状态机协同修复（`uguard_core.py`、`shell_lex.py`、`status_guard.py`、`handoff_gate.py`、`user_words.py`、`uguard_hook.py`、`_harness/`、`_axiom_lib/`）**：
  - 合入宿主 `human_locks` 人工硬锁、非有限锁超时归零、锁文件非独立普通文件分阶段元数据诊断、Windows 云盘同步与客户端配置目录 `.lock` 确定性隔离至 `%LOCALAPPDATA%/user-guard/locks/`（含全祖先链链接校验与低频陈旧锁清扫）以及 `sanitize_surrogates`、`_REAL_SLEEP` 原语并同步全仓 `uguard_core.py` 镜像。同时在 `_harness/_uguard.py` 与 `cloud_handoff_guard.py` 中补齐公开原语导出、事件超时表一致化、键值明文密钥扫描、不可读子目录遍历拦截、按清单安全合入命令及纯标准库独立回退。
  - 修复 `shell_lex.py` 与 `handoff_gate.py` 对 `<<<` here-string、复合引号 Heredoc 定界符、行内 `#` 注释、ANSI-C `$'...'` 转义引号（如 `git $'push'`）、`freeze` 态 `git -c core.hooksPath`/`--exec-path` 注入、解释器标准输入及 `git ls-files -o`/`git grep -o` 短选项的处理。
  - 加固 `status_guard.py` 四端受信技能目录白名单、逐子句跟踪目录的 `.NET [IO.File]` 越界写拦截、内联 Python `Path.as_uri()` 与 `sqlite3`/`dbm`/`shelve` 外部写检测及只读子代理单引号安全 Heredoc 支持；补齐 `worktree.py` 单文件写范围校验、`case.py` 相对根目录解析与无锁只读报告、`replay.py` 数据块原子写盘及只读 Git `--no-optional-locks` 参数。
- **分层文档重写与双环境离线回归套件（`README.md`、`AGENTS.md`、`docs/`、`tests/test_v40_dual_env_offline.py`、`.github/workflows/ci.yml`）**：
  - 新增 `docs/cloud-gemini-relay.md` 云端接力指南，整篇精炼更新全仓文档与更新日志，新增双环境回归套件 `tests/test_v40_dual_env_offline.py` 并接入跨平台 CI 流程。

## [3.3.0] - 2026-12-03

- 新增无头任务运行期可观测模块（`observability.py`），支持进展快照、按字节游标分页读取 JSONL 轨迹与有界等待；门禁返修支持复用已核验的原会话并记录逐轮用量与实际回写结果。
- 强化验收命令关联测试与容差文件写保护；支持工作代理报告前置条件缺失或写范围不足，由总控核实并将受阻流计入未成功交付。
- 新增宿主级人工硬锁（`human_locks.json`）及离线查询支持，在工作进程启动、验收与仓库锁内回写前再次核验权限并分会话记录状态代次。
- WSL2 跨子系统调用改用独占 Windows 作业对象回收进程树，包装进程提前返回零且缺少完成凭据时显式判定失败。

## [3.2.0] - 2026-12-03

- 重构 `cae-axioms` 四层公理分册为 `frozen (1, 1.5) -> evolving (2M, 2)` 条款级单向无环图，修正单组分相变声速退化边界与材料客观性张量变换表述，并核准 `layer-citations.md` 原始出版信息。
- 将四份零 Mathlib 纯核 Lean 4 骨架全部 139 条公开定理、44 项定义体与 17 项归纳或结构类型纳入 Lean `4.36.x` 黄金哈希锁；`KernelAudit.lean` 增加源码头与 `.olean` 导入核对、带索引归纳类型拦截及隔离临时目录源码写入。
- 在 `_axiom_lib` 中将 `structured_issues` 纳入 `stage_digest` 摘要链，拦截 `export-packet` 自评字段泄漏，收紧回执路径边界匹配并将 `uguard_core.py` 统一镜像至四端 `_axiom_lib/`。
- 在 `_harness/worktree.py` 抽象仓库级 `worktree_commit_lock` 包裹隔离工作树回写与共享目录快照，消除瞬态临时文件并发污染并完善异常逆序回滚。

## [3.1.2] - 2026-12-02

- 在 `uguard_hook.py` 原生 `Stop` 路径中为已形成的硬停机或阻断结果预先注册超时保护 JSON，防止次级检查触发墙钟超时丢失停机指令，并补充 Antigravity 非 `PreToolUse` 事件载荷解析异常诊断。
- 在 `_harness/drivers.py` 新增隔离模式 `[hooks.state]` 路径键精确重映射与 Windows 隔离目录 `-c windows.sandbox="unelevated"` 参数，解决临时 `CODEX_HOME` 钩子失配与无头沙箱挂起问题。
- 改进 `install.py` 对 Antigravity 内置 `hooks.md` 的钩子事件识别逻辑，区分未探测状态与不支持状态，并将 `plugin validate --strict` 结果写入能力矩阵。

## [3.1.1] - 2026-12-02

- `cae_harness.py` 在包加载完成后向门面命名空间导出 `_HARNESS_PKG_NAME`，消除同进程多路径加载时的跨副本模块分裂。
- 修正离线测试套件在 Linux 及 Python 3.11 下模拟 `Path.stat` 的路径解析递归问题，并为共享目录并发测试补充双阶段线程同步屏障。

## [3.1.0] - 2026-12-02

- 建立唯一底层安全原语 `hooks/_lib/uguard_core.py`，统一符号链接与重解析点判定、拒绝硬链接的原子写盘、跨平台文件锁、严格 LF 分帧 JSONL 读取、`hook_safety` 墙钟上限夹紧及 UTF-8 POSIX 字节序路径排序，消除 `hooks/_lib/` 循环依赖。
- 将 `cae_harness.py` 重构为基于 `spec_from_file_location` 的真 Python 包门面（移除 `exec()` 文本拼接），新增可写流隔离工作树（`git_worktree` / `temp_copy`）与四阶段逆序回滚原子回写、跨工作区 `--ref-files` 只读镜像暂存及批次 `delivery_outcome` 归约。
- 为 `handoff_gate.py` 原生 `PreToolUse` 增加锁前零刷盘只读快通道，重构 Claude 自动与手动压缩计数核对，在 `user_words.py` 引入预写发布意图文件与单调代次前滚恢复，并隔离 `reply_repeat_guard.py` 确定性硬检查与启发式提醒。
- 在 `install.py` 引入声明式 `InstallPlan` 与“先写脚本库、再更注册表、后清旧缓存”提交序，升级 `ccswitch_admin.py` 兼容 SQLite `schema 30`。

## [3.0.5] - 2026-12-01

- 收紧 `_harness` 写范围子集判定（拦截公共子串与 `globstar` 放大）、`fast_stat` 脏小文件哈希补算、重叠目录可写流波次内串行化及 `reconcile.py` 子目录相对路径裁剪；移除 `probe_backends` 默认写删副作用。
- 将钩子 `state_dir` 移出普通可写白名单，提取共用 `_lib/shell_lex.py` 合并三端 `PreToolUse` 校验，修复默认 `advisory` 模式下显式交接指令与 Codex 手动 `/compact` 计数偏差，并强化 `router.py` 回环 `Host` 校验。
- 在 `cae-axioms` 静态与真内核检查中拦截元编程指令与保留模块名冲突，支持传递本地 `.lean` 依赖打包与 `verify-replay` 副本核验后原子写入，并精化 `layer1_5` 与 `layer2m` 局部数学条件表述。
- 将 SVG 像素几何校验统一至 `grounding.py` 的 `audit_svg_geometry`，重排三张架构图避免连线穿插。

## [3.0.4] - 2026-12-01

- 解耦 `session_context_loader.py` 原话归档写入与缺口复核，区分短句否定纠偏与肯定确认，压缩恢复超预算时优先保留最新指令、关键裁定与归档路径，并在交接模板中增设已否决或替代路线说明。
- 收窄 `reply_repeat_guard.py` 存量缺口检查适用范围，拦截含未完成状态标记的伪终态报告与裸文件名跨目录误匹配，并按工具启动序号绑定文档审校记录。
- 在 `cae-axioms` 引入显式冲突派生谱系锁定（防止子孙案卷覆盖 `original_claim_status`），统一 Lean 模块拓扑排序与三层白名单校验，并在 `SKILL.md` 与 `layer2-domain-audit.md` 补充前提版本核验（Step 0）。

## [3.0.3] - 2026-11-30

- 将三端 `SessionStart`、`PreInvocation` 与 `UserPromptSubmit` 对 `reply_repeat_guard` 的导入改为按需延迟加载并补充 `ImportError` 隔离，降低常规新会话冷启动开销并兼容精简脚本子集环境。

## [3.0.2] - 2026-11-29

- 在 `reply_repeat_guard.py` 中将三端轨迹统一拆分为推理、可见正文、工具活动与终态四通道，拦截纯思考零正文停止与重试空确认回复，并在 `UserPromptSubmit` 与 `PreInvocation` 跟踪跨轮并发抢占导致的空白回合。
- 在 `_harness/engines.py` 分离正式可见回复与内部推理摘录，防止软超时抢救将内部思考草稿误判为正式回执，并在净室多文件内联时显式列出被排除的指令文件。
- 为全局规则模板 `R3.6` 补充无钩子端每轮可见正文自检与续接补发要求，并为真内核 Lean 测试增加进度心跳与宽松超时保护。

## [3.0.1] - 2026-11-29

- 重写 `cae-axioms` Lean 原始字符串与插值字符串剥离器以阻断编译期指令绕过，排除案卷自身避免 `export-packet` 文件树漂移，采用分支无关盲审模板，并校准 `S2` 跳跃关系超定判据、`S3` `iv1_mode` 与 `exhaustive_domain` 逐元素核验。
- 在 `_harness` 中保留 `read-plan --emit-spec` 的 `file_line_ranges` 按行流式内联大文件，修正跨分片超时暴露逻辑与多轮 `batch gate` 作用域校验。

## [3.0.0] - 2026-11-29

- 解耦同端原生子代理编排与外部跨端无头派工票据：同端只读子代理及显式原生工作流免外置票据直接运行，仅对外部 `cae_harness.py` 重负载与裸调无头 CLI 实施票据校验。
- 将外部写入会话续租强绑定至工具调用标识、规范化工具名与目标路径，升级三端为单入口 `uguard_hook.py` 调度（每生命周期事件仅启动单个短进程，保持 `hooks.json` 稳定以保护 Codex 信任哈希）。

## [2.1.2] - 2026-11-28

- 统一 Windows、POSIX 与 WSL2 对独立目录 `~/.local/share/codex-package/bin` 的最高探测优先级，并在 `--audit-upgrade` 新增包目录隔离检查与 CC Switch `schema 29` 超基线提示。
- 为 `--sync-model-defaults` 缺失模型缓存补充显式提示，并为 `update-cc-switch-wsl.sh` 的包管理器调用重定向标准输入以防管道截断。

## [2.1.1] - 2026-11-28

- 修复 `reply_repeat_guard.py` 子代理字典登记引发的哈希类型异常，激活 `handoff_gate.py` 三压缩均值间隔告警并新增单回合高频压缩保护（`turn_cp_thrashing`）。
- 补齐 `status_guard.py` 对字面量 `str.join` 与定长元组解包的静态求值以消除只读 `git` 误报，拦截 `git grep -O` 分页调用，并新增双压缩窗口实质助手回复归档与长文分块写作指引。

## [2.1.0] - 2026-11-28

- 新增按需公理审查技能 `cae-axioms`，建立四层单向公理分册与经典文献非前提索引 `layer-citations.md`。
- 实现纯标准库双档状态机 `axiom_gate.py`（`--profile core` 四关与 `--profile cae` 五关）、双哈希失效追踪、根冲突吸收态及净室复演协议（`export-packet` / `verify-replay`）。
- 编写四份零 Mathlib 纯核 Lean 4 骨架（`LogicCore`、`ConvexDirectSum`、`GalileanBox`、`DissipationGeneric`）与受控内核重放驱动 `KernelAudit.lean`。

## [2.0.6] - 2026-11-26

- 新增 `LEGAL.md`、`SECURITY.md`、`CONTRIBUTING.md`、`CODE_OF_CONDUCT.md` 与 `.github/` 合规交互模板，明确独立开源定位、商标权属、DCO 1.1 原创署名及免责边界。
- 为全仓受管 `.py`、`.sh`、`.ps1` 脚本统一补齐 `SPDX-License-Identifier: Apache-2.0` 许可头与自动化回归检查。

## [2.0.5] - 2026-11-26

- 修复 `status_guard.py` Python AST 检查对 `numpy.savez` 关键字解包、`Path.parent` 静态求值及纯数值辅助函数重复展开的误报与耗时问题。
- 为 `cmd_batch` 同波次多路 `agy` 无头进程增加 `1.5 s` 错峰启动间隔，避免并发初始化竞争共享状态目录。

## [2.0.4] - 2026-11-26

- 收敛钩子前导命令拆壳逻辑至 `hooks/_lib/shell_lex.py`，将单体 `cae_harness.py` 拆分为内部 `_harness/` 模块目录并纳入 `core_sha256` 完整性校验。
- 新增按需加载的学术写作与改稿技能 `cae-writing`（含通用语感基线与五类体裁参考分册），并在 `grounding.py` 增加 `--output` 与 `--hygiene-only` 选项。

## [2.0.3] - 2026-11-26

- 适配 Antigravity `modelName` 载荷字段与强度后缀解析，在交接收尾期放行辅助状态查询工具并保护本地会话删除接口。
- 在 `install.py` 新增纯文件只读的 Windows PE 与 Debian 包版本提取，并在 `status_guard.py` 拦截未设超时的桌面 GUI 二进制直接调用以防后台挂起。

## [2.0.2] - 2026-11-25

- 在 `install.py --audit-upgrade` 新增 Codex `[hooks.state]` 信任槽位只读检查，并修复 CLI 版本探测超时后的 POSIX 进程组清理。
- 扩展 `check-grounding --doc-hygiene` 覆盖 `.tex` 与 `.rst` 文档，新增跨格式本地图件断链检查（`broken_local_media_ref`）与无证明空壳定理检查（`unproved_theorem_shell`）。

## [2.0.1] - 2026-11-25

- 在 `README.md` 补充典型日常研发场景说明并同步更新工作流示意图，清理公开文档中的连续斜杠串与易混淆术语。

## [2.0.0] - 2026-11-25

- 在 `cae_harness.py check-grounding` 新增通用文档卫生检查 `--doc-hygiene`（检查计数一致、超长句、斜杠串、跨文档重复与入口页体积预算），确立 T0 至 T3 四级受众文档分层。
- 在 `reply_repeat_guard.py` 新增对称未核实否定结论检查，防止零探测或命令全失败时直接给出不存在或不可用的定论。

## [1.18.13] - 2026-11-25

- 在 `cae_harness.py` 新增三项纯离线核验子命令：变更与依赖核对 `reconcile`、读前尺寸评估与大文件连续行段切分 `read-plan`、跨端阅读覆盖与分歧汇总 `cross-check`。
- 补充 PowerShell 尾部反引号续行合并，加固重负载完工核验与压缩恢复对 `reconcile_file` 及活跃 `read-plan` 指针的保留。

## [1.18.12] - 2026-11-24

- 精简常驻规则与技能说明篇幅，将已由自动化脚本覆盖的细则移出常驻提示词。
- 为审查任务引入阻断级与建议级严重度区分、按高危词风险分层选挡，并将 `gate` 默认最大返修轮次收敛至 `2` 轮。

## [1.18.11] - 2026-11-24

- 新增分后端只读内联字节上限（`agy_inline_readonly_max_kib`）与两阶段自适应目录快照（中小目录 SHA-256、大目录元数据快照）。
- 改进 Windows 临时目录退避清理与软超时独立输出文件，新增 `followup` 默认降挡参数，隔离 `dsh` 无头会话目录并在外部无头子进程中跳过顶层交互钩子。

## [1.18.10] - 2026-11-23

- 在 `cae_harness.py plan` 中对显式 `--files` 只读流核算声明窗口占比与内联预算，超窗时默认拦截并给出分片建议（`suggested_shards`）。
- 支持 `agy` 带后缀模型在软超时收口阶段自动切换同系列低挡模型，并为无实质进展的超时会话标记不可续接状态。

## [1.18.9] - 2026-11-23

- 按 Antigravity 实际共享活跃上下文窗口（`512,000` tokens）校准 `fleet_profile.json` 单分片安全输入预算与压缩恢复缩放系数，修正文档旧引用。

## [1.18.8] - 2026-11-22

- 在 `cmd_batch` 中默认令前序可写波次失败阻断同工作区后续波次（支持 `run_on_upstream_failure` 显式放行），软超时收口自动调低推理挡位，并将 `.julia` 纳入默认快照忽略目录。

## [1.18.7] - 2026-11-22

- 在 `router.py` 中阻断携带真实卡片密钥向非回环远端发送明文 `http://` 请求并收敛错误日志字段，按单一归属原则精简 `template/user-guard/rules/AGENTS.md`。

## [1.18.6] - 2026-11-22

- 在 `README.md` 明确官方 OAuth 登录与官方按量 API Key 的使用边界及 `ccswitch_admin.py` 切卡钩子保护机制，优化文档 Mermaid 图表方向与窄屏表格列宽。

## [1.18.5] - 2026-11-22

- 修正 `docs/architecture-and-hooks.md` 单分片安全输入预算展示公式在 GitHub 网页端的行内解析与间距问题。

## [1.18.4] - 2026-11-22

- 替换首页静态 DOI 徽章源以避免加载超时，修正网页端紧邻全角标点的行内 LaTeX 公式空格，并同步更新 SVG 流程图说明。

## [1.18.3] - 2026-11-21

- 在 `cae_harness.py plan` 新增面向日常对话的 3 句话确认条 `chat_brief`（配合本地 `<ticket_id>_card.md` 明细链接），拦截同一回合后台唤醒重复刷票，并前置校验 Windows 与跨子系统 `codex.exe` 只读模式内联传输要求。

## [1.18.2] - 2026-11-21

- 新增 `_is_resolved_within` 兼容 Windows `8.3` 短路径比对，修复引文核验反引号匹配边界与 CI 多脚本语法检查。
- 抽取共用只读 `git` 前缀解析以降低内联脚本误报，支持经用户首次批准并核实成功后的同会话外部业务目录文件编辑续租。

## [1.18.1] - 2026-11-21

- 在 `status_guard.py` 识别 `systemd-run` 包装并拦截伪终端下未禁分页的裸 `git log`/`diff`/`show` 命令，在 `handoff_gate.py` 增加单回合连续多次压缩保护与通用课题钩子源码自省拦截。

## [1.18.0] - 2026-11-21

- 默认启用四端无头会话持久化与 `followup` 续接，实现软超时只读收口与硬超时部分输出抢救（`timeout_salvage`），支持 `--files` 精确暂存与波次并发调度。
- 新增 `hooks/_lib/process_guard.py` 钩子进程墙钟与内存保护，并在 `reply_repeat_guard.py` 拦截局部补测冒充全量测试通过。

## [1.17.6] - 2026-11-20

- 统一 `cae_harness.py`、`install.py`、`user_words.py` 与 `router.py` 对共享内网段、链路本地 IPv6、多协议 URL 凭据与常见令牌前缀的脱敏规则，并为批量润色流接入文档事实核验。

## [1.17.5] - 2026-11-20

- 扩展 Linux 与 WSL2 原生 Antigravity 桌面端探测与零字节码缓存审计，修复 `shell_lex.py` 行注释引号解析，加固 `router.py` 跨站请求拦截，并清理常驻指南中的时期性模型代号。

## [1.17.4] - 2026-11-20

- 在 `fleet_profile.json` 与技能文档中建立无验证器审慎校准与有验证器执行吞吐双轴评估标准，并支持单端受限场景下的同客户端异构模型双盲 `audit` 回退。

## [1.17.3] - 2026-11-20

- 新增基于 `fleet_profile.json` 标签的 `agy` 无头任务模型系列匹配与内部 `native_swarm` 编码工作模型分流配置。

## [1.17.2] - 2026-11-20

- 修复无 `call_id` 并发子代理计数偏差，为内联 Python AST 静态扫描引入节点数与扫描时长上限，优化大目录 `lstat` 体量估算，并补充 `plan --cancel-ticket` 与 JSON 嵌套深度预检。

## [1.17.1] - 2026-11-20

- 统一生成 4 列总览表与 `<ticket_id>_card.md` 明细文件链接，加固 `verify_cmd` 非空校验、Windows 云占位目录重解析标签识别、PowerShell 参数前缀解析及 `router.py` 回环地址约束。

## [1.17.0] - 2026-11-19

- 为无头调度子命令新增四级正交隔离参数 `--isolation`（`full`、`no_skills`、`hooks_only`、`clean_room`），并在 `fleet_profile.json` 建立独立的 `native_agent_profiles` 配置段。

## [1.16.0] - 2026-11-17

- 抽离共享钩子基础库 `hooks/_lib/`（`fs_safety.py`、`shell_lex.py`、`adaptive_policy.py`），新增历史确认单折叠机制（`collapse_historical_cards`）与票据目录文件锁，并在 `AGENTS.md` 明确仓库三层治理结构。

## [1.15.2] - 2026-11-17

- 修复无头 JSON 反斜杠修复逻辑对常见 LaTeX 宏的误转义，增加同工作区并发流快照互斥、命令包装器递归拆壳、POSIX `flock` 文件节点复核及三端只读代理权限收窄。

## [1.15.1] - 2026-11-16

- 将宽幅横向确认表改为窄视口友好的 4 列总览表加纵向 14 项参数明细表，修复新版 `dsh --permission-mode` 参数冲突与多端并列指令选路偏差。

## [1.15.0] - 2026-11-16

- 建立维护期联网评估与派工前离线复查两阶段可用性检查、用户点名 P0 锁定、重负载 `plan` 票据审批与 `--resume-ticket` 跨会话续接、Codex 五事件钩子对称挂载及完工回执核验流程。

## [1.14.2] - 2026-11-15

- 修复 WSL2 PowerShell 互操作进程树清理流重定向误报错问题，新增基于 `reg.exe` 的零写入 MSIX Codex 包路径解析，并将无后缀许可文件与 `.svg` 纳入只读目标收集。

## [1.14.1] - 2026-11-15

- 修复显式专长角色槽位在低挡位下误切换轻量模型及只读暂存区快照基准错位问题，修正 CommonMark 紧邻全角标点的粗体语法。

## [1.14.0] - 2026-11-15

- 在 `fleet_profile.json` 集中管理 `runtime_tunables` 运行阈值，重写平衡 JSON 解码器，支持 PowerShell Base64 编码命令拆壳与 `router.py` 分块传输解析。

## [1.13.0] - 2026-11-15

- 统一五类动态角色槽位（`orchestrator`、`math`、`code`、`review`、`fast`），新增压缩前实质子代理返回筛选、零黑名单文档词法校验子命令 `check-grounding`、`general_project` 与 `upstream_config_repo` 模式识别及国家留学基金委资助说明。

## [1.12.0] - 2026-11-15

- 新增 `fleet_profile.json` 将模型配置与常驻脚本解耦，实现压缩后历轮用户原话与近期已完成子代理摘要双路有界恢复，并在 `fleet_state.py` 增加推荐配置变更提案与用户批准状态锁。

## [1.11.1] - 2026-11-15

- 新增无头只读空上下文盲读选项 `--clean-room`（兼容 `codex`、`claude`、`dsh`），确立盲读、自然书面语重写与词法脱敏核对三步文档校核流程。

## [1.11.0] - 2026-11-15

- 建立外部工具升级耦合分级检查，完善 `status_guard.py` Shell 嵌套深度限制与跨子句目录追踪，并为 `fleet_state.py` 增加跨平台文件锁与 `core_sha256` 校验。

## [1.10.0] - 2026-11-15

- 新增上游维护技能 `fleet-evolve` 与状态管理脚本 `fleet_state.py`，整理用户自备环境前提说明，并修复复杂通配符路径检查与停止标记清洗。

## [1.9.1] - 2026-11-15

- 完善 `ccswitch_admin.py` 对旧版内置提示词与技能同步开关的停用检查，修正模型目录旧项误报与 WSL2 Fake-IP 直连预检。

## [1.9.0] - 2026-11-15

- 新增 DeepSeek Harness（`dsh`）规则与技能同步支持，将 `agy`、`codex`、`claude`、`dsh` 统一纳入 `cae_harness.py` 四客户端调用体系，并补充根目录 `NOTICE` 归属声明。

## [1.8.0] - 2026-11-14

- 新增 Claude Code 全局规则、只读代理与生命周期钩子部署，提供纯标准库本地分流服务 `router.py`、卡片管理脚本 `ccswitch_admin.py` 及零写盘 `--audit-upgrade` 检查模式。

## [1.7.5] - 2026-11-14

- 规范 `docs/` 纯 ASCII 文件命名，补充 `README.md` 英文概览，统一以 `plugin.json` 为唯一版本源并配置跨平台 GitHub Actions 回归工作流。

## [1.7.4] - 2026-11-14

- 精简常驻全局规则篇幅，全面采用 Python 3.11+ 标准库（`tomllib`、`ast.Match`）并清理旧版兼容分支，统一 Codex 钩子 UTF-8 启动参数。

## [1.7.3] - 2026-11-14

- 扩充 `status_guard.py` 内联脚本文件操作函数识别与子壳分组拦截，强制校验非空 `--verify-cmd`，并在 `install.py` 区分云同步目录重解析点与目录联接。

## [1.7.2] - 2026-11-14

- 适配桌面端与 CLI 只读子代理可见性配置，将 `run_workflow` 纳入静态写路径边界检查，并完善 `agy --print-timeout` 超时退出码识别与插件清单字段校验。

## [1.7.1] - 2026-11-14

- 默认在无头推导、编码与审查任务中选用单模型非委派最高推理挡位，并加固跨平台符号链接检查与状态文件锁超时保护。

## [1.7.0] - 2026-11-14

- 新增配额耗尽按运行侧冷却记录与 `--fallback-on-quota` 零改动自动切换机制，并将 Antigravity 只读子代理设为跟随主会话模型。

## [1.6.1] - 2026-11-14

- 新增 `handoff_gate.py` 长会话四阶段（`normal -> advisory -> drain -> freeze`）交接引导钩子，完善跨平台安装脚本与 MCP 配置非破坏性合并。

## [1.5.0] - 2026-11-13

- 初始化 `user-guard` 插件与 `cae-harness` 编排脚本，建立 `R0-R11` 全局工程规则、会话原话归档恢复、项目目录写边界检查与只读审查子代理模板。
