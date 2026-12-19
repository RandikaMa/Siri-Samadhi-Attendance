"""Real-process end-to-end tests for LAN/local/offline/online synchronization.

Each test starts actual uvicorn processes backed by temporary SQLite files and
talks to them over HTTP, exactly like the desktop client and sync engine do.
"""

import csv
import io
import json
import os
import sqlite3
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

try:
    from tests.e2e_utils import (
        ApiClient,
        Server,
        TempEnv,
        clean_env,
        create_site,
        create_user,
        free_port,
        init_db,
        run_manage,
        trigger_sync_and_wait,
        wait_sync_settled,
        wait_until,
    )
except ImportError:  # unittest discover -s tests imports modules top-level
    from e2e_utils import (
        ApiClient,
        Server,
        TempEnv,
        clean_env,
        create_site,
        create_user,
        free_port,
        init_db,
        run_manage,
        trigger_sync_and_wait,
        wait_sync_settled,
        wait_until,
    )

YEAR = date.today().year
ADMISSION_DATE = f"{YEAR}-01-10"


def sqlite_url(path: Path) -> str:
    return f"sqlite:///{path}"


class TwoOfficeCluster:
    def __init__(
        self,
        *,
        office_interval: str = "3600",
        lease_size: int | None = None,
    ):
        self.temp = TempEnv()
        root = self.temp.root
        self.root = root
        self.central_port = free_port()
        self.central_url = f"http://127.0.0.1:{self.central_port}"
        self.central_db = root / "central.db"
        self.central_env = clean_env(
            APP_ROLE="central",
            DATABASE_URL=sqlite_url(self.central_db),
            BACKUP_DIR=str(root / "central-backups"),
        )
        init_db(self.central_env)
        create_user(self.central_env, "central-admin@example.com")

        specs = [
            ("kandy", "Kandy Office", "kandy-admin@example.com"),
            ("colombo", "Colombo Office", "colombo-admin@example.com"),
        ]
        tokens = {
            site_id: create_site(self.central_env, site_id, label)
            for site_id, label, _ in specs
        }
        self.offices: dict[str, dict] = {}
        for site_id, _label, admin_email in specs:
            port = free_port()
            db_path = root / f"{site_id}.db"
            env = clean_env(
                APP_ROLE="office",
                DATABASE_URL=sqlite_url(db_path),
                BACKUP_DIR=str(root / f"{site_id}-backups"),
                SYNC_ENABLED="true",
                SYNC_SITE_ID=site_id,
                SYNC_SITE_TOKEN=tokens[site_id],
                SYNC_CENTRAL_URL=self.central_url,
                SYNC_INTERVAL_SECONDS=office_interval,
                SYNC_TIMEOUT_SECONDS="2",
                SYNC_ALLOW_INSECURE_HTTP="true",
                ADMISSION_LEASE_SIZE=str(lease_size or 100),
            )
            init_db(env)
            create_user(env, admin_email)
            if site_id == "kandy":
                create_user(env, "kandy-staff@example.com", role="staff")
            self.offices[site_id] = {
                "site_id": site_id,
                "port": port,
                "db_path": db_path,
                "env": env,
                "token": tokens[site_id],
                "admin_email": admin_email,
            }
        self.central = Server("central", self.central_port, self.central_env, root / "logs")
        self.central_api = ApiClient(self.central_url)

    def start(self) -> None:
        self.central.start()
        self.central_api = ApiClient(self.central_url)
        self.central_api.login("central-admin@example.com")
        for info in self.offices.values():
            server = Server(info["site_id"], info["port"], info["env"], self.root / "logs")
            info["server"] = server
            server.start()
            api = ApiClient(f"http://127.0.0.1:{info['port']}")
            api.login(info["admin_email"])
            info["api"] = api
            wait_sync_settled(api)

    def api(self, site_id: str) -> ApiClient:
        return self.offices[site_id]["api"]

    def restart_central(self) -> None:
        self.central.restart()
        self.central_api = ApiClient(self.central_url)
        self.central_api.login("central-admin@example.com")

    def restart_office(self, site_id: str) -> None:
        info = self.offices[site_id]
        info["server"].restart()
        api = ApiClient(f"http://127.0.0.1:{info['port']}")
        api.login(info["admin_email"])
        wait_sync_settled(api)
        info["api"] = api

    def close(self) -> None:
        self.central.stop()
        for info in self.offices.values():
            server = info.get("server")
            if server is not None:
                server.stop()
        self.temp.cleanup()


def assert_admission_number(test: unittest.TestCase, student: dict) -> int:
    number = student["admission_number"]
    test.assertTrue(number.startswith(str(YEAR)), number)
    suffix = number[4:]
    test.assertTrue(suffix.isdigit(), number)
    return int(suffix)


