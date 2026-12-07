# TripSplit Implementation Plan

TripSplit is a shared workspace for planning a multi-stop trip, recording who paid and who participated, and settling up at the end. Build the complete trip flow first. Then add a map that connects spending and memories to each stop, plus a discovery panel for finding food and things to do nearby.

The [Google Developer IIT Patna brief](<Resources/TripSplit_Problem_Statement (2).pdf>) calls for an individual build during the one-day event window, a polished responsive interface, and a public deployment. The schedule below uses ten working hours as a planning estimate. The brief leaves the official hours and evaluation dates blank.

Use the [project record](docs/PROJECT_STATUS.md) for the current build, verified results, and remaining submission work. The sections below capture the original product scope and design ideas.

## Required Product Flow

| Area | What the deployed app should do |
| --- | --- |
| Trip and members | Create a trip with name, origin, destination, dates, base currency and a trip time zone. Share an invite link. Record when a person joins and let the admin mark them inactive from a selected date and time. Show the same trip data to independent signed-in sessions. |
| Shared route | Add, edit, remove, and reorder stops, including inserting one between existing stops. Each stop supports planned arrival and departure, duration, and notes. Each adjacent pair has a transport mode selected from car/cab, bus, train, flight, bike/two-wheeler, and walking. Keep the route editable as an ordered list. |
| Expenses | Record title, amount, category, expense date and time, one payer, and selected participants. Support equal and exact-amount splits, including a subset of the group. Use the six required categories of stay, food, transport, activities, shopping, and other. Allow fixed costs to be entered in advance with a confirmed participant list. |
| Running balances | Show each member’s paid amount, allocated share, and net balance. Mark positive balances as owed to the member and negative balances as payable by the member. |
| Close and settle | Let the admin close the trip. Show total cost, per-person spend, a category chart, a daily spending chart, a paid-versus-share comparison, and a list of transfers with payer, recipient, and amount. |

## Spending Map, Live Location and Memories

