"""Start the installed practice server in the user's browser on Windows."""
from contextlib import closing
import ctypes
import os
import sqlite3
import sys
from threading import Thread

import recording_locations
import serve_examiner


def select_server():
    directory = recording_locations.profile()
    directory.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(directory / "browser-launcher.sqlite3")) as preferences, preferences:
        # Serialize simultaneous shortcut clicks and keep the same browser origin on restart.
        preferences.execute("BEGIN IMMEDIATE")
        preferences.execute("CREATE TABLE IF NOT EXISTS browser (id INTEGER PRIMARY KEY CHECK(id=1), port INTEGER NOT NULL)")
        row = preferences.execute("SELECT port FROM browser WHERE id=1").fetchone()
        port = row[0] if row and isinstance(row[0], int) and 1024 <= row[0] <= 65535 else 8767
        try:
            server = serve_examiner.LocalServer(("127.0.0.1", port), serve_examiner.ExaminerHandler)
        except OSError:
            if serve_examiner.same_instance(port):
                return None, port
            server = serve_examiner.LocalServer(("127.0.0.1", 0), serve_examiner.ExaminerHandler)
        try:
            port = server.server_port
            preferences.execute("INSERT OR REPLACE INTO browser(id, port) VALUES (1, ?)", (port,))
            preferences.commit()
        except sqlite3.Error:
            server.server_close()
            raise
        return server, port


def run():
    ctypes.windll.kernel32.SetConsoleTitleW("IELTS Speaking Practice")
    # Ordinary browsers use the service's same-origin mode.
    os.environ.pop("IELTS_DESKTOP_TOKEN", None)
    server, port = select_server()
    if server is None:
        serve_examiner.show_url(port, True)
        return
    with server:
        print("Keep this window open during practice. Finish saving your recording before closing it.")
        print("练习时请保留此窗口。结束录音并保存后，可关闭此窗口退出。", flush=True)
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            serve_examiner.show_url(port, True)
            while worker.is_alive():
                worker.join(0.5)
        except KeyboardInterrupt:
            pass
        finally:
            server.shutdown()
            worker.join()


if __name__ == "__main__":
    try:
        run()
    except (OSError, sqlite3.Error) as error:
        print("Could not start IELTS Speaking Practice. Check that your user data folder is writable, then reopen the app.", file=sys.stderr)
        print("启动失败。请检查用户数据文件夹能否写入后重试。", error, file=sys.stderr)
        try:
            input("Press Enter to close. 按回车键关闭。")
        except (EOFError, KeyboardInterrupt):
            pass
        sys.exit(1)
