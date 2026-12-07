const fs=require('node:fs'),assert=require('node:assert/strict');
const html=fs.readFileSync('docs/tenant-app.html','utf8');
const card=fs.readFileSync('docs/tenant-kommo-deal-card.js','utf8');
for(const text of [html,card]){
  assert(!text.includes('data-duplicate-search'));
  assert(!text.includes('tenant-duplicate-open'));
}
assert(!html.includes('deal-phone-duplicates.js'));
assert(!fs.existsSync('docs/deal-phone-duplicates.js'));
console.log('PASS removed deal duplicate-search button, listener and asset');
