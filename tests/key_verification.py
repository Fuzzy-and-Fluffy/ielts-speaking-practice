"""Exercise the real verification request and its allowlisted response contract offline."""
from io import BytesIO
import http.client
import json
from pathlib import Path
import sys
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import realtime_voice as voice


class VerifyKey(unittest.TestCase):
    def setUp(self):
        self.connection_type = self.enterContext(patch.object(voice.http.client, "HTTPSConnection"))
        self.connection = self.connection_type.return_value
        self.key = "only-a-test-credential"
        self.valid = {"value": "ek_disposable", "expires_at": int(time.time()) + 60,
                      "session": {"id": "sess_fixture", "type": "realtime", "object": "realtime.session",
                                  "model": voice.MODEL}}

    def reply(self, status, body):
        response = BytesIO(body if isinstance(body, bytes) else json.dumps(body).encode())
        response.status = status
        self.connection.getresponse.return_value = response

    def test_provider_receipt(self):
        self.reply(201, self.valid)
        self.assertEqual(voice.verify_key(self.key), {"ok": True, "verified": True, "model": voice.MODEL})
        self.connection_type.assert_called_once_with("api.openai.com", timeout=8)
        args, kwargs = self.connection.request.call_args
        self.assertEqual(args[:2], ("POST", "/v1/realtime/client_secrets"))
        self.assertEqual(json.loads(args[2]), {"session": {"type": "realtime", "model": voice.MODEL},
                                              "expires_after": {"anchor": "created_at", "seconds": 10}})
        self.assertEqual(kwargs["headers"], {"Authorization": "Bearer " + self.key, "Content-Type": "application/json"})
        self.connection.close.assert_called_once()

    def assert_refused(self, code, reason):
        with self.assertRaises(voice.VoiceError) as result:
            voice.verify_key(self.key)
        self.assertEqual((result.exception.status, str(result.exception)), (code, reason))
        self.connection.close.assert_called()

    def test_failed_or_unreadable_receipt(self):
        cases = [b"", b"\xff", b"x" * 65537, [], {}, {"ok": True},
                 {**self.valid, "expires_at": True}, {**self.valid, "expires_at": 1},
                 {**self.valid, "value": " "}, {**self.valid, "value": "not an ephemeral credential"},
                 {**self.valid, "value": "ek_"}, {**self.valid, "session": None}]
        for field, value in (("model", "another-model"), ("id", ""), ("type", "transcription"), ("object", None)):
            cases.append({**self.valid, "session": {**self.valid["session"], field: value}})
        for index, item in enumerate(cases):
            with self.subTest(case=index):
                self.reply(200, item)
                self.assert_refused(502, "key-test-invalid-reply")

    def test_sanitized_provider_failures(self):
        for status, code, reason in [(301, 502, "unavailable"), (401, 401, "rejected"), (403, 403, "permission"),
                                     (404, 403, "permission"), (429, 429, "limited"), (503, 502, "unavailable")]:
            with self.subTest(status=status):
                self.reply(status, {"error": "sensitive failure text"})
                self.assert_refused(code, "key-test-" + reason)
        for exc in (TimeoutError("private details"), http.client.RemoteDisconnected("private details")):
            self.connection.getresponse.side_effect = exc
            self.assert_refused(502, "key-test-unavailable")


if __name__ == "__main__":
    unittest.main()
