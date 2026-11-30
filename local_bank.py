"""Retrieve the pinned seasonal bank on the user's computer, only on request."""
import hashlib
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Lock
from urllib.request import urlopen

from import_studio import REVISION, convert, write_bank
import bank_transfer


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


def load_catalogue(bank_path=None, audit=None):
    directory = bank_path.parent if bank_path else bank_directory()
    try:
        state = bank_transfer.empty_state() if bank_path else bank_transfer.saved_state(directory)
        return bank_transfer.compose(directory, Path(__file__).parent, state, audit, bank_path)
    except FileNotFoundError:
        raise
    except (OSError, ValueError, KeyError, TypeError, AttributeError, sqlite3.Error) as exc:
        raise InvalidSupplement("Could not read the seasonal catalogue and its sources") from exc


def browser_script(bank_path=None):
    bank = load_catalogue(bank_path)
    # JSON data keys stay ordinary own properties, including reserved JavaScript names.
    data = json.dumps(bank, ensure_ascii=True, separators=(",", ":"))
    return ("const BANK = JSON.parse(" + json.dumps(data) + ");\n").encode("utf-8")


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
            read_bank(target)
            browser_script(target)
        except InvalidSupplement:
            raise
        except (OSError, ValueError, TypeError, KeyError):
            with TemporaryDirectory(prefix="speaking-studio-") as folder:
                source = Path(folder) / "data.js"
                notice = source.with_name("CONTENT_NOTICE.md")
                source.write_bytes(download_file(source.name, 1024 * 1024))
                notice.write_bytes(download_file(notice.name, 16 * 1024))
                if hashlib.sha256(notice.read_text(encoding="utf-8").encode()).hexdigest() != NOTICE_HASH:
                    raise ValueError("Unexpected content notice")
                write_bank(target, convert(source))
        if (target.parent / bank_transfer.DATABASE).is_file():
            bank_transfer.update(target.parent, Path(__file__).parent, {"files": {bank_transfer.BASE: read_bank(target)}},
                                 activate_studio=True)
