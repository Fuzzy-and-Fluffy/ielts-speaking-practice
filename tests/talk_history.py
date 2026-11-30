"""Real loopback archive with known synthetic PCM and a disposable recording directory."""
from contextlib import closing
import http.client
import io
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from uuid import uuid4
import wave


ROOT = Path(__file__).resolve().parents[1]


class Archive(unittest.TestCase):
    def setUp(self):
        self.workspace = tempfile.TemporaryDirectory()
        self.addCleanup(self.workspace.cleanup)
        self.session = str(uuid4())
        self.token = "local-history-test"
        self.start = {"startedAt": "2026-11-29T20:00:00+11:00", "sampleRate": 24000}
        self.learner = tuple(range(240))
        self.mix = tuple(10000 + n for n in self.learner)
        self.chunk = struct.pack("<480h", *(v for pair in zip(self.learner, self.mix) for v in pair))
        self.launch()

    def launch(self):
        env = {**os.environ, "SPEAKING_WORKBENCH_RECORDINGS_DIR": self.workspace.name, "IELTS_DESKTOP_TOKEN": self.token}
        proc = subprocess.Popen([sys.executable, "-B", str(ROOT / "serve_examiner.py"), "--port", "0"],
                                stdout=subprocess.PIPE, text=True, env=env)
        self.proc = proc
        self.addCleanup(self.stop, proc)
        self.url = proc.stdout.readline().strip().rstrip("/")
        self.port = int(self.url.rsplit(":", 1)[1])

    @staticmethod
    def stop(proc):
        if proc.poll() is None:
            proc.kill()
        proc.wait(timeout=10)
        proc.stdout.close()

    def post(self, action, payload, *, key=None, error=None, method="POST", deny=False):
        path = "/api/talk-history/" + (action if action == "list" else (key or self.session) + "/" + action)
        headers = {"Origin": self.url, "Host": f"localhost:{self.port}", "X-IELTS-Desktop": self.token}
        body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        headers["Content-Type"] = "application/octet-stream" if isinstance(payload, bytes) else "application/json"
        if deny:
            headers.pop("X-IELTS-Desktop")
            # Denied on headers. Do not race a socket close against the request body.
            headers["Content-Length"] = str(len(body))
            body = None
        with closing(http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)) as client:
            client.request(method, path, body, headers)
            result = client.getresponse()
            data = result.read()
            self.assertEqual(result.status, error or 200, data[:150])
            if error:
                return
            self.assertEqual(result.getheader("Cache-Control"), "no-store")
            if result.getheader("Content-Type") == "audio/wav":
                with wave.open(io.BytesIO(data)) as audio:
                    self.assertEqual((audio.getnchannels(), audio.getframerate()), (1, 24000))
                    return struct.unpack("<" + str(audio.getnframes()) + "h", audio.readframes(audio.getnframes()))
            value = json.loads(data)
            self.assertTrue(value["ok"])
            return value

    def test_persist_and_seek_after_restart(self):
        self.assertEqual(self.post("list", {})["sessions"], [])
        self.post("start", self.start)
        self.post("start", self.start)
        self.post("start", {**self.start, "sampleRate": 16000}, error=409)
        self.post("chunks/0", self.chunk)
        self.post("chunks/0", self.chunk)
        self.post("chunks/0", self.chunk[::-1], error=409)
        self.post("chunks/2", self.chunk, error=409)
        first = {"id": "learner-one", "startMs": 1, "endMs": 9}
        self.post("turns", {"turns": [first]})
        self.post("turns", {"turns": [first, first]})
        self.post("turns", {"turns": [{**first, "endMs": 11}]}, error=400)
        self.post("turns", {"turns": [{**first, "endMs": 7}]}, error=409)
        self.stop(self.proc)
        folder = Path(self.workspace.name) / "Free Talk" / self.session
        # Simulate a crash between appending the first track and committing the chunk index.
        with (folder / "learner.wav").open("ab") as output:
            output.write(struct.pack("<2h", self.learner[0], self.learner[1]))
        self.launch()
        self.assertEqual(self.post("list", {})["sessions"][0]["status"], "partial")
        self.assertEqual(self.post("audio", {"track": "learner"}), self.learner)
        self.post("finish", {"chunkCount": 2}, error=409)
        self.post("chunks/1", self.chunk)
        self.post("finish", {"chunkCount": 2})
        self.post("finish", {})
        self.post("chunks/2", self.chunk, error=409)
        self.post("chunks/1", self.chunk)
        self.post("turns", {"turns": [first]})
        self.assertEqual(self.post("audio", {"track": "learner", "startMs": 1, "endMs": 9}), self.learner[24:216])
        self.assertEqual(self.post("audio", {"track": "mix"}), self.mix * 2)
        for data in ({"track": "other"}, {"track": "mix", "startMs": -1},
                     {"track": "learner", "endMs": 21}, {"track": "mix", "startMs": 10, "endMs": 10}):
            self.post("audio", data, error=400 if data["track"] == "other" else 416)
        review = {"count": 1, "data": {"edits": [{"original": "example", "anchor": {"turnId": "learner-one"}}]}}
        self.post("review", {"review": review})
        self.post("review", {"review": review})
        self.post("review", {"review": {**review, "count": 2}}, error=409)
        self.stop(self.proc)
        self.launch()
        detail = self.post("detail", {})
        self.assertEqual(detail["review"], review)
        self.assertEqual(detail["turns"], [first])
        self.assertEqual((detail["status"], detail["durationMs"], detail["hasReview"]), ("complete", 20, True))
        self.assertEqual(json.loads((folder / "review.json").read_bytes()), review)
        with wave.open(str(folder / "conversation.wav")) as wav:
            self.assertEqual(wav.getnframes(), 480)
        other = str(uuid4())
        self.post("start", {**self.start, "startedAt": "2026-11-29T10:00:00Z"}, key=other)
        self.assertEqual([row["id"] for row in self.post("list", {})["sessions"]], [other, self.session])

    def test_archive_privacy(self):
        self.post("list", {}, error=403, deny=True)
        self.post("start", self.start, error=403, deny=True)
        self.post("start", self.start)
        self.post("chunks/0", self.chunk)
        self.post("audio", {"track": "mix"}, error=403, deny=True)
        self.post("audio", {}, method="GET", error=404)
        self.post("detail", {}, key="../secret", error=404)


if __name__ == "__main__":
    unittest.main()
