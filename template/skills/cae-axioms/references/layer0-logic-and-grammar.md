# 第 0 层形式规格：多类相继式演算、定义域前提、条件角色与载体隔离

> 层级定位：`L0`（全库最高逻辑层，仅依赖带等词的多类一阶逻辑与集合映射结构；主声明与类型签名严禁出现 `Int`、`Nat`、`Bool` 等具体算术或布尔载体，严禁引入偏序、度量、连续介质物性或实验观测假设）。机制见证与案例坐标表见 `docs/axiom-column/01-quantifiers-roles-and-hierarchy.md` 与 `cases/cases.jsonl`。

## 零、形式框架与层级隔离边界

1. **带显式语境的多类相继式单元**：推演基本判定式固定为
   $$\Xi \mid \Gamma \vdash \varphi, \qquad \Xi = (x_1:\tau_1,\dots,x_n:\tau_n),$$
   其中 $\Xi$ 显式声明全部自由变元及其基础类别，$\Gamma$ 为有穷前提公式列表，$\varphi$ 为结论公式。所有基础类别 $\tau_i$ 与受限子域均允许为空；在可空类别上未附存在见证 $\Xi \mid \Gamma \vdash \exists x:\tau,\,D(x)$ 时，禁止由全称命题推出存在命题或消去空类自由变元。
2. **句法良构性、推导可拼装性与语义后承三分**：严格区分三类独立判定——表达式的静态类别与定义域良构性、推导有向无环图上的端口可拼装性（$\vdash$），以及指定模型类下的语义后承（$\models$）。对于声明有限模型（`scope = declared_finite_model`），穷举求值结果仅在该有限解释上成立，不得向一般无穷论域外推。
3. **跨层单向偏序与层内三子层塔**：全库遵循 $\mathrm{L0} \to \mathrm{L1} \to (\mathrm{L2H} \parallel \mathrm{L2E}) \to \mathrm{L3}$，并在 `CoreSignatures.lean` 中按防早绑与开放端口生长序细分为十四级演绎子层，由 `KernelAudit.lean` 输出的 `decl_used_constants` 与 `lexicon_engine.py` 强制核验无反向引用。`L0` 内部按严格单向次序分为三子层：
   - `L0.1`：集合映射、理论蕴涵与量词论域变型（`Theory`、`IsMapping`、`Entails`、`forall_domain_antitone`、`exists_forall_implies_forall_exists`）；
   - `L0.2`：语义三态穷尽互斥、上位合取反驳界、肯定后件不可逆见证与商映射拉回分解（`semantic_trichotomy_*`、`conjunction_contrapositive`、`subordinate_conjunction_refutation_scope`、`subordinate_consequence_not_establishes_hypothesis_witness`、`FactorsThrough`、`ManyToOneChannel`、`many_to_one_indistinguishable`）；
   - `L0.3`：非退化七分条件角色判定矩阵与载体勘误真值独立（`ObjectiveRoleSpec`、`CarrierErratumSpec`）。
   全部内部算术辅助引理物理隔离于 `L1.1` 以下，`L0` 词法作用域内零算术载体声明，严禁反向引用下位层概念或登记 `H` 类可选建模假设。

## 一、语法树良构、定义域限定前提与保守扩充规则

1. **三类偏算子定义域编码体制**：
   - **纯静态多类体制**：入参与返回类别由多类签名静态锁定，将定义于 $\tau_1$ 的算子施加于不相容类别 $\tau_2$ 判为 `SORT_MISMATCH`。
   - **定义域限定前提体制（`domain_conditions`）**：调用带定义域限定前提 $D(\vec{t})$ 的偏算子或保守谓词时，当前局部前件合取或外层受控量词前提必须提供展开后 $\alpha$-全等匹配的 $\Xi \mid \Gamma_{\mathrm{loc}} \vdash D(\vec{t})$；缺失即在拼装前静态阻断为 `MISSING_DOMAIN_CONDITION`。
   - **显式前件体制**：算子在语法上登记为基类全函数，定义域谓词 $D(\vec{t})$ 作为显式前件进入相继式左端；省略 $D(\vec{t})$ 的断言按前提赤字清算。
