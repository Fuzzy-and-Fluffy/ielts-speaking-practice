# IELTS Speaking Practice

Practise all three parts of IELTS Speaking on a Windows PC. Choose a question, sit a timed mock, record your answers and listen back. The question library shows which prompts you have reached in a mock. The interface supports English and Chinese.

**Windows x64** · [Download the installer](https://github.com/Fuzzy-and-Fluffy/ielts-speaking-practice/releases/download/v0.2.3/IELTS-Speaking-Practice-0.2.3-Windows-x64.msi) · [Installation guide](INSTALL.md)

下载安装后，从开始菜单打开 **IELTS Speaking Practice**。程序在独立桌面窗口打开，安装包自带 Python。安装后即可离线使用完整当季题库，包括 53 个短答话题和 81 张长答卡。进入题库可筛选模考中已练和未练的题。

**自动更新**　已经安装 0.1.2 的朋友，请从上面的链接再安装一次。从 0.1.3 开始，程序会在后台检查本项目的 GitHub Releases 并下载新版。保存练习并退出后，下次启动时可安装已下载的更新。如果新版安装条款有变，请从上方链接打开安装包，阅读并确认条款。离线时仍可练习。

After a scored mock, review each recorded answer alongside its transcript, suggested wording and advice. An older score can request a separate transcript with your confirmation.

完成录音模考评分后，可以逐题查看原话、改写和建议，并回听对应片段。旧成绩可在确认后另行补做转写。

## Free conversation

On first launch, the app opens in Chinese. Free conversation starts with GPT-Live 1.1 selected. You can switch the interface to English or choose GPT-Realtime 2.1 or its mini version for a call. The partner greets you and waits for your reply. Bring your own subject, or say hello and let the partner lead. Live voice calls use your own OpenAI API account.

首次打开应用时默认显示中文。「英语自由对话」默认选中 GPT-Live 1.1，点「开始」即可通话。你也可以切换界面语言或语音模型，应用会记住你的选择。陪练会先用英语问候，等你回话。你可以直接聊自己的事，也可以只打声招呼，让它带出话题。实时语音使用你自己的 OpenAI API 额度。

## Questions and recordings

The September–December 2026 catalogue credits the publications and exam reports behind each topic. The full catalogue is included for offline practice, with original exercises, questions attributed to Speaking Studio and other publishers, and dated candidate reports. You can also import compatible material you already have permission to use. [Local import guide](BANK_IMPORT.md)

Your recordings and mock history are stored on your computer. [Sources and third-party credits](THIRD_PARTY_NOTICES.md)

Basic practice needs no account or API key. If you choose AI voice practice or scoring, the selected audio or text is sent to OpenAI and billed to your own API account. Estimates are for practice. IELTS did not produce or endorse this app.

## Open source

The original application code is released under [GPLv3](LICENSE). The Windows distribution includes separate runtime and installer notices. [Build and installation instructions](INSTALL.md) · [Wondering Works](https://wondering.works/#ielts-speaking)

Stable changes reach this repository through a reviewed pull request. For a seasonal update, compare both editions using the same materials, check source credits and scan the public files before building the installer. Private development starts from the latest public release. Promote a tested feature by applying its reviewed changes to a fresh branch from public main. Scan the resulting source tree, outgoing commits and installer contents before publication. Personal study imports, practice records, audio and credentials stay on the learner’s computer.

## Practice history and feedback

In the question library, mark a question as prepared after practising it yourself. A question asked in a mock stays in the mock history. In the mock setup, select any combination of prepared-only, previously mocked and unpractised questions. The mock prioritises those categories and randomly fills missing slots from the remaining questions within your source and location filters.

New assessments can include a rehearsal step, a brainstorming idea and an English example based on the answer. Coaching is returned with the existing assessment request. Saved assessments can be reopened locally.

The desktop scorecard checks quoted candidate words against a matching local source transcript when available. To preview a voice, select it and click Preview. The first playback downloads its official sample, which is then available on this computer offline.
