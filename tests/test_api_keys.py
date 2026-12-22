"""The full key can do everything; the read-only key can only read."""

import re

import pytest

import config
from app.api.app import api

READ_KEY = "test-read-key"
NO_KEY_NEEDED = {"/health"}


@pytest.fixture(autouse=True)
def read_key(monkeypatch):
    monkeypatch.setattr(config, "API_READ_ONLY_KEY", READ_KEY)


@pytest.fixture
def reader():
    return {"X-API-KEY": READ_KEY}


def routes(reading: bool):
    """Every (method, path) the API serves that needs a key, with ids filled in."""
    found = [
        (method.upper(), re.sub(r"\{[^}]+\}", "1", path))
        for path, operations in api.openapi()["paths"].items() if path not in NO_KEY_NEEDED
        for method in operations
        if (method == "get") == reading
    ]
    assert found
    return found


def test_read_key_can_use_every_read_route(client, reader):
    for method, path in routes(reading=True):
        r = client.request(method, path, headers=reader, params={"q": "x"})
        assert r.status_code in (200, 404), f"{method} {path}: {r.status_code}"


def test_read_key_is_refused_by_every_route_that_changes_something(client, reader):
    for method, path in routes(reading=False):
        r = client.request(method, path, headers=reader, json={})
        assert r.status_code == 403, f"{method} {path}: {r.status_code}"


def test_every_route_refuses_a_missing_or_wrong_key(client):
    for method, path in routes(reading=True) + routes(reading=False):
        for headers in ({}, {"X-API-KEY": "wrong"}):
            r = client.request(method, path, headers=headers, json={})
            assert r.status_code == 401, f"{method} {path}: {r.status_code}"


def test_read_key_changes_nothing(client, auth, reader):
    made = client.post("/tags", headers=auth, json={"name": "keep"}).json()
    assert client.delete(f"/tags/{made['id']}", headers=reader).status_code == 403
    assert client.post("/tags", headers=reader, json={"name": "new"}).status_code == 403
    assert [t["name"] for t in client.get("/tags", headers=reader).json()] == ["keep"]


def test_full_key_still_reads_and_writes(client, auth):
    made = client.post("/tags", headers=auth, json={"name": "mine"})
    assert made.status_code == 201
    assert client.delete(f"/tags/{made.json()['id']}", headers=auth).status_code == 204


def test_without_a_read_key_set_nothing_new_is_accepted(client, monkeypatch, auth):
    monkeypatch.setattr(config, "API_READ_ONLY_KEY", "")
    assert client.get("/tags", headers={"X-API-KEY": READ_KEY}).status_code == 401
    assert client.get("/tags", headers={"X-API-KEY": ""}).status_code == 401
    assert client.get("/tags", headers=auth).status_code == 200


def test_read_key_works_on_its_own(client, monkeypatch, reader):
    monkeypatch.setattr(config, "API_KEY", "")
    assert client.get("/tags", headers=reader).status_code == 200
    assert client.post("/tags", headers=reader, json={"name": "x"}).status_code == 403


def test_no_keys_set_turns_the_api_off(client, monkeypatch):
    monkeypatch.setattr(config, "API_KEY", "")
    monkeypatch.setattr(config, "API_READ_ONLY_KEY", "")
    assert client.get("/tags", headers={"X-API-KEY": "anything"}).status_code == 503


def test_the_same_value_for_both_keeps_full_access(client, monkeypatch, auth):
    monkeypatch.setattr(config, "API_READ_ONLY_KEY", config.API_KEY)
    assert client.post("/tags", headers=auth, json={"name": "x"}).status_code == 201


def test_a_key_with_unusual_characters_is_refused_not_an_error(client):
    r = client.get("/tags", headers={"X-API-KEY": "kéy".encode("latin-1")})
    assert r.status_code == 401
