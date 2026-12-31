"""The ISP Metrics tab of Site Manager: how each internet connection has been doing."""

import asyncio
from datetime import datetime, timedelta, timezone
from html import escape

from nicegui import run, ui

from app.pages.isp_report_dialog import open_reports
from app.pages.theme import chart
from app.services.isp_health import (
    Console, Incident, Point, Reading, Wan, combine, describe_span, describe_time, down_together,
    find_incidents, format_seconds, log_readings, merge, parse, score, strip, thin, trouble_by_hour, within,
)
from app.services.isp_history import saved_consoles
from app.services.isp_reports import as_csv
from app.services.site_manager_service import fetch_devices, fetch_hosts, fetch_isp_metrics

RANGES = {24: "24 hours", 168: "7 days", 720: "30 days", 2160: "90 days", 8760: "1 year"}
CELL_MINUTES = {24: 15, 168: 60, 720: 240, 2160: 720, 8760: 2880}
LINE_MINUTES = {24: 5, 168: 60, 720: 60, 2160: 360, 8760: 1440}  # one latency point per this long
STATES = {  # state: (number on the chart, words, theme colour)
    "missing": (0, "No data", "raised"),
    "clear": (1, "Clear", "ok"),
    "loss": (2, "Packet loss", "warn"),
    "down": (3, "Down", "bad"),
}
WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
HISTORY_ROWS = 50
INCIDENT_ROWS = 10
WHAT = """<span v-if="props.row.What === 'Outage'" class="text-red font-bold">
    <q-icon name="cloud_off" class="q-mr-xs" />{{ props.row.What }}</span>
    <span v-else>{{ props.row.What }}</span>"""  # an incident table cell, where outages stand out
LEGEND = {  # small enough for all four states to fit on a phone
    "type": "piecewise", "dimension": 2, "orient": "horizontal", "top": 0, "left": 0, "padding": 0,
    "itemWidth": 12, "itemHeight": 12, "itemGap": 5, "textGap": 3, "selectedMode": False,
}


def _local(time: datetime) -> str:
    """Server time without an offset, which ECharts then shows as it is."""
    return time.astimezone().strftime("%Y-%m-%dT%H:%M:%S")


# --- Chart options ---

def line_data(points: list[Point], attribute: str, step_minutes: int) -> list:
    """[time, value] pairs, with an empty value where readings are missing."""
    data, previous = [], None
    for point in points:
        if previous and point.time - previous > timedelta(minutes=step_minutes * 1.5):
            data.append([_local(previous + timedelta(minutes=step_minutes)), None])
        data.append([_local(point.time), getattr(point, attribute)])
        previous = point.time
    return data


def latency_options(wans: list[Wan], colours: dict[str, str], hours: int, step_minutes: int, now: datetime) -> dict:
    series = []
    for wan in wans:
        for attribute, suffix, width, opacity in (("latency", "average", 2, 1), ("max_latency", "highest", 1, 0.5)):
            series.append({
                "type": "line", "name": wan.label, "token": colours[wan.label], "showSymbol": False,
                "data": line_data(wan.points, attribute, step_minutes),
                "lineStyle": {"width": width, "opacity": opacity},
                "tooltip": {":valueFormatter": f"v => v == null ? '—' : v + ' ms {suffix}'"},
            })
    return {
        "legend": {"top": 0, "left": 0, "icon": "roundRect", "itemHeight": 4},
        "tooltip": {"trigger": "axis"},
        "grid": {"left": 48, "right": 16, "top": 40, "bottom": 28},
        "xAxis": {"type": "time", "min": _local(now - timedelta(hours=hours)), "max": _local(now),
                  "splitLine": {"show": False}},
        "yAxis": {"type": "value", "min": 0, "axisLabel": {"formatter": "{value} ms"}},
        "series": series,
    }


