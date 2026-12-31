import pytest
from httpx import AsyncClient, ASGITransport

from app.config import DEFAULT_CACHE_HOURS
from app.database import db, init_db
from app.main import app
from app.services import data_service
from app.providers.yfinance_provider import reset_us_rf_cache
from app.services.news_enrichment import invalidate_metrics_lookup_cache
from app.services.proventos_service import reset_us_dividends_cache
from app.services.sec_news_service import invalidate_us_metrics_cache


@pytest.fixture(scope="session", autouse=True)
def isolated_test_db(tmp_path_factory):
    """Redirect SQLite to an isolated temp database for the entire test session."""
    db_path = tmp_path_factory.mktemp("intrinsic_test") / "test.db"
    if not db.is_closed():
        db.close()
    db.init(str(db_path))
    init_db()
    yield db_path
    if not db.is_closed():
        db.close()


@pytest.fixture(autouse=True)
def isolate_live_rf(monkeypatch):
    """Prevent unit tests from picking up live ^TNX rates."""
    monkeypatch.setenv("INTRINSIC_DISABLE_LIVE_RF", "1")
    reset_us_rf_cache()
    yield
    reset_us_rf_cache()


@pytest.fixture(autouse=True)
def reset_cache_hours():
    """Ensure tests mutating cache TTL or in-memory lookup caches do not leak state across tests."""
    data_service._cache_hours = DEFAULT_CACHE_HOURS
    invalidate_metrics_lookup_cache()
    invalidate_us_metrics_cache()
    reset_us_dividends_cache()
    yield
    data_service._cache_hours = DEFAULT_CACHE_HOURS
    invalidate_metrics_lookup_cache()
    invalidate_us_metrics_cache()
    reset_us_dividends_cache()


@pytest.fixture
async def async_client():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client
