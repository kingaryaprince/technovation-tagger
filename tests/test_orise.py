"""Tests for the ORISE (Zintellect) importer. No network calls."""
import unittest
from datetime import date

from alumni_tagger import matching
from alumni_tagger import orise


def row_html(label, inner):
    return (f'<div class="form-group"> <div class="col-lg-3 form-label"> <strong>{label}</strong> '
            f'</div> <div class="col-lg-9"> {inner} </div> </div>')


def page(degree="Bachelor&#x27;s Degree or Master&#x27;s Degree received within the last 24 months "
                "or currently pursuing.", citizenship='U.S. Citizen Only'):
    return '<html><body><div id="maincontent">' + ''.join([
        row_html('Organization', 'U.S. Department of Energy (DOE)'),
        row_html('Description', '<p>Analyze <b>grid</b> data with Python.</p><p>Virtual or onsite '
                                'appointments are available.</p>'),
        row_html('Qualifications', '<ul><li>Be a U.S. Citizen.</li><li>Be 18 or older.</li></ul>'),
        row_html('Stipend', '$700.00 Weekly'),
        row_html('Point of Contact', '<a href="mailto:kristen@orise.orau.gov">Kristen</a>'),
        row_html('Eligibility Requirements',
                 f'<ul> <li><strong>Citizenship: </strong>{citizenship}</li> <li> '
                 f'<strong>Degree:</strong> {degree} </li> <li> <strong>Discipline(s): </strong> '
                 '<ul> <li><strong>Engineering</strong> (<a href="#" data-bs-content="&lt;ul&gt;">27'
                 '</a>)</li> <li><strong>Mathematics and Statistics</strong> (<a>9</a>)</li> </ul>'
                 '</li> </ul>'),
    ]) + '</div></body></html>'


def item(code='DOE-EDF-2027', title='2027 DOE Scholars - Internships', ends='01-04-2027 11:59:00 PM',
         location='Washington, DC', posted='08-27-2026'):
    return {'id': 1, 'title': title, 'expirationDate': ends, 'referenceCode': code,
            'location': location, 'posted': posted}


class FakeSite:
    def __init__(self, items, pages=None, total=None):
        self.items, self.pages, self.total = items, pages or {}, total
        self.calls = []

    def call(self, url, form=None):
        self.calls.append((url, form))
        if form is not None:
            chunk = self.items[form['start']:form['start'] + form['length']]
            return {'recordsTotal': len(self.items) if self.total is None else self.total,
                    'data': chunk}
        return self.pages.get(url.rsplit('/', 1)[1], '')


class FakeDb:
    def __init__(self, rows=()):
        self.rows = list(rows)

    def select(self, query):
        return list(self.rows) if 'offset=0' in query else []


class ReadingTests(unittest.TestCase):
    def test_page_fields_and_no_contact(self):
        extra = orise.read_page(page())
        self.assertEqual(extra['organization'], 'U.S. Department of Energy (DOE)')
        self.assertEqual(extra['Citizenship'], 'U.S. Citizen Only')
        self.assertEqual(extra['Discipline(s)'], ['Engineering', 'Mathematics and Statistics'])
        self.assertEqual(extra['stipend'], '$700.00 Weekly')
        row = orise.to_row(item(), extra)
        self.assertNotIn('Kristen', row['description'])
        self.assertNotIn('@', row['description'])
        for text in ['administered by ORISE', 'Citizenship: U.S. Citizen Only',
                     'Fields: Engineering, Mathematics and Statistics', 'Stipend: $700.00 Weekly',
                     'Analyze grid data with Python.', '- Be a U.S. Citizen.']:
            self.assertIn(text, row['description'])

    def test_row(self):
        row = orise.to_row(item(), orise.read_page(page()))
        self.assertEqual((row['source'], row['source_id'], row['type']),
                         ('orise', 'DOE-EDF-2027', 'internship'))
        self.assertEqual((row['deadline'], row['date_posted']), ('2027-01-04', '2026-08-27'))
        self.assertEqual(row['url'], 'https://www.zintellect.com/Opportunity/Details/DOE-EDF-2027')
        self.assertEqual(row['location'], 'Washington, DC')
        self.assertEqual(row['missing_fields'], [])

    def test_types_and_who_is_left_out(self):
        self.assertEqual(orise.kind(item(title='EPA Water Research Fellowship'), {}), 'job')
        self.assertEqual(orise.kind(item(title='CDC Summer Research Program'), {}), 'internship')
        for title in ['FDA Postdoctoral Fellowship', 'Post-Doc in Fusion', 'DOE Faculty Research',
                      'Senior Scientist Appointment', 'Visiting Scientist Program']:
            self.assertFalse(orise.fits({'title': title}), title)
        self.assertTrue(orise.fits({'title': 'Army Research Lab Summer Student Experience'}))
        self.assertTrue(orise.doctorate_only(orise.read_page(page(degree="Doctoral Degree."))))
        self.assertFalse(orise.doctorate_only(orise.read_page(page())))

    def test_bad_dates(self):
        self.assertIsNone(orise.day('soon'))
        self.assertIsNone(orise.day('13-45-2027'))
        self.assertEqual(orise.day('1/4/2027'), '2027-01-04')


