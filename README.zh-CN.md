# PLA · Personal Local Agent

**让 ChatGPT 的本地工具箱，随任务展开。**

PLA 把你授权的 Windows 文件、程序和专业组件组织成一套按任务发现的本地工具系统；也能独立检索已启用的 Skill，为 ChatGPT 提供工作方法。工具箱可以持续扩展，每次任务只需查询相关能力：常用操作直达，专业工具按需展开。你用熟悉的 ChatGPT 分析和安排工作，实际操作发生在自己的电脑上。

[下载 PLA Desktop 2.0.0（Windows x64）](https://github.com/ymao31196-blip/plus-local-agent/releases/download/desktop-v2.0.0/PLA.Desktop_2.0.0_x64-setup.exe) · [发布说明与校验](https://github.com/ymao31196-blip/plus-local-agent/releases/tag/desktop-v2.0.0) · [English](README.md) · [源码安装（进阶）](#源码安装进阶)

## 一条请求，工具随着任务展开

> 把这个文件夹里的几张表汇总，做成一份可编辑的报告。

ChatGPT 可以先查询列目录、读文件等常用工具的参数，确认资料。发现需要处理表格或生成文档时，再检索 Office 组件，展开相关工具，查看准确的输入结构。如果你有自己的报告写法，它还可以查找匹配的 Skill，读完再安排工作。

这个例子展示调用流程，完整任务尚待单独实测。Office 需要安装和启用，Skill 需要来源获准并处于启用状态。

```mermaid
flowchart TD
    A["你：把几张表汇总成可编辑报告"] --> B["ChatGPT：理解任务、安排步骤"]
    B --> C["常用工具：直接查询实时参数"]
    B --> D["专业工具：按任务检索组件"]
    D --> E["展开相关工具 · 查看精确参数"]
    B -.-> S["独立 Skill 检索 · 读取工作方法"]
    S -.-> B
    C --> F["ChatGPT 选择调用"]
    E --> F
    F --> G["PLA 调用入口：检查可用性、参数、权限与确认"]
    G --> H["Windows 本机执行 · 返回可核对结果"]
```

发现阶段提供信息和建议。Skill 为 ChatGPT 的任务规划提供工作方法。文件读写、Office 操作和程序执行各自经过调用检查，权限由用户授权，Skill 本身不授予权限。

## 今天能拿它做什么？

- 研究资料散在几个目录？先让 ChatGPT 阅读文件名和内容、整理分类方案，再决定改动哪些文件。
- 手头有几张表和一堆课件？启用 Office 等相关组件，处理可编辑的文档、表格和演示稿，留下能接着用的文件。
- Python 项目报错？从源码和测试日志查原因；运行程序或 Shell 的授权方式由你选择。

出门也能接着做。只要 Windows 电脑保持 PLA 和 Tunnel 运行，且 ChatGPT 的 MCP 连接已经授权，你就能在支持该连接的手机或另一台设备上，继续用熟悉的 ChatGPT 对话完成工作。

## 工具多起来之后，怎么管？

**按任务发现。** 常用工具通过 `basic_tool_schemas` 查询当前参数结构，需要专业能力时才使用 `capability_search`、`component_expand` 和具体工具描述。逻辑组件让 AI 先理解一组工具能做什么，再选择需要展开的部分。组件与 Skill 各有检索入口，分别提供可执行能力和工作方法。实时启用状态、组件描述及可热更新的本地路由建议参与发现，选择仍由 ChatGPT 判断。

**把动作交给合适的工具。** PLA 提供文件、Git、Office、浏览器等专用能力，也支持受控程序和 Shell。专用能力能直接检查输入和对应权限；需要运行命令时，仍可由你选择本机审查方式。独立执行器保留受控任务请求状态，HTTP Runtime 重启后可重新接回已有请求；结果未确认时避免重放。

**在桌面上看得见。** 一次启动后，Runtime 和远程 Tunnel 各自显示状态；组件可以分别安装、启用和更新，Skills 也有独立管理入口。工作区读写、执行权限、Shell 授权、活动记录和诊断都能在 PLA Desktop 中查看。ChatGPT 的远程授权与真实调用仍需单独验证。

[工具发现设计](docs/discovery_manifest_schema_v1.md) · [路由建议与调用示例](CHAGENT.md) · [Provider 管理](docs/provider_lifecycle.md)

### 发现设计有过怎样的验证？

2026 年 11 月 26 日，项目用 100 条带相关性标签的查询和当时采集的 476 条能力元数据，在重建的合成注册表上进行离线检索回放。相比旧的别名匹配基线，Manifest + BM25 方案的 Recall@3 从 81.6% 提高到 96.5%，Recall@5 从 81.6% 提高到 100%。

评测范围限于这批历史标注查询的离线召回表现，数据集和标签均由项目构建，未执行业务工具。Desktop 2.0 端到端任务、工具选择成功率、Token 及使用额度的节省均需另行评测。[完整离线回放报告](docs/discovery_bm25_report_20261126.md)

Desktop 2.0.0 已正式发布。发布时通过 235 项源码和门禁测试、8 套 UI、33/33 冻结 MCP 验收及安装包解包、Tauri 更新签名验证。真实账户的首次安装、升级、回滚及 ChatGPT/Tunnel 端到端等未在本轮实测。[实际发布与验收范围](https://github.com/ymao31196-blip/plus-local-agent/releases/tag/desktop-v2.0.0) · [源码发布说明](docs/desktop-v2.0.0-release-notes.md)

## 开始使用

桌面版面向 Windows 10/11 x64，具体兼容与验收范围见发布说明。安装包内含 Runtime、基础 Python 运行环境和 Tunnel 客户端。普通桌面用户可直接安装，Git、Python、Node.js、Rust 和独立 Tunnel 客户端等部署依赖可留到进阶源码安装时再准备。

本次发布包含桌面版及源码，浏览器扩展沿用历史发布；普通文件与程序工具直接通过桌面版使用。

### 安装

从 [Desktop 2.0.0](https://github.com/ymao31196-blip/plus-local-agent/releases/tag/desktop-v2.0.0) 下载 Windows x64 setup EXE 与 `SHA256SUMS.txt`。Source code 压缩包供源码部署使用。可在 PowerShell 核对下载文件的 SHA-256：

```powershell
Get-FileHash -Algorithm SHA256 -LiteralPath (Read-Host '安装包的完整路径')
```

双击安装，通常使用普通 Windows 用户权限即可；安装器可能联网补充 WebView2。

### 填好两项连接信息

打开 [OpenAI Tunnel 管理页面](https://platform.openai.com/settings/organization/tunnels)，选好组织/项目，为这台电脑创建或选择 Tunnel 并复制 Tunnel ID。再到 [API Keys](https://platform.openai.com/api-keys) 创建有 Tunnel 使用权限的专用 Runtime API Key。

打开 PLA Desktop，在首次配置页填入这两个值并保存。密钥通过 Windows DPAPI 保存在当前用户的独立数据目录。

管理 Tunnel 需要 `Tunnels Read + Manage`，运行客户端需要 `Tunnels Read + Use`。如需更多权限，请联系组织管理员。请使用专用 Runtime API Key，密钥留在本机；切勿公开密钥或使用 Organization Admin Key。[官方连接指南](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels)

### 给它一个目录试试

在工作区页面添加一个小目录，初次只开读取。需要修改文件或运行程序时，再增加写入或受控执行权限。变更授权前先停止服务，配置后返回总览启动 PLA，检查 Runtime 和 Tunnel。

随后在 ChatGPT 可用的 MCP/连接器设置里授权此连接（菜单和可用性取决于账户）。发一条消息：

> 调用 PLA，列出我刚授权的 demo 文件夹里的文件。

看到文件列表，就完成了 ChatGPT → Tunnel → PLA 的连接测试。本机状态就绪只能说明本地服务状态，远程授权仍需单独确认。

操作网页、处理 Office 文件或复用 Skills 时，再打开组件管理。审查安装计划，安装后逐个启用和验证。Skill Library 支持使用桌面包内审查过的 Wheel，个人 Skill 来源仍需授权。[组件入门](docs/component_management_quickstart.md) · [Skill Library](docs/skill_library_provider.md)

## 安全与使用边界

**工作区权限。** 只把任务需要的目录交给 PLA，将整个 C 盘、D 盘或存有凭据的目录留在授权范围之外。工作区、程序允许清单和确认策略约束 PLA 的工具调用；普通本地程序和 Host Shell 仍以当前非管理员 Windows 用户权限运行，可能访问授权目录之外的资源。工具结果会返回给 ChatGPT。

**Shell 授权。** 建议从 Reviewed 开始：除单独的精确授权规则外，每次请求都要在本机审查。Trusted 有时限；Unrestricted 会持续生效，直到在本机修改。Shell 的初始目录不是文件系统沙箱。另有默认关闭的 Windows AppContainer 实验执行路线，使用受限的私有项目快照及明确交付；适用范围限于这条实验路线，普通 Host Shell 不在其中，各工具链的兼容性需单独验证。

**安装与更新。** 以 Release 的签名声明和校验值为准。Tauri 签名用于应用内更新，Windows Authenticode 签名用于发布者身份认证；未取得 Authenticode 的安装包可能触发 Windows 未知发布者提示。保留整机安全防护。升级或卸载前先备份配置、保存任务，目前不承诺自动回滚。

**排查连接。** Runtime 未就绪，先看诊断日志和端口；Tunnel 连接异常，再查组织权限、密钥和网络/代理。桌面版与源码版使用独立数据目录，运行两套实例时请分配各自的端口。需要彻底退出时，选择系统托盘的「退出」。安装第三方 MCP 与 Skill 前请检查来源。

[架构与安全边界](docs/desktop-v1-architecture.md) · [Shell 授权与生命周期](docs/pla_unified_shell_execution_20261206.md) · [项目沙箱](docs/pla_project_sandbox_20261130.md) · [风险与文件交付](docs/artifact_security.md)

## 源码安装（进阶）

想自行部署或研究实现，可以从 [plus-local-agent 仓库](https://github.com/ymao31196-blip/plus-local-agent) 检出所需的 release tag。准备 Git for Windows、Python 3.11、Node.js/npm 和相应组件，参照 [源码部署指南](docs/customer_installation.md) 执行 `install.ps1`；`install.ps1 -ValidateOnly` 可以先检查环境。

源码版需要自行准备 [官方 Tunnel client](https://github.com/openai/tunnel-client/releases) 与本机凭据。外部依赖缺失时安装可能为 PARTIAL。`config/tunnel.local.yaml`、本机授权、凭据和运行状态留在本机；不要将密钥提交到 Git。

[系统设计](docs/architecture.md) · [按需工具与组件](docs/discovery_manifest_schema_v1.md) · [Provider 管理](docs/provider_lifecycle.md) · [Office 增强](docs/office_enhancement.md) · [Web Invocation API](docs/web_invocation_interface.md)（默认关闭） · [源码目录](docs/source_layout.md) · [历史发布](https://github.com/ymao31196-blip/plus-local-agent/releases)

旧版 Desktop 1.4.0：[发布页](https://github.com/ymao31196-blip/plus-local-agent/releases/tag/desktop-v1.4.0) · [安装包](https://github.com/ymao31196-blip/plus-local-agent/releases/download/desktop-v1.4.0/PLA.Desktop_1.4.0_x64-setup.exe) · [校验文件](https://github.com/ymao31196-blip/plus-local-agent/releases/download/desktop-v1.4.0/SHA256SUMS.txt)。

## 开源许可

PLA 自有源码采用 [Apache-2.0](LICENSE)，第三方组件与依赖保留原许可证，详见 [第三方许可及来源](docs/desktop-v1-third-party-notices.md)。
