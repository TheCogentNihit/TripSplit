"""TripSplit Flask application, security headers, and trip workspace routes."""

import csv
import io
import json
import os
import re
import secrets
import time
import warnings
from base64 import b64encode
from collections import Counter
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote, urlencode
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import load_dotenv
from flask import Flask, Response, abort, flash, g, redirect, render_template, request, send_from_directory, session, url_for
from psycopg import ProgrammingError
from psycopg.conninfo import conninfo_to_dict
from qrcode import make as make_qr
from qrcode.image.svg import SvgPathFillImage
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash
from . import database, domain as d
from .accounts import (
    DEMO_PROFILES, SCHEMA as ACCOUNT_SCHEMA, account_workspace, demo_workspace,
    ensure_demo_workspaces, register_accounts, signed_in_account,
)
from .discovery import SEARCH_CATEGORIES, discover_places, maps_link, normalize, resolve_request, suggest
from .map_recommendations import route_recommendations, search_recommendations
from .place_photos import DEMO_COVERS, stop_photo
from .security import (
    CONTENT_SECURITY_POLICY, RATE_SCHEMA, PrivateRequestHandler, guest_pin_secret, limit_public_action,
    reserve_discovery, signing_key, spreadsheet_cell,
)
from .site_config import SITE
from .travel_data import DISCOVER_PRESETS, EXPENSE_PRESETS, TRIP_PRESETS
from .trip_updates import apply_update, prepare_guest_pin_hash

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / '.env')
app = Flask(__name__, static_folder=str(ROOT / 'public' / 'static'), static_url_path='/static')
state = Path(os.environ.get('TRIPSPLIT_DATA', 'instance')).resolve()
database_url = os.environ.get('DATABASE_URL', '').strip()
is_vercel = os.environ.get('VERCEL') == '1'
hosted = is_vercel or os.environ.get('TRIPSPLIT_HOSTED') == '1'
loopback = 'localhost,127.0.0.1,[::1]'
hosts = os.environ.get('TRIPSPLIT_TRUSTED_HOSTS', loopback)
trusted_hosts = [host.strip().lower() for host in hosts.split(',') if host.strip()]
if not hosted and not trusted_hosts:
    trusted_hosts = loopback.split(',')
if hosted:
    if not database_url or not os.environ.get('TRIPSPLIT_SECRET_KEY'):
        raise ValueError('Hosted TripSplit requires DATABASE_URL and TRIPSPLIT_SECRET_KEY.')
    loopback_names = {'localhost', '127.0.0.1', '[::1]', '::1'}
    if not trusted_hosts or any(
        host in loopback_names or host.startswith(('localhost:', '127.0.0.1:', '[::1]:', '.'))
        for host in trusted_hosts
    ):
        raise ValueError('Hosted TripSplit requires exact public hostnames in TRIPSPLIT_TRUSTED_HOSTS.')
    try:
        sslmode = conninfo_to_dict(database_url).get('sslmode')
    except ProgrammingError:
        raise ValueError('The hosted DATABASE_URL is invalid.') from None
    if sslmode not in {'require', 'verify-ca', 'verify-full'}:
        raise ValueError('The hosted DATABASE_URL must require TLS.')
    if sslmode == 'require':
        warnings.warn(
            'Hosted DATABASE_URL uses sslmode=require without CA verification; prefer verify-full when supported.',
            stacklevel=1,
        )
if database_url and not os.environ.get('TRIPSPLIT_SECRET_KEY'):
    raise ValueError('A shared database requires TRIPSPLIT_SECRET_KEY.')
if not database_url:
    state.mkdir(mode=0o700, exist_ok=True, parents=True)
