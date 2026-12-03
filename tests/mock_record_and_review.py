"""Exercise the mock switch from a real browser to the chosen folder and a stub grader."""
import base64
from contextlib import ExitStack
import json
import os
from pathlib import Path
import sys
import uuid
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch

from playwright.sync_api import expect, sync_playwright
from examiner_live import ANSWER as LIVE_ANSWER
from examiner_readaloud import ANSWER as READ_ANSWER
from recording_delivery import wait_for

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import serve_examiner as app


def run():
    with ExitStack() as stack:
        workspace = Path(stack.enter_context(TemporaryDirectory()))
        stack.enter_context(patch.dict(os.environ, LOCALAPPDATA=str(workspace), SPEAKING_WORKBENCH_BANK_DIR=""))
        os.environ.pop("SPEAKING_WORKBENCH_RECORDINGS_DIR", None)
        os.environ.pop("IELTS_DESKTOP_TOKEN", None)
        bank = {
            "source": {"name": "Test", "season": "2026-09"},
            "part1": [{"topic": topic, "questions": ["Why do you enjoy it?"]}
                      for topic in ("Music", "Reading", "Walking")],
            "cards": [{"title": "A journey", "prompt": "Describe a journey you enjoyed.",
                       "bullets": ["Where you went"], "bridge": "journeys",
                       "discussion": ["Why do people travel?", "What makes a journey memorable?",
                                      "How could buses improve travel?"]}],
        }
        stack.enter_context(patch.object(app.local_bank, "browser_script",
                                         return_value=("const BANK = " + json.dumps(bank) + ";").encode()))
        destination = workspace / "Practice recordings"
        destination.mkdir()
        feedback = "When you said 'Where do you live?', you copied the examiner."
        reply = {"mode": "audio", "criteria": {
            name: {"score": 6, "practice": feedback, "evidence": [{"time": "00:01", "observation": "Unsupported attribution"}],
                   "uncertainty": "Synthetic test only."}
            for name in ("fluency", "lexical", "grammar", "pronunciation")}}

        def grade(payload, key):
            assert key == "fixture-key"
            session, = destination.iterdir()
            assert json.loads((session / "session.json").read_bytes())["status"] == "complete"
            for filename in ("paper.txt", "markers.json", "assessment.txt"):
                assert (session / filename).stat().st_size > 0
            audio = payload["messages"][0]["content"][-1]["input_audio"]["data"]
            original = (session / "recording.wav").read_bytes()
            windows = json.loads((session / "markers.json").read_bytes())["answerWindows"]
            assert windows and windows[0]["endMs"] > windows[0]["startMs"]
            assert base64.b64decode(audio) == original
            assert "may cover only part" in payload["messages"][0]["content"][2]["text"]
            return json.dumps(reply), "test-grader"

        sent = stack.enter_context(patch.object(app.scoring, "send_once", side_effect=grade))
        server = stack.enter_context(app.LocalServer(("127.0.0.1", 0), app.ExaminerHandler))
        Thread(target=server.serve_forever, daemon=True).start()
        stack.callback(server.shutdown)
        pw = stack.enter_context(sync_playwright())
        browser = pw.chromium.launch(channel=os.environ.get("IELTS_BROWSER", "chrome"),
                                     args=["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"])
        stack.callback(browser.close)
        page = browser.new_page(locale="en-US")
        page.add_init_script("""let calls = 0;
            window.testPeers = []; window.testChannels = []; window.requests = [];
            window.responses = []; window.mockStreams = []; window.intents = []; window.candidateUtterances = {};
            const mic = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
            navigator.mediaDevices.getUserMedia = async (...args) => {
                calls++;
                const stream = await mic(...args);
                mockStreams.push(stream);
                return stream;
            };
            window.microphoneCalls = () => calls;""")
        def answer_voice(route):
            payload = route.request.post_data_json
            assert payload["consent"] is True and payload["apiKey"] == "fixture-key"
            answer = page.evaluate(LIVE_ANSWER if payload["mode"] == "live_examiner" else READ_ANSWER, payload["sdp"])
            route.fulfill(json={"ok": True, "sdp": answer, "model": "local-fixture"})

        page.route("**/api/voice/session", answer_voice)
        first, second, third = bank["cards"][0]["discussion"]

        def choose_followup():
            # Skip the earlier sections with the candidate controls, then process
            # the first Part 3 answer over the isolated live examiner connection.
            page.locator("#examiner-voice-toggle").uncheck()
            for _ in range(6):
                page.locator("#advance").click()
            assert page.evaluate("stage === 6 && q === 0")
            before = page.evaluate("responses.length")
            page.locator("#examiner-live-toggle").check()
            page.wait_for_function("n => responses.length === n + 1", arg=before)
            spoken = page.evaluate("responses.at(-1).request.input[0].content[0].text")
            assert spoken.endswith(first), (spoken, page.evaluate("discussionQuestions()"))
            page.evaluate("""() => {
                const {id, request} = responses.at(-1);
                emit({type:'response.done', response:{id, metadata:request.metadata, status:'completed', output:[]}});
                emit({type:'output_audio_buffer.stopped', response_id:id});
            }""")
            page.wait_for_function("mockStreams.at(-1).getAudioTracks()[0].enabled")
            page.evaluate("""() => {
                candidateUtterances['bus-answer'] = {intent: 'ANSWER 2'};
                for (const event of ['speech_started', 'speech_stopped', 'committed'])
                    emit({type:'input_audio_buffer.' + event, item_id:'bus-answer'});
            }""")
            page.wait_for_function("n => responses.length === n + 2", arg=before)
            assert page.evaluate("responses.at(-1).request.input[0].content[0].text") == third
            assert page.evaluate("discussionQuestions()") == [first, third, second]
            return page.evaluate("({paper:paperText(), brief:Scorecard.prompt(lang,paperText())})")

        def check_saved(folder, expected):
            for name, field in (("paper.txt", "paper"), ("assessment.txt", "brief")):
                assert (folder / name).read_text(encoding="utf-8") == expected[field], (
                    f"{name} must contain the final Part 3 order heard by the candidate")
        url = f"http://localhost:{server.server_port}/#mock"
        page.goto(url)
        page.locator("#language").select_option("en")
        page.locator("#key-settings-open").click()
        folder = page.locator("#recording-folder")
        expect(folder).to_have_value(str(app.recording_locations.default_root()))
        folder.fill(str(destination))
        page.locator("#recording-folder-apply").click()
        expect(page.locator("#recording-folder-state")).to_contain_text("Saved")
        page.locator("#key-settings-close").click()
        page.locator("#tab-mock").click()
        switch = page.locator("#mock-record-toggle")
        expect(switch).not_to_be_checked()
        page.locator("#toggle").click()
        assert page.evaluate("microphoneCalls()") == 0
        assert not list(destination.iterdir()) and sent.call_count == 0
        page.reload()
        page.locator("#tab-mock").click()
        switch.check()
        old_root = app.recording_locations.default_root()
        damaged = old_root / str(uuid.uuid4())
        damaged.mkdir(parents=True)
        (damaged / "session.json").write_text("{", encoding="utf-8")
        unavailable = workspace / "Past recordings"
        unavailable.mkdir()
        app.recording_locations.select_root(str(unavailable))
        unavailable.rmdir()
        app.recording_locations.select_root(str(destination))
        assert app.process_scoring("/api/scoring/sessions", {})["skipped"] == 2
        page.locator("#examiner-voice-toggle").check()
        page.locator("#examiner-live-toggle").check()
        page.locator("#mock-once-key").fill("fixture-key")
        page.locator("#toggle").click()
        expect(page.locator("#recLabel")).to_have_text("Recording")
        page.wait_for_function("responses.length === 1")
        page.evaluate("""() => {
            const {id, request} = responses[0];
            emit({type:'response.done', response:{id, metadata:request.metadata, status:'completed', output:[]}});
            emit({type:'output_audio_buffer.stopped', response_id:id});
        }""")
        page.wait_for_function("mockStreams.length > 1 && mockStreams[1].getAudioTracks()[0].enabled")
        page.locator("#examiner-live-toggle").uncheck()
        page.wait_for_function("""control.readyState === 'closed' &&
            mockStreams.slice(1).every(stream => stream.getTracks().every(t => t.readyState === 'ended'))""")
        assert page.evaluate("mockStreams[0].getTracks().every(t => t.readyState === 'live' && t.enabled)")
        expect(page.locator("#mock-once-key")).to_have_value("fixture-key")
        expected = choose_followup()
        page.wait_for_function("Recorder.liveSeconds() >= 2",
                               timeout=10000)
        page.locator("#mock-end").click()
        expect(page.locator("#ai-result")).to_contain_text("Give a direct answer", timeout=20000)
        expect(page.locator("#ai-submit")).to_be_hidden()
        expect(page.locator("#ai-result")).not_to_contain_text(feedback)
        expect(page.locator("#ai-list-status")).to_contain_text("Some recording folders or session files")
        page.locator("#language").select_option("zh")
        expect(page.locator("#ai-list-status")).to_contain_text("部分录音文件夹")
        session, = destination.iterdir()
        check_saved(session, expected)
        assert sent.call_args.args[0]["messages"][0]["content"][0]["text"] == expected["brief"].strip(), (
            "The grader must receive the final Part 3 order heard by the candidate")
        stored = json.loads((session / "assessment-result.json").read_bytes())
        assert json.loads(stored["providerReply"]) == reply
        assert stored["result"]["attribution"] == "answer-windows"
        assert all(not row["evidence"] for row in stored["result"]["criteria"].values())
        assert "Unsupported attribution" not in page.locator("#ai-result").inner_text()
        assert sent.call_count == 1
        page.reload()
        page.locator("#tab-mock").click()
        expect(page.locator("#examiner-live-toggle")).to_be_checked()
        expect(switch).to_be_checked()
        expect(page.locator("#paperPreview")).to_be_hidden()
        expect(page.locator("#ai-session")).to_be_visible()
        page.locator("#ai-session").select_option(session.name)
        expect(page.locator("#ai-result")).to_contain_text("先回答问题，再用一个具体例子展开")
        expect(page.locator("#ai-submit")).to_be_hidden()
        expect(page.locator("#ai-result")).not_to_contain_text(feedback)
        assert sent.call_count == 1

        page.locator("#language").select_option("en")
        page.locator("#mock-once-key").fill("fixture-key")
        page.locator("#toggle").click()
        expect(page.locator("#recLabel")).to_have_text("Recording")
        expect(page.locator("#ai-session")).to_be_hidden()
        expected = choose_followup()
        page.wait_for_function("Recorder.liveSeconds() >= 2")
        page.evaluate("mockStreams[0].getAudioTracks()[0].dispatchEvent(new Event('ended'))")
        expect(page.locator("#recorder")).to_contain_text("Partial recording saved", timeout=20000)
        interrupted, = set(destination.iterdir()) - {session}
        assert wait_for(lambda: json.loads((interrupted / "session.json").read_bytes())["status"] == "interrupted")
        check_saved(interrupted, expected)
        assert sent.call_count == 1


if __name__ == "__main__":
    run()
    print("PASS: completed and interrupted recordings preserve adaptive Part 3 order on disk; grading uses the final paper and restores once.")
