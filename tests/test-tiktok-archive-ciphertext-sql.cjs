const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { createHash } = require("node:crypto");
const { PGlite } = require("../beintaskbot-main/.support-test-deps/node_modules/@electric-sql/pglite");

const read = name => readFileSync(join(__dirname, "../scripts", name), "utf8");
const [insert, receipt] = [...read("tiktok-archive-ciphertext-transfer.py").matchAll(/cur\.execute\("""(.*?)""",/gs)].map(match => {
  let i = 0;
  return match[1].replace(/%s/g, () => "$" + (++i));
});
async function main() {
  const db = new PGlite();
  await db.exec(read("tiktok-archive-ciphertext-schema.sql"));
  const sample = Buffer.from("synthetic ciphertext only");
  const sha = createHash("sha256").update(sample).digest("hex");
  const rand = suffix => "34b8ddf5-b086-49f4-8d77-27edc31f654" + suffix;
  const base = [rand(1), rand(2), rand(3), "f".repeat(64), sha, new Date(Date.now()+86400000).toISOString()];
  await db.exec("CREATE TEMP TABLE sealed_transfer (value bytea)");
  await db.query("INSERT INTO pg_temp.sealed_transfer VALUES(decode($1,'hex'))", [sample.toString("hex")]);
  assert.equal((await db.query(insert, [...base, sample.length, "0".repeat(64)])).affectedRows, 0);
  assert.equal((await db.query(insert, [...base, sample.length, sha])).affectedRows, 1);
  assert.equal((await db.query(insert, [...base, sample.length, sha])).affectedRows, 0);
  assert.equal(Number((await db.query(receipt, [...base, sample.length, sha])).rows[0].count), 1);
  const other = [...base, sample.length, sha];
  other[1] = rand(4);
  assert.equal(Number((await db.query(receipt, other)).rows[0].count), 0);
  await assert.rejects(db.query("UPDATE zernio_archive_private.tiktok_encrypted_backup SET ciphertext=decode('ff','hex')"));
  await db.close();
  console.log("Ciphertext receipt, exact retry and digest constraints passed.");
}
main().catch(error => { console.error(error); process.exitCode = 1; });