app.config.update(
    DEBUG=False,
    PROPAGATE_EXCEPTIONS=False,
    PERMANENT_SESSION_LIFETIME=timedelta(days=14),
    SITE=SITE,
    SECRET_KEY=signing_key(state),
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE='Lax',
    SESSION_COOKIE_SECURE=hosted or os.environ.get('TRIPSPLIT_COOKIE_SECURE') == '1',
    # __Host- binds the hosted cookie to the exact origin over HTTPS without a Domain attribute.
    SESSION_COOKIE_NAME='__Host-tripsplit' if hosted else 'session',
    SESSION_COOKIE_PATH='/',
    MAX_CONTENT_LENGTH=128*1024,
    MAX_FORM_MEMORY_SIZE=128*1024,
    MAX_FORM_PARTS=256,
    DISCOVER_USER_LIMIT=int(os.environ.get('TRIPSPLIT_DISCOVER_USER_LIMIT', '20')),
    DISCOVER_GLOBAL_LIMIT=int(os.environ.get('TRIPSPLIT_DISCOVER_GLOBAL_LIMIT', '240')),
    TRUSTED_HOSTS=trusted_hosts,
)
proxy_hops = int(os.environ.get('TRIPSPLIT_TRUSTED_PROXY_HOPS', '1' if is_vercel else '0'))
if proxy_hops > 0:
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=proxy_hops, x_proto=proxy_hops)
TABS = ('Overview','Route','Expenses','Map','Discover','Memories','Members','Settlement','Activity')

def db():
    """Open a connection to the configured SQLite or PostgreSQL database."""
    return database.connect(state, database_url)


def init_db():
    """Initialize the shared schema and backfill data from earlier deployments."""
    schema = """
        CREATE TABLE IF NOT EXISTS trips (id TEXT PRIMARY KEY, invite TEXT UNIQUE, data TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS access ("user" TEXT, trip TEXT, member TEXT, PRIMARY KEY("user",trip));
        CREATE TABLE IF NOT EXISTS app_migrations (name TEXT PRIMARY KEY);
    """ + ACCOUNT_SCHEMA + RATE_SCHEMA
    with closing(db()) as con, con:
        database.begin_write(con)
        for statement in schema.split(';'):
            if statement.strip():
                con.execute(statement)
        migrated = con.execute(
            'SELECT 1 FROM app_migrations WHERE name=?', ('expiring-invites',)
        ).fetchone()
        if not migrated:
            expires = int(time.time()) + d.INVITE_LIFETIME
            order = 'id' if database_url else 'rowid'
            for index, (trip_id, data) in enumerate(
                con.execute(f'SELECT id,data FROM trips ORDER BY {order}'), start=1,
            ):
                trip = json.loads(data)
                trip.setdefault('invite_expires', expires)
                trip.setdefault('created_at', index)
                con.execute('UPDATE trips SET data=? WHERE id=?', (json.dumps(trip), trip_id))
            con.execute('INSERT INTO app_migrations VALUES(?)', ('expiring-invites',))
        if demo_workspace(con):
            ensure_demo_workspaces(con)

init_db()

register_accounts(app, db, TABS)

@app.before_request
def identity():
    """Resolve the requester and validate the CSRF token before any write route."""
    if request.endpoint in {'static', 'service_worker'}:
        return
    token = session.get('account_token')
    g.account = signed_in_account(db, token) if token else None
    if token and g.account is None:
        # An expired or revoked token must stop carrying account state immediately.
        session.pop('account_token', None)
        session.pop('csrf', None)
    # Keep anonymous session['user'] isolated from g.account so guest and account trips never merge.
    g.user = g.account.id if g.account else session.setdefault('user', d.uid())
    session.setdefault('csrf',secrets.token_urlsafe(24))
    session.permanent = True
    if request.method in {'POST', 'PUT', 'PATCH', 'DELETE'}:
        supplied = request.form.get('csrf', '').encode()
        if not secrets.compare_digest(supplied, session['csrf'].encode()):
            abort(403)

@app.after_request
def headers(response):
    """Attach baseline security, framing, referrer, and cache-control headers."""
    response.headers['X-Content-Type-Options']='nosniff'
    private_referrer = request.endpoint in {'join', 'join_by_code', 'invite_qr'} or request.blueprint == 'auth'
    # Strip Referer on invite and auth paths so secret invite codes never leak to third parties.
    response.headers['Referrer-Policy'] = 'no-referrer' if private_referrer else 'strict-origin-when-cross-origin'
    response.headers['X-Frame-Options'] = 'DENY'
    response.headers['Content-Security-Policy'] = CONTENT_SECURITY_POLICY
    response.headers['Permissions-Policy'] = 'geolocation=(self), camera=(), microphone=()'
    if hosted:
        response.headers['Strict-Transport-Security'] = 'max-age=31536000'
    if request.endpoint != 'static':
        # Prevent browsers and shared proxies from caching private ledgers, invites, and CSRF tokens.
        response.headers['Cache-Control']='no-store'
    return response