def strip_options(wans: list[Wan], hours: int, cell_minutes: int, now: datetime) -> dict:
    data, times = [], []
    for row, wan in enumerate(wans):
        cells = strip(wan.points, hours, cell_minutes, now)
        times = [describe_time(c.start) for c in cells]
        for column, cell in enumerate(cells):
            number, words, _ = STATES[cell.state]
            if cell.loss:
                words += f", up to {cell.loss}% loss"
            if cell.downtime:
                words += f", {format_seconds(cell.downtime)} without internet"
            data.append({"value": [column, row, number, f"{escape(wan.label)}<br>{times[column]}<br>{words}"]})
    return {
        "tooltip": {":formatter": "p => p.value[3]"},
        "grid": {"left": 130, "right": 16, "top": 32, "bottom": 28},
        "xAxis": {"type": "category", "data": times, "axisTick": {"show": False}},
        "yAxis": {"type": "category", "data": [w.label for w in wans], "inverse": True,
                  # Lines between the rows, not borders: on a phone a border would cover the whole cell.
                  "z": 3, "splitLine": {"show": True, "lineStyle": {"width": 2}},
                  "axisTick": {"show": False}, "axisLabel": {"width": 115, "overflow": "truncate"}},
        "visualMap": {
            **LEGEND,
            "pieces": [{"value": n, "label": words, "token": token} for n, words, token in STATES.values()],
        },
        "series": [{"type": "heatmap", "data": data}],
    }


def hour_options(points: list[Point]) -> dict:
    data = []
    for (day, hour), counts in trouble_by_hour(points).items():
        lines = [f"{WEEKDAYS[day]} {hour:02}:00"]
        lines += [f"{STATES[state][1]}: {counts[state]}×" for state in ("down", "loss") if counts[state]]
        data.append({"value": [hour, day, STATES["down" if counts["down"] else "loss"][0], "<br>".join(lines)]})
    return {
        "tooltip": {":formatter": "p => p.value[3]"},
        "grid": {"left": 48, "right": 16, "top": 32, "bottom": 28},
        "xAxis": {"type": "category", "data": [f"{h:02}" for h in range(24)], "splitArea": {"show": False},
                  "splitLine": {"show": True}, "axisTick": {"show": False}},
        "yAxis": {"type": "category", "data": WEEKDAYS, "inverse": True, "splitLine": {"show": True},
                  "axisTick": {"show": False}},
        "visualMap": {
            **LEGEND,
            "pieces": [{"value": n, "label": words, "token": token}
                       for n, words, token in (STATES["loss"], STATES["down"])],
        },
        "series": [{"type": "heatmap", "data": data, "itemStyle": {"borderWidth": 1}}],
    }


# --- Page ---

def _tile(icon: str, colour: str, value: str, label: str) -> None:
    with ui.column().classes("items-center gap-0"):
        ui.icon(icon).classes(f"text-2xl text-{colour}")
        ui.label(value).classes("font-bold")
        ui.label(label).classes("text-xs text-gray-500")


def _mbps(kbps: float | None) -> str:
    return f"{kbps // 1000:g} Mbps" if kbps else "—"


def _unit(value: float | None, unit: str) -> str:
    return "—" if value is None else f"{value:g}{unit}"


def _latest(wan: Wan) -> None:
    point = wan.points[-1]
    uptime, loss = point.uptime, point.loss
    up_colour = "gray" if uptime is None else "green" if uptime >= 99 else "orange" if uptime >= 95 else "red"
    loss_colour = "gray" if loss is None else "green" if loss == 0 else "orange" if loss < 2 else "red"
    ui.label(wan.label).classes("text-md font-semibold mt-2")
    with ui.row().classes("gap-6 flex-wrap"):
        _tile("speed", "green", _unit(point.latency, " ms"), "Latency")
        _tile("download", "blue", _mbps(point.download_kbps), "Plan download")
        _tile("upload", "orange", _mbps(point.upload_kbps), "Plan upload")
        _tile("check_circle", up_colour, _unit(uptime, "%"), "Uptime")
        _tile("error_outline", loss_colour, _unit(loss, "%"), "Packet Loss")
        _tile("timer_off", "gray", format_seconds(point.downtime), "Downtime")
    ui.label(f"Latest reading: {describe_time(point.time)}. Plan speeds are what UniFi has on file, not a speed test.").classes("text-xs text-gray-400")


