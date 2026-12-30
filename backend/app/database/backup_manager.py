"""SQLite backup, integrity verification, quarantine recovery, and restore manager."""

from __future__ import annotations

import hashlib
import logging
import re
import shutil
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from app.core.config import Settings
from app.core.exceptions import (
    DatabaseInitializationError,
    DomainValidationError,
    NotFoundError,
)
from app.database.session import dispose_engine, verify_database_connection
from app.utils.datetime_utils import utc_now
from app.utils.path_utils import ensure_directory

logger = logging.getLogger(__name__)

_REASON_RE = re.compile(r"^[a-z0-9_-]{1,32}$")
_SAFE_BACKUP_FILENAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{1,120}\.db$")
_AUTO_BACKUP_REASONS: frozenset[str] = frozenset({"pre_migration", "auto", "startup"})

# Module-level last recovery record surfaced in runtime diagnostics when DB corruption occurred.
_last_recovery_event: dict[str, object] | None = None


@dataclass(frozen=True, slots=True)
class BackupMetadata:
    """Metadata describing a verified SQLite database backup file."""

    filename: str
    reason: str
    size_bytes: int
    sha256: str
    integrity_ok: bool
    created_at: datetime


@dataclass(frozen=True, slots=True)
class BackupRestoreResult:
    """Summary returned after verifying and restoring a SQLite backup."""

    restored_from: str
    pre_restore_backup: str | None
    integrity_ok: bool
    restored_at: datetime


def get_last_recovery_event() -> dict[str, object] | None:
    """Return details of the most recent automatic database recovery event, if any."""
    return dict(_last_recovery_event) if _last_recovery_event is not None else None


def record_recovery_event(event: dict[str, object] | None) -> None:
    """Store recovery metadata for inclusion in application diagnostics."""
    global _last_recovery_event
    _last_recovery_event = dict(event) if event is not None else None


def get_sqlite_file_from_url(database_url: str) -> Path | None:
    """Return the local filesystem Path if database_url points to a file-backed SQLite database."""
    if not database_url.startswith("sqlite:///"):
        return None
    raw_path = database_url.removeprefix("sqlite:///")
    if raw_path in {"", ":memory:"} or raw_path.startswith("file::memory:"):
        return None
    return Path(raw_path).resolve()


def _compute_file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_sqlite_integrity(db_path: Path) -> tuple[bool, list[str]]:
    """Run SQLite PRAGMA integrity_check against a database file."""
    if not db_path.exists():
        return False, ["Database file does not exist."]
    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(str(db_path), timeout=5.0)
        cursor = conn.execute("PRAGMA integrity_check;")
        rows = [str(row[0]) for row in cursor.fetchall()]
        is_ok = len(rows) == 1 and rows[0].lower() == "ok"
        return is_ok, rows
    except (sqlite3.DatabaseError, OSError) as exc:
        return False, [str(exc)]
    finally:
        if conn is not None:
            conn.close()


def _infer_backup_reason(filename: str) -> str:
    if filename.startswith("pab-backup-"):
        remainder = filename.removeprefix("pab-backup-")
        parts = remainder.split("-")
        if len(parts) >= 3:
            return parts[0]
    return "manual"


def _prune_old_automatic_backups(backups_dir: Path, *, keep_count: int) -> None:
    if keep_count < 1 or not backups_dir.exists():
        return
    auto_files: list[Path] = []
    for candidate in backups_dir.glob("pab-backup-*.db"):
        if _infer_backup_reason(candidate.name) in _AUTO_BACKUP_REASONS:
            auto_files.append(candidate)
    auto_files.sort(key=lambda item: item.stat().st_mtime, reverse=True)
    for stale in auto_files[keep_count:]:
        try:
            stale.unlink(missing_ok=True)
        except OSError as exc:
            logger.warning("Could not prune stale backup '%s': %s", stale.name, exc)


def create_sqlite_backup(
    db_path: Path,
    backups_dir: Path,
    *,
    reason: str = "manual",
    verify: bool = True,
    max_auto_backups: int = 10,
) -> BackupMetadata:
    """Create a crash-safe SQLite online backup snapshot and optionally verify integrity."""
    normalized_reason = reason.strip().lower()
    if not _REASON_RE.fullmatch(normalized_reason):
        raise DomainValidationError("Invalid backup reason identifier.")
    if not db_path.exists():
        raise DatabaseInitializationError(
            "Cannot create backup because the database file does not exist.",
            details={"database_path": str(db_path)},
        )

    ensure_directory(backups_dir)
    now = utc_now()
    timestamp_part = now.strftime("%Y%m%d-%H%M%S")
    short_id = uuid.uuid4().hex[:6]
    dest_path = (backups_dir / f"pab-backup-{normalized_reason}-{timestamp_part}-{short_id}.db").resolve()

    src_conn: sqlite3.Connection | None = None
    dst_conn: sqlite3.Connection | None = None
    try:
        src_conn = sqlite3.connect(str(db_path), timeout=10.0)
        dst_conn = sqlite3.connect(str(dest_path), timeout=10.0)
        src_conn.backup(dst_conn)
        dst_conn.commit()
    except (sqlite3.DatabaseError, OSError) as exc:
        if dst_conn is not None:
            dst_conn.close()
            dst_conn = None
        dest_path.unlink(missing_ok=True)
        raise DatabaseInitializationError(
            "Failed to create SQLite database backup.",
            details={"reason": str(exc)},
        ) from exc
    finally:
        if dst_conn is not None:
            dst_conn.close()
        if src_conn is not None:
            src_conn.close()

    integrity_ok = True
    if verify:
        integrity_ok, details = verify_sqlite_integrity(dest_path)
        if not integrity_ok:
            dest_path.unlink(missing_ok=True)
            raise DatabaseInitializationError(
                "Created backup failed SQLite integrity verification.",
                details={"integrity_errors": details[:5]},
            )

    if normalized_reason in _AUTO_BACKUP_REASONS:
        _prune_old_automatic_backups(backups_dir, keep_count=max_auto_backups)

    stat_result = dest_path.stat()
    return BackupMetadata(
        filename=dest_path.name,
        reason=normalized_reason,
        size_bytes=stat_result.st_size,
        sha256=_compute_file_sha256(dest_path),
        integrity_ok=integrity_ok,
        created_at=now,
    )


