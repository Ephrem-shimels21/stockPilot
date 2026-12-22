"""Database connection. SQLite keeps everything in one local file."""
import os
from pathlib import Path

from sqlmodel import Session, SQLModel, create_engine

# STOCKPILOT_DB lets tests and experiments use a different file.
DB_PATH = Path(os.getenv("STOCKPILOT_DB", Path(__file__).resolve().parent.parent / "stockpilot.db"))
engine = create_engine(f"sqlite:///{DB_PATH}", connect_args={"check_same_thread": False})


def create_tables() -> None:
    from . import models  # noqa: F401  (importing registers the tables)

    SQLModel.metadata.create_all(engine)


def get_session():
    """FastAPI dependency: one database session per request."""
    with Session(engine) as session:
        yield session
