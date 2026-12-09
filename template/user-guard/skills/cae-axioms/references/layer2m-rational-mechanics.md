# 第 2M 层：正测度理性力学与热力学签名库（演进基线）

> 状态：`evolving`（承接第 0 层 [layer0-sequent-kernel.md](layer0-sequent-kernel.md) 与第 1 层 [layer1-math-computation.md](layer1-math-computation.md) 连续数学签名；零离散数值格式、零具体算例。允许依据严格数学物理反例与公开审查意见原地修订）。

## 零、单向依赖边界与两级签名切分

1. **单向依赖与物理隔离范围**：本层导入第 0 层相继式内核与第 1 层第一、二节连续数学签名（不引入第 1 层第三节有限计算前提 `C1–C3`），并在涉及跨时空实验规律平稳与粗粒化尺度窗口时对接第 `2E` 层 `D1–D2` 接口。任何历史力学或热力学文献中的经验写法一旦与第 0、1 层端口类型或守恒律冲突，即按上游端口失配或矛盾排除；国际通行定律冠名（如 Cauchy、Gibbs、Onsager-Casimir）仅作术语定位。
2. **第一级无条件收支与第二级条件闭合的严格分离**：在满足物理连续介质测度下界 $\mu(K) \ge V_{\min} > 0$ 的区域族上，从微观自由度到有限个宏观广延量的粗粒化呈多对一映射。本层将物理签名严格切分为两级：
   - **第一级（无条件积分收支与时空对称群签名，一节）**：正测度下界、广延可加性、界面交换抵消与惯性群等变表示。其输出不依赖局域热力学平衡，但单凭自身对界面本构通量留有显式未证开放前提缺口。
   - **第二级（尺度条件性平衡态凹势与不可逆耗散本构签名，二至三节）**：仅在显式声明微观弛豫时间远小于宏观演化尺度及正温度守卫下生效，超出弛豫窗口调用即构成守卫缺失。

## 一、正测度积分收支与惯性时空对称群签名（第一级）

1. **正测度载体与广延可加性签名**（接第 1 层 `一.3`、`二.1`）
   宏观连续介质的基本空间载体固定为具备规则边界（分片光滑或有限周长）且满足硬正测度守卫 $\mu(K) \ge V_{\min} > 0$ 的有界区域族 $\mathcal{R}$（严禁对同一区域族同时接入第 1 层 `二.1` 的零测度收缩守卫 $\mu(K) \to 0$，否则直接触发根层矛盾）。守恒广延量 $\mathbf{\Phi}(K, t)$ 在不交区域 $K_1 \cap K_2 = \emptyset$（明确共享边界奇异面归属后）上窄输出精确有限可加等式 $\mathbf{\Phi}(K_1 \cup K_2, t) = \mathbf{\Phi}(K_1, t) + \mathbf{\Phi}(K_2, t)$（见 `GalileanBox.lean` 与 `MechanicsSignatures.lean`）。

2. **相对边界通量交换与奇异张力界面完整平衡签名**
   - **无奇异储量横截界面反对称抵消**：相邻不交区域 $K_1, K_2$ 共享的有向面片 $\Sigma \subset \partial K_1 \cap \partial K_2$ 在不重合于承载面内储量或面张力的余维 1 奇异界面时，两侧总交换通量窄输出严格反对称等式 $\mathcal{F}(\Sigma; K_1 \to K_2) = -\mathcal{F}(\Sigma; K_2 \to K_1)$，合并域内部通量精确对消。
   - **携带面储量或相变通量的奇异界面收支**：当 $\Sigma$ 重合于携带表面储量或面张力的移动界面时，两侧体相跨移动界面的相对总通量跳跃与 $\Sigma$ 自身广延量变化率及周界 $\partial\Sigma$ 线通量精确平衡。在平面零曲率（或已扣除毛细跳跃）、无面动量惯性且法向黏性与电磁应力跳跃为零（$[\tau_{nn}] = 0$）的稳态守卫下，跨界面相变质量通量 $j = \rho(u_n - V_\Gamma)$ 的法向动量平衡窄输出完整代数等式 $[p] + j[u_n] = 0$。当 $j \neq 0$ 且两侧比容跳跃非零（$[1/\rho] \neq 0$，即 $[u_n] \neq 0$）时，遗漏动量对流项的静态等压断言 $[p] = 0$ 直接证伪（见 `MechanicsSignatures.lean`）。

