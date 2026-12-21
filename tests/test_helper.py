import copy
import json
import os
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch
import helper
from core import TZ, delay, eligible, validate, window_active, next_aligned_check

CONFIG = json.loads((helper.ROOT / 'config.example.json').read_text(encoding='utf-8'))
# Stable legacy fixture; independent of the user's current defaults.
CONFIG.update(schedule_id='000123',earliest_date='2026-12-11',latest_date='2027-01-31',
              observation_latest_date='2027-12-31',interval_seconds=1800,priority_windows=[dict(weekdays=[3],start='00:00',end='00:00',interval_seconds=900)])

class Rules(unittest.TestCase):
    def test_clock_aligned_schedule(self):
        c=dict(CONFIG,priority_windows=[dict(weekdays=list(range(5)),start='00:00',end='00:00',interval_seconds=900)])
        for day,h,m,expected in [(14,9,8,(9,15)),(14,9,15,(9,30)),(19,9,8,(9,30)),(19,9,30,(10,0)),(13,23,59,(0,0))]:
            result=datetime.fromtimestamp(next_aligned_check(c,datetime(2026,12,day,h,m,tzinfo=TZ)),TZ)
            self.assertEqual((result.hour,result.minute),expected)
        now=datetime(2026,12,14,9,14,tzinfo=TZ)
        self.assertGreaterEqual(next_aligned_check(c,now,last_request=now.timestamp()-60),now.timestamp()+840)

    def test_dates_inclusive_and_past_excluded(self):
        dates = [date(2026,12,10), date(2026,12,11), date(2027,1,31), date(2027,2,1)]
        self.assertEqual(eligible(dates, CONFIG, date(2026,12,11)), dates[1:3])

    def test_expired_target(self):
        self.assertEqual(eligible([date(2027,1,31)], CONFIG, date(2027,2,1)), [])

    def test_thursday_priority_and_friday_baseline(self):
        self.assertEqual(delay(CONFIG, datetime(2026,12,17,12,tzinfo=TZ)),900)
        self.assertEqual(delay(CONFIG, datetime(2026,12,18,12,tzinfo=TZ)),1800)

    def test_overnight_window(self):
        w = dict(weekdays=[3],start='19:00',end='04:00',interval_seconds=900)
        self.assertTrue(window_active(w,datetime(2026,12,18,2,tzinfo=TZ)))
        self.assertFalse(window_active(w,datetime(2026,12,18,5,tzinfo=TZ)))

    def test_timezone_conversion(self):
        from datetime import timezone
        # Friday 01:00 UTC is still Thursday in Toronto.
        self.assertEqual(delay(CONFIG,datetime(2026,12,18,1,tzinfo=timezone.utc)),900)

    def test_rate_limit_overrides_priority(self):
        now=datetime(2026,12,17,12,tzinfo=TZ)
        self.assertEqual([delay(CONFIG,now,n) for n in (1,2,3)], [3600,7200,14400])

    def test_validate_rejects_city_and_frequency(self):
        for changes in ({'city':'London'},{'interval_seconds':60},{'auto_book':'yes'}):
            with self.assertRaises(ValueError): validate(dict(CONFIG,**changes))

    @unittest.skipIf(os.name == 'nt', 'Windows access is governed by ACLs')
    def test_private_file_permissions(self):
        with tempfile.TemporaryDirectory() as d, patch.object(helper,'PRIVATE',Path(d)):
            helper.save('config.json',{'test':True})
            self.assertEqual(Path(d).stat().st_mode & 0o777,0o700)
            self.assertEqual((Path(d)/'config.json').stat().st_mode & 0o777,0o600)

