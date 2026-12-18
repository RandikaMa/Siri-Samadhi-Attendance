"""API integration tests for authentication and authorization.

Runs against an in-memory SQLite database via FastAPI dependency
overrides, so it never touches the configured (MySQL) database.
Student creation's happy path is not covered here because admission
number generation uses MySQL-specific SQL; the authorization checks
that run before it are covered.
"""

import os

# Must be set before importing main/security/database so the app can be
# imported without a local .env. load_dotenv() does not override these.
os.environ.setdefault(
    "JWT_SECRET", "test-secret-that-is-at-least-32-characters-long"
)
os.environ.setdefault("DATABASE_URL", "sqlite+pysqlite:///:memory:")

import unittest
from datetime import date
from unittest import mock

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import main
from database import Base, get_db
from main import app
from models import Student, User
from security import hash_password

engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSession = sessionmaker(bind=engine, expire_on_commit=False)
Base.metadata.create_all(engine)


def override_get_db():
    db = TestingSession()
    try:
        yield db
    finally:
        db.close()


app.dependency_overrides[get_db] = override_get_db

STUDENT_PAYLOAD = {
    "full_name": "Nimal Perera",
    "admission_date": "2026-01-10",
    "date_of_birth": "2012-05-10",
}


def seed_user(email, password="correct-horse-1", role="staff", is_active=True):
    db = TestingSession()
    try:
        user = User(
            email=email,
            hashed_password=hash_password(password),
            role=role,
            is_active=is_active,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        return user.id
    finally:
        db.close()


def seed_student():
    db = TestingSession()
    try:
        student = Student(
            admission_number="2026001",
            admission_date=date(2026, 1, 10),
            full_name="Nimal Perera",
            normalized_name="nimal perera",
            date_of_birth=date(2012, 5, 10),
        )
        db.add(student)
        db.commit()
        db.refresh(student)
        return student.id
    finally:
        db.close()


class ApiAuthTests(unittest.TestCase):
    def setUp(self):
        self._saved_failures = dict(main._login_failures)
        main._login_failures.clear()
        db = TestingSession()
        try:
            db.query(Student).delete()
            db.query(User).delete()
            db.commit()
        finally:
            db.close()
        self.client = TestClient(app, raise_server_exceptions=False)

    def tearDown(self):
        self.client.close()
        main._login_failures.clear()
        main._login_failures.update(self._saved_failures)

    def login(self, email, password="correct-horse-1"):
        return self.client.post("/login", json={"email": email, "password": password})

    def test_health_ok(self):
        response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})

    def test_student_routes_require_authentication(self):
        self.assertEqual(self.client.get("/api/students").status_code, 401)
        self.assertEqual(
            self.client.get("/api/students/summary?year=2026").status_code, 401
        )
        self.assertEqual(
            self.client.post("/api/students", json=STUDENT_PAYLOAD).status_code,
            401,
        )
        self.assertEqual(self.client.get("/me").status_code, 401)

    def test_wrong_password_is_rejected(self):
        seed_user("staff@example.com")
        response = self.login("staff@example.com", "wrong-password")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["detail"], "Invalid Email or Password")

    def test_unknown_user_is_rejected(self):
        response = self.login("nobody@example.com")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()["detail"], "Invalid Email or Password")

    def test_login_then_me(self):
        seed_user("staff@example.com", role="staff")
        response = self.login("staff@example.com")
        self.assertEqual(response.status_code, 200)
        self.assertIn("access_token", response.json())

        me = self.client.get("/me")
        self.assertEqual(me.status_code, 200)
        self.assertEqual(me.json()["email"], "staff@example.com")
        self.assertEqual(me.json()["role"], "staff")

    def test_logout_revokes_previously_issued_token(self):
        seed_user("staff@example.com")
        token = self.login("staff@example.com").json()["access_token"]

        self.assertEqual(self.client.post("/logout").status_code, 200)

        # The browser cookie is cleared, and the old bearer token is revoked.
        self.assertEqual(self.client.get("/me").status_code, 401)
        reused = self.client.get(
            "/me", headers={"Authorization": f"Bearer {token}"}
        )
        self.assertEqual(reused.status_code, 401)

    def test_inactive_user_cannot_login(self):
        seed_user("disabled@example.com", is_active=False)
        response = self.login("disabled@example.com")
        self.assertEqual(response.status_code, 403)

    def test_registration_is_disabled_by_default(self):
        with mock.patch.object(main, "ALLOW_REGISTRATION", False):
            response = self.client.post(
                "/register",
                json={"email": "new@example.com", "password": "longenough1"},
            )
        self.assertEqual(response.status_code, 403)

    def test_staff_cannot_delete_student(self):
        seed_user("staff@example.com", role="staff")
        student_id = seed_student()
        self.login("staff@example.com")

        response = self.client.delete(f"/api/students/{student_id}")
        self.assertEqual(response.status_code, 403)

        db = TestingSession()
        try:
            student = db.get(Student, student_id)
            self.assertIsNotNone(student)
            self.assertIsNone(student.deleted_at)
        finally:
            db.close()

    def test_admin_can_delete_student(self):
        seed_user("admin@example.com", role="admin")
        student_id = seed_student()
        self.login("admin@example.com")

        response = self.client.delete(f"/api/students/{student_id}")
        self.assertEqual(response.status_code, 204)
        self.assertEqual(
            self.client.get(f"/api/students/{student_id}").status_code, 404
        )

    def test_staff_cannot_confirm_duplicate_override(self):
        seed_user("staff@example.com", role="staff")
        self.login("staff@example.com")

        response = self.client.post(
            "/api/students",
            json={**STUDENT_PAYLOAD, "confirm_duplicate": True},
        )
        self.assertEqual(response.status_code, 403)


class DocsToggleTests(unittest.TestCase):
    """ENABLE_API_DOCS is read at import time; covered by manual checks."""

    def test_flag_matches_app_configuration(self):
        if main.ENABLE_API_DOCS:
            self.assertEqual(main.app.docs_url, "/docs")
        else:
            self.assertIsNone(main.app.docs_url)


if __name__ == "__main__":
    unittest.main()
