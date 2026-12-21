#!/usr/bin/env python3
"""Local-only AIS helper. Passwords stay in the OS credential store, sessions in memory."""
import argparse
import system_support
import booking_status
import json
import os
import re
import sys
import threading
import time
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urlparse
from core import TZ, canonical_city, delay, eligible, selected_cities, validate

ROOT = Path(__file__).resolve().parent
PRIVATE = system_support.private_directory(ROOT)
SERVICE = 'com.icedtinat.visy' if sys.platform == 'win32' else 'local.toronto-visa-helper'
ORIGIN = 'https://ais.usvisa-info.com'

class Pause(Exception):
    pass

class Unavailable(Pause):
    """The website does not offer the requested city for this application."""

class Backoff(Exception):
    pass

def ensure_private():
    # Python 3.13 applies a private ACL on Windows for mkdir(mode=0o700).
    PRIVATE.mkdir(mode=0o700, parents=True, exist_ok=True)
    if sys.platform != 'win32':
        PRIVATE.chmod(0o700)


# Windows will not replace an open file. Serialize the worker, watchdog and UI
# so no reader has the destination open and no two writes share a temporary file.
_storage_lock = threading.Lock()


def save(name, data):
    with _storage_lock:
        _save(name, data)


def _save(name, data):
    ensure_private()
    temp = PRIVATE / (name + '.tmp')
    try:
        with temp.open('w', encoding='utf-8') as f:
            if sys.platform != 'win32':
                temp.chmod(0o600)
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        # On Windows, replacement fails if the source file handle is still open.
        temp.replace(PRIVATE / name)
    finally:
        temp.unlink(missing_ok=True)


def read(name, default=None):
    p = PRIVATE / name
    with _storage_lock:
        try:
            return json.loads(p.read_text(encoding='utf-8'))
        except FileNotFoundError:
            return default


def console(message):
    # Windowed applications have no console. A redirected legacy Windows stream
    # may reject Chinese characters. Neither should interrupt a booking check.
    if sys.stdout is not None:
        try:
            print(message, flush=True)
        except (OSError, UnicodeError, ValueError):
            pass


def event(kind, **details):
    # Never log URLs, credentials, page bodies, exceptions or browser storage.
    entry = dict(at=datetime.now(TZ).isoformat(), event=kind, **details)
    line = json.dumps(entry, ensure_ascii=False)
    console(line)
    with (PRIVATE / 'events.jsonl').open('a', encoding='utf-8') as f:
        if sys.platform != 'win32':
            os.chmod(f.name, 0o600)
        f.write(line + '\n')


def notify(message):
    console('\a\n' + message)
    if sys.platform == 'win32':
        # The message itself stays in the dashboard. No blocking dialog on the worker.
        try:
            import winsound
            winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
        except (ImportError, OSError, RuntimeError):
            pass
    elif sys.platform == 'darwin':
        # Pass notification text as an argument, never interpolate executable AppleScript.
        import subprocess
        subprocess.run(['/usr/bin/osascript', '-e',
            'on run argv\ndisplay notification (item 1 of argv) with title "Visy · 加拿大美签助手" sound name "Glass"\nend run',message],
            capture_output=True, timeout=10, check=False)


def keychain():
    if sys.platform == 'win32':
        from keyring.backends.Windows import WinVaultKeyring
        vault = WinVaultKeyring()
        # Never use the default roaming persistence or an auto-selected backend.
        vault.persist = 'local machine'
        return vault
    if sys.platform == 'darwin':
        from keyring.backends.macOS import Keyring
        return Keyring()
    raise Pause('此系统没有受支持的凭据存储，不会回退到明文保存密码。')


def setup():
    # Use the same validation, credential storage and account/receipt checks as the desktop UI.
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
        raise Pause(f'{system_support.credentials_label()}未找到密码，请运行配置。')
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

FACILITY = '#appointments_consulate_appointment_facility_id'
ADDRESS = '#appointments_consulate_address'
DATE_FIELD = '#appointments_consulate_appointment_date'
TIME_FIELD = '#appointments_consulate_appointment_time'


def current_city(page):
    selected = page.locator(FACILITY + ' option:checked')
    if selected.count() == 1:
        return canonical_city(selected.inner_text())


def location_matches(page, city):
    address = page.locator(ADDRESS)
    return bool(city and current_city(page) == city and address.is_visible()
                and booking_status.location(address.inner_text()) == city)


