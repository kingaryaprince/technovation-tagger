"""Import ORISE research internships and fellowships from Zintellect (www.zintellect.com), the
catalog ORISE uses for U.S. government agencies (DOE, DoD, EPA, CDC, FDA...). No key or account
is needed.

Run:  python3 -m alumni_tagger.orise --dry-run      (preview, no writes)
      python3 -m alumni_tagger.orise --limit 20     (add at most 20 new opportunities)
      python3 -m alumni_tagger.orise                (add every open, suitable opportunity)
Options: --status active   skip admin review
         --no-details      skip each opportunity's own page (faster, shorter descriptions,
                           and no check of the degree level)

The catalog page reads its table from one form POST, used here the same way:
  POST /Catalog/Index_DataTableResult   draw, start, length   -> every open opportunity
and each opportunity has its own page, /Opportunity/Details/<reference code>, read for the
description, qualifications, stipend, citizenship, degree level and fields of study. Contact
names and emails on those pages are never saved. It waits between requests to be polite.

Only opportunities that fit alumni are kept: postdoctoral, faculty and other senior research
appointments are left out by title, and (when pages are read) ones open only to people with a
doctorate. Internships, summer programs and student or scholar programs are type 'internship';
the rest (fellowships for recent graduates, research participation) are type 'job'.

Matching rules for this source (data/matching_rules.json): it's US-only (us_only_sources), since
the appointments are in the US and most need U.S. citizenship, and it's a deadline source
(deadline_sources): ORISE posts programs months ahead, so a listing stays in digests until its
application deadline instead of dropping out 30 days after it was posted.

Rows are matched on (source='orise', source_id=the reference code). New rows are inserted with
--status (default pending) and empty tags, so the hourly autotag workflow tags them. Existing
rows keep their status and tags; their text and deadline are refreshed. Opportunities no longer
in the catalog, or past their deadline, are set to expired.
"""
from __future__ import annotations

import argparse
import html
import json
import re
import time
from datetime import date
from urllib import parse, request

from .clients import ServiceError, SupabaseClient, json_request, settings
from .postings import html_text

BASE = 'https://www.zintellect.com'
CATALOG_URL = BASE + '/Catalog/Index_DataTableResult'
DETAILS_URL = BASE + '/Opportunity/Details/{}'
SOURCE = 'orise'
PER_PAGE = 100
MAX_PAGES = 20             # 2,000 opportunities; the catalog usually has about 500
DELAY = 1.5                # seconds between requests
DESCRIPTION_LIMIT = 3000
USER_AGENT = 'TechnovationAlumniHub-opportunities/1.0 (student nonprofit project)'
STATUSES = ('pending', 'active')
EXPIRED = 'expired'
FIELDS = ['type', 'title', 'organization', 'location', 'remote', 'description', 'url',
          'deadline', 'rolling', 'date_posted', 'missing_fields']
REVIEW_FIELDS = ['title', 'organization', 'description', 'url', 'deadline']
PAGE_SIZE = 1000
BATCH_SIZE = 500

# Appointments that don't fit alumni (mostly students and early-career): left out by title.
SENIOR = re.compile(r'\b(post-?docs?|post-?doctoral|faculty|professors?|sabbatical|'
                    r'visiting (scientist|scholar|researcher)s?|senior)\b', re.I)
# Student programs: saved as internships.
STUDENT = re.compile(r'\b(intern|interns|internships?|summer|students?|scholars?|co-?op|'
                     r'undergraduates?|high school)\b', re.I)
# Degree levels below a doctorate; a degree line naming none of them is doctorate-only.
BELOW_DOCTORATE = re.compile(r"\b(high school|associate|bachelor|master|undergraduate)", re.I)
EMAIL = re.compile(r'[\w.+-]+@[\w-]+\.[\w.-]+')


# ---------- reading the catalog and pages ----------

def day(value):
    """'01-16-2027 12:00:00 AM' or '10-29-2026' -> '2027-01-16'; None if unreadable."""
    m = re.match(r'\s*(\d{1,2})[-/](\d{1,2})[-/](\d{4})', str(value or ''))
    if not m:
        return None
    try:
        return date(int(m.group(3)), int(m.group(1)), int(m.group(2))).isoformat()
    except ValueError:
        return None


def fits(item):
    """False for postdoctoral, faculty and senior appointments."""
    return not SENIOR.search(item.get('title') or '')


def sections(page_html):
    """{label: inner HTML} for the page's labelled rows ('Description', 'Qualifications'...)."""
    found = {}
    parts = re.split(r'<div class="form-group">', page_html or '')
    for part in parts[1:]:
        m = re.search(r'<div class="col-lg-3 form-label">\s*<strong>(.*?)</strong>\s*</div>\s*'
                      r'<div class="col-lg-9">(.*)', part, re.S)
        if m:
            name = html.unescape(re.sub(r'<[^>]+>', '', m.group(1))).strip()
            found.setdefault(name, m.group(2))
    return found


