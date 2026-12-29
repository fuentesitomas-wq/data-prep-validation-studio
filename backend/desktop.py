"""Native Windows 11 Desktop Launcher for Data Prep & Validation Studio (pywebview + FastAPI)."""

from __future__ import annotations

import ctypes
from pathlib import Path
import sys
import threading
import time
import urllib.error
import urllib.request

BACKEND_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BACKEND_DIR.parent
DIST_INDEX = PROJECT_ROOT / "frontend" / "dist" / "index.html"

if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import uvicorn  # noqa: E402
import webview  # noqa: E402
from main import app  # noqa: E402

HOST = "127.0.0.1"
PORT = 8010
APP_URL = f"http://{HOST}:{PORT}"
HEALTH_URL = f"{APP_URL}/api/health"


def _notify_error(title: str, message: str) -> None:
    """Print error and also show a native Windows alert when launched via pythonw.exe."""
    print(f"[ERROR] {title}: {message}", file=sys.stderr)
    if sys.platform == "win32":
        try:
            ctypes.windll.user32.MessageBoxW(0, message, title, 0x10)
        except Exception:
            pass


def _wait_for_health(url: str, timeout_sec: float = 10.0) -> bool:
    """Poll /api/health until HTTP 200 or timeout."""
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=0.5) as resp:
                if resp.status == 200:
                    return True
        except (urllib.error.URLError, OSError, TimeoutError):
            pass
        time.sleep(0.15)
    return False


def main() -> int:
    if not DIST_INDEX.is_file():
        _notify_error(
            "Data Prep & Validation Studio — Frontend no compilado",
            (
                f"No se encontró el archivo compilado:\n{DIST_INDEX}\n\n"
                "Ejecuta primero 'npm run build' dentro de la carpeta 'frontend/' "
                "o utiliza 'launch_desktop.bat'."
            ),
        )
        return 1

    # Allow multiple native desktop windows in parallel by reusing an already-running local API
    owns_server = not _wait_for_health(HEALTH_URL, timeout_sec=0.35)
    server = None
    server_thread = None

    if owns_server:
        config = uvicorn.Config(
            app=app,
            host=HOST,
            port=PORT,
            log_level="warning",
            access_log=False,
        )
        server = uvicorn.Server(config=config)
        # Prevent uvicorn from attempting to install signal handlers outside the main thread
        server.install_signal_handlers = lambda: None  # type: ignore[method-assign]

        server_thread = threading.Thread(
            target=server.run,
            name="uvicorn-desktop-server",
            daemon=True,
        )
        server_thread.start()

        if not _wait_for_health(HEALTH_URL, timeout_sec=10.0):
            server.should_exit = True
            _notify_error(
                "Data Prep & Validation Studio — Error de inicio",
                (
                    f"El backend local no respondió en {HEALTH_URL} dentro de 10 segundos.\n"
                    f"Verifica que el puerto {PORT} no esté bloqueado o en uso."
                ),
            )
            return 1

    try:
        webview.settings["ALLOW_DOWNLOADS"] = True
        webview.create_window(
            title="Data Prep & Validation Studio",
            url=APP_URL,
            width=1440,
            height=900,
            min_size=(1100, 700),
        )
        webview.start()
    finally:
        if owns_server and server is not None:
            server.should_exit = True
            if server_thread is not None:
                server_thread.join(timeout=3.0)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())

