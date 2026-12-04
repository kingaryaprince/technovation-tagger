-- Matching v3: replaces top_opportunities_for_alum from sql/014_better_matching.sql.
-- GENERATED from data/matching_rules.json by `python3 -m alumni_tagger.matching --write-sql`.
-- Edit the rules file (or sql/templates/matching_v3.sql), regenerate, then run this whole file
-- once in the Supabase SQL editor. Safe to re-run. alumni_tagger/matching.py is the Python copy;
-- tests/test_matching_sql.cjs runs both on tests/matching_cases.json so they stay identical.
--
-- What changed from 014 (alumni feedback, Dec 2026):
--   * Jobs and internships must be fresh: posted in the last 30 days (or, with no posting date,
--     a future deadline or imported in the last 30 days).
--   * More of the intake form counts: expertise areas, topics they're deeply or moderately
--     experienced in, and the kinds of opportunities they want add tags, with no AI needed.
--   * Career level: jobs and internships get a level (intern, entry, senior, any) from the type
--     and title, and only levels that fit the alum's career stage are sent.
--   * Location: alumni outside the US only get listings in their own country or remote ones not
--     limited to the US; US-only programs never go to them. Listings near US alumni rank higher.
--   * Kinds they asked for: if some matches are of the kinds they ticked, only those are sent.
--   * Variety: at most 3 of one type while other types are available.
--   * Returns location, remote, date_posted and source too, so the email can show where it is.

alter table public.opportunities add column if not exists link_status text;
alter table public.opportunities add column if not exists link_checked_at timestamptz;
-- Languages a listing needs (UN Volunteers assignments name them); empty: not checked.
alter table public.opportunities add column if not exists languages text[];
-- UN rows saved before this column existed: read the 'Languages:' line of their description.
update public.opportunities
set languages = regexp_split_to_array(substring(description from '(?n)^Languages: ([^\n]+)$'), ',\s*')
where source = 'unv' and languages is null and description ~ '(?n)^Languages: ';

