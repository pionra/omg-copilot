"""Database engine and session configuration."""

import os
from collections.abc import Generator
from pathlib import Path

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

DEFAULT_DATABASE_PATH = Path(__file__).resolve().parents[1] / "omg.db"


def database_path() -> Path:
    configured = os.environ.get("OMG_DB_PATH")
    return Path(configured).expanduser() if configured else DEFAULT_DATABASE_PATH


def database_url() -> str:
    return f"sqlite:///{database_path()}"


DATABASE_PATH = database_path()
DATABASE_URL = database_url()
engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


def get_db() -> Generator[Session, None, None]:
    with SessionLocal() as session:
        yield session


def database_is_reachable() -> bool:
    with engine.connect() as connection:
        return connection.execute(text("select 1")).scalar_one() == 1
