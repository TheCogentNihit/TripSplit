import csv
import hmac
import io
import json
import os
import re
import secrets
import time
from base64 import b64encode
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
from werkzeug.exceptions import TooManyRequests
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash
from . import database, domain as d
from .accounts import (
    DEMO_ISSUER, DEMO_PROFILES, SCHEMA as ACCOUNT_SCHEMA, account_workspace, demo_account, demo_workspace,
    ensure_demo_workspaces, register_accounts, replace_session, signed_in_account, start_browser_session,
)
from .discovery import SEARCH_CATEGORIES, discover_places, maps_link, normalize, resolve_request, suggest
from .map_recommendations import route_recommendations, search_recommendations
from .place_photos import DEMO_COVERS, stop_photo
from .security import (
    CONTENT_SECURITY_POLICY, RATE_SCHEMA, PrivateRequestHandler, limit_public_action,
    reserve_discovery, signing_key,
)
from .site_config import SITE
from .travel_data import DISCOVER_PRESETS, EXPENSE_PRESETS, TRIP_PRESETS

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
INVITE_LIFETIME = 7 * 24 * 60 * 60

TABS = ('Overview','Route','Expenses','Map','Discover','Memories','Members','Settlement','Activity')

def db():
    return database.connect(state, database_url)


def init_db():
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
            expires = int(time.time()) + INVITE_LIFETIME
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
    if request.endpoint in {'static', 'service_worker'}:
        return
    token = session.get('account_token')
    g.account = signed_in_account(db, token) if token else None
    if token and g.account is None:
        session.pop('account_token', None)
        session.pop('csrf', None)
    g.user = g.account.id if g.account else session.setdefault('user', d.uid())
    session.setdefault('csrf',secrets.token_urlsafe(24))
    session.permanent = True
    if request.method in {'POST', 'PUT', 'PATCH', 'DELETE'}:
        supplied = request.form.get('csrf', '').encode()
        if not secrets.compare_digest(supplied, session['csrf'].encode()):
            abort(403)

@app.after_request
def headers(response):
    response.headers['X-Content-Type-Options']='nosniff'
    private_referrer = request.endpoint in {'join', 'join_by_code', 'invite_qr'} or request.blueprint == 'auth'
    response.headers['Referrer-Policy'] = 'no-referrer' if private_referrer else 'strict-origin-when-cross-origin'
    response.headers['X-Frame-Options'] = 'DENY'
    response.headers['Content-Security-Policy'] = CONTENT_SECURITY_POLICY
    response.headers['Permissions-Policy'] = 'geolocation=(self), camera=(), microphone=()'
    if request.endpoint != 'static':
        response.headers['Cache-Control']='no-store'
    return response

def load(con, tid):
    row = con.execute('SELECT data,member FROM trips JOIN access ON trip=id WHERE id=? AND "user"=?',(tid,g.user)).fetchone()
    if not row:
        abort(404)
    return json.loads(row[0]), row[1]

def save(con,t):
    d.refresh_automatic_expenses(t)
    t['version']+=1
    con.execute('UPDATE trips SET invite=?,data=? WHERE id=?',(t['invite'],json.dumps(t),t['id']))

def replace_trip_invite(trip):
    trip['invite'] = d.invite_code()
    trip['invite_expires'] = int(time.time()) + INVITE_LIFETIME


def can_share_invite(trip, actor, now):
    member = next(m for m in trip['members'] if m['id'] == actor)
    return not trip['closed'] and d.eligible(member, now)


def invite_link(trip):
    return url_for('join', code=trip['invite'], _external=True, _scheme='https' if hosted else None)


def invite_svg(link):
    return make_qr(link, image_factory=SvgPathFillImage).to_string()


def tab(tid,name='Overview'):
    return redirect(url_for('workspace',tid=tid,tab=name))

@app.get('/')
def start():
    if g.account:
        if g.account.issuer != DEMO_ISSUER:
            return redirect(url_for('home'))
        with closing(db()) as con:
            return tab(account_workspace(con, g.account), 'Discover')

    if request.method == 'HEAD':
        return redirect(url_for('home'))
    try:
        limit_public_action(db, app.secret_key, request.remote_addr, 'demo-entry', 60, 1500)
    except TooManyRequests:
        return redirect(url_for('home'))

    with closing(db()) as con, con:
        database.begin_write(con)
        trip_id = ensure_demo_workspaces(con)
        aman = demo_account(con, 'demo-aman')
        token = replace_session(con, aman.id)
    start_browser_session(token)
    return tab(trip_id, 'Discover')


