---
name: cae-axioms
description: >
  面向外生目标工程、科学计算与理论建模的按需公理审查技能（分层软公理分册 + Python 硬公理状态机 + 零依赖纯核 Lean 4 真内核校验与净室复演协议）。
  仅在用户明确点名调用时按单向公理依赖序位加载执行审查，并支持经脱敏准入守卫反哺改进状态机与演进层。
---

# 公理审查技能与硬公理状态机（cae-axioms）

本技能提供正交配对的**分层公理法典**、**零依赖 Python 3.11+ 硬公理状态机**与**纯核 Lean 4 真内核校验驱动**。第一层作为零学科特例的**通用公理机器**（`--profile core`），适用于**外生目标**的系统配置、代码开发、软件架构、文稿论证与科研审查（若目标内生依赖于被评主体信念，可在 `core` 档完成结构与 `VERIFIED_NO_T` 审查，禁止正向 $T$ 断言并按需挂载第二层 `2C`）；第二层 `2B` 与 `2C` 跨档通用，层 1.5、层 2M 与 `2A` 作为科学计算扩展档（`--profile cae`）按单向依赖叠加挂载。日常常规编码不主动触发、零常驻钩子，**仅在用户明确点名调用时按需启用**。

## 单向公理依赖序位与按需分册

全套公理体系按**条款级单向无环图**（DAG）维护，严禁下层学科特例向顶层回灌：

- **条款级依赖边**：`第一层（零.1、零.3、一节、五.1） -> 层 1.5`；`第一层 + 层 1.5（一至二节） + 2A·D1–D2 -> 层 2M`（`2A·D1–D3` 不依赖层 2M）；`第一层 + 层 1.5 + 2A·D1–D3 + 层 2M -> 2A 审查规范`；`第一层 + 2B·T1 -> 2B`、`第一层 + 2C·R1–R3 -> 2C`。

| 依赖序位 | 文件路径 | 状态与职责边界 |
| --- | --- | --- |
| 第一层 | [layer1-logic-epistemology.md](references/layer1-logic-epistemology.md) | 封板基线（`frozen`）：多类经典逻辑底座（一.1–一.9）、实质前提（P1–P5）、认识论与外生目标反身边界，仅承接严格逻辑反例驱动的原地修订 |
| 层 1.5 | [layer1_5-math-computation.md](references/layer1_5-math-computation.md) | 封板基线（`frozen`）：仅承接第一层零.1、零.3、一节与五.1，涵盖测度-微分化归、弱解间断、仿射或弯曲流形与附加约束四原型，零物理前提 |
| 层 2M | [layer2m-rational-mechanics.md](references/layer2m-rational-mechanics.md) | 演进态（`evolving`）：承接第一层、层 1.5（一至二节）与 `2A·D1–D2`，涵盖正测度积分收支、惯性对称群、凹熵势与算子级耗散正交，零离散前提 |
| 第二层 | [layer2-domain-audit.md](references/layer2-domain-audit.md) | 封板基线（`frozen`）：`2A` 经验物理（`D1–D3` 前置，规范 1–5 按需挂载 `2M`）、`2B` 书面命题评议、`2C` 反身生态与代理生成系统审查推演 |
| 文献溯源 | [layer-citations.md](references/layer-citations.md) | 元层非前提索引：逐层汇总国际公认经典教材与奠基文献（仅作术语锚定与溯源，不作诉诸权威前提），明确外部仓库零内嵌边界 |

- **第三层外部硬出口**：具体课题的领域冲突树、确定性数值反例程序、项目私有台账与长证明外部工具属第三层外部资产，仅按用户指定路径只读挂载，绝不并入本配置仓库或向公理层回灌。
- **两类硬禁区与初等边界**：连续实分析与分布论前沿定理（弯曲曲面分布乘积、非光滑切换面正则性、Sobolev 空间不适定细节与 Kolmogorov 宽度渐近界）及自然语言提取、传感器误差与外部反身博弈，不强行形式化，由状态机 `non_formalized_zones` 与外部证据槽管理；初等未编入命题按标准数学定理或外部证明助手核验。

## 硬公理状态机、真内核驱动与纯核 Lean 4 骨架

