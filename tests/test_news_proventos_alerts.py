"""
Unit tests for Market News PR 5 (Proventos) & PR 6 (Browser Alerts):
  - Fundamentus stock & FII HTML proventos parsing + JCP 15% IRRF net value
  - pt-BR notice text regex parsing
  - GET /api/news/proventos and GET /api/news/new endpoints
"""
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import app
from app.services.proventos_service import (
    parse_fii_proventos_html,
    parse_provento_text,
    parse_stock_proventos_html,
)


class TestProventosParsers:
    def test_parse_stock_proventos_html_dividends_and_jcp_net(self):
        html = """
        <table id="resultado">
          <tr><th>Data</th><th>Valor</th><th>Tipo</th><th>Data de Pagamento</th><th>Por quantas ações</th></tr>
          <tr><td>07/12/2026</td><td>1,2104</td><td>DIVIDENDO</td><td>23/12/2026</td><td>1</td></tr>
          <tr><td>21/08/2026</td><td>1,0000</td><td>JRS CAP PROPRIO</td><td>23/11/2026</td><td>1</td></tr>
          <tr><td>10/05/2026</td><td>5,0000</td><td>DIVIDENDO</td><td>20/05/2026</td><td>10</td></tr>
        </table>
        """
        items = parse_stock_proventos_html(html)
        assert len(items) == 3
        assert items[0] == {
            "kind": "DIVIDENDO",
            "value_gross": 1.2104,
            "value_net": 1.2104,
            "data_com": "2026-12-07",
            "pay_date": "2026-12-23",
        }
        # JCP net = gross * 0.85
        assert items[1]["kind"] == "JCP"
        assert items[1]["value_gross"] == 1.0
        assert items[1]["value_net"] == 0.85
        # Per-10-shares normalized to per-1-share
        assert items[2]["value_gross"] == 0.5

    def test_parse_fii_proventos_html(self):
        html = """
        <table id="resultado">
          <tr><th>Última Data Com</th><th>Tipo</th><th>Data de Pagamento</th><th>Valor</th></tr>
          <tr><td>30/11/2026</td><td>Rendimento</td><td>14/12/2026</td><td>1,17</td></tr>
        </table>
        """
        items = parse_fii_proventos_html(html)
        assert items == [
            {
                "kind": "RENDIMENTO",
                "value_gross": 1.17,
                "value_net": 1.17,
                "data_com": "2026-11-30",
                "pay_date": "2026-12-14",
            }
        ]

    def test_parse_provento_text_jcp_notice(self):
        txt = (
            "Aprovou o pagamento de Juros sobre Capital Proprio (JCP) no valor bruto de "
            "R$ 0,40 por acao, com data-com em 22/12/2026 e pagamento em 15/01/2027."
        )
        res = parse_provento_text(txt)
        assert res == {
            "kind": "JCP",
            "value_gross": 0.4,
            "value_net": 0.34,
            "data_com": "2026-12-22",
            "pay_date": "2027-01-15",
        }


class TestProventosAndAlertsRoutes:
    @patch("app.api.routes.get_proventos_calendar")
    @patch("app.api.routes.get_watchlist_tickers", return_value=["PETR4.SA"])
    def test_proventos_calendar_endpoint(self, _mock_watch, mock_cal):
        mock_cal.return_value = [
            {
                "ticker": "PETR4.SA",
                "kind": "DIVIDENDO",
                "value_gross": 1.21,
                "value_net": 1.21,
                "data_com": "2026-12-07",
                "pay_date": "2026-12-23",
                "yield_pct": 3.18,
                "is_upcoming": False,
            }
        ]
        client = TestClient(app)
        resp = client.get("/api/news/proventos?watch=PETR4.SA&index=IBOV")
        assert resp.status_code == 200
        assert resp.json()[0]["ticker"] == "PETR4.SA"

    @patch("app.api.routes.fetch_and_store_news")
    def test_alerts_endpoint_filters_new_watchlist_material_only(self, mock_fetch):
        mock_fetch.return_value = [
            {"id": 100, "asset": "PETR", "category": "material", "in_watchlist": True},
            {"id": 105, "asset": "DIRR", "category": "material", "in_watchlist": True},
            {"id": 106, "asset": "DIRR", "category": "routine", "in_watchlist": True},
            {"id": 107, "asset": "XXXX", "category": "material", "in_watchlist": False},
        ]
        client = TestClient(app)

        # Bootstrap (since_id=0) records latest_id without firing old alerts
        r0 = client.get("/api/news/new?since_id=0&watch=DIRR3.SA")
        assert r0.status_code == 200
        assert r0.json() == {"latest_id": 107, "items": []}

        # Incremental poll (since_id=100) returns only id=105
        r1 = client.get("/api/news/new?since_id=100&watch=DIRR3.SA&categories=material")
        assert r1.status_code == 200
        body = r1.json()
        assert body["latest_id"] == 107
        assert [it["id"] for it in body["items"]] == [105]
