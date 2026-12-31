import asyncio
import logging
import sqlite3
import time
from contextlib import closing
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi.testclient import TestClient

from backend.main import create_app
from backend.registry import (
    Batch,
    CompanyCache,
    DataGovRegistry,
    UnconfiguredRegistry,
    registry_from_env,
)

CIN = "U72200DL2019PTC123456"  # made up
API_KEY = "test-secret-key"
START = datetime(2026, 12, 31, 12, 0, tzinfo=timezone.utc)
RECORD = {
    "CIN": CIN,
    "CompanyName": "TEST FIXTURE PRIVATE LIMITED",
    "CompanyStatus": "Active",
    "CompanyRegistrationdate_date": "2019-04-01",
    "Registered_Office_Address": "1 TEST ROAD,New Delhi,Delhi,110001-India",
    "AuthorizedCapital": "500000.00",
    "PaidupCapital": "100000.00",
    "nic_code": "NA",
}


def payload(*records, **overrides):
    body = {
        "status": "ok",
        "total": len(records),
        "count": len(records),
        "updated_date": "13/10/2026",
        "records": list(records),
    }
    return httpx.Response(200, json=body | overrides)


class Upstream:
    """A mocked data.gov.in. Each reply is a response or an exception to raise.

    The last reply repeats.
    """

    def __init__(self, *replies):
        self.replies = list(replies)
        self.requests = []

    def __call__(self, request):
        self.requests.append(request)
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(reply, Exception):
            raise reply
        return httpx.Response(reply.status_code, content=reply.content)


class Harness:
    def __init__(self, cache_path):
        self.now = START
        self.cache_path = cache_path
        self.upstream = Upstream(payload(RECORD))
        registry = DataGovRegistry(
            API_KEY,
            "test-resource",
            CompanyCache(cache_path),
            timedelta(hours=24),
            transport=httpx.MockTransport(lambda request: self.upstream(request)),
            retry_delays=(0, 0),
            now=lambda: self.now,
        )
        self.client = TestClient(create_app(registry))

    def replies(self, *replies):
        self.upstream = Upstream(*replies)

    def check(self, cin=CIN):
        response = self.client.get(f"/cin/{cin}")
        assert response.status_code == 200
        return response.json()

    def cached_rows(self):
        with closing(sqlite3.connect(self.cache_path)) as db:
            return db.execute("SELECT * FROM company_cache").fetchall()


@pytest.fixture
def app(tmp_path):
    return Harness(tmp_path / "cache.db")


# Upstream answers


def test_found_is_normalized(app):
    body = app.check()
    assert body["verdict"] == "FOUND"
    assert body["company"] == {
        "name": "TEST FIXTURE PRIVATE LIMITED",
        "status": "Active",
        "registration_date": "2019-04-01",
        "registered_address": "1 TEST ROAD,New Delhi,Delhi,110001-India",
        "authorized_capital": "500000.00",
        "paid_up_capital": "100000.00",
    }
    assert body["source_freshness"] == {
        "snapshot_date": "2026-10-13",
        "fetched_at": "2026-12-31T12:00:00Z",
        "stale": False,
    }


def test_request_filters_by_canonical_cin(app):
    app.check(CIN.lower())
    (request,) = app.upstream.requests
    assert request.url.host == "api.data.gov.in"
    assert request.url.path == "/resource/test-resource"
    assert dict(request.url.params) == {
        "api-key": API_KEY,
        "format": "json",
        "limit": "1",
        "filters[CIN]": CIN,
    }


def test_request_does_not_use_the_library_default_agent(app):
    # data.gov.in never answers "python-httpx/...".
    app.check()
    (request,) = app.upstream.requests
    assert request.headers["User-Agent"].startswith("cin-checker/")


def test_each_failed_attempt_is_logged_with_its_reason(app, caplog):
    app.replies(httpx.ReadTimeout("slow"), httpx.Response(502), payload(RECORD))
    assert app.check()["verdict"] == "FOUND"
    assert "ReadTimeout, trying again" in caplog.text
    assert "HTTP 502, trying again" in caplog.text


