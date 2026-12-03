---
name: cae-axioms
description: >
  面向外生目标工程、科学计算与理论建模的按需公理审查技能（分层软公理分册 + Python 硬公理状态机 + 零依赖纯核 Lean 4 真内核校验与净室复演协议）。
  仅在用户明确点名调用时按单向公理依赖序位加载执行审查，并支持经脱敏准入守卫反哺改进状态机与演进层。
---

# 公理审查技能与硬公理状态机（cae-axioms）

本技能提供正交配对的**分层公理法典**、**零依赖 Python 3.11+ 硬公理状态机**与**纯核 Lean 4 真内核校验驱动**。日常常规编码不触发、零常驻钩子，**仅在用户明确点名调用时按需启用**。

- **按任务选择档位（`--profile`）**：
  - 通用逻辑与工程审查（`--profile core`）：依赖第一层零学科特例底座（按需辅以 `2B` 书面评议与 `2C` 反身生态），适用于外生目标（成立条件不依赖于主体信念）的系统配置、架构与论证审查；内生目标案卷可在 `core` 档完成结构核验与 `VERIFIED_NO_T`（不对目标 $T$ 下全称肯定），严禁正向 $T$ 断言。
  - 科学计算与力学建模扩展档（`--profile cae`，默认）：在第一层判据上单向叠加层 1.5、层 2M（连续介质与热力学按需挂载）与第二层 `2A`。

## 单向公理依赖序位与按需分册

全套公理遵循 **`frozen (1, 1.5) → evolving (2M, 2)` 条款级单向无环图（DAG）**，严禁下层特例或经验假说上移混入冻结基线：

- **依赖边**：`第一层（零.1、零.3、一节、依五.1 接口） -> 层 1.5`；`第一层（零.1、零.2 P2、零.3、一节、五.3） + 层 1.5（一至二节） + 2A·D1–D2 -> 层 2M`（`D1–D3` 不依赖 `2M`）；`第一层 + 层 1.5 + 2A·D1–D3（连续介质方向按需挂 2M） -> 2A 规范`；`第一层 + 2B·T1 -> 2B`、`第一层 + 2C·R1–R3 -> 2C`。

| 序位 | 文件路径 | 状态与职责边界 |
| --- | --- | --- |
| 第一层 | [layer1-logic-epistemology.md](references/layer1-logic-epistemology.md) | `frozen`：多类经典逻辑底座（一.1–一.9）与命名假设模式（P1–P5）下的形式推论有效性，仅承接严格逻辑反例原地修订 |
| 层 1.5 | [layer1_5-math-computation.md](references/layer1_5-math-computation.md) | `frozen`：仅承接第一层零.1、零.3、一节与依五.1 接口引入的逻辑规则，含测度-微分化归（二.A）、几何凸结构（二.B）与有限计算四原型，零物理前提 |
| 层 2M | [layer2m-rational-mechanics.md](references/layer2m-rational-mechanics.md) | `evolving`：承接层 1、层 1.5（一至二节）与 `2A·D1–D2`，含正测度收支、惯性对称群、凹熵势与算子级耗散正交，零离散前提 |
| 第二层 | [layer2-domain-audit.md](references/layer2-domain-audit.md) | `evolving`：`2A` 经验物理（`D1–D3` 前置，连续介质按需挂 `2M`）、`2B` 书面评议、`2C` 反身生态与代理生成系统审查 |
| 文献溯源 | [layer-citations.md](references/layer-citations.md) | 元层非前提索引：汇总国际经典教材与奠基文献（仅作术语锚定，不作权威前提），明示外部仓库零内嵌边界 |

- **第三层外部途径**：课题领域冲突树、数值反例程序、私有台账与外部长证明工具仅按用户路径只读挂载，绝不并入本仓或回写公理层。
- **不强行形式化禁区**：连续实分析与分布论前沿定理（弯曲曲面分布乘积、非光滑切换面正则性、Sobolev 细节、Kolmogorov 渐近界）及自然语言提取、传感器误差与外部反身博弈，由 `non_formalized_zones` 与外部证据槽管理；未编入骨架的基础命题按标准数学定理或外部证明助手核验。

## 硬公理状态机、真内核驱动与纯核 Lean 4 骨架

