# 构造性计算验证参考手册：普适终验底线与附加结构专项判据

本手册规定构造性计算、数值求解器研发与定量算法评测的两级验证规范。所有定量检验均须在**课题自身代码库**中直接调用目标问题的原始数学或系统定义实现，不依赖脱离具体算子上下文的外部伪枚举协议；对纯形式逻辑证明或不含对应数学结构的离散构造，不强行套用无关指标。

## 零、形式演绎与构造性计算之间的解释边界

上游形式化前提核验器（`Lean 4.36.0 Init` 与 `KernelMetaAudit.lean`）在经典逻辑（含命题外延性 `propext`、经典选择公理 `Classical.choice` 与商公理 `Quot.sound`）下核验抽象公理体系的逻辑相容性、演绎蕴涵有效性与已提交补充子句的逐项不可删减性。将该层结论衔接至具体计算程序时，必须核实三项结构差异：

1. **连续完备空间与受限抽象载体的差异**：`Lean 4.36.0 Init` 不内置实数完备性、勒贝格测度、Sobolev 泛函空间或弗雷歇导数；抽象载体上的代数蕴涵仅在具体函数空间或离散算子被独立证明满足全部显式前提 `Gamma` 后方可适用。
2. **经典存在性证明与构造性逆稳定性的差异**：依赖排中律或 `Classical.choice` 的非构造存在性证明不给出可计算迭代映射、收敛速率或条件数上界，不能替代构造性算法收敛检验与逆稳定性常数估计。
3. **精确代数恒等式与 IEEE 754 二进制浮点算术的差异**：有限字长二进制浮点加乘运算不满足精确结合律与分配律，且存在下溢吸收与灾难性相消；精确代数恒等式在浮点实现中必须配套向后误差、条件数及状态事务保护核查。

---

## 一、第一级：普适原问题终验、证据定界与全周期资源计量底线

以下四项底线适用于一般构造性计算与定量实验评测：

### 1. 原命题定义、允许调用的信息权限与开放参数边界

- **原问题与工作表示分离**：在四节课题基准文件（`project_anchors.md`）第一节中明确原问题的输入域、目标方程或优化泛函、约束集合以及允许算法读取的输入信息权限（例如严禁在线求解器读取仅在合成评测基准中已知的真解参数或留出集统计量）；算法内部引入的坐标变换、变量重缩放、罚项或松弛变量归入第三节工作表示。
- **开放参数防越界外推**：尚未获得物理实验、解析先验或独立训练标定依据的自由参数保持开放待定；固定单组特定参数或单点样本取得的测试通过记录，仅作为该受限参数点上的局部证据，严禁外推为全参数域一致成立。

### 2. 未缩放原问题独立终验与原位状态事务保护

- **回到未缩放原问题定义终验**：无论求解过程采用何种行列预条件子、无量纲工作坐标、增广拉格朗日罚函数或正则化光滑代理，最终交付的候选解 $\hat{u}$ 必须还原至原问题变量并代入**未缩放原问题定义**独立复算残差与约束可行性，且终验代码路径应独立于迭代求解器内部增量缓存。
  - **行缩放掩盖残差最小反例**：设未缩放线性方程残差为 $r = F(\hat{u}) = (1, 0)^{\mathsf{T}}$，首行原方程不平衡量为 $1$；若仅检查经左预条件对角阵 $S = \mathrm{diag}(10^{-12}, 1)$ 缩放后的工作残差 $\lVert S r \rVert_2 = 10^{-12} \le 10^{-10}$，会将严重违背第一条原方程的伪解误判为收敛。
- **原位缓冲区完整覆盖与失败步原子回退**：
  - 原位写入算子 `op(u, out)` 必须覆盖输出缓冲区 `out` 的全部索引位置，累加型算子在进入循环前必须显式清零目标缓冲区，防止保留失败步残留状态或上一迭代步旧值；向外部监测回调传递状态时须防止可变视图篡改已提交状态。
  - 自适应步长推进、线搜索或信赖域方法拒绝试算步时，必须将已提交主状态、辅助历史步和已接受步内部统计状态一并原子回退至试算前的数值（试算步拒绝次数作为独立诊断计数器保留累加，用于全周期回退开销统计，不得混入已接受步状态或推进步数）。拒绝原因包括误差超限、雅可比奇异、定义域越界以及出现 `NaN` 或 `Inf`。
  - **严禁步后人为截断或放宽容差**：当算法在时间步或迭代步内产生越界状态（如密度为负、概率或组分质量分数超出 $[0, 1]$）时，严禁在步后通过 `max(u, 0)` 等人为裁剪算子截断越界分量或调大 `rtol`、`atol` 掩盖算子失稳。

### 3. 残差与真解误差界分及参考证据独立性定界

**（1）残差与真解误差界分（逆稳定性前提）**：设未缩放原问题为 $F(u) = 0$，目标分支精确解为 $u^{\ast}$，候选近似解为 $\hat{u}$。当已确认 $\hat{u}$ 与 $u^{\ast}$ 位于同一隔离解分支邻域 $\mathcal{U}$ 且算子在该邻域满足局部线性逆稳定下界

```math
\|F(\hat{u}) - F(u^*)\| \ge c_{\mathrm{stab}} \|\hat{u} - u^*\| \quad (\forall \hat{u} \in \mathcal{U},\ c_{\mathrm{stab}} > 0)
```

时，未缩放残差上界 $\lVert F(\hat{u}) \rVert \le \delta$ 可推出线性真解误差上界 $\lVert \hat{u} - u^{\ast} \rVert \le c_{\mathrm{stab}}^{-1} \delta$；在重根或导数退化点处（例如标量方程 $F(u) = u^2 = 0$ 在唯一真解 $u^{\ast} = 0$ 的邻域内不存在正线性常数 $c_{\mathrm{stab}}$，但恒满足精确非线性误差关系 $\lvert u - u^{\ast} \rvert = \sqrt{\lvert F(u) \rvert}$），则须具备经独立证明的局部非线性逆稳定误差界 $\lVert \hat{u} - u^{\ast} \rVert \le \omega(\lVert F(\hat{u}) \rVert)$（其中模函数 $\omega : [0, \infty) \to [0, \infty)$ 满足 $\lim_{\delta \to 0^+} \omega(\delta) = 0$）方可由残差收敛推出真解误差收敛。缺少上述线性或非线性局部逆稳定界，或缺少目标解分支定位依据时，严禁由残差趋零推断真解误差趋零：

- **病态逆不稳定反例**：标量方程 $\varepsilon z = 0$（满足 $\varepsilon > 0$）精确解为 $z^{\ast} = 0$，取固定近似解 $\hat{z} = 1$；当 $\varepsilon \to 0^+$ 时残差 $\lvert \varepsilon \hat{z} \rvert = \varepsilon \to 0$，但真解误差 $\lvert \hat{z} - z^{\ast} \rvert = 1$ 恒不减小。
- **多分支错位反例**：非线性方程 $u(u - 1) = 0$ 在指定初边值或物理选择准则下的目标解为 $u^{\ast} = 0$，而求解器跳支收敛至 $\hat{u} = 1$；此时残差 $\lvert \hat{u}(\hat{u} - 1) \rvert = 0$ 精确为零，但相对目标解的真解误差为 $1$。

