"""Small building blocks shared by the redesigned pages."""

from nicegui import app, ui


def tag_chip(tag):
    """A tag in its own colour."""
    ui.label(tag.name).classes("text-[11px] font-medium px-2 py-0.5 rounded-full") \
        .style(f"background:{tag.color}20; color:{tag.color}; border:1px solid {tag.color}60")


def bar_colour(percent: float) -> str:
    return "bg-bad" if percent >= 85 else "bg-warn" if percent >= 60 else "bg-brand"


def bar(percent: float, label: str):
    """A utilization bar that turns amber, then red, as a range fills up."""
    colour = bar_colour(percent)
    with ui.element("div").classes("usage-bar") \
            .props(f'role=progressbar aria-valuenow={percent} aria-valuemin=0 aria-valuemax=100') as track:
        ui.element("div").classes(f"h-full {colour}").style(f"width:{min(percent, 100)}%")
    track._props["aria-label"] = label


def view_toggle(key: str, options: list[tuple[str, str]], on_change) -> str:
    """Buttons that switch between views; the choice is remembered per visitor."""
    current = app.storage.user.get(key, options[0][0])

    @ui.refreshable
    def buttons():
        selected = app.storage.user.get(key, options[0][0])
        with ui.row().classes("gap-1 no-wrap").props('role=group aria-label="View"'):
            for name, icon in options:
                active = name == selected
                ui.button(name, icon=icon, on_click=lambda n=name: choose(n)) \
                    .props(f"dense no-caps {'unelevated' if active else 'flat'} "
                           f"aria-pressed={'true' if active else 'false'}").classes("px-3")

    def choose(name: str):
        app.storage.user[key] = name
        buttons.refresh()
        on_change(name)

    buttons()
    return current


def delete_all_menu(label: str, on_delete):
    """A "More actions" button holding Delete All, so it takes two deliberate clicks."""
    with ui.button(icon="more_vert", color=None).props('flat round dense aria-label="More actions"'):
        with ui.menu():
            with ui.menu_item(on_click=on_delete).classes("text-red items-center gap-2"):
                ui.icon("delete_sweep")
                ui.label(label)
