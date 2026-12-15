"""Unit tests for authorization helpers and client-IP resolution."""

import unittest
from unittest import mock

from fastapi import HTTPException, status
from starlette.requests import Request

import main
from main import _client_ip
from models import User
from students import _require_admin_confirm_duplicate


def make_user(role: str) -> User:
    return User(id=1, email="user@example.com", hashed_password="x", role=role)


class AdminDuplicateOverrideTests(unittest.TestCase):
    def test_staff_without_override_is_allowed(self):
        _require_admin_confirm_duplicate(False, make_user("staff"))

    def test_staff_with_override_is_forbidden(self):
        with self.assertRaises(HTTPException) as ctx:
            _require_admin_confirm_duplicate(True, make_user("staff"))
        self.assertEqual(ctx.exception.status_code, status.HTTP_403_FORBIDDEN)

    def test_admin_with_override_is_allowed(self):
        _require_admin_confirm_duplicate(True, make_user("admin"))


def request_with_forwarded_for() -> Request:
    return Request(
        {
            "type": "http",
            "headers": [(b"x-forwarded-for", b"203.0.113.5")],
            "client": ("192.0.2.9", 12345),
        }
    )


class ClientIpTests(unittest.TestCase):
    def test_uses_socket_address_by_default(self):
        self.assertEqual(_client_ip(request_with_forwarded_for()), "192.0.2.9")

    def test_uses_forwarded_header_when_trusted(self):
        with mock.patch.object(main, "TRUST_PROXY_HEADERS", True):
            self.assertEqual(_client_ip(request_with_forwarded_for()), "203.0.113.5")


class LoginRateLimitTests(unittest.TestCase):
    def setUp(self):
        self._saved_failures = dict(main._login_failures)
        main._login_failures.clear()

    def tearDown(self):
        main._login_failures.clear()
        main._login_failures.update(self._saved_failures)

    def test_window_counts_and_expires(self):
        with mock.patch.object(main, "LOGIN_RATE_LIMIT", 3):
            for _ in range(3):
                main._record_failure("198.51.100.1")
            self.assertTrue(main._too_many_failures("198.51.100.1"))
            main._clear_failures("198.51.100.1")
            self.assertFalse(main._too_many_failures("198.51.100.1"))

    def test_tracked_ips_are_bounded(self):
        with mock.patch.object(main, "_LOGIN_FAILURES_MAX_IPS", 2):
            for index in range(5):
                main._record_failure(f"198.51.100.{index}")
        self.assertLessEqual(len(main._login_failures), 2)


if __name__ == "__main__":
    unittest.main()
