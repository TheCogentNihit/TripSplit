import json
import os
import re
import secrets
import time
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dotenv import load_dotenv
from flask import Flask, abort, flash, g, redirect, render_template, request, session, url_for
from psycopg import ProgrammingError
from psycopg.conninfo import conninfo_to_dict
from werkzeug.middleware.proxy_fix import ProxyFix
from . import database, domain as d
from .accounts import (
    DEMO_PROFILES, SCHEMA as ACCOUNT_SCHEMA, account_workspace, demo_workspace, ensure_demo_workspaces,
    register_accounts, signed_in_account,
)
from .demo_trips import COLLECTION
from .discovery import SEARCH_CATEGORIES, discover_places, maps_link, normalize, resolve_request, suggest
from .map_recommendations import route_recommendations, search_recommendations
from .place_photos import stop_photo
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
if hosted:
    if not database_url or not os.environ.get('TRIPSPLIT_SECRET_KEY'):
        raise ValueError('Hosted TripSplit requires DATABASE_URL and TRIPSPLIT_SECRET_KEY.')
    if not trusted_hosts or any(host in loopback.split(',') or host.startswith('.') for host in trusted_hosts):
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

TABS = ('Overview','Route','Expenses','Map','Discover','Memories','Members','Settlement')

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
    if request.endpoint == 'static':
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
    private_referrer = request.endpoint == 'join' or request.blueprint == 'auth'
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
    t['version']+=1
    con.execute('UPDATE trips SET invite=?,data=? WHERE id=?',(t['invite'],json.dumps(t),t['id']))

def tab(tid,name='Overview'):
    return redirect(url_for('workspace',tid=tid,tab=name))

@app.get('/')
def home():
    featured_trip = None
    if g.account:
        with closing(db()) as con:
            featured_trip = account_workspace(con, g.account)
    return render_template('home.html', featured_trip=featured_trip, profiles=DEMO_PROFILES)


@app.get('/trips')
def library():
    with closing(db()) as con:
        trips = [
            json.loads(row[0]) for row in con.execute(
                'SELECT data FROM trips JOIN access ON trip=id WHERE "user"=?', (g.user,)
            )
        ]
    trips.sort(key=lambda trip: trip['created_at'], reverse=True)
    campus_demos = [trip for trip in trips if trip.get('demo_collection') == COLLECTION]
    other_trips = [trip for trip in trips if trip.get('demo_collection') != COLLECTION]
    return render_template(
        'library.html', trips=other_trips, campus_demos=campus_demos,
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
        except (ValueError,ZoneInfoNotFoundError) as err:
            flash(str(err))
            return redirect(url_for('library', _anchor='create'))
    t['created_at'] = time.time_ns()
    t['invite_expires'] = int(time.time()) + INVITE_LIFETIME
    with closing(db()) as con, con:
        con.execute('INSERT INTO trips VALUES(?,?,?)',(t['id'],t['invite'],json.dumps(t)))
        con.execute('INSERT INTO access VALUES(?,?,?)',(g.user,t['id'],t['admin']))
    section=f.get('tab') if f.get('tab') in TABS else 'Overview'
    return tab(t['id'],section)

@app.route('/join/<code>',methods=['GET','POST'])
def join(code):
    if not re.fullmatch(r'[a-f0-9]{24}', code):
        abort(404)
    if request.method == 'POST':
        limit_public_action(db, app.secret_key, request.remote_addr, 'join', 100, 1000)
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
        needs_account = not t.get('demo') and not g.account
        if request.method=='POST' and not t['closed']:
            if needs_account:
                return redirect(url_for('auth.login', next=url_for('join', code=code)))
            if member:
                d.rejoin(member, now)
            else:
                try:
                    who = d.member(request.form.get('display') or (g.account.name if g.account else ''), joined=now)
                except ValueError as err:
                    flash(str(err))
                    return redirect(url_for('join', code=code))
                t['members'].append(who)
                con.execute('INSERT INTO access VALUES(?,?,?)',(g.user,t['id'],who['id']))
            save(con,t)
            return tab(t['id'])
    return render_template('join.html', trip=t, invite_code=code, needs_account=needs_account, rejoining=member is not None)

def local_time(when,zone):
    return datetime.fromisoformat(when).astimezone(ZoneInfo(zone)).strftime('%Y-%m-%d %H:%M:%S')

@app.route('/trip/<tid>')
def workspace(tid, *, section=None, stop_id=None, discover_values=None):
    with closing(db()) as con:
        t,actor=load(con,tid)
    section = section or request.args.get('tab', 'Overview')
    default_stop = t.get('discover_stop', '') if section == 'Discover' else ''
    active_stop = request.args.get('stop', default_stop) if stop_id is None else stop_id
    discover_values = discover_values or {'kind': 'Sights', 'destination': '', 'preferences': ''}
    if section not in TABS:
        abort(404)
    stats=d.report(t)
    payments, optimal_settlement = d.settlement(stats['net']) if section == 'Settlement' else ([], True)
    people={m['id']:m for m in t['members']}
    now = d.now()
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
        writable=not t['closed'] and d.eligible(people[actor],now), payments=payments,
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
        invite_active=int(time.time()) < t['invite_expires'], invite_expires=invite_expires,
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
            if action in ('add-stop','edit-stop','remove-stop','mode'):
                edit_route(t,f,action)
            elif action=='expense':
                d.add_expense(t,actor,f)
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
                t['invite'] = d.uid()
                t['invite_expires'] = int(time.time()) + INVITE_LIFETIME
                flash('The new invite link is ready to share.')
            elif action=='close':
                t['closed']=now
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
                when=d.instant(f['left'],t['zone'])
                if when<m['joined']:
                    raise ValueError('Departure must follow joining.')
                m['left']=when
            elif action=='settings':
                t['name']=d.required(f['name'],'a trip name')
                from datetime import date
                if date.fromisoformat(f['start'])>date.fromisoformat(f['end']):
                    raise ValueError('Check the trip dates.')
                t.update(start=f['start'],end=f['end'])
            else:
                abort(400)
        except (ValueError,OverflowError) as err:
            flash(str(err))
            return tab(tid,section)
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
                con, g.user, app.config['DISCOVER_USER_LIMIT'], app.config['DISCOVER_GLOBAL_LIMIT'],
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
