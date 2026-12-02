"""Exercise saved-session audio scoring in a real browser with a synthetic provider."""
import base64
from contextlib import ExitStack
import http.client
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
from unittest.mock import patch
import uuid
import wave

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import serve_examiner as app


def check_attribution():
    turns = [
        {"role":"examiner", "text":"Where do you live? Both of us.", "startMs":0, "endMs":8000},
        {"role":"candidate", "text":"Both of us. I take the train.", "startMs":8500, "endMs":21000},
    ]
    for text, at in (("Where do you live", "00:05"), ("Both of us", "00:10"), ("I take the train", "00:05")):
        assert app.scoring.verified_excerpt({"quote": text, "time": at, "role":"candidate"}, turns) is None
    match = app.scoring.verified_excerpt({"quote":"I take the train", "time":"null"}, turns)
    assert match == {"time":None, "observation":"I take the train", "turnStartMs":8500, "turnEndMs":21000}
    assert app.scoring.verified_excerpt({"quote":"I take the train"}, []) is None
    raw = {"mode":"audio", "attribution":"candidate-transcript", "criteria":{
        k:{"score":5, "evidence":[{"time":"null","observation":'The speaker said "I take the train".'}],
           "uncertainty":"When you said 'Where do you live?', you copied the examiner.",
           "practice":"你把考官关于住址的原话当作了自己的回答。"} for k in app.scoring.CRITERIA}}
    wrapped = "Assessment follows:\n```json\n" + json.dumps(raw) + "\n```"
    result, valid = app.scoring.format_result(wrapped)
    safe = json.loads(result)
    assert valid and safe["status"] == "estimated" and safe["attribution"] == "unverified"
    assert all(r["evidence"] == [] and r["uncertainty"] == "" for r in safe["criteria"].values())
    assert "copied the examiner" not in result and "考官关于住址" not in result
    result, valid = app.scoring.format_result(wrapped, candidate_turns=turns)
    assert valid and json.loads(result)["criteria"]["grammar"]["evidence"] == [match]
    exercise = {"part":2, "question":"A journey", "focus":"Add a reason.", "drill":"Rehearse for 20 seconds.",
                "example":"I take the train to avoid traffic.", "quote":"I take the train"}
    anchored = app.scoring.practice_coaching([exercise], turns)
    assert anchored[0]["excerpt"] == "I take the train"
    assert "excerpt" not in app.scoring.practice_coaching([{**exercise, "quote":"Where do you live"}], turns)[0]
    for text in ("", "I'll assess that shortly.", wrapped + wrapped):
        result, valid = app.scoring.format_result(text)
        assert not valid and json.loads(result)["status"] == "incomplete"
        assert all(r["score"] is None for r in json.loads(result)["criteria"].values())
    with patch.object(app.scoring.http.client, "HTTPSConnection") as connection:
        response = connection.return_value.getresponse.return_value
        response.status = 200
        response.read.return_value = b'{"choices":[]}'
        assert app.scoring.send_once({}, "fixture") == ("", app.scoring.MODEL)
        response.read.return_value = json.dumps({"choices":[{"message":{"content":[
            {"type":"text", "text":"first"}, {"type":"text", "text":"second"}]}}]}).encode()
        assert app.scoring.send_once({}, "fixture")[0] == "first\nsecond"
        assert connection.return_value.request.call_count == 2


def recording(session, when, complete):
    brief = "Synthetic scoring brief: fluency lexical grammar pronunciation"
    app.save_recording(session, "start", json.dumps(dict(recordedAt=when, paper="Test paper", brief=brief,
                                                         mime="audio/webm")).encode())
    if not complete:
        return
    stream = io.BytesIO()
    with wave.open(stream, "wb") as audio:
        audio.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        audio.writeframes(bytes(32000))
    timeline = dict(recordedAt=when, durationMs=1000, segments=[
        dict(key="1-0", label="Part 1 test", startMs=0, endMs=1000)])
    app.save_recording(session, "chunks/0", b"synthetic")
    app.save_recording(session, "markers", json.dumps(timeline).encode())
    app.save_recording(session, "wav", stream.getvalue())
    app.save_recording(session, "finish", b'{"durationMs":1000,"chunkCount":1}')


