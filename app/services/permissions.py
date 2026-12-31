"""Server-side permissions: viewer accounts are read-only.

Three layers, all decided from the user's role as stored in the database:

1. ``redirect_for`` / ``AuthMiddleware``: who may open which page. Runs before a
   page is built, so nothing is sent to someone who may not see it.
2. ``admin_only``: wraps actions that reach outside the database (scans, files,
   UniFi, outgoing messages).
3. A guard on every SQLAlchemy session: refuses database writes, so a new button
   that forgets the decorator still cannot change data.

The scheduler and the REST API (which has its own API key) are not restricted.
"""

import functools
import inspect
import re
from urllib.parse import quote

from nicegui import app, storage, ui
from sqlalchemy import event
from sqlalchemy.orm import Session
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import RedirectResponse

from app.database import db
from app.models.login_attempt import LoginAttempt
from app.models.user import User

DENIED_MESSAGE = "Your account is read-only"

# Pages that are only tools for changing things, or that show credentials.
ADMIN_ONLY_PATHS = (
    "/users",
    "/backup",
    "/webhook-triggers",
    "/unifi",
    "/snmp",
    "/nmap",
    "/ping-scan",
    "/pstn/import",
)

# Reachable without signing in. The REST API checks its own key.
_PUBLIC_PREFIXES = ("/login", "/api/", "/_nicegui", "/static/", "/favicon.ico")

# The only columns someone may change on their own account without being an admin.
_OWN_ACCOUNT_COLUMNS = {"password_hash", "last_login"}


class PermissionDenied(Exception):
    """A read-only or signed-out visitor tried to change something."""


def _request():
    return storage.request_contextvar.get()


def _lookup() -> tuple[str, str | None]:
    """Return (role, username) for whoever is behind the current code.

    Roles: "system" (no restriction), "admin", "viewer", "anonymous".
    """
    request = _request()
    if request is None or request.url.path.startswith("/api/"):
        return "system", None
    stored = app.storage.user
    username = stored.get("username") if stored.get("authenticated") else None
    with db.SessionLocal() as session:
        if session.query(User.id).first() is None:
            return "system", None  # login is off until the first account exists
        user = (
            session.query(User.role)
            .filter(User.username == username, User.is_active == True)  # noqa: E712
            .first()
            if username
            else None
        )
    if user is None:
        return "anonymous", None
    return ("admin" if user.role == "admin" else "viewer"), username


def current_role() -> str:
    return _lookup()[0]


def can_write() -> bool:
    return current_role() in ("system", "admin")


def _notify_denied() -> None:
    try:
        ui.notify(DENIED_MESSAGE, type="negative")
    except RuntimeError:
        pass  # no page to show it on


def admin_only(action):
    """Run ``action`` only for admins (or background jobs); otherwise say why not."""
    if inspect.iscoroutinefunction(action):
        @functools.wraps(action)
        async def guarded_async(*args, **kwargs):
            if not can_write():
                _notify_denied()
                return None
            return await action(*args, **kwargs)

        return guarded_async

    @functools.wraps(action)
    def guarded(*args, **kwargs):
        if not can_write():
            _notify_denied()
            return None
        return action(*args, **kwargs)

    return guarded


# --- Database guard ---

def _deny_write():
    _notify_denied()
    raise PermissionDenied(DENIED_MESSAGE)


def _discard_changes(session):
    """Forget refused changes; some pages reuse one session for as long as they are open."""
    for obj in list(session.new) + list(session.deleted):
        if obj in session:  # expunging a parent also removes its children
            session.expunge(obj)
    for obj in list(session.dirty):
        session.expire(obj)


def _is_allowed_change(obj, role: str, username: str | None, is_new: bool, is_deleted: bool) -> bool:
    """The writes a non-admin needs in order to sign in and change their password."""
    if isinstance(obj, LoginAttempt):
        return is_new
    if not isinstance(obj, User) or is_new or is_deleted:
        return False
    state = obj._sa_instance_state
    changed = {attr.key for attr in state.attrs if attr.history.has_changes()}
    own = role == "anonymous" or obj.username == username
    return own and changed <= _OWN_ACCOUNT_COLUMNS


@event.listens_for(Session, "before_flush")
def _guard_flush(session, flush_context, instances):
    dirty = [o for o in session.dirty if session.is_modified(o)]
    if not (session.new or dirty or session.deleted):
        return
    role, username = _lookup()
    if role in ("system", "admin"):
        return
    for objects, is_new, is_deleted in (
        (session.new, True, False),
        (dirty, False, False),
        (session.deleted, False, True),
    ):
        for obj in objects:
            if not _is_allowed_change(obj, role, username, is_new, is_deleted):
                _discard_changes(session)
                _deny_write()


@event.listens_for(Session, "do_orm_execute")
def _guard_bulk(orm_execute_state):
    state = orm_execute_state
    if (state.is_insert or state.is_update or state.is_delete) and not can_write():
        _deny_write()


# --- Page guard ---

def redirect_for(path: str, role: str) -> str | None:
    """Where to send this visitor instead of ``path``, or None to let them in."""
    if path.startswith(_PUBLIC_PREFIXES):
        return None
    if role == "anonymous":
        return "/login"
    if role == "viewer" and path.rstrip("/") in ADMIN_ONLY_PATHS:
        return "/"
    return None


def safe_return(target: str) -> str:
    """The page to open after signing in: only ever one in this app, because the address can be crafted."""
    if not re.fullmatch(r"/[!-~]*", target) or target.startswith(("//", "/login")) or "\\" in target:
        return "/"
    return target


def login_address(target: str) -> str:
    """The sign-in page, remembering where the visitor was going."""
    target = safe_return(target)
    return "/login" if target == "/" else f"/login?next={quote(target, safe='/')}"


class AuthMiddleware(BaseHTTPMiddleware):
    """Turn visitors away before the page is built."""

    async def dispatch(self, request, call_next):
        path = request.url.path
        if not path.startswith(_PUBLIC_PREFIXES):
            target = redirect_for(path, current_role())
            if target == "/login" and request.method == "GET":
                query = request.url.query
                target = login_address(request.url.path + (f"?{query}" if query else ""))
            if target:
                return RedirectResponse(target)
        return await call_next(request)