2. **显式保守定义与存在唯一性义务**：
   - **保守谓词定义**：$P_X(x_1:\tau_1,\dots,x_k:\tau_k) :\leftrightarrow C(x_1,\dots,x_k)$，须满足 $P_X$ 为全新标识符、定义依赖图严格无环（拒绝 `CYCLIC_CONSERVATIVE_DEF`）、$\mathrm{FV}(C) \subseteq \{x_1,\dots,x_k\}$ 且 $C$ 良构为 `Prop`。
   - **保守唯一选解函数定义**：在定义域限定前提 $D_f(\vec{x})$ 下以特征公式 $\psi(\vec{x}, y)$ 定义新函数符 $f_X(\vec{x}):\sigma$，须符号全新、定义图无环、$\mathrm{FV}(\psi) \subseteq \{\vec{x}, y\}$，并显式绑定唯一性步骤 $\vec{x}:\vec{\tau} \mid \Gamma_{\mathrm{def}}, D_f(\vec{x}) \vdash \exists! y:\sigma.\,\psi(\vec{x}, y)$（缺失或类型不匹配判为 `MISSING_UNIQUENESS_PROOF`）。下游调用 $f_X(\vec{t})$ 时须满足局部定义域前提 $D_f(\vec{t})$ 并传递继承 $\Gamma_{\mathrm{def}}$；若 $\Gamma_{\mathrm{def}}$ 依赖未全称闭合的自由形参，则禁止实例化至异名或受约束实参。
   - **避捕获代换与 De Bruijn $\alpha$-规范化**：保守展开与端口代换均对约束变元执行避捕获重命名，并将 `and` / `or` 结合律右折叠后转为 De Bruijn 索引元组以判定严格 $\alpha$-全等。

## 二、条件步骤拼装、前提赤字方程与反模型作用域

1. **三类互斥步骤来源、词表层级桥接与端口 $\alpha$-全等**：推导图节点 $\Xi \mid [\varphi_1,\dots,\varphi_k] \to \psi$ 的 `source` 严格取自 `standard_sig`（22 条标准命题、等词、量词与保守定义规则）、`object_proof`（外部项目 `lean_file`、内置定理直绑 `builtin_lean_theorem` 或顶层声明有限模型 `finite_model` 穷举验证）或无入参的 `open_premise`。
   - **受控词表与 Lean 证明层级约束**：顶层及步骤级 `concept_cids` 须经受控词表校验，拒绝未知编号（`UNKNOWN_CONCEPT_CID`）、`X` 级禁入词（`BANNED_CONCEPT_IN_SEQUENT`）及越出 `layer_scope` 的高层词条（`CONCEPT_EXCEEDS_LAYER_SCOPE`）；`builtin_lean_theorem` 与 `lean_file` 同步接受源码扫描与 Lean 4.36.0 `decl_used_constants` 内核层级拦截（`UNKNOWN_BUILTIN_THEOREM`、`PROOF_EXCEEDS_LAYER_SCOPE`）。
   - 步骤 $s$ 的第 $i$ 入参端口连接上游 $u_i$ 并配语境代换 $\sigma_i:\Xi_{u_i}\to\mathrm{Terms}(\Xi_s)$ 时，禁止对上游未闭合开放前提中的自由变元做非恒等代换；将 $\sigma_i(\mathrm{out}(u_i))$ 与 $\varphi_i$ 展开并化为 De Bruijn 规范形，凡不全等即记入未衔接前提断口（`PORT_MISMATCH`）。
   - `forall_intro` 严格执行特征变元条件：被概括变元 $u$ 不得在目标步骤任何未闭合开放前提或未衔接前提断口的自由变元集合中出现。