**（2）参考证据独立性定界与跨层有向偏差恒等式**：

- **证据等级上限**：使用**同一离散算子或同一近似模型族**在更细离散层级上的数值解 $u_L$ 作为对比基准时，至多证明该离散方法族内部的**离散自洽收敛**，严禁将其签发为原连续问题或原命题的**真解确认**（若离散算子含系统性相容偏差而一致收敛于偏置方程 $\tilde{F}(u) = 0$ 的解，同算子加密网格差值 $\lVert u_\ell - u_L \rVert$ 仍趋于零，但相对原方程真解存在非零常数偏差）。真解确认必须依托闭合解析解、经独立验证的参考制造解、具备严格可计算后验误差上界证书的解，或离散机制正交的独立异构高精度方法交叉印证。
- **公共比较空间投射与有向偏差恒等式**：跨离散层级 $\ell$ 与精细参考层比较非嵌套网格或不同基函数空间上的解时，必须显式声明映射至公共比较空间 $\mathcal{V} _ {\mathrm{cmp}}$（如全局 $C^0$ 连续参考空间或确定的物理泛函空间）的投射算子 $P_\ell : \mathcal{V} _ \ell \to \mathcal{V} _ {\mathrm{cmp}}$。在 $\mathcal{V} _ {\mathrm{cmp}}$ 中简记 $u_\ell := P_\ell u_\ell$ 与 $u_L := P_L u_L$ 及 $u_{\mathrm{ref}} := P_{\mathrm{ref}} u_{\mathrm{ref}}$，定义精细层相对独立细网格参考解 $u_{\mathrm{ref}}$ 的**有向参考偏差**与层级 $\ell$ 相对参考解 $u_{\mathrm{ref}}$ 的有向误差 $\tau_\ell = u_\ell - u_{\mathrm{ref}}$ 的精确代数分解分别为：

```math
d_L = u_{\mathrm{ref}} - u_L, \qquad \tau_\ell = (u_\ell - u_L) - d_L
```

须严格区分**相对于细网格参考解 $u_{\mathrm{ref}}$ 的误差**与**相对于精确真解 $u^{\ast}$ 的总误差**：当未知 $d_L$ 的精确方向而仅知其范数不确定度上界 $\lVert d_L \rVert \le \eta$ 时，相对于参考解 $u_{\mathrm{ref}}$ 的观测误差范数 $\lVert \tau_\ell \rVert = \lVert u_\ell - u_{\mathrm{ref}} \rVert$ 满足双向确定性界：

```math
\max\bigl(0,\ \|u_\ell - u_L\| - \eta\bigr) \le \|\tau_\ell\| \le \|u_\ell - u_L\| + \eta
```

若细网格参考解 $u_{\mathrm{ref}}$ 本身非精确真解，而是相对于精确真解 $u^{\ast}$ 满足误差上界 $\lVert u_{\mathrm{ref}} - u^{\ast} \rVert \le \eta_{\mathrm{ref}}$，则由三角不等式：直接测得相对于参考解 $u_{\mathrm{ref}}$ 的观测误差 $\lVert \tau_\ell \rVert$ 时，相对于真解 $u^{\ast}$ 的总误差 $\lVert u_\ell - u^{\ast} \rVert$ 位于区间 $\bigl[\max(0, \lVert \tau_\ell \rVert - \eta_{\mathrm{ref}}),\thinspace \lVert \tau_\ell \rVert + \eta_{\mathrm{ref}}\bigr]$；经中间层差值 $\lVert u_\ell - u_L \rVert$ 间接估计时，相对于真解 $u^{\ast}$ 的总误差位于区间 $\bigl[\max(0, \lVert u_\ell - u_L \rVert - \eta - \eta_{\mathrm{ref}}),\thinspace \lVert u_\ell - u_L \rVert + \eta + \eta_{\mathrm{ref}}\bigr]$（当参考误差上界 $\eta_{\mathrm{ref}} = 0$，例如直接采用闭合解析真解 $u_{\mathrm{ref}} = u^{\ast}$ 时，真解误差下界简化为 $\max(0, \lVert u_\ell - u_L \rVert - \eta)$）。当观测到的层间差异满足 $\lVert u_\ell - u_L \rVert \le \eta + \eta_{\mathrm{ref}}$（或 $\lVert \tau_\ell \rVert \le \eta_{\mathrm{ref}}$）时，评估已触及参考基准的总不确定度窗口，不得继续宣称更小量级的真解误差改进。

**（3）扣除参考背景基准的有效跨度归一化**：

- 当待求目标场的计算近似解 $\hat{q}$ 为叠加于大幅值参考背景基准 $q_0$（如标准大气压背景、均匀自由流或空间非均匀静力平衡态 $q_0(x)$）之上的中小幅值扰动时，若直接以未扣除背景的全量范数 $\lVert q_{\mathrm{ref}} \rVert_w$ 作分母（例如在 $10^5\ \mathrm{Pa}$ 背景压强上叠加 $10\ \mathrm{Pa}$ 声学扰动，即使扰动完全算错为 $0$，全量相对误差仍仅为 $10^{-4}$），会严重掩盖真实扰动误差。必须采用扣除参考背景基准后的**有效跨度归一化误差比**：

```math
E_{\mathrm{span}} = \frac{\|\hat{q} - q_{\mathrm{ref}}\|_w}{\|q_{\mathrm{ref}} - q_0\|_w}
```

- **退化平衡态显式特征尺度**：在精确平衡态保持检验（well-balanced test）中，精确目标解恒等于背景基准（即 $q_{\mathrm{ref}} = q_0$），分母 $\lVert q_{\mathrm{ref}} - q_0 \rVert_w = 0$ 发生退化；此时必须显式指定具有相同物理量纲的特征尺度 $Q_{\mathrm{char}} > 0$ 按 $Q_{\mathrm{char}}^{-1} \lVert \hat{q} - q_0 \rVert_w$ 归一化，或直接按原物理单位报告有量纲绝对偏差。不同物理量纲的状态分量在未按各自特征尺度无量纲化前严禁直接平方相加求混合范数。

### 4. 端到端全周期资源计量、多查询摊销与留出集防泄漏

- **端到端全周期计量**：在同一无争用的洁净计算节点上，完整记录包含稀疏模式探测、网格或图预处理、矩阵组装与分解、自适应失败试算步回退重算及结果终验在内的**端到端真实墙钟耗时（wall-clock time）**与**峰值常驻内存或设备显存（peak memory）**；严禁仅截取热启动后单个理想内循环步耗时乘以总步数推算全程耗时。
- **多查询离线成本摊销与盈亏平衡阈值**：对于包含离线预计算、稀疏因子分解、模型降阶（Reduced-Order Modeling，简称 ROM）快照采样或代理模型训练阶段的方法，严禁隐去离线开销仅汇报在线推理耗时。必须分项披露离线总成本 $T_{\mathrm{offline}}$、单次在线全链路查询成本 $T_{\mathrm{online}}$（含参数映射、非线性项求值、高维场重构或后验残差校验）、任务实际查询次数 $N_q$，以及相对直接求解基准单次耗时 $T_{\mathrm{ref}}$ 的**盈亏平衡查询次数阈值**：

