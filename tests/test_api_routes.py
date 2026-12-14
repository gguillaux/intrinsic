import pytest
from httpx import AsyncClient
from unittest.mock import patch

@pytest.mark.asyncio
async def test_read_root(async_client: AsyncClient):
    response = await async_client.get("/")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "message": "Welcome to Intrinsic Valuation API"}

@pytest.mark.asyncio
async def test_get_stocks_mocked(async_client: AsyncClient):
    with patch('app.api.routes.fetch_stock_metrics') as mock_fetch:
        mock_fetch.return_value = {
            "ticker": "MOCK3.SA", 
            "price": 10.0,
            "p_fcf": 2.0, "pe": 4.0, "eps": 2.5, "debt_ebit": 1.0,
            "roic": 10.0, "roe": 15.0, "net_margin": 12.0, "peg": 0.5, 
            "dividend_yield": 8.0, "p_vpa": 1.2
        }
        response = await async_client.get("/api/stocks/br?tickers=MOCK3", timeout=10.0)
        assert response.status_code == 200
        data = response.json()
        assert len(data) == 1
        assert data[0]["ticker"] == "MOCK3.SA"
        assert data[0]["price"] == 10.0

@pytest.mark.asyncio
async def test_get_stocks_financial_and_classic_magic_variant(async_client: AsyncClient):
    def fake_fetch(ticker, *args, **kwargs):
        if "ITUB" in ticker:
            return {
                "ticker": "ITUB4.SA",
                "price": 30.0,
                "industry": "Banks - Diversified",
                "pe": 6.0,
                "roe": 22.0,
                "dividend_yield": 8.0,
            }
        else:
            return {
                "ticker": "VALE3.SA",
                "price": 60.0,
                "ebit_ev": 15.0,
                "roc_gb": 35.0,
                "pe": 5.0,
                "dividend_yield": 10.0,
            }

    with patch('app.api.routes.fetch_stock_metrics', side_effect=fake_fetch):
        response = await async_client.get("/api/stocks/br?tickers=ITUB4,VALE3", timeout=10.0)
        assert response.status_code == 200
        data = response.json()
        assert len(data) == 2
        by_ticker = {item["ticker"]: item for item in data}
        assert by_ticker["ITUB4.SA"]["magic_variant"] == "financial"
        assert by_ticker["VALE3.SA"]["magic_variant"] == "classic"
        assert by_ticker["ITUB4.SA"]["magic_rank"] is not None
        assert by_ticker["VALE3.SA"]["magic_rank"] is not None
        # Ranks must be 1 and 2
        ranks = sorted([by_ticker["ITUB4.SA"]["magic_rank"], by_ticker["VALE3.SA"]["magic_rank"]])
        assert ranks == [1, 2]

@pytest.mark.asyncio
async def test_get_readme(async_client: AsyncClient):
    response = await async_client.get("/api/readme")
    assert response.status_code == 200
    assert "Intrinsic Valuation Dashboard" in response.text

@pytest.mark.asyncio
async def test_assets_static_mount(async_client: AsyncClient):
    response = await async_client.get("/assets/tab_br-stocks.png")
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