- **Spending by stop.** Plot the ordered route with stop markers that show the sum of expenses linked to each stop. Tap Jaipur to see its spending total, category breakdown, and individual entries. Preselect a stop when an expense starts from its marker. Support an optional venue label and show an **Unassigned** total so the map totals and ledger reconcile. Add category and day filters once the unfiltered view works.
- **Current position.** A **Locate me** button shows the user’s live position and accuracy on the map while it is open. Ask for permission on tap, keep that position on the device, and clear the position watch when the map closes or the user stops it. Keep manual stop selection available when location is denied or unavailable. For the hackathon, live position means the viewer’s location. Temporary group sharing is a separate feature. [Browser Geolocation API](https://developer.mozilla.org/en-US/docs/Web/API/Geolocation/watchPosition)
- **Memory pins.** Let members save a short note or highlight to a stop. Show those pins in a separate map layer and in a chronological recap. Ship text pins first. A photo attachment is a follow-on if upload and access controls are ready.
- **Route display.** Draw schematic lines between stops and label each leg with its chosen mode. Treat navigation, road geometry and live travel times as separate enhancements. When the map is unavailable, route and spending details stay accessible in their lists.

## LLM Suggestions

Add a **Discover** panel for each stop. Let people choose food, attractions, or activities, with optional preferences for dietary needs, budget level, interests, and time available. An example request is **Vegetarian local food and one low-cost stop near Jaipur, with two hours free**.

1. Send Gemini the stop name, category, and explicitly selected preferences. Ask for structured search intents and a short local tip, then validate the result against a schema. Keep the API key server-side and cap the request rate per user. [Gemini structured outputs](https://aistudio.google.com/docs/structured-output)
2. Use those intents to query Google Places for actual venues. Render results with links, attribution, and available provider data such as price level or opening status. Keep Places results out of the model prompt. Store any saved suggestion as a place ID plus the member’s own note, and fetch provider details when needed. [Google Places display and storage guidance](https://developers.google.com/maps/documentation/places/web-service/policies)
3. If Gemini times out, use the chosen category and stop name as a normal Places search. If Places is unavailable, show a place search link and any independently curated demo tips. Members can save a suggestion to a stop or add it to the shared itinerary with an explicit action. All financial calculations and mutations follow the app’s deterministic rules.

## Stack and Data Model

The app runs on **Flask and Jinja** with **SQLite** for local persistence and **PostgreSQL** for hosting. Password sign-in, browser sessions, and invite links handle identity and membership. **Leaflet** renders the map, with a bundled country atlas and an optional OpenStreetMap layer. **Gemini** provides structured discovery suggestions, and an optional Google Places key enables live venue results. The [sign-in plan](#simple-sign-in-for-the-flask-app) covers the shared demo accounts.

| Records | Fields and relationships that matter |
| --- | --- |
| `trips`, `trip_members`, `trip_invites` | Trip dates, currency, time zone, status and route version. Membership stores user, display name, role, join time and optional exit time. An invite uses a high-entropy token and creates membership once per user. |
| `stops`, `legs` | Stable stop IDs with order, planning fields, and an optional user-provided pin or place ID. Legs reference two adjacent stop IDs and carry the travel mode. Archive removed stops that still have expenses or memories so their historical location remains available. |
| `expenses`, `expense_shares` | Store the payer, timestamp, category, total, split type, fixed-cost flag and optional stop. Persist the allocated amount for each selected member and record any admin eligibility override. |
| `memories`, `saved_places`, `trip_closures` | Store memory text with stop, author and timestamp. Associate a saved place ID with its stop and member. Store a consistent closeout snapshot with the closing time so the report can be reproduced. |

Use the database to enforce trip membership, cross-trip references, and admin privileges. Both roles can edit the shared route, add expenses, and read balances. The admin manages membership, settings, overrides, and closeout. Make invite redemption idempotent. Commit the expense and its shares in one transaction, and use a request ID to deduplicate retried submissions. Commit stop order and leg changes together with an expected route version. A stale edit prompts the member to reload and reapply it. Preserve modes for unchanged adjacent pairs and request the modes for new pairs before saving. Serialize closeout against ledger writes and make closed trips read-only so subsequent reads produce the same report.

## Money and Settlement Rules

1. **Define eligibility by expense time.** A member is eligible by default from their join timestamp up to, and excluding, their effective exit timestamp. Store instants in UTC and use the trip time zone for date entry and daily charts. Show the eligible group as the starting selection, allow smaller subsets, and let an admin explicitly include an otherwise ineligible member. Fixed costs use their confirmed participant list. Once saved, an expense’s allocations remain stable through later membership changes.
2. **Allocate in minor currency units.** Parse user input with the base currency’s precision. For an equal split, divide the integer total and assign leftover units in a stable member order. For an exact split, verify that the entered amounts sum to the total. Recalculate and validate on the server before saving. In the UI, preview the allocations before submission.
3. **Net the ledger.** A member’s balance is their total paid minus their allocated share. This handles a payer’s own share and cancels circular obligations. Keep settlement transfers separate from trip expenses so the closing cost excludes reimbursements.
4. **Minimize transfers.** Remove zero balances. For up to 12 members with nonzero balances, use a memoized subset search to find the largest partition of zero-sum groups, then match debtors and creditors within each group. Each zero-sum group of size `k` can settle in at most `k − 1` transfers, and maximizing the number of groups yields a global minimum. For larger groups, use largest-debtor/creditor matching and label it **Simplified**, since the result may use more transfers than the global minimum. Keep both paths deterministic and verify they clear every balance exactly.

## Frontend Structure

| View | Main interaction |
| --- | --- |
| Trips and invite | Create or open a trip, or accept a link from a second device. Give evaluators a **Try demo** action that opens their own prefilled copy. |
| Overview | See upcoming stops, total spend, and your current balance. Keep **Add expense** in reach on mobile. |
| Route and map | Use the stop list and per-leg mode controls on mobile. On wider screens, pair the itinerary with the map and show the selected stop’s spending, memories, and suggestions. Include button-based reordering so a member can edit with touch or keyboard. |
| Expenses | Use a compact form with amount, category, payer and split preview. Preselect the current payer and eligible group for new expenses, and keep the date, selected members, and location editable. |
| Members and settlement | Show who is active, the group’s current balances, and admin controls. After closure, make transfer amounts and charts easy to scan, with tabular equivalents for the report. |

Define reusable components and design tokens for typography, color, spacing, forms, map overlays, and charts. Confirm the visual direction with your references before choosing the final palette, typography, and styling. Build and review the main flows at phone and desktop widths. Include empty and loading states, inline validation, useful retry messages, visible keyboard focus, and labels that distinguish marker types without relying on color alone.

## One-Day Build Order

| Elapsed time | Work and completion check |
| --- | --- |
| 0–1 hour | Set up Next.js, Supabase, migrations, GitHub and a Vercel preview. Confirm a public HTTPS page and end-to-end database connectivity. Verify external credentials and quotas early. |
| 1–3 hours | Build trip creation, roles, invites and stop and leg editing. Create a trip in one session, join in a second, and verify both sessions read the persisted route after refresh. |
| 3–5.5 hours | Build expenses, fixed costs, eligibility, split arithmetic, balances, closure, charts and settlement. Run the Rajasthan scenario and edge cases on the deployed preview. |
| 5.5–7 hours | Add route markers, stop totals, **Locate me**, and text memory pins. Check phone permission handling and verify that located plus unassigned spending matches the ledger. |
| 7–8.25 hours | Build the stop-specific discovery flow, Places results, Gemini preferences and fallback states. Keep map filtering, photo pins and Realtime updates flexible if earlier work needs more time. |
| 8.25–10 hours | Review the design on mobile, run the two-session smoke test on the production URL, capture screenshots, and finish the README and demo data. Reserve this window for fixing evaluation blockers. |

## Verification and Submission

- **Rajasthan demo.** Seed Delhi → Jaipur → Pushkar → Udaipur and insert Ajmer live. Use train, cab and bus on the original legs. Have Aman pay ₹9,000 for the Jaipur hotel, Riya pay ₹2,400 for dinner in Jaipur, and Karan pay ₹1,200 for a scooter rental in Pushkar after Neha joins. Confirm the report totals ₹12,600, Neha’s share is ₹300, and each original member’s share is ₹4,100. The transfers are Riya → Aman ₹1,700, Karan → Aman ₹2,900, and Neha → Aman ₹300. Open the Jaipur marker to see ₹11,400 and a saved memory.
- **Hidden-case coverage.** Verify late joining, early leaving, the exact join and exit timestamps, admin overrides for historical costs, subsets, payer included in the split, and invalid exact allocations. Verify ₹100 split three ways gives ₹33.34, ₹33.33, and ₹33.33. Check that circular debts can settle with zero transfers, duplicate submits create one expense, and concurrent route edits surface a conflict. Verify that inserting or removing a stop and changing a mode appear in both sessions.
- **Production checks.** Test a fresh demo copy and invite link in separate browser sessions. Confirm the route, expenses, charts and settlement work without Maps or Gemini. Verify that API failures result in usable fallback states, trip data stays scoped to members, and the phone workflow works on the public HTTPS URL.
- **Submission.** Provide the production URL and GitHub repository link. Include setup, the stack, environment variables, split and settlement rules, working extras, and screenshots in `README.md`. Commit `.env.example` with placeholders. Keep Gemini and other server credentials in hosting environment settings, and restrict the browser Maps key to the deployed origins and required APIs. Keep the production deployment live through evaluation. Record the optional two-minute demo only after the links and walkthrough pass. [Google Maps API key guidance](https://developers.google.com/maps/api-security-best-practices)

## Additional Features Worth Building

| Feature | What it adds |
| --- | --- |
| Stop budgets | Set a budget at each stop and show how much remains beside the map total. Keep the calculation tied to actual linked expenses. |
| Shareable trip recap | Combine a route summary, memory timeline and optional spending summary into a shareable view. Keep individual balances and locations private unless deliberately shared. |
| Receipt capture | Suggest title, date and amount from a receipt. Require the user to review the draft before it enters the ledger. |
| Temporary group location sharing | Let members opt in to sharing their latest position with trip members for a limited time, with a visible stop-sharing action and expiry. |

If the core flow and the three main extras are stable, prioritize stop budgets next. They reuse the ledger and map totals with little additional interface work.

## Simple Sign In for the Flask App

- The public homepage keeps the supplied layout and animations. Its sign-in dialog offers regular password accounts and the two public demo profiles.
- Aman and Riya are linked to the admin and member records of the shared Rajasthan trip. The first demo sign-in seeds the Rajasthan trip and the IIT Patna collection inside a transaction. Existing identities, memberships, and edits persist.
- Regular travelers can register with a username and password and reopen their memberships on another device. Signup and sign-in resume a regular trip's invite. Trip access uses the account's membership record, and writes check the user's role and active participation. Account handling uses salted password hashing, CSRF validation, rate limits, and revocable sessions.
- Demo profiles are for sample trips. A guest demo stays scoped to the browser cookie that opened or joined it. Signing into a public profile leaves earlier guest memberships with that browser.
- Members can leave and rejoin regular trips. Separate participation periods preserve past shares and exclude time away from default splits. An admin transfers the role to an active traveler when leaving or closes the trip if they are the last active traveler.
- Verify regular invite signup, demo sign-in, role enforcement, cross-device access, and shared updates after refresh. Repeat on the public deployment. [Evaluator checklist](docs/PROJECT_STATUS.md#evaluator-checklist)
