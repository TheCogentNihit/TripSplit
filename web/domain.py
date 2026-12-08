"""Trip records and deterministic accounting."""
import json
from pathlib import Path
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from secrets import choice, token_hex
import re
from zoneinfo import ZoneInfo

from .travel_data import TRIP_PRESETS

MODES = ('Car/cab', 'Bus', 'Train', 'Flight', 'Bike/two-wheeler', 'Walking')
CATEGORIES = ('Stay', 'Food', 'Transport', 'Activities', 'Shopping', 'Other')
PRECISION = {'INR': 2, 'USD': 2, 'EUR': 2, 'GBP': 2, 'JPY': 0, 'KWD': 3, 'AED': 2, 'SGD': 2}
SYMBOLS = dict(zip(PRECISION, ('₹', '$', '€', '£', '¥', 'KD ', 'AED ', 'S$')))
INVITE_ALPHABET = '0123456789abcdefghjkmnpqrstvwxyz'
INVITE_PATTERN = rf'(?:[{INVITE_ALPHABET}]{{12}}|[a-f0-9]{{24}})'
COORDS = {'delhi': (28.6139,77.209), 'jaipur': (26.9124,75.7873), 'ajmer': (26.4499,74.6399), 'pushkar': (26.49,74.55), 'udaipur': (24.5854,73.7125),
          'siliguri': (26.72, 88.43), 'gangtok': (27.3183, 88.62), 'pelling': (27.3028, 88.2344),
          'ravangla': (27.3075, 88.363), 'nalanda': (25.136, 85.446), 'rajgir': (25.03, 85.42),
          'iit patna (bihta)': (25.5425, 84.856), 'bomdila': (27.2645, 92.4195), 'dirang': (27.36, 92.235),
          'tawang': (27.586, 91.8594), 'jaisalmer': (26.9157, 70.9083), 'konark': (19.8875, 86.0943),
          'puri': (19.8135, 85.8312), 'sarnath': (25.376, 83.024), 'ramnagar': (25.2716, 83.027)}

COORDS = {**json.loads(Path(__file__).with_name('cities.json').read_text()), **COORDS}

def uid():
    return token_hex(12)

def invite_code():
    return ''.join(choice(INVITE_ALPHABET) for _ in range(12))

def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')

def instant(value, zone):
    when = datetime.fromisoformat(value)
    tz = ZoneInfo(zone)
    if when.tzinfo is None:
        when = when.replace(tzinfo=tz)
    utc = when.astimezone(timezone.utc)
    utc.astimezone(tz)
    return utc.isoformat(timespec='seconds')

def required(value, label, limit=150):
    value = (value or '').strip()
    if not value or len(value) > limit:
        raise ValueError(f'Enter {label} (up to {limit} characters).')
    return value

def stop(name, **values):
    name = required(name, 'a stop name')
    return dict(id=uid(), name=name, coords=COORDS.get(name.casefold()), arrival='', departure='', notes='', **values)

def member(name, joined=None):
    return dict(id=uid(), name=required(name,'a member name',60), joined=joined or now(), left='')

def new_trip(name, owner, origin, destination, start, end, currency, zone):
    if date.fromisoformat(start) > date.fromisoformat(end):
        raise ValueError('The end date must follow the start date.')
    if currency not in PRECISION:
        raise ValueError('Choose a supported currency.')
    ZoneInfo(zone)
    first, last = stop(origin), stop(destination)
    return dict(id=uid(), name=required(name,'a trip name'), currency=currency, zone=zone, start=start, end=end,
                admin=owner['id'], invite=invite_code(), closed=False, version=1, members=[owner], stops=[first,last],
                modes=[MODES[0]], archived=[], expenses=[], memories=[])

def trip_from_form(form, owner):
    preset_id = form.get('preset', '')
    preset = TRIP_PRESETS.get(preset_id)
    if preset_id and preset is None:
        raise ValueError('Choose an available trip template.')

    zone = form.get('zone') or 'Asia/Kolkata'
    currency = form.get('currency') or 'INR'
    start = form.get('start')
    end = form.get('end')
    if preset:
        start = start or datetime.now(ZoneInfo(zone)).date().isoformat()
        end = end or (date.fromisoformat(start) + timedelta(days=preset['days'] - 1)).isoformat()
    if not start or not end:
        raise ValueError('Choose a start and end date.')
    name = form.get('name') or (preset['name'] if preset else '')
    origin = form.get('origin') or (preset['stops'][0] if preset else '')
    destination = form.get('destination') or (preset['stops'][-1] if preset else '')
    trip = new_trip(name, owner, origin, destination, start, end, currency, zone)
    if preset:
        trip['stops'][1:1] = [stop(name) for name in preset['stops'][1:-1]]
        trip['modes'] = list(preset['modes'])
    return trip


