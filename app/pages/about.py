"""The version in the side menu and on the Settings page."""

from nicegui import run, ui

from app.services import version
from app.services.permissions import admin_only

RESTART = "Restart to finish updating"


def menu_version(admin: bool) -> None:
    with ui.column().classes("w-full gap-0 mt-auto px-3 py-2 text-xs"):
        ui.label(str(version.RUNNING)).classes("text-gray-500")
        if not admin:
            return
        if version.restart_needed():
            ui.label(RESTART).classes("text-orange")
        if tag := version.newer_release():
            ui.link(f"{tag} is available", version.release_url(tag), new_tab=True)


def about_card() -> None:
    @ui.refreshable
    def status() -> None:
        if version.restart_needed():
            ui.label(f"{RESTART}: the files on this server are newer than what is running.").classes(
                "text-sm text-orange")
        tag, checked = version.newer_release(), version.last_checked()
        if tag:
            with ui.row().classes("items-center gap-1 text-sm"):
                ui.label(f"{tag} is available.")
                ui.link("See what's new", version.release_url(tag), new_tab=True)
        elif checked:
            ui.label("No newer release.").classes("text-sm text-green")
        if checked:
            ui.label(f"Last checked {checked.astimezone():%a %b %d, %H:%M}.").classes("text-xs text-gray-500")

    @admin_only
    async def check() -> None:
        button.disable()
        try:
            await run.io_bound(version.check_for_update)
        except Exception as error:
            ui.notify(f"Couldn't check: {error}", type="negative")
        finally:
            button.enable()
        status.refresh()

    @admin_only
    async def switched(event) -> None:
        version.set_check_enabled(event.value)
        if event.value:
            await check()

    with ui.card().classes("w-full mt-4"):
        with ui.row().classes("items-center gap-2"):
            ui.icon("info").classes("text-xl text-primary")
            ui.label("Version").classes("text-lg font-semibold")
        ui.label(f"Running {version.RUNNING}").classes("font-medium")
        status()
        with ui.row().classes("items-center gap-4"):
            ui.switch("Check for updates every week", value=version.check_enabled(), on_change=switched)
            button = ui.button("Check now", icon="refresh", on_click=check).props("flat")
        ui.label("Asks GitHub for the latest release and sends nothing about your network. Nothing is installed. "
                 "These two apply at once, without Save.").classes("text-xs text-gray-500")