class SyncFlowE2ETests(unittest.TestCase):
    def test_online_offline_merge_conflict_delete_restart_flow(self):
        cluster = TwoOfficeCluster()
        try:
            cluster.start()
            kandy = cluster.api("kandy")
            colombo = cluster.api("colombo")
            central = cluster.central_api

            self.assertEqual(kandy.status()["mode"], "office")
            self.assertEqual(kandy.status()["sync"]["state"], "synchronized")
            self.assertEqual(colombo.status()["sync"]["state"], "synchronized")
            # User sync: office admin can log in to the central hub and the
            # other office using the same credentials.
            self.assertTrue(ApiClient(cluster.central_url).login("kandy-admin@example.com"))
            self.assertTrue(ApiClient(f"http://127.0.0.1:{cluster.offices['colombo']['port']}").login("kandy-admin@example.com"))

            # Staff authorization boundaries.
            staff = ApiClient(f"http://127.0.0.1:{cluster.offices['kandy']['port']}")
            staff.login("kandy-staff@example.com")
            self.assertEqual(staff.status()["mode"], "office")
            self.assertEqual(staff.expect(403, "POST", "/api/system/sync/run")[0]["detail"], "Only an administrator can perform this action.")
            self.assertEqual(staff.expect(403, "GET", "/api/system/conflicts")[0]["detail"], "Only an administrator can perform this action.")
            self.assertEqual(staff.expect(403, "GET", "/api/system/backups")[0]["detail"], "Only an administrator can perform this action.")

            # Phase 1: fresh install online create propagates from Kandy to
            # Colombo and the central hub.
            nimal = kandy.create_student(
                "Shared Nimal",
                "2012-05-10",
                ADMISSION_DATE,
                telephone_number="0770000001",
                address="Kandy",
            )
            assert_admission_number(self, nimal)
            self.assertEqual(trigger_sync_and_wait(kandy)["last_result"], "success")
            self.assertEqual(trigger_sync_and_wait(colombo)["last_result"], "success")
            colombo_nimal = colombo.wait_for_student("Shared Nimal")
            self.assertEqual(colombo_nimal["admission_number"], nimal["admission_number"])
            central_nimal = central.wait_for_student("Shared Nimal")
            self.assertEqual(central_nimal["admission_number"], nimal["admission_number"])

            kamal = colombo.create_student(
                "Shared Kamal",
                "2011-08-12",
                ADMISSION_DATE,
                address="Colombo",
            )
            self.assertTrue(trigger_sync_and_wait(colombo)["last_result"] == "success")
            self.assertTrue(trigger_sync_and_wait(kandy)["last_result"] == "success")
            self.assertIsNotNone(kandy.wait_for_student("Shared Kamal"))
            self.assertIsNotNone(central.wait_for_student("Shared Kamal"))

            # Phase 2: internet drop. Both offices keep working offline and
            # issue admission numbers from their separate leased blocks.
            cluster.central.stop()
            offline_a = kandy.create_student(
                "Offline Kandy", "2012-01-01", ADMISSION_DATE
            )
            offline_b = colombo.create_student(
                "Offline Colombo", "2012-01-02", ADMISSION_DATE
            )
            suffix_a = assert_admission_number(self, offline_a)
            suffix_b = assert_admission_number(self, offline_b)
            self.assertNotEqual(offline_a["admission_number"], offline_b["admission_number"])
            self.assertNotEqual(suffix_a, suffix_b)
            kandy_offline_status = trigger_sync_and_wait(kandy)
            self.assertEqual(kandy_offline_status["last_result"], "offline")
            self.assertEqual(kandy_offline_status["state"], "offline")
            self.assertIn("stored safely", kandy_offline_status["last_error"])
            self.assertGreaterEqual(kandy_offline_status["pending_changes"], 1)
            colombo_offline_status = trigger_sync_and_wait(colombo)
            self.assertEqual(colombo_offline_status["last_result"], "offline")
            self.assertGreaterEqual(colombo_offline_status["pending_changes"], 1)

            # Reconnect: changes sync automatically through the worker when a
            # cycle runs, and data exists on both locations and the hub.
            cluster.restart_central()
            central = cluster.central_api
            self.assertEqual(trigger_sync_and_wait(kandy)["last_result"], "success")
            self.assertEqual(trigger_sync_and_wait(colombo)["last_result"], "success")
            self.assertEqual(trigger_sync_and_wait(kandy)["last_result"], "success")
            self.assertIsNotNone(central.wait_for_student("Offline Kandy"))
            self.assertIsNotNone(central.wait_for_student("Offline Colombo"))
            self.assertEqual(
                colombo.wait_for_student("Offline Kandy")["admission_number"],
                offline_a["admission_number"],
            )
            self.assertEqual(
                kandy.wait_for_student("Offline Colombo")["admission_number"],
                offline_b["admission_number"],
            )

            # Phase 3: simultaneous disjoint edits auto-merge field-by-field.
            kandy_nimal = kandy.find_student("Shared Nimal")
            colombo_nimal = colombo.find_student("Shared Nimal")
            kandy.update_student(kandy_nimal, telephone_number="0771111111")
            colombo.update_student(colombo_nimal, address="Colombo 7")
            self.assertEqual(trigger_sync_and_wait(kandy)["last_result"], "success")
            self.assertEqual(trigger_sync_and_wait(colombo)["last_result"], "success")
            self.assertEqual(trigger_sync_and_wait(kandy)["last_result"], "success")
            for api in (kandy, colombo, central):
                merged = api.find_student("Shared Nimal")
                self.assertIsNotNone(merged)
                self.assertEqual(merged["telephone_number"], "0771111111")
                self.assertEqual(merged["address"], "Colombo 7")
            self.assertEqual(kandy.status()["sync"]["open_conflicts"], 0)
            self.assertEqual(colombo.status()["sync"]["open_conflicts"], 0)

            # Phase 4: overlapping edits -> manual conflict resolution.
            # Kandy edits first; Colombo's pull detects the overlap and keeps
            # its local data while storing an explicit conflict.
            kandy.update_student(kandy.find_student("Shared Nimal"), telephone_number="0772222222")
            colombo.update_student(colombo.find_student("Shared Nimal"), telephone_number="0773333333")
            self.assertEqual(trigger_sync_and_wait(kandy)["last_result"], "success")
            self.assertEqual(trigger_sync_and_wait(colombo)["last_result"], "success")
            self.assertEqual(central.find_student("Shared Nimal")["telephone_number"], "0772222222")
            self.assertEqual(colombo.find_student("Shared Nimal")["telephone_number"], "0773333333")
            conflicts = colombo.expect(200, "GET", "/api/system/conflicts")[0]["items"]
            open_conflicts = [item for item in conflicts if item["status"] == "open"]
            self.assertEqual(len(open_conflicts), 1)
            conflict = open_conflicts[0]
            self.assertEqual(conflict["local_payload"]["telephone_number"], "0773333333")
            self.assertEqual(conflict["remote_payload"]["telephone_number"], "0772222222")
            self.assertNotIn("hashed_password", conflict["local_payload"])
            resolved = colombo.expect(
                200,
                "POST",
                f"/api/system/conflicts/{conflict['id']}/resolve",
                json_body={"resolution": "local"},
            )[0]
            self.assertEqual(resolved["status"], "resolved")
            self.assertEqual(resolved["resolution"], "local")
            trigger_sync_and_wait(colombo)
            trigger_sync_and_wait(kandy)
            for api in (kandy, colombo, central):
                self.assertEqual(
                    api.find_student("Shared Nimal")["telephone_number"],
                    "0773333333",
                )
            self.assertEqual(colombo.status()["sync"]["open_conflicts"], 0)

            # Resolve another overlap by keeping the remote value.
            kandy.update_student(kandy.find_student("Shared Nimal"), telephone_number="0774444444")
            colombo.update_student(colombo.find_student("Shared Nimal"), telephone_number="0775555555")
            trigger_sync_and_wait(kandy)
            trigger_sync_and_wait(colombo)
            conflicts = colombo.expect(200, "GET", "/api/system/conflicts")[0]["items"]
            open_conflicts = [item for item in conflicts if item["status"] == "open"]
            self.assertEqual(len(open_conflicts), 1)
            conflict = open_conflicts[0]
            colombo.expect(
                200,
                "POST",
                f"/api/system/conflicts/{conflict['id']}/resolve",
                json_body={"resolution": "remote"},
            )
            self.assertEqual(colombo.find_student("Shared Nimal")["telephone_number"], "0774444444")
            trigger_sync_and_wait(colombo)
            trigger_sync_and_wait(kandy)
            for api in (kandy, colombo, central):
                self.assertEqual(
                    api.find_student("Shared Nimal")["telephone_number"],
                    "0774444444",
                )
            self.assertEqual(colombo.status()["sync"]["open_conflicts"], 0)

            # Phase 5: delete versus concurrent update -> conflict; choosing
            # the local version explicitly revives the record everywhere.
            delete_target = kandy.create_student(
                "Delete Target", "2013-03-03", ADMISSION_DATE
            )
            trigger_sync_and_wait(kandy)
            trigger_sync_and_wait(colombo)
            colombo_target = colombo.wait_for_student("Delete Target")
            kandy.delete_student(kandy.find_student("Delete Target"))
            colombo.update_student(colombo_target, address="Updated While Delete")
            trigger_sync_and_wait(kandy)
            self.assertIsNone(kandy.find_student("Delete Target"))
            self.assertIsNone(central.find_student("Delete Target"))
            trigger_sync_and_wait(colombo)
            self.assertIsNotNone(colombo.find_student("Delete Target"))
            self.assertEqual(
                colombo.find_student("Delete Target")["address"],
                "Updated While Delete",
            )
            conflicts = colombo.expect(200, "GET", "/api/system/conflicts")[0]["items"]
            open_conflicts = [item for item in conflicts if item["status"] == "open"]
            self.assertEqual(len(open_conflicts), 1)
            self.assertEqual(open_conflicts[0]["remote_operation"], "delete")
            colombo.expect(
                200,
                "POST",
                f"/api/system/conflicts/{open_conflicts[0]['id']}/resolve",
                json_body={"resolution": "local"},
            )
            trigger_sync_and_wait(colombo)
            trigger_sync_and_wait(kandy)
            revived = kandy.wait_for_student("Delete Target")
            self.assertEqual(revived["address"], "Updated While Delete")
            self.assertEqual(central.find_student("Delete Target")["address"], "Updated While Delete")

            # Clean delete propagation (no concurrent edit).
            clean_delete = colombo.create_student(
                "Clean Delete", "2013-04-04", ADMISSION_DATE
            )
            trigger_sync_and_wait(colombo)
            trigger_sync_and_wait(kandy)
            self.assertIsNotNone(kandy.find_student("Clean Delete"))
            kandy.delete_student(kandy.find_student("Clean Delete"))
            trigger_sync_and_wait(kandy)
            trigger_sync_and_wait(colombo)
            self.assertIsNone(kandy.find_student("Clean Delete"))
            self.assertIsNone(colombo.find_student("Clean Delete"))
            self.assertIsNone(central.find_student("Clean Delete"))

            # Phase 6: local data survives an office server restart and sync
            # continues afterwards.
            cluster.restart_office("colombo")
            colombo = cluster.api("colombo")
            self.assertEqual(colombo.find_student("Shared Nimal")["telephone_number"], "0774444444")
            self.assertIsNotNone(colombo.find_student("Delete Target"))
            self.assertIsNotNone(colombo.find_student("Offline Colombo"))
            self.assertEqual(colombo.status()["sync"]["pending_changes"], 0)
            self.assertEqual(trigger_sync_and_wait(colombo)["last_result"], "success")

            # A duplicate student still gets the existing duplicate warning.
            duplicate = kandy.request(
                "POST",
                "/api/students",
                json_body={
                    "full_name": "Shared Nimal",
                    "date_of_birth": "2012-05-10",
                    "admission_date": ADMISSION_DATE,
                },
            )
            self.assertEqual(duplicate[0], 409)
            self.assertIn(
                "same name and date of birth", duplicate[1]["detail"]["message"]
            )
        finally:
            cluster.close()


