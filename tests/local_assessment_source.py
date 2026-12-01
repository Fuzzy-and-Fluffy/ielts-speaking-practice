"""Offline source binding and the normal saved-score and manual scorer entry points."""
import base64
import io
import json
import os
from pathlib import Path
from queue import Queue
import runpy
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import assessment_source as source
import serve_examiner as app


TURNS = [
    {"role": "examiner", "startMs": 0, "endMs": 300, "text": "Where do you live? Early every day."},
    {"role": "candidate", "startMs": 320, "endMs": 900,
     "text": "I take the train. Early every day. After the morning rush."},
    {"role": "unknown", "text": "After the morning rush. Local-only transcript provenance sentinel."},
    {"role": "candidate", "startMs": None, "endMs": None, "text": "I could not place this statement."},
]
QUOTES = ("I take the train", "Where do you live", "Early every day", "After the morning rush",
          "I could not place")
REPLY = {"mode": "audio", "criteria": {
    key: {"score": 6, "evidence": [{"observation": "source words", "quote": quote, "time": None}
                                    for quote in QUOTES]}
    for key in app.scoring.CRITERIA
}}
CAPTURED = [{"time": None, "turnStartMs": 320, "turnEndMs": 900, "observation": "I take the train"}]


class LocalSourceTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        settings = patch.dict(os.environ, SPEAKING_WORKBENCH_RECORDINGS_DIR=str(self.root))
        settings.start()
        self.addCleanup(settings.stop)
        self.source_path = self.root / "reviewed-turns.json"
        self.write_source(TURNS)

    def write_source(self, turns):
        self.source_path.write_text(json.dumps({"version": 1, "turns": turns}), encoding="utf-8")

    def recording(self, sample=0):
        session_id = str(uuid4())
        when = "2026-11-30T00:00:00Z"
        markers = {"recordedAt": when, "durationMs": 1000, "segments": [
            {"key": "fixture", "label": "Part 1", "startMs": 0, "endMs": 1000}],
            "answerWindows": [{"startMs": 0, "endMs": 1000}]}
        stream = io.BytesIO()
        with wave.open(stream, "wb") as recording:
            recording.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            recording.writeframes(bytes((sample, 0)) * 16000)
        app.save_recording(session_id, "start", json.dumps({
            "recordedAt": when, "mime": "audio/webm", "paper": "Local fixture",
            "brief": "fluency lexical grammar pronunciation"}).encode())
        app.save_recording(session_id, "chunks/0", b"local-fixture")
        app.save_recording(session_id, "markers", json.dumps(markers).encode())
        app.save_recording(session_id, "wav", stream.getvalue())
        app.save_recording(session_id, "finish", b'{"durationMs":1000,"chunkCount":1}')
        return self.root / session_id / "recording.wav"

    def bind_source(self, wav):
        return source.bind(wav, self.source_path, source.fingerprint(wav.read_bytes()))

    def provider(self, wav):
        def send(payload, _):
            content = payload["messages"][0]["content"]
            self.assertEqual(base64.b64decode(content[-1]["input_audio"]["data"]), wav.read_bytes())
            self.assertNotIn("Local-only transcript provenance sentinel", json.dumps(payload))
            return json.dumps(REPLY), "offline-fixture"
        return patch.object(app.scoring, "send_once", side_effect=send)

    def open_score(self, wav, *, submit=False):
        request = {"sessionId": wav.parent.name}
        if submit:
            request.update(consent=True, apiKey="offline-fixture")
        result = app.process_scoring("/api/scoring/assess" if submit else "/api/scoring/review", request)
        for row in result["result"]["criteria"].values():
            self.assertEqual(row["score"], 6)
        return result["result"]

    def check_quotes(self, result, expected):
        for row in result["criteria"].values():
            self.assertEqual(row["evidence"], expected)

    def test_new_score_and_reopen_only_show_unique_timed_candidate_words(self):
        wav = self.recording()
        self.bind_source(wav)
        with self.provider(wav) as send:
            submitted = self.open_score(wav, submit=True)
            reopened = self.open_score(wav)
            self.assertEqual(submitted, reopened)
            self.assertEqual(reopened["sourceTranscript"], "verified")
            self.check_quotes(reopened, CAPTURED)
            self.assertEqual(send.call_count, 1)

    def test_a_receipt_can_use_a_later_sidecar_and_detect_changed_audio(self):
        wav = self.recording()
        replacement = self.recording(sample=1)
        with self.provider(wav) as send:
            original = self.open_score(wav, submit=True)
            self.assertNotIn("sourceTranscript", original)
            self.check_quotes(original, [])
            self.bind_source(wav)
            self.check_quotes(self.open_score(wav, submit=True), CAPTURED)
            wav.write_bytes(replacement.read_bytes())
            changed = self.open_score(wav)
            self.assertEqual(changed["sourceTranscript"], "rejected")
            self.check_quotes(changed, [])
            self.assertEqual(send.call_count, 1)

    def test_legacy_raw_or_score_only_receipts_keep_scores_without_binding(self):
        wav = self.recording()
        self.bind_source(wav)
        archive = wav.with_name("assessment-result.json")
        model = "legacy-fixture"
        with self.provider(wav) as send:
            archive.write_text(json.dumps({"providerReply": json.dumps(REPLY), "model": model}), encoding="utf-8")
            reopened = self.open_score(wav)
            self.assertEqual(reopened["sourceTranscript"], "rejected")
            self.check_quotes(reopened, [])
            formatted, _ = app.scoring.format_result(json.dumps(REPLY))
            archive.write_text(json.dumps({"result": json.loads(formatted), "model": model}), encoding="utf-8")
            legacy = self.open_score(wav)
            self.assertEqual(legacy["sourceTranscript"], "rejected")
            self.check_quotes(legacy, [])
            self.assertEqual(send.call_count, 0)

    def test_cross_session_source_does_not_block_or_resend_a_paid_score(self):
        wav = self.recording()
        other = self.recording(sample=1)
        sidecar = wav.with_name(source.FILENAME)
        sidecar.write_bytes(self.bind_source(other).read_bytes())
        with self.provider(wav) as send:
            submitted = self.open_score(wav, submit=True)
            self.assertEqual(submitted, self.open_score(wav, submit=True))
            self.assertEqual(submitted["sourceTranscript"], "rejected")
            self.check_quotes(submitted, [])
            self.assertEqual(send.call_count, 1)

    def test_binder_checks_wav_checksum_records_source_sha_and_refuses_overwrite(self):
        wav = self.recording()
        sidecar = wav.with_name(source.FILENAME)
        digest = source.fingerprint(wav.read_bytes())
        raw_source = ("\ufeff" + json.dumps({"version": 1, "turns": TURNS}, indent=2)
                      .replace("\n", "\r\n") + "\r\n").encode("utf-8")
        self.source_path.write_bytes(raw_source)
        command = [sys.executable, str(ROOT / "assessment_source.py"), "bind", str(wav),
                   str(self.source_path), "--expected-wav-sha256", digest]
        def run(*extra):
            return subprocess.run([*command, *extra], capture_output=True, text=True)
        self.assertEqual(run("--dry-run").returncode, 2)
        dry_run = run("--confirm-independent", "--dry-run")
        self.assertEqual(dry_run.returncode, 0, dry_run.stderr)
        self.assertFalse(sidecar.exists())
        bound = run("--confirm-independent")
        self.assertEqual(bound.returncode, 0, bound.stderr)
        data = json.loads(sidecar.read_bytes())
        self.assertEqual(data["sourceSha256"], source.fingerprint(self.source_path.read_bytes()))
        self.assertEqual(data["wavSha256"], digest)
        self.assertEqual(data["sourceJson"].encode("utf-8"), raw_source)
        self.assertEqual(source.load(wav, digest).turns, tuple(TURNS))
        self.assertEqual(run("--confirm-independent").returncode, 1)
        self.assertEqual(json.loads(sidecar.read_bytes()), data)
        with self.assertRaisesRegex(ValueError, "WAV SHA-256"):
            source.bind(wav, self.source_path, "0" * 64, dry_run=True)

    def test_malformed_source_role_and_wav_bounds_are_rejected(self):
        wav = self.recording()
        sidecar = self.bind_source(wav)
        original = json.loads(sidecar.read_bytes())
        digest = source.fingerprint(wav.read_bytes())
        for turns in (TURNS[1:], [{**TURNS[0], "role": "speaker1"}, *TURNS[1:]],
                      [TURNS[0], {**TURNS[1], "endMs": 1001}], [TURNS[1], TURNS[0]]):
            with self.subTest(turns=turns):
                raw = json.dumps({"version": 1, "turns": turns}).encode()
                sidecar.write_text(json.dumps({**original, "sourceJson": raw.decode(),
                                               "sourceSha256": source.fingerprint(raw)}), encoding="utf-8")
                self.assertEqual(source.load(wav, digest).status, "rejected")
        sidecar.write_text('{"version": 1, "version": 1}', encoding="utf8")
        self.assertEqual(source.load(wav, digest).status, "rejected")
        sidecar.write_bytes(bytes(source.MAX_BOUND_BYTES + 1))
        self.assertEqual(source.load(wav, digest).status, "rejected")

    def test_sidecar_text_and_role_edits_are_rejected_without_a_new_source_fingerprint(self):
        wav = self.recording()
        sidecar = self.bind_source(wav)
        original = json.loads(sidecar.read_bytes())
        digest = source.fingerprint(wav.read_bytes())
        self.assertEqual(source.load(wav, digest).status, "verified")
        for turns in ([TURNS[0], {**TURNS[1], "text": "I take the bus."}, *TURNS[2:]],
                      [{**TURNS[0], "role": "candidate"}, {**TURNS[1], "role": "examiner"}, *TURNS[2:]]):
            with self.subTest(turns=turns):
                edited = json.dumps({"version": 1, "turns": turns})
                sidecar.write_text(json.dumps({**original, "sourceJson": edited}), encoding="utf-8")
                self.assertEqual(source.load(wav, digest).status, "rejected")

    def test_sidecar_link_is_rejected(self):
        wav = self.recording()
        sidecar = self.bind_source(wav)
        redirected = sidecar.with_name("other-source.json")
        sidecar.rename(redirected)
        try:
            sidecar.symlink_to(redirected)
        except OSError as issue:
            self.skipTest(f"Host could not create a symlink: {issue}")
        self.assertEqual(source.load(wav, source.fingerprint(wav.read_bytes())).status, "rejected")

    def test_manual_scorer_checks_the_selected_wav_without_sending_sidecar(self):
        wav = self.recording()
        self.bind_source(wav)
        work = runpy.run_path(str(ROOT / "AI 口语估分.pyw"))["Panel"].work
        panel = SimpleNamespace(messages=Queue())
        def provider(payload, _):
            content = payload["messages"][0]["content"]
            self.assertEqual(base64.b64decode(content[-1]["input_audio"]["data"]), wav.read_bytes())
            self.assertNotIn("Local-only transcript provenance sentinel", json.dumps(payload))
            return json.dumps(REPLY), "offline-fixture"
        with patch.dict(work.__globals__, send_once=provider):
            work(panel, [wav.parent / name for name in app.SCORING_INPUTS], "offline-fixture")
        formatted, valid, status = panel.messages.get_nowait()
        self.assertTrue(valid, status)
        self.check_quotes(json.loads(formatted), CAPTURED)


if __name__ == "__main__":
    unittest.main()
