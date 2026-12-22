from peewee import SqliteDatabase
import os

DB_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data.db")

db = SqliteDatabase(DB_PATH, pragmas={
    'journal_mode': 'wal',         # Write-Ahead Logging for concurrent reads
    'synchronous': 1,              # NORMAL: safe and ~2x faster with WAL
    'busy_timeout': 5000,          # Wait up to 5s on concurrent writer locks
    'cache_size': -1024 * 8,       # 8MB cache
    'foreign_keys': 1,
})

def _migrate_news_table():
    """Idempotently adds parsed-metadata columns to an existing news table BEFORE create_tables/indexes."""
    tables = {row[0] for row in db.execute_sql("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    if "news" not in tables:
        return

    existing = {row[1] for row in db.execute_sql("PRAGMA table_info(news)").fetchall()}
    additions = [
        ("market", "VARCHAR(16) NOT NULL DEFAULT 'BR'"),
        ("asset", "VARCHAR(255)"),
        ("segment", "VARCHAR(255)"),
        ("company", "VARCHAR(255)"),
        ("news_type", "VARCHAR(255)"),
        ("category", "VARCHAR(255)"),
        ("instrument", "VARCHAR(255)"),
        ("is_correction", "INTEGER NOT NULL DEFAULT 0"),
        ("form_type", "VARCHAR(32)"),
        ("items", "VARCHAR(255)"),
        ("cik", "VARCHAR(16)"),
        ("accession", "VARCHAR(32)"),
        ("tz", "VARCHAR(64) NOT NULL DEFAULT 'America/Sao_Paulo'"),
    ]
    added = False
    for col, col_type in additions:
        if col not in existing:
            db.execute_sql(f"ALTER TABLE news ADD COLUMN {col} {col_type}")
            added = True

    if added:
        # Drop any indexes that may have been created prior to columns existing
        for idx in (
            "news_asset",
            "news_category",
            "news_asset_published_at",
            "news_market",
            "news_market_published_at",
            "news_form_type",
            "news_cik",
            "news_accession",
        ):
            db.execute_sql(f"DROP INDEX IF EXISTS {idx}")


def init_db():
    from .models import News, IndexComposition, ParsedMetricsCache, NewsFetchLog, Provento, SecCompany, InsiderTrade
    if db.is_closed():
        db.connect()
    _migrate_news_table()
    db.create_tables([News, IndexComposition, ParsedMetricsCache, NewsFetchLog, Provento, SecCompany, InsiderTrade])