def _history(wans: list[Wan], cut: bool) -> None:
    readings = sorted(((p, w) for w in wans for p in w.points), key=lambda r: r[0].time, reverse=True)
    names = ["Time", "ISP", "Latency", "Highest", "Packet loss", "Downtime", "Uptime"]
    columns = [{"name": n, "label": n, "field": n, "align": "left" if n in ("Time", "ISP") else "right"} for n in names]
    rows = [{
        "id": i, "Time": describe_time(p.time), "ISP": w.label, "Latency": _unit(p.latency, " ms"),
        "Highest": _unit(p.max_latency, " ms"), "Packet loss": _unit(p.loss, "%"),
        "Downtime": format_seconds(p.downtime), "Uptime": _unit(p.uptime, "%"),
    } for i, (p, w) in enumerate(readings)]
    with ui.expansion(f"Readings ({len(rows)}{', last 30 days' if cut else ''})", icon="history").classes("w-full mt-2"):
        ui.table(columns=columns, rows=rows, row_key="id", pagination=HISTORY_ROWS).classes(
            "w-full").props("flat bordered dense")


def _table(names: list[str], rows: list[dict], left: tuple[str, ...], per_page: int | None = None) -> ui.table:
    columns = [{"name": n, "label": n, "field": n, "align": "left" if n in left else "right"} for n in names]
    return ui.table(columns=columns, rows=[{"id": i, **row} for i, row in enumerate(rows)], row_key="id",
                    pagination=per_page if per_page and len(rows) > per_page else None).classes(
        "w-full").props("flat bordered dense wrap-cells")


def _missing(seconds: float) -> str:
    """Time without data. The newest reading is always a few minutes old, so ignore under an hour."""
    if seconds >= 48 * 3600:
        return f"{int(seconds // 86400)} days"
    return "none" if seconds < 3600 else f"{int(seconds // 3600)} h"


def _scorecard(recent: Console | None, month: Console | None, now: datetime) -> None:
    """Uptime for each connection. Shows every range, so the range switch doesn't change it."""
    five = {w.key: w for w in recent.wans} if recent else {}
    hourly = {w.key: w for w in month.wans} if month else {}
    rows = []
    for key in sorted({*five, *hourly}):
        label = (hourly.get(key) or five[key]).label
        day = [Reading(p, 5) for p in five[key].points] if key in five else []
        long = combine(hourly[key].points, five[key].points if key in five else []) \
            if key in hourly else []
        shorter = 0
        for hours, words in RANGES.items():
            if hours > 720 and not (long and long[0].point.time < now - timedelta(hours=shorter)):
                break  # would only repeat the range before it
            shorter = hours
            readings = day if hours == 24 else long
            if not readings:
                continue
            result = score(readings, hours, now)
            rows.append({
                "ISP": label, "Range": words, "Uptime": "—" if result.uptime is None else f"{result.uptime:g}%", "Outages": len(result.outages),
                "Longest": format_seconds(result.longest), "Downtime": format_seconds(result.downtime),
                "No data": _missing(result.missing),
            })
    if not rows:
        return
    _heading("Uptime", "Time without data is not counted as up or down.")
    _table(["ISP", "Range", "Uptime", "Outages", "Longest", "Downtime", "No data"], rows, ("ISP", "Range"))


def _period(oldest: datetime, hours: int, now: datetime) -> str:
    """The time the readings really cover: a long range is not full until enough history is saved."""
    if hours > 720 and oldest > now - timedelta(hours=hours - 24):
        return f"since {oldest.astimezone():%b %d, %Y}"
    return f"in the last {RANGES[hours].removeprefix('1 ')}"