class SyncSecurityAndIdempotencyE2ETests(unittest.TestCase):
    def _make_cluster(self):
        temp = TempEnv()
        root = temp.root
        central_port = free_port()
        central_url = f"http://127.0.0.1:{central_port}"
        central_db = root / "central.db"
        central_env = clean_env(
            APP_ROLE="central",
            DATABASE_URL=sqlite_url(central_db),
            BACKUP_DIR=str(root / "central-backups"),
        )
        init_db(central_env)
        create_user(central_env, "central-admin@example.com")
        token = create_site(central_env, "sitea", "Site A")
        office_port = free_port()
        office_db = root / "sitea.db"
        office_env = clean_env(
            APP_ROLE="office",
            DATABASE_URL=sqlite_url(office_db),
            BACKUP_DIR=str(root / "sitea-backups"),
            SYNC_ENABLED="true",
            SYNC_SITE_ID="sitea",
            SYNC_SITE_TOKEN=token,
            SYNC_CENTRAL_URL=central_url,
            SYNC_INTERVAL_SECONDS="3600",
            SYNC_TIMEOUT_SECONDS="2",
            SYNC_ALLOW_INSECURE_HTTP="true",
        )
        init_db(office_env)
        create_user(office_env, "office-admin@example.com")
        create_user(office_env, "office-staff@example.com", role="staff")
        central = Server("central", central_port, central_env, root / "logs")
        office = Server("sitea", office_port, office_env, root / "logs")
        central.start()
        office.start()
        central_api = ApiClient(central_url)
        central_api.login("central-admin@example.com")
        office_api = ApiClient(f"http://127.0.0.1:{office_port}")
        office_api.login("office-admin@example.com")
        wait_sync_settled(office_api)
        return (
            temp,
            central,
            office,
            central_url,
            office_port,
            office_db,
            office_env,
            central_env,
            token,
            central_api,
            office_api,
        )

    def test_auth_site_disable_duplicate_push_and_lost_response(self):
        (
            temp,
            central,
            office,
            central_url,
            office_port,
            office_db,
            office_env,
            central_env,
            token,
            central_api,
            office_api,
        ) = self._make_cluster()
        try:
            # Sync API rejects missing/invalid credentials on both sides.
            anon = ApiClient(central_url)
            status, _, _ = anon.request("GET", "/api/sync/ping")
            self.assertEqual(status, 401)
            status, _, _ = anon.request(
                "GET",
                "/api/sync/ping",
                headers={"X-Site-Id": "sitea", "Authorization": "Bearer wrong"},
            )
            self.assertEqual(status, 401)
            status, _, _ = anon.request(
                "POST",
                "/api/sync/push",
                json_body={"batch_id": "x", "ops": []},
                headers={"X-Site-Id": "sitea", "Authorization": "Bearer wrong"},
            )
            self.assertEqual(status, 401)
            good_headers = {"X-Site-Id": "sitea", "Authorization": f"Bearer {token}"}
            body, _ = anon.expect(200, "GET", "/api/sync/ping", headers=good_headers)
            self.assertEqual(body["site_id"], "sitea")
            # The central-only sync API is not exposed on an office server.
            office_client = ApiClient(f"http://127.0.0.1:{office_port}")
            status, _, _ = office_client.request(
                "GET", "/api/sync/ping", headers=good_headers
            )
            self.assertEqual(status, 404)

            # Disable / re-enable a site.
            run_manage(central_env, "disable-site", "--site-id", "sitea")
            disabled = trigger_sync_and_wait(office_api)
            self.assertEqual(disabled["last_result"], "failed")
            self.assertEqual(disabled["state"], "failed")
            self.assertIn("rejected by the central server", disabled["last_error"])
            run_manage(central_env, "enable-site", "--site-id", "sitea")
            self.assertEqual(trigger_sync_and_wait(office_api)["last_result"], "success")

            # Direct push with invalid payload is rejected safely.
            bad_push = anon.expect(
                200,
                "POST",
                "/api/sync/push",
                json_body={
                    "batch_id": "bad",
                    "ops": [
                        {
                            "op_id": "bad-op-1",
                            "entity_type": "student",
                            "entity_sync_id": "bad-sync-id",
                            "operation": "create",
                            "base_version": 0,
                            "payload": {"full_name": "Broken"},
                            "changed_fields": ["full_name"],
                        }
                    ],
                },
                headers=good_headers,
            )[0]
            self.assertEqual(bad_push["results"][0]["status"], "error")
            self.assertEqual(bad_push["results"][0]["code"], "invalid_operation")
            self.assertIsNone(central_api.find_student("Broken"))

            # Simulate a push that reached the central server but whose
            # response never reached the office (lost response).
            student = office_api.create_student(
                "Lost Response Student", "2012-06-06", ADMISSION_DATE
            )
            self.assertIsNotNone(student)
            connection = sqlite3.connect(str(office_db), timeout=10)
            try:
                row = connection.execute(
                    "SELECT id, op_id, entity_type, entity_sync_id, operation, "
                    "payload, changed_fields, base_version, status "
                    "FROM sync_changes WHERE entity_type = 'student' "
                    "ORDER BY id DESC LIMIT 1"
                ).fetchone()
            finally:
                connection.close()
            self.assertIsNotNone(row)
            self.assertEqual(row[8], "pending")
            op = {
                "op_id": row[1],
                "entity_type": row[2],
                "entity_sync_id": row[3],
                "operation": row[4],
                "base_version": row[7],
                "payload": json.loads(row[5]),
                "changed_fields": json.loads(row[6]),
            }
            first = anon.expect(
                200,
                "POST",
                "/api/sync/push",
                json_body={"batch_id": "lost-1", "ops": [op]},
                headers=good_headers,
            )[0]
            self.assertEqual(first["results"][0]["status"], "accepted")
            self.assertEqual(first["results"][0]["new_version"], 1)
            # Retrying the same op_id is idempotent and creates no new change.
            retry = anon.expect(
                200,
                "POST",
                "/api/sync/push",
                json_body={"batch_id": "lost-2", "ops": [op]},
                headers=good_headers,
            )[0]
            self.assertEqual(retry["results"][0], first["results"][0])
            pulled = anon.expect(
                200,
                "POST",
                "/api/sync/pull",
                json_body={"cursor": 0, "limit": 500},
                headers=good_headers,
            )[0]
            matching = [
                change
                for change in pulled["changes"]
                if change["entity_sync_id"] == row[3]
            ]
            self.assertEqual(len(matching), 1)
            central_matches = central_api.list_students(search="Lost Response Student")["items"]
            self.assertEqual(len(central_matches), 1)

            # Office still has its pending outbox row. Its next cycle pulls
            # the change it originally pushed; this must reconcile seamlessly
            # instead of opening a false conflict.
            reconciled = trigger_sync_and_wait(office_api)
            self.assertEqual(reconciled["last_result"], "success")
            self.assertEqual(reconciled["pending_changes"], 0)
            self.assertEqual(reconciled["open_conflicts"], 0)
            office_matches = office_api.list_students(search="Lost Response Student")["items"]
            self.assertEqual(len(office_matches), 1)
            self.assertEqual(
                office_matches[0]["admission_number"], student["admission_number"]
            )
            self.assertEqual(
                office_api.expect(200, "GET", "/api/system/conflicts")[0]["items"],
                [],
            )
            self.assertEqual(trigger_sync_and_wait(office_api)["pending_changes"], 0)
            # Site tokens must never leak into server logs.
            for server in (central, office):
                self.assertNotIn(token, server.read_log())
        finally:
            office.stop()
            central.stop()
            temp.cleanup()


