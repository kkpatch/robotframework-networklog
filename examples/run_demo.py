"""Starts the mock site, runs the example and opens log.html"""
import os
import subprocess
import sys
import threading
import webbrowser
from http.server import ThreadingHTTPServer
from pathlib import Path

from demo_server import Handler

HERE = Path(__file__).resolve().parent
WINDOWS = sys.platform == "win32"
# Installed in this folder because the default folder of Microsoft Store Python has paths too long for Windows
PYTHON = HERE / ".venv" / ("Scripts/python.exe" if WINDOWS else "bin/python")
WHEEL = max((HERE.parent / "dist").glob("*.whl"), key=lambda f: f.stat().st_mtime)
LIBRARIES = ["robotframework-browser-batteries", str(WHEEL)]


def install():
    """Downloads the libraries on the first run only, separate from the system Python"""
    check = "import sys, NetworkLog, Browser, BrowserBatteries as b; sys.exit(not b.__file__.startswith(sys.prefix))"
    if PYTHON.exists() and subprocess.run([PYTHON, "-c", check], capture_output=True).returncode == 0:
        # the packaged version may have been rebuilt since the last run
        subprocess.run([PYTHON, "-m", "pip", "install", "-q", "--disable-pip-version-check", "--no-deps", "--force-reinstall", str(WHEEL)], check=True)
        return
    if not PYTHON.exists():
        subprocess.run([sys.executable, "-m", "venv", ".venv"], check=True)
    subprocess.run([PYTHON, "-m", "pip", "install", "--disable-pip-version-check", *LIBRARIES], check=True)


os.chdir(HERE)
install()
server = ThreadingHTTPServer(("127.0.0.1", 8099), Handler)
threading.Thread(target=server.serve_forever, daemon=True).start()
# Windows already has Edge, so there is no need to download Chromium
browser = ["-v", "CHANNEL:msedge"] if WINDOWS else []
subprocess.run([PYTHON, "-m", "robot", *browser, "-d", "results", "transfer.robot"])
server.shutdown()
log = Path("results", "log.html").resolve()
if log.exists():
    webbrowser.open(log.as_uri())
