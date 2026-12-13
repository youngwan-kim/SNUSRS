#!/usr/bin/env python3
"""
Opens the DAQ as a desktop window and starts the server if it is not running.

The server is a separate process: closing the window does not stop a run. Stop the server with
File → Stop DAQ server.

Uses pywebview if it is installed (requirements-desktop.txt), otherwise a window of Chrome or Edge
without browser controls, otherwise the default browser.
"""
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

HERE = Path(__file__).resolve().parent
URL = f"http://127.0.0.1:{os.environ.get('SNUSRS_PORT', '8080')}/"
LOG = Path("~/.local/state/snusrs/server.log").expanduser()
TITLE = "SNUSRS DAQ Control"
BROWSERS = ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge",
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"]


def server_answers() -> bool:
    """True if our server runs. Exits if another program uses the port."""
    try:
        with urllib.request.urlopen(URL, timeout=2) as r:
            if TITLE.encode() in r.read():
                return True
    except urllib.error.HTTPError:
        pass
    except OSError:
        return False
    sys.exit(f"Another program is using {URL}. Set SNUSRS_PORT to a free port.")


def start_server():
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with open(LOG, "ab") as log:
        process = subprocess.Popen([HERE / "start.sh"], stdin=subprocess.DEVNULL, stdout=log,
                                   stderr=log, start_new_session=True)
    for _ in range(60):
        if server_answers():
            return
        if process.poll() is not None:
            break
        time.sleep(0.5)
    sys.exit(f"The server did not start. See {LOG}")


def open_window():
    try:
        import webview
    except ImportError:
        webview = None
    if webview:
        webview.settings["ALLOW_DOWNLOADS"] = True      # for Save log
        webview.create_window(TITLE, URL, width=1400, height=900, text_select=True)
        webview.start()
        return
    browser = next((b for b in map(shutil.which, BROWSERS) if b), None)
    if browser:
        subprocess.Popen([browser, f"--app={URL}", "--window-size=1400,900"], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    else:
        webbrowser.open(URL)


if __name__ == "__main__":
    if not server_answers():
        start_server()
    open_window()
