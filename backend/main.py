import logging
import os
import threading
import time
from collections import deque
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from backup_service import BackupWorker
from database import IS_SQLITE, engine, get_db, init_database, sessionLocal
from models import User
from schemas import (
    LoginRequest,
    TokenResponse,
    UserCreate,
    UserResponse,
)
from security import (
    ACCESS_TOKEN_EXPIRE_SECONDS,
    AUTH_COOKIE_NAME,
    create_access_token,
    get_current_user,
    hash_password,
    oauth2_scheme,
    revoke_token,
    verify_dummy_password,
    verify_password,
)
from students import router as students_router
from sync_api import router as sync_router
from sync_config import env_bool, get_sync_settings
from sync_engine import SyncWorker
from sync_service import record_change
from system_api import router as system_router


load_dotenv()

logger = logging.getLogger("attendance")

# Open self-registration is disabled by default. Set ALLOW_REGISTRATION=true
# in the environment to create accounts. The first account created becomes an
# administrator; later accounts are staff.
ALLOW_REGISTRATION = os.getenv("ALLOW_REGISTRATION", "false").lower() in {
    "1",
    "true",
    "yes",
}

# Set COOKIE_SECURE=true when serving over HTTPS (e.g. behind a TLS proxy).
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "false").lower() in {
    "1",
    "true",
    "yes",
}

# Only trust X-Forwarded-For when the app runs behind a reverse proxy you
# control. Otherwise clients could spoof the header and bypass the login rate
# limit.
TRUST_PROXY_HEADERS = os.getenv("TRUST_PROXY_HEADERS", "false").lower() in {
    "1",
    "true",
    "yes",
}

# Set ENABLE_API_DOCS=false in production to disable /docs, /redoc and
# /openapi.json. Enabled by default so local Swagger UI keeps working.
ENABLE_API_DOCS = os.getenv("ENABLE_API_DOCS", "true").lower() in {
    "1",
    "true",
    "yes",
}

# Comma-separated list of browser origins allowed to call the API.
CORS_ORIGINS = [
    origin.strip()
    for origin in os.getenv(
        "CORS_ORIGINS", "http://localhost:5173"
    ).split(",")
    if origin.strip()
]

if "*" in CORS_ORIGINS:
    raise RuntimeError(
        "CORS_ORIGINS cannot contain '*' because credentials are enabled. "
        "List the allowed origins explicitly."
    )

# Simple in-memory rate limiter for the login endpoint:
# 10 failed attempts per minute per client IP.
LOGIN_RATE_LIMIT = 10
LOGIN_RATE_WINDOW_SECONDS = 60
_LOGIN_FAILURES_MAX_IPS = 1024
_login_failures: dict[str, deque] = {}
_login_lock = threading.Lock()
_registration_lock = threading.Lock()

AUTH_PATHS = {"/login", "/logout", "/register", "/me"}
UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def _client_ip(request: Request) -> str:
    if TRUST_PROXY_HEADERS:
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _too_many_failures(ip: str) -> bool:
    now = time.monotonic()
    with _login_lock:
        attempts = _login_failures.get(ip)
        if attempts is None:
            return False
        while attempts and now - attempts[0] > LOGIN_RATE_WINDOW_SECONDS:
            attempts.popleft()
        return len(attempts) >= LOGIN_RATE_LIMIT


def _prune_login_failures(now: float) -> None:
    """Drop IPs with no recent failures so the map cannot grow forever."""
    stale = [
        key
        for key, attempts in _login_failures.items()
        if not attempts or now - attempts[-1] > LOGIN_RATE_WINDOW_SECONDS
    ]
    for key in stale:
        del _login_failures[key]


def _record_failure(ip: str) -> None:
    now = time.monotonic()
    with _login_lock:
        attempts = _login_failures.get(ip)
        if attempts is None:
            if len(_login_failures) >= _LOGIN_FAILURES_MAX_IPS:
                _prune_login_failures(now)
                if len(_login_failures) >= _LOGIN_FAILURES_MAX_IPS:
                    oldest_ip = min(
                        _login_failures,
                        key=lambda key: (
                            _login_failures[key][-1]
                            if _login_failures[key]
                            else 0.0
                        ),
                    )
                    del _login_failures[oldest_ip]
            attempts = deque()
            _login_failures[ip] = attempts
        while attempts and now - attempts[0] > LOGIN_RATE_WINDOW_SECONDS:
            attempts.popleft()
        attempts.append(now)


def _clear_failures(ip: str) -> None:
    with _login_lock:
        _login_failures.pop(ip, None)


