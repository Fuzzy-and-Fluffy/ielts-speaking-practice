"""Serve the bundled speaking examiner on this computer's loopback interface."""
import argparse
from contextlib import closing
from datetime import datetime
import hashlib
import hmac
import http.client
import io
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import re
import sqlite3
import sys
import tempfile
from urllib.parse import unquote, urlsplit
from urllib.request import urlopen
import wave
import webbrowser
import local_bank
import bank_transfer
import seasonal_merge
import speaking_assessment as scoring
import key_settings
import realtime_voice
import talk_history
import talk_assessment
import recording_locations
import practice_history
import assessment_source


ROOT = Path(__file__).resolve().parent
PAGE = ROOT / "IELTS Speaking.html"
ROUTES = {"/", "/template.html", "/" + PAGE.name}
# Match this checkout and the server code that actually started the process.
# The page itself is read from disk on each request, including the reuse probe.
INSTANCE = hashlib.sha256(os.fsencode(os.path.normcase(str(ROOT))) + Path(__file__).read_bytes()
                          + Path(scoring.__file__).read_bytes() + Path(assessment_source.__file__).read_bytes()
                          + Path(realtime_voice.__file__).read_bytes()
                          + Path(talk_assessment.__file__).read_bytes()
                          + Path(talk_history.__file__).read_bytes() + Path(recording_locations.__file__).read_bytes()
                          + Path(practice_history.__file__).read_bytes() + Path(bank_transfer.__file__).read_bytes()
                          + Path(local_bank.__file__).read_bytes() + Path(seasonal_merge.__file__).read_bytes()).hexdigest()
SESSION_ID = r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}"
SESSION_ROUTE = re.compile(r"/api/recordings/(" + SESSION_ID + r")/(start|chunks/(?:0|[1-9][0-9]{0,6})|markers|wav|finish)")
KEY_PATHS = {"/api/scoring/key-status", "/api/scoring/key-save", "/api/scoring/key-delete", "/api/scoring/key-test"}
FOLDER_PATHS = {"/api/scoring/folder-status", "/api/scoring/folder-save"}
SCORING_PATHS = {"/api/scoring/sessions", "/api/scoring/assess", "/api/scoring/complete-review", "/api/scoring/review", "/api/scoring/recording"} | KEY_PATHS
SCORING_INPUTS = ("recording.wav", "markers.json", "assessment.txt")
EXTENSIONS = {"audio/webm": "webm", "audio/mp4": "m4a", "audio/ogg": "ogg"}


class SaveError(Exception):
    def __init__(self, status, message):
        self.status = status
        super().__init__(message)


def require(value, message, status=400):
    if not value:
        raise SaveError(status, message)


def recording_root():
    return recording_locations.roots()[0]


def atomic_write(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".pending-", delete=False) as tmp:
        name = Path(tmp.name)
        try:
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
        except BaseException:
            tmp.close()
            name.unlink(missing_ok=True)
            raise
    try:
        os.replace(name, path)
    finally:
        name.unlink(missing_ok=True)


