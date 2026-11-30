# IELTS Speaking Practice for Windows

从 [GitHub Releases](https://github.com/Fuzzy-and-Fluffy/ielts-speaking-practice/releases) 下载 Windows x64 的 `.msi` 文件，双击安装。安装包自带运行环境。安装后，从开始菜单打开 **IELTS Speaking Practice**，工作台会在默认浏览器中打开。

打开后即可用内置题目离线选题、计时、录音和回听。点「导入当季题库」可以从 GitHub 添加 Speaking Studio，当次导入需要联网。在线语音和 AI 估分使用你自己的 OpenAI API 账户。练习时保留启动窗口；录音保存完成后，关闭启动窗口即可退出。再次从开始菜单打开会返回正在运行的工作台。

## Install and open

Download the Windows x64 MSI from [Releases](https://github.com/Fuzzy-and-Fluffy/ielts-speaking-practice/releases) and open it. Select **IELTS Speaking Practice** in Start. The installer includes Python and the app runs in your default browser. If your browser does not open automatically, copy the local address from the launch window.

Start with the built-in offline exercises, or select **Import seasonal bank** to download Speaking Studio’s pinned bank for personal study. Keep the launch window open during practice. Finish saving recordings before closing it. Closing this window stops the service. Opening the shortcut again while the service is running opens the same practice site.

Uninstall **IELTS Speaking Practice** from **Settings → Apps → Installed apps** after closing the launch window. Your question bank, recordings and preferences stay in your Windows user profile or the recording folder you selected.

## Build the MSI

Use Python 3.11 or later on Windows. From the repository root run:

```powershell
python desktop/build_installer.py --cache ../cache --output ../dist
```

The build downloads checksum-pinned CPython and WiX packages. The [third-party notices](THIRD_PARTY_NOTICES.md) identify the authors and the terms for the bundled files.

The interactive installer displays the [Windows runtime conditions](licenses/Python-Windows-Binary-Conditions.txt) for Microsoft's distributable code in CPython. Administrators who have reviewed and accepted these terms may set `ACCEPTWINDOWSTERMS=1` for unattended installation. The application source is licensed under [GPLv3](LICENSE).
