---
name: cae-axioms
description: >-
  基于 Lean 4.36.0 Init 与 KernelMetaAudit.lean 的零领域词典形式化公理及推导前提核验技能，对 ProjectAxioms.lean 与 Claim.lean 执行独立沙盒重编、非退化模型校验、矛盾阻断命题诊断与已提交补充子句逐项不可删减性分级、标识符匿名化、公理锁定及 `.cae/project_anchors.md` 四节检查。仅在形式化核验或更新课题基准文件时加载；非形式化任务勿加载。
---

# 形式化公理与推导前提核验技能（cae-axioms）

本技能提供基于固定版本 **Lean 4.36.0** 标准库 `Init` 与内置核验模块 `lean/KernelMetaAudit.lean` 的零领域词典形式化公理及推导前提核验工具，同时配套课题四节基准文件（`.cae/project_anchors.md`）结构检查器。核验器不预置特定学科的静态概念词表；研究者在 `ProjectAxioms.lean` 中定义受限上下文结构体 `Ctx`、显式前提 `Gamma` 与目标命题 `phi`，在 `Claim.lean` 中提交推导证明、非退化模型或候选补充前提 `Claim.delta`，由 Lean 内核重放与矛盾阻断优先序客观判定相容性、蕴涵有效性、独立性以及已提交补充前提合取子句的逐项不可删减性。完整协议与十三项核验不变量（`I1`–`I13`）见 [formal-audit-spec.md](references/formal-audit-spec.md)。

## 适用边界与三项核心核验机制

- **适用定位、诚实建模与层间解释边界**：`Lean 4.36.0 Init` 在经典逻辑（含 `propext`、`Classical.choice`、`Quot.sound`）下核验抽象公理体系的逻辑相容性、载体与关系的非退化可满足性、演绎蕴涵有效性以及已提交补充前提合取子句（`Claim.delta`）的逐项不可删减性（`delta_status`）。`Init` 既不内置实数完备性与微分度量空间，也不保证二进制浮点算术（IEEE 754）满足精确代数恒等式；将抽象形式结论用于具体数值算法前，须在课题自身代码库中逐条核实目标算子与数值表示满足显式前提，且经典存在性证明不替代构造性求解与逆稳定性常数检验。**严禁用缺乏目标算子与度量结构的简单离散算术贴上目标领域变量名充当结构性定理证明**。
- **独立沙盒源码重编与原生语法白名单**：`audit-claim` 每次均将输入 `.lean` 源码复制至全新独立临时目录重编 `.olean`，忽略工作区既有编译缓存；编译前调用 Lean 4.36.0 原生解析器扫描完整语法树，拦截 `#eval`、宏与语法扩展、`run_cmd`、`run_tac`、`@[...]` 属性修饰、命令级与项级 `set_option`、自定义归纳类型与额外公理，仅允许三大标准经典公理 `propext`、`Classical.choice` 与 `Quot.sound`。
- **上下文结构体 `Ctx` 字段限制与非退化模型约束 `ND(c)`**：禁止在 `Ctx` 字段中夹带 `Subtype`、`PSigma`、`Sigma`、`PLift`、`ULift`、隐式类型类实例或 `Sort 0` 证明项字段；对未声明豁免的抽象载体字段自动生成至少含两个相异元素的约束（`∃ a b : c.X, a ≠ b`），对未豁免的非零元关系谓词自动生成正负双向可满足约束，由核验器自行构造期望类型提交内核 `addDeclCore` 复核，签名失配诊断按存在性见证体的显式顶层 `And` 合取依次核验关系双向非退化与载体二元非退化子句。
- **免加锁草稿核验与工作区外五文件锁定摘要分离**：
  - 日常推导可直接传入 `--axioms <path> --claim <path>`，无需创建 `.cae/` 目录，回执标记 `lock_status: "UNPINNED_DRAFT"` 并原样回显 `Ctx`、`Gamma`、`phi` 与 `delta` 源码定义供核对。探索阶段鼓励利用未锁定草稿（`UNPINNED_DRAFT`）中的辅助引理以及 `T0` 有界展开配合 `cond_proof` 检视并验证候选猜想；定稿签发须严格回到工作区外锁定公理与内核 `trustLevel = 0` 重放核验。
  - 公理定稿需封版锁定时，由研究者在真实交互终端（Teletypewriter，简称 TTY）运行 `lock-project` 完成 8 位随机挑战确认（非交互调用立即返回退出码 `2`），向工作区外状态目录写入公理与工具链五文件安全散列算法（SHA-256）锁定摘要；尚未建立锁定文件时若传入 `--require-lock`，核验器拒绝通过并返回 `MISSING_PROJECT_LOCK`。课题基准文档 `.cae/project_anchors.md` 与公理锁定摘要完全解耦，日常更新基准文档不会影响公理锁定状态。

