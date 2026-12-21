import json
import tempfile
import threading
import unittest
from datetime import date
from http.cookiejar import CookieJar
from pathlib import Path
from unittest.mock import patch, MagicMock
from urllib.request import build_opener, HTTPCookieProcessor, Request
from urllib.error import HTTPError
import app
import engine
import helper
from test_helper import HTML, CONFIG

class ReceiptRules(unittest.TestCase):
    def test_receipt_must_match_all_details(self):
        text='Consular Section Interview\n12 January, 2027, 09:00\nToronto'
        self.assertTrue(engine.appointment_evidence(text,date(2027,1,12),'9:00 AM', 'Toronto'))
        self.assertFalse(engine.appointment_evidence(text,date(2027,1,13),'9:00 AM', 'Toronto'))
        self.assertFalse(engine.appointment_evidence(text,date(2027,1,12),'10:00', 'Toronto'))
        self.assertFalse(engine.appointment_evidence(text.replace('Toronto','Ottawa'),date(2027,1,12),'9:00 AM', 'Toronto'))
        self.assertFalse(engine.appointment_evidence('Date of Appointment January 12, 2027 09:00 Toronto',date(2027,1,12),'09:00', 'Toronto'))
        self.assertFalse(engine.appointment_evidence('No appointment scheduled\n'+text,date(2027,1,12),'09:00', 'Toronto'))
    def test_time_formats(self):
        for a,b in [('9:00 AM','09:00'),('12:30 PM','12:30'),('12:15 am','00:15'),('13:45','13:45')]:
            self.assertEqual(engine.normalize_time(a),b)
        self.assertIsNone(engine.normalize_time('28:00'))

class AccountTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        private=patch.object(helper,'PRIVATE',Path(tmp.name))
        private.start(); self.addCleanup(private.stop)
        keychain=patch('helper.keychain')
        self.keys=keychain.start(); self.addCleanup(keychain.stop)
        self.ctrl=app.Controller()
        self.data=dict(email='fixture@example.invalid',schedule_id='000123',password='FAKE-TEST-PASSWORD',
                       earliest_date='2026-12-11',latest_date='2027-01-31',observation_latest_date='2027-12-31')

    def test_save_and_reuse_only_for_same_account(self):
        self.ctrl.configure(self.data)
        stored=helper.read('config.json')
        self.assertFalse(stored['auto_book'])
        self.assertEqual(stored['schedule_id'],'000123')
        self.assertNotIn('schedule_id',self.ctrl.snapshot()['config'])
        self.assertNotIn(self.data['password'],json.dumps(self.ctrl.snapshot()))
        for path in helper.PRIVATE.iterdir():
            self.assertNotIn(self.data['password'],path.read_text(encoding='utf-8'))
        self.keys.return_value.get_password.return_value=self.data['password']
        self.ctrl.configure(dict(self.data,schedule_id='',password='',auto_book=True))
        self.keys.return_value.get_password.assert_called_once_with(helper.SERVICE,self.data['email'])
        self.keys.return_value.set_password.assert_called_once_with(helper.SERVICE,self.data['email'],self.data['password'])
        self.assertTrue(helper.read('config.json')['auto_book'])
        self.ctrl.configure(dict(self.data,schedule_id='',password='',auto_book=False))
        self.assertEqual(helper.read('config.json'),stored)

    def test_one_interval_for_all_days_and_valid_observation_horizon(self):
        data=dict(self.data,interval_seconds=900,observation_latest_date='2027-04-01')
        self.ctrl.configure(data)
        config=helper.read('config.json')
        self.assertEqual((config['interval_seconds'],config['priority_windows']),(900,[]))
        self.assertEqual(self.ctrl.snapshot()['config']['observation_latest_date'],'2027-04-01')
        with self.assertRaises(ValueError):
            self.ctrl.configure(dict(data,observation_latest_date='2026-10-01'))
        self.assertEqual(config,helper.read('config.json'))

    def test_account_change_requires_both_new_fields_before_keychain(self):
        self.ctrl.configure(self.data)
        before=helper.read('config.json')
        self.keys.reset_mock()
        other=dict(self.data,email='other@example.invalid',schedule_id='000456',password='FAKE-OTHER')
        for change in ({'password':''},{'schedule_id':''},{'schedule_id':'invalid'},{'auto_book':'true'}):
            with self.assertRaises(ValueError): self.ctrl.configure(dict(other,**change))
        self.keys.assert_not_called()
        self.assertEqual(helper.read('config.json'),before)
        self.ctrl.configure(other)
        self.keys.return_value.set_password.assert_called_once_with(helper.SERVICE,other['email'],other['password'])
        self.assertEqual(helper.read('config.json')['schedule_id'],other['schedule_id'])

    def test_missing_or_inaccessible_keychain_does_not_replace_config(self):
        self.ctrl.configure(self.data)
        before=helper.read('config.json')
        self.keys.return_value.get_password.return_value=None
        with self.assertRaises(ValueError):
            self.ctrl.configure(dict(self.data,password='',auto_book=True))
        self.keys.return_value.set_password.side_effect=ValueError(self.data['password'])
        with self.assertRaises(RuntimeError) as error:
            self.ctrl.configure(dict(self.data,auto_book=True))
        self.assertNotIn(self.data['password'],str(error.exception))
        self.assertEqual(helper.read('config.json'),before)

    def test_only_explicit_auto_book_allows_submission(self):
        target=date(2027,1,12)
        with patch('engine.Observations'):
            worker=engine.Worker(MagicMock(),{})
        worker.notify=MagicMock()
        worker.submit=MagicMock(return_value=True)
        for config in ({},{'auto_book':False},{'auto_book':'true'}):
            worker.c=config
            self.assertFalse(worker.handle_target(target, 'Toronto'))
            worker.submit.assert_not_called()
        worker.notify.assert_called()
        worker.c={'auto_book':True}
        self.assertTrue(worker.handle_target(target, 'Toronto'))
        worker.submit.assert_called_once_with(target, 'Toronto')

class HTTPTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.private=patch.object(helper,'PRIVATE',Path(self.tmp.name)); self.private.start()
        self.ctrl=app.Controller(); self.server=app.Server(('127.0.0.1',0),self.ctrl)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True); self.thread.start()
        self.origin=f'http://127.0.0.1:{self.server.server_port}'
        self.opener=build_opener(HTTPCookieProcessor(CookieJar()))
        self.opener.open(self.origin+'/').read()
    def tearDown(self):
        self.server.shutdown(); self.server.server_close(); self.thread.join(); self.private.stop(); self.tmp.cleanup()
    def post(self,path,data,headers=None):
        h={'Origin':self.origin,'X-CSRF-Token':self.server.csrf,'Content-Type':'application/json'}
        if headers: h.update(headers)
        return self.opener.open(Request(self.origin+'/api/'+path,json.dumps(data).encode(),h))
    def test_stale_tab_cannot_resume_or_clear_account(self):
        for path in ('resume','resolve','forget','stop','quit'):
            with self.subTest(path=path), self.assertRaises(HTTPError) as rejected:
                self.post(path,{'confirmed_not_booked':True},{'X-Visy-Account':'stale'})
            self.assertEqual(rejected.exception.code,400)
        self.assertFalse(self.ctrl.closing)
        self.assertFalse(self.ctrl.stop_event.is_set())

    def test_requires_session(self):
        with self.assertRaises(HTTPError) as e: build_opener().open(self.origin+'/api/status')
        self.assertEqual(e.exception.code,401)
    def test_rejects_cross_origin_and_missing_csrf(self):
        for h in ({'Origin':'https://example.com'},{'X-CSRF-Token':''}):
            with self.assertRaises(HTTPError) as e: self.post('start',{},h)
            self.assertEqual(e.exception.code,403)
    def test_rejects_dns_rebinding_host(self):
        with self.assertRaises(HTTPError) as e: self.opener.open(Request(self.origin+'/',headers={'Host':'evil.example'}))
        self.assertEqual(e.exception.code,403)
    def test_password_only_goes_to_keychain(self):
        payload=dict(CONFIG,email='fixture@example.invalid',schedule_id='000123',password='FAKE-TEST-PASSWORD',auto_login_ack=True)
        with patch('helper.keychain') as keys:
            self.post('config',payload).read()
            keys.return_value.set_password.assert_called_once_with(helper.SERVICE,'fixture@example.invalid','FAKE-TEST-PASSWORD')
        stored=(Path(self.tmp.name)/'config.json').read_text(encoding='utf-8')
        self.assertNotIn('FAKE-TEST-PASSWORD',stored)
        status=self.opener.open(self.origin+'/api/status').read().decode()
        self.assertNotIn('FAKE-TEST-PASSWORD',status)
    def test_invalid_dates_rejected_before_keychain(self):
        with patch('helper.keychain') as keys:
            with self.assertRaises(HTTPError): self.post('config',dict(CONFIG,email='a@b.c',schedule_id='000123',password='fixture',earliest_date='2027-02-01'))
            keys.assert_not_called()
    def test_cannot_clear_without_explicit_user_resolution(self):
        helper.save('submission.json',{'status':'submitting'})
        with self.assertRaises(HTTPError): self.post('resolve',{})
        self.assertIsNotNone(helper.read('submission.json'))
        self.post('resolve',{'confirmed_not_booked':True}).read()
        self.assertIsNone(helper.read('submission.json'))

class EngineBrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from playwright.sync_api import sync_playwright
        cls.p=sync_playwright().start(); cls.browser=cls.p.chromium.launch(channel='chrome',headless=True,chromium_sandbox=True)
    @classmethod
    def tearDownClass(cls): cls.browser.close(); cls.p.stop()
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.private=patch.object(helper,'PRIVATE',Path(self.tmp.name)); self.private.start()
        self.ctx=self.browser.new_context(); self.ctx.route('**/*',lambda r:r.fulfill(status=200,content_type='text/html',body=self.html))
        self.html=HTML; self.page=self.ctx.new_page(); self.page.goto('https://ais.usvisa-info.com/fixture')
        self.ctrl=MagicMock(); self.ctrl.stop_event.is_set.return_value=False; self.ctrl.focus_event.is_set.return_value=False
        self.worker=engine.Worker(self.ctrl,dict(CONFIG,email='fixture@example.invalid',auto_login_ack=True)); self.worker.page=self.page
        self.worker.notify=MagicMock(); self.worker.result_timeout=2
        self.page.on('dialog',self.worker.on_dialog)
    def tearDown(self): self.ctx.close(); self.private.stop(); self.tmp.cleanup()
    def load_calendar(self):
        self.page.goto(helper.ORIGIN+'/en-ca/niv/schedule/'+CONFIG['schedule_id']+'/appointment')

    def select(self):
        self.load_calendar()
        self.page.locator('td a').first.click()

    def test_existing_booking_stops_before_calendar(self):
        self.html='<p>Consular Section Interview Toronto January 25, 2027 at 08:15</p>'
        self.load_calendar()
        self.worker.wait=MagicMock(side_effect=engine.Stopped)
        with patch.object(self.worker,'ensure_calendar') as calendar, patch.object(self.worker,'submit') as submit:
            with self.assertRaises(engine.Stopped):
                self.worker.check_booking()
            calendar.assert_not_called()
            submit.assert_not_called()
        final=self.ctrl.update.call_args.kwargs
        self.assertEqual(final['state'],'existing')
        self.assertIn('2027-01-25',final['message'])
        self.assertNotIn('receipt',final)
        self.assertIsNone(helper.read('submission.json'))

    def test_unknown_cannot_enter_first_booking(self):
        self.html=HTML.replace('Schedule Appointment','Continue')
        self.load_calendar()
        with self.assertRaises(engine.Intervention):
            self.worker.check_booking()
        self.assertIsNone(helper.read('submission.json'))

    def test_new_booking_detected_before_click_blocks_submit(self):
        self.select()
        self.page.locator('body').evaluate("node=>node.append('Reschedule Appointment')")
        with self.assertRaises(helper.Pause):
            self.worker.submit(date(2027,1,12))
        self.assertIsNone(helper.read('submission.json'))
        self.assertIsNone(self.page.locator('body').get_attribute('data-submitted'))

    def test_earlier_date_query_never_selects_or_submits(self):
        self.html='<p>Consular Section Interview Toronto January 25, 2027 at 08:15</p>'+HTML.replace('Schedule Appointment','Reschedule Appointment')
        self.load_calendar()
        visit=engine.booking_status.detect(self.page, CONFIG['schedule_id'])
        with patch('helper.event'):
            self.assertIn('2027-01-12',self.worker.find_earlier(visit))
        self.assertEqual(self.page.locator('#appointments_consulate_appointment_date').input_value(),'')
        self.assertIsNone(self.page.locator('body').get_attribute('data-submitted'))
        self.assertIsNone(helper.read('submission.json'))
        self.assertEqual(self.worker.c['latest_date'],CONFIG['latest_date'])

    def test_earlier_date_query_excludes_original_day_and_later(self):
        self.html='<p>Consular Section Interview Toronto January 12, 2027 at 08:15</p>'+HTML.replace('Schedule Appointment','Reschedule Appointment')
        self.load_calendar()
        visit=engine.booking_status.detect(self.page, CONFIG['schedule_id'])
        with patch('helper.event'):
            self.assertIn('没有',self.worker.find_earlier(visit))
        self.assertEqual(self.page.locator('#appointments_consulate_appointment_date').input_value(),'')
        self.page.goto(helper.ORIGIN+'/fixture')
        with self.assertRaises(engine.Intervention):
            self.worker.find_earlier(visit)

    def test_normal_timeout_retries_quickly_and_caps_at_one_minute(self):
        self.worker.wait=MagicMock()
        for attempt in (1,2,3,4,10):
            self.worker.retry_transient(TimeoutError(),attempt)
        self.assertEqual([c.args[0] for c in self.worker.wait.call_args_list],[5,15,30,60,60])
        self.assertEqual(self.ctrl.update.call_args.kwargs['state'],'retrying')

    def test_rate_limit_cannot_use_fast_retry(self):
        self.worker.wait=MagicMock(); self.worker.rate=429
        with self.assertRaises(helper.Backoff): self.worker.retry_transient(TimeoutError(),1)
        self.worker.wait.assert_not_called()

    def test_access_denied_cannot_use_fast_retry(self):
        self.worker.wait=MagicMock(); self.worker.rate=403
        with self.assertRaises(engine.Intervention): self.worker.retry_transient(TimeoutError(),1)
        self.worker.wait.assert_not_called()

    def test_preparation_waits_without_reading_calendar_availability(self):
        self.worker.wait=MagicMock(); self.worker.login=MagicMock()
        with patch('engine.time.time',return_value=1000), patch('helper.inspect_calendar') as inspect:
            self.worker.prepare_check(1300)
        self.assertEqual([c.args[0] for c in self.worker.wait.call_args_list],[180,300])
        self.worker.login.assert_called_once()
        inspect.assert_not_called()

    def test_calendar_returns_to_original_schedule_after_login(self):
        self.worker.ensure_calendar()
        self.assertEqual(self.page.url,helper.ORIGIN+'/en-ca/niv/schedule/'+self.worker.c['schedule_id']+'/appointment')
        self.assertIsNone(helper.read('submission.json'))

    def test_calendar_waits_for_delayed_form(self):
        self.html='<script>setTimeout(()=>{document.body.innerHTML=\'<select id="appointments_consulate_appointment_facility_id"></select>\'},200)</script>'
        self.worker.ensure_calendar()
        self.assertTrue(self.page.locator('#appointments_consulate_appointment_facility_id').is_visible())

    def test_missing_calendar_is_retryable_not_immediate_manual_pause(self):
        self.html='<p>Loading</p>'; self.worker.calendar_timeout=100
        with self.assertRaises(RuntimeError): self.worker.ensure_calendar()
        self.assertIsNone(helper.read('submission.json'))

    def test_calendar_still_stops_on_access_denied(self):
        self.html='<p>Access denied</p>'
        with self.assertRaises(helper.Pause): self.worker.ensure_calendar()

    def test_keychain_lookup_only_when_session_expires(self):
        self.html='<label>Email<input></label><label>Password<input type="password"></label><button onclick="location.href=\'/fixture\'">Sign In</button>'
        with patch('helper.keychain') as keys:
            keys.return_value.get_password.return_value='FAKE-PASSWORD'
            self.worker.login()
            keys.assert_not_called()
            for count in (1,2):
                self.worker.last_login_attempt=0
                self.page.goto(helper.ORIGIN+'/en-ca/niv/users/sign_in')
                self.worker.login()
                self.assertEqual(self.page.url,helper.ORIGIN+'/fixture')
                self.worker.login()
                self.assertEqual(keys.return_value.get_password.call_count,count)
            keys.return_value.get_password.assert_called_with(helper.SERVICE,self.worker.c['email'])

    def test_keychain_error_requires_attention_without_leaking_details(self):
        self.html='<label>Email<input></label><label>Password<input type="password"></label><button>Sign In</button>'
        self.page.goto(helper.ORIGIN+'/en-ca/niv/users/sign_in')
        with patch('helper.keychain',side_effect=RuntimeError('FAKE-SECRET')):
            with self.assertRaises(engine.Intervention) as error:
                self.worker.login()
        self.assertNotIn('FAKE-SECRET',str(error.exception))
        self.assertEqual(self.page.get_by_label('Password').input_value(),'')

    def test_automatic_login_with_ack(self):
        self.html=f'''<label for="email">Email *</label><input id="email"><label for="pw">Password</label><input id="pw" type="password"><input type="checkbox" id="policy_confirmed"><label for="policy_confirmed">{engine.ACK_TEXT}</label><button onclick="location.href='/fixture'">Sign In</button>'''
        self.page.goto('https://ais.usvisa-info.com/en-ca/niv/users/sign_in')
        with patch('helper.keychain') as key:
            key.return_value.get_password.return_value='FAKE-PASSWORD'
            self.worker.login()
        self.assertNotIn('/users/sign_in',self.page.url)
    def test_login_silence_retries_but_explicit_error_pauses(self):
        for message,should_pause in [('',False),('Invalid email or password',True)]:
            self.html='<label>Email<input></label><label>Password<input type="password"></label><button>Sign In</button><p>'+message+'</p>'
            self.page.goto('https://ais.usvisa-info.com/en-ca/niv/users/sign_in')
            self.worker.login_timeout=0
            self.worker.last_login_attempt=0
            self.worker.manual=MagicMock()
            with patch('helper.keychain') as key:
                key.return_value.get_password.return_value='FAKE-PASSWORD'
                if should_pause: self.worker.login()
                else:
                    with self.assertRaises(RuntimeError): self.worker.login()
            self.assertEqual(self.worker.manual.called,should_pause)

    def test_hidden_checkbox_uses_visible_label(self):
        self.html=f'''<label for="email">Email *</label><input id="email"><label for="pw">Password</label><input id="pw" type="password"><input style="display:none" type="checkbox" id="policy_confirmed"><label style="display:block;padding:16px" for="policy_confirmed">{engine.ACK_TEXT}</label><button onclick="location.href='/fixture'">Sign In</button>'''
        self.page.goto('https://ais.usvisa-info.com/en-ca/niv/users/sign_in')
        with patch('helper.keychain') as key:
            key.return_value.get_password.return_value='FAKE-PASSWORD'; self.worker.login()
        self.assertNotIn('/users/sign_in',self.page.url)

    def test_changed_ack_requires_intervention(self):
        self.html='<label>Email<input></label><label>Password<input type="password"></label><input type="checkbox" id="policy_confirmed"><label for="policy_confirmed">I accept a new agreement</label><button>Sign In</button>'
        self.page.goto('https://ais.usvisa-info.com/en-ca/niv/users/sign_in')
        self.worker.manual=MagicMock()
        with patch('helper.keychain') as key:
            key.return_value.get_password.return_value='FAKE-PASSWORD'; self.worker.login()
        self.worker.manual.assert_called_once()
        self.assertFalse(self.page.locator('#policy_confirmed').is_checked())
    def test_submit_and_confirm_receipt_automatically(self):
        self.select()
        self.page.get_by_role('button',name='Schedule Appointment').evaluate("b=>b.onclick=()=>{document.body.innerHTML='<h1>Appointment Confirmation</h1><p>Toronto — January 12, 2027 at 09:00</p>'}")
        self.assertTrue(self.worker.submit(date(2027,1,12)))
        self.assertEqual(helper.read('submission.json')['status'],'confirmed')
    def test_two_step_confirmation_automatically(self):
        self.select()
        self.page.get_by_role('button',name='Schedule Appointment').evaluate('''b=>b.onclick=()=>{document.body.innerHTML='<h1>Appointment Confirmation</h1><p>Toronto January 12, 2027 09:00</p><button id="confirm">Confirm Appointment</button>';document.querySelector('#confirm').onclick=()=>{document.querySelector('#confirm').remove()}}''')
        self.assertTrue(self.worker.submit(date(2027,1,12)))
        self.assertEqual(helper.read('submission.json')['status'],'confirmed')
    def test_unknown_result_locks_without_false_success(self):
        self.select(); self.worker.result_timeout=0
        self.worker.submit(date(2027,1,12))
        self.assertEqual(helper.read('submission.json')['status'],'submitting')
        self.assertEqual(self.page.locator('body').get_attribute('data-submitted'),'yes')
        self.assertFalse(any(call.kwargs.get('state')=='success' for call in self.ctrl.update.call_args_list))
    def test_explicit_slot_loss_resumes(self):
        self.select()
        self.page.get_by_role('button',name='Schedule Appointment').evaluate("b=>b.onclick=()=>{document.body.innerHTML='The selected appointment is no longer available'}")
        self.assertFalse(self.worker.submit(date(2027,1,12)))
        self.assertIsNone(helper.read('submission.json'))
    def test_read_only_recovery(self):
        self.load_calendar()
        record={'date':'2027-01-12','time':'09:00','city':'Toronto','status':'submitting'}
        helper.save('submission.json',record)
        self.page.set_content('<h1>Consular Section Interview</h1><p>Toronto January 12, 2027 9:00 AM</p>')
        self.assertTrue(self.worker.recover(record))
        self.assertEqual(helper.read('submission.json')['status'],'confirmed')
    def test_wrong_city_receipt_does_not_confirm(self):
        self.load_calendar()
        record={'date':'2027-01-12','time':'09:00','city':'Toronto','status':'submitting'}
        self.page.set_content('<h1>Consular Section Interview</h1><p>Ottawa January 12, 2027 09:00</p>')
        self.assertFalse(self.worker.verify(record))
    def test_first_receipt_requires_bound_application(self):
        record=dict(date='2027-01-12',time='09:00',city='Toronto',status='submitting')
        receipt='<h1>Appointment Confirmation</h1><p>Toronto January 12, 2027 09:00</p>'
        self.html=receipt
        for path in ('/fixture', '/en-ca/niv/schedule/999/appointment'):
            self.page.goto(helper.ORIGIN+path)
            self.assertFalse(self.worker.verify(record))
        self.html=f'<article><a href="/en-ca/niv/schedule/999/appointment">Other</a>{receipt}</article>'
        self.page.goto(helper.ORIGIN+'/en-ca/niv/groups')
        self.assertFalse(self.worker.verify(record))
        self.page.set_content(self.html.replace('999',CONFIG['schedule_id']))
        self.assertTrue(self.worker.verify(record))

    def test_pending_failed_or_conflicting_first_receipt_stays_locked(self):
        self.load_calendar()
        record=dict(date='2027-01-12',time='09:00',city='Toronto',status='submitting')
        helper.save('submission.json',record)
        for warning in ('Appointment pending','Submission failed','Appointment not confirmed','Confirm your appointment',
                        'The selected appointment is no longer available','January 18, 2027 14:00',
                        'Ottawa 09:00','<button>Confirm</button>',
                        '<input id="appointments_consulate_appointment_date">'):
            with self.subTest(warning=warning):
                self.page.set_content('<h1>Appointment Confirmation</h1>'
                                      '<p>Toronto January 12, 2027 09:00</p>'+warning)
                self.assertFalse(self.worker.recover(record))
                self.assertEqual(helper.read('submission.json'),record)
                self.assertEqual(self.ctrl.update.call_args.kwargs['state'],'uncertain')

    def test_legitimate_confirmation_prompt_is_not_a_receipt(self):
        self.select()
        self.page.locator('button').evaluate("""el=>el.onclick=()=>{
            document.body.innerHTML='<h1>Confirm your appointment</h1><p>Toronto January 12, 2027 09:00</p>'+
                '<button>Confirm Appointment</button>';
            document.querySelector('button').onclick=()=>document.body.innerHTML=
                '<h1>Appointment Confirmation</h1><p>Toronto January 12, 2027 09:00</p>'
        }""")
        self.assertTrue(self.worker.submit(date(2027,1,12)))
        self.assertEqual(self.page.locator('h1').inner_text(),'Appointment Confirmation')
        self.assertEqual(self.worker.record()['status'],'confirmed')

    def test_wrong_first_confirmation_destination_is_never_clicked(self):
        self.select()
        self.page.locator('button').evaluate("""el=>el.onclick=()=>{
            document.body.innerHTML='<h1>Appointment Confirmation</h1><p>Toronto January 12, 2027 09:00</p>'+
                '<button formaction="/en-ca/niv/schedule/999/appointment">Confirm Appointment</button>';
            document.querySelector('button').onclick=()=>document.body.dataset.sent='yes'
        }""")
        self.assertTrue(self.worker.submit(date(2027,1,12)))
        self.assertIsNone(self.page.locator('body').get_attribute('data-sent'))
        self.assertEqual(self.worker.record()['status'],'submitting')
        self.assertEqual(self.ctrl.update.call_args.kwargs['state'],'uncertain')

    def test_slot_loss_cannot_be_mistaken_for_first_receipt(self):
        self.select()
        self.page.locator('button').evaluate("""el=>el.onclick=()=>{
            document.body.innerHTML='<h1>Appointment Confirmation</h1><p>Toronto January 12, 2027 09:00</p>'+
                '<p>The selected appointment is no longer available</p>'
        }""")
        self.assertFalse(self.worker.submit(date(2027,1,12)))
        self.assertIsNone(self.worker.record())
        self.assertEqual(helper.read('last_submission.json')['status'],'rejected')

    def test_changed_first_time_prevents_send(self):
        self.select()
        self.page.locator('select').last.evaluate('el=>el.onchange=()=>el.selectedIndex=0')
        with self.assertRaises(engine.Intervention):
            self.worker.submit(date(2027,1,12))
        self.assertIsNone(self.worker.record())
        self.assertIsNone(self.page.locator('body').get_attribute('data-submitted'))

    def test_stop_before_submit_prevents_write(self):
        self.select(); self.ctrl.stop_event.is_set.return_value=True
        with self.assertRaises(engine.Stopped): self.worker.submit(date(2027,1,12))
        self.assertIsNone(helper.read('submission.json'))

if __name__=='__main__': unittest.main()
