import argparse
from pathlib import Path
from app_version import VERSION
from local_bank import browser_script

root = Path(__file__).resolve().parent
parser = argparse.ArgumentParser(description="Build the examiner with the locally imported Speaking Studio bank.")
parser.add_argument("--bank", type=Path, help="Path to the imported Studio JSON")
parser.add_argument("--shell-only", action="store_true", help="Build the distributable page without reading private data")
args = parser.parse_args()
if not args.shell_only:
    script = root / "studio-bank.js"
    try:
        data = browser_script(args.bank)
    except FileNotFoundError:
        parser.exit(1, "For offline file use, import the seasonal bank first. For the desktop app, use --shell-only.\n")
    script.with_suffix(".tmp").write_bytes(data)
    script.with_suffix(".tmp").replace(script)
page = (root / "examiner.html.in").read_text(encoding="utf-8")
panel = "<!-- TALK_PANEL -->"
assert page.count(panel) == 1, "Missing or duplicate voice panel"
page = page.replace(panel, (root / "talk.html").read_text(encoding="utf-8"))
for slot, filename in {
    "STYLE": "style.css", "AUTOSAVE": "autosave.js", "RECORDER": "recorder.js",
    "EXAMINER_AUDIO": "examiner-audio.js", "LIVE_EXAMINER": "live-examiner.js", "EXAMINER_READER": "examiner-reader.js",
    "TALK_STYLE": "talk.css", "TALK_REVIEW": "talk-review.js", "TALK": "talk.js",
    "TALK_VOICE_NOTES": "talk-voice-notes.js",
    "TALK_CAPTURE": "talk-capture.js", "TALK_HISTORY": "talk-history.js",
    "SCORE": "score.js", "CATALOG": "catalog.js", "BANK_IMPORT": "bank-import.js", "APP": "app.js", "PRACTICE": "practice-progress.js", "WEB_SCORE": "web-score.js",
}.items():
    marker = f"/* {slot} */"
    assert page.count(marker) == 1, f"Missing or duplicate {slot} slot"
    page = page.replace(marker, (root / filename).read_text(encoding="utf-8"))
(root / "IELTS Speaking.html").write_text(page.replace("__APP_VERSION__", VERSION), encoding="utf-8")