def choose_city(page, city, allow_switch):
    """Select by the exact visible label, never by a hardcoded facility ID."""
    facility = page.locator(FACILITY)
    facility.wait_for(state='visible')
    options = facility.locator('option').evaluate_all("""rows => rows.map(o => ({
        text: o.textContent, label: o.label, value: o.value,
        enabled: !!o.value && !o.matches(':disabled') && !o.closest('[hidden], [aria-hidden="true"]')
            && getComputedStyle(o).display !== 'none' && getComputedStyle(o).visibility === 'visible'
    }))""")
    choices = [row for row in options if row['enabled'] and canonical_city(row['label']) == city]
    if not choices or not facility.is_enabled():
        raise Unavailable(f'{city} 暂时无法在这份申请中选择。')
    if (len(choices) != 1 or canonical_city(choices[0]['text']) != city or
            sum(row['value'] == choices[0]['value'] for row in options) != 1):
        raise Pause('官网的领馆选项不明确，请核对所选地点。')
    if facility.input_value() == choices[0]['value']:
        return False
    if not allow_switch:
        raise Pause('当前领馆与已有预约不一致，已停止查询。')
    facility.select_option(value=choices[0]['value'])
    return True


def snapshot_choices(page, selector):
    # A newly displayed address alone does not prove the old dates/times were replaced.
    return page.evaluate_handle("""selector => ({
        selector, nodes: [...document.querySelectorAll(selector)].map(n => [n, n.outerHTML])
    })""", selector)


def require_refresh(page, previous, timeout):
    try:
        page.wait_for_function("""({selector, nodes}) => {
            const current = [...document.querySelectorAll(selector)];
            return !current.some(n => nodes.some(([old, html]) => old === n && n.outerHTML === html));
        }""", arg=previous, timeout=timeout)
    except Exception:
        check_blockers(page)
        raise Pause('无法确认官网已更新所选地点的日期或时段，请在官网核对。') from None


def calendar_view(page):
    # A month header can outlive its rows while the next city or page loads.
    return page.evaluate("""() => {
        const el = document.querySelector('#ui-datepicker-div');
        const busy = '[aria-busy="true"], .loading, .spinner, [role="progressbar"]';
        if (!el?.getClientRects().length || el.closest(busy) ||
            [...el.querySelectorAll(busy)].some(n => n.getClientRects().length)) return null;
        const headings = [...el.querySelectorAll('.ui-datepicker-month, .ui-datepicker-year')];
        const cells = [...el.querySelectorAll('td')];
        if (!headings.length || !cells.length) return null;
        return [headings.map(n => n.textContent.trim()), cells.map(n =>
            [n.dataset.year, n.dataset.month, n.textContent.trim(), !!n.querySelector('a'),
             n.classList.contains('ui-datepicker-unselectable')])];
    }""")


def settled_calendar(page, previous_headings, timeout):
    deadline = time.monotonic() + timeout / 1000
    prior = None
    while time.monotonic() < deadline:
        view = calendar_view(page)
        if view and view[0] != previous_headings and view == prior:
            return view
        prior = view
        page.wait_for_timeout(min(180, timeout / 4))
    check_blockers(page)
    raise Pause('面签日历仍在更新，请在官网核对。')


