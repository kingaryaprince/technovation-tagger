"""Import UN Volunteers assignments (app.unv.org), online and onsite, into the Supabase
opportunities table. No key or account is needed.

Run:  python3 -m alumni_tagger.unv --dry-run      (preview, no writes)
      python3 -m alumni_tagger.unv --limit 20     (add at most 20 new assignments)
      python3 -m alumni_tagger.unv                (add every open assignment)
Options: --status active   skip admin review
         --online-only     leave out onsite assignments
         --no-details      skip each assignment's own details (faster, shorter descriptions)
         --refresh-languages  re-read saved assignments' details to update their required
                              languages (one request each, about 5 minutes for 200)

Both kinds help alumni outside the US, who have few other sources:
  * Online volunteering: remote, task-based, open to anyone 18+ in any country; unpaid, with a
    certificate of appreciation. Saved with location 'Online', so it reaches alumni everywhere.
  * Onsite UN Volunteer assignments: in person at a duty station, usually full-time for months.
    Saved with location '<duty station>, <country>', so the matching sends them to alumni
    living in that country. National assignments are for nationals or residents of that
    country; international ones are for volunteers from elsewhere. The description says which.

The UNV site reads its listings from two JSON requests, used here the same way:
  POST /api/doa/doa/SearchDoaAsyncByAzureCognitive  {"take": n, "skip": k}   every open assignment
  GET  /api/doa/doa/<id>                                                       one assignment's text
It waits between requests to be polite.

Rows are matched on (source='unv', source_id=the assignment id) and saved as type 'volunteer'.
New rows are inserted with --status (default pending) and empty tags, so the hourly autotag
workflow tags them. Existing rows keep their status and tags; their text and deadline are
refreshed. `languages` holds only the languages an assignment requires (the site marks each
one required or not); matching sends it only to alumni who speak all of them. Assignments no longer listed, or past their deadline, are set to expired.
"""
from __future__ import annotations

import argparse
import json
import time
from datetime import date
from urllib import parse, request

from .clients import ServiceError, SupabaseClient, json_request, settings
from .postings import html_text

API = 'https://app.unv.org/api/doa/doa/'
SEARCH_URL = API + 'SearchDoaAsyncByAzureCognitive'
DETAILS_URL = API + '{}'
PAGE_URL = 'https://app.unv.org/opportunities/{}'
SOURCE = 'unv'
TYPE = 'volunteer'
LOCATION = 'Online'
PER_PAGE = 100
MAX_PAGES = 20             # 2,000 assignments; there are usually a few hundred, onsite included
DELAY = 1.5                # seconds between requests
DESCRIPTION_LIMIT = 3000
USER_AGENT = 'TechnovationAlumniHub-opportunities/1.0 (student nonprofit project)'
STATUSES = ('pending', 'active')
EXPIRED = 'expired'
FIELDS = ['type', 'title', 'organization', 'location', 'remote', 'description', 'url',
          'deadline', 'rolling', 'date_posted', 'languages', 'missing_fields']
REVIEW_FIELDS = ['title', 'organization', 'location', 'description', 'url', 'deadline']
PAGE_SIZE = 1000
BATCH_SIZE = 500


# ---------- reading the JSON ----------

def label(value):
    """The site's coded values look like {"value": {...}, "label": "Philippines"}; '-' means none."""
    text = (value or {}).get('label') if isinstance(value, dict) else None
    return text if text and text.strip() not in ('', '-') else None


def day(value):
    """'2026-12-17T00:00:00Z' -> '2026-12-17'; None if missing or unreadable."""
    text = str(value or '')[:10]
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError:
        return None


def languages(details, required=True):
    """The languages the assignment requires (required=False: the ones it only lists as useful).
    Matching sends a listing only to alumni who speak every required language."""
    names = []
    for entry in details.get('languages') or []:
        if not isinstance(entry, dict) or (entry.get('isRequired') is not False) != required:
            continue
        name = label(entry.get('language'))
        if name and name not in names:
            names.append(name)
    return names


def duty_station(item):
    for station in item.get('dutyStations') or []:
        name = label(station) if isinstance(station, dict) else None
        if name:
            return name
    return None


def location(item):
    if is_online(item):
        return LOCATION
    place = ', '.join(p for p in (duty_station(item), label(item.get('country'))) if p)
    return place or None


def kind(item):
    """One sentence on what the assignment is and who can take it."""
    org = ((item.get('hostEntity') or {}).get('name') or 'a UN partner').strip()
    if is_online(item):
        return (f'UN Online Volunteering assignment for {org}: remote and unpaid, open to '
                'volunteers in any country; volunteers receive a certificate of appreciation.')
    country = label(item.get('country')) or 'the host country'
    who = {'National': f'for nationals or residents of {country}',
           'International': f'for volunteers from outside {country}'}.get(
        label(item.get('volunteerType')), 'see the listing for eligibility')
    return (f'In-person UN Volunteer assignment with {org} in {location(item) or country} '
            f'({label(item.get("volunteerType")) or "UN"} UN Volunteer, {who}). UN Volunteers '
            'receive a monthly living allowance.')


