"""The running version, the restart reminder and the weekly update check."""

import asyncio
import subprocess
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from nicegui import ui
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.database.db import Base
from app.pages import about
from app.services import version
from app.services.version import Version
from tests.test_slow_pages import configured, visit  # noqa: F401 — configured is a fixture


@pytest.fixture
def repo(tmp_path, monkeypatch):
    def git(*arguments):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *arguments],
                       cwd=tmp_path, check=True, capture_output=True)

    monkeypatch.setattr(version, "ROOT", tmp_path)
    git("init", "-b", "main")
    git("commit", "--allow-empty", "-m", "one")
    git("tag", "v1.2.0")
    return git


@pytest.fixture(autouse=True)
def database(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    monkeypatch.setattr("app.database.db.SessionLocal", sessionmaker(bind=engine, autoflush=False))
    yield
    engine.dispose()


@pytest.fixture
def github(monkeypatch):
    calls = []

    def get(url, **kwargs):
        calls.append((url, kwargs["headers"]))
        return httpx.Response(calls_status[0], json={"tag_name": calls_tag[0]}, request=httpx.Request("GET", url))

    calls_status, calls_tag = [200], ["v9.0.0"]
    monkeypatch.setattr(version.httpx, "get", get)
    return calls, calls_status, calls_tag


def test_a_release_shows_its_tag(repo):
    assert str(version.read_version()) == "v1.2.0"


def test_later_changes_count_merges_not_every_commit(repo):
    repo("switch", "-c", "work")
    for n in range(3):
        repo("commit", "--allow-empty", "-m", str(n))
    repo("switch", "main")
    repo("merge", "--no-ff", "work", "-m", "merge")
    found = version.read_version()
    assert (found.release, found.changes) == ("v1.2.0", 1)
    assert str(found) == f"v1.2.0 + 1 change ({found.commit[:7]})"


def test_files_owned_by_another_user_are_read_too(repo, monkeypatch):
    monkeypatch.setenv("GIT_TEST_ASSUME_DIFFERENT_OWNER", "1")  # git's own switch for this
    refused = subprocess.run(["git", "describe", "--tags"], cwd=version.ROOT, capture_output=True, text=True)
    assert "dubious ownership" in refused.stderr
    assert str(version.read_version()) == "v1.2.0"


def test_without_git_the_built_in_release_is_shown(tmp_path, monkeypatch):
    monkeypatch.setattr(version, "ROOT", tmp_path)
    assert str(version.read_version()) == version.RELEASE
    assert version.restart_needed() is False


def test_a_missing_git_program_is_not_an_error(repo, monkeypatch):
    def missing(*args, **kwargs):
        raise FileNotFoundError("git")

    monkeypatch.setattr(version.subprocess, "run", missing)
    assert version.read_version().release == version.RELEASE


def test_new_code_on_disk_asks_for_a_restart(repo, monkeypatch):
    monkeypatch.setattr(version, "RUNNING", version.read_version())
    assert version.restart_needed() is False
    repo("commit", "--allow-empty", "-m", "two")
    assert version.restart_needed() is True


def test_the_commit_is_found_in_packed_and_detached_checkouts(repo):
    commit = version.commit_on_disk()
    assert len(commit) == 40
    repo("pack-refs", "--all")
    assert version.commit_on_disk() == commit
    repo("checkout", "--detach")
    assert version.commit_on_disk() == commit


# --- Update check ---

def test_nothing_is_asked_unless_switched_on(github):
    assert version.check_enabled() is False
    version.weekly_check()
    assert github[0] == []


def test_the_check_runs_once_a_week_and_says_nothing_about_this_server(github, monkeypatch):
    calls, _, _ = github
    version.set_check_enabled(True)
    version.weekly_check()
    version.weekly_check()
    assert len(calls) == 1
    url, headers = calls[0]
    assert url == "https://api.github.com/repos/kurtwp/HomeLabManager/releases/latest"
    assert headers["User-Agent"] == "HomeLabManager"
    version._set(update_checked_at=(datetime.now(timezone.utc) - timedelta(days=7, minutes=1)).isoformat())
    version.weekly_check()
    assert len(calls) == 2


@pytest.mark.parametrize("latest, running, shown", [
    ("v1.3.0", "v1.2.0", "v1.3.0"), ("v1.10.0", "v1.9.0", "v1.10.0"), ("v1.2.0", "v1.2.0", ""), ("v1.1.0", "v1.2.0", "")])
def test_only_a_newer_release_is_offered(github, monkeypatch, latest, running, shown):
    github[2][0] = latest
    monkeypatch.setattr(version, "RUNNING", Version(running))
    version.check_for_update()
    assert version.newer_release() == shown


def test_a_failed_check_is_logged_and_tried_again(github, caplog):
    calls, status, tag = github
    version.set_check_enabled(True)
    status[0] = 403
    version.weekly_check()
    status[0], tag[0] = 200, "<script>"
    version.weekly_check()
    assert caplog.text.count("Update check failed") == 2
    assert len(calls) == 2 and version.last_checked() is None and version.newer_release() == ""


# --- Pages ---

def test_settings_shows_the_version_and_the_switch_checks_at_once(github, monkeypatch):
    monkeypatch.setattr(version, "RUNNING", Version("v1.2.0", 4, "abcdef1234"))

    async def steps(user):
        await user.should_see("Running v1.2.0 + 4 changes (abcdef1)")
        [switch] = user.find(kind=ui.switch).elements
        assert switch.value is False
        switch.value = True
        await user.should_see("v9.0.0 is available.")
        assert version.check_enabled()

    visit(about.about_card, steps)


def test_only_admins_get_reminders_in_the_menu(github, monkeypatch):
    monkeypatch.setattr(version, "restart_needed", lambda: True)
    version.check_for_update()

    async def admin(user):
        await user.should_see(about.RESTART)
        await user.should_see("v9.0.0 is available")

    async def viewer(user):
        await user.should_see(str(version.RUNNING))
        await user.should_not_see(about.RESTART)

    visit(lambda: about.menu_version(True), admin)
    visit(lambda: about.menu_version(False), viewer)
