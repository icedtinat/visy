"""First connections on intercepted fixture pages. Never use a real session or Keychain."""
import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

import app
import booking_status
import engine
import helper
from core import TZ


GROUPS = '/en-ca/niv/groups'
FIRST, SECOND = '00048150', '00048151'
EMPTY = 'No appointment scheduled'
SECRET = 'SYNTHETIC-ONLY'


def path(number):
    return f'/en-ca/niv/schedule/{number}'


def card(number, text=''):
    return f'<article><p>{text}</p><a href="{path(number)}/continue_actions">Continue</a></article>'


class DiscoveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from playwright.sync_api import sync_playwright
        playwright = sync_playwright().start()
        cls.addClassCleanup(playwright.stop)
        cls.browser = playwright.chromium.launch(channel='chrome', headless=True, chromium_sandbox=True)
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(patch.object(helper, 'PRIVATE', Path(tmp.name)))
        self.notify = self.enterContext(patch('helper.notify'))
        self.keys = self.enterContext(patch('helper.keychain')).return_value
        self.keys.get_password.return_value = SECRET
        self.submit = self.enterContext(patch('engine.Worker.submit'))
        self.inspect = self.enterContext(patch('helper.inspect_calendar'))
        self.ctrl = app.Controller()
        self.ctrl.configure(dict(email='fixture@example.invalid', password=SECRET, detect_only=True))
        self.ctrl.enabled = True
        self.ctrl.run_config = helper.read('config.json')
        self.worker = engine.Worker(self.ctrl, self.ctrl.run_config.copy())
        self.ctx = self.browser.new_context(service_workers='block')
        self.addCleanup(self.ctx.close)
        self.requests = []
        self.pages = {
            engine.SIGN_IN: '<label>Email<input></label><label>Password<input type="password"></label>'
                            f'<button onclick="location.href=\'{GROUPS}\'">Sign In</button>',
            GROUPS: '',
        }
        self.ctx.route('**/*', self.respond)
        self.worker.page = self.ctx.new_page()
        # Keep the real stop checks, shorten the inter-sample waits in these local fixtures.
        wait = self.worker.wait
        def brief_wait(seconds):
            self.assertLess(seconds, 1, self.ctrl.info['message'])
            wait(.01)
        self.worker.wait = brief_wait

    def respond(self, route):
        url = urlsplit(route.request.url)
        self.requests.append((route.request.method, url.path))
        route.fulfill(content_type='text/html', body=self.pages.get(url.path, ''))

    def tearDown(self):
        self.submit.assert_not_called()
        self.inspect.assert_not_called()
        self.assertTrue(all(method == 'GET' for method, _ in self.requests))
        public = json.dumps(self.ctrl.snapshot()) + str(self.notify.mock_calls)
        for secret in (FIRST, SECOND, SECRET):
            self.assertNotIn(secret, public)

    def test_login_and_bind_one_application_end_to_end(self):
        self.pages[GROUPS] = (f'<article><p>{EMPTY}</p><a href="{path(FIRST)}">View</a>'
                              f'<a href="{path(FIRST)}/appointment">Continue</a></article>'
                              f'<div hidden>{card(SECOND)}</div>')
        with patch('playwright.sync_api.sync_playwright') as pw:
            browser = pw.return_value.__enter__.return_value.chromium.launch.return_value
            browser.new_context.return_value = self.ctx
            self.worker.run()
        self.assertEqual(self.requests, [('GET', engine.SIGN_IN), ('GET', GROUPS)])
        self.keys.get_password.assert_called_once()
        self.assertEqual(self.ctrl.info['state'], 'unbooked')
        self.assertEqual(self.worker.c['schedule_id'], FIRST)
        self.assertEqual(self.worker.c, self.ctrl.run_config)
        self.assertEqual(self.worker.c, helper.read('config.json'))
        self.assertTrue(self.worker.c['detect_only'])
        self.assertFalse(self.worker.c['auto_book'])
        self.assertIsNone(helper.read('submission.json'))

    def test_links_only_open_fixed_calendar_not_an_action_url(self):
        target = path(FIRST) + '/appointment'
        self.pages[GROUPS] = f'<a href="{path(FIRST)}/cancel?arg=1">View</a>'
        self.pages[target] = EMPTY
        self.worker.open_application()
        self.assertEqual(self.requests, [('GET', engine.SIGN_IN), ('GET', GROUPS), ('GET', target)])
        with self.assertRaises(engine.Unbooked):
            self.worker.check_booking()
        # A retry goes straight to the pinned calendar, never back to discovery.
        self.pages[GROUPS] = card(SECOND, EMPTY)
        self.worker.open_application()
        self.assertEqual(self.requests[-1], ('GET', target))
        self.assertEqual(self.worker.c['schedule_id'], FIRST)
        self.keys.get_password.assert_called_once()

    def test_conflicting_evidence_does_not_fall_through_to_calendar(self):
        self.pages[GROUPS] = card(FIRST, EMPTY + '<button aria-label="Reschedule Appointment">↩</button>')
        self.worker.open_application()
        with self.assertRaises(engine.Intervention) as raised:
            self.worker.check_booking()
        self.assertNotIsInstance(raised.exception, engine.Unbooked)
        self.assertEqual(self.requests[-1], ('GET', GROUPS))

    def test_pending_login_or_visible_challenge_blocks_binding(self):
        for element in ('<input type="password">', '<iframe title="Verification challenge"></iframe>'):
            with self.subTest(element=element), self.assertRaises(engine.Intervention):
                self.pages[GROUPS] = element + card(FIRST, EMPTY)
                self.worker.page.goto(helper.ORIGIN + GROUPS)
                self.worker.discover_schedule()
        self.assertEqual(helper.read('config.json')['schedule_id'], '')

    def test_multiple_requires_opening_original_choice_and_continuing(self):
        self.pages[GROUPS] = card(FIRST, EMPTY) + card(SECOND)
        prior = (datetime.now(TZ).date() + timedelta(days=35)).isoformat()
        self.pages[path(SECOND)] = (f'<nav><a href="{path(FIRST)}">Other application</a></nav>'
                                    f'<p>Consular Section Interview Toronto {prior} 08:15</p>')
        # Continuing on the list, then opening an unrelated URL, must both fail.
        actions = iter([None, path('99999'), path(SECOND)])

        def choose(seconds):
            if seconds != 1:
                return
            self.assertEqual(self.ctrl.info['state'], 'attention')
            self.assertEqual(self.ctrl.info['discovery'], 'multiple')
            self.assertEqual(helper.read('config.json')['schedule_id'], '')
            destination = next(actions)
            if destination:
                self.worker.page.goto(helper.ORIGIN + destination)
            self.ctrl.resume_event.set()

        self.worker.wait = choose
        self.worker.open_application()
        self.assertEqual(self.worker.c['schedule_id'], SECOND)
        self.keys.get_password.assert_called_once()
        def stop(_):
            raise engine.Stopped()
        self.worker.wait = stop
        with self.assertRaises(engine.Stopped):
            self.worker.check_booking()
        self.assertEqual(self.ctrl.info['state'], 'existing')
        self.assertTrue(self.ctrl.info['can_reschedule'])
        self.assertIsNone(self.ctrl.info['discovery'])
        self.assertIsNone(self.ctrl.pending_move)

    def test_empty_directory_requires_manual_open_before_binding(self):
        self.pages[path(FIRST)] = EMPTY

        def choose(seconds):
            if seconds == 1:
                self.assertEqual(self.ctrl.info['discovery'], 'missing')
                self.assertEqual(self.worker.c['schedule_id'], '')
                self.worker.page.goto(helper.ORIGIN + path(FIRST))
                self.ctrl.resume_event.set()

        self.worker.wait = choose
        self.worker.open_application()
        self.assertEqual(self.worker.c['schedule_id'], FIRST)
        with self.assertRaises(engine.Unbooked):
            self.worker.check_booking()

    def test_late_card_and_stop_during_choice(self):
        self.pages[GROUPS] = card(FIRST, EMPTY)

        def delay(seconds):
            if seconds == 1:
                self.assertEqual(self.ctrl.info['discovery'], 'multiple')
                self.ctrl.stop_event.set()
            elif self.worker.page.locator('article').count() == 1:
                self.worker.page.evaluate("html => document.body.insertAdjacentHTML('beforeend', html)", card(SECOND))

        self.worker.wait = delay
        with self.assertRaises(engine.Stopped):
            self.worker.open_application()
        self.assertEqual(helper.read('config.json')['schedule_id'], '')

    def test_excludes_untrusted_links_and_pages(self):
        self.pages[GROUPS] = ''.join(f'<a href="{url}">View</a>' for url in (
            'https://example.invalid' + path(FIRST), 'https://other@ais.usvisa-info.com' + path(FIRST),
            '/en-us/niv/schedule/123', '/en-ca/iv/schedule/123', path('123x'), path('１２３'),
            '/go?ref=' + path(FIRST), '/elsewhere' + path(SECOND),
        )) + f'<div style="opacity:0">{card(SECOND)}</div>'
        self.pages[engine.SIGN_IN] = card(FIRST)
        self.pages[path(FIRST)] = card(FIRST)
        self.pages['/en-us/niv/groups'] = card(FIRST)
        for url in (helper.ORIGIN + GROUPS, helper.ORIGIN + engine.SIGN_IN,
                    helper.ORIGIN + '/en-us/niv/groups', 'https://example.invalid' + path(FIRST)):
            with self.subTest(url=url):
                self.worker.page.goto(url)
                self.assertEqual(booking_status.discover(self.worker.page), (None, frozenset()))
        self.pages[GROUPS] = f'<div data-schedule-id="{SECOND}">{card(FIRST)}</div>'
        self.worker.page.goto(helper.ORIGIN + GROUPS)
        self.assertEqual(booking_status.discover(self.worker.page), (None, frozenset()))

    def test_blocks_and_stops_never_bind_or_fetch_more_pages(self):
        self.pages[GROUPS] = 'Access denied' + card(FIRST)
        with self.assertRaises(helper.Pause):
            self.worker.open_application()
        self.assertEqual(self.requests[-1], ('GET', GROUPS))
        self.worker.rate = 429
        with self.assertRaises(helper.Backoff):
            self.worker.stable_choices()
        self.ctrl.stop_event.set()
        with self.assertRaises(engine.Stopped):
            self.worker.open_application()
        self.assertEqual(helper.read('config.json')['schedule_id'], '')
        self.assertEqual(len(self.requests), 2)

    def test_unbound_booking_or_invalid_identifier_never_navigates(self):
        for change in ({'auto_book': True}, {'detect_only': False}, {'detect_only': 1},
                       {'schedule_id': None}, {'schedule_id': 'bad'}, {'reschedule': {}}):
            with self.subTest(change=change), self.assertRaises(engine.Intervention):
                self.worker.c = dict(self.ctrl.run_config, **change)
                self.worker.open_application()
        self.assertFalse(self.requests)
        self.keys.get_password.assert_not_called()

    def test_wrong_receipt_owner_prevents_binding_or_calendar_access(self):
        record = {'status': 'submitting'}
        helper.save('receipt_owner.json', app.receipt_owner(dict(self.worker.c, schedule_id=SECOND)))
        helper.save('submission.json', record)
        self.assertIsNone(self.worker.record())
        self.pages[GROUPS] = card(FIRST)
        with self.assertRaises(engine.Intervention) as raised:
            self.worker.open_application()
        self.assertNotIn(FIRST, str(raised.exception))
        self.assertEqual(self.requests[-1], ('GET', GROUPS))
        self.assertEqual(helper.read('config.json')['schedule_id'], '')
        self.assertEqual(helper.read('submission.json'), record)
        self.assertIsNone(self.ctrl.snapshot()['receipt'])

    def test_matching_receipt_stays_locked_until_original_application_is_verified(self):
        record = {'status': 'submitting', 'city': 'Toronto'}
        helper.save('receipt_owner.json', app.receipt_owner(dict(self.worker.c, schedule_id=FIRST)))
        helper.save('submission.json', record)
        self.assertIsNone(self.worker.record())
        self.pages[GROUPS] = card(FIRST)
        self.worker.open_application()
        self.assertEqual(self.worker.record(), record)
        self.assertEqual(self.requests[-1], ('GET', GROUPS))
        self.assertEqual(self.ctrl.snapshot()['receipt'], record)
