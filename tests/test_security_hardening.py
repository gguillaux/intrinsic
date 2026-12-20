"""
Unit tests for security hardening:
  - Security headers middleware
  - Optional ADMIN_API_KEY guard on mutating/refresh endpoints
  - CacheConfigRequest bounds (1..720)
  - Ticker regex validation & max-count cap
  - Generic 500 error handling on /valuation/{ticker}
  - Form 4 XML size cap
"""
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.api.routes import MAX_TICKERS_PER_REQUEST, parse_tickers
from app.main import app
from app.services.sec_insider_service import parse_form4_xml


def test_security_headers_present():
    client = TestClient(app)
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.headers.get("X-Content-Type-Options") == "nosniff"
    assert resp.headers.get("X-Frame-Options") == "DENY"
    assert resp.headers.get("Referrer-Policy") == "no-referrer"


def test_admin_api_key_blocks_unauthenticated_mutations(monkeypatch):
    monkeypatch.setenv("ADMIN_API_KEY", "super-secret-key")
    client = TestClient(app)

    # Missing key -> 401
    assert client.post("/api/cache/config", json={"hours": 12}).status_code == 401
    assert client.post("/api/cache/clear").status_code == 401
    assert client.post("/api/news/enrich", json={"tickers": ["PETR4"]}).status_code == 401
    assert client.get("/api/indices/IBOV?refresh=true").status_code == 401

    # Wrong key -> 401
    assert client.post("/api/cache/config", json={"hours": 12}, headers={"X-API-Key": "wrong"}).status_code == 401

    # Valid key -> 200
    resp = client.post(
        "/api/cache/config",
        json={"hours": 12},
        headers={"X-API-Key": "super-secret-key"},
    )
    assert resp.status_code == 200


def test_cache_config_hours_bounds():
    client = TestClient(app)
    assert client.post("/api/cache/config", json={"hours": 0}).status_code == 422
    assert client.post("/api/cache/config", json={"hours": -5}).status_code == 422
    assert client.post("/api/cache/config", json={"hours": 9999}).status_code == 422


def test_parse_tickers_validates_and_caps():
    bad_input = "PETR4.SA, <script>alert(1)</script>, ../etc/passwd, VALE3, PETR4.SA"
    assert parse_tickers(bad_input) == ["PETR4.SA", "VALE3"]

    huge = ",".join(f"TK{i:03d}" for i in range(300))
    assert len(parse_tickers(huge)) == MAX_TICKERS_PER_REQUEST


@patch("app.api.routes.evaluate_ticker", side_effect=RuntimeError("/secret/internal/path exploded"))
def test_valuation_500_does_not_leak_internal_details(_mock_eval):
    client = TestClient(app)
    resp = client.get("/api/valuation/AAPL")
    assert resp.status_code == 500
    assert "/secret/internal/path" not in resp.text
    assert resp.json()["detail"] == "Internal valuation error."


def test_form4_xml_rejects_oversized_payload():
    huge_xml = "<ownershipDocument>" + ("A" * 2_100_000) + "</ownershipDocument>"
    assert parse_form4_xml(huge_xml) == []