def load(con, tid):
    """Read a trip only through the requester's access record."""
    row = con.execute('SELECT data,member FROM trips JOIN access ON trip=id WHERE id=? AND "user"=?',(tid,g.user)).fetchone()
    if not row:
        abort(404)
    return json.loads(row[0]), row[1]

def save(con,t):
    """Refresh automatic splits, bump the trip version, and persist the trip record."""
    # Recompute attendance and advance the version within the caller's transaction.
    d.refresh_automatic_expenses(t)
    t['version']+=1
    con.execute('UPDATE trips SET invite=?,data=? WHERE id=?',(t['invite'],json.dumps(t),t['id']))

def can_share_invite(trip, actor, now):
    """Return whether the acting member can currently view and share the trip invite."""
    member = next(m for m in trip['members'] if m['id'] == actor)
    return not trip['closed'] and d.eligible(member, now)


def invite_link(trip):
    """Build the external join URL for a trip's current invite code."""
    return url_for('join', code=trip['invite'], _external=True, _scheme='https' if hosted else None)


def invite_svg(link):
    """Render an invite URL as a self-contained SVG QR code string."""
    return make_qr(link, image_factory=SvgPathFillImage).to_string()


def tab(tid,name='Overview'):
    """Redirect to a specific tab within a trip workspace."""
    return redirect(url_for('workspace',tid=tid,tab=name))

@app.get('/')
@app.get('/home')
def home():
    """Render the TripSplit landing page and signed-in account shortcut."""
    featured_trip = None
    if g.account:
        with closing(db()) as con:
            featured_trip = account_workspace(con, g.account)
    return render_template('home.html', featured_trip=featured_trip, profiles=DEMO_PROFILES)

@app.get('/sw.js')
def service_worker():
    """Serve the root-scoped service worker without aggressive caching."""
    return send_from_directory(ROOT / 'public', 'sw.js', max_age=0)


@app.get('/trips')
def library():
    """Render the user's personal trips, demo copies, and shared demo itineraries."""
    with closing(db()) as con:
        trips = [
            (json.loads(data), demo_key) for data, demo_key in con.execute(
                """SELECT trips.data, demo_workspaces.name
                   FROM trips JOIN access ON access.trip=trips.id
                   LEFT JOIN demo_workspaces ON demo_workspaces.trip=trips.id
                   WHERE access."user"=?""", (g.user,)
            )
        ]
    trips.sort(key=lambda entry: entry[0]['created_at'], reverse=True)
    shared_demos = {demo_key: trip for trip, demo_key in trips if demo_key}
    demo_cards = [(shared_demos[key], cover) for key, cover in DEMO_COVERS.items() if key in shared_demos]
    demo_copies = [trip for trip, demo_key in trips if not demo_key and trip.get('demo')]
    personal_trips = [trip for trip, demo_key in trips if not demo_key and not trip.get('demo')]
    return render_template(
        'library.html', trips=personal_trips, demo_cards=demo_cards, demo_copies=demo_copies,
        copy_cover=DEMO_COVERS['rajasthan'],
        currencies=d.PRECISION, presets=TRIP_PRESETS,
    )


@app.post('/create')
def create():
    """Create a new personal trip or a disposable copy of the demo trip."""
    limit_public_action(db, app.secret_key, request.remote_addr, 'create', 40, 500)
    f=request.form
    if f.get('demo'):
        t=d.demo()
        t['demo'] = True
    else:
        if not g.account:
            return redirect(url_for('auth.login', next='/trips#create'))
        try:
            owner = d.member(f.get('display') or g.account.name)
            t = d.trip_from_form(f, owner)
        except (ValueError, OverflowError, ZoneInfoNotFoundError) as err:
            flash(str(err))
            return redirect(url_for('library', _anchor='create'))
    t['created_at'] = time.time_ns()
    t['invite_expires'] = int(time.time()) + d.INVITE_LIFETIME
    d.record_activity(t, t['admin'], 'Created this trip')
    with closing(db()) as con, con:
        con.execute('INSERT INTO trips VALUES(?,?,?)',(t['id'],t['invite'],json.dumps(t)))
        con.execute('INSERT INTO access VALUES(?,?,?)',(g.user,t['id'],t['admin']))
    section=f.get('tab') if f.get('tab') in TABS else 'Overview'
    return tab(t['id'],section)

