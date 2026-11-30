"""Local question materials and matching of lines supplied by the learner."""
from contextlib import closing
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import unicodedata
from urllib.parse import urlsplit

from bank_evidence import attach_evidence
from seasonal_merge import merge_catalogues


SEASON = "2026-09"
BASE = "studio-2026-09.json"
RECALL = "recall-2026-09.json"
OVERLAP = "recall-overlap-2026-09.json"
LINKS = "public-source-links.json"
OVERLAYS = ("seasonal-catalog-2026-09.json", "exam-catalog-2026-09.json",
            "shared-practice-2026-09.json", "seasonal-private-2026-09.json", "question-aliases-2026-09.json")
INDEXES = (*OVERLAYS[:2], LINKS)
SHARED_BANK = "shared-bank-2026-09.json"
SHARED_COMPONENTS = {"studio":BASE, "exam":OVERLAYS[1], "seasonal":OVERLAYS[3], "aliases":OVERLAYS[4]}
FILES = {BASE, RECALL, OVERLAP, LINKS, *OVERLAYS}
FORMAT = "ielts-speaking-practice-bank-v1"
FINGERPRINTS = Path(__file__).with_name("question-fingerprints-2026-09.json")
DATABASE = "local-imports.sqlite3"
MAX_BYTES = 4 * 1024 * 1024


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def loose_files(directory, catalog_directory, overrides=()):
    result = {}
    packaged = {}
    shared = catalog_directory / SHARED_BANK
    if shared.is_file():
        material = read_json(shared)
        if material["season"] != SEASON:
            raise ValueError("Unexpected shared-bank season")
        packaged = {name: material[key] for key, name in SHARED_COMPONENTS.items()}
    for name in FILES:
        if name in overrides or (name == OVERLAP and RECALL in overrides):
            continue
        file = directory / name
        if not file.is_file() and name in packaged:
            result[name] = packaged[name]
            continue
        can_fallback = name in (*INDEXES, OVERLAYS[2], RECALL) or (
            name == OVERLAP and not (directory / RECALL).is_file())
        if not file.is_file() and can_fallback:
            file = catalog_directory / name
        if file.is_file():
            result[name] = read_json(file)
    return result


def fingerprint(text):
    normalized = " ".join(unicodedata.normalize("NFKC", text).split()).casefold()
    return "sha256:" + hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def match_lines(lines, index):
    known = set()
    for entry in index["entries"]:
        known.update(q["hash"] for q in entry.get("questions", []))
        known.update(entry.get("bulletHashes", []))
        if entry.get("cueHash"):
            known.add(entry["cueHash"])
    found, unmatched = {}, 0
    for line in lines:
        if not isinstance(line, str):
            raise ValueError("Invalid question text")
        line = line.strip()
        if not line:
            continue
        for text in (line, re.sub(r"^(?:[-*•]\s+|\d{1,4}[.)、）]\s*)", "", line)):
            key = fingerprint(text)
            if key in known:
                found.setdefault(key, text)
                break
        else:
            unmatched += 1
    entries = []
    for entry in index["entries"]:
        questions = [{"text": found[q["hash"]], "sources": q["sources"], "aliases": q.get("aliases", []),
                      **({"wording": q["wording"]} if q.get("wording") else {})}
                     for q in entry.get("questions", []) if q["hash"] in found]
        cue = found.get(entry.get("cueHash"))
        bullet_keys = entry.get("bulletHashes", [])
        bullets = [found[k] for k in bullet_keys] if bullet_keys and all(k in found for k in bullet_keys) else []
        if questions or cue or bullets:
            names = list(entry.get("aliases", []))
            if cue:
                names.append(entry["title"])
            entries.append({"part": entry["part"], "title": cue or entry["title"], "aliases": names,
                            "sources": entry["sources"], "questions": questions, "bullets": bullets,
                            "matchedCue": bool(cue)})
    return found, unmatched, {"season": SEASON, "sources": index["sources"], "entries": entries}


