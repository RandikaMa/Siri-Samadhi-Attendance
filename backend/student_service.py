"""Business logic for student admission numbers and duplicate detection."""

import logging
import re
import unicodedata
from datetime import date

from sqlalchemy import select
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from models import AdmissionLease, AdmissionSequence, Student
from sync_config import get_sync_settings, lease_mode_enabled

logger = logging.getLogger("attendance.students")

DUPLICATE_MESSAGE = (
    "A student with the same name and date of birth already exists. "
    "Please verify the information before proceeding."
)


class AdmissionNumberUnavailable(RuntimeError):
    """No admission numbers are available and a new block cannot be leased."""


def normalize_name(name: str) -> str:
    """Normalise a name for case-insensitive, whitespace-insensitive matching."""
    normalized = unicodedata.normalize("NFKC", name)
    normalized = " ".join(normalized.split())
    return normalized.strip().casefold()


def find_duplicates(
    db: Session,
    full_name: str,
    date_of_birth: date,
    exclude_student_id: int | None = None,
) -> list[Student]:
    """Return active students matching both name and date of birth."""
    statement = select(Student).where(
        Student.deleted_at.is_(None),
        Student.normalized_name == normalize_name(full_name),
        Student.date_of_birth == date_of_birth,
    )

    if exclude_student_id is not None:
        statement = statement.where(Student.id != exclude_student_id)

    statement = statement.order_by(Student.created_at.asc()).limit(10)
    return list(db.scalars(statement).all())


def _maximum_existing_suffix(db: Session, year: int) -> int:
    """Find the highest admission suffix already present for a year.

    This keeps the counter correct if the sequence table is introduced after
    student records already exist.
    """
    admission_numbers = db.scalars(
        select(Student.admission_number).where(
            Student.admission_number.like(f"{year}%")
        )
    ).all()

    highest = 0
    for number in admission_numbers:
        suffix = number[4:]
        if suffix.isdigit():
            highest = max(highest, int(suffix))
    return highest


def _dialect_name(db: Session) -> str:
    bind = db.get_bind()
    return bind.dialect.name if bind is not None else "sqlite"


def _locked_sequence(db: Session, year: int) -> AdmissionSequence:
    # Create the per-year counter atomically. Concurrent inserts serialise on
    # the primary key; on MySQL the no-op update takes the row lock and on
    # SQLite the INSERT itself acquires the write lock (BEGIN IMMEDIATE).
    dialect = _dialect_name(db)
    if dialect == "mysql":
        db.execute(
            mysql_insert(AdmissionSequence)
            .values(year=year, last_number=0)
            .on_duplicate_key_update(
                last_number=AdmissionSequence.last_number
            )
        )
    elif dialect == "sqlite":
        db.execute(
            sqlite_insert(AdmissionSequence)
            .values(year=year, last_number=0)
            .on_conflict_do_nothing(index_elements=["year"])
        )
    else:  # pragma: no cover - fallback for other dialects
        existing = db.get(AdmissionSequence, year)
        if existing is None:
            db.add(AdmissionSequence(year=year, last_number=0))
            db.flush()

    sequence = db.scalar(
        select(AdmissionSequence)
        .where(AdmissionSequence.year == year)
        .with_for_update()
    )

    if sequence is None:  # Defensive; the insert above should always create it.
        sequence = AdmissionSequence(year=year, last_number=0)
        db.add(sequence)
        db.flush()

    # Always reconcile the counter with the highest number already stored.
    # This repairs legacy databases and restores/imports where the sequence
    # row is missing, stale or behind data created by another code path.
    existing_max = _maximum_existing_suffix(db, year)
    if (sequence.last_number or 0) < existing_max:
        sequence.last_number = existing_max

    return sequence


def _reserve_local_sequence(db: Session, year: int, count: int) -> int:
    sequence = _locked_sequence(db, year)
    first_suffix = sequence.last_number + 1
    sequence.last_number += count
    db.flush()
    return first_suffix


