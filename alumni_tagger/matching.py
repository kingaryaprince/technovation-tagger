"""Matching v3: which opportunities go in an alum's digest, and in what order.

The rules live in data/matching_rules.json. This module is the Python copy; the live digest
uses the Supabase function top_opportunities_for_alum, generated from the same rules into
sql/017_matching_v3.sql:

    python3 -m alumni_tagger.matching --write-sql      # after editing the rules file

tests/test_matching.py checks that the SQL file is up to date, and tests/test_matching_sql.cjs
runs it on the same cases as rank(), so the two can't drift apart.

What decides a match:
  1. Tags. The alum's AI tags (interests, skills, industry) plus tags read straight from their
     checkbox answers: expertise areas, topics they're deeply or moderately experienced in, and
     the kinds of opportunities they want. Specific shared tags score 2, generic ones 1; a match
     needs 2 points.
  2. Still open. Not expired, deadline not passed. Jobs and internships must also be fresh:
     posted in the last 30 days (or, with no posting date, a future deadline or imported in the
     last 30 days).
  3. Career level. Jobs and internships get a level from the type and title (intern, entry,
     senior or any). Students get intern/entry/any, early career entry/any, experienced alumni
     and founders any/senior.
  4. Location. Alumni outside the US only get listings in their own country, remote ones not
     limited to the US, or ones with no location; US-only programs (USAJOBS, AmeriCorps...)
     never go to them. US alumni
     don't get listings that are only abroad, and listings in their city or state rank higher.
  5. What they asked for. If they ticked kinds of opportunities (Jobs, Volunteering...) and
     some matches are of those kinds, only those are sent.
  6. Language. A listing that names languages (UN assignments name the ones they require)
     goes only to alumni who speak all of them, by their intake answer; a blank on either side
     isn't checked.
  7. Variety. The same listing (title, organization and location) appears once, at its best
     score, even when it was imported twice. At most 3 of one type in a digest of 5 while other
     types are available, and equal scores take turns between sources. Final ties go to the
     newest row, then the lowest id, so a preview and the real send pick the same five.
"""
import argparse
import json
import re
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RULES_PATH = ROOT / 'data/matching_rules.json'
SQL_PATH = ROOT / 'sql/017_matching_v3.sql'
RULES = json.loads(RULES_PATH.read_text(encoding='utf-8'))

LEVELED_TYPES = ('job', 'internship')


def _rx(pattern):
    """Postgres word boundaries (\\m, \\M) as Python's \\b."""
    return re.compile(pattern.replace('\\m', '\\b').replace('\\M', '\\b'))


def _has_word(text, word):
    return re.search(r'\b' + re.escape(word) + r'\b', text) is not None


def _as_list(value):
    if isinstance(value, list):
        return [v for v in value if isinstance(v, str)]
    return [value] if isinstance(value, str) else []


# ---------- the alum ----------

def ai_tags(tags):
    if not isinstance(tags, dict):
        return set()
    return {t for c in RULES['tag_categories'] for t in _as_list(tags.get(c))}


def form_tags(answers):
    """Tags read straight from checkbox answers; no AI involved."""
    if not isinstance(answers, dict):
        return set()
    rules = RULES['form_tags']
    found = set()
    for area in _as_list(answers.get('expertise_areas')):
        found.update(rules['expertise_areas'].get(area, []))
    familiarity = answers.get('topic_familiarity')
    if isinstance(familiarity, dict):
        for topic, levels in familiarity.items():
            if any(level.startswith(tuple(rules['familiarity_levels']))
                   for level in _as_list(levels)):
                found.update(rules['topic_familiarity'].get(topic, []))
    for kind in _as_list(answers.get('opportunities')):
        found.update(rules['opportunities'].get(kind, []))
    return found


def alum_tags(alum):
    return ai_tags(alum.get('tags')) | form_tags(alum.get('raw_answers'))


def stages(alum):
    tags = alum.get('tags') if isinstance(alum.get('tags'), dict) else {}
    return _as_list(tags.get('career_stage'))


def wanted_types(alum):
    answers = alum.get('raw_answers') if isinstance(alum.get('raw_answers'), dict) else {}
    return {t for kind in _as_list(answers.get('opportunities'))
            for t in RULES['wanted_types'].get(kind, [])}