class MatchingTests(unittest.TestCase):
    TODAY = date(2026, 12, 3)

    def opp(self, **kw):
        return {'type': 'internship', 'source': 'orise', 'status': 'pending',
                'date_posted': date(2026, 8, 27), 'deadline': date(2027, 1, 4),
                'location': 'Washington, DC', **kw}

    def test_stays_until_its_deadline_not_30_days(self):
        self.assertTrue(matching.fresh(self.opp(), self.TODAY))
        self.assertFalse(matching.fresh(self.opp(deadline=date(2026, 12, 1)), self.TODAY))
        # Without a deadline the usual 30-day rule applies.
        self.assertFalse(matching.fresh(self.opp(deadline=None), self.TODAY))
        # Other sources still need a posting in the last 30 days.
        self.assertFalse(matching.fresh(self.opp(source='simplify_summer2027'), self.TODAY))

    def test_us_only(self):
        for where in ['Washington, DC', '', 'Remote']:
            o = self.opp(location=where)
            self.assertFalse(matching.location_ok(matching.place('Accra, Ghana'), o), where)
            self.assertTrue(matching.location_ok(matching.place('Austin, USA'), o), where)


class RunTests(unittest.TestCase):
    TODAY = date(2026, 12, 3)

    def run_with(self, site, db, **kwargs):
        written = {}
        original = orise.write
        orise.write = lambda db, new, changed, expire, status: written.update(
            new=new, changed=changed, expire=expire, status=status)
        try:
            orise.run(today=self.TODAY, site=site, db=db, **kwargs)
        finally:
            orise.write = original
        return written

    def test_pages_through_the_catalog(self):
        site = FakeSite([item(code=f'C{i}') for i in range(230)])
        items, total, complete = orise.fetch_results(site)
        self.assertEqual((len(items), total, complete), (230, 230, True))
        self.assertEqual([f['start'] for _, f in site.calls], [0, 100, 200])
        self.assertFalse(orise.fetch_results(FakeSite([item()], total=5))[2])

    def test_adds_suitable_open_ones_and_expires_gone_ones(self):
        site = FakeSite([item(code='A'), item(code='POSTDOC', title='Postdoctoral Fellowship'),
                         item(code='OLD', ends='11-30-2026'), item(code='PHD'), item(code='SAVED')],
                        pages={'A': page(), 'PHD': page(degree='Doctoral Degree.')})
        db = FakeDb([{'source_id': 'SAVED', 'status': 'pending', 'description': 'saved',
                      'type': 'job'},
                     {'source_id': 'GONE', 'status': 'pending'},
                     {'source_id': 'POSTDOC2', 'status': 'expired'}])
        written = self.run_with(site, db)
        self.assertEqual([r['source_id'] for r in written['new']], ['A'])
        self.assertEqual(written['expire'], ['GONE'])
        saved = [r for r in written['changed'] if r['source_id'] == 'SAVED'][0]
        self.assertEqual((saved['description'], saved['type']), ('saved', 'job'))
        opened = [u.rsplit('/', 1)[1] for u, f in site.calls if f is None]
        self.assertEqual(opened, ['A', 'PHD'])          # never the postdoc, closed or saved ones

    def test_limit_counts_added_rows(self):
        site = FakeSite([item(code='A'), item(code='B'), item(code='C')],
                        pages={c: page() for c in 'ABC'})
        written = self.run_with(site, FakeDb(), limit=2)
        self.assertEqual([r['source_id'] for r in written['new']], ['A', 'B'])


if __name__ == '__main__':
    unittest.main()
