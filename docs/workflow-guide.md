# 科学计算与工程研发工作流指南

本指南供在 Windows 或 WSL2 使用四客户端（Antigravity、Codex、Claude Code、DeepSeek Harness）的科学计算与软件研发工程师查阅。日常研发从已安装的主力客户端进入：用课题锚点锁定现役方程与数据，按需调度对称无头工兵（`peer_agent.py`）开展异构审查或只读核对，最后用纯标准库 CLI 验证器核验输入覆盖、论文数值守恒和实际发版交付。安装入口见[仓库总说明](../README.md#二安装与快速上手)。

底层微内核架构与钩子机制见 [架构设计与钩子说明](architecture-and-hooks.md#三全通道确认票据与三端单入口钩子机制)，门禁与工兵详细参数见 [cae-harness 技能规程](../template/user-guard/skills/cae-harness/SKILL.md#对等工兵参数与调用接口)。

## 一、总体流程与四端对等协作

1. **同步本机全局配置**：在配置仓库根目录运行 `install.py --dry-run --yes` 预览写入清单，确认后执行正式同步。同时在 Windows 与 WSL2 开发时须在两侧分别执行同步。Codex 首次安装单入口钩子后，须在交互终端执行一次 `/hooks` 确认钩子信任。
2. **声明课题三行核心锚点（推荐）**：在业务课题根目录创建非链接文件 `.cae/project_anchors.md`（不超过 2048 字节），用三行分别写明**核心数学总纲、已否决路线与现役数据批次**。各端会话启动首轮及空白上下文子代理会自动单次幂等静默注入该锚点，长会话发生压缩后亦置顶恢复，防止遗忘数学路线或混引废弃批次数据。
3. **对称无头工兵互调（`peer_agent.py`）**：采用去中心化的对等工兵架构，任何客户端均可作为发起端，通过 `peer_agent.py`（或 `cae_harness.py peer-agent`）唤起目标端无头执行任务。工兵复用各端真实登录凭据与官方订阅（严格禁止伪造假的配置主目录，Claude 严禁加 `--bare`），并支持标准输入 EOF 解耦与在工作区落盘原子执行回执。
4. **跨机静态网盘接力（`handoff/` 规范）**：跨机器或云端接力采用静态目录规范，通过 Google Drive、OneDrive 或局域网共享盘中的 `handoff/` 目录传递状态：
   - `handoff/state.json`：声明当前批次状态、活跃分支、最新提交哈希与时间戳。
   - `handoff/summary.md`：记录本轮工作进展、验证结果与交接清单。
   - `handoff/patches/`：存放待合入的补丁文件。
   - `handoff/artifacts/`：存放门禁产物与图件。
   接力端通过读取该静态目录获取上下文，经人工审查后按常规流程合入本地工作区。
5. **按交付对象确定性验收**：算例矩阵与图件覆盖使用 `coverage_gate.py check`。论文改稿使用 `cae_harness.py check-grounding --strict --doc-hygiene` 并给出 `--before` 或 `--diff-ref`。正式发版前使用 `release_gate.py check` 核对远端主干与 CI 矩阵。

## 二、四客户端原生模式配合指南

四客户端在各自生态内保持原生能力，与本仓库微内核钩子及 CLI 验证底座协同工作。

### 1. Antigravity（`agy`）配合方式

- **原生交互与多代理编排**：支持 `/plan`、`/grill-me` 交互访谈与规划，通过 `/teamwork`、`/boost`、`/swarm`、`run_workflow` 与 `/goal` 进行同端多代理自治推进与工作流编排，全程受工作区写边界、显式读写禁区与跨机 UNC 纯内存拦截保护。
- **长会话压缩与辅助能力**：`/compact` 主动压缩触发三源紧凑恢复，置顶呈现用户原话与课题锚点；辅助能力包括 `/browser` 页面检查、`/schedule` 与 `automation` 自动化任务，以及 `/learn` 与 `plugin` 技能管理。
- **对等派发外部工兵**：当需要对抗性数理审查或异构盲读时，通过 `peer_agent.py --target codex` 或 `--target claude` 唤起外部只读工兵。

### 2. Codex（`codex`）配合方式

- **原生交互与代码评审**：使用 `codex review` 快速评审工作区改动；操作系统级 `sandbox` 与微内核 `PreToolUse` 对越界写命令实施失败关闭拦截。
- **扩展与子代理管理**：通过 `plugin` 管理扩展，使用 `agents` 委派子代理，使用 `doctor` 执行环境诊断。
- **策略文件与钩子哈希保护**：交接模式落盘于 `handoff/policy.json`，保持 `hooks.json` 零字节改动以保护信任哈希。
- **无头工兵响应**：作为目标工兵接收调用时，由 `peer_agent.py` 装配 `codex exec --json`，支持指定 `--effort`、只读沙箱与恢复既有会话。

### 3. Claude Code（`claude`）配合方式

- **原生模式与平台硬化**：通过 `agents` 委派子代理，支持 `worktree` 隔离执行、长会话 `autocompact` 自动压缩以及 `--bg` 后台会话。分发的只读代理配置通过平台级工具限制实施只读硬化。
- **CC Switch 卡片直连**：多模型与服务商切换使用配套 `ccswitch_admin.py`，直接连接本地数据库管理卡片。
- **无头工兵响应**：作为目标工兵接收调用时，由 `peer_agent.py` 装配 `claude -p --output-format stream-json --verbose`，保留官方登录凭据且严禁 `--bare`。

### 4. DeepSeek Harness（`dsh`）配合方式

- **原生模式与文件沙箱**：内置原生文件沙箱，支持 `plugin` 加载扩展包、`patch` 应用配置补丁与 `dump-config` 导出配置，直接运行纯标准库 CLI 验证器。
- **轻量独立推导**：作为目标工兵接收调用时，由 `peer_agent.py` 装配 `dsh --profile headless --json` 承担只读数学推导与独立审查。

## 三、显式禁区与安全边界守卫

微内核 `status_guard.py` 提供轻量确定性的工具执行前安全防护：

1. **工作区边界与跨机 UNC 拦截**：严格限制在授权工作区内执行修改。路径参数在纯内存中先执行语法筛查，严禁未经授权的跨机网络共享路径访问。
2. **读写分离显式禁区（`deny_read_paths` 与 `deny_write_paths`）**：
   - `deny_read_paths`：硬阻断对受限路径的读取与遍历穿透。
   - `deny_write_paths`：允许查阅，硬阻断一切写入、修改与删除（用于保护冻结历史基准数据）。
3. **高危命令拦截**：拦截未确认的破坏性删除、未明确授权的远程分支推送及标签变更。

## 四、对等工兵派发与原子回执机制

### 1. 命令行参数契约

通过 `peer_agent.py` 发起跨端协作：

```powershell
$SCRIPTS = "template\user-guard\skills\cae-harness\scripts"

# 派发 Codex 开展只读格式审查
python -B -X utf8 "$SCRIPTS\peer_agent.py" --target codex --readonly --prompt "审查数值离散格式的对称性与守恒性"

# 派发 Claude Code 开展高推理努力度数理核验
python -B -X utf8 "$SCRIPTS\peer_agent.py" --target claude --readonly --model claude-3-7-sonnet --effort high --prompt "核验边界条件相容性"

# 派发 DeepSeek 进行无头代数推导
python -B -X utf8 "$SCRIPTS\peer_agent.py" --target dsh --readonly --prompt "推导局部熵产双线性形式"

# 允许工作区写权限（受限修改）
python -B -X utf8 "$SCRIPTS\peer_agent.py" --target codex --writable --prompt "在指定模块内修复符号错误"
```

### 2. 标准输入解耦与原子回执

- **输入解耦**：当未提供 `--prompt` 参数时，工兵从标准输入读取任务描述，并立即关闭子进程输入端注入 EOF，彻底避免无头进程等待输入导致挂起。
- **原子回执落盘**：工兵执行完成后在工作区写入轻量回执 `subagent_receipts/<timestamp>_<target>_<id>.json`（体积控制在 2 KB 以内），内容包括执行命令、退出状态码、输出摘要、执行耗时与会话标识。

## 五、科研防伪门禁与确定性交付

### 1. 算例与图件覆盖门禁（`coverage_gate.py`）

锁定必交算例分母并逐项核验交付产物：

```powershell
$SCRIPTS = "template\user-guard\skills\cae-harness\scripts"
python -B -X utf8 "$SCRIPTS\coverage_gate.py" lock-spec --spec coverage_spec.json --output .cae/coverage.lock.json
python -B -X utf8 "$SCRIPTS\coverage_gate.py" check --target . --spec coverage_spec.json --lock-file .cae/coverage.lock.json --require-lock
```

报告清晰输出预期数量、已验证数量、失败数量与待核数量。必交项存在待核或空产物时返回非零退出码。

### 2. 词法事实核验与论文改稿数值定理守恒（`cae_harness.py check-grounding`）

```powershell
# 检查软件文档的词法依据与卫生规范
python -B -X utf8 "$SCRIPTS\cae_harness.py" check-grounding --target . --strict --doc-hygiene --mode auto

# 论文改稿前后科学数值与定理环境守恒门禁
python -B -X utf8 "$SCRIPTS\cae_harness.py" check-grounding --target paper.tex --diff-ref HEAD --strict --doc-hygiene
```

改稿检查比对基准提交与当前稿件，严格防范数值有效数字丢失、指数或符号漂移以及定理前提被静默削弱。

### 3. 远端 CI 全绿发版门禁（`release_gate.py`）

正式创建发布版本前核验远端状态：

```powershell
python -B -X utf8 "$SCRIPTS\release_gate.py" check --repo . --tag V<X.Y.Z> --remote origin --branch main
```

工具核对本地与远端提交一致性、四处版本真源一致性，以及目标标签对应的工作流矩阵全部绿灯，详见[发布与结案规程](../template/user-guard/skills/fleet-evolve/SKILL.md#发版标签与外部公共标识核验)。

### 4. 定量证据分级标准（`R3.6`）

汇报进展必须如实标注证据级别：
- **L1**：源码已落盘，未编译或未执行测试。
- **L2**：离线单元测试通过。
- **L3**：实机封闭或弯曲网格下守恒残差与状态不变量达机器零量级。
- **L4**：网格加密序列收敛阶符合理论阶数并吻合文献基准。

## 六、按需专项技能

两项专项技能均零常驻钩子，仅在点名时按需激活。

### 1. 冻结保护的形式化公理审查（`cae-axioms`）

课题涉及物理前提冲突、相容性推导或理性力学公理化核验时使用：
- 调用 `axiom_kernel.py check` 验证带类型相继式推导图、有限模型独立求值与 Lean 4 定理绑定。
- 调用 `axiom_gate.py check-lean --profile cae` 核验相继式签名与公理兼容性。

### 2. 三工件物理隔离学术写作（`cae-writing`）

撰写学术论文与科研报告时采用三工件隔离流程：
- **科学立意提纲**：先明确科学矛盾、突破点与适用边界，排定叙事骨架。
- **完整前提事实卡**：从公理推导与实验数据中提炼一页纸纯物理数学事实，与工程护栏隔离。
- **整篇执笔与守恒终校**：在干净上下文中整篇行文，成稿后使用 `check-grounding` 核对数值与定理守恒。