外层由薄 CLI 入口 [axiom_gate.py](scripts/axiom_gate.py) 与标准库内部包 `_axiom_lib/`（`contract`、`lean_gate`、`evidence`、`rules`、`case`、`replay` 及受控单文件真内核驱动 `KernelAudit.lean`）锁死单源 Schema、状态转移与净室复演验签；内层由 `lean/` 四份零 Mathlib 纯核 Lean 4 骨架锁死代数与逻辑核心定理：

| 组件路径 | 确定性职责 |
| --- | --- |
| [scripts/axiom_gate.py](scripts/axiom_gate.py) | 薄 CLI 入口与非符号链接安全装载器，调度 `_axiom_lib/` 全部子命令与统一结构化退出码 |
| [lean/LogicCore.lean](lean/LogicCore.lean) | 精化子类型定义域守卫、一.4 外延语义三分与回锁、一.5 量词与条件辖域、一.8 保编号互斥七分与并列三分、一.9 链截断与防消症/菱形反例及映射纤维不可分引理（44 条契约定理） |
| [lean/ConvexDirectSum.lean](lean/ConvexDirectSum.lean) | 参数化非退化有序交换环（附 `Int` 构造见证）、幂等直和分解与核方向保投影分量、两点加权二次偏差不等式、双极限矛盾及标量泛函双向反例 |
| [lean/GalileanBox.lean](lean/GalileanBox.lean) | 非退化有序交换环与正测度控制体守卫、横截交换与重合奇异界面合并对消、一维伽利略线性表示与质心系唯一性、平行轴恒等式及共动通量纯化（洛伦兹母体与热力学二节未形式化） |
| [lean/DissipationGeneric.lean](lean/DissipationGeneric.lean) | 非退化有序交换环、反对称零二次型、对称半正定有限差非负熵产及算子级双退化正交（含三维双活跃见证；Onsager-Casimir 宇称互易未形式化） |

### 双档单向短路拓扑与根层吸收态

状态机按 `--profile` 隔离通用第一层与科学计算扩展档；关口载荷受单源严格 Schema 约束（拒未知键、重复键、非标准数值、布尔冒充整数及字符串真值强转），推进前从前驱记录重建并核验 `stage_digest` 链与冲突历史哈希链，杜绝跳步：

**通用第一层档（`--profile core`，零物理与 CAE 字段，`non_formalized_zones` 仅开放第一层四项通用禁区，仅依赖 `LogicCore.lean` 44 条定理）**：

1. **`L0_WELLFORMED`**（一.1–一.3 良构与保守定义）：核验载体与命题分离、前置类别或接口守卫（`static_multisort`、`refined_subtype`、`base_sort_predicate`）及定义新颖性、非循环性与 $\exists!$ 唯一性。
2. **`L1_ROOT_CONSISTENCY`**（一.4 + 一.9 根层可满足与有限模块 DAG）：核验根前提可满足性、模块名唯一性、`depends_on` 引用完整、DAG 无环与不可满足单调传染（阻断受传染下游自标 `consistent` 及孤立 `inherited_failure`）、跨文件边界对账（`boundary_contracts`）、备选分支隔离与防消症伪相容。
3. **`L2_CONSTRAINT_ROLE`**（一.5–一.8 量词辖域、七分角色、并列律与比较基准）：核验欠封闭基准显式化、结构化 `quantifier_scopes`（拦全称超域、空论域全称、存在缺见证及条件剥离）、保编号七分、禁 `unclassified` 与越权升格、并列律、比较三要素及反伪折中。纯欠封闭转入 `HOLD_L2` 后开放 `declare_undetermined`。
4. **`L3_EMPIRICAL_EXIT`**（三.1–三.5 + 四.1–四.4 实证防循环与反身退出）：强制分离内部校核与外部独立实测，拦截构造/评估泄漏；冲击正向充分证书时核验三.4 `positive_inference_audit`，要求非空 `target_exogeneity_basis`（内生目标标 `reflexive_ecology`）并拒收 `ast_only` 定理。

**科学计算扩展档（`--profile cae`，默认档位，独立五关链内嵌第一层核心判据并叠加层 1.5、层 2M 与第二层；通用软件保守定义与模块 DAG 请用 `--profile core`）**：