@app.route('/join', methods=['GET','POST'])
def join_by_code():
    """Prompt for an invite code and redirect valid codes to the join page."""
    if request.method == 'POST':
        code = re.sub(r'[\s-]+', '', request.form.get('code', '')).lower()
        if re.fullmatch(d.INVITE_PATTERN, code):
            return redirect(url_for('join', code=code))
        return render_template('join_code.html', error='Enter the join code shared by your trip group.'), 400
    return render_template('join_code.html')


def _prepare_guest_join(code, seat_action):
    """Validate and scrypt-hash/verify guest seat credentials outside the write lock."""
    with closing(db()) as con:
        row = con.execute('SELECT data FROM trips WHERE invite=?', (code,)).fetchone()
        if not row:
            abort(404)
        trip = json.loads(row[0])
        existing = con.execute('SELECT member FROM access WHERE "user"=? AND trip=?', (g.user, trip['id'])).fetchone()

    member = next(m for m in trip['members'] if m['id'] == existing[0]) if existing else None
    now = d.now()
    if member and (trip['closed'] or trip.get('demo') or d.eligible(member, now)):
        return None, tab(trip['id'])
    if int(time.time()) >= trip['invite_expires']:
        return None, (render_template('invite_expired.html'), 410)
    guest_seats = bool(trip.get('guest_seats') or trip.get('demo'))
    if trip['closed'] or member or not guest_seats:
        return None, None

    try:
        who = d.member(request.form.get('display') or '', joined=now)
        pin = guest_pin_secret(app.secret_key, trip['id'], request.form.get('pin', ''))
        matching = [m for m in trip['members'] if m['name'].casefold() == who['name'].casefold()]
        if seat_action == 'return':
            seat = next((m for m in matching if m.get('guest_pin')), None)
            if not seat or not check_password_hash(seat['guest_pin'], pin):
                raise ValueError('The guest name or PIN is incorrect.')
            return (trip['id'], pin, (seat['id'], seat['guest_pin']), None), None
        if matching:
            raise ValueError('That name already has a seat. Use its PIN or enter a different name.')
        return (trip['id'], pin, None, generate_password_hash(pin)), None
    except ValueError as err:
        flash(str(err))
        return None, redirect(url_for('join', code=code))