@app.get('/home')
def home():
    featured_trip = None
    if g.account:
        with closing(db()) as con:
            featured_trip = account_workspace(con, g.account)
    return render_template('home.html', featured_trip=featured_trip, profiles=DEMO_PROFILES)

@app.get('/sw.js')
def service_worker():
    return send_from_directory(ROOT / 'public', 'sw.js', max_age=0)


@app.get('/trips')
def library():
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
    t['invite_expires'] = int(time.time()) + INVITE_LIFETIME
    d.record_activity(t, t['admin'], 'Created this trip')
    with closing(db()) as con, con:
        con.execute('INSERT INTO trips VALUES(?,?,?)',(t['id'],t['invite'],json.dumps(t)))
        con.execute('INSERT INTO access VALUES(?,?,?)',(g.user,t['id'],t['admin']))
    section=f.get('tab') if f.get('tab') in TABS else 'Overview'
    return tab(t['id'],section)

@app.route('/join', methods=['GET','POST'])
def join_by_code():
    if request.method == 'POST':
        code = re.sub(r'[\s-]+', '', request.form.get('code', '')).lower()
        if re.fullmatch(d.INVITE_PATTERN, code):
            return redirect(url_for('join', code=code))
        return render_template('join_code.html', error='Enter the join code shared by your trip group.'), 400
    return render_template('join_code.html')


@app.route('/join/<code>',methods=['GET','POST'])
def join(code):
    if not re.fullmatch(d.INVITE_PATTERN, code):
        abort(404)
    seat_action = request.form.get('seat') if not g.account else None
    if seat_action not in {'new', 'return'}:
        seat_action = None
    if request.method == 'POST':
        limit_public_action(db, app.secret_key, request.remote_addr, 'join', 100, 1000)
        if seat_action == 'return':
            with closing(db()) as con:
                known_invite = con.execute('SELECT 1 FROM trips WHERE invite=?', (code,)).fetchone()
            if not known_invite:
                abort(404)
            seat = request.form.get('display', '').strip().casefold()[:60]
            limit_public_action(db, app.secret_key, f'{code}:{seat}', 'guest-pin', 8, 600)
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
                d.rejoin(member, now)
                actor = member['id']
                event = 'Rejoined the trip'
            else:
                try:
                    who = d.member(request.form.get('display') or (g.account.name if g.account else ''), joined=now)
                    if guest_seats and seat_action:
                        pin = request.form.get('pin', '')
                        if not re.fullmatch(r'[0-9]{6}', pin):
                            raise ValueError('Enter a six-digit guest PIN.')
                        pin = pin_secret(t['id'], pin)
                        matching = [m for m in t['members'] if m['name'].casefold() == who['name'].casefold()]
                        if seat_action == 'return':
                            seat = next((m for m in matching if m.get('guest_pin')), None)
                            if not seat or not check_password_hash(seat['guest_pin'], pin):
                                raise ValueError('The guest name or PIN is incorrect.')
                            who = seat
                            if not d.eligible(who, now):
                                d.rejoin(who, now)
                        elif matching:
                            raise ValueError('That name already has a seat. Use its PIN or enter a different name.')
                        else:
                            who['guest_pin'] = generate_password_hash(pin)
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

def pin_secret(trip_id, pin):
    return hmac.digest(app.secret_key, f'{trip_id}:{pin}'.encode(), 'sha256').hex()


@app.get('/trip/<tid>/invite.svg')
def invite_qr(tid):
    with closing(db()) as con:
        trip, actor = load(con, tid)
    if not can_share_invite(trip, actor, d.now()) or int(time.time()) >= trip['invite_expires']:
        abort(404)
    return Response(invite_svg(invite_link(trip)), mimetype='image/svg+xml')


@app.post('/trip/<tid>/switch-guest')
def switch_guest(tid):
    if g.account:
        abort(403)
    with closing(db()) as con, con:
        database.begin_write(con)
        trip, actor = load(con, tid)
        member = next(m for m in trip['members'] if m['id'] == actor)
        if not member.get('guest_pin') or not (trip.get('demo') or trip.get('guest_seats')):
            abort(403)
        con.execute('DELETE FROM access WHERE "user"=?', (g.user,))
    session.clear()
    if not trip['closed'] and int(time.time()) < trip['invite_expires']:
        return redirect(url_for('join', code=trip['invite']))
    return redirect(url_for('join_by_code'))


