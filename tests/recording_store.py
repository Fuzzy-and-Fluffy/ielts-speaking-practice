"""Integration tests for saving synthetic recordings to a disposable local folder."""
import http.client
import io
import json
from pathlib import Path
import subprocess
import sys
import os
import tempfile
import unittest
import uuid
import wave

SERVER = Path(__file__).resolve().parents[1] / "serve_examiner.py"


class RecordingStore(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.key = str(uuid.uuid4())
        self.folder = Path(self.tmp.name) / self.key
        self.start_server()
        self.start = dict(recordedAt="2026-11-25T10:00:00Z", mime="audio/webm;codecs=opus",
                          paper="questions\n", brief="assessment")

    def start_server(self):
        self.server = subprocess.Popen([sys.executable, str(SERVER), "--port", "0"],
                                       env={**os.environ, "SPEAKING_WORKBENCH_RECORDINGS_DIR": self.tmp.name},
                                       stdout=subprocess.PIPE, text=True)
        self.addCleanup(self.stop_server, self.server)
        self.origin = self.server.stdout.readline().strip().rstrip("/")
        self.port = int(self.origin.rsplit(":", 1)[1])

    def stop_server(self, proc):
        if proc.poll() is None:
            proc.kill()
        proc.wait(timeout=10)
        proc.stdout.close()

    def post(self, action, value, *, origin=None, host=None, sid=None):
        mime = "application/json"
        if isinstance(value, bytes):
            mime = "audio/wav" if action == "wav" else "application/octet-stream"
        else:
            value = json.dumps(value).encode()
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=4)
        try:
            conn.request("POST", "/api/recordings/" + (sid or self.key) + "/" + action, value,
                         {"Origin": origin or self.origin, "Host": host or "localhost:" + str(self.port), "Content-Type":mime})
            response = conn.getresponse()
            return response.status, json.loads(response.read())
        finally:
            conn.close()

    def ok(self, action, value):
        status, reply = self.post(action, value)
        self.assertEqual((status, reply["ok"]), (200, True), reply)
        return reply

    def markers(self, end):
        return dict(recordedAt=self.start["recordedAt"], durationMs=end,
                    segments=[dict(key="part1", label="Test question", startMs=0, endMs=end)])

    def test_crash_and_finish(self):
        self.assertEqual(Path(self.ok("start", self.start)["folder"]), self.folder)
        self.ok("start", self.start)
        self.ok("chunks/0", b"first")
        self.ok("markers", self.markers(750))
        self.stop_server(self.server)
        self.assertEqual((self.folder / "recording.webm").read_bytes(), b"first")
        self.assertEqual(json.loads((self.folder / "session.json").read_bytes())["status"], "partial")
        self.assertEqual(json.loads((self.folder / "markers.json").read_bytes())["durationMs"], 750)
        self.assertEqual((self.folder / "assessment.txt").read_text(), "assessment")
        self.start_server()
        self.ok("start", self.start)
        self.assertEqual(self.post("start", {**self.start, "paper":"another paper"})[0], 409)
        self.ok("chunks/0", b"first")
        self.assertEqual(self.post("chunks/0", b"other")[0], 409)
        self.assertEqual(self.post("chunks/2", b"third")[0], 409)
        # Simulate host loss between a partial append and its chunk-index commit.
        with (self.folder / "recording.webm").open("ab") as stream:
            stream.write(b"se")
        self.ok("chunks/1", b"second")
        self.assertEqual((self.folder / "recording.webm").read_bytes(), b"firstsecond")
        self.assertEqual(self.post("markers", self.markers(500))[0], 409)
        updated = {**self.markers(1000), "material":{"paper":"updated questions", "brief":"updated assessment"}}
        self.assertEqual(self.post("markers", {**updated, "material":{"paper":42}})[0], 400)
        self.ok("markers", updated)
        self.ok("markers", updated)
        self.ok("start", self.start)
        self.assertEqual((self.folder / "paper.txt").read_text(), "updated questions")
        self.assertEqual((self.folder / "assessment.txt").read_text(), "updated assessment")
        self.assertNotIn("material", json.loads((self.folder / "markers.json").read_bytes()))
        conflict = {**updated, "material":{"paper":"old order", "brief":"old assessment"}}
        self.assertEqual(self.post("markers", conflict)[0], 409)
        close = {"chunkCount":2, "durationMs":1000}
        self.assertEqual(self.post("finish", close)[0], 409)
        self.assertEqual(self.post("wav", b"not a WAV")[0], 400)
        wav = io.BytesIO()
        with wave.open(wav, "wb") as f:
            f.setparams((1, 2, 16000, 0, "NONE", ""))
            f.writeframes(bytes(32000))
        self.ok("wav", wav.getvalue())
        self.assertEqual(self.post("finish", {**close, "chunkCount":1})[0], 409)
        self.ok("finish", close)
        self.ok("finish", close)
        self.ok("markers", updated)
        self.assertEqual(self.post("markers", conflict)[0], 409)
        self.assertEqual(self.post("chunks/2", b"trailing")[0], 409)
        self.assertEqual(json.loads((self.folder / "session.json").read_bytes())["status"], "complete")
        self.assertEqual((self.folder / "recording.wav").read_bytes(), wav.getvalue())

    def test_only_loopback_page_can_write(self):
        self.assertEqual(self.post("start", self.start, origin="null")[0], 403)
        self.assertEqual(self.post("start", self.start, host="example.com", origin="http://example.com")[0], 403)
        self.assertEqual(self.post("start", self.start, sid="../wrong")[0], 404)
        self.assertEqual(list(Path(self.tmp.name).iterdir()), [])
        self.ok("start", self.start)
        conn = http.client.HTTPConnection("localhost", self.port)
        try:
            conn.request("GET", "/api/recordings/" + self.key + "/paper.txt")
            self.assertEqual(conn.getresponse().status, 404)
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