@app.route('/join/<code>',methods=['GET','POST'])
def join(code):
    """Show an invite landing page or enroll an account/guest seat into the trip."""
    if not re.fullmatch(d.INVITE_PATTERN, code):
        abort(404)
    seat_action = request.form.get('seat') if not g.account else None
    if seat_action not in {'new', 'return'}:
        seat_action = None

    # -- 1. Rate-limit public join attempts and run guest-PIN scrypt outside the write lock --
    prepared = None
    if request.method == 'POST':
        limit_public_action(db, app.secret_key, request.remote_addr, 'join', 100, 1000)
        if seat_action == 'return':
            # Confirm the invite exists before charging guest-pin so random probes cannot pollute quota buckets.
            with closing(db()) as con:
                known_invite = con.execute('SELECT 1 FROM trips WHERE invite=?', (code,)).fetchone()
            if not known_invite:
                abort(404)
            seat = request.form.get('display', '').strip().casefold()[:60]
            limit_public_action(db, app.secret_key, f'{code}:{seat}', 'guest-pin', 8, 600)
        if seat_action in {'new', 'return'}:
            prepared, early_response = _prepare_guest_join(code, seat_action)
            if early_response is not None:
                return early_response

    # -- 2. Re-read under write lock on POST to guard against TOCTOU races and commit membership --
    with closing(db()) as con, con:
        if request.method=='POST':
            database.begin_write(con)
        row=con.execute('SELECT data FROM trips WHERE invite=?',(code,)).fetchone()
        if not row:
            abort(404)
        t=json.loads(row[0])
        existing = con.execute('SELECT member FROM access WHERE "user"=? AND trip=?', (g.user, t['id'])).fetchone()
        member = next(m for m in t['members'] if m['id'] == existing[0]) if existing else None
        now = d.now()
        if member and (t['closed'] or t.get('demo') or d.eligible(member, now)):
            return tab(t['id'])
        if int(time.time()) >= t['invite_expires']:
            return render_template('invite_expired.html'), 410
        guest_seats = bool(t.get('guest_seats') or t.get('demo'))
        needs_account = not t.get('demo') and not g.account and not (guest_seats and seat_action in {'new','return'})
        if request.method=='POST' and not t['closed']:
            if needs_account:
                return redirect(url_for('auth.login', next=url_for('join', code=code)))
            if member:
                # A returning account keeps its ledger identity and earlier balances.
                d.rejoin(member, now)
                actor = member['id']
                event = 'Rejoined the trip'
            else:
                try:
                    who = d.member(request.form.get('display') or (g.account.name if g.account else ''), joined=now)
                    if guest_seats and seat_action:
                        snap_tid, snap_pin, verified_seat, precomputed_hash = prepared or (None, None, None, None)
                        pin = snap_pin if snap_tid == t['id'] and snap_pin is not None else guest_pin_secret(
                            app.secret_key, t['id'], request.form.get('pin', '')
                        )
                        matching = [m for m in t['members'] if m['name'].casefold() == who['name'].casefold()]
                        if seat_action == 'return':
                            seat = next((m for m in matching if m.get('guest_pin')), None)
                            # Only re-run scrypt if the seat or its PIN hash changed since the read-only snapshot.
                            hash_unchanged = snap_tid == t['id'] and seat is not None and (seat['id'], seat['guest_pin']) == verified_seat
                            if not seat or (not hash_unchanged and not check_password_hash(seat['guest_pin'], pin)):
                                raise ValueError('The guest name or PIN is incorrect.')
                            who = seat
                            if not d.eligible(who, now):
                                d.rejoin(who, now)
                        elif matching:
                            raise ValueError('That name already has a seat. Use its PIN or enter a different name.')
                        else:
                            who['guest_pin'] = (
                                precomputed_hash
                                if snap_tid == t['id'] and precomputed_hash is not None
                                else generate_password_hash(pin)
                            )
                except ValueError as err:
                    flash(str(err))
                    return redirect(url_for('join', code=code))
                if seat_action != 'return':
                    t['members'].append(who)
                actor = who['id']
                event = 'Opened their guest seat' if seat_action == 'return' else 'Joined the trip'
                con.execute('INSERT INTO access VALUES(?,?,?)',(g.user,t['id'],who['id']))
            d.record_activity(t, actor, event)
            save(con,t)
            return tab(t['id'])
    return render_template('join.html', trip=t, invite_code=code, needs_account=needs_account,
                           rejoining=member is not None, guest_seats=guest_seats and not g.account)

@app.get('/trip/<tid>/invite.svg')
def invite_qr(tid):
    """Return the trip's active invite QR code as an SVG image."""
    with closing(db()) as con:
        trip, actor = load(con, tid)
    if not can_share_invite(trip, actor, d.now()) or int(time.time()) >= trip['invite_expires']:
        abort(404)
    return Response(invite_svg(invite_link(trip)), mimetype='image/svg+xml')


@app.post('/trip/<tid>/switch-guest')
def switch_guest(tid):
    """Clear the current guest browser session so another guest seat can be opened."""
    if g.account:
        abort(403)
    with closing(db()) as con, con:
        database.begin_write(con)
        trip, actor = load(con, tid)
        member = next(m for m in trip['members'] if m['id'] == actor)
        if not member.get('guest_pin') or not (trip.get('demo') or trip.get('guest_seats')):
            abort(403)
        # Drop access rows and wipe the session so no stale seat grant or CSRF token survives switching.
        con.execute('DELETE FROM access WHERE "user"=?', (g.user,))
    session.clear()
    if not trip['closed'] and int(time.time()) < trip['invite_expires']:
        return redirect(url_for('join', code=trip['invite']))
    return redirect(url_for('join_by_code'))


@app.get('/trip/<tid>/version')
def trip_version(tid):
    """Return the trip's current version number for stale-tab polling."""
    with closing(db()) as con:
        trip, _ = load(con, tid)
    return {'version': trip['version']}


