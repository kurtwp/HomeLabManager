"""Archiving old ping results, looking at them again, and compacting the database."""

import asyncio
import sqlite3
import zipfile
from contextlib import closing
from datetime import datetime, timedelta, timezone

import pytest
from nicegui import ui
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.database.db import Base
from app.models.uptime_monitor import MonitoredHost, PingResult, UptimeEvent
from app.pages import backup_page, ping_history, uptime_page
from app.services import backup_service, jobs, ping_archive, retention_service as retention
from tests.test_slow_pages import configured, visit  # noqa: F401 — configured is a fixture


@pytest.fixture
def factory(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path}/t.db", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False)
    monkeypatch.setattr("app.database.db.SessionLocal", factory)
    monkeypatch.setattr(retention, "PAUSE", 0)
    monkeypatch.setattr(ping_archive, "FOLDER", tmp_path / "archive")
    now = datetime.now(timezone.utc)
    with factory() as s:
        s.add(MonitoredHost(id=1, ip_address="10.0.0.1", name="Gateway", total_checks=9, total_up=9,
                            created_at=now - timedelta(days=500)))
        s.add(UptimeEvent(host_id=1, event_type="down", timestamp=now - timedelta(days=400)))
        s.add_all(PingResult(host_id=1, is_up=d != 91, latency_ms=None if d == 91 else 1.25, timestamp=now - timedelta(days=d)) for d in (0, 29, 31, 89, 91, 400))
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
    assert retention.archive_old_pings() == 0
    assert left(factory) == 6


@pytest.mark.parametrize("days, remaining", [(30, 2), (90, 4), (180, 5), (365, 5), (0, 6)])
def test_only_older_results_go(factory, days, remaining):
    keep(factory, days)
    assert retention.count_older(days) == 6 - remaining
    assert retention.archive_old_pings() == 6 - remaining
    assert left(factory) == remaining


def test_monitors_and_events_stay(factory):
    keep(factory, 30)
    retention.archive_old_pings()
    with factory() as s:
        assert s.query(UptimeEvent).count() == 1
        assert s.query(MonitoredHost).one().total_checks == 9


def test_every_batch_runs_and_choosing_everything_stops_it(factory, monkeypatch):
    monkeypatch.setattr(retention, "BATCH", 1)
    keep(factory, 30)
    monkeypatch.setattr(retention.time, "sleep", lambda _: keep(factory, 0))
    assert retention.archive_old_pings() == 1  # the day that was started is finished
    monkeypatch.setattr(retention.time, "sleep", lambda _: None)
    keep(factory, 30)
    assert retention.archive_old_pings() == 3


def test_an_unknown_setting_keeps_everything(factory):
    with pytest.raises(ValueError):
        keep(factory, 1)
    with factory() as s:
        s.merge(retention.AppSetting(key=retention._KEY, value="7"))
        s.commit()
        assert retention.get_keep_days(s) == 0


# --- Archive ---

def archived():
    return sorted(row for path in ping_archive.files() for row in ping_archive.read_file(path))


def everything(factory):
    with factory() as s:
        return sorted((p.timestamp, p.host_id, p.is_up, p.latency_ms) for p in s.query(PingResult))


def last_result(factory):
    with factory() as s:
        return retention.last_result(s)


def test_results_move_to_one_readable_file_per_day_without_loss(factory):
    before = everything(factory)
    keep(factory, 90)
    retention.archive_old_pings()
    assert len(ping_archive.files()) == 2
    assert sorted(archived() + everything(factory)) == before
    newest = ping_archive.files()[-1]
    with zipfile.ZipFile(newest) as z:
        header, line = z.read(z.namelist()[0]).decode().splitlines()
    assert header == "time_utc,monitor_id,monitor,address,result,latency_ms"
    assert line.endswith(",1,Gateway,10.0.0.1,down,")
    assert "moved 2 results to the archive" in last_result(factory)


def test_nothing_is_deleted_when_the_archive_cannot_be_written(factory, monkeypatch):
    def full(*args):
        raise OSError("No space left on device")

    monkeypatch.setattr(ping_archive.os, "fsync", full)
    keep(factory, 90)
    assert retention.archive_old_pings() == 0
    assert left(factory) == 6 and not ping_archive.files()
    assert "stopped after 0 results: No space left" in last_result(factory)


def test_nothing_is_deleted_when_the_archive_reads_back_wrong(factory, monkeypatch):
    monkeypatch.setattr(ping_archive, "read_file", lambda path: set())
    keep(factory, 90)
    assert retention.archive_old_pings() == 0
    assert left(factory) == 6 and not ping_archive.files()
    assert "did not read back correctly" in last_result(factory)


def test_a_damaged_file_is_left_alone_and_stops_the_run(factory):
    path = ping_archive.day_file((datetime.now(timezone.utc) - timedelta(days=400)).date())
    path.parent.mkdir(parents=True)
    path.write_bytes(b"broken")
    keep(factory, 30)
    assert retention.archive_old_pings() == 0
    assert left(factory) == 6 and path.read_bytes() == b"broken"


