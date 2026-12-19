"""Helpers for real-process end-to-end tests (uvicorn + SQLite + HTTP)."""

from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
PYTHON = sys.executable
TEST_SECRET = "e2e-secret-that-is-at-least-32-characters-long"

_STRIP_PREFIXES = ("SYNC_", "BACKUP_")
_STRIP_KEYS = {
    "APP_ROLE",
    "ADMISSION_LEASE_SIZE",
    "FRONTEND_DIST",
    "DATABASE_URL",
    "JWT_SECRET",
    "JWT_ALGORITHM",
    "ACCESS_TOKEN_EXPIRE_MINUTES",
    "COOKIE_SECURE",
    "ALLOW_REGISTRATION",
}


def clean_env(**overrides: str) -> dict[str, str]:
    env = {}
    for key, value in os.environ.items():
        if key in _STRIP_KEYS or key.startswith(_STRIP_PREFIXES):
            continue
        env[key] = value
    env["PYTHONUNBUFFERED"] = "1"
    env["JWT_SECRET"] = TEST_SECRET
    env["BACKUP_ENABLED"] = "false"
    env.update({key: str(value) for key, value in overrides.items()})
    return env


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def sleep_brief(seconds: float = 0.05) -> None:
    time.sleep(seconds)


def run_manage(env: dict[str, str], *args: str, input_text: str | None = None) -> str:
    result = subprocess.run(
        [PYTHON, str(BACKEND_DIR / "manage.py"), *args],
        cwd=BACKEND_DIR,
        env=env,
        input=input_text,
        capture_output=True,
        text=True,
        timeout=90,
    )
    if result.returncode != 0:
        raise AssertionError(
            f"manage.py {' '.join(args)} failed ({result.returncode}):\n"
            f"STDOUT: {result.stdout}\nSTDERR: {result.stderr}"
        )
    return result.stdout


def create_site(env: dict[str, str], site_id: str, name: str) -> str:
    output = run_manage(env, "create-site", "--site-id", site_id, "--name", name)
    match = re.search(r"SYNC_SITE_TOKEN=([^\s]+)", output)
    if not match:
        raise AssertionError(f"Site token not found in output: {output}")
    return match.group(1)


def init_db(env: dict[str, str]) -> None:
    run_manage(env, "init-db")


def create_user(
    env: dict[str, str], email: str, password: str = "password123", role: str = "admin"
) -> None:
    run_manage(
        env,
        "create-user",
        "--email",
        email,
        "--password",
        password,
        "--role",
        role,
    )


