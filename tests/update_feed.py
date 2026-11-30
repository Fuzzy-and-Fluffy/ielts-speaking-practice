"""Exercise the release client with an isolated cache and controlled GitHub responses."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
import hashlib
import io
import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch
from urllib.request import Request

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "desktop"))
import update_feed as feed


PAYLOAD = b"local release fixture\n" * 100
HASH = hashlib.sha256(PAYLOAD).hexdigest()


def release(version="0.1.2", *, preview=True):
    name = feed.filename(version)
    return {"name":"IELTS Speaking Practice for Windows", "tag_name":"v" + version, "draft":False, "prerelease":preview,
            "assets":[{"name":name, "state":"uploaded", "size":len(PAYLOAD), "digest":"sha256:" + HASH,
                       "browser_download_url":feed.DOWNLOADS + "v" + version + "/" + name}]}


class Response(io.BytesIO):
    def __init__(self, url, data, *, size=None, status=200):
        super().__init__(data)
        self.url, self.status = url, status
        self.headers = {} if size is None else {"Content-Length":str(size)}

    def geturl(self):
        return self.url


class FeedTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.cache = Path(temp.name)
        self.release = release()
        self.rows = [self.release]
        self.asset = PAYLOAD
        self.calls = []
        def serve(url, timeout):
            self.calls.append(url)
            if url == f"{feed.RELEASES}?per_page={feed.PAGE_SIZE}&page=1":
                return Response(url, json.dumps(self.rows).encode())
            if url.startswith(feed.RELEASES + "/tags/"):
                return Response(url, json.dumps(self.release).encode())
            if url.startswith(feed.DOWNLOADS):
                return Response("https://release-assets.githubusercontent.com/fixture", self.asset)
            raise AssertionError("Unexpected request")
        self.open = patch.object(feed, "_open", side_effect=serve).start()
        self.addCleanup(patch.stopall)

    def stage(self, current="0.1.1", preview=True):
        return feed.stage_update(self.cache, current, allow_preview=preview)

    def verify(self, current="0.1.1", preview=True):
        return feed.verified_staged_update(self.cache, current, allow_preview=preview)

    def test_preview_stable_and_version_order(self):
        self.rows = [release("0.1.9"), release("0.1.10"), release("0.1.8", preview=False),
                     {**release("0.1.17"), "name":"Nightly build"}, {**release("0.1.18"), "draft":True}]
        self.assertEqual(self.stage().version, "0.1.10")
        self.assertEqual(self.stage(preview=False).version, "0.1.8")
        self.assertIsNone(self.stage("0.1.10"))
        for bad in ("1.0", "01.2.3", "1.00.3", "1.2.3.4", "256.0.0", "0.256.1", "0.0.65536", "0.1.2-rc1"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                feed.version_numbers(bad)
        self.assertEqual(feed.version_numbers("255.255.65535"), (255, 255, 65535))

    def test_stage_then_reverify_and_no_network_fast_paths(self):
        self.assertIsNone(self.verify())
        self.assertFalse(self.calls)
        receipt = self.stage()
        self.assertEqual(receipt.path.read_bytes(), PAYLOAD)
        self.assertEqual((receipt.version, receipt.sha256, receipt.size), ("0.1.2", HASH, len(PAYLOAD)))
        self.assertTrue(feed.has_staged_update(self.cache, "0.1.1"))
        self.calls.clear()
        self.assertEqual(self.verify(), receipt)
        self.assertEqual(self.calls, [feed.RELEASES + "/tags/v0.1.2"])
        self.assertIsNone(self.verify(preview=False))
        self.calls.clear()
        self.assertIsNone(self.verify("0.1.2"))
        self.assertFalse(self.calls)
        self.assertEqual(self.stage(), receipt)
        self.assertFalse(any(url.startswith(feed.DOWNLOADS) for url in self.calls))

    def test_reject_bad_assets_and_unusable_latest_release(self):
        good = self.release["assets"][0]
        for fields in ({"digest":None}, {"digest":"md5:" + HASH}, {"digest":"sha256:" + HASH[:-1]},
                       {"name":"other.msi"}, {"size":True}, {"size":feed.MAX_PACKAGE + 1}, {"state":"new"},
                       {"browser_download_url":"https://example.org/release.msi"}):
            self.rows = [release("0.1.1", preview=False), {**self.release, "assets":[{**good, **fields}]}]
            with self.subTest(fields=fields):
                self.assertIsNone(self.stage("0.1.0"))
        self.rows = [{**self.release, "assets":[good, deepcopy(good)]}]
        self.assertIsNone(self.stage())
        self.assertFalse(any(url.startswith(feed.DOWNLOADS) for url in self.calls))

    def test_host_checks_and_metadata_bounds(self):
        redirect = feed.OfficialRedirects()
        asset = Request(self.release["assets"][0]["browser_download_url"])
        official = "https://release-assets.githubusercontent.com/fixture"
        self.assertEqual(redirect.redirect_request(asset, None, 302, "", {}, official).full_url, official)
        for value in ("http://release-assets.githubusercontent.com/fixture", "https://example.org/fixture",
                      "https://release-assets.githubusercontent.com.example.org/fixture", official + "#unneeded"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                redirect.redirect_request(asset, None, 302, "", {}, value)
        with self.assertRaises(ValueError):
            redirect.redirect_request(Request(feed.RELEASES), None, 302, "", {}, official)
        with patch.object(feed, "_open", return_value=Response(feed.RELEASES, b" " * (feed.MAX_METADATA + 1))):
            with self.assertRaises(ValueError):
                feed._json(feed.RELEASES, 1)

    def test_bad_bytes_offline_and_tampered_local_receipt(self):
        for data in (PAYLOAD[:-1], PAYLOAD + b"!", b"!" * len(PAYLOAD)):
            self.asset = data
            self.assertIsNone(self.stage())
            self.assertFalse(feed.has_staged_update(self.cache, "0.1.1"))
            self.assertFalse(list(self.cache.rglob("*.partial")))
        self.asset = PAYLOAD
        receipt = self.stage()
        receipt.path.write_bytes(b"?" * len(PAYLOAD))
        self.assertIsNone(self.verify())
        self.assertEqual(self.stage().path.read_bytes(), PAYLOAD)
        self.release["assets"][0]["digest"] = "sha256:" + "0" * 64
        self.assertIsNone(self.verify())
        self.release = release()
        with patch.object(feed, "_open", side_effect=OSError("fixture offline")):
            self.assertIsNone(self.verify())
            self.assertIsNone(self.stage())
        self.assertEqual(self.verify(), receipt)
        with closing(sqlite3.connect(self.cache / "pending.sqlite3")) as db, db:
            db.execute("UPDATE pending SET digest='unsupported cache entry'")
        self.assertFalse(feed.has_staged_update(self.cache, "0.1.1"))
        self.assertIsNone(self.verify())

    def test_concurrent_stage_keeps_one_complete_copy(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: self.stage(), range(4)))
        self.assertTrue(any(results))
        self.assertEqual(self.calls.count(self.release["assets"][0]["browser_download_url"]), 1)
        self.assertEqual(len(list(self.cache.rglob("*.msi"))), 1)
        self.assertEqual(self.verify().path.read_bytes(), PAYLOAD)

    def test_completed_update_retires_its_previous_package(self):
        first = self.stage()
        self.assertTrue(first.path.exists())
        self.assertIsNone(self.stage(first.version))
        self.assertFalse(first.path.exists())
        self.assertFalse(feed.has_staged_update(self.cache, "0.1.1"))

    def test_startup_fails_open_for_practice_on_slow_official_service(self):
        self.assertIsNotNone(self.stage())
        waiting = Event()
        def slow(url, timeout):
            waiting.wait(3)
            return Response(url, json.dumps(self.release).encode())
        try:
            with patch.object(feed, "_open", side_effect=slow), patch.object(feed, "STARTUP_WAIT", 0.03):
                self.assertIsNone(self.verify())
        finally:
            waiting.set()


if __name__ == "__main__":
    unittest.main()
