from datetime import date, datetime, timezone

import pytest
from fastapi.testclient import TestClient

from backend.main import create_app
from backend.models import (
    BULK_LIMIT,
    CAVEAT,
    CinCheckResponse,
    CompanyRecord,
    RegistryResult,
    SourceFreshness,
    Verdict,
)
from backend.registry import RegistryUnavailable, UnconfiguredRegistry

VALID = "U72200DL2019PTC123456"  # made up
BAD_YEAR = "U72200DL2O19PTC123456"
DEV_ORIGIN = "http://localhost:5173"

FRESHNESS = SourceFreshness(
    snapshot_date=date(2026, 12, 1),
    fetched_at=datetime(2026, 12, 31, tzinfo=timezone.utc),
    stale=True,
)
FOUND = RegistryResult(company=CompanyRecord(name="TEST LTD"), freshness=FRESHNESS)
MISSING = RegistryResult(company=None, freshness=FRESHNESS)


class FakeRegistry:
    """Returns or raises `outcome`, and records what it was asked."""

    def __init__(self, outcome):
        self.outcome = outcome
        self.calls = []

    async def lookup(self, cin):
        self.calls.append(cin)
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


def client_for(outcome):
    registry = FakeRegistry(outcome)
    return TestClient(create_app(registry)), registry


@pytest.fixture
def client():
    return TestClient(create_app(UnconfiguredRegistry()))


def assert_error(response, status, code):
    assert response.status_code == status
    assert response.json().keys() == {"error"}
    error = response.json()["error"]
    assert error.keys() == {"code", "message", "request_id", "details"}
    assert error["code"] == code
    assert error["request_id"] == response.headers["X-Request-ID"]
    return error


# Verdicts


@pytest.mark.parametrize("raw", [BAD_YEAR, "AAB-1234", "hello", "%20", "U72/200"])
def test_invalid_input_never_reaches_the_registry(raw):
    client, registry = client_for(AssertionError("registry was called"))
    response = client.get(f"/cin/{raw}")
    assert response.status_code == 200
    assert response.json()["verdict"] == "INVALID_FORMAT"
    assert response.json()["source_freshness"] is None
    assert registry.calls == []


def test_invalid_field_is_reported_with_the_parts_that_decoded(client):
    body = client.get(f"/cin/{BAD_YEAR}").json()
    assert [f["field"] for f in body["fields"] if f["status"] == "error"] == ["year"]
    assert body["decoded"]["year"] is None
    assert body["decoded"]["state_name"] == "Delhi"


def test_llpin_keeps_its_own_message(client):
    body = client.get("/cin/AAB-1234").json()
    assert body["input_error"]["code"] == "LOOKS_LIKE_LLPIN"


def test_found():
    client, registry = client_for(FOUND)
    body = client.get(f"/cin/%20{VALID.lower()}%20").json()
    assert body["verdict"] == "FOUND"
    assert body["company"]["name"] == "TEST LTD"
    assert body["company"]["status"] is None
    assert body["source_freshness"] == {
        "snapshot_date": "2026-12-01",
        "fetched_at": "2026-12-31T00:00:00Z",
        "stale": True,
    }
    assert registry.calls == [VALID]


def test_not_found():
    client, _ = client_for(MISSING)
    body = client.get(f"/cin/{VALID}").json()
    assert body["verdict"] == "NOT_FOUND"
    assert body["company"] is None
    assert body["source_freshness"]["stale"] is True


def test_unavailable_still_returns_decoded_fields():
    client, _ = client_for(RegistryUnavailable("timed out"))
    response = client.get(f"/cin/{VALID}")
    body = response.json()
    assert response.status_code == 200
    assert body["verdict"] == "LOOKUP_UNAVAILABLE"
    assert body["decoded"]["serial"] == "123456"
    assert body["source_freshness"] is None
    assert "timed out" not in response.text


def test_unconfigured_app_does_not_claim_not_found(client):
    assert client.get(f"/cin/{VALID}").json()["verdict"] == "LOOKUP_UNAVAILABLE"


def test_unknown_code_warns_and_is_still_looked_up():
    client, registry = client_for(FOUND)
    body = client.get("/cin/U72200ZZ2019PTC123456").json()
    assert body["verdict"] == "FOUND"
    assert len(body["warnings"]) == 1
    assert len(registry.calls) == 1


@pytest.mark.parametrize("outcome", [FOUND, MISSING, RegistryUnavailable()])
def test_every_verdict_has_the_same_keys_and_caveat(outcome):
    client, _ = client_for(outcome)
    for raw in (VALID, BAD_YEAR):
        body = client.get(f"/cin/{raw}").json()
        assert body.keys() == CinCheckResponse.model_fields.keys()
        assert body["caveat"] == CAVEAT


