"""Uptime monitoring service — pings hosts and tracks status."""

import logging
import subprocess
import re
from datetime import datetime, timezone

logger = logging.getLogger(__name__)

from sqlalchemy.orm import Session

from app.models.uptime_monitor import MonitoredHost, UptimeEvent, PingResult
from app.database.db import get_session


def _went_down(session: Session, host_id: int) -> datetime | None:
    """When the host's current outage was confirmed."""
    event = session.query(UptimeEvent).filter_by(host_id=host_id, event_type="down") \
        .order_by(UptimeEvent.timestamp.desc()).first()
    if not event:
        return None
    return event.timestamp.replace(tzinfo=event.timestamp.tzinfo or timezone.utc)


def add_monitor(session: Session, ip_address: str, name: str, check_interval: int = 60,
               max_retries: int = 3, retry_interval: int = 30,
               monitor_type: str = "ping", port: int | None = None) -> MonitoredHost:
    """Add a new host to uptime monitoring."""
    host = MonitoredHost(
        ip_address=ip_address,
        name=name,
        check_interval=check_interval,
        max_retries=max_retries,
        retry_interval=retry_interval,
        monitor_type=monitor_type,
        port=port,
    )
    session.add(host)
    session.commit()
    return host


def remove_monitor(session: Session, monitor_id: int) -> bool:
    """Remove a host from monitoring."""
    host = session.query(MonitoredHost).filter(MonitoredHost.id == monitor_id).first()
    if not host:
        return False
    # Delete events too
    session.query(UptimeEvent).filter(UptimeEvent.host_id == monitor_id).delete()
    session.delete(host)
    session.commit()
    return True


def update_monitor(session: Session, monitor_id: int, **kwargs) -> MonitoredHost | None:
    """Update an existing monitored host.

    Accepts any field of MonitoredHost as a keyword argument.
    """
    host = session.query(MonitoredHost).filter(MonitoredHost.id == monitor_id).first()
    if not host:
        return None
    for key, value in kwargs.items():
        if hasattr(host, key):
            setattr(host, key, value)
    session.commit()
    return host


def get_all_monitors(session: Session) -> list[MonitoredHost]:
    """Get all monitored hosts."""
    return session.query(MonitoredHost).order_by(MonitoredHost.name).all()


def get_monitor_by_id(session: Session, monitor_id: int) -> MonitoredHost | None:
    """Get a single monitor by ID."""
    return session.query(MonitoredHost).filter(MonitoredHost.id == monitor_id).first()


def get_events_for_host(session: Session, host_id: int, limit: int = 50) -> list[UptimeEvent]:
    """Get recent uptime events for a host."""
    return (
        session.query(UptimeEvent)
        .filter(UptimeEvent.host_id == host_id)
        .order_by(UptimeEvent.timestamp.desc())
        .limit(limit)
        .all()
    )


def get_ping_history(session: Session, host_id: int, hours: int = 6) -> list[PingResult]:
    """Get ping results for the last N hours for graphing."""
    from datetime import timedelta
    cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)
    return (
        session.query(PingResult)
        .filter(PingResult.host_id == host_id, PingResult.timestamp >= cutoff)
        .order_by(PingResult.timestamp.asc())
        .all()
    )


def get_ping_stats(session: Session, host_id: int, hours: int = 24) -> dict:
    """Calculate ping statistics for a host over the last N hours."""
    from datetime import timedelta
    from sqlalchemy import func

    cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)
    results = (
        session.query(PingResult)
        .filter(PingResult.host_id == host_id, PingResult.timestamp >= cutoff)
        .all()
    )

    if not results:
        return {"avg_latency": None, "min_latency": None, "max_latency": None,
                "total_checks": 0, "up_checks": 0, "uptime_percent": 0.0}

    latencies = [r.latency_ms for r in results if r.latency_ms is not None]
    up_checks = sum(1 for r in results if r.is_up)
    total = len(results)

    return {
        "avg_latency": round(sum(latencies) / len(latencies), 1) if latencies else None,
        "min_latency": round(min(latencies), 1) if latencies else None,
        "max_latency": round(max(latencies), 1) if latencies else None,
        "current_latency": round(latencies[-1], 1) if latencies else None,
        "total_checks": total,
        "up_checks": up_checks,
        "uptime_percent": round((up_checks / total) * 100, 2) if total > 0 else 0.0,
    }


def check_host(ip_address: str, timeout: int = 2) -> tuple[bool, float | None]:
    """
    Ping a host and return (is_up, latency_ms).
    """
    try:
        result = subprocess.run(
            ["ping", "-c", "1", "-W", str(timeout), ip_address],
            capture_output=True, text=True, timeout=timeout + 2,
        )
        if result.returncode == 0:
            match = re.search(r"time=([\d.]+)", result.stdout)
            latency = float(match.group(1)) if match else 0.0
            return True, latency
    except (subprocess.TimeoutExpired, OSError):
        pass
    return False, None


def check_port(ip_address: str, port: int, timeout: int = 3) -> tuple[bool, float | None]:
    """
    Check if a TCP port is open and return (is_up, response_time_ms).
    """
    import socket
    import time

    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        start = time.perf_counter()
        result = sock.connect_ex((ip_address, port))
        elapsed = (time.perf_counter() - start) * 1000  # ms
        sock.close()

        if result == 0:
            return True, round(elapsed, 1)
        else:
            return False, None
    except (socket.timeout, OSError):
        return False, None


