"""Play every reference voice through the real browser audio element, without a call."""
import os
import io
import math
import struct
import wave
import re
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

from seasonal_bank import local_server


def check(browser, url):
    context = browser.new_context(locale="zh-CN")
    page = context.new_page()
    forbidden = []
    fail_sample = None

    def route_request(route):
        address = route.request.url
        path = urlsplit(address).path
        if address.startswith("https://cdn.openai.com/API/voice-previews/"):
            if path == fail_sample:
                route.fulfill(status=404, body="Missing test sample")
                return
            requested.append(path)
            route.fulfill(content_type="audio/wav", body=audio_fixture)
        elif not address.startswith(url) or path == "/api/voice/session":
            forbidden.append(address)
            route.abort()
        elif path == "/api/scoring/key-status":
            route.fulfill(json={"ok": True, "supported": False, "saved": False})
        else:
            route.continue_()

    # Exercise the browser decoder with generated audio. No external voice recordings are distributed.
    data = io.BytesIO()
    with wave.open(data, "wb") as samples:
        samples.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
        samples.writeframes(b"".join(struct.pack("<h", int(6000 * math.sin(i / 6))) for i in range(24000)))
    audio_fixture = data.getvalue()
    requested = []
    context.route("**/*", route_request)
    page.add_init_script("""{
        window.previewPlayers = new Set();
        const play = HTMLMediaElement.prototype.play;
        HTMLMediaElement.prototype.play = function () {
            if (this.src.includes("/API/voice-previews/")) window.previewPlayers.add(this);
            return play.call(this);
        };
        window.playingSample = () => [...previewPlayers].find(player => !player.paused);
        window.microphoneCalls = 0;
        navigator.mediaDevices.getUserMedia = () => {
            window.microphoneCalls++;
            // Keep the explicit Start request pending until the context closes.
            return new Promise(() => {});
        };
    }""")
    try:
        page.goto(url)
        page.locator("#tab-talk").click()
        preview = page.locator("#talk-preview")
        voice = page.locator("#talk-voice")
        note = page.locator("#talk-voice-note")
        language = page.locator("#language")
        start = page.locator("#talk-start")
        expect(preview).to_be_visible()
        expect(start).to_be_disabled()
        idle_label = preview.inner_text()
        for width in (1150, 390):
            page.set_viewport_size({"width": width, "height": 844})
            assert preview.evaluate("""button => {
                const a = document.querySelector('#talk-voice').getBoundingClientRect();
                const b = button.getBoundingClientRect();
                return b.left >= a.right && b.top < a.bottom && a.top < b.bottom;
            }"""), f"Preview button must be next to the voice selector at {width}px"
        voices = voice.locator("option").evaluate_all("opts => opts.map(o => o.value)")
        assert len(set(voices)) == 10

        def play(selected):
            preview.click()
            page.wait_for_function("""name => {
                const sample = playingSample();
                return sample?.currentSrc.endsWith('/' + name + '.flac') && sample.currentTime > .07
                    && sample.duration > 0 && !sample.muted && sample.volume > 0;
            }""", arg=selected, timeout=5000)

        notes = {"en": set(), "zh": set()}
        assert requested == []
        for selected in voices:
            voice.select_option(selected)
            assert page.evaluate("!playingSample()")
            for locale in ("en", "zh"):
                language.select_option(locale)
                expect(note).to_be_visible()
                description = note.inner_text().strip()
                assert description and description not in notes[locale], (locale, selected, description)
                assert bool(re.search(r"[\u4e00-\u9fff]", description)) == (locale == "zh")
                notes[locale].add(description)
            play(selected)
            source = page.evaluate("playingSample().currentSrc")
            assert source == f"https://cdn.openai.com/API/voice-previews/{selected}.flac"
        assert set(requested) == {f"/API/voice-previews/{v}.flac" for v in voices}
        preview.click()
        assert page.evaluate("!playingSample()")
        expect(preview).to_have_text(idle_label)

        play(selected)
        page.evaluate("playingSample().currentTime = playingSample().duration - 0.1")
        page.wait_for_function("!playingSample()")
        expect(preview).to_have_text(idle_label)
        play(selected)
        page.locator("#tab-library").click()
        assert page.evaluate("!playingSample()")
        page.locator("#tab-talk").click()

        # A genuine failed media response must leave the next user click usable.
        fail_sample = "/API/voice-previews/" + voices[0] + ".flac"
        voice.select_option(voices[0])
        with page.expect_response(lambda response: urlsplit(response.url).path == fail_sample
                                  and response.status == 404):
            preview.click()
        expect(page.locator("#talk-preview-error")).to_be_visible()
        expect(preview).to_have_text(idle_label)
        fail_sample = None
        play(voices[0])
        expect(page.locator("#talk-preview-error")).to_be_hidden()
        assert page.evaluate("microphoneCalls") == 0
        assert not forbidden, forbidden

        page.locator("#talk-key").fill("synthetic-for-test")
        start.click()
        page.wait_for_function("microphoneCalls === 1 && !playingSample()")
        expect(voice).to_be_disabled()
        expect(preview).to_be_disabled()
        assert not forbidden, forbidden
    finally:
        context.close()


if __name__ == "__main__":
    with local_server() as local_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel=os.environ.get("IELTS_BROWSER", "chrome"))
        try:
            check(browser, local_url)
        finally:
            browser.close()
    print("PASS: ten on-demand preview URLs played with synthetic audio and no microphone, stopped on change, switch or start, and retried after failure.")
