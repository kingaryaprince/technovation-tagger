"""Tests for the UN Online Volunteering importer. No network calls."""
import unittest
from datetime import date

from alumni_tagger import matching
from alumni_tagger import unv


def coded(text):
    return {'value': {'tableCode': 'X', 'code': 'X'}, 'label': text}


def item(i, onsite=False, ends='2026-12-17T00:00:00Z', name='Graphic design support',
         country='Fiji', station='Suva', kind='-'):
    return {'id': i, 'name': name, 'isOnsite': onsite, 'sourcingEndDate': ends,
            'publishDate': '2026-12-03T13:53:24.682Z',
            'hostEntity': {'name': ' UNICEF '}, 'country': coded(country),
            'dutyStations': [coded(station)],
            'hoursWeek': coded('1 - 5 hours per week' if not onsite else '-'),
            'workArrangement': coded('Full-time' if onsite else '-'),
            'sdgType': coded('3. Good health'), 'volunteerType': coded(kind)}


DETAILS = {'duration': 84, 'context': '<p>UNICEF Fiji works on <b>HIV</b> awareness.</p>',
           'taskDescription': 'Design two posters in Canva.',
           'requiredSkillExperience': 'Graphic design, Adobe Illustrator',
           'languages': [{'isRequired': True, 'language': coded('English')},
                         {'isRequired': True, 'language': coded('French')}]}


class FakeSite:
    def __init__(self, items, details=None, total=None):
        self.items, self.details, self.total = items, details or {}, total
        self.calls = []

    def call(self, url, body=None):
        self.calls.append((url, body))
        if body is not None:
            page = self.items[body['skip']:body['skip'] + body['take']]
            return {'total': len(self.items) if self.total is None else self.total, 'result': page}
        return self.details.get(url.rsplit('/', 1)[1], {})


class FakeDb:
    def __init__(self, rows=()):
        self.rows = list(rows)

    def select(self, query):
        return [r for r in self.rows] if 'offset=0' in query else []


class RowTests(unittest.TestCase):
    def test_row_from_listing_and_details(self):
        row = unv.to_row(item(17), DETAILS)
        self.assertEqual(row['source_id'], '17')
        self.assertEqual(row['type'], 'volunteer')
        self.assertEqual(row['organization'], 'UNICEF')
        self.assertEqual((row['location'], row['remote']), ('Online', True))
        self.assertEqual((row['deadline'], row['date_posted']), ('2026-12-17', '2026-12-03'))
        self.assertEqual(row['url'], 'https://app.unv.org/opportunities/17')
        for text in ['unpaid', '1 - 5 hours per week', '12 weeks', 'Country it supports: Fiji',
                     'Languages: English, French', 'UNICEF Fiji works on HIV awareness.',
                     'Design two posters in Canva.', 'Adobe Illustrator']:
            self.assertIn(text, row['description'])
        self.assertNotIn('<', row['description'])
        self.assertEqual(row['missing_fields'], [])
        self.assertEqual(row['languages'], ['English', 'French'])

    def test_only_required_languages_are_kept(self):
        details = {'languages': [{'isRequired': True, 'language': coded('Turkish')},
                                 {'isRequired': True, 'language': coded('English')},
                                 {'isRequired': False, 'language': coded('Greek Modern')}]}
        row = unv.to_row(item(5), details)
        self.assertEqual(row['languages'], ['Turkish', 'English'])
        self.assertIn('Languages: Turkish, English', row['description'])
        self.assertIn('Also useful: Greek Modern', row['description'])
        optional = {'languages': [{'isRequired': False, 'language': coded('English')}]}
        self.assertEqual(unv.to_row(item(6), optional)['languages'], [])

    def test_short_row_without_details_and_bad_values(self):
        row = unv.to_row({**item(3, ends='soon'), 'hostEntity': None}, {})
        self.assertIsNone(row['deadline'])
        self.assertEqual(sorted(row['missing_fields']), ['deadline', 'organization'])
        self.assertNotIn('Duration', row['description'])

    def test_onsite_row_is_placed_at_its_duty_station(self):
        row = unv.to_row(item(5, onsite=True, country='Kenya', station='Nairobi',
                              kind='National'), DETAILS)
        self.assertEqual((row['location'], row['remote']), ('Nairobi, Kenya', False))
        self.assertIn('In-person UN Volunteer assignment', row['description'])
        self.assertIn('for nationals or residents of Kenya', row['description'])
        self.assertIn('Time: Full-time', row['description'])
        intl = unv.to_row(item(6, onsite=True, country='Kenya', kind='International'), {})
        self.assertIn('for volunteers from outside Kenya', intl['description'])

    def test_onsite_rows_go_to_alumni_in_that_country(self):
        for country, station, inside, outside in [
                ('Kenya', 'Nairobi', 'Nairobi, Kenya', 'Accra, Ghana'),
                ('Bolivia (Plurinational State of)', 'La Paz', 'La Paz, Bolivia', 'Lima, Peru'),
                ('Türkiye', 'Ankara', 'Istanbul, Turkey', 'Berlin, Germany'),
                ('Malawi', 'Lilongwe', 'Blantyre, Malawi', 'Lusaka, Zambia')]:
            row = unv.to_row(item(7, onsite=True, country=country, station=station), {})
            self.assertTrue(matching.location_ok(matching.place(inside), row), inside)
            self.assertFalse(matching.location_ok(matching.place(outside), row), outside)
            self.assertFalse(matching.location_ok(matching.place('Austin, USA'), row), country)

    def test_listings_reach_alumni_everywhere(self):
        row = unv.to_row(item(1), DETAILS)
        for home in ['Accra, Ghana', 'Santiago de Chile', 'Austin, USA']:
            self.assertTrue(matching.location_ok(matching.place(home), row), home)


