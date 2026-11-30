"""Exercise the desktop bank's first launch, failed installation, retry and offline reuse."""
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
import local_bank
import bank_transfer
import serve_examiner as server


def run():
    # Fixed test data substitute only for the pinned download and conversion.
    fixture = {"source":{"season":"2026-09"}, "part1":[{"topic":"Test topic", "questions":["Test question?"]}],
               "cards":[{"title":"Test card", "prompt":"Test cue", "bullets":["Test point"],
                         "bridge":"your experience", "discussion":["Test follow-up?"]}]}
    count = 0

    def install_fixture():
        nonlocal count
        count += 1
        if count == 1:
            raise OSError("Simulated network failure")
        local_bank.write_bank(local_bank.bank_directory() / "studio-2026-09.json", fixture)
        bank_transfer.update(local_bank.bank_directory(), ROOT, {"files":{bank_transfer.BASE:fixture}}, activate_studio=True)

    token = "isolated-desktop-fixture"
    with TemporaryDirectory() as temp, patch.dict(os.environ, LOCALAPPDATA=temp, IELTS_DESKTOP_TOKEN=token,
                                                  SPEAKING_WORKBENCH_BANK_DIR=""), \
            patch.object(local_bank, "install", install_fixture), \
            server.LocalServer(("127.0.0.1", 0), server.ExaminerHandler) as httpd, sync_playwright() as pw:
        Thread(target=httpd.serve_forever, daemon=True).start()
        browser = pw.chromium.launch(channel=os.environ.get("IELTS_BROWSER", "chrome"))
        try:
            page = browser.new_page(locale="zh-CN", extra_http_headers={"X-IELTS-Desktop": token})
            page.goto(f"http://localhost:{httpd.server_port}")
            page.locator("#publicBanksTitle").click()
            expect(page.locator("#sourceJoe")).to_be_visible()
            expect(page.locator("#sourceGuangzhou")).to_contain_text("广州")
            install = page.locator("#installBank")
            expect(install).to_be_hidden()
            assert page.evaluate("[BANK.part1.length,BANK.cards.length]") == [53,81]
            assert count == 0 and not local_bank.bank_directory().exists()
            # An explicitly imported earlier offline collection can still opt in.
            files = {name:bank_transfer.read_json(ROOT / name) for name in
                     (*bank_transfer.INDEXES, bank_transfer.RECALL, bank_transfer.OVERLAP)}
            bank_transfer.update(local_bank.bank_directory(), ROOT, {"format":bank_transfer.FORMAT, "files":files})
            page.reload()
            expect(install).to_have_text("导入当季题库")
            install.click()
            expect(page.locator("#bankStatus")).to_contain_text("题库导入失败")
            expect(install).to_be_enabled()
            install.click()
            expect(page.locator("#libraryList")).to_contain_text("Test topic")
            page.locator("#pool-summary").click()
            page.locator("#pool-none").click()
            page.get_by_role("checkbox", name="Speaking Studio", exact=True).check()
            page.locator("#tab-mock").click()
            page.locator("#generate").click()
            expect(page.locator("#paperSummary")).to_contain_text("Test topic")
            expect(page.locator("#bankError")).to_be_hidden()
            page.reload()
            page.locator("#tab-library").click()
            page.locator("#pool-summary").click()
            page.locator("#pool-none").click()
            page.get_by_role("checkbox", name="Speaking Studio", exact=True).check()
            page.locator("#tab-mock").click()
            page.locator("#generate").click()
            expect(page.locator("#paperSummary")).to_contain_text("Test cue")
            assert count == 2
        finally:
            browser.close()
            httpd.shutdown()
    print("PASS: no automatic download, visible retry, local import, same-window exam and offline restart.")


if __name__ == "__main__":
    run()
