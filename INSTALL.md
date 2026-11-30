# IELTS Speaking Practice for Windows

从 [GitHub Releases](https://github.com/Fuzzy-and-Fluffy/ielts-speaking-practice/releases) 下载 Windows x64 的 `.msi` 文件，双击安装。安装包自带运行环境。安装后，从开始菜单打开 **IELTS Speaking Practice**，工作台会在默认浏览器中打开。

打开后即可用内置的完整当季题库离线选题、计时、录音和回听。逐题出处可在题库里查看。在线语音和 AI 估分使用你自己的 OpenAI API 账户。练习时保留启动窗口；录音保存完成后，关闭启动窗口即可退出。再次从开始菜单打开会返回正在运行的工作台。

## Install and open

Download the Windows x64 MSI from [Releases](https://github.com/Fuzzy-and-Fluffy/ielts-speaking-practice/releases) and open it. Select **IELTS Speaking Practice** in Start. The installer includes Python and the app runs in your default browser. If your browser does not open automatically, copy the local address from the launch window.

Open the library to start practising with the full seasonal bank offline. Each question links to its credited source where available. Keep the launch window open during practice. Finish saving recordings before closing it. Closing this window stops the service. Opening the shortcut again while the service is running opens the same practice site.

Uninstall **IELTS Speaking Practice** from **Settings → Apps → Installed apps** after closing the launch window. Your question bank, recordings and preferences stay in your Windows user profile or the recording folder you selected.

## Automatic updates

Version 0.1.2 needs one manual upgrade using the Windows installer. From 0.1.3, opening the installed app checks this project's public GitHub Releases in the background and stages a newer Windows x64 MSI. After you finish saving practice and close the launch window, opening the Start shortcut again can apply the staged update and reopen the app. An existing practice session stays on its current version. The update check uses public release metadata and sends no practice content.

The launcher verifies the release version and the SHA-256 digest reported by GitHub. Windows preview installers are unsigned. The preview channel accepts published numeric preview and stable releases; draft releases are skipped. If the install terms change, use the normal installer to review them. You can continue practising offline or while an update is unavailable.

## Build the MSI

Use Python 3.11 or later on Windows. From the repository root run:

```powershell
python desktop/build_installer.py --cache ../cache --output ../dist
```

The build downloads checksum-pinned CPython and WiX packages. The [third-party notices](THIRD_PARTY_NOTICES.md) identify the authors and the terms for the bundled files.

The interactive installer displays the [Windows runtime conditions](licenses/Python-Windows-Binary-Conditions.txt) for Microsoft's distributable code in CPython. Administrators who have reviewed and accepted these terms may set `ACCEPTWINDOWSTERMS=1` for unattended installation. The application source is licensed under [GPLv3](LICENSE).
