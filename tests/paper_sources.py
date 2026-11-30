"""Exercise source unions, topic-level corroboration and the three-part question library."""
import json
import os
from contextlib import nullcontext

from playwright.sync_api import expect, sync_playwright

from seasonal_bank import local_server


def choose(page, *publishers, region="all"):
    page.locator("#pool-summary").click()
    choices = page.locator("#publisherOptions input[value]")
    names = choices.evaluate_all("nodes => nodes.map(input => input.value)")
    assert set(publishers) <= set(names), (publishers, names)
    page.locator("#pool-none").click()
    for name in publishers:
        choices.nth(names.index(name)).check()
    page.locator("#region-summary").click()
    if region == "all":
        page.locator("#region-all").click()
    else:
        page.locator("#region-none").click()
        for city in (region,) if isinstance(region, str) else region:
            page.locator(f'#regionOptions input[value="{city}"]').check()
    page.locator("#region-summary").click()


def titles(page, part):
    page.locator(f"#library-part{part}").click()
    return page.locator("#libraryList .libraryTitle").all_text_contents()


def check_real_bank(browser, url):
    page = browser.new_page(locale="zh-CN", viewport={"width": 390, "height": 844})
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(url)
    expect(page.locator("#questionLibrary")).to_be_visible()
    expect(page.locator("#mockPanel")).to_be_hidden()
    pool_summary = page.locator("#pool-summary")
    region = page.locator("#region-summary")
    expect(pool_summary).to_contain_text("全部来源")
    expect(region).to_contain_text("全部地区")
    expect(page.locator("#pool-none")).to_be_hidden()
    expect(page.locator("#region-none")).to_be_hidden()
    pool_summary.focus()
    page.keyboard.press("Enter")
    expect(page.locator("#pool-all")).to_be_visible()
    assert page.locator("#publisherOptions input:not(:checked)").count() == 0
    region.click()
    expect(page.locator("#pool-all")).to_be_hidden()
    expect(page.locator("#region-all")).to_be_visible()
    assert page.locator("#regionOptions input:not(:checked)").count() == 0
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.locator("#region-none").focus()
    page.keyboard.press("Escape")
    expect(region).to_be_focused()
    expect(page.locator("#region-all")).to_be_hidden()
    pool_summary.click()
    page.locator("#headline").click()
    expect(page.locator("#pool-all")).to_be_hidden()
    publishers = page.locator("#publisherOptions input[value]").evaluate_all("nodes => nodes.map(input => input.value)")
    assert {"Speaking Studio", "Joe Speaking", "Zip IELTS", "ShiShi AP Center", "Guangzhou Global Education"} <= set(publishers)
    assert len(publishers) == len(set(publishers))
    if "小红书" in publishers:
        assert page.locator('#publisherOptions input[value="小红书"]').count() == 1
        assert not any(s.startswith("小红书考生回忆") for s in publishers)
    followups = titles(page, 3)
    expected = page.evaluate("""[...new Set(BANK.cards.flatMap(card =>
        card.discussion.map(q => QuestionCatalog.textKey(q))))]""")
    keys = page.evaluate("texts => texts.map(QuestionCatalog.textKey)", followups)
    assert sorted(keys) == sorted(expected)
    choose(page, "Guangzhou Global Education")
    page.locator("#tab-mock").click()
    expect(page.locator("#mockPanel")).to_be_visible()
    assert page.evaluate("paper.pools") == ["Guangzhou Global Education"]
    preview = page.locator("#paperPreview")
    assert not preview.evaluate("el => el.open")
    assert preview.bounding_box()["height"] < 100
    preview.locator(":scope > summary").click()
    expect(page.locator("#summaryDiscussion")).to_be_visible()
    for pool in ("Speaking Studio", "Guangzhou Global Education"):
        choose(page, pool)
        page.locator("#generate").click()
        assert page.evaluate("""pool => paper.questions.every(q => QuestionCatalog.allowsQuestion(
            paper.topics.find(topic => topic.topic === q.topic), q.text, [pool])) &&
            QuestionCatalog.matches(paper.card, [pool]) &&
            paper.card.discussion.every(q => QuestionCatalog.allowsQuestion(paper.card, q, [pool]))""", pool)
        assert page.locator("#summaryTopics .summaryText").all_text_contents() == page.evaluate("paper.topics.map(t => t.topic)")
        expect(page.locator("#summaryCue .summaryText")).to_have_text(page.evaluate("paper.card.prompt"))
        assert page.locator("#summaryDiscussion li").all_text_contents() == page.evaluate("paper.card.discussion")
    page.locator("#toggle").click()
    old_paper = page.evaluate("JSON.stringify(paper)")
    old_deadline = page.evaluate("deadline")
    page.locator("#tab-library").click()
    choose(page, "Speaking Studio", "Guangzhou Global Education")
    page.locator("#tab-mock").click()
    assert page.evaluate("JSON.stringify(paper)") == old_paper
    assert page.evaluate("deadline") == old_deadline and old_deadline is not None
    page.once("dialog", lambda dialog: dialog.dismiss())
    page.locator("#generate").click()
    assert page.evaluate("JSON.stringify(paper)") == old_paper
    choose(page)
    expect(page.locator("#generate")).to_be_disabled()
    choose(page, "Speaking Studio", region="guangzhou")
    expect(page.locator("#sourceAvailability")).to_contain_text("暂无题目")
    expect(page.locator("#generate")).to_be_disabled()
    region.click()
    page.locator("#region-all").click()
    pool_summary.click()
    page.locator("#pool-all").click()
    pool_summary.click()
    expect(page.locator("#generate")).to_be_enabled()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert not errors, errors
    page.close()


