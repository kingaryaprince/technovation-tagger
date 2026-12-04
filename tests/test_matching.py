import json
import sys
import unittest
from datetime import date, timedelta
from pathlib import Path

from alumni_tagger import matching
from alumni_tagger.digest import GENERIC_TAGS, rank

HERE = Path(__file__).parent
CASES_PATH = HERE / 'matching_cases.json'
TODAY = date(2026, 11, 19)
ALUM = {'tags': {'interests': ['AI/Machine Learning', 'Data & Analytics'],
                 'skills': ['Data Analysis'], 'industry': []}}


def opp(title, source, tags, deadline=None, rolling=None, status='pending', **extra):
    return {'title': title, 'source': source, 'tags': tags,
            'deadline': deadline, 'rolling': rolling, 'status': status, **extra}


def case_opportunities(cases, today):
    """The shared cases as rank() input: dates from day offsets, newest first."""
    def day(offset, sign):
        return None if offset is None else today + sign * timedelta(days=offset)
    rows = [{**o, 'status': o.get('status', 'pending'),
             'deadline': day(o['deadline_in_days'], 1),
             'date_posted': day(o['posted_days_ago'], -1),
             'created_at': day(o['created_days_ago'], -1)}
            for o in cases['opportunities']]
    return sorted(rows, key=lambda o: o['created_days_ago'])


def case_results(cases, today):
    opps = case_opportunities(cases, today)
    return {name: [[o['title'], o['score'], o['matched_tags']]
                   for o in rank({'tags': a.get('tags'), 'raw_answers': a.get('answers')},
                                 opps, today, limit=10)]
            for name, a in cases['alumni'].items()}


class MatchingTest(unittest.TestCase):
    def test_no_deadline_counts_as_open_but_expired_does_not(self):
        opps = [opp('Data Intern', 'simplify', ['Data Analysis']),
                opp('Closed', 'simplify', ['Data Analysis'], status='expired'),
                opp('Past', 'usajobs', ['Data Analysis'], deadline=date(2026, 1, 1))]
        self.assertEqual([o['title'] for o in rank(ALUM, opps, TODAY)], ['Data Intern'])

    def test_higher_score_wins_and_ties_take_turns_between_sources(self):
        three = ['AI/Machine Learning', 'Data & Analytics', 'Data Analysis']
        opps = [opp(f'VISTA {i}', 'americorps', three, deadline=date(2026, 12, i + 1),
                    type='volunteer') for i in range(4)]
        opps += [opp('ML Fellow', 'pathways', three, type='fellowship'),
                 opp('DS Fellow', 'pathways', three, type='fellowship'),
                 opp('One tag', 'simplify', ['Data Analysis'])]
        titles = [o['title'] for o in rank(ALUM, opps, TODAY, limit=5)]
        self.assertEqual(titles, ['VISTA 0', 'ML Fellow', 'VISTA 1', 'DS Fellow', 'VISTA 2'])

    def test_jobs_must_be_posted_in_the_last_30_days(self):
        fresh = opp('Fresh', 'simplify', ['Data Analysis'], type='job',
                    date_posted=TODAY - timedelta(days=30))
        old = opp('Old', 'simplify', ['Data Analysis'], type='job',
                  date_posted=TODAY - timedelta(days=31))
        old_volunteer = opp('Volunteer', 'americorps', ['Data Analysis'], type='volunteer',
                            created_at=TODAY - timedelta(days=300))
        titles = [o['title'] for o in rank(ALUM, [fresh, old, old_volunteer], TODAY)]
        self.assertEqual(sorted(titles), ['Fresh', 'Volunteer'])

    def test_at_most_three_of_one_type_while_others_exist(self):
        jobs = [opp(f'Job {i}', 'simplify', ['Data Analysis', 'AI/Machine Learning'], type='job',
                    date_posted=TODAY) for i in range(5)]
        volunteer = opp('Volunteer', 'americorps', ['Data Analysis'], type='volunteer')
        titles = [o['title'] for o in rank(ALUM, jobs + [volunteer], TODAY)]
        self.assertEqual(titles, ['Job 0', 'Job 1', 'Job 2', 'Volunteer', 'Job 3'])