## 命题诊断结论（`claim_status`）与补充前提分级（`delta_status`）

`audit-claim` 按矛盾阻断优先序从高到低裁定 `claim_status`（先行拦截环境失配与自相矛盾的前提集合，防止由矛盾前提推出任意结论）：

| 优先级 | `claim_status` | 含义与判定条件 |
| --- | --- | --- |
| `0a` | `KERNEL_ALARM` | 目标证明伴反例模型（`proved` 伴 $M^-$ 或 `delta_t1_i`）、目标否证伴正例模型（`refuted` 伴 $M^+$、`delta_t3` 或 `cond_proof ∧ delta_t2`）、矛盾前提（`inconsistent` 或 `proved ∧ refuted`）伴任意存在性模型，或必要性 `delta_nec` 与严格性 `delta_t3` 同时成立，触发最高级内核警报 |
| `0b` | `LOCK_BROKEN` | 语法白名单、`Ctx` 字段类型、经典公理闭包、槽位签名、内核重放、Lean 版本或工作区外五文件锁定摘要（含未建锁时传入 `--require-lock` 返回 `MISSING_PROJECT_LOCK`）任一未通过 |
| `1` | `PREMISES_INCONSISTENT` | 证出前提不可满足 `inconsistent`，或同时证出 `proved` 与 `refuted`（且无存在性模型） |
| `2a` | `PROVED` 或 `REFUTED` | 证出 `proved`（判 `PROVED`）或证出 `refuted`（判 `REFUTED`），且具备满足 `ND(c)` 与 `Gamma(c)` 的非退化前提相容模型 |
| `2b` | `PROVED_RELATIVE` 或 `REFUTED_RELATIVE` | 证出蕴涵（判 `PROVED_RELATIVE`）或否证（判 `REFUTED_RELATIVE`）但未提交显式模型，处于 `LOCKED_VERIFIED` 且显式声明 `assume_consistent: true` |
| `3` | `INDEPENDENT` | 同时具备满足 `ND(c)` 和 `Gamma(c)` 的正模型 $M^+$ 与反模型 $M^-$。正模型使目标成立，反模型使目标不成立。两者可由已核验槽位导出 |
| `4` | `NOT_ENTAILED` 或 `NOT_REFUTED` | 只有反模型时判为 `NOT_ENTAILED`，只有正模型时判为 `NOT_REFUTED` |
| `6` | `OPEN` | 尚未提交足以判定上述结论的形式化证明或模型见证（含仅证出蕴涵或否证但缺少满足 `ND(c) ∧ Gamma(c)` 的相容模型且未启用已加锁 `assume_consistent: true` 的情形，为防矛盾前提空真满足仍保持 `OPEN`；优先级 5 历史预留未启用） |

`model_pos` 直接给出正模型，也可由 `cond_proof` 和 `delta_t2` 联合导出。`model_neg` 或任一有效的 `delta_t1_i` 给出反模型。因此在没有更高优先级结论时，仅凭 `cond_proof`、`delta_t2` 和一个有效的 `delta_t1_i` 即可判为 `INDEPENDENT`。`delta_t3` 单独计入相容性与矛盾检查，不单独计入正模型标志。

