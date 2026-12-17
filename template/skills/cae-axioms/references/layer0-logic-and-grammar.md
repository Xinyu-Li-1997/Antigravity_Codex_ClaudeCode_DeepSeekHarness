# L0　多类一阶逻辑、条件角色与相继式核验

本层描述集合、谓词、量词和映射。定义和定理签名保持类型多态，不引入特定算术类型、空间度量、物理模型或实验假设。具体的可满足实例与有限反例可在证明体中使用布尔值。层内依次处理集合和量词（`L0.1`）、语义蕴涵和映射分解（`L0.2`）、条件角色与勘误（`L0.3`）。

## 一、输入与推导规则

`check-ir` 读取 `typed_sequent_dag_ir_v1` 格式的 UTF-8 JSON。顶层声明 `sorts`、`operators`、可选的 `definitions`、`claimed_premises`、`steps` 和 `target_step_id`。每个节点表示一个带自由变元语境的相继式

$$
\Xi \mid \Gamma \vdash \varphi,\qquad
\Xi=(x_1:\tau_1,\ldots,x_n:\tau_n).
$$

`context` 为变元及其类别，`inputs` 与 `output` 为前提和结论。先核对源文中的量词顺序、论域和自由变元，再选择步骤来源。

| `source` | 声明内容 | 核查范围 |
| --- | --- | --- |
| `open_premise` | 无上游输入的前提 | 是否已在原主张中声明 |
| `standard_sig` | `rule` 及有序的 `input_steps` | 命题、等式、量词及保守定义的 22 条规则，`forall_guard_narrow` 是 `forall_domain_narrow` 的兼容别名 |
| `object_proof` | 内置定理 `builtin_lean_theorem`、外部文件 `lean_file` 或 `finite_model` | 形式定理与目标类型的绑定，或指定有限解释上的穷举结果 |

下列最小输入可保存为 `identity.ir.json`。它检查等式自反性，不需要额外前提。

```json
{
  "schema": "typed_sequent_dag_ir_v1",
  "layer_scope": ["L0"],
  "sorts": [{"name": "A"}],
  "operators": [],
  "claimed_premises": [],
  "steps": [{
    "id": "refl",
    "source": "standard_sig",
    "rule": "eq_refl",
    "context": [{"var": "x", "sort": "A"}],
    "inputs": [],
    "input_steps": [],
    "output": ["eq", ["var", "x"], ["var", "x"]]
  }],
  "target_step_id": "refl"
}
```

用本技能入口执行 `check-ir --ir identity.ir.json --project-root .`。应返回 `GRAPH_TYPECHECKED_UNCOMPILED`，`deficit_count` 为零，`lean_signature_verified` 为假。单独重放签名库不会把标准规则组成的推导图自动改判为已编译的目标定理。

## 二、类别、定义域与保守定义

1. 算子实参须符合声明类别。偏算子可用 `domain_conditions` 指定附加条件。旧键 `guards` 与它不能在同一对象中同时出现。缺少定义域条件返回 `MISSING_DOMAIN_CONDITION`。若把算子声明为全函数，原有适用限制仍需显式写成前提。
2. 新谓词的定义体须为命题。以特征公式 $\psi(\mathbf x,y)$ 定义函数时，须用 `uniqueness_step_id` 指向证明 $D_f(\mathbf x)\Rightarrow\exists!y\,\psi(\mathbf x,y)$ 的步骤。无定义域限制时直接给出存在唯一性命题。定义及推导图均须无环。
3. 下游调用继承唯一性步骤的前提。上游前提中尚未闭合的自由变元不能任意替换。`forall_intro` 的特征变元不得自由出现于未消去的前提或尚未衔接的推理中。由全称命题推出存在命题时，`forall_to_exists_inhabited` 要求给出论域非空的见证。
4. 代换时避免自由变元被捕获。约束变元采用 De Bruijn 索引比较，合取和析取按结合律规范化，同类自由变元的名字仍有区别。输入顺序及每个上游输出都须与相应输入相符。

