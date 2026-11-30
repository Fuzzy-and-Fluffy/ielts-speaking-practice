"""Prepare and submit one audio assessment to OpenAI."""
import base64
import http.client
import io
import json
from pathlib import Path
import re
import wave


MODEL = "gpt-audio-1.5"
KINDS = (("整场录音", ".wav"), ("题目标记", ".json"), ("本场评分要求与试题", ".txt"))
CRITERIA = ("fluency", "lexical", "grammar", "pronunciation")


class InputIssue(Exception):
    """An actionable message suitable to show without exposing private content."""


def read_file(path, label, extension, limit):
    if path.suffix.lower() != extension or not path.is_file():
        raise InputIssue(f"请选择考官页面导出的{label}（{extension}）。")
    try:
        with path.open("rb") as source:
            data = source.read(limit + 1)
    except OSError:
        raise InputIssue(f"无法读取{label}。请检查文件是否可以在本机打开。") from None
    if not 0 < len(data) <= limit:
        raise InputIssue(f"{label}为空或过大。请重新选择本场导出文件（上限 {limit // 1048576} MB）。")
    return data


def read_answer_windows(index):
    windows = index.get("answerWindows", [])
    if not isinstance(windows, list):
        raise InputIssue("作答时段记录损坏，请检查原录音及题目标记。")
    last = 0
    for window in windows:
        if not (isinstance(window, dict) and type(window.get("startMs")) is int
                and type(window.get("endMs")) is int
                and last <= window["startMs"] < window["endMs"] <= index["durationMs"]):
            raise InputIssue("作答时段与录音时长不一致，请检查本场题目标记。")
        last = window["endMs"]
    return windows


def prepare(paths, *, recorded_windows=False):
    audio, markers, brief = [
        read_file(Path(path), label, ext, limit * 1048576)
        for path, (label, ext), limit in zip(paths, KINDS, (64, 1, 1), strict=True)
    ]
    try:
        with wave.open(io.BytesIO(audio), "rb") as wav:
            if not wav.getnframes() or not wav.getframerate():
                raise ValueError()
            frames = wav.getnframes()
            if len(wav.readframes(frames)) != frames * wav.getnchannels() * wav.getsampwidth():
                raise ValueError()
    except (wave.Error, EOFError, ValueError, OSError):
        raise InputIssue("录音不是完整的 PCM WAV。请在考官页面重新导出 WAV。") from None
    try:
        index = json.loads(markers.decode("utf-8-sig"))
        segments = index["segments"]
        duration = index["durationMs"]
        if not isinstance(segments, list) or not segments or not isinstance(duration, (float, int)) or duration <= 0:
            raise ValueError()
        for segment in segments:
            if not isinstance(segment["label"], str) or not 0 <= segment["startMs"] <= segment["endMs"] <= duration:
                raise ValueError()
    except (KeyError, TypeError, ValueError):
        raise InputIssue("题目标记格式不完整。请从同一场模拟考试重新下载题目标记 JSON。") from None
    windows = read_answer_windows(index) if recorded_windows else []
    try:
        brief = brief.decode("utf-8-sig").strip()
        if not brief or any(key not in brief for key in CRITERIA):
            raise ValueError()
    except ValueError:
        raise InputIssue("请选择考官页面导出的本场评分要求与试题 TXT。") from None
    coaching_request = (
        'Include a top-level coaching array with one entry for each substantive answer that could benefit from practice across Parts 1, 2 and 3. '
        'Use the actual part number and a short English question or topic. '
        'Each entry has part (1, 2 or 3), question, focus (one concrete change to how the answer is developed), drill (an actionable rehearsal step), idea (an optional brainstorming angle), example (a natural English improved answer preserving the original meaning and details), and quote (an optional exact candidate excerpt). '
        'Write focus, drill and idea in the requested report language. '
        'If speaker attribution is uncertain, give a question-based exercise and example instead. '
        'Phrase all advice as suggestions; never attribute unverified speech, pauses or personal details to the candidate. '
        'Label hypothetical details as possibilities. '
        'Only cover answers for which usable material exists; use [] for insufficient evidence. '
        'Examples are practice material, never evidence for a band.'
    )
    return {
        "model": MODEL, "store": False, "modalities": ["text"],
        "messages": [{"role": "user", "content": [
            {"type": "text", "text": brief},
            {"type": "text", "text": "Question timeline in milliseconds (orientation only):\n" + json.dumps(index, ensure_ascii=False)},
            {"type": "text", "text": (
                "The original recording includes all parts. Listed answer windows indicate committed microphone input after examiner playback; "
                "these windows may cover only part of the recording and do not prove who spoke or the exact words." if windows else
                "Speaker roles are unverified on this shared microphone. Do not assign an examiner's words to the candidate."
            ) + " Return the finished JSON now, even for insufficient evidence. Use JSON null, never a promise to score later. "
                "Use evidence only from the material you can identify." + ("" if coaching_request in brief.partition("Interview paper / 本场试题")[0] else " " + coaching_request)},
            {"type": "input_audio", "input_audio": {"format": "wav", "data": base64.b64encode(audio).decode("ascii")}},
        ]}],
    }


