# TripSplit

TripSplit is a collaborative trip planner. The homepage uses the four morphing layouts of the [portfolio reference](https://github.com/mantrakhandelwaljee-lgtm/personal-portfolio) with permission. Its shapes open TripSplit tools for route planning, expenses, the map, discovery, memories, and settlement.

## Run locally

From the project root, run the following commands on a machine with Python 3.10 or newer.

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m web.app
```

Open [TripSplit on localhost](http://localhost:8000) and choose **Sign in** or select a shape to open a specific tool.

The project name, homepage copy, artwork, tile labels, and animation defaults are editable in one file. [Homepage customization](docs/PROJECT_STATUS.md#customize-the-homepage)

For AI suggestions, set `GEMINI_API_KEY` in the ignored `.env` file beside this README or in the server environment before starting Flask. Set `GEMINI_MODEL` to use a different Gemini model that supports JSON Schema responses. The server keeps the credentials and asks Gemini to select a search category and, where available, a curated venue. With the key unset or the service unavailable, Discover keeps the guide entries and Maps search available. Set `GOOGLE_PLACES_API_KEY` separately to display live place results. [Gemini API keys](https://ai.google.dev/gemini-api/docs/api-key)

## Demo sign-in

Choose **Use Aman** or **Use Riya** to fill in the public demo credentials shown on the form, then select **Sign in**. Open a different browser profile or a private window to use the second account. Aman is the trip admin and Riya is a member. Both accounts share the original Rajasthan trip and five additional IIT Patna itineraries. Open **My trips** from the top-right menu and find **IIT Patna demo trips**. Shared edits appear in both browsers after refresh. **My trips → New demo copy** starts a fresh copy of the original Rajasthan ledger. [Demo itineraries and walkthrough](docs/PROJECT_STATUS.md#iit-patna-demo-trips)

These are public sample profiles. Use sample names and expenses in trips created under them. Sign-in requires no provider configuration. Invites expire after seven days and can be replaced by the trip admin. A signed-in browser session lasts up to 14 days, and **Sign out** revokes it on the server.

## Create an account and invite travelers

Choose **Create account** on the sign-in screen. Use your username and password to reopen the same trips on another device. Create a trip, then open **Members** to copy its invite. Anyone receiving the invite can create their own account or sign in, then confirm **Join trip**. Each traveler has a separate membership and balance.

In **Members**, choose **Leave trip** to end your current participation. Your existing expenses and settlement remain visible. Use a current invite to rejoin with the same account. You keep your previous shares and a new participation period begins. An admin who leaves hands the role to an active traveler. If they are the last active traveler, leaving closes the trip.

The project record maps the problem statement's mandatory criteria to a walkthrough an evaluator can reproduce. [Evaluator checklist](docs/PROJECT_STATUS.md#evaluator-checklist)

## Trip workflows

- Create a trip with a base currency, dates, time zone, origin and destination. Share an invite and track member join and exit times. The admin can update settings and close the ledger.
- Add, edit, remove or reorder stops. Set each leg's mode, arrival and departure, stay notes, and map coordinates. An offline gazetteer supplies approximate centers for recognized cities. Enter coordinates for a custom pin. Editing the route preserves modes on unchanged adjacent stops. New legs start with car/cab.
- Enter shared and advance fixed costs using equal or exact shares and see paid, consumed and net balances. A member is included by default from their join instant up to their exit instant. The admin can explicitly override eligibility. Saved allocations persist when membership changes.
- Use **Map** to inspect spending and memories and browse food, sights, activities, and saved places. Hover or focus a pin for its details and available photo. Tap a pin to open details on a phone. In Discover results, choose **Show recommendations on trip map** to bring the latest search into the map. A place pin uses a known point and an area pin marks the destination. Locate me follows the current browser position with permission. Choose the online OpenStreetMap layer for street detail. [Map recommendations](docs/PROJECT_STATUS.md#map-recommendations)
- In **Discover**, choose a trip stop, fill in **Another destination**, or name a place in your request. An explicitly filled destination takes priority. A place named in the request overrides the selected stop. Discover displays descriptions and areas on the page, with optional Maps links. Curated guides cover selected destinations such as Sikkim and work during Gemini outages. Gemini can generate labeled ideas for other destinations. An optional Places key adds live listings. Save an idea when its destination matches a stop on your route.
- Start with a Rajasthan, Sikkim, or Patna route template to get prefilled stops and travel modes. Use expense shortcuts for things like hotel bookings and cab fares. Discover quick searches fill in the request for common interests.
- Close the trip to lock edits and finalize the paid-versus-share report, daily and category charts, and settlement transfers.

## Accounting and storage

Flask serves Jinja views. Local SQLite or hosted PostgreSQL stores a versioned document per trip and links guest identities or signed-in accounts to trip members. Updates acquire a write transaction and check the submitted version. A stale form displays a conflict message. The database, persistent signed-cookie key, and optional configuration are excluded from version control.

Amounts use integer minor units of the trip currency. Equal splits allocate remainders in stable member ID order. Exact splits must sum to the total. Settlement computes each member's paid amount minus their share and settles exact opposite balances first. Subset dynamic programming minimizes transfers for up to 16 remaining nonzero balances. Larger unmatched groups receive a deterministic plan that clears all balances, with a note that a shorter plan may exist. Settlement transfers are separate from expenses.

## Security and privacy

- Cookie sessions identify visitors. A valid trip invite and confirmation grant membership. The server checks membership on every trip request and checks the admin role for member departures, settings, link replacement, and closing a trip.
- The server verifies passwords using Werkzeug's scrypt hashing. Regular accounts have their own salted password hash. Successful sign-in rotates the session and CSRF token. The database stores a digest of each account session token. Cookies are HTTP-only and SameSite=Lax. Hosted mode uses Secure, host-only cookies.
- Each write requires a CSRF token. The app restricts scripts and framing with Content Security Policy, keeps private responses out of HTTP caches, and limits form sizes.
- Discover sends only travel inputs and its guide context to the recommendation service. Expenses and balances stay on the server. Editing a search keeps its text out of the URL. Live search defaults to 20 searches per browser identity or account and 240 across the app each hour. The saved guide and Maps links still work once the quota is reached. Account creation, password attempts, trip creation, and invite redemption have separate hourly network and installation limits.
- Locate Me coordinates stay in the browser. Choosing the online basemap loads external tiles for the displayed area.

The [security review](security_best_practices_report.md) records verification and hosting checks. [Flask security guidance](https://flask.palletsprojects.com/en/stable/web-security/)

## Deploy to Vercel

### Use Supabase for PostgreSQL

Create a dedicated Supabase project. In its dashboard choose **Connect → Transaction pooler** and copy the connection URI (port `6543`). Replace the database password placeholder with the URL-encoded password and append `?sslmode=require` or `&sslmode=require` if the URI already has query parameters. Set the resulting URI as `DATABASE_URL` in the Vercel production environment. The bundled Psycopg configuration already disables automatic prepared statements for this pooler. [Supabase connection guide](https://supabase.com/docs/guides/database/connecting-to-postgres) · [Database adapter](web/database.py)

Vercel runs the Flask application, including its own account and invite flows. Supabase provides PostgreSQL storage. On a dedicated TripSplit Supabase project, turn off **Enable Data API** in the Data API integration settings. Flask uses its server-side database connection and creates the tables on startup. [Supabase Data API settings](https://supabase.com/docs/guides/api/securing-your-api#disable-the-data-api)

### Publish the Flask app

1. Import this repository using the **Flask** preset. The root `app.py` exposes the web application. Vercel serves `public/static/` through its CDN. [Flask on Vercel](https://vercel.com/docs/frameworks/backend/flask)
2. Use the Supabase connection URI above or another hosted PostgreSQL database with TLS. The app initializes the schema on startup. The first successful demo sign-in creates the two accounts and six shared trips. Startup adds missing IIT Patna demos to an existing installation while preserving its existing trips and edits. Your local SQLite trips stay in your local database. [Postgres on Vercel](https://vercel.com/docs/postgres)
3. Choose the stable production domain and add its exact hostname to the environment settings.
4. Set the production environment variables below in Vercel and redeploy. Keep Preview credentials and data separate if you enable previews.

| Variable | Production value |
| --- | --- |
| `TRIPSPLIT_HOSTED` | `1`. Vercel also exposes its own platform flag when enabled. |
| `TRIPSPLIT_TRUSTED_HOSTS` | Your exact hostname, such as `tripsplit-example.vercel.app`. Use a comma-separated list for intentional aliases. |
| `DATABASE_URL` | Pooled PostgreSQL URL including `sslmode=require` or stricter TLS settings |
| `TRIPSPLIT_SECRET_KEY` | A stable random value from `openssl rand -hex 32` |
| `GEMINI_API_KEY` | Optional, enables AI suggestions |
| `GOOGLE_PLACES_API_KEY` | Optional, enables live place listings |

Hosted mode requires an exact public host, Secure cookies, and a shared database over TLS. Set `TRIPSPLIT_TRUSTED_PROXY_HOPS` only when the deployment has a known proxy chain. It defaults to one for Vercel's documented forwarded headers and zero for local development. Verify demo sign-in in two browsers, shared trip updates, and invite replacement on the production domain. Keep complete invite URLs out of log drains and screenshots. [Vercel forwarded headers](https://vercel.com/docs/headers/request-headers#x-forwarded-for) · [Flask proxy guidance](https://flask.palletsprojects.com/en/stable/deploying/proxy_fix/)

## Configuration and checks

See [.env.example](.env.example) for settings. Flask loads the local `.env` on startup. Values exported by the server environment take precedence. Local SQLite stores trips, quotas, and sessions in `TRIPSPLIT_DATA` and generates an owner-only signing key there. The offline atlas and reference guide work without map or Gemini credentials. Hosted Vercel uses the shared database and signing key configured above.

```bash
.venv/bin/python -m unittest discover -s tests -v
```

The regression suite checks membership boundaries, exact allocations, rounding, transaction minimization, cross-session access, concurrent route edits, and trip closure. The Rajasthan demo's ₹12,600 comprises ₹11,400 in Jaipur and ₹1,200 in Pushkar. Neha's share is ₹300.

[Photograph, font and geographic data credits](public/static/assets/CREDITS.md) · [Leaflet license](public/static/vendor/leaflet-LICENSE)

## Screenshots

![Animated trip home](docs/home.png)

![Rajasthan trip overview](docs/overview.png)
