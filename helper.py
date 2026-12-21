#!/usr/bin/env python3
"""Local-only AIS helper. Passwords stay in macOS Keychain, sessions in memory."""
import argparse
import fcntl
import booking_status
import json
import os
import re
import sys
import time
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urlparse
from core import TZ, delay, eligible, validate

ROOT = Path(__file__).resolve().parent
PRIVATE = ROOT / '.private'
SERVICE = 'local.toronto-visa-helper'
ORIGIN = 'https://ais.usvisa-info.com'

class Pause(Exception):
    pass

class Backoff(Exception):
    pass

def save(name, data):
    PRIVATE.mkdir(mode=0o700, exist_ok=True)
    os.chmod(PRIVATE, 0o700)
    temp = PRIVATE / (name + '.tmp')
    with temp.open('w') as f:
        os.chmod(temp, 0o600)
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    temp.replace(PRIVATE / name)

def read(name, default=None):
    p = PRIVATE / name
    return json.loads(p.read_text()) if p.exists() else default

def event(kind, **details):
    # Never log URLs, credentials, page bodies, exceptions or browser storage.
    entry = dict(at=datetime.now(TZ).isoformat(), event=kind, **details)
    print(json.dumps(entry, ensure_ascii=False), flush=True)
    with (PRIVATE / 'events.jsonl').open('a') as f:
        os.chmod(f.name, 0o600)
        f.write(json.dumps(entry, ensure_ascii=False) + '\n')

def notify(message):
    print('\a\n' + message, flush=True)
    # Pass notification text as an argument, never interpolate executable AppleScript.
    import subprocess
    subprocess.run(['/usr/bin/osascript', '-e',
        'on run argv\ndisplay notification (item 1 of argv) with title "Visy · 多伦多美签助手" sound name "Glass"\nend run',message],
        capture_output=True, timeout=10, check=False)

def keychain():
    if sys.platform != 'darwin':
        raise Pause('此版本仅支持 macOS 钥匙串，不会回退到明文保存密码。')
    from keyring.backends.macOS import Keyring
    return Keyring()

def setup():
    # Use the same validation, Keychain and account/receipt checks as the desktop UI.
    os.execv(sys.executable, [sys.executable, str(ROOT / 'app.py'), '--open'])

def trusted(page):
    address=urlparse(page.url)
    if address.scheme != 'https' or address.netloc != 'ais.usvisa-info.com':
        raise Pause('页面离开官方预约域名，已停止。')

def check_blockers(page):
    trusted(page)
    text = page.locator('body').inner_text()
    if re.search(r'account.{0,40}(locked|suspended)|access denied|verify you are human|unusual traffic', text, re.I):
        raise Pause('网站出现账户锁定或人机验证提示，请在浏览器处理。')
    if re.search(r'system is busy|too many requests|temporarily unavailable', text, re.I):
        raise Backoff('网站繁忙，延长检查间隔。')

def login(page, c):
    if '/users/sign_in' not in page.url:
        return
    trusted(page)
    # Modal is a non-binding session-expired notice.
    ok = page.get_by_role('button', name='OK', exact=True)
    if ok.is_visible():
        ok.click()
    secret = keychain().get_password(SERVICE, c['email'])
    if not secret:
        raise Pause('钥匙串未找到密码，请运行配置。')
    page.get_by_label(re.compile('^Email')).fill(c['email'])
    page.get_by_label('Password', exact=True).fill(secret)
    del secret
    policy = page.locator('#policy_confirmed')
    if policy.count() and not policy.is_checked():
        raise Pause('已填写登录信息。请在浏览器阅读并确认登录条款、完成登录，然后回终端继续。')
    page.get_by_role('button', name='Sign In', exact=True).click()
    try:
        page.wait_for_url(lambda u: '/users/sign_in' not in u, timeout=20000)
    except Exception:
        raise Pause('登录未完成。请手动处理验证码或检查账号后继续；不会反复尝试密码。') from None

