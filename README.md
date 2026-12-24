# PLA · Personal Local Agent

**A local toolbox for ChatGPT that unfolds with the task.**

PLA organizes the Windows files, programs and specialist components you authorize into a local tool system that ChatGPT can discover as the task unfolds. It can also look up enabled Skills independently for guidance on how to work. The toolbox can keep growing while each task looks up the capabilities it needs: common operations directly, specialist tools on demand. Plan the work in the ChatGPT you already use, and run it on your own PC.

[Download PLA Desktop 2.0.0 (Windows x64)](https://github.com/ymao31196-blip/plus-local-agent/releases/download/desktop-v2.0.0/PLA.Desktop_2.0.0_x64-setup.exe) · [Release notes and checksums](https://github.com/ymao31196-blip/plus-local-agent/releases/tag/desktop-v2.0.0) · [简体中文](README.zh-CN.md) · [Source installation](#source-installation-advanced)

## One request, tools discovered along the way

> Combine the spreadsheets in this folder into an editable report.

ChatGPT can look up the common directory and file-reading schemas first. When it needs spreadsheet or document operations, it can discover the Office component, expand the relevant tools and read their exact input definitions. If you have a preferred report-writing workflow, ChatGPT can search for an enabled Skill and use its guidance to plan the work.

The example illustrates the intended call flow; this particular end-to-end task still needs independent testing. Office must be installed and enabled, and the Skill must come from an authorized, enabled source.

```mermaid
flowchart TD
    A["You: combine spreadsheets into an editable report"] --> B["ChatGPT: understand and plan the task"]
    B --> C["Common tools: look up live schemas"]
    B --> D["Specialist tools: search by component"]
    D --> E["Expand relevant tools · read exact schemas"]
    B -.-> S["Independent Skill search · read guidance"]
    S -.-> B
    C --> F["ChatGPT selects a call"]
    E --> F
    F --> G["PLA invocation: availability, input, permissions and approval"]
    G --> H["Execute on Windows · return checkable results"]
```

Discovery provides information and recommendations. A Skill feeds working guidance back into ChatGPT's plan. File edits, Office operations and commands each go through invocation checks; you grant permissions, and a Skill cannot grant them on its own.

## What would you like help with today?

- Research scattered across several folders? Let ChatGPT read files and suggest how to organize them before you decide what can be changed.
- Spreadsheets and slides to work through? Enable Office and related components to produce editable documents, spreadsheets and presentations you can keep using.
- Python project failing? Start with source files and test output. You choose how program and shell execution is authorized.

Away from your desk? Keep PLA and Tunnel running on your Windows PC, then use your authorized ChatGPT connection from a supported phone or another device. Stay in the ChatGPT conversation you already use.

## What happens as the toolbox grows?

**Discover by task.** Use `basic_tool_schemas` for current common-tool schemas. For specialist work, `capability_search` finds logical components, `component_expand` reveals their relevant tools, and exact tool descriptions supply the input schemas. Skills are retrieved alongside but separately from executable capabilities. Discovery reflects live enabled state, component metadata and locally editable routing guidance; ChatGPT still decides which tool to call.

**Give the work to the appropriate tool.** PLA offers dedicated file, Git, Office and browser capabilities, alongside controlled programs and Shell. Dedicated capabilities check their inputs and applicable permissions; when a command is necessary, you choose how it is reviewed locally. The independent runner retains controlled request state, so the HTTP Runtime can reattach to an existing request after a restart and avoid replay when an outcome is uncertain.

**See what is running.** Start once, with separate Runtime and remote Tunnel status. Installation, enabling and updates are distinct component actions, and Skills have their own management view. Workspace access, execution permissions, Shell authorization, activity and diagnostics are visible in PLA Desktop. ChatGPT's remote authorization and actual tool calls still need independent verification.

[Tool discovery design](docs/discovery_manifest_schema_v1.md) · [Routing guidance and examples](CHAGENT.md) · [Provider lifecycle](docs/provider_lifecycle.md)

### Evidence behind the discovery design

On November 26, 2026, the project replayed 100 curated relevance-labelled queries against a synthetic registry reconstructed from 476 captured capability metadata records. Compared with the earlier alias-matching baseline, the Manifest + BM25 approach increased Recall@3 from 81.6% to 96.5% and Recall@5 from 81.6% to 100%.

The benchmark covers historical offline retrieval performance on these project-curated labels; business tools were not executed. Desktop 2.0 end-to-end task outcomes, tool selection success, token usage and quota savings require separate evaluation. [Full offline replay report](docs/discovery_bm25_report_20261126.md)

Desktop 2.0.0 is now publicly released. Release verification covered 235 passing source and gate tests, eight UI suites, all 33 frozen MCP checks, installer unpacking and Tauri updater signature verification. Real-account first installation, upgrade, rollback and ChatGPT/Tunnel end-to-end were not tested in this release. [Published release and acceptance scope](https://github.com/ymao31196-blip/plus-local-agent/releases/tag/desktop-v2.0.0) · [Source release notes](docs/desktop-v2.0.0-release-notes.md)

## Get started

The desktop targets Windows 10/11 x64; actual compatibility and acceptance scope are documented in the release notes. The installer bundles the Runtime, a basic Python environment and Secure MCP Tunnel client. For ordinary desktop use, install the bundled desktop directly; Git, Python, Node.js, Rust and a separate Tunnel client can be prepared later if you choose the advanced source installation.

This release covers the desktop and its source; the browser extension remains available through earlier releases. Basic file and program tools are provided directly by the desktop.

### Install

Download the Windows x64 setup EXE and `SHA256SUMS.txt` from [Desktop 2.0.0](https://github.com/ymao31196-blip/plus-local-agent/releases/tag/desktop-v2.0.0). The source archives are for source deployment. Compare the downloaded installer's SHA-256 with the release checksum in PowerShell:

```powershell
Get-FileHash -Algorithm SHA256 -LiteralPath (Read-Host 'Full installer path')
```

Double-click the installer. A standard Windows user account is normally sufficient; Microsoft WebView2 setup may need Internet access.

### Enter two connection details

Open [OpenAI Tunnel management](https://platform.openai.com/settings/organization/tunnels), select the intended organization/project, and create or select a Tunnel for this PC. Copy its ID, then create a dedicated runtime key with Tunnel access in [API Keys](https://platform.openai.com/api-keys).

Enter the Tunnel ID and runtime API key in PLA Desktop's First Setup page and save. Windows DPAPI protects the key in your account's separate data directory.

Tunnel management requires `Tunnels Read + Manage`; running the client requires `Tunnels Read + Use`. Ask your organization administrator for any additional permissions. Use a dedicated runtime key and keep it on your PC. Never expose the key or use an organization admin key. [Official connection guide](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels)

### Try one folder

Add a small workspace folder and grant Read first. Enable Write or Controlled execution when the work calls for it. Stop the services before changing permissions; then return to Overview, start PLA and check Runtime and Tunnel.

Authorize the Tunnel connection in ChatGPT's available MCP/connector settings (menus and availability depend on the account), then ask:

> Use PLA to list the files in my authorized demo folder.

Getting a file list verifies the ChatGPT → Tunnel → PLA path. Runtime status describes local readiness; remote authorization needs the actual tool call.

For browser automation, Office or reusable Skills, open component management. Review each installation plan, then install, enable and verify each component. The desktop bundles a reviewed Skill Library Wheel; personal Skill sources still require authorization. [Components quickstart](docs/component_management_quickstart.md) · [Skill Library](docs/skill_library_provider.md)

## Know what you're authorizing

**Workspace access.** Give PLA only the folders the task needs. Keep entire drives and folders containing credentials outside your authorized roots. Workspace roots, program allowlists and confirmation rules govern PLA tools. Ordinary local programs and Host Shell run with the current non-elevated Windows user's privileges and may reach beyond those folders. Tool results return to ChatGPT.

**Shell authorization.** Start with Reviewed Shell: each request needs local review unless a separate exact authorization rule applies. Trusted authorization is time-limited; Unrestricted persists until changed locally. The shell's initial directory is not a filesystem sandbox. A separate experimental Windows AppContainer path, disabled by default, uses restricted private project snapshots and explicit delivery. Ordinary Host Shell is outside this experimental boundary; toolchain compatibility needs individual verification.

**Installation and updates.** Follow the release's signature disclosure and checksums. Tauri updater signatures and Windows Authenticode publisher signatures serve different purposes; Windows may show an unknown-publisher warning for an installer lacking Authenticode. Keep system-wide protection enabled. Back up configuration and finish important tasks before upgrading or uninstalling; automatic rollback is not promised.

**Connection problems.** For Runtime readiness problems, check diagnostics and port conflicts. If Tunnel fails, check organization permissions, credentials and network/proxy settings. Desktop and source installations have separate data directories; assign each instance its own port when running both. Use Exit in the system tray to stop the desktop completely. Review third-party providers and Skills before enabling them.

[Architecture and security boundaries](docs/desktop-v1-architecture.md) · [Shell authorization and lifecycle](docs/pla_unified_shell_execution_20261206.md) · [Project sandbox](docs/pla_project_sandbox_20261130.md) · [Artifact security](docs/artifact_security.md)

## Source installation (advanced)

If you want to deploy or study the source, check out the desired release tag from the [plus-local-agent repository](https://github.com/ymao31196-blip/plus-local-agent). Prepare Git for Windows, Python 3.11, Node.js/npm and any component dependencies, then follow the [source installation guide](docs/customer_installation.md) and run `install.ps1`. Use `install.ps1 -ValidateOnly` to check prerequisites first.

Source installs need the [official Tunnel client](https://github.com/openai/tunnel-client/releases) and dedicated local credentials. Missing external prerequisites may leave the installer in PARTIAL status. Keep `config/tunnel.local.yaml`, local permissions, credentials and runtime state on your PC; never commit secrets.

[System design](docs/architecture.md) · [Discovery](docs/discovery_manifest_schema_v1.md) · [Provider lifecycle](docs/provider_lifecycle.md) · [Office enhancement](docs/office_enhancement.md) · [Web Invocation API](docs/web_invocation_interface.md) (off by default) · [Source layout](docs/source_layout.md) · [Release history](https://github.com/ymao31196-blip/plus-local-agent/releases)

Previous Desktop 1.4.0: [Release](https://github.com/ymao31196-blip/plus-local-agent/releases/tag/desktop-v1.4.0) · [installer](https://github.com/ymao31196-blip/plus-local-agent/releases/download/desktop-v1.4.0/PLA.Desktop_1.4.0_x64-setup.exe) · [checksums](https://github.com/ymao31196-blip/plus-local-agent/releases/download/desktop-v1.4.0/SHA256SUMS.txt).

## License

PLA-owned source is licensed under [Apache-2.0](LICENSE). Third-party components and dependencies retain their licenses. See [third-party notices and sources](docs/desktop-v1-third-party-notices.md).
