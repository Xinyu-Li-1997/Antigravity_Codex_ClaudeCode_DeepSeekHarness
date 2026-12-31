# 作者声明、开源许可与科研成果署名规范

本页说明本项目的创作来源、许可范围和使用风险。许可条款以 [Apache License 2.0](LICENSE) 英文原文为准。本文不对该许可附加条件，也不代替对具体合同、学位申请或争议的法律审查。

## 一、作者声明与项目身份

### 作者声明

**声明人　Xinyu Li（Xinyu-Li-1997）**

**适用期间　自本项目立项之日起持续有效，直至本人发布新的补充、修订或替代声明之日止（首次发布记录见[更新日志](CHANGELOG.md#首次作者声明)）。**

本人独立发起、设计、开发并维护本项目。在本人发布新的声明变更上述事实前，本人为本仓库由本人提交的全部原创内容的唯一自然人创作者；相关内容系本人独立完成的非职务成果，全部研发资源由本人自行取得，全部研发费用由本人承担。

本项目不属于任何岗位职责、培养要求或科研考核任务，也不是履行此类任务可预见或自然产生的成果。本人未受他人委托开发本软件，未使用任何单位为本项目拨付的经费或配备的设备、算力及软件许可，未由任何单位报销研发费用，也未使用任何单位的非公开资料。

本人使用人工智能工具辅助编程、测试、资料整理和文稿修订。本人负责研究问题的提出、技术方案的选择、具体内容的取舍和成果复核。本声明所指原创内容包括本人创作的工程规则、客户端适配程序、形式化前提核验程序、构造性计算验证与技术写作规范、形式化证明及配套文档。所引用的文献、既有数学方法、第三方软件和证书各有其来源及权利边界。

本人接受的国家留学基金管理委员会资助仅用于海外留学期间的个人生活费用。该资助与本项目的研发、经费及成果归属无关。致谢及相关编号见[首页](README.md#1-资助致谢)。

本声明自项目立项起持续适用于本人向本仓库提交的原创内容，直至本人发布后续声明予以更新或替代为止，期间不设适用空白期。日后如合入第三方贡献、开展合作开发或发生研发条件变化，本人将发布新的声明载明变更事实与起算节点；第三方贡献者的权利义务按许可证第五条及[贡献指南](CONTRIBUTING.md)分别界定。

### 项目名称与第三方标识

本项目与所适配的客户端、模型服务及工具供应商无官方关联。产品名称和标志归相应权利人所有。提及产品只为说明接口、兼容性和使用方法，不表示有关机构认可、资助或授权本项目。根据许可证第 6 条，除合理、惯常地说明作品来源及重现归属声明所需的使用外，本许可不授予商号、商标、服务标志或产品名称的使用权。

## 二、许可范围、使用者成果与后续改进

### 本项目的许可与再分发

本项目中由权利人按 Apache License 2.0 发布的内容可依许可使用、修改和分发，包括商业使用。具体文件范围及另有来源的材料见[资产许可清单](asset-licenses.json)。许可证第 3 条的专利授权限于各贡献者有权许可且其贡献单独或与接收该贡献的作品组合时必然涉及的专利权利要求。提起该条规定的专利侵权诉讼，包括符合条件的反诉或交叉请求，将使该当事人就本作品获得的相应专利许可自起诉之日起终止。

再分发时，应依第 4 条向接收者提供许可证副本，并在修改过的文件中显著说明改动。分发衍生作品源码时，应保留涉及所分发内容的版权、专利、商标和归属声明。对原作 [NOTICE](NOTICE) 中适用的归属信息，按第 4(d) 条规定在随附声明、源码或文档、适当的程序显示界面中选择合适方式提供可读副本。安装器的[随附范围](docs/architecture-and-hooks.md#安装副本中的许可与归属声明)仅说明文件放置位置。单独打包组件时仍须核对实际交付内容。

### 使用者成果

使用者仅因安装或运行本工具，不向项目作者转让任何成果权利，也无须因此公开其独立开发的程序、论文、数据或证明。作者不因工具被使用而主张使用者的成果权利、论文署名、实践成果完成人身份或专利发明人身份。

| 使用场景 | 需要区分的内容 |
| --- | --- |
| 用核验器审查自行编写的程序、推导或论文 | 课题原件和独立创作的内容，按实际创作、适用法律与已有约定确定权利 |
| 将仓内的代码、图示、模板或证明片段编入交付物 | 确认实际复制或改编的部分及其许可；分发程序时，分别核对自有原创核心源码、语言运行时动态加载库与外部独立评测组件（含闭源二进制 SDK 基准评测条款）的三层许可边界，细则见[公开前自查表](docs/research-ip-checklist.md#二研发记录与第三方来源) |
| 使用工具生成核验报告、回执或架构流程图 | 分别核对使用者输入、引用资料、所含模板文字及可能受限的第三方内容 |
| 使用人工智能服务辅助写作或编程 | 按实际人工贡献、适用法律和服务协议核实权利及披露要求，保存必要的复核依据 |

[《计算机软件保护条例》](https://ipc.court.gov.cn/zh-cn/news/view-6245.html)第六条规定的软件著作权保护范围不延及开发软件所用的思想、处理过程、操作方法或数学概念。形式化前提核验程序、技能说明文档、证明文件和图示应与其所述数学命题、算法原理分别考察。对技术方案还应单独核查专利、保密及公开时间。Git 记录、[版本归档和时间戳](.timestamps/README.md)可供核对版本、内容与时间，不能单独认定权属、学术首创或专利优先权。

在中国法适用时，依该条例第七条、第十四条，软件著作权自软件开发完成之日起产生。著作权人可自愿办理登记，登记证明文件是登记事项的初步证明。开源发布、软件著作权登记和科研成果存档各有用途。DOI 定位归档版本，Software Heritage 标识定位所保存的源码对象。认定具体贡献还要核对实际研发记录。

### 既有成果与后续改进

以下规则供使用者及未来参与者识别不同情形。作者本人所确认的研发事实以第一节为准。

- **贡献与改进。** 仅在个人环境修改软件，不会使改动自动成为上游贡献。为纳入本项目而有意提交的内容，按许可证第 5 条及适用的独立许可协议处理，详见[贡献指南](CONTRIBUTING.md)。原作者的声明不延伸至他人后续独立创作的内容。已有许可、改进部分的权属及改进后的分发条件应分别核实。
- **合作开发、委托开发与职务成果。** 在中国法适用时，软件应结合开发事实和书面合同，按《计算机软件保护条例》第十至十三条区分合作开发、委托开发、国家机关下达的任务和任职期间开发。另行创作的说明文稿、图件等应结合[《著作权法》](https://www.ncac.gov.cn/xxfb/flfg/flfg_532/202103/t20210309_50530.html)第十一、十四、十八、十九条等规定判断。个人设备、经费来源或仓库管理权限中的任何单一事实均不足以解决所有归属问题。
- **技术成果。** [《民法典》](https://www.court.gov.cn/zixun/xiangqing/233181.html)第八百四十七条至第八百四十八条涉及职务和非职务技术成果。委托或合作开发中的专利申请权、技术秘密成果的使用、转让及收益，应另查第八百五十九条至第八百六十一条。涉及实施专利、使用技术秘密所作后续改进的分享，另查第八百七十五条。合作前宜明确已有成果、拟交付的新增部分及各方保留的用途。
- **跨境使用。** 权利归属、许可或转让合同、侵权责任可能分别受不同法律调整。涉及中国法上的涉外民事关系时，可查阅[《涉外民事关系法律适用法》第四十八至五十条](https://cicc.court.gov.cn/html/1/218/62/83/442.html)。对已约定的适用法律、争议解决方式和必须遵守的当地规定，应逐项核对。

### 学位申请中的实践成果与署名规范

开源许可允许他人依约使用和改进本项目。任何人均不得将他人已经完成的工作冒称为本人独立完成的学位论文、实践成果或创新贡献。使用者以本项目为基础开展研究或专业实践时，应标明所用版本、引用和沿用的内容，并具体说明本人提出的问题、完成的改进、验证方法和结果。多人参与时，应据实列明各自承担的工作。不得无实质贡献署名、冒用他人姓名、虚构合作者或遗漏应当说明的真实贡献。

[《中华人民共和国学位法》](https://www.moe.gov.cn/jyb_sjzl/sjzl_zcfg/zcfg_jyfl/202404/t20240426_1127804.html)第十八条规定学术道德和学术规范要求。第二十至二十二条规定硕士、博士学位授予条件及具体标准的制定，第二十五至二十七条涉及评阅和答辩。依第三十七条，在攻读学位过程中，学位论文或实践成果被认定存在代写、剽窃、伪造等学术不端行为的，经学位评定委员会决议，学位授予单位不授予学位或者撤销学位。

涉及专业学位研究生以实践成果申请学位时，依[国务院学位委员会办公室的相关意见](https://www.moe.gov.cn/srcsite/A22/moe_826/202610/t20261019_1455041.html)及学位授予单位公布的实施细则，核实指导过程、独立完成情况或作为主要完成人承担的核心工作。软件发布、取得 DOI 或通过技术核验，均不能代替学位授予单位的评阅、答辩与认定。本声明不对本项目能否作为特定学位申请的实践成果作出认定。

应区分软件作者、学位申请人、实践成果完成人、论文作者、指导人员、专利发明人和资助方。指导关系、职务、资源提供或资助本身不构成署名依据。存在实质贡献时，应按实际工作和相应规范说明。依据包括[教育部令第 40 号第二十七条第四项](https://www.moe.gov.cn/jyb_xxgk/xxgk/zhengce/guizhang/202112/t20211206_585094.html)及[《科研失信行为调查处理规则》第二条第六项](https://www.most.gov.cn/xxgk/xinxifenlei/fdzdgknr/fgzc/gfxwj/gfxwj2022/202209/t20220907_182313.html)。

学术引用信息见 [CITATION.cff](CITATION.cff)。引用、署名和学位申请要求与开源许可中的再分发义务分别适用。投稿、合作或申请学位前，可使用[科研项目知识产权与公开前自查表](docs/research-ip-checklist.md)整理事实和证据。

## 三、担保、责任与工程决策

本软件依许可证第 7 条**按现状提供**。除适用法律另有要求或另有书面约定外，作者与贡献者不提供权属、不侵权、适销性或适合特定用途等明示或默示担保。请在部署前评估使用风险，备份配置和原始数据。

损害赔偿责任的限制以许可证第 8 条、适用法律及有效约定为准。法律规定不得免除的责任仍应承担。在[《中华人民共和国民法典》](https://www.court.gov.cn/zixun/xiangqing/233181.html)第五百零六条适用时，造成对方人身损害，或因故意、重大过失造成对方财产损失的合同免责条款无效。

形式化前提核验程序检查给定前提下的逻辑相容性与推导蕴涵；历史归档与回执核验工具核对记录来源及原文件行号依据；计算验证与写作规范说明各结构条件下的检验与披露要求。具体工程与科研决策仍须结合目标问题定义独立验证模型假设、误差边界、参数范围和实际运行条件。涉及人身安全或重大财产风险时，须另行履行相应的试验、独立审查和法定审定程序。

## 四、数据流向与保密义务

本仓库提供本地配置和检查工具，没有向维护者回传课题内容的遥测服务。使用者应在启用相关功能前核对下列数据流向及收件方权限。

| 功能 | 处理的材料与边界 |
| --- | --- |
| 安装与配置维护 | 安装器在各客户端目标目录内更新受管文件，并在替换或移除既有文件前向客户端目录外的本机状态目录写入原始备份与备份清单；旧技能路径存在 `fleet_profile.local.json` 且现役路径尚未创建时自动迁移该个人覆盖文件（已存在时原样保留）。Antigravity 安装与升级对宿主机全局 `config.json`、`mcp_config.json` 保持零写入，仅在显式卸载时按归属规则清理旧版遗留的 `user-guard` 专属键；Codex、Claude Code、DeepSeek Harness 与 OpenCode 仅对各自受管区段或缺失默认键作非破坏合并，保留用户自定义配置。环境探测与版本核查均以临时只读副本方式识别本机 CC Switch 供应商卡片与 OpenCode 本地 `opencode.db` 的凭据就绪状态，不改写原数据库，也不输出密钥原文。预演后仍须核对实际变更，勿公开配置备份和供应商卡片原件 |
| 会话恢复与课题交接 | 连续性钩子可将本会话用户原话（含经临时只读副本提取的 Codex 本地 SQLite 会话输入；当 Codex `thread_history_1.sqlite` 主库及旁文件合计严格超过 `1 GiB` 时切换为只读 URI 直连，仅在无 `-wal` 或 `-wal` 为零字节时附加 `mode=ro&immutable=1` 以保持宿主机零旁文件创建，非空 `-wal` 缺失 `-shm` 时拒绝读取）、课题基准和近期子代理回执作为上下文交给当前客户端，供压缩恢复与阶段复核使用。启用私人历史库后，结束事件可触发向选定目录增量导出脱敏会话记录。云盘软件可继续上传这些文件，手动扩大导出范围前应检查接收端及共享设置 |
| 私人历史库 | 显式接入时回填多个项目和未归属会话，后续可按结束事件或另行登记的计划增量采集（其中 OpenCode 本地 `opencode.db` 与未超 `1 GiB` 的 Codex 本地 SQLite 均经临时只读快照读取，严格超过 `1 GiB` 的 Codex 库按同一无 WAL 判据切换只读 URI 直连，全程对原数据库零写入）。Markdown 可由云盘获准者直接阅读。全文索引保存在本机。共享前应核对范围、访问权限与历史副本 |
| 跨端调用与回执记录 | 用户指定调用其他客户端时，目标客户端可能向相应模型服务发送指令与选定范围内的材料（适用免费或推广期数据留存条款的外部模型渠道可能留存输入与输出内容用于服务评估，严禁向其发送未公开手稿、商业秘密或受限评议材料）。流式事件、完整答复与结构化回执默认按规范化工作目录摘要分组写入工作区外的本机状态目录（后台只读任务的回执目录必须位于任务工作目录 `--cwd` 之外；仅可写任务显式传入 `--receipt-dir` 或历史遗留环境可能使用工作区内 `.agents/subagent_receipts/` 与 `state/receipts/`，可写任务在工作区已存在 `.cae/cloud_status/` 时另行写入脱敏状态投射）。只读预设依托目标客户端原生沙箱执行 |
| 外部进程与在线查询 | 运行环境探测、Lean 4.36.0 内核重放和外部工具前应检查输入、执行权限和隔离条件。运行上游版本核查（`--full-scan`，未附加 `--offline`）时仅查询公开软件发行源与扩展市场接口，模型目录核对由本机命令行离线执行。各项查询会向相应服务暴露请求信息 |

客户端、云盘与模型服务的传输、保留期限、跨境处理及费用受各自条款和部署设置约束。未经授权，不得向外部服务提交私人材料、商业秘密、受限技术、同行评议中的他人稿件或基金申请书。自动脱敏仍需人工复核，尤其要检查自由文本、图件和附件元数据。

使用者应按适用法律核对保密、个人信息保护、数据出境、技术出口及出口管制要求。仅凭公开链接或开源许可不能推定所有技术和数据均可自由转移。

本项目不训练或托管模型。使用者将工具接入其他服务时，须另行核对适用的服务条款和监管要求。人工智能辅助内容能否受保护及其权利归属，须结合实际创作过程、适用法律和相关协议判断。使用者应遵守研究机构和出版方的披露要求，并核实引用、程序及结论。

## 五、第三方材料与可选工具

核心脚本仅依赖 Python 3.14 标准库。调用特定功能时，可能需要本机另行安装的客户端或外部工具。下列工具及服务的使用和再分发条件由各自的权利人规定。

| 用途 | 涉及的组件 |
| --- | --- |
| 受管配置与科研协作 | 各客户端、模型服务、CC Switch、Zotero 及可选的 Zotero 接口 |
| 压缩归档与本地索引 | Python 3.14 标准库内置的 `compression.zstd` 模块与 `sqlite3` FTS5 全文检索组件 |
| 形式证明与版本核验 | Lean 4、Git、签名验证工具及时间戳校验所需的 OpenSSL |
| 持续集成与归档 | 工作流引用的 GitHub Actions、GitHub 托管服务、Zenodo 及时间戳服务 |

仓库保存的时间戳请求、签发响应及配套证书按[存档说明](.timestamps/README.md)核对。签发机构的证书及其签名保留各自的来源与权利标识。重新打包时，应逐项核对实际包含的文件、链接方式、接口、修改内容和分发方式。仅凭工具由独立进程启动，不能确定其许可与拟议的分发方式相容。

## 六、权利异议与安全报告

| 事项 | 提交方式 |
| --- | --- |
| 署名勘误、商标用语或可公开核实的许可问题 | 使用[公开异议模板](.github/ISSUE_TEMPLATE/compliance_and_ip_notice.md)，仅提供适合公开的版本、位置、依据和诉求 |
| 学位申请、论文或实践成果中的署名争议 | 通过有关学位授予单位、研究机构或出版方的正式渠道提出，按其要求提交必要材料 |
| 版权、商标或私人信息移除请求 | 查阅 [GitHub 内容移除流程](https://docs.github.com/en/site-policy/content-removal-policies/submitting-content-removal-requests)，选择相应类别 |
| 软件安全漏洞或工具意外泄露数据 | 按[安全政策](SECURITY.md)私密报告，避免公开未修复的细节和真实数据 |

对涉嫌冒用成果、遗漏贡献或违规再分发的情形，先保存能够合法取得的原始材料、公开时间和可核验版本。逐项列出原作位置、涉议内容及对应证据。区分沿用公开方法、复制具体表达、违反再分发条件和不实署名，分别向有权处理的机构提交依据。仅凭代码相似、开源时间先后或仓库账号，不能直接认定侵权或学术不端。

收到异议后，先保存原始通知、相关版本、公开时间和已有授权记录，核实受影响的材料及通知期限。维护者可根据调查结果更正署名、澄清说明、限制传播或移除有关内容。核查中的临时处置不代表责任认定。公开讨论区不得提交合同、身份证明、私人联络方式、未公开的权属文件或可反查个人信息的线索。

适用《民法典》第一千一百九十五条至第一千一百九十七条时，权利人和网络用户应分别按规定向网络服务提供者提交必要的通知、声明和依据。错误通知造成损害可能产生侵权责任。正式的平台通知与本仓库公开异议的受理程序不同。

收到 GitHub 版权移除通知时，按[平台版权政策](https://docs.github.com/en/site-policy/content-removal-policies/dmca-takedown-policy)核对争议范围、处理时限和提交渠道。认为存在错误或误认时，应先评估[反通知](https://docs.github.com/en/site-policy/content-removal-policies/guide-to-submitting-a-dmca-counter-notice)涉及的事实声明、管辖、送达及诉讼风险。相关材料可能被转交或公开。涉及权属争议、正式反通知或紧急证据保全时，应取得适用法域的独立法律意见。

## English summary

I, Xinyu Li (Xinyu-Li-1997), independently initiated, designed, developed and maintained this project. From the project's inception and continuing in effect unless and until I publish a subsequent supplemental, amended or superseding declaration in this repository (initial record in the [changelog](CHANGELOG.md#首次作者声明)), I am the sole human creator of the original content contributed by me to this project. I develop the project in a personal capacity, outside any duties of employment, training or commissioned research, independently obtaining all development resources and personally bearing all development costs. I use AI tools for assistance while retaining responsibility for problem formulation, design decisions, content selection and review. Support from the China Scholarship Council covers my personal living expenses abroad only and is unrelated to the development, funding or ownership of this project.

This declaration remains continuously effective without gap for my original contributions until superseded or amended by a subsequent declaration, and will be updated if third-party contributions are merged, collaboration begins or development conditions change. Third parties retain their existing rights. The project is not affiliated with or endorsed by the vendors it supports. The [Apache License 2.0](LICENSE) governs the material released under it. Using the tools does not transfer rights in independent work to the maintainer or require users to publish that work. Redistribution of licensed material remains subject to the license.

Academic credit must reflect actual contributions. Anyone relying on this work in a thesis or a professional practice submission should identify the version used, distinguish existing work from their own contributions, and disclose assistance as required. Authorship, supervision, funding and degree assessment serve different purposes. The degree-awarding institution determines whether the submission meets its requirements.

The software is provided "AS IS" subject to applicable law and written agreements. Verify engineering decisions independently. Check the intended recipients before enabling model calls or cloud synchronization. Use the [public form](.github/ISSUE_TEMPLATE/compliance_and_ip_notice.md) for non-confidential corrections, [GitHub procedures](https://docs.github.com/en/site-policy/content-removal-policies/submitting-content-removal-requests) for formal removal requests and [private security reporting](SECURITY.md) for vulnerabilities.
