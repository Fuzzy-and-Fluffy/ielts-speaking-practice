"""Start the installed practice server in the user's browser on Windows."""
from contextlib import closing
import ctypes
import os
import sqlite3
from pathlib import Path
import sys
from threading import Thread

import apply_update
import update_feed
from app_version import VERSION, PREVIEW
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
        cold = True
        try:
            server = serve_examiner.LocalServer(("127.0.0.1", port), serve_examiner.ExaminerHandler)
        except OSError:
            cold = False  # An occupied port cannot establish that every previous session has stopped.
            if serve_examiner.same_instance(port):
                return None, port, cold
            server = serve_examiner.LocalServer(("127.0.0.1", 0), serve_examiner.ExaminerHandler)
        try:
            port = server.server_port
            preferences.execute("INSERT OR REPLACE INTO browser(id, port) VALUES (1, ?)", (port,))
            preferences.commit()
        except sqlite3.Error:
            server.server_close()
            raise
        return server, port, cold


def run():
    ctypes.windll.kernel32.SetConsoleTitleW("IELTS Speaking Practice")
    # Ordinary browsers use the service's same-origin mode.
    os.environ.pop("IELTS_DESKTOP_TOKEN", None)
    try:
        installed = Path(__file__).resolve().parent == apply_update.install_root()
    except OSError:
        # A portable or temporary Windows profile can host practice without a registered update target.
        installed = False
    profile = recording_locations.profile()
    with apply_update.startup_gate(profile) as gate:
        if gate is None:
            print("Opening or updating the app. It will open automatically. 正在打开或更新，完成后会自动打开。", flush=True)
            return
        server, port, cold = select_server()
        if server is None:
            serve_examiner.show_url(port, True)
            return
        try:
            if installed and cold:
                cache = apply_update.cache_dir()
                try:
                    apply_update.clear_old_helpers(cache)
                    if update_feed.has_staged_update(cache, VERSION):
                        proof = update_feed.verified_staged_update(cache, VERSION, allow_preview=PREVIEW)
                        if proof and apply_update.begin_handoff(proof, VERSION, gate):
                            print("Installing the verified update. Practice will reopen automatically. "
                                  "正在安装已验证的更新，完成后会自动重新打开。", flush=True)
                            server.server_close()
                            return
                    status = apply_update.last_attempt(cache).get("status")
                    if status == "terms":
                        print("The new installer has updated terms. Open the official release to review them. "
                              "新版安装条款已变更。请从官网下载安装包，阅读并确认新条款。", flush=True)
                    elif status in ("pending", "failed"):
                        print("The last update did not finish. You can practise now; this version will retry later. "
                              "上次更新未完成，可以继续练习，稍后将自动重试。", flush=True)
                except (OSError, ValueError, RuntimeError):
                    print("Update unavailable. Opening practice. 更新暂不可用，正在打开练习。", flush=True)
            worker = Thread(target=server.serve_forever, daemon=True)
            worker.start()
        except BaseException:
            server.server_close()
            raise
    with server:
        print("Keep this window open during practice. Finish saving your recording before closing it.")
        print("练习时请保留此窗口。结束录音并保存后，可关闭此窗口退出。", flush=True)
        try:
            serve_examiner.show_url(port, True)
            if installed:
                def check():
                    if update_feed.stage_update(apply_update.cache_dir(), VERSION, allow_preview=PREVIEW):
                        print("An update is ready for your next launch. 新版已准备好，下次重新打开时会更新。", flush=True)
                Thread(target=check, daemon=True).start()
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
