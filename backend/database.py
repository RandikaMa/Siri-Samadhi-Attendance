import os

from dotenv import load_dotenv
from sqlalchemy import create_engine, event
from sqlalchemy.engine import make_url
from sqlalchemy.orm import DeclarativeBase, sessionmaker

load_dotenv()

# Database connection details are read from the environment/.env file.
DATABASE_URL = os.getenv("DATABASE_URL")

if not DATABASE_URL:
    raise RuntimeError("DATABASE_URL is not set (check backend/.env)")

_url = make_url(DATABASE_URL)
IS_SQLITE = _url.get_backend_name() == "sqlite"

if IS_SQLITE:
    # SQLite is used for the local office server (single process, many LAN
    # clients) and for tests. Every transaction starts with BEGIN IMMEDIATE so
    # concurrent writers serialise cleanly instead of failing with
    # SQLITE_BUSY_SNAPSHOT, which can happen when a deferred read transaction
    # later tries to upgrade to a write in WAL mode.
    engine = create_engine(
        DATABASE_URL,
        connect_args={"check_same_thread": False, "timeout": 30},
        pool_pre_ping=True,
    )

    @event.listens_for(engine, "connect")
    def _configure_sqlite_connection(dbapi_connection, connection_record):
        dbapi_connection.isolation_level = None
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA busy_timeout=30000")
        if ":memory:" not in DATABASE_URL:
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.close()

    @event.listens_for(engine, "begin")
    def _begin_immediate(connection):
        connection.exec_driver_sql("BEGIN IMMEDIATE")
else:
    # MySQL/MariaDB (existing deployments and the central online server).
    engine = create_engine(
        DATABASE_URL,
        pool_pre_ping=True,
        pool_recycle=3600,
    )

# Session factory used by API endpoints and background sync/backup workers.
sessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    expire_on_commit=False,
)


class Base(DeclarativeBase):
    pass


def get_db():
    db = sessionLocal()

    try:
        yield db
    finally:
        db.close()


def sqlite_database_path() -> str | None:
    """Return the on-disk SQLite file path, or None for non-SQLite/memory DBs."""
    if not IS_SQLITE:
        return None
    database = _url.database
    if not database or database == ":memory:":
        return None
    return database


def init_database() -> None:
    """Create all tables for a fresh SQLite installation.

    MySQL/MariaDB schemas continue to be managed exclusively by Alembic; for
    fresh SQLite installs there is no legacy schema to migrate, so creating
    the current model metadata is the safe baseline.
    """
    if IS_SQLITE:
        import models  # noqa: F401  (register tables on Base.metadata)

        Base.metadata.create_all(bind=engine)
