"""One day of a monitor's results, from the database or the archive."""

from datetime import date, datetime, timedelta, timezone

from nicegui import run, ui

from app.database.db import get_session
from app.models.uptime_monitor import MonitoredHost
from app.pages.theme import chart
from app.services.ping_archive import Row, first_day, results_on


def _local(time: datetime) -> datetime:
    return time.replace(tzinfo=timezone.utc).astimezone()


def failures(rows: list[Row]) -> list[tuple[datetime, datetime, int]]:
    """Back-to-back failed checks: first one, when it answered again (or the last one), how many."""
    found = []
    for index, (time, _, is_up, _) in enumerate(rows):
        if is_up:
            continue
        end = rows[index + 1][0] if index + 1 < len(rows) else time
        if index and not rows[index - 1][2]:
            start, _, count = found.pop()
            found.append((start, end, count + 1))
        else:
            found.append((time, end, 1))
    return found


def _options(rows: list[Row], day: date) -> dict:
    stamp = lambda time: _local(time).strftime("%Y-%m-%dT%H:%M:%S")  # noqa: E731
    return {
        "tooltip": {"trigger": "axis"},
        "grid": {"left": 56, "right": 16, "top": 16, "bottom": 28},
        "xAxis": {"type": "time", "min": f"{day}T00:00:00", "max": f"{day + timedelta(days=1)}T00:00:00",
                  "splitLine": {"show": False}},
        "yAxis": {"type": "value", "min": 0, "axisLabel": {"formatter": "{value} ms"}},
        "series": [{
            "type": "line", "name": "Response time", "token": "series1", "showSymbol": False,
            "data": [[stamp(time), latency if is_up else None] for time, _, is_up, latency in rows],
            "tooltip": {":valueFormatter": "v => v == null ? 'No answer' : v + ' ms'"},
            "markArea": {"silent": True, "itemStyle": {"color": "rgba(239, 68, 68, 0.3)"},
                         "data": [[{"xAxis": stamp(a)}, {"xAxis": stamp(b)}] for a, b, _ in failures(rows)]},
        }],
    }


def _load(host_id: int, day: date) -> list[Row]:
    with get_session() as session:
        return results_on(session, session.get(MonitoredHost, host_id), day)


def render_ping_history(host_id: int) -> None:
    today = datetime.now().date()
    with get_session() as session:
        first = min(first_day(session, session.get(MonitoredHost, host_id)), today)

    async def show() -> None:
        try:
            day = date.fromisoformat(picker.value or "")
        except ValueError:
            return
        back.set_enabled(day > first)
        forward.set_enabled(day < today)
        problem, rows = "", []
        try:
            rows = await run.io_bound(_load, host_id, day)
        except Exception as error:
            problem = f"The archive for this day can't be read: {error}"
        if picker.value != day.isoformat():
            return  # another day was picked while this one loaded
        content.clear()
        with content:
            if problem or not rows:
                ui.label(problem or "No results for this day.").classes("text-red" if problem else "text-gray-500 italic")
                return
            failed = failures(rows)
            times = [latency for _, _, is_up, latency in rows if is_up and latency is not None]
            missed = sum(count for _, _, count in failed)
            uptime = int((len(rows) - missed) / len(rows) * 10000) / 100  # rounded down
            summary = f"{uptime:g}% uptime, {len(rows):,} checks, {missed:,} failed."
            if times:
                summary += f" Average {sum(times) / len(times):.1f} ms, highest {max(times):.1f} ms."
            ui.label(summary).classes("text-sm")
            chart(_options(rows, day)).classes("w-full h-64")
            if failed:
                ui.label("Failed checks").classes("font-semibold mt-2")
                ui.table(
                    columns=[{"name": n, "label": n, "field": n, "align": "left"} for n in ("From", "Until", "Checks")],
                    rows=[{"id": i, "From": f"{_local(a):%H:%M:%S}", "Until": f"{_local(b):%H:%M:%S}", "Checks": n}
                          for i, (a, b, n) in enumerate(failed)],
                    row_key="id", pagination=10 if len(failed) > 10 else None,
                ).classes("w-full").props("flat bordered dense")

    def move(days: int) -> None:
        picker.value = str(date.fromisoformat(picker.value or str(today)) + timedelta(days=days))

    with ui.card().classes("w-full mt-4"):
        ui.label("History").classes("text-lg font-semibold")
        ui.label(f"One day at a time, back to {first:%b %d, %Y}. Older days come from the archive.").classes(
            "text-xs text-gray-500")
        with ui.row().classes("items-center gap-1"):
            back = ui.button(icon="chevron_left", on_click=lambda: move(-1)).props(
                'flat round dense aria-label="Day before"')
            picker = ui.input("Day", value=str(today), on_change=show).props(
                f"type=date min={first} max={today} stack-label")
            forward = ui.button(icon="chevron_right", on_click=lambda: move(1)).props(
                'flat round dense aria-label="Day after"')
        content = ui.column().classes("w-full")
    ui.timer(0.1, show, once=True)