3. **洛伦兹母群与低速伽利略线性群表示签名**
   严格区分惯性系精确动力学对称群、本构关系的含时刚体标架材料客观性（$\mathbf{D}' = \mathbf{Q}\mathbf{D}\mathbf{Q}^\top,\;\boldsymbol{\sigma}' = \mathbf{Q}\boldsymbol{\sigma}\mathbf{Q}^\top$）以及旋转周期与内弛豫可比时的真实物理回旋耦合，禁止在同一方程组中同阶拼接服从不同惯性时空群的子算子：
   - **洛伦兹-庞加莱母群签名**：保留有限光速 $c$ 与电磁场动量及位移电流时，孤立物质与电磁场总四维能量-动量张量及四维电流在超曲面边界上守恒。无未补偿内禀自旋通量时总能量-动量张量对称 $T^{\mu\nu}_{\mathrm{tot}} = T^{\nu\mu}_{\mathrm{tot}}$。
   - **伽利略线性表示与正质量质心分解签名**：低速解耦极限下，广延状态 $\mathbf{X} = (M_1,\dots,M_{N_c}, \mathbf{Q}, E)$（总质量 $M := \sum_a M_a$，局部比总能 $e$ 含比内能与宏观比动能 $\tfrac{1}{2}|\mathbf{u}|^2$）上的恒速平动变换
     $$\mathcal{G}_{\mathbf{v}_0}(M_1,\dots,M_{N_c}, \mathbf{Q}, E) := \big(M_1,\dots,M_{N_c},\; \mathbf{Q} - M\mathbf{v}_0,\; E - \mathbf{v}_0\cdot\mathbf{Q} + \tfrac{1}{2}M|\mathbf{v}_0|^2\big)$$
     满足精确群复合律 $\mathcal{G}_{\mathbf{v}_1}\circ\mathcal{G}_{\mathbf{v}_2} = \mathcal{G}_{\mathbf{v}_1+\mathbf{v}_2}$。在严格正质量守卫 $M(K) > 0$ 下定义唯一质心速度 $\mathbf{u}(K) := \mathbf{Q}(K)/M(K)$，直接窄输出三条代数恒等式。第一条分离出伽利略不变内能 $E_{\mathrm{int}}(K) := E(K) - |\mathbf{Q}(K)|^2/(2M(K))$。第二条给出不交子域剖分平行轴恒等式 $E_{\mathrm{int}}(K) = \sum_k E_{\mathrm{int}}(K_k) + \tfrac{1}{2}\sum_k M_k|\mathbf{u}_k - \mathbf{u}(K)|^2$。第三条在零和组分扩散下消去平流输运与宏观平动机械功 $\mathbf{u}\cdot(\mathbf{P}\mathbf{n})$。

## 二、正测度平衡态凹热力学势与约束上卷积签名（第二级）

