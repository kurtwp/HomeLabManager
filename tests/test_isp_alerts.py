"""ISP alerts: one message per change, none lost while the internet is down."""

from datetime import timedelta

import pytest

from app.models.isp_alert import IspAlert
from app.services import isp_alerts, isp_health, notification_service, site_manager_service
from tests.test_isp_health import NOW, reading

HOME, OFFICE = "home", "office"


@pytest.fixture
def world(db_session, monkeypatch):
    return World(db_session, monkeypatch)


class World:
    """Time passes in 5-minute steps; every step adds a reading for each console and runs the check."""

    def __init__(self, session, monkeypatch):
        self.session, self.now, self.sent, self.online = session, NOW, [], True
        self.periods = {HOME: [], OFFICE: []}
        monkeypatch.setattr(notification_service, "send_notification", self.send)
        self.step(times=3)

    def send(self, subject, message, priority="normal", event_type=None, **kwargs):
        if self.online:
            self.sent.append((event_type, subject, message))
        return [{"channel": "webhook", "success": False}, {"channel": "email", "success": self.online}]

    def step(self, times=1, check=True, office=True, **home):
        for _ in range(times):
            self.now += timedelta(minutes=5)
            self.periods[HOME].append(reading(5, now=self.now, isp="Spectrum", **home))
            if office:
                self.periods[OFFICE].append(reading(5, now=self.now, isp="Fiber"))
            if check:
                self.check()

    def check(self):
        payload = {"data": [{"hostId": h, "periods": p} for h, p in self.periods.items()]}
        isp_alerts.record(self.session, isp_health.parse(payload), self.now)
        isp_alerts.send_due(self.session, self.now, lambda: {HOME: "theWall", OFFICE: "OlyCloud"})

    @property
    def events(self):
        return [event for event, _, _ in self.sent]


def test_quiet_when_all_is_well(world):
    world.step(times=20)
    world.step(times=6, packetLoss=3)
    world.step(times=2, packetLoss=50)
    world.step(times=5)
    assert world.sent == []


def test_an_outage_and_its_end_are_each_reported_once(world):
    world.step(times=3, downtime=300)
    assert world.events == ["isp_down"]
    assert world.sent[0][1] == "🔴 ISP DOWN: Spectrum on theWall"
    world.step()
    assert world.events == ["isp_down"]  # one clean reading is not enough
    world.step(times=10)
    assert world.events == ["isp_down", "isp_recovered"]
    assert "Total downtime: 15 min 0 s." in world.sent[1][2]


def test_a_flapping_connection_is_one_outage(world):
    for _ in range(4):
        world.step(downtime=60)
        world.step()
    world.step(times=3)
    assert world.events == ["isp_down", "isp_recovered"]
    assert "4 min 0 s" in world.sent[1][2]


def test_two_separate_outages_are_two_alerts(world):
    for _ in range(2):
        world.step(downtime=60)
        world.step(times=3)
    assert world.events == ["isp_down", "isp_recovered"] * 2


def test_one_message_when_nothing_could_be_sent_until_it_was_over(world):
    world.online = False
    world.step(times=3, downtime=300)
    world.step(times=3)
    assert world.sent == []
    world.online = True
    world.step(times=5)
    assert world.events == ["isp_down"]
    assert world.sent[0][1] == "🟠 ISP was down: Spectrum on theWall"
    assert "It is working again. Total downtime: 15 min 0 s." in world.sent[0][2]


def test_a_down_alert_is_retried_while_it_lasts(world):
    world.online = False
    world.step(times=2, downtime=300)
    world.online = True
    world.step(times=2, downtime=300)
    assert [s for _, s, _ in world.sent] == ["🔴 ISP DOWN: Spectrum on theWall"]


def test_an_undelivered_alert_is_given_up_after_a_day(world):
    world.online = False
    world.step(downtime=300)
    world.step(times=3)
    world.step(times=12 * 24, check=False)
    world.online = True
    world.step(times=2)
    assert world.sent == []


def test_a_restart_with_missed_checks_still_reports_what_happened(world):
    world.step(times=3, check=False, downtime=300)
    world.step(times=4, check=False)
    world.check()
    assert [s for _, s, _ in world.sent] == ["🟠 ISP was down: Spectrum on theWall"]