def eligibility(fragment):
    """{'Citizenship': ..., 'Degree': ..., 'Discipline(s)': [...]} from the eligibility list."""
    out = {}
    for name in ('Citizenship', 'Degree'):
        m = re.search(r'<strong>\s*' + name + r':\s*</strong>(.*?)</li>', fragment or '', re.S)
        if m:
            out[name] = html_text(m.group(1)).strip()
    m = re.search(r'<strong>\s*Discipline\(s\):\s*</strong>(.*)', fragment or '', re.S)
    if m:
        names = re.findall(r'<li>\s*<strong>(.*?)</strong>', m.group(1), re.S)
        out['Discipline(s)'] = [html.unescape(n).strip() for n in names if n.strip()]
    return out


def read_page(page_html):
    """The parts of an opportunity's page worth saving. Never the point of contact."""
    parts = sections(page_html)
    text = {k: EMAIL.sub('', html_text(v)).strip() for k, v in parts.items()
            if k not in ('Point of Contact', 'Eligibility Requirements', 'How to Apply')}
    return {'organization': text.get('Organization'),
            'description': text.get('Description'),
            'qualifications': text.get('Qualifications'),
            'location': text.get('Location'),
            'duration': text.get('Duration'),
            'stipend': text.get('Stipend'),
            **eligibility(parts.get('Eligibility Requirements'))}


def doctorate_only(extra):
    degree = extra.get('Degree') or ''
    return bool(degree) and not BELOW_DOCTORATE.search(degree)


def kind(item, extra):
    text = ' '.join([item.get('title') or '', (extra.get('description') or '')[:300]])
    return 'internship' if STUDENT.search(text) else 'job'


def place(item, extra):
    listed = (item.get('location') or '').strip()
    first = (extra.get('location') or '').split('\n')[0].strip()
    return listed or first or None


def describe(item, extra):
    org = extra.get('organization') or 'a U.S. government agency'
    lines = [f"{item.get('title')}. Research appointment with {org}, administered by ORISE "
             '(Oak Ridge Institute for Science and Education).']
    disciplines = extra.get('Discipline(s)') or []
    for name, value in (('Citizenship', extra.get('Citizenship')),
                        ('Degree', extra.get('Degree')),
                        ('Fields', ', '.join(disciplines[:12]) or None),
                        ('Stipend', extra.get('stipend')),
                        ('Location', extra.get('location')),
                        ('Duration', extra.get('duration'))):
        if value:
            lines.append(f'{name}: {value}')
    for name, key in (('Description', 'description'), ('Qualifications', 'qualifications')):
        if extra.get(key):
            lines.append(f'{name}: {extra[key]}')
    text = '\n'.join(lines)
    return text if len(text) <= DESCRIPTION_LIMIT else text[:DESCRIPTION_LIMIT - 1].rstrip() + '…'


def to_row(item, extra):
    code = str(item.get('referenceCode') or '').strip()
    where = place(item, extra)
    row = {
        'source': SOURCE,
        'source_id': code,
        'type': kind(item, extra),
        'title': ' '.join(str(item.get('title') or '').split()),
        'organization': extra.get('organization') or None,
        'location': where,
        'remote': bool(re.search(r'\b(virtual|remote|telework)\b',
                                 ' '.join(filter(None, [where, extra.get('location')])), re.I)),
        'description': describe(item, extra),
        'url': DETAILS_URL.format(parse.quote(code)),
        'deadline': day(item.get('expirationDate')),
        'rolling': False,
        'date_posted': day(item.get('posted')),
    }
    row['missing_fields'] = [f for f in REVIEW_FIELDS if not row.get(f)]
    return row


# ---------- fetching ----------

class Site:
    def __init__(self, sleep=time.sleep, opener=None):
        self.sleep = sleep
        self.open = opener or request.urlopen
        self.calls = 0

    def call(self, url, form=None, tries=3):
        """JSON for a form POST, page HTML for a GET."""
        for attempt in range(tries):
            if self.calls:
                self.sleep(DELAY)
            self.calls += 1
            headers = {'User-Agent': USER_AGENT}
            data = None
            if form is not None:
                data = parse.urlencode(form).encode()
                headers.update({'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8',
                                'X-Requested-With': 'XMLHttpRequest', 'Accept': 'application/json'})
            try:
                with self.open(request.Request(url, data=data, headers=headers), timeout=60) as response:
                    body = response.read().decode('utf-8', 'replace')
                return json.loads(body) if form is not None else body
            except Exception as exc:    # network, HTTP or unreadable answer
                if attempt == tries - 1:
                    raise ServiceError('Zintellect', getattr(exc, 'code', None)) from None
                self.sleep(5 * (attempt + 1))
        return None


