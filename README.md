# TripSplit

## Video demo

**[▶ Watch the TripSplit walkthrough · 1 min 37 sec](docs/tripsplit-demo.mp4)**

[![TripSplit homepage with colorful tool tiles. Open the video walkthrough.](docs/home.png)](docs/tripsplit-demo.mp4)

TripSplit brings a group’s itinerary, shared spending, map, and settlement into one workspace. Travelers can plan a multi-stop route, join or leave partway through it, split only the costs they participated in, and see exactly who should pay whom. It was built for the Google Developer IIT Patna × Hack2Skill TripSplit challenge.

[Open TripSplit](https://trip-split-ntt13.vercel.app/) · [Source code](https://github.com/TheCogentNihit/TripSplit) · [Challenge brief](<Resources/TripSplit_Problem_Statement (2).pdf>) · [Verification checklist](#verification-and-challenge-checklist)

## Evaluation evidence

| Criterion | Implementation and evidence |
| --- | --- |
| **Code quality** | Ledger operations, split arithmetic, and settlement live in a Python domain module that can be tested independently of Flask. The SQLite and PostgreSQL adapter gives the routes the same database interface. Trip writes run in a transaction and reject stale form versions. [Domain logic](web/domain.py) · [Database adapter](web/database.py) · [Concurrency tests](tests/test_trips.py) |
| **Security** | Flask checks trip membership and admin permissions on the server. Accounts use scrypt password hashes and revocable sessions. Forms use CSRF tokens, hosted cookies use `Secure`, and credentials come from the server environment. Discovery has rate limits and validates provider responses. The instant Aman entry uses the public sample account. Private trips require their own membership. [Accounts](web/accounts.py) · [Request controls](web/app.py) · [Security tests](tests/test_security.py) |
| **Efficiency** | Flask serves HTML and loads Leaflet and atlas data only on the Map tab. Workspace polling runs in visible tabs and fetches a small version response. Settlement pairs matching balances before its bounded search. [Workspace polling](public/static/site.js) · [Trip template](web/templates/trip.html) · [Settlement algorithm](web/domain.py) |
| **Testing** | **45 automated tests passed** with SQLite and provider credentials absent. The suite covers split rounding, late joiners, automatic recalculation after departure, stale edits, unauthorized access, invite rotation, demo sign-in, and simulated provider failures. [Run the tests](#verification-and-challenge-checklist) · [Test suite](tests/) |
| **Accessibility** | Trip navigation names the current page, forms use visible labels, and the map and settlement provide text alongside visual content. In a 320 px Chromium check of rendered Discover, Map, and Settlement pages, keyboard focus reached the named home link, the pages fit without horizontal overflow, and reduced motion disabled the heading animation. [Workspace template](web/templates/trip.html) · [Keyboard map previews](public/static/map-recommendations.js) · [Focus and motion styles](public/static/workspace.css) |
| **Problem statement alignment** | Sections 4.1–4.5 map to group membership, routing, expense allocation, running balances, and settlement. Sections 4.6–4.7 map to the responsive interface and public deployment. The Section 5 scenarios have a reproducible checklist below. [Requirement mapping](#problem-statement-coverage) · [Edge-case checklist](#verification-and-challenge-checklist) |

## Try the two demo flows

| Goal | Steps |
| --- | --- |
| Open the shared demo | Open the main TripSplit URL in a new browser session. It signs you in as Aman and opens **Discover** in the Rajasthan trip. |
| Try changes in a separate demo | Open the portrait menu on the animated homepage and choose **Try a demo trip**. Each click creates a separate Rajasthan ledger, so you can add a stop, log an expense, or close it without changing the shared example. The demo banner links to **Create a real trip**. [Animated homepage](https://trip-split-ntt13.vercel.app/home) |
| Verify that two people see the same trip | Open the main URL in one browser. In a separate browser profile, open the animated homepage or use **Switch account**, then choose **Use Riya → Sign in**. Both accounts share the Rajasthan trip. Aman is the admin and Riya is a member. Open **My trips** to see the five additional IIT Patna demos. |
| Reproduce the worked example | Open **Settlement** in a fresh Rajasthan demo. The total is **₹12,600**, Neha’s share is **₹300**, and the plan has **three transfers**. The advance hotel booking and Day 2 dinner exclude Neha. The Day 4 scooter rental includes her. |
| Scan and join a trip | In a fresh demo, choose **Invite travelers**. The join code and QR appear together. Scan from a second device or copy the code into **Join by code**. **Create a guest seat** demonstrates a name and PIN. Return to that seat in another browser to see that it keeps the same ledger identity. |
| Check the map and suggestions | Open **Map** and inspect Jaipur’s spending and the Hawa Mahal photograph. In **Discover**, ask “What places should I visit in Sikkim?” to see destination-specific cards and a link that opens those recommendations on the trip map. |

The demos use sample data. Use a personal account for real trips and a fresh demo copy to try closing a trip or removing an expense.

![Rajasthan demo overview showing the itinerary dates, Hawa Mahal, and trip totals](docs/overview.png)

## Create, invite, and collaborate

1. Open **Create account** and choose a username and password. Regular accounts can sign in on another device. No OAuth provider is needed.
2. Open **My trips → Create a trip**. Enter the origin, destination, dates, base currency, and time zone. A template can fill in stops and travel modes for Rajasthan, Sikkim, or Patna. The trip creator is its admin.
3. Open **Invite travelers** or **Members**. TripSplit creates a join code when you create the trip and displays it alongside the invite link and QR. All three lead to the same confirmation page. New codes use 12 characters and can be entered with or without separators.
4. Recipients open the link, scan the QR, or choose **Join by code** from the homepage or workspace menu. They sign in or register, then confirm **Join trip**. The server records the join instant and assigns the Member role.
5. A traveler can end their participation from **Members → Leave trip**. The admin can schedule another traveler’s departure or mark them inactive immediately. Departing travelers keep their past payments, shares, and entitlement to receive a settlement. Rejoining creates a new participation window on the existing member record. A departing admin hands ownership to an active traveler or closes the trip if they’re the last one.

**Guest PIN seats.** In a fresh demo, guests can choose a name and six-digit PIN. For regular trips, the admin can enable guest PIN seats in **Members → Trip settings**. A guest can reopen their existing seat with its name, PIN, and a valid invite. **Switch guest seat** is available once the current seat has a PIN. Account holders can use **Switch account** or **Sign out** from the workspace menu.

Invites expire after seven days. When an active member opens **Members** after expiry, TripSplit creates a fresh invite for an open trip. The trip admin can also replace an invite manually. Both actions issue a new code, link, and QR while preserving existing memberships.

## Feature guide

| Feature | How it works | Where to try it |
| --- | --- | --- |
| Trip library | The demo gallery shows destination photos, routes, and dates for the Rajasthan starter and five IIT Patna itineraries. Saved trips and demo copies appear in their own section. Password accounts keep access across browsers. | **My trips** |
| Route planning | Build an itinerary with any number of intermediate stops. The Overview tracks progress through the trip’s dates. Insert one by entering its position, reorder existing stops, and remove stops while retaining expenses associated with archived stops. Record arrival, departure, duration, notes, and optional coordinates. | **Route → Add a stop** or **Edit stop** |
| Per-leg travel modes | Select car/cab, bus, train, flight, bike/two-wheeler, or walking for each pair of consecutive stops. Editing the route preserves modes on unchanged adjacent stops. | **Route → Save mode** |
| Shared expenses | Record a payer, amount, title, one of six categories, timestamp, optional stop, and notes. Quick-add presets start common entries such as hotel bills and cab fares. Mark prepaid reservations as fixed. | **Expenses → Add expense** |
| Expense changes | An author or admin can edit or remove an open expense. The existing participant list remains selected when editing. An explicitly approved participation override is marked in the ledger. | **Expenses → Edit expense** |
| Equal, exact, and weighted shares | Divide among the selected people, enter a specific amount for each, or give each a whole-number weight. A preview shows each selected traveler’s amount. The server validates the final values. | **Expenses → Split** |
| Membership-aware defaults | The selected expense time determines the default participants. An admin can explicitly include someone from outside their participation window. Selected allocations stay as recorded. Automatic equal expenses recompute as membership changes. | **Expenses → Participants** |
| Running balances | Each traveler sees how much they paid, their share, and the difference. Positive balances are owed to the traveler; negative balances are due. | **Members**, **Overview**, and **Settlement** |
| Live updates | Visible workspaces check the trip version every five seconds. Clean summary pages refresh when a change arrives. Editing views show a refresh prompt so an incoming update does not erase an in-progress form. | Open the same trip in two browsers. |
| Activity history | A shared timeline shows recent joins, route changes, expense changes, membership updates, and closure. | **Activity** |
| Report and closure | Shows total and per-person spend, paid-versus-share balances, category and day-by-day charts, and debt-simplified transfers. Closing locks network writes to the route and ledger. | **Settlement → Close trip** |
| CSV and copy tools | Copy a paste-ready settlement plan, a join code, an invite link, or a UPI ID. The CSV exports one row per expense-participant allocation, with currency and exact minor units. The total field repeats across allocations for the same expense ID. | **Members** or **Settlement** |
| UPI payment links | For INR settlements, the sender sees **Pay via UPI** when the payee has a UPI ID. The installed payment app receives the recipient and amount for confirmation. Payment confirmation and status stay in the UPI app. | **Members → Edit member details**, then **Settlement** |
| Interactive map | Shows route and stop pins, stop-level spending, memories, curated recommendations, and saved places. Hover, tab to, or tap a pin for details and available photos. **Locate me** follows the current browser’s position with permission. | **Map** |
| Discover | Gemini can provide suggestions for food, sights, and activities. Named destinations in requests can override the selected stop. Cards include descriptions and optional map links. Guides and Maps search remain available during provider outages. A separately configured Google Places key enables live listings. | **Discover → Get suggestions** |
| Journal | Add a text memory to a route stop and view it in the shared journal and on the map. | **Memories → Save memory** |
| Display and install | Light is the default. A persisted theme toggle works across pages, the UI respects reduced motion, and narrow layouts keep expense entry accessible. A web manifest and offline screen support installation in compatible browsers. | **Workspace menu → Switch to dark** or browser **Install app** |
| Homepage controls | The four morphing layouts open the route, expenses, map, discovery, memories, and settlement. Change the portrait from its menu or reset to the supplied default. The uploaded image stays in your browser. | Homepage portrait menu |

### Interactive map

![Rajasthan trip map showing route stops, spending totals, and nearby recommendations](docs/map.png)

### Discover

![Discover form with a trip stop selector, destination search, and food, sights, and activities filters](docs/discover.png)

## How the ledger works

### A traveler’s participation has a start and end

The server compares the expense timestamp with every current and previous participation period. A period is inclusive at joining and exclusive at departure. Someone joining on Day 4 is absent from the default split for Day 2. An admin can explicitly include an ineligible traveler in a particular expense. Selected-traveler expenses preserve the saved allocations. An expense set to automatic equal participation adjusts when membership changes, including when a traveler’s departure falls before a future expense. If nobody was active at its timestamp, the payer covers that expense. Closing freezes the final ledger.

### Shares use exact minor units

Money is stored as integers in the currency’s smallest unit. ₹100 split equally three ways becomes ₹33.34, ₹33.33, and ₹33.33. Exact entries must add up to the full amount. Weighted shares use the requested proportions, then award the remaining units to the largest fractional remainders, using stable member IDs for ties. Each trip uses a base currency chosen from INR, USD, EUR, GBP, AED, SGD, JPY, and KWD.

### Settlement simplifies payments across the group

A traveler’s net balance equals their total paid minus their allocated share. The ledger counts the payer’s own share toward their consumption. Circular debts cancel in the net calculation. The solver matches exact opposite balances first and uses a bounded search for groups that can settle independently. It returns a reproducible transfer plan that clears every balance. Money calculations run entirely in Python. Gemini powers travel discovery.

![Rajasthan settlement showing ₹12,600 in total, each member’s balance, and suggested payments](docs/settlement.png)

### Version checks guard against overwritten edits

A trip is stored as a versioned document. Each edit carries the version shown in the form and runs inside a write transaction. The version check protects newer changes from being overwritten by an older form. A live refresh prompt preserves the form while a traveler is typing.

## Stack and project structure

| Layer | Implementation |
| --- | --- |
| Views and application | Flask and Jinja serve app pages and validate writes. The homepage and workspace use local CSS, fonts, and JavaScript. |
| Data and public hosting | SQLite persists local development data. Hosted PostgreSQL uses the existing pooled connection. Vercel builds the root Flask entry point and serves assets from `public/static/`. |
| Authentication and permissions | Passwords and guest PINs are hashed. Hosted account sessions are revocable and use Secure, HTTP-only cookies. Trip membership, admin role, ledger state, and CSRF tokens are checked server-side. |
| Mapping and suggestions | Leaflet powers the map with bundled geography and optional OpenStreetMap street tiles. Discovery can call Gemini and Google Places from the server. GPS stays in the browser. |
| QR, sharing, and install | QR artwork is generated within TripSplit without contacting an image service. The installable shell caches static offline assets. Shared expenses, sessions, invite QR responses, and balance routes require the network. |

- [Flask entry point and routes](web/app.py)
- [Ledger and settlement](web/domain.py)
- [Accounts and sessions](web/accounts.py)
- [Storage adapter](web/database.py)
- [Discovery and map data](web/discovery.py)
- [Homepage configuration](web/site_config.py)

## Run locally

Use Python 3.10 or later from the repository root.

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m web.app
```

Open [TripSplit locally](http://localhost:8000). The starter guide and bundled map work with zero provider setup. Demo and regular trip records persist in the local `instance/` directory, or in `TRIPSPLIT_DATA` if you override that directory.

See [`.env.example`](.env.example) for optional settings. Put local keys in the ignored `.env` file. `GEMINI_API_KEY` enables AI suggestions, `GEMINI_MODEL` can select another model with structured-response support, and `GOOGLE_PLACES_API_KEY` enables live place listings. API keys and expense records are kept out of the client’s configuration.

## Deploy to Vercel

### Use Supabase for PostgreSQL

Create a dedicated Supabase project. In its dashboard choose **Connect → Transaction pooler** and copy the connection URI (port `6543`). Replace the database password placeholder with the URL-encoded password and append `?sslmode=require` or `&sslmode=require` if the URI already has query parameters. Set the resulting URI as `DATABASE_URL` in the Vercel production environment. Encode reserved password characters such as `@` as `%40` before inserting the password into the URI. The bundled Psycopg configuration disables automatic prepared statements for this pooler. [Supabase connection guide](https://supabase.com/docs/guides/database/connecting-to-postgres) · [Database adapter](web/database.py)

Vercel runs the Flask application, including its own account and invite flows. Supabase provides PostgreSQL storage. On a dedicated TripSplit Supabase project, turn off **Enable Data API** in the Data API integration settings. Flask uses its server-side database connection and creates the tables on startup. [Supabase Data API settings](https://supabase.com/docs/guides/api/securing-your-api#disable-the-data-api)

### Publish the Flask app

1. Import this repository using the **Flask** preset. The root `app.py` exposes the web application. Vercel serves `public/static/` through its CDN. [Flask on Vercel](https://vercel.com/docs/frameworks/backend/flask)
2. Use the Supabase connection URI above or another hosted PostgreSQL database with TLS. The app initializes the schema on startup. Invite, activity, and expense additions use the existing trip record, so an existing deployment can reuse its database and environment variables. The first successful demo sign-in creates the two accounts and six shared trips. Startup adds missing IIT Patna demos to an existing installation while preserving its existing trips and edits. Your local SQLite trips stay in your local database. [Postgres on Vercel](https://vercel.com/docs/postgres)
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

## Verification and challenge checklist

```bash
.venv/bin/python -m unittest discover -s tests -v
```

### Problem statement coverage

| Brief section | How to verify it in TripSplit |
| --- | --- |
| **4.1 Trip and group management** | Create a trip with its origin, destination, dates, and currency. Join as a second account using the link, code, or QR. Review join and departure times in **Members** and compare what an admin and member can change. |
| **4.2 Multi-stop routing** | In **Route**, insert Ajmer into the Rajasthan itinerary, record planned arrival and departure, and set a mode for each affected leg. Refresh the second account to see the shared route. |
| **4.3 Expense tracking** | In **Expenses**, log a fixed booking, then try equal and exact splits among selected travelers. Change the expense date to see membership-aware defaults and check the admin override. Weighted splits are an extra. |
| **4.4 Running balances** | Compare each traveler’s paid, share, and net amounts in **Members** before the trip closes. |
| **4.5 End-of-trip settlement** | Close a separate Rajasthan demo as admin. Verify the **₹12,600** total, the daily and category breakdowns, who paid versus who consumed, and the three transfers. |
| **4.6 Frontend and experience** | Use the workspace at phone width. Try expense presets, keyboard navigation, and the Discover loading and fallback messages. |
| **4.7 Deployment and Section 8 deliverables** | Open the public site and the source repository from the links above. This README includes setup, environment settings, the walkthrough, screenshots, and the demo video. [Environment template](.env.example) |

### Section 5 edge cases

| Challenge case | What to check |
| --- | --- |
| Join mid-trip | Neha is excluded from the earlier Rajasthan costs and included in the Day 4 rental. |
| Leave early | A future expense excludes the departing traveler, and their past creditor balance remains in settlement. |
| Partial split | Select a subset and confirm that only those people have shares. |
| Payer also participates | The payer’s own share is consumed normally and never appears as a self-payment. |
| Uneven amounts | Check ₹100 among three travelers, then ₹100.01 at weights 2:1:1. Each allocation sums to the entered amount. |
| Circular debts | Add equal payments in a circle and confirm that matching net balances remove the transfers. |
| Concurrent edits | Edit the same trip version in two sessions. One save wins and the other session receives a conflict message. |
| Insert a stop | Put Ajmer between Jaipur and Pushkar. The unchanged Delhi–Jaipur leg preserves its travel mode. |
| Change a mode | Save a new vehicle for one leg and verify it appears in the other browser. |

Run the checklist in a fresh demo copy or a dedicated test trip.
