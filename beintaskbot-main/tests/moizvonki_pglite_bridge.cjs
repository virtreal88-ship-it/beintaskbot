const readline = require('node:readline');
const path = require('node:path');
const { PGlite } = require(path.join(process.env.PGLITE_NODE_MODULES,'@electric-sql/pglite'));
(async () => {
  const db = new PGlite();
  const input = readline.createInterface({input:process.stdin, crlfDelay:Infinity});
  for await (const line of input) {
    try {
      const {sql, params} = JSON.parse(line);
      const result = await db.query(sql,params);
      process.stdout.write(JSON.stringify({rows:result.rows})+'\n');
    } catch(error) {
      process.stdout.write(JSON.stringify({error:String(error.message), code:error.code})+'\n');
    }
  }
  await db.close();
})().catch(error=>{ console.error(error); process.exitCode=1; });
