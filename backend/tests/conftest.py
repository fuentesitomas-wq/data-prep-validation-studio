"""Pytest configuration ensuring backend/ is importable and sessions stay isolated."""

from __future__ import annotations

from pathlib import Path
import sys

import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


@pytest.fixture
def isolated_sessions(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Redirect backend session storage to a temporary directory and clear RAM caches."""
    import main as backend_main

    sess_dir = tmp_path / ".sessions"
    sess_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(backend_main, "SESSIONS_DIR", sess_dir)
    with backend_main._STORE_LOCK:
        backend_main.SESSIONS.clear()
        backend_main.SESSION_LOCKS.clear()
    yield sess_dir
    with backend_main._STORE_LOCK:
        backend_main.SESSIONS.clear()
        backend_main.SESSION_LOCKS.clear()