1. **`S0_TYPING`**（偏算子定义域守卫与一.2 编码体制）：核验正质量与正测度下界等定义域守卫，按 `encoding_regime` 区分 `ILL_FORMED_ROOT` 与 `UNSAT_ROOT_CONFLICT`。
2. **`S1_ROOT_MEASURE`**（根层测度-微分化归）：核验收缩极限与正测度下界相容性、奇异界面测度乘积良构性与非线性平均不对易。
3. **`S2_SYMMETRY_JUMP`**（对称群与间断跳跃）：核验同阶惯性时空对称群一致性、散度弱解等价性与间断跳跃超定冲突（$m+1$ 个跳跃未知量下严格超定或显式代数不相容即锁死）。
4. **`S3_CLOSURE_CONSTRAINT`**（闭合基准与约束原型）：核验欠封闭基准、附加约束原型（`I`、`II`、`III`、`IV.1`、`IV.2`）与一.8 七分角色。默认拦截 `IV.1` 弯曲封闭冲突（仅显式 `iv1_mode: linear_projection_in_image` 即满足 $\Pi(\mathcal{M}) \subseteq \mathcal{M}$ 且具实证见证时放行），同时拦截偶宇称可逆项挂耗散不等式与凹熵共轭符号矛盾；纯欠封闭 `MISSING_CLOSURE_BASIS` 在 `HOLD_S3` 开放 `declare_undetermined`。
5. **`S4_LOCAL_SPECTRAL_VV`**（下位局部适定与校核确认）：仅 `S0`–`S3` 全通过后开放，核验零点、残差与误差三分、校核与确认分离、标定与确认集互斥、三.4 `positive_inference_audit`、`target_exogeneity_basis`、反身退出三支（拒收 `ast_only`）及代理/降阶模型离线总成本。

根层（`L0`/`L1` 或 `S0`–`S2`）、闭合与实证冲突分别锁入吸收态 **`HALT_ROOT_CONFLICT`**、**`HALT_CLOSURE_CONFLICT`** 与 **`HALT_VV_CONFLICT`**，单案受内核文件锁（`msvcrt.locking` / `fcntl.flock`）保护且文件漂移不解除锁定。三类吸收态的合法出边依一.4 同一律回锁，支持事务幂等续交，且派生子单永久继承不可变 `root_claim`、`immutable_conflict_history` 与 `effective_claim_chain`：
- `rebase_ontology`：更换构造本体立项，可选 `--emit-rebased-case` 生成子单（写入显式谱系事件，冲突派生子单原命题永久锁定 `ORIGINAL_UNSAT_DOWNGRADED_OR_REBASED`，后续 `advance` 仅更新 `effective_claim_status`）；
- `downgrade_claim`：显式声明剥离范围与新命题，可选 `--emit-downgraded-case` 生成降格子单（原命题同享永久锁定，报告与盲包按真实原始失败类型如实区分 `ILL_FORMED`、`VV_FAILED` 与 `UNSAT`）。

纯欠封闭挂起态（`HOLD_L2` / `HOLD_S3` 且仅有 `MISSING_CLOSURE_BASIS`）单独开放 `declare_undetermined` 出边。

### 双正交轴三档终态、双哈希精准失活与净室 `packet_replay`

状态机将**核验完备度轴**（`STRUCTURE_ONLY` vs `VERIFIED`）与**目标断言轴**（`NO_T_ASSERTION` vs `T_ASSERTED`）正交分离，对外通过终态分三档：

