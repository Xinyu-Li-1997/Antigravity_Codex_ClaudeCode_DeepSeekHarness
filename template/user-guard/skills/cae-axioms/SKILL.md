---
name: cae-axioms
description: >
  面向形式逻辑、科学计算与理性力学建模的按需公理审查技能。
  提供带类型相继式核验、有限模型独立求值、项目 Lean 证明绑定与现役状态机兼容流程。
  仅在用户明确点名调用时按分册依赖顺序执行审查。
---

# 公理审查技能与带类型相继式核验

本技能以 `0 -> 1 -> (2M | 2E) -> 3` 公理签名分册组织新核审查，并保留现役 `axiom_gate.py` 的状态机、代理与降阶模型校验、`portfolio` 组合审查和 `packet_replay` 复演。仅在用户点名时启用，日常编码不自动触发，也不注册常驻钩子。

## 一、分册归属与适用前提

新核沿 `frozen (0, 1) -> evolving (2M | 2E) -> project (3)` 单向无环图加载分册。第 2M 层承接连续数学与力学签名，第 2E 层在经验确认、文本评议或反身协作问题中按需加载。第 3 层课题模型、反例和私有记录由用户提供，不能倒灌冻结基线。

| 层级 | 分册 | 职责 |
| --- | --- | --- |
| 第 0 层 | [layer0-sequent-kernel.md](references/layer0-sequent-kernel.md) | 显式自由变元语境、精化定义域守卫、保守定义、端口复合与前提赤字 |
| 第 1 层 | [layer1-math-computation.md](references/layer1-math-computation.md) | 测度化归、弱收支、极限换序、子流形投影、泛函与误差之间的桥接、有限计算条件 |
| 第 2M 层 | [layer2m-rational-mechanics.md](references/layer2m-rational-mechanics.md) | 正测度控制体收支、奇异界面平衡、时空对称群与显式耗散算子 |
| 第 2E 层 | [layer2e-epistemology-reflexive.md](references/layer2e-epistemology-reflexive.md) | 观测中介、校核确认分离、代理模型比较、载体错误与同源表征边界 |
| 文献索引 | [layer-citations.md](references/layer-citations.md) | 提供概念溯源与独立查证入口，文献身份不代替推导前提 |

连续实分析、分布论、非光滑正则性及自然语言提取中的外部假设，按其实际证明状态登记为 `open_premise` 或外部证据。缺失条件须在适用域和报告中保留。

## 二、新核的证据与执行契约

[axiom_kernel.py](scripts/axiom_kernel.py) 对带类型推导图执行静态检查、端口拼装和前提赤字计算。项目提供的 Python 脚本不会由新核执行。项目应提交声明式有限模型或 Lean 证明工件，核验由本机受信实现完成。

### 1. 类型、端口与前提赤字

核验自由变元声明、偏算子定义域守卫和保守定义的存在唯一性义务。展开允许的定义后，以 De Bruijn 表示核对端口的 α 等价。全称引入须满足特征变元条件。类型、算子或量词范围失配时保留 `UnbridgedGap`。

从目标结论逆向收集实际依赖的开放前提与断口，再与声明的前提集比较。存在赤字时，报告所需增补条件及降格相继式，不能把待证条件当作已获证明。静态拼装通过只说明已检查的图结构与类型条件满足。

### 2. 有限模型与反例

有限解释的论域、函数和谓词数据由项目显式给出，公式真值由本机核独立计算。正向有限模型证据使用顶层 `finite_model` 绑定和 `proof.kind=finite_model`。各论域必须非空，运算表须覆盖完整参数组合并满足类型约束。

目标反例必须在同一解释与赋值下满足原声明前提，并使目标结论为假。中间步骤有反例时记录 `REFUTED_DEPENDENCY`，说明现有推导依赖失效，不能据此断言最终命题本身为假。独立节点保持各自证据状态。

