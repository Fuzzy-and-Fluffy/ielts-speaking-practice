"""Verify local transfer, attribution, transaction refusal and the learner's library controls."""
from copy import deepcopy
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import bank_transfer as transfer
import local_bank
import serve_examiner as server


def run():
    q, cue, point = "What colour is your notebook?", "A <notebook> you drew in", "How you chose it"
    record = {"source":"Test publisher", "region":"", "date":"2026-09", "dateKind":"season",
              "url":"https://example.org/notebooks"}
    row = {"hash":transfer.fingerprint(q), "sources":["src"], "aliases":[transfer.fingerprint(q + " alternative")]}
    index = {"sources":{"src":record}, "entries":[
        {"part":1, "title":"Notebooks", "sources":["src"], "questions":[row]},
        {"part":2, "title":"A notebook", "sources":["src"], "questions":[row],
         "cueHash":transfer.fingerprint(cue), "bulletHashes":[transfer.fingerprint(point)]}]}
    base = {"source":{"season":transfer.SEASON, "name":"My notebook"},
            "part1":[{"topic":"A paper cover", "questions":["What is on its cover?"]}],
            "cards":[{"prompt":"Describe the cover", "discussion":["What makes a cover durable?"]}]}
    catalog = {"season":transfer.SEASON, "sources":{}, "entries":[]}
    headings = {"season":transfer.SEASON, "sources":{"src":record}, "entries":[
        {"part":2, "title":"Earlier cover heading", "aliases":["Describe the cover"], "sources":["src"]}]}
    packet = {"format":transfer.FORMAT, "files":{transfer.BASE:base, transfer.INDEXES[0]:headings, transfer.OVERLAYS[2]:catalog,
              transfer.INDEXES[1]:catalog, transfer.LINKS:[]}}
    with TemporaryDirectory() as folder:
        root = Path(folder)
        lookup = root / "index.json"
        lookup.write_text(json.dumps(index), encoding="utf-8")
        token = "isolated-bank-test"
        with patch.object(transfer, "FINGERPRINTS", lookup), patch.dict(os.environ,
                LOCALAPPDATA=str(root / "profile"), SPEAKING_WORKBENCH_BANK_DIR=str(root / "bank"),
                SPEAKING_WORKBENCH_RECORDINGS_DIR=str(root / "audio"),
                IELTS_DESKTOP_TOKEN=token), \
                server.LocalServer(("127.0.0.1", 0), server.ExaminerHandler) as httpd, sync_playwright() as pw:
            Thread(target=httpd.serve_forever, daemon=True).start()
            browser = pw.chromium.launch(channel=os.environ.get("IELTS_BROWSER", "chrome"))
            try:
                page = browser.new_page(locale="en-AU", extra_http_headers={"X-IELTS-Desktop":token})
                page.on("dialog", lambda dialog: dialog.accept())
                page.goto(f"http://localhost:{httpd.server_port}")
                page.locator("#language").select_option("en")
                page.locator("#localBankTitle").click()
                status = page.locator("#bankImportMessage")
                choose = page.locator("#bankJsonFiles")
                def upload(data, name):
                    choose.set_input_files({"name":name, "mimeType":"application/json", "buffer":json.dumps(data).encode()})
                upload(packet, "fixture.speaking-bank.json")
                expect(status).to_contain_text("1 short-answer topics and 1 long-turn entries")
                saved = local_bank.load_catalogue()
                assert saved["part1"][0]["questions"] == base["part1"][0]["questions"]
                broken = deepcopy(base)
                broken["source"]["url"] = "file:///season/index"
                upload(broken, transfer.BASE)
                expect(status).to_contain_text("Check the September")
                assert local_bank.load_catalogue() == saved
                bad = deepcopy(base)
                bad["part1"][0]["questions"] = "wrong type"
                try:
                    transfer.update(local_bank.bank_directory(), ROOT, {"files":{transfer.BASE:bad}})
                except ValueError:
                    pass
                else:
                    raise AssertionError("A malformed question list must fail")
                assert local_bank.load_catalogue() == saved
                lines = page.locator("#bankPastedLines")
                lines.fill("1) " + q + "\n" + q.lower() + "\nUnknown sample line")
                page.locator("#bankMatch").click()
                expect(status).to_contain_text("1 distinct questions matched, 1 added, 1 unmatched")
                page.locator("#bankMatch").click()
                expect(status).to_contain_text("1 distinct questions matched, 0 added")
                page.locator("#bankTextFile").set_input_files({"name":"more.txt", "mimeType":"text/plain",
                                                              "buffer":(point + "\n" + cue).encode()})
                expect(lines).to_have_value(point + "\n" + cue)
                page.locator("#bankMatch").click()
                expect(status).to_contain_text("2 distinct questions matched, 2 added")
                with page.expect_navigation(wait_until="load"):
                    page.locator("#bankApply").click()
                bank = page.evaluate("BANK")
                group = next(r for r in bank["part1"] if r["topic"] == "Notebooks")
                card = next(r for r in bank["cards"] if r["prompt"] == cue)
                assert group["questions"] == card["discussion"] == [q]
                assert card["bullets"] == [point] and card["questionEvidence"][q] == [record]
                page.locator("#library-part2").click()
                expect(page.locator("#libraryList")).to_contain_text(cue)
                assert not page.locator("notebook").count() and local_bank.load_catalogue() == bank
                previous = page.evaluate("""async () => (await fetch("/api/practice-history", {method:"POST",
                    headers:{"Content-Type":"application/json"}, body:JSON.stringify({part:2,
                    texts:["Earlier cover heading"], prepared:true})})).json()""")
                assert previous["ok"]
                page.reload()
                page.locator("#library-part2").click()
                page.locator("#practice-filter").select_option("prepared")
                expect(page.locator("#libraryList")).to_contain_text("Describe the cover")
                page.locator("#libraryList").get_by_role("button", name="Clear preparation").click()
                expect(page.locator("#libraryList > li")).to_have_count(0)
                receipt = page.evaluate("""async () => (await fetch("/api/practice-history", {method:"POST",
                    headers:{"Content-Type":"application/json"},body:JSON.stringify({part:2,text:"Earlier cover heading"})})).json()""")
                assert receipt["ok"]
                page.reload()
                page.locator("#library-part2").click()
                page.locator("#practice-filter").select_option("done")
                expect(page.locator("#libraryList")).to_contain_text("Describe the cover")
                exported, source = transfer.portable_package(local_bank.bank_directory(), ROOT)
                assert source == bank and set(exported["lines"]) == {point, cue, q}
                destination = root / "another edition"
                transfer.update(destination, ROOT, exported)
                assert transfer.compose(destination, ROOT, transfer.saved_state(destination)) == bank
                # An explicitly selected legacy offline collection still round-trips.
                offline = root / "offline"
                subset = {name:transfer.read_json(ROOT / name) for name in
                          (*transfer.INDEXES, transfer.RECALL, transfer.OVERLAP)}
                transfer.update(offline, ROOT, {"format":transfer.FORMAT, "files":subset})
                transfer.update(offline, ROOT, {"text":q}, paste=True)
                another, starter = transfer.portable_package(offline, ROOT)
                assert transfer.BASE not in another["files"] and another["lines"] == [q]
                transfer.update(destination, ROOT, another)
                assert transfer.compose(destination, ROOT, transfer.saved_state(destination)) == starter
                transfer.update(destination, ROOT, {"files":{transfer.BASE:base}}, activate_studio=True)
                active = transfer.compose(destination, ROOT, transfer.saved_state(destination))
                assert active["source"] == base["source"] and transfer.saved_state(destination)["lines"] == [q]
                page.locator("#localBankTitle").click()
                upload(packet, "fixture.speaking-bank.json")
                expect(status).to_contain_text("1 short-answer topics and 1 long-turn entries")
                assert local_bank.load_catalogue() == saved
            finally:
                browser.close()
                httpd.shutdown()
    print("PASS: personal package, paste, TXT, attribution, rollback, restart, export round-trip and offline Studio opt-in.")


if __name__ == "__main__":
    run()
