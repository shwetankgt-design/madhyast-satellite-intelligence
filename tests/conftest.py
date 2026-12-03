"""Integration tests need PostgreSQL + PostGIS. Set MSAT_TEST_DATABASE_URL (a disposable database); the schema is
migrated once and tables are truncated between tests. Without it, integration tests are skipped."""

import os

import pytest

TEST_DB = os.environ.get("MSAT_TEST_DATABASE_URL")
if TEST_DB:
    os.environ["MSAT_DATABASE_URL"] = TEST_DB
    os.environ["MSAT_ENV"] = "test"
    os.environ["MSAT_AUTH_MODE"] = "local"
    os.environ["MSAT_NOTIFY_CHANNELS_ENABLED"] = '["log"]'


@pytest.fixture(scope="session")
def migrated():
    if not TEST_DB:
        pytest.skip("MSAT_TEST_DATABASE_URL not set")
    from alembic import command
    from alembic.config import Config

    command.upgrade(Config(os.path.join(os.path.dirname(__file__), "..", "alembic.ini")), "head")
    yield


@pytest.fixture
def db(migrated):
    from sqlalchemy import text

    from madhyast_sat.db import get_engine, new_session

    with get_engine().begin() as conn:
        tables = conn.execute(text(
            "select tablename from pg_tables where schemaname='public' "
            "and tablename not in ('spatial_ref_sys','alembic_version')")).scalars().all()
        conn.execute(text(f"truncate {', '.join(tables)} restart identity cascade"))
    s = new_session()
    yield s
    s.rollback()
    s.close()
