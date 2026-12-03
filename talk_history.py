"""Per-user free-talk history. Both mono WAVs share one sample clock."""
from array import array
from contextlib import closing
from datetime import datetime
from hashlib import sha256
import json
import math
import os
import re
import sqlite3
import struct
import realtime_voice


ID = r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}"
ROUTE = re.compile(r"/api/talk-history/(" + ID + r")/(start|chunks/(?:0|[1-9]\d{0,6})|turns|finish|review|assess|detail|audio)")
LIST = "/api/talk-history/list"
TRACKS = {"learner": "learner.wav", "mix": "conversation.wav"}
HEADER_SIZE = 44


class HistoryError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def require(condition, message, status=400):
    if not condition:
        raise HistoryError(status, message)


def checked(path):
    require(path.resolve() == path, "记录路径发生变化。请检查本机录音目录。", 409)
    return path


def header(rate, size):
    return struct.pack("<4sI4s4sIHHIIHH4sI", b"RIFF", size + 36, b"WAVE", b"fmt ", 16,
                       1, 1, rate, rate * 2, 2, 16, b"data", size)


def append_channel(path, rate, offset, samples):
    with path.open("r+b" if path.exists() else "w+b") as stream:
        size = stream.seek(0, 2)
        require(size >= HEADER_SIZE + offset or offset == 0 and size <= HEADER_SIZE,
                "已存录音不完整。请检查录音文件后重试。", 409)
        require(size <= HEADER_SIZE + offset + len(samples), "录音片段与已存内容不一致。", 409)
        stream.seek(HEADER_SIZE + offset)
        existing = stream.read()
        require(samples.startswith(existing), "录音片段与先前保存的内容冲突。", 409)
        stream.write(samples[len(existing):])
        stream.seek(0)
        stream.write(header(rate, offset + len(samples)))
        stream.flush()
        os.fsync(stream.fileno())


def summary(db, folder):
    db.row_factory = sqlite3.Row
    info = db.execute("SELECT * FROM session").fetchone()
    require(info, "会话尚未开始保存。", 409)
    started, rate, finished = info["started"], info["rate"], info["finished"]
    db.row_factory = None
    last = db.execute("SELECT seq,frames FROM chunks ORDER BY seq DESC LIMIT 1").fetchone() or (-1, 0)
    meta = {"id": folder.name, "startedAt": started, "durationMs": math.ceil(last[1] * 1000 / rate),
            "status": "complete" if finished else "partial", "hasReview": checked(folder / "review.json").is_file()}
    if "model" in info.keys() and info["model"]:
        meta["model"] = info["model"]
    return meta, rate, last


def list_sessions(root):
    sessions = []
    require(not root.exists() or root.is_dir(), "对话记录目录无法打开。请检查录音文件夹。", 409)
    if root.is_dir():
        for child in root.iterdir():
            if not re.fullmatch(ID, child.name) or not checked(child).is_dir():
                continue
            file = checked(child / "history.sqlite3")
            if file.is_file():
                with closing(sqlite3.connect(file, timeout=15)) as db:
                    db.execute("BEGIN")
                    # A start in progress creates a database before its first commit.
                    if db.execute("SELECT 1 FROM sqlite_master WHERE name='session'").fetchone():
                        sessions.append(summary(db, child)[0])
    sessions.sort(key=lambda item: datetime.fromisoformat(item["startedAt"].replace("Z", "+00:00")), reverse=True)
    return {"ok": True, "sessions": sessions}


def save_start(db, data):
    started, rate = data.get("startedAt"), data.get("sampleRate")
    try:
        date = datetime.fromisoformat(started.replace("Z", "+00:00")) if isinstance(started, str) else None
    except ValueError:
        date = None
    require(date and date.tzinfo is not None and type(rate) is int and 8000 <= rate <= 96000,
            "对话日期或录音采样率无效。")
    model = data.get("model")
    require(model is None or model in realtime_voice.CONVERSATION_MODELS, "语音模型无效，请重新选择。")
    db.execute("CREATE TABLE IF NOT EXISTS session(started TEXT NOT NULL, rate INTEGER NOT NULL, finished INTEGER NOT NULL, model TEXT)")
    db.execute("CREATE TABLE IF NOT EXISTS chunks(seq INTEGER PRIMARY KEY, frames INTEGER NOT NULL, digest BLOB NOT NULL)")
    db.execute("CREATE TABLE IF NOT EXISTS turns(id TEXT PRIMARY KEY, start INTEGER NOT NULL, end INTEGER NOT NULL)")
    if "model" not in {col[1] for col in db.execute("PRAGMA table_info(session)")}:
        db.execute("ALTER TABLE session ADD COLUMN model TEXT")
    old = db.execute("SELECT started,rate,model FROM session").fetchone()
    if old:
        require(old == (started, rate, model), "会话已存在，开始信息不一致。", 409)
    else:
        db.execute("INSERT INTO session(started,rate,finished,model) VALUES(?,?,0,?)", (started, rate, model))