@app.get('/trip/<tid>/expenses.csv')
def expense_export(tid):
    """Export all trip expense shares as a formula-safe CSV download."""
    with closing(db()) as con:
        trip, _ = load(con, tid)
    people = {m['id']: m['name'] for m in trip['members']}
    stops = {s['id']: s['name'] for s in trip['stops'] + trip['archived']}
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(('Expense ID', 'Expense', 'Category', 'Local time', 'Time zone', 'Stop', 'Currency',
                     'Total minor units', 'Payer', 'Participant', 'Share minor units', 'Fixed', 'Override', 'Audience', 'Notes'))
    for expense in sorted(trip['expenses'], key=lambda item: item['when']):
        for member_id, share in expense['shares'].items():
            values = (expense['id'], expense['title'], expense['category'], local_time(expense['when'], trip['zone']),
                      trip['zone'], stops.get(expense['stop'], ''), trip['currency'], expense['amount'],
                      people[expense['payer']], people[member_id], share, bool(expense.get('fixed')),
                      bool(expense.get('override')), expense.get('audience', 'selected'), expense.get('notes', ''))
            writer.writerow(spreadsheet_cell(value) for value in values)
    return Response(output.getvalue(), mimetype='text/csv',
                    headers={'Content-Disposition': 'attachment; filename="tripsplit-expenses.csv"'})

def local_time(when,zone):
    """Format an ISO-8601 UTC timestamp in the trip's local time zone."""
    return datetime.fromisoformat(when).astimezone(ZoneInfo(zone)).strftime('%Y-%m-%d %H:%M:%S')

def upi_payment(payee, minor_units):
    """Build a UPI deep link for settling an INR balance in minor units."""
    return 'upi://pay?' + urlencode({
        'pa': payee['upi'], 'pn': payee['name'], 'am': f'{minor_units // 100}.{minor_units % 100:02}',
        'cu': 'INR', 'tn': 'TripSplit settlement',
    }, quote_via=quote)


def workspace_map(trip, stops, spending):
    """Build map markers with active route order and archived spending history."""
    stop_order = {stop['id']: index for index, stop in enumerate(trip['stops'], start=1)}
    memory_counts = Counter(memory['stop'] for memory in trip['memories'])
    photos = {stop_id: stop_photo(stop['name']) for stop_id, stop in stops.items()}
    points = [
        dict(
            id=stop_id,
            name=stop['name'],
            coords=stop['coords'],
            active=stop_id in stop_order,
            index=stop_order.get(stop_id, 0),
            total=d.format_money(spending[stop_id], trip['currency']),
            memories=memory_counts[stop_id],
            photo=photos[stop_id],
        )
        for stop_id, stop in stops.items()
    ]
    return dict(map_points=points, map_stop_photos=photos, map_recommendations=route_recommendations(trip['stops']))