当存在已确认的反例时，命令行报告在 `countermodel_scope` 中列出开放前提与其他中间步骤，并用 `target_countermodel_found` 标明是否找到了目标反模型。例如，给定声明前提 `P`，即使某次赋值使 `P` 为假，也不能由此反驳 `P ⊢ P`。该赋值未满足前提。依赖诊断照常保留，未找到目标反模型不能单独确立目标为真。

单一有限解释中的成立结果不能验证未限制论域的全称结论。`VERIFIED_IN_FINITE_MODEL` 限于声明的完整有限解释，报告附 `scope=declared_finite_model` 和 `model_sha256`。项目脚本自报成功、未找到反例或枚举部分取值，均不扩大该范围。

### 3. 项目 Lean 证明绑定

项目证明使用 `lean_file` 工件，指定项目文件及精确定理名。命名空间内的定理使用完全限定名，根命名空间定理使用其实际根名。内置标准签名库的元定理不能充当项目专属 `object_proof`。

新核从待证相继式生成期望类型，再以该类型接受指名定理。只有生成的绑定见证及项目证明实际通过 Lean 编译和现役真内核审计，才能消除对应证明义务。仅找到定理名称、编译标准签名库或接收项目自报的类型描述，均不构成该绑定证明。

未执行 `--run-lean` 时，含项目 `object_proof` 的证明义务记入 `UNVERIFIED_OBJECT_PROOF`（总体结论为 `PREMISE_DEFICIT_DETERMINED`）；无待证赤字且无需对象证明编译的推导图记录为 `GRAPH_TYPECHECKED_UNCOMPILED`。只有针对目标相继式的对象证明经实际编译和真内核审计确认后，才能给出 `KERNEL_VERIFIED`，其范围仍受明确前提和语境约束。

### 4. 标准签名库与翻译保真

| 组件 | 归属 |
| --- | --- |
| [axiom_kernel.py](scripts/axiom_kernel.py) | 推导图核验、有限模型求值、项目证明绑定与前提赤字报告 |
| [SequentCore.lean](lean/SequentCore.lean) | 带语境相继式、代换、精化守卫、保守定义和反模型传递签名 |
| [MathSignatures.lean](lean/MathSignatures.lean) | 度量桥接、极限与子空间边界等数学签名 |
| [MechanicsSignatures.lean](lean/MechanicsSignatures.lean) | 正测度收支、交换对消、相变界面与显式耗散签名 |
| [EpistemicSignatures.lean](lean/EpistemicSignatures.lean) | 表征纤维、归因边界和条件化证书签名 |

`export-faithfulness-packet` 导出供独立审查使用的原文与推导图材料。导出要求步骤标识唯一、目标指向已有步骤、声明的原文均可读取。清单最后写出。缺少有效清单的目录不可用于审读。导包成功仅表示材料已生成，须另用 `check` 核验推导。`--output-md` 指向独立的报告路径，不得与输入推导图重合或使用硬链接。

净室审查核对遗漏条件、量词范围扩大和擅自补充假设等翻译问题。该审查与本机公式求值、Lean 编译分别记录证据，不能相互代替。

## 三、现役状态机与复演兼容

[axiom_gate.py](scripts/axiom_gate.py) 继续服务现有案卷，保留 `--profile core` 的 `L0–L3` 和 `--profile cae` 的 `S0–S4`。已有 `init`、`advance`、`resolve`、`report`、`feedback`、`portfolio-*`、`export-packet` 与 `verify-replay` 流程继续按现役契约验收。

代理与降阶模型的 S4 校验仍要求强经典基线、全周期成本、在线复杂度解耦和子空间覆盖证据。`online_complexity_decoupled`、`subspace_coverage_verified` 缺省或置空时不能通过对应关口，肯定声明须附对应客观见证。载体传播、本体模态一致性和组合账本的依赖关系继续接受既有校验。