def save_json(path, data):
    atomic_write(path, (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode())


def json_object(raw):
    try:
        value = json.loads(raw)
    except (ValueError, UnicodeError, RecursionError):
        raise SaveError(400, "Invalid JSON. Retry saving from the interview tab.") from None
    require(isinstance(value, dict), "Expected a JSON object.")
    return value


def number(value):
    return type(value) is int and value >= 0


def validate_markers(index, recorded_at):
    duration, rows = index.get("durationMs"), index.get("segments")
    require(index.get("recordedAt") == recorded_at and number(duration) and isinstance(rows, list), "Invalid recording index.")
    end = 0
    for row in rows:
        require(isinstance(row, dict) and isinstance(row.get("key"), str) and isinstance(row.get("label"), str)
                and number(row.get("startMs")) and number(row.get("endMs"))
                and end == row["startMs"] <= row["endMs"], "Invalid question boundary.")
        end = row["endMs"]
    require(end == duration, "Question index does not cover the recorded interval.")


def material_digest(paper, brief):
    texts = [text.replace("\r\n", "\n") for text in (paper, brief)]
    return hashlib.sha256(json.dumps(texts, ensure_ascii=False).encode()).hexdigest()


def save_start(folder, data):
    mime, recorded_at = data.get("mime"), data.get("recordedAt")
    require(isinstance(mime, str) and mime.split(";")[0] in EXTENSIONS, "Unsupported recording type.")
    require(all(isinstance(data.get(key), str) and data[key].strip() for key in ("paper", "brief", "recordedAt")), "Missing session material.")
    try:
        datetime.fromisoformat(recorded_at.replace("Z", "+00:00"))
    except ValueError:
        raise SaveError(400, "Invalid recording date.") from None
    header = {"recordedAt": recorded_at, "mime": mime, "audioFile": "recording." + EXTENSIONS[mime.split(";")[0]]}
    manifest = folder / "session.json"
    if manifest.exists():
        old = json.loads(manifest.read_bytes())
        initial = old.get("initialMaterial")
        if initial is None:
            initial = material_digest((folder / "paper.txt").read_text(encoding="utf8"),
                                      (folder / "assessment.txt").read_text(encoding="utf8"))
        require(all(old.get(k) == v for k, v in header.items()) and initial == material_digest(data["paper"], data["brief"]),
                "Session already exists with different material.", 409)
    else:
        atomic_write(folder / "paper.txt", data["paper"].encode())
        atomic_write(folder / "assessment.txt", data["brief"].encode())
        save_json(folder / "markers.json", {"recordedAt":recorded_at, "durationMs":0, "segments":[]})
        save_json(manifest, {**header, "status":"partial", "practiceHistoryVersion":1})
    return {"ok": True, "folder": str(folder)}


def save_chunk(db, path, index, raw, finished):
    digest = hashlib.sha256(raw).digest()
    entry = db.execute("SELECT stop, size, digest FROM chunks WHERE seq=?", (index,)).fetchone()
    if entry:
        require(entry[1:] == (len(raw), digest) and path.is_file() and path.stat().st_size >= entry[0],
                "Chunk conflicts with the saved recording.", 409)
        return
    require(not finished, "This recording is already closed.", 409)
    last, offset = db.execute("SELECT seq, stop FROM chunks ORDER BY seq DESC LIMIT 1").fetchone() or (-1, 0)
    require(index == last + 1, "Save preceding audio chunks first.", 409)
    # If the host stopped after fsync but before SQL commit, verify the unacknowledged
    # suffix and resume it. Never discard already recorded bytes.
    with path.open("a+b") as audio:
        size = audio.tell()
        require(offset <= size <= offset + len(raw), "Saved audio length changed. Keep the browser copy.", 409)
        audio.seek(offset)
        prefix = audio.read()
        require(raw.startswith(prefix), "Saved audio changed. Keep the browser copy.", 409)
        audio.write(raw[len(prefix):])
        audio.flush()
        os.fsync(audio.fileno())
    db.execute("INSERT INTO chunks VALUES(?,?,?,?)", (index, offset + len(raw), len(raw), digest))


def validate_wav(raw):
    try:
        with wave.open(io.BytesIO(raw)) as wav:
            size = wav.getnframes() * wav.getnchannels() * wav.getsampwidth()
            require(size and len(wav.readframes(wav.getnframes())) == size, "WAV audio is incomplete.")
    except (EOFError, wave.Error, ValueError):
        raise SaveError(400, "Invalid WAV. Retry saving the recording.") from None


def save_recording(session_id, action, raw):
    folder = recording_locations.session_folder(session_id, starting=action == "start")
    require(folder.resolve() == folder, "录音文件夹已更改。请检查所选保存位置。", 409)
    if action == "start":
        if folder.parent != recording_locations.default_root():
            require(folder.parent.is_dir(), "所选录音文件夹不可用。请重新连接磁盘或在设置中选择其他文件夹。", 409)
        folder.mkdir(parents=folder.parent == recording_locations.default_root(), exist_ok=True)
    require(folder.is_dir(), "Start the recording before saving audio.", 409)
    with closing(sqlite3.connect(folder / ".chunks.sqlite3", timeout=15)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS chunks(seq INTEGER PRIMARY KEY, stop INTEGER, size INTEGER, digest BLOB)")
        if action == "start":
            return save_start(folder, json_object(raw))
        manifest_path = folder / "session.json"
        require(manifest_path.is_file(), "Retry saving the session details first.", 409)
        manifest = json.loads(manifest_path.read_bytes())
        finished = manifest["status"] != "partial"
        audio = folder / manifest["audioFile"]
        markers = folder / "markers.json"
        if action.startswith("chunks/"):
            save_chunk(db, audio, int(action.split("/")[1]), raw, finished)
        elif action == "markers":
            index = json_object(raw)
            material = index.pop("material", {})
            require(isinstance(material, dict) and (not material or set(material) == {"paper", "brief"}
                    and all(isinstance(text, str) and text.strip() for text in material.values())), "Invalid updated question material.")
            validate_markers(index, manifest["recordedAt"])
            old = json.loads(markers.read_bytes())
            if old != index:
                rows, newer = old["segments"], index["segments"]
                require(not finished and index["durationMs"] >= old["durationMs"] and len(newer) >= len(rows)
                        and all(a == b for a, b in zip(rows[:-1], newer)), "Question index is stale.", 409)
                if rows:
                    a, b = rows[-1], newer[len(rows)-1]
                    require(all(a[k] == b[k] for k in ("key", "label", "startMs")) and b["endMs"] >= a["endMs"],
                            "Question index has conflicting boundaries.", 409)
            if material:
                paper_path, brief_path = folder / "paper.txt", folder / "assessment.txt"
                previous = material_digest(paper_path.read_text(encoding="utf8"), brief_path.read_text(encoding="utf8"))
                if previous != material_digest(material["paper"], material["brief"]):
                    require(not finished and old != index, "Question material conflicts with the saved index.", 409)
                    if "initialMaterial" not in manifest:
                        save_json(manifest_path, {**manifest, "initialMaterial":previous})
                    atomic_write(paper_path, material["paper"].encode())
                    atomic_write(brief_path, material["brief"].encode())
            if old != index:
                # The index acknowledges the paper and assessment brief only after both files are durable.
                save_json(markers, index)
        elif action == "wav":
            validate_wav(raw)
            wav_path = folder / "recording.wav"
            if wav_path.exists():
                require(wav_path.read_bytes() == raw, "A different WAV was already saved.", 409)
            else:
                require(not finished, "Recording is already closed.", 409)
                atomic_write(wav_path, raw)
        elif action == "finish":
            data = json_object(raw)
            count, size = db.execute("SELECT count(*), max(stop) FROM chunks").fetchone()
            index = json.loads(markers.read_bytes())
            require(count and number(data.get("chunkCount")) and count == data["chunkCount"] and audio.is_file()
                    and size == audio.stat().st_size and number(data.get("durationMs")) and data["durationMs"] > 0
                    and data["durationMs"] == index["durationMs"] and index["segments"]
                    and (folder / "recording.wav").is_file(), "Audio, WAV or question markers are still incomplete.", 409)
            status = "interrupted" if data.get("interrupted") is True else "complete"
            require(not finished or manifest["status"] == status, "Recording is already closed.", 409)
            save_json(manifest_path, {**manifest, "status":status, "durationMs":data["durationMs"], "chunkCount":count})
        return {"ok": True}


def scoring_session(folder):
    if not folder.is_dir() or folder.resolve() != folder:
        return None
    manifest = folder / "session.json"
    if not manifest.is_file() or manifest.resolve() != manifest:
        return None
    data = json.loads(manifest.read_bytes())
    require(isinstance(data, dict), "本机录音索引格式不正确。请检查 session.json。", 422)
    if data.get("status") not in ("complete", "interrupted"):
        return None
    for name in SCORING_INPUTS:
        path = folder / name
        if not path.is_file() or path.resolve() != path:
            return None
    if not number(data.get("durationMs")) or not data["durationMs"] or not isinstance(data.get("recordedAt"), str):
        raise SaveError(422, "本机录音索引不完整。请检查录音文件夹里的 session.json。")
    return {"id": folder.name, "recordedAt": data["recordedAt"], "durationMs": data["durationMs"],
            "status": data["status"], "hasReview": (folder / "assessment-result.json").is_file()}


def assessment_view(result, source):
    projected = json.loads(result)
    if source.status != "missing":
        projected["sourceTranscript"] = source.status
    return projected


def saved_assessment(path):
    require(path.resolve() == path, "评分文件位置异常。请检查本场文件夹。", 409)
    require(path.is_file(), "本场暂无已保存的评分。", 404)
    try:
        review = json.loads(path.read_bytes())
        if "providerReply" in review:
            require(isinstance(review["providerReply"], str), "本场评分回包损坏，请检查本场文件夹。", 422)
            try:
                windows = scoring.read_answer_windows(json.loads((path.parent / "markers.json").read_bytes()))
            except (OSError, ValueError, KeyError, AttributeError, TypeError, RecursionError, scoring.InputIssue):
                # Broken orientation markers cannot invalidate an already paid score.
                windows = []
            source = assessment_source.load(path.with_name("recording.wav"), review.get("audioSha256"))
            result, _ = scoring.format_result(review["providerReply"], windows=windows, candidate_turns=source.turns,
                                              timeline=scoring.saved_interview_timeline(review.get("interviewTimeline")))
        else:
            source = assessment_source.load(path.with_name("recording.wav"), None)
            result, valid = scoring.format_result(json.dumps(review["result"]), saved_score_only=True)
            require(valid, "本场评分文件格式不完整。请检查本场文件夹。", 422)
        require(isinstance(review["model"], str), "本场评分文件格式不完整。请检查本场文件夹。", 422)
        projected = assessment_view(result, source)
        if "interviewSupplement" in review:
            supplement = review["interviewSupplement"]
            timeline = scoring.saved_interview_timeline(supplement["interviewTimeline"])
            require(timeline is not None and isinstance(supplement["providerReply"], str),
                    "本场逐字稿文件损坏。请检查本场文件夹。", 422)
            obj = scoring.assessment_object(supplement["providerReply"], "interviewReview") or {}
            projected["interviewReview"] = scoring.interview_review(obj.get("interviewReview"), timeline)
        return {"ok": True, "result": projected, "model": review["model"]}
    except (ValueError, TypeError, KeyError, scoring.InputIssue):
        raise SaveError(422, "无法读取本场评分文件。请检查本场文件夹。") from None


def list_scoring_sessions():
    sessions = []
    seen = set()
    skipped = 0
    roots, assigned = recording_locations.catalog_locations()
    default_root = recording_locations.default_root()
    for root in roots:
        try:
            folders = list(root.iterdir())
        except FileNotFoundError:
            # A fresh profile gets its default recording folder on its first recording.
            if root != default_root or root in assigned.values():
                skipped += 1
            continue
        except OSError:
            skipped += 1
            continue
        for folder in folders:
            if (not re.fullmatch(SESSION_ID, folder.name) or folder.name in seen
                    or assigned.get(folder.name, root) != root):
                continue
            try:
                info = scoring_session(folder)
                if not info:
                    continue
                recorded = datetime.fromisoformat(info["recordedAt"].replace("Z", "+00:00"))
                order = recorded.timestamp()
                info["recordedAt"] = recorded.isoformat()
            except (OSError, ValueError, OverflowError, RuntimeError, SaveError):
                skipped += 1
                continue
            sessions.append((order, info))
            seen.add(folder.name)
    sessions.sort(key=lambda entry: entry[0], reverse=True)
    return {"ok": True, "sessions": [info for _, info in sessions], "skipped": skipped}


def key_supported():
    return os.name == "nt" and bool(os.environ.get("IELTS_DESKTOP_TOKEN"))


def request_api_key(data):
    key = data.get("apiKey")
    if key in (None, "") and key_supported():
        try:
            key = key_settings.protect(key_settings.path().read_bytes(), decrypt=True).decode("ascii")
        except (OSError, UnicodeError):
            raise SaveError(400, "无法使用已保存的密钥。请在设置中重新保存密钥。") from None
    require(isinstance(key, str) and re.fullmatch(r"[!-~]{1,1024}", key), "请输入有效的 OpenAI API 密钥。")
    return key


def key_setting(route, data):
    if route == "/api/scoring/key-status" and not key_supported():
        return {"ok": True, "supported": False, "saved": False}
    require(key_supported(), "请在 Windows 桌面应用的设置中管理密钥。", 403)
    if route == "/api/scoring/key-test":
        require(data == {}, "Key verification takes no arguments.")
        try:
            key = request_api_key({})
        except SaveError:
            raise SaveError(400, "key-test-missing") from None
        return realtime_voice.verify_key(key)
    location = key_settings.path()
    if route == "/api/scoring/key-save":
        value = data.get("apiKey")
        require(isinstance(value, str) and re.fullmatch(r"[!-~]{1,1024}", value), "请输入有效的 OpenAI API 密钥。")
        protected = key_settings.protect(value.encode("ascii"))
        location.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(location, protected)
    elif route == "/api/scoring/key-delete":
        require(data.get("confirmed") is True, "请先确认要删除已保存的密钥。")
        location.unlink(missing_ok=True)
    return {"ok": True, "supported": True, "saved": location.is_file()}


def process_scoring(route, data):
    if route in FOLDER_PATHS:
        try:
            path = (recording_locations.select_root(data.get("path")) if route.endswith("/folder-save")
                    else recording_root())
            return {"ok": True, "path": str(path), "editable": not bool(os.environ.get("SPEAKING_WORKBENCH_RECORDINGS_DIR"))}
        except ValueError as exc:
            raise SaveError(400, str(exc)) from None
        except (OSError, sqlite3.Error, RuntimeError):
            raise SaveError(409, "无法使用这个录音文件夹。请选择已连接且有写入权限的文件夹。") from None
    if route in KEY_PATHS:
        try:
            return key_setting(route, data)
        except OSError:
            raise SaveError(500, "Windows 无法访问密钥设置。请检查当前 Windows 账户及文件权限，再试一次。") from None
    if route == "/api/scoring/sessions":
        return list_scoring_sessions()
    session_id = data.get("sessionId")
    require(isinstance(session_id, str) and re.fullmatch(SESSION_ID, session_id), "请先选择本机已保存的录音。")
    folder = recording_locations.session_folder(session_id)
    require(scoring_session(folder), "录音缺少送评文件。请确认本场录音已保存，再刷新列表。", 409)
    review_path = folder / "assessment-result.json"
    if route == "/api/scoring/recording":
        require(review_path.is_file() and review_path.resolve() == review_path, "本场还没有可回听的评分记录。", 404)
        receipt = json.loads(review_path.read_bytes())
        expected = receipt.get("audioSha256") or receipt.get("interviewSupplement", {}).get("audioSha256")
        require(assessment_source.is_fingerprint(expected), "这份评分没有保存录音校验信息，请从本机录音文件夹回听。", 409)
        try:
            wav = scoring.read_file(folder / "recording.wav", "录音", ".wav", 64 * 1024 * 1024)
        except scoring.InputIssue as exc:
            raise SaveError(422, str(exc)) from None
        require(assessment_source.fingerprint(wav) == expected, "这段录音与送评时不同，请检查本场录音文件。", 409)
        return wav
    if route == "/api/scoring/review":
        return saved_assessment(review_path)
    require(data.get("consent") is True, "请确认双方同意将本场录音送交 OpenAI 并使用 API 额度。")
    key = request_api_key(data)
    # A database reservation covers other tabs and other loopback server instances.
    # The recording stays readable and a terminated process releases its reservation.
    db_path = folder / ".chunks.sqlite3"
    require(db_path.resolve() == db_path, "录音索引位置不正确。请检查本场保存文件夹。", 409)
    with closing(sqlite3.connect(db_path, timeout=0)) as db:
        try:
            db.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            if exc.sqlite_errorcode in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                raise SaveError(409, "本场录音已有请求正在处理。请等待本次结果。") from None
            raise
        supplement = route == "/api/scoring/complete-review"
        original = None
        try:
            if review_path.exists():
                saved = saved_assessment(review_path)
                if not supplement or "interviewReview" in saved["result"]:
                    return saved
                original = json.loads(review_path.read_bytes())
                require("interviewTimeline" not in original and "interviewSupplement" not in original
                        and "interviewReview" not in (original.get("result") or {}),
                        "这场录音已有转写请求记录，请检查原成绩文件。", 409)
            elif supplement:
                raise SaveError(404, "请先选择已有成绩、缺少逐字稿的录音。")
            payload, audio, windows, timeline = scoring.prepare(
                [folder / name for name in SCORING_INPUTS], recorded_windows=True,
                include_context=True, transcript_only=supplement)
        except scoring.InputIssue as exc:
            raise SaveError(422, str(exc)) from None
        audio_sha256 = assessment_source.fingerprint(audio)
        if supplement:
            require("audioSha256" not in original or original["audioSha256"] == audio_sha256,
                    "这段录音与送评时不同，请检查本场录音文件。", 409)
        else:
            source = assessment_source.load(folder / "recording.wav", audio_sha256, audio=audio)
        del audio
        try:
            reply, model = scoring.send_once(payload, key)
        except scoring.InputIssue as exc:
            raise SaveError(502, str(exc)) from None
        if supplement:
            obj = scoring.assessment_object(reply, "interviewReview") or {}
            rows = scoring.interview_review(obj.get("interviewReview"), timeline)
            review = {"result": {**saved["result"], "interviewReview": rows}, "model": saved["model"]}
            receipt = {**original, "interviewSupplement": {
                "providerReply": reply, "model": model, "audioSha256": audio_sha256, "interviewTimeline": timeline}}
        else:
            result, _ = scoring.format_result(reply, windows=windows, candidate_turns=source.turns, timeline=timeline)
            review = {"result": assessment_view(result, source), "model": model}
            receipt = {**review, "providerReply": reply, "audioSha256": audio_sha256, "interviewTimeline": timeline}
        try:
            save_json(review_path, receipt)
        except OSError:
            # The caller already paid for the assessment. Keep it available for manual download.
            return {"ok": True, "saved": False, **review}
        return {"ok": True, **review}


PREVIEW_ROUTES = {f"/voice-previews/{name}.flac": name for name in realtime_voice.VOICES}


def voice_preview(name):
    directory = recording_locations.profile() / "Voice previews"
    path = directory / (name + ".flac")
    try:
        cached = path.read_bytes()
        if cached.startswith(b"fLaC"):
            return cached
    except FileNotFoundError:
        pass
    with urlopen("https://cdn.openai.com/API/voice-previews/" + name + ".flac", timeout=10) as response:
        limit = 8 * 1024 * 1024
        data = response.read(limit + 1)
    if not data.startswith(b"fLaC") or len(data) > limit:
        raise ValueError("Invalid voice preview")
    directory.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=directory, delete=False) as tmp:
        pending = Path(tmp.name)
    try:
        pending.write_bytes(data)
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)
    return data


class ExaminerHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.serve_page(send_body=True)

    def do_HEAD(self):
        self.serve_page(send_body=False)

    def valid_host(self):
        port = self.server.server_port
        return self.headers.get("Host", "").lower() in {f"localhost:{port}", f"127.0.0.1:{port}"}

    def do_POST(self):
        # Browser uploads and disk writes are accepted only from this loopback page.
        status = 200
        try:
            require(self.valid_host() and self.headers.get("Origin") == "http://" + self.headers.get("Host", "").lower(),
                    "Open the local interview page to save recordings.", 403)
            desktop_token = os.environ.get("IELTS_DESKTOP_TOKEN")
            if desktop_token:
                presented = self.headers.get("X-IELTS-Desktop", "")
                require(presented.isascii() and hmac.compare_digest(presented, desktop_token),
                        "请在本机桌面应用中打开工作台。", 403)
            match = SESSION_ROUTE.fullmatch(self.path)
            is_scoring = self.path in SCORING_PATHS or self.path in FOLDER_PATHS
            bank_install = self.path == "/api/bank/install"
            bank_import = self.path in ("/api/bank/import", "/api/bank/match")
            voice_session = self.path == "/api/voice/session"
            history = talk_history.ROUTE.fullmatch(self.path)
            practice = self.path == practice_history.ROUTE
            history_list = self.path == talk_history.LIST
            require(match or is_scoring or bank_install or bank_import or voice_session or history or history_list or practice,
                    "Unknown recording route.", 404)
            action = match.group(2) if match else ""
            content_type, limit = "application/json", 8192 if is_scoring else 4 * 1024 * 1024
            if practice:
                limit = 64 * 1024
            if history and history.group(2).startswith("chunks/"):
                content_type, limit = "application/octet-stream", 4 * 1024 * 1024
            elif voice_session:
                limit = realtime_voice.MAX_SDP_BYTES * 2
            elif action == "wav":
                content_type, limit = "audio/wav", 128 * 1024 * 1024
            elif action.startswith("chunks/"):
                content_type, limit = "application/octet-stream", 64 * 1024 * 1024
            require(self.headers.get_content_type() == content_type, "Unsupported upload type.", 415)
            length = self.headers.get("Content-Length", "")
            require(not self.headers.get("Transfer-Encoding") and re.fullmatch(r"[0-9]{1,10}", length),
                    "A fixed upload length is required.", 411)
            length = int(length)
            require(0 < length <= limit, "Recording request too large or empty.", 413)
            self.connection.settimeout(30)
            raw = self.rfile.read(length)
            require(len(raw) == length, "Audio upload was interrupted. Retry this part.")
            if bank_install:
                require(json_object(raw) == {}, "The bank installation takes no arguments.")
                try:
                    local_bank.install()
                except local_bank.InvalidSupplement:
                    raise SaveError(422, "invalid-local-supplement") from None
                except (OSError, ValueError, KeyError, TypeError, http.client.HTTPException):
                    raise SaveError(503, "Question bank download failed. Check your connection and try again.") from None
                result = {"ok": True}
            elif bank_import:
                try:
                    receipt = bank_transfer.update(local_bank.bank_directory(), ROOT, json_object(raw),
                                                   paste=self.path == "/api/bank/match")
                except FileNotFoundError:
                    raise SaveError(422, "bank-materials-missing") from None
                except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
                    raise SaveError(422, "bank-format-invalid") from None
                except (OSError, sqlite3.Error):
                    raise SaveError(503, "bank-storage-unavailable") from None
                result = {"ok": True, **receipt}
            elif practice:
                data = json_object(raw)
                require(practice_history.valid_request(data),
                        "Invalid practice entry. Select a question from the question bank.")
                result = practice_history.handle(data, SESSION_ID)
            elif is_scoring:
                result = process_scoring(self.path, json_object(raw))
                if self.path == "/api/scoring/recording":
                    self.send_response(200)
                    self.send_header("Content-Type", "audio/wav")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header("Content-Length", str(len(result)))
                    self.end_headers()
                    try:
                        self.wfile.write(result)
                    except ConnectionError:
                        pass
                    return
            elif voice_session:
                data = json_object(raw)
                mode = data.get("mode", "conversation")
                require(data.get("consent") is True,
                        "请先确认将本题文字发送给 OpenAI 朗读并使用 API 额度。" if mode == "examiner" else
                        "请先开启实时考官，确认将考生语音发送给 OpenAI 并使用 API 额度。" if mode == "live_examiner" else
                        "请先确认将实时麦克风音频发送给 OpenAI 并使用 API 额度。")
                require("model" not in data or isinstance(data["model"], str),
                        "语音模型无效。请重新选择模型。")
                result = realtime_voice.negotiate(data.get("sdp"), request_api_key(data),
                                                  data.get("voice", "alloy"), mode, model=data.get("model"))
            elif history or history_list:
                session, operation = history.groups() if history else (None, "list")
                payload = raw if operation.startswith("chunks/") else json_object(raw)
                if operation == "assess":
                    result = talk_assessment.assess(recording_locations.default_root(), session, payload, request_api_key, save_json)
                else:
                    result = talk_history.handle(recording_locations.default_root(), session, operation, payload, save_json)
                if isinstance(result, talk_history.WavSlice):
                    try:
                        result.send(self)
                    except ConnectionError:
                        pass
                    return
            else:
                result = save_recording(match.group(1), action, raw)
        except (SaveError, realtime_voice.VoiceError, talk_history.HistoryError) as exc:
            status, result = exc.status, {"ok":False, "error":str(exc)}
        except (OSError, sqlite3.Error, ValueError, AttributeError, RecursionError):
            message = ("无法读取或保存练习进度。请检查本机存储空间和文件权限后重试。"
                       if self.path == practice_history.ROUTE else
                       "无法读取或保存自由对话。请检查本机存储空间和录音文件夹权限。"
                       if self.path.startswith("/api/talk-history/") else
                       "无法读取本机评分资料。请检查录音文件夹和文件权限。"
                       if self.path in SCORING_PATHS else
                       "Cannot write the recording. Check free space and folder access, then retry or download.")
            status, result = 500, {"ok":False, "error":message}
        body = json.dumps(result, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except ConnectionError:
            pass

    def serve_page(self, send_body):
        if not self.valid_host():
            self.send_error(403)
            return
        route = unquote(urlsplit(self.path).path)
        bank_request = route == "/studio-bank.js"
        voice = PREVIEW_ROUTES.get(route)
        if voice and self.headers.get("Sec-Fetch-Site") == "cross-site":
            self.send_error(403)
            return
        if not voice and not bank_request and route not in ROUTES:
            self.send_error(404)
            return
        try:
            if voice:
                page, content_type = voice_preview(voice), "audio/flac"
            elif bank_request:
                page, content_type = local_bank.browser_script(), "text/javascript; charset=utf-8"
            else:
                page, content_type = PAGE.read_bytes(), "text/html; charset=utf-8"
        except (OSError, ValueError, TypeError, KeyError):
            if voice:
                self.send_error(503, "Connect to the internet once to download this voice preview.")
                return
            if bank_request:
                self.send_error(404, "Local seasonal bank is unavailable. Open the app to import it.")
                return
            self.send_error(503, "Cannot read the examiner page. Restore the bundled HTML and refresh.")
            return
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Content-Length", str(len(page)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Examiner-Instance", INSTANCE)
        self.send_header("ETag", '"' + hashlib.sha256(page).hexdigest() + '"')
        self.end_headers()
        if send_body:
            try:
                self.wfile.write(page)
            except ConnectionError:
                pass  # The tab closed before the response finished.

    def log_message(self, format, *args):
        pass