def check_fixture(browser, url):
    # The two sites on one date are separate observations. Reposts from one site are one observation.
    first = {"source": "Report A", "region": "Guangzhou, mainland China (BC)",
             "date": "2026-11-15", "dateKind": "exam", "url": "https://example.org/original"}
    reprint = {**first, "url": "https://example.org/mirror"}
    other_site = {**first, "region": "Guangzhou, mainland China (IDP)"}
    publication = {"source": "Report B", "region": "Mainland China", "date": "2026-11-17",
                   "dateKind": "published", "url": "https://example.org/b"}
    music = {"topic": "Music", "questions": ["When do you listen to music?", "What do you like?"],
             "pools": ["studio"], "evidence": [first, reprint, other_site, publication]}
    music["questionEvidence"] = {text: [first] for text in music["questions"]}
    north = {**first, "source": "Report North", "region": "Zhengzhou, mainland China (BC)"}
    topic = {"evidence": [north], "questionEvidence": {"How big was your school?": [north]}, "topic": "Schools", "questions": ["How big was your school?"], "pools": ["zhengzhou"]}
    singleton = {"topic": "Teachers", "questions": ["Who taught you science?"], "pools": ["studio"]}
    prompt = "Tell me about a building that you visited and explain what interested you about its design."
    card = {"title": "Tell me about a building...", "prompt": prompt, "bullets": ["Where it is"],
            "discussion": ["Why do building styles change?"], "bridge": "buildings", "pools": ["china"],
            "evidence": [first, publication]}
    card["questionEvidence"] = {card["discussion"][0]: [first]}
    bank = {"source": {"name": "Speaking Studio", "season": "2026-09"},
            "part1": [singleton, topic, music], "cards": [card]}
    page = browser.new_page(locale="zh-CN")
    page.route("**/studio-bank.js*", lambda route: route.fulfill(content_type="text/javascript", body="const BANK = " + json.dumps(bank) + ";"))
    page.goto(url)
    assert page.evaluate("QuestionCatalog.counts(BANK.part1[2])") == {"exams": 2, "sources": 2}
    assert page.evaluate("QuestionCatalog.counts(BANK.part1[0])") == {"exams": 0, "sources": 1}
    assert page.evaluate("""() => {
        const one = {topic: "One", evidence: [{source: "One"}]};
        const two = {topic: "Two", evidence: [{source: "One"}, {source: "Two"}]};
        const input = [one, two];
        return QuestionCatalog.rank(input)[0] === two && input[0] === one;
    }""")
    page.locator("#tab-library").click()
    result = titles(page, 1)
    assert result[0] == "Music" and set(result) == {"Schools", "Teachers", "Music"}
    assert page.get_by_text("When do you listen to music?", exact=True).count() > 0
    assert titles(page, 2) == [prompt]
    assert titles(page, 3) == card["discussion"]
    page.locator("#region-summary").click()
    page.locator('#regionOptions input[value="zhengzhou"]').uncheck()
    page.locator("#region-summary").click()
    assert set(titles(page, 1)) == {"Music", "Teachers"}, "Deselecting a city keeps unlocated Studio records"
    choose(page, "Report A", "Report North", region=("guangzhou", "zhengzhou"))
    assert set(titles(page, 1)) == {"Music", "Schools"}
    assert titles(page, 2) == [prompt]
    assert titles(page, 3) == card["discussion"]
    page.locator("#generate").click()
    assert {row["topic"] for row in page.evaluate("paper.questions")} == {"Music", "Schools"}
    assert page.evaluate("paper.card.prompt") == prompt
    page.locator("#tab-library").click()
    choose(page, "Report North", region=("guangzhou", "zhengzhou"))
    assert titles(page, 1) == ["Schools"]
    assert titles(page, 2) == []
    choose(page, "Speaking Studio", "Report A", region="unspecified")
    assert titles(page, 1) == ["Teachers"]
    choose(page, "Report A", "Report North", "Report B", region="mainland")
    assert set(titles(page, 1)) == {"Music", "Schools"}
    page.locator("#region-summary").click()
    page.locator('#regionOptions input[value="zhengzhou"]').uncheck()
    page.locator("#region-summary").click()
    assert titles(page, 1) == ["Music"]
    choose(page, "Report A", region=())
    assert titles(page, 1) == titles(page, 2) == titles(page, 3) == []
    expect(page.locator("#generate")).to_be_disabled()
    expect(page.locator("#region-summary")).to_contain_text("未选择")
    choose(page, "Report B", region="guangzhou")
    assert titles(page, 2) == [], "The city and publisher must belong to the same citation"
    choose(page, "Report B", region="mainland")
    assert titles(page, 2) == [prompt]
    assert titles(page, 3) == [], "Topic corroboration must not promote the follow-up"
    page.locator("#tab-mock").click()
    choose(page, "Speaking Studio", "Report A")
    page.locator("#tab-library").click()
    result = titles(page, 1)
    assert result == ["Music", "Teachers"], result
    page.locator("#tab-mock").click()
    choose(page, "Report A")
    page.locator("#generate").click()
    expect(page.locator("#summaryTopics")).to_contain_text("Music")
    expect(page.locator("#summaryCue .summaryText")).to_have_text(prompt)
    page.locator("#paperPreview > summary").click()
    details = page.locator("#summaryCue details")
    details.locator("summary").click()
    expect(details).to_contain_text("考试日期")
    expect(details).to_contain_text("发布日期")
    expect(details.locator('a[href="https://example.org/original"]')).to_be_visible()
    page.locator("#toggle").click()
    for _ in range(6):
        page.locator("#advance").click()
    expect(page.locator("#readLabel")).to_contain_text(prompt)
    choose(page, "Report North", region="zhengzhou")
    page.once("dialog", lambda dialog: dialog.accept())
    page.locator("#generate").click()
    expect(page.locator("#summaryTopics")).to_contain_text("Schools")
    expect(page.locator("#paperAvailability")).to_contain_text("Part 2")
    expect(page.locator("#toggle")).to_be_hidden()
    page.close()
    check_manual(browser, url, bank)