def check_urls(value):
    if isinstance(value, list):
        for item in value:
            check_urls(item)
    elif isinstance(value, dict):
        for key, child in value.items():
            if key.lower().endswith("url"):
                if not isinstance(child, str):
                    raise ValueError("Invalid source URL")
                parsed = urlsplit(child)
                if parsed.scheme not in ("http", "https") or not parsed.hostname or any(c.isspace() for c in child):
                    raise ValueError("A source must have an HTTP or HTTPS URL")
            elif isinstance(child, (list, dict)):
                check_urls(child)


def text_list(value):
    if not isinstance(value, list) or not all(isinstance(s, str) and s.strip() for s in value):
        raise ValueError("Expected a list of question wording")
    return value


def validate_materials(files):
    check_urls(files)
    for name in (BASE, RECALL):
        if name not in files:
            continue
        for section, heading, children in (("part1", "topic", "questions"), ("cards", "prompt", "discussion")):
            rows = files[name][section]
            if not isinstance(rows, list):
                raise ValueError("Invalid bank section")
            for row in rows:
                text_list([row[heading], row.get("title", row[heading]), row.get("bridge", "this topic")])
                text_list(row[children])
                text_list(row.get("bullets", []))
                text_list(row.get("practiceAliases", []))
    for name in OVERLAYS:
        if name in files:
            for row in files[name]["entries"]:
                text_list([row["title"]])
                text_list(row.get("aliases", []))
                text_list(row.get("bullets", []))
                for theme in row.get("discussionThemes", []):
                    text_list([theme["text"] if isinstance(theme, dict) else theme])
                for question in row.get("questions", []):
                    text_list([question["text"]])
                    text_list(question.get("aliases", []))


def assemble(files, audit=None, matched=None):
    validate_materials(files)
    if any(files[name].get("season") != SEASON for name in (*OVERLAYS, RECALL) if name in files):
        raise ValueError("Unexpected question-bank season")
    bank = deepcopy(files.get(BASE, {"source": {"name": "Local bank", "season": SEASON, "mode": "local"},
                                     "part1": [], "cards": []}))
    if bank["source"]["season"] != SEASON or (BASE in files and not (bank["part1"] and bank["cards"])):
        raise ValueError("Invalid base bank")
    recall = files.get(RECALL)
    if recall is not None:
        for section in ("part1", "cards"):
            bank[section].extend(deepcopy(recall[section]))
        bank["recall"] = {key: recall[key] for key in ("updated", "wording", "reports")}
        overlap = files.get(OVERLAP, {"topics": {}, "sources": {}})
        if BASE not in files or not bank["source"].get("revision"):
            # Some overlap rows refer only to the optional upstream bank.
            present = {"sha256:" + hashlib.sha256(item[key].encode()).hexdigest()
                       for section, key in (("part1", "topic"), ("cards", "prompt")) for item in bank[section]}
            overlap = {**overlap, "topics": {key: val for key, val in overlap["topics"].items() if key in present}}
        attach_evidence(bank, recall, overlap)
    # Preserve the earlier catalogue's preferred wording and practice-history keys.
    # Shared originals fill gaps after existing sources and a learner's own wording.
    shared = OVERLAYS[2]
    overlays = [files[name] for name in OVERLAYS if name in files and name != shared]
    if matched:
        overlays.append(matched)
    if shared in files:
        overlays.append({**files[shared], "supplemental": True})
    merged = merge_catalogues(bank, overlays, audit, files[LINKS], include_card_aliases=shared in files)
    # The interface expects arrays of strings for all selectable wording.
    for section, heading, children in (("part1", "topic", "questions"), ("cards", "prompt", "discussion")):
        for item in merged[section]:
            fields = [item[heading], *item[children], *item.get("bullets", [])]
            if not all(isinstance(value, str) and value.strip() for value in fields):
                raise ValueError("Invalid question wording")
            for records in [item["evidence"], *item["questionEvidence"].values()]:
                for record in records:
                    if not isinstance(record.get("source"), str) or not record["source"].strip():
                        raise ValueError("Missing publisher name")
                    if any(not isinstance(record.get(key, ""), str) for key in
                           ("publisher", "date", "dateKind", "region", "sessionId", "citationStatus", "wording")):
                        raise ValueError("Invalid source metadata")
    return merged


