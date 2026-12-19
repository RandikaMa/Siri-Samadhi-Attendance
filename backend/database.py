import os
import uuid

from dotenv import load_dotenv
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine, make_url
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


def _sqlite_table_columns(connection, table: str) -> set[str]:
    rows = connection.execute(text(f"PRAGMA table_info({table})")).fetchall()
    return {str(row[1]) for row in rows}


def upgrade_sqlite_schema(bind: Engine) -> None:
    """Bring an existing SQLite database up to the current model schema.

    Fresh SQLite installs are created from the current SQLAlchemy metadata.
    Older SQLite files (for example an office database created before the
    offline-sync release) are missing the ``sync_id``/``version`` columns on
    ``users`` and ``students``. ``create_all`` does not alter existing tables,
    so add and backfill those columns here. MySQL/MariaDB schemas continue to
    be managed exclusively by Alembic.
    """
    with bind.begin() as connection:
        for table in ("users", "students"):
            columns = _sqlite_table_columns(connection, table)
            if not columns:
                continue
            if "sync_id" not in columns:
                connection.exec_driver_sql(
                    f"ALTER TABLE {table} ADD COLUMN sync_id VARCHAR(36)"
                )
            if "version" not in columns:
                connection.exec_driver_sql(
                    f"ALTER TABLE {table} ADD COLUMN version INTEGER NOT NULL DEFAULT 0"
                )
            missing_ids = connection.execute(
                text(
                    f"SELECT id FROM {table} "
                    "WHERE sync_id IS NULL OR sync_id = ''"
                )
            ).fetchall()
            for (row_id,) in missing_ids:
                connection.execute(
                    text(
                        f"UPDATE {table} SET sync_id = :sync_id WHERE id = :id"
                    ),
                    {"sync_id": str(uuid.uuid4()), "id": row_id},
                )
            connection.exec_driver_sql(
                f"CREATE UNIQUE INDEX IF NOT EXISTS ix_{table}_sync_id "
                f"ON {table} (sync_id)"
            )


def init_database() -> None:
    """Create or upgrade the schema for a local SQLite installation.

    MySQL/MariaDB schemas continue to be managed exclusively by Alembic; for
    SQLite installations we create missing tables and upgrade legacy columns
    that ``create_all`` cannot add on its own.
    """
    if IS_SQLITE:
        import models  # noqa: F401  (register tables on Base.metadata)

        upgrade_sqlite_schema(engine)
        Base.metadata.create_all(bind=engine)
