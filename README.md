> **Job listings (Nov 2026):** importing internships from GitHub job lists and tagging
> them is under [Import job listings and tag opportunities](#import-job-listings-and-tag-opportunities).
>
> **Week 7 (Oct 18): Speaker Bureau search** — start with `docs/SPEAKER_SEARCH.md`.
> Oct 13 tagging steps are still in `docs/THIS_WEEK.md`.

# Technovation: week-three alumni tagging

Start here. This is a Python prototype for the October 6 assignment: turn free-text
intake answers into queryable Supabase tags. It includes a tagging worker, examples,
offline tests, a Supabase migration and an adapter for the team's updated Google Form.

**Current status:** 30 Python tests and the form-adapter checks pass. The SQL migration
and database smoke/lease/permission checks also pass in an isolated PostgreSQL engine
(PGlite). The OpenAI call, live Supabase/PostgREST integration and real Google trigger
still need verification with your accounts. No paid model calls have been made during
preparation. See `docs/VALIDATION.md` for the precise test boundaries.

## How the tagging works

An alum fills out the Google Form. The Apps Script adapter saves their raw answers to
Supabase as a `pending` row and does nothing else; it never calls OpenAI. Tagging
happens later, when the Python worker runs:

1. **Claim.** The worker leases one pending row through `claim_alumni_tagging`, so two
   workers never tag the same response at once.
2. **Select inputs.** Only the six free-text answers the taxonomy uses (role, project,
   since Technovation, interests, skills, story) are kept. Name, email, birthdate and
   structured choices never reach the model. A profile with all six blank skips the API.
3. **Ask the model.** One OpenAI request sends those answers plus the controlled
   vocabulary from `data/taxonomy.json`. A strict JSON schema means the model can only
   pick labels that exist in the taxonomy, and every label must come with the field it
   came from and an exact quote from that field.
4. **Validate.** `core.validate` rejects the whole result if any tag is unknown or
   repeated, cites the wrong field, or has a quote that isn't actually in the answer.
   Career stage allows at most one label. Nothing is half-saved.
5. **Write back.** On success the row becomes `completed` with `tags`, `evidence`, model,
   prompt/taxonomy versions and token usage. On failure it becomes `failed` with only an
   error class name, and stays failed until someone requeues it.

If the same email submits again, the row's `revision` goes up, its old tags are cleared
and it goes back to `pending`. A worker still holding the older revision gets its write
rejected, so stale tags can't overwrite newer answers. The prompt (`core.PROMPT`) also
tells the model not to infer skills from job titles or identity from names or places;
story labels like Woman of Color in Tech need explicit self-description.

## First: run one sample on your computer

1. Extract this ZIP. Open the `technovation-tagger` folder in IntelliJ or any editor.
   Use its Terminal tab. Python 3.10 or newer is required. No pip packages are required.
   If IntelliJ's Python support is unavailable, its terminal still works.
2. In that folder, run:

   ```bash
   python3 --version
   python3 -m unittest discover -s tests -v
   python3 -m alumni_tagger configure
   ```

   On Windows, use `py` in place of `python3` if needed.

3. The configuration prompts ask for:

   | Setting | What to enter |
   | --- | --- |
   | `OPENAI_API_KEY` | Your personal OpenAI **API** key. The prompt hides typing. |
   | `OPENAI_MODEL` | Press Enter to use `gpt-4.1-mini`. It is configurable. |
   | `SUPABASE_URL` | Can be blank for the first local demo. |
   | `SUPABASE_KEY` | Can be blank for the first local demo. |

   Values go in `config.local.json`, ignored by Git. No key goes in source code,
   screenshots, chats, or a ZIP shared with teammates. Environment variables with
   the same names override this file. An API key/account with available API billing
   is needed; a ChatGPT login or subscription is not an API key.

4. Run one paid OpenAI request:

   ```bash
   python3 -m alumni_tagger demo
   ```

   It prints tags and saves `output/demo.json`, including evidence quotes and token
   usage. It makes **no database changes**. Check the tags against
   `data/sample_profiles.json`, sample `01-amina`.

5. Evaluate more samples after the first works:

   ```bash
   python3 -m alumni_tagger evaluate --limit 3
   python3 -m alumni_tagger evaluate --runs 2
   ```

   All 20 sample profiles from the Questionnaire Brainstorming PDF are followed by five
   edge cases. `--runs 2` tags each twice and reports any tags that changed between runs.
   A readable summary is saved next to the JSON as `output/evaluation.md`. Blank or
   wholly irrelevant profiles skip the API. Other profiles make one request, with
   at most one retry for HTTP 429 or selected server errors. Review missing/extra
   tags in the JSON report. These results measure only the annotated categories.
   They are not a production-quality accuracy estimate.

## Then: connect Supabase

The live `alumni_profiles` schema was not provided. This package therefore creates
one separate table, **`alumni_intake_responses`**. The updated form writes here,
and the worker adds tags here. Last week's `alumni_profiles` table is untouched.
This table is an integration staging choice, not a replacement for the agreed
seven-table hub architecture. A later join/migration needs the actual profile schema.

1. Open your `alumni-hub` project in Supabase, then SQL Editor.
2. Run all of `sql/001_tagging.sql` **once**. It runs in one transaction. If the table
   already exists, stop and inspect it; do not delete it or blindly rerun the migration.
3. Run `tests/database_smoke.sql`. It tests duplicate ingestion, stale results,
   out-of-order arrivals, completion and permission restrictions. Its test writes
   are rolled back. A successful run reports a passing notice.
4. Run `python3 -m alumni_tagger configure` again. Keep the OpenAI settings and add
   your project URL and server-side secret key. Your existing working Apps Script
   uses these two values already. Do not use the publishable/anonymous key.
5. Run:

   ```bash
   python3 -m alumni_tagger check-db
   ```

All table/RPC access is restricted to `service_role`. There are no browser-facing
read policies. Later staff access needs a deliberate authorization design.

## Connect the updated Google Form

You need edit access to the team's actual updated form. This adapter attaches to
that form and never creates another form or changes its questions.

1. Make a **new standalone Apps Script project** so last week's working script remains
   available. Paste `apps_script/updated_form_to_supabase.gs` into it.
2. Add these Script Properties in Project Settings:

   | Property | Value |
   | --- | --- |
   | `FORM_ID` | From the **editor** URL: `https://docs.google.com/forms/d/FORM_ID/edit`. Do not use the `/d/e/.../viewform` public ID. |
   | `SUPABASE_URL` | Same project URL as your Python configuration. |
   | `SUPABASE_KEY` | Server-side secret key. Script editors can access it, so limit editor access to trusted maintainers. |

3. Select and run `auditForm`. It checks the actual question titles and the six
   free-text types used for tagging. Minor spacing, capitalization and curly
   apostrophes are normalized. If questions differ, it reports them; adjust
   `INTAKE_FIELDS` to match the actual titles and rerun. The copied form text did
   not include every choice option, so the adapter preserves actual selected
   values without guessing option lists.
4. Run `setupUpdatedForm` and authorize the requested form/network/trigger access.
   It installs one form-submit trigger owned by the account running setup.
   Only one team member should install this trigger; reruns remove only that
   user's matching trigger in this project.
5. Open the respondent form and submit **fake** test details, such as
   `test1@example.com`. Include a role, project, interests and skills.
6. Check `alumni_intake_responses` in Supabase. `tagging_status` should be `pending`.
   Inspect `raw_answers`, including checkbox arrays and the two named-row grids.

The script preserves all returned questions in `_original_items` as well as
mapping known fields. It does not backfill earlier submissions. Submit a new test
after setup. For an individual failed response, set `RETRY_RESPONSE_ID` to its Google
Form response ID and run `retryOneResponse`.

## Run the background worker

With a pending test response in Supabase:

```bash
python3 -m alumni_tagger worker --limit 1
```

Refresh the table. The row should become `completed`, with `tags`, `evidence`,
`model`, versions, token usage and `tagged_at` populated. Run queries from
`sql/002_demo_queries.sql` to find profiles by skills or interests.

For a short demo where the worker waits for new submissions:

```bash
python3 -m alumni_tagger worker --watch --limit 5
```

This checks every 15 seconds, claiming up to five jobs per pass. Ctrl+C stops it.
This local watch mode runs only while your terminal and computer are running.

### Automatic alumni tagging on GitHub

`autotag-alumni.yml` runs the same worker every five minutes, independently of
your computer. Each run processes up to five pending submissions with `gpt-6-luna`
and exits. An empty queue makes no OpenAI calls. Runs cannot overlap with other
runs of this workflow; database leases also protect against a local worker
claiming the same job. GitHub can delay or skip scheduled runs, so five minutes
is the requested cadence, not a delivery guarantee. Larger queues take more runs.

Required repository secrets are `SUPABASE_URL`, `SUPABASE_KEY`, and
`OPENAI_API_KEY`. The repository variable `ALUMNI_TAGGING_MODEL` can override the
model. Set `ALUMNI_TAGGING_ENABLED=false` to pause scheduled alumni tagging;
manual runs remain available. Neither variable is required for the default setup.

To check it: open **Actions → Autotag alumni → Run workflow**, set `limit` to 1,
and inspect the worker's completed/failed/stale counts. Check that a new intake
submission becomes `completed` and has tags without a terminal running.
Existing `failed` rows are not automatically retried. This workflow only tags
alumni; it does not send email or change the existing digest schedule.

The intake script never calls OpenAI. It saves the response first. The Python process
claims one row, tags it, validates output and writes back. Failed tagging does not
erase the intake. Failed jobs require review and explicit requeue with
`sql/003_retry_one.sql`; they do not consume credits in an endless retry loop.

## What gets tagged

| Output category | Source answer(s) |
| --- | --- |
| `industry` | Current role / organization / study |
| `career_stage` | Current role plus what they have done since Technovation |
| `project_domain` | Technovation project description |
| `project_built_with` | Technovation project description |
| `project_approach` | Technovation project description |
| `interests` | Topics or causes of interest |
| `skills` | Other skills |
| `story_angles` | Life/professional experience answer only |

The controlled vocabulary is in `data/taxonomy.json`: the team's **Finalized Tags** list
(version `2026-10-18-finalized-v2`, prompt `v3`). It replaced the Oct 6 draft from the
brainstorming PDF; `App` and `SMS/Messaging` replaced `Mobile App`/`Web App`, `Social Impact`
was dropped, and seven labels were added. Edit this file and increment its version when the
team changes labels. Changing the file affects new work; it does not automatically
reprocess completed records (block 4 of `sql/004_samples_and_search.sql` re-queues samples).

Only six free-text fields are sent to OpenAI. Names, email, birthdate, addresses,
language selections and the complete raw response object are excluded. If an alum
includes personal details inside one of those six answers, those details remain
in the model input. `store=false` disables Responses storage; it is not a claim of
zero provider retention. Use synthetic examples during initial testing.

Structured choices such as languages, audiences, availability and topic familiarity
are preserved, not inferred by the LLM. Birthdate remains raw; age is not inferred.
Every generated tag must carry a verbatim quote from its allowed field. This checks
traceability, not semantic truth. Human review and live evaluation still matter,
especially for negation, aspirations and identity-related story labels. Story identity
labels require explicit self-description; the model must not infer them from names,
origin, languages or participation in Technovation.

## Demonstrate completion at the meeting

1. Show a fake updated-form submission arriving as `pending` in Supabase.
2. Run the worker and show it becomes `completed` with understandable tags.
3. Show evidence for two tags and run a query for `Python` or `AgTech`.
4. Submit the same fake email with a changed skill or interest. The same row should
   become pending, increase its revision and clear its old tags. Run the worker again.
5. Show the live evaluation report, including errors and limitations.
6. Confirm the final tag vocabulary with Kayden/Pragya and agree how to merge the
   staging intake into the existing profile schema with Junnie.

## Import job listings and tag opportunities

Two tools fill the Supabase `opportunities` table with internships and keep it current:

- `job_import` copies listings from a GitHub job-list repo (default
  [SimplifyJobs/Summer2027-Internships](https://github.com/SimplifyJobs/Summer2027-Internships)).
  Every saved `url` is the employer's own posting, never a link through Simplify or
  another list's site.
- `opportunities` tags opportunities whose `tags` are still empty, using Claude.

### One-time setup

1. Put the keys in `.env.local` in this folder (Git ignores it), one `NAME=value` per line:

   ```
   SUPABASE_URL=https://YOUR-PROJECT.supabase.co
   SUPABASE_KEY=sb_secret_...
   ANTHROPIC_API_KEY=sk-ant-...
   ANTHROPIC_WORKSPACE_ID=wrkspc_...   # only for a user-level key (starts sk-ant-usr-)
   ANTHROPIC_MODEL=claude-opus-5-5     # optional; claude-haiku-5-5 is much cheaper
   ```

   The commands read `.env.local` themselves; there's nothing to `source` or `export`.
2. Install the Claude SDK (only the tagger needs it): `pip3 install anthropic`
3. On a Mac with Python from python.org, if you see `CERTIFICATE_VERIFY_FAILED`, run
   `open "/Applications/Python 3.11/Install Certificates.command"` once (use your Python
   version), or `export SSL_CERT_FILE=/etc/ssl/cert.pem` in each terminal.
4. Run `sql/009_internship_type.sql` once in the Supabase SQL editor. It adds
   `internship` to the table's allowed `type` values without dropping existing ones.
5. Run `sql/010_date_posted.sql` once. It adds a `date_posted` column (the day the list
   says the job was posted) and fills it in for rows already imported from SimplifyJobs and
   other `listings.json` lists. README-table lists have no reliable dates, so theirs stay empty.
6. Run `sql/013_posting_text.sql` once. It adds a `posting_text` column for the employer's
   full job posting (see [Full job postings](#full-job-postings)).

### Import listings

```bash
python3 -m alumni_tagger.job_import --dry-run            # preview counts and 5 rows; writes nothing
python3 -m alumni_tagger.job_import --limit 50           # add the 50 newest listings not imported yet
python3 -m alumni_tagger.job_import                      # add every open listing
python3 -m alumni_tagger.job_import --status active      # new rows go live without review
python3 -m alumni_tagger.job_import --max-age-days 60    # only what Simplify's README shows
```

Re-running is safe. Each run adds only listings not imported before, refreshes the text of
ones the list edited, and sets `status = 'expired'` on ones the list closed. Existing rows
keep their `status` and `tags`. New rows are `pending` unless you pass `--status active`.
To make pending imports live, run in the Supabase SQL editor (change the source to match):

```sql
update opportunities set status = 'active'
where source = 'simplify_summer2027' and status = 'pending';
```

### Full job postings

Job lists only give a title, company, location and category, which leaves the tagger little
to quote (usually just "Job Searching" and an industry). So the importer also saves the
employer's full posting in `posting_text`, for links on these hiring sites, which publish
postings as public JSON: Workday, Greenhouse, Ashby, Lever and SmartRecruiters (about 55% of
Simplify's listings). Other sites (iCIMS, Oracle, company career pages) keep the short text.

New listings get their posting when they're added. Each run also fetches up to 200 saved
open rows that don't have one yet, so a site that was down is tried again the next day.
Workday allows about one request a second, so 200 take a few minutes. To catch up at once:

```bash
python3 -m alumni_tagger.job_import --fill-postings 2000   # ~25 minutes for every saved row
```

In `posting_text`, empty means the site says the job is gone; `null` means not fetched yet.
Rows tagged before they had a posting keep their old tags. To retag them, clear their tags
and the tagger picks them up again:

```sql
update opportunities set tags = '{}'
where source = 'simplify_summer2027' and status <> 'expired' and posting_text <> '';
```

### Switch to a different job list

Pass `--repo owner/name` for any public GitHub repo:

```bash
python3 -m alumni_tagger.job_import --repo SimplifyJobs/Summer2028-Internships --dry-run
python3 -m alumni_tagger.job_import --repo vanshb03/Summer2027-Internships --limit 50
python3 -m alumni_tagger.job_import --repo negarprh/Canadian-Tech-Internships-2027
python3 -m alumni_tagger.job_import --repo SimplifyJobs/New-Grad-Positions
```

Always start with `--dry-run`: it shows how many listings were found and how many were
skipped. The rest is worked out from the repo:

| What | How |
| --- | --- |
| Format | `.github/scripts/listings.json` if the repo has one (Simplify's format, also used by vanshb03); otherwise the README table with Company, Role, Location and an apply link. A 🔒 row counts as closed and `↳` repeats the company above. Force one with `--format listings` or `--format readme`. |
| Term | From the repo name: `Summer2028-Internships` keeps only "Summer 2028" listings. A name without a season and year keeps everything. Override with `--term "Fall 2026"`, or `--term ""` for all. Data-file repos only; README tables aren't filtered by term. |
| `type` | `internship` if the repo name contains "Intern", otherwise `job`. |
| `source` | `simplify_<term>` for SimplifyJobs repos, otherwise `<owner>_<term or repo name>`, e.g. `vanshb03_summer2027`. Each repo's rows are tracked and expired separately, so lists never overwrite each other. The same job on two lists appears twice. |
| Links | Tracking parameters are removed. Links through a shortener (`go.vansh.nyc`, `bit.ly`, ...) are followed to the employer's page when the listing is first added. Links that only lead to a list's own site are skipped. |

Lists checked in November 2026:

| Repo | Works? |
| --- | --- |
| SimplifyJobs/Summer2027-Internships, SimplifyJobs/New-Grad-Positions | Yes (data file) |
| vanshb03/Summer2027-Internships, vanshb03/New-Grad-2027 | Yes (data file; links resolved through go.vansh.nyc) |
| negarprh/Canadian-Tech-Internships-2027 | Yes (README table) |
| zshah101/Automated-List-Of-Summer-2027-and-Fall-2026-Tech-Internships | Yes (README table) |
| zapplyjobs/* | No: every link goes through zapply.jobs, which hides the employer's link |
| northwesternfintech/2027QuantInternships | No: not a Company/Role table; the run stops without changing anything |

### Import federal internships from USAJOBS

`alumni_tagger/usajobs.py` adds federal **Pathways internships** (hiring path `student`,
type `internship`) and **Recent Graduates** jobs (`graduates`, type `job`) from the free
USAJOBS Search API. Get a key at developer.usajobs.gov, then add two values to `.env.local`
or `config.local.json` (and as repository secrets for the workflow):

| Setting | Value |
| --- | --- |
| `USAJOBS_API_KEY` | The key USAJOBS emailed you |
| `USAJOBS_EMAIL` | The exact email you requested it with (USAJOBS checks it) |

```bash
python3 -m alumni_tagger.usajobs --dry-run          # preview, no writes
python3 -m alumni_tagger.usajobs --limit 20         # add 20 as pending
python3 -m alumni_tagger.usajobs                    # add all open listings
```

Rows use `source = usajobs` and the announcement id, so re-runs never duplicate. Each row
gets its closing date as `deadline`; listings that close or disappear are expired. Blank
fields are listed in `missing_fields` for an admin to fill in.

### Import AmeriCorps national service positions

`alumni_tagger/americorps.py` reads the public My AmeriCorps listing search
(my.americorps.gov). No key or account is needed. It saves each position as type
`volunteer` with `source = americorps`, opens each new listing's page for its duties, benefits
and skills, and never saves the contact name, email or phone shown there.

```bash
python3 -m alumni_tagger.americorps --dry-run           # preview, no writes
python3 -m alumni_tagger.americorps --limit 20          # add 20 as pending
python3 -m alumni_tagger.americorps --areas T,E,EB      # Technology, Education, Business
```

It searches Technology and Education by default (about 650 listings). It waits a second
between requests, so a full first import takes about 15 minutes. Listings that say they
accept applications until a far-off year (some say 4046) are saved as rolling, with no deadline.

### How alumni are matched to opportunities

`top_opportunities_for_alum(alum_id)` picks each digest's opportunities. The current version is
`sql/017_matching_v3.sql` (run the whole file once in the SQL editor; it replaces 012 and 014).
All the rules live in **`data/matching_rules.json`**; `alumni_tagger/matching.py` is the Python
copy, and the SQL file is generated from the same rules, so the two can't drift apart.

- **Tags:** the alum's AI tags (interests, skills, industry) **plus tags read straight from
  checkbox answers**: expertise areas (Healthcare → Healthcare, HealthTech...), topics they're
  deeply or moderately experienced in (Engineering → Software Engineering...), and the kinds of
  opportunities they want (Volunteering, Mentoring). Each shared tag scores 2, or 1 if it's
  generic (Teamwork/Collaboration, Leadership, Job Searching...). A match needs 2 points.
- **Fresh:** expired listings and passed deadlines are skipped. **Jobs and internships must be
  posted in the last 30 days** (or, with no posting date, have a future deadline or have been
  imported in the last 30 days).
- **Career level:** jobs and internships get a level from the type and title: intern
  (internships, co-ops), senior (Senior, Staff, Lead, Manager, Director...), entry (New Grad,
  Junior, Associate, Fellow...) or any. Students get intern/entry/any; early career entry/any;
  experienced alumni and founders any/senior; no career stage yet intern/entry/any.
- **Location** (from "current location" on the form): alumni outside the US only get listings
  in their own country, remote listings not limited to the US, or listings with no location.
  USAJOBS, AmeriCorps and Pathways are US-only and never go to them. US alumni don't get
  listings that are only abroad, and listings in their city or state get 1 extra point.
- **What they asked for:** if they ticked kinds of opportunities (Jobs, Internships,
  Volunteering, Mentoring, Events, Speaking) and some matches are of those kinds, only those
  are sent.
- **Variety:** at most 3 of one type in a digest while other types are available; equal scores
  take turns between sources. "Why we picked it" lists specific tags first.
- **Links:** right before a digest is built, each match's link is opened; gone jobs are
  skipped (and, when really sending, expired) and the next match takes their place. The
  **Check opportunity links** workflow sweeps every open listing on Sundays
  (`python3 -m alumni_tagger.links --dry-run` to try it locally).

To change a rule, edit `data/matching_rules.json`, run
`python3 -m alumni_tagger.matching --write-sql`, and run `sql/017_matching_v3.sql` again in
Supabase. `tests/matching_cases.json` holds cases both must agree on:
`python3 -m unittest tests.test_matching` checks the Python (and that the SQL file is up to
date), and `node tests/test_matching_sql.cjs` (after `npm install --no-save
@electric-sql/pglite`) runs the SQL on the same cases. After changing a rule on purpose,
`PYTHONPATH=. python3 tests/test_matching.py --update` rewrites the expected results; check
the diff by eye.

### Send the digest emails

`alumni_tagger/send_digest.py` emails each alum their top opportunities (the same email as the
digest preview) through a Gmail account. Run `sql/011_digest_sending.sql` once first. Settings:

| Setting | Value |
| --- | --- |
| `DIGEST_FROM_EMAIL` | The Gmail address, e.g. `technovationpilot@gmail.com` |
| `DIGEST_EMAIL_PASSWORD` | That account's 16-character **app password**, no spaces |

```bash
python3 -m alumni_tagger.send_digest                          # preview: who would get what
python3 -m alumni_tagger.send_digest --test-to you@x.com --max 3   # copies to you only
python3 -m alumni_tagger.send_digest --send --only alum@x.com      # one real alum
python3 -m alumni_tagger.send_digest --send                        # everyone due
```

Nothing is emailed without `--send` or `--test-to`. Real sends are saved in `digest_deliveries`,
so nobody gets a second digest within 13 days or an opportunity they were already sent. Every
email has an unsubscribe link; before each run the inbox is checked for emails with
"unsubscribe" in the subject, and those people are added to `digest_unsubscribes` and skipped.

### Tag opportunities

```bash
python3 -m alumni_tagger.opportunities --limit 3    # small test first
python3 -m alumni_tagger.opportunities --limit 50
```

It tags rows whose `tags` are empty and whose `status` isn't `expired`, newest first.
Tags must come from `data/taxonomy.json` and quote the listing (title, description, or the
full posting in `posting_text`) word for word. A tag whose quote isn't word for word is
dropped and the row's other tags are kept; a row whose output is malformed stays untagged
and is retried on the next run.

It uses OpenAI by default, with the same `OPENAI_API_KEY` as alumni tagging:

| Setting | Effect |
| --- | --- |
| `OPENAI_API_KEY` | Required for the default OpenAI tagger |
| `OPPORTUNITY_MODEL` | Optional. Default `gpt-4.1-nano`, OpenAI's cheapest model with structured outputs. Try `gpt-4.1-mini` if tags look sloppy. |
| `OPPORTUNITY_PROVIDER` | Optional. `claude` switches to Claude: then `pip install anthropic` and set `ANTHROPIC_API_KEY` (plus `ANTHROPIC_WORKSPACE_ID` for a user-level key). |

### Run it automatically on GitHub

These workflows in `.github/workflows/` run from the `main` branch once merged:

| Workflow | When | Needs these repository secrets |
| --- | --- | --- |
| Import job listings (`import-job-listings.yml`) | Daily at 13:05 UTC, adding every new listing as `pending`. Also manual: Actions → Run workflow (default 50, with repo and status options). | `SUPABASE_URL`, `SUPABASE_KEY` |
| Import USAJOBS (`import-usajobs.yml`) | 1st and 15th of each month at 13:25 UTC (about every two weeks). Manual runs default to a 25-row dry run. `USAJOBS_IMPORT_ENABLED = false` turns the schedule off. | `SUPABASE_URL`, `SUPABASE_KEY`, `USAJOBS_API_KEY`, `USAJOBS_EMAIL` |
| Import AmeriCorps (`import-americorps.yml`) | Manual runs only (scheduled collection is in `collect-opportunities.yml`). Defaults to a 25-row dry run of Technology and Education. `AMERICORPS_IMPORT_ENABLED = false` pauses the scheduled collection. | `SUPABASE_URL`, `SUPABASE_KEY` |
| Send digests (`send-digests.yml`) | 3rd and 17th at 16:45 UTC, **only when the repository variable `DIGEST_SENDING` is `on`**. Manual runs choose preview, test (copies to `test_to`) or send. | `SUPABASE_URL`, `SUPABASE_KEY`, `DIGEST_FROM_EMAIL`, `DIGEST_EMAIL_PASSWORD` |
| Autotag opportunities (`autotag-opportunities.yml`) | Hourly, 25 rows per run (GitHub skips some hourly runs when it's busy). While untagged rows remain, each run starts the next one itself, 200 rows at a time, up to 15 in a row; it stops once a run tags nothing. The every-two-weeks collection also starts it as soon as new listings arrive. | `SUPABASE_URL`, `SUPABASE_KEY`, `OPENAI_API_KEY`; optional `OPPORTUNITY_MODEL`. For Claude instead: `OPPORTUNITY_PROVIDER` = `claude` plus `ANTHROPIC_API_KEY` (and `ANTHROPIC_WORKSPACE_ID` for a user-level key) |

Daily import settings are repository **variables** (Settings → Secrets and variables →
Actions → Variables tab). None exist by default, and none are needed:

| Variable | Effect |
| --- | --- |
| `JOB_IMPORT_ENABLED` | `false` skips the daily run; manual runs still work. Set `true` or delete it to turn it back on. CLI: `gh variable set JOB_IMPORT_ENABLED --body false` |
| `JOB_LIST_REPO` | Which repo the daily run imports, e.g. `SimplifyJobs/Summer2028-Internships`. Default `SimplifyJobs/Summer2027-Internships`. CLI: `gh variable set JOB_LIST_REPO --body owner/name` |

The daily run imports one repo. GitHub pauses scheduled workflows after 60 days with no
commits to a public repo; turn it back on from the Actions tab.

## Troubleshooting

| Symptom | Next action |
| --- | --- |
| No new raw row | Apps Script → Executions. Confirm an `onUpdatedFormSubmit` trigger run and inspect its HTTP status. Run `auditForm` again. |
| Handler says it needs an event | Submit the actual form; do not click Run on `onUpdatedFormSubmit`. |
| HTTP 401/403 | Check the API key and its permissions. For Supabase use the server-side key. |
| HTTP 404 | Check migration/table/RPC existence, project URL or OpenAI model availability. |
| OpenAI 429 | Check API billing/quota/rate limit. Fix it, then requeue the failed test row. |
| `failed`, `ValidationError` | Review the input and run a local `tag` command to reproduce without changing the DB. Review any mismatched quote or unsupported output. |
| Claude 400 "not scoped to a workspace" | The key is user-level (`sk-ant-usr-`). Add `ANTHROPIC_WORKSPACE_ID=wrkspc_...` to `.env.local`, or use a workspace key (`sk-ant-api03-`). |
| Import says "No job table found" | That repo's README has no table with Company and Role columns. It isn't supported; nothing was changed. |
| Import finds 0 open, all skipped | The list's links all go through its own site (like zapply.jobs), so there's no employer link to save. |
| Supabase 400 on import with `opportunities_type_check` | Run `sql/009_internship_type.sql`. |
| Supabase 400 on import mentioning `date_posted` | Run `sql/010_date_posted.sql`. |
| Supabase 400 on import or tagging mentioning `posting_text` | Run `sql/013_posting_text.sql`. |
| OpenAI 404 when tagging | The key can't use that model. Set `OPPORTUNITY_MODEL`, e.g. `gpt-4.1-mini`. |
| `processing` after terminal closes | Lease expires after 10 minutes. Another worker run can reclaim it; three interrupted claims move it to failed. |
| Same email changed but old tags appear | The new submission must reach this table. Check its `revision` and `submitted_at`. Completed-query examples exclude pending rows. |

For custom local input, create a JSON file with keys such as `skills`, `interests`,
`project` and `current_role`, then run:

```bash
python3 -m alumni_tagger tag my_answers.json --out output/my_tags.json
```

Never share `config.local.json`. Share the code, sanitized outputs and test findings.
Use a separate team API key before a real pilot. Form-provided email is an identifier,
not verified identity; public profile updates need authentication before production.

## Files and references

- `alumni_tagger/core.py`: input selection, prompt, schema, validation.
- `alumni_tagger/clients.py`: OpenAI Responses and Supabase REST calls.
- `alumni_tagger/worker.py`: background job processing.
- `alumni_tagger/__main__.py`: command-line entry point.
- `alumni_tagger/job_import.py`: imports listings from GitHub job-list repos.
- `alumni_tagger/opportunities.py`: tags opportunities with Claude.
- `.github/workflows/`: alternate-Monday collection and hourly opportunity tagging.
- `data/`: taxonomy, full form question mapping, sample/edge-case inputs.
- `sql/`: additive migration, search examples, explicit retry.
- `apps_script/`: updated-form intake adapter.
- `tests/`: offline Python tests, optional Node adapter test, database smoke test.
- `docs/PLAN.md`: implementation decisions and integration boundaries.

Source requirements: October 6 Meeting 5 notes (pages 3–4); Technovation
Questionaire Brainstorming (pages 3–4 and 7–9); updated form text supplied in chat.

Official references checked during implementation:
- [OpenAI structured outputs](https://developers.openai.com/api/docs/guides/structured-outputs)
- [GPT-4.1 mini model](https://developers.openai.com/api/docs/models/gpt-4.1-mini)
- [Supabase row-level security](https://supabase.com/docs/guides/database/postgres/row-level-security)
- [Google Forms ItemResponse, including grid response ordering](https://developers.google.com/apps-script/reference/forms/item-response)


## Integrated source collection

`python3 -m alumni_tagger.pathways --limit 3` previews Pathways HTML listings.
Add `--write` to insert eligible, non-expired candidates as pending with empty tags.
`alumni_tagger.opportunities` remains the team's Claude auto-tagger. The collector's
keyword suggestions stay in the local preview; they do not block Claude processing.
See [Pathways details](docs/PATHWAYS_SCRAPER.md).

The **Collect opportunities every two weeks** workflow runs all four sources
(Simplify, Pathways, USAJOBS, AmeriCorps) on alternate Mondays at 13:05 UTC, starting Nov 16, 2026.
A weekly cron plus an anchored 14-day check gives Nov 16, Nov 30, Dec 14, Dec 28,
and Jan 11, rather than the uneven first/fifteenth-of-month interval.
Manual workflow runs bypass the date gate; they default to preview mode. The old
source-specific workflows are manual-only to avoid duplicate schedules.
Existing JOB_IMPORT_ENABLED and USAJOBS_IMPORT_ENABLED pause variables still apply;
PATHWAYS_IMPORT_ENABLED=false pauses Pathways scheduled collection, and
AMERICORPS_IMPORT_ENABLED=false pauses AmeriCorps.

Collection needs SUPABASE_URL and SUPABASE_KEY in repository Actions secrets;
USAJOBS additionally needs USAJOBS_API_KEY and USAJOBS_EMAIL. Hourly tagging needs
ANTHROPIC_API_KEY and, for a user-level key, ANTHROPIC_WORKSPACE_ID. Missing model
credentials block tagging, not collection. Never paste secrets into source or logs.
Simplify JSON preserves the posted date in description; the README fallback now
also preserves the source's Date Posted/Age cell verbatim without inventing a year.
All new rows remain pending for staff to review before activation.

## First digest after alumni intake

The form's existing Apps Script connector can start **Process intake and first
digest** (`intake-digest.yml`) after saving a response. Its only workflow input
is the Supabase profile UUID; answers, names, and email addresses remain in
Supabase. GitHub tags that profile, finds matches, checks unsubscribe and prior
send records, and sends the first digest. If no opportunities match, the first
email confirms that the profile is ready rather than leaving the user waiting.
Later recurring digests still use the separate sender.

Deployment order:
1. Apply `sql/015_intake_delivery.sql` to the existing Supabase project.
2. Merge this workflow to `main`. It uses the existing Supabase, OpenAI and Gmail
   repository secrets and defaults to the low-cost `gpt-6-luna` model.
3. Update the existing **Alumni Hub Update** Apps Script project with
   `apps_script/updated_form_to_supabase.gs`. Keep its existing form-submit trigger
   and Script Properties. Do not create another intake trigger.
4. In that private script's properties, save `GITHUB_INTAKE_TOKEN`: a fine-grained
   GitHub token restricted to `kingaryaprince/technovation-tagger` with **Actions:
   read and write**. It must never be in source control, the form, or public logs.
   Project editors can read Script Properties, so keep this standalone project private.
5. Run `setupIntakeDigestRetry` once. Set `INTAKE_DIGEST_ENABLED=true` only when
   ready to enable first-digest email for future form submissions.

Manual verification: run the workflow for a test profile in `preview` mode
(default), then `test` mode with one approved test inbox. Test sends do not record
real deliveries. Finally use `send` for that test profile and replay it: the first
run sends once; the replay reports `already_sent`. The existing bulk sender is
not automatically enabled and historical profiles are never swept by this flow.

GitHub dispatch normally starts more promptly than cron but has no latency SLA.
The script keeps a durable queue of profile UUIDs until delivery is recorded;
a five-minute Apps Script timer checks for missed/canceled GitHub runs and
re-dispatches at most one queued profile per pass, with a ten-minute cooldown
and twelve-attempt limit. This also recovers GitHub concurrency cancellations.
Set `INTAKE_DIGEST_ENABLED=false` to pause dispatch without losing intake data.

`intake_digest_attempts` reserves each profile's first email before SMTP sends.
A crash or uncertain SMTP result leaves `sending` / `review_required`, stopping
automatic replay. An operator must check Gmail's sent folder and delivery history
before clearing a reservation. SMTP cannot guarantee exactly-once delivery across
a network failure. Failed tagging likewise requires explicit review/requeue;
no email is sent using incomplete tags. If the GitHub token expires or dispatch
fails, intake stays saved and the trigger reports an error instead of claiming
that an email was delivered.
