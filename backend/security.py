import logging
import os
from datetime import datetime, timedelta, timezone

import jwt
from dotenv import load_dotenv
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pwdlib import PasswordHash
from sqlalchemy.orm import Session

from database import get_db
from models import User

load_dotenv()

logger = logging.getLogger("attendance.security")

password_hash = PasswordHash.recommended()

JWT_SECRET = os.getenv("JWT_SECRET")
JWT_ALGORITHM = os.getenv("JWT_ALGORITHM", "HS256")
_ALLOWED_JWT_ALGORITHMS = {"HS256", "HS384", "HS512"}

# The example secret in .env.example is public knowledge; deploying with it
# would let anyone forge tokens. Reject it (and obvious placeholders) at
# startup instead of silently accepting a known secret.
_PLACEHOLDER_SECRETS = {
    "change-me-to-a-long-random-string-at-least-32-characters",
}
_PLACEHOLDER_MARKERS = (
    "change-me",
    "change_me",
    "changeme",
    "your-secret",
    "your_secret",
    "example-secret",
    "example_secret",
    "replace-me",
    "replace_with",
)


def _is_placeholder_secret(value: str) -> bool:
    lowered = value.strip().lower()
    if lowered in _PLACEHOLDER_SECRETS:
        return True
    return any(marker in lowered for marker in _PLACEHOLDER_MARKERS)

if not JWT_SECRET:
    raise RuntimeError("JWT_SECRET is not set (check backend/.env)")

if JWT_ALGORITHM not in _ALLOWED_JWT_ALGORITHMS:
    raise RuntimeError(
        f"Unsupported JWT_ALGORITHM {JWT_ALGORITHM!r}. "
        f"Use one of: {', '.join(sorted(_ALLOWED_JWT_ALGORITHMS))}."
    )

if _is_placeholder_secret(JWT_SECRET):
    raise RuntimeError(
        "JWT_SECRET looks like a placeholder (e.g. from .env.example). "
        "Generate a strong random secret; see backend/README.md."
    )

if len(JWT_SECRET) < 32:
    logger.warning(
        "JWT_SECRET is shorter than 32 characters; use a longer random secret."
    )


def _resolve_expiry_seconds() -> int:
    """Honour ACCESS_TOKEN_EXPIRE_SECONDS when set, else use minutes.

    The seconds override is useful for short-lived local test sessions.
    """
    raw_seconds = os.getenv("ACCESS_TOKEN_EXPIRE_SECONDS")
    if raw_seconds not in (None, ""):
        try:
            seconds = int(raw_seconds)
        except ValueError as exc:
            raise RuntimeError(
                "ACCESS_TOKEN_EXPIRE_SECONDS must be an integer"
            ) from exc
    else:
        raw_minutes = os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "30")
        try:
            seconds = int(raw_minutes) * 60
        except ValueError as exc:
            raise RuntimeError(
                "ACCESS_TOKEN_EXPIRE_MINUTES must be an integer"
            ) from exc

    if seconds <= 0:
        raise RuntimeError("Token expiry must be a positive number of seconds")
    return seconds


ACCESS_TOKEN_EXPIRE_SECONDS = _resolve_expiry_seconds()
ACCESS_TOKEN_EXPIRE_MINUTES = max(1, ACCESS_TOKEN_EXPIRE_SECONDS // 60)

# Token may arrive via Authorization header (API clients, Swagger UI)
# or via the httpOnly auth cookie set by the browser login flow.
bearer_scheme = HTTPBearer(auto_error=False)


def oauth2_scheme(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> str | None:
    return credentials.credentials if credentials else None


AUTH_COOKIE_NAME = "access_token"


def hash_password(password: str) -> str:
    return password_hash.hash(password)


def verify_password(
        password: str,
        hashed_password: str,
) -> bool:
    try:
        return password_hash.verify(password, hashed_password)
    except Exception:
        # A malformed/unsupported stored hash must never turn into a 500.
        return False


# Verifying a dummy hash when the account does not exist keeps response times
# similar, making account enumeration through timing impractical.
_DUMMY_PASSWORD_HASH = hash_password("not-a-real-user-password")


def verify_dummy_password(password: str) -> None:
    verify_password(password, _DUMMY_PASSWORD_HASH)


def create_access_token(user_id: int, token_version: int = 0) -> str:
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(seconds=ACCESS_TOKEN_EXPIRE_SECONDS)

    payload = {
        "sub": str(user_id),
        "iat": now,
        "exp": expires_at,
        "tv": int(token_version or 0),
    }

    return jwt.encode(
        payload,
        JWT_SECRET,
        algorithm=JWT_ALGORITHM
    )


def decode_access_token(token: str) -> dict:
    try:
        return jwt.decode(
            token,
            JWT_SECRET,
            algorithms=[JWT_ALGORITHM],
            options={"require": ["exp", "sub"]},
        )
    except jwt.PyJWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_current_user(
    request: Request,
    token: str | None = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
) -> User:
    if not token:
        token = request.cookies.get(AUTH_COOKIE_NAME)

    if not token:
        raise _unauthorized("Not authenticated")

    payload = decode_access_token(token)
    try:
        user_id = int(payload.get("sub"))
        token_version = int(payload.get("tv", 0))
    except (TypeError, ValueError):
        raise _unauthorized("Invalid token payload")

    user = db.get(User, user_id)
    if user is None:
        raise _unauthorized("User not found")

    if getattr(user, "is_active", True) is False:
        raise _unauthorized("Account is inactive")

    if token_version != int(getattr(user, "token_version", 0) or 0):
        raise _unauthorized("Token has been revoked")

    return user


def revoke_token(db: Session, token: str) -> None:
    """Invalidate all tokens issued for the token's user (best effort)."""
    try:
        payload = decode_access_token(token)
        user_id = int(payload.get("sub"))
    except (HTTPException, TypeError, ValueError):
        return

    user = db.get(User, user_id)
    if user is None:
        return

    user.token_version = int(getattr(user, "token_version", 0) or 0) + 1
    try:
        db.commit()
    except Exception:
        db.rollback()
        logger.exception("Failed to persist logout token revocation")