def describe(item, details):
    lines = [f"{item.get('name')}. {kind(item)}"]
    weeks = round(details['duration'] / 7) if isinstance(details.get('duration'), int) else None
    facts = [('Time', label(item.get('hoursWeek')) or label(details.get('hoursWeek'))
                       or label(item.get('workArrangement'))),
             ('Duration', f'{weeks} weeks' if weeks else None),
             ('Country it supports' if is_online(item) else 'Country', label(item.get('country'))),
             ('Languages', ', '.join(languages(details)) or None),
             ('Also useful', ', '.join(languages(details, required=False)) or None),
             ('Goal', label(item.get('sdgType')))]
    for name, value in facts:
        if value:
            lines.append(f'{name}: {value}')
    for name, key in (('Context', 'context'), ('Task', 'taskDescription'),
                      ('Skills and experience', 'requiredSkillExperience')):
        text = html_text(details.get(key) or '')
        if text:
            lines.append(f'{name}: {text}')
    text = '\n'.join(lines)
    return text if len(text) <= DESCRIPTION_LIMIT else text[:DESCRIPTION_LIMIT - 1].rstrip() + '…'


def to_row(item, details):
    source_id = str(item['id'])
    row = {
        'source': SOURCE,
        'source_id': source_id,
        'type': TYPE,
        'title': ' '.join(str(item.get('name') or '').split()),
        'organization': ' '.join(str((item.get('hostEntity') or {}).get('name') or '').split()) or None,
        'location': location(item),
        'remote': is_online(item),
        'description': describe(item, details),
        'url': PAGE_URL.format(source_id),
        'deadline': day(item.get('sourcingEndDate')),
        'rolling': False,
        'date_posted': day(item.get('publishDate')),
        # The matching sends a listing only to alumni who speak all of these (empty: anyone).
        'languages': languages(details),
    }
    row['missing_fields'] = [f for f in REVIEW_FIELDS if not row.get(f)]
    return row


def is_online(item):
    return item.get('isOnsite') is False


# ---------- fetching ----------

class Site:
    def __init__(self, sleep=time.sleep, opener=None):
        self.sleep = sleep
        self.open = opener or request.urlopen
        self.calls = 0

    def call(self, url, body=None, tries=3):
        for attempt in range(tries):
            if self.calls:
                self.sleep(DELAY)
            self.calls += 1
            data = json.dumps(body).encode() if body is not None else None
            req = request.Request(url, data=data, method='POST' if body is not None else 'GET',
                                  headers={'User-Agent': USER_AGENT, 'Accept': 'application/json',
                                           'Content-Type': 'application/json', 'lang': 'EN'})
            try:
                with self.open(req, timeout=60) as response:
                    answer = json.loads(response.read().decode('utf-8'))
                if not answer.get('isSuccess'):
                    raise ValueError('the site said the request did not succeed')
                return answer.get('value')
            except Exception as exc:    # network, HTTP or unreadable answer
                if attempt == tries - 1:
                    raise ServiceError('UN Online Volunteering', getattr(exc, 'code', None)) from None
                self.sleep(5 * (attempt + 1))
        return None


def fetch_results(site):
    """Every open assignment, onsite and online. complete=False if not every page could be read,
    so a partial result never expires assignments that are still open."""
    items, total = [], None
    for page in range(MAX_PAGES):
        value = site.call(SEARCH_URL, {'take': PER_PAGE, 'skip': page * PER_PAGE}) or {}
        found = value.get('result') or []
        total = value.get('total', total) or 0
        items.extend(found)
        if not found or len(items) >= total:
            break
    seen, unique = set(), []
    for item in items:
        if item.get('id') is not None and item['id'] not in seen:
            seen.add(item['id'])
            unique.append(item)
    complete = bool(total) and len(unique) >= total
    return unique, total or 0, complete


def details_of(site, item_id):
    """One assignment's details, or {} if the site keeps failing (the row keeps a short text)."""
    try:
        return site.call(DETAILS_URL.format(item_id)) or {}
    except ServiceError:
        return {}


# ---------- database ----------

def existing_rows(db):
    found, offset = {}, 0
    columns = ','.join(['source_id', 'status'] + FIELDS)
    while True:
        page = db.select(f'opportunities?select={columns}&source=eq.{SOURCE}'
                         f'&order=source_id&limit={PAGE_SIZE}&offset={offset}') or []
        found.update((r['source_id'], r) for r in page)
        if len(page) < PAGE_SIZE:
            return found
        offset += PAGE_SIZE


def same(field, old, new):
    if field in ('deadline', 'date_posted'):
        return (str(old)[:10] if old else None) == new
    if field in ('missing_fields', 'languages'):
        return sorted(old or []) == sorted(new or [])
    return old == new