create or replace function public.matching_rules() returns jsonb
language sql immutable as $fn$
  select $rules${
 "_note": "Matching rules shared by alumni_tagger/matching.py (Python) and sql/017_matching_v3.sql (Supabase). After editing, run: python3 -m alumni_tagger.matching --write-sql  and re-run the SQL file in Supabase. tests/test_matching.py fails if the two drift.",
 "version": 3,
 "limit": 5,
 "min_score": 2,
 "max_job_age_days": 30,
 "deadline_sources": [
  "orise"
 ],
 "_deadline_sources_note": "Jobs and internships from these sources stay in digests until their application deadline, however long ago they were posted (programs that post months ahead).",
 "max_per_type": 3,
 "generic_tags": [
  "Career Development",
  "Cross-Cultural Communication",
  "Facilitation",
  "Job Searching",
  "Leadership",
  "Mentorship",
  "Networking",
  "Organization",
  "Problem Solving",
  "Public Speaking",
  "Teamwork/Collaboration",
  "Technical Communication",
  "Time Management",
  "Writing/Content Creation"
 ],
 "tag_categories": [
  "interests",
  "skills",
  "industry"
 ],
 "form_tags": {
  "expertise_areas": {
   "Agriculture & Food Systems": [
    "AgTech"
   ],
   "Arts & Culture": [
    "Arts & Culture"
   ],
   "Communications & Media": [
    "Media",
    "Media Tech"
   ],
   "Education": [
    "EdTech"
   ],
   "Environment/Sustainability": [
    "Climate Tech",
    "Climate/Energy",
    "Environmental Advocacy"
   ],
   "Finance": [
    "Finance",
    "FinTech"
   ],
   "Healthcare": [
    "Healthcare",
    "HealthTech"
   ],
   "Legal & Justice": [
    "Law"
   ],
   "Manufacturing & Industry": [
    "Hardware/Robotics"
   ],
   "Policy": [
    "Policy/Government"
   ],
   "Research & Discovery": [
    "Research & Innovation",
    "Academia/Research"
   ],
   "Safety & Privacy": [
    "Cybersecurity",
    "Digital Rights & Privacy"
   ],
   "Tech & Society": [
    "Tech Democratization/Access"
   ]
  },
  "topic_familiarity": {
   "AI & Machine Learning (research, applications, ethics)": [
    "AI/Machine Learning"
   ],
   "Career Transitions (academic -> industry, IC -> management, etc.)": [
    "Career Transitions"
   ],
   "Community Building": [
    "Community Building"
   ],
   "Developer Relations & Technical Communication": [
    "Technical Communication"
   ],
   "Engineering": [
    "Software Engineering"
   ],
   "Entrepreneurship & Startups": [
    "Entrepreneurship/Startups",
    "Startup"
   ],
   "Leadership": [
    "Leadership"
   ],
   "Mobile Development": [
    "Mobile Development",
    "Mobile/App Development"
   ],
   "Tech & Society (healthcare, environment, etc.)": [
    "Tech Democratization/Access"
   ],
   "Tech Democratization": [
    "Tech Democratization/Access"
   ]
  },
  "familiarity_levels": [
   "Deeply experienced",
   "Moderately experienced"
  ],
  "opportunities": {
   "Volunteering": [
    "Volunteering"
   ],
   "Mentoring": [
    "Mentorship"
   ]
  }
 },
 "wanted_types": {
  "Jobs": [
   "job"
  ],
  "Internships": [
   "internship"
  ],
  "Volunteering": [
   "volunteer"
  ],
  "Mentoring": [
   "mentorship"
  ],
  "Events": [
   "event",
   "workshop"
  ],
  "Speaking": [
   "event"
  ]
 },
 "levels": {
  "_note": "Only jobs and internships have a level. Patterns are case-insensitive regular expressions matched against the title; the first that matches wins.",
  "patterns": [
   [
    "intern",
    "\\m(intern|interns|internship|co-?op)\\M"
   ],
   [
    "senior",
    "\\m(senior|sr|staff|principal|lead|manager|director|head|vp|vice president|chief)\\M"
   ],
   [
    "entry",
    "\\m(new grad|new graduate|graduate|entry[- ]level|junior|jr|associate|early career|apprentice|apprenticeship|trainee|fellow|fellowship)\\M"
   ]
  ],
  "by_type": {
   "internship": "intern"
  },
  "allowed": {
   "Student": [
    "intern",
    "entry",
    "any"
   ],
   "Student + Working": [
    "intern",
    "entry",
    "any"
   ],
   "Early Career (0-4 yrs)": [
    "entry",
    "any"
   ],
   "Experienced (5+ yrs)": [
    "any",
    "senior"
   ],
   "Founder": [
    "any",
    "senior"
   ],
   "": [
    "intern",
    "entry",
    "any"
   ]
  }
 },
 "location": {
  "_note": "Alumni outside the US only get listings in their own country, or remote listings that aren't limited to the US. US-only sources never go to them.",
  "us_only_sources": [
   "usajobs",
   "americorps",
   "pathways_to_science",
   "orise"
  ],
  "us_markers": "\\m(usa|u\\.s\\.a?\\.?|united states|america)\\M",
  "remote_words": "\\m(remote|online|virtual|worldwide|global|anywhere)\\M",
  "us_only_remote": "\\m(remote|online|virtual)\\M[^;]*\\m(us|usa|united states)\\M",
  "us_states": {
   "AL": "Alabama",
   "AK": "Alaska",
   "AZ": "Arizona",
   "AR": "Arkansas",
   "CA": "California",
   "CO": "Colorado",
   "CT": "Connecticut",
   "DE": "Delaware",
   "DC": "District of Columbia",
   "FL": "Florida",
   "GA": "Georgia",
   "HI": "Hawaii",
   "ID": "Idaho",
   "IL": "Illinois",
   "IN": "Indiana",
   "IA": "Iowa",
   "KS": "Kansas",
   "KY": "Kentucky",
   "LA": "Louisiana",
   "ME": "Maine",
   "MD": "Maryland",
   "MA": "Massachusetts",
   "MI": "Michigan",
   "MN": "Minnesota",
   "MS": "Mississippi",
   "MO": "Missouri",
   "MT": "Montana",
   "NE": "Nebraska",
   "NV": "Nevada",
   "NH": "New Hampshire",
   "NJ": "New Jersey",
   "NM": "New Mexico",
   "NY": "New York",
   "NC": "North Carolina",
   "ND": "North Dakota",
   "OH": "Ohio",
   "OK": "Oklahoma",
   "OR": "Oregon",
   "PA": "Pennsylvania",
   "PR": "Puerto Rico",
   "RI": "Rhode Island",
   "SC": "South Carolina",
   "SD": "South Dakota",
   "TN": "Tennessee",
   "TX": "Texas",
   "UT": "Utah",
   "VT": "Vermont",
   "VA": "Virginia",
   "WA": "Washington",
   "WV": "West Virginia",
   "WI": "Wisconsin",
   "WY": "Wyoming"
  },
  "country_aliases": {
   "uk": "united kingdom",
   "england": "united kingdom",
   "scotland": "united kingdom",
   "wales": "united kingdom",
   "great britain": "united kingdom",
   "uae": "united arab emirates",
   "the netherlands": "netherlands",
   "holland": "netherlands",
   "south korea": "korea",
   "republic of korea": "korea",
   "drc": "congo",
   "türkiye": "turkey",
   "turkiye": "turkey",
   "syrian arab republic": "syria",
   "viet nam": "vietnam",
   "lao": "laos",
   "côte d'ivoire": "ivory coast",
   "cote d'ivoire": "ivory coast",
   "russian federation": "russia",
   "czechia": "czech republic",
   "state of palestine": "palestine",
   "swaziland": "eswatini",
   "cape verde": "cabo verde",
   "burma": "myanmar"
  },
  "countries": [
   "canada",
   "mexico",
   "united kingdom",
   "ireland",
   "germany",
   "france",
   "spain",
   "portugal",
   "italy",
   "netherlands",
   "belgium",
   "switzerland",
   "austria",
   "sweden",
   "norway",
   "denmark",
   "finland",
   "poland",
   "czech republic",
   "romania",
   "ukraine",
   "turkey",
   "israel",
   "united arab emirates",
   "saudi arabia",
   "egypt",
   "morocco",
   "nigeria",
   "ghana",
   "kenya",
   "ethiopia",
   "uganda",
   "tanzania",
   "rwanda",
   "south africa",
   "zimbabwe",
   "zambia",
   "cameroon",
   "senegal",
   "congo",
   "india",
   "pakistan",
   "bangladesh",
   "sri lanka",
   "nepal",
   "china",
   "hong kong",
   "taiwan",
   "japan",
   "korea",
   "singapore",
   "malaysia",
   "indonesia",
   "philippines",
   "vietnam",
   "thailand",
   "australia",
   "new zealand",
   "brazil",
   "argentina",
   "chile",
   "colombia",
   "peru",
   "bolivia",
   "ecuador",
   "uzbekistan",
   "kazakhstan",
   "kyrgyzstan",
   "armenia",
   "palestine",
   "lebanon",
   "jordan",
   "tunisia",
   "algeria",
   "afghanistan",
   "albania",
   "andorra",
   "angola",
   "antigua and barbuda",
   "azerbaijan",
   "bahamas",
   "bahrain",
   "barbados",
   "belarus",
   "belize",
   "benin",
   "bhutan",
   "bosnia and herzegovina",
   "botswana",
   "brunei",
   "bulgaria",
   "burkina faso",
   "burundi",
   "cabo verde",
   "cambodia",
   "central african republic",
   "chad",
   "comoros",
   "costa rica",
   "croatia",
   "cuba",
   "cyprus",
   "djibouti",
   "dominica",
   "dominican republic",
   "el salvador",
   "equatorial guinea",
   "eritrea",
   "estonia",
   "eswatini",
   "fiji",
   "gabon",
   "gambia",
   "greece",
   "grenada",
   "guatemala",
   "guinea",
   "guinea-bissau",
   "guyana",
   "haiti",
   "honduras",
   "hungary",
   "iceland",
   "iran",
   "iraq",
   "jamaica",
   "kiribati",
   "kosovo",
   "kuwait",
   "laos",
   "latvia",
   "lesotho",
   "liberia",
   "libya",
   "liechtenstein",
   "lithuania",
   "luxembourg",
   "madagascar",
   "malawi",
   "maldives",
   "mali",
   "malta",
   "marshall islands",
   "mauritania",
   "mauritius",
   "micronesia",
   "moldova",
   "monaco",
   "mongolia",
   "montenegro",
   "mozambique",
   "myanmar",
   "namibia",
   "nauru",
   "nicaragua",
   "niger",
   "north macedonia",
   "oman",
   "palau",
   "panama",
   "papua new guinea",
   "paraguay",
   "qatar",
   "russia",
   "saint kitts and nevis",
   "saint lucia",
   "saint vincent and the grenadines",
   "samoa",
   "san marino",
   "sao tome and principe",
   "serbia",
   "seychelles",
   "sierra leone",
   "slovakia",
   "slovenia",
   "solomon islands",
   "somalia",
   "south sudan",
   "sudan",
   "suriname",
   "syria",
   "tajikistan",
   "timor-leste",
   "togo",
   "tonga",
   "trinidad and tobago",
   "turkmenistan",
   "tuvalu",
   "uruguay",
   "vanuatu",
   "venezuela",
   "yemen",
   "ivory coast",
   "british virgin islands"
  ],
  "local_bonus": 1
 },
 "languages": {
  "_note": "A listing that names languages (opportunities.languages, the languages it requires) goes only to alumni whose intake answer 'languages' names every one of them. If either side is blank, language isn't checked. Aliases map other spellings to the English names listings use.",
  "aliases": {
   "español": "spanish",
   "espanol": "spanish",
   "castellano": "spanish",
   "français": "french",
   "francais": "french",
   "português": "portuguese",
   "portugues": "portuguese",
   "deutsch": "german",
   "italiano": "italian",
   "mandarin": "chinese",
   "cantonese": "chinese",
   "putonghua": "chinese",
   "farsi": "persian",
   "kiswahili": "swahili",
   "darija": "arabic",
   "bahasa indonesia": "indonesian",
   "bahasa melayu": "malay",
   "tagalog": "filipino",
   "hindustani": "hindi",
   "greek modern": "greek",
   "modern greek": "greek",
   "nepalese": "nepali",
   "sinhalese": "sinhala",
   "telegu": "telugu",
   "isizulu": "zulu"
  }
 }
}$rules$::jsonb
$fn$;

