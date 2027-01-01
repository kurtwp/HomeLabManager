"""Backing up and restoring while the app is using the database."""

import asyncio
import shutil
import sqlite3
from contextlib import closing

import pytest
from nicegui import ui

from app.pages import backup_page
from app.services import backup_service, jobs
from tests.test_slow_pages import configured, visit  # noqa: F401 — configured is a fixture


def rows(path):
    with closing(sqlite3.connect(path)) as c:
        return [x for (x,) in c.execute("SELECT x FROM t ORDER BY x")]


def names(folder):
    return sorted(p.name for p in folder.iterdir())


@pytest.fixture
def live(tmp_path, monkeypatch):
    """The app's open connection. "new" is only in the -wal file, as recent changes are."""
    path = tmp_path / "live.db"
    folder = tmp_path / "backups"
    folder.mkdir()
    monkeypatch.setattr(backup_service, "_get_db_path", lambda: path)
    monkeypatch.setattr(backup_service, "get_backup_dir", lambda: folder)
    jobs.clear()
    with closing(sqlite3.connect(path)) as c:
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA wal_autocheckpoint=0")
        c.execute("CREATE TABLE t (x TEXT)")
        c.execute("INSERT INTO t VALUES ('old')")
        c.commit()
        c.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        c.execute("INSERT INTO t VALUES ('new')")
        c.commit()
        yield c
    jobs.clear()


@pytest.fixture
def folder(live, tmp_path):
    return tmp_path / "backups"


@pytest.fixture
def saved(folder):
    """A backup in one file that holds only "saved"."""
    path = folder / "backup_20270101_000000.db"
    with closing(sqlite3.connect(path)) as c:
        c.execute("CREATE TABLE t (x TEXT)")
        c.execute("INSERT INTO t VALUES ('saved')")
        c.commit()
    return path


def damage(path):
    """Overwrite everything after the first page, which holds the list of tables."""
    size = path.stat().st_size
    with open(path, "r+b") as f:
        f.seek(4096)
        f.write(b"\xff" * (size - 4096))


# --- Backup ---

def test_a_backup_is_one_file_with_the_latest_changes(live, folder):
    backup_service.create_backup()
    [name] = names(folder)
    assert name.startswith("backup_") and name.endswith(".db")
    assert rows(folder / name) == ["new", "old"]


def test_a_backup_leaves_out_a_change_that_is_not_finished(live, folder):
    live.execute("INSERT INTO t VALUES ('half done')")
    backup_service.create_backup()
    live.rollback()
    [backup] = folder.glob("backup_*.db")
    assert rows(backup) == ["new", "old"]


def test_a_backup_of_a_damaged_database_fails_and_leaves_no_file(live, folder, tmp_path):
    live.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    damage(tmp_path / "live.db")
    with pytest.raises(Exception):
        backup_service.create_backup()
    assert names(folder) == []


def test_a_backup_is_refused_without_enough_disk_space(live, folder, monkeypatch):
    monkeypatch.setattr(backup_service.shutil, "disk_usage", lambda _: type("U", (), {"free": 100})())
    with pytest.raises(RuntimeError, match="free disk space"):
        backup_service.create_backup()
    assert names(folder) == []


# --- Restore ---

def test_an_open_connection_sees_the_restored_data_and_can_go_on(live, saved, tmp_path):
    backup_service.restore_backup(saved.name)
    assert live.execute("SELECT x FROM t").fetchall() == [("saved",)]
    live.execute("INSERT INTO t VALUES ('after')")
    live.commit()
    assert rows(tmp_path / "live.db") == ["after", "saved"]
    assert live.execute("PRAGMA integrity_check").fetchall() == [("ok",)]


def test_the_safety_copy_has_the_latest_changes(live, saved, folder):
    backup_service.restore_backup(saved.name)
    [safety] = folder.glob("pre_restore_*.db")
    assert rows(safety) == ["new", "old"]


def test_a_backup_from_an_older_version_is_restored_with_its_wal_and_not_changed(live, folder, tmp_path):
    old = folder / "backup_20261231_000000.db"
    shutil.copy(tmp_path / "live.db", old)
    shutil.copy(tmp_path / "live.db-wal", f"{old}-wal")
    before = {p.name: p.read_bytes() for p in folder.iterdir()}
    live.execute("DELETE FROM t")
    live.commit()
    backup_service.restore_backup(old.name)
    assert live.execute("SELECT x FROM t ORDER BY x").fetchall() == [("new",), ("old",)]
    assert {p.name: p.read_bytes() for p in folder.iterdir() if not p.name.startswith("pre_restore_")} == before