def check_cross_card_sources(browser, url):
    a = {"source": "Source A", "region": "Guangzhou, mainland China"}
    b = {"source": "Source B", "region": "Zhengzhou, mainland China"}
    def card(title, question, origin, child):
        return {"prompt": title, "bullets": [], "discussion": [question], "evidence": [origin],
                "questionEvidence": {question: [child]}}
    bank = {"source": {"season": "2026-09"}, "part1": [], "cards": [
        card("Card A", "Question B?", a, b), card("Card B", "Question A?", b, a)]}
    page = browser.new_page(locale="zh-CN")
    page.route("**/studio-bank.js*", lambda route: route.fulfill(
        content_type="text/javascript", body="const BANK = " + json.dumps(bank) + ";"))
    page.goto(url)
    choose(page, "Source B", region="zhengzhou")
    assert titles(page, 2) == ["Card B"]
    assert titles(page, 3) == ["Question B?"]
    note = page.locator("#sourceAvailability")
    expect(note).to_contain_text("手动勾选这些追问")
    expect(note).not_to_contain_text("暂缺 Part 1、Part 3")
    expect(page.locator("#libraryList .libraryParent")).to_contain_text("Card A")
    page.locator("#generate").click()
    assert page.evaluate("paper.card.prompt") == "Card B"
    assert page.evaluate("discussionQuestions()") == []
    page.locator("#tab-library").click()
    page.get_by_role("checkbox", name="Question B?", exact=True).check()
    page.locator("#buildPicked").click()
    assert page.evaluate("discussionQuestions()") == ["Question B?"]
    assert page.evaluate("paper.card") is None
    page.close()


