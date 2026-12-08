"""Regression checks for shared-trip updates, concurrency, currencies, and exact ledger arithmetic."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from functools import lru_cache
from random import Random
from unittest.mock import patch
from werkzeug.datastructures import MultiDict

from web import domain as d
from web import app as server

class AccountingTests(unittest.TestCase):
    def test_sample_report_and_settlement(self):
        t=d.demo()
        stats=d.report(t)
        self.assertEqual(stats['total'],1260000)
        self.assertEqual(list(stats['net'].values()),[490000,-170000,-290000,-30000])
        self.assertEqual(stats['places'][t['stops'][1]['id']],1140000)
        self.assertEqual(len(d.transfers(stats['net'])),3)

    def test_minimum_number_and_clearance(self):
        rng=Random(35)
        for _ in range(70):
            balances=[rng.randint(-20,20) for _ in range(6)]
            balances.append(-sum(balances))
            net=dict(enumerate(balances))
            @lru_cache(None)
            def brute(values):
                if not values:
                    return 0
                a,*rest=values
                return 1+min(brute(tuple(sorted(v for v in rest[:i]+[v+a]+rest[i+1:] if v))) for i,v in enumerate(rest) if a*v<0)
            payments=d.transfers(net)
            self.assertEqual(len(payments),brute(tuple(sorted(v for v in balances if v))))
            for a,b,amount in payments:
                net[a]+=amount
                net[b]-=amount
            self.assertFalse(any(net.values()))

    def test_large_group_exact_pairs_reduce_transfer_count(self):
        balances = [-9, -8, -4, 8, 7, 6] + [-100, 100] * 4
        net = dict(enumerate(balances))
        payments, optimal = d.settlement(net)
        self.assertTrue(optimal)
        self.assertEqual(len(payments), 8)
        for debtor, creditor, amount in payments:
            net[debtor] += amount
            net[creditor] -= amount
        self.assertFalse(any(net.values()))

    def test_large_unmatched_group_flags_bounded_fallback(self):
        net = {**dict.fromkeys(range(18), -1), 18: 18}
        payments, optimal = d.settlement(net)
        self.assertFalse(optimal)
        self.assertEqual(sum(amount for _, _, amount in payments), 18)

    def test_eighteen_balances_split_into_six_zero_sum_groups(self):
        pairs = [(7, 22), (14, 25), (24, 16), (23, 11), (27, 7), (6, 26)]
        net = dict(enumerate(balance for a, b in pairs for balance in (-a, -b, a + b)))
        payments, optimal = d.settlement(net)
        self.assertTrue(optimal)
        self.assertEqual(len(payments), 12)
        for debtor, creditor, units in payments:
            net[debtor] += units
            net[creditor] -= units
        self.assertFalse(any(net.values()))

    def test_weighted_splits_round_to_the_total(self):
        trip = d.demo()
        a, b, c = (m['id'] for m in trip['members'][:3])
        form = MultiDict(dict(when='2026-12-02T12:00', amount='100.01', payer=a, category='Food',
                              title='Lunch', split='Shares'))
        form.setlist('participants', [a,b,c])
        form['weight_'+a] = '2'
        expense = d.add_expense(trip, a, form)
        self.assertEqual(expense['shares'], {a:5001,b:2500,c:2500})
        form['weight_'+a] = '0'
        with self.assertRaisesRegex(ValueError, 'whole-number weights'):
            d.add_expense(trip, a, form)

    def test_automatic_splits_follow_departure_and_close(self):
        trip = d.demo()
        owner, leaver = trip['members'][:2]
        form = MultiDict(dict(when='2026-12-05T12:00', amount='100', payer=owner['id'], category='Food',
                              title='Future lunch', split='Equal', audience='auto'))
        automatic = d.add_expense(trip, owner['id'], form)
        self.assertIn(leaver['id'], automatic['shares'])
        leaver['left'] = '2026-12-05T00:00:00+00:00'
        d.refresh_automatic_expenses(trip)
        self.assertNotIn(leaver['id'], automatic['shares'])
        self.assertIn(leaver['id'], trip['expenses'][0]['shares'])
        self.assertEqual(sum(automatic['shares'].values()), 10000)
        trip['closed'] = d.now()
        leaver['left'] = ''
        d.refresh_automatic_expenses(trip)
        self.assertNotIn(leaver['id'], automatic['shares'])

    def test_membership_and_rounding(self):
        t=d.demo()
        ids=[m['id'] for m in t['members']]
        f=MultiDict(dict(when='2026-12-02T12:00',amount='100.00',payer=ids[0],category='Food',title='Lunch',split='Equal'))
        f.setlist('participants',ids)
        with self.assertRaises(ValueError):
            d.add_expense(t,ids[0],f)
        f.setlist('participants',ids[:3])
        d.add_expense(t,ids[0],f)
        self.assertEqual(sorted(t['expenses'][-1]['shares'].values()),[3333,3333,3334])
        f['split']='Exact'
        for i in ids[:3]:
            f['exact_'+i]='30'
        with self.assertRaises(ValueError):
            d.add_expense(t,ids[0],f)
        f['exact_'+ids[1]]='40'
        d.add_expense(t,ids[0],f)
        self.assertEqual(t['expenses'][-1]['shares'][ids[1]],4000)
        t['members'][1]['left']=d.instant(f['when'],t['zone'])
        self.assertFalse(d.eligible(t['members'][1],t['members'][1]['left']))
        f['override']='on'
        with self.assertRaises(ValueError):
            d.add_expense(t,ids[2],f)
        d.add_expense(t,ids[0],f)
        self.assertTrue(t['expenses'][-1]['override'])

    def test_currencies_and_money_bounds(self):
        self.assertEqual(d.PRECISION['JPY'], 0)
        self.assertEqual(d.money('500', 'JPY'), 500)
        self.assertEqual(d.format_money(500, 'JPY'), '¥500')
        with self.assertRaisesRegex(ValueError, '0 decimal places'):
            d.money('10.5', 'JPY')

        self.assertEqual(d.PRECISION['KWD'], 3)
        self.assertEqual(d.money('1.234', 'KWD'), 1234)
        self.assertEqual(d.format_money(1234, 'KWD'), 'KD 1.234')
        with self.assertRaisesRegex(ValueError, '3 decimal places'):
            d.money('1.2345', 'KWD')

        self.assertEqual(d.money('0', 'INR'), 0)
        trip = d.demo()
        owner_id = trip['members'][0]['id']
        zero_form = MultiDict(dict(
            when='2026-12-02T12:00', amount='0', payer=owner_id, category='Food',
            title='Free snack', split='Equal',
        ))
        zero_form.setlist('participants', [owner_id])
        with self.assertRaisesRegex(ValueError, 'positive amount'):
            d.add_expense(trip, owner_id, zero_form)

        for invalid in ('-1', '100000000001', '100000000000.01', 'NaN', 'Infinity'):
            with self.subTest(invalid=invalid):
                with self.assertRaisesRegex(ValueError, 'valid amount'):
                    d.money(invalid, 'INR')

    def test_automatic_split_empty_roster_fallback_and_exact_rejection(self):
        trip = d.demo()
        payer = trip['members'][0]['id']
        early_form = MultiDict(dict(
            when='2026-11-01T10:00', amount='150', payer=payer, category='Food',
            title='Advance booking', split='Equal', audience='auto',
        ))
        early_expense = d.add_expense(trip, payer, early_form)
        self.assertEqual(early_expense['shares'], {payer: 15000})

        future_form = MultiDict(dict(
            when='2026-12-05T12:00', amount='200', payer=payer, category='Food',
            title='Everyone left', split='Equal', audience='auto',
        ))
        future_expense = d.add_expense(trip, payer, future_form)
        for member in trip['members']:
            member['left'] = '2026-12-05T00:00:00+00:00'
        d.refresh_automatic_expenses(trip)
        self.assertEqual(future_expense['shares'], {payer: 20000})

        exact_auto = MultiDict(dict(
            when='2026-12-02T12:00', amount='100', payer=payer, category='Food',
            title='Invalid auto exact', split='Exact', audience='auto',
        ))
        with self.assertRaisesRegex(ValueError, 'equal split'):
            d.add_expense(trip, payer, exact_auto)

class TripTemplateTests(unittest.TestCase):
    def test_preset_populates_stops_modes_and_dates_without_demo_data(self):
        owner = d.member('Test traveler')
        trip = d.trip_from_form({'preset': 'sikkim', 'start': '2026-12-20'}, owner)
        self.assertEqual(trip['name'], 'Sikkim hill trip')
        self.assertEqual(trip['end'], '2026-12-24')
        self.assertEqual([stop['name'] for stop in trip['stops']], ['Siliguri', 'Gangtok', 'Ravangla', 'Pelling'])
        self.assertTrue(all(stop['coords'] for stop in trip['stops']))
        self.assertEqual(trip['modes'], ['Car/cab'] * 3)
        self.assertEqual(trip['expenses'], [])
        self.assertEqual(trip['members'], [owner])

    def test_preset_preserves_custom_name_endpoints_and_dates(self):
        trip = d.trip_from_form(
            {'preset': 'rajasthan', 'name': 'Our trip', 'origin': 'Agra', 'destination': 'Jodhpur',
             'start': '2026-12-20', 'end': '2026-12-27'},
            d.member('Test traveler'),
        )
        self.assertEqual((trip['name'], trip['end']), ('Our trip', '2026-12-27'))
        self.assertEqual([stop['name'] for stop in trip['stops']], ['Agra', 'Jaipur', 'Ajmer', 'Pushkar', 'Jodhpur'])


class CollaborationTests(unittest.TestCase):
    def test_two_sessions_and_closure(self):
        with tempfile.TemporaryDirectory() as temp:
            from pathlib import Path
            with patch.object(server,'state',Path(temp)):
                server.init_db()
                admin=server.app.test_client()
                guest=server.app.test_client()
                def token(client):
                    client.get('/home')
                    with client.session_transaction() as session:
                        return session['csrf']
                a,b=token(admin),token(guest)
                response=admin.post('/create',data={'csrf':a,'demo':'1'})
                path=response.location.split('?')[0]
                self.assertEqual(guest.get(path).status_code,404)
                def trip():
                    with server.db() as con:
                        return json.loads(con.execute('SELECT data FROM trips').fetchone()[0])
                joined=guest.post('/join/'+trip()['invite'],data={'csrf':b,'display':'Guest'})
                self.assertEqual(joined.status_code,302)
                self.assertEqual(len(trip()['members']),5)
                def update(client,csrf,action,**values):
                    data={'csrf':csrf,'action':action,'version':trip()['version'],'tab':'Route'}
                    return client.post(path+'/update',data={**data,**values})
                self.assertEqual(update(guest,b,'close').status_code,403)
                version=trip()['version']
                update(guest,b,'add-stop',name='Ajmer',position=3)
                self.assertEqual([s['name'] for s in trip()['stops']],['Delhi','Jaipur','Ajmer','Pushkar','Udaipur'])
                update(admin,a,'add-stop',name='Stale',position=3,version=version)
                self.assertEqual(len(trip()['stops']),5)
                update(admin,a,'mode',id=trip()['stops'][1]['id'],mode='Bike/two-wheeler')
                self.assertIn('Bike/two-wheeler',guest.get(path+'?tab=Route').text)
                update(guest,b,'memory',stop=trip()['stops'][2]['id'],text='Sunset')
                self.assertIn('Sunset',admin.get(path+'?tab=Map').text)
                update(admin,a,'close')
                self.assertTrue(trip()['closed'])
                self.assertEqual(update(guest,b,'memory',stop=trip()['stops'][0]['id'],text='Late').status_code,403)
                self.assertIn('Final transfers',admin.get(path+'?tab=Settlement').text)

    def test_boundary_timestamps_do_not_overflow_workspace_or_csv(self):
        with self.assertRaises(OverflowError):
            d.instant('9999-12-31T23:00:00+00:00', 'Asia/Kolkata')
        with self.assertRaises(OverflowError):
            d.instant('0001-01-01T01:00:00+00:00', 'America/New_York')
        with tempfile.TemporaryDirectory() as temp:
            from pathlib import Path
            with patch.object(server, 'state', Path(temp)):
                server.init_db()
                admin = server.app.test_client()
                admin.get('/home')
                with admin.session_transaction() as session:
                    csrf = session['csrf']
                path = admin.post('/create', data={'csrf': csrf, 'demo': '1'}).location.split('?')[0]
                with server.db() as con:
                    trip = json.loads(con.execute('SELECT data FROM trips').fetchone()[0])
                res = admin.post(path + '/update', data={
                    'csrf': csrf, 'version': trip['version'], 'action': 'expense', 'tab': 'Expenses',
                    'title': 'Boundary', 'amount': '10', 'category': 'Food', 'when': '9999-12-31T23:00:00+00:00',
                    'payer': trip['admin'], 'split': 'Equal', 'participants': [trip['admin']],
                })
                self.assertEqual(res.status_code, 302)
                self.assertEqual(admin.get(path + '?tab=Expenses').status_code, 200)
                self.assertEqual(admin.get(path + '/expenses.csv').status_code, 200)


class WorkspaceEdgeCaseTests(unittest.TestCase):
    """Verify concurrency control, circular settlement, creation, route, expense, and member edge cases."""

    def setUp(self):
        contexts = ExitStack()
        self.addCleanup(contexts.close)
        state = Path(contexts.enter_context(tempfile.TemporaryDirectory()))
        contexts.enter_context(patch.object(server, 'state', state))
        server.init_db()

    @staticmethod
    def csrf(client):
        client.get('/home')
        with client.session_transaction() as session:
            return session['csrf']

    def register(self, client, username, display=None):
        password = f'secure password for {username}'
        response = client.post('/auth/register', data={
            'csrf': self.csrf(client), 'username': username, 'display': display or username.capitalize(),
            'password': password, 'confirm': password,
        })
        self.assertEqual(response.status_code, 302)
        return self.csrf(client)

    @staticmethod
    def load_trip(trip_id):
        with closing(server.db()) as con:
            return json.loads(con.execute('SELECT data FROM trips WHERE id=?', (trip_id,)).fetchone()[0])

    def create_account_trip(self, client, csrf, **overrides):
        data = {
            'csrf': csrf, 'name': 'Test Trip', 'display': 'Owner', 'origin': 'Delhi',
            'destination': 'Jaipur', 'start': '2026-12-10', 'end': '2026-12-15',
            'currency': 'INR', 'zone': 'Asia/Kolkata', **overrides,
        }
        res = client.post('/create', data=data)
        self.assertEqual(res.status_code, 302)
        path = res.location.split('?')[0]
        return path, path.rsplit('/', 1)[1]

    def test_concurrent_updates_serialize_and_reject_stale_version(self):
        admin = server.app.test_client()
        guest = server.app.test_client()
        admin_csrf = self.csrf(admin)
        guest_csrf = self.csrf(guest)

        path = admin.post('/create', data={'csrf': admin_csrf, 'demo': '1'}).location.split('?')[0]
        trip_id = path.rsplit('/', 1)[1]
        initial = self.load_trip(trip_id)
        joined = guest.post(f"/join/{initial['invite']}", data={'csrf': guest_csrf, 'display': 'Guest'})
        self.assertEqual(joined.status_code, 302)

        before = self.load_trip(trip_id)
        barrier = threading.Barrier(2)

        def submit(client, csrf, stop_name):
            barrier.wait(timeout=5)
            return client.post(
                path + '/update',
                data={
                    'csrf': csrf, 'version': before['version'], 'tab': 'Route',
                    'action': 'add-stop', 'name': stop_name, 'position': '3',
                },
                follow_redirects=True,
            )

        with ThreadPoolExecutor(max_workers=2) as pool:
            first_future = pool.submit(submit, admin, admin_csrf, 'Ajmer')
            second_future = pool.submit(submit, guest, guest_csrf, 'Bikaner')
            responses = [first_future.result(timeout=10), second_future.result(timeout=10)]

        self.assertEqual([r.status_code for r in responses], [200, 200])
        after = self.load_trip(trip_id)
        self.assertEqual(after['version'], before['version'] + 1)
        self.assertEqual(len(after['stops']), len(before['stops']) + 1)

        stop_names = {s['name'] for s in after['stops']}
        self.assertEqual(len(stop_names & {'Ajmer', 'Bikaner'}), 1)

        conflict_msg = 'Another change was saved. Review the updated trip and reapply your edit.'
        conflicts = [r for r in responses if conflict_msg in r.text]
        self.assertEqual(len(conflicts), 1)

    def test_circular_three_person_debt_settles_with_zero_transfers(self):
        owner = server.app.test_client()
        bob_client = server.app.test_client()
        carol_client = server.app.test_client()
        owner_csrf = self.register(owner, 'alice1', 'Alice')
        bob_csrf = self.register(bob_client, 'bob2', 'Bob')
        carol_csrf = self.register(carol_client, 'carol3', 'Carol')

        path, trip_id = self.create_account_trip(owner, owner_csrf)
        invite = self.load_trip(trip_id)['invite']
        self.assertEqual(bob_client.post(f'/join/{invite}', data={'csrf': bob_csrf, 'display': 'Bob'}).status_code, 302)
        self.assertEqual(carol_client.post(f'/join/{invite}', data={'csrf': carol_csrf, 'display': 'Carol'}).status_code, 302)

        trip = self.load_trip(trip_id)
        member_ids = [m['id'] for m in trip['members']]
        for idx, payer_id in enumerate(member_ids):
            trip = self.load_trip(trip_id)
            res = owner.post(path + '/update', data={
                'csrf': owner_csrf, 'version': trip['version'], 'tab': 'Expenses', 'action': 'expense',
                'title': f'Round {idx}', 'amount': '30.00', 'category': 'Food',
                'when': f'2026-12-11T1{idx}:00', 'payer': payer_id, 'split': 'Equal',
                'participants': member_ids,
            })
            self.assertEqual(res.status_code, 302)

        final_trip = self.load_trip(trip_id)
        stats = d.report(final_trip)
        payments, optimal = d.settlement(stats['net'])
        self.assertTrue(optimal)
        self.assertEqual(payments, [])

        page = owner.get(path + '?tab=Settlement')
        self.assertEqual(page.status_code, 200)
        self.assertIn('Everyone is settled up.', page.text)

    def test_create_validation_errors(self):
        client = server.app.test_client()
        csrf = self.register(client, 'creator1')
        cases = [
            ({'start': '2026-12-20', 'end': '2026-12-10'}, 'The end date must follow the start date.'),
            ({'currency': 'BTC'}, 'Choose a supported currency.'),
            ({'zone': 'Invalid/Zone'}, 'Invalid/Zone'),
            ({'preset': 'nonexistent'}, 'Choose an available trip template.'),
        ]
        for overrides, expected_text in cases:
            with self.subTest(overrides=overrides):
                res = client.post('/create', data={
                    'csrf': csrf, 'name': 'Bad Trip', 'display': 'Creator', 'origin': 'Delhi',
                    'destination': 'Jaipur', 'start': '2026-12-10', 'end': '2026-12-15',
                    'currency': 'INR', 'zone': 'Asia/Kolkata', **overrides,
                }, follow_redirects=True)
                self.assertEqual(res.status_code, 200)
                self.assertIn(expected_text, res.text)

    def test_route_and_settings_edge_cases(self):
        client = server.app.test_client()
        csrf = self.register(client, 'routeadmin')
        path, trip_id = self.create_account_trip(client, csrf)

        # Cannot remove a stop when <= 2 stops remain.
        trip = self.load_trip(trip_id)
        res = client.post(path + '/update', data={
            'csrf': csrf, 'version': trip['version'], 'tab': 'Route',
            'action': 'remove-stop', 'id': trip['stops'][0]['id'],
        }, follow_redirects=True)
        self.assertIn('Keep at least an origin and destination.', res.text)
        self.assertEqual(len(self.load_trip(trip_id)['stops']), 2)

        # Invalid arrival > departure and out-of-range coordinates rejected.
        for bad_fields, msg in [
            ({'arrival': '2026-12-12T15:00', 'departure': '2026-12-12T10:00'}, 'Departure must follow arrival.'),
            ({'lat': '91', 'lon': '77'}, 'Check latitude and longitude.'),
            ({'lat': '28', 'lon': '-181'}, 'Check latitude and longitude.'),
        ]:
            with self.subTest(bad_fields=bad_fields):
                trip = self.load_trip(trip_id)
                err = client.post(path + '/update', data={
                    'csrf': csrf, 'version': trip['version'], 'tab': 'Route',
                    'action': 'add-stop', 'name': 'Agra', 'position': '2', **bad_fields,
                }, follow_redirects=True)
                self.assertIn(msg, err.text)

        # Invalid mode rejected.
        trip = self.load_trip(trip_id)
        bad_mode = client.post(path + '/update', data={
            'csrf': csrf, 'version': trip['version'], 'tab': 'Route',
            'action': 'mode', 'id': trip['stops'][0]['id'], 'mode': 'Submarine',
        }, follow_redirects=True)
        self.assertIn('Choose a route leg and travel mode.', bad_mode.text)

        # Reordering stops preserves existing adjacent stop-pair leg modes.
        for stop_name in ('Agra', 'Mathura'):
            trip = self.load_trip(trip_id)
            client.post(path + '/update', data={
                'csrf': csrf, 'version': trip['version'], 'tab': 'Route',
                'action': 'add-stop', 'name': stop_name, 'position': str(len(trip['stops'])),
            })
        trip = self.load_trip(trip_id)
        # Stops are [Delhi, Agra, Mathura, Jaipur]; set (Delhi->Agra)=Train, (Agra->Mathura)=Bus.
        client.post(path + '/update', data={
            'csrf': csrf, 'version': trip['version'], 'tab': 'Route',
            'action': 'mode', 'id': trip['stops'][0]['id'], 'mode': 'Train',
        })
        trip = self.load_trip(trip_id)
        client.post(path + '/update', data={
            'csrf': csrf, 'version': trip['version'], 'tab': 'Route',
            'action': 'mode', 'id': trip['stops'][1]['id'], 'mode': 'Bus',
        })
        trip = self.load_trip(trip_id)
        jaipur = trip['stops'][-1]
        # Move Jaipur to position 1 -> [Jaipur, Delhi, Agra, Mathura]; (Delhi->Agra) and (Agra->Mathura) stay Train & Bus.
        client.post(path + '/update', data={
            'csrf': csrf, 'version': trip['version'], 'tab': 'Route',
            'action': 'edit-stop', 'id': jaipur['id'], 'name': 'Jaipur', 'position': '1',
        })
        reordered = self.load_trip(trip_id)
        self.assertEqual([s['name'] for s in reordered['stops']], ['Jaipur', 'Delhi', 'Agra', 'Mathura'])
        self.assertEqual(reordered['modes'], ['Car/cab', 'Train', 'Bus'])

        # Settings update and start > end rejection.
        client.post(path + '/update', data={
            'csrf': csrf, 'version': reordered['version'], 'tab': 'Members', 'action': 'settings',
            'name': 'Renamed Trip', 'start': '2026-12-11', 'end': '2026-12-18', 'guest_seats': '1',
        })
        updated = self.load_trip(trip_id)
        self.assertEqual(updated['name'], 'Renamed Trip')
        self.assertTrue(updated['guest_seats'])
        bad_dates = client.post(path + '/update', data={
            'csrf': csrf, 'version': updated['version'], 'tab': 'Members', 'action': 'settings',
            'name': 'Renamed Trip', 'start': '2026-12-20', 'end': '2026-12-10',
        }, follow_redirects=True)
        self.assertIn('Check the trip dates.', bad_dates.text)

    def test_expense_ownership_and_missing_id(self):
        admin = server.app.test_client()
        member_client = server.app.test_client()
        admin_csrf = self.register(admin, 'expadmin')
        member_csrf = self.register(member_client, 'expmember')
        path, trip_id = self.create_account_trip(admin, admin_csrf)
        invite = self.load_trip(trip_id)['invite']
        member_client.post(f'/join/{invite}', data={'csrf': member_csrf, 'display': 'Member'})

        trip = self.load_trip(trip_id)
        for action in ('edit-expense', 'delete-expense'):
            missing = admin.post(path + '/update', data={
                'csrf': admin_csrf, 'version': trip['version'], 'tab': 'Expenses',
                'action': action, 'id': 'missing-expense-id',
            })
            self.assertEqual(missing.status_code, 404)

        admin.post(path + '/update', data={
            'csrf': admin_csrf, 'version': trip['version'], 'tab': 'Expenses', 'action': 'expense',
            'title': 'Admin Lunch', 'amount': '50', 'category': 'Food', 'when': '2026-12-12T12:00',
            'payer': trip['admin'], 'split': 'Equal', 'participants': [trip['admin']],
        })
        trip = self.load_trip(trip_id)
        expense_id = trip['expenses'][0]['id']
        for action in ('edit-expense', 'delete-expense'):
            forbidden = member_client.post(path + '/update', data={
                'csrf': member_csrf, 'version': trip['version'], 'tab': 'Expenses',
                'action': action, 'id': expense_id, 'title': 'Hijack', 'amount': '50',
                'category': 'Food', 'when': '2026-12-12T12:00', 'payer': trip['admin'],
                'split': 'Equal', 'participants': [trip['admin']],
            })
            self.assertEqual(forbidden.status_code, 403)

    def test_member_departure_details_guest_pin_and_last_admin_leave(self):
        admin = server.app.test_client()
        guest = server.app.test_client()
        admin_csrf = self.register(admin, 'memadmin')
        guest_csrf = self.csrf(guest)

        path, trip_id = self.create_account_trip(admin, admin_csrf)
        trip = self.load_trip(trip_id)
        # Enable guest seats so a guest can join and set a recovery PIN.
        admin.post(path + '/update', data={
            'csrf': admin_csrf, 'version': trip['version'], 'tab': 'Members',
            'action': 'settings', 'name': trip['name'], 'start': trip['start'],
            'end': trip['end'], 'guest_seats': '1',
        })
        trip = self.load_trip(trip_id)
        guest.post(f"/join/{trip['invite']}", data={
            'csrf': guest_csrf, 'seat': 'new', 'display': 'GuestOne', 'pin': '112233',
        })

        trip = self.load_trip(trip_id)
        guest_member = next(m for m in trip['members'] if m['name'] == 'GuestOne')

        # Bad UPI rejected.
        bad_upi = admin.post(path + '/update', data={
            'csrf': admin_csrf, 'version': trip['version'], 'tab': 'Members',
            'action': 'member-details', 'member': trip['admin'], 'display': 'Owner', 'upi': 'bad-upi',
        }, follow_redirects=True)
        self.assertIn('Enter a UPI ID such as name@bank or leave it blank.', bad_upi.text)

        # Guest updates their 6-digit PIN.
        trip = self.load_trip(trip_id)
        old_hash = guest_member['guest_pin']
        pin_res = guest.post(path + '/update', data={
            'csrf': guest_csrf, 'version': trip['version'], 'tab': 'Members',
            'action': 'member-details', 'member': guest_member['id'], 'display': 'GuestOne', 'pin': '654321',
        })
        self.assertEqual(pin_res.status_code, 302)
        updated_guest = next(m for m in self.load_trip(trip_id)['members'] if m['id'] == guest_member['id'])
        self.assertNotEqual(updated_guest['guest_pin'], old_hash)

        # Admin leave rejects self-target and departure < joined.
        trip = self.load_trip(trip_id)
        self_leave = admin.post(path + '/update', data={
            'csrf': admin_csrf, 'version': trip['version'], 'tab': 'Members',
            'action': 'leave', 'member': trip['admin'],
        }, follow_redirects=True)
        self.assertIn('Choose a non-admin member.', self_leave.text)

        early_leave = admin.post(path + '/update', data={
            'csrf': admin_csrf, 'version': trip['version'], 'tab': 'Members',
            'action': 'leave', 'member': guest_member['id'], 'left': '2000-01-01T00:00',
        }, follow_redirects=True)
        self.assertIn('Departure must follow joining.', early_leave.text)

        # Admin leave-trip requires successor while guest is active, then auto-closes once guest departs.
        trip = self.load_trip(trip_id)
        need_successor = admin.post(path + '/update', data={
            'csrf': admin_csrf, 'version': trip['version'], 'tab': 'Members',
            'action': 'leave-trip',
        }, follow_redirects=True)
        self.assertIn('Choose an active member as the new admin before leaving.', need_successor.text)

        trip = self.load_trip(trip_id)
        admin.post(path + '/update', data={
            'csrf': admin_csrf, 'version': trip['version'], 'tab': 'Members',
            'action': 'leave', 'member': guest_member['id'],
        })
        trip = self.load_trip(trip_id)
        admin.post(path + '/update', data={
            'csrf': admin_csrf, 'version': trip['version'], 'tab': 'Members',
            'action': 'leave-trip',
        })
        closed_trip = self.load_trip(trip_id)
        self.assertTrue(closed_trip['closed'])
        admin_record = next(m for m in closed_trip['members'] if m['id'] == closed_trip['admin'])
        self.assertTrue(admin_record['left'])
