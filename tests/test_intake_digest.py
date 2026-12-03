"""Per-profile sending, replay protection and failure handling without network access."""
import unittest
from unittest import mock
from alumni_tagger import intake_digest as job
from tests.test_send_digest import FakeMailer, opp as sample_opp, CONFIG

def opp(n):
    value = sample_opp(n)
    value["deadline"] = value["deadline"].isoformat()
    return value

ID = '11111111-1111-4111-8111-111111111111'
ROW = {'id': ID, 'revision': 2, 'tagging_status': 'completed',
       'email': 'test@example.invalid', 'full_name': 'Test'}


class IntakeTests(unittest.TestCase):
    def setUp(self):
        self.db = mock.Mock(url='https://x.supabase.co', headers={})
        self.db.select.return_value = []
        self.db.rpc.side_effect = lambda name, _: [opp(1)] if name == 'top_opportunities_for_alum' else True
        self.patches = [mock.patch.object(job, 'settings', return_value=CONFIG),
                        mock.patch.object(job, 'profile', return_value=dict(ROW)),
                        mock.patch.object(job.sd, 'load_deliveries', return_value=[]),
                        mock.patch.object(job.sd, 'load_unsubscribed', return_value=set()),
                        mock.patch.object(job.sd, 'inbox_unsubscribes', return_value=set()),
                        mock.patch.object(job.sd, 'record_delivery'),
                        mock.patch.object(job, 'mark_attempt')]
        self.mocks = [p.start() for p in self.patches]
        self.addCleanup(lambda: [p.stop() for p in self.patches])
        self.addCleanup(setattr, job.digest, 'UNSUBSCRIBE_EMAIL', '')
        self.mail = FakeMailer()

    def run_job(self, mode='send', **kw):
        kw.setdefault('link_checker', lambda url: 'ok')
        return job.run(ID, mode, db=self.db, mailer=self.mail, **kw)

    def test_preview_never_sends_or_reserves(self):
        self.assertEqual(self.run_job('preview')['status'], 'ready')
        self.assertEqual(self.mail.sent, [])
        self.assertFalse(any(c.args[0] == 'reserve_intake_digest' for c in self.db.rpc.call_args_list))

    def test_send_targets_one_profile_and_records(self):
        self.assertEqual(self.run_job()['status'], 'sent')
        self.assertEqual([m['To'] for m in self.mail.sent], [ROW['email']])
        self.db.rpc.assert_any_call('reserve_intake_digest', {'p_id': ID, 'p_revision': 2,
                                   'p_message_id': self.mail.sent[0]['Message-ID']})
        self.mocks[-2].assert_called_once()
        self.mocks[-1].assert_called_once_with(self.db, ID, 'sent')

    def test_delivery_replay_never_emails(self):
        self.mocks[2].return_value = [{'response_id': ID}]
        self.assertEqual(self.run_job()['status'], 'already_sent')
        self.assertEqual(self.mail.sent, [])

    def test_ambiguous_attempt_stops_without_sending(self):
        self.db.select.return_value = [{'status': 'sending'}]
        with self.assertRaises(ValueError): self.run_job()
        self.assertEqual(self.mail.sent, [])

    def test_unsubscribe_skips_and_no_matches_sends_confirmation(self):
        self.mocks[3].return_value = {ROW['email']}
        self.assertEqual(self.run_job()['status'], 'unsubscribed')
        self.mocks[3].return_value = set()
        self.db.rpc.side_effect = lambda name, _: [] if name == 'top_opportunities_for_alum' else True
        self.assertEqual(self.run_job()['status'], 'sent')
        self.assertEqual(len(self.mail.sent), 1)
        self.assertIn('profile is ready', self.mail.sent[0]['Subject'])
        self.assertIn("don't have matching opportunities", self.mail.sent[0].get_body(('plain',)).get_content())

    def test_reservation_race_or_stale_revision_does_not_send(self):
        self.db.rpc.side_effect = lambda name, _: [opp(1)] if name == 'top_opportunities_for_alum' else False
        self.assertEqual(self.run_job()['status'], 'not_reserved')
        self.assertEqual(self.mail.sent, [])

    def test_test_email_does_not_record_or_reserve(self):
        self.assertEqual(self.run_job('test', test_to='tester@example.invalid')['status'], 'test_sent')
        self.assertEqual(self.mail.sent[0]['To'], 'tester@example.invalid')
        self.mocks[-2].assert_not_called()
        self.mocks[-1].assert_not_called()

    def test_smtp_failure_is_not_blindly_retried(self):
        self.mail.send = mock.Mock(side_effect=OSError('private SMTP response'))
        with self.assertRaisesRegex(RuntimeError, 'manual review'): self.run_job()
        self.mocks[-1].assert_called_once_with(self.db, ID, 'review_required', 'OSError')

    def test_unfinished_tagging_cannot_send(self):
        self.mocks[1].return_value = {**ROW, 'tagging_status': 'processing'}
        with mock.patch.object(job, 'run_once', return_value={'completed': 0}) as worker:
            with self.assertRaises(ValueError): self.run_job(api=mock.Mock())
            self.assertEqual(worker.call_args.kwargs['response_id'], ID)
        self.assertEqual(self.mail.sent, [])

    def test_invalid_input_stops_before_database(self):
        with self.assertRaises(ValueError): job.run('x&email=not.is.null', db=self.db)
        with self.assertRaises(ValueError): self.run_job(test_to='tester@example.invalid')