@app.route('/trip/<tid>')
def workspace(tid, *, section=None, stop_id=None, discover_values=None):
    """Render a trip workspace tab with ledger totals, invites, and map/discovery state."""
    # -- 1. Load trip access and resolve active tab/query context --
    with closing(db()) as con:
        trip, actor = load(con, tid)
    section = section or request.args.get('tab', 'Overview')
    if section not in TABS:
        abort(404)
    default_stop = trip.get('discover_stop', '') if section == 'Discover' else ''
    active_stop = request.args.get('stop', default_stop) if stop_id is None else stop_id
    edit_expense_id = request.args.get('edit') if section == 'Expenses' else None
    discover_values = discover_values or {'kind': 'Sights', 'destination': '', 'preferences': ''}
    now = d.now()

    # -- 2. Renew expired invites lazily when an eligible member opens the Members tab --
    if section == 'Members' and int(time.time()) >= trip['invite_expires'] and can_share_invite(trip, actor, now):
        with closing(db()) as con, con:
            database.begin_write(con)
            # Recheck under the write lock so concurrent requests reuse the same new invite.
            trip, actor = load(con, tid)
            now = d.now()
            timestamp = int(time.time())
            if timestamp >= trip['invite_expires'] and can_share_invite(trip, actor, now):
                d.renew_invite(trip, timestamp)
                d.record_activity(trip, actor, 'Renewed the expired invite')
                save(con, trip)

    # -- 3. Compute ledger report, settlements, and tab-specific context --
    writable = can_share_invite(trip, actor, now)
    share_url = invite_link(trip) if section == 'Members' and writable else None
    qr_src = 'data:image/svg+xml;base64,' + b64encode(invite_svg(share_url)).decode('ascii') if share_url else None
    stats = d.report(trip)
    currency, zone = trip['currency'], trip['zone']
    payments, optimal_settlement = d.settlement(stats['net']) if section == 'Settlement' else ([], True)
    people = {member['id']: member for member in trip['members']}
    first_day, last_day = date.fromisoformat(trip['start']), date.fromisoformat(trip['end'])
    today = datetime.fromisoformat(now).astimezone(ZoneInfo(zone)).date()
    trip_days = (last_day - first_day).days + 1
    elapsed_trip_days = min(trip_days, max(0, (today - first_day).days + 1))
    successors = [
        member for member in trip['members'] if member['id'] != actor and d.eligible(member, now)
    ] if section == 'Members' and actor == trip['admin'] else []
    invite_expires = datetime.fromtimestamp(trip['invite_expires'], tz=timezone.utc).isoformat()
    stops = {stop['id']: stop for stop in trip['archived'] + trip['stops']}
    map_context = workspace_map(trip, stops, stats['places']) if section == 'Map' else {}
    invite_code = trip['invite'].upper()

    # -- 4. Template formatting helpers --
    def local(when):
        return local_time(when, zone)

    def expense_periods(member):
        return [(local(joined).replace(' ', 'T'), local(left).replace(' ', 'T') if left else '')
                for joined, left in d.membership_periods(member)]

    def duration(arrival, departure):
        start = datetime.fromisoformat(d.instant(arrival, zone))
        end = datetime.fromisoformat(d.instant(departure, zone))
        return str(end - start)

    return render_template(
        'trip.html', t=trip, actor=actor, people=people, stops=stops, stats=stats, section=section, tabs=TABS,
        categories=d.CATEGORIES, modes=d.MODES, money=lambda units: d.format_money(units, currency),
        local=local, current=local(now).replace(' ', 'T'),
        writable=writable, payments=payments,
        eligible_now={member['id'] for member in trip['members'] if d.eligible(member, now)},
        successors=successors, expense_periods=expense_periods,
        optimal_settlement=optimal_settlement, duration=duration,
        precision=d.PRECISION[currency], active_stop=active_stop,
        expense_presets=EXPENSE_PRESETS, discover_presets=DISCOVER_PRESETS,
        new_stop=request.args.get('new_stop','').strip()[:150],
        trip_days=trip_days, elapsed_trip_days=elapsed_trip_days,
        edit_expense_id=edit_expense_id,
        invite_active=int(time.time()) < trip['invite_expires'], invite_expires=invite_expires,
        share_url=share_url, qr_src=qr_src,
        display_code='-'.join(invite_code[index:index + 4] for index in range(0, len(invite_code), 4)),
        payment_links={(payer, payee): upi_payment(people[payee], units) for payer, payee, units in payments
                       if currency == 'INR' and payer == actor and people[payee].get('upi')},
        currency_text=lambda amount: d.money_input(amount, currency),
        category_chart=[{'label': label, 'amount': amount} for label, amount in stats['categories'].items()],
        discover_values=discover_values,
        **map_context,
    )

