"""Which version is running, whether a restart is due, and whether a newer release is out."""

import logging
import re
import subprocess
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx

from app.database import db
from app.models.app_setting import AppSetting

logger = logging.getLogger(__name__)

RELEASE = "v1.3.0"  # for copies without git; raise it in the commit that gets the tag
ROOT = Path(__file__).resolve().parents[2]
REPOSITORY = "kurtwp/HomeLabManager"
CHECK_EVERY = timedelta(days=7)
_ENABLED, _LATEST, _CHECKED = "update_check", "update_latest", "update_checked_at"


@dataclass(frozen=True)
class Version:
    release: str  # v1.2.0
    changes: int = 0  # merged since that release
    commit: str = ""

    def __str__(self) -> str:
        if not self.changes:
            return self.release
        return f"{self.release} + {self.changes} change{'' if self.changes == 1 else 's'} ({self.commit[:7]})"


def _git(*arguments: str) -> str:
    """Git's answer, or nothing. The app may run as another user than the owner of the files."""
    if not (ROOT / ".git").exists():
        return ""
    try:
        result = subprocess.run(["git", "-c", f"safe.directory={ROOT}", *arguments],
                                cwd=ROOT, capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return result.stdout.strip() if result.returncode == 0 else ""


def commit_on_disk() -> str:
    """The checked-out commit, read without starting git because every page asks."""
    folder = ROOT / ".git"
    try:
        head = (folder / "HEAD").read_text().strip()
        if not head.startswith("ref: "):
            return head
        name = head.removeprefix("ref: ")
        if (folder / name).exists():
            return (folder / name).read_text().strip()
        for line in (folder / "packed-refs").read_text().splitlines():
            if line.endswith(f" {name}"):
                return line.split()[0]
    except OSError:
        pass
    return ""


def read_version() -> Version:
    commit = commit_on_disk()
    match = re.fullmatch(r"(v[\d.]+)-(\d+)-g[0-9a-f]+",
                         _git("describe", "--tags", "--long", "--first-parent", "--match", "v[0-9]*"))
    return Version(match[1], int(match[2]), commit) if match else Version(RELEASE, commit=commit)


RUNNING = read_version()


def restart_needed() -> bool:
    """The code was updated after the app started."""
    on_disk = commit_on_disk()
    return bool(RUNNING.commit and on_disk and on_disk != RUNNING.commit)


# --- Update check ---

def _numbers(tag: str) -> tuple[int, ...]:
    return tuple(int(n) for n in tag.removeprefix("v").split(".")) if re.fullmatch(r"v?\d+(\.\d+)*", tag) else ()


def _get(key: str) -> str:
    with db.get_session() as session:
        row = session.get(AppSetting, key)
        return row.value if row else ""


def _set(**values: str) -> None:
    with db.get_session() as session:
        for key, value in values.items():
            session.merge(AppSetting(key=key, value=value))
        session.commit()


def check_enabled() -> bool:
    return _get(_ENABLED) == "on"


def set_check_enabled(enabled: bool) -> None:
    _set(**{_ENABLED: "on" if enabled else "off"})


def last_checked() -> datetime | None:
    value = _get(_CHECKED)
    return datetime.fromisoformat(value) if value else None


def newer_release() -> str:
    """The tag of a release newer than the running one, from the last check."""
    latest = _get(_LATEST)
    return latest if _numbers(latest) > _numbers(RUNNING.release) else ""


def release_url(tag: str) -> str:
    return f"https://github.com/{REPOSITORY}/releases/tag/{tag}"


def check_for_update() -> str:
    """Ask GitHub for the latest release. Returns its tag; raises if there is no usable answer."""
    answer = httpx.get(f"https://api.github.com/repos/{REPOSITORY}/releases/latest", timeout=10,
                       headers={"User-Agent": "HomeLabManager", "Accept": "application/vnd.github+json"})
    answer.raise_for_status()
    tag = str(answer.json().get("tag_name") or "")
    if not _numbers(tag):
        raise ValueError(f"unexpected release name {tag[:40]!r}")
    _set(**{_LATEST: tag, _CHECKED: datetime.now(timezone.utc).isoformat()})
    return tag


def weekly_check() -> None:
    """Called by the scheduler every few hours, so a restart doesn't put the check off by a week."""
    if not check_enabled():
        return
    last = last_checked()
    if last and datetime.now(timezone.utc) - last < CHECK_EVERY:
        return
    try:
        check_for_update()
    except Exception as error:
        logger.warning("Update check failed: %s", error)
