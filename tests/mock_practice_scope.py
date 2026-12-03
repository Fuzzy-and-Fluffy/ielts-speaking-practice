"""Exercise preferred mock states and supplement counts in the real browser UI."""
import json
import os
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[1]
SOUTH = {"source":"Source A","region":"Guangzhou, mainland China","url":"https://example.org/a"}
NORTH = {"source":"Source B","region":"Zhengzhou, mainland China","url":"https://example.org/b"}


def topic(name, questions, evidence=SOUTH):
    return {"topic":name, "questions":questions, "evidence":[evidence],
            "questionEvidence":{text:[evidence] for text in questions}}


def card(name, followups, evidence=SOUTH):
    return {"prompt":name, "bullets":["Explain why"], "discussion":followups, "evidence":[evidence],
            "questionEvidence":{text:[evidence] for text in followups}}


def bank(topics, cards):
    return {"source":{"season":"2026-09","name":"Test"}, "part1":topics, "cards":cards}


BANK = bank([topic("Near home", ["A new short?"]), topic("Travel", ["A prepared short?","A done short?"], NORTH)],
            [card("A new cue", ["A done follow-up?","A done follow-up!","A new cue!"]),
             card("A prepared cue", ["A prepared follow-up?"], NORTH)])
DONE = [{"part":1,"text":"A done short?"},{"part":3,"text":"A done follow-up?"}]
PREPARED = [{"part":1,"text":"A prepared short?"},{"part":2,"text":"A prepared cue"},
            {"part":3,"text":"A prepared follow-up?"}]


