"""Load an optional, locally reviewed speaker transcript for an exact PCM WAV.

Bind an independently transcribed source file with:

    python assessment_source.py bind recording.wav reviewed-turns.json \
        --expected-wav-sha256 HEX --confirm-independent

Add --dry-run to validate without writing. The source JSON needs version 1 and
a turns array, each entry with role (candidate, examiner, unknown), text and
startMs/endMs in milliseconds from the start of the recording. Use null for
both times if untimed. Include the examiner and any ambiguous turns so that
repeated words cannot certify a candidate quote by mistake. Attribute roles
only when independently established. If a reviewed text differs from its
source, provide the original as sourceText as well. Do not use the scoring
response, question markers or shared-mic roles as a transcript source.

Use the WAV fingerprint recorded at transcription time. The command writes
assessment-source.json beside the WAV, never changes the WAV, and records the
source file SHA-256. The bound file keeps the original UTF-8 source text so
the reader can verify its bytes, including a byte-order mark if present.
A paid receipt can display local excerpts after binding if it records the
submitted WAV fingerprint. A receipt from before that fingerprint was stored
still displays its saved scores with evidence withheld.
"""
import argparse
from dataclasses import dataclass
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import wave


FILENAME = "assessment-source.json"
VERSION = 1
PROVENANCE = "independent-reviewed"
MAX_SOURCE_BYTES = 512 * 1024
MAX_BOUND_BYTES = 2 * MAX_SOURCE_BYTES + 1024
MAX_WAV_BYTES = 64 * 1024 * 1024
MAX_TURNS = 600
MAX_TURN_CHARS = 4000
ROLES = {"candidate", "examiner", "unknown"}
SHA256 = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True)
class LocalSource:
    status: str
    turns: tuple = ()


def fingerprint(raw):
    return hashlib.sha256(raw).hexdigest()


def is_fingerprint(value):
    return isinstance(value, str) and SHA256.fullmatch(value) is not None


def regular_file(info):
    return (stat.S_ISREG(info.st_mode)
            and not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def direct_file(path):
    info = path.lstat()
    if not regular_file(info) or path.resolve(strict=True) != path:
        raise ValueError("Use a direct local file path without links.")
    return info


def read_local_file(path, limit):
    path = path.absolute()
    before = direct_file(path)
    with path.open("rb") as stream:
        opened = os.fstat(stream.fileno())
        if not os.path.samestat(before, opened) or not regular_file(opened):
            raise ValueError("Local file changed while opening.")
        if not 0 < opened.st_size <= limit:
            raise ValueError("Local file is empty or exceeds the size limit.")
        raw = stream.read(limit + 1)
        after = os.fstat(stream.fileno())
        current = path.lstat()
    if (len(raw) != opened.st_size or after.st_size != opened.st_size
            or after.st_mtime_ns != opened.st_mtime_ns or not regular_file(current)
            or not os.path.samestat(opened, current) or path.resolve(strict=True) != path):
        raise ValueError("Local file changed while reading.")
    return raw


def read_recording(path):
    if path.suffix.lower() != ".wav":
        raise ValueError("Select the original PCM WAV recording.")
    return read_local_file(path, MAX_WAV_BYTES)


def recording_duration(audio):
    with wave.open(io.BytesIO(audio), "rb") as recording:
        frame_bytes = recording.getnchannels() * recording.getsampwidth()
        frames = recording.getnframes()
        rate = recording.getframerate()
        if not frame_bytes or not frames or not rate or frames * frame_bytes > len(audio):
            raise ValueError("The recording is not a complete PCM WAV.")
        remaining = frames
        while remaining:
            size = min(remaining, 65536)
            if len(recording.readframes(size)) != size * frame_bytes:
                raise ValueError("The recording is not a complete PCM WAV.")
            remaining -= size
        return frames * 1000 // rate


def unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Source JSON has duplicate fields.")
        result[key] = value
    return result


def decode_source(raw, fields):
    source = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique_fields)
    if (not isinstance(source, dict) or set(source) != fields
            or type(source["version"]) is not int or source["version"] != VERSION):
        raise ValueError("Source JSON must have the supported version and fields.")
    return source


