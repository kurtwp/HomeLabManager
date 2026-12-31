"""The Reports dialog of the ISP Metrics tab."""

from datetime import datetime

from nicegui import run, ui

from app.database.db import get_session
from app.services import isp_reports as reports
from app.services.isp_health import describe_span, format_seconds
from app.services.permissions import admin_only, can_write

WORDS = {"weekly": "Week", "monthly": "Month"}
CARD = """
    <div class="col-12 q-py-sm" style="border-bottom:1px solid rgb(var(--line))">
        <div class="row justify-between"><span>{{ props.row.ISP }} on {{ props.row.Console }}</span>
            <span class="font-bold">{{ props.row.Uptime }}</span></div>
        <div class="text-xs text-gray-500">Before {{ props.row.Before }}. Outages {{ props.row.Outages }},
            downtime {{ props.row.Downtime }}. Latency {{ props.row.Latency }}. Loss hours {{ props.row['Loss hours'] }}.
            No data {{ props.row['No data'] }}.</div>
    </div>"""  # a table row on a phone


def _build(period: reports.Period) -> list[reports.Line]:
    with get_session() as session:
        return reports.build(session, period)


def _send(period: reports.Period) -> bool | None:
    with get_session() as session:
        return reports.send(session, period)


def open_reports(names: dict[str, str]) -> None:
    today = datetime.now().date()
    with get_session() as session:
        schedule = reports.get_schedule(session)
    periods = {kind: reports.recent(kind, today) for kind in reports.KINDS}

    def chosen() -> reports.Period:
        return periods[kind.value][period.value]

    async def show() -> None:
        wanted = chosen()
        lines = await run.io_bound(_build, wanted)
        if wanted != chosen():
            return  # another one was picked while this loaded
        content.clear()
        send.set_enabled(bool(lines) and can_write())
        with content:
            if not lines:
                ui.label("No saved readings for this period.").classes("text-gray-500 italic")
                return
            fields = ["Console", "ISP", "Uptime", "Before", "Outages", "Longest", "Downtime", "Latency", "Loss hours", "No data"]
            rows = [{
                "id": i, "Console": names.get(x.host_id) or f"{x.host_id[:12]}…", "ISP": x.isp,
                "Uptime": reports.percent(x.score.uptime), "Before": reports.percent(x.before),
                "Outages": len(x.score.outages), "Longest": format_seconds(x.score.longest),
                "Downtime": format_seconds(x.score.downtime),
                "Latency": "—" if x.latency is None else f"{x.latency:.1f} ms", "Loss hours": x.loss_hours,
                "No data": "none" if x.score.missing < 3600 else f"{int(x.score.missing // 3600)} h",
            } for i, x in enumerate(lines)]
            columns = [{"name": f, "label": f, "field": f, "align": "left"} for f in fields]
            table = ui.table(columns=columns, rows=rows,
                             row_key="id").classes("w-full").props('flat bordered dense :grid="Quasar.Screen.lt.md"')
            table.add_slot("item", CARD)
            ui.label("Before: uptime in the period before. Loss hours: hours with any packet loss.").classes(
                "text-xs text-gray-500")
            for x in lines:
                for outage in x.score.outages:
                    ui.label(f"{x.isp} on {names.get(x.host_id) or x.host_id[:12]} was down for "
                             f"{format_seconds(outage.downtime)}, "
                             f"{describe_span(outage.start, outage.end)}").classes("text-sm")

    async def change_kind() -> None:
        period.set_options({i: p.name for i, p in enumerate(periods[kind.value])}, value=0)
        await show()

    @admin_only
    async def send_now() -> None:
        send.disable()
        try:
            delivered = await run.io_bound(_send, chosen())
        finally:
            send.enable()
        ui.notify("Sent to your notification channels" if delivered else "Not delivered. See the history on the "
                  "Notifications page", type="positive" if delivered else "negative")

    @admin_only
    def save_schedule() -> None:
        with get_session() as session:
            reports.set_schedule(session, automatic.value, today)
        ui.notify("Saved", type="positive")

    with ui.dialog(value=True) as dialog, ui.card().classes("w-full max-w-5xl"):
        dialog.on("hide", dialog.delete)
        with ui.row().classes("w-full items-center justify-between"):
            ui.label("ISP reports").classes("text-xl font-semibold")
            ui.button(icon="close", on_click=dialog.close).props('flat round dense aria-label="Close"')
        with ui.row().classes("items-center gap-4"):
            kind = ui.toggle(WORDS, value="weekly", on_change=change_kind)
            period = ui.select({i: p.name for i, p in enumerate(periods["weekly"])}, value=0, label="Period",
                               on_change=show).classes("w-56")
            send = ui.button("Send now", icon="send", on_click=send_now).props("flat")
        content = ui.column().classes("w-full gap-1")
        ui.separator()
        automatic = ui.select(reports.SCHEDULES, value=schedule, label="Send automatically",
                              on_change=save_schedule).classes("w-56")
        automatic.set_enabled(can_write())
        ui.label("Weekly on Mondays and monthly on the 1st, from 08:00, to your notification channels.").classes(
            "text-xs text-gray-500")
    ui.timer(0.1, show, once=True)