外层由薄 CLI [axiom_gate.py](scripts/axiom_gate.py) 与标准库包 `_axiom_lib/`（`contract`、`lean_gate`、`evidence`、`rules`、`case`、`replay`、共享原语 `uguard_core` 与驱动 `KernelAudit.lean`）锁死 Schema、状态转移与净室验签。内层 `lean/` 四份零 Mathlib 纯核骨架均关闭 `autoImplicit`，涵盖 139 条公开定理、44 项定义体与 17 项结构或归纳类型并全部纳入黄金哈希锁。主要组件分工如下：

| 组件路径 | 确定性职责与机证边界 |
| --- | --- |
| [scripts/axiom_gate.py](scripts/axiom_gate.py) | 薄 CLI 入口与祖先链无链接安全装载器（`spec_from_file_location` + `uguard_core`），统一调度子命令与退出码 |
| [lean/LogicCore.lean](lean/LogicCore.lean) | 外延语义定义域守卫、一.4 三分与回锁、一.5 量词辖域、一.8 互斥七分与并列三分、一.9 链截断反例及混合纤维不可分引理（44 条；语法证明论与三/四节主体由状态机承担） |
| [lean/ConvexDirectSum.lean](lean/ConvexDirectSum.lean) | 非退化有序交换环（`Int` 见证）、幂等直和分解与核方向缩放保投影、两点二次偏差、双极限矛盾及标量泛函严格递减双向与联立反例（35 条） |
| [lean/GalileanBox.lean](lean/GalileanBox.lean) | 有序交换环与正测度守卫、横截/重合界面代数对消、一维伽利略表示与质心唯一性（含 $M=1$ 逆元见证）、两块平行轴及共动通量纯化（37 条；高维、洛伦兹与热力学二节未形式化） |
| [lean/DissipationGeneric.lean](lean/DissipationGeneric.lean) | 有序交换环、反对称零二次型、无分母对称部二次型恒等式、有限差非负熵产及逐态算子级双退化配对（23 条，含三维双活跃见证；Jacobi、非二次势与 Onsager-Casimir 未形式化） |

### 双档单向短路拓扑与根层吸收态

关口载荷受单源 Schema 约束（拒绝未知键、重复键、重复约束名、非标准数值，以及布尔值充当整数或字符串隐式转布尔），推进前复验 `stage_digest` 链、冲突历史链与 `replay_attempts` 哈希链：

**通用第一层档（`--profile core`，零物理与 CAE 字段，仅依赖 `LogicCore.lean` 44 条定理）**：

1. **`L0_WELLFORMED`**（一.1–一.3）：核验载体与命题分离、前置类别或接口守卫（`static_multisort`、`refined_subtype`、`base_sort_predicate`）及显式定义新颖性、非循环性与 $\exists!$ 唯一性。
2. **`L1_ROOT_CONSISTENCY`**（一.4 + 一.9）：核验根前提可满足性、模块名唯一、`depends_on` 完整、DAG 无环与不可满足单调传递（阻断下游自标 `consistent` 及孤立 `inherited_failure`）、跨文件 `boundary_contracts`、备选分支隔离与防局部症状掩盖。
3. **`L2_CONSTRAINT_ROLE`**（一.5–一.8）：核验闭合基准、结构化 `quantifier_scopes`（拦全称超域、空论域全称、存在缺见证及条件剥离）、互斥七分、禁重复约束名与 `unclassified` 越权升格、并列律、比较三要素及反伪折中。纯闭合依据缺失入 `HOLD_L2`，经上游新鲜度核验后开放 `declare_undetermined`。
4. **`L3_EMPIRICAL_EXIT`**（三.1–三.5 + 四.1–四.4）：分离内部校核与外部实测，拦截构造或评估泄漏。申请正向充分证书时核验 `positive_inference_audit`、`target_exogeneity_basis`（内生标 `reflexive_ecology`）及实际状态入域放行，未入域或未放行直接判 `VV_FAILED` 并拒收 `ast_only`。不涉运行期代理的纯书面评议可显式声明 `non_reflexive_textual`（封顶 `VERIFIED_NO_T`）。

**科学计算扩展档（`--profile cae`，默认，五关链内嵌第一层核心判据并叠加层 1.5、层 2M 与 `2A`）**：

