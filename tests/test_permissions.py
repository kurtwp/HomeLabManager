"""Viewer accounts are read-only; admins, the scheduler and the REST API are not affected."""

import asyncio
import inspect

import pytest
from nicegui import app as nicegui_app
from nicegui import storage
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.testclient import TestClient

import app.models  # noqa: F401
from app.database.db import Base
from app.models.custom_field import CustomFieldDefinition, CustomFieldValue
from app.models.login_attempt import LoginAttempt
from app.models.tag import Tag
from app.models.user import User
from app.services import permissions


@pytest.fixture
def users_db(monkeypatch):
    """In-memory DB holding one admin and one viewer, used for role lookups and writes."""
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False)
    monkeypatch.setattr("app.database.db.SessionLocal", factory)
    with factory() as s:
        s.add_all([
            User(username="boss", password_hash="x", role="admin"),
            User(username="guest", password_hash="x", role="viewer"),
        ])
        s.commit()
    yield factory
    engine.dispose()


class _Request:
    def __init__(self, path: str, session_id: str):
        self.url = type("U", (), {"path": path})()
        self.session = {"id": session_id}


@pytest.fixture
def signed_in(monkeypatch):
    """Put a NiceGUI request for the given user into context, as during a UI event."""
    monkeypatch.setattr(storage.Storage, "secret", "test")
    # There is no real page here. Since NiceGUI 3, a notification raised before the
    # server has started switches NiceGUI into script mode and empties user storage.
    monkeypatch.setattr(permissions.ui, "notify", lambda *args, **kwargs: None)
    tokens = []

    def _sign_in(username: str | None, path: str = "/devices"):
        session_id = f"sid-{username}"
        nicegui_app.storage._users[session_id] = (
            {"authenticated": True, "username": username, "role": "admin"} if username else {}
        )
        tokens.append(storage.request_contextvar.set(_Request(path, session_id)))

    yield _sign_in
    for token in reversed(tokens):
        storage.request_contextvar.reset(token)


# --- role resolution ---

def test_no_ui_request_is_system(users_db):
    assert permissions.current_role() == "system"


def test_role_comes_from_database_not_from_session(users_db, signed_in):
    signed_in("guest")  # session claims admin
    assert permissions.current_role() == "viewer"


def test_deactivated_or_deleted_user_is_anonymous(users_db, signed_in):
    with users_db() as s:
        s.query(User).filter_by(username="guest").one().is_active = False
        s.commit()
    signed_in("guest")
    assert permissions.current_role() == "anonymous"


def test_rest_api_requests_are_governed_by_the_api_key(users_db, signed_in):
    signed_in(None, path="/api/tags")
    assert permissions.current_role() == "system"


# --- database writes ---

def test_viewer_cannot_insert(users_db, signed_in):
    signed_in("guest")
    with users_db() as s:
        s.add(Tag(name="nope"))
        with pytest.raises(permissions.PermissionDenied):
            s.commit()


def test_viewer_cannot_bulk_delete_or_update(users_db, signed_in):
    signed_in("guest")
    with users_db() as s:
        with pytest.raises(permissions.PermissionDenied):
            s.query(User).delete()
        with pytest.raises(permissions.PermissionDenied):
            s.query(User).update({User.role: "admin"})


def test_viewer_cannot_promote_themself(users_db, signed_in):
    signed_in("guest")
    with users_db() as s:
        s.query(User).filter_by(username="guest").one().role = "admin"
        with pytest.raises(permissions.PermissionDenied):
            s.commit()


def test_viewer_cannot_change_another_users_password(users_db, signed_in):
    signed_in("guest")
    with users_db() as s:
        s.query(User).filter_by(username="boss").one().password_hash = "stolen"
        with pytest.raises(permissions.PermissionDenied):
            s.commit()


def test_viewer_can_change_own_password(users_db, signed_in):
    signed_in("guest")
    with users_db() as s:
        s.query(User).filter_by(username="guest").one().password_hash = "new"
        s.commit()


def test_login_bookkeeping_is_allowed_before_authentication(users_db, signed_in):
    signed_in(None)
    with users_db() as s:
        s.add(LoginAttempt(username="guest", success=True))
        s.query(User).filter_by(username="guest").one().password_hash = "rehashed"
        s.commit()


def test_anonymous_cannot_write_once_accounts_exist(users_db, signed_in):
    signed_in(None)
    with users_db() as s:
        s.add(Tag(name="nope"))
        with pytest.raises(permissions.PermissionDenied):
            s.commit()


def test_admin_and_background_jobs_can_write(users_db, signed_in):
    with users_db() as s:
        s.add(Tag(name="from-scheduler"))
        s.commit()
    signed_in("boss")
    with users_db() as s:
        s.add(Tag(name="from-admin"))
        s.commit()


