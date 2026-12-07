import assert from 'node:assert/strict';
import {dealColumns,coalesceDealColumns,dealDropStage,visibleDealColumns} from '../ui/src/deal-columns.js';
const catalog = [{pipeline_id:1,name:'One',stages:[{stage_id:20,name:'New'},{stage_id:10,name:'Empty'}]}, {pipeline_id:2,name:'Two',stages:[{stage_id:20,name:'New'}]}];
const rows = [{kommo_lead_id:1,pipeline_id:1,status_id:20,stage_name:'New'}];
const result = dealColumns(rows,catalog);
assert.deepEqual(result.map(x=>x.key),['1:20','1:10','2:20']);
assert.equal(result[1].rows.length,0);
assert.equal(result[2].rows.length,0);
assert.equal(result[0].rows[0], rows[0]);
assert.deepEqual(dealColumns(rows,catalog,['1:20']).map(x=>x.key),['1:10','2:20']);
assert.equal(dealColumns([],catalog).length,3);
assert.equal(dealColumns([],catalog,['1:20','1:10','2:20']).length,0);
assert.equal(catalog[0].stages[0].rows,undefined);
assert.equal(dealColumns([{pipeline_id:9,status_id:2}],catalog).at(-1).key,'9:2');
console.log('PASS all stages, order, duplicate names, personal hidden keys, own-created fallback');

assert.notEqual(result[0].appearance.color,result[1].appearance.color);
assert.deepEqual(dealColumns(rows,catalog,['1:20'])[0].appearance,result[1].appearance);
assert.deepEqual(dealColumns([],catalog)[0].appearance,result[0].appearance);
import {stageStyle} from '../ui/src/deal-stage-style.js';
assert.equal(stageStyle('#123456').color,'#123456');
assert.equal(stageStyle('url(evil)').color,stageStyle('').color);
function luminance(css){const rgb=css.match(/\d+/g).map(Number).map(x=>{x/=255;return x<=.04045?x/12.92:((x+.055)/1.055)**2.4});return rgb[0]*.2126+rgb[1]*.7152+rgb[2]*.0722}
for(const color of ['#ffffff','#000000','#ff0000','#22c55e','#0000ff','']){const s=stageStyle(color);assert((luminance(s.background)+.05)/(luminance(s.ink)+.05)>4.5)}
console.log('PASS stable distinct stage palette, exact colors, CSS rejection and text contrast');

const same = [{pipeline_id:1,name:'Main sales',stages:[{stage_id:20,name:'New leads'}]},
  {pipeline_id:'native|p',original_pipeline_id:'p',name:' main   SALES ',stages:[{stage_id:'local-start',name:' NEW LEADS '}]}];
const together=[rows[0],{id:'n1',pipeline_id:'native|p',status_id:'local-start'}];
const joined=coalesceDealColumns(dealColumns(together,same));
assert.equal(joined.length,1);
assert.deepEqual(joined[0].rows,together);
assert.equal(dealDropStage(together[0],joined[0],[{pipeline_id:1,stage_id:20}]),20);
assert.equal(dealDropStage(together[1],joined[0],[{pipeline_id:'native|p',stage_id:'local-start'}]),'local-start');
assert.equal(dealDropStage(together[0],joined[0],[{pipeline_id:'native|p',stage_id:'local-start'}]),null);
assert.equal(dealDropStage({pipeline_id:97},joined[0],[{pipeline_id:97,stage_id:20}]),null);
const unrelated={pipeline_id:2,name:'Different funnel',stages:[{stage_id:20,name:'New leads'}]};
assert.equal(coalesceDealColumns(dealColumns(together,[...same,unrelated])).length,2);
const ambiguous={...unrelated,name:'Main sales'};
assert.equal(coalesceDealColumns(dealColumns(together,[...same,ambiguous])).length,3);
assert.deepEqual(visibleDealColumns(together,[...same,unrelated],['1:20'],true).map(c=>c.key),['2:20']);
assert.deepEqual(visibleDealColumns(together,[...same,unrelated],['1:20'],false).map(c=>c.key),['native|p:local-start','2:20']);
assert.equal(visibleDealColumns(together,same,[],true)[0].rows.length,2);
console.log('PASS All visual aliases preserve exact authorized source and pipeline targets and hide the entire shared column');
