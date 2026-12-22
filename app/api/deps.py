"""API dependencies — database sessions and authentication."""

import secrets
from collections.abc import Generator

from fastapi import HTTPException, Request, Security
from fastapi.security import APIKeyHeader
from sqlalchemy.orm import Session

from app.database.db import SessionLocal


def get_db() -> Generator[Session, None, None]:
    """Yield a SQLAlchemy session for the duration of the request."""
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


# Requests a read-only key may make. Anything else is refused, so a new route
# that changes data is covered without doing anything. Keep secrets out of GET
# responses: a read-only key can see all of them.
_READ_METHODS = {"GET", "HEAD", "OPTIONS"}


def _matches(given: str, key: str) -> bool:
    return bool(key) and secrets.compare_digest(given.encode(), key.encode())


def verify_api_key(
    request: Request,
    x_api_key: str | None = Security(APIKeyHeader(name="X-API-KEY", auto_error=False)),
) -> str:
    """Validate the API key from the request header."""
    from config import API_KEY, API_READ_ONLY_KEY

    if not API_KEY and not API_READ_ONLY_KEY:
        raise HTTPException(
            status_code=503,
            detail="API key not configured. Set API_KEY in your .env file.",
        )
    given = x_api_key or ""
    if _matches(given, API_KEY):
        return given
    if _matches(given, API_READ_ONLY_KEY):
        if request.method not in _READ_METHODS:
            raise HTTPException(status_code=403, detail="This API key is read-only")
        return given
    raise HTTPException(status_code=401, detail="Invalid API key")
