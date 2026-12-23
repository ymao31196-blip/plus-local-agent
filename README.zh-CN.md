# PLA · Personal Local Agent

**电脑在家，工作不一定要坐在电脑前。**

在 ChatGPT 里说说你想做的事，PLA 就能帮它调用你电脑上的文件和程序。你来设置工作区和权限，ChatGPT 理解任务，PLA 在这台 Windows 电脑上执行。

[下载 PLA Desktop / Releases](https://github.com/ymao31196-blip/plus-local-agent/releases) · [English](README.md) · [源码安装（进阶）](#源码安装进阶)

此前已公开的桌面 1.4.0：[Desktop v1.4.0](https://github.com/ymao31196-blip/plus-local-agent/releases/tag/desktop-v1.4.0) · [Windows x64 安装包](https://github.com/ymao31196-blip/plus-local-agent/releases/download/desktop-v1.4.0/PLA.Desktop_1.4.0_x64-setup.exe) · [校验文件](https://github.com/ymao31196-blip/plus-local-agent/releases/download/desktop-v1.4.0/SHA256SUMS.txt)。历史版本下载链接保留。

## 今天想让它帮你做什么？

- 「把这个文件夹里的资料按主题整理一下。」先给读取权限，让 AI 看完资料、给出方案，再决定改哪些文件。
- 「帮我把这几张表汇总，生成一份可编辑的报告。」装好并启用 Office 组件，就可以和 ChatGPT 一起处理表格、文档或演示稿。
- 「帮我查查 Python 项目为什么报错。」让 AI 读源码、运行测试，把错误和结果带回来。执行命令的授权方式由你选择。

出门也能接着做。只要 Windows 电脑上的 PLA 和 Tunnel 保持运行，你就能在手机或另一台设备的 ChatGPT 中使用已授权的连接。

## 桌面 2.0 有什么变化？

- 点击一次启动，本机 Runtime 和远程 Tunnel 各有状态显示。启动慢、等待连接或结果待确认时，会给出对应提示。ChatGPT 是否连通，还得调用工具验证。
- 常用工具能直接查询参数结构，专业能力按组件发现。安装、启用、更新组件或者管理 Skills，都可以在桌面端完成。
- 独立执行器会保留受控任务的请求状态。HTTP Runtime 重启后可以重新接回已有请求，避免重复执行命令。
- 工作区的读写和执行权限、Shell 授权、活动记录和诊断，在桌面端就能查看和管理。

这是 Desktop 2.0.0 的发布源码，计划对应 `desktop-v2.0.0`。实际公布的安装包、签名、校验和验收范围见 [Release](https://github.com/ymao31196-blip/plus-local-agent/releases) 与 [2.0 发布说明](docs/desktop-v2.0.0-release-notes.md)。源码版本号不能替代安装、升级或远程连接验收。

## 开始使用

桌面版面向 Windows 10/11 x64，具体兼容与验收范围见发布说明。安装包内含 Runtime、基础 Python 运行环境和 Tunnel 客户端。普通桌面用户可直接安装，无需预装 Git、Python、Node.js、Rust 或另行下载 Tunnel 客户端。

本次交付桌面版及源码。浏览器扩展安装包不在本轮发布范围内，普通文件及程序工具也无需扩展。

### 安装

在 [Releases](https://github.com/ymao31196-blip/plus-local-agent/releases) 中选好已公布的桌面版本，从 Assets 下载 Windows x64 setup EXE 与 `SHA256SUMS.txt`。Source code 压缩包供源码部署使用。可在 PowerShell 核对下载文件的 SHA-256：

```powershell
Get-FileHash -Algorithm SHA256 -LiteralPath (Read-Host '安装包的完整路径')
```

双击安装，通常无需管理员权限；缺少 WebView2 时安装器可能需要联网。

### 填好两项连接信息

打开 [OpenAI Tunnel 管理页面](https://platform.openai.com/settings/organization/tunnels)，选好组织/项目，为这台电脑创建或选择 Tunnel 并复制 Tunnel ID。再到 [API Keys](https://platform.openai.com/api-keys) 创建有 Tunnel 使用权限的专用 Runtime API Key。

打开 PLA Desktop，在首次配置页填入这两个值并保存。密钥通过 Windows DPAPI 保存在当前用户的独立数据目录。

管理 Tunnel 需要 `Tunnels Read + Manage`，运行客户端需要 `Tunnels Read + Use`。权限不足请联系组织管理员。不要使用 Organization Admin Key，也不要公开密钥。[官方连接指南](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels)

### 给它一个目录试试

在工作区页面添加一个小目录，初次只开读取。需要修改文件或运行程序时，再增加写入或受控执行权限。变更授权前先停止服务，配置后返回总览启动 PLA，检查 Runtime 和 Tunnel。

随后在 ChatGPT 可用的 MCP/连接器设置里授权此连接（菜单和可用性取决于账户）。发一条消息：

> 调用 PLA，列出我刚授权的 demo 文件夹里的文件。

看到文件列表，就完成了 ChatGPT → Tunnel → PLA 的连接测试。本机状态就绪只能说明本地服务状态，远程授权仍需单独确认。

操作网页、处理 Office 文件或复用 Skills 时，再打开组件管理。审查安装计划，安装后逐个启用和验证。Skill Library 支持使用桌面包内审查过的 Wheel，个人 Skill 来源仍需授权。[组件入门](docs/component_management_quickstart.md) · [Skill Library](docs/skill_library_provider.md)

## 安全与使用边界

**工作区权限。** 把任务需要的目录交给 PLA 就够了。别授权整个 C 盘、D 盘或存有凭据的目录。工作区、程序允许清单和确认策略约束 PLA 的工具调用；普通本地程序和 Host Shell 仍以当前非管理员 Windows 用户权限运行，可能访问授权目录之外的资源。工具结果会返回给 ChatGPT。

**Shell 授权。** 建议从 Reviewed 开始：除单独的精确授权规则外，每次请求都要在本机审查。Trusted 有时限；Unrestricted 会持续生效，直到在本机修改。Shell 的初始目录不是文件系统沙箱。另有默认关闭的 Windows AppContainer 实验执行路线，使用受限的私有项目快照及明确交付；它不覆盖普通 Host Shell，也不能保证所有工具链兼容。

**安装与更新。** 以 Release 的签名声明和校验值为准。Tauri 应用内更新签名与 Windows Authenticode 发布者签名用途不同；未取得 Authenticode 的安装包可能触发 Windows 未知发布者提示。保留整机安全防护。升级或卸载前先备份配置、保存任务，目前不承诺自动回滚。

**排查连接。** Runtime 未就绪，先看诊断日志和端口；Tunnel 不稳，再查组织权限、密钥和网络/代理。桌面版与源码版使用独立数据目录，别让两套实例占用同一端口。需要彻底退出时，选择系统托盘的「退出」。安装第三方 MCP 与 Skill 前请检查来源。

[架构与安全边界](docs/desktop-v1-architecture.md) · [Shell 授权与生命周期](docs/pla_unified_shell_execution_20261206.md) · [项目沙箱](docs/pla_project_sandbox_20261130.md) · [风险与文件交付](docs/artifact_security.md)

## 源码安装（进阶）

想自行部署或研究实现，可以从 [plus-local-agent 仓库](https://github.com/ymao31196-blip/plus-local-agent) 检出所需的 release tag。准备 Git for Windows、Python 3.11、Node.js/npm 和相应组件，参照 [源码部署指南](docs/customer_installation.md) 执行 `install.ps1`；`install.ps1 -ValidateOnly` 可以先检查环境。

源码版需要自行准备 [官方 Tunnel client](https://github.com/openai/tunnel-client/releases) 与本机凭据。外部条件不齐时安装可能为 PARTIAL。`config/tunnel.local.yaml`、本机授权、凭据和运行状态留在本机；不要将密钥提交到 Git。

[系统设计](docs/architecture.md) · [按需工具与组件](docs/discovery_manifest_schema_v1.md) · [Provider 管理](docs/provider_lifecycle.md) · [Office 增强](docs/office_enhancement.md) · [Web Invocation API](docs/web_invocation_interface.md)（默认关闭） · [源码目录](docs/source_layout.md) · [历史发布](https://github.com/ymao31196-blip/plus-local-agent/releases)

## 开源许可

PLA 自有源码采用 [Apache-2.0](LICENSE)，第三方组件与依赖保留原许可证，详见 [第三方许可及来源](docs/desktop-v1-third-party-notices.md)。
