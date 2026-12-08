"""WCAG 2.1 AA markup, semantic landmarks, live-region, and offline PWA asset checks."""

from contextlib import ExitStack, closing
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

from web import app as server


class _MarkupInspector(HTMLParser):
    """Collect semantic landmarks, labels, ARIA attributes, and media metadata from HTML."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.h1_count = 0
        self.ids = set()
        self.labels_for = []
        self.described_by = []
        self.skip_links = []
        self.main_elements = []
        self.header_count = 0
        self.nav_count = 0
        self.aria_current_page = []
        self.live_regions = []
        self.roles = []
        self.images = []
        self.captions = 0
        self.th_scopes = []
        self.meters = []
        self.canvases = []
        self.elements_by_id = {}

    def handle_starttag(self, tag, attrs):
        attr = dict(attrs)
        if "id" in attr:
            self.ids.add(attr["id"])
            self.elements_by_id[attr["id"]] = attr
        if tag == "h1":
            self.h1_count += 1
        elif tag == "header":
            self.header_count += 1
        elif tag == "nav":
            self.nav_count += 1
        elif tag == "main":
            self.main_elements.append(attr)
        elif tag == "a" and "skip-link" in attr.get("class", "").split():
            self.skip_links.append(attr)
        elif tag == "label" and "for" in attr:
            self.labels_for.append(attr["for"])
        elif tag == "img":
            self.images.append(attr)
        elif tag == "caption":
            self.captions += 1
        elif tag == "th" and "scope" in attr:
            self.th_scopes.append(attr["scope"])
        elif tag == "meter":
            self.meters.append(attr)
        elif tag == "canvas":
            self.canvases.append(attr)

        if attr.get("aria-current") == "page":
            self.aria_current_page.append((tag, attr))
        if "aria-describedby" in attr:
            self.described_by.extend(attr["aria-describedby"].split())
        if "aria-live" in attr:
            self.live_regions.append((tag, attr["aria-live"]))
        if "role" in attr:
            self.roles.append((tag, attr["role"]))


class AccessibilityAndPWATests(unittest.TestCase):
    """Verify semantic landmarks, form labels, live announcements, and offline PWA assets."""

    def setUp(self):
        contexts = ExitStack()
        self.addCleanup(contexts.close)
        state = Path(contexts.enter_context(tempfile.TemporaryDirectory()))
        contexts.enter_context(patch.object(server, "state", state))
        server.init_db()
        self.client = server.app.test_client()

    @staticmethod
    def parse(html_text):
        inspector = _MarkupInspector()
        inspector.feed(html_text)
        inspector.close()
        return inspector

    def csrf(self, client=None):
        target = client or self.client
        target.get("/home")
        with target.session_transaction() as session:
            return session["csrf"]

    def register(self, client, username):
        password = f"accessible password {username}"
        res = client.post("/auth/register", data={
            "csrf": self.csrf(client), "username": username, "display": username.capitalize(),
            "password": password, "confirm": password,
        })
        self.assertEqual(res.status_code, 302)
        return self.csrf(client)

    def assert_page_landmarks(self, html_text, *, label_context=""):
        page = self.parse(html_text)
        self.assertEqual(page.h1_count, 1, f"Expected single <h1> {label_context}")
        self.assertGreaterEqual(page.header_count, 1, f"Missing <header> {label_context}")
        self.assertGreaterEqual(page.nav_count, 1, f"Missing <nav> {label_context}")
        self.assertTrue(
            any(link.get("href") == "#main-content" for link in page.skip_links),
            f"Missing skip-link to #main-content {label_context}",
        )
        self.assertTrue(
            any(m.get("id") == "main-content" and m.get("tabindex") == "-1" for m in page.main_elements),
            f"Missing <main id='main-content' tabindex='-1'> {label_context}",
        )
        for target_id in page.labels_for:
            self.assertIn(target_id, page.ids, f"Orphaned <label for='{target_id}'> {label_context}")
        for ref_id in page.described_by:
            self.assertIn(ref_id, page.ids, f"Broken aria-describedby='{ref_id}' {label_context}")
        return page

    def test_public_pages_landmarks_labels_and_errors(self):
        # Home page landmarks and status live regions.
        home = self.client.get("/")
        self.assertEqual(home.status_code, 200)
        home_page = self.assert_page_landmarks(home.text, label_context="on /")
        self.assertIn(("p", "status"), home_page.roles)

        # Failed sign-in links input error via aria-describedby="login-error" and role="alert".
        bad_login = self.client.post("/auth/login", data={
            "csrf": self.csrf(), "username": "nobody", "password": "wrong-password",
        })
        self.assertEqual(bad_login.status_code, 401)
        login_page = self.assert_page_landmarks(bad_login.text, label_context="on failed /auth/login")
        self.assertIn("login-error", login_page.described_by)
        self.assertIn(("p", "alert"), login_page.roles)

        # Join by code GET and invalid POST error association.
        join_get = self.client.get("/join")
        self.assertEqual(join_get.status_code, 200)
        self.assert_page_landmarks(join_get.text, label_context="on GET /join")

        join_bad = self.client.post("/join", data={"csrf": self.csrf(), "code": "!"})
        self.assertEqual(join_bad.status_code, 400)
        join_bad_page = self.assert_page_landmarks(join_bad.text, label_context="on invalid POST /join")
        self.assertIn("join-code-error", join_bad_page.described_by)
        self.assertIn(("p", "alert"), join_bad_page.roles)

        # Library page as guest and as signed-in account (with template-summary live region).
        trips_guest = self.client.get("/trips")
        self.assertEqual(trips_guest.status_code, 200)
        self.assert_page_landmarks(trips_guest.text, label_context="on guest /trips")

        signed = server.app.test_client()
        self.register(signed, "a11yuser")
        trips_signed = signed.get("/trips")
        self.assertEqual(trips_signed.status_code, 200)
        trips_page = self.assert_page_landmarks(trips_signed.text, label_context="on signed-in /trips")
        self.assertIn("template-summary", trips_page.described_by)
        self.assertIn(("p", "polite"), trips_page.live_regions)

        # Join invite page with guest seats exposes pin-help-new and pin-help-return hints.
        demo_res = self.client.post("/create", data={"csrf": self.csrf(), "demo": "1"})
        trip_id = demo_res.location.split("?")[0].rsplit("/", 1)[1]
        with closing(server.db()) as con:
            invite = json.loads(con.execute("SELECT data FROM trips WHERE id=?", (trip_id,)).fetchone()[0])["invite"]
        guest_viewer = server.app.test_client()
        join_invite = guest_viewer.get(f"/join/{invite}")
        self.assertEqual(join_invite.status_code, 200)
        join_page = self.assert_page_landmarks(join_invite.text, label_context="on /join/<code>")
        self.assertIn("pin-help-new", join_page.described_by)
        self.assertIn("pin-help-return", join_page.described_by)

    def test_workspace_tabs_and_discovery_accessibility(self):
        res = self.client.post("/create", data={"csrf": self.csrf(), "demo": "1"})
        trip_path = res.location.split("?")[0]
        trip_id = trip_path.rsplit("/", 1)[1]
        with closing(server.db()) as con:
            trip = json.loads(con.execute("SELECT data FROM trips WHERE id=?", (trip_id,)).fetchone()[0])

        for tab_name in server.TABS:
            with self.subTest(tab=tab_name):
                page_res = self.client.get(f"{trip_path}?tab={tab_name}")
                self.assertEqual(page_res.status_code, 200)
                page = self.assert_page_landmarks(page_res.text, label_context=f"on tab={tab_name}")
                self.assertEqual(len(page.aria_current_page), 1)
                self.assertIn(f"tab={tab_name}", page.aria_current_page[0][1].get("href", ""))
                self.assertIn(("span", "polite"), page.live_regions)
                self.assertIn(("p", "status"), page.roles)

                if tab_name in {"Overview", "Map", "Members"}:
                    self.assertTrue(page.images)
                    for img in page.images:
                        self.assertTrue(img.get("alt", "").strip(), f"Empty alt on {tab_name}: {img}")

                if tab_name == "Expenses":
                    self.assertIn(("output", "polite"), page.live_regions)

                if tab_name == "Discover":
                    self.assertIn("discover-prefs-help", page.described_by)

                if tab_name == "Members":
                    guest_member_help = [ref for ref in page.described_by if ref.startswith("member-pin-help-")]
                    self.assertTrue(guest_member_help)

                if tab_name == "Settlement":
                    self.assertEqual(page.captions, 1)
                    self.assertIn("col", page.th_scopes)
                    self.assertIn("row", page.th_scopes)
                    self.assertTrue(page.meters)
                    self.assertTrue(all(m.get("aria-label", "").strip() for m in page.meters))
                    self.assertTrue(any(
                        "category-donut" in c.get("class", "") and c.get("aria-hidden") == "true"
                        for c in page.canvases
                    ))
                    self.assertIn("settlement-copy", page.elements_by_id)
                    self.assertEqual(page.elements_by_id["settlement-copy"].get("tabindex"), "-1")

        # POST /trip/<tid>/discover page landmarks and explicit labels.
        discover_res = self.client.post(f"{trip_path}/discover", data={
            "csrf": self.csrf(), "stop": trip["stops"][1]["id"], "kind": "Food", "preferences": "lunch",
        })
        self.assertEqual(discover_res.status_code, 200)
        self.assert_page_landmarks(discover_res.text, label_context="on POST /discover")

    def test_pwa_and_static_accessibility_assets(self):
        with self.client.get("/sw.js") as sw:
            self.assertEqual(sw.status_code, 200)

        with self.client.get("/static/manifest.webmanifest") as manifest:
            self.assertEqual(manifest.status_code, 200)
            manifest_data = json.loads(manifest.text)
            self.assertEqual(manifest_data["name"], "TripSplit")
            self.assertEqual(manifest_data["start_url"], "/")
            self.assertTrue(manifest_data["icons"])

        with self.client.get("/static/offline.html") as offline:
            self.assertEqual(offline.status_code, 200)
            self.assertIn('id="main-content"', offline.text)

        css_contents = {}
        for filename in ("site.css", "workspace.css", "home.css", "library.css"):
            with self.client.get(f"/static/{filename}") as res:
                self.assertEqual(res.status_code, 200, f"Failed to load /static/{filename}")
                css_contents[filename] = res.text
                self.assertIn(":focus-visible", res.text, f"Missing :focus-visible in {filename}")
                self.assertIn("prefers-reduced-motion", res.text, f"Missing prefers-reduced-motion in {filename}")

        for filename in ("home.css", "workspace.css"):
            self.assertIn(".skip-link", css_contents[filename], f"Missing .skip-link in {filename}")
        for filename in ("workspace.css", "library.css"):
            self.assertRegex(
                css_contents[filename],
                r"@media\s*\(\s*max-width:\s*560px\s*\)",
                f"Missing mobile 560px breakpoint in {filename}",
            )

        for js_file in ("site.js", "home.js", "map.js", "map-recommendations.js"):
            with self.client.get(f"/static/{js_file}") as res:
                self.assertEqual(res.status_code, 200, f"Failed to load /static/{js_file}")
