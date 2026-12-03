"""Verify the examiner's Part 1 pacing cues using a simulated clock and no mic."""
import os
import re
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


bundle = Path(__file__).resolve().parents[1] / "IELTS Speaking.html"
entry = os.environ.get("IELTS_ENTRY_URL", bundle.as_uri())
with sync_playwright() as pw:
    browser = pw.chromium.launch(channel=os.environ.get("IELTS_BROWSER", "msedge"))
    page = browser.new_page(locale="en-AU")
    page.clock.install(time="2025-01-01T00:00:00Z")
    page.clock.pause_at("2025-01-01T00:01:00Z")
    page.goto(entry)
    page.locator("#language").select_option("en")
    page.locator("#tab-mock").click()
    get = page.locator
    expect(get("#questionPace")).to_be_hidden()
    topics = get("#summaryTopics .summaryText").all_text_contents()
    assert len(topics) == len(set(topics)) == 3
    get("#toggle").click()
    page.clock.fast_forward(35_000)
    expect(get("#clock")).to_have_text("+00:05", timeout=1500)
    expect(get("#status")).to_have_text("Overtime")
    get("#toggle").click()
    page.clock.fast_forward(45_000)
    expect(get("#clock")).to_have_text("+00:05")
    get("#toggle").click()
    page.clock.fast_forward(2000)
    expect(get("#clock")).to_have_text("+00:07")
    get("#advance").click()
    expect(get("#questionPace")).to_be_visible()
    expect(get("#paceClock")).to_have_text("00:30")
    expect(get("#paceCue")).to_be_hidden()
    first_question = get("#words .lead").inner_text()

    page.clock.fast_forward(10_000)
    expect(get("#paceClock")).to_have_text("00:20")
    get("#toggle").click()
    section_remaining = get("#clock").inner_text()
    page.clock.fast_forward(40_000)
    expect(get("#clock")).to_have_text(section_remaining)
    expect(get("#paceClock")).to_have_text("00:20")
    expect(get("#paceCue")).to_be_hidden()
    get("#toggle").click()
    page.clock.fast_forward(21_000)
    expect(get("#paceCue")).to_be_visible()
    expect(get("#paceClock")).to_have_text("+00:01")
    expect(get("#paceLabel")).to_have_text("Question overtime")
    expect(get("#paceScript")).to_contain_text(re.compile(r"thank you|let[’']s|move on", re.I))
    expect(get("#words .lead")).to_have_text(first_question)
    expect(get("#clock")).not_to_have_text(section_remaining)

    get("#nextQ").click()
    expect(get("#paceClock")).to_have_text("00:30")
    expect(get("#paceCue")).to_be_hidden()
    expect(get("#words .lead")).not_to_have_text(first_question)
    page.clock.fast_forward(9_000)
    get("#prevQ").click()
    expect(get("#words .lead")).to_have_text(first_question)
    expect(get("#paceClock")).to_have_text("00:30")
    expect(get("#paceCue")).to_be_hidden()
    for topic in topics[1:]:
        get("#skipTopic").click()
        expect(get("#readLabel")).to_contain_text(topic)
        expect(get("#words")).to_contain_text(re.compile(re.escape(topic), re.I))
        expect(get("#words")).to_contain_text(re.compile(r"talk about|move on to", re.I))
        expect(get("#paceClock")).to_have_text("00:30")
    get("#skipTopic").click()
    expect(get("#stageTitle")).to_have_text("Introduce the cue card")
    expect(get("#questionPace")).to_be_hidden()
    print("PASS: Part 1 soft cue, pause/resume, manual question changes, topic transitions, and Part 2 entry.")
    browser.close()
