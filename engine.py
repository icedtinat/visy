"""Visible-browser worker with durable submission recovery; no hidden AIS endpoints."""
import os
import re
import time
from datetime import date, datetime, timedelta
from system_support import chrome_path, credentials_label
from urllib.parse import urljoin, urlparse
import helper
import booking_status
from core import CITIES, TZ, delay, eligible, next_aligned_check, selected_cities
from observations import Observations

ACK_TEXT = ('I have read and understood the Privacy Act Statement, Confidentiality Statement '
            '(Non-U.S. Citizens only), Privacy Policy, and Terms of Use')
SIGN_IN = '/en-ca/niv/users/sign_in'

class Stopped(Exception): pass
class Intervention(Exception): pass
class NoTimes(Exception):
    """A verified day has no times. Raised only before any submission has begun."""

class Unbooked(Intervention):
    """A completed read-only check, never permission to book."""

CHANGE_RISK = re.compile(
    r'\b(?:cancel(?:l?ing|lation|l?ed)?|payment|credit card|debit card|agree to|'
    r'consent|accept .*?(?:terms|agreement)|additional fee|forfeit|waiver|captcha|'
    r'verification required)\b', re.I)


def same_calendar_form(action, selection=False):
    """Reject a different form destination even when its visible label matches."""
    return action.evaluate("""(button, selection) => {
        const form = button.form;
        const target = new URL(button.getAttribute('formaction') || form?.action || location.href, location.href);
        if (target.origin !== location.origin || target.pathname !== location.pathname ||
            target.search || target.hash || target.username || target.password) return false;
        if (!selection) return true;
        if (!form) return false;
        const fields = ['facility_id', 'date', 'time'].map(s =>
            document.getElementById('appointments_consulate_appointment_' + s));
        return fields.every(field => field && field.form === form);
    }""", selection)


def visit_details(visit):
    return dict(date=visit.date, time=visit.time, city=visit.city)


def matches_receipt(visit, record):
    return (visit.state == 'booked' and visit.date and visit.time and visit.city in CITIES
            and visit_details(visit) == dict(date=record.get('date'), city=record.get('city'),
                                             time=normalize_time(record.get('time') or '')))


INCOMPLETE_RESULT = re.compile(
    r'\b(?:pending|failed|unsuccessful|not (?:yet )?(?:confirmed|scheduled)|'
    r'no longer available|could not (?:schedule|book)|unable to (?:schedule|book))\b', re.I)


def normalize_time(text):
    m = re.search(r'\b(\d{1,2}):(\d{2})(?:\s*([ap])\.?m\.?)?',text,re.I)
    if not m: return None
    h, minute = int(m[1]), int(m[2])
    if m[3]:
        if not 1 <= h <= 12: return None
        h = h % 12 + (12 if m[3].lower() == 'p' else 0)
    if h > 23 or minute > 59: return None
    return f'{h:02}:{minute:02}'


def appointment_evidence(text, target, expected_time, city):
    """Confirm only one complete interview, without borrowing details from another date."""
    if INCOMPLETE_RESULT.search(text):
        return False
    return bool(matches_receipt(booking_status.classify(text),
                                dict(city=city,date=target.isoformat(),time=expected_time)))


