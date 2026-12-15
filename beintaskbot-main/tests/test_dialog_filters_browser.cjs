require('./test_dialog_toolbar_profile_ui.cjs');

const fs=require('node:fs'),assert=require('node:assert/strict');
const dialogs=fs.readFileSync('docs/tenant-operator-dialogs.js','utf8');
assert(dialogs.includes('id="operatorCompanyAgeLabel" hidden'));
assert(dialogs.includes("['all','new','old'].map(age"));
assert(dialogs.includes("companyAge==='all'?{}:{company_age:companyAge}"));
assert(dialogs.includes("selectedSources.length===1&&selectedSources[0]==='connect'"));
assert(dialogs.includes("const enabled=connectOnly&&!colleagueId()"));
