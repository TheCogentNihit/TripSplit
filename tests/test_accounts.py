"""Regression tests for TripSplit accounts, sessions, invites, and guest seat flows."""

import json
import re
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing
from base64 import b64decode
from html import escape
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

from web import app as server
from web import domain
from web.accounts import DEMO_PROFILES, session_digest
from web.demo_trips import CAMPUS, ITINERARIES
from web.security import guest_pin_secret, limit_public_action
from web.travel_data import GUIDE


class AccountTests(unittest.TestCase):
    def setUp(self):
        contexts = ExitStack()
        self.addCleanup(contexts.close)
        state = Path(contexts.enter_context(tempfile.TemporaryDirectory()))
        contexts.enter_context(patch.object(server, "state", state))
        server.init_db()

    @staticmethod
    def csrf(client):
        client.get("/home")
        with client.session_transaction() as session:
            return session["csrf"]

    def login(self, client, index=0, **fields):
        username, password, _ = DEMO_PROFILES[index]
        return client.post(
            "/auth/login",
            data={"csrf": self.csrf(client), "username": username, "password": password, **fields},
        )

    def register(self, client, name, **overrides):
        password = f"long password for {name}"
        return client.post("/auth/register", data={
            "csrf": self.csrf(client), "username": name, "display": name.capitalize(),
            "password": password, "confirm": password, **overrides,
        })

    def test_site_opens_animated_home_before_sign_in_and_preserves_sessions(self):
        visitor, riya, traveler = (server.app.test_client() for _ in range(3))
        landing = visitor.get("/")
        self.assertEqual(landing.status_code, 200)
        self.assertIn('<nav class="landing-tiles"', landing.text)
        self.assertIn('href="/auth/login"', landing.text)
        self.assertRegex(landing.text, r'<dialog class="landing-login"[^>]*aria-labelledby="login-title"\s*>')
        sign_in = visitor.get("/auth/login")
        self.assertIn("Sign in to TripSplit", sign_in.text)
        self.assertIn("Use Aman", sign_in.text)
        self.assertIn("Use Riya", sign_in.text)
        with visitor.session_transaction() as session:
            self.assertNotIn("account_token", session)
        with closing(server.db()) as con:
            self.assertEqual(con.execute("SELECT count(*) FROM account_sessions").fetchone()[0], 0)
            self.assertEqual(con.execute("SELECT count(*) FROM trips").fetchone()[0], 0)

        for index, client in enumerate((visitor, riya)):
            result = self.login(client, index=index)
            self.assertTrue(result.location.endswith("?tab=Discover"))
            self.assertIn("Discover · Rajasthan Trip", client.get(result.location).text)
            with client.session_transaction() as session:
                token = session["account_token"]
            self.assertIn('action="/auth/logout"', client.get("/").text)
            with client.session_transaction() as session:
                self.assertEqual(session["account_token"], token)
        self.assertEqual(self.register(traveler, "personal-account").status_code, 302)
        self.assertIn('action="/auth/logout"', traveler.get("/").text)
        with closing(server.db()) as con:
            self.assertEqual(con.execute("SELECT count(*) FROM trips").fetchone()[0], 6)

    def test_invite_code_qr_and_guest_seat_recovery(self):
        owner, first_device, second_device = (server.app.test_client() for _ in range(3))
        trip_path = owner.post('/create', data={'csrf': self.csrf(owner), 'demo':'1'}).location.split('?')[0]
        members = owner.get(trip_path + '?tab=Members')
        code = re.search(r'id="invite-code" readonly value="([^"]+)"', members.text)[1]
        self.assertEqual(len(code.replace('-', '')), 12)
        self.assertEqual(first_device.get(trip_path + '/invite.svg').status_code, 404)
        qr = owner.get(trip_path + '/invite.svg')
        self.assertEqual(qr.mimetype, 'image/svg+xml')
        self.assertIn(b'<path', qr.data)
        self.assertEqual(qr.headers['Cache-Control'], 'no-store')
        embedded_qr = re.search(r'src="data:image/svg\+xml;base64,([^"]+)"', members.text)[1]
        self.assertEqual(b64decode(embedded_qr), qr.data)
        invite = first_device.post('/join', data={'csrf': self.csrf(first_device), 'code':code}).location
        fields = dict(display='Guest traveler', pin='739014')
        self.assertEqual(first_device.post(invite, data={'csrf':self.csrf(first_device), 'seat':'new', **fields}).location,
                         trip_path + '?tab=Overview')
        wrong = second_device.post(invite, data={'csrf':self.csrf(second_device), 'seat':'return', **{**fields, 'pin':'099999'}})
        self.assertEqual(wrong.location, invite)
        self.assertEqual(second_device.get(trip_path).status_code, 404)
        self.assertEqual(second_device.post(invite, data={'csrf':self.csrf(second_device), 'seat':'return', **fields}).location,
                         trip_path + '?tab=Overview')
        page = second_device.get(trip_path + '?tab=Activity')
        self.assertIn('Opened their guest seat', page.text)
        with closing(server.db()) as con:
            trip = json.loads(con.execute('SELECT data FROM trips').fetchone()[0])
        self.assertEqual(sum(m['name'] == fields['display'] for m in trip['members']), 1)
        version = owner.get(trip_path + '/version').json['version']
        owner.post(trip_path + '/update', data={'csrf':self.csrf(owner), 'version':version, 'action':'rotate-invite'})
        self.assertEqual(server.app.test_client().get(invite).status_code, 404)

    def test_expired_invite_renews_when_active_members_open_invite_tools(self):
        owner, member, outsider = (server.app.test_client() for _ in range(3))
        path = self.login(owner).location.split('?')[0]
        self.assertEqual(self.login(member, index=1).location.split('?')[0], path)
        trip_id = path.rsplit('/', 1)[1]
        with closing(server.db()) as con, con:
            trip = json.loads(con.execute('SELECT data FROM trips WHERE id=?', (trip_id,)).fetchone()[0])
            trip['invite_expires'] = 0
            con.execute('UPDATE trips SET data=? WHERE id=?', (json.dumps(trip), trip_id))

        old_invite = '/join/' + trip['invite']
        members_path = path + '?tab=Members'
        self.assertEqual(outsider.get(old_invite).status_code, 410)
        self.assertEqual(outsider.get(members_path).status_code, 404)
        self.assertIn('Invite travelers', owner.get(path).text)
        with ThreadPoolExecutor(max_workers=2) as executor:
            pages = list(executor.map(lambda client: client.get(members_path), (owner, member)))
        codes = [re.search(r'id="invite-code" readonly value="([^"]+)"', page.text)[1] for page in pages]
        self.assertEqual(codes[0], codes[1])
        self.assertEqual(owner.get(path + '/version').json['version'], trip['version'] + 1)
        self.assertEqual(outsider.get(old_invite).status_code, 404)
        new_invite = outsider.post('/join', data={'csrf': self.csrf(outsider), 'code': codes[0]}).location
        self.assertEqual(outsider.get(new_invite).status_code, 200)

    def test_settlement_upi_is_payer_specific_and_csv_is_member_only(self):
        owner, payer, outsider = (server.app.test_client() for _ in range(3))
        trip_path = self.login(owner).location.split('?')[0]
        self.assertEqual(self.login(payer, index=1).location.split('?')[0], trip_path)
        with closing(server.db()) as con:
            trip = json.loads(con.execute('SELECT data FROM trips WHERE id=?', (trip_path.rsplit('/',1)[1],)).fetchone()[0])
        owner.post(trip_path + '/update', data={
            'csrf': self.csrf(owner), 'version': trip['version'], 'action': 'member-details',
            'member': trip['admin'], 'display': 'Aman Sharma', 'upi': 'aman@example',
        })
        self.assertNotIn('upi://pay?', owner.get(trip_path + '?tab=Settlement').text)
        self.assertIn('pn=Aman%20Sharma', payer.get(trip_path + '?tab=Settlement').text)
        csv = payer.get(trip_path + '/expenses.csv')
        self.assertEqual(csv.mimetype, 'text/csv')
        self.assertIn('Jaipur hotel', csv.text)
        self.assertEqual(outsider.get(trip_path + '/expenses.csv').status_code, 404)
        self.assertEqual(outsider.get(trip_path + '/version').status_code, 404)

    def test_expense_author_permissions_and_validation_survive_edits(self):
        owner, member = server.app.test_client(), server.app.test_client()
        path = urlsplit(self.login(owner).location).path
        self.assertEqual(urlsplit(self.login(member, index=1).location).path, path)
        trip_id = path.rsplit('/', 1)[1]

        def load_trip():
            with closing(server.db()) as connection:
                record = connection.execute('SELECT data FROM trips WHERE id=?', (trip_id,)).fetchone()
            return json.loads(record[0])

        original = load_trip()
        hotel, dinner = original['expenses'][:2]
        data = {'csrf': self.csrf(member), 'version': original['version'], 'tab': 'Expenses'}
        forbidden = member.post(path + '/update', data={**data, 'action': 'delete-expense', 'id': hotel['id']})
        self.assertEqual(forbidden.status_code, 403)

        edit = {
            **data, 'action': 'edit-expense', 'id': dinner['id'], 'title': 'Shared dinner',
            'when': dinner['when'], 'amount': '2400', 'payer': original['admin'],
            'category': dinner['category'], 'participants': list(dinner['shares']), 'stop': dinner['stop'],
        }
        exact_shares = {f'exact_{person}': '1' for person in dinner['shares']}
        bad = member.post(path + '/update', data={**edit, **exact_shares, 'split': 'Exact'}, follow_redirects=True)
        self.assertIn('Exact shares must add up to the expense total.', bad.text)
        self.assertEqual(load_trip(), original)

        valid = member.post(path + '/update', data={**edit, 'split': 'Equal'})
        self.assertEqual(valid.status_code, 302)
        updated = load_trip()
        saved = updated['expenses'][1]
        self.assertEqual(saved['author'], dinner['payer'])
        self.assertEqual(saved['payer'], original['admin'])
        removed = member.post(path + '/update', data={
            **data, 'version': updated['version'], 'action': 'delete-expense', 'id': saved['id'],
        })
        self.assertEqual(removed.status_code, 302)
        trip = load_trip()
        self.assertNotIn(dinner['id'], {expense['id'] for expense in trip['expenses']})
        self.assertEqual(trip['activity'][-1]['text'], 'Removed an expense')

    def test_regular_trip_invites_and_membership_periods(self):
        admin = server.app.test_client()
        self.assertEqual(self.register(admin, "admin-trip").location, "/trips#create")
        joined = "2026-12-07T01:00:00+00:00"
        departed = "2026-12-07T02:00:00+00:00"
        rejoined = "2026-12-07T03:00:00+00:00"
        with patch.object(domain, "now", return_value=joined):
            created = admin.post("/create", data={
                "csrf": self.csrf(admin), "name": "Our campus weekend",
                "origin": "Patna", "destination": "Varanasi",
                "start": "2026-12-07", "end": "2026-12-10", "currency": "INR",
            })
        path = urlsplit(created.location).path
        trip_id = path.split("/")[-1]

        def trip_data():
            with closing(server.db()) as connection:
                data, = connection.execute("SELECT data FROM trips WHERE id=?", (trip_id,)).fetchone()
            return json.loads(data)

        invite = "/join/" + trip_data()["invite"]
        first, second = server.app.test_client(), server.app.test_client()
        for client, name in ((first, "maya"), (second, "ishaan")):
            self.assertEqual(client.get(path).status_code, 404)
            self.assertIn("Create account", client.get(invite).text)
            unregistered = client.post(invite, data={"csrf": self.csrf(client), "display": name})
            self.assertEqual(urlsplit(unregistered.location).path, "/auth/login")
            self.assertEqual(self.register(client, name, next=invite).location, invite)
            with patch.object(domain, "now", return_value=joined):
                self.assertEqual(client.post(invite, data={"csrf": self.csrf(client)}).status_code, 302)
                self.assertEqual(client.get(invite).location, path + "?tab=Overview")

        trip = trip_data()
        owner, maya, ishaan = trip["members"]
        self.assertEqual(len({member["id"] for member in trip["members"]}), 3)
        self.assertEqual([m["joined"] for m in (maya, ishaan)], [joined, joined])

        def change(client, action, clock, **fields):
            with patch.object(domain, "now", return_value=clock):
                return client.post(path + "/update", data={
                    "csrf": self.csrf(client), "version": trip_data()["version"],
                    "tab": "Members", "action": action, **fields,
                })

        self.assertEqual(change(first, "close", joined).status_code, 403)
        self.assertEqual(change(first, "add-stop", joined, name="Sarnath", position="2").status_code, 302)
        self.assertIn("Sarnath", second.get(path + "?tab=Route").text)
        self.assertEqual(change(admin, "expense", joined, title="Train tea", amount="90",
                                payer=owner["id"], when=joined, category="Food",
                                split="Equal", participants=[owner["id"], maya["id"]]).status_code, 302)
        self.assertEqual(change(first, "leave-trip", departed).status_code, 302)
        self.assertEqual(change(first, "add-stop", departed, name="Read only", position="2").status_code, 403)
        self.assertEqual(first.get(path).status_code, 200)

        another_device = server.app.test_client()
        login = self.login(another_device, username="MAYA", password="long password for maya")
        self.assertEqual(login.location, "/trips")
        self.assertIn("Our campus weekend", another_device.get("/trips").text)
        with patch.object(domain, "now", return_value=rejoined):
            self.assertIn("Rejoin trip", another_device.get(invite).text)
            result = another_device.post(invite, data={"csrf": self.csrf(another_device)})
            self.assertEqual(result.location, path + "?tab=Overview")
        saved = trip_data()
        member = saved["members"][1]
        self.assertEqual(member["id"], maya["id"])
        self.assertEqual(len(saved["members"]), 3)
        self.assertEqual(saved["expenses"][0]["shares"][member["id"]], 4500)
        self.assertTrue(domain.eligible(member, joined))
        self.assertFalse(domain.eligible(member, departed))
        self.assertTrue(domain.eligible(member, rejoined))
        self.assertIn("Previous participation", another_device.get(path + "?tab=Members").text)
        gap_expense = change(admin, "expense", rejoined, title="While Maya was away", amount="50",
                             payer=owner["id"], when=departed, category="Food",
                             split="Equal", participants=[owner["id"], maya["id"]])
        self.assertIn("outside the trip at that time", admin.get(gap_expense.location).text)
        self.assertEqual(len(trip_data()["expenses"]), 1)

        bad_transfer = change(admin, "leave-trip", rejoined)
        self.assertIn("Choose an active member", admin.get(bad_transfer.location).text)
        self.assertEqual(trip_data()["admin"], owner["id"])
        self.assertEqual(change(admin, "leave-trip", rejoined, successor=ishaan["id"]).status_code, 302)
        self.assertEqual(trip_data()["admin"], ishaan["id"])
        self.assertEqual(change(admin, "close", rejoined).status_code, 403)
        self.assertEqual(change(second, "close", rejoined).status_code, 302)

    def test_registration_checks_uniqueness_and_hashes_password(self):
        one, two = server.app.test_client(), server.app.test_client()
        self.assertEqual(one.post("/auth/register").status_code, 403)
        invalid = self.register(one, "test-username", password="short", confirm="short")
        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(self.register(one, "demo-aman").status_code, 400)
        response = self.register(one, "test-username", next="//example.com")
        self.assertEqual(response.location, "/trips#create")
        self.assertEqual(self.register(two, "TEST-USERNAME").status_code, 409)
        with closing(server.db()) as connection:
            records = connection.execute("SELECT password_hash FROM account_passwords").fetchall()
        self.assertEqual(len(records), 1)
        self.assertTrue(records[0][0].startswith("scrypt:"))
        self.assertNotIn("long password for test-username", records[0][0])

    def test_two_profiles_concurrently_open_the_same_trip_with_distinct_roles(self):
        aman, riya = server.app.test_client(), server.app.test_client()
        with ThreadPoolExecutor(max_workers=2) as pool:
            aman_login = pool.submit(self.login, aman)
            riya_login = pool.submit(self.login, riya, 1)
            first, second = aman_login.result(), riya_login.result()
        self.assertEqual(first.status_code, 302)
        self.assertEqual(first.location, second.location)
        self.assertEqual(urlsplit(first.location).query, "tab=Discover")
        trip_path = urlsplit(first.location).path
        trip_id = trip_path.split("/")[-1]
        self.assertEqual(server.app.test_client().get(trip_path).status_code, 404)

        with closing(server.db()) as connection:
            trip, = connection.execute("SELECT data FROM trips WHERE id=?", (trip_id,)).fetchone()
            trip = json.loads(trip)
            self.assertEqual(connection.execute("SELECT count(*) FROM trips").fetchone()[0], 6)
            self.assertEqual(connection.execute('SELECT count(*) FROM access').fetchone()[0], 12)
        self.assertIn("Rajasthan Trip", aman.get(trip_path).text)
        self.assertIn("Rajasthan Trip", riya.get(trip_path).text)

        payload = {"version": trip["version"], "tab": "Memories"}
        self.assertEqual(riya.post(trip_path + "/update", data={
            **payload, "csrf": self.csrf(riya), "action": "close",
        }).status_code, 403)
        self.assertEqual(riya.post(trip_path + "/update", data={
            **payload, "csrf": self.csrf(riya), "action": "memory",
            "text": "A memory from Riya", "stop": trip["stops"][1]["id"],
        }).status_code, 302)
        self.assertIn("A memory from Riya", aman.get(trip_path + "?tab=Memories").text)
        self.assertEqual(aman.post(trip_path + "/update", data={
            **payload, "version": trip["version"] + 1, "csrf": self.csrf(aman), "action": "close",
        }).status_code, 302)
        self.assertEqual(riya.post(trip_path + "/update", data={
            **payload, "version": trip["version"] + 2, "csrf": self.csrf(riya), "action": "memory",
            "text": "Closed trip", "stop": trip["stops"][1]["id"],
        }).status_code, 403)

    def test_existing_demo_gains_five_trips_without_resetting_data(self):
        aman, riya = server.app.test_client(), server.app.test_client()
        with patch("web.accounts.ITINERARIES", {}):
            legacy_url = self.login(aman).location
            self.login(riya, 1)
        legacy_id = urlsplit(legacy_url).path.split("/")[-1]
        with closing(server.db()) as connection, connection:
            original, = connection.execute("SELECT data FROM trips WHERE id=?", (legacy_id,)).fetchone()
            snapshot = json.loads(original)
            snapshot["name"] = "Our edited Rajasthan trip"
            edited = json.dumps(snapshot)
            connection.execute("UPDATE trips SET data=? WHERE id=?", (edited, legacy_id))

        server.init_db()
        server.init_db()
        self.assertIn(snapshot["name"], riya.get(legacy_url).text)
        self.assertEqual(self.login(aman).location, legacy_url)

        with closing(server.db()) as connection:
            fixtures = dict(connection.execute(
                "SELECT name, data FROM demo_workspaces JOIN trips ON demo_workspaces.trip=trips.id"
            ))
            self.assertEqual(set(fixtures), {"rajasthan", *ITINERARIES})
            self.assertEqual(fixtures["rajasthan"], edited)

        aman_library = aman.get("/trips").text
        riya_library = riya.get("/trips").text
        self.assertIn("IIT Patna demo trips", riya_library)
        for key, itinerary in ITINERARIES.items():
            with self.subTest(key=key):
                trip = json.loads(fixtures[key])
                path = "/trip/" + trip["id"]
                self.assertIn(escape(itinerary.name), aman_library)
                self.assertIn(escape(itinerary.name), riya_library)
                self.assertEqual(trip["stops"][0]["name"], CAMPUS)
                self.assertTrue(all(stop["coords"] for stop in trip["stops"]))
                self.assertTrue(any(stop["saved"] for stop in trip["stops"]))
                self.assertEqual(len(trip["stops"]) - 1, len(trip["modes"]))
                totals = domain.report(trip)
                self.assertEqual(totals["total"], 100 * sum(row.rupees for row in itinerary.expenses))
                self.assertEqual(totals["total"], sum(totals["places"].values()))
                self.assertEqual(totals["total"], sum(totals["used"].values()))
                self.assertTrue(domain.transfers(totals["net"]))
                for tab in ("Route", "Expenses", "Map", "Memories", "Settlement"):
                    self.assertEqual(riya.get(path, query_string={"tab": tab}).status_code, 200)
                self.assertIn(itinerary.memories[0].text, riya.get(path + "?tab=Memories").text)
                self.assertEqual(bool(trip["closed"]), key == "iitp-odisha")

                selected = next(stop for stop in trip["stops"] if stop["name"] == itinerary.discover_stop)
                self.assertIn(f'value="{selected["id"]}" selected', riya.get(path + "?tab=Discover").text)
                with patch.dict("os.environ", {"GEMINI_API_KEY": "", "GOOGLE_PLACES_API_KEY": ""}):
                    ideas = riya.post(path + "/discover", data={
                        "csrf": self.csrf(riya), "kind": "Food", "stop": selected["id"],
                    })
                self.assertEqual(ideas.status_code, 200)
                self.assertIn(f"Food in {itinerary.discover_stop}", ideas.text)
                self.assertIn(GUIDE[(itinerary.discover_stop.casefold(), "Food")][0].name, ideas.text)

    def test_login_requires_csrf_and_uses_generic_password_errors(self):
        user = server.app.test_client()
        self.assertEqual(user.get("/auth/google").status_code, 404)
        self.assertEqual(user.post("/auth/login").status_code, 403)
        self.assertEqual(user.post("/create", data={"csrf": self.csrf(user)}).status_code, 302)
        for fields in ({"username": "missing"}, {"password": "bad password"}):
            response = self.login(user, **fields)
            self.assertEqual(response.status_code, 401)
            self.assertIn("The username or password is incorrect.", response.text)
            with user.session_transaction() as session:
                self.assertNotIn("account_token", session)

    def test_selected_tool_and_internal_invite_resume(self):
        user = server.app.test_client()
        response = self.login(user, section="Map", next="//example.org")
        self.assertTrue(response.location.startswith("/trip/"))
        self.assertTrue(response.location.endswith("?tab=Map"))
        invite = "/join/" + "a" * 24
        self.assertEqual(self.login(user, next=invite).location, invite)
        self.assertEqual(self.login(user, next="/trips#create").location, "/trips#create")

    def test_success_rotates_csrf_and_logout_revokes_session(self):
        user = server.app.test_client()
        csrf = self.csrf(user)
        response = self.login(user)
        user.get(response.location)
        with user.session_transaction() as session:
            token = session["account_token"]
            self.assertNotEqual(session["csrf"], csrf)
        with closing(server.db()) as connection:
            stored, = connection.execute("SELECT digest FROM account_sessions").fetchone()
            self.assertEqual(stored, session_digest(token))
        cookie_name = server.app.config["SESSION_COOKIE_NAME"]
        self.csrf(user)
        cookie = user.get_cookie(cookie_name).value
        result = user.post("/auth/logout", data={"csrf": self.csrf(user)})
        self.assertEqual(result.location, "/home")
        home = user.get(result.location)
        self.assertIn('role="status">You’re signed out.', home.text)
        self.assertIn('href="/auth/login"', home.text)
        self.assertNotIn('action="/auth/logout"', home.text)
        self.assertNotIn('You’re signed out.', user.get("/").text)
        self.assertEqual(user.get(response.location).status_code, 404)
        user.set_cookie(cookie_name, cookie)
        self.assertEqual(user.get(response.location).status_code, 404)

    def test_sign_in_does_not_claim_guest_trips(self):
        user = server.app.test_client()
        original = user.post("/create", data={"csrf": self.csrf(user), "demo": "1"}).location
        self.assertEqual(user.get(original).status_code, 200)
        self.login(user)
        self.assertEqual(user.get(original).status_code, 404)
        user.post("/auth/logout", data={"csrf": self.csrf(user)})
        self.assertEqual(user.get(original).status_code, 200)

    def test_login_quota_applies_across_browsers(self):
        def one_attempt(connect, secret, address, action, per_peer, total):
            return limit_public_action(connect, secret, address, action, 1, total)

        with patch("web.accounts.limit_public_action", side_effect=one_attempt):
            self.assertEqual(self.login(server.app.test_client(), password="bad").status_code, 401)
            result = self.login(server.app.test_client(), 1)
            self.assertEqual(result.status_code, 429)
            self.assertGreater(int(result.headers["Retry-After"]), 0)

    def test_switch_guest_revokes_pre_switch_cookie_and_unknown_invite_skips_pin_quota(self):
        owner = server.app.test_client()
        trip_path = owner.post("/create", data={"csrf": self.csrf(owner), "demo": "1"}).location.split("?")[0]
        members = owner.get(trip_path + "?tab=Members")
        code = re.search(r'id="invite-code" readonly value="([^"]+)"', members.text)[1]
        invite = owner.post("/join", data={"csrf": self.csrf(owner), "code": code}).location

        guest = server.app.test_client()
        guest.post(invite, data={"csrf": self.csrf(guest), "seat": "new", "display": "Guest seat", "pin": "739014"})
        cookie_name = server.app.config["SESSION_COOKIE_NAME"]
        pre_switch_cookie = guest.get_cookie(cookie_name).value
        pre_switch_csrf = self.csrf(guest)

        switched = guest.post(trip_path + "/switch-guest", data={"csrf": pre_switch_csrf})
        self.assertEqual(switched.status_code, 302)
        self.assertEqual(guest.get(trip_path).status_code, 404)

        replay = server.app.test_client()
        replay.set_cookie(cookie_name, pre_switch_cookie)
        self.assertEqual(replay.get(trip_path).status_code, 404)
        self.assertEqual(replay.get(trip_path + "/expenses.csv").status_code, 404)
        self.assertEqual(
            replay.post(trip_path + "/update", data={"csrf": pre_switch_csrf, "version": "1", "action": "add-stop", "name": "Kota", "position": "2"}).status_code,
            404,
        )

        probe = server.app.test_client()
        missing = probe.post("/join/" + "b" * 24, data={"csrf": self.csrf(probe), "seat": "return", "display": "X", "pin": "000000"})
        self.assertEqual(missing.status_code, 404)
        with closing(server.db()) as connection:
            pin_hits = connection.execute("SELECT hits FROM discovery_quota WHERE scope='public:guest-pin:all'").fetchone()
        self.assertIsNone(pin_hits)

    def test_guest_pin_lockout_and_secret_validation(self):
        for bad_pin in ("", "12345", "1234567", "12345a", "abcdef", "123 45"):
            with self.subTest(bad_pin=bad_pin), self.assertRaises(ValueError):
                guest_pin_secret(b"x" * 32, "trip-1", bad_pin)
        self.assertNotEqual(
            guest_pin_secret(b"x" * 32, "trip-1", "739014"),
            guest_pin_secret(b"x" * 32, "trip-2", "739014"),
        )

        owner, guest, attacker = (server.app.test_client() for _ in range(3))
        trip_path = owner.post("/create", data={"csrf": self.csrf(owner), "demo": "1"}).location.split("?")[0]
        members = owner.get(trip_path + "?tab=Members")
        code = re.search(r'id="invite-code" readonly value="([^"]+)"', members.text)[1]
        invite = owner.post("/join", data={"csrf": self.csrf(owner), "code": code}).location
        guest.post(invite, data={"csrf": self.csrf(guest), "seat": "new", "display": "Guest traveler", "pin": "739014"})

        for attempt in range(8):
            wrong = attacker.post(
                invite,
                data={"csrf": self.csrf(attacker), "seat": "return", "display": "Guest traveler", "pin": "000000"},
            )
            self.assertEqual(wrong.status_code, 302, f"attempt {attempt + 1}")
        locked = attacker.post(
            invite,
            data={"csrf": self.csrf(attacker), "seat": "return", "display": "Guest traveler", "pin": "739014"},
        )
        self.assertEqual(locked.status_code, 429)
        self.assertGreater(int(locked.headers["Retry-After"]), 0)

    def test_concurrent_registration_race_allows_only_one_winner(self):
        barrier = threading.Barrier(2)

        def submit(username):
            client = server.app.test_client()
            token = self.csrf(client)
            barrier.wait(timeout=5)
            return client.post(
                "/auth/register",
                data={
                    "csrf": token,
                    "username": username,
                    "display": "Race Traveler",
                    "password": "a very long race password",
                    "confirm": "a very long race password",
                },
            )

        with ThreadPoolExecutor(max_workers=2) as pool:
            first, second = list(pool.map(submit, ("race-user", "RACE-USER")))
        self.assertEqual(sorted((first.status_code, second.status_code)), [302, 409])
        with closing(server.db()) as connection:
            count, = connection.execute("SELECT count(*) FROM accounts WHERE subject='race-user'").fetchone()
        self.assertEqual(count, 1)

    def test_switch_guest_forbidden_and_invite_qr_hidden_when_unavailable(self):
        # Signed-in account cannot call switch_guest.
        aman = server.app.test_client()
        demo_path = urlsplit(self.login(aman).location).path
        self.assertEqual(aman.post(demo_path + "/switch-guest", data={"csrf": self.csrf(aman)}).status_code, 403)

        # Non-PIN guest creator cannot call switch_guest.
        guest_creator = server.app.test_client()
        guest_trip_path = guest_creator.post("/create", data={"csrf": self.csrf(guest_creator), "demo": "1"}).location.split("?")[0]
        self.assertEqual(
            guest_creator.post(guest_trip_path + "/switch-guest", data={"csrf": self.csrf(guest_creator)}).status_code,
            403,
        )

        # invite.svg returns 404 for departed member, expired invite, and closed trip.
        owner, member = server.app.test_client(), server.app.test_client()
        self.assertEqual(self.register(owner, "qr-owner").status_code, 302)
        self.assertEqual(self.register(member, "qr-member").status_code, 302)
        created = owner.post("/create", data={
            "csrf": self.csrf(owner), "name": "QR check", "origin": "Patna",
            "destination": "Gaya", "start": "2026-12-07", "end": "2026-12-09", "currency": "INR",
        })
        trip_path = urlsplit(created.location).path
        trip_id = trip_path.rsplit("/", 1)[1]
        with closing(server.db()) as connection:
            trip = json.loads(connection.execute("SELECT data FROM trips WHERE id=?", (trip_id,)).fetchone()[0])
        invite = "/join/" + trip["invite"]
        self.assertEqual(member.post(invite, data={"csrf": self.csrf(member)}).status_code, 302)
        self.assertEqual(member.get(trip_path + "/invite.svg").status_code, 200)

        version = owner.get(trip_path + "/version").json["version"]
        self.assertEqual(member.post(trip_path + "/update", data={
            "csrf": self.csrf(member), "version": version, "action": "leave-trip",
        }).status_code, 302)
        self.assertEqual(member.get(trip_path + "/invite.svg").status_code, 404)
        self.assertEqual(owner.get(trip_path + "/invite.svg").status_code, 200)

        with closing(server.db()) as connection, connection:
            snap = json.loads(connection.execute("SELECT data FROM trips WHERE id=?", (trip_id,)).fetchone()[0])
            original_expires = snap["invite_expires"]
            snap["invite_expires"] = 0
            connection.execute("UPDATE trips SET data=? WHERE id=?", (json.dumps(snap), trip_id))
        self.assertEqual(owner.get(trip_path + "/invite.svg").status_code, 404)

        with closing(server.db()) as connection, connection:
            snap = json.loads(connection.execute("SELECT data FROM trips WHERE id=?", (trip_id,)).fetchone()[0])
            snap["invite_expires"] = original_expires
            connection.execute("UPDATE trips SET data=? WHERE id=?", (json.dumps(snap), trip_id))
        self.assertEqual(owner.get(trip_path + "/invite.svg").status_code, 200)

        version = owner.get(trip_path + "/version").json["version"]
        self.assertEqual(owner.post(trip_path + "/update", data={
            "csrf": self.csrf(owner), "version": version, "action": "close",
        }).status_code, 302)
        self.assertEqual(owner.get(trip_path + "/invite.svg").status_code, 404)

    def test_join_normalization_duplicate_seat_switch_logout_and_expired_session(self):
        owner, guest = server.app.test_client(), server.app.test_client()
        self.assertEqual(guest.post("/join", data={"csrf": self.csrf(guest), "code": "invalid"}).status_code, 400)

        trip_path = owner.post("/create", data={"csrf": self.csrf(owner), "demo": "1"}).location.split("?")[0]
        members = owner.get(trip_path + "?tab=Members")
        code = re.search(r'id="invite-code" readonly value="([^"]+)"', members.text)[1]
        normalized_code = code.replace("-", "").lower()
        spaced_upper = f"{normalized_code[:4]} - {normalized_code[4:8]} {normalized_code[8:]}".upper()
        joined_redirect = guest.post("/join", data={"csrf": self.csrf(guest), "code": spaced_upper})
        self.assertEqual(joined_redirect.status_code, 302)
        self.assertEqual(joined_redirect.location, f"/join/{normalized_code}")

        invite = joined_redirect.location
        self.assertEqual(
            guest.post(invite, data={"csrf": self.csrf(guest), "seat": "new", "display": "Guest traveler", "pin": "739014"}).status_code,
            302,
        )
        duplicate = server.app.test_client()
        dup_resp = duplicate.post(
            invite,
            data={"csrf": self.csrf(duplicate), "seat": "new", "display": "guest traveler", "pin": "111222"},
            follow_redirects=True,
        )
        self.assertIn("That name already has a seat.", dup_resp.text)

        # POST /auth/logout with switch=1 redirects to /auth/login and revokes the DB session.
        account_client = server.app.test_client()
        self.assertEqual(self.register(account_client, "switch-user").status_code, 302)
        created = account_client.post("/create", data={
            "csrf": self.csrf(account_client), "name": "Private trip", "origin": "Delhi",
            "destination": "Agra", "start": "2026-12-07", "end": "2026-12-08", "currency": "INR",
        })
        private_trip_path = urlsplit(created.location).path
        switch_out = account_client.post(
            "/auth/logout",
            data={"csrf": self.csrf(account_client), "switch": "1", "next": "/trips"},
        )
        self.assertEqual(switch_out.status_code, 302)
        self.assertEqual(switch_out.location, "/auth/login?next=/trips")
        self.assertNotIn("You’re signed out.", account_client.get("/home").text)
        self.assertEqual(account_client.get(private_trip_path).status_code, 404)

        # Expired account_sessions row clears account_token and rotates/clears csrf on next request.
        self.assertEqual(
            account_client.post("/auth/login", data={
                "csrf": self.csrf(account_client),
                "username": "switch-user",
                "password": "long password for switch-user",
            }).status_code,
            302,
        )
        self.assertEqual(account_client.get(private_trip_path).status_code, 200)
        with account_client.session_transaction() as sess:
            old_csrf = sess["csrf"]
            self.assertIn("account_token", sess)
        with closing(server.db()) as connection, connection:
            connection.execute("UPDATE account_sessions SET expires=0")

        account_client.get("/home")
        with account_client.session_transaction() as sess:
            self.assertNotIn("account_token", sess)
            self.assertNotEqual(sess["csrf"], old_csrf)
        self.assertEqual(account_client.get(private_trip_path).status_code, 404)
