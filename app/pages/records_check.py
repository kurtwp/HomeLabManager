"""Records vs. network: the differences, each with a one-click fix."""

from nicegui import ui

from app.database.db import get_session
from app.pages.layout import page_layout
from app.services import drift_service as drift
from app.services.permissions import admin_only, can_write

# kind: (label, colour, fix button)
_KINDS = {
    "mac": ("Different device", "text-red", "Update MAC"),
    "moved": ("Moved", "text-purple", "Follow it"),
    "pool": ("In DHCP range", "text-orange", None),
    "quiet": ("Gone quiet", "text-orange", "Mark inactive"),
    "name": ("Name differs", "text-purple", "Rename"),
    "new": ("New arrival", "text-blue", None),
}


def _tile(number: str, label: str, colour: str):
    with ui.card().classes("flex-1 min-w-[180px] gap-0"):
        ui.label(number).classes(f"text-3xl font-bold {colour}")
        ui.label(label).classes("text-sm text-gray-500")


def render_records_check():
    page_layout()
    writer = can_write()

    with ui.column().classes("page-container w-full gap-4"):
        with ui.column().classes("gap-0"):
            ui.label("Records vs. network").classes("text-3xl font-bold")
            ui.label("What you wrote down, checked against what scans and UniFi find.") \
                .classes("text-sm text-gray-500")

        @admin_only
        def fix(finding):
            try:
                with get_session() as session:
                    drift.apply_fix(session, finding)
                ui.notify(f"{finding.address} updated", type="positive")
            except drift.FixError as error:
                ui.notify(str(error), type="warning")
            content.refresh()

        @admin_only
        def ignore(finding):
            with get_session() as session:
                drift.ignore(session, finding)
            content.refresh()

        @ui.refreshable
        def content():
            with get_session() as session:
                report = drift.find_drift(session)
            findings = report["findings"]

            if not report["has_observations"]:
                with ui.card().classes("w-full"):
                    ui.label("Nothing to compare yet. Scan a network or run a UniFi sync, "
                             "then come back.")
            elif report["checked"]:
                counts = {kind: sum(f.kind == kind for f in findings) for kind in _KINDS}
                percent = report["matched"] * 100 // report["checked"]
                with ui.row().classes("w-full gap-3"):
                    _tile(f"{percent}%", f"of {report['checked']} checked records are in order", "text-green")
                    _tile(str(counts["new"]), "new arrivals to review", "text-blue")
                    _tile(str(counts["quiet"]), "gone quiet", "text-orange")
                    _tile(str(counts["mac"] + counts["moved"] + counts["name"]),
                          "disagree with the network", "text-red")
            else:
                ui.label("No network has been checked in the last 7 days, so records "
                         "can't be compared. Run a scan or a UniFi sync.").classes("text-sm text-orange")

            with ui.card().classes("w-full"):
                if not findings:
                    ui.label("No differences to show.").classes("text-gray-500")
                    return
                with ui.element("div").classes("w-full overflow-x-auto"):
                    with ui.element("table").classes("data-table"):
                        with ui.element("tr"):
                            for heading in ("Problem", "Address", "Your record says", "The network says", ""):
                                with ui.element("th"):
                                    ui.label(heading)
                        for finding in findings:
                            _row(finding)
            if writer:
                ui.label("Nothing changes until you press a button. Fixes are written to History.") \
                    .classes("text-xs text-gray-500")

        def _row(finding):
            label, colour, action = _KINDS[finding.kind]
            with ui.element("tr"):
                with ui.element("td"):
                    ui.label(label).classes(f"font-semibold whitespace-nowrap {colour}")
                with ui.element("td"):
                    ui.link(finding.address, f"/ips/{finding.ip_id}").classes("font-mono")
                with ui.element("td"):
                    ui.label(finding.record)
                with ui.element("td"):
                    ui.label(finding.network)
                with ui.element("td"):
                    if not writer:
                        return
                    with ui.row().classes("gap-1 justify-end no-wrap"):
                        ui.button("Keep" if finding.kind == "new" else "Ignore",
                                  on_click=lambda f=finding: ignore(f)).props("flat dense no-caps")
                        if action:
                            ui.button(action, on_click=lambda f=finding: fix(f)) \
                                .props("unelevated dense no-caps color=primary").classes("px-3")

        content()
