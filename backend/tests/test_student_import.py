"""Unit tests for CSV/XLSX import parsing and validation."""

import csv
import io
import os
import sqlite3
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest import mock

os.environ.setdefault(
    "JWT_SECRET", "test-secret-that-is-at-least-32-characters-long"
)
os.environ.setdefault("DATABASE_URL", "sqlite+pysqlite:///:memory:")

from sqlalchemy import create_engine, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import student_import
from database import Base, upgrade_sqlite_schema
from models import AdmissionSequence, Student, SyncChange
from student_import import (
    ImportFileError,
    _normalize_header,
    _parse_date,
    import_students,
    parse_upload,
    validate_row,
)


class ParseDateTests(unittest.TestCase):
    def test_accepts_supported_string_formats(self):
        for value in ("2012-05-10", "10/05/2012", "10-05-2012", "10.05.2012"):
            self.assertEqual(_parse_date(value, "date_of_birth"), date(2012, 5, 10))

    def test_accepts_python_dates_and_datetimes(self):
        self.assertEqual(
            _parse_date(datetime(2012, 5, 10, 8, 30), "dob"), date(2012, 5, 10)
        )
        self.assertEqual(_parse_date(date(2012, 5, 10), "dob"), date(2012, 5, 10))

    def test_rejects_blank_and_garbage(self):
        with self.assertRaises(ValueError):
            _parse_date("", "date_of_birth")
        with self.assertRaises(ValueError):
            _parse_date("not-a-date", "date_of_birth")


class ParseUploadTests(unittest.TestCase):
    def test_csv_headers_and_rows_are_normalised(self):
        content = (
            "Full Name,Admission Date,Date Of Birth\n"
            "Nimal Perera,2013-08-01,2012-05-10\n"
        ).encode("utf-8")
        headers, rows = parse_upload("students.csv", content)

        self.assertEqual(headers, ["full_name", "admission_date", "date_of_birth"])
        self.assertEqual(len(rows), 1)
        row_number, row = rows[0]
        self.assertEqual(row_number, 2)
        self.assertEqual(row["full_name"], "Nimal Perera")

    def test_csv_with_utf8_bom_is_accepted(self):
        content = "\ufefffull_name,admission_date,date_of_birth\nA,2020-01-01,2012-01-01\n".encode(
            "utf-8"
        )
        headers, _ = parse_upload("students.csv", content)
        self.assertEqual(headers[0], "full_name")

    def test_empty_upload_is_rejected(self):
        with self.assertRaises(ImportFileError):
            parse_upload("students.csv", b"")

    def test_unsupported_extension_is_rejected(self):
        with self.assertRaises(ImportFileError):
            parse_upload("students.pdf", b"some content")

    def test_header_normalisation(self):
        self.assertEqual(_normalize_header(" Date-Of-Birth "), "date_of_birth")

    def test_blank_csv_rows_are_skipped(self):
        content = (
            "full_name,admission_date,date_of_birth\n"
            "Nimal Perera,2013-08-01,2012-05-10\n"
            ",,\n"
            "\n"
        ).encode("utf-8")
        _, rows = parse_upload("students.csv", content)
        self.assertEqual(len(rows), 1)

    def test_too_many_rows_are_rejected_while_parsing(self):
        lines = ["full_name,admission_date,date_of_birth"]
        lines.extend(
            f"Student {index},2013-08-01,2012-05-10" for index in range(1001)
        )
        with self.assertRaises(ImportFileError):
            parse_upload("students.csv", "\n".join(lines).encode("utf-8"))

    def test_invalid_xlsx_archive_is_rejected(self):
        with self.assertRaises(ImportFileError):
            parse_upload("students.xlsx", b"not a zip file")


class ValidateRowTests(unittest.TestCase):
    def test_valid_row_builds_student_create(self):
        student, error = validate_row(
            2,
            {
                "full_name": " Nimal  Perera ",
                "admission_date": "2013-08-01",
                "date_of_birth": "2012-05-10",
                "address": "",
                "telephone_number": "0771234567",
            },
        )

        self.assertIsNone(error)
        self.assertIsNotNone(student)
        self.assertEqual(student.full_name, "Nimal Perera")
        self.assertEqual(student.admission_date, date(2013, 8, 1))
        self.assertIsNone(student.address)
        self.assertEqual(student.telephone_number, "0771234567")

    def test_invalid_row_returns_message(self):
        student, error = validate_row(
            3,
            {
                "full_name": "Nimal Perera",
                "admission_date": "nope",
                "date_of_birth": "2012-05-10",
            },
        )

        self.assertIsNone(student)
        self.assertIn("admission_date", error or "")


