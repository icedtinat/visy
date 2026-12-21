"""Pure scheduling rules. No credentials, network or browser side effects."""
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

TZ = ZoneInfo('America/Toronto')

# Canonical values cross the local API. Normalize only exact labels rendered by the site.
CITIES = ('Toronto', 'Vancouver', 'Ottawa', 'Montreal', 'Calgary', 'Halifax', 'Quebec City')
_CITY_NAMES = {city.casefold(): city for city in CITIES}
_CITY_NAMES.update({'montréal': 'Montreal', 'québec city': 'Quebec City',
                    'québec': 'Quebec City', 'quebec': 'Quebec City'})


def canonical_city(label):
    if not isinstance(label, str):
        return None
    return _CITY_NAMES.get(' '.join(label.split()).casefold())


def selected_cities(config):
    """Ordered destinations. Old single-city configurations retain their location."""
    choices = config.get('cities', [config.get('city')])
    if (not isinstance(choices, list) or not 1 <= len(choices) <= len(CITIES)
            or any(not isinstance(city, str) or city not in CITIES for city in choices)
            or len(set(choices)) != len(choices)):
        raise ValueError('请至少选择一个可用的加拿大面签地点，不要重复选择。')
    return choices.copy()


def next_aligned_check(c, now=None, last_request=None):
    """Next local clock boundary, respecting the configured request spacing."""
    now = (now or datetime.now(TZ)).astimezone(TZ)
    candidate = now.replace(second=0, microsecond=0) + timedelta(minutes=1)
    for _ in range(2880):
        interval = int(c['interval_seconds'])
        for w in c.get('priority_windows', []):
            if window_active(w, candidate): interval = min(interval, int(w['interval_seconds']))
        if interval not in (300, 900, 1800, 3600):
            return now.timestamp() + delay(c, now)
        if (candidate.hour * 60 + candidate.minute) % (interval // 60) == 0:
            floor=min(int(c['interval_seconds']),*(int(w['interval_seconds']) for w in c.get('priority_windows',[]))) if c.get('priority_windows') else int(c['interval_seconds'])
            return max(candidate.timestamp(), (last_request + floor) if last_request else 0)
        candidate += timedelta(minutes=1)
    raise ValueError('No scheduling boundary')

def validate(c):
    if c.get('city') not in selected_cities(c) or c['visa_type'] != 'B2':
        raise ValueError('请选择加拿大的美国 B2 签证面签地点。')
    schedule=str(c.get('schedule_id'))
    discovering=not schedule and c.get('detect_only') is True and c.get('auto_book') is False
    if not discovering and not (schedule.isascii() and schedule.isdigit()):
        raise ValueError('请先连接官网账号，让 Visy 找到你的申请。')
    if date.fromisoformat(c['earliest_date']) > date.fromisoformat(c['latest_date']):
        raise ValueError('日期范围无效。')
    horizon=date.fromisoformat(c.get('observation_latest_date',c['latest_date']))
    if horizon < date.fromisoformat(c['latest_date']):
        raise ValueError('观测截止日期不能早于预约截止日期。')
    if type(c['auto_book']) is not bool:
        raise ValueError('auto_book 必须为 true 或 false。')
    if int(c['interval_seconds']) < 300:
        raise ValueError('检查间隔不得小于 5 分钟；这不代表网站保证该频率安全。')
    for w in c.get('priority_windows', []):
        for k in ('start', 'end'):
            datetime.strptime(w[k], '%H:%M')
        if not 300 <= int(w['interval_seconds']) <= 86400:
            raise ValueError('重点时段间隔须为 5 分钟至 24 小时。')
        if not all(type(d) is int and 0 <= d <= 6 for d in w.get('weekdays', range(7))):
            raise ValueError('weekdays 使用 0（周一）至 6（周日）。')
    return c

def eligible(days, c, today=None):
    today = today or datetime.now(TZ).date()
    lo = max(date.fromisoformat(c['earliest_date']), today)
    hi = date.fromisoformat(c['latest_date'])
    return sorted({d for d in days if lo <= d <= hi})

def window_active(w, now):
    minute = now.hour * 60 + now.minute
    start, end = (sum(int(v) * m for v, m in zip(w[k].split(':'), (60, 1))) for k in ('start', 'end'))
    weekdays = w.get('weekdays', list(range(7)))
    if start < end:
        return now.weekday() in weekdays and start <= minute < end
    # A window spanning midnight belongs to the day it starts.
    return ((now.weekday() in weekdays and minute >= start) or
            ((now.weekday() - 1) % 7 in weekdays and minute < end))

def delay(c, now=None, failures=0):
    now = (now or datetime.now(TZ)).astimezone(TZ)
    seconds = int(c['interval_seconds'])
    for w in c.get('priority_windows', []):
        if window_active(w, now):
            seconds = min(seconds, int(w['interval_seconds']))
    if failures:
        return max(seconds, min(86400, 3600 * 2 ** min(failures - 1, 5)))
    # Wake at the next window boundary even if the normal interval crosses it.
    for offset in (0, 1, 2):
        d = now.date() + timedelta(days=offset)
        for w in c.get('priority_windows', []):
            if d.weekday() in w.get('weekdays', range(7)):
                h, m = map(int, w['start'].split(':'))
                target = datetime(d.year, d.month, d.day, h, m, tzinfo=TZ)
                delta = (target - now).total_seconds()
                if delta > 0:
                    seconds = min(seconds, delta)
    return max(300, seconds)
