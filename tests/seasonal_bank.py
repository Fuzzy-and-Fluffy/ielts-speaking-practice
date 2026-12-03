"""Verify a private Speaking Studio import and the examiner's actual paper."""
import argparse
from collections import Counter
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[1]
SOURCE_SHA256 = "85359c660fa7baa18c546411e16d6b50617ffa1fcf952b0e019eec556e252914"


def verify_import(source, bank_file):
    source_text = source.read_text(encoding="utf-8")
    assert hashlib.sha256(source_text.encode()).hexdigest() == SOURCE_SHA256, "Unexpected source revision"
    sets = json.loads(source_text.split("window.SEED_SETS = ", 1)[1].strip().removesuffix(";"))
    parts = {s["topic"]: [q["q"] for q in s["questions"]] for s in sets if s["part"] == 1}
    cards = {s["cue"]: (s["bullets"], [q["q"] for q in s["part3"]]) for s in sets if s["part"] == 2}
    assert (len(parts), sum(map(len, parts.values())), len(cards),
            sum(len(qs) for _, qs in cards.values())) == (37, 156, 47, 220)
    bank = json.loads(bank_file.read_bytes())
    assert len(bank["part1"]) == len(parts) and len(bank["cards"]) == len(cards)
    assert {t["topic"]: t["questions"] for t in bank["part1"]} == parts, "Part 1 text/group mismatch"
    assert {c["prompt"]: (c["bullets"], c["discussion"]) for c in bank["cards"]} == cards, "Cue/Part 3 mismatch"
    return parts, cards


@contextmanager
def local_server():
    with tempfile.TemporaryDirectory(prefix="ielts-seasonal-test-") as directory:
        proc = subprocess.Popen([sys.executable, "-B", str(ROOT / "serve_examiner.py"), "--port", "0"],
                                env={**os.environ, "SPEAKING_WORKBENCH_RECORDINGS_DIR": directory},
                                stdout=subprocess.PIPE, text=True)
        try:
            url = proc.stdout.readline().strip()
            assert url.startswith("http://localhost:"), "Isolated examiner failed to start"
            yield url
        finally:
            proc.terminate()
            proc.wait(timeout=10)


def verify_exam(browser, url, expected_bank, supplement):
    parts = {t["topic"]: t["questions"] for t in expected_bank["part1"]}
    cards = {c["prompt"]: (c["bullets"], c["discussion"]) for c in expected_bank["cards"]}
    page = browser.new_page(locale="en-AU")
    try:
        page.goto(url)
        page.locator("#language").select_option("en")
        page.locator("#tab-mock").click()
        get = page.locator
        expect(get("#paperSource")).to_contain_text("2026")
        actual = page.evaluate("BANK")
        assert actual == expected_bank, "Browser bank differs from the installed local catalogue"
        if supplement:
            assert actual["recall"]["reports"] == supplement["reports"]
        assert {t["topic"]: t["questions"] for t in actual["part1"]} == parts
        assert {c["prompt"]: (c["bullets"], c["discussion"]) for c in actual["cards"]} == cards
        if supplement:
            # Exercise the real draw button with a repeatable sequence, including new topics and cards.
            drew_supplement = get("#generate").evaluate("""button => {
                const random = Math.random;
                try {
                    for (let i = 1; i < 256; i++) {
                        Math.random = () => i / 256;
                        button.click();
                        if (paper.card.report && paper.topics.some(topic => topic.report)) return true;
                    }
                    return false;
                } finally {
                    Math.random = random;
                }
            }""")
            assert drew_supplement, "Could not draw a recall-based topic and card"
        else:
            get("#generate").click()
        get("#toggle").click()
        get("#advance").click()
        observed = []
        while True:
            item = get("#words .lead").text_content()
            topic = get("#readLabel").text_content().split(" · ")[1]
            assert item in parts[topic], "Examiner displayed a non-seasonal question"
            observed.append((topic, item))
            if get("#nextQ").is_disabled():
                break
            assert len(observed) < 9, "Question navigation never reached the last short question"
            get("#nextQ").click()
        counts = Counter(t for t, _ in observed)
        assert len(counts) == 3 and all(n == min(3, len(parts[t])) for t, n in counts.items())
        assert len(set(observed)) == len(observed)
        get("#advance").click()
        get("#advance").click()
        cue = get("#words .lead").text_content()
        bullets, discussion = cards[cue]
        assert get("#words li").all_text_contents() == bullets
        for _ in range(3):
            get("#advance").click()
        for i, question in enumerate(discussion):
            assert get("#words .lead").text_content() == question, "Mismatched Part 3 follow-up"
            if i + 1 < len(discussion):
                get("#nextQ").click()
        expect(get("#nextQ")).to_be_disabled()
        exported = page.evaluate("paperText()")
        selected = page.evaluate("[...paper.topics, paper.card].filter(item => item.report)")
        if supplement:
            assert selected and supplement["wording"] in exported
        for item in selected:
            report = supplement["reports"][item["report"]]
            if item.get("evidence"):
                assert all(record["date"] in exported and record["url"] in exported for record in item["evidence"])
            else:
                assert all(report[key] in exported for key in ("region", "period", "url"))
        assert all(line in exported for line in ["2026", cue, *bullets,
                                                   *discussion, *(q for _, q in observed)])
    finally:
        page.close()


def verify_missing(browser, url):
    page = browser.new_page()
    try:
        page.route("**/studio-bank.js*", lambda route: route.abort())
        page.goto(url)
        expect(page.locator("#bankError")).to_be_visible()
        for control in ("#generate", "#toggle"):
            button = page.locator(control)
            assert button.is_disabled() or button.is_hidden(), "Missing data must block the interview"
    finally:
        page.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="Pinned Studio data.js")
    parser.add_argument("--bank", type=Path, required=True, help="Locally installed imported JSON")
    parser.add_argument("--url", help="Also exercise the installed localhost workbench")
    args = parser.parse_args()
    import sys
    sys.path.insert(0, str(ROOT))
    from local_bank import load_catalogue
    parts, cards = verify_import(args.source, args.bank)
    merged = load_catalogue(args.bank)
    # The pinned Studio text wins over a second wording for the same question.
    all_short = {q for topic in merged["part1"] for q in topic["questions"]}
    all_long = {q for card in merged["cards"] for q in card["discussion"]}
    assert all(q in all_short for questions in parts.values() for q in questions)
    assert all(q in all_long for _, questions in cards.values() for q in questions)

    print("PASS: all 156 short questions, 47 cue cards with bullets and 220 linked discussion questions match.")
    local_file = args.bank.with_name("recall-2026-09.json")
    local_extra = json.loads(local_file.read_bytes()) if local_file.is_file() else None
    dev_file = ROOT / "recall-2026-09.json"
    dev_extra = local_extra
    if dev_extra is None and dev_file.is_file():
        dev_extra = json.loads(dev_file.read_bytes())
    with local_server() as isolated, sync_playwright() as pw:
        browser = pw.chromium.launch(channel=os.environ.get("IELTS_BROWSER", "chrome"))
        try:
            for entry in [isolated, (ROOT / "IELTS Speaking.html").as_uri()]:
                verify_exam(browser, entry, merged, dev_extra)
            if args.url:
                verify_exam(browser, args.url, merged, local_extra)
            verify_missing(browser, isolated)
        finally:
            browser.close()
    print("PASS: the examiner drew from the imported bank through all three parts and retained the paper source.")
    print("PASS: missing private bank prevents generation and timing.")
