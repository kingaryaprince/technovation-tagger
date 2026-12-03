"""Tag one submitted profile and send its first digest. Never scans other alumni."""
import argparse
import json
from datetime import date
from uuid import UUID

from . import digest, links, send_digest as sd
from .clients import OpenAIClient, SupabaseClient, json_request, require, settings
from .worker import run_once


def profile(db, response_id):
    rows = db.select('alumni_intake_responses?select=id,revision,tagging_status,full_name,email,tags'
                     '&id=eq.' + response_id) or []
    if len(rows) != 1:
        raise ValueError('Intake profile not found')
    return rows[0]


def mark_attempt(db, response_id, status, error=None):
    json_request(db.url + '/rest/v1/intake_digest_attempts?response_id=eq.' + response_id,
                 {**db.headers, 'Prefer': 'return=minimal'},
                 {'status': status, 'error_class': error}, method='PATCH', service='Supabase')


def run(response_id, mode='preview', test_to='', db=None, api=None, mailer=None, link_checker=None):
    response_id = str(UUID(response_id))  # reject URLs, filters and malformed inputs
    if mode not in {'preview', 'test', 'send'}:
        raise ValueError('Choose preview, test or send')
    test_emails = sd.clean_emails(test_to)
    if (mode == 'test') != (len(test_emails) == 1):
        raise ValueError('Test mode requires exactly one test inbox; other modes accept none')
    config = settings()
    db = db or SupabaseClient(config)
    row = profile(db, response_id)
    if row['tagging_status'] != 'completed':
        api = api or OpenAIClient(config)
        counts = run_once(db, api, config.get('OPENAI_MODEL') or 'gpt-6-luna', limit=1,
                          response_id=response_id, emit=lambda _: None)
        print(json.dumps({'tagging': counts}))
        row = profile(db, response_id)
    if row['tagging_status'] != 'completed':
        raise ValueError('Tagging is not completed; review the tagging job before sending')
    if sd.load_deliveries(db, {response_id}):
        return {'status': 'already_sent'}
    attempts = db.select('intake_digest_attempts?select=status&response_id=eq.' + response_id) or []
    if attempts:
        if attempts[0]['status'] == 'sent':
            return {'status': 'already_sent'}
        raise ValueError('A prior delivery attempt needs review; not sending another copy')
    if row['email'].strip().lower() in sd.load_unsubscribed(db):
        return {'status': 'unsubscribed'}
    opportunities = digest.load_matches(db, response_id)
    opportunities = links.keep_live(db, opportunities, digest.TOP_N, expire=mode == 'send',
                                    checker=link_checker or links.check)
    if mode == 'preview':
        return {'status': 'ready', 'matches': len(opportunities)}
    require(config, 'DIGEST_FROM_EMAIL', 'DIGEST_EMAIL_PASSWORD')
    sender = config['DIGEST_FROM_EMAIL']
    sd.save_unsubscribed(db, sd.inbox_unsubscribes(sender, config['DIGEST_EMAIL_PASSWORD']))
    if row['email'].strip().lower() in sd.load_unsubscribed(db):
        return {'status': 'unsubscribed'}
    digest.UNSUBSCRIBE_EMAIL = sender
    msg = digest.build_email(row, opportunities, date.today(), sender,
                             to=test_emails[0] if mode == 'test' else None,
                             subject_prefix='[TEST] ' if mode == 'test' else '')
    # Authenticate SMTP before reserving. A refused login cannot have sent mail.
    with mailer or sd.Mailer(sender, config['DIGEST_EMAIL_PASSWORD']) as smtp:
        if mode == 'test':
            smtp.send(msg)
            return {'status': 'test_sent', 'matches': len(opportunities)}
        reserved = db.rpc('reserve_intake_digest', {'p_id': response_id,
                          'p_revision': row['revision'], 'p_message_id': msg['Message-ID']})
        if not reserved:
            return {'status': 'not_reserved'}
        try:
            smtp.send(msg)
            sd.record_delivery(db, row, opportunities, msg['Message-ID'])
            mark_attempt(db, response_id, 'sent')
        except Exception as exc:
            mark_attempt(db, response_id, 'review_required', type(exc).__name__)
            raise RuntimeError('Delivery needs manual review before retrying') from None
    return {'status': 'sent', 'matches': len(opportunities)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--response-id', required=True)
    parser.add_argument('--mode', choices=['preview', 'test', 'send'], default='preview')
    parser.add_argument('--test-to', default='')
    args = parser.parse_args()
    try:
        print(json.dumps(run(args.response_id, args.mode, args.test_to)))
    except Exception as exc:
        # Public Actions logs must not contain answers, addresses, credentials or SMTP responses.
        print(json.dumps({'status': 'failed', 'error_class': type(exc).__name__}))
        raise SystemExit(1) from None


if __name__ == '__main__':
    main()
