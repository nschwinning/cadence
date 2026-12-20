"""Sync SQLAlchemy 2.0 engine, session factory, declarative base, and DB dependency."""

from __future__ import annotations

from collections.abc import Generator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from cadence.config import settings


def hide_statement_parameters(environment: str) -> bool:
    """Outside DEV, statement errors are logged without their bound parameter values."""
    return environment.strip().upper() != "DEV"


# e.g. postgresql+psycopg://user:pass@host:5432/cadence
engine = create_engine(
    settings.DATABASE_URL,
    echo=False,
    pool_pre_ping=True,
    hide_parameters=hide_statement_parameters(settings.CADENCE_ENVIRONMENT),
)

SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


class Base(DeclarativeBase):
    """Declarative base for all ORM models. Schema is owned by Alembic."""


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a scoped database session."""
    with SessionLocal() as session:
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
