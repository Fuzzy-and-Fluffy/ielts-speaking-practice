"""Exercise trusted MSI handoff decisions without installing software or using a real profile."""
from contextlib import closing, ExitStack
import hashlib
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import tempfile
from unittest.mock import call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import apply_update as updater
import open_workbench as launcher


def run():
    current, target = "0.1.3", "0.1.4"
    payload = b"local Windows installer fixture"
    sha = hashlib.sha256(payload).hexdigest()
    with tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
        stack.enter_context(patch.object(updater, "local_data", return_value=Path(tmp)))
        asset = updater.asset_path(target, sha)
        asset.parent.mkdir(parents=True)
        asset.write_bytes(payload)
        registered = stack.enter_context(patch.object(updater, "registered_package", return_value=Path(tmp) / "current.msi"))
        terms = stack.enter_context(patch.object(updater, "package_terms", return_value="accepted previous complete RTF"))
        def install(command, *, check):
            assert command == [updater.system_installer(), "/i", asset, "/qn", "/norestart", "MSIRESTARTMANAGERCONTROL=Disable"]
            assert not check
            try:
                with asset.open("rb+"):
                    raise AssertionError("Installer file could be written during installation")
            except PermissionError:
                pass
            return subprocess.CompletedProcess(command, 0)
        invoked = stack.enter_context(patch.object(subprocess, "run", side_effect=install))
        assert updater.install(current, target, sha, len(payload)) == "updated"
        assert invoked.call_count == 1 and registered.call_count == 2
        terms.side_effect = ["previous complete RTF", "changed complete RTF"]
        assert updater.install(current, target, sha, len(payload)) == "terms"
        assert invoked.call_count == 1
        asset.write_bytes(b"x" * len(payload))
        try:
            updater.install(current, target, sha, len(payload))
            raise AssertionError("Damaged package was accepted")
        except ValueError:
            pass
        assert invoked.call_count == 1
        updater.write_state(updater.cache_dir(), sha, "failed")
        assert updater.last_attempt(updater.cache_dir())["digest"] == sha
        # Crash/release semantics use the real Windows filesystem, not a stale lockfile marker.
        with updater.startup_gate(Path(tmp)) as first:
            assert first
            with updater.startup_gate(Path(tmp)) as blocked:
                assert blocked is None
        with updater.startup_gate(Path(tmp)) as recovered:
            assert recovered
        with socket.socket() as legacy:
            legacy.bind(("127.0.0.1", 0))
            legacy.listen()
            with closing(sqlite3.connect(Path(tmp) / "browser-launcher.sqlite3")) as db, db:
                db.execute("CREATE TABLE browser (id INTEGER PRIMARY KEY, port INTEGER NOT NULL)")
                db.execute("INSERT INTO browser VALUES (1, ?)", (legacy.getsockname()[1],))
            assert not launcher.previous_browser_closed(Path(tmp))
        assert launcher.previous_browser_closed(Path(tmp))
        with (patch.object(launcher, "installed", return_value=True),
              patch.object(launcher.recording_locations, "profile", return_value=Path(tmp)),
              patch.object(launcher.update_feed, "has_staged_update", return_value=True),
              patch.object(launcher.update_feed, "verified_staged_update", return_value=object()) as verify,
              patch.object(launcher.apply_update, "begin_handoff", return_value=True) as handoff):
            with updater.startup_gate(Path(tmp)):
                assert launcher.preflight(os.getpid()) == 20
                handoff.assert_not_called()
            assert launcher.preflight(os.getpid()) == 20
            assert handoff.call_args.kwargs["window_pid"] == os.getpid()
            verify.assert_called_once()
        with patch.object(launcher.subprocess, "Popen") as start:
            assert launcher.run([]) == 0
            assert start.call_args.args[0][0].name == "IELTS-Speaking-Practice.exe"
        root = updater.install_root()
        root.mkdir(parents=True)
        native = root / "IELTS-Speaking-Practice.exe"
        native.touch()
        with patch.object(updater, "kernel") as windows:
            windows.WaitForSingleObject.return_value = 258  # Timed out: do not install.
            def reopen(command, *, cwd):
                assert command == [native] and cwd == root
                assert call(13) in windows.CloseHandle.call_args_list, "New window would see the helper's lock"
            with patch.object(subprocess, "Popen", side_effect=reopen) as launch:
                updater.run_helper(11, 12, 13, current, target, sha, len(payload))
                launch.assert_called_once()
    print("PASS: exclusive handoff, crash recovery, digest and terms refusal, locked MSI bytes, fixed per-user update command and retry receipt.")


if __name__ == "__main__":
    run()