1. **`S0_TYPING`**（一.2 编码体制）：核验正质量与正测度下界守卫，按 `encoding_regime` 区分 `ILL_FORMED_ROOT` 与 `UNSAT_ROOT_CONFLICT`。
2. **`S1_ROOT_MEASURE`**（测度-微分化归）：核验收缩极限与正测度下界相容性、奇异界面测度乘积良构性与非线性平均不对易。
3. **`S2_SYMMETRY_JUMP`**（对称群与间断跳跃）：核验同阶惯性时空对称群一致、散度弱解等价与间断跳跃代数不相容（仅已证代数不相容时锁定）。
4. **`S3_CLOSURE_CONSTRAINT`**（闭合基准与四原型）：核验闭合基准、原型 `I`–`IV.2`、重复约束名拒收与一.8 七分。默认拦截 `IV.1` 弯曲封闭冲突（仅 `iv1_mode: linear_projection_in_image` 即 $\Pi(\mathcal{M}) \subseteq \mathcal{M}$ 且具见证放行）。同步核查时间反演宇称：禁止可逆项（`time_reversal_reversible`）误挂耗散不等式，核验耗散项（`time_reversal_dissipative`）符号及凹熵共轭算子方向（`operator_sign_consistent: false` 独立生效）。纯闭合依据缺失入 `HOLD_S3` 开放 `declare_undetermined`。
5. **`S4_LOCAL_SPECTRAL_VV`**（局部适定与校核确认）：仅 `S0`–`S3` 全过开放，核验零点、残差与误差三分、校核确认分离、标定与确认集互斥、`positive_inference_audit`、`target_exogeneity_basis`、反身退出三支（未入域或未放行判 `VV_FAILED`，拒 `ast_only`）及代理或降阶模型总成本。

根层（`L0`/`L1` 或 `S0`–`S2`）、闭合与实证冲突锁入吸收态 **`HALT_ROOT_CONFLICT`**、**`HALT_CLOSURE_CONFLICT`** 与 **`HALT_VV_CONFLICT`**（吸收性作用于原命题状态，派生子单可另行推进；受 `uguard_core` 跨平台文件锁保护，漂移不解锁）。合法出边依一.4 原结论锁定原则并支持事务幂等续交，派生子单永久继承 `root_claim`、`immutable_conflict_history` 与 `effective_claim_chain`：
- `rebase_ontology`：更换构造本体立项，可选 `--emit-rebased-case` 生成子单（原命题永久锁为 `ORIGINAL_UNSAT_DOWNGRADED_OR_REBASED`，后续 `advance` 仅更新 `effective_claim_status`）；
- `downgrade_claim`：显式声明剥离范围与新命题，可选 `--emit-downgraded-case` 生成子单（报告与复演包如实区分 `ILL_FORMED`、`VV_FAILED` 与 `UNSAT`）；
- 纯闭合依据缺失挂起态（`HOLD_L2`/`HOLD_S3` 仅含 `MISSING_CLOSURE_BASIS`）经上游新鲜度核验后开放 `declare_undetermined`。

### 双正交轴三档终态、双哈希精准失效与净室 `packet_replay`

状态机将**核验完备度轴**（`STRUCTURE_ONLY` vs `VERIFIED`）与**目标断言轴**（`NO_T_ASSERTION` vs `T_ASSERTED`）正交分离；两轴组合中 `STRUCTURE_ONLY` 与 `T_ASSERTED` 互斥禁配，对外仅开放以下三档合法终态：

1. **`STRUCTURE_PASSED`**（`STRUCTURE_ONLY_UNVERIFIED`）：常规离线 `advance` 默认终态；绝不输出 `PASSED_ALL_GATES`，`report --require-verified` 返退出码 `2`。仅靠 `source_anchor` 或单装不支持 `clean_room` 时止步此档。
2. **`VERIFIED_NO_T`**（`VERIFIED_NO_T_ASSERTION`）：缺乏充分证明或有限域穷举证书的通用外生案卷（及非反身纯文本或内生目标案卷）最高终态。须经全单净室 `packet_replay` 逐关一致与盲推验签，无 `ast_only`、无离线自报探针，具当轮实跑探针（`--allow-probe-exec`）或真内核验签，不对目标 $T$ 下全称肯定。
3. **`VERIFIED_T_ASSERTED`**（有效命题 `effective_claim_status` 为 `PASSED_ALL_GATES`，冲突派生子单 `original_claim_status` 永久锁为 `ORIGINAL_UNSAT_DOWNGRADED_OR_REBASED`）：全核验闭环叠加外生目标，报告逐条披露显式桥接前提集 $B$。充分证书须由 `acceptance_witnesses` 本体承载以下两类之一：
   - **`exhaustive_domain`**：实跑探针输出 `verified_domain` 逐元素覆盖去重后的 `domain_spec_file` 与 `claimed_domain`，再经净室盲推 `claimed_domain_covers_effective_claim` 核验。
   - **`artifact_bound_lean`**：`acceptance_witnesses` 全部为经真内核编译且以 `artifact_files` 哈希绑定工件的项目专属 Lean 定理，禁混入内置元定理或跨槽复用他处见证。

