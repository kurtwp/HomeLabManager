"""Long actions run off the event loop and keep their result for the next page view."""

import threading

import pytest
from nicegui import storage

from app.services import jobs


@pytest.fixture(autouse=True)
def clean():
    jobs.clear()
    yield
    jobs.clear()


def finish(key):
    jobs.get(key).thread.join(timeout=5)
    return jobs.get(key)


def test_start_returns_before_the_work_is_done():
    release = threading.Event()
    assert jobs.start("scan:1", "Scanning LAN", lambda: release.wait(5) and "3 hosts found")
    assert jobs.get("scan:1").state == "running"
    release.set()
    job = finish("scan:1")
    assert (job.state, job.message) == ("done", "3 hosts found")


def test_the_same_job_does_not_run_twice_at_once():
    release = threading.Event()
    jobs.start("scan:1", "Scanning", lambda: release.wait(5) and "first")
    assert not jobs.start("scan:1", "Scanning", lambda: "second")
    release.set()
    assert finish("scan:1").message == "first"
    assert jobs.start("scan:1", "Scanning", lambda: "again")
    assert finish("scan:1").message == "again"


def test_a_failure_is_reported():
    def fail():
        raise RuntimeError("controller unreachable")

    jobs.start("sync", "Syncing", fail)
    job = finish("sync")
    assert (job.state, job.message) == ("failed", "Syncing failed: controller unreachable")


def test_details_are_kept_with_the_result():
    jobs.start("sync", "Syncing", lambda: ("2 created", ["one skipped"]))
    job = finish("sync")
    assert (job.message, job.details) == ("2 created", ["one skipped"])


def test_a_result_can_be_dismissed_but_a_running_job_cannot():
    release = threading.Event()
    jobs.start("sync", "Syncing", lambda: release.wait(5) and "ok")
    jobs.dismiss("sync")
    assert jobs.get("sync") is not None
    release.set()
    finish("sync")
    jobs.dismiss("sync")
    assert jobs.get("sync") is None


def test_old_results_are_forgotten(monkeypatch):
    jobs.start("sync", "Syncing", lambda: "ok")
    finished = finish("sync").finished_at
    monkeypatch.setattr(jobs.time, "monotonic", lambda: finished + jobs.KEEP_SECONDS + 1)
    assert jobs.get("sync") is None


def test_work_does_not_inherit_the_visitors_request():
    token = storage.request_contextvar.set(object())
    try:
        jobs.start("who", "Checking", lambda: str(storage.request_contextvar.get()))
        assert finish("who").message == "None"
    finally:
        storage.request_contextvar.reset(token)


def test_inventory_writers_take_turns():
    order = []
    entered, release = threading.Event(), threading.Event()

    @jobs.one_at_a_time
    def write(name, wait=False):
        order.append(f"{name} in")
        if wait:
            entered.set()
            release.wait(5)
        order.append(f"{name} out")

    first = threading.Thread(target=write, args=("scan", True))
    second = threading.Thread(target=write, args=("sync",))
    first.start()
    entered.wait(5)
    second.start()
    second.join(timeout=0.2)
    assert order == ["scan in"]
    release.set()
    first.join(timeout=5)
    second.join(timeout=5)
    assert order == ["scan in", "scan out", "sync in", "sync out"]


def test_changes_are_kept_with_the_result():
    change = {"ip_id": 1, "address": "10.0.0.1", "what": "New address"}
    jobs.start("scan:1", "Scanning", lambda: ("1 added", [], [change]))
    assert finish("scan:1").changes == [change]
