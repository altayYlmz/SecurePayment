"""Launch a private, disposable browser profile for offline UI checks."""
import os
from pathlib import Path
import shutil
import subprocess


def browser_path():
    candidates = [os.environ.get('CHROME_PATH'),
                  'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
                  'C:/Program Files/Google/Chrome/Application/chrome.exe',
                  shutil.which('google-chrome'), shutil.which('chromium'), shutil.which('chromium-browser')]
    for path in candidates:
        if path and Path(path).is_file():
            return path
    raise RuntimeError('Set CHROME_PATH to Chrome, Chromium or Edge')


def render_page(root, browser):
    result = subprocess.run([
        browser, "--headless=new", "--disable-gpu", "--no-first-run",
        "--no-default-browser-check", "--disable-background-networking", "--disable-extensions",
        "--user-data-dir=" + str(root / "profile"), "--virtual-time-budget=2500",
        "--dump-dom", (root / "index.html").as_uri()
    ], input=b"", capture_output=True, timeout=30)
    if result.returncode != 0:
        raise RuntimeError(result.stderr[-1000:])
    return result.stdout