状态机案卷的三档对外终态仍为 `STRUCTURE_PASSED`、`VERIFIED_NO_T` 和 `VERIFIED_T_ASSERTED`。命题状态达到 `PASSED_ALL_GATES`（对应 `VERIFIED_*` 终态）须经 `verify-replay` 核对代码、工件、净室票据、零改动与逐关盲判。代码或见证漂移会使既有证书失活。`non_reflexive_textual` 书面评议保留原有证据等级。Lean 模块有循环导入时，门禁返回 `CYCLIC_LEAN_IMPORT`。

`axiom_gate.py` 中 `probe_exec` 的显式授权与限域验收继续属于现役兼容流程。新核的有限模型计算使用声明数据，两者在入口和回执中分别标识。四份既有 Lean 骨架的黄金哈希锁、ROM 判据、`portfolio` 和 `packet_replay` 均保留。

## 四、命令与证据记录

将 `AXIOM_KERNEL` 和 `AXIOM_GATE` 分别指向已安装的同名入口。新核的静态检查、项目证明编译与保真包导出可按以下方式调用。

```powershell
python -B -X utf8 "$AXIOM_KERNEL" check-lean
python -B -X utf8 "$AXIOM_KERNEL" check --ir "<推导图IR.json>" --project-root "<项目根目录>" --output-md "<核验报告.md>"
python -B -X utf8 "$AXIOM_KERNEL" check --ir "<推导图IR.json>" --project-root "<项目根目录>" --run-lean --output-md "<编译核验报告.md>"
python -B -X utf8 "$AXIOM_KERNEL" export-faithfulness-packet --ir "<推导图IR.json>" --project-root "<项目根目录>" --output-dir "<净室保真包目录>"

python -B -X utf8 "$AXIOM_GATE" check-lean --profile cae --run-lean
python -B -X utf8 "$AXIOM_GATE" report --case "<现役审查单.json>" --output-md "<审计报告.md>" --readonly
python -B -X utf8 "$AXIOM_GATE" portfolio-check --portfolio "<组合记录.json>" --project-root "<项目根目录>"
```

每次交付分别记录结构检查、有限解释求值、对象证明编译和外部确认的结果。证明一个条件相继式，并不自动证明其前提适用于实际工程对象。对物理目标的正向断言仍须保留适用域、桥接前提及实测证据。

Windows 主机经 WSL2 调用 Lean 时另加 `--wsl-lean`。发行版按以下顺序选择：若设置环境变量 `CAE_AXIOMS_WSL_DISTRO` 则严格使用该发行版（未安装即报错）；否则使用系统默认发行版；若默认发行版属于 `docker-desktop`、`rancher-desktop` 或 `podman` 等容器工具，则改用首个非容器发行版。Lean 定位与版本、标准库路径读取合并为一次 WSL 调用，实际使用的发行版、探测耗时与失败分类写入报告的 `lean_compiler` 字段。探测超时记为 `LEAN_PROBE_TIMEOUT`，与 `LEAN_LIBDIR_UNAVAILABLE`（工具链本身无法给出标准库路径）分开报告；两者均判定不通过，可在负载降低后复跑。

## 五、审查前提与反哺边界

审查前的 Step 0 核对当前生效决议、适用域和被替代前提。比较方案时，分别列出共享根与各自增量。准许否决新支的条件是新支自身前提（共享根与新增量）推出矛盾；相容的新支也可被外部反例否决。若矛盾完全来自共享根，新旧两支同时失效。按第 2E 层 D3 比较边界，简约性可指导候选选择，但不能替代验算。既往不可回收工时不增加论证权重。

输出前六问依次核对：是否以权威代替推导，是否混淆载体错误与推导失效，是否擅自补入桥接条件，是否对并列约束虚构等级，是否稀释已证错误，以及是否将局部症状消除当作根冲突解除。

新反例按 `axiom_gate.py feedback` 的脱敏准入流程登记。冻结分册的修订须具严格逻辑或数学依据，演进分册及状态机变更按上游维护规则完成核验。课题记录与私有工件保留在第 3 层。