@app.get('/trip/<tid>/version')
def trip_version(tid):
    with closing(db()) as con:
        trip, _ = load(con, tid)
    return {'version': trip['version']}


@app.get('/trip/<tid>/expenses.csv')
def expense_export(tid):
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
            writer.writerow(
                "'" + v if isinstance(v, str) and (v.startswith(('\t', '\r')) or v.lstrip(' \t\r').startswith(('=', '+', '-', '@'))) else v
                for v in values
            )
    return Response(output.getvalue(), mimetype='text/csv',
                    headers={'Content-Disposition': 'attachment; filename="tripsplit-expenses.csv"'})

def local_time(when,zone):
    return datetime.fromisoformat(when).astimezone(ZoneInfo(zone)).strftime('%Y-%m-%d %H:%M:%S')

def upi_payment(payee, minor_units):
    return 'upi://pay?' + urlencode({
        'pa': payee['upi'], 'pn': payee['name'], 'am': f'{minor_units // 100}.{minor_units % 100:02}',
        'cu': 'INR', 'tn': 'TripSplit settlement',
    }, quote_via=quote)

@app.route('/trip/<tid>')
def workspace(tid, *, section=None, stop_id=None, discover_values=None):
    with closing(db()) as con:
        t,actor=load(con,tid)
    section = section or request.args.get('tab', 'Overview')
    default_stop = t.get('discover_stop', '') if section == 'Discover' else ''
    active_stop = request.args.get('stop', default_stop) if stop_id is None else stop_id
    edit_expense_id = request.args.get('edit') if section == 'Expenses' else None
    discover_values = discover_values or {'kind': 'Sights', 'destination': '', 'preferences': ''}
    if section not in TABS:
        abort(404)
    now = d.now()
    if section == 'Members' and int(time.time()) >= t['invite_expires'] and can_share_invite(t, actor, now):
        with closing(db()) as con, con:
            database.begin_write(con)
            t, actor = load(con, tid)
            now = d.now()
            if int(time.time()) >= t['invite_expires'] and can_share_invite(t, actor, now):
                replace_trip_invite(t)
                d.record_activity(t, actor, 'Renewed the expired invite')
                save(con, t)
    writable = can_share_invite(t, actor, now)
    share_url = invite_link(t) if section == 'Members' and writable else None
    qr_src = 'data:image/svg+xml;base64,' + b64encode(invite_svg(share_url)).decode('ascii') if share_url else None
    stats=d.report(t)
    payments, optimal_settlement = d.settlement(stats['net']) if section == 'Settlement' else ([], True)
    people={m['id']:m for m in t['members']}
    first_day, last_day = date.fromisoformat(t['start']), date.fromisoformat(t['end'])
    today = datetime.fromisoformat(now).astimezone(ZoneInfo(t['zone'])).date()
    trip_days = (last_day - first_day).days + 1
    elapsed_trip_days = min(trip_days, max(0, (today - first_day).days + 1))
    successors = [
        member for member in t['members'] if member['id'] != actor and d.eligible(member, now)
    ] if section == 'Members' and actor == t['admin'] else []
    invite_expires = datetime.fromtimestamp(t['invite_expires'], tz=timezone.utc).isoformat()
    stops={s['id']:s for s in t['archived']+t['stops']}
    map_stop_photos = {sid: stop_photo(s['name']) for sid, s in stops.items()} if section == 'Map' else {}

    def local(when):
        return local_time(when, t['zone'])

    def expense_periods(member):
        return [(local(joined).replace(' ', 'T'), local(left).replace(' ', 'T') if left else '')
                for joined, left in d.membership_periods(member)]

    return render_template('trip.html',t=t,actor=actor,people=people,stops=stops,stats=stats,section=section,tabs=TABS,
        categories=d.CATEGORIES,modes=d.MODES, money=lambda v:d.format_money(v,t['currency']),
        local=local,current=local(now).replace(' ','T'),
        writable=writable, payments=payments,
        eligible_now={m['id'] for m in t['members'] if d.eligible(m, now)},
        successors=successors, expense_periods=expense_periods,
        optimal_settlement=optimal_settlement,
        duration=lambda a,b:str(datetime.fromisoformat(d.instant(b,t['zone']))-datetime.fromisoformat(d.instant(a,t['zone']))),
        map_points=[dict(id=s['id'],name=s['name'],coords=s['coords'],active=s in t['stops'],index=(t['stops'].index(s)+1 if s in t['stops'] else 0),
            total=d.format_money(stats['places'][s['id']],t['currency']), memories=sum(m['stop']==s['id'] for m in t['memories']),
            photo=map_stop_photos[s['id']]) for s in stops.values()] if section=='Map' else [],
        map_stop_photos=map_stop_photos,
        map_recommendations=route_recommendations(t['stops']) if section=='Map' else [],
        precision=d.PRECISION[t['currency']], active_stop=active_stop,
        expense_presets=EXPENSE_PRESETS, discover_presets=DISCOVER_PRESETS,
        new_stop=request.args.get('new_stop','').strip()[:150],
        trip_days=trip_days, elapsed_trip_days=elapsed_trip_days,
        edit_expense_id=edit_expense_id,
        invite_active=int(time.time()) < t['invite_expires'], invite_expires=invite_expires,
        share_url=share_url, qr_src=qr_src,
        display_code='-'.join(t['invite'][i:i+4].upper() for i in range(0,len(t['invite']),4)),
        payment_links={(a,b): upi_payment(people[b], n) for a,b,n in payments
                       if t['currency'] == 'INR' and a == actor and people[b].get('upi')},
        currency_text=lambda amount: d.money_input(amount, t['currency']),
        category_chart=[{'label': label, 'amount': amount} for label, amount in stats['categories'].items()],
        discover_values=discover_values)