@pytest.mark.parametrize("spoil", [damage, lambda path: path.write_bytes(b""), lambda path: path.unlink()],
                         ids=["damaged", "empty", "missing"])
def test_an_unusable_backup_is_refused_and_nothing_changes(live, saved, folder, spoil):
    spoil(saved)
    left = names(folder)
    with pytest.raises(Exception):
        backup_service.restore_backup(saved.name)
    assert live.execute("SELECT x FROM t ORDER BY x").fetchall() == [("new",), ("old",)]
    assert names(folder) == left


def test_restoring_gives_up_when_the_database_stays_busy(live, saved, monkeypatch):
    monkeypatch.setattr(backup_service, "BUSY_SECONDS", 0.2)
    live.execute("INSERT INTO t VALUES ('half done')")  # holds the write lock
    with pytest.raises(RuntimeError, match="busy"):
        backup_service.restore_backup(saved.name)
    live.commit()
    assert live.execute("SELECT x FROM t ORDER BY x").fetchall() == [("half done",), ("new",), ("old",)]


def test_restoring_is_refused_without_enough_disk_space(live, saved, folder, monkeypatch):
    monkeypatch.setattr(backup_service.shutil, "disk_usage", lambda _: type("U", (), {"free": 100})())
    with pytest.raises(RuntimeError, match="free disk space"):
        backup_service.restore_backup(saved.name)
    assert live.execute("SELECT x FROM t ORDER BY x").fetchall() == [("new",), ("old",)]
    assert names(folder) == [saved.name]


def test_a_damaged_database_can_still_be_replaced_and_is_kept(saved, folder, tmp_path, monkeypatch):
    path = tmp_path / "broken.db"
    shutil.copy(tmp_path / "live.db", path)
    damage(path)
    broken = path.read_bytes()
    monkeypatch.setattr(backup_service, "_get_db_path", lambda: path)
    backup_service.restore_backup(saved.name)
    assert rows(path) == ["saved"]
    [safety] = folder.glob("pre_restore_*.db")
    assert safety.read_bytes() == broken


# --- Page ---

async def finished(key):
    for _ in range(100):
        job = jobs.get(key)
        if job and job.state != "running":
            return job
        await asyncio.sleep(0.05)
    raise AssertionError(f"{key} did not finish")


def press(user, text):
    found = user.find(kind=ui.button, content=text)
    found.elements = {b for b in found.elements if b.text == text}
    found.click()


def press_icon(user, icon):
    found = user.find(kind=ui.button)
    found.elements = {b for b in found.elements if b.props.get("icon") == icon}
    found.click()


def test_a_backup_made_from_the_page_appears_in_the_list(live, folder, monkeypatch):
    monkeypatch.setattr(backup_page, "page_layout", lambda: None)

    async def steps(user):
        await user.should_see("No backups found")
        press(user, "Create Backup Now")
        job = await finished("backup_db")
        assert job.state == "done", job.message
        [name] = names(folder)
        await user.should_see(name, retries=30)
        await user.should_not_see("No backups found", retries=30)

    visit(backup_page.render_backup, steps)


def test_restoring_from_the_page_says_to_restart(live, saved, monkeypatch):
    monkeypatch.setattr(backup_page, "page_layout", lambda: None)

    async def steps(user):
        press_icon(user, "restore")
        await user.should_see("Restore from")
        press(user, "Restore")
        job = await finished("restore_db")
        assert job.state == "done", job.message
        await user.should_see("Restart the application", retries=30)

    visit(backup_page.render_backup, steps)
    assert live.execute("SELECT x FROM t").fetchall() == [("saved",)]


@pytest.mark.parametrize("running", ["backup_db", "restore_db", "compact_db"])
def test_nothing_else_starts_while_one_of_them_is_running(live, saved, folder, monkeypatch, running):
    monkeypatch.setattr(backup_page, "page_layout", lambda: None)
    started = []

    async def steps(user):
        jobs._jobs[running] = jobs.Job("Busy")
        monkeypatch.setattr(jobs, "start", lambda key, *_: started.append(key) or True)
        press(user, "Create Backup Now")
        press(user, "Compact database")
        await user.should_see("Compact the database?")
        press(user, "Compact")
        press_icon(user, "restore")
        await user.should_see("Restore from")
        press(user, "Restore")
        press_icon(user, "delete")
        await user.should_see("Delete backup")
        press(user, "Delete")
        await asyncio.sleep(0.2)

    visit(backup_page.render_backup, steps)
    assert started == []
    assert names(folder) == [saved.name]
