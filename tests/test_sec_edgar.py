"""
Unit tests for SEC EDGAR US News Feed (PR A + PR B):
  - 8-K item code & form classification
  - Submissions JSON parsing & Archives URL builder
  - US price reaction (16:00 ET close cutoff)
  - /api/news?market=US routing
"""
import datetime
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.providers.sec_provider import (
    build_filing_url,
    normalize_us_ticker,
    pad_cik,
    parse_submissions_json,
)
from app.services.reaction_service import attach_us_price_reactions
from app.services.sec_classifier import classify_sec_filing, format_8k_items


class TestSecClassifier:
    @pytest.mark.parametrize(
        "form,items,desc,expected_cat,expected_sub",
        [
            ("8-K", "2.02,9.01", "", "material", "2.02 Earnings Results"),
            ("8-K", "5.02", "", "material", "5.02 Exec / Director Change"),
            ("8-K", "8.01", "Quarterly Dividend Declaration", "proventos", "8.01 Other Events"),
            ("8-K", "7.01,9.01", "Investor Presentation", "routine", "7.01 Reg FD Disclosure"),
            ("SC 13D", None, "", "material", "SC 13D"),
            ("424B5", None, "", "material", "424B5"),
            ("6-K", None, "", "material", "6-K"),
            ("10-Q", None, "", "routine", "10-Q"),
            ("10-K", None, "", "routine", "10-K"),
            ("4", None, "", "routine", "Form 4 (Insider)"),
        ],
    )
    def test_classify_sec_filing(self, form, items, desc, expected_cat, expected_sub):
        cat, label = classify_sec_filing(form, items=items, description=desc)
        assert cat == expected_cat
        assert expected_sub in label

    def test_format_8k_items_skips_boilerplate_9_01(self):
        assert format_8k_items("2.02,9.01") == "2.02 Earnings Results"
        assert format_8k_items("9.01") == "9.01 Financial Exhibits"


class TestSecProviderParsing:
    def test_ticker_and_cik_helpers(self):
        assert normalize_us_ticker(" brk.b ") == "BRK-B"
        assert pad_cik(320193) == "0000320193"
        assert build_filing_url("0000320193", "0000320193-26-000105", "aapl-20261215.htm") == (
            "https://www.sec.gov/Archives/edgar/data/320193/000032019326000105/aapl-20261215.htm"
        )

    def test_parse_submissions_json(self):
        payload = {
            "name": "Apple Inc.",
            "filings": {
                "recent": {
                    "form": ["8-K", "10-Q"],
                    "filingDate": ["2026-12-15", "2026-11-01"],
                    "acceptanceDateTime": ["2026-12-15T21:30:00.000Z", "2026-11-01T20:15:00.000Z"],
                    "accessionNumber": ["0000320193-26-000105", "0000320193-26-000090"],
                    "primaryDocument": ["aapl-8k.htm", "aapl-10q.htm"],
                    "primaryDocDescription": ["8-K", "10-Q"],
                    "items": [["2.02", "9.01"], []],
                }
            },
        }
        filings = parse_submissions_json(payload, ticker="AAPL", cik="0000320193")
        assert len(filings) == 2
        assert filings[0]["form_type"] == "8-K"
        assert filings[0]["items"] == "2.02,9.01"
        assert filings[0]["company"] == "Apple Inc."
        # 21:30 UTC in Dec (EST = UTC-5) -> 16:30 ET
        assert filings[0]["published_at"] == datetime.datetime(2026, 12, 15, 16, 30)


class TestUsReactionAndRouting:
    def test_us_reaction_uses_1600_et_cutoff(self):
        d_tue = datetime.date(2026, 12, 15)
        d_wed = datetime.date(2026, 12, 16)

        def fake_fetch(tickers, start_date, end_date):
            return {"AAPL": ({d_tue: 200.0, d_wed: 210.0}, 50_000_000.0)}

        # Filed Tue 16:30 ET (after 16:00 close) -> Tue(200) to Wed(210) = +5.0%
        rows = [
            {
                "asset": "AAPL",
                "published_at": datetime.datetime(2026, 12, 15, 16, 30),
                "metrics": {"price": 210.0},
            }
        ]
        attach_us_price_reactions(rows, fetch_fn=fake_fetch)
        assert rows[0]["reaction"] == {"pct": 5.0, "is_live": False, "ticker": "AAPL"}

    @patch("app.api.routes.fetch_and_store_sec_news")
    def test_news_route_dispatches_market_us(self, mock_sec):
        mock_sec.return_value = [{"id": 1, "market": "US", "asset": "AAPL", "category": "material"}]
        client = TestClient(app)
        resp = client.get("/api/news?market=US&watch=AAPL,MSFT&from=2026-12-01&to=2026-12-19")
        assert resp.status_code == 200
        mock_sec.assert_called_once()
        assert resp.json()[0]["asset"] == "AAPL"