1. **纯相正测度子体局域平衡凹势签名**：在局域平衡窗口及正测度、正质量与正温度守卫（$V_k \ge V_{\min} > 0,\;M_{a,k} > 0,\;T_k > 0$）下，扣除亚尺度相对动能后的纯相基本广延熵 $S_k(\mathbf{Y}_k)$ 在正齐次锥上满足一阶正齐次性。其一阶偏导给出零阶齐次强度量 $1/T_k > 0$、$p_k/T_k$ 与比化学势项 $-\mu_{a,k}/T_k$。固定体积或总质量切片上的约化熵密度在热力学稳定开域内满足二阶 Hessian 严格负定守卫。单组分或固定组成体系下该条件等价于 $c_{v,k} > 0$ 且 $K_{T,k} > 0$（窄输出 $c_{s,k}^2 > 0$），可变组成体系须额外输入完整组成 Schur 补负定守卫。
2. **保留正测度硬下界的复合体受约束上卷积签名**：在宏观复合控制体 $V \gg V_{\min}$ 内，必须严格区分正齐次锥延拓域上的数学凹包络与保留子相硬下界 $V_k \ge V_{\min}$ 的物理可行约束上卷积（小相体积分数极小致 $\theta V < V_{\min}$ 时二者不等）：
   - 固定各相广延质量无相变且内点光滑非退化时，复合约化熵保持 $C^2$ 严格负定；
   - 允许可逆相变或组成交换时，锥延拓上卷积在共存区沿相变或组成交换弦方向退化为半负定（单组分等温等压相变平台 $K_{T,\mathrm{eff}} = 0$，仅保证 $c_e^2 \ge 0$，在三相点或斜率退化处可取 $c_e^2 = 0$）；
   - 含表面自由能 $F_\Gamma$ 时总势丧失关于总体积的一阶齐次性，二阶稳定性必须严格相对于系综许可变分方向核验。

## 三、时间反演变换与显式耗散算子签名（第二级，剥离无黏间断不等式与泛函宇称混同）

1. **时间反演对合变换与可逆熵等式签名**：设状态空间时间反演对合为 $\mathcal{T}$ 并同步反号时间反演奇外参 $\boldsymbol{\Theta} \mapsto -\boldsymbol{\Theta}$（如外磁场 $\mathbf{B} \mapsto -\mathbf{B}$）。满足反号变换 $\mathcal{R}(\mathcal{T}z, -\boldsymbol{\Theta}) = -D\mathcal{T}\,\mathcal{R}(z, \boldsymbol{\Theta})$ 的可逆演化向量场（含平流压缩功、绝热声波、洛伦兹磁回旋力及相反宇称反对称交叉项），在光滑封闭绝热轨线上窄输出**物理熵守恒等式** $\Sigma_{\mathrm{irr}} \equiv 0$。纯无黏一阶双曲或零厚度代数跳跃方程本身不含微观输运弛豫算子。严禁跳过显式耗散本构算子（如有限正厚度黏性导热层或有限速率界面弛豫律）而向无黏弱解间断凭空附加单向熵跳跃不等式。同时严禁将第 1 层 `二.4` 的抽象数学泛函单调不等式混同为物理时间反演不可逆性，可逆保熵对合映射可同时严格压缩局部坐标泛函（见 `MechanicsSignatures.lean`）。
2. **正测度有限差耗散与抛物扩散双线性算子签名**：以扣除宏观动能后的内能构造物理凹熵密度 $\mathfrak{s}$，固定共轭强度量 $\mathbf{w} := +\partial\mathfrak{s}/\partial\mathbf{U}$。若改用凸负熵 $\eta := -\mathfrak{s}$ 则共轭量为 $-\mathbf{w}$ 且本构算子同步反号（见 `DissipationGeneric.lean` 与 `MechanicsSignatures.lean`）：
   - **正测度子域间有限差交换算子**：相邻控制体净输运满足 $\dot{\mathbf{U}}_1 = -\mathbf{J}_{1\to 2}$ 与 $\dot{\mathbf{U}}_2 = +\mathbf{J}_{1\to 2}$，交换流取 $\mathbf{J}_{1\to 2} = +\mathbf{L}_{12}(\mathbf{w}_2 - \mathbf{w}_1)$。输入对称部半正定守卫 $\mathbf{L}_{12,\mathrm{sym}} \succeq 0$ 时，无需逐点可微即窄输出非负总熵产率 $\Delta\mathbf{w}_{12}\cdot\mathbf{L}_{12,\mathrm{sym}}\Delta\mathbf{w}_{12} \ge 0$，反对称部贡献恒为零。
   - **光滑内部二阶抛物扩散与 Onsager-Casimir 切分算子**：在守恒方程 $\partial_t\mathbf{U} + \nabla\cdot\mathbf{F}^{\mathrm{grad}} = \mathbf{0}$ 及零通量绝热边界守卫下，内部梯度通量取 $\mathbf{F}^{\mathrm{grad}} = +\mathbf{K}(\boldsymbol{\Theta})\nabla\mathbf{w}$。系数块满足微观可逆互易关系 $K_{\alpha\beta}(\boldsymbol{\Theta}) = \epsilon_\alpha\epsilon_\beta K_{\beta\alpha}^\top(-\boldsymbol{\Theta})$。对固定外参 $\boldsymbol{\Theta}$ 作矩阵对称与反对称分解 $\mathbf{K} = \mathbf{K}_{\mathrm{sym}} + \mathbf{K}_{\mathrm{skew}}$。经分部积分后，对称部半正定守卫 $\mathbf{K}_{\mathrm{sym}} \succeq 0$ 窄输出非负体熵产率 $\nabla\mathbf{w} : \mathbf{K}_{\mathrm{sym}}\nabla\mathbf{w} \ge 0$。反对称部 $\mathbf{K}_{\mathrm{skew}} = -\mathbf{K}_{\mathrm{skew}}^\top$ 二次型恒为零，属可逆无耗散耦合。状态二阶凹性 $-\delta^2\mathfrak{s} \succ 0$ 与迁移半正定性 $\mathbf{K}_{\mathrm{sym}} \succeq 0$（允许守恒律与刚体转动零核）属两个独立入参端口，须分别核验。
