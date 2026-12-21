"""Run the dashboard against the real loopback API with a simulated appointment worker."""
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright

import app
import helper
from booking_status import Booking
from core import TZ


class DesktopIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pw = sync_playwright().start()
        cls.addClassCleanup(pw.stop)
        chrome = Path('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome')
        cls.browser = pw.chromium.launch(channel='chrome' if chrome.is_file() else None,
                                         headless=True, chromium_sandbox=True)
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        private = tempfile.TemporaryDirectory()
        self.addCleanup(private.cleanup)
        self.jobs, self.errors, self.posts = [], [], []
        self.discovery_alerts = ()
        today = datetime.now(TZ).date()
        self.day = lambda n: (today + timedelta(days=n)).isoformat()

        def run(worker):
            self.jobs.append(worker.c.copy())
            if worker.c.get('detect_only'):
                if not worker.c.get('schedule_id'):
                    for reason, message in self.discovery_alerts:
                        worker.status('attention', message, discovery=reason)
                        while not worker.ctrl.resume_event.wait(0.05):
                            worker.stopped()
                        worker.ctrl.resume_event.clear()
                    worker.c = worker.ctrl.bind_schedule('000123')
                if not self.existing:
                    worker.status('unbooked', '还没有预约')
                    return
                # Exercise the real approval handoff without an appointment browser.
                worker.wait = lambda seconds: worker.ctrl.stop_event.wait(seconds) and worker.stopped()
                worker.hold_existing(Booking('booked', self.day(30), '09:30', 'Toronto'))
            worker.status('scheduled', '已安排检查', last_check=datetime.now(TZ).isoformat(),
                          next_check=time.time() + worker.c['interval_seconds'])
            worker.ctrl.stop_event.wait()
            worker.stopped()

        for stub in (patch('helper.PRIVATE', Path(private.name)), patch('helper.keychain'),
                     patch('helper.notify'), patch('app.subprocess'), patch('app.Worker.run', run)):
            stub.start()
            self.addCleanup(stub.stop)
        self.ctrl = app.Controller()
        server = app.Server(('127.0.0.1', 0), self.ctrl)
        thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        self.addCleanup(self.ctrl.wait_for_exit)
        self.addCleanup(self.ctrl.request_exit)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        def route_local(route):
            request = route.request
            if not request.url.startswith(self.ctrl.origin + '/'):
                self.errors.append('External request')
                return route.abort()
            if request.method == 'POST':
                self.posts.append(urlsplit(request.url).path)
            route.continue_()

        context = self.browser.new_context(service_workers='block', reduced_motion='reduce',
                                           color_scheme='light', timezone_id='America/Toronto')
        self.addCleanup(context.close)
        context.route('**/*', route_local)
        self.page = context.new_page()
        self.page.set_default_timeout(6000)
        self.page.on('pageerror', lambda error: self.errors.append(str(error)))
        self.page.on('response', lambda r: self.errors.append(r.status) if not r.ok else None)
        self.page.goto(self.ctrl.origin + '/')

    def submit_credentials(self, existing):
        self.existing = existing
        self.page.click('#get-started')
        self.page.fill('#email', 'user@visy.invalid')
        self.page.fill('#password', 'local-fixture')
        expect(self.page.locator('#schedule-id')).to_have_count(0)
        self.page.click('#connect')

    def connect(self, existing):
        self.submit_credentials(existing)
        expect(self.page.locator('#monitor')).to_have_text('启动自动改签' if existing else '启动自动预约')
        self.assertEqual(self.posts, ['/api/config', '/api/start'])
        self.assertTrue(self.jobs[0]['detect_only'])
        self.assertFalse(self.jobs[0]['auto_book'])
        self.assertFalse(self.jobs[0].get('schedule_id'))
        self.assertEqual(helper.read('config.json')['schedule_id'], '000123')
        self.assertNotIn('schedule_id', self.ctrl.snapshot()['config'])
        expect(self.page.locator('body')).not_to_contain_text('000123')
        storage = self.page.evaluate("JSON.stringify([localStorage, sessionStorage, location.href])")
        self.assertNotIn('000123', storage)
        self.assertEqual(self.ctrl.snapshot()['state'], 'existing' if existing else 'unbooked')
        self.page.evaluate("""values => {
            for (const [id, value] of Object.entries(values)) {
                const field = document.getElementById(id);
                field.value = value;
                field.dispatchEvent(new Event('change', {bubbles: true}));
            }
        }""", dict(earliest=self.day(1), latest=self.day(20), through=self.day(35), interval='900'))

    def start_and_pause(self, locations=None):
        self.page.click('#monitor')
        expect(self.page.locator('#review')).to_be_visible()
        self.assertEqual(len(self.jobs), 1)
        if locations:
            expect(self.page.locator('#review')).to_contain_text(locations)
        self.page.click('#confirm')
        expect(self.page.locator('#countdown')).to_be_visible()
        self.assertEqual(len(self.jobs), 2)
        self.assertEqual(self.jobs[1]['schedule_id'], '000123')
        self.assertEqual(self.jobs[1]['earliest_date'], self.day(1))
        self.assertEqual(self.jobs[1]['latest_date'], self.day(20))
        self.assertEqual(self.jobs[1]['interval_seconds'], 900)
        self.assertEqual(self.ctrl.snapshot()['state'], 'scheduled')
        self.assertEqual(self.ctrl.snapshot()['rescheduling'], self.existing)
        self.page.click('#monitor')
        expect(self.page.locator('#status')).to_have_text('监控已暂停')
        self.assertFalse(self.ctrl.active())
        self.assertIsNone(helper.read('submission.json'))
        self.assertEqual(self.errors, [])

    def test_missing_then_multiple_applications_wait_for_manual_selection(self):
        self.discovery_alerts = (('missing', '官网上还没有可用的申请。'),
                                 ('multiple', '发现多份申请，请在官网选择一份。'))
        self.submit_credentials(False)
        for reason, _ in self.discovery_alerts:
            prompt = '还没找到' if reason == 'missing' else '多份申请'
            expect(self.page.locator('#detail')).to_contain_text(prompt)
            expect(self.page.locator('#monitor')).to_have_text('打开官网窗口')
            self.assertEqual(self.ctrl.snapshot()['discovery'], reason)
            expect(self.page.locator('#preferences')).to_be_hidden()
            expect(self.page.locator('#review')).to_be_hidden()
            for label in ('启动自动预约', '启动自动改签', '授权并启动'):
                self.assertNotIn(label, self.page.locator('#home').inner_text())
            self.assertFalse(helper.read('config.json').get('schedule_id'))
            self.assertFalse(self.ctrl.snapshot()['can_reschedule'])
            with self.page.expect_response('**/api/focus'):
                self.page.click('#monitor')
            self.assertTrue(self.ctrl.focus_event.is_set())
            self.ctrl.focus_event.clear()
            with self.page.expect_response('**/api/resume'):
                self.page.locator('#extra button').filter(has_text='继续').click()
        expect(self.page.locator('#monitor')).to_have_text('启动自动预约')
        self.assertEqual(helper.read('config.json')['schedule_id'], '000123')
        self.assertEqual(self.posts, ['/api/config', '/api/start'] + ['/api/focus', '/api/resume'] * 2)
        self.assertEqual(len(self.jobs), 1)
        self.assertTrue(self.jobs[0]['detect_only'])
        self.assertFalse(self.jobs[0]['auto_book'])
        self.assertIsNone(helper.read('submission.json'))
        self.assertEqual(self.errors, [])

    def test_first_booking_from_fresh_install(self):
        self.connect(False)
        self.start_and_pause()
        self.assertTrue(self.jobs[1]['auto_book'])
        self.assertNotIn('reschedule', self.jobs[1])
        self.assertEqual(self.posts[2:], ['/api/config', '/api/start', '/api/stop'])

    def test_existing_appointment_requires_separate_approval(self):
        self.connect(True)
        original = self.ctrl.snapshot()['current_visit']
        self.assertTrue(self.ctrl.snapshot()['can_reschedule'])
        self.start_and_pause()
        self.assertEqual(self.jobs[1]['reschedule'], original)
        self.assertNotIn('reschedule', helper.read('config.json'))
        self.assertFalse(self.ctrl.snapshot()['can_reschedule'])
        self.assertEqual(self.posts[2:], ['/api/reschedule', '/api/stop'])

    def change_locations(self, *cities):
        self.page.click('#cities-trigger')
        for city in cities:
            self.page.click(f'#cities-menu [role=option][data-city="{city}"]')
        self.page.keyboard.press('Escape')

    def test_first_booking_review_and_worker_receive_only_chosen_locations(self):
        self.connect(False)
        self.change_locations('Vancouver', 'Toronto', 'Calgary')
        self.start_and_pause('温哥华、卡尔加里')
        self.assertEqual(self.jobs[1]['cities'], ['Vancouver', 'Calgary'])
        self.assertEqual(self.jobs[1]['city'], 'Vancouver')
        self.assertEqual(helper.read('config.json')['cities'], self.jobs[1]['cities'])
        self.page.reload()
        expect(self.page.locator('#cities-trigger')).to_contain_text('温哥华')
        expect(self.page.locator('#cities-trigger')).to_contain_text('卡尔加里')

    def test_reschedule_review_and_worker_allow_change_of_city(self):
        self.connect(True)
        self.change_locations('Ottawa', 'Toronto')
        self.start_and_pause('渥太华')
        self.assertEqual(self.jobs[1]['cities'], ['Ottawa'])
        self.assertEqual(self.jobs[1]['reschedule']['city'], 'Toronto')
        self.assertFalse(helper.read('config.json')['auto_book'])
