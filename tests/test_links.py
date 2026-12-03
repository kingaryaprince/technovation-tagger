import unittest
from unittest import mock
from urllib import error

from alumni_tagger import links
from alumni_tagger.clients import ServiceError


def opener(status=200, final=None, body='<h1>Data Intern</h1><p>Apply now</p>', exc=None):
    def open_(url):
        if exc:
            raise exc
        return status, final or url, body
    return open_


class CheckTest(unittest.TestCase):
    URL = 'https://careers.example.com/jobs/123'

    def test_live_page(self):
        self.assertEqual(links.check(self.URL, opener=opener()), 'ok')

    def test_gone_by_status_page_text_or_redirect(self):
        gone = error.HTTPError(self.URL, 404, 'Not Found', {}, None)
        self.assertEqual(links.check(self.URL, opener=opener(exc=gone)), 'gone')
        self.assertEqual(links.check(self.URL, opener=opener(
            body='<p>Sorry, this job is no longer available.</p>')), 'gone')
        self.assertEqual(links.check(self.URL, opener=opener(
            final='https://careers.example.com/jobs?error=true')), 'gone')

    def test_blocked_or_down_is_unknown_not_gone(self):
        for exc in (error.HTTPError(self.URL, 403, 'Forbidden', {}, None),
                    error.HTTPError(self.URL, 503, 'Busy', {}, None),
                    error.URLError('timed out'), TimeoutError()):
            self.assertEqual(links.check(self.URL, opener=opener(exc=exc)), 'unknown')

    def test_not_a_web_link(self):
        self.assertEqual(links.check('mailto:jobs@example.com', opener=opener()), 'gone')

    def test_hiring_sites_use_their_api(self):
        url = 'https://boards.greenhouse.io/acme/jobs/42'
        def missing(api, site):
            raise ServiceError('Greenhouse', 404)
        self.assertEqual(links.check(url, get=missing, opener=None), 'gone')
        self.assertEqual(links.check(url, get=lambda api, site: {'content': 'x'}, opener=None), 'ok')
        ashby = 'https://jobs.ashbyhq.com/acme/abc-123'
        self.assertEqual(links.check(ashby, get=lambda a, s: {'jobs': [{'id': 'abc-123'}]}), 'ok')
        self.assertEqual(links.check(ashby, get=lambda a, s: {'jobs': [{'id': 'other'}]}), 'gone')


class KeepLiveTest(unittest.TestCase):
    def test_skips_gone_and_expires_only_when_asked(self):
        opps = [{'opportunity_id': i, 'url': f'https://x/{i}'} for i in range(6)]
        results = {'https://x/1': 'gone', 'https://x/3': 'unknown'}
        db = mock.Mock(url='https://db', headers={})
        with mock.patch.object(links, 'json_request') as req:
            live = links.keep_live(db, opps, 3, expire=True,
                                   checker=lambda u: results.get(u, 'ok'))
        self.assertEqual([o['opportunity_id'] for o in live], [0, 2, 3])
        expired = [c for c in req.call_args_list if c.args[2].get('status') == 'expired']
        self.assertEqual(len(expired), 1)
        self.assertIn('id=eq.1', expired[0].args[0])
        with mock.patch.object(links, 'json_request') as req:
            links.keep_live(db, opps, 3, expire=False, checker=lambda u: results.get(u, 'ok'))
        self.assertFalse(any(c.args[2].get('status') for c in req.call_args_list))


if __name__ == '__main__':
    unittest.main()
