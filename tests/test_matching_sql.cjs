// Checks top_opportunities_for_alum (sql/017_matching_v3.sql) against
// tests/matching_cases.json, the same cases matching.rank() is tested on.
// Optional developer test using an ephemeral PostgreSQL engine:
//   npm install --no-save @electric-sql/pglite
//   node tests/test_matching_sql.cjs
// PGLITE_MODULE can point to an already installed package outside this project.
const {PGlite} = require(process.env.PGLITE_MODULE || '@electric-sql/pglite');
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const root = path.join(__dirname, '..');

(async () => {
  const db = new PGlite();
  const cases = JSON.parse(fs.readFileSync(path.join(__dirname, 'matching_cases.json'), 'utf8'));
  // Only the columns the function reads.
  await db.exec(`
    create table alumni_intake_responses (id uuid primary key default gen_random_uuid(),
      tags jsonb, raw_answers jsonb);
    create table opportunities (
      id uuid primary key default gen_random_uuid(), title text, type text, organization text,
      url text, deadline date, rolling boolean, status text, source text, tags text[],
      location text, remote boolean, date_posted date, created_at timestamptz,
      description text);`);
  // A UN row saved before the languages column existed: 017 backfills it from the description.
  await db.query(`insert into opportunities (title, type, source, status, tags, location, description, created_at)
                  values ('Backfilled', 'volunteer', 'unv', 'pending', '{Www A,Www B}', 'Online',
                          E'Translate posters.\\nLanguages: Portuguese, Spanish\\nTask: x', now())`);
  // 012, 014, then 017 replaces them, as in Supabase.
  for (const file of ['012_top_opportunities.sql', '014_better_matching.sql', '017_matching_v3.sql']) {
    await db.exec(fs.readFileSync(path.join(root, 'sql', file), 'utf8'));
  }
  for (const o of cases.opportunities) {
    await db.query(
      `insert into opportunities (title, type, source, status, tags, location, remote,
                                  deadline, date_posted, created_at)
       values ($1, $2, $3, $4, $5, $6, $7,
               current_date + $8::int, current_date - $9::int, now() - $10::int * interval '1 day')`,
      [o.title, o.type, o.source, o.status || 'pending', o.tags, o.location, o.remote,
       o.deadline_in_days, o.posted_days_ago, o.created_days_ago]);
  }
  let checks = 0;
  for (const [name, alum] of Object.entries(cases.alumni)) {
    const id = (await db.query(
      'insert into alumni_intake_responses (tags, raw_answers) values ($1, $2) returning id',
      [alum.tags ?? null, alum.answers ?? null])).rows[0].id;
    const rows = (await db.query('select * from top_opportunities_for_alum($1, 10)', [id])).rows;
    assert.deepEqual(rows.map(r => [r.title, r.score, r.matched_tags]), cases.expected[name], name);
    checks++;
  }
  // Default limit is 5.
  const student = (await db.query(`select id from alumni_intake_responses
                                   where raw_answers ->> 'current_location' = 'San Diego, CA, USA'`)).rows[0].id;
  assert.equal((await db.query('select * from top_opportunities_for_alum($1)', [student])).rows.length, 5);
  checks++;
  // Location columns come back for the email.
  const first = (await db.query('select * from top_opportunities_for_alum($1, 1)', [student])).rows[0];
  assert.equal(first.location, 'Los Angeles, CA');
  checks++;
  // Helpers agree with matching.place() on a few inputs.
  const places = {
    'San Diego, CA, USA': ['us', 'san diego', 'CA'], 'Austin, Texas': ['us', 'austin', 'TX'],
    'Accra, Ghana': ['ghana', 'accra', null], 'London, UK': ['united kingdom', 'london', null],
    'Somewhere': [null, null, null], 'Santiago de Chile ': ['chile', null, null],
    'Lagos Nigeria': ['nigeria', null, null], 'Seoul, Republic of Korea': ['korea', 'seoul', null]};
  for (const [text, want] of Object.entries(places)) {
    const p = (await db.query('select * from match_place($1)', [text])).rows[0];
    assert.deepEqual([p.country, p.city, p.state], want, text);
    checks++;
  }
  // Online and worldwide listings reach alumni abroad; US-only ones don't (matching.location_ok).
  for (const where of ['Online', 'Worldwide', 'Online (US only)', 'Austin, TX']) {
    await db.query(`insert into opportunities (title, type, source, status, tags, location, created_at)
                    values ($1, 'volunteer', 'test', 'pending', '{Zzz A,Zzz B}', $1, now())`, [where]);
  }
  for (const [home, want] of [['Santiago de Chile', ['Online', 'Worldwide']],
                              ['Austin, USA', ['Austin, TX', 'Online', 'Online (US only)', 'Worldwide']]]) {
    const abroad = (await db.query(
      `insert into alumni_intake_responses (tags, raw_answers)
       values ('{"skills": ["Zzz A", "Zzz B"]}', jsonb_build_object('current_location', $1::text))
       returning id`, [home])).rows[0].id;
    const got = (await db.query('select title from top_opportunities_for_alum($1, 10)', [abroad]))
      .rows.map(r => r.title).sort();
    assert.deepEqual(got, want, home);
    checks++;
  }
  // Deadline sources (ORISE) stay until their deadline; others need a posting in the last 30 days.
  for (const src of ['orise', 'other']) {
    await db.query(`insert into opportunities (title, type, source, status, tags, location,
                                               deadline, date_posted, created_at)
                    values ($1, 'internship', $1, 'pending', '{Yyy A,Yyy B}', 'Washington, DC',
                            current_date + 30, current_date - 90, now())`, [src]);
  }
  for (const [home, want] of [['Austin, USA', ['orise']], ['Accra, Ghana', []]]) {
    const alum = (await db.query(
      `insert into alumni_intake_responses (tags, raw_answers)
       values ('{"skills": ["Yyy A", "Yyy B"], "career_stage": ["Student"]}',
               jsonb_build_object('current_location', $1::text)) returning id`, [home])).rows[0].id;
    const got = (await db.query('select title from top_opportunities_for_alum($1, 10)', [alum]))
      .rows.map(r => r.title).sort();
    assert.deepEqual(got, want, 'deadline source, ' + home);
    checks++;
  }
  // Language: listings that name languages go only to alumni who speak all of them (blanks not checked).
  const back = (await db.query(`select languages from opportunities where title = 'Backfilled'`)).rows[0];
  assert.deepEqual(back.languages, ['Portuguese', 'Spanish']);
  checks++;
  await db.query(`insert into opportunities (title, type, source, status, tags, location, languages, created_at)
                  values ('Needs English', 'volunteer', 'unv', 'pending', '{Www A,Www B}', 'Online', '{English}', now()),
                         ('Needs nothing', 'volunteer', 'unv', 'pending', '{Www A,Www B}', 'Online', null, now())`);
  for (const [speaks, want] of [['Arabic (Darija), French, English', ['Needs English', 'Needs nothing']],
                                ['Español', ['Needs nothing']],
                                ['Português, Español', ['Backfilled', 'Needs nothing']],
                                ['', ['Backfilled', 'Needs English', 'Needs nothing']]]) {
    const alum = (await db.query(
      `insert into alumni_intake_responses (tags, raw_answers)
       values ('{"skills": ["Www A", "Www B"]}',
               jsonb_build_object('current_location', 'Casablanca, Morocco', 'languages', $1::text))
       returning id`, [speaks])).rows[0].id;
    const got = (await db.query('select title from top_opportunities_for_alum($1, 10)', [alum]))
      .rows.map(r => r.title).sort();
    assert.deepEqual(got, want, 'languages: ' + speaks);
    checks++;
  }
  // The same listing imported twice appears once (its best score), and ties end on id, so the
  // same five come back every time even when a whole import shares one created_at.
  await db.query(`insert into opportunities (id, title, type, organization, source, status, tags, location, created_at)
                  values ('00000000-0000-0000-0000-000000000002', 'Twin', 'volunteer', 'Acme', 'x', 'pending', '{Yy A,Yy B}', 'Online', '2026-01-01'),
                         ('00000000-0000-0000-0000-000000000001', ' twin ', 'volunteer', 'ACME', 'x', 'pending', '{Yy A,Yy B,Yy C}', 'Online', '2026-01-01'),
                         ('00000000-0000-0000-0000-000000000003', 'Twin', 'volunteer', 'Other org', 'x', 'pending', '{Yy A,Yy B}', 'Online', '2026-01-01')`);
  const twinAlum = (await db.query(
    `insert into alumni_intake_responses (tags, raw_answers)
     values ('{"skills": ["Yy A", "Yy B", "Yy C"]}', '{}') returning id`)).rows[0].id;
  const twins = (await db.query('select opportunity_id, score from top_opportunities_for_alum($1, 10)', [twinAlum])).rows;
  assert.deepEqual(twins.map(r => [r.opportunity_id.slice(-1), r.score]), [['1', 6], ['3', 4]]);
  checks++;
  for (let i = 0; i < 6; i++) {
    await db.query(`insert into opportunities (id, title, type, source, status, tags, location, created_at)
                    values ($1, $2, 'volunteer', 'x', 'pending', '{Zz A,Zz B}', 'Online', '2026-01-01')`,
                   [`00000000-0000-0000-0000-00000000010${5 - i}`, 'Tie ' + i]);
  }
  const tieAlum = (await db.query(
    `insert into alumni_intake_responses (tags, raw_answers)
     values ('{"skills": ["Zz A", "Zz B"]}', '{}') returning id`)).rows[0].id;
  const ties = (await db.query('select opportunity_id from top_opportunities_for_alum($1)', [tieAlum])).rows;
  assert.deepEqual(ties.map(r => r.opportunity_id.slice(-3)), ['100', '101', '102', '103', '104']);
  checks++;
  console.log(`matching SQL: ${checks} checks passed`);
  await db.close();
})().catch(err => { console.error(err); process.exit(1); });
