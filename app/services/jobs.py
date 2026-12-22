"""Run long actions in a thread so the app stays responsive.

A job is remembered by key, so a reloaded page can still show that it is running
or how it ended. Check permissions before calling ``start``: the work runs as the
application itself, like a scheduled task, and must open its own database session.
"""

import contextvars
import functools
import logging
import threading
import time
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)

KEEP_SECONDS = 3600  # how long a finished result stays available


@dataclass
class Job:
    label: str
    state: str = "running"  # running, done, failed
    message: str = ""
    details: list[str] = field(default_factory=list)
    changes: list[dict] = field(default_factory=list)  # {"ip_id", "address", "what"}
    finished_at: float = 0.0
    thread: threading.Thread | None = None


_jobs: dict[str, Job] = {}
_lock = threading.Lock()
_inventory = threading.RLock()


def one_at_a_time(function):
    """Scans and syncs add address records, so two at once could add one twice."""
    @functools.wraps(function)
    def locked(*args, **kwargs):
        with _inventory:
            return function(*args, **kwargs)

    return locked


def get(key: str) -> Job | None:
    with _lock:
        job = _jobs.get(key)
        if job and job.state != "running" and time.monotonic() - job.finished_at > KEEP_SECONDS:
            del _jobs[key]
            return None
        return job


def start(key: str, label: str, work) -> bool:
    """Run ``work()`` in the background. False if this job is already running.

    ``work`` returns a message, (message, detail lines) or (message, detail lines, changes).
    """
    with _lock:
        if key in _jobs and _jobs[key].state == "running":
            return False
        job = _jobs[key] = Job(label)

    def run():
        try:
            result = work()
            message, details, *changes = result if isinstance(result, tuple) else (result, [])
            job.changes = changes[0] if changes else []
            state = "done"
        except Exception as error:
            logger.exception("%s failed", label)
            message, details, state = f"{label} failed: {error}", [], "failed"
        job.message, job.details = message, details
        job.finished_at = time.monotonic()
        job.state = state

    # A fresh context: the thread must not act as whoever clicked
    job.thread = threading.Thread(target=contextvars.Context().run, args=(run,), daemon=True)
    job.thread.start()
    return True


def dismiss(key: str) -> None:
    with _lock:
        if key in _jobs and _jobs[key].state != "running":
            del _jobs[key]


def clear() -> None:
    """Forget every job (tests)."""
    with _lock:
        _jobs.clear()
