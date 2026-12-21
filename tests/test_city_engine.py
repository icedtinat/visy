"""Canadian appointment forms in an isolated Chrome context; no live requests."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

import booking_status
import engine
import helper
from test_reschedule import OLD, SUMMARY, URL, YEAR
from test_helper import CONFIG


def form(changing=False, script=''):
    """Each change rebuilds dates. Only a date click populates its own times."""
    return f"""<!doctype html><meta charset="UTF-8"><body>
    {SUMMARY if changing else '<p>No appointment scheduled</p>'}
    <form onsubmit="return false">
        <select id="appointments_consulate_appointment_facility_id">
            <option value="to">Toronto</option><option value="va">Vancouver</option>
            <option value="ot">Ottawa</option><option value="mt">Montréal</option>
            <option value="qc">Québec</option><option value="ha" disabled>Halifax</option>
        </select>
        <p id="appointments_consulate_address"></p>
        <input id="appointments_consulate_appointment_date" readonly>
        <select id="appointments_consulate_appointment_time"></select>
        <div id="ui-datepicker-div">
            <span class="ui-datepicker-month">January</span><span class="ui-datepicker-year">{YEAR}</span>
            <table><tbody><tr></tr></tbody></table>
        </div>
        <button type="submit">{'Reschedule' if changing else 'Schedule'} Appointment</button>
    </form>
    <script>
    const original = document.querySelector('#original'),
        venue = document.querySelector('select'),
        address = document.querySelector('#appointments_consulate_address'),
        day = document.querySelector('input'),
        time = document.querySelector('#appointments_consulate_appointment_time');
    const track = s => sessionStorage.events = JSON.stringify([...JSON.parse(sessionStorage.events||'[]'),s]);
    const slots = {{to: 18, va: 12, ot: 12, mt: 14, qc: 15, ha: 10}};
    function render() {{
        const d = slots[venue.value];
        address.textContent = venue.selectedOptions[0].textContent;
        day.value = '';
        time.innerHTML = '<option value="">Choose</option>';
        document.querySelector('tr').innerHTML = '<td data-year="{YEAR}" data-month="0"><a href="#">'+d+'</a></td>';
        document.querySelector('a').onclick = () => {{
            day.value = '{YEAR}-01-'+d;
            time.innerHTML = '<option>13:20</option><option>08:45</option><option disabled>06:30</option>';
            track('date '+venue.value+' '+day.value);
            return false;
        }};
    }}
    venue.onchange = () => {{track('switch '+venue.value);render()}};
    day.onclick = () => track('check '+venue.value);
    document.querySelector('button').onclick = () => {{
        track('send '+venue.value+' '+day.value+' '+time.value);
        document.body.innerHTML = '<p>Appointment Confirmation '+address.textContent+' '+day.value+' '+time.value+'</p>';
        return false;
    }};
    render();
    {script}
    </script>"""


class CanadianCalendarTests(unittest.TestCase):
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
        for name, value in [('PRIVATE', Path(tmp.name)), ('notify', MagicMock()), ('event', MagicMock()),
                            ('keychain', MagicMock(side_effect=AssertionError('Unexpected login')))]:
            mock = patch.object(helper, name, value)
            mock.start()
            self.addCleanup(mock.stop)
        context = self.browser.new_context(service_workers='block')
        self.addCleanup(context.close)
        context.route('**/*', lambda r: r.fulfill(content_type='text/html', body=self.html))
        self.page = context.new_page()
        self.page.set_default_timeout(1500)
        self.ctrl = MagicMock()
        self.ctrl.stop_event.is_set.return_value = self.ctrl.focus_event.is_set.return_value = False

    def load(self, cities, changing=False, script=''):
        self.html = form(changing, script)
        self.page.goto(URL)
        config = dict(CONFIG, city=cities[0], cities=cities, earliest_date=f'{YEAR}-01-10',
                      latest_date=f'{YEAR}-01-24', observation_latest_date=f'{YEAR}-01-31',
                      auto_book=not changing)
        if changing:
            config['reschedule'] = OLD.copy()
        self.original = deepcopy(config)
        self.worker = engine.Worker(self.ctrl, config)
        self.worker.page = self.page
        self.worker.result_timeout = 1
        self.worker.check_booking()

    def events(self, kind):
        return [e for e in json.loads(self.page.evaluate("sessionStorage.events||'[]'")) if e.startswith(kind)]

    def assert_unsent(self):
        self.assertEqual(self.events('send'), [])
        self.assertIsNone(self.worker.record())
        self.assertEqual(self.worker.c, self.original)

    def test_compare_then_recheck_first_city_on_tie_and_record_separate_histories(self):
        self.load(['Toronto', 'Vancouver', 'Ottawa'])
        self.assertTrue(self.worker.check_cities())
        self.assertEqual(self.events('check'), ['check to', 'check va', 'check ot', 'check va'])
        self.assertEqual(self.events('date'), [f'date va {YEAR}-01-12'])
        self.assertEqual(self.events('send'), [f'send va {YEAR}-01-12 08:45'])
        self.assertEqual(self.worker.c, self.original)
        self.assertEqual(self.worker.record()['city'], 'Vancouver')
        self.assertEqual(self.worker.record()['status'], 'confirmed')
        for city in self.original['cities']:
            summary = self.worker.observations.summary(dict(self.original, city=city, cities=[city]))
            self.assertEqual((summary['successful_checks'], summary['baseline_dates']), (1, 1))

    def test_cross_city_reschedule_keeps_original_and_prefers_user_order(self):
        self.load(['Ottawa', 'Vancouver'], changing=True)
        self.assertTrue(self.worker.check_cities())
        self.assertEqual(self.events('send'), [f'send ot {YEAR}-01-12 08:45'])
        self.assertEqual(self.worker.c, self.original)
        record = self.worker.record()
        self.assertEqual(record['original'], OLD)
        self.assertEqual((record['city'], record['status']), ('Ottawa', 'confirmed'))
        self.assertFalse(self.worker.verify(dict(record, city='Toronto')))

    def test_accented_labels_and_receipts(self):
        self.load(['Quebec City', 'Montreal'])
        self.assertTrue(self.worker.check_cities())
        self.assertEqual(self.worker.record()['city'], 'Montreal')
        self.assertEqual(self.worker.record()['status'], 'confirmed')
        self.assertEqual(booking_status.location('Montréal, Québec'), 'Montreal')
        self.assertEqual(booking_status.location('Québec'), 'Quebec City')

    def test_skip_unavailable_but_pause_if_none_no_default_fallback(self):
        self.load(['Halifax', 'Calgary'])
        with self.assertRaises(engine.Intervention):
            self.worker.check_cities()
        self.assertEqual(self.events('check'), [])
        self.assert_unsent()
        self.load(['Halifax', 'Ottawa'])
        self.assertTrue(self.worker.check_cities())
        self.assertEqual(self.events('check'), ['check ot', 'check ot'])
        self.assertIn('Halifax', helper.notify.call_args_list[0].args[0])

    def test_locked_form_cannot_change_city(self):
        self.load(['Vancouver'], changing=True, script='venue.disabled = true')
        with self.assertRaises(engine.Intervention):
            self.worker.check_cities()
        self.assertEqual(self.events('switch'), [])
        self.assert_unsent()

    def test_original_time_or_city_changes_during_switch(self):
        self.load(['Ottawa'], changing=True,
                  script="venue.addEventListener('change', () => original.textContent = original.textContent.replace('08:15','08:45'))")
        with self.assertRaises(engine.Intervention):
            self.worker.check_cities()
        self.assert_unsent()

    def test_changed_destination_on_time_selection_blocks_first_booking(self):
        self.load(['Vancouver'], script="time.onchange = () => venue.value = 'to'")
        with self.assertRaises(engine.Intervention):
            self.worker.check_cities()
        self.assert_unsent()

    def test_changed_address_on_time_selection_blocks_reschedule(self):
        self.load(['Vancouver'], changing=True, script="time.onchange = () => address.textContent = 'Toronto'")
        with self.assertRaises(engine.Intervention):
            self.worker.check_cities()
        self.assert_unsent()

    def test_empty_first_choice_rechecks_next_city_before_one_submit(self):
        self.load(['Toronto', 'Vancouver', 'Ottawa'], script="""
            document.addEventListener('click', event => {
                if (event.target.tagName === 'A' && venue.value === 'va')
                    time.innerHTML='<option value="">No times available</option>';
            });
        """)
        self.worker.time_timeout = 100
        self.assertTrue(self.worker.check_cities())
        self.assertEqual(self.events('check'), ['check to', 'check va', 'check ot', 'check va', 'check ot'])
        self.assertEqual(self.events('send'), [f'send ot {YEAR}-01-12 08:45'])
        self.assertEqual(self.worker.record()['city'], 'Ottawa')

    def test_empty_times_with_changed_selection_cannot_fall_through(self):
        self.load(['Vancouver', 'Toronto'], script="""
            document.addEventListener('click', event => {
                if (event.target.tagName === 'A') {
                    time.innerHTML = '';
                    day.value = '';
                }
            });
        """)
        self.worker.time_timeout = 100
        with self.assertRaises(engine.Intervention):
            self.worker.check_cities()
        self.assertEqual(self.events('check'), ['check va', 'check to', 'check va'])
        self.assert_unsent()

    def test_submission_rejected_does_not_try_a_second_city(self):
        self.load(['Vancouver', 'Toronto'], script="""
            document.querySelector('button').onclick = () => {
                track('send '+venue.value);
                document.body.innerHTML = 'The selected appointment is no longer available';
                return false;
            };
        """)
        self.assertFalse(self.worker.check_cities())
        self.assertEqual(self.events('send'), ['send va'])
        self.assertEqual(helper.read('last_submission.json')['status'], 'rejected')

    def test_no_click_when_reopened_date_has_disappeared(self):
        self.load(['Toronto', 'Vancouver'])
        self.html = form(script='slots.va = 19')
        self.assertFalse(self.worker.check_cities())
        self.assertEqual(self.events('date'), [])
        self.assert_unsent()

    def test_first_booking_requires_all_fields_in_submitting_form(self):
        self.load(['Vancouver'], script="time.setAttribute('form', 'other')")
        with self.assertRaises(engine.Intervention):
            self.worker.check_cities()
        self.assert_unsent()

    def test_pickup_address_cannot_supply_visit_or_confirm_receipt(self):
        text = f'Consular Appointment January 12, {YEAR} 9:00 AM Passport pickup: Vancouver'
        self.assertIsNone(booking_status.classify(text).city)
        record = dict(city='Vancouver', date=f'{YEAR}-01-12', time='09:00')
        self.assertFalse(engine.matches_receipt(booking_status.classify(text), record))
        visit = booking_status.classify('Current Appointment Toronto ' + text.removeprefix('Consular Appointment '))
        self.assertEqual(visit.city, 'Toronto')

    def test_stale_time_options_never_reused_after_switch(self):
        script = """venue.addEventListener('change', () => {
            time.innerHTML = '<option>07:00</option>'
            document.querySelector('a').onclick = () => {track('date stale');return false}
        })"""
        self.load(['Vancouver'], script=script)
        with self.assertRaises(helper.Pause):
            helper.inspect_calendar(self.page, self.worker.c, address_timeout=600)
        self.assertEqual(self.events('date'), ['date stale'])
        self.assert_unsent()

    def test_stale_calendar_never_reused_after_switch(self):
        self.load(['Vancouver'], script="venue.onchange = () => address.textContent='Vancouver'")
        with self.assertRaises(helper.Pause):
            helper.inspect_calendar(self.page, self.worker.c, address_timeout=100)
        self.assertEqual(self.events('date'), [])
        self.assert_unsent()

    def test_warning_or_stop_during_scan_prevents_second_city(self):
        self.load(['Toronto', 'Vancouver'])
        def limit(*args, **kwargs):
            self.worker.rate = 429
        helper.event.side_effect = limit
        with self.assertRaises(helper.Backoff):
            self.worker.check_cities()
        self.assertEqual(self.events('check'), ['check to'])
        self.worker.rate = None
        self.ctrl.stop_event.is_set.return_value = True
        with self.assertRaises(engine.Stopped):
            self.worker.check_cities()
        self.assert_unsent()