def check_manual(browser, url, bank):
    music = bank["part1"][2]
    first, mirror, second, publication = music["evidence"]
    practice = {**first, "dateKind": "practice", "wording": "adapted"}
    q1, q2 = music["questions"]
    music["questionEvidence"] = {q1: [publication], q2: [first, practice, mirror, second]}
    card = bank["cards"][0]
    shared = card["discussion"][0]
    studio_record = {"source": "Speaking Studio", "dateKind": "season"}
    music["questions"].append("Which instrument would you study?")
    music["questionEvidence"][music["questions"][-1]] = [studio_record]
    card["questionEvidence"] = {shared: [practice]}
    extra = {"prompt": "A place to read", "bullets": [], "pools": ["studio"], "evidence": [studio_record],
             "discussion": ["Who uses libraries?", shared],
             "questionEvidence": {"Who uses libraries?": [studio_record], shared: [first, mirror]}}
    bank["cards"].append(extra)
    bank["part1"].append({"topic": "Lost books", "questions": [], "pools": ["china"], "evidence": [publication]})
    page = browser.new_page(locale="zh-CN", viewport={"width":390, "height":844})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.route("**/studio-bank.js*", lambda route: route.fulfill(
        content_type="text/javascript", body="const BANK = " + json.dumps(bank) + ";"))
    page.goto(url)
    select = lambda text: page.locator("#libraryList").get_by_role("checkbox", name=text, exact=True)
    page.locator("#questionsView").click()
    assert page.locator(".libraryTitle").first.inner_text() == q2
    select(q2).check()
    page.locator("#library-part2").click()
    select(extra["prompt"]).check()
    select(card["prompt"]).check()
    assert not select(extra["prompt"]).is_checked()
    page.locator("#library-part3").click()
    rows = page.locator("#libraryList > li")
    assert rows.count() == 2 and rows.first.locator(".libraryTitle").inner_text() == shared
    expect(rows.first.locator(".libraryCount")).to_have_text("1 个收录来源")
    expect(rows.first.locator(".libraryParent")).to_have_count(2)
    select(shared).check()
    select("Who uses libraries?").check()
    page.locator("#buildPicked").click()
    assert page.evaluate("paper.questions.map(q => q.text)") == [q2]
    assert page.evaluate("paper.card.prompt") == card["prompt"]
    assert page.evaluate("discussionQuestions()") == [shared, "Who uses libraries?"]
    expect(page.locator("#summaryTopics")).to_contain_text(q2)
    expect(page.locator("#summaryDiscussion")).to_contain_text(extra["prompt"])
    assert q1 not in page.evaluate("paperText()")
    page.locator("#toggle").click()
    page.locator("#advance").click()
    expect(page.locator("#words .lead")).to_have_text(q2)
    for _ in range(5):
        page.locator("#advance").click()
    expect(page.locator("#readLabel")).to_contain_text(card["prompt"])
    expect(page.locator("#words .lead")).to_have_text(shared)
    page.locator("#nextQ").click()
    expect(page.locator("#readLabel")).to_contain_text(extra["prompt"])
    expect(page.locator("#words .lead")).to_have_text("Who uses libraries?")
    old = page.evaluate("JSON.stringify(paper)")
    page.locator("#tab-library").click()
    page.locator("#clearPicked").click()
    page.locator("#library-part1").click()
    page.locator("#topicsView").click()
    select("Lost books").check()
    page.once("dialog", lambda dialog: dialog.dismiss())
    page.locator("#buildPicked").click()
    assert page.evaluate("JSON.stringify(paper)") == old
    page.evaluate("window.priorLive = Recorder.liveSeconds; Recorder.liveSeconds = () => 2")
    alerts = []
    def reject_replacement(dialog):
        alerts.append(dialog.type)
        dialog.accept()
    page.once("dialog", reject_replacement)
    page.locator("#buildPicked").click()
    assert alerts == ["alert"] and page.evaluate("JSON.stringify(paper)") == old
    page.evaluate("Recorder.liveSeconds = priorLive")
    page.once("dialog", lambda dialog: dialog.accept())
    page.locator("#buildPicked").click()
    page.locator("#toggle").click()
    page.locator("#advance").click()
    expect(page.locator("#words .lead")).to_have_text("Lost books")
    page.locator("#advance").click()
    expect(page.locator("#stageTitle")).to_have_text("结束语")
    page.locator("#tab-library").click()
    page.locator("#clearPicked").click()
    page.locator("#library-part3").click()
    choose(page, "Speaking Studio")
    assert not select(shared).count() and select("Who uses libraries?").is_visible()
    select("Who uses libraries?").check()
    page.once("dialog", lambda dialog: dialog.accept())
    page.locator("#buildPicked").click()
    page.locator("#toggle").click()
    page.locator("#advance").click()
    expect(page.locator("#words .lead")).to_have_text("Who uses libraries?")
    expect(page.locator("#previewPart2")).to_be_hidden()
    page.once("dialog", lambda dialog: dialog.accept())
    page.locator("#generate").click()
    assert page.evaluate("paper.questions.filter(q => q.topic === 'Music').map(q => q.text)") == [music["questions"][-1]]
    assert page.evaluate("paper.card.discussion") == ["Who uses libraries?"]
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert not errors, errors
    page.close()


if __name__ == "__main__":
    entry = os.environ.get("IELTS_ENTRY_URL")
    with (nullcontext(entry) if entry else local_server()) as url, sync_playwright() as pw:
        browser = pw.chromium.launch(channel=os.environ.get("IELTS_BROWSER", "chrome"))
        try:
            check_real_bank(browser, url)
            check_fixture(browser, url)
            check_cross_card_sources(browser, url)
        finally:
            browser.close()
    print("PASS: multi-source draws, full ranked library, site deduplication, dated evidence, partial pools and active paper protection.")
