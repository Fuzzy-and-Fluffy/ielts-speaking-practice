"""Exercise mock-only state unions, source and region intersections, missing parts and retry."""
import json
import os
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[1]
SOUTH = {"source":"Source A","region":"Guangzhou, mainland China","url":"https://example.org/a"}
NORTH = {"source":"Source B","region":"Zhengzhou, mainland China","url":"https://example.org/b"}
BANK = {
    "source":{"season":"2026-09","name":"Test"},
    "part1":[{"topic":"Near home","questions":["A new short?"],"evidence":[SOUTH]},
             {"topic":"Travel","questions":["A prepared short?","A done short?"],"evidence":[NORTH]}],
    "cards":[{"prompt":"A new cue","bullets":["Where"],"discussion":["A done follow-up?"],"evidence":[SOUTH]},
             {"prompt":"A prepared cue","bullets":["Why"],"discussion":["A prepared follow-up?"],"evidence":[NORTH]}],
}
for row in BANK["part1"] + BANK["cards"]:
    row["questionEvidence"] = {q:row["evidence"] for q in row.get("questions", row.get("discussion", []))}
DONE = [{"part":1,"text":"A done short?"},{"part":3,"text":"A done follow-up?"}]
PREPARED = [{"part":1,"text":"A prepared short?"},{"part":2,"text":"A prepared cue"},
            {"part":3,"text":"A prepared follow-up?"}]


def run():
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel=os.environ.get("IELTS_BROWSER","chrome"))
        healthy = True
        def page_with_history():
            page = browser.new_page(locale="en-AU")
            def serve(route):
                path = urlsplit(route.request.url).path
                if path == "/":
                    return route.fulfill(content_type="text/html; charset=utf-8", body=(ROOT/"IELTS Speaking.html").read_bytes())
                if path == "/studio-bank.js":
                    return route.fulfill(content_type="text/javascript", body="const BANK="+json.dumps(BANK)+";")
                if path == "/api/practice-history":
                    return route.fulfill(status=200 if healthy else 503, json={"ok":healthy,"items":DONE,"prepared":PREPARED})
                return route.fulfill(json={"ok":True,"items":[]})
            page.route("**/*",serve)
            page.goto("http://localhost:8767/#mock")
            page.locator("#mockScope > summary").click()
            return page
        try:
            page=page_with_history()
            select=lambda state:page.locator(f'#mockScopeOptions input[value="{state}"]')
            assert all(select(v).is_checked() for v in ("new","prepared","done"))
            page.wait_for_function("PracticeProgress.status(2,'A prepared cue')==='prepared'")
            select("new").uncheck()
            assert set(page.evaluate("paper.questions.map(row=>row.text)"))=={"A done short?","A prepared short?"}
            assert page.evaluate("paper.card.prompt")=="A prepared cue"
            select("prepared").uncheck()
            select("done").uncheck()
            expect(page.locator("#generate")).to_be_disabled()
            expect(page.locator("#sourceAvailability")).to_contain_text("Select at least one")
            expect(page.locator("#toggle")).to_be_hidden()
            select("done").check()
            page.locator("#paperFilter > summary").click()
            page.locator("#pool-none").click()
            page.get_by_role("checkbox",name="Source A",exact=True).check()
            page.locator("#regionFilter > summary").click()
            page.locator("#region-none").click()
            page.get_by_role("checkbox",name="Guangzhou",exact=True).check()
            page.locator("#regionFilter > summary").click()
            page.locator("#generate").click()
            assert page.evaluate("[paper.questions.length,paper.card,discussionQuestions()]")==[0,None,["A done follow-up?"]]
            expect(page.locator("#paperAvailability")).to_contain_text("Part 1, Part 2")
            page.locator("#toggle").click()
            page.locator("#advance").click()
            expect(page.locator("#words")).to_contain_text("A done follow-up?")
            page.evaluate("window.runningScopePaper=paper")
            page.locator("#mockScope > summary").click()
            select("prepared").check()
            assert page.evaluate("paper===runningScopePaper && stage===6")
            page.close()
            healthy=False
            page=page_with_history()
            select("prepared").uncheck()
            select("done").uncheck()
            expect(page.locator("#generate")).to_be_disabled()
            expect(page.locator("#mockScopeRetry")).to_be_visible()
            healthy=True
            page.locator("#mockScopeRetry").click()
            expect(page.locator("#generate")).to_be_enabled()
            assert page.evaluate("paper.questions.map(row=>row.text)")==["A new short?"]
        finally:
            browser.close()
    print("PASS: state union, orthogonal source/region limits, Part 3 alone, empty selection, unknown history retry and active-paper preservation.")


if __name__ == "__main__":
    run()
