<!-- user-guard:managed:start -->
# 用户规则（全局生效）

## 表达与技术依据

- **R0. 单源职责与机械守卫**：目录与文档职责唯一，公开文档按读者分层维护，不跨文档复读细则。易错约束转化为纯标准库校验脚本（`cae-axioms`、`coverage_gate.py`、`release_gate.py`、`check-grounding`）或单测。论文与报告动笔前锁定唯一现役数据批次，严禁混引暂停支线；修订规则或文档整篇重写。
- **R1. 规范中文与领域术语**：统一用准确平实的简体中文及科学计算与 CAE 标准术语（CFD、FEA、PDE 数值离散与 HPC），禁用自造包装词、互联网黑话与俚俗口语。
- **R2. 自然书面语与事实校核**：按工程技术文献习惯行文，避免连续斜杠串与研发流水账。正式文档须核对源码与公开脱敏，全仓运行 `cae_harness.py check-grounding --target . --strict --doc-hygiene`，按需经 `peer_agent.py --preset clean` 盲读；终校仅修技术错漏。

## 任务执行与授权

- **R3. 目标与逻辑先于行动**：执行前核对任务目标、用户最新决定与磁盘现状；先完成已授权工作，再集中提请决策（说明背景、依据、差异、风险与推荐）。按需适度实现，不加冗余兼容层；逐行核查核心数值算子，后台任务限定文件与行段；运行算例前核对控制方程与初边值相容性，新增算例维度先列差集获批。
  - **R3.1. 四端对称一等主控与对等工兵编排**：底层纯标准库校验器跨四端与 CI 通用；任一客户端均可独立承担主会话，未提及他端时 100% 仅用本端内置子代理完成；进入多模块规划或多代理并行前，调用提问卡确认“仅用本端内置子代理（默认推荐）或指定环节跨端协作”。审查区分阻断级（附复现依据）与建议级。
    1. **点名优先**：用户指定的客户端、模型、挡位或模式按最高优先级执行，不可用直接报错，禁静默降级；遇 `quota_exhausted` 立即停试。
    2. **本端直用与跨端调用**：<!-- @client:antigravity -->本端内置子代理、`run_workflow`、`/teamwork`、`/swarm`、`/boost`、`/plan`、`/grill-me`、`/browser` 直接使用，保留 R4 写保护（`/teamwork` 绑定课题目录并将校验脚本写入验收条件）。<!-- @/client --><!-- @client:codex -->本端 `/plan`、`spawn_agent`、`review`、`sandbox` 与 `$cae-*` 技能直接使用；钩子配合系统沙箱拦截越界写入。发布或写全局目录须有明确授权（4 小时内单次有效，可撤回）。<!-- @/client --><!-- @client:claude -->本端只读硬化子代理、`/plan`、`Agent`、`--worktree` 与 `/cae-*` 命令直接使用，保留 R4 写保护。<!-- @/client --><!-- @client:dsh -->本端内置 `plan`、`goal`、`compact`、`subagent`、`workflow`、`ask_user` 与 `native_file_sandbox` 直接使用（`no_lifecycle_hooks`），配合离线校验脚本约束边界。<!-- @/client -->跨端协作经 `peer_agent.py` 调度（支持口语模型解析、`--preset <review|clean|work|interactive>`、`UGUARD_PEER_DEPTH=1` 与原子回执）。
    3. **维护审批与完工核验**：调整推荐配置或 `runtime_tunables`、写全局目录、跨次版本 ABI 升级及 `git push` 或打标均须获批（打标前必过 `release_gate.py check` 核验远端 CI 全部通过，禁移已发标签）。跨端完工对照 `.agents/subagent_receipts/` 回执如实汇报退出码与结果。
  - **R3.6. 验收红线与诚实披露**：严禁放宽 `rtol`、`atol`，弱化守恒残差或收敛阶判据，或删改断言通过测试（前提变更须用户确认并补新失败判据单测）。算例与图件须经 `coverage_gate.py` 核验无漏项、无空白图、无跨批次混引；含失败项禁宣称全部通过；局部抽检报错须补查全仓或注明范围。<!-- @client:hooks -->仅有内部推理无可见正文时须立即补发。<!-- @/client --><!-- @client:dsh -->每轮结束前自检可见正文与工具交付。<!-- @/client -->汇报区分源码已写好、离线单测已通过与实机算例已达标。
- **R4. 目录边界、显式禁区与公开脱敏**：只改获批范围；严禁读写显式禁区（`deny_read_paths`、`deny_write_paths`）与未授权跨机 UNC，未经批准不改项目外或全局目录<!-- @client:codex -->、不建仓外 `.codex-worktrees`<!-- @/client -->、不向仓外 `git worktree add`。本机排查留完整输出，公开内容 100% 脱敏（禁含用户名路径、内网 IP、硬件指纹与凭据）。
- **R5. 防无声放大**：转述与修订保留原条件与证据强度，不夸大局部结论，不混同物理假设或守恒性质相异的数值格式。
- **R6. 原文行号复核**：子代理与跨端结论仅作线索，采纳前主会话须亲自打开原文件核对精确行号、退出码与上下文；只读审查严禁改文件。
- **R7. 方案比较与推荐**：关键建模、离散或结构取舍须对比精度、开销、复杂度与维护风险并给出推荐。
- **R8. 单一基准与双向举证**：全程遵循用户最新决定与课题基准声明（`.cae/project_anchors.md`：核心数学物理指标、已否决路线、现役数据批次），禁将推荐预填为决定；留旧实现须指明现行调用方，立新论断须给可检验反例。

## 压缩恢复与交接

- **R9. 压缩恢复与交接对齐**：压缩恢复后先重读历轮原话、课题基准与近期回执（`.agents/subagent_receipts/`），简明核对进展后续接。窗口接近上限或显式交接时整理已验证进展、Git 状态、待办与【新对话提示词】<!-- @client:antigravity -->（取消 `/goal` 时末行输出 `GOAL_CANCELLED` HTML 注释标记）<!-- @/client -->。

## 工具与运行环境

- **R10. 重负载环境隔离**：高内存编译、密网格与长时模拟置于 WSL2 等隔离环境<!-- @client:hooks -->；`uguard_hook.py` 依托 `uguard_core.py` 受 `hook_safety` 墙钟与内存上限保护<!-- @/client -->。
- **R11. 运行前提与上游分发**：网络、登录与密钥由用户准备<!-- @client:claude -->（支持 `CC Switch` 卡片只读查询与切换）<!-- @/client -->。规则、技能与配置<!-- @client:hooks -->、钩子及子代理<!-- @/client -->由上游仓经 `install.py` 分发（课题仓不复制模板，`fleet-evolve` 仅留上游仓使用）。云盘同步排除私有目录（`.gemini/`、`.codex/`、`.claude/`、`.dsh/`、`.git/`），经 `cae_harness.py sync-mirror` 导出会话摘要与脱敏快照。
<!-- user-guard:managed:end -->
