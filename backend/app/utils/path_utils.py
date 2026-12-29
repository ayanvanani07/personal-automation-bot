"""Cross-platform path resolution helpers for Windows and POSIX."""

from pathlib import Path

from app.core.constants import STORAGE_SUBDIRS


def get_backend_root() -> Path:
    """Return the absolute path to the backend root directory."""
    return Path(__file__).resolve().parents[2]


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
