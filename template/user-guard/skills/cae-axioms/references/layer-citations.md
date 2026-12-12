# 公理分册的参考文献与成果来源

本索引供查证术语、数学方法及文献来源使用，不充当任何推导边的演绎前提。引用文献时应区分原文命题、所需假设、形式化表达以及本项目另行完成的推导。推导能否成立，须按对应分册的规则与实际提交的证据核验。

## 一、公理分册的公开文献

各表按分册列出概念、条款位置和公开参考资料。文献提供查证线索。具体结论应回到原文，核实其适用范围与本次推导是否一致。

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

## 二、原创内容、学术引用与第三方材料

作者对本项目原创内容、人工智能辅助范围和适用期间的说明见[作者声明](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/blob/main/LEGAL.md#作者声明)。本技能中由作者创作的分册文字、核验程序、Lean 签名库与内核审计驱动按 Apache License 2.0 发布。安装后的技能根目录随附 `LICENSE` 和 `NOTICE`。文献所载的既有理论、定理、算法和第三方作品各有其来源。

引用本技能开展的研究时，应区分前人的理论、本项目的形式化表达以及具体研究者新建的模型、证明或反例。核验器报告可以说明所做的检查及其结果，无法单独认定成果归属或学术首创。用于学位申请时，应依[实践成果与署名规范](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/blob/main/LEGAL.md#学位申请中的实践成果与署名规范)说明所用版本和个人实际完成的工作。

Lean 编译器、`elan` 及 Mathlib 均不随本技能分发。需要编译时使用本机另行安装的工具链。课题自行提供的证明、数据与外部程序适用各自的授权条件。涉及其他组件或权利异议时，参阅[法律说明](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/blob/main/LEGAL.md)第五、六节。
