"""Apply workspace actions to a trip after the route has checked its version."""

import re
import time
from datetime import date
from typing import NamedTuple

from werkzeug.exceptions import abort
from werkzeug.security import generate_password_hash

from . import domain
from .security import guest_pin_secret


class UpdateResult(NamedTuple):
    """Describe activity and feedback to publish after the action succeeds."""
    activity: str
    notice: str = ''
    category: str = 'message'


ROUTE_ACTIONS = {
    'add-stop': 'Added a route stop',
    'edit-stop': 'Edited a route stop',
    'remove-stop': 'Removed a route stop',
    'mode': 'Changed a travel mode',
}
EXPENSE_ACTIONS = {'expense', 'edit-expense', 'delete-expense'}
# 'leave' lets an admin set another member's departure; 'leave-trip' lets the acting member leave.
ADMIN_ACTIONS = {'close', 'leave', 'settings', 'rotate-invite'}
UPI_ID_PATTERN = re.compile(r'[a-zA-Z0-9._+-]{1,100}@[a-zA-Z0-9.-]{2,64}')


def _update_route(trip, action, form):
    """Apply stop additions, edits, removals, or leg travel-mode changes."""
    stops = trip['stops']
    stop = None
    if action != 'add-stop':
        stop = next((item for item in stops if item['id'] == form['id']), None)
        if stop is None:
            raise ValueError('Stop no longer exists.')

    if action == 'mode':
        index = stops.index(stop)
        if index >= len(trip['modes']) or form['mode'] not in domain.MODES:
            raise ValueError('Choose a route leg and travel mode.')
        trip['modes'][index] = form['mode']
        return

    # A mode belongs to a pair of stops, so it survives moves of unrelated stops.
    previous_modes = {
        (start['id'], end['id']): mode
        for start, end, mode in zip(stops, stops[1:], trip['modes'])
    }
    if action == 'remove-stop':
        if len(stops) <= 2:
            raise ValueError('Keep at least an origin and destination.')
        stops.remove(stop)
        trip['archived'].append(stop)
    else:
        fields = _stop_fields(form, trip['zone'])
        position = int(form['position']) - 1
        if action == 'add-stop':
            stop = domain.stop(fields['name'])
        else:
            stops.remove(stop)
        stop.update(fields)
        stops.insert(max(0, min(len(stops), position)), stop)

    trip['modes'] = [
        previous_modes.get((start['id'], end['id']), domain.MODES[0])
        for start, end in zip(stops, stops[1:])
    ]


def _stop_fields(form, zone):
    """Validate and normalize stop name, schedule instants, coordinates, and notes."""
    name = domain.required(form['name'], 'a stop name')
    arrival = form.get('arrival', '')
    departure = form.get('departure', '')
    for value in (arrival, departure):
        if value:
            domain.instant(value, zone)
    if arrival and departure and arrival > departure:
        raise ValueError('Departure must follow arrival.')

    latitude, longitude = form.get('lat', ''), form.get('lon', '')
    coords = domain.COORDS.get(name.casefold())
    if latitude or longitude:
        lat, lon = float(latitude), float(longitude)
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise ValueError('Check latitude and longitude.')
        coords = [lat, lon]
    return dict(name=name, arrival=arrival, departure=departure, coords=coords, notes=form.get('notes', '')[:2000])


def _update_expense(trip, actor, action, form):
    """Create, edit, or delete an expense while enforcing author/admin ownership."""
    existing = None
    if action != 'expense':
        existing = next((expense for expense in trip['expenses'] if expense['id'] == form.get('id')), None)
        if existing is None:
            abort(404)
        # Older expenses predate the author field and use the recorded payer.
        if actor not in {trip['admin'], existing.get('author', existing['payer'])}:
            abort(403)

    if action == 'delete-expense':
        trip['expenses'].remove(existing)
        return 'Removed an expense'
    expense = domain.add_expense(trip, actor, form, existing)
    return ('Edited ' if existing else 'Logged ') + expense['title']


def _record_stop_detail(trip, actor, action, form):
    """Pin a memory or save a discovered place onto an active trip stop."""
    stop = next((item for item in trip['stops'] if item['id'] == form['stop']), None)
    if stop is None:
        raise ValueError('Choose an active stop.')
    if action == 'memory':
        text = domain.required(form['text'], 'a memory', 1200)
        trip['memories'].append(dict(stop=stop['id'], text=text, when=domain.now(), author=actor))
        return 'Pinned a memory'

    place = domain.required(form['place'], 'a place name')
    saved_places = stop.setdefault('saved', [])
    if place not in saved_places:
        saved_places.append(place)
    return 'Saved a suggested place'


def _leave_trip(trip, member, successor, now):
    """Mark the acting member as departed, handing off admin or closing if needed."""
    if trip.get('demo'):
        abort(403)
    actor = member['id']
    if actor == trip['admin']:
        # Hand an open trip to an active traveler, or close it for the last admin.
        active = {person['id'] for person in trip['members'] if person['id'] != actor and domain.eligible(person, now)}
        if active:
            if successor not in active:
                raise ValueError('Choose an active member as the new admin before leaving.')
            trip['admin'] = successor
        else:
            trip['closed'] = now
    member['left'] = now