1. **`STRUCTURE_PASSED`**（`STRUCTURE_ONLY_UNVERIFIED`）：常规离线 `advance` 走完全关后的默认终态；绝不输出 `PASSED_ALL_GATES`，`report --require-verified` 硬返退出码 `2`。仅靠 `source_anchor` 或单装不支持 `clean_room` 的宿主时最高止步此档。
2. **`VERIFIED_NO_T`**（`VERIFIED_NO_T_ASSERTION`）：**缺乏充分证明或有限域穷举证书的通用外生工程案卷最高终态**。须经全单净室 `packet_replay` 逐关一致与盲推验签，无 `ast_only` 依赖、无离线自报探针，且具当轮实跑探针（`--allow-probe-exec`）或真内核编译验签，诚实不对目标 $T$ 下全称肯定断言。
3. **`VERIFIED_T_ASSERTED`**（有效命题 `effective_claim_status` 为 `PASSED_ALL_GATES`，冲突派生子单 `original_claim_status` 永久锁为 `ORIGINAL_UNSAT_DOWNGRADED_OR_REBASED`）：全核验闭环叠加外生目标，报告逐条披露显式桥接前提集 $B$。充分证书须承载两类载体之一：其一为 **`exhaustive_domain`**，实跑探针输出 `verified_domain` 逐元素覆盖去重后的 `domain_spec_file` 与 `claimed_domain`，再经净室盲推 `claimed_domain_covers_effective_claim` 锁死。其二为 **`artifact_bound_lean`**，要求经真内核编译且以 `artifact_files` 哈希绑定被审工件的项目专属 Lean 定理，禁挂内置元定理或跨槽借证。

**状态标签防伪红线**：严禁脱离 `axiom_gate.py verify-replay` 整单升格回执在纯文本报告中口头颁发 `VERIFIED_NO_T`、`VERIFIED_T_ASSERTED` 或 `PASSED_ALL_GATES` 等机器终态标签。单关 `REPLAY_VERIFIED` 不等于整单升格，离线 `STRUCTURE_PASSED` 亦须由状态机实跑产出；纸面审查只如实陈述已核查项、包摘要与待验项。

**双哈希精准失活**：锚定文件同时计算 `raw_sha256` 与 `\r\n -> \n` 归一化 `normalized_sha256`（带 shebang、含 UTF-8 BOM、脚本、配置、`.olean` 及 `probe_exec` 目标按 `raw_sha256` 判失活，普通文本按 `normalized_sha256` 比对）。各命令现场重算哈希与前驱摘要链，第 $k$ 关漂移精准置 $k$ 及下游（含 `replay_certificate`）为 `STALE_INVALIDATED`；仅第 $N+1$ 关因升级失活则回落 `STRUCTURE_PASSED`。

**轻量 `packet_replay` 协议（复用 `cae_harness.py --clean-room`）**：
- `export-packet` 输出纯净包（`manifest.json` + `blobs/<sha256>`），按单源 Schema 机械剥离自评结论与载荷 diff，输出分支无关的固定盲审模板、受跟踪文件树哈希（排除案卷自身）、基线机械 diff 与 `effective_claim_chain`。
- 终审升格须具备支持 `--clean-room` 的兼容后端（`codex`、`claude` 或 `dsh`；单装 Antigravity 不支持）。先经 `cae_harness.py plan --save-ticket` 生成绑定 `packet_sha256` 的票据并获批，再对包目录运行 `cae_harness.py task --clean-room --target <packet_dir> --kind review --ticket <ID>`（亦支持 `--stage` 单关导包）。
- `verify-replay` 整单升格强制传 `--harness-plan-dir` 与 `--generator-session-id`，核验包哈希、文件树、代码版本、净室零改动回执与无 `timeout_salvage`，并与精确绑定 `packet_sha256`、目录及主会话 `session_id` 的 `APPROVED` 票据及机械对账账本交叉验签（现场 `--run-lean` 同步锁存 `case_head_digest`）。
- 复演强制逐关三值判决（`consistent`、`inconsistent`、`insufficient_context`）与关键剥离字段盲推比对（`blind_assertions`）。历次尝试写入哈希链 `replay_attempts`；已升格案卷复演遇 `inconsistent` 或现场探针失败均原子撤销旧证书。工具不自动执行包内命令，含实跑探针须传 `--allow-probe-exec`。

### 客观见证与真内核 Lean 4 反空真门禁

关口与关键判定项必须绑定三类客观见证：
- `source_anchor`：非符号链接路径、整数行号、原文及双哈希与切片哈希，单靠它最高止步 `STRUCTURE_PASSED`。
- `probe_exec`：`execute: true` 须传 `--allow-probe-exec`；`execute: false` 须含匹配显式退出码标记，且最高封顶 `STRUCTURE_PASSED`。
- `lean_theorem`：精确模块与 `thmInfo` 定理，真内核拦截 `defnInfo` 报 `NOT_A_KERNEL_THEOREM`。未运行 `--run-lean` 标 `ast_only`，不可作外部执行器锚点或升格。

