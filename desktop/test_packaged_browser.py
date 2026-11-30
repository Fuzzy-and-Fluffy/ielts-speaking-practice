"""Verify a Windows MSI's extracted shortcut target with a disposable user profile."""
import argparse
from contextlib import ExitStack, closing
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
from threading import Thread
import time
from urllib.request import urlopen


class OtherApp(BaseHTTPRequestHandler):
    def do_HEAD(self):
        self.send_response(200)
        self.end_headers()

    def log_message(self, *_args):
        pass


def opened(log, count, process):
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        if log.is_file():
            lines = log.read_text(encoding="ascii").splitlines()
            if len(lines) >= count:
                return lines[count - 1]
        if process.poll() not in (None, 0):
            raise AssertionError(f"Shortcut process exited with {process.returncode}")
        time.sleep(0.05)
    raise AssertionError("The shortcut did not open a browser address")


def verify(payload):
    runtime = payload / "runtime/python.exe"
    launcher = payload / "open_workbench.py"
    assert runtime.is_file() and launcher.is_file()
    assert not any("webview2" in p.name.lower() for p in payload.rglob("*"))
    assert not (payload / "studio-bank.js").exists()
    with TemporaryDirectory() as tmp, ExitStack() as stack:
        home = Path(tmp)
        log = home / "opened.txt"
        browser = home / "browser.py"
        browser.write_text(
            "import pathlib, sys\n"
            f"with pathlib.Path({str(log)!r}).open('a', encoding='ascii') as output:\n"
            "    print(sys.argv[1], file=output)\n",
            encoding="utf-8",
        )
        env = dict(os.environ, HOME=tmp, USERPROFILE=tmp, LOCALAPPDATA=str(home / "Local"),
                   APPDATA=str(home / "Roaming"), PATH=tmp,
                   BROWSER=f'"{runtime.as_posix()}" -B "{browser.as_posix()}" "%s"')
        for key in ("OPENAI_API_KEY", "SPEAKING_WORKBENCH_BANK_DIR", "SPEAKING_WORKBENCH_RECORDINGS_DIR"):
            env.pop(key, None)
        selected = subprocess.check_output(
            [runtime, "-X", "utf8", "-c", "import webbrowser; print(webbrowser.get().name)"],
            env=env, encoding="utf-8",
        ).strip()
        assert Path(selected) == runtime, "The shortcut test must use its disposable browser receiver"
        unrelated = stack.enter_context(ThreadingHTTPServer(("127.0.0.1", 0), OtherApp))
        Thread(target=unrelated.serve_forever, daemon=True).start()
        stack.callback(unrelated.shutdown)
        data = Path(env["LOCALAPPDATA"]) / "IELTS Speaking Workbench"
        data.mkdir(parents=True)
        with closing(sqlite3.connect(data / "browser-launcher.sqlite3")) as db, db:
            db.execute("CREATE TABLE browser (id INTEGER PRIMARY KEY, port INTEGER NOT NULL)")
            db.execute("INSERT INTO browser VALUES (1, ?)", (unrelated.server_port,))
        command = [runtime, "-B", "-X", "utf8", launcher]

        def start():
            process = subprocess.Popen(command, cwd=payload, env=env, stdin=subprocess.DEVNULL,
                                       stdout=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
            def stop():
                if process.poll() is None:
                    process.terminate()
                process.wait(timeout=10)
            stack.callback(stop)
            return process

        first = start()
        site = opened(log, 1, first)
        assert site.startswith("http://localhost:") and site != f"http://localhost:{unrelated.server_port}/"
        expected = hashlib.sha256((payload / "IELTS Speaking.html").read_bytes()).digest()
        with urlopen(site, timeout=4) as response:
            assert hashlib.sha256(response.read()).digest() == expected
        again = start()
        assert again.wait(timeout=10) == 0 and opened(log, 2, again) == site
        assert first.poll() is None
        first.terminate()
        first.wait(timeout=10)
        restarted = start()
        assert opened(log, 3, restarted) == site
        with urlopen(site, timeout=4) as response:
            assert hashlib.sha256(response.read()).digest() == expected
    print("PASS: bundled interpreter, exact page, port collision, repeat launch, process close and same-origin restart.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("payload", type=Path, help="The installed application directory from an administrative MSI extraction")
    verify(parser.parse_args().payload.resolve())