def place(location):
    """(country, city, state) from free text like 'San Diego, CA, USA' or 'Accra, Ghana'.
    country is 'us', another country's lower-case name, or None when it can't be told."""
    loc = RULES['location']
    segments = [s.strip() for s in (location or '').split(',') if s.strip()]
    names = {name.lower(): abbr for abbr, name in loc['us_states'].items()}
    state = None
    for seg in segments:
        if len(seg) == 2 and seg.upper() in loc['us_states']:
            state = seg.upper()
            break
        if seg.lower() in names:
            state = names[seg.lower()]
            break
    is_us = state is not None or _rx(loc['us_markers']).search((location or '').lower()) is not None
    country = None
    if segments and is_us:
        country = 'us'
    elif segments:
        for seg in reversed(segments):
            name = loc['country_aliases'].get(seg.lower(), seg.lower())
            if name in loc['countries']:
                country = name
                break
        if country is None:
            # A country named inside a segment ('Santiago de Chile'): the last one mentioned.
            low = (location or '').lower()
            hits = [(m.start(), loc['country_aliases'].get(w, w))
                    for w in set(loc['countries']) | set(loc['country_aliases'])
                    for m in re.finditer(r'\b' + re.escape(w) + r'\b', low)]
            if hits:
                country = max(hits)[1]
    city = segments[0].lower() if len(segments) >= 2 else None
    return country, city, state


# ---------- the opportunity ----------

def level(opp):
    kind = (opp.get('type') or '').lower()
    if kind not in LEVELED_TYPES:
        return None
    rules = RULES['levels']
    if kind in rules['by_type']:
        return rules['by_type'][kind]
    title = (opp.get('title') or '').lower()
    for name, pattern in rules['patterns']:
        if _rx(pattern).search(title):
            return name
    return 'any'


def level_ok(alum, opp):
    lvl = level(opp)
    if lvl is None:
        return True
    allowed = RULES['levels']['allowed']
    return any(lvl in allowed.get(stage, []) for stage in (stages(alum) or ['']))


def fresh(opp, today):
    """Not expired, deadline not passed; jobs and internships posted in the last 30 days, except
    from deadline_sources, whose listings with a deadline stay until it passes."""
    if opp.get('status') == 'expired':
        return False
    deadline = opp.get('deadline')
    if not (opp.get('rolling') or deadline is None or deadline >= today):
        return False
    if (opp.get('type') or '').lower() not in LEVELED_TYPES:
        return True
    if deadline is not None and (opp.get('source') or '') in RULES['deadline_sources']:
        return True                     # programs that post months ahead: open until the deadline
    cutoff = today - timedelta(days=RULES['max_job_age_days'])
    posted = opp.get('date_posted')
    if posted is not None:
        return posted >= cutoff
    if deadline is not None:
        return deadline >= today
    created = opp.get('created_at')
    return created is None or created >= cutoff


def opp_place(opp):
    """(countries mentioned, mentions the US, remote, remote only within the US)."""
    loc = RULES['location']
    raw = opp.get('location') or ''
    low = raw.lower()
    words = set(loc['countries']) | set(loc['country_aliases'])
    countries = {loc['country_aliases'].get(w, w) for w in words if _has_word(low, w)}
    us = ((opp.get('source') or '') in loc['us_only_sources']
          or _rx(loc['us_markers']).search(low) is not None
          or re.search(r'\b(' + '|'.join(loc['us_states']) + r')\b', raw) is not None
          or any(_has_word(low, name.lower()) for name in loc['us_states'].values()))
    remote = bool(opp.get('remote')) or _rx(loc['remote_words']).search(low) is not None
    us_remote = _rx(loc['us_only_remote']).search(low) is not None
    return countries, us, remote, us_remote


def location_ok(alum_place, opp):
    country = alum_place[0]
    if country is None:
        return True
    countries, us, remote, us_remote = opp_place(opp)
    if country == 'us':
        return not countries or us
    if (opp.get('source') or '') in RULES['location']['us_only_sources']:
        return False
    if not (opp.get('location') or '').strip():
        return True                     # no place given (online, or anywhere)
    return country in countries or (remote and not us_remote and not us)


def local_bonus(alum_place, opp):
    country, city, state = alum_place
    if country != 'us':
        return 0
    raw = opp.get('location') or ''
    low = raw.lower()
    near = (city and _has_word(low, city)) or (state and (
        re.search(r'\b' + state + r'\b', raw) is not None
        or _has_word(low, RULES['location']['us_states'][state].lower())))
    return RULES['location']['local_bonus'] if near else 0