def _origin_allowed(request: Request, origin: str) -> bool:
    if origin in CORS_ORIGINS:
        return True
    parsed = urlparse(origin)
    host = request.headers.get("host")
    return bool(parsed.netloc and host and parsed.netloc.lower() == host.lower())


def _resolve_frontend_dist() -> Path | None:
    configured = os.getenv("FRONTEND_DIST")
    candidates: list[Path] = []
    if configured:
        candidates.append(Path(configured))
    candidates.append(Path(__file__).resolve().parent.parent / "frontend" / "dist")
    for candidate in candidates:
        if (candidate / "index.html").is_file():
            return candidate
    return None


FRONTEND_DIST = _resolve_frontend_dist()


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Automatic database initialisation for fresh SQLite office installations.
    if IS_SQLITE:
        init_database()

    sync_worker: SyncWorker | None = None
    settings = get_sync_settings()
    if settings.is_office and settings.enabled and settings.configured:
        sync_worker = SyncWorker(sessionLocal, settings)
        sync_worker.start()
    app.state.sync_worker = sync_worker

    backup_worker: BackupWorker | None = None
    database_file = engine.url.database
    if (
        env_bool("BACKUP_ENABLED", True)
        and database_file
        and database_file != ":memory:"
    ):
        backup_worker = BackupWorker(engine, sessionLocal)
        backup_worker.start()
    app.state.backup_worker = backup_worker

    try:
        yield
    finally:
        if sync_worker is not None:
            sync_worker.stop()
            sync_worker.join(timeout=5)
        if backup_worker is not None:
            backup_worker.stop()
            backup_worker.join(timeout=5)


app = FastAPI(
    title="Attendance System",
    description="Simple attendance",
    version="1.1.0",
    docs_url="/docs" if ENABLE_API_DOCS else None,
    redoc_url="/redoc" if ENABLE_API_DOCS else None,
    openapi_url="/openapi.json" if ENABLE_API_DOCS else None,
    lifespan=lifespan,
)


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(
    request: Request,
    exc: RequestValidationError,
):
    """Return validation errors without echoing submitted values.

    FastAPI's default 422 handler includes the raw ``input`` (which would echo
    passwords back to the client and into logs). Only structured, safe fields
    are returned instead.
    """
    errors = []
    for error in exc.errors():
        loc = error.get("loc", ())
        field = ".".join(
            str(part)
            for part in loc
            if part not in ("body", "query", "path")
        )
        errors.append(
            {
                "loc": [
                    part if isinstance(part, int) else str(part)
                    for part in loc
                ],
                "field": field or "request",
                "msg": error.get("msg", "Invalid value"),
                "type": error.get("type", "value_error"),
            }
        )
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        content={"detail": errors},
    )


@app.middleware("http")
async def catch_unhandled_errors(request: Request, call_next):
    """Return a safe JSON 500 instead of leaking internal error details."""
    try:
        return await call_next(request)
    except Exception:
        logger.exception(
            "Unhandled error handling %s %s", request.method, request.url.path
        )
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={
                "detail": "An unexpected error occurred. Please try again later."
            },
        )


@app.middleware("http")
async def verify_cookie_request_origin(request: Request, call_next):
    """Reject cross-site state-changing requests authenticated by cookie."""
    if (
        request.method in UNSAFE_METHODS
        and AUTH_COOKIE_NAME in request.cookies
        and "authorization" not in request.headers
    ):
        origin = request.headers.get("origin")
        if origin and not _origin_allowed(request, origin):
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content={"detail": "Cross-site request blocked."},
            )
    return await call_next(request)


app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization"],
)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
    path = request.url.path
    if not (path.startswith("/docs") or path.startswith("/redoc")):
        content_type = response.headers.get("content-type", "")
        if content_type.startswith("text/html"):
            # The SPA shell references hashed assets. Never let WebView2 or a
            # browser keep an old shell after the server is upgraded.
            response.headers["Cache-Control"] = "no-store"
            response.headers["Pragma"] = "no-cache"
            response.headers["Expires"] = "0"
            response.headers.setdefault(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self'; "
                "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
                "font-src 'self' data:; connect-src 'self'; "
                "frame-ancestors 'none'; base-uri 'self'; form-action 'self'",
            )
        else:
            response.headers.setdefault(
                "Content-Security-Policy",
                "default-src 'none'; frame-ancestors 'none'",
            )
    if path in AUTH_PATHS:
        response.headers["Cache-Control"] = "no-store"
        response.headers["Pragma"] = "no-cache"
    return response


