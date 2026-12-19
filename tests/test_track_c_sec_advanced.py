"""
Unit tests for Track C (SEC EDGAR Advanced):
  - Form 4 XML parser (open-market buy, 10b5-1 sale, large discretionary sale, XSLT prefix)
  - Insider buy cluster detection (>=2 distinct insiders in 30d)
  - Bidirectional BR <-> US ADR cross-links
  - GET /api/news/proventos?market=US route
"""
import datetime
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import app
from app.services.sec_insider_service import (
    detect_insider_cluster,
    get_linked_counterpart,
    parse_form4_xml,
    strip_xslt_prefix,
    summarize_form4_signal,
)

_SAMPLE_FORM4_BUY_XML = """<?xml version="1.0"?>
<ownershipDocument>
  <aff10b5One>0</aff10b5One>
  <reportingOwner>
    <reportingOwnerId><rptOwnerName>TIMOTHY D COOK</rptOwnerName></reportingOwnerId>
    <reportingOwnerRelationship>
      <isOfficer>1</isOfficer>
      <officerTitle>Chief Executive Officer</officerTitle>
    </reportingOwnerRelationship>
  </reportingOwner>
  <nonDerivativeTable>
    <nonDerivativeTransaction>
      <transactionDate><value>2026-12-15</value></transactionDate>
      <transactionCoding><transactionCode>P</transactionCode></transactionCoding>
      <transactionAmounts>
        <transactionShares><value>5000</value></transactionShares>
        <transactionPricePerShare><value>200.00</value></transactionPricePerShare>
      </transactionAmounts>
    </nonDerivativeTransaction>
  </nonDerivativeTable>
</ownershipDocument>
"""

_SAMPLE_FORM4_10B5_SELL_XML = """<?xml version="1.0"?>
<ownershipDocument>
  <aff10b5One>1</aff10b5One>
  <reportingOwner>
    <reportingOwnerId><rptOwnerName>JANE DOE</rptOwnerName></reportingOwnerId>
    <reportingOwnerRelationship><isDirector>1</isDirector></reportingOwnerRelationship>
  </reportingOwner>
  <nonDerivativeTable>
    <nonDerivativeTransaction>
      <transactionDate><value>2026-12-16</value></transactionDate>
      <transactionCoding><transactionCode>S</transactionCode></transactionCoding>
      <transactionAmounts>
        <transactionShares><value>10000</value></transactionShares>
        <transactionPricePerShare><value>250.00</value></transactionPricePerShare>
      </transactionAmounts>
    </nonDerivativeTransaction>
  </nonDerivativeTable>
</ownershipDocument>
"""


class TestForm4XmlAndClusters:
    def test_parse_open_market_buy_and_signal(self):
        trades = parse_form4_xml(_SAMPLE_FORM4_BUY_XML)
        assert len(trades) == 1
        assert trades[0]["insider_name"] == "TIMOTHY D COOK"
        assert trades[0]["insider_role"] == "Chief Executive Officer"
        assert trades[0]["transaction_code"] == "P"
        assert trades[0]["value_usd"] == 1_000_000.0
        assert trades[0]["is_10b5_1"] is False

        sig = summarize_form4_signal(trades)
        assert sig["action"] == "BUY"
        assert sig["value_usd"] == 1_000_000.0

    def test_10b5_1_planned_sale_is_treated_as_routine(self):
        trades = parse_form4_xml(_SAMPLE_FORM4_10B5_SELL_XML)
        assert trades[0]["is_10b5_1"] is True
        sig = summarize_form4_signal(trades)
        assert sig["action"] == "ROUTINE"

    def test_strip_xslt_prefix(self):
        assert strip_xslt_prefix("xslF345X05/wk-form4_123.xml") == "wk-form4_123.xml"
        assert strip_xslt_prefix("form4.xml") == "form4.xml"

    def test_detect_insider_cluster(self):
        today = datetime.date(2026, 12, 19)
        # Same insider buying twice != cluster
        single = [
            {"insider_name": "ALICE", "transaction_code": "P", "trade_date": "2026-12-10"},
            {"insider_name": "ALICE", "transaction_code": "P", "trade_date": "2026-12-15"},
        ]
        assert detect_insider_cluster(single, window_days=30, today=today) is False

        # Two distinct insiders within 30d == cluster
        cluster = single + [
            {"insider_name": "BOB", "transaction_code": "P", "trade_date": "2026-12-16"},
        ]
        assert detect_insider_cluster(cluster, window_days=30, today=today) is True


class TestAdrCrossLinksAndUsDividends:
    def test_bidirectional_adr_lookup(self):
        assert get_linked_counterpart("PBR", "US") == {"market": "BR", "ticker": "PETR"}
        assert get_linked_counterpart("PETR4.SA", "BR") == {"market": "US", "ticker": "PBR"}
        assert get_linked_counterpart("BBD", "US") == {"market": "BR", "ticker": "BBDC"}
        assert get_linked_counterpart("AAPL", "US") is None

    @patch("app.api.routes.get_us_dividends_calendar")
    def test_proventos_route_dispatches_us_market(self, mock_us_div):
        mock_us_div.return_value = [
            {
                "ticker": "O",
                "kind": "DIVIDEND (US)",
                "value_gross": 0.26,
                "value_net": 0.182,
                "data_com": "2026-12-01",
                "pay_date": None,
                "currency": "USD",
                "yield_pct": 0.32,
                "is_upcoming": False,
            }
        ]
        client = TestClient(app)
        resp = client.get("/api/news/proventos?market=US&watch=O,AAPL")
        assert resp.status_code == 200
        mock_us_div.assert_called_once()
        assert resp.json()[0]["currency"] == "USD"
