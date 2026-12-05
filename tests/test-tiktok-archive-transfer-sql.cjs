const assert = require('node:assert/strict');
const fs = require('node:fs');
const {createHash} = require('node:crypto');
const {PGlite} = require('../beintaskbot-main/.support-test-deps/node_modules/@electric-sql/pglite');
const hash = v => createHash('sha256').update(v).digest('hex');
const source = fs.readFileSync(require('node:path').join(__dirname,'../scripts/tiktok-archive-transfer.py'),'utf8');
const sql = fs.readFileSync(require('node:path').join(__dirname,'../scripts/tiktok-archive-transfer-schema.sql'),'utf8');
const [insertSql, readSql] = [...source.matchAll(/cur\.execute\("""(.*?)""",/gs)].map(m=>{
  let i=0;
  return m[1].replace(/%s/g,() => '$'+ (++i));
});
async function main() {
  const db=new PGlite();
  await db.exec(sql);
  const tenant='a6d00000-0000-4000-8000-000000000001', account='a6d00000-0000-4000-8000-000000000003';
  const expires=new Date(Date.now()+86400000).toISOString();
  const archive=Buffer.from('synthetic sqlite'), manifest=Buffer.from('synthetic manifest');
  const archhash=hash(archive), manhash=hash(manifest);
  await db.exec('CREATE TEMP TABLE scoped_tiktok_transfer_input (manifest bytea, archive bytea)');
  // COPY streaming is covered at driver integration, not by in-process PGlite.
  await db.query("INSERT INTO pg_temp.scoped_tiktok_transfer_input VALUES(decode($1,'hex'),decode($2,'hex'))",
    [manifest.toString('hex'),archive.toString('hex')]);
  const params=[tenant,account,archhash,manhash,expires,archhash,manhash];
  assert.equal((await db.query(insertSql,[tenant,account,'0'.repeat(64),manhash,expires,'0'.repeat(64),manhash])).affectedRows,0);
  assert.equal((await db.query(insertSql,params)).affectedRows,1);
  assert.equal((await db.query(insertSql,params)).affectedRows,0);
  const query=[tenant,account,archhash,manhash,expires,archive.length,manifest.length,archhash,manhash];
  assert.equal(Number((await db.query(readSql,query)).rows[0].count),1);
  const wrongScope=['a6d00000-0000-4000-8000-000000000002',...query.slice(1)];
  assert.equal(Number((await db.query(readSql,wrongScope)).rows[0].count),0);
  await db.close();
  console.log('Synthetic PostgreSQL DDL, scope, digest gate and exact replay passed.');
}
main().catch(e=>{console.error(e);process.exitCode=1});
