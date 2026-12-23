# PLA Desktop 2.0.0 — Windows x64 release source

## Scope

Desktop and corresponding source only. Previously published R5 extension source and its MIT license are preserved unchanged; no new browser extension installer, release or asset is included. The reviewed desktop payload excludes the extension and Native Host. Runtime/MCP remains 2.0.1.

## Changes

Clearer startup and connection status, recovery without retrying uncertain operations, component and Skill management, permissions and signed-update interlocks. Windows file-handle identity checks from public 1.4 are retained. Disable optional Node compile cache only inside each disposable sandbox job: long-path AppContainer npm initialization repeatedly timed out, and the same contained setup passed two independent diagnostics with the cache disabled. No host setting, permission or timeout was changed.

## Evidence and availability

Intended tag: desktop-v2.0.0. Intended assets: PLA.Desktop_2.0.0_x64-setup.exe and SHA256SUMS.txt. See the [Releases page](https://github.com/ymao31196-blip/plus-local-agent/releases) for actual availability, signature, checkout identity and release evidence. Names in this document do not prove that an asset or tag is already published.

Internal isolated source gate before publication-source preparation: 196 passed, 4 skipped. Final frozen MCP, resource inventory, NSIS, installer digest and Tauri signature results belong to the actual released artifact's verification report and manifest. Tauri updater signing is distinct from Windows Authenticode; absent Authenticode may trigger an unknown-publisher warning.

Not independently verified: clean installation on a real Windows account, in-place upgrade and rollback preserving existing settings, real-account ChatGPT/Tunnel roundtrip, and production network/proxy behavior. Finish tasks and back up configuration before upgrading. Automatic rollback is not promised. Ordinary Host Shell is not a filesystem sandbox; experimental AppContainer execution is disabled by default.

## 中文说明

Desktop 2.0.0 面向 Windows x64，本次仅发布桌面与对应源码；保留旧扩展源码和许可，不发布新的浏览器扩展资产。Runtime/MCP 独立保持 2.0.1。改进启动恢复、组件和 Skill 管理、权限及状态反馈；只在沙箱 Node 作业内部关闭编译缓存，解决长路径 npm 初始化挂起，未改变宿主设置或安全边界。

内部隔离源码验证为 196 通过、4 跳过。最终安装包、签名、校验和验收以真实 Release 报告为准。Tauri 更新签名不等于 Windows Authenticode 发布者签名。真实账户首次安装、原地升级、回滚、实际 ChatGPT/Tunnel 授权和生产网络代理未独立验证。升级前备份配置，不承诺自动回滚。