@app.post('/trip/<tid>/update')
def update(tid):
    """Apply a version-checked workspace update, hashing any new guest PIN before locking."""
    form = request.form
    section = form.get('tab', 'Overview')
    # Signed-in accounts authenticate via account credentials and never bind guest recovery PINs.
    guest_pin_key = None if g.account else app.secret_key
    precomputed_pin_hash = None
    if form.get('action') == 'member-details' and guest_pin_key is not None and form.get('pin'):
        with closing(db()) as connection:
            trip, actor = load(connection, tid)
        now = d.now()
        member = next(member for member in trip['members'] if member['id'] == actor)
        if trip['closed'] or not d.eligible(member, now):
            abort(403)
        if str(trip['version']) != form.get('version'):
            flash('Another change was saved. Review the updated trip and reapply your edit.')
            return tab(tid, section)
        try:
            precomputed_pin_hash = prepare_guest_pin_hash(trip, actor, form, guest_pin_key)
        except ValueError as error:
            flash(str(error))
            return tab(tid, section)

    with closing(db()) as connection, connection:
        # Authorize, check the version, and save under the same write lock.
        database.begin_write(connection)
        trip, actor = load(connection, tid)
        now = d.now()
        member = next(member for member in trip['members'] if member['id'] == actor)
        if trip['closed'] or not d.eligible(member, now):
            abort(403)
        if str(trip['version']) != form.get('version'):
            flash('Another change was saved. Review the updated trip and reapply your edit.')
            return tab(tid, section)
        try:
            result = apply_update(
                trip, member, form, now,
                guest_pin_key=guest_pin_key,
                guest_pin_hash=precomputed_pin_hash,
            )
        except (ValueError, OverflowError) as error:
            flash(str(error))
            return tab(tid, section)

        d.record_activity(trip, actor, result.activity)
        save(connection, trip)
    if result.notice:
        flash(result.notice, result.category)
    return tab(tid, section)


@app.post('/trip/<tid>/discover')
def discover(tid):
    """Run quota-bounded place discovery around a stop and render curated or live ideas."""
    with closing(db()) as con:
        t, actor = load(con, tid)
    stop = next((s for s in t['stops'] if s['id'] == request.form.get('stop')), None)
    selected_kind = request.form.get('kind', 'Sights')
    if stop is None or selected_kind not in SEARCH_CATEGORIES:
        abort(400)

    preferences = request.form.get('preferences', '').strip()[:300]
    destination = request.form.get('destination', '').strip()[:120]
    if request.form.get('edit'):
        # Reopen the search form with its input intact without charging a live request.
        return workspace(
            tid, section='Discover', stop_id=stop['id'],
            discover_values=dict(destination=destination, preferences=preferences, kind=selected_kind),
        )
    quick = request.form.get('quick', '')
    quick_prompt = ''
    for label, kind, prompt in DISCOVER_PRESETS:
        if quick == label:
            selected_kind, quick_prompt = kind, prompt
            break
    city, kind = resolve_request(stop['name'], destination, preferences, selected_kind, quick=bool(quick_prompt))
    key = os.environ.get('GEMINI_API_KEY', '').strip()
    live_configured = bool(key or os.environ.get('GOOGLE_PLACES_API_KEY', '').strip())
    live_allowed = False
    if live_configured:
        with closing(db()) as con:
            live_allowed = reserve_discovery(
                con,
                g.user,
                app.config['DISCOVER_USER_LIMIT'],
                app.config['DISCOVER_GLOBAL_LIMIT'],
                secret=app.secret_key,
                address=request.remote_addr,
                per_peer=app.config['DISCOVER_USER_LIMIT'] if not g.account else min(
                    app.config['DISCOVER_GLOBAL_LIMIT'],
                    app.config['DISCOVER_USER_LIMIT'] * 2,
                ),
            )
    prompt = ' '.join(part for part in (quick_prompt, preferences) if part)
    choice = suggest(city, kind, prompt, key) if key and live_allowed else None
    query = f"{choice['search'] if choice else kind} in {city}"
    cards = discover_places(city, kind, query, choice, allow_live=live_allowed)
    save_stop = stop if normalize(city) == normalize(stop['name']) else next(
        (item for item in t['stops'] if normalize(city) == normalize(item['name'])), None
    )
    writable = not t['closed'] and any(m['id'] == actor and d.eligible(m, d.now()) for m in t['members'])
    return render_template(
        'ideas.html', t=t, city=city, kind=kind, choice=choice, configured=bool(key), cards=cards,
        stop=stop, save_stop=save_stop, query=query, search=maps_link(query), writable=writable,
        limit_reached=live_configured and not live_allowed,
        preferences=preferences, destination=destination,
        map_recommendations=search_recommendations(cards, city, kind, save_stop),
        actor=actor,
    )

if __name__=='__main__':
    app.run(host='127.0.0.1',port=int(os.environ.get('PORT', 8000)), debug=False, request_handler=PrivateRequestHandler)