def catalog_form(start, length=PER_PAGE):
    """What the catalog page's own table sends (no filters: every open opportunity)."""
    return {'draw': 1 + start // length, 'start': start, 'length': length,
            'order[0][column]': 0, 'order[0][dir]': 'asc',
            'IsCatalogSortedByElasticSearchScore': 'False'}


def fetch_results(site):
    """Every open opportunity. complete=False if not every page could be read, so a partial
    result never expires opportunities that are still open."""
    items, total = [], 0
    for page in range(MAX_PAGES):
        answer = site.call(CATALOG_URL, catalog_form(page * PER_PAGE)) or {}
        found = answer.get('data') or []
        total = answer.get('recordsTotal') or total
        items.extend(found)
        if not found or len(items) >= total:
            break
    seen, unique = set(), []
    for item in items:
        code = str(item.get('referenceCode') or '').strip()
        if code and code not in seen:
            seen.add(code)
            unique.append(item)
    complete = bool(total) and len(items) >= total
    return unique, total, complete


def page_of(site, code):
    """An opportunity's page read into fields, or {} if the site keeps failing."""
    try:
        return read_page(site.call(DETAILS_URL.format(parse.quote(code))))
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
    if field == 'missing_fields':
        return sorted(old or []) == sorted(new)
    return old == new


def changes(rows, existing, today, complete, limit=None, listed=None):
    """New rows, changed rows and ids to expire. `listed` is every reference code the catalog
    still lists (defaults to the rows' codes); only codes missing from it count as gone."""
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


def run(limit=None, status='pending', dry_run=False, details=True, today=None, site=None, db=None):
    today = today or date.today()
    site = site or Site()
    items, total, complete = fetch_results(site)
    suitable = [i for i in items if fits(i)]
    open_items = [i for i in suitable if (day(i.get('expirationDate')) or '9999') >= today.isoformat()]
    print(f'ORISE (Zintellect): {total} opportunities listed, read {len(items)}; '
          f'{len(items) - len(suitable)} postdoctoral/faculty/senior left out; '
          f'{len(suitable) - len(open_items)} past their deadline')
    db = db or SupabaseClient(settings())
    existing = existing_rows(db)
    plain = [to_row(i, {}) for i in open_items]
    new_order = [r['source_id'] for r in plain if r['source_id'] not in existing]
    if dry_run:
        new_order = new_order[:5]       # a preview only opens the pages it prints
    new_ids = set(new_order)
    rows, failed, doctorate, added = [], 0, 0, 0
    for item, row in zip(open_items, plain):
        code = row['source_id']
        if code in new_ids:
            if limit is not None and added >= limit:
                continue
            if details:
                extra = page_of(site, code)
                if not extra:
                    failed += 1         # keep the short text; the row is still added
                elif doctorate_only(extra):
                    doctorate += 1
                    continue
                else:
                    row = to_row(item, extra)
            added += 1
        elif code in existing:
            old = existing[code]        # keep the text, type and place read the first time
            row = {**row, **{f: old.get(f) for f in ('description', 'organization', 'type',
                                                     'location', 'remote') if old.get(f)}}
            row['missing_fields'] = [f for f in REVIEW_FIELDS if not row.get(f)]
        else:
            continue                    # new, but beyond this preview
        rows.append(row)
    new, changed, expire = changes(rows, existing, today, complete,
                                   listed={str(i.get('referenceCode') or '').strip() for i in items})
    print(f'To add: {len(new)} (status {status}); to update: {len(changed)}; to expire: {len(expire)}')
    if doctorate:
        print(f'{doctorate} left out because they need a doctorate.')
    if not complete:
        print('Not every catalog page was read, so nothing is expired for being missing.')
    if failed:
        print(f'{failed} opportunity page(s) could not be read; those rows use a short text.')
    if dry_run:
        for row in new[:5]:
            print(f"  {row['type']} | {row['organization']} | {row['title']} | "
                  f"{row['location'] or '-'} | closes {row['deadline']} | {row['url']}")
        print('Dry run: nothing written.')
        return 0
    write(db, new, changed, expire, status)
    print('Done.')
    return 0


def main():
    parser = argparse.ArgumentParser(description='Import ORISE opportunities from Zintellect.')
    parser.add_argument('--limit', type=int, default=None, help='Most new opportunities to add this run')
    parser.add_argument('--status', choices=STATUSES, default='pending',
                        help='Status for newly added rows (default pending)')
    parser.add_argument('--no-details', action='store_true',
                        help="Don't read each new opportunity's page (faster, shorter descriptions)")
    parser.add_argument('--dry-run', action='store_true', help='Preview without writing')
    args = parser.parse_args()
    try:
        raise SystemExit(run(args.limit, args.status, args.dry_run, not args.no_details))
    except (ServiceError, ValueError) as exc:
        raise SystemExit(f'Stopped: {exc}')


if __name__ == '__main__':
    main()
