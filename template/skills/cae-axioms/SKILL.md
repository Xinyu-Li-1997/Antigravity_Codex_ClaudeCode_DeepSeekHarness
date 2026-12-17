---
name: cae-axioms
description: >
  用户要求核对数学推导、科学计算模型的前提和反例、形式证明，或明确要求重整课题基准时使用。
  支持受控词表、案例检索、相继式推导图、有限模型、稿件与课题基准核对及 Lean 4.36.0 内核重放。
---

# 受控术语、形式推导与课题基准核验

普通环境维护和日常代码编辑无需加载本技能。脚本不注册常驻钩子，也不自动改写课题基准。命令中的脚本路径和 Python 解释器由安装器填写，输入数据文件相对当前工作目录解析。

## 一、核验前的资料准备

逐字摘录待审结论及其适用条件，给出来源位置。区分数学假设、可选物理模型、观测条件、数值实现和实测结果。对尚未给定的自由变元保留待定状态。对平均场、弱形式或统计量，保持原有的区域、检验空间或样本范围。

先按所需层级选择参考手册。公共词表及形式定理由上游维护，课题专属的控制方程、程序、算例、批次和结论保留在课题仓库。公共材料不得包含私人路径、实验批次或课题提交标识。

| 参考手册 | 主要核对对象 |
| --- | --- |
| [L0 逻辑与相继式](references/layer0-logic-and-grammar.md) | 最小 JSON 示例、类别、定义域、前提缺失、反模型、逻辑蕴涵及验证等级 |
| [L1 计算数学](references/layer1-math-and-computation.md) | 离散守恒、采样正性、算子分裂、约束回缩、逆稳定性与近似算术 |
| [L2H 连续介质建模](references/layer2h-optional-hypotheses.md) | 区域收支、界面跳跃、本构、耗散、尺度及模型约化 |
| [L2E 观测与评测](references/layer2e-observation-and-comparison.md) | 观测可辨识性、写回、受控消融、独立确认、任务覆盖与累计成本 |

`L0` 与 `L1` 不接收可选建模假设。`L2H` 和 `L2E` 均依赖上游数学结构，互不引用。只有具体课题层 `L3` 才综合两个分支。词表按层级和序号组织无环依赖。`P` 为原始概念，`D` 为定义，`T` 为定理，`H` 为附有待定量的可选假设，`X` 记录不能直接作为受控前提使用的含混表达。

## 二、检索与核验

### 查阅案例

```{{SHELL}}
{{AXIOMS_CMD}} verify
{{AXIOMS_CMD}} verify-cases
{{AXIOMS_CMD}} slice --query "相邻控制体界面通量抵消"
{{AXIOMS_CMD}} slice --kind paradox --limit 10
{{AXIOMS_CMD}} slice --pack convexity_and_positivity --axis sampling_vs_continuum
```

`verify` 联检词表和案例。`slice --query CAE-L1-0004` 可按完整编号查找案例。`slice` 的 `matched_cases` 列出命中的案例，`subgraph` 列出匹配概念及其依赖。筛选案例时可仅给出结构化条件。命中案例后，核对 `claim`、`lean_theorems` 和缺失前提。案例类别与当前推导的判定结果应分别记录。

| `kind` | 核对内容 |
| --- | --- |
| `positive` | 正向结果所需的全部假设或具体的可满足见证 |
| `counterexample` | `countermodel_scope` 分别标记目标反例 `target_claim`、中间引理反例 `intermediate_lemma` 或前提失效样本 `open_premise_guard` |
| `fallacy` | `failure_locus` 给出前提缺失、推理跳步、论域越界、目标误判、改变主张或因素混杂的位置 |
| `paradox` | `paradox_anatomy` 包含两项陈述、各自的适用条件、`resolution_axis` 和消解依据 |
| `carrier_erratum` | `erratum_kind` 标明符号、题注、单位或誊录错误，`target_truth_impact` 为 `independent` |

### 检查推导图和形式证明

```{{SHELL}}
{{AXIOMS_CMD}} check-ir --self-test
{{AXIOMS_CMD}} check-ir --ir derivation.ir.json --project-root .
{{AXIOMS_CMD}} audit-lean --run-lean
```

根据输入材料选用命令。`check-ir` 逐步核对自由变元、定义域、避捕获代换和上游输出。`deficit_count` 按不同前提计数，`step_ids` 用于回查重复来源。若原主张缺少条件，列出原命题和增补条件后的命题，不能将后者的结果写成前者已证。

- `GRAPH_TYPECHECKED_UNCOMPILED` 只表示图检查通过。`VERIFIED_IN_FINITE_MODEL` 仅限 `declared_finite_model`。`KERNEL_VERIFIED` 要求目标与经核验的 Lean 定理类型匹配。
- 使用 `--run-lean` 时，同时检查退出码、`lean_executed` 和内核报告。`check-ir` 中的 `lean_signature_verified` 与目标 `verdict` 分开读取。重放签名库不能代替目标证明。
- Lean 4.36.0 使用内置 `Init`。核验器允许 `propext`、`Classical.choice`、`Quot.sound`，拒绝自定义全局公理。外部模块只能导入允许的模块，并须通过类型、声明依赖及层级核对。