-- Text values of a JSON string or array of strings (anything else: none).
create or replace function public.match_as_list(value jsonb) returns setof text
language sql immutable as $fn$
  select v #>> '{}' from jsonb_array_elements(
           case jsonb_typeof(value) when 'array' then value
                                    when 'string' then jsonb_build_array(value)
                                    else '[]'::jsonb end) v
  where jsonb_typeof(v) = 'string'
$fn$;

-- Whole-word match of a literal word, like Python's re.search(r'\b' + re.escape(word) + r'\b').
create or replace function public.match_has_word(haystack text, word text) returns boolean
language sql immutable as $fn$
  select coalesce(haystack, '') ~ ('\m' || regexp_replace(word, '([.^$*+?()\[\]{}|\\])', '\\\1', 'g') || '\M')
$fn$;

-- Tags read straight from checkbox answers (matching.form_tags).
create or replace function public.match_form_tags(answers jsonb) returns text[]
language sql immutable as $fn$
  with r as (select public.matching_rules() -> 'form_tags' as f)
  select coalesce(array_agg(distinct t), '{}') from (
    select public.match_as_list(r.f -> 'expertise_areas' -> a) as t
    from r, public.match_as_list(case when jsonb_typeof(answers) = 'object'
                                      then answers -> 'expertise_areas' end) a
    union all
    select public.match_as_list(r.f -> 'topic_familiarity' -> e.key)
    from r, jsonb_each(case when jsonb_typeof(answers -> 'topic_familiarity') = 'object'
                            then answers -> 'topic_familiarity' else '{}'::jsonb end) e
    where exists (select 1 from public.match_as_list(e.value) l,
                         public.match_as_list(r.f -> 'familiarity_levels') lvl
                  where starts_with(l, lvl))
    union all
    select public.match_as_list(r.f -> 'opportunities' -> k)
    from r, public.match_as_list(case when jsonb_typeof(answers) = 'object'
                                      then answers -> 'opportunities' end) k
  ) found
  where t is not null
