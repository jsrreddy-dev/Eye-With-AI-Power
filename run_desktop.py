"""
Eye With AI Power - Desktop Orchestrator Launcher
Starts the FastAPI backend, serves the studio UI, and opens the application.
"""

import os
import sys
import time
import webbrowser
import subprocess
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent
BACKEND_DIR = ROOT_DIR / "backend"
FRONTEND_DIR = ROOT_DIR / "frontend"

def check_dependencies():
    print("[Eye With AI Power] Checking system dependencies...")
    try:
        import fastapi
        import uvicorn
        import websockets
        import mss
        import PIL
        print(" -> Python packages verified.")
    except ImportError as e:
        print(f" -> Missing Python package: {e}")
        print(" -> Installing requirements.txt...")
        subprocess.check_call([sys.executable, "-m", "pip", "install", "-r", str(ROOT_DIR / "requirements.txt")])

def start_backend():
    print("[Eye With AI Power] Launching FastAPI Orchestrator on http://127.0.0.1:8000 ...")
    import uvicorn
    # Add root to pythonpath
    sys.path.insert(0, str(ROOT_DIR))
    
    # Auto-open desktop interface in browser
    def open_browser():
        time.sleep(1.5)
        webbrowser.open("http://127.0.0.1:8000")
    
    import threading
    threading.Thread(target=open_browser, daemon=True).start()

    from backend.main import app
    uvicorn.run(app, host="127.0.0.1", port=8000, log_level="info")

if __name__ == "__main__":
    check_dependencies()
    start_backend()