def run_checks() -> None:
    """
    Run uptime checks on all enabled monitors.
    Called by the scheduler periodically.
    """
    with get_session() as session:
        monitors = (
            session.query(MonitoredHost)
            .filter(MonitoredHost.is_enabled == True)
            .all()
        )

        now = datetime.now(timezone.utc)

        for host in monitors:
            # Check if it's time for this host's check
            if host.last_check:
                elapsed = (now - host.last_check.replace(tzinfo=timezone.utc)).total_seconds()
                if elapsed < host.check_interval:
                    continue

            # Choose check method based on monitor type
            monitor_type = getattr(host, 'monitor_type', 'ping') or 'ping'
            if monitor_type == "port" and getattr(host, 'port', None):
                is_up, latency = check_port(host.ip_address, host.port)
            else:
                is_up, latency = check_host(host.ip_address)

            previous_status = host.current_status

            host.total_checks += 1
            host.last_check = now

            # Store ping result for latency history/graphing
            ping_record = PingResult(
                host_id=host.id,
                timestamp=now,
                is_up=is_up,
                latency_ms=latency,
            )
            session.add(ping_record)

            if is_up:
                host.current_status = "up"
                host.total_up += 1
                host.last_seen_up = now
                host.consecutive_failures = 0

                # Log recovery event
                if previous_status == "down":
                    event = UptimeEvent(
                        host_id=host.id,
                        event_type="recovered",
                        latency_ms=latency,
                        details=f"Host recovered after {host.consecutive_failures} failed checks",
                    )
                    session.add(event)

                    # Webhook triggers first, so the notification webhook is not sent the same event
                    sent_to = frozenset()
                    try:
                        from app.services.webhook_trigger_service import delivered_urls, fire_event
                        sent_to = delivered_urls(fire_event("monitor_up", {
                            "name": host.name,
                            "ip_address": host.ip_address,
                            "monitor_type": getattr(host, 'monitor_type', 'ping') or 'ping',
                            "port": getattr(host, 'port', None),
                        }))
                    except Exception as e:
                        logger.debug("Webhook fire_event monitor_up failed: %s", e)

                    # Send recovery notification
                    try:
                        from app.services.notification_service import notify_host_recovered, is_notifications_enabled
                        if is_notifications_enabled():
                            notify_host_recovered(host.name, host.ip_address, host.consecutive_failures,
                                skip_webhook_urls=sent_to)
                    except Exception as notify_err:
                        logger.warning("Notification error (recovery): %s", notify_err)
            else:
                host.consecutive_failures += 1
                host.last_seen_down = now

                # Only mark as fully "down" after max_retries consecutive failures
                max_retries = host.max_retries if hasattr(host, 'max_retries') and host.max_retries else 3

                if host.consecutive_failures >= max_retries:
                    # Confirmed down — mark status and notify
                    if previous_status != "down":
                        host.current_status = "down"
                        event = UptimeEvent(
                            host_id=host.id,
                            event_type="down",
                            details=f"Host not responding after {host.consecutive_failures} retries",
                        )
                        session.add(event)

                        # Webhook triggers first, so the notification webhook is not sent the same event
                        sent_to = frozenset()
                        try:
                            from app.services.webhook_trigger_service import delivered_urls, fire_event
                            sent_to = delivered_urls(fire_event("monitor_down", {
                                "name": host.name,
                                "ip_address": host.ip_address,
                                "monitor_type": getattr(host, 'monitor_type', 'ping') or 'ping',
                                "port": getattr(host, 'port', None),
                                "consecutive_failures": host.consecutive_failures,
                            }))
                        except Exception as e:
                            logger.debug("Webhook fire_event monitor_down failed: %s", e)

                        # Send down notification
                        try:
                            from app.services.notification_service import notify_host_down, is_notifications_enabled
                            if is_notifications_enabled():
                                notify_host_down(host.name, host.ip_address, host.consecutive_failures,
                                    skip_webhook_urls=sent_to)
                        except Exception as notify_err:
                            logger.warning("Notification error (down): %s", notify_err)
                    else:
                        host.current_status = "down"

                        # Send reminder notification every 24 hours while still down
                        try:
                            from app.services.notification_service import is_notifications_enabled, send_notification
                            from datetime import timedelta
                            down_since = _went_down(session, host.id)
                            # The first reminder is due a day after it went down
                            if is_notifications_enabled() and (down_since is None or now - down_since >= timedelta(hours=24)):
                                # Check last notification for this host from the log
                                from app.models.notification_log import NotificationLog
                                last_notif = (
                                    session.query(NotificationLog)
                                    .filter(
                                        NotificationLog.subject.contains(host.ip_address),
                                        NotificationLog.success == True,
                                        NotificationLog.timestamp >= now - timedelta(hours=24),
                                    )
                                    .first()
                                )
                                if not last_notif:
                                    # No notification sent in the last 24h — send reminder
                                    hours_down = int((now - (down_since or now)).total_seconds() / 3600)
                                    send_notification(
                                        subject=f"🔴 REMINDER: {host.name} ({host.ip_address}) still DOWN",
                                        message=(
                                            f"Host '{host.name}' at {host.ip_address} has been down "
                                            f"for approximately {hours_down} hours.\n"
                                            f"Consecutive failures: {host.consecutive_failures}\n"
                                            f"This reminder repeats every 24 hours until the host recovers or is removed."
                                        ),
                                        priority="high",
                                    )
                        except Exception as notify_err:
                            logger.warning("Notification error (reminder): %s", notify_err)
                else:
                    # Still in retry phase — use retry_interval for next check timing
                    # Override last_check to trigger a faster recheck
                    retry_interval = host.retry_interval if hasattr(host, 'retry_interval') and host.retry_interval else 30
                    from datetime import timedelta
                    host.last_check = now - timedelta(seconds=(host.check_interval - retry_interval))

            session.commit()
