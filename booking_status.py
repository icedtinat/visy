"""Read visible appointment evidence for just one AIS application group."""
from dataclasses import dataclass
from datetime import datetime
import re
from urllib.parse import urlsplit
from core import canonical_city


@dataclass(frozen=True)
class Booking:
    state: str
    date: str | None = None
    time: str | None = None
    city: str | None = None


UNKNOWN = Booking('unknown')
SCHEDULE = re.compile(r'^/en-ca/niv/schedule/([0-9]+)(?:/|$)')
MONTH = r'(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)'
DATE = re.compile(rf'\b(?:\d{{4}}-\d\d-\d\d|\d{{1,2}} {MONTH},? \d{{4}}|{MONTH} \d{{1,2}},? \d{{4}})\b', re.I)
TIME = re.compile(r'\b\d{1,2}:\d{2}(?:\s*[ap]\.?m\.?)?(?!\w)', re.I)
CITY = re.compile(r'\b(?:Toronto|Vancouver|Ottawa|Montreal|Montréal|Calgary|Halifax|Qu[eé]bec(?: City)?)\b', re.I)
NO_VISIT = re.compile(r'\b(?:no (?:consular )?appointments? (?:is |are |has been )?(?:yet )?scheduled|appointments? (?:is |are )?not (?:yet )?scheduled)\b', re.I)
EXISTING = re.compile(r'\b(?:(?:reschedule|cancel) (?:your |this )?appointments?|current appointment|existing appointment|appointment confirmation|appointment (?:is |has been )?scheduled|successfully scheduled)\b', re.I)
INTERVIEW = re.compile(r'\bconsular (?:section )?(?:interview|appointment)\b', re.I)
VISIT_DETAILS = re.compile(r'\b(?:current appointment|existing appointment|appointment confirmation|appointment (?:is |has been )?scheduled|successfully (?:re)?scheduled)\b', re.I)
# Delivery and biometrics locations can be different from the consular interview.
OTHER_DETAILS = re.compile(
    r'\b(?:passport (?:pick[ -]?up|delivery|collection|return)|pick[ -]?up|'
    r'document (?:delivery|collection)|courier|biometrics?|ASC appointment|VAC appointment)\b', re.I)
UNCLEAR = re.compile(r'\b(?:appointment (?:cancelled|canceled)|verification required|access denied|verify you are human)\b', re.I)


def _parse(value, formats):
    for fmt in formats:
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue


def location(text):
    """Resolve one city, allowing the province in a Montréal, Québec address."""
    text = ' '.join(text.split())
    text = re.sub(r'\b(Montr[eé]al)\s*,\s*Qu[eé]bec\b(?! City\b)', r'\1', text, flags=re.I)
    cities = {canonical_city(city) for city in CITY.findall(text)}
    return cities.pop() if len(cities) == 1 else None


def classify(text, initial_action=False):
    """Only expose fields that are unambiguous. A possible existing booking blocks submission."""
    text = ' '.join(text.split())
    absent = NO_VISIT.search(text)
    other = NO_VISIT.sub(' ', text)
    if UNCLEAR.search(text):
        return UNKNOWN
    marker = INTERVIEW.search(other)
    # A "Reschedule Appointment" control indicates an existing booking, but dates
    # shown after a control may be choices, not the visit that was booked.
    evidence = marker or VISIT_DETAILS.search(other)
    block = other[evidence.start():evidence.end()+180] if evidence else ''
    block = OTHER_DETAILS.split(block, maxsplit=1)[0]
    dates = DATE.findall(block)
    positive = EXISTING.search(other) or (evidence and (dates or TIME.search(block)))
    if not positive:
        return Booking('unbooked') if absent or initial_action else UNKNOWN
    if absent or initial_action:
        return UNKNOWN
    # Avoid borrowing a different appointment's time or the location in a calendar picker.
    if len(dates) > 1:
        return UNKNOWN
    if not dates:
        return Booking('booked')
    day = _parse(dates[0].replace(',', ''), ('%Y-%m-%d','%d %B %Y','%d %b %Y','%B %d %Y','%b %d %Y'))
    if not day:
        return UNKNOWN
    times = TIME.findall(block)
    at = None
    if len(times) == 1:
        at = _parse(times[0].replace('.', '').replace(' ', ''), ('%I:%M%p','%H:%M'))
    return Booking('booked', day.date().isoformat(), at.strftime('%H:%M') if at else None,
                   location(block))


def on_calendar(page, schedule_id):
    url = urlsplit(page.url)
    return (url.scheme == 'https' and url.netloc == 'ais.usvisa-info.com' and
            url.path.rstrip('/') == f'/en-ca/niv/schedule/{schedule_id}/appointment')


