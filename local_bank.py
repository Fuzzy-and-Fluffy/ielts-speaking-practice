"""Retrieve the pinned seasonal bank on the user's computer, only on request."""
import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from urllib.request import urlopen

from import_studio import REVISION, convert, write_bank
from bank_evidence import attach_evidence
from seasonal_merge import merge_catalogues


RAW_URL = f"https://raw.githubusercontent.com/WendyCoding31/ielts-speaking-studio/{REVISION}"
NOTICE_HASH = "ea1436e77e6373e4f6a930287f291ac6227bbcb194501c2671652df8289b85ee"
_install_lock = Lock()


class InvalidSupplement(ValueError):
    pass


def bank_directory():
    override = os.environ.get("SPEAKING_WORKBENCH_BANK_DIR")
    if override:
        return Path(override).resolve()
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share")
    return base / "IELTS Speaking Workbench" / "Question Banks"


def read_bank(path):
    bank = json.loads(path.read_text(encoding="utf-8-sig"))
    if bank["source"]["season"] != "2026-09" or not bank["part1"] or not bank["cards"]:
        raise ValueError("Invalid seasonal bank")
    return bank


def merge_recall(bank, supplement):
    if supplement["season"] != bank["source"]["season"]:
        raise ValueError("Recall supplement has a different season")
    for section in ("part1", "cards"):
        bank[section].extend(supplement[section])
    bank["recall"] = {key: supplement[key] for key in ("updated", "wording", "reports")}


def load_catalogue(bank_path=None, audit=None):
    path = bank_path or bank_directory() / "studio-2026-09.json"
    bank = read_bank(path)
    supplement = path.with_name("recall-2026-09.json")
    if not supplement.exists() and not os.environ.get("IELTS_DESKTOP_TOKEN"):
        # The development checkout also supports its bundled recall supplement.
        supplement = Path(__file__).with_name("recall-2026-09.json")
    if supplement.is_file():
        try:
            recall = json.loads(supplement.read_text(encoding="utf-8-sig"))
            merge_recall(bank, recall)
            overlap_path = supplement.with_name("recall-overlap-2026-09.json")
            overlap = (json.loads(overlap_path.read_text(encoding="utf-8-sig"))
                       if overlap_path.is_file() else {"topics": {}, "sources": {}})
            attach_evidence(bank, recall, overlap)
        except (OSError, ValueError, TypeError, KeyError) as exc:
            raise InvalidSupplement("Invalid local recall supplement") from exc
    files = [Path(__file__).with_name(name) for name in
             ("seasonal-catalog-2026-09.json", "exam-catalog-2026-09.json")]
    for name in ("seasonal-private-2026-09.json", "question-aliases-2026-09.json"):
        personal = path.with_name(name)
        if personal.exists():
            files.append(personal)
    try:
        overlays = [json.loads(file.read_text(encoding="utf-8-sig")) for file in files]
        source_links = json.loads(Path(__file__).with_name("public-source-links.json").read_text(encoding="utf-8-sig"))
        return merge_catalogues(bank, overlays, audit, source_links)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise InvalidSupplement("Could not read the seasonal catalogue and its sources") from exc


def browser_script(bank_path=None):
    bank = load_catalogue(bank_path)
    return ("const BANK = " + json.dumps(bank, ensure_ascii=True) + ";\n").encode("utf-8")


def download_file(name, limit):
    with urlopen(f"{RAW_URL}/{name}", timeout=20) as response:
        data = response.read(limit + 1)
    if not data or len(data) > limit:
        raise ValueError("Downloaded file has an unexpected size")
    return data


def install():
    target = bank_directory() / "studio-2026-09.json"
    with _install_lock:
        try:
            browser_script(target)
            return
        except InvalidSupplement:
            raise
        except (OSError, ValueError, TypeError, KeyError):
            pass
        with TemporaryDirectory(prefix="speaking-studio-") as folder:
            source = Path(folder) / "data.js"
            notice = source.with_name("CONTENT_NOTICE.md")
            source.write_bytes(download_file(source.name, 1024 * 1024))
            notice.write_bytes(download_file(notice.name, 16 * 1024))
            if hashlib.sha256(notice.read_text(encoding="utf-8").encode()).hexdigest() != NOTICE_HASH:
                raise ValueError("Unexpected content notice")
            write_bank(target, convert(source))
