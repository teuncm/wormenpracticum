import sys
from pathlib import Path

# PyInstaller extracts bundled resources to _MEIPASS when the app is packaged.
PROJECT_ROOT_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))


def resource_path(relative_path):
    """Resolve a resource path in the source tree or the packaged app."""
    return str(PROJECT_ROOT_DIR / relative_path)
