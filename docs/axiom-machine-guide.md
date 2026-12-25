# 形式化前提核验器使用说明（cae-axioms）

本文说明 `cae-axioms` 形式化公理与推导前提核验器的适用范围、沙盒重编机制、命题诊断优先级、补充前提分级与日常命令。完整协议细节与十三项形式不变量（`I1`–`I13`）载于 [formal-audit-spec.md](../template/skills/cae-axioms/references/formal-audit-spec.md) 及[仓库首页第三节](../README.md#三形式化前提溯源构造性计算验证与技术写作规范)。

![形式化公理与推导前提核验流程图](assets/axiom-machine-panorama.svg)

## 一、输入公理、证明草稿与适用边界（对应流程图第一区，`I1, I13`）

`cae-axioms` 仅依赖固定版本 **Lean 4.36.0** 标准库 `Init`、内置核验程序 [KernelMetaAudit.lean](../template/skills/cae-axioms/lean/KernelMetaAudit.lean) 与仓库 `runtime/l0_core` 基础模块，同运行期调度模块保持零交叉导入。核验器不预置绑定特定学科的静态概念词表；研究者在课题的 `ProjectAxioms.lean`（仅允许 `import Init`）中声明上下文结构体 `Ctx`、显式前提 `Gamma` 与目标命题 `phi`，在 `Claim.lean`（仅允许导入 `Init` 与 `ProjectAxioms`）中提交推导证明、非退化模型见证或候选补充前提 `Claim.delta`。

核验器主要用于客观排查以下四类推导问题：

1. 在显式前提 `Gamma` 下，目标命题 `phi` 是否具备无额外公理依赖的推导证明（`PROVED`）或否证（`REFUTED`），前提集合 `Gamma` 自身是否存在逻辑矛盾（`PREMISES_INCONSISTENT`），或证明是否仅依赖单元素平凡域成立；
2. 当 `Gamma` 不足以推出 `phi` 时，是否同时存在非退化正向模型（$M^+$）与非退化反例模型（$M^-$）证明 `phi` 独立于 `Gamma`（`INDEPENDENT`）；
3. 候选补充前提 `Claim.delta` 是否满足已提交补充前提合取子句的逐项不可删减性、与 `Gamma` 联合相容，以及在 `Gamma` 下严格强于 `phi`（`STRICT_SUFFICIENT`）或与 `phi` 充要等价（`EQUIVALENT_MOD_GAMMA`）；
4. 双盲外审或无先验独立审查前，能否在不改变语法树逻辑语义的前提下将用户自定义符号统一替换为中性编号（`anonymize`）。

- **锁定状态 `lock_status`（`I13`）**：日常草稿核验无需创建 `.cae/` 目录，回执标记 `UNPINNED_DRAFT`；定稿公理经研究者在真实交互终端运行 `lock-project`，为 `.cae/project_axioms.lean`、`.cae/axiom_lock.json`、`KernelMetaAudit.lean`、`meta_audit.py` 与 `lean` 可执行文件生成工作区外五项 SHA-256（安全散列算法第 2 代 256 位）锁定摘要并记录固定 Lean 4.36.0 版本号后标记为 `LOCKED_VERIFIED`；若上述任一文件与锁定摘要失配则阻断并报 `LOCK_BROKEN`。公理锁定摘要与课题四节基准文件 `.cae/project_anchors.md` 完全解耦，日常更新基准文件不会影响公理锁定状态。
- **诚实建模与层间解释边界**：`Lean 4.36.0 Init` 在三大经典公理（`propext`、`Classical.choice`、`Quot.sound`）下核验抽象公理体系的逻辑相容性、演绎蕴涵有效性与已提交补充前提合取子句（`Claim.delta`）的逐项不可删减性（`delta_status`），既不内置实数完备性与微分度量空间，也不保证二进制浮点算术（IEEE 754）满足精确代数恒等式。将抽象形式结论用于具体数值算法前，须在课题自身代码库中逐条核实目标算子与数值表示满足显式前提，且经典存在性证明不替代构造性求解与逆稳定性常数检验。**严禁用缺乏目标算子与度量结构的简单离散算术贴上目标领域变量名充当结构性定理证明**。标准用法如 [formal-audit-spec.md](../template/skills/cae-axioms/references/formal-audit-spec.md) 第六节所示：在抽象非退化载体 `X : Type` 与二元关系 `R : X → X → Prop` 上检验传递性 `Gamma` 与自反性 `phi` 的独立性及已提交补充前提“对称性 ∧ 全域串行性”的合取子句逐项不可删减与严格充分性。

## 二、沙盒源码重编与三道核心核验（对应流程图第二区，`I2–I6, I8–I9`）

为防止本地陈旧编译缓存干扰、元编程绕过检查或单元素退化模型空真满足，`audit-claim` 依次执行三道检查：

1. **第一道：原生解析器与语法白名单（`I8, I9`）**：调用 Lean 4.36.0 原生解析器扫描完整 `Syntax` 语法树，拒绝 `#eval`、`#check`、`macro`、`elab`、`syntax`、`run_cmd`、`run_tac`、`by elab`、`@[...]` 编译器属性修饰、项级 `set_option` 以及任何自定义 `axiom`、`opaque`、`partial` 或 `unsafe` 声明。
2. **第二道：上下文结构体 `Ctx` 字段限制与非退化约束 `ND(c)`（`I2, I3, I4`）**：要求 `Ctx` 为单构造子非递归结构体，禁止新声明自定义归纳类型，禁止在 `Ctx` 字段中使用 `Subtype`、`PSigma`、`Sigma`、`PLift`、`ULift`、隐式类型类实例或 `Sort 0` 证明项字段夹带预设假设；对每个未显式豁免的类型载体字段自动生成至少含两个相异元素的约束（$\exists a, b : c.X,\, a \neq b$），对非零元关系谓词字段自动生成正负双向可满足约束。
3. **第三道：独立沙盒重编与内核签名复核（`I5, I6`）**：忽略工作区既有 `.olean` 缓存，将 `ProjectAxioms.lean` 与 `Claim.lean` 复制至全新独立临时目录从纯源码重编，随后加载编译环境以 `trustLevel = 0` 执行 `Kernel.Environment.replay`，由 `Lean.collectAxioms` 校验传递公理闭包仅含三项标准经典公理，并由核验器独立构造期望定理类型签名提交内核 `addDeclCore` 复核。

## 三、命题诊断结论 `claim_status`（对应流程图第三区，`I7` 矛盾阻断优先序）

`audit-claim` 按矛盾阻断优先序从 `0a` 至 `6` 裁定命题诊断结论 `claim_status`（在采信任何推导证明前先行阻断环境失配与矛盾前提，防止由矛盾前提推出任意结论）：

| 优先级 | `claim_status` | 判定条件与含义 |
| --- | --- | --- |
| `0a` | `KERNEL_ALARM` | 目标证明伴反例模型（`proved` 伴 $M^-$ 或 `delta_t1_i`）、目标否证伴正例模型（`refuted` 伴 $M^+$、`delta_t3` 或 `cond_proof` $\wedge$ `delta_t2`）、矛盾前提（`inconsistent` 或 `proved` $\wedge$ `refuted`）伴任意存在性模型，或必要性 `delta_nec` 与严格性 `delta_t3` 同时证出（各补充前提槽位定义见第五节），触发最高级内核警报 |
| `0b` | `LOCK_BROKEN` | 语法白名单、`Ctx` 字段类型、经典公理闭包、期望槽位签名、内核重放、Lean 4.36.0 版本或工作区外五文件锁定摘要任一校验未通过 |
| `1` | `PREMISES_INCONSISTENT` | 证出 `Claim.inconsistent`（$\forall c,\, \neg \Gamma(c)$），或同时证出 `proved` 与 `refuted`（且无存在性模型） |
| `2a` | `PROVED` 或 `REFUTED` | 证出目标蕴涵 `proved`（判 `PROVED`）或证出目标否定 `refuted`（判 `REFUTED`），且具备满足 `ND(c)` $\wedge$ `Gamma(c)` 的非退化前提相容模型见证 |
| `2b` | `PROVED_RELATIVE` 或 `REFUTED_RELATIVE` | 证出蕴涵（判 `PROVED_RELATIVE`）或否证（判 `REFUTED_RELATIVE`）但未附显式非退化模型，课题处于 `LOCKED_VERIFIED` 且显式声明 `assume_consistent: true` |
| `3` | `INDEPENDENT` | 同时具备满足 `ND(c)` 的正向模型 `model_pos`（$\Gamma \wedge \phi$）与反例模型 `model_neg`（$\Gamma \wedge \neg\phi$），证明原前提不足以推出亦不足以否证目标命题 |
| `4` | `NOT_ENTAILED` 或 `NOT_REFUTED` | 仅具备非退化反例模型 `model_neg`（判 `NOT_ENTAILED`，排除蕴涵），或仅具备非退化正向模型 `model_pos`（判 `NOT_REFUTED`，排除否证） |
| `6` | `OPEN` | 已通过语法与结构体类型校验，但尚未提供足以判定上述状态的证明或模型槽位；仅提交蕴涵 `proved` 或否证 `refuted` 而缺少满足 `ND(c)` $\wedge$ `Gamma(c)` 的相容模型见证、且未处于启用 `assume_consistent: true` 的 `LOCKED_VERIFIED` 状态时，为防止矛盾前提空真满足亦保持 `OPEN`（优先级 5 历史预留未启用） |

## 四、标识符一对一匿名化与回执定义人工复核（对应流程图第四区，`I12`）

1. **免配置草稿核验与回执定义人工终审**：日常探索直接传入两份 `.lean` 源文件即可完成沙盒重编与优先级诊断；回执在 `echoed_definitions` 字段原样回显 `Ctx`、`Gamma`、`phi` 与展开后的 `delta_expanded` 源码定义，供研究者与隔离只读审查角色人工排查结论前置、冗余假设或无共享变元拼接：

   ```powershell
   python3.14 -B -X utf8 runtime/axioms/cae_axioms.py audit-claim --axioms ProjectAxioms.lean --claim Claim.lean
   ```

2. **交互终端五文件锁定摘要（`lock-project`）**：核心公理定稿后，由研究者在真实交互终端（Teletypewriter，简称 TTY）运行 `lock-project` 完成 8 位随机挑战确认（非交互子进程调用立即返回退出码 `2`），向工作区外本机状态目录 `<state_dir>/axiom_locks/<workspace_id>.json` 写入 `.cae/project_axioms.lean`、`.cae/axiom_lock.json`、`KernelMetaAudit.lean`、`meta_audit.py` 与 `lean` 可执行文件共五项 SHA-256 锁定摘要，并记录固定 Lean 4.36.0 版本号：

   ```powershell
   python3.14 -B -X utf8 runtime/axioms/cae_axioms.py lock-project --project-root .
   python3.14 -B -X utf8 runtime/axioms/cae_axioms.py audit-claim --project-root . --claim proofs/ClaimMain.lean --require-lock
   ```

3. **语法树级标识符一对一匿名化（`anonymize, I12`）**：基于编译期修饰信息树（`InfoTree`）与内核表达式语法树，将全部非 `Init` 用户常量、结构体名与字段名一对一重命名为 `Z_001`、`Z_002` 等中性标识符，并在全新临时沙盒内重编译与双向重新执行核验，确认匿名化前后逻辑语义与诊断状态完全一致：

   ```powershell
   python3.14 -B -X utf8 runtime/axioms/cae_axioms.py anonymize --axioms ProjectAxioms.lean --claim Claim.lean --output-dir anon_packet
   ```

## 五、补充前提分类流向 `delta_status`（对应流程图第五区，`I10 → I11`）

在非 `0a`、`0b`、`1` 状态下，若 `Claim.lean` 提交了候选补充前提 `Claim.delta : Ctx → Prop`（顶层合取拆分为 $m$ 个子句 $\delta_1 \land \dots \land \delta_m$），核验器先执行 **`T0` 有界展开语法防卫预筛（`I10`）**——最多 64 轮定义展开（语法树节点上限 `10,000`），要求展开过程与终点均不直接或间接引用 `Gamma`（或 `Γ`）与目标命题符号、仅含 `Init` 标准库常量与 `Ctx` 投影、且不与 `fun _ => False` 定义恒假等价——再核验以下补充前提槽位（`I11`）：`Claim.cond_proof`（条件推导 $\forall c,\, \Gamma(c) \to \delta(c) \to \phi(c)$）、`Claim.delta_t1_1`..`Claim.delta_t1_m`（删去第 $i$ 个子句 $\delta_i$ 时使 $\Gamma$ 与其余子句成立而 $\neg\phi$ 成立的非退化极小性反例）、`Claim.delta_t2`（满足 `ND(c)`、$\Gamma$ 与 $\delta$ 的联合相容正例）、`Claim.delta_t3`（满足 `ND(c)`、$\Gamma$ 与 $\phi$ 但不满足 $\delta$ 的严格性反例）或 `Claim.delta_nec`（前提下必要性证明 $\forall c,\, \Gamma(c) \to \phi(c) \to \delta(c)$），据此分流为四类 `delta_status`：

- `STRICT_SUFFICIENT`：通过 `T0`、`cond_proof`、全部合取子句逐项不可删减反例 `delta_t1_1..m`、联合相容正例 `delta_t2` 以及严格性反例 `delta_t3`（证明在 `Gamma` 下 `Claim.delta` 严格强于 `phi`）；
- `EQUIVALENT_MOD_GAMMA`：通过 `T0`、`cond_proof`、全部 `delta_t1_1..m`、`delta_t2` 以及前提下必要性证明 `delta_nec`（证明在 `Gamma` 下 `Claim.delta` 与 `phi` 互推等价）；
- `UNWITNESSED`：通过 `T0` 与 `cond_proof`，但未齐备极小性（`delta_t1_1..m`）、联合相容（`delta_t2`）以及严格性（`delta_t3`）或必要性（`delta_nec`）见证，尚未由模型见证排除语义内联改写，必须在回执 `echoed_definitions.delta_expanded` 中人工核查展开式；
- `REJECTED`：`T0` 语法预筛未通过（引用 `Gamma` 或目标符号、含外部常量、展开超过 `10,000` 节点或定义恒假），或缺少有效的条件推导 `cond_proof`。

## 六、自检、课题基准文件检查与流程图导出

| 核查任务 | 命令示例 |
| --- | --- |
| 核验 `KernelMetaAudit.lean` 在 Lean 4.36.0 下无错误编译自检及规范状态枚举一致性 | `python3.14 -B -X utf8 runtime/axioms/cae_axioms.py verify` |
| 运行正反向测试夹具套件、标识符匿名化往返重编与伪造 `.olean` 隔离重编拦截校验 | `python3.14 -B -X utf8 runtime/axioms/cae_axioms.py audit-lean --run-lean` |
| 核验课题 `.cae/project_anchors.md` 两键头部、四节标题结构（默认新标题并整组兼容旧标题）与相对文件索引 | `python3.14 -B -X utf8 runtime/axioms/cae_axioms.py audit-anchors --file .cae/project_anchors.md --repo-root .` |
| 确定性导出或核对零外链静态核验流程可缩放矢量图形（Scalable Vector Graphics，简称 SVG）图件 | `python3.14 -B -X utf8 runtime/axioms/cae_axioms.py export-panorama --check` |
