# 形式化前提核验器使用说明（cae-axioms）

本文说明 `cae-axioms` 形式化公理与推导前提核验器的适用范围、沙盒重编机制、命题诊断优先级、补充前提分级与日常命令。完整协议细节与十三项形式不变量（`I1`–`I13`）载于 [formal-audit-spec.md](../template/skills/cae-axioms/references/formal-audit-spec.md) 及[仓库首页第三节](../README.md#三形式化前提溯源构造性计算验证与技术写作规范)。

![形式化公理与推导前提核验流程图](assets/axiom-machine-panorama.svg)

## 一、输入公理、证明草稿与适用边界（对应流程图第一区，`I1, I13`）

`cae-axioms` 仅依赖固定版本 **Lean 4.36.0** 标准库 `Init`、内置核验程序 [KernelMetaAudit.lean](../template/skills/cae-axioms/lean/KernelMetaAudit.lean) 与仓库 `runtime/l0_core` 基础模块，禁止与运行期调度模块交叉导入。核验器不预置绑定特定学科的静态概念词表；研究者在课题的 `ProjectAxioms.lean`（仅允许 `import Init`）中声明上下文结构体 `Ctx`、显式前提 `Gamma` 与目标命题 `phi`，在 `Claim.lean`（仅允许导入 `Init` 与 `ProjectAxioms`）中提交推导证明、非退化模型见证或候选补充前提 `Claim.delta`。

核验器主要用于客观排查以下四类推导问题：

1. 在显式前提 `Gamma` 下，目标命题 `phi` 是否具备无额外公理依赖的推导证明（`PROVED`）或否证（`REFUTED`），前提集合 `Gamma` 自身是否存在逻辑矛盾（`PREMISES_INCONSISTENT`），或证明是否仅依赖单元素平凡域成立；
2. 当 `Gamma` 不足以推出 `phi` 时，是否同时存在非退化正向模型（ $M^+$ ）与非退化反例模型（ $M^-$ ）证明 `phi` 独立于 `Gamma`（`INDEPENDENT`）；
3. 候选补充前提 `Claim.delta` 是否在有效条件蕴涵证明 `cond_proof` 配合下满足已提交补充前提合取子句的逐项不可删减性、与 `Gamma` 联合相容，并由 `delta_t3` 或 `delta_nec` 确立在 `Gamma` 下严格强于 `phi`（`STRICT_SUFFICIENT`）或与 `phi` 充要等价（`EQUIVALENT_MOD_GAMMA`）；
4. 双盲外审或无先验独立审查前，能否在不改变语法树逻辑语义的前提下将用户自定义符号统一替换为中性编号（`anonymize`）。

- **锁定状态 `lock_status`（`I13`）**：日常草稿核验无需创建 `.cae/` 目录。尚未建立锁定文件时启用 `--require-lock` 会立即阻断并返回 `LOCK_BROKEN` 与 `MISSING_PROJECT_LOCK`（退出码为 `1`）；已存在锁定记录时，未启用 `--require-lock` 且显式传入非 `.cae/project_axioms.lean` 的外部 `--axioms` 草稿路径按 `UNPINNED_DRAFT` 试算，若启用 `--require-lock` 且 `--axioms` 非 `.cae/project_axioms.lean`，则阻断并返回 `LOCK_BROKEN` 与 `LOCK_FINGERPRINT_MISMATCH`（退出码为 `1`）。核心公理定稿后，须先将定稿公理迁入或保存至 `.cae/project_axioms.lean`，再由研究者在真实交互终端运行 `lock-project`，为 `.cae/project_axioms.lean`、`.cae/axiom_lock.json`、`KernelMetaAudit.lean`、`meta_audit.py` 与 `lean` 可执行文件生成工作区外五项 SHA-256（安全散列算法第 2 代 256 位）锁定摘要并记录固定 Lean 4.36.0 版本号后标记为 `LOCKED_VERIFIED`；若上述任一文件与锁定摘要失配则阻断并报 `LOCK_BROKEN`。公理锁定摘要与课题四节基准文件 `.cae/project_anchors.md` 完全解耦，日常更新基准文件不会影响公理锁定状态。
- **诚实建模与层间解释边界**：`Lean 4.36.0 Init` 在三大经典公理（`propext`、`Classical.choice`、`Quot.sound`）下核验抽象公理体系的逻辑相容性、演绎蕴涵有效性与已提交补充前提合取子句（`Claim.delta`）的逐项不可删减性（`delta_status`），既不内置实数完备性与微分度量空间，也不保证二进制浮点算术（IEEE 754）满足精确代数恒等式。将抽象形式结论用于具体数值算法前，须在课题自身代码库中逐条核实目标算子与数值表示满足显式前提，且经典存在性证明不替代构造性求解与逆稳定性常数检验。**严禁用缺乏目标算子与度量结构的简单离散算术仅以目标领域术语重命名变量充当结构性定理证明**。标准用法如 [formal-audit-spec.md](../template/skills/cae-axioms/references/formal-audit-spec.md) 第六节所示：在抽象非退化载体 `X : Type` 与二元关系 `R : X → X → Prop` 上检验传递性 `Gamma` 与自反性 `phi` 的独立性及已提交补充前提“对称性 ∧ 全域串行性”的合取子句逐项不可删减与严格充分性。

## 二、沙盒源码重编与三道核心核验（对应流程图第二区，`I2–I6, I8–I9`）

`audit-claim` 将两份源码复制到独立临时目录，按以下三道阶段依次核验。

1. **第一道：原生解析器与语法白名单扫描（`I8, I9`）**。核验器在编译前调用 Lean 4.36.0 原生解析器逐条解析命令并扫描完整 `Syntax` 语法树：先拦截 `#eval`、`#check`、`macro`、`elab`、`syntax`、`run_cmd`、`run_tac`、`by elab`、`@[...]` 编译器属性修饰、命令级与项级 `set_option` 以及任何自定义 `axiom`、`opaque`、`partial` 或 `unsafe` 声明（解析报错位置的禁用词法记号同样按白名单分类拦截）；未命中禁用语法且导入头之后超过 4,096 条命令时返回 `COMMAND_BUDGET_EXCEEDED`，解析必须到达文件末尾。
2. **第二道：隔离沙盒重编、公理闭包与内核重放（`I5`）**。核验器忽略工作区已有的 `.olean` 缓存，在独立临时目录中依次从 `ProjectAxioms.lean` 和 `Claim.lean` 重新编译生成 `.olean` 文件（编译失败时停止核验）；随后以 `trustLevel = 0` 加载环境，用 `Lean.collectAxioms` 核查新增声明的传递公理闭包仅含 `propext`、`Classical.choice` 和 `Quot.sound`，禁止依赖 `Lean.ofReduceBool` 或 `Lean.trustCompiler` 等编译器信任公理，并执行隔离 Lean 内核重放（`Kernel.Environment.replay`）。
3. **第三道：`Ctx` 结构体约束、`ND(c)` 非退化模型核验与槽位复核（`I2–I4, I6`）**。内核重放通过后，核验器检查 `Ctx` 必须是非递归、单构造子的结构体，禁止新增自定义归纳类型，字段不得使用 `Subtype`、`PSigma`、`Sigma`、`PLift`、`ULift`、隐式类型类实例或 `Sort 0` 证明项；随后按锁定配置 `exempt_nd_fields` 豁免列表之外的字段自动生成非退化模型约束 `ND(c)`，在存在性见证槽位中按显式顶层合取依次核验未豁免非零元关系谓词的正负双向可满足子句与未豁免载体含相异双元素子句（ $\exists a,\thinspace b : c.X,\thinspace a \ne b$ ），并独立构造各槽位的期望类型提交内核 `addDeclCore` 复核，据此进入第三节矛盾阻断诊断（`I7`）与第五节 `Claim.delta` 合取子句逐项不可删减性分级（`I10, I11`，其中 `delta_t3` 与 `delta_nec` 均须配合有效的 `cond_proof` 确立严格充分或前提下等价）。

## 三、命题诊断结论 `claim_status`（对应流程图第三区，`I7` 矛盾阻断优先序）

`audit-claim` 按下表的优先级裁定 `claim_status`。正模型 $M^+$ 满足 $\mathrm{ND}(c) \land \Gamma(c) \land \phi(c)$，反模型 $M^-$ 满足 $\mathrm{ND}(c) \land \Gamma(c) \land \neg\phi(c)$。除显式声明外，核验器还从通过验证的证明和见证导出模型。

- `model_pos` 直接给出正模型。`delta_t2` 给出联合满足原前提和补充前提的非退化模型，结合 `cond_proof` 即可导出正模型。
- `model_neg` 或任一有效的 `delta_t1_i` 给出反模型。`Claim.delta_t3` 计入前提相容性与 `0a` 矛盾阻断检查，不会隐式替代 `Claim.model_pos` 使正模型标志 $M^+$ 成立（需依赖 $M^+$ 判定 `INDEPENDENT` 或 `NOT_REFUTED` 时仍须显式提供 `Claim.model_pos` 或由 `cond_proof` 联合 `delta_t2` 导出）。

| 优先级 | `claim_status` | 判定条件与含义 |
| --- | --- | --- |
| `0a` | `KERNEL_ALARM` | 目标证明伴反例模型（`proved` 伴 $M^-$ 或 `delta_t1_i`）、目标否证伴正例模型（`refuted` 伴 $M^+$、`delta_t3` 或 `cond_proof` $\wedge$ `delta_t2`）、矛盾前提（`inconsistent` 或 `proved` $\wedge$ `refuted`）伴任意存在性模型，或必要性 `delta_nec` 与严格性 `delta_t3` 同时证出（各补充前提槽位定义见第五节），触发最高级内核警报 |
| `0b` | `LOCK_BROKEN` | 语法白名单、`Ctx` 字段类型、经典公理闭包、期望槽位签名、内核重放、Lean 4.36.0 版本或工作区外五文件锁定摘要任一校验未通过 |
| `1` | `PREMISES_INCONSISTENT` | 证出 `Claim.inconsistent`（`¬ ∃ c, Gamma c`，即 $\neg \exists c,\thinspace \Gamma(c)$），或同时证出 `proved` 与 `refuted`（且无存在性模型） |
| `2a` | `PROVED` 或 `REFUTED` | 证出目标蕴涵 `proved`（判 `PROVED`）或证出目标否定 `refuted`（判 `REFUTED`），且具备满足 `ND(c)` $\wedge$ `Gamma(c)` 的非退化前提相容模型见证 |
| `2b` | `PROVED_RELATIVE` 或 `REFUTED_RELATIVE` | 证出蕴涵（判 `PROVED_RELATIVE`）或否证（判 `REFUTED_RELATIVE`）但未附显式非退化模型，课题处于 `LOCKED_VERIFIED` 且显式声明 `assume_consistent: true` |
| `3` | `INDEPENDENT` | 正模型和反模型均成立，即原前提既不能推出目标命题，也不能推出其否定 |
| `4` | `NOT_ENTAILED` 或 `NOT_REFUTED` | 只有反模型时判为 `NOT_ENTAILED`，只有正模型时判为 `NOT_REFUTED` |
| `6` | `OPEN` | 已通过语法与结构体类型校验，但尚未提供足以判定上述状态的证明或模型槽位；仅提交蕴涵 `proved` 或否证 `refuted` 而缺少满足 `ND(c)` $\wedge$ `Gamma(c)` 的相容模型见证、且未处于启用 `assume_consistent: true` 的 `LOCKED_VERIFIED` 状态时，为防止矛盾前提空真满足亦保持 `OPEN`（优先级 5 历史预留未启用） |

## 四、标识符一对一匿名化与回执定义人工复核（对应流程图第四区，`I12`）

1. **免配置草稿核验与回执定义人工终审**：日常探索直接传入两份 `.lean` 源文件即可完成沙盒重编与优先级诊断；回执在 `echoed_definitions` 字段原样回显 `Ctx`、`Gamma`、`phi` 与展开后的 `delta_expanded` 源码定义，供研究者与隔离只读审查角色人工排查结论前置、冗余假设或无共享变元拼接：

   ```powershell
   python3.14 -B -X utf8 runtime/axioms/cae_axioms.py audit-claim --axioms ProjectAxioms.lean --claim Claim.lean
   ```

2. **交互终端五文件锁定摘要（`lock-project`）**：核心公理定稿后，先将定稿公理源文件保存至课题根目录下的 `.cae/project_axioms.lean`（`lock-project` 固定读取该路径；尚未建立锁定文件时启用 `--require-lock` 返回 `LOCK_BROKEN` 与 `MISSING_PROJECT_LOCK`，已存在锁定记录时未启用 `--require-lock` 而显式传入外部 `--axioms` 草稿文件按 `UNPINNED_DRAFT` 试算，启用 `--require-lock` 且 `--axioms` 非 `.cae/project_axioms.lean` 时返回 `LOCK_BROKEN` 与 `LOCK_FINGERPRINT_MISMATCH` 且退出码为 `1`，因此正式加锁核验应省略 `--axioms` 并附加 `--require-lock`），再由研究者在真实交互终端（Teletypewriter，简称 TTY）运行 `lock-project` 完成 8 位随机挑战确认（非交互子进程调用立即返回退出码 `2`），向工作区外本机状态目录 `<state_dir>/axiom_locks/<workspace_id>.json` 写入 `.cae/project_axioms.lean`、`.cae/axiom_lock.json`、`KernelMetaAudit.lean`、`meta_audit.py` 与 `lean` 可执行文件共五项 SHA-256 锁定摘要，并记录固定 Lean 4.36.0 版本号：

   ```powershell
   New-Item -ItemType Directory -Force -Path .cae | Out-Null
   Copy-Item -LiteralPath ProjectAxioms.lean -Destination .cae/project_axioms.lean -Force
   python3.14 -B -X utf8 runtime/axioms/cae_axioms.py lock-project --project-root .
   python3.14 -B -X utf8 runtime/axioms/cae_axioms.py audit-claim --project-root . --claim proofs/ClaimMain.lean --require-lock
   ```

3. **标识符匿名化（`anonymize`，`I12`）**。核验器依据 Lean 的 `InfoTree` 与语法绑定位置，将 `Ctx` 字段和可重命名的用户声明一一改为 `Z_001`、`Z_002` 等，保留 `Ctx`、`Gamma`（或 `Γ`）、`--target` 指定的目标命题名（默认值为 `phi`，自定义命题名须传 `--target`）和 `Claim` 的保留槽位名称。

   重编译后，核验器按常量映射比较受检定义的类型与定义体，以及定理的类型；`roundtrip_verified: true` 表示这些比较通过，常规匿名化不逐项比较两份源码的诊断状态。指定 `--output-dir` 时，标准输出 JSON 回执仅省略 `anonymized_sources` 全文，仍含 `const_map` 与 `field_map` 映射供作者留档（双盲外审仅提交输出目录中的匿名 `.lean` 文件，勿附带标准输出映射回执）。

   ```powershell
   python3.14 -B -X utf8 runtime/axioms/cae_axioms.py anonymize --axioms ProjectAxioms.lean --claim Claim.lean --target phi --output-dir anon_packet
   ```

## 五、补充前提分类流向 `delta_status`（对应流程图第五区，`I10 → I11`）

提交 `Claim.delta : Ctx → Prop` 时，核验器先执行 **`T0` 有界展开语法预检（`I10`）**。传递依赖检查最多访问 512 个辅助定义，表达式最多展开 64 轮，节点数上限为 10,000。禁止直接或间接引用 `Gamma`、`Γ` 或目标命题，也不得与 `fun _ => False` 定义等价。展开后只允许 `Init` 常量、`Ctx` 及其构造子、指定消去器和字段投影，详见[形式核验规范](../template/skills/cae-axioms/references/formal-audit-spec.md)。

核验器逐层用 `whnf` 求弱头范式，按从左至右的顺序拆分顶层合取，得到 $m$ 个子句。补充前提槽位（`I11`）的作用如下。

- `cond_proof` 证明 $\forall c,\thinspace \Gamma(c) \to \delta(c) \to \phi(c)$。
- 每个 `delta_t1_i` 给出满足原前提和其余子句、但使目标命题为假的非退化反模型。`delta_t2` 给出原前提与全部补充子句的非退化联合相容模型。
- `delta_t3` 给出满足原前提与目标但不满足补充前提的非退化模型，`delta_nec` 则证明 $\forall c,\thinspace \Gamma(c) \to \phi(c) \to \delta(c)$；两者均须配合有效的条件蕴涵证明 `cond_proof`（连同 `T0`、`delta_t1_1..m` 与 `delta_t2`）方可分别确立严格充分或前提下充要等价。

未提交补充前提，或命题诊断在优先级 `0a`、`0b`、`1` 已终止时，`delta_status` 为 `null`。其他情况下按以下四类报告。

- `STRICT_SUFFICIENT`：通过 `T0`、`cond_proof`、全部合取子句逐项不可删减反例 `delta_t1_1..m`、联合相容正例 `delta_t2` 以及严格性反例 `delta_t3`（证明在 `Gamma` 下 `Claim.delta` 严格强于 `phi`）；
- `EQUIVALENT_MOD_GAMMA`：通过 `T0`、`cond_proof`、全部 `delta_t1_1..m`、`delta_t2` 以及前提下必要性证明 `delta_nec`（证明在 `Gamma` 下 `Claim.delta` 与 `phi` 互推等价）；
- `UNWITNESSED`：通过 `T0` 与 `cond_proof`，但 `delta_t1_1..m`、`delta_t2` 及 `delta_t3` 或 `delta_nec` 分类模型或必要性见证尚未齐备，须在回执 `echoed_definitions.delta_expanded` 中人工核查展开式是否内联目标命题；
- `REJECTED`：`T0` 语法预检未通过（引用 `Gamma` 或目标符号、含未获允许的常量、超过检查或展开上限或定义恒假），或缺少有效的条件推导 `cond_proof`。

## 六、自检、课题基准文件检查与流程图导出

| 核查任务 | 命令示例 |
| --- | --- |
| 核验 `KernelMetaAudit.lean` 在 Lean 4.36.0 下无错误编译自检及规范状态枚举一致性 | `python3.14 -B -X utf8 runtime/axioms/cae_axioms.py verify` |
| 运行 23 组正反向测试夹具、标识符匿名化往返重编与伪造 `.olean` 隔离重编拦截校验 | `python3.14 -B -X utf8 runtime/axioms/cae_axioms.py audit-lean --run-lean` |
| 核验课题 `.cae/project_anchors.md` 两键头部、四节标题结构（默认新标题并整组兼容旧标题）与相对文件索引 | `python3.14 -B -X utf8 runtime/axioms/cae_axioms.py audit-anchors --file .cae/project_anchors.md --repo-root .` |
| 确定性导出零外链静态核验流程可缩放矢量图形（Scalable Vector Graphics，简称 SVG）图件；传入 `--check` 时在 `8 MiB` 读取上限内忽略 UTF-8 BOM 并统一 LF 换行符后逐字符比对 | `python3.14 -B -X utf8 runtime/axioms/cae_axioms.py export-panorama --check` |