def available_dates(page):
    # Only read rendered enabled calendar cells, never private API endpoints.
    cells = page.locator('#ui-datepicker-div td[data-year][data-month]:not(.ui-datepicker-unselectable)')
    result = {}
    for cell in cells.all():
        link = cell.locator('a')
        if link.count() != 1 or not link.is_visible():
            continue
        try:
            d = date(int(cell.get_attribute('data-year')),
                     int(cell.get_attribute('data-month')) + 1, int(link.inner_text()))
            result[d] = link
        except (TypeError, ValueError):
            raise Pause('日历结构变化，请检查浏览器。') from None
    return result

def inspect_calendar(page, c, observer=None, address_timeout=20000, *, read_only=False):
    facility = page.locator('#appointments_consulate_appointment_facility_id')
    facility.wait_for(state='visible')
    current = facility.locator('option:checked').inner_text().strip()
    if current != 'Toronto':
        if read_only or 'reschedule' in c:
            raise Pause('当前领馆与已有预约不一致，已停止查询。')
        # Wait for the visible address to update; a changed select alone is not evidence.
        facility.select_option(label='Toronto')
    try:
        page.locator('#appointments_consulate_address').filter(has_text='Toronto').wait_for(timeout=address_timeout)
    except Exception:
        check_blockers(page)
        raise RuntimeError('多伦多地址尚未加载或会话已过期；重新加载并核对后再读取日历。') from None
    check_blockers(page)
    page.locator('#appointments_consulate_appointment_date').click()
    page.locator('#ui-datepicker-div').wait_for(state='visible')
    # Observation horizon is independent of the booking deadline.
    for _ in range(26):
        dates = available_dates(page)
        if observer:
            years_seen=page.locator('#ui-datepicker-div .ui-datepicker-year').all_text_contents()
            months_seen=page.locator('#ui-datepicker-div .ui-datepicker-month').all_text_contents()
            month_names=['January','February','March','April','May','June','July','August','September','October','November','December']
            if not years_seen or len(years_seen)!=len(months_seen) or any(m not in month_names for m in months_seen):
                raise Pause('无法识别日历月份，不能记录本次观测。')
            scopes=[f'{int(y):04}-{month_names.index(m)+1:02}' for y,m in zip(years_seen,months_seen)]
            observer(scopes,list(dates))
        candidates = eligible(dates, c)
        event('calendar_checked', dates=[d.isoformat() for d in sorted(dates)])
        if candidates:
            target = candidates[0]
            if not read_only:
                dates[target].click()
            return target
        years = page.locator('#ui-datepicker-div .ui-datepicker-year').all_text_contents()
        months = page.locator('#ui-datepicker-div .ui-datepicker-month').all_text_contents()
        if not years or not months:
            raise Pause('无法识别日历月份，已暂停。')
        last_year = int(years[-1])
        month_names = ['January','February','March','April','May','June','July','August','September','October','November','December']
        if months[-1] not in month_names:
            raise Pause('不支持的日历语言，请使用英文预约网站。')
        last_month = month_names.index(months[-1]) + 1
        end = date.fromisoformat(c.get('observation_latest_date',c['latest_date']))
        if (last_year, last_month) >= (end.year, end.month):
            return None
        nxt = page.locator('#ui-datepicker-div .ui-datepicker-next:not(.ui-state-disabled)')
        if not nxt.count():
            return None
        nxt.click()
    raise Pause('日历月份与目标范围不一致，请人工检查。')

def require_first_booking(page, c):
    if 'reschedule' in c or c.get('detect_only'):
        raise Pause('此任务没有首次预约授权。请在 Visy 中核对预约状态。')
    group = c['schedule_id']
    if not booking_status.on_calendar(page, group):
        raise Pause('当前页面与申请组不匹配。请先核实预约状态。')
    state = booking_status.detect(page, group).state
    if state == 'booked':
        raise Pause('此申请组已有预约，已停止首次预约。不会改动原预约。')
    primary = page.get_by_role('button', name='Schedule Appointment', exact=True)
    if state != 'unbooked' or primary.count() != 1 or not primary.is_visible():
        raise Pause('无法确认此申请组是否可以首次预约。自动预约已暂停，请核对官网。')