当原前提不足以推出目标命题时，可在 `Claim.lean` 中提交候选补充前提 `Claim.delta : Ctx → Prop`（顶层合取拆分为 $m$ 个子句 $\delta_1 \land \dots \land \delta_m$）。核验器按下列五项条件核查补充前提。
1. **`T0` 有界展开语法预检**。传递依赖检查最多访问 512 个辅助定义，表达式最多展开 64 轮，节点数上限为 10,000。禁止直接或间接引用 `Gamma`、`Γ` 或目标命题。展开后仅允许 `Init` 常量、`Ctx`、构造子 `Ctx.mk`、消去器 `Ctx.rec`、`Ctx.casesOn`、`Ctx.recOn` 及字段投影。补充前提不得与 `fun _ => False` 定义等价。
2. **`Claim.cond_proof`（补充推导证明）**：证明 `∀ (c : Ctx), Gamma c → Claim.delta c → phi c`。
3. **`Claim.delta_t1_1` .. `Claim.delta_t1_m`（逐项极小性反例）**：对第 $i$ 个合取子句 $\delta_i$，构造满足 `ND(c)`、`Gamma` 及除 $\delta_i$ 外其余补充子句、但使 `¬ phi c` 成立的非退化反例模型，证明每一项补充子句均不可删减。
4. **`Claim.delta_t2`（联合相容见证）**：构造同时满足 `ND(c)`、`Gamma` 与 `Claim.delta` 的非退化模型，确认补充前提与原前提联合相容。
5. **`Claim.delta_t3`（严格充分见证）或 `Claim.delta_nec`（前提下必要性证明）**：`delta_t3` 构造满足 `ND(c)`、`Gamma` 与 `phi` 但不满足 `Claim.delta` 的非退化模型，结合已通过的 `cond_proof` 共同证明 `Claim.delta` 在 `Gamma` 下严格强于 `phi`；`delta_nec` 证明 `∀ (c : Ctx), Gamma c → phi c → Claim.delta c`，结合已通过的 `cond_proof` 共同确立 `Claim.delta` 与 `phi` 在 `Gamma` 下充要等价。

未提交补充前提或命题诊断在优先级 `0a`、`0b`、`1` 终止时，`delta_status` 为 `null`。其余情况分为四类。
- `STRICT_SUFFICIENT`：通过 `T0`、`cond_proof`、全部 `delta_t1_1..m`、`delta_t2` 与 `delta_t3`；
- `EQUIVALENT_MOD_GAMMA`：通过 `T0`、`cond_proof`、全部 `delta_t1_1..m`、`delta_t2` 与 `delta_nec`；
- `UNWITNESSED`：通过 `T0` 与 `cond_proof`，但未同时齐备全部 `delta_t1_1..m`、`delta_t2` 以及 `delta_t3` 或 `delta_nec` 之一，必须在回执 `echoed_definitions.delta_expanded` 中人工逐项核查展开式是否存在结论改写或冗余假设；
- `REJECTED`：`T0` 预检未通过，或缺少有效的 `cond_proof`。

## 中性抽象二元关系核验示例

以下经 Lean 4.36.0 实机核验的最小示例考察非退化载体 `X` 上的二元关系 `R`：仅凭传递性 `Gamma` 无法推出自反性 `phi`（在 `Bool` 上由相等关系与单点关系证出 `INDEPENDENT`）；补充“对称性 ∧ 全域串行性”作为 `Claim.delta` 后可推出自反性，并可由四个 `Bool` 上的非退化关系模型完整证出逐项极小、联合相容与严格充分（`STRICT_SUFFICIENT`，完整可编译见证源码见 [formal-audit-spec.md](references/formal-audit-spec.md) 第六节）：

```lean
-- ProjectAxioms.lean
import Init

structure Ctx where
  X : Type
  R : X → X → Prop

def Gamma (c : Ctx) : Prop :=
  ∀ (x y z : c.X), c.R x y → c.R y z → c.R x z

def phi (c : Ctx) : Prop :=
  ∀ (x : c.X), c.R x x
```

```lean
-- Claim.lean 核心补充前提与条件推导节选（完整 ND(c) 与 delta_t1_1..m、delta_t2、delta_t3 模型见证见 references/formal-audit-spec.md）
import Init
import ProjectAxioms

namespace Claim

def delta (c : Ctx) : Prop :=
  (∀ (x y : c.X), c.R x y → c.R y x) ∧ (∀ (x : c.X), ∃ (y : c.X), c.R x y)

theorem cond_proof : ∀ (c : Ctx), Gamma c → Claim.delta c → phi c := by
  intro c h_trans ⟨h_symm, h_ser⟩ x
  obtain ⟨y, hxy⟩ := h_ser x
  exact h_trans x y x hxy (h_symm x y hxy)

end Claim
```

## 命令行调用入口

