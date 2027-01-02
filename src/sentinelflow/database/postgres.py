# =============================================================================
# SentinelFlow - PostgreSQL Connection
# =============================================================================
"""
PostgreSQL database connection management.

SQLAlchemy 2.0 with psycopg2; the routes that use it run in worker threads.
"""

from __future__ import annotations

import os
from collections.abc import Generator
from contextlib import contextmanager

from loguru import logger
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import QueuePool


def get_database_url() -> str:
    """
    Build database URL from environment variables.

    Environment variables:
        POSTGRES_HOST: Database host (default: localhost)
        POSTGRES_PORT: Database port (default: 5432)
        POSTGRES_USER: Database user (default: sentinelflow)
        POSTGRES_PASSWORD: Database password (REQUIRED, no default)
        POSTGRES_DB: Database name (default: sentinelflow)
        DATABASE_URL: Full URL override (takes precedence)

    Raises:
        ValueError: If POSTGRES_PASSWORD is not set.
    """
    # Check for full URL override
    full_url = os.getenv("DATABASE_URL")
    if full_url:
        return full_url

    host = os.getenv("POSTGRES_HOST", "localhost")
    port = os.getenv("POSTGRES_PORT", "5432")
    user = os.getenv("POSTGRES_USER", "sentinelflow")
    password = os.getenv("POSTGRES_PASSWORD", "")
    database = os.getenv("POSTGRES_DB", "sentinelflow")

    if not password:
        raise ValueError(
            "POSTGRES_PASSWORD is not set. Refusing to connect with an empty "
            "password. Set it in the environment or .env (see .env.example)."
        )

    return f"postgresql+psycopg2://{user}:{password}@{host}:{port}/{database}"


# =============================================================================
# Engine & Session
# =============================================================================

_engine = None
_session_factory = None

# A database that does not answer must not hold a request for ever: connecting,
# one statement, and unacknowledged network data each have a limit. (libpq cannot
# limit the wait for a server that is frozen in the middle of a statement.)
_PSYCOPG2_TIMEOUTS = {
    "connect_timeout": 5,  # seconds
    "options": "-c statement_timeout=10000",  # milliseconds
    "tcp_user_timeout": 10_000,  # milliseconds
    "keepalives_idle": 10,
    "keepalives_interval": 5,
    "keepalives_count": 3,
}


def get_engine():
    """Get or create SQLAlchemy engine (singleton)."""
    global _engine
    if _engine is None:
        url = get_database_url()
        _engine = create_engine(
            url,
            poolclass=QueuePool,
            pool_size=5,
            max_overflow=10,
            pool_timeout=30,
            pool_pre_ping=True,
            connect_args=_PSYCOPG2_TIMEOUTS if url.startswith("postgresql") else {},
            echo=os.getenv("SQL_ECHO", "false").lower() == "true",
        )
        logger.info(
            f"PostgreSQL engine created: {url.split('@')[1] if '@' in url else 'configured'}"
        )
    return _engine


def get_session_factory():
    """Get or create session factory."""
    global _session_factory
    if _session_factory is None:
        _session_factory = sessionmaker(
            bind=get_engine(),
            autocommit=False,
            autoflush=False,
            expire_on_commit=False,
        )
    return _session_factory


def get_session() -> Session:
    """Create a new database session."""
    return get_session_factory()()


@contextmanager
def DatabaseSession() -> Generator[Session, None, None]:
    """
    Context manager for database sessions.

    Usage:
        with DatabaseSession() as db:
            db.query(AlertModel).all()
    """
    session = get_session()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


# =============================================================================
# Database Initialization
# =============================================================================


def init_db() -> None:
    """Bring the schema to the version this code needs; see ``database/migrate.py``."""
    from sentinelflow.database.migrate import upgrade_schema

    upgrade_schema(get_engine())
