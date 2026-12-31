"""Data formatting utilities."""

from datetime import datetime, timezone


def local_time(moment: datetime) -> datetime:
    """A stored time, which is UTC, on the server's local clock."""
    return moment.replace(tzinfo=timezone.utc).astimezone()


def format_timestamp(dt: datetime | None, pattern: str = "%Y-%m-%d %H:%M") -> str:
    """Format a stored datetime for display, in the server's local time."""
    if not dt:
        return "Never"
    return local_time(dt).strftime(pattern)


def format_mac(mac: str | None) -> str:
    """Normalize MAC address to uppercase colon-separated format."""
    if not mac:
        return ""
    cleaned = mac.replace("-", ":").upper()
    return cleaned


def truncate(text: str, max_length: int = 80) -> str:
    """Truncate text with ellipsis."""
    if not text or len(text) <= max_length:
        return text or ""
    return text[:max_length - 3] + "..."
