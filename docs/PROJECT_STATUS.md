# TripSplit Project Record

Updated December 7, 2026.

TripSplit runs locally with account registration, trip planning, and settlement. The homepage follows the supplied portfolio layout and offers regular password accounts and two public demo profiles. The Vercel entry point and PostgreSQL support are in place. The project has a GitHub remote. The earlier Vercel hostname returned `404 DEPLOYMENT_NOT_FOUND`. Vercel shows commit `4d59f05` as Ready and lists `trip-split-ntt13.vercel.app` as the production domain. A live HTTPS request to that domain reached Vercel and returned `500 FUNCTION_INVOCATION_FAILED`. A Vercel runtime screenshot shows an app import failure with frames at the PostgreSQL connection call during startup. The full runtime traceback shows Psycopg trying to resolve a pooler hostname with a leading `@`. A local parser check reproduced this with adjacent raw `@` characters in the URI and confirmed that encoding a password’s `@` as `%40` preserves the expected hostname. The [production site](https://trip-split-ntt13.vercel.app/) recovered. On December 8, 2026 both public demo profiles signed in and opened the same six sample trips. The [public repository](https://github.com/TheCogentNihit/TripSplit) and production portrait were accessible. New-account collaboration and simultaneous writes on the public deployment remain unverified.

The [hackathon brief](<../Resources/TripSplit_Problem_Statement (2).pdf>) defines the requirements. The [implementation plan](../IMPLEMENTATION_PLAN.md) records the original design and candidate work. This record tracks what shipped locally, the evidence for each claim, and the remaining work. Use it when assembling the final submission README.

## Implemented Features

| Area | Current behavior | Reference |
| --- | --- | --- |
| Trip setup | Create a trip with dates, currency, and a time zone. Start from scratch or use a Rajasthan, Sikkim, or Patna route template. Both demo accounts share the original Rajasthan trip and five additional itineraries from IIT Patna. A fresh copy of the original demo is available from My trips. | [Trip defaults and original demo](../web/domain.py), [IIT Patna fixtures](../web/demo_trips.py), [templates](../web/travel_data.py) |
| Group collaboration | Anyone with an invite can create an account and confirm membership in a regular trip. Travelers can leave and rejoin on a valid invite. An admin transfers the role to an active member when leaving. Participation periods control expense eligibility and preserve earlier shares. Invites are created with the trip and expire after seven days. Opening Members as an active member of an open trip replaces an expired invite. Members see shared changes on refresh, and stale edits receive a conflict message. | [Trip routes and membership](../web/app.py), [account tests](../tests/test_accounts.py), [collaboration tests](../tests/test_trips.py) |
| Route planning | Add, edit, insert, reorder, or remove stops. Store arrival, departure, notes, coordinates, and travel modes. Preserve travel modes on adjacent stops that remain together. | [Route updates](../web/app.py#L244), [trip views](../web/templates/trip.html) |
| Expenses and balances | Record a payer, category, date, and optional stop. Split equally or by exact amounts among selected members. Presets fill in common expense fields. Fixed costs, late joiners, early departures, and admin overrides are supported. | [Accounting rules](../web/domain.py), [accounting tests](../tests/test_trips.py) |
| Settlement | Show trip totals, member shares and net balances, category totals, and daily spending. Closing the trip locks the ledger. The algorithm settles exact opposite pairs first and finds a minimum for up to 18 remaining balances. Larger unmatched groups get a deterministic plan marked as potentially longer than the minimum. | [Settlement algorithm](../web/domain.py), [settlement view](../web/templates/trip.html) |
| Map and memories | Plot stops, spending, and memory pins alongside route guide recommendations, saved places, and the latest Discover results. Hover or focus a pin to preview its details and available photo. Filter recommendations by type and distinguish place pins from area pins. **Locate me** keeps the viewer's position on the device. | [Map code](../public/static/map.js), [recommendation layer](../public/static/map-recommendations.js), [asset credits](../public/static/assets/CREDITS.md) |
| Discover | A typed destination can override the selected stop. Render descriptions and visit tips on the page, with optional Maps links. Curated guides stay available when Gemini is unavailable or capped. Gemini can supply labeled suggestions for destinations without a curated guide. Google Places is optional. | [Discovery logic](../web/discovery.py), [result view](../web/templates/ideas.html), [discovery tests](../tests/test_discovery.py) |
| Interface | The project name appears in the upper-left corner opposite the portrait menu. The homepage uses the portfolio’s four morphing layouts, hover cursor, and tile reveal. Shapes open Route, Expenses, Map, Discover, Memories, and Settlement. The menu offers a pause control and the page honors reduced motion. | [Homepage](../web/templates/home.html), [homepage screenshot](home.png), [trip overview screenshot](overview.png) |
| Accounts and security | Travelers can create a username and password and sign in on another device. Aman and Riya retain their public demo credentials and roles. The server stores salted password hashes, rotates sessions, enforces membership and admin permissions, and rate-limits registration, sign-in, public writes, and live discovery. | [Account code](../web/accounts.py), [security review](../security_best_practices_report.md) |
| Hosting | Flask and Jinja serve the app. SQLite is the local default. Hosted mode requires PostgreSQL over TLS, a stable signing key, and exact trusted hosts. The Supabase guide uses the transaction pooler for Flask's server-side connection. Vercel serves assets from `public/static/`. | [Vercel configuration](../vercel.json), [Supabase setup](../README.md#use-supabase-for-postgresql), [hosting instructions](../README.md#deploy-to-vercel) |

## Customize the homepage

Open the top-right menu and choose **Change profile image** to pick a JPG, PNG, or WebP up to 8 MB. The browser crops the image into a square and saves it locally. That choice applies to this browser on this site. **Reset profile image** restores the supplied black-and-white portrait. The default asset was verified locally through Flask. [Default portrait](../public/static/assets/profile-portrait.webp) [Profile image controls](../public/static/profile-image.js)

To change the site's defaults, edit the public `SITE` settings in one file and restart Flask locally or redeploy. [Site settings](../web/site_config.py)

| Setting | What it changes |
| --- | --- |
| `name` and `initials` | The project name on the homepage, sign-in, and workspace views, and the initials in the guest workspace menu |
| `description` and `caption` | Page metadata and the short text below the animated shapes |
| `logo` and `favicon` | The portrait menu artwork and browser icon. Use paths relative to `public/static/`. |
| `autoplay` and `frame_interval_ms` | Whether the shapes animate on load and the interval between layouts in milliseconds. Visitors can play or pause from the menu. |
| `tiles` | Each entry contains a shape, a trip tab, and its homepage label. Use an existing tab name in the middle position. The label also supplies the hover initial. |

## Decisions Worth Carrying Into the README

- The portfolio layout and animations are reused with permission. The texts and interactions lead to TripSplit. Keep the reference and asset credits in the submission.
- Gemini runs through a server-side API. The local model and its runtime were removed. The ledger and settlement calculations use deterministic code in integer minor units.
- The two public accounts are intended for sample data. Guests can join invited demos from the same browser. Regular trips use independent accounts so membership can be reopened on another device.
- Local SQLite and hosted PostgreSQL are separate stores. The first successful demo sign-in seeds the six shared demo trips. Existing installations add missing demos on startup while preserving trip IDs, account memberships, and edits.

## Verification Record

| Check | Result and scope |
| --- | --- |
| Automated suite | The baseline 33 tests passed on December 8, 2026. The expanded suite and browser checks are recorded below. Coverage includes unique password accounts, invite signup, cross-device sign-in, departure and rejoin dates, historical shares, admin transfer, concurrent edits, and the large-group settlement regression. Run `.venv/bin/python -m unittest discover -s tests -v` to refresh the result. |
| Local browser | Playwright checked all four home animation states, hover pause, tile reveal, six tool destinations, desktop and mobile sign-in to the same trip, reduced motion, and the form with JavaScript disabled. Earlier checks covered the map with simulated GPS and the Discover edit flow. |
| Independent accounts browser | Four password accounts joined the same newly created trip in separate browser contexts. Invite signup, leaving and rejoining, and reopening the trip in a fresh browser all passed. The demo still showed ₹12,600, and all Settlement columns and navigation tabs fit at 320 px. |
| IIT Patna demo browser | Aman and Riya saw the same five new trip IDs. In a mobile viewport each trip rendered every route marker, its memory pins, the expected settlement total, and the default destination's food guide with provider keys unset. |
| Map recommendations browser | Playwright checked place pins, area labels, category filters, layer toggling, and the mobile layout. A Sikkim search from the Rajasthan trip opened the Sikkim pins on the same map. The latest results stayed available after refresh. |
| Map photo previews | Playwright verified the Hawa Mahal hover and keyboard previews, Jaipur's spending tooltip and disclosure, and an accessible photo popup in a simulated phone viewport. Every IIT Patna demo had at least one photographed recommendation. The automated suite checked local image serving and photo attribution data. |
| Homepage customization | Playwright checked the title opposite the menu at desktop width and a long custom name at 320 px. A local test configuration verified the caption, logo, frame interval, and manual playback with autoplay off. The renamed Route tile still opened Route after sign-in. |
| Profile image | Playwright opened the native file chooser on the local homepage and verified the image displayed. Desktop and simulated mobile checks covered crop, reload persistence, tab synchronization, browser isolation, invalid files, and reset. Changing the image made no server writes. |
| Homepage caption | Increased the caption font size to 14 px on desktop and 13 px on mobile. Browser checks at widths from 320 to 1440 px confirmed that the caption fits without overlapping the sign-in link. Refreshed the [homepage screenshot](home.png). |
| Live Gemini | Previously confirmed recommendations render in the browser and a new destination without guide entries returns generated suggestions. The Patna-to-Sikkim regression has automated coverage. |
| PostgreSQL and hosted mode | Local Vercel-mode smoke tests used PostgreSQL 16 over TLS. Two concurrent demo sign-ins seeded exactly six trips. Three concurrent regular registrations persisted separate password accounts with Secure, host-only cookies. No public deployment was used. |
| Final public smoke check | Signed in as Aman and Riya in separate sessions with Secure cookies. Both opened Route, Expenses, Members, Map, Discover, and Settlement on the same Rajasthan trip. The settlement displayed ₹12,600 total, Neha’s ₹300 share, and three transfers. At 320 px, navigation and settlement columns fit, with some midword and amount wrapping. The Hawa Mahal map popup displayed a photo. A live Sikkim query from the Rajasthan workspace returned five in-page cards, an AI suggestions heading, and a map action. Google Places output was not independently verified. |
| Dependencies | The Python requirements scan reported no known vulnerabilities at the time of review. The [security report](../security_best_practices_report.md) records the scope and remaining hosting checks. |
| Security audit (`security-audit` skill) | On December 8, 2026 a `standard`-profile 6-phase audit at commit `8356909` ran offline in `bwrap` (`--unshare-net --clearenv`, `.env`/`instance` masked, 10/10 coverage units closed across 2 waves + critics, Phase 3 & Phase 5 independent verifiers, validators passing). Found 3 confirmed issues (`reserve_discovery` single-IP anonymous quota bypass [medium], `domain.instant` non-UTC `OverflowError` crash [medium], `switch_guest` unrevoked `access` row [low]) and 1 `needs_validation` lead (live Vercel `DATABASE_URL` `sslmode=require` certificate verification). Report artifacts saved outside the repository in `~/security-audit-skill/TripSplit/run-1/`. |
| Security remediations | Implemented all three confirmed fixes and non-UI backend/deployment hardening without changing website UI or user flows: IP-scoped HMAC quota in `reserve_discovery` ([security.py](../web/security.py#L87-L92), [app.py](../web/app.py)), round-trip `ZoneInfo` validation in `domain.instant` ([domain.py](../web/domain.py#L37-L44)), server-side `access` deletion in `switch_guest` ([app.py](../web/app.py)), explicit `DEBUG`/`PROPAGATE_EXCEPTIONS` off, `14`-day `PERMANENT_SESSION_LIFETIME`, hosted/empty `TRUSTED_HOSTS` guards, invite check before `guest-pin` quota, CSV `\t`/`\r` formula prefixing, bounded upstream JSON reads and strict `googleMapsUri` validation ([discovery.py](../web/discovery.py)), normalized `/join/` log redaction, and `.playwright-cli` / `/sw.js` `nosniff` rules ([vercel.json](../vercel.json), [.vercelignore](../.vercelignore)). All 43 tests (38 baseline + 5 new regression tests) passed locally via `.venv/bin/python -m unittest discover -s tests -v` on December 8, 2026. |

### Rajasthan Demo Evidence

1. Sign in as Aman on the homepage. The route starts at Delhi and passes through Jaipur and Pushkar to Udaipur.
2. Sign in as Riya in a second browser profile and insert Ajmer between Jaipur and Pushkar. Refresh in the original profile to see it.
3. Review the seeded expenses. The hotel costs ₹9,000, dinner ₹2,400, and the scooter rental ₹1,200. Neha shares the scooter rental and owes ₹300.
4. Open **Map**. Jaipur shows ₹11,400 and Pushkar shows ₹1,200. Open the Jaipur memory pin.
5. Review settlement in the shared trip. To test closing a trip, use **My trips → New demo copy** and close that copy as admin. The total is ₹12,600. Riya pays Aman ₹1,700, Karan pays Aman ₹2,900, and Neha pays Aman ₹300.

## IIT Patna demo trips

Sign in as Aman or Riya and choose **All trips**, or **My trips** from the top-right menu on mobile. Open the **IIT Patna demo trips** section. Each route starts at IIT Patna in Bihta and connects through Patna. Both profiles can open the same trips. Each trip includes timed stops, transport modes, mapped spending, a shared ledger, memories, saved places, and a destination guide that works with provider keys unset. Travel times, costs, and journal entries are fictional demo data. [Demo data](../web/demo_trips.py) · [Seed logic](../web/accounts.py) · [IIT Patna campus reference](https://www.iitp.ac.in/images/pdf/IIT_Patna_Annual_Report%202015_16_English.pdf#page=132)

| Trip | Stops after Patna | Seeded spending | Demo highlights |
| --- | --- | ---: | --- |
| Sikkim Hill Circuit | Siliguri, Gangtok, Ravangla, Pelling | ₹21,570 | Show Gangtok's expenses by stop, then open the Buddha Park memory. [Sikkim Tourism](https://www.sikkimtourism.gov.in/about/sikkim) |
| Arunachal Monastery Trail | Guwahati, Bomdila, Dirang, Tawang | ₹33,080 | Compare Neha's late join with the train expense that predates it. The sample also has an unassigned expense. [Tawang District tourism](https://tawang.nic.in/tourism/) |
| Rajasthan Forts & Desert | Jaipur, Jodhpur, Jaisalmer | ₹30,480 | Show the exact split for the Jaipur lunch and the memories at the forts and dunes. [Jodhpur Tourism](https://www.tourism.rajasthan.gov.in/jodhpur.html) · [Jaisalmer Tourism](https://www.tourism.rajasthan.gov.in/jaisalmer.html) |
| Odisha Coastal Triangle | Bhubaneswar, Konark, Puri | ₹19,840 | Open Settlement to see final transfers in a closed ledger. [Odisha Tourism](https://odishatourism.gov.in/en/east-odisha) |
| Varanasi & Sarnath Weekend | Varanasi, Sarnath, Ramnagar | ₹11,760 | Check Neha's early departure in Members and the three-person splits afterwards. [Varanasi District tourism](https://varanasi.nic.in/adventures/) |

## Map recommendations

Open **Map** to see the route's curated guide and saved places. Choose **Food**, **Sights**, **Activities**, or **Saved** to filter the list and pins. Use **Show pin** to focus a place, **Fit route** to return to the trip overview, or the map layers control to hide recommendations while inspecting expenses and memories. [Map interface](../web/templates/trip.html), [recommendation filters and pins](../public/static/map-recommendations.js)

Hover over a pin or tab to it to preview the place. Recommendation pins show the guide description and location label. Route stops show the spending total and memory count. Tap or click a recommendation for its full details, or tap a route stop to open its spending details. Eleven credited, locally bundled WebP thumbnails cover selected places across all five IIT Patna demo trips. A place without a sourced photo shows its available details. [Photo mapping](../web/place_photos.py), [original photos and licenses](../public/static/assets/CREDITS.md#map-preview-photographs)

Choose **Show recommendations on trip map** from Discover results to include the latest search, even for a destination outside the trip. The latest search results live in the current browser tab, scoped to the trip and membership. Saving a place adds it to the shared trip. Landmarks and venues with sourced coordinates get place pins. A recommendation with only a known stop or city uses a labeled area pin. Places without a known location stay in the list with an external Maps search. Google Places API listings use their Google Maps links in Discover, in line with the provider's display rules. [Location logic](../web/map_recommendations.py), [curated guide](../web/travel_data.py), [Hawa Mahal coordinates](https://en.wikipedia.org/wiki/Hawa_Mahal), [LMB Hotel coordinates](https://en.wikipedia.org/wiki/LMB_Hotel), [Google Places display rules](https://developers.google.com/maps/documentation/places/web-service/policies)

## Map improvement proposals

A local Playwright check at a 390 px viewport confirmed that the seeded map shows four stops, one memory pin, and the expected Jaipur and Pushkar totals. Tapping Jaipur opened the details below the map. Simulated GPS displayed 40 m accuracy and stopped when requested. The current route line connects the known stop coordinates, and spending and memories are grouped by stop. [Map view](../web/templates/trip.html), [map interactions](../public/static/map.js)

| Order | Proposed work | How to verify it |
| --- | --- | --- |
| 1 | Keep the map visible while selecting a stop. Use a side panel on desktop and a bottom drawer on mobile, with a synced stop list, category breakdown, memories, and quick actions. Add date and category filters, a whole-route reset, and an unassigned-expense row. | Select Jaipur on a narrow viewport and inspect its ₹11,400 without leaving the map. The filtered pins, list, and ledger totals agree, including archived stops and unassigned spending. |
| 2 | Let travelers tap to place a stop, expense, or memory pin. Make exact positions optional and preserve the linked stop for accounting. Use the device's position to suggest the nearest stop when accuracy supports it, and ask the traveler to confirm the match. Add recenter and follow controls. | Test denied permission, poor accuracy, and a user correcting the suggestion. Moving a pin leaves the saved split and the assigned stop intact. |
| 3 | Show travel mode on each leg. Start with a directions link, then add provider-backed roads and estimated times for modes the provider supports. Use labeled schematic lines for train, flight, or provider outages. Preserve the bundled atlas when street tiles fail. | The demo's train leg is labeled as train and never drawn as a driving route. The trip pins and amounts remain visible when routing or tiles fail. |
| 4 | Extend the existing recommendation layer with optional stop budgets and a day-by-day trip recap from ledger and memory data. | A trip recap reconciles with the shared ledger. |

Leaflet supports the first two stages with the current renderer and layers. For a future vector basemap, OpenFreeMap provides a Leaflet integration through MapLibre. The standard OpenStreetMap tile server supports interactive viewing and excludes offline prefetch. Google Places API results shown on a map follow Google's basemap requirements. [Leaflet reference](https://leafletjs.com/reference-1.9.4.html), [OpenFreeMap integration](https://openfreemap.org/quick_start/), [OpenStreetMap tile policy](https://operations.osmfoundation.org/policies/tiles/), [Google Places display rules](https://developers.google.com/maps/documentation/places/web-service/policies)

## Evaluator checklist

The brief lists mandatory requirements and hidden cases. It does not publish numerical weights. Use the checks below to show which requirements TripSplit satisfies. [Hackathon brief](<../Resources/TripSplit_Problem_Statement (2).pdf>)

| Brief section | Reproducible check | Expected result |
| --- | --- | --- |
| 4.1 Trip and group management | Create a regular trip, copy its invite from **Members**, and join using two independent accounts in separate browsers. Leave as a member, then rejoin through the current invite. | Three distinct members see the same trip. Admin permissions apply. The returning member keeps their earlier balance. |
| 4.2 Multi-stop planning | Insert Ajmer between Jaipur and Pushkar. Set arrival, departure, notes, and change a travel mode. Refresh in a second browser. | The route order, duration, notes, and travel mode match in both browsers. |
| 4.3 Expense tracking and 5 edge cases | Use the Rajasthan fixture to check an advance hotel booking, a subset split, and Neha's late arrival. Try an equal split of ₹100 among three selected people. Try exact shares totaling more or less than the expense. | Earlier costs exclude the late joiner by default. ₹100 divides into ₹33.34, ₹33.33, and ₹33.33. An incorrect exact total is rejected. |
| 4.4 Running balances and 4.5 settlement | Review the original Rajasthan fixture or close a fresh demo copy. Use the closed Odisha fixture for an already completed ledger. | Rajasthan shows ₹12,600 total, Neha's ₹300 share, three transfers, and category and daily charts. The closed trip rejects writes. |
| 5 Concurrent changes | Save edits from two browser sessions that loaded the same version. | One update is saved. The stale session sees a conflict and cannot overwrite it. |
| 4.6 Frontend | Run the walkthrough at desktop width and at 320–390 px. | All section links and settlement columns are visible. Expense shortcuts and validation work on mobile. |
| 4.7 Deployment and 8 deliverables | Submit the public HTTPS URL and project GitHub URL. Repeat the account, invite, and settlement flow on that public URL. | The public homepage and GitHub repository were reachable without an account. Both demo profiles and settlement passed on production. Fresh accounts and invite writes were verified locally. |
| 6 Extras | Open the IIT Patna demos, use **Discover**, show a recommendation pin, and inspect one spending or memory pin. | The deployed map, photographed popup, and Sikkim Discover result were verified. Google Places output was not independently verified. |

### Independent mock evaluation

On December 8, 2026 an independent agent scored TripSplit **93/100** against the supplied brief using its own weights. Deductions covered stale forms requiring re-entry, the bounded large-group settlement algorithm, mobile wrapping and demo login latency, and limited verification of external extras. In a local example with 18 unmatched balances, the fallback returned 16 transfers and a construction with 12 transfers existed. The original brief publishes no numerical weights. [Hackathon brief](<../Resources/TripSplit_Problem_Statement (2).pdf>) · [Settlement code](../web/domain.py)

## Feature comparison update

The comparison used the public reference repository’s README and file tree at commit `5059bc9`. TripSplit keeps its own Flask stack, animated homepage, interactive map, and Gemini discovery. [Reference repository](https://github.com/BanothSidharth/tripsplit-h2s)

| Reference workflow | TripSplit implementation |
| --- | --- |
| Isolated demo and exit | **Try a demo trip** in the portrait menu makes a separate Rajasthan ledger. The banner offers **Create a real trip**. The existing Aman and Riya shareable fixtures remain available. |
| Link, join code, and QR | **Invite travelers** opens **Members** with the automatically generated join code, copy buttons, and a QR visible on arrival. The page renders the QR from the same link shown in the copy field. New invites use 12 characters and accept separators and case differences. Old 24-character invites work through the same flow. Rotation invalidates all three forms. QR generation stays within TripSplit. |
| PIN access and switching | A six-digit guest PIN can reopen the same member seat on another device when the invite is valid. Regular trips opt in through Trip settings. Guest PINs use keyed scrypt hashes and bounded attempts. Account switching still supports regular passwords. |
| Expense details and attendance | Edit and remove expenses with author or admin permission while the trip is open. Add notes, allocate equal or exact shares, or use integer weights. An optional automatic equal audience accounts for later membership changes. Selected expenses preserve allocations and keep admin overrides visible. |
| Balances and member controls | Open **Members** to see running paid, share, and net amounts. Edit the display name and UPI ID. Admins can schedule departures or deactivate a member. Historical balances survive departure. |
| Updates and activity | Poll for the trip version every five seconds in visible tabs. Summary views can refresh automatically; editing views show a refresh prompt. The transaction and version guard remain authoritative. The activity timeline records the latest 200 relevant changes. |
| Settlement, charts, and actions | Export CSV, copy a settlement plan, and open INR payment intents with the recipient and amount filled in. UPI links are shown to the payer. Animated category donut and existing category and day bars remain readable with reduced motion. The exact solver now handles 18 unmatched balances. |
| Theme and install | The theme is set before page paint and stored per browser. The installable shell uses a web manifest, icons, and a static offline screen. Private trip responses are network-only. The mobile layout has a persistent add-expense action. |

The implementation adds a QR dependency and uses the existing trip document and database adapter. [Routes and permissions](../web/app.py) · [Ledger and settlement](../web/domain.py) · [Workspace JS](../public/static/site.js) · [Service worker](../public/sw.js) · [Reviewer walkthrough](../README.md)

**Local verification.** All 38 automated tests passed locally. Coverage includes the invite and PIN round trip, payer-specific UPI links, private CSV and sync access, proportional rounding, automatic attendance, and the 18-balance settlement regression. In two browser contexts, a guest joined by code, saved weighted and automatic expenses, and appeared in the activity feed. The first browser refreshed its settlement total automatically. Expense edits and removal persisted. At 320 px the settlement had no horizontal overflow and the rendered QR decoded to the exact invite URL. The browser preserved dark mode on reload and showed the offline screen with the network disabled.

**Invite follow-up.** All 44 tests passed locally, including concurrent renewal and replacement of an expired invite. At 320 px, opening Invite travelers showed the generated code and QR together, and the rendered QR decoded to the URL shown in the invite field. [Account tests](../tests/test_accounts.py) · [Members template](../web/templates/trip.html)

**Live status.** On December 8, 2026, the production homepage and join-code page returned HTTP 200. The existing live Rajasthan Members page showed a generated code, and its QR endpoint returned an SVG. Automatic renewal and the directly visible QR were verified locally and are pending production deployment.

## Remaining Work

| Work | Evidence to capture |
| --- | --- |
| Publish the invite follow-up | Deploy automatic renewal and direct QR visibility, then verify the updated Members page on Vercel. See the [hosting instructions](../README.md#deploy-to-vercel). |
| Verify the public deployment | Repeat regular account registration, invite redemption, concurrent writes, and closure on a dedicated production test trip if needed. Both demo sign-ins, same-trip access, and Secure cookies were verified. Also confirm Vercel `DATABASE_URL` uses certificate-verified TLS (`verify-full`/`verify-ca`) rather than unverified `sslmode=require`, and review remaining optional items in [security remediation tasks](SECURITY_REMEDIATION_TASKS.md). |
| Prepare the submission | The README links the supplied 1:37 walkthrough at the top and places all five supplied screenshots alongside the related features. The video is a playable H.264 MP4 with the invite code and link masked. Verified that all six media files resolve locally. [README video and screenshots](../README.md#video-demo) |

Local Git staging ignores this workspace’s VS Code settings and generated index database. The README media remains part of the repository. [Git ignore rules](../.gitignore)

The implementation plan lists ideas for later, including stop budgets, photo memories, a shareable trip recap, and temporary group location sharing. Carry any of these into submission materials once they are implemented and verified. [Ideas and scope](../IMPLEMENTATION_PLAN.md#additional-features-worth-building)
