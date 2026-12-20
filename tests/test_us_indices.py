"""
Unit tests for US Market Indices:
  - SSGA SPDR XLSX parser (ticker cleanup, BRK.B -> BRK-B, cash row filtering)
  - Nasdaq-100 JSON market-cap weight calculation
  - /api/indices/{name} for US Stocks & US REITs
  - /api/stocks/us?index=... and /api/reits/us?index=...
"""
import io
from unittest.mock import patch

import openpyxl
from fastapi.testclient import TestClient

from app.main import app
from app.services.us_index_service import parse_nasdaq100_json, parse_ssga_xlsx_bytes


def _make_ssga_xlsx(rows) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Fund Name:", "SPDR Test ETF"])
    ws.append(["Name", "Ticker", "Identifier", "SEDOL", "Weight", "Sector"])
    for r in rows:
        ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


class TestUsIndexParsers:
    def test_parse_ssga_xlsx_normalizes_and_filters_cash(self):
        xlsx = _make_ssga_xlsx([
            ["APPLE INC", "AAPL", "x", "y", 7.25, "Tech"],
            ["BERKSHIRE HATHAWAY", "BRK.B", "x", "y", 2.10, "Financials"],
            ["US DOLLAR", "USD", "x", "y", 0.35, "-"],
            ["CASH", "-", "x", "y", 0.10, "-"],
        ])
        parsed = parse_ssga_xlsx_bytes(xlsx)
        assert parsed == [("AAPL", 7.25), ("BRK-B", 2.1)]

    def test_parse_nasdaq100_json_computes_mcap_weights(self):
        payload = {
            "data": {
                "data": {
                    "rows": [
                        {"symbol": "AAPL", "marketCap": "3,000,000"},
                        {"symbol": "MSFT", "marketCap": "2,000,000"},
                    ]
                }
            }
        }
        parsed = parse_nasdaq100_json(payload)
        assert parsed == [("AAPL", 60.0), ("MSFT", 40.0)]


class TestUsIndexRoutes:
    @patch("app.api.routes.get_us_index_composition")
    def test_indices_route_returns_us_reits_target_tab(self, mock_comp):
        mock_comp.return_value = [{"ticker": "PLD", "weight": 8.5, "last_updated": "2026-12-20T09:00:00"}]
        client = TestClient(app)
        resp = client.get("/api/indices/RWR")
        assert resp.status_code == 200
        body = resp.json()
        assert body["market"] == "US"
        assert body["target_tab"] == "us-reits"
        assert body["constituents"] == [{"ticker": "PLD", "weight": 8.5}]

    @patch("app.api.routes.calculate_ranking", side_effect=lambda rows, t: rows)
    @patch("app.api.routes.apply_magic_formula")
    @patch("app.api.routes.fetch_many_stocks", return_value=[{"ticker": "AAPL", "price": 200.0}])
    @patch("app.api.routes.get_us_index_composition")
    def test_us_stocks_accepts_index_and_top(self, mock_comp, mock_fetch, _mock_mf, _mock_rank):
        mock_comp.return_value = [{"ticker": f"T{i}", "weight": 10.0 - i} for i in range(5)]
        client = TestClient(app)
        resp = client.get("/api/stocks/us?index=SP500&top=3")
        assert resp.status_code == 200
        assert mock_fetch.call_args[0][0] == ["T0", "T1", "T2"]
