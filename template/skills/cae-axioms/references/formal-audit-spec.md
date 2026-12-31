# 形式化公理与推导前提核验技术规范（Lean 4.36.0 `Init`）

本规范定义 `cae-axioms` 技能的形式化公理与推导前提核验协议。核验器仅依赖固定版本 **Lean 4.36.0** 标准库 `Init` 与内置核验模块 `lean/KernelMetaAudit.lean`，不预置特定物理或工程学科的静态概念词表。研究者在标准一阶与高阶类型论中自主表达建模假设与待证命题，由核验器通过语法白名单、上下文结构体 `Ctx` 字段类型限制、非退化模型约束 `ND(c)` 与内核签名复核（统称十三项核验不变量 `I1`–`I13`）阻断平凡退化模型与前提矛盾伪证。

**建模诚实性与层间解释边界**：`Lean 4.36.0 Init` 在三大标准经典公理（`propext`、`Classical.choice`、`Quot.sound`）下核验抽象公理体系的演绎蕴涵有效性与已提交补充前提合取子句（`Claim.delta`）的逐项不可删减性（`delta_status`），既不内置实数完备性与微分度量空间，也不保证二进制浮点算术（IEEE 754）满足精确代数恒等式。将抽象形式结论用于具体数值算法前，须在课题自身代码库中逐条核实目标算子与数值表示满足显式前提，且经典存在性证明不替代构造性求解与逆稳定性常数检验；**严禁用缺乏目标算子与度量结构的简单离散算术贴上目标领域变量名充当结构性定理证明**。

## 一、双文件源码隔离重编与语法白名单（`I1`, `I8`, `I9`）

形式化核验输入由两份纯源码文件组成，每次核验均复制至全新独立临时目录从源码重编 `.olean`，忽略工作区任何既有 `.olean` 编译产物：

1. **`ProjectAxioms.lean`（公理结构、前提与目标基准，`I1`）**：
   - 文件头仅允许 `import Init`。
   - 仅允许声明唯一无参数、零索引、非递归结构体 `structure Ctx`（不含 `extends` 与 `deriving`），以及无属性修饰的纯定义 `def`（包含前提谓词 `Gamma : Ctx → Prop` 或 `Γ : Ctx → Prop`，以及目标命题 `phi : Ctx → Prop` 或 `--target` 指定的目标定义）。
2. **`Claim.lean`（证明、模型见证与补充前提，`I1`）**：
   - 文件头仅允许 `import Init` 与 `import ProjectAxioms`。
   - 仅允许无属性修饰的 `def`、`theorem`、`namespace`、`section`、`end` 与不带重命名的 `open`。
3. **原生解析器语法扫描与禁用构造拦截（`I8`, `I9`）**：
   - 调用编译器生成 `.olean` 之前，`KernelMetaAudit` 先调用 `Lean.Parser.parseHeader` 与 `Lean.Parser.parseCommand` 扫描完整 `Syntax` 语法树与错误位置词元，精确识别嵌套块注释 `/- ... /- ... -/ ... -/`。
   - 每份源码在导入头之后最多允许 4,096 条命令，逐条先检查禁用语法再计数；未命中禁用语法且超过预算时返回 `COMMAND_BUDGET_EXCEEDED`，解析器须读到终止标记并确认输入耗尽，未消费的尾部输入按 `PARSE_ERROR` 拒绝。
   - 检出下列任意构造时立即拒绝并返回对应错误码：
     - `#eval`、`#check`、`#print`、`#reduce`：`FORBIDDEN_COMMAND_EVAL`；
     - `macro`、`macro_rules`、`syntax`、`notation`、`infix`、`prefix`、`postfix`、`elab`：`FORBIDDEN_COMMAND_MACRO`；
     - `run_cmd`、`run_tac`、`by_elab`：`FORBIDDEN_METAPROGRAMMING`；
     - 命令级 `set_option` 或项级嵌套 `(set_option ... in ...)`：`FORBIDDEN_TERM_SET_OPTION`；
     - `@[...]` 编译器属性修饰（如 `@[implemented_by]`、`@[extern]`）或 `unsafe`、`partial`：`FORBIDDEN_DECL_ATTRIBUTE`；
     - 自定义 `inductive` 或 `class`：`FORBIDDEN_CUSTOM_INDUCTIVE`；
     - `axiom`、`opaque` 或超出三大标准经典公理（`propext`、`Classical.choice`、`Quot.sound`）之外的公理依赖（含 `sorryAx`）：`FORBIDDEN_EXTRA_AXIOM`。

