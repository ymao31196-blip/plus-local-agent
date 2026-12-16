# PLA Browser Companion 2.1.56 Beta 1

[Download ZIP](https://github.com/ymao31196-blip/plus-local-agent/releases/tag/extension-v2.1.56-beta.1) · [PLA Desktop 1.4.0](https://github.com/ymao31196-blip/plus-local-agent/releases/tag/desktop-v1.4.0)

1. Install and start PLA Desktop 1.4.0 on Windows x64. Extract the Companion ZIP to a permanent folder. Verify SHA256SUMS.txt before installing.
2. Disable any previous Companion extension and close its panel. In PowerShell in the extracted folder run the following, adjusting the path to your installed Desktop.

```powershell
.\install.ps1 -RuntimeExe 'D:\PLA Desktop\resources\runtime\pla-runtime.exe'
```

3. In chrome://extensions or edge://extensions enable Developer mode and load unpacked from dist/extension. Refresh ChatGPT. The application uses loopback port 48765 and bridge protocol 16. Keep Desktop running.
4. To remove, disable and remove the extension and run .\uninstall.ps1 from the extracted folder.

The extension requires nativeMessaging, debugger, scripting, tabs, tabGroups, sidePanel, storage and alarms. It can access ChatGPT pages. Goal and Loop may send prompts automatically and pass conversation content to helper chats. Test on non-sensitive tasks. Goal continuation without CoS has not passed full live acceptance. Connector identity is pinned to PLA-test. This is a manual installation, independent of Desktop updates.

## 中文安装说明

先安装并启动桌面版，在固定目录解压扩展 ZIP。停用旧扩展并关闭侧栏，在解压目录运行上方命令，按实际安装位置修改 Runtime 路径。打开 Chrome 或 Edge 的扩展管理页，启用开发者模式，加载 dist/extension 文件夹，再刷新 ChatGPT。需要 Chromium 125 或更高版本。

扩展可读取聊天页面、使用调试权限并连接本机服务。启用 Goal 或 Loop 后可自动发送消息，并将对话内容传给辅助会话。建议先用非敏感任务测试。当前适配 PLA-test，完全退出 CoS 后的多轮自主运行尚未通过完整实测。本扩展单独更新。
