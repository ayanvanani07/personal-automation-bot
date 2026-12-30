"""Cross-platform path resolution helpers for Windows, POSIX, and frozen bundles."""

import sys
from pathlib import Path

from app.core.constants import STORAGE_SUBDIRS


def is_frozen() -> bool:
    """Return True when running inside a packaged PyInstaller binary."""
    return bool(getattr(sys, "frozen", False))


def get_bundle_root() -> Path:
    """Return read-only asset bundle directory (sys._MEIPASS when frozen, backend root in dev)."""
    if is_frozen():
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            return Path(meipass).resolve()
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


def get_backend_root() -> Path:
    """Return backend root directory in dev, or executable directory when packaged."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


def get_resource_path(relative_path: str) -> Path:
    """Resolve a bundled read-only file or directory across dev and packaged builds."""
    candidate = get_bundle_root() / relative_path
    if candidate.exists():
        return candidate
    fallback = get_backend_root() / relative_path
    return fallback if fallback.exists() else candidate


def get_repo_root() -> Path:
    """Return the absolute path to the repository root directory."""
    return get_backend_root().parent


def ensure_directory(path: Path) -> Path:
    """Create a directory and any missing parents if it does not exist."""
    path.mkdir(parents=True, exist_ok=True)
    return path


def ensure_storage_structure(storage_root: Path) -> dict[str, Path]:
    """Ensure the expected local storage directory hierarchy exists."""
    ensure_directory(storage_root)
    paths: dict[str, Path] = {"root": storage_root}
    for relative_subdir in STORAGE_SUBDIRS:
        paths[relative_subdir] = ensure_directory(storage_root / relative_subdir)
    return paths
