"""Build the release's question-only materials from a reviewed local seasonal package."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import bank_transfer as bank
from import_studio import REVISION, SOURCE_URL


def pick(row, keys):
    return {key: row[key] for key in keys if key in row}


def studio_questions(raw):
    if raw["source"].get("revision") != REVISION or raw["source"].get("url") != SOURCE_URL + "/data.js":
        raise ValueError("The Studio revision is not the reviewed seasonal source")
    notice = (ROOT / "licenses/Speaking-Studio-CONTENT_NOTICE.md").read_text(encoding="utf-8")
    if sha256(notice.encode()).hexdigest() != "ea1436e77e6373e4f6a930287f291ac6227bbcb194501c2671652df8289b85ee":
        raise ValueError("The original Studio notice differs from the reviewed version")
    return {
        "source":{"name":"Speaking Studio", "season":bank.SEASON, "revision":REVISION,
                  "url":SOURCE_URL + "/data.js", "noticeUrl":SOURCE_URL + "/CONTENT_NOTICE.md", "notice":notice,
                  "examinerScript":"The examiner transitions are supplied by the local workbench."},
        "part1":[pick(row, ("topic", "questions")) for row in raw["part1"]],
        "cards":[pick(row, ("title", "prompt", "bullets", "discussion", "bridge")) for row in raw["cards"]],
    }


def question_catalogue(raw, published_sources):
    # Use previously reviewed publisher records and canonical URLs. Local report
    # titles, handles, search strings and signed share parameters never enter this map.
    sources, ids = {}, {}
    for number, key in enumerate(sorted(raw["sources"]), 1):
        ids[key] = f"source{number:02d}"
        record = published_sources[key]
        target = urlsplit(record["url"])
        if target.scheme != "https" or target.query or target.username or target.password or not target.hostname:
            raise ValueError("The approved catalogue needs a canonical public source URL")
        sources[ids[key]] = pick(record, ("source", "region", "date", "dateKind", "url", "citationStatus"))

    def with_sources(row, keys):
        return {**pick(row, keys), "sources":[ids[key] for key in row["sources"]]}

    entries = []
    for item in raw["entries"]:
        entry = with_sources(item, ("part", "title", "aliases", "bullets"))
        if "questions" in item:
            entry["questions"] = [with_sources(q, ("text", "aliases", "wording")) for q in item["questions"]]
        if "discussionThemes" in item:
            entry["discussionThemes"] = [with_sources(t, ("text",)) for t in item["discussionThemes"]]
        entries.append(entry)
    return {"season":bank.SEASON, "sources":sources, "entries":entries}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    packet = bank.read_json(args.package)
    if packet.get("format") != bank.FORMAT:
        parser.error("Choose a complete seasonal package.")
    files = packet["files"]
    sources = {**bank.read_json(ROOT / bank.OVERLAYS[1])["sources"], **bank.read_json(bank.FINGERPRINTS)["sources"]}
    result = {"season":bank.SEASON, "studio":studio_questions(files[bank.BASE])}
    for key, name in bank.SHARED_COMPONENTS.items():
        if key != "studio":
            result[key] = question_catalogue(files[name], sources)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
