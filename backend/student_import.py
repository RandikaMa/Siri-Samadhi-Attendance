"""Bulk student import from CSV or Excel (.xlsx) files.

Every valid row creates a new student with an automatically generated
admission number. Rows that fail validation are reported and skipped;
potential duplicates (same normalised name + date of birth) are skipped
unless ``allow_duplicates`` is set, in which case they are imported anyway
and reported.
"""

import csv
import io
import logging
import time
import zipfile
from collections import Counter
from datetime import date, datetime
from typing import Any

from openpyxl import load_workbook
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.exc import OperationalError, SQLAlchemyError
from sqlalchemy.orm import Session

from models import Student, utcnow
from schemas import StudentCreate
from student_service import (
    AdmissionNumberUnavailable,
    normalize_name,
    reserve_admission_numbers,
)
from sync_service import record_change

MAX_FILE_BYTES = 5 * 1024 * 1024  # 5 MB
MAX_ROWS = 1000
MAX_UNCOMPRESSED_BYTES = 50 * 1024 * 1024  # guard against zip bombs

logger = logging.getLogger("attendance.students.import")

_SAVE_ERROR_MESSAGE = (
    "The import failed while saving. No records were imported. Please try again. "
    "If this continues, ask an administrator to check the server log."
)
_READONLY_ERROR_MESSAGE = (
    "The server database is read-only, so the import could not be saved. "
    "No records were imported. Restart the Siri Samadhi Server (or ask an "
    "administrator to check permissions for the server data folder) and try again."
)
_BUSY_ERROR_MESSAGE = (
    "The server database is busy right now, so the import could not be saved. "
    "No records were imported. Please wait a moment and try again."
)
_DISK_FULL_ERROR_MESSAGE = (
    "The server has run out of disk space, so the import could not be saved. "
    "No records were imported. Free some space on the server and try again."
)


def _operational_error_message(exc: OperationalError) -> str:
    """Turn common SQLite/MySQL operational failures into actionable text."""
    message = str(exc).lower()
    if (
        "readonly" in message
        or "read-only" in message
        or "permission denied" in message
    ):
        return _READONLY_ERROR_MESSAGE
    if "locked" in message or "busy" in message:
        return _BUSY_ERROR_MESSAGE
    if "full" in message or "no space" in message:
        return _DISK_FULL_ERROR_MESSAGE
    return _SAVE_ERROR_MESSAGE


REQUIRED_COLUMNS = ("full_name", "admission_date", "date_of_birth")
OPTIONAL_COLUMNS = (
    "address",
    "telephone_number",
    "email",
    "gender",
    "guardian_name",
    "guardian_contact",
    "additional_information",
)
ALL_COLUMNS = REQUIRED_COLUMNS + OPTIONAL_COLUMNS

TEMPLATE_HEADERS = list(ALL_COLUMNS)

DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%m/%d/%Y")


class ImportFileError(ValueError):
    """Raised when the uploaded file cannot be parsed at all."""


def _normalize_header(value: Any) -> str:
    return (
        str(value or "")
        .strip()
        .lower()
        .replace("-", "_")
        .replace(" ", "_")
    )


def _too_many_rows() -> ImportFileError:
    return ImportFileError(f"Too many rows (maximum {MAX_ROWS} per import).")


def _rows_from_csv(content: bytes) -> tuple[list[str], list[tuple[int, dict[str, Any]]]]:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ImportFileError(
            "The CSV file is not valid UTF-8. Please export it as UTF-8 and try again."
        ) from exc

    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        raise ImportFileError("The CSV file is empty.")
    headers = [_normalize_header(h) for h in reader.fieldnames]

    rows: list[tuple[int, dict[str, Any]]] = []
    for index, raw in enumerate(reader, start=2):  # row 1 = header
        row = {
            _normalize_header(key): (value.strip() if isinstance(value, str) else value)
            for key, value in raw.items()
            if key is not None
        }
        if all(value in (None, "") for value in row.values()):
            continue  # skip blank rows, keep spreadsheet row numbers for reporting
        rows.append((index, row))
        if len(rows) > MAX_ROWS:
            raise _too_many_rows()

    return headers, rows


