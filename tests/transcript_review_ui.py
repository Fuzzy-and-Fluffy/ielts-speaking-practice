"""Exercise the saved transcript view, language switch and bounded local replay."""
from contextlib import ExitStack
import io
import os
from pathlib import Path
import sys
import threading
import uuid
import wave

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import serve_examiner as app


def run():
    new, old = str(uuid.uuid4()), str(uuid.uuid4())
    sessions = [
        {"id": sid, "recordedAt": f"2026-01-0{day}T12:00:00Z", "durationMs": 2500, "hasReview": True}
        for sid, day in ((new, 2), (old, 1))
    ]
    score = {"status": "estimated", "mode": "audio", "attribution": "unverified",
             "criteria": {name: {"score": 6, "evidence": []} for name in app.scoring.CRITERIA}}
    question = "How do you travel to work?"
    original = "Um, I usually, I usually take the bus."
    revision = "I usually take the bus."
    advice = "Say your main point once."
    row = {"part": 1, "question": question, "startMs": 250, "endMs": 1600, "status": "ok",
           "turns": [{"role": "examiner", "text": question}, {"role": "candidate", "text": original}],
           "improved": revision, "advice": advice}
    unclear = {**row, "part": 2, "question": "Describe a journey.", "startMs": 1600, "endMs": 2500,
               "status": "unclear", "turns": [{"role": "unknown", "text": "[inaudible]"}],
               "improved": "", "advice": ""}
    stream = io.BytesIO()
    with wave.open(stream, "wb") as wav:
        wav.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        wav.writeframes(bytes(80000))

    with ExitStack() as stack:
        server = stack.enter_context(app.LocalServer(("127.0.0.1", 0), app.ExaminerHandler))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        stack.callback(server.shutdown)
        pw = stack.enter_context(sync_playwright())
        browser = pw.chromium.launch(channel=os.environ.get("IELTS_BROWSER", "chrome"))
        stack.callback(browser.close)
        page = browser.new_page(locale="en-US")
        page.add_init_script("""window.clipStarts = [];
            const start = AudioBufferSourceNode.prototype.start;
            AudioBufferSourceNode.prototype.start = function(...args) {
                window.clipStarts.push(args); return start.apply(this, args);
            };""")
        page.route("**/api/scoring/sessions", lambda r: r.fulfill(json={"ok": True, "sessions": sessions}))
        completions = []

        def complete(route):
            data = route.request.post_data_json
            assert data == {"sessionId": old, "consent": True, "apiKey": "fixture"}
            completions.append(data["sessionId"])
            route.fulfill(json={"ok": True, "result": {**score, "interviewReview": [row, unclear]}, "model": "fixture"})

        page.route("**/api/scoring/complete-review", complete)
        page.route("**/api/scoring/review", lambda r: r.fulfill(json={
            "ok": True, "result": {**score, "interviewReview": [row, unclear]}
            if r.request.post_data_json["sessionId"] == new else score, "model": "fixture"}))
        audio_reads = []

        def audio(route):
            audio_reads.append(route.request.post_data_json["sessionId"])
            route.fulfill(content_type="audio/wav", body=stream.getvalue())

        page.route("**/api/scoring/recording", audio)
        page.goto(f"http://127.0.0.1:{server.server_port}")
        page.locator("#language").select_option("en")
        page.locator("#tab-mock").click()
        card = page.locator("#ai-result")
        first, second = card.locator("article").nth(0), card.locator("article").nth(1)
        expect(first.get_by_text(original, exact=True)).to_be_visible()
        expect(first.get_by_text(revision, exact=True)).to_be_visible()
        expect(first.get_by_text(advice, exact=True)).to_be_visible()
        expect(second.get_by_text("Uncertain speaker")).to_be_visible()
        expect(second.get_by_text("[inaudible]", exact=True)).to_be_visible()
        card.get_by_label("Show revisions and advice").uncheck()
        expect(first.get_by_text(revision, exact=True)).to_be_hidden()
        expect(first.get_by_text(original, exact=True)).to_be_visible()
        page.locator("#language").select_option("zh")
        expect(first.get_by_text("保留原意的改写", exact=True)).to_be_visible()
        assert not audio_reads
        first.get_by_role("button").click()
        page.wait_for_function("clipStarts.length === 1")
        assert page.evaluate("clipStarts[0]") == [0, .25, 1.35]
        expect(first.get_by_role("button")).to_contain_text("回听", timeout=5000)
        second.get_by_role("button").click()
        page.wait_for_function("clipStarts.length === 2")
        assert audio_reads == [new]
        page.locator("#ai-session").select_option(old)
        expect(card).to_contain_text("本场成绩卡没有保存逐字稿")
        expect(card.locator("article")).to_have_count(0)
        page.locator("#ai-complete-label").click()
        page.locator("#ai-complete-key").fill("fixture")
        selected_label = page.locator("#ai-session option:checked").text_content()

        def decline(dialog):
            assert "OpenAI" in dialog.message and "API 额度" in dialog.message
            assert selected_label in dialog.message
            dialog.dismiss()

        page.once("dialog", decline)
        page.locator("#ai-complete-submit").click()
        expect(card).to_contain_text("本场成绩卡没有保存逐字稿")
        assert not completions
        page.once("dialog", lambda dialog: dialog.accept())
        page.locator("#ai-complete-submit").click()
        expect(first.get_by_text(original, exact=True)).to_be_visible()
        expect(page.locator("#ai-complete")).to_be_hidden()
        assert completions == [old]
        page.locator("#ai-session").select_option(new)
        expect(first.get_by_text(original, exact=True)).to_be_visible()
        assert audio_reads == [new]
        if os.environ.get("IELTS_TRANSCRIPT_SCREENSHOTS"):
            dest = Path(os.environ["IELTS_TRANSCRIPT_SCREENSHOTS"])
            dest.mkdir(parents=True, exist_ok=True)
            for name, width, height in (("desktop", 1280, 900), ("phone", 390, 844)):
                page.set_viewport_size({"width": width, "height": height})
                card.locator(".interview-review").evaluate("(e) => e.scrollIntoView()")
                page.screenshot(path=dest / (name + ".png"))
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
    print("PASS: bilingual transcript, original and revised answers, unclear speech, local clipped replay, legacy history.")


if __name__ == "__main__":
    run()