def _comparison(wans: list[Wan], recent: Console | None, hours: int, now: datetime) -> None:
    """How the connections compare over the chosen range. ``wans`` holds the readings in it."""
    if len(wans) < 2:
        return
    five = {w.key: within(w.points, hours, now) for w in recent.wans} if recent else {}
    connections = {}
    lossy = "5-minute readings with packet loss" if hours == 24 else "Hours with packet loss"
    measures = {"Average latency": {}, "Highest latency": {}, lossy: {}}
    for wan in wans:
        connections[wan.label] = [Reading(p, 5) for p in wan.points] if hours == 24 \
            else combine(wan.points, five.get(wan.key, []))
        averages = [p.latency for p in wan.points if p.latency is not None]
        highest = [p.max_latency for p in wan.points if p.max_latency is not None]
        measures["Average latency"][wan.label] = f"{sum(averages) / len(averages):.1f} ms" if averages else "—"
        measures["Highest latency"][wan.label] = _unit(max(highest, default=None), " ms")
        measures[lossy][wan.label] = sum(bool(p.loss) for p in wan.points)
    period = _period(min(w.points[0].time for w in wans), hours, now)
    words = period.removeprefix("in the ")
    note = " Hourly readings, used for the longer ranges, average short packet loss away." if hours == 24 else ""
    _heading("ISP comparison", f"{words[0].upper()}{words[1:]}.{note}")
    _table(["Measure", *connections], [{"Measure": name, **values} for name, values in measures.items()], ("Measure",))
    ui.label(_together(connections, period)).classes("text-sm mt-2")


def _together(connections: dict[str, list[Reading]], period: str) -> str:
    down = [label for label, readings in connections.items() if any(r.point.downtime for r in readings)]
    if not down:
        return f"No connection went down {period}."
    together = down_together(list(connections.values()))
    if together:
        return (f"All connections had downtime in the same reading {together}× {period}. "
                "Readings can't show whether it was at the same minute.")
    return f"{' and '.join(down)} went down, but never all connections at once {period}."


def _incidents(wans: list[Wan], recent: Console | None, hours: int, now: datetime) -> None:
    """Every outage and packet loss in the range, newest first."""
    five = {w.key: within(w.points, hours, now) for w in recent.wans} if recent else {}
    found: list[tuple[Incident, str]] = []
    for wan in wans:
        readings = [Reading(p, 5) for p in wan.points] if hours == 24 else log_readings(wan.points, five.get(wan.key, []))
        found += [(incident, wan.label) for incident in find_incidents(readings)]
    found.sort(key=lambda f: f[0].start, reverse=True)

    detail = "5-minute" if hours == 24 else "hourly"
    _heading("Incidents", f"From {detail} readings, so the times are to the nearest {'5 minutes' if hours == 24 else 'hour'}.")
    if not found:
        ui.label("No outages or packet loss in this range.").classes("text-sm text-green")
        return
    outages = [incident for incident, _ in found if incident.state == "down"]
    summary = "No outages."
    if outages:
        summary = f"{len(outages)} outage{'s' if len(outages) > 1 else ''}, the latest on {describe_time(outages[0].start)}."
    if losses := len(found) - len(outages):
        summary += f" Packet loss {losses}×."
    ui.label(summary).classes("text-sm")
    rows = [{
        "When": describe_span(incident.start, incident.end), "ISP": label, "What": "Outage" if incident.state == "down" else "Packet loss",
        "Lasted": format_seconds(incident.downtime) if incident.state == "down"
        else f"up to {_length(incident.end - incident.start)}",
        "Worst loss": f"{incident.loss}%" if incident.loss else "—",
    } for incident, label in found]
    table = _table(["When", "ISP", "What", "Lasted", "Worst loss"], rows, ("When", "ISP", "What"), INCIDENT_ROWS)
    table.props(':grid="Quasar.Screen.lt.sm"')  # cards on a phone, where five columns don't fit
    table.add_slot("body-cell-What", f'<q-td :props="props">{WHAT}</q-td>')
    table.add_slot("item", f"""
        <div class="col-12 q-py-sm" style="border-bottom:1px solid rgb(var(--line))">
            <div class="row justify-between"><span>{{{{ props.row.When }}}}</span>{WHAT}</div>
            <div class="text-xs text-gray-500">{{{{ props.row.ISP }}}}, {{{{ props.row.Lasted }}}}<span
                v-if="props.row['Worst loss'] !== '—'">, worst loss {{{{ props.row['Worst loss'] }}}}</span></div>
        </div>""")