def edit_route(t,f,action):
    stops=t['stops']
    old={(a['id'],b['id']):mode for a,b,mode in zip(stops,stops[1:],t['modes'])}
    if action=='add-stop':
        s=d.stop(f['name'])
    else:
        s=next((s for s in stops if s['id']==f['id']),None)
        if s is None:
            raise ValueError('Stop no longer exists.')
    if action in ('add-stop','edit-stop'):
        s['name']=d.required(f['name'],'a stop name')
        s['notes']=f.get('notes','')[:2000]
        s['arrival'], s['departure']=f.get('arrival',''),f.get('departure','')
        for v in (s['arrival'],s['departure']):
            if v:
                d.instant(v,t['zone'])
        if s['arrival'] and s['departure'] and s['arrival']>s['departure']:
            raise ValueError('Departure must follow arrival.')
        lat,lon=f.get('lat',''),f.get('lon','')
        if lat or lon:
            a,b=float(lat),float(lon)
            if not(-90<=a<=90 and -180<=b<=180):
                raise ValueError('Check latitude and longitude.')
            s['coords']=[a,b]
        else:
            s['coords']=d.COORDS.get(s['name'].casefold())
        if action=='edit-stop':
            stops.remove(s)
        stops.insert(max(0,min(len(stops),int(f['position'])-1)),s)
    elif action=='remove-stop':
        if len(stops)<=2:
            raise ValueError('Keep at least an origin and destination.')
        stops.remove(s)
        t['archived'].append(s)
    elif action=='mode':
        index=stops.index(s)
        if index>=len(t['modes']) or f['mode'] not in d.MODES:
            raise ValueError('Choose a route leg and travel mode.')
        t['modes'][index]=f['mode']
        return
    t['modes']=[old.get((a['id'],b['id']),d.MODES[0]) for a,b in zip(stops,stops[1:])]