def test_everyone_can_write_while_login_is_off(users_db, signed_in):
    with users_db() as s:
        s.query(User).delete()
        s.commit()
    signed_in(None)
    with users_db() as s:
        s.add(Tag(name="open-access"))
        s.commit()


# --- actions with side effects outside the database ---

def test_admin_only_skips_the_action_for_a_viewer(users_db, signed_in):
    calls = []
    action = permissions.admin_only(lambda: calls.append(1))
    signed_in("guest")
    action()
    assert calls == []


def test_admin_only_runs_the_action_for_an_admin(users_db, signed_in):
    signed_in("boss")
    assert permissions.admin_only(lambda x: x * 2)(21) == 42


def test_admin_only_keeps_async_handlers_and_signatures(users_db, signed_in):
    calls = []

    @permissions.admin_only
    async def handler(event):
        calls.append(event)

    assert inspect.iscoroutinefunction(handler)
    assert list(inspect.signature(handler).parameters) == ["event"]
    signed_in("guest")
    asyncio.run(handler("click"))
    assert calls == []


# --- which pages each visitor may open ---

@pytest.mark.parametrize("path", [
    "/users", "/backup", "/webhook-triggers", "/unifi", "/snmp", "/nmap", "/ping-scan", "/pstn/import",
])
def test_viewer_is_turned_away_from_admin_pages(path):
    assert permissions.redirect_for(path, "viewer") == "/"
    assert permissions.redirect_for(path, "admin") is None


@pytest.mark.parametrize("path", ["/", "/devices", "/ips/3", "/settings", "/pstn/export"])
def test_viewer_can_open_read_pages(path):
    assert permissions.redirect_for(path, "viewer") is None


@pytest.mark.parametrize("path", ["/", "/settings", "/devices/1", "/users"])
def test_anonymous_is_sent_to_login(path):
    assert permissions.redirect_for(path, "anonymous") == "/login"


@pytest.mark.parametrize("path", ["/login", "/api/health", "/_nicegui/x.js", "/static/custom.css"])
def test_anonymous_can_reach_login_api_and_assets(path):
    assert permissions.redirect_for(path, "anonymous") is None


@pytest.mark.parametrize("target, address", [
    ("/", "/login"),
    ("/devices", "/login?next=/devices"),
    ("/wall?view=mix&size=tv", "/login?next=/wall%3Fview%3Dmix%26size%3Dtv"),
])
def test_sign_in_remembers_the_page(target, address):
    assert permissions.login_address(target) == address
    assert permissions.safe_return(target) == target


@pytest.mark.parametrize("target", [
    "", "https://evil.example", "//evil.example", "/\\evil.example", "/\t/evil.example", "/\n/evil.example",
    "javascript:alert(1)", "evil.example", "/login?next=/login",
])
def test_sign_in_never_leads_out_of_the_app(target):
    assert permissions.safe_return(target) == "/"


def test_a_signed_out_visitor_keeps_the_address(monkeypatch):
    monkeypatch.setattr(permissions, "current_role", lambda: "anonymous")
    site = Starlette(middleware=[Middleware(permissions.AuthMiddleware)])
    with TestClient(site, follow_redirects=False) as client:
        assert client.get("/wall?view=orbit").headers["location"] == "/login?next=/wall%3Fview%3Dorbit"
        assert client.get("/").headers["location"] == "/login"
        assert client.post("/devices").headers["location"] == "/login"


def test_refused_changes_are_discarded_and_the_session_stays_usable(users_db, signed_in):
    """Pages keep one session open, so a refused write must not linger in it."""
    signed_in("guest")
    with users_db() as s:
        boss = s.query(User).filter_by(username="boss").one()
        s.add(Tag(name="nope"))
        boss.role = "viewer"
        with pytest.raises(permissions.PermissionDenied):
            s.commit()
        assert boss.role == "admin"
        s.commit()  # nothing left over to refuse
        assert s.query(Tag).count() == 0

        s.delete(boss)
        with pytest.raises(permissions.PermissionDenied):
            s.commit()
        s.commit()
        assert s.query(User).count() == 2


def test_refused_cascading_delete_is_reported_as_permission_denied(users_db, signed_in):
    with users_db() as s:
        definition = CustomFieldDefinition(name="Asset", field_type="text", entity_type="device")
        definition.values.append(CustomFieldValue(entity_type="device", entity_id=1, value="A1"))
        s.add(definition)
        s.commit()
    signed_in("guest")
    with users_db() as s:
        s.delete(s.query(CustomFieldDefinition).one())
        with pytest.raises(permissions.PermissionDenied):
            s.commit()
        s.commit()
        assert s.query(CustomFieldValue).count() == 1