```math
N^* = \left\lceil \frac{T_{\mathrm{offline}}}{T_{\mathrm{ref}} - T_{\mathrm{online}}} \right\rceil \quad (\text{仅当 } T_{\mathrm{online}} < T_{\mathrm{ref}})
```

若非线性项未引入有效超降阶（hyper-reduction）导致在线每步仍须遍历全阶自由度而出现 $T_{\mathrm{online}} \ge T_{\mathrm{ref}}$，或任务实际查询次数 $N_q < N^{\ast}$，须如实报告全周期累计耗时 $T_{\mathrm{offline}} + N_q T_{\mathrm{online}}$ 未优于直接求解基准 $N_q T_{\mathrm{ref}}$。

- **测试留出集严格隔离与非确定性分布披露**：测试留出集（holdout set）在全实验周期内必须保持严格独立隔离，严禁参与模型拟合、特征均值与标准差归一化统计、本征正交分解基底抽取、正则化超参数网格搜索或早停（early stopping）轮次选取。凡含随机初始化、蒙特卡洛采样或多线程非结合浮点归约的算法，须固定并公开随机种子列表，报告多次独立运行的**最坏值（worst-case）**、均值或中位数及离散度区间，不得仅挑取最优单次运行结果。

---

## 二、第二级：按原问题实际附加数学结构条件触发的专项检验

以下四类专项判据**仅在原问题定义实际引入对应数学结构时触发**；原问题无该结构时严禁套用无关判据。

### 1. 不等式约束与最优性三层分离

设原变量 $u \in \mathbb{R}^n$ 受不等式约束 $g_i(u) \ge 0$（其中 $i = 1, \dots, m$）。工程与数值计算中常引入平方松弛变量 $\Delta_i \in \mathbb{R}$，将不等式改写为增广等式约束 $g_i(u) - \Delta_i^2 = 0$。验证时必须按问题是否存在目标函数以及结论声称的是“可行解”“一阶驻点”还是“最优解”严格区分三层：

**（1）第一层：无目标函数的约束可行根问题**（求 $u \in \mathbb{R}^n$ 使 $F(u) = 0$ 且 $g_i(u) \ge 0$）：

- 原问题不含最小化目标泛函，不存在拉格朗日对偶乘子与极值最优性概念。
- 仅须在原变量上独立核验未缩放等式残差 $\lVert F(\hat{u}) \rVert$、原始不等式可行性 $\min_{1 \le i \le m} g_i(\hat{u}) \ge -\tau_{\mathrm{feas}}$（若使用平方松弛，同步核验 $\lvert g_i(\hat{u}) - \hat{\Delta} _ i^2 \rvert \le \tau_{\mathrm{eq}}$），**严禁向无目标可行性问题索要对偶乘子非负或约束规范检验**。

**（2）第二层：非线性规划 $\min_{u \in \mathbb{R}^n} f(u)\ \text{s.t.}\ g_i(u) \ge 0$ 的一阶卡鲁什—库恩—塔克（KKT）驻点检验**：

- 定义拉格朗日函数 $\mathcal{L}(u, \lambda) = f(u) - \sum_{i=1}^m \lambda_i g_i(u)$ 及活跃约束指标集 $\mathcal{A}(u) = \lbrace i \in \lbrace 1, \dots, m \rbrace \mid g_i(u) = 0 \rbrace$。在平方松弛增广拉格朗日函数 $\tilde{\mathcal{L}}(u, \Delta, \lambda) = f(u) - \sum_{i=1}^m \lambda_i (g_i(u) - \Delta_i^2)$ 中，设各约束函数在驻点开邻域内连续可微（属 $C^1$，下述二阶泰勒下降论证另要求目标函数 $f$ 与活跃约束函数 $g_j$ 在该开邻域内二阶连续可微，即属 $C^2$），一阶驻点方程 $\frac{\partial \tilde{\mathcal{L}}}{\partial \Delta_i} = 2 \lambda_i \Delta_i = 0$ 自动蕴涵互补松弛，而关于松弛变量的二阶偏导为 $\frac{\partial^2 \tilde{\mathcal{L}}}{\partial \Delta_i^2} = 2 \lambda_i$：当非活跃约束在该点严格大于零（由连续性在邻域内保持严格可行）且活跃约束集满足线性无关约束规范（LICQ）时，由隐函数定理存在保持其余活跃约束 $g_j(u(\Delta_i)) = 0$（对 $j \in \mathcal{A} \setminus \lbrace i \rbrace$）且令 $g_i(u(\Delta_i)) = \Delta_i^2 > 0$ 的局部 $C^2$ 可行参数曲线，若此时 $\lambda_i < 0$，沿该松弛可行分支微扰即可使目标函数二阶严格下降（若缺乏邻域 $C^1$ 或 $C^2$ 光滑性，或活跃约束违背 LICQ，隐函数定理与二阶展开前提失效；例如同时受相反约束 $u \ge 0$ 与 $-u \ge 0$ 使可行集退化为单点 $u = 0$ 的实例中，不存在满足 $g_i > 0$ 的可行邻域分支）。因此，**在满足上述正则性前提与 LICQ 的活跃集上，对偶乘子非负 $\lambda_i \ge 0$ 仅排除沿松弛变量 $\Delta_i$ 方向的负曲率**，并不能排除沿原变量 $u$ 可行切空间方向的负曲率。
- **线性无关约束规范（LICQ）的精确逻辑角色与行归一化相对奇异值判据**：
  - 原变量活跃约束雅可比矩阵 $G_{\mathcal{A}}(u) = [\nabla g_i(u)^{\mathsf{T}}] _ {i \in \mathcal{A}} \in \mathbb{R}^{\lvert \mathcal{A} \rvert \times n}$ 的行向量线性无关（LICQ），是局部最优解必然满足一阶 KKT 条件且对应拉格朗日乘子向量唯一存在的**充分约束规范**，**而非局部或全局最优性的必要条件**（例如问题 $\min_{u \in \mathbb{R}} u\ \text{s.t.}\ u \ge 0,\ 2u \ge 0$ 在唯一全局极小点 $u^{\ast} = 0$ 处有两条共线活跃约束，活跃条数 $\lvert \mathcal{A} \rvert = 2 > n = 1$ 违背 LICQ，但最优性依然严格成立）。
  - 在近似解 $\hat{u}$ 处，为使第 $i$ 条约束乘以任意正常数 $c > 0$（即 $g_i \mapsto c g_i$）时不因量纲或量级缩放而失配，归一化前须先核实各约束特征尺度 $s_i > 0$ 严格为正且随 $c > 0$ 同比例缩放（即 $s_i \mapsto c s_i$，如取包含局部梯度范数的一阶尺度 $\lVert \nabla g_i(\hat{u}) \rVert_2 L_u$ 且 $L_u > 0$ 为原变量特征尺度，或取与 $g_i$ 同量纲且随约束乘正常数同比例缩放的物理特征量；当梯度 $\lVert \nabla g_i(\hat{u}) \rVert_2$ 与约束值 $g_i(\hat{u})$ 同时为零时，须改用由原问题定义且与 $g_i$ 同比例缩放的正特征尺度 $s_i > 0$ 或直接报告约束梯度退化待核，严禁取固定常数破坏尺度不变性、发生零除或漏选活跃退化约束），再以无量纲容差 $\varepsilon_{\mathrm{act}} > 0$ 提取近似活跃集 $\mathcal{A} _ \varepsilon = \bigl\lbrace i \thinspace\big\vert\thinspace s_i^{-1} \lvert g_i(\hat{u}) \rvert \le \varepsilon_{\mathrm{act}} \bigr\rbrace$。该比值的严格尺度不变性在精确有理数或实数算术下成立；在 IEEE 754 双精度浮点算术下，针对已求值出的约束残差值 $\hat{g} _ i = g_i(\hat{u})$ 与正特征尺度 $s_i > 0$ 的直接同比例缩放（即 $\hat{g} _ i \mapsto c \hat{g} _ i,\ s_i \mapsto c s_i$，且缩放前后均处于未发生上下溢与次正规退化的正常浮点数范围内），临界值 $\varepsilon_{\mathrm{act}}$ 附近仅存在约机器精度量级的乘除舍入敏感区，对落入该临界邻域的边界约束须结合运算舍入容差判别并先行排查次正规或下溢；若缩放发生在约束表达式内部求值之前（如含大数相消的 $g(x) = x - B$ 改写为 $c x - c B$ 后再求值），分母缩放无法抵消求值阶段放大的相消偏差，选集判别须受约束函数求值绝对误差界约束。在此基础上依次核查：① **维数与满行秩前置条件**：活跃约束条数不超过原变量维数 $\lvert \mathcal{A} _ \varepsilon \rvert \le n$，每行梯度范数 $\lVert \nabla g_i(\hat{u}) \rVert_2 > 0$ 且 $\mathrm{rank}(G_{\mathcal{A} _ \varepsilon}) = \lvert \mathcal{A} _ \varepsilon \rvert$（当 $\mathcal{A} _ \varepsilon = \varnothing$ 时内点自动满足 LICQ）；② **行归一化相对最小奇异值比例**：构造行单位化雅可比矩阵 $\tilde{G} _ {\mathcal{A} _ \varepsilon} \in \mathbb{R}^{\lvert \mathcal{A} _ \varepsilon \rvert \times n}$，其各行为 $\lVert \nabla g_i(\hat{u}) \rVert_2^{-1} \nabla g_i(\hat{u})^{\mathsf{T}}$（对 $i \in \mathcal{A} _ \varepsilon$），检验无量纲相对奇异值比：

