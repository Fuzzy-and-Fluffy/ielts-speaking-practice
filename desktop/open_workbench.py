"""Start the public native app, arbitrate signed-off MSI handoffs and serve its local UI."""
from contextlib import closing
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
from threading import Thread

import apply_update
import update_feed
from app_version import VERSION, PREVIEW
import recording_locations
import serve_examiner


def installed():
    try:
        return (Path(__file__).resolve().parent == apply_update.install_root()
                and recording_locations.profile() == apply_update.cache_dir().parent)
    except OSError:
        return False


def previous_browser_closed(profile):
    # Never replace an installation underneath a legacy browser practice session.
    database = profile / "browser-launcher.sqlite3"
    if not database.exists():
        return True
    try:
        with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as db:
            row = db.execute("SELECT port FROM browser WHERE id=1").fetchone()
        if not row:
            return True
        if type(row[0]) is not int or not 1024 <= row[0] <= 65535:
            return False
        # An unrelated service may own the old port; leave the update to a later launch.
        with socket.socket() as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            probe.bind(("127.0.0.1", row[0]))
        return True
    except (OSError, sqlite3.Error):
        return False


def preflight(window_pid):
    if not installed():
        return 0
    profile = recording_locations.profile()
    with apply_update.startup_gate(profile) as gate:
        if gate is None:
            return 20
        cache = apply_update.cache_dir()
        try:
            apply_update.clear_old_helpers(cache)
            if update_feed.has_staged_update(cache, VERSION) and previous_browser_closed(profile):
                proof = update_feed.verified_staged_update(cache, VERSION, allow_preview=PREVIEW)
                if proof and apply_update.begin_handoff(proof, VERSION, gate, window_pid=window_pid):
                    return 20
                if proof and apply_update.last_attempt(cache).get("status") == "terms":
                    return 21
        except (OSError, ValueError, RuntimeError):
            # A failed update check must leave offline practice available.
            pass
    return 0


def run(args):
    if not args:
        # The 0.1.4 update helper and existing shortcuts reopen this exact entry point.
        native = Path(__file__).resolve().with_name("IELTS-Speaking-Practice.exe")
        subprocess.Popen([native], cwd=native.parent)
        return 0
    if len(args) == 2 and args[0] == "--native-preflight":
        if int(args[1]) != os.getppid():
            raise ValueError("Invalid desktop update parent")
        return preflight(os.getppid())
    if args == ["--native-service"]:
        if not os.environ.get("IELTS_DESKTOP_TOKEN"):
            raise ValueError("Open IELTS Speaking Practice from the app shortcut")
        if installed():
            Thread(target=update_feed.stage_update, args=(apply_update.cache_dir(), VERSION),
                   kwargs={"allow_preview": PREVIEW}, daemon=True).start()
        with serve_examiner.LocalServer(("127.0.0.1", 0), serve_examiner.ExaminerHandler) as server:
            serve_examiner.show_url(server.server_port, False)
            server.serve_forever()
        return 0
    raise ValueError("Unsupported desktop launch arguments")


if __name__ == "__main__":
    try:
        sys.exit(run(sys.argv[1:]))
    except (OSError, ValueError, sqlite3.Error) as error:
        print("Could not open IELTS Speaking Practice. Reopen or repair the app.", error, file=sys.stderr)
        sys.exit(1)