def empty_state():
    return {"files": {}, "complete": False, "lines": []}


def read_state(connection):
    table = connection.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='bank'").fetchone()
    row = connection.execute("SELECT data FROM bank WHERE id=1").fetchone() if table else None
    return json.loads(row[0]) if row else empty_state()


def saved_state(directory):
    path = directory / DATABASE
    if not path.exists():
        return empty_state()
    with closing(sqlite3.connect(path)) as connection:
        return read_state(connection)


def active_files(directory, catalogs, state, base_path=None):
    files = {} if state["complete"] else loose_files(directory, catalogs, state["files"])
    if base_path:
        files[BASE] = read_json(base_path)
    files.update(state["files"])
    if BASE not in files and not (state["files"] or state["lines"] or RECALL in files or OVERLAYS[2] in files):
        raise FileNotFoundError(directory / BASE)
    return files


def line_overlay(lines):
    text_list(lines)
    if not lines:
        return None
    found, missing, overlay = match_lines(lines, read_json(FINGERPRINTS))
    if missing or len(found) != len(lines):
        raise ValueError("The complete bank needs its matching seasonal fingerprint index")
    return overlay


def compose(directory, catalogs, state, audit=None, base_path=None):
    return assemble(active_files(directory, catalogs, state, base_path), audit, line_overlay(state["lines"]))


def portable_package(directory, catalogs):
    if not directory.is_dir():
        raise ValueError("Choose an existing Question Banks folder")
    state = saved_state(directory)
    files = active_files(directory, catalogs, state)
    if not set(INDEXES) <= files.keys():
        raise ValueError("The corresponding seasonal catalogue or source index is missing")
    bank = assemble(files, matched=line_overlay(state["lines"]))
    if not bank["part1"] or not bank["cards"]:
        raise ValueError("The selected bank is incomplete")
    return {"format": FORMAT, "files": files, "lines": state["lines"]}, bank


def update(directory, catalogs, request, *, paste=False, activate_studio=False):
    directory.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(directory / DATABASE, timeout=10)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        state = read_state(db)
        if activate_studio and (not state["complete"] or BASE in state["files"]):
            return {}
        receipt = {}
        if paste:
            if not isinstance(request.get("text"), str) or not request["text"].strip():
                raise ValueError("Enter at least one question")
            index = read_json(FINGERPRINTS)
            found, missed, _ = match_lines(request["text"].splitlines(), index)
            old = {fingerprint(text): text for text in state["lines"]}
            receipt = {"matched": len(found), "added": len(found.keys() - old.keys()), "unmatched": missed}
            if not found or not receipt["added"]:
                return receipt
            state["lines"].extend(text for key, text in found.items() if key not in old)
        else:
            files = request.get("files")
            if not isinstance(files, dict) or not files or not set(files) <= FILES:
                raise ValueError("Select supported seasonal JSON files")
            if "format" in request:
                if (request["format"] != FORMAT or not set(INDEXES) <= files.keys()
                        or not any(name in files for name in (BASE, RECALL, OVERLAYS[2]))):
                    raise ValueError("Incomplete portable bank")
                state = {"files": files, "complete": True, "lines": request.get("lines", [])}
            else:
                state["files"].update(files)
        serialized = json.dumps(state, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        if len(serialized.encode("utf-8")) > MAX_BYTES:
            raise ValueError("Local bank exceeds the import limit")
        bank = compose(directory, catalogs, state)
        db.execute("CREATE TABLE IF NOT EXISTS bank (id INTEGER PRIMARY KEY CHECK(id=1), data TEXT NOT NULL)")
        db.execute("INSERT OR REPLACE INTO bank VALUES (1, ?)", (serialized,))
        return {**receipt, "topics": len(bank["part1"]), "cards": len(bank["cards"])}
