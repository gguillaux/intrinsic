"""
Unit tests for the B3 Indices Explorer endpoints:
  - GET /api/indices/{name} (IFIX -> br-fiis, IBOV -> br-stocks)
  - GET /api/fiis/br?index=IFIX
"""
import datetime
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import app


@patch("app.api.routes.get_index_composition")
def test_get_index_details_ifix_targets_br_fiis(mock_comp):
    mock_comp.return_value = [
        {"ticker": "KNIP11.SA", "weight": 6.82, "last_updated": datetime.datetime(2026, 12, 20, 9, 0)},
        {"ticker": "HGLG11.SA", "weight": 4.10, "last_updated": datetime.datetime(2026, 12, 20, 9, 0)},
    ]
    client = TestClient(app)
    resp = client.get("/api/indices/ifix")
    assert resp.status_code == 200
    body = resp.json()
    assert body["index"] == "IFIX"
    assert body["target_tab"] == "br-fiis"
    assert body["count"] == 2
    assert body["constituents"][0] == {"ticker": "KNIP11.SA", "weight": 6.82}


@patch("app.api.routes.get_index_composition")
def test_get_index_details_ibov_targets_br_stocks(mock_comp):
    mock_comp.return_value = [
        {"ticker": "VALE3.SA", "weight": 12.1, "last_updated": datetime.datetime(2026, 12, 20, 9, 0)},
    ]
    client = TestClient(app)
    resp = client.get("/api/indices/IBOV")
    assert resp.status_code == 200
    body = resp.json()
    assert body["index"] == "IBOV"
    assert body["target_tab"] == "br-stocks"
    assert body["count"] == 1


@patch("app.api.routes.enrich_fii_metrics", side_effect=lambda rows, **kw: rows)
@patch("app.api.routes.fetch_many_reits", return_value=[{"ticker": "HGLG11.SA", "price": 155.0}])
@patch("app.api.routes.get_macro_rates", return_value={"selic": 14.25})
@patch("app.api.routes.get_index_composition")
def test_br_fiis_accepts_index_param(mock_comp, _mock_macro, mock_fetch, _mock_enrich):
    mock_comp.return_value = [{"ticker": "HGLG11.SA", "weight": 4.1}]
    client = TestClient(app)
    resp = client.get("/api/fiis/br?index=IFIX")
    assert resp.status_code == 200
    mock_comp.assert_called_once_with("IFIX")
    mock_fetch.assert_called_once()
    assert mock_fetch.call_args[0][0] == ["HGLG11.SA"]
