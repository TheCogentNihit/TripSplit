"""Tests for place discovery, provider fallbacks, quotas, and access boundaries."""

import io
import json
import os
import re
import tempfile
import unittest
from contextlib import ExitStack, closing
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from web import app as server


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        contexts = ExitStack()
        self.addCleanup(contexts.close)
        directory = contexts.enter_context(tempfile.TemporaryDirectory())
        contexts.enter_context(patch.object(server, "state", Path(directory)))
        contexts.enter_context(patch.dict(os.environ, clear=True))
        server.init_db()
        self.client = server.app.test_client()
        self.client.get("/home")
        with self.client.session_transaction() as session:
            self.csrf = session["csrf"]
        response = self.client.post("/create", data={"csrf": self.csrf, "demo": "1"})
        self.path = response.location.split("?")[0] + "/discover"
        with closing(server.db()) as connection:
            trip = json.loads(connection.execute("SELECT data FROM trips").fetchone()[0])
        self.form = {
            "csrf": self.csrf,
            "stop": trip["stops"][1]["id"],
            "kind": "Food",
            "preferences": "vegetarian lunch",
        }

    def map_payload(self, response, element_id):
        match = re.search(rf'id="{element_id}"[^>]*>(.*?)</script>', response.text)
        self.assertIsNotNone(match)
        return json.loads(match[1])

    def test_hosted_request_prioritizes_validated_pick(self):
        answer = {"destination": "Jaipur", "search": "vegetarian thali", "place": "Laxmi Misthan Bhandar, Johari Bazaar"}
        wire = {"candidates": [{"content": {"parts": [{"text": json.dumps(answer)}]}}]}
        with patch.dict(os.environ, {"GEMINI_API_KEY": "example-secret", "GEMINI_MODEL": "test-model"}):
            with patch("web.discovery.urlopen", return_value=io.StringIO(json.dumps(wire))) as transport:
                response = self.client.post(self.path, data=self.form)

        request = transport.call_args.args[0]
        self.assertEqual(
            request.full_url,
            "https://generativelanguage.googleapis.com/v1beta/models/test-model:generateContent",
        )
        self.assertEqual(request.get_header("X-goog-api-key"), "example-secret")
        payload = json.loads(request.data)
        self.assertIn("vegetarian lunch", payload["contents"][0]["parts"][0]["text"])
        self.assertIn("place", payload["generationConfig"]["responseJsonSchema"]["required"])
        self.assertIn("vegetarian thali in Jaipur", response.text)
        self.assertIn("browse the sweets counter", response.text)
        self.assertIn("AI pick", response.text)
        self.assertNotIn("example-secret", response.text)

    def test_missing_key_keeps_reference_and_maps_available(self):
        with patch("web.discovery.urlopen") as transport:
            response = self.client.post(self.path, data=self.form)
        transport.assert_not_called()
        self.assertIn("Search Maps", response.text)
        self.assertIn("Laxmi Misthan Bhandar", response.text)

    def test_provider_error_and_invented_venue_fall_back(self):
        invented = {"destination": "Jaipur", "search": "vegetarian thali", "place": "Made-up venue"}
        wire = {"candidates": [{"content": {"parts": [{"text": json.dumps(invented)}]}}]}
        with patch.dict(os.environ, {"GEMINI_API_KEY": "example-secret"}):
            with patch("web.discovery.urlopen", return_value=io.StringIO(json.dumps(wire))):
                invalid = self.client.post(self.path, data=self.form)
            with patch("web.discovery.urlopen", side_effect=HTTPError("", 429, "", None, None)):
                limited = self.client.post(self.path, data=self.form)

        for response in (invalid, limited):
            self.assertEqual(response.status_code, 200)
            self.assertIn("temporarily unavailable", response.text)
            self.assertIn("Laxmi Misthan Bhandar", response.text)
            self.assertNotIn("Made-up venue", response.text)

    def test_typed_sikkim_uses_sikkim_sights_without_gemini_and_skips_wrong_stop(self):
        response = self.client.post(self.path, data={**self.form, "preferences": "what places to go in sikkim?"})
        self.assertEqual(response.status_code, 200)
        self.assertIn("<h1>Sikkim</h1>", response.text)
        self.assertIn("Sights in Sikkim", response.text)
        self.assertIn("Buddha Park", response.text)
        self.assertIn("Walk the grounds around the large Buddha statue", response.text)
        self.assertNotIn("Save to Jaipur", response.text)
        self.assertNotIn("Search Maps for Food in Jaipur", response.text)
        cards = self.map_payload(response, "discovery-map-results")
        buddha_park = next(card for card in cards if card["name"] == "Buddha Park")
        self.assertEqual(buddha_park["coords"], [27.3136, 88.3636])
        self.assertTrue(buddha_park["precise"])
        self.assertEqual(buddha_park["city"], "Sikkim")

    def test_explicit_location_fixes_the_scope_of_generated_ideas(self):
        answer = {
            "destination": "Mysuru",
            "search": "historic landmarks",
            "ideas": [
                {"name": "Mysore Palace", "area": "Central Mysuru", "description": "See the grand palace courtyards."},
                {"name": "Jaganmohan Palace", "area": "Central Mysuru", "description": "Explore the palace art gallery."},
            ],
        }
        wire = {"candidates": [{"content": {"parts": [{"text": json.dumps(answer)}]}}]}
        form = {**self.form, "kind": "Sights", "destination": "Mysuru", "preferences": "attractions like ones in Patna"}
        with patch.dict(os.environ, {"GEMINI_API_KEY": "example-secret"}):
            with patch("web.discovery.urlopen", return_value=io.StringIO(json.dumps(wire))) as transport:
                result = self.client.post(self.path, data=form)
        payload = json.loads(transport.call_args.args[0].data)
        scope = payload["generationConfig"]["responseJsonSchema"]["properties"]["destination"]
        self.assertEqual(scope["enum"], ["Mysuru"])
        self.assertIn("<h1>Mysuru</h1>", result.text)
        self.assertIn("See the grand palace courtyards.", result.text)
        self.assertIn("AI idea", result.text)
        cards = self.map_payload(result, "discovery-map-results")
        self.assertEqual(len(cards), 2)
        self.assertTrue(all(card["generated"] and not card["precise"] for card in cards))
        self.assertTrue(all(card["coords"] != [26.9124, 75.7873] for card in cards))
        self.assertTrue(all(card["photo"] is None for card in cards))

    def test_trip_map_includes_guides_and_saved_places_without_provider_calls(self):
        trip = self.path.removesuffix("/discover")
        saved = self.client.post(trip + "/update", data={
            "csrf": self.csrf, "version": "1", "tab": "Map", "action": "save-place",
            "stop": self.form["stop"], "place": "A custom place",
        })
        self.assertEqual(saved.status_code, 302)
        with patch("web.discovery.urlopen") as transport:
            result = self.client.get(trip + "?tab=Map")
        transport.assert_not_called()
        cards = {card["name"]: card for card in self.map_payload(result, "map-recommendation-data")}
        self.assertEqual(cards["Hawa Mahal"]["coords"], [26.9239, 75.8267])
        self.assertTrue(cards["Hawa Mahal"]["precise"])
        photo = cards["Hawa Mahal"]["photo"]
        self.assertEqual(photo["filename"], "hawa-mahal.webp")
        self.assertTrue(photo["source"].startswith("https://commons.wikimedia.org/"))
        with self.client.get(f"/static/assets/places/{photo['filename']}") as asset:
            self.assertEqual(asset.status_code, 200)
            self.assertEqual(asset.mimetype, "image/webp")
        stops = {stop["name"]: stop for stop in self.map_payload(result, "map-data")}
        self.assertEqual(stops["Jaipur"]["photo"], photo)
        self.assertEqual(stops["Jaipur"]["index"], 2)
        self.assertEqual(stops["Jaipur"]["total"], "₹11,400.00")
        self.assertEqual(stops["Jaipur"]["memories"], 1)
        self.assertEqual(cards["A custom place"]["coords"], [26.9124, 75.7873])
        self.assertTrue(cards["A custom place"]["saved"])
        self.assertFalse(cards["A custom place"]["precise"])
        self.assertIsNone(cards["A custom place"]["photo"])

        removed = self.client.post(trip + "/update", data={
            "csrf": self.csrf, "version": "2", "tab": "Map", "action": "remove-stop", "id": self.form["stop"],
        })
        self.assertEqual(removed.status_code, 302)
        archived = self.map_payload(self.client.get(removed.location), "map-data")[0]
        self.assertEqual(archived, {**stops["Jaipur"], "active": False, "index": 0})

    def test_google_places_listings_are_excluded_from_leaflet_payload(self):
        provider = {
            "places": [{
                "displayName": {"text": "Provider café"},
                "googleMapsUri": "https://www.google.com/maps/search/?api=1&query=example",
            }],
        }
        with patch.dict(os.environ, {"GOOGLE_PLACES_API_KEY": "example-secret"}):
            with patch("web.discovery.urlopen", return_value=io.StringIO(json.dumps(provider))):
                result = self.client.post(self.path, data=self.form)
        self.assertIn("Provider café", result.text)
        cards = self.map_payload(result, "discovery-map-results")
        self.assertNotIn("Provider café", [card["name"] for card in cards])

    def test_time_and_neighborhood_preferences_keep_the_selected_stop(self):
        for request in ("Lunch near the old city in two hours", "What to see in December?"):
            with self.subTest(request=request):
                form = {**self.form, "preferences": request}
                result = self.client.post(self.path, data=form)
                self.assertIn("<h1>Jaipur</h1>", result.text)
                self.assertIn("Save to Jaipur", result.text)

    def test_quick_sights_search_can_use_another_destination(self):
        result = self.client.post(self.path, data={**self.form, "quick": "Top sights", "destination": "Sikkim"})
        self.assertIn("Sights in Sikkim", result.text)
        self.assertIn("Tsomgo Lake", result.text)

    def test_hourly_quota_stops_remote_calls_and_keeps_guide(self):
        google_data = {"destination": "Jaipur", "search": "vegetarian thali", "place": "Laxmi Misthan Bhandar, Johari Bazaar"}
        wire = {"candidates": [{"content": {"parts": [{"text": json.dumps(google_data)}]}}]}
        with patch.dict(os.environ, {"GEMINI_API_KEY": "example-secret"}):
            with patch.dict(server.app.config, {"DISCOVER_USER_LIMIT": 1}):
                with patch("web.discovery.urlopen", return_value=io.StringIO(json.dumps(wire))) as transport:
                    first = self.client.post(self.path, data=self.form)
                    blocked = self.client.post(self.path, data=self.form)

        self.assertIn("AI pick", first.text)
        self.assertEqual(transport.call_count, 1)
        self.assertIn("reached its hourly limit", blocked.text)
        self.assertIn("Laxmi Misthan Bhandar", blocked.text)

    def test_edit_preserves_search_without_calling_provider_or_putting_prompt_in_url(self):
        prompt = "A distinctive preference for an afternoon"
        form = {**self.form, "preferences": prompt}
        results = self.client.post(self.path, data=form)
        self.assertNotIn("A+distinctive+preference", results.text)
        self.assertIn('method="post"', results.text)
        with patch.dict(os.environ, {"GEMINI_API_KEY": "example-secret"}):
            with patch("web.discovery.urlopen") as transport:
                edit = self.client.post(self.path, data={**form, "edit": "1"})
        transport.assert_not_called()
        self.assertEqual(edit.status_code, 200)
        self.assertIn(f"{prompt}</textarea>", edit.text)

    def test_single_ip_cookie_rotation_and_multi_account_cannot_exhaust_global_quota(self):
        google_data = {"destination": "Jaipur", "search": "vegetarian thali", "place": "Laxmi Misthan Bhandar, Johari Bazaar"}
        wire = {"candidates": [{"content": {"parts": [{"text": json.dumps(google_data)}]}}]}
        env = {"REMOTE_ADDR": "198.51.100.10"}
        with patch.dict(os.environ, {"GEMINI_API_KEY": "example-secret"}):
            with patch.dict(server.app.config, {"DISCOVER_USER_LIMIT": 1, "DISCOVER_GLOBAL_LIMIT": 5}):
                with patch("web.discovery.urlopen", side_effect=lambda *a, **kw: io.StringIO(json.dumps(wire))) as transport:
                    for idx, should_call in enumerate((True, False)):
                        guest = server.app.test_client()
                        guest.get("/home", environ_base=env)
                        with guest.session_transaction() as session:
                            csrf = session["csrf"]
                        created = guest.post("/create", data={"csrf": csrf, "demo": "1"}, environ_base=env).location.split("?")[0]
                        with closing(server.db()) as con:
                            trip = json.loads(con.execute("SELECT data FROM trips WHERE id=?", (created.rsplit("/", 1)[1],)).fetchone()[0])
                        before = transport.call_count
                        res = guest.post(
                            created + "/discover",
                            data={"csrf": csrf, "stop": trip["stops"][1]["id"], "kind": "Food", "preferences": "lunch"},
                            environ_base=env,
                        )
                        self.assertEqual(res.status_code, 200)
                        self.assertEqual(transport.call_count, before + (1 if should_call else 0))
                        if not should_call:
                            self.assertIn("reached its hourly limit", res.text)

                    for idx, should_call in enumerate((True, False, False)):
                        reg = server.app.test_client()
                        reg.get("/home", environ_base=env)
                        with reg.session_transaction() as session:
                            csrf = session["csrf"]
                        reg.post("/auth/register", data={
                            "csrf": csrf, "username": f"quotauser{idx}", "display": f"Quota {idx}",
                            "password": "very long test password", "confirm": "very long test password",
                        }, environ_base=env)
                        reg.get("/trips", environ_base=env)
                        with reg.session_transaction() as session:
                            csrf = session["csrf"]
                        created = reg.post("/create", data={
                            "csrf": csrf, "name": f"Trip {idx}", "origin": "Delhi", "destination": "Jaipur",
                            "start": "2026-12-20", "end": "2026-12-22", "currency": "INR", "zone": "Asia/Kolkata",
                        }, environ_base=env).location.split("?")[0]
                        with closing(server.db()) as con:
                            trip = json.loads(con.execute("SELECT data FROM trips WHERE id=?", (created.rsplit("/", 1)[1],)).fetchone()[0])
                        before = transport.call_count
                        res = reg.post(
                            created + "/discover",
                            data={"csrf": csrf, "stop": trip["stops"][1]["id"], "kind": "Food", "preferences": "lunch"},
                            environ_base=env,
                        )
                        self.assertEqual(transport.call_count, before + (1 if should_call else 0))
                        if not should_call:
                            self.assertIn("reached its hourly limit", res.text)

                    victim = server.app.test_client()
                    victim.get("/home", environ_base={"REMOTE_ADDR": "203.0.113.5"})
                    with victim.session_transaction() as session:
                        vcsrf = session["csrf"]
                    vcreated = victim.post("/create", data={"csrf": vcsrf, "demo": "1"}, environ_base={"REMOTE_ADDR": "203.0.113.5"}).location.split("?")[0]
                    with closing(server.db()) as con:
                        vtrip = json.loads(con.execute("SELECT data FROM trips WHERE id=?", (vcreated.rsplit("/", 1)[1],)).fetchone()[0])
                    before = transport.call_count
                    vres = victim.post(
                        vcreated + "/discover",
                        data={"csrf": vcsrf, "stop": vtrip["stops"][1]["id"], "kind": "Food", "preferences": "lunch"},
                        environ_base={"REMOTE_ADDR": "203.0.113.5"},
                    )
                    self.assertEqual(transport.call_count, before + 1)
                    self.assertNotIn("reached its hourly limit", vres.text)

    def test_places_rejects_userinfo_and_oversized_provider_response(self):
        provider = {
            "places": [
                {"displayName": {"text": "Sneaky"}, "googleMapsUri": "https://evil.example@www.google.com/maps"},
                {"displayName": {"text": "Valid"}, "googleMapsUri": "https://www.google.com/maps/search/?api=1&query=ok"},
            ],
        }
        with patch.dict(os.environ, {"GOOGLE_PLACES_API_KEY": "example-secret"}):
            with patch("web.discovery.urlopen", return_value=io.StringIO(json.dumps(provider))):
                result = self.client.post(self.path, data=self.form)
            self.assertNotIn("Sneaky", result.text)
            self.assertIn("Valid", result.text)
            oversized = io.StringIO('{"places":' + (' ' * (300 * 1024)) + '[]}')
            with patch("web.discovery.urlopen", return_value=oversized):
                fallback = self.client.post(self.path, data=self.form)
            self.assertEqual(fallback.status_code, 200)

    def test_outsider_cannot_discover_places_for_another_trip(self):
        outsider = server.app.test_client()
        outsider.get("/home")
        with outsider.session_transaction() as session:
            outsider_csrf = session["csrf"]
        response = outsider.post(self.path, data={**self.form, "csrf": outsider_csrf})
        self.assertEqual(response.status_code, 404)

    def test_closed_trip_and_departed_member_cannot_save_discovered_places(self):
        trip_path = self.path.removesuffix("/discover")
        with closing(server.db()) as con:
            trip = json.loads(con.execute("SELECT data FROM trips").fetchone()[0])

        # Departed member sees read-only discovery results and gets 403 on save-place.
        guest = server.app.test_client()
        guest.get("/home")
        with guest.session_transaction() as session:
            guest_csrf = session["csrf"]
        joined = guest.post(f"/join/{trip['invite']}", data={"csrf": guest_csrf, "display": "Guest"})
        self.assertEqual(joined.status_code, 302)
        with closing(server.db()) as con:
            trip = json.loads(con.execute("SELECT data FROM trips").fetchone()[0])
        guest_id = next(m["id"] for m in trip["members"] if m["name"] == "Guest")
        self.client.post(trip_path + "/update", data={
            "csrf": self.csrf, "version": trip["version"], "tab": "Members",
            "action": "leave", "member": guest_id,
        })
        departed_discover = guest.post(self.path, data={**self.form, "csrf": guest_csrf})
        self.assertEqual(departed_discover.status_code, 200)
        self.assertNotIn("Save to ", departed_discover.text)
        self.assertNotIn('value="save-place"', departed_discover.text)
        with closing(server.db()) as con:
            version = json.loads(con.execute("SELECT data FROM trips").fetchone()[0])["version"]
        departed_save = guest.post(trip_path + "/update", data={
            "csrf": guest_csrf, "version": version, "tab": "Route",
            "action": "save-place", "stop": self.form["stop"], "place": "Hawa Mahal",
        })
        self.assertEqual(departed_save.status_code, 403)

        # Closed trip returns read-only discovery results for admin too and 403 on save-place.
        self.client.post(trip_path + "/update", data={
            "csrf": self.csrf, "version": version, "tab": "Settlement", "action": "close",
        })
        closed_discover = self.client.post(self.path, data=self.form)
        self.assertEqual(closed_discover.status_code, 200)
        self.assertNotIn("Save to ", closed_discover.text)
        self.assertNotIn('value="save-place"', closed_discover.text)
        closed_save = self.client.post(trip_path + "/update", data={
            "csrf": self.csrf, "version": version + 1, "tab": "Route",
            "action": "save-place", "stop": self.form["stop"], "place": "Hawa Mahal",
        })
        self.assertEqual(closed_save.status_code, 403)

    def test_invalid_stop_or_kind_returns_bad_request(self):
        bad_stop = self.client.post(self.path, data={**self.form, "stop": "unknown-stop"})
        self.assertEqual(bad_stop.status_code, 400)
        bad_kind = self.client.post(self.path, data={**self.form, "kind": "Nightlife"})
        self.assertEqual(bad_kind.status_code, 400)
