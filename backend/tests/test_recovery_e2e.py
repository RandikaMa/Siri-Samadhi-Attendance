"""Process-crash recovery and database-failure readiness tests."""

import subprocess
import time
import unittest
import urllib.error
import urllib.request
from datetime import date

try:
    from tests.e2e_utils import (
        BACKEND_DIR,
        PYTHON,
        ApiClient,
        Server,
        TempEnv,
        clean_env,
        create_user,
        free_port,
        init_db,
    )
except ImportError:  # unittest discover -s tests
    from e2e_utils import (
        BACKEND_DIR,
        PYTHON,
        ApiClient,
        Server,
        TempEnv,
        clean_env,
        create_user,
        free_port,
        init_db,
    )

YEAR = date.today().year
ADMISSION_DATE = f"{YEAR}-01-10"


class RecoveryE2ETests(unittest.TestCase):
    def test_hard_crash_kill_and_restart_preserves_data(self):
        temp = TempEnv()
        root = temp.root
        port = free_port()
        db_path = root / "crash.db"
        env = clean_env(
            APP_ROLE="office",
            DATABASE_URL=f"sqlite:///{db_path}",
            BACKUP_ENABLED="false",
            SYNC_ENABLED="false",
        )
        init_db(env)
        create_user(env, "admin@example.com")
        server = Server("crash", port, env, root / "logs")
        try:
            server.start()
            admin = ApiClient(server.base_url)
            admin.login("admin@example.com")
            created = admin.create_student(
                "Crash Survivor", "2012-05-05", ADMISSION_DATE, address="Kandy"
            )

            # Simulate a power loss / hard crash: SIGKILL gives SQLite no chance
            # to checkpoint or close connections. Committed WAL data must be
            # recovered on the next start.
            self.assertIsNotNone(server.proc)
            server.proc.kill()
            server.proc.wait(timeout=10)
            server.proc = None
            deadline = time.time() + 5
            while time.time() < deadline:
                try:
                    urllib.request.urlopen(
                        f"{server.base_url}/health", timeout=0.5
                    ).close()
                    time.sleep(0.1)
                except Exception:
                    break

            server.start()
            admin = ApiClient(server.base_url)
            admin.login("admin@example.com")
            found = admin.find_student("Crash Survivor")
            self.assertIsNotNone(found)
            self.assertEqual(found["id"], created["id"])
            self.assertEqual(found["admission_number"], created["admission_number"])
            status = admin.status()
            self.assertEqual(status["mode"], "standalone")
        finally:
            server.stop()
            temp.cleanup()

    def test_unreachable_database_reports_unhealthy(self):
        temp = TempEnv()
        root = temp.root
        port = free_port()
        dead_port = free_port()
        env = clean_env(
            APP_ROLE="office",
            DATABASE_URL=(
                f"mysql+pymysql://user:pass@127.0.0.1:{dead_port}/missing"
                "?connect_timeout=1"
            ),
            BACKUP_ENABLED="false",
            SYNC_ENABLED="false",
        )
        log_path = root / "logs" / "degraded.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("ab") as log_file:
            proc = subprocess.Popen(
                [
                    PYTHON,
                    "-m",
                    "uvicorn",
                    "main:app",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(port),
                    "--log-level",
                    "info",
                ],
                cwd=BACKEND_DIR,
                env=env,
                stdout=log_file,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        try:
            result: tuple[int, str] | None = None
            deadline = time.time() + 30
            while time.time() < deadline:
                if proc.poll() is not None:
                    raise AssertionError(
                        "Server exited early:\n"
                        + log_path.read_text(errors="replace")[-3000:]
                    )
                try:
                    with urllib.request.urlopen(
                        f"http://127.0.0.1:{port}/health", timeout=3
                    ) as response:
                        result = (response.status, response.read().decode())
                        break
                except urllib.error.HTTPError as exc:
                    result = (exc.code, exc.read().decode())
                    break
                except Exception:
                    time.sleep(0.2)
            self.assertIsNotNone(result, "server never answered /health")
            self.assertEqual(result[0], 503, result)
            self.assertIn("degraded", result[1])
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
            temp.cleanup()


if __name__ == "__main__":
    unittest.main()
