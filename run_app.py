"""Launcher script for development and PyInstaller packaging."""

from pathlib import Path
import sys

SRC_DIR = Path(__file__).resolve().parent / "src"
if SRC_DIR.exists() and str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from gemini_helium_dive.app import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
