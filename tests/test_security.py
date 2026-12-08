"""Regression tests for TripSplit security headers, host guardrails, quotas, and log redaction."""

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.serving import WSGIRequestHandler

from web import app as server
from web.security import RATE_SCHEMA, PrivateRequestHandler, limit_public_action, reserve_discovery, signing_key, spreadsheet_cell


class SecurityTests(unittest.TestCase):
    def test_spreadsheet_export_treats_formula_like_text_as_literal(self):
        for value in ('=1+1', ' \n +1', '\tTravel', '\rTravel', '\nTravel', '\N{NO-BREAK SPACE}@name'):
            with self.subTest(value=value):
                self.assertEqual(spreadsheet_cell(value), "'" + value)
        for value in ('Jaipur hotel', '', 1200, -1200, False):
            with self.subTest(value=value):
                self.assertEqual(spreadsheet_cell(value), value)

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

    def _run_isolated_import(self, env_overrides, script):
        """Run a short Python snippet in a clean environment isolated from local .env defaults."""
        with tempfile.TemporaryDirectory() as directory:
            env = {
                "PATH": os.environ.get("PATH", ""),
                "TRIPSPLIT_DATA": directory,
                "DATABASE_URL": "",
                "TRIPSPLIT_SECRET_KEY": "",
                "TRIPSPLIT_HOSTED": "0",
                "VERCEL": "0",
                "TRIPSPLIT_TRUSTED_HOSTS": "",
                **env_overrides,
            }
            return subprocess.run(
                [sys.executable, "-c", script],
                env=env,
                cwd=str(server.ROOT),
                capture_output=True,
                text=True,
                check=False,
            )

    def test_trusted_hosts_rejects_untrusted_host_and_falls_back_to_loopback(self):
        client = server.app.test_client()
        self.assertEqual(client.get("/home", headers={"Host": "evil.example"}).status_code, 400)

        result = self._run_isolated_import(
            {"TRIPSPLIT_HOSTED": "0", "TRIPSPLIT_TRUSTED_HOSTS": ""},
            (
                "from web import app as server; "
                "assert server.app.config['TRUSTED_HOSTS'] == ['localhost', '127.0.0.1', '[::1]']; "
                "c = server.app.test_client(); "
                "assert c.get('/home', headers={'Host': 'evil.example'}).status_code == 400; "
                "assert c.get('/home', headers={'Host': 'localhost'}).status_code == 200"
            ),
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_hosted_startup_guardrails_and_signing_key_length(self):
        valid_db = "postgresql://user:pass@db.example.com/tripsplit?sslmode=verify-full"
        valid_secret = "s" * 32
        invalid_configs = [
            ("missing DATABASE_URL", {"TRIPSPLIT_SECRET_KEY": valid_secret, "TRIPSPLIT_TRUSTED_HOSTS": "trips.example.com"}),
            ("missing TRIPSPLIT_SECRET_KEY", {"DATABASE_URL": valid_db, "TRIPSPLIT_TRUSTED_HOSTS": "trips.example.com"}),
            ("empty trusted hosts", {"DATABASE_URL": valid_db, "TRIPSPLIT_SECRET_KEY": valid_secret, "TRIPSPLIT_TRUSTED_HOSTS": ""}),
            ("loopback host", {"DATABASE_URL": valid_db, "TRIPSPLIT_SECRET_KEY": valid_secret, "TRIPSPLIT_TRUSTED_HOSTS": "localhost"}),
            ("port-suffixed host", {"DATABASE_URL": valid_db, "TRIPSPLIT_SECRET_KEY": valid_secret, "TRIPSPLIT_TRUSTED_HOSTS": "localhost:8000"}),
            ("dot-prefixed host", {"DATABASE_URL": valid_db, "TRIPSPLIT_SECRET_KEY": valid_secret, "TRIPSPLIT_TRUSTED_HOSTS": ".example.com"}),
            ("invalid DATABASE_URL", {"DATABASE_URL": "postgresql://[::1", "TRIPSPLIT_SECRET_KEY": valid_secret, "TRIPSPLIT_TRUSTED_HOSTS": "trips.example.com"}),
            ("non-TLS DATABASE_URL", {"DATABASE_URL": "postgresql://user:pass@db.example.com/tripsplit", "TRIPSPLIT_SECRET_KEY": valid_secret, "TRIPSPLIT_TRUSTED_HOSTS": "trips.example.com"}),
            ("sslmode=disable", {"DATABASE_URL": "postgresql://user:pass@db.example.com/tripsplit?sslmode=disable", "TRIPSPLIT_SECRET_KEY": valid_secret, "TRIPSPLIT_TRUSTED_HOSTS": "trips.example.com"}),
        ]
        for label, overrides in invalid_configs:
            with self.subTest(case=label):
                proc = self._run_isolated_import({"TRIPSPLIT_HOSTED": "1", **overrides}, "import web.app")
                self.assertNotEqual(proc.returncode, 0)
                self.assertIn("ValueError", proc.stderr)

        hosted_script = (
            "import os, sqlite3; "
            "from pathlib import Path; "
            "import web.database as dbmod; "
            "dbmod.connect = lambda directory, url: sqlite3.connect(Path(os.environ['TRIPSPLIT_DATA']) / 'trips.sqlite3'); "
            "from web import app as server; "
            "assert server.app.config['SESSION_COOKIE_NAME'] == '__Host-tripsplit'; "
            "assert server.app.config['SESSION_COOKIE_SECURE'] is True; "
            "resp = server.app.test_client().get('/home', base_url='https://trips.example.com'); "
            "assert resp.status_code == 200; "
            "assert resp.headers['Strict-Transport-Security'] == 'max-age=31536000'; "
            "cookie = resp.headers['Set-Cookie']; "
            "assert '__Host-tripsplit=' in cookie and 'Secure' in cookie"
        )
        valid_proc = self._run_isolated_import(
            {
                "TRIPSPLIT_HOSTED": "1",
                "DATABASE_URL": valid_db,
                "TRIPSPLIT_SECRET_KEY": valid_secret,
                "TRIPSPLIT_TRUSTED_HOSTS": "trips.example.com",
            },
            hosted_script,
        )
        self.assertEqual(valid_proc.returncode, 0, valid_proc.stderr)

        with tempfile.TemporaryDirectory() as directory:
            with patch.dict("os.environ", {"TRIPSPLIT_SECRET_KEY": "short-secret"}):
                with self.assertRaises(ValueError):
                    signing_key(Path(directory))

    def test_proxy_fix_and_forwarded_header_spoofing(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(server, "state", Path(directory)):
                server.init_db()

                def one_per_peer(connect, key, address, action, per_peer, total):
                    return limit_public_action(connect, key, address, action, 1, total)

                def create_demo(remote_addr, forwarded_for, forwarded_proto="http"):
                    client = server.app.test_client()
                    client.get("/home", environ_base={"REMOTE_ADDR": remote_addr})
                    with client.session_transaction() as session:
                        csrf = session["csrf"]
                    return client.post(
                        "/create",
                        data={"csrf": csrf, "demo": "1"},
                        environ_base={"REMOTE_ADDR": remote_addr},
                        headers={"X-Forwarded-For": forwarded_for, "X-Forwarded-Proto": forwarded_proto},
                    )

                with patch.object(server, "limit_public_action", side_effect=one_per_peer):
                    # With default proxy_hops=0, varying X-Forwarded-For shares the same REMOTE_ADDR bucket.
                    self.assertEqual(create_demo("198.51.100.10", "203.0.113.1").status_code, 302)
                    self.assertEqual(create_demo("198.51.100.10", "203.0.113.2").status_code, 429)

                    # With ProxyFix enabled, each X-Forwarded-For peer gets its own bucket and X-Forwarded-Proto is honored.
                    with patch.object(server.app, "wsgi_app", ProxyFix(server.app.wsgi_app, x_for=1, x_proto=1)):
                        self.assertEqual(create_demo("10.0.0.1", "203.0.113.10", "https").status_code, 302)
                        self.assertEqual(create_demo("10.0.0.1", "203.0.113.11", "https").status_code, 302)
                        self.assertEqual(create_demo("10.0.0.1", "203.0.113.10", "https").status_code, 429)
                        with patch.dict(server.app.config, {"SESSION_COOKIE_SECURE": True}):
                            proto_resp = server.app.test_client().get(
                                "/home",
                                environ_base={"REMOTE_ADDR": "10.0.0.1"},
                                headers={"X-Forwarded-For": "203.0.113.10", "X-Forwarded-Proto": "https"},
                            )
                            self.assertIn("Secure", proto_resp.headers["Set-Cookie"])

    def test_security_headers_and_max_content_length(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(server, "state", Path(directory)):
                server.init_db()
                client = server.app.test_client()
                client.get("/home")
                with client.session_transaction() as session:
                    csrf = session["csrf"]
                trip_path = client.post("/create", data={"csrf": csrf, "demo": "1"}).location.split("?")[0]

                for path in ("/", "/sw.js", "/static/site.css", "/auth/login", "/join", trip_path, trip_path + "/invite.svg", trip_path + "/expenses.csv"):
                    with self.subTest(path=path), client.get(path) as resp:
                        self.assertEqual(resp.status_code, 200)
                        self.assertEqual(resp.headers["X-Frame-Options"], "DENY")
                        self.assertEqual(resp.headers["X-Content-Type-Options"], "nosniff")

                self.assertEqual(client.get("/").headers["Referrer-Policy"], "strict-origin-when-cross-origin")
                for private_path in ("/auth/login", "/join", trip_path + "/invite.svg"):
                    self.assertEqual(client.get(private_path).headers["Referrer-Policy"], "no-referrer")

                for no_store_path in (trip_path, trip_path + "/expenses.csv"):
                    self.assertEqual(client.get(no_store_path).headers["Cache-Control"], "no-store")

                oversized = client.post(
                    "/create",
                    data={"csrf": csrf, "demo": "1", "padding": "x" * (129 * 1024)},
                )
                self.assertEqual(oversized.status_code, 413)

    def test_private_request_handler_redacts_invite_and_auth_queries(self):
        handler = PrivateRequestHandler.__new__(PrivateRequestHandler)
        handler.command = "GET"

        for path, expected_fmt, expected_args, forbidden in (
            ("/join/secretcode", "%s /join/[redacted] %s", ("GET", "200"), "secretcode"),
            ("//join/secretcode", "%s /join/[redacted] %s", ("GET", "200"), "secretcode"),
            ("/auth/login?next=/trips", "%s %s %s", ("GET", "/auth/login", "200"), "?next=/trips"),
        ):
            with self.subTest(path=path):
                handler.path = path
                with patch.object(handler, "log") as log_mock:
                    handler.log_request("200", "123")
                log_mock.assert_called_once_with("info", expected_fmt, *expected_args)
                rendered = expected_fmt % expected_args
                self.assertNotIn(forbidden, rendered)

        handler.path = "/home"
        with patch.object(WSGIRequestHandler, "log_request") as super_log:
            handler.log_request("200", "123")
        super_log.assert_called_once_with("200", "123")
