# RFC 3161 时间戳凭证

本目录保存为已发布制品申请的 RFC 3161 可信时间戳，可用于核验对应内容至迟在时间戳所载时刻已存在，且待验文件的摘要与凭证一致。时间戳仅证明特定字节内容的存在时间，不能单独证明作者身份；其作为电子数据的证明力由裁判机构依法认定，本凭证不构成公证。

## V1.0.0

| 项目 | 内容 |
| --- | --- |
| 制品 | `Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness-V1.0.0.zip` |
| 来源 | Zenodo 记录 [10.5281/zenodo.24293508](https://doi.org/10.5281/zenodo.24293508)（V1.0.0 版本 DOI） |
| 大小 | 656,229 字节 |
| SHA-256 | `3a641f079bec69836f09437d06c9aca370cbb7a478bd78a7f1e6c5c5d567fb63` |
| 时间戳机构 | FreeTSA（`https://freetsa.org/tsr`） |
| 时间戳时间 | Nov 16 22:01:49 2026 GMT（UTC+8 为 Nov 17 06:01:49 2026） |
| 响应序列号 | `0x0A12E460` |

各文件用途如下。

- `Antigravity_Codex_ClaudeCode_DeepSeekHarness-V1.0.0.zip.sha256`：制品 SHA-256 摘要。
- `Antigravity_Codex_ClaudeCode_DeepSeekHarness-V1.0.0.zip.tsq`：RFC 3161 时间戳查询（DER）。
- `Antigravity_Codex_ClaudeCode_DeepSeekHarness-V1.0.0.zip.tsr`：RFC 3161 时间戳响应（DER）。
- `freetsa-cacert.pem`：FreeTSA 根证书，用于校验证书链。

时间戳针对 Zenodo 存档的发布包，而不是 GitHub 自动生成的源码压缩包；后者不保证长期字节一致，不适合作为固定哈希对象。

### 复核

在仓库根目录打开 Bash 终端。先独立确认 FreeTSA 根证书的来源和指纹。将首版 Zenodo 原始 ZIP 下载到仓库之外，在以下命令的提示下输入该文件的绝对路径。不要用重新打包的源码替代原件。

```bash
read -r -p '首版 Zenodo 原始 ZIP 的绝对路径 ' archive
prefix=.timestamps/V1.0.0/Antigravity_Codex_ClaudeCode_DeepSeekHarness-V1.0.0.zip
ca=.timestamps/V1.0.0/freetsa-cacert.pem
sha256sum "$archive"
openssl ts -verify -data "$archive" -in "$prefix.tsr" -CAfile "$ca"
openssl ts -verify -queryfile "$prefix.tsq" -in "$prefix.tsr" -CAfile "$ca"
```

核对首版 ZIP 的 SHA-256 与上表一致。两次 OpenSSL 验证分别核对原件与响应、请求与响应，均应返回 `Verification: OK`。首版请求未指定随机数，不能据此声明已核验随机数。可从[首版归档](https://zenodo.org/records/24293508)取得原件。

## Sectigo 时间戳的离线核验

[Zenodo 固定存档](https://doi.org/10.5281/zenodo.25132555)对应的时间戳由 Sectigo 签发。发布时使用独立的 OpenSSL 命令完成核验。这里保存了原始请求与响应，以便在维护仓库中复核。压缩包的版本、文件数、摘要、签发机构和签发时间统一查阅[版本证据清单](release-evidence.json)。

本节仅适用于签发机构为 Sectigo 且保存了下述文件的版本。按版本 DOI 查找对应记录。`tag` 与本目录下存放凭证的子目录同名。目录中 `request.tsq` 保存原始 ZIP 摘要（除早期 `V6.3.0` 未指定请求随机数外，其余版本一并包含请求随机数），`response.tsr` 保存签名响应和证书链。

在含有本节说明的历史快照或维护环境中打开 WSL 或 Linux 终端。安装 OpenSSL 3 后，将 Zenodo 原始 ZIP 下载到系统临时目录。下列命令只读本地材料，无须登录或再次申请时间戳（使用 `openssl ts -verify` 分别核对原件与响应、请求与响应）：

```bash
read -r -p 'Zenodo 原始 ZIP 的本机路径 ' archive
read -r -p '与版本 DOI 对应的完整标签 ' tag
openssl ts -verify -data "$archive" -in ".timestamps/$tag/response.tsr" -CAfile "<独立核验的根证书路径>"
openssl ts -verify -queryfile ".timestamps/$tag/request.tsq" -in ".timestamps/$tag/response.tsr" -CAfile "<独立核验的根证书路径>"
```

核对两次命令退出码均为 `0` 且输出 `Verification: OK`，并与清单中的 `archive.sha256`、`timestamp.request_sha256` 和 `timestamp.response_sha256` 对照。若本机证书库缺少所需根证书，请在仓库外准备经独立核验的根证书 PEM 文件，并将 `-CAfile` 指向该文件，请勿从签发响应中自动接受新根证书。

### 软件遗产存档

上述 [Zenodo 固定版本记录](https://zenodo.org/records/25132555)提供了 [Software Heritage 目录标识](https://archive.softwareheritage.org/swh:1:dir:f7b9ce0c6920e5db65b7212aba143531824c327f/)。该记录以项目 DOI 为来源，所指对象是版本压缩包展开后的目录。核对时，先从固定版本记录读取完整的 `swh.swhid`，再依次检查快照、发布对象、目录和文件。

该目录与原始 ZIP 的 189 份文件逐一对应，路径、大小、Git 文件对象标识和 SHA-256 均相符。归档目录标识与 Git 提交、Git 树及 ZIP 文件摘要属于不同的核验对象。这里确认的是单版源码快照，不能据此推断整仓 Git 历史的收录情况。按 GitHub 地址检索不到记录时，也应检查 Zenodo 版本记录中的标识。

维护者可核对已有归档标识与发布记录；标识尚未生成或服务暂不可用时，保留原始归档，稍后重新核对。

## 版本与检查记录

[历史版本证据清单](release-evidence.json) 按标签记录对应提交、当时的插件版本、公开发布编号，以及主干和标签推送在指定工作流中的运行编号、尝试次数和结论。清单的覆盖上限见 `through`。没有查到对应记录时该项为 `null`，不得由其他提交的检查结果补齐。

历史标签、插件版本与归档编号分别保存。首个公开标签对应的内部版本采用当时源文件声明。后续发布只新增条目，已有标签保持原位。核对时应使用精确提交和运行编号，不依赖会持续更新的徽章。

每项记录中的 `tag_object` 为标签引用的直接目标，`commit` 和 `tree` 分别为提交和文件树。轻量标签没有独立的签名对象。`github_commit_verified` 与 `github_tag_verified` 表示复核时 GitHub 返回的签名验证状态。`immutable` 和 `published_at` 取自对应正式发布。记录使用 UTC 时间。

`archive` 仅记录在本项目的 Zenodo 版本列表中找到并核对过的压缩包。`sha256` 对应原始下载字节，`file_count` 为文件数。`missing`、`added` 和 `changed` 分别记录缺失、新增和实质变更的文件数，`crlf_count` 单列按仓库规则检查的换行差异。没有匹配项时保留 `null`，不能据此断言相应制品从未存在。

最新正式版的外部归档在发布后才生成。发版核验仅在自动销毁的系统临时目录（如 Python `tempfile.TemporaryDirectory()`）内下载原始 ZIP 完成字节大小、文件数、SHA-256 及可选时间戳核验，并即时输出不可变存证摘要，严禁在仓库上级目录或其他持久路径新建滞留仓外存证目录；若当次签发了 RFC 3161 时间戳凭证，于后续正常维护提交归入本目录并更新历史清单，未取得凭证的历史版本保留 `timestamp: null` 且不追认签发时间。

[V6.3.0 的固定版本归档](https://zenodo.org/records/25305096)已按标签逐文件核对，原始压缩包的摘要、文件数量和换行差异见[版本证据清单](release-evidence.json)。该版本已取得 Sectigo RFC 3161 时间戳（签发时间见证据清单，请求与响应凭证保存在 `.timestamps/V6.3.0/`）。Software Heritage 方面仅取得 Save Code Now 仓库快照 `swh:1:snp:5cd2056e0dcefb8902cb5d19110a0a2a22a53831`（任务 2770055，任务状态 succeeded，访问状态 full），未与 Zenodo 归档逐文件比对，因此 `software_heritage` 字段保留为 `null`。

[V6.5.0 的固定版本归档](https://zenodo.org/records/25454266)已按标签逐文件核对（共 146 份文件），原始压缩包的摘要、文件数量和换行差异见[版本证据清单](release-evidence.json)。该版本已取得 Sectigo RFC 3161 时间戳（签发时间见证据清单，请求与响应凭证保存在 `.timestamps/V6.5.0/`），其 [Software Heritage 目录标识](https://archive.softwareheritage.org/swh:1:dir:127fcd6fa06d58d1d629567553f4839d91601c1b/)已与原始 ZIP 的 146 份文件按路径、大小、Git 文件对象标识与 SHA-256 逐一核对相符。

[V6.5.2](https://zenodo.org/records/25528197)（148 份文件）、[V8.0.1](https://zenodo.org/records/25656180)（161 份文件）与 [V8.1.0](https://zenodo.org/records/25821995)（182 份文件）的固定版本归档均已按对应标签逐文件核对并记入[版本证据清单](release-evidence.json)；其中 `V6.5.2` 与 `V8.0.1` 未申请独立时间戳（`timestamp` 记为 `null`），`V8.1.0` 已取得 Sectigo RFC 3161 时间戳并将请求与响应凭证保存在 `.timestamps/V8.1.0/`。

## DOI 体系与后续发版

- **Concept DOI** `10.5281/zenodo.24293507`：代表整个项目，始终解析到最新版本。根目录 `README.md` 的徽章使用它，发布新版本后无需修改徽章。
- **Version DOI** `10.5281/zenodo.24293508`：V1.0.0 的固定存档标识；首版凭证只适用于该固定归档。其余版本须分别查询版本 DOI。
- 后续发布时，在 GitHub 正式发布后检查 Zenodo 的实际归档状态、版本 DOI 和文件内容。触发归档不等于已收录。已发表的标签不要移动或重新创建。
