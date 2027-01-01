"""Backup and restore service — SQLite database file operations."""

import os
import shutil
import sqlite3
import tempfile
import time
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path

from config import DATABASE_URL
from app.services.permissions import admin_only

BUSY_SECONDS = 30  # how long a copy waits for other changes to finish


def _get_db_path() -> Path:
    """Extract the file path from the SQLite DATABASE_URL."""
    # DATABASE_URL format: sqlite:///./home_lab_manager.db
    db_path = DATABASE_URL.replace("sqlite:///", "")
    if db_path.startswith("./"):
        db_path = db_path[2:]
    return Path(db_path)


def get_backup_dir() -> Path:
    """Get or create the backups directory."""
    backup_dir = Path("backups")
    backup_dir.mkdir(exist_ok=True)
    return backup_dir


class Damaged(RuntimeError):
    """A database that SQLite can't read completely."""


def _stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")


def _size(path: Path) -> int:
    """The file and the recent changes next to it, which are not in the file yet."""
    wal = Path(f"{path}-wal")
    return path.stat().st_size + (wal.stat().st_size if wal.exists() else 0)


def _need_space(folder: Path, needed: int) -> None:
    if shutil.disk_usage(folder.resolve()).free < needed:
        raise RuntimeError(f"needs {needed / 1024 ** 2:.0f} MB of free disk space")


def _check(connection: sqlite3.Connection, what: str) -> None:
    try:
        [result] = connection.execute("PRAGMA integrity_check(1)").fetchone()
    except sqlite3.OperationalError:
        raise  # not about the contents, for example a full disk
    except sqlite3.DatabaseError as error:
        result = str(error)
    if result != "ok":
        raise Damaged(f"{what} is damaged: {result}")
    if not connection.execute("SELECT count(*) FROM sqlite_master WHERE type = 'table'").fetchone()[0]:
        raise RuntimeError(f"{what} is empty")


def _copy(source: sqlite3.Connection, target: sqlite3.Connection) -> None:
    """Copy a whole database in one step, so other connections see all of it or nothing."""
    give_up = time.monotonic() + BUSY_SECONDS

    def waiting(status, remaining, total):
        if status in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED) and time.monotonic() > give_up:
            raise RuntimeError("the database is busy, try again in a minute")

    source.backup(target, pages=-1, progress=waiting)


def _save_copy(name: str) -> Path:
    """Save the live database as one checked file. It gets its name only when it is complete."""
    db_path, folder = _get_db_path(), get_backup_dir()
    if not db_path.exists():
        raise RuntimeError(f"database file not found: {db_path}")
    _need_space(folder, _size(db_path))
    path, unfinished = folder / name, folder / f"{name}.part"
    unfinished.unlink(missing_ok=True)
    try:
        with closing(sqlite3.connect(db_path, timeout=30)) as source, \
                closing(sqlite3.connect(unfinished)) as target:
            _copy(source, target)
            _check(target, "the database")
            target.execute("PRAGMA journal_mode=DELETE")  # keeps everything in the one file
        os.replace(unfinished, path)
    finally:
        for end in ("", "-journal", "-wal", "-shm"):
            Path(f"{unfinished}{end}").unlink(missing_ok=True)
    return path


def _save_before_restore() -> Path:
    name = f"pre_restore_{_stamp()}.db"
    try:
        return _save_copy(name)
    except Damaged:  # a reason to restore, so keep it as it is and go on
        db_path, path = _get_db_path(), get_backup_dir() / name
        for end in ("", "-wal"):
            if Path(f"{db_path}{end}").exists():
                shutil.copyfile(f"{db_path}{end}", f"{path}{end}")
        return path


def create_backup() -> str:
    """Back up the database, also while it is in use. Check permissions before calling."""
    path = _save_copy(f"backup_{_stamp()}.db")
    return f"Backup created: {path.name} ({path.stat().st_size / 1024 ** 2:.1f} MB)"


