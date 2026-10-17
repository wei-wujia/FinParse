const test=require('node:test'),assert=require('node:assert/strict'),ui=require('../app/assets/ui-model.js');
test('count overview uses existing counts, keeps field and document units separate',()=>{
 assert.deepEqual(ui.overviewCounts({processing:{status_counts:{completed:29,quality_failed:2,failed:3}},structure:{error_count:4,uncheckable:1}}).map(x=>[x.label,x.value,x.unit]),[['处理完成',29,'份'],['质量检查未通过',2,'份'],['结构错误',4,'项'],['不可检查',1,'份']]);
});
test('empty filter never presents a percentage or invents check availability',()=>{
 const values=ui.overviewCounts({processing:{status_counts:{}},structure:{error_count:0,uncheckable:0}});assert.deepEqual(values.map(x=>x.value),[0,0,0,0]);assert.equal(ui.overviewCounts({})[2].value,null);
});
test('batch aliases share a row only when their original report matches',()=>{
 const a={source:'a.json',documents:6,version:'1.6.12'},b={source:'b.json',documents:6,version:'1.6.16'};
 assert.deepEqual(ui.uniqueBatches([['a',a],['alias',{...a}],['new',b],['missing',null]]),[['a',a],['new',b]]);
 assert.equal(ui.uniqueBatches([['unknown1',{}],['unknown2',{}]]).length,2);
});
