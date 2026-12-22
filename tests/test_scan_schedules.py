"""Scheduled scans are saved, so a restart brings them back."""

from datetime import datetime, timedelta, timezone

import pytest
from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.database.db import Base
from app.models.network import Network
from app.models.scan_log import ScanLog
from app.services import scheduler as schedules


@pytest.fixture
def db(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    event.listen(engine, "connect", lambda conn, record: conn.cursor().execute("PRAGMA foreign_keys=ON"))
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False)
    monkeypatch.setattr("app.database.db.SessionLocal", factory)
    with factory() as s:
        s.add(Network(id=1, name="LAN", cidr="10.0.0.0/24"))
        s.commit()
    yield factory
    engine.dispose()


def restart(monkeypatch):
    """A new, empty scheduler, as after the app restarts."""
    fresh = BackgroundScheduler(timezone=timezone.utc)
    fresh.start(paused=True)
    monkeypatch.setattr(schedules, "scheduler", fresh)
    return fresh


@pytest.fixture
def scheduler(monkeypatch):
    return restart(monkeypatch)


def scanned(db, minutes_ago):
    with db() as s:
        s.add(ScanLog(network_id=1, started_at=datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)))
        s.commit()


def minutes_until_next(scheduler):
    job = scheduler.get_job("scan_network_1")
    return (job.next_run_time - datetime.now(timezone.utc)).total_seconds() / 60


def test_a_schedule_survives_a_restart(db, scheduler, monkeypatch):
    schedules.add_scan_job(1, 360)
    fresh = restart(monkeypatch)
    schedules.load_scan_schedules()
    assert [j["name"] for j in schedules.get_scheduled_jobs()] == ["Scan: LAN"]
    assert fresh.get_job("scan_network_1").trigger.interval == timedelta(minutes=360)


def test_an_overdue_scan_runs_soon_after_a_restart(db, scheduler):
    schedules.add_scan_job(1, 60)
    scanned(db, minutes_ago=600)
    schedules.load_scan_schedules()
    assert 0 < minutes_until_next(schedules.scheduler) <= 1


def test_a_recent_scan_keeps_its_turn_after_a_restart(db, scheduler):
    schedules.add_scan_job(1, 60)
    scanned(db, minutes_ago=20)
    schedules.load_scan_schedules()
    assert 39 < minutes_until_next(schedules.scheduler) <= 40


def test_removing_a_schedule_is_permanent(db, scheduler, monkeypatch):
    schedules.add_scan_job(1, 60)
    assert schedules.remove_scan_job(1)
    restart(monkeypatch)
    schedules.load_scan_schedules()
    assert schedules.get_scheduled_jobs() == []


def test_a_deleted_network_takes_its_schedule_with_it(db, scheduler):
    schedules.add_scan_job(1, 60)
    with db() as s:
        s.query(Network).delete()
        s.add(Network(id=1, name="Reused id", cidr="10.9.0.0/24"))
        s.commit()
    schedules._run_scan(1)
    assert schedules.get_scheduled_jobs() == []


def test_only_scans_are_listed(db, scheduler):
    scheduler.add_job(print, "interval", seconds=30, id="uptime_checks")
    assert schedules.get_scheduled_jobs() == []