## 二、上下文结构体 `Ctx` 字段类型限制与非退化约束 `ND(c)`（`I2`, `I3`, `I4`）

为防止在上下文结构体 `Ctx` 的构造参数列表中夹带预设证明项或用单元素平凡域拼凑存在性模型，`KernelMetaAudit` 在 `MetaM` 中逐字段检查 `Ctx.mk` 字段类型：

1. **禁止的字段构造（`I2`, `I3`）**：
   - 隐式类型类实例字段 `[...]` 或字段头部常量属于类型类（如 `Decidable`）：`FORBIDDEN_CTX_TYPECLASS`；
   - 字段类型 `F` 满足 `whnf (inferType F) == Prop`（即夹带 `Sort 0` 证明项字段 `h : P`）：`FORBIDDEN_CTX_PROOF_FIELD`；
   - 子类型 `Subtype`（`{ x : T // P x }`）：`FORBIDDEN_CTX_SUBTYPE`；
   - 依赖乘积 `PSigma` 或 `Sigma`：`FORBIDDEN_CTX_PSIGMA`；
   - 宇宙提升包装 `PLift` 或 `ULift`：`FORBIDDEN_CTX_PLIFT`。
2. **允许的字段构造（`I2`）**：
   - 顶层未解释抽象载体 `X : Sort (succ ℓ)`；
   - 零元命题槽 `P : Prop`；
   - 元数 $1 \le k \le 63$ 的关系谓词槽 `R : A₁ → ... → Aₖ → Prop`。各参数须显式给出，参数域须为合法数据类型，后续类型不得依赖前面的参数值。`peelRelationTelescope` 最多检查 64 轮，其中一轮须识别终点 `Prop`。
   - 数据类型：前序已声明载体引用 `X_i`、`Nat`、`Int`、`Bool`、`Prod T₁ T₂`、`List D`、`Option D` 及非依赖数据函数 `T₁ → T₂`。
3. **非退化模型约束 `ND(c)` 的自动生成规则（`I4`）**：
   - 按 `Ctx` 字段声明顺序依次扫描（仅跳过已锁定配置 `exempt_nd_fields` 显式豁免并在回执中公开列明的字段）：
     - 每个抽象载体 `X : Sort (succ ℓ)` 生成至少含两个相异元素的子句：`∃ (a : c.X), ∃ (b : c.X), a ≠ b`；
     - 每个元数 $1 \le k \le 63$ 的关系谓词 `R` 生成正负双向可满足子句：`(∃ x₁ ... xₖ, c.R x₁ ... xₖ) ∧ (∃ y₁ ... yₖ, ¬ c.R y₁ ... yₖ)`（排除恒真全关系与恒假空关系）；
     - 零元 `Prop` 与固定数据类型字段不额外生成子句。
   - 子句列表为空时 `ND(c) := True`；非空列表 `[C₁, ..., Cₙ]` 按右结合 `And` 折叠为 `C₁ ∧ C₂ ∧ ... ∧ Cₙ`。存在性槽位构造期望签名时将 `ND(c)` 作为首项，与后续合取项按右结合拼合为 `ND(c) ∧ Rest(c)`。

## 三、标准验证槽位与内核签名独立复核（`I5`, `I6`）

新增常量的名称、类型或定义体显式引用编译器信任公理 `Lean.ofReduceBool` 或 `Lean.trustCompiler` 时，核验器返回 `FORBIDDEN_EXTRA_AXIOM`。对每个新增常量，`Lean.collectAxioms` 求出的传递公理闭包还必须是 `{propext, Classical.choice, Quot.sound}` 的子集。

