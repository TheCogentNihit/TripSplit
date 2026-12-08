# TripSplit Security Remediation & Hardening Task List (AI Handoff)

This document lists all actionable security fixes, deployment verification items, hardening improvements, regression tests, and documentation updates identified by the `security-audit` run at commit `8356909` (`~/security-audit-skill/TripSplit/run-1/REPORT.md`).

## Ground Rules for the Implementing Agent
1. Read [AGENTS.md](../AGENTS.md) and [docs/PROJECT_STATUS.md](PROJECT_STATUS.md) before starting; keep `docs/PROJECT_STATUS.md` updated with verification results and distinguish local checks from simulated and live deployment checks.
2. Never commit or write credentials, API keys, `.env`, or `instance/` state into code or documentation.
3. Preserve existing UI contracts, demo profile behavior (`demo-aman`, `demo-riya`), and all existing tests.
4. Add unit/integration regression tests for every fix and verify locally with:
   ```bash
   .venv/bin/python -m unittest discover -s tests -v
   ```

---

## Priority 1 — Confirmed Vulnerabilities (Fix + Add Regression Tests)

### 1. Fix Unauthenticated Single-IP Bypass of Discovery Quota (`medium`)
- **Finding**: `web/security.py:reserve_discovery:anonymous-cookie-quota-bypass`
- **Problem**: `POST /trip/<tid>/discover` (`web/app.py:615`) calls `reserve_discovery(con, g.user, DISCOVER_USER_LIMIT, DISCOVER_GLOBAL_LIMIT)` (`web/security.py:87-89`), which only charges `user:{g.user}` and `"all"`. Because unauthenticated visitors can obtain fresh `g.user` session cookies on `GET /` and create up to 40 demo trips/hr per IP via `POST /create` (`demo=1`, `web/app.py:197`), a single IP can rotate cookies 12 times, bypass the 20/hr per-user cap 12×, and exhaust `DISCOVER_GLOBAL_LIMIT` (240/hr) for all users.
- **Required Fix**:
  - Update `reserve_discovery` in `web/security.py` to accept an optional IP-scoped bucket (`secret`, `address`, `per_peer`), hashing `address` with HMAC-SHA256 using `secret` (consistent with `limit_public_action` in `web/security.py:92-98`).
  - Pass `secret=app.secret_key`, `address=request.remote_addr`, and `per_peer` from `web/app.py:615` for **all** callers—do **not** exempt `g.account`, because `/auth/register` (`web/accounts.py:233`) also allows 40 self-registrations/hr per IP:
    - Unauthenticated (`not g.account`): `per_peer = app.config['DISCOVER_USER_LIMIT']`
    - Authenticated (`g.account`): bound per-IP ceiling well below global cap, e.g. `min(app.config['DISCOVER_GLOBAL_LIMIT'], app.config['DISCOVER_USER_LIMIT'] * 2)`
- **Regression Tests (`tests/test_discovery.py` or `tests/test_security.py`)**:
  - Verify that rotating guest cookies from the same `REMOTE_ADDR` cannot exceed `DISCOVER_USER_LIMIT` live discovery calls or exhaust `scope='all'` for a second IP.
  - Verify that registering multiple accounts from the same `REMOTE_ADDR` is also bounded by the authenticated per-IP ceiling without exhausting `scope='all'`.

### 2. Fix `domain.instant()` Non-UTC `OverflowError` Workspace Crash (`medium`)
- **Finding**: `web/domain.py:instant:local-timezone-overflow-crash`
- **Problem**: `domain.instant(value, zone)` (`web/domain.py:37-41`) converts explicit-offset timestamps only to `timezone.utc`. Submitting an edge timestamp like `9999-12-31T23:00:00+00:00` on an `Asia/Kolkata` (`+05:30`) trip (or `0001-01-01T01:00:00+00:00` on a negative-offset zone) succeeds in `POST /trip/<tid>/update` and persists to `trips.data`. Every subsequent `GET /trip/<tid>` (`domain.report` at `web/domain.py:200`) and `GET /trip/<tid>/expenses.csv` (`local_time` at `web/app.py:358`) then crashes with an unhandled `OverflowError` (`HTTP 500`).
- **Required Fix**:
  - In `web/domain.py:37-41`, validate round-trip conversion back to `ZoneInfo(zone)` before returning:
    ```python
    def instant(value, zone):
        when = datetime.fromisoformat(value)
        tz = ZoneInfo(zone)
        if when.tzinfo is None:
            when = when.replace(tzinfo=tz)
        utc = when.astimezone(timezone.utc)
        utc.astimezone(tz)
        return utc.isoformat(timespec='seconds')
    ```
  - Note: `update()` (`web/app.py:579`) already catches `(ValueError, OverflowError)`, flashes the error, and aborts saving.
  - Also check `create()` (`web/app.py:208`) to catch `OverflowError` alongside `(ValueError, ZoneInfoNotFoundError)` around `trip_from_form()`.
