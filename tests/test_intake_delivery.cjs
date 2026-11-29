const {PGlite} = require(process.env.PGLITE_MODULE || '@electric-sql/pglite');
const fs = require('node:fs');
const assert = require('node:assert/strict');
(async()=>{
 const db = new PGlite();
 try {
  await db.exec('create role anon; create role authenticated; create role service_role bypassrls; grant usage on schema public to service_role;');
  for (const file of ['001_tagging.sql','011_digest_sending.sql','015_intake_delivery.sql']) {
   await db.exec(fs.readFileSync(__dirname+'/../sql/'+file,'utf8'));
  }
  // Reapplying the additive migration must be safe.
  await db.exec(fs.readFileSync(__dirname+'/../sql/015_intake_delivery.sql','utf8'));
  const ingest=async(email)=>(await db.query("select public.ingest_alumni_intake($1,'Test','{}','test',now()) as id",[email])).rows[0].id;
  const a=await ingest('one@example.invalid'), b=await ingest('two@example.invalid');
  const claim=(await db.query('select * from public.claim_alumni_tagging_by_id($1)',[b])).rows[0];
  assert.equal(claim.id,b);
  assert.equal((await db.query('select tagging_status from public.alumni_intake_responses where id=$1',[a])).rows[0].tagging_status,'pending');
  assert.equal((await db.query('select * from public.claim_alumni_tagging_by_id($1)',[b])).rows.length,0);
  assert.equal((await db.query("select public.reserve_intake_digest($1,1,'message') as ok",[a])).rows[0].ok,false);
  await db.query("update public.alumni_intake_responses set tagging_status='completed' where id=$1",[b]);
  const reserve=async(id,rev=1)=>(await db.query("select public.reserve_intake_digest($1,$2,'message') as ok",[id,rev])).rows[0].ok;
  assert.equal(await reserve(b,2),false); // stale revision
  assert.equal(await reserve(b),true);
  assert.equal(await reserve(b),false); // replay / second claimant
  await db.query("update public.intake_digest_attempts set status='review_required' where response_id=$1",[b]);
  assert.equal(await reserve(b),false); // uncertain delivery must never auto retry
  await db.query("update public.alumni_intake_responses set tagging_status='completed' where id=$1",[a]);
  await db.query("insert into public.digest_deliveries(response_id,email) values($1,'one@example.invalid')",[a]);
  assert.equal(await reserve(a),false); // historical real send
  const c=await ingest('stop@example.invalid');
  await db.query("update public.alumni_intake_responses set tagging_status='completed' where id=$1",[c]);
  await db.query("insert into public.digest_unsubscribes(email) values('stop@example.invalid')");
  assert.equal(await reserve(c),false);
  for(const role of ['anon','authenticated']){
   await db.exec('set role '+role);
   await assert.rejects(db.query('select * from public.intake_digest_attempts'), /permission denied/);
   await assert.rejects(db.query('select public.reserve_intake_digest($1,1,\'x\')',[a]), /permission denied/);
   await assert.rejects(db.query('select * from public.claim_alumni_tagging_by_id($1)',[a]), /permission denied/);
   await db.exec('reset role');
  }
  console.log('Intake delivery SQL passed: targeted claim, migration replay, stale revision, duplicate/ambiguous delivery, prior send, unsubscribe, access restrictions.');
 }finally{await db.close();}
})().catch(e=>{console.error(e.message);process.exitCode=1;});
