"""Check opportunity links, so digests never send a job that's gone.

check(url) answers 'ok', 'gone' or 'unknown':
  * Links on Workday, Greenhouse, Ashby, Lever and SmartRecruiters are checked through the
    site's public job API (the same one alumni_tagger.postings reads): a 404/410 there, or an
    Ashby board that no longer lists the job, is 'gone'.
  * Other links are opened like a browser would: 404/410 is 'gone', and so is a page that says
    the job is no longer available. Being blocked, timing out or a server error is 'unknown':
    the listing stays, and it's checked again later.

keep_live(db, opportunities, n) is used right before a digest is built: it walks the ranked
matches, drops gone ones (and, when sending, marks them expired) and returns the first n live
ones. The weekly sweep checks everything still open:

    python3 -m alumni_tagger.links --dry-run          (report only)
    python3 -m alumni_tagger.links --limit 400        (check 400, expire the gone ones)

Needs sql/017_matching_v3.sql for the link_status and link_checked_at columns.
"""
import argparse
import re
import socket
from datetime import datetime, timezone
from urllib import error, parse, request

from . import postings
from .clients import ServiceError, json_request

GONE_STATUS = {404, 410}
TIMEOUT = 15
MAX_BYTES = 300_000
USER_AGENT = ('Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 '
              '(KHTML, like Gecko) Chrome/124.0 Safari/537.36')
# Phrases a careers page shows instead of the job. Kept specific: a footer saying "page not
# found" on some other page would make a live job look gone.
GONE_PHRASES = re.compile(
    r"(this (job|position|posting|role|opportunity) (is )?no longer (available|open|accepting)"
    r"|(job|position|posting) (has been )?(filled|closed|removed|expired)"
    r"|no longer accepting applications"
    r"|the job you('| a)re looking for (is no longer|no longer exists|could not be found)"
    r"|(job|posting|position) (was )?not found"
    r"|this job (has )?expired"
    r"|sorry, this (job|position) (is )?(closed|unavailable|no longer))",
    re.IGNORECASE)
GONE_URL = re.compile(r'[?&]error=true\b|/(404|not-?found|job-?not-?found|expired)(/|$|\?)',
                      re.IGNORECASE)


def _ats(url, get):
    found = postings.posting_api(url)
    if not found:
        return None
    site, api, read = found
    try:
        data = get(api, site) or {}
    except ServiceError as exc:
        return 'gone' if exc.status in GONE_STATUS else 'unknown'
    if site == 'ashby':
        # Ashby's API is the whole board; the job missing from it means it's gone.
        job_id = postings._parts(url)[1][1]
        jobs = data.get('jobs') if isinstance(data, dict) else None
        if not isinstance(jobs, list):
            return 'unknown'
        return 'ok' if any(isinstance(j, dict) and j.get('id') == job_id for j in jobs) else 'gone'
    return 'ok'


def _open(url):
    req = request.Request(url, headers={'User-Agent': USER_AGENT,
                                        'Accept': 'text/html,application/xhtml+xml,*/*'})
    with request.urlopen(req, timeout=TIMEOUT) as resp:
        return resp.status, resp.geturl(), resp.read(MAX_BYTES).decode('utf-8', 'replace')


def check(url, get=None, opener=_open):
    """'ok', 'gone' or 'unknown' for one link."""
    url = (url or '').strip()
    parts = parse.urlsplit(url)
    if parts.scheme not in ('http', 'https') or not parts.netloc:
        return 'gone'
    found = _ats(url, get or postings.PoliteGetter())
    if found:
        return found
    try:
        status, final, body = opener(url)
    except error.HTTPError as exc:
        return 'gone' if exc.code in GONE_STATUS else 'unknown'
    except (error.URLError, socket.timeout, TimeoutError, ConnectionError, ValueError):
        return 'unknown'
    if status in GONE_STATUS:
        return 'gone'
    if final != url and GONE_URL.search(final or ''):
        return 'gone'
    text = re.sub(r'<[^>]+>', ' ', body or '')
    if GONE_PHRASES.search(text):
        return 'gone'
    return 'ok'


def record(db, opp_id, result, expire):
    """Save the result. A gone link expires the listing when `expire` is on."""
    if not db or not opp_id:
        return
    fields = {'link_status': result, 'link_checked_at': datetime.now(timezone.utc).isoformat()}
    if result == 'gone' and expire:
        fields['status'] = 'expired'
    url = db.url + '/rest/v1/opportunities?id=eq.' + parse.quote(str(opp_id))
    headers = {**db.headers, 'Prefer': 'return=minimal'}
    try:
        json_request(url, headers, fields, method='PATCH', service='Supabase')
    except ServiceError:
        # Before sql/017 there are no link columns; still expire the gone listing.
        if result == 'gone' and expire:
            json_request(url, headers, {'status': 'expired'}, method='PATCH', service='Supabase')


def keep_live(db, opportunities, n, expire=False, checker=check, cache=None):
    """The first n opportunities whose links aren't gone, checking in order."""
    cache = {} if cache is None else cache
    live = []
    for opp in opportunities:
        if len(live) >= n:
            break
        url = opp.get('url') or ''
        if url not in cache:
            cache[url] = checker(url)
            record(db, opp.get('opportunity_id') or opp.get('id'), cache[url], expire)
        if cache[url] != 'gone':
            live.append(opp)
    return live


def sweep(db, limit, dry_run=False, checker=check):
    """Check open listings, least recently checked first. Returns {'ok': n, 'gone': n, ...}."""
    rows = db.select('opportunities?select=id,url,title,organization'
                     '&status=neq.expired&url=not.is.null'
                     '&order=link_checked_at.asc.nullsfirst,created_at.desc'
                     f'&limit={int(limit)}') or []
    counts = {'ok': 0, 'gone': 0, 'unknown': 0}
    for i, row in enumerate(rows, 1):
        result = checker(row['url'])
        counts[result] += 1
        if result == 'gone':
            print(f"  gone: {row.get('organization') or '?'} | {row.get('title') or '?'}")
        if not dry_run:
            record(db, row['id'], result, expire=True)
        if i % 50 == 0:
            print(f'  checked {i}/{len(rows)}', flush=True)
    return counts


def main():
    from .clients import SupabaseClient, settings
    parser = argparse.ArgumentParser(description='Check opportunity links and expire gone ones')
    parser.add_argument('--limit', type=int, default=400, help='Most links to check (default 400)')
    parser.add_argument('--dry-run', action='store_true', help='Report only; change nothing')
    args = parser.parse_args()
    counts = sweep(SupabaseClient(settings()), args.limit, args.dry_run)
    print(f"Links ok: {counts['ok']}; gone: {counts['gone']}"
          f"{' (would be expired)' if args.dry_run else ' (expired)'}; "
          f"couldn't tell: {counts['unknown']} (checked again next time).")


if __name__ == '__main__':
    main()
