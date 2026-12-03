"""Track timed practice through the library, an unrecorded mock and a fresh browser."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[1]
SHORT = "What do you like to cook?"
PAUSED = "When do you cook?"
CUE = "Describe a favourite meal."
OTHER_CUE = "Describe a nearby park."
FOLLOWUP = "Why do cities need green space?"
OTHER_FOLLOWUP = "Why do families eat together?"
BANK = {
    "source": {"season": "2026-09", "name": "Speaking Studio"},
    "part1": [{"topic": "Cooking", "questions": [SHORT, PAUSED]}],
    "cards": [
        {"title": "Meal", "prompt": CUE, "bullets": ["What you ate"],
         "bridge": "meals", "discussion": [OTHER_FOLLOWUP]},
        {"title": "Park", "prompt": OTHER_CUE, "bullets": ["Where it is"],
         "bridge": "parks", "discussion": [FOLLOWUP]},
    ],
}


@contextmanager
def server(env):
    service = subprocess.Popen([sys.executable, "-B", str(ROOT / "serve_examiner.py"), "--port", "0"],
                               env=env, stdout=subprocess.PIPE, text=True)
    try:
        url = service.stdout.readline().strip()
        assert url.startswith("http://localhost:"), "Test server failed to start"
        yield url
    finally:
        service.terminate()
        service.wait(timeout=10)


def open_page(browser, url, locale):
    page = browser.new_page(locale=locale)
    page.set_default_timeout(5000)
    def local_only(route):
        if urlsplit(route.request.url).netloc == urlsplit(url).netloc:
            route.continue_()
        else:
            route.abort()
    page.route("**/*", local_only)
    page.goto(url)
    page.locator("#language").select_option("zh" if locale.startswith("zh") else "en")
    expect(page.locator("#practice-filter")).to_be_visible()
    return page


def row(page, title):
    return page.locator("#libraryList > li").filter(
        has=page.get_by_role("checkbox", name=title, exact=True))


def choose_question_view(page):
    page.locator("#library-part1").click()
    page.locator("#questionsView").click()


def exercise(page):
    control = page.locator
    writes = []
    def track(request):
        if urlsplit(request.url).path == "/api/practice-history" and request.method == "POST":
            payload = request.post_data_json
            if "part" in payload:
                writes.append(payload["part"])
    page.on("request", track)

    control("#tab-mock").click()
    control("#generate").click()
    control("#paperPreview > summary").click()
    expect(control("#paperSummary")).to_be_visible()
    control("#tab-library").click()
    choose_question_view(page)
    expect(row(page, SHORT).locator(".practiceStatus")).to_have_text("Not practised")
    for title in (SHORT, PAUSED):
        page.get_by_role("checkbox", name=title, exact=True).check()
    control("#library-part2").click()
    page.get_by_role("checkbox", name=CUE, exact=True).check()
    control("#library-part3").click()
    page.get_by_role("checkbox", name=FOLLOWUP, exact=True).check()
    control("#buildPicked").click()
    expect(control("#mock-record-toggle")).not_to_be_checked()
    expect(control("#examiner-voice-toggle")).not_to_be_checked()
    control("#toggle").click()
    control("#toggle").click()  # Pause the introduction before advancing into a timed answer.
    assert writes == [], "Paper preview, selection or introduction credited an answer"

    def written(part, action):
        def is_save(response):
            if urlsplit(response.url).path != "/api/practice-history":
                return False
            return response.request.post_data_json.get("part") == part
        with page.expect_response(is_save) as result:
            action.click()
        assert result.value.ok, "The server declined the practice entry"

    written(1, control("#advance"))
    expect(control("#words")).to_contain_text(SHORT)
    control("#toggle").click()
    control("#nextQ").click()
    expect(control("#words")).to_contain_text(PAUSED)
    control("#advance").click()  # Part 2 instructions
    control("#advance").click()  # Preparation, initially waiting
    control("#toggle").click()   # Run the preparation timer
    control("#advance").click()  # Long turn, initially waiting
    expect(control("#clock")).to_have_text("02:00")
    assert writes == [1], "Paused question navigation or preparation credited an answer"
    written(2, control("#toggle"))
    control("#advance").click()  # Transition to discussion
    written(3, control("#advance"))
    expect(control("#words")).to_contain_text(FOLLOWUP)
    control("#mock-end").click()
    assert writes == [1, 2, 3], writes


def check_filters(page, done_label, new_label):
    page.locator("#tab-library").click()
    choose_question_view(page)
    selector = page.locator("#practice-filter")
    for part, answered, unanswered in ((1, SHORT, PAUSED), (2, CUE, OTHER_CUE),
                                       (3, FOLLOWUP, OTHER_FOLLOWUP)):
        page.locator(f"#library-part{part}").click()
        selector.select_option("all")
        expect(row(page, answered).locator(".practiceStatus")).to_have_text(done_label)
        expect(row(page, unanswered).locator(".practiceStatus")).to_have_text(new_label)
        selector.select_option("new")
        expect(row(page, unanswered)).to_be_visible()
        expect(row(page, answered)).to_have_count(0)
        selector.select_option("done")
        expect(row(page, answered)).to_be_visible()
        expect(row(page, unanswered)).to_have_count(0)
    selector.select_option("all")


def prepare_questions(page):
    page.locator("#library-part1").click()
    page.locator("#topicsView").click()
    topic = page.locator("#libraryList > li").filter(has=page.get_by_role("heading", name="Cooking", exact=True))
    topic.get_by_role("button", name="Prepare this topic").click()
    choose_question_view(page)
    selector = page.locator("#practice-filter")
    assert selector.locator("option").count() == 4
    selector.select_option("prepared")
    for text in (SHORT, PAUSED):
        expect(row(page, text).locator(".practiceStatus")).to_have_text("Prepared · no mock yet")
    page.locator("#topicsView").click()
    topic.get_by_role("button", name="Clear topic preparation").click()
    expect(topic).to_have_count(0)
    selector.select_option("all")
    page.locator("#library-part2").click()
    # A failed write leaves the previous state visible until a retry succeeds.
    def refuse_once(route):
        if "prepared" in route.request.post_data_json:
            route.fulfill(status=500, json={"ok":False})
        else:
            route.continue_()
    page.route("**/api/practice-history", refuse_once)
    row(page,CUE).get_by_role("button",name="Mark as prepared").click()
    expect(page.locator("#practice-warning")).to_contain_text("could not be saved")
    expect(row(page,CUE).locator(".practiceStatus")).to_have_text("Not practised")
    page.unroute("**/api/practice-history", refuse_once)
    page.locator("#practice-retry").click()
    expect(row(page,CUE).locator(".practiceStatus")).to_have_text("Prepared · no mock yet")
    page.reload()
    page.locator("#library-part2").click()
    expect(row(page,CUE).locator(".practiceStatus")).to_have_text("Prepared · no mock yet")


def check_file_preparation(browser):
    page = browser.new_page(locale="en-AU")
    try:
        page.route("**/studio-bank.js*", lambda route: route.fulfill(content_type="text/javascript",
                   body="const BANK = " + json.dumps(BANK) + ";"))
        page.goto((ROOT / "IELTS Speaking.html").as_uri())
        page.locator("#language").select_option("en")
        page.locator("#library-part2").click()
        row(page,CUE).get_by_role("button", name="Mark as prepared").click()
        expect(row(page,CUE).locator(".practiceStatus")).to_have_text("Prepared · no mock yet")
        page.reload()
        page.locator("#library-part2").click()
        row(page,CUE).get_by_role("button", name="Clear preparation").click()
        expect(row(page,CUE).locator(".practiceStatus")).to_have_text("Not practised")
    finally:
        page.close()


def run():
    channel = os.environ.get("IELTS_BROWSER", "chrome")
    with TemporaryDirectory() as temp, sync_playwright() as playwright:
        home = Path(temp)
        bank_dir = home / "bank"
        bank_dir.mkdir()
        (bank_dir / "studio-2026-09.json").write_text(json.dumps(BANK), encoding="utf-8")
        # Make the development server use this bank alone, including on the second port.
        empty_recall = {"season": "2026-09", "updated": "", "wording": "", "reports": {},
                        "part1": [], "cards": []}
        (bank_dir / "recall-2026-09.json").write_text(json.dumps(empty_recall), encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if not k.startswith(("IELTS_", "SPEAKING_WORKBENCH_", "OPENAI_"))}
        env.update(HOME=temp, USERPROFILE=temp, LOCALAPPDATA=temp, APPDATA=temp,
                   SPEAKING_WORKBENCH_BANK_DIR=str(bank_dir), SPEAKING_WORKBENCH_RECORDINGS_DIR=str(home / "recordings"))
        with server(env) as first_url:
            browser = playwright.chromium.launch(channel=channel, env=env)
            try:
                page = open_page(browser, first_url, "en-AU")
                prepare_questions(page)
                exercise(page)
                check_filters(page, "Practised in a mock", "Not practised")
            finally:
                browser.close()
            with server(env) as second_url:
                assert first_url != second_url
                browser = playwright.chromium.launch(channel=channel, env=env)
                try:
                    page = open_page(browser, second_url, "zh-CN")
                    check_filters(page, "已模考", "未练习")
                    check_file_preparation(browser)
                finally:
                    browser.close()
        assert not any((home / "recordings").rglob("*.wav"))


if __name__ == "__main__":
    run()
    print("PASS: preparation, undo, save retry, mock precedence, three filters and standalone file persistence.")