**状态标签防伪规范（全仓唯一归属）**：严禁脱离 `axiom_gate.py verify-replay` 整单升格回执，在纯文本报告中直接标注 `VERIFIED_NO_T`、`VERIFIED_T_ASSERTED` 或 `PASSED_ALL_GATES`。单关 `REPLAY_VERIFIED` 不构成整单升格，离线 `STRUCTURE_PASSED` 亦须由状态机实跑产出；纸面审查只如实陈述已核查项、包摘要与待验项。

**双哈希精准失效**：锚定文件计算 `raw_sha256` 与 `\r\n -> \n` 归一化 `normalized_sha256`（带 shebang、UTF-8 BOM、脚本、配置、`.olean` 及 `probe_exec` 目标按 `raw_sha256` 判失效，普通文本按 `normalized_sha256` 比对）。各命令现场重算哈希与前驱链，第 $k$ 关漂移精准置 $k$ 及下游（含 `replay_certificate`）为 `STALE_INVALIDATED`；仅第 $N+1$ 关失效则回落 `STRUCTURE_PASSED`。

**轻量 `packet_replay` 协议（复用 `cae_harness.py --clean-room`）**：
- `export-packet` 输出纯净复演包（`manifest.json` + `blobs/<sha256>`，支持 `--stage` 单关导包），剥离自评结论与载荷 diff，输出固定盲审模板、受跟踪文件树哈希、基线 diff 与 `effective_claim_chain`；`--include-path` 严禁夹带审查单本体、锁文件或含自评字段的 JSON。
- 终审升格须具备支持 `--clean-room` 的后端（`codex`、`claude` 或 `dsh`；单装 Antigravity 不支持）。先经 `cae_harness.py plan --clean-room --target "<复演包目录>" --workflow-goal "净室复演 packet_sha256=<64位包哈希>" --save-ticket --session-id "<主会话ID>"` 建票并经 `plan --approve-ticket` 获批。随后运行 `cae_harness.py task --clean-room --target "<复演包目录>" --kind review --ticket "<票据ID>" --task "<盲审指令>" --output "<净室回执.json>"`。
- `verify-replay` 强制传 `--harness-plan-dir` 与 `--generator-session-id` 并严拒空或占位 `session_id` 票据。脚本交叉核验包哈希、文件树、代码版本、净室零改动、无 `timeout_salvage`、`APPROVED` 票据与强绑定包路径或 `packet_sha256` 的成功对账表。同步锚定 `case_head_digest` 与最新 `replay_attempts` 链头，并要求现场重跑探针（`--allow-probe-exec`）或 `--run-lean`。
- 复演强制逐关三值判决（`consistent`/`inconsistent`/`insufficient_context`）与 `blind_assertions` 比对。历次尝试记入哈希链 `replay_attempts` 并由 `advance`/`report` 复验防清空截断；全单复演遇 `inconsistent` 或探针失败原子撤销旧证（已持全单有效证书时拒绝未经升级的单关复演降级覆盖）。工具绝不自动执行包内命令。

### 客观见证与真内核 Lean 4 反空真门禁

关口与关键判定项须绑定客观见证：
- `source_anchor`：非符号链接路径、整数行号、原文与双哈希或切片哈希，单靠它最高止步 `STRUCTURE_PASSED`。
- `probe_exec`：`execute: true` 须传 `--allow-probe-exec`（`verify-replay` 升格即便先前已 `live_verified: true` 仍须重跑）；`execute: false` 须含显式退出码标记且最高封顶 `STRUCTURE_PASSED`。
- `lean_theorem`：精确模块与 `thmInfo` 定理（存相对路径以兼容 Windows 与 WSL2 `--project-root` 重定位），真内核拦截 `defnInfo` 报 `NOT_A_KERNEL_THEOREM`；未运行 `--run-lean` 标 `ast_only`。