编译通过后，`KernelMetaAudit` 在 `trustLevel = 0` 纯净初始环境上调用 `Lean.Kernel.Environment.replay` 重放全部新增常量并核查经典公理闭包（`I5`），随后固定 `Ctx` 宇宙参数独立构造期望定理签名 `<ExpectedType>`，对 `Claim` 命名空间内每个**已声明**的标准槽位向内核提交包装声明 `__audit_<slot> : <ExpectedType> := @Claim.<slot>`（`I6`）。任何已声明槽位签名不匹配均拒绝通过：签名失配诊断将存在性见证体的显式顶层 `And` 合取展平后先核对尾部命题槽位，再依次检查前缀中的关系双向非退化与载体二元非退化子句，缺少关系双向非退化返回 `INVALID_SLOT_ND_RELATION`，缺少载体二元非退化返回 `INVALID_SLOT_ND_CARRIER`，其余签名不符返回 `INVALID_SLOT_SIGNATURE`；对 `delta_t1_i` 逐项删除见证而言，单子句或两子句补充前提在漏写载体二元非退化时返回 `INVALID_SLOT_ND_CARRIER`，三子句及以上则因顶层合取展平后的尾部项与单槽位剩余合取 `Δ_{-i}(c)` 结构不同而返回 `INVALID_SLOT_SIGNATURE`。此外，`delta_t3` 与 `delta_nec` 须分别结合已通过的 `cond_proof`（并在齐备 `T0`、`delta_t1_1..m`、`delta_t2` 的前提下）共同确立严格充分（`STRICT_SUFFICIENT`，对应夹具准则 `T1_STRICT_DELTA`）或前提下充要等价（`EQUIVALENT_MOD_GAMMA`，对应夹具准则 `T1_EQUIV_DELTA`）：

| 标准槽位名 | 核验器独立构造的期望类型 | 逻辑含义 |
| --- | --- | --- |
| `Claim.inconsistent` | `¬ ∃ (c : Ctx), Gamma c` | 前提集合 `Gamma` 自身不可满足（记为 $I$） |
| `Claim.consistent` | `∃ (c : Ctx), ND(c) ∧ Gamma c` | 前提集合具备满足 `ND(c)` 的非退化模型 |
| `Claim.proved` | `∀ (c : Ctx), Gamma c → phi c` | 前提全称蕴涵目标命题 `phi`（记为 $P$） |
| `Claim.refuted` | `∀ (c : Ctx), Gamma c → ¬ phi c` | 前提全称蕴涵目标命题的否定（记为 $N$） |
| `Claim.model_pos` | `∃ (c : Ctx), ND(c) ∧ Gamma c ∧ phi c` | 满足 `ND(c)`、`Gamma` 与 `phi` 的正向模型 |
| `Claim.model_neg` | `∃ (c : Ctx), ND(c) ∧ Gamma c ∧ ¬ phi c` | 满足 `ND(c)`、`Gamma` 与 `¬ phi` 的反例模型 |
| `Claim.delta` | `Ctx → Prop`（须为 `def` 定义） | 候选补充前提 $\Delta(c) = \delta_1(c) \land \dots \land \delta_m(c)$ |
| `Claim.cond_proof` | `∀ (c : Ctx), Gamma c → Claim.delta c → phi c` | 加入补充前提后目标命题成立 |
| `Claim.delta_nec` | `∀ (c : Ctx), Gamma c → phi c → Claim.delta c` | 在 `Gamma` 下由目标命题反推补充前提（结合已通过的 `cond_proof` 共同确立充要等价） |
| `Claim.delta_t1_i` | `∃ (c : Ctx), ND(c) ∧ Gamma c ∧ Δ_{-i}(c) ∧ ¬ phi c`（当 $m = 1$ 时无 $\Delta_{-1}$ 项） | 删去第 $i$ 个补充子句后目标不成立（逐项极小性 $T_1$） |
| `Claim.delta_t2` | `∃ (c : Ctx), ND(c) ∧ Gamma c ∧ Claim.delta c` | 补充前提与原前提联合非退化可满足（联合相容性 $T_2$） |
| `Claim.delta_t3` | `∃ (c : Ctx), ND(c) ∧ Gamma c ∧ phi c ∧ ¬ Claim.delta c` | 目标命题在 `Gamma` 下不能反推补充前提（结合已通过的 `cond_proof` 共同确立严格充分性 $T_3$） |