```{{SHELL}}
# 1. 核验 KernelMetaAudit.lean 在 Lean 4.36.0 下无错误编译自检及规范文档状态枚举一致性
{{AXIOMS_CMD}} verify

# 2. 夹具不随技能分发。在源码仓库根目录执行下列命令，使用已安装的技能时须指定夹具目录。
python3.14 -B -X utf8 runtime/axioms/cae_axioms.py audit-lean --run-lean
# 使用已安装的技能时，改用以下命令并替换路径占位符。
{{AXIOMS_CMD}} audit-lean --fixtures-dir "<源码仓库>/tests/fixtures/axioms" --run-lean

# 3. 免配置一步核验形式化草稿（无需预建 .cae/ 目录，自动回显 Ctx、Gamma、phi 与 delta 源码）
{{AXIOMS_CMD}} audit-claim --axioms ProjectAxioms.lean --claim Claim.lean

# 4. 研究者在真实交互终端（TTY）经 8 位随机挑战生成工作区外五文件锁定摘要，并执行加锁核验
{{AXIOMS_CMD}} lock-project --project-root .
{{AXIOMS_CMD}} audit-claim --project-root . --claim proofs/ClaimMain.lean --require-lock

# 5. 匿名化 Ctx 字段与非保留声明，保留 Ctx、Gamma、目标命题和保留槽位名称。重编译后按映射核对定义与定理类型，不逐项比较诊断状态。
{{AXIOMS_CMD}} anonymize --axioms ProjectAxioms.lean --claim Claim.lean --output-dir anon_packet

# 6. 核验课题基准文件 .cae/project_anchors.md 四节结构与相对文件索引，或导出静态核验流程可缩放矢量图形（Scalable Vector Graphics，简称 SVG）图
{{AXIOMS_CMD}} audit-anchors --file .cae/project_anchors.md --repo-root .
{{AXIOMS_CMD}} export-panorama --output .cae/axiom-machine-panorama.svg
```

## 课题基准文件（`.cae/project_anchors.md`）按需更新规程

平时不自动改写课题基准文件，也不注册常驻钩子。仅当用户明确要求整理或更新 `.cae/project_anchors.md` 时按三步执行：

1. **固定时间窗会话记录核查**：可选配合历史检索技能按 `sync -> status -> since` 查阅本课题近期建模决定与验证记录：
   ```{{SHELL}}
   {{HISTORY_CMD}} sync
   {{HISTORY_CMD}} status
   {{HISTORY_CMD}} since --after 2026-12-01T00:00:00Z --until 2026-12-25T00:00:00Z --cwd . --with-user-turns --limit 30
   ```
   推进 `last_reorganized_at` 前，须在启动 `sync` 前先固定带时区查询截止时刻（若已先运行 `sync`，则取早于该次 `sync` 启动的时刻），随后确认 `sync` 返回 `status: "ok"` 且 `issues` 为空对象 `{}`，再通过 `status` 确认 `local_capture_ok` 与 `local_index_ok` 均为 `true`、`cloud_sync_status` 为 `ok` 或纯本机模式的 `unconfigured`、且 `warnings` 为空对象 `{}`。固定时间窗和筛选条件，传入上一页的 `next_cursor` 遍历会话摘要。各页须返回 `status: ok`，末页 `next_cursor` 为 `null` 且 `omitted_sessions` 为 0。逐个检查会话的 `omitted_turns` 和 `truncated`，回查归档正文核实省略或截断的发言。若首页没有匹配会话，须确认 `status` 与 `reason` 均为 `no_match` 且 `total_matched` 为 0。任一条件未满足或查询失败时均保留原时间戳。
2. **四节结构起草**：保持两项头部元数据（`active_batch_id`、`last_reorganized_at`）与新默认通用四节二级标题结构——**`一、研究命题与前提假设`**、**`二、当前数据批次与基准文件索引`**、**`三、工作表示、实现约定与适用边界`**、**`四、已否决方案与待抽提反例`**（核验器同时整组向下兼容旧版四节标题，拒绝半新半旧混用）。第一节仅记录原问题定义、允许调用的信息边界、开放参数与未缩放原问题终验判据，不混入具体代码路径或内部工作表示；第二节仅保留指向工作区内真实文件的相对链接，不抄录易过期的测试条数或本机绝对路径。
3. **静态检查与确认替换**：先写入临时草稿并运行 `audit-anchors --file .cae/project_anchors.draft.md --repo-root .`，确认零违规并经用户批准后原子替换 `.cae/project_anchors.md`（无需重跑 `lock-project`）。