def send_once(payload, key):
    """One fixed HTTPS destination, no redirects, retries or model substitutions."""
    conn = http.client.HTTPSConnection("api.openai.com", timeout=300)
    try:
        conn.request("POST", "/v1/chat/completions", body=json.dumps(payload).encode("utf-8"),
                     headers={"Content-Type": "application/json", "Authorization": "Bearer " + key})
        response = conn.getresponse()
        status, raw = response.status, response.read()
    except (OSError, http.client.HTTPException):
        raise InputIssue("连接中断或超时。服务可能已收到请求。请先核对 API 用量，再决定是否重新送评。") from None
    finally:
        conn.close()
    if status != 200:
        guidance = {
            400: "请求未被接受。请确认三份导出文件有效，录音在模型可接收的时长内。",
            401: "密钥无效。请重新输入可用的 OpenAI API 密钥。",
            403: "此密钥没有使用该音频模型的权限。请检查 API 项目的模型权限。",
            404: "此 API 项目无法访问该音频模型。请检查模型权限。",
            413: "录音超出服务接收上限。请使用较短的一场录音及其配套文件。",
            429: "额度不足或触发频率限制。请检查现有 API 额度与用量，再决定是否重试。",
        }
        raise InputIssue(f"OpenAI 返回 HTTP {status}。{guidance.get(status, '请检查 API 服务状态和用量后再决定是否重试。')}")
    try:
        reply = json.loads(raw)
        message = reply["choices"][0]["message"]
        content = message.get("content") or message.get("refusal") or ""
        if isinstance(content, list):
            content = "\n".join(part["text"] for part in content if isinstance(part, dict)
                                and part.get("type") == "text" and isinstance(part.get("text"), str))
        if not isinstance(content, str):
            raise ValueError()
        return content, reply.get("model") or MODEL
    except (ValueError, TypeError, AttributeError, LookupError):
        # A 200 receipt can be billed even if no message was returned. Persist the
        # incomplete outcome so reopening this recording cannot resubmit it.
        return "", MODEL


def incomplete():
    return {"status": "incomplete", "attribution": "unverified", "mode": "audio", "criteria": {
        key: {"score": None, "evidence": [], "uncertainty": ""} for key in CRITERIA}}


def assessment_object(raw):
    decoder = json.JSONDecoder()
    found = []
    position = 0
    while (position := raw.find("{", position)) != -1:
        try:
            obj, end = decoder.raw_decode(raw, position)
        except (ValueError, RecursionError):
            position += 1
            continue
        position = end
        if isinstance(obj, dict) and "criteria" in obj:
            found.append(obj)
    return found[0] if len(found) == 1 else None