Lean 4 门禁实行**静态预检硬短路 + 真内核 fail-closed 审计**双层防线：
1. **词法与静态预检**：剥离注释、原始字符串与字符字面量并保留插值内嵌代码。拦截公理与不安全原语（`sorry`、`sorryAx`、`admit`、`axiom`、`unsafe`、`partial`、`opaque`、`implemented_by`、`extern`、`extern_spec`、`csimp`、`initialize`、`builtin_initialize`）。同步禁绝属性与元编程逃逸（`@[init]`、`@[builtin_init]`、`@[command_elab]`、`run_cmd`、`run_meta`、`skipKernelTC`、`native_decide`、`ofReduceBool`、`trustCompiler`、`macro`、`macro_rules`、`elab`、`elab_rules`、`syntax`、`variable`、`include`、`#eval`、`#reduce`、`#exit`）。
2. **白名单与模块身份**：独占行 `set_option` 仅放行 `set_option autoImplicit false`（且必须位于首个正式声明之前，内置骨架强制声明），识别 `protected` 与 `@[...]` 前缀，禁阴影保留名与 `Nonempty` 缺失。静态预检、原生与 WSL2 真内核三层均拒收符号链接、保留名（`Init`、`Lean`、`Lake` 及禁用包报 `FORBIDDEN_LOCAL_MODULE_NAME`）与非法扁平文件名（`INVALID_LOCAL_MODULE_NAME`）；导入限定 `Init` 与合法同目录模块，以拓扑排序与强连通分量拦截循环导入（`CYCLIC_LEAN_IMPORT`），静态失败硬短路。
3. **真内核编译与重放（`--run-lean`）**：内置目录锁 Lean `4.36.x`（失配报 `GOLDEN_BASELINE_VERSION_MISMATCH`），锁验 `KernelAudit.lean` SHA-256 并将已验签源码直接写入本次私有临时目录（消除验签与读取竞态）。驱动在洁净临时目录与隔离 `LEAN_PATH` 中经 `Parser.parseHeader` 核对源码头与 `.olean` 导入一致，拓扑编译 `.olean` 并双哈希绑定，在禁用初始化器的环境中执行 `Kernel.Environment.replay`。驱动自身将禁用常量、公理越界、带索引归纳类型、空批次与字面空真纳入 fail-closed 状态与非零退出码（与 AST 门禁分报）。
4. **全常量公理与全量签名验签**：全常量拦截 `axiomInfo`、`opaqueInfo`、`isUnsafe`、`implemented_by`、`extern`、`csimp`、`initFn`、带索引归纳类型及公开或私有无见证归纳类型，`collectAxioms` 闭包严限 `{propext, Classical.choice, Quot.sound}`。同步核验 `_root_.Nonempty`、`LogicCore.ObjectiveRole` 七构造子，以及四份内置骨架全部 139 条公开定理、44 项定义体与 17 项结构或归纳类型的黄金哈希锁；自定义目录非 `4.36.x` 时标注跳过告警。

## 命令示例

将 `AXIOM_GATE` 指向本机已安装脚本（上游维护指向 `template/user-guard/skills/cae-axioms/scripts/axiom_gate.py`）：

```powershell
# 1. 核验纯核 Lean 4 骨架（默认锁 Lean 4.36.x；Windows 下经 WSL2 校验须同时传 --run-lean --wsl-lean）
python -B -X utf8 "$AXIOM_GATE" check-lean --profile core --run-lean
python -B -X utf8 "$AXIOM_GATE" check-lean --profile cae --run-lean

# 2. 初始化与逐关推进（离线至 STRUCTURE_PASSED；实时探针加 --allow-probe-exec）
python -B -X utf8 "$AXIOM_GATE" init --profile core --case "<审查单.json>" --project-root "<项目根目录>" --subject "<待审模块>"
python -B -X utf8 "$AXIOM_GATE" advance --case "<审查单.json>" --stage L0_WELLFORMED --payload "<关口见证.json>"

# 3. 根冲突锁定后执行合法出边（派生子单继承不可变冲突历史与有效命题链）
python -B -X utf8 "$AXIOM_GATE" resolve --case "<审查单.json>" --action downgrade_claim --new-claim "<新命题>" --stripped-claims "<剥离项>" --emit-downgraded-case "<降格子单.json>" --rationale "<依据>"

# 4. 导出复演包、立票获批后运行净室复演并升格（将 CAE_HARNESS 指向本机 cae_harness.py）
python -B -X utf8 "$AXIOM_GATE" export-packet --case "<审查单.json>" --output-dir "<复演包目录>"
python -B -X utf8 "$CAE_HARNESS" plan --clean-room --target "<复演包目录>" --workflow-goal "净室复演 packet_sha256=<64位包哈希>" --save-ticket --session-id "<主会话ID>"
python -B -X utf8 "$CAE_HARNESS" plan --approve-ticket "<票据ID>"
python -B -X utf8 "$CAE_HARNESS" task --clean-room --target "<复演包目录>" --kind review --ticket "<票据ID>" --task "<盲审指令>" --output "<净室回执.json>"
python -B -X utf8 "$AXIOM_GATE" verify-replay --case "<审查单.json>" --packet "<复演包目录>" --receipt "<净室回执.json>" --harness-plan-dir "<状态目录>" --generator-session-id "<主会话ID>" --allow-probe-exec

# 5. 生成审计报告（--require-verified 仅放行未失效 VERIFIED_*）或登记脱敏反哺建议
python -B -X utf8 "$AXIOM_GATE" report --case "<审查单.json>" --output-md "<审计报告.md>" --require-verified
python -B -X utf8 "$AXIOM_GATE" feedback --case "<审查单.json>" --target-layer 2M --violated-axiom "2M.三.1" --summary "<脱敏抽象形式>" --rationale "<实战依据>"
```

