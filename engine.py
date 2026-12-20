"""Visible-browser worker with durable submission recovery; no hidden AIS endpoints."""
import os
import re
import time
from datetime import date, datetime
from urllib.parse import urlparse
import helper
from core import TZ, delay, eligible, next_aligned_check
from observations import Observations

ACK_TEXT = ('I have read and understood the Privacy Act Statement, Confidentiality Statement '
            '(Non-U.S. Citizens only), Privacy Policy, and Terms of Use')

class Stopped(Exception): pass
class Intervention(Exception): pass


def date_in_text(text, target):
    day, month, year = target.day, target.month, target.year
    full = target.strftime('%B'); short = target.strftime('%b')
    patterns = [rf'\b{year}-{month:02}-{day:02}\b',
                rf'\b0?{day}\s+(?:{full}|{short})[,.]?\s+{year}\b',
                rf'\b(?:{full}|{short})\s+0?{day}[,.]?\s+{year}\b']
    return any(re.search(p, text, re.I) for p in patterns)


def normalize_time(text):
    m = re.search(r'\b(\d{1,2}):(\d{2})(?:\s*([ap])\.?m\.?)?',text,re.I)
    if not m: return None
    h, minute = int(m[1]), int(m[2])
    if m[3]:
        if not 1 <= h <= 12: return None
        h = h % 12 + (12 if m[3].lower() == 'p' else 0)
    if h > 23 or minute > 59: return None
    return f'{h:02}:{minute:02}'


def appointment_evidence(text, target, expected_time):
    """Require a scheduled/interview block, matching city/date/time, not merely a calendar."""
    if re.search(r'not\s+(?:yet\s+)?scheduled|no\s+(?:scheduled\s+)?appointment',text,re.I):
        return False
    anchors = list(re.finditer(r'Consular\s+(?:Section\s+)?(?:Interview|Appointment)|Appointment\s+Confirmation|successfully\s+scheduled',text,re.I))
    for anchor in anchors:
        block = text[max(0,anchor.start()-80):anchor.end()+700]
        if not re.search(r'\bToronto\b',block,re.I) or not date_in_text(block,target): continue
        times = re.findall(r'\b\d{1,2}:\d{2}(?:\s*[ap]\.?m\.?)?',block,re.I)
        if expected_time and any(normalize_time(t) == normalize_time(expected_time) for t in times):
            return True
    return False