$fn$;

-- Opportunity types for the kinds of opportunities the alum ticked (matching.wanted_types).
create or replace function public.match_wanted_types(answers jsonb) returns text[]
language sql immutable as $fn$
  select coalesce(array_agg(distinct t), '{}')
  from public.match_as_list(case when jsonb_typeof(answers) = 'object'
                                 then answers -> 'opportunities' end) k,
       public.match_as_list(public.matching_rules() -> 'wanted_types' -> k) t
$fn$;

-- (country, city, state) from free text such as 'San Diego, CA, USA' (matching.place).
create or replace function public.match_place(location text, out country text, out city text,
                                              out state text)
language plpgsql immutable as $fn$
declare
  r jsonb := public.matching_rules() -> 'location';
  segs text[];
  s text;
  nm text;
begin
  select coalesce(array_agg(btrim(x) order by ord), '{}') into segs
  from unnest(string_to_array(coalesce(location, ''), ',')) with ordinality u(x, ord)
  where btrim(x) <> '';
  foreach s in array segs loop
    if length(s) = 2 and (r -> 'us_states') ? upper(s) then
      state := upper(s);
      exit;
    end if;
    select k into nm from jsonb_each_text(r -> 'us_states') e(k, v) where lower(v) = lower(s) limit 1;
    if nm is not null then
      state := nm;
      exit;
    end if;
  end loop;
  if cardinality(segs) = 0 then
    country := null;
  elsif state is not null or lower(coalesce(location, '')) ~ (r ->> 'us_markers') then
    country := 'us';
  else
    for i in reverse cardinality(segs)..1 loop
      nm := coalesce(r -> 'country_aliases' ->> lower(segs[i]), lower(segs[i]));
      if (r -> 'countries') ? nm then
        country := nm;
        exit;
      end if;
    end loop;
    if country is null then
      -- A country named inside a segment ('Santiago de Chile'): the last one mentioned.
      select coalesce(r -> 'country_aliases' ->> w, w) into country
      from (select jsonb_array_elements_text(r -> 'countries') as w
            union select jsonb_object_keys(r -> 'country_aliases')) words
      cross join lateral (select '\m' || public.match_rx_escape(w) || '\M' as rx) pat
      cross join lateral (select regexp_count(lower(location), pat.rx) as n) c
      cross join lateral (select regexp_instr(lower(location), pat.rx, 1, c.n) as p) found
      where c.n > 0
      order by found.p desc, w desc
      limit 1;
    end if;
  end if;
  city := case when cardinality(segs) >= 2 then lower(segs[1]) end;