## 四、命题诊断状态（`claim_status`）与补充前提评估状态（`delta_status`）（`I7`, `I10`, `I11`）

### 1. 逻辑导出关系与 `T0` 有界展开语法预检（`I10`）

- **模型导出关系（对应回执 `derived_closure` 精确布尔定义）**：正向模型闭包定义为 $M^+ := \mathrm{model} _ {\mathrm{pos}} \lor (\mathrm{cond} _ {\mathrm{proof}} \land \mathrm{delta} _ {\mathrm{t2}})$；反例模型闭包定义为 $M^- := \mathrm{model} _ {\mathrm{neg}} \lor (\exists i \thinspace \mathrm{delta} _ {\mathrm{t1}, i})$；非退化相容闭包定义为 $L := \mathrm{consistent} \lor M^+ \lor M^- \lor \mathrm{delta} _ {\mathrm{t2}} \lor \mathrm{delta} _ {\mathrm{t3}}$（注：`delta_t3` 的期望签名在一阶逻辑上蕴涵存在满足 $\mathrm{ND}(c) \land \mathrm{Gamma}(c) \land \mathrm{phi}(c)$ 的模型，已在 `0a` 矛盾警报与相容闭包 $L$ 中直接计入，但未单独计入 $M^+$ 布尔位；仅提交 `delta_t3` 而无 `model_pos` 或 `cond_proof ∧ delta_t2` 时若需判定 `INDEPENDENT` 或 `NOT_REFUTED`，须一并显式声明 `model_pos`）。
- **`T0` 语法预检（`I10`）**。核验器检查 `Claim.delta` 引用的辅助定义，包括定义类型与定义体的传递依赖，最多检查 512 个不同的辅助定义。展开最多 64 轮，表达式节点数上限为 10,000。检查和展开期间均不得直接或间接引用 `Gamma`、`Γ` 或目标命题。展开终点仅允许 `Init` 常量、`Ctx`、构造子 `Ctx.mk`、消去器 `Ctx.rec`、`Ctx.casesOn`、`Ctx.recOn` 和 `Ctx` 字段投影。原定义与展开式均不得与恒假谓词 `fun _ => False` 定义等价。
- **合取拆分与逐项见证**。核验器将展开后的 `Claim.delta` 应用于局部变量 `c`，在每个节点用 `whnf` 求弱头范式。若结果为 `And`，按左、右子树的顺序递归拆分，否则保留该子句。拆分共享初始值为 512 的预算，耗尽时报告 `DELTA_EXPANSION_BOUND_EXCEEDED`。因此辅助定义中的合取仍按拆分后的 $m$ 项编号，不能用删除整组的单个反例替代 $m$ 个逐项见证。

回归套件含 23 组夹具。命令超限用例 `atk_17_cmd_cap_overflow` 检查解析是否覆盖文件末尾。用例 `atk_18_bundled_delta_def` 把三个合取项写在同一个辅助定义内，所提交见证的签名未保留其余子句，预期拒绝码为 `INVALID_SLOT_SIGNATURE`。

### 2. 命题诊断状态 `claim_status`（按矛盾阻断优先序 `0a` → `6` 裁定，`I7`）

