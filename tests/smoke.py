"""Run the packaged local page in Chromium with an isolated, synthetic microphone."""
import io
import json
import os
import re
import runpy
import tempfile
import wave
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

page_file = Path(__file__).resolve().parents[1] / "IELTS Speaking.html"
evidence = Path(tempfile.mkdtemp(prefix="ielts-mock-check-"))
with sync_playwright() as pw:
    browser = pw.chromium.launch(channel=os.environ.get("IELTS_BROWSER", "msedge"), args=[
        "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream",
    ])
    page = browser.new_page(locale="en-AU", viewport={"width": 1250, "height": 850})
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    # The old double-click entry must open the same working application.
    page.goto(page_file.with_name("template.html").as_uri())
    page.locator("#language").select_option("en")
    page.locator("#tab-mock").click()
    expect(page.locator("#toggle")).to_have_text("Start interview", timeout=2500)
    expect(page.locator(".desk")).to_have_css("display", "grid")
    page.goto(os.environ.get("IELTS_ENTRY_URL", page_file.as_uri()))
    page.locator("#language").select_option("en")
    page.locator("#tab-mock").click()
    get = page.locator
    expect(get("#clock")).to_have_text("00:30")
    expect(get("#recLabel")).to_have_text("Not recording", timeout=2500)
    expect(get("#recDot")).to_be_hidden()
    expect(get("#recElapsed")).to_be_hidden()
    expect(get("#headline")).to_have_text("Speaking mock test")
    expect(get(".desk")).to_have_css("display", "grid")
    get("#paperPreview > summary").click()
    initial_paper = get("#paperSummary").inner_text()
    get("#generate").click()
    assert initial_paper != get("#paperSummary").inner_text()
    get("#language").select_option("zh")
    expect(get("#recLabel")).to_have_text("未录音")
    page.screenshot(path=evidence / "desktop.png")
    page.set_viewport_size({"width":390,"height":844})
    page.screenshot(path=evidence / "phone.png", full_page=True)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.set_viewport_size({"width":1250,"height":850})
    # Hold the synthetic microphone request long enough to check permission-pending UI.
    page.evaluate("""() => {
        const devices = navigator.mediaDevices;
        const capture = devices.getUserMedia.bind(devices);
        devices.getUserMedia = async constraints => {
            await new Promise(resolve => { window.releaseTestMic = resolve; });
            return capture(constraints);
        };
    }""")
    get("#mock-record-toggle").check()
    get("#toggle").click()
    expect(get("#recorder")).to_contain_text("允许使用麦克风")
    expect(get("#recDot")).to_be_hidden()
    expect(get("#recElapsed")).to_be_hidden()
    page.evaluate("window.releaseTestMic()")
    expect(get("#recorder")).to_contain_text("正在录音")
    expect(get("#recLabel")).to_have_text("录音中")
    expect(get("#recDot")).to_be_visible()
    expect(get("#recElapsed")).to_have_text(re.compile(r"^\d{2,}:[0-5]\d$"))
    dot_rgb = get("#recDot").evaluate("el => getComputedStyle(el).backgroundColor")
    red, green, blue = map(int, re.findall(r"\d+", dot_rgb)[:3])
    assert red > green and red > blue, dot_rgb
    get("#clock").scroll_into_view_if_needed()
    page.screenshot(path=evidence / "desktop-recording.png")
    page.set_viewport_size({"width":390,"height":844})
    get("#clock").scroll_into_view_if_needed()
    page.screenshot(path=evidence / "phone-recording.png")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.set_viewport_size({"width":1250,"height":850})
    get("#language").select_option("en")
    expect(get("#recLabel")).to_have_text("Recording")
    get("#language").select_option("zh")
    expect(get("#clock")).not_to_have_text("00:30", timeout=2500)
    get("#toggle").click()
    paused = get("#clock").inner_text()
    initial_elapsed = get("#recElapsed").inner_text()
    expect(get("#recElapsed")).not_to_have_text(initial_elapsed, timeout=2500)
    paused_elapsed = get("#recElapsed").inner_text()
    assert paused_elapsed > initial_elapsed
    assert get("#clock").inner_text() == paused
    get("#toggle").click()
    get("#advance").click()
    expect(get("#stageTitle")).to_have_text("日常问答")
    first = get("#words .lead").inner_text()
    get("#nextQ").click()
    assert get("#recElapsed").inner_text() >= paused_elapsed
    assert get("#words .lead").inner_text() != first
    get("#prevQ").click()
    assert get("#words .lead").inner_text() == first
    get("#advance").click()
    expect(get("#words")).to_contain_text("one to two minutes")
    get("#advance").click()
    expect(get("#clock")).to_have_text("01:00")
    assert get("#words li").all_text_contents() == page.evaluate("paper.card.bullets")
    expect(get("#status")).to_have_text("待开始")
    get("#toggle").click()
    get("#advance").click()
    expect(get("#clock")).to_have_text("02:00")
    expect(get("#status")).to_have_text("待开始")
    get("#toggle").click()
    get("#advance").click()
    expect(get("#words")).to_contain_text("your notes back")
    get("#advance").click()
    expect(get("#words")).to_contain_text("broader questions")
    discussion = page.evaluate("discussionQuestions()")
    assert discussion
    if len(discussion) == 1:
        expect(get("#nextQ")).to_be_disabled()
    else:
        get("#nextQ").click()
        expect(get("#words")).to_contain_text(discussion[1])
    get("#advance").click()
    expect(get("#words")).to_contain_text("end of the speaking test")
    minutes, seconds = map(int, get("#recElapsed").inner_text().split(":"))
    elapsed_before_finish = 60 * minutes + seconds
    get("#advance").click()
    expect(get("#score")).to_contain_text("评分")
    expect(get("#recorder")).to_contain_text("录音已就绪")
    expect(get("#recLabel")).to_have_text("未录音")
    expect(get("#recDot")).to_be_hidden()
    expect(get("#recElapsed")).to_be_hidden()
    def download(name):
        with page.expect_download() as pending:
            page.get_by_role("button",name=name,exact=True).click()
        return Path(pending.value.path()).read_bytes()
    markers_bytes = download("下载题目标记")
    index = json.loads(markers_bytes)
    assert any(first in seg["label"] for seg in index["segments"])
    assert len(index["segments"]) >= 10
    assert index["segments"][-1]["endMs"] == index["durationMs"]
    assert abs(index["durationMs"] / 1000 - elapsed_before_finish) < 2
    audio_bytes = download("下载 WAV（供 AI 评估）")
    with wave.open(io.BytesIO(audio_bytes)) as f:
        assert f.getframerate() == 16000 and f.getsampwidth() == 2 and f.getnchannels() == 1
        assert abs(f.getnframes()/16000 - index["durationMs"]/1000) < 0.4
    prompt = download("下载评分要求与试题").decode("utf-8-sig")
    assert first in prompt
    scorer = runpy.run_path(str(page_file.with_name("AI 口语估分.pyw")))
    with tempfile.TemporaryDirectory() as tmp:
        inputs = [Path(tmp) / name for name in ("mock.wav","markers.json","brief.txt")]
        for path, data in zip(inputs, (audio_bytes, markers_bytes, prompt.encode()), strict=True):
            path.write_bytes(data)
        payload = scorer["prepare"](inputs)
        assert payload["model"] == "gpt-audio-1.5" and payload["modalities"] == ["text"]
        assert payload["messages"][0]["content"][-1]["input_audio"]["format"] == "wav"
    fixture = {"mode":"audio","criteria":{key:{"score":6, "evidence":[{"time":"00:01","observation":"Synthetic fixture"}],"uncertainty":"Synthetic fixture"} for key in scorer["CRITERIA"]}}
    result, valid = scorer["format_result"](json.dumps(fixture))
    assert valid
    bogus = {"status":"estimated", "mode":"audio", "criteria":{
        key:{"score":9, "evidence":[], "uncertainty":""} for key in scorer["CRITERIA"]}}
    get("#assessment-json").fill(json.dumps(bogus))
    page.get_by_role("button",name="查看估分").click()
    expect(get("#score")).to_contain_text("评分结果的格式不完整")
    expect(get("#score")).not_to_contain_text("25%） · 9")
    forged = json.loads(result)
    forged.update(attribution="candidate-transcript", answerWindows=[{"startMs":0,"endMs":10000}])
    for row in forged["criteria"].values():
        row.update(evidence=[{"time":None,"turnStartMs":0,"turnEndMs":5000,"observation":"Copied examiner verbatim"}],
                   uncertainty="你把考官的原话当作自己的回答。", practice="When you said 'Where?', you copied the examiner.")
    get("#assessment-json").fill(json.dumps(forged))
    page.get_by_role("button",name="查看估分").click()
    expect(get("#score")).to_contain_text("手动导入的单项估分")
    for unverified in ("Copied examiner verbatim", "你把考官的原话", "you copied the examiner", "25%） · 6"):
        expect(get("#score")).not_to_contain_text(unverified)
    get("#assessment-json").fill(result)
    page.get_by_role("button",name="查看估分").click()
    expect(get("#score")).to_contain_text("手动导入的单项估分")
    expect(get("#score")).to_contain_text("流利度与连贯性 · 6")
    get("#assessment-json").fill("Here is the report:\n" + json.dumps(fixture))
    page.get_by_role("button",name="查看估分").click()
    expect(get("#score")).to_contain_text("手动导入的单项估分")
    expect(get("#score")).to_contain_text("发音 · 6")
    expect(get("#score")).not_to_contain_text("Synthetic fixture")
    get("#recorder select").select_option(index=1)
    page.get_by_role("button", name="播放这一段").click()
    expect(get("#recorder")).not_to_contain_text("无法单独播放")
    assert not errors, errors
    print("PASS: generated distinct papers, bilingual UI, desktop/phone layouts, all 8 stages, pause/resume, question navigation, recorded WAV, indexed replay and grading brief.")
    print("Audio segments:",len(index["segments"]), "Screenshots:",evidence)
    browser.close()
