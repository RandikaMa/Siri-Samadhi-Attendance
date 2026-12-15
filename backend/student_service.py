"""Business logic for student admission numbers and duplicate detection."""

import re
import unicodedata
from datetime import date

from sqlalchemy import select
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.orm import Session

from models import AdmissionSequence, Student

DUPLICATE_MESSAGE = (
    "A student with the same name and date of birth already exists. "
    "Please verify the information before proceeding."
)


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


def _locked_sequence(db: Session, year: int) -> AdmissionSequence:
    # Create the per-year counter atomically. Concurrent inserts serialise on
    # the primary key; the no-op update is used purely to take the row lock.
    db.execute(
        mysql_insert(AdmissionSequence)
        .values(year=year, last_number=0)
        .on_duplicate_key_update(
            last_number=AdmissionSequence.last_number
        )
    )

    sequence = db.scalar(
        select(AdmissionSequence)
        .where(AdmissionSequence.year == year)
        .with_for_update()
    )

    if sequence is None:  # Defensive; the insert above should always create it.
        sequence = AdmissionSequence(year=year, last_number=0)
        db.add(sequence)
        db.flush()

    if sequence.last_number == 0:
        sequence.last_number = _maximum_existing_suffix(db, year)

    return sequence


def reserve_admission_numbers(db: Session, year: int, count: int = 1) -> int:
    """Reserve ``count`` consecutive admission numbers for ``year``.

    Returns the first reserved suffix. The sequence row is locked with
    ``SELECT ... FOR UPDATE`` so simultaneous registrations cannot receive the
    same number. The caller must commit or roll back the surrounding
    transaction.
    """
    if count <= 0:
        raise ValueError("count must be positive")

    sequence = _locked_sequence(db, year)
    first_suffix = sequence.last_number + 1
    sequence.last_number += count
    db.flush()
    return first_suffix


def generate_admission_number(db: Session, admission_date: date) -> str:
    """Generate the next ``YYYYNNN`` admission number for the admission year."""
    year = admission_date.year
    suffix = reserve_admission_numbers(db, year, 1)
    return f"{year}{suffix:03d}"


def escape_like(value: str) -> str:
    """Escape MySQL LIKE wildcards in user supplied search text."""
    return (
        value.replace("\\", "\\\\")
        .replace("%", "\\%")
        .replace("_", "\\_")
    )