@contextmanager
def _open_backup(path: Path):
    """Open a backup without changing it or leaving files next to it."""
    wal = Path(f"{path}-wal")
    if not wal.exists():
        with closing(sqlite3.connect(f"{path.resolve().as_uri()}?immutable=1", uri=True)) as connection:
            yield connection
        return
    # Made by v1.3.0 or older: the last changes are in the -wal file. Opening it would merge the two.
    with tempfile.TemporaryDirectory(dir=path.parent, prefix="restoring_") as folder:
        copy = Path(folder) / path.name
        shutil.copyfile(path, copy)
        shutil.copyfile(wal, f"{copy}-wal")
        with closing(sqlite3.connect(copy)) as connection:
            yield connection


def restore_backup(backup_filename: str) -> str:
    """Replace the contents of the live database with a backup. Check permissions before calling.

    It is one transaction: if anything goes wrong, the current data stays.
    """
    path, db_path = get_backup_dir() / backup_filename, _get_db_path()
    if not path.exists():
        raise RuntimeError(f"backup file not found: {backup_filename}")
    # The safety copy, the copy of an older backup, the new data on its way in, and the database growing
    _need_space(path.parent, (_size(db_path) if db_path.exists() else 0) + 3 * _size(path))
    with _open_backup(path) as source:
        _check(source, "this backup")
        safety = _save_before_restore() if db_path.exists() else None
        with closing(sqlite3.connect(db_path, timeout=1)) as target:
            _copy(source, target)
            target.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    return ("Database restored. Restart the application to finish."
            + (f" The data from before is in {safety.name}." if safety else ""))


def list_backups() -> list[dict]:
    """
    List all available backups.

    Returns:
        List of dicts: [{"filename": str, "size_bytes": int, "created": datetime}]
    """
    backup_dir = get_backup_dir()
    backups = []

    for f in sorted(backup_dir.glob("backup_*.db"), reverse=True):
        stat = f.stat()
        backups.append({
            "filename": f.name,
            "size_bytes": stat.st_size,
            "size_mb": round(stat.st_size / (1024 * 1024), 2),
            "created": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc),
        })

    return backups


@admin_only
def delete_backup(backup_filename: str) -> bool:
    """Delete a specific backup file."""
    backup_dir = get_backup_dir()
    backup_path = backup_dir / backup_filename
    if backup_path.exists():
        backup_path.unlink()
        # Also delete WAL if present
        wal_path = Path(f"{backup_path}-wal")
        if wal_path.exists():
            wal_path.unlink()
        return True
    return False


def reclaimable_bytes() -> int:
    """Space inside the database file that compacting would give back."""
    db_path = _get_db_path()
    if not db_path.exists():
        return 0
    with closing(sqlite3.connect(db_path, timeout=30)) as connection:
        [free] = connection.execute("PRAGMA freelist_count").fetchone()
        [page] = connection.execute("PRAGMA page_size").fetchone()
    return free * page


def compact_database() -> str:
    """Rebuild the database file without its unused space. Check permissions before calling."""
    db_path = _get_db_path()
    before = db_path.stat().st_size
    if shutil.disk_usage(db_path.resolve().parent).free < before * 2:
        raise RuntimeError(f"needs {before * 2 / 1024 ** 2:.0f} MB of free disk space")
    with closing(sqlite3.connect(db_path, timeout=60, isolation_level=None)) as connection:
        connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")  # recent changes count towards the size before
        before = db_path.stat().st_size
        connection.execute("VACUUM")
        connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    after = db_path.stat().st_size
    return f"Database compacted: {before / 1024 ** 2:.0f} MB → {after / 1024 ** 2:.0f} MB"


def get_db_size() -> int:
    """Get the current database file size in bytes."""
    db_path = _get_db_path()
    if db_path.exists():
        return db_path.stat().st_size
    return 0
