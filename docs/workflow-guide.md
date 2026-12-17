# 课题使用指南

在求解器或论文所在的仓库开启会话。四个客户端中的任意一个都可独立主持工作，无需将本仓库的规则模板复制到课题目录。安装方法见[首页](../README.md#一安装与升级)，事件和参数见[架构与运维参考](architecture-and-hooks.md)。

## 课题基准示例

以下示例沿用首页的固定网格有限体积问题。建议在课题根目录建立普通 UTF-8 文件 `.cae/project_anchors.md`，用相对路径指向实际的模型说明、算例清单和源码。批次标识与时间均为示例，须改为本课题的现役值。

```markdown
---
active_batch_id: fv-r1
last_reorganized_at: 2026-12-15T18:00:00Z
---

# 有限体积求解器的收支核验

## 一、上位问题与核心建模假设
考虑固定区域上的守恒律。区域不交剖分后广延量可加，共用界面的通量采用相反外法向。
控制方程、边界条件及源项定义见[模型说明](../docs/model.md)。

## 二、现役数据批次与单源指针
现役批次为 fv-r1。查阅[算例清单](../docs/cases.md)与[求解入口](../src/solver.py)。

## 三、下位实现约定与表示边界
按单元体积加权汇总平均量，面通量已含面积因子。单元编号和局部法向按当前网格文件约定。

## 四、已否决支线与待提纯反例
- [已否决] 仅凭内界面通量抵消判定整体守恒，依据见[对比记录](../docs/balance.md)。
```

第二节路径相对 `.cae/` 解析。把实测误差和测试计数放在对应的算例记录中。基准文件只列有效批次与证据位置。若已安装完整技能，可在课题根目录核对四节结构、时间和路径。以下命令以默认安装位置的 Codex 为例。

```powershell
$skills = Join-Path $HOME ".codex/skills"
$axioms = Join-Path $skills "cae-axioms/scripts/cae_axioms.py"
python3.14 -B -X utf8 $axioms audit-anchors --file .cae/project_anchors.md --repo-root .
```

WSL 或 Linux 可用以下命令。

```bash
skills="$HOME/.codex/skills"
axioms="$skills/cae-axioms/scripts/cae_axioms.py"
python3.14 -B -X utf8 "$axioms" audit-anchors --file .cae/project_anchors.md --repo-root .
```

命令通过仅说明结构和所查文件满足检查条件。还要人工核对清单中的批次、边界条件和求解程序版本。

## 客户端入口

下表列出各端原生命令和工具名称，具体可用项取决于安装版本、运行界面和账号。安装后的 `SKILL.md` 已按客户端与操作系统填写解释器和脚本路径，可从实际安装的技能目录复制命令。

| 客户端 | 常用入口 | 默认技能目录 |
| --- | --- | --- |
| Antigravity | `/plan`、`/grill-me`、`/goal`、`/boost`、`/teamwork`、`/swarm`、`/browser`、`/schedule`、`/run-workflow`、`invoke_subagent`、`run_workflow` | `~/.gemini/config/plugins/user-guard/skills/` |
| Codex | `/plan`、`/goal`、`/review`、`/agents`、`/hooks`、`/skills`、`spawn_agent` | `~/.codex/skills/` |
| Claude Code | `/plan`、`/goal`、`/code-review`、`/review`、`/agents`、`/compact`、`/hooks`、`Agent`、`--worktree` | `~/.claude/skills/` |
| DeepSeek Harness | `plan`、`goal`、`compact`、`subagent`、`workflow`、`ask_user` | `~/.dsh/skills/` |

前三端分发原文读取、独立协作与验收核对三类只读代理，并提供指向其他端的协作卡片。Codex 和 Claude Code 在首次提交时加载课题基准，恢复时补入可取得的用户原话。Antigravity 在压缩恢复、规划审查和任务收尾时按事件核对。DSH 没有外部钩子，开始或恢复课题时明确要求读取 `.cae/project_anchors.md`。

规划阶段用各客户端的会话计划功能记录临时安排。只有经过确认、将在后续会话继续使用的前提或结果才写入课题基准。

## 代码审查与独立复核

先在当前端核对控制方程、初边值条件和离散格式。对有限体积算例，建议将结果分为三项。

| 对象 | 核对内容 | 常见误判 |
| --- | --- | --- |
| 公共面 | 同一时间层、左右法向、通量与面积权重 | 只看通量函数名，未检查两侧实参 |
| 单元 | 体积加权增量、源项、时间步及边界通量 | 把平均量直接相加，遗漏体积权重 |
| 全域 | 合并各单元并单列外边界及源项 | 只核对全域总和，掩盖正负局部残差 |

只有需要另一个客户端参与时才明确指定目标、材料范围和权限。尚未确定模型或模式时，可运行已安装的 `cae-interop` 选型卡命令，在本机浏览器中选择。以下从 Codex 调用 Claude Code 的示例先预演，只展示配置和命令。

```powershell
$peer = Join-Path $skills "cae-interop/scripts/peer_agent.py"
python3.14 -B -X utf8 $peer --target claude --cwd . --preset clean --dry-run
```

确认可以向目标端提供相应材料后，再提交实际任务。示例中的路径沿用前述课题结构。

```powershell
python3.14 -B -X utf8 $peer --target claude --cwd . --preset clean --prompt "只读核对 docs/model.md、docs/cases.md 与 src/solver.py 中的公共面通量和体积权重。逐项给出文件和行号，列出无法验证的条件。"
```

`review` 为保留技能的只读方式，`clean` 禁用技能，`work` 允许工作区写入，`interactive` 启动交互界面。DSH 不支持 `clean`，只读复核选用 `review`。禁止嵌套跨端调用。遇配额、余额或凭据错误时停止，不能自动更换模型或账号。

按同一运行编号查阅 `.agents/subagent_receipts/` 内的 JSON 回执、Markdown 答复和标准输出事件记录。无法创建或写入 `.agents/subagent_receipts/` 时，回执改存 `state/receipts/`，查阅时应检查该目录。若退出码非零，先按[回执字段说明](architecture-and-hooks.md#版本扫描与跨端结果)查明原因。逐条回查源码后，在原有判据下复算。记录接受和未接受的结论、原因及尚未验证的范围。

## 科研核验与写作

先摘录论文原句，列出论域、量词、边界条件和待定参数。按[科研专题](axiom-column/00-index-and-methodology.md)查找同类案例。对于节点保正问题，首页给出了可复算的多项式，专题三说明了振荡余项的作用。

- `slice` 用于查找词条和案例。`verify-cases` 核对数据结构、引用和依赖。
- `check-ir` 读取推导图。最小输入和判定说明见[逻辑手册](../template/skills/cae-axioms/references/layer0-logic-and-grammar.md)。外部证明文件需匹配目标命题的类型。
- `audit-doc` 根据文稿及其 `.lexlock.json` 文件检查已登记的术语和假设。成稿时按[写作规范](../template/skills/cae-writing/SKILL.md)回查公式、图表和实测数据。

## 双层活档案按需点名重整流程

用户要求整理长期课题记录时，先确定带时区的截止时间，再核对[私人历史库的同步和时间窗口](private-history.md#四只读时间窗口增量盘点since)。将未归档的当前决定与近期回执一并纳入，遇到指代性答复时查阅相邻原文。

逐项说明旧条目保留、替换或撤销的依据，核对现役批次后重写四节草案。通用案例候选须先脱敏，单独登记。不将课题局部约束写入公共定义。草案通过 `audit-anchors` 且经用户确认后才替换正本。历史清单不全时保留原时间基准。详细程序见[公理核验技能](../template/skills/cae-axioms/SKILL.md)。