```math
\frac{\sigma_{\min}(\tilde{G}_{\mathcal{A}_\varepsilon})}{\sigma_{\max}(\tilde{G}_{\mathcal{A}_\varepsilon})} \ge \tau_{\mathrm{licq}} > 0
```

严禁直接用未归一化的绝对最小奇异值 $\sigma_{\min}(G_{\mathcal{A} _ \varepsilon})$ 判别近共线性：对几乎平行的两条约束梯度 $(1, 0)$ 与 $(1, 10^{-8})$，若将两约束同时乘以尺度因子 $10^{9}$，绝对最小奇异值会被人为放大至 $\approx 7.07$，唯独行归一化后的相对奇异值比 $\frac{\sigma_{\min}(\tilde{G})}{\sigma_{\max}(\tilde{G})} \approx 5 \times 10^{-9}$ 保持尺度不变并准确检出近似秩亏。

**（3）第三层：局部或全局最优性确认及两则最小反例**：

- 一阶 KKT 条件（即使同时满足 LICQ 与 $\lambda_i > 0$）仅给出**一阶驻点**，严禁据此直接签发局部极小或全局极小结论。
- **严格局部极小充分条件**：设严格活跃集为 $\mathcal{A} _ + = \lbrace i \in \mathcal{A}(u^{\ast}) \mid \lambda_i^{\ast} > 0 \rbrace$，退化活跃集为 $\mathcal{A} _ 0 = \lbrace i \in \mathcal{A}(u^{\ast}) \mid \lambda_i^{\ast} = 0 \rbrace$，可在如下临界锥上验证二阶充分条件：

```math
\mathcal{C}(u^*, \lambda^*) = \bigl\{d \in \mathbb{R}^n \;\big|\; \nabla g_i(u^*)^{\mathsf{T}} d = 0\ (\forall i \in \mathcal{A}_+),\ \nabla g_i(u^*)^{\mathsf{T}} d \ge 0\ (\forall i \in \mathcal{A}_0)\bigr\}
```

对一切 $d \in \mathcal{C}(u^{\ast}, \lambda^{\ast}) \setminus \lbrace 0 \rbrace$ 若有 $d^{\mathsf{T}} \nabla_{uu}^2 \mathcal{L}(u^{\ast}, \lambda^{\ast}) d > 0$，则 $u^{\ast}$ 为严格局部极小点（注意该条件是充分非必要的：例如 $\min_{u \ge 0} u^4$ 在 $u^{\ast} = 0$ 处二阶导数为零但仍为高阶退化严格极小，退化情形需另作高阶或局部邻域直接比较分析）。

- **全局极小确认**：须额外证明问题属于凸规划（定义域凸、目标函数 $f$ 凸且所有不等式约束函数 $g_i$ 凹，从而可行集 $\lbrace u \mid g_i(u) \ge 0 \rbrace$ 为凸集；注意平方松弛等式 $g_i(u) - \Delta_i^2 = 0$ 在 $(u, \Delta)$ 增广空间中一般不保持原不等式可行集的凸性，凸性必须在原始不等式表述上核实，当满足凸规划条件时任意一阶 KKT 点即为全局极小点，Slater 内点条件进一步保证零对偶间隙与乘子存在性），或提供独立可计算的全局对偶下界 $L_{\mathrm{dual}}$ 并验证原始目标值与对偶下界之差满足最优性间隙容差 $f(\hat{u}) - L_{\mathrm{dual}} \le \varepsilon_{\mathrm{opt}}$（精确全局最优须满足 $f(u^{\ast}) = L_{\mathrm{dual}}$），或直接在整个原始可行集 $\mathcal{F} = \lbrace u \in \mathbb{R}^n \mid g_i(u) \ge 0,\ i = 1, \dots, m \rbrace$ 上给出无需局部线性化的解析不等式或精确代数分解证明对任意 $u \in \mathcal{F}$ 恒有 $f(u) \ge f(u^{\ast})$。
- **必查最小反例 1（满足 LICQ 与一阶 KKT 的严格局部极大点）**：

```math
\min_{u \in \mathbb{R}} f(u) = -u^2 \quad \text{s.t.} \quad g(u) = u \ge 0
```