def test_a_run_that_was_cut_short_can_be_repeated(factory):
    now = datetime.now(timezone.utc)
    day = (now - timedelta(days=100)).date()
    start = datetime(day.year, day.month, day.day)
    with factory() as s:
        s.add_all(PingResult(host_id=1, is_up=True, latency_ms=n, timestamp=start + timedelta(minutes=n)) for n in range(10))
        s.commit()
        ping_archive.archive_day(s, day)
        s.query(PingResult).filter(PingResult.timestamp >= start, PingResult.timestamp < start + timedelta(minutes=6)).delete()
        s.commit()
    keep(factory, 90)
    retention.archive_old_pings()
    assert len(ping_archive.read_file(ping_archive.day_file(day))) == 10


def test_a_local_day_is_put_together_from_archive_and_database(factory):
    day = (datetime.now() - timedelta(days=60)).date()
    midnight = datetime(day.year, day.month, day.day).astimezone()
    times = [midnight + timedelta(hours=h) for h in range(-1, 26)]
    with factory() as s:
        s.add_all(PingResult(host_id=h, is_up=True, latency_ms=2, timestamp=t.astimezone(timezone.utc))
                  for t in times for h in (1, 2))
        s.commit()
        host = s.get(MonitoredHost, 1)
        before = ping_archive.results_on(s, host, day)
        assert 23 <= len(before) <= 25 and {r[1] for r in before} == {1}
        first_utc_day = midnight.astimezone(timezone.utc).date()
        ping_archive.archive_day(s, first_utc_day)
        start, end = ping_archive.day_bounds(first_utc_day)
        s.query(PingResult).filter(PingResult.timestamp >= start, PingResult.timestamp < end).delete()
        s.commit()
        assert ping_archive.results_on(s, host, day) == before


def test_a_new_monitor_does_not_show_a_deleted_ones_results(factory):
    now = datetime.now(timezone.utc)
    with factory() as s:
        host = s.get(MonitoredHost, 1)
        host.created_at = now - timedelta(days=10)
        s.commit()
        assert ping_archive.results_on(s, host, (datetime.now() - timedelta(days=29)).date()) == []
        assert ping_archive.first_day(s, host) == (datetime.now() - timedelta(days=10)).date()


def test_the_download_holds_every_file(factory):
    with pytest.raises(RuntimeError, match="Nothing has been archived"):
        ping_archive.bundle()
    keep(factory, 30)
    retention.archive_old_pings()
    ping_archive.bundle()
    with zipfile.ZipFile(ping_archive.bundle()) as z:  # twice: the download is not part of itself
        assert len(z.namelist()) == 4 and z.testzip() is None


def test_failed_checks_in_a_row_are_grouped():
    t = datetime(2026, 1, 1)
    rows = [(t + timedelta(minutes=n), 1, up, 1.0) for n, up in enumerate([False, True, False, False, True, False])]
    minute = lambda n: t + timedelta(minutes=n)  # noqa: E731
    assert ping_history.failures(rows) == [(minute(0), minute(1), 1), (minute(2), minute(4), 2), (minute(5), minute(5), 1)]


def test_the_viewer_shows_an_archived_day(factory, monkeypatch):
    monkeypatch.setattr(ping_history, "get_session", factory)
    keep(factory, 30)
    retention.archive_old_pings()
    day = (datetime.now() - timedelta(days=91)).date()

    async def steps(user):
        await user.should_see("1 checks, 0 failed.")
        [picker] = user.find(kind=ui.input).elements
        picker.value = str(day)
        await user.should_see("0% uptime, 1 checks, 1 failed.")
        await user.should_see("Failed checks")
        for path in ping_archive.files():
            path.write_bytes(b"broken")
        picker.value = str(day + timedelta(days=2))
        await user.should_see("The archive for this day can't be read")

    visit(lambda: ping_history.render_ping_history(1), steps)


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
    [select] = [s for s in user.find(kind=ui.select).elements if s.props.get("label") == "Keep in the database for"]
    select.value = days
    return select


def current(factory):
    with factory() as s:
        return retention.get_keep_days(s)


def test_choosing_a_time_asks_first_and_moves_nothing_yet(factory, monkeypatch):
    monkeypatch.setattr(uptime_page, "page_layout", lambda: None)
    monkeypatch.setattr(uptime_page, "get_session", factory)

    async def steps(user):
        await user.should_see("Nothing is archived.")
        select = choose(user, 90)
        await user.should_see("2 older results will move")
        user.find("Not now").click()
        await asyncio.sleep(0.2)
        assert (select.value, current(factory)) == (0, 0)
        choose(user, 90)
        await user.should_see("2 older results will move")
        user.find("Archive older results").click()
        await user.should_see("Results older than 90 days move to the archive every night at 03:30.")
        assert (current(factory), left(factory)) == (90, 6)
        choose(user, 0)
        await user.should_see("Nothing is archived.")
        assert current(factory) == 0

    visit(uptime_page.render_uptime, steps)


def test_a_viewer_cannot_change_it(factory, monkeypatch):
    monkeypatch.setattr(uptime_page, "page_layout", lambda: None)
    monkeypatch.setattr(uptime_page, "get_session", factory)
    monkeypatch.setattr(uptime_page, "can_write", lambda: False)

    async def steps(user):
        await user.should_see("Nothing is archived.")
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
