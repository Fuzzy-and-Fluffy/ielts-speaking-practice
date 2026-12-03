"""Check destination changes, legacy recordings and folder settings with disposable files."""
from contextlib import closing
import http.client
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from unittest.mock import patch
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright
from web_assessment import app, recording


def run():
    with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, LOCALAPPDATA=temp):
        os.environ.pop("SPEAKING_WORKBENCH_RECORDINGS_DIR", None)
        os.environ.pop("IELTS_DESKTOP_TOKEN", None)
        first, second = (Path(temp, name).resolve() for name in ("First", "第二个 文件夹"))
        first.mkdir()
        second.mkdir()
        default = app.recording_locations.default_root()
        old, active, new = (str(uuid4()) for _ in range(3))
        when = "2026-11-29T06:10:00Z"
        recording(old, when, True)
        # Pre-upgrade sessions have a manifest but no assignment in the registry.
        with closing(app.recording_locations.database()) as db, db:
            db.execute("DELETE FROM sessions WHERE id=?", (old,))
        with app.LocalServer(("127.0.0.1", 0), app.ExaminerHandler) as server, sync_playwright() as pw:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            url = f"http://127.0.0.1:{server.server_port}"
            def post(route, body, origin=url):
                with closing(http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)) as conn:
                    conn.request("POST", "/api/scoring/" + route, json.dumps(body), {
                        "Origin": origin, "Content-Type": "application/json"})
                    response = conn.getresponse()
                    return response.status, json.loads(response.read())
            try:
                assert post("folder-status", {}, "https://example.org")[0] == 403
                assert post("folder-save", {"path": str(first)}, "https://example.org")[0] == 403
                browser = pw.chromium.launch(channel=os.environ.get("IELTS_BROWSER", "chrome"))
                try:
                    page = browser.new_page(locale="en-AU")
                    page.goto(url)
                    page.locator("#language").select_option("en")
                    page.locator("#key-settings-open").click()
                    field = page.locator("#recording-folder")
                    expect(field).to_have_value(str(default))
                    field.fill(str(first))
                    page.locator("#recording-folder-apply").click()
                    expect(page.locator("#recording-folder-state")).to_contain_text("future interviews")
                    page.reload()
                    page.locator("#key-settings-open").click()
                    expect(field).to_have_value(str(first))
                finally:
                    browser.close()
                recording(active, when, False)
                assert post("folder-save", {"path": str(first / "missing")})[0] == 409
                assert post("folder-status", {})[1]["path"] == str(first)
                assert post("folder-save", {"path": str(second)})[0] == 200
                recording(active, when, True)
                recording(new, when, True)
                assert (first / active / "recording.wav").is_file() and not (second / active).exists()
                assert (second / new / "recording.wav").is_file() and (default / old / "recording.wav").is_file()
                status, data = post("sessions", {})
                assert status == 200 and {entry["id"] for entry in data["sessions"]} == {old, active, new}
                assert app.recording_locations.session_folder(old) == default / old
                assert app.recording_locations.session_folder(active) == first / active
                persisted = subprocess.check_output([sys.executable, "-B", "-c",
                    "import recording_locations as loc; print(loc.roots()[0])"],
                    cwd=app.ROOT, encoding="utf-8", env={**os.environ, "PYTHONIOENCODING": "utf-8"})
                assert persisted.strip() == str(second)
            finally:
                server.shutdown()
    print("PASS: folder setting persisted, cross-origin changes blocked, previous and in-flight mock archives retained.")


if __name__ == "__main__":
    run()