def test_missing_or_bad_values_become_null(app):
    app.replies(
        payload(
            {
                "CIN": CIN,
                "CompanyName": " NA ",
                "CompanyRegistrationdate_date": "soon",
                "AuthorizedCapital": "NaN",
                "PaidupCapital": "",
            },
            updated_date=None,
        )
    )
    body = app.check()
    assert body["verdict"] == "FOUND"
    assert set(body["company"].values()) == {None}
    assert body["source_freshness"]["snapshot_date"] is None


def test_not_found(app):
    app.replies(payload())
    body = app.check()
    assert body["verdict"] == "NOT_FOUND"
    assert body["company"] is None
    assert body["source_freshness"]["snapshot_date"] == "2026-10-13"


def test_invalid_cin_makes_no_request_and_no_cache_file(app):
    assert app.check("U72200DL2O19PTC123456")["verdict"] == "INVALID_FORMAT"
    assert app.upstream.requests == []
    assert not app.cache_path.exists()


# Cache


def test_cache_table_has_the_agreed_columns(app):
    app.check()
    with closing(sqlite3.connect(app.cache_path)) as db:
        columns = db.execute("PRAGMA table_info(company_cache)").fetchall()
    assert [(c[1], c[5]) for c in columns] == [
        ("cin", 1), ("record_json", 0), ("fetched_at", 0),
    ]


@pytest.mark.parametrize("reply", [payload(RECORD), payload()])
def test_cache_hit_makes_no_second_request(app, reply):
    app.replies(reply)
    first = app.check()
    app.now += timedelta(hours=23, minutes=59)
    assert app.check() == first
    assert len(app.upstream.requests) == 1


def test_expired_entry_is_fetched_again_and_replaced(app):
    app.check()
    app.now += timedelta(hours=24)
    app.replies(payload(RECORD | {"CompanyStatus": "Strike Off"}))
    body = app.check()
    assert body["company"]["status"] == "Strike Off"
    assert body["source_freshness"]["fetched_at"] == "2027-01-01T12:00:00Z"
    assert body["source_freshness"]["stale"] is False
    assert len(app.cached_rows()) == 1


@pytest.mark.parametrize(
    "failure",
    [httpx.Response(429), httpx.Response(503), httpx.ConnectTimeout("slow")],
)
def test_expired_entry_is_served_as_stale_when_upstream_fails(app, failure):
    fresh = app.check()
    app.now += timedelta(days=3)
    app.replies(failure)
    body = app.check()
    assert body["verdict"] == "FOUND"
    assert body["company"] == fresh["company"]
    assert body["source_freshness"] == fresh["source_freshness"] | {"stale": True}


def test_stale_entry_is_refreshed_once_upstream_recovers(app):
    app.check()
    app.now += timedelta(days=3)
    app.replies(httpx.Response(429), payload(RECORD))
    assert app.check()["source_freshness"]["stale"] is True
    assert app.check()["source_freshness"]["stale"] is False


@pytest.mark.parametrize("damaged", ["not json", "[]", '{"company": 5}'])
def test_damaged_cache_row_is_a_miss(app, damaged):
    app.check()
    with closing(sqlite3.connect(app.cache_path)) as db, db:
        db.execute("UPDATE company_cache SET record_json = ?", (damaged,))
    assert app.check()["verdict"] == "FOUND"
    assert len(app.upstream.requests) == 2


def test_unusable_cache_does_not_fail_the_lookup(tmp_path):
    app = Harness(tmp_path / "missing-folder" / "cache.db")
    assert app.check()["verdict"] == "FOUND"


# Upstream failures


@pytest.mark.parametrize(
    ("failure", "attempts"),
    [
        (httpx.Response(500), 3),
        (httpx.ReadTimeout("slow"), 3),
        (httpx.ConnectError("down"), 3),
        (httpx.Response(429), 1),
        (httpx.Response(403), 1),
    ],
)
def test_unavailable_keeps_decoded_fields_and_bounds_retries(app, failure, attempts):
    app.replies(failure)
    body = app.check()
    assert body["verdict"] == "LOOKUP_UNAVAILABLE"
    assert body["decoded"]["state_name"] == "Delhi"
    assert body["decoded"]["serial"] == "123456"
    assert body["company"] is None
    assert body["source_freshness"] is None
    assert len(app.upstream.requests) == attempts
    assert app.cached_rows() == []