- **Regression Tests (`tests/test_trips.py`)**:
  - Unit test `domain.instant("9999-12-31T23:00:00+00:00", "Asia/Kolkata")` and `domain.instant("0001-01-01T01:00:00+00:00", "America/New_York")` raise `OverflowError`.
  - Integration test `POST /trip/<tid>/update` with `action=expense` and `when=9999-12-31T23:00:00+00:00` flashes an error without persisting, and subsequent `GET /trip/<tid>` and `GET /trip/<tid>/expenses.csv` still return `200`.

### 3. Revoke Server-Side `access` Binding on `POST /trip/<tid>/switch-guest` (`low`)
- **Finding**: `web/app.py:switch_guest-stale-access-binding`
- **Problem**: `switch_guest()` (`web/app.py:315-327`) calls `session.clear()` without deleting the discarded guest `g.user`'s row(s) from the `access` table. Any retained pre-switch signed cookie remains authorized in `load()` (`web/app.py:152`) to read `/trip/<tid>`, export `/expenses.csv`, and mutate `/update` without knowing the 6-digit guest PIN.
- **Required Fix**:
  - Wrap `load(con, tid)` and revocation inside `with closing(db()) as con, con:` + `database.begin_write(con)` in `switch_guest()` (`web/app.py:315-327`).
  - Before calling `session.clear()`, delete all `access` rows for the discarded `g.user` (`DELETE FROM access WHERE "user"=?`, matching `session.clear()` discarding the guest browser identity—or if preserving other guest trips is desired instead, delete only `("user"=g.user AND trip=tid)` and rotate `session['user']` for remaining trips rather than clearing the whole session).
- **Regression Tests (`tests/test_accounts.py`)**:
  - Capture the guest cookie and CSRF token before calling `POST /trip/<tid>/switch-guest`; assert that replaying the captured pre-switch cookie afterward returns `404` on `GET /trip/<tid>`, `GET /trip/<tid>/expenses.csv`, and `POST /trip/<tid>/update`.

---

## Priority 2 — Deployment Verification (`needs_validation`)

### 4. Verify & Upgrade Hosted `DATABASE_URL` TLS Verification
- **Lead**: `web/app.py:hosted-database-url-sslmode-require-no-cert-verify` (`web/app.py:65-74`, `web/database.py:30-35`, `README.md:137`, `README.md:152`)
- **Context**: Hosted startup checks allow `sslmode=require`, and `README.md:137` instructs operators to append `?sslmode=require`. In `psycopg 3.3.9` / `libpq`, `sslmode=require` encrypts traffic without verifying the server CA certificate or hostname unless `verify-ca`/`verify-full` with a root CA is used.
- **Tasks**:
  1. Ask the project owner to inspect live Vercel Production & Preview `DATABASE_URL`, `PGSSLMODE`, and `PGSSLROOTCERT` settings (without sharing credentials) to see whether `?sslmode=require` is currently deployed.
  2. Verify against the managed Supabase PostgreSQL transaction pooler whether `sslmode=verify-full&sslrootcert=system` (or the Supabase root CA) connects cleanly.
  3. Once confirmed working in hosted mode, update `web/app.py:65-74` to require `sslmode in {'verify-ca', 'verify-full'}` (or ensure `sslrootcert` is present) and update `README.md:137`, `README.md:152`, and `.env.example`.

---

## Priority 3 — Hardening Backlog (Non-Findings)

### A. Hosting, Config, & Packaging (`web/app.py`, `vercel.json`, `.vercelignore`, `requirements.txt`, `web/security.py`)
- [x] **Lock down debug flags (`web/app.py:64-78`)**: Explicitly set `DEBUG=False` and `PROPAGATE_EXCEPTIONS=False` in `app.config.update(...)` so an ambient `FLASK_DEBUG=1` env var cannot expose tracebacks on `app.py`.
- [x] **Fix `TRUSTED_HOSTS` edge cases (`web/app.py:46-53`)**:
  - Reject empty `TRIPSPLIT_TRUSTED_HOSTS=''` (fall back to `loopback` locally rather than setting `TRUSTED_HOSTS=[]`, which disables Host checks).
  - In hosted mode, reject loopback hosts with ports (e.g. `localhost:8000`) and unbracketed `::1`.
  - Note: `[::1]` remains in `loopback` config, though Werkzeug's `host_is_trusted` splits on `:` and does not match bracketed IPv6 literals.
