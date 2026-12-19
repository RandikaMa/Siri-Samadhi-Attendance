"""Minimal stdlib HTTP client for the office -> central sync protocol.

Uses only the Python standard library (no extra runtime dependency) and never
includes the site token in error messages or logs.
"""

from __future__ import annotations

import json
import os
import ssl
import urllib.error
import urllib.request
from typing import Any

from sync_config import SyncSettings, validate_central_url

USER_AGENT = "SiriSamadhi-Sync/1.0"


class SyncTransportError(RuntimeError):
    """Network failure, timeout, TLS problem, or unreachable server."""


class SyncConfigError(RuntimeError):
    """Local sync configuration is missing or unsafe."""


class SyncHttpError(RuntimeError):
    def __init__(self, status_code: int, body: Any, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.body = body


class SyncProtocolError(RuntimeError):
    """The server returned a response that does not follow the protocol."""


class CentralClient:
    def __init__(self, settings: SyncSettings, *, timeout: float | None = None):
        self.settings = settings
        url_error = validate_central_url(
            settings.central_url, settings.allow_insecure_http
        )
        if url_error:
            raise SyncConfigError(url_error)
        self.base_url = settings.central_url.rstrip("/")
        self.timeout = timeout if timeout is not None else settings.timeout_seconds
        self._ssl_context = self._build_ssl_context()

    def _build_ssl_context(self) -> ssl.SSLContext | None:
        if self.base_url.lower().startswith("https://"):
            if not self.settings.tls_verify:
                return ssl._create_unverified_context()  # noqa: SLF001
            cafile = os.getenv("SYNC_CA_FILE") or None
            return ssl.create_default_context(cafile=cafile)
        return None

    def _request(
        self, method: str, path: str, payload: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        data = None
        headers = {
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
            "X-Site-Id": self.settings.site_id,
            "Authorization": f"Bearer {self.settings.site_token}",
        }
        if payload is not None:
            data = json.dumps(payload, separators=(",", ":")).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(
            f"{self.base_url}{path}", data=data, headers=headers, method=method
        )
        try:
            with urllib.request.urlopen(
                request, timeout=self.timeout, context=self._ssl_context
            ) as response:
                raw = response.read()
        except urllib.error.HTTPError as exc:
            body: Any = None
            try:
                raw_error = exc.read(65536)
                body = json.loads(raw_error.decode("utf-8")) if raw_error else None
            except Exception:
                body = None
            detail = None
            if isinstance(body, dict):
                detail = body.get("detail")
            if not isinstance(detail, str) or not detail:
                detail = f"Server returned HTTP {exc.code}"
            # Keep only the safe detail string, never headers/tokens.
            raise SyncHttpError(exc.code, body, detail[:300]) from None
        except (urllib.error.URLError, TimeoutError, OSError, ssl.SSLError) as exc:
            raise SyncTransportError("Central server is unreachable") from exc

        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise SyncProtocolError("Central server returned an invalid response") from exc

    def ping(self) -> dict[str, Any]:
        return self._request("GET", "/api/sync/ping")

    def push(self, batch_id: str, ops: list[dict[str, Any]]) -> dict[str, Any]:
        response = self._request(
            "POST", "/api/sync/push", {"batch_id": batch_id, "ops": ops}
        )
        if not isinstance(response, dict) or not isinstance(
            response.get("results"), list
        ):
            raise SyncProtocolError("Push response is malformed")
        return response

    def pull(self, cursor: int, limit: int = 200) -> dict[str, Any]:
        response = self._request(
            "POST", "/api/sync/pull", {"cursor": cursor, "limit": limit}
        )
        if not isinstance(response, dict) or not isinstance(
            response.get("changes"), list
        ):
            raise SyncProtocolError("Pull response is malformed")
        return response

    def request_admission_block(
        self, year: int, block_size: int, min_suffix: int
    ) -> dict[str, Any]:
        response = self._request(
            "POST",
            "/api/sync/admission-blocks",
            {"year": year, "block_size": block_size, "min_suffix": min_suffix},
        )
        if not isinstance(response, dict):
            raise SyncProtocolError("Admission block response is malformed")
        for key in ("block_start", "block_end"):
            if not isinstance(response.get(key), int):
                raise SyncProtocolError("Admission block response is malformed")
        return response


def request_admission_block(
    settings: SyncSettings, *, year: int, block_size: int, min_suffix: int
) -> dict[str, Any]:
    client = CentralClient(settings, timeout=min(settings.timeout_seconds, 5.0))
    return client.request_admission_block(year, block_size, min_suffix)