def test_retry_recovers_from_a_brief_failure(app):
    app.replies(httpx.Response(502), httpx.ReadTimeout("slow"), payload(RECORD))
    assert app.check()["verdict"] == "FOUND"
    assert len(app.upstream.requests) == 3


@pytest.mark.parametrize(
    "reply",
    [
        httpx.Response(200, text="<html>maintenance</html>"),
        httpx.Response(200, json=[]),
        httpx.Response(200, json={"status": "error", "message": "bad key"}),
        payload(status="error"),
        payload(total=5),
        payload(total=None),
        payload(RECORD | {"CIN": "U99999MH2001PTC000001"}),
        payload("not a record"),
    ],
)
def test_doubtful_answers_are_never_reported_as_found_or_not_found(app, reply):
    app.replies(reply)
    assert app.check()["verdict"] == "LOOKUP_UNAVAILABLE"
    assert app.cached_rows() == []


def test_total_time_is_bounded(tmp_path):
    async def hang(request):
        await asyncio.sleep(30)

    registry = DataGovRegistry(
        API_KEY,
        "test-resource",
        CompanyCache(tmp_path / "cache.db"),
        timedelta(hours=24),
        transport=httpx.MockTransport(hang),
        total_timeout=0.05,
    )
    body = TestClient(create_app(registry)).get(f"/cin/{CIN}").json()
    assert body["verdict"] == "LOOKUP_UNAVAILABLE"


# Bulk


def bulk_cins(count):
    return [f"U72200DL2019PTC{i:06}" for i in range(count)]


class BulkHarness:
    """`handler(cin)` plays data.gov.in and may be slow."""

    def __init__(self, tmp_path, monkeypatch, handler, *, timeout=30.0):
        self.running = self.peak = 0
        self.requested = []
        self.now = START

        async def upstream(request):
            cin = request.url.params["filters[CIN]"]
            self.requested.append(cin)
            self.running += 1
            self.peak = max(self.peak, self.running)
            try:
                return await handler(cin)
            finally:
                self.running -= 1

        monkeypatch.setattr(
            "backend.main.Batch", lambda: Batch(concurrency=3, timeout=timeout)
        )
        registry = DataGovRegistry(
            API_KEY,
            "test-resource",
            CompanyCache(tmp_path / "cache.db"),
            timedelta(hours=24),
            transport=httpx.MockTransport(upstream),
            retry_delays=(0, 0),
            now=lambda: self.now,
        )
        self.client = TestClient(create_app(registry))

    def check(self, cins):
        response = self.client.post("/cin/bulk", json={"cins": cins})
        assert response.status_code == 200
        return response.json()


async def answer(cin):
    await asyncio.sleep(0.01)
    return payload(RECORD | {"CIN": cin})


def test_bulk_limits_concurrent_requests(tmp_path, monkeypatch):
    app = BulkHarness(tmp_path, monkeypatch, answer)
    assert app.check(bulk_cins(20))["summary"]["found"] == 20
    assert app.peak == 3


def test_one_stuck_lookup_does_not_hold_up_the_rest(tmp_path, monkeypatch):
    cins = bulk_cins(12)

    async def one_hangs(cin):
        if cin == cins[0]:
            await asyncio.sleep(60)
        return await answer(cin)

    app = BulkHarness(tmp_path, monkeypatch, one_hangs, timeout=1.0)
    started = time.monotonic()
    body = app.check(cins)
    assert time.monotonic() - started < 3
    assert body["results"][0]["verdict"] == "LOOKUP_UNAVAILABLE"
    assert body["summary"]["found"] == 11


