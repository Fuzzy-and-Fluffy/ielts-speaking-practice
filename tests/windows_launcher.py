"""Exercise cmd.exe's real parsing without starting another server or browser."""
import os
import subprocess
import tempfile
from pathlib import Path

launcher = Path(__file__).resolve().parents[1] / "启动口语模考.cmd"
with tempfile.TemporaryDirectory() as tmp:
    folder = Path(tmp)
    # Shadow only the python command for this child shell.
    (folder / "python.cmd").write_bytes(b"@echo off\r\necho PYTHON_ARGS=%*\r\n")
    env = {**os.environ, "PATH": tmp + os.pathsep + os.environ["PATH"]}
    run = subprocess.run(
        [os.environ["COMSPEC"], "/d", "/c", "call", str(launcher)],
        cwd=folder, env=env, capture_output=True, timeout=10,
    )
    output = run.stdout.decode("utf-8", errors="replace")
    assert run.returncode == 0 and not run.stderr, (output, run.stderr)
    assert "请保留此窗口" in output and "serve_examiner.py" in output and "--open" in output, output
    print("PASS: cmd.exe displayed the complete instruction and dispatched the server launcher.")