def _check_xlsx_archive(content: bytes) -> None:
    """Reject corrupt archives and compressed files that expand too far."""
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            total_size = sum(info.file_size for info in archive.infolist())
    except zipfile.BadZipFile as exc:
        raise ImportFileError(
            "The Excel file could not be read. Please save it as .xlsx and try again."
        ) from exc

    if total_size > MAX_UNCOMPRESSED_BYTES:
        raise ImportFileError(
            "The Excel file is too large when extracted. Please reduce its size."
        )


def _rows_from_xlsx(content: bytes) -> tuple[list[str], list[tuple[int, dict[str, Any]]]]:
    _check_xlsx_archive(content)

    try:
        workbook = load_workbook(
            io.BytesIO(content),
            read_only=True,
            data_only=True,
            keep_links=False,
        )
    except Exception as exc:
        raise ImportFileError(
            "The Excel file could not be read. Please save it as .xlsx and try again."
        ) from exc

    try:
        sheet = workbook.active
        if sheet is None:
            raise ImportFileError("The Excel file has no worksheets.")

        headers: list[str] | None = None
        rows: list[tuple[int, dict[str, Any]]] = []
        for index, raw in enumerate(sheet.iter_rows(values_only=True), start=1):
            if raw is None or all(cell in (None, "") for cell in raw):
                continue
            if headers is None:
                headers = [_normalize_header(cell) for cell in raw]
                continue

            row: dict[str, Any] = {}
            for column, value in zip(headers, raw):
                if not column:
                    continue
                row[column] = value.strip() if isinstance(value, str) else value
            rows.append((index, row))
            if len(rows) > MAX_ROWS:
                raise _too_many_rows()

        if headers is None:
            raise ImportFileError("The Excel file is empty.")

        return headers, rows
    finally:
        workbook.close()


def parse_upload(filename: str, content: bytes) -> tuple[list[str], list[tuple[int, dict[str, Any]]]]:
    """Decode CSV/XLSX into (normalised headers, [(row_number, row_dict)])."""
    if len(content) == 0:
        raise ImportFileError("The uploaded file is empty.")
    if len(content) > MAX_FILE_BYTES:
        raise ImportFileError("The file is too large (maximum 5 MB).")

    lowered = filename.lower()
    if lowered.endswith(".csv"):
        return _rows_from_csv(content)
    if lowered.endswith((".xlsx", ".xlsm")):
        return _rows_from_xlsx(content)

    raise ImportFileError("Unsupported file type. Upload a .csv or .xlsx file.")


def _parse_date(value: Any, field: str) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value

    text = str(value or "").strip()
    if not text:
        raise ValueError(f"{field} is required")

    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue

    raise ValueError(f"{field} must be a date (YYYY-MM-DD), got {text!r}")


def _cell(row: dict[str, Any], column: str) -> Any:
    value = row.get(column)
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    return value


def validate_row(row_number: int, row: dict[str, Any]) -> tuple[StudentCreate | None, str | None]:
    """Build a validated StudentCreate from one spreadsheet row."""
    try:
        payload = {
            "full_name": _cell(row, "full_name"),
            "admission_date": _parse_date(_cell(row, "admission_date"), "admission_date"),
            "date_of_birth": _parse_date(_cell(row, "date_of_birth"), "date_of_birth"),
        }
        for column in OPTIONAL_COLUMNS:
            value = _cell(row, column)
            payload[column] = value if value != "" else None

        student = StudentCreate(**payload)
    except ValidationError as exc:
        first = exc.errors()[0]
        field = ".".join(str(part) for part in first["loc"]) or "row"
        return None, f"{field}: {first['msg']}"
    except ValueError as exc:
        return None, str(exc)

    return student, None


def _existing_duplicates(
    db: Session,
    students: list[StudentCreate],
) -> dict[tuple[str, date], list[str]]:
    """Fetch existing active duplicates for the whole batch in one query."""
    birth_dates = {student.date_of_birth for student in students}
    if not birth_dates:
        return {}

    rows = db.execute(
        select(
            Student.normalized_name,
            Student.date_of_birth,
            Student.admission_number,
        ).where(
            Student.deleted_at.is_(None),
            Student.date_of_birth.in_(birth_dates),
        )
    ).all()

    duplicates: dict[tuple[str, date], list[str]] = {}
    for normalized_name, date_of_birth, admission_number in rows:
        duplicates.setdefault((normalized_name, date_of_birth), []).append(
            admission_number
        )
    return duplicates


