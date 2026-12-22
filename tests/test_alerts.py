"""Alerts: each one is sent when something changes, and only then."""

from contextlib import contextmanager

import pytest

from app.models.ip_address import AssignmentType, IPAddress
from app.models.network import Network
from app.services import alert_service, notification_service, scanner, ssl_service
from app.models.ssl_certificate import SSLCertificate

MAC_A = "AA:BB:CC:00:00:01"
MAC_B = "AA:BB:CC:00:00:02"
DISCORD = "https://discord.com/api/webhooks/1/x"


@pytest.fixture
def sent(monkeypatch):
    calls = []

    def fake(subject, message, priority="normal", event_type=None, **kwargs):
        calls.append(dict(event=event_type, subject=subject, message=message, **kwargs))
        return [{"channel": "webhook", "success": True}]

    monkeypatch.setattr(notification_service, "send_notification", fake)
    return calls


@pytest.fixture
def lan(db_session):
    net = Network(name="LAN", cidr="10.0.0.0/24", dhcp_start="10.0.0.100", dhcp_end="10.0.0.199")
    db_session.add(net)
    db_session.commit()
    return net


def scan(monkeypatch, session, net, hosts, **kwargs):
    monkeypatch.setattr(scanner, "discover_hosts", lambda cidr: hosts)
    monkeypatch.setattr(scanner, "resolve_hostname", lambda address: None)
    return scanner.scan_network(session, net.id, **kwargs)


def events(sent):
    return [call["event"] for call in sent]


def test_the_first_check_reports_no_new_devices(db_session, lan, sent, monkeypatch):
    scan(monkeypatch, db_session, lan, {"10.0.0.5": MAC_A})
    assert events(sent) == []


def test_a_new_device_is_reported_once(db_session, lan, sent, monkeypatch):
    scan(monkeypatch, db_session, lan, {"10.0.0.5": MAC_A})
    scan(monkeypatch, db_session, lan, {"10.0.0.5": MAC_A, "10.0.0.6": MAC_B})
    scan(monkeypatch, db_session, lan, {"10.0.0.5": MAC_A, "10.0.0.6": MAC_B})
    assert events(sent) == ["new_device"]
    assert MAC_B in sent[0]["message"] and MAC_A not in sent[0]["message"]


def test_scan_complete_is_for_scheduled_scans_that_changed_something(db_session, lan, sent, monkeypatch):
    scan(monkeypatch, db_session, lan, {"10.0.0.5": None})
    scan(monkeypatch, db_session, lan, {"10.0.0.5": None, "10.0.0.6": None}, scheduled=True)
    scan(monkeypatch, db_session, lan, {"10.0.0.5": None, "10.0.0.6": None}, scheduled=True)
    assert events(sent) == ["scan_complete"]


def test_scan_complete_skips_channels_told_about_the_new_device(db_session, lan, sent, monkeypatch):
    scan(monkeypatch, db_session, lan, {"10.0.0.5": MAC_A})
    scan(monkeypatch, db_session, lan, {"10.0.0.6": MAC_B}, scheduled=True)
    assert events(sent) == ["new_device", "scan_complete"]
    assert sent[1]["exclude_channels"] == {"webhook"}


def test_a_network_is_reported_when_it_crosses_80_percent(db_session, sent):
    net = Network(name="Small", cidr="10.0.1.0/28")  # 14 addresses
    db_session.add(net)
    db_session.commit()

    def add(numbers):
        before = alert_service.snapshot(db_session)
        db_session.add_all(IPAddress(address=f"10.0.1.{n}", network_id=net.id) for n in numbers)
        db_session.commit()
        alert_service.send_alerts(db_session, before, [])

    add(range(1, 12))   # 11 of 14
    add([12])           # 12 of 14 crosses
    add([13])
    assert events(sent) == ["capacity_warning"]


def test_scan_records_outside_the_dhcp_range_are_static(db_session, lan, sent, monkeypatch):
    scan(monkeypatch, db_session, lan, {"10.0.0.5": None, "10.0.0.150": None})
    kinds = {ip.address: ip.assignment_type for ip in db_session.query(IPAddress)}
    assert kinds == {"10.0.0.5": AssignmentType.STATIC, "10.0.0.150": AssignmentType.DHCP}


def test_a_failing_certificate_check_is_reported_once(db_session, sent, monkeypatch):
    db_session.add(SSLCertificate(name="NAS", host="nas.example", port=443))
    db_session.commit()

    @contextmanager
    def same_session():
        yield db_session

    monkeypatch.setattr(ssl_service, "get_session", same_session)
    monkeypatch.setattr(ssl_service, "check_certificate",
                        lambda host, port: {"success": False, "error": "timed out"})
    ssl_service.refresh_all_certificates()
    ssl_service.refresh_all_certificates()
    assert events(sent) == ["ssl_check_failed"]


def test_the_notification_webhook_is_skipped_when_a_trigger_already_posted(monkeypatch, db_session):
    posted = []
    config = dict(enabled=True, email_enabled=False, webhook_enabled=True, webhook_url=DISCORD,
                  pushover_enabled=False, telegram_enabled=False)
    monkeypatch.setattr(notification_service, "_get_config", lambda: config)
    monkeypatch.setattr(notification_service, "_get_disabled_channels", lambda event: set())
    monkeypatch.setattr(notification_service, "_send_webhook", lambda *a: posted.append(1))
    assert notification_service.send_notification("s", "m", skip_webhook_urls=frozenset({DISCORD})) == []
    assert posted == []
