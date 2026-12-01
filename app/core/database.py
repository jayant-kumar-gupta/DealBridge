import os
from typing import Annotated

from fastapi import Depends
from sqlalchemy.engine import Engine
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from app.core.config import settings


def _build_engine(database_url: str) -> Engine:
    if database_url.startswith("sqlite"):
        connect_args = {"check_same_thread": False}
        if database_url in ("sqlite://", "sqlite:///:memory:"):
            return create_engine(
                database_url,
                connect_args=connect_args,
                poolclass=StaticPool,
            )
        return create_engine(database_url, connect_args=connect_args)

    return create_engine(
        database_url,
        pool_pre_ping=True,
        pool_recycle=300,
        pool_size=settings.DB_POOL_SIZE,
        max_overflow=settings.DB_MAX_OVERFLOW,
    )


def _resolve_database_url() -> str | None:
    return os.getenv("DATABASE_URL") or settings.DATABASE_URL


_initial_url = _resolve_database_url()
engine: Engine | None = _build_engine(_initial_url) if _initial_url else None


def get_engine() -> Engine:
    global engine
    if engine is None:
        database_url = _resolve_database_url()
        if not database_url:
            raise RuntimeError(
                "DATABASE_URL is not configured. Set DATABASE_URL in your environment or .env file."
            )
        engine = _build_engine(database_url)
    return engine


def create_db_and_tables() -> None:
    SQLModel.metadata.create_all(get_engine())


def get_session():
    with Session(get_engine()) as session:
        yield session


SessionDep = Annotated[Session, Depends(get_session)]