def verified_excerpt(item, turns):
    # A quote is displayed only when matched against an independent candidate transcript.
    # Cite the start of that source turn, not a guessed word-level timestamp.
    quote = item.get("quote")
    quotes = [quote] if isinstance(quote, str) else re.findall(r'["“]([^"”\n]+)["”]', item.get("observation", ""))
    for quote in quotes:
        words = quote.split()
        if len(words) < 3:
            continue
        phrase = r"(?<!\w)" + r"\s+".join(map(re.escape, words)) + r"(?!\w)"
        matches = [(turn, match) for turn in turns if isinstance(turn.get("text"), str)
                   for match in re.finditer(phrase, turn["text"], re.I)]
        if len(matches) == 1:
            turn, match = matches[0]
            if any(other is not turn and re.search(phrase, other.get("sourceText", other.get("text", "")), re.I)
                   for other in turns):
                continue
            start, end = turn.get("startMs"), turn.get("endMs")
            if turn.get("role") != "candidate" or type(start) is not int or type(end) is not int or not 0 <= start < end:
                continue
            hint = item.get("time")
            if hint not in (None, "null"):
                if not isinstance(hint, str) or not re.fullmatch(r"\d{1,3}:[0-5]\d", hint):
                    continue
                minutes, seconds = map(int, hint.split(":"))
                if not start <= (minutes * 60 + seconds) * 1000 < end:
                    continue
            return {"time": None, "turnStartMs": start, "turnEndMs": end, "observation": match.group()}
    return None


def practice_coaching(value, candidate_turns):
    if not isinstance(value, list):
        return []
    exercises = []
    for entry in value[:32]:
        if not isinstance(entry, dict) or type(entry.get("part")) is not int or entry["part"] not in (1, 2, 3):
            continue
        required = ("question", "focus", "drill", "example")
        if any(not isinstance(entry.get(k), str) or not 0 < len(entry[k].strip()) <= 2400 for k in required):
            continue
        row = {key: entry[key].strip() for key in required}
        row["part"] = entry["part"]
        if isinstance(entry.get("idea"), str) and entry["idea"].strip():
            row["idea"] = entry["idea"].strip()[:2400]
        if isinstance(entry.get("quote"), str):
            excerpt = verified_excerpt({"quote": entry["quote"][:2400]}, candidate_turns)
            if excerpt:
                row["excerpt"] = excerpt["observation"]
        exercises.append(row)
    return exercises


def format_result(raw, *, candidate_turns=(), windows=()):
    result = incomplete()
    try:
        obj = assessment_object(raw)
        if not obj or obj["mode"] not in ("audio", "transcript"):
            raise ValueError()
        result["mode"] = obj["mode"]
        for key in CRITERIA:
            row = obj["criteria"][key]
            number = row["score"]
            if number == "null":
                number = None
            if number is not None and (type(number) is not int or not 0 <= number <= 9):
                raise ValueError()
            evidence = row["evidence"]
            if not isinstance(evidence, list) or (number is not None and not evidence):
                raise ValueError()
            if result["mode"] == "transcript" and key == "pronunciation" and (number is not None or evidence):
                raise ValueError()
            verified = []
            for item in evidence:
                if not isinstance(item.get("observation"), str) or not item["observation"].strip():
                    raise ValueError()
                match = verified_excerpt(item, candidate_turns)
                if match and match not in verified:
                    verified.append(match)
            # Model-written free text may attribute the other speaker even without quotation
            # marks. Keep it in the original receipt; publish only source-matched excerpts.
            result["criteria"][key] = {"score": number, "evidence": verified, "uncertainty": ""}
        rated = sum(row["score"] is not None for row in result["criteria"].values())
        result["status"] = "estimated" if rated == 4 else "partial" if rated else "incomplete"
        if windows:
            result["attribution"] = "answer-windows"
            result["answerWindows"] = [{"startMs": w["startMs"], "endMs": w["endMs"]} for w in windows]
        if any(row["evidence"] for row in result["criteria"].values()):
            result["attribution"] = "candidate-transcript"
        coaching = practice_coaching(obj.get("coaching"), candidate_turns) if rated else []
        if coaching:
            result["coaching"] = coaching
        valid = True
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        result, valid = incomplete(), False
    return json.dumps(result, ensure_ascii=False, indent=2), valid
