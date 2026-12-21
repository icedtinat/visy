"""Local account lifecycle tests. Never launch Chrome or access the system Keychain."""
import errno
import json
import tempfile
import threading
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import app
import booking_status
import engine
import helper
from core import TZ
from observations import Observations


class ConnectionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for target, value in (('helper.PRIVATE', Path(tmp.name)), ('helper.notify', lambda _: None)):
            stub = patch(target, value)
            stub.start()
            self.addCleanup(stub.stop)
        keys = patch('helper.keychain')
        self.keys = keys.start().return_value
        self.addCleanup(keys.stop)
        self.ctrl = app.Controller()
        self.account = dict(email='fixture@example.invalid', schedule_id='000123',
                            password='SYNTHETIC-ONLY', detect_only=True, auto_book=False)
        self.today = datetime.now(TZ).date()

    def test_destinations_scoped_to_application_and_not_to_password(self):
        self.ctrl.configure(dict(self.account, cities=['Calgary', 'Quebec City']))
        self.ctrl.configure(self.account)
        self.assertEqual(self.ctrl.snapshot()['config']['cities'], ['Calgary', 'Quebec City'])
        self.assertEqual(helper.read('config.json')['city'], 'Calgary')
        self.ctrl.configure(dict(self.account, schedule_id='000124'))
        self.assertIsNone(self.ctrl.snapshot()['config']['cities'])
        self.ctrl.configure(dict(self.account, city='Vancouver'))
        self.assertEqual(self.ctrl.snapshot()['config']['cities'], ['Vancouver'])

    def test_invalid_location_does_not_change_settings_or_credentials(self):
        self.ctrl.configure(dict(self.account, cities=['Montreal']))
        old = helper.read('config.json')
        self.keys.reset_mock()
        for change in (dict(cities=[]), dict(cities=None), dict(cities='Vancouver'),
                       dict(cities=['Toronto', 'Toronto']), dict(cities=['Ottawa', []]),
                       dict(cities=['Toronto', 'Unknown']), dict(cities=['Vancouver'], city='Toronto')):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.ctrl.configure(dict(self.account, **change))
        self.assertEqual(old, helper.read('config.json'))
        self.keys.set_password.assert_not_called()

    def connect(self, visit):
        self.ctrl.configure(self.account)
        config = helper.read('config.json')
        self.ctrl.run_config = config
        self.ctrl.enabled = True
        with patch('playwright.sync_api.sync_playwright') as pw, \
                patch('booking_status.detect', return_value=visit), \
                patch('engine.Worker.wait', side_effect=engine.Stopped), \
                patch('helper.inspect_calendar') as inspect, patch('engine.Worker.submit') as submit:
            browser = pw.return_value.__enter__.return_value.chromium.launch.return_value
            page = browser.new_context.return_value.new_page.return_value
            page.url = helper.ORIGIN + '/en-ca/niv/schedule/000123/appointment'
            page.locator.return_value.inner_text.return_value = ''
            if visit.state == 'unbooked':
                self.ctrl.supervise(config)
            else:
                with self.assertRaises(engine.Stopped):
                    self.ctrl.supervise(config)
            inspect.assert_not_called()
            submit.assert_not_called()
            browser.close.assert_called_once()
        return self.ctrl.snapshot()

    def start_discovery(self, **overrides):
        credentials = {k: v for k, v in self.account.items() if k != 'schedule_id'}
        token = self.ctrl.configure(dict(credentials, **overrides))
        with patch('app.threading.Thread'):
            self.ctrl.start(dict(account_id=token))
        self.ctrl.thread = None
        return token

    def test_discovery_is_read_only_and_pins_one_application(self):
        token = self.start_discovery(auto_book=True)
        pending = helper.read('config.json')
        self.assertEqual(pending['schedule_id'], '')
        self.assertTrue(pending['detect_only'])
        self.assertFalse(pending['auto_book'])
        self.ctrl.update(state='attention', discovery='multiple')
        for invalid in (None, 123, '', '１２３', '123/appointment'):
            with self.assertRaises(ValueError):
                self.ctrl.bind_schedule(invalid)
        self.assertEqual(helper.read('config.json'), pending)
        bound = self.ctrl.bind_schedule('000123')
        self.assertEqual(bound, dict(pending, schedule_id='000123'))
        self.assertEqual(self.ctrl.run_config, bound)
        self.assertEqual(helper.read('config.json'), bound)
        snapshot = self.ctrl.snapshot()
        self.assertIsNone(snapshot['discovery'])
        self.assertNotEqual(token, snapshot['account_id'])
        self.assertNotIn('000123', json.dumps(snapshot))
        with self.assertRaises(ValueError):
            self.ctrl.bind_schedule('000456')
        with self.assertRaises(ValueError):
            self.ctrl.start({'account_id': token})
        self.ctrl.stop()
        day = self.today.isoformat()
        self.ctrl.configure(dict(email=self.account['email'], auto_book=True,
                                 earliest_date=day, latest_date=day, observation_latest_date=day))
        self.assertEqual(helper.read('config.json')['schedule_id'], '000123')

    def test_unidentified_application_cannot_start_booking_or_offer_change(self):
        self.start_discovery()
        day = self.today.isoformat()
        self.ctrl.update(state='existing', can_reschedule=True,
                         current_visit=dict(city='Toronto', date=day, time='12:00'))
        self.assertFalse(self.ctrl.snapshot()['can_reschedule'])
        self.ctrl.stop()
        for auto in (True, False):
            with self.assertRaises(ValueError):
                self.ctrl.configure(dict(email=self.account['email'], detect_only=False,
                                         auto_book=auto, earliest_date=day, latest_date=day,
                                         observation_latest_date=day))
        self.assertFalse(helper.read('config.json')['auto_book'])
        with self.assertRaises(engine.Stopped):
            self.ctrl.bind_schedule('000123')
        self.start_discovery()
        replacement = dict(helper.read('config.json'), email='other@example.invalid')
        helper.save('config.json', replacement)
        with self.assertRaises(engine.Stopped):
            self.ctrl.bind_schedule('000123')
        self.assertEqual(helper.read('config.json'), replacement)

    def test_discovery_recovery_does_not_select_another_application(self):
        self.start_discovery()
        pending = self.ctrl.run_config.copy()
        calls = []
        def run():
            if not calls:
                calls.append(self.ctrl.bind_schedule('000123'))
                raise RuntimeError('Browser closed')
            self.ctrl.update(state='unbooked')
        with patch('app.Worker') as worker, patch.object(self.ctrl, 'recovery_wait'):
            worker.return_value.run.side_effect = run
            self.ctrl.supervise(pending)
        self.assertEqual([call.args[1] for call in worker.call_args_list], [pending, calls[0]])

    def test_disconnected_receipt_only_returns_after_matching_discovery(self):
        self.ctrl.configure(self.account)
        receipt = dict(status='submitting', date='2030-01-01')
        helper.save('submission.json', receipt)
        self.ctrl.forget()
        owner = helper.read('receipt_owner.json')
        self.start_discovery(email='other@example.invalid')
        with self.assertRaises(ValueError):
            self.ctrl.bind_schedule('000123')
        self.ctrl.stop()
        for ctrl in (self.ctrl, app.Controller()):
            self.assertIsNone(ctrl.snapshot()['receipt'])
            with self.assertRaises(ValueError):
                ctrl.clear_rejected(dict(confirmed_not_booked=True))
        self.ctrl.forget()
        self.assertEqual(helper.read('receipt_owner.json'), owner)
        self.start_discovery()
        with self.assertRaises(ValueError):
            self.ctrl.bind_schedule('000456')
        self.assertEqual(helper.read('config.json')['schedule_id'], '')
        self.assertIsNone(self.ctrl.snapshot()['receipt'])
        self.ctrl.bind_schedule('000123')
        self.assertEqual(self.ctrl.snapshot()['receipt'], receipt)
        self.assertEqual(helper.read('submission.json'), receipt)

    def test_first_connection_has_no_dates_and_ends_without_booking(self):
        self.assertFalse(self.ctrl.snapshot()['configured'])
        self.account['auto_book'] = True  # Even conflicting input must be read-only.
        status = self.connect(booking_status.Booking('unbooked'))
        self.assertIsNone(helper.read('submission.json'))
        self.assertEqual(status['state'], 'unbooked')
        self.assertFalse(status['running'] or self.ctrl.enabled or helper.read('runtime.json')['enabled'])
        self.assertFalse(status['config']['auto_book'])
        self.assertIsNone(status['config']['earliest_date'])
        self.assertEqual(status['today'], self.today.isoformat())
        for field in ('password', 'schedule_id'):
            self.assertNotIn(self.account[field], json.dumps(status))
        with self.assertRaises(ValueError):
            self.ctrl.configure(dict(self.account, detect_only=False, password=''))

    def test_booked_connection_requires_one_time_approval(self):
        prior = (self.today + timedelta(days=25)).isoformat()
        status = self.connect(booking_status.Booking('booked', prior, '08:15', 'Toronto'))
        self.assertEqual(status['state'], 'existing')
        self.assertTrue(status['can_reschedule'])
        self.assertFalse(status['config']['auto_book'])
        self.assertNotIn(status['approval_id'], json.dumps(helper.read('runtime.json')))
        self.assertIsNone(self.ctrl.pending_move)

    def test_verified_success_recheck_can_only_offer_fresh_reschedule(self):
        self.ctrl.configure(self.account)
        prior = (self.today + timedelta(days=25)).isoformat()
        receipt = dict(status='confirmed', date=prior, city='Toronto', time='8:15 AM')
        helper.save('submission.json', receipt)
        self.ctrl = app.Controller()
        self.assertEqual(self.ctrl.snapshot()['state'], 'success')
        status = self.connect(booking_status.Booking('booked', prior, '08:15', 'Toronto'))
        self.assertEqual(status['state'], 'existing')
        self.assertTrue(status['can_reschedule'] and status['approval_id'])
        self.assertEqual(helper.read('submission.json'), receipt)
        self.assertIsNone(self.ctrl.pending_move)

    def test_dates_required_for_every_non_detection_task(self):
        day = self.today.isoformat()
        for auto in (True, False):
            for missing in app.DATE_FIELDS:
                with self.subTest(missing=missing, auto=auto), self.assertRaises(ValueError):
                    fields = {field: day for field in app.DATE_FIELDS if field != missing}
                    self.ctrl.configure(dict(self.account, auto_book=auto, detect_only=False, **fields))
        self.keys.set_password.assert_not_called()
        self.assertFalse(self.ctrl.snapshot()['configured'])

    def test_stale_tab_cannot_configure_or_start_another_group(self):
        original = self.ctrl.configure(self.account)
        fresh = self.ctrl.configure(dict(self.account, account_id=original, schedule_id='000456'))
        self.assertNotEqual(original, fresh)
        self.assertEqual(fresh, self.ctrl.snapshot()['account_id'])
        self.assertNotIn(fresh, json.dumps(helper.read('config.json')))
        with self.assertRaises(ValueError):
            self.ctrl.configure(dict(self.account, account_id=original, schedule_id=''))
        with self.assertRaises(ValueError), patch('app.threading.Thread'):
            self.ctrl.start(dict(account_id=original))
        self.assertEqual(helper.read('config.json')['schedule_id'], '000456')
        self.ctrl.forget()
        self.assertNotEqual(fresh, self.ctrl.snapshot()['account_id'])

    def test_ambiguous_connection_waits_for_manual_review(self):
        status = self.connect(booking_status.UNKNOWN)
        self.assertEqual(status['state'], 'attention')
        self.assertFalse(status['can_reschedule'])

    def test_disconnect_erases_private_data_but_retains_receipt_guard(self):
        self.ctrl.configure(self.account)
        self.ctrl.update(state='existing', current_visit={'date': '2030-01-01'}, last_check='sensitive')
        self.ctrl.log('sensitive')
        Observations(helper.PRIVATE)
        receipt = {'status': 'submitting', 'date': '2030-01-01'}
        helper.save('submission.json', receipt)
        self.ctrl.forget()
        self.keys.delete_password.assert_called_once_with(helper.SERVICE, self.account['email'])
        for name in ('config.json', 'activity.jsonl', 'observations.sqlite3'):
            self.assertFalse((helper.PRIVATE / name).exists())
        self.assertEqual(helper.read('submission.json'), receipt)
        with self.assertRaises(ValueError):
            self.ctrl.clear_rejected(dict(confirmed_not_booked=True))
        for status in (self.ctrl.snapshot(), app.Controller().snapshot()):
            self.assertFalse(status['configured'])
            self.assertFalse(status['logs'])
            self.assertIsNone(status['receipt'])
            self.assertIsNone(status.get('current_visit'))
            self.assertNotIn('sensitive', json.dumps(status))
        with self.assertRaises(ValueError):
            self.ctrl.configure(dict(self.account, schedule_id='000456'))
        self.ctrl.configure(self.account)
        self.assertEqual(self.ctrl.snapshot()['receipt'], receipt)

    def test_replacing_account_clears_dates_logs_and_recovery(self):
        day = self.today.isoformat()
        self.ctrl.configure(dict(self.account, earliest_date=day, latest_date=day,
                                 observation_latest_date=day))
        self.ctrl.update(state='existing', current_visit={'date': '2030-01-01'}, last_check='sensitive')
        self.ctrl.log('sensitive')
        helper.save('resume.json', {'active': True})
        self.ctrl.configure(dict(self.account, email='other@example.invalid', schedule_id='000456'))
        status = self.ctrl.snapshot()
        self.assertIsNone(status['config']['earliest_date'])
        self.assertNotIn('sensitive', json.dumps(status))
        self.assertFalse(helper.read('resume.json')['active'])
        self.keys.delete_password.assert_called_once_with(helper.SERVICE, self.account['email'])

    def test_changes_exclude_baselines_errors_other_ranges_and_old_events(self):
        self.ctrl.configure(dict(self.account, earliest_date='2030-01-01', latest_date='2030-01-31',
                                 observation_latest_date='2030-01-31'))
        config = helper.read('config.json')
        store = Observations(helper.PRIVATE)
        now = datetime(2030, 1, 8, 0, 5, tzinfo=TZ)
        day = now.date()
        for age, dates, result in ((9, [], 'ok'), (8, [day], 'ok'), (7, [day], 'ok'),
                                   (6, [], 'ok'), (5, [day], 'error'), (3, [day], 'ok'),
                                   (0, [day, day + timedelta(days=1)], 'ok')):
            stamp = now - timedelta(days=age)
            key = store.begin(config, stamp)
            store.observe(key, config, ['2030-01'], dates, stamp)
            store.finish(key, result, now=stamp)
        changes = store.summary(config, now)['changes']
        self.assertEqual([r['kind'] for r in changes], ['new', 'reappeared', 'removed'])
        self.assertEqual(changes[0]['observed'], now.isoformat())
        self.assertEqual(set(changes[0]), {'day', 'observed', 'kind', 'target', 'city'})
        self.assertFalse(store.summary(dict(config, schedule_id='000456'), now)['changes'])

    def test_shutdown_joins_worker_and_prevents_restart(self):
        self.ctrl.configure(self.account)
        self.ctrl.thread = threading.Thread(target=self.ctrl.stop_event.wait, args=(2,))
        self.ctrl.thread.start()
        self.ctrl.request_exit()
        self.ctrl.wait_for_exit()
        self.assertFalse(self.ctrl.active() or self.ctrl.enabled)
        with self.assertRaises(ValueError):
            self.ctrl.start()

    def test_second_port_only_for_address_conflict(self):
        with patch('app.Server', side_effect=[OSError(errno.EADDRINUSE, 'busy'), object()]) as server:
            app.local_server(self.ctrl)
            self.assertEqual([c.args[0] for c in server.call_args_list],
                             [('127.0.0.1', app.PORT), ('127.0.0.1', app.PORT+1)])
        with patch('app.Server', side_effect=PermissionError) as server:
            with self.assertRaises(PermissionError):
                app.local_server(self.ctrl)
            server.assert_called_once()
