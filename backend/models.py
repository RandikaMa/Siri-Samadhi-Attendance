import uuid
from datetime import date, datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Index,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from database import Base


def utcnow() -> datetime:
    """Return a naive UTC timestamp suitable for MySQL DATETIME columns."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def new_sync_id() -> str:
    """Stable, globally unique identifier used to match records across sites."""
    return str(uuid.uuid4())


MYSQL_TABLE_ARGS = {
    "mysql_charset": "utf8mb4",
    "mysql_collate": "utf8mb4_unicode_ci",
}


class User(Base):
    # Database table එකේ නම
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(
        primary_key=True,
        index=True,
    )

    email: Mapped[str] = mapped_column(
        String(256),
        unique=True,
        index=True,
        nullable=False,
    )

    hashed_password: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    # Role used for authorization decisions. Existing accounts are admins.
    role: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="admin",
        server_default="admin",
    )

    # Incremented on logout to revoke every token issued before that point.
    token_version: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
    )

    # Disabled accounts keep their records but cannot authenticate.
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default="1",
    )

    # Offline-first metadata. ``version`` is the last server-confirmed
    # version (0 until the record has been synchronised).
    sync_id: Mapped[str] = mapped_column(
        String(36),
        unique=True,
        index=True,
        nullable=False,
        default=new_sync_id,
    )
    version: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
    )


class AdmissionSequence(Base):
    """Per-year counter used to generate unique admission numbers."""

    __tablename__ = "admission_sequences"
    __table_args__ = MYSQL_TABLE_ARGS

    year: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        autoincrement=False,
    )

    last_number: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
    )


class AdmissionLease(Base):
    """A block of admission numbers leased from the central server.

    Only used by an office server running in synchronised mode. Leasing blocks
    keeps admission numbers unique across locations even while a location is
    offline, without changing the existing ``YYYYNNN`` format.
    """

    __tablename__ = "admission_leases"
    __table_args__ = MYSQL_TABLE_ARGS

    year: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        autoincrement=False,
    )
    site_id: Mapped[str] = mapped_column(String(64), nullable=False)
    block_start: Mapped[int] = mapped_column(Integer, nullable=False)
    block_end: Mapped[int] = mapped_column(Integer, nullable=False)
    next_suffix: Mapped[int] = mapped_column(Integer, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        default=utcnow,
        onupdate=utcnow,
    )


class Student(Base):
    __tablename__ = "students"
    __table_args__ = (
        Index("ix_students_name_dob", "normalized_name", "date_of_birth"),
        Index("ix_students_admission_date", "admission_date"),
        MYSQL_TABLE_ARGS,
    )

    id: Mapped[int] = mapped_column(primary_key=True, index=True)

    admission_number: Mapped[str] = mapped_column(
        String(20),
        unique=True,
        index=True,
        nullable=False,
    )

    admission_date: Mapped[date] = mapped_column(
        Date,
        nullable=False,
    )

    full_name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
    )

    # Lower-cased, whitespace-normalised name used for duplicate detection.
    normalized_name: Mapped[str] = mapped_column(
        String(255),
        index=True,
        nullable=False,
    )

    date_of_birth: Mapped[date] = mapped_column(
        Date,
        index=True,
        nullable=False,
    )

    address: Mapped[str | None] = mapped_column(Text, nullable=True)

    telephone_number: Mapped[str | None] = mapped_column(
        String(30),
        nullable=True,
    )

    email: Mapped[str | None] = mapped_column(
        String(256),
        nullable=True,
    )

    gender: Mapped[str | None] = mapped_column(
        String(20),
        nullable=True,
    )

    guardian_name: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
    )

    guardian_contact: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
    )

    additional_information: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        default=utcnow,
        server_default=func.now(),
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        default=utcnow,
        onupdate=utcnow,
        server_default=func.now(),
    )

    # Soft delete: records remain in the database for recovery.
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime,
        nullable=True,
        index=True,
    )

    # Offline-first metadata. ``version`` is the last server-confirmed
    # version (0 until the record has been synchronised).
    sync_id: Mapped[str] = mapped_column(
        String(36),
        unique=True,
        index=True,
        nullable=False,
        default=new_sync_id,
    )
    version: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
    )


class SyncChange(Base):
    """Local outbox of changes waiting to be pushed to the central server."""

    __tablename__ = "sync_changes"
    __table_args__ = (
        Index("ix_sync_changes_entity_status", "entity_type", "entity_sync_id", "status"),
        MYSQL_TABLE_ARGS,
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    op_id: Mapped[str] = mapped_column(
        String(36), unique=True, index=True, nullable=False, default=new_sync_id
    )
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    entity_sync_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    operation: Mapped[str] = mapped_column(String(16), nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    changed_fields: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    base_version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    # pending | in_flight | done | conflicted | failed | cancelled
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="pending", index=True
    )
    batch_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow, onupdate=utcnow
    )


class SyncState(Base):
    """Small key/value store for sync and backup engine state."""

    __tablename__ = "sync_state"
    __table_args__ = MYSQL_TABLE_ARGS

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow, onupdate=utcnow
    )


class SyncConflict(Base):
    """A detected concurrent modification that needs explicit resolution."""

    __tablename__ = "sync_conflicts"
    __table_args__ = (
        Index("ix_sync_conflicts_entity_status", "entity_type", "entity_sync_id", "status"),
        MYSQL_TABLE_ARGS,
    )

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    entity_sync_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    local_operation: Mapped[str] = mapped_column(String(16), nullable=False)
    local_change_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    local_payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    local_changed_fields: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    base_version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    remote_operation: Mapped[str] = mapped_column(
        String(16), nullable=False, default="update"
    )
    remote_payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    remote_changed_fields: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    remote_version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    remote_change_seq: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # open | resolved
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="open", index=True
    )
    # local | remote | merged
    resolution: Mapped[str | None] = mapped_column(String(20), nullable=True)
    resolved_payload: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    resolved_by: Mapped[str | None] = mapped_column(String(256), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class SyncSite(Base):
    """A registered office/location allowed to synchronise with the hub."""

    __tablename__ = "sync_sites"
    __table_args__ = MYSQL_TABLE_ARGS

    site_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    is_active: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, server_default="1"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow
    )
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_push_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_pull_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class SyncProcessedOp(Base):
    """Idempotency ledger on the central server, keyed by operation id."""

    __tablename__ = "sync_processed_ops"
    __table_args__ = MYSQL_TABLE_ARGS

    op_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    site_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    result: Mapped[dict] = mapped_column(JSON, nullable=False)
    processed_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow
    )


class SyncChangeLog(Base):
    """Ordered, append-only central change stream consumed by every site."""

    __tablename__ = "sync_change_log"
    __table_args__ = (
        Index("ix_sync_log_entity_version", "entity_type", "entity_sync_id", "version"),
        MYSQL_TABLE_ARGS,
    )

    seq: Mapped[int] = mapped_column(
        Integer, primary_key=True, autoincrement=True
    )
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    entity_sync_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    operation: Mapped[str] = mapped_column(String(16), nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, nullable=False)
    changed_fields: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    origin_site_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow
    )
