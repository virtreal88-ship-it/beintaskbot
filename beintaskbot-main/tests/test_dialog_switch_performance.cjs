const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const root=path.join(__dirname,'..');
const ui=fs.readFileSync(path.join(root,'docs','tenant-operator-dialogs.js'),'utf8');
const backend=fs.readFileSync(path.join(root,'tenant_operator_dialogs.py'),'utf8');
const api=fs.readFileSync(path.join(root,'tenant_operator_api.py'),'utf8');
const routes=fs.readFileSync(path.join(root,'tenant_web_routes.py'),'utf8');

assert.match(ui,/query\.set\('compact_history','1'\)/,'dialogue views request bounded timeline pages');
assert.match(ui,/query\.set\('defer_delivery_status','1'\)/,'best-effort receipts do not block history display');
assert.match(api,/options\['message_limit'\]=15/,'the UI compact-page flag limits initial and older pages');
assert.match(ui,/dialogs\/delivery-statuses/,'delivery receipts are fetched asynchronously');
assert.match(api,/delivery_status_candidates/,'receipt lookup validates its route before contacting Connect');
assert.match(routes,/dialogs\/delivery-statuses/,'the protected receipt endpoint is registered');
assert.match(ui,/operator-dialog-loading-preview/,'the authorized row preview is visible during history loading');
assert.match(ui,/applyReadToDialogRows\(targets\)/,'marking a chat read updates the visible row locally');
const readHandler=ui.slice(ui.indexOf('async function markDialogReadIfVisible'),ui.indexOf('function messageAuthor'));
assert.match(readHandler,/if\(refreshForStaleList&&\$\('view-dialogs'\)\?\.classList\.contains\('active'\)\)void refresh\(\)/,'only a pre-read list request triggers a fresh list after marking read');
assert.match(backend,/message_limit=50/,'non-UI consumers keep the existing history page size');
assert.match(backend,/next_before':str\(messages\[-1\]\['id'\]\) if has_more/,'bounded pages retain a continuation cursor');

console.log('PASS: dialogue switch uses an authorized preview, a bounded page, background receipt lookup, and no per-open list reload.');