class RunTests(unittest.TestCase):
    TODAY = date(2026, 12, 3)

    def test_pages_through_everything(self):
        site = FakeSite([item(i) for i in range(250)])
        items, total, complete = unv.fetch_results(site)
        self.assertEqual((len(items), total, complete), (250, 250, True))
        self.assertEqual([b['skip'] for _, b in site.calls], [0, 100, 200])

    def test_partial_read_is_not_complete(self):
        site = FakeSite([item(i) for i in range(5)], total=9)
        self.assertFalse(unv.fetch_results(site)[2])

    def run_with(self, site, db, **kwargs):
        written = {}
        original = unv.write
        unv.write = lambda db, new, changed, expire, status: written.update(
            new=new, changed=changed, expire=expire, status=status)
        try:
            unv.run(today=self.TODAY, site=site, db=db, **kwargs)
        finally:
            unv.write = original
        return written

    def test_online_only_leaves_onsite_out_without_expiring_saved_ones(self):
        site = FakeSite([item(1), item(2, onsite=True)])
        written = self.run_with(site, FakeDb([{'source_id': '2', 'status': 'pending'}]),
                                online_only=True, details=False)
        self.assertEqual([r['source_id'] for r in written['new']], ['1'])
        self.assertEqual(written['expire'], [])

    def test_open_assignments_are_added_and_gone_ones_expire(self):
        site = FakeSite([item(1), item(2, onsite=True), item(3, ends='2026-11-30T00:00:00Z'),
                         item(4)], details={'1': DETAILS})
        db = FakeDb([{'source_id': '4', 'status': 'pending', 'description': 'saved text'},
                     {'source_id': '9', 'status': 'pending'},
                     {'source_id': '8', 'status': 'expired'}])
        written = self.run_with(site, db)
        self.assertEqual([r['source_id'] for r in written['new']], ['1', '2'])
        self.assertIn('Design two posters', written['new'][0]['description'])
        self.assertEqual(written['expire'], ['9'])
        self.assertEqual([r['description'] for r in written['changed']], ['saved text'])
        detail_calls = [u for u, b in site.calls if b is None]
        self.assertEqual(detail_calls, [unv.DETAILS_URL.format(1), unv.DETAILS_URL.format(2)])

    def test_refresh_languages_updates_saved_rows(self):
        details = {'languages': [{'isRequired': True, 'language': coded('Spanish')},
                                 {'isRequired': False, 'language': coded('English')}]}
        site = FakeSite([item(4)], details={'4': details})
        saved = {'source_id': '4', 'status': 'pending', 'description': 'saved text',
                 'languages': ['Spanish', 'English']}
        plain = self.run_with(site, FakeDb([saved]))['changed']
        self.assertEqual([r['languages'] for r in plain], [['Spanish', 'English']])   # kept
        written = self.run_with(FakeSite([item(4)], details={'4': details}), FakeDb([saved]),
                                refresh_languages=True)
        self.assertEqual([(r['languages'], r['description']) for r in written['changed']],
                         [(['Spanish'], 'saved text')])


if __name__ == '__main__':
    unittest.main()