def same_instance(port):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=2)
    try:
        conn.request("HEAD", "/")
        reply = conn.getresponse()
        return (reply.status == 200 and reply.getheader("X-Examiner-Instance") == INSTANCE
                and reply.getheader("ETag") == '"' + hashlib.sha256(PAGE.read_bytes()).hexdigest() + '"')
    except (OSError, http.client.HTTPException):
        return False
    finally:
        conn.close()


class LocalServer(ThreadingHTTPServer):
    # On Windows SO_REUSEADDR could let two servers bind the same port.
    allow_reuse_address = False


def show_url(port, open_browser):
    url = f"http://localhost:{port}/"
    print(url, flush=True)
    if open_browser:
        if not webbrowser.open(url, new=2):
            print("Open the address above in your browser. 请复制上方地址到浏览器打开。", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8767)
    parser.add_argument("--open", action="store_true", help="open the interview in the default browser")
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("port must be between 0 and 65535")
    if not PAGE.is_file():
        print("找不到完整的面试网页，请把启动程序和 IELTS Speaking.html 放在同一文件夹后重试。", file=sys.stderr)
        return 1
    try:
        server = LocalServer(("127.0.0.1", args.port), ExaminerHandler)
    except OSError:
        if args.port and same_instance(args.port):
            show_url(args.port, args.open)
            return 0
        print(f"无法使用本机端口 {args.port}。请从项目文件夹运行 python serve_examiner.py --open --port 8766，或直接打开 IELTS Speaking.html。", file=sys.stderr)
        return 1
    with server:
        show_url(server.server_port, args.open)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