def quarantine_corrupted_database(db_path: Path, backups_dir: Path) -> Path:
    """Move a corrupted SQLite database (and WAL/SHM sidecars) aside without losing user data."""
    ensure_directory(backups_dir)
    timestamp_part = utc_now().strftime("%Y%m%d-%H%M%S")
    short_id = uuid.uuid4().hex[:6]
    quarantined = (backups_dir / f"corrupted-{timestamp_part}-{short_id}.db").resolve()

    if db_path.exists():
        shutil.move(str(db_path), str(quarantined))
    for suffix in ("-wal", "-shm"):
        sidecar = Path(f"{db_path}{suffix}")
        if sidecar.exists():
            shutil.move(str(sidecar), str(Path(f"{quarantined}{suffix}")))
    logger.critical("Corrupted SQLite database preserved at '%s'.", quarantined)
    return quarantined


def list_sqlite_backups(backups_dir: Path) -> list[BackupMetadata]:
    """List verified backup snapshots sorted newest first without exposing sensitive paths."""
    if not backups_dir.exists():
        return []
    files = sorted(
        backups_dir.glob("pab-backup-*.db"),
        key=lambda item: item.stat().st_mtime,
        reverse=True,
    )
    items: list[BackupMetadata] = []
    for entry in files:
        stat_result = entry.stat()
        ok, _ = verify_sqlite_integrity(entry)
        items.append(
            BackupMetadata(
                filename=entry.name,
                reason=_infer_backup_reason(entry.name),
                size_bytes=stat_result.st_size,
                sha256=_compute_file_sha256(entry),
                integrity_ok=ok,
                created_at=datetime.fromtimestamp(stat_result.st_mtime, tz=utc_now().tzinfo),
            )
        )
    return items


def find_latest_healthy_backup(backups_dir: Path) -> Path | None:
    """Return the newest SQLite backup file that passes integrity_check, if available."""
    if not backups_dir.exists():
        return None
    candidates = sorted(
        backups_dir.glob("pab-backup-*.db"),
        key=lambda item: item.stat().st_mtime,
        reverse=True,
    )
    for candidate in candidates:
        ok, _ = verify_sqlite_integrity(candidate)
        if ok:
            return candidate
    return None


def copy_sqlite_file(source: Path, destination: Path) -> None:
    """Copy a verified SQLite database safely using the SQLite backup API."""
    ensure_directory(destination.parent)
    src_conn: sqlite3.Connection | None = None
    dst_conn: sqlite3.Connection | None = None
    try:
        src_conn = sqlite3.connect(str(source), timeout=10.0)
        dst_conn = sqlite3.connect(str(destination), timeout=10.0)
        src_conn.backup(dst_conn)
        dst_conn.commit()
    finally:
        if dst_conn is not None:
            dst_conn.close()
        if src_conn is not None:
            src_conn.close()


def restore_sqlite_backup(settings: Settings, backup_filename: str) -> BackupRestoreResult:
    """Verify and restore a named SQLite backup into the active application database safely."""
    cleaned_name = backup_filename.strip()
    if not _SAFE_BACKUP_FILENAME_RE.fullmatch(cleaned_name):
        raise DomainValidationError("Invalid backup filename format.")

    backups_dir = (settings.resolved_storage_dir / "backups").resolve()
    candidate = (backups_dir / cleaned_name).resolve()
    if not candidate.is_relative_to(backups_dir) or not candidate.is_file():
        raise NotFoundError("Backup", cleaned_name)

    ok, details = verify_sqlite_integrity(candidate)
    if not ok:
        raise DatabaseInitializationError(
            f"Backup '{cleaned_name}' failed integrity verification and cannot be restored.",
            details={"integrity_errors": details[:5]},
        )

    db_path = get_sqlite_file_from_url(settings.resolved_database_url)
    if db_path is None:
        raise DomainValidationError(
            "Restore is only supported for file-backed SQLite databases."
        )

    pre_restore_name: str | None = None
    if db_path.exists():
        current_ok, _ = verify_sqlite_integrity(db_path)
        if current_ok:
            pre_meta = create_sqlite_backup(db_path, backups_dir, reason="pre_restore", verify=True)
            pre_restore_name = pre_meta.filename

    dispose_engine()
    for suffix in ("-wal", "-shm"):
        Path(f"{db_path}{suffix}").unlink(missing_ok=True)
    db_path.unlink(missing_ok=True)

    copy_sqlite_file(candidate, db_path)

    # Re-initialize SQLAlchemy engine and apply any newer migrations onto older backup cleanly.
    from app.database.initialization import initialize_database

    engine = initialize_database(settings)
    verify_database_connection(engine)
    restored_ok, _ = verify_sqlite_integrity(db_path)
    return BackupRestoreResult(
        restored_from=cleaned_name,
        pre_restore_backup=pre_restore_name,
        integrity_ok=restored_ok,
        restored_at=utc_now(),
    )