def submit(page, c, target, dry_run):
    time_field = page.locator('#appointments_consulate_appointment_time')
    try:
        page.wait_for_function('''() => [...document.querySelectorAll('#appointments_consulate_appointment_time option')].some(o => o.value && !o.disabled)''', timeout=15000)
    except Exception:
        check_blockers(page)
        event('date_without_time', date=target.isoformat())
        return False
    options = time_field.locator('option').evaluate_all('(options) => options.filter(o => o.value && !o.disabled).map(o => ({value:o.value,text:o.textContent}))')
    time_field.select_option(options[0]['value'])
    trusted(page)
    city = page.locator('#appointments_consulate_appointment_facility_id option:checked').inner_text().strip()
    actual_date = page.locator('#appointments_consulate_appointment_date').input_value()
    if city != 'Toronto' or actual_date != target.isoformat() or not eligible([target], c):
        raise Pause('提交前日期或地点校验失败。')
    if not page.locator('#appointments_consulate_address').filter(has_text='Toronto').is_visible():
        raise Pause('提交前无法确认多伦多领馆地址。')
    if dry_run or not c['auto_book']:
        notify('找到符合条件的日期：' + target.isoformat() + '。检查模式不会提交。')
        return True
    button = page.get_by_role('button', name='Schedule Appointment', exact=True)
    if not button.is_enabled():
        raise Pause('提交按钮不可用，请查看页面是否缺少资料。')
    require_first_booking(page, c)
    # Durable write BEFORE click: no automatic retry after an ambiguous submission.
    save('submission.json', {'status':'submitted_unverified', 'date':target.isoformat(),
                            'time':options[0]['text'], 'city':'Toronto', 'at':datetime.now(TZ).isoformat()})
    event('submission_started', date=target.isoformat())
    button.click(no_wait_after=True)
    notify('已点击预约。请检查浏览器确认页；程序已停止自动提交，避免重复预约。')
    return True

