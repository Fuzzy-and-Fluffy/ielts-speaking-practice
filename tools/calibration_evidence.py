"""Bind EdUHK source turn transcripts to an exact calibration WAV, entirely offline."""
import hashlib
from pathlib import Path
import re
import sqlite3
import subprocess
import wave


def verified_turns(database, sample, wav_path, expected_sha256, ffmpeg):
    database, wav_path = Path(database).resolve(), Path(wav_path)
    if hashlib.sha256(wav_path.read_bytes()).hexdigest() != expected_sha256:
        raise ValueError("Calibration WAV fingerprint mismatch")
    turns = []
    with sqlite3.connect(database.as_uri() + "?mode=ro", uri=True) as db, wave.open(str(wav_path)) as wav:
        if (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) != (16000, 1, 2):
            raise ValueError("Unexpected calibration audio format")
        rows = db.execute("SELECT ordinal, role, transcript, quote_text, path, sha256, track_url, review_required "
                          "FROM canonical_turns WHERE sample_id=? ORDER BY ordinal", (sample,))
        for ordinal, role, transcript, text, relative, digest, url, pending in rows:
            clip = (database.parent / relative).resolve()
            if not clip.is_relative_to(database.parent) or hashlib.sha256(clip.read_bytes()).hexdigest() != digest:
                raise ValueError("Source audio fingerprint mismatch")
            pcm = subprocess.run([str(ffmpeg), "-loglevel", "error", "-i", "pipe:0", "-ac", "1",
                                  "-ar", "16000", "-f", "s16le", "pipe:1"],
                                 input=clip.read_bytes(), capture_output=True, check=True).stdout
            start = wav.tell()
            if len(pcm) % 2 or wav.readframes(len(pcm) // 2) != pcm or not pcm:
                raise ValueError("Source turns do not match the calibration WAV")
            suffix = re.search(r"[-_]([ES])\d+\.mp3$", url, re.I)
            expected_role = {"E": "examiner", "S": "candidate"}.get(suffix[1].upper()) if suffix else None
            # Category 4 was used to assemble this calibration series.
            original = db.execute("SELECT transcript_role, transcript, track_url FROM utterance_variants "
                                  "WHERE sample_id=? AND category=4 AND ordinal=?", (sample, ordinal)).fetchone()
            if not original or original[2] != url or not pending and (role != expected_role or original[0] != role):
                raise ValueError("Ambiguous source role or transcript")
            # An annotation or wording correction can differ across the two transcripts.
            # Authorise only the common verbatim span, retaining the full source to detect ambiguous quotes.
            canonical = " ".join((text or "").split())
            common = canonical in " ".join(original[1].split()) and canonical in " ".join(transcript.split())
            turns.append({"role": "unknown" if pending else role, "text": canonical if common and not pending else "", "sourceText": original[1],
                          "startMs": (start*1000+15999)//16000,
                          "endMs": wav.tell()*1000//16000})
        if not turns or wav.tell() != wav.getnframes():
            raise ValueError("Source turn list does not cover this WAV")
    return turns
