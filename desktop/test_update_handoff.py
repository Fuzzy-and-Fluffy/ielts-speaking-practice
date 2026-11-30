"""Exercise trusted MSI handoff decisions without installing software or using a real profile."""
from contextlib import ExitStack
import hashlib
from pathlib import Path
import subprocess
import tempfile
from unittest.mock import patch

import apply_update as updater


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
    print("PASS: exclusive handoff, crash recovery, digest and terms refusal, locked MSI bytes, fixed per-user update command and retry receipt.")


if __name__ == "__main__":
    run()