| 优先级 | `claim_status` | 判定条件 |
| --- | --- | --- |
| `0a` | `KERNEL_ALARM` | 出现任一逻辑冲突组合：① `I ∧ any_exist`；② `(P ∧ N) ∧ any_exist`；③ `P ∧ (M- ∨ any_T1)`；④ `N ∧ (M+ ∨ T3 ∨ (cond_proof ∧ T2))`；⑤ `delta_nec ∧ T3` |
| `0b` | `LOCK_BROKEN` | 语法白名单、`Ctx` 字段类型限制、经典公理闭包、槽位签名、内核重放、Lean 版本非 `4.36.0` 或工作区外五文件锁定摘要（含未建锁时传入 `--require-lock` 返回 `MISSING_PROJECT_LOCK`）任一未通过 |
| `1` | `PREMISES_INCONSISTENT` | `I` 成立，或 `P ∧ N` 同时成立（且无任何存在性模型见证），先行拦截矛盾前提 |
| `2a` | `PROVED` 或 `REFUTED` | `P ∧ L` 成立判 `PROVED`；`N ∧ L` 成立判 `REFUTED`（其中 $L$ 表示具备满足 `ND(c) ∧ Gamma(c)` 的非退化前提相容模型） |
| `2b` | `PROVED_RELATIVE` 或 `REFUTED_RELATIVE` | `P`（判 `PROVED_RELATIVE`）或 `N`（判 `REFUTED_RELATIVE`）成立但无显式模型 `L`，且课题处于 `LOCKED_VERIFIED` 并显式声明 `assume_consistent: true` |
| `3` | `INDEPENDENT` | `M+ ∧ M-` 同时成立（含由 `cond_proof + T1 + T2` 自动导出的情形） |
| `4` | `NOT_ENTAILED` 或 `NOT_REFUTED` | 仅 `M-` 成立判 `NOT_ENTAILED`；仅 `M+` 成立判 `NOT_REFUTED` |
| `6` | `OPEN` | 以上条件均未满足（含仅证出蕴涵 $P$ 或否证 $N$ 但缺少满足 `ND(c) ∧ Gamma(c)` 的非退化相容模型 $L$、且未启用已加锁 `assume_consistent: true` 的情形，为防矛盾前提空真满足仍保持 `OPEN`；优先级 5 历史预留未启用） |

### 3. 补充前提评估状态 `delta_status`（`I11`）

当 `Claim.lean` 声明了 `Claim.delta` 且 `claim_status` 不属于 `KERNEL_ALARM`、`LOCK_BROKEN`、`PREMISES_INCONSISTENT` 时并列输出（未声明 `Claim.delta` 时为 `null`）：

- `REJECTED`：`T0` 预检未通过，或未提供有效的 `cond_proof`；
- `STRICT_SUFFICIENT`：`T0`、`cond_proof`、全部 `delta_t1_1..m`、`delta_t2` 与 `delta_t3` 均通过验证；
- `EQUIVALENT_MOD_GAMMA`：`T0`、`cond_proof`、全部 `delta_t1_1..m`、`delta_t2` 与 `delta_nec` 均通过验证；
- `UNWITNESSED`：通过 `T0` 与 `cond_proof`，但未同时齐备全部 `delta_t1_1..m`、`delta_t2` 以及 `delta_t3` 或 `delta_nec` 之一；回执强制输出 `echoed_definitions.delta_expanded` 展开式，须人工逐项核查是否存在将目标命题同义改写或拼接无关冗余假设的情形。

## 五、十三项核验不变量汇总（`I1`–`I13`）、标识符匿名化与五文件锁定摘要