class FormTagsTest(unittest.TestCase):
    def test_checkboxes_become_tags(self):
        answers = {
            'expertise_areas': ['Healthcare', 'Unknown area'],
            'topic_familiarity': {
                'Engineering': ['Deeply experienced - I work in this area professionally'],
                'Leadership': 'Moderately experienced - I have some professional/project experience',
                'Mobile Development': 'Emerging interest - I\'m learning/transitioning into this area'},
            'opportunities': ['Volunteering', 'Jobs']}
        self.assertEqual(matching.form_tags(answers),
                         {'Healthcare', 'HealthTech', 'Software Engineering', 'Leadership',
                          'Volunteering'})
        self.assertEqual(matching.form_tags(None), set())

    def test_every_form_tag_is_a_real_label(self):
        taxonomy = json.loads((HERE.parent / 'data/taxonomy.json').read_text())
        labels = {t for c in matching.RULES['tag_categories']
                  for t in taxonomy['categories'][c]['tags']}
        form = matching.RULES['form_tags']
        used = {t for group in ('expertise_areas', 'topic_familiarity', 'opportunities')
                for tags in form[group].values() for t in tags}
        self.assertEqual(used - labels, set())


class LevelAndPlaceTest(unittest.TestCase):
    def test_levels_from_type_and_title(self):
        cases = {('internship', 'Data Science Intern'): 'intern',
                 ('job', 'Software Engineering Co-op'): 'intern',
                 ('job', 'Senior Software Engineer'): 'senior',
                 ('job', 'Associate Director, Programs'): 'senior',
                 ('job', 'New Grad Software Engineer'): 'entry',
                 ('job', 'Management Analyst'): 'any',
                 ('volunteer', 'Lead Volunteer'): None}
        for (kind, title), expected in cases.items():
            self.assertEqual(matching.level({'type': kind, 'title': title}), expected, title)

    def test_places(self):
        self.assertEqual(matching.place('San Diego, CA, USA'), ('us', 'san diego', 'CA'))
        self.assertEqual(matching.place('Austin, Texas'), ('us', 'austin', 'TX'))
        self.assertEqual(matching.place('Accra, Ghana'), ('ghana', 'accra', None))
        self.assertEqual(matching.place('London, UK'), ('united kingdom', 'london', None))
        self.assertEqual(matching.place('Somewhere'), (None, None, None))
        # A country inside a segment, not after a comma.
        self.assertEqual(matching.place('Santiago de Chile '), ('chile', None, None))
        self.assertEqual(matching.place('Lagos Nigeria'), ('nigeria', None, None))
        self.assertEqual(matching.place('Seoul, Republic of Korea'), ('korea', 'seoul', None))
        self.assertEqual(matching.place(''), (None, None, None))


