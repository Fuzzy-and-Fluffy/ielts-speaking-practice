"""Check official Windows releases. A network or cache failure leaves practice available."""
from contextlib import closing
from dataclasses import dataclass
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import tempfile
from threading import Event, Thread
import time
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


REPOSITORY = "Fuzzy-and-Fluffy/ielts-speaking-practice"
RELEASES = "https://api.github.com/repos/" + REPOSITORY + "/releases"
DOWNLOADS = "https://github.com/" + REPOSITORY + "/releases/download/"
ASSET_HOSTS = {"release-assets.githubusercontent.com", "objects.githubusercontent.com"}
VERSION = re.compile(r"(0|[1-9][0-9]{0,2})\.(0|[1-9][0-9]{0,2})\.(0|[1-9][0-9]{0,4})")
DIGEST = re.compile(r"[0-9a-f]{64}")
MAX_PACKAGE = 128 * 1024 * 1024
MAX_METADATA = 4 * 1024 * 1024
PAGE_SIZE = 50
MAX_PAGES = 10
STARTUP_WAIT = 2.5
CHUNK = 256 * 1024
FAILURES = (OSError, ValueError, TypeError, KeyError, sqlite3.Error, http.client.HTTPException, RecursionError)


def version_numbers(value):
    match = VERSION.fullmatch(value) if isinstance(value, str) else None
    if not match:
        raise ValueError("Expected a numeric Windows product version")
    major, minor, build = map(int, match.groups())
    if major > 255 or minor > 255 or build > 65535:
        raise ValueError("Version exceeds Windows Installer limits")
    return major, minor, build


def filename(version):
    return f"IELTS-Speaking-Practice-{version}-Windows-x64.msi"


@dataclass(frozen=True)
class VerifiedUpdate:
    path: Path
    version: str
    sha256: str
    size: int