# Bulk


def test_valid_bulk_request_is_not_implemented(client):
    response = client.post("/cin/bulk", json={"cins": [VALID] * BULK_LIMIT})
    assert_error(response, 501, "NOT_IMPLEMENTED")


@pytest.mark.parametrize(
    "body", [{}, {"cins": []}, {"cins": [VALID] * (BULK_LIMIT + 1)}, {"cins": [1]}]
)
def test_bad_bulk_request(client, body):
    error = assert_error(
        client.post("/cin/bulk", json=body), 422, "INVALID_REQUEST"
    )
    assert error["details"][0]["location"].startswith("body.cins")


def test_malformed_json(client):
    response = client.post(
        "/cin/bulk", content="{", headers={"Content-Type": "application/json"}
    )
    assert_error(response, 422, "INVALID_REQUEST")


# Errors and request IDs


def test_unknown_route(client):
    assert_error(client.get("/nope"), 404, "ROUTE_NOT_FOUND")


def test_wrong_method_keeps_the_allow_header(client):
    response = client.delete(f"/cin/{VALID}")
    assert_error(response, 405, "METHOD_NOT_ALLOWED")
    assert "GET" in response.headers["Allow"]


def test_unexpected_error_is_hidden_logged_and_readable_by_the_browser(caplog):
    client, _ = client_for(RuntimeError("secret detail"))
    response = client.get(f"/cin/{VALID}", headers={"Origin": DEV_ORIGIN})
    error = assert_error(response, 500, "INTERNAL_ERROR")
    assert "secret detail" not in response.text
    assert response.headers["Access-Control-Allow-Origin"] == DEV_ORIGIN
    assert error["request_id"] in caplog.text
    assert "secret detail" in caplog.text


def test_request_ids_are_generated_and_differ(client):
    ids = {client.get(f"/cin/{VALID}").headers["X-Request-ID"] for _ in range(3)}
    assert len(ids) == 3


def test_safe_request_id_is_kept(client):
    response = client.get("/nope", headers={"X-Request-ID": "web-42"})
    assert assert_error(response, 404, "ROUTE_NOT_FOUND")["request_id"] == "web-42"


@pytest.mark.parametrize("bad", ["", "a b", "x" * 65, "<script>"])
def test_unsafe_request_id_is_replaced(client, bad):
    response = client.get("/nope", headers={"X-Request-ID": bad})
    assert response.headers["X-Request-ID"] not in ("", bad)


# CORS


def preflight(client, origin):
    return client.options(
        "/cin/bulk",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,x-request-id",
        },
    )


def test_dev_origin_is_allowed(client):
    response = preflight(client, DEV_ORIGIN)
    assert response.status_code == 200
    assert response.headers["Access-Control-Allow-Origin"] == DEV_ORIGIN
    actual = client.get(f"/cin/{VALID}", headers={"Origin": DEV_ORIGIN})
    assert "X-Request-ID" in actual.headers["Access-Control-Expose-Headers"]


def test_other_origins_are_not_allowed(client):
    response = preflight(client, "https://evil.example")
    assert "Access-Control-Allow-Origin" not in response.headers


def test_origins_can_be_configured(monkeypatch):
    monkeypatch.setenv("CORS_ORIGINS", "https://a.example, https://b.example")
    client = TestClient(create_app())
    for origin, allowed in [("https://b.example", True), (DEV_ORIGIN, False)]:
        headers = preflight(client, origin).headers
        assert ("Access-Control-Allow-Origin" in headers) is allowed


# OpenAPI


def test_openapi_has_a_valid_example_for_each_verdict(client):
    paths = client.get("/openapi.json").json()["paths"]
    content = paths["/cin/{cin}"]["get"]["responses"]["200"]["content"]
    examples = content["application/json"]["examples"]
    assert examples.keys() == {v.value for v in Verdict}
    for name, example in examples.items():
        assert CinCheckResponse.model_validate(example["value"]).verdict == name


def test_openapi_documents_the_error_envelope(client):
    paths = client.get("/openapi.json").json()["paths"]
    responses = paths["/cin/bulk"]["post"]["responses"]
    assert responses.keys() == {"200", "422", "500", "501"}
    for status in ("422", "500", "501"):
        schema = responses[status]["content"]["application/json"]["schema"]
        assert schema["$ref"].endswith("/ErrorEnvelope")
