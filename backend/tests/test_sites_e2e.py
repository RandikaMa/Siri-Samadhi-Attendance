"""Central-server site provisioning API tests against a real server process."""

import unittest

try:
    from tests.e2e_utils import (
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
        ApiClient,
        Server,
        TempEnv,
        clean_env,
        create_user,
        free_port,
        init_db,
    )


class SitesProvisioningE2ETests(unittest.TestCase):
    def test_central_site_management_and_token_lifecycle(self):
        temp = TempEnv()
        root = temp.root
        central_port = free_port()
        central_url = f"http://127.0.0.1:{central_port}"
        central_env = clean_env(
            APP_ROLE="central",
            DATABASE_URL=f"sqlite:///{root / 'central.db'}",
            BACKUP_ENABLED="false",
        )
        init_db(central_env)
        create_user(central_env, "admin@example.com")
        create_user(central_env, "staff@example.com", role="staff")
        office_port = free_port()
        office_env = clean_env(
            APP_ROLE="office",
            DATABASE_URL=f"sqlite:///{root / 'office.db'}",
            BACKUP_ENABLED="false",
            SYNC_ENABLED="false",
        )
        init_db(office_env)
        create_user(office_env, "office-admin@example.com")
        central = Server("central", central_port, central_env, root / "logs")
        office = Server("office", office_port, office_env, root / "logs")
        try:
            central.start()
            office.start()
            admin = ApiClient(central_url)
            admin.login("admin@example.com")
            staff = ApiClient(central_url)
            staff.login("staff@example.com")
            office_admin = ApiClient(f"http://127.0.0.1:{office_port}")
            office_admin.login("office-admin@example.com")

            # Only central administrators can manage office sites.
            self.assertEqual(
                staff.expect(403, "GET", "/api/system/sites")[0]["detail"],
                "Only an administrator can perform this action.",
            )
            self.assertEqual(
                office_admin.expect(404, "GET", "/api/system/sites")[0]["detail"],
                "This feature is only available on the central server.",
            )
            self.assertEqual(admin.expect(200, "GET", "/api/system/sites")[0], {"items": []})

            # Create a site; the raw token is returned exactly once.
            created = admin.expect(
                201,
                "POST",
                "/api/system/sites",
                json_body={"site_id": "Kandy-1", "name": "Kandy Office"},
            )[0]
            self.assertEqual(created["site_id"], "kandy-1")
            self.assertTrue(created["is_active"])
            token = created["token"]
            self.assertTrue(token)
            # Listing never exposes the token or its hash.
            listing = admin.expect(200, "GET", "/api/system/sites")[0]["items"]
            self.assertEqual(len(listing), 1)
            self.assertNotIn("token", listing[0])
            self.assertNotIn("token_hash", listing[0])

            # Invalid ids/duplicates are rejected cleanly.
            self.assertEqual(
                admin.expect(
                    400,
                    "POST",
                    "/api/system/sites",
                    json_body={"site_id": "Bad Id!", "name": "Bad"},
                )[0]["detail"],
                "Site id must be 2-63 characters: lowercase letters, digits, '-' or '_'.",
            )
            self.assertEqual(
                admin.expect(
                    400,
                    "POST",
                    "/api/system/sites",
                    json_body={"site_id": "kandy-1", "name": "Again"},
                )[0]["detail"],
                "A site with that id already exists.",
            )

            # The token authenticates the office sync API until disabled.
            anon = ApiClient(central_url)
            headers = {"X-Site-Id": "kandy-1", "Authorization": f"Bearer {token}"}
            self.assertEqual(anon.expect(200, "GET", "/api/sync/ping", headers=headers)[0]["site_id"], "kandy-1")
            disabled = admin.expect(200, "POST", "/api/system/sites/kandy-1/disable")[0]
            self.assertFalse(disabled["is_active"])
            self.assertEqual(anon.request("GET", "/api/sync/ping", headers=headers)[0], 401)
            enabled = admin.expect(200, "POST", "/api/system/sites/kandy-1/enable")[0]
            self.assertTrue(enabled["is_active"])
            self.assertEqual(anon.expect(200, "GET", "/api/sync/ping", headers=headers)[0]["site_id"], "kandy-1")
            self.assertEqual(
                admin.expect(404, "POST", "/api/system/sites/missing/disable")[0]["detail"],
                "Site not found.",
            )
        finally:
            office.stop()
            central.stop()
            temp.cleanup()


if __name__ == "__main__":
    unittest.main()