在 $u^{\ast} = 0$（松弛变量 $\Delta^{\ast} = 0$）处：活跃集 $\mathcal{A}(0) = \lbrace 1 \rbrace$，梯度 $\nabla g(0) = 1 \neq 0$ 严格满足 LICQ；取 $\lambda^{\ast} = 0 \ge 0$，有 $\nabla f(0) - \lambda^{\ast} \nabla g(0) = 0$ 与 $g(0) = 0$ 及 $\lambda^{\ast} g(0) = 0$，完整满足全部一阶 KKT 条件。但对任意可行点 $u = \delta > 0$ 均有 $f(\delta) = -\delta^2 < 0 = f(0)$，故 $u^{\ast} = 0$ 是可行域上的**严格局部极大点**（此处 $\mathcal{A} _ 0 = \lbrace 1 \rbrace$，临界锥 $\mathcal{C} = \lbrace d \ge 0 \rbrace$，对任意 $d > 0$ 有 $d^{\mathsf{T}} \nabla_{uu}^2 \mathcal{L}(0, 0) d = -2 d^2 < 0$，违背二阶必要与充分条件）。

- **必查最小反例 2（满足 LICQ、严格互补 $\lambda^{\ast} > 0$ 与一阶 KKT 的切向鞍点）**：

```math
\min_{(x, y) \in \mathbb{R}^2} f(x, y) = x - y^2 \quad \text{s.t.} \quad g(x, y) = x \ge 0
```

在 $(x^{\ast}, y^{\ast}) = (0, 0)$（松弛 $\Delta^{\ast} = 0$）处，梯度 $\nabla g(0, 0) = (1, 0)^{\mathsf{T}}$ 严格满足 LICQ；取严格正对偶乘子 $\lambda^{\ast} = 1 > 0$，有 $\nabla f(0, 0) - \lambda^{\ast} \nabla g(0, 0) = (1, 0)^{\mathsf{T}} - (1, 0)^{\mathsf{T}} = (0, 0)^{\mathsf{T}}$，且沿松弛变量方向曲率 $2\lambda^{\ast} = 2 > 0$。然而此时 $\mathcal{A} _ + = \lbrace 1 \rbrace$，临界锥为约束切空间 $\mathcal{C} = \lbrace (0, d_y)^{\mathsf{T}} \mid d_y \in \mathbb{R} \rbrace$，对任意非零切向向量 $d = (0, d_y)^{\mathsf{T}} \in \mathcal{C} \setminus \lbrace 0 \rbrace$（即 $d_y \neq 0$），拉格朗日海森二次型为 $d^{\mathsf{T}} \nabla_{uu}^2 \mathcal{L}(0, 0) d = -2 d_y^2 < 0$；对任意 $\delta \neq 0$ 沿可行路径 $(0, \delta)$ 有 $f(0, \delta) = -\delta^2 < 0 = f(0, 0)$，沿可行法向 $(\delta, 0)$（取 $\delta > 0$）有 $f(\delta, 0) = \delta > 0$，故 $(0, 0)$ 是约束流形上的鞍点而非局部极小点。

### 2. 精确有理数域 $\mathbb{Q}$ 代数结构检验与浮点双向边界

当算子构造系数、局部刚度或耗散双线性型矩阵 $A \in \mathbb{Q}^{n \times n}$、求积节点权重 $\lbrace w_j \rbrace _ {j=1}^Q \subset \mathbb{Q}$ 或离散算子代数恒等式由解析有理数精确给出时，可在有理数域（如 Python 标准库 `fractions.Fraction`）执行零舍入代数核验：

**（1）对称半正定矩阵（PSD）的对称舒尔补 $LDL^{\mathsf{T}}$ 充要判据**：矩阵 $A \in \mathbb{Q}^{n \times n}$ 在实数域上对称半正定（即 $A = A^{\mathsf{T}}$ 且 $\forall v \in \mathbb{R}^n,\ v^{\mathsf{T}} A v \ge 0$），当且仅当同时满足以下两条：

- **条件 ①（精确对称性）**：对一切 $1 \le i, j \le n$，有 $A_{i,j} = A_{j,i}$（非对称矩阵如 $[1, 2;\thinspace 0, 1]$ 的二次型 $x_1^2 + 2 x_1 x_2 + x_2^2 = (x_1 + x_2)^2 \ge 0$ 虽非负，但不属对称矩阵范畴，必须先行检验 $A = A^{\mathsf{T}}$）。
- **条件 ②（逐步当前舒尔补主元与零主元整列归零条件）**：初始化当前舒尔补矩阵 $S^{(1)} := A$，依次对 $k = 1, 2, \dots, n$ 检查**当前舒尔补矩阵 $S^{(k)}$** 的对角主元 $d_k := S^{(k)} _ {k,k}$：必须满足 $d_k \ge 0$（一旦 $d_k < 0$ 则非半正定）；**每当出现奇异零主元 $d_k = 0$ 时，当前舒尔补矩阵 $S^{(k)}$ 在第 $k$ 列与第 $k$ 行的全部剩余非对角元必须精确为零**：

```math
\forall i \in \{k+1, \dots, n\}, \quad S^{(k)}_{i,k} = S^{(k)}_{k,i} = 0
```

满足该条件时，该自由度在当前舒尔补中已完全解耦，令 $S^{(k+1)} := S^{(k)}$ 并**跳过第 $k$ 步消元**；若存在某个 $i > k$ 使得 $S^{(k)} _ {i,k} \neq 0$，则对应二阶主子阵 $[0, S^{(k)} _ {k,i};\thinspace S^{(k)} _ {i,k}, S^{(k)} _ {i,i}]$ 的行列式为 $-(S^{(k)} _ {i,k})^2 < 0$，必含负特征值（例如三阶对称矩阵 $A = [1, 1, 0;\thinspace 1, 1, 1;\thinspace 0, 1, 1]$ 原矩阵并无零对角元，但经 $k = 1$ 消元后当前舒尔补在右下 $2 \times 2$ 块变为 $[0, 1;\thinspace 1, 1]$，出现 $d_2 = 0$ 而 $S^{(2)} _ {3,2} = 1 \neq 0$，立即检出非半正定）；当 $d_k > 0$ 时，对所有 $i, j \in \lbrace k+1, \dots, n \rbrace$ 精确更新下一步舒尔补 $S^{(k+1)} _ {i,j} := S^{(k)} _ {i,j} - d_k^{-1} S^{(k)} _ {i,k} S^{(k)} _ {k,j}$。

**（2）正权求积与分部求和（SBP）离散算子恒等式**：