class AutomaticReconnectAndLeaseE2ETests(unittest.TestCase):
    def test_automatic_retry_reconnect_and_offline_lease_exhaustion(self):
        temp = TempEnv()
        root = temp.root
        central_port = free_port()
        central_url = f"http://127.0.0.1:{central_port}"
        central_env = clean_env(
            APP_ROLE="central",
            DATABASE_URL=sqlite_url(root / "central.db"),
            BACKUP_DIR=str(root / "central-backups"),
        )
        init_db(central_env)
        create_user(central_env, "central-admin@example.com")
        token = create_site(central_env, "leaseoffice", "Lease Office")
        office_port = free_port()
        office_env = clean_env(
            APP_ROLE="office",
            DATABASE_URL=sqlite_url(root / "leaseoffice.db"),
            BACKUP_DIR=str(root / "lease-backups"),
            SYNC_ENABLED="true",
            SYNC_SITE_ID="leaseoffice",
            SYNC_SITE_TOKEN=token,
            SYNC_CENTRAL_URL=central_url,
            SYNC_INTERVAL_SECONDS="1",
            SYNC_TIMEOUT_SECONDS="1",
            SYNC_ALLOW_INSECURE_HTTP="true",
            ADMISSION_LEASE_SIZE="2",
        )
        init_db(office_env)
        create_user(office_env, "office-admin@example.com")
        central = Server("central", central_port, central_env, root / "logs")
        office = Server("leaseoffice", office_port, office_env, root / "logs")
        try:
            central.start()
            office.start()
            central_api = ApiClient(central_url)
            central_api.login("central-admin@example.com")
            office_api = ApiClient(f"http://127.0.0.1:{office_port}")
            office_api.login("office-admin@example.com")
            wait_sync_settled(office_api)

            # Internet drops; two offline admissions fit in the leased block.
            central.stop()
            first = office_api.create_student("Lease One", "2012-02-01", ADMISSION_DATE)
            second = office_api.create_student("Lease Two", "2012-02-02", ADMISSION_DATE)
            suffixes = {assert_admission_number(self, first), assert_admission_number(self, second)}
            self.assertEqual(len(suffixes), 2)
            self.assertTrue(max(suffixes) <= 2, suffixes)

            # The third offline admission is clearly refused and nothing saved.
            status_code, body, _ = office_api.request(
                "POST",
                "/api/students",
                json_body={
                    "full_name": "Lease Three",
                    "date_of_birth": "2012-02-03",
                    "admission_date": ADMISSION_DATE,
                },
            )
            self.assertEqual(status_code, 503)
            self.assertIn("connect to the internet", body["detail"])
            self.assertIn("No student record was saved", body["detail"])
            self.assertEqual(office_api.list_students()["total_students"], 2)
            wait_until(
                lambda: office_api.status()["sync"]["last_result"] == "offline",
                timeout=10,
                message="office to report offline sync state",
            )

            # Internet returns. The background worker reconnects and pushes
            # without any manual trigger.
            central.start()
            central_api = ApiClient(central_url)
            central_api.login("central-admin@example.com")
            wait_until(
                lambda: (
                    office_api.status()["sync"]["state"] == "synchronized"
                    and office_api.status()["sync"]["pending_changes"] == 0
                ),
                timeout=35,
                message="automatic reconnect synchronization",
            )
            self.assertIsNotNone(central_api.wait_for_student("Lease One"))
            self.assertIsNotNone(central_api.wait_for_student("Lease Two"))

            # A fresh online sync fetched the next block, so admissions work
            # again immediately.
            third = office_api.create_student("Lease Three", "2012-02-03", ADMISSION_DATE)
            suffix_three = assert_admission_number(self, third)
            self.assertNotIn(suffix_three, suffixes)
            wait_until(
                lambda: central_api.find_student("Lease Three") is not None,
                timeout=10,
                message="third student to sync automatically",
            )
            self.assertEqual(central_api.list_students()["total_students"], 3)
        finally:
            office.stop()
            central.stop()
            temp.cleanup()