class Worker:
    def __init__(self, controller, config):
        self.ctrl, self.c = controller, config
        self.page = None
        self.rate = None
        self.armed = False
        self.dialog_problem = False
        self.notifications = set()
        self.login_timeout = 45
        # None until the user must choose. Keep the original options across retries.
        self.pending_schedules = None
        self.last_login_attempt = 0
        self.login_failures = 0
        self.result_timeout = 30
        self.calendar_timeout = 15000
        self.time_timeout = 15000
        self.phase = "启动浏览器"
        self.observations=Observations(helper.PRIVATE)

    def status(self, state, message, **kw):
        self.ctrl.update(state=state,message=message,**kw)

    def log(self,message): self.ctrl.log(message)

    def stopped(self):
        self.ctrl.pulse()
        if self.ctrl.stop_event.is_set(): raise Stopped()

    def notify(self, text):
        if text not in self.notifications:
            self.notifications.add(text)
            try: helper.notify(text)
            except Exception: pass

    def wait(self, seconds, interrupt=True):
        until=time.monotonic()+seconds
        while time.monotonic()<until:
            if interrupt: self.stopped()
            if self.ctrl.focus_event.is_set():
                self.ctrl.focus_event.clear(); self.page.bring_to_front()
            self.page.wait_for_timeout(min(400,max(1,(until-time.monotonic())*1000)))

    def manual(self, message, login=False, discovery=None):
        if discovery:
            self.ctrl.resume_event.clear()
        self.status('attention',message,next_check=None,discovery=discovery)
        self.log('需要处理：'+message)
        self.notify(message)
        self.page.bring_to_front()
        while True:
            self.stopped()
            # Only observe the existing page, never repeatedly submit login.
            if login and '/users/sign_in' not in self.page.url:
                helper.trusted(self.page)
                self.log('浏览器验证已完成，自动恢复。'); return
            if self.ctrl.resume_event.is_set():
                self.ctrl.resume_event.clear(); return
            self.wait(1)

    def check_rate(self):
        if self.rate == 403: raise Intervention('网站拒绝访问，已停止自动请求。请检查官网账户。')
        if self.rate == 429: raise helper.Backoff('网站限流。')

    def body(self):
        helper.trusted(self.page)
        return self.page.locator('body').inner_text()

    def on_response(self,r):
        if urlparse(r.url).hostname == 'ais.usvisa-info.com' and r.status in (403,429):
            self.rate=r.status

    def on_dialog(self,d):
        msg=' '.join(d.message.split())
        verb = 'reschedule' if 'reschedule' in self.c else '(?:schedule|book|confirm)'
        ordinary = re.fullmatch(rf'Are you sure(?: you want to)? {verb}(?: this| the| your)? appointment\??',msg,re.I)
        if self.ctrl.stop_event.is_set():
            ordinary = False
        if self.armed and d.type=='confirm' and ordinary:
            d.accept(); self.log('已自动确认普通预约弹窗。')
        else:
            d.dismiss(); self.dialog_problem=True

    def login(self):
        if '/users/sign_in' not in self.page.url: return
        self.status('reconnecting',f'正在使用{credentials_label()}中的密码登录官网。',next_check=None)
        self.log('正在登录美签预约官网。')
        helper.trusted(self.page)
        self.check_rate()
        if urlparse(self.page.url).path != SIGN_IN:
            raise Intervention('请在加拿大签证预约官网完成登录。')
        ok=self.page.get_by_role('button',name='OK',exact=True)
        if ok.is_visible(): ok.click()
        cooldown=max(0,self.last_login_attempt+(300 if self.login_failures>=3 else 60)-time.time())
        if cooldown:
            self.status('retrying','登录响应暂未完成，稍后自动重试。',next_check=time.time()+cooldown)
            self.wait(cooldown)
        # The page can navigate during the wait. Only unlock a secret for a pending login.
        self.stopped()
        self.check_rate()
        helper.trusted(self.page)
        if urlparse(self.page.url).path != SIGN_IN: return
        self.phase='填写登录信息'
        self.page.get_by_label(re.compile('^Email')).fill(self.c['email'])
        try:
            secret=helper.keychain().get_password(helper.SERVICE,self.c['email'])
        except Exception:
            raise Intervention(f'无法读取{credentials_label()}。请检查系统权限并允许 Visy 访问后继续。') from None
        if not secret: raise Intervention(f'{credentials_label()}中没有密码。请在账户设置中重新保存。')
        try:
            self.stopped()
            helper.trusted(self.page)
            if urlparse(self.page.url).path != SIGN_IN: return
            self.page.get_by_label('Password',exact=True).fill(secret)
        finally:
            del secret
        self.phase='核对登录声明'
        policy=self.page.locator('#policy_confirmed')
        if policy.count() and not policy.is_checked():
            # Only the already disclosed read/understood acknowledgement can be automated.
            label=self.page.locator('label[for="policy_confirmed"]')
            text=' '.join(label.inner_text().split()).replace('','').strip() if label.count()==1 else ''
            if self.c.get('auto_login_ack') and text == ACK_TEXT:
                # AIS styles its real checkbox off-screen; use the visible label's checkbox edge.
                if policy.is_visible():
                    try: policy.check(timeout=1500)
                    except Exception: pass
                if not policy.is_checked():
                    if label.is_visible():
                        label.click(position={'x':4,'y':4},timeout=5000)
                    else:
                        raise Intervention('登录声明控件暂不可用，请在预约窗口处理。')
                if not policy.is_checked():
                    raise Intervention('未能确认登录声明控件。请在预约窗口完成登录。')
            else:
                self.manual('请在官网阅读登录声明并完成登录。声明内容与授权不一致时不会自动勾选。',login=True)
                return
        self.stopped()
        self.check_rate()
        helper.trusted(self.page)
        if urlparse(self.page.url).path != SIGN_IN: return
        self.phase='提交登录'
        self.last_login_attempt=time.time()
        self.page.get_by_role('button',name='Sign In',exact=True).click(timeout=15000)
        end=time.monotonic()+self.login_timeout
        while time.monotonic()<end:
            self.stopped(); self.check_rate()
            if '/users/sign_in' not in self.page.url:
                helper.trusted(self.page); self.login_failures=0; self.log('自动登录成功。'); return
            self.wait(.5)
        helper.check_blockers(self.page)
        text=self.body()
        if re.search(r'invalid (?:email|password|credentials)|incorrect (?:email|password)|account.{0,30}(?:locked|suspended)|captcha.{0,40}(?:failed|invalid|required)|verify (?:that )?you are human',text,re.I):
            self.manual('官网明确提示登录验证或账户错误，请查看预约窗口；完成登录后自动恢复。',login=True)
            return
        challenge=self.page.locator('iframe[title*="challenge" i], iframe[title*="验证"]')
        if any(challenge.nth(i).is_visible() for i in range(challenge.count())):
            self.manual('官网显示交互式验证，请在预约窗口完成；登录后自动恢复。',login=True)
            return
        self.login_failures+=1
        if self.login_failures>=3:
            self.notify('登录连续未响应，正在每五分钟自动重试；尚未发现明确的验证码或密码错误。')
        self.phase='等待登录响应'
        raise RuntimeError('Login response timed out without explicit verification error')

    def open_application(self):
        """Only an initial read-only login may begin without a bound application."""
        group = self.c.get('schedule_id')
        if (group == '' and self.c.get('detect_only') is True and
                self.c.get('auto_book') is False and 'reschedule' not in self.c):
            path = SIGN_IN
        elif isinstance(group, str) and re.fullmatch('[0-9]+', group):
            path = f'/en-ca/niv/schedule/{group}/appointment'
        else:
            raise Intervention('请先连接官网账号，确认要使用的申请。')
        self.stopped()
        if self.pending_schedules is None:
            self.page.goto(helper.ORIGIN + path, wait_until='domcontentloaded')
            self.check_rate()
            self.stopped()
            if not group:
                helper.check_blockers(self.page)
            self.login()
        self.check_rate()
        self.stopped()
        if not group:
            self.discover_schedule()

    def stable_choices(self):
        """Allow delayed cards to render. A disappearing option never elects a different one."""
        seen = set()
        previous = None
        repeats = 0
        for _ in range(12):
            self.stopped()
            self.check_rate()
            helper.check_blockers(self.page)
            if self.dialog_problem or self.page.locator(
                    'input[type="password"]:visible, iframe[title*="challenge" i]:visible, '
                    'iframe[title*="验证"]:visible').count():
                raise Intervention('请在官网确认登录状态后再继续。')
            current, choices = booking_status.discover(self.page)
            seen.update(choices)
            sample = (self.page.url, current, choices)
            repeats = repeats + 1 if sample == previous else 1
            previous = sample
            if choices and repeats >= 4:
                return current, frozenset(seen)
            self.wait(.25)
        # Even a single choice must be stable before automatic binding.
        if not self.pending_schedules:
            self.pending_schedules = frozenset(seen)
        return None, frozenset()

    def discover_schedule(self):
        self.phase = '识别官网申请'
        while True:
            current, choices = self.stable_choices()
            if self.pending_schedules is None and len(choices) == 1:
                group, = choices
            elif (self.pending_schedules is not None and current and
                  (not self.pending_schedules or current in self.pending_schedules)):
                # The chosen detail page can still have navigation links to siblings.
                group = current
            else:
                if not self.pending_schedules:
                    self.pending_schedules = choices
                multiple = len(self.pending_schedules) > 1
                message = '账号下有多份申请。' if multiple else '还没找到可以核对的申请。'
                self.manual(message + '请在官网窗口打开要使用的申请，再回 Visy 点「继续」。',
                            discovery='multiple' if multiple else 'missing')
                continue
            # Never follow arbitrary action links or skip a conflicting account summary.
            calendar = not booking_status.on_calendar(self.page, group) and booking_status.links_only(self.page)
            helper.check_blockers(self.page)
            if booking_status.discover(self.page) == (current, choices):
                break
        self.check_rate()
        self.stopped()
        try:
            bound = self.ctrl.bind_schedule(group)
        except ValueError:
            raise Intervention('无法关联这份申请。请核对官网账号和原来的预约记录。') from None
        self.stopped()
        if (bound.get('schedule_id') != group or bound.get('detect_only') is not True
                or bound.get('auto_book') is not False or 'reschedule' in bound):
            raise Intervention('申请信息已变化，请重新连接账号。')
        self.c = bound
        self.pending_schedules = None
        if calendar and not self.record():
            self.page.goto(f'{helper.ORIGIN}/en-ca/niv/schedule/{group}/appointment',
                           wait_until='domcontentloaded')
            self.check_rate()
            self.stopped()
            helper.check_blockers(self.page)

    def check_booking(self):
        """Enter exactly one path. Missing evidence never changes the task type."""
        self.stopped()
        self.check_rate()
        helper.check_blockers(self.page)
        group = self.c['schedule_id']
        visit = booking_status.detect(self.page, group)
        if 'reschedule' in self.c:
            self.require_original(visit)
            self.ensure_calendar()
            self.reschedule_action()
            return
        if visit.state == 'booked':
            self.hold_existing(visit)
            return
        if self.c.get('detect_only'):
            if visit.state == 'unbooked':
                raise Unbooked('这份申请还没有面签预约。请设置面签日期范围。')
            raise Intervention('无法确认这份申请是否已有预约。请到官网核对，当前没有提交预约。')
        # Do not skip a conflicting group summary after signing in.
        location = urlparse(self.page.url).path
        if visit.state == 'unknown' and not booking_status.on_calendar(self.page, group):
            if '/schedule/' in location or '/groups' in location or self.page.locator('a[href*="/schedule/"]:visible').count():
                raise Intervention('无法确认这份申请是否已有预约。请到官网核对，当前没有提交预约。')
        self.ensure_calendar()
        visit = booking_status.detect(self.page, group)
        if visit.state == 'booked':
            self.hold_existing(visit)
        elif visit.state != 'unbooked' or not booking_status.on_calendar(self.page, group):
            raise Intervention('无法确认这份申请是否已有预约。已暂停，请在预约窗口核对。')

    def require_original(self, visit):
        """Approval binds one prior appointment, independent of first-booking consent."""
        if (self.c.get('detect_only') or
                visit.state != 'booked' or not visit.date or not visit.time or
                visit.city not in CITIES or visit_details(visit) != self.c.get('reschedule')):
            raise Intervention('原预约已变更或无法核实，请重新核对并授权改签。没有提交新预约。')

    def search_bounds(self):
        if 'reschedule' not in self.c:
            return self.c
        prior = date.fromisoformat(self.c['reschedule']['date'])
        latest = min(date.fromisoformat(self.c['latest_date']), prior - timedelta(days=1))
        if latest < max(datetime.now(TZ).date(), date.fromisoformat(self.c['earliest_date'])):
            raise Intervention('所选区间内已没有比原预约更早的日期。请调整改签日期。')
        return dict(self.c, latest_date=latest.isoformat())

    def reschedule_action(self, city=None):
        """Require a fresh matching visit and a single explicit, same-group change form."""
        group = self.c['schedule_id']
        self.stopped()
        self.check_rate()
        helper.check_blockers(self.page)
        self.require_original(booking_status.detect(self.page, group))
        action = self.page.get_by_role('button', name='Reschedule Appointment', exact=True)
        if (not booking_status.on_calendar(self.page, group) or self.dialog_problem or
                CHANGE_RISK.search(self.body()) or action.count() != 1 or not action.is_visible()):
            raise Intervention('无法确认这是仅供改签的页面。请在官网核对原预约和改签要求。')
        # Before the first switch, the form must agree with the original appointment.
        # After a switch verify its destination separately from the original summary.
        destination = city or self.c['reschedule']['city']
        if (helper.current_city(self.page) != destination or
                not same_calendar_form(action, selection=True)):
            raise Intervention('无法核对改签表单对应的申请或领馆。请在官网查看。')
        return action

    def can_search_earlier(self, visit):
        if visit.state != 'booked' or not visit.date or visit.city not in CITIES:
            return False
        return (booking_status.on_calendar(self.page, self.c['schedule_id']) and
                self.page.locator('#appointments_consulate_appointment_facility_id').is_visible() and
                self.page.locator('#appointments_consulate_appointment_date').is_visible())

    def find_earlier(self, visit):
        """Read only. Never select a date or invoke an appointment or cancellation action."""
        group = self.c['schedule_id']
        helper.check_blockers(self.page)
        if not self.can_search_earlier(visit) or booking_status.detect(self.page, group) != visit:
            raise Intervention('预约信息发生变化，请重新核对官网。')
        limit = min(date.fromisoformat(self.c['latest_date']),
                    date.fromisoformat(visit.date) - timedelta(days=1))
        if limit < max(datetime.now(TZ).date(), date.fromisoformat(self.c['earliest_date'])):
            return '所选范围内没有比当前预约更早的日期。'
        bounds = dict(self.c, city=visit.city, cities=[visit.city], latest_date=limit.isoformat(), observation_latest_date=limit.isoformat())
        target = helper.inspect_calendar(self.page, bounds, read_only=True)
        self.stopped()
        self.check_rate()
        if booking_status.detect(self.page, group) != visit:
            raise Intervention('预约信息发生变化，请重新核对官网。')
        if target and eligible([target],bounds):
            return f'发现更早的可选日期 {target.isoformat()}。具体时间和名额请到官网核对，原预约未更改。'
        return '暂时没有符合条件的更早日期，原预约保持不变。'

    def hold_existing(self, visit):
        # Approval starts a new worker. This one never selects a date or submits.
        details = ' · '.join(v for v in (visit.city, visit.date, visit.time) if v)
        allowed = bool(visit.state == 'booked' and visit.city in CITIES and visit.time and
                       visit.date and date.fromisoformat(visit.date) > datetime.now(TZ).date())
        message = (details + '。' if details else '') + (
            '已有面签预约。请设置希望提前到的日期范围和检查间隔，再授权自动改签。' if allowed else
            '已保留原预约。请在官网核对面签地点、日期和时间。')
        self.status('existing', message, next_check=None, current_visit=visit_details(visit),
                    can_reschedule=allowed)
        self.notify('发现已有预约，已停止首次预约。')
        while True:
            try:
                self.wait(1)
            except Stopped:
                raise
            except Exception:
                # Closing the read-only window must never restart the booking loop.
                raise Stopped() from None

    def ensure_calendar(self):
        """Return to the same schedule after login and allow its form to render."""
        helper.trusted(self.page)
        expected=f'/en-ca/niv/schedule/{self.c["schedule_id"]}/appointment'
        if urlparse(self.page.url).path != expected:
            self.page.goto(helper.ORIGIN+expected,wait_until='domcontentloaded')
        self.check_rate(); helper.check_blockers(self.page)
        form=self.page.locator('#appointments_consulate_appointment_facility_id')
        try:
            form.wait_for(state='visible',timeout=self.calendar_timeout)
        except Exception:
            self.check_rate(); helper.check_blockers(self.page)
            # A missing control alone is not evidence of an existing booking.
            self.phase='等待预约日历加载'
            raise RuntimeError('Appointment calendar not ready') from None
        self.check_rate(); helper.check_blockers(self.page)

    def record(self):
        # A disconnected account's receipt stays private until bind_schedule verifies ownership.
        return helper.read('submission.json') if self.c.get('schedule_id') else None

    def retry_transient(self, error, attempt):
        """Retry a failed read promptly; never use this path for rate limits."""
        self.check_rate()
        if self.page.is_closed():
            raise RuntimeError('Browser window closed') from None
        seconds=(5,15,30,60)[min(max(attempt,1)-1,3)]
        message=f'页面加载或连接暂时失败，{seconds} 秒后自动重试。'
        self.log('操作暂未完成：'+self.phase+'（'+type(error).__name__+'）。'+message)
        self.status('retrying',message,next_check=time.time()+seconds)
        self.wait(seconds)

    def prepare_check(self, due):
        """Prepare the session early; always load fresh calendar data at due time."""
        self.status('scheduled','按固定时间检查，提前约两分钟准备登录。',next_check=due)
        self.wait(max(0,due-time.time()-120))
        self.stopped()
        self.rate=None
        self.phase='提前准备登录'
        self.page.goto(f"{helper.ORIGIN}/en-ca/niv/schedule/{self.c['schedule_id']}/appointment",wait_until='domcontentloaded')
        self.check_rate(); self.login(); self.check_rate(); helper.check_blockers(self.page)
        visit = booking_status.detect(self.page, self.c['schedule_id'])
        if 'reschedule' in self.c:
            self.require_original(visit)
        elif visit.state == 'booked':
            self.hold_existing(visit)
        elif visit.state == 'unknown' and '/groups' in urlparse(self.page.url).path:
            raise Intervention('这份申请的预约状态不明确，请在预约窗口核对。')
        self.status('scheduled','登录准备完成，等待检查时间；届时重新加载最新日历。',next_check=due)
        self.wait(max(0,due-time.time()))

    def verify(self,record):
        # Both operations may show the requested slot on an unsubmitted form, a failed
        # result, or another application's card. Only accept the bound application's visit.
        url = urlparse(self.page.url)
        if (url.scheme != 'https' or url.netloc != 'ais.usvisa-info.com' or
                not (booking_status.SCHEDULE.match(url.path) or
                     url.path.rstrip('/') in ('/en-ca/niv', '/en-ca/niv/groups'))):
            return False
        text = self.body()
        controls = re.compile(r'^(?:schedule appointment|book appointment|confirm|reschedule)', re.I)
        if (self.page.locator('#appointments_consulate_appointment_date').is_visible()
                or self.page.get_by_role('button',name=controls).count()
                or INCOMPLETE_RESULT.search(text) or re.search(r'\bconfirm your\b', text, re.I)):
            return False
        visit = booking_status.detect(self.page, self.c['schedule_id'])
        return urlparse(self.page.url) == url and bool(matches_receipt(visit, record))

    def mark_success(self,record):
        record.update(status='confirmed',confirmed_at=datetime.now(TZ).isoformat())
        helper.save('submission.json',record)
        action = '改签' if record.get('operation') == 'reschedule' else '预约'
        self.status('success',f'官网已确认{action}，监控已停止。',receipt=record,next_check=None,can_reschedule=False)
        self.log(action+'成功：'+record['date']+' '+record['time']+' · '+record['city'])
        self.notify(record['city']+' 面签'+action+'成功：'+record['date']+' '+record['time'])

    def recover(self,record):
        self.status('verifying','正在只读核实已有预约，期间不会再次提交。',receipt=record,next_check=None)
        if self.verify(record): self.mark_success(record); return True
        # Only follow the actual visible Instructions link for this schedule.
        links=self.page.get_by_role('link',name=re.compile(r'^Instructions$|^Print Instructions$',re.I))
        for link in links.all():
            href=urlparse(urljoin(self.page.url,link.get_attribute('href') or ''))
            if (href.scheme=='https' and href.netloc=='ais.usvisa-info.com' and
                    href.path.startswith(f"/en-ca/niv/schedule/{self.c['schedule_id']}/") and link.is_visible()):
                link.click(); self.wait(2,interrupt=False)
                if self.verify(record): self.mark_success(record); return True
                break
        self.status('uncertain','暂时无法核实预约结果。自动提交已锁定；可打开官网查看，或点击“重新核实”。',receipt=record,next_check=None)
        self.notify('预约结果暂不明确。助手已停止提交，请查看官网预约记录。')
        return False

    def check_destination(self, city):
        self.stopped()
        self.check_rate()
        helper.check_blockers(self.page)
        if city not in selected_cities(self.c) or self.dialog_problem:
            raise Intervention('请在官网窗口核对申请和领馆。')
        if 'reschedule' in self.c:
            return self.reschedule_action(city)
        helper.require_first_booking(self.page, self.c)
        action = self.page.get_by_role('button', name='Schedule Appointment', exact=True)
        if not same_calendar_form(action, selection=True):
            raise Intervention('无法核对预约表单对应的申请。请在官网查看。')
        return action

    def inspect_city(self, city, *, read_only, expected=None):
        """Keep each city's observation timeline independent. Do not count the final recheck."""
        scoped = dict(self.search_bounds(), city=city)
        self.status('checking', f'正在检查 {city} 的面签日期。')
        sample = None
        failure = None

        def observe(scopes, days):
            nonlocal sample, failure
            self.check_destination(city)
            if failure:
                return
            try:
                if sample is None:
                    sample = self.observations.begin(scoped)
                discovered = self.observations.observe(sample, scoped, scopes, days)
                fresh = [r for r in discovered if r['kind'] in ('new', 'reappeared')]
                if fresh:
                    self.log(f"{city} 新发现 {len(fresh)} 个可约日期，其中 {sum(r['target'] for r in fresh)} 个符合要求。")
            except Exception:
                failure = 'storage_failed'
                self.log('观测记录暂不可写，本次预约检查仍会继续。')

        try:
            target = helper.inspect_calendar(
                self.page, scoped, observer=observe if expected is None else None,
                allow_switch=True, read_only=read_only, expected=expected,
                checkpoint=lambda: self.check_destination(city))
            self.check_destination(city)
            return target
        except Exception:
            failure = 'calendar_read_failed'
            self.check_rate()
            raise
        finally:
            if sample:
                try:
                    self.observations.finish(sample, 'error' if failure else 'ok', failure)
                except Exception:
                    self.log('观测状态保存失败。')

    def check_cities(self):
        """Read every selected calendar before committing to one date and location."""
        self.stopped()
        self.check_rate()
        if self.c.get('detect_only') or self.record():
            raise Intervention('当前只能核对已有预约。')
        cities = selected_cities(self.c)
        authorized = 'reschedule' in self.c or self.c.get('auto_book') is True
        candidates = []
        skipped = []
        for city in cities:
            self.stopped()
            self.check_rate()
            try:
                target = self.inspect_city(city, read_only=len(cities) > 1 or not authorized)
            except helper.Unavailable:
                skipped.append(city)
                continue
            if target:
                candidates.append((target, city))
        if skipped:
            message = '官网暂未开放这些面签地点：' + '、'.join(skipped) + '。'
            if len(skipped) == len(cities):
                raise Intervention(message + '请检查官网或重新选择。')
            self.log(message + '已跳过，继续检查其他所选地点。')
            self.notify(message)
        self.ctrl.update(last_check=datetime.now(TZ).isoformat())
        self.stopped()
        self.check_rate()
        if not candidates:
            self.log('已检查所选领馆，暂无符合条件的面签日期。')
            return False

        # Stable tie break: prefer the first city in the user's list on equal dates.
        for target, city in sorted(candidates, key=lambda pair: pair[0]):
            if len(cities) > 1 and authorized:
                # A new form prevents carrying dates or times across locations.
                self.stopped()
                self.check_rate()
                if self.record():
                    raise Intervention('已有提交记录，已停止重复提交。')
                self.open_application()
                self.check_booking()
                try:
                    confirmed = self.inspect_city(city, read_only=False, expected=target)
                except helper.Unavailable as exc:
                    raise Intervention(str(exc) + '请重新核对官网。') from None
                if confirmed != target:
                    self.log(f'{city} 可选日期已变化，等待下次检查。')
                    return False
            try:
                # A rejection, failed verification or ambiguous result ends this poll.
                return self.handle_target(target, city)
            except NoTimes:
                self.log(f'{city} 的 {target.isoformat()} 暂无可选时段。')
        return False

    def handle_target(self, target, city):
        if self.c.get('detect_only'):
            raise Intervention('本次只核对原预约，未授权提交。')
        if 'reschedule' in self.c or self.c.get('auto_book') is True:
            return self.submit(target, city)
        message = f'发现符合条件的日期 {city} {target.isoformat()}，仅提醒，未提交预约。'
        self.log(message)
        self.notify(message)
        return False

    def check_selection(self, city, target):
        action = self.check_destination(city)
        if (self.record() or not helper.location_matches(self.page, city) or
                not self.page.locator(helper.FACILITY).is_enabled() or
                self.page.locator(helper.DATE_FIELD).input_value() != target.isoformat() or
                not eligible([target], self.search_bounds())):
            raise Intervention('所选领馆或日期已变更，未提交。')
        return action

    def available_times(self, city, target, field):
        from playwright.sync_api import TimeoutError as BrowserTimeout
        try:
            self.page.wait_for_function("""selector => [...document.querySelectorAll(selector + ' option')]
                .some(o => o.value && !o.matches(':disabled'))""", arg=helper.TIME_FIELD, timeout=self.time_timeout)
        except BrowserTimeout:
            # Only move to the next city for a verified empty, fully rendered selector.
            # A missing form, interrupted page load or network error must not fall through.
            self.check_selection(city, target)
            if (field.is_visible() and field.is_enabled() and field.evaluate(r"""field =>
                    !field.closest('[aria-busy=true]') && [...field.options].every(o =>
                        o.matches(':disabled') || (!o.value && /^(?:|choose|select(?: a time)?|no (?:times|appointments|slots) available)$/i.test(o.textContent.trim())))""")):
                raise NoTimes() from None
            raise
        return field.locator('option').evaluate_all("""opts => opts
            .filter(o => o.value && !o.matches(':disabled') && !o.closest('[hidden]'))
            .map(o => ({value:o.value, text:o.textContent}))""")

    def submit(self, target, city=None):
        self.stopped(); self.check_rate()
        city = city or self.c['city']
        if city not in selected_cities(self.c):
            raise Intervention('该领馆不在所选范围内，未提交预约。')
        changing = 'reschedule' in self.c
        if self.c.get('detect_only') or self.record():
            raise Intervention('尚未授权或已有提交记录。已停止重复提交。')
        if changing:
            self.reschedule_action(city)
            if not eligible([target], self.search_bounds()):
                raise Intervention('所选日期不在授权的改签范围内。')
        self.status('booking','发现更早日期，正在核对改签时间。' if changing else
                    '发现目标日期，正在选择时间并提交预约。',next_check=None)
        field = self.page.locator(helper.TIME_FIELD)
        options = self.available_times(city, target, field)
        if not options:
            return False
        options.sort(key=lambda o:normalize_time(o['text']) or '99:99')
        chosen=options[0]
        if not normalize_time(chosen['text']): raise Intervention('无法识别面签时间，已暂停。')
        self.stopped()
        self.check_rate()
        field.select_option(chosen['value'])
        action = self.check_selection(city, target)
        if (not action.is_enabled() or not field.is_enabled() or field.input_value() != chosen['value'] or
                not field.locator('option:checked').is_enabled() or
                field.locator('option:checked').inner_text().strip() != chosen['text'].strip()):
            raise Intervention('面签时间已变更或不可用，未提交。')
        record = dict(status='submitting', date=target.isoformat(), time=chosen['text'],
                      city=city, at=datetime.now(TZ).isoformat())
        if changing:
            record.update(operation='reschedule', original=self.c['reschedule'], time=normalize_time(chosen['text']))
        self.stopped(); self.check_rate()
        helper.save('submission.json',record)
        self.status('booking','正在提交并核实改签结果，请勿关闭浏览器。' if changing else
                    '正在提交并核实预约结果，请勿关闭浏览器。',receipt=record)
        self.armed=True
        try:
            action.click(timeout=15000)
            confirm_clicked=False
            deadline=time.monotonic()+self.result_timeout
            while time.monotonic()<deadline:
                # A user pause must not interrupt verification of a sent request.
                if self.dialog_problem: break
                if self.verify(record): self.mark_success(record); return True
                text=self.body()
                if re.search(r'appointment (?:time|slot) is no longer available|selected (?:time|appointment) is no longer available',text,re.I):
                    if not booking_status.on_calendar(self.page, self.c['schedule_id']):
                        break
                    if changing:
                        self.require_original(booking_status.detect(self.page, self.c['schedule_id']))
                    record['status']='rejected'; helper.save('last_submission.json',record)
                    (helper.PRIVATE/'submission.json').unlink()
                    self.ctrl.update(receipt=None)
                    self.log('官网明确提示名额已失效，继续监控。'); return False
                # Only ordinary booking confirmation with matching details; never legal/payment forms.
                confirm_text = r'^Confirm Reschedul(?:e|ing)$' if changing else r'^Confirm(?: Appointment)?$'
                confirm=self.page.get_by_role('button',name=re.compile(confirm_text,re.I))
                if not confirm_clicked and confirm.count()==1 and confirm.is_visible():
                    if (not booking_status.on_calendar(self.page, self.c['schedule_id']) or
                            CHANGE_RISK.search(text) or not same_calendar_form(confirm) or
                            not appointment_evidence('Appointment Confirmation\n'+text,target,record['time'],city)):
                        break
                    self.stopped(); self.check_rate()
                    confirm_clicked=True
                    record['status']='confirming'; helper.save('submission.json',record)
                    confirm.click(timeout=15000)
                self.wait(.5,interrupt=False)
        except Exception:
            pass # A send may have committed; recovery is strictly read-only.
        finally:
            self.armed=False
        self.recover(record)
        return True

    def run(self):
        bundle=helper.ROOT/'.browsers'
        launch={}
        if bundle.is_dir():
            os.environ['PLAYWRIGHT_BROWSERS_PATH']=str(bundle)
        elif chrome := chrome_path():
            launch['executable_path']=str(chrome)
        from playwright.sync_api import sync_playwright
        failures=0
        transient_failures=0
        last_request=None
        due=None
        failure_message='连接暂时中断，等待后自动重试。'
        with sync_playwright() as p:
            browser=p.chromium.launch(headless=False,chromium_sandbox=True,timeout=30000,**launch)
            self.status('connecting','预约窗口已启动，正在建立独立会话。')
            context=browser.new_context(locale='en-CA',timezone_id='America/Toronto')
            context.set_default_timeout(20000)
            self.page=context.new_page(); self.page.set_default_timeout(20000)
            self.page.on('response',self.on_response); self.page.on('dialog',self.on_dialog)
            try:
                checkpoint=helper.read('resume.json',{})
                resume_at=checkpoint.get('next_check',0)
                if checkpoint.get('active') and isinstance(resume_at,(int,float)) and 0<resume_at-time.time()<=86400:
                    due=resume_at
                # A new task checks the signed-in group immediately. Only subsequent
                # checks and restored tasks wait for their scheduled time.
                if (helper.PRIVATE/'resume.json').exists():
                    (helper.PRIVATE/'resume.json').unlink()
                while True:
                    self.stopped()
                    if (not self.c.get('detect_only') and not self.record() and
                            datetime.now(TZ).date()>date.fromisoformat(self.c['latest_date'])):
                        self.status('expired','目标日期范围已结束，监控已停止。',next_check=None); return
                    try:
                        if due and not self.record():
                            planned=due; due=None
                            if self.c.get('align_checks') and self.c.get('schedule_id'):
                                self.prepare_check(planned)
                            else:
                                self.status('scheduled','按原计划等待下一次检查。',next_check=planned)
                                self.wait(max(0,planned-time.time()))
                        self.rate=None; self.dialog_problem=False
                        self.phase='打开预约网站'
                        self.status('connecting','正在检查账号和面签日历。',next_check=None)
                        last_request=time.time()
                        self.open_application()
                        record=self.record()
                        if record:
                            if record.get('status') == 'confirmed':
                                visit = booking_status.detect(self.page,self.c['schedule_id'])
                                if matches_receipt(visit,record):
                                    self.hold_existing(visit)
                            self.recover(record)
                            # Keep receipt/browser available until stop or explicit read-only recheck.
                            while not self.ctrl.resume_event.is_set(): self.wait(1)
                            self.ctrl.resume_event.clear(); continue
                        self.status('connecting','正在核对这份申请是否已有面签预约。',next_check=None)
                        self.check_booking()
                        if self.check_cities():
                            while not self.ctrl.resume_event.is_set(): self.wait(1)
                            self.ctrl.resume_event.clear(); continue
                        failures=0; transient_failures=0
                    except Unbooked as e:
                        self.status('unbooked',str(e),next_check=None)
                        return
                    except (Intervention,helper.Pause) as e:
                        self.manual(str(e)); continue
                    except helper.Backoff:
                        failures+=1
                        transient_failures=0
                        failure_message='网站限流或繁忙，等待后自动重试。'
                        self.log('网站限流或繁忙，已延长间隔。')
                    except Stopped: raise
                    except Exception as error:
                        if self.record():
                            self.status('uncertain','提交后的结果不明，已锁定重复提交。请查看官网。',receipt=self.record(),next_check=None)
                            self.notify('请查看官网预约结果。')
                            while not self.ctrl.resume_event.is_set(): self.wait(1)
                            self.ctrl.resume_event.clear(); continue
                        # Navigation can time out after an HTTP rejection was already received.
                        # That signal takes precedence over the generic exception type.
                        if self.rate == 403:
                            self.manual('网站拒绝访问，已停止自动请求。请检查官网账户。'); continue
                        if self.rate == 429:
                            failures+=1; transient_failures=0
                            failure_message='网站明确限流，等待后自动重试。'
                            self.log('网站返回 429，已延长间隔。')
                        else:
                            transient_failures+=1
                            self.retry_transient(error,transient_failures)
                            continue
                    if failures>=3:
                        self.manual('连续三次访问异常，已暂停。请检查官网与网络后再恢复。')
                        failures=0; continue
                    if not failures and self.c.get('align_checks'):
                        due=next_aligned_check(self.c,last_request=last_request)
                        continue
                    seconds=delay(self.c,failures=failures)
                    self.status('backoff' if failures else 'monitoring',
                                failure_message if failures else '已检查日历，正在等待下一次检查。',
                                next_check=time.time()+seconds)
                    self.wait(seconds)
            finally:
                browser.close()
