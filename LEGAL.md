# 开源许可、权利归属与使用风险

本说明供使用、修改、分发本软件或提交贡献时查阅。适用的开源许可见 [Apache License 2.0](LICENSE)。下文解释本项目的实际使用条件和风险，不修改许可条款，也不构成对具体合同或争议的法律意见。

## 一、项目身份与商标

本项目由个人维护，与所适配的客户端、模型服务及工具的供应商无官方关联。文档中提及 Google Antigravity、OpenAI Codex、Claude Code、DeepSeek Harness 等产品，仅为说明接口和兼容性。配置中的型号、能力和优先顺序反映特定环境下的使用选择，不能作为厂商承诺或通用性能排名。

产品名称和标志归相应权利人所有。依许可证第 6 条，除合理、惯常地说明作品来源及重现 [NOTICE](NOTICE) 内容所需的使用外，本许可不授予商号、商标、服务标志或产品名称的使用权。第三方产品的提及不表示其权利人认可、赞助或授权本项目。

## 二、许可范围、贡献与资助

仓库中由 Xinyu Li（Xinyu-Li-1997）及其他贡献者有权许可的作品，依根目录许可证分发。[资产许可清单](asset-licenses.json)列出适用范围和例外。对有单独声明的第三方材料，应核对各自的许可和来源。

- **再分发。** 依第 4 条向接收者提供许可证副本，并在改动过的文件中显著注明修改。分发衍生作品源码时，保留与其内容有关的版权、专利、商标及归属声明。原作含有 NOTICE 时，按第 4(d) 条允许的方式提供相关归属声明的可读副本。学术引用信息见 [CITATION.cff](CITATION.cff)，不额外设定发表或使用条件。
- **专利。** 第 3 条的专利授权只涉及贡献者有权许可的专利权利要求，且限于其贡献本身或该贡献与接收它的作品相结合时必然侵犯的权利要求。被许可人提起该条所述专利诉讼时，包括符合条件的反诉或交叉请求，其依本许可就该作品获得的专利许可自起诉之日起终止。
- **贡献。** 第 5 条规定了有意提交并拟纳入作品的贡献所适用的许可。提交者须核对在先作品、职务任务、委托开发和合作协议中的授权范围。具体要求见[贡献指南](CONTRIBUTING.md)。署名、提交记录、工具辅助记录分别说明不同事实，权利归属应结合实际创作、合同和适用法律判断。
- **资助。** 作者在国家留学基金管理委员会资助的留学期间开展本项目，公开致谢见[首页](README.md)。该致谢说明个人留学资助背景，不能据此推定资助机构委托开发软件、提供软件专项经费、取得软件权利或为产品背书。

