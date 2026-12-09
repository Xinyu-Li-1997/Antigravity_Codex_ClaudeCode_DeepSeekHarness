# 科学计算与工程研发工作流指南

本指南供在 Windows、WSL2 或 Linux 使用四客户端（Antigravity、Codex、Claude Code、DeepSeek Harness）的科学计算与软件研发工程师查阅。四端任一端打开均可作为对称一等主控开展日常研发：用课题锚点锁定现役方程与数据，平时优先在本端原生子代理内闭环，按需通过对称对等工兵（`peer_agent.py`）唤起异端执行审查或协作，最后用纯标准库 CLI 验证器核验算例覆盖、论文数值守恒与发版交付。安装入口见[仓库总说明](../README.md#二安装与快速上手)。

底层五层同构架构与微内核钩子机制见 [架构设计与钩子说明](architecture-and-hooks.md#三三端单入口微内核钩子与对等执行边界)，门禁与工兵详细参数见 [cae-harness 技能规程](../template/user-guard/skills/cae-harness/SKILL.md#对等工兵参数与调用接口)。

## 一、总体流程与四端对称协作

1. **同步本机全局配置**：在配置仓库根目录运行 `install.py --dry-run --yes` 预览写入清单，确认后执行正式同步。同时在 Windows 与 WSL2 开发时须在两侧分别执行同步。Codex 首次安装单入口钩子后，须在交互终端执行一次 `/hooks` 确认钩子信任。
2. **声明课题三行核心锚点（推荐）**：在业务课题根目录创建非链接文件 `.cae/project_anchors.md`（不超过 2048 字节），用三行分别写明**核心数学总纲、已否决路线与现役数据批次**。各端会话启动首轮及空白上下文子代理会自动单次幂等静默注入该锚点，长会话发生压缩后亦置顶恢复，防止遗忘数学路线或混引废弃批次数据。
3. **本端原生闭环优先与按需对等互调（`peer_agent.py`）**：平时未点名异端时仅使用当前客户端原生子代理；进入大规模规划或多代理开跑前的既有拍板节点，主会话使用本端原生提问卡确认采用纯本端原生闭环（默认推荐）或在指定环节混编异端。跨端调度统一经 `peer_agent.py` 复用真实登录凭据，严禁伪造配置主目录或为 Claude 附加 `--bare`。
4. **双机云盘动静分离提纯与静态接力（`sync-mirror` 与 `handoff/`）**：
   - **私有状态强制排除**：云盘客户端忽略列表必须排除 `.gemini/`、`.codex/`、`.claude/`、`.dsh/`、`.git/`、`node_modules/` 与 `__pycache__/`，防止双机锁冲突与凭据泄露。
   - **提纯快照导出**：配置 `cloud_sync_dir` 与 `machine_tag`（如 `desktop` 或 `laptop`）后，钩子在会话收尾时自动增量导出，亦可手动运行 `cae_harness.py sync-mirror` 将四端去噪对话 Markdown、正式工件、课题锚点及 100% 抹除密钥的 `CC Switch` 卡片结构汇聚至云盘目录。
   - **静态交接目录**：跨机待审补丁与阶段结论存于 `handoff/`（含 `state.json`、`summary.md`、`patches/` 与 `artifacts/`），在接力机审查后合入本地工作区。
5. **按交付对象确定性验收**：算例矩阵与图件覆盖使用 `coverage_gate.py check`。论文改稿使用 `cae_harness.py check-grounding --strict --doc-hygiene` 并给出 `--before` 或 `--diff-ref`。正式发版前使用 `release_gate.py check` 核对远端主干与 CI 矩阵。

## 二、四客户端对称主控与原生模式配合

四客户端在各自生态内保持完整的一等主控体验，按端仅保留指向其余三端的异端 `peer-*` 卡片（不生成同端自调冗余卡片）：

### 1. Antigravity（`agy`）

- **原生交互与多代理编排**：支持 `/plan`、`/grill-me` 交互访谈与规划，通过 `/teamwork`、`/boost`、`/swarm`、`run_workflow` 与 `/goal` 开展同端多代理推进，全程受工作区写边界、读写分离禁区、跨机 UNC 拦截及 `Stop` 漏弹提问卡自动补弹保护。
- **长会话压缩与辅助能力**：`/compact` 主动压缩触发三源紧凑恢复（不超过 8,000 字符），置顶呈现历轮原话、课题锚点与近期子代理回执；辅助支持 `/browser`、`/schedule`、`automation`、`/learn` 与 `plugin`。
- **对等协作**：按需通过 `peer_agent.py` 唤起 `codex`、`claude` 或 `dsh`；当由其他端反向调用时，无头模式通过单行 NDJSON 流与 `--mode plan --sandbox`（只读）或 `--mode accept-edits`（可写）执行。

### 2. Codex（`codex`）

- **原生交互与代码评审**：作为主会话时直接使用 `spawn_agent`、`codex review`、操作系统级 `sandbox`、`plugin` 与 `doctor`；微内核钩子策略落盘于 `handoff/policy.json`，保持 `hooks.json` 零字节改动以保护信任哈希，压缩后自动从本地 SQLite 或 `sessions/` rollout 回溯三源记忆。
- **跨端受调响应**：作为对等工兵受调时，由 `peer_agent.py` 装配 `codex exec --json`，自动读取本地 `models_cache.json` 解析最高非 `ultra` 挡位，避免后台多层派生卡死。

### 3. Claude Code（`claude`）

- **原生交互与平台硬化**：作为主会话时直接使用 `Plan`、`Agent`、`--worktree`、`--autocompact` 与 `--bg`；只读代理通过平台工具白名单实施硬化；多供应商切换由 `ccswitch_admin.py` 直连 `~/.cc-switch/cc-switch.db` 管理。
- **跨端受调响应**：作为对等工兵受调时，由 `peer_agent.py` 装配 `claude -p --output-format stream-json --verbose`，实时读取本地 `settings.json` 与 `CC Switch` 激活卡片模型，严禁附加 `--bare`。

### 4. DeepSeek Harness（`dsh`）

- **原生交互与文件沙箱**：内置原生文件沙箱（`native_file_sandbox`），无生命周期钩子开销，直接支持 `plugin`、`patch`、`dump-config` 与全部离线 CLI 验证器。
- **跨端受调响应**：作为对等工兵受调时，由 `peer_agent.py` 装配 `dsh --profile headless --json`（指定模型与推理强度时自动生成临时补丁文件并在退出后清理），承担代数推导、代码核查与只读盲审。

## 三、显式禁区与安全边界守卫

微内核 `status_guard.py` 与 `reply_repeat_guard.py` 提供轻量确定性的生命周期防护：

1. **工作区边界与跨机 UNC 拦截**：严格限制在授权工作区内执行修改；路径参数在纯内存中筛查并阻断未授权跨机网络共享访问（自动豁免代码字符串内的转义字面量）。
2. **读写分离显式禁区（`deny_read_paths` 与 `deny_write_paths`）**：`deny_read_paths` 硬阻断读取、写入与父目录递归检索穿透；`deny_write_paths` 允许查阅但硬阻断一切修改与删除，用于冻结历史基准数据。
3. **高危命令与回合交付守卫**：拦截清盘命令、伪终端裸跑无 `--no-pager` 的分页 Git 命令及未授权 `git push` 或 `git tag`；回合停机时自动拦截纯思考空正文、存在失败退出码却宣称全套通过的虚假汇报，以及末尾引出决策提问却漏调提问卡片工具的情形（同一轮次最多追回一次，绝不死循环）。

## 四、对等工兵四档预设与原子回执机制

### 1. 四档明确唤起模式与命令行示例

`peer_agent.py` 提供 `review`（默认无头只读带技能）、`clean`（净室无头只读禁技能）、`work`（后台无头可写带技能）与 `interactive`（有头弹出交互终端或窗口）四档预设，均支持单参数显式覆盖：

```powershell
$SCRIPTS = "template\user-guard\skills\cae-harness\scripts"

# 1. review 预设（默认）：派发 Codex 最高非 ultra 挡开展只读格式审查
python -B -X utf8 "$SCRIPTS\peer_agent.py" --target codex --preset review --model "最高" --prompt "审查数值离散格式的对称性与守恒性"

# 2. clean 预设：派发 Claude Code 开展剥离技能注入的净室盲读
python -B -X utf8 "$SCRIPTS\peer_agent.py" --target claude --preset clean --prompt "净室核验初边值条件相容性"

# 3. work 预设：授权工作区写权限在指定模块内执行受控修复
python -B -X utf8 "$SCRIPTS\peer_agent.py" --target codex --preset work --prompt "在指定模块内修复通量符号错误并运行单测"

# 4. interactive 预设：弹出有头交互界面协同排查
python -B -X utf8 "$SCRIPTS\peer_agent.py" --target dsh --preset interactive --prompt "交互推导局部熵产双线性形式"
```

### 2. 单层防套娃、标准输入解耦与原子回执

- **单层防套娃隔离**：父进程启动对等工兵时自动注入 `UGUARD_PEER_DEPTH=1`；若异端子进程内部试图再次跨端套娃调用 `peer_agent.py`，将立即以退出码 `2` 阻断。
- **标准输入解耦**：未提供 `--prompt` 时从标准输入读取任务描述，写毕立即关闭子进程写入端发送 EOF，杜绝无头进程挂起。
- **原子回执落盘**：完工后在 `.agents/subagent_receipts/<timestamp>_<target>_<id>.json` 原子写入不超过 2 KB 的结构化回执（记录目标端、请求模型与实际解析模型 `actual_model`、退出码、耗时与输出摘要），保持工作区根目录整洁。

## 五、科研防伪门禁、云盘提纯与确定性交付

### 1. 算例与图件覆盖门禁（`coverage_gate.py`）

```powershell
$SCRIPTS = "template\user-guard\skills\cae-harness\scripts"
python -B -X utf8 "$SCRIPTS\coverage_gate.py" lock-spec --spec coverage_spec.json --output .cae/coverage.lock.json
python -B -X utf8 "$SCRIPTS\coverage_gate.py" check --target . --spec coverage_spec.json --lock-file .cae/coverage.lock.json --require-lock
```

报告清晰输出预期数量、已验证数量、失败数量与待核数量；必交项存在待核或空产物时返回非零退出码。

### 2. 词法事实核验与论文改稿数值定理守恒（`cae_harness.py check-grounding`）

```powershell
# 检查软件文档的词法依据与卫生规范
python -B -X utf8 "$SCRIPTS\cae_harness.py" check-grounding --target . --strict --doc-hygiene --mode auto

# 论文改稿前后科学数值与定理环境守恒门禁
python -B -X utf8 "$SCRIPTS\cae_harness.py" check-grounding --target paper.tex --diff-ref HEAD --strict --doc-hygiene
```

### 3. 本机四端模型发现与云盘动静分离提纯（`discover-models` 与 `sync-mirror`）

```powershell
# 只读探测本机四端 CLI 版本与真实可用模型目录
python -B -X utf8 "$SCRIPTS\cae_harness.py" discover-models

# 预览或执行全四端会话去噪、正式工件汇聚与 CC Switch 脱敏镜像导出
python -B -X utf8 "$SCRIPTS\cae_harness.py" sync-mirror --dest "<云盘同步目录>" --machine-tag desktop --dry-run
python -B -X utf8 "$SCRIPTS\cae_harness.py" sync-mirror --dest "<云盘同步目录>" --machine-tag desktop
```

### 4. 远端 CI 全绿发版门禁（`release_gate.py`）与证据分级（`R3.6`）

```powershell
python -B -X utf8 "$SCRIPTS\release_gate.py" check --repo . --tag V<X.Y.Z> --remote origin --branch main
```

工具核对本地与远端提交一致性、版本真源一致性，以及目标提交对应的工作流矩阵全部绿灯，详见[发布与结案规程](../template/user-guard/skills/fleet-evolve/SKILL.md#发版标签与外部公共标识核验)。汇报进展须严格按 `R3.6` 区分：源码已落盘、离线单元测试已通过、实机守恒残差达机器精度、网格加密序列收敛阶达标。

## 六、按需专项技能

两项专项技能均零常驻钩子，仅在点名时按需激活：

1. **冻结保护的形式化公理审查（`cae-axioms`）**：调用 `axiom_kernel.py check` 验证带类型相继式推导图、有限模型独立求值与 Lean 4 定理绑定；调用 `axiom_gate.py check-lean --profile cae` 核验相继式签名与公理兼容性。
2. **三工件物理隔离学术写作（`cae-writing`）**：依次产出科学立意漏斗提纲、完整前提事实卡，并在干净上下文中整篇执笔，成稿后配合 `check-grounding --mode paper` 与 `--preset clean` 异构盲读终校。