Lean 4 反空真门禁实行**静态预检硬短路 + 真内核审计**双层防线：
1. **词法与静态预检**：剥离注释、原始字符串与字符字面量并保留插值字符串内嵌代码。拦截公理与不安全原语（`sorry`、`sorryAx`、`admit`、`axiom`、`unsafe`、`partial`、`opaque`、`implemented_by`、`extern`、`csimp`、`initialize`、`builtin_initialize`）。同步禁绝元编程与编译器逃逸指令（`run_cmd`、`run_meta`、`skipKernelTC`、`native_decide`、`ofReduceBool`、`trustCompiler`、`macro`、`macro_rules`、`elab`、`elab_rules`、`syntax`、`variable`、`include`、`#eval`、`#reduce`）。
2. **白名单、模块身份与硬短路**：词法级 `set_option` 独占行仅放行 `set_option autoImplicit false`，禁阴影核心保留名与零前提构造性 `Nonempty` 缺失。三层统一校验本地模块身份，拒收符号链接（含悬空软链接）、标准库与禁用包保留名（`Init`、`Lean`、`Lake` 及外部依赖名，报 `FORBIDDEN_LOCAL_MODULE_NAME`）及含点号或非法扁平文件名（`INVALID_LOCAL_MODULE_NAME`）；导入白名单统一限定为 `Init` 及本轮合法同目录模块，按依赖拓扑排序并以强连通分量精准拦截循环导入（`CYCLIC_LEAN_IMPORT`），静态失败即硬短路。
3. **真内核编译与重放（`--run-lean`）**：内置目录锁黄金版本前缀 Lean `4.36.x`（失配报 `GOLDEN_BASELINE_VERSION_MISMATCH`）并锁验 `KernelAudit.lean` SHA-256。驱动在洁净临时目录与隔离 `LEAN_PATH` 中用 `Parser.parseHeader` 校验导入白名单，按拓扑序编译 `.olean` 并双哈希绑定，禁初始化器执行 `Kernel.Environment.replay`，非零退出码一律 fail-closed。
4. **全常量公理与签名验签**：全常量拦截 `axiomInfo`、`opaqueInfo`、`isUnsafe`、`implemented_by`、`extern`、`csimp`、`initFn`，要求 `collectAxioms` 闭包属于 `{propext, Classical.choice, Quot.sound}`。同步核验 `_root_.Nonempty`、`LogicCore.ObjectiveRole` 七构造子及 44 条契约定理黄金签名；自定义目录非 `4.36.x` 时诚实标注跳过告警。

## 命令示例

将 `AXIOM_GATE` 指向本机已安装脚本（上游维护指向 `template/user-guard/skills/cae-axioms/scripts/axiom_gate.py`）：

```powershell
# 1. 核验纯核 Lean 4 骨架（默认锁 Lean 4.36.x；Windows 调 WSL2 加 --wsl-lean）
python -B -X utf8 "$AXIOM_GATE" check-lean --profile core --run-lean
python -B -X utf8 "$AXIOM_GATE" check-lean --profile cae --run-lean

# 2. 初始化与逐关推进（离线至 STRUCTURE_PASSED；实时探针加 --allow-probe-exec）
python -B -X utf8 "$AXIOM_GATE" init --profile core --case "<审查单.json>" --project-root "<项目根目录>" --subject "<待审模块>"
python -B -X utf8 "$AXIOM_GATE" advance --case "<审查单.json>" --stage L0_WELLFORMED --payload "<关口见证.json>"

# 3. 根冲突锁定后执行合法出边（派生子单继承不可变冲突历史与有效命题链）
python -B -X utf8 "$AXIOM_GATE" resolve --case "<审查单.json>" --action downgrade_claim --new-claim "<新命题>" --stripped-claims "<剥离项>" --emit-downgraded-case "<降格子单.json>" --rationale "<依据>"

# 4. 导出盲包、经 cae_harness --clean-room（需兼容后端与绑定 packet_sha256 的 APPROVED 票据）复演后验签升格
python -B -X utf8 "$AXIOM_GATE" export-packet --case "<审查单.json>" --output-dir "<复演包目录>"
python -B -X utf8 "$AXIOM_GATE" verify-replay --case "<审查单.json>" --packet "<复演包目录>" --receipt "<净室回执.json>" --harness-plan-dir "<状态目录>" --generator-session-id "<主会话ID>" --allow-probe-exec

# 5. 生成审计报告（--require-verified 仅放行未失活 VERIFIED_*）或登记脱敏反哺建议
python -B -X utf8 "$AXIOM_GATE" report --case "<审查单.json>" --output-md "<审计报告.md>" --require-verified
python -B -X utf8 "$AXIOM_GATE" feedback --case "<审查单.json>" --target-layer 2M --violated-axiom "2M.三.1" --summary "<脱敏抽象形式>" --rationale "<实战依据>"
```

