"""Exercise new and legacy assessment briefs at the saved-audio payload entry point."""
import base64
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import speaking_assessment as scoring


LEGACY = {
    "When you can hear the supplied recording": (
        "First establish the input available. Use mode audio only if you can actually hear the supplied recording. "
        "A file name, attachment icon or automatic transcript alone is insufficient. If you cannot listen, request a "
        "transcript. If no usable recording or transcript is available, ask for one and stop without scoring."
    ),
    "For each rated criterion": (
        "For each rated criterion give concrete examples from different parts where available; identify the relevant "
        "part, quote the candidate accurately or describe a specific audible moment, explain why it supports the band, "
        "and suggest one improvement. Include an mm:ss timestamp for each observation when genuinely available; "
        "otherwise use null. Report limitations, missing sections and uncertainty for each criterion. Never invent "
        "words, timestamps or audio evidence."
    ),
    "Each evidence entry": (
        'Each evidence entry has the shape {"time": "02:15", "observation": "Part and specific example, explanation and '
        'feedback."}. Use the actual time or null.'
    ),
}
PAPER = "\n\n".join(("Part 1: Read this quote aloud.", *LEGACY.values()))


def fresh_brief(language):
    script = """
const fs = require("node:fs");
const vm = require("node:vm");
const code = fs.readFileSync("score.js", "utf8");
const scorecard = vm.runInNewContext(code + "\\nScorecard");
process.stdout.write(scorecard.prompt(process.argv[1], process.argv[2]));
"""
    return subprocess.run(
        ["node", "-e", script, language, PAPER], cwd=ROOT, check=True, capture_output=True
    ).stdout.decode("utf-8")


class SavedScorePrompt(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.audio, self.markers, self.brief = [
            Path(directory) / name for name in ("recording.wav", "markers.json", "assessment.txt")
        ]
        with wave.open(str(self.audio), "wb") as wav:
            wav.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
            wav.writeframes(bytes(32000))
        self.markers.write_text(json.dumps({
            "durationMs": 1000, "segments": [{"label": "Part 1", "startMs": 0, "endMs": 1000}],
            "answerWindows": [{"startMs": 100, "endMs": 900}],
        }), encoding="utf-8")

    def prepared_brief(self, brief, *, recorded_windows):
        original = brief.encode("utf-8-sig")
        self.brief.write_bytes(original)
        payload = scoring.prepare([self.audio, self.markers, self.brief], recorded_windows=recorded_windows)
        self.assertEqual(self.brief.read_bytes(), original)
        self.assertEqual(payload["model"], scoring.MODEL)
        content = payload["messages"][0]["content"]
        self.assertEqual(base64.b64decode(content[-1]["input_audio"]["data"]), self.audio.read_bytes())
        return content[0]["text"]

    def test_legacy_and_new_briefs_prepare_identically(self):
        for language, newline in (("zh", "\n"), ("en", "\r\n")):
            with self.subTest(language=language):
                fresh = fresh_brief(language)
                head, boundary, paper = fresh.partition("\n\nInterview paper / 本场试题\n\n")
                self.assertEqual(paper, PAPER)
                blocks = head.split("\n\n")
                for start, old in LEGACY.items():
                    position, = (i for i, block in enumerate(blocks) if block.startswith(start))
                    blocks[position] = old
                legacy = ("\n\n".join(blocks) + boundary + paper).replace("\n", newline)
                expected = fresh.replace("\n", newline)
                self.assertEqual(
                    self.prepared_brief(fresh, recorded_windows=True), fresh,
                    "A fresh scoring brief must pass through the normal entry point unchanged",
                )
                self.assertEqual(
                    self.prepared_brief(legacy, recorded_windows=False), expected,
                    "A legacy scoring brief must use the same current prompt without modifying its paper",
                )

    def test_custom_brief_is_unchanged(self):
        custom = ("Custom scoring brief: fluency lexical grammar pronunciation\n\n"
                  + "\n\n".join(LEGACY.values()) + "\n\nInterview paper / 本场试题\n\n" + PAPER)
        self.assertEqual(self.prepared_brief(custom, recorded_windows=True), custom)


if __name__ == "__main__":
    unittest.main()
