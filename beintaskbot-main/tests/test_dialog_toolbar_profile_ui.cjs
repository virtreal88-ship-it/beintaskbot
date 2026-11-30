const fs=require('node:fs'),assert=require('node:assert/strict');
const app=fs.readFileSync('docs/tenant-app.html','utf8'),dialogs=fs.readFileSync('docs/tenant-operator-dialogs.js','utf8'),i18n=fs.readFileSync('docs/tenant-operator-i18n.js','utf8');
assert(!dialogs.includes('<details class=\"operator-tools-menu\"'),'ellipsis menu is removed');
for(const id of ['operatorFindDuplicates','operatorBulkAssignment','operatorCompleteAll','operatorMarkAllRead'])assert(!dialogs.includes('id=\"'+id+'\"'),id+' action is removed');
assert(app.includes('id=\"operatorSoundToggle\"')&&app.includes('id=\"operatorNotificationToggle\"'),'sound and push controls are in Profile');
assert(dialogs.includes('id=\"operatorSearchClear\"')&&dialogs.includes("searchClear.addEventListener('click'")&&dialogs.includes("searchInput.value='';"),'dialog search has an in-field clear action that empties the input');
assert(i18n.includes('clearSearch:'),'search clear label is translated');
console.log('PASS profile notification controls, removed ellipsis actions, and search clear');