@app.post('/trip/<tid>/update')
def update(tid):
    f=request.form
    section=f.get('tab','Overview')
    with closing(db()) as con, con:
        database.begin_write(con)
        t,actor=load(con,tid)
        now = d.now()
        member = next(m for m in t['members'] if m['id'] == actor)
        if t['closed'] or not d.eligible(member, now):
            abort(403)
        if str(t['version'])!=f.get('version'):
            flash('Another change was saved. Review the updated trip and reapply your edit.')
            return tab(tid,section)
        action=f['action']
        if action in ('close','leave','settings','rotate-invite') and actor!=t['admin']:
            abort(403)
        try:
            event = {
                'add-stop':'Added a route stop', 'edit-stop':'Edited a route stop', 'remove-stop':'Removed a route stop',
                'mode':'Changed a travel mode', 'close':'Closed the trip', 'leave-trip':'Left the trip',
                'rotate-invite':'Replaced the invite', 'settings':'Updated trip settings',
                'save-place':'Saved a suggested place', 'memory':'Pinned a memory',
            }.get(action)
            if action in ('add-stop','edit-stop','remove-stop','mode'):
                edit_route(t,f,action)
            elif action in ('expense', 'edit-expense', 'delete-expense'):
                existing = None
                if action != 'expense':
                    existing = next((e for e in t['expenses'] if e['id'] == f.get('id')), None)
                    if not existing:
                        abort(404)
                    if actor not in {t['admin'], existing.get('author', existing['payer'])}:
                        abort(403)
                if action == 'delete-expense':
                    t['expenses'].remove(existing)
                    event = 'Removed an expense'
                else:
                    expense = d.add_expense(t,actor,f,existing)
                    event = ('Edited ' if existing else 'Logged ') + expense['title']
            elif action=='save-place':
                s=next((s for s in t['stops'] if s['id']==f['stop']),None)
                if not s:
                    raise ValueError('Choose an active stop.')
                place=d.required(f['place'],'a place name')
                if place not in s.setdefault('saved',[]):
                    s['saved'].append(place)
            elif action=='memory':
                if f['stop'] not in {s['id'] for s in t['stops']}:
                    raise ValueError('Choose an active stop.')
                t['memories'].append(dict(stop=f['stop'],text=d.required(f['text'],'a memory',1200),when=d.now(),author=actor))
            elif action=='rotate-invite':
                replace_trip_invite(t)
                flash('The new invite link, code, and QR are ready to share.')
            elif action=='close':
                t['closed']=now
                flash('Trip closed. Your final settlement is ready.', 'settled')
            elif action == 'leave-trip':
                if t.get('demo'):
                    abort(403)
                if actor == t['admin']:
                    active = {
                        m['id'] for m in t['members'] if m['id'] != actor and d.eligible(m, now)
                    }
                    if active:
                        successor = f.get('successor')
                        if successor not in active:
                            raise ValueError('Choose an active member as the new admin before leaving.')
                        t['admin'] = successor
                    else:
                        t['closed'] = now
                member['left'] = now
                flash('You left the trip. Your previous expenses and settlement are still available.')
            elif action=='leave':
                m=next((m for m in t['members'] if m['id']==f['member']),None)
                if not m or m['id']==actor:
                    raise ValueError('Choose a non-admin member.')
                when=d.instant(f['left'],t['zone']) if f.get('left') else now
                if when<m['joined']:
                    raise ValueError('Departure must follow joining.')
                m['left']=when
                event = f"Set departure for {m['name']}"
            elif action=='member-details':
                m = next((m for m in t['members'] if m['id'] == f.get('member')), None)
                if not m or (actor != m['id'] and actor != t['admin']):
                    abort(403)
                name = d.required(f.get('display'), 'a member name', 60)
                if any(other['id'] != m['id'] and other['name'].casefold() == name.casefold()
                       and (m.get('guest_pin') or other.get('guest_pin')) for other in t['members']):
                    raise ValueError('A guest seat already uses that name.')
                upi = f.get('upi', '').strip()
                if upi and not re.fullmatch(r'[a-zA-Z0-9._+-]{1,100}@[a-zA-Z0-9.-]{2,64}', upi):
                    raise ValueError('Enter a UPI ID such as name@bank or leave it blank.')
                m.update(name=name, upi=upi)
                pin = f.get('pin', '')
                if not g.account and actor == m['id'] and pin and (t.get('demo') or t.get('guest_seats')):
                    if not re.fullmatch(r'[0-9]{6}', pin):
                        raise ValueError('Enter a six-digit guest PIN.')
                    if any(other['id'] != m['id'] and other['name'].casefold() == name.casefold() for other in t['members']):
                        raise ValueError('Choose a unique guest name before setting a PIN.')
                    m['guest_pin'] = generate_password_hash(pin_secret(t['id'], pin))
                event = 'Updated member details'
            elif action=='settings':
                t['name']=d.required(f['name'],'a trip name')
                if date.fromisoformat(f['start'])>date.fromisoformat(f['end']):
                    raise ValueError('Check the trip dates.')
                t.update(start=f['start'],end=f['end'])
                if 'guest_seats' in f:
                    t['guest_seats'] = f.get('guest_seats') == '1'
            else:
                abort(400)
        except (ValueError,OverflowError) as err:
            flash(str(err))
            return tab(tid,section)
        if event:
            d.record_activity(t, actor, event)
        save(con,t)
    return tab(tid,section)

@app.post('/trip/<tid>/discover')
def discover(tid):
    with closing(db()) as con:
        t, actor = load(con, tid)
    stop = next((s for s in t['stops'] if s['id'] == request.form.get('stop')), None)
    selected_kind = request.form.get('kind', 'Sights')
    if stop is None or selected_kind not in SEARCH_CATEGORIES:
        abort(400)

    preferences = request.form.get('preferences', '').strip()[:300]
    destination = request.form.get('destination', '').strip()[:120]
    if request.form.get('edit'):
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