app.include_router(students_router)
app.include_router(sync_router)
app.include_router(system_router)

if FRONTEND_DIST is not None and (FRONTEND_DIST / "assets").is_dir():
    app.mount(
        "/assets",
        StaticFiles(directory=str(FRONTEND_DIST / "assets")),
        name="frontend-assets",
    )


@app.get("/")
def home():
    if FRONTEND_DIST is not None:
        return FileResponse(FRONTEND_DIST / "index.html")
    return {"message": "Welcome to attendance"}


@app.get("/health")
def health(db: Session = Depends(get_db)):
    """Readiness probe: also verify the database is reachable."""
    try:
        db.execute(select(1))
    except Exception:
        logger.exception("Health check database probe failed")
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"status": "degraded"},
        )
    return {"status": "ok"}


@app.post(
    "/register",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
)
def register(
    data: UserCreate,
    db: Session = Depends(get_db),
):
    if not ALLOW_REGISTRATION:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Self-registration is disabled. Please contact the system administrator.",
        )

    with _registration_lock:
        existing_user = db.scalar(
            select(User).where(User.email == data.email)
        )
        if existing_user:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Email already registered",
            )

        # The very first account bootstraps the system as an administrator.
        # Every later self-registered account is staff.
        user_count = db.scalar(select(func.count()).select_from(User)) or 0
        role = "admin" if user_count == 0 else "staff"

        user = User(
            email=data.email,
            hashed_password=hash_password(data.password),
            role=role,
            is_active=True,
            token_version=0,
        )
        db.add(user)
        record_change(db, "user", user, "create", is_new=True)
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Email already registered",
            )
        except SQLAlchemyError:
            db.rollback()
            logger.exception("Failed to create user account")
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Unable to create the account. Please try again.",
            )
        db.refresh(user)

    return user


@app.post("/login", response_model=TokenResponse)
def login(
    data: LoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    ip = _client_ip(request)

    if _too_many_failures(ip):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed login attempts. Please try again in a minute.",
            headers={"Retry-After": str(LOGIN_RATE_WINDOW_SECONDS)},
        )

    user = db.scalar(
        select(User).where(User.email == data.email)
    )

    if user is None:
        verify_dummy_password(data.password)
        _record_failure(ip)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid Email or Password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not verify_password(data.password, user.hashed_password):
        _record_failure(ip)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid Email or Password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if getattr(user, "is_active", True) is False:
        _record_failure(ip)
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This account is inactive. Please contact the system administrator.",
        )

    _clear_failures(ip)
    token = create_access_token(
        user.id,
        int(getattr(user, "token_version", 0) or 0),
    )

    response.set_cookie(
        key=AUTH_COOKIE_NAME,
        value=token,
        max_age=ACCESS_TOKEN_EXPIRE_SECONDS,
        httponly=True,
        secure=COOKIE_SECURE,
        samesite="lax",
        path="/",
    )

    return {
        "access_token": token,
        "token_type": "bearer"
    }


@app.post("/logout")
def logout(
    request: Request,
    response: Response,
    token: str | None = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
):
    raw_token = token or request.cookies.get(AUTH_COOKIE_NAME)
    if raw_token:
        revoke_token(db, raw_token)

    response.delete_cookie(
        key=AUTH_COOKIE_NAME,
        path="/",
        httponly=True,
        samesite="lax",
        secure=COOKIE_SECURE,
    )
    return {"status": "ok"}


@app.get("/me", response_model=UserResponse)
def me(current_user: User = Depends(get_current_user)):
    return current_user


_RESERVED_SPA_PATHS = {
    "api",
    "health",
    "login",
    "logout",
    "me",
    "register",
    "docs",
    "redoc",
    "openapi.json",
}


@app.get("/{full_path:path}", include_in_schema=False)
def spa_fallback(full_path: str):
    """Serve the built React app for client-side routes, never API paths."""
    if full_path in _RESERVED_SPA_PATHS or full_path.startswith("api/"):
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND, content={"detail": "Not Found"}
        )
    if FRONTEND_DIST is not None:
        dist_root = FRONTEND_DIST.resolve()
        candidate = (FRONTEND_DIST / full_path).resolve()
        if candidate.is_file() and (
            candidate == dist_root or dist_root in candidate.parents
        ):
            return FileResponse(candidate)
        return FileResponse(FRONTEND_DIST / "index.html")
    return JSONResponse(
        status_code=status.HTTP_404_NOT_FOUND, content={"detail": "Not Found"}
    )