def run():
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel=os.environ.get("IELTS_BROWSER","chrome"))
        healthy = True

        def page_with_history(data=BANK, done=DONE, prepared=PREPARED):
            page = browser.new_page(locale="en-AU")
            def serve(route):
                path = urlsplit(route.request.url).path
                if path == "/":
                    return route.fulfill(content_type="text/html; charset=utf-8", body=(ROOT/"IELTS Speaking.html").read_bytes())
                if path == "/studio-bank.js":
                    return route.fulfill(content_type="text/javascript", body="const BANK="+json.dumps(data)+";")
                if path == "/api/practice-history":
                    return route.fulfill(status=200 if healthy else 503, json={"ok":healthy,"items":done,"prepared":prepared})
                return route.fulfill(json={"ok":True,"items":[]})
            page.route("**/*",serve)
            page.goto("http://localhost:8767/#mock")
            page.locator("#language").select_option("en")
            page.locator("#mockScope > summary").click()
            return page

        def select(state):
            return page.locator(f'#mockScopeOptions input[value="{state}"]')

        def supplement(number):
            assert page.evaluate("paper.supplementCount") == number
            expect(page.locator("#paperAvailability")).to_contain_text(f"Randomly added: {number}.")

        try:
            page = page_with_history()
            assert all(select(v).is_checked() for v in ("new","prepared","done"))
            page.wait_for_function("PracticeProgress.status(2,'A prepared cue')==='prepared'")
            select("new").uncheck()
            assert set(page.evaluate("paper.questions.map(row=>row.text)")) == {"A done short?","A prepared short?","A new short?"}
            assert page.evaluate("paper.card.prompt") == "A prepared cue"
            supplement(1)
            select("prepared").uncheck()
            assert page.evaluate("paper.card.prompt") == "A new cue"
            assert page.evaluate("discussionQuestions().map(QuestionCatalog.textKey)") == ["a done follow-up"]
            supplement(3)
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
            assert page.evaluate("[paper.questions.map(row=>row.text),paper.card.prompt,discussionQuestions().map(QuestionCatalog.textKey)]") == [
                ["A new short?"], "A new cue", ["a done follow-up"]]
            supplement(2)
            page.locator("#mockScope > summary").click()
            select("prepared").check()
            select("done").uncheck()
            supplement(3)  # No matches in the chosen source/location: every slot is disclosed as a supplement.
            page.locator("#toggle").click()
            page.locator("#advance").click()
            expect(page.locator("#words")).to_contain_text("A new short?")
            page.evaluate("window.runningScopePaper=paper")
            page.locator("#mockScope > summary").click()
            select("done").check()
            assert page.evaluate("paper===runningScopePaper && stage===1")
            page.close()

            healthy = False
            page = page_with_history()
            select("prepared").uncheck()
            select("done").uncheck()
            expect(page.locator("#generate")).to_be_disabled()
            expect(page.locator("#mockScopeRetry")).to_be_visible()
            assert page.evaluate("[paper.questions.length,paper.card,discussionQuestions()]") == [0,None,[]]
            healthy = True
            page.locator("#mockScopeRetry").click()
            expect(page.locator("#generate")).to_be_enabled()
            assert len(page.evaluate("paper.questions")) == 3
            supplement(3)
            page.close()

            topics = [topic("Sparse", ["Only preferred short?"])]
            for i in range(4):
                topics.append(topic(f"Topic {i}", [f"Question {i}-{j}?" for j in range(4)] + ["Repeated short?"]))
            linked = [card("Other cue", ["Other discussion?"]),
                      card("Matching cue", ["Preferred discussion?","Another discussion?","Final discussion?"])]
            sparse_done = [{"part":1,"text":"Only preferred short?"},{"part":3,"text":"Preferred discussion?"}]
            page = page_with_history(bank(topics,linked), sparse_done, [])
            page.wait_for_function("PracticeProgress.status(3,'Preferred discussion?')==='done'")
            select("new").uncheck()
            select("prepared").uncheck()
            for _ in range(5):
                page.locator("#generate").click()
                shorts = page.evaluate("paper.questions.map(row=>row.text)")
                assert "Only preferred short?" in shorts and len(set(shorts)) == len(shorts) == 9
                assert page.evaluate("paper.card.prompt") == "Matching cue"
                assert set(page.evaluate("discussionQuestions()")) == set(linked[1]["discussion"])
                supplement(11)
            page.close()

            # A preferred cue keeps its slot even when another cue owns a preferred follow-up.
            competing = [{"part":2,"text":"Other cue"},{"part":3,"text":"Preferred discussion?"}]
            page = page_with_history(bank([],linked), [], competing)
            page.wait_for_function("PracticeProgress.status(2,'Other cue')==='prepared'")
            select("new").uncheck()
            select("done").uncheck()
            assert page.evaluate("[paper.card.prompt,discussionQuestions()]") == ["Other cue",["Other discussion?"]]
            supplement(1)
            page.close()


            dense_done = [{"part":1,"text":text} for item in topics[1:4] for text in item["questions"][:3]]
            dense_done.extend([{"part":2,"text":"Matching cue"}] + [{"part":3,"text":text} for text in linked[1]["discussion"]])
            page = page_with_history(bank(topics,linked), dense_done, [])
            page.wait_for_function("PracticeProgress.status(2,'Matching cue')==='done'")
            select("new").uncheck()
            select("prepared").uncheck()
            shorts = page.evaluate("paper.questions.map(row=>row.text)")
            assert set(shorts) == {row["text"] for row in dense_done if row["part"] == 1}
            assert page.evaluate("paper.topics.length") == 3
            assert page.evaluate("paper.card.prompt") == "Matching cue"
            supplement(0)
            page.close()

            # A matching follow-up can still be practised if its parent's source is excluded.
            orphan = card("Different source", ["Local follow-up?"], NORTH)
            orphan["questionEvidence"]["Local follow-up?"] = [SOUTH]
            page = page_with_history(bank([], [orphan]), [{"part":3,"text":"Local follow-up?"}], [])
            page.wait_for_function("PracticeProgress.status(3,'Local follow-up?')==='done'")
            select("new").uncheck()
            select("prepared").uncheck()
            page.locator("#paperFilter > summary").click()
            page.locator("#pool-none").click()
            page.get_by_role("checkbox",name="Source A",exact=True).check()
            page.locator("#generate").click()
            assert page.evaluate("[paper.questions.length,paper.card,discussionQuestions()]") == [0,None,["Local follow-up?"]]
            expect(page.locator("#paperAvailability")).to_contain_text("Part 1, Part 2")
            supplement(0)
        finally:
            browser.close()
    print("PASS: preferred union, full nine distinct shorts, linked cue/discussion, exact counts, source/region bounds, "
          "no matches, no unnecessary fallback, unknown/retry, partial parts and active-paper preservation.")


if __name__ == "__main__":
    run()