end
$fn$;

-- Older drafts of this file had per-row helper functions; the main function now does that
-- work inline with a few combined patterns, which is many times faster.
drop function if exists public.match_level(text, text);
drop function if exists public.match_location_ok(text, text, boolean, text);
drop function if exists public.match_local_bonus(text, text, text, text);

-- Escape a literal for use inside a regular expression.
create or replace function public.match_rx_escape(word text) returns text
language sql immutable as $fn$
  select regexp_replace(word, '([.^$*+?()\[\]{}|\\])', '\\\1', 'g')
$fn$;

-- An alum's 'languages' answer, lower-case, other spellings mapped to English names (matching.speaks).
create or replace function public.match_speaks(answer text) returns text
language plpgsql immutable as $fn$
declare
  low text := lower(coalesce(answer, ''));
  a record;
begin
  for a in select key, value from jsonb_each_text(public.matching_rules() -> 'languages' -> 'aliases')
           order by length(key) desc loop
    low := regexp_replace(low, '\m' || public.match_rx_escape(a.key) || '\M', a.value, 'g');
  end loop;
  return low;
end
$fn$;

-- The return columns changed, so the old function has to go first.
drop function if exists public.top_opportunities_for_alum(uuid, integer, integer);

create function public.top_opportunities_for_alum(
  p_alum_id uuid, p_limit integer default null, p_min_score integer default null)
returns table(opportunity_id uuid, title text, type text, organization text, url text,
              deadline date, rolling boolean, score integer, matched_tags text[],
              location text, remote boolean, date_posted date, source text)
