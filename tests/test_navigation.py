"""The side menu keeps every page reachable and hides admin pages from viewers."""

import pathlib
import re

from app.pages.layout import NAVIGATION, active_path, visible_navigation
from app.services.permissions import ADMIN_ONLY_PATHS


def _paths(navigation):
    return {item[0] for _, _, items in navigation for item in items}


def test_menu_links_to_every_top_level_page():
    main = pathlib.Path(__file__).resolve().parents[1] / "main.py"
    routes = set(re.findall(r'@ui\.page\("([^"{]+)"\)', main.read_text()))
    # Reached from the header (search, sign-in) or the Dashboard entry itself
    routes -= {"/", "/login", "/search"}
    assert routes <= _paths(NAVIGATION)


def test_viewers_do_not_see_admin_only_pages():
    viewer = _paths(visible_navigation(admin=False))
    assert not viewer & set(ADMIN_ONLY_PATHS)
    assert set(ADMIN_ONLY_PATHS) <= _paths(visible_navigation(admin=True))


def test_detail_pages_highlight_their_section():
    assert active_path("/networks/3") == "/networks"
    assert active_path("/pstn/ranges/2") == "/pstn/ranges"
    assert active_path("/pstn") == "/pstn"
    assert active_path("/") == "/"
