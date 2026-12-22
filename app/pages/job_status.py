"""Show background jobs on a page: a spinner while running, then the result."""

from types import SimpleNamespace

from nicegui import ui

from app.services import jobs
from app.services.permissions import can_write


def start_job(status, key: str, label: str, work) -> None:
    """Start ``work`` and show it straight away. Check permissions before calling."""
    if not jobs.start(key, label, work):
        ui.notify("That is already running", type="info")
    status.refresh(key)


def job_status(keys: list[str], on_done=None):
    """Status lines for these jobs. Returns the refreshable to pass to ``start_job``.

    ``on_done`` runs when a job this page saw running finishes.
    """
    running: set[str] = {k for k in keys if (job := jobs.get(k)) and job.state == "running"}
    opened: set[str] = set()  # jobs whose list of changes is showing

    @ui.refreshable
    def status():
        for key in keys:
            job = jobs.get(key)
            if not job:
                continue
            with ui.card().classes("w-full gap-1"):
                with ui.row().classes("w-full items-center gap-3").props("role=status"):
                    if job.state == "running":
                        ui.spinner(size="md")
                        ui.label(f"{job.label}. You can leave this page; the result will be here.")
                        continue
                    ok = job.state == "done"
                    ui.icon("check_circle" if ok else "error").classes(f"text-xl {'text-green' if ok else 'text-red'}")
                    ui.label(job.message).classes("flex-1 min-w-[14rem]")
                    if job.changes:
                        ui.button("Hide changes" if key in opened else "Show changes",
                                  on_click=lambda k=key: toggle(k)).props("flat dense no-caps")
                    if can_write():
                        ui.button(icon="close", on_click=lambda k=key: dismiss(k)) \
                            .props('flat round dense aria-label="Dismiss"')
                for line in job.details[:5]:
                    ui.label(line).classes("text-xs text-orange")
                if len(job.details) > 5:
                    ui.label(f"...and {len(job.details) - 5} more").classes("text-xs text-gray-500")
                if job.changes and key in opened:
                    _changes(job.changes)

    def toggle(key):
        opened.symmetric_difference_update({key})
        status.refresh()

    def dismiss(key):
        jobs.dismiss(key)
        status.refresh()

    def poll():
        now = {k for k in keys if (job := jobs.get(k)) and job.state == "running"}
        ended = running - now
        started = now - running
        running.clear()
        running.update(now)
        if ended or started:
            status.refresh()
            if ended and on_done:
                on_done()

    def refresh(key):
        running.add(key)  # so a job that ends before the next poll is still noticed
        status.refresh()

    with ui.column().classes("w-full gap-2"):
        status()
    ui.timer(1.0, poll)

    return SimpleNamespace(refresh=refresh)


def _changes(changes: list[dict]) -> None:
    with ui.element("div").classes("w-full overflow-auto max-h-80"):
        with ui.element("table").classes("data-table"):
            for change in changes:
                with ui.element("tr"):
                    with ui.element("td"):
                        ui.link(change["address"], f"/ips/{change['ip_id']}").classes("font-mono")
                    with ui.element("td"):
                        ui.label(change["what"])
    ui.button("Reload page to update the tables", icon="refresh", on_click=ui.navigate.reload) \
        .props("flat dense no-caps")
