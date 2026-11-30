"""Check the actual offline bank's questions, order, cue points, credits and source links."""
import hashlib
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import bank_transfer as transfer


def run():
    with TemporaryDirectory() as folder:
        bank = transfer.compose(Path(folder), ROOT, transfer.empty_state())
    topics, cards = bank["part1"], bank["cards"]
    assert (len(topics), sum(len(t["questions"]) for t in topics), len(cards),
            sum(len(c["discussion"]) for c in cards)) == (53, 380, 81, 663)
    matrix = [[(t["topic"], t["questions"]) for t in topics],
              [(c["prompt"], c["bullets"], c["discussion"]) for c in cards]]
    digest = hashlib.sha256(json.dumps(matrix, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
    assert digest == "b1f60723f160cdc40aabf30df69e2d98bcad8527f427e607538d817691f2af09"
    assert all(c["bullets"] for c in cards)
    assert bank["source"]["name"] == "Speaking Studio"
    for items, key in ((topics, "questions"), (cards, "discussion")):
        for row in items:
            assert set(row[key]) == set(row["questionEvidence"])
            for records in [row["evidence"], *row["questionEvidence"].values()]:
                assert records
                for record in records:
                    url = urlsplit(record["url"])
                    assert record["source"] and url.scheme == "https" and url.hostname
                    assert not url.query and not url.username and not url.password
    print("PASS: offline 53/380/81/663; ordered question and bullet digest, cue coverage and source URLs verified.")


if __name__ == "__main__":
    run()
