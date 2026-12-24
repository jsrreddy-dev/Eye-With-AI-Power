"""Eye With AI Power: start the backend and open the app in its own window.

    python run_desktop.py              # desktop window (falls back to the browser)
    python run_desktop.py --browser    # open in the default browser instead
    python run_desktop.py --port 8010  # use another port

Running it again while it is already open brings the running app to the front.
"""

import argparse
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FRONTEND = ROOT / "frontend"
FROZEN = getattr(sys, "frozen", False)  # running as the packaged .exe: everything is bundled and there is no console
TITLE = "Eye With AI Power"
REQUIRED = ("fastapi", "uvicorn", "httpx", "mss", "PIL", "psutil")


def log(msg: str) -> None:
    print(f"[Eye] {msg}", flush=True)


def ensure_packages() -> None:
    missing = []
    for name in REQUIRED:
        try:
            __import__(name)
        except ImportError:
            missing.append(name)
    if missing:
        log(f"Installing missing Python packages ({', '.join(missing)})...")
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-r", str(ROOT / "requirements.txt")])


def ensure_frontend() -> None:
    """The backend serves frontend/dist; build it once if it isn't there."""
    if (FRONTEND / "dist" / "index.html").exists():
        return
    npm = shutil.which("npm")
    if not npm:
        log("The UI isn't built and Node.js isn't installed. Install Node.js 18+ and run this again.")
        sys.exit(1)
    if not (FRONTEND / "node_modules").exists():
        log("Installing UI dependencies (first run only)...")
        subprocess.check_call([npm, "install"], cwd=FRONTEND)
    log("Building the UI (first run only)...")
    subprocess.check_call([npm, "run", "build"], cwd=FRONTEND)


def running_instance(port: int) -> bool:
    """True if Eye With AI Power is already answering on this port."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=2) as r:
            return "unity" in json.loads(r.read())
    except Exception:
        return False


def focus_existing_window() -> bool:
    """Bring the running app's window to the front. (A second window would die with the first one's backend.)"""
    if sys.platform != "win32":
        return False
    import ctypes
    user32 = ctypes.windll.user32
    user32.FindWindowW.restype = ctypes.c_void_p
    hwnd = user32.FindWindowW(None, TITLE)
    if not hwnd:
        return False
    if user32.IsIconic(ctypes.c_void_p(hwnd)):
        user32.ShowWindow(ctypes.c_void_p(hwnd), 9)  # SW_RESTORE
    user32.SetForegroundWindow(ctypes.c_void_p(hwnd))
    return True


def port_free(port: int) -> bool:
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", port)) != 0


def open_window(url: str, prefer_browser: bool, server=None) -> None:
    """Show the UI. Blocks until the window closes (desktop) or forever (browser + server)."""
    if not prefer_browser:
        try:
            import webview  # pywebview
            storage = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "EyeWithAIPower" / "webview"
            storage.mkdir(parents=True, exist_ok=True)
            webview.create_window(TITLE, url, width=1440, height=900, min_size=(900, 600),
                                  background_color="#25272B")
            # private_mode=False keeps localStorage (conversation history) between launches.
            webview.start(private_mode=False, storage_path=str(storage), icon=str(FRONTEND / "dist" / "logo.ico"))
            return
        except Exception as e:  # no WebView2 runtime, no pywebview, headless session...
            log(f"Desktop window unavailable ({e}); opening the browser instead.")
    webbrowser.open(url)
    if server is not None and FROZEN:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, f"Eye With AI Power is open in your browser at {url}\n\nPress OK to quit it.",
                                         "Eye With AI Power", 0x40)
    elif server is not None:
        log("Running. Close this window or press Ctrl+C to quit.")
        try:
            while server.started and not server.should_exit:
                time.sleep(0.5)
        except KeyboardInterrupt:
            pass


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--browser", action="store_true", help="open in the default browser instead of a window")
    parser.add_argument("--port", type=int, default=int(os.environ.get("EYE_PORT", 8000)))
    args = parser.parse_args()

    port = args.port
    while not port_free(port):
        if running_instance(port):
            if args.browser or not focus_existing_window():
                webbrowser.open(f"http://127.0.0.1:{port}")
            return
        port += 1
        if port > args.port + 20:
            log("No free port found near %d." % args.port)
            sys.exit(1)
    if FROZEN:
        from backend.config import DATA_DIR
        # After the check above, so a second launch doesn't wipe the running app's log.
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        # A windowed .exe has no stdout/stderr, and uvicorn's logging needs them.
        sys.stdout = sys.stderr = open(DATA_DIR / "eye.log", "w", encoding="utf-8", buffering=1)

    if port != args.port:
        log(f"Port {args.port} is busy; using {port}.")

    if not FROZEN:
        ensure_packages()
        ensure_frontend()
        sys.path.insert(0, str(ROOT))
    import uvicorn
    from backend.main import app  # imported after the build so it mounts frontend/dist

    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        if not thread.is_alive():
            log("The backend failed to start; see the error above.")
            sys.exit(1)
        time.sleep(0.1)

    url = f"http://127.0.0.1:{port}"
    log(f"Ready at {url}")
    open_window(url, args.browser, server)
    server.should_exit = True
    thread.join(timeout=5)


if __name__ == "__main__":
    main()