1. **`I1`–`I11` 内核与协议不变量**：依次对应双文件导入隔离（`I1`）、`Ctx` 字段类型限制（`I2`）、禁隐式类型类与 `Sort 0` 证明字段（`I3`）、自动生成非退化模型约束 `ND(c)`（`I4`）、独立临时目录源码重编与 `Kernel.Environment.replay` 及三大经典公理闭包校验（`I5`）、核验器独立构造期望签名提交 `addDeclCore` 复核（`I6`）、矛盾阻断优先序与 `KERNEL_ALARM` 判定（`I7`）、Lean 原生解析器全语法树扫描（`I8`）、拦截元编程与编译器属性修饰（`I9`）、`Claim.delta` 最多 64 轮有界展开 `T0` 预检（`I10`）以及补充前提四级评估 `delta_status`（`I11`）。
2. **`I12` 标识符匿名化**。`anonymize` 依据 Lean 的 `InfoTree` 与语法绑定位置，一一重命名 `Ctx` 字段和非协议用户声明。`Init` 常量、`Ctx`、`Gamma` 或 `Γ`、目标命题名及 `Claim` 保留槽位名保持不变。重编译后，核验器按常量映射核对受检定义的类型与定义体、定理的类型。每项比较通过 `Expr.eqv` 或 `Meta.isDefEq` 即可，常规匿名化不逐项比较诊断状态。
3. **`I13`（工作区外五文件安全散列算法 SHA-256 锁定摘要）**：`lock-project` 首行强制校验 `sys.stdin.isatty() and sys.stdout.isatty()`（非交互子进程调用立即返回退出码 `2`，不直接打开终端设备），在真实交互终端（Teletypewriter，简称 TTY）经 8 位随机挑战码确认后，向工作区外 `<state_dir>/axiom_locks/<workspace_id>.json`（支持 `UGUARD_AXIOM_STATE_DIR` 覆盖）写入 `.cae/project_axioms.lean`、`.cae/axiom_lock.json`、`KernelMetaAudit.lean`、`meta_audit.py` 与 `lean` 可执行文件共五项 SHA-256 摘要。课题基准文件 `.cae/project_anchors.md` 不纳入公理锁定摘要计算，日常更新基准文件不会导致 `LOCK_BROKEN`。

## 六、经 Lean 4.36.0 实机编译核验的中性二元关系完整示例

以下完整源码在抽象载体 `X` 与二元关系 `R : X → X → Prop` 上演示 `INDEPENDENT` 命题诊断与 `STRICT_SUFFICIENT` 补充前提验证全流程：
- **问题设定（`ProjectAxioms.lean`）**：前提 `Gamma` 为二元关系 `R` 满足传递性，待核验目标 `phi` 为 `R` 满足全域自反性。
- **独立性与严格充分补充前提（`Claim.lean`）**：在二元载体 `X := Bool` 上构造四个均严格满足载体二元相异与关系正负双向可满足 `ND(c)` 的具体关系——相等关系 `cEq`（证出正向模型 `model_pos` 与联合相容 `delta_t2`）、单点成立关系 `cPt`（对称且传递但不串行，证出反例模型 `model_neg` 与第二子句不可删减 `delta_t1_2`）、常值右端点关系 `cConst`（串行且传递但不对称，证出第一子句不可删减 `delta_t1_1`）以及布尔偏序关系 `cLe`（自反且传递但不对称，证出“对称性 ∧ 全域串行性”严格强于自反性 `delta_t3`）。运行 `cae_axioms.py audit-claim` 实机输出 `ok: true`、`claim_status: "INDEPENDENT"`、`delta_status: "STRICT_SUFFICIENT"`。

### 1. `ProjectAxioms.lean`

```lean
import Init

structure Ctx where
  X : Type
  R : X → X → Prop

def Gamma (c : Ctx) : Prop :=
  ∀ (x y z : c.X), c.R x y → c.R y z → c.R x z

def phi (c : Ctx) : Prop :=
  ∀ (x : c.X), c.R x x
```

### 2. `Claim.lean`