在中国法适用时，[《计算机软件保护条例》](https://ipc.court.gov.cn/zh-cn/news/view-6245.html)第六条区分软件及其开发所用的思想、处理过程、操作方法和数学概念。核实任职期间开发的软件归属，应依第十三条分别考察指定开发目标、本职工作所预见或自然产生的结果，以及主要使用单位物质技术条件并由单位承担责任等情形。个人购置设备的凭证只反映其中一方面。

Git 签名可用于核对特定密钥签署的对象。归档记录用于定位版本，[时间戳凭证](.timestamps/README.md)用于核验与摘要相符的内容至迟在所载时间已存在。上述记录均不能单独认定权属、原创性或专利优先权。科研项目可使用[知识产权自查表](docs/research-ip-checklist.md)整理其他必要依据。

## 三、担保、责任与工程决策

本软件依许可证第 7 条**按现状提供**。除适用法律另有要求或另有书面约定外，作者与贡献者不提供权属、不侵权、适销性或适合特定用途等明示或默示担保。请在部署前评估使用风险，备份配置和原始数据。

损害赔偿责任的限制以许可证第 8 条、适用法律及有效约定为准。法律规定不得免除的责任仍应承担。在[《中华人民共和国民法典》](https://www.court.gov.cn/zixun/xiangqing/233181.html)第五百零六条适用时，造成对方人身损害，或因故意、重大过失造成对方财产损失的合同免责条款无效。

公理核验器检查给定前提下的推导或证明。算例和文稿工具核对产物、数据来源及表述变化。工程决策仍需验证离散误差、收敛性、材料参数和实际工况。涉及人身安全或重大财产风险时，须另行履行相应的试验、独立审查和法定审定程序。

## 四、数据流向与保密义务

本仓库提供本地配置和检查工具，没有向维护者回传课题内容的遥测服务。使用者应在启用相关功能前核对下列数据流向及收件方权限。

| 功能 | 处理的材料与边界 |
| --- | --- |
| 安装与配置维护 | 安装器更新用户目录中的受管文件。管理 CC Switch 供应商配置时，管理脚本可读写本地数据库。预演后仍须核对实际变更，勿公开配置备份和供应商卡片原件 |
| 会话恢复与课题交接 | 钩子可将用户原话、课题基准和执行摘要交给客户端作为上下文。配置同步目标后，接入的结束事件可自动向该目录导出当前会话和课题基准。云盘软件可继续上传这些文件，手动扩大导出范围前应检查接收端及共享设置 |
| 跨端调用与独立复演 | 客户端可能向模型服务发送指令、选定文件及复演包材料。普通回执优先写入 `.agents/subagent_receipts/`，无法创建该目录时尝试 `state/receipts/`。独立复演另行保存票据和回执，文件树前后摘要一致无法排除中间写入或范围外读取 |
| 外部进程与在线查询 | 运行探针、Lean 证明和外部工具前应检查输入、执行权限和隔离条件。在线巡检查询公开发行源，发布核验访问托管与归档服务。申请时间戳时发送归档摘要和随机数。各项查询会向相应服务暴露请求信息 |

客户端、云盘与模型服务的传输、保留期限、跨境处理及费用受各自条款和部署设置约束。未经授权，不得向外部服务提交私人材料、商业秘密、受限技术、同行评议中的他人稿件或基金申请书。自动脱敏仍需人工复核，尤其要检查自由文本、图件和附件元数据。

使用者应按适用法律核对保密、个人信息保护、数据出境、技术出口及出口管制要求。仅凭公开链接或开源许可不能推定所有技术和数据均可自由转移。

本项目不训练或托管模型。使用者将工具接入其他服务时，须另行核对适用的服务条款和监管要求。人工智能辅助内容能否受保护及其权利归属，须结合实际创作过程、适用法律和相关协议判断。使用者应遵守研究机构和出版方的披露要求，并核实引用、程序及结论。

## 五、第三方材料与可选工具

核心脚本依赖 Python 标准库。调用特定功能时，可能需要本机另行安装的程序和库。下列工具及服务的使用和再分发条件由各自的权利人规定。

| 用途 | 涉及的组件 |
| --- | --- |
| 受管配置与科研协作 | 各客户端、模型服务、CC Switch、Zotero 及可选的 Zotero 接口 |
| 图件内容核验 | 显式启用图件渲染时可用 Pillow，处理 PDF 时还需 pypdfium2 及其 PDFium 后端 |
| 压缩会话读取 | 根据可用环境使用 Python 内置的 Zstandard 支持、第三方 zstandard 库、本地 zstd 命令或 Node.js |
| 形式证明与版本核验 | Lean 4、Git、签名验证工具及时间戳校验所需的 OpenSSL |
| 持续集成与归档 | 工作流引用的 GitHub Actions、GitHub 托管服务、Zenodo 及时间戳服务 |

仓库随历史凭证保存的 FreeTSA 公开根证书用于验证对应时间戳，证书来源见[存档说明](.timestamps/README.md)。重新打包时，应逐项核对实际包含的文件、链接方式、接口、修改内容和分发方式。仅凭工具由独立进程启动，不能确定其许可与拟议的分发方式相容。

## 六、权利异议与安全报告

| 事项 | 提交方式 |
| --- | --- |
| 署名勘误、商标用语、可公开的合规异议 | 使用[公开异议模板](.github/ISSUE_TEMPLATE/compliance_and_ip_notice.md)，只列版本、位置、公开依据和预期处理方式 |
| 正式版权、商标或私人信息移除请求 | 查阅 [GitHub 内容移除流程](https://docs.github.com/en/site-policy/content-removal-policies/submitting-content-removal-requests)，选择对应类别。根据[版权通知政策](https://docs.github.com/en/site-policy/content-removal-policies/dmca-takedown-policy)，通知或反通知经部分信息遮蔽后仍可能公开 |
| 本仓库软件安全漏洞 | 按[安全政策](SECURITY.md)私密报告，不要将可利用的细节附在公开异议中 |

维护者收到异议后会核实涉及的版本与具体材料，并视情况更正署名、澄清说明、限制传播或移除内容。为核查而采取的临时措施不代表责任认定。公开讨论区不得提交合同、身份证明、私人联络方式或未公开权属文件。

适用《中华人民共和国民法典》第一千一百九十五条至第一千一百九十七条时，权利人与网络用户应按相应程序向网络服务提供者提交必要的通知、声明及依据。错误通知造成损害可能产生侵权责任。涉及权属争议、反通知或紧急保全时，请及时取得适用法域的专业法律意见。

## English summary

This independent project is not affiliated with or endorsed by the vendors whose products it supports. The [Apache License 2.0](LICENSE) governs the software contributed under it. Retain applicable notices when redistributing the work. Check the terms for third-party components separately. The author's scholarship acknowledgement describes support for study abroad. It does not establish who owns the software.

The software is provided "AS IS" subject to applicable law and written agreements. Formal proofs and consistency checks have a defined scope. Engineering decisions require independent validation. Check who can access the materials before enabling model calls, replay or cloud synchronization. A configured end-of-session hook can export the conversation and project notes.

Use the [public issue template](.github/ISSUE_TEMPLATE/compliance_and_ip_notice.md) for corrections that require no private evidence. Follow [GitHub's removal procedures](https://docs.github.com/en/site-policy/content-removal-policies/submitting-content-removal-requests) for formal requests and the [security policy](SECURITY.md) for vulnerabilities. This summary is informational. The license text and applicable law govern.
