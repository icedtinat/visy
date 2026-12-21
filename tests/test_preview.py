"""Desktop UI regression tests. All requests, including the API, stay in memory."""
from datetime import datetime, timedelta
from pathlib import Path
import re
import unittest
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from playwright.sync_api import expect, sync_playwright

from system_support import chrome_path

WEB = Path(__file__).resolve().parents[1] / 'web'
URL = 'https://visy.invalid/'
NOW = datetime(2032, 3, 4, 12, tzinfo=ZoneInfo('America/Toronto'))
EMAIL = 'reader@visy.invalid'
GROUP_PROMPT = re.compile(r'申请组编号|group id|/schedule/', re.I)


def day(offset):
    return (NOW.date() + timedelta(days=offset)).isoformat()


DATES = dict(earliest_date=day(1), latest_date=day(9),
             observation_latest_date=day(24), interval_seconds=900)
ORIGINAL = dict(city='Toronto', date=day(10), time='09:30')


def snapshot(state='idle', running=False, **extra):
    configured = state != 'idle'
    config = dict(email=EMAIL, auto_login_ack=False, detect_only=True,
                  auto_book=False, interval_seconds=900) if configured else {}
    return dict(state=state, configured=configured, running=running, config=config,
                account_id='account-1' if configured else 'anonymous',
                today=day(0), message='', logs=[], next_check=None,
                last_check=None, receipt=None, **extra)


class DesktopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pw = sync_playwright().start()
        cls.addClassCleanup(pw.stop)
        cls.browser = pw.chromium.launch(channel='chrome' if chrome_path() else None,
                                         headless=True, chromium_sandbox=True)
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        context = self.browser.new_context(reduced_motion='reduce', service_workers='block',
                                           color_scheme='light', locale='zh-CN',
                                           timezone_id='America/Toronto')
        self.addCleanup(context.close)
        self.status = snapshot()
        self.observations = dict(successful_checks=0, changes=[], recent=[])
        self.errors, self.posts = [], []
        self.offline = False
        self.reject = None
        self.revoked = False
        context.route('**/*', self.serve)
        self.page = context.new_page()
        self.page.set_default_timeout(3000)
        self.page.clock.install(time=NOW)
        self.page.on('pageerror', lambda err: self.errors.append(str(err)))
        self.find = self.page.locator

    def tearDown(self):
        self.assertEqual(self.errors, [])

    def serve(self, route):
        request = route.request
        if not request.url.startswith(URL):
            self.errors.append('Unexpected external request')
            return route.abort()
        path = urlsplit(request.url).path
        if path == '/':
            html = (WEB / 'index.html').read_text(encoding='utf-8').replace('__CSRF__', 'local-test')
            return route.fulfill(body=html, content_type='text/html; charset=utf-8',
                headers={'Content-Security-Policy': "default-src 'self'; img-src 'self' data:"})
        if path == '/icons/visy.png':
            return route.fulfill(path=WEB / 'visy.png')
        if path in ('/app.js', '/effects.js', '/controls.js', '/history.js', '/style.css'):
            return route.fulfill(path=WEB / path[1:])
        if self.offline:
            return route.abort()
        if path == '/api/status':
            return route.fulfill(json=self.status)
        if path == '/api/observations':
            return route.fulfill(json=self.observations)
        if request.method != 'POST' or request.headers.get('x-csrf-token') != 'local-test':
            self.errors.append('Unexpected path or missing CSRF header: ' + path)
            return route.abort()
        data = request.post_data_json
        self.posts.append((path, data))
        if self.revoked:
            self.revoked = False
            return route.fulfill(status=403, json={'error': '连接已更新'})
        if self.reject == path:
            return route.fulfill(status=400, json={'error': '请重新核对当前账号和原预约后再授权。'})
        if path in ('/api/config', '/api/start') and data.get('account_id') != self.status['account_id']:
            self.errors.append('Missing or stale account key')
            return route.fulfill(status=400, json={'error': '账号已更换'})
        if path == '/api/config':
            self.status['config'].update({k: v for k, v in data.items()
                                          if k not in ('password', 'schedule_id')})
            self.status.update(state='idle', configured=True, account_id='configured-' + str(len(self.posts)))
            return route.fulfill(json={'ok': True, 'account_id': self.status['account_id']})
        elif path == '/api/start':
            if self.status['config'].get('detect_only'):
                self.status.update(state='unbooked', running=False)
            else:
                self.monitoring()
        elif path == '/api/reschedule':
            self.status['config'].update({k: data[k] for k in (*DATES, 'cities')})
            self.monitoring(rescheduling=True)
        elif path == '/api/stop':
            self.status.update(state='paused', running=False, next_check=None,
                               rescheduling=False, can_reschedule=False, approval_id=None)
        elif path == '/api/forget':
            self.status = snapshot(platform=self.status.get('platform'))
        elif path == '/api/resolve':
            self.status.update(receipt=None, state='paused')
        elif path not in ('/api/quit', '/api/focus', '/api/resume'):
            self.errors.append('Unexpected POST: ' + path)
            return route.abort()
        return route.fulfill(json={'ok': True})

    def monitoring(self, rescheduling=False):
        self.status.update(state='scheduled', running=True, rescheduling=rescheduling,
                           can_reschedule=False, approval_id=None,
                           last_check=NOW.isoformat(), next_check=NOW.timestamp() + 900)

    def load(self, target='#home'):
        self.page.goto(URL)
        self.find(target).wait_for()

    def click(self, selector):
        self.find(selector).click()

    def set_dates(self):
        self.page.evaluate("""values => {
          for (const [id, value] of Object.entries(values)) {
            const field = document.getElementById(id);
            field.value = value;
            field.dispatchEvent(new Event('change', { bubbles: true }));
          }
        }""", dict(earliest=day(1), latest=day(9), through=day(24), interval='900'))

    def check_home_title(self, chinese, english):
        expect(self.find('#home-title')).to_have_text(chinese)
        self.click('[data-lang]')
        expect(self.find('#home-title')).to_have_text(english)
        self.click('[data-lang]')

    def existing(self):
        self.status = snapshot('existing', True, current_visit=ORIGINAL,
                               last_earlier_date=day(9), can_reschedule=True,
                               approval_id='single-use-approval')
        self.load()
        self.set_dates()

    def test_welcome_guide_theme_and_language(self):
        self.load('#welcome')
        self.assertEqual(self.find('#guest-logo .brand').inner_text().strip(), '')
        self.click('[data-theme-toggle]')
        expect(self.find('html')).to_have_attribute('data-theme', 'dark')
        self.click('[data-lang]')
        expect(self.find('#welcome h1')).to_have_text('Let Your Mac Watch For U.S. Visa Interviews')
        expect(self.find('.intro-note')).to_contain_text('Keychain')
        self.click('#welcome [data-go=guide]')
        expect(self.find('#guide li')).to_have_count(3)
        expect(self.find('#guide')).not_to_contain_text(GROUP_PROMPT)
        self.click('#guide [data-back]')
        self.click('#get-started')
        expect(self.find('#connect')).to_have_text('Connect & Check')
        self.assertGreater(self.find('#guest-logo .visy-icon').bounding_box()['width'], 50)
        self.assertFalse(self.posts)

    def test_windows_account_copy_uses_the_local_credential_manager(self):
        self.status = snapshot(platform='win32')
        self.load('#welcome')
        for lang, manager in (('zh-CN', 'Windows 凭据管理器'), ('en', 'Windows Credential Manager')):
            if lang == 'en':
                self.click('[data-lang]')
                expect(self.find('#welcome h1')).to_have_text('Let Your PC Watch For U.S. Visa Interviews')
            expect(self.find('.intro-note')).to_contain_text(manager)
            self.click('#get-started')
            expect(self.find('#password-hint')).to_contain_text(manager)
            expect(self.find('#account .side-note')).to_contain_text(manager)
            expect(self.find('body')).not_to_contain_text(re.compile(r'钥匙串|Keychain|Mac|\{device\}|\{vault\}'))
            self.click('#account [data-back]')
        self.assertFalse(self.posts)

    def test_windows_update_disconnect_and_credential_errors(self):
        self.status = snapshot('attention', platform='win32')
        self.status['message'] = '无法访问 Windows 凭据管理器。'
        self.load()
        self.click('[data-theme-toggle]')
        self.click('[data-lang]')
        expect(self.find('#detail')).to_contain_text('Windows Credential Manager')
        expect(self.find('.rail-bottom')).to_contain_text('Keep your PC awake and online.')
        self.click('#rail [data-go=settings]')
        expect(self.find('#settings h1')).to_have_text('Your Account And This PC')
        expect(self.find('#account-note')).to_contain_text('Windows Credential Manager')
        self.click('#edit')
        expect(self.find('#password-hint')).to_contain_text('Leave blank')
        self.click('[data-lang]')
        expect(self.find('#password-hint')).to_contain_text('Windows 凭据管理器')
        self.click('#account [data-back]')
        self.click('#forget')
        expect(self.find('#review-note')).to_contain_text('Windows 凭据管理器')
        self.click('#confirm')
        expect(self.find('#welcome')).to_be_visible()
        expect(self.find('.intro-note')).to_contain_text('Windows 凭据管理器')
        self.assertEqual([p for p, _ in self.posts], ['/api/forget'])

    def test_windows_native_close_warning_and_quit(self):
        self.status = snapshot('scheduled', True, platform='win32')
        self.status['config'].update(**DATES, auto_book=True, detect_only=False)
        self.monitoring()
        self.load()
        self.click('[data-theme-toggle]')  # Chrome requires user interaction before prompting.
        with self.page.expect_event('dialog') as event:
            self.page.close(run_before_unload=True)
        self.assertEqual(event.value.type, 'beforeunload')
        event.value.dismiss()
        expect(self.find('#monitor')).to_contain_text('暂停监控')
        self.assertFalse(self.posts)
        self.click('#rail [data-quit]')
        self.click('#confirm')
        expect(self.find('#closed')).to_be_visible()
        self.assertEqual([p for p, _ in self.posts], ['/api/quit'])
        self.assertTrue(self.page.evaluate("() => dispatchEvent(new Event('beforeunload', {cancelable:true}))"))

    def test_primary_buttons_in_both_themes(self):
        self.page.emulate_media(reduced_motion='no-preference')
        self.load('#welcome')
        palettes = {
            'light': ('rgb(32, 32, 32)', 'rgb(255, 255, 255)', 'rgb(52, 52, 52)'),
            'dark': ('rgb(255, 255, 255)', 'rgb(23, 23, 23)', 'rgb(237, 237, 237)'),
        }
        for selector in ('#get-started', '#connect', '#monitor'):
            button = self.find(selector)
            for theme, (background, foreground, hover) in palettes.items():
                with self.subTest(selector=selector, theme=theme):
                    if self.find('html').get_attribute('data-theme') != theme:
                        self.click('[data-theme-toggle]')
                    self.page.mouse.move(0, 0)
                    expect(button).to_be_enabled()
                    expect(button).to_have_css('opacity', '1')
                    expect(button).to_have_css('color', foreground)
                    self.assertNotIn('background', button.evaluate('b => getComputedStyle(b).transitionProperty'))
                    expect(button).to_have_css('background-color', background)
                    button.hover()
                    expect(button).to_have_css('background-color', hover)
                    expect(button).to_have_css('color', foreground)
            if selector == '#get-started':
                button.click()
            elif selector == '#connect':
                self.status = snapshot('unbooked')
                self.load()

    def test_inline_login_validation_in_both_languages(self):
        self.load('#welcome')
        self.click('#get-started')
        expect(self.find('#account-form')).to_have_js_property('noValidate', True)
        for email, password in (('邮箱', '密码'), ('email', 'password')):
            with self.subTest(language=email):
                if email == 'email':
                    self.click('[data-lang]')
                expect(self.find('#account')).not_to_contain_text(GROUP_PROMPT)
                self.find('#email').fill('invalid')
                self.click('#connect')
                expect(self.find('#email-error')).to_have_attribute('role', 'alert')
                expect(self.find('#email-error')).to_be_visible()
                expect(self.find('#email-error')).to_contain_text(re.compile(email, re.I))
                expect(self.find('#email')).to_have_attribute('aria-invalid', 'true')
                self.find('#email').fill(EMAIL)
                self.click('#connect')
                expect(self.find('#email')).not_to_have_attribute('aria-invalid', 'true')
                expect(self.find('#password-error')).to_have_attribute('role', 'alert')
                expect(self.find('#password-error')).to_be_visible()
                expect(self.find('#password-error')).to_contain_text(re.compile(password, re.I))
                expect(self.find('#password')).to_have_attribute('aria-invalid', 'true')
                self.assertEqual(self.posts, [])

    def test_guest_quit_is_available_before_setup_and_can_be_cancelled(self):
        self.page.set_viewport_size(dict(width=320, height=740))
        self.load('#welcome')
        expect(self.find('#guest-quit')).to_have_text('退出应用')
        self.click('#guest-quit')
        self.click('#cancel')
        self.assertFalse(self.posts)
        self.click('[data-theme-toggle]')
        self.click('[data-lang]')
        self.click('#get-started')
        expect(self.find('#guest-quit')).to_have_text('Quit App')
        self.assertLessEqual(self.page.evaluate('document.documentElement.scrollWidth'), 320)
        self.click('#guest-quit')
        expect(self.find('#confirm')).to_have_text('Stop & Quit')
        self.click('#confirm')
        expect(self.find('#closed')).to_be_visible()
        expect(self.find('#guest-quit')).to_be_hidden()
        self.assertEqual(self.posts, [('/api/quit', {})])

    def test_date_validation_switches_language_without_moving_focus(self):
        for move in (False, True):
            with self.subTest(move=move):
                self.status = (snapshot('existing', True, current_visit=ORIGINAL,
                                        last_earlier_date=day(9), can_reschedule=True,
                                        approval_id='single-use-approval') if move else snapshot('unbooked'))
                self.load()
                self.click('#monitor')
                expect(self.find('#date-error')).to_contain_text('今天')
                self.click('[data-lang]')
                expect(self.find('#date-error')).to_contain_text('today')
                expect(self.find('[data-lang]')).to_be_focused()
                expect(self.find('.picker-trigger[aria-invalid=true]')).to_have_count(1)
                self.click('[data-lang]')
                expect(self.find('#date-error')).to_contain_text('今天')
                self.set_dates()
                expect(self.find('#date-error')).to_be_hidden()
                expect(self.find('.picker-trigger[aria-invalid=true]')).to_have_count(0)
        self.assertFalse(self.posts)

    def test_saved_password_can_be_reused_only_for_same_email(self):
        self.status = snapshot('unbooked')
        self.load()
        self.click('#rail [data-go=settings]')
        self.click('#edit')
        self.find('#email').fill('different@visy.invalid')
        self.click('#connect')
        expect(self.find('#password-error')).to_be_visible()
        self.assertEqual(self.posts, [])
        self.find('#email').fill(EMAIL)
        self.find('#auto-ack').check()
        self.click('#connect')
        expect(self.find('#preferences')).to_be_visible()
        self.assertEqual([path for path, _ in self.posts], ['/api/config', '/api/start'])
        config = self.posts[0][1]
        self.assertEqual(config['email'], EMAIL)
        self.assertFalse(config.get('password'))
        self.assertNotIn('schedule_id', config)
        self.assertTrue(config['auto_login_ack'])
        self.assertTrue(config['detect_only'])
        self.assertFalse(config['auto_book'])

    def test_new_user_connect_book_and_pause(self):
        self.load('#welcome')
        self.click('#get-started')
        expect(self.find('#schedule-id')).to_have_count(0)
        for field in ('email', 'password'):
            expect(self.find('#' + field)).to_have_value('')
        self.click('#connect')
        self.assertEqual(self.posts, [])
        self.find('#email').fill(EMAIL)
        self.find('#password').fill('fixture-password')
        self.click('#connect')
        self.find('#preferences').wait_for()
        self.check_home_title('美签面签预约', 'U.S. Visa Interview Booking')
        self.assertEqual([path for path, _ in self.posts], ['/api/config', '/api/start'])
        config = self.posts[0][1]
        self.assertTrue(config['detect_only'])
        self.assertFalse(config['auto_book'])
        self.assertEqual(config['email'], EMAIL)
        self.assertEqual(config['password'], 'fixture-password')
        self.assertFalse(config.get('auto_login_ack'))
        self.assertNotIn('schedule_id', config)
        self.assertNotIn('cities', config)
        expect(self.find('#password')).to_have_value('')
        for field in ('earliest', 'latest'):
            expect(self.find('#' + field)).to_have_value('')
        self.click('#monitor')
        expect(self.find('#date-error')).to_be_visible()
        self.assertEqual(len(self.posts), 2)
        self.set_dates()
        self.click('#monitor')
        expect(self.find('#values')).to_contain_text('15')
        self.click('#cancel')
        self.assertEqual(len(self.posts), 2)
        self.click('#monitor')
        self.click('#confirm')
        expect(self.find('#monitor')).to_contain_text('暂停监控')
        self.assertEqual([path for path, _ in self.posts[2:]], ['/api/config', '/api/start'])
        job = self.posts[2][1]
        self.assertEqual({k: job[k] for k in DATES}, DATES)
        self.assertTrue(job['auto_book'])
        self.assertEqual(job['cities'], ['Toronto'])
        self.assertFalse(job.get('detect_only'))
        self.assertFalse(job.get('password'))
        self.assertNotIn('schedule_id', job)
        self.click('#monitor')
        expect(self.find('#monitor')).to_contain_text('启动自动预约')
        self.assertEqual(self.posts[-1][0], '/api/stop')
        storage = self.page.evaluate("JSON.stringify([localStorage, sessionStorage, location.href])")
        for value in ('fixture-password', EMAIL):
            self.assertNotIn(value, storage)

    def test_location_picker_saves_in_click_order_for_first_appointment(self):
        self.status = snapshot('unbooked')
        self.load()
        self.set_dates()
        trigger = self.find('#cities-trigger')
        menu = self.find('#cities-menu')
        expect(trigger).to_have_text('多伦多')
        trigger.click()
        expect(menu).to_have_attribute('aria-multiselectable', 'true')
        expect(menu.locator('[role=option]')).to_have_count(7)
        toronto = menu.locator('[data-city=Toronto]')
        expect(toronto).to_have_attribute('aria-disabled', 'true')
        self.page.keyboard.press('Space')
        expect(toronto).to_have_attribute('aria-selected', 'true')
        self.page.keyboard.press('ArrowDown')
        self.page.keyboard.press('Space')
        vancouver = menu.locator('[data-city=Vancouver]')
        expect(vancouver).to_have_attribute('aria-selected', 'true')
        expect(vancouver).to_have_css('background-color', 'rgba(0, 0, 0, 0)')
        toronto.click()
        menu.locator('[data-city=Halifax]').click()
        menu.locator('[data-city=Calgary]').click()
        self.page.keyboard.press('Escape')
        expect(trigger).to_be_focused()
        expect(menu).to_be_hidden()
        self.click('[data-lang]')
        expect(trigger.locator('.city-chip')).to_have_text(['Vancouver', 'Halifax', 'Calgary'])
        trigger.click()
        self.click('#home-title')
        expect(menu).to_be_hidden()
        self.click('#monitor')
        expect(self.find('#values')).to_contain_text('Vancouver, Halifax, Calgary')
        self.click('#confirm')
        expect(trigger).to_be_disabled()
        self.assertEqual(self.posts[0][1]['cities'], ['Vancouver', 'Halifax', 'Calgary'])
        self.load()
        expect(trigger).to_be_disabled()
        expect(trigger.locator('.city-chip')).to_have_text(['Vancouver', 'Halifax', 'Calgary'])

    def test_reschedule_locations_are_separate_from_current_appointment(self):
        original = dict(ORIGINAL, city='Vancouver')
        self.status = snapshot('existing', True, current_visit=original,
                               last_earlier_date=day(9), can_reschedule=True, approval_id='approved')
        self.status['config']['cities'] = None
        self.load()
        self.set_dates()
        expect(self.find('#visit-city')).to_have_text('温哥华')
        expect(self.find('#cities-trigger')).to_have_text('温哥华')
        self.click('#cities-trigger')
        for city in ('Quebec City', 'Ottawa', 'Vancouver'):
            self.click(f'#cities-menu [data-city="{city}"]')
        self.page.keyboard.press('Escape')
        self.click('#monitor')
        expect(self.find('#values')).to_contain_text('温哥华 · ' + day(10))
        expect(self.find('#values')).to_contain_text('魁北克市、渥太华')
        expect(self.find('#review-note')).to_contain_text('面签领馆可能会变更')
        self.click('#confirm')
        expect(self.find('#cities-trigger')).to_be_disabled()
        self.assertEqual(self.posts, [('/api/reschedule', dict(
            approved=True, approval_id='approved', original=original, cities=['Quebec City', 'Ottawa'], **DATES))])
        expect(self.find('#visit-city')).to_have_text('温哥华')
        expect(self.find('#cities-trigger .city-chip')).to_have_text(['魁北克市', '渥太华'])

    def test_locations_fit_narrow_screen_and_dark_theme(self):
        self.status = snapshot('unbooked')
        self.page.set_viewport_size(dict(width=340, height=650))
        self.load()
        self.click('[data-theme-toggle]')
        self.click('[data-lang]')
        self.click('#cities-trigger')
        for city in ('Vancouver', 'Ottawa', 'Montreal', 'Calgary', 'Halifax', 'Quebec City'):
            self.click(f'#cities-menu [data-city="{city}"]')
        expect(self.find('#cities-menu [aria-selected=true]')).to_have_count(7)
        expect(self.find('#cities-trigger .city-chip')).to_have_count(7)
        box = self.find('#cities-menu').bounding_box()
        self.assertGreaterEqual(box['x'], 0)
        self.assertLessEqual(box['x'] + box['width'], 340)
        self.assertTrue(self.find('#cities-trigger').evaluate('e => e.scrollWidth <= e.clientWidth'))
        self.page.keyboard.press('Escape')
        self.assertFalse(self.posts)

    def test_reschedule_only_earlier_and_only_once(self):
        self.existing()
        self.check_home_title('美签面签改期', 'Reschedule Your U.S. Visa Interview')
        expect(self.find('#visit')).to_contain_text('09:30')
        self.click('.picker-trigger[aria-label="最晚可接受日期"]')
        expect(self.find(f'.picker-menu:visible .calendar-grid [aria-label="{day(10)}"]')).to_be_disabled()
        self.click(f'.picker-menu:visible .calendar-grid [aria-label="{day(9)}"]')
        self.click('#monitor')
        expect(self.find('#confirm')).to_have_text('授权并启动')
        expect(self.find('#values')).to_contain_text('09:30')
        expect(self.find('#review-note')).not_to_contain_text('面签领馆可能会变更')
        self.click('#cancel')
        self.assertEqual(self.posts, [])
        self.click('#monitor')
        self.click('#confirm')
        expect(self.find('#monitor')).to_contain_text('暂停监控')
        self.assertEqual(self.posts, [('/api/reschedule', dict(
            approved=True, approval_id='single-use-approval', original=ORIGINAL, cities=['Toronto'], **DATES))])
        self.click('#monitor')
        expect(self.find('#monitor')).not_to_contain_text('暂停监控')
        self.load()
        self.assertEqual([p for p, _ in self.posts], ['/api/reschedule', '/api/stop'])
        self.assertNotIn('授权并启动', self.find('body').inner_text())

    def test_rejected_approval_does_not_fall_back_to_booking(self):
        self.existing()
        self.reject = '/api/reschedule'
        self.click('#monitor')
        self.click('#confirm')
        expect(self.find('#toast')).to_be_visible()
        self.assertEqual([p for p, _ in self.posts], ['/api/reschedule'])

    def test_running_phases_never_allow_a_second_start(self):
        self.status = snapshot('connecting', True)
        self.status['config'].update(**DATES, auto_book=True, detect_only=False)
        for state in ('connecting', 'reconnecting', 'checking', 'scheduled', 'monitoring',
                      'retrying', 'backoff', 'recovering', 'booking', 'verifying', 'attention'):
            with self.subTest(state=state):
                waiting = state in ('scheduled', 'monitoring', 'retrying', 'backoff', 'recovering')
                self.status.update(state=state, next_check=NOW.timestamp() + 900 if waiting else None)
                self.load()
                text = self.find('#home').inner_text()
                for forbidden in ('启动自动预约', '启动自动改签', '授权并启动'):
                    self.assertNotIn(forbidden, text)
                if waiting:
                    expect(self.find('#countdown')).to_be_visible()
        self.assertEqual(self.posts, [])

    def test_booking_status_not_verified(self):
        self.status = snapshot('attention', True)
        self.status['message'] = '请在预约窗口完成验证码。'
        self.load()
        expect(self.find('#home')).to_contain_text('验证码')
        expect(self.find('#preferences')).to_be_hidden()
        self.status.update(state='existing', can_reschedule=False, current_visit=ORIGINAL)
        self.load()
        expect(self.find('#visit')).to_contain_text('09:30')
        self.assertNotIn('启动自动改签', self.find('#home').inner_text())
        self.assertEqual(self.posts, [])

    def test_uncertain_submission_needs_explicit_confirmation(self):
        self.status = snapshot('uncertain')
        self.status['receipt'] = dict(ORIGINAL, status='submitting')
        self.load()
        self.find('#home button').filter(has_text='解除').click()
        expect(self.find('#confirm')).to_be_disabled()
        self.click('#verified')
        self.click('#confirm')
        expect(self.find('#status')).to_contain_text('暂停')
        self.assertEqual(self.posts, [('/api/resolve', {'confirmed_not_booked': True})])

    def test_confirmed_receipt_keeps_original_and_new_time_separate(self):
        self.status = snapshot('success')
        self.status['receipt'] = dict(operation='reschedule', original=ORIGINAL,
                                      date=day(1), time='08:15', city='Montreal', status='confirmed')
        self.load()
        expect(self.find('#home')).to_contain_text('08:15')
        expect(self.find('#visit-city')).to_have_text('蒙特利尔')
        expect(self.find('#detail')).to_contain_text('多伦多')
        body = self.find('#home').inner_text()
        for forbidden in ('启动自动预约', '启动自动改签', '解除'):
            self.assertNotIn(forbidden, body)
        self.assertEqual(self.posts, [])

    def test_history_empty_and_recorded_dates(self):
        self.status = snapshot('unbooked')
        self.load()
        self.click('#rail [data-go=history]')
        expect(self.find('#history')).to_be_visible()
        expect(self.find('#export')).to_be_hidden()
        expect(self.find('#changes tr')).to_have_count(0)
        rows = [dict(day=day(i+1), observed=NOW.replace(hour=11-i).isoformat(),
                     kind=kind, target=True)
                for i, kind in enumerate(('new', 'reappeared', 'removed'))]
        rows[0]['city'] = 'Vancouver'
        rows[1]['city'] = 'Montreal'
        self.observations.update(successful_checks=4, changes=rows, recent=rows)
        self.load()
        expect(self.find('#latest-changes tbody tr')).to_have_count(3)
        expect(self.find('#latest-changes tbody td:nth-child(2)')).to_have_text(['温哥华', '蒙特利尔', '多伦多'])
        self.click('#rail [data-go=history]')
        expect(self.find('#export')).to_be_visible()
        expect(self.find('#export')).to_have_attribute('href', '/api/observations.csv')
        expect(self.find('#changes')).to_contain_text('11:00')
        self.click('[data-lang]')
        expect(self.find('#history h1')).to_have_text('When Did U.S. Visa Interviews Open Up?')
        expect(self.find('#changes')).to_contain_text('09:00')
        expect(self.find('#changes')).to_contain_text('Unavailable')
        expect(self.find('#changes tbody td:nth-child(2)')).to_have_text(['Vancouver', 'Montreal', 'Toronto'])
        expect(self.find('#weekly button:last-child b')).to_have_text('2')
        self.find('#day-filter').select_option(day(-1))
        expect(self.find('#changes tr')).to_have_count(0)
        self.click('#weekly button:last-child')
        expect(self.find('#changes tbody tr')).to_have_count(3)

    def test_history_rolls_over_at_toronto_midnight_and_clears_on_disconnect(self):
        self.status = snapshot('unbooked')
        self.observations.update(successful_checks=1)
        self.load()
        expect(self.find('#guest-quit')).to_be_hidden()
        self.click('#rail [data-go=history]')
        expect(self.find('#day-filter')).to_have_value(day(0))
        self.status['today'] = day(1)
        self.page.clock.fast_forward(2500)
        expect(self.find('#day-filter')).to_have_value(day(1))
        expect(self.find('#weekly button:last-child')).to_have_attribute('aria-pressed', 'true')
        self.find('#day-filter').select_option(day(-1))
        self.status['today'] = day(2)
        self.page.clock.fast_forward(2500)
        expect(self.find('#day-filter option').first).to_have_attribute('value', day(2))
        expect(self.find('#day-filter')).to_have_value(day(-1))
        self.click('#rail [data-go=settings]')
        self.click('#forget')
        self.click('#confirm')
        expect(self.find('#welcome')).to_be_visible()
        expect(self.find('#day-filter option')).to_have_count(0)
        expect(self.find('#day-filter')).to_have_js_property('onchange', None)
        self.click('#guest-quit')
        self.click('#confirm')
        expect(self.find('#closed')).to_be_visible()
        self.assertEqual([path for path, _ in self.posts], ['/api/forget', '/api/quit'])

    def test_settings_do_not_echo_login_secrets_and_disconnect(self):
        self.status = snapshot('unbooked')
        self.load()
        self.click('#rail [data-go=settings]')
        expect(self.find('#signed-in')).to_have_text(EMAIL)
        self.click('#edit')
        expect(self.find('#email')).to_have_value(EMAIL)
        expect(self.find('#password')).to_have_value('')
        expect(self.find('#schedule-id')).to_have_count(0)
        expect(self.find('#account')).not_to_contain_text(GROUP_PROMPT)
        self.click('#account [data-back]')
        self.click('#forget')
        self.click('#cancel')
        self.assertFalse(self.posts)
        self.click('#forget')
        self.click('#confirm')
        expect(self.find('#welcome')).to_be_visible()
        self.assertNotIn(EMAIL, self.find('body').inner_text())
        self.assertEqual([p for p, _ in self.posts], ['/api/forget'])

    def test_quit_cancellation_leaves_monitoring_intact(self):
        self.status = snapshot('scheduled', True)
        self.status['config'].update(**DATES, auto_book=True, detect_only=False)
        self.monitoring()
        self.load()
        self.click('#rail [data-quit]')
        self.click('#cancel')
        expect(self.find('#monitor')).to_contain_text('暂停监控')
        self.assertFalse(self.posts)
        self.click('#rail [data-quit]')
        self.click('#confirm')
        expect(self.find('#closed')).to_be_visible()
        self.assertEqual([p for p, _ in self.posts], ['/api/quit'])

    def test_offline_does_not_start_a_task_on_reconnect(self):
        self.offline = True
        self.load('#offline')
        self.offline = False
        self.status = snapshot('expired')
        self.status['config'].update(DATES, auto_book=True, detect_only=False,
                                     earliest_date=day(-3), latest_date=day(-1))
        self.page.clock.fast_forward(10000)
        expect(self.find('#home')).to_be_visible()
        expect(self.find('#offline')).to_be_hidden()
        self.assertFalse(self.posts)

    def test_expired_session_does_not_replay_write(self):
        self.existing()
        self.revoked = True
        self.click('#monitor')
        self.click('#confirm')
        expect(self.find('#toast')).to_be_visible()
        self.assertEqual([path for path, _ in self.posts], ['/api/reschedule'])

    def test_calendar_and_interval_fit_narrow_screen(self):
        self.page.set_viewport_size({'width': 390, 'height': 844})
        self.status = snapshot('unbooked')
        self.load()
        self.click('.picker-trigger[aria-label="最早可接受日期"]')
        box = self.find('.picker-menu.calendar:visible').bounding_box()
        self.assertLessEqual(box['width'], 330)
        self.assertGreaterEqual(box['x'], 0)
        self.assertLessEqual(box['x'] + box['width'], 390)
        expect(self.find(f'.picker-menu:visible .calendar-grid [aria-label="{day(-1)}"]')).to_be_disabled()
        self.click(f'.picker-menu:visible .calendar-grid [aria-label="{day(1)}"]')
        self.click('.picker-trigger[aria-label="最晚可接受日期"]')
        self.click(f'.picker-menu:visible .calendar-grid [aria-label="{day(9)}"]')
        expect(self.find('#through')).to_have_value(day(9))
        self.click('.picker-trigger[aria-label="检查间隔"]')
        self.page.get_by_role('option', name='5 分钟', exact=True).click()
        self.click('#monitor')
        expect(self.find('#values')).to_contain_text('5 分钟')
        self.assertEqual(self.posts, [])

    def test_original_appointment_changes_while_reviewing(self):
        self.existing()
        self.click('#monitor')
        expect(self.find('#review')).to_be_visible()
        self.status.update(current_visit=dict(ORIGINAL, time='11:45'), approval_id='new-approval')
        self.page.clock.fast_forward(2000)
        expect(self.find('#visit')).to_contain_text('11:45')
        expect(self.find('#review')).to_be_hidden()
        self.assertFalse(self.posts)
