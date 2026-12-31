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


def _ensure_news_indexes():
    """Idempotently configures lean composite + partial indexes on `news` and drops bloated ones."""
    tables = {row[0] for row in db.execute_sql("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    if "news" not in tables:
        return
    db.execute_sql(
        'CREATE INDEX IF NOT EXISTS "news_market_published_at" '
        'ON "news" ("market", "published_at")'
    )
    db.execute_sql(
        'CREATE INDEX IF NOT EXISTS "news_market_asset_published_at" '
        'ON "news" ("market", "asset", "published_at")'
    )
    for redundant in (
        "news_market",
        "news_asset",
        "news_asset_published_at",
        "news_category",
        "news_form_type",
        "news_cik",
        "news_accession",
    ):
        db.execute_sql(f"DROP INDEX IF EXISTS {redundant}")
    # Lightweight partial indexes for sparse SEC columns and NULL-category backfill
    db.execute_sql(
        'CREATE INDEX IF NOT EXISTS "news_sec_form_type" '
        'ON "news" ("form_type") WHERE "form_type" IS NOT NULL'
    )
    db.execute_sql(
        'CREATE INDEX IF NOT EXISTS "news_sec_cik" '
        'ON "news" ("cik") WHERE "cik" IS NOT NULL'
    )
    db.execute_sql(
        'CREATE INDEX IF NOT EXISTS "news_sec_accession" '
        'ON "news" ("accession") WHERE "accession" IS NOT NULL'
    )
    db.execute_sql(
        'CREATE INDEX IF NOT EXISTS "news_null_category" '
        'ON "news" ("id") WHERE "category" IS NULL'
    )
    try:
        db.execute_sql("PRAGMA optimize")
    except Exception:
        pass


def optimize_database(retention_days: int = 90, vacuum: bool = True) -> dict:
    """
    Runs full SQLite storage optimization:
      1. Prunes `routine`/`other` news older than `retention_days` (preserves material/proventos/insider)
      2. Compacts legacy B3 Plantão URLs into `b3:<idNoticia>`
      3. Clears redundant `tz` strings (deduced from `market`)
      4. Applies lean composite + partial indexes
      5. Optionally enables INCREMENTAL auto_vacuum, runs VACUUM, and truncates WAL
    """
    import os
    from .services.news_service import compact_b3_link, prune_old_routine_news

    init_db()
    pruned_rows = prune_old_routine_news(retention_days=retention_days)

    # Compact legacy full B3 URLs -> b3:<idNoticia>
    compacted_links = 0
    rows = db.execute_sql(
        "SELECT id, link FROM news WHERE link LIKE 'https://sistemasweb.b3.com.br/PlantaoNoticias/Noticias/Detail?%'"
    ).fetchall()
    if rows:
        existing_compact = {
            r[0]
            for r in db.execute_sql("SELECT link FROM news WHERE link LIKE 'b3:%'").fetchall()
        }
        to_update = []
        to_delete = []
        seen_new = set()
        for row_id, link in rows:
            short = compact_b3_link(link)
            if short == link:
                continue
            if short in existing_compact or short in seen_new:
                to_delete.append((row_id,))
            else:
                seen_new.add(short)
                to_update.append((short, row_id))
        conn = db.connection()
        with db.atomic():
            if to_delete:
                conn.executemany("DELETE FROM news WHERE id = ?", to_delete)
            if to_update:
                conn.executemany("UPDATE news SET link = ? WHERE id = ?", to_update)
        compacted_links = len(to_update) + len(to_delete)

    # Clear redundant tz strings (resolved from market on read)
    cursor = db.execute_sql("UPDATE news SET tz = '' WHERE tz != ''")
    cleared_tz = cursor.rowcount if cursor.rowcount and cursor.rowcount > 0 else 0

    _ensure_news_indexes()

    if vacuum:
        db.execute_sql("PRAGMA auto_vacuum = INCREMENTAL")
        db.execute_sql("VACUUM")
        try:
            db.execute_sql("PRAGMA wal_checkpoint(TRUNCATE)")
        except Exception:
            pass
        try:
            db.execute_sql("PRAGMA optimize")
        except Exception:
            pass

    db_bytes = os.path.getsize(db.database) if (db.database and os.path.exists(db.database)) else 0
    return {
        "pruned_rows": pruned_rows,
        "compacted_links": compacted_links,
        "cleared_tz": cleared_tz,
        "db_bytes": db_bytes,
    }


def _migrate_thesis_table():
    """Idempotently adds exit_price and exit_date columns to an existing thesisentry table."""
    tables = {row[0] for row in db.execute_sql("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
    if "thesisentry" not in tables:
        return
    existing = {row[1] for row in db.execute_sql("PRAGMA table_info(thesisentry)").fetchall()}
    if "exit_price" not in existing:
        db.execute_sql("ALTER TABLE thesisentry ADD COLUMN exit_price REAL")
    if "exit_date" not in existing:
        db.execute_sql("ALTER TABLE thesisentry ADD COLUMN exit_date VARCHAR(16)")


def init_db():
    from .models import (
        News,
        IndexComposition,
        ParsedMetricsCache,
        NewsFetchLog,
        Provento,
        SecCompany,
        InsiderTrade,
        PortfolioPosition,
        MetricSnapshot,
        ThesisEntry,
    )
    if db.is_closed():
        db.connect()
    _migrate_news_table()
    _migrate_thesis_table()
    db.create_tables([
        News,
        IndexComposition,
        ParsedMetricsCache,
        NewsFetchLog,
        Provento,
        SecCompany,
        InsiderTrade,
        PortfolioPosition,
        MetricSnapshot,
        ThesisEntry,
    ])
    _ensure_news_indexes()


if __name__ == "__main__":
    summary = optimize_database(retention_days=90, vacuum=True)
    size_mb = summary["db_bytes"] / (1024 * 1024)
    print(
        f"Optimized data.db: pruned={summary['pruned_rows']} rows, "
        f"compacted_links={summary['compacted_links']}, "
        f"cleared_tz={summary['cleared_tz']}, "
        f"size={size_mb:.2f} MB"
    )
