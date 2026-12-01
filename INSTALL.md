# IELTS Speaking Practice for Windows

从 [GitHub Releases](https://github.com/Fuzzy-and-Fluffy/ielts-speaking-practice/releases) 下载 Windows x64 的 MSI 安装包。从开始菜单或桌面打开 **IELTS Speaking Practice**，练习界面会在独立窗口中打开。安装包自带 Python，窗口使用电脑上的 Microsoft Edge WebView2 Runtime。缺少 WebView2 时，应用会提示打开微软官网下载。

打开后即可离线选题、模考、录音和回听。录音保存在本机，可在设置中选择文件夹。在线语音和 AI 估分使用你自己的 OpenAI API 账户。保存练习后关闭应用窗口即可退出。

## Install and upgrade

Download the Windows x64 MSI from [Releases](https://github.com/Fuzzy-and-Fluffy/ielts-speaking-practice/releases). Save any practice in progress, close the old launcher and run the installer. Choose **IELTS Speaking Practice** in Start or on the desktop. The native window uses the [Microsoft Edge WebView2 Evergreen Runtime](https://developer.microsoft.com/microsoft-edge/webview2/). If it is missing, install the x64 Evergreen Runtime from Microsoft, then reopen the app.

Version 0.2.0 introduces the desktop window and updates the installer notice. Install this update manually so you can review the revised notice. Your previously saved recordings, question bank and practice history stay in their existing locations. Browser-only settings from older releases stay in that browser.

The installed app checks this project's public GitHub Releases in the background. An update with the same installation terms can be applied automatically when the app is next opened. If the terms change, run the official installer. The launcher verifies the release version and the SHA-256 digest supplied by GitHub. Preview releases accept published numeric preview and stable versions. The Windows preview installers are unsigned. You can practise while offline.

To uninstall, close the app after saving your practice, then remove **IELTS Speaking Practice** in **Settings → Apps → Installed apps**. Your practice data stays in your Windows profile or the folder you selected.

## Build the MSI

On Windows x64, use Python 3.11 or later and the .NET Framework 4.x C# compiler. From the repository root run

```powershell
python desktop/build_installer.py --cache ../cache --output ../dist
```

The build downloads checksum-pinned CPython, WebView2 SDK and WiX packages. The MSI contains the app, Python, the WebView2 SDK loader and two managed libraries. Windows supplies the separate Evergreen Runtime. See the [third-party notices](THIRD_PARTY_NOTICES.md), [GPLv3 license](LICENSE) and [WebView2 linking permission](licenses/WebView2-Linking-Permission.md).

The interactive installer displays the [Windows runtime conditions](licenses/Python-Windows-Binary-Conditions.txt) for Microsoft's distributable code in CPython. Administrators who have reviewed and accepted those conditions can set `ACCEPTWINDOWSTERMS=1` for unattended installation.