def money(value, currency):
    scale = PRECISION[currency]
    try:
        number = Decimal(value)
        if not number.is_finite() or number < 0 or number > 10**11:
            raise ValueError('Enter a valid amount.')
        units = number * 10**scale
        if units != units.to_integral_value():
            raise ValueError(f'Use at most {scale} decimal places.')
        return int(units)
    except (InvalidOperation, TypeError):
        raise ValueError('Enter a valid amount.') from None

def format_money(units, currency):
    digits = PRECISION[currency]
    return f'{SYMBOLS[currency]}{Decimal(units).scaleb(-digits):,.{digits}f}'

def money_input(units, currency):
    return str(Decimal(units).scaleb(-PRECISION[currency]))

def membership_periods(member):
    return [*member.get('past_memberships', ()), (member['joined'], member['left'])]


def eligible(member, when):
    return any(joined <= when and (not left or when < left) for joined, left in membership_periods(member))


def rejoin(member, when):
    member.setdefault('past_memberships', []).append((member['joined'], member['left']))
    member.update(joined=when, left='')

def equal_shares(amount, participants):
    participants = sorted(participants)
    base, extra = divmod(amount, len(participants))
    return {member: base + (index < extra) for index, member in enumerate(participants)}


def refresh_automatic_expenses(trip):
    if trip['closed']:
        return
    for expense in trip['expenses']:
        if expense.get('audience') == 'auto':
            eligible_members = [member['id'] for member in trip['members'] if eligible(member, expense['when'])]
            expense['shares'] = equal_shares(expense['amount'], eligible_members or [expense['payer']])


def add_expense(trip, actor, form, existing=None):
    when = instant(form['when'],trip['zone'])
    amount = money(form['amount'],trip['currency'])
    selected = sorted(set(form.getlist('participants')))
    people = {m['id']:m for m in trip['members']}
    audience = 'auto' if form.get('audience') == 'auto' else 'selected'
    if audience == 'auto':
        if form['split'] != 'Equal':
            raise ValueError('Automatic participation requires an equal split.')
        selected = [i for i, member in people.items() if eligible(member, when)] or [form['payer']]
    if not amount or not selected:
        raise ValueError('Enter a positive amount and select participants.')
    if form['payer'] not in people or set(selected) - people.keys() or form['category'] not in CATEGORIES:
        raise ValueError('Choose trip members and an expense category.')
    override = audience == 'selected' and any(not eligible(people[i],when) for i in selected)
    if override and (actor != trip['admin'] or not form.get('override')):
        raise ValueError('These participants were outside the trip at that time. An admin can confirm an override.')
    if form['split'] == 'Exact':
        shares = {i:money(form.get('exact_'+i),trip['currency']) for i in selected}
        if sum(shares.values()) != amount:
            raise ValueError('Exact shares must add up to the expense total.')
    elif form['split'] == 'Equal':
        shares = equal_shares(amount, selected)
    elif form['split'] == 'Shares':
        weights = {i: form.get('weight_'+i, '1') for i in selected}
        if any(not re.fullmatch(r'[1-9][0-9]{0,3}|10000', value) for value in weights.values()):
            raise ValueError('Enter whole-number weights from 1 to 10000.')
        total_weight = sum(map(int, weights.values()))
        portions = {i: divmod(amount * int(weights[i]), total_weight) for i in selected}
        shares = {i: part for i, (part, _) in portions.items()}
        remainder = amount - sum(shares.values())
        for i in sorted(selected, key=lambda i: (-portions[i][1], i))[:remainder]:
            shares[i] += 1
    else:
        raise ValueError('Choose Equal, Exact, or Shares.')
    location = form.get('stop','')
    if location and location not in {s['id'] for s in trip['stops']} and not (existing and existing['stop'] == location):
        raise ValueError('Select an existing stop.')
    expense = dict(id=existing['id'] if existing else uid(), title=required(form['title'],'an expense title'),
        amount=amount, when=when, category=form['category'], payer=form['payer'], shares=shares, stop=location,
        fixed=bool(form.get('fixed')), override=override, split=form['split'], audience=audience,
        notes=(form.get('notes') or '').strip()[:600], author=existing.get('author', actor) if existing else actor)
    if form['split'] == 'Shares':
        expense['weights'] = {i: int(weight) for i, weight in weights.items()}
    if existing is None:
        trip['expenses'].append(expense)
    else:
        trip['expenses'][trip['expenses'].index(existing)] = expense
    return expense

