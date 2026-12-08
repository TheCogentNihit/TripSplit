import json
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from contextlib import closing
from unittest.mock import patch

from web import app as server
from web.security import RATE_SCHEMA, limit_public_action, reserve_discovery, signing_key


class SecurityTests(unittest.TestCase):
    def test_response_policy_and_cookie_attributes(self):
        client = server.app.test_client()
        response = client.get("/home")
        policy = response.headers["Content-Security-Policy"]
        self.assertIn("script-src 'self'", policy)
        self.assertIn("form-action 'self';", policy)
        self.assertIn("frame-ancestors 'none'", policy)
        self.assertNotIn("unsafe-inline", policy)
        self.assertIn("geolocation=(self)", response.headers["Permissions-Policy"])
        self.assertIn("HttpOnly", response.headers["Set-Cookie"])
        self.assertIn("SameSite=Lax", response.headers["Set-Cookie"])
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        invite = client.get("/join/" + "a" * 24)
        self.assertEqual(invite.headers["Referrer-Policy"], "no-referrer")
        with patch.dict(server.app.config, {"SESSION_COOKIE_SECURE": True}):
            hosted = server.app.test_client().get("/home", base_url="https://localhost")
        self.assertIn("Secure", hosted.headers["Set-Cookie"])

    def test_write_requires_a_valid_form_token(self):
        client = server.app.test_client()
        client.get("/home")
        for form in ({}, {"csrf": "incorrect"}, {"csrf": "चेक"}):
            response = client.post("/create", data={**form, "demo": "1"})
            self.assertEqual(response.status_code, 403)

    def test_discovery_limits_are_shared_and_renew_next_hour(self):
        with closing(sqlite3.connect(":memory:")) as connection:
            connection.executescript(RATE_SCHEMA)
            with patch("web.security.time.time", return_value=3600):
                self.assertTrue(reserve_discovery(connection, "first", 1, 2))
                self.assertFalse(reserve_discovery(connection, "first", 1, 2))
                self.assertTrue(reserve_discovery(connection, "second", 1, 2))
                self.assertFalse(reserve_discovery(connection, "third", 1, 2))
            with patch("web.security.time.time", return_value=7200):
                self.assertTrue(reserve_discovery(connection, "first", 1, 2))

    def test_workers_start_with_one_complete_signing_key(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)
            with patch.dict("os.environ", {"TRIPSPLIT_SECRET_KEY": ""}):
                with ThreadPoolExecutor(max_workers=4) as workers:
                    keys = list(workers.map(signing_key, [path] * 4))
            self.assertEqual(len(set(keys)), 1)
            self.assertEqual(len(keys[0]), 32)
            self.assertEqual((path / "session.key").stat().st_mode & 0o777, 0o600)

    def test_demo_creation_limits_are_shared_across_guest_cookies(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(server, "state", Path(directory)):
                server.init_db()
                def lower_limit(connect, key, address, action, per_peer, total):
                    return limit_public_action(connect, key, address, action, 1, total)

                with patch.object(server, "limit_public_action", side_effect=lower_limit):
                    for expected in (302, 429):
                        client = server.app.test_client()
                        client.get("/home")
                        with client.session_transaction() as session:
                            csrf = session["csrf"]
                        result = client.post("/create", data={"csrf": csrf, "demo": "1"})
                        self.assertEqual(result.status_code, expected)
                    self.assertGreater(int(result.headers["Retry-After"]), 0)

    def test_csv_formula_tab_cr_neutralized_and_debug_disabled(self):
        self.assertFalse(server.app.config["DEBUG"])
        self.assertFalse(server.app.config["PROPAGATE_EXCEPTIONS"])
        self.assertEqual(server.app.config["PERMANENT_SESSION_LIFETIME"].days, 14)
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(server, "state", Path(directory)):
                server.init_db()
                client = server.app.test_client()
                client.get("/home")
                with client.session_transaction() as session:
                    csrf = session["csrf"]
                trip_path = client.post("/create", data={"csrf": csrf, "demo": "1"}).location.split("?")[0]
                tid = trip_path.rsplit("/", 1)[1]
                with closing(server.db()) as con, con:
                    trip = json.loads(con.execute("SELECT data FROM trips WHERE id=?", (tid,)).fetchone()[0])
                    trip["expenses"][0]["title"] = "\t=CMD()"
                    trip["expenses"][0]["notes"] = "\r+1+1"
                    con.execute("UPDATE trips SET data=? WHERE id=?", (json.dumps(trip), tid))
                csv_resp = client.get(trip_path + "/expenses.csv")
                self.assertEqual(csv_resp.status_code, 200)
                self.assertIn("'\t=CMD()", csv_resp.text)
                self.assertIn("'\r+1+1", csv_resp.text)