- 保凸组合极值与离散熵不等式依赖的正权求积规则：当求积节点与权重均属于有理数域（满足 $\xi_j \in \mathbb{Q}^m,\ w_j \in \mathbb{Q}$，如 Newton–Cotes 规则，以及区间 $[-1, 1]$ 上节点为 $\lbrace -1, 0, 1 \rbrace$、权重为 $\bigl\lbrace \frac{1}{3}, \frac{4}{3}, \frac{1}{3} \bigr\rbrace$ 的三点规则等部分低阶 Gauss–Lobatto 规则）时，直接在 $\mathbb{Q}$ 上精确核验每个节点权重 $w_j > 0$（或非负 $w_j \ge 0$）且 $\sum_{j=1}^Q w_j = \lvert \hat{K} \rvert$，以及在该求积公式自身声明的多项式空间（对多重指标 $\alpha = (\alpha_1, \dots, \alpha_m) \in \mathbb{N} _ 0^m$ 与声明精确阶 $p$，按公式定义取总次数 $\lvert \alpha \rvert = \sum_{r=1}^m \alpha_r \le p$ 或张量积逐分量次数 $\max_{1 \le r \le m} \alpha_r \le p$）内恒有 $\sum_{j=1}^Q w_j \xi_j^\alpha = \int_{\hat{K}} \xi^\alpha\thinspace \mathrm{d}\xi$；当节点或权重含无理数（如两点及以上 Gauss–Legendre 规则或四点及以上高阶 Gauss–Lobatto 规则含无理代数根 $\xi_j \notin \mathbb{Q}$）时，严禁将 IEEE 754 浮点近似值直接转为 `Fraction` 充当精确有理核验，须在对应代数扩张数域中按精确代数消元证明矩恒等式或采用受控高精度算术处理，并在浮点实现中单独核验双精度求积矩残差量级。
- 分部求和（Summation-By-Parts，简称 SBP）一阶导数算子 $(H, D, B)$ 须在 $\mathbb{Q}$ 上精确满足范数矩阵 $H = H^{\mathsf{T}}$ 对称正定（全部 $d_k > 0$）、边界算子对称且满足代数恒等式 $H D + (H D)^{\mathsf{T}} = B$。

**（3）有理数域精确检验与 IEEE 754 浮点算术的双向边界**：

- **方向 A（矩阵秩的下半连续性导致浮点舍入产生虚假有理满秩）**：精确秩亏矩阵 $M_0 = \mathrm{diag}(1, 0)$ 在 IEEE 754 双精度组装中受到 $2^{-53}$ 舍入扰动变为 $\tilde{M} = \mathrm{diag}(1, 2^{-53})$，若将浮点数值直接转入 $\mathbb{Q}$ 做精确消元，会得到 $d_2 = 2^{-53} > 0$ 的“精确满秩正定”假象；因此对来源于浮点运算的矩阵，不得用有理精确秩替代相对奇异值条件数分析。
- **方向 B（半正定边界脆弱性与亚机器精度负特征值吞没）**：在 $\mathbb{Q}$ 上精确半正定且含零特征值的奇异刚度或耗散矩阵，在浮点乘法累加中受 $-10^{-16}$ 量级舍入误差扰动即可产生微小负特征值；反之，二阶对称不定矩阵 $[0, 10^{-20};\thinspace 10^{-20}, 1]$ 具有精确负特征值 $\approx -10^{-40}$，在双精度特征值分解中因 $1 + 10^{-40} == 1.0$ 易被舍入吞没，而在 $\mathbb{Q}$ 舒尔补判据下由 $d_1 = 0,\ S^{(1)} _ {2,1} = 10^{-20} \neq 0$ 无损检出。

### 3. 参数延拓路径追踪

对单参数非线性方程组 $F(u, \mu) = 0$（其中 $u \in \mathbb{R}^n,\ \mu \in \mathbb{R}$，为与第一节不等式对偶乘子 $\lambda_i$ 保持全文符号一符一义，本节以 $\mu$ 表示延拓控制参数）采用伪弧长（pseudo-arclength）或自然同伦延拓追踪解流形分支 $(u(s), \mu(s))$ 时：

- **有向弧长参数 $s$ 与控制参数 $\mu(s)$ 的角色区分**：必须严格区分沿解曲线推进的**有向弧长进程参数 $s$**、物理控制或载荷参数 $\mu(s)$ 与瞬态动力学演化时间 $t$。沿同一光滑延拓路径，弧长参数 $s$ 必须严格单调递增（即 $s_0 < s_1 < \dots < s_K$）；而 $\mu(s)$ 在鞍结折叠极限点（fold or limit point，满足 $\dot{\mu}(s^{\ast}) = 0$）处**允许合法折返改变单调增减方向**（在正则折叠点处增广雅可比非奇异，应通过相邻步切向参数分量 $\dot{\mu}(s)$ 变号与原雅可比 $D_u F$ 最小奇异值趋零识别折叠点），这正是弧长延拓克服固定 $\mu$ 步进奇异性的核心机制。
- **切向连续性与增广雅可比简单分岔联合监测**：监测相邻两步单位增广切向量 $t^{(k)} = (\dot{u}^{(k)}, \dot{\mu}^{(k)})^{\mathsf{T}} \in \mathbb{R}^{n+1}$ 的正内积 $\langle t^{(k-1)}, t^{(k)} \rangle > 0$ 仅作**局部推进方向连续性检查**（用于拦截牛顿校正步在折叠点附近反向折回已走过的路径段），不足以阻止较大预测步或病态校正步跨支跳至远端切向近似同向的另一解支，故必须配合自适应弧长步长上界、预测—校正状态距离上界及目标解支邻域定位联合约束。**仅监测切向量内积连续不能识别切向不变的简单分岔点（simple bifurcation）**：例如跨临界分岔系统 $F(u_1, u_2, \mu) = (u_1,\ u_2(\mu - u_2))^{\mathsf{T}} = 0$，沿平凡主支 $(u_1(s), u_2(s), \mu(s)) = (0, 0, s)$ 从 $s = -1$ 推进至 $s = +1$，单位切向量恒为 $(0, 0, 1)^{\mathsf{T}}$，相邻切向量内积恒等于 $1$ 毫无跳变，但在 $\mu = 0$ 处次级非平凡分支 $(0, \mu, \mu)$ 已经横截分出，其增广雅可比矩阵满足：

```math
\mathcal{J}(s) = \begin{pmatrix} D_u F & D_\mu F \\ \dot{u}^{\mathsf{T}} & \dot{\mu} \end{pmatrix} = \mathrm{diag}(1, s, 1), \qquad \det \mathcal{J}(s) = s
```

在穿过 $s = 0$ 时行列式严格变号。注意大步长仅检查离散点奇异值（如仅采样 $s = \pm 1$ 时 $\sigma_{\min}(\mathcal{J}(\pm 1)) = 1$）会漏检跨零点，而采样点恰好命中分岔点（如采样 $s \in \lbrace -1, 0, +1 \rbrace$ 时 $\det \mathcal{J}(0) = 0$）会使严格不等式乘积为零；因此路径追踪必须以弧长步长 $\Delta s_k = s_k - s_{k-1}$ 充分解析并隔离孤立奇异临界点为前提（若单个粗步长同时跨越偶数个相邻简单分岔点，行列式连续偶数次变号使步端乘积仍为正，仅凭端点符号无法检出，须配合自适应步长上界与奇异值变化率加密控制），**同时联合监测三项分岔加密触发条件——相邻步增广雅可比行列式变号 $\det \mathcal{J}(s_{k-1}) \cdot \det \mathcal{J}(s_k) < 0$、行列式绝对值不超过阈值 $\lvert \det \mathcal{J}(s_k) \rvert \le \tau_{\mathrm{det}}$ 或当前步最小奇异值近零 $\sigma_{\min}(\mathcal{J}(s_k)) \le \tau_{\mathrm{bif}}$，任一条件触发均须加密弧长步二分定位奇异候选点（当仅由后两项近零阈值触发而区间端点行列式未变号时，二分收缩至最小步长下限 $h_{\min} > 0$ 或区间容差即停止；若收缩区间内行列式全程未变号且最小奇异值仅取得严格正局部极小值，则记为非奇异近退化陡峭区并恢复常规推进，不误报为分岔点）**，并在每个输出路径点上回到**未缩放原方程 $F(u^{(k)}, \mu^{(k)})$** 独立核验残差范数；执行分岔分支切换（如沿零特征向量切向微扰或求解代数分岔方程）后，还须在未缩放原方程上确认校正步实际收敛至与原主支相异的实解支（核实同控制参数或有限邻域内新旧分支距离显著大于代数求解容差，防止微扰在牛顿校正中重新收敛至原主支，或将如 $F(u, \mu) = u(u^2 + \mu^2) = 0$ 在原点雅可比奇异但实数域仅单一解支 $u = 0$ 的孤立奇异点误判为分岔）。