class OfficialRedirects(HTTPRedirectHandler):
    max_redirections = 3

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        source, target = urlsplit(req.full_url), urlsplit(newurl)
        if (source.netloc not in {"github.com", *ASSET_HOSTS} or target.scheme != "https"
                or target.netloc not in ASSET_HOSTS or target.fragment):
            raise ValueError("Unexpected release redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open(url, timeout):
    headers = {"User-Agent":"IELTS-Speaking-Practice-Updater", "Accept-Encoding":"identity", "Cache-Control":"no-cache"}
    if url.startswith(RELEASES):
        headers.update({"Accept":"application/vnd.github+json", "X-GitHub-Api-Version":"2022-11-28"})
    return build_opener(OfficialRedirects()).open(Request(url, headers=headers), timeout=timeout)


def _json(url, timeout):
    with _open(url, timeout) as response:
        if response.status != 200 or response.geturl() != url:
            raise ValueError("Unexpected release metadata response")
        data = response.read(MAX_METADATA + 1)
    if len(data) > MAX_METADATA:
        raise ValueError("Release metadata is too large")
    return json.loads(data)


def _eligible(release, allow_preview):
    if not isinstance(release, dict) or release.get("draft") is not False:
        return None
    preview, tag = release.get("prerelease"), release.get("tag_name")
    if type(preview) is not bool or (preview and not allow_preview) or not isinstance(tag, str) or not tag.startswith("v"):
        return None
    name = release.get("name")
    if isinstance(name, str) and re.search(r"\b(?:nightly|snapshot)\b", name, re.IGNORECASE):
        return None
    try:
        return version_numbers(tag[1:])
    except ValueError:
        return None


def _asset(cache, release):
    version = release["tag_name"][1:]
    name = filename(version)
    assets = release.get("assets")
    if not isinstance(assets, list):
        raise ValueError("Missing release assets")
    matching = [a for a in assets if isinstance(a, dict) and a.get("name") == name]
    if len(matching) != 1:
        raise ValueError("Missing or ambiguous Windows installer")
    asset = matching[0]
    url = DOWNLOADS + "v" + version + "/" + name
    digest, size = asset.get("digest"), asset.get("size")
    if (asset.get("state") != "uploaded" or asset.get("browser_download_url") != url
            or not isinstance(digest, str) or not digest.startswith("sha256:") or not DIGEST.fullmatch(digest[7:])
            or type(size) is not int or not 512 <= size <= MAX_PACKAGE):
        raise ValueError("Invalid official Windows package metadata")
    return VerifiedUpdate(cache / digest[7:] / name, version, digest[7:], size)


def _latest(cache, current, allow_preview):
    latest, latest_number = None, current
    for index in range(1, MAX_PAGES + 1):
        rows = _json(f"{RELEASES}?per_page={PAGE_SIZE}&page={index}", 5)
        if not isinstance(rows, list) or len(rows) > PAGE_SIZE:
            raise ValueError("Invalid releases listing")
        for row in rows:
            number = _eligible(row, allow_preview)
            if number and number > latest_number:
                latest, latest_number = row, number
        if len(rows) < PAGE_SIZE:
            return _asset(cache, latest) if latest else None
    raise ValueError("Release listing exceeded its bounded range")


def _reparse(path):
    if path.is_symlink():
        return True
    return path.exists() and bool(getattr(path.lstat(), "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _matches(update):
    path = update.path
    if _reparse(path.parent) or _reparse(path) or not path.is_file() or path.stat().st_size != update.size:
        return False
    with path.open("rb") as handle:
        remaining, digest = update.size, hashlib.sha256()
        while remaining:
            data = handle.read(min(remaining, CHUNK))
            if not data:
                return False
            remaining -= len(data)
            digest.update(data)
        return not handle.read(1) and digest.hexdigest() == update.sha256


def _download(update):
    url = DOWNLOADS + "v" + update.version + "/" + update.path.name
    directory = update.path.parent
    if _reparse(directory):
        raise ValueError("Invalid update cache")
    directory.mkdir(exist_ok=True)
    temporary = None
    try:
        with _open(url, 8) as response:
            final = urlsplit(response.geturl())
            if (response.status != 200 or (response.geturl() != url and
                    (final.scheme != "https" or final.netloc not in ASSET_HOSTS or final.fragment))):
                raise ValueError("Unexpected Windows installer response")
            declared = response.headers.get("Content-Length")
            if declared is not None and declared != str(update.size):
                raise ValueError("Installer size differs from its release")
            digest, count, deadline = hashlib.sha256(), 0, time.monotonic() + 120
            with tempfile.NamedTemporaryFile(dir=directory, prefix="download-", suffix=".partial", delete=False) as stream:
                temporary = Path(stream.name)
                while count <= update.size:
                    if time.monotonic() > deadline:
                        raise ValueError("Installer download timed out")
                    data = response.read(min(CHUNK, update.size + 1 - count))
                    if not data:
                        break
                    count += len(data)
                    if count > update.size:
                        raise ValueError("Installer exceeds its release size")
                    digest.update(data)
                    stream.write(data)
                if count != update.size or digest.hexdigest() != update.sha256:
                    raise ValueError("Installer does not match its release")
                stream.flush()
                os.fsync(stream.fileno())
        temporary.replace(update.path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _cache(directory):
    path = Path(directory).absolute()
    if _reparse(path) or _reparse(path / "pending.sqlite3"):
        raise ValueError("Invalid update cache")
    return path


def _cached_item(cache, row):
    if row is None:
        return None
    version, digest, size = row
    try:
        version_numbers(version)
    except ValueError:
        return None
    if (not isinstance(digest, str) or not DIGEST.fullmatch(digest)
            or type(size) is not int or not 512 <= size <= MAX_PACKAGE):
        return None
    item = VerifiedUpdate(cache / digest / filename(version), version, digest, size)
    if _reparse(item.path.parent) or _reparse(item.path) or not item.path.is_file() or item.path.stat().st_size != size:
        return None
    return item


def _pending(cache, current):
    database = cache / "pending.sqlite3"
    if not database.is_file():
        return None
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True, timeout=0.15)) as db:
        row = db.execute("SELECT version, digest, size FROM pending WHERE id=1").fetchone()
    item = _cached_item(cache, row)
    return item if item and version_numbers(item.version) > current else None


def has_staged_update(cache_dir, current_version):
    """Cheap local hint only. This result never authorizes installation."""
    try:
        return _pending(_cache(cache_dir), version_numbers(current_version)) is not None
    except FAILURES:
        return False


def stage_update(cache_dir, current_version, *, allow_preview):
    """Run in a background worker. Publish a receipt only after a verified complete download."""
    try:
        cache, current = _cache(cache_dir), version_numbers(current_version)
        if type(allow_preview) is not bool:
            return None
        cache.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(cache / "pending.sqlite3", timeout=0.15)) as db, db:
            # One writer checks/downloads at once, while startup can read the previous committed receipt.
            db.execute("BEGIN IMMEDIATE")
            item = _latest(cache, current, allow_preview)
            db.execute("CREATE TABLE IF NOT EXISTS pending (id INTEGER PRIMARY KEY CHECK(id=1), version TEXT, digest TEXT, size INTEGER)")
            old = _cached_item(cache, db.execute("SELECT version, digest, size FROM pending WHERE id=1").fetchone())
            if item is None:
                db.execute("DELETE FROM pending WHERE id=1")
            else:
                if not _matches(item):
                    _download(item)
                db.execute("INSERT OR REPLACE INTO pending VALUES (1, ?, ?, ?)", (item.version, item.sha256, item.size))
            db.commit()
            if old and old != item:
                # Keep the previous bytes until the new receipt is durable. A second writer
                # could have chosen the previous package again between these transactions.
                try:
                    db.execute("BEGIN IMMEDIATE")
                    now = db.execute("SELECT version, digest FROM pending WHERE id=1").fetchone()
                    if now != (old.version, old.sha256):
                        old.path.unlink()
                        old.path.parent.rmdir()
                except (OSError, sqlite3.Error):
                    pass  # A concurrent check or running installer can still hold the old package.
            return item
    except FAILURES:
        return None


def verified_staged_update(cache_dir, current_version, *, allow_preview):
    """Obtain fresh official evidence, then verify the cached bytes before handing off to the launcher."""
    try:
        cache, current = _cache(cache_dir), version_numbers(current_version)
        item = _pending(cache, current)
        if item is None or type(allow_preview) is not bool:
            return None
        checked = Event()
        trusted = []

        def verify_release():
            try:
                release = _json(RELEASES + "/tags/v" + item.version, STARTUP_WAIT)
                if _eligible(release, allow_preview) == version_numbers(item.version) and _asset(cache, release) == item:
                    trusted.append(item)
            except FAILURES:
                pass
            finally:
                checked.set()

        try:
            Thread(target=verify_release, daemon=True).start()
        except RuntimeError:
            return None
        if checked.wait(STARTUP_WAIT) and trusted and _matches(item):
            return item
    except FAILURES:
        pass
    return None
