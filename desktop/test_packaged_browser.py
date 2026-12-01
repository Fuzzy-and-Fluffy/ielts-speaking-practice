"""Exercise the extracted public native window and its WebView accessibility tree."""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile


def verify(payload):
    native = payload / "IELTS-Speaking-Practice.exe"
    for name in (native.name, "runtime/python.exe", "assessment_source.py", "open_workbench.py",
                 "Microsoft.Web.WebView2.Core.dll", "Microsoft.Web.WebView2.WinForms.dll",
                 "WebView2Loader.dll", "licenses/WebView2-SDK-LICENSE.txt", "licenses/WebView2-SDK-NOTICE.txt",
                 "licenses/WebView2-Linking-Permission.md"):
        assert (payload / name).is_file(), name
    assert not (payload / "studio-bank.js").exists()
    assert not (payload / "legacy-exam-catalog-2026-09.json").exists()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        home = Path(tmp)
        env = {k: v for k, v in os.environ.items() if not k.startswith(("SPEAKING_WORKBENCH_", "IELTS_", "WEBVIEW2_"))}
        env.pop("OPENAI_API_KEY", None)
        env.update(HOME=tmp, USERPROFILE=tmp, LOCALAPPDATA=str(home / "Local"), APPDATA=str(home / "Roaming"))
        framework = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319"
        inspector = home / "verify-window.exe"
        subprocess.run([framework / "csc.exe", "/nologo", "/out:" + str(inspector),
                        *["/r:" + str(framework / "WPF" / (library + ".dll"))
                          for library in ("UIAutomationClient", "UIAutomationTypes", "WindowsBase")],
                        Path(__file__).with_name("verify_window.cs")], check=True)
        with subprocess.Popen([native], cwd=payload, env=env) as window:
            try:
                subprocess.run([inspector, str(window.pid)], env=env, check=True, timeout=120)
                repeated = subprocess.run([native], cwd=payload, env=env, check=True, timeout=12)
                assert repeated.returncode == 0 and window.poll() is None
                assert (home / "Local/IELTS Speaking Workbench/DesktopBrowser").is_dir()
            finally:
                if window.poll() is None:
                    window.terminate()
                window.wait(timeout=12)
    print("PASS: packaged native window, question library, microphone and recording-folder settings, repeat launch.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("payload", type=Path, help="The installed application directory from an administrative MSI extraction")
    verify(parser.parse_args().payload.resolve())
