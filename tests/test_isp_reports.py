"""Weekly and monthly ISP reports, and the CSV export."""

import asyncio
import csv
import io
from datetime import date, datetime, timedelta, timezone

import pytest
from nicegui import ui
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.database.db import Base
from app.pages import isp_report_dialog
from app.services import isp_health, isp_history, isp_reports as reports, notification_service, site_manager_service
from tests.test_isp_health import open_tab, payload, reading
from tests.test_slow_pages import configured, visit  # noqa: F401 — configured is a fixture

TODAY = date(2026, 12, 31)  # a Thursday
WEEK = reports.latest("weekly", TODAY)


@pytest.fixture
def factory(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False)
    monkeypatch.setattr("app.database.db.SessionLocal", factory)
    monkeypatch.setattr(site_manager_service, "fetch_hosts",
                        lambda: [{"id": "host-1", "reportedState": {"hostname": "theWall"}}])
    yield factory
    engine.dispose()


@pytest.fixture
def sent(monkeypatch):
    calls = []
    monkeypatch.setattr(notification_service, "send_notification",
                        lambda subject, message, **k: calls.append((subject, message, k["event_type"])) or
                        [{"channel": "email", "success": True}])
    return calls


def fill(factory, period, bad=None, **values):
    """A reading for every hour of the period. ``bad`` maps hours into it to other values."""
    start, end = period.bounds
    hours = int((end - start).total_seconds() // 3600)
    rows = [reading(0, now=start + timedelta(hours=h), isp="Spectrum", **{**values, **(bad or {}).get(h, {})})
            for h in range(hours)]
    with factory() as s:
        isp_history.save(s, isp_health.parse(payload(*rows)), end)


def ready(period, hours=9):
    return period.bounds[1] + timedelta(hours=hours)


def set_schedule(factory, schedule, today):
    with factory() as s:
        reports.set_schedule(s, schedule, today)


# --- Periods ---

def test_the_last_whole_week_and_month():
    assert (WEEK.first, WEEK.after) == (date(2026, 12, 21), date(2026, 12, 28))
    assert WEEK.name == "Dec 21 – Dec 27, 2026"
    month = reports.latest("monthly", TODAY)
    assert (month.first, month.after, month.name) == (date(2026, 11, 1), date(2026, 12, 1), "November 2026")
    assert reports.latest("monthly", date(2027, 1, 1)).name == "December 2026"
    assert reports.latest("weekly", date(2026, 12, 28)) == WEEK  # on Monday, the week that just ended


def test_the_periods_before_join_up():
    for kind in reports.KINDS:
        periods = reports.recent(kind, TODAY)
        assert len(periods) == 12
        assert all(newer.first == older.after for newer, older in zip(periods, periods[1:]))


# --- Contents ---

def test_a_report_compares_with_the_period_before(factory):
    fill(factory, WEEK.before, bad={5: {"downtime": 1800}})
    fill(factory, WEEK, bad={0: {"packetLoss": 2}, 30: {"downtime": 600}, 31: {"downtime": 60}, 167: {"downtime": 6}}, avgLatency=17)
    with factory() as s:
        [line] = reports.build(s, WEEK)
    assert [o.downtime for o in line.score.outages] == [660, 6]
    assert (line.score.uptime, line.before, line.latency, line.loss_hours) == (99.88, 99.7, 17, 1)
    assert line.score.missing == 0
    text = reports.as_text([line], {"host-1": "theWall"})
    assert text.startswith("theWall\n- Spectrum: 99.88% uptime, 2 outages, 11 min 6 s down, 17.0 ms average latency, "
                           "packet loss in 1 hour. Period before: 99.7%.")
    assert "Tue Dec 22, 06:00–08:00: down for 11 min 0 s" in text


def test_missing_hours_are_said_and_no_period_before_is_a_dash(factory):
    start, _ = WEEK.bounds
    with factory() as s:
        isp_history.save(s, isp_health.parse(payload(*[reading(0, now=start + timedelta(hours=h)) for h in range(100)])), ready(WEEK))
        [line] = reports.build(s, WEEK)
    text = reports.as_text([line], {})
    assert "no outages" in text and "No data for 68 hours." in text and "Period before: —." in text


# --- Sending ---

def test_reports_are_off_until_switched_on(factory, sent):
    fill(factory, WEEK)
    reports.send_due_reports(ready(WEEK))
    assert sent == []


def test_switching_on_waits_for_the_next_period(factory, sent):
    fill(factory, WEEK)
    set_schedule(factory, "both", TODAY)
    reports.send_due_reports(ready(WEEK))
    assert sent == []


def test_a_report_is_sent_once_from_eight_o_clock(factory, sent):
    set_schedule(factory, "weekly", WEEK.after - timedelta(days=3))
    fill(factory, WEEK)
    reports.send_due_reports(ready(WEEK, 7))
    assert sent == []
    for hour in (8, 9, 30):
        reports.send_due_reports(ready(WEEK, hour))
    assert [(subject, event) for subject, _, event in sent] == [
        ("📊 ISP report for the week: Dec 21 – Dec 27, 2026", "isp_report")]
    assert "theWall" in sent[0][1]


def test_a_failed_report_is_tried_again_but_not_for_ever(factory, monkeypatch):
    tries = []
    monkeypatch.setattr(notification_service, "send_notification",
                        lambda *a, **k: tries.append(a) or [{"channel": "email", "success": False}])
    set_schedule(factory, "weekly", WEEK.after - timedelta(days=3))
    fill(factory, WEEK)
    for hour in (8, 9, 72, 73, 74):
        reports.send_due_reports(ready(WEEK, hour))
    assert len(tries) == 3


def test_a_period_without_readings_is_not_sent(factory, sent):
    set_schedule(factory, "monthly", date(2026, 11, 15))
    reports.send_due_reports(ready(reports.latest("monthly", TODAY)))
    assert sent == []


def test_an_unknown_schedule_is_refused(factory):
    with pytest.raises(ValueError):
        set_schedule(factory, "hourly", TODAY)


# --- CSV ---

def test_the_csv_holds_the_readings_in_the_range():
    now = datetime.now(timezone.utc)
    consoles = isp_health.parse(payload(reading(60 * 30, now=now), reading(60, now=now, isp="=1+1", downtime=5, packetLoss=None)))
    rows = list(csv.DictReader(io.StringIO(reports.as_csv(consoles, {"host-1": "theWall"}, now - timedelta(hours=24)))))
    assert len(rows) == 1
    assert (rows[0]["console"], rows[0]["isp"], rows[0]["downtime_seconds"], rows[0]["packet_loss_percent"]) == (
        "theWall", "'=1+1", "5", "")
    assert datetime.fromisoformat(rows[0]["time"]).utcoffset() is not None


def test_the_tab_downloads_a_csv(monkeypatch):
    now = datetime.now(timezone.utc)
    files = []
    monkeypatch.setattr(ui.download, "content", lambda content, name, kind: files.append((name, content)))
    data = payload(reading(60, now=now), reading(5, now=now))

    async def steps(user):
        await user.should_see("Latest reading")
        user.find("Download CSV").click()
        await asyncio.sleep(0.2)
        assert files[0][0].startswith("isp-readings-24-hours-") and files[0][1].count(b"\n") == 3

    open_tab(monkeypatch, data, data, steps)


# --- Dialog ---

def test_the_dialog_shows_sends_and_schedules(factory, sent):
    today = datetime.now().date()
    week = reports.latest("weekly", today)
    fill(factory, week, bad={10: {"downtime": 600}})

    async def steps(user):
        await user.should_see("Spectrum on theWall was down for 10 min 0 s")
        user.find("Send now").click()
        await user.should_see("Sent to your notification channels")
        assert len(sent) == 1
        [automatic] = [s for s in user.find(kind=ui.select).elements if s.props.get("label") == "Send automatically"]
        automatic.value = "weekly"
        await user.should_see("Saved")
        with factory() as s:
            assert reports.get_schedule(s) == "weekly"
        [period] = [s for s in user.find(kind=ui.select).elements if s.props.get("label") == "Period"]
        period.value = 5
        await user.should_see("No saved readings for this period.")
        [kind] = user.find(kind=ui.toggle).elements
        kind.value = "monthly"
        await asyncio.sleep(0.2)
        assert period.options[0] == reports.latest("monthly", today).name

    visit(lambda: isp_report_dialog.open_reports({"host-1": "theWall"}), steps)
