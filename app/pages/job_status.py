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


def job_status(keys: list[str], on_done=None, reload_button: bool = False):
    """Status lines for these jobs. Returns the refreshable to pass to ``start_job``.

    ``on_done`` runs when a job this page saw running finishes. ``reload_button``
    offers a reload instead, for pages where a reload could lose typed text.
    """
    running: set[str] = {k for k in keys if (job := jobs.get(k)) and job.state == "running"}
    finished_here: set[str] = set()

    @ui.refreshable
    def status():
        for key in keys:
            job = jobs.get(key)
            if not job:
                continue
            with ui.card().classes("w-full gap-1"):
                with ui.row().classes("w-full items-center gap-3 no-wrap").props("role=status"):
                    if job.state == "running":
                        ui.spinner(size="md")
                        ui.label(f"{job.label}. You can leave this page; the result will be here.")
                        continue
                    ok = job.state == "done"
                    ui.icon("check_circle" if ok else "error").classes(f"text-xl {'text-green' if ok else 'text-red'}")
                    ui.label(job.message).classes("flex-1")
                    if reload_button and key in finished_here:
                        ui.button("Show changes", on_click=ui.navigate.reload).props("flat dense no-caps")
                    if can_write():
                        ui.button(icon="close", on_click=lambda k=key: dismiss(k)) \
                            .props('flat round dense aria-label="Dismiss"')
                for line in job.details[:5]:
                    ui.label(line).classes("text-xs text-orange")
                if len(job.details) > 5:
                    ui.label(f"...and {len(job.details) - 5} more").classes("text-xs text-gray-500")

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
            finished_here.update(ended)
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
