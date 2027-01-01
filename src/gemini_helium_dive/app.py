"""Application entry point for Gemini Helium Dive Windows desktop app."""

from __future__ import annotations

import ctypes
import sys
from pathlib import Path

from . import APP_NAME, __version__


def _set_windows_dpi_awareness() -> None:
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # Per-monitor DPI aware v2
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(f"GeminiHeliumDive.App.{__version__}")
    except Exception:
        pass


def _resolve_icon_path() -> Path | None:
    candidates: list[Path] = []
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        candidates.append(Path(sys._MEIPASS) / "assets" / "gemini_helium_dive.ico")
    here = Path(__file__).resolve()
    candidates.append(here.parent.parent.parent / "assets" / "gemini_helium_dive.ico")
    for p in candidates:
        if p.exists():
            return p
    return None


def _run_self_test() -> int:
    """Headless import & sanity check used after packaging the Windows executable."""
    import json

    from .config import AppSettings
    from .desktop_actions import denormalize_point
    from .key_store import KeyStore, pacific_date_key
    from .screen_capture import MonitorInfo
    from .thinking_router import choose_thinking_level_heuristic

    _ = AppSettings()
    _ = pacific_date_key()
    d = choose_thinking_level_heuristic("Debug complex Excel formula error")
    pt = denormalize_point(500, 500, MonitorInfo(1, 0, 0, 1920, 1080))
    # Verify keyring backend imports cleanly
    import keyring  # noqa: F401
    import mss  # noqa: F401
    import pyautogui  # noqa: F401
    import sounddevice  # noqa: F401
    from google import genai  # noqa: F401
    from PySide6.QtWidgets import QApplication  # noqa: F401

    print(
        json.dumps(
            {
                "app": APP_NAME,
                "version": __version__,
                "status": "ok",
                "router_sample": d.level,
                "midpoint": pt,
                "icon_found": _resolve_icon_path() is not None,
            }
        )
    )
    return 0


def main() -> int:
    if "--self-test" in sys.argv:
        return _run_self_test()

    _set_windows_dpi_awareness()

    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication

    from .ui.main_window import MainWindow
    from .ui.theme import DARK_QSS

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(__version__)
    app.setStyleSheet(DARK_QSS)

    icon_path = _resolve_icon_path()
    if icon_path:
        app.setWindowIcon(QIcon(str(icon_path)))

    win = MainWindow(icon_path=icon_path)
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