## 审查前 Step 0、输出前六问自检与反哺准入闭环

1. **审查前 Step 0（前提核验、三.5 沉没成本剥离与简约性边界）**：点名审查先核验当前生效决议、前提版本摘要、适用域与被取代旧前提，将新旧方案拆为共享根加各自增量。严禁把旧支增量并入前提制造跨支伪矛盾否决新支；准许否决新支的条件是新支自身前提（共享根与新增量）推出矛盾，矛盾核完全落于共享根时新旧两支同时失效。显式落实第一层 `三.5`，既往不可回收工时不增加论证权重，旧证据仅按实际效力保留，未来迁移与复验成本另计。理性美感与简约性仅用于提出候选构造，并在固定语言、覆盖域、目标与误差预算下优先比较原语、自由参数、例外表与翻译开销更少的方案；声称最小须提供候选穷举或下界，不作跳过验算的自动真值门槛。
2. **输出前六问与 Q4/Q5 对偶自检**：落笔前逐项核对六个问题。其一，是否用权威代理替代直接拆解。其二，是否混淆逻辑状态与载体错误。其三，是否跳过显式前提注入塞入未声明指令。其四，是否违反一.8 将无演绎裁决效力的附加约束升格为公理标准或对并列约束虚构先后层级。其五，是否违反一.6 在逻辑状态已确立时作无前提支撑的定性软化或对称让步。其六，是否违反一.9 被下层派生症状吸引而漏检上层根冲突或将消症误判为根相容。涉及并列分级或统一化主张时，按相关命题补充 Q4/Q5 对偶自检（不搞每题仪式）：判伪等级须具外生目标依据；否定统一命题前须检验具体构造能否在非空旧域上以固定映射与公共参数恢复旧结果（极限恢复须声明收敛意义与误差，逐点事后调参不作统一推导）并排查反例，未找到构造只记待证，已有共享根矛盾即截断。
3. **三类高频架构与交付投影核查**（由第一层 `一.5`、`一.6`、`四.4` 与第二层 `2B·T1` 派生，按需并入 `--profile core`）：
   - 多主体对称置换检验：凡宣称多端或多角色对等者，排查默认回落、首位置特权与路径偏置，`init --caller` 与 `replay_certificate.replayer_client` 如实留痕。
   - 外部发布与公共锚点闭环：`init_baseline` 记录本地 `head_tags` 与 `latest_tag`，`report --require-verified` 放行 `VERIFIED_NO_T` 附非正向提醒；宣称外部标签、Release、DOI 与网页同步须具独立外部见证。
   - 图表与 SVG 载体投影保真：同步核查方向语义、对称覆盖与几何渲染可读性。
4. **脱敏反哺准入与分级修订**：实战发现新边界或反例通过 `axiom_gate.py feedback` 留档（强制脱敏禁宿主机路径、私网 IP、评估集名称泄漏与层 1 物理词倒灌，硬编码反例仅具否决效力 `reference_only: true`）。回配置仓库后，封板基线（第一层、层 1.5、第二层）仅在存在严格逻辑/数学反例（层 1 须附 `--logic-counterexample`）或一手原文核对错误时审慎原地修订；演进层（层 2M）与状态机按 R0 原地更新并补齐 Lean 见证与离线回归测试。
