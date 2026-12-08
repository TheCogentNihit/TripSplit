"""Regression checks for shared-trip updates and exact ledger arithmetic."""
import json
import os
import tempfile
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
