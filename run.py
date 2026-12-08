from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import subprocess
import sys
import threading
import time
import webbrowser


ROOT = Path(__file__).parent
BACKEND_DIR = ROOT / "backend"
FRONTEND_DIR = ROOT / "frontend"


class QuietHandler(SimpleHTTPRequestHandler):
    """Serve the standalone frontend directory cleanly without stale browser cache."""

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
        super().end_headers()

    def log_message(self, format, *args) -> None:
        pass


def start_frontend_server() -> ThreadingHTTPServer:
    handler = partial(QuietHandler, directory=str(FRONTEND_DIR))
    server = ThreadingHTTPServer(("127.0.0.1", 3000), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server


if __name__ == "__main__":
    print("Starting SmartClaim AI Backend on http://127.0.0.1:8010 ...")
    backend_proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "server:app", "--host", "127.0.0.1", "--port", "8010", "--reload"],
        cwd=str(BACKEND_DIR),
    )

    frontend_server = start_frontend_server()
    print("Starting SmartClaim AI Frontend on http://127.0.0.1:3000 ...")

    time.sleep(1.5)
    webbrowser.open("http://127.0.0.1:3000")
    print("Press Ctrl+C to stop both servers.")

    try:
        backend_proc.wait()
    except KeyboardInterrupt:
        print("\nStopping servers...")
        backend_proc.terminate()
        frontend_server.shutdown()
        backend_proc.wait(timeout=5)