def speaks(text):
    """An alum's 'languages' answer, lower-case, with other spellings mapped to English names
    ('Español, Darija' -> 'spanish, arabic')."""
    low = (text or '').lower() if isinstance(text, str) else ''
    for alias, name in sorted(RULES['languages']['aliases'].items(), key=lambda a: -len(a[0])):
        low = re.sub(r'\b' + re.escape(alias) + r'\b', name, low)
    return low


def language_ok(alum, opp):
    """Listings that name languages need the alum to speak all of them; blanks aren't checked."""
    needed = [l for l in (opp.get('languages') or []) if isinstance(l, str) and l.strip()]
    answers = alum.get('raw_answers') if isinstance(alum.get('raw_answers'), dict) else {}
    mine = speaks(answers.get('languages'))
    if not needed or not mine.strip():
        return True
    return all(_has_word(mine, speaks(l).strip()) for l in needed)


# ---------- ranking ----------

def same_listing(opp):
    """Rows with this key are the same listing (match_listing_key in SQL)."""
    return tuple(' '.join((opp.get(f) or '').lower().split())
                 for f in ('title', 'organization', 'location'))


def points(tag):
    return 1 if tag in RULES['generic_tags'] else 2


def rank(alum, opportunities, today, limit=None, min_score=None):
    """The opportunities to send, best first. `opportunities` should be newest first, then by
    id (that's the tie-break, like created_at desc, id in SQL)."""
    limit = RULES['limit'] if limit is None else limit
    min_score = RULES['min_score'] if min_score is None else min_score
    mine = alum_tags(alum)
    answers = alum.get('raw_answers') if isinstance(alum.get('raw_answers'), dict) else {}
    location = answers.get('current_location')
    where = place(location if isinstance(location, str) else None)
    found = []
    for order, opp in enumerate(opportunities):
        if not (fresh(opp, today) and level_ok(alum, opp) and location_ok(where, opp)
                and language_ok(alum, opp)):
            continue
        matched = sorted(set(opp.get('tags') or []) & mine,
                         key=lambda t: (t in RULES['generic_tags'], t))
        score = sum(map(points, matched))
        if score < min_score:
            continue
        found.append((order, {**opp, 'score': score + local_bonus(where, opp),
                              'matched_tags': matched}))
    wanted = wanted_types(alum)
    if wanted and any((o.get('type') or '') in wanted for _, o in found):
        found = [(i, o) for i, o in found if (o.get('type') or '') in wanted]
    # The same listing imported twice appears once: its best score, then the newest row.
    kept = {}
    for i, o in sorted(found, key=lambda pair: (-pair[1]['score'], pair[0])):
        kept.setdefault(same_listing(o), (i, o))
    found = sorted(kept.values(), key=lambda pair: pair[0])

    def base(pair):
        order, o = pair
        d = o.get('deadline')
        return (-o['score'], d is None, d or date.max, order)

    found.sort(key=base)
    # Equal scores take turns between sources.
    turns, keyed = {}, []
    for order, o in found:
        slot = (o['score'], o.get('source'))
        turns[slot] = turns.get(slot, 0) + 1
        d = o.get('deadline')
        keyed.append(((-o['score'], turns[slot], d is None, d or date.max, order), o))
    keyed.sort(key=lambda pair: pair[0])
    # At most max_per_type of one type before the other types get their turn.
    seen, final = {}, []
    for key, o in keyed:
        kind = o.get('type') or ''
        seen[kind] = seen.get(kind, 0) + 1
        final.append(((seen[kind] > RULES['max_per_type'],) + key, o))
    final.sort(key=lambda pair: pair[0])
    return [o for _, o in final][:limit]


# ---------- SQL ----------

SQL_TEMPLATE = (ROOT / 'sql/templates/matching_v3.sql').read_text(encoding='utf-8') \
    if (ROOT / 'sql/templates/matching_v3.sql').exists() else ''


def render_sql():
    rules = json.dumps(RULES, ensure_ascii=False, indent=1)
    if '$rules$' in rules:
        raise ValueError('The rules file may not contain $rules$')
    return SQL_TEMPLATE.replace('__RULES_JSON__', rules)


def main():
    parser = argparse.ArgumentParser(description='Regenerate sql/017_matching_v3.sql from '
                                                 'data/matching_rules.json')
    parser.add_argument('--write-sql', action='store_true')
    args = parser.parse_args()
    if args.write_sql:
        SQL_PATH.write_text(render_sql(), encoding='utf-8')
        print(f'Wrote {SQL_PATH.relative_to(ROOT)}. Run it once in the Supabase SQL editor.')
    else:
        parser.print_help()


if __name__ == '__main__':
    main()