def _set_departure(trip, actor, form, now):
    """Record an admin-specified departure instant for another trip member."""
    member = next((person for person in trip['members'] if person['id'] == form['member']), None)
    if member is None or member['id'] == actor:
        raise ValueError('Choose a non-admin member.')
    departure = domain.instant(form['left'], trip['zone']) if form.get('left') else now
    if departure < member['joined']:
        raise ValueError('Departure must follow joining.')
    member['left'] = departure
    return f"Set departure for {member['name']}"


def _validate_member_details(trip, actor, form):
    """Validate member-detail fields and return (member, name, upi, matching_names)."""
    member = next((person for person in trip['members'] if person['id'] == form.get('member')), None)
    if member is None or actor not in {member['id'], trip['admin']}:
        abort(403)
    name = domain.required(form.get('display'), 'a member name', 60)
    matching_names = [
        person for person in trip['members']
        if person['id'] != member['id'] and person['name'].casefold() == name.casefold()
    ]
    # Returning guests use their name and PIN to recover one unambiguous seat.
    if any(member.get('guest_pin') or person.get('guest_pin') for person in matching_names):
        raise ValueError('A guest seat already uses that name.')
    upi = form.get('upi', '').strip()
    if upi and not UPI_ID_PATTERN.fullmatch(upi):
        raise ValueError('Enter a UPI ID such as name@bank or leave it blank.')
    return member, name, upi, matching_names


def prepare_guest_pin_hash(trip, actor, form, guest_pin_key):
    """Validate member details and hash a guest PIN outside the database write lock."""
    if guest_pin_key is None or form.get('member') != actor or not form.get('pin'):
        return None
    if not (trip.get('demo') or trip.get('guest_seats')):
        return None
    _, _, _, matching_names = _validate_member_details(trip, actor, form)
    keyed_pin = guest_pin_secret(guest_pin_key, trip['id'], form['pin'])
    if matching_names:
        raise ValueError('Choose a unique guest name before setting a PIN.')
    return generate_password_hash(keyed_pin)


def _update_member_details(trip, actor, form, guest_pin_key, guest_pin_hash=None):
    """Update a member's display name, UPI handle, and optional guest recovery PIN."""
    member, name, upi, matching_names = _validate_member_details(trip, actor, form)
    pin = form.get('pin', '')
    if guest_pin_key is not None and actor == member['id'] and pin and (trip.get('demo') or trip.get('guest_seats')):
        if guest_pin_hash is None:
            keyed_pin = guest_pin_secret(guest_pin_key, trip['id'], pin)
            if matching_names:
                raise ValueError('Choose a unique guest name before setting a PIN.')
            guest_pin_hash = generate_password_hash(keyed_pin)
        elif matching_names:
            raise ValueError('Choose a unique guest name before setting a PIN.')
        member['guest_pin'] = guest_pin_hash
    member.update(name=name, upi=upi)


def _update_settings(trip, form):
    """Update trip title, date range, and optional guest-seat setting."""
    name = domain.required(form['name'], 'a trip name')
    start, end = form['start'], form['end']
    if date.fromisoformat(start) > date.fromisoformat(end):
        raise ValueError('Check the trip dates.')
    trip.update(name=name, start=start, end=end)
    if 'guest_seats' in form:
        trip['guest_seats'] = form['guest_seats'] == '1'


def apply_update(trip, member, form, now, *, guest_pin_key=None, guest_pin_hash=None):
    """Validate and apply one action, returning its activity and optional notice."""
    actor, action = member['id'], form['action']
    if action in ADMIN_ACTIONS and actor != trip['admin']:
        abort(403)

    if action in ROUTE_ACTIONS:
        _update_route(trip, action, form)
        return UpdateResult(ROUTE_ACTIONS[action])
    if action in EXPENSE_ACTIONS:
        return UpdateResult(_update_expense(trip, actor, action, form))
    if action in {'save-place', 'memory'}:
        return UpdateResult(_record_stop_detail(trip, actor, action, form))
    if action == 'rotate-invite':
        domain.renew_invite(trip, int(time.time()))
        return UpdateResult('Replaced the invite', 'The new invite link, code, and QR are ready to share.')
    if action == 'close':
        trip['closed'] = now
        return UpdateResult('Closed the trip', 'Trip closed. Your final settlement is ready.', 'settled')
    if action == 'leave-trip':
        # Self-departure stays outside ADMIN_ACTIONS so any member (or last admin) can exit.
        _leave_trip(trip, member, form.get('successor'), now)
        return UpdateResult('Left the trip', 'You left the trip. Your previous expenses and settlement are still available.')
    if action == 'leave':
        return UpdateResult(_set_departure(trip, actor, form, now))
    if action == 'member-details':
        _update_member_details(trip, actor, form, guest_pin_key, guest_pin_hash=guest_pin_hash)
        return UpdateResult('Updated member details')
    if action == 'settings':
        _update_settings(trip, form)
        return UpdateResult('Updated trip settings')
    abort(400)
