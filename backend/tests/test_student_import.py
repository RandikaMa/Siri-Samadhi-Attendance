"""Unit tests for CSV/XLSX import parsing and validation."""

import unittest
from datetime import date, datetime

from student_import import (
    ImportFileError,
    _normalize_header,
    _parse_date,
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


if __name__ == "__main__":
    unittest.main()
