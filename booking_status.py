"""Read visible appointment evidence for just one AIS application group."""
from dataclasses import dataclass
from datetime import datetime
import re
from urllib.parse import urlsplit


@dataclass(frozen=True)
class Booking:
    state: str
    date: str | None = None
    time: str | None = None
    city: str | None = None


UNKNOWN = Booking('unknown')
MONTH = r'(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)'
DATE = re.compile(rf'\b(?:\d{{4}}-\d\d-\d\d|\d{{1,2}} {MONTH},? \d{{4}}|{MONTH} \d{{1,2}},? \d{{4}})\b', re.I)
TIME = re.compile(r'\b\d{1,2}:\d{2}(?:\s*[ap]\.?m\.?)?(?!\w)', re.I)
CITY = re.compile(r'\b(?:Toronto|Vancouver|Ottawa|Montreal|Montréal|Calgary|Halifax|Quebec City|Québec City)\b', re.I)
NO_VISIT = re.compile(r'\b(?:no (?:consular )?appointments? (?:is |are |has been )?(?:yet )?scheduled|appointments? (?:is |are )?not (?:yet )?scheduled)\b', re.I)
EXISTING = re.compile(r'\b(?:(?:reschedule|cancel) (?:your |this )?appointments?|current appointment|existing appointment|appointment confirmation|appointment (?:is |has been )?scheduled|successfully scheduled)\b', re.I)
INTERVIEW = re.compile(r'\bconsular (?:section )?(?:interview|appointment)\b', re.I)
VISIT_DETAILS = re.compile(r'\b(?:current appointment|existing appointment|appointment confirmation|appointment (?:is |has been )?scheduled|successfully (?:re)?scheduled)\b', re.I)


def _parse(value, formats):
    for fmt in formats:
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue


def classify(text, initial_action=False):
    """Only expose fields that are unambiguous. A possible existing booking blocks submission."""
    text = ' '.join(text.split())
    absent = NO_VISIT.search(text)
    other = NO_VISIT.sub(' ', text)
    if re.search(r'\b(?:appointment (?:cancelled|canceled)|verification required|access denied|verify you are human)\b', text, re.I):
        return UNKNOWN
    marker = INTERVIEW.search(other)
    # A "Reschedule Appointment" control indicates an existing booking, but dates
    # shown after a control may be choices, not the visit that was booked.
    evidence = marker or VISIT_DETAILS.search(other)
    block = other[evidence.start():evidence.end()+180] if evidence else ''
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
    cities = {city.title() for city in CITY.findall(block)}
    at = None
    if len(times) == 1:
        at = _parse(times[0].replace('.', '').replace(' ', ''), ('%I:%M%p','%H:%M'))
    return Booking('booked', day.date().isoformat(), at.strftime('%H:%M') if at else None,
                   cities.pop() if len(cities) == 1 else None)


def on_calendar(page, schedule_id):
    url = urlsplit(page.url)
    return (url.scheme == 'https' and url.netloc == 'ais.usvisa-info.com' and
            url.path.rstrip('/') == f'/en-ca/niv/schedule/{schedule_id}/appointment')


CHANGE_ACTION = re.compile(r'^(?:Reschedule|Cancel) (?:your |this )?appointments?$', re.I)


def has_change_action(scope):
    # An input's value and an icon's accessible label are absent from innerText.
    return any(action.is_visible() for role in ('button', 'link')
               for action in scope.get_by_role(role, name=CHANGE_ACTION).all())


def detect(page, schedule_id):
    """No navigation, clicks or private APIs. Never infer no appointment from a blank calendar."""
    schedule_id = str(schedule_id)
    if not re.fullmatch('[0-9]+', schedule_id):
        return UNKNOWN
    url = urlsplit(page.url)
    if url.scheme != 'https' or url.netloc != 'ais.usvisa-info.com':
        return UNKNOWN
    route = re.match(r'^/en-ca/niv/schedule/([0-9]+)(?:/|$)',url.path)
    if route:
        if route[1] != schedule_id:
            return UNKNOWN
        primary = page.get_by_role('button',name='Schedule Appointment',exact=True)
        initial = (on_calendar(page, schedule_id) and
                   page.locator('#appointments_consulate_appointment_facility_id').is_visible() and
                   page.locator('#appointments_consulate_appointment_date').is_visible() and
                   primary.count() == 1 and primary.is_visible())
        # Never borrow a time/city from the available options or dates from the picker.
        body = page.locator('body').evaluate("""body => {
            const texts = [], walker = document.createTreeWalker(body, NodeFilter.SHOW_TEXT);
            for (let node; (node = walker.nextNode()); ) {
                const parent = node.parentElement;
                if (!node.data.trim() || parent.closest('select, script, style, #ui-datepicker-div')) continue;
                if (parent.getClientRects().length && getComputedStyle(parent).visibility === 'visible')
                    texts.push(node.data);
            }
            return texts.join(' ');
        }""")
        if has_change_action(page):
            body += '\nReschedule Appointment'
        result = classify(body, initial)
    else:
        # On an account page use the nearest visible card with an exact, same-origin group link.
        cards = page.locator('a[href*="/schedule/"]:visible').evaluate_all(r"""(links, id) => {
            const matches = new Set();
            for (const a of links) {
                if (a.origin !== location.origin || !a.pathname.startsWith('/en-ca/niv/schedule/'+id+'/')) continue;
                const card = a.closest('article,tr,[data-schedule-id],.application-group,.card,section,li');
                if (!card || (card.dataset.scheduleId && card.dataset.scheduleId !== id)) return [];
                if (links.some(other => card.contains(other) &&
                    (other.origin !== a.origin || !other.pathname.startsWith('/en-ca/niv/schedule/'+id+'/')))) return [];
                matches.add(card);
            }
            return matches.size === 1 ? [[...matches][0].innerText] : [];
        }""",schedule_id)
        result = classify(cards[0]) if len(cards) == 1 else UNKNOWN
    return result if urlsplit(page.url) == url else UNKNOWN
