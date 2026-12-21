"""In-memory AIS pages only. All browser requests are intercepted before navigation."""
from datetime import date, datetime
from pathlib import Path
import os
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import engine
import helper
from core import TZ
from test_helper import CONFIG


YEAR = datetime.now(TZ).year + 1
OLD = dict(date=f'{YEAR}-01-25', city='Toronto', time='08:15')
EARLY = date(YEAR, 1, 12)
SUMMARY = f'<p id="original">Current Appointment Toronto {YEAR}-01-25 08:15</p>'
RECEIPT = f'<h1>Appointment Confirmation</h1><p>Toronto {YEAR}-01-12 08:30</p>'
URL = f'{helper.ORIGIN}/en-ca/niv/schedule/{CONFIG["schedule_id"]}/appointment'


def fixture(days=(17, 12, 26, 25, 2), action='Reschedule Appointment'):
    dates = ''.join(f'''<td data-year="{YEAR}" data-month="0"><a href="#"
        onclick="document.querySelector('input').value='{YEAR}-01-{d:02}';return false">{d}</a></td>'''
                    for d in days)
    return f'''<!doctype html><body>{SUMMARY}
        <form onsubmit="return false">
        <select id="appointments_consulate_appointment_facility_id"><option>Toronto</option><option>Ottawa</option></select>
        <p id="appointments_consulate_address">Toronto</p>
        <input id="appointments_consulate_appointment_date" readonly>
        <select id="appointments_consulate_appointment_time">
            <option value="later">01:45 PM</option><option value="early">8:30 AM</option>
            <option disabled value="lost">07:00</option>
        </select>
        <div id="ui-datepicker-div">
            <span class="ui-datepicker-month">January</span><span class="ui-datepicker-year">{YEAR}</span>
            <table><tr>{dates}</tr></table>
        </div>
        <button type="submit" onclick="document.body.dataset.sent='yes'">{action}</button>
        </form></body>'''


class RescheduleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from playwright.sync_api import sync_playwright
        pw = sync_playwright().start()
        cls.addClassCleanup(pw.stop)
        cls.browser = pw.chromium.launch(channel='chrome', headless=True, chromium_sandbox=True)
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        private = patch.object(helper, 'PRIVATE', Path(tmp.name))
        private.start()
        self.addCleanup(private.stop)
        ctx = self.browser.new_context(service_workers='block')
        self.addCleanup(ctx.close)
        self.html = fixture()
        ctx.route('**/*', lambda r: r.fulfill(content_type='text/html', body=self.html))
        self.page = ctx.new_page()
        self.page.set_default_timeout(1500)
        self.page.goto(URL)
        self.ctrl = MagicMock()
        self.ctrl.stop_event.is_set.return_value = self.ctrl.focus_event.is_set.return_value = False
        self.ctrl.resume_event.is_set.return_value = False
        config = dict(CONFIG, earliest_date=f'{YEAR}-01-10', latest_date=f'{YEAR}-01-24',
                      observation_latest_date=f'{YEAR}-01-24', priority_windows=[], interval_seconds=300,
                      auto_book=False, reschedule=OLD, align_checks=False)
        self.worker = engine.Worker(self.ctrl, config)
        self.worker.page = self.page
        self.worker.notify = MagicMock()
        self.worker.result_timeout = 1
        self.page.on('dialog', self.worker.on_dialog)

    def run_mocked(self):
        # Reuse the intercepted page, including on the worker's second poll.
        with patch.dict(os.environ), patch('playwright.sync_api.sync_playwright') as pw, patch('helper.event'):
            browser = pw.return_value.__enter__.return_value.chromium.launch.return_value
            browser.new_context.return_value.new_page.return_value = self.page
            with self.assertRaises(engine.Stopped):
                self.worker.run()

    def select(self):
        self.worker.check_booking()
        with patch('helper.event'):
            selected = helper.inspect_calendar(self.page, self.worker.search_bounds())
        self.assertEqual(selected, EARLY)

    def assert_unsent(self):
        self.assertIsNone(self.page.locator('body').get_attribute('data-sent'))
        self.assertIsNone(helper.read('submission.json'))

    def test_existing_requires_new_authorization_even_after_initial_booking(self):
        del self.worker.c['reschedule']
        self.worker.c['auto_book'] = True
        self.worker.wait = MagicMock(side_effect=engine.Stopped)
        self.run_mocked()
        status = self.ctrl.update.call_args.kwargs
        self.assertEqual(status['state'], 'existing')
        self.assertTrue(status['can_reschedule'])
        self.assertEqual(status['current_visit'], OLD)
        self.assert_unsent()

    def test_confirmed_receipt_can_enter_authorization_after_fresh_match(self):
        del self.worker.c['reschedule']
        self.worker.c.update(detect_only=True, latest_date='2020-01-01')
        receipt = dict(OLD, status='confirmed')
        helper.save('submission.json', receipt)
        self.worker.wait = MagicMock(side_effect=engine.Stopped)
        self.run_mocked()
        self.assertEqual(self.ctrl.update.call_args.kwargs['current_visit'], OLD)
        self.assertEqual(helper.read('submission.json'), receipt)

    def test_no_match_repeats_at_interval_and_stops_after_earliest_success(self):
        self.html = fixture(days=(2, 25, 26))
        self.worker.c['latest_date'] = f'{YEAR}-01-30'
        def wait(seconds):
            if seconds == 300 and self.html != fixture():
                self.html = fixture() + f"""<script>
                    document.querySelector('button').onclick = () => {{
                        document.body.innerHTML = '{RECEIPT}';
                        return false
                    }}
                </script>"""
                return
            raise engine.Stopped()
        self.worker.wait = MagicMock(side_effect=wait)
        self.run_mocked()
        self.assertEqual([c.args[0] for c in self.worker.wait.call_args_list], [300, 1])
        record = helper.read('submission.json')
        self.assertEqual((record['status'],record['operation'],record['original']), ('confirmed','reschedule',OLD))
        self.assertEqual((record['date'],record['time']), (EARLY.isoformat(),'08:30'))
        self.assertEqual(self.ctrl.update.call_args.kwargs['state'], 'success')

    def test_stale_approval_cannot_fall_back_to_first_booking(self):
        self.page.set_content(fixture(action='Schedule Appointment').replace(SUMMARY, 'No appointment scheduled'))
        for policy in ({'reschedule': OLD}, {'reschedule': None}, {'detect_only': True}):
            with self.subTest(policy=policy):
                self.worker.c.pop('reschedule', None)
                self.worker.c.update(policy)
                with self.assertRaises(engine.Intervention):
                    self.worker.check_booking()
                self.assert_unsent()

    def test_changed_visit_group_and_dangerous_forms_pause(self):
        for html in (fixture().replace('08:15', '08:20'), fixture().replace(SUMMARY, ''),
                     fixture(action='Cancel Appointment'), fixture(action='Schedule Appointment'),
                     fixture().replace('<form ', '<div ').replace('</form>', '</div>'),
                     fixture() + '<p>Payment required</p>', fixture() + '<p>I agree to the terms</p>',
                     fixture().replace('<form ', '<form action="/en-ca/niv/schedule/999/appointment" '),
                     fixture().replace('<option>Ottawa', '<option selected>Ottawa')):
            self.page.set_content(html)
            with self.assertRaises(engine.Intervention):
                self.worker.check_booking()
            self.assert_unsent()
        self.page.goto(URL.replace(CONFIG['schedule_id'], '999'))
        with self.assertRaises(engine.Intervention):
            self.worker.check_booking()
        self.assert_unsent()

    def test_submit_rechecks_original_stop_and_range(self):
        self.select()
        self.worker.c['latest_date'] = f'{YEAR}-01-30'
        with self.assertRaises(engine.Intervention):
            self.worker.submit(date(YEAR,1,25))
        self.ctrl.stop_event.is_set.return_value = True
        with self.assertRaises(engine.Stopped):
            self.worker.submit(EARLY)
        self.ctrl.stop_event.is_set.return_value = False
        self.page.locator('select').last.evaluate("el => el.onchange=()=>document.getElementById('original').remove()")
        with self.assertRaises(engine.Intervention):
            self.worker.submit(EARLY)
        self.assert_unsent()

    def test_lost_slot_only_retries_when_original_still_matches(self):
        self.select()
        self.page.locator('button').evaluate("""el => el.onclick=()=>{
            document.body.insertAdjacentText('beforeend','The selected appointment is no longer available')
        }""")
        self.assertFalse(self.worker.submit(EARLY))
        self.assertEqual(helper.read('last_submission.json')['status'], 'rejected')
        self.assertIsNone(self.worker.record())

    def test_second_step_requires_matching_details_and_safe_destination(self):
        self.select()
        self.page.locator('button').evaluate("""(el, receipt) => el.onclick=()=>{
            document.body.innerHTML=receipt + '<button>Confirm Reschedule</button>';
            document.querySelector('button').onclick = () => document.body.innerHTML=receipt;
            return false
        }""", RECEIPT)
        self.assertTrue(self.worker.submit(EARLY))
        self.assertEqual(self.worker.record()['status'], 'confirmed')

    def test_wrong_second_step_cannot_be_confirmed(self):
        self.select()
        self.page.locator('button').evaluate("""(el, receipt) => el.onclick=()=>{
            document.body.innerHTML=receipt + '<button formaction="/other">Confirm Reschedule</button>';
            document.querySelector('button').onclick = () => document.body.dataset.sent='yes';
            return false
        }""", RECEIPT)
        self.assertTrue(self.worker.submit(EARLY))
        self.assertEqual(self.ctrl.update.call_args.kwargs['state'], 'uncertain')
        self.assertIsNone(self.page.locator('body').get_attribute('data-sent'))

    def test_ambiguous_result_keeps_lock(self):
        self.select()
        self.worker.result_timeout = 0
        self.assertTrue(self.worker.submit(EARLY))
        self.assertEqual(self.ctrl.update.call_args.kwargs['state'], 'uncertain')
        self.assertEqual(self.worker.record()['status'], 'submitting')
        with self.assertRaises(engine.Intervention):
            self.worker.submit(EARLY)
        self.page.goto(URL.replace(CONFIG['schedule_id'], '999'))
        self.page.set_content(RECEIPT)
        self.assertFalse(self.worker.verify(self.worker.record()))
