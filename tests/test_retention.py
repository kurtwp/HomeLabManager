"""Deleting old ping results and compacting the database."""

import asyncio
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone

import pytest
from nicegui import ui
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.database.db import Base
from app.models.uptime_monitor import MonitoredHost, PingResult, UptimeEvent
from app.pages import backup_page, uptime_page
from app.services import backup_service, jobs, retention_service as retention
from tests.test_slow_pages import configured, visit  # noqa: F401 — configured is a fixture


@pytest.fixture
def factory(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path}/t.db", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False)
    monkeypatch.setattr("app.database.db.SessionLocal", factory)
    monkeypatch.setattr(retention, "PAUSE", 0)
    now = datetime.now(timezone.utc)
    with factory() as s:
        s.add(MonitoredHost(id=1, ip_address="10.0.0.1", name="Gateway", total_checks=9, total_up=9))
        s.add(UptimeEvent(host_id=1, event_type="down", timestamp=now - timedelta(days=400)))
        s.add_all(PingResult(host_id=1, is_up=True, timestamp=now - timedelta(days=d)) for d in (0, 29, 31, 89, 91, 400))
        s.commit()
    yield factory
    engine.dispose()


def left(factory):
    with factory() as s:
        return s.query(PingResult).count()


def keep(factory, days):
    with factory() as s:
        retention.set_keep_days(s, days)


def test_nothing_is_deleted_until_a_time_is_chosen(factory):
    assert retention.delete_old_pings() == 0
    assert left(factory) == 6


@pytest.mark.parametrize("days, remaining", [(30, 2), (90, 4), (180, 5), (365, 5), (0, 6)])
def test_only_older_results_go(factory, days, remaining):
    keep(factory, days)
    assert retention.count_older(days) == 6 - remaining
    assert retention.delete_old_pings() == 6 - remaining
    assert left(factory) == remaining


def test_monitors_and_events_stay(factory):
    keep(factory, 30)
    retention.delete_old_pings()
    with factory() as s:
        assert s.query(UptimeEvent).count() == 1
        assert s.query(MonitoredHost).one().total_checks == 9


def test_every_batch_runs_and_choosing_everything_stops_it(factory, monkeypatch):
    monkeypatch.setattr(retention, "BATCH", 1)
    keep(factory, 30)
    monkeypatch.setattr(retention.time, "sleep", lambda _: keep(factory, 0))
    assert retention.delete_old_pings() == 1
    monkeypatch.setattr(retention.time, "sleep", lambda _: None)
    keep(factory, 30)
    assert retention.delete_old_pings() == 3


def test_an_unknown_setting_keeps_everything(factory):
    with pytest.raises(ValueError):
        keep(factory, 1)
    with factory() as s:
        s.merge(retention.AppSetting(key=retention._KEY, value="7"))
        s.commit()
        assert retention.get_keep_days(s) == 0


# --- Compacting ---

@pytest.fixture
def big(tmp_path, monkeypatch):
    path = tmp_path / "big.db"
    with closing(sqlite3.connect(path)) as c:
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, x TEXT)")
        c.executemany("INSERT INTO t (x) VALUES (?)", [("y" * 1000,)] * 3000)
        c.commit()
        c.execute("DELETE FROM t WHERE id > 10")
        c.commit()
    monkeypatch.setattr(backup_service, "_get_db_path", lambda: path)
    return path


def test_compacting_shrinks_the_file_and_keeps_the_rows(big):
    before = big.stat().st_size
    assert backup_service.reclaimable_bytes() > before / 2
    assert "Database compacted" in backup_service.compact_database()
    assert big.stat().st_size < before / 10
    assert backup_service.reclaimable_bytes() == 0
    with closing(sqlite3.connect(big)) as c:
        assert c.execute("SELECT count(*) FROM t").fetchone() == (10,)


def test_the_size_before_includes_changes_not_yet_in_the_file(tmp_path, monkeypatch):
    path = tmp_path / "wal.db"
    monkeypatch.setattr(backup_service, "_get_db_path", lambda: path)
    with closing(sqlite3.connect(path)) as c:
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("CREATE TABLE t (x TEXT)")
        c.executemany("INSERT INTO t VALUES (?)", [("y" * 1000,)] * 2500)
        c.commit()  # still open, so this is only in the -wal file
        assert backup_service.compact_database() == "Database compacted: 2 MB → 2 MB"


def test_compacting_is_refused_without_enough_disk_space(big, monkeypatch):
    before = big.stat().st_size
    monkeypatch.setattr(backup_service.shutil, "disk_usage", lambda _: type("U", (), {"free": before})())
    with pytest.raises(RuntimeError, match="free disk space"):
        backup_service.compact_database()
    assert big.stat().st_size == before


# --- Pages ---

def choose(user, days):
    [select] = [s for s in user.find(kind=ui.select).elements if s.props.get("label") == "Keep ping results for"]
    select.value = days
    return select


def current(factory):
    with factory() as s:
        return retention.get_keep_days(s)


def test_choosing_a_time_asks_first_and_deletes_nothing_yet(factory, monkeypatch):
    monkeypatch.setattr(uptime_page, "page_layout", lambda: None)
    monkeypatch.setattr(uptime_page, "get_session", factory)

    async def steps(user):
        await user.should_see("Nothing is deleted.")
        select = choose(user, 90)
        await user.should_see("2 older results will be deleted tonight")
        user.find("Keep them").click()
        await asyncio.sleep(0.2)
        assert (select.value, current(factory)) == (0, 0)
        choose(user, 90)
        await user.should_see("2 older results will be deleted tonight")
        user.find("Delete older results").click()
        await user.should_see("Results older than 90 days are deleted every night at 03:30.")
        assert (current(factory), left(factory)) == (90, 6)
        choose(user, 0)
        await user.should_see("Nothing is deleted.")
        assert current(factory) == 0

    visit(uptime_page.render_uptime, steps)


def test_a_viewer_cannot_change_it(factory, monkeypatch):
    monkeypatch.setattr(uptime_page, "page_layout", lambda: None)
    monkeypatch.setattr(uptime_page, "get_session", factory)
    monkeypatch.setattr(uptime_page, "can_write", lambda: False)

    async def steps(user):
        await user.should_see("Nothing is deleted.")
        select = choose(user, 90)
        await asyncio.sleep(0.2)
        assert not select.enabled
        assert (select.value, current(factory)) == (0, 0)

    visit(uptime_page.render_uptime, steps)


def test_compacting_from_the_page_and_no_backup_meanwhile(big, tmp_path, monkeypatch):
    monkeypatch.setattr(backup_page, "page_layout", lambda: None)
    monkeypatch.setattr(backup_service, "get_backup_dir", lambda: tmp_path)
    jobs.clear()

    async def steps(user):
        await user.should_see("Compacting would free about 3 MB.")
        jobs._jobs["compact_db"] = jobs.Job("Compacting")
        user.find("Create Backup Now").click()
        await asyncio.sleep(0.1)
        assert not list(tmp_path.glob("backup_*"))
        jobs.clear()
        user.find("Compact database").click()
        await user.should_see("Compact the database?")
        found = user.find(kind=ui.button, content="Compact")
        found.elements = {b for b in found.elements if b.text == "Compact"}  # not "Compact database"
        found.click()
        for _ in range(50):
            job = jobs.get("compact_db")
            if job and job.state != "running":
                break
            await asyncio.sleep(0.05)
        assert job.state == "done", job.message
        await user.should_see("Compacting would free about 0 MB.", retries=30)

    visit(backup_page.render_backup, steps)
    jobs.clear()