class SharedCasesTest(unittest.TestCase):
    """tests/matching_cases.json: the SQL function is checked against the same file."""

    def test_online_and_worldwide_listings_reach_alumni_abroad(self):
        ghana = matching.place('Accra, Ghana')
        for where in ['Online', 'Virtual', 'Worldwide', 'Remote (global)', 'Anywhere', '']:
            self.assertTrue(matching.location_ok(ghana, {'location': where}), where)
        for where in ['Online (US only)', 'Remote - United States', 'Virtual, USA',
                      'Austin, TX', 'Toronto, Canada']:
            self.assertFalse(matching.location_ok(ghana, {'location': where}), where)
        self.assertFalse(matching.location_ok(ghana, {'location': 'Online', 'source': 'usajobs'}))
        self.assertTrue(matching.location_ok(matching.place('Austin, USA'), {'location': 'Online'}))

    def test_language_rule(self):
        def alum(text):
            return {'raw_answers': {'languages': text}}
        portuguese = {'languages': ['Portuguese']}
        both = {'languages': ['Spanish', 'English']}
        self.assertFalse(matching.language_ok(alum('Arabic (Darija), French, English'), portuguese))
        # Every required language: English alone isn't enough for a Spanish-and-English role.
        self.assertFalse(matching.language_ok(alum('Arabic (Darija), French, English'), both))
        self.assertTrue(matching.language_ok(alum('Español, English'), both))         # alias
        self.assertFalse(matching.language_ok(alum('English, Igbo'),
                                              {'languages': ['Turkish', 'English']}))
        self.assertTrue(matching.language_ok(alum('Greek, English'),
                                             {'languages': ['Greek Modern', 'English']}))
        self.assertTrue(matching.language_ok(alum('Mandarin'), {'languages': ['Chinese']}))
        self.assertFalse(matching.language_ok(alum('English'), {'languages': ['French', 'Susu']}))
        self.assertTrue(matching.language_ok(alum(''), portuguese))                   # blank alum
        self.assertTrue(matching.language_ok({}, portuguese))
        self.assertTrue(matching.language_ok(alum('English'), {'languages': []}))     # blank listing
        self.assertTrue(matching.language_ok(alum('English'), {}))

    def test_language_and_location_together(self):
        """Online: anyone who shares a language. Onsite: only alumni living there who share one."""
        kenya = {'raw_answers': {'languages': 'English, Swahili', 'current_location': 'Nairobi, Kenya'}}
        ghana = {'raw_answers': {'languages': 'English, Twi', 'current_location': 'Accra, Ghana'}}
        online_en = {'location': 'Online', 'languages': ['English']}
        online_pt = {'location': 'Online', 'languages': ['Portuguese']}
        onsite_ke = {'location': 'Nairobi, Kenya', 'languages': ['English']}
        def ok(a, o):
            return (matching.location_ok(matching.place(a['raw_answers']['current_location']), o)
                    and matching.language_ok(a, o))
        self.assertTrue(ok(kenya, online_en) and ok(ghana, online_en))
        self.assertFalse(ok(kenya, online_pt) or ok(ghana, online_pt))
        self.assertTrue(ok(kenya, onsite_ke))
        self.assertFalse(ok(ghana, onsite_ke))

    def test_same_listing_twice_appears_once(self):
        alum = {**ALUM, 'raw_answers': {'current_location': 'Austin, USA'}}
        twin = dict(type='internship', date_posted=TODAY, organization='Acme', location='Austin, TX')
        opps = [opp('Data Intern', 'simplify', ['Data Analysis'], id='b', **twin),
                opp('Data  intern', 'company_boards', ['Data Analysis', 'AI/Machine Learning'],
                    id='a', **twin),
                opp('Data Intern', 'simplify', ['Data Analysis'], id='c',
                    **{**twin, 'location': 'Dallas, TX'})]
        got = rank(alum, opps, TODAY)
        # One Austin row, the better-scoring one; the Dallas role is a different listing.
        self.assertEqual([(o['id'], o['location']) for o in got],
                         [('a', 'Austin, TX'), ('c', 'Dallas, TX')])

    def test_ties_follow_input_order(self):
        """Equal rows keep their input order (created_at desc, id in SQL), run after run."""
        opps = [opp(f'Role {i}', 'unv', ['Data Analysis'], id=str(i), type='volunteer',
                    location='Online') for i in range(8)]
        first = [o['id'] for o in rank(ALUM, opps, TODAY)]
        self.assertEqual(first, ['0', '1', '2', '3', '4'])
        self.assertEqual(first, [o['id'] for o in rank(ALUM, opps, TODAY)])

    def test_matches_expected(self):
        cases = json.loads(CASES_PATH.read_text())
        got = case_results(cases, TODAY)
        for name in cases['alumni']:
            self.assertEqual(got[name], cases['expected'][name], name)


class RulesFileTest(unittest.TestCase):
    def test_generic_tags_are_real_labels(self):
        taxonomy = json.loads((HERE.parent / 'data/taxonomy.json').read_text())
        labels = {t for c in ('interests', 'skills', 'industry')
                  for t in taxonomy['categories'][c]['tags']}
        self.assertEqual(GENERIC_TAGS - labels, set())

    def test_sql_file_is_generated_from_the_rules(self):
        self.assertEqual(matching.SQL_PATH.read_text(encoding='utf-8'), matching.render_sql(),
                         'Run: python3 -m alumni_tagger.matching --write-sql')


if __name__ == '__main__':
    if '--update' in sys.argv:
        data = json.loads(CASES_PATH.read_text())
        data['expected'] = case_results(data, TODAY)
        CASES_PATH.write_text(json.dumps(data, indent=1, ensure_ascii=False) + '\n')
        print(json.dumps(data['expected'], indent=1))
    else:
        unittest.main()