def save_chunk(db, folder, data, seq, rate, last, finished):
    require(len(data) > 0 and len(data) % 4 == 0, "音频片段缺少完整采样。")
    digest = sha256(data).digest()
    if seq <= last[0]:
        old = db.execute("SELECT digest FROM chunks WHERE seq=?", (seq,)).fetchone()
        require(old and old[0] == digest, "重复提交的音频不一致。", 409)
        for name in TRACKS.values():
            file = checked(folder / name)
            require(file.is_file() and file.stat().st_size >= HEADER_SIZE + last[1] * 2,
                    "已存录音不完整。请检查录音文件。", 409)
        return
    require(not finished and seq == last[0] + 1, "请按顺序保存会话音频。", 409)
    end = last[1] + len(data) // 4
    require(end * 2 <= 0xffffffff - 36, "录音已达到 WAV 文件的长度上限。", 413)
    samples = array("h")
    samples.frombytes(data)
    for channel, name in enumerate(TRACKS.values()):
        append_channel(checked(folder / name), rate, last[1] * 2, samples[channel::2].tobytes())
    db.execute("INSERT INTO chunks VALUES(?,?,?)", (seq, end, digest))


def save_turns(db, data, duration, finished):
    turns = data.get("turns")
    require(isinstance(turns, list), "发言索引格式无效。")
    for turn in turns:
        require(isinstance(turn, dict), "发言索引格式无效。")
        key, start, end = (turn.get(k) for k in ("id", "startMs", "endMs"))
        require(isinstance(key, str) and 0 < len(key) <= 256 and type(start) is int and type(end) is int
                and 0 <= start < end <= duration, "发言时间超出已存录音范围。")
        old = db.execute("SELECT start,end FROM turns WHERE id=?", (key,)).fetchone()
        if old:
            require(old == (start, end), "先前保存的发言位置发生冲突。", 409)
        else:
            require(not finished, "本场对话的录音已完成。", 409)
            db.execute("INSERT INTO turns VALUES(?,?,?)", (key, start, end))


class WavSlice:
    """Stream a bounded mono WAV without loading the complete session in memory."""

    def __init__(self, path, rate, frames, duration, data):
        start, end = data.get("startMs", 0), data.get("endMs", duration)
        require(type(start) is int and type(end) is int and 0 <= start < end <= duration,
                "此时间范围没有可播放的录音。", 416)
        first = start * rate // 1000
        stop = min(frames, (end * rate + 999) // 1000)
        self.offset = HEADER_SIZE + first * 2
        self.size = (stop - first) * 2
        require(path.is_file() and path.stat().st_size >= self.offset + self.size,
                "录音文件不完整。请检查本机对话目录。", 409)
        self.path, self.rate = path, rate

    def send(self, handler):
        with self.path.open("rb") as stream:
            stream.seek(self.offset)
            handler.send_response(200)
            handler.send_header("Content-Type", "audio/wav")
            handler.send_header("Cache-Control", "no-store")
            handler.send_header("Content-Length", str(HEADER_SIZE + self.size))
            handler.end_headers()
            handler.wfile.write(header(self.rate, self.size))
            remaining = self.size
            while remaining:
                block = stream.read(min(remaining, 64 * 1024))
                if not block:
                    return  # Content-Length makes the incomplete download fail at the client.
                handler.wfile.write(block)
                remaining -= len(block)


def handle(recordings, session, action, data, save_json):
    root = checked(recordings / "Free Talk")
    if action == "list":
        return list_sessions(root)
    folder = checked(root / session)
    file = checked(folder / "history.sqlite3")
    if action == "start":
        folder.mkdir(parents=True, exist_ok=True)
    else:
        require(file.is_file(), "找不到本次对话。请刷新列表。", 404)
    with closing(sqlite3.connect(file, timeout=15)) as db, db:
        db.execute("BEGIN" if action in ("audio", "detail") else "BEGIN IMMEDIATE")
        if action == "start":
            save_start(db, data)
            return {"ok": True}
        meta, rate, last = summary(db, folder)
        finished = meta["status"] == "complete"
        review_path = checked(folder / "review.json")
        if action.startswith("chunks/"):
            save_chunk(db, folder, data, int(action.split("/")[1]), rate, last, finished)
        elif action == "turns":
            save_turns(db, data, meta["durationMs"], finished)
        elif action == "finish":
            count = data.get("chunkCount", last[0] + 1)
            require(type(count) is int and count == last[0] + 1 and count > 0,
                    "还有音频未保存，请重试。", 409)
            for name in TRACKS.values():
                path = checked(folder / name)
                require(path.is_file() and path.stat().st_size == HEADER_SIZE + last[1] * 2,
                        "录音与保存索引不一致。请重试保存。", 409)
            db.execute("UPDATE session SET finished=1")
        elif action == "review":
            review = data.get("review")
            require(isinstance(review, dict) and isinstance(review.get("data"), dict)
                    and type(review.get("count")) is int and review["count"] > 0, "复盘格式无效。")
            if review_path.exists():
                require(json.loads(review_path.read_bytes()) == review, "已有另一份复盘，无法覆盖。", 409)
            else:
                save_json(review_path, review)
        elif action == "detail":
            turns = [{"id": key, "startMs": start, "endMs": end} for key, start, end in
                     db.execute("SELECT id,start,end FROM turns ORDER BY start,end,id")]
            return {"ok": True, **meta, "turns": turns,
                    "review": json.loads(review_path.read_bytes()) if meta["hasReview"] else None}
        elif action == "audio":
            track = data.get("track")
            require(isinstance(track, str) and track in TRACKS, "请选择对话录音或考生原声。")
            return WavSlice(checked(folder / TRACKS[track]), rate, last[1], meta["durationMs"], data)
        else:
            raise HistoryError(404, "未知的对话记录操作。")
        return {"ok": True}