3. **非守恒内变量扩展的算子级双退化签名（GENERIC 型）**：孤立扩展状态 $z = (\mathbf{X}, \boldsymbol{\xi})$ 上的线性算子型演化由反对称 Poisson 项 $L(z)\nabla E(z)$ 与对称半正定耗散项 $M(z)\nabla S(z)$ 合成。系统必须同时输入强算子级双退化守卫 $L(z)\nabla S(z) = \mathbf{0}$ 与 $M(z)\nabla E(z) = \mathbf{0}$，方可窄输出总能量守恒 $\langle \nabla E, \dot{z}\rangle = 0$ 与非负内禀熵产 $\langle \nabla S, \dot{z}\rangle \ge 0$（见 `DissipationGeneric.lean`）。若改用非线性耗散势 $\Xi_{\mathrm{diss}}(z, \boldsymbol{\zeta})$ 梯度形式，须输入关于 $\boldsymbol{\zeta}$ 的凸性与原点极小守卫 $\Xi_{\mathrm{diss}}(z, \mathbf{0}) = 0$ 及 $\nabla_{\boldsymbol{\zeta}}\Xi_{\mathrm{diss}}(z, \mathbf{0}) = \mathbf{0}$。此外还须满足能量正交退化守卫 $\langle \nabla_{\boldsymbol{\zeta}}\Xi_{\mathrm{diss}}(z, \nabla S(z)), \nabla E(z)\rangle = 0$。

## 四、与第 1 层及第 3 层的组合边界

1. **物理耗散算子向数学度量稳定性的显式桥接条件**：本层第三节输出的非负耗散率 $\Sigma_{\mathrm{irr}} \ge 0$ 本身仍只是关于熵泛函的变化率符号命题。若要在平衡态邻域内导出扰动解的度量受控，必须按第 1 层 `二.4` 显式组合第二节的状态二阶严格凹性守卫与保守边界收支，以建立相对熵与状态误差平方的上下比较界。在缺乏状态严格凹性守卫或缺乏耗散算子时，严禁跳步宣称度量稳定或唯一收敛。
2. **领域具体模型隔离**：多相流、磁流体等离子体与反应流的具体闭合构造、反例探针与数值算例一律归入第 3 层课题档案，严禁回写本层。