def test_an_outage_that_ended_during_a_long_stop_is_closed(world):
    world.step(times=2, downtime=300)
    world.step(times=12 * 30, check=False)
    world.check()
    assert world.events == ["isp_down", "isp_recovered"]
    assert "Total downtime" not in world.sent[1][2]  # its readings are gone


def test_an_outage_longer_than_the_readings_counts_all_of_it(world):
    world.step(times=12 * 26, downtime=300)
    world.step(times=3)
    assert world.events == ["isp_down", "isp_recovered"]
    assert "Total downtime: 26 h 0 min." in world.sent[1][2]


def test_trouble_from_before_the_first_run_is_not_reported(db_session, monkeypatch):
    sent = []
    monkeypatch.setattr(notification_service, "send_notification", lambda *a, **k: sent.append(a) or [])
    data = {"data": [{"hostId": HOME, "periods": [reading(60, downtime=300)] + [reading(m) for m in (55, 50, 45, 5)]}]}
    isp_alerts.record(db_session, isp_health.parse(data), NOW)
    isp_alerts.send_due(db_session, NOW, dict)
    assert sent == [] and db_session.query(IspAlert).count() == 0


def test_heavy_packet_loss_is_reported_once_after_15_minutes(world):
    world.step(times=2, packetLoss=8)
    assert world.sent == []
    world.step(times=5, packetLoss=12)
    world.step(times=5)
    assert world.events == ["isp_packet_loss"]
    assert "up to 12% of packets were lost" in world.sent[0][2]


def test_a_quiet_console_is_reported_and_the_late_outage_closes_it(world):
    world.step(times=5, office=False)
    assert world.sent == []
    world.step(times=3, office=False)
    assert [s for _, s, _ in world.sent] == ["🔴 No readings: OlyCloud"]
    # It is back, and UniFi fills in the time it was gone
    gone = [reading(5 * n, now=world.now, isp="Fiber", downtime=300) for n in range(1, 9)]
    world.periods[OFFICE] += gone
    world.step(times=4)
    assert [s for _, s, _ in world.sent][1:] == ["🔴 ISP DOWN: Fiber on OlyCloud", "🟢 ISP RECOVERED: Fiber on OlyCloud"]


def test_a_quiet_console_that_returns_without_an_outage(world):
    world.step(times=8, office=False)
    world.step(times=3)
    assert [s for _, s, _ in world.sent] == ["🔴 No readings: OlyCloud", "🟢 Reporting again: OlyCloud"]


def test_nothing_is_sent_when_every_console_is_quiet(world):
    world.now += timedelta(hours=2)
    world.check()
    assert world.sent == []


def test_muted_alerts_are_not_kept_for_later(world, monkeypatch):
    monkeypatch.setattr(notification_service, "send_notification", lambda *a, **k: [])
    world.step(downtime=300)
    monkeypatch.setattr(notification_service, "send_notification", world.send)
    world.step(times=1, downtime=300)
    assert world.sent == []


def test_the_job_survives_a_refusal_and_still_sends_what_is_due(world, monkeypatch, caplog):
    world.online = False
    world.step(downtime=300)
    world.online = True
    monkeypatch.setattr("app.database.db.SessionLocal", lambda: world.session)
    monkeypatch.setattr(isp_alerts, "datetime", type("Clock", (isp_alerts.datetime,), {
        "now": classmethod(lambda cls, tz=None: world.now)}))
    monkeypatch.setattr(site_manager_service, "is_configured", lambda: True)
    monkeypatch.setattr(site_manager_service, "fetch_isp_metrics", lambda _: {"error": "slow down", "unsupported": False})
    monkeypatch.setattr(site_manager_service, "fetch_hosts", lambda: 1 / 0)
    isp_alerts.check_isps()
    assert "ISP check skipped: slow down" in caplog.text
    assert world.sent[0][1] == "🔴 ISP DOWN: Spectrum on home…"


def test_each_alert_has_its_own_switch_and_label():
    for event in ("isp_down", "isp_recovered", "isp_packet_loss"):
        assert event in notification_service.EVENT_TYPES
        assert notification_service.get_event_type_label(event).startswith("ISP ")