### 4. 连续算子离散化、渐近收敛阶与特定连续介质物理结构

仅当原问题涉及将连续微分、积分或变分算子方程 $F(u) = 0$ 在空间网格或时间步长尺度 $h > 0$ 上离散化为有限维近似系统 $F_h(u_h) = 0$ 时，依次核查下列要求：

**（1）代数求解误差与离散截断误差分离及一致逆稳定界**：

- 迭代线性或非线性代数求解器的停机残差容差须显著小于当前网格最细层级的目标离散截断误差（通常至少低 $2$ 至 $3$ 个数量级），防止代数残差平台期伪造收敛停滞或扭曲观测阶。
- **由相容性与两点逆稳定性估计真解误差**。设 $F_h : \mathcal{X} _ h \to \mathcal{Y} _ h$ 为赋范离散空间之间的映射，阶数 $q > 0$，且 $\lVert F_h(I_h u^{\ast}) \rVert_{\mathcal{Y} _ h} = O(h^q)$。对每个 $0 < h \le h_0$，须先确认离散解 $u_h$ 与目标真解的投影 $I_h u^{\ast}$ 同属凸邻域 $\mathcal{B} _ h$。若存在与 $h$ 无关的 $C > 0$，使任意 $v_h, w_h \in \mathcal{B} _ h$ 满足两点间一致逆 Lipschitz 下界并由此给出真解逼近界：

```math
\|F_h(v_h)-F_h(w_h)\|_{\mathcal{Y}_h} \ge C^{-1}\|v_h-w_h\|_{\mathcal{X}_h}, \qquad \|u_h-I_h u^*\|_{\mathcal{X}_h}\le C\bigl(\|F_h(u_h)\|_{\mathcal{Y}_h}+\|F_h(I_h u^*)\|_{\mathcal{Y}_h}\bigr)
```

因此精确离散解（满足 $F_h(u_h) = 0$）或代数残差为 $O(h^q)$ 的近似解均有全局真解逼近阶 $\lVert u_h - I_h u^{\ast} \rVert_{\mathcal{X} _ h} = O(h^q)$。该估计以两点所属分支已定位为前提，不保证离散解存在。

- **小球上的充分条件**。另一种验证方法是取包含这两点、中心为 $a_h$ 的半径 $R$ 球 $\mathcal{B} _ h$。设 $F_h$ 在球的开邻域内连续可微，且满足逐点导数逆的一致上界：

```math
\sup_{0 < h \le h_0} \sup_{w_h \in \mathcal{B}_h} \bigl\|DF_h(w_h)^{-1}\bigr\|_{\mathcal{Y}_h \to \mathcal{X}_h} \le C < \infty
```

若 $DF_h$ 局部 Lipschitz 连续，球内任意两点均满足 $\lVert DF_h(v_h) - DF_h(w_h) \rVert_{\mathcal{X} _ h \to \mathcal{Y} _ h} \le L \lVert v_h - w_h \rVert_{\mathcal{X} _ h}$（其中 $L > 0$ 与 $h$ 无关），且满足 Kantorovich 型逆映射半径约束 $R < (2CL)^{-1}$，则令 $d = v_h - w_h$，沿线段积分可得：

```math
\left\|F_h(v_h)-F_h(w_h)-DF_h(a_h)d\right\|_{\mathcal{Y}_h} \le \int_0^1 L\|w_h+td-a_h\|_{\mathcal{X}_h}\|d\|_{\mathcal{X}_h}\,dt \le LR\|d\|_{\mathcal{X}_h}
```

由 $\lVert DF_h(a_h) d \rVert_{\mathcal{Y} _ h} \ge C^{-1} \lVert d \rVert_{\mathcal{X} _ h}$，两点差的下界系数可取 $C^{-1} - LR \ge (2C)^{-1}$，故上式误差估计中的常数可取 $2C$。

- **逐点导数逆有界未必单射**。在以原点为中心、半径满足 $\pi \le R < \infty$ 的二维欧氏闭球上，映射 $F(x, y) = e^x(\cos y, \sin y)$ 的导数是旋转矩阵乘以 $e^x$，故 $\lVert DF(x, y)^{-1} \rVert_2 = e^{-x} \le e^R$。但 $F(0, \pi) = F(0, -\pi) = (-1, 0)$，两点相距 $2\pi$，任何正的两点下界均不成立。单层网格上雅可比矩阵非奇异也不能保证加密时的收敛阶。

**（2）渐近区单调细化序列与非主导截断误差零空间参考解**：

- 渐近收敛阶必须在**已进入渐近区（步长 $h$ 充分解析解的最小光滑特征尺度）的至少三套严格单调细化序列**（满足 $h_0 > h_1 > h_2 > \dots > 0$，加密比有界远离 $1$）上检验：误差范数 $e_k$ 必须逐级严格单调递减（满足 $e_0 > e_1 > e_2 > \dots$），且至少两个相邻加密区间的局部观测阶 $p_k = \frac{\ln(e_{k-1} e_k^{-1})}{\ln(h_{k-1} h_k^{-1})}$ 一致收敛于理论设计阶 $q$。严禁仅截取最细两套网格的两点斜率，或对非单调锯齿波动序列做最小二乘直线拟合充当渐近阶。
- **参考解零空间防退化准则**：采用闭合解析解或人造解方法（MMS）验证 $q$ 阶精度时，必须**直接依据离散格式实际主导截断误差算子的零空间选取制造解**，确保所选参考解在每个空间坐标与时间变量方向均不落入该主导截断误差算子的零空间（例如常系数纯二阶导数三点中心差分的二阶主导截断余项正比于 $\partial_x^4 u^{\ast}$，选用三次及以下多项式会导致 $\partial_x^4 u^{\ast} \equiv 0$ 而测出机器精度伪超收敛；含变系数、零阶反应项或积分算子的格式亦须按其实际主导截断余项算子核定非零空间条件）。通常宜选用各阶偏导数处处非平凡的超越光滑函数（如含相移的非对称三角或指数函数组合）并覆盖非齐次初边值与弯曲坐标变换项。

**（3）全场积分守恒不蕴涵离散范数稳定或逐点有界的最小反例**：

