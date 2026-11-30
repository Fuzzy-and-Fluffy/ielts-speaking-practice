"""Durable local question coverage, including questions evidenced by old mock recordings."""
from contextlib import closing
import json
import re
import sqlite3
import stat
import unicodedata

import recording_locations


ROUTE = "/api/practice-history"
PART_BY_STAGE = {"1": 1, "4": 2, "6": 3}
INSERT = "INSERT OR IGNORE INTO practiced(part, text) VALUES (?, ?)"


def valid_text(value):
    return (isinstance(value, str) and 0 < len(value.strip()) <= 4096
            and not any(ord(c) < 32 or 0xD800 <= ord(c) <= 0xDFFF for c in value.strip()))


def question_key(text):
    normalized = unicodedata.normalize("NFKC", text).lower().replace("‘", "'").replace("’", "'")
    return " ".join(normalized.split()).rstrip("?.!").strip()


def valid_request(data):
    if not data:
        return True
    if type(data.get("part")) is not int or data["part"] not in (1, 2, 3):
        return False
    if set(data) == {"part", "text"}:
        return valid_text(data["text"])
    if set(data) != {"part", "texts", "prepared"} or type(data["prepared"]) is not bool:
        return False
    return (isinstance(data["texts"], list) and 0 < len(data["texts"]) <= 1024
            and all(valid_text(text) and question_key(text) for text in data["texts"]))


def paper_questions(text):
    """Read the numbered prompts and the cue itself; stop before the source notes."""
    lines = text.splitlines()
    start = lines.index("Part 1")
    middle = lines.index("Part 2", start + 1)
    end = lines.index("Part 3", middle + 1)
    def numbered(lines):
        rows = {}
        for line in lines:
            if not line.strip():
                break
            match = re.fullmatch(r"([1-9][0-9]*)\. (.+)", line)
            if not match:
                break
            rows[int(match[1]) - 1] = match[2].strip()
        return rows
    cue = lines[middle + 1].strip() if middle + 1 < end else ""
    return {1: numbered(lines[start + 1:middle]), 2: {0: cue}, 3: numbered(lines[end + 1:])}


def archive_items(manifest, markers, paper):
    if (not isinstance(manifest, dict) or not isinstance(markers, dict)
            or not isinstance(manifest.get("recordedAt"), str) or not manifest["recordedAt"]
            or markers.get("recordedAt") != manifest["recordedAt"]
            or manifest.get("status") not in ("complete", "interrupted", "partial")
            or not isinstance(markers.get("segments"), list)):
        raise ValueError("Unrecognised recording metadata")
    duration = markers.get("durationMs")
    if type(duration) is not int or duration < 0:
        raise ValueError("Invalid recording duration")
    incomplete = manifest["status"] == "partial" or manifest.get("durationMs") != duration
    parts = paper_questions(paper)
    questions = set()
    end = 0
    for row in markers["segments"]:
        if not isinstance(row, dict):
            raise ValueError("Invalid recording segment")
        start, stop = row.get("startMs"), row.get("endMs")
        if type(start) is not int or type(stop) is not int or not end == start <= stop <= duration:
            raise ValueError("Invalid recording boundaries")
        end = stop
        # Older live examiners also recorded ad hoc follow-ups outside the bank.
        if re.fullmatch(r"6-[0-9]{1,8}-followup", str(row.get("key", ""))):
            continue
        key = re.fullmatch(r"([0-7])-([0-9]{1,8})", str(row.get("key", "")))
        if not key:
            incomplete = True
            continue
        part = PART_BY_STAGE.get(key[1])
        if not part or start == stop:
            continue
        question = parts[part].get(0 if part == 2 else int(key[2]))
        if valid_text(question) and row.get("label") == f"Part {part} · {question}":
            questions.add((part, question))
        else:
            incomplete = True
    return questions, incomplete or end != duration


def signatures(paths):
    result = []
    for path in paths:
        info = path.stat()
        if (not stat.S_ISREG(info.st_mode) or path.resolve() != path
                or info.st_size > 32 * 1024 * 1024):
            raise ValueError("Unreadable recording metadata")
        result.extend((info.st_mtime_ns, info.st_size))
    return json.dumps(result)