class Server:
    def __init__(self, name: str, port: int, env: dict[str, str], log_dir: Path):
        self.name = name
        self.port = port
        self.env = env
        self.base_url = f"http://127.0.0.1:{port}"
        self.log_dir = Path(log_dir)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.log_path = self.log_dir / f"{name}.log"
        self.proc: subprocess.Popen | None = None

    def read_log(self) -> str:
        try:
            return self.log_path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""

    def start(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            return
        with self.log_path.open("ab") as log_file:
            self.proc = subprocess.Popen(
                [
                    PYTHON,
                    "-m",
                    "uvicorn",
                    "main:app",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(self.port),
                    "--log-level",
                    "info",
                ],
                cwd=BACKEND_DIR,
                env=self.env,
                stdout=log_file,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        self._wait_health()

    def _wait_health(self, timeout: float = 30.0) -> None:
        deadline = time.time() + timeout
        url = f"{self.base_url}/health"
        while time.time() < deadline:
            if self.proc is not None and self.proc.poll() is not None:
                raise RuntimeError(
                    f"{self.name} exited early ({self.proc.returncode}):\n"
                    f"{self.read_log()[-4000:]}"
                )
            try:
                with urllib.request.urlopen(url, timeout=1.0) as response:
                    if response.status == 200:
                        return
            except Exception:
                time.sleep(0.1)
        raise RuntimeError(
            f"{self.name} did not become healthy:\n{self.read_log()[-4000:]}"
        )

    def stop(self) -> None:
        proc = self.proc
        if proc is None:
            return
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5)
        self.proc = None

    def restart(self) -> None:
        self.stop()
        self.start()


class ApiClient:
    def __init__(self, base_url: str, token: str | None = None):
        self.base_url = base_url.rstrip("/")
        self.token = token

    def request(
        self,
        method: str,
        path: str,
        *,
        json_body: dict | list | None = None,
        data: bytes | None = None,
        headers: dict[str, str] | None = None,
        raw: bool = False,
        timeout: float = 30.0,
    ) -> tuple[int, object, dict]:
        request_headers = {"Accept": "application/json"}
        if self.token:
            request_headers["Authorization"] = f"Bearer {self.token}"
        if headers:
            request_headers.update(headers)
        body = data
        if json_body is not None:
            body = json.dumps(json_body).encode("utf-8")
            request_headers["Content-Type"] = "application/json"
        request = urllib.request.Request(
            f"{self.base_url}{path}",
            data=body,
            headers=request_headers,
            method=method,
        )
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                status_code = response.status
                payload = response.read()
                response_headers = dict(response.headers.items())
        except urllib.error.HTTPError as exc:
            status_code = exc.code
            payload = exc.read()
            response_headers = dict(exc.headers.items())
        if raw:
            return status_code, payload, response_headers
        if payload:
            try:
                parsed = json.loads(payload.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                parsed = payload.decode("utf-8", errors="replace")
        else:
            parsed = None
        return status_code, parsed, response_headers

    def expect(
        self,
        expected: int | tuple[int, ...],
        method: str,
        path: str,
        *,
        json_body: dict | list | None = None,
        data: bytes | None = None,
        headers: dict[str, str] | None = None,
        raw: bool = False,
        timeout: float = 30.0,
    ):
        status_code, body, response_headers = self.request(
            method,
            path,
            json_body=json_body,
            data=data,
            headers=headers,
            raw=raw,
            timeout=timeout,
        )
        allowed = (expected,) if isinstance(expected, int) else expected
        if status_code not in allowed:
            raise AssertionError(
                f"{method} {path} returned {status_code}, expected {allowed}: {body!r}"
            )
        return body, response_headers

    def login(self, email: str, password: str = "password123") -> str:
        body = self.expect(
            200, "POST", "/login", json_body={"email": email, "password": password}
        )[0]
        self.token = body["access_token"]
        return self.token

    def status(self) -> dict:
        return self.expect(200, "GET", "/api/system/status")[0]

    def create_student(
        self,
        full_name: str,
        date_of_birth: str,
        admission_date: str,
        **extra,
    ) -> dict:
        payload = {
            "full_name": full_name,
            "date_of_birth": date_of_birth,
            "admission_date": admission_date,
            **extra,
        }
        return self.expect(201, "POST", "/api/students", json_body=payload)[0]

    def update_student(self, student: dict, **changes) -> dict:
        fields = (
            "full_name",
            "admission_date",
            "date_of_birth",
            "address",
            "telephone_number",
            "email",
            "gender",
            "guardian_name",
            "guardian_contact",
            "additional_information",
        )
        payload = {field: student.get(field) for field in fields}
        payload.update(changes)
        payload["confirm_duplicate"] = True
        return self.expect(
            200,
            "PUT",
            f"/api/students/{student['id']}",
            json_body=payload,
        )[0]

    def delete_student(self, student: dict):
        return self.expect((200, 204), "DELETE", f"/api/students/{student['id']}")[0]

    def list_students(self, search: str | None = None, page_size: int = 100) -> dict:
        query = f"?page_size={page_size}&sort_order=asc"
        if search:
            from urllib.parse import quote

            query += f"&search={quote(search)}"
        return self.expect(200, "GET", f"/api/students{query}")[0]

    def find_student(self, search: str) -> dict | None:
        items = self.list_students(search=search)["items"]
        exact = [item for item in items if item["full_name"] == search]
        return exact[0] if exact else None

    def wait_for_student(self, search: str, present: bool = True, timeout: float = 10.0) -> dict | None:
        deadline = time.time() + timeout
        while time.time() < deadline:
            found = self.find_student(search)
            if (found is not None) == present:
                return found
            time.sleep(0.1)
        raise AssertionError(
            f"Student {search!r} present={present} not observed within {timeout}s"
        )


def wait_sync_settled(api: ApiClient, timeout: float = 25.0) -> dict:
    """Wait until the startup background sync cycle has finished."""

    body = api.expect(200, "GET", "/api/system/status")[0]
    sync = body["sync"]
    deadline = time.time() + timeout
    while time.time() < deadline:
        if (
            sync["last_attempt_at"] is not None
            and sync["last_result"] != "never"
            and sync["state"] not in ("starting", "syncing")
        ):
            attempt = sync["last_attempt_at"]
            time.sleep(0.25)
            again = api.expect(200, "GET", "/api/system/status")[0]["sync"]
            if (
                again["state"] not in ("starting", "syncing")
                and again["last_attempt_at"] == attempt
                and again["last_result"] in ("success", "offline", "failed")
            ):
                return again
            sync = again
        else:
            time.sleep(0.1)
            sync = api.expect(200, "GET", "/api/system/status")[0]["sync"]
    raise AssertionError(f"Sync did not settle within {timeout}s: {sync}")


def trigger_sync_and_wait(api: ApiClient, timeout: float = 25.0) -> dict:
    before = api.expect(200, "GET", "/api/system/status")[0]["sync"]
    if not before["enabled"]:
        raise AssertionError("Synchronization is not enabled on this server")
    before_attempt = before["last_attempt_at"]
    api.expect(200, "POST", "/api/system/sync/run")
    deadline = time.time() + timeout
    last = before
    while time.time() < deadline:
        last = api.expect(200, "GET", "/api/system/status")[0]["sync"]
        if (
            last["state"] != "syncing"
            and last["last_attempt_at"] is not None
            and last["last_attempt_at"] != before_attempt
            and last["last_result"] in ("success", "offline", "failed")
        ):
            return last
        time.sleep(0.1)
    raise AssertionError(
        f"Sync cycle did not complete within {timeout}s: {last}"
    )


def wait_until(predicate, timeout: float = 15.0, interval: float = 0.1, message: str = "condition"):
    deadline = time.time() + timeout
    last_exc = None
    while time.time() < deadline:
        try:
            result = predicate()
            if result:
                return result
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
        time.sleep(interval)
    raise AssertionError(f"Timed out waiting for {message} (last error: {last_exc!r})")


class TempEnv:
    def __init__(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="siri-e2e-")
        self.root = Path(self._tmp.name)

    def cleanup(self) -> None:
        self._tmp.cleanup()
