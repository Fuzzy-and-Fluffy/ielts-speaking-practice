"""A downloaded official preview remains available after restart and a failed download can be retried."""
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import serve_examiner


class VoiceCacheTests(unittest.TestCase):
    def test_offline_after_first_download(self):
        sample = b"fLaC" + b"fixture"
        with tempfile.TemporaryDirectory() as profile, patch.dict(os.environ, {"LOCALAPPDATA": profile}):
            with patch.object(serve_examiner, "urlopen", return_value=io.BytesIO(sample)) as download:
                self.assertEqual(serve_examiner.voice_preview("cedar"), sample)
                download.assert_called_once_with("https://cdn.openai.com/API/voice-previews/cedar.flac", timeout=10)
            with patch.object(serve_examiner, "urlopen", side_effect=OSError("offline")):
                self.assertEqual(serve_examiner.voice_preview("cedar"), sample)
                with self.assertRaises(OSError):
                    serve_examiner.voice_preview("alloy")

    def test_invalid_download_is_not_cached(self):
        with tempfile.TemporaryDirectory() as profile, patch.dict(os.environ, {"LOCALAPPDATA": profile}):
            with patch.object(serve_examiner, "urlopen", return_value=io.BytesIO(b"error page")):
                with self.assertRaises(ValueError):
                    serve_examiner.voice_preview("ash")
            self.assertFalse(list(Path(profile).rglob("*.flac")))


if __name__ == "__main__":
    unittest.main()
