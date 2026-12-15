"""Unit tests for request/response schemas."""

import unittest
from datetime import date, datetime

from pydantic import ValidationError

from schemas import LoginRequest, StudentResponse, UserCreate


class UserCreateTests(unittest.TestCase):
    def test_short_password_is_rejected(self):
        with self.assertRaises(ValidationError):
            UserCreate(email="admin@example.com", password="short")

    def test_eight_character_password_is_accepted(self):
        user = UserCreate(email="admin@example.com", password="longenough")
        self.assertEqual(user.password, "longenough")

    def test_email_is_trimmed_and_lowercased(self):
        user = UserCreate(email=" Admin@Example.COM ", password="longenough")
        self.assertEqual(user.email, "admin@example.com")

    def test_login_rejects_oversized_password(self):
        with self.assertRaises(ValidationError):
            LoginRequest(email="admin@example.com", password="x" * 129)


class StudentResponseTests(unittest.TestCase):
    def test_naive_timestamps_are_serialised_as_utc(self):
        student = StudentResponse(
            id=1,
            admission_number="2026001",
            full_name="Nimal Perera",
            admission_date=date(2026, 1, 10),
            date_of_birth=date(2012, 5, 10),
            normalized_name="nimal perera",
            created_at=datetime(2026, 1, 10, 12, 0, 0),
            updated_at=datetime(2026, 1, 10, 12, 30, 0),
        )

        payload = student.model_dump(mode="json")
        self.assertTrue(payload["created_at"].endswith("+00:00"))
        self.assertTrue(payload["updated_at"].endswith("+00:00"))


if __name__ == "__main__":
    unittest.main()