2. **传递依赖闭包与前提赤字方程**：沿目标步骤 $T$ 的有向无环图反向计算传递依赖闭包（包含所调保守函数的唯一性步骤），收集其中全部未声明开放前提（`UNDECLARED_OPEN_PREMISE`）与未衔接前提断口（`UNBRIDGED_GAP`）构成实际前提集 $\Gamma_{\mathrm{actual}}$，并与声明前提集 $\Gamma_{\mathrm{claimed}}$ 求差：
   $$\Delta_{\mathrm{deficit}} = \Gamma_{\mathrm{actual}} \setminus \Gamma_{\mathrm{claimed}}.$$
   - 若 $\Delta_{\mathrm{deficit}} \neq \emptyset$ 且目标未被反模型证伪，则原宣称 $\Xi \mid \Gamma_{\mathrm{claimed}} \vdash T$ 判定为 `PREMISE_DEFICIT_DETERMINED`；系统确定性输出唯一合法的**降格相继式**：
     $$\Xi \mid \Gamma_{\mathrm{claimed}} \cup \Delta_{\mathrm{deficit}} \vdash T.$$
   - 增补前提或收缩结论均构成新相继式，不改变原宣称在 $\Gamma_{\mathrm{claimed}}$ 下未证的事实。
3. **三级反模型作用域与极小不可满足核**：
   - `target_claim`：赋值在声明模型中满足全部声明前提 $\Gamma_{\mathrm{claimed}}$ 且使目标结论 $T$ 为假（`REFUTED_BY_COUNTERMODEL`）。
   - `intermediate_lemma`：仅否定推导图中的某条中间步骤 $L$，沿正向依赖边将下游标记为 `REFUTED_DEPENDENCY`，但独立语义下 $\Gamma_{\mathrm{claimed}} \models T$ 仍可能通过其他推导路径成立（见 `CaseWitnesses.lean` `intermediate_lemma_failure_not_refutes_target`）。
   - `open_premise_guard`：仅令某条开放前提 $P$ 为假，不否定条件蕴涵 $P \vdash Q$（见 `CaseWitnesses.lean` `open_premise_false_not_refutes_implication`）。
   - **不可满足传递与共享根拆解**：若子集 $\Gamma_{\mathrm{root}} \models \bot$，则任意超集 $\Gamma_{\mathrm{root}} \cup \Delta \models \bot$；恢复相容须命中全部极小不可满足核。对比两支方案时须拆解为共享根加各自增量 $\Gamma_{\mathrm{root}} \cup \Delta_{\mathrm{old}}$ 与 $\Gamma_{\mathrm{root}} \cup \Delta_{\mathrm{new}}$，严禁将 $\Delta_{\mathrm{old}}$ 混入共享根否定新支。

## 三、量词变型、语义三态、七分条件角色矩阵与商映射定律

1. **量词论域变型与不可逆律（`CoreSignatures.lean`）**：
   - 全称论域逆变（`forall_domain_antitone`）：$(A \subseteq B) \land (\forall x \in B,\,P(x)) \implies \forall x \in A,\,P(x)$；反向超域外推由 `forall_domain_overreach_counterexample` 证伪。
   - 空域全称隔离（`empty_domain_forall_not_entails_exists`）：$\forall x \in \emptyset,\,P(x)$ 不蕴涵 $\exists x,\,P(x)$；`forall_to_exists_inhabited` 强制要求非空见证。
   - 异类量词单向律（`exists_forall_implies_forall_exists`，母线 A 源头）：$(\exists y\,\forall x,\,R(x,y)) \implies (\forall x\,\exists y,\,R(x,y))$；逆向由 `forall_exists_not_implies_exists_forall_witness` 证伪。
2. **语义三态与上下位合取反驳界**：
   - 对任意理论 $T$ 与命题 $P$，`semantic_trichotomy_exhaustive` 与 `semantic_trichotomy_disjoint` 确立三态互斥穷尽：$T \vdash P$、$T \vdash \neg P$ 或 `SemanticallyUndetermined`；自由变元未定时由 `open_variable_undetermined_witness` 锁定待定态。
   - 由 `conjunction_contrapositive`、`subordinate_conjunction_refutation_scope` 与 `subordinate_consequence_not_establishes_hypothesis_witness`：若上位理论 $U$ 自身可满足而合取 $U \land S$ 不可满足，仅推出 $U$ 模型下 $\neg S$ 且 $U$ 保持可满足（`subordinate_realization_failure_preserves_upper`）；反之，若 $U \land H \models E$，仅凭 $U \land E$ 成立绝不反推下位假设 $H$ 成立。
