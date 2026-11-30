"""Browse actual on-disk archives from two dates and verify the exact WAV samples replayed."""
import io
import json
import os
import re
import struct
import uuid
import wave
from urllib.request import Request, urlopen

from playwright.sync_api import expect, sync_playwright
from seasonal_bank import local_server


def add_session(url, started, with_review):
    session = str(uuid.uuid4())

    def post(action, data):
        binary = isinstance(data, bytes)
        req = Request(url.rstrip("/") + "/api/talk-history/" + session + "/" + action,
                      data=data if binary else json.dumps(data).encode(), headers={
                          "Content-Type": "application/octet-stream" if binary else "application/json",
                          "Origin": url.rstrip("/")})
        with urlopen(req) as result:
            assert json.load(result)["ok"] is True

    post("start", {"startedAt": started, "sampleRate": 8000})
    # Four seconds at 8k, each sample block is a different time interval. The mix is distinguishable.
    pcm = b"".join(struct.pack("<hh", value, -value) * 4000 for value in range(1000, 9000, 1000))
    post("chunks/0", pcm)
    post("turns", {"turns": [{"id": "item-one", "startMs": 500, "endMs": 3000}]})
    post("finish", {"chunkCount": 1})
    if with_review:
        data = {key: {"band": 6, "feedback": "Practice note"} for key in [
            "fluency", "vocabulary", "grammar", "pronunciation"]}
        data.update(edits=[
            {"original": "I very like it", "better": "I really like it", "why": "Placement",
             "anchor": {"turnId": "item-one", "startMs": 500, "endMs": 1000}},
            {"original": "I enjoy it", "better": "I enjoy that", "why": "Context",
             "anchor": {"turnId": "unknown"}},
        ], sound="Word stress", soundAnchor={"turnId": "item-one", "startMs": 500, "endMs": 4000}, next="Say it again")
        post("review", {"review": {"count": 1, "data": data}})
    return session


def verify_play(page, button, expected_payload, frames, first, last):
    with page.expect_response(lambda res: res.url.endswith("/audio")) as received:
        button.click()
    response = received.value
    assert response.status == 200 and response.request.post_data_json == expected_payload
    with wave.open(io.BytesIO(response.body())) as sound:
        assert sound.getframerate() == 8000 and sound.getnchannels() == 1
        assert sound.getnframes() == frames
        data = sound.readframes(frames)
        assert struct.unpack_from("<h", data)[0] == first
        assert struct.unpack_from("<h", data, len(data)-2)[0] == last
    expect(page.locator("#talk-saved-playback audio")).to_have_attribute("src", re.compile("^blob:"))


def main():
    with local_server() as url, sync_playwright() as pw:
        browser = pw.chromium.launch(channel=os.getenv("IELTS_BROWSER", "chrome"))
        early = add_session(url, "2026-11-27T14:30:00+11:00", False)
        recent = add_session(url, "2026-11-29T15:01:00+11:00", True)
        for revisit in (False, True):
            page = browser.new_page(locale="zh-CN", timezone_id="Australia/Sydney", viewport={"width":390,"height":844})
            page.goto(url + "#talk")
            expect(page.locator("#historyDate")).to_have_value("2026-11-29")
            assert page.locator("#historyDate option").all_text_contents() == ["2026-11-29","2026-11-27"]
            page.locator("#historySession").select_option(recent)
            area = page.locator("#historyReport")
            expect(area).to_contain_text("I really like it")
            expect(area.locator(".historyReplay")).to_have_count(2)
            verify_play(page, area.get_by_role("button", name="回听这句话", exact=False),
                        {"track":"learner","startMs":1000,"endMs":1500}, 4000, 3000, 3000)
            if not revisit:
                verify_play(page, area.get_by_role("button", name="回听这段发言", exact=False),
                            {"track":"learner","startMs":500,"endMs":3000}, 20000, 2000, 6000)
                verify_play(page, page.locator("#historyPlayFull"), {"track":"mix"}, 32000, -1000, -8000)
                page.locator("#historyDate").select_option("2026-11-27")
                expect(page.locator("#talk-saved-playback")).to_be_hidden()
                page.locator("#historySession").select_option(early)
                expect(area).to_contain_text("这次对话没有保存复盘")
                expect(area.get_by_role("button")).to_have_count(0)
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.close()
        browser.close()
    print("PASS: persisted date browsing after reopen, mixed recording and learner-only sentence/turn WAV sample checks.")


if __name__ == "__main__":
    main()
