"""Desktop-only saved keys, current-user DPAPI, and per-request assessment consent."""
from contextlib import ExitStack
import http.client
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import threading
from unittest.mock import patch
import uuid

from playwright.sync_api import expect, sync_playwright
from web_assessment import app, recording


def run():
    if os.name != "nt":
        raise SystemExit("Run the DPAPI tests on Windows.")
    token = secrets.token_urlsafe(32)
    old_key, key = (secrets.token_urlsafe(40) for _ in range(2))
    session = str(uuid.uuid4())
    with ExitStack() as stack:
        temp = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        stack.enter_context(patch.dict(os.environ, LOCALAPPDATA=str(temp), IELTS_DESKTOP_TOKEN=token,
                                      SPEAKING_WORKBENCH_RECORDINGS_DIR=str(temp / "Recordings")))
        path = app.key_settings.path()
        assert path.resolve().is_relative_to(temp) and not path.exists()
        recording(session, "2026-11-01T01:00:00Z", True)
        server = stack.enter_context(app.LocalServer(("127.0.0.1", 0), app.ExaminerHandler))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        stack.callback(server.shutdown)
        url = f"http://127.0.0.1:{server.server_port}"
        def post(route, data, header_token=token):
            connection = http.client.HTTPConnection("127.0.0.1", server.server_port)
            try:
                connection.request("POST", "/api/scoring/" + route, json.dumps(data), {
                    "Origin": url, "Content-Type": "application/json", "X-IELTS-Desktop": header_token})
                response = connection.getresponse()
                return response.status, json.loads(response.read())
            finally:
                connection.close()
        assert post("key-status", {}, "")[0] == 403
        assert post("key-status", {}) == (200, {"ok":True, "supported":True, "saved":False})
        pw = stack.enter_context(sync_playwright())
        browser = pw.chromium.launch(channel=os.environ.get("IELTS_BROWSER", "chrome"))
        stack.callback(browser.close)
        page = browser.new_page(locale="en-US", extra_http_headers={"X-IELTS-Desktop":token})
        page.route("**/studio-bank.js", lambda route: route.abort())
        page.goto(url + "#ai-assessment")
        expect(page.locator("#bankError")).to_be_visible()
        page.locator("#key-settings-open").click()
        for value in (old_key, key):
            page.locator("#key-settings-input").fill(value)
            page.locator("#key-settings-save").click()
            expect(page.locator("#key-settings-input")).to_have_value("")
            expect(page.locator("#key-settings-state")).to_contain_text("Saved")
            assert app.key_settings.protect(path.read_bytes(), decrypt=True).decode() == value
        # Decrypt in a fresh process and communicate the comparison without printing the key.
        compare = ("import hashlib,key_settings as k; "
                   "print(hashlib.sha256(k.protect(k.path().read_bytes(),decrypt=True)).hexdigest())")
        import hashlib
        recovered = subprocess.check_output([sys.executable, "-B", "-c", compare], cwd=app.ROOT, text=True)
        assert recovered.strip() == hashlib.sha256(key.encode()).hexdigest()
        assert key.encode() not in path.read_bytes()
        assert key not in page.evaluate("JSON.stringify([localStorage,sessionStorage])")
        page.reload()
        expect(page.locator("#ai-key-settings")).to_contain_text("Using saved key")
        assert not page.locator("#ai-consent").is_checked()
        reply = {"mode":"audio", "criteria":{name:{"score":None, "evidence":[], "uncertainty":"Fixture."}
                                              for name in app.scoring.CRITERIA}}
        send = stack.enter_context(patch.object(app.scoring, "send_once", return_value=(json.dumps(reply), "fixture")))
        assert post("assess", {"sessionId":session,"consent":False})[0] == 400
        assert post("assess", {"sessionId":session,"consent":True}, "")[0] == 403
        assert send.call_count == 0
        page.locator("#ai-consent").check()
        page.locator("#ai-submit").click()
        expect(page.locator("#ai-result")).to_contain_text("Pronunciation")
        assert send.call_count == 1 and send.call_args.args[1] == key
        with patch.dict(os.environ, IELTS_DESKTOP_TOKEN=""):
            assert post("key-status", {}) == (200, {"ok":True, "supported":False, "saved":False})
            assert post("assess", {"sessionId":session, "consent":True})[0] == 400
        assert post("key-delete", {})[0] == 400
        page.locator("#key-settings-open").click()
        page.once("dialog", lambda event: event.dismiss())
        page.locator("#key-settings-remove").click()
        assert path.is_file()
        page.once("dialog", lambda event: event.accept())
        page.locator("#key-settings-remove").click()
        expect(page.locator("#key-settings-state")).to_contain_text("No saved key")
        assert not path.exists()
    print("PASS: isolated DPAPI save, replace, restart, gated scoring, removal and desktop-only access.")


if __name__ == "__main__":
    run()