3. **非退化目标相关的七分条件角色判定矩阵（`ObjectiveRoleSpec`）**：
   设模型空间 $M$ 上前提谓词 $C$ 与目标谓词 $T$ 均非退化（各自存在满足与不满足样本）。记 $\sigma_C \in \{+, -, 0\}$ 表示在 $C$ 成立域上 $T$ 恒真（`+`）、恒假（`-`）或两值兼具（`0`），$\sigma_{\neg C}$ 表示在 $\neg C$ 成立域上的对应状态，则 `objective_role_exhaustive_and_independent_exclusive` 确立如下互斥穷尽七类划分：

| 类别标识（`CoreSignatures.lean`） | $(\sigma_C,\ \sigma_{\neg C})$ | 形式语义条件 | 允许逻辑结论 |
| --- | --- | --- | --- |
| `RoleEquiv` | $(+, -)$ | $\forall m,\,C(m) \leftrightarrow T(m)$ | 充要条件 |
| `RoleSufficientOnly` | $(+, 0)$ | $(\forall m,\,C \to T) \land \exists m,\,(\neg C \land T)$ | 仅充分条件 |
| `RoleNecessaryOnly` | $(0, -)$ | $(\forall m,\,T \to C) \land \exists m,\,(C \land \neg T)$ | 仅必要条件（缺失则 $T$ 必假） |
| `RoleVetoOnly` | $(-, 0)$ | $(\forall m,\,C \to \neg T) \land \exists m,\,(\neg C \land \neg T)$ | 单向否决条件 |
| `RoleComplementaryVeto` | $(-, +)$ | $\forall m,\,C(m) \leftrightarrow \neg T(m)$ | 互补否决条件 |
| `RoleNegEstablishes` | $(0, +)$ | $(\forall m,\,\neg C \to T) \land \exists m,\,(C \land \neg T)$ | 反面确立条件 |
| `RoleIndependent` | $(0, 0)$ | 四种真值组合 $(C,\pm T)$ 与 $(\neg C,\pm T)$ 均非空 | 与目标 $T$ 逻辑独立（与前六类互斥） |

   同一条件 $C$ 相对不同目标谓词 $T_1, T_2$ 可分属不同角色（见 `CaseWitnesses.lean` `source_openness_necessary_for_audit_independent_of_truth`）。
4. **商映射同像不可区分与载体勘误真值独立**：
   - `FactorsThrough` 与 `ManyToOneChannel` 给出 `factorsThrough_indexed_forall` 与 `many_to_one_indistinguishable`：若 $f(a)=f(b)$ 且 $T(a) \land \neg T(b)$，则任意经由 $f$ 因式分解的谓词族合取均与 $T$ 不等价。
   - `CarrierErratumSpec` 与 `carrier_erratum_not_refutes_target` 确立文本笔误、题注错配等载体勘误相对目标命题真值处于 `SemanticallyUndetermined`，`target_truth_impact` 恒为 `independent`。

## 四、五级受控词类与本层禁入边界

| 词类 | 语法角色 | 强制约束 |
| --- | --- | --- |
| `G1` | 纯逻辑连接词、量词与数学定界功能词 | 仅允许在 `lexicon/grammar_core.json` 中登记，零物理与载体词 |
| `G2` | 实体、集合与多态载体类型 | `L0` 仅含零元集合映射原语 |
| `G3` | 性质与二元关系谓词 | 必须显式绑定参数槽位 |
| `G4` | 作用域限定介词（`IN_REGION`、`WRT_BASE`、`WHEN_COND`、`FROM_TO`） | 显式限定定义域、参照基准或生效前提 |
| `G5` | 复合结构、条件定理与可选建模假设 | 严禁省略必填前提；`L0` 严禁登记 `H` 类假设 |

- **禁入项**：`L0` 概念定义、`lean_sig` 与公开定理主声明中严禁出现 `Int`、`Nat`、`Bool`、偏序比较、误差度量、网格步长、连续介质物性量、实验评估词及 `X` 层禁用含混词；比较相继式必须显式固定比较对象、预序或度量关系与受控任务域三要素。