`layer_scope` 限定允许引用的层级。`concept_cids` 在顶层和步骤内均可声明。`L2H` 与 `L2E` 的合并论证须显式进入课题层 `L3`。`X` 层标记不能充当有效前提。

## 三、缺失前提、反模型与证明等级

核验器从目标反向追踪输入和函数唯一性步骤。对相同类型语境下等价的重复前提只计一次，保留 `step_ids` 以便回查。未声明的开放前提和规则或输入不匹配分别记录，后者仍须逐项查明。增补条件后形成的新主张可写为

$$
\Xi\mid\Gamma_{\rm claimed}\cup\Delta_{\rm deficit}\vdash T.
$$

`PREMISE_DEFICIT_DETERMINED` 表示已识别出所缺条件。`downgraded_sequent` 仅在有缺项且未被反模型或失效依赖排除时给出，不代表原命题已证。若一组前提本身不可满足，继续附加条件仍不可满足，应先排查已有矛盾。

- 目标反例须在同一赋值下满足全部声明前提而否定目标。中间引理的反例影响使用它的推导路径，未必否定目标。开放前提失效的样本只限定该前提的适用范围。
- 声明有限模型时，每个基础类别须给出非空有限域，算子解释表须完整。受限量词的有效子域仍可为空。`VERIFIED_IN_FINITE_MODEL` 仅适用于 `declared_finite_model`。空真检查、未满足定义域和实际反例应分别读取。
- `lean_signature_verified` 记录是否有成功的签名重放依据。目标必须另有与其类型匹配的对象级证明并满足原声明前提，才能得到 `KERNEL_VERIFIED`。普通图检查、有限求值和 Lean 重放分别报告。

## 四、语义蕴涵和条件作用

$T\models P$ 表示每个满足 $T$ 的模型都满足 $P$。正蕴涵、负蕴涵和语义待定三者穷尽，见 `semantic_trichotomy_exhaustive`。互斥性定理 `semantic_trichotomy_disjoint` 还要求 $T$ 可满足。若 $T$ 没有模型，正负蕴涵同时为空真。判定待定性要证明两种蕴涵都不成立。

`ObjectiveRoleSpec` 要求条件 $C$ 和目标 $T$ 都各有成立与不成立的实例。分别记录 $C$ 成立和不成立时目标的取值。下表的“混合”表示在相应集合内真、假实例都存在。

| 条件角色 | $C$ 成立时 | $C$ 不成立时 |
| --- | --- | --- |
| `RoleEquiv` 充要 | 恒真 | 恒假 |
| `RoleSufficientOnly` 仅充分 | 恒真 | 混合 |
| `RoleNecessaryOnly` 仅必要 | 混合 | 恒假 |
| `RoleVetoOnly` 单向否决 | 恒假 | 混合 |
| `RoleComplementaryVeto` 互补 | 恒假 | 恒真 |
| `RoleNegEstablishes` 否定条件足以确立目标 | 混合 | 恒真 |
| `RoleIndependent` 逻辑独立 | 混合 | 混合 |

`objective_role_exhaustive_and_independent_exclusive` 给出七类的穷尽性和独立情形与其余类别的互斥性。对 `CarrierErratumSpec`，还要分别给出有勘误而目标为真和为假的实例。合取与反例的适用范围见上游仓库 `docs/axiom-column/01-quantifiers-roles-and-hierarchy.md` 的“失败的推理与失效的结论”一节。

## 五、词类与映射

`G1` 为逻辑连接词、量词和定界词，`G2` 为实体或类型，`G3` 为性质或关系，`G4` 限定区域、基准、条件或起止范围，`G5` 表示复合结构与条件定理。可选建模假设须在允许的下游层级登记。

若存在谓词 $h$ 使 $P(x)\iff h(f(x))$，则 `FactorsThrough` 成立。多个仅依赖同一 $f$ 的检验器取合取后仍只能使用该映射保留的信息。若两点同像而目标真值相异，就不能用这一组检验器完整判定目标。