def record_activity(trip, actor, description):
    events = trip.setdefault('activity', [])
    events.append(dict(actor=actor, text=description, when=now()))
    del events[:-200]

def report(trip):
    paid, used, categories, days, places = (Counter() for _ in range(5))
    for e in trip['expenses']:
        paid[e['payer']] += e['amount']
        used.update(e['shares'])
        categories[e['category']] += e['amount']
        day = datetime.fromisoformat(e['when']).astimezone(ZoneInfo(trip['zone'])).date().isoformat()
        days[day] += e['amount']
        places[e['stop']] += e['amount']
    net = {m['id']:paid[m['id']] - used[m['id']] for m in trip['members']}
    return dict(total=sum(paid.values()), paid=paid, used=used, net=net, categories=categories, days=dict(sorted(days.items())), places=places)

def settlement(net):
    waiting = defaultdict(list)
    result = []
    for person, balance in sorted(net.items()):
        if not balance:
            continue
        if waiting[-balance]:
            counterpart = waiting[-balance].pop()
            debtor, creditor = (person, counterpart) if balance < 0 else (counterpart, person)
            result.append((debtor, creditor, abs(balance)))
        else:
            waiting[balance].append(person)
    # An exact opposite pair can be settled independently without increasing the minimum.
    people = sorted(person for group in waiting.values() for person in group)

    def match(group):
        remaining = {i:net[i] for i in group}
        payments = []
        while remaining:
            debtor = min(remaining,key=remaining.get)
            creditor = max(remaining,key=remaining.get)
            amount = min(-remaining[debtor],remaining[creditor])
            payments.append((debtor,creditor,amount))
            remaining[debtor] += amount
            remaining[creditor] -= amount
            remaining = {i:v for i,v in remaining.items() if v}
        return payments

    if len(people) > 18:
        return result + match(people), False
    # Maximize disjoint zero-sum groups using the best ordering of each subset.
    sums = [0] * (1 << len(people))
    counts = bytearray(len(sums))
    chosen = bytearray(len(sums))
    for mask in range(1,len(sums)):
        bit = mask & -mask
        sums[mask] = sums[mask ^ bit] + net[people[bit.bit_length()-1]]
        available = mask
        best = -1
        while available:
            bit = available & -available
            count = counts[mask ^ bit]
            if count >= best:
                best = count
                chosen[mask] = bit.bit_length() - 1
            available ^= bit
        counts[mask] = best + (sums[mask] == 0)
    mask, group = len(sums)-1, []
    while mask:
        i = chosen[mask]
        group.append(people[i])
        mask ^= 1 << i
        if sums[mask] == 0:
            result.extend(match(group))
            group = []
    return result, True


def transfers(net):
    return settlement(net)[0]

def demo():
    people = [member(n,'2026-12-01T00:00:00+00:00') for n in ('Aman','Riya','Karan','Neha')]
    people[-1]['joined'] = '2026-12-04T00:00:00+00:00'
    t = new_trip('Rajasthan Trip',people[0],'Delhi','Udaipur','2026-12-01','2026-12-06','INR','Asia/Kolkata')
    t['members'] = people
    t['stops'][1:1] = [stop('Jaipur'),stop('Pushkar')]
    t['modes'] = ['Train','Car/cab','Bus']
    for title,cat,amt,day,payer,count,point in [('Jaipur hotel','Stay',900000,1,0,3,1),('Dinner in Jaipur','Food',240000,2,1,3,1),('Scooter rental','Transport',120000,4,2,4,2)]:
        t['expenses'].append(dict(id=uid(),title=title,category=cat,amount=amt,when=f'2026-12-0{day}T12:00:00+00:00',payer=people[payer]['id'],shares={m['id']:amt//count for m in people[:count]},stop=t['stops'][point]['id'],fixed=cat=='Stay',override=False))
    t['memories']=[dict(stop=t['stops'][1]['id'],text='The pink façade of Hawa Mahal in the early light.',author=people[0]['id'],when='2026-12-02T02:00:00+00:00')]
    return t