```lean
import Init
import ProjectAxioms

def ND (c : Ctx) : Prop :=
  (∃ (a b : c.X), a ≠ b) ∧
  ((∃ (x1 x2 : c.X), c.R x1 x2) ∧ (∃ (y1 y2 : c.X), ¬ c.R y1 y2))

def cEq : Ctx := { X := Bool, R := fun x y => x = y }
def cPt : Ctx := { X := Bool, R := fun x y => x = true ∧ y = true }
def cConst : Ctx := { X := Bool, R := fun _ y => y = true }
def cLe : Ctx := { X := Bool, R := fun x y => x = false ∨ y = true }

theorem nd_cEq : ND cEq :=
  ⟨⟨true, false, fun h => Bool.noConfusion h⟩,
   ⟨⟨true, true, rfl⟩, ⟨true, false, fun h => Bool.noConfusion h⟩⟩⟩

theorem nd_cPt : ND cPt :=
  ⟨⟨true, false, fun h => Bool.noConfusion h⟩,
   ⟨⟨true, true, ⟨rfl, rfl⟩⟩, ⟨false, false, fun h => Bool.noConfusion h.1⟩⟩⟩

theorem nd_cConst : ND cConst :=
  ⟨⟨true, false, fun h => Bool.noConfusion h⟩,
   ⟨⟨false, true, rfl⟩, ⟨false, false, fun h => Bool.noConfusion h⟩⟩⟩

theorem nd_cLe : ND cLe :=
  ⟨⟨true, false, fun h => Bool.noConfusion h⟩,
   ⟨⟨false, false, Or.inl rfl⟩,
    ⟨true, false, fun h => Or.elim h Bool.noConfusion Bool.noConfusion⟩⟩⟩

namespace Claim

theorem model_pos : ∃ (c : Ctx), ND c ∧ Gamma c ∧ phi c :=
  ⟨cEq, nd_cEq, fun _ _ _ hxy hyz => Eq.trans hxy hyz, fun _ => rfl⟩

theorem model_neg : ∃ (c : Ctx), ND c ∧ Gamma c ∧ ¬ phi c :=
  ⟨cPt, nd_cPt,
   fun _ _ _ hxy hyz => ⟨hxy.1, hyz.2⟩,
   fun h => Bool.noConfusion (h false).1⟩

def delta (c : Ctx) : Prop :=
  (∀ (x y : c.X), c.R x y → c.R y x) ∧ (∀ (x : c.X), ∃ (y : c.X), c.R x y)

theorem cond_proof : ∀ (c : Ctx), Gamma c → Claim.delta c → phi c := by
  intro c h_trans ⟨h_symm, h_ser⟩ x
  obtain ⟨y, hxy⟩ := h_ser x
  exact h_trans x y x hxy (h_symm x y hxy)

theorem delta_t1_1 :
    ∃ (c : Ctx), ND c ∧ Gamma c ∧ (∀ (x : c.X), ∃ (y : c.X), c.R x y) ∧ ¬ phi c :=
  ⟨cConst, nd_cConst,
   fun _ _ _ _ hyz => hyz,
   fun _ => ⟨true, rfl⟩,
   fun h => Bool.noConfusion (h false)⟩

theorem delta_t1_2 :
    ∃ (c : Ctx), ND c ∧ Gamma c ∧ (∀ (x y : c.X), c.R x y → c.R y x) ∧ ¬ phi c :=
  ⟨cPt, nd_cPt,
   fun _ _ _ hxy hyz => ⟨hxy.1, hyz.2⟩,
   fun _ _ hxy => ⟨hxy.2, hxy.1⟩,
   fun h => Bool.noConfusion (h false).1⟩

theorem delta_t2 : ∃ (c : Ctx), ND c ∧ Gamma c ∧ Claim.delta c :=
  ⟨cEq, nd_cEq,
   fun _ _ _ hxy hyz => Eq.trans hxy hyz,
   ⟨fun _ _ hxy => Eq.symm hxy, fun x => ⟨x, rfl⟩⟩⟩

theorem delta_t3 : ∃ (c : Ctx), ND c ∧ Gamma c ∧ phi c ∧ ¬ Claim.delta c :=
  ⟨cLe, nd_cLe,
   fun _ _ _ hxy hyz =>
     Or.elim hxy Or.inl (fun hy =>
       Or.elim hyz (fun hyf => Bool.noConfusion (Eq.trans hy.symm hyf)) Or.inr),
   fun x => Bool.casesOn x (Or.inl rfl) (Or.inr rfl),
   fun ⟨h_symm, _⟩ =>
     Or.elim (h_symm false true (Or.inl rfl)) Bool.noConfusion Bool.noConfusion⟩

end Claim
```
