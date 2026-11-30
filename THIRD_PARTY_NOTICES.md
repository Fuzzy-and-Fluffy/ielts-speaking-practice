# Credits and third-party notices

Wondering Works publishes the original workbench application under the [GNU General Public License version 3](LICENSE). The following authors, publishers and component owners retain their respective rights. The workbench is an independent practice tool. Its practice estimates carry no IELTS certification.

## Question banks and source links

The September–December 2026 question bank opens offline on first launch. Its [shared question data](shared-bank-2026-09.json) combines material from Speaking Studio, seasonal lists, classroom indexes and dated exam reports. Source details in the question library identify the contributors to a topic or a particular question. The application's GPLv3 license covers the original workbench code. Each publisher retains its rights in its contributed wording.

| Contributor | Material used |
| --- | --- |
| [WendyCoding31, IELTS Speaking Studio](https://github.com/WendyCoding31/ielts-speaking-studio/tree/a261b4bc566594b6f70041285d88a2e010d7cfcc) | The bundled bank includes questions from 37 Part 1 topics and 47 linked Part 2 and Part 3 entries converted from the pinned [Studio question data](https://github.com/WendyCoding31/ielts-speaking-studio/blob/a261b4bc566594b6f70041285d88a2e010d7cfcc/data.js). The converter selects question text, cue prompts, cue points and follow-ups. Wondering Works supplies the examiner transitions. The original Studio application code is © 2026 WendyCoding31 under the [MIT license](licenses/Speaking-Studio-LICENSE.txt). The [separate content notice](licenses/Speaking-Studio-CONTENT_NOTICE.md) describes the upstream data as examples for personal study, research and demonstration and reserves the rights of the respective owners. See also the [upstream third-party notices](https://github.com/WendyCoding31/ielts-speaking-studio/blob/a261b4bc566594b6f70041285d88a2e010d7cfcc/THIRD_PARTY_NOTICES.md). |
| [Joe Speaking](https://joespeaking.com/zh-CN/ielts-speaking-questions/2026-sep-dec) and [Zip IELTS](https://www.zipielts.com/library) | September–December 2026 mainland topic listings and seasonal question variants. Individual entries identify the lists in which each question or variant was reported. Joe Speaking is operated by JUST JOE TECHNOLOGIES INC. See its [terms of service](https://joespeaking.com/terms). |
| [Mr. Mou, ShiShi AP Center](https://shishiapcs.github.io/esl-speaking-ielts-topics-september-to-december-2026/) | Classroom topic index, question variants, adaptations and links to topic pages. The classroom source notes also credit Joe Speaking and Zip IELTS. |
| 广州环球教育 · Guangzhou Global Education | Source for dated Guangzhou reports. The [October report](https://m.guangzhou.gedu.org/contents/8429/380197.html) is on the publisher's site. The [November report](https://www.yeyulingfeng.com/a/1363560.html) is available through a republication. |
| [思说口语](https://ieltsspeak.cn/topics) | Publisher of question detail pages linked through the topic index. |
| [Andrew’s Open English Forum](https://www.engopen.art/ielts/ielts-speaking-questions), [New Oriental](https://ielts.xdf.cn/202609/15385532.html) and [IELTS Bro / 雅思哥](https://www.sina.cn/news/detail/5341602759316143.html) | Additional mainland topic listings and dated exam reports. The individual report records link to the publication used. |
| Candidate reports on RedNote / 小红书 | Candidates reported topics and recalled questions after their tests. The [report citations](recall-2026-09.json) identify the region and date where known and link to the public source where available. A practice prompt reconstructed from a report is labelled as such. |

The [recollection exercises](recall-2026-09.json) and [additional practice](shared-practice-2026-09.json) contain Wondering Works study wording. A reported theme can support a new practice exercise even when the candidate did not recall the examiner’s exact question. This applies in particular to the technology and environmental-policy cue cards. The date on a report describes its source. A project-written follow-up is credited as practice.

The [seasonal matching index](question-fingerprints-2026-09.json) uses one-way fingerprints to match questions pasted by a learner to topics and sources. Its match count includes wording variants.

A source listing can establish a topic without establishing the examiner’s exact words. Related classroom lists sometimes share a source. The project’s citations record where wording or topics were found. Anyone reusing third-party material should consult the relevant publisher’s terms and obtain permission where required.

## Scoring and speech

- The assessment screen links to the IELTS partners' [Speaking Band Descriptors](https://ielts.org/cdn/ielts-guides/ielts-speaking-band-descriptors.pdf) and [sample performances and examiner comments](https://ielts.org/organisations/ielts-for-organisations/understanding-ielts-scoring/resources-for-setting-your-ielts-scores). These references explain the official scoring criteria. The workbench produces its own practice feedback.
- OpenAI provides the optional voice, conversation and assessment services. The voice previews are OpenAI's recordings. Selecting a preview requests the recording from OpenAI's servers. See the [voice guide](https://developers.openai.com/api/docs/guides/realtime-conversations#voice-options) and an [original voice preview](https://cdn.openai.com/API/voice-previews/cedar.flac).

## Windows distribution

| Component | Attribution and terms |
| --- | --- |
| CPython 3.13.17 embedded distribution, Windows x64 | Python Software Foundation and contributors. The [complete Windows distribution license](licenses/Python-3.13.17-Windows.txt) covers the interpreter, historical notices and bundled components, including libffi's permissive notice. Additional notices for the standard library and its dependencies are in [CPython's version-matched library notices](licenses/Python-3.13.17-Library-Notices.rst). Microsoft's [Windows binary conditions](licenses/Python-Windows-Binary-Conditions.txt) apply to the Microsoft Distributable Code in this build. The [release files](https://www.python.org/ftp/python/3.13.17/) and [CPython source](https://github.com/python/cpython/tree/v3.13.17) identify this exact distribution. |
| Microsoft Edge WebView2 SDK 1.0.4370.26 | Copyright Microsoft Corporation. The desktop wrapper uses the managed Core and WinForms assemblies and the x64 WebView2 loader from the [NuGet package](https://www.nuget.org/packages/Microsoft.Web.WebView2/1.0.4370.26). The [package license](licenses/WebView2-SDK-LICENSE.txt) permits binary redistribution and the [third-party notices](licenses/WebView2-SDK-NOTICE.txt) accompany the SDK components. The browser engine is supplied separately through the [Microsoft WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/). |
| WiX Toolset 3.14.1 | Copyright .NET Foundation and contributors. WiX builds the Windows installer. The WiX installer dialogs, images and UI custom action come from its UI extension. Their [Microsoft Reciprocal License](licenses/WiX-3.14.1-LICENSE.txt) accompanies them. [Download the matching WiX source archive](https://github.com/wixtoolset/wix3/archive/refs/tags/wix3141rtm.zip) or [browse the original sources](https://github.com/wixtoolset/wix3/tree/wix3141rtm/src/ext/UIExtension). |

## Development tools

Automated browser checks use [Playwright for Python](https://github.com/microsoft/playwright-python) from Microsoft and contributors, under its [Apache License 2.0](https://github.com/microsoft/playwright-python/blob/main/LICENSE). The test tools run in the developer's environment.

## Corrections

Authors and rights holders can [request a credit correction, link update or removal](https://github.com/Fuzzy-and-Fluffy/ielts-speaking-practice/issues/new). Identify the public source URL, the topic and the relevant file or screen so the maintainers can locate the item. Use a public citation without a login token or tracking parameters. Please keep personal answers, recordings and API keys off the issue tracker.
