"""Times are stored in UTC and shown on the server's clock."""

import re
import time
from datetime import datetime, timezone
from pathlib import Path

import pytest

from app.utils.formatters import format_timestamp

STORED = "timestamp|created_at|updated_at|detected_at|last_check|last_checked|last_seen|last_login|last_fired|started_at|added_at"


@pytest.fixture
def new_york(monkeypatch):
    monkeypatch.setenv("TZ", "America/New_York")
    time.tzset()
    yield
    monkeypatch.undo()
    time.tzset()


def test_a_stored_time_is_shown_in_local_time(new_york):
    assert format_timestamp(datetime(2026, 12, 31, 15, 16)) == "2026-12-31 10:16"
    assert format_timestamp(datetime(2026, 12, 31, 15, 16, tzinfo=timezone.utc)) == "2026-12-31 10:16"
    assert format_timestamp(datetime(2026, 7, 1, 2, 0), "%m-%d %H:%M") == "06-30 22:00"
    assert format_timestamp(None) == "Never"


def test_no_page_shows_a_stored_time_as_it_is():
    pages = Path(__file__).resolve().parents[1] / "app" / "pages"
    found = [f"{page.name}: {line.strip()}" for page in pages.rglob("*.py") for line in page.read_text().splitlines()
             if re.search(rf"\.(?:{STORED})\.strftime\(", line)]
    assert found == []