def changes(rows, existing, today, complete, limit=None, listed=None):
    """New rows, changed rows and ids to expire. `listed` is every id the site still lists
    (defaults to the rows' ids); only ids missing from it count as gone."""
    new = [r for r in rows if r['source_id'] not in existing]
    if limit is not None:
        new = new[:limit]
    changed = [r for r in rows if r['source_id'] in existing
               and not all(same(f, existing[r['source_id']].get(f), r[f]) for f in FIELDS)]
    open_ids = set(listed) if listed is not None else {r['source_id'] for r in rows}
    expire = []
    for source_id, old in existing.items():
        if old.get('status') == EXPIRED:
            continue
        gone = complete and source_id not in open_ids
        past = bool(old.get('deadline')) and str(old['deadline'])[:10] < today.isoformat()
        if gone or past:
            expire.append(source_id)
    return new, changed, sorted(expire)


def row_filter(source_ids):
    ids = ','.join('"' + i.replace('"', '') + '"' for i in source_ids)
    return 'source=eq.' + SOURCE + '&source_id=in.(' + parse.quote(ids, safe=',-') + ')'


def write(db, new, changed, expire, status):
    headers = {**db.headers, 'Prefer': 'return=minimal'}
    table = db.url + '/rest/v1/opportunities'
    for i in range(0, len(new), BATCH_SIZE):
        batch = [{**r, 'status': status, 'tags': []} for r in new[i:i + BATCH_SIZE]]
        json_request(table, headers, batch, service='Supabase')
    for row in changed:
        json_request(table + '?' + row_filter([row['source_id']]), headers,
                     {f: row[f] for f in FIELDS}, method='PATCH', service='Supabase')
    for i in range(0, len(expire), 100):
        json_request(table + '?' + row_filter(expire[i:i + 100]), headers,
                     {'status': EXPIRED}, method='PATCH', service='Supabase')


def run(limit=None, status='pending', dry_run=False, details=True, today=None, site=None, db=None,
        online_only=False, refresh_languages=False):
    today = today or date.today()
    site = site or Site()
    items, total, complete = fetch_results(site)
    online = sum(is_online(i) for i in items)
    wanted = [i for i in items if is_online(i) or not online_only]
    open_items = [i for i in wanted if (day(i.get('sourcingEndDate')) or '9999') >= today.isoformat()]
    print(f'UN Volunteers: {total} assignments listed, read {len(items)} '
          f'({online} online, {len(items) - online} onsite'
          f'{", onsite left out" if online_only else ""}); '
          f'{len(wanted) - len(open_items)} past their deadline')
    db = db or SupabaseClient(settings())
    existing = existing_rows(db)
    plain = [to_row(i, {}) for i in open_items]
    new_order = [r['source_id'] for r in plain if r['source_id'] not in existing]
    if limit is not None:
        new_order = new_order[:limit]
    if dry_run:
        new_order = new_order[:5]       # a preview only opens the assignments it prints
    new_ids = set(new_order)
    rows, failed = [], 0
    for item, row in zip(open_items, plain):
        if details and row['source_id'] in new_ids:
            extra = details_of(site, item['id'])
            if extra:
                row = to_row(item, extra)
            else:
                failed += 1             # keep the short text; the row is still added
        elif row['source_id'] in existing:
            old = existing[row['source_id']]   # keep the detailed text saved the first time
            langs = old.get('languages') or row['languages']
            if refresh_languages and not dry_run:
                extra = details_of(site, item['id'])
                if extra:
                    langs = languages(extra)
                else:
                    failed += 1
            row = {**row, 'description': old.get('description') or row['description'],
                   'languages': langs}
        rows.append(row)
    new, changed, expire = changes(rows, existing, today, complete, limit,
                                   listed={str(i['id']) for i in items})
    print(f'To add: {len(new)} (status {status}); to update: {len(changed)}; to expire: {len(expire)}')
    if not complete:
        print('Not every results page was read, so nothing is expired for being missing.')
    if failed:
        print(f"{failed} assignment(s)' details could not be read; those rows use a short text.")
    if dry_run:
        for row in new[:5]:
            print(f"  {row['organization']} | {row['title']} | {row['location']} | "
                  f"closes {row['deadline']} | {row['url']}")
        print('Dry run: nothing written.')
        return 0
    write(db, new, changed, expire, status)
    print('Done.')
    return 0


def main():
    parser = argparse.ArgumentParser(description='Import UN Volunteers assignments.')
    parser.add_argument('--limit', type=int, default=None, help='Most new assignments to add this run')
    parser.add_argument('--status', choices=STATUSES, default='pending',
                        help='Status for newly added rows (default pending)')
    parser.add_argument('--no-details', action='store_true',
                        help="Don't read each new assignment's details (faster, shorter descriptions)")
    parser.add_argument('--online-only', action='store_true', help='Leave out onsite assignments')
    parser.add_argument('--refresh-languages', action='store_true',
                        help="Re-read saved assignments' details to update their required languages")
    parser.add_argument('--dry-run', action='store_true', help='Preview without writing')
    args = parser.parse_args()
    try:
        raise SystemExit(run(args.limit, args.status, args.dry_run, not args.no_details,
                             online_only=args.online_only,
                             refresh_languages=args.refresh_languages))
    except (ServiceError, ValueError) as exc:
        raise SystemExit(f'Stopped: {exc}')


if __name__ == '__main__':
    main()