def test_dead_source_ends_at_the_batch_timeout_and_cached_rows_survive(
    tmp_path, monkeypatch
):
    cins = bulk_cins(30)
    healthy = True

    async def upstream(cin):
        if not healthy:
            await asyncio.sleep(60)
        return await answer(cin)

    app = BulkHarness(tmp_path, monkeypatch, upstream, timeout=0.5)
    app.check(cins[-2:-1])  # will be expired
    app.now += timedelta(hours=25)
    app.check(cins[-1:])  # will still be fresh
    healthy = False
    started = time.monotonic()
    body = app.check(cins)
    assert time.monotonic() - started < 3
    assert body["summary"]["found"] == 2
    assert body["summary"]["lookup_unavailable"] == 28
    assert body["results"][-2]["source_freshness"]["stale"] is True
    assert body["results"][-1]["source_freshness"]["stale"] is False


def test_rate_limit_stops_further_requests_in_the_batch(tmp_path, monkeypatch):
    async def limited(cin):
        return httpx.Response(429)

    app = BulkHarness(tmp_path, monkeypatch, limited)
    assert app.check(bulk_cins(50))["summary"]["lookup_unavailable"] == 50
    first = len(app.requested)
    assert first <= 3
    app.check(bulk_cins(50))
    assert len(app.requested) > first, "the next batch tries again"


def test_calls_per_minute_are_capped_for_everyone_together(tmp_path):
    requests = []
    now = START

    def upstream(request):
        requests.append(request)
        return payload(RECORD | {"CIN": request.url.params["filters[CIN]"]})

    registry = DataGovRegistry(
        API_KEY,
        "test-resource",
        CompanyCache(tmp_path / "cache.db"),
        timedelta(hours=24),
        transport=httpx.MockTransport(upstream),
        max_calls_per_minute=4,
        now=lambda: now,
    )
    client = TestClient(create_app(registry))

    def verdict(cin):
        return client.get(f"/cin/{cin}").json()["verdict"]

    cins = bulk_cins(7)
    results = client.post("/cin/bulk", json={"cins": cins[:6]}).json()["results"]
    found = [r["cin"] for r in results if r["verdict"] == "FOUND"]
    assert len(found) == 4
    assert verdict(cins[6]) == "LOOKUP_UNAVAILABLE"
    assert verdict(found[0]) == "FOUND", "cached answers do not count"
    assert len(requests) == 4
    now += timedelta(minutes=1)
    assert verdict(cins[6]) == "FOUND"


def test_api_key_is_never_logged_or_returned(app, caplog):
    caplog.set_level(logging.INFO)
    app.check()
    app.replies(httpx.Response(403))
    response = app.client.get("/cin/U72200DL2019PTC654321")
    assert "HTTP 403" in caplog.text
    assert API_KEY not in caplog.text + response.text


# Configuration


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("DATAGOV_API_KEY", API_KEY)
    monkeypatch.setenv("DATAGOV_RESOURCE_ID", "test-resource")
    monkeypatch.setenv("CACHE_DB_PATH", str(tmp_path / "cache.db"))
    monkeypatch.delenv("CACHE_TTL_HOURS", raising=False)
    return monkeypatch


def test_configured_from_env(env):
    env.setenv("CACHE_TTL_HOURS", "1.5")
    registry = registry_from_env()
    assert isinstance(registry, DataGovRegistry)
    assert registry._ttl == timedelta(hours=1.5)


@pytest.mark.parametrize("name", ["DATAGOV_API_KEY", "DATAGOV_RESOURCE_ID"])
@pytest.mark.parametrize("value", [None, "  "])
def test_missing_setting_means_unconfigured(env, caplog, name, value):
    env.delenv(name) if value is None else env.setenv(name, value)
    assert isinstance(registry_from_env(), UnconfiguredRegistry)
    assert "is not set" in caplog.text


@pytest.mark.parametrize("value", ["0", "-1", "nan", "inf", "a day"])
def test_bad_ttl_stops_startup(env, value):
    env.setenv("CACHE_TTL_HOURS", value)
    with pytest.raises(ValueError, match="CACHE_TTL_HOURS"):
        registry_from_env()
