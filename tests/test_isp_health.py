"""ISP metrics: fetching, reading and the ISP tab."""

import asyncio
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from nicegui import ui

from app.pages import isp_health as page
from app.pages import site_manager
from app.pages.theme import THEMES, TOKENS, paint_chart
from app.models.isp_reading import IspReading
from app.services import isp_health, isp_history, site_manager_service
from tests.test_slow_pages import Fetch, configured, visit  # noqa: F401 — configured is a fixture

NOW = datetime(2026, 12, 31, 13, 0, tzinfo=timezone.utc)


def reading(minutes_ago, *, now=NOW, isp="Google Fiber", wan="wan", **values):
    data = {"ispName": isp, "avgLatency": 6, "maxLatency": 8, "packetLoss": 0, "downtime": 0, "uptime": 100}
    time = (now - timedelta(minutes=minutes_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"metricTime": time, "data": {wan: data | values}}


def payload(*periods, host="host-1"):
    return {"data": [{"hostId": host, "periods": list(periods)}]}


def points(*periods):
    return isp_health.parse(payload(*periods))[0].wans[0].points


# --- Fetching ---

@pytest.mark.parametrize("status, words, unsupported", [
    (401, "rejected the API key", False),
    (404, "not available", True),
    (429, "too many requests", False),
    (500, "HTTP 500", False),
])
def test_a_refused_request_says_why(monkeypatch, status, words, unsupported):
    monkeypatch.setattr(site_manager_service.httpx, "get", lambda *a, **k: httpx.Response(status))
    result = site_manager_service.fetch_isp_metrics()
    assert words in result["error"]
    assert result["unsupported"] is unsupported


def test_no_connection_says_so(monkeypatch):
    def fail(*args, **kwargs):
        raise httpx.ConnectError("no route")

    monkeypatch.setattr(site_manager_service.httpx, "get", fail)
    assert "Cannot reach api.ui.com" in site_manager_service.fetch_isp_metrics()["error"]


def test_the_interval_picks_the_endpoint(monkeypatch):
    urls = []
    monkeypatch.setattr(site_manager_service.httpx, "get",
                        lambda url, **k: urls.append(url) or httpx.Response(200, json={"data": []}))
    assert site_manager_service.fetch_isp_metrics("1h") == {"data": []}
    assert urls == ["https://api.ui.com/v1/isp-metrics/1h"]


# --- Reading ---

def test_readings_are_oldest_first_whatever_order_they_arrive_in():
    times = [p.time for p in points(reading(5), reading(15), reading(10))]
    assert times == sorted(times)


def test_missing_values_and_empty_payloads_are_not_errors():
    assert isp_health.parse({}) == []
    assert isp_health.parse({"data": [{"hostId": "h", "periods": None}]})[0].wans == []
    [point] = points(reading(5, avgLatency=None, packetLoss=None, downtime=None))
    assert point.latency is None and point.loss is None and point.downtime is None


def test_two_wans_on_one_isp_get_their_own_names():
    a, b = reading(5, isp="Spectrum"), reading(5, isp="Spectrum", wan="wan2")
    a["data"] |= b["data"]
    assert [w.label for w in isp_health.parse(payload(a))[0].wans] == ["Spectrum (WAN)", "Spectrum (WAN2)"]


def test_within_keeps_only_the_range():
    kept = isp_health.within(points(reading(60 * 25), reading(5)), 24, NOW)
    assert len(kept) == 1


def test_the_strip_shows_the_worst_reading_and_adds_up_downtime():
    cells = isp_health.strip(
        points(reading(60, packetLoss=2), reading(55, downtime=30), reading(50, downtime=40), reading(30)),
        hours=1, cell_minutes=15, now=NOW)
    assert [c.state for c in cells] == ["down", "missing", "clear", "missing"]
    assert (cells[0].loss, cells[0].downtime) == (2, 70)


def test_a_reading_without_loss_or_downtime_values_is_not_called_clear():
    [cell] = isp_health.strip(points(reading(5, packetLoss=None, downtime=None)), 0.25, 15, NOW)
    assert cell.state == "missing"


def test_trouble_is_counted_by_local_weekday_and_hour():
    counts = isp_health.trouble_by_hour(points(reading(60, packetLoss=1), reading(120, downtime=5), reading(180)))
    first = (NOW - timedelta(hours=1)).astimezone()
    second = (NOW - timedelta(hours=2)).astimezone()
    assert counts == {(first.weekday(), first.hour): {"loss": 1}, (second.weekday(), second.hour): {"down": 1}}


@pytest.mark.parametrize("seconds, text", [(None, "—"), (0, "0 s"), (59, "59 s"), (970, "16 min 10 s"), (3720, "1 h 2 min")])
def test_downtime_reads_as_a_length_of_time(seconds, text):
    assert isp_health.format_seconds(seconds) == text


# --- Scorecard ---

def readings(minutes, *periods):
    return [isp_health.Reading(p, minutes) for p in points(*periods)]


def test_uptime_comes_from_seconds_and_never_rounds_up_to_100():
    result = isp_health.score(readings(60, *[reading(60 * h, downtime=1 if h == 3 else 0) for h in range(1, 25)]), 24, NOW)
    assert (result.uptime, result.downtime, result.missing) == (99.99, 1, 0)


def test_back_to_back_downtime_is_one_outage():
    result = isp_health.score(
        readings(60, reading(300, downtime=642), reading(240, downtime=970), reading(180), reading(120, downtime=9)), 24, NOW)
    assert [o.downtime for o in result.outages] == [1612, 9]
    assert result.longest == 1612


def test_downtime_on_both_sides_of_a_gap_is_two_outages():
    assert len(isp_health.find_outages(readings(5, reading(30, downtime=9), reading(10, downtime=9)))) == 2


def test_time_without_readings_is_missing_not_up():
    result = isp_health.score(readings(60, reading(60), reading(120, downtime=None)), 24, NOW)
    assert (result.uptime, result.missing) == (100, 23 * 3600)
    assert isp_health.score([], 24, NOW).uptime is None


def test_the_part_hour_at_the_start_of_the_range_is_not_missing():
    now = NOW + timedelta(minutes=20)  # hourly readings start on the hour, the range at 13:20
    hourly = [isp_health.Reading(p, 60) for p in points(*[reading(60 * h) for h in range(1, 25)])]
    assert isp_health.score(hourly, 24, now).missing == 20 * 60


def test_five_minute_readings_fill_the_hours_not_published_yet():
    combined = isp_health.combine(points(reading(240), reading(180)), points(reading(125), reading(120), reading(5, downtime=60)))
    assert [r.minutes for r in combined] == [60, 60, 5, 5]
    assert isp_health.score(combined, 24, NOW).downtime == 60


def test_down_together():
    up, down = readings(60, reading(120), reading(60)), readings(60, reading(120, downtime=5), reading(60))
    assert "No connection went down" in page._together({"A": up, "B": up}, "in the last 30 days")
    assert "A went down, but never all" in page._together({"A": down, "B": up}, "in the last 30 days")
    assert "in the same reading 1×" in page._together({"A": down, "B": down}, "in the last 30 days")


# --- Incident log ---

def test_back_to_back_trouble_is_one_incident_and_any_downtime_makes_it_an_outage():
    first, second = isp_health.find_incidents(readings(
        5, reading(30, packetLoss=2), reading(25, downtime=40, packetLoss=7), reading(20), reading(15, packetLoss=1)))
    assert (first.state, first.downtime, first.loss) == ("down", 40, 7)
    assert (first.start, first.end) == (NOW - timedelta(minutes=30), NOW - timedelta(minutes=20))
    assert (second.state, second.downtime, second.loss) == ("loss", 0, 1)


def test_unpublished_hours_add_outages_but_not_packet_loss_to_the_log():
    hourly = points(reading(180, packetLoss=1), reading(120))
    five = points(reading(90, packetLoss=9), reading(30, packetLoss=2), reading(10, downtime=60))
    assert [(r.minutes, r.point.state) for r in isp_health.log_readings(hourly, five)] == [
        (60, "loss"), (60, "clear"), (5, "down")]


# --- Saved history ---

def test_saving_twice_stores_each_reading_once_and_updates_changes(db_session):
    first = isp_health.parse(payload(reading(120), reading(60)))
    assert isp_history.save(db_session, first, NOW) == 2
    assert isp_history.save(db_session, first, NOW) == 0
    changed = isp_health.parse(payload(reading(120), reading(60, downtime=30), reading(0)))
    assert isp_history.save(db_session, changed, NOW) == 2
    [console] = isp_history.load(db_session, NOW - timedelta(days=1))
    assert [p.downtime for p in console.wans[0].points] == [0, 30, 0]
    assert console.wans[0].points == changed[0].wans[0].points


def test_readings_past_two_years_are_dropped(db_session):
    then = NOW - timedelta(days=729)
    isp_history.save(db_session, isp_health.parse(payload(reading(60, now=then))), then)
    isp_history.save(db_session, isp_health.parse(payload(reading(60))), NOW)
    assert db_session.query(IspReading).count() == 2
    isp_history.save(db_session, [], NOW + timedelta(days=2))
    assert db_session.query(IspReading).count() == 1


def test_a_gap_is_filled_in_later(db_session):
    isp_history.save(db_session, isp_health.parse(payload(reading(300), reading(60))), NOW)
    assert isp_history.save(db_session, isp_health.parse(payload(*[reading(60 * h) for h in range(1, 6)])), NOW) == 3


def test_live_readings_win_over_saved_ones():
    saved = isp_health.parse(payload(reading(120, avgLatency=1), reading(60, avgLatency=1)))
    [console] = isp_health.merge(saved, isp_health.parse(payload(reading(60, avgLatency=2), reading(0, avgLatency=2))))
    assert [p.latency for p in console.wans[0].points] == [1, 2, 2]


def test_a_new_isp_does_not_get_the_old_ones_history(db_session):
    isp_history.save(db_session, isp_health.parse(payload(reading(120, isp="Old ISP"))), NOW)
    live = isp_health.parse(payload(reading(60, isp="New ISP")))
    isp_history.save(db_session, live, NOW)
    saved = isp_history.load(db_session, NOW - timedelta(days=1))
    for consoles in (isp_health.merge(saved, live), isp_health.merge(saved, [])):
        assert [(w.label, len(w.points)) for w in consoles[0].wans] == [("New ISP", 1)]


def test_saved_history_tells_two_wans_on_one_isp_apart(db_session):
    a, b = reading(5, isp="Spectrum"), reading(5, isp="Spectrum", wan="wan2")
    a["data"] |= b["data"]
    live = isp_health.parse(payload(a))
    isp_history.save(db_session, live, NOW)
    saved = isp_history.load(db_session, NOW - timedelta(days=1))
    for consoles in (isp_health.merge(saved, live), isp_health.merge(saved, [])):
        assert [w.label for w in consoles[0].wans] == ["Spectrum (WAN)", "Spectrum (WAN2)"]


def test_thinning_keeps_the_average_and_the_highest():
    day = points(reading(60 * 12, avgLatency=5, maxLatency=9), reading(60 * 11, avgLatency=8, maxLatency=40), reading(60 * 24))
    assert [(p.latency, p.max_latency) for p in isp_health.thin(day, 1440)] == [(6, 8), (6.5, 40)]


def test_the_job_does_nothing_without_a_key_and_reports_a_refusal(monkeypatch, caplog):
    fetch = Fetch({"error": "slow down", "unsupported": False})
    monkeypatch.setattr(site_manager_service, "fetch_isp_metrics", fetch)
    monkeypatch.setattr(site_manager_service, "is_configured", lambda: False)
    assert isp_history.save_history() == 0 and not fetch.blocked
    monkeypatch.setattr(site_manager_service, "is_configured", lambda: True)
    assert isp_history.save_history() == 0
    assert "ISP history not saved: slow down" in caplog.text


# --- Charts ---

def test_a_missing_reading_breaks_the_line():
    line = page.line_data(points(reading(30), reading(25), reading(5)), "latency", 5)
    assert [y for _, y in line] == [6, 6, None, 6]


def test_line_and_cell_colours_follow_the_theme():
    options = {"series": [{"type": "line", "token": "series2"}], "visualMap": {"pieces": [{"value": 1, "token": "ok"}]}}
    for index, theme in enumerate(THEMES):
        paint_chart(options, theme)
        rgb = {name: f"rgb({TOKENS[name][index].replace(' ', ',')})" for name in ("series2", "ok")}
        assert options["series"][0]["color"] == rgb["series2"]
        assert options["visualMap"]["pieces"][0]["color"] == rgb["ok"]


def test_the_strip_has_no_borders_to_cover_its_narrow_cells():
    [wan] = isp_health.parse(payload(reading(5)))[0].wans
    options = paint_chart(page.strip_options([wan], 24, 15, NOW), "slate")
    assert "borderColor" not in options["series"][0].get("itemStyle", {})


def test_isp_names_cannot_put_html_in_a_tooltip():
    [wan] = isp_health.parse(payload(reading(5, isp="<img src=x>")))[0].wans
    options = page.strip_options([wan], 24, 15, datetime.now(timezone.utc))
    assert all("<img" not in d["value"][3] for d in options["series"][0]["data"])


# --- The tab ---

def open_tab(monkeypatch, five, hourly, steps, hosts=(), saved=()):
    monkeypatch.setattr(page, "saved_consoles", lambda: list(saved))
    five, hourly = Fetch(five), Fetch(hourly)
    monkeypatch.setattr(page, "fetch_isp_metrics", lambda interval: (five if interval == "5m" else hourly)())
    monkeypatch.setattr(page, "fetch_hosts", Fetch(list(hosts)))

    async def run(user):
        user.find(kind=ui.tab, content="ISP Metrics").click()
        await steps(user)

    visit(site_manager.render_site_manager, run)
    return five.blocked + hourly.blocked


def test_the_tab_loads_by_itself_and_shows_the_newest_reading(monkeypatch):
    now = datetime.now(timezone.utc)
    data = payload(reading(600, now=now, avgLatency=99), reading(5, now=now, avgLatency=7, downtime=20))
    hosts = [{"id": "host-1", "reportedState": {"hostname": "Home"}}]

    async def steps(user):
        await user.should_see("Home")
        await user.should_see("7 ms")
        await user.should_see("20 s")
        await user.should_not_see("99 ms", kind=ui.label)
        for hours in (168, 720, 2160, 8760):
            [switch] = user.find(kind=ui.toggle).elements
            switch.value = hours
            await asyncio.sleep(0.1)
            await user.should_see("Home")

    assert open_tab(monkeypatch, data, data, steps, hosts) == [False, False]


def test_speeds_are_labelled_as_plan_speeds(monkeypatch):
    now = datetime.now(timezone.utc)

    async def steps(user):
        await user.should_see("Plan download")
        await user.should_see("400 Mbps")
        await user.should_see("not a speed test")

    data = payload(reading(5, now=now, download_kbps=400000, upload_kbps=10000))
    open_tab(monkeypatch, data, data, steps)


def test_no_metrics(monkeypatch):
    async def steps(user):
        await user.should_see("No ISP metrics available.")

    open_tab(monkeypatch, {}, {}, steps)


def test_a_rejected_key_is_shown_without_version_advice(monkeypatch):
    async def steps(user):
        await user.should_see("the key is bad")
        await user.should_not_see("Version Requirements:")

    error = {"error": "the key is bad", "unsupported": False}
    open_tab(monkeypatch, error, error, steps)


def test_the_day_view_survives_a_failed_hourly_call(monkeypatch):
    now = datetime.now(timezone.utc)

    async def steps(user):
        await user.should_see("6 ms")
        await user.should_see("Ranges over 24 hours are unavailable: slow down")

    open_tab(monkeypatch, payload(reading(5, now=now)), {"error": "slow down", "unsupported": False}, steps)


def test_a_console_without_recent_readings_says_so(monkeypatch):
    now = datetime.now(timezone.utc)

    async def steps(user):
        await user.should_see("No readings in this range.")

    open_tab(monkeypatch, payload(reading(60 * 72, now=now)), {"data": []}, steps)


def two_isps(now):
    period = reading(60, now=now, avgLatency=6)
    period["data"] |= reading(60, now=now, wan="wan2", isp="Spectrum", avgLatency=17, downtime=36)["data"]
    return payload(period)


def test_the_scorecard_and_comparison(monkeypatch):
    now = datetime.now(timezone.utc)

    async def steps(user):
        await user.should_see("Spectrum went down, but never all connections at once in the last 24 hours.")
        uptime, comparison = [t.rows for t in user.find(kind=ui.table).elements if t.rows and
                              ("Range" in t.rows[0] or "Measure" in t.rows[0])]
        if "Measure" in uptime[0]:
            uptime, comparison = comparison, uptime
        assert [(r["ISP"], r["Range"], r["Uptime"]) for r in uptime if r["Range"] == "30 days"] == [
            ("Google Fiber", "30 days", "100%"), ("Spectrum", "30 days", "99%")]
        assert comparison[0] == {"id": 0, "Measure": "Average latency", "Google Fiber": "6.0 ms", "Spectrum": "17.0 ms"}

    open_tab(monkeypatch, two_isps(now), two_isps(now), steps)


def test_the_comparison_follows_the_range(monkeypatch):
    now = datetime.now(timezone.utc)

    def both(minutes_ago, **spectrum):
        period = reading(minutes_ago, now=now)
        period["data"] |= reading(minutes_ago, now=now, wan="wan2", isp="Spectrum", **spectrum)["data"]
        return period

    day = 60 * 24
    five = payload(both(10, packetLoss=2), both(5, packetLoss=2))
    hourly = payload(both(day * 200, packetLoss=1), both(day * 60, downtime=60), both(day * 20, packetLoss=1),
                     both(day * 3, packetLoss=1), both(240))
    start = (now - timedelta(days=200)).astimezone()

    async def steps(user):
        [switch] = user.find(kind=ui.toggle).elements
        for hours, lossy, words in [
            (24, 2, "No connection went down in the last 24 hours."),
            (168, 1, "No connection went down in the last 7 days."),
            (720, 2, "No connection went down in the last 30 days."),
            (2160, 2, "Spectrum went down, but never all connections at once since "),
            (8760, 3, f"Spectrum went down, but never all connections at once since {start:%b %d, %Y}."),
        ]:
            switch.value = hours
            await asyncio.sleep(0.1)
            await user.should_see(words)
            [rows] = [t.rows for t in user.find(kind=ui.table).elements if t.rows and "Measure" in t.rows[0]]
            assert (rows[2]["Google Fiber"], rows[2]["Spectrum"]) == (0, lossy)
            assert rows[2]["Measure"].startswith("5-minute" if hours == 24 else "Hours")

    open_tab(monkeypatch, five, hourly, steps)


def test_a_full_long_range_is_named_and_a_short_history_gives_its_start():
    assert page._period(NOW - timedelta(days=90), 2160, NOW) == "in the last 90 days"
    assert page._period(NOW - timedelta(days=365), 8760, NOW) == "in the last year"
    assert page._period(NOW - timedelta(days=30), 2160, NOW).startswith("since Dec 01, 2026")


def test_one_connection_has_a_scorecard_but_no_comparison(monkeypatch):
    now = datetime.now(timezone.utc)

    async def steps(user):
        await user.should_see("Time without data is not counted as up or down.")
        await user.should_not_see("ISP comparison")

    data = payload(reading(60, now=now))
    open_tab(monkeypatch, data, data, steps)


def incident_rows(user):
    return [t.rows for t in user.find(kind=ui.table).elements if t.rows and "What" in t.rows[0]]


def test_the_incident_log_is_newest_first_and_counts_outages(monkeypatch):
    now = datetime.now(timezone.utc)
    five = payload(reading(200, now=now, downtime=90), reading(100, now=now, packetLoss=3), reading(5, now=now))

    async def steps(user):
        await user.should_see("1 outage, the latest on")
        [rows] = incident_rows(user)
        assert [(r["What"], r["Lasted"], r["Worst loss"]) for r in rows] == [
            ("Packet loss", "up to 5 min", "3%"), ("Outage", "1 min 30 s", "—")]

    open_tab(monkeypatch, five, {"data": []}, steps)


def test_a_new_outage_is_in_the_30_day_log_before_the_hour_is_published(monkeypatch):
    now = datetime.now(timezone.utc)

    async def steps(user):
        [switch] = user.find(kind=ui.toggle).elements
        switch.value = 720
        await asyncio.sleep(0.1)
        [rows] = incident_rows(user)
        assert [r["What"] for r in rows] == ["Outage"]

    open_tab(monkeypatch, payload(reading(10, now=now, downtime=90)), payload(reading(240, now=now)), steps)


def test_no_incidents_says_so(monkeypatch):
    async def steps(user):
        await user.should_see("No outages or packet loss in this range.")

    data = payload(reading(60, now=datetime.now(timezone.utc)))
    open_tab(monkeypatch, data, data, steps)


def test_older_saved_readings_add_a_90_day_row_and_say_when_history_starts(monkeypatch):
    now = datetime.now(timezone.utc)
    live = payload(reading(60, now=now))
    saved = isp_health.parse(payload(reading(60 * 24 * 40, now=now, downtime=3600), reading(60, now=now)))

    async def steps(user):
        await user.should_see("Time without data is not counted")
        [rows] = [t.rows for t in user.find(kind=ui.table).elements if t.rows and "Range" in t.rows[0]]
        assert [(r["Range"], r["Outages"]) for r in rows] == [
            ("24 hours", 0), ("7 days", 0), ("30 days", 0), ("90 days", 1)]
        [switch] = user.find(kind=ui.toggle).elements
        switch.value = 2160
        await asyncio.sleep(0.1)
        await user.should_see("Saved history starts")
        await user.should_see("Readings (1, last 30 days)")
        [incidents] = incident_rows(user)
        assert len(incidents) == 1

    open_tab(monkeypatch, live, live, steps, saved=saved)


def test_saved_readings_are_shown_when_the_hourly_call_fails(monkeypatch):
    now = datetime.now(timezone.utc)

    async def steps(user):
        await user.should_see("Ranges over 24 hours only have saved readings: slow down")

    open_tab(monkeypatch, payload(reading(5, now=now)), {"error": "slow down", "unsupported": False}, steps,
             saved=isp_health.parse(payload(reading(120, now=now))))
