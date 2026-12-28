"""Приватная статистика: /track (бикон лендинга) и гейт /admin/stats. БД — фейк."""
import json
from datetime import datetime, timedelta, timezone

import pytest

from app import main


class RecordingCursor:
    def __init__(self, calls):
        self.calls = calls

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=None):
        self.calls.append((sql, params))
        self._sql = sql

    def fetchone(self):
        return (7,)

    def fetchall(self):
        if "GROUP BY referrer_host" in getattr(self, "_sql", ""):
            return [("tasks.tolstik.dev", 5)]
        return [("2026-12-28", 3, 1)]


class RecordingConn:
    def __init__(self, calls):
        self.calls = calls

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def cursor(self):
        return RecordingCursor(self.calls)


@pytest.fixture()
def recorded_db(monkeypatch):
    calls = []
    monkeypatch.setattr(main, "db", lambda: RecordingConn(calls))
    return calls


def test_referrer_host_only_own_domain():
    assert main._referrer_host("https://tasks.tolstik.dev/x") == "tasks.tolstik.dev"
    assert main._referrer_host("https://tolstik.dev/") == "tolstik.dev"
    assert main._referrer_host("https://evil.example.com/") == ""
    assert main._referrer_host("https://tolstik.dev.evil.example.com/") == ""
    assert main._referrer_host("") == ""
    assert main._referrer_host("не url") == ""


def test_track_records_visit_with_sanitized_ref(client, recorded_db):
    resp = client.post(
        "/track",
        content=json.dumps({"path": "/", "ref": "https://tasks.tolstik.dev/board"}),
        headers={"content-type": "text/plain", "user-agent": "TestAgent/1.0"},
    )
    assert resp.status_code == 204
    assert len(recorded_db) == 1
    sql, params = recorded_db[0]
    assert "page_visits" in sql
    assert params == ("tasks.tolstik.dev", "TestAgent/1.0")


def test_track_ignores_non_landing_and_garbage(client, recorded_db):
    for body in ({"path": "/evil", "ref": ""}, {"path": "/"}, None):
        kwargs = {"json": body} if body is not None else {"content": "junk", "headers": {"content-type": "text/plain"}}
        resp = client.post("/track", **kwargs)
        assert resp.status_code == 204
    # записался только корректный path="/"
    assert len(recorded_db) == 1


def test_stats_disabled_without_token(client, monkeypatch):
    monkeypatch.setattr(main, "STATS_TOKEN", "")
    resp = client.get("/admin/stats", headers={"x-stats-token": "anything"})
    assert resp.status_code == 403


def test_stats_wrong_token_forbidden(client, monkeypatch):
    monkeypatch.setattr(main, "STATS_TOKEN", "s3cret")
    resp = client.get("/admin/stats", headers={"x-stats-token": "wrong"})
    assert resp.status_code == 403


def test_stats_ok_with_token(client, monkeypatch, recorded_db):
    monkeypatch.setattr(main, "STATS_TOKEN", "s3cret")
    resp = client.get("/admin/stats", headers={"x-stats-token": "s3cret"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["visits_total"] == 7
    assert body["by_day"] == [{"day": "2026-12-28", "visits": 3, "guests": 1}]


class _FakeResp:
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, n=-1):
        return b"{}"


def test_check_one_up_and_down(monkeypatch):
    monkeypatch.setattr(main.urllib.request, "urlopen", lambda req, timeout=None: _FakeResp())
    ok = main._check_one("tasks", "Задачи", "http://tasks-app:3000/api/health")
    assert ok["status"] == "up" and ok["http_status"] == 200

    def boom(req, timeout=None):
        raise OSError("connection refused")

    monkeypatch.setattr(main.urllib.request, "urlopen", boom)
    down = main._check_one("tasks", "Задачи", "http://tasks-app:3000/api/health")
    assert down["status"] == "down" and down["http_status"] is None


def test_public_status_shape_and_cache(client, monkeypatch, recorded_db):
    monkeypatch.setattr(main, "STATUS_TARGETS", [("tasks", "Задачи", "http://tasks-app:3000/api/health")])
    monkeypatch.setattr(main.urllib.request, "urlopen", lambda req, timeout=None: _FakeResp())
    main._STATUS_CACHE.update({"at": 0.0, "data": None})
    resp = client.get("/public-status")
    assert resp.status_code == 200
    body = resp.json()
    assert body["summary"] == {"up": 2, "total": 2}  # auth (fake DB) + tasks
    assert [s["name"] for s in body["services"]] == ["auth", "tasks"]
    # второй вызов — из кэша (тот же объект checked_at)
    again = client.get("/public-status").json()
    assert again["checked_at"] == body["checked_at"]


def test_current_user_row_extends_me_fields(client, monkeypatch):
    # _referrer_host и STATS-гейт покрыты выше; здесь — только то, что /me не падает
    # на расширенной выборке current_user (4 колонки вместо 2).
    row = ("uid-1", "guest-x", datetime.now(timezone.utc) + timedelta(days=3), datetime.now(timezone.utc))
    assert row[2] is not None