def inspect_calendar(page, c, observer=None, address_timeout=20000, *, read_only=False,
                     allow_switch=False, checkpoint=None, expected=None):
    city = c['city']
    if city not in selected_cities(c) or not booking_status.on_calendar(page, c['schedule_id']):
        raise Pause('请核对此次申请和面签地点。')
    check_blockers(page)
    previous = snapshot_choices(page, '#ui-datepicker-div td[data-year][data-month] a')
    try:
        switched = choose_city(page, city, allow_switch or (not read_only and 'reschedule' not in c))
        # Wait for a visible address matching the destination, including accented names.
        try:
            deadline = time.monotonic() + address_timeout / 1000
            while not location_matches(page, city):
                if time.monotonic() >= deadline:
                    raise RuntimeError
                page.wait_for_timeout(100)
        except Exception:
            check_blockers(page)
            raise RuntimeError('未加载所选地点的地址，请重新核对官网。') from None
        check_blockers(page)
        if checkpoint:
            checkpoint()
        page.locator(DATE_FIELD).click()
        page.locator('#ui-datepicker-div').wait_for(state='visible')
        if switched:
            require_refresh(page, previous, address_timeout)
    finally:
        previous.dispose()

    def verify_location():
        if checkpoint:
            checkpoint()
        if not booking_status.on_calendar(page, c['schedule_id']) or not location_matches(page, city):
            raise Pause('读取日历时申请或领馆已变更，请核对官网。')

    # Observation horizon is independent of the booking deadline.
    previous_headings = None
    for _ in range(26):
        view = settled_calendar(page, previous_headings, address_timeout)
        verify_location()
        dates = available_dates(page)
        if calendar_view(page) != view:
            raise Pause('读取期间日历发生变化，请再核对一次。')
        if observer:
            years_seen=page.locator('#ui-datepicker-div .ui-datepicker-year').all_text_contents()
            months_seen=page.locator('#ui-datepicker-div .ui-datepicker-month').all_text_contents()
            month_names=['January','February','March','April','May','June','July','August','September','October','November','December']
            if not years_seen or len(years_seen)!=len(months_seen) or any(m not in month_names for m in months_seen):
                raise Pause('无法识别日历月份，不能记录本次观测。')
            scopes=[f'{int(y):04}-{month_names.index(m)+1:02}' for y,m in zip(years_seen,months_seen)]
            observer(scopes,list(dates))
        candidates = eligible(dates, c)
        event('calendar_checked', city=city, dates=[d.isoformat() for d in sorted(dates)])
        if candidates:
            target = candidates[0]
            if expected is not None and target != expected:
                return None
            if not read_only:
                verify_location()
                before = snapshot_choices(page, TIME_FIELD + ' option:not([value=""]):enabled') if switched else None
                try:
                    dates[target].click()
                    if before is not None:
                        require_refresh(page, before, address_timeout)
                finally:
                    if before is not None:
                        before.dispose()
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
        previous_headings = view[0]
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
    city = c['city']
    actual_date = page.locator('#appointments_consulate_appointment_date').input_value()
    if city not in selected_cities(c) or actual_date != target.isoformat() or not eligible([target], c):
        raise Pause('提交前日期或地点校验失败。')
    if not location_matches(page, city):
        raise Pause('提交前无法确认所选领馆地址。')
    if dry_run or not c['auto_book']:
        notify(city + ' 找到符合条件的日期：' + target.isoformat() + '。检查模式不会提交。')
        return True
    button = page.get_by_role('button', name='Schedule Appointment', exact=True)
    if not button.is_enabled():
        raise Pause('提交按钮不可用，请查看页面是否缺少资料。')
    require_first_booking(page, c)
    # Durable write BEFORE click: no automatic retry after an ambiguous submission.
    save('submission.json', {'status':'submitted_unverified', 'date':target.isoformat(),
                            'time':options[0]['text'], 'city':city, 'at':datetime.now(TZ).isoformat()})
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
    if len(selected_cities(c)) > 1:
        raise Pause('请选择 Visy 桌面版或运行 python app.py --open 进行多领馆监控。')
    if read('submission.json'):
        raise Pause('存在预约提交记录。请先在官网确认结果，再运行 resolve；不会重复提交。')
    try:
        lock = system_support.lock_file(PRIVATE / 'run.lock')
    except BlockingIOError:
        raise Pause('已有一个助手在运行，请勿重复启动。') from None
    with lock, system_support.keep_awake(), sync_playwright() as p:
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
                # Keep the browser responsive, including after sleep/wake.
                until = time.monotonic() + wait
                while time.monotonic() < until:
                    page.wait_for_timeout(min(1000, max(1, (until-time.monotonic())*1000)))
                rate.update(limited=False, denied=False)
            event('deadline_reached')
        finally:
            browser.close()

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
    ensure_private()
    parser = argparse.ArgumentParser(description='加拿大 B2 本地预约助手')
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
            print(f'已删除助手在{system_support.credentials_label()}中保存的密码。')
    except (Pause, ValueError) as e:
        print(str(e), file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):
        print('\n已停止。')
    except Exception:
        print(f'操作未完成。为避免泄露凭据，不输出异常详情。请检查环境或{system_support.credentials_label()}权限。', file=sys.stderr)
        return 1
    return 0

if __name__ == '__main__':
    sys.exit(main())