class Worker:
    def __init__(self, controller, config):
        self.ctrl, self.c = controller, config
        self.page = None
        self.rate = None
        self.armed = False
        self.dialog_problem = False
        self.notifications = set()
        self.login_timeout = 45
        self.last_login_attempt = 0
        self.login_failures = 0
        self.result_timeout = 30
        self.calendar_timeout = 15000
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

    def manual(self, message, login=False):
        self.status('attention',message,next_check=None)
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
        ordinary = re.fullmatch(r'Are you sure(?: you want to)? (?:schedule|book|confirm)(?: this| the| your)? appointment\??',msg,re.I)
        if self.armed and d.type=='confirm' and ordinary:
            d.accept(); self.log('已自动确认普通预约弹窗。')
        else:
            d.dismiss(); self.dialog_problem=True

    def login(self):
        if '/users/sign_in' not in self.page.url: return
        self.status('reconnecting','正在从本机钥匙串取回凭据并重新登录。',next_check=None)
        self.log('登录已过期，正在自动重新登录。')
        helper.trusted(self.page)
        self.check_rate()
        ok=self.page.get_by_role('button',name='OK',exact=True)
        if ok.is_visible(): ok.click()
        secret=helper.keychain().get_password(helper.SERVICE,self.c['email'])
        if not secret: raise Intervention('钥匙串中没有密码。请在账户设置中重新保存。')
        cooldown=max(0,self.last_login_attempt+(300 if self.login_failures>=3 else 60)-time.time())
        if cooldown:
            self.status('retrying','登录响应暂未完成，稍后自动重试。',next_check=time.time()+cooldown)
            self.wait(cooldown)
        self.phase='填写登录信息'
        self.page.get_by_label(re.compile('^Email')).fill(self.c['email'])
        self.page.get_by_label('Password',exact=True).fill(secret)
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

    def record(self): return helper.read('submission.json')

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
        self.status('scheduled','登录准备完成，等待检查时间；届时重新加载最新日历。',next_check=due)
        self.wait(max(0,due-time.time()))

    def verify(self,record):
        if '/users/sign_in' in self.page.url: return False
        # A form with a confirm/submit button is not an authoritative receipt.
        buttons=self.page.get_by_role('button',name=re.compile(r'^(?:Schedule Appointment|Confirm(?: Appointment)?|Book Appointment)$',re.I))
        if any(b.is_visible() for b in buttons.all()): return False
        return appointment_evidence(self.body(),date.fromisoformat(record['date']),record['time'])

    def mark_success(self,record):
        record.update(status='confirmed',confirmed_at=datetime.now(TZ).isoformat())
        helper.save('submission.json',record)
        self.status('success','官网已确认预约，监控已停止。',receipt=record,next_check=None)
        self.log('预约成功：'+record['date']+' '+record['time']+' · Toronto')
        self.notify('多伦多面签预约成功：'+record['date']+' '+record['time'])

    def recover(self,record):
        self.status('verifying','正在只读核实已有预约，期间不会再次提交。',receipt=record,next_check=None)
        if self.verify(record): self.mark_success(record); return True
        # Only follow the actual visible Instructions link for this schedule.
        links=self.page.get_by_role('link',name=re.compile(r'^Instructions$|^Print Instructions$',re.I))
        for link in links.all():
            href=link.get_attribute('href') or ''
            if f"/schedule/{self.c['schedule_id']}/" in href and link.is_visible():
                link.click(); self.wait(2,interrupt=False)
                if self.verify(record): self.mark_success(record); return True
                break
        self.status('uncertain','暂时无法核实预约结果。自动提交已锁定；可打开官网查看，或点击“重新核实”。',receipt=record,next_check=None)
        self.notify('预约结果暂不明确。助手已停止提交，请查看官网预约记录。')
        return False

    def submit(self,target):
        self.stopped(); self.check_rate()
        self.status('booking','发现目标日期，正在选择时间并提交预约。',next_check=None)
        field=self.page.locator('#appointments_consulate_appointment_time')
        try:
            self.page.wait_for_function("() => [...document.querySelectorAll('#appointments_consulate_appointment_time option')].some(o=>o.value && !o.disabled)",timeout=15000)
        except Exception:
            self.check_rate(); helper.check_blockers(self.page)
            self.log('日期已出现，但暂无可选时间，继续等待。'); return False
        options=field.locator('option').evaluate_all('(opts)=>opts.filter(o=>o.value&&!o.disabled).map(o=>({value:o.value,text:o.textContent}))')
        options.sort(key=lambda o:normalize_time(o['text']) or '99:99')
        chosen=options[0]; field.select_option(chosen['value'])
        helper.trusted(self.page)
        if not normalize_time(chosen['text']): raise Intervention('无法识别面签时间，已暂停。')
        city=self.page.locator('#appointments_consulate_appointment_facility_id option:checked').inner_text().strip()
        actual=self.page.locator('#appointments_consulate_appointment_date').input_value()
        if city!='Toronto' or actual!=target.isoformat() or not eligible([target],self.c):
            raise Intervention('提交前核对失败：日期或城市发生变化。')
        if not self.page.locator('#appointments_consulate_address').filter(has_text='Toronto').is_visible():
            raise Intervention('提交前无法核对多伦多地址。')
        self.stopped(); self.check_rate()
        record=dict(status='submitting',date=target.isoformat(),time=chosen['text'],city='Toronto',at=datetime.now(TZ).isoformat())
        helper.save('submission.json',record)
        self.status('booking','正在提交并核实预约结果，请勿关闭浏览器。',receipt=record)
        self.armed=True
        try:
            self.page.get_by_role('button',name='Schedule Appointment',exact=True).click(timeout=15000)
            confirm_clicked=False
            deadline=time.monotonic()+self.result_timeout
            while time.monotonic()<deadline:
                # A user pause must not interrupt verification of a sent request.
                if self.verify(record): self.mark_success(record); return True
                if self.dialog_problem: break
                text=self.body()
                if re.search(r'appointment (?:time|slot) is no longer available|selected (?:time|appointment) is no longer available',text,re.I):
                    record['status']='rejected'; helper.save('last_submission.json',record)
                    (helper.PRIVATE/'submission.json').unlink()
                    self.log('官网明确提示名额已失效，继续监控。'); return False
                # Only ordinary booking confirmation with matching details; never legal/payment forms.
                confirm=self.page.get_by_role('button',name=re.compile(r'^Confirm(?: Appointment)?$',re.I))
                if not confirm_clicked and confirm.count()==1 and confirm.is_visible():
                    legal=re.search(r'accept.{0,30}(terms|agreement)|agree to|credit card|payment required',text,re.I)
                    matches=appointment_evidence('Appointment Confirmation\n'+text,target,record['time'])
                    if legal or not matches: break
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
        os.environ['PLAYWRIGHT_BROWSERS_PATH']=str(helper.ROOT/'.browsers')
        from playwright.sync_api import sync_playwright
        failures=0
        transient_failures=0
        last_request=None
        due=None
        failure_message='连接暂时中断，等待后自动重试。'
        with sync_playwright() as p:
            browser=p.chromium.launch(headless=False,chromium_sandbox=True,timeout=30000)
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
                elif self.c.get('align_checks'):
                    due=next_aligned_check(self.c)
                if (helper.PRIVATE/'resume.json').exists():
                    (helper.PRIVATE/'resume.json').unlink()
                while True:
                    self.stopped()
                    if datetime.now(TZ).date()>date.fromisoformat(self.c['latest_date']) and not self.record():
                        self.status('expired','目标日期范围已结束，监控已停止。',next_check=None); return
                    try:
                        if due and not self.record():
                            planned=due; due=None
                            if self.c.get('align_checks'):
                                self.prepare_check(planned)
                            else:
                                self.status('scheduled','按原计划等待下一次检查。',next_check=planned)
                                self.wait(max(0,planned-time.time()))
                        self.rate=None; self.dialog_problem=False
                        self.phase='打开预约网站'
                        self.status('connecting','正在检查账户与多伦多预约日历。',next_check=None)
                        last_request=time.time()
                        self.page.goto(f"{helper.ORIGIN}/en-ca/niv/schedule/{self.c['schedule_id']}/appointment",wait_until='domcontentloaded')
                        self.check_rate(); self.login(); self.check_rate(); self.stopped()
                        record=self.record()
                        if record:
                            self.recover(record)
                            # Keep receipt/browser available until stop or explicit read-only recheck.
                            while not self.ctrl.resume_event.is_set(): self.wait(1)
                            self.ctrl.resume_event.clear(); continue
                        self.ensure_calendar()
                        self.status('checking','正在检查多伦多可用日期。')
                        sample=None
                        saved_sample=[True]
                        try:
                            sample=self.observations.begin(self.c)
                        except Exception:
                            self.log('观测记录暂不可写，本次预约检查仍会继续。')
                        def observe(scopes,days):
                            self.check_rate(); helper.check_blockers(self.page)
                            if sample is None: return
                            try:
                                discovered=self.observations.observe(sample,self.c,scopes,days)
                                fresh=[r for r in discovered if r['kind'] in ('new','reappeared')]
                                if fresh:
                                    self.log('本次新发现 '+str(len(fresh))+' 个可约日期；符合目标 '+str(sum(r['target'] for r in fresh))+' 个。')
                            except Exception:
                                saved_sample[0]=False
                                self.log('本次名额记录保存失败，预约检查继续。')
                        try:
                            target=helper.inspect_calendar(self.page,self.c,observer=observe)
                            self.check_rate(); helper.check_blockers(self.page)
                        except Exception:
                            if sample:
                                try: self.observations.finish(sample,'error','calendar_read_failed')
                                except Exception: pass
                            raise
                        else:
                            if sample:
                                try: self.observations.finish(sample,'ok' if saved_sample[0] else 'error','storage_failed' if not saved_sample[0] else None)
                                except Exception: self.log('观测状态保存失败。')
                        self.ctrl.update(last_check=datetime.now(TZ).isoformat())
                        self.check_rate(); self.stopped()
                        if target and self.submit(target):
                            while not self.ctrl.resume_event.is_set(): self.wait(1)
                            self.ctrl.resume_event.clear(); continue
                        self.log('已检查多伦多日历，暂无可预约的目标名额。')
                        failures=0; transient_failures=0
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
                                failure_message if failures else '暂无目标名额，正在等待下一次检查。',
                                next_check=time.time()+seconds)
                    self.wait(seconds)
            finally:
                browser.close()
