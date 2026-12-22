import asyncio
import logging
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from starlette.staticfiles import StaticFiles

from .api import routes
from .database import init_db, db
from .services.index_service import fetch_and_store_indices
from .services.news_service import fetch_and_store_news

# Configure structured logging for the entire application
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S"
)

logger = logging.getLogger(__name__)


async def _startup_data_fetch():
    loop = asyncio.get_running_loop()
    try:
        await loop.run_in_executor(None, fetch_and_store_indices)
        await loop.run_in_executor(None, fetch_and_store_news)
        logger.info("Startup background tasks completed.")
    except Exception as e:
        logger.error("Startup background fetch failed: %s", e)

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    logger.info("Initializing database...")
    init_db()
    asyncio.create_task(_startup_data_fetch())
    logger.info("Application startup complete.")
    yield
    # Shutdown
    logger.info("Closing database connection...")
    if not db.is_closed():
        db.close()
    logger.info("Application shutdown complete.")

app = FastAPI(title="Intrinsic Valuation API", version="3.0.0", lifespan=lifespan)

# Allow CORS for local frontend (override with comma-separated CORS_ORIGINS env var)
_cors_raw = os.getenv(
    "CORS_ORIGINS",
    "http://localhost:3000,http://127.0.0.1:3000,http://localhost:8000,http://127.0.0.1:8000",
)
_cors_origins = [o.strip() for o in _cors_raw.split(",") if o.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class SSEAwareGZipMiddleware:
    """Applies GZip compression except on SSE streaming chat endpoints."""

    def __init__(self, app, minimum_size: int = 1000):
        self.app = app
        self.gzip_app = GZipMiddleware(app, minimum_size=minimum_size)

    async def __call__(self, scope, receive, send):
        if scope.get("type") == "http" and scope.get("path", "").startswith("/api/chat"):
            await self.app(scope, receive, send)
            return
        await self.gzip_app(scope, receive, send)


app.add_middleware(SSEAwareGZipMiddleware, minimum_size=1000)


@app.middleware("http")
async def add_security_headers(request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("Permissions-Policy", "geolocation=(), microphone=(), camera=()")
    return response


app.include_router(routes.router, prefix="/api")

# Mount root assets directory for markdown documentation images
assets_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "assets")
if os.path.exists(assets_dir):
    app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

@app.get("/")
def read_root():
    return {"status": "ok", "message": "Welcome to Intrinsic Valuation API"}

@app.get("/health")
def health_check():
    return {"status": "ok", "db_open": not db.is_closed()}
