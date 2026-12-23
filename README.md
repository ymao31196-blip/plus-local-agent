# PLA · Personal Local Agent

**Your PC can be at home. You don't have to be.**

Tell ChatGPT what you'd like to do. PLA gives it tools to work with files and programs on your Windows PC. You choose the permissions; ChatGPT handles the task and PLA runs the local tools.

[Get PLA Desktop / Releases](https://github.com/ymao31196-blip/plus-local-agent/releases) · [简体中文](README.zh-CN.md) · [Source installation](#source-installation-advanced)

Previous public Desktop release (1.4.0): [Desktop v1.4.0](https://github.com/ymao31196-blip/plus-local-agent/releases/tag/desktop-v1.4.0) · [Windows x64 installer](https://github.com/ymao31196-blip/plus-local-agent/releases/download/desktop-v1.4.0/PLA.Desktop_1.4.0_x64-setup.exe) · [checksums](https://github.com/ymao31196-blip/plus-local-agent/releases/download/desktop-v1.4.0/SHA256SUMS.txt).

## What would you like help with today?

- "Take a look at this folder and help me organize my research files." Grant read access first, consider the proposed changes, then choose what can be edited.
- "Combine these spreadsheets into an editable report." Install and enable the optional Office component for documents, spreadsheets and presentations.
- "Find out why my Python project fails." Let ChatGPT read the source, run tests and bring back the errors and results. You choose how shell requests are authorized.

Away from your desk? As long as PLA and Tunnel are running on your Windows PC, use the authorized ChatGPT connection on your phone or another device to keep working.

## What's new in Desktop 2.0?

- One start action, with separate local Runtime and remote Tunnel status. The desktop shows when startup is slow, a connection is pending or an outcome is unconfirmed. Checking ChatGPT connectivity still requires a tool call.
- Look up the schemas of common tools directly. Discover specialist tools by component, and install, enable and update components and manage Skills from the desktop.
- Controlled tasks submitted to the independent runner retain their request state. If the HTTP Runtime restarts, it can reattach to an existing request instead of running the command again.
- Workspace read, write and execution permissions, shell authorization, activity and diagnostics are available in the desktop app.

This is the Desktop 2.0.0 release source. Its intended tag is `desktop-v2.0.0`. See [Releases](https://github.com/ymao31196-blip/plus-local-agent/releases) and the [2.0 release notes](docs/desktop-v2.0.0-release-notes.md) for the published installer, actual signatures, checksums and acceptance scope. A source version number alone does not certify an installation, upgrade or remote connection.

## Get started

The desktop targets Windows 10/11 x64; actual compatibility and acceptance scope are documented in the release notes. The installer bundles the Runtime, a basic Python environment and Secure MCP Tunnel client. For ordinary desktop use, you can skip installing Git, Python, Node.js, Rust and a separate Tunnel client.

This delivery covers the desktop and its source. A browser extension package is outside this release's scope, and basic file and program tools work without one.

### Install

Open [Releases](https://github.com/ymao31196-blip/plus-local-agent/releases), select a published desktop version, and download its Windows x64 setup EXE and `SHA256SUMS.txt` from Assets. The source archives are for source deployment. Compare the downloaded installer's SHA-256 with the release checksum in PowerShell:

```powershell
Get-FileHash -Algorithm SHA256 -LiteralPath (Read-Host 'Full installer path')
```

Double-click the installer. It normally runs without administrator permission; Microsoft WebView2 setup may need Internet access.

### Enter two connection details

Open [OpenAI Tunnel management](https://platform.openai.com/settings/organization/tunnels), select the intended organization/project, and create or select a Tunnel for this PC. Copy its ID, then create a dedicated runtime key with Tunnel access in [API Keys](https://platform.openai.com/api-keys).

Enter the Tunnel ID and runtime API key in PLA Desktop's First Setup page and save. Windows DPAPI protects the key in your account's separate data directory.

Tunnel management requires `Tunnels Read + Manage`; running the client requires `Tunnels Read + Use`. Ask your organization administrator if permissions are missing. Never use an organization admin key or expose credentials. [Official connection guide](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels)

### Try one folder

Add a small workspace folder and grant Read first. Enable Write or Controlled execution when the work calls for it. Stop the services before changing permissions; then return to Overview, start PLA and check Runtime and Tunnel.

Authorize the Tunnel connection in ChatGPT's available MCP/connector settings (menus and availability depend on the account), then ask:

> Use PLA to list the files in my authorized demo folder.

Getting a file list verifies the ChatGPT → Tunnel → PLA path. Local Runtime status alone cannot verify remote authorization.

For browser automation, Office or reusable Skills, open component management. Review each installation plan, then install, enable and verify each component. The desktop bundles a reviewed Skill Library Wheel; personal Skill sources still require authorization. [Components quickstart](docs/component_management_quickstart.md) · [Skill Library](docs/skill_library_provider.md)

## Know what you're authorizing

**Workspace access.** Give PLA the folders the task needs. Avoid entire drives and folders containing credentials. Workspace roots, program allowlists and confirmation rules govern PLA tools. Ordinary local programs and Host Shell run with the current non-elevated Windows user's privileges and may reach beyond those folders. Tool results return to ChatGPT.

**Shell authorization.** Start with Reviewed Shell: each request needs local review unless a separate exact authorization rule applies. Trusted authorization is time-limited; Unrestricted persists until changed locally. The shell's initial directory is not a filesystem sandbox. A separate experimental Windows AppContainer path, disabled by default, uses restricted private project snapshots and explicit delivery. It does not cover ordinary Host Shell or guarantee compatibility with every toolchain.

**Installation and updates.** Follow the release's signature disclosure and checksums. Tauri updater signatures and Windows Authenticode publisher signatures serve different purposes; Windows may show an unknown-publisher warning without Authenticode. Keep system-wide protection enabled. Back up configuration and finish important tasks before upgrading or uninstalling; automatic rollback is not promised.

**Connection problems.** If Runtime isn't ready, check diagnostics and port conflicts. If Tunnel fails, check organization permissions, credentials and network/proxy settings. Desktop and source installations have separate data directories; avoid starting both on the same port. Use Exit in the system tray to stop the desktop completely. Review third-party providers and Skills before enabling them.

[Architecture and security boundaries](docs/desktop-v1-architecture.md) · [Shell authorization and lifecycle](docs/pla_unified_shell_execution_20261206.md) · [Project sandbox](docs/pla_project_sandbox_20261130.md) · [Artifact security](docs/artifact_security.md)

## Source installation (advanced)

If you want to deploy or study the source, check out the desired release tag from the [plus-local-agent repository](https://github.com/ymao31196-blip/plus-local-agent). Prepare Git for Windows, Python 3.11, Node.js/npm and any component dependencies, then follow the [source installation guide](docs/customer_installation.md) and run `install.ps1`. Use `install.ps1 -ValidateOnly` to check prerequisites first.

Source installs need the [official Tunnel client](https://github.com/openai/tunnel-client/releases) and dedicated local credentials. Without external prerequisites, the installer may report PARTIAL. Keep `config/tunnel.local.yaml`, local permissions, credentials and runtime state on your PC; never commit secrets.

[System design](docs/architecture.md) · [Discovery](docs/discovery_manifest_schema_v1.md) · [Provider lifecycle](docs/provider_lifecycle.md) · [Office enhancement](docs/office_enhancement.md) · [Web Invocation API](docs/web_invocation_interface.md) (off by default) · [Source layout](docs/source_layout.md) · [Release history](https://github.com/ymao31196-blip/plus-local-agent/releases)

## License

PLA-owned source is licensed under [Apache-2.0](LICENSE). Third-party components and dependencies retain their licenses. See [third-party notices and sources](docs/desktop-v1-third-party-notices.md).
