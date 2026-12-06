# 分层公开经典文献溯源与第三方边界声明

> **元层非前提声明（遵循第 0 层 `一.6` 与第 `2E` 层 `R2`）**：本文件仅作**概念溯源、标准术语定位与独立查证参考**，不充当任何推导边的演绎前提。公理审查中的端口全等性、前提赤字与反模型证伪一律由第 0 层确定性相继式内核、纯核 Lean 4 证明与独立反例探针裁决，不诉诸人名、专著或机构背书。

## 一、`0 -> 1 -> (2M | 2E)` 公理分册的公开经典文献依据

下表按单向有向无环图（DAG）顺序，列出各层核心定义与算子签名对应的公开经典教材与奠基文献（仅作学术溯源与术语定位）：

### 1. 第 0 层：纯形式依赖相继式元内核（`layer0-sequent-kernel.md`，`frozen`）

| 涉及条款与概念 | 公开经典文献依据 |
| --- | --- |
| 相继式演算、多类一阶逻辑、依值类型语境与保守显式定义可消去性（零.1、一.1–一.4） | G. Gentzen, "Untersuchungen über das logische Schließen", *Mathematische Zeitschrift*, 39, 176–210 & 405–431, 1935; P. Martin-Löf, *Intuitionistic Type Theory* (Bibliopolis, 1984); H. B. Enderton, *A Mathematical Introduction to Logic* (2nd ed., Academic Press, 2001); M. Manzano, *Extensions of First Order Logic* (Cambridge University Press, 1996); A. Tarski, "The Semantic Conception of Truth and the Foundations of Semantics", *Philosophy and Phenomenological Research*, 1944 |
| 唯一摹状词存在唯一性义务、空指称与二值预设边界（一.2、一.3、一.8 与纯核签名 `SequentCore.lean`、`LogicCore.lean`） | B. Russell, "On Denoting", *Mind*, 1905; P. F. Strawson, "On Referring", *Mind*, 1950; N. G. de Bruijn, "Lambda Calculus Notation with Nameless Dummies", *Indagationes Mathematicae*, 34, 381–392, 1972 |

### 2. 第 1 层：形式数学与有限计算标准签名库（`layer1-math-computation.md`，`frozen`）

| 涉及条款与概念 | 公开经典文献依据 |
| --- | --- |
| 测度论、Lebesgue 密度点、Schwartz 分布结合乘法不可能性与一致收敛换序条件（一.3、二.1） | W. Rudin, *Principles of Mathematical Analysis* (3rd ed., McGraw-Hill, 1976, Chapter 7 & Theorem 9.28); W. Rudin, *Real and Complex Analysis* (3rd ed., McGraw-Hill, 1987); L. Schwartz, "Sur l'impossibilité de la multiplication des distributions", *Comptes Rendus de l'Académie des Sciences*, 1954; L. C. Evans, *Partial Differential Equations* (2nd ed., American Mathematical Society, 2010) |
| 散度型弱收支分部积分、跳跃代数超定、非守恒乘积路径依赖与算子适定性（二.2–二.3） | J. Hadamard, *Lectures on Cauchy's Problem in Linear Partial Differential Equations* (Yale University Press, 1923); G. Dal Maso, P. G. LeFloch & F. Murat, "Definition and Weak Stability of Nonconservative Products", *Journal de Mathématiques Pures et Appliquées*, 1995 |
| Kolmogorov 线性逼近宽度、凸分析、隐函数定理、比较函数强制界与有限维多项式逼近（二.3–二.4、三） | A. N. Kolmogorov, "Über die beste Annäherung von Funktionen einer gegebenen Funktionenklasse", *Annals of Mathematics*, 1936; R. T. Rockafellar, *Convex Analysis* (Princeton University Press, 1970); W. Hahn, *Stability of Motion* (Springer, 1967); R. A. DeVore & G. G. Lorentz, *Constructive Approximation* (Springer, 1993) |
| 定长有限精度浮点算术舍入扰动与逆稳定性分析（三 `C3`） | N. J. Higham, *Accuracy and Stability of Numerical Algorithms* (2nd ed., Society for Industrial and Applied Mathematics, 2002) |

### 3. 第 2M 层：正测度理性力学与热力学签名库（`layer2m-rational-mechanics.md`，`evolving`）