def reviewed_turns(turns, duration):
    if not isinstance(turns, list) or not 0 < len(turns) <= MAX_TURNS:
        raise ValueError("Provide a bounded, nonempty array of reviewed turns.")
    previous_end = 0
    timed_roles = set()
    fields = {"role", "text", "sourceText", "startMs", "endMs"}
    for turn in turns:
        if not isinstance(turn, dict) or turn.keys() - fields:
            raise ValueError("Each turn must use the supported role, text and time fields.")
        role = turn.get("role")
        if not isinstance(role, str) or role not in ROLES:
            raise ValueError("Use candidate, examiner or unknown for each turn.")
        for key in ("text", "sourceText") if "sourceText" in turn else ("text",):
            value = turn.get(key)
            if not isinstance(value, str) or not value.strip() or len(value) > MAX_TURN_CHARS:
                raise ValueError("Provide bounded, nonempty text for each turn.")
            value.encode("utf-8")  # Reject lone surrogates decoded from JSON escapes.
        start, end = turn.get("startMs"), turn.get("endMs")
        if start is None and end is None:
            continue
        if (type(start) is not int or type(end) is not int
                or not previous_end <= start < end <= duration):
            raise ValueError("Timed turns must be ordered, nonoverlapping and within the WAV.")
        previous_end = end
        timed_roles.add(role)
    if not {"candidate", "examiner"} <= timed_roles:
        raise ValueError("Provide independently labelled, timed candidate and examiner turns.")
    return tuple(turns)


SOURCE_FIELDS = {"version", "turns"}
BOUND_FIELDS = {"version", "provenance", "wavSha256", "sourceSha256", "sourceJson"}


def load(wav_path, expected_sha256, *, audio=None):
    """Best effort, local only. Invalid optional source never blocks a score."""
    wav_path = Path(wav_path)
    sidecar = wav_path.with_name(FILENAME)
    try:
        sidecar.lstat()
    except FileNotFoundError:
        return LocalSource("missing")
    except OSError:
        return LocalSource("rejected")
    if not is_fingerprint(expected_sha256):
        return LocalSource("rejected")
    try:
        bound = decode_source(read_local_file(sidecar, MAX_BOUND_BYTES), BOUND_FIELDS)
        if (bound["wavSha256"] != expected_sha256 or bound["provenance"] != PROVENANCE
                or not isinstance(bound["sourceJson"], str)):
            raise ValueError("Source does not match the independently reviewed WAV.")
        source_bytes = bound["sourceJson"].encode("utf-8")
        if not 0 < len(source_bytes) <= MAX_SOURCE_BYTES or fingerprint(source_bytes) != bound["sourceSha256"]:
            raise ValueError("Reviewed source fingerprint does not match.")
        source = decode_source(source_bytes, SOURCE_FIELDS)
        if audio is None:
            audio = read_recording(wav_path)
        else:
            direct_file(wav_path.absolute())
        if fingerprint(audio) != expected_sha256:
            raise ValueError("Recording does not match the submitted WAV.")
        return LocalSource("verified", reviewed_turns(source["turns"], recording_duration(audio)))
    except (OSError, ValueError, RecursionError, RuntimeError, wave.Error, EOFError):
        return LocalSource("rejected")


def bind(wav_path, source_path, expected_sha256, *, dry_run=False):
    wav_path = Path(wav_path)
    audio = read_recording(wav_path)
    if not is_fingerprint(expected_sha256) or fingerprint(audio) != expected_sha256:
        raise ValueError("WAV SHA-256 does not match the fingerprint supplied.")
    raw = read_local_file(Path(source_path), MAX_SOURCE_BYTES)
    source = decode_source(raw, SOURCE_FIELDS)
    reviewed_turns(source["turns"], recording_duration(audio))
    bound = {"version": VERSION, "provenance": PROVENANCE, "wavSha256": expected_sha256,
             "sourceSha256": fingerprint(raw), "sourceJson": raw.decode("utf-8")}
    data = (json.dumps(bound, ensure_ascii=False, separators=(",", ":")) + "\n").encode()
    if len(data) > MAX_BOUND_BYTES:
        raise ValueError("Bound transcript exceeds the size limit.")
    destination = wav_path.with_name(FILENAME)
    if not dry_run:
        with destination.open("xb") as stream:
            stream.write(data)
    return destination


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("bind", help="Bind independently reviewed turns to an exact PCM WAV.")
    command.add_argument("wav", type=Path)
    command.add_argument("source", type=Path)
    command.add_argument("--expected-wav-sha256", required=True)
    command.add_argument("--confirm-independent", action="store_true", required=True,
                         help="Confirm independent transcription and speaker attribution.")
    command.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    try:
        destination = bind(args.wav, args.source, args.expected_wav_sha256, dry_run=args.dry_run)
    except (OSError, ValueError, RecursionError, RuntimeError, wave.Error, EOFError) as issue:
        parser.exit(1, f"{issue}\n")
    print(("Validated " if args.dry_run else "Saved ") + str(destination))


if __name__ == "__main__":
    main()