def _reserve_from_lease(db: Session, year: int, count: int) -> int:
    settings = get_sync_settings()
    lease = db.scalar(
        select(AdmissionLease)
        .where(AdmissionLease.year == year)
        .with_for_update()
    )

    needs_block = (
        lease is None
        or lease.site_id != settings.site_id
        or lease.next_suffix + count - 1 > lease.block_end
    )
    if needs_block:
        from sync_client import (  # local import avoids any import cycle
            CentralClient,
            SyncConfigError,
            SyncHttpError,
            SyncProtocolError,
            SyncTransportError,
        )

        min_suffix = _maximum_existing_suffix(db, year)
        if lease is not None:
            min_suffix = max(min_suffix, lease.block_end)
        block_size = max(settings.lease_size, count)
        try:
            client = CentralClient(
                settings, timeout=min(settings.timeout_seconds, 5.0)
            )
            block = client.request_admission_block(
                year=year, block_size=block_size, min_suffix=min_suffix
            )
        except (
            SyncConfigError,
            SyncTransportError,
            SyncHttpError,
            SyncProtocolError,
        ) as exc:
            logger.warning("Admission block lease failed for %s: %s", year, type(exc).__name__)
            raise AdmissionNumberUnavailable(
                "Admission numbers cannot be issued offline right now because "
                "the locally reserved range is used up. Please connect to the "
                "internet and try again. No student record was saved."
            ) from None

        block_start = int(block["block_start"])
        block_end = int(block["block_end"])
        if block_end < block_start or block_end - block_start + 1 < count:
            raise AdmissionNumberUnavailable(
                "The central server returned an invalid admission number range. "
                "No student record was saved."
            )
        if lease is None:
            lease = AdmissionLease(
                year=year,
                site_id=settings.site_id,
                block_start=block_start,
                block_end=block_end,
                next_suffix=block_start,
            )
            db.add(lease)
        else:
            lease.site_id = settings.site_id
            lease.block_start = block_start
            lease.block_end = block_end
            lease.next_suffix = block_start
        db.flush()

    first_suffix = lease.next_suffix
    lease.next_suffix += count
    db.flush()
    return first_suffix


def reserve_admission_numbers(db: Session, year: int, count: int = 1) -> int:
    """Reserve ``count`` consecutive admission numbers for ``year``.

    Returns the first reserved suffix. The caller must commit or roll back the
    surrounding transaction.

    In synchronised office mode numbers come from centrally leased blocks so
    two locations can never issue the same admission number, even while one of
    them is offline. In standalone mode (and on the central server itself) the
    local per-year sequence is used with a locked row.
    """
    if count <= 0:
        raise ValueError("count must be positive")

    if lease_mode_enabled():
        return _reserve_from_lease(db, year, count)
    return _reserve_local_sequence(db, year, count)


def allocate_central_block(
    db: Session, year: int, block_size: int, min_suffix: int = 0
) -> tuple[int, int]:
    """Allocate a consecutive admission-number block on the central server."""
    if block_size <= 0:
        raise ValueError("block_size must be positive")
    if min_suffix < 0:
        raise ValueError("min_suffix must be non-negative")

    sequence = _locked_sequence(db, year)
    if min_suffix > sequence.last_number:
        sequence.last_number = min_suffix
    block_start = sequence.last_number + 1
    sequence.last_number += block_size
    db.flush()
    return block_start, block_start + block_size - 1


def generate_admission_number(db: Session, admission_date: date) -> str:
    """Generate the next ``YYYYNNN`` admission number for the admission year."""
    year = admission_date.year
    suffix = reserve_admission_numbers(db, year, 1)
    return f"{year}{suffix:03d}"


def escape_like(value: str) -> str:
    """Escape LIKE wildcards in user supplied search text."""
    return (
        value.replace("\\", "\\\\")
        .replace("%", "\\%")
        .replace("_", "\\_")
    )