HTML = '''<!doctype html><html><body><form onsubmit="return false">
<select id="appointments_consulate_appointment_facility_id"><option value="toronto">Toronto</option></select>
<div id="appointments_consulate_address">Toronto, Ontario</div>
<input id="appointments_consulate_appointment_date" readonly>
<select id="appointments_consulate_appointment_time"><option value="">Choose</option><option value="09:00">09:00</option></select>
<div id="ui-datepicker-div"><span class="ui-datepicker-month">December</span><span class="ui-datepicker-year">2026</span>
<span class="ui-datepicker-month">January</span><span class="ui-datepicker-year">2027</span>
<table><tr>
<td data-year="2027" data-month="0"><a href="#" onclick="document.querySelector('input').value='2027-01-12';return false">12</a></td>
<td data-year="2027" data-month="0" class="ui-datepicker-unselectable"><span>10</span></td>
<td data-year="2027" data-month="1"><a href="#">1</a></td>
</tr></table></div>
<button onclick="document.body.dataset.submitted='yes';this.textContent='Submitted'">Schedule Appointment</button>
</form></body></html>'''

class BrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from playwright.sync_api import sync_playwright
        cls.p = sync_playwright().start()
        cls.browser = cls.p.chromium.launch(channel='chrome',headless=True,chromium_sandbox=True)

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.p.stop()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.private = patch.object(helper,'PRIVATE',Path(self.temp.name)); self.private.start()
        self.events = patch.object(helper,'event'); self.events.start()
        self.notifications = patch.object(helper,'notify'); self.notifications.start()
        self.ctx = self.browser.new_context()
        # All network is mocked. These tests never contact AIS.
        self.ctx.route('**/*',lambda route:route.fulfill(status=200,content_type='text/html',body=HTML))
        self.page = self.ctx.new_page()
        self.page.goto(helper.ORIGIN+'/en-ca/niv/schedule/'+CONFIG['schedule_id']+'/appointment')
        self.c = copy.deepcopy(CONFIG)

    def tearDown(self):
        self.ctx.close(); self.notifications.stop(); self.events.stop(); self.private.stop(); self.temp.cleanup()

    def test_calendar_excludes_disabled_and_february(self):
        with patch('helper.eligible',side_effect=lambda ds,c:eligible(ds,c,date(2026,12,11))):
            found=helper.inspect_calendar(self.page,self.c)
        self.assertEqual(found,date(2027,1,12))

    def test_missing_address_retries_without_reading_calendar(self):
        self.page.locator('#appointments_consulate_address').evaluate('(el)=>el.remove()')
        observed=[]
        with self.assertRaises(RuntimeError):
            helper.inspect_calendar(self.page,self.c,observer=lambda *args:observed.append(args),address_timeout=50)
        self.assertEqual(observed,[])
        self.assertFalse((Path(self.temp.name)/'submission.json').exists())

    def test_wrong_address_never_reads_or_submits(self):
        self.page.locator('#appointments_consulate_address').evaluate('(el)=>el.textContent="Vancouver"')
        with self.assertRaises(RuntimeError):
            helper.inspect_calendar(self.page,self.c,address_timeout=50)
        self.assertFalse((Path(self.temp.name)/'submission.json').exists())

    def test_full_year_observation_never_selects_late_date(self):
        self.c.update(latest_date='2027-02-15',observation_latest_date='2027-12-31')
        self.page.set_content("""<select id="appointments_consulate_appointment_facility_id"><option>Toronto</option></select>
        <div id="appointments_consulate_address">Toronto</div><input id="appointments_consulate_appointment_date">
        <div id="ui-datepicker-div"><span class="ui-datepicker-month"></span><span class="ui-datepicker-year">2027</span>
        <table><tr><td data-year="2027"><a href="#" onclick="document.body.dataset.selected='yes'">20</a></td></tr></table>
        <button class="ui-datepicker-next" onclick="m++;draw()">Next</button></div>
        <script>let m=0;function draw(){document.querySelector('.ui-datepicker-month').textContent=['January','February','March','April','May','June','July','August','September','October','November','December'][m];document.querySelector('td').setAttribute('data-month',m);document.querySelector('td').className=m<2?'ui-datepicker-unselectable':'';}draw();</script>""")
        scopes=[]
        self.assertIsNone(helper.inspect_calendar(self.page,self.c,observer=lambda months,days:scopes.extend(months)))
        self.assertEqual(scopes,[f'2027-{m:02}' for m in range(1,13)])
        self.assertIsNone(self.page.locator('body').get_attribute('data-selected'))

    def test_observer_receives_visible_scope_before_selection(self):
        calls=[]
        with patch('helper.eligible',side_effect=lambda ds,c:eligible(ds,c,date(2026,12,11))):
            target=helper.inspect_calendar(self.page,self.c,observer=lambda scopes,days:calls.append((scopes,days)))
        self.assertEqual(target,date(2027,1,12))
        self.assertEqual(calls[0][0],['2026-12','2027-01'])
        self.assertIn(date(2027,1,12),calls[0][1])
        self.assertNotIn(date(2027,1,10),calls[0][1])

    def test_dry_run_never_clicks_or_writes_submission(self):
        self.page.locator('td a').first.click()
        helper.submit(self.page,self.c,date(2027,1,12),True)
        self.assertIsNone(self.page.locator('body').get_attribute('data-submitted'))
        self.assertFalse((Path(self.temp.name)/'submission.json').exists())

    def test_submit_records_before_click(self):
        self.page.locator('td a').first.click()
        helper.submit(self.page,dict(self.c,auto_book=True),date(2027,1,12),False)
        self.assertEqual(helper.read('submission.json')['status'],'submitted_unverified')
        self.assertEqual(self.page.locator('body').get_attribute('data-submitted'),'yes')

    def test_wrong_date_blocks_submission(self):
        self.page.locator('td a').first.click()
        with self.assertRaises(helper.Pause): helper.submit(self.page,self.c,date(2027,1,13),False)
        self.assertFalse((Path(self.temp.name)/'submission.json').exists())

    def test_untrusted_origin_blocks(self):
        self.page.goto('https://example.com/fixture')
        with self.assertRaises(helper.Pause): helper.trusted(self.page)

    def test_busy_triggers_backoff(self):
        self.page.set_content('<body>System is busy. Please try again later.</body>')
        with self.assertRaises(helper.Backoff): helper.check_blockers(self.page)

    def test_switching_city_waits_for_the_new_calendar_before_recording(self):
        self.page.evaluate("""() => {
            const venue = document.querySelector('select');
            venue.add(new Option('Ottawa', 'ot'));
            venue.onchange = () => {
                const calendar = document.querySelector('#ui-datepicker-div');
                document.querySelector('#appointments_consulate_address').textContent = 'Ottawa';
                calendar.setAttribute('aria-busy', 'true');
                document.querySelector('tr').replaceChildren();
                setTimeout(() => {
                    document.querySelector('tr').innerHTML =
                        '<td data-year="2027" data-month="0"><a href="#">19</a></td>';
                    calendar.removeAttribute('aria-busy');
                }, 450);
            };
        }""")
        seen = []
        with patch('helper.eligible', side_effect=lambda ds,c: eligible(ds, c, date(2026,12,11))):
            target = helper.inspect_calendar(
                self.page, dict(self.c, city='Ottawa'), observer=lambda months, days: seen.append(days),
                allow_switch=True, read_only=True, address_timeout=3000)
        self.assertEqual(seen, [[date(2027,1,19)]])
        self.assertEqual(target, date(2027,1,19))

    def test_busy_calendar_is_not_an_empty_observation(self):
        self.page.locator('#ui-datepicker-div').evaluate("el => el.setAttribute('aria-busy','true')")
        seen = []
        with self.assertRaises(helper.Pause):
            helper.inspect_calendar(self.page, self.c, observer=lambda *a: seen.append(a), address_timeout=250)
        self.assertEqual(seen, [])

    def test_no_slots_is_not_booking(self):
        self.page.locator('td a').evaluate_all('(links)=>links.forEach(a=>a.remove())')
        self.assertIsNone(helper.inspect_calendar(self.page,self.c))

if __name__ == '__main__': unittest.main()
