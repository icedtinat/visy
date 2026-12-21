"""Synthetic appointment evidence only. Every browser request uses a local fixture."""
import unittest
import booking_status

TORONTO = 'Consular Section Interview\n12 January, 2027, 09:00\nToronto'
VANCOUVER = 'Consular Appointment\nVancouver January 12, 2027 9:00 AM'
NONE = 'No appointment scheduled'
PATH = '/en-ca/niv/schedule/123/appointment'
GROUPS = '/en-ca/niv/groups'
CALENDAR = ('<select id="appointments_consulate_appointment_facility_id"><option>Toronto</option></select>'
            '<input id="appointments_consulate_appointment_date"><div id="ui-datepicker-div"></div>')
BUTTON = '<button type="submit">Schedule Appointment</button>'


def group(number, text):
    href = f'/en-ca/niv/schedule/{number}/appointment'
    return f'<article><a href="{href}">Continue</a><pre>{text}</pre></article>'


class BookingEvidenceTests(unittest.TestCase):
    def test_recognizes_existing_interviews_in_both_cities(self):
        for text, city in ((TORONTO, 'Toronto'), (VANCOUVER, 'Vancouver')):
            with self.subTest(city=city):
                result = booking_status.classify(text)
                self.assertEqual((result.state, result.date, result.time, result.city),
                                 ('booked', '2027-01-12', '09:00', city))

    def test_reschedule_does_not_invent_details(self):
        result = booking_status.classify('Reschedule Appointment')
        self.assertEqual((result.state, result.date, result.time, result.city),
                         ('booked', None, None, None))

    def test_absence_requires_positive_evidence(self):
        self.assertEqual(booking_status.classify(NONE).state, 'unbooked')
        self.assertEqual(booking_status.classify('Calendar', initial_action=True).state, 'unbooked')
        for text in ('', 'Calendar', NONE + '\n' + TORONTO, NONE + '\nReschedule Appointment'):
            with self.subTest(text=text):
                self.assertEqual(booking_status.classify(text).state, 'unknown')


class BookingPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from playwright.sync_api import sync_playwright
        playwright = sync_playwright().start()
        cls.addClassCleanup(playwright.stop)
        cls.browser = playwright.chromium.launch(channel='chrome', headless=True, chromium_sandbox=True)
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        ctx = self.browser.new_context(service_workers='block')
        self.addCleanup(ctx.close)
        ctx.route('**/*', lambda route: route.fulfill(content_type='text/html', body=self.html))
        self.page = ctx.new_page()

    def check_page(self, path, html, expected, number='123'):
        self.html = '<!doctype html><body>' + html + '</body>'
        url = 'https://ais.usvisa-info.com' + path
        self.page.goto(url)
        self.page.evaluate("() => document.addEventListener('click', () => window.clicked = true, true)")
        result = booking_status.detect(self.page, number)
        self.assertEqual(self.page.url, url)
        self.assertFalse(self.page.evaluate('() => !!window.clicked'))
        self.assertEqual(result.state, expected)
        return result

    def test_schedule_path_must_match_exactly(self):
        self.check_page(PATH, f'<pre>{TORONTO}</pre>', 'booked')
        for other in ('456', '1234', '12'):
            self.check_page(PATH.replace('123', other), NONE, 'unknown')

    def test_multiple_groups_use_only_the_requested_group(self):
        html = group('1234', NONE) + group('123', VANCOUVER)
        result = self.check_page(GROUPS, html, 'booked')
        self.assertEqual(result.city, 'Vancouver')
        self.check_page(GROUPS, html, 'unbooked', '1234')
        self.check_page(GROUPS, html, 'unknown', '456')
        self.check_page(GROUPS, group('1234', NONE), 'unknown')
        self.check_page(GROUPS, group('123', NONE) + group('123', TORONTO), 'unknown')

    def test_hidden_evidence_is_ignored(self):
        self.check_page(PATH, f'<p hidden>{NONE}</p>', 'unknown')
        self.check_page(PATH, f'<pre>{TORONTO}</pre><p style="display:none">{NONE}</p>', 'booked')
        self.check_page(GROUPS, f'<div hidden>{group("123", NONE)}</div>', 'unknown')

    def test_calendar_alone_does_not_allow_submission(self):
        self.check_page(PATH, f'<form>{CALENDAR}</form>', 'unknown')
        self.check_page(PATH, f'<form>{CALENDAR}<div hidden>{BUTTON}</div></form>', 'unknown')
        self.check_page(PATH, f'<form>{CALENDAR}{BUTTON}</form>', 'unbooked')

    def test_change_actions_without_inner_text_block_first_booking(self):
        for action in ('<input type="submit" value="Reschedule Appointment">',
                       '<a href="#" aria-label="Cancel Appointment">×</a>'):
            with self.subTest(action=action):
                self.check_page(PATH, CALENDAR + action, 'booked')
                self.check_page(PATH, CALENDAR + action + BUTTON, 'unknown')
                self.check_page(PATH, CALENDAR + f'<div hidden>{action}</div>' + BUTTON, 'unbooked')