- [ ] **Consistent remote-DB TLS/cookie guardrails (`web/app.py:49-61,69-70`)**: Enforce TLS `sslmode` and `Secure` cookies whenever a non-local `DATABASE_URL` is configured, even if `TRIPSPLIT_HOSTED=1` is unset.
- [x] **HSTS & hosted proxy defaults (`web/app.py:98,171-172`, `README.md:157`)**: Emits `Strict-Transport-Security: max-age=31536000` when `hosted` is `True`, and documents `TRIPSPLIT_TRUSTED_PROXY_HOPS` for non-Vercel hosted deployments (defaults to `1` on Vercel and `0` locally).
- [x] **Vercel bundle exclusions & headers (`vercel.json`, `.vercelignore`)**:
  - Exclude `.playwright-cli/` in `.vercelignore` and `.playwright-cli/**` in `vercel.json` `excludeFiles`.
  - Add `"X-Content-Type-Options": "nosniff"` for `/sw.js` in `vercel.json` `headers` (for edge-served static delivery).
- [ ] **Dependency pinning (`requirements.txt`)**: Pin exact tested package versions (or maintain a hash-locked constraints file) rather than open `>=` ranges.
- [x] **Log redaction (`web/security.py:109`)**: Normalize leading slashes before `path.startswith("/join/")` in `PrivateRequestHandler.log_request` (hosted Vercel log drains remain owner-checked).

### B. Rate Limits, Locking, & Resource Bounds (`web/app.py`, `web/domain.py`, `web/discovery.py`)
- [x] **Move `scrypt` outside global write lock (`web/app.py:308-322,598-612`, `web/trip_updates.py:180-190`)**: Compute `generate_password_hash` / `check_password_hash` for 6-digit guest PINs outside `database.begin_write(con)` (matching `web/accounts.py`) to avoid holding the global write lock during CPU-heavy KDF work.
- [x] **Validate invite before charging global PIN quota (`web/app.py:241`)**: Check that `code` corresponds to an existing trip before charging the global `public:guest-pin:all` (600/hr) bucket so invalid invite strings cannot exhaust guest PIN recovery globally.
- [ ] **Per-trip collection caps (`web/domain.py`, `web/app.py`)**: Add reasonable upper bounds (matching `record_activity`'s 200-entry cap) on `stops`, `archived`, `expenses`, `memories`, and `saved` places per trip so trip JSON blobs and Map page renders stay bounded.
- [x] **Bounded upstream reads (`web/discovery.py`)**: Replace unbounded `json.load(response)` in `suggest()` and `discover_places()` with a size-capped `response.read(MAX_BYTES)` before `json.loads()`.

### C. Input Normalization, Exports, & Client Storage (`web/app.py`, `web/discovery.py`, `public/static/*.js`)
- [x] **CSV formula hardening (`web/app.py:353`)**: Explicitly include `'\t'` and `'\r'` in the leading-character formula check alongside `('=', '+', '-', '@')` to protect against any legacy or pre-seeded trip JSON.
- [ ] **Normalize route timestamps (`web/app.py`)**: Normalize `arrival`/`departure` strings through `domain.instant()` when storing in `edit_route()` so chronological comparisons never depend on raw mixed-offset formatting (requires coordinating with `datetime-local` template rendering).
- [x] **Strict `googleMapsUri` character checks (`web/discovery.py`)**: Reject `googleMapsUri` values containing userinfo (`@`), backslashes, whitespace, or control characters in addition to `scheme == 'https'` and the Google Maps hostname allowlist.
- [x] **Align session lifetime (`web/app.py`, `web/accounts.py`)**: Set `PERMANENT_SESSION_LIFETIME` in `app.config` to match `SESSION_LIFETIME` (`14 days`).
- [x] **Client-side storage cleanup (`public/static/site.js:25-37`, `public/static/profile-image.js:23`)**:
  - Clear `tripsplit.recommendations:*` from `sessionStorage` when submitting `/auth/logout` or `/switch-guest` forms (`public/static/site.js:25-37`).
  - Anchor the data-URL validation regex in `public/static/profile-image.js:23` (`/^data:image\/(webp|png);base64,[A-Za-z0-9+/=]+$/`).

---

## Completion Checklist
- [x] Implement Priority 1 fixes (Tasks 1–3) and add regression tests for each.
- [ ] Complete Priority 2 owner verification for hosted `DATABASE_URL` TLS mode (Task 4).
- [x] Implement selected Priority 3 backend/deployment hardening items without altering website UI or user behavior.
- [x] Run `.venv/bin/python -m unittest discover -s tests -v` and confirm all 70 tests pass (alongside `node --check public/static/*.js public/sw.js`).
- [x] Update [docs/PROJECT_STATUS.md](PROJECT_STATUS.md) with exact test/verification results (keeping local, simulated, and live checks clearly separated).
- [ ] Optionally re-run the `security-audit` skill (`~/.agents/skills/security-audit`) against the updated commit to verify all confirmed findings are resolved.