def run(dry_run=False):
    from playwright.sync_api import sync_playwright
    c = read('config.json')
    if not c:
        raise Pause('请先运行 python app.py --open 连接账号。')
    if c.get('detect_only') or 'reschedule' in c:
        raise Pause('请在 Visy 里核对账号并选择可接受的日期。')
    validate(c)
    if read('submission.json'):
        raise Pause('存在预约提交记录。请先在官网确认结果，再运行 resolve；不会重复提交。')
    lock = (PRIVATE / 'run.lock').open('w')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        raise Pause('已有一个助手在运行，请勿重复启动。') from None
    with sync_playwright() as p:
        browser = p.chromium.launch(channel='chrome', headless=False, chromium_sandbox=True)
        context = browser.new_context(locale='en-CA', timezone_id='America/Toronto')
        page = context.new_page()
        failures = 0
        rate = {'limited':False, 'denied':False}
        def response_seen(response):
            if urlparse(response.url).hostname == 'ais.usvisa-info.com':
                if response.status == 429:
                    rate['limited'] = True
                if response.status == 403:
                    rate['denied'] = True
        page.on('response', response_seen)
        # Never automatically accept JS confirmation/terms dialogs.
        page.on('dialog', lambda dialog: notify('网站弹出确认框，请在浏览器查看并处理。'))
        try:
            while datetime.now(TZ).date() <= date.fromisoformat(c['latest_date']):
                try:
                    page.goto(f"{ORIGIN}/en-ca/niv/schedule/{c['schedule_id']}/appointment", wait_until='domcontentloaded')
                    if rate['denied']:
                        raise Pause('网站拒绝访问（403）。请停止自动访问并在官网检查账户。')
                    if rate['limited']:
                        raise Backoff('网站限流（429）。')
                    login(page, c)
                    if '/appointment' not in urlparse(page.url).path:
                        raise Pause('未进入预约日历，请在浏览器打开 Schedule Appointments。')
                    check_blockers(page)
                    require_first_booking(page, c)
                    target = inspect_calendar(page, c)
                    if rate['limited']:
                        raise Backoff('网站限流。')
                    if rate['denied']:
                        raise Pause('网站拒绝访问，已暂停。')
                    if target and submit(page, c, target, dry_run):
                        input('请在浏览器核实并保存结果。按回车关闭本次助手：')
                        return
                    failures = 0
                except Backoff:
                    failures += 1
                    event('backoff', failures=failures)
                except Pause as e:
                    notify(str(e))
                    event('paused')
                    if input('处理后输入 CONTINUE 继续；其他输入退出：').strip() != 'CONTINUE':
                        return
                    rate.update(limited=False, denied=False)
                    # Continue only after explicit local input, never automatic CAPTCHA handling.
                    continue
                except Exception:
                    if read('submission.json'):
                        notify('预约提交后的结果不明确。请检查官网，程序不会再次提交。')
                        input('检查结果后按回车退出：')
                        return
                    failures += 1
                    event('network_or_page_error', failures=failures)
                    if failures >= 3:
                        notify('连续三次访问异常，已暂停。请检查网络和浏览器页面。')
                        input('按回车退出：')
                        return
                wait = delay(c, failures=failures)
                if failures >= 3:
                    notify('连续出现限流或繁忙，已停止。请稍后人工检查。')
                    return
                event('waiting', seconds=wait)
                # Keep the browser responsive, including after Mac sleep/wake.
                until = time.monotonic() + wait
                while time.monotonic() < until:
                    page.wait_for_timeout(min(1000, max(1, (until-time.monotonic())*1000)))
                rate.update(limited=False, denied=False)
            event('deadline_reached')
        finally:
            browser.close()
            lock.close()

def resolve():
    state = read('submission.json')
    if not state:
        print('没有待核实提交。')
        return
    if state.get('status')=='confirmed' or not read('config.json'):
        raise Pause('请在 Visy 中登录原账号核对已有预约。')
    print('请先登录官网确认是否已有预约。已有预约请保留此记录，不要重新启动。')
    if input('只有确认未预约成功时，输入 NOT BOOKED 清除提交阻止记录：') == 'NOT BOOKED':
        save('last_submission.json', state)
        (PRIVATE / 'submission.json').unlink()

def main():
    os.umask(0o077)
    PRIVATE.mkdir(mode=0o700, exist_ok=True)
    parser = argparse.ArgumentParser(description='多伦多 B2 本地预约助手')
    parser.add_argument('command', choices=['setup','run','check','status','resolve','forget-password'])
    args = parser.parse_args()
    try:
        if args.command == 'setup': setup()
        elif args.command == 'run': run()
        elif args.command == 'check': run(dry_run=True)
        elif args.command == 'resolve': resolve()
        elif args.command == 'status':
            print('已配置' if read('config.json') else '未配置；未启动')
            print(json.dumps(read('submission.json', {}), ensure_ascii=False))
            print('状态日志：', PRIVATE / 'events.jsonl')
        elif args.command == 'forget-password':
            c = read('config.json')
            if c: keychain().delete_password(SERVICE, c['email'])
            print('已删除助手在钥匙串中保存的密码。')
    except (Pause, ValueError) as e:
        print(str(e), file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):
        print('\n已停止。')
    except Exception:
        print('操作未完成；为避免泄露凭据，不输出异常详情。请检查环境或钥匙串权限。', file=sys.stderr)
        return 1
    return 0

if __name__ == '__main__':
    sys.exit(main())
