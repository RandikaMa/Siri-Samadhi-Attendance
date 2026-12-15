from datetime import date, datetime, timezone

from sqlalchemy import (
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


class User(Base):
    # Database table එකේ නම
    __tablename__ = "users" 

    id: Mapped[int] = mapped_column(
        primary_key = True,
        index=True
    )

    email: Mapped[str] = mapped_column(
        String(256),
        unique=True,
        index=True,
        nullable=False,
    )

    hashed_password: Mapped[str] = mapped_column(
        String(255),
        nullable=False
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


class AdmissionSequence(Base):
    """Per-year counter used to generate unique admission numbers."""

    __tablename__ = "admission_sequences"
    __table_args__ = {
        "mysql_charset": "utf8mb4",
        "mysql_collate": "utf8mb4_unicode_ci",
    }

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


class Student(Base):
    __tablename__ = "students"
    __table_args__ = (
        Index("ix_students_name_dob", "normalized_name", "date_of_birth"),
        Index("ix_students_admission_date", "admission_date"),
        {
            "mysql_charset": "utf8mb4",
            "mysql_collate": "utf8mb4_unicode_ci",
        },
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