def _length(span: timedelta) -> str:
    hours, minutes = divmod(int(span.total_seconds()) // 60, 60)
    return " ".join([f"{hours} h"] * bool(hours) + [f"{minutes} min"] * bool(minutes))


def _heading(text: str, note: str = "") -> None:
    ui.label(text).classes("font-semibold mt-4")
    if note:
        ui.label(note).classes("text-xs text-gray-500")


async def _version_advice() -> None:
    ui.separator().classes("my-3")
    ui.label("Version Requirements:").classes("text-sm font-semibold")
    ui.label("• UniFi Network Application: 8.3.32 or newer").classes("text-sm")
    ui.label("• UniFi Site Manager: 3.44.1 or newer").classes("text-sm")
    ui.separator().classes("my-3")
    ui.label("Your Current Versions:").classes("text-sm font-semibold")
    try:
        hosts = await run.io_bound(fetch_hosts)
        devices, _ = await run.io_bound(fetch_devices)
    except Exception:
        ui.label("• Could not fetch host versions").classes("text-sm text-gray-400")
        return
    for host in hosts:
        state = host.get("reportedState") or {}
        name = state.get("hostname") or host.get("id", "Unknown")
        network = next((c.get("version") for c in state.get("controllers") or [] if c.get("name") == "network"), None)
        update = state.get("firmwareUpdate")
        system = update.get("currentVersion") if isinstance(update, dict) else None
        system = system or next(
            (d.get("version") for d in devices if d.get("_hostName") == name and d.get("isConsole")), None)
        ui.label(f"• {name}: Network App {network or 'Unknown'}, UniFi OS {system or 'Unknown'}").classes(
            "text-sm font-mono")


async def _host_names() -> dict[str, str]:
    try:
        hosts = await run.io_bound(fetch_hosts)
    except Exception:
        return {}  # the charts are still useful without names
    return {h.get("id"): (h.get("reportedState") or {}).get("hostname") for h in hosts}


def _console(name: str, console: Console, recent: Console | None, month: Console | None,
             colours: dict[str, str], hours: int, now: datetime) -> None:
    """One console's card. ``console`` holds the readings the chosen range is drawn from."""
    wans = [Wan(w.key, w.label, kept) for w in console.wans if (kept := within(w.points, hours, now))]
    with ui.card().classes("w-full mt-3"):
        ui.label(name).classes("text-xl font-semibold")
        for wan in (recent or console).wans:
            _latest(wan)
        _scorecard(recent, month, now)
        _comparison(wans, recent, hours, now)
        if not wans:
            ui.label("No readings in this range.").classes("text-gray-500 mt-2")
            return
        newest = max(w.points[-1].time for w in wans)
        oldest = min(w.points[0].time for w in wans)
        if hours > 720 and oldest > now - timedelta(hours=hours - 24):
            ui.label(f"Saved history starts {oldest.astimezone():%b %d, %Y}, so this range is still filling up.").classes(
                "text-sm mt-4")
        step = LINE_MINUTES[hours]
        each = {360: " One point per 6 hours.", 1440: " One point per day."}.get(step, "")
        _heading("Latency", f"Thick line: average. Thin line: highest.{each} Readings up to {describe_time(newest)}.")
        lines = [Wan(w.key, w.label, thin(w.points, step)) for w in wans] if each else wans
        chart(latency_options(lines, colours, hours, step, now)).classes("w-full h-64")
        _heading("Packet loss and downtime")
        chart(strip_options(wans, hours, CELL_MINUTES[hours], now)).classes("w-full").style(
            f"height:{70 + 34 * len(wans)}px")
        _incidents(wans, recent, hours, now)

        for wan in month.wans if month else []:
            points = within(wan.points, 720, now)
            if not points:
                continue
            _heading(f"When {wan.label} has trouble", "Hours with packet loss or downtime over the last 30 days.")
            if trouble_by_hour(points):
                chart(hour_options(points)).classes("w-full h-64")
            else:
                ui.label("None in the last 30 days.").classes("text-sm text-green")
        _history([Wan(w.key, w.label, within(w.points, 720, now)) for w in wans] if hours > 720 else wans, hours > 720)


def render_isp_health():
    """Build the tab. Returns a function that loads it the first time it is called."""
    state = {"started": False, "five": [], "hourly": [], "names": {}, "hourly_error": ""}

    with ui.row().classes("items-center gap-4"):
        switch = ui.toggle(RANGES, value=24, on_change=lambda: draw()).props('padding="xs sm"')  # five fit on a phone
        refresh = ui.button("Refresh", icon="refresh", on_click=lambda: load()).props("flat")
        ui.button("Reports", icon="summarize", on_click=lambda: open_reports(state["names"])).props("flat")
        export = ui.button("Download CSV", icon="download", on_click=lambda: download()).props("flat")
        export.disable()
    container = ui.column().classes("w-full")

    async def download() -> None:
        hours = switch.value
        consoles = state["five"] if hours == 24 else state["hourly"]
        since = datetime.now(timezone.utc) - timedelta(hours=hours)
        text = await run.io_bound(as_csv, consoles, state["names"], since)
        words = RANGES[hours].replace(" ", "-")
        ui.download.content(text.encode("utf-8-sig"), f"isp-readings-{words}-{datetime.now():%Y-%m-%d}.csv", "text/csv")

    def draw() -> None:
        five, hourly = state["five"], state["hourly"]
        if not five and not hourly:
            return  # nothing loaded yet, or the reason is already on the page
        container.clear()
        recent = {c.host_id: c for c in five}
        month = {c.host_id: c for c in hourly}
        labels = dict.fromkeys(w.label for c in five + hourly for w in c.wans)
        colours = {label: f"series{i + 1}" if i < 4 else "muted" for i, label in enumerate(labels)}
        now = datetime.now(timezone.utc)
        source = recent if switch.value == 24 else month
        with container:
            if state["hourly_error"]:
                words = "Ranges over 24 hours only have saved readings" if hourly else "Ranges over 24 hours are unavailable"
                ui.label(f"{words}: {state['hourly_error']}").classes("text-orange")
            for host in dict.fromkeys([*recent, *month]):
                _console(state["names"].get(host) or f"{host[:20]}…", source.get(host) or Console(host, []),
                         recent.get(host), month.get(host), colours, switch.value, now)

    async def load() -> None:
        state["started"] = True
        refresh.disable()
        export.disable()
        container.clear()
        with container, ui.row().classes("items-center gap-3"):
            ui.spinner(size="lg")
            ui.label("Loading ISP metrics...").classes("text-sm text-gray-500")
        state.update(five=[], hourly=[], hourly_error="")  # so the switch can't draw over the spinner
        try:
            five, hourly, names, saved = await asyncio.gather(
                run.io_bound(fetch_isp_metrics, "5m"), run.io_bound(fetch_isp_metrics, "1h"), _host_names(),
                run.io_bound(saved_consoles))
            container.clear()
            with container:
                if five and "error" in five:
                    with ui.card().classes("w-full"):
                        ui.label("ISP Metrics Unavailable").classes("text-lg font-semibold")
                        ui.label(five["error"]).classes("text-sm text-gray-500")
                        if five.get("unsupported"):
                            await _version_advice()
                    return
                state.update(five=parse(five), hourly=merge(saved, parse(hourly)), names=names, hourly_error=hourly.get("error", ""))
                if not state["five"] and not state["hourly"]:
                    ui.label("No ISP metrics available.").classes("text-gray-500")
                export.set_enabled(bool(state["five"] or state["hourly"]))
            draw()
        except Exception as e:
            container.clear()
            with container:
                ui.label(f"❌ Error: {e}").classes("text-red")
        finally:
            refresh.enable()

    async def load_once() -> None:
        if not state["started"]:
            await load()

    return load_once
