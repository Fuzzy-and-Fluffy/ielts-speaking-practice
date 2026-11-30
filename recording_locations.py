"""Per-user destinations for mock interviews and their existing session archives."""
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import tempfile


def profile():
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share")
    return base / "IELTS Speaking Workbench"


def default_root():
    override = os.environ.get("SPEAKING_WORKBENCH_RECORDINGS_DIR")
    return Path(override).resolve() if override else profile() / "Recordings"


def database():
    directory = profile()
    directory.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(directory / "recording-locations.sqlite3", timeout=10)
    db.execute("CREATE TABLE IF NOT EXISTS roots (path TEXT PRIMARY KEY)")
    db.execute("CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, root TEXT NOT NULL)")
    return db


def known_roots(db):
    # The most recently selected path receives new sessions. Keep every old path
    # available to the assessment picker, including the original default.
    selected = [Path(row[0]) for row in db.execute("SELECT path FROM roots ORDER BY rowid DESC")]
    return list(dict.fromkeys([*selected, default_root()]))


def roots():
    if os.environ.get("SPEAKING_WORKBENCH_RECORDINGS_DIR"):
        return [default_root()]
    with closing(database()) as db:
        return known_roots(db)


def catalog_locations():
    if os.environ.get("SPEAKING_WORKBENCH_RECORDINGS_DIR"):
        return [default_root()], {}
    with closing(database()) as db:
        return known_roots(db), {key: Path(path) for key, path in db.execute("SELECT id, root FROM sessions")}


def select_root(value):
    if os.environ.get("SPEAKING_WORKBENCH_RECORDINGS_DIR"):
        raise ValueError("录音位置已由启动设置指定。")
    if not isinstance(value, str) or not value.strip() or not Path(value).is_absolute():
        raise ValueError("请填写已有文件夹的完整路径。")
    path = Path(value).resolve(strict=True)
    if not path.is_dir():
        raise ValueError("请选择一个已有的文件夹。")
    # Check actual create/delete permission before changing the active setting.
    with tempfile.NamedTemporaryFile(dir=path, prefix=".ielts-write-test-"):
        pass
    with closing(database()) as db, db:
        db.execute("INSERT OR REPLACE INTO roots(path) VALUES(?)", (str(path),))
    return path


def session_folder(session_id, starting=False):
    if os.environ.get("SPEAKING_WORKBENCH_RECORDINGS_DIR"):
        return default_root() / session_id
    with closing(database()) as db, db:
        if starting:
            db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT root FROM sessions WHERE id=?", (session_id,)).fetchone()
        if row:
            return Path(row[0]) / session_id
        paths = known_roots(db)
        # Files saved by earlier versions predate the index.
        root = next((p for p in paths if (p / session_id / "session.json").is_file()), paths[0])
        if starting:
            db.execute("INSERT INTO sessions VALUES(?,?)", (session_id, str(root)))
        return root / session_id