def import_students(
    db: Session,
    filename: str,
    content: bytes,
    allow_duplicates: bool = False,
) -> dict[str, Any]:
    headers, rows = parse_upload(filename, content)

    missing = [column for column in REQUIRED_COLUMNS if column not in headers]
    if missing:
        raise ImportFileError(
            "Missing required column(s): "
            + ", ".join(missing)
            + ". Expected headers: "
            + ", ".join(TEMPLATE_HEADERS)
        )

    if len(rows) == 0:
        raise ImportFileError("No student rows found in the file.")
    if len(rows) > MAX_ROWS:
        raise _too_many_rows()

    failed: list[dict[str, Any]] = []
    duplicates: list[dict[str, Any]] = []
    validated: list[tuple[int, StudentCreate]] = []

    for row_number, row in rows:
        student, error = validate_row(row_number, row)
        if student is None:
            failed.append({"row": row_number, "message": error or "Invalid row"})
            continue
        validated.append((row_number, student))

    try:
        existing = _existing_duplicates(db, [student for _, student in validated])
    except SQLAlchemyError as exc:
        db.rollback()
        logger.exception("Student import failed while checking for duplicates")
        raise ImportFileError(
            "The import failed while checking for duplicates. No records were imported. Please try again."
        ) from exc

    # Track name+DOB pairs seen within this batch so a file containing
    # the same student twice is also treated as a duplicate.
    seen_in_batch: set[tuple[str, date]] = set()
    accepted: list[tuple[int, StudentCreate]] = []

    for row_number, student in validated:
        batch_key = (normalize_name(student.full_name), student.date_of_birth)
        batch_duplicate = batch_key in seen_in_batch
        matches = existing.get(batch_key, [])

        if not allow_duplicates and (matches or batch_duplicate):
            if matches:
                message = "Potential duplicate of " + ", ".join(matches)
            else:
                message = "Potential duplicate within this file"
            duplicates.append(
                {
                    "row": row_number,
                    "full_name": student.full_name,
                    "message": message,
                }
            )
            continue

        accepted.append((row_number, student))
        seen_in_batch.add(batch_key)

    imported: list[dict[str, Any]] = []
    max_attempts = 3
    for attempt in range(1, max_attempts + 1):
        imported = []
        try:
            year_counts = Counter(
                student.admission_date.year for _, student in accepted
            )
            next_suffix_by_year: dict[int, int] = {}
            for year in sorted(year_counts):
                next_suffix_by_year[year] = reserve_admission_numbers(
                    db, year, year_counts[year]
                )

            for row_number, student in accepted:
                year = student.admission_date.year
                suffix = next_suffix_by_year[year]
                next_suffix_by_year[year] = suffix + 1
                admission_number = f"{year}{suffix:03d}"
                now = utcnow()

                db_student = Student(
                    admission_number=admission_number,
                    normalized_name=normalize_name(student.full_name),
                    created_at=now,
                    updated_at=now,
                    **student.model_dump(exclude={"confirm_duplicate"}),
                )
                db.add(db_student)
                record_change(db, "student", db_student, "create", is_new=True)
                imported.append(
                    {
                        "row": row_number,
                        "admission_number": admission_number,
                        "full_name": student.full_name,
                    }
                )

            db.flush()
            db.commit()
            break
        except AdmissionNumberUnavailable:
            db.rollback()
            raise
        except OperationalError as exc:
            db.rollback()
            message = str(exc).lower()
            if (
                attempt < max_attempts
                and ("locked" in message or "busy" in message)
            ):
                logger.warning(
                    "Student import database was busy (attempt %s/%s); retrying",
                    attempt,
                    max_attempts,
                )
                time.sleep(0.5 * attempt)
                continue
            logger.exception("Student import failed while saving")
            raise ImportFileError(_operational_error_message(exc)) from exc
        except SQLAlchemyError as exc:
            db.rollback()
            logger.exception("Student import failed while saving")
            raise ImportFileError(_SAVE_ERROR_MESSAGE) from exc

    return {
        "imported": len(imported),
        "failed": len(failed),
        "skipped_duplicates": len(duplicates),
        "total_rows": len(rows),
        "rows": imported,
        "errors": failed,
        "duplicates": duplicates,
    }