def import_folder(db, folder):
    paths = [folder / name for name in ("session.json", "markers.json", "paper.txt")]
    manifest_stamp = signatures(paths[:1])
    cached = db.execute("SELECT stamp, incomplete FROM imported WHERE folder=?", (str(folder),)).fetchone()
    if cached and cached[0] == manifest_stamp:
        return False
    if cached and cached[0] == signatures(paths):
        return bool(cached[1])
    manifest = json.loads(paths[0].read_bytes())
    if isinstance(manifest, dict) and manifest.get("practiceHistoryVersion") == 1:
        # This server generation records practice explicitly, including without audio.
        # A recorder segment can also come from browsing questions while paused.
        stamp, items, incomplete = manifest_stamp, (), False
    else:
        stamp = signatures(paths)
        markers = json.loads(paths[1].read_bytes())
        items, incomplete = archive_items(manifest, markers, paths[2].read_text(encoding="utf-8-sig"))
        if signatures(paths) != stamp or signatures(paths[:1]) != manifest_stamp:
            return True
    # Another server may have imported this folder or registered a new prompt meanwhile.
    # The union and import receipt commit together; writes never replace the question set.
    with db:
        db.executemany(INSERT, items)
        db.execute("INSERT OR REPLACE INTO imported VALUES (?, ?, ?)", (str(folder), stamp, incomplete))
    return incomplete


def backfill(db, session_pattern):
    try:
        roots, assigned = recording_locations.catalog_locations()
    except (sqlite3.Error, OSError):
        return True
    incomplete = False
    for root in roots:
        try:
            folders = list(root.iterdir())
        except FileNotFoundError:
            incomplete |= root != recording_locations.default_root() or root in assigned.values()
            continue
        except OSError:
            incomplete = True
            continue
        names = {folder.name for folder in folders}
        for sid, location in assigned.items():
            if location == root and sid not in names:
                receipt = db.execute("SELECT incomplete FROM imported WHERE folder=?", (str(root / sid),)).fetchone()
                incomplete |= not receipt or bool(receipt[0])
        for folder in folders:
            if not re.fullmatch(session_pattern, folder.name) or assigned.get(folder.name, root) != root:
                continue
            try:
                incomplete |= import_folder(db, folder)
            except (OSError, ValueError, RecursionError, RuntimeError):
                # A disconnected drive or partial recording must not hide progress from other sessions.
                incomplete = True
    return incomplete


def handle(data, session_pattern):
    directory = recording_locations.profile()
    directory.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(directory / "practice-history.sqlite3", timeout=10)) as db:
        db.execute("CREATE TABLE IF NOT EXISTS practiced(part INTEGER, text TEXT, PRIMARY KEY(part, text))")
        db.execute("CREATE TABLE IF NOT EXISTS prepared(part INTEGER, key TEXT, text TEXT, PRIMARY KEY(part, key))")
        if data:
            with db:
                if "prepared" not in data:
                    db.execute(INSERT, (data["part"], data["text"].strip()))
                elif data["prepared"]:
                    db.executemany("INSERT OR IGNORE INTO prepared(part,key,text) VALUES (?,?,?)",
                                   [(data["part"], question_key(text), text.strip()) for text in data["texts"]])
                else:
                    db.executemany("DELETE FROM prepared WHERE part=? AND key=?",
                                   [(data["part"], question_key(text)) for text in data["texts"]])
            return {"ok": True}
        db.execute("CREATE TABLE IF NOT EXISTS imported(folder TEXT PRIMARY KEY, stamp TEXT, incomplete INTEGER)")
        incomplete = backfill(db, session_pattern)
        items = [{"part": part, "text": text} for part, text in db.execute(
            "SELECT part, text FROM practiced ORDER BY part, text")]
        prepared = [{"part": part, "text": text} for part, text in db.execute(
            "SELECT part, text FROM prepared ORDER BY part, text")]
        return {"ok": True, "items": items, **({"prepared": prepared} if prepared else {}),
                **({"incomplete": True} if incomplete else {})}
