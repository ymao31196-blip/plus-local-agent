# plus-local-agent

**ChatGPT是界面；PLA是运行时。**

PLA（plus-local-agent）让ChatGPT通过受控工具操作你自己的Windows电脑，包括本地文件、程序、浏览器、桌面软件和按需安装的MCP组件。ChatGPT负责理解任务和决定工具调用，PLA负责在授权范围内执行。只要目标电脑运行PLA和Secure MCP Tunnel，你也能在手机等其他设备上使用ChatGPT操控它。

**PLA Desktop v1.4.0（Windows x64）** 新增常用工具参数批量查询和分级 Shell 授权。安装包提供 Tauri 更新签名，未使用 Windows Authenticode 签名。PLA 不提供操作系统级隔离。

**开源许可证：** PLA自有源码采用[Apache-2.0](LICENSE)。第三方组件及其依赖保留各自的许可证，详见[第三方许可说明](docs/desktop-v1-third-party-notices.md)。

[**下载PLA Desktop v1.4.0**](https://github.com/ymao31196-blip/plus-local-agent/releases/tag/desktop-v1.4.0) · [全部Releases](https://github.com/ymao31196-blip/plus-local-agent/releases) · [English](README.md) · [源码安装（进阶）](#源码安装进阶)

[PLA Browser Companion 2.1.56 Beta 1](https://github.com/ymao31196-blip/plus-local-agent/releases/tag/extension-v2.1.56-beta.1) · 浏览器扩展独立下载，含 Native Host，支持 Chrome/Edge 125 及以上版本。Goal 连续运行仍在测试。[安装说明](browser_extension/R5-SETUP.md)

**v1.3.0更新：** 从宿主提供的`openai/session`元数据识别对话，为每个对话分配持久化本地编号，并在桌面活动列表和桌宠中标注每次可归因的工具调用。最近60秒有调用的对话标为活跃，随后保留60秒的“刚刚停止”状态；编号不依赖小时重置，也没有固定最大位数。新增Web Invocation API，允许明确授权的本地网页调用指定PLA工具，并通过现有TaskStore和权限策略执行。接口默认关闭，不增加MCP工具。验收范围及限制见[v1.3.0发布说明](docs/desktop-v1.3.0-release-notes.md)。

## PLA Desktop：软件下载、安装与连接教程

**适用于Windows 10/11 x64。** 桌面安装包已包含PLA Runtime、基础Python执行环境和Secure MCP Tunnel客户端。**普通用户无需下载GitHub源码，也无需提前安装Git、Python、Node.js或Rust**；这些是下方源码部署与开发方式才需要的依赖。

### 第一步：正确下载安装包

1. 打开[PLA Desktop v1.4.0发布页面](https://github.com/ymao31196-blip/plus-local-agent/releases/tag/desktop-v1.4.0)，历史版本可从[全部Releases](https://github.com/ymao31196-blip/plus-local-agent/releases)查找。
2. 展开**Assets（资源）**，下载Windows x64安装文件[`PLA.Desktop_1.4.0_x64-setup.exe`](https://github.com/ymao31196-blip/plus-local-agent/releases/download/desktop-v1.4.0/PLA.Desktop_1.4.0_x64-setup.exe)，以及对应的[`SHA256SUMS.txt`](https://github.com/ymao31196-blip/plus-local-agent/releases/download/desktop-v1.4.0/SHA256SUMS.txt)。**不要把“Source code (zip/tar.gz)”当作安装包。**

3. 在PowerShell中运行以下命令（下载路径不同请自行调整），将输出的SHA-256与`SHA256SUMS.txt`中安装包对应的值核对。

~~~powershell
Get-FileHash -Algorithm SHA256 -LiteralPath "$env:USERPROFILE\Downloads\PLA.Desktop_1.4.0_x64-setup.exe"
~~~

请将命令输出与v1.4.0 Release附件`SHA256SUMS.txt`中对应的安装包哈希核对。不要把本地签名测试包的SHA-256当成正式发布哈希。

### 第二步：安装并启动软件

双击下载的EXE，按照安装向导完成安装，再从Windows开始菜单打开**PLA Desktop**。采用当前用户安装，正常情况下不需要管理员权限。如果缺少Microsoft WebView2，安装器需要联网获取该组件。

当前安装包具有Tauri应用内更新签名，但**没有Windows Authenticode发布者代码签名**。Windows仍可能显示“未知发布者”或SmartScreen警告。请先核对GitHub下载来源及SHA-256，按自身安全判断决定是否继续，不建议关闭Windows整体安全防护。

### 第三步：准备你自己的Tunnel账号信息

进入[OpenAI Tunnel管理页面](https://platform.openai.com/settings/organization/tunnels)，选择正确的组织/项目，为**这台电脑**新建或选择Tunnel，复制形如`tunnel_...`的Tunnel ID。再进入[API Keys页面](https://platform.openai.com/api-keys)，创建具备所需权限的**专用Secret Runtime API Key**。创建/管理Tunnel需要`Tunnels Read + Manage`，运行Tunnel客户端需要`Tunnels Read + Use`；权限不足时需联系组织管理员。

**桌面安装包已经包含Tunnel客户端，不需要另外下载`tunnel-client.exe`，也不需要手动创建`control-plane-api-key.txt`文件。** 那是下方源码安装方式的操作。不要使用Organization Admin Key，也不要在GitHub Issue、聊天截图或公开文件中暴露API Key。详见[Secure MCP Tunnel官方文档](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels)。

### 第四步：完成PLA Desktop首次配置

1. 打开左侧**首次配置**。Runtime端口和Tunnel健康端口可以先保留默认值；填写**Tunnel ID**和**Runtime API Key**，点击**保存连接配置**。密钥由Windows DPAPI保存在当前用户的独立数据目录，不会写入项目源码。

   ![首次配置页面：端口、Tunnel ID与API Key输入区](docs/images/pla-desktop/02-first-setup.png)

   *首次配置页面示例：填写此电脑专用的Tunnel ID与API Key，截图不包含真实凭据。*
2. 打开左侧**工作区**，填写唯一的**Root名称**（如`demo`）和本机的**目录绝对路径**（如`D:\PLA-Test`），初次只勾选**读取**；确有需要再勾选**写入**和**受控执行**，点击**添加root**。变更授权前先停止Runtime。不要为了省事直接授权整个C盘、D盘或保存私人凭据的目录。

   ![工作区授权页面：Root名称、目录路径和独立读写执行权限](docs/images/pla-desktop/03-workspace-permissions.png)

   *工作区页面示例：先授权必要目录的读取权限，写入和执行按需开放。*
3. 返回**总览**或**首次配置**，点击**启动Runtime**，确认状态显示**MCP已就绪**；点击**运行验证**，完成真实本地MCP调用检查；再点击**连接Tunnel**，等待远端连接成功。**本地验证通过不等于ChatGPT已经授权并能调用工具。**

   ![PLA Desktop总览：Runtime和Tunnel连接状态](docs/images/pla-desktop/04-runtime-and-tunnel.png)

   *总览状态示例：运行状态来自演示数据；实际连接成功仍需用ChatGPT工具调用验证。*

PLA提供可执行程序自主授权：进入**设置→可执行程序授权**，仅对受信任的本机`.exe`完整绝对路径添加授权，可在同一列表中停用、恢复或撤销。停用后新的执行请求立即拒绝，但已启动的进程不会被自动终止。获得授权的程序仍以当前Windows账户权限运行，有可能访问工作区以外的数据。

### 第五步：连接ChatGPT，完成真实验收

按照[官方连接说明](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels)，在ChatGPT账户可用的**应用/连接器/MCP连接设置**中添加或授权与此Tunnel对应的连接。具体菜单和可用性以账户界面与官方说明为准；Platform API Key和ChatGPT侧的授权是两个不同环节。

保持电脑上的PLA Runtime与Tunnel运行，在ChatGPT中提出一个简单请求，例如：

> 调用我的PLA，列出已授权的`demo`工作区中的文件。

确认工具被真实调用且返回文件列表后，可以为这个测试目录开启写入权限，再试着新建并读取一份无关紧要的文本文件。完成这一步才算打通“ChatGPT→Tunnel→本机PLA”的实际链路。手机、网页端或其他设备上的ChatGPT也可以控制运行PLA的这台Windows电脑。

### 常见问题与组件安装

- **Runtime未就绪**：在**日志诊断**检查错误、端口占用和服务状态。
- **Tunnel连接不上**：核对Tunnel ID、API Key、组织权限与网络代理，必要时停止后重启服务。
- **ChatGPT发现不了PLA**：检查ChatGPT侧的MCP连接是否已授权、是否选中了正确的Tunnel，并在新对话里重新尝试。
- **关闭窗口后服务仍在**：PLA可能仍在系统托盘中运行；需要彻底关闭时，在托盘菜单选择**退出**。
- **需要浏览器、Office或Skills**：进入**组件管理→本机组件**，按需审查安装计划、安装依赖，再分别启用并检查连接。新版Desktop可从安装包内的已审查Wheel直接安装Skill Library，不要求用户另行下载服务端源码；私人Skill及其来源仍需单独授权。Skill Library页面集中提供查看、启停、同步与来源管理；新建、编辑或发布Skill交给ChatGPT经现有MCP安全流程处理。

<details>
<summary>查看组件管理和Skill Library界面示例</summary>

![PLA Desktop组件管理中的Provider安装、启停与连接状态](docs/images/pla-desktop/05-components.png)

*组件管理：安装成功后仍需单独启用和确认连接。*

![PLA Desktop Skill Library列表和启停状态](docs/images/pla-desktop/06-skill-library.png)

*Skill Library：集中查看、停用或启用Skill；新增和编辑内容可直接交给ChatGPT。此处为演示数据。*

</details>

更多细节见[桌面安装与验收说明](docs/desktop-v1-acceptance.md)以及[架构和安全边界](docs/desktop-v1-architecture.md)。

### 更新和安全边界

- **首次支持签名更新**：v1.0.0用户需手动安装一次v1.1.0；后续版本可使用应用内签名更新。运行重要任务时应先保存和停止，当前不承诺自动回滚。
- **签名含义**：Tauri签名用于校验应用内更新，不等于Windows Authenticode发布者身份认证。下载时仍应对照正式Release提供的SHA-256。
- **权限限制**：工作区授权、程序允许清单和确认机制能约束PLA工具行为，但它不是操作系统沙箱；经允许启动的程序仍拥有当前Windows账户的权限。启用第三方MCP和Skill前应审查来源。
- **配置保留**：Tunnel密钥使用Windows DPAPI加密保存在当前账户的数据目录。升级和卸载通常保留独立用户数据与授权工作区文件；仍建议定期备份重要配置。
- **验收范围**：发布者已测试本机Windows重启与登录自启动；未来更高版本的真实签名升级和篡改拒绝仍需单独验证。其他限制见发布说明。

## 源码安装（进阶）

下面是原有源码版/无界面版的安装方式，适合希望自行部署或开发PLA的用户。**桌面版不需要执行以下命令。**

### 环境要求

- Windows 10/11 x64
- Git for Windows
- Python 3.11
- 当前版本的Node.js与npm
- Microsoft Edge
- 目标电脑自己的Secure MCP Tunnel配置
- 如需完整Windows软件包管理能力，还需要WinGet MCP runtime
- 如需WPS Office Provider，还需要安装WPS Office

### 下载

先确定安装目录。下面示例把PLA安装到当前Windows用户目录下的`AI_Tools\plus-local-agent`；如需安装到其他位置，只修改`$PlaRoot`即可。

~~~powershell
$PlaRoot = Join-Path $env:USERPROFILE "AI_Tools\plus-local-agent"
New-Item -ItemType Directory -Force -Path (Split-Path $PlaRoot) | Out-Null
git clone https://github.com/ymao31196-blip/plus-local-agent.git $PlaRoot
Set-Location $PlaRoot
~~~

如需稳定部署，可以在安装前切换到对应release tag。

### 安装

执行仓库安装器：

~~~powershell
.\install.ps1
~~~

安装器会创建本地Python环境、安装经过审查的Provider依赖、检查运行条件并执行验证。Skill Library服务端为独立可选包；如需启用其18项工具，可阅读[Skill Library安装与管理](docs/skill_library_provider.md)，或者将独立Skill Library v0.5.1源码/Wheel路径传给`install.ps1 -SkillLibraryPackage`。如果此时尚未配置这台电脑自己的Secure MCP Tunnel，安装结果可能显示为**PARTIAL**。这通常表示本地PLA已经安装完成，只差Tunnel等外部连接条件，并不等于安装失败。

从OpenAI官方的[Tunnels管理页面](https://platform.openai.com/settings/organization/tunnels)（推荐）或[官方tunnel-client releases](https://github.com/openai/tunnel-client/releases)下载Windows x64 Tunnel client。选择`windows-amd64` ZIP，并解压到PLA目录旁边的独立目录中。程序文件名是`tunnel-client.exe`（中间是连字符`-`）。

官方配置入口：

- [创建或管理Tunnel并复制Tunnel ID](https://platform.openai.com/settings/organization/tunnels)
- [创建Secret API Key](https://platform.openai.com/api-keys)
- [Secure MCP Tunnel官方文档](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels)
- 如果Tunnel访问需要组织Owner或RBAC管理员授权，可查看[Roles](https://platform.openai.com/settings/organization/people/roles)和[Groups](https://platform.openai.com/settings/organization/people/groups)

创建或编辑Tunnel需要**Tunnels Read + Manage**权限；运行`tunnel-client`需要**Tunnels Read + Use**权限。请在正确的Platform组织/项目中创建这台机器专用的Secret Key，并把它作为runtime API key使用。PLA不应使用Organization Admin Key。

在`tunnel-client.exe`同一目录创建runtime key文件：

~~~powershell
$TunnelDir = Join-Path (Split-Path $PlaRoot -Parent) "tunnel-client"
$TunnelExe = Join-Path $TunnelDir "tunnel-client.exe"
$TunnelKey = Join-Path $TunnelDir "control-plane-api-key.txt"

# 在记事本中只粘贴这台电脑专用的runtime API key，然后保存并关闭。
# 不要把真实key直接写进PowerShell命令，以免进入命令历史。
if (-not (Test-Path -LiteralPath $TunnelKey)) {
    New-Item -ItemType File -Path $TunnelKey | Out-Null
}
notepad.exe $TunnelKey

Test-Path -LiteralPath $TunnelExe
Test-Path -LiteralPath $TunnelKey
~~~

最后两条命令都应返回`True`。key文件中只放API key本身，不要加入引号、变量名或`Bearer `前缀，也不要把真实key直接粘贴进PowerShell命令历史。

目录结构通常类似：

~~~text
AI_Tools\
|-- plus-local-agent\
|   `-- install.ps1
`-- tunnel-client\
    |-- tunnel-client.exe
    `-- control-plane-api-key.txt
~~~

然后配置Tunnel并启动PLA：

~~~powershell
.\install.ps1 `
  -TunnelId "tunnel_CUSTOMER_ID" `
  -TunnelClient $TunnelExe `
  -TunnelCredential $TunnelKey `
  -PersistEnvironment `
  -Start
~~~

PLA会把这台机器的Tunnel配置写入`config/tunnel.local.yaml`。该文件不会进入Git。不要复用其他电脑或其他用户的Tunnel ID、credential，也不要把key文件放进PLA仓库。

如果只想先检查前置条件，不执行安装：

~~~powershell
.\install.ps1 -ValidateOnly
~~~

更完整的部署说明见[docs/customer_installation.md](docs/customer_installation.md)。若使用用户可配置的Skill Source，独立安装与来源授权步骤请参考[Skill Library Provider说明](docs/skill_library_provider.md)；普通PLA安装不会预设开发者的个人Skill仓库。

## 核心能力

| 领域 | PLA提供的能力 |
| --- | --- |
| 本地执行 | 受控文件、进程、Python和本地程序执行；受治理的WSL访问；allow-list控制的`latexmk`/`xelatex`；以及对进程、服务、TCP/UDP端点、网络适配器、路由、IP接口metric/DHCP/MTU、IP/DNS配置、有界System/Application事件日志、计划任务状态、文件签名和workspace ACL的结构化PowerShell诊断 |
| 浏览器 | 独立Browser Runtime、PLA管理的持久profile、可复用登录态，以及基于语义accessibility/ref的浏览器交互 |
| Computer Use | 基于Windows UI Automation的桌面操作，并限制selector定向的输入注入fallback |
| 文档 | WPS Office自动化，以及经过审查的PDF和Markdown转换能力；旧的独立DOCX MCP组件已移除 |
| Windows管理 | 系统观察、WinGet集成以及边界严格的应用管理能力 |
| Artifact | 结构化Artifact导出、元数据、分块和provenance校验 |
| Provider | 基于manifest的MCP Provider、隔离运行环境与热更新 |
| Transaction | 带checkpoint、确认与恢复状态的持久多步骤动作 |
| Event与Policy | Event、Observer和Gate平面，用于审计与策略执行 |
| Workspace | 与PLA源码分离的本机授权root |
| Git | expected-HEAD、显式path的stage/remove、commit、tag与受控push |
| Runtime生命周期 | 独立Lifecycle Broker、受控HTTP重启、生产Execution Runner与健康检查 |

Browser Provider使用PLA管理的持久profile。你在该profile中登录网站后，后续浏览器任务可以复用保存的登录状态，而不需要每次从全新浏览器会话开始。PLA Browser Profile与日常Edge profile相互独立，也不会直接继承已经运行中的Edge登录态。

系统写操作使用独立的`windows.*` Capability边界，而不是不断扩大通用PowerShell工具权限。`windows.flush_dns_cache`需要显式`INVOKE`确认。`windows.service_control_preflight`是只读能力，在产生任何提权请求前报告服务状态、依赖服务状态、策略授权、Broker就绪状态和具体阻塞原因。`windows.service_control`还要求Transaction上下文，并要求本机`config/windows_actions.local.json`中存在对**精确服务+精确操作**的规则，因此授权`restart`不会自动等价于授权`stop`。服务操作会在排队前和Interactive Elevation Broker执行前再次检查；disabled或不稳定服务、无法停止的服务、以及仍有active dependent services时的stop/restart都会被拒绝。调用方不能自行提供可执行文件或命令行。

External-pending动作可以声明一个固定只读completion verifier。Transaction Envelope会在收到pending结果时立刻验证该verifier，并拒绝指向write、需要confirmation或需要transaction的Capability。被接受的completion contract会被持久化，普通`succeeded` checkpoint无法绕过；`core.transaction_complete_external`只能调用之前记录的verifier，并且只有verifier返回`completed`后才会把该step标记为成功。受Completion Gate保护的running动作即使PLA Runtime重启，也可以作为新的Transaction revision继续保持`running`并恢复；没有可信completion contract的普通running step仍会恢复为`interrupted`并被阻塞。Windows service control和提权软件迁移流程都会使用该Completion Gate。`windows.elevation_broker_restart`是独立确认型生命周期动作；当Broker繁忙时会拒绝重启，并且在替换前校验进程身份。如果你确实要在某台机器上授权特定服务操作，可复制`config/windows_actions.example.json`创建本机策略。该本地策略文件不进入Git，并且受普通PLA文件访问保护。

## 从任何设备使用ChatGPT

~~~text
ChatGPT Agent Brain
        |
        | MCP through Secure MCP Tunnel
        v
Stable Capability Surface
capability_search / component_expand / capability_describe / capability_invoke
        |
        v
PLA on the target Windows PC
        +-- Capability Registry / Broker
        +-- Semantic / Execution Policy
        +-- Production Execution Runner
        +-- Persistent Session Runtime
        +-- Browser / Computer Providers
        +-- Artifact Plane
        +-- Durable Task / Transaction Store
        +-- Event / Observer / Gate Plane
        +-- Runtime Lifecycle Broker
        +-- Interactive Elevation Broker
        +-- External MCP Providers
~~~

PLA内部没有第二套自主规划器，也不再把MCP Sampling作为主线执行路径。Provider只暴露经过审查的Capability；ChatGPT保持Agent Brain身份，并决定如何把这些能力组合成多步骤工作流。

## 稳定Capability入口

当前开发源码采用组件优先发现，仅暴露**10个顶层MCP工具**：4个能力发现与调用入口，以及6个诊断、文件交付、任务查询与取消入口。常用文件、Git、Python、PowerShell和批处理也进入按需发现体系。

~~~text
capability_search    → 逻辑组件与相关启用Skill摘要
component_expand     → 展开选定组件的工具摘要
capability_describe  → 获取指定能力的完整Schema
capability_invoke    → 受控执行
~~~

逻辑组件可按功能拆分大型Provider，无需增加实际运行进程或改变安装方式。新增和启用的Skill可通过自身描述参与组件发现，正文按需加载。完整目录仍可通过runtime.capability_catalog用于管理，而非日常任务路由。实际能力数量随已安装Provider及其状态变化。此次公开接口变更需要重新构建Runtime并刷新ChatGPT端MCP连接。

Provider manifest定义工具allowlist、risk level、confirmation要求、transaction要求、Artifact策略、runtime约束和dependency setup。

Python Provider运行在隔离的Provider环境中。经过审查的Node和native executable Provider也可以接入，而不需要开放任意shell执行。基于源码的Node Provider还可以固定到某个精确GitHub commit、应用仓库内维护的兼容patch，并通过固定Provider setup路径构建；真正运行时仍然受普通manifest与Capability Policy边界约束。

## Provider管理

基于manifest的Provider可以通过内置Runtime Capability检查和管理：

~~~text
runtime.provider_status
runtime.provider_setup
runtime.provider_rescan
runtime.provider_reload
runtime.provider_enable
runtime.provider_disable
~~~

Provider setup只会通过仓库自带entrypoint安装经过审查并固定版本的依赖。Runtime变更不会绕过manifest校验、tool allowlist、confirmation policy、transaction policy或execution boundary。

会修改Provider状态的操作需要显式**INVOKE**确认。

## 持久Transaction与确认机制

高风险多步骤工作可以使用持久Transaction Capability：

~~~text
core.transaction_create
core.transaction_get
core.transaction_checkpoint
core.transaction_finalize
core.transaction_invoke
~~~

Transaction会持久保存plan state、乐观revision、verification checkpoint、rollback状态以及interrupted-step信息。

标记为`requires_transaction`的Capability不能绕过Transaction直接调用；标记为`requires_confirmation`的Capability还需要显式**INVOKE**授权。

## Event、Observer与Gate平面

PLA记录有界执行事件，例如：

~~~text
capability.gate_denied
capability.before_invoke
capability.succeeded
capability.failed
~~~

默认情况下，Event只保存有界metadata与hash，不直接保存完整Capability参数或原始结果。

Observer Hook可以对已经持久化的事件作出反应，但不会改变被选Capability的执行结果。Gate Hook在真正执行前运行，并采用deny-overrides策略决定ALLOW/DENY；Gate自身失败时fail closed。

只读检查入口包括：

~~~text
core.event_query
core.hook_status
core.hook_invocation_query
core.gate_status
core.gate_decision_query
~~~

外部Observer插件可以通过经过审查的manifest和隔离runtime接入。第三方代码不会因为注册Observer而获得静默扩大PLA执行边界的权限。

## Runtime生命周期与独立Execution Plane

PLA把HTTP Control Plane与默认generic one-shot Execution Plane分离。普通`run_process`默认由经过认证的**独立Execution Runner**执行；persistent process session和structured PowerShell继续沿用各自专用路径。

每个one-shot都有精确的`execution_request_id`。因此HTTP重启后，新Control Plane可以用同一个request ID重新连接Runner保留的结果，而不是把命令重新执行一遍。

生产Runner在启动child前会独立检查自己的进程身份、协议版本、workspace/root policy、program allowlist、环境变量override和semantic execution policy。Task取消也按精确request ID转发，Runner只能终止该request自己拥有的child tree；PLA没有开放任意PID kill接口。

PLA还保留独立Runtime Lifecycle Broker，用于受控HTTP重启：

~~~text
runtime.lifecycle_status
runtime.restart_http
runtime.restart_status
runtime.execution_runner_status
runtime.execution_runner_result
~~~

`runtime.restart_http`需要显式**INVOKE**。Broker会先验证目标PLA HTTP进程身份，再执行重启；Secure MCP Tunnel和生产Execution Runner都与HTTP进程分离。正常`start_all.ps1`启动会ensure Runner，`stop_all.ps1`会请求Runner进行graceful shutdown。

连接中断本身不会被视为“操作成功”的证据；PLA会显式检查restart status、Runner identity和保留的execution state。

## Interactive Elevation

PLA正常以非管理员权限运行。需要UAC的操作会交给登录Windows会话中的Interactive Elevation Broker。

Broker不会提供任意`runas`。它只接受经过审查的固定request shape，例如边界严格的软件卸载或WinGet安装操作。Windows UAC仍然是最终本机用户授权边界。

## Runtime Workspace Registry

PLA把产品源码与客户workspace授权分开。

内置root：

- **pla**：PLA源码与开发root
- **workspace**：仓库内默认Runtime workspace

其他本机customer root保存在Git忽略文件：

~~~text
config/workspaces.local.yaml
~~~

可以通过以下Capability查看和管理：

~~~text
core.workspace_roots_get
core.workspace_root_upsert
core.workspace_root_remove
~~~

Workspace修改需要显式**INVOKE**，并要求乐观config-SHA匹配。Customer root不能与PLA源码树重叠。

## 当前经过审查的Provider

当前生产Provider集合包括：

- Browser自动化
- Windows Computer Use
- Markdown / 文档转换
- PDF处理
- WinGet软件包发现与经过审查的安装
- Windows系统观察与边界严格的应用管理
- 软件迁移工作流
- 统一Office（`office`）：整合WPS文档、表格、演示文稿编辑，以及artifact-tool可编辑叠加、OpenXML精细合并、PowerPoint COM验证与PyMuPDF图片提取
- Skill Library：提供可复用`SKILL.md`经验，支持cache-first搜索/读取以及Git-backed refresh

统一的`office` Provider在底层组合WPS Node引擎和Python增强引擎；WPS源码固定到经过审查的upstream commit。PLA会在build前应用自己维护的Windows COM兼容patch，再把upstream MCP tools接入同一个Capability Registry。常见表格读取被分类为`read`；普通写入、格式化和保存为`write_local`；删除工作表/行/列等破坏性操作以及raw method execution仍然需要confirmation。WPS仍是日常文档、表格和演示编辑的主要Office自动化路径；旧的独立DOCX Provider源码保留，但不再自动启动。Windows环境要求WPS Office与Node.js 18+。

### Office补强

统一`office`中的增强引擎用于普通Office编辑不足以完成的精细PPT任务，提供四种互补技术：

~~~text
structured artifact-tool overlay
        ↓
zipfile + lxml OOXML merge
        ↓
Microsoft PowerPoint COM render / inspect
        ↓
PyMuPDF PDF image extraction / region rendering
~~~

artifact-tool adapter只接受结构化shape、text、image和connector，不执行调用方提交的任意JavaScript。它会在调用时发现本机Codex primary-runtime安装的`@oai/artifact-tool`包，并解析该package声明的export entry。因此该包属于可选本机runtime dependency，而不是vendored到PLA仓库中的依赖。

OOXML merge只复制overlay元素实际引用的relationship，保留目标PPTX原有package/master/layout结构，并重新映射relationship ID与shape ID，同时为引用的media分配新的package名称。PowerPoint COM用于真实Microsoft PowerPoint渲染以及文本几何检查，包括可能的overflow。PyMuPDF负责提取PDF内嵌图片和页面/区域渲染，因此即使是vector chart也可以恢复为PNG。

日常Office工作优先使用WPS；需要外科式PPTX修改、可编辑技术框图、保格式merge、真实PowerPoint QA或PDF图像提取时，使用Office补强。

### CHAGENT.md动态路由

在**PLA Desktop → 组件管理 → 路由规则 · CHAGENT.md**展开面板，可直接查看当前规则、编辑保存或填入默认内容。保存会先校验规则格式并检查文件是否被其他程序修改；结果写入用户本地配置目录。长工具名在桌宠中可悬停查看完整名称，桌宠默认展示最近4条调用。

`capability_search`返回逻辑组件摘要和相关启用Skill元数据，在匹配时附加`routing_advice`，结合最新的`CHAGENT.md`规则和实时Provider状态推荐组件。必要时按推荐Provider ID搜索，再展开适合的组件；专用能力不适用时才使用通用Python/进程能力。

仓库根目录`CHAGENT.md`为默认规则；桌面安装版用户可在`%LOCALAPPDATA%\io.pla.desktop\config\CHAGENT.md`放置自己的覆盖文件。更改其中的`pla-routing`代码块后，**下次调用`capability_search`立即生效**，无需重启PLA、重新安装或在ChatGPT端刷新MCP连接。规则匹配按数组顺序，配置错误会返回`config_error`而不会悄悄复用旧值。路由信息仅为建议，不能改变授权和安全策略；ChatGPT是否主动查询以及是否每段对话首次调用自动读取，不能由PLA服务端保证。

Skill Library Provider刻意保持轻量。Skill属于建议型可复用经验，用于减少重复错误、保留稳定工作流和提醒容易忘记的约定；它不会覆盖当前用户指令、当前任务事实或ChatGPT的判断。

实际加载的Provider集合可通过`runtime.provider_status`查看。v2.0.0发布点当前有**10个active external Providers**；WPS暴露250个Capability，Skill Library暴露4个。

## 软件迁移

PLA包含经过审查的软件迁移流程，核心是“验证迁移”而不是盲目卸载/重装：

~~~text
assess
-> prepare snapshot
-> verify backup / preconditions
-> transaction-gated uninstall
-> Interactive Elevation Broker + UAC
-> transaction-gated install to target
-> verify registered install location
-> verify user data
-> commit or rollback
~~~

迁移层刻意比通用package manager或任意shell访问更窄。

## 受控Git写入

Git mutation依赖显式仓库状态与文件身份检查。

`git_stage`要求expected HEAD和每个目标文件的SHA-256；`git_commit`只提交精确的已stage path集合。面向release的tag和push同样要求精确branch/HEAD匹配与显式确认；force push不可用。

Generic process execution不能借机绕过PLA源码仓库的Git边界。如果ChatGPT尝试通过`run_process`并指定`root="pla"`执行Git，PLA会返回结构化`specialized_capability_required`决策，并列出应优先考虑的受治理Git工具/Capability。PLA不会自动替换并执行建议动作。

这样ChatGPT可以处理真实Git仓库，但Git不会退化为无限制shell逃逸口。

## Capability Steering

PLA为那些“generic execution与某个受治理专业Capability重叠”的场景维护确定性routing rule。Steering rule不会自动调用建议的替代Capability，只返回结构化decision，包括匹配domain、routing mode、attempted route和按顺序排列的Capability建议；下一步仍由ChatGPT决定。

当前enforced route包括：PLA源码Git通过`run_process`时必须转向受治理Git面；Windows service状态修改通过`run_powershell`时必须转向专用Capability。只读动态Capability`core.capability_route`也可以在执行前评估一个`capability_invoke`。Enforced overlap返回`specialized_required`；advisory overlap返回`specialized_preferred`；无关route返回`generic_allowed`。

第一条advisory rule处理“通过Computer Provider显式指向浏览器”的场景。如果`computer.inspect/click/type/press/wait/search/screenshot`等Capability的`app`参数明确指向Edge、Chrome、Chromium或Firefox，PLA会优先建议对应`browser.*` Capability，同时保留Computer Use作为fallback。PLA不会仅凭一个opaque HWND推断浏览器身份。

Routing仍然复用既有`capability_invoke`入口，因此Steering可以扩展而不需要再增加顶层MCP工具。只读`Get-Service`、GitHub CLI `gh`以及customer-workspace Git不会被这些enforced rule无条件重定向。

外部Provider还可以在manifest中声明routing metadata。Capability descriptor带有`routing_authority`以及`preferred_over`、`fallback_for`或`supersedes`关系，并可附带argument condition。外部manifest只允许`recommendation`或`preferred` authority；`enforced`只保留给PLA内建policy。Routing每次查询都读取当前Live Capability Registry，因此Provider add/change/enable/disable/remove经过正常hot-rescan后即可影响routing，无需重启routing层。

只读动态Capability`core.routing_audit`会检查完整Capability Registry和维护中的Routing Catalog。它验证catalog rule仍然引用真实Capability，然后基于action alias、risk compatibility、shared tags和显式provider relationship给出保守的cross-provider overlap候选。候选只是review hint；audit不会创建、修改或执行routing rule。

Audit候选分为三种review状态：`covered`表示已有active routing rule处理该overlap；`reviewed_parallel`表示已经人工审查并决定保留两套不同职责的Capability；只有`uncovered`仍需要routing review。宽泛的search类action默认会被忽略，除非Provider显式声明关系，从而避免把无关UI、process和package search误判为重复能力。

## 启动与停止

启动PLA和所需本地服务：

~~~powershell
.\start_all.ps1
~~~

停止：

~~~powershell
.\stop_all.ps1
~~~

源码修改后只重启PLA HTTP Runtime：

~~~powershell
.\restart_pla.ps1
~~~

## 验证

运行完整回归测试：

~~~powershell
python -m pytest -q
~~~

Runtime state、Provider环境、credential、本地Tunnel配置、log、IDE state和customer workspace输出都不会进入Git。

源码目录约束与各模块职责见`docs/source_layout.md`。仓库根目录不再放Python实现文件，低层Runtime启停脚本统一位于`scripts/`；`tests/test_source_layout.py`负责防止目录结构回退。

v2.0.0 Runtime/Execution Plane主线的最终全仓基线为：

~~~text
762 passed
~~~

## 设计原则

1. **ChatGPT始终是Agent Brain。** PLA不会再增加一套竞争性的自主规划器。
2. **ChatGPT始终是UI。** PLA专注本地执行与安全，不再另造聊天界面。
3. **Capability必须经过审查并保持有界。** 任意shell执行不是默认集成方式。PowerShell继续采用固定cmdlet/parameter allowlist；诊断输出被投影成有界结构化数据；Task取消只能终止Runtime自己拥有的process tree。
4. **本地状态留在本地。** Credential、customer workspace root和deployment配置都不是产品源码。
5. **高风险动作必须显式。** Confirmation、Transaction、UAC和Git precondition继续作为相互独立的安全层。
6. **Provider可以扩展，但不能把安全边界拍平。** 新MCP Capability仍然必须经过同一套Runtime Policy。
7. **顶层工具面保持小而稳定。** 高频恢复路径直接可见；专业能力、治理能力和Provider专属操作通过Capability Registry按需发现。
8. **Control Plane与Execution Plane分离。** 默认generic one-shot由独立Runner执行；HTTP重启不应重放已提交命令。Persistent Session继续保留专用Runtime，直到真实需求证明需要迁移。
9. **不伪装成OS sandbox。** 当前filesystem boundary仍属于PLA wrapper policy；`sandbox_mode=none`会明确记录。真正OS级sandbox以后由独立需求驱动，不通过文档措辞夸大现有边界。
