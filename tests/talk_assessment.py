"""Verify Live reviews use only the saved learner track and explicit, repeat-safe billing."""
import base64
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import struct
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import Mock, patch
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import serve_examiner as app


class Review(TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.session = str(uuid4())
        self.start = {"startedAt":"2026-12-02T15:00:00Z", "sampleRate":24000, "model":"gpt-live-1.1"}
        self.req = {"consent":True, "language":"zh"}
        self.key = Mock(return_value="fixture")
        self.archive("start", self.start)
        self.archive("chunks/0", struct.pack("<hh", 1000, -5000) * 240)
        self.folder = self.root / "Free Talk" / self.session
        self.feedback = {key:{"feedback":"Try a second example.", "band":6.5} for key in app.talk_assessment.CRITERIA}
        self.feedback.update(edits=[], sound=None, next="Practise again.")

    def archive(self, op, data):
        return app.talk_history.handle(self.root, self.session, op, data, app.save_json)

    def assess(self, data=None):
        return app.talk_assessment.assess(self.root, self.session, self.req if data is None else data, self.key, app.save_json)

    def test_consent_audio_and_idempotence(self):
        with patch.object(app.scoring, "send_once", return_value=(json.dumps(self.feedback), app.scoring.MODEL)) as send:
            with self.assertRaises(app.talk_history.HistoryError):
                self.assess()
            self.archive("finish", {})
            with self.assertRaises(app.talk_history.HistoryError):
                self.assess({"language":"zh"})
            self.key.assert_not_called()
            report = self.assess()
            self.assertEqual(report, self.assess())
            self.assertEqual(report["review"]["basis"], "learner-recording")
            self.assertEqual(self.archive("detail", {})["model"], self.start["model"])
            self.assertEqual(self.archive("list", {})["sessions"][0]["model"], self.start["model"])
            send.assert_called_once()
            audio = send.call_args.args[0]["messages"][1]["content"][0]["input_audio"]["data"]
            self.assertEqual(base64.b64decode(audio), (self.folder / "learner.wav").read_bytes())
            self.assertNotEqual(base64.b64decode(audio), (self.folder / "conversation.wav").read_bytes())

    def test_invalid_paid_reply_and_wrong_model(self):
        self.archive("finish", {})
        with patch.object(app.scoring, "send_once", return_value=("Sorry", app.scoring.MODEL)) as send:
            for _ in range(2):
                with self.assertRaises(app.talk_history.HistoryError):
                    self.assess()
            send.assert_called_once()
        with self.assertRaises(app.talk_history.HistoryError):
            self.archive("start", {**self.start, "model": "gpt-realtime-2.1"})

    def test_only_definite_provider_rejection_can_be_retried(self):
        self.archive("finish", {})
        with patch.object(app.scoring.http.client, "HTTPSConnection") as connection:
            exchange = connection.return_value
            reply = exchange.getresponse.return_value
            reply.status = 429
            reply.read.return_value = b"{}"
            with self.assertRaisesRegex(app.talk_history.HistoryError, "429"):
                self.assess()
            self.assertFalse((self.folder / "assessment-reply.json").exists())
            exchange.request.side_effect = OSError("connection lost")
            with self.assertRaises(app.talk_history.HistoryError):
                self.assess()
            with self.assertRaises(app.talk_history.HistoryError):
                self.assess()
            self.assertEqual(exchange.request.call_count, 2)

    def test_old_history_has_no_invented_model(self):
        with closing(sqlite3.connect(self.folder / "history.sqlite3")) as db, db:
            db.execute("ALTER TABLE session DROP COLUMN model")
        self.assertNotIn("model", self.archive("detail", {}))
        self.archive("start", {k:v for k,v in self.start.items() if k != "model"})
        self.assertNotIn("model", self.archive("list", {})["sessions"][0])


if __name__ == "__main__":
    main()
