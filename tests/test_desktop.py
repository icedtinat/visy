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
        today = datetime.now(TZ).date()
        self.day = lambda n: (today + timedelta(days=n)).isoformat()

        def run(worker):
            self.jobs.append(worker.c.copy())
            if worker.c.get('detect_only'):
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

    def connect(self, existing):
        self.existing = existing
        self.page.click('#get-started')
        self.page.fill('#email', 'user@visy.invalid')
        self.page.fill('#password', 'local-fixture')
        self.page.fill('#schedule-id', '000123')
        self.page.click('#connect')
        expect(self.page.locator('#monitor')).to_have_text('启动自动改签' if existing else '启动自动预约')
        self.assertEqual(self.posts, ['/api/config', '/api/start'])
        self.assertTrue(self.jobs[0]['detect_only'])
        self.assertFalse(self.jobs[0]['auto_book'])
        self.assertEqual(self.ctrl.snapshot()['state'], 'existing' if existing else 'unbooked')
        self.page.evaluate("""values => {
            for (const [id, value] of Object.entries(values)) {
                const field = document.getElementById(id);
                field.value = value;
                field.dispatchEvent(new Event('change', {bubbles: true}));
            }
        }""", dict(earliest=self.day(1), latest=self.day(20), through=self.day(35), interval='900'))

    def start_and_pause(self):
        self.page.click('#monitor')
        expect(self.page.locator('#review')).to_be_visible()
        self.assertEqual(len(self.jobs), 1)
        self.page.click('#confirm')
        expect(self.page.locator('#countdown')).to_be_visible()
        self.assertEqual(len(self.jobs), 2)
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