def discover(page):
    """Return the open application and distinct visible choices, never page text or action URLs."""
    url = urlsplit(page.url)
    route = SCHEDULE.match(url.path)
    if (url.scheme != 'https' or url.netloc != 'ais.usvisa-info.com' or
            not (route or url.path.rstrip('/') in ('/en-ca/niv', '/en-ca/niv/groups'))):
        return None, frozenset()
    paths = page.locator('a[href]:visible').evaluate_all("""links => links
        .filter(a => a.origin === location.origin && !a.username && !a.password &&
                     !a.closest('[aria-hidden="true"]') && a.checkVisibility({opacityProperty: true}))
        .map(a => [a.pathname, a.closest('[data-schedule-id]')?.dataset.scheduleId])""")
    if urlsplit(page.url) != url:
        return None, frozenset()
    current = route[1] if route else None
    choices = {current} if current else set()
    for path, card in paths:
        match = SCHEDULE.match(path)
        if match:
            if card and card != match[1]:
                return None, frozenset()
            choices.add(match[1])
    return current, frozenset(choices)


CHANGE_ACTION = re.compile(r'^(?:Reschedule|Cancel) (?:your |this )?appointments?$', re.I)


def has_change_action(scope):
    # An input's value and an icon's accessible label are absent from innerText.
    return any(action.is_visible() for role in ('button', 'link')
               for action in scope.get_by_role(role, name=CHANGE_ACTION).all())


# Preserve word boundaries between adjacent status labels and inline controls.
VISIBLE_TEXT = """body => {
    const texts = [], walker = document.createTreeWalker(body, NodeFilter.SHOW_TEXT);
    for (let node; (node = walker.nextNode()); ) {
        const parent = node.parentElement;
        if (!node.data.trim() || parent.closest('select, script, style, #ui-datepicker-div, #appointments_consulate_address')) continue;
        if (parent.getClientRects().length && getComputedStyle(parent).visibility === 'visible')
            texts.push(node.data);
    }
    return texts.join(' ');
}"""


def links_only(page):
    """A directory can lead to a calendar, but must not hide conflicting status evidence."""
    text = ' '.join(page.locator('body').evaluate(VISIBLE_TEXT).split())
    return not (any(marker.search(text) for marker in (NO_VISIT, EXISTING, INTERVIEW, UNCLEAR))
                or has_change_action(page))


def detect(page, schedule_id):
    """No navigation, clicks or private APIs. Never infer no appointment from a blank calendar."""
    schedule_id = str(schedule_id)
    if not re.fullmatch('[0-9]+', schedule_id):
        return UNKNOWN
    url = urlsplit(page.url)
    if url.scheme != 'https' or url.netloc != 'ais.usvisa-info.com':
        return UNKNOWN
    route = SCHEDULE.match(url.path)
    if route:
        if route[1] != schedule_id:
            return UNKNOWN
        primary = page.get_by_role('button',name='Schedule Appointment',exact=True)
        initial = (on_calendar(page, schedule_id) and
                   page.locator('#appointments_consulate_appointment_facility_id').is_visible() and
                   page.locator('#appointments_consulate_appointment_date').is_visible() and
                   primary.count() == 1 and primary.is_visible())
        # Never borrow a time/city from the available options or dates from the picker.
        body = page.locator('body').evaluate(VISIBLE_TEXT)
        if has_change_action(page):
            body += '\nReschedule Appointment'
        result = classify(body, initial)
    else:
        # On an account page use the nearest visible card with an exact, same-origin group link.
        card = page.locator('a[href]:visible').evaluate_all(r"""(links, id) => {
            const matches = new Set();
            const path = '/en-ca/niv/schedule/'+id;
            const belongs = a => a.origin === location.origin && !a.username && !a.password &&
                (a.pathname === path || a.pathname.startsWith(path+'/'));
            for (const a of links) {
                if (!belongs(a)) continue;
                const card = a.closest('article,tr,[data-schedule-id],.application-group,.card,section,li');
                if (!card || (card.dataset.scheduleId && card.dataset.scheduleId !== id)) return [];
                if (links.some(other => card.contains(other) && other.pathname?.includes('/schedule/') &&
                    !belongs(other))) return [];
                matches.add(card);
            }
            if (matches.size !== 1) return [];
            const [selected] = matches;
            const actions = [...selected.querySelectorAll('a, button, input[type=submit], [role=button], [role=link]')]
                .filter(a => a.checkVisibility({opacityProperty: true, visibilityProperty: true}))
                .map(a => a.getAttribute('aria-label') || a.value || a.innerText || '');
            return [(""" + VISIBLE_TEXT + """)(selected), ...actions];
        }""",schedule_id)
        if not card:
            return UNKNOWN
        if any(CHANGE_ACTION.fullmatch(name.strip()) for name in card[1:]):
            card[0] += '\nReschedule Appointment'
        result = classify(card[0])
    return result if urlsplit(page.url) == url else UNKNOWN
