"""Environment-driven configuration for the office/central sync topology.

All values are read on demand so tests and management scripts can adjust the
environment without re-importing modules.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from urllib.parse import urlparse


APP_VERSION = "1.1.0"


def env_bool(name: str, default: bool = False) -> bool:
    return os.getenv(name, "true" if default else "false").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


@dataclass(frozen=True)
class SyncSettings:
    role: str
    enabled: bool
    site_id: str
    site_token: str
    central_url: str
    interval_seconds: float
    batch_size: int
    timeout_seconds: float
    tls_verify: bool
    allow_insecure_http: bool
    lease_size: int

    @property
    def is_office(self) -> bool:
        return self.role == "office"

    @property
    def is_central(self) -> bool:
        return self.role == "central"

    @property
    def configured(self) -> bool:
        return bool(self.site_id and self.site_token and self.central_url)


def get_sync_settings() -> SyncSettings:
    def _float(name: str, default: float) -> float:
        try:
            value = float(os.getenv(name, str(default)))
            return value if value > 0 else default
        except ValueError:
            return default

    def _int(name: str, default: int) -> int:
        try:
            value = int(os.getenv(name, str(default)))
            return value if value > 0 else default
        except ValueError:
            return default

    return SyncSettings(
        role=os.getenv("APP_ROLE", "office").strip().lower(),
        enabled=env_bool("SYNC_ENABLED", False),
        site_id=os.getenv("SYNC_SITE_ID", "").strip(),
        site_token=os.getenv("SYNC_SITE_TOKEN", "").strip(),
        central_url=os.getenv("SYNC_CENTRAL_URL", "").strip().rstrip("/"),
        interval_seconds=_float("SYNC_INTERVAL_SECONDS", 15.0),
        batch_size=_int("SYNC_BATCH_SIZE", 50),
        timeout_seconds=_float("SYNC_TIMEOUT_SECONDS", 10.0),
        tls_verify=env_bool("SYNC_TLS_VERIFY", True),
        allow_insecure_http=env_bool("SYNC_ALLOW_INSECURE_HTTP", False),
        # Small enough that several sites stay within the existing 3-digit
        # admission-number suffix while still giving a long offline runway.
        lease_size=_int("ADMISSION_LEASE_SIZE", 100),
    )


def office_sync_configured() -> bool:
    settings = get_sync_settings()
    return settings.is_office and settings.enabled and settings.configured


def lease_mode_enabled() -> bool:
    """Whether admission numbers must be allocated from centrally leased blocks."""
    return office_sync_configured()


def validate_central_url(url: str, allow_insecure_http: bool) -> str | None:
    """Return a safe error message if the URL is unacceptable, else None."""
    if not url:
        return "Central server address is not configured."
    parsed = urlparse(url)
    if parsed.scheme == "https" and parsed.netloc:
        return None
    if parsed.scheme == "http" and parsed.netloc:
        host = (parsed.hostname or "").lower()
        if host in {"localhost", "127.0.0.1", "::1"} or allow_insecure_http:
            return None
        return (
            "The central server address must use HTTPS. "
            "Contact your administrator to configure a secure address."
        )
    return "Central server address is not valid."
