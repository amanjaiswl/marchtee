"""Postgres access: a small connection helper over psycopg 3.

Uses DATABASE_URL when set; otherwise boots an embedded PostgreSQL 16 via
pgserver so the project runs with zero infrastructure.
"""

from contextlib import contextmanager
from functools import lru_cache

import psycopg
from psycopg.rows import dict_row

from .config import ROOT, settings


@lru_cache(maxsize=1)
def database_url() -> str:
    if settings.database_url:
        return settings.database_url
    import pgserver

    settings.pgdata_dir.mkdir(parents=True, exist_ok=True)
    server = pgserver.get_server(str(settings.pgdata_dir), cleanup_mode=None)
    return server.get_uri()


@contextmanager
def connect():
    conn = psycopg.connect(database_url(), row_factory=dict_row)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_schema() -> None:
    sql = (ROOT / "db" / "schema.sql").read_text()
    with connect() as conn:
        conn.execute(sql)


def reset_all() -> None:
    with connect() as conn:
        conn.execute(
            "drop table if exists gold_labels, eval_runs, llm_cache, llm_calls, pipeline_runs,"
            " outbox, drafts, incidents, ticket_extractions, tickets, order_items, orders,"
            " production_lots, skus, styles cascade"
        )
    init_schema()


def reset_pipeline_outputs() -> None:
    """Forget everything the pipeline produced (keeps data, gold labels and LLM cache)."""
    with connect() as conn:
        conn.execute(
            "truncate outbox, drafts, incidents, ticket_extractions, llm_calls, pipeline_runs"
            " restart identity cascade"
        )
