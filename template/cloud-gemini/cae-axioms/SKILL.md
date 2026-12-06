---
name: cae-axioms
description: >
  面向 Gemini 云端环境的按需公理审查与带类型相继式核验技能。
  在用户点名时开展推导图提取、有限模型核对、前提赤字分析与净室翻译保真审查，并保留现役案卷兼容流程。
---

# 云端公理审查技能

本技能由上游 `install.py --export-cloud-skills` 同源导出。新核采用 `frozen (0, 1) -> evolving (2M | 2E) -> project (3)` 分册结构，`axiom_gate.py` 继续提供现役状态机、ROM、组合账本和净室复演的兼容入口。仅在用户明确点名时启用。

## 一、按需加载资源

调用 `get_skill_resources` 将所需分册和脚本加载至 `skills/user/cae-axioms/`。纯数学问题从第 0、1 层开始，连续介质问题按适用前提加载第 2M 层，实验确认、文本评议和反身协作问题按需加载第 2E 层。

| 资源 | 主要内容 |
| --- | --- |
| `references/layer0-sequent-kernel.md` | 显式语境、类型守卫、保守定义、端口复合和前提赤字 |
| `references/layer1-math-computation.md` | 测度、弱收支、极限、子空间与有限计算条件 |
| `references/layer2m-rational-mechanics.md` | 正测度收支、界面平衡、时空群和显式耗散 |
| `references/layer2e-epistemology-reflexive.md` | 观测中介、外部确认、代理比较与表征边界 |
| `references/layer-citations.md` | 经典教材和原始文献定位 |
| `scripts/axiom_kernel.py` 与 `scripts/_axiom_lib/` | 新核入口、推导图处理和有限模型求值 |
| `scripts/axiom_gate.py` | 现役案卷、ROM、`portfolio` 和 `packet_replay` 兼容流程 |

导出包同时提供 `SequentCore`、`MathSignatures`、`MechanicsSignatures`、`EpistemicSignatures` 四份标准签名库、四份既有兼容骨架与 `KernelAudit.lean` 审计驱动（共九份）。Lean 源码以 `.lean.txt` 保存，由 `restore_lean_files.py` 核对清单后还原。

## 二、新核的执行和证据范围

新核不运行项目提供的 Python 脚本。有限解释与反例以声明数据提交，由受信内核独立求值。目标反例须满足原声明前提并使目标结论为假。仅有中间步骤反例时记录 `REFUTED_DEPENDENCY`，说明推导依赖失效，最终命题本身的真假仍须独立证据。

正向有限模型证据使用顶层 `finite_model` 和 `proof.kind=finite_model`，论域、运算表及类型须完整核验。`VERIFIED_IN_FINITE_MODEL` 附解释摘要，仅覆盖该有限解释。单模型成立不能升格为未限制论域的全称结论，未找到反例也不能补足尚未证明的推导边或开放前提。

项目 Lean 证明由明确的文件和定理名指认。回本机核验时，从待证相继式生成期望类型，让指名定理接受该类型约束，并实际编译和审计生成的绑定见证。只有这一证据链完成后，才计入项目对象证明。标准签名库本身的编译回执只覆盖该库。

云端离线结构检查按实际回执记录 `GRAPH_TYPECHECKED_UNCOMPILED`。需要本机 Lean 的项目证明义务保持未验证，`KERNEL_VERIFIED` 须由针对目标相继式的实际证明支持。现役兼容状态机的离线终态与复演升格规则沿用其原有验收条件。

## 三、操作流程

1. 核对生效前提、目标和适用域。对比方案时，将共享前提与各方案新增条件分开列出。
2. 提取推导图，显式登记类型、量词范围、定义域守卫和开放前提。提交有限解释时保留其论域及求值范围。
3. 还原 Lean 源码，执行静态检查和前提赤字分析。含项目 Lean 证明的完整核验交由具备所需编译环境的本机执行。
4. 导出无自评保真包，交由独立 `invoke_subagent` 核对原文与推导图。主会话回读原文，核实是否遗漏条件、扩大范围或补入未经声明的假设。

```bash
python3 -B -X utf8 skills/user/cae-axioms/scripts/restore_lean_files.py
AXIOM_KERNEL="skills/user/cae-axioms/scripts/axiom_kernel.py"

python3 -B -X utf8 "$AXIOM_KERNEL" check-lean
python3 -B -X utf8 "$AXIOM_KERNEL" check --ir "<推导图IR.json>" --project-root "<沙箱项目目录>" --output-md "<核验报告.md>"
python3 -B -X utf8 "$AXIOM_KERNEL" export-faithfulness-packet --ir "<推导图IR.json>" --project-root "<沙箱项目目录>" --output-dir "<净室保真包目录>"
```

## 四、兼容案卷与云端交接

现有 `axiom_gate.py` 案卷继续使用 `core` 或 `cae` 关口、ROM 四项判据、`portfolio-*` 和 `verify-replay`。状态标签、见证新鲜度和净室票据按原有流程核验。旧入口的显式探针授权属于其兼容契约，新核不消费项目可执行探针。

结构检查、有限模型结果、项目证明和外部实测分别汇报。云端持久化技能时按导出清单保留 `.lean.txt`，清理还原产生的临时 `.lean`。工件写回与本机合入按云端接力技能执行。
