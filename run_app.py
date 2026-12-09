"""Start everything with one command: python run_app.py

Loads the data on first run, starts the API (unless it is already running), then opens the
Streamlit chart page. Press Ctrl+C to stop what this script started.
"""
import os
import sqlite3
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DB_PATH = ROOT / "data" / "datasets.db"
API_PORT = 8000
API_URL = f"http://127.0.0.1:{API_PORT}"
APP_PORT = 8501
APP_URL = f"http://localhost:{APP_PORT}"


def data_is_loaded():
    """True if the joined table already exists in the database."""
    if not DB_PATH.is_file():
        return False
    with sqlite3.connect(DB_PATH) as connection:
        row = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'all_drugs_joined'"
        ).fetchone()
    return row is not None


def is_up(url):
    try:
        with urllib.request.urlopen(url, timeout=2):
            return True
    except OSError:
        return False


def api_is_running():
    return is_up(f"{API_URL}/health")


def app_is_running():
    return is_up(f"{APP_URL}/_stcore/health")


def main():
    if not data_is_loaded():
        print("Loading the Medicare data (first run only, about a minute)...")
        subprocess.run([sys.executable, "-m", "src.load_fixtures"], cwd=ROOT, check=True)

    started = []
    try:
        if api_is_running():
            print("The API is already running; using it.")
        else:
            print("Starting the API...")
            api = subprocess.Popen(
                [sys.executable, "-m", "uvicorn", "main:app", "--port", str(API_PORT)],
                cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            started.append(api)
            for _ in range(60):
                if api_is_running():
                    break
                if api.poll() is not None:
                    break
                time.sleep(0.5)
            if not api_is_running():
                print("The API did not start. To see why, run: python -m uvicorn main:app")
                return 1

        if app_is_running():
            print(f"The charts are already running at {APP_URL}; opening them.")
            webbrowser.open(APP_URL)
            return 0

        print(f"Opening the charts at {APP_URL} (press Ctrl+C here to stop)")
        streamlit = subprocess.Popen(
            [sys.executable, "-m", "streamlit", "run", "app.py",
             "--server.headless", "true", "--server.port", str(APP_PORT),
             "--server.maxUploadSize", "50",  # MB; matches the API limit (MAX_UPLOAD_BYTES)
             "--browser.gatherUsageStats", "false"],
            cwd=ROOT, env={**os.environ, "API_URL": API_URL},  # the page reads API_URL
        )
        started.append(streamlit)
        time.sleep(3)
        webbrowser.open(APP_URL)
        while streamlit.poll() is None:  # a sleep loop, unlike wait(), lets Ctrl+C through on Windows
            time.sleep(0.5)
        print("The chart page stopped unexpectedly; see the messages above.")
        return 1
    except KeyboardInterrupt:
        print("\nStopping...")
    finally:
        for process in started:
            if process.poll() is None:
                process.terminate()
        for process in started:
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
    return 0


if __name__ == "__main__":
    sys.exit(main())