- **守恒不蕴涵逐点非负与 $L^2$ 有界**：两等权控制体状态由 $u^{(0)} = (0, 1)$ 更新为 $u^{(1)} = (-\varepsilon, 1 + \varepsilon)$（取 $\varepsilon > 0$），全场离散积分 $\sum_j u_j$ 恒等于 $1$（精确守恒），但离散平方和增至 $1 + 2\varepsilon + 2\varepsilon^2 > 1$ 且出现负值 $-\varepsilon < 0$；
- **守恒且能量耗散仍不蕴涵逐点极值不越上界**：三等权控制体状态由 $u^{(0)} = (1, 1, 0)$ 更新为 $u^{(1)} = \bigl(\frac{6}{5}, \frac{2}{5}, \frac{2}{5}\bigr)$，全场离散积分保持 $2$ 不变，离散平方和由 $2$ 严格下降至 $\frac{44}{25} = 1.76 < 2$（满足 $L^2$ 能量耗散），但第一分量由 $1$ 越过初值最大值升至 $\frac{6}{5} > 1$（违背离散极值原理）。

**（4）特定连续介质物理结构检验（仅在控制方程本身具备该结构时前置声明并报告）**：

- **散度型守恒律**：控制方程可写为散度通量平衡（且边界为周期、封闭无通量或精确计量净边界通量）时，按原物理量纲报告单步最大与全程累计**未归一化绝对守恒残差**并注明系统初始总量基准；对于非守恒几何曲率流、无散度守恒形式的特征值谱问题或特定色散方程，不强制采用质量与动量守恒判据，改为报告该方程内禀的几何物理不变量或避免零特征值除零的广义特征对 $(v, \mu_{\mathrm{eig}})$ 残差：当分母 $D_{\mathrm{eig}} = \max(\lVert A \rVert \lVert v \rVert, \lvert \mu_{\mathrm{eig}} \rvert \lVert M v \rVert) > 0$ 时报告相对残差 $\frac{\lVert A v - \mu_{\mathrm{eig}} M v \rVert}{\max(\lVert A \rVert \lVert v \rVert,\ \lvert \mu_{\mathrm{eig}} \rvert \lVert M v \rVert)}$，当零算子伴零特征值（或 $M v = 0$）使分母 $D_{\mathrm{eig}} = 0$ 时直接退回报告未归一化绝对残差 $\lVert A v - \mu_{\mathrm{eig}} M v \rVert$。
- **状态凸不变域与标量极值原理**：当连续解具备物理容许凸不变域（如可压缩流体密度 $\rho > 0$、内能 $\rho e > 0$，相场或组分体积分数 $c \in [0, 1]$）或标量极值原理时，必须联合监测并报告初值、每个时间步末、多级龙格-库塔时间推进方法族的**全部内部中间子步**以及高阶单元内部**全部求积节点或配置点**的全程极值，确认由离散格式内禀凸组合性质（如正权求积与 Courant–Friedrichs–Lewy（CFL）步长条件）自然保持有界，严禁步后人为截断。
- **跨相传质与化学反应的热力学参考零点**。对于没有跨相质量转移与化学反应的封闭单相流，比内能零点 $u_0$ 与比熵零点 $s_0$ 只引入常数平移。含相变传质或化学反应源项时，须在构造连续本构关系前统一参考零点。
  - **单组分纯相或互不混溶的纯物质分相**。在公共饱和参考态 $(T_{\mathrm{sat}}, p_{\mathrm{sat}})$，同时配准两相比内能参考零点 $(u_{0,\alpha}, u_{0,\beta})$ 与比熵参考零点 $(s_{0,\alpha}, s_{0,\beta})$，使两相比吉布斯自由能（按单位质量计的化学势）满足 $\mu_\alpha - \mu_\beta = (h_\alpha - T_{\mathrm{sat}} s_\alpha) - (h_\beta - T_{\mathrm{sat}} s_\beta) = 0$。
  - **熵差偏移**。若只配准潜热 $h_\beta - h_\alpha = L_{\mathrm{vap}}$，而比熵差存在常数偏移 $\delta s = (s_\beta - s_\alpha) - \frac{L_{\mathrm{vap}}}{T_{\mathrm{sat}}} \ne 0$，则按 $\mu_\alpha - \mu_\beta$ 的方向，化学势差的偏移为 $+T\thinspace \delta s$。在饱和参考态代入可得 $\mu_\alpha - \mu_\beta = -L_{\mathrm{vap}} + T_{\mathrm{sat}}\bigl(\frac{L_{\mathrm{vap}}}{T_{\mathrm{sat}}} + \delta s\bigr) = +T_{\mathrm{sat}}\thinspace \delta s$，因而产生虚假的相变驱动力。
  - **多组分混合物的跨相传质或化学反应**。采用统一的质量基准或摩尔基准，逐组分配准标准生成焓与标准熵参考零点。
- **薄耗散过渡层 $\ell_\nu > 0$ 与零耗散有界变差奇异面 $\ell_\nu \to 0^+$ 连续模型区分**：当问题含陡峭梯度层、相界面或激波接触间断时，必须先在连续控制方程与函数空间层面明确研究者选定的物理模型——① **保留正耗散特征尺度的连续过渡层模型**（满足 $\ell_\nu > 0$）：控制方程显式含有黏性、热传导或相场扩散项，连续精确解光滑，下游离散验证若要观测到 $q$ 阶渐近设计阶，连续解须具相应高阶光滑度且网格步长须充分解析耗散内层（满足 $h \ll \ell_\nu$；在欠解析粗网格区 $h \gtrsim \ell_\nu$ 不得宣称渐近阶）；② **取零耗散极限的有界变差奇异超曲面模型**（取极限 $\ell_\nu \to 0^+$）：将薄层理想化为零测度间断超曲面，连续熵弱解属有界变差空间 $BV \setminus C^0$；对于固定网格、非显式追踪间断位置的离散格式，除间断面恰好与静止网格单元界面精确重合的分片常数特例外，一般移动或斜交间断不存在全局一致逐点 $L^\infty$ 收敛，且在离散格式满足相容性、总变差有界或单调熵稳定等非线性稳定性以及 Courant–Friedrichs–Lewy（CFL）时间步稳定条件的前提下，全局 $L^1$ 收敛率上限仍受间断特征族制约（例如稳定格式求解一维孤立非线性自陡峭激波时全局 $L^1$ 误差最佳为 $O(h)$；求解线性退化接触间断时，在一般网格与一般严格小于 $1$ 的正 Courant–Friedrichs–Lewy（CFL）数下，一阶单调格式的全局 $L^1$ 误差阶为 $O\bigl(h^{\frac{1}{2}}\bigr)$，满足 Kreiss $(q+1)$ 阶耗散条件与稳定条件的单步 $q$ 阶线性对流格式约为 $O\bigl(h^{\frac{q}{q+1}}\bigr)$，因多步非耗散 $L^1$ 稳定高阶格式可退化至 $\Omega\bigl(h^{\frac{1}{2}}\bigr)$，且特殊单位 CFL 数精确平移网格除外，故不解释为无条件最高阶；若离散格式欠稳定或违反 CFL 条件则 $L^1$ 收敛亦无从保证；若采用显式追踪间断位置的格式则须另行单独检验间断位置误差与分片光滑域收敛阶），此时固定网格格式的下游验证须转向弱形式积分跳跃关系（Rankine–Hugoniot 条件）、离散熵不等式耗散方向以及未受间断特征线下游误差传播污染的光滑子域高阶收敛检验。
