# 安全政策与漏洞报告

项目维护者优先处理主分支和最新稳定版的安全问题。早期版本原则上不单独提供补丁。报告旧版本的问题时，请注明其在现行版本中的复现情况，无法确认时注明尚未核实。

## 一、受理范围

| 问题类型 | 受理方式 |
| --- | --- |
| 安装、升级或卸载误改个人文件，目录保护失效，授权超出批准范围 | 通过本仓库私密报告 |
| 钩子、模型探测、供应商配置、跨端调用、会话恢复或云盘导出泄露数据 | 通过本仓库私密报告 |
| 总控核验、Lean 4.36.0 内核重放、跨端调用或安装部署流程出现未授权执行、越界访问或校验失效 | 通过本仓库私密报告 |
| 数值结果、推导判定或文档有误，未涉及安全风险 | 使用公开缺陷模板，提供可公开的合成示例和适用条件 |
| 客户端、外部服务、编译器或第三方库自身的漏洞 | 向相应供应商或项目报告。本仓库的调用或配置若另有缺陷，可同时私密告知维护者 |

商标、署名、许可和私人信息移除请求应按[法律说明](LEGAL.md)第六节处理。

## 二、私密报告与应急处置

**请使用 [GitHub 私密漏洞报告](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/security/advisories/new)。** 可从仓库的 Security 页面选择 Report a vulnerability。不要在公开 Issue、拉取请求、提交说明或评论中披露未修复的利用细节。如果通道暂时不可用，请只公开提示维护者检查报告入口。

若已发生泄露，请立即停止相关同步或调用，通过服务方撤销或轮换受影响的凭据，并检查共享目录、历史记录与接收范围。限制原始记录的访问权限。审查共享范围时同时检查文件名、标题、截图、回执和历史版本。删除当前文件无法撤回他人已经获得的副本。

请在授权的隔离环境中使用合成材料复现。报告应包括以下信息。

1. 受影响的标签或提交、运行环境、组件及必要的配置条件。
2. 最小复现步骤、预期限制和实际行为，注明相关文件和行号。
3. 影响范围、已采取的措施以及仍不确定的事项。
4. 如有修复建议，请提供脱敏后的说明和验证结果。

即使经私密通道，也请移除密钥、真实会话、个人标识、内部地址、主机信息及未公开的研究数据。避免附上完整配置、数据库、仓库镜像和未经处理的截图。不得在他人的设备或服务上进行未获授权的测试。

## 三、修复与披露

维护者将核实影响版本与复现条件，评估临时缓解措施并协调修复。确认修复后，将通过 GitHub 安全公告或[更新日志](CHANGELOG.md)说明影响、修复版本和必要的用户操作。公开材料不包含报告人的私人信息或未脱敏的复现数据。

本项目由个人维护，不设漏洞赏金，也不承诺固定响应期限。请在修复和披露安排明确前限制技术细节的传播。

## English summary

Security support focuses on the default branch and the latest stable release. Report vulnerabilities in this project's tools, integrations, exports and verification procedures through [GitHub Private Vulnerability Reporting](https://github.com/Xinyu-Li-1997/Antigravity_Codex_ClaudeCode_DeepSeekHarness/security/advisories/new). Contact vendors about defects in their own software or services.

If data has been exposed, stop the affected transfer and revoke or rotate compromised credentials. Share a minimal reproduction using synthetic data. Omit secrets and identifying information even in private reports. Coordinate disclosure with the maintainer. The project offers no bounty or guaranteed response time.