class BackupRestoreAndLanE2ETests(unittest.TestCase):
    def test_backup_restore_integrity_and_permissions(self):
        temp = TempEnv()
        root = temp.root
        port = free_port()
        backup_dir = root / "backups"
        env = clean_env(
            APP_ROLE="office",
            DATABASE_URL=sqlite_url(root / "app.db"),
            BACKUP_ENABLED="true",
            BACKUP_DIR=str(backup_dir),
            BACKUP_INTERVAL_HOURS="24",
            BACKUP_RETENTION="14",
            SYNC_ENABLED="false",
        )
        init_db(env)
        create_user(env, "admin@example.com")
        create_user(env, "staff@example.com", role="staff")
        server = Server("standalone", port, env, root / "logs")
        try:
            server.start()
            admin = ApiClient(server.base_url)
            admin.login("admin@example.com")
            staff = ApiClient(server.base_url)
            staff.login("staff@example.com")

            # Automatic backup is created shortly after startup.
            wait_until(
                lambda: admin.expect(200, "GET", "/api/system/backups")[0]["items"],
                timeout=10,
                message="automatic backup",
            )
            auto_items = admin.expect(200, "GET", "/api/system/backups")[0]["items"]
            self.assertTrue(any("-auto." in item["name"] for item in auto_items))
            wait_until(
                lambda: admin.status()["backup"]["last_backup_at"] is not None,
                timeout=10,
                message="backup status timestamp",
            )

            backup_student = admin.create_student(
                "Backup Student", "2012-07-07", ADMISSION_DATE
            )
            manual = admin.expect(200, "POST", "/api/system/backups")[0]
            self.assertEqual(manual["type"], "sqlite")
            self.assertRegex(manual["name"], r"^app-\d{8}-\d{6}-manual\.db$")
            self.assertGreater(manual["size_bytes"], 0)
            downloaded, _ = admin.expect(
                200, "GET", f"/api/system/backups/{manual['name']}", raw=True
            )
            self.assertTrue(downloaded.startswith(b"SQLite format 3\x00"))

            intact = admin.create_student("Intact Student", "2012-07-08", ADMISSION_DATE)
            self.assertIsNotNone(intact)

            # Invalid / corrupted backup files are rejected and never replace
            # valid local data.
            self.assertEqual(
                admin.expect(400, "GET", "/api/system/backups/not-a-backup.txt")[0]["detail"],
                "Invalid backup file name.",
            )
            self.assertEqual(
                admin.expect(
                    400,
                    "POST",
                    "/api/system/backups/not-a-backup.txt/restore",
                )[0]["detail"],
                "Invalid backup file name.",
            )
            corrupt = backup_dir / "app-20200101-000000-corrupt.db"
            corrupt.write_bytes(b"this is not a sqlite database")
            rejected = admin.expect(
                400, "POST", f"/api/system/backups/{corrupt.name}/restore"
            )[0]
            self.assertIn("integrity verification", rejected["detail"])
            self.assertIsNotNone(admin.find_student("Intact Student"))

            admin.create_student("After Backup Student", "2012-07-09", ADMISSION_DATE)

            # CLI backup works while the server is running.
            cli_output = run_manage(env, "backup", "--label", "cli-test")
            self.assertIn("Backup created:", cli_output)
            listed = run_manage(env, "list-backups")
            self.assertIn("cli-test", listed)

            # Staff cannot manage backups but can view status.
            self.assertEqual(staff.status()["mode"], "standalone")
            self.assertEqual(
                staff.expect(403, "GET", "/api/system/backups")[0]["detail"],
                "Only an administrator can perform this action.",
            )
            self.assertEqual(
                staff.expect(403, "POST", "/api/system/backups")[0]["detail"],
                "Only an administrator can perform this action.",
            )

            # Restore the manual snapshot: later changes disappear, the
            # snapshot data is back, and a safety backup was created first.
            restored = admin.expect(
                200, "POST", f"/api/system/backups/{manual['name']}/restore"
            )[0]
            self.assertEqual(restored["name"], manual["name"])
            self.assertIsNotNone(admin.wait_for_student("Backup Student"))
            self.assertIsNone(admin.find_student("After Backup Student"))
            self.assertIsNone(admin.find_student("Intact Student"))
            items = admin.expect(200, "GET", "/api/system/backups")[0]["items"]
            self.assertTrue(any("pre-restore" in item["name"] for item in items))
            self.assertGreaterEqual(len(items), 3)
        finally:
            server.stop()
            temp.cleanup()

    def test_lan_concurrent_clients_import_and_restart(self):
        temp = TempEnv()
        root = temp.root
        port = free_port()
        env = clean_env(
            APP_ROLE="office",
            DATABASE_URL=sqlite_url(root / "lan.db"),
            BACKUP_ENABLED="false",
            SYNC_ENABLED="false",
        )
        init_db(env)
        create_user(env, "admin@example.com")
        server = Server("lan", port, env, root / "logs")
        try:
            server.start()
            admin = ApiClient(server.base_url)
            admin.login("admin@example.com")
            token = admin.token
            base_url = server.base_url

            def worker(index: int) -> list[dict]:
                client = ApiClient(base_url, token=token)
                created = []
                for item in range(5):
                    created.append(
                        client.create_student(
                            f"Concurrent {index}-{item}",
                            f"2012-{(index % 12) + 1:02d}-{(item % 27) + 1:02d}",
                            ADMISSION_DATE,
                            telephone_number=f"077{index:02d}{item:02d}0000",
                        )
                    )
                return created

            with ThreadPoolExecutor(max_workers=8) as pool:
                results = list(pool.map(worker, range(8)))
            created_students = [student for group in results for student in group]
            self.assertEqual(len(created_students), 40)
            admission_numbers = [student["admission_number"] for student in created_students]
            self.assertEqual(len(set(admission_numbers)), 40)
            for number in admission_numbers:
                self.assertTrue(number.startswith(str(YEAR)))
                self.assertTrue(number[4:].isdigit())

            listing = admin.expect(200, "GET", "/api/students?page_size=100")[0]
            self.assertEqual(listing["total"], 40)
            self.assertEqual(listing["total_students"], 40)
            self.assertEqual(len(listing["items"]), 40)
            summary = admin.expect(200, "GET", f"/api/students/summary?year={YEAR}")[0]
            self.assertEqual(summary["total_students"], 40)

            # Bulk CSV import through the real endpoint works on SQLite too.
            csv_buffer = io.StringIO()
            writer = csv.writer(csv_buffer)
            writer.writerow(
                [
                    "full_name",
                    "date_of_birth",
                    "admission_date",
                    "address",
                    "telephone_number",
                    "email",
                    "gender",
                    "guardian_name",
                    "guardian_contact",
                    "additional_information",
                ]
            )
            writer.writerow(["Import One", "2012-09-01", ADMISSION_DATE, "Kandy", "0771231111", "", "male", "", "", ""])
            writer.writerow(["Import Two", "2012-09-02", ADMISSION_DATE, "Galle", "0771232222", "", "female", "", "", ""])
            boundary = "----siri-e2e-boundary"
            csv_bytes = csv_buffer.getvalue().encode("utf-8")
            multipart = (
                f"--{boundary}\r\n"
                'Content-Disposition: form-data; name="allow_duplicates"\r\n\r\n'
                "false\r\n"
                f"--{boundary}\r\n"
                'Content-Disposition: form-data; name="file"; filename="students.csv"\r\n'
                "Content-Type: text/csv\r\n\r\n"
            ).encode("utf-8") + csv_bytes + f"\r\n--{boundary}--\r\n".encode("utf-8")
            imported = admin.expect(
                200,
                "POST",
                "/api/students/import",
                data=multipart,
                headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
            )[0]
            self.assertEqual(imported["imported"], 2)
            self.assertEqual(imported["failed"], 0)
            self.assertEqual(imported["total_rows"], 2)
            self.assertEqual(admin.list_students()["total_students"], 42)

            # Existing delete flow still works.
            victim = created_students[0]
            admin.delete_student(victim)
            self.assertEqual(admin.list_students()["total_students"], 41)

            # Restart the server process: persisted data and login still work.
            server.restart()
            admin_again = ApiClient(server.base_url)
            admin_again.login("admin@example.com")
            self.assertEqual(admin_again.list_students()["total_students"], 41)
            self.assertIsNotNone(admin_again.find_student("Import Two"))
        finally:
            server.stop()
            temp.cleanup()


if __name__ == "__main__":
    unittest.main()