| 涉及条款与概念 | 公开经典文献依据 |
| --- | --- |
| 正测度控制体积分收支、Cauchy 应力与奇异界面平衡、材料客观性与洛伦兹/伽利略群表示（一.1–一.3） | C. Truesdell & W. Noll, *The Non-Linear Field Theories of Mechanics* (3rd ed., Springer, 2004); M. E. Gurtin, E. Fried & L. Anand, *The Mechanics and Thermodynamics of Continua* (Cambridge University Press, 2010); L. D. Landau & E. M. Lifshitz, *The Classical Theory of Fields* (4th ed., Pergamon Press, 1975) 与 *Fluid Mechanics* (2nd ed., Pergamon Press, 1987) |
| 平衡态凹热力学势、一阶正齐次性与复合体受约束上卷积（二.1–二.2） | J. W. Gibbs, "On the Equilibrium of Heterogeneous Substances", *Transactions of the Connecticut Academy of Arts and Sciences*, 1876–1878; H. B. Callen, *Thermodynamics and an Introduction to Thermostatistics* (2nd ed., Wiley, 1985); A. S. Wightman, "Convexity and the Notion of Equilibrium State in Thermodynamics and Statistical Mechanics" (Princeton University Press, 1979) |
| 时间反演变换、Onsager-Casimir 互易切分与 GENERIC 算子级双退化签名（三.1–三.3） | L. Onsager, "Reciprocal Relations in Irreversible Processes. I & II", *Physical Review*, 37(4), 405 & 38(12), 2265, 1931; H. B. G. Casimir, "On Onsager's Principle of Microscopic Reversibility", *Reviews of Modern Physics*, 1945; S. R. de Groot & P. Mazur, *Non-Equilibrium Thermodynamics* (Dover, 1984); M. Grmela & H. C. Öttinger, "Dynamics and thermodynamics of complex fluids. I & II", *Physical Review E*, 56(6), 6620 & 6633, 1997 |

### 4. 第 2E 层：经验观测中介、多命题评议与反身博弈签名库（`layer2e-epistemology-reflexive.md`，`evolving`）

| 涉及条款与概念 | 公开经典文献依据 |
| --- | --- |
| 融贯与符合分离、检验整体论、校核与确认（Verification 与 Validation）分离（一.1–一.2） | P. Duhem, *La Théorie Physique: Son Objet, Sa Structure* (1906); W. V. O. Quine, "Two Dogmas of Empiricism", *The Philosophical Review*, 1951; K. R. Popper, *The Logic of Scientific Discovery* (1959); P. J. Roache, *Verification and Validation in Computational Science and Engineering* (Hermosa Publishers, 1998); W. L. Oberkampf & C. J. Roy, *Verification and Validation in Scientific Computing* (Cambridge University Press, 2010) |
| 多命题评议与非形式谬误剥离（二.1–二.2） | I. M. Copi, C. Cohen & V. Rodych, *Introduction to Logic* (15th ed., Routledge, 2019) |
| 能动反身性、评价代理偏离与偏好学习失真分类（三.1–三.2，`P4–P5` 与 `R1–R3` 背景） | C. A. E. Goodhart, "Problems of Monetary Management: The U.K. Experience" (*Papers in Monetary Economics*, 1976); D. T. Campbell, "Assessing the Impact of Planned Social Change", *Evaluation and Program Planning*, 1979; R. K. Merton, *The Sociology of Science* (University of Chicago Press, 1973); P. F. Christiano et al., "Deep Reinforcement Learning from Human Preferences", *Advances in Neural Information Processing Systems*, 2017; D. Manheim & S. Garrabrant, "Categorizing Variants of Goodhart's Law", arXiv:1803.04585 (2018) |

## 二、原创来源与第三方组件边界声明

1. **维护者原创来源声明与本版分发范围**：本技能随仓库分发的公理分册（`references/`）、零词条相继式内核（`scripts/axiom_kernel.py` 与 `scripts/_axiom_lib/`）及兼容门禁（`scripts/axiom_gate.py`）均由作者独立编写。受控驱动（`KernelAudit.lean`）与纯核 Lean 4 标准签名库（`lean/*.lean`）同依 Apache License 2.0 发布，未内嵌任何第三方仓库源码或证明库。
2. **外部证明工具链与第三层独立仓库隔离**：
   - **Lean 4 与 `elan` 工具链**：由 Lean 社区与 Lean Focused Research Organization 独立维护（Apache License 2.0 / `MIT OR Apache-2.0`）。本仓库仅在用户自行安装并显式传入 `--run-lean`（Windows 经 WSL2 另加 `--wsl-lean`）时调用本机 `lean` 可执行文件，不分发也不内嵌 Lean 编译器或 Mathlib 库。
   - **第三层外部证明或数值工具仓库**：用户在具体科研或工程课题中可自行按需调用任何独立开源形式化证明工具、数值反例程序或第三方代码仓库作为第三层外部核验手段；本配置仓库不合并、不捆绑也不转授任何第三方项目。
3. **跨模块外部组件边界**：本仓库其余模块所适配或可选调用的外部独立项目（包括 CC Switch、Zotero、`zotero-mcp`、FreeTSA 公开根证书以及 Antigravity、Codex、Claude Code 与 DeepSeek Harness 四家官方客户端）的商标与第三方组件边界，统一见仓库根目录 `LEGAL.md` 第一节与第五节。若任何作者或权利人认为引用或表述存在疏漏，请依根目录 `LEGAL.md` 第六节程序联系维护者核实调整。