## 审查前 Step 0、输出前六问自检与反哺准入流程

1. **审查前 Step 0（生效前提核验、沉没成本剥离与简约性边界）**：
   - 先核验生效决议、前提版本摘要、适用域与被取代旧前提，将新旧方案拆为共享根加各自增量。严禁把旧支增量并入前提制造跨支伪矛盾来否决新支；以新支内部不相容为由准许否决新支的条件是新支自身前提（共享根与新增量）推出矛盾（相容新支仍可由外部反例否决），矛盾核完全落于共享根时新旧两支同时失效。
   - 依第一层 `一.6` 发生学独立性原则，既往不可回收工时不增加论证权重，旧证据仅按实际效力保留，未来迁移与复验成本另计。
   - 依 `2A·D3`，理性美感与简约性仅用于提出候选构造，在固定语言、覆盖域、目标、误差预算与同等证据强度下优先比较原语、自由参数、例外表与翻译开销更少的方案；声称最小须提供候选穷举或下界，不作跳过验算的自动真值门槛。
2. **输出前六问与并列/统一对偶自检**：
   - 落笔前逐项核对六问：其一，是否用权威代理替代直接拆解。其二，是否混淆逻辑状态与载体错误。其三，是否跳过显式前提注入未声明指令。其四，是否违反一.8 将无演绎裁决效力的附加约束升格为公理标准或对并列约束虚构先后层级。其五，是否违反一.6 在逻辑状态已确立时作无前提支撑的定性软化或对称让步。其六，是否违反一.9 被下层派生症状吸引而漏检上层根冲突或将局部症状消除误判为根相容。
   - 命题涉及并列分级或统一化主张时触发对偶自检：判伪等级须具外生目标依据；否定统一命题前须检验具体构造能否在非空旧域上以固定映射与公共参数恢复旧结果（极限恢复须声明收敛意义与误差，逐点事后调参不作统一推导）并排查反例，未找到构造只记待证，已有共享根矛盾即截断。
3. **三类高频架构与交付投影核查**（由第一层 `一.5`、`一.6`、`四.4` 与第二层 `2B·T1` 派生，按需并入 `--profile core`）：
   - 多主体对称置换检验：凡宣称多端或多角色对等者，排查默认回落、首位置特权与路径偏置，`init --caller` 与 `replay_certificate.replayer_client` 如实留痕。
   - 外部发布与公共锚点核查：`init_baseline` 记录本地 `head_tags` 与 `latest_tag`，`report --require-verified` 放行 `VERIFIED_NO_T` 时附非正向目标断言提醒；宣称外部标签、Release、DOI 与网页同步须具独立外部见证。
   - 图表与 SVG 载体投影保真：同步核查方向语义、对称覆盖与几何渲染可读性。
4. **脱敏反哺准入与分级修订**：实战发现新边界或反例通过 `axiom_gate.py feedback` 留档（强制脱敏禁宿主机路径、私网或链路本地 IP 与评估集泄漏；对冻结基线 `1` 与 `1.5` 均强制拦截物理词上移混入并要求提供非占位 `--logic-counterexample`，硬编码反例仅具否决效力 `reference_only: true`）。返回上游配置仓库后，冻结基线（第一层、层 1.5）仅在存在严格逻辑或数学反例及一手原文核对错误时审慎原地修订；演进层（层 2M、第二层）与状态机按全局规则原地更新并补齐 Lean 见证与离线回归测试。
