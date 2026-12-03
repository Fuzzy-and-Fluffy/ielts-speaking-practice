"""Confirm automatic disk delivery and abrupt tab loss with an isolated microphone."""
import base64
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import time
import wave

from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[1]


def wait_for(probe, timeout=12):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = probe()
        if result:
            return result
        time.sleep(0.1)
    raise AssertionError("Timed out waiting for durable session data")


def read_json(path):
    return json.loads(path.read_bytes()) if path.exists() else {}


def run(url, storage):
    scoring = runpy.run_path(str(ROOT / "AI 口语估分.pyw"))
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel=os.environ.get("IELTS_BROWSER", "chrome"), args=[
            "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream",
        ])
        try:
            for outcome in ("closed_tab", "complete", "interrupted"):
                previous = set(storage.iterdir())
                page = browser.new_page(locale="en-AU")
                if outcome == "interrupted":
                    page.add_init_script("""const devices = navigator.mediaDevices;
                      const acquire = devices.getUserMedia.bind(devices);
                      devices.getUserMedia = async options => {
                        const stream = await acquire(options);
                        window.endTestMicrophone = () => stream.getAudioTracks()[0].dispatchEvent(new Event('ended'));
                        return stream;
                      };""")
                downloads = []
                page.on("download", lambda item: downloads.append(item.suggested_filename))
                page.goto(url)
                page.locator("#language").select_option("en")
                page.locator("#tab-mock").click()
                page.locator("#mock-record-toggle").check()
                page.locator("#toggle").click()
                expect(page.locator("#recLabel")).to_have_text("Recording")
                page.locator("#advance").click()
                question = page.locator("#words .lead").inner_text()
                folder = wait_for(lambda: next(iter(set(storage.iterdir()) - previous), None))
                manifest = folder / "session.json"
                raw = folder / "recording.webm"
                marks = folder / "markers.json"
                wait_for(lambda: raw.is_file() and raw.stat().st_size > 1024 and
                         read_json(marks).get("durationMs", 0) >= 2000)
                if outcome == "closed_tab":
                    # Closing without firing beforeunload must preserve acknowledged chunks.
                    page.close(run_before_unload=False)
                    assert read_json(manifest)["status"] == "partial"
                    assert any(question in m["label"] for m in read_json(marks)["segments"])
                    # Ensure the saved partial container actually decodes.
                    check = browser.new_page()
                    check.goto(url)
                    decoded = check.evaluate("""async encoded => {
                      const bytes = Uint8Array.from(atob(encoded), ch => ch.charCodeAt(0));
                      const ctx = new AudioContext();
                      try { return (await ctx.decodeAudioData(bytes.buffer)).duration; }
                      finally { await ctx.close(); }
                    }""", base64.b64encode(raw.read_bytes()).decode("ascii"))
                    assert decoded > 0.5, decoded
                    check.close()
                    print("PASS: aborted tab preserved playable partial audio, markers and paper.")
                else:
                    if outcome == "interrupted":
                        page.evaluate("window.endTestMicrophone()")
                    else:
                        page.locator("#mock-end").click()
                    wait_for(lambda: read_json(manifest).get("status") == outcome)
                    if outcome == "interrupted":
                        expect(page.locator("#recorder")).to_contain_text("Partial recording saved")
                        expect(page.locator("#recorder")).not_to_contain_text("Full recording and interview files saved")
                    payload = scoring["prepare"]([folder / "recording.wav", marks, folder / "assessment.txt"])
                    assert payload["messages"][0]["content"][-1]["type"] == "input_audio"
                    with wave.open(str(folder / "recording.wav")) as wav:
                        assert wav.getnframes() > 16000 and wav.getframerate() == 16000
                    expect(page.locator("#recorder")).to_contain_text(str(folder))
                    if outcome == "complete":
                        expect(page.locator("#ai-session")).to_have_value(folder.name)
                        expect(page.locator("#ai-status")).to_contain_text("Recording saved. Enter an OpenAI key")
                    else:
                        expect(page.locator("#ai-consent")).not_to_be_checked()
                    page.close(run_before_unload=False)
                    print("PASS: finished session produced valid WAV, matching index and scoring brief without downloads.")
                assert question in (folder / "paper.txt").read_text(encoding="utf-8")
                assert question in (folder / "assessment.txt").read_text(encoding="utf-8")
                assert not downloads
        finally:
            browser.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="ielts-delivery-test-") as storage:
        server = subprocess.Popen([sys.executable, str(ROOT / "serve_examiner.py"), "--port", "0"],
                                  env={**os.environ, "SPEAKING_WORKBENCH_RECORDINGS_DIR":storage},
                                  stdout=subprocess.PIPE, text=True)
        try:
            run(server.stdout.readline().strip(), Path(storage))
        finally:
            server.terminate()
            server.wait(timeout=10)