language sql stable as $function$
  with rules as (select public.matching_rules() as r),
  settings as (
    select array(select jsonb_array_elements_text(r -> 'generic_tags')) as generic,
           array(select jsonb_array_elements_text(r -> 'tag_categories')) as categories,
           (r ->> 'max_job_age_days')::integer as max_age,
           array(select jsonb_array_elements_text(r -> 'deadline_sources')) as deadline_sources,
           (r ->> 'max_per_type')::integer as max_per_type,
           coalesce(p_min_score, (r ->> 'min_score')::integer) as min_score,
           coalesce(p_limit, (r ->> 'limit')::integer) as lim,
           r -> 'levels' -> 'allowed' as allowed,
           r -> 'levels' -> 'by_type' as by_type,
           r -> 'levels' -> 'patterns' as patterns,
           r -> 'location' -> 'country_aliases' as aliases,
           array(select jsonb_array_elements_text(r -> 'location' -> 'us_only_sources')) as us_sources,
           r -> 'location' ->> 'us_markers' as us_rx,
           r -> 'location' ->> 'us_only_remote' as us_remote_rx,
           r -> 'location' ->> 'remote_words' as remote_rx,
           (r -> 'location' ->> 'local_bonus')::integer as local_bonus,
           -- One pattern for every country word, one for state codes, one for state names.
           (select '\m(' || string_agg(public.match_rx_escape(w), '|' order by length(w) desc, w) || ')\M'
            from (select jsonb_array_elements_text(r -> 'location' -> 'countries') as w
                  union select jsonb_object_keys(r -> 'location' -> 'country_aliases')) words) as country_rx,
           (select '\m(' || string_agg(k, '|') || ')\M'
            from jsonb_object_keys(r -> 'location' -> 'us_states') k) as state_code_rx,
           (select '\m(' || string_agg(public.match_rx_escape(lower(v)), '|' order by length(v) desc) || ')\M'
            from jsonb_each_text(r -> 'location' -> 'us_states') e(k, v)) as state_name_rx,
           r -> 'location' -> 'us_states' as states
    from rules
  ),
  alum as (
    select array(select distinct t from (
             select public.match_as_list(e.value) as t
             from jsonb_each(case when jsonb_typeof(a.tags) = 'object' then a.tags else '{}'::jsonb end) e
             where e.key = any(st.categories)
             union all
             select unnest(public.match_form_tags(a.raw_answers))) x) as tags,
           array(select public.match_as_list(case when jsonb_typeof(a.tags) = 'object'
                                                  then a.tags -> 'career_stage' end)) as stages,
           public.match_wanted_types(a.raw_answers) as wanted,
           public.match_speaks(case when jsonb_typeof(a.raw_answers -> 'languages') = 'string'
                                    then a.raw_answers ->> 'languages' end) as speaks,
           pl.country,
           case when pl.city is not null then '\m' || public.match_rx_escape(pl.city) || '\M' end as city_rx,
           case when pl.state is not null then '\m' || pl.state || '\M' end as state_rx,
           case when pl.state is not null
                then '\m' || public.match_rx_escape(lower(st.states ->> pl.state)) || '\M' end as state_word_rx
    from alumni_intake_responses a
    cross join settings st
    cross join lateral public.match_place(
      case when jsonb_typeof(a.raw_answers -> 'current_location') = 'string'
           then a.raw_answers ->> 'current_location' end) pl
    where a.id = p_alum_id
  ),
  candidates as (
    select o.*, m.matched, m.points
    from opportunities o
    cross join alum al
    cross join settings st
    cross join lateral (
      select coalesce(array_agg(t order by (t = any(st.generic)), t collate "C"), '{}') as matched,
             coalesce(sum(case when t = any(st.generic) then 1 else 2 end), 0)::integer as points
      from (select unnest(o.tags) intersect select unnest(al.tags)) shared(t)
    ) m
    where (st.min_score <= 0 or o.tags && al.tags)
      and coalesce(o.status, '') <> 'expired'
      and (coalesce(o.rolling, false) or o.deadline is null or o.deadline >= current_date)
      and (lower(coalesce(o.type, '')) not in ('job', 'internship')
           or (o.deadline is not null and coalesce(o.source, '') = any(st.deadline_sources))
           or case when o.date_posted is not null then o.date_posted >= current_date - st.max_age
                   when o.deadline is not null then o.deadline >= current_date
                   else o.created_at is null or o.created_at::date >= current_date - st.max_age end)
      and m.points >= st.min_score
      -- Language: listings that name languages need the alum to speak all of them (blanks: not checked).
      and (btrim(al.speaks) = ''
           or not exists (select 1 from unnest(coalesce(o.languages, '{}')) l
                          where btrim(l) <> ''
                            and al.speaks !~ ('\m' || public.match_rx_escape(btrim(public.match_speaks(l))) || '\M')))
  ),
  leveled as (
    -- Level of jobs and internships from type and title (null for other types).
    select c.*,
           case when lower(coalesce(c.type, '')) not in ('job', 'internship') then null
                when st.by_type ? lower(c.type) then st.by_type ->> lower(c.type)
                else coalesce((select x.value ->> 0
                               from jsonb_array_elements(st.patterns) with ordinality x(value, ord)
                               where lower(coalesce(c.title, '')) ~ (x.value ->> 1)
                               order by ord limit 1), 'any') end as lvl,
           lower(coalesce(c.location, '')) as low
    from candidates c cross join settings st
  ),
  placed as (
    select l.*,
           array(select distinct coalesce(st.aliases ->> m[1], m[1])
                 from regexp_matches(l.low, st.country_rx, 'g') m) as countries,
           (l.source = any(st.us_sources)) as us_source,
           (coalesce(l.source, '') = any(st.us_sources)
            or l.low ~ st.us_rx
            or coalesce(l.location, '') ~ st.state_code_rx
            or l.low ~ st.state_name_rx) as us
    from leveled l cross join settings st
    where l.lvl is null
       or exists (select 1 from alum al,
                         unnest(case when cardinality(al.stages) = 0 then array[''] else al.stages end) s
                  where (st.allowed -> s) ? l.lvl)
  ),
  suitable as (
    select p.*,
           p.points + case when al.country = 'us'
                            and ((al.city_rx is not null and p.low ~ al.city_rx)
                                 or (al.state_rx is not null
                                     and (coalesce(p.location, '') ~ al.state_rx or p.low ~ al.state_word_rx)))
                           then st.local_bonus else 0 end as total
    from placed p cross join alum al cross join settings st
    where al.country is null
       or (al.country = 'us' and (cardinality(p.countries) = 0 or p.us))
       or (al.country <> 'us' and not coalesce(p.us_source, false)
           and (btrim(coalesce(p.location, '')) = ''
                or al.country = any(p.countries)
                or ((coalesce(p.remote, false) or p.low ~ st.remote_rx)
                    and not p.low ~ st.us_remote_rx
                    and not p.us)))
  ),
  picked as (
    select s.* from suitable s cross join alum al
    where cardinality(al.wanted) = 0
       or not exists (select 1 from suitable x where x.type = any(al.wanted))
       or s.type = any(al.wanted)
  ),
  listings as (
    -- The same listing imported twice appears once: its best score, then the newest row.
    select distinct on (lower(regexp_replace(btrim(coalesce(p.title, '')), '\s+', ' ', 'g')),
                        lower(regexp_replace(btrim(coalesce(p.organization, '')), '\s+', ' ', 'g')),
                        lower(regexp_replace(btrim(coalesce(p.location, '')), '\s+', ' ', 'g'))) p.*
    from picked p
    order by lower(regexp_replace(btrim(coalesce(p.title, '')), '\s+', ' ', 'g')),
             lower(regexp_replace(btrim(coalesce(p.organization, '')), '\s+', ' ', 'g')),
             lower(regexp_replace(btrim(coalesce(p.location, '')), '\s+', ' ', 'g')),
             p.total desc, p.created_at desc nulls last, p.id
  ),
  turns as (
    -- Equal scores take turns between sources.
    select p.*, row_number() over (partition by p.total, p.source
                                   order by p.deadline asc nulls last, p.created_at desc, p.id) as turn
    from listings p
  ),
  typed as (
    -- At most max_per_type of one type before the other types get their turn.
    select t.*, row_number() over (partition by coalesce(t.type, '')
                                   order by t.total desc, t.turn, t.deadline asc nulls last,
                                            t.created_at desc, t.id) as type_turn
    from turns t
  )
  select y.id, y.title, y.type, y.organization, y.url, y.deadline, y.rolling, y.total,
         y.matched, y.location, y.remote, y.date_posted, y.source
  from typed y cross join settings st
  order by (y.type_turn > st.max_per_type), y.total desc, y.turn, y.deadline asc nulls last,
           y.created_at desc, y.id
  limit (select lim from settings);
$function$;
