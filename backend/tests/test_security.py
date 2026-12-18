"""Unit tests for JWT helpers and password verification."""

import unittest
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import HTTPException, status

from security import (
    JWT_ALGORITHM,
    JWT_SECRET,
    _is_placeholder_secret,
    create_access_token,
    decode_access_token,
    verify_password,
)


class TokenTests(unittest.TestCase):
    def test_token_contains_subject_expiry_and_version(self):
        payload = decode_access_token(create_access_token(42, token_version=3))
        self.assertEqual(payload["sub"], "42")
        self.assertEqual(payload["tv"], 3)
        self.assertIn("exp", payload)
        self.assertIn("iat", payload)

    def test_expired_token_is_rejected(self):
        expired = jwt.encode(
            {
                "sub": "1",
                "exp": datetime.now(timezone.utc) - timedelta(seconds=1),
            },
            JWT_SECRET,
            algorithm=JWT_ALGORITHM,
        )
        with self.assertRaises(HTTPException) as ctx:
            decode_access_token(expired)
        self.assertEqual(ctx.exception.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_token_without_expiry_is_rejected(self):
        no_expiry = jwt.encode(
            {"sub": "1"},
            JWT_SECRET,
            algorithm=JWT_ALGORITHM,
        )
        with self.assertRaises(HTTPException):
            decode_access_token(no_expiry)


class PlaceholderSecretTests(unittest.TestCase):
    def test_example_secret_is_detected(self):
        self.assertTrue(
            _is_placeholder_secret(
                "change-me-to-a-long-random-string-at-least-32-characters"
            )
        )

    def test_obvious_placeholders_are_detected(self):
        self.assertTrue(_is_placeholder_secret("ChangeMe1234567890"))
        self.assertTrue(_is_placeholder_secret("your-secret-here-please"))

    def test_random_secret_is_not_flagged(self):
        self.assertFalse(
            _is_placeholder_secret(
                "x9f2Kq7pL4mZ8vN1bR6tY3wS5dH0jF2gA8kM4pQ7rT1yU6iO9eW3zX"
            )
        )


class PasswordVerificationTests(unittest.TestCase):
    def test_malformed_hash_returns_false_instead_of_raising(self):
        self.assertFalse(verify_password("anything", "not-a-valid-hash"))


if __name__ == "__main__":
    unittest.main()
