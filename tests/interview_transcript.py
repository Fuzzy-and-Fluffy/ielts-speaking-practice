"""Verify a single billed interview request, local question attribution and legacy opt-in."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4
import wave

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import serve_examiner as app


class TranscriptReview(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, SPEAKING_WORKBENCH_RECORDINGS_DIR=str(self.directory)))
        self.sid = str(uuid4())
        self.folder = self.directory / self.sid
        self.folder.mkdir()
        self.session = {"sessionId": self.sid}
        self.consent = {**self.session, "consent": True, "apiKey": "fixture"}
        self.receipt = self.folder / "assessment-result.json"
        self.when = "2026-01-01T00:00:00Z"
        self.labels = ["Introduction", "Part 1 · What do you study?", "Part 2 · Describe a place.",
                       "Part 3 · What could change?"]
        segments = [{"key": f"{stage}-0", "label": label, "startMs": n * 1000, "endMs": (n + 1) * 1000}
                    for n, (label, stage) in enumerate(zip(self.labels, (0, 1, 4, 6)))]
        self.index = {"recordedAt": self.when, "durationMs": 4000, "segments": segments}
        self.write("markers.json", self.index)
        self.write("session.json", {"recordedAt": self.when, "status": "complete", "durationMs": 4000})
        (self.folder / "assessment.txt").write_text("fluency lexical grammar pronunciation", encoding="utf-8")
        with wave.open(str(self.folder / "recording.wav"), "wb") as wav:
            wav.setparams((1, 2, 16000, 0, "NONE", "uncompressed"))
            wav.writeframes(bytes(128000))
        self.grade = {"mode": "audio", "criteria": {name: {"score": 6, "evidence": [
            {"time": None, "quote": "I study, um, art", "observation": "A short, clear answer."}]}
            for name in app.scoring.CRITERIA}}
        self.rows = [
            {"segment": 2, "status": "unclear", "turns": [{"role": "unknown", "text": "[inaudible]"}],
             "improved": "Invented personal details", "advice": "Invented"},
            {"segment": 1, "status": "ok", "turns": [{"role": "examiner", "text": "What do you study?"},
                {"role": "candidate", "text": "I study, um, art."}], "improved": "I study art.",
             "advice": "Pause before answering.", "part": 3, "question": "An invented question", "startMs": 1},
            {"segment": 0, "status": "unanswered", "turns": [{"role": "examiner", "text": "Good morning."}]},
        ]

    def write(self, name, data):
        (self.folder / name).write_text(json.dumps(data), encoding="utf-8")

    def call(self, action, request):
        return app.process_scoring("/api/scoring/" + action, request)

    def test_single_request_and_stable_history(self):
        def respond(payload, key):
            self.assertEqual(key, "fixture")
            messages = payload["messages"][0]["content"]
            self.assertEqual(sum(m["type"] == "input_audio" for m in messages), 1)
            self.assertIn("interviewReview", messages[2]["text"])
            self.assertIn('"segment": 0', messages[1]["text"])
            return json.dumps({**self.grade, "interviewReview": self.rows}), "model-fixture"
        with patch.object(app.scoring, "send_once", side_effect=respond) as service:
            result = self.call("assess", self.consent)
            card = result["result"]
            review = card["interviewReview"]
            self.assertEqual([r["part"] for r in review], [0, 1, 2, 3])
            self.assertEqual([r["status"] for r in review], ["unanswered", "ok", "unclear", "missing"])
            self.assertEqual(review[1]["question"], "What do you study?")
            self.assertEqual(review[1]["startMs"], 1000)
            self.assertEqual(review[1]["turns"], self.rows[1]["turns"])
            self.assertEqual(review[1]["improved"], "I study art.")
            self.assertEqual(review[2]["improved"], "")
            self.assertEqual(card["criteria"]["grammar"]["evidence"], [])
            self.index["segments"][1]["label"] = "Changed later"
            self.write("markers.json", self.index)
            for action, data in (("review", self.session), ("assess", self.consent), ("complete-review", self.consent)):
                self.assertEqual(self.call(action, data), result)
            self.assertEqual(service.call_count, 1)

    def test_legacy_upgrade_is_explicit_and_keeps_original_scores(self):
        original = {"model": "original", "providerReply": json.dumps(self.grade)}
        self.write(self.receipt.name, original)
        self.assertNotIn("interviewReview", self.call("review", self.session)["result"])
        with patch.object(app.scoring, "send_once", return_value=(json.dumps({"interviewReview": self.rows}),
                                                                "transcript-model")) as service:
            with self.assertRaises(app.SaveError):
                self.call("complete-review", self.session)
            self.call("assess", self.consent)
            self.assertEqual(service.call_count, 0)
            result = self.call("complete-review", self.consent)
            self.assertEqual(result["model"], "original")
            self.assertEqual(result["result"]["criteria"]["grammar"]["score"], 6)
            self.assertEqual(result["result"]["interviewReview"][1]["advice"], "Pause before answering.")
            saved = json.loads(self.receipt.read_bytes())
            self.assertEqual({k: saved[k] for k in original}, original)
            self.assertEqual(self.call("complete-review", self.consent), result)
            self.assertEqual(self.call("review", self.session), result)
            self.assertEqual(service.call_count, 1)
            prompt = service.call_args.args[0]["messages"][0]["content"][0]["text"]
            self.assertIn("Do not grade the recording again", prompt)

    def test_legacy_mismatch_and_failure_before_result_leave_original_untouched(self):
        original = {"model": "original", "providerReply": json.dumps(self.grade), "audioSha256": "0" * 64}
        self.write(self.receipt.name, original)
        with patch.object(app.scoring, "send_once", side_effect=app.scoring.InputIssue("Offline.")) as service:
            with self.assertRaises(app.SaveError):
                self.call("complete-review", self.consent)
            self.assertEqual(service.call_count, 0)
            self.assertEqual(json.loads(self.receipt.read_bytes()), original)
            del original["audioSha256"]
            self.write(self.receipt.name, original)
            with self.assertRaises(app.SaveError):
                self.call("complete-review", self.consent)
            self.assertEqual(service.call_count, 1)
            self.assertEqual(json.loads(self.receipt.read_bytes()), original)

    def test_bad_segments_cannot_hide_or_invent_an_answer(self):
        timeline = app.scoring.interview_timeline(self.index["segments"])
        rows = app.scoring.interview_review([*self.rows, self.rows[1], {"segment": True, "turns": "invalid"}],
                                            timeline)
        self.assertEqual(rows[1]["status"], "missing")
        self.assertEqual(rows[1]["turns"], [])
        self.assertEqual(rows[1]["improved"], "")
        raw, valid = app.scoring.format_result(json.dumps({"interviewReview": self.rows}), timeline=timeline)
        self.assertFalse(valid)
        self.assertEqual(json.loads(raw)["interviewReview"][1]["status"], "ok")
        self.assertIsNone(app.scoring.saved_interview_timeline([{"part": "malformed"}]))


if __name__ == "__main__":
    unittest.main()
