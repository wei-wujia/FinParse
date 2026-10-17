const fs=require('fs'),path=require('path'),vm=require('vm'),assert=require('node:assert/strict'),{test}=require('node:test');
const context={names:{pledge:'股权质押',bid:'中标',equity:'股权变动'}};
vm.createContext(context);vm.runInContext(fs.readFileSync(path.join(__dirname,'../app/assets/process-tasks.js'),'utf8'),context);
const notice=q=>JSON.parse(JSON.stringify(context.uploadNotice(q)));
test('automatic success uses the actual category without source prose or separators',()=>{
 for(const [kind,label] of Object.entries(context.names)){
  assert.deepEqual(notice({kind:'auto',status:'done',result:{doc_type:kind}}),{kind:'success',text:`自动分类成功：${label}，已登记`});
 }
});
test('registered but unclassified is a warning, not a successful classification',()=>{
 assert.deepEqual(notice({kind:'auto',status:'done',result:{doc_type:null}}),{kind:'warning',text:'自动分类失败，类型待确认'});
});
test('manual confirmation replaces the unresolved warning with the chosen type',()=>{
 const q={kind:'auto',status:'done',result:{doc_type:null}};
 assert.equal(notice(q).kind,'warning');q.result={doc_type:'bid',classification:{method:'manual'}};
 assert.deepEqual(notice(q),{kind:'success',text:'人工分类成功：中标，已登记'});
});
test('duplicate automatic registration is concise and contains no middle-dot separator',()=>{
 const r=notice({kind:'auto',status:'duplicate',result:{doc_type:'pledge'}});
 assert.equal(r.text,'自动分类成功：股权质押，已登记');assert(!r.text.includes('·'));
});
test('invalid PDF retains its actionable error instead of claiming registration',()=>{
 assert.deepEqual(notice({kind:'auto',status:'failed',reason:'文件超过25MB'}),{kind:'warning',text:'登记失败：文件超过25MB'});
});
test('waiting clears the previous error while a retry reports progress',()=>{
 assert.equal(notice({status:'waiting',reason:'old error'}),null);
 assert.equal(notice({status:'uploading'}).kind,'progress');
});