def run():
    check_attribution()
    session = str(uuid.uuid4())
    with ExitStack() as stack:
        storage = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.dict(os.environ, SPEAKING_WORKBENCH_RECORDINGS_DIR=str(storage)))
        recording(session, "2026-11-01T01:00:00Z", True)
        recording(str(uuid.uuid4()), "2026-11-02T01:00:00Z", False)
        server = stack.enter_context(app.LocalServer(("127.0.0.1", 0), app.ExaminerHandler))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        stack.callback(server.shutdown)
        url = f"http://127.0.0.1:{server.server_port}"
        secret = "fixture-token-for-local-validation"
        reply = {"mode":"audio","criteria":{name:{"score":6,"evidence":[{"time":"00:01","observation":"Synthetic observation"}],
                                            "uncertainty":"Fixture only"} for name in ("fluency","lexical","grammar","pronunciation")}}
        exercise = {"part":1, "question":"How do you commute?", "focus":"用一个具体细节展开回答。",
                    "drill":"用二十秒再答一次，补上选择这种交通方式的原因。",
                    "idea":"可以比较两种交通方式。", "example":"I take the train because it gets me there on time."}
        reply["coaching"] = [{**exercise, "quote":"Unverified candidate speech"}, {"part":True}]
        def provider(payload, key):
            assert key == secret
            content = payload["messages"][0]["content"]
            assert base64.b64decode(content[-1]["input_audio"]["data"]) == (storage / session / "recording.wav").read_bytes()
            assert any("top-level coaching array" in item.get("text", "") for item in content)
            assert "Part 1 test" in content[1]["text"]
            return json.dumps(reply), "fixture"
        send = stack.enter_context(patch.object(app.scoring, "send_once", side_effect=provider))
        def rejection(route, body, origin):
            conn = http.client.HTTPConnection("127.0.0.1",server.server_port)
            try:
                conn.request("POST", "/api/scoring/"+route, json.dumps(body), {"Origin":origin,"Content-Type":"application/json"})
                response = conn.getresponse()
                assert 400 <= response.status < 500 and json.loads(response.read())["ok"] is False
            finally:
                conn.close()
        rejection("sessions", {}, "https://unrelated.invalid")
        rejection("assess", {"sessionId":session,"consent":False,"apiKey":secret}, url)
        assert send.call_count == 0
        pw = stack.enter_context(sync_playwright())
        browser = pw.chromium.launch(channel=os.environ.get("IELTS_BROWSER","chrome"))
        stack.callback(browser.close)
        page = browser.new_page(locale="zh-CN")
        page.goto(url)
        page.locator("#tab-mock").click()
        page.locator('a[href="#ai-assessment"]').click()
        expect(page.locator("#ai-session")).to_have_value(session)
        assert page.locator('#ai-session option[value]:not([value=""])').count() == 1
        expect(page.locator("#ai-key")).to_have_attribute("type","password")
        page.locator("#ai-key").fill(secret)
        expect(page.locator("#ai-submit")).to_be_disabled()
        page.locator("#ai-consent").check()
        page.locator("#ai-submit").click()
        expect(page.locator("#ai-result")).to_contain_text("说话人未经独立核实")
        expect(page.locator("#ai-result")).not_to_contain_text("Synthetic observation")
        expect(page.locator("#ai-result")).to_contain_text("发音")
        for text in ("逐题复盘", exercise["question"], exercise["drill"], exercise["idea"], exercise["example"]):
            expect(page.locator("#ai-result")).to_contain_text(text)
        expect(page.locator("#ai-result")).not_to_contain_text("Unverified candidate speech")
        expect(page.locator("#ai-key")).to_have_value("")
        with page.expect_download() as saved:
            page.locator("#ai-save").click()
        safe = json.loads(Path(saved.value.path()).read_text(encoding="utf-8-sig"))
        assert safe["attribution"] == "unverified" and safe["status"] == "estimated"
        assert safe["coaching"] == [exercise]
        assert all(row["score"] == 6 and row["evidence"] == [] for row in safe["criteria"].values())
        assert send.call_count == 1
        archive = storage / session / "assessment-result.json"
        assert json.loads(archive.read_bytes()) == {
            "result":safe, "providerReply":json.dumps(reply), "model":"fixture",
            "interviewTimeline":[{"part":1, "question":"Part 1 test", "startMs":0, "endMs":1000}],
            "audioSha256":app.assessment_source.fingerprint((archive.parent / "recording.wav").read_bytes())}
        # Previously saved raw reviews receive the same safe projection on reopen.
        archive.write_text(json.dumps({"result":reply, "model":"fixture"}), encoding="utf8")
        page.reload()
        page.locator("#tab-mock").click()
        expect(page.locator("#ai-result")).to_contain_text("说话人未经独立核实")
        expect(page.locator("#ai-result")).not_to_contain_text("Synthetic observation")
        assert send.call_count == 1
        missing = str(uuid.uuid4())
        recording(missing, "2026-11-03T01:00:00Z", True)
        statement = "I will now assess this recording. Please wait."
        send.side_effect = lambda payload, key: (statement, "fixture")
        page.locator("#ai-refresh").click()
        page.locator("#ai-session").select_option(missing)
        page.locator("#ai-key").fill(secret)
        page.locator("#ai-consent").check()
        page.locator("#ai-submit").click()
        expect(page.locator("#ai-status")).to_contain_text("本次未能评分")
        incomplete = json.loads((storage / missing / "assessment-result.json").read_bytes())
        assert incomplete["providerReply"] == statement and incomplete["result"]["status"] == "incomplete"
        again = app.process_scoring("/api/scoring/assess", {"sessionId":missing, "consent":True, "apiKey":secret})
        assert again["result"] == incomplete["result"] and send.call_count == 2
        page.reload()
        page.locator("#tab-mock").click()
        page.locator("#ai-session").select_option(missing)
        expect(page.locator("#ai-status")).to_contain_text("本次未能评分")
        expect(page.locator("#ai-submit")).to_be_disabled()
        assert send.call_count == 2
        replay = "/api/scoring/recording"
        recording_path = storage / missing / "recording.wav"
        wav = recording_path.read_bytes()
        rejection("recording", {"sessionId":session}, "https://unrelated.invalid")
        client = http.client.HTTPConnection("127.0.0.1", server.server_port)
        try:
            client.request("POST", replay, json.dumps({"sessionId":missing}),
                           {"Origin":url, "Content-Type":"application/json"})
            response = client.getresponse()
            assert response.status == 200 and response.getheader("Content-Type") == "audio/wav"
            assert response.getheader("Cache-Control") == "no-store" and response.read() == wav
        finally:
            client.close()
        recording_path.write_bytes(wav[:-1] + bytes([wav[-1] ^ 1]))
        rejection("recording", {"sessionId":missing}, url)
        assert send.call_count == 2
        assert secret not in page.evaluate("JSON.stringify([localStorage, sessionStorage])")
        assert all(secret.encode() not in p.read_bytes() for p in storage.rglob("*") if p.is_file())
    print("PASS: saved archive, consent, one original-audio request, rendered bands, and key privacy.")


if __name__ == "__main__":
    run()
