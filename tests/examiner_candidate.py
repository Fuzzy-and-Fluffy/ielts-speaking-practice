"""Check the live candidate panel independently of the paid speech provider."""
import json
import os
from copy import deepcopy
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

from examiner_readaloud import BANK
from seasonal_bank import local_server


def check(browser, url):
    page = browser.new_page(locale="en-US")
    bank = deepcopy(BANK)
    question = bank["cards"][0]["discussion"][0]
    bank["cards"][0]["discussion"][0] = "Q1. " + question

    def route_request(route):
        path = urlsplit(route.request.url).path
        if not route.request.url.startswith(url):
            route.abort()
        elif path == "/studio-bank.js":
            route.fulfill(content_type="text/javascript", body="const BANK = " + json.dumps(bank) + ";")
        elif path == "/api/scoring/key-status":
            route.fulfill(json={"ok": True, "supported": False, "saved": False})
        elif route.request.method == "POST":
            route.fulfill(json={"ok": True, "sessions": []})
        else:
            route.continue_()

    page.route("**/*", route_request)
    try:
        page.goto(url + "#mock")
        page.locator("#language").select_option("en")
        get = page.locator
        preview = get("#paperPreview")
        get("#paperPreview > summary").click()
        expect(get("#previewPart3")).to_contain_text(BANK["cards"][0]["discussion"][0])
        get("#examiner-live-toggle").check()
        assert not preview.is_visible(), "An open paper preview disclosed all three parts in live mode"
        page.evaluate("""() => {
            window.turns = [];
            LiveExaminer.speak = turn => { turns.push(turn); turn.onState("speaking"); };
            window.finishLine = () => turns.at(-1).onState("done");
            window.answer = () => turns.at(-1).onTurn();
        }""")
        get("#mock-once-key").fill("local-fixture-key")
        get("#toggle").click()
        assert page.evaluate("turns.at(-1).text") == "Hello. Can you tell me your full name, please?"
        assert page.evaluate("turns.at(-1).opening")
        page.evaluate("deadline -= 8500; finishLine(); answer()")
        assert 258000 < page.evaluate("sectionBalance()") <= 261500, "Carry the opening into Part 1"
        first = page.evaluate("paper.questions[q]")
        assert first["text"] in page.evaluate("turns.at(-1).text")
        panel = get("#mockPanel")
        for viewport in [{"width": 390, "height": 844}, {"width": 1280, "height": 900}]:
            page.set_viewport_size(viewport)
            visible = panel.inner_text()
            assert first["text"] not in visible and first["topic"] not in visible
            assert first["text"] not in panel.aria_snapshot()
        get("#toggle").click()
        expect(get("#status")).to_contain_text("Paused")
        assert first["text"] not in panel.inner_text()
        get("#toggle").click()
        page.evaluate("finishLine(); deadline -= 31_000; clockUpdate()")
        assert not get("#paceScript").is_visible()
        get("#advance").click()
        card = BANK["cards"][0]
        assert all(b not in page.evaluate("turns.at(-1).text") for b in card["bullets"])
        page.evaluate("finishLine()")
        for stage in [3, 4]:
            assert page.evaluate("stage") == stage
            visible = get("#words").inner_text()
            assert card["prompt"] in visible and all(b in visible for b in card["bullets"])
            if stage == 4:
                assert page.evaluate("turns.at(-1).longTurn")
                page.evaluate("finishLine(); deadline -= 75000; answer()")
            else:
                page.evaluate("deadline = performance.now() - 2; clockUpdate()")
        page.evaluate("finishLine()")
        assert page.evaluate("stage") == 6
        assert question in page.evaluate("turns.at(-1).text")
        assert "Q1" not in page.evaluate("turns.at(-1).text")
        assert question not in panel.inner_text() and card["prompt"] not in panel.inner_text()
        assert question not in panel.aria_snapshot()
        page.evaluate("finishLine(); turns.at(-1).onRepeat()")
        assert page.evaluate("turns.at(-1).text") == "Of course. " + question
        assert question not in panel.aria_snapshot()
        page.evaluate("finishLine(); answer()")
        assert page.evaluate("stage") == 7, "The one-question paper ends without a generated follow-up"
        page.evaluate("finishLine()")
        part3_text = page.evaluate("paperText()").split("\nPart 3\n", 1)[1].partition("\n\n")[0]
        assert part3_text == "1. Q1. " + question
        expect(preview).to_be_visible()
    finally:
        page.close()


if __name__ == "__main__":
    with local_server() as url, sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel=os.environ.get("IELTS_BROWSER", "chrome"))
        try:
            check(browser, url)
        finally:
            browser.close()
    print("PASS: parts 1 and 3 are oral only, Part 2 card is complete, spoken questions and review are preserved")
