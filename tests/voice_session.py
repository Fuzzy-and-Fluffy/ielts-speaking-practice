"""Exercise loopback WebRTC signaling with a synthetic, in-memory OpenAI peer."""
from contextlib import ExitStack
from email import policy
from email.parser import BytesParser
import http.client
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import serve_examiner as app


OFFER = "v=0\r\no=- 1 0 IN IP4 127.0.0.1\r\ns=-\r\nt=0 0\r\nm=audio 9 UDP/TLS/RTP/SAVPF 111\r\n"
ANSWER = OFFER.replace("o=- 1 0", "o=- 2 0")


class Reply(io.BytesIO):
    def __init__(self, status, body):
        super().__init__(body)
        self.status = status


def assert_conversation_prompt(text):
    opening, instructions = text.splitlines()
    assert opening in {f"Opening line: {line}" for line in app.realtime_voice.GREETINGS}
    assert "say only the opening line" in instructions and "wait for the learner to speak" in instructions
    assert "latest point" in instructions and "clarification" in instructions and "correction" in instructions
    assert "start one everyday topic yourself" in instructions and "introduce a fresh topic yourself" in instructions


def run():
    with ExitStack() as stack:
        temp = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        stack.enter_context(patch.dict(os.environ, LOCALAPPDATA=str(temp), IELTS_DESKTOP_TOKEN=""))
        provider = stack.enter_context(patch.object(app.realtime_voice.http.client, "HTTPSConnection"))
        connection = provider.return_value
        server = stack.enter_context(app.LocalServer(("127.0.0.1", 0), app.ExaminerHandler))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        stack.callback(server.shutdown)
        port = server.server_port
        origin = f"http://127.0.0.1:{port}"
        key = "test-key-never-persist"
        route = "/api/voice/session"
        body = {"consent": True, "sdp": OFFER, "apiKey": key}

        def post(data, headers=None, url=route):
            client = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            try:
                # Header-only refusal probes advertise a body but never transmit it.
                # A valid gate must reject immediately, before consuming SDP or keys.
                payload = None if data is None else json.dumps(data)
                request_headers = {"Origin": origin, "Content-Type": "application/json"}
                if payload is None:
                    request_headers["Content-Length"] = str(len(json.dumps(body)))
                request_headers.update(headers or {})
                client.request("POST", url, payload, request_headers)
                response = client.getresponse()
                result = json.loads(response.read())
                assert response.getheader("Cache-Control") == "no-store"
                assert key not in str(result)
                return response.status, result
            finally:
                client.close()

        assert post(None, {"Origin": "https://example.org"})[0] == 403
        assert post(None, {"Host": "untrusted.example"})[0] == 403
        for bad in (False, "yes", 1, None):
            assert post({**body, "consent": bad})[0] == 400
        for bad in ("", "v=0\r\nm=video 9 RTP", OFFER + "x" * 66000):
            assert post({**body, "sdp": bad})[0] == 400
        for bad in ("", "unknown", None, ["marin"]):
            assert post({**body, "voice": bad})[0] == 400
        for bad in (OFFER, OFFER + "a=sendrecv\r\n", OFFER + "a=sendonly\r\n",
                    OFFER + "a=recvonly\r\na=sendrecv\r\n",
                    OFFER + "a=recvonly\r\nm=video 9 UDP/TLS/RTP/SAVPF 96\r\n"):
            assert post({**body, "mode": "examiner", "sdp": bad})[0] == 400
        assert post({**body, "mode": "unknown"})[0] == 400
        assert post(None, {"Content-Length": "150000"})[0] == 413
        assert post({"sdp": OFFER, "consent": True})[0] == 400
        provider.assert_not_called()

        connection.getresponse.return_value = Reply(201, ANSWER.encode())
        assert post(body) == (200, {"ok": True, "sdp": ANSWER, "model": "gpt-realtime-2.1-mini"})
        provider.assert_called_once_with("api.openai.com", timeout=20)
        method, path, encoded = connection.request.call_args.args
        headers = connection.request.call_args.kwargs["headers"]
        assert (method, path, headers["Authorization"]) == ("POST", "/v1/realtime/calls", "Bearer " + key)
        parsed = BytesParser(policy=policy.default).parsebytes(
            ("Content-Type: " + headers["Content-Type"] + "\r\n\r\n").encode() + encoded)
        parts = {part.get_param("name", header="content-disposition"): part for part in parsed.iter_parts()}
        assert parts.keys() == {"session", "sdp"} and parts["sdp"].get_content_type() == "application/sdp"
        assert parts["sdp"].get_payload(decode=True) == OFFER.encode() and key.encode() not in encoded
        assert parts["session"].get_content_type() == "application/json"
        settings = json.loads(parts["session"].get_payload(decode=True))
        assert settings["type"] == "realtime" and settings["model"] == "gpt-realtime-2.1-mini"
        assert settings["audio"]["output"] == {"voice": "alloy"}
        assert settings["audio"]["input"] == {"turn_detection": {
            "type": "semantic_vad", "eagerness": "medium", "create_response": True, "interrupt_response": True}}
        assert_conversation_prompt(settings["instructions"])
        for model in ("gpt-realtime-2.1", "gpt-realtime-2.1-mini"):
            connection.getresponse.return_value = Reply(201, ANSWER.encode())
            assert post({**body, "model": model}) == (200, {"ok": True, "sdp": ANSWER, "model": model})
            method, target, encoded = connection.request.call_args.args
            headers = connection.request.call_args.kwargs["headers"]
            assert (method, target) == ("POST", "/v1/realtime/calls")
            parsed = BytesParser(policy=policy.default).parsebytes(
                ("Content-Type: " + headers["Content-Type"] + "\r\n\r\n").encode() + encoded)
            settings = json.loads(next(p.get_payload(decode=True) for p in parsed.iter_parts()
                                       if p.get_param("name", header="content-disposition") == "session"))
            assert settings["model"] == model and settings["audio"]["input"]["turn_detection"]["type"] == "semantic_vad"
            assert_conversation_prompt(settings["instructions"])

        # Provider JSON contract from the OpenAI Live WebRTC create-session reference.
        live = {**body, "model": "gpt-live-1.1", "voice": "marin"}
        receipt = {"session": {"id": "live_fixture"}, "transport": {"type": "webrtc", "sdp": ANSWER}}
        connection.getresponse.return_value = Reply(201, json.dumps(receipt).encode())
        assert post(live) == (200, {"ok": True, "model": "gpt-live-1.1", "sessionId": "live_fixture", "sdp": ANSWER})
        method, path, encoded = connection.request.call_args.args
        assert (method, path) == ("POST", "/v1/live/sessions")
        assert connection.request.call_args.kwargs["headers"] == {
            "Content-Type": "application/json", "Authorization": "Bearer " + key}
        request = json.loads(encoded)
        assert request["transport"] == {"type": "webrtc", "sdp": OFFER}
        configuration = request["session"]
        assert configuration["model"] == live["model"] and configuration["audio"] == {"output": {"voice": "marin"}}
        assert configuration["store"] is False and "delegation" not in configuration and "standby" not in configuration
        assert configuration["client"]["data_channel"]["allowed_client_events"] == ["session.close"]
        assert_conversation_prompt(configuration["instructions"])
        greeting, = configuration["input"]
        instruction, = greeting["content"]
        assert (greeting["type"], greeting["role"], instruction["type"]) == ("message", "developer", "input_text")
        assert instruction["text"] == "Say only the opening line, then wait for the learner to speak."
        assert key.encode() not in encoded
        for voice in ("alloy", "ash", "ballad", "coral", "echo", "sage", "shimmer", "verse", "marin", "cedar"):
            connection.getresponse.return_value = Reply(201, json.dumps(receipt).encode())
            attempts = connection.request.call_count
            closed = connection.close.call_count
            assert post({**live, "voice": voice})[0] == 200
            assert json.loads(connection.request.call_args.args[2])["session"]["audio"]["output"]["voice"] == voice
            assert connection.request.call_count == attempts + 1 and connection.close.call_count == closed + 1
        attempts = connection.request.call_count
        for invalid in ({**live, "consent": False}, {**live, "model": None}, {**live, "model": ""},
                        {**live, "model": "unknown"}, {**live, "voice": ["marin"]},
                        {**live, "mode": "live_examiner"}, {**live, "mode": "examiner", "sdp": OFFER + "a=recvonly\r\n"}):
            assert post(invalid)[0] == 400
        assert connection.request.call_count == attempts
        damaged = [b"not json", ANSWER.encode(), b"[]", json.dumps({"session": {}, "transport": receipt["transport"]}).encode(),
                   json.dumps({**receipt, "session": {"id": "ok", "model": "different"}}).encode(),
                   json.dumps({**receipt, "transport": {"type": "sip", "sdp": ANSWER}}).encode(),
                   json.dumps({**receipt, "transport": {"type": "webrtc", "sdp": "bad"}}).encode(),
                   b"x" * (131072 + 1)]
        for status, payload, expected in ([(201, value, 502) for value in damaged]
                + [(200, json.dumps(receipt).encode(), 502), (401, key.encode(), 401),
                   (403, key.encode(), 403), (404, key.encode(), 403), (429, key.encode(), 429), (500, key.encode(), 502)]):
            connection.getresponse.return_value = Reply(status, payload)
            attempts = connection.request.call_count
            closed = connection.close.call_count
            assert post(live)[0] == expected
            assert connection.request.call_count == attempts + 1 and connection.close.call_count == closed + 1
            assert connection.request.call_args.args[1] == "/v1/live/sessions"
        connection.getresponse.return_value = Reply(201, ANSWER.encode())
        assert post({**body, "voice": "cedar"})[0] == 200
        assert b'"output": {"voice": "cedar"}' in connection.request.call_args.args[2]

        offer = OFFER + "a=recvonly\r\nm=application 9 UDP/DTLS/SCTP webrtc-datachannel\r\n"
        connection.getresponse.return_value = Reply(201, ANSWER.encode())
        assert post({**body, "mode": "examiner", "sdp": offer, "voice": "marin"})[0] == 200
        _, _, encoded = connection.request.call_args.args
        headers = connection.request.call_args.kwargs["headers"]
        parsed = BytesParser(policy=policy.default).parsebytes(
            ("Content-Type: " + headers["Content-Type"] + "\r\n\r\n").encode() + encoded)
        settings = json.loads(next(part.get_payload(decode=True) for part in parsed.iter_parts()
                                   if part.get_content_type() == "application/json"))
        assert settings["model"] == "gpt-realtime-2.1-mini"
        assert settings["audio"] == {"input": {"turn_detection": None}, "output": {"voice": "marin"}}
        assert "verbatim" in settings["instructions"] and key.encode() not in encoded
        assert "examiner script" not in settings["instructions"].lower()

        assert post({**body, "mode": "live_examiner", "consent": False})[0] == 400
        connection.getresponse.return_value = Reply(201, ANSWER.encode())
        assert post({**body, "mode": "live_examiner", "sdp": OFFER + "a=sendrecv\r\n", "voice": "sage"})[0] == 200
        _, _, encoded = connection.request.call_args.args
        headers = connection.request.call_args.kwargs["headers"]
        parsed = BytesParser(policy=policy.default).parsebytes(
            ("Content-Type: " + headers["Content-Type"] + "\r\n\r\n").encode() + encoded)
        settings = json.loads(next(part.get_payload(decode=True) for part in parsed.iter_parts()
                                   if part.get_content_type() == "application/json"))
        assert settings["model"] == "gpt-realtime-2.1-mini"
        assert settings["audio"] == {"input": {"turn_detection": {
            "type": "semantic_vad", "eagerness": "medium", "create_response": False, "interrupt_response": False,
        }}, "output": {"voice": "sage"}}
        assert "candidate" in settings["instructions"] and key.encode() not in encoded

        for status, raw, expected in ((401, key.encode(), 401), (403, key.encode(), 403), (429, key.encode(), 429),
                                      (500, key.encode(), 502), (201, b"invalid", 502), (201, ANSWER.encode() + b"x" * 70000, 502)):
            connection.getresponse.return_value = Reply(status, raw)
            status, error = post(body)
            assert status == expected and error["ok"] is False and error["error"]
        connection.getresponse.side_effect = TimeoutError()
        assert post(body)[0] == 502
        connection.getresponse.side_effect = None
        assert not list(temp.iterdir())

        if os.name == "nt":
            token = "fixture-launch-token"
            with patch.dict(os.environ, IELTS_DESKTOP_TOKEN=token):
                head = {"X-IELTS-Desktop": token}
                assert post(None)[0] == 403
                assert post({"apiKey": key}, head, url="/api/scoring/key-save")[0] == 200
                connection.getresponse.return_value = Reply(201, ANSWER.encode())
                assert post({"consent": True, "sdp": OFFER}, head)[0] == 200
                assert connection.request.call_args.kwargs["headers"]["Authorization"] == "Bearer " + key
    print("PASS: loopback consent and authentication, provider SDP exchange, protected-key reuse, no secret in errors.")


if __name__ == "__main__":
    run()