需要写入报告、核对外部定理或交给独立审读者时，先确认输入和输出范围。核对包会复制 `source_files` 指定的原文。输出目录必须为空或尚不存在，并与课题目录互不包含。未经授权不得向外部提供核对包。

```{{SHELL}}
{{AXIOMS_CMD}} check-ir --ir derivation.ir.json --project-root . --run-lean --output-md report.md
{{AXIOMS_CMD}} audit-lean --run-lean --target ProjectCheck=proofs/ProjectCheck.lean
{{AXIOMS_CMD}} export-packet --ir derivation.ir.json --project-root . --output-dir ../faithfulness-packet
```

### 核对稿件与课题基准

```{{SHELL}}
{{AXIOMS_CMD}} audit-doc --doc draft.md --lexlock draft.lexlock.json --render-table
{{AXIOMS_CMD}} audit-anchors --file .cae/project_anchors.md --repo-root .
```

`audit-doc` 检查与文稿摘要对应的 `.lexlock.json`、术语绑定、参数及传递假设。`audit-anchors` 检查四节结构、批次标识和相对文件指针。两者均不能替代逐项回查源码、原始数据和原文主张。

## 三、用户明确要求重整课题基准时

1. 固定带时区的截止时刻 `scan_until`，同步各活跃设备。下列时间仅为示例，实际使用从 `last_reorganized_at` 到 `scan_until` 的半开区间。

   ```{{SHELL}}
   {{HISTORY_CMD}} sync
   {{HISTORY_CMD}} status
   {{HISTORY_CMD}} since --after 2026-12-01T00:00:00Z --until 2026-12-16T00:00:00Z --cwd . --with-user-turns --limit 30
   ```

2. 回查本次会话中尚未归档的决定、近期 `.agents/subagent_receipts/` 及完整原话。遇到依赖上下文的答复，按 `paths` 查阅相邻轮次。DSH 未注册外部钩子，须先主动同步。若摘要截断，读完对应归档，再以相同筛选范围去掉 `--with-user-turns` 并按需使用 `--limit 200` 或分段复核，确认没有漏项。
3. 按原有四节整篇撰写 `.cae/project_anchors.draft.md`。首节只列问题和建模假设。第二节明示唯一 `active_batch_id`，并从 `.cae/` 相对链接至现役清单。第三节记录表示和实现限制。第四节保留已否决支线、待核反例及其依据。逐项说明原条目保留、替换或撤销的去向，近期未提及的有效决定仍须保留。
4. 对草案运行 `audit-anchors --file .cae/project_anchors.draft.md --repo-root .`，比对清单批次。若同时调整本地案例，运行 `verify-cases`。改动公共库时还要执行以下维护检查。
5. 汇报差异、核验范围、退出码及草案去向，经用户确认再原子替换正本。只有 `sync` 与 `status` 都返回 `status=ok`，`since` 返回 `status=ok` 或同时满足 `status=no_match` 与 `reason=no_match`，且 `truncated=false`、`omitted_sessions=0` 时，才能推进 `last_reorganized_at`。未匹配目录、归档不全或索引错误时保留原时间基准。

## 四、公共库与个人扩展

在本机技能目录的 `cases/cases.local.jsonl` 存放个人扩展，可使用第 1 或第 2 版格式以及 `L3` 条目。升级和卸载保留该文件。公共库不能引用本地案例。含个人案例的视图只导出到获准的私人目录。

```{{SHELL}}
{{AXIOMS_CMD}} export-panorama --include-local --output .cae/axiom-panorama.html
```

获准修订公共库时，按层级选择机制分册和案例类别。为新增结构提供无前提的非空见证，核对证明的全部参数。词表中的 `def_zh` 须按受控语法分词，结构标识 `cid` 随结构、词元或声明式签名变化。更新所有相应引用。从 `concepts.jsonl` 和 `cases/packs/` 分别生成 `GeneratedLexicon.lean`、`cases.jsonl`，同步专题的元数据及案例表。不要直接编辑生成文件。

以下检查从上游仓库执行，先重新生成有变动的文件，再核对导出和内核重放。`verify-column` 核查专题元数据与正文引用，以及案例表的四列结构：每行须恰为四列（案例编号、类别、判别依据、核对要点）且第四列非空，类别与判别依据须与公共案例库一致，并核对分册归属和定理登记。解释性正文须人工对照定理和原始证据，公开前完成脱敏。

```{{SHELL}}
{{AXIOMS_CMD}} verify
{{AXIOMS_CMD}} verify-cases
{{AXIOMS_CMD}} export-lean --check
{{AXIOMS_CMD}} export-cases --check
{{AXIOMS_CMD}} verify-column
{{AXIOMS_CMD}} export-panorama --check
{{AXIOMS_CMD}} audit-lean --run-lean
```
