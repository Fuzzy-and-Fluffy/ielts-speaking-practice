"""Exercise durable progress across fresh server origins with isolated recording archives."""
from concurrent.futures import ThreadPoolExecutor
import http.client
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import uuid

SERVER = Path(__file__).resolve().parents[1] / "serve_examiner.py"
ROUTE = "/api/practice-history"
PAPER = """Example bank
Part 1
1. Do you enjoy walking?
2. Do you cook?
Part 2
Describe a place.
Where it is
Part 3
1. How do cities grow?
2. Why do people move?

2. This source note is not a question.
"""
STAMP = "2026-11-29T06:00:00Z"


class PracticeHistoryTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.env = {**os.environ, "LOCALAPPDATA": str(self.home / "profile"),
                    "SPEAKING_WORKBENCH_RECORDINGS_DIR": "", "IELTS_DESKTOP_TOKEN": "test-desktop-token"}
        self.root = self.home / "practice-recordings"
        self.root.mkdir()
        self.port = self.start()
        self.assertEqual(self.post(self.port, "/api/scoring/folder-save", {"path": str(self.root)})["ok"], True)

    def start(self):
        server = subprocess.Popen([sys.executable, "-B", str(SERVER), "--port", "0"], env=self.env,
                                  stdout=subprocess.PIPE, text=True)
        def stop():
            server.terminate()
            server.wait(timeout=10)
            server.stdout.close()
        self.addCleanup(stop)
        return int(server.stdout.readline().strip().rstrip("/").rsplit(":", 1)[1])

    def post(self, port, path, data, expected=200):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        try:
            conn.request("POST", path, json.dumps(data), {"Host": f"localhost:{port}", "Origin": f"http://localhost:{port}",
                         "Content-Type": "application/json", "X-IELTS-Desktop": "test-desktop-token"})
            resp = conn.getresponse()
            result = json.loads(resp.read())
            self.assertEqual(resp.status, expected, result)
            return result
        finally:
            conn.close()

    def archive(self, folder, labels, status="complete"):
        recorded = {"recordedAt": STAMP, "durationMs": 1000 * len(labels)}
        folder.mkdir(exist_ok=True)
        (folder / "session.json").write_text(json.dumps({**recorded, "status": status}))
        rows = [{"key": key, "label": label, "startMs": n * 1000, "endMs": (n+1) * 1000}
                for n, (key, label) in enumerate(labels)]
        (folder / "markers.json").write_text(json.dumps({**recorded, "segments": rows}))
        (folder / "paper.txt").write_text(PAPER)

    def test_live_updates_survive_new_port_concurrent_writers_and_retries(self):
        self.assertEqual(self.post(self.port, ROUTE, {}), {"ok": True, "items": []})
        other = self.start()
        self.assertNotEqual(self.port, other)
        rows = [{"part": 1, "text": "A question?"}, {"part": 2, "text": "Describe a place."}]
        with ThreadPoolExecutor(max_workers=6) as pool:
            writes = [pool.submit(self.post, port, ROUTE, row) for port in (self.port, other)
                      for row in rows * 3]
            for result in writes:
                self.assertEqual(result.result(), {"ok": True})
        self.assertEqual(self.post(self.start(), ROUTE, {}), {"ok": True, "items": rows})
        for bad in ({"part": True, "text": "Hello"}, {"part": 1, "text": "   "}, {"part": 3}):
            self.assertFalse(self.post(self.port, ROUTE, bad, expected=400)["ok"])

    def test_current_recorder_does_not_import_paused_navigation(self):
        sid = str(uuid.uuid4())
        path = f"/api/recordings/{sid}"
        self.post(self.port, path + "/start", {"recordedAt": STAMP, "mime": "audio/webm",
                  "paper": PAPER, "brief": "Synthetic assessment brief"})
        self.post(self.port, path + "/markers", {"recordedAt": STAMP, "durationMs": 1000, "segments": [
            {"key": "1-0", "label": "Part 1 · Do you enjoy walking?", "startMs": 0, "endMs": 1000}]})
        self.assertEqual(self.post(self.port, ROUTE, {}), {"ok": True, "items": []})
        self.post(self.port, ROUTE, {"part": 1, "text": "Do you cook?"})
        self.assertEqual(self.post(self.start(), ROUTE, {}), {"ok": True, "items": [
            {"part": 1, "text": "Do you cook?"}]})

    def test_preparation_is_reversible_atomic_and_independent_of_mock_history(self):
        questions = ["Do you cook?", "When do you cook?"]
        operation = {"part":1, "texts":questions, "prepared":True}
        self.post(self.port, ROUTE, operation)
        self.post(self.port, ROUTE, operation)
        self.assertEqual(self.post(self.start(), ROUTE, {}), {"ok":True, "items":[],
                         "prepared":[{"part":1, "text":q} for q in questions]})
        self.post(self.port, ROUTE, {"part":1,"text":questions[0]})
        self.post(self.port, ROUTE, {**operation,"texts":[questions[0], " "],"prepared":False}, expected=400)
        self.assertEqual(len(self.post(self.port, ROUTE, {})["prepared"]), 2)
        self.post(self.port, ROUTE, {**operation, "prepared":False, "texts":["DO YOU COOK.", questions[1]]})
        self.assertEqual(self.post(self.port, ROUTE, {}), {"ok":True, "items":[{"part":1, "text":questions[0]}]})
        for value in (None, 1, "true"):
            self.post(self.port, ROUTE, {**operation, "prepared":value}, expected=400)

    def test_archive_backfill_checks_actual_questions_and_recovers_independent_sessions(self):
        folder = self.root / str(uuid.uuid4())
        labels = [("0-0", "Introduction"), ("1-1", "Part 1 · Do you cook?"),
                  ("3-0", "Preparation"), ("5-0", "Part 2 · Were you there recently?"),
                  ("6-0", "Part 3 · How do cities grow?"),
                  ("6-0-followup", "Part 3 · A personalised follow-up")]
        self.archive(folder, labels)
        items = [{"part": 1, "text": "Do you cook?"}, {"part": 3, "text": "How do cities grow?"}]
        self.assertEqual(self.post(self.port, ROUTE, {}), {"ok": True, "items": items})
        self.archive(folder, labels + [("4-0", "Part 2 · Describe a place."),
                                      ("6-1", "Part 3 · A learner's unrelated reply")], status="partial")
        items.insert(1, {"part": 2, "text": "Describe a place."})
        self.assertEqual(self.post(self.port, ROUTE, {}), {"ok": True, "items": items, "incomplete": True})
        self.archive(folder, labels + [("4-0", "Part 2 · Describe a place.")])
        broken = self.root / str(uuid.uuid4())
        self.archive(broken, labels)
        (broken / "markers.json").write_text("incomplete JSON")
        self.assertEqual(self.post(self.port, ROUTE, {}), {"ok": True, "items": items, "incomplete": True})
        self.archive(broken, [("0-0", "Introduction")])
        self.assertEqual(self.post(self.start(), ROUTE, {}), {"ok": True, "items": items})
        # A new, empty destination must keep the old location available for backfill.
        new_root = self.home / "second-recordings"
        new_root.mkdir()
        self.post(self.port, "/api/scoring/folder-save", {"path": str(new_root)})
        self.archive(folder, [("1-0", "Part 1 · Do you enjoy walking?")])
        self.assertEqual(len(self.post(self.port, ROUTE, {})["items"]), 4)


if __name__ == "__main__":
    unittest.main()
