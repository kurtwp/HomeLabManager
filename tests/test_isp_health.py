"""ISP metrics: fetching, reading and the ISP tab."""

import asyncio
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from nicegui import ui

from app.pages import isp_health as page
from app.pages import site_manager
from app.pages.theme import THEMES, TOKENS, paint_chart
from app.services import isp_health, site_manager_service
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

def open_tab(monkeypatch, five, hourly, steps, hosts=()):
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
        for hours in (168, 720):
            [switch] = user.find(kind=ui.toggle).elements
            switch.value = hours
            await asyncio.sleep(0.1)
            await user.should_see("Home")

    assert open_tab(monkeypatch, data, data, steps, hosts) == [False, False]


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
        await user.should_see("7 and 30 days are unavailable: slow down")

    open_tab(monkeypatch, payload(reading(5, now=now)), {"error": "slow down", "unsupported": False}, steps)


def test_a_console_without_recent_readings_says_so(monkeypatch):
    now = datetime.now(timezone.utc)

    async def steps(user):
        await user.should_see("No readings in this range.")

    open_tab(monkeypatch, payload(reading(60 * 72, now=now)), {"data": []}, steps)