def csv_content(rows: list[tuple[str, str, str]]) -> bytes:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["full_name", "admission_date", "date_of_birth"])
    writer.writerows(rows)
    return buffer.getvalue().encode("utf-8")


class ImportSaveTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine, expire_on_commit=False)
        self.env_patch = mock.patch.dict(
            os.environ,
            {"APP_ROLE": "office", "SYNC_ENABLED": "false"},
            clear=False,
        )
        self.env_patch.start()

    def tearDown(self):
        self.env_patch.stop()
        self.engine.dispose()

    def test_import_saves_students_and_outbox_entries(self):
        db = self.Session()
        try:
            result = import_students(
                db,
                "students.csv",
                csv_content(
                    [
                        ("Nimal Perera", "2013-08-01", "2012-05-10"),
                        ("Kamala Silva", "2013-08-01", "2012-06-11"),
                    ]
                ),
            )
            self.assertEqual(result["imported"], 2)
            self.assertEqual(result["failed"], 0)
            students = db.scalars(
                select(Student).order_by(Student.admission_number)
            ).all()
            self.assertEqual(
                [student.admission_number for student in students],
                ["2013001", "2013002"],
            )
            changes = db.scalars(select(SyncChange)).all()
            self.assertEqual(len(changes), 2)
            self.assertTrue(all(change.status == "pending" for change in changes))
        finally:
            db.close()

    def test_readonly_database_reports_actionable_error_and_logs_cause(self):
        db = self.Session()
        try:
            readonly = OperationalError(
                "INSERT INTO admission_sequences (year, last_number) VALUES (?, ?)",
                (2012, 0),
                sqlite3.OperationalError("attempt to write a readonly database"),
            )
            with mock.patch.object(
                student_import,
                "reserve_admission_numbers",
                side_effect=readonly,
            ):
                with self.assertLogs(
                    "attendance.students.import", level="ERROR"
                ) as logs:
                    with self.assertRaises(ImportFileError) as ctx:
                        import_students(
                            db,
                            "students.csv",
                            csv_content(
                                [("Nimal Perera", "2013-08-01", "2012-05-10")]
                            ),
                        )
            self.assertIn("read-only", str(ctx.exception))
            self.assertIn("readonly database", "\n".join(logs.output).lower())
            self.assertEqual(db.scalars(select(Student)).all(), [])
        finally:
            db.close()

    def test_import_repairs_stale_admission_sequence(self):
        db = self.Session()
        try:
            db.add(
                Student(
                    admission_number="2013005",
                    normalized_name="old student",
                    full_name="Old Student",
                    date_of_birth=date(2012, 1, 1),
                    admission_date=date(2013, 1, 1),
                )
            )
            db.add(AdmissionSequence(year=2013, last_number=1))
            db.commit()

            result = import_students(
                db,
                "students.csv",
                csv_content(
                    [("New Student", "2013-08-01", "2012-05-10")]
                ),
            )
            self.assertEqual(result["imported"], 1)
            self.assertEqual(
                result["rows"][0]["admission_number"], "2013006"
            )
        finally:
            db.close()

    def test_upgrade_legacy_sqlite_schema_adds_sync_columns(self):
        with tempfile.TemporaryDirectory() as td:
            engine = create_engine(
                f"sqlite:///{Path(td) / 'legacy.db'}",
                connect_args={"check_same_thread": False},
            )
            try:
                with engine.begin() as connection:
                    connection.exec_driver_sql(
                        "CREATE TABLE users ("
                        "id INTEGER PRIMARY KEY, email VARCHAR(256) NOT NULL)"
                    )
                    connection.exec_driver_sql(
                        "CREATE TABLE students ("
                        "id INTEGER PRIMARY KEY, full_name VARCHAR(255) NOT NULL)"
                    )
                    connection.exec_driver_sql(
                        "INSERT INTO users (id, email) "
                        "VALUES (1, 'admin@example.com')"
                    )
                    connection.exec_driver_sql(
                        "INSERT INTO students (id, full_name) "
                        "VALUES (1, 'Old Student')"
                    )

                upgrade_sqlite_schema(engine)
                upgrade_sqlite_schema(engine)  # idempotent

                with engine.connect() as connection:
                    for table in ("users", "students"):
                        columns = {
                            row[1]
                            for row in connection.exec_driver_sql(
                                f"PRAGMA table_info({table})"
                            ).fetchall()
                        }
                        self.assertIn("sync_id", columns)
                        self.assertIn("version", columns)
                        row = connection.exec_driver_sql(
                            f"SELECT sync_id, version FROM {table} WHERE id = 1"
                        ).one()
                        self.assertTrue(row[0])
                        self.assertEqual(row[1], 0)
            finally:
                engine.dispose()


if __name__ == "__main__":
    unittest.main()
