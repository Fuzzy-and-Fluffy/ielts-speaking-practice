"""Import the September–December 2026 Speaking Studio questions for local practice."""

import argparse
import hashlib
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile


REVISION = "a261b4bc566594b6f70041285d88a2e010d7cfcc"
SOURCE_URL = f"https://github.com/WendyCoding31/ielts-speaking-studio/blob/{REVISION}"
DATA_SHA256 = "85359c660fa7baa18c546411e16d6b50617ffa1fcf952b0e019eec556e252914"


def convert(data_file):
    # Universal newlines make the upstream fingerprint portable across Git checkouts.
    text = data_file.read_text(encoding="utf-8")
    if hashlib.sha256(text.encode("utf-8")).hexdigest() != DATA_SHA256:
        raise ValueError(f"Unexpected question bank. Use data.js from revision {REVISION}.")
    rows = json.loads(text.split("window.SEED_SETS = ", 1)[1].rstrip().removesuffix(";"))
    topics, cards = [], []
    for row in rows:
        if row["part"] == 1:
            topics.append({"topic": row["topic"], "questions": [q["q"] for q in row["questions"]]})
        else:
            cards.append({
                "title": row["topic"],
                "prompt": row["cue"],
                "bullets": row["bullets"],
                "discussion": [q["q"] for q in row["part3"]],
                "bridge": "your experience",
            })
    return {
        "part1": topics,
        "cards": cards,
        "source": {
            "name": "Speaking Studio",
            "season": "2026-09",
            "revision": REVISION,
            "url": f"{SOURCE_URL}/data.js",
            "noticeUrl": f"{SOURCE_URL}/CONTENT_NOTICE.md",
            "notice": data_file.with_name("CONTENT_NOTICE.md").read_text(encoding="utf-8"),
            "examinerScript": "The examiner transitions are supplied by the local workbench.",
        },
    }


def write_bank(path, bank):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as handle:
            temporary = Path(handle.name)
            json.dump(bank, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("data_file", type=Path, help="Speaking Studio's data.js next to CONTENT_NOTICE.md")
    parser.add_argument("--output", type=Path, help="Override the local question-bank file")
    args = parser.parse_args()
    output = args.output
    if output is None:
        if not os.environ.get("LOCALAPPDATA"):
            parser.error("Supply --output when LOCALAPPDATA is unavailable.")
        output = Path(os.environ["LOCALAPPDATA"]) / "IELTS Speaking Workbench" / "Question Banks" / "studio-2026-09.json"
    try:
        bank = convert(args.data_file)
        write_bank(output, bank)
    except (OSError, ValueError) as error:
        parser.exit(1, f"Import failed: {error}\n")
    print(f"Imported {len(bank['part1'])} Part 1 topics and {len(bank['cards'])} linked Part 2/3 cards.")


if __name__ == "__main__":
    main()
