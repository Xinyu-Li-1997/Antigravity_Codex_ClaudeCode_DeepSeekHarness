# 第 0 层速查表：形式逻辑、集合映射与语法公理基

第 0 层（`L0`）为全库最高逻辑层，仅承载不依赖任何算术载体（零 `Int`、`Nat` 与 `Bool` 主声明）、不依赖偏序或度量、不依赖物理与实验假设的一阶逻辑与集合映射结构。案例细目见 `cases/cases.jsonl`（分册 `quantifiers_and_roles`、`quotient_and_errata`），跨专题推导见 `docs/axiom-column/01-quantifiers-roles-and-hierarchy.md`。

## 一、五级受控词类与逻辑边界

| 词类 | 职责 | 约束 |
| --- | --- | --- |
| `G1` | 纯逻辑连接词、量词与数学定界功能词 | 仅允许在 `lexicon/grammar_core.json` 中登记，禁止混入物理名词或具体载体词 |
| `G2` | 实体、集合与多态载体类型 | 含 `L0` 零元原语与各层抽象结构 |
| `G3` | 性质与二元关系谓词 | 必须显式绑定参数槽位 |
| `G4` | 作用域限定介词（`IN_REGION`、`WRT_BASE`、`WHEN_COND`、`FROM_TO`） | 显式限定定义域、基准或生效前提 |
| `G5` | 复合结构、条件定理与可选建模假设 | 严禁省去必填前提；`L0` 禁止登记 `H` 类假设 |

## 二、L0 公理基、多态签名与纵向向下投射

| 概念类别与名称 | Lean 4.36.0 核心标识（`CoreSignatures.lean`） | 主要定理与向下纵向母线 |
| --- | --- | --- |
| 原语 `P`（7 条） | `Predicate`、`BinaryRel`；`集合`、`元素`、`命题`、`属于`、`相等` | 全库显式类型与谓词基础 |
| 集合与映射 `D`（5 条） | `Subset`、`Disjoint`、`IsMapping`、`Injective`、`Entails` | 单射与不交剖分基础 |
| 语义三态 `D` | `SemanticallyUndetermined` | `semantic_trichotomy_exhaustive`、`semantic_trichotomy_disjoint`、`open_variable_undetermined_witness` |
| 量词与论域 `T`（2 条） | `forall_domain_antitone`、`exists_forall_implies_forall_exists` | **母线 A 源头**：向下派生 `L1` 网格族一致逆稳定（与逐点及逐网反例分离）及 `L2H` 双参极限换序不等 |
| 合取与下位反驳界 `T`（2 条） | `conjunction_contrapositive`、`subordinate_conjunction_refutation_scope` | 支撑反例三级作用域（`target_claim`、`intermediate_lemma` 与 `open_premise_guard`）与 `L2E` 单因子受控消融 |
| 商映射纤维 `D` + `T`（3 条） | `FactorsThrough`、`ManyToOneChannel` | `factorsThrough_indexed_forall`、`many_to_one_indistinguishable`（向下派生 `L2E` 同源有损摘要多检验器不可分） |
| 七分条件角色 `T` | `ObjectiveRoleSpec`（7 个角色谓词） | `objective_role_exhaustive_and_independent_exclusive` |
| 载体勘误隔离 `T` | `CarrierErratumSpec` | `carrier_erratum_not_refutes_target`（支撑 `carrier_erratum` 类案例与真值独立） |

## 三、本层禁入边界

- 严禁在 `L0` 概念定义或 `lean_sig` 中出现 `Int`、`Nat`、`Bool`、偏序大小、误差度量、网格步长、连续介质物理量或实验评测术语。
- 严禁在 `L0` 使用模糊程度词（“足够小”“显然”“本质上”）或将 `X` 类禁用含混词引入任何有效概念。
